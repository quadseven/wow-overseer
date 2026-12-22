"""A roster family member learns a carried mount between runs (#2642).

`mountbuy.py` and `guildjobs.mount_step` serve guild members off the roster
whose purses carry purchase orders. The roster path uses the same mount
decision in the gap between dungeon runs (familyclass.py), but can only use a
carried mount. It keeps `FAMILY_RIDING_FLOAT` over the price when reporting why
a purchase waits.
"""

from __future__ import annotations

import os
import types
import unittest
from unittest import mock

import classquest
import familyclass
import guildjobs
import mountbuy
from _stub_modules import PYMYSQL, fresh_import
from test_family_riding import GOLD, RIDING, ago, seat
from test_familyclass import book, member as class_member
from test_mountbuy import PINTO, STOCK


def _load_bridge():
    """Import bridge with a stub discord module because CI runs without discord.py."""
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    stub.Intents = mock.Mock()
    stub.Message = object
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


bridge = _load_bridge()

FACTS = mountbuy.Facts(False, STOCK)
CARRIED = guildjobs.Carried(9001, 2414, 1, 15, 5, name="Reins of the Pinto")


def mount_seat(**over):
    base = dict(
        race=1,
        map_id=0,
        skills={RIDING: (75, 75)},
        money=20 * GOLD,
    )
    base.update(over)
    return seat(**base)


class WhoGetsAMountWalk(unittest.TestCase):
    def step(self, member, facts=FACTS, recent=()):
        return guildjobs.family_mount_step(member, facts, list(recent))

    def test_a_buy_is_never_planned_as_a_vendor_walk(self):
        # The module refuses walk-to-vendor for a roster character, so a walk
        # row would only error on every cooldown and never buy a mount.
        m = mount_seat()
        step, note = self.step(m)
        self.assertIsNone(step)
        self.assertIn("waits to buy a mount", note)
        self.assertIn(m.name, note)
        self.assertIn("no roster character to a vendor", note)
        self.assertNotIn("saves for a mount", note)
        self.assertEqual(
            "%s waits to buy a mount: the module walks no roster character to a vendor"
            % m.name,
            note,
        )

    def test_the_mount_leaves_the_family_float(self):
        broke = mount_seat(money=PINTO.price)
        step, note = self.step(broke)
        self.assertIsNone(step)
        self.assertIn("saves for a mount", note)

    def test_enough_for_mount_and_float_waits_for_a_roster_route(self):
        exact = mount_seat(money=PINTO.price + guildjobs.FAMILY_RIDING_FLOAT)
        step, note = self.step(exact)
        self.assertIsNone(step)
        self.assertIn("waits to buy a mount", note)
        self.assertNotIn("saves for a mount", note)

    def test_a_carried_mount_is_used_without_gold_or_walking(self):
        held = guildjobs.Carried(9001, 2414, 1, 15, 5, name="Reins of the Pinto")
        step, note = self.step(mount_seat(money=0, carried=(held,)))
        self.assertEqual("", note)
        self.assertIsNotNone(step)
        self.assertIsNone(step.walk)
        self.assertEqual(["use entry:2414"], [r.command for r in step.rows])

    def test_full_bags_plan_no_make_room_step_for_a_refused_walk(self):
        junk = guildjobs.Carried(guid=11, entry=900, count=1, quality=0, sell_price=50)
        m = mount_seat(free_slots=0, bag_slots=16, carried=(junk,))
        step, note = self.step(m)
        self.assertIsNone(step)
        self.assertIn("waits to buy a mount", note)
        self.assertIn("no roster character to a vendor", note)


