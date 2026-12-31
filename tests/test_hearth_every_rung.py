"""No rung and no writer asks a hearth of a member bound where it stands (#4431).

The module refuses a hearthstone cast within 40 yards of the bind: "home is
where the character already stands". The stood-still hearth read that distance
before it asked, and no other rung did: the death loop's hearth, the hearth
after a failed vendor walk, the island's hearth and the strand hearth each
wrote the refused row, and in the pass the row took the member's step from the
rung below it. Now every rung of the guild jobs plan builds the step in one
place (guildjobs.stone_step) and each writer of the row reads the distance
(bridge._hearth_goes_nowhere), so a new pass cannot miss it.

The positions and members are invented.
"""

import ast
import dataclasses
import pathlib
import unittest
from unittest import mock

import guildjobs
import hearthcast
import situation
import standstill
import strandhearth
from test_death_loop_hearth_retry import loop_of, looper
from test_guildsocial_bridge import bridge
from test_strandhearth import LEADER, able

ROOT = pathlib.Path(__file__).resolve().parents[1]
STILL = standstill.SEAT_STILL_MINUTES


def bound(yards, **over):
    """The death loop's own test member, bound `yards` from where it stands."""
    m = looper()
    return guildjobs.replace(
        m, home_map=m.map_id, home_x=m.x + yards, home_y=m.y, **over
    )


def failed_gear_walk(m):
    return guildjobs.recent_from_rows(
        [
            {
                "id": 1,
                "target_name": m.name,
                "command": "walk-to-vendor item:2534 max:20000",
                "source": guildjobs.source_for("gear-walk", m.name),
                "status": "error",
                "age": 5,
                "result": '{"outcome":"refused","reason":"no ground"}',
            }
        ]
    )


def by_the_death_loop(m):
    # Its home reads as another zone, as a bind just over a zone's line does.
    with mock.patch.object(guildjobs, "home_in_loop_zone", return_value=False):
        return guildjobs.death_loop_hearth(m, loop_of(), ())


def by_the_failed_gear_walk(m):
    return guildjobs._gear_first(m, None, failed_gear_walk(m), 1500.0)[0]


def by_the_island(m):
    with mock.patch.object(guildjobs, "_home_off_island", return_value=True):
        return guildjobs.island_hearth_step(m, ())


def by_the_banker(m):
    return guildjobs._banker_home_step(m, (), 1500.0)


def by_the_stand(m):
    return guildjobs.stood_still_step(m, STILL, ())


def by_the_sale_vendor_fallback(m):
    refused = guildjobs.recent_from_rows(
        [
            {
                "id": 1,
                "target_name": m.name,
                "command": "walk-to-vendor any max:20000",
                "source": guildjobs.source_for("sell-walk", m.name),
                "status": "error",
                "age": 5,
                "result": (
                    '{"outcome":"refused","reason":"%s"}'
                    % guildjobs.VENDOR_OTHER_SIDE_REFUSAL
                ),
            }
        ]
    )
    step = guildjobs.guildcorps.Step(m.name, "sell", 1, "sell")
    return guildjobs._sale_vendor_fallback(m, "sell", step, refused, 1500.0)


def by_the_dead_crossing(m):
    died = guildjobs.Recent(
        name=m.name,
        action=guildjobs.guildlevel.CROSS_ACTION,
        age_minutes=25,
        status="error",
        refusal=guildjobs.classquest.CROSS_DIED_REFUSAL,
        reason=guildjobs.classquest.CROSS_DIED_REFUSAL,
        retryable=False,
        dest=1,
    )
    choice = guildjobs.guildlevel.Choice(cross_to=1)
    with mock.patch.object(guildjobs, "_home_zone", return_value=1637):
        return guildjobs.level_cross_step(m, choice, "outgrown", (died,))[0]


def by_the_dead_class_crossing(m):
    died = guildjobs.Recent(
        name=m.name,
        action=guildjobs.classquest.CROSS_ACTION,
        age_minutes=25,
        status="error",
        refusal=guildjobs.classquest.CROSS_DIED_REFUSAL,
        reason=guildjobs.classquest.CROSS_DIED_REFUSAL,
        retryable=False,
        dest=1,
    )
    move = guildjobs.classquest.Move(
        kind=guildjobs.classquest.CROSS,
        quest=1498,
        to_map=1,
        said="cross to Kalimdor",
    )
    with mock.patch.object(guildjobs, "_home_zone", return_value=1637):
        return guildjobs._cross_step(m, move, (died,))[0]


