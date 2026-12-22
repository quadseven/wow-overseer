"""A member no vendor trip can free does not hold the family from its dungeon (#3731).

Measured on the dev realm 2026-12-12, 10:15 to 10:32 UTC: three of four
families were held 5/5 at "<member> at the bag floor and no town pass has made
room (...), so the family quests until there is room", none of them in content.
At 10:14:44 Zug was withheld for Uzza (2 vendor stacks), Zork (nothing a vendor
will buy: 75 stacks kept, 26 of them quest items) and Zrog (67 stacks kept);
Jug for Oj (2 vendor stacks, far from the leader); Tug for Ot (1 vendor stack).

THE WITHHOLD. `_floor_release` drops a member no vendor can clear, but keeps
one the bank plan can deposit from (#3966), so the hold hands the family to
town for that bank pass. Once the hold is stuck no town pass has made room,
and that member held the family for good. Pinned here: a stuck hold drops a
member no vendor trip can free (nothing a vendor will buy, only kept stacks),
and still holds for a member a vendor can relieve.

THE PRESSURE. At 09:12 Jug stood at a vendor, every candidate was refused at
the write, and "vendor aim held with bag pressure" came from Oj, who was held
too far to walk and was not with the leader. Pinned here: the vendor errand's
bag pressure counts only the members the trip serves.
"""

import ast
import asyncio
import pathlib
import types
import unittest

import bag_pressure
import bank
import jev_family_intent
import jobs
import vendor_stall

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)


def _functions(*names):
    """The named bridge functions that exist; a missing one is left out, so the
    tests fail on behaviour, not on loading, before the change."""
    found = {
        node.name: node
        for node in ast.walk(ast.parse(BRIDGE))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in names
    }
    return [found[n] for n in names if n in found]


class _Log:
    def __init__(self):
        self.lines = []

    def info(self, msg, *a, **k):
        self.lines.append(msg % a if a else msg)

    warning = exception = debug = info


# Zug at 10:14:44: three members at the floor, two with room.
ZUG = ["Zug", "Uzza", "Zork", "Zrog", "Zaga"]
ZUG_FREE = {"Zug": 14, "Uzza": 1, "Zork": 0, "Zrog": 0, "Zaga": 12}
ZUG_SELLABLE = {"Zug": 4, "Uzza": 2, "Zork": 0, "Zrog": 0, "Zaga": 3}
# Tug: Ot at the floor with one stack a vendor will buy.
TUG = ["Tug", "Ot", "Tagga", "Tork", "Tuk"]
TUG_FREE = {"Tug": 10, "Ot": 2, "Tagga": 11, "Tork": 9, "Tuk": 13}
TUG_SELLABLE = {"Tug": 0, "Ot": 1, "Tagga": 0, "Tork": 0, "Tuk": 0}


def _deposits(*names):
    """A bank plan that can deposit something from each of `names` (#3966)."""
    return bank.Plan(
        moves=tuple(
            types.SimpleNamespace(character=n, verb=bank.DEPOSIT) for n in names
        )
    )


