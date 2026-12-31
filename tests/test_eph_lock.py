"""An arranged instance that is only a lock on a character (mod-overseer issues 963 and 1458).

The judge asks a credited boss of every trial that arranges an instance. A trial
about a saved character fights no boss, so it says `lock: true` and is held to the
lock itself instead. Each test here is about what that word does NOT open.
"""

import copy
import pathlib
import unittest

from ephemeral import anchors, dbschema, lint
from ephemeral.miniyaml import loads

from test_eph_judge import HANDOFF, Clock, FakeWorld, named, run

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA = dbschema.Schema.load()
ANCHORS = anchors.Anchors.load()
LOCK_TRIALS = (
    "raid-door-names-a-seat-saved-to-another-copy",
    "saved-lockout-refuses-guild-run",
)

DECREE = """
decree: v1
id: lock-only
proves:
  - {repo: quadseven/mod-overseer, issue: 1, criterion: "a saved seat is refused"}
fix: {repo: quadseven/mod-overseer, commit: "979846f5aa1269b4ff3d1ed5ca129d1fec66e95e"}
world: {class: lean, image: follow-dev, bridge: "off", random_bots: 0, config: {}}
runs: {control: 3, treatment: 3}
duration: 1m
cast:
  - who: family:grug
    set: {alive: true}
    ceiling: "nothing granted"
arrange:
  - instance: {map: "Molten Core", as: mc, bind: family:grug, lock: true}
act:
  - at: 0s
    command: {who: "cast[0]", kind: guild, text: "run molten-core"}
observe:
  - name: the-family-is-saved
    role: precondition
    when: start
    lock: mc
  - name: the-refusal-is-written
    role: check
    when: end
    sql: |
      SELECT COUNT(*) FROM overseer_guild_run WHERE created_at >= @t0 AND why LIKE '%saved%'
    expect: {scalar: ">= 1"}
"""


def doc():
    return loads(DECREE)


def errors(d):
    return [
        str(f) for f in lint.lint_document(d, ANCHORS, SCHEMA) if f.level == "error"
    ]


def judged(d, saved, refused=1, members=HANDOFF["members"]):
    clock = Clock()
    world = FakeWorld(clock)
    world.answer("character_instance", saved)
    world.answer("overseer_guild_run", [(refused,)])
    handoff = {"variables": {**HANDOFF["variables"], "mc": 42}, "members": members}
    return run(d, world, clock, handoff=handoff), world


class LockJudgeTest(unittest.TestCase):
    def test_a_held_lock_stands_in_for_the_boss_credit(self):
        result, world = judged(doc(), [(1,), (2,)])
        self.assertEqual((result["verdict"], result["reasons"]), ("PASS", []))
        self.assertIn(
            "SELECT ci.guid FROM character_instance ci JOIN instance i ON i.id = ci.instance "
            "WHERE ci.guid IN (1, 2) AND ci.instance = 42 AND ci.permanent = 1 AND i.map = 409",
            [sql for _, sql in world.selects],
        )

    def test_a_failing_check_is_a_valid_failure(self):
        result, _ = judged(doc(), [(1,), (2,)], refused=0)
        self.assertEqual(result["verdict"], "FAIL", result["reasons"])

    def test_every_bound_member_must_hold_the_lock(self):
        for saved in ([], [(1,)], [(1,), (3,)], [(1,), (2,), (3,)]):
            with self.subTest(saved=saved):
                result, world = judged(doc(), saved)
                self.assertEqual(result["verdict"], "INVALID")
                self.assertEqual(
                    named(result, "the-family-is-saved")["status"], "violated"
                )
                self.assertFalse(world.commands)

    def test_a_seed_that_names_nobody_bound_is_refused(self):
        for members in ([], [{"cast_index": 0, "who": "Og", "guid": 1, "name": "Og"}]):
            with self.subTest(members=members):
                result, _ = judged(doc(), [(1,), (2,)], members=members)
                self.assertEqual(result["verdict"], "INVALID")
                self.assertIn("lock", " ".join(result["reasons"]))

    def test_without_the_word_the_boss_credit_is_asked_as_before(self):
        d = doc()
        del d["arrange"][0]["instance"]["lock"]
        result, _ = judged(d, [(1,), (2,)])
        self.assertEqual(result["verdict"], "INVALID")

    def test_the_word_alone_proves_nothing(self):
        d = doc()
        d["observe"][0] = {
            "name": "anything", "role": "precondition", "when": "start",
            "sql": "SELECT COUNT(*) FROM overseer_guild_run", "expect": {"scalar": ">= 0"},
        }  # fmt: skip
        result, _ = judged(d, [(1,), (2,)])
        self.assertEqual(result["verdict"], "INVALID")
        self.assertIn("lock", " ".join(result["reasons"]))

    def test_the_judge_refuses_a_fight_itself_when_lint_was_not_run(self):
        d = doc()
        d["observe"][1]["name"] = "the-boss-is-dead"
        result, _ = judged(d, [(1,), (2,)])
        self.assertEqual(result["verdict"], "INVALID")

    def test_a_lock_beside_an_unlocked_copy_opens_nothing(self):
        d = doc()
        d["arrange"].append({"instance": {"map": "Blackrock Depths", "as": "brd"}})
        result, _ = judged(d, [(1,), (2,)])
        self.assertEqual(result["verdict"], "INVALID")


