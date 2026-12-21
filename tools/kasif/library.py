"""Library page: one HTML page listing every report under the data home, newest first.

Everything shown comes from report.md and meta.json, which hold text derived from untrusted
repositories, so every value is HTML-escaped and links point only at files inside the run dir.
"""
import html
import os
import re
import subprocess
import sys
from pathlib import Path

from . import config as cfgmod
from . import report as rep

LABELS = {
    "en": {"title": "kaşif library", "lede": "Every exploration, newest first. Open a page to read it again.",
           "search": "Filter by name, language or word", "run": "run", "runs": "runs", "latest": "latest",
           "page": "Visual page", "md": "report.md", "no_report": "no report written",
           "depth": "depth", "empty": "No reports yet. Run /kasif:explore <repo>.",
           "repos": "projects", "reports": "reports"},
    "tr": {"title": "kaşif kütüphanesi", "lede": "Tüm incelemeler, en yenisi üstte. Tekrar okumak için bir sayfa aç.",
           "search": "Ada, dile ya da kelimeye göre süz", "run": "tarama", "runs": "tarama", "latest": "en son",
           "page": "Görsel sayfa", "md": "report.md", "no_report": "rapor yazılmamış",
           "depth": "derinlik", "empty": "Henüz rapor yok. /kasif:explore <repo> ile başla.",
           "repos": "proje", "reports": "rapor"},
}

LABEL_RE = re.compile(r"\s*\[(observed|stated|inferred|gözlendi|beyan|çıkarım)\]", re.I)
CITE_RE = re.compile(r"\s*\(?`[^`\n]*[./][^`\n]*`\)?")
SUMMARY_MAX = 320
CARD_MAX = 6
PAGE_RE = re.compile(r"^report(\.[a-z]{2})?\.html$")


def repo_name(key, title=None):
    if title:
        return title
    parts = key.split("__")
    return "/".join(parts[1:]) if len(parts) > 1 else key


def _clean(text):
    text = CITE_RE.sub("", LABEL_RE.sub("", text))
    text = re.sub(r"`([^`\n]*)`", r"\1", text).replace("`", "")
    text = re.sub(r"\*\*|__", "", text)
    text = re.sub(r"\(\s*\)", "", text)
    return re.sub(r"\s+([.,;:)])", r"\1", re.sub(r"\s+", " ", text)).strip().rstrip(" ,;")


def _summary(lines, heads):
    start = None
    for i, line in enumerate(lines):
        if line.startswith("## ") and line[3:].strip() in heads:
            start = i + 1
            break
    if start is None:
        return ""
    para = []
    for line in lines[start:]:
        s = line.strip()
        if s.startswith("#"):
            break
        if not s:
            if para:
                break
            continue
        if s.startswith(("|", "```")):
            if para:
                break
            continue
        para.append(s.lstrip("-* "))
    text = _clean(" ".join(para))
    if len(text) > SUMMARY_MAX:
        text = text[:SUMMARY_MAX].rsplit(" ", 1)[0] + " …"
    return text


def _card(lines):
    rows = []
    for line in lines[:40]:
        s = line.strip()
        if not s.startswith("|"):
            if rows:
                break
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 2 or set(cells[0]) <= set("-: ") or cells[0].lower() in ("field", "alan"):
            continue
        rows.append((_clean(cells[0]), _clean(cells[1])))
        if len(rows) >= CARD_MAX:
            break
    return rows


def read_run(run_dir):
    run_dir = Path(run_dir)
    meta = cfgmod.read_json(run_dir / "meta.json", None) or {}
    md = run_dir / "report.md"
    title, summary, card = None, "", []
    if md.is_file():
        lines = md.read_text(encoding="utf-8", errors="replace").splitlines()
        if lines and lines[0].startswith("# "):
            title = lines[0][2:].strip()
        heads = {h["what"] for h in rep.HEADINGS.values()}
        summary = _summary(lines, heads)
        card = _card(lines)
    pages = sorted(n for n in os.listdir(run_dir) if PAGE_RE.match(n) and (run_dir / n).is_file())
    return {"title": title, "summary": summary, "card": card, "pages": pages,
            "has_report": md.is_file(), "meta": meta}


def collect(home=None):
    root = rep.reports_root(home)
    repos = []
    if not root.is_dir():
        return repos
    for key in sorted(os.listdir(root)):
        base = root / key
        if not base.is_dir() or not rep.SLUG_RE.match(key):
            continue
        runs = []
        for name in os.listdir(base):
            if rep.REPORT_DIR_RE.match(name) and (base / name / "meta.json").is_file():
                r = read_run(base / name)
                r["name"] = name
                r["rel"] = f"reports/{key}/{name}"
                runs.append(r)
        if not runs:
            continue
        runs.sort(key=lambda r: (r["meta"].get("created") or r["meta"].get("date") or "", r["name"]),
                  reverse=True)
        title = next((r["title"] for r in runs if r["title"]), None)
        repos.append({"key": key, "name": repo_name(key, title), "runs": runs})
    repos.sort(key=lambda g: g["runs"][0]["meta"].get("created") or "", reverse=True)
    return repos


