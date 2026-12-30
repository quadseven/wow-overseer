"""Tests for vault class books: raid-seat-first gifting and surplus vendoring (#2261, D3).

Covers every bound of D3 (Option A):
  1. Class books (item_class=9, required_skill=0, subclass=0, allowable_class>0,
     spell_id>0, excluding librams) are judged against matching-class guild members.
  2. Unlearned matching-class members at or above required_level receive GIVE
     decisions, approved raid seats first (raidteams.seats), at most 1 book per
     member.
  3. Any unlearned member of that class — including a member too low in level —
     keeps the book from being marked SURPLUS or vendored.
  4. Only when 0 matching-class members miss the spell is the class book marked
     SURPLUS with 1 copy kept per kind and excess copies routed to VENDOR (never
     destroyed), allowed through both bankforecast._may_vendor and
     lootpolicy.decide (only when the surplus_class_book judge confirms it).
  5. Outside-guildmate GIVE books are withdrawn under BOOK_GIVE_SOURCE
     ('guildbank-book', excluded from WITHDRAWN_SQL), held out of bank.plan
     deposits via storage.routed, and converted into delivery gifts by
     bankforecast.plan_book_gifts (and itemplan._outside_class_book_route also
     prioritizes approved raid seats).
"""

from __future__ import annotations

from pathlib import Path
import unittest

import bank
import bankforecast
import itemplan
import lootpolicy
from test_itemplan import member, stack

HERE = Path(__file__).resolve().parent.parent

# Class IDs and AllowableClass masks (WoW 3.3.5a bit = 1 << (class_id - 1)).
PRIEST, MAGE, WARLOCK, DRUID = 5, 8, 9, 11
PRIEST_MASK = 1 << (PRIEST - 1)
MAGE_MASK = 1 << (MAGE - 1)
WARLOCK_MASK = 1 << (WARLOCK - 1)
DRUID_MASK = 1 << (DRUID - 1)

# Spells taught by the four classic class books.
SPELL_FORT = 21564  # Prayer of Fortitude II (entry 17414)
SPELL_GOTW = 21849  # Gift of the Wild (entry 17682)
SPELL_AB = 23028  # Arcane Brilliance (entry 18600)
SPELL_SW = 28610  # Shadow Ward IV (entry 22891)


def _book_item(
    entry: int,
    name: str,
    *,
    allowable_class: int,
    required_level: int,
    spell_id: int,
    sell_price: int,
    quality: int = 3,
) -> bankforecast.Item:
    return bankforecast.Item(
        entry=entry,
        name=name,
        item_class=bankforecast.ITEM_CLASS_RECIPE,
        subclass=0,
        quality=quality,
        max_stack=1,
        sell_price=sell_price,
        required_skill=0,
        required_rank=0,
        spell_id=spell_id,
        allowable_class=allowable_class,
        required_level=required_level,
    )


def _member(
    name: str,
    level: int,
    class_id: int,
    *,
    knows: tuple = (),
    family: bool = False,
) -> bankforecast.Member:
    return bankforecast.Member(
        name=name,
        level=level,
        skills={},
        family=family,
        spells=frozenset(knows),
        class_id=class_id,
    )


def _taker(
    name: str,
    *,
    rank: int = 0,
    free_slots: int = 16,
    allowance: dict | None = None,
) -> bankforecast.Withdrawer:
    return bankforecast.Withdrawer(
        name=name,
        rank=rank,
        free_slots=free_slots,
        allowance=dict(allowance or {}),
    )


