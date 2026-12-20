import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fakerepo import make_repo  # noqa: E402
from kasif import UsageError, fetch, profile, report  # noqa: E402

FILES = {
    "README.md": "# Demo\n\nAn MCP server that is 10x faster than others.\n\nUsage below.\n",
    "pyproject.toml": '[project]\nname = "demo"\ndependencies = ["mcp"]\n',
    "src/demo/__init__.py": "",
    "src/demo/server.py": "from mcp.server import Server\n\nserver = Server('demo')\n\n\ndef main():\n    pass\n",
    "tests/test_a.py": "def test_a():\n    pass\n",
}


def good_report(depth="report", heads=None):
    h = heads or report.HEADINGS["en"]
    lines = ["# local/demo", "", "| Status | active |", "|---|---|", "",
             f"## {h['what']}", "",
             "An MCP server [observed] `src/demo/server.py:1`; README says it is fast [stated] `README.md:3`.", "",
             f"## {h['tech']}", "",
             "| name | role | evidence |", "|---|---|---|",
             "| MCP | server [observed] | `src/demo/server.py:3`, `pyproject.toml:3` |", ""]
    if depth != "card":
        lines += [f"## {h['architecture']}", "",
                  "One server entry [observed] `src/demo/server.py:6`; wired by hand [inferred] `src/demo/__init__.py`.", "",
                  f"## {h['methods']}", "", "Plain functions [observed] `src/demo/server.py:6-7` and `README.md`.", "",
                  f"## {h['original']}", "", "Nothing special [inferred] `README.md:1`; it is small [observed] `pyproject.toml`.", "",
                  f"## {h['stands']}", "",
                  "- peer-a: last commit 2026-11-01, 120 commits in 90 days [stated] `README.md:1` `README.md:2`", ""]
    lines += [f"## {h['risks']}", "", "| claim | backed |", "|---|---|", "| 10x faster | no |", ""]
    if depth != "card":
        lines += [f"## {h['glossary']}", "", "- **MCP**: protocol for tools", "- **Leitner box**: spaced repetition", "",
                  f"## {h['appendix']}", "", "Made from `signals.json` and `codemap.md`; nothing was executed.", ""]
    return "\n".join(lines)


class ReportBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.repo = make_repo(self.tmp.name, FILES)
        info = fetch.fetch_repo(str(self.repo.path), home=Path(self.home))
        self.slug = info["slug"]
        report.register_repo(self.slug, info, self.home)

    def tearDown(self):
        self.tmp.cleanup()

    def open(self, depth="report"):
        return report.open_report(self.slug, depth, self.home)

    def write_report(self, res, text):
        Path(res["dir"], "report.md").write_text(text, encoding="utf-8")
        return report.check_report(res["dir"], self.home)


