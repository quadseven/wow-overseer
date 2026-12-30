"""GET /api/v3/guildbank: the guild bank as searchable text, paged.

Run at the route seam against the in-memory realm reader the v2 bank tests
use, so the composition is judged over the existing bounded read's own
statements, never a hand-built copy of its answer.
"""

import json
import logging
import pathlib
import sys
import types
import unittest

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    import realmread
    from apiv2 import guildbank as v2bank
    from test_apiv2_guilds import FAMILIES

GUILD_ROW = {"guildid": 7, "name": "Cave"}
TABS = [
    {"tab_id": 1, "tab_name": "Bags", "tab_icon": "x"},
    {"tab_id": 0, "tab_name": "Gear", "tab_icon": "y"},
]


def setUpModule():
    logging.getLogger("apiv3.guildbank").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.guildbank").disabled = False


def item(tab, slot, entry, name, count=1, quality=4):
    return {
        "tab_id": tab,
        "slot_id": slot,
        "entry": entry,
        "count": count,
        "item_name": name,
        "quality": quality,
        "displayid": 1,
        "item_class": 4,
        "item_subclass": 1,
    }


class Ctx:
    def __init__(self, found=(GUILD_ROW,), tabs=TABS, items=()):
        self.read = realmread.Memory(
            {
                v2bank.GUILD_SQL: list(found),
                v2bank.TABS_SQL: list(tabs),
                v2bank.ITEMS_SQL: list(items),
            }
        )
        self.server = types.SimpleNamespace(CLIENT_ICONS={1: "icon"})
        self.families = FAMILIES


def get(ctx, **params):
    params.setdefault("guild", "cave")
    query = {key: [str(value)] for key, value in params.items()}
    return apiv3.handle("/api/v3/guildbank", query, ctx)


