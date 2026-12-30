"""Tests for guild bank lockbox routing (#2261, Option B).

Covers every bound from the 2026-12-30 design:
  1. Able guild rogue exists -> vault lockboxes route as GIVE (not SURPLUS/VENDOR).
  2. No able guild rogue (missing or skill too low) -> SURPLUS -> VENDOR when
     sell_price > 0 and under CONFIRM_VALUE, else KEEP.
  3. At most LOCKBOX_VISIT_STACKS (2) lockboxes per bank pass per rogue.
  4. Rogue keeps WITHDRAW_KEEP_FREE (8) free bag slots after taking lockboxes.
  5. A rogue in `busy` (raid-called or in a run) never receives lockboxes;
     another eligible rogue in the visiting family can take them instead.
  6. `bank.py` skips re-depositing a carried lockbox ONLY when the holder is a
     rogue whose Lockpicking skill opens that lock.
"""

from __future__ import annotations

import unittest

import bank
import bankforecast
import disposition
import lockbox


def _lockbox_item(
    entry: int = 16885,
    name: str = "Heavy Junkbox",
    lock_id: int = 62,
    quality: int = 2,
    sell_price: int = 0,
) -> bankforecast.Item:
    return bankforecast.Item(
        entry=entry,
        name=name,
        item_class=lockbox.LOCKBOX_CLASS,
        subclass=0,
        quality=quality,
        max_stack=1,
        sell_price=sell_price,
        lock_id=lock_id,
    )


def _rogue(
    name: str,
    skill: int,
    *,
    family: bool = True,
    level: int = 60,
) -> bankforecast.Member:
    return bankforecast.Member(
        name=name,
        level=level,
        skills={lockbox.LOCKPICKING: skill},
        family=family,
        class_id=lockbox.ROGUE,
    )


def _warrior(name: str, *, family: bool = True) -> bankforecast.Member:
    return bankforecast.Member(
        name=name,
        level=60,
        skills={},
        family=family,
        class_id=1,
    )


def _withdrawer(
    name: str,
    *,
    rank: int = 1,
    free_slots: int = 14,
    allowance: dict | None = None,
    class_id: int = lockbox.ROGUE,
    lockpicking: int = 300,
) -> bankforecast.Withdrawer:
    return bankforecast.Withdrawer(
        name=name,
        rank=rank,
        free_slots=free_slots,
        allowance=allowance if allowance is not None else {0: 20, 1: 20},
        class_id=class_id,
        lockpicking=lockpicking,
    )


