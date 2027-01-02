"""A staging campaign owns its leader's travel column (#227).

Measured on wow-dev 2026-09-23. The Horde family's Ragefire Chasm order was
active and the leader carried `job='dungeon:ragefire'`, and run 1 never
staged:

    05:13:19 town slot: clearance takes the traveller Zug from bags ...
    05:13:19 clearance: Zug hold letters for the guild; leader=Zug aimed at
             a mailbox (taken=True)
    ~05:17   overseer: dungeon run 1 defers staging because leader 'Zug' has
             outstanding travel errand 'at:1:-443.7,-2649.1,95.8'
    05:30:47 overseer: 'Zug' was sent to 'at:1:-443.7,-2649.1,95.8' and made
             no progress in 18 attempts - releasing the errand before
             upstream can teleport it
    05:30:47 overseer: travel release for 'Zug' skipped the column write -
             a profession errand (skill 186) and errand '...' are outstanding
             and this book never claimed the aim it would have erased

Pinned here against fakes:

  * While the campaign owns the leader, every town pass waits, whatever its
    lease, reservation or urgency.
  * The bridge hands back the aim a bridge pass left on the leader, and a
    trainer walk, and nothing it cannot name as its own.
  * An owner that asks for a walk which has stopped closing gives it up and
    does not ask for it again; clearance then picks another mailbox.
  * A withheld campaign, or one that is done, gets the town errands back.
"""

import ast
import asyncio
import dataclasses
import pathlib
import types
import unittest
from unittest import mock

import bag_pressure
import campaignqueue
import claims
import jev_activity
import guildjobs
import jobs
import learnaim
import raidrun
import townslot
import tradechoice as real_tradechoice
import travel

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)

MAILBOX = "at:1:-443.7,-2649.1,95.8"
# The free slots after the 05:08 bag purchase: nobody is withheld.
FREE = {"Oz": 30, "Uzza": 17, "Zork": 16, "Zrog": 18, "Zug": 9}
# The free slots at 04:31, when the campaign was withheld for bag space.
FULL = {"Oz": 23, "Uzza": 10, "Zork": 6, "Zrog": 6, "Zug": 2}
NAMES = ["Oz", "Uzza", "Zork", "Zrog", "Zug"]


def economy(aim):
    # bridge.ECONOMY_ERRANDS, a point, or a creature entry.
    keywords = ("vendor", "banker", "repair", "guild banker", "auctioneer")
    return aim in keywords or aim.startswith("at:") or aim.isdigit()


def retaskable(aim):
    if aim.isdigit():
        return ("", aim, "vendor")
    return ("", aim)


_BRIDGE_TREE = ast.parse(BRIDGE)
_BRIDGE_NODES = tuple(ast.walk(_BRIDGE_TREE))


def _bridge_tree():
    """The one parsed bridge.py tree; _bridge_nodes and _constants read it."""
    return _BRIDGE_TREE


def _bridge_nodes():
    """bridge.py's nodes, parsed once: a parse for each loaded function cost
    this module minutes."""
    return _BRIDGE_NODES


def _function(name):
    for node in _bridge_nodes():
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        ):
            return node
    raise AssertionError("%s not found in bridge.py" % name)


def _load(names, namespace):
    module = ast.Module(body=[_function(n) for n in names], type_ignores=[])
    exec(compile(module, "bridge.py", "exec"), namespace)  # noqa: S102
    return namespace


class _Log:
    def __init__(self):
        self.lines = []

    def info(self, msg, *a, **k):
        self.lines.append(msg % a if a else msg)

    warning = exception = debug = info


def _thread(fn, *a, **k):
    async def run():
        return fn(*a, **k)

    return run()


class Clock:
    def __init__(self, now=0.0):
        self.now = now

    def monotonic(self):
        return self.now


# --- the pure halves ---------------------------------------------------------


class TheRule(unittest.TestCase):
    def test_the_live_state_owns_the_leader(self):
        self.assertTrue(
            townslot.campaign_owns_traveller(
                "dungeon:ragefire", "dungeon:ragefire", False
            )
        )

    def test_a_withheld_campaign_does_not(self):
        self.assertFalse(
            townslot.campaign_owns_traveller(
                "dungeon:ragefire", "dungeon:ragefire", True
            )
        )

    def test_a_jev_interlude_does_not(self):
        """The sell interlude writes job=quest for its lease."""
        self.assertFalse(
            townslot.campaign_owns_traveller("dungeon:ragefire", "quest", False)
        )

    def test_no_active_entry_does_not(self):
        self.assertFalse(
            townslot.campaign_owns_traveller("", "dungeon:ragefire", False)
        )

    def test_a_bag_withhold_does_not_take_back_a_staging_leader(self):
        """#1104: the withhold stops a run opening, not one being staged."""
        self.assertTrue(
            townslot.campaign_owns_traveller(
                "dungeon:scarlet", "dungeon:scarlet", True, staging=True
            )
        )

    def test_staging_does_not_own_a_leader_off_the_job(self):
        self.assertFalse(
            townslot.campaign_owns_traveller(
                "dungeon:scarlet", "quest", True, staging=True
            )
        )


def _held_by_clearance(now=0.0):
    slot = townslot.Slot(releasable=economy)
    taken = slot.want(
        claimant="clearance",
        character="Zug",
        aim=MAILBOX,
        leader="Zug",
        column="",
        retaskable=retaskable(MAILBOX),
        now=now,
    )
    slot.settle(taken, True, now)
    return slot


class EveryPassWaits(unittest.TestCase):
    def ask(self, slot, claimant, aim, column, now, urgent=False):
        return slot.want(
            claimant=claimant,
            character="Zug",
            aim=aim,
            leader="Zug",
            column=column,
            retaskable=retaskable(aim),
            now=now,
            urgent=urgent,
        )

    def test_no_pass_takes_a_free_column(self):
        slot = townslot.Slot(releasable=economy)
        slot.yield_to_campaign("dungeon:ragefire on Zug")
        for claimant, aim in (
            ("clearance", MAILBOX),
            ("bags", "3481"),
            ("economy", "vendor"),
            ("gather", "at:1:1,2,3"),
        ):
            d = self.ask(slot, claimant, aim, "", 0.0)
            self.assertEqual(townslot.SLOT_WAIT, d.verdict, claimant)
            self.assertIn("campaign owns the traveller Zug", d.reason)

    def test_urgency_and_a_reservation_do_not_cut_in(self):
        slot = townslot.Slot(releasable=economy)
        slot.reserve("bags", 0.0, "withheld")
        slot.yield_to_campaign("dungeon:ragefire on Zug")
        d = self.ask(slot, "bags", "3481", "", 10.0, urgent=True)
        self.assertEqual(townslot.SLOT_WAIT, d.verdict)

    def test_the_holder_does_not_refine_or_hold_either(self):
        slot = _held_by_clearance()
        slot.yield_to_campaign("dungeon:ragefire on Zug")
        d = self.ask(slot, "clearance", MAILBOX, MAILBOX, 60.0)
        self.assertEqual(townslot.SLOT_WAIT, d.verdict)

    def test_errands_resume_when_the_campaign_lets_go(self):
        slot = townslot.Slot(releasable=economy)
        slot.yield_to_campaign("dungeon:ragefire on Zug")
        slot.campaign_over()
        d = self.ask(slot, "clearance", MAILBOX, "", 0.0)
        self.assertEqual(townslot.SLOT_TAKE, d.verdict)


