"""A hearthstone bound on ground that keeps killing its owner is moved at a
city's inn too, and the zone of the member's own inn counts (#3844).

WHY THIS EXISTS. inn_step already moves a stone bound in a zone the member's
deaths leave avoided (#4719), but it passed over two sorts of member. The zone of
a member's own inn is never on its shut list (deathloop.idle_shut_zones, Guard
3), so a member dying at its own inn's door read as well bound. And only a
levelling hub's inn was known, so a member standing in its own capital, where no
hub is, kept its bad stone.
"""

import pathlib
import unittest
from dataclasses import replace

import deathloop
import guildjobs
import guildlevel
from test_death_loop_capped_bind_escape import NAME, SILITHUS, at, of
from test_death_loop_capped_bind_escape import plan as loop_plan
from test_guildlevel_bind import inn_rows
from test_guildlevel_open_quests import QUESTS, fact_rows, master_rows

ORGRIMMAR, STORMWIND = 1637, 1519
KALIMDOR, EASTERN = 1, 0
ORC, HUMAN = 2, 1
GRYSHKA, ALLISON = 4661, 79841
HERE = pathlib.Path(__file__).resolve().parent.parent
BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")


def city_rows():
    return [
        dict(guid=GRYSHKA, map_id=KALIMDOR, x=1634.0, y=-4439.0,
             name="Innkeeper Gryshka", enemy_group=2),
        dict(guid=ALLISON, map_id=EASTERN, x=-8868.0, y=674.0,
             name="Innkeeper Allison", enemy_group=4),
    ]  # fmt: skip


def world(rows=None):
    rows = inn_rows() + city_rows() if rows is None else rows
    return guildlevel.world(QUESTS, master_rows(), fact_rows=fact_rows(), inn_rows=rows)


def in_city(zone=ORGRIMMAR, race=ORC, **over):
    """A level 60 member in a capital, its stone bound at the Silithus inn."""
    map_id, x, y = {
        ORGRIMMAR: (KALIMDOR, 1676.0, -4315.0),
        STORMWIND: (EASTERN, -8840.0, 490.0),
    }[zone]
    base = dict(map_id=map_id, x=x, y=y, zone_id=zone, race=race)
    return at("winterspring", **{**base, **over})


def step(m, avoided=(), leveling=None):
    return guildjobs.inn_step(m, leveling or world(), (), 500, None, avoided)


class TheCityInn(unittest.TestCase):
    def test_a_badly_bound_member_binds_in_its_own_capital(self):
        for zone, race, spawn in (
            (ORGRIMMAR, ORC, GRYSHKA),
            (STORMWIND, HUMAN, ALLISON),
        ):
            with self.subTest(zone=zone):
                got = step(in_city(zone, race), avoided=(SILITHUS,))
                self.assertEqual(spawn, got.key)
                self.assertEqual(
                    ("bind", "here"), (got.rows[0].kind, got.rows[0].command)
                )

    def test_never_in_the_other_sides_capital(self):
        self.assertIsNone(step(in_city(ORGRIMMAR, HUMAN), avoided=(SILITHUS,)))

    def test_a_well_bound_member_is_left_alone_in_a_city(self):
        self.assertIsNone(step(in_city()))

    def test_an_outgrown_home_alone_does_not_bind_in_a_city(self):
        self.assertIsNone(step(in_city(level=40)))

    def test_a_raid_seat_never_binds_off_its_raids_continent(self):
        self.assertIsNone(step(in_city(raid_map=EASTERN), avoided=(SILITHUS,)))
        self.assertIsNotNone(step(in_city(raid_map=KALIMDOR), avoided=(SILITHUS,)))

    def test_an_innkeeper_that_was_not_read_is_no_inn(self):
        got = step(in_city(), avoided=(SILITHUS,), leveling=world(inn_rows()))
        self.assertIsNone(got)


class TheZoneOfItsOwnInn(unittest.TestCase):
    def death(self, age, zone=SILITHUS, **over):
        row = {
            "name": NAME,
            "zone": zone,
            "map": KALIMDOR,
            "age": age,
            "level": 60,
            "grouped": 0,
            "job": "",
            "travel_target": "",
            "killer": "Stinger",
        }
        return {**row, **over}

    def homes(self, rows, **over):
        args = dict(levels={NAME: 60}, home_zones={NAME: SILITHUS})
        return deathloop.deadly_homes(rows, **{**args, **over})

    def test_two_lone_deaths_there_in_a_day_make_a_bad_home(self):
        rows = [self.death(100), self.death(4000)]
        self.assertEqual({NAME: SILITHUS}, self.homes(rows))
        self.assertEqual({}, self.homes(rows[:1]))
        self.assertEqual({}, self.homes(rows, home_zones={NAME: ORGRIMMAR}))
        self.assertEqual({}, self.homes(rows, excluded=(NAME,)))

    def test_deaths_at_work_do_not_count(self):
        rows = [self.death(100, grouped=1), self.death(4000, job="walk-to 1 2 3")]
        self.assertEqual({}, self.homes(rows))

    def test_the_stone_shut_zones_join_the_list_and_the_home(self):
        m = guildjobs.with_stone_shut(in_city(), {NAME: {618}}, {NAME: SILITHUS})
        self.assertEqual(frozenset({618, SILITHUS}), m.stone_shut)
        self.assertEqual(GRYSHKA, step(m).key)

    def test_it_never_binds_on_ground_shut_to_it(self):
        m = at("winterspring")
        self.assertIsNotNone(step(replace(m, stone_shut=frozenset({SILITHUS}))))
        both = frozenset({SILITHUS, m.zone_id})
        self.assertIsNone(step(replace(m, stone_shut=both)))

    def test_the_plan_hands_the_zones_to_the_step(self):
        self.assertEqual(
            [], of(loop_plan([at("winterspring")], loops={}), guildlevel.INN_ACTION)
        )
        got = guildjobs.plan(
            [at("winterspring")],
            masters={"Cave": "Grug", "Bonkers": "Zug"},
            leveling=world(),
            cap=500,
            deadly_homes={NAME: SILITHUS},
        )
        self.assertEqual(1, len(of(got, guildlevel.INN_ACTION)))

    def test_the_bridge_reads_and_hands_them_on(self):
        self.assertTrue("deathloop.deadly_homes(" in BRIDGE)
        self.assertTrue('deadly_homes=facts.get("death_deadly_homes")' in BRIDGE)


if __name__ == "__main__":
    unittest.main()
