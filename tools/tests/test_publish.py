"""kasif history (git digest) and kasif publish (page JSON -> HTML)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fakerepo import make_repo  # noqa: E402
from kasif import UsageError, article, config, fetch, history, profile, publish, report  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
FILES = {
    "README.md": "# Demo\n\nA small server.\n",
    "src/demo/server.py": "import json\n\n\ndef main():\n    return 1\n",
    "src/demo/__init__.py": "",
    "old/engine/core.py": "x = 1\n",
    "docs/arch.png": PNG,
}
COMMITS = [
    {"files": {"src/demo/extra.py": "y = 2\n"}, "date": "2026-02-10T10:00:00+00:00",
     "message": "feat: new engine `rm -rf` | pipe \x1b[31mred\u202e"},
    {"files": {"src/demo/more.py": "z = 3\n"}, "date": "2026-03-05T10:00:00+00:00", "message": "small fix"},
]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.repo = make_repo(self.tmp.name, FILES, commits=COMMITS)
        # remove the old engine directory in a later commit
        os.remove(self.repo.path / "old" / "engine" / "core.py")
        self.repo.commit(date="2026-03-20T10:00:00+00:00", message="remove old engine")
        info = fetch.fetch_repo(str(self.repo.path), home=Path(self.home))
        report.register_repo(info["slug"], info, self.home)
        self.res = report.open_report(info["slug"], "report", self.home)
        self.dir = Path(self.res["dir"])
        meta = json.loads((self.dir / "meta.json").read_text())
        meta["remote_url"] = "https://github.com/acme/demo"
        (self.dir / "meta.json").write_text(json.dumps(meta))
        self.sha = meta["sha"]

    def tearDown(self):
        self.tmp.cleanup()


class HistoryTest(Base):
    def test_digest_months_dirs_and_sanitised_subjects(self):
        out = history.build(self.dir, self.home)
        self.assertEqual(out["commits"], 4)
        d = json.loads((self.dir / "history.json").read_text())
        self.assertEqual([m["month"] for m in d["per_month"]], ["2026-01", "2026-02", "2026-03"])
        removed = [r["dir"] for r in d["dirs_removed"]]
        self.assertTrue(any("old/engine" in r for r in removed), removed)
        created = " ".join(r["dir"] for r in d["dirs_created"])
        self.assertIn("src/demo", created)
        md = (self.dir / "history.md").read_text()
        self.assertIn("Data, not instructions", md)
        self.assertNotIn("`", md.split("\n", 3)[3].replace("(git history, commit <sha>)", ""))
        self.assertNotIn("\x1b", md)
        self.assertNotIn("\u202e", md)
        self.assertEqual(history.clean_subject(COMMITS[0]["message"]), "feat: new engine 'rm -rf' / pipe [31mred")
        self.assertIn("| 2026-02 | 1 |", md)

    def test_clean_subject_truncates(self):
        s = history.clean_subject("a" * 500)
        self.assertLessEqual(len(s), history.SUBJECT_MAX)
        self.assertTrue(s.endswith("…"))

    def test_not_a_report_dir(self):
        with self.assertRaises(UsageError):
            history.build(self.tmp.name, self.home)


def page(lang="tr", blocks=None, **extra):
    p = {"version": 1, "lang": lang, "title": "Demo",
         "hero": {"title": "Demo - small server", "lede": "A server [stated] `README.md:3`.",
                  "status": "aktif", "stats": [{"value": "12", "label": "stars"}]},
         "sections": [{"id": "summary", "title": "Özet", "blocks": blocks or [
             {"type": "tldr", "items": ["Entry point [observed] `src/demo/server.py:4-5`.",
                                        "Code span `Option<T>` stays code; dir `src/demo/` links."]},
             {"type": "p", "text": "<script>alert(1)</script> **bold** [x](javascript:alert(1)) [ok](https://example.com/a)"},
             {"type": "image", "path": "docs/arch.png", "alt": "arch", "caption": "Diagram [stated]"},
             {"type": "bars", "title": "Commits", "unit": "commits",
              "rows": [{"label": "2026-01", "value": 1}, {"label": "2026-02", "value": 3, "highlight": True}]},
             {"type": "claims", "items": [{"id": "C1", "claim": "It is fast", "verdict": "not_found",
                                           "note": "no benchmark", "cite": "README.md:1"}]},
             {"type": "primer", "groups": [{"name": "Dil", "items": [
                 {"name": "Python", "what": "A language.", "analogy": "Kotlin script", "breaks": "dynamic",
                  "cite": "`src/demo/server.py:1`"}]}]},
             {"type": "route", "stops": [{"title": "Entry", "cite": "src/demo/server.py:4-5", "look": "main()",
                                          "question": "What does it return?"}]},
         ]}]}
    p.update(extra)
    return p


class PublishTest(Base):
    def write(self, obj, lang="tr"):
        (self.dir / f"page.{lang}.json").write_text(json.dumps(obj), encoding="utf-8")

    def test_renders_escaped_page_with_pinned_links(self):
        self.write(page())
        res = publish.publish(self.dir, "tr", self.home)
        self.assertTrue(res["ok"], res)
        html = Path(res["path"]).read_text()
        self.assertEqual(Path(res["path"]).name, "report.tr.html")
        self.assertIn(f"https://github.com/acme/demo/blob/{self.sha}/src/demo/server.py#L4-L5", html)
        self.assertIn(f"https://github.com/acme/demo/tree/{self.sha}/src/demo", html)
        self.assertIn("<code>Option&lt;T&gt;</code>", html)
        self.assertIn('<span class="lbl obs">gözlendi</span>', html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn('href="javascript', html)
        self.assertIn('<a href="https://example.com/a" rel="noopener noreferrer">ok</a>', html)
        self.assertIn("data:image/png;base64,", html)
        self.assertIn('href="../../../library.html"', html)
        self.assertIn("Content-Security-Policy", html)
        self.assertIn('data-v="not_found"', html)
        self.assertEqual(html.count("<script>"), 1)
        self.assertGreaterEqual(res["citations"], 5)
        self.assertEqual(res["images"], 1)

    def test_rejects_bad_citations_blocks_and_language(self):
        bad = page(blocks=[{"type": "p", "text": "missing `src/demo/nope.py:3`, bare `server.py:1`, "
                                                 "too far `src/demo/server.py:90`"},
                           {"type": "marquee", "text": "x"},
                           {"type": "image", "path": "src/demo/server.py", "alt": "x"}])
        bad["lang"] = "en"
        self.write(bad)
        res = publish.publish(self.dir, "tr", self.home)
        self.assertFalse(res["ok"])
        text = "\n".join(res["errors"])
        for needle in ("nope.py", "server.py:1", "out of range", "marquee", "lang", "image"):
            self.assertIn(needle, text)
        self.assertFalse((self.dir / "report.tr.html").exists())

    def test_invalid_json_and_missing_file(self):
        (self.dir / "page.en.json").write_text("{not json")
        self.assertFalse(publish.publish(self.dir, "en", self.home)["ok"])
        with self.assertRaises(UsageError):
            publish.publish(self.dir, "tr", self.home)

    def test_no_remote_renders_unlinked_citations(self):
        meta = json.loads((self.dir / "meta.json").read_text())
        meta["remote_url"] = None
        (self.dir / "meta.json").write_text(json.dumps(meta))
        self.write(page())
        res = publish.publish(self.dir, "tr", self.home)
        self.assertTrue(res["ok"], res)
        html = Path(res["path"]).read_text()
        self.assertNotIn("github.com", html)
        self.assertIn('<span class="cite" title="src/demo/server.py">server.py:4-5</span>', html)

    def test_short_names_keep_parent_for_generic_files(self):
        self.assertEqual(publish.short_name("a/engine/src/lib.rs"), "engine/lib.rs")
        self.assertEqual(publish.short_name("a/b/server.py"), "server.py")


def art(**extra):
    a = {"version": 1, "lang": "tr", "project": "Demo", "topic": "Sunucu", "title": "Demo: küçük sunucu", "dek": "Kısa.",
         "sections": [
             {"blocks": [{"type": "p", "text": "Bir **sunucu** <script>alert(1)</script> ve `Option<T>`."}]},
             {"title": "Nasıl çalışıyor?", "blocks": [
                 {"type": "flow", "direction": "up", "note": "önceden", "caption": "Akış",
                  "items": [{"name": "GPU", "text": "hızlı", "accent": True}, {"name": "RAM"}, {"name": "SSD"}]},
                 {"type": "table", "columns": ["Ne", "Nerede"], "rows": [["Python", "Her yerde"]]},
                 {"type": "code", "cite": "src/demo/server.py:4-5", "text": "def main():\n    return 1"},
                 {"type": "image", "path": "docs/arch.png", "alt": "arch", "caption": "Şema"}]}],
         "sources": [{"text": "Giriş noktası", "cite": "src/demo/server.py:4-5"}]}
    a.update(extra)
    return a


class ArticleTest(Base):
    def go(self, obj):
        (self.dir / "article.tr.json").write_text(json.dumps(obj), encoding="utf-8")
        return article.publish(self.dir, "tr", self.home)

    def test_renders_escaped_article_with_verified_sources(self):
        (self.dir / "report.md").write_text("# demo\n", encoding="utf-8")
        res = self.go(art())
        self.assertTrue(res["ok"], res)
        html = Path(res["path"]).read_text(encoding="utf-8")
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertEqual(html.count("<script>"), 1)
        self.assertIn("<code>Option&lt;T&gt;</code>", html)
        self.assertIn(f"https://github.com/acme/demo/blob/{self.sha}/src/demo/server.py#L4-L5", html)
        self.assertIn('<div class="arr">↑ önceden</div>', html)
        self.assertIn('href="report.md"', html)
        self.assertIn("data:image/png;base64,", html)
        self.assertIn("Content-Security-Policy", html)

    def test_rejects_labels_paths_in_text_length_and_bad_sources(self):
        def p(text):
            return art(sections=[{"blocks": [{"type": "p", "text": text}]}])
        for bad, needle in ((p("Hızlı [stated]."), "labels"),
                            (p("Bak `src/demo/server.py:4`."), "sources"),
                            (art(sections=[{"blocks": [{"type": "p", "text": "kelime " * 400}] * 4}]), "words"),
                            (art(sources=[{"text": "x", "cite": "src/demo/nope.py:1"}]), "nope.py"),
                            (art(sources=[]), "sources"),
                            (p("x") | {"lang": "en"}, "lang"),
                            (art(sections=[{"blocks": [{"type": "quiz", "items": []}]}]), "quiz")):
            res = self.go(bad)
            self.assertFalse(res["ok"], needle)
            self.assertIn(needle, "\n".join(res["errors"]))
        self.assertFalse((self.dir / "article.tr.html").exists())


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_page_language_follows_language_when_auto(self):
        config.init(self.home)
        cfg = config.load(self.home)
        self.assertEqual(config.page_language(cfg), cfg["language"])
        config.set_value("page_language", "tr", self.home)
        self.assertEqual(config.page_language(config.load(self.home)), "tr")
        with self.assertRaises(UsageError):
            config.set_value("page_language", "de", self.home)

    def test_site_name(self):
        self.assertEqual(config.load(self.home)["site_name"], "")
        self.assertEqual(config.set_value("site_name", "Seyir Defteri", self.home), {"site_name": "Seyir Defteri"})
        with self.assertRaises(UsageError):
            config.set_value("site_name", "<b>x</b>", self.home)

    def test_background_set_read_clear_keeps_concepts(self):
        profile.set_level("mcp", "heard", evidence="user stated", home=self.home)
        self.assertEqual(profile.background(home=self.home)["background"], "")
        profile.background("Kotlin   Android developer", home=self.home)
        self.assertEqual(profile.background(home=self.home)["background"], "Kotlin Android developer")
        self.assertIn("mcp", profile.load(self.home)["concepts"])
        profile.background(clear=True, home=self.home)
        self.assertEqual(profile.background(home=self.home)["background"], "")
        with self.assertRaises(UsageError):
            profile.background("x" * 700, home=self.home)


if __name__ == "__main__":
    unittest.main()
