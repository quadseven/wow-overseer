"""Did a merged fix change the live realm? The verdict, decided from counts (#4453).

A fix can merge with green tests, deploy and change nothing, and nobody finds
out. #4401 did: nine late class quests waited to be handed in, and it handed in
none. So a fix ships with a probe (fixprobes/): one SELECT for its chances, the
rows it could have changed, and one for its effects, over a window of `hours`.

THE VERDICTS (`judge`):

  UNREAD        a read failed. The error is in the reason. Never LIVE.
  NOT DEPLOYED  the fix is not running.
  UNPROVEN      the count from before the fix already met the expectation, so
                meeting it now says nothing.
  NO CHANCE     deployed, and nothing the fix covers came up in the window.
  WAITING       chances came up; the window is not full yet, or they are too few
                for the count to mean anything (`chances_needed`).
  LIVE          the expected effect is there.
  NO EFFECT     the window is full, the chances came, and the effect is not there.

THE WINDOW is the same length before the fix and after it. It opens when the fix
went live and, once `hours` have passed, moves with the clock, so a probe also
sees a fix that a later deploy broke, at most `hours` after it broke.

PURE: probes and counts in, a verdict out. This module opens no connection; its
SQL builders return text for the caller to run.

It is not a decree and not liveproof/: docs/LIVEPROOF.md says how they differ.
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from datetime import datetime, timezone

UNREAD = "UNREAD"
NOT_DEPLOYED = "NOT DEPLOYED"
UNPROVEN = "UNPROVEN"
NO_CHANCE = "NO CHANCE"
WAITING = "WAITING"
LIVE = "LIVE"
NO_EFFECT = "NO EFFECT"

HOUR = 3600
# A longer window reads more of the command log than a pass should.
MAX_HOURS = 7 * 24
# How many times a fault must have been due, at its old rate, before its absence
# counts. A fault due three times is absent by luck about one time in twenty.
DUE = 3
# How many rows a NO EFFECT verdict shows.
SHOWN = 5

AT_LEAST = "at least"
AT_MOST = "at most"


@dataclass(frozen=True)
class Expect:
    """`at_least(n)` for a thing the fix makes happen, `at_most(n)` for a fault
    it stops."""

    kind: str
    count: int

    def met(self, effects: int) -> bool:
        if self.kind == AT_LEAST:
            return effects >= self.count
        return effects <= self.count

    def __str__(self) -> str:
        return "%s %d" % (self.kind, self.count)


def at_least(count: int) -> Expect:
    return Expect(AT_LEAST, count)


def at_most(count: int) -> Expect:
    return Expect(AT_MOST, count)


@dataclass(frozen=True)
class Probe:
    """One fix and how the realm shows it. fixprobes/__init__.py has an example.

    `chances` and `effects` are SELECTs of the columns `id`, `member` and `at`,
    one row per thing counted, so the rows behind a count can be shown.
    `{since}` and `{until}` in them become the ends of the window, in Unix
    seconds. `before` and `before_chances` are the same two counts over the
    `hours` before the fix went live."""

    pr: int
    ticket: int
    what: str  # what an effect row is, in a few words
    covers: str  # the code path the fix changed, and what the SELECTs leave out
    chances: str
    effects: str
    expect: Expect
    hours: int
    before: int
    before_chances: int


@dataclass(frozen=True)
class Reading:
    """What one pass read. `live_since` is None while the fix is not running."""

    live_since: float | None
    now: float
    chances: int | None
    effects: int | None
    error: str = ""


@dataclass(frozen=True)
class Verdict:
    word: str
    why: str


def chances_needed(probe: Probe) -> int:
    """The fewest chances that let the count decide. An effect that must happen
    n times needs n chances. A fault that must stop needs as many as would have
    shown it DUE times at the rate from before the fix."""
    if probe.expect.kind == AT_LEAST:
        return max(1, probe.expect.count)
    due = DUE * (probe.expect.count + 1)
    return max(1, math.ceil(due * probe.before_chances / max(1, probe.before)))


def judge(probe: Probe, reading: Reading) -> Verdict:
    """The one verdict on a fix. LIVE needs both counts read, a chance, and a
    count from before the fix that did not meet the expectation."""
    if reading.error:
        return Verdict(UNREAD, reading.error)
    if reading.live_since is None:
        return Verdict(NOT_DEPLOYED, "the running build does not hold the fix")
    if reading.chances is None or reading.effects is None:
        return Verdict(UNREAD, "a count was not read")
    if probe.expect.met(probe.before):
        return Verdict(
            UNPROVEN,
            "%d before the fix already met %s" % (probe.before, probe.expect),
        )
    said = _said(probe, reading)
    if reading.chances < 1:
        return Verdict(NO_CHANCE, said)
    return Verdict(_word(probe, reading), said)


def _word(probe: Probe, reading: Reading) -> str:
    met = probe.expect.met(reading.effects)
    must_happen = probe.expect.kind == AT_LEAST
    if met and must_happen:
        return LIVE
    if reading.now - reading.live_since < probe.hours * HOUR:
        return WAITING
    # A fault that is still there needs no number of chances to be seen.
    if not met and not must_happen:
        return NO_EFFECT
    if reading.chances < chances_needed(probe):
        return WAITING
    return LIVE if met else NO_EFFECT


def _said(probe: Probe, reading: Reading) -> str:
    """The numbers behind a verdict, for a log line and the read API."""
    age = reading.now - reading.live_since
    span = "the last %d hours" % probe.hours
    if age < probe.hours * HOUR:
        span = "the %.1f hours since it went live, of %d" % (age / HOUR, probe.hours)
    said = "%d in %s, expected %s, %d chances" % (
        reading.effects,
        span,
        probe.expect,
        reading.chances,
    )
    needed = chances_needed(probe)
    if reading.chances < needed:
        said += " of the %d that would settle it" % needed
    return said


def refusals(probe: Probe) -> list[str]:
    """Why this probe proves nothing, one line each; [] for a sound one. The test
    suite refuses a probe file that holds one of these."""
    out = []
    if probe.expect.met(probe.before):
        out.append(
            "the count from before the fix (%d) already meets %s"
            % (probe.before, probe.expect)
        )
    if probe.before_chances < 1:
        out.append("no chance came up before the fix, so its count says nothing")
    if not probe.what.strip() or not probe.covers.strip():
        out.append("it must say what it counts and which path the fix covers")
    if not ("{since}" in probe.effects and "{until}" in probe.effects):
        out.append("the effects SELECT must be bounded by {since} and {until}")
    if not 0 < probe.hours <= MAX_HOURS:
        out.append("hours must be from 1 to %d" % MAX_HOURS)
    return out


def window(probe: Probe, live_since: float, now: float) -> tuple[float, float]:
    """The (since, until) a pass reads: from the deploy, at most `hours` back."""
    return max(live_since, now - probe.hours * HOUR), now


def _over(select: str, since: float, until: float) -> str:
    return select.replace("{since}", str(int(since))).replace(
        "{until}", str(int(until))
    )


def count_sql(probe: Probe, since: float, until: float) -> tuple[str, str]:
    """The two counts over a window: (chances, effects)."""
    chances, effects = (
        "SELECT COUNT(*) AS n FROM (%s) AS found" % _over(select, since, until)  # noqa: S608 - reviewed constants from fixprobes/ and two integers
        for select in (probe.chances, probe.effects)
    )
    return chances, effects


def shown_sql(probe: Probe, since: float, until: float) -> str:
    """The newest rows behind a NO EFFECT: the faults that are still there, or
    the chances nothing came of. `at` is in Unix seconds."""
    select = probe.effects if probe.expect.kind == AT_MOST else probe.chances
    return (
        "SELECT id, member, UNIX_TIMESTAMP(at) AS at FROM (%s) AS found "  # noqa: S608 - as count_sql
        "ORDER BY at DESC, id DESC LIMIT %d" % (_over(select, since, until), SHOWN)
    )


def main(probes, argv=None) -> int:
    """Print the two counts of one probe over the window before its fix went
    live, for the author to run and write down as `before_chances` and `before`."""
    ap = argparse.ArgumentParser(description="Print a probe's reads before its fix.")
    ap.add_argument("pr", type=int, help="the pull request the probe names")
    ap.add_argument("live", help="when the fix goes live, UTC: 'YYYY-MM-DD HH:MM'")
    args = ap.parse_args(argv)
    probe = next((p for p in probes if p.pr == args.pr), None)
    if probe is None:
        raise SystemExit("no probe names pull request %d" % args.pr)
    live = datetime.strptime(args.live, "%Y-%m-%d %H:%M")
    until = int(live.replace(tzinfo=timezone.utc).timestamp())
    chances, effects = count_sql(probe, until - probe.hours * HOUR, until)
    print("-- before_chances\n%s;\n\n-- before\n%s;" % (chances, effects))
    return 0
