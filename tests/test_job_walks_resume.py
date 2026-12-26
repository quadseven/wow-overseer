"""A guild job's walk gets its next row once, whatever restarts (#4458).

A deploy stops the bridge between a member's walk and the row the walk was for.
These tests stop one bridge and start another over the same command log and memo
store, with the rows of the ticket's own case: a walk to the attunement giver
and the take after it. The members are invented.
"""

import asyncio
import contextlib
import faulthandler
import functools
import json
import re
import sqlite3
import threading
import unittest
from unittest import mock

import classquest
import classuse
import guildcorps
import guildjobs
import jobwalks
import questers
import vendorsale
from test_guildsocial_bridge import bridge

NAME = "Amber"
CAP = 20000.0
GIVER = {"spawn": 3328, "name": "Lothos Riftwaker", "x": -7508.63, "y": -1039.84}
WALKING, ARRIVED, ENDED = "verifying", "applied", "error"
_REAL_SLEEP = asyncio.sleep
LIMIT_SECONDS = 300


def row(kind, command, action):
    return guildcorps.Row(kind, command, "", guildjobs.source_for(action, 0))


def step_of(action, *commands, walk="walk-to-spawn creature:3328 near:12 max:20000"):
    return guildcorps.Step(
        NAME,
        action,
        7848,
        NAME + " walks to its giver",
        rows=tuple(row(kind, command, action) for kind, command in commands),
        walk=row("job", walk, action + "-walk") if walk else None,
        goal="the giver",
    )


def attune():
    return step_of("attune", ("quest", "take quest:7848"))


def result(outcome="arrived", place="spawn", **more):
    return json.dumps(
        {
            "outcome": outcome,
            "map": 0,
            place: GIVER,
            "yards_now": 0.08,
            "reached": {"name": GIVER["name"], "yards": 0.08},
            **more,
        }
    )


class Rows(list):
    """What one statement read, and the id it wrote."""

    lastrowid = 0

    def fetchone(self):
        return self.pop(0) if self else None


class Shared:
    """One database for the bridge's worker threads and the test's own. Each
    statement runs to its end under one lock: two threads inside one connection
    can stop each other for good, for SQLite calls back into Python."""

    def __init__(self):
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        self._db.isolation_level = None
        self._db.row_factory = sqlite3.Row
        self._db.create_function("UNIX_TIMESTAMP", 1, lambda at: at)
        self._lock = threading.Lock()

    def execute(self, sql, args=()):
        with self._lock:
            cursor = self._db.execute(sql, args)
            rows = Rows(cursor.fetchall())
            rows.lastrowid = cursor.lastrowid
            cursor.close()
        return rows

    def script(self, sql):
        with self._lock:
            self._db.executescript(sql)

    def close(self):
        with self._lock:
            self._db.close()


async def a_free_boat():
    return classquest.CrossSlots(1)


class Realm:
    """The command log, the memo table and the snapshot. They outlive a bridge."""

    # The commands that stay under way until end_walk.
    SLOW = ("walk-to-",)

    def __init__(self, case):
        self.now = 1_000_000.0
        self.memos = {}
        self.db = Shared()
        case.addCleanup(self.db.close)
        self.db.script(
            "CREATE TABLE overseer_command (id INTEGER PRIMARY KEY, target_name, kind,"
            " command, source, status, detail, result, updated_at);"
            "CREATE TABLE overseer_snapshot (name, map_id, pos_x, pos_y, health, in_combat,"
            " updated_at);"
        )
        # What a row other than a walk answers at once.
        self.answers = {
            "status": "applied",
            "detail": "",
            "result": '{"outcome": "progressed"}',
        }
        self.stand(-7508.0, -1039.0)

    # what the bridge calls
    def insert(self, holder, asked):
        walk = asked.command.startswith(self.SLOW)
        done = (WALKING, "", None) if walk else tuple(self.answers.values())
        return self.db.execute(
            "INSERT INTO overseer_command (target_name, kind, command, source, status,"
            " detail, result, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (holder, asked.kind, asked.command, asked.source, *done, self.now),
        ).lastrowid

    def answer(self, row_id):
        found = self.db.execute(
            "SELECT target_name, status, detail, result FROM overseer_command "
            "WHERE id = ?",
            (row_id,),
        ).fetchone()
        return dict(found) if found else None

    def upsert(self, kind, subject, value, since, expires):
        self.memos[kind, subject] = (json.dumps(value), since, expires)

    def read(self, kind):
        return {
            subject: (json.loads(value), since)
            for (k, subject), (value, since, expires) in self.memos.items()
            if k == kind and expires > self.now
        }

    def delete(self, kind, subject):
        self.memos.pop((kind, subject), None)

    @contextlib.contextmanager
    def connect(self):
        yield self

    @contextlib.contextmanager
    def cursor(self):
        yield self

    def execute(self, sql, args=()):
        self.last = self.db.execute(
            re.sub(r"%s", "?", sql).replace("%%", "%"), tuple(args)
        )

    def fetchone(self):
        found = self.last.fetchone()
        return dict(found) if found else None

    # what the world does
    def end_walk(self, status=ARRIVED, body=None, detail=""):
        self.db.execute(
            "UPDATE overseer_command SET status = ?, result = ?, detail = ?, "
            "updated_at = ? WHERE status = ?",
            (status, body or result(), detail, self.now, WALKING),
        )

    def stand(self, x, y, continent=0, health=100, age=0, combat=0):
        self.db.execute("DELETE FROM overseer_snapshot")
        self.db.execute(
            "INSERT INTO overseer_snapshot VALUES (?, ?, ?, ?, ?, ?, ?)",
            (NAME, continent, x, y, health, combat, self.now - age),
        )

    def commands(self):
        return [
            r["command"]
            for r in self.db.execute("SELECT command FROM overseer_command ORDER BY id")
        ]