def by_blackrock_idle(m):
    # Shift m to the eastern edge of the Blackrock crater so bound(41.0) lands
    # outside the crater (>40y away -> hearth) while bound(23.0) stays within
    # 40y of its bind (stone_step returns None).
    shifted = dataclasses.replace(
        m,
        map_id=guildjobs.BLACKROCK_CRATER_MAP,
        x=-7130.0,
        y=-1080.0,
        home_map=guildjobs.BLACKROCK_CRATER_MAP,
        home_x=-7130.0 + (m.home_x - m.x),
        home_y=-1080.0,
    )
    return guildjobs.blackrock_idle_step(shifted, idle_minutes=6.0)


def by_the_potion_leave(m):
    return guildjobs.potion_leave_step(guildjobs.replace(m, potion_leave=True))


def by_the_way_out(m):
    # At the cap, twice dead in a day where it stands, its home in an open zone.
    capped = dataclasses.replace(m, level=guildjobs.guildlevel.LEVEL_CAP)
    deaths = {int(capped.zone_id): 2}
    with mock.patch.object(guildjobs, "_home_zone", return_value=1637):
        return guildjobs.way_out(capped, (), deaths, (), None, 1500.0)


RUNGS = {
    "death_loop_hearth": by_the_death_loop,
    "hearth_step": by_the_failed_gear_walk,
    "_banker_home_step": by_the_banker,
    "island_hearth_step": by_the_island,
    "stood_still_step": by_the_stand,
    "_sale_vendor_fallback": by_the_sale_vendor_fallback,
    "level_cross_step": by_the_dead_crossing,
    "_cross_step": by_the_dead_class_crossing,
    "blackrock_idle_step": by_blackrock_idle,
    "potion_leave_step": by_the_potion_leave,
    "way_out": by_the_way_out,
}


class EveryRungOfThePlan(unittest.TestCase):
    def test_a_member_past_forty_yards_from_its_bind_hearths(self):
        for name, ask in RUNGS.items():
            with self.subTest(rung=name):
                step = ask(bound(41.0))
                self.assertEqual(
                    [(r.kind, r.command) for r in step.rows], [("hearth", "use")]
                )

    def test_a_member_at_its_bind_does_not(self):
        for name, ask in RUNGS.items():
            with self.subTest(rung=name):
                self.assertIsNone(ask(bound(23.0)))

    def test_this_walk_names_every_function_that_builds_the_step(self):
        """A new rung that uses the stone has to be added to RUNGS."""
        tree = ast.parse((ROOT / "guildjobs.py").read_text(encoding="utf-8"))
        callers = {
            f.name
            for f in tree.body
            if isinstance(f, ast.FunctionDef)
            for n in ast.walk(f)
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "stone_step"
        }
        self.assertEqual(callers, set(RUNGS) - {"_banker_home_step"})
        builders = {
            f.name
            for f in tree.body
            if isinstance(f, ast.FunctionDef)
            for n in ast.walk(f)
            if isinstance(n, ast.Call)
            and [getattr(a, "value", None) for a in n.args[:2]] == ["hearth", "use"]
        }
        # _stone_home ends a trip across the sea: the row is used on the other
        # continent, never at the bind (test_classwindow_crossing, _glade).
        self.assertEqual(builders, {"stone_step", "_stone_home"})
        askers = {
            f.name
            for f in tree.body
            if isinstance(f, ast.FunctionDef)
            for n in ast.walk(f)
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_stone_home"
        }
        self.assertEqual(askers, {"_way_back", "_family_cross_step"})


