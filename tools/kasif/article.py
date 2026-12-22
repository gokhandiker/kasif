"""Render an article JSON (written by the kasif editor agent) into a page of the site.

An article is a short, plain read: no labels and no citations inside the text. Its evidence is
the `sources` list at the end, verified against the pinned commit like every other citation.
Block rendering, escaping and citation checks are shared with publish.Renderer."""
import json
import math
import re
from pathlib import Path

from . import UsageError
from . import config as cfgmod
from . import library as site
from .publish import LANGS, MAX_JSON, Renderer, esc

BLOCKS = ("p", "h3", "list", "table", "flow", "code", "image")
MAX_WORDS = 1500
MAX_SOURCES = 10
WORDS_PER_MINUTE = 180
LABEL_RE = re.compile(r"\[(observed|stated|inferred)\]")
UI = {
    "en": {"read": "min read", "as_of": "based on the code of", "sources": "Sources", "commit": "commit",
           "deeper": "Full report with evidence", "long": "Long page",
           "footer": "Written from a read-only exploration; nothing from the repository was run."},
    "tr": {"read": "dakikalık okuma", "as_of": "koda bakılan tarih:", "sources": "Kaynaklar", "commit": "commit",
           "deeper": "Kanıtlı tam rapor", "long": "Uzun sayfa",
           "footer": "Salt okunur bir incelemeyle yazıldı; repodan hiçbir şey çalıştırılmadı."},
}


def json_path(rdir, lang):
    return Path(rdir) / f"article.{lang}.json"


def _strings(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k not in ("type", "path", "dark", "cite", "id", "direction"):
                yield from _strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _strings(v)
    elif isinstance(o, str):
        yield o


def word_count(article):
    return sum(len(s.split()) for s in _strings(article.get("sections") or []))


class ArticleRenderer(Renderer):
    BLOCKS = BLOCKS

    def code_or_cite(self, span):
        """In running text a repo path is an error; evidence belongs in `sources`."""
        before = self.citations
        out = super().code_or_cite(span)
        if self.in_text and self.citations > before:
            self.err(f"`{span}`: no repo citations inside the text, move it to 'sources'")
        return out

    def b_flow(self, b):
        up = b.get("direction", "down") == "up"
        if b.get("direction", "down") not in ("up", "down"):
            self.err("flow direction must be up or down")
        note = self.text(b, "note", req=False, maxlen=80)
        boxes = []
        for i in self.items(b, "items", 7):
            on = " on" if isinstance(i, dict) and i.get("accent") else ""
            boxes.append(f'<div class="box{on}"><b>{self.inline(self.text(i, "name", maxlen=80))}</b>'
                         f'{self.field(i, "text", req=False, maxlen=240)}</div>')
        arrow = "↑" if up else "↓"
        first = f'<div class="arr">{arrow}{" " + esc(note) if note else ""}</div>'
        out = boxes[:1]
        for n, box in enumerate(boxes[1:]):
            out += [first if n == 0 else f'<div class="arr">{arrow}</div>', box]
        cap = self.field(b, "caption", req=False, maxlen=300)
        return f'<figure>{"".join(out)}{f"<figcaption>{cap}</figcaption>" if cap else ""}</figure>'

    def b_code(self, b):
        self.in_text = False
        try:
            return super().b_code(b)
        finally:
            self.in_text = True

    def b_image(self, b):
        self.in_text = False
        try:
            return super().b_image(b)
        finally:
            self.in_text = True

    def render_article(self, art, extra_links, nav):
        self.in_text = True
        ui = UI[self.lang]
        if not isinstance(art, dict):
            raise UsageError("article JSON must be an object")
        if art.get("lang") != self.lang:
            self.err(f"article 'lang' must be {self.lang!r}")
        self.where = "head"
        title = self.text(art, "title", maxlen=120) or ""
        dek = self.text(art, "dek", maxlen=300) or ""
        self.text(art, "project", maxlen=60)
        topic = self.text(art, "topic", maxlen=40) or ""
        if any(LABEL_RE.search(s) for s in _strings(art)):
            self.err("no [observed]/[stated]/[inferred] labels in an article; say it in words where it matters")
        words = word_count(art)
        if words > MAX_WORDS:
            self.err(f"article has {words} words, at most {MAX_WORDS}")
        body = []
        for n, s in enumerate(self.items(art, "sections", 12), 1):
            self.where = f"section {n}"
            head = self.text(s, "title", req=n > 1, maxlen=120)
            blocks = [self.block(b) for b in self.items(s, "blocks", 20)]
            body.append((f"<h2>{esc(head)}</h2>" if head else "") + "".join(blocks))
        self.where, self.in_text = "sources", False
        src = []
        for s in self.items(art, "sources", MAX_SOURCES):
            text = self.text(s, "text", maxlen=160) or ""
            cite = self.text(s, "cite", maxlen=300)
            link = self.cite(cite.strip("`"), strict=True) if cite else None
            src.append(f"<li>{esc(text)}: {link or ''}</li>")
        sha = f"<code>{esc(self.sha[:8])}</code>"
        if self.base:
            sha = f'<a href="{esc(self.base["tree"])}" rel="noopener noreferrer">{sha}</a>'
        extra = " · ".join(f'<a href="{esc(h)}">{esc(ui[k])}</a>' for k, h in extra_links)
        minutes = max(1, math.ceil(words / WORDS_PER_MINUTE))
        main = (f'<article class="post"><p class="topic">{esc(topic)}</p><h1>{esc(title)}</h1><p class="dek">{esc(dek)}</p>'
                f'<p class="meta">{minutes} {esc(ui["read"])} · {esc(ui["as_of"])} {esc(str(self.meta.get("date", "")))}</p>\n'
                + "\n".join(body)
                + f'\n<footer class="src"><b>{esc(ui["sources"])}</b><ul>{"".join(src)}</ul>'
                f'<p>{esc(ui["commit"])} {sha}{" · " + extra if extra else ""}</p><p>{esc(ui["footer"])}</p></footer></article>')
        return site.shell(self.lang, title, nav, main)


def publish(rdir, lang=None, home=None):
    rdir = Path(rdir)
    meta = cfgmod.read_json(rdir / "meta.json", None)
    if not meta:
        raise UsageError("not a report directory (meta.json missing)")
    lang = lang or cfgmod.page_language(cfgmod.load(home))
    if lang not in LANGS:
        raise UsageError(f"language must be one of {', '.join(LANGS)}")
    src = json_path(rdir, lang)
    if not src.is_file():
        raise UsageError(f"{src.name} not found in the report directory (the editor writes it)")
    raw = src.read_bytes()
    if len(raw) > MAX_JSON:
        raise UsageError(f"{src.name} is larger than {MAX_JSON} bytes")
    try:
        art = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "errors": [f"{src.name} is not valid JSON: {exc}"]}
    links = [(k, n) for k, n in (("deeper", "report.md"), ("long", f"report.{lang}.html")) if (rdir / n).is_file()]
    r = ArticleRenderer(meta, lang)
    out = r.render_article(art, links, "")
    if r.errors:
        return {"ok": False, "errors": r.errors[:80], "error_count": len(r.errors)}
    dest = rdir / f"article.{lang}.html"
    cfgmod.write_text_atomic(dest, out)  # library.build fills the side list of every article
    return {"ok": True, "path": str(dest), "lang": lang, "words": word_count(art),
            "citations": r.citations, "images": r.images}
