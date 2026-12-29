"""The Bags and Bank pages (app/views/_inventory.js) and the item kinds they
group by, which vclient.build_inventory puts on each cell.

An item is listed once with its whole count. A read without kinds says so and
is not sorted by guess. Now's panels keep the plain grids.
"""

import json
import shutil
import unittest

import vclient
from test_member_detail_3372 import member, render
from test_vclient import ICONS, row

NOW = "/api/v3/now"


def cell(entry, count=1, category="Consumables", **more):
    out = {"entry": entry, "name": "Item %d" % entry, "quality": 1, "count": count}
    if category:
        out["category"] = category
    return {**out, **more}


def frame(*bags, slots=(), money=None):
    cells = [c for bag in bags for c in bag]
    used = sum(1 for c in cells if c)
    return {
        "containers": [
            {"key": str(i), "name": "Bag %d" % i, "cells": list(bag)}
            for i, bag in enumerate(bags)
        ],
        "bag_slots": list(slots),
        "total": len(cells),
        "used": used,
        "free": len(cells) - used,
        "money": money,
        "note": None,
    }


def page(data, tab="bags", panel=False, **reads):
    roster = {"members": [member()], "checked_at": 1_800_000_000, "basis": ""}
    reads = {
        "/api/v2/roster": roster,
        "/api/client/%s?name=Grug" % tab: data,
        NOW: {"data": {"runs": []}},
        **reads,
    }
    draw = "M.inventoryTab(c, {name: 'Grug'}, %s)" if panel else "M.default.render(c)"
    script = (
        "const reads = %s;\n" % json.dumps(reads)
        + "const c = ctx('member', {name: 'Grug', tab: %s}, reads);\n" % json.dumps(tab)
        + "console.log(JSON.stringify({page: String(%s), reads: M.default.reads(c)}));"
        % (draw % json.dumps(tab) if panel else draw)
    )
    return render("views/member.js", script, hash_="#/m/Grug/" + tab)


class TheItemKinds(unittest.TestCase):
    def test_each_cell_carries_its_kind_in_and_out_of_a_bag(self):
        rows = [
            row(0, 19, 4496, "Pouch", 100, size=4),
            {**row(0, 23, 1, "Potion", 101), "item_class": 0, "item_subclass": 1},
            {**row(100, 2, 2, "Ore", 102), "item_class": 7, "item_subclass": 7},
        ]
        backpack, pouch = vclient.build_inventory(rows, ICONS, vclient.BAGS)[
            "containers"
        ]
        self.assertEqual(backpack["cells"][0]["category"], "Consumables")
        ore = vclient.item_category({"item_class": 7, "item_subclass": 7})
        self.assertEqual(pouch["cells"][2]["category"], ore["category"])

    def test_a_row_without_a_class_gets_no_kind(self):
        rows = [row(0, 23, 1, "Potion", 101)]
        built = vclient.build_inventory(rows, ICONS, vclient.BAGS)
        self.assertNotIn("category", built["containers"][0]["cells"][0])


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheInventoryPages(unittest.TestCase):
    def test_an_item_is_listed_once_with_its_whole_count(self):
        bags = [cell(1, 20), cell(2, 1, "Armor")], [cell(1, 5), None]
        out = page(frame(*bags))["page"]
        self.assertEqual(out.count('data-item-row="Item 1"'), 1)
        self.assertIn("x25", out)
        self.assertIn('Gear <span class="num">1</span>', out)
        self.assertIn("2 different items", out)

    def test_trade_goods_are_the_servers_own_ranks(self):
        for sub in (*vclient._TRADE_SUB, None):
            kind = vclient.item_category({"item_class": 7, "item_subclass": sub})
            with self.subTest(kind=kind):
                out = page(frame([cell(1, **kind), None]))["page"]
                self.assertIn('Trade goods <span class="num">1</span>', out)

    def test_every_other_kind_and_an_unknown_one_is_no_trade_good(self):
        known = [
            vclient.item_category({"item_class": n})
            for n in vclient._CLASS_LABEL
            if n != vclient._GEM
        ]
        cells = [cell(n, **kind) for n, kind in enumerate(known, 1)]
        cells.append(cell(99, category="A new kind"))
        out = page(frame(cells))["page"]
        self.assertNotIn("Trade goods", out)
        self.assertIn('data-item-row="Item 99"', out.split("Other <")[1])

    def test_a_read_without_kinds_says_so(self):
        out = page(frame([cell(1, category=None), None]))["page"]
        self.assertIn("Item kinds not measured", out)
        self.assertNotIn("data-item-row", out)

    def test_a_long_kind_folds_the_rest(self):
        out = page(frame([cell(n) for n in range(1, 11)] + [None] * 4))["page"]
        self.assertIn("<summary>2 more</summary>", out)

    def test_a_full_bag_and_few_free_slots_are_flagged(self):
        slots = [{"position": 1, "bag": None}, {"position": 2, "bag": cell(9)}]
        full = page(frame([cell(1)], slots=slots))["page"]
        self.assertIn('class="inv-box full"', full)
        self.assertIn("No free slot.", full)
        self.assertIn("1 bag slot has no bag.", full)
        three = page(frame([cell(1), None, None, None]))["page"]
        self.assertIn("Only 3 free slots.", three)
        four = page(frame([cell(1), None, None, None, None]))["page"]
        self.assertNotIn("Needs a look", four)
        self.assertNotIn('class="inv-box full"', four)

    def test_the_bank_policys_line_is_shown(self):
        data = frame([cell(1, why="Bank: a fire resistance set"), cell(2)])
        out = page(data, tab="bank")["page"]
        self.assertIn("Bank: a fire resistance set", out)
        self.assertIn("Where stacks go", out)

    def test_now_keeps_the_plain_grids_and_the_page_reads_the_runs(self):
        data = frame([cell(1), None])
        panel = page(data, panel=True)["page"]
        self.assertIn('class="inv-bags"', panel)
        self.assertNotIn("Current run", panel)
        for tab in ("bags", "bank"):
            self.assertIn(NOW, page(data, tab=tab)["reads"])


if __name__ == "__main__":
    unittest.main()