class ClassBookForecastJudgment(unittest.TestCase):
    """bankforecast.plan judges class books: raid seats first, 1 kept per kind."""

    def test_cave_and_bonkers_replay_gives_3_keeps_low_level_and_vendors_excess(self):
        # Source: D3 specification — raid seats Bunga & Hrunt first, 1 per member,
        # low-level unlearned counts as missing, 1 copy kept per kind when 0 miss.
        fort = _book_item(
            17414,
            "Codex: Prayer of Fortitude II",
            allowable_class=PRIEST_MASK,
            required_level=60,
            spell_id=SPELL_FORT,
            sell_price=14750,
        )
        sw = _book_item(
            22891,
            "Grimoire of Shadow Ward IV",
            allowable_class=WARLOCK_MASK,
            required_level=60,
            spell_id=SPELL_SW,
            sell_price=10000,
        )
        gotw = _book_item(
            17682,
            "Book: Gift of the Wild",
            allowable_class=DRUID_MASK,
            required_level=50,
            spell_id=SPELL_GOTW,
            sell_price=8750,
        )
        ab = _book_item(
            18600,
            "Tome of Arcane Brilliance",
            allowable_class=MAGE_MASK,
            required_level=56,
            spell_id=SPELL_AB,
            sell_price=12000,
        )
        items = {fort.entry: fort, sw.entry: sw, gotw.entry: gotw, ab.entry: ab}
        cave_stacks = [
            bankforecast.Stack(guid=101, entry=fort.entry, count=1, tab=1),
            bankforecast.Stack(guid=201, entry=sw.entry, count=1, tab=1),
            bankforecast.Stack(guid=202, entry=sw.entry, count=1, tab=1),
            bankforecast.Stack(guid=301, entry=gotw.entry, count=1, tab=1),
            bankforecast.Stack(guid=302, entry=gotw.entry, count=1, tab=1),
            bankforecast.Stack(guid=303, entry=gotw.entry, count=1, tab=1),
            bankforecast.Stack(guid=304, entry=gotw.entry, count=1, tab=1),
            bankforecast.Stack(guid=401, entry=ab.entry, count=1, tab=1),
            bankforecast.Stack(guid=402, entry=ab.entry, count=1, tab=1),
        ]
        # Approved Cave raid seats include Bunga (priest) and Hrunt (warlock);
        # Aaron (non-raid priest, alphabetically earlier than Bunga) and
        # Aardvark (non-raid warlock, alphabetically earlier than Hrunt) test
        # that raid seats strictly outrank non-raid guildmates.
        cave_members = [
            _member("Aaron", 60, PRIEST),
            _member("Bunga", 60, PRIEST),
            _member("Mirra", 54, PRIEST),
            _member("Aardvark", 60, WARLOCK),
            _member("Hrunt", 60, WARLOCK),
            _member("Glob", 60, DRUID, knows=(SPELL_GOTW,)),
            _member("Tharn", 26, DRUID),
            _member("Mageone", 60, MAGE, knows=(SPELL_AB,)),
        ]
        fc_cave = bankforecast.plan(
            cave_stacks, items, cave_members, held={}, guild="Cave"
        )
        by_guid = {d.stack.guid: d for d in fc_cave.decisions()}

        # Prayer of Fortitude II -> approved raid seat Bunga (not Aaron).
        self.assertEqual(by_guid[101].action, bankforecast.GIVE)
        self.assertEqual(by_guid[101].taker, "Bunga")
        self.assertTrue(by_guid[101].class_book)

        # Shadow Ward IV (2 stacks) -> raid seat Hrunt first, then Aardvark (1 each).
        self.assertEqual(by_guid[201].action, bankforecast.GIVE)
        self.assertEqual(by_guid[201].taker, "Hrunt")
        self.assertEqual(by_guid[202].action, bankforecast.GIVE)
        self.assertEqual(by_guid[202].taker, "Aardvark")

        # Gift of the Wild (4 stacks): Tharn lvl 26 misses it -> ALL 4 KEEP (LATER).
        for g in (301, 302, 303, 304):
            self.assertEqual(by_guid[g].action, bankforecast.KEEP)
            self.assertEqual(by_guid[g].kind, bankforecast.LATER)
            self.assertFalse(bankforecast._may_vendor(by_guid[g]))

        # Arcane Brilliance (2 stacks): 0 mages miss it -> 1 KEEP, 1 VENDOR.
        ab_actions = sorted(by_guid[g].action for g in (401, 402))
        self.assertEqual(ab_actions, [bankforecast.KEEP, bankforecast.VENDOR])
        vendored = [
            by_guid[g] for g in (401, 402) if by_guid[g].action == bankforecast.VENDOR
        ]
        self.assertTrue(bankforecast._may_vendor(vendored[0]))

        # Single stack when 0 members miss it -> 1 copy kept per kind, 0 vendored.
        fc_single = bankforecast.plan(
            [bankforecast.Stack(guid=501, entry=gotw.entry, count=1, tab=1)],
            {gotw.entry: gotw},
            [_member("Druidone", 60, DRUID, knows=(SPELL_GOTW,))],
            held={},
            guild="Bonkers",
        )
        self.assertEqual(fc_single.decisions()[0].action, bankforecast.KEEP)

    def test_only_one_book_given_per_unlearned_member(self):
        # 3 copies in vault, only 1 unlearned member -> 1 GIVE, 2 KEEP (never 2 to same).
        fort = _book_item(
            17414,
            "Codex: Prayer of Fortitude II",
            allowable_class=PRIEST_MASK,
            required_level=60,
            spell_id=SPELL_FORT,
            sell_price=14750,
        )
        stacks = [
            bankforecast.Stack(guid=601, entry=fort.entry, count=1, tab=1),
            bankforecast.Stack(guid=602, entry=fort.entry, count=1, tab=1),
            bankforecast.Stack(guid=603, entry=fort.entry, count=1, tab=1),
        ]
        members = [_member("Bunga", 60, PRIEST)]
        fc = bankforecast.plan(
            stacks, {fort.entry: fort}, members, held={}, guild="Cave"
        )
        gives = [d for d in fc.decisions() if d.action == bankforecast.GIVE]
        keeps = [d for d in fc.decisions() if d.action == bankforecast.KEEP]
        self.assertEqual(len(gives), 1)
        self.assertEqual(gives[0].taker, "Bunga")
        self.assertEqual(len(keeps), 2)


