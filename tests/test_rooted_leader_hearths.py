"""A leader whose walks end without covering ground uses its hearthstone (#4106, #4558).

The count by place was lost by any shuffle or new order, so the sign is the walks
themselves: at least five errand walks of the leader ended in three hours, and
the leader won fewer than 600 net yards an hour over at least 24 readings of
its trail, the oldest at least 165 minutes old.

These tests drive the bridge's own sampler, `_movement_once` and its read of the
stored steps (over SQLite) over a fake realm, on a clock that moves a minute at
a time. The names are invented and every position is made up.
"""

import asyncio
import dataclasses
import json
import sqlite3
import types
import unittest

from _stub_modules import PYMYSQL as pymysql
from test_bridge_clock_memos import Clock, Store, _clocks, _memo_module
from test_campaign_queue import _function, _load
from test_jev_items import FakeJev

import campaignqueue
import jev
import jev_movement as jm
import jobs
import nowstatus
import situation as sit

LEADER = "Leader"
FAR = "Farmember"
NEAR = ("Nearone", "Neartwo", "Nearthree")
NAMES = (LEADER, FAR, *NEAR)

SPOT = (515.8, -1801.5, 174.6)
HOME = sit.Point(0, -8950.0, -132.0, 84.0)
FAR_HOME = sit.Point(0, -6240.0, 331.0, 383.0)
AIM = "at:0:-4694.2,-2836.6,324.7"
OTHER_AIM = "at:0:-4500.0,-2700.0,320.0"
HOUR = 3600.0


class Steps:
    """overseer_now_step over SQLite, as the bridge's own read sees it."""

    def __init__(self, clock):
        self.clock = clock
        self.broken = False
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.create_function(
            "UNIX_TIMESTAMP", -1, lambda *a: a[0] if a else self.clock.wall
        )
        self.db.execute(
            "CREATE TABLE overseer_now_step (id INTEGER PRIMARY KEY, subject, "
            "scope, kind, doing, waiting, occurrences, first_seen, last_seen)"
        )

    def add(self, doing, times=1, first_ago=0.0, last_ago=0.0, subject=LEADER):
        return self.db.execute(
            "INSERT INTO overseer_now_step (subject, scope, kind, doing, waiting, "
            "occurrences, first_seen, last_seen) VALUES (?, 'character', "
            "'intent_end', ?, '', ?, ?, ?)",
            (
                subject,
                doing,
                times,
                self.clock.wall - first_ago,
                self.clock.wall - last_ago,
            ),
        ).lastrowid

    def bump(self, row):
        self.db.execute(
            "UPDATE overseer_now_step SET occurrences = occurrences + 1, "
            "last_seen = ? WHERE id = ?",
            (self.clock.wall, row),
        )

    # the bridge's connection and cursor
    def connect(self):
        if self.broken:
            raise pymysql.err.OperationalError(2003, "no database")
        return self

    def cursor(self):
        return _Cursor(self.db)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Cursor:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, args=()):
        self.cur = self.db.execute(sql.replace("%s", "?"), args)

    def fetchall(self):
        return [dict(r) for r in self.cur.fetchall()]


def ended(owner="travel column", target=AIM, goal_yards=None):
    """The words the bridge stores when `owner`'s walk ends."""
    before = {
        "leader_name": LEADER,
        "current_kind": "walk",
        "current_owner": owner,
        "current_target": target,
        "current_for": 600,
        "goal_yards": goal_yards,
    }
    after = dict(
        before, current_kind="none", current_owner="", current_target="", current_for=0
    )
    (step,) = nowstatus.intent_steps(before, after)
    return step.doing


