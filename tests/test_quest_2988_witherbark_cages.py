"""Witherbark Cages (quest 2988) and Lines of Communication (quest 2995): a
no-objectives verdict the world rows no longer hold, freed for a new try
(#4626).

The rows are the world's. Quest 2988 is level 45, minimum 40, Alliance, and
requires one use of gameobject 144066 (First Witherbark Cage) and one of
144067 (Second Witherbark Cage). Each object has one spawn on the Eastern
Kingdoms. Creature 5636 gives it. Quest 2995 is level 47, minimum 42, Horde,
and requires one use of gameobject 144071 (Highvale Records) and one of
144072 (Highvale Notes), each with one spawn. Creature 7825 gives it. Quest
2932 (Grim Message) sets the event flag, names no area trigger, and requires
no creature, item, or object. Creature 2497 gives it.

The ledger still holds 2988 and 2995 broken for "the world rows define no
required creature, item, or object objective a quester can work" and for the
older sentence "the world defines no required objectives to complete". Those
rows name a world that no longer is: the template requires the objects. The
mend lifts that hold. 2932 is still that kind of quest, so its hold stays.
"""

import unittest

import classquest
import questers
import questledger
from test_questers import (
    ALLIANCE_MASK,
    HORDE_MASK,
    HUMAN,
    ORC,
    WARRIOR,
    ended,
    giver,
    mirra,
    quest,
    started,
)

CAGES, LINES, GRIM = 2988, 2995, 2932
HINTERLANDS, UNDERCITY, EASTERN_KINGDOMS = 47, 1497, 0
FIRST_CAGE, SECOND_CAGE = 144066, 144067
RECORDS, NOTES = 144071, 144072
TALONAXE, ORAN, NIMBOYA = 5636, 7825, 2497
TALONAXE_GUID, ORAN_GUID, NIMBOYA_GUID = 92850, 32034, 630
# The ledger's older sentence. Today's wording is questers.NO_OBJECTIVES.
OLD_NO_OBJECTIVES = "the world defines no required objectives to complete"


def _object(guid, entry, x, y, name):
    return {
        "guid": guid,
        "entry": entry,
        "map_id": EASTERN_KINGDOMS,
        "x": x,
        "y": y,
        "name": name,
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }


def _row(qid, zone, level, min_level, races, title, objects):
    row = quest(qid, zone, level, min_level=min_level, races=races, title=title)
    row["npc1"] = row["npc_count1"] = 0
    for i, (entry, count) in enumerate(objects, start=1):
        row["npc%d" % i] = -entry
        row["npc_count%d" % i] = count
    return row


def world():
    cages = _row(
        CAGES,
        HINTERLANDS,
        45,
        40,
        ALLIANCE_MASK,
        "Witherbark Cages",
        ((FIRST_CAGE, 1), (SECOND_CAGE, 1)),
    )
    lines = _row(
        LINES,
        UNDERCITY,
        47,
        42,
        HORDE_MASK,
        "Lines of Communication",
        ((RECORDS, 1), (NOTES, 1)),
    )
    grim = _row(GRIM, HINTERLANDS, 42, 35, 0, "Grim Message", ())
    grim["special"] = 34
    rows = [cages, lines, grim]
    givers = []
    for qid, guid, entry, x, y, name in (
        (CAGES, TALONAXE_GUID, TALONAXE, 325.18, -1950.5, "Gryphon Master Talonaxe"),
        (LINES, ORAN_GUID, ORAN, 1667.69, 172.24, "Oran Snakewrithe"),
        (GRIM, NIMBOYA_GUID, NIMBOYA, -12348.2, 168.52, "Nimboya"),
    ):
        for role in ("start", "end"):
            givers.append(
                giver(qid, role, guid, entry, x, y, map_id=EASTERN_KINGDOMS, name=name)
            )
    return questers.catalogue(
        rows,
        givers,
        [],
        [],
        [
            started(qid, entry)
            for qid, entry in (
                (CAGES, TALONAXE),
                (LINES, ORAN),
                (GRIM, NIMBOYA),
            )
        ],
        [
            ended(qid, entry)
            for qid, entry in (
                (CAGES, TALONAXE),
                (LINES, ORAN),
                (GRIM, NIMBOYA),
            )
        ],
        object_rows=[
            _object(46042, FIRST_CAGE, -42.83, -2471.28, "First Witherbark Cage"),
            _object(46047, SECOND_CAGE, -43.07, -2465.5, "Second Witherbark Cage"),
            _object(46390, RECORDS, 265.02, -2806.68, "Highvale Records"),
            _object(46389, NOTES, 217.68, -2715.69, "Highvale Notes"),
        ],
    )


