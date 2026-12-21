"""Report directories: open, toc, check, diff, list, queue, lab."""
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

from . import UsageError
from . import codemap, config as cfgmod, profile as profmod, signals as sigmod

SECTION_ORDER = ["title", "what", "tech", "architecture", "methods", "original",
                 "stands", "risks", "glossary", "appendix"]
LABELLED = ["what", "tech", "architecture", "methods", "original", "stands"]
REQUIRED = {
    "card": ["title", "what", "tech", "risks"],
    "report": SECTION_ORDER,
    "deep": SECTION_ORDER,
}
HEADINGS = {
    "en": {
        "what": "What it is",
        "tech": "Technologies and protocols",
        "architecture": "Architecture",
        "methods": "Approach and methods",
        "original": "What is original",
        "stands": "Where it stands",
        "risks": "Risks and caveats",
        "glossary": "Glossary and learning queue",
        "appendix": "Appendix",
    },
    "tr": {
        "what": "Nedir",
        "tech": "Teknolojiler ve protokoller",
        "architecture": "Mimari",
        "methods": "Yaklaşım ve yöntemler",
        "original": "Özgün olan",
        "stands": "Konumu",
        "risks": "Riskler ve dikkat edilecekler",
        "glossary": "Sözlük ve öğrenme kuyruğu",
        "appendix": "Ek",
    },
}
WORD_LIMIT = {"card": None, "report": 6000, "deep": 10000}

SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(__[A-Za-z0-9][A-Za-z0-9._-]*)*$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
REPORT_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[0-9a-f]{8}(-\d+)?$")

# Citation: a backtick span (split on ", " or "; ") whose piece is a path, optionally with a line
# or range: `path`, `path:12`, `path:12-20`, `path:L12`, `path#L12`, `path#L12-L20`.
# A piece is path-like when it contains "/", is an exact path of the pinned tree, or its last
# segment has a known file extension / is a known extensionless name (torch.nn, os.path and
# Node.js are therefore not paths). Path-like pieces are verified against `git ls-tree` of the
# pinned sha; absolute paths and ".." segments are errors.
CITE_RE = re.compile(
    r"^(?P<path>[A-Za-z0-9_.@+][A-Za-z0-9_.@+\-]*(?:/[A-Za-z0-9_.@+\-]+)*/?)"
    r"(?:[:#]L?(?P<start>[1-9]\d*)(?:-L?(?P<end>[1-9]\d*))?)?$")
ABS_RE = re.compile(r"^/(?P<path>[A-Za-z0-9_.@+\-]+(?:/[A-Za-z0-9_.@+\-]+)*)(?::L?[1-9]\d*(?:-L?[1-9]\d*)?)?$")
SYSTEM_ROOTS = {"etc", "usr", "home", "Users", "var", "tmp", "opt", "root", "private", "mnt", "bin",
                "sbin", "srv", "Library", "Volumes", "proc", "dev", "lib", "System", "Applications"}
SPAN_RE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
KNOWN_EXT = set("""py pyi js jsx mjs cjs ts tsx go rs java kt kts scala swift rb php cs c h cpp
cc hpp dart lua ex exs sh bash zsh ps1 sql md mdx rst txt json jsonl yaml yml toml ini cfg conf
xml html css scss proto graphql gql lock gradle tf tfvars ipynb jinja j2 prompt env csproj sln
vue svelte zig nim clj""".split())
KNOWN_NAMES = {"Dockerfile", "Makefile", "LICENSE", "LICENCE", "NOTICE", "CODEOWNERS", "Procfile",
               "Gemfile", "Rakefile", "Jenkinsfile", "Pipfile", "Vagrantfile", "Podfile"}
NOT_PATHS = {"node.js", "next.js", "vue.js", "react.js", "express.js", "nuxt.js", "d3.js",
             "three.js", "chart.js", "nest.js", "deno.js", "p5.js", "alpine.js", "ember.js"}
LABEL_RE = re.compile(r"\[(observed|stated|inferred)\]")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")

