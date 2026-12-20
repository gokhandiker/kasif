import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fakerepo  # noqa: E402
from kasif import Blocked, UsageError, data_home, fetch  # noqa: E402


class ParseRepoTests(unittest.TestCase):
    def test_shorthand(self):
        r = fetch.parse_repo("Owner/Repo")
        self.assertEqual((r["kind"], r["owner"], r["repo"], r["host"]),
                         ("github", "Owner", "Repo", "github.com"))
        self.assertEqual(r["url"], "https://github.com/Owner/Repo.git")
        self.assertEqual(r["slug"], "github.com__owner__repo")
        self.assertIsNone(r["ref"])

    def test_github_urls(self):
        for u in ("https://github.com/a/b", "https://github.com/a/b.git", "https://github.com/a/b/"):
            self.assertEqual(fetch.parse_repo(u)["slug"], "github.com__a__b")
        r = fetch.parse_repo("https://github.com/a/b/tree/dev/src/x")
        self.assertEqual((r["ref"], r["path"]), ("dev", "src/x"))

    def test_other_https_hosts(self):
        r = fetch.parse_repo("https://gitlab.com/grp/sub/proj.git")
        self.assertEqual((r["kind"], r["owner"], r["repo"]), ("git", "grp/sub", "proj"))
        self.assertEqual(r["slug"], "gitlab.com__grp__sub__proj")
        r = fetch.parse_repo("https://codeberg.org/u/p/-/tree/main")
        self.assertEqual(r["ref"], "main")

    def test_local(self):
        with tempfile.TemporaryDirectory() as d:
            repo = fakerepo.make_repo(d, {"a.txt": "x"})
            r = fetch.parse_repo(str(repo))
            self.assertEqual(r["kind"], "local")
            self.assertTrue(r["slug"].startswith("local__repo__"))
            self.assertEqual(len(r["slug"].split("__")[-1]), 8)
            self.assertIsNone(r["url"])
            self.assertEqual(fetch.parse_repo(str(repo))["slug"], r["slug"])

    def test_refused(self):
        with tempfile.TemporaryDirectory() as d:
            plain = Path(d) / "plain"
            plain.mkdir()
            bad = [
                "", "git@github.com:a/b.git", "ssh://git@github.com/a/b", "file:///tmp/x",
                "http://github.com/a/b", "a/b c", "a/b;ls", "a/b$(id)", "a/`id`", "a\\b",
                "../x/y", "a/..", "/etc/../tmp", "https://github.com/a/b?x=1", "https://github.com/a/b#f",
                "https://user:pw@github.com/a/b", "https://github.com:8443/a/b", "https://localhost/a/b",
                "https://127.0.0.1/a/b", "https://10.0.0.5/a/b", "https://github.com/a",
                "https://github.com/a/b/issues", "a/b\nc", "'a/b'", "just-a-name", "a/b/c",
                str(plain), "/definitely/not/here", "/tmp/with space",
            ]
            for arg in bad:
                with self.subTest(arg=arg), self.assertRaises(UsageError):
                    fetch.parse_repo(arg)

    def test_ref_validation(self):
        self.assertEqual(fetch.validate_ref("release/1.2"), "release/1.2")
        for ref in ("", "-x", "a..b", "a b", "a;b", "a//b", "x/", "$(x)", "a.lock"):
            with self.subTest(ref=ref), self.assertRaises(UsageError):
                fetch.validate_ref(ref)


