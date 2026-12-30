"""A banked stack the item plan sells is fetched out of the bank (#2603).

`itemplan_vendor` sells carried stacks only and `bank._wanted_back` fetched a
stack only when the bags wanted it, so a banked stack the plan sells could
never leave. The plan now plans the banked stacks too (`banked_plan`), the
sellable ones become `Storage.plan_leaves`, and the bank pass withdraws them
while the holder keeps the plan's floor of free slots.
"""

import pathlib
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from _stub_modules import PYMYSQL, fresh_import  # noqa: E402

import bank  # noqa: E402
import itemplan  # noqa: E402
import itemplan_shadow as shadow  # noqa: E402
from test_bank import row  # noqa: E402

NAMES = ["Ugga"]
HELD = {"Ugga": {"herbalism": 10}}


def banked_row(guid, slot, **kw):
    base = dict(
        holder="Ugga",
        item_guid=guid,
        name="Odd Trinket",
        entry=9000 + guid,
        item_class=15,
        quality=1,
        sell_price=40,
        count=1,
        slot=slot,
    )
    base.update(kw)
    return row(**base)


def carried_fill(n):
    return [
        row(
            holder="Ugga",
            item_guid=500 + i,
            name="Pebble %d" % i,
            entry=500 + i,
            slot=23 + i,
            item_class=15,
            quality=1,
        )
        for i in range(n)
    ]


def plan(rows, leaves, gift_books=None, held=HELD):
    storage = bank.storage_from(held, plan_leaves=leaves, gift_books=gift_books)
    return bank.plan(
        bank.members_from_rows(rows, NAMES),
        bank.family_from_skills(held),
        storage=storage,
    )


def moves(result):
    return [(m.verb, m.guid) for m in result.moves]


class ADarkmoonCardStaysBanked(unittest.TestCase):
    """#4485: the item plan banked the cards (itemplan rule R3) and the bank pass
    took them out again as quest items, trip after trip, until the bags were
    full of them."""

    CARD = dict(item_class=12, quality=3, sell_price=12500)

    def card(self, guid, slot, name="Four of Beasts"):
        return banked_row(guid, slot, name=name, **self.CARD)

    def test_no_card_and_no_deck_is_taken_out(self):
        rows = [
            self.card(21, 40),
            self.card(22, 41, name="Ace of Portals"),
            self.card(23, 42, name="Darkmoon Card: Blue Dragon"),
        ]
        self.assertEqual([], moves(plan(rows, {})))

    def test_the_item_plan_puts_the_same_card_down(self):
        from test_itemplan import decide, member, stack

        # An Ace is kept for its deck whatever else the family holds.
        card = stack(name="Ace of Beasts", item_class=12, quality=3, sell=12500)
        by_key, _ = decide([card], [member(bank_slots=28)])
        self.assertEqual(itemplan.BANK_PERSONAL, by_key[card.key].route)

    def test_a_card_the_plan_lists_still_comes_out(self):
        result = plan([self.card(21, 40)], {21: "the item plan lists it"})
        self.assertEqual([(bank.WITHDRAW, 21)], moves(result))

    def test_another_quest_item_still_comes_back(self):
        result = plan([self.card(21, 40, name="Gold Pickup Schedule")], {})
        self.assertEqual([(bank.WITHDRAW, 21)], moves(result))


class ABankedStackThePlanSellsComesOut(unittest.TestCase):
    def test_it_is_planned_as_a_withdrawal_when_the_holder_has_room_above_the_floor(
        self,
    ):
        result = plan([banked_row(21, 40)], {21: "the item plan sells it"})
        self.assertEqual([(bank.WITHDRAW, 21)], moves(result))
        self.assertIn("item plan sells", result.moves[0].why)

    def test_a_banked_stack_the_plan_keeps_is_never_withdrawn(self):
        self.assertEqual([], moves(plan([banked_row(21, 40)], {})))

    def test_a_holder_at_the_floor_takes_nothing_out(self):
        # 16 backpack slots, 9 used = 7 free: under the plan's floor of 8.
        rows = carried_fill(9) + [banked_row(21, 40)]
        result = plan(rows, {21: "sold"})
        self.assertEqual([], moves(result))
        self.assertTrue(any("keeps 8 free slots" in n for n in result.notes))

    def test_a_holder_one_slot_over_the_floor_takes_one_out(self):
        rows = carried_fill(7) + [banked_row(21, 40), banked_row(22, 41)]
        result = plan(rows, {21: "sold", 22: "sold"})
        self.assertEqual(1, len(result.moves))

    def test_the_visit_limit_still_bounds_it(self):
        rows = [banked_row(30 + i, 40 + i) for i in range(12)]
        result = plan(rows, {30 + i: "sold" for i in range(12)})
        self.assertEqual(bank.VISIT_LIMIT, len(result.moves))

    def test_the_keeper_rule_does_not_put_a_fetched_stack_back(self):
        """The same stack, now carried and still the plan's: no deposit."""
        rows = [
            row(
                holder="Ugga",
                item_guid=21,
                name="Pattern: Cloak",
                entry=7001,
                item_class=9,
                quality=2,
                slot=23,
                required_skill=197,
                required_rank=200,
            )
        ]
        self.assertEqual([(bank.DEPOSIT, 21)], moves(plan(rows, {})))
        self.assertEqual([], moves(plan(rows, {21: "sold"})))


