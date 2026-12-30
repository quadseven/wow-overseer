"""Ground the family died on twice is not a walk (wow-overseer#2457).

Synthetic fixtures: rows shaped like the death table's lava and under-world
fall rows. These tests pin what becomes an avoid disc, what does not, and that
a line over a disc is refused with a reason.
"""

import ast
import asyncio
import logging
import pathlib
import types
import unittest
from unittest import mock

import deathcells as dc
import guildjobs

ROOT = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = (ROOT / "bridge.py").read_text(encoding="utf-8")
NEXT_DEF = chr(10) + "def "


def row(x, y, z=128.0, liquid="magma", killer="self", fell=0.0, map_id=0):
    return {
        "map_id": map_id,
        "x": x,
        "y": y,
        "z": z,
        "killer_type": killer,
        "liquid_type": liquid,
        "yards_fallen": fell,
    }


# Coordinates shaped like recorded lava deaths, and a fall under the world.
LAVA = [row(-7812, -928), row(-7814, -928), row(-7816, -930), row(-7780, -910)]
FALLS = [
    row(-8216, -562, z=-511, liquid="none", fell=30),
    row(-8151, -625, z=-505, liquid="none", fell=60),
]
STORMWIND = {"map_id": 0, "x": -8800.0, "y": 600.0}
PLAGUELANDS = {"map_id": 0, "x": -6800.0, "y": -2450.0}


class WhatIsLethalGround(unittest.TestCase):
    def test_lava_and_slime_are_lethal_ground(self):
        self.assertEqual(dc.kind_of(row(1, 1, liquid="magma")), "lava")
        self.assertEqual(dc.kind_of(row(1, 1, liquid="slime")), "slime")

    def test_a_self_death_after_a_fall_is_lethal_ground(self):
        self.assertEqual(dc.kind_of(row(1, 1, z=-500, liquid="none", fell=30)), "fall")

    def test_drowning_is_not_lethal_ground(self):
        self.assertEqual(dc.kind_of(row(1, 1, liquid="water")), "")

    def test_a_creature_kill_is_not_lethal_ground(self):
        self.assertEqual(dc.kind_of(row(1, 1, liquid="none", killer="creature")), "")

    def test_an_unsampled_fall_is_not_a_fall(self):
        self.assertEqual(dc.kind_of(row(1, 1, liquid="none", fell=-1.0)), "")

    def test_a_row_with_no_position_is_nothing(self):
        self.assertEqual(dc.kind_of({"killer_type": "self"}), "")


class DiscsFromDeaths(unittest.TestCase):
    def test_four_lava_deaths_make_one_disc_over_them(self):
        discs = dc.discs(LAVA)
        self.assertEqual(len(discs), 1)
        disc = discs[0]
        self.assertEqual((disc.kind, disc.deaths, disc.map_id), ("lava", 4, 0))
        for r in LAVA:
            self.assertLessEqual(
                ((disc.x - r["x"]) ** 2 + (disc.y - r["y"]) ** 2) ** 0.5, disc.radius
            )

    def test_one_death_is_not_a_place(self):
        self.assertEqual(dc.discs([row(-7812, -928)]), [])

    def test_two_deaths_far_apart_are_not_a_place(self):
        self.assertEqual(dc.discs([row(-7812, -928), row(-6000, -2000)]), [])

    def test_deaths_on_two_maps_never_join(self):
        self.assertEqual(dc.discs([row(5, 5, map_id=0), row(5, 5, map_id=1)]), [])

    def test_two_separate_stretches_are_two_discs(self):
        far = [row(-7840, -1117), row(-7843, -1119)]
        self.assertEqual(len(dc.discs(LAVA + far)), 2)

    def test_the_disc_is_never_smaller_than_the_floor_or_larger_than_the_cap(self):
        tight = dc.discs([row(0, 0), row(0, 0)])[0]
        self.assertEqual(tight.radius, dc.MIN_RADIUS)
        chain = [row(i * 100.0, 0) for i in range(40)]
        self.assertEqual(dc.discs(chain)[0].radius, dc.MAX_RADIUS)

    def test_falls_make_a_disc_too(self):
        discs = dc.discs(FALLS)
        self.assertEqual([d.kind for d in discs], ["fall"])

    def test_nothing_in_nothing_out(self):
        self.assertEqual(dc.discs([]), [])
        self.assertEqual(dc.discs(None), [])


class AWalkOverADisc(unittest.TestCase):
    def setUp(self):
        self.discs = dc.discs(LAVA)

    def test_the_line_over_the_lava_is_caught(self):
        hit = dc.crossing(self.discs, STORMWIND, PLAGUELANDS)
        self.assertIsNotNone(hit)

    def test_a_line_that_misses_is_clear(self):
        north = {"map_id": 0, "x": -8800.0, "y": 2000.0}
        east = {"map_id": 0, "x": -5000.0, "y": 3000.0}
        self.assertIsNone(dc.crossing(self.discs, north, east))

    def test_another_map_is_never_crossed(self):
        there = {"map_id": 1, "x": -7812.0, "y": -928.0}
        self.assertIsNone(dc.crossing(self.discs, there, there))

    def test_a_walker_already_inside_is_not_pinned_there(self):
        inside = {"map_id": 0, "x": -7812.0, "y": -928.0}
        out = {"map_id": 0, "x": -7000.0, "y": 0.0}
        self.assertIsNone(dc.crossing(self.discs, inside, out))

    def test_a_goal_inside_is_caught(self):
        goal = {"map_id": 0, "x": -7814.0, "y": -929.0}
        self.assertIsNotNone(dc.crossing(self.discs, STORMWIND, goal))

    def test_a_point_that_cannot_be_read_is_not_a_refusal(self):
        self.assertIsNone(dc.crossing(self.discs, {}, PLAGUELANDS))
        self.assertIsNone(dc.crossing(self.discs, STORMWIND, None))