# Secret patterns are shared with signals (GitLab, Stripe, npm, ...); placeholders are ignored.
SECRET_PATTERNS = [(name, rx) for name, rx in sigmod.SECRET_PATTERNS]
PLACEHOLDER_CHECKED = {"api_key_pattern", "generic_secret_assignment"}
# First-person claims about kasif's own actions ("I ran", "we (kasif) installed", "kasif built").
RAN_RE = re.compile(
    r"(?i)(?:\b(?:i|we)(?:\s*\(ka[sş]if\))?|\bka[sş]if)\s+(?:have\s+|has\s+|had\s+|already\s+)*"
    r"(?:ran|installed|executed|built|compiled|launched|tested|cloned and ran)\b"
    r"|\b(?:çalıştırdım|çalıştırdık|kurdum|kurduk|derledim|derledik|yükledim)\b")
QUOTED_RE = re.compile(r'"[^"\n]*"|“[^”\n]*”|«[^»\n]*»|`[^`\n]*`')
ACTIVITY_RE = re.compile(
    r"(?i)\b\d{4}-\d{2}(?:-\d{2})?\b|\d[\d,.]*\s*[kK]?\s*(?:stars?|commits?|contributors?|releases?|"
    r"forks?|days?|weeks?|months?|years?|★)|(?:commits?|stars?|contributors?|updated|last commit|active)\D{0,25}\d")


# ---------- slugs, registry, git ----------

def check_slug(slug):
    if not slug or len(slug) > 200 or ".." in slug or not SLUG_RE.match(slug):
        raise UsageError("invalid slug")
    return slug


def report_key(slug):
    """Report directory name: the whole slug, `<host>__<owner>__<repo>`, so hosts never collide."""
    return check_slug(slug)


def reports_root(home=None):
    return cfgmod.home_path(home) / "reports"


def register_repo(slug, info, home=None):
    check_slug(slug)
    keep = ("path", "sha", "ref", "requested_ref", "default_branch", "size_mb", "remote_url", "local",
            "dirty", "owner", "repo", "host")
    rec = {k: info.get(k) for k in keep}
    rec["slug"] = slug
    cfgmod.write_json_atomic(cfgmod.home_path(home) / "repos" / f"{slug}.json", rec)
    return rec


def repo_info(slug, home=None):
    check_slug(slug)
    h = cfgmod.home_path(home)
    rec = cfgmod.read_json(h / "repos" / f"{slug}.json", None) or {}
    path = rec.get("path") or str(h / "repos" / slug)
    if not os.path.isdir(path):
        raise UsageError(f"no fetched repository for slug '{slug}' (run fetch first)")
    sha = rec.get("sha")
    if not sha or not SHA_RE.match(sha):
        res = codemap.git(path, ["rev-parse", "HEAD"])
        sha = res.stdout.decode().strip()
        if res.returncode != 0 or not SHA_RE.match(sha):
            raise UsageError(f"cannot resolve HEAD for '{slug}'")
    rec.update(path=path, sha=sha, slug=slug)
    return rec


def collect_signals(info, home=None, cfg=None):
    cfg = cfg or cfgmod.load(home)
    kwargs = {}
    if not cfg.get("github_api", True):
        kwargs["github"] = sigmod.no_github
    ident = {k: info.get(k) for k in ("host", "owner", "repo")}
    return sigmod.collect(info["path"], slug=info["slug"], sha=info["sha"],
                          rules=sigmod.load_rules(home), ident=ident, **kwargs)


# ---------- toc ----------

def _uniq(paths, pset, cap=12):
    out = []
    for p in paths:
        if p and p in pset and p not in out:
            out.append(p)
        if len(out) >= cap:
            break
    return out


def _evidence_files(signals, categories=None, role=None):
    counts = {}
    for det in signals.get("detections", []):
        if categories and det.get("category") not in categories:
            continue
        if role and det.get("role_hint") != role:
            continue
        for e in det.get("evidence", []):
            counts[e.get("path")] = counts.get(e.get("path"), 0) + 1
    return [p for p, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0] or ""))]


def _is_internal(path):
    return not re.search(r"(^|/)(tests?|docs?|examples?|samples?|scripts|fixtures|benchmarks?)(/|$)", path)