class VaultLockboxForecast(unittest.TestCase):
    """bankforecast.plan routes lockboxes to able guild rogues or surplus."""

    def test_able_guild_rogue_routes_vault_lockboxes_as_give(self):
        # Bound: live Cave has Bork (300) and Thorium Lockbox (lock 62, needs 225).
        item = _lockbox_item(
            entry=5760, name="Thorium Lockbox", lock_id=62, sell_price=2500
        )
        stacks = [
            bankforecast.Stack(guid=101, entry=item.entry, count=1, tab=0),
            bankforecast.Stack(guid=102, entry=item.entry, count=1, tab=0),
        ]
        members = [_rogue("Bork", 300), _warrior("Grug")]
        # Outside carried copy does not flip vault stacks to SURPLUS.
        fc = bankforecast.plan(
            stacks, {item.entry: item}, members, held={item.entry: 1}
        )
        decisions = fc.decisions()
        self.assertEqual(len(decisions), 2)
        self.assertTrue(all(d.action == bankforecast.GIVE for d in decisions))
        self.assertTrue(all(d.kind == bankforecast.NOW for d in decisions))
        self.assertTrue(all(d.taker == "Bork" for d in decisions))
        self.assertTrue(all(d.lock_id == 62 for d in decisions))
        self.assertNotIn(item.entry, fc.over_target)

    def test_no_able_guild_rogue_marks_lockbox_surplus_for_vendor(self):
        # Bound: Sylvi has Lockpicking 18, cannot pick lock 62 (needs 225).
        item = _lockbox_item(
            entry=5760, name="Thorium Lockbox", lock_id=62, sell_price=2500
        )
        stacks = [bankforecast.Stack(guid=201, entry=item.entry, count=1, tab=0)]
        members = [_rogue("Sylvi", 18), _warrior("Grug")]
        fc = bankforecast.plan(stacks, {item.entry: item}, members, held={})
        decisions = fc.decisions()
        self.assertEqual(len(decisions), 1)
        self.assertEqual(decisions[0].action, bankforecast.VENDOR)
        self.assertEqual(decisions[0].kind, bankforecast.SURPLUS)
        takers = [_withdrawer("Grug", rank=0, free_slots=12, class_id=1, lockpicking=0)]
        out = bankforecast.plan_surplus_withdrawals(fc, takers)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].source, bankforecast.WITHDRAW_SOURCE)
        self.assertEqual(out[0].character, "Grug")

    def test_unpickable_lockbox_with_zero_sell_price_stays_keep(self):
        # Lockboxes with SellPrice 0 cannot be vendored and are not withdrawn.
        item = _lockbox_item(
            entry=16885, name="Heavy Junkbox", lock_id=62, sell_price=0
        )
        stacks = [bankforecast.Stack(guid=202, entry=item.entry, count=1, tab=0)]
        fc = bankforecast.plan(stacks, {item.entry: item}, [_warrior("Grug")], held={})
        self.assertEqual(fc.decisions()[0].action, bankforecast.KEEP)
        takers = [_withdrawer("Grug", rank=0, free_slots=14, class_id=1, lockpicking=0)]
        self.assertEqual(bankforecast.plan_surplus_withdrawals(fc, takers), ())


class VaultLockboxWithdrawalBounds(unittest.TestCase):
    """plan_surplus_withdrawals enforces the 2-box cap, 8-free floor, and busy guard."""

    def _forecast_boxes(
        self, count: int, lock_id: int = 62, rogue_name: str = "Deadbeat"
    ):
        item = _lockbox_item(
            entry=5760, name="Thorium Lockbox", lock_id=lock_id, sell_price=2500
        )
        stacks = [
            bankforecast.Stack(guid=300 + i, entry=item.entry, count=1, tab=0)
            for i in range(count)
        ]
        members = [_rogue(rogue_name, 254), _rogue("Zinja", 251, family=False)]
        return bankforecast.plan(stacks, {item.entry: item}, members, held={})

    def test_rogue_takes_at_most_two_boxes_per_bank_pass(self):
        # Bound: 2 boxes max per bank pass even with 20 free slots and 5 boxes waiting.
        fc = self._forecast_boxes(5)
        takers = [_withdrawer("Deadbeat", free_slots=20, lockpicking=254)]
        out = bankforecast.plan_surplus_withdrawals(fc, takers)
        self.assertEqual(len(out), 2)
        self.assertTrue(all(w.character == "Deadbeat" for w in out))
        self.assertTrue(all(w.source == bankforecast.GIVE_SOURCE for w in out))

    def test_rogue_keeps_eight_free_slots_after_lockboxes(self):
        # Bound: WITHDRAW_KEEP_FREE = 8 (10->2, 9->1, 8->0).
        fc = self._forecast_boxes(5)
        for free, expected in ((10, 2), (9, 1), (8, 0), (5, 0)):
            takers = [_withdrawer("Deadbeat", free_slots=free, lockpicking=254)]
            out = bankforecast.plan_surplus_withdrawals(fc, takers)
            self.assertEqual(len(out), expected, "free_slots=%d" % free)

    def test_raid_called_or_in_run_rogue_gets_zero_boxes_and_other_rogue_takes(self):
        # Bound: never a rogue whom a raid has called or who is in a run.
        fc = self._forecast_boxes(5)
        takers = [
            _withdrawer("Deadbeat", free_slots=14, lockpicking=254),
            _withdrawer("Zinja", free_slots=14, lockpicking=251),
        ]
        out = bankforecast.plan_surplus_withdrawals(
            fc, takers, busy=frozenset({"Deadbeat"})
        )
        self.assertEqual(len(out), 2)
        self.assertTrue(all(w.character == "Zinja" for w in out))

    def test_underskilled_rogue_and_non_rogue_cannot_take_high_lock_give(self):
        # Bound: Sylvi (18) cannot take lock 62 (needs 225); Grug (warrior) cannot.
        fc = self._forecast_boxes(3, lock_id=62, rogue_name="Bork")
        takers = [
            _withdrawer("Sylvi", free_slots=14, class_id=lockbox.ROGUE, lockpicking=18),
            _withdrawer("Grug", free_slots=14, class_id=1, lockpicking=0),
        ]
        self.assertEqual(bankforecast.plan_surplus_withdrawals(fc, takers), ())

    def test_underskilled_rogue_can_take_low_lock_box_it_opens(self):
        # Sylvi (18) CAN open lock 5 (needs 1).
        fc = self._forecast_boxes(3, lock_id=5, rogue_name="Bork")
        takers = [
            _withdrawer("Sylvi", free_slots=14, class_id=lockbox.ROGUE, lockpicking=18)
        ]
        out = bankforecast.plan_surplus_withdrawals(fc, takers)
        self.assertEqual(len(out), 2)
        self.assertTrue(all(w.character == "Sylvi" for w in out))