class Realm:
    """The rows the movement pass reads, and what it writes."""

    def __init__(self, *, aims=False, job="quest"):
        self.clock = Clock()
        self.store = Store()
        self.aims = aims
        self.job = job
        self.started = self.clock.wall
        self.at = {
            LEADER: SPOT,
            FAR: (-6207.0, 116.0, 432.0),
            "Nearone": (391.0, -1899.2, 204.8),
            "Neartwo": (405.6, -1887.3, 198.6),
            "Nearthree": (483.3, -1892.2, 337.0),
        }
        self.binds = {
            LEADER: HOME,
            FAR: FAR_HOME,
            "Nearone": HOME,
            "Neartwo": FAR_HOME,
            "Nearthree": HOME,
        }
        self.combat = set()
        self.guild_run = set()
        self.hearths = []  # (name, seconds since the start)
        self.released = []
        self.stone_lands = True
        self.staging = ""
        self.steps = Steps(self.clock)
        self.minute = 0
        self.mine = True  # the aim in the travel column is this process's
        self.goal = AIM
        self.aim = AIM if aims else ""
        self.log = []
        self.boot()

    def boot(self):
        """A new bridge process: its memory is empty, the memo store is not."""
        self.trail = sit.Tracker()
        self.memo = _memo_module(self.clock, self.store)
        self.bridge = types.SimpleNamespace(
            _jev=jev.Client("k", transport=FakeJev()),
            _movement_seen={},
            _leader_stands=_clocks(self.memo, "_leader_stands"),
            _travel_slot_of=lambda key: self.slot(),
            _mid_run=self.mid_run,
            _situation_for=self.situation,
            _situation_trail=self.trail,
            wait_until_ready=lambda: asyncio.sleep(0),
        )
        self.bridge._leader_stands.restore()
        read = ["_leader_walk_ends"]
        try:
            _function(read[0])
        except AssertionError:
            read = []  # a bridge without the count by walks has no such read
        self.ns = _load(
            [
                *read,
                "_leader_stand_facts",
                "_situation_loop",
                "_movement_once",
                "_movement_due",
                "_movement_for",
                "_movement_facts",
                "_sells_before_leaving",
                "_movement_record",
                "_carry_out_movement",
            ],
            {
                "asyncio": asyncio,
                "time": types.SimpleNamespace(monotonic=self.clock.monotonic),
                "jev": jev,
                "jobs": jobs,
                "os": types.SimpleNamespace(environ={"SITUATION_SAMPLE_SECONDS": "0"}),
                "situation": sit,
                "_fetch_situation_sample": self.snapshot,
                "jev_movement": jm,
                "campaignqueue": campaignqueue,
                "TOWN_ERRAND_CLAIMANT": "town errand",
                "WEAPON_SKILL_CLAIMANT": "weapon skill",
                "log": types.SimpleNamespace(
                    info=lambda msg, *a: self.log.append(msg % a),
                    warning=lambda msg, *a: self.log.append(msg % a),
                    exception=self.fail,
                ),
                "_fetch_queue_roster": self.roster,
                "_raid_picked": lambda: {},
                "raidrun": __import__("raidrun"),
                "_movement_reads": self.reads,
                "_staging_phase": lambda leader: self.staging,
                "_insert_jev_judgment": lambda judgment: None,
                "_insert_hearth": self.hearth,
                "_release_trade_errand": self.release,
                "_connect": self.steps.connect,
                "nowstatus": nowstatus,
                "pymysql": pymysql,
            },
        )
        for name in (
            "_movement_due",
            "_movement_for",
            "_movement_facts",
            "_sells_before_leaving",
            "_movement_record",
            "_carry_out_movement",
        ):
            setattr(self.bridge, name, types.MethodType(self.ns[name], self.bridge))

    def fail(self, msg, *args):
        raise AssertionError(msg % args)

    async def mid_run(self, names):
        return bool(self.guild_run & set(names))

    def roster(self):
        return [
            {
                "name": n,
                "enabled": 1,
                "lead": int(n == LEADER),
                "family": LEADER,
                "job": self.job,
            }
            for n in NAMES
        ]

    def elapsed(self):
        return self.clock.wall - self.started

    def slot(self):
        holder = (
            types.SimpleNamespace(claimant="gather", character=LEADER, aim=self.aim)
            if self.aim and self.mine
            else None
        )
        return types.SimpleNamespace(holder=holder, abandon=lambda *a, **k: None)

    def release(self, leader, aim):
        self.released.append(aim)
        self.aim = ""
        return True

    def reads(self, names):
        used = {n for n, t in self.hearths if self.elapsed() - t < HOUR}
        return {
            "binds": dict(self.binds),
            "hearthed": frozenset(used if self.stone_lands else ()),
            "bind_zones": {},
        }

    def hearth(self, name):
        self.hearths.append((name, self.elapsed()))
        if self.stone_lands:
            bind = self.binds[name]
            self.at[name] = (bind.x, bind.y, bind.z)

    def snapshot(self):
        return [
            {
                "name": n,
                "map_id": 0,
                "pos_x": x,
                "pos_y": y,
                "pos_z": z,
                "health": 100,
                "max_health": 100,
                "in_combat": int(n in self.combat),
                "age": 2,
            }
            for n, (x, y, z) in self.at.items()
        ]

    async def situation(self, key, names, leader):
        return sit.build(
            names,
            leader,
            self.snapshot(),
            self.trail,
            self.clock.monotonic(),
            leader_travel=self.aim,
            leader_job=self.job,
            death_rows=[],
        )

    def run(self, seconds, each_minute=lambda: None):
        """The realm and the pass, a minute at a time."""
        asyncio.run(self._run(seconds, each_minute))

    async def _run(self, seconds, each_minute):
        for _ in range(int(seconds // 60)):
            self.clock.tick(60.0)
            self.minute += 1
            each_minute()
            if self.aims and not self.aim:
                self.aim = self.goal
            # One turn of the sampler's loop, then it reads itself closed.
            self.bridge.is_closed = iter((False, True)).__next__
            await self.ns["_situation_loop"](self.bridge)
            await self.ns["_movement_once"](self.bridge)

    def walk(self, name, yards):
        x, y, z = self.at[name]
        self.at[name] = (x + yards, y, z)

    def walks_ended(self, count=6, owner="travel column", ago=60.0, arrived=False):
        """`count` walks of `owner`, each to its own aim, ended `ago` seconds back."""
        for n in range(count):
            self.steps.add(
                ended(
                    owner,
                    "at:0:%d.0,0.0,0.0" % n,
                    goal_yards=0 if arrived else None,
                ),
                first_ago=ago,
                last_ago=ago,
            )

    def every(self, minutes, *, yards=0.0, owner="travel column"):
        """Each `minutes`, a walk ends and the leader has gone `yards` and, a
        minute later, come back."""

        def act():
            at = self.minute % minutes
            if at == 0:
                self.walk(LEADER, yards)
                self.steps.add(ended(owner, "at:0:%d.0,0.0,0.0" % self.minute))
            elif at == 1:
                self.walk(LEADER, -yards)

        return act

    def hearthed(self):
        return [name for name, _ in self.hearths]


class ALeaderWhoseWalksFail(unittest.TestCase):
    def test_the_errands_are_dropped_as_before_until_then(self):
        realm = Realm(aims=True)
        realm.run(HOUR - 60)
        self.assertEqual([], realm.hearths)
        self.assertGreaterEqual(len(realm.released), 2)

    def test_a_loop_of_53_yards_under_new_orders_is_offered_the_stone(self):
        realm = Realm(aims=True, job="farm:herbalism")
        loop = realm.every(20, yards=53.0)

        def new_orders():
            realm.goal = AIM if (realm.minute // 20) % 2 else OTHER_AIM
            loop()

        # The pass rests twenty minutes after each dropped errand, so it may
        # first see the span full a little past three hours.
        realm.run(4 * HOUR, new_orders)
        self.assertEqual([LEADER], realm.hearthed())

    def test_the_ticket_loop_of_53_yards_every_8_minutes(self):
        realm = Realm(aims=True)
        realm.run(4 * HOUR, realm.every(8, yards=53.0))
        self.assertEqual([LEADER], realm.hearthed())

    def test_the_log_says_it_in_one_line(self):
        realm = Realm()
        realm.walks_ended(6)
        realm.run(3 * HOUR)
        (line,) = [x for x in realm.log if x.startswith("movement: Leader's walks")]
        # The words are the ticket's. 9,612 yards is the straight line from
        # SPOT to HOME worked by hand.
        self.assertTrue(
            line.startswith(
                "movement: Leader's walks fail: 6 ended in 3 h, 0 yards an hour; "
                "its stone lands 9612 yards away; members, in yards from it: "
            ),
            line,
        )
        self.assertIn("Farmember 6996 now, 2776 after", line)

    def test_a_row_bumped_five_times_is_five_walks(self):
        realm = Realm()
        row = realm.steps.add(ended())

        def again():
            if realm.minute in (5, 10, 15, 20):
                realm.steps.bump(row)

        realm.run(3 * HOUR, again)
        self.assertEqual([LEADER], realm.hearthed())

    def test_walks_from_before_the_three_hours_are_not_counted(self):
        realm = Realm()
        # One row that began five hours ago: only its last walk is known to
        # lie inside the three hours.
        realm.steps.add(ended(), times=40, first_ago=5 * HOUR, last_ago=60)
        realm.walks_ended(3)
        realm.run(3 * HOUR)
        self.assertEqual([], realm.hearths)

    def test_a_member_on_a_guild_run_does_not_suspend_it(self):
        realm = Realm()
        realm.guild_run = {"Nearone"}
        realm.walks_ended(6)
        realm.run(3 * HOUR)
        self.assertEqual([LEADER], realm.hearthed())

    def test_a_bridge_restart_does_not_start_the_readings_over(self):
        realm = Realm()
        realm.walks_ended(6)
        for _ in range(15):
            realm.run(12 * 60)
            realm.clock.restart(60)
            realm.boot()
        self.assertEqual([LEADER], realm.hearthed())


class TheReadingsSpanTheThreeHours(unittest.TestCase):
    """The oldest reading is at least 165 minutes old, and 24 are there."""

    def landed(self):
        """A leader three minutes on a taxi, then down with five walks ended."""
        realm = Realm()

        def taxi():
            if realm.minute <= 3:
                realm.walk(LEADER, 1920.0)  # 32 yards a second

        # Ten minutes, so the trail the pass reads holds no flight any more.
        realm.run(10 * 60, taxi)
        realm.walks_ended(5)
        return realm

    def test_not_offered_40_minutes_after_a_landing(self):
        realm = self.landed()
        realm.run(33 * 60)
        self.assertEqual([], realm.hearths)

    def test_offered_three_hours_after_the_landing(self):
        realm = self.landed()
        realm.run(150 * 60)
        self.assertEqual([], realm.hearths)
        realm.run(25 * 60)
        self.assertEqual([LEADER], realm.hearthed())

    def test_a_first_start_is_not_offered_before_165_minutes(self):
        realm = Realm()
        realm.walks_ended(6)
        realm.run(165 * 60)
        self.assertEqual([], realm.hearths)
        realm.run(10 * 60)
        self.assertEqual([LEADER], realm.hearthed())

    def test_a_stored_row_over_a_restart_goes_on_where_it_was(self):
        realm = Realm()
        realm.walks_ended(6)
        realm.run(100 * 60)
        realm.clock.restart(60)
        realm.boot()
        realm.run(75 * 60)
        self.assertEqual([LEADER], realm.hearthed())

    def test_two_hours_missing_in_between_is_no_answer(self):
        realm = Realm()
        realm.run(40 * 60)
        realm.clock.restart(130 * 60)
        realm.boot()
        realm.walks_ended(6)
        # The oldest reading is about 170 minutes old, with few since.
        realm.run(5 * 60)
        self.assertEqual([], realm.hearths)
        realm.run(3 * HOUR, realm.every(20))
        self.assertEqual([LEADER], realm.hearthed())

    def rooted_with(self, minutes_ago):
        """Who is offered the stone on stored readings of these ages."""
        now = 100000.0
        walks = jm.Walks(
            began=now - 3 * HOUR,
            since=now - 3 * HOUR,
            samples=tuple((now - 60.0 * age, 0.0) for age in minutes_ago),
        )
        rows = [(n, 1, 60.0, 60.0) for n in range(6)]
        return jm.rooted(jm.with_walks({LEADER: walks}, _facts(0.0), rows, now))

    def test_170_minutes_old_with_two_hours_missing_and_with_24_readings(self):
        # Five readings, two hours with none, then six.
        gapped = [170, 165, 160, 155, 150, 30, 25, 20, 15, 10, 5]
        full = [170 - 5 * n for n in range(24)]
        self.assertEqual("", self.rooted_with(gapped))
        self.assertEqual("", self.rooted_with(full[:23]))
        self.assertEqual(LEADER, self.rooted_with(full))


class OneCastThenSixHoursRest(unittest.TestCase):
    def test_a_stone_that_does_not_move_it_waits_six_hours(self):
        realm = Realm()
        realm.stone_lands = False
        realm.run(10 * HOUR, realm.every(20))
        times = [t for _, t in realm.hearths]
        self.assertEqual(2, len(times))
        self.assertGreaterEqual(times[1] - times[0], 6 * HOUR)

    def test_the_failed_cast_is_said_once(self):
        realm = Realm()
        realm.stone_lands = False
        realm.run(4 * HOUR, realm.every(20))
        realm.clock.restart(60)
        realm.boot()
        realm.run(HOUR, realm.every(20))
        self.assertEqual([LEADER], realm.hearthed())
        said = [line for line in realm.log if "still stands there" in line]
        self.assertEqual(1, len(said))


class ALeaderThatIsLeftAlone(unittest.TestCase):
    def assert_never(self, realm, seconds=4 * HOUR, each_minute=None):
        realm.run(seconds, each_minute or realm.every(20))
        self.assertNotIn(LEADER, realm.hearthed())

    def test_five_ended_walks_and_5000_yards_an_hour(self):
        realm = Realm()
        ends = realm.every(20)

        def travelling():
            ends()
            realm.walk(LEADER, 5000.0 / 60.0)

        self.assert_never(realm, each_minute=travelling)

    def test_no_ended_walk_and_no_ground(self):
        realm = Realm()
        self.assert_never(realm, each_minute=lambda: None)

    def test_four_ended_walks(self):
        realm = Realm()
        realm.walks_ended(4)
        self.assert_never(realm, seconds=3 * HOUR, each_minute=lambda: None)

    def test_errands_that_arrived_are_not_failed_walks(self):
        realm = Realm()
        realm.walks_ended(6, arrived=True)
        self.assert_never(realm, seconds=3 * HOUR, each_minute=lambda: None)

    def test_ended_walks_that_are_not_errands(self):
        for owner in ("fetch", "regroup", "quest drive"):
            with self.subTest(owner=owner):
                realm = Realm()
                realm.walks_ended(6, owner=owner)
                self.assert_never(realm, seconds=3 * HOUR, each_minute=lambda: None)

    def test_little_ground_within_two_hours_and_much_within_three(self):
        realm = Realm()
        ends = realm.every(20)

        def an_hour_of_travel_then_none():
            ends()
            if realm.minute <= 60:
                realm.walk(LEADER, 60.0)  # 3,600 yards in the first hour

        self.assert_never(
            realm, seconds=3 * HOUR, each_minute=an_hour_of_travel_then_none
        )

    def test_one_in_a_fight(self):
        realm = Realm()
        realm.combat = {LEADER}
        self.assert_never(realm)

    def test_fight_time_counts_but_combat_holds_the_cast(self):
        realm = Realm()
        realm.walks_ended(6)
        realm.combat = {LEADER}
        realm.run(2 * HOUR)
        self.assertEqual([], realm.hearths)
        realm.combat.clear()
        realm.run(HOUR)
        self.assertEqual([LEADER], realm.hearthed())

    def test_one_on_a_run(self):
        realm = Realm()
        realm.guild_run = {LEADER}
        self.assert_never(realm)

    def test_one_on_a_dungeon_or_raid_job(self):
        for job in ("dungeon:blackrock-depths", "raid:molten-core"):
            with self.subTest(job=job):
                self.assert_never(Realm(job=job))

    def test_one_whose_run_is_staging(self):
        realm = Realm()
        realm.staging = "GATHERING"
        self.assert_never(realm)

    def test_the_time_spent_staging_is_not_counted(self):
        realm = Realm()
        realm.walks_ended(6)
        realm.run(100 * 60)
        realm.staging = "BARRIER"
        realm.run(60)
        realm.staging = ""
        realm.run(75 * 60)
        self.assertEqual([], realm.hearths)

    def test_one_whose_stone_lands_on_another_continent(self):
        realm = Realm()
        realm.binds[LEADER] = sit.Point(1, -7159.0, -3841.0, 8.7)
        self.assert_never(realm)

    def test_one_that_waits_to_cross_to_another_map(self):
        realm = Realm(aims=True)
        realm.goal = realm.aim = "at:1:-7203.1,-3821.1,8.6"
        self.assert_never(realm)

    def test_six_ended_walks_and_then_a_goal_over_the_sea(self):
        realm = Realm(aims=True)
        realm.run(3 * HOUR)
        realm.walks_ended(6)
        realm.goal = realm.aim = "at:1:-7203.1,-3821.1,8.6"
        self.assert_never(realm, seconds=2 * HOUR, each_minute=lambda: None)

    def test_an_errand_over_the_sea_now_and_then_does_not_hide_a_stuck_leader(self):
        realm = Realm(aims=True)
        walks = realm.every(20)

        def crossing_now_and_then():
            walks()
            if realm.minute % 30 == 0:
                realm.aim = realm.goal = "at:1:-7203.1,-3821.1,8.6"
            elif realm.minute % 30 == 1:
                realm.aim = realm.goal = AIM

        realm.run(4 * HOUR, crossing_now_and_then)
        self.assertEqual([LEADER], realm.hearthed())

    def test_one_whose_stone_lands_where_it_stands(self):
        realm = Realm()
        realm.binds[LEADER] = sit.Point(0, SPOT[0] + 20.0, SPOT[1], SPOT[2])
        self.assert_never(realm)

    def test_an_unreadable_step_table_offers_nothing_and_says_so(self):
        realm = Realm()
        realm.walks_ended(6)
        realm.steps.broken = True
        realm.ns["log"].exception = lambda msg, *a: realm.log.append(msg % a)
        self.assert_never(realm, seconds=3 * HOUR, each_minute=lambda: None)
        self.assertTrue(any("ended walks" in line for line in realm.log))

    def test_a_leader_that_left_and_came_back_is_not_said_to_have_stayed(self):
        realm = Realm()
        realm.stone_lands = False
        realm.walks_ended(6)
        realm.run(3 * HOUR)
        self.assertEqual([LEADER], realm.hearthed())
        realm.walk(LEADER, 2000.0)
        realm.run(15 * 60)
        realm.walk(LEADER, -2000.0)
        realm.run(HOUR)
        self.assertEqual([], [x for x in realm.log if "still stands there" in x])


class ADungeonOrRaidStartsTheThreeHoursAnew(unittest.TestCase):
    def test_three_hours_begin_anew_after_a_dungeon_or_raid(self):
        for job in ("dungeon:blackrock-depths", "raid:molten-core"):
            with self.subTest(job=job):
                realm = Realm()
                realm.run(100 * 60)
                realm.job = job
                realm.run(10 * 60)
                realm.job = "quest"
                realm.walks_ended(6, ago=0)
                realm.run(2 * HOUR)
                self.assertEqual([], realm.hearths)
                realm.run(HOUR)
                self.assertEqual([LEADER], realm.hearthed())


class ACastStartsTheThreeHoursAnew(unittest.TestCase):
    def test_a_stone_used_by_another_pass_forgets_the_walks_once(self):
        clocks = {}
        rows = [(n, 1, 60.0, 60.0) for n in range(6)]
        jm.with_walks(clocks, _facts(0.0), rows, 1000.0)
        used = dataclasses.replace(_facts(0.0), hearthed=frozenset({LEADER}))
        self.assertEqual(0, jm.with_walks(clocks, used, rows, 1001.0).walks_ended)
        # A walk that ends after the cast counts, while the stone still reads used.
        more = [*rows, (6, 1, 0.0, 0.0)]
        self.assertEqual(1, jm.with_walks(clocks, used, more, 1100.0).walks_ended)
        self.assertEqual(1, jm.with_walks(clocks, used, more, 1101.0).walks_ended)


class AFlightStartsTheThreeHoursAnew(unittest.TestCase):
    def test_walks_ended_before_a_flight_are_not_counted(self):
        clocks, trail = {}, sit.Tracker()
        rows = [(n, 1, 60.0, 60.0) for n in range(6)]
        jm.with_walks(clocks, _facts(0.0), rows, 1000.0)
        self.assertEqual(
            6, jm.with_walks(clocks, _facts(0.0), rows, 1001.0).walks_ended
        )
        # 960 yards in 30 seconds is a taxi's pace, not a walk's.
        for n in range(3):
            trail.record(LEADER, sit.Point(0, 960.0 * n, 0.0, 0.0), 1002.0 + 30 * n)
        jm.sample_ground(clocks, trail, 1062.0)
        after = jm.with_walks(clocks, _facts(1920.0), rows, 1063.0)
        self.assertEqual(0, after.walks_ended)


class OldRows(unittest.TestCase):
    def test_an_old_leader_stand_row_is_read_and_dropped_without_an_error(self):
        eight = [0, 1.0, 2.0, 900000.0, 900000.0, 2, None, False]
        eleven = [*eight, 8.0, AIM, 500.0]
        thirteen = [*eleven, 1.0, 2.0]
        for old in (eight, eleven, thirteen):
            with self.subTest(fields=len(old)):
                clock, store = Clock(), Store()
                store.rows["leader_stand", LEADER] = (json.loads(json.dumps(old)), 0)
                memo = _memo_module(clock, store)
                clocks = _clocks(memo, "_leader_stands")
                clocks.restore()
                self.assertEqual({}, dict(clocks))
                self.assertEqual({}, store.rows)
                self.assertEqual([], memo.log_lines)


def _facts(x):
    body = sit.Body(
        name=LEADER,
        at=sit.Point(0, x, 0.0, 0.0),
        health=100,
        max_health=100,
        in_combat=False,
    )
    where = sit.Situation(
        leader=LEADER, bodies=(body,), goal=None, progress={LEADER: sit.STILL}
    )
    return jm.Facts(family=LEADER, where=where, binds={LEADER: HOME})


if __name__ == "__main__":
    unittest.main()
