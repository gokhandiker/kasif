import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kasif import UsageError, config  # noqa: E402


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_without_user_file(self):
        cfg = config.get(home=self.home)
        self.assertEqual(cfg["language"], "en")
        self.assertEqual(cfg["default_depth"], "report")
        self.assertIs(cfg["github_api"], True)

    def test_set_and_get(self):
        config.set_value("language", "tr", self.home)
        config.set_value("max_analysts", "2", self.home)
        config.set_value("github_api", "false", self.home)
        cfg = config.get(home=self.home)
        self.assertEqual((cfg["language"], cfg["max_analysts"], cfg["github_api"]), ("tr", 2, False))
        self.assertEqual(config.get("language", self.home), {"language": "tr"})

    def test_validation(self):
        bad = [("language", "de"), ("default_depth", "huge"), ("max_analysts", "0"),
               ("max_analysts", "99"), ("max_analysts", "x"), ("clone_timeout_s", "1"),
               ("github_api", "maybe"), ("nope", "1")]
        for key, val in bad:
            with self.assertRaises(UsageError, msg=f"{key}={val}"):
                config.set_value(key, val, self.home)
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.json")))

    def test_unknown_get_key(self):
        with self.assertRaises(UsageError):
            config.get("nope", self.home)

    def test_unknown_keys_in_user_file_ignored(self):
        with open(os.path.join(self.home, "config.json"), "w") as fh:
            json.dump({"language": "tr", "zzz": 1}, fh)
        cfg = config.get(home=self.home)
        self.assertEqual(cfg["language"], "tr")
        self.assertNotIn("zzz", cfg)

    def test_invalid_user_values_fall_back_with_warnings(self):
        bad = {"language": "xx", "default_depth": 3, "max_analysts": 99, "clone_timeout_s": "5",
               "max_repo_mb": True, "codemap_max_files": None, "github_api": "yes"}
        with open(os.path.join(self.home, "config.json"), "w") as fh:
            json.dump(bad, fh)
        warnings = []
        cfg = config.load(self.home, warnings)
        self.assertEqual(cfg, config.defaults_config())
        self.assertEqual(len(warnings), len(bad))
        self.assertIn("warnings", config.get(home=self.home))
        self.assertEqual(config.get("language", self.home)["warnings"][0][:20], "config.json: invalid")

    def test_valid_values_kept_and_no_warnings_key(self):
        with open(os.path.join(self.home, "config.json"), "w") as fh:
            json.dump({"language": "tr", "max_analysts": 2, "github_api": False}, fh)
        cfg = config.get(home=self.home)
        self.assertEqual((cfg["language"], cfg["max_analysts"], cfg["github_api"]), ("tr", 2, False))
        self.assertNotIn("warnings", cfg)

    def test_broken_config_file_is_ignored_with_warning(self):
        for text in ("{not json", "[1, 2]"):
            with open(os.path.join(self.home, "config.json"), "w") as fh:
                fh.write(text)
            cfg = config.get(home=self.home)
            self.assertEqual(cfg["language"], "en")
            self.assertTrue(cfg["warnings"])

    def test_init_copies_defaults_once(self):
        res = config.init(self.home)
        self.assertEqual(res["created"], ["config.json"])
        config.set_value("language", "tr", self.home)
        res2 = config.init(self.home)
        self.assertEqual(res2["created"], [])
        self.assertEqual(config.get("language", self.home)["language"], "tr")
        for sub in ("repos", "reports", "lab"):
            self.assertTrue(os.path.isdir(os.path.join(self.home, sub)))

    def test_atomic_write_leaves_no_temp_files(self):
        config.set_value("language", "tr", self.home)
        self.assertEqual([n for n in os.listdir(self.home) if n.startswith(".tmp-")], [])


if __name__ == "__main__":
    unittest.main()
