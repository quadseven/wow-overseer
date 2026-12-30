"""A mage of an individual family walks to a rune seller itself (#2622).

The town errand buys class reagents at one stop, for the members that stand near
it. A family in individual mode (individual.py, #2395) does not travel together,
so its mage was never near: it now walks alone, as it does for its mail and its
bank (#2406). The real pass runs with every read stubbed; none touches a database.
"""

import asyncio
import copy
import os
import types
import unittest
from unittest import mock

from test_individual_town_passes import GRUG, LINKED, NAMES, _World, bridge

import classreagents
import guildrun
import towntrip
import townerrand

RUNES = (17031, 17032)
SPELLS = {3565: ((17031, 1),), 11419: ((17032, 1),), 23028: ((17020, 1),)}
SELLERS = [
    {
        "vendor": 7,
        "vendor_name": "Runa",
        "map_id": 1,
        "x": 2000.0,
        "y": 0.0,
        "z": 5.0,
        "entry": entry,
        "item_name": "item %d" % entry,
        "price": 1000,
        "buy_count": 1,
        "enemy_group": 0,
    }
    for entry in RUNES
]
PLACE = "at:1:2000.0,0.0,5.0"


def _stock(entry):
    return {
        "vendor": 7,
        "vendor_name": "Runa",
        "yards": 0.0,
        "entry": entry,
        "item_name": "item %d" % entry,
        "price": 1000,
        "buy_count": 1,
        "enemy_group": 0,
    }


class _Pass:
    def __init__(self, **kw):
        self.world = _World(**kw)
        self.this = self.world.bridge_self()
        self.x = dict.fromkeys(NAMES, 0.0)
        self.free = dict.fromkeys(NAMES, 20)
        self.carried = {}
        self.stocks = {}
        self.busy = set()
        self.combat = set()
        self.staging = ""
        self.deadly = {}
        self.sellers = SELLERS
        self.memos = {}
        self.crafting = set()
        self.errand = townerrand.State()
        self.bought = []

    def rows(self, names):
        return (
            {
                n: {
                    "name": n,
                    "map_id": 1,
                    "instance_id": 0,
                    "pos_x": self.x[n],
                    "pos_y": 0.0,
                    "pos_z": 5.0,
                    "race": 1,
                    "in_combat": int(n in self.combat),
                    "job": self.world.jobs[n],
                    "travel_npc": self.world.columns.get(n, ""),
                }
                for n in names
            },
            {},
            set(self.busy),
        )

    def buyers(self, names):
        og = classreagents.Buyer("Og", 1, 10**6, frozenset(SPELLS), dict(self.carried))
        ugga = classreagents.Buyer("Ugga", 1, 10**6, frozenset({23028}), {})
        return [m for m in (og, ugga) if m.name in names], SPELLS

    def keep(self, kind, name, walk, since, expires):
        self.memos[name] = (copy.deepcopy(walk), since)

    def insert(self, errand):
        self.bought.append((errand.member, errand.kind, errand.command))
        return len(self.bought)

    def tick(self, now, environ=GRUG):
        stubs = dict(
            self.world.common(),
            _TOWN_ERRANDS={tuple(sorted(NAMES)): self.errand},
            _pass_completed=lambda name: True,
            _solo_bank_rows=self.rows,
            _staging_phase=lambda leader: self.staging,
            _run_ordered_at=lambda leader, now: None,
            _active_guild_run_names=lambda: set(),
            _fetch_family_reagent_buyers=self.buyers,
            _fetch_free_slots=lambda names: dict(self.free),
            _fetch_rune_sellers=lambda map_id: list(self.sellers),
            _fetch_class_reagent_vendors=lambda here, entries, cap: [
                _stock(e) for e in sorted(entries)
            ],
            _fetch_positions=lambda names: {
                n: {"map_id": 1, "pos_x": self.x[n], "pos_y": 0.0, "pos_z": 5.0}
                for n in names
            },
            _fetch_town=lambda name: towntrip.Town(
                vendor=name in self.stocks,
                stocks=frozenset(self.stocks.get(name, ())),
            ),
            _member_death_disc_refusals=lambda names, aim: {
                n: why for n, why in self.deadly.items() if n in names
            },
            _memo_read=lambda kind, strict=False: copy.deepcopy(self.memos),
            _memo_upsert=self.keep,
            _memo_delete=lambda kind, name: self.memos.pop(name, None),
            _craft_window_open_for=lambda names: bool(self.crafting & set(names)),
            _TRADE_TURN_NO_TOWN={},
            _recent_town_keys=lambda minutes: set(),
            _insert_town_errand=self.insert,
        )
        with (
            mock.patch.dict(os.environ, environ),
            mock.patch.multiple(bridge, **stubs),
            mock.patch.object(
                bridge,
                "time",
                types.SimpleNamespace(
                    monotonic=lambda: float(now), time=lambda: float(now)
                ),
            ),
        ):
            asyncio.run(self.this._rune_walks_once())
        return self.world.columns.get("Og", "")