class RefusingAnAim(unittest.TestCase):
    def test_a_ground_aim_over_the_lava_says_why(self):
        discs = dc.discs(LAVA)
        why = dc.aim_refusal(discs, STORMWIND, "at:0:-6800.0,-2450.0,60.0")
        self.assertIn("4 lava deaths", why)

    def test_a_ground_aim_that_clears_is_not_refused(self):
        discs = dc.discs(LAVA)
        self.assertEqual(
            dc.aim_refusal(discs, STORMWIND, "at:0:-8700.0,700.0,96.0"), ""
        )

    def test_a_keyword_aim_with_no_known_spawn_is_not_judged(self):
        discs = dc.discs(LAVA)
        self.assertEqual(dc.aim_refusal(discs, STORMWIND, "vendor"), "")

    def test_no_discs_refuses_nothing(self):
        self.assertEqual(dc.aim_refusal([], STORMWIND, "at:0:-6800.0,-2450.0,60.0"), "")


# Two fall deaths on the floor of a city, landed at z -41 after dropping about
# 85 yards from the entrance ledge (so the ledge stood near z 44). The rows are
# shaped like the recorded Undercity pair that held a family's town errand.
LEDGE = [
    row(1595.0, 188.0, z=-41.4, liquid="none", fell=87.9),
    row(1551.0, 244.0, z=-41.4, liquid="none", fell=84.5),
]
CITY_FLOOR = {"map_id": 0, "x": 1306.0, "y": 356.0, "z": -67.0}
ON_THE_LEDGE = {"map_id": 0, "x": 1306.0, "y": 356.0, "z": 44.0}
VENDOR_PAST = {"map_id": 0, "x": 1800.0, "y": 100.0}


class AFallFromALedgeDoesNotCondemnTheFloor(unittest.TestCase):
    def setUp(self):
        self.discs = dc.discs(LEDGE)

    def test_the_disc_remembers_where_the_fall_began(self):
        self.assertEqual(len(self.discs), 1)
        self.assertAlmostEqual(self.discs[0].top_z, -41.4 + 84.5)

    def test_a_walker_on_the_floor_may_cross_the_ground_under_the_ledge(self):
        self.assertIsNotNone(dc.crossing(self.discs, ON_THE_LEDGE, VENDOR_PAST))
        self.assertIsNone(dc.crossing(self.discs, CITY_FLOOR, VENDOR_PAST))

    def test_a_walker_with_no_z_is_still_refused(self):
        bare = {k: v for k, v in CITY_FLOOR.items() if k != "z"}
        self.assertIsNotNone(dc.crossing(self.discs, bare, VENDOR_PAST))

    def test_lava_is_lethal_at_any_height(self):
        lava = dc.discs(LAVA)
        low = {"map_id": 0, "x": -8800.0, "y": 600.0, "z": -500.0}
        self.assertIsNotNone(dc.crossing(lava, low, PLAGUELANDS))

    def test_a_fall_row_with_no_landing_height_keeps_the_disc_for_a_low_walker(self):
        unsampled = []
        for x, y in ((1595.0, 188.0), (1551.0, 244.0)):
            r = row(x, y, liquid="none", fell=85.0)
            del r["z"]
            unsampled.append(r)
        discs = dc.discs(unsampled)
        self.assertEqual(len(discs), 1)
        self.assertIsNone(discs[0].top_z)
        self.assertIsNotNone(dc.crossing(discs, CITY_FLOOR, VENDOR_PAST))

    def test_a_standing_keyword_aim_from_the_floor_is_not_refused(self):
        why = dc.aim_refusal(self.discs, CITY_FLOOR, "vendor", spawn=VENDOR_PAST)
        self.assertEqual(why, "")
        why = dc.aim_refusal(self.discs, ON_THE_LEDGE, "vendor", spawn=VENDOR_PAST)
        self.assertIn("fall death", why)


# Six falls through the world on one map, recorded wow-dev 2026-11-16: landed at
# z -511 after 120 yards, so the drop began at z -391, hundreds of yards BELOW
# any ground a walker stands on. A town errand to the nearest banker was
# refused every cycle for them (the straight line to the city passed within
# the disc), so the bank routes of the item plan never became deposit rows.
UNDER_THE_WORLD = [
    row(-8400.0, 0.0, z=-511.5, liquid="none", fell=120.3),
    row(-8440.0, -85.0, z=-505.0, liquid="none", fell=118.0),
    row(-8500.0, -140.0, z=-510.0, liquid="none", fell=121.0),
]
HIGH_WALKER = {"map_id": 0, "x": -7545.0, "y": -1233.0, "z": 286.0}
CITY_BANKER = {"map_id": 0, "x": -8935.0, "y": 613.0, "z": 96.0}


