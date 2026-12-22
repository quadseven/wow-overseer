"""How each pass of the bridge last ended is kept, said and served (#4472).

The loops here are the bridge's own, run on an event loop that skips its sleeps.
The store's SQL runs over SQLite. Expected counts, lines and fields come from the
ticket's acceptance criteria unless a comment names another source."""

import ast
import asyncio
import contextlib
import inspect
import json
import logging
import pathlib
import selectors
import sqlite3
import sys
import time
import types
import unittest
from datetime import datetime, timezone
from unittest import mock

import guildjobs
import memberloop
import passrecord
import questtickets
import readtimeout
import weaponskill
from _stub_modules import PYMYSQL, fresh_import
from apiv2 import passes as endpoint
from passrecord import Outcome

ROOT = pathlib.Path(__file__).resolve().parent.parent
JOBS = ("_guild_jobs_loop", "guild jobs")


def _import_bridge():
    discord = types.ModuleType("discord")
    discord.Client = type("Client", (), {"__init__": lambda self, *a, **k: None})
    discord.Intents = types.SimpleNamespace(default=types.SimpleNamespace)
    discord.AllowedMentions = types.SimpleNamespace(none=lambda: None)
    return fresh_import("bridge", discord=discord, pymysql=PYMYSQL)


bridge = _import_bridge()
Boom = bridge.pymysql.err.OperationalError


def at(clock: str) -> float:
    """A UTC time of the day the ticket was written."""
    day = datetime.fromisoformat("2026-12-22T%s:00" % clock)
    return day.replace(tzinfo=timezone.utc).timestamp()


# --------------------------------------------------------------------- the store


class Cursor:
    """A MySQL cursor's calls, over SQLite."""

    def __init__(self, store):
        self.store, self.cur = store, store.db.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    @staticmethod
    def _sql(sql):
        if "ON DUPLICATE KEY" in sql:
            sql = sql.split(" ON DUPLICATE KEY")[0].replace(
                "INSERT", "INSERT OR REPLACE"
            )
        return sql.replace("%s", "?")

    def execute(self, sql, params=()):
        self.cur.execute(self._sql(sql), params)

    def executemany(self, sql, rows):
        self.store.writes += 1
        self.cur.executemany(self._sql(sql), rows)

    def fetchall(self):
        names = [c[0] for c in self.cur.description]
        return [dict(zip(names, row, strict=True)) for row in self.cur.fetchall()]


class Store:
    """overseer_bridge_memo, and whether it answers."""

    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute(
            "CREATE TABLE overseer_bridge_memo (kind, subject, value, since,"
            " expires, PRIMARY KEY (kind, subject))"
        )
        self.down = False
        self.tries = self.writes = 0

    def connect(self):
        self.tries += 1
        if self.down:
            raise Boom(2003, "Can't connect to MySQL server on 'db.internal'")
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def cursor(self):
        return Cursor(self)

    def rows(self):
        cur = self.cursor()
        cur.execute(passrecord.ROWS_SQL, (passrecord.KIND,))
        return cur.fetchall()


async def _guild_jobs_loop():
    """Stands for the pass by its name."""


async def _mail_loop():
    """Stands for the pass by its name."""


