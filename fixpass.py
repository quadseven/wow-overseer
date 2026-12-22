"""Read the fix probes on the live realm and keep their verdicts (#4453).

The bridge runs this over fixprobes.PROBES after each start and then every
CYCLE_SECONDS. fixproof.py decides each verdict; this module holds what stands
around it: when a fix went live, the reads, and what is said about them.

WHEN A FIX WENT LIVE is the start of the first bridge that ran with its probe.
It is the `since` of one overseer_bridge_memo row per probe, written once and
never moved (START_SQL ignores a row that is there), so a restart or a later
deploy does not reset it. A build without the probe is a build without the fix:
its first pass deletes the row, and the clock starts again when the fix returns.

WHAT IS SAID. A verdict that turns to NO EFFECT is one WARNING line with its
newest rows. It is said again only after the fix has been LIVE in between, so a
failed read or a restart does not repeat it. Every verdict stays on the read API
(apiv2/live_proof.py) from the same rows. A verdict no pass has renewed for
STALE_SECONDS reads UNREAD there: a bridge that stopped must not leave a LIVE
standing.

The SQL here takes a cursor and opens no connection; the bridge does.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

import fixproof
from fixproof import LIVE, NO_EFFECT, UNREAD, Probe, Reading, Verdict

KIND = "fix_proof"  # overseer_bridge_memo's kind for these rows
FIRST_SECONDS = 2 * 60
CYCLE_SECONDS = 30 * 60
STALE_SECONDS = 2.5 * CYCLE_SECONDS
KEEP_SECONDS = 30 * 24 * 3600

# Set on the connection a probe reads on. The server ends a read at the limit,
# which is under the bridge's 10 second socket timeout: past that the bridge
# would let go of a query the server still runs.
GUARDS = (
    "SET SESSION TRANSACTION READ ONLY",
    "SET SESSION max_execution_time = 8000",
)

ROWS_SQL = "SELECT subject, value, since FROM overseer_bridge_memo WHERE kind = %s"
START_SQL = (
    "INSERT IGNORE INTO overseer_bridge_memo (kind, subject, value, since, expires) "
    "VALUES (%s, %s, '{}', %s, %s)"
)
SAVE_SQL = (
    "UPDATE overseer_bridge_memo SET value = %s, expires = %s "
    "WHERE kind = %s AND subject = %s"
)
FORGET_SQL = "DELETE FROM overseer_bridge_memo WHERE kind = %s AND subject = %s"


@dataclass(frozen=True)
class Record:
    """What the store holds for one probe: its clock and its last entry."""

    live_since: float
    entry: dict


@dataclass(frozen=True)
class Found:
    """What one pass found for one probe."""

    reading: Reading
    verdict: Verdict
    rows: tuple


def _entry_of(value) -> dict:
    """A stored entry; {} for one that does not parse, which reads UNREAD."""
    try:
        entry = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return entry if isinstance(entry, dict) else {}


def _records(rows) -> dict:
    return {
        str(r["subject"]): Record(float(r["since"]), _entry_of(r["value"]))
        for r in rows
    }


def start(cur, probes, started: float, now: float) -> dict:
    """pr -> Record of every probe. A probe seen for the first time went live at
    `started`, this process's own start. A failed read raises: a pass that
    cannot see the clocks must not start new ones."""
    here = {str(p.pr) for p in probes}
    cur.execute(ROWS_SQL, (KIND,))
    for row in cur.fetchall():
        if str(row["subject"]) not in here:
            cur.execute(FORGET_SQL, (KIND, row["subject"]))
    for pr in sorted(here):
        cur.execute(START_SQL, (KIND, pr, started, now + KEEP_SECONDS))
    cur.execute(ROWS_SQL, (KIND,))
    return {int(pr): record for pr, record in _records(cur.fetchall()).items()}


def read(cur, probe: Probe, live_since: float, now: float) -> Found:
    """Run one probe on a connection that has the GUARDS. A NO EFFECT also reads
    the newest rows behind it. Any failure raises."""
    ends = fixproof.window(probe, live_since, now)
    counts = []
    for sql in fixproof.count_sql(probe, *ends):
        cur.execute(sql)
        counts.append(int(cur.fetchone()["n"]))
    reading = Reading(live_since, now, *counts)
    verdict = fixproof.judge(probe, reading)
    rows = ()
    if verdict.word == NO_EFFECT:
        cur.execute(fixproof.shown_sql(probe, *ends))
        rows = tuple(
            {"id": int(r["id"]), "member": str(r["member"]), "at": int(r["at"])}
            for r in cur.fetchall()
        )
    return Found(reading, verdict, rows)


def unread(live_since: float, now: float, error: Exception) -> Found:
    """What a pass found when `read` raised `error`."""
    said = "%s: %s" % (type(error).__name__, error)
    reading = Reading(live_since, now, None, None, error=said)
    return Found(reading, Verdict(UNREAD, said), ())


def _about(probe: Probe) -> dict:
    return {
        "pr": probe.pr,
        "ticket": probe.ticket,
        "what": probe.what,
        "covers": probe.covers,
        "expected": str(probe.expect),
        "hours": probe.hours,
        "before": probe.before,
        "before_chances": probe.before_chances,
    }


def entry(probe: Probe, record: Record, found: Found, now: float, commit: str):
    """(the entry to store and serve, whether to log the warning now).

    `warned` stays set until the fix is LIVE again, through an UNREAD, a WAITING
    or a NO CHANCE."""
    word = found.verdict.word
    warned = bool(record.entry.get("warned")) and word != LIVE
    warn = word == NO_EFFECT and not warned
    return {
        **_about(probe),
        "verdict": word,
        "why": found.verdict.why,
        "chances": found.reading.chances,
        "effects": found.reading.effects,
        "rows": list(found.rows),
        "checked_at": int(now),
        "commit": commit,
        "last_live": int(now) if word == LIVE else record.entry.get("last_live"),
        "warned": warned or warn,
    }, warn


def save(cur, probe: Probe, stored: dict, now: float) -> None:
    cur.execute(SAVE_SQL, (json.dumps(stored), now + KEEP_SECONDS, KIND, str(probe.pr)))


def _when(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def warning(stored: dict) -> str:
    """The one line for a fix that changed nothing."""
    rows = ", ".join(
        "%d %s %s" % (r["id"], r["member"], _when(r["at"])) for r in stored["rows"]
    )
    return (
        "fix probe: ticket #%d, pull request #%d is live and has NO EFFECT: %s: %s; "
        "it covers %s; newest rows (id, member, UTC time): %s"
        % (
            stored["ticket"],
            stored["pr"],
            stored["what"],
            stored["why"],
            stored["covers"],
            rows or "none",
        )
    )


def report(probes, rows, now: float) -> list[dict]:
    """Every fix with its verdict and when it went live, by pull request.

    The site and the bridge can run different builds, so this lists what the
    bridge stored, and the probes of the site's own build it has not read."""
    records = _records(rows)
    about = {str(p.pr): _about(p) for p in probes}
    out = []
    for pr in sorted({*about, *records}, key=int):
        record = records.get(pr)
        found = {**about.get(pr, {"pr": int(pr)}), **(record.entry if record else {})}
        found.pop("warned", None)
        found["live_since"] = int(record.live_since) if record else None
        checked = found.get("checked_at")
        if checked is None:
            found.update(verdict=UNREAD, why="no bridge pass has read it yet")
        elif now - checked > STALE_SECONDS:
            found["why"] = "last read at %s UTC, when it was %s" % (
                _when(checked),
                found["verdict"],
            )
            found["verdict"] = UNREAD
        out.append(found)
    return out
