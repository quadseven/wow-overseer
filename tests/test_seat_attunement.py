"""A raid seat outside the campaign families walks to Lothos (#4091).

The bridge's half: `_seat_attunement` reads the seats' attunement rows over a
fake database, puts each seat's quest row and Lothos's spawn on the member,
and the guild job plan sends it.
"""

from __future__ import annotations

import unittest
from dataclasses import replace
from unittest import mock

import attunestep
import guildjobs
from test_guild_seat_bags import SEAT, seat
from test_guildjobs import only_step, plan
from test_guildsocial_bridge import bridge

LOTHOS_GUID = 51234


class FakeCursor:
    def __init__(self, log, rows):
        self.log = log
        self.rows = rows
        self.result = []

    def execute(self, sql, params=()):
        self.log.append(sql)
        self.result = []
        for key, rows in self.rows.items():
            if key in sql:
                self.result = list(rows)
                break

    def fetchall(self):
        return list(self.result)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeConn:
    def __init__(self, log, rows):
        self.log = log
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return FakeCursor(self.log, self.rows)


def world(**over):
    rows = {
        "character_queststatus_rewarded": [],
        "character_queststatus q": [],
        "FROM acore_world.quest_template": [
            {"ID": 7487, "MinLevel": 55, "AllowableRaces": 690},
            {"ID": 7848, "MinLevel": 55, "AllowableRaces": 1101},
        ],
        "FROM acore_world.creature": [
            {
                "guid": LOTHOS_GUID,
                "map": 0,
                "position_x": -7508.63,
                "position_y": -1039.84,
                "position_z": 180.995,
            }
        ],
        "FROM characters WHERE": [{"name": SEAT, "level": 60, "race": 1}],
    }
    rows.update(over)
    return rows


def ready_seat(**over):
    skills = {guildjobs.FIRST_AID: (300, 300), guildjobs.COOKING: (300, 300)}
    base = dict(free_slots=30, rewarded=frozenset(), skills=skills)
    base.update(over)
    return seat(**base)


class TheBridgeRead(unittest.TestCase):
    def setUp(self):
        self.sql = []
        self.rows = world()
        patch = mock.patch.object(
            bridge, "_connect", lambda: FakeConn(self.sql, self.rows)
        )
        patch.start()
        self.addCleanup(patch.stop)
        said = mock.patch.object(bridge, "_SEAT_ATTUNE_SAID", {})
        said.start()
        self.addCleanup(said.stop)

    def test_a_level_60_seat_is_given_the_walk_and_the_plan_sends_it(self):
        (m,), lines = bridge._seat_attunement([ready_seat()])
        self.assertEqual(m.attune.command, "take quest:7848")
        self.assertEqual(m.attune.spot.spawn, LOTHOS_GUID)
        self.assertEqual(m.attune.spot.near, int(attunestep.REACH_YARDS))
        # One line for the guild, which names the seat sent and the grep word
        # the live read-back looks for.
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("attunement: Cave raid seats: "))
        self.assertIn("%s goes to Lothos Riftwaker" % SEAT, lines[0])
        step = only_step(plan([m], cap=20000.0), SEAT)
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)
        self.assertIn("walk-to-spawn creature:%d" % LOTHOS_GUID, step.walk.command)

    def test_the_spawn_is_found_by_lothos_entry_and_walked_to_by_its_guid(self):
        found = []
        execute = FakeCursor.execute

        def spy(cursor, sql, params=()):
            found.append((sql, params))
            execute(cursor, sql, params)

        with mock.patch.object(FakeCursor, "execute", spy):
            (m,), _ = bridge._seat_attunement([ready_seat()])
        spawn = [(s, p) for s, p in found if "FROM acore_world.creature" in s]
        self.assertEqual(len(spawn), 1)
        self.assertIn("WHERE id = %s", spawn[0][0])
        self.assertEqual(spawn[0][1], (14387,))  # Lothos Riftwaker's entry
        self.assertNotEqual(LOTHOS_GUID, 14387)
        self.assertEqual(m.attune.spot.spawn, LOTHOS_GUID)

    def test_a_seat_levelling_to_the_cap_is_named_apart_from_those_that_go(self):
        # A level 57 seat holds a quest row, but guildjobs.levelling_first keeps
        # it off the walk, so the raid seats line must not say it goes.
        self.rows["FROM characters WHERE"] = [{"name": SEAT, "level": 57, "race": 1}]
        (m,), lines = bridge._seat_attunement([ready_seat(level=57)])
        self.assertTrue(guildjobs.levelling_first(m))
        self.assertNotIn(SEAT, guildjobs.attune_due([m]))
        self.assertEqual(len(lines), 1)
        self.assertNotIn("goes to Lothos Riftwaker", lines[0])
        self.assertIn("%s levels to 60 first" % SEAT, lines[0])

    def test_the_line_is_said_once_until_it_changes(self):
        bridge._seat_attunement([ready_seat()])
        _, lines = bridge._seat_attunement([ready_seat()])
        self.assertEqual(lines, ())

    def test_an_attuned_seat_is_sent_nowhere(self):
        self.rows.update(
            world(character_queststatus_rewarded=[{"name": SEAT, "quest": 7848}])
        )
        (m,), lines = bridge._seat_attunement([ready_seat()])
        self.assertIsNone(m.attune)
        self.assertIn("1 of 1 attuned", lines[0])

    def test_a_member_who_is_not_a_raid_seat_is_not_read(self):
        other = replace(ready_seat(), name="Nobody")
        (m,), lines = bridge._seat_attunement([other])
        self.assertEqual((m.attune, lines, self.sql), (None, (), []))

    def test_a_failed_read_sends_nobody_and_the_pass_carries_on(self):
        def boom():
            raise OSError("down")

        with mock.patch.object(bridge, "_connect", boom):
            (m,), lines = bridge._seat_attunement([ready_seat()])
        self.assertEqual((m.name, m.attune, lines), (SEAT, None, ()))

    def test_the_switch_off_reads_nothing(self):
        with mock.patch.dict("os.environ", {attunestep.ENV_SWITCH: "off"}):
            (m,), lines = bridge._seat_attunement([ready_seat()])
        self.assertEqual((m.attune, lines, self.sql), (None, (), []))


if __name__ == "__main__":
    unittest.main()
