"""The town errand: one bounded trip to the capital, every step while parked.

The dev realm, 2026-09-27: three rounds of fixes to the separate mail and
vendor passes moved slots worn by almost nothing, because the family was
always walking when a row was written. `townerrand` parks the family first.
Pinned here: the states and their exits, and the bridge adapter driven
tick by tick against fakes, including that no mail take is written for a
member who is not standing at the mailbox.
"""

import ast
import asyncio
import copy
import dataclasses
import pathlib
import types
import unittest
from unittest import mock

import bag_pressure
import claims
import deathcells
import gearup
import guildbank
import guildwork
import jev_family_intent
import hearthcast
import hearthcast_data
import learnaim
import mailrun
import professions
import situation
import townerrand as te
import townslot
import towntrip

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)
# Parse the bridge once; _functions selects from this cached tree instead of
# re-parsing the full source for every test that extracts a function.
_BRIDGE_FUNCTIONS = [
    node
    for node in ast.walk(ast.parse(BRIDGE))
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
]
HUB = {"map_id": 0, "x": 100.0, "y": 100.0, "z": 10.0, "auctioneer": "Auctioneer"}
HOME = {"map_id": 1, "x": -1035.1, "y": -3676.0, "z": 23.1, "bind": True}
FACTS = {
    "Bork": {"equipped": {"finger1": 21}, "purse": 800},
    "Grug": {"equipped": {"head": 45}, "purse": 500000},
}


def _at(x, y, map_id=0):
    return {"map_id": map_id, "pos_x": x, "pos_y": y}


def _bound_at_home(*names):
    """Every name's hearthstone bound at HOME, as bridge._movement_reads reads it."""
    return {
        n: situation.Point(HOME["map_id"], HOME["x"], HOME["y"], HOME["z"])
        for n in names
    }


# wow-dev 2026-09-29: the head bound at the Gilded Rose in Stormwind, four
# members bound at the Ratchet inn in the Barrens.
STORMWIND_BIND = {"map_id": 0, "x": -8877.0, "y": 652.0, "z": 96.0, "bind": True}


class TheStates(unittest.TestCase):
    def test_gear_in_the_post_starts_it(self):
        why = te.should_start(
            te.State(), now=0, in_run=False, mail_gear={"Bork": 3}, facts={}
        )
        self.assertIn("Bork", why)

    def test_usable_supply_gap_starts_a_bounded_between_run_errand(self):
        why = te.should_start(
            te.State(),
            now=0,
            in_run=False,
            mail_gear={},
            facts={},
            supply_gaps=("Grog drink", "Og food"),
        )
        self.assertEqual("family short of usable supplies: Grog drink, Og food", why)

    def test_supply_errand_still_cannot_interrupt_a_run_or_hold_past_ceiling(self):
        args = dict(now=100.0, mail_gear={}, facts={}, supply_gaps=("Og drink",))
        self.assertEqual("", te.should_start(te.State(), in_run=True, **args))
        self.assertEqual(
            "",
            te.should_start(
                te.State(), in_run=False, stalled=te.HOLD_CEILING_SECONDS, **args
            ),
        )

    def test_a_short_member_with_its_own_gold_starts_it(self):
        facts = {
            "Bork": {"equipped": {"finger1": 21, "mainhand": 30}, "purse": 800},
            "Grug": {"equipped": {"head": 45, "mainhand": 40}, "purse": 50000},
        }
        why = te.should_start(
            te.State(), now=0, in_run=False, mail_gear={}, facts=facts
        )
        self.assertIn("Grug", why)
        self.assertNotIn("Bork", why)  # 8 silver is not enough to shop with

    def test_a_member_with_no_weapon_starts_it_when_a_sibling_can_fund_it(self):
        # wow-dev 2026-09-28: the level 35 mage and priest wore no main hand,
        # and the warrior carried 54 gold. A missing weapon is reason enough,
        # and a broke member goes when the family can pay for it.
        facts = {
            "Og": {
                "equipped": {
                    s: 20
                    for s in (
                        "head",
                        "chest",
                        "legs",
                        "feet",
                        "hands",
                        "wrist",
                        "waist",
                        "back",
                        "neck",
                        "shoulder",
                        "finger1",
                        "finger2",
                        "trinket1",
                        "trinket2",
                        "offhand",
                        "ranged",
                    )
                },
                "purse": 800,
            },
            "Grug": {"equipped": {"mainhand": 40}, "purse": 540000},
        }
        why = te.should_start(
            te.State(), now=0, in_run=False, mail_gear={}, facts=facts
        )
        self.assertIn("Og (no weapon)", why)
        poor = dict(facts, Grug={"equipped": {"mainhand": 40}, "purse": 800})
        self.assertEqual(
            "",
            te.should_start(te.State(), now=0, in_run=False, mail_gear={}, facts=poor),
        )

    def test_the_family_is_funded_before_the_post_is_collected(self):
        self.assertEqual(te.FUND, te.STEP_ORDER[0])
        self.assertLess(te.STEP_ORDER.index(te.FUND), te.STEP_ORDER.index(te.MAIL))
        self.assertLess(te.STEP_ORDER.index(te.MAIL), te.STEP_ORDER.index(te.VENDOR))

    def test_not_in_a_run_not_twice_and_not_inside_the_cooldown(self):
        args = dict(now=100.0, mail_gear={"Bork": 1}, facts={})
        self.assertEqual("", te.should_start(te.State(), in_run=True, **args))
        self.assertEqual(
            "", te.should_start(te.start(0, HUB, "x"), in_run=False, **args)
        )
        ended = te.State(phase=te.DONE, ended=50.0)
        self.assertEqual("", te.should_start(ended, in_run=False, **args))
        later = dict(args, now=50.0 + te.COOLDOWN_SECONDS)
        self.assertTrue(te.should_start(ended, in_run=False, **later))

    def test_go_waits_for_the_leader_at_the_mailbox(self):
        s = te.start(0.0, HUB, "why")
        s2, line = te.advance(s, 10.0, gathered=True)
        self.assertEqual(te.GO, s2.phase)
        s3, line = te.advance(s, 20.0, leader_at_hub=True)
        self.assertEqual(te.GATHER, s3.phase)
        self.assertIn("gathers", line)

    def test_a_walk_that_never_lands_releases_the_family(self):
        s, line = te.advance(te.start(0.0, HUB, "w"), te.GO_SECONDS)
        self.assertEqual(te.DONE, s.phase)
        self.assertIn("did not land", line)

    def test_gather_then_every_step_in_order_then_release(self):
        s = te.start(0.0, HUB, "w")
        s, _ = te.advance(s, 1.0, leader_at_hub=True)
        s, _ = te.advance(s, 2.0, gathered=True)
        seen = []
        t = 3.0
        while s.phase == te.STEPS:
            seen.append(s.current_step)
            s, line = te.advance(s, t, step_done=True)
            t += 1.0
        self.assertEqual(list(te.STEP_ORDER), seen)
        self.assertEqual(te.DONE, s.phase)
        self.assertIn("every step ran", line)

    def test_a_step_that_never_finishes_is_cut_at_its_window(self):
        at_mail = te.STEP_ORDER.index(te.MAIL)
        s = te.State(
            phase=te.STEPS, started=0.0, phase_since=0.0, step=at_mail, hub=HUB
        )
        s2, _ = te.advance(s, te.STEP_SECONDS[te.MAIL] - 1)
        self.assertEqual(te.MAIL, s2.current_step)
        s3, line = te.advance(s, te.STEP_SECONDS[te.MAIL])
        self.assertEqual(te.EQUIP, s3.current_step)
        self.assertIn("ran out of time", line)

    def test_the_ceiling_and_a_dungeon_run_both_release(self):
        s = te.start(0.0, HUB, "w")
        self.assertEqual(te.DONE, te.advance(s, te.TOTAL_SECONDS)[0].phase)
        self.assertEqual(te.DONE, te.advance(s, 5.0, in_run=True)[0].phase)

    def test_home_unless_the_head_already_stands_by_a_capital(self):
        home = dict(HOME)
        self.assertEqual(home, te.choose_hub(home, HUB, _at(3000, 3000)))
        self.assertEqual(HUB, te.choose_hub(home, HUB, _at(150, 150)))
        self.assertEqual(HUB, te.choose_hub({}, HUB, _at(3000, 3000)))
        self.assertEqual({}, te.choose_hub({}, {}, _at(0, 0)))

    def test_a_bag_room_errand_from_kalimdor_does_not_cross_the_sea(self):
        # Grug's family, wow-dev 2026-10-24: door on Kalimdor, head bound in
        # Stormwind (map 0), a Ratchet mailbox (map 1) on the head's map.
        ratchet = {"map_id": 1, "x": -956.0, "y": -3745.0, "z": 5.0}
        door = _at(-4600, -2400, 1)
        pick = te.choose_hub(STORMWIND_BIND, ratchet, door, te.BAG_PRESSURE_WHY)
        self.assertEqual(ratchet, pick)
        # Other errands keep the home town, and a home on the head's own map
        # is still home.
        self.assertEqual(STORMWIND_BIND, te.choose_hub(STORMWIND_BIND, ratchet, door))
        self.assertEqual(HOME, te.choose_hub(HOME, ratchet, door, te.BAG_PRESSURE_WHY))
        # With no capital mailbox on his map the home town is the only choice.
        self.assertEqual(
            STORMWIND_BIND,
            te.choose_hub(STORMWIND_BIND, {}, door, te.BAG_PRESSURE_WHY),
        )

    def test_a_bag_room_errand_from_inside_an_instance_does_not_cross_the_sea(self):
        # Grug's family, wow-dev 2026-10-24: inside Razorfen Downs (map 129),
        # head bound in Stormwind (map 0). He stands, for the errand, at the
        # door on Kalimdor, so the Kalimdor capital wins over the Stormwind
        # home.
        entrances = {"129": {"map": 1, "x": -4666.5, "y": -2536.8}}
        ratchet = {"map_id": 1, "x": -956.0, "y": -3745.0, "z": 5.0}
        inside = _at(2593.9, 1124.6, 129)
        standing = te.errand_standing(inside, entrances)
        self.assertEqual(_at(-4666.5, -2536.8, 1), standing)
        pick = te.choose_hub(STORMWIND_BIND, ratchet, standing, te.BAG_PRESSURE_WHY)
        self.assertEqual(ratchet, pick)
        # On a continent, in an instance with no known door, and with no
        # reading, he stands where he is read.
        on_kalimdor = _at(-4600, -2400, 1)
        self.assertIs(on_kalimdor, te.errand_standing(on_kalimdor, entrances))
        unknown = _at(10, 10, 999)
        self.assertIs(unknown, te.errand_standing(unknown, entrances))
        self.assertIsNone(te.errand_standing(None, entrances))
        self.assertIs(inside, te.errand_standing(inside, {}))

    def test_members_beyond_a_walk_from_home_hearth(self):
        positions = {
            "Grug": _at(3000, 3000),
            "Bork": _at(-990, -3700, 1),
            "Og": _at(0, 0),
            "Ugga": _at(-1040, -3670, 0),
        }
        names = ["Bork", "Grug", "Og", "Ugga", "Zed"]
        binds = _bound_at_home(*names)
        self.assertEqual(
            ["Grug", "Ugga"],
            te.to_hearth(HOME, positions, names, {"Og"}, binds),
        )
        self.assertEqual([], te.to_hearth(HUB, positions, names))

    def test_a_hearthstone_lands_at_its_own_bind_so_only_the_bound_cast(self):
        # wow-dev 2026-09-29 21:17: the errand's hub was the mailbox by the
        # head's bind (Stormwind) and all five "hearthed there first". Four
        # were bound at Ratchet: they landed in the Barrens, the head stayed in
        # Stormwind, and the family stood on two continents.
        names = ["Bork", "Grog", "Grug", "Og", "Ugga"]
        stormwind = situation.Point(0, -8866.0, 667.0, 98.0)
        ratchet = situation.Point(1, -943.0, -3720.0, 8.0)
        binds = {
            "Grug": stormwind,
            "Bork": ratchet,
            "Grog": ratchet,
            "Og": ratchet,
            "Ugga": ratchet,
        }
        # The Stockade's graveyard, well past a walk from the mailbox.
        positions = {n: _at(-8770.0, 1400.0) for n in names}
        self.assertEqual(
            ["Grug"], te.to_hearth(STORMWIND_BIND, positions, names, binds=binds)
        )

    def test_nobody_casts_when_casting_would_leave_the_family_on_two_continents(self):
        # The head bound in Stormwind, standing in the Barrens with four members
        # bound in Ratchet: his stone would take him alone.
        names = ["Bork", "Grog", "Grug", "Og", "Ugga"]
        ratchet = situation.Point(1, -943.0, -3720.0, 8.0)
        binds = {n: ratchet for n in names}
        binds["Grug"] = situation.Point(0, -8866.0, 667.0, 98.0)
        positions = {n: _at(-1000.0, -3700.0, 1) for n in names}
        cast = te.to_hearth(STORMWIND_BIND, positions, names, binds=binds)
        self.assertEqual([], cast)
        self.assertFalse(te.hub_reachable(STORMWIND_BIND, positions, "Grug", cast))
        # The head who does cast reaches it; one on the hub's map walks.
        self.assertTrue(te.hub_reachable(STORMWIND_BIND, positions, "Grug", ["Grug"]))
        self.assertTrue(
            te.hub_reachable(STORMWIND_BIND, {"Grug": _at(0, 0, 0)}, "Grug", [])
        )

    def test_a_member_with_no_bind_reading_is_not_hearthed(self):
        positions = {"Bork": _at(3000, 3000), "Grug": _at(3000, 3000)}
        binds = {"Grug": situation.Point(0, -8870.0, 650.0, 96.0)}
        self.assertEqual(
            ["Grug"],
            te.to_hearth(STORMWIND_BIND, positions, ["Bork", "Grug"], binds=binds),
        )
        # No reading at all is every bind unknown: nobody casts.
        self.assertEqual([], te.to_hearth(STORMWIND_BIND, positions, ["Bork", "Grug"]))

    def test_a_bind_on_the_hubs_map_but_across_the_continent_does_not_count(self):
        positions = {"Og": _at(3000, 3000)}
        far = {"Og": situation.Point(0, -5000.0, -900.0, 400.0)}
        self.assertEqual([], te.to_hearth(STORMWIND_BIND, positions, ["Og"], binds=far))

    def test_the_leader_is_not_aimed_during_the_cast(self):
        s = te.start(0.0, HOME, "why", hearthed=True)
        self.assertFalse(te.aim_now(s, 10.0))
        self.assertTrue(te.aim_now(s, te.HEARTH_SECONDS))
        self.assertTrue(te.aim_now(te.start(0.0, HOME, "why"), 0.0))

    def test_in_range_is_planar_and_same_map(self):
        self.assertTrue(te.in_range(HUB, _at(105, 105), 10))
        self.assertFalse(te.in_range(HUB, _at(120, 100), 10))
        self.assertFalse(te.in_range(HUB, _at(100, 100, 1), 10))
        self.assertFalse(te.in_range(HUB, None, 10))


