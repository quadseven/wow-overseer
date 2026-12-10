"""A slow pass says where it waits; the sampler names the busy app work.

Read on wow-dev 2026-12-09: the campaign queue pass started at 21:51:27,
reached its first family's dungeon quest line at 21:52:53, the second's at
22:03:25 and the third family's pace step at 22:23:22, and the only line
about it was "restart gate: campaign_queue has not completed a cycle in 30
minutes" at 22:20:54.
"""

import asyncio
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import passwatch  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class _Log:
    def __init__(self):
        self.lines = []

    def warning(self, msg, *args):
        self.lines.append(msg % args)

    info = warning


async def _family_step(gate):
    await gate.wait()
    return "stepped"


async def _queue_once(gate):
    return await _family_step(gate)


class WatchTest(unittest.TestCase):
    def test_a_slow_pass_logs_the_line_it_waits_at_and_still_completes(self):
        log = _Log()

        async def run():
            gate = asyncio.Event()
            asyncio.get_running_loop().call_later(0.12, gate.set)
            return await passwatch.watch(
                "queue", _queue_once(gate), log, warn_after=0.05
            )

        self.assertEqual(asyncio.run(run()), "stepped")
        waits = [line for line in log.lines if "waits at" in line]
        self.assertTrue(waits, log.lines)
        self.assertIn("_family_step (test_passwatch.py:", waits[0])
        self.assertTrue(log.lines[-1].startswith("queue: the pass took "))

    def test_a_quick_pass_logs_nothing(self):
        log = _Log()

        async def run():
            gate = asyncio.Event()
            gate.set()
            return await passwatch.watch("queue", _queue_once(gate), log, warn_after=5)

        self.assertEqual(asyncio.run(run()), "stepped")
        self.assertEqual(log.lines, [])

    def test_the_pass_exception_reaches_the_caller(self):
        async def broken():
            raise RuntimeError("read failed")

        with self.assertRaises(RuntimeError):
            asyncio.run(passwatch.watch("queue", broken(), _Log(), warn_after=5))

    def test_a_cancelled_watch_cancels_the_pass(self):
        async def run():
            gate = asyncio.Event()
            inner = _queue_once(gate)
            outer = asyncio.ensure_future(
                passwatch.watch("queue", inner, _Log(), warn_after=5)
            )
            await asyncio.sleep(0.01)
            outer.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await outer
            await asyncio.sleep(0)
            return inner.cr_frame is None

        self.assertTrue(asyncio.run(run()))


class SamplerTest(unittest.TestCase):
    def test_busy_app_work_is_counted_and_idle_waits_are_not(self):
        sampler = passwatch.Sampler(root=str(ROOT / "tests"))

        def busy_planner():
            sampler.add({1: sys._getframe()})

        def idle_waiter():
            # Model a suspended wait with real app work beneath it on the stack.
            waiting = SimpleNamespace(
                f_code=threading.Event.wait.__code__, f_back=sys._getframe()
            )
            sampler.add({2: waiting})

        busy_planner()
        idle_waiter()
        self.assertEqual(
            sampler.report(), "2 samples; busy in: busy_planner (test_passwatch.py) 50%"
        )
        self.assertEqual(sampler.report(), "0 samples; no app work seen")

    def test_off_switch(self):
        self.assertTrue(passwatch.sampler_enabled({}))
        self.assertFalse(passwatch.sampler_enabled({"CPU_SAMPLER": "off"}))


class WiringTest(unittest.TestCase):
    def test_the_queue_loop_runs_its_pass_under_the_watch_and_marks_it_done(self):
        src = (ROOT / "bridge.py").read_text(encoding="utf-8")
        start = src.index("async def _campaign_queue_loop")
        body = src[start : src.index("async def _note_stalls", start)]
        watch = body.index('passwatch.watch("queue", self._campaign_queue_once(), log)')
        self.assertLess(watch, body.index('_mark_pass_completed("campaign_queue")'))

    def test_the_bridge_starts_the_sampler(self):
        src = (ROOT / "bridge.py").read_text(encoding="utf-8")
        hook = src[src.index("async def setup_hook") : src.index("def _pass_done")]
        self.assertIn("watch.start_sampler(log)", hook)


if __name__ == "__main__":
    unittest.main()
