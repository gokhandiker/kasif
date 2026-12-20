import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fakerepo import make_repo  # noqa: E402
from kasif import codemap  # noqa: E402

PY = '''import os

class Agent:
    def __init__(self): pass
    def run(self): pass
    async def step(self): pass

def helper(x):
    return x

async def main():
    pass
'''


class HardenedGitTest(unittest.TestCase):
    def test_codemap_git_uses_hardened_argv_and_env(self):
        from unittest import mock
        seen = {}

        def fake_run(argv, **kw):
            seen.update(argv=argv, env=kw["env"])
            import subprocess
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        with mock.patch.object(codemap.subprocess, "run", fake_run):
            codemap.git("/some/clone", ["log", "-1"])
            codemap.churn_counts("/some/clone", "a" * 40)
        argv = seen["argv"]
        for flag in ("core.fsmonitor=false", "core.hooksPath=/dev/null", "protocol.file.allow=never",
                     "log.showSignature=false"):
            self.assertIn(flag, argv)
        self.assertIn("--no-renames", argv)
        env = seen["env"]
        self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertNotIn("GITHUB_TOKEN", env)

    def test_signals_git_run_is_hardened(self):
        from unittest import mock
        from kasif import fetch
        with mock.patch.object(fetch.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            fetch.git_run("/some/clone", ["log", "-1"])
        argv, kw = run.call_args[0][0], run.call_args[1]
        self.assertIn("protocol.file.allow=never", argv)
        self.assertEqual(kw["env"]["GIT_NO_LAZY_FETCH"], "1")


class CodemapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        files = {
            "README.md": "# demo\n",
            "src/agent.py": PY,
            "src/broken.py": "def (:\nclass Oops:\n  pass\n",
            "web/app.ts": "export class Server {}\nexport function start() {}\nexport const handler = 1;\n",
            "cmd/main.go": "package main\ntype Srv struct{}\nfunc (s *Srv) Serve() {}\nfunc main() {}\n",
            "lib/lib.rs": "pub struct Foo;\npub fn bar() {}\n",
            "node_modules/x/index.js": "function skipped() {}\n",
            "dist/out.js": "function skipped2() {}\n",
            "pb/a_pb2.py": "def generated(): pass\n",
        }
        self.repo = make_repo(self.tmp.name, files)
        self.sha = self.repo.sha
        self.signals = {
            "detections": [{"id": "mcp", "evidence": [{"path": "web/app.ts", "line": 1, "match": "x"}]}],
            "entrypoints": [{"path": "cmd/main.go", "kind": "main"}],
            "prompts": [], "agent_loop_candidates": [{"path": "src/agent.py", "line": 3}],
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_python_definitions_via_ast(self):
        defs = codemap.definitions("a.py", PY.encode())
        self.assertIn("class Agent[run, step]", defs)
        self.assertIn("def helper", defs)
        self.assertIn("async def main", defs)

    def test_python_syntax_error_falls_back_to_regex(self):
        defs = codemap.definitions("b.py", b"def (:\nclass Oops:\n  pass\n")
        self.assertIn("class Oops", defs)

    def test_regex_languages(self):
        self.assertIn("class Server", codemap.definitions("a.ts", b"export class Server {}\n"))
        self.assertIn("export handler", codemap.definitions("a.ts", b"export const handler = 1;\n"))
        go = codemap.definitions("a.go", b"type Srv struct{}\nfunc (s *Srv) Serve() {}\nfunc main() {}\n")
        self.assertIn("method Serve", go)
        self.assertIn("func main", go)
        self.assertIn("fn bar", codemap.definitions("a.rs", b"pub fn bar() {}\n"))

    def test_tree_skips_vendored_and_symlink_free(self):
        paths = [p for p, _ in codemap.list_tree(self.repo, self.sha)]
        self.assertIn("src/agent.py", paths)
        self.assertFalse(any(p.startswith(("node_modules", "dist")) for p in paths))

    def test_build_report_has_tree_and_ranked_files(self):
        md = codemap.build(self.repo, self.sha, self.signals, "report", 400)
        self.assertIn("## Directory tree", md)
        self.assertIn("src/ (", md)
        self.assertIn("`src/agent.py`", md)
        self.assertIn("class Agent[run, step]", md)
        self.assertNotIn("skipped", md)
        self.assertNotIn("a_pb2", md)

    def test_ranking_evidence_first_then_entrypoint_then_loop(self):
        tree = codemap.list_tree(self.repo, self.sha)
        order = [r[1] for r in codemap.rank_files(tree, self.signals, {})]
        self.assertEqual(order[:3], ["web/app.ts", "cmd/main.go", "src/agent.py"])

    def test_card_skips_codemap(self):
        self.assertIsNone(codemap.build(self.repo, self.sha, self.signals, "card"))

    def test_budget_respected(self):
        files = {f"pkg/m{i}.py": "\n".join(f"def fn_{i}_{j}(): pass" for j in range(12)) for i in range(150)}
        repo = make_repo(self.tmp.name, files, name="big")
        md = codemap.build(repo, repo.sha, {}, "report", 400)
        self.assertLessEqual(len(md), codemap.BUDGET_TOKENS["report"] * codemap.CHARS_PER_TOKEN + 200)
        self.assertIn("omitted by the budget", md)
        deep = codemap.build(repo, repo.sha, {}, "deep", 400)
        self.assertGreater(len(deep), len(md))

    def test_max_files_limit(self):
        md = codemap.build(self.repo, self.sha, self.signals, "report", 2)
        self.assertEqual(md.count("\n- `"), 2)


if __name__ == "__main__":
    unittest.main()