class _Family:
    """The bridge's own `_drive_dungeon` and floor release, with the hold
    already stuck for every member the release leaves at the floor."""

    def __init__(self, names, free, sellable, plan):
        self.names = list(names)
        self.sent = []
        self.questing = []
        self.ns = {
            "jobs": jobs,
            "bank": bank,
            "bag_pressure": bag_pressure,
            "time": types.SimpleNamespace(monotonic=lambda: 1000.0),
            "log": _Log(),
            "FLOOR_BANK_PLAN_CACHE_SECONDS": 60.0,
            "FLOOR_BANK_PLAN_CACHE_MAX": 64,
            "_FLOOR_BANK_PLAN_CACHE": {},
            "_FLOOR_RELEASED_SAID": set(),
            "_FLOOR_KEPT": {"Zork": 75, "Zrog": 67},
            "_VISITS_UNCHANGED": {},
            "_VENDOR_SELLABLE": dict(sellable),
            "_TOWN_FIRST_SINCE": {},
            "_plan_bank": lambda names: plan,
            "_fetch_enabled_names": lambda: list(names),
            "_fetch_free_slots": lambda ns: {n: free[n] for n in ns},
            # The campaign is armed: its job is on the family.
            "_jobs_of": lambda ns: {n: jobs.dungeon_job("zulfarrak") for n in ns},
            "_queue_stall_floor": lambda ns: 0.0,
            # The hold has stood with no slot gained and is released (stuck).
            "_bag_hold_stuck": lambda ns, slots, store: tuple(
                sorted(n for n, f in slots.items() if 0 <= f <= 3)
            ),
            "_bag_hold_why": lambda ns, at_least=0.0: "errands are 120 min apart",
            "_quest_while_stuck": lambda ns, mode, stuck: self.questing.append(
                tuple(stuck)
            ),
            "_hand_to_town": lambda *a: None,
            "_keep_in_town": lambda ns: None,
            "_insert_family_jobs": lambda ns, mode, source: (
                self.sent.append(list(ns)) or len(ns)
            ),
            "_connect": lambda: None,
            "pymysql": None,
        }
        exec(  # noqa: S102 - bridge.py's own source
            compile(
                ast.Module(
                    body=_functions(
                        "_withheld",
                        "_at_floor",
                        "_floor_release",
                        "_vendor_cannot_relieve",
                        "_town_first",
                        "_campaign_bags",
                        "_drive_dungeon",
                    ),
                    type_ignores=[],
                ),
                "bridge.py",
                "exec",
            ),
            self.ns,
        )
        # The roster write after the jobs is not this test's business.
        self.ns["_connect"] = _NoRoster

    def drive(self):
        withheld = []
        self.ns["_drive_dungeon"](
            "zulfarrak",
            50,
            self.names,
            "overseer:queue",
            withheld=withheld,
            claim_store=None,
        )
        return withheld


class _NoRoster:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self

    rowcount = 1

    def execute(self, sql, args):
        pass


class AStuckHoldWaitsOnlyOnAVendorItCanUse(unittest.TestCase):
    def test_zug_without_uzza_goes_in_past_zork_and_zrog(self):
        """Zork and Zrog carry only kept stacks; the bank plan named both, and
        the stuck hold says no town pass made room. They no longer hold Zug."""
        free = dict(ZUG_FREE, Uzza=10)
        family = _Family(ZUG, free, ZUG_SELLABLE, _deposits("Zork", "Zrog"))

        withheld = family.drive()

        self.assertEqual([], withheld)
        self.assertEqual([ZUG], family.sent)
        self.assertEqual([], family.questing)

    def test_zug_is_still_held_for_uzza_alone(self):
        """Uzza's two vendor stacks are room a vendor trip can make: the
        existing guard stands, and the reason names Uzza only."""
        family = _Family(ZUG, ZUG_FREE, ZUG_SELLABLE, _deposits("Zork", "Zrog"))

        withheld = family.drive()

        self.assertEqual([], family.sent)
        self.assertEqual([("Uzza",)], family.questing)
        self.assertEqual(1, len(withheld))
        self.assertTrue(withheld[0].startswith("Uzza at the bag floor"), withheld)
        self.assertNotIn("Zork", withheld[0].split(" at the bag floor")[0])
        self.assertNotIn("Zrog", withheld[0].split(" at the bag floor")[0])

    def test_tug_is_still_held_for_ot_and_his_one_vendor_stack(self):
        family = _Family(TUG, TUG_FREE, TUG_SELLABLE, _deposits())

        withheld = family.drive()

        self.assertEqual([], family.sent)
        self.assertEqual([("Ot",)], family.questing)
        self.assertTrue(withheld[0].startswith("Ot at the bag floor"), withheld)

    def test_an_unread_member_still_holds(self):
        """A member the vendor pass has not read is never called unfreeable."""
        sellable = {n: c for n, c in ZUG_SELLABLE.items() if n != "Zork"}
        family = _Family(
            ZUG, dict(ZUG_FREE, Uzza=10), sellable, _deposits("Zork", "Zrog")
        )

        withheld = family.drive()

        self.assertEqual([], family.sent)
        self.assertTrue(withheld[0].startswith("Zork at the bag floor"), withheld)