class BankLockboxGuard(unittest.TestCase):
    """bank.py skips depositing a lockbox ONLY when the holder can open that lock."""

    def _plan_with(self, holder: str, lock_id: int, lockpickers: dict) -> bank.Plan:
        item = disposition.Item(
            name="Thorium Lockbox",
            holder=holder,
            quality=2,
            known=True,
            binding=disposition.BIND_NONE,
            quest_item=False,
            item_class=bank.ITEM_CLASS_MISC,
            sell_price=2500,
        )
        holding = bank.Holding(
            holder=holder,
            guid=9001,
            place=bank.BAGS,
            count=1,
            container_slots=0,
            item=item,
            template_id=5760,
            lock_id=lock_id,
            bound=False,
        )
        member = bank.Member(
            name=holder,
            level=60,
            bag_free=10,
            bank_free=10,
            carried=(holding,),
        )
        storage = bank.storage_from(
            {},
            guild={"purchased_tabs": 1, "tab_free": {0: 20}, "depositors": [holder]},
            lockpickers=lockpickers,
        )
        return bank.plan([member], disposition.Family(), storage=storage)

    def test_able_rogue_does_not_redeposit_lockbox(self):
        # Bork (300) opens lock 62 (225) -> stays in bags for lockbox.py.
        p = self._plan_with("Bork", 62, {"Bork": 300})
        self.assertEqual(p.moves, ())
        self.assertEqual(p.guild, ())

    def test_underskilled_rogue_still_deposits_lockbox(self):
        # Sylvi (18) cannot open lock 62 (225) -> still deposited.
        p = self._plan_with("Sylvi", 62, {"Sylvi": 18})
        self.assertEqual(len(p.moves) + len(p.guild), 1)

    def test_non_rogue_still_deposits_lockbox(self):
        # Grug is not in lockpickers -> still deposited even for lock 5 (needs 1).
        p = self._plan_with("Grug", 5, {"Bork": 300})
        self.assertEqual(len(p.moves) + len(p.guild), 1)