class AFallIntoTheVoidDoesNotCondemnTheGroundAbove(unittest.TestCase):
    def setUp(self):
        self.discs = dc.discs(UNDER_THE_WORLD)

    def test_the_cluster_is_one_fall_disc_launched_below_the_world(self):
        self.assertEqual([(d.kind, d.deaths) for d in self.discs], [("fall", 3)])

    def test_a_walk_between_two_heights_far_above_the_launch_is_clear(self):
        self.assertIsNone(dc.crossing(self.discs, HIGH_WALKER, CITY_BANKER))
        self.assertEqual(
            dc.aim_refusal(self.discs, HIGH_WALKER, "banker", spawn=CITY_BANKER), ""
        )

    def test_a_walk_at_the_launch_height_is_still_refused(self):
        low = {"map_id": 0, "x": -7545.0, "y": -1233.0, "z": -390.0}
        goal = {"map_id": 0, "x": -8935.0, "y": 613.0, "z": -390.0}
        self.assertIsNotNone(dc.crossing(self.discs, low, goal))

    def test_one_end_near_the_launch_keeps_the_disc(self):
        low_goal = dict(CITY_BANKER, z=-380.0)
        self.assertIsNotNone(dc.crossing(self.discs, HIGH_WALKER, low_goal))

    def test_a_walk_with_no_heights_keeps_the_disc(self):
        flat = {"map_id": 0, "x": -7545.0, "y": -1233.0}
        goal = {"map_id": 0, "x": -8935.0, "y": 613.0}
        self.assertIsNotNone(dc.crossing(self.discs, flat, goal))


class AWalkerAtTheCounterIsNotRefused(unittest.TestCase):
    def test_a_goal_inside_a_disc_a_few_steps_off_is_no_crossing(self):
        discs = dc.discs(LAVA)
        near = {"map_id": 0, "x": -7790.0, "y": -915.0}
        goal = {"map_id": 0, "x": -7795.0, "y": -915.0}
        self.assertIsNotNone(dc.crossing(discs, STORMWIND, goal))
        self.assertIsNone(dc.crossing(discs, near, goal))

    def test_a_walker_already_inside_the_disc_is_never_refused_on_it(self):
        discs = dc.discs(LAVA)
        inside = {"map_id": 0, "x": -7812.0, "y": -928.0}
        self.assertIsNone(dc.crossing(discs, inside, PLAGUELANDS))

    def test_the_bridge_hands_the_walkers_height_to_the_check(self):
        self.assertIn("pos_x, pos_y, pos_z FROM overseer_snapshot", BRIDGE)
        self.assertGreaterEqual(BRIDGE.count('"z": row.get("pos_z")'), 2)


# The Great Forge shape: two lava deaths in one pool at z 373, a void fall 139
# yards off at z -528 (fell 270), and a city whose bank stands at z 504.
FORGE = [
    row(-4858.0, -973.0, z=373.7),
    row(-4858.0, -973.0, z=372.9),
]
VOID_FALL = row(-4739.0, -1058.0, z=-528.0, liquid="none", fell=270.7)
IF_WALKER = {"map_id": 0, "x": -4960.0, "y": -1100.0, "z": 502.0}
BANKER = {"map_id": 0, "x": -4896.0, "y": -1005.0, "z": 504.0}
IF_LAVA_WALKER = {"map_id": 0, "x": -4960.0, "y": -1100.0, "z": 380.0}


