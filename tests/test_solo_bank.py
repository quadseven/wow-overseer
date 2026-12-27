"""A stalled bag trip can leave a member to its own counter (#3731)."""

import asyncio
import dataclasses
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import bank
import guildjobs
import hearthcast_data
import situation
import townerrand
from test_guildsocial_bridge import bridge

# Invented family. The head cannot walk to the bank and two followers have
# different inns. Both inns have a friendly banker within a service walk.
NAMES = ["Oak", "Ash", "Elm"]
NOW = 20000.0
WAIT = 2 * 3600
HOME = situation.Point(0, 500, 0, 0)
SPOT = guildjobs.Spot("creature", 7, 0, 1200, 0, enemy_group=0)


class SoloBank(unittest.TestCase):
    def setUp(self):
        self.slots = dict(Oak=8, Ash=1, Elm=0)
        self.rows = {
            n: dict(
                name=n,
                race=1,
                map_id=0,
                instance_id=0,
                pos_x=15000,
                pos_y=0,
                pos_z=0,
                in_combat=0,
                job="town run",
                travel_npc="",
            )
            for n in NAMES
        }
        self.binds = dict(Oak=HOME, Ash=HOME, Elm=situation.Point(0, 6000, 0, 0))
        self.spots = [SPOT, guildjobs.Spot("creature", 8, 0, 6100, 0, enemy_group=0)]
        self.facts = hearthcast_data.Facts(
            frozenset(NAMES), {}, dict.fromkeys(NAMES, True)
        )
        self.recent = {}
        self.busy = set()
        self.reads = dict(
            binds=self.binds, bind_zones=dict.fromkeys(NAMES, 9), hearthed=set()
        )
        self.casts, self.walks = [], []
        self.moves = [
            bank.Move(n, bank.DEPOSIT, i, "ore", 1, "room") for i, n in enumerate(NAMES)
        ]
        self.world = patch.multiple(
            bridge,
            _solo_bank_rows=lambda names: (self.rows, self.recent, self.busy),
            _movement_reads=lambda names: self.reads,
            _fetch_banker_spots=lambda maps: self.spots,
            _plan_bank=lambda names: bank.Plan(moves=self.moves),
            _loop_zone_of_bind=lambda name: 0,
            _death_avoid_memos=lambda: {},
            _active_guild_run_names=lambda: [],
            _staging_phase=lambda leader: "",
            _run_ordered_at=lambda leader, now: 0,
            _hearth_backed_off_names=lambda *a: set(),
            _insert_hearth=lambda name, source: self.casts.append(name) or 1,
            _aim_members_alone=lambda names, target: (
                self.walks.append((names, target)) or 1
            ),
            _economy_aimable=lambda claimant, names: names,
            _member_death_disc_refusals=lambda names, aim: {},
            _far_banker_places=lambda names, positions: dict.fromkeys(names, ""),
            _fetch_town=lambda n: SimpleNamespace(banker=False),
        )
        self.world.start()
        self.addCleanup(self.world.stop)
        facts = patch.object(
            bridge.hearthcast_data, "read_from", return_value=self.facts
        )
        facts.start()
        self.addCleanup(facts.stop)

    def trip(self):
        return bridge._solo_bank_trip(NAMES, "Oak", self.slots, NOW, NAMES)

    def test_two_blocked_members_each_take_their_own_stone_then_walk_after_landing(
        self,
    ):
        self.assertTrue(self.trip())
        self.assertEqual(self.casts, ["Ash", "Elm"])  # Only the two at the floor.
        self.assertFalse(self.walks)
        self.recent.update(Ash=("applied", 60), Elm=("applied", 60))
        self.rows["Ash"]["pos_x"] = HOME.x
        self.assertTrue(self.trip())
        self.assertEqual(self.walks, [(["Ash"], "banker")])  # Elm is still away.
        self.assertEqual(len(self.casts), 2)

    def test_the_head_waits_even_when_the_other_member_has_no_deposit(self):
        self.slots.update(Oak=0, Elm=8)
        self.moves = self.moves[:1]
        self.assertFalse(self.trip())
        self.slots["Ash"] = 8
        self.assertTrue(self.trip())
        self.assertEqual(self.casts, ["Oak"])

    def test_no_cast_without_a_personal_deposit(self):
        self.moves = [
            bank.Move("Ash", bank.WITHDRAW, 2, "ore", 1, "fetch"),
            bank.Move("Elm", bank.DEPOSIT, 3, "ore", 1, "store", bank.GUILD),
        ]
        self.assertFalse(self.trip())
        self.assertFalse(self.casts)

    def test_no_trip_when_the_head_can_walk_or_a_shared_bind_works(self):
        self.rows["Oak"]["pos_x"] = 1201
        self.assertFalse(self.trip())
        self.rows["Oak"]["pos_x"] = 15000
        self.binds["Elm"] = HOME
        self.assertFalse(self.trip())
        self.assertFalse(self.casts)

    def test_a_split_follower_can_walk_a_role_but_never_a_ground_aim(self):
        self.slots["Ash"] = 8
        self.binds["Elm"] = situation.Point(1, 6000, 0, 0)
        self.spots.append(guildjobs.Spot("creature", 9, 1, 8000, 0, enemy_group=0))
        self.assertFalse(self.trip())  # 2000 yards needs a point on the other map.
        self.spots.append(guildjobs.Spot("creature", 10, 1, 6100, 0, enemy_group=0))
        self.assertTrue(self.trip())
        self.assertEqual(self.casts, ["Elm"])

    def test_a_cooldown_a_missing_stone_or_an_unread_pulse_keeps_the_member(self):
        self.slots["Elm"] = 6
        for facts in (
            hearthcast_data.Facts(),
            hearthcast_data.Facts(frozenset(), {}, {"Ash": True}),
            hearthcast_data.Facts(frozenset(NAMES), {"Ash": 1}, {"Ash": True}),
            hearthcast_data.Facts(frozenset(NAMES), {}, {"Ash": False}),
        ):
            with patch.object(bridge.hearthcast_data, "read_from", return_value=facts):
                self.assertFalse(self.trip())
        self.reads["hearthed"].add("Ash")
        self.assertFalse(self.trip())
        self.assertFalse(self.casts)

    def test_no_walk_or_hearth_in_a_fight_instance_battleground_or_run(self):
        for field, value in (
            ("in_combat", 1),
            ("map_id", 489),
            ("instance_id", 2),
            ("job", "dungeon:stockades"),
            ("job", "raid:moltencore"),
        ):
            with (
                self.subTest(field=field),
                patch.dict(self.rows["Ash"], {field: value}),
            ):
                self.assertFalse(self.trip())
        for read, result in (
            ("_active_guild_run_names", ["Ash"]),
            ("_staging_phase", "ASSEMBLE"),
            ("_run_ordered_at", NOW - 1),
        ):
            with patch.object(bridge, read, return_value=result):
                self.assertFalse(self.trip())
        self.busy.add("Elm")
        self.assertFalse(self.trip())
        self.assertFalse(self.casts)

    def test_no_loop_no_hostile_no_long_walk_and_no_repeat_in_the_wait(self):
        with patch.object(bridge, "_loop_zone_of_bind", return_value=9):
            self.assertFalse(self.trip())
        self.recent.update(Ash=("applied", WAIT - 1), Elm=("applied", WAIT - 1))
        self.assertFalse(self.trip())
        self.recent.clear()
        self.spots = [
            guildjobs.Spot(
                "creature", 10, 0, 501, 0, enemy_group=situation.ALLIANCE_MASK
            ),
            guildjobs.Spot(
                "creature",
                11,
                0,
                6000 + townerrand.BANK_WALK_YARDS + 1,
                0,
                enemy_group=0,
            ),
        ]
        self.assertFalse(self.trip())
        self.assertFalse(self.casts)

    def test_the_idle_town_tick_starts_the_due_trip_before_repeating_the_party_walk(
        self,
    ):
        # The campaign is still waiting and the last room trip ended at a
        # vendor. The same member was observed under the floor two hours ago.
        state = townerrand.State(ended=NOW - 10, why=townerrand.BAG_PRESSURE_WHY)
        family = SimpleNamespace(_claims=None)
        with (
            patch.multiple(
                bridge,
                _fetch_gearup_facts=lambda names: {},
                _mail_gear_holders=lambda names: {},
                _mail_gear_reachable=lambda names, letters, free: {},
                _queue_stall_floor=lambda names: WAIT + 10,
                _fetch_free_slots=lambda names: self.slots,
                _campaign_waiting=lambda names: True,
                _bag_errand_needed=lambda *args: False,
                _memo_read=lambda kind, **kw: {
                    "|".join(sorted(NAMES)): ({"Ash": NOW - WAIT}, NOW - 10)
                },
                _memo_upsert=lambda *a: None,
            ),
            patch.object(bridge.time, "time", return_value=NOW),
        ):
            answer = asyncio.run(
                bridge.Bridge._town_errand_start(
                    family, state, NAMES, "Oak", False, NOW, ""
                )
            )
        self.assertIs(answer, state)
        self.assertEqual(self.casts, ["Ash"])  # Elm has just reached the floor.

    def test_no_walk_on_a_refusal_stale_cast_or_missing_bind(self):
        self.slots["Elm"] = 6
        self.rows["Ash"]["pos_x"] = HOME.x
        for status, age in (("error", 60), ("unchanged", 60), ("applied", 20 * 60)):
            self.recent["Ash"] = (status, age)
            self.assertFalse(self.trip())
        self.assertFalse(self.walks)
        self.recent.clear()
        del self.binds["Ash"]
        self.assertFalse(self.trip())
        self.assertFalse(self.casts)

    def test_a_taken_column_an_unread_position_and_a_pending_summon_hold_the_cast(self):
        self.slots["Elm"] = 6
        with patch.dict(self.rows["Ash"], travel_npc="trainer"):
            self.assertFalse(self.trip())
        self.busy.add("Elm")
        self.assertFalse(self.trip())
        self.busy.clear()
        del self.rows["Oak"]
        self.assertFalse(self.trip())
        self.assertFalse(self.casts)

    def test_the_death_avoidance_record_keeps_the_stone_even_when_already_in_that_zone(
        self,
    ):
        self.slots["Elm"] = 6
        for memos in (None, {"Ash": ({"zones": ["9"]}, 5)}):
            with patch.object(bridge, "_death_avoid_memos", return_value=memos):
                self.assertFalse(self.trip())
        self.assertFalse(self.casts)

    def test_arrival_lets_the_existing_counter_pass_write_only_the_move_in_reach(self):
        # Two cast orders alone put neither character at a banker. One
        # holder then lands and walks into range. Its sibling remains away.
        self.recent.update(Ash=("applied", 60), Elm=("applied", 60))
        self.rows["Ash"]["pos_x"] = HOME.x
        self.assertTrue(self.trip())
        queued = []
        with patch.multiple(
            bridge,
            _fetch_town=lambda n: SimpleNamespace(banker=n == "Ash"),
            _insert_bank=lambda m, command: queued.append(m.character) or 1,
        ):
            planned = [(m, bank.command(m)) for m in self.moves]
            asyncio.run(bridge.Bridge._bank_at_the_counter(None, planned, set()))
        self.assertEqual(queued, ["Ash"])

    def test_the_outer_walk_budget_uses_one_members_banker_place(self):
        self.slots["Ash"] = 8
        # The inn is 2000 yards away on the same map: too far for the
        # role word but still inside the family walk budget.
        self.spots = [guildjobs.Spot("creature", 7, 0, 8000, 0, enemy_group=0)]
        self.assertTrue(self.trip())
        self.recent["Elm"] = ("applied", 60)
        self.rows["Elm"]["pos_x"] = 6000
        with (
            patch.object(
                bridge, "_far_banker_places", return_value={"Elm": "at:0:8000,0,0"}
            ),
            patch.object(bridge, "_write_bank_place", return_value=1) as write,
        ):
            self.assertTrue(self.trip())
            write.assert_called_once_with("Elm", "at:0:8000,0,0")
        self.assertFalse(self.walks)

    def test_only_two_hours_at_the_floor_after_the_family_missed_qualify(self):
        since = {}
        missed = townerrand.State(ended=NOW - 1, why=townerrand.BAG_PRESSURE_WHY)
        due = townerrand.solo_bank_due
        self.assertFalse(due(since, missed, ["Ash"], NOW))
        self.assertFalse(due(since, missed, ["Ash"], NOW + WAIT - 1))
        self.assertTrue(due(since, missed, ["Ash"], NOW + WAIT))
        self.assertFalse(due(since, missed, [], NOW + WAIT))
        self.assertFalse(due(since, missed, ["Ash"], NOW + WAIT + 1))
        reached = townerrand.State(
            ended=NOW, why=townerrand.BAG_PRESSURE_WHY, route="banker"
        )
        self.assertFalse(due(since, reached, ["Ash"], NOW + 3 * WAIT))
        self.assertFalse(since)


