"""Bank bag slots: bought when affordable, filled with a spare bag (#625).

Measured on wow-dev 2026-10-05: every family member had bought 0 of 7 bank bag
slots and Grog's bank was full. The prices are the realm's BankBagSlotPrices.
"""

import pathlib
import unittest

import bankbags as bb
import bank
import purse

BRIDGE = (pathlib.Path(__file__).resolve().parent.parent / "bridge.py").read_text()
LINEN = 4238


def facts(**over):
    base = dict(name="Grog", money=497700, bought=0, placed=0, worn=(8, 10, 10, 12))
    base.update(over)
    return bb.Facts(**base)


class AVisitBuysThenPlacesInOrder(unittest.TestCase):
    def test_a_slot_to_buy_and_a_bag_to_place_are_both_this_visit(self):
        spare = (bb.Bag(guid=77, entry=4245, slots=6),)
        steps = bb.visit_steps(facts(spare=spare))
        self.assertEqual([s.command for s in steps], ["buy slot", "place-bag guid:77"])
        self.assertEqual(steps[1].slots, 6)

    def test_an_open_slot_is_filled_without_buying_another(self):
        spare = (bb.Bag(guid=77, entry=4245, slots=6),)
        steps = bb.visit_steps(facts(bought=1, placed=0, spare=spare))
        self.assertEqual([s.command for s in steps], ["place-bag guid:77"])

    def test_a_slot_to_buy_and_no_bag_is_the_buy_alone(self):
        steps = bb.visit_steps(facts())
        self.assertEqual([s.command for s in steps], ["buy slot"])

    def test_nothing_to_do_is_no_steps(self):
        self.assertEqual(bb.visit_steps(facts(money=0)), [])

    def test_room_gain_is_the_size_of_the_bag_placed(self):
        spare = (bb.Bag(guid=77, entry=4245, slots=6),)
        gain = bb.room_gain([facts(spare=spare), facts(name="Og")])
        self.assertEqual(gain, {"Grog": 6})

    def test_room_gain_for_a_swap_is_the_net_capacity_change(self):
        upgraded = facts(
            bought=1,
            placed=1,
            bank_bags=(bb.Bag(300, 4496, 6),),
            spare=(bb.Bag(400, 4499, 12),),
            bag_free=1,
        )
        self.assertEqual(bb.room_gain([upgraded]), {"Grog": 6})


class ASlotIsBoughtWhenAffordable(unittest.TestCase):
    def test_the_first_slot_with_grogs_purse(self):
        step, _ = bb.step(facts())
        self.assertEqual(step.command, "buy slot")
        self.assertIn("bank bag slot 1 for 1000 copper", step.why)

    def test_the_purse_must_hold_four_times_the_price(self):
        step, why = bb.step(facts(money=399999, bought=2, placed=2))
        self.assertIsNone(step)
        self.assertIn("waits to buy bank bag slot 3", why)
        self.assertEqual(
            bb.step(facts(money=400000, bought=2, placed=2))[0].command, "buy slot"
        )

    def test_an_empty_bought_slot_is_filled_before_another_is_bought(self):
        step, why = bb.step(facts(bought=1, placed=0))
        self.assertIsNone(step)
        self.assertIn("1 empty bank bag slot(s) and no spare bag", why)

    def test_seven_is_every_slot(self):
        step, why = bb.step(facts(bought=7, placed=7, money=10**9))
        self.assertIsNone(step)
        self.assertIn("every bank bag slot", why)

    def test_the_prices_are_the_realms(self):
        self.assertEqual(
            bb.SLOT_PRICES, (1000, 10000, 100000, 250000, 250000, 250000, 250000)
        )


