"""Tests for full personal bank clearance and deposit-door closing (#3731)."""

from __future__ import annotations

import ast
from pathlib import Path
import unittest

import bank
import bankpolicy
import itemplan
import itemplan_shadow as shadow

BRIDGE_PATH = Path(__file__).resolve().parent.parent / "bridge.py"
BRIDGE_SRC = BRIDGE_PATH.read_text(encoding="utf-8")


def _holding(
    guid: int,
    name: str,
    *,
    holder: str = "Crafter",
    item_class: int = 7,
    subclass: int = 0,
    quality: int = 1,
    sell_price: int = 50,
    count: int = 1,
    bound: bool = False,
    quest_item: bool = False,
    entry: int = 0,
    place: str = bank.BANK,
) -> bank.Holding:
    return bank.Holding(
        holder=holder,
        guid=guid,
        template_id=entry or (10000 + guid),
        count=count,
        place=place,
        container_slots=0,
        item=bank.disposition.Item(
            name=name,
            item_class=item_class,
            quality=quality,
            sell_price=sell_price,
            binding=(
                bank.disposition.BIND_ON_PICKUP if bound else bank.disposition.BIND_NONE
            ),
            quest_item=quest_item,
        ),
        bound=bound,
    )


def _member(
    *,
    name: str = "Crafter",
    bag_free: int = 14,
    bank_free: int = 2,
    carried: tuple = (),
    banked: tuple = (),
) -> bank.Member:
    return bank.Member(
        name=name,
        level=60,
        bag_free=bag_free,
        bank_free=bank_free,
        carried=carried,
        banked=banked,
    )


def _stack_and_row(
    guid: int,
    name: str,
    *,
    holder: str = "Crafter",
    item_class: int = 7,
    subclass: int = 0,
    quality: int = 1,
    sell: int = 50,
    bind: int = 0,
    fire_res: int = 0,
    quest_needed: bool = False,
    lock_id: int = 0,
) -> tuple[itemplan.Stack, dict]:
    stack = itemplan.Stack(
        holder=holder,
        loc=itemplan.BANK,
        entry=20000 + guid,
        name=name,
        item_class=item_class,
        subclass=subclass,
        quality=quality,
        count=1,
        sell=sell,
        bind=bind,
        fire_res=fire_res,
        quest_needed=quest_needed,
        guid=guid,
    )
    row = {
        "holder": holder,
        "item_guid": guid,
        "entry": stack.entry,
        "name": name,
        "item_class": item_class,
        "quality": quality,
        "sell_price": sell,
        "lock_id": lock_id,
    }
    return stack, row


def _decision(
    stack: itemplan.Stack,
    route: str,
    *,
    goal: str = itemplan.ROOM,
    reason: str = "surplus",
    confirm: bool = False,
    target: str = "",
) -> itemplan.Decision:
    return itemplan.Decision(
        key=stack.key,
        holder=stack.holder,
        entry=stack.entry,
        name=stack.name,
        count=stack.count,
        from_loc=stack.loc,
        route=route,
        goal=goal,
        reason=reason,
        rule="R1",
        target=target,
        confirm=confirm,
        options=(route,),
    )


