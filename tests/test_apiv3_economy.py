"""GET /api/v3/economy: guild totals first, without the broad payloads.

Run at the route seam against the in-memory realm reader, keyed by the
module's own aggregate statements. The rows are what MySQL aggregation
returns, including a Decimal sum, never a copy of the answer.
"""

import gzip
import json
import logging
import pathlib
import sys
import types
import unittest
from decimal import Decimal

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    import realmread
    from apiv3 import economy
    from test_apiv2_guilds import FAMILIES


def setUpModule():
    logging.getLogger("apiv3.economy").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.economy").disabled = False


GUILDS = [
    {
        "guildid": 7,
        "name": "Cave",
        "bank_money": 50000,
        "members": 3,
        "measured_members": 3,
        "purse_copper": Decimal(123456),
    },
    {
        "guildid": 8,
        "name": "Bonkers",
        "bank_money": 0,
        "members": 2,
        "measured_members": 2,
        "purse_copper": Decimal(700),
    },
]


class Ctx:
    def __init__(self, sections=None):
        answers = {
            economy.GUILDS_SQL: GUILDS,
            economy.BANK_TABS_SQL: [{"guildid": 7, "tabs": 2}],
            economy.BANK_STACKS_SQL: [{"guildid": 7, "stacks": 3}],
            economy.AUCTION_LISTINGS_SQL: [
                {"guildid": 7, "listings": 2, "with_bid": Decimal(1)}
            ],
            economy.AUCTION_BIDS_SQL: [{"guildid": 7, "bids": 1}],
            economy.PROFESSIONS_SQL: [
                {
                    "guildid": 7,
                    "skill": 171,
                    "holders": 2,
                    "best": 300,
                    "capped": Decimal(1),
                },
                {
                    "guildid": 7,
                    "skill": 186,
                    "holders": 1,
                    "best": 225,
                    "capped": Decimal(0),
                },
            ],
        }
        answers.update(sections or {})
        self.read = realmread.Memory(answers)
        self.server = types.SimpleNamespace()
        self.families = FAMILIES
        self.shared = None


def get(ctx=None):
    return apiv3.handle("/api/v3/economy", {}, ctx or Ctx())


class TheTotals(unittest.TestCase):
    def test_totals_come_first_for_every_family_guild(self):
        # Expected totals come directly from GUILDS and Ctx fixture rows above.
        status, out = get()
        self.assertEqual(status, 200)
        self.assertEqual(
            set(out),
            {"generated_at", "version", "partial", "sources", "unknowns", "data"},
        )
        # classic.py: professions stop at 300 on a level-60 world.
        self.assertEqual(out["data"]["skill_cap"], 300)
        cave, bonkers = out["data"]["guilds"]
        self.assertEqual(cave["name"], "Cave")
        self.assertEqual(cave["members"], 3)
        self.assertEqual(cave["purse_copper"], 123456)
        self.assertEqual(cave["bank_money_copper"], 50000)
        self.assertEqual(cave["bank"], {"tabs": 2, "stacks": 3})
        self.assertEqual(
            cave["auctions"],
            {
                "live_listings": 2,
                "listings_with_bid": 1,
                "live_bids": 1,
                "completed_sales": None,
            },
        )
        self.assertEqual(cave["trades"]["trades_held"], 2)
        self.assertEqual(cave["trades"]["holdings"], 3)
        self.assertEqual(
            cave["trades"]["professions"],
            [
                {
                    "skill": 171,
                    "name": "Alchemy",
                    "holders": 2,
                    "best_skill": 300,
                    "capped_holders": 1,
                },
                {
                    "skill": 186,
                    "name": "Mining",
                    "holders": 1,
                    "best_skill": 225,
                    "capped_holders": 0,
                },
            ],
        )
        # A grouped read that answered with no row for a guild measured
        # zero there. That is different from a read that failed.
        self.assertEqual(bonkers["bank"], {"tabs": 0, "stacks": 0})
        self.assertEqual(bonkers["auctions"]["live_listings"], 0)
        self.assertEqual(bonkers["trades"]["professions"], [])
        self.assertIn("guilds.auctions.completed_sales", out["unknowns"])
        self.assertFalse(out["partial"])
        json.dumps(out)


