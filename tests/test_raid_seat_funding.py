"""Raid-seat funding priority, bank reserve, and reagent-before-riding purse order (#2622).

Acceptance criteria covered:
- Approved raid seats use purse.RAID_SEAT_ORDER: (spells, food, reagents, riding, gear),
  buying class reagents before saving for riding; non-raid members keep purse.ORDER.
- When a guild bank holds more than BANK_RESERVE_COPPER (100g), guildfund.plan pays
  approved raid seats first (up to RAID_SEAT_DAILY_COPPER = 100g/day per seat,
  bounded by DAILY_SHARE = 1/2 of the bank above reserve per 24h), for class spells
  they cast, then missing vendored class reagents, before non-raid training (10g/day).
- Below BANK_RESERVE_COPPER, existing 10g/day training behavior is unchanged.
"""

from __future__ import annotations

import ast
from pathlib import Path
import unittest

import classreagents
import guildfund
import purse
import raidteams

G = guildfund.COPPER_PER_GOLD
S = 100
REPO = Path(__file__).resolve().parent.parent


def _function_source(path: Path, name: str) -> str:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        ):
            return ast.get_source_segment(text, node) or ""
    raise AssertionError(f"function {name} not found in {path}")


class TestRaidSeatPurseOrder(unittest.TestCase):
    def test_approved_raid_seat_buys_reagents_before_saving_for_riding(self):
        # Ticket #2622 lead decision: approved raid seats use
        # (spells, food, reagents, riding, gear); others keep purse.ORDER.
        self.assertEqual(
            purse.RAID_SEAT_ORDER,
            (purse.SPELLS, purse.FOOD, purse.REAGENTS, purse.RIDING, purse.GEAR),
        )
        self.assertEqual(
            purse.ORDER,
            (purse.SPELLS, purse.RIDING, purse.FOOD, purse.REAGENTS, purse.GEAR),
        )
        # Level 60 shaman without Journeyman Riding (50g), 0 spells due, 5g purse.
        seat_order = purse.order(
            "Dairymoo", 60, 5 * G, 0, 0, riding_max=75, raid_seat=True
        )
        # Reagents are ahead of riding, so all 5g is spendable on reagents.
        self.assertEqual(5 * G, seat_order.spendable(purse.REAGENTS))
        # Gear is still behind riding (50g), so 0 is spendable on gear.
        self.assertEqual(0, seat_order.spendable(purse.GEAR))
        # Riding is still behind spells (0), so 5g is spendable toward riding.
        self.assertEqual(5 * G, seat_order.spendable(purse.RIDING))

    def test_approved_raid_seat_still_holds_cast_spells_before_reagents(self):
        # 5g purse, 3g cast spells due, no Journeyman Riding -> 2g left for reagents.
        seat_order = purse.order(
            "Ezzo", 60, 5 * G, 3 * G, 2, riding_max=75, raid_seat=True
        )
        self.assertEqual(2 * G, seat_order.spendable(purse.REAGENTS))

    def test_non_raid_member_keeps_riding_ahead_of_reagents(self):
        # Non-raid member at level 60 without Journeyman Riding (50g) saves for riding first.
        other = purse.order("Snotgob", 60, 5 * G, 0, 0, riding_max=75)
        self.assertEqual(0, other.spendable(purse.REAGENTS))


class TestRaidTeamsSeatNames(unittest.TestCase):
    def test_seat_names_returns_approved_seats_and_excludes_non_seats(self):
        bonkers = raidteams.seat_names("Bonkers")
        cave = raidteams.seat_names("Cave")
        # 40 approved seats per guild (plus any `was` names).
        self.assertIn("Dairymoo", bonkers)
        self.assertIn("Grassfed", bonkers)
        self.assertIn("Dakk", cave)
        self.assertIn("Ezzo", cave)
        # Non-raid roles are excluded.
        self.assertNotIn("Snotgob", bonkers)  # maintenance
        self.assertNotIn("Hoardhoof", bonkers)  # banker
        self.assertNotIn("Saelis", bonkers)  # quester
        self.assertNotIn("Chopp", cave)  # maintenance
        self.assertNotIn("Mirra", cave)  # quester