class WhatTheBridgeHandsBack(unittest.TestCase):
    def test_a_named_passes_aim(self):
        slot = _held_by_clearance()
        got = slot.campaign_release(
            leader="Zug", column=MAILBOX, now=1.0, ground=travel.is_ground_aim
        )
        self.assertEqual("clearance", got.claimant)

    def test_a_keyword_orphan_is_left_to_its_writer(self):
        """mod-overseer's town trip writes `vendor` too (wow-overseer#265):
        handed back every minute on wow-dev, the Horde head's trip restarted
        and the coordinator held the run behind each restart. So it is left
        alone for the whole orphan lease."""
        slot = townslot.Slot(releasable=economy)
        for now in (
            0.0,
            60.0,
            townslot.LEASE_SECONDS,
            townslot.ORPHAN_LEASE_SECONDS - 1.0,
        ):
            got = slot.campaign_release(
                leader="Zug", column="vendor", now=now, ground=travel.is_ground_aim
            )
            self.assertIsNone(got, now)

    def test_a_dead_keyword_orphan_is_handed_back_after_the_orphan_lease(self):
        """#1452: after a bridge restart the Horde leader carried `vendor`
        for six hours. The module gave up on the walk and left the column,
        and the bridge left the orphan to its writer, so every town pass
        waited behind it. Past the orphan lease it is handed back."""
        slot = townslot.Slot(releasable=economy)
        ask = dict(leader="Zug", column="vendor", ground=travel.is_ground_aim)
        self.assertIsNone(slot.campaign_release(now=0.0, **ask))
        got = slot.campaign_release(now=townslot.ORPHAN_LEASE_SECONDS, **ask)
        self.assertIsNotNone(got)
        self.assertEqual("vendor", got.aim)
        self.assertEqual("", got.claimant)

    def test_a_dead_keyword_orphan_is_handed_back_once_per_stand(self):
        """A release that did not take is not retried every minute; a writer
        that re-arms the aim starts a new stand with its own lease."""
        slot = townslot.Slot(releasable=economy)
        ask = dict(leader="Zug", ground=travel.is_ground_aim)
        slot.campaign_release(now=0.0, column="vendor", **ask)
        lease = townslot.ORPHAN_LEASE_SECONDS
        first = slot.campaign_release(now=lease, column="vendor", **ask)
        self.assertIsNotNone(first)
        slot.released_for_campaign(first, False)
        self.assertIsNone(
            slot.campaign_release(now=lease + 60.0, column="vendor", **ask)
        )
        # Released after all, then re-armed: a new stand, a new lease.
        slot.campaign_release(now=lease + 120.0, column="", **ask)
        self.assertIsNone(
            slot.campaign_release(now=lease + 180.0, column="vendor", **ask)
        )
        self.assertIsNone(
            slot.campaign_release(now=2 * lease + 100.0, column="vendor", **ask)
        )
        again = slot.campaign_release(now=2 * lease + 180.0, column="vendor", **ask)
        self.assertIsNotNone(again)

    def test_a_keyword_aim_a_bridge_pass_wrote_is_still_handed_back(self):
        slot = townslot.Slot(releasable=economy)
        taken = slot.want(
            claimant="economy",
            character="Zug",
            aim="vendor",
            leader="Zug",
            column="",
            retaskable=retaskable("vendor"),
            now=0.0,
        )
        slot.settle(taken, True, 0.0)
        got = slot.campaign_release(
            leader="Zug", column="vendor", now=1.0, ground=travel.is_ground_aim
        )
        self.assertEqual("economy", got.claimant)

    def test_a_ground_orphan_only_after_a_lease_and_only_once(self):
        """After a restart the mailbox aim is an orphan; the coordinator's
        staging aims are ground aims too, so one is given the lease first."""
        slot = townslot.Slot(releasable=economy)
        ask = dict(leader="Zug", column=MAILBOX, ground=travel.is_ground_aim)
        self.assertIsNone(slot.campaign_release(now=0.0, **ask))
        got = slot.campaign_release(now=townslot.LEASE_SECONDS, **ask)
        self.assertEqual(MAILBOX, got.aim)
        slot.released_for_campaign(got, True)
        # Re-armed by whoever owned it: not handed back a second time at the
        # lease. A new stand waits a full orphan lease (#2087); an aim the
        # module re-arms and then never reaches is not held for ever.
        self.assertIsNone(slot.campaign_release(now=5000.0, **ask))
        self.assertIsNone(
            slot.campaign_release(
                now=5000.0 + townslot.ORPHAN_LEASE_SECONDS - 1.0, **ask
            )
        )
        again = slot.campaign_release(now=5000.0 + townslot.ORPHAN_LEASE_SECONDS, **ask)
        self.assertEqual(MAILBOX, again.aim)

    def test_never_an_aim_the_economy_cannot_release(self):
        slot = townslot.Slot(releasable=economy)
        got = slot.campaign_release(
            leader="Zug",
            column=learnaim.TRAINER_ROLE,
            now=5000.0,
            ground=travel.is_ground_aim,
        )
        self.assertIsNone(got)


class AWalkThatCannotLand(unittest.TestCase):
    def ask(self, slot, now, distance):
        return slot.want(
            claimant="clearance",
            character="Zug",
            aim=MAILBOX,
            leader="Zug",
            column=MAILBOX,
            retaskable=retaskable(MAILBOX),
            now=now,
            distance=distance,
        )

    def test_the_live_walk_is_given_up_and_not_asked_for_again(self):
        """726 yards out at 05:13 and at 05:18: no ground was gained."""
        slot = _held_by_clearance()
        self.assertEqual(townslot.SLOT_HOLD, self.ask(slot, 0.0, 726.0).verdict)
        d = self.ask(slot, 300.0, 726.0)
        self.assertEqual(townslot.SLOT_GIVE_UP, d.verdict)
        self.assertFalse(d.granted)
        self.assertEqual(MAILBOX, d.release.aim)
        slot.gave_up(d, True, 300.0)
        self.assertIsNone(slot.holder)
        again = self.ask(slot, 600.0, 726.0)
        self.assertEqual(townslot.SLOT_WAIT, again.verdict)
        self.assertIn("gave up", again.reason)
        self.assertTrue(slot.spent("clearance", MAILBOX, 600.0))
        self.assertFalse(
            slot.spent("clearance", MAILBOX, 300.0 + townslot.SPENT_SECONDS)
        )

    def test_a_walk_that_closes_is_kept(self):
        slot = _held_by_clearance()
        for now, yards in ((0.0, 726.0), (300.0, 500.0), (600.0, 250.0)):
            self.assertEqual(townslot.SLOT_HOLD, self.ask(slot, now, yards).verdict)

    def test_an_arrived_leader_is_kept(self):
        slot = _held_by_clearance()
        for now in (0.0, 300.0, 900.0):
            self.assertEqual(townslot.SLOT_HOLD, self.ask(slot, now, 6.0).verdict)

    def test_a_pass_that_names_no_distance_holds_as_before(self):
        slot = _held_by_clearance()
        for now in (0.0, 300.0, 900.0):
            self.assertEqual(townslot.SLOT_HOLD, self.ask(slot, now, None).verdict)


# --- the bridge, with a fake world -------------------------------------------