class Process:
    """One life of the bridge's guild job runner, over a Realm."""

    def __init__(self, realm):
        self.realm = realm
        # Only what the runner reads: the discord stub cannot build a client.
        self.bridge = bridge.Bridge.__new__(bridge.Bridge)
        self.bridge._job_steps = {}
        self.bridge._mail_walk_tasks = set()
        self.bridge._job_walks_unsupported = {}
        self.bridge._class_use_streaks = classuse.RefusalStreaks()
        self.bridge._retry_held = mock.AsyncMock(return_value=False)

    @contextlib.contextmanager
    def patched(self):
        realm = self.realm

        async def soon(_seconds):
            await _REAL_SLEEP(0)

        with (
            mock.patch.object(bridge, "_insert_corps_row", realm.insert),
            mock.patch.object(bridge, "_command_answer", realm.answer),
            mock.patch.object(bridge, "_memo_upsert", realm.upsert),
            mock.patch.object(bridge, "_memo_read", realm.read),
            mock.patch.object(bridge, "_memo_delete", realm.delete),
            mock.patch.object(bridge, "_connect", realm.connect),
            mock.patch.object(bridge.asyncio, "sleep", soon),
            mock.patch.object(bridge.time, "time", lambda: realm.now),
            mock.patch.object(bridge, "_cross_slots_now", a_free_boat),
        ):
            yield

    async def _until(self, done):
        for _ in range(4000):
            if done():
                return
            await _REAL_SLEEP(0.0005)
        raise AssertionError("the bridge never got there: %s" % self.realm.commands())

    def stopped_after(self, step, rows):
        """Run `step` until `rows` rows are written, then stop like a deploy."""

        async def life():
            task = asyncio.create_task(self.bridge._run_job_step(step, CAP))
            await self._until(lambda: len(self.realm.commands()) >= rows)
            # Let the walk's memo land with its row; a deploy that falls between
            # the two is ARestartBetweenTheWalkAndItsMemo below.
            await _REAL_SLEEP(0.01)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        with self.patched():
            asyncio.run(life())

    def started(self, during=None, stop_early=False):
        """Start the bridge and run what it carries on to its end."""

        async def life():
            await self.bridge._resume_job_walks_once()
            self.held = set(self.bridge._job_steps)
            tasks = list(self.bridge._mail_walk_tasks)
            if stop_early:
                await _REAL_SLEEP(0.01)
                for task in tasks:
                    task.cancel()
            if during is not None:
                await _REAL_SLEEP(0.01)
                during()
            await asyncio.gather(*tasks, return_exceptions=stop_early)

        with self.patched():
            asyncio.run(asyncio.wait_for(life(), 20))
        return self


def setUpModule():
    """A thread that hangs cannot be cancelled: end the run with every stack."""
    faulthandler.dump_traceback_later(LIMIT_SECONDS, exit=True)


def tearDownModule():
    faulthandler.cancel_dump_traceback_later()


class Case(unittest.TestCase):
    def setUp(self):
        self.realm = Realm(self)

    def cut(self, step=None, rows=1):
        Process(self.realm).stopped_after(step or attune(), rows)

    def start(self, **how):
        return Process(self.realm).started(**how)

    def takes(self):
        return self.realm.commands().count("take quest:7848")