def build_toc(signals, tree, depth):
    if depth == "card":
        return {"depth": depth, "sections": {}}
    sizes = dict(tree)
    pset = set(sizes)
    allp = sorted(pset)
    src = [p for p in allp if codemap.is_source(p)]
    cats = {d.get("category") for d in signals.get("detections", [])}
    sig = lambda key: [e.get("path") for e in signals.get(key, [])]

    readmes = [p for p in allp if "/" not in p and p.lower().startswith("readme")]
    doc_idx = [p for p in allp if re.match(r"(?i)docs?/(index|readme|overview|architecture)[^/]*$", p)]
    examples = [p for p in allp if re.match(r"(?i)(examples?|demos?)/", p)][:3]
    purpose = _uniq(readmes + sig("docs")[:3] + doc_idx + examples
                    + [m["path"] for m in signals.get("manifests", [])][:2], pset)

    pkg_inits = [p for p in allp if p.endswith("/__init__.py") and p.count("/") <= 2 and _is_internal(p)]
    mains = [p for p in src if re.search(r"(^|/)(main|index|app|server|lib|cli)\.[a-z]+$", p)
             and p.count("/") <= 2 and _is_internal(p)]
    compose = [m["path"] for m in signals.get("manifests", [])
               if re.match(r"(?i)(docker-compose|dockerfile)", os.path.basename(m["path"]))]
    architecture = _uniq(sig("entrypoints") + compose + _evidence_files(signals, role="server")
                         + _evidence_files(signals, role="client")
                         + _evidence_files(signals, {"protocol", "transport"}) + pkg_inits + mains, pset)

    methods = _uniq(sig("agent_loop_candidates") + sig("prompts")
                    + _evidence_files(signals, {"retrieval", "memory", "sandbox", "eval", "vector_store"}), pset)

    own = []
    if signals.get("agent_loop_candidates") and "agent_framework" not in cats:
        own += sig("agent_loop_candidates")
    for name_re, have in (("vector|embed|index", {"vector_store", "retrieval"}),
                          ("memory|recall", {"memory"}), ("sandbox|runner", {"sandbox"}),
                          ("eval|bench", {"eval"}), ("planner|orchestrat|router", {"agent_framework"})):
        if not (cats & have):
            own += [p for p in src if _is_internal(p) and re.search(name_re, os.path.basename(p), re.I)][:3]
    largest = sorted((p for p in src if _is_internal(p)), key=lambda p: (-sizes[p], p))[:4]
    originality = _uniq(own + largest + sig("papers"), pset)
    sections = {"purpose": purpose, "architecture": architecture, "methods": methods,
                "originality": originality}

    if depth == "deep":
        tests = sorted((p for p in allp if re.search(r"(^|/)tests?/", p) and codemap.is_source(p)),
                       key=lambda p: (-sizes[p], p))[:4]
        sections["quality"] = _uniq(tests + sig("ci") + _evidence_files(signals, {"eval", "test"})
                                    + [p for p in allp if re.match(r"(?i)security(\.md)?$", p)]
                                    + sig("secrets_suspected") + sig("invisible_unicode")
                                    + sig("ai_config"), pset)
        routes = [p for p in src if re.search(r"route|handler|server|api|dispatch", os.path.basename(p), re.I)
                  and _is_internal(p)][:4]
        sections["walkthrough"] = _uniq(sig("entrypoints") + _evidence_files(signals, role="server")
                                        + sig("agent_loop_candidates") + routes, pset)
    return {"depth": depth, "sections": sections}


# ---------- open / list ----------

def _previous_dir(root, key, current_name, current_created):
    base = root / key
    if not base.is_dir():
        return None
    best = None
    for n in os.listdir(base):
        if n == current_name or not REPORT_DIR_RE.match(n):
            continue
        if not (base / n / "report.md").is_file():
            continue
        meta = cfgmod.read_json(base / n / "meta.json", None)
        if not meta:
            continue
        stamp = (meta.get("created") or meta.get("date") or "", n)
        if stamp < (current_created, current_name) and (best is None or stamp > best[0]):
            best = (stamp, n)
    return str(base / best[1]) if best else None