class TheHoldCeiling(unittest.TestCase):
    """The errand is a hold, and a hold outlasts no ceiling (wow-dev 2026-09-29)."""

    FACTS = {
        "Og": {"equipped": {"finger1": 21}, "purse": 500000},
        "Grug": {"equipped": {"mainhand": 40}, "purse": 500000},
    }

    def start(self, stalled):
        return te.should_start(
            te.State(),
            now=0,
            in_run=False,
            mail_gear={},
            facts=self.FACTS,
            stalled=stalled,
        )

    def test_the_ceiling_is_the_one_the_gear_and_bag_gates_use(self):
        self.assertEqual(
            bag_pressure.CAMPAIGN_RESUME_CEILING_SECONDS, te.HOLD_CEILING_SECONDS
        )

    def test_a_campaign_that_has_waited_past_the_ceiling_is_not_held_again(self):
        # 58 minutes without a run, and the run was requested 15 seconds ago.
        self.assertEqual("", self.start(58 * 60.0))

    def test_bag_pressure_starts_an_errand_after_the_campaign_ceiling(self):
        why = te.should_start(
            te.State(),
            now=0,
            in_run=False,
            mail_gear={},
            facts=self.FACTS,
            stalled=58 * 60.0,
            bag_pressure_needed=True,
        )
        self.assertEqual(te.BAG_PRESSURE_WHY, why)

    def test_a_campaign_inside_the_ceiling_is_still_held_for_gear(self):
        self.assertIn("Og", self.start(10 * 60.0))
        self.assertIn("Og", self.start(0.0))

    def test_an_errand_in_flight_is_released_when_the_campaign_passes_the_ceiling(self):
        state = te.start(0.0, HUB, "why")
        held, line = te.advance(state, 100.0, stalled=10 * 60.0)
        self.assertTrue(held.active, line)
        gone, line = te.advance(state, 100.0, stalled=46 * 60.0)
        self.assertFalse(gone.active)
        self.assertIn("waited 46 minutes", line)

    def test_bag_pressure_errand_survives_the_campaign_ceiling(self):
        state = te.start(0.0, HUB, te.BAG_PRESSURE_WHY)
        held, line = te.advance(
            state,
            100.0,
            stalled=58 * 60.0,
            bag_pressure_needed=True,
        )
        self.assertTrue(held.active, line)
        self.assertEqual("", line)

    def test_a_profession_loop_errand_survives_the_campaign_ceiling(self):
        # wow-dev 2026-11-17: Zug's family had waited 1017 minutes for a run
        # while stuck at the bag floor. should_start lets the loop's errand
        # through the ceiling, and advance released it on its first pass, so
        # the family never left for the vendor and the hold never cleared.
        state = te.start(0.0, HUB, te.LOOP_WHY + "Oz (0) below 8 free bag slots")
        held, line = te.advance(state, 7.0, stalled=1017 * 60.0)
        self.assertTrue(held.active, line)
        self.assertEqual("", line)

    def test_a_loop_errand_still_ends_at_its_own_total_ceiling(self):
        state = te.start(0.0, HUB, te.LOOP_WHY + "Oz (0) below 8 free bag slots")
        gone, line = te.advance(state, te.TOTAL_SECONDS + 1.0, stalled=1017 * 60.0)
        self.assertFalse(gone.active)
        self.assertIn("ceiling", line)

    def test_a_loop_errand_still_ends_when_its_walk_never_lands(self):
        state = te.start(0.0, HUB, te.LOOP_WHY + "Oz (0) below 8 free bag slots")
        gone, line = te.advance(state, te.GO_SECONDS + 1.0, stalled=1017 * 60.0)
        self.assertFalse(gone.active)
        self.assertIn(te.DID_NOT_LAND, line)

    def test_a_gear_errand_is_still_released_past_the_campaign_ceiling(self):
        state = te.start(0.0, HUB, "Og short of gear with gold to spend")
        gone, line = te.advance(state, 100.0, stalled=1017 * 60.0)
        self.assertFalse(gone.active)
        self.assertIn("waited 1017 minutes", line)


class TheErrandEndsWhenTheRoomIsMade(unittest.TestCase):
    """#2116. wow-dev 2026-11-08: the vendor step was done at 14:04 and the
    family sat through bank, tidy, equip, hand-down, fund and mail until 14:27,
    when the 45 minute campaign ceiling released it; the run began at 14:34."""

    def in_steps(self, why=te.BAG_PRESSURE_WHY):
        state = te.start(0.0, HUB, why)
        state, _ = te.advance(state, 10.0, leader_at_hub=True)
        state, _ = te.advance(state, 20.0, gathered=True)
        state, line = te.advance(state, 30.0, step_done=True)
        self.assertEqual(te.STEPS, state.phase, line)
        return state

    def test_the_room_ends_a_bag_room_errand_after_its_vendor_step(self):
        state = self.in_steps()
        self.assertEqual(te.BANK, state.current_step)
        held, line = te.advance(state, 40.0)
        self.assertTrue(held.active, line)
        gone, line = te.advance(state, 40.0, bag_room_made=True)
        self.assertEqual(te.DONE, gone.phase)
        self.assertIn("bag room is made", line)

    def test_the_room_ends_it_on_the_walk_too(self):
        state = te.start(0.0, HUB, te.BAG_PRESSURE_WHY)
        gone, line = te.advance(state, 60.0, bag_room_made=True)
        self.assertEqual(te.DONE, gone.phase)
        self.assertIn("bag room is made", line)

    def test_an_errand_for_gear_is_not_ended_by_room(self):
        state = self.in_steps("bought gear waits in the mailbox for Bork")
        held, line = te.advance(state, 40.0, bag_room_made=True)
        self.assertTrue(held.active, line)

    def test_the_default_is_no_room_made(self):
        state = self.in_steps()
        held, line = te.advance(state, 40.0)
        self.assertTrue(held.active, line)


class TheRoomTheCampaignWaitsFor(unittest.TestCase):
    def test_the_measured_zug_family_has_room(self):
        # wow-dev 2026-11-08, 22:42 UTC: waited the 45 minute ceiling on this.
        free = {"Oz": 12, "Uzza": 12, "Zork": 11, "Zrog": 7, "Zug": 4}
        self.assertTrue(bag_pressure.bag_room_made(free))

    def test_a_member_at_the_modules_floor_is_not_room(self):
        free = {"Oz": 12, "Uzza": 12, "Zork": 11, "Zrog": 7, "Zug": 3}
        self.assertFalse(bag_pressure.bag_room_made(free))

    def test_no_reading_is_not_room(self):
        self.assertFalse(bag_pressure.bag_room_made({}))
        self.assertFalse(bag_pressure.bag_room_made(None))


def _functions(*names):
    out = []
    for node in _BRIDGE_FUNCTIONS:
        if node.name in names:
            # A fresh copy per caller, as a per-call parse gave, so no test
            # shares a mutable node with another.
            out.append(copy.deepcopy(node))
    assert len(out) == len(names), [n.name for n in out]
    return out


class Slot:
    def __init__(self):
        self.reserved = []
        self.back = []

    def handed_back(self, aim):
        self.back.append(aim)

    def reserve(self, claimant, now, why):
        self.reserved.append(claimant)

    def unreserve(self, claimant):
        self.reserved.append("-" + claimant)


class Family:
    """The bridge as the errand sees it, and the world it reads."""

    def __init__(self, test):
        self.t = test
        self._claims = claims.Claims()
        self.slot = Slot()
        self.aims = []
        self.vendor_passes = 0

    async def _mid_run(self, names):
        return False

    def _cohort_town_slot(self, key=None):
        return self.slot

    async def _settled_positions(self, names):
        return dict(self.t.positions)

    async def _claim_town_slot(self, claimant, leader, aim, urgent=False, cohort=None):
        self.aims.append((claimant, leader, aim))
        return True

    async def _vendor_once(self, cohort=None):
        self.vendor_passes += 1


