import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from fakerepo import make_repo  # noqa: E402

CLI = os.path.join(os.path.dirname(HERE), "kasif.py")
FILES = {
    "README.md": "# Demo\n\nAn MCP server.\n",
    "pyproject.toml": '[project]\nname = "demo"\ndependencies = ["mcp"]\n',
    "src/server.py": "from mcp.server import Server\n\nserver = Server('d')\n",
}


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        self.repo = make_repo(self.tmp.name, FILES)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args, env=None):
        e = dict(os.environ, KASIF_HOME=self.home)
        e.update(env or {})
        r = subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, env=e, timeout=120)
        try:
            out = json.loads(r.stdout)
        except ValueError:
            self.fail(f"stdout is not JSON: {r.stdout!r} stderr={r.stderr!r}")
        return r.returncode, out

    def test_init_and_config(self):
        code, out = self.run_cli("init")
        self.assertEqual(code, 0)
        self.assertIn("config.json", out["created"])
        self.assertEqual(self.run_cli("config", "set", "language", "tr")[0], 0)
        self.assertEqual(self.run_cli("config", "get", "language")[1], {"language": "tr"})
        self.assertEqual(self.run_cli("config", "get")[1]["language"], "tr")
        code, out = self.run_cli("config", "set", "language", "xx")
        self.assertEqual((code, out["ok"]), (2, False))
        self.assertEqual(self.run_cli("config", "set", "language")[0], 2)

    def test_usage_errors_exit_2(self):
        self.assertEqual(self.run_cli("bogus")[0], 2)
        self.assertEqual(self.run_cli("open")[0], 2)
        self.assertEqual(self.run_cli("open", "--slug", "x", "--depth", "huge")[0], 2)
        self.assertEqual(self.run_cli("fetch", "ssh://git@host/a/b")[0], 2)
        self.assertEqual(self.run_cli("lab", "--concept", "../x")[0], 2)

    def test_blocked_exit_3_when_clone_needs_auth(self):
        fake = Path(self.tmp.name, "bin")
        fake.mkdir()
        g = fake / "git"
        g.write_text("#!/bin/sh\necho 'fatal: could not read Username for https://github.com' >&2\nexit 128\n")
        g.chmod(g.stat().st_mode | stat.S_IEXEC)
        code, out = self.run_cli("fetch", "https://github.com/some/private",
                                 env={"PATH": f"{fake}:{os.environ['PATH']}"})
        self.assertEqual(code, 3, out)
        self.assertFalse(out["ok"])

    def test_full_flow(self):
        code, f = self.run_cli("fetch", str(self.repo.path))
        self.assertEqual(code, 0, f)
        slug = f["slug"]
        self.assertEqual(f["sha"], self.repo.sha)
        code, sig = self.run_cli("signals", "--slug", slug)
        self.assertEqual(code, 0)
        self.assertIn("mcp", [d["id"] for d in sig["detections"]])
        code, op = self.run_cli("open", "--slug", slug, "--depth", "report")
        self.assertEqual(code, 0, op)
        self.assertTrue(os.path.isfile(op["files"]["codemap"]))
        Path(op["dir"], "report.md").write_text("# local/demo\n\nnothing\n")
        code, chk = self.run_cli("check", "--dir", op["dir"])
        self.assertEqual(code, 1)
        self.assertFalse(chk["ok"])
        self.assertTrue(chk["errors"])
        code, ls = self.run_cli("list", "--slug", slug)
        self.assertEqual((code, len(ls["reports"])), (0, 1))
        code, d = self.run_cli("diff", "--dir", op["dir"])
        self.assertEqual((code, d["previous"]), (0, None))
        code, q = self.run_cli("queue", "--dir", op["dir"])
        self.assertEqual(code, 0)
        self.assertIn("mcp", [i["id"] for i in q["queue"]])
        code, op2 = self.run_cli("open", "--slug", slug, "--depth", "card")
        self.assertEqual(code, 0)
        self.assertNotIn("codemap", op2["files"])

    def test_open_unfetched_slug_exit_2(self):
        self.assertEqual(self.run_cli("open", "--slug", "local__nope__00000000")[0], 2)

    def test_profile_commands(self):
        run = self.run_cli
        code, out = run("profile", "set", "my-concept", "heard", "--new")
        self.assertEqual((code, out["box"]), (0, 1))
        self.assertEqual(run("profile", "set", "my-concept", "can_explain")[0], 2)
        code, out = run("profile", "set", "my-concept", "can_explain", "--evidence", "explained it")
        self.assertEqual((code, out["level"], out["box"]), (0, "can_explain", 2))
        code, out = run("profile", "set", "my-concept", "can_explain", "--evidence", "again")
        self.assertEqual(out["box"], 2)
        self.assertEqual(run("profile", "set", "my-concept", "used", "--wrong", "--evidence", "x")[0], 2)
        code, out = run("profile", "set", "my-concept", "can_explain", "--wrong", "--evidence", "mixed up")
        self.assertEqual((code, out["box"], out["evidence"][-1]), (0, 1, "mixed up"))
        self.assertEqual(run("profile", "set", "not-known", "heard")[0], 2)
        self.assertEqual(run("profile", "get", "my-concept")[1]["concepts"]["my-concept"]["level"], "can_explain")
        code, out = run("profile", "due", "--today", "2099-01-01")
        self.assertEqual([i["concept"] for i in out["due"]], ["my-concept"])
        self.assertEqual(run("profile", "due", "--today", "2000-01-01")[1]["due"], [])

    def test_profile_review_command(self):
        run = self.run_cli
        run("profile", "set", "my-concept", "can_explain", "--new", "--evidence", "ok")
        code, out = run("profile", "review", "my-concept", "--correct", "--evidence", "recalled")
        self.assertEqual((code, out["box"], out["level"]), (0, 2, "can_explain"))
        code, out = run("profile", "review", "my-concept", "--wrong")
        self.assertEqual((code, out["box"], out["level"]), (0, 1, "can_explain"))
        self.assertEqual(run("profile", "review", "my-concept")[0], 2)
        self.assertEqual(run("profile", "review", "my-concept", "--correct", "--wrong")[0], 2)
        self.assertEqual(run("profile", "review", "nope-x", "--correct")[0], 2)

    def test_unexpected_exception_prints_json_and_exits_1(self):
        import importlib.util
        import io
        from unittest import mock
        spec = importlib.util.spec_from_file_location("kasif_cli", CLI)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        buf = io.StringIO()
        with mock.patch.object(mod, "run", side_effect=ValueError("boom")), \
                mock.patch.object(mod.sys, "stdout", buf), mock.patch.object(mod.sys, "stderr", io.StringIO()):
            code = mod.main(["list"])
        out = json.loads(buf.getvalue())
        self.assertEqual((code, out["ok"], out["exit"]), (1, False, 1))
        self.assertIn("boom", out["error"])

    def test_init_does_not_copy_rules_and_concepts(self):
        code, out = self.run_cli("init")
        self.assertEqual(out["created"], ["config.json"])
        self.assertFalse(os.path.exists(os.path.join(self.home, "signals.json")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "concepts.json")))

    def test_lab(self):
        code, out = self.run_cli("lab", "--concept", "mcp")
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isdir(out["path"]))
        self.assertTrue(out["path"].startswith(self.home))


if __name__ == "__main__":
    unittest.main()