class WhenFamilyMountIsHeld(unittest.TestCase):
    def step(self, member, facts=FACTS, recent=()):
        return guildjobs.family_mount_step(member, facts, list(recent))[0]

    def test_non_family_or_ineligible_takes_no_family_mount_step(self):
        self.assertIsNone(self.step(mount_seat(role=guildjobs.RAIDER)))
        self.assertIsNone(self.step(mount_seat(eligible=False)))

    def test_not_while_offline_dead_or_fighting(self):
        for over in (dict(online=False), dict(alive=False), dict(in_combat=True)):
            self.assertIsNone(self.step(mount_seat(**over)), over)

    def test_a_follower_without_a_carried_mount_says_nothing(self):
        for money in (PINTO.price, 20 * GOLD):
            with self.subTest(money=money):
                m = mount_seat(follows=True, money=money)
                self.assertEqual(guildjobs.family_mount_step(m, FACTS, []), (None, ""))

    def test_a_follower_carrying_a_mount_still_uses_it_where_it_stands(self):
        held = guildjobs.Carried(9001, 2414, 1, 15, 5, name="Reins of the Pinto")
        step = self.step(mount_seat(follows=True, carried=(held,)))
        self.assertIsNotNone(step)
        self.assertIsNone(step.walk)

    def test_unread_ground_never_starts_an_unbounded_walk(self):
        self.assertIsNone(self.step(mount_seat(x=None)))
        self.assertIsNone(self.step(mount_seat(y=None)))
        self.assertIsNone(self.step(mount_seat(map_id=None)))

    def test_not_twice_inside_the_mount_cooldown(self):
        held = mount_seat(carried=(CARRIED,))
        self.assertIsNone(self.step(held, recent=[ago(30, mountbuy.ACTION)]))
        self.assertIsNotNone(self.step(held, recent=[ago(600, mountbuy.ACTION)]))


class InTheFamilyPlan(unittest.TestCase):
    def plan(self, family, mounts=None, busy=(), recent=(), classes=None):
        return guildjobs.plan(
            [],
            classes=book() if classes is None else classes,
            family_members=family,
            mounts=mounts,
            busy=busy,
            recent=recent,
            now=1000.0,
            far_slots=None,
        )

    def test_an_idle_family_member_carrying_a_mount_gets_the_use_step(self):
        plan = self.plan([mount_seat(carried=(CARRIED,))], mounts={"Grugg": FACTS})
        self.assertEqual([s.action for s in plan.steps], [mountbuy.ACTION])
        self.assertEqual([s.holder for s in plan.steps], ["Grugg"])

    def test_saving_for_journeyman_still_uses_the_mount_now(self):
        m = mount_seat(
            level=60, skills={RIDING: (75, 75)}, money=20 * GOLD, carried=(CARRIED,)
        )
        plan = self.plan([m], mounts={"Grugg": FACTS})
        self.assertEqual([s.action for s in plan.steps], [mountbuy.ACTION])

    def test_the_mount_is_planned_once_riding_is_held_not_the_riding_walk(self):
        # #3727: with Apprentice held, the next rank buys through the learn
        # errand, so the family plan holds only the mount step, never a
        # walk-to-trainer row the world refuses for roster characters. A
        # carried mount is used in place; with none carried, the refused
        # vendor walk is dropped too, so nothing is planned (#2642).
        m = mount_seat(
            level=60, skills={RIDING: (75, 75)}, money=300 * GOLD, carried=(CARRIED,)
        )
        plan = self.plan([m], mounts={"Grugg": FACTS})
        self.assertEqual([s.action for s in plan.steps], [mountbuy.ACTION])
        bare = mount_seat(level=60, skills={RIDING: (75, 75)}, money=300 * GOLD)
        self.assertEqual(self.plan([bare], mounts={"Grugg": FACTS}).steps, ())

    def test_class_quest_comes_before_mount(self):
        m = class_member(
            name="Grugg",
            race=3,
            skills={RIDING: (75, 75)},
            money=20 * GOLD,
        )
        plan = self.plan([m], mounts={"Grugg": FACTS})
        self.assertEqual([s.action for s in plan.steps], [classquest.ACTION])

    def test_busy_drive_holds_the_mount_step(self):
        plan = self.plan(
            [mount_seat(carried=(CARRIED,))], mounts={"Grugg": FACTS}, busy={"Grugg"}
        )
        self.assertEqual(plan.steps, ())

    def test_a_family_member_to_buy_a_mount_gets_no_plan_step(self):
        plan = self.plan([mount_seat()], mounts={"Grugg": FACTS})
        self.assertEqual(plan.steps, ())

    def test_family_switch_off_holds_the_mount_step(self):
        with mock.patch.dict(os.environ, {familyclass.ENV_SWITCH: "off"}):
            plan = self.plan([mount_seat(carried=(CARRIED,))], mounts={"Grugg": FACTS})
        self.assertEqual(plan.steps, ())