def open_report(slug, depth=None, home=None):
    cfg = cfgmod.load(home)
    depth = depth or cfg["default_depth"]
    if depth not in cfgmod.DEPTHS:
        raise UsageError(f"depth must be one of {', '.join(cfgmod.DEPTHS)}")
    info = repo_info(slug, home)
    signals = collect_signals(info, home, cfg)
    key = report_key(slug)
    base = reports_root(home) / key
    base.mkdir(parents=True, exist_ok=True)
    stem = f"{date.today().isoformat()}-{info['sha'][:8]}"
    n, rdir = 1, base / stem
    while True:
        try:
            rdir.mkdir()
            break
        except FileExistsError:
            n += 1
            rdir = base / f"{stem}-{n}"
    tree = codemap.list_tree(info["path"], info["sha"])
    created = datetime.now(timezone.utc).isoformat()
    meta = {"slug": slug, "created": created, "repo": key, "sha": info["sha"], "date": date.today().isoformat(),
            "depth": depth, "language": cfg["language"], "ref": info.get("ref"),
            "default_branch": info.get("default_branch"), "remote_url": info.get("remote_url"),
            "local": bool(info.get("local")), "dirty": bool(info.get("dirty")),
            "repo_path": info["path"]}
    files = {}
    cfgmod.write_json_atomic(rdir / "meta.json", meta)
    cfgmod.write_json_atomic(rdir / "signals.json", signals)
    files["meta"], files["signals"] = str(rdir / "meta.json"), str(rdir / "signals.json")
    cm = codemap.build(info["path"], info["sha"], signals, depth, cfg["codemap_max_files"])
    if cm is not None:
        cfgmod.write_text_atomic(rdir / "codemap.md", cm)
        files["codemap"] = str(rdir / "codemap.md")
    cfgmod.write_json_atomic(rdir / "toc.json", build_toc(signals, tree, depth))
    files["toc"] = str(rdir / "toc.json")
    (rdir / "sections").mkdir(exist_ok=True)
    return {"dir": str(rdir), "slug": slug, "sha": info["sha"], "depth": depth, "files": files,
            "sections_dir": str(rdir / "sections"),
            "previous": _previous_dir(reports_root(home), key, rdir.name, created)}


def list_reports(slug=None, home=None):
    root = reports_root(home)
    keys = [report_key(slug)] if slug else (sorted(os.listdir(root)) if root.is_dir() else [])
    out = []
    for key in keys:
        base = root / key
        if not base.is_dir():
            continue
        for name in sorted(os.listdir(base)):
            meta = cfgmod.read_json(base / name / "meta.json", None) if REPORT_DIR_RE.match(name) else None
            if meta:
                out.append({"repo": key, "date": meta.get("date"), "sha": meta.get("sha"),
                            "depth": meta.get("depth"), "path": str(base / name),
                            "has_report": (base / name / "report.md").is_file()})
    return {"reports": out}


def _load_meta(rdir):
    rdir = Path(rdir)
    meta = cfgmod.read_json(rdir / "meta.json", None)
    if not meta:
        raise UsageError("not a report directory (meta.json missing)")
    return rdir, meta


# ---------- markdown parsing ----------

def _heading_map(language_set):
    m = {}
    for lang in language_set:
        for sid, title in HEADINGS.get(lang, {}).items():
            m.setdefault(title.casefold(), sid)
    return m


