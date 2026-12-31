"""Quest 1448 In Search of The Temple: an exploration quest a lone quester walks to its trigger (#4388).

The world rows (acore_world, as the dev realm has them): QuestLevel 43, MinLevel
38, Stormwind City (QuestSortID 1519), no required item or creature/object rows,
no previous quest, SpecialFlags 2 and one areatrigger_involvedrelation row,
trigger 362. Trigger 362 is a sphere of radius 150 at (-10429.4, -3828.84, -31.6)
on map 0, in the Swamp of Sorrows, and is no teleport. Brohann Caskbelly
(creature 5384, spawn 35221 at -8464, 516.2 on map 0) gives and takes it. Jade
(creature 1063, spawn 134243 at -10444.9, -3826.08) stands 15.7 yards from the
trigger's centre, inside its radius.

Until now a lone quester skipped the quest at take time and broke it with "requires
area-trigger credit that the lone-quester planner cannot earn", though
mod-overseer knocks a roster character through its quest's trigger once it stands
inside (wow-overseer#3205). Now it takes the quest, walks to the spawn inside the
trigger, and hands the quest in once the module has credited it.
"""

import math
import pathlib
import sqlite3
import unittest

from ephemeral import lint
from ephemeral.miniyaml import loads
from test_questers import ended, giver, started
from test_questers_eligibility import HUMAN, row

import classquest
import questers

QUEST = 1448
DECREE = (
    pathlib.Path(__file__).resolve().parent.parent
    / "data"
    / "decrees"
    / "in-search-of-the-temple-quest-1448-walks-to-its-trigger.yaml"
)
BOX = "Live: A quester can finish this quest, or the ticket says why no one can"
STORMWIND = 1519
BROHANN = (35221, 5384, -8464.0, 516.193)
JADE = (134243, 1063, -10444.9, -3826.08)
TRIGGER = (362, -10429.4, -3828.84, -31.6296, 150.0)


def trigger_row(spot=JADE, trigger=TRIGGER, quest=QUEST, map_id=0, name="Jade"):
    """One TRIGGER_SPOTS_SQL row: a quest's trigger and a creature spawn inside it."""
    tid, tx, ty, tz, radius = trigger
    guid, entry, x, y = spot
    return {
        "quest": quest,
        "trigger": tid,
        "tx": tx,
        "ty": ty,
        "tz": tz,
        "radius": radius,
        "guid": guid,
        "entry": entry,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": name,
    }


def _world_db(relations, triggers, teleports, creatures):
    """An in-memory acore_world with the tables TRIGGER_SPOTS_SQL reads."""
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.create_function("SQRT", 1, math.sqrt)
    con.create_function("POW", 2, math.pow)
    con.execute("ATTACH DATABASE ':memory:' AS acore_world")
    con.execute(
        "CREATE TABLE acore_world.areatrigger_involvedrelation (id INT, quest INT)"
    )
    con.execute(
        "CREATE TABLE acore_world.areatrigger "
        "(entry INT, map INT, x REAL, y REAL, z REAL, radius REAL)"
    )
    con.execute("CREATE TABLE acore_world.areatrigger_teleport (id INT)")
    con.execute(
        "CREATE TABLE acore_world.creature "
        "(guid INT, id INT, map INT, position_x REAL, position_y REAL)"
    )
    con.execute("CREATE TABLE acore_world.creature_template (entry INT, name TEXT)")
    con.executemany(
        "INSERT INTO acore_world.areatrigger_involvedrelation (quest, id) VALUES (?, ?)",
        relations,
    )
    con.executemany(
        "INSERT INTO acore_world.areatrigger VALUES (?, ?, ?, ?, ?, ?)", triggers
    )
    con.executemany(
        "INSERT INTO acore_world.areatrigger_teleport VALUES (?)",
        [(t,) for t in teleports],
    )
    con.executemany(
        "INSERT INTO acore_world.creature VALUES (?, ?, ?, ?, ?)", creatures
    )
    con.executemany(
        "INSERT INTO acore_world.creature_template VALUES (?, ?)",
        [(1063, "Jade"), (BROHANN[1], "Brohann Caskbelly")],
    )
    return con


