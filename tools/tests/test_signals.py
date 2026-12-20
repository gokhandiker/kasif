import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fakerepo  # noqa: E402
from kasif import signals  # noqa: E402

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
NO_GH = signals.no_github


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {"KASIF_HOME": str(self.root / "kasif-home")})
        env.start()
        self.addCleanup(env.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def run_signals(self, files, github=NO_GH, slug="github.com__o__r", rules=None, **kw):
        kw.setdefault("date", "2026-12-01T10:00:00+00:00")
        repo = fakerepo.make_repo(self.root, files, **kw)
        return signals.collect(repo.path, slug=slug, sha=repo.sha, rules=rules, github=github,
                               now=NOW)

    @staticmethod
    def det(s, rid):
        for d in s["detections"]:
            if d["id"] == rid:
                return d
        return None

    @staticmethod
    def manifest(s, path):
        for m in s["manifests"]:
            if m["path"] == path:
                return m
        raise AssertionError(f"no manifest {path}")


class ManifestTests(Base):
    def test_all_manifest_types(self):
        files = {
            "package.json": json.dumps({"dependencies": {"express": "1", "@modelcontextprotocol/sdk": "1"},
                                         "devDependencies": {"jest": "1"}, "bin": {"x": "cli.js"}}),
            "pyproject.toml": '[project]\nname="p"\ndependencies=["Anthropic>=1", "fast_mcp[cli]"]\n'
                              '[project.optional-dependencies]\nrag=["chromadb"]\n'
                              '[project.scripts]\np="p.cli:main"\n',
            "requirements.txt": "# c\nOpenAI==1.0\n-r other.txt\nrank_bm25>=0.2 ; python_version>'3'\n",
            "requirements-dev.txt": "pytest\n",
            "setup.cfg": "[options]\ninstall_requires =\n    litellm>=1\n    ollama\n",
            "Pipfile": "[packages]\nflask = \"*\"\n[dev-packages]\npytest = \"*\"\n",
            "go.mod": "module x\n\nrequire (\n\tgithub.com/openai/openai-go v1.0.0\n\tgolang.org/x/sync v0.1.0 // indirect\n)\n",
            "Cargo.toml": "[package]\nname=\"x\"\n[dependencies]\ntokio = \"1\"\nrmcp = { version = \"1\" }\n"
                          "[dev-dependencies]\ntempfile = \"3\"\n[dependencies.serde]\nversion=\"1\"\n",
            "Gemfile": "source 'x'\ngem 'rails'\ngem \"ruby-openai\"\n",
            "pom.xml": "<project><dependencies><dependency><groupId>io.grpc</groupId>"
                       "<artifactId>grpc-netty</artifactId></dependency></dependencies></project>",
            "build.gradle": "dependencies {\n implementation 'com.squareup.okhttp3:okhttp:4.0'\n"
                            " testImplementation(\"junit:junit:4.13\")\n}\n",
            "gradle/libs.versions.toml": "[versions]\nk='1'\n[libraries]\nretrofit = \"com.squareup.retrofit2:retrofit:2.9\"\n"
                                         "moshi = { module = \"com.squareup.moshi:moshi\", version.ref = \"k\" }\n"
                                         "okio = { group = \"com.squareup.okio\", name = \"okio\" }\n",
            "Package.swift": "let p = Package(dependencies: [.package(url: \"https://github.com/apple/swift-nio.git\", from: \"2.0.0\")])",
            "Podfile": "pod 'Alamofire', '~> 5'\n",
            "composer.json": json.dumps({"require": {"php": ">=8", "ext-json": "*", "Guzzle/Http": "1"}}),
            "app/App.csproj": "<Project><ItemGroup><PackageReference Include=\"Microsoft.SemanticKernel\" Version=\"1\"/></ItemGroup></Project>",
            "pubspec.yaml": "name: a\ndependencies:\n  flutter:\n    sdk: flutter\n  http: ^1.0\ndev_dependencies:\n  test: ^1\n",
            "Dockerfile": "FROM --platform=linux/amd64 python:3.12-slim AS base\nFROM scratch\nCMD [\"python\"]\n",
            "docker-compose.yml": "services:\n  db:\n    image: qdrant/qdrant:v1.9\n  x:\n    image: \"${IMG}\"\n",
        }
        s = self.run_signals(files)
        m = self.manifest
        self.assertEqual(m(s, "package.json")["dependencies"],
                         ["@modelcontextprotocol/sdk", "express", "jest"])
        self.assertEqual(m(s, "package.json")["ecosystem"], "npm")
        self.assertEqual(m(s, "pyproject.toml")["dependencies"], ["anthropic", "chromadb", "fast-mcp"])
        self.assertEqual(m(s, "requirements.txt")["dependencies"], ["openai", "rank-bm25"])
        self.assertEqual(m(s, "requirements-dev.txt")["dependencies"], ["pytest"])
        self.assertEqual(m(s, "setup.cfg")["dependencies"], ["litellm", "ollama"])
        self.assertEqual(m(s, "Pipfile")["dependencies"], ["flask", "pytest"])
        self.assertIn("github.com/openai/openai-go", m(s, "go.mod")["dependencies"])
        self.assertEqual(m(s, "Cargo.toml")["dependencies"], ["rmcp", "serde", "tempfile", "tokio"])
        self.assertEqual(m(s, "Gemfile")["dependencies"], ["rails", "ruby-openai"])
        self.assertEqual(m(s, "pom.xml")["dependencies"], ["io.grpc:grpc-netty"])
        self.assertEqual(m(s, "build.gradle")["dependencies"],
                         ["com.squareup.okhttp3:okhttp", "junit:junit"])
        self.assertEqual(m(s, "gradle/libs.versions.toml")["dependencies"],
                         ["com.squareup.moshi:moshi", "com.squareup.okio:okio",
                          "com.squareup.retrofit2:retrofit"])
        self.assertEqual(m(s, "Package.swift")["dependencies"], ["swift-nio"])
        self.assertEqual(m(s, "Podfile")["dependencies"], ["Alamofire"])
        self.assertEqual(m(s, "composer.json")["dependencies"], ["guzzle/http"])
        self.assertEqual(m(s, "app/App.csproj")["dependencies"], ["Microsoft.SemanticKernel"])
        self.assertEqual(m(s, "pubspec.yaml")["dependencies"], ["http", "test"])
        self.assertEqual(m(s, "Dockerfile")["dependencies"], ["python"])
        self.assertEqual(m(s, "Dockerfile")["ecosystem"], "docker")
        self.assertEqual(m(s, "docker-compose.yml")["dependencies"], ["qdrant/qdrant"])
        paths = [x["path"] for x in s["manifests"]]
        self.assertEqual(paths, sorted(paths))

    def test_entrypoints(self):
        s = self.run_signals({
            "pyproject.toml": '[project]\nname="p"\n[project.scripts]\np="pkg.cli:main"\n',
            "src/pkg/cli.py": "def main(): pass\n",
            "src/pkg/__main__.py": "print(1)\n",
            "package.json": json.dumps({"bin": {"t": "x.js"}}),
            "cmd/tool/main.go": "package main\n",
            "run.py": "if __name__ == '__main__':\n    pass\n",
            "Dockerfile": "FROM python:3\nENTRYPOINT [\"p\"]\n",
        })
        kinds = {(e["path"], e["kind"]) for e in s["entrypoints"]}
        self.assertIn(("src/pkg/cli.py", "console_script"), kinds)
        self.assertIn(("src/pkg/__main__.py", "module_main"), kinds)
        self.assertIn(("package.json", "npm_bin"), kinds)
        self.assertIn(("cmd/tool/main.go", "go_main"), kinds)
        self.assertIn(("run.py", "script_main"), kinds)
        self.assertIn(("Dockerfile", "docker_cmd"), kinds)

    def test_pyproject_regex_fallback(self):
        text = ('[build-system]\nrequires = ["hatchling"]\n[project]\nname="p"\n'
                'dependencies = [\n  "mcp>=1",\n  "Lang_Graph[x]",\n]\n'
                '[project.optional-dependencies]\nx = ["chromadb"]\n'
                '[tool.poetry.dependencies]\npython = "^3.10"\nopenai = "^1"\n'
                '[project.scripts]\nq = "q.cli:main"\n')
        deps, scripts = signals._pyproject_regex(text)
        self.assertEqual(sorted(deps), ["Lang_Graph[x]", "chromadb", "hatchling", "mcp>=1", "openai"])
        self.assertEqual(scripts, ["q.cli:main"])

    def test_invalid_manifest_is_warning_not_error(self):
        s = self.run_signals({"package.json": "{not json"})
        self.assertTrue(any("package.json" in w for w in s["warnings"]))


class DetectionTests(Base):
    def test_dep_line_and_dedupe(self):
        s = self.run_signals({"requirements.txt": "x\nchromadb==1\n"})
        d = self.det(s, "chroma")
        self.assertEqual(d["evidence"][0], {"path": "requirements.txt", "line": 2,
                                            "match": "dependency: chromadb", "where": "config"})

    def test_skip_vendored_dirs(self):
        s = self.run_signals({"node_modules/x/index.js": "import openai from 'openai'\n",
                              "vendor/a.py": "import openai\n", "src/a.py": "x = 1\n"})
        self.assertIsNone(self.det(s, "openai"))
        self.assertEqual([l["name"] for l in s["languages"]], ["Python"])

    def test_languages_counted(self):
        s = self.run_signals({"a.py": "x = 1\ny = 2\n", "b.ts": "const a = 1\n", "c.py": "z\n",
                              "app.min.js": "var a=1;" * 10, "README.md": "# hi\n"})
        langs = {l["name"]: (l["files"], l["lines"]) for l in s["languages"]}
        self.assertEqual(langs["Python"], (2, 3))
        self.assertEqual(langs["TypeScript"], (1, 1))
        self.assertEqual(s["languages"][0]["name"], "Python")

    def test_symlinks_not_followed(self):
        repo = fakerepo.make_repo(self.root, {"a.txt": "x"})
        os.symlink("/etc/hosts", repo.path / "link.py")
        s = signals.collect(repo.path, slug="local__r__12345678", sha=repo.sha, github=NO_GH, now=NOW)
        self.assertEqual(s["languages"], [])


class StatusTests(Base):
    def test_status_from_git(self):
        s = self.run_signals(
            {"README.md": "hi\n"}, tag="v0.1.0",
            commits=[{"files": {"a": "1"}, "date": "2026-12-10T10:00:00+00:00",
                      "author": ("Bob", "bob@example.com"), "tag": "v0.2.0"},
                     {"files": {"b": "1"}, "date": "2026-06-01T10:00:00+00:00",
                      "author": ("Cy", "cy@example.com")}])
        st = s["status"]
        self.assertEqual(st["last_commit"], "2026-06-01")
        self.assertEqual(st["commits_90d"], 0)
        self.assertEqual([r["tag"] for r in st["releases"]], ["v0.2.0", "v0.1.0"])
        self.assertEqual(st["releases"][0]["date"], "2026-12-10")

    def test_activity_window(self):
        s = self.run_signals(
            {"a": "1"}, author=("A", "a@example.com"),
            commits=[{"files": {"b": "1"}, "date": "2026-12-05T10:00:00+00:00",
                      "author": ("B", "b@example.com")},
                     {"files": {"c": "1"}, "date": "2026-12-06T10:00:00+00:00",
                      "author": ("B", "B@example.com")}])
        self.assertEqual(s["status"]["last_commit"], "2026-12-06")
        self.assertEqual(s["status"]["commits_90d"], 3)
        self.assertEqual(s["status"]["contributors_90d"], 2)

    def test_deprecated_and_successor_hints(self):
        s = self.run_signals({"README.md": "# X\nThis project is no longer maintained.\n"
                                           "It has moved to acme/new.\n```\ndeprecated in code\n```\n"})
        self.assertTrue(s["status"]["deprecated_hint"].startswith("README:2:"))
        self.assertTrue(s["status"]["successor_hint"].startswith("README:3:"))
        s2 = self.run_signals({"README.md": "```\ndeprecated\n```\nfine\n"}, name="r2")
        self.assertIsNone(s2["status"]["deprecated_hint"])

    def test_github_injected(self):
        calls = []

        def gh(owner, repo):
            calls.append((owner, repo))
            return {"stargazers_count": 12, "forks_count": 3, "open_issues_count": 1,
                    "topics": ["b", "a"], "license": {"spdx_id": "MIT"}, "homepage": "",
                    "description": "d", "archived": True}
        s = self.run_signals({"a": "1"}, github=gh, slug="github.com__owner__repo")
        self.assertEqual(calls, [("owner", "repo")])
        self.assertEqual(s["github"], {"stars": 12, "forks": 3, "open_issues": 1, "topics": ["a", "b"],
                                       "license_spdx": "MIT", "homepage": None, "description": "d",
                                       "archived": True, "disabled": None, "pushed_at": None,
                                       "size_kb": None})
        self.assertTrue(s["status"]["archived"])

    def test_github_failure_is_warning(self):
        def boom(o, r):
            raise OSError("down")
        s = self.run_signals({"a": "1"}, github=boom)
        self.assertIsNone(s["github"])
        self.assertTrue(any("github api unavailable" in w for w in s["warnings"]))

    def test_github_not_called_for_other_hosts(self):
        called = []
        s = self.run_signals({"a": "1"}, github=lambda o, r: called.append(1),
                             slug="gitlab.com__g__p")
        self.assertEqual(called, [])
        self.assertIsNone(s["github"])
        self.assertIsNone(s["status"]["archived"])

    def test_default_github_without_network(self):
        with mock.patch.object(signals.shutil, "which", return_value=None), \
                mock.patch.object(signals.urllib.request, "urlopen", side_effect=OSError("no net")):
            with self.assertRaises(OSError):
                signals.default_github("o", "r")


class ContentSignalTests(Base):
    def test_agent_loop_candidate(self):
        code = ("import openai\n\ndef run(client, messages):\n"
                "    while True:\n"
                "        resp = client.chat.completions.create(model='m', messages=messages)\n"
                "        msg = resp.choices[0].message\n"
                "        if not msg.tool_calls:\n"
                "            return msg\n"
                "        for call in msg.tool_calls:\n"
                "            messages.append({'role': 'tool', 'content': run_tool(call)})\n"
                "\ndef other():\n    for i in range(3):\n        print(i)\n")
        s = self.run_signals({"src/agent.py": code, "tests/test_agent.py": code})
        self.assertEqual(s["agent_loop_candidates"],
                         [{"path": "src/agent.py", "line": 4,
                           "why": "while loop calling a chat API and handling tool calls"}])

    def test_prompts(self):
        long = "x" * 300
        s = self.run_signals({
            "prompts/system.md": "You are helpful",
            "agent.prompt": "hello",
            "tpl/chat.j2": "{# #} system: be nice",
            "tpl/other.j2": "plain {{ x }}",
            "src/a.py": f'SYSTEM_PROMPT = """{long}"""\nSHORT_PROMPT = "hi"\n',
            "src/b.ts": f"export const REVIEW_PROMPT = `{long}`;\n",
        })
        got = {(p["path"], p["kind"]) for p in s["prompts"]}
        self.assertIn(("prompts/system.md", "prompt_file"), got)
        self.assertIn(("agent.prompt", "prompt_file"), got)
        self.assertIn(("tpl/chat.j2", "prompt_template"), got)
        self.assertNotIn(("tpl/other.j2", "prompt_template"), got)
        self.assertIn(("src/a.py", "prompt_constant"), got)
        self.assertIn(("src/b.ts", "prompt_constant"), got)
        self.assertEqual([p for p in s["prompts"] if p["path"] == "src/a.py"][0]["line"], 1)
        self.assertEqual(len([p for p in s["prompts"] if p["path"] == "src/a.py"]), 1)

    def test_secrets_value_never_stored(self):
        aws = "AKIA" + "ABCDEFGHIJKLMNOP"
        gh = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
        key = "sk-" + "Zk3jH8sLmQ9vXw2PqRt5Yb7N"
        pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIB\n-----END RSA PRIVATE KEY-----\n"
        s = self.run_signals({
            "src/a.py": f"KEY = '{aws}'\n", "cfg/.env": "A=1\n", ".env.example": "A=\n",
            "x/gh.txt": gh, "n/k.py": f'client = X(api_key="{key}")\n', "keys/id_rsa": "x",
            "k/server.pem": pem, "docs/placeholder.md": "use sk-xxxxxxxxxxxxxxxxxxxxxxxx here\n",
        })
        found = {(x["path"], x["type"]) for x in s["secrets_suspected"]}
        self.assertEqual(found, {
            ("src/a.py", "aws_access_key_id"), ("cfg/.env", "env_file"), ("x/gh.txt", "github_token"),
            ("n/k.py", "api_key_pattern"), ("keys/id_rsa", "key_file"), ("k/server.pem", "private_key")})
        dumped = json.dumps(s)
        for secret in (aws, gh, key, "MIIB"):
            self.assertNotIn(secret, dumped)
        for entry in s["secrets_suspected"]:
            self.assertEqual(set(entry), {"path", "type"})

    def test_invisible_unicode(self):
        s = self.run_signals({
            "AGENTS.md": "ok\nhidden\u200b text\u202e here\n", "README.md": "\ufeffbom only\n",
            "notes.md": "tag \U000e0041 char\n", "src/a.py": "x = '\u200b'\n"})
        got = {(u["path"], u["line"]): u["codepoints"] for u in s["invisible_unicode"]}
        self.assertEqual(got[("AGENTS.md", 2)], ["U+200B", "U+202E"])
        self.assertEqual(got[("notes.md", 1)], ["U+E0041"])
        self.assertNotIn(("README.md", 1), got)
        self.assertNotIn(("src/a.py", 1), got)

    def test_readme_claims(self):
        s = self.run_signals({"README.md": (
            "# Fast\n![badge](x)\nWe are 10x faster than the rest. Install with pip.\n"
            "```\nbenchmark 50% faster\n```\nIt scales to 95% of cases and is state-of-the-art.\n"
            "Plain sentence about usage here.\n")})
        texts = [c["text"] for c in s["readme_claims"]]
        self.assertEqual(texts, ["We are 10x faster than the rest.",
                                 "It scales to 95% of cases and is state-of-the-art."])
        self.assertEqual([c["line"] for c in s["readme_claims"]], [3, 7])

    def test_readme_claims_capped(self):
        s = self.run_signals({"README.md": "\n".join(f"Claim number {i} is 2x faster." for i in range(40))})
        self.assertEqual(len(s["readme_claims"]), 20)

    def test_papers(self):
        s = self.run_signals({
            "README.md": "See arXiv:2310.06770 and https://arxiv.org/abs/2005.14165v2.\n",
            "docs/p.md": "doi 10.1145/3366423.3380211. Again arXiv:2310.06770\n"})
        ids = {p["id"]: (p["path"], p["line"]) for p in s["papers"]}
        self.assertEqual(ids["arXiv:2310.06770"], ("README.md", 1))
        self.assertIn("arXiv:2005.14165", ids)
        self.assertIn("doi:10.1145/3366423.3380211", ids)

    def test_misc_inventory(self):
        s = self.run_signals({
            "AGENTS.md": "a", "CLAUDE.md": "b", ".cursorrules": "c", ".claude/agents/x.md": "d",
            ".github/workflows/test.yml": "on: push\n", ".gitlab-ci.yml": "x: 1\n",
            "README.md": "r", "docs/architecture.md": "a", "docs/deep/x.md": "b",
            "tests/test_a.py": "def test(): pass\n", "tests/unit/test_b.py": "pass\n",
            "web/__tests__/a.test.ts": "x\n", "pytest.ini": "[pytest]\n"})
        self.assertEqual({a["path"] for a in s["ai_config"]},
                         {"AGENTS.md", "CLAUDE.md", ".cursorrules", ".claude/agents/x.md"})
        self.assertEqual([c["path"] for c in s["ci"]], [".github/workflows/test.yml", ".gitlab-ci.yml"])
        docs = [d["path"] for d in s["docs"]]
        self.assertEqual(docs[0], "README.md")
        self.assertIn("docs/architecture.md", docs)
        self.assertEqual(s["tests"]["dirs"], ["tests", "web/__tests__"])
        self.assertEqual(s["tests"]["frameworks"], ["pytest"])


class EvidenceLocationTests(Base):
    def rules(self):
        return signals.load_rules(self.root / "nohome")

    def test_where_classification(self):
        w = signals.where_of
        self.assertEqual(w("src/agents/run.py"), "src")
        self.assertEqual(w("examples/a/main.py"), "example")
        self.assertEqual(w("example/x.py"), "example")
        self.assertEqual(w("samples/x.py"), "example")
        self.assertEqual(w("demo/x.py"), "example")
        self.assertEqual(w("tests/unit/a.py"), "test")
        self.assertEqual(w("pkg/test_a.py"), "test")
        self.assertEqual(w("pkg/a_test.go"), "test")
        self.assertEqual(w("docs/guide.md"), "docs")
        self.assertEqual(w("README.md"), "docs")
        self.assertEqual(w("pyproject.toml"), "config")
        self.assertEqual(w("package.json"), "config")
        self.assertEqual(w("requirements.txt"), "config")

    def test_evidence_is_tagged(self):
        s = self.run_signals({"src/a.py": "import openai\n", "examples/b.py": "import openai\n",
                              "tests/test_c.py": "import openai\n", "docs/d.md": "x\n",
                              "requirements.txt": "openai\n"}, rules=self.rules())
        d = self.det(s, "openai")
        self.assertEqual({e["path"]: e["where"] for e in d["evidence"]},
                         {"requirements.txt": "config", "src/a.py": "src", "examples/b.py": "example",
                          "tests/test_c.py": "test"})

    def test_mcp_role_from_src_client_not_examples_server(self):
        """openai-agents-python shape: SDK client code in src, a FastMCP server only in examples."""
        s = self.run_signals({
            "pyproject.toml": '[project]\nname="a"\ndependencies=["mcp"]\n',
            "src/agents/mcp/server.py": (
                "from mcp import ClientSession, StdioServerParameters\n"
                "from mcp.client.stdio import stdio_client\n"
                "from mcp.client.streamable_http import streamablehttp_client\n"),
            "examples/mcp/filesystem/server.py": "from mcp.server.fastmcp import FastMCP\nmcp = FastMCP('x')\n",
            "examples/a/server.py": "from mcp.server.fastmcp import FastMCP\n",
            "examples/b/server.py": "from mcp.server.fastmcp import FastMCP\n",
            "examples/c/server.py": "from mcp.server.fastmcp import FastMCP\n",
            "tests/test_mcp.py": "from mcp.server.fastmcp import FastMCP\n"}, rules=self.rules())
        d = self.det(s, "mcp")
        self.assertEqual(d["role_hint"], "client")
        self.assertNotIn("role_source", d)

    def test_role_falls_back_to_examples_with_label(self):
        s = self.run_signals({"examples/s/server.py": "from mcp.server.fastmcp import FastMCP\n",
                              "tests/test_x.py": "from mcp import ClientSession\n"}, rules=self.rules())
        d = self.det(s, "mcp")
        self.assertEqual((d["role_hint"], d["role_source"]), ("server", "examples"))

    def test_role_ignores_tests_and_docs(self):
        s = self.run_signals({"tests/test_x.py": "from mcp import ClientSession\n",
                              "docs/a.md": "ClientSession\n"}, rules=self.rules())
        d = self.det(s, "mcp")
        self.assertIsNone(d["role_hint"])

    def test_ts_sdk_client_pattern(self):
        s = self.run_signals({
            "package.json": json.dumps({"dependencies": {"@modelcontextprotocol/sdk": "1"}}),
            "src/c.ts": "import { Client } from '@modelcontextprotocol/sdk/client/index.js';\n"},
            rules=self.rules())
        self.assertEqual(self.det(s, "mcp")["role_hint"], "client")

    def test_server_json_needs_mcp_schema(self):
        mcp_schema = {"$schema": "https://static.modelcontextprotocol.io/schemas/2025-07-09/server.schema.json",
                      "name": "x"}
        s = self.run_signals({"a/server.json": json.dumps({"name": "plain", "port": 1})}, rules=self.rules())
        self.assertIsNone(self.det(s, "mcp"))
        s = self.run_signals({"a/server.json": json.dumps(mcp_schema)}, rules=self.rules())
        self.assertIn("a/server.json", [e["path"] for e in self.det(s, "mcp")["evidence"]])

    def test_swe_bench_text_only_in_eval_code_not_readme(self):
        s = self.run_signals({"README.md": "We beat SWE-bench scores.\n", "docs/x.md": "SWE-bench\n"},
                             rules=self.rules())
        self.assertIsNone(self.det(s, "swe-bench"))
        s = self.run_signals({"eval/run.py": "# runs SWE-bench lite\n"}, rules=self.rules())
        self.assertIsNotNone(self.det(s, "swe-bench"))


class AgentLoopTests(Base):
    RUN = (
        "class Runner:\n"
        "    async def run(self, agent, input):\n"
        "        while True:\n"
        "            turn = await self._run_single_turn(agent, input)\n"
        "            result = await self.get_new_response(agent, turn)\n"
        "            if isinstance(result.next_step, NextStepHandoff):\n"
        "                agent = result.next_step.new_agent\n"
        "            elif result.tool_calls:\n"
        "                continue\n"
        "            else:\n"
        "                return result\n")
    # model call lives in the enclosing function, not in the loop body
    FUNC = (
        "async def run(client, messages, tools):\n"
        "    resp = await client.responses.create(model='m', input=messages)\n"
        "    while True:\n"
        "        step = process(resp)\n"
        "        if step.done:\n"
        "            break\n"
        "        run_tool(step.function_call)\n")

    def test_agent_sdk_loop_detected(self):
        s = self.run_signals({"src/agents/run.py": self.RUN})
        got = s["agent_loop_candidates"]
        self.assertEqual([(c["path"], c["line"]) for c in got], [("src/agents/run.py", 3)])

    def test_loop_with_model_call_in_enclosing_function(self):
        s = self.run_signals({"src/agent.py": self.FUNC})
        self.assertEqual([c["line"] for c in s["agent_loop_candidates"]], [3])
        self.assertIn("function", s["agent_loop_candidates"][0]["why"])

    def test_examples_tests_and_docs_are_not_candidates(self):
        s = self.run_signals({"examples/a.py": self.RUN, "tests/test_a.py": self.RUN,
                              "docs/a.md": self.RUN, "example/b.py": self.FUNC})
        self.assertEqual(s["agent_loop_candidates"], [])

    def test_ranked_and_capped_at_five(self):
        files = {f"src/m{i}.py": self.RUN for i in range(8)}
        files["src/best.py"] = (
            "def run(client, m):\n    while True:\n"
            "        r = client.chat.completions.create(model='x', messages=m)\n"
            "        if not r.tool_calls:\n            return r\n"
            "        m.append({'role': 'tool', 'content': call_tool(r.tool_calls)})\n")
        s = self.run_signals(files)
        got = s["agent_loop_candidates"]
        self.assertEqual(len(got), 5)
        self.assertEqual(got[0]["path"], "src/best.py")

    def test_plain_loops_are_not_candidates(self):
        s = self.run_signals({"src/a.py": "def f(xs):\n    for x in xs:\n        print(x)\n"})
        self.assertEqual(s["agent_loop_candidates"], [])


class SecretsLocationTests(Base):
    def test_test_secrets_are_counted_not_listed(self):
        aws = "AKIA" + "ABCDEFGHIJKLMNOP"
        s = self.run_signals({"src/a.py": f"K='{aws}'\n", "tests/test_a.py": f"K='{aws}'\n",
                              "tests/fixtures/.env": "A=1\n", "examples/x.py": f"K='{aws}'\n",
                              "test_data/b.py": "x\n"})
        self.assertEqual([x["path"] for x in s["secrets_suspected"]], ["src/a.py"])
        self.assertEqual(s["secrets_in_tests"], 3)
        self.assertNotIn(aws, json.dumps(s))


class ManifestRobustnessTests(Base):
    def test_odd_manifest_shapes_never_raise(self):
        s = self.run_signals({
            "a/pyproject.toml": '[project]\nname="a"\noptional-dependencies = []\ndependencies = "x"\n',
            "b/pyproject.toml": 'tool = "x"\n',
            "c/pyproject.toml": '[tool.poetry]\ngroup = "x"\ndependencies = []\n',
            "d/pyproject.toml": '[project]\ndependencies = [1, {a = 2}]\n[dependency-groups]\ndev = "s"\n',
            "e/composer.json": json.dumps({"require": 5}),
            "f/composer.json": json.dumps([1, 2]),
            "g/package.json": json.dumps({"dependencies": [], "devDependencies": {"x": 1}, "bin": 3}),
            "h/package.json": "[]"})
        self.assertIsInstance(s["manifests"], list)

    def test_unexpected_exception_in_a_manifest_becomes_a_warning(self):
        orig = signals._parse_manifest

        def boom(repo, rel, files_set, warnings):
            if rel.startswith("bad/"):
                raise RuntimeError("x")
            return orig(repo, rel, files_set, warnings)
        with mock.patch.object(signals, "_parse_manifest", boom):
            s = self.run_signals({"bad/package.json": "{}", "ok/package.json": '{"dependencies": {"a": "1"}}'})
        self.assertTrue(any("bad/package.json" in w and "skipped" in w for w in s["warnings"]))
        self.assertEqual([m["path"] for m in s["manifests"]], ["ok/package.json"])


class GithubFieldTests(Base):
    RAW = {"stargazers_count": 1, "archived": True, "disabled": False,
           "pushed_at": "2026-12-01T00:00:00Z", "size": 2048}

    def test_archived_disabled_pushed_size_mapped(self):
        s = self.run_signals({"a": "1"}, github=lambda o, r: dict(self.RAW), slug="github.com__o__r")
        self.assertTrue(s["status"]["archived"])
        self.assertFalse(s["status"]["disabled"])
        self.assertEqual(s["status"]["pushed_at"], "2026-12-01T00:00:00Z")
        self.assertEqual((s["github"]["archived"], s["github"]["size_kb"]), (True, 2048))

    def test_owner_repo_from_ident_not_slug_split(self):
        calls = []

        def gh(o, r):
            calls.append((o, r))
            return dict(self.RAW)
        repo = fakerepo.make_repo(self.root, {"a": "1"}, name="r2")
        s = signals.collect(repo.path, slug="github.com__o__my__repo", sha=repo.sha, github=gh, now=NOW,
                            ident={"host": "github.com", "owner": "o", "repo": "my__repo"})
        self.assertEqual(calls, [("o", "my__repo")])
        self.assertTrue(s["status"]["archived"])
        calls.clear()
        signals.collect(repo.path, slug="gitlab.com__o__r", sha=repo.sha, github=gh, now=NOW,
                        ident={"host": "gitlab.com", "owner": "o", "repo": "r"})
        self.assertEqual(calls, [])


class OutputShapeTests(Base):
    def test_shape_and_determinism(self):
        files = {"README.md": "hello\n", "src/a.py": "import openai\n", "package.json": "{}"}
        repo = fakerepo.make_repo(self.root, files)
        a = signals.collect(repo.path, slug="github.com__o__r", sha=repo.sha, github=NO_GH, now=NOW)
        b = signals.collect(repo.path, slug="github.com__o__r", sha=repo.sha, github=NO_GH, now=NOW)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        keys = {"slug", "sha", "collected_at", "status", "github", "languages", "manifests", "detections",
                "entrypoints", "prompts", "agent_loop_candidates", "ai_config", "docs", "ci", "tests",
                "papers", "secrets_suspected", "secrets_in_tests", "invisible_unicode", "readme_claims", "warnings"}
        self.assertEqual(set(a), keys)
        self.assertEqual(set(a["status"]), {"archived", "disabled", "pushed_at", "last_commit", "commits_90d", "contributors_90d",
                                            "releases", "deprecated_hint", "successor_hint"})
        self.assertEqual(a["collected_at"], "2026-12-20T12:00:00Z")
        json.dumps(a)

    def test_user_rules_override(self):
        home = self.root / "home"
        home.mkdir()
        (home / "signals.json").write_text(json.dumps(
            [{"id": "mine", "category": "infra", "label": "Mine", "files": ["**/mine.txt"]}]))
        merged = [r["id"] for r in signals.load_rules(home)]
        self.assertIn("mine", merged)
        self.assertIn("mcp", merged)
        self.assertGreater(len(signals.load_rules(self.root / "empty")), 50)
        s = self.run_signals({"x/mine.txt": "1"}, rules=signals.load_rules(home))
        self.assertEqual([d["id"] for d in s["detections"]], ["mine"])

    def test_user_rule_wins_by_id(self):
        home = self.root / "home"
        home.mkdir()
        (home / "signals.json").write_text(json.dumps(
            [{"id": "mcp", "category": "protocol", "label": "Mine", "files": ["**/only.txt"]}]))
        rules = signals.load_rules(home)
        self.assertEqual([r["label"] for r in rules if r["id"] == "mcp"], ["Mine"])
        self.assertEqual(len([r for r in rules if r["id"] == "mcp"]), 1)

    def test_bad_rule_is_skipped_with_warning(self):
        rules = [{"id": "bad", "category": "infra", "label": "Bad", "imports": ["("]},
                 {"id": "ok", "category": "infra", "label": "Ok", "files": ["a.txt"]}]
        s = self.run_signals({"a.txt": "1"}, rules=rules)
        self.assertEqual([d["id"] for d in s["detections"]], ["ok"])
        self.assertTrue(any("bad" in w for w in s["warnings"]))


if __name__ == "__main__":
    unittest.main()


class ManifestParsingIsLinear(unittest.TestCase):
    def test_pathological_toml_and_cfg_finish_fast(self):
        import time
        from kasif import signals as sg
        toml = "[project]\n" + "dependencies = [\n" + ('"a",\n' * 20000) + "x = [\n" * 5000
        cfg = "[options]\n" + "install_requires =\n" + ("  pkg\n" * 50000) + ("k=\n" * 50000)
        t0 = time.monotonic()
        list(sg._arrays(toml))
        list(sg._cfg_values(cfg))
        self.assertLess(time.monotonic() - t0, 2.0)

    def test_arrays_and_cfg_values_still_parse(self):
        from kasif import signals as sg
        body = 'dependencies = [\n  "openai>=1", # c ]\n  "mcp[cli]",\n]\nname = "x"\nreq = ["a"]\n'
        self.assertEqual(list(sg._arrays(body)), [("dependencies", ["openai>=1", "mcp[cli]"]), ("req", ["a"])])
        vals = list(sg._cfg_values("install_requires =\n  requests\n  click\nzip_safe = False\n"))
        self.assertEqual(vals[0].split(), ["requests", "click"])