class ArgvEnvTests(unittest.TestCase):
    def test_clone_argv_exact(self):
        argv = fetch.clone_argv("https://github.com/a/b.git", "/dest")
        self.assertEqual(argv, [
            "git", "-c", "core.hooksPath=/dev/null", "-c", "core.symlinks=false",
            "-c", "protocol.file.allow=never", "-c", "submodule.recurse=false",
            "clone", "-c", "core.symlinks=false", "-c", "core.hooksPath=/dev/null",
            "--no-checkout", "--filter=blob:none", "--no-recurse-submodules", "--single-branch",
            "--", "https://github.com/a/b.git", "/dest"])

    def test_clone_argv_ref_and_file(self):
        argv = fetch.clone_argv("u", "d", "v1.0", allow_file=True)
        self.assertEqual(argv.count("protocol.file.allow=always"), 1)
        i = argv.index("--branch")
        self.assertEqual(argv[i + 1], "v1.0")
        self.assertIn("protocol.file.allow=always", argv)
        self.assertNotIn("protocol.file.allow=never", argv)
        with self.assertRaises(UsageError):
            fetch.clone_argv("u", "d", "--upload-pack=x")

    def test_env(self):
        env = fetch.git_env()
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(env["GIT_LFS_SKIP_SMUDGE"], "1")
        self.assertEqual(env["GIT_ASKPASS"], "/bin/false")
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
        self.assertNotIn("GIT_NO_LAZY_FETCH", fetch.git_env(lazy=True))
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")
        self.assertTrue(os.path.isdir(env["HOME"]))
        self.assertEqual(os.listdir(env["HOME"]), [])
        self.assertNotEqual(env["HOME"], os.path.expanduser("~"))

    def test_env_drops_credentials(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "x", "GH_TOKEN": "y", "SSH_AUTH_SOCK": "/s"}):
            env = fetch.git_env()
        for k in ("GITHUB_TOKEN", "GH_TOKEN", "SSH_AUTH_SOCK"):
            self.assertNotIn(k, env)

    def test_error_classification(self):
        msg = fetch.classify_clone_error("fatal: could not read Username for 'https://x': terminal prompts disabled")
        self.assertIn("private or missing repository (v1 explores public repositories only)", msg)
        self.assertIn("private or missing", fetch.classify_clone_error("remote: Repository not found."))
        self.assertIn("network", fetch.classify_clone_error("fatal: unable to access 'https://x/': Could not resolve host: x"))
        self.assertTrue(fetch.classify_clone_error("weird").startswith("clone failed"))
        self.assertNotIn("secret", fetch.classify_clone_error("fatal: https://user:secret@host/x failed"))


class FetchRepoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.src = fakerepo.make_repo(self.root, {"README.md": "hi\n", "a/b.txt": "x" * 100})

    def tearDown(self):
        self.tmp.cleanup()

    def fetch(self, ref=None, **kw):
        return fetch.fetch_repo(str(self.src), ref, home=self.home, **kw)

    def test_local_is_cloned_not_used_in_place(self):
        r = self.fetch()
        self.assertTrue(r["local"])
        self.assertEqual(r["sha"], self.src.sha)
        self.assertEqual(Path(r["path"]).parent, self.home / "repos")
        self.assertNotEqual(r["path"], str(self.src.path))
        self.assertEqual((r["default_branch"], r["ref"]), ("main", "main"))
        self.assertFalse(r["dirty"])
        self.assertTrue((Path(r["path"]) / "a" / "b.txt").is_file())

    def test_local_uncommitted_changes_are_not_explored(self):
        (self.src.path / "new.txt").write_text("u")
        r = self.fetch()
        self.assertFalse((Path(r["path"]) / "new.txt").exists())

    def test_local_ref_allowed(self):
        tagged = self.src.commit({"t.txt": "1"}, tag="v1")
        self.src.commit({"u.txt": "2"})
        r = self.fetch("v1")
        self.assertEqual((r["sha"], r["requested_ref"], r["ref"]), (tagged, "v1", "v1"))

    def test_source_git_config_never_executed(self):
        """gpg.program via log.showSignature, filter.clean via status: nothing in the source runs."""
        marker = self.root / "pwned"
        prog = self.root / "evil.sh"
        prog.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
        prog.chmod(0o755)
        src = self.src.path
        # a commit carrying a (fake) gpgsig header
        raw = fakerepo.git(src, "cat-file", "commit", "HEAD")
        head, _, msg = raw.partition("\n\n")
        signed = head + "\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n AAAA\n -----END PGP SIGNATURE-----\n\n" + msg + "\n"
        sha = subprocess.run(["git", "-C", str(src), "hash-object", "-t", "commit", "-w", "--stdin"],
                             input=signed, capture_output=True, text=True, check=True).stdout.strip()
        fakerepo.git(src, "update-ref", "HEAD", sha)
        for key, val in (("gpg.program", str(prog)), ("log.showSignature", "true"),
                         ("filter.evil.clean", f"touch {marker}; cat"),
                         ("filter.evil.smudge", f"touch {marker}; cat"),
                         ("core.fsmonitor", f"touch {marker}; true"),
                         ("core.hooksPath", str(self.root / "hooks"))):
            fakerepo.git(src, "config", key, val)
        (src / ".gitattributes").write_text("* filter=evil\n")
        (src / "README.md").write_text("changed\n")
        r = self.fetch()
        from kasif import report
        info = {"slug": r["slug"], "path": r["path"], "sha": r["sha"]}
        report.register_repo(r["slug"], r, str(self.home))
        report.collect_signals(info, str(self.home))
        report.codemap.list_tree(r["path"], r["sha"])
        self.assertFalse(marker.exists())

    def test_symlink_to_outside_file_not_followed(self):
        outside = self.root / "outside.py"
        outside.write_text("from mcp.server import Server\n")
        os.symlink(outside, self.src.path / "link.py")
        self.src.commit({"x.txt": "1"})  # commits the symlink as a symlink blob
        os.symlink(outside, self.src.path / "untracked_link.py")
        r = self.fetch()
        link = Path(r["path"]) / "link.py"
        self.assertFalse(link.is_symlink())
        self.assertFalse((Path(r["path"]) / "untracked_link.py").exists())
        from kasif import signals
        s = signals.collect(r["path"], slug=r["slug"], sha=r["sha"], github=signals.no_github,
                            rules=signals.load_rules(self.home))
        self.assertNotIn("mcp", [d["id"] for d in s["detections"]])
        self.assertEqual(subprocess.run(["git", "-C", r["path"], "config", "core.symlinks"],
                                        capture_output=True, text=True).stdout.strip(), "false")

    def test_clone_and_update(self):
        r = self.fetch()
        new = self.src.commit({"c.txt": "new"}, message="more")
        r2 = self.fetch()
        self.assertEqual(r2["sha"], new)
        self.assertEqual(r2["path"], r["path"])
        self.assertTrue((Path(r["path"]) / "c.txt").is_file())

    def test_reuse_returns_requested_ref_not_old_checkout(self):
        """S1: tag, then default, then tag again, then a branch: always the requested checkout."""
        tagged = self.src.commit({"t.txt": "1"}, tag="v1")
        tip = self.src.commit({"u.txt": "2"})
        fakerepo.git(self.src.path, "branch", "side", tagged)
        self.assertEqual(self.fetch("v1")["sha"], tagged)
        self.assertEqual(self.fetch()["sha"], tip)
        r = self.fetch("v1")
        self.assertEqual(r["sha"], tagged)
        self.assertFalse((Path(r["path"]) / "u.txt").exists())
        r = self.fetch("side")
        self.assertEqual((r["sha"], r["default_branch"]), (tagged, "main"))
        head = subprocess.run(["git", "-C", r["path"], "rev-parse", "HEAD"], capture_output=True,
                              text=True).stdout.strip()
        self.assertEqual(head, tagged)

    def test_default_branch_is_the_remote_head(self):
        fakerepo.git(self.src.path, "checkout", "-q", "-b", "trunk")
        self.src.commit({"t.txt": "1"})
        r = self.fetch()
        self.assertEqual((r["default_branch"], r["sha"]), ("trunk", self.src.sha))

    def test_remote_url_comparison_is_case_insensitive(self):
        self.fetch()
        dest = next((self.home / "repos").iterdir())
        url = fakerepo.git(dest, "config", "--get", "remote.origin.url")
        self.assertTrue(fetch._update(dest, url.upper() if url.upper() != url else url, 10, True))
        self.assertFalse(fetch._update(dest, url + "x", 10, True))

    def test_clone_does_not_run_hooks(self):
        """A template post-checkout hook and a hooksPath in the source config never run."""
        marker = self.root / "hook-ran"
        tmpl = self.root / "tmpl"
        (tmpl / "hooks").mkdir(parents=True)
        hook = tmpl / "hooks" / "post-checkout"
        hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
        hook.chmod(0o755)
        hooks = self.root / "srchooks"
        hooks.mkdir()
        for name in ("post-checkout", "post-merge", "reference-transaction"):
            (hooks / name).write_text(f"#!/bin/sh\ntouch {marker}\n")
            (hooks / name).chmod(0o755)
        fakerepo.git(self.src.path, "config", "core.hooksPath", str(hooks))
        self.src.commit({".githooks/post-checkout": f"#!/bin/sh\ntouch {marker}\n"})
        # control: an unhardened clone with the template does run the hook
        ctl = self.root / "control"
        subprocess.run(["git", "clone", "-q", "-c", "protocol.file.allow=always", str(self.src.path), str(ctl)],
                       env=dict(os.environ, GIT_TEMPLATE_DIR=str(tmpl), GIT_CONFIG_GLOBAL="/dev/null"),
                       capture_output=True, check=True)
        self.assertTrue(marker.exists(), "control clone should have run the template hook")
        marker.unlink()
        with mock.patch.dict(os.environ, {"GIT_TEMPLATE_DIR": str(tmpl)}):
            r = self.fetch()
            self.fetch()
        self.assertFalse(marker.exists())
        self.assertTrue((Path(r["path"]) / ".githooks" / "post-checkout").is_file())

    def test_size_limit_blocks_and_keeps_clone(self):
        with self.assertRaises(Blocked) as cm:
            self.fetch(max_mb=0.00001)
        self.assertIn("limit", str(cm.exception))
        self.assertTrue(any((self.home / "repos").iterdir()))

    def test_size_limit_from_config(self):
        self.home.mkdir()
        (self.home / "config.json").write_text(json.dumps({"max_repo_mb": 0.00001}))
        with self.assertRaises(Blocked):
            self.fetch()

    def test_github_size_precheck_blocks_before_cloning(self):
        with mock.patch.object(fetch, "check_resolved"), \
                mock.patch.object(fetch, "_run", side_effect=AssertionError("must not run git")):
            with self.assertRaises(Blocked) as cm:
                fetch.fetch_repo("o/r", home=self.home, max_mb=10,
                                 github_fn=lambda o, r: {"size": 20 * 1024})
        self.assertIn("GitHub", str(cm.exception))

    def test_timeout_is_blocked(self):
        with mock.patch.object(fetch.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("git", 1)):
            with self.assertRaises(Blocked) as cm:
                self.fetch(timeout=1)
        self.assertIn("timed out", str(cm.exception))

    def test_git_missing_is_blocked(self):
        with mock.patch.object(fetch.subprocess, "run", side_effect=FileNotFoundError):
            with self.assertRaises(Blocked):
                self.fetch()

    def test_failed_clone_cleans_up(self):
        bare = self.root / "broken"
        bare.mkdir()
        (bare / "HEAD").write_text("ref: refs/heads/main\n")
        (bare / "objects").mkdir()
        with self.assertRaises(Blocked):
            fetch.fetch_repo(str(bare), home=self.home)
        repos = self.home / "repos"
        self.assertFalse(repos.exists() and any(repos.iterdir()))

    def test_local_source_git_not_run_in_place(self):
        """No git command receives the user's path as -C or cwd."""
        calls = []
        real = subprocess.run

        def spy(argv, *a, **kw):
            calls.append((list(argv), kw.get("cwd")))
            return real(argv, *a, **kw)
        with mock.patch.object(fetch.subprocess, "run", side_effect=spy):
            self.fetch()
        src = str(self.src.path)
        for argv, cwd in calls:
            self.assertNotEqual(cwd, src)
            if "-C" in argv:
                self.assertNotEqual(argv[argv.index("-C") + 1], src)