def world(trigger_rows=(trigger_row(),), area_trigger=1):
    rows = [
        row(
            QUEST,
            "In Search of The Temple",
            STORMWIND,
            43,
            38,
            special=2,
            area_trigger=area_trigger,
        )
    ]
    guid, entry, x, y = BROHANN
    givers = [
        giver(QUEST, role, guid, entry, x, y, map_id=0, name="Brohann Caskbelly")
        for role in ("start", "end")
    ]
    return questers.catalogue(
        rows,
        givers,
        [],
        [],
        [started(QUEST, entry)],
        [ended(QUEST, entry)],
        trigger_rows=list(trigger_rows),
    )


def quester(status=None, at=BROHANN, zone=STORMWIND, **kw):
    log = {} if status is None else {QUEST: status}
    return questers.Member(
        name="Mirra",
        level=43,
        race=HUMAN,
        class_id=1,
        map_id=0,
        x=at[2],
        y=at[3],
        zone_id=zone,
        online=True,
        quest_log=log,
        **kw,
    )


def plan(cat, m, last_quest=0, now=0.0, clock=None):
    return questers.plan(cat, m, clock or questers.Clock(), now, last_quest=last_quest)


class InSearchOfTheTemple(unittest.TestCase):
    def test_the_quest_is_read_as_an_exploration_with_a_spot_inside_its_trigger(self):
        facts = world().facts[QUEST]
        self.assertTrue(facts.exploration)
        (spot,) = facts.trigger_spots
        self.assertEqual((spot.guid, spot.entry, spot.map_id), (JADE[0], JADE[1], 0))

    def test_the_world_read_keeps_only_spawns_well_inside_a_sphere_trigger(self):
        """TRIGGER_SPOTS_SQL run on the ticket's world rows: Jade, 15.7 yards
        inside trigger 362's radius of 150, is the one spot. A spawn within
        EXPLORE_MARGIN of the edge, one on another map, a zero-radius trigger,
        a teleport trigger and a quest not asked for give no row."""
        tid, tx, ty, tz, radius = TRIGGER
        edge_x = tx + radius - questers.EXPLORE_MARGIN + 1
        con = _world_db(
            relations=[(QUEST, tid), (QUEST, 900), (QUEST, 901), (7, tid)],
            triggers=[
                (tid, 0, tx, ty, tz, radius),
                (900, 0, tx, ty, tz, 0.0),
                (901, 0, tx, ty, tz, radius),
            ],
            teleports=[901],
            creatures=[
                (JADE[0], JADE[1], 0, JADE[2], JADE[3]),
                (BROHANN[0], BROHANN[1], 0, BROHANN[2], BROHANN[3]),
                (500, 1063, 0, edge_x, ty),
                (501, 1063, 1, JADE[2], JADE[3]),
            ],
        )
        rows = con.execute(questers.TRIGGER_SPOTS_SQL.format(quests=QUEST)).fetchall()
        self.assertEqual(
            [(r["quest"], r["trigger"], r["guid"], r["name"]) for r in rows],
            [(QUEST, tid, JADE[0], "Jade")],
        )
        facts = world(trigger_rows=[dict(r) for r in rows]).facts[QUEST]
        self.assertEqual([s.guid for s in facts.trigger_spots], [JADE[0]])

    def test_it_is_taken_from_brohann_not_skipped(self):
        p = plan(world(), quester())
        self.assertEqual(list(p.broken), [])
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, QUEST))
        self.assertEqual(p.move.spot.guid, BROHANN[0])

    def test_held_it_is_walked_to_the_spawn_inside_the_trigger(self):
        cat = world()
        m = quester(questers.STATUS_INCOMPLETE)
        p = plan(cat, m)
        self.assertEqual(list(p.broken), [])
        self.assertEqual((p.move.kind, p.move.quest), (questers.EXPLORE, QUEST))
        self.assertEqual(p.move.spot.guid, JADE[0])
        step = questers.step_for(m, p.move, 0, cat.quest(QUEST))
        self.assertEqual(step.rows, ())
        self.assertIn(f"walk-to-spawn creature:{JADE[0]}", step.walk.command)
        self.assertIn(f"near:{questers.EXPLORE_NEAR}", step.walk.command)

    def test_inside_the_trigger_the_walk_writes_nothing_more(self):
        cat = world()
        m = quester(questers.STATUS_INCOMPLETE, at=JADE, zone=8)
        p = plan(cat, m, last_quest=QUEST)
        self.assertEqual(p.move.kind, questers.EXPLORE)
        self.assertIsNone(questers.step_for(m, p.move, 0, cat.quest(QUEST)))

    def test_credited_it_is_handed_in_to_brohann(self):
        m = quester(questers.STATUS_COMPLETE, at=JADE, zone=8)
        p = plan(world(), m)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, QUEST))
        self.assertEqual(p.move.spot.guid, BROHANN[0])

    def test_a_quest_waiting_its_turn_does_not_run_the_stall_clock(self):
        cat = world()
        m = quester(questers.STATUS_INCOMPLETE)
        clock = questers.Clock()
        plan(cat, m, now=0.0, clock=clock)
        p = plan(cat, m, now=questers.STALL_SECONDS + 60.0, clock=clock)
        self.assertEqual(list(p.broken), [])

    def test_a_trigger_that_never_credits_still_breaks_after_the_stall(self):
        cat = world()
        m = quester(questers.STATUS_INCOMPLETE, at=JADE, zone=8)
        clock = questers.Clock()
        now, found = 0.0, []
        while now <= questers.STALL_SECONDS + 600 and not found:
            found = list(plan(cat, m, last_quest=QUEST, now=now, clock=clock).broken)
            now += 60.0
        self.assertEqual([(b.quest, b.held) for b in found], [(QUEST, True)])
        self.assertEqual(found[0].reason, questers.AREA_TRIGGER)

    def test_a_trigger_with_no_spawn_inside_it_is_still_skipped_with_its_reason(self):
        p = plan(world(trigger_rows=()), quester())
        self.assertIsNone(p.move)
        (broken,) = p.broken
        self.assertEqual((broken.quest, broken.held), (QUEST, False))
        self.assertEqual(broken.reason, questers.AREA_TRIGGER)

    def test_a_spawn_on_another_map_is_no_way_to_the_trigger(self):
        far = trigger_row(map_id=1)
        facts = world(trigger_rows=(far,)).facts[QUEST]
        self.assertEqual(facts.trigger_spots, ())

    def test_the_spots_are_the_ones_nearest_the_trigger_centre(self):
        rows = [
            trigger_row(spot=(900 + n, 1063, -10429.4 + 3 * n, -3828.84))
            for n in range(1, 9)
        ]
        spots = world(trigger_rows=rows).facts[QUEST].trigger_spots
        self.assertEqual(len(spots), questers.TRIGGER_SPOTS_KEPT)
        self.assertEqual(
            sorted(s.guid for s in spots),
            [901 + n for n in range(questers.TRIGGER_SPOTS_KEPT)],
        )


