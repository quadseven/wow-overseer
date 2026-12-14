"""Quest 817 Practical Prey: a quester hunts Durotar Tigers for Vel'rin Fang.

The world rows (read 2026-12-06): QuestLevel 8, MinLevel 5, Horde only,
given and ended by Vel'rin Fang (creature 3194) on map 1 at about
(-798, -4921). It asks for 4 Durotar Tiger Fur (item 4892), which Durotar
Tiger (creature 3121) drops; the tiger has 30 spawns on map 1.

So the quest is open to an eligible Horde quester, the planner hunts a tiger
while the fur count is short, and it hands the quest in once four furs are
carried. Two idle hours give the plain STALLED reason, not STALLED_UNSOURCED.

Spawn guids and tiger positions are fixture-only representations of the
spawn field; the giver position follows the world row.
"""

import unittest

import classquest
import questers
from test_questers import ORC, WARRIOR, giver, mirra, quest, spawn, world

PRACTICAL_PREY = 817
DUROTAR = 14
FUR, WANTED = 4892, 4
TIGER, TIGER_SPAWNS = 3121, 30
VELRIN = 3194
VELRIN_X, VELRIN_Y = -797.523, -4921.17


def tiger_spawn(i):
    return spawn(
        81700 + i,
        TIGER,
        -600.0 + (i % 6) * 80.0,
        -5300.0 - (i // 6) * 80.0,
        level=5,
        map_id=1,
        name="Durotar Tiger",
    )


def practical_prey_world():
    row = quest(
        PRACTICAL_PREY,
        DUROTAR,
        8,
        min_level=5,
        races=690,
        title="Practical Prey",
    )
    row.update(npc_count1=0, item1=FUR, item_count1=WANTED)
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(
                PRACTICAL_PREY,
                "start",
                8317,
                VELRIN,
                VELRIN_X,
                VELRIN_Y,
                map_id=1,
                name="Vel'rin Fang",
            ),
            giver(
                PRACTICAL_PREY,
                "end",
                8317,
                VELRIN,
                VELRIN_X,
                VELRIN_Y,
                map_id=1,
                name="Vel'rin Fang",
            ),
        ],
        extra_spawns=[tiger_spawn(i) for i in range(TIGER_SPAWNS)],
        extra_loot=[{"item": FUR, "entry": TIGER}],
    )


def holder(furs=0, status=questers.STATUS_INCOMPLETE, **kw):
    base = dict(
        name="Rokha",
        level=8,
        race=ORC,
        class_id=WARRIOR,
        map_id=1,
        x=VELRIN_X,
        y=VELRIN_Y,
        zone_id=DUROTAR,
        quest_log={PRACTICAL_PREY: status},
        quest_progress={PRACTICAL_PREY: furs},
        quest_item_objectives={PRACTICAL_PREY: {FUR: furs}},
    )
    base.update(kw)
    return mirra(**base)


class AQuesterCanFinishPracticalPrey(unittest.TestCase):
    def test_the_fur_is_sourced_by_the_tiger_spawns(self):
        row = practical_prey_world().quest(PRACTICAL_PREY)
        self.assertEqual(sum(s.entry == TIGER for s in row.fields), TIGER_SPAWNS)

    def test_the_quest_is_open_to_a_fresh_quester(self):
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(practical_prey_world(), fresh, PRACTICAL_PREY))

    def test_a_fresh_quester_takes_it_from_velrin(self):
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        move = questers.plan(practical_prey_world(), fresh, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, PRACTICAL_PREY))

    def test_short_of_furs_it_hunts_a_tiger(self):
        cat = practical_prey_world()
        for furs in range(WANTED):
            move = questers.plan(cat, holder(furs=furs), questers.Clock(), 0.0).move
            with self.subTest(furs=furs):
                self.assertEqual(
                    (move.kind, move.quest, move.spot.entry),
                    (classquest.HUNT, PRACTICAL_PREY, TIGER),
                )

    def test_with_four_furs_it_hands_in(self):
        done = holder(furs=WANTED, status=questers.STATUS_COMPLETE)
        move = questers.plan(practical_prey_world(), done, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, PRACTICAL_PREY))

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        cat = practical_prey_world()
        reason = questers._broken_reason(
            cat.quest(PRACTICAL_PREY),
            cat.facts[PRACTICAL_PREY],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)


class NoSeatPastTheWorthLineTakesItAgain(unittest.TestCase):
    """The worth line on this quest's own numbers, the live gate the ticket's
    current-attempt box turns on (#3707): the quest is level 8, so the take
    closes at 13, and every quester seat read live on 2026-12-08 stands at
    level 41 to 60 — no seat can take the quest again, so no current attempt
    can be planned. The line gates the take only: a seat already holding the
    quest still works it to hunt and hand-in."""

    def test_the_take_holds_through_12_and_closes_at_13(self):
        fresh = dict(quest_log={}, quest_progress={}, quest_item_objectives={})
        cat = practical_prey_world()
        # facts.level is max(QuestLevel, MinLevel) = 8; the line is 4 over it.
        self.assertTrue(
            questers.open_to(cat, holder(level=12, **fresh), PRACTICAL_PREY)
        )
        self.assertFalse(
            questers.open_to(cat, holder(level=13, **fresh), PRACTICAL_PREY)
        )

    def test_no_seat_at_the_rosters_live_levels_is_offered_the_take(self):
        # The live roster read 2026-12-08: levels 41 (lowest seat) to 60.
        fresh = dict(quest_log={}, quest_progress={}, quest_item_objectives={})
        cat = practical_prey_world()
        self.assertFalse(
            questers.open_to(cat, holder(level=41, **fresh), PRACTICAL_PREY)
        )
        self.assertFalse(
            questers.open_to(cat, holder(level=60, **fresh), PRACTICAL_PREY)
        )
        move = questers.plan(cat, holder(level=41, **fresh), questers.Clock(), 0.0).move
        self.assertFalse(
            move is not None
            and move.kind == classquest.TAKE
            and move.quest == PRACTICAL_PREY
        )

    def test_a_seat_holding_it_past_the_line_still_hunts_and_hands_in(self):
        cat = practical_prey_world()
        hunting = holder(furs=1, level=41)
        move = questers.plan(cat, hunting, questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.HUNT, PRACTICAL_PREY, TIGER),
        )
        done = holder(furs=WANTED, status=questers.STATUS_COMPLETE, level=41)
        move = questers.plan(cat, done, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, PRACTICAL_PREY))


if __name__ == "__main__":
    unittest.main()