class Kept(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        self.now = at("03:40")
        self.start()

    def start(self, loops=(_guild_jobs_loop, _mail_loop)):
        """A bridge start: a new record over the same store."""
        self.record = passrecord.Record(
            logging.getLogger("wow-overseer"),
            lambda job, *args: job(*args),
            self.store.connect,
            lambda: "Grug",
            clock=lambda: self.now,
        )
        for loop in loops:
            self.record.watched(loop)

    def told(self, when, error=None, family="Zug", **more):
        """One run of the job pass ends; the WARNING lines it gave."""
        self.now = when if isinstance(when, float) else at(when)
        with self.lines() as lines:
            self.record.tell(Outcome(*JOBS, family, error, **more))
        return lines

    @contextlib.contextmanager
    def lines(self):
        lines = []

        class Heard(logging.Handler):
            def emit(self, record):
                lines.append((record.levelname, record.getMessage()))

        heard = Heard()
        log = logging.getLogger("wow-overseer")
        log.addHandler(heard)
        try:
            yield lines
        finally:
            log.removeHandler(heard)

    def shown(self, family="Zug"):
        """The job pass's entry as the endpoint serves it."""
        (entry,) = [
            e
            for e in passrecord.report(self.store.rows())
            if e["loop"] == JOBS[0] and e["family"] == family
        ]
        return entry


class ThreeInARow(Kept):
    def test_the_four_failures_of_the_morning_say_one_line_and_one_more_after(self):
        # #4472: four runs failed between 04:25 and 05:49; the fix was live at 07:10.
        self.assertEqual(self.told("03:40"), [])
        error = "FrozenInstanceError: cannot assign to field"
        self.assertEqual(self.told("04:25", error), [])
        self.assertEqual(self.told("04:53", error), [])
        ((level, line),) = self.told("05:21", error)
        self.assertEqual(level, "WARNING")
        for part in ("guild jobs for family Zug", "3 runs", error):
            self.assertIn(part, line)
        self.assertIn("2026-12-22 03:40:00 UTC", line)
        self.assertEqual(self.told("05:49", error), [])
        self.assertEqual(self.shown()["failures_in_a_row"], 4)
        ((level, line),) = self.told("07:10")
        self.assertEqual(level, "WARNING")
        self.assertIn("finished again after 4 failed runs", line)
        self.assertEqual(self.told("07:40"), [])
        entry = self.shown()
        self.assertEqual(entry["failures_in_a_row"], 0)
        self.assertEqual(entry["last_success"], at("07:40"))

    def test_two_failures_and_a_finish_say_nothing(self):
        for when, error in (("04:00", "x"), ("04:10", "x"), ("04:20", None)):
            self.assertEqual(self.told(when, error), [])

    def test_one_family_failing_and_another_not_are_two_entries(self):
        self.told("04:25", "KeyError: 'spot'")
        self.told("04:26", family="Tug")
        self.told("04:27", "KeyError: 'spot'")
        self.assertEqual(self.shown("Zug")["failures_in_a_row"], 2)
        self.assertIsNone(self.shown("Zug")["last_success"])
        self.assertEqual(self.shown("Tug")["failures_in_a_row"], 0)
        self.assertEqual(self.shown("Tug")["last_success"], at("04:26"))


class ARestart(Kept):
    def test_the_count_and_the_last_finish_go_on(self):
        self.told("03:40")
        self.told("04:25", "x")
        self.told("04:53", "x")
        self.start()
        ((_, line),) = self.told("05:21", "x")
        self.assertIn("3 runs", line)
        self.assertIn("2026-12-22 03:40:00 UTC", line)
        self.start()
        self.assertEqual(self.told("05:49", "x"), [], "said again after a restart")
        self.assertEqual(self.shown()["failures_in_a_row"], 4)

    def test_a_store_that_answers_late_still_gives_the_earlier_count(self):
        self.told("03:40")
        self.told("04:25", "x")
        self.start()
        self.store.down = True
        self.told("04:53", "x")
        self.store.down = False
        ((_, line),) = [
            said for said in self.told("05:21", "x") if "in a row" in said[1]
        ]
        self.assertIn("3 runs", line)
        self.assertIn("2026-12-22 03:40:00 UTC", line)

    def test_a_pass_that_never_ran_is_listed_and_one_that_is_gone_is_not(self):
        self.told("03:40")
        names = [e["pass"] for e in passrecord.report(self.store.rows())]
        self.assertEqual(names[:2], ["guild jobs", "mail"])  # own entries, never ran
        self.start(loops=[_guild_jobs_loop])
        self.told("04:10")
        names = {e["pass"] for e in passrecord.report(self.store.rows())}
        self.assertEqual(names, {"guild jobs"})

    def test_a_row_this_build_cannot_read_is_dropped_and_stops_nothing(self):
        for value in ("no json", "[]", '{"loop": "_guild_jobs_loop"}'):
            with self.subTest(value=value):
                self.store.db.execute(
                    "INSERT OR REPLACE INTO overseer_bridge_memo VALUES (?, ?, ?, 0, 0)",
                    (passrecord.KIND, "bad", value),
                )
                passrecord.report(self.store.rows())
                self.start()
                self.assertIn("bad row, bad", self.told("04:10")[0][1])
                self.assertNotIn("bad", {r["subject"] for r in self.store.rows()})


class Parts(Kept):
    def part(self, name, error="KeyError: 'spot'"):
        return {"member " + name: ("%s is left out" % name, name, error)}

    def test_a_member_left_out_is_listed_by_name_and_cleared_by_a_run_with_it(self):
        self.told("04:00", parts=self.part("Aa"))
        entry = self.shown()
        self.assertEqual(entry["failures_in_a_row"], 0)
        (part,) = entry["parts"]
        self.assertEqual(part["member"], "Aa")
        self.assertEqual(part["failures_in_a_row"], 1)
        self.assertEqual(part["last_error"], "KeyError: 'spot'")
        self.told("04:20")
        self.assertEqual(self.shown()["parts"], [])

    def test_a_failed_run_clears_no_part(self):
        self.told("04:00", parts=self.part("Aa"))
        self.told("04:20", "x")
        self.assertEqual(len(self.shown()["parts"]), 1)

    def test_a_guild_left_out_three_times_is_one_line_with_five_names(self):
        # The design's limit: at most five parts are named in one line.
        guild = {}
        for i in range(80):
            guild.update(self.part("Member%02d" % i))
        self.assertEqual(self.told("04:00", parts=guild), [])
        self.assertEqual(self.told("04:20", parts=guild), [])
        ((level, line),) = self.told("04:40", parts=guild)
        self.assertEqual(level, "WARNING")
        self.assertIn("80 part(s)", line)
        self.assertEqual(line.count("is left out"), 5)
        self.assertIn("and 75 more", line)
        self.assertEqual(self.told("05:00", parts=guild), [])
        ((_, line),) = self.told("05:20")
        self.assertEqual(line.count("is left out"), 5)

    def test_the_parts_kept_have_a_limit(self):
        for run in range(5):
            many = {}
            for i in range(60):
                many.update(self.part("R%dM%d" % (run, i), "E" * 200))
            self.told(at("04:00") + 60 * run, "x", parts=many)
        self.assertLessEqual(len(self.shown()["parts"]), passrecord.MAX_PARTS)
        for row in self.store.rows():  # the column is a TEXT
            self.assertLess(len(row["value"].encode()), 65_535)


class TheStoreFails(Kept):
    def test_a_failed_write_is_logged_and_the_next_one_waits(self):
        self.told("03:40")
        self.store.down = True
        ((level, line),) = self.told("04:25", "x")
        self.assertEqual(level, "ERROR")
        self.assertIn("could not be written", line)
        tries = self.store.tries
        self.assertEqual(self.told(at("04:25") + 30, "x"), [])
        self.assertEqual(self.store.tries, tries, "asked again inside the wait")
        self.store.down = False
        lines = self.told(at("04:25") + 61, "x")
        self.assertIn("3 runs in a row", lines[0][1])
        self.assertEqual(self.shown()["failures_in_a_row"], 3)

    def test_the_warning_does_not_need_the_store(self):
        self.store.down = True
        said = [self.told(t, "x") for t in ("04:00", "04:20", "04:40")]
        self.assertTrue(any("3 runs in a row" in line for _, line in said[2]))

    def test_a_writer_that_takes_no_job_costs_the_pass_nothing(self):
        def closed(*job):
            raise RuntimeError("cannot schedule new futures after shutdown")

        self.record._submit = closed
        ((level, line),) = self.told("04:00")
        self.assertEqual(level, "ERROR")
        self.assertIn("was not recorded", line)

    def test_fast_loops_share_one_write_in_fifteen_seconds(self):
        # The design's limit: one write at most every 15 seconds.
        for second in range(0, 60, 2):
            self.told(at("04:00") + second)
        self.assertEqual(self.store.writes, 4)


# ------------------------------------------------------------- the bridge's loops


class _Skips(selectors.DefaultSelector):
    """A selector that does not wait for a timer: it moves the clock."""

    skipped = 0.0

    def select(self, timeout=None):
        if timeout:
            self.skipped += timeout
            timeout = 0
        return super().select(timeout)


def run_fast(main):
    """asyncio.run for `main(clock)`, every sleep over at once."""
    selector = _Skips()
    loop = asyncio.SelectorEventLoop(selector)
    loop.time = lambda: time.monotonic() + selector.skipped
    try:
        return loop.run_until_complete(main(loop.time))
    finally:
        loop.close()


# Before a loop's first cycle, or a wait: none of them is the loop's work.
QUIET = {
    "_resume_job_walks_once",
    "_read_class_book_ahead",
    "_for_other_families",
    "_economy_for_every_family",
}
WAITS = {"wait_until_ready", "_sleep_until_next_pass", "_wait_out_craft_cycle"}
# Its step is awaited outside a try, so an error there ends the pass (#1850).
DIES = {"_town_passing_loop"}

SWITCHES = {
    "TEAM_SYNC": "on",
    "RETIRE": "on",
    "QUESTERS": "on",
    "GUILD_RANKS": "on",
    memberloop.ENV_SWITCH: "a guild",
}


def _steps(loop) -> list:
    """The bridge's own coroutines a loop's code names, its waits left out."""
    return [
        name
        for name in loop.__code__.co_names
        if inspect.iscoroutinefunction(getattr(bridge.Bridge, name, None))
        and name not in WAITS
    ]


@contextlib.contextmanager
def _switched_on(work, in_thread):
    """What single loops need before they work at all."""

    async def step(*args, **kwargs):
        await asyncio.sleep(0)  # a real step waits for something
        return work()

    async def to_thread(fn, *args, **kwargs):
        if getattr(fn, "__name__", "") == "_quest_tickets_first_delay":
            return 0.0
        return in_thread()

    with (
        mock.patch.dict("os.environ", SWITCHES),
        mock.patch.object(asyncio, "to_thread", to_thread),
        mock.patch.object(bridge, "RUN_REPORT_CHANNEL_ID", "1"),
        mock.patch.object(bridge, "CHAT_CHANNEL_ID", "1"),
        mock.patch.object(bridge, "_RIDERS", {"Aa": 1}),
        mock.patch.object(bridge, "_team_sync_on", lambda: True),
        mock.patch.object(bridge, "_retire_on", lambda: True),
        mock.patch.object(questtickets, "client_from_env", lambda *a, **k: object()),
        mock.patch.object(weaponskill.WeaponSkillPass, "run_once", step),
    ):
        yield step


def outcomes_of(name, work, count=3, client=None, in_thread=None):
    """The first `count` outcomes of the bridge's loop `name`, each a pair of
    the loop clock and the Outcome, with `work` as every step it awaits. A loop
    whose sleep the wrapper did not see is an error: its runs are told a cycle
    late, and a restart in between loses them."""
    told, unseen = [], []
    start = passrecord.Run.start

    def starts(run):
        if run._open and run._worked and not run._slept:
            unseen.append(run.loop)
        start(run)

    async def main(clock):
        enough = asyncio.Event()
        me = client or bridge.HeadlessBridge(frozenset())
        me._pending = {1: None}
        me._guild_run_recovered = asyncio.Event()
        me._guild_run_recovered.set()

        def tell(_record, outcome):
            told.append((clock(), outcome))
            if len(told) >= count:
                enough.set()

        with (
            _switched_on(work, in_thread or work) as step,
            mock.patch.object(passrecord.Record, "tell", tell),
            mock.patch.object(passrecord.Run, "start", starts),
        ):
            for part in _steps(getattr(type(me), name)):
                quiet = mock.AsyncMock(return_value=None)
                setattr(me, part, quiet if part in QUIET else step)
            (watched,) = me._recorded([getattr(me, name)])
            task = asyncio.ensure_future(watched())
            seen = asyncio.ensure_future(enough.wait())
            # Ten days of the loop's clock: longer than any loop's three cycles.
            await asyncio.wait(
                {task, seen}, timeout=864_000, return_when=asyncio.FIRST_COMPLETED
            )
            for waiting in (task, seen):
                waiting.cancel()
            await asyncio.gather(task, seen, return_exceptions=True)

    level = bridge.log.level
    bridge.log.setLevel(logging.ERROR)
    try:
        with mock.patch.object(logging, "lastResort", None):
            run_fast(main)
    finally:
        bridge.log.setLevel(level)
        logging.getLogger().removeHandler(passrecord.TAP)
    if unseen:
        raise AssertionError("no rest seen in %s: is its wait in `rests`?" % name)
    return told[:count]


def boom():
    raise Boom(2013, "Lost connection")


class EveryLoopIsCovered(unittest.TestCase):
    def test_every_pass_whose_work_raises_is_recorded_as_failed(self):
        """A new loop is in PASSES or it never starts (test_headless_bridge). One
        that hides its error, or that rests where the wrapper cannot see it,
        fails here."""
        self.assertGreater(len(bridge.PASSES), 60)
        for entry in bridge.PASSES:
            with self.subTest(loop=entry.name):
                told = [o for _, o in outcomes_of(entry.name, boom)]
                if entry.name in DIES:
                    self.assertEqual([o.ended for o in told], [True])
                else:
                    self.assertEqual([o.ended for o in told], [False] * 3)
                for outcome in told:
                    self.assertIn("Lost connection", outcome.error or "nothing")
                    self.assertEqual(outcome.loop, entry.name)

    def test_every_pass_made_of_steps_that_work_is_recorded_as_finished(self):
        seen = 0
        for entry in bridge.PASSES:
            loop = getattr(bridge.Bridge, entry.name)
            if "to_thread" in loop.__code__.co_names:
                continue  # its own code reads what this test does not have
            seen += 1
            with self.subTest(loop=entry.name):
                told = [o for _, o in outcomes_of(entry.name, lambda: None)]
                self.assertEqual([o.error for o in told], [None] * 3)
        self.assertGreater(seen, 40)

    def test_a_loop_that_hides_its_error_would_be_found(self):
        class Hides(bridge.HeadlessBridge):
            async def _mail_loop(self):
                while not self.is_closed():
                    with contextlib.suppress(Exception):
                        await self._mail_once()
                    await asyncio.sleep(1)

        told = outcomes_of("_mail_loop", boom, client=Hides(frozenset()))
        self.assertEqual([o.error for _, o in told], [None] * 3)

    def test_a_run_is_told_when_the_loop_goes_to_sleep_not_a_cycle_later(self):
        # The mail loop sleeps 300 s, runs, and sleeps 600 s (MAIL_CYCLE_SECONDS).
        started = time.monotonic()
        told = outcomes_of("_mail_loop", lambda: None, count=2)
        first, second = (when - started for when, _ in told)
        self.assertAlmostEqual(first, 300, delta=30)
        self.assertAlmostEqual(second, 900, delta=60)

    def test_a_loop_that_returns_is_over_and_has_not_failed(self):
        with mock.patch.object(questtickets, "client_from_env", lambda *a, **k: None):
            record, told = _recorder()

            async def main(_clock):
                me = bridge.HeadlessBridge(frozenset())
                await record.watched(me._quest_tickets_loop)()

            run_fast(main)
        (outcome,) = told
        self.assertEqual((outcome.ended, outcome.error), (True, None))

    def test_every_fan_out_over_the_families_opens_a_run_for_each(self):
        tree = ast.parse((ROOT / "bridge.py").read_text(encoding="utf-8"))
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef):
                text = ast.unparse(node)
                if "passrecord.family(" in text:
                    found.add(node.name)
        self.assertEqual(found, passrecord.FAN_OUTS)