class LavaCondemnsTheLiquidNotTheCity(unittest.TestCase):
    def test_a_fall_does_not_join_a_lava_pool(self):
        discs = dc.discs(FORGE + [VOID_FALL])
        self.assertEqual([(d.kind, d.deaths) for d in discs], [("lava", 2)])
        self.assertEqual(discs[0].radius, dc.MIN_RADIUS)

    def test_a_city_walk_over_the_pool_is_clear(self):
        discs = dc.discs(FORGE + [VOID_FALL])
        self.assertIsNone(dc.crossing(discs, IF_WALKER, BANKER))
        self.assertEqual(dc.aim_refusal(discs, IF_WALKER, "banker", spawn=BANKER), "")

    def test_a_walk_down_at_the_liquid_is_still_refused(self):
        discs = dc.discs(FORGE)
        low_goal = {"map_id": 0, "x": -4858.0, "y": -973.0, "z": 374.0}
        self.assertIsNotNone(dc.crossing(discs, IF_WALKER, low_goal))
        self.assertIsNotNone(dc.crossing(discs, IF_LAVA_WALKER, BANKER))

    def test_an_unread_goal_height_keeps_the_disc(self):
        discs = dc.discs(FORGE)
        bare = {k: v for k, v in BANKER.items() if k != "z"}
        self.assertIsNotNone(dc.crossing(discs, IF_WALKER, bare))

    def test_a_lava_row_with_no_height_has_no_surface(self):
        bare = [row(-4858.0, -973.0), row(-4858.0, -973.0)]
        for r in bare:
            del r["z"]
        discs = dc.discs(bare)
        self.assertIsNone(discs[0].surface_z)
        self.assertIsNotNone(dc.crossing(discs, IF_WALKER, BANKER))

    def test_a_ground_aim_height_is_read_from_the_aim(self):
        discs = dc.discs(FORGE)
        self.assertEqual(
            dc.aim_refusal(discs, IF_WALKER, "at:0:-4896.0,-1005.0,504.0"), ""
        )
        self.assertIn("lava", dc.aim_refusal(discs, IF_WALKER, "at:0:-4896.0,-1005.0"))

    def test_the_spawn_lookup_reads_the_holders_height(self):
        self.assertIn("cr.position_z AS z FROM overseer_snapshot s", BRIDGE)

    def test_a_non_finite_aim_height_keeps_the_disc(self):
        discs = dc.discs(FORGE)
        for z in ("inf", "-inf", "nan", "1e999"):
            aim = "at:0:-4896.0,-1005.0,%s" % z
            self.assertIsNone(dc._aim_z(aim), z)
            self.assertIn("lava", dc.aim_refusal(discs, IF_WALKER, aim), z)

    def test_a_fall_beside_slime_keeps_its_own_ledge_rule(self):
        # The replacement for the old mixed-disc case: kinds no longer share a
        # disc, so the fall pair still gets #2773's floor exemption and the
        # slime stays refused at any walker height it is judged by.
        discs = dc.discs(LEDGE + [row(1570.0, 200.0, liquid="slime")] * 2)
        by_kind = {d.kind: d for d in discs}
        self.assertEqual(set(by_kind), {"fall", "slime"})
        self.assertIsNotNone(by_kind["fall"].top_z)
        self.assertIsNone(dc.crossing([by_kind["fall"]], CITY_FLOOR, VENDOR_PAST))
        self.assertIsNotNone(dc.crossing([by_kind["slime"]], CITY_FLOOR, VENDOR_PAST))


class PickingAQuest(unittest.TestCase):
    def setUp(self):
        self.discs = dc.discs(LAVA)
        self.ends = {
            9128: [{"map_id": 0, "x": -6800.0, "y": -2450.0}],
            60: [{"map_id": 0, "x": -8700.0, "y": 700.0}],
        }

    def test_a_quest_ending_past_the_lava_gives_way_to_the_next(self):
        picked, notes = dc.pick_quest(self.discs, STORMWIND, [9128, 60], self.ends)
        self.assertEqual(picked, 60)
        self.assertEqual(len(notes), 1)
        self.assertIn("9128", notes[0])

    def test_with_no_alternative_the_answer_is_nothing_and_says_why(self):
        picked, notes = dc.pick_quest(self.discs, STORMWIND, [9128], self.ends)
        self.assertEqual(picked, 0)
        self.assertTrue(notes)

    def test_a_quest_with_no_known_end_is_kept(self):
        picked, notes = dc.pick_quest(self.discs, STORMWIND, [777], {})
        self.assertEqual((picked, notes), (777, []))

    def test_the_nearest_end_on_the_map_is_the_one_judged(self):
        ends = {
            5: [
                {"map_id": 0, "x": -6800.0, "y": -2450.0},
                {"map_id": 0, "x": -8700.0, "y": 700.0},
            ]
        }
        picked, notes = dc.pick_quest(self.discs, STORMWIND, [5], ends)
        self.assertEqual((picked, notes), (5, []))

    def test_no_discs_keeps_the_first(self):
        self.assertEqual(
            dc.pick_quest([], STORMWIND, [9128, 60], self.ends), (9128, [])
        )


class PickingAQuestPastAHeavyDisc(unittest.TestCase):
    """The straight line misses a disc the real road runs through."""

    HOME = {"map_id": 0, "x": -8659.0, "y": 661.0}
    ENDS = {
        9128: [{"map_id": 0, "x": 2296.0, "y": -5341.0}],
        60: [{"map_id": 0, "x": -8700.0, "y": 700.0}],
    }

    def disc(self, x=-7888.5, y=-1259.1, deaths=158):
        return dc.Disc(0, x, y, 400.0, "fall/lava", deaths)

    def test_a_heavy_disc_beside_the_line_gives_way_to_the_next(self):
        self.assertIsNone(dc.crossing([self.disc()], self.HOME, self.ENDS[9128][0]))
        picked, notes = dc.pick_quest([self.disc()], self.HOME, [9128, 60], self.ENDS)
        self.assertEqual(picked, 60)
        self.assertEqual(len(notes), 1)
        self.assertIn("9128", notes[0])

    def test_a_light_disc_in_the_same_corridor_does_not_block(self):
        picked, notes = dc.pick_quest(
            [self.disc(deaths=3)], self.HOME, [9128, 60], self.ENDS
        )
        self.assertEqual((picked, notes), (9128, []))

    def test_a_heavy_disc_far_from_the_line_does_not_block(self):
        picked, notes = dc.pick_quest(
            [self.disc(x=-7888.5, y=4000.0)], self.HOME, [9128, 60], self.ENDS
        )
        self.assertEqual((picked, notes), (9128, []))

    def test_a_heavy_disc_on_another_map_does_not_block(self):
        far = dc.Disc(1, -7888.5, -1259.1, 400.0, "lava", 158)
        picked, notes = dc.pick_quest([far], self.HOME, [9128, 60], self.ENDS)
        self.assertEqual((picked, notes), (9128, []))

    def test_a_walker_standing_in_the_heavy_disc_may_leave(self):
        inside = {"map_id": 0, "x": -7888.0, "y": -1259.0}
        picked, notes = dc.pick_quest([self.disc()], inside, [9128, 60], self.ENDS)
        self.assertEqual(picked, 9128)


