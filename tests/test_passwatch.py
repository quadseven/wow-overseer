"""A slow pass says where it waits; the sampler names the busy app work.

Read on wow-dev 2026-12-09: the campaign queue pass started at 21:51:27,
reached its first family's dungeon quest line at 21:52:53, the second's at
22:03:25 and the third family's pace step at 22:23:22, and the only line
about it was "restart gate: campaign_queue has not completed a cycle in 30
minutes" at 22:20:54.
"""

import ast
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
            sampler.report(),
            "2 samples; busy in: busy_planner (test_passwatch.py) 50%; "
            "for: test_busy_app_work_is_counted_and_idle_waits_are_not "
            "(test_passwatch.py) 50%",
        )
        self.assertEqual(sampler.report(), "0 samples; no app work seen")

    def _job_of(self, start):
        """The job named while `start(work)` runs `work` its own way."""
        seen = []

        def shared_scoring():
            seen.append(passwatch.busy_job(sys._getframe(), str(ROOT / "tests")))

        start(shared_scoring)
        return seen[0]

    def test_work_on_a_worker_thread_is_named_by_the_function_it_was_given(self):
        def plan_the_gear(work):
            work()

        def start(work):
            asyncio.run(asyncio.to_thread(plan_the_gear, work))

        self.assertEqual(self._job_of(start), "plan_the_gear (test_passwatch.py)")

    def test_a_lambda_given_to_a_worker_is_named_by_what_it_calls(self):
        def plan_the_gear(work):
            work()

        def start(work):
            asyncio.run(asyncio.to_thread(lambda: plan_the_gear(work)))

        self.assertEqual(self._job_of(start), "plan_the_gear (test_passwatch.py)")

    def test_work_on_the_event_loop_is_named_by_its_pass(self):
        async def step(work):
            work()

        async def gear_loop(work):
            await step(work)

        def start(work):
            asyncio.run(gear_loop(work))

        self.assertEqual(self._job_of(start), "gear_loop (test_passwatch.py)")

    def test_an_idle_stack_has_no_job(self):
        waiting = SimpleNamespace(
            f_code=threading.Event.wait.__code__, f_back=sys._getframe()
        )
        self.assertEqual(passwatch.busy_job(waiting, str(ROOT / "tests")), "")
        self.assertEqual(passwatch.busy_job(None, str(ROOT / "tests")), "")

    def test_off_switch(self):
        self.assertTrue(passwatch.sampler_enabled({}))
        self.assertFalse(passwatch.sampler_enabled({"CPU_SAMPLER": "off"}))


class StageTimerTest(unittest.TestCase):
    def test_the_summary_names_every_stage_and_family_and_the_slowest_of_each(self):
        now = [100.0]
        timer = passwatch.StageTimer(clock=lambda: now[0])
        now[0] += 2.0
        timer.stage("queue and roster")
        now[0] += 700.0
        timer.stage("dungeon quests")
        now[0] += 3.0
        timer.stage("leave town")
        now[0] += 40.0
        timer.family("Grug")
        now[0] += 5.0
        timer.family("Zug")
        self.assertEqual(
            timer.summary(),
            "750.0s total; slowest stage dungeon quests 700.0s; "
            "slowest family step Grug 40.0s; stages queue and roster 2.0s, "
            "dungeon quests 700.0s, leave town 3.0s, family steps 45.0s; "
            "family steps by family Grug 40.0s, Zug 5.0s",
        )

    def test_family_steps_can_be_the_slowest_stage(self):
        now = [0.0]
        timer = passwatch.StageTimer(clock=lambda: now[0])
        now[0] += 10.0
        timer.stage("planner")
        now[0] += 30.0
        timer.family("Grug")
        now[0] += 20.0
        timer.family("Zug")
        self.assertIn("slowest stage family steps 50.0s", timer.summary())

    def test_a_pass_with_no_family_and_an_untimed_pass_say_so(self):
        now = [0.0]
        timer = passwatch.StageTimer(clock=lambda: now[0])
        now[0] += 4.0
        timer.stage("queue and roster")
        self.assertEqual(
            timer.summary(),
            "4.0s total; slowest stage queue and roster 4.0s; "
            "stages queue and roster 4.0s; family steps none",
        )
        self.assertEqual(
            passwatch.StageTimer(clock=lambda: 7.0).summary(),
            "0.0s total; no stages timed",
        )


