"""How each pass of the bridge last ended, kept across restarts (#4472).

A pass that fails is one line in the bridge's log and is tried again next cycle.
Nothing said whether that was one miss or the tenth in a row. This module keeps,
for every loop in bridge.PASSES and every family a loop runs for, when it last
finished, how many runs in a row have failed, and the last error in one line.

WHERE AN OUTCOME IS SEEN. No pass reports anything. `Record.watched` wraps the
loop itself, once, where the bridge starts them all:

  * the loop asking `is_closed()` opens a run;
  * the loop's own sleep closes it (`_drive` looks at what the loop waits on);
  * a family fan-out opens a run of its own for each family (`family`);
  * `Tap`, a logging handler, adds the failures. An exception logged by the
    loop's own function, or by a fan-out, fails the run. One logged deeper is a
    PART: something the run gave up and went on without, such as a member left
    out or one family inside the queue pass. A part has its own count, and the
    next finished run without it clears it.

A failure logged without its exception is not seen, unless its log call carries
`extra={"pass_error": ...}` as readtimeout's one-line timeout does. A log call
that leaves one member out names it with `extra={"member": ...}`.

WHAT IS SAID. The WARN_AFTER-th failure in a row is one WARNING, and the first
finish after it is one more. Parts follow the same rule, all of a run's in one
line that names at most NAMED of them.

WHERE IT IS KEPT. One overseer_bridge_memo row per entry, written by one thread,
all changed rows together and at most every SAVE_SECONDS, since some loops turn
every two or three seconds. A restart can lose that many seconds of outcomes. A
store that cannot be read or written is logged and left alone for RETRY_SECONDS;
the passes and the warnings go on without it.

GET /api/v2/passes (apiv2/passes.py) serves `report`.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import functools
import json
import logging
import re
import time
import types
from dataclasses import dataclass, field
from datetime import datetime, timezone

KIND = "pass_record"  # overseer_bridge_memo's kind for these rows
WARN_AFTER = 3
NAMED = 5
SAVE_SECONDS = 15
RETRY_SECONDS = 60
# A loop's own row outlives a long hang; a family's goes when the family does.
KEEP_SECONDS = 30 * 24 * 3600
KEEP_FAMILY_SECONDS = 7 * 24 * 3600
TEXT_CHARS = 200
MAX_PARTS = 100
MAX_VALUE_CHARS = 60_000  # the column is a TEXT: 65,535 bytes, and JSON is ASCII

# The bridge's functions that run a step for each family, each in `family`.
FAN_OUTS = frozenset(
    {"_for_other_families", "_economy_for_every_family", "_trades_for_every_family"}
)

ROWS_SQL = "SELECT subject, value FROM overseer_bridge_memo WHERE kind = %s"
FORGET_SQL = "DELETE FROM overseer_bridge_memo WHERE kind = %s AND subject = %s"
SAVE_SQL = (
    "INSERT INTO overseer_bridge_memo (kind, subject, value, since, expires) "
    "VALUES (%s, %s, %s, %s, %s) ON DUPLICATE KEY UPDATE "
    "value=VALUES(value), since=VALUES(since), expires=VALUES(expires)"
)

# The read API is open to whoever can open the site, and a connection error
# names the machine it could not reach.
_ADDRESS = re.compile(
    r"\w+://\S+|\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"
    r"|(?<=host[= ])[^\s,)]+|(?<=server on )\S+"
)

_RUN: contextvars.ContextVar = contextvars.ContextVar("pass_run", default=None)
_NOTING: contextvars.ContextVar = contextvars.ContextVar("pass_noting", default=False)


def one_line(text) -> str:
    said = _ADDRESS.sub("<address>", " ".join(str(text).split()))
    return said if len(said) <= TEXT_CHARS else said[: TEXT_CHARS - 3] + "..."


def pass_name(loop: str) -> str:
    """'_guild_jobs_loop' -> 'guild jobs', the name its fan-out uses too."""
    return loop.strip("_").removesuffix("_loop").replace("_", " ")


@dataclass(frozen=True)
class Outcome:
    """How one run ended. `error` is None for a run that finished. `ended` is a
    loop that returned or died; one that returned has no run to count."""

    loop: str
    name: str
    family: str
    error: str | None = None
    parts: dict = field(default_factory=dict)  # key -> (what, member, error)
    ended: bool = False

    @property
    def key(self) -> str:
        return "|".join((self.loop, self.name, self.family))


class Run:
    """What one pass has met since its last run closed. One object for each pass
    and family for the life of the process, so a failure a background task logs
    between two runs is counted with the next one."""

    def __init__(self, record: Record, loop: str, name: str, family: str):
        self.record, self.loop, self.name, self.family = record, loop, name, family
        self._open = self._worked = self._slept = False
        self._errors: list = []
        self._parts: dict = {}

    def start(self) -> None:
        """The loop is at the top of a cycle. One still open went round: it
        slept first and worked after, or had nothing to do."""
        if self._open and (self._worked or self._slept):
            self.finish()
        self._open, self._worked, self._slept = True, False, False

    def work(self) -> None:
        self._worked = True

    def rest(self) -> None:
        """The loop sleeps. A loop that sleeps before it works has no run yet."""
        if self._open and self._worked:
            self.finish()
        self._slept = True

    def finish(self, ended: bool = False) -> None:
        self._open = False
        errors, self._errors = self._errors, []
        parts, self._parts = self._parts, {}
        error = None
        if errors:
            error = errors[0]
            if len(errors) > 1:
                error += " (and %d more in the same run)" % (len(errors) - 1)
        self._tell(error, parts, ended)

    def returned(self) -> None:
        """The loop is over and nothing is wrong: it is switched off, say."""
        self._open = False
        self._tell(None, {}, True)

    def _tell(self, error, parts, ended) -> None:
        self.record.tell(
            Outcome(self.loop, self.name, self.family, error, parts, ended)
        )

    def fail(self, error: str) -> None:
        self._errors.append(error)

    def note(self, record: logging.LogRecord) -> None:
        """Count one log line, when it carries a failure."""
        error = getattr(record, "pass_error", None)
        if error is None:
            raised = record.exc_info[1] if record.exc_info else None
            if raised is None or record.levelno < logging.ERROR:
                return
            error = "%s: %s" % (type(raised).__name__, raised)
        what, error = one_line(record.getMessage()), one_line(error)
        self._worked = True
        if record.funcName == self.loop or record.funcName in FAN_OUTS:
            self.fail(what if what == error else "%s [%s]" % (what, error))
            return
        member = str(getattr(record, "member", "") or "")
        key = "member " + member if member else what
        if key in self._parts or len(self._parts) < MAX_PARTS:
            self._parts[key] = (what, member, error)


class Tap(logging.Handler):
    """Gives the run a log line was written in that line. It never raises into
    the log call, and a line written while it handles one is not counted."""

    def emit(self, record: logging.LogRecord) -> None:
        run = _RUN.get()
        if run is None or _NOTING.get():
            return
        token = _NOTING.set(True)
        try:
            run.note(record)
        except Exception:
            run.record.log.exception("pass record: a failure could not be counted")
        finally:
            _NOTING.reset(token)


TAP = Tap()


@contextlib.contextmanager
def family(name: str, key: str):
    """One family's turn inside a loop's cycle, as a run of its own. The caller
    logs the turn's failure inside the block. Outside a watched loop it does
    nothing. A turn that is cancelled is no outcome."""
    outer = _RUN.get()
    if outer is None:
        yield
        return
    run = outer.record.run(outer.loop, name, key)
    token = _RUN.set(run)
    try:
        yield
    finally:
        _RUN.reset(token)
    run.finish()


@types.coroutine
def _drive(coro, run: Run, rests: frozenset):
    """Run `coro` as `await coro` would, looking at what it waits on each time
    it stops. What it is sent, what it raises and what it returns pass through
    untouched, a cancel among them."""
    value = error = None
    while True:
        try:
            waits = coro.send(value) if error is None else coro.throw(error)
        except StopIteration as stop:
            return stop.value
        if getattr(coro.cr_await, "cr_code", None) in rests:
            run.rest()
        else:
            run.work()
        value = error = None
        try:
            value = yield waits
        except BaseException as thrown:  # handed to the loop, which may answer it
            error = thrown


def _new_state() -> dict:
    return {"failed": 0, "error": None, "error_at": None, "warned": False}


def _count_failure(state: dict, error: str, at: float) -> bool:
    """Count one failure; whether it is the one to warn of."""
    state.update(failed=state["failed"] + 1, error=error, error_at=int(at))
    warn = state["failed"] >= WARN_AFTER and not state["warned"]
    state["warned"] = state["warned"] or warn
    return warn


def _add_earlier(state: dict, earlier: dict) -> None:
    """Put the stored failures before the ones counted since."""
    if not state["failed"]:
        state.update(error=earlier["error"], error_at=earlier["error_at"])
    state["failed"] += earlier["failed"]
    state["warned"] = state["warned"] or earlier["warned"]


_STATE_KEYS = frozenset(_new_state())
_ENTRY_KEYS = _STATE_KEYS.union(
    ("loop", "pass", "family", "own_family", "last_success", "ended", "parts")
)
_PART_KEYS = _STATE_KEYS | {"what", "member", "since"}


def _stored_entry(value) -> dict | None:
    """A stored entry, or None for one that is not of this build's shape."""
    try:
        entry = json.loads(value)
    except (TypeError, ValueError):
        return None
    if not isinstance(entry, dict) or not _ENTRY_KEYS <= entry.keys():
        return None
    parts = entry["parts"]
    if not isinstance(parts, dict):
        return None
    whole = all(isinstance(p, dict) and _PART_KEYS <= p.keys() for p in parts.values())
    return entry if whole else None