class AWalkUnderWay(Case):
    def test_it_arrives_after_the_start_and_gets_its_row_once(self):
        self.cut()
        self.assertEqual(self.takes(), 0)
        self.start(during=self.realm.end_walk)
        self.assertEqual(self.takes(), 1)
        self.assertEqual(len(self.realm.commands()), 2)

    def test_the_member_is_held_until_the_step_ends(self):
        self.cut()
        process = self.start(during=self.realm.end_walk)
        self.assertEqual(process.held, {NAME})
        self.assertEqual(process.bridge._job_steps, {})

    def test_a_second_restart_before_it_arrives_still_gives_one_row(self):
        self.cut()
        self.start(stop_early=True)
        self.assertEqual(self.takes(), 0)
        self.start(during=self.realm.end_walk)
        self.start()
        self.assertEqual(self.takes(), 1)

    def test_a_walk_that_does_not_arrive_gets_no_row(self):
        self.cut()
        self.start(
            during=lambda: self.realm.end_walk(ENDED, result("refused"), "no road")
        )
        self.start()
        self.assertEqual(self.takes(), 0)

    def test_both_passes_that_start_steps_carry_the_walks_on_first(self):
        """Neither may plan a new step for a member whose walk is still held."""
        for loop, begins in (
            ("_quester_loop", "_quester_once"),
            ("_guild_jobs_loop", "_guild_jobs_once"),
        ):
            with self.subTest(loop=loop):
                order = []
                owner = mock.Mock()
                owner.wait_until_ready = mock.AsyncMock()
                owner.is_closed.side_effect = [False, True]
                for name in ("_resume_job_walks_once", begins):
                    setattr(
                        owner,
                        name,
                        mock.AsyncMock(
                            side_effect=functools.partial(order.append, name)
                        ),
                    )
                owner._boats_first = mock.AsyncMock()
                owner._read_class_book_ahead = mock.AsyncMock()
                owner._for_other_families = mock.AsyncMock()
                owner._sleep_until_next_pass = mock.AsyncMock()
                with (
                    mock.patch.object(bridge.asyncio, "sleep", mock.AsyncMock()),
                    mock.patch.object(bridge, "_mark_pass_completed", create=True),
                ):
                    asyncio.run(getattr(bridge.Bridge, loop)(owner))
                self.assertEqual(order, ["_resume_job_walks_once", begins])

    def test_an_error_nobody_foresaw_stops_neither_loop(self):
        """Both loops wait on the resume, so what it raises must not end them."""
        ran = []

        async def life():
            owner = bridge.Bridge.__new__(bridge.Bridge)
            owner._resume_job_walks = mock.AsyncMock(side_effect=RuntimeError("odd"))
            owner.wait_until_ready = mock.AsyncMock()
            owner._for_other_families = mock.AsyncMock()
            owner._sleep_until_next_pass = mock.AsyncMock()
            for loop, begins in (
                ("_quester_loop", "_quester_once"),
                ("_guild_jobs_loop", "_guild_jobs_once"),
            ):
                owner.is_closed = mock.Mock(side_effect=[False, True])
                setattr(
                    owner,
                    begins,
                    mock.AsyncMock(side_effect=functools.partial(ran.append, begins)),
                )
                await getattr(owner, loop)()

        with (
            mock.patch.object(bridge.asyncio, "sleep", mock.AsyncMock()),
            mock.patch.object(bridge, "_class_book"),
            mock.patch.object(bridge, "_mark_pass_completed"),
            self.assertLogs(bridge.log, "ERROR") as logged,
        ):
            asyncio.run(life())
        self.assertEqual(ran, ["_quester_once", "_guild_jobs_once"])
        self.assertIsInstance(logged.records[0].exc_info[1], RuntimeError)

    def test_the_two_passes_carry_a_walk_on_once_between_them(self):
        self.cut()
        self.realm.end_walk()
        process = Process(self.realm)

        async def life():
            await asyncio.gather(
                process.bridge._resume_job_walks_once(),
                process.bridge._resume_job_walks_once(),
            )
            await process.bridge._resume_job_walks_once()
            await asyncio.gather(*process.bridge._mail_walk_tasks)

        with process.patched():
            asyncio.run(asyncio.wait_for(life(), 20))
        self.assertEqual(self.takes(), 1)


