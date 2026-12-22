"""The family pays for the next guild bank tab when the item plan needs it (#4485).

A guild with one tab had 64 of 98 slots free. The item plan gave all 64 to three
members' gear and left two members with full bags and nowhere to put theirs.
The gifts for the next tab waited for 98 of 98, so nobody was asked. They now
start when two plans in a row fill every free slot and still hold gear for the
guild bank. The price, the donors and the share of each stay as they are.
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

import guildbank
import itemplan
import itemplan_reads
import itemplan_route as route
import lootpolicy
from _stub_modules import PYMYSQL, fresh_import
from itemplan import Context
from test_itemplan_route import bank_it, green, member, pairs_of, plan_of

GOLD = 10_000
SPACING = guildbank.TAB_WANT_SPACING_SECONDS


def keep_it(row, holder):
    return lootpolicy.Verdict(lootpolicy.UPGRADE, "an upgrade for Zrog", ("Zrog",))


def short_of(stacks, free, judge=bank_it):
    """guild_bank_short for one full member whose own bank has no slot."""
    vault = {("Fam", itemplan.GUILD_TAB_MATERIALS): free}
    plan = plan_of(
        stacks,
        Context(fire_gear=frozenset(), guild_free=vault),
        [member(carried_slots=len(stacks), bank_slots=0)],
    )
    pairs = pairs_of(stacks)
    routed = route.routes_for(plan, pairs, judge)
    return route.guild_bank_short(plan, pairs, judge, routed, vault), plan


class ThePlanRanOutOfSlots(unittest.TestCase):
    def test_gear_past_the_free_slots_is_a_shortage(self):
        short, plan = short_of([green(i) for i in range(40)], free=2)
        given = [d for d in plan.decisions if d.route == itemplan.GUILD_BANK]
        self.assertEqual(len(given), 2)
        self.assertTrue(any(d.stuck for d in plan.decisions))
        self.assertTrue(short)

    def test_enough_slots_is_none(self):
        self.assertFalse(short_of([green(i) for i in range(3)], free=60)[0])

    def test_pieces_the_loot_policy_keeps_out_of_the_vault_do_not_count(self):
        short, _plan = short_of([green(i) for i in range(40)], free=2, judge=keep_it)
        self.assertFalse(short)

    def test_a_slot_given_to_a_refused_piece_is_still_free(self):
        # Two slots, both given to pieces the policy refuses. The policy lets
        # two or three of the others in: two fit those slots, the third does not.
        stacks = [green(i) for i in range(40)]
        _short, plan = short_of(stacks, free=2)
        guid = {s.key: r["item_guid"] for s, r in pairs_of(stacks)}
        stuck = [guid[d.key] for d in plan.decisions if d.stuck]

        def judge_for(allowed):
            return lambda row, holder: (
                bank_it if row["item_guid"] in allowed else keep_it
            )(row, holder)

        self.assertFalse(short_of(stacks, 2, judge_for(set(stuck[:2])))[0])
        self.assertTrue(short_of(stacks, 2, judge_for(set(stuck[:3])))[0])

    def test_no_free_slot_is_left_to_the_full_tabs_rule(self):
        # A family that may not deposit reads as no free slot too.
        self.assertFalse(short_of([green(i) for i in range(40)], free=0)[0])

    def test_a_policy_that_cannot_be_read_is_no_shortage(self):
        def unread(row, holder):
            raise route.JudgeError("down")

        self.assertFalse(short_of([green(i) for i in range(40)], 2, unread)[0])


class TwoPlansInARow(unittest.TestCase):
    def setUp(self):
        self.want = guildbank.TabWant()

    def note(self, short, at):
        return self.want.note(("Zug", "Oz"), 1, short, at)

    def test_one_reading_asks_for_nothing(self):
        self.assertFalse(self.note(True, 0.0))
        self.assertIsNone(self.want.wanted("Zug", 1, 1.0))

    def test_the_second_makes_the_tab_wanted_and_says_so_once(self):
        self.note(True, 0.0)
        self.assertTrue(self.note(True, SPACING))
        self.assertIs(self.want.wanted("Zug", 1, SPACING), True)
        self.assertFalse(self.note(True, 2 * SPACING))

    def test_a_plan_without_the_shortage_starts_the_count_again(self):
        self.note(True, 0.0)
        self.note(False, SPACING)
        self.assertFalse(self.note(True, 2 * SPACING))
        self.assertIsNone(self.want.wanted("Zug", 1, 2 * SPACING))

    def test_one_odd_reading_does_not_end_it_and_two_do(self):
        for step in range(2):
            self.note(True, step * SPACING)
        self.note(False, 2 * SPACING)
        self.assertIsNone(self.want.wanted("Zug", 1, 2 * SPACING))
        self.note(False, 3 * SPACING)
        self.assertIs(self.want.wanted("Zug", 1, 3 * SPACING), False)

    def test_a_plan_is_counted_ten_minutes_after_the_one_before(self):
        self.assertTrue(self.want.due("Zug", 1, 0.0))
        self.note(True, 0.0)
        self.assertFalse(self.want.due("Zug", 1, SPACING - 1))
        self.assertTrue(self.want.due("Zug", 1, SPACING))

    def test_an_old_answer_is_no_answer(self):
        self.note(True, 0.0)
        late = guildbank.TAB_WANT_STALE_SECONDS + 1
        self.assertFalse(self.note(True, late), "the first plan is too old to count")

    def test_a_tab_just_bought_starts_no_wish_for_the_next(self):
        self.note(True, 0.0)
        self.note(True, SPACING)
        self.assertIsNone(self.want.wanted("Zug", 2, SPACING))


class TheFamilyIsAsked(unittest.TestCase):
    def gifts(self, purchased=1, **over):
        chars = {
            "Zug": {"level": 60, "purse": 8 * GOLD},
            "Oz": {"level": 60, "purse": 900 * GOLD},
        }
        return guildbank.plan_tab_gifts(
            chars,
            master="Zug",
            purchased_tabs=purchased,
            master_purse=8 * GOLD,
            **over,
        )

    def test_on_the_terms_of_a_full_bank(self):
        wanted = self.gifts(tab_wanted=True)
        full = self.gifts(tabs_full=True)
        self.assertEqual(
            [(g.donor, g.taker, g.copper) for g in wanted],
            [(g.donor, g.taker, g.copper) for g in full],
        )
        self.assertEqual(wanted[0].copper, guildbank.TAB_GIFT_CAP_COPPER)
        self.assertIn("item plan", wanted[0].why)

    def test_the_raid_tab_takes_no_gear_so_it_is_not_asked_for(self):
        self.assertEqual(self.gifts(purchased=2, tab_wanted=True), ())
        self.assertIsNone(guildbank.next_gear_tab(2))
        self.assertEqual(guildbank.next_gear_tab(1), 1)

    def test_a_tab_with_room_still_asks_nobody(self):
        self.assertEqual(self.gifts(), ())


class TheBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def setUp(self):
        self.clock = mock.Mock(return_value=1000.0)
        for target, name, value in (
            (self.bridge.time, "monotonic", self.clock),
            (self.bridge, "_TAB_WANT", guildbank.TabWant()),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def note(self, free=2, stacks=40, vault=None):
        gear = [green(i) for i in range(stacks)]
        vault = {("Fam", 0): free} if vault is None else vault
        plan = plan_of(
            gear,
            Context(fire_gear=frozenset(), guild_free=vault),
            [member(carried_slots=stacks, bank_slots=0)],
        )
        pairs = pairs_of(gear)
        routed = route.routes_for(plan, pairs, bank_it)
        self.bridge._note_tab_want(("Zug", "Oz"), plan, pairs, bank_it, routed, vault)

    def saving(self, items=34, purchased=1):
        setup = {"tab_items": {0: items}, "master": "Zug"}
        return self.bridge._saving_for_tab(setup, purchased)

    def test_two_plans_make_one_log_line_with_the_reason(self):
        with self.assertNoLogs(level="INFO"):
            self.note()
            self.note()  # the same minute: not a second plan
        self.clock.return_value += SPACING
        with self.assertLogs(level="INFO") as logs:
            self.note()
        self.assertEqual(len(logs.output), 1)
        self.assertIn("tab 1 (250 gold) is wanted for Zug, Oz", logs.output[0])
        self.assertIn("all 2 free slot(s)", logs.output[0])
        self.clock.return_value += SPACING
        with self.assertNoLogs(level="INFO"):
            self.note()

    def test_the_gifts_follow_two_plans(self):
        setup = {
            "master": "Zug",
            "purchased_tabs": 1,
            "tab_items": {0: 34},
            "master_mailed_copper": 0,
        }
        facts = {
            "Zug": {"level": 60, "purse": 8 * GOLD},
            "Oz": {"level": 60, "purse": 900 * GOLD},
        }
        with (
            mock.patch.object(
                self.bridge, "_fetch_guild_bank_setup", return_value=setup
            ),
            mock.patch.object(
                self.bridge, "_natural_contributors", return_value=frozenset(facts)
            ),
            mock.patch.object(self.bridge.townerrand, "in_range", return_value=True),
        ):

            def ask():
                return self.bridge._tab_gifts(["Zug", "Oz"], facts, None, {})

            self.note()
            self.assertEqual(ask(), ())
            self.clock.return_value += SPACING
            self.note()
            self.assertEqual([g.donor for g in ask()], ["Oz"])

    def test_the_master_keeps_the_gold_until_two_plans_say_no(self):
        self.assertTrue(self.saving(), "a restart must not bank the gifts away")
        self.note(free=60, stacks=3)
        self.assertTrue(self.saving())
        self.clock.return_value += SPACING
        self.note(free=60, stacks=3)
        self.assertFalse(self.saving())

    def test_full_tabs_save_as_before_and_the_raid_tab_does_not(self):
        self.assertTrue(self.saving(items=98))
        self.assertFalse(self.saving(purchased=2))
        self.assertFalse(self.saving(purchased=0))

    def test_a_full_tab_still_counts_as_bought(self):
        # The plan's read names every bought tab, a full one with 0 free slots,
        # so its length is the number of tabs bought and never points back at a
        # tab the guild has.
        guild = {
            "purchased_tabs": 2,
            "tab_items": {0: 98, 1: 40},
            "deposit_rank_ids": (1,),
            "member_ranks": {"Zug": 1},
        }
        free = itemplan_reads._guild_free(["Zug"], "Fam", lambda names: guild)
        self.assertEqual(free, {("Fam", 0): 0, ("Fam", 1): 58})
        # Tabs 0 and 1 are bought; what is left is the raid tab.
        self.assertIsNone(guildbank.next_gear_tab(len(free)))

    def test_an_unread_guild_bank_counts_nothing(self):
        self.note(vault={})
        self.assertTrue(self.bridge._TAB_WANT.due("Zug", 1, 1000.0))


if __name__ == "__main__":
    unittest.main()
