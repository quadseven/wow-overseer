"""A class step the shared retry gate holds spends no class quest allowance (#4431).

Read on the dev realm on 2026-12-21. Cave's guild jobs pass at 06:01 refused 11
members "waits: 6 guild job steps per guild per pass" (Bluk, Cronk, Gorrk and
Thog among them, refused the same way at every Cave pass since 00:44), yet it
wrote only two class quest rows, for Crag and Dakk. The other four of the six
class steps it planned were the crossings of Ezzo, Sylvi, Tharn and Yobb, each
refused five times in a row at the realm crossing cap. The crossing order
(_cross_order_key) puts a cap-refused seat first every pass, the planner
counted its step against CLASSQUEST_STEPS_PER_GUILD, and then the bridge's
retry gate (retrygate.hold, read in _run_job_step) gave the step up for three
hours and wrote nothing. Four of six slots went to steps that never ran, for
hours, while the members behind them stood still.

The rows below are Ezzo's own crossing rows (overseer_command ids 2223829 to
2225595, with a refusal the gate still counts), aged as the 06:01 pass read them, and Jawless's
class walk refusal (id 2224207), whose result runs past the 400 characters the
pass reads.
"""

import unittest

import classquest
import guildjobs
import retrygate
from test_classquest import book, class_plan, class_steps, who
from test_classquest_crossing import eastern

# A refusal the gate counts. The recorded ones were the full realm's; since #4400
# those start no hold (guildjobs.retry_passing).
REFUSED_RESULT = (
    '{"outcome":"refused","reason":"the member is not standing at the berth",'
    '"retry":true,"map":530,"steps":0}'
)
# Ezzo's five refusals, newest first, in minutes before the 06:01 pass.
EZZO_AGES = (127, 177, 199, 237, 254)
HELD = ("Ezzo", "Sylvi", "Tharn", "Yobb")
STARVED = ("Bluk", "Cronk", "Gorrk", "Thog")

JAWLESS_RESULT = (
    '{"outcome":"refused","reason":"the way to the spawn crosses the other '
    'side\'s ground","retryable":false,"transient":false,"goal":"spawn",'
    '"character":"Jawless","request":"walk-to-spawn creature:19151 max:20000",'
    '"map":0,"from":{"x":-7597.26,"y":-2040.25,"z":133.359},"cap_yards":20000,'
    '"destinations_on_map":1,"nearest_yards":7703.26,"spawn":null,'
    '"already_there":false,"timeout_ms":0,"waited_ms":0,"legs":0,'
    '"ground_refusals":0,"reached":null,"spawn_kind":"creature","spawn_id":19151,'
    '"far":false,"combat_ms":0,"pauses":0,"pad_carries":0,"hold_applied":false,'
    '"hold_placed_by_this_row":false,"hold_took_stay":false,'
    '"hold_took_follow":false,"hold_took_new_rpg":false}'
)
# The pass reads LEFT(result, 400) (bridge._JOB_RECENT_SQL).
READ_CHARS = 400


def refused_rows(name, first_id):
    """`name`'s five refused crossings as the bridge's recent read returns
    them: one row per refusal, newest first."""
    return [
        {
            "id": first_id - i,
            "target_name": name,
            "command": "cross-to-map map:1",
            "source": guildjobs.source_for(classquest.CROSS_ACTION, name),
            "status": "error",
            "age": age,
            "result": REFUSED_RESULT,
        }
        for i, age in enumerate(EZZO_AGES)
    ]


def cave_pass():
    held = [eastern(name, guild="Cave", level=50) for name in HELD]
    starved = [
        who(name, guild="Cave", quests_done=frozenset({1505}), level=50)
        for name in STARVED
    ]
    rows = []
    for i, name in enumerate(HELD):
        rows += refused_rows(name, 2225595 + 10 * i)
    recent = guildjobs.recent_from_rows(rows)
    return class_plan(
        [], b=book(), class_candidates=held + starved, recent=recent
    ), rows


