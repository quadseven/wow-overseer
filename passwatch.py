"""Where a slow pass waits, and where the bridge's one core goes.

WHY THIS EXISTS. Read on the dev realm on 2026-12-09: the campaign queue pass
began at 21:51:27, logged its dungeon quest line for the first family at
21:52:53 and for the second at 22:03:25, reached the third family's dungeon
pace step at 22:23:22, and had still not finished at 22:55. The restart gate
said only "campaign_queue has not completed a cycle in 30 minutes". No read
was slow (the realm database showed no query running longer than a second),
and the bridge container used a whole core, about 0.9 to 1.0 of one, in every
six hour window of the five days before. Every pass shares that core through
the interpreter lock, so a pass made of dozens of planning calls crawls, and
nothing in the log said which call it was in or which work took the core.

WHAT THIS DOES.

  * `watch` runs a pass and, every `warn_after` seconds it is still running,
    logs the line it is waiting at (`where`), then logs how long it took once
    it ends. It never cancels the pass: a pass slowed by a busy core that was
    cancelled at a bound would never complete at all.
  * `StageTimer` is checkpointed after each named stage of a pass and
    after each family's step, and its one summary line names the time in
    every stage and family step and the slowest of each. A wait line says where
    one sample stopped; only the checkpoints say where the minutes went.
  * `Sampler` reads every thread's stack once a second on its own daemon
    thread and, every report period, logs the app functions the busy samples
    were in, most first, and the jobs that work was done for (`busy_job`):
    one scoring function serves a dozen passes, so its name alone does not
    say which pass to mend. A thread waiting on a socket, a lock or the event
    loop's selector is idle and not counted.

Stdlib only; `where` and `Sampler.add` take their inputs as arguments and
`StageTimer` takes its clock, so they are tested without a running loop,
real threads or real waiting.
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time
from collections import Counter

# How often a running pass says where it waits.
WARN_AFTER_SECONDS = 5 * 60.0
# How often the sampler reads the stacks, and how often it reports.
SAMPLE_SECONDS = 1.0
REPORT_SECONDS = 10 * 60.0
TOP = 8

# A thread whose innermost frame is in one of these files is waiting, not
# working: a socket or a database reply, a lock, a queue, the selector.
IDLE_FILES = frozenset(
    {
        "socket.py",
        "selectors.py",
        "ssl.py",
        "threading.py",
        "queue.py",
        "connections.py",
        "base_events.py",
    }
)

APP_ROOT = os.path.dirname(os.path.abspath(__file__))

# Where a thread is handed its work: a worker thread's queue and the event
# loop's callback. What lies outside is the same for every job.
_HANDED_OUT = (
    os.path.join("concurrent", "futures", "thread.py"),
    os.path.join("asyncio", "events.py"),
)


def _place(frame) -> str:
    code = frame.f_code
    return "%s (%s:%d)" % (
        code.co_name,
        os.path.basename(code.co_filename),
        frame.f_lineno,
    )


def where(coro, root: str = APP_ROOT) -> str:
    """The innermost app coroutine frame `coro` is suspended in, as
    'name (file:line)', following each `cr_await` down the chain (an asyncio
    or thread helper below it is not the place); the innermost frame of any
    kind when no app frame is on the chain; '' when it is not suspended."""
    place = app = ""
    seen = 0
    while coro is not None and seen < 100:
        seen += 1
        frame = getattr(coro, "cr_frame", None) or getattr(coro, "gi_frame", None)
        if frame is None:
            break
        place = _place(frame)
        if _in_app(frame.f_code.co_filename, root):
            app = place
        coro = getattr(coro, "cr_await", None) or getattr(coro, "gi_yieldfrom", None)
    return app or place


async def watch(
    name: str, coro, log, warn_after: float = WARN_AFTER_SECONDS, clock=time.monotonic
):
    """Await `coro` as a task, saying where it waits every `warn_after`
    seconds it runs; its result, or its exception, is the caller's."""
    task = asyncio.ensure_future(coro)
    started = clock()
    slow = False
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=warn_after)
            if done:
                break
            slow = True
            log.warning(
                "%s: the pass has run %ds and waits at %s",
                name,
                int(clock() - started),
                where(task.get_coro()) or "?",
            )
    except asyncio.CancelledError:
        task.cancel()
        raise
    if slow:
        log.warning("%s: the pass took %ds", name, int(clock() - started))
    return task.result()


