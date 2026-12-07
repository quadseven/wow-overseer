"""A kill-drop farm order (`farm:<entry>` for cloth or leather a creature drops).

`farmjob.decide` is pure, so most of this drives it with hand-built reads. The
last classes read bridge.py and places.py to pin the wiring: the survey SQL,
the one travel-aim writer, and the zone of a creature spawn.
"""

import dataclasses
import pathlib
import re
import unittest

import farmjob
import places
from gatheraim import Spawn

ROOT = pathlib.Path(__file__).resolve().parent.parent
BRIDGE = (ROOT / "bridge.py").read_text(encoding="utf-8")

SILK = 4306
FAMILY = ("Grug", "Ugga", "Grog", "Bork", "Og")


def creature(x, y, level=50, zone=33, chance=10.0, map_id=0):
    return farmjob.Creature(
        map_id=map_id,
        zone_id=zone,
        x=float(x),
        y=float(y),
        z=0.0,
        lock_id=0,
        name="Defias Pirate",
        level=level,
        chance=chance,
    )


def node(x, y):
    return Spawn(map_id=0, zone_id=33, x=float(x), y=float(y), z=0.0, lock_id=441)


def order():
    return farmjob.Order(job="farm:%d" % SILK, item=SILK, name="Silk Cloth")


def reads(**kw):
    base = dict(
        skills={name: {} for name in FAMILY},
        levels={name: 60 for name in FAMILY},
        leader_at={"map_id": 0, "zone_id": 1, "pos_x": 0.0, "pos_y": 0.0},
        spawns=(),
        creatures=(creature(1000, 0),),
        zone_levels={33: 55},
        free_slots={name: 20 for name in FAMILY},
        now=60.0,
    )
    base.update(kw)
    return farmjob.Reads(**base)


class ACreatureDropIsAField(unittest.TestCase):
    def test_a_cloth_entry_resolves_to_a_creature_spawn_in_the_band(self):
        step = farmjob.decide(order(), reads())
        self.assertEqual(farmjob.WALK, step.action)
        self.assertIsInstance(step.spawn, farmjob.Creature)
        self.assertEqual(33, step.zone_id)

    def test_it_never_resolves_to_a_node(self):
        step = farmjob.decide(order(), reads(creatures=(creature(2000, 0),), spawns=()))
        self.assertEqual(0, step.spawn.lock_id)

    def test_a_drop_with_nodes_still_walks_to_the_nodes(self):
        step = farmjob.decide(
            order(),
            reads(
                spawns=(node(500, 0),),
                skills={**{n: {} for n in FAMILY}, "Ugga": {"herbalism": 240}},
            ),
        )
        self.assertNotIsInstance(step.spawn, farmjob.Creature)

    def test_the_nearest_safe_creature_field_wins(self):
        step = farmjob.decide(
            order(),
            reads(
                creatures=(creature(3000, 0, zone=44), creature(1000, 0, zone=33)),
                zone_levels={33: 55, 44: 55},
            ),
        )
        self.assertEqual(33, step.zone_id)

    def test_linen_and_wool_lower_kill_band_floor_while_higher_tiers_keep_it(self):
        levels = {"Grug": 60}
        for item, mob_level in ((2589, 12), (2592, 22)):
            self.assertEqual((1, 63), farmjob.kill_band(levels, item))
            ok, refused = farmjob.usable_kills(
                farmjob.Order(job="farm:%d" % item, item=item, name="cloth"),
                (creature(1000, 0, level=mob_level),),
                levels,
            )
            self.assertEqual("", refused)
            self.assertEqual(1, len(ok))
        below = 60 - farmjob.KILL_LEVELS_BELOW - 1
        for item in (4306, 4338, 14047):
            self.assertEqual((30, 63), farmjob.kill_band(levels, item))
            ok, refused = farmjob.usable_kills(
                farmjob.Order(job="farm:%d" % item, item=item, name="cloth"),
                (creature(1000, 0, level=below),),
                levels,
            )
            self.assertEqual([], ok)
            self.assertTrue(refused)


