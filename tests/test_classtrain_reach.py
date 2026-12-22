"""A spell no trainer a member can reach teaches is not one it waits for (#4463).

Level 60 mages sailed between the two classic continents for the teleport to
Shattrath: the pass crossed a member toward any map with a trainer of its
class and never asked whether one there taught what it waited for. The world
rows are the dev realm's own, frozen in fixtures/class_trainer_world.json on
2026-12-22 out of trainer, trainer_spell, creature and factiontemplate_dbc:
every class trainer spell up to level 60, who teaches it, and one spawn per
trainer list, map, land and side.
"""

import asyncio
import json
import pathlib
import unittest
from unittest import mock

from taughtspells import taught
from test_guildsocial_bridge import PYMYSQL, bridge

# The bridge's own copy: another test module can leave a second one behind.
classtrain = bridge.classtrain
guildjobs = bridge.guildjobs
guildroute = bridge.guildroute

_HERE = pathlib.Path(__file__).parent
WORLD = json.loads((_HERE / "fixtures/class_trainer_world.json").read_text())

MAGE, SHAMAN = 8, 7
HUMAN, ORC, DWARF, UNDEAD, GNOME, DRAENEI, BLOOD_ELF = 1, 2, 3, 5, 7, 11, 10
ALLIANCE_RACES, HORDE_RACES = (1, 3, 4, 7, 11), (2, 5, 6, 8, 10)
EXODAR, SHATTRATH, SILVERMOON, DARKSHORE, WETLANDS = 3557, 3703, 3487, 148, 11
TO_SHATTRATH, TO_SHATTRATH_HORDE = 33690, 35715
TO_EXODAR, EXODAR_PORTAL = 32271, 32266
TO_DARNASSUS, TO_IRONFORGE = 3565, 3562


def _rows(class_id):
    """The bridge's class trainer rows (_CLASS_TRAINER_SQL) for one class."""
    return [
        dict(
            {"class_id": class_id, "spell": spell, "level": level, "cost": cost},
            **{"req%d" % (i + 1): need for i, need in enumerate(needs)},
        )
        for spell, level, cost, *needs in WORLD["rows"][str(class_id)]
    ]


def _spawn_rows():
    """The bridge's spawn rows (_CLASS_TRAINER_SPAWNS_SQL)."""
    keys = ("trainer", "class_id", "map", "enemy_group", "x", "y")
    return [dict(zip(keys, row, strict=True)) for row in WORLD["spawns"]]


def _teach_rows():
    return [
        {"trainer": int(trainer), "spell": spell}
        for trainer, spells in WORLD["teaches"].items()
        for spell in spells
    ]


SPAWNS = classtrain.with_spells(_spawn_rows(), _teach_rows())
CONTINENTS = classtrain.grounds({"map": 0, "zone": WETLANDS})


def _due(unknown, race=HUMAN, class_id=MAGE, spawns=SPAWNS, **stands):
    """classtrain.due for a level 60 that knows all but `unknown`."""
    known = {r["spell"] for r in _rows(class_id)} - set(unknown)
    at = classtrain.grounds(stands or {"map": 0, "zone": WETLANDS})
    return classtrain.due(
        _rows(class_id),
        known,
        60,
        race_id=race,
        own_class=class_id,
        reachable=classtrain.reachable(class_id, race, spawns, at),
    )


def _refusal(name, map_id):
    """The module's answer to Rubba's walks on either continent."""
    return {
        "target_name": name,
        "source": "guildtrain:" + name,
        "age": 5,
        "status": "error",
        "result": json.dumps(
            {
                "outcome": "refused",
                "reason": classtrain.NO_REACHABLE_TRAINER_REASON,
                "retryable": False,
                "transient": False,
                "map": map_id,
            }
        ),
    }