class TheMageWalksAlone(unittest.TestCase):
    def test_far_away_it_walks_to_the_sellers_place(self):
        p = _Pass()
        self.assertEqual(PLACE, p.tick(1000))
        self.assertEqual([(["Og"], PLACE)], p.world.member_aims)

    def test_close_by_the_seller_is_named_so_that_the_mage_is_held_there(self):
        p = _Pass()
        p.tick(1000)
        p.x["Og"] = 1900.0
        self.assertEqual("7", p.tick(1030))

    def test_at_the_seller_it_buys_runes_once_with_its_own_gold(self):
        p = _Pass()
        p.tick(1000)
        p.x["Og"], p.stocks["Og"] = 2000.0, (*RUNES, 17020)
        p.tick(1030)
        self.assertIn(("Og", "buy", "entry:17032 count:5 max:5000"), p.bought)
        self.assertEqual({"Og"}, {b[0] for b in p.bought})
        n = len(p.bought)
        p.tick(1060)
        self.assertEqual(n, len(p.bought))

    def test_a_walk_that_does_not_arrive_ends_and_rests(self):
        p = _Pass()
        p.tick(1000)
        over = 1000 + classreagents.OWN_WALK_SECONDS
        self.assertEqual(PLACE, p.tick(over - 1))
        self.assertEqual("", p.tick(over))
        self.assertEqual("", p.tick(over + classreagents.OWN_WALK_REST_SECONDS - 60))
        self.assertEqual(PLACE, p.tick(over + classreagents.OWN_WALK_REST_SECONDS + 1))

    def test_a_seller_it_did_not_reach_is_asked_last(self):
        p = _Pass()
        p.sellers = SELLERS + [dict(r, vendor=8, x=3000.0) for r in SELLERS]
        self.assertEqual(PLACE, p.tick(1000))
        over = 1000 + classreagents.OWN_WALK_SECONDS
        p.tick(over)
        later = over + classreagents.OWN_WALK_REST_SECONDS
        self.assertEqual("at:1:3000.0,0.0,5.0", p.tick(later))

    def test_a_restart_forgets_no_walk(self):
        p = _Pass()
        p.tick(1000)
        p.this = p.world.bridge_self()
        self.assertEqual("", p.tick(1000 + classreagents.OWN_WALK_SECONDS))

    def test_a_walk_that_cannot_be_recorded_is_not_started(self):
        p = _Pass()
        p.keep = lambda *a: None
        self.assertEqual("", p.tick(1000))
        self.assertEqual([], p.world.member_aims)

    def test_its_walk_ends_before_the_sweep_takes_it_for_a_leftover(self):
        self.assertLess(
            classreagents.OWN_WALK_SECONDS, bridge.townslot.STALE_AIM_SECONDS
        )

    def test_both_its_aims_can_be_given_back(self):
        self.assertTrue(bridge._is_economy_aim(PLACE))
        self.assertTrue(bridge._is_economy_aim("7"))