def _queue_pass(pending):
    """One _campaign_queue_once over recording stubs; (calls, log lines).

    The method is loaded from bridge.py the way the campaign queue tests
    load it, so the timing line asserted here is the shipped wiring, not a
    copy of it. Every optional hook is absent, as those fixtures leave it.
    """
    calls = []
    log = _Log()

    async def mc_requeue(me, rows, fams, stood):
        return rows

    src = (ROOT / "bridge.py").read_text(encoding="utf-8")
    node = next(
        n
        for n in ast.walk(ast.parse(src))
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "_campaign_queue_once"
    )
    ns = {
        "asyncio": asyncio,
        "campaignqueue": SimpleNamespace(
            pending_by_family=lambda rows: dict(rows),
            families=lambda rows: dict(rows),
        ),
        "crossing": SimpleNamespace(note_module_crossing=lambda crosses: False),
        "log": log,
        "passwatch": passwatch,
        "_fetch_module_crossing": lambda: "",
        "_fetch_queue_rows": lambda: pending,
        "_fetch_queue_roster": lambda: {key: {} for key in pending},
        "_prune_bag_hold_stuck": lambda fams: None,
        "_mc_requeue": mc_requeue,
    }
    module = ast.Module(body=[node], type_ignores=[])
    exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source

    def hook(name, result=None):
        async def call(*args):
            calls.append(name)
            return result

        return call

    async def family_once(key, rows, fams, held):
        calls.append("family " + key)

    me = SimpleNamespace(
        _plan_campaigns=hook("planner", False),
        _campaign_owns_travel=hook("travel"),
        _dungeonquest_pass=hook("dungeon quests", set()),
        _leave_town_when_done=hook("leave town"),
        _campaign_queue_family_once=family_once,
    )
    asyncio.run(ns["_campaign_queue_once"](me))
    return calls, log.lines


class WiringTest(unittest.TestCase):
    def test_the_queue_loop_runs_its_pass_under_the_watch_and_marks_it_done(self):
        src = (ROOT / "bridge.py").read_text(encoding="utf-8")
        start = src.index("async def _campaign_queue_loop")
        body = src[start : src.index("async def _note_stalls", start)]
        watch = body.index('passwatch.watch("queue", self._campaign_queue_once(), log)')
        self.assertLess(watch, body.index('_mark_pass_completed("campaign_queue")'))

    def test_one_pass_logs_one_timing_line_and_steps_every_family(self):
        calls, lines = _queue_pass({"Grug": [1], "Zug": [2]})
        self.assertEqual(
            [
                "planner",
                "travel",
                "dungeon quests",
                "leave town",
                "family Grug",
                "family Zug",
            ],
            calls,
        )
        timing = [line for line in lines if line.startswith("queue: timing ")]
        self.assertEqual(1, len(timing), lines)
        for named in (
            "slowest stage",
            "dungeon quests",
            "family steps",
            "family steps by family Grug",
            "Zug",
        ):
            self.assertIn(named, timing[0])

    def test_an_empty_pass_still_logs_where_its_time_went(self):
        calls, lines = _queue_pass({})
        self.assertNotIn("family Grug", calls)
        timing = [line for line in lines if line.startswith("queue: timing ")]
        self.assertEqual(1, len(timing), lines)
        self.assertIn("family steps none", timing[0])

    def test_the_bridge_starts_the_sampler(self):
        src = (ROOT / "bridge.py").read_text(encoding="utf-8")
        hook = src[src.index("async def setup_hook") : src.index("def _pass_done")]
        self.assertIn("watch.start_sampler(log)", hook)


if __name__ == "__main__":
    unittest.main()
