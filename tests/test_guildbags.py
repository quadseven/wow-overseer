"""Paid capacity recovery reaches guild members of every role through the real job plan."""

import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

import bag_pressure as bp
import bag_upgrade as bu
import guildbags
import guildjobs
import guildroute
from test_guildjobs import member


def worker(**changes):
    return member(
        "Tailor", level=43, money=20000, free_slots=0, bag_slots=22, **changes
    )


def containers(carried=(), worn=None):
    return bu.Member(
        "Tailor",
        4,
        worn=(bu.Bag("Pouch", 6, used=6, entry=4496),) if worn is None else worn,
        carried=carried,
    )


def vendors():
    return {
        "Tailor": (
            bp.BagVendor(
                900001,
                "Vendor",
                0,
                40,
                offers=(bp.BagOffer(4496, "Pouch", 6, 500),),
            ),
        )
    }


class MaintenanceCapacity(unittest.TestCase):
    def test_a_distant_vendor_uses_the_guild_budget_and_needs_a_far_slot(self):
        distant = {"Tailor": (replace(vendors()["Tailor"][0], yards=1175),)}
        m = worker()
        self.assertEqual(guildbags.plan([m], [containers()], distant)[0], {})
        bags, _ = guildbags.plan(
            [m], [containers()], distant, guildroute.FAR_WALK_YARDS
        )
        self.assertTrue(bags["Tailor"].far)
        self.assertEqual(
            bags["Tailor"].step.walk.command, "walk-to-vendor item:4496 max:20000"
        )
        held = guildjobs.plan(
            [m], bags=bags, far_slots=0, cap=guildroute.FAR_WALK_YARDS
        )
        self.assertNotIn(guildjobs.BAG_ACTION, [s.action for s in held.steps])
        ready = guildjobs.plan(
            [m], bags=bags, far_slots=1, cap=guildroute.FAR_WALK_YARDS
        )
        self.assertEqual([s.action for s in ready.steps], [guildjobs.BAG_ACTION])

    def test_full_backpack_selects_a_paid_bag_in_the_real_guild_plan(self):
        m = worker()
        steps, notes = guildbags.plan([m], [containers()], vendors())
        plan = guildjobs.plan([m], bags=steps)
        self.assertEqual(notes, ())
        self.assertEqual(len(plan.steps), 1)
        step = plan.steps[0]
        self.assertEqual(step.action, guildjobs.BAG_ACTION)
        self.assertEqual(step.walk.command, "walk-to-vendor item:4496")
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows],
            [
                ("buy", "entry:4496 count:1 max:500"),
                ("bot", "e Hitem:4496:0"),
            ],
        )

    def test_an_owned_spare_is_equipped_without_a_vendor_or_spending(self):
        spare = bu.Bag("Satchel", 8, entry=4498, guid=10)
        steps, _ = guildbags.plan([worker()], [containers((spare,))], {})
        step = steps["Tailor"].step
        self.assertIsNone(step.walk)
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows], [("bot", "e Hitem:4498:0")]
        )

    def test_no_purchase_with_full_positions_or_a_purse_below_the_reserve(self):
        full = containers(worn=(bu.Bag("Pouch", 6, used=6),) * 4)
        self.assertEqual(guildbags.plan([worker()], [full], vendors())[0], {})
        poor = replace(worker(), money=bp.bag_reserve(43) + 499)
        self.assertEqual(guildbags.plan([poor], [containers()], vendors())[0], {})

    def test_ineligible_members_and_recent_bag_work_are_left_alone(self):
        for changes in (
            {"eligible": False},
            {"online": False},
            {"alive": False},
            {"in_combat": True},
            {"map_id": None},
            {"map_id": 530},
            {"free_slots": None},
        ):
            with self.subTest(changes=changes):
                self.assertFalse(guildbags.eligible(replace(worker(), **changes)))
        recent = [guildjobs.Recent("Tailor", guildjobs.BAG_ACTION, 1)]
        self.assertFalse(guildbags.eligible(worker(), recent))
        steps, _ = guildbags.plan([worker()], [containers()], vendors())
        self.assertNotIn(
            guildjobs.BAG_ACTION,
            [
                s.action
                for s in guildjobs.plan([worker()], bags=steps, recent=recent).steps
            ],
        )
        self.assertEqual(
            guildjobs.plan([worker()], bags=steps, busy={"Tailor"}).steps, ()
        )

    def test_a_class_quest_still_precedes_the_bag_step(self):
        m = worker()
        bags, _ = guildbags.plan([m], [containers()], vendors())
        quest = replace(bags["Tailor"].step, action="classquest", said="Class quest")
        with mock.patch.object(
            guildjobs, "_quest_first", return_value=((quest, quest.said, "", ""), "")
        ):
            result = guildjobs.plan([m], bags=bags)
        self.assertEqual([s.action for s in result.steps], ["classquest"])


