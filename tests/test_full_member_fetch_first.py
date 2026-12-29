"""The leader goes back for its full members before a sale or a letter (#2117).

The family's run waits for bag room and every member at the bag floor stands
far from the leader. A walk to a vendor or a mailbox serves only who stands
there, so it makes no room, and it takes the leader from the fetch.
"""

import asyncio
import unittest

import claims
import craft_supply
import guildjobs
import strandhearth as sh
import townerrand
from test_errand_recall_loop import FUNCTIONS, World, _load

NAMES = ["Bork", "Grug", "Og"]
MAILBOX = "at:0:-5603.6,-513.8,401.6"


def at(yards, map_id=0):
    return {
        "map_id": map_id,
        "instance_id": 0,
        "pos_x": yards,
        "pos_y": 0,
        "pos_z": 0,
    }


class Cursor:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    cursor = __enter__

    def execute(self, _sql, args):
        self.led_by = args[0]

    def fetchall(self):
        return [{"name": name} for name in NAMES if self.led_by == "Grug"]


class TheDoor(unittest.TestCase):
    """The one door every town errand goes through, loaded from bridge.py."""

    def setUp(self):
        self.world = World()
        self.world.positions["Grug"] = at(0)
        self.free = {"Bork": 1, "Grug": 20, "Og": 20}
        self.places = {"Bork": at(4000), "Grug": at(0), "Og": at(30)}
        self.waiting = True
        self.ns = self.world.namespace()
        self.ns.update(
            _head_now=lambda: "Grug",
            _connect=Cursor,
            _fetch_free_slots=lambda names: dict(self.free),
            _fetch_positions=lambda names: {
                n: p for n, p in self.places.items() if n in names
            },
            _campaign_waiting=lambda names: self.waiting,
            guildjobs=guildjobs,
            strandhearth=sh,
            townerrand=townerrand,
            _FAMILY_LED_BY_SQL="",
        )
        _load(["_at_floor"], self.ns, optional=["_full_members_away"])
        self.adapter = self.world.adapter()

    def ask(self, claimant="mail", aim=MAILBOX, **over):
        """Whether the walk was taken, from an empty column and a fresh ledger."""
        got = asyncio.run(
            self.ns["_claim_town_slot"](self.adapter, claimant, "Grug", aim, **over)
        )
        self.world.aims.pop("Grug", None)
        self.adapter._claims = claims.Claims()
        self.world.slot.holder = None
        return got

    def held_lines(self):
        return [line for line in self.world.logs if "#2117" in str(line[0])]

    def test_every_full_member_away_holds_the_walks_to_a_counter(self):
        for claimant, aim in (
            ("auction", "auctioneer"),
            ("craft_supply", "12958"),
            ("economy", "vendor"),
            ("mail", MAILBOX),
            ("clearance", MAILBOX),
        ):
            with self.subTest(claimant):
                self.assertFalse(self.ask(claimant, aim, urgent=True))
        self.assertEqual(self.world.writes, [])
        self.assertEqual(len(self.held_lines()), 1, "said once")
        self.assertIn("Bork", self.held_lines()[0])

    def test_one_full_member_near_lets_them_go(self):
        self.free["Og"] = 0
        self.assertTrue(self.ask())
        self.assertEqual(self.world.writes, [("Grug", MAILBOX)])

    def test_a_full_leader_goes_to_the_counter(self):
        self.free["Grug"] = 2
        self.assertTrue(self.ask("economy", "vendor"))

    def test_another_walk_is_not_held(self):
        self.assertTrue(self.ask("guild bank"))

    def test_a_family_with_no_run_waiting_is_not_held(self):
        self.waiting = False
        self.assertTrue(self.ask())

    def test_nobody_full_is_not_held(self):
        self.free["Bork"] = 9
        self.assertTrue(self.ask())

    def test_a_missing_reading_changes_nothing(self):
        for name, change in (
            ("the member's place", lambda: self.places.pop("Bork")),
            ("the leader's place", lambda: self.places.pop("Grug")),
            ("the member's bags", lambda: self.free.pop("Bork")),
        ):
            with self.subTest(name):
                self.setUp()
                change()
                self.assertTrue(self.ask())

    def test_the_members_own_walk_is_not_held(self):
        self.world.positions["Bork"] = at(4000)
        got = asyncio.run(
            self.ns["_claim_town_slot"](
                self.adapter, "economy", "Bork", "vendor", traveller="Bork"
            )
        )
        self.assertTrue(got)
        self.assertEqual(self.world.writes, [("Bork", "vendor")])

    def test_a_walk_asked_for_a_member_who_does_not_lead_is_never_written(self):
        """The hold measures from the head, and the slot aims nobody else: with
        no `traveller=` it refuses such a walk, held or not."""
        self.world.positions["Bork"] = at(4000)
        for waiting in (True, False):
            with self.subTest(waiting=waiting):
                self.waiting = waiting
                got = asyncio.run(
                    self.ns["_claim_town_slot"](
                        self.adapter, "craft_supply", "Bork", "12958"
                    )
                )
                self.assertFalse(got)
        self.assertEqual(self.world.writes, [])
        self.assertIn("who is not the leader", str(self.world.logs[-1]))

    def test_past_the_limit_the_leader_walks_again(self):
        start = self.world.clock[0]
        self.assertFalse(self.ask())
        self.world.clock[0] = start + sh.FETCH_FIRST_SECONDS - 1
        self.assertFalse(self.ask())
        self.world.clock[0] = start + sh.FETCH_FIRST_SECONDS
        self.assertTrue(self.ask())
        self.world.clock[0] += 600
        self.assertTrue(self.ask("economy", "vendor"), "and is not held again")

    def test_a_member_back_in_reach_ends_the_hold_and_its_clock(self):
        start = self.world.clock[0]
        self.assertFalse(self.ask())
        self.places["Bork"] = at(100)
        self.assertTrue(self.ask())
        self.places["Bork"] = at(4000)
        self.world.clock[0] = start + sh.FETCH_FIRST_SECONDS
        self.assertFalse(self.ask(), "a new hold has its own hour")


class TheSupplyTrip(unittest.TestCase):
    """The supply pass asks the door for `trip.traveller` and names no
    `traveller=`: it is the head on every way out of supply_trip."""

    def test_its_traveller_is_the_head_whatever_it_finds(self):
        need = craft_supply.Need("Bork", 3371, "Empty Vial")
        sells = {3371: [craft_supply.VendorSpawn(12958, "A vendor", yards=300.0)]}
        for name, needs, spawns, maps, target in (
            ("nothing needed", [], {}, {}, ""),
            ("nobody sells it", [need], {}, {"Bork": 0}, ""),
            ("the shopper on another map", [need], sells, {"Bork": 1}, ""),
            ("a vendor in reach", [need], sells, {"Bork": 0}, "12958"),
        ):
            with self.subTest(name):
                trip = craft_supply.supply_trip(
                    needs, spawns, "Grug", 0, shopper_maps=maps
                )
                self.assertEqual((trip.traveller, trip.target), ("Grug", target))


class TheHelper(unittest.TestCase):
    def test_it_is_in_bridge(self):
        self.assertIn("_full_members_away", FUNCTIONS)


if __name__ == "__main__":
    unittest.main()