class DepositDoorAndProtectionTests(unittest.TestCase):
    def test_room_candidates_skip_plan_leaves_so_sold_goods_never_reenter_bank(self):
        # Trade good in carried bags marked in plan_leaves must not be put down
        # by _room_candidates when a campaign holds bags at room_floor=8.
        thread = _holding(
            101,
            "Fine Spool",
            item_class=bank.ITEM_CLASS_TRADE_GOODS,
            place=bank.BAGS,
        )
        keep_ore = _holding(
            102, "Iron Bar", item_class=bank.ITEM_CLASS_TRADE_GOODS, place=bank.BAGS
        )
        member = _member(bag_free=4, bank_free=20, carried=(thread, keep_ore))
        storage = bank.storage_from(
            {"Crafter": {"tailoring": 300}},
            plan_leaves={101: "item plan sells Fine Spool"},
        )
        result = bank.plan(
            (member,),
            bank.family_from_skills({"Crafter": {"tailoring": 300}}),
            storage=storage,
            room_floor=8,
        )
        deposited_guids = [m.guid for m in result.moves if m.verb == bank.DEPOSIT]
        self.assertNotIn(101, deposited_guids)
        self.assertIn(102, deposited_guids)

    def test_class_reason_still_protects_policy_and_guild_later_ahead_of_plan_leaves(
        self,
    ):
        # Bound (1): _class_reason stays first in storage_reason so a second-set
        # or raid piece placed by bankpolicy never leaves the bank via plan_leaves.
        fire_piece = _holding(
            201,
            "Ember Bracers",
            item_class=bank.ITEM_CLASS_ARMOR,
            quality=3,
            bound=True,
        )
        policy = {
            201: bankpolicy.Placement(
                guid=201,
                holder="Crafter",
                item="Ember Bracers",
                to=bankpolicy.PERSONAL,
                tab=None,
                kind="second_set",
                why="fire resistance set",
            )
        }
        storage = bank.storage_from(
            {"Crafter": {}},
            policy=policy,
            plan_leaves={201: "item plan sells it"},
        )
        self.assertEqual(
            "fire resistance set", bank.storage_reason(fire_piece, storage)
        )


class PersonalBankClearanceSelectionTests(unittest.TestCase):
    def test_priority_order_and_safety_exclusions(self):
        # Source: lead 10:51:42Z bounds — vendor trash & outgrown bound gear first,
        # then patterns/schematics (give to guildmate first, else list), then other
        # auction/give. Untouched: quest items, epics, fire res, Darkmoon, lockboxes.
        routes = frozenset({itemplan.SELL_VENDOR, itemplan.AUCTION, itemplan.GIVE})
        s_trash, r_trash = _stack_and_row(1, "Common Thread", item_class=7, sell=25)
        s_bop, r_bop = _stack_and_row(
            2, "Old Bound Boots", item_class=4, quality=3, sell=15000, bind=1
        )
        s_pat_give, r_pat_give = _stack_and_row(
            3, "Pattern: Silk Cloak", item_class=9, subclass=2, quality=2, sell=500
        )
        s_pat_ah, r_pat_ah = _stack_and_row(
            4, "Schematic: Rifle", item_class=9, subclass=3, quality=2, sell=800
        )
        s_boe_ah, r_boe_ah = _stack_and_row(
            5, "BoE Rare Helm", item_class=4, quality=3, sell=12000, bind=2
        )
        # Protected items that MUST be excluded even if a decision routes them out.
        s_epic, r_epic = _stack_and_row(
            6, "Epic Cleaver", item_class=2, quality=4, sell=44000, bind=2
        )
        s_fire, r_fire = _stack_and_row(
            7,
            "Fire Res Greaves",
            item_class=4,
            quality=3,
            sell=20000,
            bind=1,
            fire_res=10,
        )
        s_quest, r_quest = _stack_and_row(
            8, "Quest Relic", item_class=12, quality=1, sell=100, quest_needed=True
        )
        s_dm, r_dm = _stack_and_row(
            9, "Four of Beasts", item_class=12, quality=3, sell=12500
        )
        s_box, r_box = _stack_and_row(
            10, "Mithril Lockbox", item_class=15, quality=2, sell=250, lock_id=62
        )

        decisions = (
            _decision(s_boe_ah, itemplan.AUCTION),
            _decision(s_pat_ah, itemplan.AUCTION),
            _decision(s_pat_give, itemplan.GIVE, target="Ally"),
            _decision(s_bop, itemplan.SELL_VENDOR, confirm=True),
            _decision(s_trash, itemplan.SELL_VENDOR),
            _decision(s_epic, itemplan.AUCTION),
            _decision(s_fire, itemplan.SELL_VENDOR),
            _decision(s_quest, itemplan.SELL_VENDOR),
            _decision(s_dm, itemplan.AUCTION),
            _decision(s_box, itemplan.SELL_VENDOR),
        )
        plan_ = itemplan.Plan(decisions=decisions, members=())
        pairs = [
            (s_trash, r_trash),
            (s_bop, r_bop),
            (s_pat_give, r_pat_give),
            (s_pat_ah, r_pat_ah),
            (s_boe_ah, r_boe_ah),
            (s_epic, r_epic),
            (s_fire, r_fire),
            (s_quest, r_quest),
            (s_dm, r_dm),
            (s_box, r_box),
        ]

        clear = shadow.personal_bank_clearance(plan_, pairs, routes)
        self.assertEqual({1, 2, 3, 4, 5}, set(clear))
        # Priority order: trash & outgrown bound gear < recipe give < recipe auction < other auction
        self.assertLess(clear[1][0], clear[3][0])
        self.assertLess(clear[2][0], clear[3][0])
        self.assertLess(clear[3][0], clear[4][0])
        self.assertLess(clear[4][0], clear[5][0])
        for protected_guid in (6, 7, 8, 9, 10):
            self.assertNotIn(protected_guid, clear)