class AWalkThatArrivedWhileTheBridgeWasDown(Case):
    def setUp(self):
        super().setUp()
        self.cut()
        self.realm.end_walk()

    def let_go(self, words):
        with self.assertLogs(bridge.log, "INFO") as logged:
            self.start()
        said = [line for line in logged.output if "is let go" in line]
        self.assertEqual(len(said), 1, logged.output)
        self.assertIn(words, said[0])
        self.assertEqual(self.takes(), 0)
        # And it is not looked at again.
        self.assertEqual(self.realm.read(jobwalks.KIND), {})

    def test_the_member_still_stands_there_and_gets_its_row(self):
        self.start()
        self.assertEqual(self.takes(), 1)

    def test_a_restart_after_the_row_makes_no_second_one(self):
        self.start()
        self.start()
        self.assertEqual(self.takes(), 1)

    def test_a_next_row_already_in_the_log_makes_no_second_one(self):
        self.realm.insert(NAME, attune().rows[0])
        with self.assertLogs(bridge.log, "INFO"):
            self.start()
        self.assertEqual(self.takes(), 1)

    def test_a_member_that_moved_on_is_let_go_with_one_line(self):
        self.realm.stand(-7400.0, -1039.0)
        self.let_go("moved on")

    def test_the_same_spot_on_another_map_is_not_there(self):
        self.realm.stand(-7508.0, -1039.0, continent=1)
        self.let_go("moved on")

    def test_a_dead_member_is_let_go(self):
        self.realm.stand(-7508.0, -1039.0, health=0)
        self.let_go("dead")

    def test_a_position_from_before_the_arrival_is_not_trusted(self):
        self.realm.stand(-7508.0, -1039.0, age=30)
        self.let_go("no position")

    def test_a_member_on_another_guild_job_is_let_go(self):
        self.realm.insert(NAME, row("job", "cross-to-map map:1", "classquest-cross"))
        self.let_go("another guild job")

    def test_a_chat_line_is_not_another_guild_job(self):
        self.realm.insert(
            NAME, guildcorps.Row("chat", "On my way.", "", "overseer:guildsocial")
        )
        self.start()
        self.assertEqual(self.takes(), 1)

    def test_a_walk_older_than_a_step_may_run_is_forgotten(self):
        self.realm.now += 2701
        self.start()
        self.assertEqual(self.takes(), 0)


class AWalkThatEndedWhileTheBridgeWasDown(Case):
    def test_one_that_did_not_arrive_is_let_go(self):
        self.cut()
        self.realm.end_walk(ENDED, result("refused"), "no road")
        with self.assertLogs(bridge.log, "INFO") as logged:
            self.start()
        self.assertTrue(any("no road" in line for line in logged.output))
        self.assertEqual(len(self.realm.commands()), 1)


class ARestartBetweenTheWalkAndItsMemo(Case):
    def test_the_walk_is_lost_and_never_doubled(self):
        self.cut()
        self.realm.memos.clear()
        self.realm.end_walk()
        self.start()
        self.assertEqual(self.takes(), 0)


class ARestartAfterTheNextRow(Case):
    def test_the_memo_is_gone_before_the_row_is_written(self):
        """Stopped between the two, the row is lost; it is never written twice."""
        seen = []
        insert = self.realm.insert

        def watched(holder, asked):
            if not asked.command.startswith("walk-to-"):
                seen.append(self.realm.read(jobwalks.KIND))
            return insert(holder, asked)

        self.realm.insert = watched
        self.cut()
        self.start(during=self.realm.end_walk)
        self.assertEqual(seen, [{}])


class AWalkInsideTheRows(Case):
    """A supply trip's walk is one of its rows: sell, walk, buy, buy."""

    def trip(self):
        return step_of(
            "supply",
            ("buy", "walk-to-vendor item:8766 max:20000"),
            ("buy", "entry:8766 count:20 max:900"),
            ("buy", "entry:4599 count:20 max:900"),
            walk="",
        )

    def test_only_the_rows_after_the_walk_are_written(self):
        self.cut(self.trip())
        self.realm.end_walk(body=result(place="vendor"))
        self.start()
        self.start()
        self.assertEqual(self.realm.commands(), [r.command for r in self.trip().rows])

    def test_with_no_restart_nothing_is_left_behind(self):
        process = Process(self.realm)

        async def life():
            task = asyncio.create_task(process.bridge._run_job_step(self.trip(), CAP))
            await process._until(lambda: self.realm.commands())
            self.realm.end_walk(body=result(place="vendor"))
            await task

        with process.patched():
            asyncio.run(asyncio.wait_for(life(), 20))
        self.assertEqual(self.realm.commands(), [r.command for r in self.trip().rows])
        self.assertEqual(self.realm.memos, {})