ALCHEMY = {"Ugga": {"alchemy": 10, "herbalism": 10}}


def trade_fill(n):
    """The holder's own alchemy stock: no ordinary rule deposits it."""
    return [
        row(
            holder="Ugga",
            item_guid=500 + i,
            name="Peacebloom",
            entry=2447,
            slot=23 + i,
            item_class=7,
            quality=1,
        )
        for i in range(n)
    ]


def class_book(slot=40):
    return banked_row(
        21,
        slot,
        name="Codex: Prayer of Fortitude",
        entry=17413,
        item_class=9,
        quality=2,
    )


BOOK_LEAF = {
    21: "the item plan routes the book out of bank (class book for guildmate Ekka)"
}
BOOK_GIFT = {21: "Ekka"}


class ABankedClassBookGiftClearsRoomFirst(unittest.TestCase):
    """#2418: the eight-slot guard stays; safe deposits are planned ahead."""

    def test_three_free_slots_clear_six_stacks_then_fetch_the_book(self):
        result = plan(trade_fill(13) + [class_book()], BOOK_LEAF, BOOK_GIFT, ALCHEMY)
        self.assertEqual(
            [bank.DEPOSIT] * 6 + [bank.WITHDRAW], [m.verb for m in result.moves]
        )
        self.assertEqual(21, result.moves[-1].guid)
        self.assertTrue(all("Ekka" in m.why for m in result.moves[:-1]))

    def test_eight_free_slots_clear_one_stack_then_fetch_the_book(self):
        result = plan(trade_fill(8) + [class_book()], BOOK_LEAF, BOOK_GIFT, ALCHEMY)
        self.assertEqual([bank.DEPOSIT, bank.WITHDRAW], [m.verb for m in result.moves])
        self.assertEqual(21, result.moves[-1].guid)

    def test_one_free_slot_spends_one_visit_clearing_and_the_next_fetching(self):
        first = plan(trade_fill(15) + [class_book()], BOOK_LEAF, BOOK_GIFT, ALCHEMY)
        self.assertEqual(
            [bank.DEPOSIT] * bank.VISIT_LIMIT, [m.verb for m in first.moves]
        )
        # Those deposits landed: seven stacks carried, nine slots free.
        second = plan(trade_fill(7) + [class_book()], BOOK_LEAF, BOOK_GIFT, ALCHEMY)
        self.assertEqual([(bank.WITHDRAW, 21)], moves(second))

    def test_nothing_safe_to_put_down_leaves_the_book_banked(self):
        result = plan(carried_fill(13) + [class_book()], BOOK_LEAF, BOOK_GIFT, ALCHEMY)
        self.assertEqual([], moves(result))
        self.assertTrue(any("keeps 8 free slots" in n for n in result.notes))

    def test_stacks_the_plan_already_routes_are_not_clearance(self):
        leaves = {**BOOK_LEAF, **{500 + i: "sold" for i in range(13)}}
        result = plan(trade_fill(13) + [class_book()], leaves, BOOK_GIFT, ALCHEMY)
        self.assertEqual([], moves(result))

    def test_a_bank_at_its_reserve_cannot_clear(self):
        junk = [banked_row(100 + i, 41 + i) for i in range(25)]
        result = plan(
            trade_fill(13) + [class_book()] + junk, BOOK_LEAF, BOOK_GIFT, ALCHEMY
        )
        self.assertEqual([], moves(result))

    def test_a_sale_leaf_gets_no_clearance_and_keeps_the_floor(self):
        result = plan(
            trade_fill(13) + [banked_row(21, 40)], {21: "sold"}, None, ALCHEMY
        )
        self.assertEqual([], moves(result))

    def test_the_cleared_slot_goes_to_the_book_not_an_earlier_sale(self):
        rows = trade_fill(13) + [banked_row(20, 39), class_book()]
        result = plan(rows, {**BOOK_LEAF, 20: "sold"}, BOOK_GIFT, ALCHEMY)
        self.assertEqual(
            [(bank.WITHDRAW, 21)],
            [(m.verb, m.guid) for m in result.moves if m.verb == bank.WITHDRAW],
        )

    def test_banked_stock_does_not_refill_the_cleared_room(self):
        stock = banked_row(30, 41, name="Peacebloom", entry=2447, item_class=7)
        result = plan(
            trade_fill(13) + [class_book(), stock], BOOK_LEAF, BOOK_GIFT, ALCHEMY
        )
        self.assertEqual(
            [(bank.WITHDRAW, 21)],
            [(m.verb, m.guid) for m in result.moves if m.verb == bank.WITHDRAW],
        )