def _recorder(**more):
    """A record whose outcomes are kept in a list."""
    told = []
    record = passrecord.Record(
        logging.getLogger("wow-overseer"),
        lambda _job, outcome: told.append(outcome),
        None,
        None,
        **more,
    )
    return record, told


class Tapped(unittest.TestCase):
    """The log handler is on while a test's loop runs."""

    def setUp(self):
        self.log = logging.getLogger("wow-overseer")
        root = logging.getLogger()
        quiet = logging.NullHandler()
        for handler in (passrecord.TAP, quiet):
            root.addHandler(handler)
            self.addCleanup(root.removeHandler, handler)

    def outcomes(self, body, cycles=1):
        """What a loop with `body` in its cycle tells in `cycles` cycles."""
        record, told = _recorder()
        left = [cycles]

        def is_closed():
            left[0] -= 1
            return left[0] < 0

        closed = record.counted(is_closed)

        async def _mail_loop():
            while not closed():
                await body()
                await asyncio.sleep(600)

        run_fast(lambda _clock: record.watched(_mail_loop)())
        return [o for o in told if not o.ended]


class FamiliesAndMembers(Tapped):
    def test_the_fan_out_gives_each_family_its_own_outcome(self):
        me = bridge.HeadlessBridge(frozenset())
        cohorts = [types.SimpleNamespace(key=k) for k in ("Zug", "Tug")]

        async def step(cohort):
            if cohort.key == "Zug":
                raise KeyError("spot")

        async def body():
            await me._for_other_families("guild jobs", step)

        with (
            mock.patch.object(bridge, "_protected_guids", dict),
            mock.patch.object(bridge, "_other_cohorts", lambda own: cohorts),
        ):
            told = self.outcomes(body)
        by_family = {o.family: o for o in told}
        self.assertEqual(list(by_family), ["Zug", "Tug", ""])
        self.assertIn("KeyError: 'spot'", by_family["Zug"].error)
        self.assertIsNone(by_family["Tug"].error)
        self.assertIsNone(by_family[""].error)
        self.assertEqual(by_family[""].parts, {})

    def test_a_member_the_job_plan_leaves_out_is_a_part_with_its_name(self):
        state = types.SimpleNamespace(left_out=set(), steps=[], lines={})
        inputs = types.SimpleNamespace(hunts=None)

        async def body():
            with guildjobs._own_error_only("Aa", inputs, state):
                raise KeyError("spot")

        (outcome,) = self.outcomes(body)
        self.assertIsNone(outcome.error)
        ((what, member, error),) = outcome.parts.values()
        self.assertEqual((member, error), ("Aa", "KeyError: 'spot'"))
        self.assertIn("left out", what)

    def test_a_failure_a_step_catches_is_a_part_also_from_a_thread(self):
        def look():
            try:
                raise KeyError("spot")
            except KeyError:
                self.log.exception("queue: the pass for %s failed; retrying", "Zug")

        async def body():
            await asyncio.to_thread(look)

        (outcome,) = self.outcomes(body)
        self.assertIsNone(outcome.error)
        self.assertEqual(
            list(outcome.parts), ["queue: the pass for Zug failed; retrying"]
        )

    def test_a_read_timeout_said_in_one_line_counts(self):
        error = Boom(2013, "Lost connection to MySQL server during query (timed out)")
        error.read_name, error.read_seconds = "answered share rows", 10.0

        async def body():
            try:
                raise error
            except Boom:
                readtimeout.log_pass_failure(self.log, "questers", "pass failed")

        (outcome,) = self.outcomes(body)
        # Logged by `body`, not the loop, so it is a part: the caller's name is used.
        ((_, _, said),) = outcome.parts.values()
        self.assertIn("'answered share rows' read timed out", said)

    def test_a_warning_without_its_exception_is_not_counted(self):
        async def body():
            await asyncio.to_thread(self.log.warning, "tidy: no enabled roster")

        (outcome,) = self.outcomes(body)
        self.assertEqual((outcome.error, outcome.parts), (None, {}))

    def test_no_machine_is_named(self):
        said = passrecord.one_line(
            "Can't connect to MySQL server on 'db.internal' (timed out)\n"
            "Cannot connect to host llm.internal:8080 ssl:default "
            "HTTPConnectionPool(host='llm.internal', port=80) "
            "http://llm.internal/v1 192.0.2.7:3306"
        )
        for private in ("internal", "192.0.2.7", "\n"):
            self.assertNotIn(private, said)
        self.assertIn("timed out", said)