class PersonalBankClearancePlanTests(unittest.TestCase):
    def _clear_entries(self):
        return {
            1: (1, "vendor trash"),
            2: (1, "outgrown bound gear"),
            3: (2, "pattern for Ally"),
            4: (3, "schematic for auction"),
            5: (4, "BoE rare for auction"),
        }

    def _banked_five(self):
        return (
            _holding(5, "BoE Rare Helm", item_class=4, quality=3),
            _holding(4, "Schematic: Rifle", item_class=9, quality=2),
            _holding(3, "Pattern: Silk Cloak", item_class=9, quality=2),
            _holding(2, "Old Bound Boots", item_class=4, quality=3, bound=True),
            _holding(1, "Common Thread", item_class=7, quality=1),
        )

    def test_constants_match_specification(self):
        # Source: lead 10:51:42Z and 11:19:17Z bounds.
        self.assertEqual(10, bank.PERSONAL_BANK_CLEAR_FREE_SLOTS)
        self.assertEqual(4, bank.PERSONAL_BANK_CLEAR_VISIT_LIMIT)
        self.assertEqual(24, bank.PERSONAL_BANK_CLEAR_COOLDOWN_HOURS)

    def test_no_clearance_when_bank_has_ten_or_more_free_slots(self):
        member = _member(bag_free=20, bank_free=10, banked=self._banked_five())
        storage = bank.storage_from({"Crafter": {}}, clear_leaves=self._clear_entries())
        result = bank.plan(
            (member,), bank.family_from_skills({"Crafter": {}}), storage=storage
        )
        self.assertEqual([], list(result.moves))

    def test_fetches_at_most_four_in_priority_order_when_bank_under_ten_free(self):
        member = _member(bag_free=20, bank_free=9, banked=self._banked_five())
        storage = bank.storage_from({"Crafter": {}}, clear_leaves=self._clear_entries())
        result = bank.plan(
            (member,), bank.family_from_skills({"Crafter": {}}), storage=storage
        )
        withdrawn = [m.guid for m in result.moves if m.verb == bank.WITHDRAW]
        self.assertEqual([1, 2, 3, 4], withdrawn)
        self.assertTrue(all(bank.is_personal_clear_move(m) for m in result.moves))

    def test_never_fetches_below_eight_free_bag_slots(self):
        # 10 free bag slots -> can only take 2 stacks to stay at 8 free slots.
        member = _member(bag_free=10, bank_free=2, banked=self._banked_five())
        storage = bank.storage_from({"Crafter": {}}, clear_leaves=self._clear_entries())
        result = bank.plan(
            (member,), bank.family_from_skills({"Crafter": {}}), storage=storage
        )
        withdrawn = [m.guid for m in result.moves if m.verb == bank.WITHDRAW]
        self.assertEqual([1, 2], withdrawn)

        # At 8 free bag slots -> takes 0 stacks.
        member_at_floor = _member(bag_free=8, bank_free=2, banked=self._banked_five())
        result_floor = bank.plan(
            (member_at_floor,),
            bank.family_from_skills({"Crafter": {}}),
            storage=storage,
        )
        self.assertEqual([], list(result_floor.moves))

    def test_cooldown_blocks_refetch_for_24_hours(self):
        # Bound (2): guids in clear_cooldown are not fetched again for 24 hours.
        member = _member(bag_free=20, bank_free=2, banked=self._banked_five())
        storage = bank.storage_from(
            {"Crafter": {}},
            clear_leaves=self._clear_entries(),
            clear_cooldown=frozenset({1, 2}),
        )
        result = bank.plan(
            (member,), bank.family_from_skills({"Crafter": {}}), storage=storage
        )
        withdrawn = [m.guid for m in result.moves if m.verb == bank.WITHDRAW]
        self.assertEqual([3, 4, 5], withdrawn)

    def test_policy_protected_item_is_never_cleared_from_personal_bank(self):
        # Bound (1): a second-set or raid piece in bankpolicy is never fetched.
        member = _member(bag_free=20, bank_free=2, banked=self._banked_five())
        policy = {
            2: bankpolicy.Placement(
                guid=2,
                holder="Crafter",
                item="Old Bound Boots",
                to=bankpolicy.PERSONAL,
                tab=None,
                kind="second_set",
                why="raid second set",
            )
        }
        storage = bank.storage_from(
            {"Crafter": {}},
            policy=policy,
            clear_leaves=self._clear_entries(),
        )
        result = bank.plan(
            (member,), bank.family_from_skills({"Crafter": {}}), storage=storage
        )
        withdrawn = [m.guid for m in result.moves if m.verb == bank.WITHDRAW]
        self.assertNotIn(2, withdrawn)
        self.assertEqual([1, 3, 4, 5], withdrawn)

    def test_clearance_moves_alone_do_not_start_a_banker_trip(self):
        # Source: lead 10:51:42Z — "while it stands at a banker anyway".
        tree = ast.parse(BRIDGE_SRC)
        fn = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_bank_trip_wanted"
        )
        ns = {"bank": bank, "_standin_running": lambda names: list(names)}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "bridge.py", "exec"), ns)
        clear_move = bank.Move(
            character="Crafter",
            verb=bank.WITHDRAW,
            guid=1,
            item="Common Thread",
            count=20,
            why=bank.PERSONAL_BANK_CLEAR_PREFIX + "vendor trash",
        )
        normal_move = bank.Move(
            character="Crafter",
            verb=bank.DEPOSIT,
            guid=9,
            item="Iron Bar",
            count=10,
            why="deposit",
        )
        self.assertFalse(ns["_bank_trip_wanted"](["Crafter"], [clear_move], []))
        self.assertTrue(
            ns["_bank_trip_wanted"](["Crafter"], [clear_move, normal_move], [])
        )

    def test_clear_history_splits_24h_cooldown_and_1h_return_grace(self):
        # Bound (2): delivered withdrawal within 24h blocks re-fetch; once past
        # the 1h visit grace window it is also in expired_grace so it returns once.
        import re
        import types

        tree = ast.parse(BRIDGE_SRC)
        fn = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "_fetch_personal_clear_history"
        )
        executed = []
        rows = [
            {
                "command": "withdraw guid:11 count:1",
                "age": 300,
                "source": bank.PERSONAL_BANK_CLEAR_SOURCE,
            },
            {
                "command": "withdraw guid:22 count:20",
                "age": 7200,
                "source": bank.PERSONAL_BANK_CLEAR_SOURCE,
            },
            {"command": "withdraw guid:33 count:1", "age": 7200, "source": "economy"},
        ]

        class _Cur:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def execute(self, sql, params):
                executed.append((sql, params))

            def fetchall(self):
                wanted_source = executed[-1][1][0]
                return [r for r in rows if r["source"] == wanted_source]

        class _Conn:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def cursor(self):
                return _Cur()

        ns = {
            "bank": bank,
            "re": re,
            "campaignplan": types.SimpleNamespace(holes=lambda n: ",".join(["%s"] * n)),
            "_connect": lambda: _Conn(),
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=OSError)
            ),
        }
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "bridge.py", "exec"), ns)
        cooldown, expired = ns["_fetch_personal_clear_history"](["Crafter"])
        self.assertEqual(frozenset({11, 22}), cooldown)
        self.assertEqual(frozenset({22}), expired)
        self.assertNotIn(33, cooldown)
        self.assertNotIn(33, expired)
        self.assertIn("source = %s", executed[0][0])
        self.assertEqual(bank.PERSONAL_BANK_CLEAR_SOURCE, executed[0][1][0])

    def test_craft_stack_withdrawn_an_hour_ago_still_comes_back_out(self):
        # Source: lead 11:37:09Z mend — clear_cooldown stands after _craft_wanted.
        ore = _holding(
            401, "Thorium Ore", item_class=bank.ITEM_CLASS_TRADE_GOODS, entry=10620
        )
        member = _member(bag_free=14, bank_free=2, banked=(ore,))
        storage = bank.storage_from(
            {"Crafter": {"engineering": 300}},
            craft_wants={"Crafter": {10620}},
            clear_cooldown=frozenset({401}),
        )
        result = bank.plan(
            (member,),
            bank.family_from_skills({"Crafter": {"engineering": 300}}),
            storage=storage,
        )
        self.assertEqual(
            [401], [m.guid for m in result.moves if m.verb == bank.WITHDRAW]
        )

    def test_plan_leaves_stack_stays_out_while_expired_clearance_returns_once(self):
        # Source: lead 11:37:09Z mend — plan_leaves withdrawn 2h ago (source='economy')
        # is NOT banked again; expired clearance stack returns once and stays 24h.
        plan_item = _holding(
            501,
            "Old Trade Good",
            item_class=bank.ITEM_CLASS_TRADE_GOODS,
            place=bank.BAGS,
        )
        clear_item = _holding(
            502,
            "Unclaimed Clear",
            item_class=bank.ITEM_CLASS_TRADE_GOODS,
            place=bank.BAGS,
        )
        member = _member(bag_free=4, bank_free=20, carried=(plan_item, clear_item))
        storage = bank.storage_from(
            {"Crafter": {}},
            plan_leaves={501: "item plan sells it"},
            clear_cooldown=frozenset({502}),
        )
        result = bank.plan(
            (member,),
            bank.family_from_skills({"Crafter": {}}),
            storage=storage,
            room_floor=8,
        )
        deposited = [m.guid for m in result.moves if m.verb == bank.DEPOSIT]
        self.assertNotIn(501, deposited)
        self.assertIn(502, deposited)

    def test_insert_bank_tags_clearance_moves_with_own_source(self):
        import types

        tree = ast.parse(BRIDGE_SRC)
        fn = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_insert_bank"
        )
        written = []

        class _Cur:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def execute(self, _sql, params):
                written.append(params)

            lastrowid = 1

        class _Conn:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def cursor(self):
                return _Cur()

            def commit(self):
                pass

        ns = {
            "bank": bank,
            "_quest_log_holds": lambda *_a: False,
            "_outfit_keeps": lambda *_a: False,
            "_connect": lambda: _Conn(),
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=OSError)
            ),
            "log": types.SimpleNamespace(warning=lambda *_a: None),
        }
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "bridge.py", "exec"), ns)
        clear_move = bank.Move(
            character="Crafter",
            verb=bank.WITHDRAW,
            guid=1,
            item="Thread",
            count=20,
            why=bank.PERSONAL_BANK_CLEAR_PREFIX + "surplus",
        )
        normal_move = bank.Move(
            character="Crafter",
            verb=bank.WITHDRAW,
            guid=2,
            item="Ore",
            count=10,
            why="craft want",
        )
        ns["_insert_bank"](clear_move, "withdraw guid:1 count:20")
        ns["_insert_bank"](normal_move, "withdraw guid:2 count:10")
        self.assertEqual(bank.PERSONAL_BANK_CLEAR_SOURCE, written[0][2])
        self.assertEqual("economy", written[1][2])


if __name__ == "__main__":
    unittest.main()