class LockLintTest(unittest.TestCase):
    def test_the_shape_is_clean(self):
        self.assertEqual(errors(doc()), [])

    def test_lock_is_true_or_absent(self):
        for value in (False, "yes", 1, None):
            with self.subTest(value=value):
                d = doc()
                d["arrange"][0]["instance"]["lock"] = value
                self.assertTrue(errors(d))

    def test_a_lock_binds_somebody(self):
        d = doc()
        del d["arrange"][0]["instance"]["bind"]
        self.assertTrue(errors(d))

    def test_a_lock_needs_its_start_condition(self):
        d = doc()
        d["observe"][0] = {"name": "cast-online", "role": "precondition", "when": "start", "online": "cast"}  # fmt: skip
        self.assertTrue(errors(d))

    def test_the_condition_is_a_start_precondition_on_a_lock_and_nothing_else(self):
        for change in (
            {"role": "check"},
            {"when": "end"},
            {"when": "continuous"},
            {"lock": "other"},
            {"lock": True},
            {"expect": {"scalar": ">= 0"}},
            {"sql": "SELECT 1"},
            {"online": "cast"},
        ):
            with self.subTest(change=change):
                d = doc()
                d["observe"][0].update(change)
                self.assertTrue(errors(d))

    def test_the_condition_needs_an_instance_that_says_lock(self):
        d = doc()
        del d["arrange"][0]["instance"]["lock"]
        self.assertTrue(errors(d))

    def test_every_copy_of_a_lock_trial_is_a_lock(self):
        d = doc()
        d["arrange"].append(
            {
                "instance": {
                    "map": "Blackrock Depths",
                    "as": "brd",
                    "bind": "family:grug",
                }
            }
        )
        self.assertTrue(errors(d))

    def test_a_lock_trial_names_no_boss_no_clear_and_no_kill(self):
        for name in (
            "the-boss-fell",
            "a-clear-is-written",
            "one-kill",
            "raid-cleared",
            "first-encounter",
        ):
            with self.subTest(name=name):
                d = doc()
                d["observe"][1]["name"] = name
                self.assertTrue(errors(d))
        for sql in (
            "SELECT COUNT(*) FROM log_encounter WHERE map = 409 AND time >= @t0",
            "SELECT COUNT(*) FROM overseer_dungeon_run WHERE outcome = 'cleared'",
            "SELECT COUNT(*) FROM overseer_guild_run WHERE why LIKE '%killed%'",
            "SELECT COUNT(*) FROM overseer_guild_run WHERE why LIKE '%Ragnaros%'",
            "SELECT completedEncounters FROM instance WHERE id = @mc",
        ):
            with self.subTest(sql=sql):
                d = doc()
                d["observe"][1]["sql"] = sql
                self.assertTrue(errors(d))
        d = doc()
        d["observe"].append(
            {
                "name": "in-the-log",
                "role": "check",
                "log": {"pattern": "Magmus", "expect": {"at_least": 1}},
            }
        )
        self.assertTrue(errors(d))
        d = doc()
        d["observe"].append(
            {
                "name": "typed",
                "role": "precondition",
                "when": "end",
                "encounter": {"instance": "mc", "boss": "Ragnaros"},
            }
        )
        self.assertTrue(errors(d))

    def test_an_ordinary_word_that_holds_kill_passes(self):
        d = doc()
        d["observe"][1]["name"] = "the-skill-is-read"
        self.assertEqual(errors(d), [])


class ShippedLockTrialsTest(unittest.TestCase):
    def test_both_say_lock_and_no_other_trial_does(self):
        found = set()
        for path in sorted((ROOT / "data" / "decrees").glob("*.yaml")):
            d = loads(path.read_text(encoding="utf-8"))
            if any("lock" in s.get("instance", {}) for s in d.get("arrange") or []):
                found.add(d["id"])
                self.assertEqual(errors(copy.deepcopy(d)), [])
        self.assertEqual(found, set(LOCK_TRIALS))


if __name__ == "__main__":
    unittest.main()
