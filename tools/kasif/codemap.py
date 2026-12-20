"""Code map: ranked source files with top-level definitions, within a token budget.

All repository content is read from git objects at the pinned sha; the working
tree is never read and nothing from the repository is executed.
"""
import ast
import os
import re
import subprocess
from collections import Counter

from . import fetch

GIT_TIMEOUT = 60
BUDGET_TOKENS = {"report": 2500, "deep": 6000}
CHARS_PER_TOKEN = 4
MAX_FILE_BYTES = 300_000
MAX_DEFS = 12

SKIP_DIRS = {
    "node_modules", "vendor", "dist", "build", ".venv", "venv", "target", ".git",
    "__pycache__", ".tox", "site-packages", "third_party", ".next", "coverage",
}
CODE_EXT = {
    ".py": "python", ".js": "js", ".jsx": "js", ".mjs": "js", ".cjs": "js",
    ".ts": "ts", ".tsx": "ts", ".go": "go", ".rs": "rust", ".java": "jvm",
    ".kt": "jvm", ".scala": "jvm", ".swift": "other", ".rb": "other",
    ".php": "other", ".cs": "other", ".c": "other", ".h": "other",
    ".cpp": "other", ".cc": "other", ".hpp": "other", ".dart": "other",
    ".lua": "other", ".ex": "other", ".exs": "other",
}
GENERATED = re.compile(r"(\.min\.js$|_pb2(_grpc)?\.py$|\.pb\.go$|\.generated\.|\.d\.ts$)")

GENERIC_DEF = re.compile(
    r"^[ \t]{0,4}(?:(?:public|private|protected|internal|open|abstract|final|data|"
    r"sealed|static|export|default|async|pub(?:\([^)]*\))?)\s+)*"
    r"(class|interface|struct|enum|trait|protocol|object|record|fun|func|fn|def|function|type)\*?\s+"
    r"([A-Za-z_$][\w$]*)", re.M)
GO_METHOD = re.compile(r"^func\s+\([^)]*\)\s*(\w+)", re.M)
JS_EXPORT = re.compile(r"^export\s+(?:default\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)", re.M)


def git(clone, args, *, timeout=GIT_TIMEOUT, input_bytes=None):
    """Read-only, hardened git call in a kasif clone (bytes output, no lazy fetches)."""
    return subprocess.run(fetch.git_argv(clone, args), capture_output=True, timeout=timeout,
                          env=fetch.git_env(), input=input_bytes, check=False)


def list_tree(clone, sha):
    """Return [(path, size)] for regular blobs at sha, vendored dirs skipped."""
    res = git(clone, ["ls-tree", "-r", "-l", "-z", sha])
    out = []
    if res.returncode != 0:
        return out
    for rec in res.stdout.split(b"\0"):
        if not rec or b"\t" not in rec:
            continue
        meta, _, raw = rec.partition(b"\t")
        parts = meta.split()
        if len(parts) < 4 or parts[1] != b"blob" or parts[0] == b"120000":
            continue
        path = raw.decode("utf-8", "replace")
        if any(seg in SKIP_DIRS for seg in path.split("/")[:-1]):
            continue
        try:
            size = int(parts[3])
        except ValueError:
            size = 0
        out.append((path, size))
    return out


def read_blobs(clone, sha, paths):
    """Batch-read blob contents via cat-file --batch. Returns {path: bytes}."""
    if not paths:
        return {}
    req = b"".join(f"{sha}:{p}\n".encode("utf-8") for p in paths)
    res = git(clone, ["cat-file", "--batch"], input_bytes=req, timeout=120)
    data, pos, out = res.stdout, 0, {}
    for p in paths:
        nl = data.find(b"\n", pos)
        if nl < 0:
            break
        header = data[pos:nl].split()
        pos = nl + 1
        if len(header) == 3 and header[1] == b"blob":
            size = int(header[2])
            out[p] = data[pos:pos + size]
            pos += size + 1
    return out


def churn_counts(clone, sha, commits=200):
    res = git(clone, ["log", "-n", str(commits), "--no-renames", "--name-only", "--pretty=format:", sha])
    if res.returncode != 0:
        return Counter()
    return Counter(l for l in res.stdout.decode("utf-8", "replace").splitlines() if l)


def _python_defs(text):
    tree = ast.parse(text)
    defs = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods = [n.name for n in node.body
                       if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                       and not n.name.startswith("__")][:6]
            defs.append(f"class {node.name}" + (f"[{', '.join(methods)}]" if methods else ""))
        elif isinstance(node, ast.AsyncFunctionDef):
            defs.append(f"async def {node.name}")
        elif isinstance(node, ast.FunctionDef):
            defs.append(f"def {node.name}")
    return defs


