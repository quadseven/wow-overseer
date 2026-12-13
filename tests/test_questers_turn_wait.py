"""A held quest whose objectives never get a turn is hunted at half its stall
horizon (#3850).

Measured on the live realm 2026-10-17 to 2026-10-27: quest 891 (The Guns of
Northwatch) was taken at its giver by three questers and shared into three
more logs, and not one of them ever hunted it — the command history holds no
hunt aimed at any of its five objective creatures. Its spawns stand a
zone-corner away from the strip the questers work, so while the log has room
a take always preempted the hunt and once the log was full another quest's
nearer field always won. After two hours of play the stall clock judged it
(the last move's quest runs its clock even while it is only waiting its
turn) or the bot's own grey-quest trim dropped it, and a share put it back:
one quester dropped and re-acquired it seven times in four days. Realm-wide
350 characters hold the quest, none has ever been rewarded, and not one log
row has its objectives complete — while every single objective has been
attained by someone (18 characters gathered all ten medals, 10 killed the
captain) and the world rows for the quest are correct.

The fix: a held incomplete quest whose stall clock has stood at half the
stall horizon without its objectives moving gets its turn — its nearest
eligible field is hunted before more takes are queued and before another
quest's nearer field wins.
"""

import unittest

import classquest
import questers
from test_questers import (
    ELWYNN,
    NORTHSHIRE,
    ended,
    giver,
    mirra,
    quest,
    spawn,
    started,
    world,
)


def still_clock(name, still, young=()):
    """A stall clock where each quest in `still` has stood unmoved for half
    the stall horizon and each in `young` for one pass."""
    clock = questers.Clock()
    step = questers.PLAY_GAP_SECONDS
    horizon = questers.TURN_WAIT_SECONDS
    for i in range(horizon // step + 1):
        now = float(step * i)
        for qid in still:
            clock.observe(name, qid, (3, 0), now, True)
        if now < step:
            for qid in young:
                clock.observe(name, qid, (3, 0), now, True)
    return clock


def world_without_the_field():
    """Quests 1 and 2 of the standard world, but the wolf spawn of quest 1 is
    gone from the world: the quest is due its turn and has nothing to go to."""
    quests = [
        quest(1, NORTHSHIRE, 2, kill=200, count=8, title="Wolves Across the Border"),
        quest(2, NORTHSHIRE, 3, kill=201, title="Kobold Camp Cleanup"),
    ]
    givers = [
        giver(1, "start", 1001, 100, 0, 0),
        giver(1, "end", 1001, 100, 0, 0),
        giver(2, "start", 1002, 101, 60, 0),
        giver(2, "end", 1002, 101, 60, 0),
    ]
    spawns = [spawn(2002, 201, 250, 0, level=3)]
    starts = [started(1, 200), started(2, 201)]
    ends = [ended(1, 200), ended(2, 201)]
    return questers.catalogue(quests, givers, spawns, [], starts, ends)


class AQuestWaitingItsTurnIsHunted(unittest.TestCase):
    """Quest 1 is held with its kill 140 yards off; quest 2's giver is 50
    yards off and the log has room. While the quest's objectives have been
    still for half the stall horizon, the hunt comes before the take."""

    def test_at_half_the_stall_horizon_it_hunts(self):
        clock = still_clock("Mirra", still=(1,))
        p = questers.plan(
            world(), mirra(zone_id=NORTHSHIRE, x=10.0, quest_log={1: 3}), clock, 3600.0
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.HUNT, 1))

    def test_below_the_line_takes_still_win(self):
        clock = still_clock("Mirra", still=(), young=(1,))
        p = questers.plan(
            world(), mirra(zone_id=NORTHSHIRE, x=10.0, quest_log={1: 3}), clock, 700.0
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 2))

    def test_the_quest_still_longest_is_hunted_first(self):
        clock = still_clock("Mirra", still=(1,), young=(2,))
        p = questers.plan(
            world(),
            mirra(zone_id=NORTHSHIRE, x=10.0, quest_log={1: 3, 2: 3}),
            clock,
            3600.0,
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.HUNT, 1))

    def test_a_due_quest_with_no_field_does_not_block_the_takes(self):
        clock = still_clock("Mirra", still=(1,))
        p = questers.plan(
            world_without_the_field(),
            mirra(zone_id=NORTHSHIRE, x=10.0, quest_log={1: 3}),
            clock,
            3600.0,
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 2))


class TheZoneOfAStillQuestIsIrrelevant(unittest.TestCase):
    """The hunt of a quest at its turn is not gated by the zone the quester
    stands in: quest 891's giver stood in its own zone while its objectives
    stood across the bay, and the quester working another zone never came for
    them. The nearest field of the quest due its turn is hunted from anywhere
    on the map, as any hunt is."""

    def test_it_hunts_across_zones(self):
        clock = still_clock("Mirra", still=(1,))
        p = questers.plan(
            world(), mirra(zone_id=ELWYNN, x=10.0, quest_log={1: 3}), clock, 3600.0
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.HUNT, 1))


if __name__ == "__main__":
    unittest.main()