class OpenTest(ReportBase):
    def test_open_writes_files(self):
        res = self.open()
        d = Path(res["dir"])
        for name in ("meta.json", "signals.json", "codemap.md", "toc.json"):
            self.assertTrue((d / name).is_file(), name)
        self.assertTrue(d.name.endswith("-" + self.repo.sha[:8]))
        self.assertIsNone(res["previous"])
        meta = json.loads((d / "meta.json").read_text())
        self.assertEqual((meta["sha"], meta["depth"]), (self.repo.sha, "report"))
        sig = json.loads((d / "signals.json").read_text())
        self.assertIn("mcp", [x["id"] for x in sig["detections"]])

    def test_card_has_no_codemap_and_no_sections(self):
        res = self.open("card")
        self.assertFalse(Path(res["dir"], "codemap.md").exists())
        toc = json.loads(Path(res["dir"], "toc.json").read_text())
        self.assertEqual(toc["sections"], {})

    def test_toc_by_depth(self):
        r = json.loads(Path(self.open("report")["dir"], "toc.json").read_text())
        self.assertEqual(set(r["sections"]), {"purpose", "architecture", "methods", "originality"})
        self.assertIn("README.md", r["sections"]["purpose"])
        self.assertIn("src/demo/server.py", r["sections"]["architecture"])
        d = json.loads(Path(self.open("deep")["dir"], "toc.json").read_text())
        self.assertEqual(set(d["sections"]), {"purpose", "architecture", "methods", "originality",
                                              "quality", "walkthrough"})
        for files in d["sections"].values():
            self.assertLessEqual(len(files), 12)

    def test_second_open_same_day_gets_suffix_and_previous(self):
        a = self.open()
        Path(a["dir"], "report.md").write_text("# x\n")
        b = self.open()
        self.assertTrue(b["dir"].endswith("-2"))
        self.assertEqual(b["previous"], a["dir"])

    def test_previous_ignores_dirs_without_report(self):
        self.open()
        self.assertIsNone(self.open()["previous"])

    def test_report_key_includes_host(self):
        self.assertEqual(report.report_key("github.com__o__r"), "github.com__o__r")
        self.assertNotEqual(report.report_key("gitlab.com__o__r"), report.report_key("github.com__o__r"))

    def test_open_unknown_slug(self):
        with self.assertRaises(UsageError):
            report.open_report("local__nope__00000000", "report", self.home)

    def test_bad_slug(self):
        for bad in ("../x", "a/b", "", "a b"):
            with self.assertRaises(UsageError):
                report.repo_info(bad, self.home)

    def test_list(self):
        self.open()
        self.open("card")
        out = report.list_reports(self.slug, self.home)["reports"]
        self.assertEqual(len(out), 2)
        self.assertEqual({o["depth"] for o in out}, {"report", "card"})
        self.assertEqual(len(report.list_reports(None, self.home)["reports"]), 2)

    def test_lab(self):
        out = report.make_lab("mcp", self.home)
        self.assertTrue(os.path.isdir(out["path"]))
        for bad in ("../x", "A", "a/b", ""):
            with self.assertRaises(UsageError):
                report.make_lab(bad, self.home)