class FakeWorld:
    """The Horde family at 05:32: run 1 active, the mailbox aim on Zug."""

    def __init__(self, *, column=MAILBOX, free=None, job="dungeon:ragefire"):
        self.column = {"Zug": column}
        self.free = dict(FREE if free is None else free)
        self.job = job
        # `bridge._staging_phase`: the staging phase on the leader's run
        # timeline, "" when the coordinator is not staging.
        self.phase = ""
        self.phase_reads = []
        self.releases = []
        self.learn_releases = []
        self.stop_releases = []
        self.learn_pending = False
        # `bridge._TOWN_FIRST_SINCE`: when the queue first held this family.
        self.town_first_since = {}
        self.writes = []
        # `bridge._ALONE_AIMS`: what an individual town pass last wrote.
        self.alone_aims = {}

    def pending(self):
        return {
            "Zug": [
                dict(keyword="ragefire", runs_wanted=50, status="active", id=1),
                dict(keyword="wailing", runs_wanted=50, status="queued", id=2),
            ]
        }

    def fams(self):
        return {
            "Zug": {
                "leader": dict(name="Zug", job=self.job, dungeon_runs_done=0),
                "names": list(NAMES),
            }
        }

    def current(self, name):
        return self.column.get(name, "")

    def write(self, errand):
        self.writes.append((errand.character, errand.travel_npc))
        if self.column.get(errand.character, "") not in retaskable(errand.travel_npc):
            return False
        self.column[errand.character] = errand.travel_npc
        return True

    def release(self, name, aim):
        self.releases.append((name, aim))
        if not economy(aim) or self.column.get(name) != aim:
            return False
        self.column[name] = ""
        return True

    def staging_phase(self, leader):
        self.phase_reads.append(leader)
        return self.phase

    def town_first_hold(self, names):
        """`_town_first_hold`: a campaign waits and nobody carries its job."""
        return bool(self.pending()) and not self.job.startswith("dungeon")

    def release_stop(self, name, aim):
        """`_release_weapon_training_aim`: a stop goes, unless a learn waits."""
        self.stop_releases.append((name, aim))
        if self.learn_pending or self.column.get(name) != aim:
            return False
        self.column[name] = ""
        return True

    def release_learn(self, name):
        self.learn_releases.append(name)
        if self.column.get(name) != learnaim.TRAINER_ROLE:
            return False
        self.column[name] = ""
        return True


def _bridge_self(world, clock, log, floor_release=None, bags=None):
    ns = _load(
        [
            "_campaign_bags",
            "_bag_hold_last_stuck",
            "_campaign_owns_travel",
            "_staging_campaign",
            "_held_in_town",
            "_hand_back_for_campaign",
            "_claim_town_slot",
            "_cohort_town_slot",
        ],
        {
            "bag_pressure": bag_pressure,
            "_town_first_hold": world.town_first_hold,
            "_TOWN_FIRST_SINCE": world.town_first_since,
            "_ALONE_AIMS": world.alone_aims,
            "_queue_stall_floor": lambda names: 0.0,
            "asyncio": types.SimpleNamespace(to_thread=_thread),
            "time": clock,
            "log": log,
            "townslot": townslot,
            "claims": claims,
            "travel": travel,
            "jobs": jobs,
            "learnaim": learnaim,
            "jev_activity": jev_activity,
            "guildjobs": guildjobs,
            "raidrun": raidrun,
            "campaignqueue": campaignqueue,
            "bonds": types.SimpleNamespace(head_of_family=lambda: "Grug"),
            "professions": types.SimpleNamespace(
                Errand=lambda character, travel_npc: types.SimpleNamespace(
                    character=character, travel_npc=travel_npc
                )
            ),
            "TOWN_SLOT_LEASE_SECONDS": townslot.LEASE_SECONDS,
            "GATHER_CLAIMANT": "gather",
            "FLIGHT_CLAIMANT": "flight",
            "LEVEL_CLAIMANT": "level",
            "ATTUNE_CLAIMANT": "attunement",
            "WEAPON_SKILL_CLAIMANT": "weapon master",
            "_is_weapon_training_route": lambda _aim: False,
            "_release_weapon_training_aim": world.release_stop,
            "TOWN_SLOT_GATHER_LEASE_SECONDS": townslot.GATHER_LEASE_SECONDS,
            "TOWN_SLOT_FLIGHT_LEASE_SECONDS": townslot.GATHER_LEASE_SECONDS,
            "GEAR_HOUSE_CLAIMANT": "gear house",
            "TOWN_SLOT_GEAR_HOUSE_LEASE_SECONDS": townslot.GATHER_LEASE_SECONDS,
            "CRAFT_SUPPLY_CLAIMANT": "craft_supply",
            "TOWN_SLOT_REAGENT_TRIP_LEASE_SECONDS": townslot.REAGENT_TRIP_LEASE_SECONDS,
            "_is_economy_aim": economy,
            "_retaskable_from": retaskable,
            "_cohort_of": lambda name: "Grug",
            "_cohort_leader": lambda key: "Zug",
            "_head_now": lambda: "Grug",
            "_current_travel_npc": world.current,
            "_write_trade_errand": world.write,
            "_release_trade_errand": world.release,
            "_release_learn_aim": world.release_learn,
            "_fetch_free_slots": lambda names: dict(world.free),
            "_staging_phase": world.staging_phase,
            "_BAG_HOLD": {},
            **({"_floor_release": floor_release} if floor_release else {}),
            **(bags or {}),
        },
    )
    claim_store = claims.Claims(
        lease=townslot.LEASE_SECONDS,
        releasable=economy,
        long_leases={
            "gather": townslot.GATHER_LEASE_SECONDS,
            "flight": townslot.GATHER_LEASE_SECONDS,
            "level": townslot.GATHER_LEASE_SECONDS,
            "attunement": townslot.GATHER_LEASE_SECONDS,
            "dungeon quests": townslot.GATHER_LEASE_SECONDS,
            "gear house": townslot.GATHER_LEASE_SECONDS,
        },
        firm_leases={
            "craft_supply": townslot.REAGENT_TRIP_LEASE_SECONDS,
        },
    )
    me = types.SimpleNamespace(
        _claims=claim_store,
        _town_slot=claim_store.slot_for(None),
    )
    for name in (
        "_campaign_owns_travel",
        "_staging_campaign",
        "_held_in_town",
        "_hand_back_for_campaign",
        "_claim_town_slot",
        "_cohort_town_slot",
    ):
        fn = ns[name]
        setattr(me, name, lambda *a, _fn=fn, **k: _fn(me, *a, **k))
    me.ns = ns
    return me


def _queue_pass(me, world):
    asyncio.run(me._campaign_owns_travel(world.pending(), world.fams()))


class AStaleTrainingStopOnTheLeader(unittest.TestCase):
    """#2087: the module's `trainer:1228` stood 17 hours behind the campaign."""

    STOP = "trainer:1228"

    def setUp(self):
        self.world = FakeWorld(column=self.STOP)
        self.clock, self.log = Clock(), _Log()
        self.me = _bridge_self(self.world, self.clock, self.log)

    def test_it_is_left_alone_inside_the_orphan_lease(self):
        for now in (0.0, 600.0, townslot.ORPHAN_LEASE_SECONDS - 1.0):
            self.clock.now = now
            _queue_pass(self.me, self.world)
        self.assertEqual(self.STOP, self.world.column["Zug"])
        self.assertEqual([], self.world.stop_releases)

    def test_it_is_handed_back_after_the_lease_and_the_line_says_how_long(self):
        self.clock.now = 0.0
        _queue_pass(self.me, self.world)
        self.clock.now = townslot.ORPHAN_LEASE_SECONDS
        _queue_pass(self.me, self.world)
        self.assertEqual("", self.world.column["Zug"], self.log.lines)
        self.assertEqual([("Zug", self.STOP)], self.world.stop_releases)
        self.assertEqual([], self.world.releases)
        line = [x for x in self.log.lines if "handed Zug" in x][0]
        self.assertIn("after it stood 1200s", line)
        self.assertIn("released=True", line)

    def test_a_pending_learn_keeps_it(self):
        self.world.learn_pending = True
        self.clock.now = 0.0
        _queue_pass(self.me, self.world)
        self.clock.now = townslot.ORPHAN_LEASE_SECONDS
        _queue_pass(self.me, self.world)
        self.assertEqual(self.STOP, self.world.column["Zug"])
        self.assertIn("released=False", " ".join(self.log.lines))

    def test_a_stop_rearmed_after_an_empty_read_gets_a_fresh_lease(self):
        lease = townslot.ORPHAN_LEASE_SECONDS
        self.world.learn_pending = True
        _queue_pass(self.me, self.world)
        self.clock.now = lease
        _queue_pass(self.me, self.world)
        self.assertEqual(self.STOP, self.world.column["Zug"])
        self.assertEqual([("Zug", self.STOP)], self.world.stop_releases)

        self.world.column["Zug"] = ""
        self.clock.now = lease + 60.0
        _queue_pass(self.me, self.world)

        rearmed = lease + 120.0
        self.world.learn_pending = False
        self.world.column["Zug"] = self.STOP
        self.clock.now = rearmed
        _queue_pass(self.me, self.world)
        self.clock.now = rearmed + lease - 1.0
        _queue_pass(self.me, self.world)
        self.assertEqual(self.STOP, self.world.column["Zug"])
        self.assertEqual([("Zug", self.STOP)], self.world.stop_releases)

        self.clock.now = rearmed + lease
        _queue_pass(self.me, self.world)
        self.assertEqual("", self.world.column["Zug"])
        self.assertEqual([("Zug", self.STOP)] * 2, self.world.stop_releases)

    def test_the_campaigns_own_ground_aim_is_not_taken_early(self):
        world = FakeWorld(column="at:209:1190.3,840.6,8.9")
        me = _bridge_self(world, self.clock, self.log)
        self.clock.now = 0.0
        _queue_pass(me, world)
        self.clock.now = townslot.LEASE_SECONDS - 1.0
        _queue_pass(me, world)
        self.assertEqual("at:209:1190.3,840.6,8.9", world.column["Zug"])
        self.assertEqual([], world.stop_releases)