class StageTimer:
    """Where one pass's minutes went, checkpoint by checkpoint.

    `stage` and `family` each close the stretch since the last checkpoint
    under that name, so the caller adds one line after work it already does
    and reorders nothing. The families also stand together as the family
    steps stage: a pass whose family steps took most of it must say so,
    not name the largest stage before them.
    """

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._started = self._last = clock()
        self._stages: list = []
        self._families: list = []

    def _close(self, into: list, name: str) -> None:
        now = self._clock()
        into.append((name, now - self._last))
        self._last = now

    def stage(self, name: str) -> None:
        self._close(self._stages, name)

    def family(self, name: str) -> None:
        self._close(self._families, name)

    def summary(self) -> str:
        stages = list(self._stages)
        if self._families:
            stages.append(
                ("family steps", sum(seconds for _, seconds in self._families))
            )
        total = "%.1fs total" % (self._clock() - self._started)
        if not stages:
            return total + "; no stages timed"
        parts = [total, "slowest stage " + _timed(max(stages, key=lambda x: x[1]))]
        if self._families:
            parts.append(
                "slowest family step " + _timed(max(self._families, key=lambda x: x[1]))
            )
        parts.append("stages " + ", ".join(_timed(stage) for stage in stages))
        parts.append(
            "family steps by family " + ", ".join(_timed(f) for f in self._families)
            if self._families
            else "family steps none"
        )
        return "; ".join(parts)


def _timed(named) -> str:
    name, seconds = named
    return "%s %.1fs" % (name, seconds)


def _in_app(filename: str, root: str) -> bool:
    return (
        os.path.abspath(filename).startswith(root + os.sep)
        and "site-packages" not in filename
    )


def busy_place(frame, root: str = APP_ROOT) -> str:
    """The innermost app frame of a busy stack, '' for an idle one or a
    stack with no app frame."""
    if frame is None or os.path.basename(frame.f_code.co_filename) in IDLE_FILES:
        return ""
    while frame is not None:
        if _in_app(frame.f_code.co_filename, root):
            code = frame.f_code
            return "%s (%s)" % (code.co_name, os.path.basename(code.co_filename))
        frame = frame.f_back
    return ""


def busy_job(frame, root: str = APP_ROOT) -> str:
    """The outermost app frame of the work a busy stack was handed: the
    function given to `asyncio.to_thread`, or the pass on the event loop. A
    lambda or a comprehension is named only when nothing else is there. ''
    where `busy_place` is ''."""
    if not busy_place(frame, root):
        return ""
    job = unnamed = ""
    while frame is not None and not frame.f_code.co_filename.endswith(_HANDED_OUT):
        code = frame.f_code
        if _in_app(code.co_filename, root):
            place = "%s (%s)" % (code.co_name, os.path.basename(code.co_filename))
            if code.co_name.startswith("<"):
                unnamed = place
            else:
                job = place
        frame = frame.f_back
    return job or unnamed


class Sampler:
    """Counts the app function each busy thread is in, and the job it is in
    it for, sample by sample."""

    def __init__(self, root: str = APP_ROOT):
        self.root = root
        self.counts: Counter = Counter()
        self.jobs: Counter = Counter()
        self.samples = 0

    def add(self, frames: dict, skip=()) -> None:
        """One sample over `frames` (thread id -> innermost frame, as
        sys._current_frames returns), the ids in `skip` left out."""
        self.samples += 1
        for ident, frame in frames.items():
            if ident in skip:
                continue
            place = busy_place(frame, self.root)
            if place:
                self.counts[place] += 1
                self.jobs[busy_job(frame, self.root)] += 1

    def report(self, top: int = TOP) -> str:
        """'N samples; busy in: f (file) 41%, ...; for: job (file) 30%, ...'
        and resets."""
        samples, counts, jobs = self.samples, self.counts, self.jobs
        self.samples, self.counts, self.jobs = 0, Counter(), Counter()
        if not samples or not counts:
            return "%d samples; no app work seen" % samples

        def shares(counter: Counter) -> str:
            return ", ".join(
                "%s %d%%" % (place, round(100.0 * n / samples))
                for place, n in counter.most_common(top)
            )

        return "%d samples; busy in: %s; for: %s" % (
            samples,
            shares(counts),
            shares(jobs),
        )


def sampler_enabled(environ=None) -> bool:
    """On unless CPU_SAMPLER says off: one stack read a second is cheap."""
    env = os.environ if environ is None else environ
    raw = str(env.get("CPU_SAMPLER", "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def start_sampler(
    log, every: float = SAMPLE_SECONDS, report_every: float = REPORT_SECONDS
) -> threading.Thread:
    """Sample every thread's stack on a daemon thread and log the report."""
    sampler = Sampler()

    def run() -> None:
        me = threading.get_ident()
        last = time.monotonic()
        while True:
            time.sleep(every)
            try:
                sampler.add(sys._current_frames(), skip=(me,))
                if time.monotonic() - last >= report_every:
                    last = time.monotonic()
                    log.info("cpu sample: %s", sampler.report())
            except Exception:
                log.exception("cpu sample: the sample failed")

    thread = threading.Thread(target=run, name="cpu-sampler", daemon=True)
    thread.start()
    return thread
