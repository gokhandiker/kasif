"""Render a page JSON (written by the kasif editor agent) into a self-contained HTML page.

The page JSON holds only text, numbers and repo paths in a fixed set of block types; this
module escapes every string, turns backticked repo paths into links pinned to the report's
commit, verifies them against the pinned tree (path exists, line range fits), embeds repo
images as data URIs, and refuses the page if anything does not check out. No script or
markup from the JSON reaches the page."""
import base64
import html
import json
import re
from pathlib import Path

from . import UsageError
from . import codemap, config as cfgmod
from . import report as rep

ASSETS = Path(__file__).resolve().parent / "assets"
LANGS = ("en", "tr")
MAX_JSON = 2_000_000
MAX_TEXT = 4000
MAX_IMAGE = 3_000_000
MAX_IMAGES_TOTAL = 10_000_000
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
HTTPS_RE = re.compile(r"^https://[A-Za-z0-9.-]+(?::\d+)?(?:/[^\s<>\"'`]*)?$")
NUM_RE = re.compile(r"^[~≈<>]?\s*[-+]?\d[\d.,  ]*\s*(%|k|M|GB|MB|ms|s|x|×)?$")
INLINE_RE = re.compile(
    r"`(?P<code>[^`\n]+)`"
    r"|\[(?P<lt>[^\]\n]{1,200})\]\((?P<lu>https://[^\s()<>\"'`]{1,500})\)"
    r"|\[(?P<lab>observed|stated|inferred)\]"
    r"|\*\*(?P<b>[^*\n]{1,400})\*\*")