def parse_sections(text, hmap):
    """Return (sections, headings): sections = {id: [(lineno, line)]} outside code fences."""
    sections, headings = {}, []
    cur, in_fence = None, False
    for i, line in enumerate(text.splitlines(), 1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            if cur:
                sections.setdefault(cur, []).append((i, line))
            continue
        if not in_fence:
            m = HEADING_RE.match(line)
            if m:
                level, title = len(m.group(1)), m.group(2)
                headings.append((i, level, title))
                if level == 1:
                    cur = "title"
                    sections.setdefault("title", [])
                    continue
                if level == 2:
                    cur = hmap.get(title.casefold(), f"other:{title}")
                    sections.setdefault(cur, [])
                    continue
        if cur:
            sections.setdefault(cur, []).append((i, line))
    return sections, headings


def _has_known_ext(name):
    if name in KNOWN_NAMES:
        return True
    if "." not in name.lstrip("."):
        return name.startswith(".") and name[1:] in KNOWN_EXT
    return name.rsplit(".", 1)[-1].lower() in KNOWN_EXT


def iter_citations(lines, tree=None):
    """Yield (lineno, token, path, start, end) for path-like backtick spans.

    `tree` (a set of file paths at the pinned sha) additionally makes any exact path or
    directory of the repository count as a citation. Absolute paths yield path "/..." so the
    checker can reject them.
    """
    dirs = None
    if tree:
        dirs = {"/".join(p.split("/")[:i]) for p in tree for i in range(1, p.count("/") + 1)}
    in_fence = False
    for no, line in lines:
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for span in SPAN_RE.findall(line):
            for piece in re.split(r"[,;]\s+", span.strip()):
                am = ABS_RE.match(piece)
                if am and (am.group("path").split("/")[0] in SYSTEM_ROOTS
                           or _has_known_ext(am.group("path").rsplit("/", 1)[-1])):
                    yield no, piece, "/" + am.group("path"), None, None
                    continue
                m = CITE_RE.match(piece)
                if not m:
                    continue
                path = m.group("path")
                segs = path.rstrip("/").split("/")
                if ".." in segs:
                    yield no, piece, path, None, None
                    continue
                if "." in segs:
                    continue
                bare = path.rstrip("/")
                name = segs[-1]
                has_line = bool(m.group("start"))
                exact = bool(tree) and (bare in tree or bare in dirs)
                if not (exact or (("/" in bare) and bare != name)):
                    if not _has_known_ext(name):
                        continue
                    if len(segs) == 1 and not has_line and name.lower() in NOT_PATHS:
                        continue
                elif "/" in bare and not exact and not tree and not _has_known_ext(name):
                    continue
                start = int(m.group("start")) if m.group("start") else None
                end = int(m.group("end")) if m.group("end") else start
                yield no, piece, bare, start, end


def tree_paths(clone, sha):
    """Set of every path in the pinned tree, read once."""
    res = codemap.git(clone, ["ls-tree", "-r", "--name-only", "-z", sha])
    if res.returncode != 0:
        return None
    return {p.decode("utf-8", "replace") for p in res.stdout.split(b"\0") if p}


class _BlobCache:
    def __init__(self, clone, sha):
        self.clone, self.sha, self.cache = str(clone), sha, {}

    def lines(self, path):
        """None if path is not a blob at sha, else its line count."""
        if path in self.cache:
            return self.cache[path]
        spec = f"{self.sha}:{path}"
        res = codemap.git(self.clone, ["cat-file", "-e", spec])
        count = None
        if res.returncode == 0:
            kind = codemap.git(self.clone, ["cat-file", "-t", spec]).stdout.decode().strip()
            if kind == "blob":
                data = codemap.git(self.clone, ["show", "--no-textconv", spec], timeout=60).stdout
                count = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
        self.cache[path] = count
        return count


# ---------- check ----------

def _claims_run(line, section):
    """True for a first-person claim, outside quotes, that kasif ran/installed the repository."""
    st = line.strip()
    if st.startswith(">"):
        return False
    if st.startswith("|") and ("[stated]" in st or section == "risks"):
        return False  # table rows labelled [stated] and the README-claims table
    return bool(RAN_RE.search(QUOTED_RE.sub(" ", line)))


def check_report(rdir, home=None):
    rdir, meta = _load_meta(rdir)
    rpath = rdir / "report.md"
    if not rpath.is_file():
        raise UsageError("report.md not found")
    text = rpath.read_text(encoding="utf-8")
    depth = meta.get("depth", "report")
    cfg = cfgmod.load(home)
    langs = {cfg["language"], meta.get("language") or cfg["language"]}
    hmap = _heading_map(langs)
    errors, warnings = [], []
    sections, headings = parse_sections(text, hmap)

    required = REQUIRED.get(depth, SECTION_ORDER)
    for sid in required:
        if sid not in sections:
            want = "# <owner>/<repo>" if sid == "title" else "## " + " | ".join(
                sorted({HEADINGS[l][sid] for l in langs if l in HEADINGS}))
            errors.append(f"missing heading: {want}")
    seen = [sid for _, lvl, t in headings
            for sid in ([("title" if lvl == 1 else hmap.get(t.casefold()))] if lvl <= 2 else [])
            if sid in SECTION_ORDER]
    firsts = list(dict.fromkeys(seen))
    idx = [SECTION_ORDER.index(s) for s in firsts]
    for a, b in zip(idx, idx[1:]):
        if b < a:
            errors.append(f"heading out of order: '{SECTION_ORDER[b]}' appears before '{SECTION_ORDER[a]}'")
            break

    clone = meta.get("repo_path")
    sha = meta.get("sha")
    blobs = tree = dirs = None
    if clone and os.path.isdir(clone) and sha and SHA_RE.match(sha):
        tree = tree_paths(clone, sha)
        if tree is not None:
            dirs = {"/".join(p.split("/")[:i]) for p in tree for i in range(1, p.count("/") + 1)}
            blobs = _BlobCache(clone, sha)
    if blobs is None:
        warnings.append("clone not available: citations were not verified")

    stats = {"words": len(re.findall(r"\S+", text)), "citations": 0, "citations_verified": 0,
             "labels": {"observed": 0, "stated": 0, "inferred": 0}, "sections": {}}
    reported_bad = set()
    for sid, lines in sections.items():
        if sid.startswith("other:"):
            continue
        body = "\n".join(l for _, l in lines)
        labels = LABEL_RE.findall(body)
        cites = list(iter_citations(lines, tree)) if sid != "appendix" else []
        stats["sections"][sid] = {"citations": len(cites), "labels": len(labels)}
        for lb in labels:
            stats["labels"][lb] += 1
        stats["citations"] += len(cites)
        if sid in LABELLED and sid in required:
            if not labels:
                errors.append(f"section '{sid}' has no [observed]/[stated]/[inferred] label")
            if len(cites) < 2:
                warnings.append(f"section '{sid}' has fewer than 2 citations")
        if sid in ("architecture", "methods") and labels:
            ratio = labels.count("inferred") / len(labels)
            if ratio > 0.4:
                warnings.append(f"section '{sid}': {round(ratio * 100)}% of labels are [inferred] (limit 40%)")
        for no, token, path, start, end in cites:
            if path.startswith("/"):
                errors.append(f"line {no}: absolute path in report: {token}")
            elif ".." in path.split("/"):
                errors.append(f"line {no}: path outside the repository: {token}")
        if blobs:
            for no, token, path, start, end in cites:
                if path.startswith("/") or ".." in path.split("/"):
                    continue
                if path in tree:
                    n = blobs.lines(path) if start is not None else 0
                    if n is None:
                        errors.append(f"line {no}: cited path is not a file at {sha[:8]}: {path}")
                    elif start is not None and (end or start) > n:
                        errors.append(f"line {no}: cited line {end or start} beyond end of {path} ({n} lines)")
                    else:
                        stats["citations_verified"] += 1
                elif path in dirs and start is None:
                    stats["citations_verified"] += 1
                elif (path, no) not in reported_bad:
                    errors.append(f"line {no}: cited path not found at {sha[:8]}: {path}")
                    reported_bad.add((path, no))

    in_fence = False
    section_of = {}
    for sid, lines in sections.items():
        for no, _ in lines:
            section_of[no] = sid
    for no, line in enumerate(text.splitlines(), 1):
        for name, rx in SECRET_PATTERNS:
            m = rx.search(line)
            if m and not (name in PLACEHOLDER_CHECKED and sigmod.PLACEHOLDER.search(m.group(0))):
                errors.append(f"line {no}: secret value pattern ({name}); report secrets by path and type only")
        if FENCE_RE.match(line):
            in_fence = not in_fence
        elif not in_fence and _claims_run(line, section_of.get(no)):
            errors.append(f"line {no}: claims the repository was run/installed/built (never executed by kasif)")

    stands = [l for _, l in sections.get("stands", [])]
    for line in stands:
        s = line.strip()
        is_row = s.startswith("|") and not re.match(r"^\|[\s:|-]+\|?$", s)
        if (re.match(r"^([-*]|\d+[.)])\s+", s) or is_row) and not re.search(r"(?i)arxiv|doi|paper", s):
            if is_row and re.search(r"(?i)^\|\s*(peer|project|name|proje|ad)\b", s):
                continue
            if not ACTIVITY_RE.search(s):
                warnings.append(f"peer without activity numbers: {s[:60]}")

    limit = WORD_LIMIT.get(depth)
    if limit and stats["words"] > limit:
        warnings.append(f"report has {stats['words']} words (limit about {limit})")
    arch = "\n".join(l for _, l in sections.get("architecture", []))
    if arch.count("```mermaid") > 1:
        warnings.append("architecture has more than one Mermaid diagram")
    if "classDiagram" in arch:
        warnings.append("architecture uses a class diagram (use C4 level 1-3)")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "stats": stats}