class CheckTest(ReportBase):
    def test_good_report_passes(self):
        res = self.write_report(self.open(), good_report())
        self.assertTrue(res["ok"], res["errors"])
        self.assertGreater(res["stats"]["citations_verified"], 5)

    def test_good_card_passes(self):
        res = self.write_report(self.open("card"), good_report("card"))
        self.assertTrue(res["ok"], res["errors"])

    def test_missing_heading(self):
        text = good_report().replace("## Architecture", "## Something else")
        res = self.write_report(self.open(), text)
        self.assertFalse(res["ok"])
        self.assertTrue(any("missing heading" in e and "Architecture" in e for e in res["errors"]))

    def test_out_of_order(self):
        h = report.HEADINGS["en"]
        text = good_report().replace(f"## {h['methods']}", "## @@M").replace(
            f"## {h['original']}", f"## {h['methods']}").replace("## @@M", f"## {h['original']}")
        res = self.write_report(self.open(), text)
        self.assertTrue(any("out of order" in e for e in res["errors"]))

    def test_bad_citation_path(self):
        res = self.write_report(self.open(), good_report().replace("src/demo/server.py:1", "src/demo/nope.py:1"))
        self.assertTrue(any("nope.py" in e for e in res["errors"]))

    def test_line_out_of_range(self):
        res = self.write_report(self.open(), good_report().replace("`README.md:3`", "`README.md:99`"))
        self.assertTrue(any("beyond end of README.md" in e for e in res["errors"]))

    def test_path_traversal_not_read(self):
        text = good_report().replace("## Risks and caveats",
                                     "See `../../etc/passwd.txt:1` and `/etc/hosts.txt`.\n\n## Risks and caveats")
        res = self.write_report(self.open(), text)
        self.assertTrue(any("outside the repository" in e for e in res["errors"]), res["errors"])
        self.assertTrue(any("absolute path in report" in e for e in res["errors"]), res["errors"])

    def test_missing_labels(self):
        text = good_report().replace("[observed]", "").replace("[stated]", "").replace("[inferred]", "")
        res = self.write_report(self.open(), text)
        self.assertTrue(any("no [observed]" in e for e in res["errors"]))

    def test_secret_value_fails_without_echo(self):
        secret = "AKIA" + "ABCDEFGHIJKLMNOP"
        res = self.write_report(self.open(), good_report() + f"\nkey {secret}\n")
        self.assertFalse(res["ok"])
        self.assertTrue(any("secret value" in e for e in res["errors"]))
        self.assertNotIn(secret, json.dumps(res))

    def test_claim_of_running_repo_fails(self):
        res = self.write_report(self.open(), good_report() + "\nI installed the package and ran the tests.\n")
        self.assertTrue(any("run/installed" in e for e in res["errors"]))
        res = self.write_report(self.open(), good_report() + "\nThe project was not run; we did not install it.\n")
        self.assertTrue(res["ok"], res["errors"])

    def test_ran_check_only_flags_own_first_person_claims(self):
        def errs(extra):
            text = good_report().replace("## Risks and caveats", f"{extra}\n\n## Risks and caveats")
            return [e for e in self.write_report(self.open(), text)["errors"] if "run/installed" in e]
        for bad in ("We (kaşif) installed the dependencies.", "I ran the tests.", "kaşif ran the server.",
                    "Kaşif has built the project.", "We have executed the script."):
            self.assertEqual(len(errs(bad)), 1, bad)
        for ok in ('The README says "we ran the benchmarks on 8 GPUs".',
                   "> We ran the benchmarks ourselves.",
                   "| claim | note |\n|---|---|\n| we installed it in 5 s [stated] | unverified |",
                   "The authors state `we installed it` in the docs.",
                   "The maintainers ran the evals; nothing was run by kaşif.",
                   "The project can be installed with pip; the tests are run in CI."):
            self.assertEqual(errs(ok), [], ok)

    def test_claims_table_in_risks_is_ignored(self):
        text = good_report().replace("| 10x faster | no |", "| we ran it ourselves, 10x faster | no |")
        res = self.write_report(self.open(), text)
        self.assertTrue(res["ok"], res["errors"])

    def test_secret_patterns_and_placeholders(self):
        def errs(line):
            return [e for e in self.write_report(self.open(), good_report() + f"\n{line}\n")["errors"]
                    if "secret value" in e]
        gitlab = "gl" + "pat-" + "a1B2c3D4e5F6g7H8i9J0"
        stripe = "sk_" + "live_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
        npm = "_authToken" + "=" + "a1B2c3D4e5F6g7H8i9J0"
        for line in (gitlab, stripe, npm):
            self.assertEqual(len(errs(line)), 1, line)
        self.assertEqual(errs("key sk-" + "x" * 30), [])
        self.assertEqual(errs('api_key = "your-api-key-goes-here-12345"'), [])

    def test_warnings(self):
        text = good_report().replace("[observed]", "[inferred]")
        res = self.write_report(self.open(), text)
        self.assertTrue(any("[inferred]" in w for w in res["warnings"]))
        text = good_report().replace("last commit 2026-11-01, 120 commits in 90 days", "very good")
        res = self.write_report(self.open(), text)
        self.assertTrue(any("peer without activity" in w for w in res["warnings"]))
        res = self.write_report(self.open(), good_report().replace("`src/demo/server.py:3`, ", ""))
        self.assertTrue(any("fewer than 2 citations" in w for w in res["warnings"]))
        res = self.write_report(self.open(), good_report() + "word " * 6100)
        self.assertTrue(any("words" in w for w in res["warnings"]))

    def test_turkish_headings(self):
        report.cfgmod.set_value("language", "tr", self.home)
        res = self.write_report(self.open(), good_report(heads=report.HEADINGS["tr"]))
        self.assertTrue(res["ok"], res["errors"])

    def cite_errors(self, extra, depth="report"):
        text = good_report().replace("## Risks and caveats", f"{extra}\n\n## Risks and caveats")
        return self.write_report(self.open(depth), text)["errors"]

    def test_citation_forms_verified_against_tree(self):
        self.assertEqual(self.cite_errors("ok `src/demo/server.py#L3`, `src/demo/server.py:L3-5`, "
                                          "`src/demo/server.py#L2-L4`, `src/demo`, `src/demo/`"), [])
        for bad in ("`src/demo/server.py#L99`", "`src/demo/server.py:L99`"):
            errs = self.cite_errors(bad)
            self.assertTrue(any("beyond end" in e for e in errs), errs)
        errs = self.cite_errors("see `src/demo/nope`")
        self.assertTrue(any("not found" in e and "src/demo/nope" in e for e in errs), errs)
        errs = self.cite_errors("see `docs/guide`")
        self.assertTrue(any("docs/guide" in e for e in errs), errs)
        errs = self.cite_errors("see `src/demo:3`")
        self.assertTrue(any("not found" in e for e in errs), errs)

    def test_absolute_paths_are_errors(self):
        errs = self.cite_errors("see `/" + "Users/me/project/src/a.py:3` and `/etc/passwd`")
        self.assertEqual(len([e for e in errs if "absolute path in report" in e]), 2, errs)
        self.assertEqual(self.cite_errors("endpoint `/v1/messages` and `/health`"), [])

    def test_non_path_tokens_are_not_citations(self):
        self.assertEqual(self.cite_errors("uses `torch.nn`, `os.path`, `Node.js`, `foo:12`, `a b/c`"), [])

    def test_extensionless_file_in_tree_is_a_citation(self):
        self.repo.commit({"justfile": "a:\n\tb\n"}, message="add")
        info = fetch.fetch_repo(str(self.repo.path), home=Path(self.home))
        report.register_repo(self.slug, info, self.home)
        self.assertEqual(self.cite_errors("see `justfile:2`"), [])
        errs = self.cite_errors("see `justfile:9`")
        self.assertTrue(any("beyond end" in e for e in errs), errs)

    def test_citation_regex_ignores_non_paths(self):
        lines = [(1, "Use `torch.nn`, `os.path`, `Node.js`, `main.py:12`, `Dockerfile`, `a/b.py:3-5`, "
                     "`http://x.io/a.py`, `foo:12`, `x.py:0`.")]
        got = [(t, s, e) for _, t, _, s, e in report.iter_citations(lines)]
        self.assertEqual(got, [("main.py:12", 12, 12), ("Dockerfile", None, None), ("a/b.py:3-5", 3, 5)])

    def test_citations_in_code_fences_ignored(self):
        lines = [(1, "```"), (2, "`nope.py:1`"), (3, "```")]
        self.assertEqual(list(report.iter_citations(lines)), [])


