"""The gap pug: who groups for the trip while the order gap holds (#3765).

WHY THIS EXISTS. The recorded decision (#3765, 2026-12-06) sends the raid
heads' master alchemists - Cave's Ugga (alchemy 91) and Bonkers' Uzza (69),
read live 2026-12-09 - on a flask trip inside the finished-order gap, because
while an order stands their family job is `raid:moltencore` and nothing
crafts. The gap itself is #3871's rule and its own draft; this module is the
grouping layer that rides the gap: who leads the trip, which free guildmates
come along, and when the group forms, holds or disbands. WHAT the trip is for
comes from `flasktrip.decide` - the caller reads that step's kind and aim
into the facts below, and this module never re-derives it.

THE ONE PRECEDENCE RULE. An order always wins. A live order forms nothing and
ends any live trip the same pass - a raid job is the family's whole work and a
trip that kept a raid-job member would be two writers on one body, the
failure class the #3743 raid-job rewrite already paid for. No payload this
module returns ever names a member whose job is a raid job (`jobs.is_raid_job`),
and helpers are only ever members with NO job at all: the profession loop owns
the job column in the gap, and a body with a job on it is already spoken for.

WHO LEADS. The family's master crafter for the trip's trade: the highest
trade value that is not the head and not on a raid job. The head is never
grouped and never leads - the head directs the raid, and the trip exists to
get the CRAFTER to the recipe, not to move the head. Ties break by name so
two passes over the same facts read the same answer.

A LEADER MAY HAVE A GAP JOB. The helpers must be free, but the master crafter
may carry a profession-loop job word - the trip IS their gap work, and the
bridge runner keeps that word where it is: the profession loop owns the job
column in the gap, and a second writer on it is the collision class #3743
already paid for, so the runner forms the group and lets the loop's own
TRAIN, GATHER and recipe passes drive the step's work. This module decides
the group; it writes no jobs, sets no parties and touches no rows (the
deathparty shape: planner first, runner the next slice).

PURE: facts in, one Action out. No MySQL, no clock (the caller passes `now`
as a fact), no Discord, no job writes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import jobs

SOURCE = "craftpug"

# A party is five bodies on this realm, so a trip is a leader and at most
# four helpers. The cap is the game's, not a taste: six names in a party
# payload would order a party the worldserver must refuse.
MAX_TRIP_MEMBERS = 5

# How long a formed trip may hold before it is disbanded and the facts are
# re-read. Long enough to cover a gather loop or a trainer visit, short
# enough that a stale trip cannot outlive the gap it was born in - the
# caller re-plans every pass and FORM is cheap.
PARTY_SECONDS = 1800

# The words. FORM starts a trip, HOLD keeps an existing one walking,
# DISBAND ends one, NONE is the honest no-op.
FORM = "form"
HOLD = "hold"
DISBAND = "disband"
NONE = "none"


@dataclass(frozen=True)
class Trip:
    """A trip group this module would start. `kind` and `aim` are the trip's
    purpose, read from flasktrip's step by the caller (a recipe hunt in a
    dungeon, a trainer visit, a gather loop); `why` names every fact the form
    leaned on, so a reader can check the order against the facts."""

    leader: str
    helpers: tuple = ()
    kind: str = ""
    aim: str = ""
    why: str = ""

    def names(self) -> tuple:
        """Everybody the payload names, leader first - the list a test holds
        to `jobs.is_raid_job` and a runner walks."""
        return (self.leader,) + tuple(self.helpers)


@dataclass(frozen=True)
class TripState:
    """A trip the caller believes is still live, as they read it this pass:
    who it named and when it formed, in the caller's seconds."""

    leader: str
    helpers: tuple = ()
    formed: int = 0

    def names(self) -> tuple:
        return (self.leader,) + tuple(self.helpers)


@dataclass(frozen=True)
class Facts:
    """One pass's facts about the gap and one family.

    `order_live` is a raid order standing right now; `order_queued` is the
    next order already queued behind a finished one, waiting for the craft
    turn - a queued order does NOT end the gap (the gap rule owns that), and
    this module carries it only so a form's `why` can say the gap is borrowed
    time. `gap_live` is the finished-order gap itself, consumed as a fact:
    #3871's draft owns the rule and this module never re-derives it.

    `jobs` is name -> job word ("" when free) for the family roster, the
    column the profession loop owns in the gap; `head` is the raid head's
    name; `trades` is name -> trade skill value for `trade`, the trip's
    trade. `kind`/`aim` are the trip's purpose, read from flasktrip's step.
    """

    now: int
    order_live: bool = False
    order_queued: bool = False
    gap_live: bool = False
    jobs: dict = field(default_factory=dict)
    head: str = ""
    trades: dict = field(default_factory=dict)
    trade: str = "alchemy"
    kind: str = ""
    aim: str = ""


