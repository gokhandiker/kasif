"""Deterministic signal collection for a cloned repository. Never executes repo content."""
import fnmatch
import json
import os
import re
import shutil
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import Blocked, data_home, defaults_dir
from .fetch import git_run

SKIP_DIRS = {
    ".git", "node_modules", "vendor", "dist", "build", ".venv", "venv", "env", "target",
    "__pycache__", ".tox", ".nox", ".next", ".nuxt", ".gradle", ".idea", "site-packages",
    "third_party", "Pods", "coverage", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".cache",
    "bower_components", ".terraform", ".svelte-kit", ".turbo", "out", "DerivedData",
}
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
             "Cargo.lock", "go.sum", "Gemfile.lock", "composer.lock", "Pipfile.lock",
             "bun.lock", "flake.lock", "gradle.lockfile", "Package.resolved"}
MAX_FILES = 30000
MAX_SCAN = 400_000
MAX_READ = 2_000_000
MAX_LINE = 5000
EV_PER_KIND = 3
EV_MAX = 8

LANGS = {
    ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript",
    ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".go": "Go",
    ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".swift": "Swift",
    ".rb": "Ruby", ".php": "PHP", ".c": "C", ".h": "C", ".cc": "C++", ".cpp": "C++",
    ".cxx": "C++", ".hpp": "C++", ".cs": "C#", ".scala": "Scala", ".sh": "Shell",
    ".bash": "Shell", ".lua": "Lua", ".dart": "Dart", ".ex": "Elixir", ".exs": "Elixir",
    ".zig": "Zig", ".hs": "Haskell", ".ml": "OCaml", ".r": "R", ".jl": "Julia",
    ".sql": "SQL", ".html": "HTML", ".css": "CSS", ".scss": "CSS", ".vue": "Vue",
    ".svelte": "Svelte", ".proto": "Protobuf", ".tf": "HCL", ".ipynb": "Jupyter Notebook",
}
CODE_EXT = {e for e, n in LANGS.items()
            if n not in ("HTML", "CSS", "SQL", "Protobuf", "HCL", "Jupyter Notebook")}
LOOP_EXT = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".rs", ".java", ".kt", ".rb",
            ".cs", ".swift", ".php"}
TEXT_EXT = set(LANGS) | {
    ".md", ".mdx", ".rst", ".txt", ".json", ".yml", ".yaml", ".toml", ".cfg", ".ini", ".graphql",
    ".gql", ".jinja", ".j2", ".jinja2", ".prompt", ".xml", ".gradle", ".cff", ".bib", ".adoc",
    ".tfvars", ".env", ".conf", ".properties", ".csproj", ".graphqls", ".pem", ".key"}
TEXT_NAMES = {"Dockerfile", "Makefile", "Jenkinsfile", "Gemfile", "Podfile", "Pipfile", "Modelfile",
              ".cursorrules", ".windsurfrules", ".clinerules", "go.mod", "CODEOWNERS"}
DOC_EXT = {".md", ".mdx", ".rst", ".txt", ".adoc", ".cff", ".bib"}

PROMPT_CONST = re.compile(
    r"^[ \t]*(?:export[ \t]+)?(?:const[ \t]+|let[ \t]+|var[ \t]+)?([A-Za-z0-9_]*PROMPT[A-Za-z0-9_]*)"
    r"[ \t]*(?::[ \t]*[\w\[\]., |]+)?[ \t]*=[ \t]*(?:[rRfFbB]{0,2})(\"\"\"|'''|`|\"|')", re.M)
CHAT_CALL = re.compile(
    r"chat\.completions\.create|\.messages\.(?:create|stream)|responses\.create|generateContent|"
    r"generate_content|\.chat\(|completion\(|\.invoke\(|\.ainvoke\(|\.complete\(|generateText|streamText|"
    r"\.generate\(|callModel|call_llm|llm\.|client\.(?:chat|messages)")
MODEL_CALL = re.compile(
    CHAT_CALL.pattern + r"|get_response|get_new_response|stream_response|run_single_turn|"
    r"\.create\(|\.messages\.|\bchat\(|\bgenerate\(|\binvoke\(|completion\(")
TOOL_ANY = re.compile(r"tool|function_?call|handoff", re.I)
FUNC_START = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:def|function|func|fn)\b")
MAX_LOOPS = 5
TOOL_HANDLING = re.compile(
    r"tool_calls|tool_use|function_call|tool_result|tool_call|functionCall|ToolMessage|toolCalls")
LOOP_START = re.compile(r"^\s*(?:async\s+)?(?:while\b|for\b|loop\s*\{)")
README_RE = re.compile(r"^readme(?:\.[a-z]+)?$", re.I)
ARXIV = re.compile(r"arxiv\s*[:.]\s*(\d{4}\.\d{4,5})|arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})", re.I)
DOI = re.compile(r"\b(10\.\d{4,9}/[^\s)>\]\"'<,;]+)")
INVISIBLE = re.compile(
    "[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]")
DEPRECATED = re.compile(
    r"\bdeprecated\b|no longer (?:maintained|supported)|end[- ]of[- ]life|\bunmaintained\b", re.I)
SUCCESSOR = re.compile(r"\bmoved to\b|\bsuperseded by\b|\breplaced by\b|\bsuccessor\b", re.I)
CLAIM_NUM = re.compile(r"\b\d+(?:\.\d+)?\s?[x×]\b|\b\d+(?:\.\d+)?\s?%")
CLAIM_WORDS = re.compile(
    r"state[- ]of[- ]the[- ]art|\bsota\b|outperform\w*|\bfastest\b|\bfaster\b|\bbetter than\b|\bbest\b|"
    r"\bthe first\b|\bthe only\b|first[- ]ever|more (?:accurate|efficient|powerful)|\bcheaper\b|"
    r"\bsuperior\b|\bunmatched\b|blazing(?:ly)?[- ]fast|#1\b", re.I)