class LiveCaller(unittest.IsolatedAsyncioTestCase):
    async def test_the_running_guild_job_pass_actually_receives_the_bag_step(self):
        from test_guildsocial_bridge import bridge

        m = worker()
        rows = [
            dict(
                holder="Tailor",
                guid=10,
                name="Pouch",
                slots=6,
                used=6,
                bag=0,
                slot=19,
                entry=4496,
                subclass=0,
            )
        ]
        offers = [
            dict(
                entry=900001,
                name="Vendor",
                map_id=0,
                yards=40,
                item=4496,
                item_name="Pouch",
                slots=6,
                price=500,
            )
        ]
        this = SimpleNamespace(
            _class_hunts=None,
            _class_owing=None,
            _equip_room={},
            _guild_still={},
            _class_owed_by={},
            _log_purses=mock.Mock(),
            _boats_first=mock.AsyncMock(),
            _class_book_for_plan=lambda facts: None,
        )
        for name in (
            "_job_fields",
            "_job_gear_offers",
            "_job_supply_offers",
            "_job_pet_offers",
            "_job_weapon_offers",
            "_job_pvp_moves",
        ):
            setattr(this, name, mock.AsyncMock(return_value={}))
        this._job_bag_steps = lambda *args: bridge.Bridge._job_bag_steps(this, *args)
        facts = dict(
            masters={"Cave": "Master"}, crafters={}, stones=(), recent=(), pending=()
        )
        with mock.patch.multiple(
            bridge,
            _kept_with_bank_policy=lambda *args: {},
            _with_purses_and_reserves=lambda members, *args: members,
            _guild_campaign_door=lambda *args: "",
            _potion_leave_stops=lambda *args: (False, frozenset()),
            _fetch_mount_facts=lambda *args: {},
            _crossings_open=lambda: None,
            _crossings_held=dict,
            _job_mail_commands=lambda *args: {},
            _fetch_spots=lambda *args: {},
            FLIGHT_READ_SECONDS=0,
            _job_leveling=lambda *args: None,
            _keep_class_plan=lambda *args: None,
            _fetch_bag_state=lambda *args: rows,
            _fetch_backpack_used=lambda *args: {},
            _fetch_bag_vendors=lambda *args: offers,
        ):
            result = await bridge.Bridge._plan_guild_jobs(
                this, [m], facts, set(), guildroute.MAIL_RUN_YARDS, True
            )
        self.assertEqual([s.action for s in result.steps], [guildjobs.BAG_ACTION])
        self.assertEqual(result.steps[0].rows[0].command, "entry:4496 count:1 max:500")

    async def test_the_bridge_reads_maintenance_bags_and_connects_the_plan(self):
        from test_guildsocial_bridge import bridge

        rows = [
            dict(
                holder="Tailor",
                guid=10,
                name="Pouch",
                slots=6,
                used=6,
                bag=0,
                slot=19,
                entry=4496,
                subclass=0,
            )
        ]
        offers = [
            dict(
                entry=900001,
                name="Vendor",
                map_id=0,
                yards=40,
                item=4496,
                item_name="Pouch",
                slots=6,
                price=500,
            )
        ]
        with (
            mock.patch.object(bridge, "_fetch_bag_state", return_value=rows) as read,
            mock.patch.object(bridge, "_fetch_backpack_used", return_value={}),
            mock.patch.object(bridge, "_fetch_bag_vendors", return_value=offers),
        ):
            steps = await bridge.Bridge._job_bag_steps(
                SimpleNamespace(), [worker()], (), set(), guildroute.MAIL_RUN_YARDS
            )
        read.assert_called_once_with(["Tailor"])
        plan = guildjobs.plan([worker()], bags=steps)
        self.assertEqual(plan.steps[0].rows[0].command, "entry:4496 count:1 max:500")

    async def test_busy_members_never_open_a_vendor_read(self):
        from test_guildsocial_bridge import bridge

        with mock.patch.object(bridge, "_fetch_bag_state") as read:
            steps = await bridge.Bridge._job_bag_steps(
                SimpleNamespace(), [worker()], (), {"Tailor"}, guildroute.MAIL_RUN_YARDS
            )
        self.assertEqual(steps, {})
        read.assert_not_called()


def bags_for(name, carried=(), worn=None):
    return bu.Member(
        name,
        4,
        worn=(bu.Bag("Pouch", 6, used=6, entry=4496),) if worn is None else worn,
        carried=carried,
    )