class TheLiveSequence(unittest.TestCase):
    def setUp(self):
        self.world = FakeWorld(column="")
        self.clock, self.log = Clock(), _Log()
        self.me = _bridge_self(self.world, self.clock, self.log)

    def clearance(self, distance=726.0):
        return asyncio.run(
            self.me._claim_town_slot(
                "clearance", "Zug", MAILBOX, cohort="Zug", distance=distance
            )
        )

    def test_the_mailbox_aim_is_handed_back_and_not_taken_again(self):
        # 05:13:19 - clearance takes Zug for the mailbox.
        self.assertTrue(self.clearance())
        self.assertEqual(MAILBOX, self.world.column["Zug"])
        # The queue pass: run 1 is active on Zug and nobody is withheld.
        self.clock.now = 60.0
        _queue_pass(self.me, self.world)
        self.assertEqual("", self.world.column["Zug"], self.log.lines)
        self.assertIn(("Zug", MAILBOX), self.world.releases)
        # 05:18 - clearance asks again and waits for the campaign.
        self.clock.now = 300.0
        self.assertFalse(self.clearance())
        self.assertEqual("", self.world.column["Zug"])
        self.assertEqual([("Zug", MAILBOX)], self.world.writes)

    def test_other_passes_wait_too(self):
        _queue_pass(self.me, self.world)
        for claimant, aim in (("bags", "3481"), ("economy", "vendor")):
            took = asyncio.run(
                self.me._claim_town_slot(claimant, "Zug", aim, cohort="Zug")
            )
            self.assertFalse(took, claimant)
        self.assertEqual([], self.world.writes)

    def test_a_trainer_walk_is_handed_back_and_the_learn_stays(self):
        self.world.column["Zug"] = learnaim.TRAINER_ROLE
        _queue_pass(self.me, self.world)
        self.assertEqual(["Zug"], self.world.learn_releases)
        self.assertEqual("", self.world.column["Zug"])

    def test_a_withheld_campaign_keeps_its_town_errands(self):
        self.world.free = dict(FULL)
        self.assertTrue(self.clearance())
        _queue_pass(self.me, self.world)
        self.assertEqual(MAILBOX, self.world.column["Zug"])
        self.assertEqual("", self.me._cohort_town_slot("Zug").campaign)

    def test_the_errands_resume_when_the_campaign_lets_go(self):
        _queue_pass(self.me, self.world)
        self.assertTrue(self.me._cohort_town_slot("Zug").campaign)
        self.world.job = "quest"
        self.clock.now = 60.0
        _queue_pass(self.me, self.world)
        self.assertEqual("", self.me._cohort_town_slot("Zug").campaign)
        self.assertTrue(self.clearance())

    def test_an_emptied_queue_lets_go_too(self):
        _queue_pass(self.me, self.world)
        asyncio.run(self.me._campaign_owns_travel({}, self.world.fams()))
        self.assertEqual("", self.me._cohort_town_slot("Zug").campaign)

    def test_a_head_on_its_class_quest_trip_keeps_its_traveller(self):
        # 4431: the family of a trip is not in the queue's pass, so its slot was
        # free and the guild bank sent the head to a vault in the middle of it.
        self.me.ns["TRIP_OWNS"] = "a class quest trip"
        self.me.ns["_heads_on_trip"] = lambda: {"Zug": "Zug"}
        self.assertTrue(self.clearance())
        self.assertEqual(MAILBOX, self.world.column["Zug"])
        self.clock.now = townslot.LEASE_SECONDS + 1.0
        for _ in range(2):
            asyncio.run(self.me._campaign_owns_travel({}, {}))
            self.assertEqual("", self.world.column["Zug"], self.log.lines)
            self.assertFalse(self.clearance())
        self.me.ns["_heads_on_trip"] = dict
        self.clock.now += 900.0  # one ground point rests as long before it is taken
        asyncio.run(self.me._campaign_owns_travel({}, {}))
        self.assertTrue(self.clearance())

    def test_an_individual_walk_goes_at_the_next_pass_however_often(self):
        # #4500: the mail pass aimed the leader past the slot, in the second the
        # queue sent the family in, and the run waited six minutes for it.
        for now in (0.0, 80.0):
            for aim in (MAILBOX, "banker"):
                self.clock.now = now
                self.world.column["Zug"] = self.world.alone_aims["Zug"] = aim
                _queue_pass(self.me, self.world)
                self.assertEqual("", self.world.column["Zug"], (now, aim))

    def test_an_aim_written_during_the_hand_back_goes_at_the_next_pass(self):
        # The mail pass writes again between the release and its answer.
        again = "at:1:5.0,6.0,7.0"
        self.world.column["Zug"] = self.world.alone_aims["Zug"] = MAILBOX
        release = self.world.release

        def release_then_written(name, aim):
            done = release(name, aim)
            self.world.column[name] = self.world.alone_aims[name] = again
            return done

        self.me.ns["_release_trade_errand"] = release_then_written
        _queue_pass(self.me, self.world)
        self.assertEqual(again, self.world.column["Zug"])
        self.me.ns["_release_trade_errand"] = release
        _queue_pass(self.me, self.world)
        self.assertEqual("", self.world.column["Zug"])

    def test_the_coordinators_walk_after_it_is_left_alone(self):
        staging = "at:209:1190.3,840.6,8.9"
        self.world.alone_aims["Zug"] = MAILBOX
        self.world.column["Zug"] = staging
        _queue_pass(self.me, self.world)
        self.assertEqual(staging, self.world.column["Zug"])
        self.assertEqual([], self.world.releases)

    def test_after_a_restart_the_orphan_goes_once_its_lease_is_up(self):
        self.world.column["Zug"] = MAILBOX
        _queue_pass(self.me, self.world)
        self.assertEqual(MAILBOX, self.world.column["Zug"])
        self.clock.now = townslot.LEASE_SECONDS
        _queue_pass(self.me, self.world)
        self.assertEqual("", self.world.column["Zug"])

    def test_without_the_campaign_the_unreachable_mailbox_is_given_up(self):
        self.world.job = "quest"
        self.assertTrue(self.clearance(726.0))
        self.clock.now = 300.0
        self.assertTrue(self.clearance(726.0))
        self.clock.now = 600.0
        self.assertFalse(self.clearance(726.0))
        self.assertEqual("", self.world.column["Zug"])
        self.clock.now = 900.0
        self.assertFalse(self.clearance(726.0))
        self.assertEqual("", self.world.column["Zug"])