class TheHonesty(unittest.TestCase):
    def test_a_failed_section_is_null_and_the_rest_still_answers(self):
        ctx = Ctx({economy.AUCTION_LISTINGS_SQL: RuntimeError("private words")})
        status, out = get(ctx)
        self.assertEqual(status, 200)
        self.assertTrue(out["partial"])
        self.assertEqual(out["sources"]["auctions"]["state"], "failed")
        self.assertEqual(out["sources"]["bank"]["state"], "ok")
        self.assertIsNone(out["data"]["guilds"][0]["auctions"])
        self.assertEqual(out["data"]["guilds"][0]["purse_copper"], 123456)
        self.assertIn("guilds.auctions", out["unknowns"])
        self.assertNotIn("private words", json.dumps(out))

    def test_an_unmeasured_member_nulls_the_purse_not_shrinks_it(self):
        rows = [dict(GUILDS[0], measured_members=2), GUILDS[1]]
        _, out = get(Ctx({economy.GUILDS_SQL: rows}))
        self.assertIsNone(out["data"]["guilds"][0]["purse_copper"])
        self.assertEqual(out["data"]["guilds"][0]["members"], 3)
        self.assertIn("guilds.purse_copper", out["unknowns"])

    def test_a_guild_the_realm_no_longer_has_is_partial_and_null(self):
        _, out = get(Ctx({economy.GUILDS_SQL: [GUILDS[0]]}))
        self.assertTrue(out["partial"])
        self.assertEqual(out["sources"]["guilds"]["state"], "partial")
        gone = out["data"]["guilds"][1]
        self.assertEqual(gone["name"], "Bonkers")
        self.assertIsNone(gone["members"])
        self.assertIsNone(gone["trades"])

    def test_the_core_read_failing_is_a_named_null_not_empty_guilds(self):
        ctx = Ctx({economy.GUILDS_SQL: RuntimeError("private words")})
        status, out = get(ctx)
        self.assertEqual(status, 200)
        self.assertTrue(out["partial"])
        self.assertIsNone(out["data"]["guilds"])
        self.assertEqual(out["sources"]["guilds"]["state"], "failed")
        self.assertEqual(len(ctx.read.asked), 1)
        self.assertNotIn("private words", json.dumps(out))

    def test_a_profession_row_naming_no_trade_fails_its_section(self):
        rows = [{"guildid": 7, "skill": 999, "holders": 1, "best": 1, "capped": 0}]
        _, out = get(Ctx({economy.PROFESSIONS_SQL: rows}))
        self.assertEqual(out["sources"]["professions"]["state"], "failed")
        self.assertIsNone(out["data"]["guilds"][0]["trades"])

    def test_only_the_closed_guild_set_is_bound_and_six_reads_answer(self):
        ctx = Ctx()
        get(ctx)
        self.assertEqual(ctx.read.asked[0][1], ("Cave", "Bonkers"))
        self.assertEqual(len(ctx.read.asked), 6)
        for sql, _params in ctx.read.asked:
            self.assertNotIn("Cave", sql)

    def test_a_full_two_guild_answer_stays_compact(self):
        rows = [
            {
                "guildid": guild,
                "skill": skill,
                "holders": 20,
                "best": 300,
                "capped": Decimal(5),
            }
            for guild in (7, 8)
            for skill in sorted(economy.PROFESSION_NAMES)
        ]
        _, out = get(Ctx({economy.PROFESSIONS_SQL: rows}))
        body = json.dumps(out, separators=(",", ":")).encode()
        print(
            "economy fixture: %d json bytes, %d gzip"
            % (len(body), len(gzip.compress(body)))
        )
        # The totals budget: two guilds holding every trade still fit
        # one small phone read, with room for a third family guild.
        self.assertLess(len(body), 6000)
        self.assertLess(len(gzip.compress(body)), 2000)

    def test_no_family_guild_is_measured_empty_with_no_realm_read(self):
        ctx = Ctx()
        ctx.families = types.SimpleNamespace(guilds=lambda: [])
        status, out = get(ctx)
        self.assertEqual(status, 200)
        self.assertFalse(out["partial"])
        self.assertEqual(out["data"]["guilds"], [])
        self.assertEqual(ctx.read.asked, [])


if __name__ == "__main__":
    unittest.main()
