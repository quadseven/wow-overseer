"""A Meal Served Cold (quest 212, Stormwind City, level 40) is taken again
after a failed attempt is dropped (#2100).

The ticket's world rows: QuestLevel 40, MinLevel 35, one required item,
Chilled Basilisk Haunch (item 2476), dropped by creature 690. Nothing in
those rows stops a quester: it takes the quest, hunts the dropper and hands
the haunch in. The ledger row said only "the quest failed in the log", the
game's own status for one attempt, and the quest was no longer in the log.

The quester pass drops a failed quest and holds it broken in the bridge memo
(`_quester_ledger`). The ledger already read a failed attempt as one
quester's hour, not a fact about the quest (questers.ledger_state), but the
memo kept the hold for good, so the quester never asked for the quest again.
A failed hold is now released once the quest is out of the log and its drop
has left the day of rows the pass reads (questers.retry_failed_attempts):
the quester tries again at most once a day.

The quest, giver and loot rows are shaped as questers.catalogue reads them
(QUESTS_SQL, GIVERS_SQL, classquest.LOOT_SQL and SPAWNS_SQL) through the
helpers of test_questers. Coordinates and creature levels are invented: the
lane could not read the world, and the fixture fixes them to show the rule.
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn
from test_questers_bridge import Pass

A_MEAL_SERVED_COLD = 212
CHILLED_BASILISK_HAUNCH = 2476
DROPPER = 690
STORMWIND = 1519
GIVER_ENTRY = 9212


def meal_world():
    row = quest(
        A_MEAL_SERVED_COLD,
        STORMWIND,
        40,
        min_level=35,
        title="A Meal Served Cold",
    )
    row.update(item1=CHILLED_BASILISK_HAUNCH, item_count1=1)
    return questers.catalogue(
        [row],
        [
            giver(A_MEAL_SERVED_COLD, "start", 5212, GIVER_ENTRY, 0, 0),
            giver(A_MEAL_SERVED_COLD, "end", 5212, GIVER_ENTRY, 0, 0),
        ],
        [
            spawn(6900 + i, DROPPER, 300 + i * 5, 0, level=38, name="Basilisk")
            for i in range(5)
        ],
        [{"item": CHILLED_BASILISK_HAUNCH, "entry": DROPPER}],
        [{"quest": A_MEAL_SERVED_COLD, "kind": "creature", "entry": GIVER_ENTRY}],
        [{"quest": A_MEAL_SERVED_COLD, "kind": "creature", "entry": GIVER_ENTRY}],
    )


def kellan(**kw):
    base = dict(name="Kellan", level=40, zone_id=STORMWIND, x=10.0, y=0.0)
    base.update(kw)
    return mirra(**base)


def holding(status, haunches=0):
    return kellan(
        quest_log={A_MEAL_SERVED_COLD: status},
        quest_progress={A_MEAL_SERVED_COLD: 0},
        quest_objectives={A_MEAL_SERVED_COLD: {}},
        quest_item_objectives={A_MEAL_SERVED_COLD: {CHILLED_BASILISK_HAUNCH: haunches}},
    )


def drop_row(age, name="Kellan"):
    return questers.Attempt(
        name=name,
        command="abandon quest:%d" % A_MEAL_SERVED_COLD,
        status="delivered",
        age_minutes=age,
    )


class AQuesterCanFinishIt(unittest.TestCase):
    def test_the_quest_is_taken_hunted_and_handed_in(self):
        cat = meal_world()
        clock = questers.Clock()

        take = questers.plan(cat, kellan(), clock, 0.0)
        self.assertEqual(take.broken, ())
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, A_MEAL_SERVED_COLD)
        )

        hunt = questers.plan(cat, holding(questers.STATUS_INCOMPLETE), clock, 60.0).move
        self.assertEqual(
            (hunt.kind, hunt.quest, hunt.spot.entry),
            (classquest.HUNT, A_MEAL_SERVED_COLD, DROPPER),
        )

        turn_in = questers.plan(
            cat, holding(questers.STATUS_COMPLETE, haunches=1), clock, 120.0
        ).move
        self.assertEqual(
            (turn_in.kind, turn_in.quest),
            (classquest.TURN_IN, A_MEAL_SERVED_COLD),
        )

    def test_a_failed_attempt_is_dropped_with_the_plain_failed_reason(self):
        p = questers.plan(
            meal_world(), holding(questers.STATUS_FAILED), questers.Clock(), 0.0
        )
        self.assertEqual(
            [(b.quest, b.reason) for b in p.broken],
            [(A_MEAL_SERVED_COLD, questers.FAILED)],
        )
        self.assertEqual(
            (p.move.kind, p.move.quest), (classquest.ABANDON, A_MEAL_SERVED_COLD)
        )


class RetryFailedAttempts(unittest.TestCase):
    held = {A_MEAL_SERVED_COLD: questers.FAILED}

    def test_a_dropped_failed_quest_with_no_drop_on_record_is_released(self):
        self.assertEqual(
            questers.retry_failed_attempts("Kellan", self.held, {}, ()),
            frozenset({A_MEAL_SERVED_COLD}),
        )

    def test_a_drop_inside_the_read_day_holds_it(self):
        self.assertEqual(
            questers.retry_failed_attempts("Kellan", self.held, {}, (drop_row(30),)),
            frozenset(),
        )

    def test_another_questers_drop_does_not_hold_it(self):
        tried = (drop_row(30, name="Mirra"),)
        self.assertEqual(
            questers.retry_failed_attempts("Kellan", self.held, {}, tried),
            frozenset({A_MEAL_SERVED_COLD}),
        )

    def test_a_failed_quest_still_in_the_log_stays_held(self):
        log = {A_MEAL_SERVED_COLD: questers.STATUS_FAILED}
        self.assertEqual(
            questers.retry_failed_attempts("Kellan", self.held, log, ()),
            frozenset(),
        )

    def test_a_failed_reason_with_a_world_fact_is_released_too(self):
        held = {A_MEAL_SERVED_COLD: questers.FAILED + "; " + questers.NO_OBJECTIVES}
        self.assertEqual(
            questers.retry_failed_attempts("Kellan", held, {}, ()),
            frozenset({A_MEAL_SERVED_COLD}),
        )

    def test_a_world_fact_hold_is_never_released(self):
        held = {A_MEAL_SERVED_COLD: questers.ENDER_MISSING}
        self.assertEqual(
            questers.retry_failed_attempts("Kellan", held, {}, ()), frozenset()
        )


class TheQuesterPass(unittest.TestCase):
    def failed_pass(self, tried=()):
        run = Pass(
            [kellan()],
            ledger={("Kellan", A_MEAL_SERVED_COLD): questers.LEDGER_STALLED},
            cat=meal_world(),
            broken={"Kellan": {A_MEAL_SERVED_COLD: questers.FAILED}},
        )
        run.tried = tuple(tried)
        return run.run()

    def test_the_quest_is_taken_again_once_the_drop_is_a_day_old(self):
        run = self.failed_pass()
        self.assertEqual(
            [r.command for s in run.started for r in s.rows][:1],
            ["take quest:%d" % A_MEAL_SERVED_COLD],
        )
        self.assertNotIn(A_MEAL_SERVED_COLD, run.broken_written["Kellan"])

    def test_the_hold_stays_while_the_drop_is_recent(self):
        run = self.failed_pass([drop_row(30)])
        commands = [r.command for s in run.started for r in s.rows]
        self.assertNotIn("take quest:%d" % A_MEAL_SERVED_COLD, commands)
        self.assertEqual(
            run.broken_written["Kellan"][A_MEAL_SERVED_COLD], questers.FAILED
        )


if __name__ == "__main__":
    unittest.main()
