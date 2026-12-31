"""A capped family member far from its leader comes to its class trainer (#4483).

The module's training stop goes where the leader goes, and the guild pass leaves
the roster out, so a follower far from both kept its spells waiting with a full
purse. Invented family; map 1 throughout.
"""

import asyncio
import dataclasses
import unittest
from types import SimpleNamespace
from unittest import mock

import classtrain
from test_guildsocial_bridge import bridge

NAMES = ["Oak", "Ash", "Elm"]
WALL = 1_000_000.0
HOUR = 3600.0
DRUID = 11
SPELL = 501


def trainee(name, count=5, money=900, **over):
    base = classtrain.Trainee(
        name,
        "Invented",
        60,
        money,
        classtrain.Due(
            copper=count * 100, count=count, cheapest=100, ready=((SPELL, 100),)
        ),
        online=True,
        class_id=DRUID,
        race_id=4,
    )
    return dataclasses.replace(base, **over)


def spawn(x=1500.0, spells=(SPELL,), map_id=1, enemy=0):
    return {
        "map": map_id,
        "class_id": DRUID,
        "enemy_group": enemy,
        "x": x,
        "y": 0.0,
        "z": 0.0,
        "spells": frozenset(spells),
    }


def standing(**over):
    rows = {
        n: {
            "name": n,
            "map_id": 1,
            "instance_id": 0,
            "pos_x": 0.0,
            "pos_y": 0.0,
            "pos_z": 0.0,
            "race": 4,
            "in_combat": 0,
            "job": "quest",
            "travel_npc": "",
        }
        for n in NAMES
    }
    for name, change in over.items():
        rows[name].update(change)
    return rows


def pick(trainees, rows=None, visits=None, spawns=None):
    return classtrain.family_visit(
        trainees,
        "Oak",
        rows or standing(),
        visits or {},
        [spawn()] if spawns is None else spawns,
        WALL,
    )


class WhoGoes(unittest.TestCase):
    def test_the_member_with_the_most_waiting_goes_and_only_that_one(self):
        visit, _ = pick([trainee("Ash", 4), trainee("Elm", 60)])
        self.assertEqual(("Elm", 60, 1500.0), (visit.name, visit.waiting, visit.yards))

    def test_the_leader_never_goes(self):
        self.assertIsNone(pick([trainee("Oak")])[0])

    def test_nobody_goes_while_a_relative_is_on_such_a_walk(self):
        rows = standing(Ash={"travel_npc": "class trainer"})
        self.assertIsNone(pick([trainee("Elm")], rows)[0])

    def test_a_member_on_another_errand_keeps_it(self):
        rows = standing(Elm={"travel_npc": "vendor"})
        self.assertIsNone(pick([trainee("Elm")], rows)[0])

    def test_below_the_cap_offline_or_poor_stays(self):
        for change in ({"level": 59}, {"online": False}, {"money": 99}):
            with self.subTest(change):
                self.assertIsNone(pick([trainee("Elm", **change)])[0])

    def test_a_member_off_the_leaders_map_waits_and_is_named(self):
        visit, notes = pick([trainee("Elm")], standing(Elm={"map_id": 0}))
        self.assertIsNone(visit)
        self.assertEqual(["Elm waits: its leader is on another map"], notes)

    def test_a_trainer_too_far_off_or_hostile_or_on_another_map_is_no_walk(self):
        for bad in (spawn(x=3001.0), spawn(enemy=1), spawn(map_id=0)):
            with self.subTest(bad):
                self.assertIsNone(pick([trainee("Elm", race_id=1)], spawns=[bad])[0])

    def test_the_nearest_trainer_must_teach_what_the_purse_covers(self):
        # The module walks to the nearest one, whatever the next one teaches.
        spawns = [spawn(x=100.0, spells=(7,)), spawn(x=900.0)]
        self.assertIsNone(pick([trainee("Elm")], spawns=spawns)[0])


