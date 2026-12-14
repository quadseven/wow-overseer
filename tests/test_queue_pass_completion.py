"""The queue loop's completion mark, run on the shipped loop (#3992).

The campaign queue pass once crawled past 30 minutes on a bridge pinned at
one core, so the loop now wraps its pass in passwatch.watch and marks
campaign_queue complete only when the watched pass ends. The restart gate
reads that mark. tests/test_passwatch.py pins the wiring by source order
(the mark line follows the watch line); the tests here run the loop itself
and say what it does: a pass that crawls sets the mark when it ends, and a
pass that raises sets none and the loop takes its next cycle.
"""

import asyncio
import functools
import types
import unittest
from unittest import mock

import passwatch
from _stub_modules import PYMYSQL, fresh_import

# Short warn bound so a test crosses it in fractions of a second; the watch
# and its defaults are the shipped ones, only this bound is passed in.
WARN_AFTER = 0.05
# The crawl the tests run: long against WARN_AFTER, so the wait lines and
# the total-time line fire even when the runner's timers come back late.
CRAWL_SECONDS = 0.25


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


bridge = _import_bridge()


class _RecordedSleep:
    """asyncio.sleep recorded, never awaited: the loop's cycle pauses cost
    nothing, and the crawl waits on a real Event instead, so the pass
    genuinely crosses the warn bound rather than faking it."""

    def __init__(self):
        self.asked = []

    async def __call__(self, seconds):
        self.asked.append(seconds)


def _stub_instance(closed, once):
    return types.SimpleNamespace(
        wait_until_ready=_ready,
        is_closed=lambda: next(closed),
        _campaign_queue_once=once,
    )


async def _ready():
    return None


def _run_loop(instance, sleep):
    """Run the shipped `_campaign_queue_loop` under the recorded sleep and
    the shipped watch, with only its warn bound passed in."""
    watched = types.SimpleNamespace(
        watch=functools.partial(passwatch.watch, warn_after=WARN_AFTER)
    )
    with (
        mock.patch.object(bridge, "passwatch", watched),
        mock.patch.object(bridge.asyncio, "sleep", sleep),
    ):
        return asyncio.run(bridge.Bridge._campaign_queue_loop(instance))


class TheCompletionMark(unittest.TestCase):
    def setUp(self):
        self._completed = set(bridge._COMPLETED_PASSES)
        bridge._COMPLETED_PASSES.discard("campaign_queue")

    def tearDown(self):
        bridge._COMPLETED_PASSES.clear()
        bridge._COMPLETED_PASSES.update(self._completed)

    def test_a_pass_that_crawls_sets_the_mark_when_it_ends(self):
        sleep = _RecordedSleep()
        warned = []
        mark_while_crawling = []

        async def crawl():
            mark_while_crawling.append("campaign_queue" in bridge._COMPLETED_PASSES)
            gate = asyncio.Event()
            asyncio.get_running_loop().call_later(CRAWL_SECONDS, gate.set)
            await gate.wait()

        with mock.patch.object(bridge.log, "warning") as warning:
            warning.side_effect = lambda msg, *args: warned.append(msg % args)
            _run_loop(_stub_instance(iter([False, True]), crawl), sleep)

        waits = [line for line in warned if "waits at" in line]
        self.assertTrue(waits, warned)
        took = [line for line in warned if "the pass took" in line]
        self.assertEqual(1, len(took), warned)
        # The pass was still running under the watch here, so a loop that
        # marked it complete before the watch returned fails right here.
        self.assertEqual([False], mark_while_crawling)
        self.assertIn("campaign_queue", bridge._COMPLETED_PASSES)
        # The loop's own clock, hand-worked: an initial pause at
        # min(60, 45) = 45 seconds, then one cycle of 60 after the pass.
        self.assertEqual([45.0, 60.0], sleep.asked)

    def test_a_failed_pass_sets_no_mark_and_the_loop_takes_its_next_cycle(self):
        sleep = _RecordedSleep()
        attempts = []
        mark_at_second_start = []

        async def fails_once_then_passes():
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("the read raised")
            mark_at_second_start.append("campaign_queue" in bridge._COMPLETED_PASSES)

        with mock.patch.object(bridge.log, "exception") as exception:
            _run_loop(
                _stub_instance(iter([False, False, True]), fails_once_then_passes),
                sleep,
            )

        exception.assert_called_once()
        self.assertIn("queue: pass failed", exception.call_args[0][0])
        # The retry ran, and the failed pass had left no mark behind.
        self.assertEqual([1, 1], attempts)
        self.assertEqual([False], mark_at_second_start)
        self.assertIn("campaign_queue", bridge._COMPLETED_PASSES)
        # Two cycles: the initial pause, then 60 seconds after each pass.
        self.assertEqual([45.0, 60.0, 60.0], sleep.asked)


if __name__ == "__main__":
    unittest.main()