def decision_for(entry, route, **kw):
    return itemplan.Decision(
        holder="Ugga",
        entry=entry,
        name="Odd Trinket",
        count=1,
        from_loc=itemplan.BANK,
        route=route,
        goal=itemplan.ROOM,
        reason="plan",
        rule="R11",
        key=("Ugga", 2, entry, 0),
        options=(route,),
        **kw,
    )


class OnlyAnUnheldSaleIsFetched(unittest.TestCase):
    def stack(self, entry, item_class=15):
        return types.SimpleNamespace(
            key=("Ugga", 2, entry, 0), item_class=item_class, subclass=0
        )

    def run_case(self, decision, item_class=15):
        stack = self.stack(decision.entry, item_class)
        plan_ = itemplan.Plan((decision,), ())
        return shadow.sold_from_bank(
            plan_, [(stack, {"item_guid": 77, "item_class": item_class})]
        )

    def test_a_plain_vendor_sale_is_fetched(self):
        self.assertEqual(
            [77], list(self.run_case(decision_for(1, itemplan.SELL_VENDOR)))
        )

    def test_a_confirm_sale_waits_for_a_release(self):
        d = decision_for(1, itemplan.SELL_VENDOR, confirm=True)
        self.assertEqual({}, self.run_case(d))

    def test_a_stack_the_plan_keeps_in_the_bank_is_not_fetched(self):
        self.assertEqual({}, self.run_case(decision_for(1, itemplan.BANK_PERSONAL)))

    def test_gear_recipes_and_bags_are_left_to_their_own_passes(self):
        for item_class in (2, 4, 9, 1):
            d = decision_for(1, itemplan.SELL_VENDOR)
            self.assertEqual({}, self.run_case(d, item_class), item_class)

    def test_a_fallback_sale_is_not_fetched(self):
        d = itemplan.Decision(
            holder="Ugga",
            entry=1,
            name="Odd Trinket",
            count=1,
            from_loc=itemplan.BANK,
            route=itemplan.SELL_VENDOR,
            goal=itemplan.ROOM,
            reason="plan",
            rule="R11",
            key=("Ugga", 2, 1, 0),
            options=(itemplan.GUILD_BANK, itemplan.SELL_VENDOR),
            skipped=("GUILD_BANK: guild bank tab is full",),
        )
        self.assertEqual({}, self.run_case(d))

    def test_the_real_banked_plan_sells_junk_and_keeps_a_quest_stack(self):
        rows_ = [
            row(
                holder="Ugga",
                item_guid=31,
                name="Odd Trinket",
                entry=9031,
                item_class=8,
                quality=1,
                sell_price=40,
                slot=40,
            ),
            row(
                holder="Ugga",
                item_guid=32,
                name="Old Letter",
                entry=9032,
                item_class=12,
                quality=1,
                sell_price=40,
                slot=41,
            ),
        ]
        ex = shadow.Extras(
            open_quest_items={"Ugga": frozenset()},
            templates={
                e: {
                    "item_class": c,
                    "subclass": 0,
                    "bonding": 0,
                    "inventory_type": 0,
                    "item_level": 1,
                    "req_level": 0,
                    "required_skill_rank": 0,
                    "container_slots": 0,
                    "fire_res": 0,
                    "stats": {},
                }
                for e, c in ((9031, 8), (9032, 12))
            },
            instance_soulbound={31: False, 32: False},
            fire_gear=frozenset(),
            bank_free={"Ugga": 20},
        )
        plan_, pairs = shadow.banked_plan(NAMES, "Ugga", rows_, [], {"Ugga": 16}, ex)
        self.assertEqual([31], list(shadow.sold_from_bank(plan_, pairs)))
        self.assertTrue(all(d.from_loc == itemplan.BANK for d in plan_.decisions))


