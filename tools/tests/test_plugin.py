"""Plugin-level contracts: agent/skill files, headings table, privacy scan."""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from kasif import report  # noqa: E402


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert m, path
    return dict(re.findall(r"^([A-Za-z-]+):\s*(.*)$", m.group(1), re.M))


def tracked_text_files():
    """git-tracked files when the repo has any, else every file outside caches."""
    r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others",
                        "--exclude-standard"], capture_output=True, text=True)
    names = [n for n in r.stdout.split("\0") if n] if r.returncode == 0 else []
    if not names:
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            names += [os.path.relpath(os.path.join(base, f), ROOT) for f in files]
    out = []
    for n in names:
        p = ROOT / n
        try:
            data = p.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:4096]:
            continue
        out.append((n, data.decode("utf-8", "replace")))
    return out


class WriterHeadingsTests(unittest.TestCase):
    def test_writer_table_matches_report_py(self):
        text = (ROOT / "agents" / "writer.md").read_text(encoding="utf-8")
        section = text.split("## Heading table", 1)[1].split("\n## ", 1)[0]
        rows = [[c.strip() for c in ln.strip().strip("|").split("|")]
                for ln in section.splitlines() if ln.startswith("|")][2:]
        got = {"en": {}, "tr": {}}
        for sid, en, tr in rows:
            got["en"][sid], got["tr"][sid] = en, tr
        self.assertEqual(got, report.HEADINGS)


class TurkishTermsTests(unittest.TestCase):
    MARK = "**Turkish text keeps technical terms in English.**"

    def rule(self, agent):
        text = (ROOT / "agents" / f"{agent}.md").read_text(encoding="utf-8")
        return [ln for ln in text.splitlines() if ln.startswith(self.MARK)]

    def test_writer_and_editor_carry_the_same_rule(self):
        self.assertEqual(len(self.rule("writer")), 1)
        self.assertEqual(self.rule("writer"), self.rule("editor"))
        self.assertIn("garbage collector", self.rule("writer")[0])

    def test_analyst_and_learn_keep_terms_in_english(self):
        for path in ("agents/analyst.md", "skills/learn/SKILL.md"):
            self.assertIn("keep technical terms in English", (ROOT / path).read_text(encoding="utf-8"), path)


class AgentToolTests(unittest.TestCase):
    def test_writer_and_scout_cannot_write(self):
        for name in ("writer", "scout", "analyst", "editor"):
            tools = frontmatter(ROOT / "agents" / f"{name}.md")["tools"]
            self.assertNotIn("Write", tools, name)
            self.assertNotIn("Edit", tools, name)


class SkillPermissionTests(unittest.TestCase):
    def test_bash_permissions_are_pinned_to_the_plugin_script(self):
        pinned = 'Bash(kasif *)'
        for skill in ("explore", "learn", "profile", "config", "library", "publish"):
            allowed = frontmatter(ROOT / "skills" / skill / "SKILL.md")["allowed-tools"]
            self.assertIn(pinned, allowed, skill)
            bash = re.findall(r"Bash\([^)]*\)", allowed)
            self.assertEqual(bash, [pinned], skill)

    def test_explore_documents_ref_and_agent_saves(self):
        text = (ROOT / "skills" / "explore" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("--ref", frontmatter(ROOT / "skills" / "explore" / "SKILL.md")["argument-hint"])
        self.assertIn("positioning.md", text)
        self.assertIn("remote_url", text)

    def test_learn_and_profile_use_review(self):
        for skill in ("learn", "profile"):
            text = (ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("profile review", text)
            self.assertIn("--new", text)


class PrivacyTests(unittest.TestCase):
    def test_no_personal_paths_in_any_file(self):
        needles = ["/" + "Users/", "/" + "home/", "C:" + "\\Users", "gokhan" + "diker@", "Documents/" + "work"]
        for name, text in tracked_text_files():
            for n in needles:
                self.assertFalse(n in text, f"{name} contains {n!r}")


if __name__ == "__main__":
    unittest.main()


class BinWrapper(unittest.TestCase):
    def test_bin_kasif_runs_the_cli(self):
        import subprocess, tempfile
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, KASIF_HOME=home)
            out = subprocess.run([str(ROOT / "bin" / "kasif"), "config", "get", "language"],
                                 capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('"language"', out.stdout)