class ChoosingAQuestInsideADungeon(unittest.TestCase):
    """2026-12-22 14:32:49: the head stood in Blackrock Depths (map 230), no
    quest ends on that map, and quest 6023 was taken untested (#2584)."""

    INSIDE = {"map_id": 230, "pos_x": 458.0, "pos_y": 26.0}
    ENDS = {
        6023: [{"map_id": 0, "x": 2562.0, "y": -1816.0}],
        60: [{"map_id": 1, "x": 1600.0, "y": -4400.0}],
    }

    def choose(self, row, order=(6023, 60)):
        source = BRIDGE.split("def _pass_over_deadly_quests", 1)[1]
        source = "def _pass_over_deadly_quests" + source.split("\ndef ", 1)[0]
        disc = dc.Disc(0, -7606.0, -1049.0, 336.0, "fall/lava", 132)
        namespace = {
            "deathcells": dc,
            "guildjobs": guildjobs,
            "log": mock.Mock(),
            "_fetch_death_discs": lambda: [disc],
            "_fetch_positions": lambda names: {names[0]: row},
            "_fetch_quest_ends": lambda order: self.ENDS,
        }
        exec(compile(source, "bridge.py", "exec"), namespace)  # noqa: S102 - bridge.py's own source
        candidates = tuple(types.SimpleNamespace(id=q) for q in order)
        return namespace["_pass_over_deadly_quests"]("Grug", candidates, order[0])

    def test_the_walk_is_judged_from_the_dungeons_door(self):
        self.assertEqual(60, self.choose(self.INSIDE))

    def test_with_no_other_quest_nothing_is_chosen(self):
        self.assertEqual(0, self.choose(self.INSIDE, order=(6023,)))

    def test_a_dungeon_on_the_other_continent_blocks_nothing(self):
        # Dire Maul's door is on Kalimdor, so the disc is not on the way.
        inside = {"map_id": 429, "pos_x": 0.0, "pos_y": 0.0}
        self.assertEqual(6023, self.choose(inside))

    def test_a_head_in_the_open_is_judged_where_it_stands(self):
        row = {"map_id": 0, "pos_x": 2500.0, "pos_y": -1800.0}
        self.assertEqual(6023, self.choose(row))

    def test_a_map_with_no_known_door_is_left_as_it_is(self):
        here = {"map_id": 9999, "x": 1.0, "y": 2.0}
        self.assertEqual(here, dc.from_the_door(here, guildjobs.entrances()))


class TheBridgeUsesIt(unittest.TestCase):
    def test_the_town_slot_door_asks_before_writing_a_ground_aim(self):
        door = BRIDGE.split("async def _claim_town_slot", 1)[1].split(
            "def _cohort_town_slot", 1
        )[0]
        self.assertIn("_death_disc_refusal", door)
        self.assertLess(door.index("_death_disc_refusal"), door.index("taken = await"))

    def test_the_quest_choice_passes_over_a_walk_across_a_death_disc(self):
        choice = BRIDGE.split("def _choose_drive_quest", 1)[1].split("\ndef ", 1)[0]
        self.assertIn("_pass_over_deadly_quests", choice)
        helper = BRIDGE.split("def _pass_over_deadly_quests", 1)[1].split("\ndef ", 1)[
            0
        ]
        self.assertIn("deathcells.pick_quest", helper)

    def test_a_broken_read_fails_open_and_says_so(self):
        reader = BRIDGE.split("def _fetch_death_discs", 1)[1].split("\ndef ", 1)[0]
        self.assertIn("MySQLError", reader)
        self.assertIn("log.warning", reader)


class _Reached(Exception):
    """Raised by the stub the door calls once the death check has passed."""


def _door(refusal):
    """The real `_claim_town_slot`, run with stubs, returning (fn, calls)."""
    tree = ast.parse(BRIDGE)
    node = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "_claim_town_slot"
    )
    module = ast.Module(body=[node], type_ignores=[])
    calls = []

    async def to_thread(fn, *args):
        return fn(*args)

    def reached(_leader):
        raise _Reached

    ns = {
        "asyncio": types.SimpleNamespace(to_thread=to_thread),
        "log": logging.getLogger("test_deathcells"),
        "_head_now": lambda: "Lead",
        "_cohort_leader": lambda key: "Lead",
        "_current_travel_npc": reached,
        "_write_trade_errand": lambda *_a: calls.append("write"),
    }
    if refusal is not None:
        ns["_death_disc_refusal"] = lambda leader, aim: refusal
    me = types.SimpleNamespace(_cohort_town_slot=lambda cohort: None)
    exec(compile(ast.fix_missing_locations(module), "bridge", "exec"), ns)
    return ns["_claim_town_slot"], me, calls


