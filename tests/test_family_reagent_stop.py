"""The family's town errand makes one stop for class reagents (#2622).

The guild jobs buy a member's class reagents, and they leave the family out, so
no family member was ever ordered one. A running errand that has bought its gear
and sold its junk now stops once more, at the seller near the hub that serves
the most members. Nobody is given anything: each buys with its own gold.
"""

import asyncio
import dataclasses
import types
import unittest
from unittest import mock

import classreagents
import guildrun
import townerrand
import towntrip
from test_class_reagents import _load_bridge

RUNE_OF_TELEPORTATION, RUNE_OF_PORTALS, POWDER = 17031, 17032, 17020
TELEPORT, PORTAL, BRILLIANCE = 3561, 10059, 23028
SPELLS = {
    TELEPORT: ((RUNE_OF_TELEPORTATION, 1),),
    PORTAL: ((RUNE_OF_PORTALS, 1),),
    BRILLIANCE: ((POWDER, 1),),
}
HUMAN = 1
# FactionTemplate EnemyGroup: 2 is the Alliance's enemy, 4 the Horde's.
ALLIANCE_FOE, ALLIANCE_FRIEND = 2, 4


def _buyer(name="Mage", known=tuple(SPELLS), money=1_000_000, carried=None, race=HUMAN):
    return classreagents.Buyer(name, race, money, frozenset(known), dict(carried or {}))


def _rows(vendor, yards, entries, enemy_group=ALLIANCE_FRIEND):
    return [
        {
            "vendor": vendor,
            "vendor_name": "Seller %d" % vendor,
            "map_id": 0,
            "yards": yards,
            "entry": e,
            "item_name": "Item %d" % e,
            "price": 1000,
            "buy_count": 1,
            "enemy_group": enemy_group,
        }
        for e in entries
    ]


ALL = (POWDER, RUNE_OF_TELEPORTATION, RUNE_OF_PORTALS)


class TheStopIsChosen(unittest.TestCase):
    def stop(self, members, rows, rooms=None):
        rooms = {m.name: 10 for m in members} if rooms is None else rooms
        return classreagents.errand_stop(members, SPELLS, rows, rooms=rooms)

    def test_a_mage_without_runes_is_bought_all_three(self):
        stop = self.stop([_buyer()], _rows(7, 54.0, ALL))
        self.assertEqual(7, stop.vendor)
        self.assertEqual(set(ALL), {b.entry for b in stop.buys["Mage"]})

    def test_a_stocked_family_makes_no_stop(self):
        full = dict.fromkeys(ALL, classreagents.TARGET_STOCK)
        stop = self.stop([_buyer(carried=full)], _rows(7, 54.0, ALL))
        self.assertEqual((0, {}), (stop.vendor, stop.buys))

    def test_the_seller_that_serves_more_members_beats_the_nearer_one(self):
        members = [_buyer("A"), _buyer("B", known=(BRILLIANCE,))]
        rows = _rows(7, 20.0, (RUNE_OF_PORTALS,)) + _rows(8, 90.0, ALL)
        self.assertEqual(8, self.stop(members, rows).vendor)

    def test_of_two_equal_sellers_the_nearer_one_wins(self):
        rows = _rows(8, 90.0, ALL) + _rows(7, 20.0, ALL)
        self.assertEqual(7, self.stop([_buyer()], rows).vendor)

    def test_the_other_sides_seller_is_no_stop(self):
        hostile = _rows(7, 20.0, ALL, enemy_group=ALLIANCE_FOE)
        self.assertEqual(0, self.stop([_buyer()], hostile).vendor)

    def test_with_one_slot_the_rune_of_portals_comes_before_powder(self):
        stop = self.stop([_buyer()], _rows(7, 54.0, ALL), rooms={"Mage": 1})
        self.assertEqual([RUNE_OF_PORTALS], [b.entry for b in stop.buys["Mage"]])

    def test_with_money_for_one_kind_the_rune_of_portals_comes_first(self):
        stop = self.stop([_buyer(money=5000)], _rows(7, 54.0, ALL))
        self.assertEqual([RUNE_OF_PORTALS], [b.entry for b in stop.buys["Mage"]])

    def test_no_room_and_no_money_buy_nothing(self):
        rows = _rows(7, 54.0, ALL)
        self.assertEqual(0, self.stop([_buyer()], rows, rooms={"Mage": 0}).vendor)
        self.assertEqual(0, self.stop([_buyer(money=10)], rows).vendor)

    def test_a_member_whose_bags_were_not_read_buys_nothing(self):
        self.assertEqual(0, self.stop([_buyer()], _rows(7, 54.0, ALL), rooms={}).vendor)