class AStagingLeaderThroughABagWithhold(unittest.TestCase):
    """#1104: a bag withhold mid-staging no longer hands the leader to town.

    Measured on the dev realm 2026-10-16 to 10-17: Grug's family ran Scarlet
    Monastery 4, then 5, times running and every one closed staging_failed,
    "GATHERING held for more than 12 minutes and never opened - Grug (10857y
    out ...), and its staging errand had ended and been taken back 2 times,
    so it was not walking for some of this". The module restarts that clock
    on every 100 yards gained, so 12 minutes is a leader who stopped walking;
    nothing inside the run takes a staging aim back, and the bridge handed
    the leader's travel column to its town passes the moment a member fell
    to the bag floor, with the run already staging.
    """

    def setUp(self):
        self.world = FakeWorld(column="")
        self.clock, self.log = Clock(), _Log()
        self.me = _bridge_self(self.world, self.clock, self.log)
        _queue_pass(self.me, self.world)
        self.assertTrue(self.me._cohort_town_slot("Zug").campaign)

    def clearance(self):
        return asyncio.run(
            self.me._claim_town_slot(
                "clearance", "Zug", MAILBOX, cohort="Zug", distance=726.0
            )
        )

    def test_a_member_at_the_floor_mid_gathering_leaves_the_leader_walking(self):
        self.world.free = dict(FULL)
        self.world.phase = "GATHERING"
        self.clock.now = 60.0
        _queue_pass(self.me, self.world)
        slot = self.me._cohort_town_slot("Zug")
        self.assertIn("GATHERING", slot.campaign)
        self.assertFalse(self.clearance())
        self.assertEqual("", self.world.column["Zug"])
        said = "\n".join(self.log.lines)
        self.assertIn("staging in GATHERING through a bag withhold", said)

    def test_the_town_errands_come_back_once_the_attempt_ends(self):
        self.world.free = dict(FULL)
        self.world.phase = "GATHERING"
        _queue_pass(self.me, self.world)
        self.world.phase = ""
        self.clock.now = 60.0
        _queue_pass(self.me, self.world)
        self.assertEqual("", self.me._cohort_town_slot("Zug").campaign)
        self.assertTrue(self.clearance())

    def test_room_enough_reads_no_timeline(self):
        self.clock.now = 60.0
        _queue_pass(self.me, self.world)
        self.assertEqual([], self.world.phase_reads)


class TheStagingPhaseRead(unittest.TestCase):
    def phase(self, cursor):
        ns = _constants("_STAGING_PHASE_SQL", "STAGING_PHASE_FRESH_SECONDS")
        ns.update(
            townslot=townslot,
            pymysql=types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=RuntimeError)
            ),
            _connect=lambda: _Conn(cursor),
        )
        _load(["_staging_phase"], ns)
        return ns["_staging_phase"]("Grug")

    def test_the_newest_phase_row_of_the_leader_is_read(self):
        cursor = _Cursor([dict(phase="GATHERING")])
        self.assertEqual("GATHERING", self.phase(cursor))
        sql, params = cursor.calls[0]
        self.assertIn("leader_name = %s", sql)
        self.assertIn("kind = 'phase'", sql)
        self.assertIn("ORDER BY id DESC", sql)
        self.assertEqual("Grug", params[0])

    def test_a_phase_outside_staging_is_not_staging(self):
        for phase in ("IDLE", "CLEARING", "RECOVERING"):
            self.assertEqual("", self.phase(_Cursor([dict(phase=phase)])))

    def test_a_raid_at_the_door_is_staging(self):
        # mod-overseer's RaidRunOwnsTheParty: ASSEMBLE and ENTER own the party.
        # RESTAGE is the rest between two walks to the same door.
        for phase in ("ASSEMBLE", "RESTAGE", "ENTER"):
            self.assertEqual(phase, self.phase(_Cursor([dict(phase=phase)])))

    def test_a_raid_still_forming_or_already_inside_is_not_staging(self):
        for phase in ("FORM", "HOLD", "CLEAR"):
            self.assertEqual("", self.phase(_Cursor([dict(phase=phase)])))

    def test_no_recent_row_is_not_staging(self):
        self.assertEqual("", self.phase(_Cursor([])))

    def test_a_world_without_the_timeline_is_not_staging(self):
        class Missing(_Cursor):
            def execute(self, sql, params=()):
                raise RuntimeError(1146, "no such table")

        self.assertEqual("", self.phase(Missing()))


# The Horde family on 2026-09-24 at 03:55 UTC: Ragefire held "town first", the
# Jev sell interlude on (job=quest), and a trainer walk on the leader.
# (Free slots 4 to 6 then; the hold waits for 4 now, #2116, so the same family
# is held while its members stand at 2 and 3.)
TOWN_FIRST = {"Oz": 2, "Uzza": 3, "Zork": 2, "Zrog": 3, "Zug": 2}


class ACampaignHeldInTownSells(unittest.TestCase):
    """#297: the trainer walk yields to the town trip the hold asks for."""

    def setUp(self):
        self.world = FakeWorld(
            column=learnaim.TRAINER_ROLE, free=TOWN_FIRST, job="quest"
        )
        self.clock, self.log = Clock(), _Log()
        self.me = _bridge_self(self.world, self.clock, self.log)

    def economy(self):
        return asyncio.run(
            self.me._claim_town_slot(
                "economy", "Zug", "vendor", urgent=True, cohort="Zug"
            )
        )

    def test_the_trainer_walk_is_handed_back_and_the_vendor_trip_taken(self):
        # Before the queue pass the economy waits behind the trainer walk,
        # exactly as the live log said it did every cycle.
        self.assertFalse(self.economy())
        self.assertIn(
            "not an errand the economy may hand back", "\n".join(self.log.lines)
        )
        _queue_pass(self.me, self.world)
        self.assertEqual(["Zug"], self.world.learn_releases)
        self.assertTrue(self.me._cohort_town_slot("Zug").town_first)
        self.assertEqual("", self.me._cohort_town_slot("Zug").campaign)
        self.assertTrue(self.economy())
        self.assertEqual("vendor", self.world.column["Zug"])

    def test_the_learn_trips_wait_while_the_hold_lasts(self):
        _queue_pass(self.me, self.world)
        self.assertTrue(self.me._cohort_town_slot("Zug").learn_waits)

    def test_room_enough_lets_the_learn_trips_go_again(self):
        _queue_pass(self.me, self.world)
        self.world.free = dict(FREE)
        self.clock.now = 60.0
        _queue_pass(self.me, self.world)
        slot = self.me._cohort_town_slot("Zug")
        self.assertEqual("", slot.town_first)
        self.assertEqual("", slot.learn_waits)

    def test_the_hold_ends_at_the_campaigns_resume_ceiling(self):
        """Past the ceiling the queue sends the run in whoever is short, so
        the learn trips must not wait on after it."""
        self.world.town_first_since[tuple(sorted(NAMES))] = 0.0
        self.clock.now = bag_pressure.CAMPAIGN_RESUME_CEILING_SECONDS - 60.0
        _queue_pass(self.me, self.world)
        self.assertTrue(self.me._cohort_town_slot("Zug").town_first)
        self.clock.now = bag_pressure.CAMPAIGN_RESUME_CEILING_SECONDS
        _queue_pass(self.me, self.world)
        self.assertEqual("", self.me._cohort_town_slot("Zug").town_first)

    def test_a_family_with_room_keeps_its_trainer_walk(self):
        self.world.free = dict(FREE)
        _queue_pass(self.me, self.world)
        self.assertEqual([], self.world.learn_releases)
        self.assertEqual(learnaim.TRAINER_ROLE, self.world.column["Zug"])

    def test_a_staging_campaign_is_not_a_town_hold(self):
        self.world.job = "dungeon:ragefire"
        self.world.free = dict(FREE)
        _queue_pass(self.me, self.world)
        slot = self.me._cohort_town_slot("Zug")
        self.assertEqual("", slot.town_first)
        self.assertTrue(slot.campaign)