def _plan(due, map_id, zone_id, race=HUMAN, money=2195730, stranded=True, **more):
    trainee = classtrain.Trainee(
        "Rubba", "Cave", 60, money, due, True, class_id=MAGE, race_id=race
    )
    walker = guildroute.Walker(
        name="Rubba", map_id=map_id, zone_id=zone_id, by_row=True
    )
    rows = [_refusal("Rubba", map_id)] if stranded else []
    return classtrain.plan(
        [trainee],
        {"Rubba": walker},
        classtrain.recent_walkers(rows),
        frozenset(),
        stranded=classtrain.stranded(rows),
        trainer_spawns=SPAWNS,
        **more,
    )


class TheSpellTaughtInShattrathAlone(unittest.TestCase):
    def test_a_mage_on_either_continent_does_not_wait_for_it(self):
        for map_id, zone in ((0, WETLANDS), (1, DARKSHORE)):
            for stranded in (False, True):
                with self.subTest(map=map_id, stranded=stranded):
                    due = _due({TO_SHATTRATH}, map=map_id, zone=zone)
                    self.assertEqual(due.count, 0)
                    self.assertEqual(due.copper, 0)
                    steps, notes = _plan(due, map_id, zone, stranded=stranded)
                    self.assertEqual((steps, notes), ([], []))

    def test_a_short_purse_does_not_save_for_it(self):
        _steps, notes = _plan(_due({TO_SHATTRATH}), 0, WETLANDS, money=1)
        self.assertEqual(notes, [])

    def test_the_exodar_is_on_that_map_and_does_not_teach_it(self):
        due = _due({TO_SHATTRATH}, map=530, zone=EXODAR)
        self.assertEqual(due.count, 0)
        self.assertEqual(due.out_of_reach, (TO_SHATTRATH,))

    def test_a_member_standing_in_shattrath_still_waits_for_it(self):
        due = _due({TO_SHATTRATH}, map=530, zone=SHATTRATH)
        self.assertEqual((due.count, due.cheapest), (1, 20000))
        self.assertEqual(due.out_of_reach, ())


class ASpellTaughtInTheStartingLands(unittest.TestCase):
    def test_a_member_standing_there_is_walked_to_it(self):
        due = _due({TO_EXODAR, EXODAR_PORTAL, TO_SHATTRATH}, map=530, zone=EXODAR)
        self.assertEqual(due.count, 2)
        steps, _notes = _plan(due, 530, EXODAR, stranded=False)
        self.assertIsInstance(steps[0], classtrain.Walk)

    def test_a_member_bound_there_still_waits_for_it(self):
        due = _due({TO_EXODAR}, map=1, zone=DARKSHORE, bind_map=530, bind_zone=EXODAR)
        self.assertEqual(due.count, 1)
        steps, _notes = _plan(due, 1, DARKSHORE, binds={"Rubba": 530})
        self.assertIsInstance(steps[0], classtrain.Hearth)

    def test_the_other_sides_trainer_does_not_count(self):
        due = _due({TO_EXODAR}, race=ORC, map=530, zone=EXODAR)
        self.assertEqual(due.count, 0)