class TheDoorRuns(unittest.TestCase):
    def test_the_helper_the_door_looks_up_is_a_module_level_function(self):
        top = {n.name for n in ast.parse(BRIDGE).body if isinstance(n, ast.FunctionDef)}
        self.assertIn("_death_disc_refusal", top)

    def go(self, refusal, aim):
        fn, me, calls = _door(refusal)
        try:
            return asyncio.run(fn(me, "gather", "Lead", aim)), calls
        except _Reached:
            return "reached", calls

    def test_a_refused_ground_aim_is_not_written(self):
        got, calls = self.go("crosses lava", "at:0:1.0,2.0,3.0")
        self.assertIs(got, False)
        self.assertEqual(calls, [])

    def test_a_clear_ground_aim_goes_on_to_the_slot(self):
        got, _calls = self.go("", "at:0:1.0,2.0,3.0")
        self.assertEqual(got, "reached")

    def test_a_keyword_aim_is_judged_like_a_ground_aim(self):
        got, calls = self.go("crosses lava", "vendor")
        self.assertIs(got, False)
        self.assertEqual(calls, [])


class KeywordAimsAreJudgedToo(unittest.TestCase):
    """A keyword aim (forge, vendor, trainer, banker, innkeeper...) names a
    role, not ground, and the worldserver walks to the nearest holder. The
    bridge looks that holder up, and the same line check judges the walk."""

    BEHIND_THE_LAVA = {"map_id": 0, "x": -6800.0, "y": -2450.0}
    ON_THE_SAME_SIDE = {"map_id": 0, "x": -8700.0, "y": 700.0}

    def setUp(self):
        self.discs = dc.discs(LAVA)

    def test_every_role_the_module_resolves_has_a_flag_but_the_dead_one(self):
        import travel

        missing = set(travel.ROLES) - set(dc.KEYWORD_FLAGS) - {"guild banker"}
        self.assertEqual(missing, set())

    def test_the_flags_are_the_worlds_npc_flags(self):
        self.assertEqual(dc.keyword_mask("vendor"), 128)
        self.assertEqual(dc.keyword_mask("bank"), 131072)  # an alias
        self.assertEqual(dc.keyword_mask("trainer"), 16)
        self.assertEqual(dc.keyword_mask("guild master"), 262144 | 524288)

    def test_a_ground_aim_a_node_aim_and_nonsense_have_no_mask(self):
        self.assertEqual(dc.keyword_mask("at:0:1,2,3"), 0)
        self.assertEqual(dc.keyword_mask("flight master:123"), 0)
        self.assertEqual(dc.keyword_mask("nowhere"), 0)
        self.assertEqual(dc.keyword_mask(""), 0)

    def test_a_vendor_past_the_lava_is_refused_and_says_so(self):
        why = dc.aim_refusal(
            self.discs, STORMWIND, "vendor", spawn=self.BEHIND_THE_LAVA
        )
        self.assertIn("vendor", why)
        self.assertIn("4 lava deaths", why)

    def test_a_vendor_on_the_same_side_is_clear(self):
        self.assertEqual(
            dc.aim_refusal(
                self.discs, STORMWIND, "vendor", spawn=self.ON_THE_SAME_SIDE
            ),
            "",
        )

    def test_a_trainer_banker_and_innkeeper_are_judged_alike(self):
        for aim in (
            "trainer",
            "banker",
            "innkeeper",
            "profession trainer",
            "auctioneer",
        ):
            with self.subTest(aim=aim):
                got = dc.aim_refusal(
                    self.discs, STORMWIND, aim, spawn=self.BEHIND_THE_LAVA
                )
                self.assertIn("died on", got)

    def test_a_member_is_judged_by_the_spawn_its_own_walk_ends_at(self):
        here = {
            "Og": {"map_id": 0, "x": -8200.0, "y": -700.0},
            "Ugga": {"map_id": 0, "x": -8700.0, "y": 700.0},
        }
        spawns = {
            "Og": {"map_id": 0, "x": -7400.0, "y": -1100.0},
            "Ugga": {"map_id": 0, "x": -8650.0, "y": 650.0},
        }
        refused = dc.member_aim_refusals(
            self.discs, here, ["Og", "Ugga"], "trainer", spawns=spawns
        )
        self.assertIn("Og", refused)
        self.assertNotIn("Ugga", refused)

    def test_the_bridge_looks_the_holder_up_for_a_keyword_aim(self):
        body = BRIDGE.split("def _death_disc_refusal", 1)[1].split(NEXT_DEF, 1)[0]
        self.assertIn("_nearest_keyword_spawn", body)
        members = BRIDGE.split("def _member_death_disc_refusals", 1)[1].split(
            NEXT_DEF, 1
        )[0]
        self.assertIn("_nearest_keyword_spawn", members)

    def test_the_door_no_longer_gates_the_check_on_a_ground_prefix(self):
        door = BRIDGE.split("async def _claim_town_slot", 1)[1].split(
            "def _cohort_town_slot", 1
        )[0]
        gate = door.split("refuse = globals().get", 1)[1].split("column =", 1)[0]
        self.assertNotIn('startswith("at:")', gate)

    def test_the_holder_read_fails_open_and_says_so(self):
        reader = BRIDGE.split("def _nearest_keyword_spawn", 1)[1].split(NEXT_DEF, 1)[0]
        self.assertIn("MySQLError", reader)
        self.assertIn("log.warning", reader)