def _regex_defs(text, lang):
    found = []
    for m in GENERIC_DEF.finditer(text):
        found.append((m.start(), f"{m.group(1)} {m.group(2)}"))
    if lang == "go":
        for m in GO_METHOD.finditer(text):
            found.append((m.start(), f"method {m.group(1)}"))
    if lang in ("js", "ts"):
        for m in JS_EXPORT.finditer(text):
            found.append((m.start(), f"export {m.group(1)}"))
    found.sort()
    seen, out = set(), []
    for _, d in found:
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def definitions(path, content):
    lang = CODE_EXT.get(os.path.splitext(path)[1].lower())
    if lang is None or content is None:
        return []
    text = content.decode("utf-8", "replace")
    if lang == "python":
        try:
            return _python_defs(text)[:MAX_DEFS]
        except (SyntaxError, ValueError, RecursionError):
            pass
    return _regex_defs(text, lang)[:MAX_DEFS]


def is_source(path):
    return (os.path.splitext(path)[1].lower() in CODE_EXT) and not GENERATED.search(path)


def _tree_lines(paths, depth):
    counts = Counter()
    for p in paths:
        parts = p.split("/")[:-1]
        for i in range(1, min(len(parts), depth) + 1):
            counts["/".join(parts[:i])] += 1
    lines = [f"- ./ ({len(paths)} files)"]
    for d in sorted(counts):
        level = d.count("/")
        lines.append(f"{'  ' * (level + 1)}- {d.rsplit('/', 1)[-1]}/ ({counts[d]} files)")
    return lines


def rank_files(tree, signals, churn):
    signals = signals or {}
    ev, tags = Counter(), {}
    for det in signals.get("detections", []):
        for e in det.get("evidence", []):
            ev[e.get("path")] += 1
            tags.setdefault(e.get("path"), set()).add(det.get("id"))
    entry = {e.get("path") for e in signals.get("entrypoints", [])}
    prompt = {e.get("path") for e in signals.get("prompts", [])}
    loop = {e.get("path") for e in signals.get("agent_loop_candidates", [])}
    ranked = []
    for path, size in tree:
        special = path in ev or path in entry or path in prompt or path in loop
        if not (is_source(path) or special):
            continue
        key = (min(ev.get(path, 0), 50), int(path in entry), int(path in prompt),
               int(path in loop), min(size // 1024, 200), churn.get(path, 0))
        label = []
        if path in entry:
            label.append("entrypoint")
        if path in prompt:
            label.append("prompt")
        if path in loop:
            label.append("agent-loop")
        label += sorted(t for t in tags.get(path, ()) if t)
        ranked.append((key, path, size, label))
    ranked.sort(key=lambda r: (tuple(-x for x in r[0]), r[1]))
    return ranked


def build(clone, sha, signals, depth, max_files=400):
    """Return codemap markdown, or None for card depth."""
    budget_tokens = BUDGET_TOKENS.get(depth)
    if budget_tokens is None:
        return None
    budget = budget_tokens * CHARS_PER_TOKEN
    tree = list_tree(clone, sha)
    paths = [p for p, _ in tree]
    head = [f"# Code map @ {sha[:8]}", "",
            f"Files: {len(paths)}. Budget about {budget_tokens} tokens ({depth}).", "",
            "## Directory tree", ""]
    tree_cap = int(budget * 0.35)
    for d in (3, 2, 1):
        tl = _tree_lines(paths, d)
        if sum(len(l) + 1 for l in tl) <= tree_cap or d == 1:
            break
    while tl and sum(len(l) + 1 for l in tl) > tree_cap:
        tl.pop()
    body_head = "\n".join(head + tl + ["", "## Ranked files", ""]) + "\n"
    remaining = budget - len(body_head)

    ranked = rank_files(tree, signals, churn_counts(clone, sha))[:max_files]
    want = [p for _, p, s, _ in ranked if is_source(p) and s <= MAX_FILE_BYTES][:max_files]
    contents = read_blobs(clone, sha, want)
    lines, shown = [], 0
    for _, path, size, label in ranked:
        defs = definitions(path, contents.get(path))
        nlines = contents[path].count(b"\n") + 1 if path in contents else None
        meta = ", ".join(([f"{nlines} lines"] if nlines else [f"{size} bytes"]) + label)
        line = f"- `{path}` ({meta})" + (": " + "; ".join(defs) if defs else "")
        if len(line) + 1 > remaining:
            break
        lines.append(line)
        remaining -= len(line) + 1
        shown += 1
    omitted = len(ranked) - shown
    tail = f"\n_{omitted} more ranked files omitted by the budget._\n" if omitted > 0 else ""
    return body_head + "\n".join(lines) + "\n" + tail