IMAGE_MAGIC = [(b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"),
               (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif")]
IMAGE_EXT = {"png", "jpg", "jpeg", "gif", "webp", "svg"}

UI = {
    "en": {"labels": {"observed": "observed", "stated": "stated", "inferred": "inferred"},
           "legend": ["seen directly in code or files", "the project's own docs say so (not checked against code)",
                      "kaşif's reasoning", "links to the line at the pinned commit"],
           "back": "← All scans", "toc": "Contents", "table": "Table", "chart": "Chart", "all": "all",
           "verdicts": {"holds": "holds", "partly": "partly", "not_found": "not found"},
           "analogy": "Analogy", "breaks": "Where it breaks", "where": "In the repo", "question": "Question",
           "cols_claims": ["#", "Claim", "Verdict", "Correction / note", "Evidence"],
           "cols_bars": ["Item", "Value"], "pinned": "pinned commit", "made": "generated", "depth": "depth",
           "footer": "Made by kaşif from a read-only exploration; nothing from the repository was run.",
           "library": "all scans"},
    "tr": {"labels": {"observed": "gözlendi", "stated": "beyan", "inferred": "çıkarım"},
           "legend": ["kodda/dosyada doğrudan görüldü", "projenin kendi dokümanı söylüyor (koda karşı doğrulanmadı)",
                      "kaşif'in yorumu", "o commit'teki satıra gider"],
           "back": "← Tüm taramalar", "toc": "İçindekiler", "table": "Tablo", "chart": "Grafik", "all": "hepsi",
           "verdicts": {"holds": "doğru", "partly": "kısmen", "not_found": "bulunamadı"},
           "analogy": "Benzetme", "breaks": "Nerede bozulur", "where": "Repoda", "question": "Soru",
           "cols_claims": ["#", "İddia", "Karar", "Düzeltme / not", "Kanıt"],
           "cols_bars": ["Öğe", "Değer"], "pinned": "sabit commit", "made": "üretim", "depth": "derinlik",
           "footer": "kaşif tarafından salt okunur bir incelemeyle üretildi; repodan hiçbir şey çalıştırılmadı.",
           "library": "tüm taramalar"},
}
LABEL_CLASS = {"observed": "obs", "stated": "st", "inferred": "inf"}
VERDICT_CLASS = {"holds": "ok", "partly": "na", "not_found": "no"}
GENERIC = {"README.md", "SKILL.md", "main.rs", "lib.rs", "mod.rs", "Cargo.toml", "overview.md",
           "__init__.py", "__main__.py", "index.js", "index.ts", "package.json", "main.go", "main.py"}

esc = html.escape


def page_path(rdir, lang):
    return Path(rdir) / f"page.{lang}.json"


def blob_base(remote_url, sha):
    """URL prefix (…/blob/<sha>/ and …/tree/<sha>/) for a known host, else None."""
    m = re.match(r"^https://(github\.com|gitlab\.com|codeberg\.org)/([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+?)(?:\.git)?/?$",
                 remote_url or "")
    if not m:
        return None
    host, path = m.group(1), m.group(2)
    if host == "gitlab.com":
        return {"blob": f"https://{host}/{path}/-/blob/{sha}/", "tree": f"https://{host}/{path}/-/tree/{sha}/",
                "line": lambda a, b: f"#L{a}-{b}" if b and b != a else f"#L{a}"}
    if host == "codeberg.org":
        return {"blob": f"https://{host}/{path}/src/commit/{sha}/", "tree": f"https://{host}/{path}/src/commit/{sha}/",
                "line": lambda a, b: f"#L{a}-L{b}" if b and b != a else f"#L{a}"}
    return {"blob": f"https://{host}/{path}/blob/{sha}/", "tree": f"https://{host}/{path}/tree/{sha}/",
            "line": lambda a, b: f"#L{a}-L{b}" if b and b != a else f"#L{a}"}


def short_name(path):
    parts = [p for p in path.rstrip("/").split("/") if p]
    if not parts:
        return path
    if parts[-1] in GENERIC and len(parts) > 1:
        parent = next((p for p in reversed(parts[:-1]) if p != "src"), parts[-2])
        return f"{parent}/{parts[-1]}"
    return parts[-1] + ("/" if path.endswith("/") else "")


class Renderer:
    def __init__(self, meta, lang):
        self.meta, self.lang, self.ui = meta, lang, UI[lang]
        self.sha = meta.get("sha", "")
        self.clone = meta.get("repo_path")
        self.base = blob_base(meta.get("remote_url"), self.sha)
        self.tree = rep.tree_paths(self.clone, self.sha) if self.clone and Path(self.clone).is_dir() else None
        self.blobs = rep._BlobCache(self.clone, self.sha) if self.tree is not None else None
        self.errors, self.where = [], ""
        self.citations, self.images, self.image_bytes, self.uid = 0, 0, 0, 0

    # ---------- primitives ----------
    def err(self, msg):
        self.errors.append(f"{self.where}: {msg}" if self.where else msg)

    def text(self, obj, key, req=True, maxlen=MAX_TEXT):
        v = obj.get(key) if isinstance(obj, dict) else None
        if v is None:
            if req:
                self.err(f"missing '{key}'")
            return None
        if not isinstance(v, str) or not v.strip():
            self.err(f"'{key}' must be a non-empty string")
            return None
        if len(v) > maxlen:
            self.err(f"'{key}' is longer than {maxlen} characters")
            return None
        return v

    def items(self, obj, key, maxn, req=True):
        v = obj.get(key) if isinstance(obj, dict) else None
        if v is None and not req:
            return []
        if not isinstance(v, list) or not v:
            self.err(f"'{key}' must be a non-empty list")
            return []
        if len(v) > maxn:
            self.err(f"'{key}' has more than {maxn} entries")
            return v[:maxn]
        return v

    def next_id(self, prefix):
        self.uid += 1
        return f"{prefix}{self.uid}"

    def cite(self, piece, strict=False):
        """HTML link for a repo citation, None when the piece is not path-like."""
        m = rep.CITE_RE.match(piece)
        if not m:
            if strict:
                self.err(f"`{piece}` is not a repo citation (path or path:line)")
            return None
        path = m.group("path")
        name = path.rstrip("/").split("/")[-1]
        pathlike = "/" in path or rep._has_known_ext(name) or (self.tree is not None and path in self.tree)
        if not pathlike:
            if strict:
                self.err(f"`{piece}` is not a repo citation (path or path:line)")
            return None
        if ".." in path.split("/"):
            self.err(f"citation `{piece}` uses '..'")
            return f'<span class="cite-bad">{esc(piece)}</span>'
        start = int(m.group("start")) if m.group("start") else None
        end = int(m.group("end")) if m.group("end") else start
        is_dir = path.endswith("/")
        bare = path.rstrip("/")
        if self.tree is not None:
            if bare in self.tree and not is_dir:
                if start:
                    count = self.blobs.lines(bare)
                    if count is None or end > count or (end and end < start):
                        self.err(f"citation `{piece}`: lines out of range (file has {count} lines)")
                        return f'<span class="cite-bad">{esc(piece)}</span>'
            elif any(t.startswith(bare + "/") for t in self.tree) and not start:
                is_dir = True
            else:
                self.err(f"citation `{piece}` not found at the pinned commit (use the full path from the repo root)")
                return f'<span class="cite-bad">{esc(piece)}</span>'
        self.citations += 1
        label = short_name(bare + ("/" if is_dir else "")) + (f":{start}" + (f"-{end}" if end != start else "") if start else "")
        if not self.base:
            return f'<span class="cite" title="{esc(bare)}">{esc(label)}</span>'
        href = (self.base["tree"] if is_dir else self.base["blob"]) + bare + (self.base["line"](start, end) if start else "")
        return f'<a class="cite" href="{esc(href)}" title="{esc(bare)}" rel="noopener noreferrer">{esc(label)}</a>'

    def code_or_cite(self, span):
        pieces = [p.strip() for p in re.split(r"[,;]\s+", span) if p.strip()]
        if pieces:
            links = [self.cite(p) for p in pieces]
            if all(links):
                return " ".join(links)
            if len(pieces) > 1 and any(links):
                return " ".join(l or f"<code>{esc(p)}</code>" for l, p in zip(links, pieces))
        return f"<code>{esc(span)}</code>"

    def inline(self, text):
        if not text:
            return ""
        out, pos = [], 0
        for m in INLINE_RE.finditer(text):
            out.append(esc(text[pos:m.start()]))
            pos = m.end()
            if m.group("code") is not None:
                out.append(self.code_or_cite(m.group("code")))
            elif m.group("lu") is not None:
                url = m.group("lu")
                if HTTPS_RE.match(url):
                    out.append(f'<a href="{esc(url)}" rel="noopener noreferrer">{esc(m.group("lt"))}</a>')
                else:
                    out.append(esc(m.group(0)))
            elif m.group("lab") is not None:
                lab = m.group("lab")
                out.append(f'<span class="lbl {LABEL_CLASS[lab]}">{esc(self.ui["labels"][lab])}</span>')
            else:
                out.append("<b>" + self.inline(m.group("b")) + "</b>")
        out.append(esc(text[pos:]))
        return "".join(out)

    def field(self, obj, key, req=True, maxlen=MAX_TEXT):
        return self.inline(self.text(obj, key, req, maxlen))

    # ---------- blocks ----------
    def b_p(self, b):
        return f"<p>{self.field(b, 'text')}</p>"

    def b_list(self, b):
        tag = "ol" if b.get("ordered") else "ul"
        rows = "".join(f"<li>{self.inline(self.text({'i': i}, 'i'))}</li>" for i in self.items(b, "items", 40))
        return f"<{tag}>{rows}</{tag}>"

    def b_tldr(self, b):
        rows = "".join(f"<li>{self.inline(self.text({'i': i}, 'i'))}</li>" for i in self.items(b, "items", 8))
        return f'<div class="tldr"><ol>{rows}</ol></div>'

    def b_callout(self, b):
        kind = b.get("kind", "note")
        if kind not in ("note", "warn", "surprise"):
            self.err("callout kind must be note, warn or surprise")
            kind = "note"
        title = self.text(b, "title", req=False, maxlen=120)
        head = f'<b class="t">{esc(title)}</b>' if title else ""
        return f'<div class="callout {kind}">{head}{self.field(b, "text")}</div>'

    def b_cards(self, b):
        out = []
        for c in self.items(b, "items", 24):
            tag = self.text(c, "tag", req=False, maxlen=60)
            out.append('<div class="card">' + (f'<span class="ktag">{esc(tag)}</span>' if tag else "")
                       + f'<h4>{self.inline(self.text(c, "title", maxlen=160))}</h4><p>{self.field(c, "text")}</p></div>')
        return '<div class="cards">' + "".join(out) + "</div>"

    def b_steps(self, b):
        out = []
        for s in self.items(b, "items", 20):
            body = self.field(s, "text", req=False)
            out.append(f'<li><b class="h">{self.inline(self.text(s, "title", maxlen=200))}</b>{body}</li>')
        return '<ol class="flow">' + "".join(out) + "</ol>"

    def b_layers(self, b):
        rows = []
        for r in self.items(b, "rows", 8):
            chips = "".join(f"<span>{esc(i[:80])}</span>" for i in (r.get("items") or [])[:12]
                            if isinstance(i, str))
            role = self.field(r, "role", req=False)
            rows.append(f'<div class="layer{" acc" if r.get("accent") else ""}"><div class="ln">'
                        f'{esc(self.text(r, "name", maxlen=120) or "")}</div>'
                        + (f'<div class="lr">{role}</div>' if role else "")
                        + (f'<div class="li">{chips}</div>' if chips else "") + "</div>")
        side = "".join(f'<div><b>{esc(self.text(s, "name", maxlen=120) or "")}</b><br>{self.field(s, "text")}</div>'
                       for s in self.items(b, "side", 6, req=False))
        cap = self.field(b, "caption", req=False)
        return ('<figure class="layers-fig"><div class="layers">' + '<div class="larrow">↓</div>'.join(rows) + "</div>"
                + (f'<div class="side">{side}</div>' if side else "")
                + (f"<figcaption>{cap}</figcaption>" if cap else "") + "</figure>")

    def b_pipeline(self, b):
        st = []
        for s in self.items(b, "stages", 10):
            sub = self.text(s, "sub", req=False, maxlen=120)
            st.append(f'<div class="st{" acc" if s.get("accent") else ""}"><b>{esc(self.text(s, "name", maxlen=60) or "")}</b>'
                      + (f"<span>{esc(sub)}</span>" if sub else "") + "</div>")
        cap = self.field(b, "caption", req=False)
        return ('<figure><div class="pipe">' + '<span class="pa">→</span>'.join(st) + "</div>"
                + (f"<figcaption>{cap}</figcaption>" if cap else "") + "</figure>")

    def b_table(self, b):
        cols = [c for c in self.items(b, "columns", 8) if isinstance(c, str)]
        head = "".join(f"<th>{esc(c)}</th>" for c in cols)
        body = []
        for row in self.items(b, "rows", 80):
            if not isinstance(row, list) or len(row) != len(cols):
                self.err("every table row needs one cell per column")
                continue
            cells = []
            for cell in row:
                s = cell if isinstance(cell, str) else str(cell) if isinstance(cell, (int, float)) else ""
                cls = ' class="num"' if NUM_RE.match(s.strip() or "x") else ""
                cells.append(f"<td{cls}>{self.inline(s[:MAX_TEXT])}</td>")
            body.append("<tr>" + "".join(cells) + "</tr>")
        cap = self.field(b, "caption", req=False)
        return (f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"
                + (f'<p class="verdict">{cap}</p>' if cap else ""))

    def b_primer(self, b):
        key = self.next_id("pg")
        groups = self.items(b, "groups", 6)
        chips, panels = [], []
        for gi, g in enumerate(groups):
            name = self.text(g, "name", maxlen=60) or ""
            chips.append(f'<button type="button" class="chip" data-val="{gi}" aria-pressed="{str(gi == 0).lower()}">{esc(name)}</button>')
            cards = []
            for it in self.items(g, "items", 14):
                an = self.field(it, "analogy", req=False)
                br = self.field(it, "breaks", req=False)
                where = self.text(it, "cite", req=False, maxlen=300)
                where_html = self.code_or_cite(where.strip("`")) if where else ""
                cards.append(f'<div class="card"><h4>{esc(self.text(it, "name", maxlen=80) or "")}</h4>'
                             f'<p class="what">{self.field(it, "what")}</p>'
                             + (f'<p class="an"><b>{esc(self.ui["analogy"])}:</b> {an}</p>' if an else "")
                             + (f'<p class="br">⚠︎ {esc(self.ui["breaks"])}: {br}</p>' if br else "")
                             + (f'<div class="where">{esc(self.ui["where"])}: {where_html}</div>' if where_html else "")
                             + "</div>")
            hidden = "" if gi == 0 else " hidden"
            panels.append(f'<div class="prim" data-group="{key}" data-val="{gi}"{hidden}>{"".join(cards)}</div>')
        bar = f'<div class="chips" data-switch="{key}" role="group">{"".join(chips)}</div>' if len(groups) > 1 else ""
        return bar + "".join(panels)

    def b_timeline(self, b):
        out = []
        for e in self.items(b, "events", 40):
            d = self.text(e, "date", maxlen=40) or ""
            out.append(f'<div class="ev{" big" if e.get("big") else ""}"><span class="d">{esc(d)}</span>{self.field(e, "text")}</div>')
        return '<div class="tl">' + "".join(out) + "</div>"

    def b_bars(self, b):
        rows = self.items(b, "rows", 40)
        unit = self.text(b, "unit", req=False, maxlen=20) or ""
        vals = []
        for r in rows:
            v = r.get("value") if isinstance(r, dict) else None
            if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
                self.err("bar values must be numbers >= 0")
                v = 0
            vals.append(v)
        top = max(vals) if vals and max(vals) > 0 else 1
        fmt = lambda v: f"{v:,.0f}".replace(",", " ") if float(v).is_integer() else f"{v:,.1f}".replace(",", " ")
        bars, trs = [], []
        for r, v in zip(rows, vals):
            label = self.text(r, "label", maxlen=80) or ""
            tip = f"{label}: {fmt(v)}{(' ' + unit) if unit else ''}"
            bars.append(f'<div class="row{" me" if r.get("highlight") else ""}" data-tip="{esc(tip)}"><div>{esc(label)}</div>'
                        f'<div class="track"><div class="bar" style="width:{v / top * 100:.1f}%"></div></div>'
                        f'<div class="v">{esc(fmt(v))}</div></div>')
            trs.append(f'<tr><td>{esc(label)}</td><td class="num">{esc(fmt(v))}</td></tr>')
        c1, c2 = self.ui["cols_bars"]
        sub = self.field(b, "sub", req=False)
        return (f'<div class="viz"><button type="button" class="tbtn" aria-pressed="false" data-table="{esc(self.ui["table"])}" '
                f'data-chart="{esc(self.ui["chart"])}">{esc(self.ui["table"])}</button>'
                f'<h4>{esc(self.text(b, "title", maxlen=120) or "")}</h4>'
                + (f'<p class="vsub">{sub}</p>' if sub else "")
                + f'<div class="bars">{"".join(bars)}</div>'
                f'<div class="vtable" hidden><table><thead><tr><th>{esc(c1)}</th><th class="num">{esc(c2 + ((" (" + unit + ")") if unit else ""))}</th></tr></thead>'
                f'<tbody>{"".join(trs)}</tbody></table></div><div class="tip" aria-hidden="true"></div></div>')

    def b_claims(self, b):
        key = self.next_id("cl")
        items = self.items(b, "items", 60)
        rows, counts = [], {"holds": 0, "partly": 0, "not_found": 0}
        for i, c in enumerate(items, 1):
            v = c.get("verdict") if isinstance(c, dict) else None
            if v not in VERDICT_CLASS:
                self.err("claim verdict must be holds, partly or not_found")
                v = "partly"
            counts[v] += 1
            cid = self.text(c, "id", req=False, maxlen=12) or f"C{i}"
            src = self.text(c, "cite", req=False, maxlen=300)
            rows.append(f'<tr data-v="{v}"><td>{esc(cid)}</td><td>{self.field(c, "claim")}</td>'
                        f'<td><span class="verd {VERDICT_CLASS[v]}">{esc(self.ui["verdicts"][v])}</span></td>'
                        f'<td>{self.field(c, "note", req=False)}</td><td>{self.code_or_cite(src.strip("`")) if src else ""}</td></tr>')
        chips = [f'<button type="button" class="chip" data-val="all" aria-pressed="true">{esc(self.ui["all"])} ({len(items)})</button>']
        chips += [f'<button type="button" class="chip" data-val="{k}" aria-pressed="false">{esc(self.ui["verdicts"][k])} ({n})</button>'
                  for k, n in counts.items() if n]
        head = "".join(f"<th>{esc(c)}</th>" for c in self.ui["cols_claims"])
        return (f'<div class="chips" data-filter="{key}" role="group">{"".join(chips)}</div>'
                f'<table id="{key}"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>')

    def b_route(self, b):
        out = []
        for s in self.items(b, "stops", 16):
            src = self.text(s, "cite", maxlen=300)
            q = self.field(s, "question", req=False)
            an = self.field(s, "analogy", req=False)
            out.append(f'<li><b>{esc(self.text(s, "title", maxlen=120) or "")}</b> · '
                       f'{self.code_or_cite(src.strip("`")) if src else ""}'
                       f'<p class="look">{self.field(s, "look")}</p>'
                       + (f'<p class="q">❓ {q}</p>' if q else "")
                       + (f'<p class="q">↔ {esc(self.ui["analogy"])}: {an}</p>' if an else "") + "</li>")
        return '<ol class="stops">' + "".join(out) + "</ol>"

    def b_quiz(self, b):
        return "".join(f'<details class="q"><summary>{self.field(q, "q", maxlen=400)}</summary>{self.field(q, "a")}</details>'
                       for q in self.items(b, "items", 12))

    def b_glossary(self, b):
        out = [f'<div><span class="rk">#{i}</span><b>{esc(self.text(g, "term", maxlen=80) or "")}</b>{self.field(g, "def", maxlen=600)}</div>'
               for i, g in enumerate(self.items(b, "items", 60), 1)]
        return '<div class="gloss">' + "".join(out) + "</div>"

    def b_code(self, b):
        src = self.text(b, "cite", maxlen=300)
        link = self.code_or_cite(src.strip("`")) if src else ""
        body = self.text(b, "text", maxlen=6000) or ""
        cap = self.field(b, "caption", req=False)
        return (f'<div class="codehead"><span>{link}</span></div><pre class="code">{esc(body)}</pre>'
                + (f'<p class="verdict">{cap}</p>' if cap else ""))

    def image_uri(self, path):
        if self.tree is None:
            self.err("images need the report's clone")
            return None
        path = path.strip("`")
        ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        if path not in self.tree or ext not in IMAGE_EXT:
            self.err(f"image `{path}` is not a png/jpg/gif/webp/svg file at the pinned commit")
            return None
        res = codemap.git(self.clone, ["cat-file", "blob", f"{self.sha}:{path}"], timeout=60)
        data = res.stdout if res.returncode == 0 else b""
        if not data:
            self.err(f"image `{path}` is not available in the local clone")
            return None
        if len(data) > MAX_IMAGE or self.image_bytes + len(data) > MAX_IMAGES_TOTAL:
            self.err(f"image `{path}` is too large ({len(data)} bytes)")
            return None
        mime = next((m for sig, m in IMAGE_MAGIC if data.startswith(sig)), None)
        if mime is None and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            mime = "image/webp"
        if mime is None and ext == "svg" and re.match(rb"^\s*(<\?xml[^>]*>\s*)?(<!--.*?-->\s*)*<svg[\s>]", data[:2048], re.S):
            mime = "image/svg+xml"
        if mime is None:
            self.err(f"image `{path}`: content is not a recognised image")
            return None
        self.images += 1
        self.image_bytes += len(data)
        return f"data:{mime};base64,{base64.b64encode(data).decode()}"

    def b_image(self, b):
        light = self.text(b, "path", maxlen=300)
        dark = self.text(b, "dark", req=False, maxlen=300)
        alt = self.text(b, "alt", maxlen=300) or ""
        uri = self.image_uri(light) if light else None
        if not uri:
            return ""
        duri = self.image_uri(dark) if dark else None
        src = f'<source srcset="{duri}" media="(prefers-color-scheme: dark)">' if duri else ""
        cap = self.field(b, "caption", req=False)
        return (f'<figure><picture>{src}<img src="{uri}" alt="{esc(alt)}" loading="lazy"></picture>'
                + (f"<figcaption>{cap} {self.code_or_cite(light.strip('`'))}</figcaption>" if cap else "") + "</figure>")

    def b_h3(self, b):
        return f"<h3>{esc(self.text(b, 'text', maxlen=160) or '')}</h3>"

    BLOCKS = ("p", "list", "tldr", "callout", "cards", "steps", "layers", "pipeline", "table", "primer",
              "timeline", "bars", "claims", "route", "quiz", "glossary", "code", "image", "h3")

    def block(self, b):
        t = b.get("type") if isinstance(b, dict) else None
        if t not in self.BLOCKS:
            self.err(f"unknown block type {t!r} (allowed: {', '.join(self.BLOCKS)})")
            return ""
        return getattr(self, "b_" + t)(b)

    # ---------- page ----------
    def render(self, page):
        if not isinstance(page, dict):
            raise UsageError("page JSON must be an object")
        if page.get("lang") != self.lang:
            self.err(f"page 'lang' must be {self.lang!r}")
        title = self.text(page, "title", maxlen=200) or ""
        hero = page.get("hero") if isinstance(page.get("hero"), dict) else {}
        if not hero:
            self.err("missing 'hero'")
        self.where = "hero"
        stats = "".join(f'<div class="stat"><b>{esc(self.text(s, "value", maxlen=24) or "")}</b>'
                        f'<span>{esc(self.text(s, "label", maxlen=60) or "")}</span></div>'
                        for s in self.items(hero, "stats", 6, req=False))
        status = self.text(hero, "status", req=False, maxlen=40)
        lede = self.field(hero, "lede", req=False, maxlen=900)
        eyebrow = self.text(hero, "eyebrow", req=False, maxlen=100) or "kaşif"
        h1 = self.text(hero, "title", maxlen=200) or title
        ui = self.ui
        tree_link = (f'<a href="{esc(self.base["tree"])}"><code>{esc(self.sha[:8])}</code></a>' if self.base
                     else f"<code>{esc(self.sha[:8])}</code>")
        meta_line = ((f'<span class="pill">{esc(status)}</span> ' if status else "")
                     + f'{esc(ui["pinned"])} {tree_link} · {esc(ui["depth"])} <code>{esc(str(self.meta.get("depth", "")))}</code>'
                     + f' · {esc(ui["made"])} {esc(str(self.meta.get("date", "")))}')
        L = ui["labels"]
        legend = (f'<div><span class="lbl obs">{esc(L["observed"])}</span> {esc(ui["legend"][0])}</div>'
                  f'<div><span class="lbl st">{esc(L["stated"])}</span> {esc(ui["legend"][1])}</div>'
                  f'<div><span class="lbl inf">{esc(L["inferred"])}</span> {esc(ui["legend"][2])}</div>'
                  f'<div><span class="cite">path:line</span> {esc(ui["legend"][3])}</div>')
        sections, toc, seen = [], [], set()
        secs = page.get("sections")
        if not isinstance(secs, list) or not secs:
            self.where = ""
            self.err("'sections' must be a non-empty list")
            secs = []
        for n, s in enumerate(secs[:20], 1):
            sid = s.get("id") if isinstance(s, dict) else None
            self.where = f"section {n} ({sid})"
            if not isinstance(sid, str) or not ID_RE.match(sid) or sid in seen:
                self.err("section 'id' must be unique kebab-case (a-z, 0-9, -)")
                sid = f"s{n}"
            seen.add(sid)
            stitle = self.text(s, "title", maxlen=120) or ""
            sub = self.field(s, "sub", req=False, maxlen=600)
            blocks = s.get("blocks") if isinstance(s, dict) else None
            if not isinstance(blocks, list) or not blocks:
                self.err("'blocks' must be a non-empty list")
                blocks = []
            body = []
            for bi, b in enumerate(blocks[:40], 1):
                self.where = f"section {n} ({sid}) block {bi}"
                body.append(self.block(b))
            sections.append(f'<section id="{sid}"><h2><span class="num">{n:02d}</span>{esc(stitle)}</h2>'
                            + (f'<p class="sub">{sub}</p>' if sub else "") + "".join(body) + "</section>")
            toc.append(f'<li><a href="#{sid}">{esc(stitle)}</a></li>')
        if len(secs) > 20:
            self.err("at most 20 sections")
        css = (ASSETS / "page.css").read_text(encoding="utf-8")
        js = (ASSETS / "page.js").read_text(encoding="utf-8")
        repo = esc(str(self.meta.get("repo", "")).split("__")[-1])
        return (f'<!DOCTYPE html>\n<html lang="{self.lang}">\n<head>\n<meta charset="utf-8">\n'
                f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
                f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; '
                f'style-src \'unsafe-inline\'; script-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">\n'
                f"<title>{esc(title)}</title>\n<style>\n{css}</style>\n</head>\n<body>\n<div class=\"layout\">\n"
                f'<nav class="toc" aria-label="{esc(ui["toc"])}"><div class="brand">🧭 <div>kaşif<span>·</span>{repo}</div></div>'
                f'<a class="back" href="../../../library.html">{esc(ui["back"])}</a><ol>{"".join(toc)}</ol></nav>\n<main>\n'
                f'<header class="hero"><div class="eyebrow">{esc(eyebrow)}</div><h1>{esc(h1)}</h1>'
                + (f'<p class="lede">{lede}</p>' if lede else "")
                + (f'<div class="stats">{stats}</div>' if stats else "")
                + f'<div class="meta-line">{meta_line}</div><div class="legend-box" role="note">{legend}</div></header>\n'
                + "\n".join(sections)
                + f'\n<footer>{esc(ui["footer"])} · <a href="../../../library.html">{esc(ui["library"])}</a></footer>\n'
                f"</main>\n</div>\n<script>\n{js}</script>\n</body>\n</html>\n")


def publish(rdir, lang=None, home=None):
    rdir = Path(rdir)
    meta = cfgmod.read_json(rdir / "meta.json", None)
    if not meta:
        raise UsageError("not a report directory (meta.json missing)")
    cfg = cfgmod.load(home)
    lang = lang or cfgmod.page_language(cfg)
    if lang not in LANGS:
        raise UsageError(f"language must be one of {', '.join(LANGS)}")
    src = page_path(rdir, lang)
    if not src.is_file():
        raise UsageError(f"{src.name} not found in the report directory (the editor writes it)")
    raw = src.read_bytes()
    if len(raw) > MAX_JSON:
        raise UsageError(f"{src.name} is larger than {MAX_JSON} bytes")
    try:
        page = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "errors": [f"{src.name} is not valid JSON: {exc}"]}
    r = Renderer(meta, lang)
    out = r.render(page)
    if r.errors:
        return {"ok": False, "errors": r.errors[:80], "error_count": len(r.errors)}
    dest = rdir / f"report.{lang}.html"
    cfgmod.write_text_atomic(dest, out)
    return {"ok": True, "path": str(dest), "lang": lang, "sections": len(page.get("sections", [])),
            "citations": r.citations, "images": r.images, "kib": round(len(out.encode()) / 1024)}