def alliance():
    return mirra(
        level=45,
        race=HUMAN,
        class_id=WARRIOR,
        map_id=EASTERN_KINGDOMS,
        x=325.18,
        y=-1950.5,
        zone_id=HINTERLANDS,
    )


def horde():
    return mirra(
        name="Tharn",
        level=47,
        race=ORC,
        class_id=WARRIOR,
        map_id=EASTERN_KINGDOMS,
        x=1667.69,
        y=172.24,
        zone_id=UNDERCITY,
    )


class WitherbarkCages(unittest.TestCase):
    def test_the_rows_name_an_object_the_quester_can_use(self):
        cat = world()
        cages = cat.quest(CAGES)
        lines = cat.quest(LINES)
        self.assertEqual(cages.objects, ((FIRST_CAGE, 1), (SECOND_CAGE, 1)))
        self.assertEqual(lines.objects, ((RECORDS, 1), (NOTES, 1)))
        self.assertEqual(cat.quest(GRIM).objects, ())
        self.assertTrue(cat.facts[GRIM].scripted_event)
        self.assertFalse(cat.facts[CAGES].scripted_event)
        for one in (cages, lines):
            use = [
                u for u in one.uses if u.verb == classquest.USE_OBJECT and u.item == 0
            ]
            self.assertTrue(use, one.id)
            self.assertTrue(all(u.spots for u in use), one.id)

    def test_the_verdict_wordings_the_mend_reads(self):
        self.assertEqual(
            questledger.format_reason(questledger.BrokenKind.NO_OBJECTIVES),
            questers.NO_OBJECTIVES,
        )
        self.assertEqual(questers.NO_OBJECTIVES_OLD, OLD_NO_OBJECTIVES)
        for reason in (questers.NO_OBJECTIVES, OLD_NO_OBJECTIVES):
            self.assertTrue(questers._no_objectives_hold(reason), reason)
        self.assertFalse(questers._no_objectives_hold(questers.STALLED))
        self.assertFalse(questers._no_objectives_hold(questers.SCRIPTED_EVENT))

    def test_a_gameobject_objective_lifts_the_stale_hold(self):
        cat = world()
        reasons = {
            ("Mirra", CAGES): questers.NO_OBJECTIVES,
            ("Mirra", GRIM): OLD_NO_OBJECTIVES,
            ("Tharn", LINES): OLD_NO_OBJECTIVES,
        }
        self.assertEqual(questers.lifted_no_objectives(cat, "Mirra", reasons), {CAGES})
        self.assertEqual(questers.lifted_no_objectives(cat, "Tharn", reasons), {LINES})
        self.assertEqual(
            questers.lifted_no_objectives(
                cat, "Mirra", {("Mirra", GRIM): questers.NO_OBJECTIVES}
            ),
            frozenset(),
        )

    def test_lifted_the_quester_takes_it_again(self):
        cat = world()
        m = alliance()
        reasons = {
            ("Mirra", CAGES): questers.NO_OBJECTIVES,
            ("Mirra", GRIM): OLD_NO_OBJECTIVES,
        }
        held = {CAGES: questers.NO_OBJECTIVES, GRIM: OLD_NO_OBJECTIVES}
        ledger = {
            ("Mirra", CAGES): questers.LEDGER_BROKEN,
            ("Mirra", GRIM): questers.LEDGER_BROKEN,
        }
        known = questers.known_broken("Mirra", held, ledger)
        self.assertIsNone(questers.plan(cat, m, questers.Clock(), 0.0, known).move)
        for qid in questers.lifted_no_objectives(cat, "Mirra", reasons):
            held.pop(qid, None)
            ledger[("Mirra", qid)] = questers.LEDGER_STALLED
        known = questers.known_broken("Mirra", held, ledger)
        p = questers.plan(cat, m, questers.Clock(), 0.0, known)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, CAGES))
        self.assertEqual(p.move.spot.guid, TALONAXE_GUID)
        self.assertIn(GRIM, known)


if __name__ == "__main__":
    unittest.main()
