"""The Economy preview at #/next/economy: one v3 read per screen.

Router and view are the public seams, run under node like the other app
tests. Fixtures are synthetic and follow apiv3/economy.py and
apiv3/guildbank.py. Totals are one screen; a guild bank is a lazy second
screen, never a second read on the totals screen.
"""

import json
import pathlib
import re
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
AT = 1700000000


def guild(name="Alphaguild", **over):
    row = {
        "name": name,
        "members": 40,
        "purse_copper": 1234567,
        "bank_money_copper": 50000,
        "bank": {"tabs": 2, "stacks": 31},
        "auctions": {
            "live_listings": 5,
            "listings_with_bid": 2,
            "live_bids": 1,
            "completed_sales": None,
        },
        "trades": {
            "trades_held": 1,
            "holdings": 3,
            "professions": [
                {
                    "skill": 171,
                    "name": "Alchemy",
                    "holders": 3,
                    "best_skill": 300,
                    "capped_holders": 1,
                }
            ],
        },
    }
    row.update(over)
    return row


def envelope(data, **over):
    row = {
        "generated_at": AT,
        "version": "x",
        "partial": False,
        "sources": {"guilds": {"state": "ok", "checked_at": AT}},
        "unknowns": [],
        "data": data,
    }
    row.update(over)
    return row


def totals(**over):
    return envelope(
        {
            "guilds": [guild()],
            "skill_cap": 300,
            "basis": {
                "purse": "saved character money for current guild members",
                "auctions": "live rows only; completed sales are not recorded",
                "trades": "saved profession skills for current guild members",
            },
        },
        **over,
    )


def bank(**over):
    data = {
        "guild": "Alphaguild",
        "tabs": [{"tab": 0, "name": "Main", "used_in_read": 2, "total": 98}],
        "items": [
            {
                "tab": 0,
                "tab_name": "Main",
                "slot": 1,
                "entry": 2589,
                "name": "Linen <Cloth>",
                "count": 20,
                "quality": 1,
                "quality_name": "common",
                "category": "cloth",
                "icon": None,
            }
        ],
        "item_total": 31,
        "items_in_read": 31,
        "matched_in_read": 31,
        "truncated": False,
        "next_cursor": "abc_DEF-123",
    }
    data.update(over.pop("data", {}))
    return envelope(data, **over)


def stack(slot, name="Runecloth", entry=14047, count=20, **over):
    row = {
        "tab": 0,
        "tab_name": "Main",
        "slot": slot,
        "entry": entry,
        "name": name,
        "count": count,
        "quality": 1,
        "quality_name": "common",
        "category": "Cloth",
        "icon": "inv_fabric_purplefire_01",
    }
    row.update(over)
    return row


def slots(out):
    """The class of every slot the grid draws, in order."""
    grid = out.split('class="ne-slots"', 1)[1].split("</section>", 1)[0]
    return re.findall(r'class="ne-slot ([^"]+)"', grid)


def render(params=None, query=None, payloads=None, **read_over):
    reads = {}
    for path, payload in (payloads or {"/api/v3/economy": totals()}).items():
        read = {
            "data": payload,
            "at": 1,
            "error": None,
            "failures": 0,
            "loading": False,
            "saved": False,
        }
        read.update(read_over)
        reads[path] = read
    script = (
        "const reads = %s; const asked = [];\n"
        "const ctx = { params: %s, query: %s,"
        " get: (k) => { asked.push(k); return reads[k]; } };\n"
        "console.log(JSON.stringify({markup: M.default.render(ctx).s, asked,"
        " reads: M.default.reads(ctx), css: M.default.css}));"
    ) % (json.dumps(reads), json.dumps(params or {}), json.dumps(query or {}))
    return node_module("views/nexteconomy.js", script)


BANK_PATH = "/api/v3/guildbank?guild=alphaguild&tab=0&limit=100"
SEARCH_PATH = "/api/v3/guildbank?guild=alphaguild&limit=50"