class TheCrossingGoesWhereTheSpellIsTaught(unittest.TestCase):
    def test_a_spell_taught_on_the_other_continent_is_crossed_for(self):
        steps, notes = _plan(_due({TO_DARNASSUS}), 0, WETLANDS)
        self.assertEqual(notes, [])
        self.assertIsInstance(steps[0], classtrain.Cross)
        self.assertEqual(steps[0].target_map, 1)

    def test_with_both_kinds_it_crosses_for_the_one_it_can_learn(self):
        due = _due({TO_DARNASSUS, TO_SHATTRATH})
        self.assertEqual(due.count, 1)
        self.assertEqual(due.out_of_reach, (TO_SHATTRATH,))
        steps, _notes = _plan(due, 0, WETLANDS)
        self.assertEqual(steps[0].target_map, 1)

    def test_no_crossing_away_from_the_only_continent_that_teaches_it(self):
        steps, notes = _plan(_due({TO_IRONFORGE}), 0, WETLANDS)
        self.assertEqual(steps, [])
        self.assertIn("no boat reaches", notes[0])

    def test_no_crossing_for_the_spell_the_purse_does_not_cover(self):
        # The cheap one is taught here and refused; the dear one is over there.
        rows = [
            {"spell": 1, "level": 1, "cost": 10},
            {"spell": 2, "level": 1, "cost": 900},
        ]
        due = classtrain.due(rows, set(), 60)
        spawns = [
            {"map": 0, "class_id": MAGE, "spells": frozenset({1})},
            {"map": 1, "class_id": MAGE, "spells": frozenset({2})},
        ]
        maps = lambda money: classtrain.trainer_maps(  # noqa: E731
            MAGE, HUMAN, spawns, classtrain.payable(due, money)
        )
        self.assertEqual(maps(100), {0})
        self.assertEqual(maps(1000), {0, 1})

    def test_the_isles_are_left_by_boat_for_a_spell_past_the_first_landing(self):
        due = _due({TO_IRONFORGE}, map=530, zone=EXODAR)
        steps, _notes = _plan(due, 530, EXODAR)
        self.assertEqual(steps[0].target_map, 1)


class EveryClassAndBothSides(unittest.TestCase):
    def test_only_the_mages_portals_past_the_boats_are_out_of_reach(self):
        out = {}
        for class_id in map(int, WORLD["rows"]):
            for side, races in (("a", ALLIANCE_RACES), ("h", HORDE_RACES)):
                for race in races:
                    can = classtrain.reachable(class_id, race, SPAWNS, CONTINENTS)
                    far = {
                        r["spell"]
                        for r in _rows(class_id)
                        if r["spell"] not in can
                        and all(
                            classtrain.racespells.fits(spell, race, class_id)
                            for spell in (r["spell"], *taught(r["spell"]))
                        )
                    }
                    if far:
                        out.setdefault((class_id, side), set()).update(far)
        self.assertEqual(
            out,
            {
                (MAGE, "a"): {TO_EXODAR, EXODAR_PORTAL, TO_SHATTRATH},
                (MAGE, "h"): {32272, 32267, TO_SHATTRATH_HORDE},
            },
        )


class AnUnreadWorldHoldsNobodyBack(unittest.TestCase):
    def test_unread_spawns_judge_nothing(self):
        bare = classtrain.with_spells(_spawn_rows(), None)
        for spawns in (None, [], bare):
            with self.subTest(spawns=spawns and len(spawns)):
                self.assertIsNone(classtrain.reachable(MAGE, HUMAN, spawns, CONTINENTS))
                due = _due({TO_DARNASSUS, TO_SHATTRATH}, spawns=spawns)
                self.assertEqual((due.count, due.out_of_reach), (2, ()))

    def test_unread_teaching_leaves_the_crossing_as_it_was(self):
        bare = classtrain.with_spells(_spawn_rows(), None)
        maps = classtrain.trainer_maps(MAGE, HUMAN, bare, frozenset({TO_DARNASSUS}))
        self.assertLessEqual({0, 1}, maps)