class TheBank(unittest.TestCase):
    def test_route_is_registered(self):
        self.assertIn("/api/v3/guildbank", apiv3.ROUTES)

    def test_text_rows_carry_name_count_quality_tab_and_category(self):
        # Expected values derive from the two fixture items and TABS above.
        status, out = get(
            Ctx(
                items=[
                    item(0, 3, 100, "Sword"),
                    item(1, 0, 200, "Linen Cloth", 20, quality=1),
                ]
            )
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            set(out),
            {"generated_at", "version", "partial", "sources", "unknowns", "data"},
        )
        self.assertFalse(out["partial"])
        data = out["data"]
        self.assertEqual(data["guild"], "Cave")
        self.assertEqual(data["item_total"], 2)
        self.assertEqual(data["matched_in_read"], 2)
        self.assertIsNone(data["next_cursor"])
        self.assertEqual(
            [(t["tab"], t["name"], t["used_in_read"]) for t in data["tabs"]],
            [(0, "Gear", 1), (1, "Bags", 1)],
        )
        cloth = data["items"][1]
        self.assertEqual(cloth["name"], "Linen Cloth")
        self.assertEqual(cloth["count"], 20)
        self.assertEqual((cloth["quality"], cloth["quality_name"]), (1, "common"))
        self.assertEqual(
            (cloth["tab"], cloth["tab_name"], cloth["slot"]), (1, "Bags", 0)
        )
        self.assertTrue(cloth["category"])
        self.assertFalse(
            set(cloth) & {"guid", "item_guid", "owner", "creator", "depositor"}
        )

    def test_search_is_by_item_name_without_case(self):
        ctx = Ctx(
            items=[
                item(0, 0, 100, "Sword"),
                item(0, 1, 200, "Linen Cloth", 20),
                item(1, 0, 300, "Runecloth", 5),
            ]
        )
        status, out = get(ctx, q="CLOTH")
        self.assertEqual(status, 200)
        self.assertEqual(
            [r["name"] for r in out["data"]["items"]], ["Linen Cloth", "Runecloth"]
        )
        self.assertEqual(out["data"]["item_total"], 3)
        self.assertEqual(out["data"]["matched_in_read"], 2)

    def test_cursor_pages_with_no_repeat_or_skip(self):
        rows = [item(0, i, 100 + i, "Cloth %d" % i) for i in range(5)]
        seen, cursor = [], None
        for _ in range(4):
            params = {"q": "cloth", "limit": 2}
            if cursor:
                params["cursor"] = cursor
            status, out = get(Ctx(items=rows), **params)
            self.assertEqual(status, 200)
            seen += [r["entry"] for r in out["data"]["items"]]
            cursor = out["data"]["next_cursor"]
            if cursor is None:
                break
        self.assertEqual(seen, [100, 101, 102, 103, 104])

    def test_a_cursor_for_other_filters_is_refused_before_the_read(self):
        rows = [item(0, i, 100 + i, "Cloth %d" % i) for i in range(3)]
        _, out = get(Ctx(items=rows), q="cloth", limit=1)
        ctx = Ctx(items=rows)
        status, _ = get(ctx, q="sword", limit=1, cursor=out["data"]["next_cursor"])
        self.assertEqual(status, 400)
        self.assertEqual(ctx.read.asked, [])

    def test_a_tab_is_one_page_of_its_own_slots(self):
        """One bank tab, 98 slots, fits one page of at most 100 rows."""
        ctx = Ctx(
            items=[
                item(0, 3, 10, "Axe"),
                item(1, 0, 11, "Bag"),
                item(1, 9, 12, "Cloak"),
            ]
        )
        code, body = get(ctx, tab=1, limit=100)
        self.assertEqual(code, 200)
        data = body["data"]
        self.assertEqual([r["name"] for r in data["items"]], ["Bag", "Cloak"])
        self.assertEqual(data["matched_in_read"], 2)
        # The bank's own total and every tab's summary stay the whole bank's.
        self.assertEqual(data["item_total"], 3)
        self.assertEqual([t["tab"] for t in data["tabs"]], [0, 1])
        code, body = get(ctx, tab=1, q="cloak")
        self.assertEqual([r["name"] for r in body["data"]["items"]], ["Cloak"])

    def test_a_cursor_of_one_tab_is_refused_for_another(self):
        ctx = Ctx(items=[item(1, 0, 11, "Bag"), item(1, 9, 12, "Cloak")])
        cursor = get(ctx, tab=1, limit=1)[1]["data"]["next_cursor"]
        self.assertEqual(
            [r["name"] for r in get(ctx, tab=1, cursor=cursor)[1]["data"]["items"]],
            ["Cloak"],
        )
        self.assertEqual(get(ctx, tab=0, cursor=cursor)[0], 400)
        self.assertEqual(get(ctx, cursor=cursor)[0], 400)

    def test_a_tab_outside_the_bank_is_refused_before_the_read(self):
        for bad in ("-1", "6", "x", "\u0661", "01", "1.0"):
            ctx = Ctx()
            self.assertEqual(get(ctx, tab=bad)[0], 400, bad)
            self.assertEqual(ctx.read.asked, [])

    def test_bad_parameters_are_refused_before_the_read(self):
        bad = (
            {"limit": 0},
            {"limit": 101},
            {"limit": "-1"},
            {"limit": "two"},
            {"limit": "1.5"},
            {"limit": "\u00b2"},
            {"limit": "1" * 5000},
            {"q": "x" * 65},
            {"q": "a\x00b"},
            {"cursor": "not-a-cursor"},
            {"cursor": "x" * 300},
            {"guild": "x" * 65},
        )
        for params in bad:
            with self.subTest(params=params):
                ctx = Ctx()
                self.assertEqual(get(ctx, **params)[0], 400)
                self.assertEqual(ctx.read.asked, [])

    def test_a_repeated_parameter_is_refused(self):
        ctx = Ctx()
        status, _ = apiv3.handle(
            "/api/v3/guildbank", {"guild": ["cave"], "limit": ["1", "2"]}, ctx
        )
        self.assertEqual(status, 400)
        self.assertEqual(ctx.read.asked, [])

    def test_missing_and_outside_guilds(self):
        self.assertEqual(apiv3.handle("/api/v3/guildbank", {}, Ctx())[0], 400)
        ctx = Ctx()
        self.assertEqual(get(ctx, guild="adventurer union")[0], 404)
        self.assertEqual(ctx.read.asked, [])

    def test_an_unknown_quality_is_null_and_named_not_a_number(self):
        _, out = get(Ctx(items=[item(0, 0, 100, "Odd", quality=99)]))
        row = out["data"]["items"][0]
        self.assertIsNone(row["quality"])
        self.assertEqual(row["quality_name"], "unknown")
        self.assertIn("items.quality", out["unknowns"])

    def test_every_missing_row_fact_is_named_and_the_tab_purpose_kept(self):
        odd = item(0, 0, 100, "Odd", quality=99)
        odd["displayid"] = 999
        odd["item_class"] = None
        _, out = get(Ctx(items=[odd]))
        self.assertEqual(
            out["unknowns"], ["items.category", "items.icon", "items.quality"]
        )
        row = out["data"]["items"][0]
        self.assertIsNone(row["category"])
        self.assertIsNone(row["icon"])
        self.assertEqual(
            out["data"]["tabs"][0],
            {
                "tab": 0,
                "name": "Gear",
                "used_in_read": 1,
                "total": 98,
                "holds": "crafting materials for the corps: cloth, leather, "
                "ore, gems, lockboxes and recipes nobody can learn yet",
            },
        )

    def test_a_measured_empty_bank_is_empty_not_partial(self):
        status, out = get(Ctx(tabs=[], items=[]))
        self.assertEqual(status, 200)
        self.assertFalse(out["partial"])
        self.assertEqual(out["data"]["items"], [])
        self.assertEqual(out["data"]["item_total"], 0)

    def test_the_source_cap_is_named_rather_than_a_complete_bank(self):
        rows = [
            item(0, i % 98, 1000 + i, "I%d" % i) for i in range(v2bank.MAX_ITEMS + 1)
        ]
        _, out = get(Ctx(items=rows), limit=1)
        self.assertTrue(out["data"]["truncated"])
        self.assertTrue(out["partial"])
        self.assertIn("item_total", out["unknowns"])
        self.assertIsNone(out["data"]["item_total"])
        self.assertEqual(out["data"]["items_in_read"], v2bank.MAX_ITEMS)
        self.assertEqual(len(out["data"]["items"]), 1)

    def test_measured_full_bank_payload(self):
        tabs = [
            {"tab_id": t, "tab_name": "Tab %d" % t, "tab_icon": "x"}
            for t in range(v2bank.MAX_TABS)
        ]
        rows = [
            item(i // 98, i % 98, 1000 + i, "Item number %d" % i, count=5)
            for i in range(v2bank.MAX_ITEMS)
        ]
        ctx = Ctx(tabs=tabs, items=rows)
        v2_status, v2_out = v2bank.page({"guild": ["cave"]}, ctx)
        status, out = get(ctx)
        self.assertEqual((v2_status, status), (200, 200))
        self.assertFalse(out["data"]["truncated"])
        self.assertEqual(out["data"]["item_total"], v2bank.MAX_ITEMS)
        self.assertEqual(len(out["data"]["items"]), 50)
        v2_raw = json.dumps(v2_out, separators=(",", ":")).encode()
        v3_raw = json.dumps(out, separators=(",", ":")).encode()
        print(
            f"guildbank full-bank fixture ({v2bank.MAX_ITEMS} items, "
            f"{v2bank.MAX_TABS} tabs): v2 {len(v2_raw)} json bytes, "
            f"v3 page of 50 {len(v3_raw)} json bytes"
        )
        self.assertLess(len(v3_raw), len(v2_raw))

    def test_a_failed_source_is_null_with_no_exception_words(self):
        ctx = Ctx()

        def fail(*_args):
            raise RuntimeError("private database words")

        ctx.read = types.SimpleNamespace(must=fail, asked=[])
        status, out = get(ctx)
        self.assertEqual(status, 200)
        self.assertTrue(out["partial"])
        self.assertIsNone(out["data"]["items"])
        self.assertIsNone(out["data"]["item_total"])
        self.assertEqual(out["sources"]["guildbank"]["state"], "failed")
        self.assertNotIn("private database words", json.dumps(out))


if __name__ == "__main__":
    unittest.main()
