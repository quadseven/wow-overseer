"""A floor member only a deposit can help takes the family to a banker once
(wow-overseer#3731).

Tug's family as the task names them: Tug, Ot, Tagga, Tork, Tuk. The releases
that day name Ot, Tork, Trog, Tug, Utta. This test uses the task's five.

The 14:25Z memo reads Ot 0, Tork 4, Tug 2 sellable. Ot has 0 free slots and
Tork has 0 free. Tug's free count was not stated, so it is 4, above the
floor, and the bank choice is Ot's. Tagga and Tuk were not in that memo;
free 6 and sellable 0 do not themselves force the bank. 111 is stacks Ot
keeps, not a route count: the plan names deposits, so bank_routed is 1.

A vendor can lift Tork (0 + 4 past the floor of 3) and cannot lift Ot
(0 + 0). The errand banks first when the plan deposits for Ot, and the
vendor is the second step. A deposit named only for Tork, or no per-member
counts at all, keeps the vendor. A stuck hold may start that errand once
the plan deposits for Ot. A deposit named only for Tug does not. The bags
are noted when the leader reaches the first counter, not when the errand
sets off. A sale that reopens does not ask that note. A note older than
three hours is dropped when it is read.
"""

import ast
import importlib.util
import logging
import time
import unittest

import bag_pressure
import bank
import townerrand as te

BRIDGE = (
    __import__("pathlib").Path(__file__).resolve().parents[1] / "bridge.py"
).read_text(encoding="utf-8")

WHY = te.BAG_PRESSURE_WHY

TUG_SELLABLE = {"Tug": 2, "Ot": 0, "Tagga": 0, "Tork": 4, "Tuk": 0}
TUG_FREE = {"Tug": 4, "Ot": 0, "Tagga": 6, "Tork": 0, "Tuk": 6}
TUG_NAMES = tuple(TUG_SELLABLE)
BANK_ROUTED = 1

# The reader's mixed floor: Birch lifts (2 + 5), Cedar (0 + 2), Elm (0 + 1)
# and Dune (2 + 0) do not. Ash is above the floor.
MIXED = {"Ash": 13, "Birch": 5, "Cedar": 2, "Dune": 0, "Elm": 1}
MIXED_FREE = {"Ash": 14, "Birch": 2, "Cedar": 0, "Dune": 2, "Elm": 0}

CITY = {"map_id": 0, "x": -6000.0, "y": -2000.0, "name": "City Banker"}
HEAD = {"map_id": 0, "pos_x": -6673.0, "pos_y": -2151.0}
CAMP = {"map_id": 0, "x": -6673.0, "y": -2151.0, "z": 244.0, "bind": True}


def bankers(*rows):
    return te.vendor_stops(list(rows), kind="banker")


def _functions(*names):
    found = {
        node.name: node
        for node in ast.walk(ast.parse(BRIDGE))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in names
    }
    missing = set(names) - set(found)
    if missing:
        raise AssertionError("not found in bridge.py: %s" % sorted(missing))
    return {name: found[name] for name in names}


def _source(name):
    return ast.get_source_segment(BRIDGE, _functions(name)[name])


def _load(*names, sellable=None):
    nodes = _functions(*names)
    ns = {
        "townerrand": te,
        "time": time,
        "_VENDOR_SELLABLE": dict(sellable or {}),
        "_ERRAND_BAGS": {},
        "_FLOOR_BANK_PLAN_CACHE": {},
        "FLOOR_BANK_PLAN_CACHE_SECONDS": 60.0,
        "bag_pressure": __import__("bag_pressure"),
    }
    exec(  # noqa: S102 - bridge.py's own source, the way the hold tests load it
        compile(
            ast.Module(body=[nodes[name] for name in names], type_ignores=[]),
            "bridge.py",
            "exec",
        ),
        ns,
    )
    return ns