class ASpareBagFillsTheSlot(unittest.TestCase):
    def test_the_biggest_spare_no_upgrade_goes_in(self):
        spare = (bb.Bag(11, 5571, 6), bb.Bag(12, 4240, 8), bb.Bag(13, 10050, 12))
        step, _ = bb.step(facts(bought=1, spare=spare))
        self.assertEqual(
            step.command,
            "place-bag guid:12",
            "the 12 is an upgrade over its 8; the 8 is not",
        )

    def test_a_bag_a_family_member_would_wear_is_not_banked(self):
        f = facts(bought=1, spare=(bb.Bag(12, 4240, 8),))
        self.assertIsNone(bb.step(f, floor=6)[0])
        self.assertEqual(bb.family_floor([f, facts(name="Ugga", worn=(6, 8, 8, 8))]), 6)
        self.assertEqual(bb.family_floor([facts(worn=(8, 8))]), 0)

    def test_a_crafters_ladder_bag_is_the_guilds(self):
        f = facts(
            bought=1, worn=(10, 10, 10, 10), crafter=True, spare=(bb.Bag(9, LINEN, 6),)
        )
        self.assertIsNone(bb.step(f)[0])
        self.assertEqual(
            bb.step(
                facts(bought=1, worn=(10, 10, 10, 10), spare=(bb.Bag(9, LINEN, 6),))
            )[0].command,
            "place-bag guid:9",
        )


class BankBagUpgrades(unittest.TestCase):
    def test_a_full_bank_bag_is_emptied_into_free_regular_bank_slots_first(self):
        f = facts(
            bought=1,
            placed=1,
            bank_bags=(bb.Bag(300, 4496, 6, used=2, contents=(501, 502)),),
            spare=(bb.Bag(400, 4499, 12),),
            bag_free=1,
            bank_base_free=2,
        )
        self.assertEqual(
            [s.command for s in bb.visit_steps(f)],
            [
                "withdraw guid:501",
                "deposit guid:501",
                "withdraw guid:502",
                "deposit guid:502",
            ],
        )

    def test_a_nonempty_bank_bag_is_not_touched_without_room_for_its_contents(self):
        f = facts(
            money=0,
            bought=1,
            placed=1,
            bank_bags=(bb.Bag(300, 4496, 6, used=2, contents=(501, 502)),),
            spare=(bb.Bag(400, 4499, 12),),
            bag_free=1,
            bank_base_free=1,
        )
        self.assertEqual(bb.visit_steps(f), [])

    def test_an_empty_bank_bag_is_withdrawn_before_the_new_sack_is_placed(self):
        f = facts(
            bought=1,
            placed=1,
            bank_bags=(bb.Bag(300, 4496, 6),),
            spare=(bb.Bag(400, 4499, 12),),
            bag_free=1,
        )
        self.assertEqual(
            [s.command for s in bb.visit_steps(f)],
            ["withdraw guid:300", "place-bag guid:400"],
        )

    def test_a_specialised_bank_bag_is_never_the_upgrade_target(self):
        f = facts(
            money=0,
            bought=1,
            placed=1,
            bank_bags=(bb.Bag(300, 22250, 10, general=False),),
            spare=(bb.Bag(400, 4499, 12),),
            bag_free=1,
        )
        self.assertEqual(bb.visit_steps(f), [])
        self.assertEqual(bb.supply_needs([f]), [])

    def test_a_general_bank_bag_is_the_target_past_a_smaller_specialised_one(self):
        f = facts(
            bought=2,
            placed=2,
            bank_bags=(
                bb.Bag(300, 22250, 6, general=False),
                bb.Bag(301, 4496, 8),
            ),
            spare=(bb.Bag(400, 4499, 12),),
            bag_free=1,
        )
        self.assertEqual(
            [s.command for s in bb.visit_steps(f)],
            ["withdraw guid:301", "place-bag guid:400"],
        )

    def test_a_small_bank_bag_requests_an_exact_twelve_slot_replacement(self):
        f = facts(
            bought=1,
            placed=1,
            bank_bags=(bb.Bag(300, 4496, 6),),
        )
        (need,) = bb.supply_needs([f])
        self.assertEqual(
            (need.min_slots, need.max_slots, need.min_free_slots), (12, 12, 2)
        )

    def test_a_bank_upgrade_does_not_depend_on_a_worn_bag_floor(self):
        f = facts(
            bought=1,
            placed=1,
            worn=(),
            bank_bags=(bb.Bag(300, 4496, 6),),
        )
        (need,) = bb.supply_needs([f])
        self.assertEqual((need.min_slots, need.max_slots), (12, 12))

    def test_bank_state_keeps_a_known_contents_block(self):
        facts = [
            bb.Facts(
                "Grog",
                bank_bags=(
                    bb.Bag(
                        300, 4496, 6, used=1, contents=(501,), contents_movable=False
                    ),
                ),
            )
        ]
        members = [
            bank.Member(
                name="Grog",
                level=80,
                bag_free=10,
                bank_free=28,
                banked=(),
            )
        ]
        (enriched,) = bb.with_bank_state(facts, members)
        self.assertFalse(enriched.bank_bags[0].contents_movable)

    def test_bank_bag_facts_keep_the_occupied_slot_count(self):
        rows = [
            dict(
                holder="Grog",
                item_guid=300,
                entry=4496,
                slots=6,
                used=2,
                subclass=0,
                bag=0,
                slot=67,
            )
        ]
        (fact,) = bb.facts_from_rows([{"name": "Grog", "bank_slots": 1}], rows)
        self.assertEqual((fact.bank_bags[0].used, fact.bank_bags[0].general), (2, True))