def _when(at) -> str:
    if not at:
        return "never"
    said = datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return said + " UTC"


def _label(entry: dict) -> str:
    return entry["pass"] + (" for family " + entry["family"] if entry["family"] else "")


def _some(lines: list) -> str:
    more = len(lines) - NAMED
    return "; ".join(lines[:NAMED]) + ("; and %d more" % more if more > 0 else "")


class Record:
    """Every entry, and the one writer of its rows. `tell` is called where a run
    ends; everything after it happens on the thread `submit` runs jobs on, one
    at a time, so no pass waits for the store and no lock is needed."""

    def __init__(self, log, submit, connect, own_family, rests=(), clock=time.time):
        self.log, self._submit, self._connect = log, submit, connect
        self._own_family, self._clock = own_family, clock
        self._rests = frozenset(f.__code__ for f in (asyncio.sleep, *rests))
        self._loops: set = set()
        self._runs: dict = {}
        self._entries: dict = {}
        self._changed: set = set()
        self._own = ""
        self._restored = False
        self._save_at = self._retry_at = 0.0

    # ------------------------------------------------------- where a run is seen

    def run(self, loop: str, name: str, family: str) -> Run:
        key = (loop, name, family)
        if key not in self._runs:
            self._runs[key] = Run(self, *key)
        return self._runs[key]

    def watched(self, loop):
        """`loop`, a pass's coroutine method, with its runs recorded."""
        name = loop.__name__
        self._loops.add(name)
        run = self.run(name, pass_name(name), "")

        @functools.wraps(loop)
        async def watched_loop():
            _RUN.set(run)
            try:
                await _drive(loop(), run, self._rests)
            except Exception as error:
                run.fail(
                    one_line(
                        "the pass died and will not run again until a restart "
                        "[%s: %s]" % (type(error).__name__, error)
                    )
                )
                run.finish(ended=True)
                raise
            run.returned()

        return watched_loop

    def counted(self, is_closed):
        """`is_closed`, which a loop asks at the top of each cycle, telling the
        loop's run so."""

        @functools.wraps(is_closed)
        def asked() -> bool:
            closed = is_closed()
            run = _RUN.get()
            if run is not None and not closed:
                run.start()
            return closed

        return asked

    def tell(self, outcome: Outcome) -> None:
        try:
            self._submit(self.keep, outcome)
        except Exception:
            self.log.exception("pass record: %s was not recorded", outcome.key)

    # ---------------------------------------------------------- the one writer

    def keep(self, outcome: Outcome) -> None:
        now = self._clock()
        if not self._restored and now >= self._retry_at:
            self._try("read", self._restore, now)
        self._apply(outcome, now)
        if self._restored and now >= max(self._save_at, self._retry_at):
            self._try("written", self._save, now)

    def _try(self, what: str, work, now: float) -> None:
        try:
            with self._connect() as conn, conn.cursor() as cur:
                work(cur, now)
        except Exception:
            self._retry_at = now + RETRY_SECONDS
            self.log.exception(
                "pass record: the store could not be %s; it is tried again in %d "
                "seconds and no pass waits for it",
                what,
                RETRY_SECONDS,
            )

    def _entry(self, loop: str, name: str, family: str) -> dict:
        key = "|".join((loop, name, family))
        if key not in self._entries:
            self._entries[key] = {
                "loop": loop,
                "pass": name,
                "family": family,
                "last_success": None,
                "ended": False,
                "parts": {},
                **_new_state(),
            }
            self._changed.add(key)
        return self._entries[key]

    def _restore(self, cur, _now: float) -> None:
        """Read the rows back, drop those of a loop this build does not start,
        and list every loop that has none. Nothing is merged before the last
        statement that can fail, so a second try never counts a row twice."""
        cur.execute(ROWS_SQL, (KIND,))
        stored = []
        for row in cur.fetchall():
            value = _stored_entry(row["value"])
            if value is not None and value["loop"] in self._loops:
                stored.append(value)
                continue
            if value is None:
                self.log.error("pass record: dropped a bad row, %s", row["subject"])
            cur.execute(FORGET_SQL, (KIND, row["subject"]))
        self._own = self._own_family() or ""
        for value in stored:
            self._merge(value)
        for loop in sorted(self._loops):
            self._entry(loop, pass_name(loop), "")
        self._restored = True

    def _merge(self, stored: dict) -> None:
        """One stored entry, under whatever this process counted before it could
        read the store."""
        entry = self._entry(stored["loop"], stored["pass"], stored["family"])
        if entry["last_success"] is not None:
            return
        _add_earlier(entry, stored)
        entry["last_success"] = stored["last_success"]
        for key, part in stored["parts"].items():
            if key in entry["parts"]:
                _add_earlier(entry["parts"][key], part)
            else:
                entry["parts"][key] = part

    def _apply(self, outcome: Outcome, now: float) -> None:
        entry = self._entry(outcome.loop, outcome.name, outcome.family)
        self._changed.add(outcome.key)
        entry["ended"] = outcome.ended
        if outcome.error is not None:
            if _count_failure(entry, outcome.error, now):
                self.log.warning(
                    "pass record: %s has failed %d runs in a row; it last finished "
                    "%s; the last error: %s",
                    _label(entry),
                    entry["failed"],
                    _when(entry["last_success"]),
                    entry["error"],
                )
        elif not outcome.ended:
            if entry["warned"]:
                self.log.warning(
                    "pass record: %s finished again after %d failed runs in a row",
                    _label(entry),
                    entry["failed"],
                )
            entry.update(_new_state(), last_success=int(now))
        self._apply_parts(entry, outcome, now)

    def _apply_parts(self, entry: dict, outcome: Outcome, now: float) -> None:
        parts, failing, over = entry["parts"], [], []
        for key, (what, member, error) in outcome.parts.items():
            part = parts.setdefault(key, {**_new_state(), "since": int(now)})
            part.update(what=what, member=member)
            if _count_failure(part, error, now):
                failing.append(
                    "%s [%s], %d runs, since %s"
                    % (what, error, part["failed"], _when(part["since"]))
                )
        # A pass that never finishes clears nothing, and its lines can differ.
        while len(parts) > MAX_PARTS:
            del parts[min(parts, key=lambda k: parts[k]["error_at"])]
        # A run that failed did not get to everything, so it clears nothing.
        if outcome.error is None and not outcome.ended:
            for key in [k for k in parts if k not in outcome.parts]:
                part = parts.pop(key)
                if part["warned"]:
                    over.append("%s, %d runs" % (part["what"], part["failed"]))
        if failing:
            self.log.warning(
                "pass record: %s goes on without %d part(s) that failed %d runs in "
                "a row: %s",
                _label(entry),
                len(failing),
                WARN_AFTER,
                _some(failing),
            )
        if over:
            self.log.warning(
                "pass record: %s ran without %d failure(s) it had met in a row: %s",
                _label(entry),
                len(over),
                _some(over),
            )

    def _save(self, cur, now: float) -> None:
        rows = [self._row(key, now) for key in sorted(self._changed)]
        cur.executemany(SAVE_SQL, rows)
        self._changed.clear()
        self._save_at = now + SAVE_SECONDS

    def _row(self, key: str, now: float) -> tuple:
        entry = self._entries[key]
        keep = KEEP_FAMILY_SECONDS if entry["family"] else KEEP_SECONDS
        stored = {**entry, "own_family": self._own, "parts": dict(entry["parts"])}
        value = json.dumps(stored)
        while len(value) > MAX_VALUE_CHARS and stored["parts"]:
            stored["parts"].popitem()
            value = json.dumps(stored)
        return KIND, key, value, float(entry["last_success"] or 0), now + keep


