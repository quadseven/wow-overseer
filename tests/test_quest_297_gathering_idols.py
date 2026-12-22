"""Quest 297 Gathering Idols: a quester can finish it from the world rows.

The ticket's world rows (#2555): QuestLevel 18, MinLevel 13, Loch Modan;
required item 2636 (Carved Stone Idol) x8. No chest holds it; it drops from
creature entries 1165 (Stonesplinter Geomancer, 38%), 1167 (Stonesplinter
Digger, 38%) and 1393 (Berserk Trogg, 100%), with 11, 15 and 5 spawns on map
0 (read 2026-12-06).

So the quest has a spawned source: a quester takes it, hunts a dropper while
short, hands it in with eight idols, and two idle hours give the plain STALLED
reason, not STALLED_UNSOURCED. The stored "objectives did not move" rows are
from October and November; the newest two are abandons.

The first class uses invented positions. `RealWorldRows` below uses the rows read
from acore_world on 2026-12-19: the giver and ender Magmar Fellhew (creature 1345,
spawn 8200), the 31 spawns of the three droppers and the template levels of their
creatures (18, 19 and 20, the `maxlevel` the quester catalogue reads). The proving
world failed both arms of `quest-297-at-quest-level` without saying where, so this
fixes what the planner and the module rows are for those rows.
"""

import unittest

import classquest
import classhunt
import questers
from test_questers import HUMAN, PRIEST, WARRIOR, giver, mirra, quest, spawn, world

GATHERING_IDOLS = 297
LOCH_MODAN = 38
IDOL = 2636
WANTED = 8
DROPPERS = {1165: 11, 1167: 15, 1393: 5}


def idols_world():
    row = quest(GATHERING_IDOLS, LOCH_MODAN, 18, min_level=13, title="Gathering Idols")
    row.update(npc_count1=0, item1=IDOL, item_count1=WANTED)
    spawns = [
        spawn(29700 + 100 * k + i, entry, 100.0 + 10.0 * i, 50.0 * k, level=18)
        for k, (entry, count) in enumerate(DROPPERS.items())
        for i in range(count)
    ]
    loot = [{"item": IDOL, "entry": entry} for entry in DROPPERS]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(GATHERING_IDOLS, "start", 9297, 9297, 0, 0, name="fixture giver"),
            giver(GATHERING_IDOLS, "end", 9297, 9297, 0, 0, name="fixture giver"),
        ],
        extra_spawns=spawns,
        extra_loot=loot,
    )


def holder(idols=0, status=questers.STATUS_INCOMPLETE):
    return mirra(
        name="Kellan",
        level=18,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=LOCH_MODAN,
        quest_log={GATHERING_IDOLS: status},
        quest_progress={GATHERING_IDOLS: idols},
        quest_item_objectives={GATHERING_IDOLS: {IDOL: idols}},
    )


class CanFinishGatheringIdols(unittest.TestCase):
    def test_every_dropper_is_a_spawned_source(self):
        row = idols_world().quest(GATHERING_IDOLS)
        for entry, count in DROPPERS.items():
            with self.subTest(entry=entry):
                self.assertEqual(sum(s.entry == entry for s in row.fields), count)

    def test_the_quest_is_open_to_a_fresh_quester(self):
        fresh = questers.Member(**{**holder().__dict__, "quest_log": {}})
        self.assertTrue(questers.open_to(idols_world(), fresh, GATHERING_IDOLS))

    def test_short_of_eight_it_hunts_a_dropper(self):
        move = questers.plan(idols_world(), holder(idols=3), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, GATHERING_IDOLS))
        self.assertIn(move.spot.entry, DROPPERS)

    def test_with_eight_it_hands_it_in(self):
        done = holder(idols=WANTED, status=questers.STATUS_COMPLETE)
        move = questers.plan(idols_world(), done, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, GATHERING_IDOLS))

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        cat = idols_world()
        reason = questers._broken_reason(
            cat.quest(GATHERING_IDOLS),
            cat.facts[GATHERING_IDOLS],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        self.assertNotEqual(reason, questers.STALLED_UNSOURCED)


GIVER = (8200, 1345, -5713.75, -3783.78)
# (spawn guid, creature entry, x, y, template maxlevel), acore_world 2026-12-19.
REAL_SPAWNS = (
    (8876, 1165, -5627.92, -3998.87, 18),
    (8881, 1165, -5710.49, -3923.7, 18),
    (8883, 1165, -5702.33, -3903.39, 18),
    (8890, 1165, -5586.21, -3898.31, 18),
    (8954, 1165, -5656.39, -3947.77, 18),
    (8957, 1165, -5640.51, -3925.52, 18),
    (8985, 1165, -5742.98, -3987.34, 18),
    (8989, 1165, -5677.81, -3996.1, 18),
    (8994, 1165, -5652.04, -3897.33, 18),
    (9001, 1165, -5651.75, -3899.96, 18),
    (9007, 1165, -5580.44, -3842.25, 18),
    (8860, 1167, -5702.59, -3869.02, 19),
    (8880, 1167, -5702.67, -3898.59, 19),
    (8882, 1167, -5703.36, -3927.25, 19),
    (8885, 1167, -5639.52, -3876.94, 19),
    (8886, 1167, -5574.65, -3865.8, 19),
    (8888, 1167, -5590.77, -3941.31, 19),
    (8889, 1167, -5578.88, -3914.01, 19),
    (8956, 1167, -5679.24, -3942.09, 19),
    (8977, 1167, -5723.6, -3907.66, 19),
    (8979, 1167, -5701.61, -3950.38, 19),
    (8980, 1167, -5748.18, -3957.81, 19),
    (8982, 1167, -5716.1, -3996.91, 19),
    (8988, 1167, -5668.78, -3992.98, 19),
    (8993, 1167, -5727, -3928.46, 19),
    (8996, 1167, -5748.5, -3970.06, 19),
    (8859, 1393, -5697.53, -3869.47, 20),
    (8884, 1393, -5635.5, -3888.33, 20),
    (8887, 1393, -5638.17, -3875.81, 20),
    (8955, 1393, -5669.92, -3948.64, 20),
    (8990, 1393, -5651.99, -3996.89, 20),
)


def real_world():
    row = quest(GATHERING_IDOLS, LOCH_MODAN, 18, min_level=13, title="Gathering Idols")
    row.update(npc_count1=0, item1=IDOL, item_count1=WANTED)
    guid, entry, x, y = GIVER
    name = "Magmar Fellhew"
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(GATHERING_IDOLS, "start", guid, entry, x, y, name=name),
            giver(GATHERING_IDOLS, "end", guid, entry, x, y, name=name),
        ],
        extra_spawns=[
            spawn(g, e, sx, sy, level=lv) for g, e, sx, sy, lv in REAL_SPAWNS
        ],
        extra_loot=[{"item": IDOL, "entry": entry} for entry in DROPPERS],
    )