class ClearancePicksAnotherMailbox(unittest.TestCase):
    def test_a_spent_mailbox_is_skipped(self):
        crossroads = dict(map_id=1, x=-443.7, y=-2649.1, z=95.8, d2=726.0**2)
        other = dict(map_id=1, x=-400.0, y=-2600.0, z=92.0, d2=800.0**2)
        slot = townslot.Slot(releasable=economy)
        slot._spent[("clearance", MAILBOX)] = 0.0
        claims = []
        me = types.SimpleNamespace(_cohort_town_slot=lambda cohort=None: slot)

        async def claim(claimant, leader, aim, **kw):
            claims.append((aim, kw.get("distance")))
            return True

        me._claim_town_slot = claim

        def nearest(name, skip=None):
            return next((r for r in (crossroads, other) if not skip(r)), None)

        ns = _load(
            ["_walk_to_post", "_spawn_yards"],
            {
                "asyncio": types.SimpleNamespace(to_thread=_thread),
                "time": Clock(10.0),
                "log": _Log(),
                "travel": travel,
                "_fetch_positions": lambda names: {"Zug": dict(map_id=1)},
                "_holders_at_mailbox": lambda names, positions: set(),
                "_nearest_mailbox": nearest,
            },
        )
        asyncio.run(ns["_walk_to_post"](me, {"Zork"}, "Zug", "Zug"))
        self.assertEqual(1, len(claims))
        aim, yards = claims[0]
        self.assertNotEqual(MAILBOX, aim)
        self.assertAlmostEqual(800.0, yards)


class TheLearnTripsWait(unittest.TestCase):
    def run_pass(self, campaign, town_first=False, leads="Zug"):
        slot = townslot.Slot(releasable=economy)
        if campaign:
            slot.yield_to_campaign("dungeon:ragefire on " + leads)
        if town_first:
            slot.hold_for_town("bag room for Oz, Zork, Zug")
        ran, marked = [], []
        rows = [
            learnaim.Row(character="Zug", learn_skill=186, leads=leads == "Zug"),
            learnaim.Row(character="Oz", learn_skill=171, wanted=(164,)),
            learnaim.Row(character="Uzza", leads=leads == "Uzza"),
        ]
        me = types.SimpleNamespace(
            _cohort_town_slot=lambda key=None: slot, _family_lead_since={}
        )
        tradechoice = types.SimpleNamespace(
            learn_rows=lambda roster, trades, declared, ranks=None: rows,
            next_lead=lambda rows, **kw: "Zug",
            borrow_clock=lambda since, rows, lead, key, now: {},
            expired=lambda since, now, limit: set(),
            led_by=lambda rows, lead: rows,
            campaign_lead=real_tradechoice.campaign_lead,
        )
        ns = _load(
            ["_family_learn_aims"],
            {
                "asyncio": types.SimpleNamespace(to_thread=_thread),
                "time": Clock(0.0),
                "log": _Log(),
                "dataclasses": dataclasses,
                "learnaim": learnaim,
                "tradechoice": tradechoice,
                "ERRAND_LEAD_HOURS": 1,
                "_mark_party_leader": marked.append,
                "_run_learn_aim_plan": lambda stmts: ran.extend(stmts) or len(stmts),
            },
        )
        cohort = townslot.Cohort(key="Zug", leader="Zug", names=tuple(NAMES))
        asyncio.run(
            ns["_family_learn_aims"](me, cohort, {"roster": [], "trades": []}, {})
        )
        return ran, marked

    def test_no_trainer_walk_while_the_campaign_stages(self):
        ran, marked = self.run_pass(campaign=True)
        self.assertEqual([], marked)
        self.assertFalse(any("travel_npc" in sql for sql, _ in ran), ran)
        # The finished learn is still cleared.
        self.assertTrue(any("learn_skill = 0" in sql for sql, _ in ran), ran)

    def test_a_borrowed_lead_goes_back_to_the_head_when_the_campaign_stages(self):
        # Measured 2026-09-25: a trainee borrowed the lead for a learn errand,
        # the Ragefire campaign armed, and the trainee led every run after.
        ran, marked = self.run_pass(campaign=True, leads="Uzza")
        self.assertEqual(["Zug"], marked)
        self.assertFalse(any("travel_npc" in sql for sql, _ in ran), ran)

    def test_a_town_hold_leaves_a_borrowed_lead_alone(self):
        ran, marked = self.run_pass(campaign=False, town_first=True, leads="Uzza")
        self.assertEqual([], marked)

    def test_no_trainer_walk_while_the_campaign_waits_in_town(self):
        ran, marked = self.run_pass(campaign=False, town_first=True)
        self.assertEqual([], marked)
        self.assertFalse(any("travel_npc" in sql for sql, _ in ran), ran)

    def test_the_trainer_walk_is_aimed_once_it_lets_go(self):
        ran, _ = self.run_pass(campaign=False)
        self.assertTrue(any("travel_npc" in sql for sql, _ in ran), ran)


class TheWiring(unittest.TestCase):
    def test_the_queue_pass_runs_it_before_any_early_return(self):
        body = ast.get_source_segment(BRIDGE, _function("_campaign_queue_once"))
        self.assertLess(
            body.index("self._campaign_owns_travel(pending, fams)"),
            body.index("if not pending:"),
        )

    def test_the_sell_rows_follow_the_vendor_aim(self):
        body = ast.get_source_segment(BRIDGE, _function("_vendor_once"))
        self.assertIn("_queue_vendor_sales(", body)
        self.assertIn("candidates, leader, aimed, mode, attempts", body)
        queue = ast.get_source_segment(BRIDGE, _function("_queue_vendor_sales"))
        self.assertIn("leader_walking=aimed", queue)

    def test_the_own_familys_learn_writers_are_gated(self):
        for name in ("_reconcile_learn_aims", "_send_trade_errand"):
            body = ast.get_source_segment(BRIDGE, _function(name))
            self.assertIn("self._town_slot.learn_waits", body, name)


class _Cursor:
    def __init__(self, rows=(), rowcount=0):
        self.rows = list(rows)
        self.rowcount = rowcount
        self.calls = []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Conn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _constants(*names):
    out = {}
    for node in _bridge_tree().body:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in names
        ):
            exec(compile(ast.Module(body=[node], type_ignores=[]), "b", "exec"), out)  # noqa: S102
    return out


class TheReads(unittest.TestCase):
    def mailbox(self, cursor, skip):
        ns = _constants("_MAILBOX_SQL", "_MAILBOXES_SQL")
        ns.update(
            travel=travel,
            pymysql=types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=RuntimeError)
            ),
            log=_Log(),
            _connect=lambda: _Conn(cursor),
        )
        _load(["_nearest_mailbox", "_mailbox_in_hostile_town"], ns)
        return ns["_nearest_mailbox"]("Zug", skip)

    def test_without_a_skip_the_nearest_is_read_as_before(self):
        # The nearest few are read either way, so a box in a town of the
        # other side can be passed over (#3829); without a race nothing is.
        cursor = _Cursor([dict(x=1.0), dict(x=2.0)])
        self.assertEqual(dict(x=1.0), self.mailbox(cursor, None))
        self.assertIn("LIMIT 8", cursor.calls[0][0])

    def test_a_skip_reads_further_and_passes_over(self):
        cursor = _Cursor([dict(x=1.0), dict(x=2.0)])
        got = self.mailbox(cursor, lambda row: row["x"] == 1.0)
        self.assertEqual(dict(x=2.0), got)
        self.assertIn("LIMIT 8", cursor.calls[0][0])

    def test_every_mailbox_skipped_is_none(self):
        self.assertIsNone(self.mailbox(_Cursor([dict(x=1.0)]), lambda row: True))

    def test_the_trainer_hand_back_leaves_the_learn(self):
        cursor = _Cursor(rowcount=1)
        ns = {"learnaim": learnaim, "_connect": lambda: _Conn(cursor)}
        _load(["_release_learn_aim"], ns)
        self.assertTrue(ns["_release_learn_aim"]("Zug"))
        sql, params = cursor.calls[0]
        self.assertIn("SET travel_npc = ''", sql)
        self.assertNotIn("learn_skill", sql)
        self.assertEqual(("Zug", learnaim.TRAINER_ROLE), params)