class ClassBookWithdrawalAndDelivery(unittest.TestCase):
    """Outside-guildmate books withdraw under guildbank-book and stay out of re-deposit."""

    def test_outside_guildmate_book_uses_book_give_source_and_not_withdrawn_for_sale(
        self,
    ):
        fort = _book_item(
            17414,
            "Codex: Prayer of Fortitude II",
            allowable_class=PRIEST_MASK,
            required_level=60,
            spell_id=SPELL_FORT,
            sell_price=14750,
        )
        ab = _book_item(
            18600,
            "Tome of Arcane Brilliance",
            allowable_class=MAGE_MASK,
            required_level=56,
            spell_id=SPELL_AB,
            sell_price=12000,
        )
        stacks = [
            bankforecast.Stack(guid=701, entry=fort.entry, count=1, tab=1),
            bankforecast.Stack(guid=702, entry=ab.entry, count=1, tab=1),
            bankforecast.Stack(guid=703, entry=ab.entry, count=1, tab=1),
        ]
        members = [
            _member("Thorg", 60, 1, family=True),
            _member("Bunga", 60, PRIEST),
            _member("Mageone", 60, MAGE, knows=(SPELL_AB,)),
        ]
        fc = bankforecast.plan(
            stacks, {fort.entry: fort, ab.entry: ab}, members, held={}, guild="Cave"
        )
        takers = (_taker("Thorg", rank=0, free_slots=16),)
        taken = bankforecast.plan_surplus_withdrawals(fc, takers)
        by_guid = {w.stack.guid: w for w in taken}

        # Outside-guildmate GIVE -> family taker withdraws under BOOK_GIVE_SOURCE.
        self.assertIn(701, by_guid)
        self.assertEqual(by_guid[701].character, "Thorg")
        self.assertEqual(by_guid[701].source, bankforecast.BOOK_GIVE_SOURCE)
        self.assertIn("Bunga", by_guid[701].line)

        # Surplus Arcane Brilliance (1 of 2) -> withdrawn under WITHDRAW_SOURCE.
        vendor_ws = [w for w in taken if w.stack.entry == ab.entry]
        self.assertEqual(len(vendor_ws), 1)
        self.assertEqual(vendor_ws[0].source, bankforecast.WITHDRAW_SOURCE)

        # Busy family taker does not withdraw outside-guildmate books.
        taken_busy = bankforecast.plan_surplus_withdrawals(
            fc, takers, busy=frozenset({"Thorg"})
        )
        self.assertFalse(any(w.stack.guid == 701 for w in taken_busy))

        # WITHDRAWN_SQL excludes guildbank-book.
        bf_src = (HERE / "bankforecast.py").read_text(encoding="utf-8")
        sql = bf_src[
            bf_src.index("WITHDRAWN_SQL = (") : bf_src.index("def read_withdrawers")
        ]
        self.assertIn("'guildbank-book'", sql)

    def test_plan_book_gifts_matches_raid_seats_first_and_one_per_member(self):
        rows = [
            {
                "holder": "Thorg",
                "item_guid": 801,
                "entry": 22891,
                "name": "Grimoire of Shadow Ward IV",
                "count": 1,
                "allowable_class": WARLOCK_MASK,
                "required_level": 60,
                "spell_id": SPELL_SW,
            },
            {
                "holder": "Thorg",
                "item_guid": 802,
                "entry": 22891,
                "name": "Grimoire of Shadow Ward IV",
                "count": 1,
                "allowable_class": WARLOCK_MASK,
                "required_level": 60,
                "spell_id": SPELL_SW,
            },
        ]
        members = [
            _member("Aardvark", 60, WARLOCK),
            _member("Hrunt", 60, WARLOCK),
        ]
        gifts = bankforecast.plan_book_gifts(rows, members, guild="Cave")
        self.assertEqual(
            [(g.guid, g.taker) for g in gifts], [(801, "Hrunt"), (802, "Aardvark")]
        )

    def test_routed_withdrawn_book_is_not_redeposited_by_bank_plan(self):
        row = {
            "holder": "Thorg",
            "item_guid": 901,
            "entry": 17414,
            "count": 1,
            "instance_flags": 0,
            "name": "Codex: Prayer of Fortitude II",
            "item_class": bankforecast.ITEM_CLASS_RECIPE,
            "subclass": 0,
            "quality": 3,
            "sell_price": 14750,
            "bonding": 0,
            "bag_family": 0,
            "required_skill": 0,
            "required_rank": 0,
            "start_quest": 0,
            "container_slots": 0,
            "bag": 0,
            "slot": 23,
            "level": 60,
        }
        m = bank.members_from_rows([row], ["Thorg"])[0]
        storage = bank.storage_from(
            {},
            guild={
                "purchased_tabs": 2,
                "deposit_rank_ids": (0,),
                "member_ranks": {"Thorg": 0},
                "tab_items": {0: 50, 1: 50},
            },
            routed={901: "Bunga"},
        )
        planned = bank.plan([m], bank.family_from_skills({}), storage=storage)
        self.assertEqual(planned.guild, ())
        self.assertEqual(planned.moves, ())