@needs_node
class Preview(unittest.TestCase):
    def test_route_is_separate_and_current_economy_stays(self):
        got = node_module(
            "router.js",
            """
console.log(JSON.stringify({sections: M.SECTIONS, routes:
 ["#/next/economy", "#/next/economy/alphaguild",
  "#/next/economy/alphaguild/extra", "#/economy", "#/economy/bank",
  "#/operator"].map((h) => M.resolve(M.parse(h)))}));
""",
        )
        self.assertNotIn("next", got["sections"])
        self.assertEqual(got["routes"][0]["view"], "nexteconomy")
        self.assertEqual(got["routes"][1]["params"], {"guild": "alphaguild"})
        self.assertEqual(got["routes"][2]["view"], "notfound")
        self.assertEqual(got["routes"][3]["view"], "economy")
        self.assertEqual(got["routes"][4]["view"], "economy")
        self.assertEqual(got["routes"][5]["view"], "operator")

    def test_totals_are_one_read_with_a_lazy_bank_link(self):
        # 1234567 copper = 123g 45s 67c; expected strings derive from guild().
        got = render()
        out = got["markup"]
        self.assertEqual(got["reads"], ["/api/v3/economy"])
        self.assertEqual(set(got["asked"]), {"/api/v3/economy"})
        self.assertIn("123g", out)
        self.assertIn("Alchemy", out)
        self.assertIn("completed sales", out)
        self.assertIn("not measured", out)
        self.assertIn('href="#/next/economy/alphaguild"', out)

    def test_bank_is_one_capped_read_in_text_with_cursor(self):
        got = render({"guild": "alphaguild"}, payloads={BANK_PATH: bank()})
        out = got["markup"]
        self.assertEqual(got["reads"], [BANK_PATH])
        self.assertEqual(set(got["asked"]), {BANK_PATH})
        self.assertIn("Linen &lt;Cloth&gt;", out)
        self.assertNotIn("Linen <Cloth>", out)
        self.assertIn("20", out)
        self.assertIn("common", out)
        self.assertIn("Main", out)
        self.assertIn("cursor=abc_DEF-123", out)
        self.assertIn('href="#/next/economy"', out)
        self.assertIn("maxlength", out)

    def test_bank_search_and_cursor_ride_the_one_read(self):
        path = SEARCH_PATH + "&q=linen%20cloth&cursor=abc_DEF-123"
        got = render(
            {"guild": "alphaguild"},
            {"q": "linen cloth", "cursor": "abc_DEF-123"},
            {path: bank(data={"next_cursor": None})},
        )
        self.assertEqual(got["reads"], [path])
        self.assertNotIn("Next page", got["markup"])
        bad = render(
            {"guild": "alphaguild"},
            {"cursor": "not a cursor!"},
            {BANK_PATH: bank()},
        )
        self.assertEqual(bad["reads"], [BANK_PATH])

    def test_truncated_and_failed_bank_never_invent_a_total(self):
        payload = bank(
            partial=True,
            sources={"guildbank": {"state": "partial", "checked_at": AT}},
            data={"item_total": None, "truncated": True, "next_cursor": None},
        )
        out = render({"guild": "alphaguild"}, payloads={BANK_PATH: payload})["markup"]
        self.assertIn("Some data is missing", out)
        self.assertIn("beyond the read cap", out)
        self.assertIn("31 in this read", out)
        failed = bank(
            partial=True,
            sources={"guildbank": {"state": "failed", "checked_at": AT}},
            data={
                "tabs": None,
                "items": None,
                "item_total": None,
                "items_in_read": None,
                "matched_in_read": None,
                "truncated": None,
                "next_cursor": None,
            },
        )
        out = render({"guild": "alphaguild"}, payloads={BANK_PATH: failed}, saved=True)[
            "markup"
        ]
        self.assertIn("Saved copy", out)
        self.assertIn("not measured", out)
        self.assertNotIn("empty", out.lower())

    def test_a_tab_is_drawn_as_its_slots(self):
        """Each slot at its own place, in its quality's frame, the rest free."""
        items = [
            stack(1),
            stack(4, "Dreadblade", 9999, 1, quality=4, quality_name="epic"),
        ]
        payload = bank(data={"items": items, "next_cursor": None})
        payload["data"]["tabs"] = [
            {"tab": 0, "name": "Main", "used_in_read": 2, "total": 6},
            {"tab": 1, "name": "Later", "used_in_read": 0, "total": 6},
        ]
        out = render({"guild": "alphaguild"}, payloads={BANK_PATH: payload})["markup"]
        self.assertEqual(
            slots(out), ["ne-free", "q1", "ne-free", "ne-free", "q4", "ne-free"]
        )
        self.assertIn("2 of 6 slots used, 4 free", out)
        # Every item is also words and a link, so the picture is not read out.
        self.assertIn('class="ne-slots" aria-hidden="true"', out)
        self.assertIn("epic", out)
        self.assertIn('href="#/next/economy/alphaguild?tab=1"', out)

    def test_the_tab_in_the_address_is_the_tab_that_is_read(self):
        path = "/api/v3/guildbank?guild=alphaguild&tab=1&limit=100"
        got = render({"guild": "alphaguild"}, {"tab": "1"}, {path: bank()})
        self.assertEqual(got["reads"], [path])
        self.assertIn("No such tab", got["markup"])
        got = render({"guild": "alphaguild"}, {"tab": "x"}, {BANK_PATH: bank()})
        self.assertEqual(got["reads"], [BANK_PATH])

    def test_stacks_of_one_item_are_one_line_and_an_unknown_count_no_sum(self):
        items = [stack(0), stack(1, count=5)]
        items += [stack(2, "Felcloth", 14256, 3), stack(3, "Felcloth", 14256, None)]
        out = render(
            {"guild": "alphaguild"}, payloads={BANK_PATH: bank(data={"items": items})}
        )["markup"]
        lines = re.findall(r'<li class="ne-row.*?</li>', out)
        self.assertEqual(len(lines), 2)
        by_name = {("Felcloth" if "Felcloth" in x else "Runecloth"): x for x in lines}
        self.assertIn("x25<", by_name["Runecloth"])
        self.assertIn("not measured", by_name["Felcloth"])

    def test_a_capped_read_draws_no_free_slot(self):
        payload = bank(data={"item_total": None, "truncated": True})
        out = render({"guild": "alphaguild"}, payloads={BANK_PATH: payload})["markup"]
        self.assertNotIn("ne-slot", out)
        self.assertNotIn(" free", out)

    def test_a_skill_bar_is_measured_against_the_servers_cap(self):
        payload = totals()
        trades = payload["data"]["guilds"][0]["trades"]["professions"]
        trades[0]["best_skill"] = 150
        out = render(payloads={"/api/v3/economy": payload})["markup"]
        self.assertIn('style="width:50%"', out)
        trades[0]["best_skill"] = None
        out = render(payloads={"/api/v3/economy": payload})["markup"]
        self.assertNotIn("width:", out)

    def test_null_totals_are_not_zero(self):
        payload = totals(
            partial=True,
            sources={"bank": {"state": "failed", "checked_at": AT}},
        )
        payload["data"]["guilds"] = [
            guild(
                members=None,
                purse_copper=None,
                bank_money_copper=None,
                bank=None,
                auctions=None,
                trades=None,
            )
        ]
        out = render(payloads={"/api/v3/economy": payload})["markup"]
        self.assertIn("Some data is missing", out)
        self.assertNotIn("0c", out)
        self.assertNotIn("0 members", out)

    def test_css_targets_and_copy(self):
        css = (HERE / "app/views/nexteconomy.css").read_text()
        js = (HERE / "app/views/nexteconomy.js").read_text()
        self.assertIn("min-height: 44px", css)
        self.assertIn("min-width: 0", css)
        self.assertTrue(all(ord(c) < 128 for c in js + css))
        self.assertNotIn("/api/v2/", js)
        self.assertNotIn("operator", js.lower())


if __name__ == "__main__":
    unittest.main()