if __name__ == "__main__":
    unittest.main()


class EveryMemberIsCheckedFromItsOwnPlace(unittest.TestCase):
    """Individual mode (wow-overseer#2395): a member walks from where it
    stands, not from where its leader stands."""

    AIM = "at:0:-7000,-1100,100"

    def test_each_member_is_judged_from_its_own_position(self):
        discs = dc.discs(LAVA)
        here = {
            "Og": {"map_id": 0, "x": -8200.0, "y": -700.0},  # line crosses the disc
            "Ugga": {"map_id": 0, "x": -6900.0, "y": -1000.0},  # a short walk past it
        }
        refused = dc.member_aim_refusals(
            discs, here, ["Og", "Ugga"], "at:0:-7400,-1100,100"
        )
        self.assertIn("Og", refused)
        self.assertNotIn("Ugga", refused)
        self.assertIn("died on", refused["Og"])

    def test_a_member_with_no_known_position_is_left_to_the_module(self):
        discs = dc.discs(LAVA)
        self.assertEqual(
            {}, dc.member_aim_refusals(discs, {}, ["Og"], "at:0:-7400,-1100,100")
        )

    def test_a_keyword_aim_with_no_known_spawn_is_not_refused(self):
        discs = dc.discs(LAVA)
        here = {"Og": {"map_id": 0, "x": -8200.0, "y": -700.0}}
        self.assertEqual({}, dc.member_aim_refusals(discs, here, ["Og"], "trainer"))

    def test_the_individual_train_aim_asks_the_member_check(self):
        text = (ROOT / "bridge.py").read_text(encoding="utf-8")
        start = text.index(
            "            plan = trainjob.plan(members, individual=alone)"
        )
        body = text[start : start + 2500]
        self.assertIn("_member_death_disc_refusals", body)
        self.assertLess(
            body.index("_member_death_disc_refusals"),
            body.index("trainjob.statements(plan)"),
        )


# A banker route is judged by the ground it ends on (wow-dev 2026-11-17): the
# Ironforge bank stands at z 504 over a lava pool whose deaths sit at z 373, and
# a family standing on lower ground (a Stormwind walker at z 101, a Badlands one
# at z 256) was refused the walk for a pool 130 yards under the counter.
STORMWIND_WALKER = {"map_id": 0, "x": -8664.0, "y": 521.0, "z": 101.0}
BADLANDS_WALKER = {"map_id": 0, "x": -6711.0, "y": -2216.0, "z": 256.0}
VAULT_AIM = "at:0:-4887.3,-977.4,503.9"


class AGoalStandingHighOverThePool(unittest.TestCase):
    def setUp(self):
        self.discs = dc.discs(FORGE)

    def test_a_walker_on_lower_ground_may_walk_to_a_counter_over_the_pool(self):
        for walker in (STORMWIND_WALKER, BADLANDS_WALKER):
            self.assertEqual(dc.aim_refusal(self.discs, walker, VAULT_AIM), "")
            self.assertEqual(
                dc.aim_refusal(self.discs, walker, "banker", spawn=BANKER), ""
            )

    def test_a_walker_standing_at_the_liquids_own_level_is_still_refused(self):
        for z in (364.0, 374.0, 383.0):
            walker = dict(STORMWIND_WALKER, z=z)
            self.assertIn("lava", dc.aim_refusal(self.discs, walker, VAULT_AIM), z)

    def test_a_walker_with_no_height_keeps_the_refusal(self):
        walker = {k: v for k, v in STORMWIND_WALKER.items() if k != "z"}
        self.assertIn("lava", dc.aim_refusal(self.discs, walker, VAULT_AIM))

    def test_a_goal_low_over_the_pool_is_still_refused(self):
        low = "at:0:-4887.3,-977.4,380.0"
        self.assertIn("lava", dc.aim_refusal(self.discs, STORMWIND_WALKER, low))

    def test_a_goal_with_no_height_is_still_refused(self):
        bare = "at:0:-4887.3,-977.4"
        self.assertIn("lava", dc.aim_refusal(self.discs, STORMWIND_WALKER, bare))

    def test_a_line_through_the_pool_to_a_goal_beyond_it_is_still_refused(self):
        # The goal is not in the disc: the line itself crosses it at a height
        # nobody has measured, so the refusal stands.
        beyond = {"map_id": 0, "x": -4600.0, "y": -750.0, "z": 504.0}
        start = {"map_id": 0, "x": -5100.0, "y": -1200.0, "z": 256.0}
        self.assertIsNotNone(dc.crossing(self.discs, start, beyond))

    def test_a_slime_pool_is_judged_the_same_way(self):
        slime = dc.discs([row(-4858.0, -973.0, z=373.0, liquid="slime")] * 2)
        self.assertEqual(dc.aim_refusal(slime, STORMWIND_WALKER, VAULT_AIM), "")
        self.assertNotEqual(
            dc.aim_refusal(slime, STORMWIND_WALKER, "at:0:-4887.3,-977.4,380.0"), ""
        )

    def test_a_fall_disc_is_not_cleared_by_it(self):
        falls = dc.discs([row(-4858.0, -973.0, z=373.0, liquid="none", fell=150.0)] * 2)
        self.assertEqual(falls[0].kind, "fall")
        self.assertIsNone(falls[0].surface_z)
        # a fall disc has no liquid surface, so only its own rules apply
        self.assertFalse(dc._goal_over_the_liquid(falls[0], STORMWIND_WALKER, BANKER))