# ---------- diff ----------

def _h_titles(rdir):
    p = Path(rdir) / "report.md"
    if not p.is_file():
        return None
    _, heads = parse_sections(p.read_text(encoding="utf-8"), {})
    return [t for _, lvl, t in heads if lvl in (2, 3)]


def _dep_names(signals):
    return {d for m in signals.get("manifests", []) for d in m.get("dependencies", [])}


def diff_report(rdir, home=None):
    rdir, meta = _load_meta(rdir)
    key = meta.get("repo") or report_key(meta["slug"])
    prev = _previous_dir(reports_root(home), key, rdir.name,
                         meta.get("created") or meta.get("date") or "")
    if not prev:
        return {"previous": None, "note": "no previous report for this repository"}
    prev = Path(prev)
    pmeta = cfgmod.read_json(prev / "meta.json", {})
    new_sig = cfgmod.read_json(rdir / "signals.json", {}) or {}
    old_sig = cfgmod.read_json(prev / "signals.json", {}) or {}
    commits = None
    clone = meta.get("repo_path")
    if clone and os.path.isdir(clone) and pmeta.get("sha") and meta.get("sha"):
        res = codemap.git(clone, ["rev-list", "--count", f"{pmeta['sha']}..{meta['sha']}"])
        if res.returncode == 0:
            commits = int(res.stdout.decode().strip() or 0)
    old_t = {d["id"]: d.get("label", d["id"]) for d in old_sig.get("detections", [])}
    new_t = {d["id"]: d.get("label", d["id"]) for d in new_sig.get("detections", [])}
    old_d, new_d = _dep_names(old_sig), _dep_names(new_sig)
    ost, nst = old_sig.get("status", {}), new_sig.get("status", {})
    status = {k: {"from": ost.get(k), "to": nst.get(k)}
              for k in ("archived", "deprecated_hint", "successor_hint") if ost.get(k) != nst.get(k)}
    oh, nh = _h_titles(prev), _h_titles(rdir)
    out = {
        "previous": str(prev), "sha_from": pmeta.get("sha"), "sha_to": meta.get("sha"),
        "date_from": pmeta.get("date"), "date_to": meta.get("date"), "commits": commits,
        "technologies_added": sorted(set(new_t) - set(old_t)),
        "technologies_removed": sorted(set(old_t) - set(new_t)),
        "dependencies_added": sorted(new_d - old_d)[:50],
        "dependencies_removed": sorted(old_d - new_d)[:50],
        "status_changed": status,
        "headings_added": sorted(set(nh) - set(oh)) if oh is not None and nh is not None else None,
        "headings_removed": sorted(set(oh) - set(nh)) if oh is not None and nh is not None else None,
    }
    md = [f"# Changes since {pmeta.get('date')} ({str(pmeta.get('sha'))[:8]})", "",
          f"- Commits: {commits if commits is not None else 'unknown'}",
          f"- Range: `{str(out['sha_from'])[:8]}..{str(out['sha_to'])[:8]}`", ""]
    for title, val in (("Technologies added", out["technologies_added"]),
                       ("Technologies removed", out["technologies_removed"]),
                       ("Dependencies added", out["dependencies_added"]),
                       ("Dependencies removed", out["dependencies_removed"]),
                       ("Headings added", out["headings_added"] or []),
                       ("Headings removed", out["headings_removed"] or [])):
        md += [f"## {title}", ""] + ([f"- {v}" for v in val] or ["- none"]) + [""]
    if status:
        md += ["## Status changes", ""] + [f"- {k}: {v['from']} -> {v['to']}" for k, v in status.items()] + [""]
    cfgmod.write_text_atomic(rdir / "changes.md", "\n".join(md))
    out["changes_file"] = str(rdir / "changes.md")
    return out


