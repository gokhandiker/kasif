"""Safe repository fetch: input validation, hardened git invocation, size guard."""
import atexit
import configparser
import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from . import Blocked, UsageError, data_home

_FORBIDDEN = re.compile(r"[\s;&|$`\\'\"<>(){}\[\]*?!#^@]")
_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO = re.compile(r"^[A-Za-z0-9_.][A-Za-z0-9._-]{0,99}$")
_SEG = re.compile(r"^[A-Za-z0-9_.][A-Za-z0-9._-]{0,99}$")
_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$")
_LOCAL = re.compile(r"^/[A-Za-z0-9._/+,=~%-]*$")

_ENV_PASS = (
    "PATH", "LANG", "LC_ALL", "TMPDIR", "TERM", "SYSTEMROOT",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
    "http_proxy", "https_proxy", "no_proxy", "all_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO",
)


def validate_ref(ref: str) -> str:
    if (not isinstance(ref, str) or not _REF.match(ref) or ".." in ref
            or "//" in ref or ref.endswith("/") or ref.endswith(".lock")):
        raise UsageError(f"invalid ref: {ref!r}")
    return ref


def _slug_part(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", s)


def _check_ip(ip):
    if not ip.is_global:
        raise UsageError("private or loopback addresses are not allowed")


def _check_host(host: str) -> str:
    host = host.lower()
    if not _HOST.match(host) or "." not in host:
        raise UsageError(f"invalid host: {host!r}")
    try:
        _check_ip(ipaddress.ip_address(host))
        return host
    except ValueError:
        pass
    if re.match(r"^(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*$", host):
        # legacy numeric forms such as 127.1 or 0x7f.1 that resolvers accept as IPv4
        try:
            _check_ip(ipaddress.ip_address(socket.inet_ntoa(socket.inet_aton(host))))
        except OSError:
            raise UsageError(f"invalid host: {host!r}") from None
    return host


def check_resolved(host: str):
    """Refuse hosts that resolve to private, loopback or link-local addresses."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return  # unresolvable: git will fail with a network error
    ips = []
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            continue
        if not ip.is_global:
            raise UsageError(f"{host} resolves to a private or loopback address; refused")
        if ip not in ips:
            ips.append(ip)
    return ips


# Network policy for every git call in this process (set by fetch()):
# allowed transport protocols, and host:port:addr pins so git connects only to
# the addresses check_resolved() vetted (no DNS rebinding between check and clone).
_NET = {"protocols": "https", "resolve": []}


def set_network_policy(allow_file=False, host=None, ips=()):
    _NET["protocols"] = "https:file" if allow_file else "https"
    _NET["resolve"] = []
    if host and ips:
        addrs = ",".join(f"[{ip}]" if ip.version == 6 else str(ip) for ip in ips)
        _NET["resolve"] = [f"{host}:443:{addrs}"]


def _is_git_dir(p: str) -> bool:
    if os.path.exists(os.path.join(p, ".git")):
        return True
    return (os.path.isfile(os.path.join(p, "HEAD"))
            and os.path.isdir(os.path.join(p, "objects")))


def _result(kind, url, owner, repo, host, slug, ref=None, path=None, **extra):
    d = {"kind": kind, "url": url, "owner": owner, "repo": repo, "host": host,
         "slug": slug, "ref": ref, "path": path}
    d.update(extra)
    return d


def parse_repo(arg: str) -> dict:
    if not isinstance(arg, str) or not arg:
        raise UsageError("repository argument is empty")
    if _FORBIDDEN.search(arg) or ".." in arg:
        raise UsageError("repository argument contains forbidden characters")
    low = arg.lower()
    if low.startswith(("ssh://", "git@", "file:", "http://", "git://", "ftp:")):
        raise UsageError("only https URLs, owner/repo and local paths are accepted")

    if arg.startswith("/"):
        return _parse_local(arg)
    if low.startswith("https://"):
        return _parse_https(arg)
    m = re.match(r"^([^/:]+)/([^/:]+)$", arg)
    if m and _OWNER.match(m.group(1)):
        repo = m.group(2)
        if repo.endswith(".git"):
            repo = repo[:-4]
        if _REPO.match(repo) and repo not in (".", ".."):
            return _github(m.group(1), repo, None, None)
    raise UsageError(f"unrecognised repository argument: {arg!r}")


def _github(owner, repo, ref, path):
    slug = "__".join(["github.com", owner.lower(), repo.lower()])
    slug = _slug_part(slug)
    return _result("github", f"https://github.com/{owner}/{repo}.git", owner, repo,
                   "github.com", slug, ref, path)


def _parse_local(arg):
    p = os.path.normpath(arg)
    if not _LOCAL.match(arg):
        raise UsageError("local path contains forbidden characters")
    if not os.path.isdir(p):
        raise UsageError(f"not a directory: {p}")
    if not _is_git_dir(p):
        raise UsageError(f"not a git repository: {p}")
    name = _slug_part(os.path.basename(p) or "root")
    sha8 = hashlib.sha256(p.encode()).hexdigest()[:8]
    return _result("local", None, "local", name, "local",
                   f"local__{name}__{sha8}", local_path=p)


def _parse_https(arg):
    u = urlsplit(arg)
    if u.scheme != "https" or u.query or u.fragment or u.username or u.password:
        raise UsageError("unsupported URL form")
    if u.port is not None or ":" in u.netloc:
        raise UsageError("ports are not allowed")
    host = _check_host(u.netloc)
    segs = [s for s in u.path.split("/") if s]
    for s in segs:
        if s != "-" and not _SEG.match(s):
            raise UsageError(f"invalid path segment: {s!r}")
    ref = path = None

    if host == "github.com":
        if len(segs) < 2:
            raise UsageError("expected https://github.com/<owner>/<repo>")
        owner, repo = segs[0], segs[1]
        if repo.endswith(".git"):
            repo = repo[:-4]
        if not _OWNER.match(owner) or not _REPO.match(repo) or repo in (".", ".."):
            raise UsageError("invalid owner or repository name")
        rest = segs[2:]
        if rest:
            if rest[0] != "tree" or len(rest) < 2:
                raise UsageError("only /tree/<ref> sub-paths are supported")
            ref = validate_ref(rest[1])
            path = "/".join(rest[2:]) or None
        return _github(owner, repo, ref, path)

    if "-" in segs:
        i = segs.index("-")
        rest, segs = segs[i + 1:], segs[:i]
        if rest:
            if rest[0] != "tree" or len(rest) < 2:
                raise UsageError("only /tree/<ref> sub-paths are supported")
            ref = validate_ref(rest[1])
            path = "/".join(rest[2:]) or None
    if len(segs) < 2:
        raise UsageError("expected https://<host>/<owner>/<repo>")
    repo = segs[-1][:-4] if segs[-1].endswith(".git") else segs[-1]
    owners = segs[:-1]
    url = f"https://{host}/" + "/".join(owners + [segs[-1]])
    slug = _slug_part("__".join([host] + owners + [repo]))
    return _result("git", url, "/".join(owners), repo, host, slug, ref, path)


_EMPTY_HOME = None


def _empty_home() -> str:
    """An empty directory used as HOME so git/curl find no netrc, credentials or config."""
    global _EMPTY_HOME
    if _EMPTY_HOME is None or not os.path.isdir(_EMPTY_HOME):
        _EMPTY_HOME = tempfile.mkdtemp(prefix="kasif-home-")
        atexit.register(shutil.rmtree, _EMPTY_HOME, True)
    return _EMPTY_HOME


def git_env(lazy: bool = False) -> dict:
    """Environment for every git call. `lazy=False` forbids lazy blob fetches."""
    env = {k: os.environ[k] for k in _ENV_PASS if k in os.environ}
    home = _empty_home()
    env.update({
        "HOME": home, "XDG_CONFIG_HOME": home,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_LFS_SKIP_SMUDGE": "1",
        "GIT_ASKPASS": "/bin/false",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_OPTIONAL_LOCKS": "0",
        "LC_ALL": "C",
    })
    if not lazy:
        env["GIT_NO_LAZY_FETCH"] = "1"
    # GIT_ALLOW_PROTOCOL overrides protocol.*.allow: only https (plus file for a
    # local source). Redirects are never followed, so a vetted host cannot send
    # git to another one.
    env["GIT_ALLOW_PROTOCOL"] = _NET["protocols"]
    cfg = [("http.followRedirects", "false")] + [("http.curloptResolve", r) for r in _NET["resolve"]]
    env["GIT_CONFIG_COUNT"] = str(len(cfg))
    for i, (k, v) in enumerate(cfg):
        env[f"GIT_CONFIG_KEY_{i}"] = k
        env[f"GIT_CONFIG_VALUE_{i}"] = v
    return env


def _flags(allow_file=False):
    return ["-c", "core.hooksPath=/dev/null", "-c", "core.symlinks=false",
            "-c", "protocol.file.allow=" + ("always" if allow_file else "never"),
            "-c", "submodule.recurse=false"]


def git_argv(repo, args, allow_file=False) -> list:
    """Hardened argv for a git call inside one of kasif's own clones."""
    return (["git", "--no-pager", "-C", str(repo), "-c", "core.fsmonitor=false",
             "-c", "log.showSignature=false", "-c", "core.hooksPath=/dev/null",
             "-c", "core.symlinks=false",
             "-c", "protocol.file.allow=" + ("always" if allow_file else "never")] + list(args))


def clone_argv(url, dest, ref=None, allow_file=False) -> list:
    """Clone without checkout; the checkout happens detached at a fetched sha."""
    argv = ["git"] + _flags(allow_file) + [
        "clone", "-c", "core.symlinks=false", "-c", "core.hooksPath=/dev/null",
        "--no-checkout", "--filter=blob:none", "--no-recurse-submodules", "--single-branch"]
    if ref:
        argv += ["--branch", validate_ref(ref)]
    return argv + ["--", str(url), str(dest)]


def _run(argv, timeout, cwd=None, lazy=False):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              env=git_env(lazy), cwd=cwd, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise Blocked("git is not installed")
    except subprocess.TimeoutExpired:
        raise Blocked(f"git timed out after {timeout:g}s")


def git_run(repo, args, timeout=60, check=True):
    """Read-only git call inside a kasif clone with hooks and fsmonitor disabled."""
    r = _run(git_argv(repo, args), timeout)
    if check and r.returncode != 0:
        raise Blocked(f"git {args[0]} failed: {_clean(r.stderr)}")
    return r.stdout


def _clean(text: str) -> str:
    text = re.sub(r"https?://[^/\s@]+@", "https://", text or "")
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    return (lines[-1] if lines else "no output")[:300]


def classify_clone_error(stderr: str) -> str:
    s = (stderr or "").lower()
    if any(k in s for k in ("terminal prompts disabled", "could not read username",
                            "authentication failed", "repository not found",
                            "invalid username or password", "http basic: access denied",
                            "returned error: 40", "not found")):
        return "private or missing repository (v1 explores public repositories only)"
    if any(k in s for k in ("could not resolve host", "unable to access",
                            "connection", "timed out", "network is unreachable")):
        return "network error while contacting the remote: " + _clean(stderr)
    return "clone failed: " + _clean(stderr)


def _tree_mb(path: Path) -> float:
    total = 0
    for root, dirs, files in os.walk(path):
        if root == str(path) and ".git" in dirs:
            dirs.remove(".git")
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total / (1024 * 1024)


def _cfg(home: Path, key, default):
    try:
        return json.loads((home / "config.json").read_text()).get(key, default)
    except (OSError, ValueError, AttributeError):
        return default


def _git_out(repo, args, timeout=60):
    r = _run(git_argv(repo, args), timeout)
    return r.stdout.strip() if r.returncode == 0 else None


def _origin_url_from_config(path):
    """Read origin's URL from `<path>/.git/config` as plain text (no git, nothing executed)."""
    cfg = os.path.join(path, ".git", "config")
    try:
        if os.path.getsize(cfg) > 1_000_000:
            return None
        cp = configparser.RawConfigParser(strict=False, interpolation=None)
        cp.read(cfg, encoding="utf-8")
        url = cp.get('remote "origin"', "url", fallback=None)
    except (OSError, configparser.Error, UnicodeDecodeError):
        return None
    if not url:
        return None
    url = re.sub(r"//[^/@\s]+@", "//", url.strip())
    return url if url.lower().startswith("https://") else None


def _github_size_check(spec, max_mb, github_fn):
    from . import signals
    try:
        data = (github_fn or signals.default_github)(spec["owner"], spec["repo"])
    except Exception:
        return
    size_kb = data.get("size") if isinstance(data, dict) else None
    if isinstance(size_kb, (int, float)) and size_kb / 1024 > max_mb:
        raise Blocked(f"repository is about {size_kb / 1024:.0f} MB according to GitHub, above "
                      f"the {max_mb:g} MB limit")


def fetch_repo(arg, ref=None, *, home=None, timeout=None, max_mb=None,
               github_api=True, github_fn=None) -> dict:
    """Clone or update `repos/<slug>` and check out the requested ref detached at its sha.

    Local paths are cloned too (never inspected with git in place): only
    `<path>/.git` existence is read, with Python.
    """
    spec = parse_repo(arg)
    home = Path(home) if home else data_home()
    if timeout is None:
        timeout = float(_cfg(home, "clone_timeout_s", 300))
    if max_mb is None:
        max_mb = float(_cfg(home, "max_repo_mb", 500))
    ref = validate_ref(ref) if ref else spec["ref"]

    local = spec["kind"] == "local"
    if local:
        set_network_policy(allow_file=True)
        url = Path(spec["local_path"]).as_uri()
        remote_url = _origin_url_from_config(spec["local_path"])
    else:
        url = spec["url"]
        remote_url = url
        set_network_policy(allow_file=False, host=spec["host"], ips=check_resolved(spec["host"]) or ())
        if spec["kind"] == "github" and github_api:
            _github_size_check(spec, max_mb, github_fn)
    dest = home / "repos" / spec["slug"]
    (home / "repos").mkdir(parents=True, exist_ok=True)

    if dest.exists() and not _update(dest, url, timeout, local):
        shutil.rmtree(dest, ignore_errors=True)
    if not dest.exists():
        r = _run(clone_argv(url, dest, None, allow_file=local), timeout)
        if r.returncode != 0:
            shutil.rmtree(dest, ignore_errors=True)
            raise Blocked(classify_clone_error(r.stderr))

    try:
        sha, default_branch = _checkout(dest, ref, timeout, local)
    except Blocked:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    size = _tree_mb(dest)
    if size > max_mb:
        raise Blocked(f"repository working tree is {size:.1f} MB, above the "
                      f"{max_mb:g} MB limit (clone kept at {dest})")
    return {"slug": spec["slug"], "path": str(dest), "sha": sha,
            "ref": ref or default_branch, "requested_ref": ref,
            "default_branch": default_branch, "size_mb": round(size, 1),
            "remote_url": remote_url, "local": local, "dirty": False,
            "owner": spec["owner"], "repo": spec["repo"], "host": spec["host"]}


def _update(dest: Path, url, timeout, local) -> bool:
    """True if `dest` is a usable clone of `url` (compared case-insensitively)."""
    if not (dest / ".git").exists():
        return False
    cur = _git_out(dest, ["config", "--get", "remote.origin.url"])
    return bool(cur) and cur.lower() == str(url).lower()


def _checkout(dest: Path, ref, timeout, local):
    """Fetch the requested ref (or the remote default) and check it out detached."""
    allow = local
    target = ref or "HEAD"
    r = _run(git_argv(dest, ["fetch", "--no-recurse-submodules", "--tags", "--force",
                             "origin", "--", target], allow), timeout)
    if r.returncode != 0:
        raise Blocked(classify_clone_error(r.stderr))
    sha = _git_out(dest, ["rev-parse", "--verify", "-q", "FETCH_HEAD^{commit}"])
    if not sha or not re.match(r"^[0-9a-f]{40}$", sha):
        raise Blocked("could not resolve the fetched ref to a commit")
    r = _run(git_argv(dest, ["-c", "advice.detachedHead=false", "checkout", "--detach",
                             "--force", sha], allow), timeout, lazy=True)
    if r.returncode != 0:
        raise Blocked("checkout failed: " + _clean(r.stderr))
    _run(git_argv(dest, ["clean", "-ffdxq"], allow), timeout)
    return sha, _remote_default_branch(dest, allow, timeout) or _clone_branch(dest)


def _remote_default_branch(dest, allow, timeout):
    r = _run(git_argv(dest, ["ls-remote", "--symref", "origin", "HEAD"], allow), timeout)
    if r.returncode == 0:
        m = re.search(r"^ref:\s+refs/heads/(\S+)\s+HEAD", r.stdout, re.M)
        if m:
            return m.group(1)
    return None


def _clone_branch(dest):
    b = _git_out(dest, ["symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD"])
    if b and b.startswith("origin/"):
        return b[len("origin/"):]
    return None