class ADepositOnlyFloorMemberBanks(unittest.TestCase):
    def test_tugs_five_choose_the_bank_for_ots_deposit(self):
        deposits = {"Ot": 1}
        self.assertTrue(
            te.bank_first(WHY, TUG_SELLABLE, BANK_ROUTED, TUG_FREE, deposits)
        )
        kind, spot, _line = te.bank_route(
            WHY,
            TUG_SELLABLE,
            BANK_ROUTED,
            CAMP,
            bankers(CITY),
            None,
            HEAD,
            hub_has_banker=False,
            free_slots=TUG_FREE,
            deposits=deposits,
        )
        self.assertEqual(te.ROUTE_BANKER, kind)
        self.assertEqual(CITY["x"], spot["x"])
        self.assertEqual((te.BANK, te.VENDOR), te.steps_for(WHY, te.ROUTE_BANKER)[:2])

    def test_torks_deposit_does_not_send_ot_to_the_bank(self):
        # Tork can be lifted (0 + 4). Ot, who cannot, has no deposit.
        # v2 banked on the family total. The vendor stays.
        self.assertFalse(
            te.bank_first(WHY, TUG_SELLABLE, BANK_ROUTED, TUG_FREE, {"Tork": 4})
        )
        self.assertFalse(te.bank_first(WHY, TUG_SELLABLE, BANK_ROUTED, TUG_FREE))

    def test_only_the_stuck_members_floor_deposit_counts_with_zero_item_moves(self):
        # #3731: Birch can sell past the floor. Only Cedar needs a deposit.
        self.assertTrue(te.bank_first(WHY, MIXED, 0, MIXED_FREE, {"Cedar": 1}))
        self.assertFalse(te.bank_first(WHY, MIXED, 0, MIXED_FREE, {"Birch": 1}))

    def test_birchs_deposit_keeps_the_vendor_and_cedars_banks(self):
        # The reader's probe. A sole counted deposit for Birch, whom the
        # vendor can lift, must not select the bank. Cedar's deposit does.
        self.assertFalse(te.bank_first(WHY, MIXED, 111, MIXED_FREE, {"Birch": 1}))
        self.assertTrue(te.bank_first(WHY, MIXED, 111, MIXED_FREE, {"Cedar": 1}))
        kind, spot, _line = te.bank_route(
            WHY,
            MIXED,
            111,
            CAMP,
            bankers(CITY),
            None,
            HEAD,
            hub_has_banker=False,
            free_slots=MIXED_FREE,
            deposits={"Cedar": 1},
        )
        self.assertEqual(te.ROUTE_BANKER, kind)
        self.assertEqual(CITY["x"], spot["x"])

    def test_an_unread_free_slot_keeps_the_vendor_beside_a_deposit(self):
        free = {name: slots for name, slots in MIXED_FREE.items() if name != "Cedar"}
        self.assertFalse(te.bank_first(WHY, MIXED, 111, free, {"Elm": 2, "Cedar": 2}))

    def test_a_loop_errand_banks_only_for_the_member_who_needs_it(self):
        why = te.LOOP_WHY + "tailoring"
        self.assertTrue(
            te.bank_first(why, TUG_SELLABLE, BANK_ROUTED, TUG_FREE, {"Ot": 1})
        )
        self.assertFalse(
            te.bank_first(why, TUG_SELLABLE, BANK_ROUTED, TUG_FREE, {"Tork": 1})
        )
        self.assertEqual(
            (te.BANK, te.VENDOR),
            te.steps_for(why, te.ROUTE_BANKER)[:2],
        )

    def test_a_family_with_only_sellable_stacks_goes_to_the_vendor(self):
        sellable = {"Ash": 4, "Birch": 5}
        free = {"Ash": 0, "Birch": 1}
        self.assertFalse(te.bank_first(WHY, sellable, BANK_ROUTED, free))
        self.assertEqual((te.VENDOR, te.BANK), te.steps_for(WHY)[:2])

    def test_a_second_errand_is_not_started_while_the_bags_are_unchanged(self):
        reading = te.bag_reading(TUG_NAMES, TUG_FREE, TUG_SELLABLE)
        self.assertTrue(
            te.stuck_hold_may_start(None, reading, deposit=True, sale=False)
        )
        self.assertFalse(
            te.stuck_hold_may_start(reading, reading, deposit=True, sale=True)
        )
        opened = dict(TUG_FREE, Ot=1)
        self.assertTrue(
            te.stuck_hold_may_start(
                reading,
                te.bag_reading(TUG_NAMES, opened, TUG_SELLABLE),
                deposit=True,
                sale=False,
            )
        )