class TheRecordedCavePass(unittest.TestCase):
    def test_the_bridge_gate_holds_every_refused_crossing(self):
        _result, rows = cave_pass()
        for name in HELD:
            mine = [r for r in rows if r["target_name"] == name]
            hold = retrygate.hold(mine)
            self.assertIsNotNone(hold, name)
            self.assertEqual(hold.kind, retrygate.GAVE_UP)

    def test_a_held_crossing_leaves_its_class_slot_to_the_next_member(self):
        result, _rows = cave_pass()
        planned = {s.holder for s in class_steps(result)}
        self.assertEqual(planned & set(HELD), set())
        self.assertEqual(planned, set(STARVED))
        for name in STARVED:
            self.assertNotIn(
                "guild job steps per guild per pass", result.class_holds.get(name, "")
            )

    def test_a_held_crossing_says_the_gate_holds_it(self):
        result, _rows = cave_pass()
        for name in HELD:
            self.assertIn(
                "gives up on guildjobs:classquest-cross:" + name,
                result.class_holds[name],
            )

    def test_a_crossing_the_gate_has_let_go_is_planned_again(self):
        held = [eastern("Ezzo", guild="Cave", level=50)]
        rows = refused_rows("Ezzo", 2225595)
        aged = [dict(r, age=r["age"] + retrygate.GIVE_UP_MINUTES) for r in rows]
        result = class_plan(
            [], b=book(), class_candidates=held, recent=guildjobs.recent_from_rows(aged)
        )
        self.assertEqual({s.holder for s in class_steps(result)}, {"Ezzo"})


class TheSameAskAgain(unittest.TestCase):
    """A class hunt refused for good is held as long as the bridge holds it,
    and a hunt the plan moved to another pack is not held here."""

    def hunt_row(
        self,
        guid,
        age,
        reason="the way to the spawn crosses the other side's ground",
    ):
        body = (
            '{"outcome":"refused","reason":"%s","retryable":false,"transient":false}'
            % reason
        )
        return {
            "id": 2224207,
            "target_name": "Aa",
            "command": "walk-to-spawn creature:%d max:20000" % guid,
            "source": guildjobs.source_for(classquest.ACTION, "Aa"),
            "status": "error",
            "age": age,
            "result": body,
        }

    def plan(self, rows):
        hunter = who("Aa", quest_log={1498: 3}, quests_done=frozenset({1505}))
        recent = guildjobs.recent_from_rows(rows)
        return class_plan([hunter], b=book(), recent=recent)

    def test_the_same_hunt_waits_out_the_bridge_hold(self):
        # A permanent refusal that is not a spawn refusal keeps the planner on
        # the same pack, so retry_held holds it for the bridge's permanent wait.
        age = classquest.SPAWN_REFUSED_MINUTES
        rows = [
            self.hunt_row(
                4788,
                age,
                reason="character stands in Outland or Northrend, outside the classic world",
            )
        ]
        self.assertEqual(retrygate.hold(rows).kind, retrygate.PERMANENT)
        result = self.plan(rows)
        self.assertEqual(class_steps(result), [])
        self.assertIn("stops asking guildjobs:classquest:Aa", result.class_holds["Aa"])

    def test_a_hunt_moved_to_another_pack_is_not_held_here(self):
        result = self.plan([self.hunt_row(4788, 20)])
        self.assertEqual([s.holder for s in class_steps(result)], ["Aa"])
        self.assertIn("creature:12197", class_steps(result)[0].rows[0].command)


class AResultCutShort(unittest.TestCase):
    def test_the_head_of_a_cut_result_still_says_the_refusal_is_for_good(self):
        cut = JAWLESS_RESULT[:READ_CHARS]
        self.assertGreater(len(JAWLESS_RESULT), READ_CHARS)
        t = retrygate.tried({"status": "error", "age": 216, "result": cut})
        self.assertEqual(
            t.reason, "the way to the spawn crosses the other side's ground"
        )
        self.assertIs(t.retryable, False)
        self.assertTrue(retrygate.permanent(t))

    def test_the_cut_read_holds_as_long_as_the_full_one(self):
        full = {"status": "error", "age": 216, "result": JAWLESS_RESULT}
        cut = dict(full, result=JAWLESS_RESULT[:READ_CHARS])
        self.assertEqual(retrygate.hold([cut]), retrygate.hold([full]))


if __name__ == "__main__":
    unittest.main()