class LootPolicyAndItemplanClassBooks(unittest.TestCase):
    """lootpolicy allows vendoring surplus class books only when confirmed; itemplan prefers raid seats."""

    def _book_row(
        self, *, quality: int = 3, required_skill: int = 0, spell_id: int = SPELL_AB
    ):
        return {
            "item_guid": 950,
            "entry": 18600,
            "name": "Tome of Arcane Brilliance",
            "quality": quality,
            "item_class": 9,
            "subclass": 0,
            "inventory_type": 0,
            "required_level": 56,
            "allowable_class": MAGE_MASK,
            "bonding": 0,
            "instance_flags": 0,
            "sell_price": 12000,
            "required_skill": required_skill,
            "spell_id": spell_id,
            "quest_needed": False,
        }

    def test_lootpolicy_allows_vendor_only_when_surplus_class_book_judge_confirms(self):
        row = self._book_row()
        # Without judge or when judge returns False -> shelved (BANK_OR_AUCTION).
        self.assertEqual(
            lootpolicy.decide(row, frozenset({MAGE})).route,
            lootpolicy.BANK_OR_AUCTION,
        )
        self.assertEqual(
            lootpolicy.decide(
                row, frozenset({MAGE}), surplus_class_book=lambda _r: False
            ).route,
            lootpolicy.BANK_OR_AUCTION,
        )
        # With judge returning True -> VENDOR.
        verdict = lootpolicy.decide(
            row, frozenset({MAGE}), surplus_class_book=lambda _r: True
        )
        self.assertEqual(verdict.route, lootpolicy.VENDOR)
        # Rare profession recipe (required_skill > 0) stays protected even if judge returns True.
        prof_row = self._book_row(required_skill=197)
        self.assertEqual(
            lootpolicy.decide(
                prof_row, frozenset({MAGE}), surplus_class_book=lambda _r: True
            ).route,
            lootpolicy.BANK_OR_AUCTION,
        )

    def test_itemplan_outside_class_book_route_prefers_approved_raid_seats(self):
        # Source: D3 requirement — raid seats first (Bunga over alphabetically earlier Aaron),
        # using real family name "Grug" (not guild name) as itemplan_shadow passes live.
        s = stack(
            holder="Grug",
            entry=17414,
            name="Codex: Prayer of Fortitude II",
            item_class=itemplan.C_RECIPE,
            subclass=0,
            quality=3,
            sell=14750,
            bind=itemplan.BIND_NONE,
            soulbound=False,
            required_skill=0,
            required_skill_rank=0,
            allowable_class=PRIEST_MASK,
            req_level=60,
            spell_id=SPELL_FORT,
        )
        ctx = itemplan.Context(
            guild_class_members=[
                ("Aaron", PRIEST, 60, True),
                ("Bunga", PRIEST, 60, False),
            ],
            known_spells={},
        )
        p = itemplan.plan([s], [member("Grug", family="Grug")], ctx=ctx)
        self.assertEqual(p.decisions[0].route, itemplan.GIVE)
        self.assertEqual(p.decisions[0].target, "Bunga")

    def test_family_member_class_book_recipient_uses_give_source_directly(self):
        fort = _book_item(
            17414,
            "Codex: Prayer of Fortitude II",
            allowable_class=PRIEST_MASK,
            required_level=60,
            spell_id=SPELL_FORT,
            sell_price=14750,
        )
        stacks = [bankforecast.Stack(guid=971, entry=fort.entry, count=1, tab=1)]
        members = [_member("Ugga", 60, PRIEST, family=True)]
        fc = bankforecast.plan(
            stacks, {fort.entry: fort}, members, held={}, guild="Cave"
        )
        takers = (_taker("Ugga", rank=1, free_slots=16, allowance={1: 2}),)
        taken = bankforecast.plan_surplus_withdrawals(fc, takers)
        self.assertEqual(len(taken), 1)
        self.assertEqual(taken[0].character, "Ugga")
        self.assertEqual(taken[0].source, bankforecast.GIVE_SOURCE)

    def test_read_withdrawn_books_and_guild_book_members_and_bridge_wiring(self):
        class _Cur:
            def __init__(self, responses):
                self._responses = list(responses)
                self._cur = []
                self.calls = []

            def execute(self, sql, params):
                self.calls.append((sql, list(params)))
                self._cur = self._responses.pop(0) if self._responses else []

            def fetchone(self):
                return self._cur[0] if self._cur else None

            def fetchall(self):
                return list(self._cur)

        cur_books = _Cur([[{"command": "bank withdraw-item guid:701 tab:1"}]])
        self.assertEqual(
            bankforecast.read_withdrawn_books(cur_books, ["Thorg"]), frozenset({701})
        )
        self.assertEqual(bankforecast.read_withdrawn_books(cur_books, []), frozenset())

        cur_guild = _Cur(
            [
                [{"guildid": 23, "guild": "Cave"}],
                [
                    {
                        "name": "Bunga",
                        "level": 60,
                        "class_id": PRIEST,
                        "skill": None,
                        "value": None,
                    }
                ],
                [{"name": "Dunga", "spell": SPELL_FORT}],
            ]
        )
        guild, members = bankforecast.read_guild_book_members(
            cur_guild, ["Thorg"], [SPELL_FORT]
        )
        self.assertEqual(guild, "Cave")
        self.assertEqual(len(members), 1)
        self.assertEqual(members[0].name, "Bunga")
        self.assertFalse(members[0].knows(SPELL_FORT))

        bridge_src = (HERE / "bridge.py").read_text(encoding="utf-8")
        self.assertIn("_deliver_withdrawn_books", bridge_src)
        self.assertIn("_withdrawn_book_routes", bridge_src)
        self.assertIn("_is_surplus_class_book", bridge_src)
        self.assertIn(
            "it.RequiredSkill AS required_skill, it.spellid_2 AS spell_id", bridge_src
        )


if __name__ == "__main__":
    unittest.main()
