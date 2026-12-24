"""The bag-floor relief asks the loot policy once per piece inside one plan box (#4581).

A full family carries 60 to 110 such pieces. Outside the box the upgrade
judge, the auction price and the enchanters each open a connection per
piece, which is the wall of reads pull 4571 took out of the bank plan.
Inside the box those reads are shared, and the pieces kept are the same.
One query covers every guid already on its way. The box closes before the
function returns, so the writer asks again fresh. A failed read is still
not stored.
"""

from __future__ import annotations

import ast
import contextlib
import re
import unittest
from unittest import mock

import equipscore

from test_plan_cost import BRIDGE, _counts, _load, _piece

COUNT = 100
HOLDER = "Grug"


def _floor_into(ns):
    tree = ast.parse(BRIDGE)
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in (
            "_floor_row_guid",
            "_floor_copies_on_the_way",
            "_floor_relief_kept_rows",
        ):
            nodes.append(node)
    module = ast.Module(body=nodes, type_ignores=[])
    ast.fix_missing_locations(module)
    ns["re"] = re
    ns["DISENCHANT_ROUTE_SOURCE"] = "disenchant-route"
    ns["DISENCHANT_ROUTE_HOURS"] = 24
    exec(compile(module, "bridge.py", "exec"), ns)


def _rows():
    rows = []
    for guid in range(1, COUNT + 1):
        row = _piece(HOLDER, guid, 5, level=20, extra=0, quality=2)
        row["equipment_slot"] = None
        row["sell_price"] = 100
        rows.append(row)
    return rows


class FloorReliefSharesThePlanReads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = _rows()
        facts = {int(row["item_guid"]): row for row in cls.rows}
        cls.ns = _load(facts, cls.rows)
        _floor_into(cls.ns)
        cls.ns["wearers_box"][0] = [
            {"name": "Haggo", "class_id": 1, "level": 60, "race": 2}
        ]

    def _kept(self, shared):
        ns = self.ns
        ns["connects"].clear()
        real = ns["_PlanReads"]
        if not shared:
            ns["_PlanReads"] = lambda: contextlib.nullcontext()
        try:
            with mock.patch.object(equipscore, "wanted_by", return_value=()):
                gear, recipes = ns["_floor_relief_kept_rows"](
                    {HOLDER: 0}, {}, self.rows, []
                )
        finally:
            ns["_PlanReads"] = real
        self.assertEqual(recipes, [])
        return [int(row["item_guid"]) for row in gear], _counts(ns["connects"])

    def test_one_hundred_pieces_share_a_handful_of_reads(self):
        cold, cold_reads = self._kept(False)
        warm, warm_reads = self._kept(True)
        self.assertEqual(warm, cold)
        self.assertEqual(len(warm), COUNT)
        cold_n = sum(cold_reads.values())
        warm_n = sum(warm_reads.values())
        self.assertGreaterEqual(cold_n, COUNT * 3, cold_reads)
        self.assertLessEqual(warm_n, 8, warm_reads)
        self.assertEqual(warm_reads["epic"], 1, warm_reads)
        self.assertEqual(warm_reads["gear"], 1, warm_reads)
        self.assertEqual(warm_reads["auction"], 1, warm_reads)
        self.assertEqual(warm_reads["enchanters"], 1, warm_reads)
        self.assertEqual(warm_reads["other"], 1, warm_reads)
        self.assertEqual(cold_reads["other"], 1, cold_reads)
        # The writer asks after the pass, outside the box, so the answer is read
        # again rather than reused from the plan.
        self.assertIsNone(self.ns["_plan_cache"]())
        before = len(self.ns["connects"])
        self.ns["_policy_verdict"](HOLDER, self.rows[0], frozenset({1}))
        self.assertGreaterEqual(len(self.ns["connects"]) - before, 2)
        self.assertIsNone(self.ns["_plan_cache"]())


if __name__ == "__main__":
    unittest.main()