class WearingABagItAlreadyCarries(unittest.TestCase):
    """#1591: the corps posts ladder bags to the whole guild, but the bag
    step only ever reached a maintenance member short of space, so a raider
    or summoner who collected its posted bag carried it as cargo for good.
    Wearing a bag you already carry is not a purchase and needs no role."""

    def test_a_raider_wears_the_bigger_bag_it_carries(self):
        m = member(
            "Raider",
            role=guildjobs.RAIDER,
            level=43,
            money=20000,
            free_slots=0,
            bag_slots=22,
        )
        spare = bu.Bag("Satchel", 8, entry=4498, guid=10)
        steps, _ = guildbags.plan([m], [bags_for("Raider", (spare,))], {})
        step = steps["Raider"].step
        self.assertIsNone(step.walk)
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows], [("bot", "e Hitem:4498:0")]
        )

    def test_a_summoner_with_an_empty_position_wears_its_carried_bag(self):
        m = member(
            "Summoner",
            role=guildjobs.SUMMONER,
            level=43,
            money=20000,
            free_slots=5,
            bag_slots=22,
        )
        spare = bu.Bag("Satchel", 8, entry=4498, guid=10)
        steps, _ = guildbags.plan([m], [bags_for("Summoner", (spare,), worn=())], {})
        step = steps["Summoner"].step
        self.assertIsNone(step.walk)
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows], [("bot", "e Hitem:4498:0")]
        )

    def test_a_member_with_room_to_spare_still_wears_a_better_carried_bag(self):
        m = replace(worker(), free_slots=10)
        spare = bu.Bag("Satchel", 8, entry=4498, guid=10)
        steps, _ = guildbags.plan([m], [containers((spare,))], {})
        step = steps["Tailor"].step
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows], [("bot", "e Hitem:4498:0")]
        )

    def test_a_raider_or_summoner_short_of_space_buys_a_bag(self):
        """Measured 2026-11-13: 36 of 162 guild members wore no bag at all,
        and only the maintenance role was ever sent to buy one (#2430)."""
        for role in (guildjobs.RAIDER, guildjobs.SUMMONER):
            with self.subTest(role=role):
                m = member(
                    "Raider",
                    role=role,
                    level=43,
                    money=20000,
                    free_slots=0,
                    bag_slots=22,
                )
                offers = {"Raider": vendors()["Tailor"]}
                steps, _ = guildbags.plan([m], [bags_for("Raider")], offers)
                self.assertEqual(
                    [(r.kind, r.command) for r in steps["Raider"].step.rows],
                    [
                        ("buy", "entry:4496 count:1 max:500"),
                        ("bot", "e Hitem:4496:0"),
                    ],
                )


def stocked(*offers):
    return {"Tailor": (replace(vendors()["Tailor"][0], offers=offers),)}


POUCH = bp.BagOffer(4496, "Small Brown Pouch", 6, 500)
SACK = bp.BagOffer(4499, "Huge Brown Sack", 12, 100000)


class TheBestBagThePurseAllows(unittest.TestCase):
    """A member with 30 gold bought a 6-slot pouch: the cheapest bag (#2430)."""

    def test_a_member_who_can_spare_a_quarter_buys_the_bigger_bag(self):
        m = replace(worker(), money=bp.bag_reserve(43) + 4 * SACK.price)
        steps, _ = guildbags.plan([m], [containers()], stocked(POUCH, SACK))
        self.assertEqual(
            steps["Tailor"].step.rows[0].command, "entry:4499 count:1 max:100000"
        )
        self.assertEqual(steps["Tailor"].step.walk.command, "walk-to-vendor item:4499")

    def test_a_member_who_cannot_spare_a_quarter_buys_the_cheapest(self):
        m = replace(worker(), money=bp.bag_reserve(43) + 4 * SACK.price - 1)
        steps, _ = guildbags.plan([m], [containers()], stocked(POUCH, SACK))
        self.assertEqual(
            steps["Tailor"].step.rows[0].command, "entry:4496 count:1 max:500"
        )

    def test_below_the_reserve_nothing_is_bought(self):
        m = replace(worker(), money=bp.bag_reserve(43) + POUCH.price - 1)
        steps, _ = guildbags.plan([m], [containers()], stocked(POUCH, SACK))
        self.assertEqual(steps, {})


class TheBridgeReadsBagsForEveryRole(unittest.IsolatedAsyncioTestCase):
    async def test_a_raiders_carried_bag_reaches_the_plan(self):
        from test_guildsocial_bridge import bridge

        m = member(
            "Raider",
            role=guildjobs.RAIDER,
            level=43,
            money=20000,
            free_slots=0,
            bag_slots=22,
        )
        rows = [
            dict(
                holder="Raider",
                guid=10,
                name="Pouch",
                slots=6,
                used=6,
                bag=0,
                slot=19,
                entry=4496,
                subclass=0,
            ),
            dict(
                holder="Raider",
                guid=11,
                name="Satchel",
                slots=8,
                used=0,
                bag=0,
                slot=23,
                entry=4498,
                subclass=0,
            ),
        ]
        with (
            mock.patch.object(bridge, "_fetch_bag_state", return_value=rows) as read,
            mock.patch.object(bridge, "_fetch_backpack_used", return_value={}),
            mock.patch.object(bridge, "_fetch_bag_vendors", return_value=[]),
        ):
            steps = await bridge.Bridge._job_bag_steps(
                SimpleNamespace(), [m], (), set(), guildroute.MAIL_RUN_YARDS
            )
        read.assert_called_once_with(["Raider"])
        plan = guildjobs.plan([m], bags=steps)
        self.assertEqual([s.action for s in plan.steps], [guildjobs.BAG_ACTION])
        self.assertEqual(plan.steps[0].rows[0].command, "e Hitem:4498:0")