# Every kind of guild job with a row after its walk, as #4458's count found them
# in the command log: the kind, where it walks, and the row after the walk.
SPAWN = "walk-to-spawn creature:3328 near:12 max:20000"
VENDOR = "walk-to-vendor any max:20000"
SECOND_HALVES = (
    ("quester", SPAWN, "quest", "turnin quest:5405"),
    ("classquest", SPAWN, "quest", "take quest:1787"),
    ("seat-bank", SPAWN, "bank", "deposit guid:7"),
    ("quester-sell-bank", SPAWN, "bank", "deposit guid:7"),
    (
        "supply",
        "walk-to-vendor item:8766 max:20000",
        "buy",
        "entry:8766 count:20 max:900",
    ),
    ("classquest-cross", SPAWN, "job", "cross-to-map map:1"),
    ("attune", SPAWN, "quest", "take quest:7848"),
    ("room", VENDOR, "sell", "guid:7"),
    ("sell", VENDOR, "sell", "guid:7"),
    ("collect", "walk-to-mailbox max:20000", "mail", "take mail:9 item:7"),
    ("gear", "walk-to-vendor item:12 max:20000", "buy", "entry:12 count:1 max:900"),
    ("seat-sell", VENDOR, "sell", "guid:7"),
    ("quester-sell", VENDOR, "sell", "guid:7"),
    ("bag", "walk-to-vendor item:4500 max:20000", "buy", "entry:4500 count:1 max:900"),
    ("level-bind", SPAWN, "bind", "here"),
    ("level-orb", SPAWN, "job", "use-gameobject 184503"),
    ("hunterpet", SPAWN, "quest", "use-spell-on creature:5857 spell:1515"),
    (
        "post",
        "walk-to-mailbox max:20000",
        "mail",
        "send item:7 subject:Guild materials",
    ),
    ("mount", VENDOR, "buy", "entry:5665 count:1 max:900"),
    ("classreagents", VENDOR, "buy", "entry:17030 count:5 max:900"),
    ("tool", VENDOR, "buy", "entry:2901 count:1 max:900"),
)


class EveryKindWithASecondHalf(unittest.TestCase):
    def test_each_is_carried_on_in_either_shape(self):
        for action, walk, kind, command in SECOND_HALVES:
            for ahead in (True, False):
                with self.subTest(action=action, ahead=ahead):
                    realm = Realm(self)
                    if ahead:
                        step = step_of(action, (kind, command), walk=walk)
                    else:
                        step = step_of(action, ("job", walk), (kind, command), walk="")
                    Process(realm).stopped_after(step, 1)
                    place = walk.split()[0][len("walk-to-") :]
                    realm.end_walk(body=result(place=place))
                    Process(realm).started()
                    Process(realm).started()
                    self.assertEqual(realm.commands(), [walk, command])

    def test_a_walk_with_nothing_after_it_is_not_kept(self):
        realm = Realm(self)
        Process(realm).stopped_after(step_of("level"), 1)
        self.assertEqual(realm.memos, {})

    def test_a_step_that_summons_its_giver_is_not_kept(self):
        realm = Realm(self)
        with mock.patch.object(questers, "summons_npc", return_value=True):
            Process(realm).stopped_after(
                step_of("quester", ("job", "use-item 1"), ("quest", "take quest:5")), 1
            )
        self.assertEqual(realm.memos, {})


class TheMemo(unittest.TestCase):
    def test_it_carries_the_step_through_json(self):
        sale = vendorsale.Sale("guid:7", "Linen Cloth", 3, 39)
        step = guildcorps.Step(
            NAME,
            "sell",
            7,
            "sells",
            rows=(row("sell", "guid:7", "sell"),),
            walk=row("buy", VENDOR, "sell-walk"),
            repeat=2,
            goal="a vendor",
            sales=(sale,),
        )
        value = json.loads(
            json.dumps(jobwalks.value(step, step.walk, step.rows, 9, CAP))
        )
        self.assertEqual(jobwalks.held(NAME, value), jobwalks.Held(step, 9, CAP))

    def test_one_of_another_shape_is_let_go(self):
        for bad in ({}, [], {"walk_id": 9}, {"walk_id": "x", "cap": 1}):
            with self.subTest(bad=bad):
                self.assertIsNone(jobwalks.held(NAME, bad))


if __name__ == "__main__":
    unittest.main()