class HowSoonAgain(unittest.TestCase):
    def test_a_visit_that_bought_nothing_rests_a_day(self):
        visit, notes = pick([trainee("Elm")], visits={"Elm": (5, WALL - 23 * HOUR)})
        self.assertIsNone(visit)
        self.assertIn("rests from the walk for a day", notes[0])
        self.assertIsNotNone(
            pick([trainee("Elm")], visits={"Elm": (5, WALL - 25 * HOUR)})[0]
        )

    def test_a_visit_that_bought_something_goes_again_after_three_hours(self):
        self.assertIsNone(
            pick([trainee("Elm")], visits={"Elm": (9, WALL - 2 * HOUR)})[0]
        )
        self.assertIsNotNone(
            pick([trainee("Elm")], visits={"Elm": (9, WALL - 4 * HOUR)})[0]
        )

    def test_a_resting_member_does_not_hold_the_next_one(self):
        visit, _ = pick(
            [trainee("Ash", 4), trainee("Elm")], visits={"Elm": (5, WALL - HOUR)}
        )
        self.assertEqual("Ash", visit.name)


class TheBridge(unittest.TestCase):
    def setUp(self):
        self.rows = standing()
        self.busy = set()
        self.aims, self.memos = [], []
        self.called = frozenset()
        self.queue, self.roster = [], [{"name": n, "family": "oaks"} for n in NAMES]
        self.dues = [
            {
                "name": "Elm",
                "guild_name": "Invented",
                "level": 60,
                "money": 900,
                "online": 1,
                "class_id": DRUID,
                "race": 4,
            }
        ]
        world = mock.patch.multiple(
            bridge,
            _solo_bank_rows=lambda names: (self.rows, {}, self.busy),
            _fetch_queue_rows=lambda parked=False: [
                r for r in self.queue if parked or not r.get("parked")
            ],
            _fetch_queue_roster=lambda: self.roster,
            _fetch_called_raid_seats=lambda: self.called,
            _RAID_PICKED={},
            _staging_phase=lambda leader: "",
            _run_ordered_at=lambda leader, now: 0,
            _active_guild_run_names=lambda: [],
            _fetch_dues_rows=lambda names: self.dues,
            _class_training_due=lambda names: {"Elm": trainee("Elm").due},
            _standin_out=lambda: frozenset(),
            _memo_read=lambda kind, strict=False: {},
            _memo_upsert=lambda *a: self.memos.append(a),
            _class_trainer_spawns=lambda: [spawn()],
            _traveller_is_dead=lambda name: False,
            _member_death_disc_refusals=lambda names, aim: {},
            _aim_members_alone=lambda names, aim: self.aims.append((names, aim)) or 1,
        )
        world.start()
        self.addCleanup(world.stop)

    def visit(self):
        return bridge._family_class_visit(NAMES, "Oak")

    def test_the_member_is_aimed_alone_and_the_visit_is_remembered(self):
        self.assertTrue(self.visit())
        self.assertEqual([(["Elm"], "class trainer")], self.aims)
        self.assertEqual(("family_class_visit", "Elm", 5), self.memos[0][:3])

    def test_a_run_a_raid_an_instance_or_a_fight_keeps_everybody(self):
        for change in (
            {"job": "raid:mc"},
            {"instance_id": 7},
            {"in_combat": 1},
            {"map_id": 489},
        ):
            with self.subTest(change):
                self.rows = standing(Ash=change)
                self.assertFalse(self.visit())
        self.rows, self.busy = standing(), {"Oak"}
        self.assertFalse(self.visit())
        self.assertEqual([], self.aims)

    def test_a_waiting_raid_order_keeps_the_family_from_its_first_minute(self):
        """The order has written no job, seat or run yet: it only gathers (#4874).
        The muster list is empty here, as it is right after a restart."""
        for order in (
            {"status": "queued"},
            {"status": "queued", "parked": True},
            {"status": "active"},
        ):
            with self.subTest(order):
                self.queue = [
                    {"family": "oaks", "keyword": bridge.raidrun.MOLTEN_CORE, **order}
                ]
                self.assertFalse(self.visit())
        self.assertEqual([], self.aims)

    def test_when_the_order_is_over_the_walk_goes(self):
        self.queue = [
            {
                "family": "oaks",
                "keyword": bridge.raidrun.MOLTEN_CORE,
                "status": "active",
            }
        ]
        self.assertFalse(self.visit())
        self.queue = []
        self.assertTrue(self.visit())

    def test_a_seat_in_another_familys_gathering_raid_keeps_it_too(self):
        self.called = frozenset({"Ash"})
        self.assertFalse(self.visit())
        self.called = frozenset()
        picked = {"firs": ("moltencore", frozenset({"Ash"}), bridge.time.monotonic())}
        with mock.patch.object(bridge, "_RAID_PICKED", picked):
            self.assertFalse(self.visit())
        self.assertEqual([], self.aims)

    def test_an_order_of_others_or_for_a_dungeon_is_no_raid_of_this_family(self):
        self.called = frozenset({"Yew"})
        self.queue = [
            {
                "family": "firs",
                "keyword": bridge.raidrun.MOLTEN_CORE,
                "status": "active",
            },
            {"family": "oaks", "keyword": "scholomance", "status": "queued"},
        ]
        self.assertTrue(self.visit())

    def test_a_queue_or_seats_that_cannot_be_read_send_nobody(self):
        def broken(*args, **kwargs):
            raise bridge.pymysql.err.MySQLError("gone")

        for name in (
            "_fetch_queue_rows",
            "_fetch_queue_roster",
            "_fetch_called_raid_seats",
        ):
            with self.subTest(name), mock.patch.object(bridge, name, broken):
                with self.assertRaises(bridge.pymysql.err.MySQLError):
                    self.visit()
        self.assertEqual([], self.aims)

    def test_a_family_the_roster_does_not_name_stays(self):
        self.roster = []
        self.assertFalse(self.visit())

    def test_a_sitting_out_a_dead_or_an_endangered_member_stays(self):
        for name, value in (
            ("_standin_out", lambda: frozenset({"Elm"})),
            ("_traveller_is_dead", lambda name: True),
            ("_member_death_disc_refusals", lambda names, aim: {"Elm": "lava"}),
        ):
            with self.subTest(name), mock.patch.object(bridge, name, value):
                self.assertFalse(self.visit())
        self.assertEqual([], self.aims)

    def test_unread_visits_send_nobody(self):
        def broken(kind, strict=False):
            raise bridge.pymysql.err.MySQLError("gone")

        with mock.patch.object(bridge, "_memo_read", broken):
            self.assertFalse(self.visit())
        self.assertEqual([], self.aims)

    def test_an_aim_that_did_not_land_is_not_remembered(self):
        with mock.patch.object(bridge, "_aim_members_alone", lambda names, aim: 0):
            self.assertFalse(self.visit())
        self.assertEqual([], self.memos)