class TheFamilysPendingSteps(unittest.TestCase):
    """The bank pass walks the family to a banker for these (#625)."""

    def test_pending_steps_lists_every_character_with_a_step(self):
        family = [
            facts(name="Og", money=5000, worn=(6, 6, 6, 6)),
            facts(name="Grug", money=3999, worn=(6, 6, 6, 6)),
            facts(name="Ugga", bought=1, worn=(6, 6, 6, 6), spare=(bb.Bag(9, 805, 6),)),
            facts(name="Zug", bought=1, worn=(6, 6, 6, 6)),
        ]
        steps = bb.pending_steps(family, bb.family_floor(family))
        self.assertEqual(
            [(s.name, s.command) for s in steps],
            [("Og", "buy slot"), ("Ugga", "place-bag guid:9")],
            "a poor member and one with no spare bag have nothing to ask for",
        )
        self.assertEqual(bb.pending_steps([]), [])


class TheRowsReadAsFacts(unittest.TestCase):
    def test_worn_carried_inside_a_worn_bag_and_banked(self):
        people = [{"name": "Grog", "money": 5000, "bank_slots": 2}]
        rows = [
            {
                "holder": "Grog",
                "item_guid": 1,
                "entry": 1,
                "slots": 10,
                "bag": 0,
                "slot": 19,
            },
            {
                "holder": "Grog",
                "item_guid": 2,
                "entry": 2,
                "slots": 8,
                "bag": 0,
                "slot": 25,
            },
            {
                "holder": "Grog",
                "item_guid": 3,
                "entry": 3,
                "slots": 6,
                "bag": 1,
                "slot": 4,
            },
            {
                "holder": "Grog",
                "item_guid": 4,
                "entry": 4,
                "slots": 6,
                "bag": 0,
                "slot": 67,
            },
            {
                "holder": "Grog",
                "item_guid": 5,
                "entry": 5,
                "slots": 6,
                "bag": 4,
                "slot": 0,
            },
        ]
        (f,) = bb.facts_from_rows(people, rows, {"Grog"})
        self.assertEqual((f.money, f.bought, f.placed, f.worn), (5000, 2, 1, (10,)))
        self.assertEqual(
            sorted(b.guid for b in f.spare),
            [2, 3],
            "a bag inside a bank bag is not carried",
        )
        self.assertTrue(f.crafter)

    def test_the_bank_look_asks_at_a_banker(self):
        body = BRIDGE[BRIDGE.index("    async def _bank_bag_slots(") :]
        body = body[: body.index("\n    async def ")]
        self.assertIn("town.banker", body)
        self.assertIn("bankbags.visit_steps(f, floor)", body)