class LeatherIsASkinningDropNotACreatureLootRow(unittest.TestCase):
    """Light Leather and Ruined Leather Scraps come off a skinned beast (#2502).

    Read on the dev realm 2026-11-17: Bork held 0 Light Leather against 3 per
    cast and Zork 0 Ruined Leather Scraps, and the loop sent the family to
    mine. Both drop only from `skinning_loot_template` (31 and 13 rows, 93 and
    100 percent) off beasts of level 2 to 20.
    """

    LIGHT, SCRAPS, MEDIUM, HEAVY = 2318, 2934, 2319, 4234

    def test_leather_entries_are_skinning_drops(self):
        self.assertEqual(
            {self.LIGHT, self.SCRAPS, self.MEDIUM, self.HEAVY}, farmjob.SKIN_DROPS
        )
        self.assertFalse(farmjob.SKIN_DROPS & {SILK, 4338, 2589, 2592})

    def test_the_low_leathers_lower_the_floor_like_linen_and_wool(self):
        levels = {"Grug": 60}
        for item in (self.LIGHT, self.SCRAPS):
            self.assertEqual((1, 63), farmjob.kill_band(levels, item))
        for item in (self.MEDIUM, self.HEAVY):
            self.assertEqual((30, 63), farmjob.kill_band(levels, item))

    def test_a_low_beast_is_a_field_for_light_leather_not_for_medium(self):
        levels = {"Grug": 60}
        for item, want in ((self.LIGHT, 1), (self.MEDIUM, 0)):
            ok, _why = farmjob.usable_kills(
                farmjob.Order(job="farm:%d" % item, item=item, name="leather"),
                (creature(1000, 0, level=8),),
                levels,
            )
            self.assertEqual(want, len(ok))

    def test_the_skin_survey_reads_skinning_loot_not_creature_loot(self):
        sql = re.search(r"_FARM_ITEM_SKIN_SQL = \((.*?)\n\)", BRIDGE, re.S)
        self.assertIsNotNone(sql)
        text = sql.group(1)
        self.assertIn("skinning_loot_template", text)
        self.assertNotIn("creature_loot_template", text)
        self.assertIn("ct.skinloot", text)
        # not a beast skinned with herbalism or mining (flags 0x100, 0x200)
        self.assertIn("type_flags & 768", text)
        self.assertIn("LIMIT", text)
        self.assertIn("ORDER BY", text)

    def test_the_creature_read_picks_the_skin_survey_for_a_leather_entry(self):
        body = BRIDGE.split("def _farm_item_creatures(", 1)[1][:3000]
        self.assertIn("farmjob.SKIN_DROPS", body)
        self.assertIn("_FARM_ITEM_SKIN_SQL", body)

    def test_the_loop_farms_leather_it_is_short_of(self):
        import profloop

        self.assertTrue(farmjob.SKIN_DROPS <= profloop.KILL_DROP_ENTRIES)


class TheLevelBandIsTheWeakestMembers(unittest.TestCase):
    def test_a_creature_above_the_ceiling_is_never_chosen(self):
        step = farmjob.decide(order(), reads(creatures=(creature(1000, 0, level=70),)))
        self.assertEqual(farmjob.END, step.action)
        self.assertIn("level", step.line)

    def test_the_weakest_member_sets_the_ceiling(self):
        levels = {name: 60 for name in FAMILY}
        levels["Og"] = 40
        weak = reads(levels=levels, creatures=(creature(1000, 0, level=50),))
        self.assertEqual(farmjob.END, farmjob.decide(order(), weak).action)
        ok = reads(
            levels=levels,
            creatures=(creature(1000, 0, level=43),),
            zone_levels={33: 43},
        )
        self.assertEqual(farmjob.WALK, farmjob.decide(order(), ok).action)

    def test_a_creature_far_below_the_family_is_left_out(self):
        low = farmjob.KILL_LEVELS_BELOW + 1
        step = farmjob.decide(
            order(), reads(creatures=(creature(1000, 0, level=60 - low),))
        )
        self.assertEqual(farmjob.END, step.action)

    def test_an_unread_level_fails_closed(self):
        step = farmjob.decide(order(), reads(levels={}))
        self.assertEqual(farmjob.END, step.action)

    def test_a_zone_the_family_died_in_twice_is_struck_off(self):
        step = farmjob.decide(order(), reads(deaths=((33, 0), (33, 0))))
        self.assertEqual(farmjob.END, step.action)

    def test_full_bags_still_go_to_town(self):
        step = farmjob.decide(order(), reads(free_slots={name: 0 for name in FAMILY}))
        self.assertEqual(farmjob.TOWN, step.action)


class TheSurveyIsTheWorldsOwnLootTable(unittest.TestCase):
    SQL = re.search(r"_FARM_ITEM_CREATURE_SQL = \((.*?)\n\)", BRIDGE, re.S)

    def test_the_sql_exists_and_joins_the_loot_table_to_the_spawns(self):
        self.assertIsNotNone(self.SQL)
        text = self.SQL.group(1)
        for part in (
            "creature_loot_template",
            "creature_template",
            "acore_world.creature",
        ):
            self.assertIn(part, text)
        self.assertIn("Reference = 0", text)

    def test_the_sql_also_reads_one_hop_of_reference_loot(self):
        text = self.SQL.group(1)
        self.assertIn("reference_loot_template", text)
        self.assertIn("lt.Reference > 0 AND rt.Item = %s", text)
        self.assertIn("lt.Reference = 0 AND lt.Item = %s", text)
        # Two item marks now: the direct row and the reference row.
        call = BRIDGE.split("def _farm_item_creatures(", 1)[1][:2500]
        self.assertIn("(int(item), int(item), farmjob.KILL_MIN_CHANCE", call)

    def test_the_read_is_bounded_and_near_the_leader(self):
        text = self.SQL.group(1)
        self.assertIn("LIMIT", text)
        self.assertIn("ORDER BY", text)

    def test_the_reads_fall_back_to_creatures_only_when_there_are_no_nodes(self):
        body = BRIDGE.split("def _farm_reads(", 1)[1].split("\ndef ", 1)[0]
        self.assertIn("_farm_item_creatures", body)
        self.assertIn("creatures", body)

    def test_the_walk_still_goes_through_the_one_aim_writer(self):
        self.assertEqual(1, BRIDGE.count('state["aim"], state["walking"] = aim, spawn'))
        self.assertNotIn(
            "travel_npc = ", BRIDGE.split("def _farm_item_creatures(", 1)[1][:2500]
        )