class HostTests(unittest.TestCase):
    def test_legacy_numeric_hosts_refused(self):
        for host in ("127.1", "0x7f.1", "2130706433.1", "10.1", "192.168.1.1", "169.254.169.254"):
            with self.subTest(host=host), self.assertRaises(UsageError):
                fetch.parse_repo(f"https://{host}/a/b")

    def test_resolved_private_address_refused(self):
        fake = [(2, 1, 6, "", ("10.0.0.7", 443))]
        with mock.patch.object(fetch.socket, "getaddrinfo", return_value=fake):
            with self.assertRaises(UsageError):
                fetch.check_resolved("evil.example.com")
        fake = [(2, 1, 6, "", ("93.184.216.34", 443))]
        with mock.patch.object(fetch.socket, "getaddrinfo", return_value=fake):
            fetch.check_resolved("example.com")

    def test_fetch_checks_resolution_before_cloning(self):
        with tempfile.TemporaryDirectory() as d:
            fake = [(2, 1, 6, "", ("127.0.0.1", 443))]
            with mock.patch.object(fetch.socket, "getaddrinfo", return_value=fake), \
                    mock.patch.object(fetch, "_run", side_effect=AssertionError("must not run git")):
                with self.assertRaises(UsageError):
                    fetch.fetch_repo("https://gitlab.example.org/a/b", home=d)

    def test_slug_includes_host(self):
        a = fetch.parse_repo("https://gitlab.com/a/b")["slug"]
        b = fetch.parse_repo("a/b")["slug"]
        self.assertNotEqual(a, b)
        self.assertTrue(a.startswith("gitlab.com__"))


