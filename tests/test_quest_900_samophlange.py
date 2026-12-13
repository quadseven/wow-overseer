"""Samophlange (quest 900): its three valves are used, and a quester on the
other continent crosses to them.

The rows are the world's for quest 900: the quest's three gameobject
objectives (RequiredNpcOrGo), the valves' spawns on Kalimdor, and the control
console that starts and ends the quest. A quester on Eastern Kingdoms holding
the quest has no creature to hunt there, so its only move is the crossing.
"""

import unittest

import classquest
import questers
from test_questers import ORC, WARRIOR, ended, giver, mirra, quest, spawn

SAMOPHLANGE = 900
BARRENS = 17
KALIMDOR = 1
EASTERN_KINGDOMS = 0
TIRISFAL = 85
FILLER = 9999
CONSOLE = 4141
CONSOLE_GUID = 13167
# entry, spawn guid, x, y (the world's gameobject rows)
VALVES = (
    (4072, 15722, 831.215, -2679.75),
    (61936, 15731, 841.276, -2686.75),
    (61935, 15730, 841.212, -2676.38),
)


def samophlange_world():
    row = quest(SAMOPHLANGE, BARRENS, 14, min_level=10, prev=894, title="Samophlange")
    for index, (entry, _guid, _x, _y) in enumerate(VALVES, start=1):
        row["npc%d" % index] = -entry
        row["npc_count%d" % index] = 1
    # A creature-given quest in the same zone keeps the zone on the classic list.
    filler = quest(FILLER, BARRENS, 12, title="Filler")
    givers = [
        giver(FILLER, role, 9002, 3392, 0.0, 0.0, map_id=KALIMDOR)
        for role in ("start", "end")
    ]
    console = {
        "quest": SAMOPHLANGE,
        "kind": "gameobject",
        "entry": CONSOLE,
        "guid": CONSOLE_GUID,
        "map_id": KALIMDOR,
        "x": 825.53,
        "y": -2686.73,
        "name": "Control Console",
        "spawn_time": 2,
    }
    named = [ended(FILLER, 3392)]
    objects = [
        spawn(guid, entry, x, y, map_id=KALIMDOR, name="Valve")
        for entry, guid, x, y in VALVES
    ]
    objects.append(
        spawn(CONSOLE_GUID, CONSOLE, 825.53, -2686.73, map_id=KALIMDOR, name="Console")
    )
    return questers.catalogue(
        [row, filler],
        givers,
        [],
        [],
        [console] + named,
        [console] + named,
        object_rows=objects,
    )


def holder(
    x=830.0,
    y=-2680.0,
    map_id=KALIMDOR,
    zone=BARRENS,
    level=14,
    counts=None,
    complete=False,
):
    counts = counts or {}
    return mirra(
        name="Quester",
        level=level,
        race=ORC,
        class_id=WARRIOR,
        zone_id=zone,
        map_id=map_id,
        x=x,
        y=y,
        quest_log={
            SAMOPHLANGE: questers.STATUS_COMPLETE
            if complete
            else questers.STATUS_INCOMPLETE
        },
        quests_done=frozenset({FILLER}),
        quest_progress={SAMOPHLANGE: sum(counts.values())},
        quest_objectives={SAMOPHLANGE: counts},
    )


class SamophlangeValves(unittest.TestCase):
    def test_each_unfinished_valve_is_used_until_all_three_are_done(self):
        cat = samophlange_world()
        counts = {}
        used = []
        for _ in VALVES:
            move = questers.plan(cat, holder(counts=counts), questers.Clock(), 0.0).move
            self.assertEqual((move.kind, move.quest), (classquest.USE, SAMOPHLANGE))
            entry = move.use.targets[0]
            self.assertNotIn(entry, counts)
            used.append(entry)
            step = questers.step_for(
                holder(counts=counts), move, 0, cat.quest(SAMOPHLANGE)
            )
            self.assertEqual(step.rows[0].command, "use-gameobject %d" % entry)
            counts[entry] = 1
        self.assertEqual(sorted(used), sorted(entry for entry, *_ in VALVES))

    def test_completed_objectives_allow_turn_in(self):
        cat = samophlange_world()
        move = questers.plan(
            cat,
            holder(counts=dict.fromkeys((e for e, *_ in VALVES), 1), complete=True),
            questers.Clock(),
            0.0,
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, SAMOPHLANGE))


class SamophlangeAcrossTheWater(unittest.TestCase):
    def test_level_14_on_eastern_kingdoms_crosses_to_the_valves(self):
        move = questers.plan(
            samophlange_world(),
            holder(x=2000.0, y=300.0, map_id=EASTERN_KINGDOMS, zone=TIRISFAL, level=14),
            questers.Clock(),
            0.0,
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.CROSS, SAMOPHLANGE))
        self.assertEqual(move.to_map, KALIMDOR)

    def test_level_60_on_eastern_kingdoms_crosses_to_the_valves(self):
        move = questers.plan(
            samophlange_world(),
            holder(x=2000.0, y=300.0, map_id=EASTERN_KINGDOMS, zone=TIRISFAL, level=60),
            questers.Clock(),
            0.0,
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.CROSS, SAMOPHLANGE))
        self.assertEqual(move.to_map, KALIMDOR)

    def test_arrived_on_kalimdor_the_quester_uses_a_valve(self):
        move = questers.plan(
            samophlange_world(), holder(x=-440.0, y=-2600.0), questers.Clock(), 0.0
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.USE, SAMOPHLANGE))


if __name__ == "__main__":
    unittest.main()