class AFamilyTheBagFloorReleasedIsNotWithheld(unittest.TestCase):
    """#1261: the run proceeds past a member no vendor can clear, so the
    campaign keeps the leader's column for the door walk."""

    AT_THE_FLOOR = {"Oz": 4, "Uzza": 2, "Zork": 7, "Zrog": 0, "Zug": 0}
    RELEASED = ("Uzza", "Zrog", "Zug")

    def owns(self, floor_release, phase="", keyword="ubrs", job="raid:ubrs"):
        world = FakeWorld(
            column="at:209:1190.3,840.6,8.9",
            free=self.AT_THE_FLOOR,
            job=job,
        )
        world.phase = TheStagingPhaseRead().phase(_Cursor([dict(phase=phase)]))
        world.pending = lambda: {
            "Zug": [dict(keyword=keyword, runs_wanted=1, status="active", id=1)]
        }
        me = _bridge_self(world, Clock(), _Log(), floor_release)
        _queue_pass(me, world)
        return me._cohort_town_slot("Zug").campaign

    def release(self, names, free):
        return {n: v for n, v in free.items() if n not in self.RELEASED}

    def test_released_members_do_not_hand_the_column_to_the_town_passes(self):
        self.assertIn("raid:ubrs", self.owns(self.release))

    def test_a_family_nobody_released_is_still_withheld(self):
        self.assertEqual(
            "",
            self.owns(lambda names, free: free, keyword="sm", job="dungeon:sm"),
        )

    def test_full_bags_do_not_take_the_head_off_a_raid_at_the_door(self):
        # Read live 2026-12-21, Upper Spire order 343: in ASSEMBLE the raid head
        # carried town aims in Stormwind, and he missed the staging deadline
        # three times (#3734).
        owns = self.owns(lambda names, free: free, phase="ASSEMBLE")
        self.assertIn("raid:ubrs, staging in ASSEMBLE", owns)


class AFamilySentInWithoutAMemberKeepsItsLeader(unittest.TestCase):
    """#4500: the gate that sends the family in leaves out a member of a stuck
    hold no vendor can relieve, even when the bank plan could take something
    from it. The claim on the leader has to read the same bags the same way,
    or the leader goes on town errands and no run is staged."""

    # Zork alone is at the floor, which is 3 free slots or fewer.
    FREE = {"Oz": 12, "Uzza": 9, "Zork": 0, "Zrog": 8, "Zug": 10}

    def owns(self, *, sellable, released):
        world = FakeWorld(column="", free=self.FREE)
        moves = [types.SimpleNamespace(character="Zork", verb="deposit")]
        bags = _load(
            ["_at_floor", "_floor_release", "_vendor_cannot_relieve"],
            {
                "bag_pressure": bag_pressure,
                "bank": types.SimpleNamespace(DEPOSIT="deposit"),
                "time": Clock(),
                "log": _Log(),
                "_VENDOR_SELLABLE": sellable,
                "_VISITS_UNCHANGED": {},
                "_plan_bank": lambda names: types.SimpleNamespace(
                    moves=moves, guild=[]
                ),
            },
        )
        hold = bag_pressure.BagHoldProgress(
            best=(("Zork", 0),), since=0.0, seen=0.0, released=released
        )
        me = _bridge_self(
            world,
            Clock(),
            _Log(),
            bags={
                "_BAG_HOLD": {tuple(NAMES): hold},
                "_floor_release": bags["_floor_release"],
                "_vendor_cannot_relieve": bags["_vendor_cannot_relieve"],
            },
        )
        _queue_pass(me, world)
        return me._cohort_town_slot("Zug").campaign

    def test_a_stuck_hold_with_nothing_to_sell_leaves_the_leader_to_the_run(self):
        self.assertIn(
            "dungeon:ragefire", self.owns(sellable={"Zork": 0}, released=True)
        )

    def test_a_hold_still_making_room_keeps_the_bank_visit(self):
        """Not stuck yet: the bank can still take a stack, so town goes first."""
        self.assertEqual("", self.owns(sellable={"Zork": 0}, released=False))

    def test_a_member_with_a_stack_to_sell_keeps_the_town_errands(self):
        self.assertEqual("", self.owns(sellable={"Zork": 2}, released=True))

    def test_a_member_nobody_counted_keeps_the_town_errands(self):
        self.assertEqual("", self.owns(sellable={}, released=True))


class ARaidAtItsDoorKeepsItsHead(unittest.TestCase):
    """The Upper Spire order of 2026-12-22 on the dev realm (#3734): ASSEMBLE
    from 19:20:10, RESTAGE from 20:07:58, and the head's bags full."""

    DOOR = "at:0:-7524.7,-1228.4,287.2"
    MAIL = "at:0:-9248.4,-2144.2,63.9"

    def setUp(self):
        self.world = FakeWorld(column=self.DOOR, job="raid:ubrs")
        self.world.pending = lambda: {
            "Zug": [dict(keyword="ubrs", runs_wanted=1, status="active", id=1)]
        }
        self.clock, self.log = Clock(), _Log()
        self.me = _bridge_self(self.world, self.clock, self.log)
        _load(["_raid_door_walk"], self.me.ns)
        self.at("ASSEMBLE")

    def at(self, phase):
        self.world.phase = TheStagingPhaseRead().phase(_Cursor([dict(phase=phase)]))

    def passes(self, *times):
        for self.clock.now in times:
            _queue_pass(self.me, self.world)

    def mail(self):
        return asyncio.run(
            self.me._claim_town_slot(
                "mail", "Zug", self.MAIL, cohort="Zug", distance=1953.0
            )
        )

    def test_the_door_aim_is_not_handed_back_while_the_raid_assembles(self):
        # 19:32:13: "handed Grug's 'at:0:-7524.7,-1228.4,287.2' (an unknown
        # writer) back so the campaign can stage".
        self.passes(0.0, townslot.LEASE_SECONDS, townslot.ORPHAN_LEASE_SECONDS * 2)
        self.assertEqual(self.DOOR, self.world.column["Zug"], self.log.lines)
        self.assertEqual([], self.world.releases)

    def test_full_bags_do_not_end_the_campaigns_claim(self):
        # 19:59:09: "the campaign no longer owns raid:ubrs on Grug".
        self.passes(0.0)
        self.world.free = dict(FULL)
        self.passes(60.0)
        self.assertNotIn("no longer owns", " ".join(self.log.lines))
        self.assertFalse(self.mail())

    def test_mail_waits_while_the_raid_rests_between_two_walks(self):
        # 20:08:25: mail took the head 27 seconds into RESTAGE.
        self.world.free = dict(FULL)
        self.at("RESTAGE")
        for column in (self.DOOR, ""):
            with self.subTest(column=column):
                self.world.column["Zug"] = column
                self.passes(self.clock.now + 60.0)
                self.assertFalse(self.mail())
                self.assertEqual(column, self.world.column["Zug"])

    def test_a_town_aim_left_on_the_head_is_still_handed_back(self):
        self.world.column["Zug"] = self.MAIL
        self.passes(0.0, townslot.LEASE_SECONDS)
        self.assertEqual("", self.world.column["Zug"], self.log.lines)

    def test_a_door_aim_outlives_no_raid(self):
        # Nobody assembles any more, so the aim is a dead one like any other.
        self.world.phase = ""
        self.passes(0.0, townslot.LEASE_SECONDS)
        self.assertEqual("", self.world.column["Zug"], self.log.lines)