def _bridge_stub(facts):
    from types import SimpleNamespace

    this = SimpleNamespace(
        _class_hunts=None,
        _class_owing=None,
        _equip_room={},
        _guild_still={},
        _class_owed_by={},
        _log_purses=mock.Mock(),
        _boats_first=mock.AsyncMock(),
        _class_book_for_plan=lambda f: f.get("class_book"),
    )
    for name in (
        "_job_fields",
        "_job_gear_offers",
        "_job_supply_offers",
        "_job_bag_steps",
        "_job_pet_offers",
        "_job_weapon_offers",
        "_job_pvp_moves",
    ):
        setattr(this, name, mock.AsyncMock(return_value={}))
    return this


class BridgeFamilyMountWiring(unittest.IsolatedAsyncioTestCase):
    async def test_bridge_reads_mounts_for_idle_family_members(self):
        guild_member = seat(
            name="Mace", role=guildjobs.RAIDER, skills={}, level=60, money=0
        )
        fam = mount_seat(carried=(CARRIED,))
        seen_members = []

        def fake_mounts(members):
            seen_members.extend(m.name for m in members)
            return {fam.name: FACTS}

        facts = dict(
            masters={"Cave": "Mace"},
            crafters={},
            stones=(),
            recent=(),
            pending=(),
            class_book=book(),
            family_members=[fam],
        )
        this = _bridge_stub(facts)
        with mock.patch.multiple(
            bridge,
            _kept_with_bank_policy=lambda *args: {},
            _with_purses_and_reserves=lambda members, *args: members,
            _guild_campaign_door=lambda *args: "",
            _family_class_state=lambda _facts: ([fam], {}),
            _family_danger=lambda *args: {},
            _fetch_mount_facts=fake_mounts,
            _crossings_open=lambda: None,
            _crossings_held=dict,
            _job_mail_commands=lambda *args: {},
            _job_leveling=lambda *args: None,
            _keep_class_plan=lambda *args: None,
        ):
            plan = await bridge.Bridge._plan_guild_jobs(
                this, [guild_member], facts, set(), 100.0, False
            )
        self.assertIn("Grugg", seen_members)
        self.assertEqual([s.action for s in plan.steps], [mountbuy.ACTION])
        self.assertEqual([s.holder for s in plan.steps], ["Grugg"])

    async def test_dungeon_or_errand_hold_keeps_family_mount_out(self):
        guild_member = seat(
            name="Mace", role=guildjobs.RAIDER, skills={}, level=60, money=0
        )
        fam = mount_seat(carried=(CARRIED,))
        facts = dict(
            masters={"Cave": "Mace"},
            crafters={},
            stones=(),
            recent=(),
            pending=(),
            class_book=book(),
            family_members=[fam],
        )
        this = _bridge_stub(facts)
        conn = mock.MagicMock()
        cur = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
        with mock.patch.multiple(
            bridge,
            _connect=lambda: conn,
            _kept_with_bank_policy=lambda *args: {},
            _with_purses_and_reserves=lambda members, *args: members,
            _guild_campaign_door=lambda *args: "",
            _fetch_queue_roster=lambda: [{"name": fam.name, "family": fam.name}],
            _family_danger=lambda *args: {},
            _fetch_mount_facts=lambda *args: {fam.name: FACTS},
            _crossings_open=lambda: None,
            _crossings_held=dict,
            _job_mail_commands=lambda *args: {},
            _job_leveling=lambda *args: None,
            _keep_class_plan=lambda *args: None,
        ):
            for hold in ("dungeon", "errand"):
                with self.subTest(hold=hold):
                    cur.fetchall.return_value = (
                        [{"leader_name": fam.name}] if hold == "dungeon" else []
                    )
                    errands = {fam.name} if hold == "errand" else set()
                    with mock.patch.object(
                        bridge, "_errand_names", return_value=errands
                    ):
                        plan = await bridge.Bridge._plan_guild_jobs(
                            this, [guild_member], facts, set(), 100.0, False
                        )
                    self.assertEqual(plan.steps, ())


if __name__ == "__main__":
    unittest.main()