def import_bridge():
    discord = types.ModuleType("discord")
    discord.Client = object
    return fresh_import("bridge", discord=discord, pymysql=PYMYSQL)


class TheBridgeFetchesWhenRoutesAreOn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = import_bridge()

    def setUp(self):
        self.bridge._BANK_LEAVES_CACHE.clear()

    def test_without_any_route_the_bank_rows_are_not_read(self):
        b = self.bridge
        with (
            mock.patch.dict("os.environ", {}, clear=True),
            mock.patch.object(b, "_banked_rows", side_effect=AssertionError("read")),
        ):
            leaves, unread, gift_books = b._bank_plan_leaves(["Ugga"])
        self.assertEqual(({}, False, {}), (leaves, unread, gift_books))

    def test_banked_class9_for_give_and_learnable_joins_leaves(self):
        b = self.bridge
        bank_rows = [
            row(
                holder="Og",
                item_guid=41,
                name="Book: Gift of the Wild",
                entry=17682,
                item_class=9,
                quality=2,
                sell_price=2500,
                slot=40,
            ),
            row(
                holder="Og",
                item_guid=42,
                name="Codex: Prayer of Fortitude II",
                entry=17414,
                item_class=9,
                quality=2,
                sell_price=2000,
                slot=41,
            ),
        ]
        ex = shadow.Extras(
            open_quest_items={"Og": frozenset()},
            templates={
                17682: {
                    "item_class": 9,
                    "subclass": 0,
                    "bonding": 0,
                    "inventory_type": 0,
                    "item_level": 50,
                    "req_level": 50,
                    "required_skill": 0,
                    "required_skill_rank": 0,
                    "allowable_class": 1024,
                    "spell_id": 21849,
                    "container_slots": 0,
                    "fire_res": 0,
                    "stats": {},
                },
                17414: {
                    "item_class": 9,
                    "subclass": 0,
                    "bonding": 0,
                    "inventory_type": 0,
                    "item_level": 60,
                    "req_level": 60,
                    "required_skill": 0,
                    "required_skill_rank": 0,
                    "allowable_class": 16,
                    "spell_id": 21564,
                    "container_slots": 0,
                    "fire_res": 0,
                    "stats": {},
                },
            },
            instance_soulbound={41: False, 42: False},
            fire_gear=frozenset(),
            bank_free={"Og": 20},
            guild_class_members=(("Glob", 11, 53, False),),
            known_spells={},
        )
        with (
            mock.patch.dict("os.environ", {"ITEMPLAN_GIVE": "on"}, clear=True),
            mock.patch.object(b, "_fetch_bank_items", return_value=bank_rows),
            mock.patch.object(b, "_fetch_vendor_items", return_value=[]),
            # Three free slots (#2418): the gift is still confirmed here;
            # the bank planner tests above clear the room for it.
            mock.patch.object(b, "_fetch_free_slots", return_value={"Og": 3}),
            mock.patch.object(b, "_fetch_surplus_gear", return_value=[]),
            mock.patch.object(
                b,
                "_fetch_family_equipped",
                return_value=[{"name": "Og", "class_id": 5, "level": 60}],
            ),
            mock.patch.object(b, "_fetch_epic_facts", return_value=[]),
            mock.patch.object(b, "_itemplan_reads", return_value=ex),
        ):
            leaves, unread, gift_books = b._bank_plan_leaves(["Og"])
        self.assertFalse(unread)
        self.assertEqual([41, 42], sorted(leaves))
        # Only the outside guildmate's book is a gift; the book Og learns
        # personally is never cleared for.
        self.assertEqual({41: "Glob"}, gift_books)
        # Both were judged as banked stacks; one banked later was not (#4710).
        self.assertEqual({41, 42}, b._BANK_LEAVES_CACHE[("Og",)][6])

    def test_banked_trade_recipe_for_holder_and_auction_joins_leaves(self):
        b = self.bridge
        ench = itemplan.guildshare.SKILL_LINES["enchanting"]
        bank_rows = [
            row(
                holder="Oz",
                item_guid=43,
                name="Formula: Enchant Bracer - Minor Health",
                entry=6342,
                item_class=9,
                quality=1,
                sell_price=100,
                slot=42,
            ),
            row(
                holder="Oz",
                item_guid=44,
                name="Recipe: Roast Raptor",
                entry=12228,
                item_class=9,
                quality=1,
                sell_price=200,
                slot=43,
            ),
        ]
        ex = shadow.Extras(
            open_quest_items={"Oz": frozenset()},
            family_skills={"Oz": ((ench, 75, 75),)},
            known_spells={},
            templates={
                6342: {
                    "item_class": 9,
                    "subclass": 8,
                    "bonding": 0,
                    "inventory_type": 0,
                    "item_level": 10,
                    "req_level": 0,
                    "required_skill": 333,
                    "required_skill_rank": 50,
                    "allowable_class": -1,
                    "spell_id": 7418,
                    "container_slots": 0,
                    "fire_res": 0,
                    "stats": {},
                },
                12228: {
                    "item_class": 9,
                    "subclass": 5,
                    "bonding": 0,
                    "inventory_type": 0,
                    "item_level": 35,
                    "req_level": 0,
                    "required_skill": 185,
                    "required_skill_rank": 175,
                    "allowable_class": -1,
                    "spell_id": 15855,
                    "container_slots": 0,
                    "fire_res": 0,
                    "stats": {},
                },
            },
            instance_soulbound={43: False, 44: False},
            fire_gear=frozenset(),
            bank_free={"Oz": 20},
        )
        with (
            mock.patch.dict("os.environ", {"ITEMPLAN_AUCTION": "on"}, clear=True),
            mock.patch.object(b, "_fetch_bank_items", return_value=bank_rows),
            mock.patch.object(b, "_fetch_vendor_items", return_value=[]),
            mock.patch.object(b, "_fetch_free_slots", return_value={"Oz": 16}),
            mock.patch.object(b, "_fetch_surplus_gear", return_value=[]),
            mock.patch.object(
                b,
                "_fetch_family_equipped",
                return_value=[{"name": "Oz", "class_id": 8, "level": 60}],
            ),
            mock.patch.object(b, "_fetch_epic_facts", return_value=[]),
            mock.patch.object(b, "_itemplan_reads", return_value=ex),
        ):
            leaves, unread, _gifts = b._bank_plan_leaves(["Oz"])
        self.assertFalse(unread)
        self.assertEqual([43, 44], sorted(leaves))

    def test_the_banked_sale_joins_the_leaves(self):
        b = self.bridge
        bank_rows = [
            row(
                holder="Ugga",
                item_guid=31,
                name="Odd Trinket",
                entry=9031,
                item_class=8,
                quality=1,
                sell_price=40,
                slot=40,
            ),
        ]
        ex = shadow.Extras(
            open_quest_items={"Ugga": frozenset()},
            templates={
                9031: {
                    "item_class": 8,
                    "subclass": 0,
                    "bonding": 0,
                    "inventory_type": 0,
                    "item_level": 1,
                    "req_level": 0,
                    "required_skill_rank": 0,
                    "container_slots": 0,
                    "fire_res": 0,
                    "stats": {},
                }
            },
            instance_soulbound={31: False},
            fire_gear=frozenset(),
            bank_free={"Ugga": 20},
        )
        with (
            mock.patch.dict("os.environ", {"ITEMPLAN_SELL_VENDOR": "on"}, clear=True),
            mock.patch.object(b, "_fetch_bank_items", return_value=bank_rows),
            mock.patch.object(b, "_fetch_vendor_items", return_value=[]),
            mock.patch.object(b, "_fetch_free_slots", return_value={"Ugga": 16}),
            mock.patch.object(b, "_fetch_surplus_gear", return_value=[]),
            mock.patch.object(b, "_fetch_family_equipped", return_value=[]),
            mock.patch.object(b, "_fetch_epic_facts", return_value=[]),
            mock.patch.object(b, "_itemplan_reads", return_value=ex),
        ):
            leaves, unread, gift_books = b._bank_plan_leaves(["Ugga"])
        self.assertFalse(unread)
        self.assertEqual([31], list(leaves))
        self.assertEqual({}, gift_books)


if __name__ == "__main__":
    unittest.main()