class ACreatureSpawnHasAZone(unittest.TestCase):
    def test_a_point_inside_a_zone_rectangle_names_its_area(self):
        self.assertGreater(places.zone_id_at(0, 500.0, 0.0), 0)

    def test_the_id_agrees_with_the_zone_the_name_says(self):
        # On the Duskwood and Deadwind Pass border `zone_at` says Duskwood.
        self.assertEqual("Duskwood", places.zone_at(0, -10265.2, -1237.26))
        self.assertEqual(10, places.zone_id_at(0, -10265.2, -1237.26))

    def test_a_point_off_the_map_names_none(self):
        self.assertEqual(0, places.zone_id_at(0, 1e9, 1e9))

    def test_an_unknown_map_names_none(self):
        self.assertEqual(0, places.zone_id_at(99999, 0.0, 0.0))


class SkinningIsACreatureFieldNotANodeField(unittest.TestCase):
    """`farm:skinning` (#2416): the corpse-field slice of the farm job.

    A skinner's field is beasts its skinning can take, never gathering
    nodes: the node survey is rejected for this order outright.
    """

    def skin_order(self):
        return farmjob.Order(
            job="farm:skinning", skill="skinning", name="skinning skill"
        )

    def skinner(self, value=16):
        skills = {name: {} for name in FAMILY}
        skills["Bork"] = {"skinning": value}
        return skills

    def test_a_beast_inside_the_skin_cap_is_the_field(self):
        # Skinning 16 caps at creature level 11 (guildjobs.skinnable_level).
        step = farmjob.decide(
            self.skin_order(),
            reads(
                skills=self.skinner(16),
                creatures=(creature(1000, 0, level=10), creature(2000, 0, level=40)),
                spawns=(node(500, 0),),
            ),
        )
        self.assertEqual(farmjob.WALK, step.action)
        self.assertIsInstance(step.spawn, farmjob.Creature)
        self.assertEqual(10, step.spawn.level)

    def test_no_beast_inside_the_cap_ends_with_the_cap_named(self):
        step = farmjob.decide(
            self.skin_order(),
            reads(skills=self.skinner(16), creatures=(creature(1000, 0, level=40),)),
        )
        self.assertEqual(farmjob.END, step.action)
        self.assertIn("level 11", step.line)

    def test_nobody_with_skinning_ends_naming_the_trade(self):
        step = farmjob.decide(
            self.skin_order(),
            reads(
                skills={name: {} for name in FAMILY},
                creatures=(creature(1000, 0, level=10),),
            ),
        )
        self.assertEqual(farmjob.END, step.action)
        self.assertIn("nobody in the family has skinning", step.line)

    def test_the_node_survey_is_never_used(self):
        step = farmjob.decide(
            self.skin_order(),
            reads(skills=self.skinner(16), creatures=(), spawns=(node(500, 0),)),
        )
        self.assertEqual(farmjob.END, step.action)
        self.assertNotIn("node", step.line)

    def test_the_skin_action_is_bounded_by_the_farm_time_box(self):
        # The bounded action: one farm order, one time box between renewals,
        # exactly as for a node trade; the module's grind does the skinning
        # at the field the walk reaches.
        order = dataclasses.replace(self.skin_order(), time_box=600)
        step = farmjob.decide(
            order,
            reads(
                skills=self.skinner(16),
                creatures=(creature(1000, 0, level=10),),
                now=601.0,
            ),
        )
        self.assertEqual(farmjob.END, step.action)
        self.assertIn("10-minute time box", step.line)

    def test_the_skin_cap_matches_the_modules_cap(self):
        # farmjob.skin_cap mirrors guildjobs.skinnable_level (the module's
        # own skinning cap); pin the two formulas to each other so the
        # planner's bound cannot drift from what the world allows skinning.
        import guildjobs

        for value in (1, 16, 75, 99, 100, 150, 225, 300):
            self.assertEqual(
                guildjobs.skinnable_level(value), farmjob.skin_cap(value), value
            )

    def test_advances_until_the_skinning_cap(self):
        self.assertTrue(farmjob.advances("farm:skinning", {"skinning": 16}))
        self.assertTrue(farmjob.advances("farm:skinning", {"skinning": 299}))
        self.assertFalse(farmjob.advances("farm:skinning", {"skinning": 300}))
        self.assertFalse(farmjob.advances("farm:skinning", {"skinning": 0}))
        self.assertFalse(farmjob.advances("farm:skinning", {}))


if __name__ == "__main__":
    unittest.main()