class EachRungsFallback(unittest.TestCase):
    def test_the_failed_gear_walk_waits_out_its_cooldown(self):
        m = bound(23.0)
        step, doing, why = guildjobs._gear_first(m, None, failed_gear_walk(m), 1500.0)
        self.assertEqual((step, doing), (None, ""))
        self.assertIn("its last gear walk is cooling down", why)

    def test_the_death_loop_says_why_it_has_no_hearth(self):
        with mock.patch.object(guildjobs, "home_in_loop_zone", return_value=False):
            why = guildjobs._death_loop_reason(bound(23.0), loop_of(), None, ())
        self.assertEqual(why, "hearthstone bound where it stands")


class TheStrandHearth(unittest.TestCase):
    def at(self, yards):
        here = able().at
        bind = situation.Point(0, here["pos_x"] + yards, here["pos_y"], 0.0)
        return able(bind=bind)

    def test_a_member_at_its_bind_is_named_and_not_hearthed(self):
        self.assertEqual(
            strandhearth.why_not(self.at(23.0), LEADER, 1180.0), hearthcast.AT_ITS_BIND
        )

    def test_a_member_past_forty_yards_from_it_is(self):
        self.assertEqual(strandhearth.why_not(self.at(41.0), LEADER, 1180.0), "")


class Cursor:
    """A cursor over one snapshot row and its bind that keeps every insert."""

    lastrowid = 7

    def __init__(self, ends, inserts):
        self.ends, self.inserts = ends, inserts

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        if sql.startswith("INSERT INTO overseer_command"):
            self.inserts.append(params)

    def fetchone(self):
        return self.ends

    def fetchall(self):
        return []


def ends(dx=0.0, dz=0.0):
    return {
        "map_id": 0,
        "pos_x": 100.0 + dx,
        "pos_y": 50.0,
        "pos_z": 10.0 + dz,
        "home_map": 0,
        "home_x": 100.0,
        "home_y": 50.0,
        "home_z": 10.0,
    }


WRITERS = {
    "_insert_hearth": lambda: bridge._insert_hearth("Boundwell", "a-pass"),
    "_insert_corps_row": lambda: bridge._insert_corps_row(
        "Boundwell",
        guildjobs.guildcorps.Row("hearth", "use", "", "guildjobs:hearth:Boundwell"),
    ),
    "_insert_crafter_row": lambda: bridge._insert_crafter_row(
        "Boundwell", "use", "hearth", "guildtrain-hearth:Boundwell"
    ),
}


class EveryWriterOfTheRow(unittest.TestCase):
    def written(self, write, row):
        inserts = []
        with (
            mock.patch.object(bridge, "_connect", lambda: Cursor(row, inserts)),
            mock.patch.object(bridge, "_held_as_follower", return_value=False),
        ):
            row_id = write()
        self.assertEqual(bool(row_id), bool(inserts))
        return len(inserts)

    def test_no_row_for_a_member_at_its_bind(self):
        for name, write in WRITERS.items():
            with self.subTest(writer=name):
                self.assertEqual(self.written(write, ends(dx=23.0)), 0)

    def test_a_row_past_forty_yards_or_under_the_ground_below_it(self):
        for name, write in WRITERS.items():
            with self.subTest(writer=name):
                self.assertEqual(self.written(write, ends(dx=41.0)), 1)
                self.assertEqual(self.written(write, ends(dz=-60.0)), 1)

    def test_a_member_not_read_is_left_to_the_module(self):
        for name, write in WRITERS.items():
            with self.subTest(writer=name):
                self.assertEqual(self.written(write, None), 1)

    def test_a_failed_read_is_logged_and_writes_the_row(self):
        inserts = []

        class Unread(Cursor):
            def execute(self, sql, params=()):
                if "character_homebind" in sql:
                    raise bridge.pymysql.err.MySQLError("gone")
                super().execute(sql, params)

        with (
            mock.patch.object(bridge, "_connect", lambda: Unread(None, inserts)),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            bridge._insert_hearth("Boundwell", "a-pass")
        self.assertEqual(len(inserts), 1)

    def test_the_knights_recall_is_not_the_stone(self):
        row = guildjobs.guildcorps.Row("hearth", "recall", "", "guildjobs:hearth:K")
        self.assertEqual(
            self.written(lambda: bridge._insert_corps_row("K", row), ends()), 1
        )


if __name__ == "__main__":
    unittest.main()