def at_giver(**kw):
    guid, entry, x, y = GIVER
    return mirra(
        name="Kellan",
        level=18,
        race=HUMAN,
        class_id=WARRIOR,
        zone_id=LOCH_MODAN,
        x=x,
        y=y,
        **kw,
    )


class RealWorldRows(unittest.TestCase):
    """Kellan at level 18 beside Magmar Fellhew, quest 297 in the log, aimed at it:
    the decree's start."""

    def held(self, idols=0, status=questers.STATUS_INCOMPLETE, **kw):
        return at_giver(
            quest_log={GATHERING_IDOLS: status},
            quest_progress={GATHERING_IDOLS: idols},
            quest_item_objectives={GATHERING_IDOLS: {IDOL: idols}},
            **kw,
        )

    def plan(self, member):
        return questers.plan(
            real_world(), member, questers.Clock(), 0.0, aim=GATHERING_IDOLS
        )

    def test_the_real_spawn_counts_match_the_ticket(self):
        fields = real_world().quest(GATHERING_IDOLS).fields
        for entry, count in DROPPERS.items():
            with self.subTest(entry=entry):
                self.assertEqual(sum(s.entry == entry for s in fields), count)

    def test_no_dropper_is_over_level_for_a_level_18_quester(self):
        fields = real_world().quest(GATHERING_IDOLS).fields
        self.assertEqual(len(classquest.within_level(self.held(), fields)), len(fields))
        self.assertEqual({s.level for s in fields}, {18, 19, 20})

    def test_from_the_giver_the_aim_hunts_the_nearest_dropper(self):
        member = self.held()
        move = self.plan(member).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, GATHERING_IDOLS))
        near = min(
            real_world().quest(GATHERING_IDOLS).fields,
            key=lambda s: questers._yards(member, s),
        )
        self.assertEqual(move.spot.guid, near.guid)
        self.assertIn(move.spot.entry, DROPPERS)

    def test_the_step_walks_to_the_dropper_then_writes_the_hunt_row(self):
        world_ = real_world()
        member = self.held()
        move = self.plan(member).move
        step = questers.step_for(member, move, 400, quest=world_.quest(GATHERING_IDOLS))
        self.assertEqual(
            step.walk.command, "walk-to-spawn creature:%d near:12" % move.spot.guid
        )
        self.assertEqual(len(step.rows), 1)
        self.assertEqual(
            step.rows[0].command,
            "%s creature:%d item:%d count:%d max:%d"
            % (classhunt.VERB, move.spot.entry, IDOL, WANTED, classhunt.MAX_SECONDS),
        )

    def test_short_by_one_it_still_hunts(self):
        move = self.plan(self.held(idols=WANTED - 1)).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, GATHERING_IDOLS))

    def test_with_eight_it_hands_in_to_magmar_fellhew(self):
        done = self.held(idols=WANTED, status=questers.STATUS_COMPLETE)
        move = self.plan(done).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, GATHERING_IDOLS))
        self.assertEqual(move.spot.entry, GIVER[1])


if __name__ == "__main__":
    unittest.main()