# ------------------------------------------------------------------ the read API


def _shown(state: dict) -> dict:
    return {
        "failures_in_a_row": state["failed"],
        "last_error": state["error"],
        "last_error_at": state["error_at"],
    }


def report(rows) -> list[dict]:
    """Every entry, the pass that has gone longest without finishing first and
    a loop that is over last. A loop that also runs for other families gets
    this bridge's own family's name on its own entry. A row of another build's
    shape is left out: the bridge drops it, with an ERROR line, when it starts."""
    stored = [e for e in (_stored_entry(r["value"]) for r in rows) if e is not None]
    fans = {e["loop"] for e in stored if e["family"]}
    out = []
    for e in stored:
        parts = [
            {"what": p["what"], "member": p["member"] or None, **_shown(p)}
            for p in e["parts"].values()
        ]
        own = e["own_family"] if e["loop"] in fans else ""
        out.append(
            {
                "pass": e["pass"],
                "loop": e["loop"],
                "family": e["family"] or own or None,
                "last_success": e["last_success"],
                **_shown(e),
                "ended": e["ended"],
                "parts": sorted(
                    parts, key=lambda p: (-p["failures_in_a_row"], p["what"])
                ),
            }
        )
    return sorted(
        out,
        key=lambda e: (
            e["ended"] and not e["failures_in_a_row"],
            e["last_success"] or 0,
            e["pass"],
            e["family"] or "",
        ),
    )
