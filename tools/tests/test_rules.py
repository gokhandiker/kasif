import json
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fakerepo  # noqa: E402
from kasif import defaults_dir, signals  # noqa: E402

CATEGORIES = {"llm_api", "agent_framework", "protocol", "transport", "vector_store", "retrieval",
              "memory", "sandbox", "eval", "observability", "ui", "infra", "build", "test",
              "language_runtime"}
REQUIRED_LABELS = [
    "OpenAI", "Anthropic", "Gemini", "Mistral", "Ollama", "LiteLLM", "vLLM", "llama.cpp",
    "Hugging Face", "LangChain", "LangGraph", "LlamaIndex", "CrewAI", "AutoGen", "Semantic Kernel",
    "DSPy", "Pydantic AI", "OpenAI Agents SDK", "Claude Agent SDK", "smolagents", "Haystack",
    "Mastra", "Vercel AI SDK", "Model Context Protocol", "Agent2Agent", "Language Server Protocol",
    "gRPC", "GraphQL", "WebSocket", "Server-Sent Events", "JSON-RPC", "OpenAPI", "Chroma", "Qdrant",
    "Weaviate", "Pinecone", "pgvector", "FAISS", "Milvus", "LanceDB", "tree-sitter", "BM25",
    "Rerankers", "mem0", "Letta", "Zep", "E2B", "Docker", "Firecracker", "WebAssembly", "Modal",
    "promptfoo", "DeepEval", "Ragas", "Inspect AI", "SWE-bench", "OpenAI Evals", "Langfuse",
    "LangSmith", "OpenTelemetry", "Phoenix", "Helicone", "FastAPI", "Flask", "Express", "Next.js",
    "Streamlit", "Gradio", "Textual", "Kubernetes", "Terraform"]
NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


def load(name):
    return json.loads((defaults_dir() / name).read_text(encoding="utf-8"))


class RuleFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load("signals.json")
        cls.concepts = load("concepts.json")

    def test_schema(self):
        ids = [r["id"] for r in self.rules]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 100)
        allowed = {"id", "category", "label", "deps", "deps_exclude", "imports", "files", "json_keys",
                   "text", "hints", "role_hints", "where", "files_json"}
        for r in self.rules:
            with self.subTest(rule=r["id"]):
                self.assertRegex(r["id"], r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
                self.assertIn(r["category"], CATEGORIES)
                self.assertTrue(r["label"])
                self.assertLessEqual(set(r), allowed)
                self.assertTrue(any(k in r for k in ("deps", "imports", "files", "json_keys", "text")))
                for k in ("imports", "text"):
                    for p in r.get(k, []):
                        re.compile(p, re.M)
                if r.get("imports") or r.get("text"):
                    self.assertTrue(r.get("hints"), "regex rules need a prefilter hint")
                    self.assertTrue(all(h == h.lower() for h in r["hints"]))
                for role, p in r.get("role_hints", {}).items():
                    self.assertIn(role, {"server", "client"})
                    re.compile(p, re.M)
                for d in r.get("deps", []):
                    self.assertEqual(d, d.lower() if not d.startswith("Microsoft.") else d)

    def test_every_rule_has_concept(self):
        for r in self.rules:
            self.assertIn(r["id"], self.concepts, r["id"])
            c = self.concepts[r["id"]]
            self.assertEqual(c["category"], r["category"])

    def test_concept_schema_and_links(self):
        self.assertGreaterEqual(len(self.concepts), 140)
        for cid, c in self.concepts.items():
            with self.subTest(concept=cid):
                self.assertRegex(cid, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
                self.assertEqual(set(c), {"label", "category", "summary", "related"})
                self.assertTrue(c["label"])
                self.assertTrue(c["summary"].endswith("."))
                self.assertLess(len(c["summary"]), 200)
                self.assertNotIn(cid, c["related"])
                for rel in c["related"]:
                    self.assertIn(rel, self.concepts)
        for cid in ("agent-loop", "tool-calling", "rag", "embeddings", "reranking", "function-calling",
                    "structured-output", "prompt-caching", "context-window", "json-rpc", "sse", "c4-model"):
            self.assertIn(cid, self.concepts)

    def test_design_coverage(self):
        labels = " | ".join(r["label"] for r in self.rules).lower()
        for needed in REQUIRED_LABELS:
            self.assertIn(needed.lower(), labels, needed)

    def test_no_personal_paths(self):
        for name in ("signals.json", "concepts.json"):
            text = (defaults_dir() / name).read_text(encoding="utf-8")
            self.assertNotIn("/" + "Users/", text)

    def test_user_concepts_merge_with_defaults(self):
        from kasif import profile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "concepts.json").write_text(json.dumps(
                {"mine": {"label": "Mine"}, "mcp": {"label": "My MCP"}}))
            merged = profile.load_concepts(d)
        self.assertEqual(merged["mine"]["label"], "Mine")
        self.assertEqual(merged["mcp"]["label"], "My MCP")
        self.assertIn("a2a", merged)
        self.assertGreaterEqual(len(merged), len(self.concepts))

    def test_loader_returns_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(signals.load_rules(d), self.rules)

    def test_no_rule_matches_empty_repo(self):
        with tempfile.TemporaryDirectory() as d:
            repo = fakerepo.make_repo(d, {"notes.txt": "nothing to see\n"})
            s = signals.collect(repo.path, slug="local__r__00000000", sha=repo.sha,
                                github=signals.no_github, now=NOW)
        self.assertEqual(s["detections"], [])


class SampleDetectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def detect(self, files):
        self.n += 1
        repo = fakerepo.make_repo(self.tmp.name, files, name=f"r{self.n}")
        s = signals.collect(repo.path, slug="local__r__00000000", sha=repo.sha,
                            rules=load("signals.json"), github=signals.no_github, now=NOW)
        return {d["id"]: d for d in s["detections"]}

    def test_mcp_server_python(self):
        d = self.detect({
            "pyproject.toml": '[project]\nname="s"\ndependencies=["mcp>=1.0"]\n',
            "server.py": "from mcp.server.fastmcp import FastMCP\n\nmcp = FastMCP('x')\n\n@mcp.tool()\ndef a(): ...\n"})
        self.assertEqual(d["mcp"]["role_hint"], "server")
        self.assertEqual(d["mcp"]["category"], "protocol")
        paths = {(e["path"], e["line"]) for e in d["mcp"]["evidence"]}
        self.assertIn(("server.py", 1), paths)
        self.assertIn(("pyproject.toml", 3), paths)

    def test_mcp_server_typescript(self):
        d = self.detect({
            "package.json": json.dumps({"dependencies": {"@modelcontextprotocol/sdk": "^1"}}),
            "src/index.ts": "import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';\n"
                            "const server = new McpServer({name:'x', version:'1'});\n"})
        self.assertEqual(d["mcp"]["role_hint"], "server")

    def test_mcp_client(self):
        d = self.detect({"agent.py": "from mcp import ClientSession, StdioServerParameters\n"
                                     "from mcp.client.stdio import stdio_client\n"})
        self.assertEqual(d["mcp"]["role_hint"], "client")

    def test_mcp_config_json(self):
        d = self.detect({".mcp.json": json.dumps({"mcpServers": {"fs": {"command": "x"}}})})
        self.assertIn(".mcp.json", {e["path"] for e in d["mcp"]["evidence"]})
        self.assertEqual(d["mcp"]["role_hint"], "client")
        d = self.detect({"config/tools.json": json.dumps({"a": {"mcpServers": {}}})})
        self.assertEqual([e["match"] for e in d["mcp"]["evidence"]], ['"mcpServers"'])

    def test_a2a_agent_card(self):
        card = {"name": "x", "defaultInputModes": ["text"], "skills": [{"id": "a"}],
                "capabilities": {}}
        d = self.detect({"public/.well-known/agent-card.json": json.dumps(card)})
        self.assertIn("a2a", d)
        d = self.detect({"card.json": json.dumps(card)})
        self.assertIn("a2a", d)
        d = self.detect({"app.py": "from a2a.server.apps import A2AStarletteApplication\n"})
        self.assertEqual(d["a2a"]["role_hint"], "server")
        d = self.detect({"c.py": "from a2a.client import A2AClient\n"})
        self.assertEqual(d["a2a"]["role_hint"], "client")

    def test_langgraph_not_langchain(self):
        d = self.detect({"requirements.txt": "langgraph==0.2\n",
                         "g.py": "from langgraph.graph import StateGraph\n"})
        self.assertIn("langgraph", d)
        self.assertNotIn("langchain", d)
        d = self.detect({"g.py": "from langchain_core.messages import HumanMessage\n"})
        self.assertIn("langchain", d)
        self.assertEqual(d["langchain"]["category"], "agent_framework")

    def test_chroma(self):
        d = self.detect({"requirements.txt": "chromadb\n", "a.py": "import chromadb\nc = chromadb.Client()\n",
                         "docker-compose.yml": "services:\n  c:\n    image: chromadb/chroma:latest\n"})
        self.assertEqual(d["chroma"]["category"], "vector_store")
        self.assertEqual(len(d["chroma"]["evidence"]), 3)
        self.assertIn("docker", d)

    def test_e2b(self):
        d = self.detect({"a.py": "from e2b_code_interpreter import Sandbox\n"})
        self.assertEqual(d["e2b"]["category"], "sandbox")
        d = self.detect({"a.ts": "import { Sandbox } from '@e2b/code-interpreter'\n"})
        self.assertIn("e2b", d)

    def test_promptfoo(self):
        d = self.detect({"evals/promptfooconfig.yaml": "prompts: []\n"})
        self.assertEqual(d["promptfoo"]["category"], "eval")

    def test_llm_clients(self):
        d = self.detect({
            "a.py": "import anthropic\nfrom openai import OpenAI\nimport ollama\n",
            "b.ts": "import OpenAI from \"openai\";\nconst x = require('@anthropic-ai/sdk');\n"})
        for rid in ("anthropic", "openai", "ollama"):
            self.assertIn(rid, d)

    def test_protocol_and_transport_text_rules(self):
        d = self.detect({
            "rpc.py": 'msg = {"jsonrpc": "2.0", "id": 1}\n',
            "sse.py": "return Response(gen(), media_type='text/event-stream')\n",
            "ws.ts": "const s = new WebSocket('ws://x');\n",
            "api/openapi.yaml": "openapi: 3.1.0\ninfo: {}\n",
            "x.proto": 'syntax = "proto3";\n'})
        for rid in ("json-rpc", "sse", "websocket", "openapi", "grpc-protobuf"):
            self.assertIn(rid, d)
        self.assertEqual(d["sse"]["category"], "transport")

    def test_infra_and_build_files(self):
        d = self.detect({"Dockerfile": "FROM python:3\n", "main.tf": "x {}\n",
                         "deploy/k8s/app.yaml": "kind: Service\n", "uv.lock": "x"})
        for rid in ("docker", "terraform", "kubernetes", "uv"):
            self.assertIn(rid, d)

    def test_tree_sitter_bm25_embeddings(self):
        d = self.detect({"a.py": "from tree_sitter import Parser\nfrom rank_bm25 import BM25Okapi\n"
                                 "from sentence_transformers import SentenceTransformer\n"})
        for rid in ("tree-sitter", "bm25", "embeddings"):
            self.assertIn(rid, d)

    def test_observability_and_memory(self):
        d = self.detect({"requirements.txt": "langfuse\nopentelemetry-sdk\nmem0ai\nletta\n"})
        for rid in ("langfuse", "opentelemetry", "mem0", "letta"):
            self.assertIn(rid, d)


if __name__ == "__main__":
    unittest.main()