class ThePass(unittest.TestCase):
    def run_pass(self, individual=True, mid_run=False, held=False):
        calls = []

        async def go():
            lock = asyncio.Lock()
            if held:
                await lock.acquire()

            async def in_run(names):
                return mid_run

            client = SimpleNamespace(
                _mid_run=in_run, _town_errand_lock=lambda names: lock
            )
            with (
                mock.patch.multiple(
                    bridge,
                    _individual_family=lambda cohort: "Oak",
                    _names_of=lambda cohort: NAMES,
                    _family_leader=lambda cohort: "Oak",
                    _family_label=lambda cohort: "",
                    _family_class_visit=lambda *a: calls.append((a, lock.locked())),
                ),
                mock.patch.object(
                    bridge.individual, "enabled", lambda family: individual
                ),
            ):
                await bridge.Bridge._family_train_once(client)

        asyncio.run(go())
        return calls

    def test_it_asks_under_the_familys_town_lock(self):
        self.assertEqual([((NAMES, "Oak", ""), True)], self.run_pass())

    def test_a_linked_family_a_run_or_a_town_errand_is_left_alone(self):
        self.assertEqual([], self.run_pass(individual=False))
        self.assertEqual([], self.run_pass(mid_run=True))
        self.assertEqual([], self.run_pass(held=True))


if __name__ == "__main__":
    unittest.main()