# Jug at 09:12: the leader at a vendor, Oj held too far to walk at the floor
# with two stacks a vendor would buy, everyone else with room.
JUG = ["Jug", "Oj", "Jagga", "Jork", "Juk"]
JUG_FREE = {"Jug": 9, "Oj": 0, "Jagga": 12, "Jork": 8, "Juk": 11}
JUG_SALES = {"Jug": 0, "Oj": 2, "Jagga": 0, "Jork": 0, "Juk": 0}


def _settle_method():
    return next(
        node
        for node in ast.walk(ast.parse(BRIDGE))
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == "_settle_vendor_errand"
    )


def _settle_jug(members_state):
    log = _Log()
    decided = []

    async def apply(leader, decision, stall, bag_wait_seconds, free_slots):
        decided.append(decision)
        return None

    ns = {
        "asyncio": asyncio,
        "bag_pressure": bag_pressure,
        "jev_family_intent": jev_family_intent,
        "vendor_stall": vendor_stall,
        "time": types.SimpleNamespace(monotonic=lambda: 10_000.0),
        "log": log,
        "_fetch_town": lambda name: types.SimpleNamespace(vendor=True),
        "_outstanding_sales": lambda names: 0,
        "_oldest_outstanding_sale_seconds": lambda names: None,
        "_fetch_free_slots": lambda names: {n: JUG_FREE[n] for n in names},
        "_current_travel_npc": lambda name: "vendor",
        "_fetch_family_intents": lambda: {
            "Jug": {
                "leader_name": "Jug",
                "current_kind": "economy",
                "current_for": 60,
                "members_state": members_state,
            }
        },
        "_fetch_vendor_position": lambda name: (1, 0.0, 0.0, 0.0),
        "_fetch_positions": lambda names: {
            n: {"map_id": 1, "pos_x": 0.0, "pos_y": 0.0} for n in names
        },
        "_fetch_vendor_wait_seconds": lambda names: 60.0,
        "_vendor_sale_counts": lambda names: {n: JUG_SALES[n] for n in names},
        "_release_trade_errand": lambda name, kind: True,
    }
    exec(  # noqa: S102 - bridge.py's own source
        compile(
            ast.Module(body=[_settle_method()], type_ignores=[]), "bridge.py", "exec"
        ),
        ns,
    )
    me = types.SimpleNamespace(
        _vendor_movement={},
        _vendor_family_movement={},
        _apply_vendor_stall_decision=apply,
    )
    result = asyncio.run(ns["_settle_vendor_errand"](me, JUG, "Jug"))
    return result, decided, log.lines


class PressureCountsOnlyTheMembersTheTripServes(unittest.TestCase):
    def test_oj_held_away_puts_no_pressure_on_jugs_counter(self):
        result, decided, lines = _settle_jug("Oj|held too far to walk|3500")

        self.assertFalse(
            any("vendor aim held with bag pressure" in line for line in lines),
            lines,
        )
        self.assertEqual("no bag pressure", decided[0].reason)
        self.assertNotEqual(bag_pressure.VENDOR_ERRAND_HOLD, result)

    def test_oj_with_the_leader_still_holds_the_counter(self):
        result, decided, lines = _settle_jug("")

        self.assertNotEqual("no bag pressure", decided[0].reason)
        self.assertEqual(bag_pressure.VENDOR_ERRAND_HOLD, result)


if __name__ == "__main__":
    unittest.main()