# ---------- queue ----------

def _kebab(term):
    return re.sub(r"[^a-z0-9]+", "-", term.lower()).strip("-")[: profmod.MAX_ID].strip("-")


def _glossary_terms(lines):
    rows = [l.strip() for _, l in lines]
    terms = []
    for i, s in enumerate(rows):
        if not s:
            continue
        if s.startswith("|"):
            if re.match(r"^\|[\s:|-]+\|?$", s):
                continue
            if i + 1 < len(rows) and re.match(r"^\|[\s:|-]+\|?$", rows[i + 1]):
                continue
            cell = s.strip("|").split("|")[0]
        elif re.match(r"^([-*]|\d+[.)])\s+", s):
            cell = re.sub(r"^([-*]|\d+[.)])\s+", "", s)
        else:
            continue
        m = re.search(r"\*\*(.+?)\*\*", cell) or re.search(r"`([^`]+)`", cell)
        term = m.group(1) if m else re.split(r"\s[:\u2013\u2014-]\s|:", cell)[0]
        term = re.sub(r"[*_`]", "", term).strip()
        if term:
            terms.append(term)
    return terms


def build_queue(rdir, home=None):
    rdir, meta = _load_meta(rdir)
    signals = cfgmod.read_json(rdir / "signals.json", {}) or {}
    concepts = profmod.load_concepts(home)
    prof = profmod.load(home)
    items, seen = [], set()

    def add(cid, label, category, source, count, summary):
        level = profmod.level_of(prof, cid)
        if cid in seen or not profmod.below_can_explain(level):
            return
        seen.add(cid)
        items.append({"id": cid, "label": label, "category": category, "source": source,
                      "evidence_count": count, "level": level, "summary": summary})

    rp = rdir / "report.md"
    if rp.is_file():
        hmap = _heading_map(set(HEADINGS))
        sections, _ = parse_sections(rp.read_text(encoding="utf-8"), hmap)
        by_label = {v.get("label", "").casefold(): k for k, v in concepts.items()}
        for term in _glossary_terms(sections.get("glossary", [])):
            cid = term if term in concepts else by_label.get(term.casefold()) or _kebab(term)
            if not profmod.valid_id(cid):
                continue
            c = concepts.get(cid, {})
            add(cid, c.get("label") or term, c.get("category"), "glossary", 0, c.get("summary"))
    # The glossary is ordered by how central a concept is to this project; detections follow,
    # most evidence first (a test runner seen in many files is rarely what to learn first).
    dets = sorted(signals.get("detections", []),
                  key=lambda d: (-len(d.get("evidence", [])), d.get("id", "")))
    for d in dets:
        c = concepts.get(d["id"], {})
        add(d["id"], c.get("label") or d.get("label") or d["id"], c.get("category") or d.get("category"),
            "detection", len(d.get("evidence", [])), c.get("summary"))
    return {"queue": items}


# ---------- lab ----------

def make_lab(concept_id, home=None):
    profmod.check_id(concept_id)
    path = cfgmod.home_path(home) / "lab" / concept_id
    path.mkdir(parents=True, exist_ok=True)
    return {"concept": concept_id, "path": str(path)}