class TheNoteIsTheFirstCounter(unittest.TestCase):
    def test_a_walk_that_never_arrives_has_not_spent_the_start(self):
        # Setting off writes no note. A release after 1200s, a death, or no
        # way leaves the bags as they were, and the same reading may start.
        reading = te.bag_reading(TUG_NAMES, TUG_FREE, TUG_SELLABLE)
        self.assertTrue(
            te.stuck_hold_may_start(None, reading, deposit=True, sale=False)
        )
        start = _source("_town_errand_start")
        self.assertIn("_stuck_hold_start_allowed", start)
        self.assertNotIn("_note_errand_bags", start)
        self.assertNotIn("sale=True", start)

    def test_a_sale_that_reopens_does_not_ask_the_note(self):
        # The reader's probe. v2 asked the note for every stuck start, with
        # deposit=True and sale=True fixed, so a matching note also stopped
        # the sale main starts today.
        ns = _load(
            "_stuck_hold_start_allowed",
            "_noted_bags",
            "_note_errand_bags",
            sellable=TUG_SELLABLE,
        )
        ns["_note_errand_bags"](list(TUG_NAMES), TUG_FREE, 1000.0)
        asked = []
        real = ns["_noted_bags"]

        def watch(names, now):
            asked.append(now)
            return real(names, now)

        ns["_noted_bags"] = watch
        ns["_sale_reopens_hold"] = lambda names, free: True
        self.assertTrue(
            ns["_stuck_hold_start_allowed"](list(TUG_NAMES), TUG_FREE, 1000.0)
        )
        self.assertEqual([], asked)
        body = _source("_stuck_hold_start_allowed")
        self.assertLess(
            body.index("_sale_reopens_hold"), body.index("stuck_hold_may_start")
        )
        self.assertIn("sale=False", body)
        ns["_sale_reopens_hold"] = lambda names, free: False
        self.assertFalse(
            ns["_stuck_hold_start_allowed"](list(TUG_NAMES), TUG_FREE, 1000.0)
        )
        self.assertEqual([1000.0], asked)

    def test_a_walk_that_reaches_the_mailbox_notes_the_bags(self):
        ns = _load("_note_errand_bags", "_noted_bags", sellable=TUG_SELLABLE)
        ns["_note_errand_bags"](list(TUG_NAMES), TUG_FREE, 1000.0)
        prior = ns["_noted_bags"](list(TUG_NAMES), 1000.0)
        reading = te.bag_reading(TUG_NAMES, TUG_FREE, TUG_SELLABLE)
        self.assertEqual(prior, reading)
        self.assertFalse(
            te.stuck_hold_may_start(prior, reading, deposit=True, sale=True)
        )
        once = _source("_town_errand_once")
        self.assertIn("_note_errand_bags", once)
        self.assertRegex(
            once,
            r"phase == townerrand\.GO[\s\S]{0,400}"
            r"townerrand\.GATHER[\s\S]{0,200}_note_errand_bags",
        )

    def test_a_note_older_than_three_hours_is_dropped(self):
        self.assertEqual(te.ERRAND_BAG_NOTE_SECONDS, 3 * 60 * 60)
        ns = _load("_note_errand_bags", "_noted_bags", sellable=TUG_SELLABLE)
        ns["_note_errand_bags"](list(TUG_NAMES), TUG_FREE, 0.0)
        key = tuple(sorted(TUG_NAMES))
        fresh = te.ERRAND_BAG_NOTE_SECONDS - 1
        self.assertIsNotNone(ns["_noted_bags"](list(TUG_NAMES), fresh))
        self.assertIn(key, ns["_ERRAND_BAGS"])
        self.assertFalse(te.errand_note_holds(0.0, te.ERRAND_BAG_NOTE_SECONDS))
        self.assertIsNone(
            ns["_noted_bags"](list(TUG_NAMES), te.ERRAND_BAG_NOTE_SECONDS)
        )
        self.assertNotIn(key, ns["_ERRAND_BAGS"])
        reading = te.bag_reading(TUG_NAMES, TUG_FREE, TUG_SELLABLE)
        self.assertTrue(
            te.stuck_hold_may_start(None, reading, deposit=True, sale=False)
        )