class TheGuildJobsBuyRunesFirstToo(unittest.TestCase):
    def plan(self, **over):
        import guildjobs

        base = dict(
            name="Mage",
            guild="Cave",
            role=guildjobs.RAIDER,
            level=60,
            class_id=8,
            race=HUMAN,
            online=True,
            map_id=0,
            x=0.0,
            y=0.0,
            zone_id=1519,
            money=1_000_000,
            eligible=True,
            food=20,
            drink=20,
            free_slots=10,
            skills_read=True,
            known=frozenset(SPELLS),
        )
        base.update(over)
        member = guildjobs.Member(**base)
        buys, _why = classreagents.plan(
            member, SPELLS, _rows(7, 54.0, ALL), room=member.free_slots
        )
        return [b.entry for b in buys]

    def test_one_free_slot_goes_to_the_rune_of_portals(self):
        self.assertEqual([RUNE_OF_PORTALS], self.plan(free_slots=1))

    def test_with_room_nothing_is_left_out(self):
        self.assertEqual(sorted(ALL), sorted(self.plan()))


class TheErrandMakesTheStop(unittest.TestCase):
    NAMES = ("Lead", "Mage")

    @classmethod
    def setUpClass(cls):
        cls.bridge = _load_bridge()

    def setUp(self):
        self.client = object.__new__(self.bridge.Bridge)
        self.written, self.aims = [], []
        self.standing, self.x = {}, {}
        self.free = {"Lead": 20, "Mage": 20}
        self.marks = {}

        async def aim(leader, where, cohort):
            self.aims.append(where)
            return True

        self.client._town_errand_aim = aim
        self.members = [_buyer()]
        patches = {
            "_fetch_family_reagent_buyers": lambda names: (
                [m for m in self.members if m.name in names],
                SPELLS,
            ),
            "_fetch_class_reagent_vendors": self._vendors,
            "_fetch_positions": lambda names: {
                n: {"map_id": 0, "pos_x": self.x.get(n, -8815.0), "pos_y": 653.0}
                for n in names
            },
            "_fetch_free_slots": lambda names: dict(self.free),
            "_fetch_town": lambda name: towntrip.Town(
                vendor=name in self.standing,
                stocks=frozenset(self.standing.get(name, ())),
            ),
            "_recent_town_keys": lambda minutes: set(),
            "_insert_town_errand": self._insert,
        }
        for name, value in patches.items():
            patch = mock.patch.object(self.bridge, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def _vendors(self, here, entries, cap):
        self.asked = (here.map_id, here.x, here.y, cap)
        return _rows(7, 54.0, [e for e in ALL if e in entries])

    def _insert(self, errand):
        self.written.append((errand.member, errand.kind, errand.command))
        return len(self.written)

    def tick(self, now):
        state = types.SimpleNamespace(
            hub={"map_id": 0, "x": -8815.0, "y": 653.0}, phase_since=0.0
        )
        return asyncio.run(
            self.client._town_errand_reagents(
                state,
                list(self.NAMES),
                "Lead",
                {n: {} for n in self.NAMES},
                None,
                now,
                self.marks,
            )
        )

    def test_the_family_walks_to_the_seller_and_the_mage_buys_there(self):
        self.assertFalse(self.tick(0.0))
        self.assertEqual(["7"], self.aims)
        self.assertEqual([], self.written, "nobody stands at the seller yet")
        self.standing = {"Lead": ALL, "Mage": ALL}
        self.assertFalse(self.tick(30.0), "the rows are not served yet")
        self.assertEqual({"Mage"}, {w[0] for w in self.written})
        self.assertIn(("Mage", "buy", "entry:17032 count:5 max:5000"), self.written)
        self.assertFalse(self.tick(50.0))
        self.assertTrue(self.tick(30.0 + self.bridge.TOWN_ERRAND_SETTLE_SECONDS))
        self.assertEqual(3, len(self.written), "each reagent is ordered once")

    def test_a_member_that_comes_later_is_served_when_it_stands_there(self):
        self.tick(0.0)
        self.standing = {"Lead": ALL}
        self.assertFalse(self.tick(30.0))
        self.assertEqual([], self.written)
        # Longer than the settle time: the leader alone does not end the step.
        self.assertFalse(self.tick(30.0 + 2 * self.bridge.TOWN_ERRAND_SETTLE_SECONDS))
        self.standing["Mage"] = ALL
        self.assertFalse(self.tick(200.0))
        self.assertEqual(3, len(self.written))
        self.assertTrue(self.tick(200.0 + self.bridge.TOWN_ERRAND_SETTLE_SECONDS))

    def test_a_buyer_that_never_comes_is_named_when_the_time_is_over(self):
        self.tick(0.0)
        self.standing = {"Lead": ALL}
        self.assertFalse(self.tick(30.0))
        with self.assertLogs(self.bridge.log, "INFO") as said:
            self.assertFalse(self.tick(301.0))
        self.assertIn("Mage did not reach", said.output[0])
        self.assertEqual([], self.written)

    def test_nobody_waits_for_a_buyer_that_is_far_away(self):
        reach = self.bridge.TOWN_ERRAND_VENDOR_YARDS
        self.x["Mage"] = -8815.0 + reach + 1.0
        self.assertTrue(self.tick(0.0))
        self.assertEqual([], self.aims)
        self.marks.clear()
        self.x["Mage"] = -8815.0 + reach
        self.assertFalse(self.tick(0.0))

    def test_another_vendor_on_the_way_is_not_the_seller(self):
        self.tick(0.0)
        self.standing = {"Lead": (6256,), "Mage": (6256,)}
        self.tick(30.0)
        self.assertEqual([], self.written)

    def test_the_search_starts_at_the_hub_and_keeps_the_errands_reach(self):
        self.tick(0.0)
        self.assertEqual(
            (0, -8815.0, 653.0, self.bridge.TOWN_ERRAND_VENDOR_YARDS), self.asked
        )

    def test_a_stocked_family_walks_nowhere_and_the_step_is_over(self):
        self.members = [_buyer(carried=dict.fromkeys(ALL, 5))]
        self.assertTrue(self.tick(0.0))
        self.assertEqual([], self.aims)

    def test_a_stocked_member_of_a_short_family_is_ordered_nothing(self):
        self.members.append(_buyer("Lead", carried=dict.fromkeys(ALL, 5)))
        self.standing = {"Lead": ALL, "Mage": ALL}
        self.tick(0.0)
        self.assertEqual({"Mage"}, {w[0] for w in self.written})

    def test_rows_that_could_not_be_written_do_not_hold_the_errand(self):
        self.standing = {"Lead": ALL, "Mage": ALL}
        with mock.patch.object(self.bridge, "_insert_town_errand", lambda errand: 0):
            self.assertFalse(self.tick(0.0))
            self.assertTrue(self.tick(self.bridge.TOWN_ERRAND_SETTLE_SECONDS))

    def test_a_seller_never_reached_ends_with_the_steps_own_window(self):
        state = dataclasses.replace(
            townerrand.start(0.0, {"map_id": 0, "x": -8815.0, "y": 653.0}, "gear"),
            phase=townerrand.STEPS,
            step=townerrand.STEP_ORDER.index(townerrand.REAGENTS),
        )
        window = townerrand.STEP_SECONDS[townerrand.REAGENTS]
        self.assertFalse(self.tick(window - 1.0))
        for now, step in ((window - 1.0, state.step), (window + 1.0, state.step + 1)):
            after, _line = townerrand.advance(state, now, step_done=False)
            self.assertEqual((townerrand.STEPS, step), (after.phase, after.step))

    def test_a_purchase_leaves_the_slots_a_run_needs(self):
        # Three new stacks would leave one slot too few; two fit.
        self.free["Mage"] = guildrun.BAG_ROOM_FREE_SLOTS + 2
        self.standing = {"Lead": ALL, "Mage": ALL}
        self.tick(0.0)
        self.assertEqual(
            ["entry:17032 count:5 max:5000", "entry:17031 count:5 max:5000"],
            [w[2] for w in self.written],
        )
        self.free["Mage"], self.marks, self.written = (
            guildrun.BAG_ROOM_FREE_SLOTS,
            {},
            [],
        )
        self.assertTrue(self.tick(0.0))
        self.assertEqual([], self.written)


class TheReagentsHaveTheirOwnStep(unittest.TestCase):
    """Gear vendors that spend the whole vendor step leave the reagents their time."""

    def test_every_order_buys_reagents_after_it_made_room(self):
        for order in (
            townerrand.STEP_ORDER,
            townerrand.ROOM_STEP_ORDER,
            townerrand.BANK_ROOM_STEP_ORDER,
            townerrand.AUCTION_ROOM_STEP_ORDER,
        ):
            with self.subTest(order=order):
                self.assertEqual(1, order.count("reagents"))
                self.assertLess(order.index("vendor"), order.index("reagents"))
                self.assertLess(order.index("bank"), order.index("reagents"))

    def test_a_vendor_step_out_of_time_still_leads_to_the_reagents(self):
        state = dataclasses.replace(
            townerrand.start(0.0, {"map_id": 0, "x": -8815.0, "y": 653.0}, "gear"),
            phase=townerrand.STEPS,
            step=townerrand.STEP_ORDER.index("vendor"),
        )
        state, _ = townerrand.advance(state, 481.0, step_done=False)
        state, _ = townerrand.advance(state, 482.0, step_done=True)
        self.assertEqual("reagents", state.current_step)
        state, _ = townerrand.advance(state, 780.0, step_done=False)
        self.assertEqual("reagents", state.current_step, "it has 300 s of its own")

    def _run_step(self, step):
        bridge = _load_bridge()
        client = object.__new__(bridge.Bridge)
        calls = []

        def runner(name):
            async def run(*a):
                calls.append(name)
                return True

            return run

        client._town_errand_vendor = runner("vendor")
        client._town_errand_reagents = runner("reagents")
        state = types.SimpleNamespace(current_step=step, hub={})
        with mock.patch.dict(bridge._TOWN_ERRAND_MARKS, {}, clear=True):
            done = asyncio.run(
                client._town_errand_step(state, ["Lead"], "Lead", {}, None, 0.0)
            )
        return done, calls

    def test_each_step_runs_its_own_walk_only(self):
        self.assertEqual((True, ["vendor"]), self._run_step("vendor"))
        self.assertEqual((True, ["reagents"]), self._run_step("reagents"))


if __name__ == "__main__":
    unittest.main()