class FullBankOfKeptSlots(unittest.TestCase):
    """#2608: full bank of kept stacks drops the 4x purse share under purse.ORDER."""

    def test_full_bank_of_kept_stacks_drops_purse_share_for_next_slot(self):
        zug = bb.Facts(
            "Zug",
            money=100_000,
            bought=2,
            placed=2,
            worn=(12,) * 4,
            bank_full_of_kept=True,
        )
        grug = bb.Facts(
            "Grug",
            money=99_000,
            bought=2,
            placed=2,
            worn=(12,) * 4,
            bank_full_of_kept=True,
        )
        unfull = bb.Facts(
            "Og",
            money=200_000,
            bought=2,
            placed=2,
            worn=(12,) * 4,
            bank_full_of_kept=False,
        )
        self.assertEqual(bb.step(zug, 12)[0].command, bb.BUY_SLOT)
        self.assertIsNone(bb.step(grug, 12)[0])
        self.assertIsNone(bb.step(unfull, 12)[0])

    def test_full_bank_of_kept_uses_purse_order_for_spells_riding_and_food(self):
        with_debt = bb.Facts(
            "Zug",
            money=250_000,
            bought=4,
            placed=4,
            worn=(12,) * 4,
            bank_full_of_kept=True,
            purse_order=purse.order(
                "Zug",
                40,
                250_000,
                spells_copper=20_000,
                riding_max=75,
                hungry=False,
            ),
        )
        debt_paid = bb.Facts(
            "Zug",
            money=250_000,
            bought=4,
            placed=4,
            worn=(12,) * 4,
            bank_full_of_kept=True,
            purse_order=purse.order(
                "Zug",
                40,
                250_000,
                spells_copper=0,
                riding_max=150,
                hungry=False,
            ),
        )
        step, why = bb.step(with_debt, 12)
        self.assertIsNone(step)
        self.assertIn("0 copper", why)
        self.assertEqual(bb.step(debt_paid, 12)[0].command, bb.BUY_SLOT)

    def test_unfull_bank_also_defers_to_purse_order_debt(self):
        with_spell_debt = bb.Facts(
            "Zug",
            money=10_000,
            bought=0,
            placed=0,
            worn=(12,) * 4,
            bank_full_of_kept=False,
            purse_order=purse.order(
                "Zug", 10, 10_000, spells_copper=7_000, riding_max=0, hungry=False
            ),
        )
        debt_cleared = bb.Facts(
            "Zug",
            money=10_000,
            bought=0,
            placed=0,
            worn=(12,) * 4,
            bank_full_of_kept=False,
            purse_order=purse.order(
                "Zug", 10, 10_000, spells_copper=0, riding_max=0, hungry=False
            ),
        )
        self.assertIsNone(bb.step(with_spell_debt, 12)[0])
        self.assertEqual(bb.step(debt_cleared, 12)[0].command, bb.BUY_SLOT)

    def test_with_purse_orders_and_with_kept_full_transform_facts(self):
        base = [bb.Facts("Zug", money=100_000, bought=4, placed=4)]
        order = purse.order("Zug", 40, 100_000, riding_max=150)
        enriched = bb.with_kept_full(
            bb.with_purse_orders(base, {"Zug": order}), frozenset({"Zug"})
        )
        self.assertTrue(enriched[0].bank_full_of_kept)
        self.assertEqual(enriched[0].purse_order, order)


if __name__ == "__main__":
    unittest.main()


class ASpareSackFillsAnEmptyBoughtSlotPastADeferredUpgrade(unittest.TestCase):
    """#2263 live box, read on wow-dev 2026-12-02: Zrog has bought all 7 bank bag
    slots with 6 bags in them, a full 28-slot bank, a 6-slot pouch in the bank
    whose contents have nowhere to go, and a spare Huge Brown Sack carried in a
    worn bag. The upgrade cannot run, so the visit places the sack."""

    def zrog(self):
        return facts(
            name="Zrog",
            bought=7,
            placed=6,
            worn=(12, 12, 14, 14),
            bank_bags=(
                bb.Bag(5133790, 4496, 6, used=6, contents=(1, 2, 3, 4, 5, 6)),
                bb.Bag(56281497, 4497, 10, used=10),
                bb.Bag(65370505, 4499, 12, used=12),
                bb.Bag(21790032, 4499, 12, used=12),
                bb.Bag(72680224, 4497, 10, used=8),
                bb.Bag(77713388, 4497, 10, used=10),
            ),
            spare=(bb.Bag(28954541, 4499, 12),),
            bag_free=1,
            bank_base_free=0,
        )

    def test_the_spare_sack_goes_into_the_empty_bought_slot(self):
        steps = bb.visit_steps(self.zrog(), floor=12)
        self.assertEqual([s.command for s in steps], ["place-bag guid:28954541"])

    def test_the_family_floor_of_twelve_still_allows_it(self):
        family = [
            self.zrog(),
            facts(name="Zug", worn=(16, 14, 14, 14)),
            facts(name="Oz", worn=(14, 14, 14, 16)),
            facts(name="Uzza", worn=(16, 16, 14, 16)),
        ]
        self.assertEqual(bb.family_floor(family), 12)
        self.assertEqual(
            [b.guid for b in bb.placeable(self.zrog(), bb.family_floor(family))],
            [28954541],
        )