class TheRaidersBehindTheHeadKeepTheirDoorAim(unittest.TestCase):
    """The economy pass took the raid's door aim off the head's own family
    (#3734), read on the dev realm on 2026-12-22 at 20:41:57, 21:12:18,
    21:27:27 and 21:34:32: "released stale ground aim
    at:0:-7524.7,-1228.4,287.2 from non-leader Bork"."""

    DOOR = ARaidAtItsDoorKeepsItsHead.DOOR
    MAIL = ARaidAtItsDoorKeepsItsHead.MAIL

    def sweep(self, phase, age=townslot.STALE_AIM_SECONDS, seen=None, **aims):
        """The aims left after one sweep of Grug's family, and the phase reads.

        The members' aims have stood for `age` seconds; `seen` replaces what the
        sweep before this one read."""
        world, reads = dict(Grug=self.DOOR, **aims), []
        clock = types.SimpleNamespace(monotonic=lambda: 0.0)

        def release(name, aim):
            if world.get(name) != aim:
                return False
            world[name] = ""
            return True

        def staging_phase(leader):
            reads.append(leader)
            return phase if leader == "Grug" else ""

        async def no_deadly_aims(names):
            return 0

        ns = _load(
            ["_release_stranded_ground_errands", "_raid_door_walk"],
            {
                "asyncio": types.SimpleNamespace(to_thread=_thread),
                "log": _Log(),
                "travel": travel,
                "townslot": townslot,
                "guildjobs": guildjobs,
                "raidrun": raidrun,
                "_standing_travel_aims": lambda: dict(world),
                "_is_economy_aim": economy,
                "_release_trade_errand": release,
                "time": clock,
                "_staging_phase": staging_phase,
            },
        )
        stood = -age
        me = types.SimpleNamespace(
            _claims=claims.Claims(lease=townslot.LEASE_SECONDS, releasable=economy),
            _release_deadly_standing_aims=no_deadly_aims,
            _stranded_aims_seen={
                "Grug": {n: (aim, stood) for n, aim in (seen or world).items()}
            },
        )
        asyncio.run(ns["_release_stranded_ground_errands"](me, list(world), "Grug"))
        self.seen = me._stranded_aims_seen["Grug"]
        return world, reads

    def test_the_aim_that_walks_a_straggler_back_is_kept(self):
        """#4736: the module wrote it a moment ago, or has moved it since."""
        young = townslot.STALE_AIM_SECONDS - 1
        left, _reads = self.sweep("", age=young, Bork=self.MAIL)
        self.assertEqual(self.MAIL, left["Bork"])
        left, _reads = self.sweep("", seen={"Bork": self.DOOR}, Bork=self.MAIL)
        self.assertEqual((self.MAIL, 0.0), (left["Bork"], self.seen["Bork"][1]))
        left, _reads = self.sweep("", seen={"Ugga": self.MAIL}, Bork=self.MAIL)
        self.assertEqual((self.MAIL, ["Bork"]), (left["Bork"], list(self.seen)))
        left, _reads = self.sweep("", Bork=self.MAIL)
        self.assertEqual("", left["Bork"])

    def test_the_door_aims_stay_while_the_raid_is_at_its_door(self):
        for phase in ("ASSEMBLE", "RESTAGE", "ENTER"):
            with self.subTest(phase=phase):
                left, reads = self.sweep(phase, Bork=self.DOOR, Og=self.DOOR)
                self.assertEqual([self.DOOR] * 2, [left["Bork"], left["Og"]])
                self.assertEqual(["Grug"], reads)

    def test_a_town_aim_on_a_raider_is_still_released(self):
        left, _reads = self.sweep("ASSEMBLE", Bork=self.DOOR, Ugga=self.MAIL)
        self.assertEqual([self.DOOR, ""], [left["Bork"], left["Ugga"]])

    def test_a_door_aim_with_no_raid_is_released(self):
        left, _reads = self.sweep("", Bork=self.DOOR)
        self.assertEqual("", left["Bork"])

    def test_no_phase_is_read_for_an_ordinary_town_aim(self):
        _left, reads = self.sweep("ASSEMBLE", Ugga=self.MAIL)
        self.assertEqual([], reads)


class ARaidOrderReleasesLeftOverMemberEconomyAims(unittest.TestCase):
    """#2571: a standing raid order releases left-over economy aims on every
    family member so the module can write the raid door's aim onto them."""

    DOOR = "at:0:-7521.4,-1227.6,287.2"
    MAIL = "at:0:-6687.0,-2187.0,244.0"

    def _run_raid(self, columns, *, alone=None, keyword="ubrs", job="raid:ubrs"):
        world = FakeWorld(column=columns.get("Zug", ""), job=job)
        world.column.update(columns)
        if alone:
            world.alone_aims.update(alone)
        clock = Clock()
        log = _Log()
        me = _bridge_self(world, clock, log)
        pending = {"Zug": [dict(keyword=keyword, runs_wanted=1, status="active", id=1)]}
        asyncio.run(me._campaign_owns_travel(pending, world.fams()))
        return world

    def test_left_over_banker_on_non_leader_is_released_while_door_and_trainer_stay(
        self,
    ):
        world = self._run_raid(
            {
                "Zug": self.DOOR,
                "Zork": "banker",
                "Oz": self.DOOR,
                "Uzza": "profession trainer",
                "Zrog": "",
            }
        )
        self.assertEqual("", world.column["Zork"])
        self.assertEqual(self.DOOR, world.column["Zug"])
        self.assertEqual(self.DOOR, world.column["Oz"])
        self.assertEqual("profession trainer", world.column["Uzza"])
        self.assertIn(("Zork", "banker"), world.releases)

    def test_all_economy_keywords_named_vendor_and_alone_mailbox_are_released(self):
        for aim in ("vendor", "banker", "repair", "auctioneer", "5594"):
            with self.subTest(aim=aim):
                world = self._run_raid({"Zug": self.DOOR, "Zork": aim})
                self.assertEqual("", world.column["Zork"])
                self.assertIn(("Zork", aim), world.releases)
        world = self._run_raid(
            {"Zug": self.DOOR, "Zork": self.MAIL},
            alone={"Zork": self.MAIL},
        )
        self.assertEqual("", world.column["Zork"])
        self.assertNotIn("Zork", world.alone_aims)

    def test_leader_orphaned_banker_is_also_released_immediately_for_raid(self):
        world = self._run_raid({"Zug": "banker", "Zork": self.DOOR})
        self.assertEqual("", world.column["Zug"])
        self.assertEqual(self.DOOR, world.column["Zork"])

    def test_dungeon_campaign_does_not_release_non_leader_column_here(self):
        world = self._run_raid(
            {"Zug": "", "Zork": "banker"},
            keyword="ragefire",
            job="dungeon:ragefire",
        )
        self.assertEqual("banker", world.column["Zork"])


class TheBridgeIsParsedOnce(unittest.TestCase):
    """The bridge source is parsed once, not again for each constant read."""

    def test_constants_and_functions_select_without_reparsing_bridge(self):
        with mock.patch.object(
            ast, "parse", side_effect=AssertionError("bridge re-parsed")
        ):
            constants = _constants(
                "_STAGING_PHASE_SQL", "STAGING_PHASE_FRESH_SECONDS"
            )
            function = _function("_staging_phase")
        self.assertIn("_STAGING_PHASE_SQL", constants)
        self.assertEqual("_staging_phase", function.name)


if __name__ == "__main__":
    unittest.main()
