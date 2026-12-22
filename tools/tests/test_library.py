import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kasif import config, library  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"

REPORT = """# acme/widget

| Field | Value |
|---|---|
| Status | active |
| Last commit | 2026-12-01 |
| Stars / forks | 10 / 2 |

## What it is

A **widget** server [observed] `src/server.py:1` that says it is <script>alert(1)</script> fast [stated] `README.md:3`.

More text that is not in the summary.

## Technologies and protocols
"""


def make_run(home, key, name, created, report=REPORT, pages=()):
    d = Path(home) / "reports" / key / name
    (d / "sections").mkdir(parents=True)
    meta = {"slug": key, "created": created, "date": created[:10], "sha": SHA, "depth": "report", "language": "en"}
    (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if report is not None:
        (d / "report.md").write_text(report, encoding="utf-8")
    for p in pages:
        (d / p).write_text("<html></html>", encoding="utf-8")
    return d


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_groups_runs_newest_first_with_summary_card_and_pages(self):
        make_run(self.home, "github.com__acme__widget", "2026-12-01-01234567", "2026-12-01T10:00:00+00:00")
        make_run(self.home, "github.com__acme__widget", "2026-12-05-01234567", "2026-12-05T10:00:00+00:00",
                 pages=("report.tr.html",))
        make_run(self.home, "github.com__other__thing", "2026-11-01-01234567", "2026-11-01T10:00:00+00:00",
                 report=None)
        repos = library.collect(self.home)
        self.assertEqual([g["key"] for g in repos], ["github.com__acme__widget", "github.com__other__thing"])
        acme = repos[0]
        self.assertEqual(acme["name"], "acme/widget")
        self.assertEqual([r["name"] for r in acme["runs"]], ["2026-12-05-01234567", "2026-12-01-01234567"])
        latest = acme["runs"][0]
        self.assertEqual(latest["pages"], ["report.tr.html"])
        self.assertIn("A widget server that says it is", latest["summary"])
        self.assertNotIn("[observed]", latest["summary"])
        self.assertNotIn("src/server.py", latest["summary"])
        self.assertNotIn("More text", latest["summary"])
        self.assertIn(("Status", "active"), latest["card"])
        self.assertNotIn(("Field", "Value"), latest["card"])
        self.assertEqual(repos[1]["name"], "other/thing")
        self.assertFalse(repos[1]["runs"][0]["has_report"])

    def test_render_escapes_repo_text_and_links_stay_relative(self):
        make_run(self.home, "github.com__acme__widget", "2026-12-05-01234567", "2026-12-05T10:00:00+00:00",
                 pages=("report.tr.html",))
        page = library.render(library.collect(self.home), "tr")
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn('href="reports/github.com__acme__widget/2026-12-05-01234567/report.tr.html"', page)
        self.assertIn("Seyir Defteri", page)

    def test_ignores_foreign_dirs_and_files(self):
        make_run(self.home, "github.com__acme__widget", "2026-12-05-01234567", "2026-12-05T10:00:00+00:00",
                 pages=("report.tr.html", "evil.html"))
        (Path(self.home) / "reports" / "github.com__acme__widget" / "not-a-run").mkdir()
        (Path(self.home) / "reports" / "bad slug").mkdir()
        repos = library.collect(self.home)
        self.assertEqual(len(repos), 1)
        self.assertEqual(len(repos[0]["runs"]), 1)
        self.assertEqual(repos[0]["runs"][0]["pages"], ["report.tr.html"])

    def test_build_writes_page_in_home_and_handles_empty(self):
        res = library.build(self.home)
        self.assertEqual(res["reports"], 0)
        self.assertTrue(Path(res["path"]).is_file())
        self.assertEqual(Path(res["path"]).parent, Path(self.home))
        make_run(self.home, "github.com__acme__widget", "2026-12-05-01234567", "2026-12-05T10:00:00+00:00")
        res = library.build(self.home)
        self.assertEqual((res["repos"], res["reports"]), (1, 1))

    def article(self, key, name, created, title):
        d = make_run(self.home, key, name, created)
        (d / "article.tr.json").write_text(json.dumps({"project": title, "topic": "Araç", "title": title + ": <b>x</b>",
                                                       "dek": "Kısa."}), encoding="utf-8")
        (d / "article.tr.html").write_text(library.shell("tr", title, "", "<p>gövde</p>"), encoding="utf-8")
        return d / "article.tr.html"

    def test_every_article_lists_the_others_and_marks_itself(self):
        config.set_value("page_language", "tr", self.home)
        old = self.article("github.com__acme__widget", "2026-12-01-01234567", "2026-12-01T10:00:00+00:00", "Widget")
        library.build(self.home)
        self.assertNotIn("Thing", old.read_text(encoding="utf-8"))
        self.article("github.com__other__thing", "2026-12-05-01234567", "2026-12-05T10:00:00+00:00", "Thing")
        res = library.build(self.home)
        self.assertEqual((res["articles"], res["site"]), (2, "Seyir Defteri"))
        text = old.read_text(encoding="utf-8")
        other = "../../../reports/github.com__other__thing/2026-12-05-01234567/article.tr.html"
        self.assertIn(f'href="{other}"', text)
        self.assertTrue((old.parent / other).resolve().is_file())
        self.assertEqual(text.count("aria-current"), 2)  # one in the stylesheet, one on this article
        self.assertLess(text.index("Thing"), text.index("Widget</b>"))
        self.assertIn("<p>gövde</p>", text)
        library.build(self.home)
        self.assertEqual(old.read_text(encoding="utf-8"), text)

    def test_front_page_uses_article_title_escaped_and_site_name(self):
        config.set_value("page_language", "tr", self.home)
        config.set_value("site_name", "Benim Site", self.home)
        self.article("github.com__acme__widget", "2026-12-01-01234567", "2026-12-01T10:00:00+00:00", "Widget")
        make_run(self.home, "github.com__acme__widget", "2026-11-01-01234567", "2026-11-01T10:00:00+00:00")
        page = Path(library.build(self.home)["path"]).read_text(encoding="utf-8")
        self.assertIn("<h1>Benim Site</h1>", page)
        self.assertIn("Widget: &lt;b&gt;x&lt;/b&gt;", page)
        self.assertIn('href="reports/github.com__acme__widget/2026-11-01-01234567/report.md"', page)

    def test_open_uses_argv_without_shell(self):
        with mock.patch.object(library.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertTrue(library.open_in_browser("/x/library.html"))
            argv = run.call_args.args[0]
            self.assertIsInstance(argv, list)
            self.assertEqual(argv[-1], "/x/library.html")
            self.assertNotIn("shell", run.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
