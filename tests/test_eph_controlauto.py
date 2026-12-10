"""submit --control auto: the pure choice and the dropped-keys computation."""

import unittest

from ephemeral import controlauto

D = "@sha256:" + "a" * 64
SHA = lambda c: c * 40  # noqa: E731


def entry(pin, name, **kw):
    return {
        "worldserver": f"ws-{name}{D}",
        "dbimport": f"db-{name}{D}",
        "pin": SHA(pin),
        **kw,
    }


class Pick(unittest.TestCase):
    def presence(self, fixed):
        return lambda sha: "present" if sha in fixed else "absent"

    def test_newest_set_without_the_fix_wins(self):
        h = [entry("1", "new"), entry("2", "mid"), entry("3", "old")]
        got = controlauto.pick_control(h, self.presence({SHA("1")}), lambda r: True)
        self.assertEqual(got["pin"], SHA("2"))

    def test_refuses_when_every_set_has_the_fix(self):
        h = [entry("1", "a"), entry("2", "b")]
        with self.assertRaisesRegex(controlauto.AutoError, "lacks the fix"):
            controlauto.pick_control(h, lambda s: "present", lambda r: True)

    def test_refuses_when_digests_do_not_resolve(self):
        h = [entry("1", "a")]
        with self.assertRaisesRegex(controlauto.AutoError, "do not resolve"):
            controlauto.pick_control(h, lambda s: "absent", lambda r: False)

    def test_skips_a_set_whose_digest_is_gone_for_an_older_one(self):
        h = [entry("1", "gone"), entry("2", "kept")]
        got = controlauto.pick_control(h, lambda s: "absent", lambda r: "gone" not in r)
        self.assertEqual(got["pin"], SHA("2"))

    def test_unchecked_is_not_absent(self):
        with self.assertRaises(controlauto.AutoError) as caught:
            controlauto.pick_control(
                [entry("1", "a")], lambda s: "unchecked", lambda r: True
            )
        self.assertNotIsInstance(caught.exception, controlauto.NoControlError)

    def test_a_fix_older_than_every_set_says_no_control_can_exist(self):
        h = [entry("1", "a"), entry("2", "b")]
        with self.assertRaises(controlauto.NoControlError):
            controlauto.pick_control(h, lambda s: "present", lambda r: True)

    def test_one_unreadable_set_is_not_proof_no_control_exists(self):
        h = [entry("1", "a"), entry("2", "b")]
        states = {SHA("1"): "present", SHA("2"): "unchecked"}
        with self.assertRaises(controlauto.AutoError) as caught:
            controlauto.pick_control(h, states.get, lambda r: True)
        self.assertNotIsInstance(caught.exception, controlauto.NoControlError)

    def test_empty_history_refuses(self):
        with self.assertRaisesRegex(controlauto.AutoError, "empty"):
            controlauto.pick_control([], lambda s: "absent", lambda r: True)

    def test_bridge_fix_judges_by_bridge_commit_and_needs_the_bridge_image(self):
        h = [
            entry("1", "a", bridge=f"br-a{D}", bridge_commit=SHA("9")),
            entry("2", "b", bridge=f"br-b{D}", bridge_commit=SHA("8")),
            entry("3", "c", bridge_commit=SHA("7")),
        ]
        got = controlauto.pick_control(
            h, self.presence({SHA("9")}), lambda r: True, bridge_fix=True
        )
        self.assertEqual(got["bridge_commit"], SHA("8"))


class DungeonClearFix(unittest.TestCase):
    """A mod-dungeon-clear fix is judged by the entry's dungeon_clear_commit, not the overseer pin."""

    DC_NEW, DC_OLD = SHA("e"), SHA("f")

    def hist(self, *, dc_new=DC_NEW, dc_old=DC_OLD):
        newest = entry("1", "new")
        older = entry("2", "old")
        if dc_new is not None:
            newest["dungeon_clear_commit"] = dc_new
        if dc_old is not None:
            older["dungeon_clear_commit"] = dc_old
        return [newest, older]

    def key(self):
        return controlauto.commit_key("quadseven/mod-dungeon-clear")

    def pick(self, h, states, key=None):
        return controlauto.pick_control(
            h, lambda sha: states.get(sha, "absent"), lambda r: True,
            commit_key=key or self.key(),
        )  # fmt: skip

    def test_commit_key_names_the_field_for_each_fix_repo(self):
        self.assertEqual(self.key(), "dungeon_clear_commit")
        self.assertEqual(
            controlauto.commit_key("quadseven/wow-overseer"), "bridge_commit"
        )
        self.assertEqual(controlauto.commit_key("quadseven/mod-overseer"), "pin")

    def test_newest_set_without_the_dungeon_clear_fix_wins_over_the_pin(self):
        # The newest overseer pin reads absent, but its dungeon-clear commit holds the fix:
        # judging by pin would pick "new". The pick must be the older set.
        h = self.hist()
        h[0]["pin"] = SHA("9")
        states = {self.DC_NEW: "present", self.DC_OLD: "absent", SHA("9"): "absent"}
        self.assertEqual(self.pick(h, states)["pin"], SHA("2"))

    def test_refuses_when_every_set_has_the_dungeon_clear_fix(self):
        with self.assertRaises(controlauto.NoControlError):
            self.pick(self.hist(), {self.DC_NEW: "present", self.DC_OLD: "present"})

    def test_a_set_without_the_field_is_skipped_not_proof_of_absence(self):
        h = self.hist(dc_new=None)
        self.assertEqual(self.pick(h, {self.DC_OLD: "absent"})["pin"], SHA("2"))

    def test_only_unknown_sets_refuse_without_claiming_no_control(self):
        h = self.hist(dc_new=None, dc_old=None)
        with self.assertRaises(controlauto.AutoError) as caught:
            self.pick(h, {})
        self.assertNotIsInstance(caught.exception, controlauto.NoControlError)
        self.assertIn("could not be checked", str(caught.exception))

    def test_a_malformed_field_is_unknown_not_absent(self):
        h = self.hist(dc_new="not-a-sha", dc_old=None)
        with self.assertRaisesRegex(controlauto.AutoError, "could not be checked"):
            self.pick(h, {"not-a-sha": "absent"})


class Dropped(unittest.TestCase):
    DIST = (
        "Overseer.Old = 1\n# Overseer.Commented = 0\n#    Overseer.DocOnly\nOther = 2\n"
    )
    OVERRIDE = (
        "Overseer.Old = 5\nOverseer.Commented = 1\nOverseer.New = 3\n"
        "Overseer.DocOnly = 4\n# Overseer.Skipped = 9\n"
    )

    def test_keys_the_dist_predates_are_dropped(self):
        self.assertEqual(
            controlauto.dropped_keys(self.DIST, self.OVERRIDE),
            ["Overseer.DocOnly", "Overseer.New"],
        )

    def test_nothing_dropped_when_the_dist_knows_all(self):
        self.assertEqual(
            controlauto.dropped_keys("A = 1\nB = 2\n", "A = 3\nB = 4\n"), []
        )

    def test_a_missing_dist_or_override_is_empty(self):
        self.assertEqual(controlauto.dropped_keys(None, "A = 1\n"), ["A"])
        self.assertEqual(controlauto.dropped_keys("A = 1\n", None), [])

    def test_dist_keys_follow_seed_conf_single_comment_grammar(self):
        dist = "  A = 0\n # B = 0\n // C = 0\n ## D = 0\n # E is documented\n"
        self.assertEqual(controlauto.dist_keys(dist), {"A", "B"})


if __name__ == "__main__":
    unittest.main()