class TheHandler(Tapped):
    def test_it_never_raises_and_does_not_count_its_own_line(self):
        class Unprintable(Exception):
            def __str__(self):
                raise RuntimeError("no text")

        heard = []

        class Heard(logging.Handler):
            def emit(self, record):
                heard.append(record.msg)

        heard_by = Heard()
        self.log.addHandler(heard_by)
        self.addCleanup(self.log.removeHandler, heard_by)

        async def body():
            await asyncio.to_thread(int)
            try:
                raise Unprintable
            except Unprintable as error:
                # As log.exception calls it, without the root's own formatting.
                passrecord.TAP.handle(
                    self.log.makeRecord(
                        "wow-overseer",
                        logging.ERROR,
                        __file__,
                        1,
                        "x",
                        (),
                        (type(error), error, None),
                    )
                )

        (outcome,) = self.outcomes(body)
        self.assertEqual(heard, ["pass record: a failure could not be counted"])
        self.assertEqual((outcome.error, outcome.parts), (None, {}))

    def test_a_line_outside_a_pass_is_nobodys(self):
        self.log.error("x", exc_info=KeyError("spot"))
        self.assertIsNone(passrecord._RUN.get())


class TheWrapperChangesNothing(Tapped):
    def ended(self, loop, wrap, cancel_after=None):
        """How a task on `loop` ends, bare or wrapped: (cancelled, exception)."""
        record, told = _recorder()

        async def main(_clock):
            coro = (record.watched(loop) if wrap else loop)()
            task = asyncio.ensure_future(coro)
            if cancel_after is not None:
                await asyncio.sleep(cancel_after)
                task.cancel("stop")
            await asyncio.wait({task})
            if task.cancelled():
                return True, None
            return False, task.exception()

        return run_fast(main), told

    def test_a_cancelled_loop_is_cancelled_where_it_waits(self):
        for wait in ("sleep", "step", "thread"):
            for wrap in (False, True):
                with self.subTest(wait=wait, wrap=wrap):
                    met = []

                    async def step(met=met):
                        try:
                            await asyncio.Event().wait()
                        except asyncio.CancelledError as error:
                            met.append(error.args)
                            raise

                    async def loop(wait=wait, step=step, met=met):
                        try:
                            if wait == "sleep":
                                await asyncio.sleep(3600)
                            elif wait == "step":
                                await step()
                            else:
                                await asyncio.to_thread(time.sleep, 0.05)
                                await asyncio.sleep(3600)
                        finally:
                            met.append("cleaned up")

                    end, told = self.ended(loop, wrap, cancel_after=1)
                    self.assertEqual(end, (True, None))
                    self.assertEqual(met[-1], "cleaned up")
                    if wait == "step":
                        self.assertEqual(met[0], ("stop",))
                    self.assertEqual(told, [], "a cancel is no outcome")

    def test_a_loop_that_answers_a_cancel_goes_on(self):
        for wrap in (False, True):
            with self.subTest(wrap=wrap):
                went_on = []

                async def loop(went_on=went_on):
                    try:
                        await asyncio.sleep(3600)
                    except asyncio.CancelledError:
                        await asyncio.sleep(1)
                        went_on.append(True)

                end, _ = self.ended(loop, wrap, cancel_after=1)
                self.assertEqual((end, went_on), ((False, None), [True]))

    def test_the_error_that_ends_a_loop_reaches_the_done_callback(self):
        error = KeyError("spot")

        async def _mail_loop():
            await asyncio.sleep(1)
            raise error

        (_, bare), _ = self.ended(_mail_loop, False)
        (_, wrapped), told = self.ended(_mail_loop, True)
        self.assertIs(bare, error)
        self.assertIs(wrapped, error)
        self.assertTrue(told[0].ended)
        self.assertIn("KeyError: 'spot'", told[0].error)

        async def main(_clock):
            record, _ = _recorder()
            task = asyncio.ensure_future(record.watched(_mail_loop)())
            await asyncio.wait({task})
            with self.assertLogs("wow-overseer", "ERROR") as said:
                bridge.HeadlessBridge(frozenset())._pass_done(task)
            # `_pass_done` names the pass by its coroutine (#1850).
            self.assertIn("_mail_loop died", said.output[0])
            self.assertIs(said.records[0].exc_info[1], error)

        run_fast(main)

    def test_the_restart_gate_opens_only_after_a_run_that_finished(self):
        for work, opened in ((boom, False), (lambda: None, True)):
            with (
                self.subTest(opened=opened),
                mock.patch.object(bridge, "_COMPLETED_PASSES", set()) as done,
            ):
                outcomes_of("_run_talk_loop", work, count=1)
                self.assertEqual("run_talk" in done, opened)

    def test_both_start_paths_record_every_loop_they_start(self):
        for headless in (True, False):
            with self.subTest(headless=headless):
                me = bridge.HeadlessBridge(frozenset())
                with mock.patch.object(passrecord.Record, "watched") as watched:
                    me._pass_coroutines(headless=headless)
                logging.getLogger().removeHandler(passrecord.TAP)
                logging.getLogger().addHandler(passrecord.TAP)
                self.assertEqual(
                    [call.args[0].__name__ for call in watched.call_args_list],
                    [p.name for p in bridge.PASSES if p.headless or not headless],
                )