class TestReagentMissingCost(unittest.TestCase):
    def test_missing_cost_prices_only_vendored_entries_in_lots(self):
        # 5 Ankhs at 20s each (buy_count=1) = 1g; 5 Fish Oil at 2s50c (buy_count=1) = 12s50c;
        # Soul Shard (6265) not in prices -> skipped (0 copper).
        wanted = {17030: 5, 17058: 5, 6265: 5}
        prices = {17030: (2000, 1), 17058: (250, 1)}
        # Expected: 5 * 2000 + 5 * 250 = 11250 copper.
        self.assertEqual(11250, classreagents.missing_cost(wanted, prices))

    def test_missing_cost_rounds_up_to_vendor_lot_size(self):
        # Need 5 units of an item sold in stacks of 5 for 1000c -> 1 lot = 1000c.
        # Need 6 units -> 2 lots = 2000c.
        self.assertEqual(
            1000, classreagents.missing_cost({21177: 5}, {21177: (1000, 5)})
        )
        self.assertEqual(
            2000, classreagents.missing_cost({21177: 6}, {21177: (1000, 5)})
        )


class TestGuildFundRaidSeats(unittest.TestCase):
    def test_constants_match_approved_plan(self):
        # Approved plan: 100g bank reserve, 100g/day per approved raid seat,
        # 10g/day per non-raid member, 1/2 daily share.
        self.assertEqual(100 * G, guildfund.BANK_RESERVE_COPPER)
        self.assertEqual(100 * G, guildfund.RAID_SEAT_DAILY_COPPER)
        self.assertEqual(10 * G, guildfund.MEMBER_DAILY_COPPER)
        self.assertEqual((1, 2), guildfund.DAILY_SHARE)
        self.assertEqual("reagent", guildfund.REAGENT)
        self.assertEqual("For your reagents", guildfund.SUBJECTS[guildfund.REAGENT])

    def test_raid_seats_paid_before_non_raid_and_up_to_100g_for_cast_spells(self):
        # Bonkers bank = 2624g (> 100g reserve; daily above-reserve budget = 1262g).
        # Dakk (raid seat): 1g purse, 83g cast spells (120g all spells) -> gets 82g.
        # Dairymoo (raid seat): 4g purse, 104g cast spells -> capped at 100g/day.
        # Snotgob (non-raid, level 27 priority band): 0g purse, 5g spells -> gets 5g AFTER seats.
        members = [
            guildfund.Member("Snotgob", "Bonkers", 27, 0, training=5 * G, guid=223),
            guildfund.Member(
                "Dakk",
                "Bonkers",
                60,
                1 * G,
                training=120 * G,
                guid=1423,
                cast_training=83 * G,
                reagents=1 * G,
            ),
            guildfund.Member(
                "Dairymoo",
                "Bonkers",
                60,
                4 * G,
                training=104 * G,
                guid=777,
                cast_training=104 * G,
                reagents=1 * G,
            ),
        ]
        plan = guildfund.plan(
            "Zug",
            members,
            bank=2624 * G,
            book=guildfund.Ledger(),
            paid={},
            raid_seats={"Dakk", "Dairymoo"},
        )
        # Order: raid cast spells (Dakk 82g, Dairymoo 100g), then raid reagents (Dakk 1g;
        # Dairymoo already hit 100g daily cap), then non-raid (Snotgob 5g).
        self.assertEqual(
            [
                ("Dakk", guildfund.TRAIN, 82 * G),
                ("Dairymoo", guildfund.TRAIN, 100 * G),
                ("Dakk", guildfund.REAGENT, 1 * G),
                ("Snotgob", guildfund.TRAIN, 5 * G),
            ],
            [(x.member, x.kind, x.copper) for x in plan.letters],
        )
        self.assertEqual(188 * G, plan.withdraw)

    def test_raid_seat_reagents_funded_when_cast_spells_covered_or_zero(self):
        # Ezzo: 0g purse, 0g cast spells, 1g 20s reagents -> gets 1g 20s REAGENT letter.
        # RichSeat: 50g purse, 0g cast spells, 1g 20s reagents -> needs 0 (already affords).
        members = [
            guildfund.Member(
                "Ezzo",
                "Cave",
                60,
                0,
                training=30 * G,
                guid=687,
                cast_training=0,
                reagents=1 * G + 20 * S,
            ),
            guildfund.Member(
                "Brakk",
                "Cave",
                60,
                50 * G,
                training=0,
                guid=200,
                cast_training=0,
                reagents=1 * G + 20 * S,
            ),
        ]
        plan = guildfund.plan(
            "Grug",
            members,
            bank=3692 * G,
            book=guildfund.Ledger(),
            paid={},
            raid_seats={"Ezzo", "Brakk"},
        )
        self.assertEqual(1, len(plan.letters))
        letter = plan.letters[0]
        self.assertEqual("Ezzo", letter.member)
        self.assertEqual(guildfund.REAGENT, letter.kind)
        self.assertEqual(1 * G + 20 * S, letter.copper)
        self.assertEqual("guildfund:reagent:687", letter.source)
        self.assertEqual("send money:12000 subject:For your reagents", letter.command)
        self.assertIn("For your reagents", letter.said)

    def test_reagent_letter_counts_in_ledger_24h_cap(self):
        rows = [
            {
                "target_name": "Grug",
                "target_arg": "Ezzo",
                "command": "send money:12000 subject:For your reagents",
                "source": "guildfund:reagent:687",
                "status": "delivered",
                "age": 10,
            }
        ]
        book = guildfund.ledger(rows, "Grug")
        self.assertEqual(12000, book.posted)
        self.assertEqual(12000, book.spent_today)
        self.assertEqual(12000, book.given_today.get("687"))

    def test_bank_reserve_bounds_raid_seat_daily_budget(self):
        # Bank = 300g, reserve = 100g -> above_reserve = 200g -> daily raid budget = 100g.
        # Two raid seats each need 80g cast spells -> first gets 80g, second gets 20g,
        # shortfall = 60g, bank never drops below 200g (well above 100g reserve).
        members = [
            guildfund.Member(
                "A", "Cave", 60, 0, training=80 * G, guid=1, cast_training=80 * G
            ),
            guildfund.Member(
                "B", "Cave", 60, 0, training=80 * G, guid=2, cast_training=80 * G
            ),
        ]
        plan = guildfund.plan(
            "Grug",
            members,
            bank=300 * G,
            book=guildfund.Ledger(),
            paid={},
            raid_seats={"A", "B"},
        )
        self.assertEqual(
            [("A", 80 * G), ("B", 20 * G)],
            [(x.member, x.copper) for x in plan.letters],
        )
        self.assertEqual(60 * G, plan.shortfall)

    def test_below_bank_reserve_keeps_existing_10g_behavior(self):
        # Bank = 90g (<= 100g reserve) -> daily budget = 45g, member cap = 10g/day.
        members = [
            guildfund.Member(
                "Dakk", "Cave", 60, 0, training=80 * G, guid=1423, cast_training=80 * G
            ),
        ]
        plan = guildfund.plan(
            "Grug",
            members,
            bank=90 * G,
            book=guildfund.Ledger(),
            paid={},
            raid_seats={"Dakk"},
        )
        self.assertEqual(1, len(plan.letters))
        self.assertEqual(10 * G, plan.letters[0].copper)

    def test_pass_line_reports_reagent_letters(self):
        members = [
            guildfund.Member(
                "Ezzo",
                "Cave",
                60,
                0,
                training=0,
                guid=687,
                cast_training=0,
                reagents=2 * G,
            ),
        ]
        plan = guildfund.plan(
            "Grug",
            members,
            bank=500 * G,
            book=guildfund.Ledger(),
            paid={},
            raid_seats={"Ezzo"},
        )
        line = guildfund.pass_line("Cave", 500 * G, 0, plan, frozenset())
        self.assertIn("1 reagent letter(s)", line)


class TestBridgeFundingWiring(unittest.TestCase):
    def test_guild_fund_passes_raid_seats_and_fetches_cast_due_and_reagents(self):
        fund_once = _function_source(REPO / "bridge.py", "_guild_fund_once")
        self.assertIn("raid_seats", fund_once)
        fund_facts = _function_source(REPO / "bridge.py", "_fetch_fund_facts")
        self.assertIn("casts_only=True", fund_facts)
        self.assertIn("_class_reagent_costs", fund_facts)

    def test_purse_callers_pass_raid_seat_flag(self):
        with_purses = _function_source(REPO / "bridge.py", "_with_purses_and_reserves")
        self.assertIn("raid_seat=", with_purses)
        family_buyers = _function_source(
            REPO / "bridge.py", "_fetch_family_reagent_buyers"
        )
        self.assertIn("raid_seat=", family_buyers)


if __name__ == "__main__":
    unittest.main()
