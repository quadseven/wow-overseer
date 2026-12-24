"""A leader that cannot leave one spot uses its own hearthstone (#4106).

A leader stood off the walkable ground, so every walk it was given ended where
it began. The movement pass dropped each failed errand, the next pass wrote
another, and nothing counted them. One member was held about 7,000 yards away,
too far to walk back, and only the leader could have fetched it, so the family
stood for as long as the leader did.

These tests drive the bridge's own `_movement_once` over a fake realm with
that geometry and a clock that moves a minute at a time. The names are invented.
"""

import asyncio
import itertools
import math
import types
import unittest

from test_bridge_clock_memos import Clock, Store, _clocks, _memo_module
from test_campaign_queue import _load
from test_jev_items import FakeJev

import campaignqueue
import jev
import jev_movement as jm
import jobs
import situation as sit

LEADER = "Leader"
FAR = "Farmember"
NEAR = ("Nearone", "Neartwo", "Nearthree")
NAMES = (LEADER, FAR, *NEAR)

SPOT = (515.8, -1801.5, 174.6)
HOME = sit.Point(0, -8950.0, -132.0, 84.0)
FAR_HOME = sit.Point(0, -6240.0, 331.0, 383.0)
AIM = "at:0:-4694.2,-2836.6,324.7"
# The gather pass writes its next aim this long after one is dropped.
NEXT_AIM_SECONDS = 900.0
HOUR = 3600.0