# ----------------------------------------------------------------- the endpoint


class TheEndpoint(Kept):
    def get(self):
        store = self.store
        read = types.SimpleNamespace(
            must=lambda sql: [{"now_at": int(self.now)}],
            rows=lambda sql, params, what: store.rows(),
        )
        handler = endpoint.ROUTES["/api/v2/passes"]
        status, body = handler({}, types.SimpleNamespace(read=read))
        self.assertEqual(status, 200)
        return json.loads(json.dumps(body))

    def test_it_lists_every_pass_with_its_facts_the_longest_without_a_finish_first(
        self,
    ):
        left_out = {"member Aa": ("Aa is left out", "Aa", "KeyError: 'spot'")}
        self.told("03:40")
        self.told("04:00", family="", parts=left_out)
        self.told("04:25", "KeyError: 'spot'")
        body = self.get()
        self.assertEqual(body["checked_at"], at("04:25"))
        self.assertEqual(body["failing"], 1)
        self.assertEqual(
            [(e["pass"], e["family"]) for e in body["passes"]],
            # The mail pass runs for nobody here; the own family's name is Grug.
            [("mail", None), ("guild jobs", "Zug"), ("guild jobs", "Grug")],
        )
        never, failed, own = body["passes"]
        self.assertIsNone(never["last_success"])
        self.assertEqual(failed["last_success"], at("03:40"))
        self.assertEqual(failed["failures_in_a_row"], 1)
        self.assertEqual(failed["last_error"], "KeyError: 'spot'")
        self.assertEqual(failed["last_error_at"], at("04:25"))
        self.assertEqual([p["member"] for p in own["parts"]], ["Aa"])

    def test_a_loop_that_is_switched_off_is_last_and_a_dead_one_is_not(self):
        self.told("03:40", family="")
        self.record.tell(Outcome("_mail_loop", "mail", "", ended=True))
        self.now += 60
        self.told(self.now, "the pass died", family="", ended=True)
        entries = self.get()["passes"]
        self.assertEqual([e["pass"] for e in entries], ["guild jobs", "mail"])
        self.assertEqual([e["ended"] for e in entries], [True, True])


if __name__ == "__main__":
    sys.exit(unittest.main())