class TheProvingWorld(unittest.TestCase):
    """The decree's start is one from which the planner writes the row it counts."""

    @classmethod
    def setUpClass(cls):
        cls.text = DECREE.read_text(encoding="utf-8")
        cls.doc = loads(cls.text)
        cls.seed = cls.doc["cast"][0]["set"]
        cls.sql = {o["name"]: o.get("sql", "") for o in cls.doc["observe"]}

    def test_it_lints_and_names_the_box(self):
        self.assertEqual(lint.lint_text(self.text), [])
        self.assertEqual(
            self.doc["proves"],
            [{"repo": "quadseven/wow-overseer", "issue": 4388, "criterion": BOX}],
        )

    def test_from_that_start_the_aim_walks_to_the_spawn_it_counts(self):
        self.assertEqual(self.seed["at"], {"creature": "Brohann Caskbelly"})
        self.assertEqual(self.seed["quests"], {str(QUEST): "incomplete"})
        self.assertIn(
            {"at": "0s", "quest_aim": {"who": "Kellan", "quest": QUEST}},
            self.doc["act"],
        )
        cat, m = world(), quester(questers.STATUS_INCOMPLETE)
        move = questers.plan(cat, m, questers.Clock(), 0.0, aim=QUEST).move
        walk = questers.step_for(m, move, 300, cat.quest(QUEST)).walk
        sql = self.sql["the-quester-walked-to-the-trigger"]
        self.assertTrue(walk.command.startswith("walk-to-spawn creature:%d " % JADE[0]))
        self.assertIn("LIKE 'walk-to-spawn creature:%d %%'" % JADE[0], sql)
        self.assertIn("source = '%s'" % walk.source.replace(m.name, "Kellan"), sql)


if __name__ == "__main__":
    unittest.main()