@dataclass(frozen=True)
class Action:
    """The pass's answer. `trip` is set only for FORM; `why` names what the
    answer leaned on, for every word."""

    word: str
    trip: Trip | None = None
    why: str = ""


def master_crafter(facts: Facts, taken=()) -> str | None:
    """The family's highest trade value that may still lead: not the head,
    not on a raid job, not already on another trip. Ties break by name.

    PUBLIC so the bridge runner reads the same subject `plan` would pick
    without restating the rule (the runner needs the subject BEFORE the plan,
    because the trip step it feeds the plan is the subject's own)."""
    taken = frozenset(taken or ())
    best = None
    for name, value in (facts.trades or {}).items():
        name = str(name)
        if name == facts.head or name in taken:
            continue
        if jobs.is_raid_job((facts.jobs or {}).get(name, "")):
            continue
        if (
            best is None
            or int(value) > int(facts.trades[best])
            or (int(value) == int(facts.trades[best]) and name < best)
        ):
            best = name
    return best


def _helpers(facts: Facts, leader: str, taken: frozenset) -> tuple:
    """Free familymates for the trip: no job at all, not the head, not the
    leader, not already on another trip, by name so two passes agree."""
    out = []
    for name in sorted((facts.jobs or {})):
        if name in (facts.head, leader) or name in taken:
            continue
        if (facts.jobs or {}).get(name, ""):
            continue
        out.append(name)
        if len(out) >= MAX_TRIP_MEMBERS - 1:
            break
    return tuple(out)


def plan(facts: Facts, state: TripState | None = None, taken=()) -> Action:
    """The next action for one family's trip, order precedence first.

    `taken` names everybody already on another family's trip this pass, so no
    body is named twice; the caller folds every family's answers back into it.
    """
    taken = frozenset(taken or ())

    # THE ORDER ALWAYS WINS.
    if facts.order_live:
        if state is not None:
            return Action(
                DISBAND,
                why="%s's trip ends: a raid order stands, and no trip holds a "
                "member whose family is ordered" % state.leader,
            )
        return Action(
            NONE,
            why="no trip forms while an order stands: the family job is the "
            "raid, and that is the freeze #3765 records",
        )

    # A LIVE TRIP: hold it while the gap lasts, end it the pass the gap does.
    if state is not None:
        frozen = [
            name
            for name in state.names()
            if jobs.is_raid_job((facts.jobs or {}).get(name, ""))
        ]
        if frozen:
            return Action(
                DISBAND,
                why="%s's trip ends: %s now hold(s) a raid job, and the "
                "order wins even inside the gap" % (state.leader, ", ".join(frozen)),
            )
        if not facts.gap_live:
            return Action(
                DISBAND,
                why="%s's trip ends: the profession gap closed, and the trip "
                "cannot outlive the gap it was born in" % state.leader,
            )
        if facts.now - int(state.formed) >= PARTY_SECONDS:
            return Action(
                DISBAND,
                why="%s's trip is stale (%d s held, the trip cap is %d s): "
                "disband and re-read the facts before naming anybody again"
                % (state.leader, facts.now - int(state.formed), PARTY_SECONDS),
            )
        return Action(
            HOLD,
            why="%s's trip holds: the gap is live, no order stands%s, and "
            "the trip is %d s old"
            % (
                state.leader,
                " (the next order is queued, the gap still holds)"
                if facts.order_queued
                else "",
                facts.now - int(state.formed),
            ),
        )

    # NO TRIP YET: form only inside the gap.
    if not facts.gap_live:
        return Action(
            NONE,
            why="no gap holds and no trip is live, so nothing forms: the "
            "family jobs are the raid heads', not this module's",
        )
    leader = master_crafter(facts, taken)
    if leader is None:
        return Action(
            NONE,
            why="the gap is live but nobody may lead %s's trip: the only "
            "%s holders are the head or a raid-job member" % (facts.trade, facts.trade),
        )
    helpers = _helpers(facts, leader, taken)
    return Action(
        FORM,
        Trip(
            leader,
            helpers,
            kind=facts.kind,
            aim=facts.aim,
            why="%s leads %s's trip%s: the gap is live%s, %s is the family's "
            "master %s crafter (not the head), and the %d helper(s) are free "
            "guildmates - no member on any job, and none on a raid job, is "
            "named in it"
            % (
                leader,
                facts.kind or facts.trade,
                " (to %s)" % facts.aim if facts.aim else "",
                " with the next order queued behind it" if facts.order_queued else "",
                leader,
                facts.trade,
                len(helpers),
            ),
        ),
    )
