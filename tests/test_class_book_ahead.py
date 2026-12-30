"""The class quest book is read ahead of the first job pass (#4473).

The job pass read it, once per process, so the loot read's 10 second timeout
right after a start cost a whole job pass. The loop waits before its first pass
anyway; the book is read in that wait, and a timeout is asked again there.
"""

import asyncio
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import

# The loop's wait before its first pass at the default cycle (#4473):
# lowered from 420.0s to 80.0s so the first guild jobs pass runs within
# three minutes of a deploy while still fitting two class-book attempts.
WAIT = 80.0


def timeout():
    """What the driver raises when a read runs past its timeout."""
    exc = PYMYSQL.err.OperationalError(
        2013, "Lost connection to MySQL server during query (timed out)"
    )
    exc.read_name = "class quest loot"
    return exc


class TheBookIsReadAhead(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def start(self, answers, cost=0.0):
        """The loop from its start to its first pass. `answers` are what each
        read of the book returns or raises, `cost` the seconds each takes.
        Returns the events in order, with the clock at each."""
        clock = [1000.0]
        events = []
        answers = iter(answers)

        def read():
            events.append(("read", clock[0] - 1000.0))
            clock[0] += cost
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        async def sleep(seconds):
            clock[0] += seconds

        async def to_thread(fn, *args):
            return fn(*args)

        async def first_pass():
            events.append(("pass", clock[0] - 1000.0))

        owner = self.bridge.Bridge.__new__(self.bridge.Bridge)
        owner.wait_until_ready = mock.AsyncMock()
        owner._resume_job_walks_once = mock.AsyncMock()
        owner._guild_jobs_once = first_pass
        owner._for_other_families = mock.AsyncMock()
        owner._sleep_until_next_pass = mock.AsyncMock()
        owner.is_closed = mock.Mock(side_effect=[False, True])
        with (
            mock.patch.object(self.bridge, "_class_book", read),
            mock.patch.object(
                self.bridge,
                "asyncio",
                types.SimpleNamespace(sleep=sleep, to_thread=to_thread),
            ),
            mock.patch.object(
                self.bridge,
                "time",
                types.SimpleNamespace(monotonic=lambda: clock[0]),
            ),
            mock.patch.object(self.bridge, "_mark_pass_completed"),
            mock.patch.dict("os.environ", {"GUILD_JOBS_CYCLE_SECONDS": "900"}),
        ):
            asyncio.run(owner._guild_jobs_loop())
        return events

    def test_it_is_read_before_the_pass_and_the_pass_is_not_later(self):
        self.assertEqual(WAIT, self.bridge.GUILD_JOBS_FIRST_WAIT_SECONDS)
        self.assertEqual(
            [("read", 0.0), ("pass", WAIT)], self.start(["the book"], cost=3.0)
        )

    def test_a_timeout_is_asked_again_and_costs_no_pass(self):
        with self.assertLogs(self.bridge.log, "WARNING") as logged:
            events = self.start([timeout(), "the book"], cost=10.0)
        # Ten seconds of read, then the wait of a minute.
        self.assertEqual([("read", 0.0), ("read", 70.0), ("pass", WAIT)], events)
        self.assertIn("class quest loot", logged.output[0])

    def test_a_realm_that_never_answers_does_not_delay_the_pass(self):
        with self.assertLogs(self.bridge.log, "WARNING") as logged:
            events = self.start([timeout() for _ in range(20)], cost=10.0)
        self.assertEqual(("pass", WAIT), events[-1])
        # A read every 70 seconds from 0 while a minute and a read still fit.
        self.assertEqual(
            [0.0, 70.0],
            [at for what, at in events if what == "read"],
        )
        self.assertIn("the job pass reads it", logged.output[-1])

    def test_an_error_nobody_foresaw_is_logged_and_the_loop_starts(self):
        with self.assertLogs(self.bridge.log, "ERROR") as logged:
            events = self.start([ValueError("odd")])
        self.assertEqual([("read", 0.0), ("pass", WAIT)], events)
        self.assertIsInstance(logged.records[0].exc_info[1], ValueError)


if __name__ == "__main__":
    unittest.main()