class WhoDoesNotWalk(unittest.TestCase):
    def assertStays(self, p, **kw):
        self.assertEqual("", p.tick(1000, **kw))
        self.assertEqual([], p.world.member_aims)

    def test_a_mage_with_its_runes_stays(self):
        p = _Pass()
        p.carried = dict.fromkeys(RUNES, 5)
        self.assertStays(p)

    def test_no_free_slot_over_the_reserve_no_walk(self):
        p = _Pass()
        p.free["Og"] = guildrun.BAG_ROOM_FREE_SLOTS
        self.assertStays(p)

    def test_a_linked_family_a_run_and_a_queue_keep_it(self):
        for kw in ({"jobs": LINKED}, {"in_run": True}, {"queue_owns": True}):
            with self.subTest(**kw):
                self.assertStays(_Pass(**kw))

    def test_a_family_the_setting_does_not_name_keeps_it(self):
        self.assertStays(_Pass(), environ={"FAMILY_INDIVIDUAL": ""})

    def test_a_raid_seat_a_door_phase_a_fight_and_an_errand_keep_it(self):
        cases = {
            "seat": lambda p: p.busy.add("Og"),
            "door": lambda p: setattr(p, "staging", "door"),
            "fight": lambda p: p.combat.add("Og"),
            "errand": lambda p: setattr(
                p, "errand", townerrand.start(0.0, {"map_id": 1, "x": 0, "y": 0}, "x")
            ),
        }
        for name, change in cases.items():
            with self.subTest(name):
                p = _Pass()
                change(p)
                self.assertStays(p)

    def test_another_errand_in_its_column_is_not_touched(self):
        p = _Pass()
        p.world.columns["Og"] = "vendor"
        self.assertEqual("vendor", p.tick(1000))
        self.assertEqual([], p.world.released)

    def test_a_road_that_kills_and_a_seller_too_far_are_refused(self):
        p = _Pass()
        p.deadly["Og"] = "a lava death on the road"
        self.assertStays(p)
        p = _Pass()
        p.sellers = [dict(r, x=classreagents.OWN_WALK_YARDS + 1.0) for r in SELLERS]
        self.assertStays(p)

    def test_a_seller_on_an_island_across_the_water_is_passed_over(self):
        # Darnassus stands on the same map as the mainland, off its shore.
        p = _Pass()
        p.x["Og"] = 6400.0
        p.sellers = [dict(r, x=10171.0, y=2580.0) for r in SELLERS]
        self.assertStays(p)

    def test_a_crafter_in_its_craft_window_stays(self):
        p = _Pass()
        p.crafting = {"Og"}
        self.assertStays(p)

    def test_the_other_sides_seller_is_passed_over(self):
        p = _Pass()
        # Alliance races are group 2; EnemyGroup 2 fights them.
        p.sellers = [dict(r, enemy_group=2) for r in SELLERS]
        self.assertStays(p)


class AWalkUnderWayIsGivenBack(unittest.TestCase):
    def test_when_the_family_acts_together_again(self):
        for change in (
            lambda p: p.world.jobs.update(LINKED),
            lambda p: setattr(p.world, "in_run", True),
            lambda p: setattr(p, "staging", "door"),
            lambda p: p.busy.add("Ugga"),
            lambda p: setattr(
                p, "errand", townerrand.start(0.0, {"map_id": 1, "x": 0, "y": 0}, "x")
            ),
        ):
            p = _Pass()
            self.assertEqual(PLACE, p.tick(1000))
            change(p)
            self.assertEqual("", p.tick(1030))

    def test_one_that_has_bought_rests_as_after_any_purchase(self):
        p = _Pass()
        p.tick(1000)
        p.x["Og"], p.stocks["Og"] = 2000.0, (*RUNES, 17020)
        p.tick(1030)
        p.world.in_run = True
        p.tick(1060)
        p.world.in_run, p.x["Og"], p.stocks = False, 0.0, {}
        rest = classreagents.OWN_WALK_REST_SECONDS
        self.assertEqual("", p.tick(1060 + rest - 1))
        self.assertEqual(PLACE, p.tick(1060 + rest))

    def test_one_that_has_not_bought_rests_for_a_short_time(self):
        p = _Pass()
        p.tick(1000)
        p.world.in_run = True
        p.tick(1030)
        p.world.in_run = False
        rest = classreagents.OWN_WALK_SHORT_REST_SECONDS
        self.assertEqual("", p.tick(1030 + rest - 1))
        self.assertEqual(PLACE, p.tick(1030 + rest))

    def test_a_record_of_the_version_before_rests_as_it_did(self):
        p = _Pass()
        p.memos["Og"] = ({"ended": 1000, "missed": 0}, 1000)
        rest = classreagents.OWN_WALK_REST_SECONDS
        self.assertEqual("", p.tick(1000 + rest - 1))
        self.assertEqual(PLACE, p.tick(1000 + rest))

    def test_a_fight_on_the_way_does_not_end_it(self):
        p = _Pass()
        p.tick(1000)
        p.combat.add("Og")
        self.assertEqual(PLACE, p.tick(1030))

    def test_only_its_own_text_is_given_back(self):
        p = _Pass()
        p.tick(1000)
        p.world.columns["Og"] = "banker"
        p.world.in_run = True
        self.assertEqual("banker", p.tick(1030))


if __name__ == "__main__":
    unittest.main()
