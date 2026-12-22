"""The site: a front page with every exploration, newest first, and the side list on every article.

Everything shown comes from report.md, meta.json and the article JSON, which hold text derived from untrusted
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

ASSETS = Path(__file__).resolve().parent / "assets"
NAV_OPEN, NAV_CLOSE = "<!--kasif:nav-->", "<!--/kasif:nav-->"
LABELS = {
    "en": {"site": "The Logbook", "tagline": "Open-source projects in plain words", "past": "Explorations",
           "search": "Search", "report_only": "report only", "older": "earlier",
           "empty": "Nothing here yet. Run /kasif:explore <repo>."},
    "tr": {"site": "Seyir Defteri", "tagline": "Açık kaynak projeler, sade bir dille", "past": "Araştırmalar",
           "search": "Ara", "report_only": "yalnızca rapor", "older": "önceki",
           "empty": "Henüz yazı yok. /kasif:explore <repo> ile başla."},
}

LABEL_RE = re.compile(r"\s*\[(observed|stated|inferred|gözlendi|beyan|çıkarım)\]", re.I)
CITE_RE = re.compile(r"\s*\(?`[^`\n]*[./][^`\n]*`\)?")
SUMMARY_MAX = 320
CARD_MAX = 6
PAGE_RE = re.compile(r"^(report(\.[a-z]{2})?|article\.[a-z]{2})\.html$")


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
    articles = {}
    for n in pages:
        if n.startswith("article."):
            try:
                art = cfgmod.read_json(run_dir / n.replace(".html", ".json"), None)
            except cfgmod.UsageError:
                art = None
            if isinstance(art, dict):
                articles[n] = {k: art[k] for k in ("project", "topic", "title", "dek") if isinstance(art.get(k), str)}
    return {"title": title, "articles": articles, "summary": summary, "card": card, "pages": pages,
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


def site_name(cfg, lang):
    return cfg.get("site_name") or LABELS[lang]["site"]


def _entry(group, lang):
    """What the site shows for one project: its newest article, else its newest long page, else report.md."""
    runs = group["runs"]
    names = [f"article.{lang}.html"] + [f"article.{x}.html" for x in LABELS if x != lang]
    for run in runs:
        for n in names:
            if n in run["pages"]:
                art = run["articles"].get(n, {})
                return {"run": run, "href": f"{run['rel']}/{n}", "kind": "article",
                        "project": art.get("project") or group["name"].split("/")[-1],
                        "topic": art.get("topic") or "", "title": art.get("title") or group["name"],
                        "dek": art.get("dek") or run["summary"]}
    for run in runs:
        long = [n for n in (f"report.{lang}.html", *run["pages"]) if n in run["pages"]]
        target = long[0] if long else "report.md" if run["has_report"] else None
        if target:
            return {"run": run, "href": f"{run['rel']}/{target}", "kind": "report",
                    "project": group["name"].split("/")[-1], "topic": "", "title": group["name"],
                    "dek": run["summary"]}
    return None


def nav(repos, lang, name, prefix="", current=None):
    """Side list, the same on every page; `prefix` leads from the page to the data home."""
    L = LABELS[lang]
    items = []
    for g in repos:
        e = _entry(g, lang)
        if not e:
            continue
        cur = ' aria-current="page"' if e["href"] == current else ""
        sub = " · ".join(x for x in (e["topic"] or (L["report_only"] if e["kind"] == "report" else ""),
                                     e["run"]["meta"].get("date") or "") if x)
        hay = " ".join([g["name"], e["project"], e["topic"], e["title"], e["dek"]]).lower()
        items.append(f'<li data-hay="{_e(hay)}"><a href="{_e(prefix + e["href"])}"{cur}><b>{_e(e["project"])}</b>'
                     f'<span>{_e(sub)}</span></a></li>')
    return (f'<a class="site" href="{_e(prefix)}library.html">{_e(name)}</a><p class="tagline">{_e(L["tagline"])}</p>'
            f'<h2 id="past">{_e(L["past"])}</h2>'
            f'<input id="q" type="search" placeholder="{_e(L["search"])}" aria-label="{_e(L["search"])}" autocomplete="off">'
            f'<ul>{"".join(items)}</ul>')


def shell(lang, title, nav_html, main):
    css = (ASSETS / "site.css").read_text(encoding="utf-8")
    return (f'<!DOCTYPE html>\n<html lang="{_e(lang)}">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data:; "
            "style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">\n"
            f"<title>{_e(title)}</title>\n<style>\n{css}</style>\n</head>\n<body>\n"
            f'<nav class="side" aria-label="{_e(LABELS[lang]["past"])}">{NAV_OPEN}{nav_html}{NAV_CLOSE}</nav>\n'
            f"<main>\n{main}\n</main>\n<script>{JS}</script>\n</body>\n</html>\n")


def render(repos, lang="en", name=None):
    """Front page: one entry per project, newest first; older runs of a project stay reachable."""
    L = LABELS[lang]
    name = name or L["site"]
    out = [f'<header class="front"><h1>{_e(name)}</h1><p class="dek">{_e(L["tagline"])}</p></header>']
    entries = [(g, _entry(g, lang)) for g in repos]
    if not any(e for _, e in entries):
        out.append(f'<p class="empty">{_e(L["empty"])}</p>')
    for g, e in entries:
        if not e:
            continue
        topic = e["topic"] or (L["report_only"] if e["kind"] == "report" else "")
        out.append(f'<section class="teaser"><p class="topic">{_e(topic)}</p>'
                   f'<h2><a href="{_e(e["href"])}">{_e(e["title"])}</a></h2><p>{_e(e["dek"])}</p>'
                   f'<p class="meta">{_e(g["name"])} · {_e(e["run"]["meta"].get("date"))}')
        old = []
        for r in g["runs"]:
            if r is e["run"]:
                continue
            page = next((n for n in r["pages"] if n.startswith("article.")), None) or \
                (r["pages"][0] if r["pages"] else "report.md" if r["has_report"] else None)
            if page:
                old.append(f'<a href="{_e(r["rel"])}/{_e(page)}">{_e(r["meta"].get("date") or r["name"][:10])}</a>')
        if old:
            out.append(f' · {_e(L["older"])}: {", ".join(old)}')
        out.append("</p></section>")
    return shell(lang, name, nav(repos, lang, name), "\n".join(out))


def _refresh_nav(home_p, repos, lang, name):
    """Rewrite the side list of every article, so an old one also lists newer ones."""
    done = 0
    for g in repos:
        for r in g["runs"]:
            for n in r["pages"]:
                if not n.startswith("article."):
                    continue
                path = home_p / r["rel"] / n
                text = path.read_text(encoding="utf-8")
                a, b = text.find(NAV_OPEN), text.find(NAV_CLOSE)
                if a < 0 or b < a:
                    continue
                new = text[:a + len(NAV_OPEN)] + nav(repos, lang, name, "../../../", f"{r['rel']}/{n}") + text[b:]
                if new != text:
                    cfgmod.write_text_atomic(path, new)
                done += 1
    return done


def build(home=None):
    home_p = cfgmod.home_path(home)
    cfg = cfgmod.load(home)
    lang = cfgmod.page_language(cfg)
    name = site_name(cfg, lang)
    repos = collect(home)
    path = home_p / "library.html"
    cfgmod.write_text_atomic(path, render(repos, lang, name))
    return {"path": str(path), "site": name, "repos": len(repos), "reports": sum(len(g["runs"]) for g in repos),
            "articles": _refresh_nav(home_p, repos, lang, name)}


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


JS = """
const q=document.getElementById('q');
q.addEventListener('input',()=>{const v=q.value.trim().toLowerCase();
document.querySelectorAll('.side li').forEach(a=>{a.hidden=v&&!a.dataset.hay.includes(v);});});
"""