class DiffQueueTest(ReportBase):
    def test_diff_without_previous(self):
        self.assertIsNone(report.diff_report(self.open()["dir"], self.home)["previous"])

    def test_diff_with_previous(self):
        a = self.open()
        self.write_report(a, good_report())
        self.repo.commit({"requirements.txt": "chromadb\n", "src/demo/new.py": "x = 1\n"}, message="more",
                         date="2026-02-01T12:00:00+00:00")
        info = fetch.fetch_repo(str(self.repo.path), home=Path(self.home))
        report.register_repo(self.slug, info, self.home)
        b = self.open()
        self.write_report(b, good_report().replace("## Appendix", "## Appendix\n\n### Extra\n"))
        d = report.diff_report(b["dir"], self.home)
        self.assertEqual(d["commits"], 1)
        self.assertEqual((d["sha_from"], d["sha_to"]), (json.loads(Path(a["dir"], "meta.json").read_text())["sha"], self.repo.sha))
        self.assertIn("chromadb", d["dependencies_added"])
        self.assertIn("Extra", d["headings_added"])
        self.assertTrue(Path(b["dir"], "changes.md").is_file())

    def test_queue_ranks_detections_then_glossary_and_filters_profile(self):
        res = self.open()
        sig_path = Path(res["dir"], "signals.json")
        sig = json.loads(sig_path.read_text())
        sig["detections"] = [
            {"id": "a-one", "category": "protocol", "label": "A", "evidence": [{"path": "x", "line": 1, "match": "m"}]},
            {"id": "b-two", "category": "protocol", "label": "B", "evidence": [{"path": "x", "line": 1, "match": "m"}] * 3},
            {"id": "c-three", "category": "protocol", "label": "C", "evidence": [{"path": "x", "line": 1, "match": "m"}] * 2},
        ]
        sig_path.write_text(json.dumps(sig))
        self.write_report(res, good_report())
        profile.set_level("c-three", "can_explain", evidence="e", new=True, home=self.home)
        q = report.build_queue(res["dir"], self.home)["queue"]
        ids = [i["id"] for i in q]
        self.assertEqual(ids[:2], ["b-two", "a-one"])
        self.assertNotIn("c-three", ids)
        self.assertIn("mcp", ids[2:] + ["mcp"])
        self.assertIn("leitner-box", ids)
        self.assertEqual([i["source"] for i in q][:2], ["detection", "detection"])
        self.assertEqual(q[-1]["source"], "glossary")


if __name__ == "__main__":
    unittest.main()