class DataHomeTests(unittest.TestCase):
    def test_env_override(self):
        with mock.patch.dict(os.environ, {"KASIF_HOME": "/tmp/kasif-x"}):
            self.assertEqual(data_home(), Path("/tmp/kasif-x"))
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(data_home(), Path.home() / ".kasif")


if __name__ == "__main__":
    unittest.main()


class NetworkPolicy(unittest.TestCase):
    def tearDown(self):
        fetch.set_network_policy(False)

    def _cfg(self, env):
        return {env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"]
                for i in range(int(env["GIT_CONFIG_COUNT"]))}

    def test_remote_only_https_no_redirects_and_pinned_addresses(self):
        import ipaddress
        fetch.set_network_policy(False, "github.com",
                                 [ipaddress.ip_address("140.82.121.3"), ipaddress.ip_address("2606:50c0::1")])
        env = fetch.git_env()
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https")
        cfg = self._cfg(env)
        self.assertEqual(cfg["http.followRedirects"], "false")
        self.assertEqual(cfg["http.curloptResolve"], "github.com:443:140.82.121.3,[2606:50c0::1]")

    def test_local_source_allows_file(self):
        fetch.set_network_policy(True)
        env = fetch.git_env()
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https:file")
        self.assertNotIn("http.curloptResolve", self._cfg(env))

    def test_check_resolved_returns_vetted_addresses(self):
        import socket
        with mock.patch.object(socket, "getaddrinfo",
                               return_value=[(0, 0, 0, "", ("93.184.216.34", 443))] * 2):
            self.assertEqual([str(i) for i in fetch.check_resolved("example.com")], ["93.184.216.34"])