class TheAdapter(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.positions = {"Grug": _at(400, 400), "Bork": _at(401, 400)}
        self.written = []
        self.jobs = []
        self.home = {}
        self.hearths = []
        self.hearthed = frozenset()
        self.binds = {}
        self.stall = 0.0
        self.unloaded = frozenset()
        letters = [
            {
                "holder": "Bork",
                "mail_id": 9,
                "money": 0,
                "cod": 0,
                "delivered": 1,
                "expire_time": 5,
                "item_guid": 77,
                "inventory_type": 5,
                "required_level": 30,
                "holder_level": 35,
            },
        ]
        ns = {
            "claims": claims,
            # A pause passes at once and tells the test how long it was.
            "asyncio": types.SimpleNamespace(
                to_thread=asyncio.to_thread, sleep=self.pause
            ),
            "_pass_completed": lambda name: True,
            "log": types.SimpleNamespace(info=lambda *a, **k: None),
            "time": types.SimpleNamespace(monotonic=lambda: self.now),
            "townerrand": te,
            "towntrip": towntrip,
            "mailrun": mailrun,
            "TOWN_COUNTER_YARDS": 8,
            "GIVE_RETRY_MINUTES": 10,
            "TOWN_ERRAND_CLAIMANT": "town errand",
            "_TOWN_ERRANDS": {},
            "_TOWN_ERRAND_MARKS": {},
            "_TOWN_ERRAND_FUNDED": {},
            "_TOWN_ERRAND_BOUGHT": {},
            "gearup": gearup,
            "learnaim": learnaim,
            "guildwork": guildwork,
            "guildbank": guildbank,
            "_TAB_WANT": guildbank.TabWant(),
            "_fetch_guild_bank_setup": lambda names: self.setup,
            "_natural_contributors": lambda cands, names: frozenset(cands),
            "TOWN_ERRAND_SETTLE_SECONDS": 60.0,
            "_insert_fund_letter": lambda gift, command: (
                self.written.append((gift.donor, gift.taker, command)) or 1
            ),
            "_family_of": lambda cohort: (["Bork", "Grug"], "Grug"),
            "_cohort_key": lambda cohort: None,
            "_family_label": lambda cohort: "",
            "_fetch_gearup_facts": lambda names: FACTS,
            "_mail_gear_holders": lambda names: {"Bork": 1},
            "_fetch_teams": lambda names: {"Grug": "alliance"},
            # The capital is read on the leader's own fresh snapshot, so an
            # absent leader finds none, as _ERRAND_AUCTIONEERS_SQL does.
            # Without a standing it reads the leader's own snapshot map.
            "_fetch_capital_hub": lambda leader, team, standing=None: (
                self.capital(standing or self.positions[leader])
                if leader in self.positions
                else {}
            ),
            "guildjobs": types.SimpleNamespace(
                entrances=lambda: {"129": {"map": 1, "x": -4666.5, "y": -2536.8}}
            ),
            "_fetch_positions": lambda names: {
                n: self.positions[n] for n in names if n in self.positions
            },
            "_TOWN_ERRAND_HEAD_AWAY": set(),
            "TOWN_ERRAND_SOURCE": "overseer:town-errand",
            "_fetch_bind_hub": lambda leader: dict(self.home),
            "_movement_reads": lambda names: {
                "binds": self.binds,
                "hearthed": self.hearthed,
            },
            "_current_travel_npc": lambda name: "",
            "_release_learn_aim": lambda name: False,
            "_queue_stall_floor": lambda names: self.stall,
            "_campaign_waiting": lambda names: False,
            "bag_pressure": bag_pressure,
            "_BAG_HOLD": {},
            "_BAG_HOLD_STUCK": {},
            "_insert_hearth": lambda name, source: self.hearths.append(name) or 1,
            "_town_errand_jobs": lambda names: self.jobs.append("town run") or 2,
            "_hub_aim": lambda hub: "at:0:100,100,10",
            "_fetch_mail": lambda names: letters,
            # The split read is the same rows and the letters left out of them.
            "_fetch_mail_split": lambda names: (
                ns["_fetch_mail"](names),
                self.unloaded,
            ),
            "_recent_mail_keys": lambda minutes: set(),
            "_fetch_free_slots": lambda names: {"Bork": 5, "Grug": 5},
            "_fetch_town_worn": lambda names: [],
            "_fetch_town_carried": lambda names: [],
            "_fetch_town_spells": lambda names: [],
            "_insert_mail": lambda take, command: (
                self.written.append((take.character, command)) or 1
            ),
        }
        module = ast.Module(
            body=_functions(
                "_town_errand_once",
                "_town_errand_start",
                "_say_errand_waits_for_run",
                "_town_errand_release_trainer",
                "_town_errand_aim",
                "_town_errand_step",
                "_town_errand_mail",
                "_town_errand_fund",
                "_tab_gifts",
                "_town_errand_regroup",
                "_bag_errand_needed",
                "_bag_hold_stuck",
            ),
            type_ignores=[],
        )
        exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source
        self.ns = ns
        self.fam = Family(self)
        self.fam._town_errand_start = lambda *a: ns["_town_errand_start"](self.fam, *a)
        self.fam._town_errand_release_trainer = lambda *a: ns[
            "_town_errand_release_trainer"
        ](self.fam, *a)
        self.fam._town_errand_aim = lambda *a: ns["_town_errand_aim"](self.fam, *a)
        self.fam._town_errand_step = lambda *a: ns["_town_errand_step"](self.fam, *a)
        self.fam._town_errand_mail = lambda *a: ns["_town_errand_mail"](self.fam, *a)
        self.fam._town_errand_fund = lambda *a: ns["_town_errand_fund"](self.fam, *a)
        self.fam._town_errand_regroup = lambda *a: ns["_town_errand_regroup"](
            self.fam, *a
        )

    setup = None

    async def pause(self, seconds):
        self.now += seconds

    def capital(self, standing):
        return dict(HUB)

    def tick(self, seconds=30.0):
        self.now += seconds
        asyncio.run(self.ns["_town_errand_once"](self.fam))
        return self.ns["_TOWN_ERRANDS"][("Bork", "Grug")]

    def start_for_room(self, gap, waits, needed=True):
        self.ns["_campaign_waiting"] = lambda names: True
        self.ns["_bag_errand_needed"] = lambda *a: needed
        self.ns["_released_floor_members"] = lambda names, store: frozenset()
        self.ns["_mail_gear_holders"] = lambda names: {}
        self.ns["_fetch_free_slots"] = lambda names: {"Bork": 0, "Grug": 9}
        self.ns["_errand_sale_waits"] = lambda names, now: waits
        self.set_off = []
        self.ns["_note_errand_set_off"] = lambda *a: self.set_off.append(a)
        ended = te.State(ended=self.now - gap)
        return asyncio.run(
            self.ns["_town_errand_start"](
                self.fam, ended, ["Bork", "Grug"], "Grug", False, self.now, ""
            )
        )

    def test_a_waiting_sale_starts_after_half_an_hour(self):
        # #4485: a family held for bag room, its hold not yet released, waited
        # out two hours with a dozen stacks a vendor would buy.
        self.assertTrue(self.start_for_room(1800.0, waits=True).active)
        self.assertEqual(
            self.set_off, [(["Bork", "Grug"], te.BAG_PRESSURE_WHY, self.now)]
        )

    def test_nothing_to_sell_waits_the_two_hours(self):
        self.assertFalse(self.start_for_room(7199.0, waits=False).active)
        self.assertTrue(self.start_for_room(7200.0, waits=False).active)

    def test_a_family_that_needs_no_room_is_not_sent(self):
        self.assertFalse(self.start_for_room(1800.0, waits=True, needed=False).active)

    def test_the_family_is_sent_to_the_capital_and_held_in_town(self):
        state = self.tick()
        self.assertEqual(te.GO, state.phase)
        self.assertEqual(["town run"], self.jobs)
        self.assertIn("town errand", self.fam.slot.reserved)
        self.assertEqual(("town errand", "Grug", "at:0:100,100,10"), self.fam.aims[-1])

    def at_the_raid_door(self, phase):
        """Grug's family far from its bind, its raid run in `phase`
        as bridge._staging_phase reads it ("" when it is in none)."""
        self.home = dict(HOME)
        self.binds = _bound_at_home("Grug", "Bork")
        self.positions = {
            "Grug": _at(-7556.7, -1237.0),
            "Bork": _at(-7560.0, -1237.0),
        }
        self.ns["townslot"] = townslot
        self.ns["_staging_phase"] = lambda leader: phase

    def test_no_errand_takes_the_family_home_from_a_raid_door(self):
        # Read live, Upper Spire orders 329 and 343 (#3734): the errand
        # hearthed the raid head's family home at 2026-12-13 06:23:38 and
        # 2026-12-21 01:11:53, in the middle of ASSEMBLE, and the head then
        # missed the staging deadline.
        for phase in ("ASSEMBLE", "RESTAGE", "ENTER"):
            with self.subTest(phase=phase):
                self.at_the_raid_door(phase)
                state = self.tick()
                self.assertFalse(state.active)
                self.assertEqual([], self.hearths)
                self.assertEqual([], self.jobs)
                self.assertEqual([], self.fam.aims)

    def test_the_same_family_goes_home_when_no_raid_is_at_the_door(self):
        self.at_the_raid_door("")
        self.assertTrue(self.tick().active)
        self.assertEqual(["Bork", "Grug"], sorted(self.hearths))

    def test_a_dungeon_run_that_is_staging_is_judged_as_before(self):
        self.at_the_raid_door("GATHERING")
        self.assertTrue(self.tick().active)

    def test_an_errand_under_way_ends_when_the_raid_walks_to_the_door(self):
        released = []

        async def release(*a):
            released.append(a)

        self.fam._town_errand_release = release
        self.at_the_raid_door("")
        self.assertTrue(self.tick().active)
        self.ns["_staging_phase"] = lambda leader: "ASSEMBLE"
        state = self.tick()
        self.assertFalse(state.active)
        self.assertEqual(1, len(released))

    def test_a_raid_at_the_door_is_no_run_that_changed_the_bags(self):
        # note_run lets the next bag-room errand skip its cooldown, because a
        # run changed the bags. A walk to a door changes none.
        self.at_the_raid_door("ASSEMBLE")
        key = ("Bork", "Grug")
        self.ns["_TOWN_ERRANDS"][key] = te.State(ended=self.now)
        self.assertFalse(self.tick().ran_since)

    def test_an_aim_standing_over_an_ended_walk_is_handed_back_and_counted(self):
        # #3616: the module ended the walk but left the errand's own aim in
        # the column, the stale aim fenced every later aim, and the errand
        # sat out its whole GO ceiling re-writing a refused aim. The pass
        # hands the one aim back by its exact compare-and-swap, the empty
        # column reads as #2151's lost aim, and the bound releases the
        # errand instead of the ceiling.
        released = []

        async def _town_errand_release(*a):
            pass

        self.fam._town_errand_release = _town_errand_release
        self.ns["_current_travel_npc"] = lambda name: (
            "" if released else "at:0:100,100,10"
        )
        self.ns["_walk_intent_signal"] = lambda leader: ("none", True)
        self.ns["_release_trade_errand"] = lambda name, aim: (
            released.append((name, aim)) or True
        )
        self.tick()
        for _ in range(te.GO_RESTART_BOUND):
            state = self.tick()
        self.assertEqual(te.DONE, state.phase)
        self.assertTrue(state.unlanded)
        self.assertEqual([("Grug", "at:0:100,100,10")], released)

    def server_that_ends_each_walk(self):
        """The leader's column and the module's travel drive beside it: it polls
        every 5 seconds, ends each walk it begins at the next poll, and does not
        begin the same aim again until one poll has found the column empty.
        Returns the walks it began."""
        aim = "at:0:100,100,10"
        column, begun, fenced = [""], [], [False]

        def poll():
            if not column[0]:
                fenced[0] = False
            elif not fenced[0]:
                begun.append(self.now)
                fenced[0] = True

        async def pause(seconds):
            for _ in range(int(seconds // 5)):
                self.now += 5.0
                poll()
            self.now += seconds % 5

        async def claim(claimant, leader, target, **_kw):
            column[0] = target
            return True

        async def release(*_a):
            column[0] = ""

        self.ns["asyncio"].sleep = pause
        self.fam._claim_town_slot = claim
        self.fam._town_errand_release = release
        self.ns["_current_travel_npc"] = lambda name: column[0]
        self.ns["_walk_intent_signal"] = lambda leader: ("none", True)
        self.ns["_release_trade_errand"] = lambda name, target: (
            target == aim and not column.__setitem__(0, "")
        )
        self.poll = poll
        return begun

    def test_a_handed_back_aim_is_walked_a_second_time(self):
        # #4106: the pass handed the ended aim back and wrote it again in the
        # same instant. The module needs one poll on an empty column to begin
        # the same aim anew, saw none, and nobody walked for 15 minutes.
        begun = self.server_that_ends_each_walk()
        self.tick()
        self.poll()
        self.assertEqual(1, len(begun))
        state = self.tick()
        self.poll()
        self.assertEqual(2, len(begun))
        self.assertEqual(te.GO, state.phase)
        # The second walk is timed from its own aim, not from the pass's start.
        self.assertEqual(self.now, state.go_aimed_at)

    def test_the_second_walk_the_server_ends_is_the_last(self):
        begun = self.server_that_ends_each_walk()
        self.tick()
        self.poll()
        self.tick()
        self.poll()
        state = self.tick()
        self.assertEqual(te.DONE, state.phase)
        self.assertTrue(state.unlanded)
        self.assertEqual(te.GO_ENDED_BOUND, len(begun))

    def through_the_portal(self):
        """The family gathered at home for bag room, its bank by portal."""
        self.start_for_room(7200.0, waits=False)
        self.spot = {"map_id": 0, "x": 9100.0, "y": 100.0, "z": 1.0, "place": "bank"}
        self.asked, self.handed, self.ways, self.stranded = [], [], [], 0

        async def portal(state, *_a):
            # The real one asks nothing of an errand that left its home hub.
            if state.home:
                return {}
            self.asked.append(state.phase)
            return dict(self.spot)

        async def stranded(*_a):
            self.stranded += 1

        async def claim(claimant, leader, aim, by_portal=False, **_kw):
            self.ways.append((aim, by_portal))
            return True

        async def step(*_a):
            return False

        async def release(*_a):
            pass

        self.fam._town_errand_portal = portal
        self.fam._aim_stranded_bag_pressure_members = stranded
        self.fam._claim_town_slot = claim
        self.fam._town_errand_step = step
        self.fam._town_errand_release = release
        self.ns["_town_errand_aim"].__globals__["_hub_aim"] = lambda hub: (
            "at:%d" % (hub["x"])
        )
        self.fam._town_errand_aim = lambda *a, **k: self.ns["_town_errand_aim"](
            self.fam, *a, **k
        )
        self.ns["_release_trade_errand"] = lambda who, aim: self.handed.append(aim)
        self.ns["_TOWN_ERRANDS"][("Bork", "Grug")] = te.State(
            phase=te.GATHER,
            started=self.now,
            phase_since=self.now,
            hub=dict(HUB),
            why=te.BAG_PRESSURE_WHY,
        )
        self.positions = {"Grug": _at(101, 100), "Bork": _at(102, 100)}

    def test_a_gathered_family_goes_on_to_the_bank_by_portal(self):
        self.through_the_portal()
        state = self.tick()
        self.assertEqual((te.GO, True), (state.phase, state.crossing))
        self.assertEqual(self.spot, state.hub)
        self.assertEqual([te.GATHER], self.asked)
        self.assertEqual(["at:100"], self.handed)
        before = self.stranded
        # The aim's straight line is walked by nobody.
        self.tick()
        self.assertEqual(("at:9100", True), self.ways[-1])
        # The leader is through; the member still at the portal is left to it.
        self.positions["Grug"] = _at(9000, 100)
        state = self.tick()
        self.assertFalse(state.crossing)
        self.assertEqual(before, self.stranded)
        self.positions = {"Grug": _at(9101, 100), "Bork": _at(9102, 100)}
        self.assertEqual(te.GATHER, self.tick().phase)
        self.assertEqual(("at:9100", False), self.ways[-1])
        state = self.tick()
        self.assertEqual(te.STEPS, state.phase)
        self.assertEqual(te.BANK, state.current_step)

    def test_a_portal_that_never_opens_leaves_the_errand_at_home(self):
        self.through_the_portal()
        self.tick()
        self.tick()
        state = self.tick(te.PORTAL_SECONDS)
        self.assertEqual(te.STEPS, state.phase)
        self.assertEqual(HUB, state.hub)
        self.assertEqual(te.VENDOR, state.current_step)
        # The capital's aim is handed back, and nobody asks twice.
        self.assertEqual(["at:100", "at:9100"], self.handed)
        self.tick()
        self.assertEqual([te.GATHER], self.asked)

    def test_no_portal_leaves_the_errand_as_it_was(self):
        self.through_the_portal()
        self.spot = {}
        state = self.tick()
        self.assertEqual((te.STEPS, HUB), (state.phase, state.hub))
        self.assertEqual([], self.handed)

    def test_the_portal_is_asked_when_the_wait_ends_and_not_before(self):
        self.through_the_portal()
        self.positions["Bork"] = _at(400, 100)
        self.tick()
        self.assertEqual([], self.asked)
        self.tick(te.GATHER_SECONDS)
        self.assertEqual([te.GATHER], self.asked)

    def test_a_release_during_the_pass_is_not_written_over(self):
        # #3731: the trade turn released the family's errand at 02:31:43 while
        # a pass was under way, and the pass wrote its stale errand back. The
        # errand then held the travel column until 02:48 with nobody at the
        # hub, and the economy's vendor aim waited on it every pass.
        released = []

        async def _town_errand_release(names, leader, slot, label):
            slot.unreserve("town errand")
            released.append(leader)

        self.fam._town_errand_release = _town_errand_release
        state = self.tick()
        self.assertTrue(state.active)
        key = ("Bork", "Grug")
        settle = self.fam._settled_positions

        async def released_mid_pass(names):
            # What _trade_turn_family writes, without the errand's lock.
            self.ns["_TOWN_ERRANDS"][key] = te.State(ended=self.now)
            self.fam.slot.unreserve("town errand")
            return await settle(names)

        self.fam._settled_positions = released_mid_pass
        state = self.tick()
        self.assertFalse(state.active)
        self.assertEqual(["Grug"], released)
        self.assertEqual("-town errand", self.fam.slot.reserved[-1])

    def unlanded_release_line(self):
        """Drive the errand until its walk is released unlanded; the one
        release line the pass logged."""
        said = []

        async def _town_errand_release(*a):
            pass

        self.fam._town_errand_release = _town_errand_release
        self.ns["dataclasses"] = __import__("dataclasses")
        self.ns["log"] = types.SimpleNamespace(
            info=lambda fmt, *a: said.append(fmt % a if a else fmt)
        )
        state = self.tick()
        while state.active:
            state = self.tick(60.0)
        self.assertTrue(state.unlanded)
        released = [line for line in said if te.DID_NOT_LAND in line]
        self.assertEqual(1, len(released), said)
        return released[0]

    def test_an_unlanded_release_names_what_held_the_leader(self):
        # #4106: the module kept the leader on a fetch for a straggler, and
        # the release line said only that the walk did not land.
        self.ns["_walk_intent_signal"] = lambda leader: ("fetch", True)
        line = self.unlanded_release_line()
        self.assertIn(
            "the module drove Grug on 'fetch' instead of the errand walk, so "
            "the family goes back to its campaign",
            line,
        )

    def test_an_unlanded_release_with_no_intent_reader_still_names_a_cause(self):
        self.ns.pop("_walk_intent_signal", None)
        line = self.unlanded_release_line()
        self.assertIn(
            "the module's intent book had no fresh walk for Grug, so the "
            "family goes back to its campaign",
            line,
        )

    def test_an_aim_the_book_still_walks_is_never_handed_back(self):
        # A walk in the module's hand (`errand`) is the module's to finish or
        # end; the writer of the aim does not pull it out from under it.
        released = []
        self.ns["_current_travel_npc"] = lambda name: "at:0:100,100,10"
        self.ns["_walk_intent_signal"] = lambda leader: ("errand", True)
        self.ns["_release_trade_errand"] = lambda name, aim: (
            released.append((name, aim)) or True
        )
        for _ in range(7):
            state = self.tick()
        self.assertEqual(te.GO, state.phase)
        self.assertEqual(0, state.go_restarts)
        self.assertEqual([], released)

    def test_a_stale_intent_row_leaves_the_standing_aim_alone(self):
        # A book gone quiet proves nothing about who is walking; the errand
        # keeps today's empty-column rule until the row is fresh again.
        released = []
        self.ns["_current_travel_npc"] = lambda name: "at:0:100,100,10"
        self.ns["_walk_intent_signal"] = lambda leader: ("none", False)
        self.ns["_release_trade_errand"] = lambda name, aim: (
            released.append((name, aim)) or True
        )
        for _ in range(7):
            state = self.tick()
        self.assertEqual(te.GO, state.phase)
        self.assertEqual(0, state.go_restarts)
        self.assertEqual([], released)

    def standing_aim_with_book(self, kind, table, age):
        """The errand's aim stands in the column until it is handed back, over
        a book row read by the bridge's own reader. The row is the module's:
        `table` holds its open requests as `kind|owner|target` lines."""
        released = []

        async def _town_errand_release(*a):
            pass

        self.fam._town_errand_release = _town_errand_release
        self.ns["jev_family_intent"] = jev_family_intent
        self.ns["_fetch_family_intents"] = lambda: {
            "Grug": {
                "current_kind": kind,
                "on_the_table": "\n".join(table),
                "module_age": age,
            }
        }
        reader = ast.Module(body=_functions("_walk_intent_signal"), type_ignores=[])
        exec(compile(reader, "bridge.py", "exec"), self.ns)  # noqa: S102 - bridge.py's own source
        self.ns["_current_travel_npc"] = lambda name: (
            "" if released else "at:0:100,100,10"
        )
        self.ns["_release_trade_errand"] = lambda name, aim: (
            released.append((name, aim)) or True
        )
        return released

    def test_a_walk_waiting_behind_a_regroup_is_not_restarted(self):
        # #4312: the leader stops for a straggler and the errand waits its
        # turn on the book's table. Ten passes of 30 seconds are five minutes
        # of it; the aim stays and no restart is counted.
        released = self.standing_aim_with_book(
            "regroup",
            ["regroup|regroup|Bork", "errand|travel column|at:0:100,100,10"],
            5,
        )
        for _ in range(10):
            state = self.tick()
        self.assertEqual([], released)
        self.assertEqual(0, state.go_restarts)
        self.assertEqual(te.GO, state.phase)

    def test_a_walk_the_book_no_longer_asks_for_is_handed_back(self):
        # The same regroup with the errand gone from the table: the module put
        # the walk down (#3616), so the aim goes back and the restart counts.
        released = self.standing_aim_with_book(
            "regroup", ["regroup|regroup|Bork", "errand|town trip|vendor"], 5
        )
        self.tick()
        state = self.tick()
        self.assertEqual([("Grug", "at:0:100,100,10")], released)
        self.assertEqual(1, state.go_restarts)

    def test_a_row_written_before_the_aim_does_not_end_its_walk(self):
        # #4312: the pass 30 seconds after the aim reads a row 25 seconds old.
        # That leaves the module 5 seconds, one poll of its travel drive.
        released = self.standing_aim_with_book("none", [], 25)
        self.tick()
        state = self.tick()
        self.assertEqual([], released)
        self.assertEqual(0, state.go_restarts)

    def test_a_gear_errand_is_not_sent_again_to_a_hub_its_walk_never_reached(self):
        # #1261: bought gear waited in the post, the walk to the capital
        # mailbox stalled out as "did not land", and five minutes later the
        # same errand took the traveller for the same walk, for hours.
        import dataclasses

        said = []
        self.ns["dataclasses"] = dataclasses
        self.ns["log"] = types.SimpleNamespace(
            info=lambda fmt, *a: said.append(fmt % a if a else fmt)
        )
        self.ns["_TOWN_ERRAND_RELEASED"] = {
            te.released_key(["Grug", "Bork"]): [
                (dict(HUB), self.now - te.UNLANDED_RETRY_SECONDS - 1)
            ]
        }
        before = te.State(ended=self.now - te.UNLANDED_RETRY_SECONDS - 1, unlanded=True)
        state = asyncio.run(
            self.fam._town_errand_start(
                before, ["Bork", "Grug"], "Grug", False, self.now, ""
            )
        )
        self.assertFalse(state.active)
        self.assertEqual(self.now, state.ended)
        self.assertTrue(state.unlanded)
        self.assertEqual([], self.jobs)
        self.assertEqual([], self.hearths)
        self.assertTrue(any("released unlanded" in line for line in said), said)

    def test_a_gear_errand_goes_again_once_the_memory_has_expired(self):
        self.ns["_TOWN_ERRAND_RELEASED"] = {
            te.released_key(["Grug", "Bork"]): [
                (dict(HUB), self.now - te.AIM_MEMORY_SECONDS - 1)
            ]
        }
        before = te.State(ended=self.now - te.UNLANDED_RETRY_SECONDS - 1, unlanded=True)
        state = asyncio.run(
            self.fam._town_errand_start(
                before, ["Bork", "Grug"], "Grug", False, self.now, ""
            )
        )
        self.assertTrue(state.active)
        self.assertEqual(["town run"], self.jobs)

    def ended_errand_start(self, ended_ago, ran_since=False, free=None, said=None):
        """Try to start an errand for a family whose last one ended
        `ended_ago` seconds ago, while a run is queued for it."""
        # The profession loop asks for the errand, a path the ordinary
        # two-hour cooldown does not hold back.
        names, leader = self.ns["_family_of"](None)
        self.ns["_PROF_LOOP_TOWN"] = {tuple(sorted(names)): "profession loop: bags low"}
        self.ns["_campaign_waiting"] = lambda names: True
        self.ns["_fetch_free_slots"] = lambda names: dict(free or {n: 5 for n in names})
        self.ns["_bag_hold_stuck"] = lambda names, free_slots, claim_store=None: False
        if said is not None:
            self.ns["log"] = types.SimpleNamespace(
                info=lambda fmt, *a: said.append(fmt % a if a else fmt)
            )
        state = te.State(ended=self.now - ended_ago, ran_since=ran_since)
        return asyncio.run(
            self.fam._town_errand_start(state, names, leader, False, self.now, "")
        )

    def free_with(self, first):
        names, _leader = self.ns["_family_of"](None)
        return {n: (first if i == 0 else 5) for i, n in enumerate(names)}

    def test_an_ended_errand_does_not_reclaim_the_family_while_a_run_is_queued(self):
        state = self.ended_errand_start(ended_ago=120)
        self.assertFalse(state.active)
        self.assertEqual([], self.jobs)

    def test_the_errand_may_claim_again_once_the_queued_run_opened(self):
        state = self.ended_errand_start(ended_ago=120, ran_since=True)
        self.assertTrue(state.active)
        self.assertEqual(["town run"], self.jobs)

    def test_the_errand_may_claim_again_after_the_window(self):
        state = self.ended_errand_start(ended_ago=te.RUN_WAIT_SECONDS + 1)
        self.assertTrue(state.active)

    def test_a_member_with_no_free_slot_still_triggers_the_errand(self):
        state = self.ended_errand_start(ended_ago=120, free=self.free_with(first=0))
        self.assertTrue(state.active)

    def test_no_free_slot_does_not_restart_a_walk_that_never_landed(self):
        # #4106: the bag-room errand released unlanded was the run attempt's
        # one try; a member at 0 free slots no longer restarts it.
        said = []
        names, _leader = self.ns["_family_of"](None)
        self.ns["_campaign_waiting"] = lambda names: True
        self.ns["_fetch_free_slots"] = lambda names: self.free_with(first=0)
        self.ns["_bag_errand_needed"] = lambda *a: True
        self.ns["log"] = types.SimpleNamespace(
            info=lambda fmt, *a: said.append(fmt % a if a else fmt)
        )
        before = te.State(ended=self.now - te.UNLANDED_RETRY_SECONDS - 1, unlanded=True)
        state = asyncio.run(
            self.fam._town_errand_start(before, names, "Grug", False, self.now, "")
        )
        self.assertFalse(state.active)
        self.assertEqual([], self.jobs)
        self.assertTrue(any("waits for the run" in line for line in said), said)
        self.assertTrue(any(te.BAG_PRESSURE_WHY in line for line in said), said)

    def test_an_order_into_the_dungeon_starts_the_wait_again(self):
        # #4500: the last errand is out of its window, but the queue sent the
        # family in twelve minutes ago and the run has not opened yet.
        long_ago = te.RUN_WAIT_SECONDS + 1
        self.ns["_run_ordered_at"] = lambda leader, now: now - 12 * 60
        said = []
        state = self.ended_errand_start(ended_ago=long_ago, said=said)
        self.assertFalse(state.active)
        self.assertEqual([], self.jobs)
        self.assertTrue(any("18" in line or "19" in line for line in said), said)

    def test_an_order_older_than_the_window_holds_no_errand(self):
        long_ago = te.RUN_WAIT_SECONDS + 1
        self.ns["_run_ordered_at"] = lambda leader, now: now - long_ago
        self.assertTrue(self.ended_errand_start(ended_ago=long_ago).active)

    def test_a_member_below_the_comfortable_floor_does_not(self):
        state = self.ended_errand_start(ended_ago=120, free=self.free_with(first=2))
        self.assertFalse(state.active)

    def test_the_wait_is_said_once_per_window(self):
        said = []
        for ago in (120, 150, 180):
            self.now = 1000.0 + ago
            self.ended_errand_start(ended_ago=ago, said=said)
        waits = [line for line in said if "waits for the run" in line]
        self.assertEqual(1, len(waits), said)

    def test_a_bag_room_errand_inside_an_instance_goes_to_the_door_continent(self):
        # wow-dev 2026-10-24: the family in Razorfen Downs (map 129), the head
        # bound in Stormwind. The capital is looked up from the door on
        # Kalimdor, and the errand goes to its mailbox, not Stormwind's.
        ratchet = {"map_id": 1, "x": -956.0, "y": -3745.0, "z": 5.0}
        asked = []

        def capital(standing):
            asked.append(standing)
            # Map 129 has no auctioneer; Kalimdor has the Ratchet one.
            return dict(ratchet) if standing.get("map_id") == 1 else {}

        self.capital = capital
        self.home = dict(STORMWIND_BIND)
        # Every stone is bound in Stormwind, so the old hub was reached by
        # hearthing the whole family across the sea.
        stormwind = situation.Point(0, STORMWIND_BIND["x"], STORMWIND_BIND["y"], 96.0)
        self.binds = {"Bork": stormwind, "Grug": stormwind}
        self.positions = {
            "Grug": _at(2593.9, 1124.6, 129),
            "Bork": _at(2595.0, 1124.0, 129),
        }
        self.ns["_mail_gear_holders"] = lambda names: {}
        self.ns["_campaign_waiting"] = lambda names: True
        self.ns["_fetch_free_slots"] = lambda names: {"Bork": 0, "Grug": 0}
        self.ns["_bag_hold_stuck"] = lambda names, free_slots, claim_store=None: False
        state = asyncio.run(
            self.fam._town_errand_start(
                te.State(), ["Bork", "Grug"], "Grug", False, self.now, ""
            )
        )
        self.assertEqual(ratchet, state.hub)
        self.assertEqual(te.GO, state.phase)
        self.assertEqual(te.BAG_PRESSURE_WHY, state.why)
        self.assertEqual([_at(-4666.5, -2536.8, 1)], asked)
        self.assertEqual([], self.hearths)

    def far_bag_room_start(self, deaths):
        """A bag-room errand whose capital is a long walk off on the head's own
        map, with one vendor 1,270 yards away (#2271). `deaths` is what the
        death reader returns, or None to leave the reader out of the module."""
        said = []
        self.ns["log"] = types.SimpleNamespace(
            info=lambda fmt, *a: said.append(fmt % a if a else fmt),
            warning=lambda fmt, *a: said.append(fmt % a if a else fmt),
        )
        self.ns["situation"] = situation
        self.ns["_fetch_errand_vendor_stops"] = lambda leader, standing: [
            {"map_id": 0, "x": -5800.0, "y": -1300.0, "name": "Near Vendor"}
        ]
        if deaths is not None:
            self.ns["_fetch_family_death_spots"] = lambda names: deaths
        self.home = {}
        self.positions = {
            "Grug": _at(-6705.0, -2195.0),
            "Bork": _at(-6700.0, -2190.0),
        }
        self.ns["_mail_gear_holders"] = lambda names: {}
        self.ns["_campaign_waiting"] = lambda names: True
        self.ns["_fetch_free_slots"] = lambda names: {"Bork": 0, "Grug": 0}
        self.ns["_bag_hold_stuck"] = lambda names, free_slots, claim_store=None: False
        state = asyncio.run(
            self.fam._town_errand_start(
                te.State(), ["Bork", "Grug"], "Grug", False, self.now, ""
            )
        )
        return state, said

    def bank_trip(self, moves, reason="", discs=(), waypoint=""):
        # far_bag_room_start puts the leader at (-6705, -2195). The banker
        # is 2100 yards east, beyond the keyword walk. Both bags are full.
        self.ns.update(
            dataclasses=dataclasses,
            _bag_errand_needed=lambda *args: True,
            _BAG_ERRAND_WHY={("Bork", "Grug"): reason},
            _bank_first_reads=lambda names, here: (
                dict.fromkeys(here, 0),
                moves,
                {},
                {},
            ),
            _fetch_errand_banker_stops=lambda *args: [
                {"map_id": 0, "x": -4605, "y": -2195, "z": 5}
            ],
            _nearest_vault=lambda leader: None,
            deathcells=deathcells,
            _fetch_death_discs=lambda: discs,
            _hub_aim=lambda hub: "at:0:%d,%d,5" % (hub["x"], hub["y"]),
            _death_disc_detour=lambda leader, aim: (waypoint, discs),
        )
        return self.far_bag_room_start([])[0]

    def test_a_deposit_start_outlives_the_floor_plan(self):
        # #3731: the deposit alone opened the trip, both later plans are empty.
        state = self.bank_trip(0, reason="deposit")
        self.assertEqual(te.ROUTE_BANKER, state.route)
        self.assertEqual(te.BANK, state.steps[0])
        self.assertEqual(-4605, state.hub["x"])

    def test_a_sale_start_with_no_deposits_keeps_the_vendor(self):
        state = self.bank_trip(0, reason="sale")
        self.assertEqual(te.VENDOR, state.steps[0])

    def test_a_blocked_bank_walk_requires_a_surveyed_detour(self):
        # A disc halfway along the walk. The slot must find a safe waypoint
        # before the errand may retain this banker as its final ground aim.
        discs = [deathcells.Disc(0, -5655, -2195, 100, "lava", 3)]
        blocked = self.bank_trip(7, discs=discs)
        self.assertEqual(te.VENDOR, blocked.steps[0])
        around = self.bank_trip(7, discs=discs, waypoint="at:0:-5655,-1900,5")
        self.assertEqual(te.ROUTE_BANKER, around.route)
        self.assertEqual(-4605, around.hub["x"])
        # Same endpoints, but each leg is hypot(1050, 1800) > 2080.
        too_long = self.bank_trip(7, discs=discs, waypoint="at:0:-5655,-395,5")
        self.assertEqual(te.VENDOR, too_long.steps[0])

    def test_a_vendor_over_the_familys_deaths_is_passed_over_and_said(self):
        deaths = [{"map_id": 0, "x": -6000.0, "y": -1500.0}] * 2
        state, said = self.far_bag_room_start(deaths)
        self.assertEqual(HUB["x"], state.hub["x"])
        self.assertIn(
            "town errand: %s passes over the vendor Near Vendor: 2 deaths of the "
            "family in the last day lie along the walk to it" % te.BAG_PRESSURE_WHY,
            said,
        )

    def test_with_no_death_reader_the_nearest_vendor_is_aimed_as_before(self):
        state, said = self.far_bag_room_start(None)
        self.assertEqual(-5800.0, state.hub["x"])
        self.assertFalse([s for s in said if "passes over" in s])

    def test_a_vendor_with_no_deaths_along_the_walk_is_aimed_and_nothing_is_said(self):
        state, said = self.far_bag_room_start([])
        self.assertEqual(-5800.0, state.hub["x"])
        self.assertFalse([s for s in said if "passes over" in s])

    # The mailbox by the head's hearthstone point, 9,000 yards south of where
    # the family stands (#2329), and the one vendor beside the head.
    FAR_BIND = {
        "map_id": 0,
        "x": -6673.9,
        "y": -2174.3,
        "z": 244.2,
        "bind": True,
        "place": "the head's hearthstone point",
    }
    FAR_VENDOR_X = 2100.0

    def far_bind_start(
        self,
        stones=("Bork", "Grug"),
        cooling=(),
        health=None,
        binds=None,
        broken=(),
        reader=True,
    ):
        """Drive a bag-room errand start with the head far from his bind hub.

        `stones`, `cooling` and `health` are what the realm's tables hold;
        `broken` names tables whose read raises. The reader is bridge.py's own
        `_hearth_hub_kept` over the real hearthcast modules, on a fake cursor,
        or absent with `reader=False`. Returns (state, lines said).
        """
        said = []
        self.ns["log"] = types.SimpleNamespace(
            info=lambda fmt, *a: said.append(fmt % a if a else fmt),
            warning=lambda fmt, *a: said.append(fmt % a if a else fmt),
        )
        health = {"Bork": (900, 0), "Grug": (900, 0), **(health or {})}
        tables = {
            "character_inventory": [{"name": n, "stones": 1} for n in stones],
            "character_spell_cooldown": [
                {"name": n, "ends_at": 1900, "read_at": 100} for n in cooling
            ],
            "overseer_snapshot": [
                {"name": n, "health": h, "has_corpse": c}
                for n, (h, c) in health.items()
            ],
        }

        class Cursor:
            rows = ()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def cursor(self):
                if "connect" in broken:
                    raise RuntimeError("cannot connect")
                return Cursor()

            def execute(self, sql, args):
                table = next(t for t in tables if t in sql)
                if table in broken:
                    raise RuntimeError("lost connection")
                self.rows = tables[table]

            def fetchall(self):
                return self.rows

        if reader:
            hearthcast_data._SAID_FAILED.clear()
            self.addCleanup(hearthcast_data._SAID_FAILED.clear)
            self.ns.update(
                hearthcast=hearthcast,
                hearthcast_data=hearthcast_data,
                _connect=Cursor,
            )
            module = ast.Module(body=_functions("_hearth_hub_kept"), type_ignores=[])
            exec(compile(module, "bridge.py", "exec"), self.ns)  # noqa: S102 - bridge.py's own source
        self.ns["situation"] = situation
        self.ns["_fetch_errand_vendor_stops"] = lambda leader, standing: [
            {"map_id": 0, "x": self.FAR_VENDOR_X, "y": -5200.0, "name": "Far Vendor"}
        ]
        self.home = dict(self.FAR_BIND)
        at_hub = situation.Point(0, self.FAR_BIND["x"], self.FAR_BIND["y"], 244.2)
        self.binds = binds or {"Bork": at_hub, "Grug": at_hub}
        self.positions = {
            "Grug": _at(2151.7, -5264.5),
            "Bork": _at(2150.0, -5260.0),
        }
        self.ns["_mail_gear_holders"] = lambda names: {}
        self.ns["_campaign_waiting"] = lambda names: True
        self.ns["_fetch_free_slots"] = lambda names: {"Bork": 0, "Grug": 0}
        self.ns["_bag_hold_stuck"] = lambda names, free_slots, claim_store=None: False
        state = asyncio.run(
            self.fam._town_errand_start(
                te.State(), ["Bork", "Grug"], "Grug", False, self.now, ""
            )
        )
        self.assertEqual(te.BAG_PRESSURE_WHY, state.why)
        return state, said

    NOT_KEPT = "town errand: the hearthstone hub is not kept as the aim: "

    def test_a_family_with_ready_stones_keeps_the_far_hub_and_casts(self):
        # The #2329 behaviour, now driven: the start reads the stones and
        # keeps the hub, and the hearth rows go to both members.
        state, said = self.far_bind_start()
        self.assertEqual(self.FAR_BIND, state.hub)
        self.assertEqual(["Bork", "Grug"], self.hearths)
        self.assertFalse([s for s in said if "not kept" in s])

    def test_a_head_without_a_stone_does_not_keep_the_hub(self):
        state, said = self.far_bind_start(stones=("Bork",))
        self.assertEqual(self.FAR_VENDOR_X, state.hub["x"])
        self.assertEqual([], self.hearths)
        self.assertIn(self.NOT_KEPT + "Grug carries no hearthstone", said)

    def test_a_head_with_the_stone_on_cooldown_does_not_keep_the_hub(self):
        # A cast the bridge did not write: only the cooldown table knows.
        state, said = self.far_bind_start(cooling=("Grug",))
        self.assertEqual(self.FAR_VENDOR_X, state.hub["x"])
        self.assertIn(self.NOT_KEPT + "Grug has its hearthstone on cooldown", said)

    def test_a_dead_head_and_a_ghost_head_do_not_keep_the_hub(self):
        for health in ((0, 1), (1, 1)):
            with self.subTest(health):
                state, said = self.far_bind_start(health={"Grug": health})
                self.assertEqual(self.FAR_VENDOR_X, state.hub["x"])
                self.assertIn(self.NOT_KEPT + "Grug is dead", said)

    def test_a_member_bound_elsewhere_on_the_map_does_not_keep_the_hub(self):
        # Bork's stone lands beside where it already stands, so the cast
        # would leave it 9,000 yards from the hub to walk.
        at_hub = situation.Point(0, self.FAR_BIND["x"], self.FAR_BIND["y"], 244.2)
        binds = {"Grug": at_hub, "Bork": situation.Point(0, 2150.0, -5260.0, 80.0)}
        state, said = self.far_bind_start(binds=binds)
        self.assertEqual(self.FAR_VENDOR_X, state.hub["x"])
        self.assertEqual([], self.hearths)
        self.assertIn(self.NOT_KEPT + "Bork is bound somewhere else", said)

    def test_a_read_that_fails_keeps_no_hub_and_says_so_once(self):
        for table in (
            "character_inventory",
            "character_spell_cooldown",
            "overseer_snapshot",
        ):
            with self.subTest(table):
                state, said = self.far_bind_start(broken=(table,))
                self.assertEqual(self.FAR_VENDOR_X, state.hub["x"])
                self.assertEqual(
                    1, len([s for s in said if "could not be read" in s]), said
                )

    def test_a_realm_that_cannot_be_reached_keeps_no_hub_and_does_not_raise(self):
        state, said = self.far_bind_start(broken=("connect",))
        self.assertEqual(self.FAR_VENDOR_X, state.hub["x"])
        self.assertEqual(te.GO, state.phase)
        self.assertEqual(1, len([s for s in said if "could not be read" in s]), said)

    def test_without_the_reader_no_hub_is_kept(self):
        state, said = self.far_bind_start(reader=False)
        self.assertEqual(self.FAR_VENDOR_X, state.hub["x"])
        self.assertEqual([], self.hearths)

    def test_a_failed_death_read_warns_and_returns_nothing(self):
        # A stand-in, not the real package: other tests replace pymysql in
        # sys.modules, and importing it here would leak into theirs.
        class Broken(Exception):
            pass

        pymysql = types.SimpleNamespace(err=types.SimpleNamespace(MySQLError=Broken))
        warned = []

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, args):
                raise Broken(2013, "lost connection")

        class Conn(Cursor):
            def cursor(self):
                return Cursor()

        ns = {
            "pymysql": pymysql,
            "_connect": lambda: Conn(),
            "log": types.SimpleNamespace(
                warning=lambda fmt, *a: warned.append(fmt % a)
            ),
        }
        module = ast.Module(
            body=_functions("_fetch_family_death_spots"), type_ignores=[]
        )
        exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source
        self.assertEqual([], ns["_fetch_family_death_spots"](["Bork"]))
        self.assertEqual(1, len(warned))
        self.assertIn("2013", warned[0])

    def test_usable_vendor_supply_gap_starts_the_errand_between_runs(self):
        self.ns["_mail_gear_holders"] = lambda names: {}
        self.ns["_fetch_gearup_facts"] = lambda names: {
            "Bork": {"equipped": {"mainhand": 19}, "purse": 0},
            "Grug": {"equipped": {"mainhand": 30}, "purse": 0},
        }
        self.ns["_fetch_town_worn"] = lambda names: [
            {"holder": "Bork", "klass": "rogue", "level": 35},
            {"holder": "Grug", "klass": "warrior", "level": 39},
        ]
        state = self.tick()
        self.assertEqual(te.GO, state.phase)
        self.assertIn("short of usable supplies", state.why)

    def test_supply_need_does_not_read_inventory_or_start_inside_a_run(self):
        self.fam._mid_run = lambda names: asyncio.sleep(0, result=True)
        state = self.tick()
        self.assertEqual(te.IDLE, state.phase)

    def test_a_town_run_no_errand_owns_is_given_back(self):
        # #790: a restart forgets the errand, so the pass that finds none
        # under way hands back the town run the errand wrote.
        released = []
        self.ns["_town_errand_release_orphans"] = lambda names: (
            released.append(sorted(names)) or list(names)
        )
        self.fam._mid_run = lambda names: asyncio.sleep(0, result=True)
        state = self.tick()
        self.assertEqual(te.IDLE, state.phase)
        self.assertEqual([["Bork", "Grug"]], released)

    def test_an_errand_that_starts_keeps_its_town_run(self):
        released = []
        self.ns["_town_errand_release_orphans"] = lambda names: (
            released.append(sorted(names)) or list(names)
        )
        state = self.tick()
        self.assertEqual(te.GO, state.phase)
        self.assertEqual([], released)

    def watch_log(self):
        lines = []
        self.ns["log"] = types.SimpleNamespace(
            info=lambda msg, *a, **k: lines.append(msg % a if a else msg)
        )
        return lines

    def test_a_family_barred_by_its_trade_turn_starts_no_errand(self):
        key = ("Bork", "Grug")
        lines = self.watch_log()
        self.ns["_TRADE_TURN_NO_TOWN"] = {key: False}
        self.now += 30
        asyncio.run(self.ns["_town_errand_once"](self.fam))
        self.assertFalse(self.ns["_TOWN_ERRANDS"].get(key, te.State()).active)
        self.assertEqual([], self.jobs)
        # The wait is said once per turn, however many ticks pass.
        for _ in range(3):
            self.now += 30
            asyncio.run(self.ns["_town_errand_once"](self.fam))
        said = [ln for ln in lines if "trade turn" in ln]
        self.assertEqual(1, len(said), lines)
        self.assertEqual([], self.jobs)

    def test_a_crafter_in_its_craft_window_is_offered_no_errand_then_is_after(self):
        key = ("Bork", "Grug")
        window = {"open": True}
        self.ns["_craft_window_open_for"] = lambda names: window["open"]
        self.now += 30
        asyncio.run(self.ns["_town_errand_once"](self.fam))
        self.assertFalse(self.ns["_TOWN_ERRANDS"].get(key, te.State()).active)
        self.assertEqual([], self.jobs)
        window["open"] = False
        self.assertEqual(te.GO, self.tick().phase)

    def test_a_bar_does_not_touch_an_errand_already_under_way(self):
        key = ("Bork", "Grug")
        self.assertEqual(te.GO, self.tick().phase)
        lines = self.watch_log()
        self.ns["_TRADE_TURN_NO_TOWN"] = {key: False}
        state = self.tick()
        self.assertTrue(state.active)
        self.assertEqual([], [ln for ln in lines if "trade turn" in ln])

    def test_a_bag_room_errand_ends_when_the_family_has_room(self):
        """#2116: the vendor step lifted every member to 4 free slots, the
        campaign waits, so the errand is released at once and the remaining
        steps do not run."""
        released = []

        async def release(names, leader, slot, label):
            released.append((sorted(names), leader))

        async def aim_stranded(*args, **kwargs):
            return 0

        self.fam._town_errand_release = release
        self.fam._aim_stranded_bag_pressure_members = aim_stranded
        # The step's own counter work is not what is under test.
        self.fam._town_errand_step = lambda *a: asyncio.sleep(0, result=False)
        self.ns["_campaign_waiting"] = lambda names: True
        self.ns["_bag_hold_stuck"] = lambda names, free_slots, claim_store=None: False
        self.ns["_fetch_free_slots"] = lambda names: {"Bork": 0, "Grug": 0}
        self.ns["_TOWN_ERRANDS"][("Bork", "Grug")] = te.State(
            phase=te.STEPS,
            started=self.now - 600.0,
            phase_since=self.now - 100.0,
            hub=dict(HUB),
            why=te.BAG_PRESSURE_WHY,
            step=1,
        )
        self.positions = {"Grug": _at(101, 100), "Bork": _at(103, 101)}
        # Both members still at the floor: the errand goes on.
        self.assertEqual(te.STEPS, self.tick().phase)
        self.assertEqual([], released)
        # The vendor step lifted everyone to 4: the room is made.
        self.ns["_fetch_free_slots"] = lambda names: {"Bork": 4, "Grug": 7}
        self.assertEqual(te.DONE, self.tick().phase)
        self.assertEqual([(["Bork", "Grug"], "Grug")], released)

    def test_a_bag_room_errand_hands_back_a_trainer_walk_before_aiming(self):
        """A held campaign cannot reach its vendor while learning owns the
        leader's travel column. Leave the learn pending and let the bounded
        bag-room errand take the column first."""
        key = ("Bork", "Grug")
        self.ns["_TOWN_ERRANDS"][key] = te.start(
            self.now - 60.0, HUB, te.BAG_PRESSURE_WHY
        )
        self.ns["_campaign_waiting"] = lambda names: True
        self.ns["_fetch_free_slots"] = lambda names: {"Bork": 0, "Grug": 0}
        self.ns["_bag_hold_stuck"] = lambda *a, **k: False
        self.fam._aim_stranded_bag_pressure_members = lambda *a, **k: asyncio.sleep(
            0, result=0
        )

        current = {"Grug": learnaim.TRAINER_ROLE}
        events = []

        def release(character):
            events.append(("release", character))
            current[character] = ""
            return True

        async def claim(claimant, character, aim, **kwargs):
            events.append(("claim", claimant, character, aim, current[character]))
            return current[character] == ""

        self.ns.update(
            learnaim=learnaim,
            _current_travel_npc=lambda name: current.get(name, ""),
            _release_learn_aim=release,
        )
        self.fam._claim_town_slot = claim
        self.tick()

        self.assertEqual(
            [
                ("release", "Grug"),
                ("claim", "town errand", "Grug", "at:0:100,100,10", ""),
            ],
            events,
        )

    def test_a_profession_loop_room_errand_also_hands_back_the_trainer(self):
        current = learnaim.TRAINER_ROLE
        released = []

        self.ns.update(
            learnaim=learnaim,
            _current_travel_npc=lambda name: current,
            _release_learn_aim=lambda name: released.append(name) or True,
        )
        state = te.State(
            phase=te.GO,
            why=te.LOOP_WHY + "Oz below the room target",
        )

        self.assertTrue(
            asyncio.run(self.fam._town_errand_release_trainer(state, "Grug", False, ""))
        )
        self.assertEqual(["Grug"], released)

    def test_an_ordinary_town_errand_does_not_release_a_trainer_walk(self):
        released = []
        self.ns.update(
            learnaim=learnaim,
            _current_travel_npc=lambda name: learnaim.TRAINER_ROLE,
            _release_learn_aim=lambda name: released.append(name) or True,
        )
        state = te.State(phase=te.GO, why="gear waits in the mailbox")

        self.assertFalse(
            asyncio.run(self.fam._town_errand_release_trainer(state, "Grug", False, ""))
        )
        self.assertEqual([], released)

    def test_a_town_errand_does_not_release_a_trainer_walk_inside_a_run(self):
        released = []
        self.ns.update(
            learnaim=learnaim,
            _current_travel_npc=lambda name: learnaim.TRAINER_ROLE,
            _release_learn_aim=lambda name: released.append(name) or True,
        )
        state = te.State(phase=te.GO, why=te.BAG_PRESSURE_WHY)

        self.assertFalse(
            asyncio.run(self.fam._town_errand_release_trainer(state, "Grug", True, ""))
        )
        self.assertEqual([], released)

    def test_a_run_seen_after_an_errand_clears_its_cooldown_for_bag_room(self):
        """#2116: the run's ticks mark the idle state, and the bag-room errand
        then starts inside the two hour cooldown."""
        self.ns["_TOWN_ERRANDS"][("Bork", "Grug")] = te.State(ended=self.now - 3600.0)
        self.ns["_mail_gear_holders"] = lambda names: {}
        self.ns["_campaign_waiting"] = lambda names: True
        self.ns["_bag_hold_stuck"] = lambda names, free_slots, claim_store=None: False
        self.ns["_fetch_free_slots"] = lambda names: {"Bork": 0, "Grug": 1}
        self.fam._mid_run = lambda names: asyncio.sleep(0, result=True)
        state = self.tick()
        self.assertTrue(state.ran_since)
        self.assertEqual(te.IDLE, state.phase)
        self.fam._mid_run = lambda names: asyncio.sleep(0, result=False)
        self.fam._aim_stranded_bag_pressure_members = lambda *a, **k: asyncio.sleep(
            0, result=0
        )
        self.assertEqual(te.GO, self.tick().phase)

    def test_no_take_is_written_until_the_member_stands_at_the_mailbox(self):
        self.tick()
        self.positions = {"Grug": _at(101, 100), "Bork": _at(160, 100)}
        self.assertEqual(te.GATHER, self.tick().phase)
        self.assertEqual(te.GATHER, self.tick().phase)  # Bork is not there yet
        self.assertEqual([], self.written)
        self.positions["Bork"] = _at(103, 101)
        self.assertEqual(te.STEPS, self.tick().phase)
        self.assertEqual(te.MAIL, self.tick().current_step)  # nothing to fund
        state = self.tick()
        self.assertEqual([("Bork", "take-item mail:9 item:77")], self.written)
        self.assertEqual(te.MAIL, state.current_step)

    def test_mail_for_a_member_on_another_map_does_not_hold_the_errand(self):
        self.ns["_fetch_mail"] = lambda names: [
            {
                "holder": "Ugga",
                "mail_id": 12,
                "money": 0,
                "cod": 0,
                "delivered": 1,
                "expire_time": 5,
                "item_guid": 88,
                "inventory_type": 5,
                "required_level": 30,
                "holder_level": 36,
            },
        ]
        # Ugga is online, but her settled position is on another map. Grug is
        # at the mailbox, and the local plan has nothing left to collect.
        done = asyncio.run(
            self.ns["_town_errand_mail"](
                self.fam,
                HUB,
                ["Grug", "Ugga"],
                {"Grug": _at(101, 100), "Ugga": _at(12, 9, map_id=1)},
                None,
            )
        )

        self.assertTrue(done)
        self.assertEqual([], self.written)

    def _hear(self):
        """The errand's log lines, as written."""
        lines = []
        self.ns["log"] = types.SimpleNamespace(
            info=lambda fmt, *args, **kw: lines.append(fmt % args if args else fmt)
        )
        return lines

    def _to_the_mail_step(self):
        self.tick()
        self.positions = {"Grug": _at(101, 100), "Bork": _at(103, 101)}
        self.assertEqual(te.GATHER, self.tick().phase)
        self.assertEqual(te.STEPS, self.tick().phase)
        state = self.tick()  # nothing to fund
        self.assertEqual(te.MAIL, state.current_step)
        return state

    def test_a_letter_the_mailbox_has_not_loaded_ends_the_mail_step_at_once(self):
        """#2402: eight such letters held the step its whole 900 seconds. The
        read is the bridge's own, over a world whose only letter was refused
        `no mail with that id` since its holder last logged out."""
        from test_mail_unloaded import bridge, letter, refusal, world

        def read(names):
            with world([letter("Bork", 9, 77)], [refusal("Bork", 9, 77, 2000, 1000)]):
                return bridge._fetch_mail_split(names)

        self.ns["_fetch_mail_split"] = read
        lines = self._hear()
        at_mail = self._to_the_mail_step()
        entered = self.now
        state = self.tick()
        self.assertEqual(te.STEPS, state.phase)
        self.assertGreater(state.step, at_mail.step)
        self.assertEqual([], self.written)
        self.assertEqual(900.0, te.STEP_SECONDS[te.MAIL])
        self.assertLess(self.now - entered, te.STEP_SECONDS[te.MAIL] / 10)
        self.assertFalse([line for line in lines if "ran out of time" in line])
        said = [line for line in lines if "wait for its next login" in line]
        self.assertEqual(1, len(said))
        self.assertIn("Bork mail 9", said[0])

    def test_the_errand_names_the_unreachable_letters_once(self):
        """One line per errand, however many passes the mail step takes: the
        loaded letter keeps the step open, the unloaded one is named once."""
        self.unloaded = frozenset({("Grug", 12), ("Bork", 31)})
        lines = self._hear()
        self._to_the_mail_step()
        for _ in range(3):
            self.assertEqual(te.MAIL, self.tick().current_step)
        said = [line for line in lines if "wait for its next login" in line]
        self.assertEqual(1, len(said), said)
        self.assertTrue(said[0].startswith("town errand mail: 2 letter(s)"))
        self.assertIn("Bork mail 31, Grug mail 12", said[0])
        self.assertIn("the mail step does not wait for them", said[0])

    def test_the_next_errand_names_them_again_and_no_letters_is_no_line(self):
        self.unloaded = frozenset({("Grug", 12)})
        lines = self._hear()
        mail = self.ns["_town_errand_mail"]
        where = {"Grug": _at(101, 100), "Bork": _at(103, 101)}
        marks = {}
        for step_marks in (marks, marks, {}):
            asyncio.run(mail(self.fam, HUB, ["Bork", "Grug"], where, None, step_marks))
        said = [line for line in lines if "wait for its next login" in line]
        self.assertEqual(2, len(said))
        del lines[:]
        self.unloaded = frozenset()
        asyncio.run(mail(self.fam, HUB, ["Bork", "Grug"], where, None, {}))
        self.assertFalse([line for line in lines if "next login" in line])

    def test_the_richest_member_posts_gold_before_the_post_is_taken(self):
        # wow-dev 2026-09-28: the warrior carried 54 gold, the rogue 2.
        rich = {
            "Grug": {"level": 38, "purse": 540103, "equipped": {"mainhand": 43}},
            "Bork": {"level": 35, "purse": 23904, "equipped": {"head": 38}},
        }
        self.ns["_fetch_gearup_facts"] = lambda names: rich
        self.tick()
        self.positions = {"Grug": _at(101, 100), "Bork": _at(103, 101)}
        self.assertEqual(te.GATHER, self.tick().phase)
        self.assertEqual(te.STEPS, self.tick().phase)
        state = self.tick()
        gift = 35 * gearup.FUND_PER_LEVEL - 23904
        self.assertEqual(
            [("Grug", "Bork", "send money:%d subject:For your gear" % gift)],
            self.written,
        )
        self.assertEqual(te.FUND, state.current_step)
        self.assertEqual(
            {"Bork": gift, "Grug": -gift},
            self.ns["_TOWN_ERRAND_FUNDED"][("Bork", "Grug")],
        )
        self.assertEqual(te.FUND, self.tick().current_step)  # the letter settles
        self.assertEqual(te.MAIL, self.tick(60.0).current_step)

    def test_with_no_gear_to_fund_the_family_funds_the_guilds_first_tab(self):
        # wow-dev 2026-09-29: the Horde guild had no tab, its master held
        # under a gold against the hundred it costs, and no sibling posted.
        rich = {
            "Grug": {"level": 18, "purse": 8467, "equipped": {"mainhand": 43}},
            "Bork": {"level": 16, "purse": 51567, "equipped": {"mainhand": 44}},
        }
        self.ns["_fetch_gearup_facts"] = lambda names: rich
        self.setup = {"master": "Grug", "purchased_tabs": 0, "master_mailed_copper": 0}
        self.tick()
        self.positions = {"Grug": _at(101, 100), "Bork": _at(103, 101)}
        self.assertEqual(te.GATHER, self.tick().phase)
        self.assertEqual(te.STEPS, self.tick().phase)
        state = self.tick()
        spare = 51567 - guildbank.tab_fund_float(16)
        self.assertEqual(
            [
                (
                    "Bork",
                    "Grug",
                    "send money:%d subject:For the guild bank" % (spare // 2),
                )
            ],
            self.written,
        )
        self.assertEqual(te.FUND, state.current_step)

    def test_a_guild_that_owns_its_tab_is_not_asked_for_more(self):
        rich = {
            "Grug": {"level": 18, "purse": 8467, "equipped": {"mainhand": 43}},
            "Bork": {"level": 16, "purse": 51567, "equipped": {"mainhand": 44}},
        }
        self.ns["_fetch_gearup_facts"] = lambda names: rich
        self.setup = {"master": "Grug", "purchased_tabs": 1, "master_mailed_copper": 0}
        self.tick()
        self.positions = {"Grug": _at(101, 100), "Bork": _at(103, 101)}
        self.tick()
        self.tick()
        self.tick()
        self.assertEqual([], self.written)

    def test_the_fund_step_waits_for_the_donor_at_the_mailbox(self):
        # wow-dev 2026-09-28 02:20: the step ran on a tick whose settled
        # reading had nobody at the mailbox, and ended with no letter.
        rich = {
            "Grug": {"level": 38, "purse": 540103, "equipped": {"mainhand": 43}},
            "Bork": {"level": 35, "purse": 23904, "equipped": {"head": 38}},
        }
        self.ns["_fetch_gearup_facts"] = lambda names: rich
        self.tick()
        self.positions = {"Grug": _at(101, 100), "Bork": _at(103, 101)}
        self.assertEqual(te.GATHER, self.tick().phase)
        self.assertEqual(te.STEPS, self.tick().phase)
        self.positions = {"Bork": _at(103, 101)}  # the donor's reading is gone
        self.assertEqual(te.FUND, self.tick().current_step)
        self.assertEqual(te.FUND, self.tick().current_step)
        self.assertEqual([], self.written)
        self.positions["Grug"] = _at(101, 100)
        self.tick()
        self.assertEqual("Grug", self.written[0][0])
        self.assertEqual("Bork", self.written[0][1])

    def test_an_absent_head_defers_the_errand_without_a_cooldown(self):
        # wow-dev 2026-09-27 21:15: the pod came up while the roster head was
        # out of the world, the capital read on his snapshot found nothing,
        # and "not going" started the two-hour cooldown. He was back at 21:17.
        # mod-overseer holds the family while its head is away and lets no
        # member lead in his place (mod-overseer#736), so the errand waits.
        del self.positions["Grug"]
        state = self.tick()
        self.assertFalse(state.active)
        self.assertEqual(0.0, state.ended)
        self.assertEqual([], self.fam.aims)
        self.assertEqual([], self.jobs)
        self.positions["Grug"] = _at(400, 400)
        self.assertEqual(te.GO, self.tick().phase)
        self.assertEqual(("town errand", "Grug", "at:0:100,100,10"), self.fam.aims[-1])

    def test_a_scattered_family_hearths_home_and_then_walks_the_last_yards(self):
        # wow-dev 2026-09-27 21:41: sent to Stormwind, the head 3,223 yards off
        # in the Burning Steppes and three members in Tirisfal, bound in
        # Ratchet beside a mailbox, vendors and a banker.
        self.home = dict(HOME)
        self.binds = _bound_at_home("Grug", "Bork")
        self.positions = {"Grug": _at(-7924, -1353), "Bork": _at(2050, -601)}
        state = self.tick()
        self.assertEqual(te.GO, state.phase)
        self.assertEqual(HOME["x"], state.hub["x"])
        self.assertEqual(["Bork", "Grug"], self.hearths)
        self.assertEqual([], self.fam.aims)  # the cast is not walked out of
        self.positions = {"Grug": _at(-1046, -3665, 1), "Bork": _at(-1044, -3663, 1)}
        self.tick(te.HEARTH_SECONDS)
        self.assertEqual("town errand", self.fam.aims[-1][0])
        self.assertEqual(["Bork", "Grug"], self.hearths)  # once, at the start

    def test_a_family_bound_in_two_towns_is_not_hearthed_apart(self):
        # The hub is the head's bind; a member bound in another town would land
        # there. Standing on another map from the hub, it cannot follow, so
        # nobody casts and the family is not split.
        self.home = dict(HOME)
        self.binds = _bound_at_home("Grug")
        self.binds["Bork"] = situation.Point(0, -8866.0, 667.0, 98.0)
        self.positions = {"Grug": _at(-7924, -1353), "Bork": _at(-7930, -1350)}
        self.tick()
        self.assertEqual([], self.hearths)

    def test_a_member_bound_elsewhere_on_the_hubs_map_walks_while_the_bound_cast(self):
        self.home = dict(HOME)
        self.binds = _bound_at_home("Grug")
        self.binds["Bork"] = situation.Point(0, -8866.0, 667.0, 98.0)
        self.positions = {
            "Grug": _at(-7924, -1353),
            "Bork": _at(-1500, -3700, 1),
        }
        self.tick()
        self.assertEqual(["Grug"], self.hearths)

    def test_a_member_that_sets_off_during_the_errand_is_left_out_of_it(self):
        # #4431: the errand goes on for the others and leaves the trip alone.
        self.assertNotIn("Bork", self.tick().left_out)
        self.ns["_class_trip_names"] = lambda names: {"Bork"} & set(names)
        self.assertIn("Bork", self.tick().left_out)

    def test_no_errand_starts_while_a_member_is_on_its_class_quest_trip(self):
        # It would hearth the leader away, and the module fetches a follower that
        # stands on another land than its leader.
        for away in ("Grug", "Bork"):
            with self.subTest(away=away):
                self.ns["_TOWN_ERRANDS"].clear()
                self.ns["_class_trip_names"] = lambda names, who=away: {who}
                asyncio.run(self.ns["_town_errand_once"](self.fam))
                self.assertEqual({}, self.ns["_TOWN_ERRANDS"])
                self.assertEqual([], self.fam.aims)
        self.ns["_class_trip_names"] = lambda names: set()
        self.assertTrue(self.tick().active)

    def test_the_family_is_not_sent_to_a_hub_only_a_stone_could_reach(self):
        # wow-dev 2026-09-29: head bound in Stormwind, four members bound in
        # Ratchet, all standing in the Barrens.
        self.home = {"map_id": 0, "x": -8877.0, "y": 652.0, "z": 96.0, "bind": True}
        ratchet = situation.Point(1, -943.0, -3720.0, 8.0)
        self.binds = {"Grug": situation.Point(0, -8866.0, 667.0, 98.0), "Bork": ratchet}
        self.positions = {"Grug": _at(-1000, -3700, 1), "Bork": _at(-1002, -3701, 1)}
        state = self.tick()
        self.assertFalse(state.active)
        self.assertEqual([], self.hearths)
        self.assertEqual([], self.jobs)
        self.assertEqual([], self.fam.aims)

    def test_no_errand_starts_over_a_campaign_that_has_waited_past_its_ceiling(self):
        self.stall = 58 * 60.0
        state = self.tick()
        self.assertFalse(state.active)
        self.assertEqual([], self.jobs)
        self.assertEqual([], self.hearths)
        self.assertEqual([], self.fam.aims)

    def test_a_straggler_hearths_home_while_the_family_gathers(self):
        # wow-dev 2026-09-27 22:26: Og's cast "never started", he was counted
        # as hearthed and left in Tirisfal while the other four stood at the
        # Ratchet mailbox.
        self.home = dict(HOME)
        self.binds = _bound_at_home("Grug", "Bork")
        self.positions = {"Grug": _at(-1034, -3675, 1), "Bork": _at(1572, -422)}
        self.hearthed = frozenset({"Bork"})
        state = self.tick()
        self.assertEqual([], self.hearths)  # counted as hearthed: left alone
        self.hearthed = frozenset()
        state = self.tick()
        self.assertEqual(te.GATHER, state.phase)
        self.assertEqual(["Bork"], self.hearths)
        self.hearthed = frozenset({"Bork"})
        self.tick()
        self.assertEqual(["Bork"], self.hearths)  # its row stands; not twice


class TheCapitalLookup(unittest.TestCase):
    """bridge._fetch_capital_hub reads the auctioneers on the map it is given."""

    def setUp(self):
        self.calls = []
        results = [
            [{"map_id": 1, "x": -900.0, "y": -3700.0, "name": "Kiln", "faction": 35}],
            {"map_id": 1, "x": -956.0, "y": -3745.0, "z": 5.0, "d2": 4000.0},
        ]
        calls = self.calls

        class Cur:
            def execute(self, sql, args):
                calls.append((sql, args))

            def fetchall(self):
                return results[0]

            def fetchone(self):
                return results[1]

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        class Conn(Cur):
            def cursor(self):
                return Cur()

        ns = {
            "auction": types.SimpleNamespace(
                TEAM_HOUSE={"alliance": 2},
                reachable_house=lambda team, faction: 2,
            ),
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=RuntimeError)
            ),
            "travel": types.SimpleNamespace(MAILBOX_GO_TYPE=19),
            "_connect": Conn,
            "NPC_FLAG_AUCTIONEER": 2097152,
            "ERRAND_HUB_MAILBOX_YARDS": 120.0,
            "_ERRAND_AUCTIONEERS_SQL": "AUCTIONEERS",
            "_ERRAND_MAILBOX_SQL": "MAILBOX",
        }
        module = ast.Module(body=_functions("_fetch_capital_hub"), type_ignores=[])
        exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source
        self.fetch = ns["_fetch_capital_hub"]

    def test_inside_an_instance_the_auctioneers_are_read_at_the_door(self):
        # Razorfen Downs (map 129): the lookup runs on Kalimdor (map 1) from
        # the door, not on the instance map, which has no auctioneer.
        inside = _at(2593.9, 1124.6, 129)
        standing = te.errand_standing(
            inside, {"129": {"map": 1, "x": -4666.5, "y": -2536.8}}
        )
        hub = self.fetch("Grug", "alliance", standing)
        sql, args = self.calls[0]
        self.assertEqual("AUCTIONEERS", sql)
        self.assertEqual((-4666.5, -2536.8, 1, "Grug", 2097152), args)
        self.assertEqual(1, hub["map_id"])
        self.assertEqual("the auctioneer Kiln", hub["place"])

    def test_no_reading_reads_nothing(self):
        self.assertEqual({}, self.fetch("Grug", "alliance", None))
        self.assertEqual([], self.calls)


class TheCutOffVendorAimAdapter(unittest.TestCase):
    def setUp(self):
        self.current = {"Ugga": ""}
        self.writes = []
        self.accept = True
        self.logs = []
        self.ledgers = {}
        ns = {
            "asyncio": asyncio,
            "bag_pressure": bag_pressure,
            "professions": professions,
            "townslot": townslot,
            "time": types.SimpleNamespace(monotonic=lambda: 100.0),
            "log": types.SimpleNamespace(info=lambda *args: self.logs.append(args)),
            "_is_economy_aim": lambda aim: aim == "vendor",
            "_current_travel_npc": lambda name: self.current.get(name, ""),
            "_write_trade_errand": lambda errand: (
                self.writes.append(errand) or self.accept
            ),
        }
        module = ast.Module(
            body=_functions("_aim_stranded_bag_pressure_members"),
            type_ignores=[],
        )
        exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102
        self.ns = ns
        self.adapter = types.SimpleNamespace()
        self.adapter._claims = claims.Claims()
        self.adapter._stranded_vendor_slots = self.ledgers

    def run_aim(self, positions=None, slots=None, in_run=False):
        return asyncio.run(
            self.ns["_aim_stranded_bag_pressure_members"](
                self.adapter,
                ["Grug", "Ugga"],
                "Grug",
                positions or {"Grug": {"map_id": 0}, "Ugga": {"map_id": 1}},
                slots or {"Grug": 2, "Ugga": 0},
                in_run,
            )
        )

    def test_only_the_guarded_self_contained_vendor_aim_is_written(self):
        self.assertEqual(self.run_aim(), 1)
        self.assertEqual(
            self.writes,
            [professions.Errand(character="Ugga", travel_npc="vendor")],
        )
        self.assertEqual(self.ledgers["Ugga"].holder.character, "Ugga")
        self.assertEqual(self.ledgers["Ugga"].holder.aim, "vendor")

    def test_existing_vendor_aim_is_kept_and_not_rewritten(self):
        self.current["Ugga"] = "vendor"
        self.assertEqual(self.run_aim(), 0)
        self.assertEqual(self.writes, [])

    def test_guard_refusal_is_not_retried_with_a_different_aim(self):
        self.accept = False
        self.assertEqual(self.run_aim(), 0)
        self.assertEqual(
            self.writes,
            [professions.Errand(character="Ugga", travel_npc="vendor")],
        )

    def test_in_run_never_reaches_the_writer(self):
        self.assertEqual(self.run_aim(in_run=True), 0)
        self.assertEqual(self.writes, [])

    def test_no_member_is_aimed_while_the_familys_raid_gathers(self):
        asked = []
        for phase, aimed in (("ASSEMBLE", 0), ("", 1)):
            self.ns["_active_raid_phase"] = lambda n, p=phase: asked.append(n) or p
            self.writes.clear()
            self.assertEqual(self.run_aim(), aimed)
            self.assertEqual(len(self.writes), aimed)
        self.assertEqual(asked, ["Grug", "Grug"])

    def test_the_economy_pass_is_told_the_same(self):
        self.ns["_active_raid_phase"] = lambda name: "ASSEMBLE"
        aimed = asyncio.run(
            self.ns["_aim_stranded_bag_pressure_members"](
                self.adapter,
                ["Grug", "Ugga"],
                "Grug",
                {},
                {"Ugga": 0},
                False,
                explicit_targets=["Ugga"],
                claimant="economy",
            )
        )
        self.assertEqual((aimed, self.writes), (0, []))

    def test_town_errand_only_calls_it_under_live_bag_pressure(self):
        body = BRIDGE[BRIDGE.index("    async def _town_errand_once(") :]
        body = body[: body.index("    async def _town_errand_yield_for_weapon(")]
        self.assertIn("if bag_pressure_needed and not in_run:", body)
        self.assertIn("await self._aim_stranded_bag_pressure_members(", body)


class TheMovementChoice(unittest.TestCase):
    """The movement choice is not offered the town errand's walk to drop."""

    def facts(self, claimant):
        import jev_movement

        holder = types.SimpleNamespace(
            claimant=claimant, character="Grug", aim="at:1:1,2,3"
        )
        fam = types.SimpleNamespace(
            _travel_slot_of=lambda key: types.SimpleNamespace(holder=holder),
        )

        async def where(key, names, leader):
            return object()

        fam._situation_for = where
        ns = {
            "asyncio": asyncio,
            "jev_movement": jev_movement,
            "TOWN_ERRAND_CLAIMANT": "town errand",
            "WEAPON_SKILL_CLAIMANT": "weapon master",
            "_movement_reads": lambda names: {"binds": {}, "hearthed": frozenset()},
        }
        module = ast.Module(body=_functions("_movement_facts"), type_ignores=[])
        exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source
        return asyncio.run(ns["_movement_facts"](fam, "Grug", ["Grug"], "Grug"))

    def test_the_town_errand_walk_is_not_offered(self):
        self.assertEqual("", self.facts("town errand").errand)

    def test_weapon_training_walk_is_not_offered_to_the_death_fallback(self):
        self.assertEqual("", self.facts("weapon master").errand)

    def test_a_cast_that_never_started_is_no_hearth(self):
        start = BRIDGE.index("_MOVEMENT_HEARTHED = (")
        sql = BRIDGE[start : BRIDGE.index(")", BRIDGE.index("SECOND", start))]
        self.assertIn("status NOT IN ('error', 'unchanged')", sql)

    def test_another_pass_walk_still_is(self):
        self.assertEqual("at:1:1,2,3", self.facts("bank").errand)


if __name__ == "__main__":
    unittest.main()


class ATwoHanderFillsTheOffHand(unittest.TestCase):
    """#1375: a paladin with a two-handed axe was "4 empty" every cooldown."""

    WORN = (
        "head",
        "neck",
        "shoulder",
        "shirt",
        "chest",
        "waist",
        "legs",
        "feet",
        "wrist",
        "hands",
        "finger1",
        "finger2",
        "back",
    )

    def fact(self, subclass, cls="paladin"):
        equipped = {slot: {"item_level": 45} for slot in self.WORN}
        equipped["mainhand"] = {
            "item_level": 42,
            "item_class": 2,
            "item_subclass": subclass,
        }
        return {"Grog": {"class": cls, "equipped": equipped, "purse": 147483}}

    def test_the_measured_paladin_is_not_short(self):
        self.assertEqual([], te.short_of_gear(self.fact(1)))

    def test_a_one_hander_still_leaves_the_off_hand_empty(self):
        self.assertEqual(
            ["Grog (4 empty)"], te.short_of_gear(self.fact(0, cls="warrior"))
        )

    def test_a_warriors_ranged_slot_still_counts(self):
        self.assertEqual(
            ["Grog (3 empty)"], te.short_of_gear(self.fact(1, cls="warrior"))
        )

    def test_the_subclasses_are_gearups(self):
        self.assertEqual(set(te.TWO_HAND_SUBCLASSES), set(gearup.TWO_HAND_SUBCLASSES))


class TheFloorSaleCooldown(unittest.TestCase):
    def _start(self, gap, floor_sale):
        state = te.State(ended=1000.0)
        return te.should_start(
            state,
            now=1000.0 + gap,
            in_run=False,
            mail_gear={},
            facts={},
            bag_pressure_needed=True,
            floor_sale=floor_sale,
        )

    def test_a_released_hold_with_a_sale_tries_again_within_the_hour(self):
        gap = te.FLOOR_SALE_COOLDOWN_SECONDS
        self.assertEqual(te.BAG_PRESSURE_WHY, self._start(gap, True))
        self.assertEqual("", self._start(gap, False))

    def test_it_is_still_a_cooldown(self):
        self.assertEqual("", self._start(60.0, True))


class WhatATripWouldSell(unittest.TestCase):
    """townerrand.sale_waits: no second trip for stacks the last one kept."""

    def test_nothing_to_sell_is_no_trip(self):
        self.assertFalse(te.sale_waits(0, None, False))
        self.assertFalse(te.sale_waits(0, 13, True))

    def test_a_stack_and_no_known_trip_is_one(self):
        self.assertTrue(te.sale_waits(1, None, False))

    def test_a_trip_that_sold_nothing_needs_a_larger_count(self):
        self.assertFalse(te.sale_waits(13, 13, False))
        self.assertFalse(te.sale_waits(12, 13, False))
        self.assertTrue(te.sale_waits(14, 13, False))

    def test_a_trip_that_sold_something_may_go_again_for_the_rest(self):
        self.assertTrue(te.sale_waits(5, 13, True))


class ARunMakesTheBagsNewForTheCooldown(unittest.TestCase):
    """#2116. wow-dev 2026-11-09: Zug's run ended 04:12 with members at 0 to 3
    free slots, the last errand had ended 03:11, and the two hour cooldown kept
    the bag-room errand from starting until a bridge restart forgot it at 04:36."""

    def _start(self, state, gap, bag=True, why_gear=False):
        return te.should_start(
            state,
            now=state.ended + gap,
            in_run=False,
            mail_gear={"Bork": 2} if why_gear else {},
            facts={},
            bag_pressure_needed=bag,
        )

    def test_without_a_run_the_cooldown_holds(self):
        state = te.State(ended=1000.0)
        self.assertEqual("", self._start(state, 3600.0))

    def test_after_a_run_the_bag_room_errand_starts_at_once(self):
        state = te.note_run(te.State(ended=1000.0))
        self.assertTrue(state.ran_since)
        self.assertEqual(te.BAG_PRESSURE_WHY, self._start(state, 60.0))

    def test_after_a_run_other_errands_still_wait_out_the_cooldown(self):
        state = te.note_run(te.State(ended=1000.0))
        self.assertEqual("", self._start(state, 3600.0, bag=False, why_gear=True))

    def test_a_run_before_any_errand_or_during_one_changes_nothing(self):
        fresh = te.State()
        self.assertEqual(fresh, te.note_run(fresh))
        active = te.start(0.0, HUB, te.BAG_PRESSURE_WHY)
        self.assertEqual(active, te.note_run(active))

    def test_a_finished_errand_forgets_the_run_it_followed(self):
        state = te.note_run(te.State(ended=1000.0))
        new, _ = te.advance(
            te.start(2000.0, HUB, te.BAG_PRESSURE_WHY), 2100.0, bag_room_made=True
        )
        self.assertFalse(new.ran_since)
        self.assertFalse(te.start(2000.0, HUB, "x").ran_since)
        self.assertTrue(state.ran_since)

    def test_the_adapter_notes_a_run_it_sees(self):
        self.assertIn("townerrand.note_run(state)", BRIDGE)


class AWalkThatNeverLandedMayBeTriedAgainSoon(unittest.TestCase):
    """#2116. wow-dev 2026-11-09: the walk to a vendor was released at 04:57
    after 20 minutes without landing, and the family went back to questing with
    full bags for the rest of the cooldown."""

    def _released(self, why_go=True):
        state = te.start(0.0, HUB, te.BAG_PRESSURE_WHY)
        new, line = te.advance(state, te.GO_SECONDS + 1.0)
        self.assertEqual(te.DONE, new.phase, line)
        return new

    def _start(self, state, gap, floor_sale=False):
        return te.should_start(
            state,
            now=state.ended + gap,
            in_run=False,
            mail_gear={},
            facts={},
            bag_pressure_needed=True,
            floor_sale=floor_sale,
        )

    def test_the_unlanded_release_is_marked(self):
        self.assertTrue(self._released().unlanded)

    def test_it_may_start_again_after_the_short_retry(self):
        state = self._released()
        self.assertEqual("", self._start(state, te.UNLANDED_RETRY_SECONDS - 1))
        self.assertEqual(
            te.BAG_PRESSURE_WHY, self._start(state, te.UNLANDED_RETRY_SECONDS + 1)
        )

    def test_any_other_release_keeps_the_whole_cooldown(self):
        state = te.start(0.0, HUB, te.BAG_PRESSURE_WHY)
        done, _ = te.advance(state, 10.0, in_run=True)
        self.assertFalse(done.unlanded)
        self.assertEqual("", self._start(done, te.UNLANDED_RETRY_SECONDS + 1))
        steps, _ = te.advance(replace_phase(state, te.STEPS), te.TOTAL_SECONDS + 1.0)
        self.assertFalse(steps.unlanded)


def replace_phase(state, phase):
    import dataclasses

    return dataclasses.replace(state, phase=phase)


class AHubThatNeverLandedIsNotATrip(unittest.TestCase):
    """#1261: only a bag-room errand has another aim to choose, so any other
    errand does not start for a hub its walk was released from unlanded."""

    WHY = "bought gear waits in the mailbox for Bork"

    def test_a_gear_errand_refuses_a_released_hub(self):
        self.assertTrue(te.unreachable_hub(self.WHY, HUB, [(dict(HUB), 0.0)], 600.0))

    def test_the_memory_expires(self):
        released = [(dict(HUB), 0.0)]
        self.assertFalse(
            te.unreachable_hub(self.WHY, HUB, released, te.AIM_MEMORY_SECONDS + 1)
        )

    def test_a_hub_elsewhere_is_not_refused(self):
        far = dict(HUB, x=HUB["x"] + te.AIM_SAME_YARDS + 50.0)
        self.assertFalse(te.unreachable_hub(self.WHY, HUB, [(far, 0.0)], 600.0))

    def test_a_bag_room_errand_keeps_its_own_fallback(self):
        released = [(dict(HUB), 0.0)]
        self.assertFalse(te.unreachable_hub(te.BAG_PRESSURE_WHY, HUB, released, 600.0))
        self.assertFalse(
            te.unreachable_hub(te.LOOP_WHY + "bags low", HUB, released, 600.0)
        )

    def test_no_hub_is_not_this_refusal(self):
        self.assertFalse(te.unreachable_hub(self.WHY, {}, [(dict(HUB), 0.0)], 600.0))


class TheLeaderThatCannotWalk(unittest.TestCase):
    """The Zug family's sale trip never landed (wow-dev 2026-11-14).

    The profession loop's town errand took the family's one travel column,
    the module held the leader still to regroup a straggler, the walk
    "did not land in 1200s", and the loop asked for the next errand at once,
    so the ordinary sale trip was refused the column on every pass.
    """

    LOOP = "profession loop: Zrog below 8 free bag slots"

    def _kw(self, now):
        return dict(now=now, in_run=False, mail_gear={}, facts={})

    def test_a_loop_errand_is_not_restarted_straight_after_one_that_never_landed(self):
        unlanded, _ = te.advance(te.start(0.0, HUB, self.LOOP), te.GO_SECONDS)
        self.assertTrue(unlanded.unlanded)
        soon = self._kw(unlanded.ended + 60.0)
        self.assertEqual("", te.should_start(unlanded, loop_why=self.LOOP, **soon))
        late = self._kw(unlanded.ended + te.LOOP_UNLANDED_RETRY_SECONDS)
        self.assertEqual(
            self.LOOP, te.should_start(unlanded, loop_why=self.LOOP, **late)
        )

    def test_a_loop_errand_after_one_that_landed_is_not_held_back(self):
        done, _ = te.end(te.start(0.0, HUB, self.LOOP), 500.0, "every step ran")
        self.assertFalse(done.unlanded)
        self.assertEqual(
            self.LOOP,
            te.should_start(done, loop_why=self.LOOP, **self._kw(510.0)),
        )

    def test_a_leader_that_stands_still_ends_the_walk_early(self):
        s = te.start(0.0, HUB, self.LOOP)
        s, line = te.advance(s, 10.0, hub_yards=997.0)
        self.assertEqual(te.GO, s.phase)
        s, line = te.advance(s, 10.0 + te.GO_STALL_SECONDS - 1, hub_yards=997.0)
        self.assertEqual(te.GO, s.phase)
        s, line = te.advance(s, 10.0 + te.GO_STALL_SECONDS, hub_yards=996.0)
        self.assertEqual(te.DONE, s.phase)
        self.assertIn(te.DID_NOT_LAND, line)
        self.assertTrue(s.unlanded)
        self.assertLess(s.ended, te.GO_SECONDS)

    def test_a_leader_that_keeps_closing_is_never_cut(self):
        s = te.start(0.0, HUB, self.LOOP)
        yards = 3000.0
        for tick in range(1, 19):
            yards -= 100.0
            s, _ = te.advance(s, tick * 60.0, hub_yards=yards)
            self.assertEqual(te.GO, s.phase)

    def test_no_reading_leaves_the_old_bound_alone(self):
        s = te.start(0.0, HUB, self.LOOP)
        for tick in range(1, 15):
            s, _ = te.advance(s, tick * 60.0, hub_yards=None)
        self.assertEqual(te.GO, s.phase)

    def test_a_hearth_cast_does_not_count_as_standing_still(self):
        s = te.start(0.0, HUB, self.LOOP, hearthed=True)
        s, _ = te.advance(s, te.HEARTH_SECONDS - 1, hub_yards=4000.0)
        s, _ = te.advance(s, te.HEARTH_SECONDS + 10.0, hub_yards=4000.0)
        self.assertEqual(te.GO, s.phase)

    def test_yards_to_reads_the_hub_and_refuses_another_map(self):
        self.assertAlmostEqual(
            50.0, te.yards_to(HUB, {"map_id": 0, "pos_x": 150.0, "pos_y": 100.0})
        )
        self.assertIsNone(
            te.yards_to(HUB, {"map_id": 1, "pos_x": 150.0, "pos_y": 100.0})
        )
        self.assertIsNone(te.yards_to(HUB, None))


class TheBridgeReadsTheLeaderTowardTheHub(unittest.TestCase):
    def test_the_errand_pass_hands_advance_the_leaders_yards_to_the_hub(self):
        self.assertIn(
            "hub_yards=townerrand.yards_to(hub, positions.get(leader))", BRIDGE
        )


class AWalkThatKeepsRestartingIsReleased(unittest.TestCase):
    """#2151, #1261. The leader's walk to the mailbox ended and restarted
    again and again (the module cleared the aim, the errand wrote it back)
    and the family held its one travel column the whole time. The yard
    bound did not see it: each restart gained a few yards. A walk that has
    restarted GO_RESTART_BOUND times without gaining GO_PROGRESS_YARDS is
    released as one that did not land, by name."""

    def _aimed(self):
        s = te.start(0.0, HUB, te.BAG_PRESSURE_WHY)
        s, _ = te.advance(s, 5.0, hub_yards=900.0)
        return te.aimed(s, 5.0)

    def test_it_stops_at_the_bound_and_names_the_restarts(self):
        s = self._aimed()
        for tick in range(1, te.GO_RESTART_BOUND):
            s, line = te.advance(s, 5.0 + tick * 30.0, hub_yards=900.0, aim_lost=True)
            self.assertEqual(te.GO, s.phase, line)
        s, line = te.advance(s, 400.0, hub_yards=900.0, aim_lost=True)
        self.assertEqual(te.DONE, s.phase)
        self.assertIn(te.DID_NOT_LAND, line)
        self.assertIn("restarted %d times" % te.GO_RESTART_BOUND, line)
        self.assertTrue(s.unlanded)

    def test_a_walk_the_server_ended_has_the_shorter_bound(self):
        # #4106: 7 errands whose leader the server gave up on the way were
        # written four times each and none landed. An aim another pass cleared
        # says less, and keeps the longer bound.
        s = self._aimed()
        for tick in range(1, te.GO_ENDED_BOUND):
            s, line = te.advance(
                s, 5.0 + tick * 30.0, hub_yards=900.0, aim_lost=True, walk_over=True
            )
            self.assertEqual(te.GO, s.phase, line)
        s, line = te.advance(s, 400.0, hub_yards=900.0, aim_lost=True, walk_over=True)
        self.assertEqual(te.DONE, s.phase)
        self.assertIn("restarted %d times" % te.GO_ENDED_BOUND, line)
        self.assertTrue(s.unlanded)
        self.assertLess(te.GO_ENDED_BOUND, te.GO_RESTART_BOUND)

    def test_the_gap_is_longer_than_one_poll_of_the_travel_drive(self):
        self.assertGreater(te.HANDBACK_GAP_SECONDS, 5.0)

    def test_a_walk_that_gains_ground_between_restarts_is_not_cut(self):
        s = self._aimed()
        yards = 900.0
        for tick in range(1, 3 * te.GO_RESTART_BOUND):
            yards -= 2 * te.GO_PROGRESS_YARDS
            s, line = te.advance(s, 5.0 + tick * 30.0, hub_yards=yards, aim_lost=True)
            self.assertEqual(te.GO, s.phase, line)

    def test_a_walk_with_its_aim_standing_is_never_counted(self):
        s = self._aimed()
        for tick in range(1, 4 * te.GO_RESTART_BOUND):
            s, _ = te.advance(s, 5.0 + tick * 10.0, hub_yards=900.0)
            self.assertEqual(0, s.go_restarts)

    def test_arriving_on_the_restart_still_gathers(self):
        s = self._aimed()
        s, line = te.advance(s, 40.0, leader_at_hub=True, aim_lost=True)
        self.assertEqual(te.GATHER, s.phase, line)

    def test_the_release_is_remembered_so_the_next_errand_picks_another_aim(self):
        s = self._aimed()
        old = s
        for tick in range(1, te.GO_RESTART_BOUND + 1):
            old = s
            s, _ = te.advance(s, 5.0 + tick * 30.0, hub_yards=900.0, aim_lost=True)
        self.assertEqual(HUB, te.unlanded_aim(old, s))


class AnAimStillStandingOverAnEndedWalkIsTheErrandsToHandBack(unittest.TestCase):
    """#3616. The module ends a failed walk but leaves the bridge's aim in
    the travel column - its book "did not claim the aim it would have
    erased" - and that stale aim fences every later aim, so the errand
    spends its whole GO ceiling re-writing a refused aim. The column holding
    exactly this errand's aim while the module's fresh intent book no longer
    says it drives the errand walk is a walk that ended, and the pass that
    wrote the aim is the one that hands it back."""

    AIM = "at:0:100,100,10"

    def test_our_own_standing_aim_with_a_fresh_non_errand_book_is_the_end(self):
        self.assertTrue(te.walk_ended(self.AIM, self.AIM, "none", True))
        self.assertTrue(te.walk_ended(self.AIM, self.AIM, "regroup", True))
        self.assertTrue(te.walk_ended(self.AIM, self.AIM, "quest", True))

    def test_a_walk_still_on_the_books_table_has_not_ended(self):
        # The module writes "none" between two intents with the request still
        # open, and another aim on the table is not this errand's walk.
        ask = jev_family_intent.Ask("errand", "travel column", self.AIM)
        other = jev_family_intent.Ask("errand", "travel column", "at:0:200,200,10")
        for kind in ("none", "regroup", "fetch", "quest"):
            with self.subTest(kind=kind):
                self.assertFalse(te.walk_ended(self.AIM, self.AIM, kind, True, (ask,)))
                self.assertTrue(te.walk_ended(self.AIM, self.AIM, kind, True, (other,)))

    def test_a_row_counts_from_ten_seconds_after_the_aim(self):
        # The module's travel drive polls every 5 seconds; two polls are 10.
        def ended(aimed_for, age):
            return te.walk_ended(
                self.AIM, self.AIM, "none", True, (), age, aimed_for=aimed_for
            )

        self.assertFalse(ended(39.0, 30.0))
        self.assertTrue(ended(40.0, 30.0))

    def test_a_rewritten_aim_starts_the_clock_again(self):
        first = te.aimed(te.start(0.0, HUB, "w"), 30.0)
        self.assertEqual(30.0, first.go_aimed_at)
        self.assertEqual(30.0, te.aimed(first, 60.0).go_aimed_at)
        self.assertEqual(90.0, te.aimed(first, 90.0, again=True).go_aimed_at)

    def test_a_walk_the_module_drives_is_never_declared_ended(self):
        self.assertFalse(te.walk_ended(self.AIM, self.AIM, te.WALKING_KIND, True))

    def test_a_stale_intent_row_proves_nothing(self):
        self.assertFalse(te.walk_ended(self.AIM, self.AIM, "none", False))

    def test_an_empty_column_or_a_foreign_aim_is_not_ours_to_release(self):
        self.assertFalse(te.walk_ended("", self.AIM, "none", True))
        self.assertFalse(te.walk_ended(None, self.AIM, "none", True))
        self.assertFalse(te.walk_ended("at:0:200,200,10", self.AIM, "none", True))


class TheBridgeCountsALostAim(unittest.TestCase):
    def test_the_pass_hands_advance_whether_the_aim_was_cleared(self):
        self.assertIn("aim_lost=aim_lost", BRIDGE)
        self.assertIn("townerrand.aimed(state, written_at, again=aim_lost)", BRIDGE)

    def test_only_an_empty_column_after_our_own_aim_is_a_lost_aim(self):
        self.assertIn("state.go_aimed", BRIDGE)
        self.assertIn("aim_lost = not await asyncio.to_thread(column, leader)", BRIDGE)

    def test_a_standing_aim_over_an_ended_walk_is_handed_back_and_counted(self):
        self.assertIn("townerrand.walk_ended(", BRIDGE)
        self.assertIn("await asyncio.to_thread(clear, leader, standing)", BRIDGE)

    def test_the_handback_wants_a_fresh_intent_row_that_says_not_errand(self):
        self.assertIn("age <= jev_family_intent.FRESH_SECONDS", BRIDGE)
        self.assertIn('str(row.get("current_kind") or "none")', BRIDGE)


class TheRunWait(unittest.TestCase):
    def ended(self, **kw):
        return te.State(ended=100.0, **kw)

    def test_waits_until_the_window_ends_while_a_run_is_queued(self):
        until = te.run_wait_until(self.ended(), 200.0, run_queued=True)
        self.assertEqual(100.0 + te.RUN_WAIT_SECONDS, until)

    def test_no_wait_without_a_queued_run_or_after_the_run_opened(self):
        self.assertEqual(0.0, te.run_wait_until(self.ended(), 200.0, run_queued=False))
        self.assertEqual(
            0.0,
            te.run_wait_until(self.ended(ran_since=True), 200.0, run_queued=True),
        )

    def test_no_wait_for_a_member_with_no_room_or_a_family_never_sent(self):
        self.assertEqual(
            0.0, te.run_wait_until(self.ended(), 200.0, run_queued=True, no_room=True)
        )
        self.assertEqual(0.0, te.run_wait_until(te.State(), 200.0, run_queued=True))

    def test_the_order_into_the_dungeon_starts_the_window_again(self):
        now = 100.0 + te.RUN_WAIT_SECONDS + 60.0
        for no_room in (False, True):
            until = te.run_wait_until(
                self.ended(),
                now,
                run_queued=True,
                no_room=no_room,
                ordered=now - 720.0,
            )
            self.assertEqual(now - 720.0 + 1800.0, until)

    def test_an_order_without_a_queued_run_or_out_of_its_window_is_no_wait(self):
        now = 100.0 + 2 * te.RUN_WAIT_SECONDS
        for queued, ordered in ((False, now - 60.0), (True, now - 1800.0)):
            self.assertEqual(
                0.0,
                te.run_wait_until(
                    self.ended(), now, run_queued=queued, ordered=ordered
                ),
            )

    def test_the_window_is_thirty_minutes_and_env_tunable(self):
        self.assertEqual(1800.0, te.RUN_WAIT_SECONDS)

    def reloaded(self, value):
        """RUN_WAIT_SECONDS and the refused reads after a reload with the
        environment variable set to `value` (None: unset)."""
        import importlib
        import os
        from unittest import mock

        env = {} if value is None else {"TOWN_ERRAND_RUN_WAIT_SECONDS": value}
        try:
            with mock.patch.dict(os.environ, env):
                if value is None:
                    os.environ.pop("TOWN_ERRAND_RUN_WAIT_SECONDS", None)
                module = importlib.reload(te)
                return module.RUN_WAIT_SECONDS, list(module.ENV_REJECTED)
        finally:
            importlib.reload(te)

    def test_the_environment_sets_the_window(self):
        self.assertEqual((600.0, []), self.reloaded("600"))

    def test_a_bad_or_negative_value_keeps_the_default_and_is_noted(self):
        for raw in ("soon", "-5", "nan"):
            seconds, rejected = self.reloaded(raw)
            self.assertEqual(1800.0, seconds, raw)
            self.assertEqual([("TOWN_ERRAND_RUN_WAIT_SECONDS", raw)], rejected)


class TheBridgeIsParsedOnce(unittest.TestCase):
    """The bridge source is parsed once, not again for each extracting test."""

    def test_functions_select_without_reparsing_bridge(self):
        with mock.patch.object(
            ast, "parse", side_effect=AssertionError("bridge re-parsed")
        ):
            (first,) = _functions("_movement_facts")
            (second,) = _functions("_movement_facts")
        self.assertEqual("_movement_facts", first.name)
        self.assertIsNot(first, second)