SECRET_PATTERNS = [
    ("aws_access_key_id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("private_key", re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP |ENCRYPTED )?PRIVATE KEY")),
    ("github_token", re.compile(
        r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{30,}")),
    ("gitlab_token", re.compile(r"\bgl" + r"pat-[A-Za-z0-9_-]{20,}")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("stripe_key", re.compile(r"\b[sr]k_live_[0-9a-zA-Z]{24,}")),
    ("api_key_pattern", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    ("npm_token", re.compile(r"_authToken\s*=\s*[A-Za-z0-9_-]{16,}")),
    ("generic_secret_assignment", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|passwd|password)[\"']?\s*[:=]\s*"
        r"[\"'][A-Za-z0-9_\-/+=]{24,}[\"']")),
]
PLACEHOLDER = re.compile(
    r"(?i)x{4,}|\.{3}|your|example|placeholder|dummy|fake|sample|changeme|<|\*{4,}|0{8,}|test")
KEY_FILES = {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
ENV_EXAMPLE = ("example", "sample", "template", "dist", "tpl", "default")

AI_CONFIG_NAMES = {"AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules", ".windsurfrules",
                   ".clinerules", ".mcp.json", "copilot-instructions.md", "llms.txt",
                   "CONVENTIONS.md"}
AI_CONFIG_DIRS = (".claude/", ".cursor/", ".continue/", ".codex/", ".gemini/", ".claude-plugin/",
                  ".github/instructions/", ".aider")
TEST_DIR_NAMES = {"test", "tests", "__tests__", "spec", "specs", "e2e", "integration_tests"}
TEST_PATH = re.compile(r"(?:^|/)(?:tests?|__tests__|spec)/|(?:^|/)test_[^/]*$|_test\.|\.test\.|\.spec\.")


# ---------------------------------------------------------------- rules

def _read_rules(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("rules", [])
    if not isinstance(data, list):
        return []
    return [r for r in data if isinstance(r, dict) and r.get("id")]


def load_rules(home=None) -> list:
    """Plugin defaults, plus an optional `signals.json` in the data home merged by id (user wins)."""
    home = Path(home) if home else data_home()
    merged = {r["id"]: r for r in _read_rules(defaults_dir() / "signals.json")}
    for r in _read_rules(home / "signals.json"):
        merged[r["id"]] = r
    return list(merged.values())


def _glob_rx(pat: str):
    out, i = [], 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pat.startswith("**", i):
            out.append(".*")
            i += 2
        elif pat[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pat[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pat[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$", re.I)


def _compile(rules, warnings):
    comp = []
    for r in rules:
        try:
            c = {
                "id": r["id"], "category": r.get("category", ""), "label": r.get("label", r["id"]),
                "imports": [re.compile(p, re.M) for p in r.get("imports", [])],
                "text": [re.compile(p, re.M) for p in r.get("text", [])],
                "files": [("/" in g, _glob_rx(g)) for g in r.get("files", [])],
                "json_keys": [k.split("&") for k in r.get("json_keys", [])],
                "hints": [h.lower() for h in r.get("hints", [])],
                "deps_exact": {d.lower() for d in r.get("deps", []) if not re.search(r"[*?\[]", d)},
                "deps_glob": [d.lower() for d in r.get("deps", []) if re.search(r"[*?\[]", d)],
                "deps_excl": [d.lower() for d in r.get("deps_exclude", [])],
                "roles": {k: re.compile(v, re.M) for k, v in (r.get("role_hints") or {}).items()},
                "where": set(r.get("where") or []),
                "files_json": [(_glob_rx(f["glob"]), "/" in f["glob"], f.get("key", ""), f.get("contains", ""))
                               for f in r.get("files_json", [])],
            }
        except (re.error, TypeError, AttributeError) as e:
            warnings.append(f"rule {r.get('id')!r} skipped: {e}")
            continue
        c["has_deps"] = bool(c["deps_exact"] or c["deps_glob"])
        comp.append(c)
    return comp


# ---------------------------------------------------------------- evidence location

WHERE_RANK = {"src": 0, "config": 0, "example": 1, "docs": 2, "test": 3}
_RX_TEST = re.compile(r"(?:^|/)(?:tests?|__tests__|spec|specs|fixtures?|testdata|__fixtures__|mocks?)/"
                      r"|(?:^|/)test_[^/]*$|_test\.[a-z]+$|\.(?:test|spec)\.[a-z]+$|(?:^|/)conftest\.py$")
_RX_EXAMPLE = re.compile(r"(?:^|/)(?:examples?|samples?|demos?)/", re.I)
_RX_DOCS = re.compile(r"(?:^|/)(?:docs?|documentation)/", re.I)


def where_of(rel: str) -> str:
    """Classify a path: test | example | docs | config | src."""
    if _RX_TEST.search(rel):
        return "test"
    if _RX_EXAMPLE.search(rel):
        return "example"
    ext = _ext(rel)
    if _is_manifest(rel) and not _RX_DOCS.search(rel):
        return "config"
    if _RX_DOCS.search(rel) or ext in DOC_EXT:
        return "docs"
    if ext in {".json", ".toml", ".yaml", ".yml", ".cfg", ".ini", ".lock"}:
        return "config"
    return "src"


_RX_FIXTURE = re.compile(r"(?:^|/)(?:fixtures?|testdata|__fixtures__|__snapshots__|cassettes|vcr)/", re.I)


def _room(lst, where):
    return sum(1 for x in lst if x["where"] == where) < EV_PER_KIND


def _add_ev(lst, item):
    """Append evidence, at most EV_PER_KIND items per location so src is not crowded out."""
    item["where"] = where_of(item["path"])
    if _room(lst, item["where"]):
        lst.append(item)


# ---------------------------------------------------------------- walking / reading

def _walk(repo: Path, warnings):
    files = []
    for root, dirs, names in os.walk(repo):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for n in sorted(names):
            full = os.path.join(root, n)
            if os.path.islink(full):
                continue
            files.append(os.path.relpath(full, repo).replace(os.sep, "/"))
            if len(files) >= MAX_FILES:
                warnings.append(f"file walk truncated at {MAX_FILES} files")
                return sorted(files)
    return sorted(files)


def _read(repo: Path, rel: str, cap=MAX_READ):
    try:
        with open(repo / rel, "rb") as f:
            return f.read(cap + 1)
    except OSError:
        return None


def _decode(data: bytes):
    if b"\x00" in data[:4096]:
        return None
    return data.decode("utf-8", errors="replace")


def _read_text(repo, rel, cap=MAX_SCAN):
    data = _read(repo, rel, cap)
    return None if data is None else _decode(data[:cap])


def _ext(rel):
    return os.path.splitext(rel)[1].lower()


def _is_text_candidate(rel):
    base = rel.rsplit("/", 1)[-1]
    if base in LOCKFILES or base.endswith((".min.js", ".min.css", ".map", ".svg")):
        return False
    if base in TEXT_NAMES or base.startswith(".env") or base.startswith("Dockerfile"):
        return True
    return _ext(rel) in TEXT_EXT


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _find_line(lines, needle):
    n = needle.lower()
    for i, ln in enumerate(lines, 1):
        if n in ln.lower():
            return i
    return None


# ---------------------------------------------------------------- manifests

def _py_norm(n):
    return re.sub(r"[-_.]+", "-", n).lower()


def _req_name(s):
    m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", s or "")
    return m.group(1) if m else None


def _toml_sections(text):
    parts = re.split(r"(?m)^\s*\[\[?\s*([^\]\n]+?)\s*\]\]?\s*$", text)
    secs = {}
    for i in range(1, len(parts) - 1, 2):
        name = parts[i].strip().strip('"')
        secs[name] = secs.get(name, "") + parts[i + 1]
    return secs


def _toml_keys(body):
    return re.findall(r"(?m)^[ \t]*([A-Za-z0-9_.-]+)[ \t]*=", body)


def _strings(body):
    return re.findall(r"[\"']([^\"'\n]+)[\"']", body)


_ARRAY_START = re.compile(r"^[ \t]*([A-Za-z0-9_.-]+)[ \t]*=[ \t]*\[")


def _bracket_delta(s):
    """Net [ minus ] in a TOML line, ignoring quoted text and comments."""
    depth, quote = 0, None
    for ch in s:
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            break
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
    return depth


def _arrays(body):
    """Yield (key, strings) for `key = [ ... ]` arrays; single linear pass."""
    key, buf, depth = None, [], 0
    for line in body.splitlines():
        if key is None:
            m = _ARRAY_START.match(line)
            if not m:
                continue
            key, rest = m.group(1), line[m.end():]
            depth, buf = 1 + _bracket_delta(rest), [rest]
        else:
            depth += _bracket_delta(line)
            buf.append(line)
        if depth <= 0:
            yield key, _strings("\n".join(buf))
            key, buf = None, []


def _pyproject_regex(text):
    deps, scripts = [], []
    for name, body in _toml_sections(text).items():
        if name == "project":
            for k, items in _arrays(body):
                if k == "dependencies":
                    deps += items
        elif name == "build-system":
            for k, items in _arrays(body):
                if k == "requires":
                    deps += items
        elif name in ("project.optional-dependencies", "dependency-groups", "tool.uv"):
            for _, items in _arrays(body):
                deps += items
        elif re.match(r"^tool\.poetry(?:\.group\.[\w-]+)?\.(?:dev-)?dependencies$", name):
            deps += [k for k in _toml_keys(body) if k.lower() != "python"]
        elif name in ("project.scripts", "tool.poetry.scripts"):
            scripts += re.findall(r"=\s*[\"']([\w.]+:[\w.]+)", body)
    return deps, scripts


def _d(x):
    return x if isinstance(x, dict) else {}


def _strs(x):
    return [i for i in x if isinstance(i, str)] if isinstance(x, list) else []


def _pyproject(text, warnings, path):
    try:
        import tomllib
    except ImportError:
        return _pyproject_regex(text)
    try:
        d = tomllib.loads(text)
    except Exception as e:
        warnings.append(f"{path}: toml parse failed ({type(e).__name__}); used regex")
        return _pyproject_regex(text)
    d = _d(d)
    proj, poetry = _d(d.get("project")), _d(_d(d.get("tool")).get("poetry"))
    deps = _strs(proj.get("dependencies"))
    for v in _d(proj.get("optional-dependencies")).values():
        deps += _strs(v)
    for v in _d(d.get("dependency-groups")).values():
        deps += _strs(v)
    deps += _strs(_d(d.get("build-system")).get("requires"))
    deps += [k for k in _d(poetry.get("dependencies")) if k.lower() != "python"]
    deps += list(_d(poetry.get("dev-dependencies")))
    for g in _d(poetry.get("group")).values():
        deps += list(_d(_d(g).get("dependencies")))
    deps += _strs(_d(_d(d.get("tool")).get("uv")).get("dev-dependencies"))
    scripts = [v for v in _d(proj.get("scripts")).values() if isinstance(v, str)]
    scripts += [v for v in _d(poetry.get("scripts")).values() if isinstance(v, str)]
    return deps, scripts


def _dedupe(names):
    return sorted({n for n in names if n})


def _image_name(img):
    img = img.split("@", 1)[0]
    if "$" in img:
        return None
    if ":" in img.rsplit("/", 1)[-1]:
        img = img[: img.rfind(":")]
    return img.lower()


def _script_entry(rel, spec, files_set):
    base = spec.split(":", 1)[0].strip().replace(".", "/")
    for root in ("", "src/"):
        for cand in (f"{root}{base}.py", f"{root}{base}/__init__.py"):
            if cand in files_set:
                return {"path": cand, "kind": "console_script"}
    return {"path": rel, "kind": "console_script"}


def _is_manifest(rel):
    base = rel.rsplit("/", 1)[-1]
    return (base in ("package.json", "pyproject.toml", "setup.cfg", "Pipfile", "go.mod", "Cargo.toml",
                     "Gemfile", "pom.xml", "build.gradle", "build.gradle.kts", "libs.versions.toml",
                     "Package.swift", "Podfile", "composer.json", "pubspec.yaml")
            or (base.startswith("requirements") and base.endswith(".txt"))
            or ("/requirements/" in "/" + rel and base.endswith(".txt"))
            or base.endswith(".csproj") or base.startswith("Dockerfile")
            or base.endswith((".Dockerfile", ".dockerfile"))
            or re.match(r"^(?:docker-)?compose.*\.ya?ml$", base) is not None)


_CFG_KEY = re.compile(r"^[ \t]*[\w-]+[ \t]*=(.*)$")


def _cfg_values(body):
    """Values of `key = value` entries in an ini section, with indented continuation lines."""
    cur = None
    for line in body.splitlines():
        if line[:1] in (" ", "\t") and cur is not None and not _CFG_KEY.match(line):
            cur.append(line)
            continue
        if cur is not None:
            yield "\n".join(cur)
            cur = None
        m = _CFG_KEY.match(line)
        if m:
            cur = [m.group(1)]
    if cur is not None:
        yield "\n".join(cur)


MAX_MANIFEST = 200_000


def _parse_manifest(repo, rel, files_set, warnings):
    """Return (ecosystem, dependency names, entrypoints) or None."""
    base = rel.rsplit("/", 1)[-1]
    text = _read_text(repo, rel, MAX_MANIFEST)
    if text is None:
        return None
    if len(text) >= MAX_MANIFEST:
        warnings.append(f"{rel}: larger than {MAX_MANIFEST} bytes; only the start was parsed")
    eps = []
    if base == "package.json":
        try:
            d = json.loads(text)
        except ValueError:
            warnings.append(f"{rel}: invalid JSON")
            return None
        if not isinstance(d, dict):
            return None
        deps = []
        for k in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            if isinstance(d.get(k), dict):
                deps += [n for n in d[k] if isinstance(n, str)]
        if d.get("bin"):
            eps.append({"path": rel, "kind": "npm_bin"})
        return "npm", _dedupe(deps), eps
    if base == "pyproject.toml":
        deps, scripts = _pyproject(text, warnings, rel)
        eps = [_script_entry(rel, s, files_set) for s in scripts]
        return "pypi", _dedupe(_py_norm(_req_name(x)) for x in deps if _req_name(x)), eps
    if (base.startswith("requirements") and base.endswith(".txt")) or (
            "/requirements/" in "/" + rel and base.endswith(".txt")):
        names = []
        for ln in text.splitlines():
            ln = ln.split("#", 1)[0].strip()
            if not ln or ln.startswith(("-", "http", "git+", ".", "/")):
                continue
            n = _req_name(ln)
            if n:
                names.append(_py_norm(n))
        return "pypi", _dedupe(names), []
    if base == "setup.cfg":
        names = []
        for sec, body in _toml_sections(text).items():
            if sec in ("options", "options.extras_require"):
                for value in _cfg_values(body):
                    for ln in value.splitlines():
                        n = _req_name(ln)
                        if n and not ln.strip().startswith("#"):
                            names.append(_py_norm(n))
            if sec == "options.entry_points":
                eps += [_script_entry(rel, s, files_set)
                        for s in re.findall(r"=\s*([\w.]+:[\w.]+)", body)]
        return "pypi", _dedupe(names), eps
    if base == "Pipfile":
        names = []
        for sec, body in _toml_sections(text).items():
            if sec in ("packages", "dev-packages"):
                names += [_py_norm(k) for k in _toml_keys(body)]
        return "pypi", _dedupe(names), []
    if base == "go.mod":
        names = re.findall(
            r"(?m)^\s*(?:require\s+)?([A-Za-z0-9.\-_]+\.[A-Za-z]{2,}/\S+)\s+v[\w.\-+]+", text)
        return "go", _dedupe(n.lower() for n in names), eps
    if base == "Cargo.toml":
        names = []
        for sec, body in _toml_sections(text).items():
            m = re.match(
                r"^(?:workspace\.|target\.[^.]+\.)?(?:dev-|build-)?dependencies(?:\.([\w-]+))?$", sec)
            if m:
                names += [m.group(1)] if m.group(1) else _toml_keys(body)
        return "cargo", _dedupe(n.lower() for n in names if n), eps
    if base == "Gemfile":
        return "rubygems", _dedupe(re.findall(r"(?m)^\s*gem\s+['\"]([^'\"]+)['\"]", text)), eps
    if base == "pom.xml":
        names = [f"{g}:{a}" for g, a in re.findall(
            r"<groupId>\s*([^<\s]+)\s*</groupId>\s*<artifactId>\s*([^<\s]+)\s*</artifactId>", text)]
        return "maven", _dedupe(n.lower() for n in names), eps
    if base in ("build.gradle", "build.gradle.kts"):
        names = re.findall(
            r"(?:implementation|api|compileOnly|runtimeOnly|testImplementation|kapt|ksp|"
            r"annotationProcessor|classpath|compile|testCompile)\s*\(?\s*"
            r"['\"]([^'\":\s]+:[^'\":\s]+)(?::[^'\"]*)?['\"]", text)
        return "gradle", _dedupe(n.lower() for n in names), eps
    if base == "libs.versions.toml":
        body = _toml_sections(text).get("libraries", "")
        names = re.findall(r"module\s*=\s*[\"']([^\"']+)[\"']", body)
        names += [f"{g}:{a}" for g, a in re.findall(
            r"group\s*=\s*[\"']([^\"']+)[\"']\s*,\s*name\s*=\s*[\"']([^\"']+)[\"']", body)]
        names += re.findall(
            r"(?m)^[ \t]*[\w.-]+[ \t]*=[ \t]*[\"']([^\"':\s]+:[^\"':\s]+)(?::[^\"']*)?[\"']", body)
        return "gradle", _dedupe(n.lower() for n in names), eps
    if base == "Package.swift":
        names = re.findall(r"\.package\([^)]*?url:\s*\"[^\"]*/([^/\"]+?)(?:\.git)?\"", text)
        return "swiftpm", _dedupe(n.lower() for n in names), eps
    if base == "Podfile":
        return "cocoapods", _dedupe(re.findall(r"(?m)^\s*pod\s+['\"]([^'\"/]+)", text)), eps
    if base == "composer.json":
        try:
            d = json.loads(text)
        except ValueError:
            return None
        names = ([n for k in ("require", "require-dev") for n in _d(d.get(k)) if isinstance(n, str)]
                 if isinstance(d, dict) else [])
        return "composer", _dedupe(
            n.lower() for n in names if n != "php" and not n.startswith("ext-")), eps
    if base.endswith(".csproj"):
        return "nuget", _dedupe(re.findall(r"<PackageReference\s+Include=\"([^\"]+)\"", text)), eps
    if base == "pubspec.yaml":
        names = []
        for sec in ("dependencies", "dev_dependencies"):
            m = re.search(r"(?ms)^%s:\s*\n((?:[ \t]+.*\n?|\n)*)" % sec, text)
            if m:
                names += re.findall(r"(?m)^[ \t]{2}([A-Za-z0-9_]+):", m.group(1))
        return "pub", _dedupe(n for n in names if n != "flutter"), eps
    if base.startswith("Dockerfile") or base.endswith((".Dockerfile", ".dockerfile")):
        names = [_image_name(i) for i in re.findall(
            r"(?mi)^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", text)]
        if re.search(r"(?mi)^\s*(?:ENTRYPOINT|CMD)\b", text):
            eps.append({"path": rel, "kind": "docker_cmd"})
        return "docker", _dedupe(n for n in names if n and n != "scratch"), eps
    if re.match(r"^(?:docker-)?compose.*\.ya?ml$", base):
        names = [_image_name(i) for i in re.findall(r"(?m)^\s*image:\s*['\"]?([^\s'\"#]+)", text)]
        return "docker", _dedupe(n for n in names if n), eps
    return None


# ---------------------------------------------------------------- git status / github

def _status(repo, sha, now, warnings, readme_lines, gh):
    st = {"archived": None, "disabled": None, "pushed_at": None, "last_commit": None, "commits_90d": 0, "contributors_90d": 0,
          "releases": [], "deprecated_hint": None, "successor_hint": None}
    try:
        st["last_commit"] = git_run(repo, ["log", "-1", "--format=%cs", sha]).strip() or None
        since = (now - timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
        st["commits_90d"] = int(
            git_run(repo, ["rev-list", "--count", f"--since={since}", sha]).strip() or 0)
        authors = git_run(repo, ["log", f"--since={since}", "--format=%ae", sha]).split()
        st["contributors_90d"] = len({a.lower() for a in authors})
        out = git_run(repo, ["for-each-ref", "--format=%(refname:short)\t%(creatordate:short)",
                             "refs/tags"])
        rel = []
        for ln in out.splitlines():
            tag, _, date = ln.partition("\t")
            if tag:
                rel.append({"tag": tag, "date": date})
        rel.sort(key=lambda r: (r["date"], r["tag"]), reverse=True)
        st["releases"] = rel[:10]
    except Blocked as e:
        warnings.append(f"git status unavailable: {e}")
    for line_no, text in readme_lines:
        if st["deprecated_hint"] is None and DEPRECATED.search(text):
            st["deprecated_hint"] = f"README:{line_no}: {text.strip()[:200]}"
        if st["successor_hint"] is None and SUCCESSOR.search(text):
            st["successor_hint"] = f"README:{line_no}: {text.strip()[:200]}"
    if gh is not None:
        if gh.get("archived") is not None:
            st["archived"] = bool(gh["archived"])
        if gh.get("disabled") is not None:
            st["disabled"] = bool(gh["disabled"])
        st["pushed_at"] = gh.get("pushed_at")
    return st


def _readme_lines(repo, files):
    cands = [f for f in files if "/" not in f and README_RE.match(f)]
    if not cands:
        return []
    cands.sort(key=lambda f: (0 if f.lower().endswith(".md") else 1, f))
    text = _read_text(repo, cands[0]) or ""
    lines, fence = [], False
    for i, ln in enumerate(text.splitlines(), 1):
        if ln.lstrip().startswith(("```", "~~~")):
            fence = not fence
        elif not fence:
            lines.append((i, ln))
    return lines


def _norm_github(d):
    if not isinstance(d, dict):
        return None
    lic = d.get("license_spdx")
    if lic is None and isinstance(d.get("license"), dict):
        lic = d["license"].get("spdx_id")
    if lic in ("NOASSERTION", ""):
        lic = None
    return {
        "stars": d.get("stars", d.get("stargazers_count")),
        "forks": d.get("forks", d.get("forks_count")),
        "open_issues": d.get("open_issues", d.get("open_issues_count")),
        "topics": sorted(d.get("topics") or []),
        "license_spdx": lic,
        "homepage": d.get("homepage") or None,
        "description": d.get("description"),
        "archived": d.get("archived"),
        "disabled": d.get("disabled"),
        "pushed_at": d.get("pushed_at"),
        "size_kb": d.get("size_kb", d.get("size")),
    }


def default_github(owner, repo):
    path = f"repos/{owner}/{repo}"
    if shutil.which("gh"):
        try:
            r = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=10,
                               stdin=subprocess.DEVNULL)
            if r.returncode == 0:
                return json.loads(r.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass
    req = urllib.request.Request("https://api.github.com/" + path, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "kasif"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def no_github(owner, repo):
    return None


def _github(slug, fn, warnings, ident=None):
    if ident and ident.get("owner") and ident.get("repo"):
        if ident.get("host") != "github.com":
            return None
        owner, repo = ident["owner"], ident["repo"]
    else:
        parts = slug.split("__")
        if len(parts) < 3 or parts[0] != "github.com":
            return None
        owner, repo = parts[1], parts[-1]
    try:
        return _norm_github((fn or default_github)(owner, repo))
    except Exception as e:
        warnings.append(f"github api unavailable: {type(e).__name__}")
        return None


# ---------------------------------------------------------------- per-file scanners

def _claims(lines):
    out, seen = [], set()
    for line_no, ln in lines:
        s = ln.strip()
        if not s or s.startswith(("![", "[![", "|", "<", "#", "---", "***")):
            continue
        s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
        for sent in re.split(r"(?<=[.!?])\s+", s):
            if len(sent) > 12 and (CLAIM_NUM.search(sent) or CLAIM_WORDS.search(sent)):
                t = sent.strip()[:240]
                if t not in seen:
                    seen.add(t)
                    out.append({"line": line_no, "text": t})
    return out[:20]


def _indent(ln):
    e = ln.expandtabs(4)
    return len(e) - len(e.lstrip())


def _block_end(lines, start, ind, cap):
    j = start + 1
    while j < len(lines) and j - start < cap:
        if lines[j].strip() and _indent(lines[j]) <= ind:
            break
        j += 1
    return j


def _enclosing_function(lines, i):
    """(start, end) of the nearest enclosing function-like block of line i, or None."""
    ind = _indent(lines[i])
    for k in range(i - 1, max(-1, i - 600), -1):
        ln = lines[k]
        if ln.strip() and FUNC_START.match(ln) and _indent(ln) < ind:
            return k, _block_end(lines, k, _indent(ln), 500)
    return None


def _loop_candidates(rel, lines):
    """Loops that call a model and handle tools, in the loop body or its enclosing function."""
    out, i, n = [], 0, len(lines)
    while i < n:
        if not LOOP_START.match(lines[i]):
            i += 1
            continue
        j = _block_end(lines, i, _indent(lines[i]), 150)
        body = "\n".join(lines[i:j])
        bm, bt = bool(MODEL_CALL.search(body)), bool(TOOL_ANY.search(body))
        fm = ft = False
        fn = _enclosing_function(lines, i)
        if fn:
            ftxt = "\n".join(lines[fn[0]:fn[1]])
            fm, ft = bool(MODEL_CALL.search(ftxt)), bool(TOOL_ANY.search(ftxt))
        if (bm or fm) and (bt or ft):
            is_while = bool(re.match(r"\s*(?:async\s+)?while\b", lines[i]))
            kw = "while" if is_while else "for"
            terms = {m.lower() for m in TOOL_ANY.findall(body)} | set(re.findall(r"tool_use|tool_calls", body))
            score = (3 * bm + 3 * bt + fm + ft + (2 if is_while else 0) + (1 if len(terms) >= 2 else 0)
                     - (0 if (bm and bt) else 2 if not is_while else 0))
            if bm and bt:
                why = (f"{kw} loop calling a chat API with tool results"
                       if re.search(r"tool_result|ToolMessage", body)
                       else f"{kw} loop calling a chat API and handling tool calls")
            else:
                why = f"{kw} loop in a function that calls a model API and handles tools"
            out.append({"path": rel, "line": i + 1, "why": why, "_score": score})
            i = j
        else:
            i += 1
    return out


def _secret_scan(rel, text, found):
    for typ, rx in SECRET_PATTERNS:
        if typ == "generic_secret_assignment" and any(p == rel for p, _ in found):
            continue
        for m in rx.finditer(text):
            if typ in ("api_key_pattern", "generic_secret_assignment") and PLACEHOLDER.search(m.group(0)):
                continue
            found.add((rel, typ))
            break


def _prompt_consts(rel, text):
    out = []
    for m in PROMPT_CONST.finditer(text):
        delim, start = m.group(2), m.end()
        if len(delim) == 3 or delim == "`":
            end = text.find(delim, start)
        else:
            nl = text.find("\n", start)
            end = text.find(delim, start, nl if nl != -1 else len(text))
        if end != -1 and end - start > 200:
            out.append({"path": rel, "line": _line_of(text, m.start()), "kind": "prompt_constant"})
    return out


def _json_keys(text):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return set()
    keys, stack, n = set(), [(data, 0)], 0
    while stack and n < 20000:
        node, depth = stack.pop()
        n += 1
        if depth > 6:
            continue
        if isinstance(node, dict):
            keys.update(k for k in node if isinstance(k, str))
            stack += [(v, depth + 1) for v in node.values() if isinstance(v, (dict, list))]
        elif isinstance(node, list):
            stack += [(v, depth + 1) for v in node[:200] if isinstance(v, (dict, list))]
    return keys


def _role(repo, c, evid):
    """(role_hint, role_source): from src/config evidence, never tests or docs; examples are a labelled fallback."""
    if not c["roles"]:
        return None, None
    for source, wheres in (("src", ("src", "config")), ("examples", ("example",))):
        pool = [x for x in evid if x["where"] in wheres]
        files = []
        for x in pool:
            if x["path"] not in files:
                files.append(x["path"])
        if not files:
            continue
        blob = ""
        for path in files[:6]:
            blob += path + "\n" + (_read_text(repo, path) or "") + "\n"
        hits = sorted(role for role, rx in c["roles"].items() if rx.search(blob))
        if hits:
            return (hits[0] if len(hits) == 1 else "both"), source
    return None, None


# ---------------------------------------------------------------- collect

def collect(repo_path, *, slug, sha, rules=None, github=None, now=None, ident=None) -> dict:
    repo = Path(repo_path)
    now = now or datetime.now(timezone.utc)
    warnings = []
    comp = _compile(load_rules() if rules is None else rules, warnings)

    files = _walk(repo, warnings)
    files_set = set(files)

    ai_config = sorted(
        f for f in files if f.rsplit("/", 1)[-1] in AI_CONFIG_NAMES
        or any(f.startswith(d) or ("/" + d) in "/" + f for d in AI_CONFIG_DIRS))
    ai_set = set(ai_config)
    prompt_files = [
        f for f in files
        if (re.search(r"(?:^|/)prompts?/", f) and _ext(f) in
            {".md", ".txt", ".yaml", ".yml", ".json", ".jinja", ".j2", ".prompt", ".mdx"})
        or f.endswith((".prompt", ".prompt.md"))]
    prompt_set = set(prompt_files)
    docs = [f for f in files
            if (("/" not in f and _ext(f) in {".md", ".rst", ".txt", ".adoc", ".mdx"})
                or re.match(r"^(?:docs?|documentation)/.*\.(?:md|mdx|rst|adoc|txt)$", f, re.I))
            and f.rsplit("/", 1)[-1] not in LOCKFILES]
    docs.sort(key=lambda f: (0 if "/" not in f and README_RE.match(f) else 1, f.count("/"), f))
    ci = sorted(f for f in files if re.match(r"^\.github/workflows/[^/]+\.ya?ml$", f)
                or f in (".gitlab-ci.yml", ".travis.yml", "Jenkinsfile", "azure-pipelines.yml",
                         "bitbucket-pipelines.yml", ".drone.yml", ".circleci/config.yml")
                or f.startswith(".buildkite/"))
    test_dirs = set()
    for f in files:
        parts = f.split("/")[:-1]
        for i, p in enumerate(parts):
            if p in TEST_DIR_NAMES:
                test_dirs.add("/".join(parts[: i + 1]))
                break
    test_dirs = sorted(d for d in test_dirs if not any(d.startswith(o + "/") for o in test_dirs))[:20]

    manifests, dep_index, entrypoints = [], [], []
    for rel in sorted((f for f in files if _is_manifest(f)), key=lambda f: (f.count("/"), f))[:80]:
        try:
            r = _parse_manifest(repo, rel, files_set, warnings)
        except Exception as e:  # malformed manifests must never abort collection
            warnings.append(f"{rel}: manifest skipped ({type(e).__name__})")
            continue
        if r is None:
            continue
        eco, deps, eps = r
        manifests.append({"path": rel, "ecosystem": eco, "dependencies": deps})
        entrypoints += eps
        dep_index += [(rel, d.lower()) for d in deps]
    manifests.sort(key=lambda m: m["path"])
    for rel in files:
        base = rel.rsplit("/", 1)[-1]
        if base == "__main__.py":
            entrypoints.append({"path": rel, "kind": "module_main"})
        elif base == "main.go" and (rel == "main.go" or rel.startswith("cmd/")):
            entrypoints.append({"path": rel, "kind": "go_main"})
        elif rel == "src/main.rs" or (rel.startswith("src/bin/") and rel.endswith(".rs")):
            entrypoints.append({"path": rel, "kind": "cargo_main"})

    lang = {}
    ev = {c["id"]: {"deps": [], "files": [], "json": [], "imports": [], "text": []} for c in comp}
    consts, loops, unicode_hits, papers = [], [], [], {}
    secrets, script_mains, templ_prompts = set(), [], []
    secrets_in_tests = set()
    for rel in files:
        ext = _ext(rel)
        base = rel.rsplit("/", 1)[-1]
        wh = where_of(rel)
        for c in comp:
            for has_dir, rx in c["files"]:
                if rx.match(rel if has_dir else base):
                    _add_ev(ev[c["id"]]["files"], {"path": rel, "line": None, "match": base})
                    break
            for rx, has_dir, key, contains in c["files_json"]:
                if rx.match(rel if has_dir else base) and _room(ev[c["id"]]["files"], wh):
                    raw = _read(repo, rel, 200_000)
                    try:
                        val = json.loads(_decode(raw) or "")[key] if raw is not None else None
                    except (ValueError, KeyError, TypeError, RecursionError):
                        val = None
                    if isinstance(val, str) and contains in val:
                        _add_ev(ev[c["id"]]["files"], {"path": rel, "line": None, "match": base})
                    break
        sec_bucket = secrets_in_tests if (wh in ("test", "example") or _RX_FIXTURE.search(rel)) else secrets
        if base in KEY_FILES:
            sec_bucket.add((rel, "key_file"))
        if base == ".env" or (base.startswith(".env.") and not base.lower().endswith(ENV_EXAMPLE)):
            sec_bucket.add((rel, "env_file"))

        is_lang, is_text = ext in LANGS, _is_text_candidate(rel)
        if not (is_lang or is_text):
            continue
        data = _read(repo, rel, MAX_READ)
        if data is None:
            continue
        if is_lang and len(data) <= MAX_READ and base not in LOCKFILES and not base.endswith(".min.js"):
            nl = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
            d = lang.setdefault(LANGS[ext], [0, 0])
            d[0] += 1
            d[1] += nl
        if not is_text or len(data) > MAX_SCAN:
            continue
        text = _decode(data)
        if text is None or any(len(ln) > MAX_LINE for ln in text.split("\n")):
            continue
        low = text.lower()
        is_code = ext in CODE_EXT

        for c in comp:
            e = ev[c["id"]]
            if (not c["hints"] or any(h in low for h in c["hints"])) and (
                    not c["where"] or wh in c["where"]):
                if is_code and _room(e["imports"], wh):
                    for rx in c["imports"]:
                        m = rx.search(text)
                        if m:
                            _add_ev(e["imports"], {"path": rel, "line": _line_of(text, m.start()),
                                                   "match": m.group(0).strip()[:120]})
                            break
                if _room(e["text"], wh):
                    for rx in c["text"]:
                        m = rx.search(text)
                        if m:
                            _add_ev(e["text"], {"path": rel, "line": _line_of(text, m.start()),
                                                "match": m.group(0).strip()[:120]})
                            break
            if ext == ".json" and c["json_keys"] and len(e["json"]) < 2 and len(data) <= 200_000:
                keys = _json_keys(text)
                for group in c["json_keys"]:
                    if keys and all(k in keys for k in group):
                        ln = _find_line(text.splitlines(), '"%s"' % group[0])
                        _add_ev(e["json"], {"path": rel, "line": ln, "match": '"%s"' % group[0]})
                        break

        if ext in DOC_EXT:
            for i, ln in enumerate(text.splitlines(), 1):
                for m in ARXIV.finditer(ln):
                    pid = "arXiv:" + (m.group(1) or m.group(2))
                    papers.setdefault(pid, {"id": pid, "path": rel, "line": i})
                for m in DOI.finditer(ln):
                    pid = "doi:" + m.group(1).rstrip(".")
                    papers.setdefault(pid, {"id": pid, "path": rel, "line": i})
        if (rel in ai_set or rel in prompt_set
                or ext in {".md", ".mdx", ".rst", ".txt", ".jinja", ".j2", ".jinja2", ".prompt"}):
            hits = 0
            for i, ln in enumerate(text.split("\n"), 1):
                if INVISIBLE.search(ln):
                    cps = sorted({f"U+{ord(ch):04X}" for ch in INVISIBLE.findall(ln)
                                  if not (ch == "\ufeff" and i == 1 and ln.startswith(ch))})
                    if cps:
                        unicode_hits.append({"path": rel, "line": i, "codepoints": cps})
                        hits += 1
                        if hits >= 10:
                            break
        if ext in {".jinja", ".j2", ".jinja2"} and re.search(r"(?i)\b(?:system|assistant|you are)\b", text):
            templ_prompts.append({"path": rel, "kind": "prompt_template"})
        if ext in {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs"}:
            consts += _prompt_consts(rel, text)
        if (ext in LOOP_EXT and wh not in ("test", "example")
                and MODEL_CALL.search(text) and TOOL_ANY.search(text)):
            loops += _loop_candidates(rel, text.split("\n"))
        if ext == ".py" and rel.count("/") <= 2 and re.search(
                r"(?m)^if\s+__name__\s*==\s*['\"]__main__['\"]", text):
            script_mains.append({"path": rel, "kind": "script_main"})
        _secret_scan(rel, text, sec_bucket)

    dep_lines = {}
    for c in comp:
        if not c["has_deps"]:
            continue
        seen = set()
        for rel, dep in dep_index:
            if dep not in c["deps_exact"] and not any(fnmatch.fnmatchcase(dep, g) for g in c["deps_glob"]):
                continue
            if any(fnmatch.fnmatchcase(dep, x) for x in c["deps_excl"]) or (rel, dep) in seen:
                continue
            seen.add((rel, dep))
            if _room(ev[c["id"]]["deps"], "config"):
                if rel not in dep_lines:
                    dep_lines[rel] = (_read_text(repo, rel, 1_000_000) or "").splitlines()
                needle = dep.split(":")[-1] if ":" in dep and "/" not in dep else dep
                line = _find_line(dep_lines[rel], needle) or _find_line(
                    dep_lines[rel], needle.replace("-", "_"))
                _add_ev(ev[c["id"]]["deps"], {"path": rel, "line": line,
                                              "match": f"dependency: {dep}"})

    detections = []
    for c in comp:
        e = ev[c["id"]]
        items = ([("0", x) for x in e["deps"]] + [("1", x) for x in e["files"]]
                 + [("2", x) for x in e["json"]] + [("3", x) for x in e["imports"]]
                 + [("4", x) for x in e["text"]])
        if not items:
            continue
        items.sort(key=lambda t: (WHERE_RANK[t[1]["where"]], t[0], t[1]["path"], t[1]["line"] or 0))
        evid, seen = [], set()
        for _, x in items:
            k = (x["path"], x["line"])
            if k not in seen:
                seen.add(k)
                evid.append(x)
            if len(evid) >= EV_MAX:
                break
        role, role_source = _role(repo, c, [x for _, x in items])
        det = {"id": c["id"], "category": c["category"], "label": c["label"],
               "evidence": evid, "role_hint": role}
        if role_source == "examples":
            det["role_source"] = "examples"
        detections.append(det)
    detections.sort(key=lambda d: (d["category"], d["id"]))

    mains = sorted(script_mains, key=lambda x: (x["path"].count("/"), x["path"]))[:15]
    uniq = {(e["path"], e["kind"]): e for e in entrypoints + mains}
    entrypoints = sorted(uniq.values(), key=lambda e: (e["path"], e["kind"]))[:40]

    allp = {(p["path"], p["kind"], p.get("line")): p
            for p in [{"path": f, "kind": "prompt_file"} for f in prompt_files] + templ_prompts + consts}
    prompts = sorted(allp.values(), key=lambda p: (p["path"], p.get("line") or 0, p["kind"]))[:80]

    rlines = _readme_lines(repo, files)
    gh = _github(slug, github, warnings, ident)
    status = _status(repo, sha, now, warnings, rlines, gh)
    gh_out = None
    if gh is not None:
        gh_out = {k: gh[k] for k in ("stars", "forks", "open_issues", "topics", "license_spdx",
                                      "homepage", "description", "archived", "disabled",
                                      "pushed_at", "size_kb")}
    languages = [{"name": n, "files": v[0], "lines": v[1]} for n, v in lang.items()]
    languages.sort(key=lambda x: (-x["lines"], x["name"]))

    return {
        "slug": slug, "sha": sha, "collected_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": status, "github": gh_out, "languages": languages, "manifests": manifests,
        "detections": detections, "entrypoints": entrypoints, "prompts": prompts,
        "agent_loop_candidates": [
            {k: v for k, v in x.items() if k != "_score"}
            for x in sorted(loops, key=lambda x: (-x["_score"], x["path"], x["line"]))[:MAX_LOOPS]],
        "ai_config": [{"path": p} for p in ai_config[:100]],
        "docs": [{"path": p} for p in docs[:80]],
        "ci": [{"path": p} for p in ci],
        "tests": {"dirs": test_dirs,
                  "frameworks": sorted(d["id"] for d in detections if d["category"] == "test")},
        "papers": sorted(papers.values(), key=lambda p: (p["path"], p["line"], p["id"]))[:40],
        "secrets_suspected": [{"path": p, "type": t} for p, t in sorted(secrets)][:100],
        "secrets_in_tests": len({p for p, _ in secrets_in_tests}),
        "invisible_unicode": sorted(unicode_hits, key=lambda x: (x["path"], x["line"]))[:50],
        "readme_claims": _claims(rlines),
        "warnings": sorted(set(warnings)),
    }