# A walker that fell through the floor stands near z -505 under a lava field
# whose deaths sit at z 128. Its ground aim to a ledge inside the disc, 160
# yards over the liquid, was waved through as "a counter over the pool from
# lower ground" and the recovery walk went on to die again.
STEPPES_LAVA = [row(x, -1245.0, z=129.3) for x in range(-8165, -7500, 100)]
VOID_WALKER = {"map_id": 0, "x": -7600.0, "y": -876.0, "z": -505.0}
LEDGE_AIM = "at:0:-7524.7,-1228.4,287.2"


class AWalkerUnderTheWorldIsNotOnLowerGround(unittest.TestCase):
    def setUp(self):
        self.discs = dc.discs(STEPPES_LAVA)

    def test_a_walker_under_the_world_is_refused_a_ledge_inside_the_disc(self):
        self.assertIn("lava", dc.aim_refusal(self.discs, VOID_WALKER, LEDGE_AIM))

    def test_a_walker_on_lower_ground_still_may_walk_to_that_ledge(self):
        walker = dict(VOID_WALKER, z=0.0)
        self.assertEqual(dc.aim_refusal(self.discs, walker, LEDGE_AIM), "")

    def test_the_cut_is_the_distance_under_the_surface(self):
        surface = self.discs[0].surface_z
        near = dict(VOID_WALKER, z=surface - dc.UNDER_WORLD_YARDS + 1)
        far = dict(VOID_WALKER, z=surface - dc.UNDER_WORLD_YARDS)
        self.assertEqual(dc.aim_refusal(self.discs, near, LEDGE_AIM), "")
        self.assertIn("lava", dc.aim_refusal(self.discs, far, LEDGE_AIM))


class AKeywordHolderIsOneTheWalkersSideMayUse(unittest.TestCase):
    """The nearest banker is judged for the walker's own side: a Horde family in
    the Badlands was judged against the Ironforge bankers, the other side's
    capital, and refused for a pool under a city it would never be sent to."""

    def holder(self, race, rows):
        body = BRIDGE.split("def _nearest_keyword_spawn", 1)[1].split(NEXT_DEF, 1)[0]
        node = ast.parse("def _nearest_keyword_spawn" + body).body[0]
        calls = []

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params=()):
                calls.append((sql, params))
                self.last = sql

            def fetchone(self):
                if "FROM characters" in self.last:
                    return {"race": race} if race else None
                return rows[0] if rows else None

            def fetchall(self):
                return rows

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def cursor(self):
                return Cursor()

        import situation
        import towntrip

        ns = {
            "deathcells": dc,
            "situation": situation,
            "towntrip": towntrip,
            "_connect": Conn,
            "_KEYWORD_SPAWN_SQL": self.sql(),
            "_DETOUR_RACE_SQL": self.sql("_DETOUR_RACE_SQL"),
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=Exception)
            ),
            "log": logging.getLogger("t"),
        }
        exec(compile(ast.Module(body=[node], type_ignores=[]), "bridge", "exec"), ns)  # noqa: S102
        got = ns["_nearest_keyword_spawn"]("Zug", "banker")
        return got, calls

    def sql(self, name="_KEYWORD_SPAWN_SQL"):
        tree = ast.parse(BRIDGE)
        for n in tree.body:
            if isinstance(n, ast.Assign) and n.targets[0].id == name:
                scope = {"towntrip": __import__("towntrip")}
                return eval(compile(ast.Expression(n.value), "bridge", "eval"), scope)  # noqa: S307
        raise AssertionError(name)

    def test_the_query_skips_holders_that_attack_the_walkers_side(self):
        sql = self.sql()
        self.assertIn("factiontemplate_dbc", sql)
        self.assertIn("EnemyGroup", sql)
        self.assertIn("cr.position_z AS z FROM overseer_snapshot s", sql)

    def test_a_horde_walker_passes_the_horde_mask_to_the_query(self):
        import situation

        got, calls = self.holder(2, [{"map_id": 0, "x": 1.0, "y": 2.0, "z": 3.0}])
        self.assertEqual(got["x"], 1.0)
        sql, params = calls[-1]
        self.assertIn(situation.HORDE_MASK, params)
        self.assertIn(situation.PLAYER_MASK, params)

    def test_an_alliance_walker_passes_the_alliance_mask(self):
        import situation

        _, calls = self.holder(1, [{"map_id": 0, "x": 1.0, "y": 2.0, "z": 3.0}])
        self.assertIn(situation.ALLIANCE_MASK, calls[-1][1])

    def test_a_walker_whose_side_cannot_be_read_is_judged_as_before(self):
        got, calls = self.holder(None, [{"map_id": 0, "x": 1.0, "y": 2.0, "z": 3.0}])
        self.assertIsNotNone(got)
        self.assertEqual(calls[-1][1][-1], 0)
