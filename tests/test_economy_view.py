"""The Economy view (app/views/economy.js), rendered under node from canned
reads: what it draws from the server's payloads and what it says when a
number is missing. The search provider's groups (app/searchv2.js) too.
"""

import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"


# The families and guilds /api/realm reports; app/families.js learns them
# before a view is drawn, as main.js does before the first route.
REALM = {
    "families": [{"key": "Grug", "names": ["Grug"]}, {"key": "Zug", "names": ["Zug"]}],
    "guilds": [
        {"name": "Cave", "family": "Grug"},
        {"name": "Bonkers", "family": "Zug"},
    ],
}


def learn(root):
    """The line that teaches the copied app the realm's families and guilds."""
    return "(await import(%s)).learn(%s);\n" % (
        json.dumps((root / "families.js").as_uri()),
        json.dumps(REALM),
    )


def render(script):
    """Run `script` with the app copied to a module package; V is the view."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "app"
        shutil.copytree(APP, root)
        (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        code = (
            "globalThis.window = {setTimeout: (f) => f()}; globalThis.location = {hash: '#/now'};\n"
            "globalThis.document = {querySelector: () => null, addEventListener() {}};\n"
            "%s"
            "const V = (await import(%s)).default;\n"
            "const S = await import(%s);\n"
            "function ctx(tab, query, reads) {\n"
            "  return {view: 'economy', section: 'economy', params: {tab}, query: query || {}, hash: '',\n"
            "    isPhone: false, get: (p) => (p in reads ? {data: reads[p], at: 1, error: null}"
            " : {data: undefined, at: 0, error: null, loading: true})};\n"
            "}\n%s"
        ) % (
            learn(root),
            json.dumps((root / "views" / "economy.js").as_uri()),
            json.dumps((root / "searchv2.js").as_uri()),
            script,
        )
        out = subprocess.run(
            [shutil.which("node"), "--input-type=module", "-e", code],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


LISTING = {
    "item": {
        "entry": 2589,
        "name": "Linen Cloth",
        "quality": 1,
        "icon": "inv_fabric_linen_01",
        "count": 20,
    },
    "owner": "Grug",
    "has_bid": False,
    "start": {"total": 150},
    "bid": {"total": 0},
    "buyout_label": None,
    "buyout": {"total": 0},
    "expires_at": None,
}


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheEconomyView(unittest.TestCase):
    def test_our_listings_are_a_table_and_cards(self):
        wealth = {
            "auctions": {
                "listings": [LISTING],
                "any": True,
                "tracked": False,
                "caveat": "Live only.",
            }
        }
        got = render(
            "const c = ctx('auction', {}, {'/api/wealth': {family: {}, auctions: %s}});\n"
            "console.log(JSON.stringify({reads: V.reads(c), html: V.render(c).s}));"
            % json.dumps(wealth["auctions"])
        )
        self.assertEqual(got["reads"], ["/api/wealth"])
        html = got["html"]
        self.assertIn('data-item="2589"', html)
        self.assertIn("eco-auc-table", html)
        self.assertIn("eco-auc-cards", html)
        self.assertIn("1s 50c", html)
        # No buyout is a fact, no expiry is not measured.
        self.assertIn(">none<", html)
        self.assertIn("not measured", html)

    def test_a_missing_purse_is_not_measured_never_zero(self):
        member = {
            "name": "Grug",
            "class": "Warrior",
            "present": True,
            "money": None,
            "room": {"percent": 50, "tone": ""},
            "capacity": {"used": 8, "slots": 16},
            "containers": [],
            "guild": "Cave",
        }
        payload = {
            "members": [member],
            "sides": [{"family": "Grug", "guild": "Cave", "names": ["Grug"]}],
            "family": {},
        }
        got = render(
            "const c = ctx('gold', {}, {'/api/wealth': %s});\nconsole.log(JSON.stringify(V.render(c).s));"
            % json.dumps(payload)
        )
        self.assertIn("not measured", got)
        self.assertNotIn(">0c<", got)
        self.assertIn("#/m/Grug/bags", got)

    def test_an_opened_trade_reads_its_crafts_for_the_family_in_the_url(self):
        got = render(
            "console.log(JSON.stringify([V.reads(ctx('trades', {family: 'zug', open: '197'}, {})),"
            " V.reads(ctx('trades', {open: '197'}, {})), V.reads(ctx('bank', {}, {}))]));"
        )
        self.assertEqual(got[0], ["/api/trades", "/api/trades?skill=197&family=Zug"])
        self.assertEqual(got[1], ["/api/trades"])
        self.assertEqual(
            got[2],
            ["/api/client/guildbank?name=Grug", "/api/client/guildbank?name=Zug"],
        )

    def test_each_trade_names_its_master_first_then_the_holders_by_skill(self):
        # #1095: the recipe route gives a new recipe's first copy to the
        # family's master of the trade and fans duplicates out. The trades page
        # says so: the master first with a badge, the rest by skill.
        trade = {
            "skill": 197,
            "name": "tailoring",
            "held": True,
            "holders": [
                {"who": "Bork", "value": 40},
                {"who": "Ugga", "value": 225},
                {"who": "Og", "value": 150},
            ],
            "assigned": ["Og"],
            "missing": [],
            "missing_count": 0,
            "trainer_line": "trained",
        }
        payload = {"family": "Grug", "line": "Grug", "trades": [trade]}
        got = render(
            "console.log(JSON.stringify(V.render(ctx('trades', {}, {'/api/trades': %s})).s));"
            % json.dumps(payload)
        )
        start = got.index('class="eco-hierarchy"')
        row = got[start : got.index("</div>", start)]
        self.assertLess(row.index("Og"), row.index("Ugga"))
        self.assertLess(row.index("Ugga"), row.index("Bork"))
        self.assertEqual(row.count(">Master<"), 1)
        self.assertLess(row.index(">Master<"), row.index("Ugga"))
        self.assertIn("first copy to the master, duplicates fan out", row)
        # The public repo's rule: what the page prints is plain ASCII.
        self.assertTrue(row.isascii(), row)

    def test_the_guild_bank_picks_the_guild_in_the_url(self):
        cave = {
            "guild": "Cave",
            "money": {"gold": 1, "silver": 0, "copper": 0},
            "tabs": [
                {
                    "tab": 0,
                    "name": "Materials",
                    "used": 1,
                    "total": 98,
                    "cells": [
                        None,
                        {
                            "entry": 7909,
                            "name": "Aquamarine",
                            "quality": 2,
                            "icon": "x",
                            "count": 20,
                        },
                    ],
                }
            ],
        }
        bonk = {
            "guild": "Bonkers",
            "money": {"gold": 0, "silver": 0, "copper": 0},
            "tabs": [],
            "note": "the guild has not bought a bank tab yet.",
        }
        reads = {
            "/api/client/guildbank?name=Grug": cave,
            "/api/client/guildbank?name=Zug": bonk,
        }
        got = render(
            "const r = %s;\nconsole.log(JSON.stringify([V.render(ctx('bank', {}, r)).s, V.render(ctx('bank', {guild: 'bonkers'}, r)).s]));"
            % json.dumps(reads)
        )
        self.assertIn('data-item="7909"', got[0])
        self.assertIn(">20<", got[0])
        self.assertIn("has not bought a bank tab", got[1])
        self.assertNotIn("data-item", got[1])

    def test_the_app_loads_the_realm_search(self):
        main = (APP / "main.js").read_text(encoding="utf-8")
        self.assertIn('import "./searchv2.js";', main)
        self.assertIn("addProvider(", (APP / "searchv2.js").read_text(encoding="utf-8"))

    def test_search_hits_link_where_the_brief_says(self):
        payload = {
            "members": [
                {
                    "name": "Grug",
                    "level": 42,
                    "class": "Warrior",
                    "guild": "Cave",
                    "online": True,
                }
            ],
            "items": [
                {"entry": 2589, "name": "Linen Cloth", "quality": 1, "item_level": 5}
            ],
            "quests": [
                {"quest": 83, "title": "Red Linen Goods", "holders": ["Bork", "Og"]}
            ],
            "dungeons": [{"map": 36, "name": "The Deadmines", "guild": "Bonkers"}],
            "runs": [
                {
                    "id": 424,
                    "guild": "Cave",
                    "place": "The Deadmines",
                    "state": "inside",
                    "when": "",
                }
            ],
        }
        got = render("console.log(JSON.stringify(S.groups(%s)));" % json.dumps(payload))
        by = {g["label"]: g["rows"][0] for g in got}
        self.assertEqual(by["Members"]["href"], "#/m/Grug")
        self.assertEqual(by["Items"]["item"], 2589)
        self.assertEqual(by["Quests"]["href"], "#/quests/83")
        self.assertEqual(by["Dungeons"]["href"], "#/guilds/bonkers/runs")
        self.assertEqual(by["Runs"]["href"], "#/runs/424")


def purse(name, percent, total):
    return {
        "name": name,
        "class": "Warrior",
        "present": True,
        "money": {"total": total},
        "room": {"percent": percent, "tone": "warn" if percent >= 85 else ""},
        "capacity": {"used": 10, "slots": 16},
        "containers": [],
        "guild": "Cave",
    }


def gold_payload(members):
    return {
        "members": members,
        "sides": [
            {
                "family": "Grug",
                "guild": "Cave",
                "names": [m["name"] for m in members],
            }
        ],
        "family": {
            "money": {"total": 140100},
            "vendor": {"total": 300},
            "present": len(members),
        },
        "saved_note": "Saved.",
    }


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheGoldTabOrder(unittest.TestCase):
    def draw(self, payload):
        got = render(
            "const c = ctx('gold', {}, {'/api/wealth': %s});\n"
            "console.log(JSON.stringify(V.render(c).s));" % json.dumps(payload)
        )
        return got

    def test_totals_first_then_the_worst_bags_then_the_grid(self):
        html = self.draw(
            gold_payload(
                [
                    purse("Grug", 92, 50000),
                    purse("Bork", 40, 90000),
                    purse("Ugga", 88, 100),
                ]
            )
        )
        self.assertLess(
            html.index('class="eco-totals"'), html.index("Bags needing attention")
        )
        self.assertLess(
            html.index("Bags needing attention"), html.index('class="eco-bags"')
        )
        attention = html[
            html.index("Bags needing attention") : html.index("Junk waiting")
        ]
        self.assertLess(attention.index("Grug"), attention.index("Ugga"))
        self.assertNotIn("Bork", attention)

    def test_the_vendor_block_is_titled_by_the_junk_not_a_route(self):
        html = self.draw(gold_payload([purse("Grug", 40, 100)]))
        self.assertIn("Junk waiting for a vendor", html)
        self.assertNotIn("Vendor route", html)

    def test_the_rich_list_caps_at_five_with_the_rest_folded(self):
        members = [purse("M%d" % i, 10, (7 - i) * 10000) for i in range(7)]
        html = self.draw(gold_payload(members))
        rich = html[html.index("Purses, richest first") :]
        self.assertIn("2 more purses", rich)
        self.assertLess(rich.index("2 more purses"), rich.index("M6"))


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheAuctionCards(unittest.TestCase):
    def draw(self, listing):
        wealth = {"auctions": {"listings": [listing], "any": True, "tracked": True}}
        got = render(
            "const c = ctx('auction', {}, {'/api/wealth': {family: {}, auctions: %s}});\n"
            "console.log(JSON.stringify(V.render(c).s));"
            % json.dumps(wealth["auctions"])
        )
        return got[got.index("eco-auc-cards") :]

    def listing(self, expires_in):
        import time

        return {
            "item": {
                "entry": 2589,
                "name": "Linen Cloth",
                "quality": 1,
                "icon": "inv_fabric_linen_01",
                "count": 20,
            },
            "owner": "Grug",
            "has_bid": True,
            "start": {"total": 100},
            "bid": {"total": 150},
            "buyout_label": "2g",
            "buyout": {"total": 20000},
            "expires_at": time.time() + expires_in,
        }

    def test_the_buyout_leads_the_card_and_the_seller_links(self):
        cards = self.draw(self.listing(7200))
        self.assertIn('class="eco-gold eco-auc-buy"', cards)
        self.assertIn(">2g 00s<", cards)
        self.assertIn('href="#/m/Grug"', cards)

    def test_time_left_under_an_hour_warns(self):
        cards = self.draw(self.listing(1800))
        self.assertIn('data-gt="warn"', cards)
        cards = self.draw(self.listing(7200))
        self.assertNotIn('data-gt="warn"', cards)


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheTradesSections(unittest.TestCase):
    def test_anchor_row_and_sections_two_to_six_behind_folds(self):
        trade = {
            "skill": 197,
            "name": "tailoring",
            "held": True,
            "holders": [{"who": "Og", "value": 150}],
            "assigned": ["Og"],
            "missing": [],
            "missing_count": 0,
            "trainer_line": "trained",
        }
        payload = {"family": "Grug", "line": "Grug", "trades": [trade]}
        got = render(
            "console.log(JSON.stringify(V.render(ctx('trades', {}, {'/api/trades': %s})).s));"
            % json.dumps(payload)
        )
        self.assertIn('class="eco-anchors"', got)
        for n in ("02", "03", "04", "05", "06"):
            self.assertIn('data-jump="trades-%s"' % n, got)
            self.assertIn('data-fold="trades|%s"' % n, got)
            self.assertIn('id="trades-%s"' % n, got)
        self.assertIn('class="eco-hierarchy"', got)


def extract_summary(rendered_html):
    match = re.search(r'<p class="summary[^"]*"[^>]*>(.*?)</p>', rendered_html)
    if not match:
        raise AssertionError("missing page-head summary")
    return match.group(1)


def extract_tone(rendered_html):
    match = re.search(
        r'<p class="summary[^"]*"(?:\s+data-tone="([^"]+)")?>', rendered_html
    )
    if not match:
        raise AssertionError("missing page-head summary")
    return match.group(1) or ""


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheEconomySummaries(unittest.TestCase):
    def draw_header(self, tab, reads, query=None):
        got = render(
            "const c = ctx(%s, %s, %s);\nconsole.log(JSON.stringify(V.render(c).s));"
            % (json.dumps(tab), json.dumps(query or {}), json.dumps(reads))
        )
        summary = extract_summary(got)
        self.assertTrue(summary.isascii(), summary)
        self.assertNotIn("--", summary)
        return summary, extract_tone(got)

    def draw_summary(self, tab, reads, query=None):
        return self.draw_header(tab, reads, query)[0]

    def test_gold_summary_uses_family_finding_and_warns_on_alarm(self):
        plain = gold_payload([purse("Grug", 40, 100)])
        plain["family"]["finding"] = {
            "lead": "Fourteen free slots across the family",
            "detail": "50 of 64 slots taken.",
            "tone": "plain",
        }
        s_plain, t_plain = self.draw_header("gold", {"/api/wealth": plain})
        self.assertIn("Fourteen free slots across the family.", s_plain)
        self.assertIn("50 of 64 slots taken.", s_plain)
        self.assertNotIn("eco-summary-warn", s_plain)
        self.assertEqual(t_plain, "ok")

        alarm = gold_payload([purse("Grug", 100, 100)])
        alarm["family"]["finding"] = {
            "lead": "No free slot anywhere in the family",
            "detail": "64 of 64 slots taken.",
            "tone": "alarm",
        }
        s_alarm, t_alarm = self.draw_header("gold", {"/api/wealth": alarm})
        self.assertIn("eco-summary-warn", s_alarm)
        self.assertIn("No free slot anywhere in the family.", s_alarm)
        self.assertEqual(t_alarm, "bad")

    def test_gold_summary_reports_loading_and_unmeasured_without_inventing_zero(self):
        s_load = self.draw_summary("gold", {})
        self.assertIn("Reading purses and bags.", s_load)
        self.assertNotIn("0", s_load)

        unmeasured = gold_payload([purse("Grug", 40, 100)])
        s_unm = self.draw_summary("gold", {"/api/wealth": unmeasured})
        self.assertIn("not measured", s_unm)
        self.assertNotIn("0", s_unm)

    def test_auction_summary_reports_listings_bids_and_expiring_never_bag_finding(self):
        import time

        now = time.time()
        finding = {
            "lead": "No free slot anywhere in the family",
            "detail": "64 of 64 slots taken.",
            "tone": "alarm",
        }
        listings = [
            {
                **LISTING,
                "has_bid": True,
                "bid": {"total": 150},
                "expires_at": now + 2100,
            },
            {
                **LISTING,
                "has_bid": False,
                "expires_at": now + 7200,
            },
            {
                **LISTING,
                "has_bid": False,
                "expires_at": now + 10800,
            },
        ]
        payload = {
            "family": {"finding": finding},
            "auctions": {"listings": listings, "any": True, "tracked": True},
        }
        s = self.draw_summary("auction", {"/api/wealth": payload})
        self.assertNotIn("free slot", s)
        self.assertNotIn("64 of 64", s)
        self.assertIn("3 active family listings, 1 with a bid.", s)
        self.assertIn('class="eco-summary-warn"', s)
        self.assertIn("1 listing expires in 35m.", s)

    def test_auction_summary_handles_multiple_expiring_empty_loading_and_unmeasured(
        self,
    ):
        import time

        now = time.time()
        two_expiring = {
            "family": {
                "finding": {"lead": "Ten free slots", "detail": "6 of 16 taken."}
            },
            "auctions": {
                "listings": [
                    {**LISTING, "has_bid": True, "expires_at": now + 900},
                    {**LISTING, "has_bid": True, "expires_at": now + 1800},
                ],
                "any": True,
                "tracked": True,
            },
        }
        s_two = self.draw_summary("auction", {"/api/wealth": two_expiring})
        self.assertIn("2 active family listings, 2 with bids.", s_two)
        self.assertIn("2 listings expire under 1h.", s_two)
        self.assertIn("eco-summary-warn", s_two)
        self.assertNotIn("free slots", s_two)

        empty_payload = {
            "family": {
                "finding": {"lead": "Ten free slots", "detail": "6 of 16 taken."}
            },
            "auctions": {
                "listings": [],
                "any": False,
                "empty": {"lead": "Nobody has listed anything yet."},
            },
        }
        s_empty = self.draw_summary("auction", {"/api/wealth": empty_payload})
        self.assertIn("Nobody has listed anything yet.", s_empty)
        self.assertNotIn("free slots", s_empty)

        s_load = self.draw_summary("auction", {})
        self.assertIn("Reading auction listings.", s_load)
        self.assertNotIn("0", s_load)

        s_unm = self.draw_summary("auction", {"/api/wealth": {"family": {}}})
        self.assertIn("not measured", s_unm)
        self.assertNotIn("0", s_unm)

    def test_trades_summary_tracks_selected_family_gaps_learnable_and_missing(self):
        grug_fam = {
            "family": "Grug",
            "heading": "Cave",
            "line": "Cave trades",
            "gaps": [{"name": "alchemy"}],
            "goal": {
                "professions": [
                    {"skill": 197, "name": "tailoring", "counts": {"learnable": 3}}
                ]
            },
            "trades": [
                {
                    "skill": 197,
                    "name": "tailoring",
                    "held": True,
                    "holders": [{"who": "Og", "value": 150, "max": 225}],
                    "missing_count": 5,
                    "missing": [],
                    "trainer_line": "trained",
                }
            ],
        }
        zug_fam = {
            "family": "Zug",
            "heading": "Bonkers",
            "line": "Bonkers trades",
            "gaps": [],
            "goal": {
                "professions": [
                    {"skill": 164, "name": "blacksmithing", "counts": {"learnable": 0}}
                ]
            },
            "trades": [
                {
                    "skill": 164,
                    "name": "blacksmithing",
                    "held": True,
                    "holders": [{"who": "Zug", "value": 100, "max": 150}],
                    "missing_count": 0,
                    "missing": [],
                    "trainer_line": "trained",
                }
            ],
        }
        payload = {**grug_fam, "families": [grug_fam, zug_fam]}

        s_grug = self.draw_summary("trades", {"/api/trades": payload})
        self.assertIn("Cave:", s_grug)
        self.assertIn("eco-summary-warn", s_grug)
        self.assertIn("1 unheld trade, 3 crafts ready to learn now.", s_grug)
        self.assertIn("5 missing recipes.", s_grug)

        s_zug = self.draw_summary(
            "trades", {"/api/trades": payload}, query={"family": "zug"}
        )
        self.assertIn("Bonkers:", s_zug)
        self.assertNotIn("eco-summary-warn", s_zug)
        self.assertIn("all trades held, all listed recipes known.", s_zug)

    def test_trades_summary_handles_empty_loading_and_unmeasured(self):
        s_load = self.draw_summary("trades", {})
        self.assertIn("Reading family trades.", s_load)
        self.assertNotIn("0", s_load)

        s_empty = self.draw_summary(
            "trades",
            {
                "/api/trades": {
                    "family": "Grug",
                    "trades": [],
                    "gaps": [],
                    "empty_note": "no trades recorded yet",
                }
            },
        )
        self.assertIn("No trades recorded yet.", s_empty)

        s_unm = self.draw_summary("trades", {"/api/trades": {"family": "Grug"}})
        self.assertIn("not measured", s_unm)
        self.assertNotIn("0", s_unm)

    def test_professions_summary_reports_active_capped_and_unheld_trades(self):
        payload = {
            "families": [
                {
                    "family": "Grug",
                    "trades": [
                        {
                            "name": "tailoring",
                            "holders": [
                                {"who": "Og", "value": 225, "max": 225},
                                {"who": "Bork", "value": 100, "max": 150},
                            ],
                        },
                        {"name": "alchemy", "holders": []},
                    ],
                },
                {
                    "family": "Zug",
                    "trades": [
                        {
                            "name": "tailoring",
                            "holders": [{"who": "Zug", "value": 150, "max": 225}],
                        },
                        {"name": "alchemy", "holders": []},
                    ],
                },
            ]
        }
        s = self.draw_summary("professions", {"/api/trades": payload})
        self.assertIn("3 active crafters across 1 trade.", s)
        self.assertIn("eco-summary-warn", s)
        self.assertIn("1 crafter capped at current training max, 1 unheld trade.", s)

        clean_payload = {
            "families": [
                {
                    "family": "Grug",
                    "trades": [
                        {
                            "name": "tailoring",
                            "holders": [{"who": "Bork", "value": 100, "max": 150}],
                        }
                    ],
                }
            ]
        }
        s_clean = self.draw_summary("professions", {"/api/trades": clean_payload})
        self.assertEqual(s_clean, "1 active crafter across 1 trade.")
        self.assertNotIn("eco-summary-warn", s_clean)

    def test_professions_summary_handles_empty_loading_and_unmeasured(self):
        s_load = self.draw_summary("professions", {})
        self.assertIn("Reading crafter skill levels.", s_load)
        self.assertNotIn("0", s_load)

        s_empty = self.draw_summary("professions", {"/api/trades": {"trades": []}})
        self.assertIn("No crafters recorded across guilds.", s_empty)

        s_unm, t_unm = self.draw_header(
            "professions", {"/api/trades": {"family": "Grug"}}
        )
        self.assertIn("not measured", s_unm)
        self.assertNotIn("0", s_unm)
        self.assertEqual(t_unm, "")

    def test_bank_summary_reports_tones_and_loading(self):
        s_load, t_load = self.draw_header("bank", {})
        self.assertIn("Reading guild bank.", s_load)
        self.assertEqual(t_load, "")

        warn_bank = {
            "guild": "Cave",
            "tabs": [{"name": "Herbs", "used": 95, "total": 98, "slots": []}],
        }
        s_warn, t_warn = self.draw_header(
            "bank", {"/api/client/guildbank?name=Grug": warn_bank}
        )
        self.assertIn("Cave vault: 95 stacks across 1 tab.", s_warn)
        self.assertEqual(t_warn, "warn")

        ok_bank = {
            "guild": "Cave",
            "tabs": [{"name": "Herbs", "used": 20, "total": 98, "slots": []}],
        }
        s_ok, t_ok = self.draw_header(
            "bank", {"/api/client/guildbank?name=Grug": ok_bank}
        )
        self.assertIn("Cave vault: 20 stacks across 1 tab.", s_ok)
        self.assertEqual(t_ok, "ok")


if __name__ == "__main__":
    unittest.main()
