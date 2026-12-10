"""Bankable stock keeps a member at the bag floor held for a bank trip (#3581).

The vendor floor release used to drop every member no seller could help. A
planned personal or guild-bank deposit can also free a slot, and that member
must keep the campaign withheld so a bank pass can take the travel column.

These tests pin both bank routes, the vendor-only release when neither bank
can help, and the fail-open answer when the bank plan cannot be read.
"""

import ast
import pathlib
import time
import unittest
from types import SimpleNamespace

import bank
import bag_pressure
import jev_activity

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)
NAMES = ["A", "B", "C", "D", "E"]
FREE = {"A": 10, "B": 0, "C": 17, "D": 0, "E": 20}


class _Log:
    def info(self, *a, **k):
        pass

    warning = exception = debug = info


def _load(visits, bank_plan=None):
    wanted = {"_bag_hold_reads", "_at_floor", "_floor_release"}
    nodes = [
        n
        for n in ast.walk(ast.parse(BRIDGE))
        if isinstance(n, ast.FunctionDef) and n.name in wanted
    ]
    ns = {
        "bank": bank,
        "time": time,
        "bag_pressure": bag_pressure,
        "FLOOR_BANK_PLAN_CACHE_SECONDS": 60.0,
        "FLOOR_BANK_PLAN_CACHE_MAX": 64,
        "_FLOOR_BANK_PLAN_CACHE": {},
        "_plan_bank": lambda names: bank_plan if bank_plan is not None else bank.Plan(),
        "log": _Log(),
        "_present_members": lambda names, leader="": list(names),
        "_fetch_free_slots": lambda names: {n: FREE[n] for n in names},
        "_current_travel_npc": lambda name: "vendor",
        "_note_vendor_visits": lambda names: None,
        "_VENDOR_SELLABLE": {n: 5 for n in NAMES},
        "_VISITS_UNCHANGED": dict(visits),
        "_FLOOR_RELEASED_SAID": set(),
        "_FLOOR_KEPT": {},
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"), ns)  # noqa: S102
    return ns


class BagHoldFloorRelease(unittest.TestCase):
    def test_released_members_do_not_hold_the_quest_walk(self):
        limit = bag_pressure.VENDOR_VISIT_LIMIT
        ns = _load({"B": limit, "D": limit})
        here, free, column = ns["_bag_hold_reads"](NAMES, "A")
        self.assertEqual(here, NAMES)
        self.assertEqual(column, "vendor")
        self.assertNotIn("B", free)
        self.assertNotIn("D", free)
        self.assertFalse(jev_activity.withheld(True, free))

    def test_a_member_a_vendor_can_still_clear_keeps_the_hold(self):
        ns = _load({"B": 0, "D": 0})
        _here, free, _column = ns["_bag_hold_reads"](NAMES, "A")
        self.assertEqual(free["B"], 0)
        self.assertTrue(jev_activity.withheld(True, free))

    def test_a_personal_bank_deposit_keeps_a_member_in_the_bag_hold(self):
        limit = bag_pressure.VENDOR_VISIT_LIMIT
        plan = bank.Plan(moves=(SimpleNamespace(character="B", verb=bank.DEPOSIT),))
        ns = _load({"B": limit, "D": limit}, plan)

        free = ns["_floor_release"](NAMES, FREE)

        self.assertEqual(0, free["B"])
        self.assertNotIn("D", free)
        self.assertTrue(jev_activity.withheld(True, free))

    def test_a_guild_bank_deposit_keeps_a_member_in_the_bag_hold(self):
        limit = bag_pressure.VENDOR_VISIT_LIMIT
        plan = bank.Plan(guild=(SimpleNamespace(character="D", verb=bank.DEPOSIT),))
        ns = _load({"B": limit, "D": limit}, plan)

        free = ns["_floor_release"](NAMES, FREE)

        self.assertNotIn("B", free)
        self.assertEqual(0, free["D"])
        self.assertTrue(jev_activity.withheld(True, free))

    def test_bank_plan_cache_evicts_oldest_without_losing_recent_families(self):
        limit = bag_pressure.VENDOR_VISIT_LIMIT
        plan = bank.Plan(moves=(SimpleNamespace(character="B", verb=bank.DEPOSIT),))
        ns = _load({"B": limit}, plan)
        calls = []
        ns["_plan_bank"] = lambda names: (calls.append(tuple(names)), plan)[1]
        maximum = ns["FLOOR_BANK_PLAN_CACHE_MAX"]

        for i in range(maximum + 1):
            ns["_floor_release"](["B", f"member-{i}"], {"B": 0, f"member-{i}": 10})

        cache = ns["_FLOOR_BANK_PLAN_CACHE"]
        self.assertEqual(maximum, len(cache))
        self.assertNotIn(("B", "member-0"), cache)
        self.assertIn(("B", f"member-{maximum}"), cache)
        ns["_floor_release"](
            ["B", f"member-{maximum}"], {"B": 0, f"member-{maximum}": 10}
        )
        self.assertEqual(maximum + 1, len(calls))
        ns["_floor_release"](["B", "member-0"], {"B": 0, "member-0": 10})
        self.assertEqual(maximum + 2, len(calls))
        self.assertEqual(maximum, len(cache))

    def test_an_unreadable_bank_plan_keeps_the_vendor_only_release(self):
        limit = bag_pressure.VENDOR_VISIT_LIMIT
        ns = _load({"B": limit, "D": limit})
        ns["_plan_bank"] = lambda names: (_ for _ in ()).throw(
            RuntimeError("unreadable")
        )

        free = ns["_floor_release"](NAMES, FREE)

        self.assertNotIn("B", free)
        self.assertNotIn("D", free)
        self.assertFalse(jev_activity.withheld(True, free))


if __name__ == "__main__":
    unittest.main()
