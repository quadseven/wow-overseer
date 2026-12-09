"""Samophlange's three required valves are usable gameobject objectives."""

import unittest

import classquest
import questers
from test_questers import ORC, WARRIOR, ended, giver, mirra, quest, spawn

SAMOPHLANGE = 900
BARRENS = 17
MAP = 1
VALVES = (4072, 61936, 61935)


def samophlange_world():
    row = quest(SAMOPHLANGE, BARRENS, 14, min_level=10, prev=894, title="Samophlange")
    for index, entry in enumerate(VALVES, start=1):
        row["npc%d" % index] = -entry
        row["npc_count%d" % index] = 1
    giver_entry = 3391
    giver_rows = [
        giver(SAMOPHLANGE, role, 9001, giver_entry, 0.0, 0.0, map_id=MAP)
        for role in ("start", "end")
    ]
    named = [ended(SAMOPHLANGE, giver_entry)]
    object_rows = [
        spawn(9100 + index, entry, 100.0 * index, 0.0, map_id=MAP, name="Valve")
        for index, entry in enumerate(VALVES, start=1)
    ]
    return questers.catalogue(
        [row], giver_rows, [], [], named, named, object_rows=object_rows
    )


def holder(counts=None, complete=False):
    counts = counts or {}
    return mirra(
        name="Quester",
        level=14,
        race=ORC,
        class_id=WARRIOR,
        zone_id=BARRENS,
        map_id=MAP,
        x=0.0,
        y=0.0,
        quest_log={
            SAMOPHLANGE: questers.STATUS_COMPLETE
            if complete
            else questers.STATUS_INCOMPLETE
        },
        quest_progress={SAMOPHLANGE: sum(counts.values())},
        quest_objectives={SAMOPHLANGE: counts},
    )


class SamophlangeValves(unittest.TestCase):
    def test_each_unfinished_valve_is_used_and_counted_in_order(self):
        cat = samophlange_world()
        counts = {}
        for entry in VALVES:
            member = holder(counts)
            move = questers.plan(cat, member, questers.Clock(), 0.0).move
            self.assertEqual((move.kind, move.quest), (classquest.USE, SAMOPHLANGE))
            self.assertEqual(move.use.targets, (entry,))
            step = questers.step_for(member, move, 0, cat.quest(SAMOPHLANGE))
            self.assertEqual(step.rows[0].command, "use-gameobject %d" % entry)
            counts[entry] = 1

    def test_completed_objectives_allow_turn_in(self):
        cat = samophlange_world()
        move = questers.plan(
            cat, holder(dict.fromkeys(VALVES, 1), complete=True), questers.Clock(), 0.0
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, SAMOPHLANGE))


if __name__ == "__main__":
    unittest.main()