class TheMemberIsNamedOnce(unittest.TestCase):
    def _trainee(self, due):
        return classtrain.Trainee("Rubba", "Cave", 60, 9, due, True, MAGE, HUMAN)

    def test_the_note_names_the_member_and_the_spell(self):
        notes = classtrain.out_of_reach_notes(
            [self._trainee(_due({TO_SHATTRATH})), self._trainee(_due(()))]
        )
        self.assertEqual(len(notes), 1)
        self.assertIn("Rubba", notes[0])
        self.assertIn(str(TO_SHATTRATH), notes[0])

    def test_two_passes_log_it_once_and_write_no_row(self):
        bot = bridge.Bridge.__new__(bridge.Bridge)
        bot._train_walks = {}
        bot._job_steps = {}
        bot._mail_walk_unsupported_until = 0.0
        wrote = mock.Mock(return_value=1)
        with (
            mock.patch.dict(bridge._SAID, clear=True),
            mock.patch.object(bridge, "_names_of", return_value=["Rubba"]),
            mock.patch.object(
                bridge,
                "_fetch_trainees",
                return_value=[self._trainee(_due({TO_SHATTRATH}))],
            ),
            mock.patch.object(
                bridge, "_guild_train_rows", return_value=[_refusal("Rubba", 0)]
            ),
            mock.patch.object(bridge, "_insert_crafter_row", wrote),
            mock.patch.object(bot, "_guild_walkers_busy", return_value=frozenset()),
            mock.patch.object(bot, "_guild_walk_cap", return_value=5000.0),
            self.assertLogs(bridge.log, "INFO") as logged,
        ):
            asyncio.run(bot._guild_train_once())
            asyncio.run(bot._guild_train_once())
        said = [line for line in logged.output if str(TO_SHATTRATH) in line]
        self.assertEqual(len(said), 1, logged.output)
        wrote.assert_not_called()


class TheBridgeReadsWhoTeachesWhat(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(bridge, "_CLASS_TRAINER_SPAWNS", [])
        patch.start()
        self.addCleanup(patch.stop)

    def _due(self, fail=(), empty=(), **stands):
        """_class_training_due for Rubba over the frozen world; a read whose
        SQL holds a word of `fail` raises, and one of `empty` finds no row."""
        base = {"name": "Rubba", "class_id": MAGE, "race_id": HUMAN, "level": 60}
        stands = stands or {"map": 0, "zone": WETLANDS}
        known = [
            dict(base, spell=r["spell"], **stands)
            for r in _rows(MAGE)
            if r["spell"] != TO_SHATTRATH
        ]

        class Cursor(mock.MagicMock):
            def execute(self, sql, params=()):
                self.rows = []
                for words, rows in (
                    ("creature_default_trainer", _spawn_rows()),
                    ("AS trainer, ts.SpellId", _teach_rows()),
                    ("MIN(ts.ReqLevel)", _rows(MAGE)),
                    ("character_homebind", known),
                ):
                    if words in sql:
                        if words in fail:
                            raise PYMYSQL.err.OperationalError(2013, "lost")
                        self.rows = [] if words in empty else rows
                        return

            def fetchall(self):
                return self.rows

        cursor = Cursor()
        cursor.__enter__.return_value = cursor
        conn = mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.cursor.return_value = cursor
        with (
            mock.patch.object(bridge, "_connect", return_value=conn),
            mock.patch.dict(bridge._CLASS_TRAINER_ROWS, clear=True),
        ):
            return bridge._class_training_due(["Rubba"])["Rubba"]

    def test_the_member_owes_nothing_on_the_continents_and_the_spell_beside_it(self):
        self.assertEqual(self._due().count, 0)
        self.assertEqual(self._due().out_of_reach, (TO_SHATTRATH,))
        self.assertEqual(self._due(map=530, zone=SHATTRATH).count, 1)
        self.assertEqual(self._due(map=530, zone=EXODAR).count, 0)

    def test_a_failed_read_leaves_the_spell_owed_and_is_read_again(self):
        for words in ("creature_default_trainer", "AS trainer, ts.SpellId"):
            with self.subTest(read=words):
                with self.assertLogs(bridge.log, "WARNING"):
                    self.assertEqual(self._due(fail=(words,)).count, 1)
                self.assertEqual(self._due().count, 0)
                bridge._CLASS_TRAINER_SPAWNS.clear()

    def test_an_empty_read_leaves_the_spell_owed_too(self):
        for words in ("creature_default_trainer", "AS trainer, ts.SpellId"):
            with self.subTest(read=words):
                self.assertEqual(self._due(empty=(words,)).count, 1)


if __name__ == "__main__":
    unittest.main()