class TheDepositIsTheFloorMembers(unittest.TestCase):
    def _open(self, free, sellable, deposits):
        ns = _load("_at_floor", "_deposit_reopens_hold", sellable=sellable)
        if deposits is not None:
            ns["_FLOOR_BANK_PLAN_CACHE"][tuple(sorted(str(n) for n in free))] = (
                time.monotonic(),
                frozenset(deposits),
            )
        return ns["_deposit_reopens_hold"](list(free), free)

    def test_ot_reopens_a_stuck_hold_when_the_plan_deposits_for_ot(self):
        self.assertTrue(self._open(TUG_FREE, TUG_SELLABLE, {"Ot"}))

    def test_a_deposit_named_only_for_tug_does_not_reopen(self):
        # Tug is above the floor. Ot, who a sale cannot lift, gains nothing.
        self.assertFalse(self._open(TUG_FREE, TUG_SELLABLE, {"Tug"}))

    def test_no_plan_from_the_floor_release_does_not_reopen(self):
        body = _source("_deposit_reopens_hold")
        self.assertNotIn("_itemplan_bank_routes", body)
        self.assertNotIn("_plan_bank", body)
        self.assertIn("_FLOOR_BANK_PLAN_CACHE", body)
        self.assertFalse(self._open(TUG_FREE, TUG_SELLABLE, None))

    def test_an_empty_plan_does_not_reopen(self):
        self.assertFalse(self._open(TUG_FREE, TUG_SELLABLE, set()))

    def test_a_family_a_sale_can_lift_does_not_reopen_on_a_deposit(self):
        free = {"Ash": 0, "Birch": 1}
        sellable = {"Ash": 4, "Birch": 5}
        self.assertFalse(self._open(free, sellable, {"Ash", "Birch"}))


class TheReadsHandCountsDown(unittest.TestCase):
    def test_each_members_deposits_sit_beside_the_total(self):
        ns = _load("_bank_first_reads")

        class Move:
            def __init__(self, character):
                self.character = character

        class Plan:
            moves = [Move("Ot"), Move("Tork"), Move("Away")]

        ns["_itemplan_bank_routes"] = lambda names: Plan
        ns["_fetch_free_slots"] = lambda here: {n: 0 for n in here}
        ns["_VENDOR_SELLABLE"] = {"Ot": 0, "Tork": 4, "Tug": 2}
        sellable, total, free, counts = ns["_bank_first_reads"](
            ["Ot", "Tork", "Tug"], ["Ot", "Tork"]
        )
        self.assertEqual({"Ot": 0, "Tork": 4}, sellable)
        self.assertEqual({"Ot": 0, "Tork": 0}, free)
        self.assertEqual(2, total)
        self.assertEqual({"Ot": 1, "Tork": 1}, counts)
        start = _source("_town_errand_start")
        self.assertIn("bank_reads, list(names), here", start)
        self.assertIn("deposits=deposits", start)
        self.assertIn("got[3]", start)


