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
            if next(minutes) % 50 == 49:
                realm.walk(LEADER, 40.0)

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


if __name__ == "__main__":
    unittest.main()