class Restart(unittest.TestCase):
    """Recreate the bridge with just its persistent rows and a new monotonic epoch."""

    def setUp(self):
        self.store = {}
        self.read = bridge._memo_read
        self.slots = dict(Oak=8, Ash=1, Elm=7)
        self.wall = 500000.0
        self.missed = townerrand.State(ended=NOW, why=townerrand.BAG_PRESSURE_WHY)

        def write(kind, subject, value, since, expires):
            self.store[subject] = (json.loads(json.dumps(value)), since, expires)

        # Leave even expired rows visible so that the reader must judge age.
        reads = patch.multiple(
            bridge,
            _memo_read=lambda kind, **kw: {
                k: (v, t) for k, (v, t, _) in self.store.items()
            },
            _memo_upsert=write,
            _memo_delete=lambda kind, subject: self.store.pop(subject, None),
            _fetch_gearup_facts=lambda names: {},
            _mail_gear_holders=lambda names: {},
            _mail_gear_reachable=lambda names, letters, free: {},
            _queue_stall_floor=lambda names: WAIT + 10,
            _fetch_free_slots=lambda names: self.slots,
            _campaign_waiting=lambda names: True,
            _bag_errand_needed=lambda *args: False,
            _solo_bank_trip=lambda names, head, free, now, due: (
                self.trips.append(due) or True
            ),
            _run_ordered_at=lambda *args: 0.0,
        )
        reads.start()
        self.addCleanup(reads.stop)
        self.trips = []

    def tick(self, state, elapsed=0, *, owner=None, now=100, in_run=False):
        # The restarted family's normal cooldown has forgotten why it went.
        if owner is None:
            owner = object.__new__(bridge.Bridge)
            owner._claims = None
        with patch.object(bridge.time, "time", return_value=self.wall + elapsed):
            asyncio.run(owner._town_errand_start(state, NAMES, "Oak", in_run, now, ""))
        return owner

    def test_one_second_short_then_due_across_deploys(self):
        self.tick(self.missed, now=NOW)
        self.slots["Elm"] = 0
        self.tick(townerrand.State(ended=100 - WAIT + 1), WAIT - 1)
        self.assertFalse(self.trips)
        self.tick(townerrand.State(ended=100 - WAIT), WAIT)
        self.assertEqual(self.trips, [("Ash",)])  # Elm's floor clock is one second old.

    def went(self, why, ended_because, at=NOW, **state):
        """An errand as the bridge ends it: `end` writes the release over `why`."""
        going = dataclasses.replace(
            townerrand.start(at - 600, {"place": "town"}, why), **state
        )
        return townerrand.end(going, at, ended_because)[0]

    def test_an_errand_that_really_ended_starts_the_wait_and_then_the_trip(self):
        for ended_because in (
            "the walk to the capital %s" % townerrand.DID_NOT_LAND,
            "every step ran",
        ):
            with self.subTest(ended_because=ended_because):
                self.store.clear()
                self.trips.clear()
                ended = self.went(townerrand.BAG_PRESSURE_WHY, ended_because)
                owner = self.tick(ended, now=NOW)
                self.assertTrue(self.store)
                self.tick(ended, WAIT - 1, owner=owner, now=NOW + WAIT - 1)
                self.assertFalse(self.trips)
                self.tick(ended, WAIT, owner=owner, now=NOW + WAIT)
                self.assertEqual(self.trips, [("Ash",)])

    def test_an_errand_for_something_else_neither_starts_nor_ends_a_wait(self):
        other = self.went("no weapon", "every step ran")
        self.tick(other, now=NOW)
        self.assertFalse(self.store)
        self.tick(self.missed, now=NOW)
        self.tick(self.went("no weapon", "every step ran", NOW + 60), 60, now=NOW + 60)
        self.assertTrue(self.store)
        self.slots["Ash"] = 7
        self.tick(self.went("no weapon", "every step ran", NOW + 90), 90, now=NOW + 90)
        self.assertFalse(self.store)

    def test_reaching_a_banker_together_ends_the_wait_as_the_bridge_ends_it(self):
        self.tick(self.missed, now=NOW)
        reached = self.went(
            townerrand.BAG_PRESSURE_WHY,
            "every step ran",
            NOW + 60,
            route=townerrand.ROUTE_BANKER,
            phase=townerrand.STEPS,
        )
        self.tick(reached, 60, now=NOW + 60)
        self.assertFalse(self.store)

    def test_a_clear_is_not_undone_by_the_next_restart(self):
        for reason in ("room", "run", "banker"):
            with self.subTest(reason=reason):
                self.slots["Ash"] = 1
                self.tick(self.missed, now=NOW)
                self.assertTrue(self.store)
                if reason == "room":
                    self.slots["Ash"] = 7
                state = townerrand.State(
                    ended=40,
                    why=townerrand.BAG_PRESSURE_WHY,
                    ran_since=reason == "run",
                    route="banker" if reason == "banker" else "",
                )
                self.tick(state, 60)
                self.assertFalse(self.store)
                self.slots["Ash"] = 1
                self.tick(townerrand.State(ended=20), WAIT + 1)
                self.assertFalse(self.trips)

    def test_one_members_recovery_survives_restarting_while_the_other_waits(self):
        self.slots["Elm"] = 0
        self.tick(self.missed, now=NOW)
        self.slots["Ash"] = 7
        self.tick(townerrand.State(ended=40), 60)
        self.slots["Ash"] = 1
        self.tick(townerrand.State(ended=5), WAIT)
        self.assertEqual(self.trips, [("Elm",)])

    def test_a_day_old_record_cannot_authorize_travel(self):
        self.tick(self.missed, now=NOW)
        self.assertTrue(self.store)
        self.tick(townerrand.State(ended=50), 86401)
        self.assertFalse(self.trips)
        self.assertFalse(self.store)

    def test_a_second_missed_walk_keeps_the_first_members_observed_wait(self):
        self.tick(self.missed, now=NOW)
        self.tick(self.missed, elapsed=WAIT // 2, now=NOW)
        self.assertTrue(self.store)
        self.assertEqual(next(iter(self.store.values()))[1], self.wall + WAIT // 2)
        self.tick(townerrand.State(), WAIT)
        self.assertEqual(self.trips, [("Ash",)])

    def test_a_saved_record_of_the_wrong_shape_starts_nothing(self):
        wall = self.wall
        for row in (
            ({"Ash": wall - WAIT}, None),
            ({"Ash": wall - WAIT}, "soon"),
            (None, wall),
            ({"Ash": None}, wall),
            ({"Ash": wall - WAIT},),
            7,
        ):
            with (
                self.subTest(row=row),
                patch.object(bridge, "_memo_read", return_value={"family": row}),
                self.assertLogs(bridge.log, level="ERROR"),
            ):
                owner = SimpleNamespace()
                self.assertIsNone(bridge._solo_bank_record(owner, "family", wall))

    def test_unreadable_store_starts_nothing_and_logs_once(self):
        self.tick(self.missed, now=NOW)
        with (
            patch.object(bridge, "_memo_read", self.read),
            patch.object(
                bridge, "_connect", side_effect=bridge.pymysql.err.MySQLError("offline")
            ),
        ):
            with self.assertLogs(bridge.log, level="WARNING") as said:
                owner = self.tick(townerrand.State(), WAIT)
                self.tick(townerrand.State(), WAIT + 30, owner=owner, now=130)
        self.assertEqual(len(said.records), 1)
        self.assertFalse(self.trips)