def _full_bags():
    """The existing full-bags fixture, loaded without running its tests."""
    path = (
        __import__("pathlib").Path(__file__).resolve().parent / "test_bag_hold_exit.py"
    )
    spec = importlib.util.spec_from_file_location("_grog_full_bags", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TheTwoReadingsAgree(unittest.TestCase):
    def test_a_dropped_seller_does_not_bypass_the_deposit_note(self):
        # The reader's probe. A has a deposit and nothing to sell. B has
        # four stacks and visits that changed nothing, and no deposit.
        # The release drops B, so the errand opens on A's deposit alone.
        # The raw slots still show B's four, and that must not pass an
        # exact note as a sale. The hold is recorded once.
        names = ["A", "B"]
        raw = {"A": 0, "B": 0}
        sellable = {"A": 0, "B": 4}
        ns = _load(
            "_at_floor",
            "_floor_release",
            "_bag_errand_needed",
            "_sale_reopens_hold",
            "_deposit_reopens_hold",
            "_stuck_hold_start_allowed",
            "_note_errand_bags",
            "_noted_bags",
            sellable=sellable,
        )
        ns["log"] = logging.getLogger("wow-overseer-test")
        ns["_VISITS_UNCHANGED"] = {"B": bag_pressure.VENDOR_VISIT_LIMIT}
        ns["FLOOR_BANK_PLAN_CACHE_SECONDS"] = 60.0
        ns["_FLOOR_RELEASED_SAID"] = set()
        ns["_FLOOR_KEPT"] = {}
        ns["_FLOOR_BANK_PLAN_CACHE"][("A", "B")] = (time.monotonic(), frozenset({"A"}))

        def planner(asked):
            raise AssertionError("a new plan was computed for %s" % asked)

        ns["_plan_bank"] = planner
        recorded = []

        def stuck(who, free, store):
            recorded.append(dict(free))
            return ("A",)

        ns["_bag_hold_stuck"] = stuck
        needed = ns["_bag_errand_needed"](names, dict(raw), True, None)
        self.assertTrue(needed)
        self.assertEqual([{"A": 0}], recorded)
        ns["_note_errand_bags"](names, raw, 1000.0)
        self.assertFalse(ns["_stuck_hold_start_allowed"](names, raw, 1000.0))
        self.assertEqual([{"A": 0}], recorded)
        body = _source("_stuck_hold_start_allowed")
        self.assertNotIn("_bag_hold_stuck", body)

    def test_grogs_room_deposits_count_beside_liftable_birch(self):
        # The reader's probe. The full-bags fixture deposits eight stacks
        # of Grog's own cloth while a campaign waits. The item plan names
        # only Birch, whom a sale can lift, so the vendor stayed first.
        # A fresh kept plan counts Grog. The total stays the item plan's.
        # A stale plan does not invent the deposit, and no new plan runs.
        bags = _full_bags()
        plan = bags._plan(bags._grog_full(), bag_pressure.CAMPAIGN_RESUME_FREE_SLOTS)
        room = [m for m in plan.moves if m.verb == bank.DEPOSIT]
        self.assertEqual(8, len(room))
        self.assertTrue(all(m.character == "Grog" for m in room))
        names = ["Grog", "Birch"]
        sellable = {"Grog": 0, "Birch": 4}
        free = {"Grog": 0, "Birch": 2}
        ns = _load("_bank_first_reads", sellable=sellable)

        class Move:
            def __init__(self, character):
                self.character = character

        class Plan:
            moves = [Move("Birch")]

        def planner(asked):
            raise AssertionError("a new plan was computed for %s" % asked)

        ns["_plan_bank"] = planner
        ns["_itemplan_bank_routes"] = lambda asked: Plan
        ns["_fetch_free_slots"] = lambda here: {n: free[n] for n in here}
        key = tuple(sorted(names))
        ns["_FLOOR_BANK_PLAN_CACHE"][key] = (
            time.monotonic() - 61.0,
            frozenset({"Grog"}),
        )
        stale_sell, stale_total, _stale_free, stale_counts = ns["_bank_first_reads"](
            names, names
        )
        self.assertEqual(1, stale_total)
        self.assertNotIn("Grog", stale_counts)
        self.assertFalse(
            te.bank_first(WHY, stale_sell, stale_total, free, stale_counts)
        )
        ns["_FLOOR_BANK_PLAN_CACHE"][key] = (time.monotonic(), frozenset({"Grog"}))
        got_sell, total, got_free, counts = ns["_bank_first_reads"](names, names)
        self.assertEqual(1, total)
        self.assertEqual({"Birch": 1, "Grog": 1}, counts)
        self.assertEqual(sellable, got_sell)
        self.assertEqual(free, got_free)
        self.assertTrue(te.bank_first(WHY, got_sell, total, got_free, counts))
        body = _source("_bank_first_reads")
        self.assertNotIn("_plan_bank", body)


if __name__ == "__main__":
    unittest.main()