class Realm:
    """The rows the movement pass reads, and what it writes."""

    def __init__(self, *, aims=True, job="farm:herbalism"):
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
        self.mine = True  # the aim in the travel column is this process's
        self.goal = AIM
        self.aim = AIM if aims else ""
        self.next_aim_at = 0.0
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
        self.ns = _load(
            [
                "_leader_stand_facts",
                "_situation_loop",
                "_movement_once",
                "_movement_due",
                "_movement_for",
                "_movement_facts",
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
                "_movement_reads": self.reads,
                "_staging_phase": lambda leader: self.staging,
                "_insert_jev_judgment": lambda judgment: None,
                "_insert_hearth": self.hearth,
                "_release_trade_errand": self.release,
            },
        )
        for name in (
            "_movement_due",
            "_movement_for",
            "_movement_facts",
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
        return types.SimpleNamespace(holder=holder, abandon=lambda *a: None)

    def release(self, leader, aim):
        self.released.append(aim)
        self.aim = ""
        self.next_aim_at = self.clock.wall + NEXT_AIM_SECONDS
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
            each_minute()
            if self.aims and not self.aim and self.clock.wall >= self.next_aim_at:
                self.aim = self.goal
            # One turn of the sampler's loop, then it reads itself closed.
            self.bridge.is_closed = iter((False, True)).__next__
            await self.ns["_situation_loop"](self.bridge)
            await self.ns["_movement_once"](self.bridge)

    def walk(self, name, yards):
        x, y, z = self.at[name]
        self.at[name] = (x + yards, y, z)


class ALeaderThatCannotLeaveOneSpot(unittest.TestCase):
    def test_it_uses_its_hearthstone_within_two_hours(self):
        realm = Realm()
        realm.run(2 * HOUR)
        self.assertEqual([LEADER], [name for name, _ in realm.hearths])
        self.assertGreaterEqual(realm.hearths[0][1], HOUR)

    def test_the_errands_are_dropped_as_before_until_then(self):
        realm = Realm()
        realm.run(HOUR - 60)
        self.assertEqual([], realm.hearths)
        self.assertGreaterEqual(len(realm.released), 2)

    def test_the_log_says_why(self):
        realm = Realm()
        realm.run(2 * HOUR)
        said = [line for line in realm.log if "hearths home" in line]
        self.assertEqual(1, len(said))
        self.assertIn("has not left one spot for", said[0])
        # The far member's distance from the leader, then from its stone.
        self.assertIn("Farmember 6996 now, 2776 after", said[0])

    def test_a_bridge_restart_does_not_start_the_clock_over(self):
        realm = Realm()
        for _ in range(8):
            realm.run(900)
            realm.clock.restart(60)
            realm.boot()
        self.assertEqual([LEADER], [name for name, _ in realm.hearths])
        self.assertGreaterEqual(realm.hearths[0][1], HOUR)

    def test_a_cast_that_does_not_move_it_is_said_once_and_not_repeated(self):
        realm = Realm()
        realm.stone_lands = False
        realm.run(4 * HOUR)
        realm.clock.restart(60)
        realm.boot()
        realm.run(HOUR)
        self.assertEqual([LEADER], [name for name, _ in realm.hearths])
        said = [line for line in realm.log if "still stands there" in line]
        self.assertEqual(1, len(said))

    def test_the_next_cast_on_that_spot_waits_for_its_bound(self):
        realm = Realm()
        realm.stone_lands = False
        realm.run(10 * HOUR)
        times = [t for _, t in realm.hearths]
        self.assertEqual(2, len(times))
        self.assertGreaterEqual(times[1] - times[0], jm.ROOTED_RECAST_SECONDS + HOUR)

    def test_a_member_on_a_guild_run_does_not_suspend_it(self):
        realm = Realm()
        realm.guild_run = {"Nearone"}
        realm.run(2 * HOUR)
        self.assertEqual([LEADER], [name for name, _ in realm.hearths])


class ALeaderThatIsNotStuckIsLeftAlone(unittest.TestCase):
    def assert_never(self, realm, seconds=3 * HOUR, each_minute=lambda: None):
        realm.run(seconds, each_minute)
        self.assertNotIn(LEADER, [name for name, _ in realm.hearths])

    def test_one_with_nowhere_to_go(self):
        self.assert_never(Realm(aims=False, job="quest"))

    def test_one_that_walks(self):
        realm = Realm()
        self.assert_never(realm, each_minute=lambda: realm.walk(LEADER, -5.0))

    def test_one_that_moves_on_before_the_hour_is_up(self):
        realm = Realm()
        minutes = itertools.count()

        def now_and_then():
            # Inside the travel radius this is the same spot. Past it, he left.
            if next(minutes) % 50 == 49:
                realm.walk(LEADER, jm.ROOTED_TRAVEL_YARDS)

        self.assert_never(realm, each_minute=now_and_then)

    def test_one_that_walks_off_and_comes_back_between_two_readings(self):
        """After a dropped errand the pass asks nothing for twenty minutes. A
        leader that goes out and returns inside that gap has left its spot."""
        realm = Realm()
        minutes = itertools.count()

        def out_and_back():
            minute = next(minutes) % 20
            if minute == 8:
                realm.walk(LEADER, 60.0)
            elif minute == 10:
                realm.walk(LEADER, -60.0)

        self.assert_never(realm, each_minute=out_and_back)

    def test_one_in_a_fight(self):
        realm = Realm()
        realm.combat = {LEADER}
        self.assert_never(realm)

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
        realm.staging = "BARRIER"
        realm.run(2 * HOUR)
        realm.staging = ""
        realm.run(HOUR - 60)
        self.assertEqual([], realm.hearths)

    def test_the_time_spent_in_a_fight_is_not_counted(self):
        realm = Realm()
        realm.mine = False
        realm.combat = {LEADER}
        realm.run(2 * HOUR)
        realm.combat = set()
        realm.run(HOUR - 60)
        self.assertEqual([], realm.hearths)

    def test_one_that_waits_to_cross_to_another_map(self):
        realm = Realm()
        realm.goal = realm.aim = "at:1:-7203.1,-3821.1,8.6"
        self.assert_never(realm)

    def test_an_errand_the_module_wrote_is_given_the_whole_hour(self):
        realm = Realm()
        realm.mine = False
        realm.run(HOUR - 60)
        self.assertEqual([], realm.hearths)

    def test_a_count_hours_old_starts_again(self):
        realm = Realm()
        realm.mine = False
        realm.run(40 * 60)
        realm.aims, realm.aim = False, ""
        realm.run(2.5 * HOUR)
        realm.aims = True
        realm.run(40 * 60)
        self.assertEqual([], realm.hearths)

    def test_one_whose_stone_lands_on_another_map(self):
        realm = Realm()
        realm.binds[LEADER] = sit.Point(1, -7159.0, -3841.0, 8.7)
        self.assert_never(realm)

    def test_one_whose_stone_lands_where_it_stands(self):
        realm = Realm()
        realm.binds[LEADER] = sit.Point(0, SPOT[0] + 20.0, SPOT[1], SPOT[2])
        self.assert_never(realm)

    def test_a_long_stand_with_one_late_errand_is_not_an_hour_of_failed_walks(self):
        """One failed errand, an hour with nothing asked, then a new errand the
        leader is held for: the hold gets its own time."""
        realm = Realm()
        realm.mine = False
        realm.run(5 * 60)
        realm.aims, realm.aim = False, ""
        realm.run(1.5 * HOUR)
        realm.aims = True
        realm.run(25 * 60)
        self.assertEqual([], realm.hearths)


def _body(name, at, *, combat=False):
    return sit.Body(
        name=name,
        at=at,
        health=100,
        max_health=100,
        in_combat=combat,
    )


def _facts(leader, at, goal, progress, binds, others=()):
    bodies = (_body(leader, at), *others)
    where = sit.Situation(
        leader=leader,
        bodies=bodies,
        goal=goal,
        progress={b.name: progress for b in bodies},
    )
    return jm.Facts(family=leader, where=where, binds=binds)


class TheTravelSpot(unittest.TestCase):
    """#4558 and #3581. Eight yards called every shuffle a new spot.

    Tug's places are the Burning Steppes intersection of his distance to the
    Elwynn bind and his distance to that reading's aim. Zug travels. The
    hunter works a quest nearer than ROOTED_FAR_GOAL_YARDS. Jug's stone is on
    another map from the member who would stay.
    """

    BIND = sit.Point(0, -8950.0, -132.0, 84.0)
    MAIL = sit.Goal(
        "at:0:-9248.4,-2144.2,63.9",
        sit.Point(0, -9248.4, -2144.2, 63.9),
    )
    OTHER = sit.Goal(
        "at:0:-8997.2,-650.4,134.2",
        sit.Point(0, -8997.2, -650.4, 134.2),
    )

    def play(self, rows, binds, leader="Tug"):
        """rows are (seconds, x, y, progress, goal). Returns (rooted name, readings) per row."""
        stands = {}
        out = []
        base = 1_000_000.0
        for seconds, x, y, progress, goal in rows:
            at = sit.Point(0, x, y, 132.0)
            facts = _facts(leader, at, goal, progress, binds)
            jm.drop_left(stands, facts.where.bodies)
            facts = jm.with_stand(stands, facts, base + seconds)
            out.append((jm.rooted(facts), facts.rooted_readings, facts.rooted_seconds))
        return out

    def test_a_new_aim_closes_from_the_reading_that_named_it(self):
        # Aim A at the first counted reading, then B. He closes on B by 60
        # yards over two readings, under 50 a step and under 150 in all: a
        # real closing on B, so never a cast.
        a = sit.Goal("at:0:0.0,2000.0,132.0", sit.Point(0, 0.0, 2000.0, 132.0))
        b = sit.Goal("at:0:0.0,1000.0,132.0", sit.Point(0, 0.0, 1000.0, 132.0))
        binds = {"Tug": self.BIND}
        rows = [
            (0, 0.0, 0.0, sit.STUCK, a),
            (1200, 0.0, 30.0, sit.STUCK, b),
            (2400, 0.0, 60.0, sit.STUCK, b),
            (3600, 0.0, 90.0, sit.STUCK, b),
        ]
        got = self.play(rows, binds)
        self.assertEqual([""] * 4, [name for name, _, _ in got])

    def test_tugs_three_real_aims_cast_at_2203_0042_and_0449(self):
        # 20:01, 20:30, 20:52, 22:03, 22:24, 23:51, 00:11, 00:42, 02:48,
        # 03:29, 04:13, 04:49, 05:06, 06:38, 07:09, as seconds after 20:01.
        a = sit.Goal("at:0:-9248.4,-2144.2,63.9", sit.Point(0, -9248.4, -2144.2, 63.9))
        b = sit.Goal("at:0:-8997.2,-650.4,134.2", sit.Point(0, -8997.2, -650.4, 134.2))
        c = sit.Goal("at:0:-8873.4,-911.6,132.0", sit.Point(0, -8873.4, -911.6, 132.0))
        rows = [
            (0, -7792, -1516, a),
            (1740, -7780, -1524, a),
            (3060, -7758, -1522, b),
            (7320, -7748, -1531, a),
            (8580, -7748, -1558, c),
            (13800, -7739, -1573, b),
            (15000, -7751, -1610, a),
            (16860, -7738, -1644, a),
            (24420, -7731, -1664, c),
            (26880, -7728, -1673, a),
            (29520, -7720, -1708, b),
            (31680, -7711, -1728, c),
            (32700, -7710, -1740, a),
            (38220, -7687, -1762, a),
            (40080, -7677, -1862, c),
        ]
        stands = {}
        base = 1_000_000.0
        casts = []
        for seconds, x, y, goal in rows:
            at = sit.Point(0, x, y, 132.0)
            facts = _facts("Tug", at, goal, sit.STUCK, {"Tug": self.BIND})
            jm.drop_left(stands, facts.where.bodies)
            facts = jm.with_stand(stands, facts, base + seconds)
            if jm.rooted(facts):
                casts.append(seconds)
                stands.pop("Tug", None)
        self.assertEqual([7320, 16860, 31680], casts)

    def test_the_readings_from_2224_cast_at_0042(self):
        # 22:24, 23:51, 00:11, 00:42, 02:48, 03:29, 04:13, 04:49, 05:06,
        # 06:38, 07:09, as seconds after 22:24.
        rows = [
            (0, -7748, -1558),
            (5220, -7739, -1573),
            (6420, -7751, -1610),
            (8280, -7738, -1644),
            (15840, -7731, -1664),
            (18300, -7728, -1673),
            (20940, -7720, -1708),
            (23100, -7711, -1728),
            (24120, -7710, -1740),
            (29640, -7687, -1762),
            (31500, -7677, -1862),
        ]
        stands = {}
        base = 1_000_000.0
        casts = []
        for seconds, x, y in rows:
            at = sit.Point(0, x, y, 132.0)
            facts = _facts("Tug", at, self.MAIL, sit.STUCK, {"Tug": self.BIND})
            jm.drop_left(stands, facts.where.bodies)
            facts = jm.with_stand(stands, facts, base + seconds)
            if jm.rooted(facts):
                casts.append(seconds)
                stands.pop("Tug", None)
        self.assertEqual([8280, 23100], casts)

    def test_tug_casts_at_the_fourth_stuck_reading(self):
        # 20:01, 20:30, 20:52 stuck; 21:19 and 21:45 still, the aim a role
        # with no place; 22:03 stuck again. 22:03 is 7318s after 20:01.
        rows = [
            (0, -7793.1, -1517.5, sit.STUCK, self.MAIL),
            (1750, -7781.3, -1524.6, sit.STUCK, self.MAIL),
            (3044, -7757.8, -1521.7, sit.STUCK, self.OTHER),
            (4639, -7753.7, -1526.1, sit.STILL, None),
            (6239, -7750.8, -1527.5, sit.STILL, None),
            (7318, -7748.8, -1532.4, sit.STUCK, self.MAIL),
        ]
        got = self.play(rows, {"Tug": self.BIND})
        self.assertEqual(["", "", "", "", "", "Tug"], [name for name, _, _ in got])
        self.assertEqual(4, got[-1][1])
        self.assertGreaterEqual(got[-1][2], jm.ROOTED_SECONDS)
        self.assertLess(
            math.hypot(-7748.8 - -7793.1, -1532.4 - -1517.5), jm.ROOTED_TRAVEL_YARDS
        )
        self.assertGreaterEqual(
            math.hypot(-7781.3 - -7793.1, -1524.6 - -1517.5), sit.STILL_YARDS
        )

    def test_zug_travels_and_arrives(self):
        # Each reading is 200 yards on, and the yards to the aim fall by 200.
        # He arrives on the last reading. The count never reaches four.
        start = sit.Point(0, -7400.0, -2000.0, 130.0)
        goal_at = sit.Point(0, -14416.0, 522.1, 5.0)
        binds = {"Zug": self.BIND}
        stands = {}
        base = 1_000_000.0
        for i in range(6):
            at = sit.Point(0, start.x - 200.0 * i, start.y, start.z)
            away = sit.yards(at, goal_at)
            goal = None if i == 5 else sit.Goal("at:0:-14416.0,522.1,5.0", goal_at)
            progress = sit.STILL if i == 5 else sit.STUCK
            facts = _facts("Zug", at, goal, progress, binds)
            # The aim is the same and the straight line to it has fallen.
            if i and stands.get("Zug") is not None and i < 5:
                self.assertGreater(
                    stands["Zug"].goal_yards - away, jm.ROOTED_TRAVEL_YARDS
                )
            facts = jm.with_stand(stands, facts, base + i * 1000.0)
            self.assertEqual("", jm.rooted(facts))
        self.assertIsNone(stands.get("Zug"))

    def test_the_hunter_inside_the_work_area_never_casts(self):
        # The quest is 15 yards off, inside the work area. He moves around it
        # by more than eight yards and less than the travel radius, for longer
        # than an hour. The narrow spot starts over. The wide one would not.
        quest = sit.Goal("quest", sit.Point(0, 0.0, 0.0, 132.0))
        binds = {"Hunter": sit.Point(0, -8950.0, -132.0, 84.0)}
        places = ((15.0, 0.0), (0.0, 15.0), (-15.0, 0.0), (0.0, -15.0), (15.0, 0.0))
        rows = [(i * 1200.0, x, y, sit.STUCK, quest) for i, (x, y) in enumerate(places)]
        got = self.play(rows, binds, leader="Hunter")
        self.assertGreater(rows[-1][0], jm.ROOTED_SECONDS)
        self.assertTrue(all(name == "" for name, _, _ in got))
        self.assertTrue(all(readings <= 1 for _, readings, _ in got))

    def test_a_hunter_with_a_goal_at_100_yards_never_casts(self):
        # A hunter's targets lie 50 to 150 yards off, so a goal 100 yards
        # away is work where he stands: the narrow spot holds, and each
        # shuffle past eight yards starts the count over. The wide spot
        # would hold every place below and offer the stone.
        quest = sit.Goal("quest", sit.Point(0, 100.0, 0.0, 132.0))
        binds = {"Hunter": sit.Point(0, -8950.0, -132.0, 84.0)}
        places = ((0.0, 0.0), (21.0, 0.0), (0.0, 21.0), (-21.0, 0.0), (0.0, -21.0))
        rows = [(i * 1200.0, x, y, sit.STUCK, quest) for i, (x, y) in enumerate(places)]
        got = self.play(rows, binds, leader="Hunter")
        self.assertGreater(rows[-1][0], jm.ROOTED_SECONDS)
        self.assertEqual(["", "", "", "", ""], [name for name, _, _ in got])
        self.assertTrue(all(readings == 1 for _, readings, _ in got))

    def test_a_goal_on_another_map_after_the_count_casts_not(self):
        # Four stuck readings on a far aim complete the count, and the walk
        # is failing on the fourth, so the stone is offered there. Then the
        # aim names a place on another map: a leader waiting on a goal he
        # cannot walk to stands still on purpose, so this reading is not a
        # failed walk and the stone is not offered, though the count stands.
        far = sit.Goal("at:0:-14416.0,522.1,5.0", sit.Point(0, -14416.0, 522.1, 5.0))
        across = sit.Goal(
            "at:1:-7203.1,-3821.1,8.6", sit.Point(1, -7203.1, -3821.1, 8.6)
        )
        binds = {"Rug": self.BIND}
        rows = [
            (0, 0.0, 0.0, sit.STUCK, far),
            (1200, 20.0, 0.0, sit.STUCK, far),
            (2400, 40.0, 0.0, sit.STUCK, far),
            (3600, 40.0, 0.0, sit.STUCK, far),
            (4800, 40.0, 0.0, sit.STUCK, across),
        ]
        got = self.play(rows, binds, leader="Rug")
        self.assertEqual("Rug", got[3][0])
        self.assertEqual(4, got[3][1])
        self.assertEqual("", got[4][0])
        self.assertEqual(4, got[4][1])
        self.assertGreaterEqual(got[4][2], jm.ROOTED_SECONDS)

    def test_a_wide_count_goes_narrow_when_the_goal_comes_near(self):
        # Three readings on a far aim build a wide count, and shuffles of up
        # to forty yards fit in it. The errand is then rewritten to a goal
        # 100 yards off: that near aim is work where he stands, the narrow
        # radius applies again, and a shuffle that fit the wide spot has
        # left it, so the count starts over.
        far = sit.Goal("at:0:-14416.0,522.1,5.0", sit.Point(0, -14416.0, 522.1, 5.0))
        near = sit.Goal("at:0:145.0,10.0,132.0", sit.Point(0, 145.0, 10.0, 132.0))
        binds = {"Rug": self.BIND}
        rows = [
            (0, 0.0, 0.0, sit.STUCK, far),
            (1200, 20.0, 5.0, sit.STUCK, far),
            (2400, 40.0, 10.0, sit.STUCK, far),
            (3700, 45.0, 10.0, sit.STUCK, near),
        ]
        stands = {}
        base = 1_000_000.0
        got = []
        for seconds, x, y, progress, goal in rows:
            facts = _facts("Rug", sit.Point(0, x, y, 132.0), goal, progress, binds)
            jm.drop_left(stands, facts.where.bodies)
            facts = jm.with_stand(stands, facts, base + seconds)
            got.append((jm.rooted(facts), facts.rooted_readings, facts.rooted_seconds))
        self.assertEqual(["", "", "", ""], [name for name, _, _ in got])
        self.assertEqual(3, got[2][1])
        self.assertEqual(1, got[-1][1])
        self.assertEqual(0.0, got[-1][2])
        self.assertEqual(sit.STILL_YARDS, stands["Rug"].spot)

    def test_a_leader_making_sixty_yards_between_readings_never_casts(self):
        far = sit.Goal("at:0:-14416.0,522.1,5.0", sit.Point(0, -14416.0, 522.1, 5.0))
        binds = {"Tug": self.BIND}
        rows = [(1200.0 * i, 60.0 * i, 0.0, sit.STUCK, far) for i in range(6)]
        got = self.play(rows, binds)
        self.assertEqual([""] * 6, [name for name, _, _ in got])
        self.assertTrue(all(readings == 1 for _, readings, _ in got))

    def test_one_who_creeps_past_150_in_all_starts_anew(self):
        far = sit.Goal("at:0:-14416.0,522.1,5.0", sit.Point(0, -14416.0, 522.1, 5.0))
        binds = {"Tug": self.BIND}
        rows = [(1000.0 * i, 40.0 * i, 0.0, sit.STUCK, far) for i in range(5)]
        got = self.play(rows, binds)
        self.assertEqual([""] * 5, [name for name, _, _ in got])
        self.assertEqual([1, 2, 3, 4, 1], [readings for _, readings, _ in got])
        self.assertEqual(0.0, got[-1][2])

    def test_stored_rows_of_eight_and_eleven_read_last_place_as_the_first(self):
        eight = [0, 1.0, 2.0, 100.0, 200.0, 2, None, False]
        narrow = jm.stand_from_memo(eight, 0.0)
        self.assertEqual((1.0, 2.0), (narrow.last_x, narrow.last_y))
        self.assertEqual(sit.STILL_YARDS, narrow.spot)
        eleven = [
            0,
            1.0,
            2.0,
            100.0,
            200.0,
            2,
            None,
            False,
            jm.ROOTED_TRAVEL_YARDS,
            "far",
            500.0,
        ]
        wide = jm.stand_from_memo(eleven, 0.0)
        self.assertEqual((1.0, 2.0), (wide.last_x, wide.last_y))
        self.assertEqual(jm.ROOTED_TRAVEL_YARDS, wide.spot)
        moved = wide._replace(last_x=30.0, last_y=40.0)
        row = jm.stand_memo(moved, 5.0)
        self.assertEqual(13, len(row))
        self.assertEqual([30.0, 40.0], row[-2:])
        self.assertEqual(moved, jm.stand_from_memo(row, 5.0))

    def test_jug_never_casts_when_the_stone_is_on_another_map(self):
        # Jug stands on map 0. His stone, and Oj's and Ujja's, land on map 1.
        # Jrog stands on map 0 and his stone lands on map 0. One spot, four
        # readings, an hour: the stone is not offered.
        jug = sit.Point(0, 497.0, -1631.0, 98.0)
        jrog = _body("Jrog", sit.Point(0, 582.0, -1700.0, 98.0))
        binds = {
            "Jug": sit.Point(1, -619.0, -4252.0, 40.0),
            "Jrog": sit.Point(0, -6651.0, -2151.0, 240.0),
        }
        stands = {}
        base = 1_000_000.0
        goal = sit.Goal("at:0:14.5,-1628.0,189.6", sit.Point(0, 14.5, -1628.0, 189.6))
        for i in range(4):
            facts = jm.Facts(
                family="Jug",
                where=sit.Situation(
                    leader="Jug",
                    bodies=(_body("Jug", jug), jrog),
                    goal=goal,
                    progress={"Jug": sit.STUCK, "Jrog": sit.STILL},
                ),
                binds=binds,
            )
            facts = jm.with_stand(stands, facts, base + i * 1200.0)
            self.assertEqual("", jm.rooted(facts))
            self.assertNotEqual(jm.HEARTH_LEADER, jm.heuristic(facts)[0])

    def test_an_old_stand_row_is_still_a_narrow_spot(self):
        old = [0, 1.0, 2.0, 100.0, 200.0, 2, None, False]
        stand = jm.stand_from_memo(old, 0.0)
        self.assertEqual(sit.STILL_YARDS, stand.spot)
        self.assertIsNone(stand.goal_yards)
        back = jm.stand_from_memo(jm.stand_memo(stand, 5.0), 5.0)
        self.assertEqual(stand, back)


if __name__ == "__main__":
    unittest.main()