class LiveShapeLockboxReplay(unittest.TestCase):
    """Replay against the 2026-12-30 live Bonkers (22) and Cave (19) lockbox counts."""

    def test_withdrawers_parses_class_id_and_lockpicking_from_rows(self):
        rows = [
            {
                "name": "Bork",
                "rank_id": 1,
                "class_id": lockbox.ROGUE,
                "lockpicking": 300,
                "tab": 0,
                "rights": bankforecast.GUILD_BANK_RIGHT_VIEW_TAB,
                "per_day": 10,
                "used": 0,
            },
            {
                "name": "Grug",
                "rank_id": 0,
                "class_id": 1,
                "lockpicking": 0,
                "tab": 0,
                "rights": bankforecast.GUILD_BANK_RIGHT_VIEW_TAB,
                "per_day": 0,
                "used": 0,
            },
        ]
        ws = {
            w.name: w for w in bankforecast.withdrawers(rows, {"Bork": 12, "Grug": 12})
        }
        self.assertTrue(ws["Bork"].can_pick(62))
        self.assertFalse(ws["Grug"].can_pick(5))

    def test_bonkers_22_and_cave_19_all_route_to_give_and_cap_two_per_rogue(self):
        # Source: lead live read 2026-12-30 10:38:28Z.
        # Bonkers: 22 boxes (lock 62: 15, 61: 2, 60: 2, 5: 1, 23: 1, 24: 1);
        # rogues Deadbeat 254, Elbowbone 252, Zinja 251, Cooltusk 250, Elfabulous 250.
        bonkers_spec = [(62, 15), (61, 2), (60, 2), (5, 1), (23, 1), (24, 1)]
        items = {}
        stacks = []
        guid = 1000
        for lock_id, count in bonkers_spec:
            entry = 5000 + lock_id
            items[entry] = _lockbox_item(
                entry=entry, name="Box %d" % lock_id, lock_id=lock_id, sell_price=1000
            )
            for _ in range(count):
                guid += 1
                stacks.append(
                    bankforecast.Stack(guid=guid, entry=entry, count=1, tab=0)
                )
        members = [
            _rogue("Deadbeat", 254),
            _rogue("Elbowbone", 252),
            _rogue("Zinja", 251, family=False),
            _rogue("Cooltusk", 250, family=False),
            _rogue("Elfabulous", 250, family=False),
        ]
        fc = bankforecast.plan(stacks, items, members, held={})
        self.assertEqual(len(fc.decisions()), 22)
        self.assertTrue(all(d.action == bankforecast.GIVE for d in fc.decisions()))
        # One bank pass with Deadbeat busy and Zinja/Cooltusk free gives 2 each = 4.
        takers = [
            _withdrawer("Deadbeat", free_slots=14, lockpicking=254),
            _withdrawer("Zinja", free_slots=14, lockpicking=251),
            _withdrawer("Cooltusk", free_slots=10, lockpicking=250),
        ]
        out = bankforecast.plan_surplus_withdrawals(
            fc, takers, busy=frozenset({"Deadbeat"})
        )
        self.assertEqual(len(out), 4)
        self.assertEqual(sum(1 for w in out if w.character == "Deadbeat"), 0)
        self.assertEqual(sum(1 for w in out if w.character == "Zinja"), 2)
        self.assertEqual(sum(1 for w in out if w.character == "Cooltusk"), 2)

        # Cave: 19 boxes (lock 62: 11, 5: 4, 24: 2, 61: 1, 23: 1);
        # rogues Bork 300, Whakk 250.
        cave_spec = [(62, 11), (5, 4), (24, 2), (61, 1), (23, 1)]
        cave_items = {}
        cave_stacks = []
        for lock_id, count in cave_spec:
            entry = 6000 + lock_id
            cave_items[entry] = _lockbox_item(
                entry=entry, name="Box %d" % lock_id, lock_id=lock_id, sell_price=1000
            )
            for _ in range(count):
                guid += 1
                cave_stacks.append(
                    bankforecast.Stack(guid=guid, entry=entry, count=1, tab=0)
                )
        cave_fc = bankforecast.plan(
            cave_stacks,
            cave_items,
            [_rogue("Bork", 300), _rogue("Whakk", 250)],
            held={},
        )
        self.assertEqual(len(cave_fc.decisions()), 19)
        self.assertTrue(all(d.action == bankforecast.GIVE for d in cave_fc.decisions()))


if __name__ == "__main__":
    unittest.main()