def _e(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def render(repos, lang="en"):
    L = LABELS.get(lang, LABELS["en"])
    n_runs = sum(len(g["runs"]) for g in repos)
    out = [f"""<!DOCTYPE html>
<html lang="{_e(lang)}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_e(L['title'])}</title>
<style>{CSS}</style></head><body>
<header><h1>{_e(L['title'])}</h1><p class="lede">{_e(L['lede'])}</p>
<p class="count">{len(repos)} {_e(L['repos'])} · {n_runs} {_e(L['reports'])}</p>
<input id="q" type="search" placeholder="{_e(L['search'])}" aria-label="{_e(L['search'])}" autocomplete="off"></header>
<main id="list">"""]
    if not repos:
        out.append(f'<p class="empty">{_e(L["empty"])}</p>')
    for g in repos:
        latest = g["runs"][0]
        hay = " ".join([g["name"], latest["summary"]] + [v for _, v in latest["card"]]).lower()
        out.append(f'<article class="repo" data-hay="{_e(hay)}">')
        out.append(f'<h2>{_e(g["name"])} <span class="n">{len(g["runs"])} {_e(L["run"] if len(g["runs"]) == 1 else L["runs"])}</span></h2>')
        if latest["summary"]:
            out.append(f'<p class="sum">{_e(latest["summary"])}</p>')
        if latest["card"]:
            out.append('<dl class="card">' + "".join(
                f"<div><dt>{_e(k)}</dt><dd>{_e(v)}</dd></div>" for k, v in latest["card"]) + "</dl>")
        out.append('<ol class="runs">')
        for i, r in enumerate(g["runs"]):
            m = r["meta"]
            sha = (m.get("sha") or "")[:8]
            links = [f'<a class="btn" href="{_e(r["rel"])}/{_e(p)}">{_e(L["page"])}'
                     f'{" (" + _e(p.split(".")[1]) + ")" if p.count(".") == 2 else ""}</a>' for p in r["pages"]]
            if r["has_report"]:
                links.append(f'<a href="{_e(r["rel"])}/report.md">{_e(L["md"])}</a>')
            else:
                links.append(f'<span class="muted">{_e(L["no_report"])}</span>')
            tag = f' <span class="tag">{_e(L["latest"])}</span>' if i == 0 else ""
            out.append(f'<li><span class="date">{_e(m.get("date") or r["name"][:10])}</span>'
                       f'<code>{_e(sha)}</code><span class="muted">{_e(L["depth"])}: {_e(m.get("depth"))}'
                       f' · {_e(m.get("language"))}</span>{tag}<span class="links">{" ".join(links)}</span></li>')
        out.append("</ol></article>")
    out.append(f"</main><script>{JS}</script></body></html>\n")
    return "\n".join(out)


def build(home=None):
    home_p = cfgmod.home_path(home)
    cfg = cfgmod.load(home)
    repos = collect(home)
    path = home_p / "library.html"
    cfgmod.write_text_atomic(path, render(repos, cfg.get("language", "en")))
    return {"path": str(path), "repos": len(repos), "reports": sum(len(g["runs"]) for g in repos)}


def open_in_browser(path):
    """Open a page this tool wrote (never a repo path) with the platform's opener; argv only, no shell."""
    if sys.platform == "darwin":
        argv = ["open", str(path)]
    elif os.name == "nt":
        argv = ["explorer", str(path)]
    else:
        argv = ["xdg-open", str(path)]
    try:
        return subprocess.run(argv, timeout=15, check=False,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


CSS = """
:root{--bg:#fbfaf7;--fg:#1d1d1b;--mut:#6b6a66;--line:#e4e1da;--card:#fff;--acc:#257de0}
@media (prefers-color-scheme:dark){:root{--bg:#141413;--fg:#ecebe6;--mut:#9c9a93;--line:#2c2b28;--card:#1c1c1a;--acc:#338ced}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 -apple-system,system-ui,Segoe UI,sans-serif}
header,main{max-width:880px;margin:0 auto;padding:0 20px}header{padding-top:40px}
h1{font-size:30px;margin:0 0 4px}.lede{color:var(--mut);margin:0}.count{color:var(--mut);font-size:14px}
#q{width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font:inherit;margin:8px 0 24px}
.repo{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin-bottom:16px}
.repo h2{font-size:20px;margin:0 0 6px}.n{font-size:13px;font-weight:400;color:var(--mut)}
.sum{margin:0 0 10px}.card{display:flex;flex-wrap:wrap;gap:6px 18px;margin:0 0 10px;font-size:13px}
.card div{display:flex;gap:6px}.card dt{color:var(--mut)}.card dd{margin:0}
.runs{list-style:none;padding:0;margin:0;border-top:1px solid var(--line)}
.runs li{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;padding:8px 0;border-bottom:1px solid var(--line);font-size:14px}
.runs li:last-child{border-bottom:0}.date{font-variant-numeric:tabular-nums;font-weight:600}
code{font-size:12px;color:var(--mut)}.muted{color:var(--mut)}
.tag{font-size:11px;border:1px solid var(--acc);color:var(--acc);border-radius:99px;padding:0 7px}
.links{margin-left:auto;display:flex;gap:12px}a{color:var(--acc)}
.btn{font-weight:600}.empty{color:var(--mut)}
"""

JS = """
const q=document.getElementById('q');
q.addEventListener('input',()=>{const v=q.value.trim().toLowerCase();
document.querySelectorAll('.repo').forEach(a=>{a.hidden=v&&!a.dataset.hay.includes(v);});});
"""
