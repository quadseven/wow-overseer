"""No follower keeps a town errand's aim, and none takes one into a run (#4500).

An ended town errand handed back the leader's aim alone. Three followers kept
theirs (a banker, a point in town), went into a dungeon with them, and one
walked off and died. Each way an errand ends is driven through the errand's own
pass, with the roster's `travel_npc` as a dict.
"""

from __future__ import annotations

import asyncio
import types
import unittest
from unittest import mock

import jobs
import test_townerrand as base
import townerrand as te
from _stub_modules import PYMYSQL, fresh_import

LEAD, OTHER = "Grug", "Bork"  # base.TheAdapter's family
NAMES = [OTHER, LEAD]
KEY = (OTHER, LEAD)
POINT = "at:0:10,20,30"
RUN = "dungeon:blackrock-depths"
TRAINER = "profession trainer"  # learnaim.TRAINER_ROLE, the module's keyword


class World(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def setUp(self):
        self.aims = {LEAD: "vendor", OTHER: "banker"}
        self.job = dict.fromkeys(NAMES, jobs.TOWN_RUN)
        self.inserted = []
        for name, fake in {
            "_current_travel_npc": lambda name: self.aims.get(name, ""),
            "_release_trade_errand": self.swap,
            "_release_learn_aim": lambda name: self.swap(name, TRAINER),
            "_roster_leads": lambda: {LEAD},
            "_jobs_of": lambda names: {n: self.job[n] for n in names},
            "_insert_job": lambda *row: self.inserted.append(row),
            "_campaign_waiting": lambda names: False,
            "_last_job_source": lambda name: self.bridge.TOWN_ERRAND_SOURCE,
        }.items():
            patcher = mock.patch.object(self.bridge, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def swap(self, name, aim):
        """The bridge's guarded UPDATE: only the exact aim is cleared."""
        if self.aims.get(name) != aim:
            return False
        self.aims[name] = ""
        return True


class EveryWayAnErrandEnds(World):
    def setUp(self):
        super().setUp()
        self.errand = base.TheAdapter(
            "test_the_family_is_sent_to_the_capital_and_held_in_town"
        )
        self.errand.setUp()
        fam = self.errand.fam
        fam._town_errand_release = lambda *a: self.bridge.Bridge._town_errand_release(
            fam, *a
        )
        fam._town_errand_step = lambda *a: asyncio.sleep(0, result=False)
        fam._aim_stranded_bag_pressure_members = lambda *a, **k: asyncio.sleep(
            0, result=0
        )

    def ends(self, **state):
        """One pass over an errand in this state: it must end, and with it
        every aim it left on the family."""
        now = self.errand.now
        fields = dict(
            phase=te.STEPS,
            started=now - 600.0,
            phase_since=now - 30.0,
            hub=dict(base.HUB),
            why="bought gear waits in the mailbox for Bork",
        )
        fields.update(state)
        self.errand.ns["_TOWN_ERRANDS"][KEY] = te.State(**fields)
        self.assertFalse(self.errand.tick().active)
        self.assertEqual(self.aims, {LEAD: "", OTHER: ""})

    def test_every_step_ran(self):
        self.errand.fam._town_errand_step = lambda *a: asyncio.sleep(0, result=True)
        self.ends(step=len(te.State(phase=te.STEPS).steps) - 1)

    def test_the_whole_errands_ceiling(self):
        self.ends(started=self.errand.now - te.TOTAL_SECONDS)

    def test_the_walk_never_landed(self):
        self.errand.ns["dataclasses"] = __import__("dataclasses")
        self.errand.positions = {LEAD: base._at(900, 900), OTHER: base._at(900, 900)}
        self.ends(phase=te.GO, phase_since=self.errand.now - te.GO_SECONDS)

    def test_a_run_started(self):
        async def mid_run(names):
            return True

        self.errand.fam._mid_run = mid_run
        self.ends()

    def test_the_campaign_waited_too_long(self):
        self.errand.stall = te.HOLD_CEILING_SECONDS
        self.ends()

    def test_the_bag_room_is_made(self):
        ns = self.errand.ns
        ns["_campaign_waiting"] = lambda names: True
        ns["_bag_hold_stuck"] = lambda names, free, claim_store=None: False
        ns["_fetch_free_slots"] = lambda names: dict.fromkeys(names, 20)
        self.ends(why=te.BAG_PRESSURE_WHY, step=1)

    def test_it_yields_to_a_weapon_trainer(self):
        fam = self.errand.fam
        state = te.start(self.errand.now, dict(base.HUB), "x")
        self.aims[LEAD] = self.bridge._hub_aim(state.hub)
        done = asyncio.run(
            self.bridge.Bridge._town_errand_yield_for_weapon(
                fam, state, NAMES, LEAD, fam.slot, ""
            )
        )
        self.assertTrue(done)
        self.assertEqual(self.aims, {LEAD: "", OTHER: ""})

    def test_the_slot_hears_of_the_leaders_point_only_when_it_is_gone(self):
        self.ends(started=self.errand.now - te.TOTAL_SECONDS)
        slot = self.errand.fam.slot
        self.assertEqual(slot.back, ["vendor"])
        slot.back.clear()
        self.aims[LEAD] = "vendor"
        with mock.patch.object(
            self.bridge, "_release_trade_errand", lambda name, aim: False
        ):
            asyncio.run(
                self.bridge.Bridge._town_errand_release(
                    self.errand.fam, NAMES, LEAD, slot, ""
                )
            )
        self.assertEqual(slot.back, [])

    def test_a_restart_forgot_it(self):
        self.aims[LEAD] = ""
        self.assertEqual(
            sorted(self.bridge._town_errand_release_orphans(NAMES)), sorted(NAMES)
        )
        self.assertEqual(self.aims[OTHER], "")


class WhatIsHandedBack(World):
    def test_an_aim_written_after_the_read_stands(self):
        def read_then_changed(name):
            aim, self.aims[name] = self.aims[name], POINT
            return aim

        with mock.patch.object(self.bridge, "_current_travel_npc", read_then_changed):
            self.assertEqual(self.bridge._hand_back_member_aims(NAMES, (LEAD,)), [])
        self.assertEqual(self.aims[OTHER], POINT)

    def test_a_point_is_handed_back_like_a_keyword(self):
        self.aims[OTHER] = POINT
        self.assertEqual(self.bridge._hand_back_member_aims(NAMES, (LEAD,)), [OTHER])

    def test_the_leaders_aim_is_not_this_passs(self):
        self.bridge._hand_back_member_aims(NAMES, (LEAD,))
        self.assertEqual(self.aims[LEAD], "vendor")

    def test_a_trainer_walk_is_no_town_errand(self):
        self.aims[OTHER] = TRAINER
        self.assertEqual(self.bridge._hand_back_member_aims(NAMES, (LEAD,)), [])
        self.assertEqual(self.aims[OTHER], TRAINER)


class BeforeTheFamilyIsSentIn(World):
    def test_the_followers_aims_are_cleared_a_trainer_walk_too(self):
        for aim in ("banker", POINT, TRAINER):
            with self.subTest(aim):
                self.aims[OTHER] = aim
                self.bridge._clear_aims_for_run(NAMES)
                self.assertEqual(self.aims[OTHER], "")

    def test_the_leaders_aim_is_cleared_too(self):
        # The run waited for a walk to a mailbox that had already ended.
        for aim in ("vendor", POINT, TRAINER):
            with self.subTest(aim):
                self.aims[LEAD] = aim
                self.bridge._clear_aims_for_run(NAMES)
                self.assertEqual(self.aims[LEAD], "")

    def test_a_run_under_way_keeps_its_escorts(self):
        # The module's own walk to the door is a point in the same column.
        self.aims = {LEAD: POINT, OTHER: POINT}
        self.job[LEAD] = RUN
        self.bridge._clear_aims_for_run(NAMES)
        self.assertEqual(self.aims, {LEAD: POINT, OTHER: POINT})

    def drive(self, free):
        cursor = mock.MagicMock(rowcount=1)
        conn = mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.cursor.return_value.__enter__.return_value = cursor
        order = []
        clear = self.bridge._clear_aims_for_run
        with mock.patch.multiple(
            self.bridge,
            _connect=lambda: conn,
            _admission_shadow=lambda *a: lambda gate: None,
            _craft_window_withholds=lambda *a: None,
            _gear_gate=lambda *a: None,
            _fetch_free_slots=lambda names: dict.fromkeys(names, free),
            _floor_release=lambda names, slots: slots,
            _bag_hold_stuck=lambda *a: (),
            _town_first=lambda *a: "",
            _hand_to_town=lambda *a: 0,
            _keep_in_town=lambda *a: None,
            _bag_hold_why=lambda *a: "",
            _clear_aims_for_run=lambda names: (order.append("aims"), clear(names)),
            _insert_job=lambda *row: order.append(row[1]),
        ):
            self.bridge._drive_dungeon("blackrock-depths", 1, NAMES, "overseer:queue")
        return order

    def test_the_queue_clears_them_before_it_writes_the_job(self):
        self.assertEqual(self.drive(free=20), ["aims", RUN, RUN])
        self.assertEqual(self.aims, {LEAD: "", OTHER: ""})

    def test_a_withheld_run_clears_nothing(self):
        self.assertEqual(self.drive(free=0), [])
        self.assertEqual(self.aims, {LEAD: "vendor", OTHER: "banker"})


class AnAimWrittenForOneMember(World):
    def write(self, rowcount):
        conn = mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.cursor.return_value.__enter__.return_value.rowcount = rowcount
        with (
            mock.patch.object(self.bridge, "_connect", lambda: conn),
            mock.patch.object(self.bridge, "_ALONE_AIMS", {}) as known,
        ):
            self.bridge._aim_members_alone([LEAD], POINT)
            return dict(known)

    def test_it_is_remembered_as_the_bridges_own(self):
        self.assertEqual(self.write(rowcount=1), {LEAD: POINT})

    def test_one_that_did_not_land_is_not(self):
        self.assertEqual(self.write(rowcount=0), {})


if __name__ == "__main__":
    unittest.main()
