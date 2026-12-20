import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kasif import UsageError, profile  # noqa: E402


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.kw = {"home": self.home, "new": True, "today": "2026-12-01"}

    def tearDown(self):
        self.tmp.cleanup()

    def set(self, cid, level, **extra):
        kw = dict(self.kw)
        kw.update(extra)
        return profile.set_level(cid, level, **kw)

    def test_new_concept_box_one(self):
        e = self.set("mcp", "heard")
        self.assertEqual((e["level"], e["box"], e["due"]), ("heard", 1, "2026-12-02"))

    def test_raise_moves_box_up_and_due_follows_interval(self):
        self.set("mcp", "heard")
        e = self.set("mcp", "can_explain", evidence="explained tools vs resources")
        self.assertEqual((e["box"], e["due"]), (2, "2026-12-04"))
        e = self.set("mcp", "used")
        self.assertEqual((e["box"], e["due"]), (3, "2026-12-08"))
        self.assertEqual(e["evidence"], ["explained tools vs resources"])

    def test_box_capped_at_five(self):
        self.set("mcp", "unknown")
        for lvl in ("heard", "can_explain", "used"):
            self.set("mcp", lvl, evidence="e")
        self.assertLessEqual(profile.get("mcp", self.home)["concepts"]["mcp"]["box"], 5)

    def test_set_at_same_level_only_records_evidence(self):
        """`set` is not a review: a spaced review goes through `profile review`."""
        self.set("mcp", "heard")
        self.set("mcp", "can_explain", evidence="ok")
        before = profile.get("mcp", self.home)["concepts"]["mcp"]
        e = self.set("mcp", "can_explain", evidence="again", today="2026-12-03")
        self.assertEqual((e["box"], e["due"]), (before["box"], before["due"]))
        self.assertEqual(e["evidence"], ["ok", "again"])

    def review(self, cid, correct, **kw):
        return profile.review(cid, correct=correct, home=self.home, **kw)

    def test_review_correct_moves_box_up_keeps_level(self):
        self.set("mcp", "heard")
        self.set("mcp", "can_explain", evidence="ok")
        e = self.review("mcp", True, today="2026-12-10", evidence="recalled it")
        self.assertEqual((e["level"], e["box"], e["due"]), ("can_explain", 3, "2026-12-17"))
        self.assertEqual(e["evidence"][-1], "recalled it")
        e = self.review("mcp", True, today="2026-12-17")
        self.assertEqual((e["box"], e["due"]), (4, "2026-12-31"))

    def test_review_correct_caps_at_five(self):
        self.set("mcp", "can_explain", evidence="ok")
        for _ in range(8):
            e = self.review("mcp", True, today="2026-12-10")
        self.assertEqual((e["box"], e["due"]), (5, "2027-01-09"))

    def test_review_wrong_resets_box_keeps_level_due_tomorrow(self):
        self.set("mcp", "used")
        self.review("mcp", True)
        e = self.review("mcp", False, today="2026-12-10", evidence="mixed up")
        self.assertEqual((e["level"], e["box"], e["due"], e["result"]), ("used", 1, "2026-12-11", "wrong"))

    def test_review_requires_existing_entry(self):
        with self.assertRaises(UsageError):
            self.review("never-seen", True)

    def test_can_explain_requires_evidence(self):
        with self.assertRaises(UsageError):
            self.set("mcp", "can_explain")
        with self.assertRaises(UsageError):
            self.set("mcp", "can_explain", evidence="   ")

    def test_heard_and_used_on_users_word(self):
        self.assertEqual(self.set("a-b", "heard")["level"], "heard")
        self.assertEqual(self.set("c-d", "used")["level"], "used")

    def test_wrong_moves_to_box_one_and_appends_evidence(self):
        self.set("mcp", "heard")
        self.set("mcp", "can_explain", evidence="ok")
        self.set("mcp", "used")
        e = self.set("mcp", "used", wrong=True, evidence="confused tools and resources",
                     today="2026-12-10")
        self.assertEqual((e["level"], e["box"], e["due"]), ("used", 1, "2026-12-11"))
        self.assertEqual(e["evidence"][-1], "confused tools and resources")

    def test_wrong_may_lower_but_never_raise(self):
        self.set("mcp", "heard")
        with self.assertRaises(UsageError):
            self.set("mcp", "can_explain", wrong=True, evidence="x")
        self.set("mcp", "can_explain", evidence="ok")
        e = self.set("mcp", "heard", wrong=True, evidence="slipped")
        self.assertEqual((e["level"], e["box"]), ("heard", 1))

    def test_lowering_without_wrong_resets_box(self):
        self.set("mcp", "heard")
        self.set("mcp", "used")
        e = self.set("mcp", "heard")
        self.assertEqual((e["level"], e["box"]), ("heard", 1))

    def test_id_validation_and_new_flag(self):
        for bad in ("Mcp", "a b", "../x", "", "-a", "a--b", "x" * 61):
            with self.assertRaises(UsageError, msg=bad):
                profile.set_level(bad, "heard", home=self.home, new=True)
        with self.assertRaises(UsageError):
            profile.set_level("brand-new", "heard", home=self.home)
        self.assertEqual(profile.set_level("brand-new", "heard", home=self.home, new=True)["level"], "heard")

    def test_known_concept_from_user_concepts_file(self):
        import json
        with open(os.path.join(self.home, "concepts.json"), "w") as fh:
            json.dump({"mcp": {"label": "MCP"}}, fh)
        self.assertEqual(profile.set_level("mcp", "heard", home=self.home)["level"], "heard")

    def test_invalid_level(self):
        with self.assertRaises(UsageError):
            self.set("mcp", "expert")

    def test_due_lists_only_due_sorted(self):
        self.set("aa", "heard")
        self.set("bb", "heard", today="2026-12-05")
        d = profile.due_list("2026-12-02", self.home)
        self.assertEqual([i["concept"] for i in d["due"]], ["aa"])
        d = profile.due_list("2026-12-10", self.home)
        self.assertEqual([i["concept"] for i in d["due"]], ["aa", "bb"])

    def test_get_unknown_concept_is_unknown_level(self):
        self.assertEqual(profile.get("zz", self.home)["concepts"]["zz"]["level"], "unknown")


if __name__ == "__main__":
    unittest.main()
