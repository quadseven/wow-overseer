"""The Molten Core first-kill order that writes itself.

WHAT THIS IS FOR. A Molten Core first-kill order is otherwise written only when
a person types one. Where the guild's eligible approved seats already meet the
first-kill quorum, this pass offers the same order the Upper Spire run writes
for itself (spirerun.order_slot), through the same queue row a typed first-kill
order writes. The queue then seats and starts it by the existing path.

ONLY A READY RAID (#3805). The quorum counts a seat only at level 60 (gate).
An order written on 2026-11-28 stood 'active' for eight days and held both
families out of every other run. An order already standing is held by the
same gate (standing): parked and, when started, put back to 'queued', never
cancelled, so the family levels and runs dungeons meanwhile; it starts again
once the gate passes.

ONLY SEATS THAT CAN WALK TO THE DOOR. The module fetches no seat from another
continent, so a seat there never joins the quorum at the door and does not
count when an order is written or started. A started order is not held to it:
a seat that wanders off does not put a raid under way back.

IT ENDS LIKE THE UPPER SPIRE'S (ending). A started order of this module's own
ends on a clear, after the failed door walks or at the night's ceiling
(spirerun.ending), and the next one waits out the same rest (waiting).

NO ATTUNEMENT IN THE GATE. On this realm acore_world.dungeon_access_template
id 24 (map 409) asks only min_level 50, and dungeon_access_requirements has no
row for it, so Molten Core needs neither Attunement to the Core nor a key.

OFF BY DEFAULT. The operator turns it on with RAID_MC_SELF_ORDER=1 in the
bridge's environment (see docs/OPERATIONS.md). Off, the bridge still reads the
decision and logs it with the switch as the reason (off_line), never an order.

PURE MODULE, same seam as spirerun.py: rows in, decisions out, nothing that
talks to MySQL. bridge.py runs the statements named here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import campaignplan
import campaignqueue
import council
import raidrun
import spirerun

KEYWORD = raidrun.MOLTEN_CORE
SOURCE = campaignqueue.MC_FIRST_KILL_SOURCE
ENV = "RAID_MC_SELF_ORDER"

ORDER = "order"
SHORT = "short"
WAIT = "wait"

LAST_SQL = spirerun.LAST_SQL
STANDING_SQL = spirerun.STANDING_SQL
ORDER_SQL = (
    "INSERT INTO overseer_dungeon_queue "
    "(family, position, keyword, runs_wanted, source, first_kill) "
    "SELECT %s, %s, %s, %s, %s, 1 FROM (SELECT 1) AS one WHERE NOT EXISTS ("
    "SELECT 1 FROM overseer_dungeon_queue p WHERE p.family = %s AND p.keyword = %s "
    "AND p.status IN ('queued', 'active'))"
)


# A first kill wants the level cap, not the door's level 50 floor
# (raidrun.MIN_LEVEL): a raider under it is still levelling.
FLOOR = campaignplan.LEVEL_CAP


@dataclass(frozen=True)
class Readiness:
    """Each approved seat's level and continent, by casefolded name."""

    levels: dict
    # A seat inside a dungeon is on its entrance's continent. None when the map
    # was not read or stands on no known continent.
    continents: dict

    @classmethod
    def read(cls, level_rows: list) -> Readiness:
        """From raidrun.ELIGIBILITY_SQL rows."""
        rows = {str(r.get("name") or "").casefold(): r for r in level_rows or []}
        return cls(
            {name: int(r.get("level") or 0) for name, r in rows.items()},
            {name: council.continent_of(r.get("map")) for name, r in rows.items()},
        )

    def at_floor(self, name: str) -> bool:
        return self.levels.get(str(name).casefold(), 0) >= FLOOR

    def overseas(self, name: str) -> bool:
        """Whether the seat is known to be on another continent than the door."""
        door = council.continent_of(raidrun.MOLTEN_CORE_MAP)
        return self.continents.get(str(name).casefold()) not in (None, door)


def _members(lineup: dict) -> list:
    return [m for g in lineup.get("groups") or [] for m in g.get("members") or []]


def _counts(members: list) -> tuple:
    """(seats, tanks, healers) of `members`, in the quorum's order."""
    roles = [m.get("role") for m in members]
    return len(roles), roles.count("tank"), roles.count("healer")


def _overseas_line(away: list, have: tuple, quorum: tuple) -> str:
    """The seats left out for being on another continent, with each role
    `have` is short of, or "" when nobody is."""
    if not away:
        return ""
    seats, *roles = _counts(away)
    said = ["%d seats" % seats]
    for left_out, still_here, want, name in zip(
        roles, have[1:], quorum[1:], ("tanks", "healers"), strict=True
    ):
        if still_here < want:
            said.append("%d %s" % (left_out, name))
    return "; on another continent than the door: " + ", ".join(said)


def _gaps(have: tuple, quorum: tuple) -> list:
    return [
        "%d %s" % (want - got, name)
        for got, want, name in zip(
            have, quorum, ("seats", "tanks", "healers"), strict=True
        )
        if got < want
    ]


def gate(
    lineup: dict, ready: Readiness, quorum: tuple, *, started: bool = False
) -> str:
    """Why the raid cannot enter yet, or "" when it can.

    A seat of `lineup` counts toward the quorum only at the level cap and,
    unless the order has `started`, on the door's continent (Readiness.overseas;
    a seat whose map is unknown counts). The line names how many approved seats
    `ready` read are at the cap, what `lineup` lacks, and who is overseas.
    """
    can = [m for m in _members(lineup) if ready.at_floor(m.get("name"))]
    away = [m for m in can if not started and ready.overseas(m.get("name"))]
    have = _counts([m for m in can if m not in away])
    gaps = _gaps(have, quorum)
    if not gaps:
        return ""
    seats = list(ready.levels)
    return "Molten Core waits: %d of %d at level %d; short by %s at level %d%s" % (
        len([n for n in seats if ready.at_floor(n)]),
        len(seats),
        FLOOR,
        ", ".join(gaps),
        FLOOR,
        _overseas_line(away, have, quorum),
    )


# THE HOLD. A started order whose raid cannot enter goes back to 'queued',
# never 'cancelled': the order stands, and returns to 'active' by the queue's
# own start once the gate passes. Guarded on this module's own started row.
YIELD_SQL = (
    "UPDATE overseer_dungeon_queue SET status = 'queued', started_at = NULL "
    "WHERE id = %s AND status = 'active' AND source = %s"
)
# Guarded on this module's own queued row, like YIELD_SQL.
MOVE_SQL = (
    "UPDATE overseer_dungeon_queue SET position = %s "
    "WHERE id = %s AND status = 'queued' AND source = %s"
)
# How often a standing hold is said again, under nowstatus.FRESH_SECONDS so
# the family tile keeps the reason while the hold lasts.
SAY_AGAIN_SECONDS = 300


@dataclass(frozen=True)
class Standing:
    """What the hold does with the family's own order this pass.

    row_id    the order's queue id, 0 when the family has none of its own
    put_back  the order was started and goes back to 'queued'
    parked    the order is left out of the family's queue this pass, so the
              planner, the step and every other pass see the family free
    line      why, or "" when there is nothing to say
    move_to   the position a queued order moves to, behind the entry running
              now, or None to leave it where it is
    """

    row_id: int = 0
    put_back: bool = False
    parked: bool = False
    line: str = ""
    move_to: int | None = None


def own_order(rows: list) -> dict | None:
    """The family's pending order this module wrote. A person's order of the
    same raid is the person's to stand or stop, and is never returned."""
    return next(
        (
            r
            for r in rows
            if str(r.get("keyword")) == KEYWORD and r.get("source") == SOURCE
        ),
        None,
    )


def standing(rows: list, gap: str) -> Standing:
    """The hold for one family's pending `rows`, given gate's answer.

    While the raid cannot enter, the order is parked, and a started one is
    put back. Once it can, a queued order moves behind an entry already
    running, so it never starts beside one; then the queue starts it.
    """
    order = own_order(rows)
    if order is None:
        return Standing()
    row_id = int(order["id"])
    if gap:
        if order.get("status") == campaignqueue.ACTIVE:
            return Standing(
                row_id,
                True,
                True,
                gap + "; the order goes back to queued while the family prepares",
            )
        return Standing(
            row_id,
            False,
            True,
            gap + "; the order stays queued while the family prepares",
        )
    running = [
        r for r in rows if r is not order and r.get("status") == campaignqueue.ACTIVE
    ]
    behind = max((int(r["position"]) for r in running), default=-1) + 1
    if order.get("status") == campaignqueue.QUEUED and int(order["position"]) < behind:
        # Behind the running entry, so the queue starts it next and the
        # planner, which plans nothing while an entry waits, chains no other.
        return Standing(
            row_id,
            line="Molten Core can enter; the order waits for %s to finish"
            % ", ".join(str(r.get("keyword")) for r in running),
            move_to=behind,
        )
    return Standing(row_id)


def hold_gate(
    rows: list,
    roster: raidrun.FirstKillRoster,
    lineup: dict,
    ready: Readiness,
    quorum: tuple,
) -> str:
    """The gate the hold reads for the family's own order in `rows`.

    A started order is held on the approved `lineup` wherever its seats are,
    so a raider logging off or crossing the sea does not put it back. A queued
    one is released only on the roster that would form now, the same gate
    decide reads, so the queue never starts an order its formed raid cannot
    take in.
    """
    order = own_order(rows)
    if order is not None and order.get("status") == campaignqueue.ACTIVE:
        return gate(lineup, ready, quorum, started=True)
    return gate(roster.lineup, ready, quorum)


def ending(rows: list, standing: dict) -> campaignqueue.Move | None:
    """The move that ends this module's own started order, or None: the Upper
    Spire's rule (spirerun.ending) over a STANDING_SQL row."""
    return spirerun.ending(
        rows,
        bool(standing.get("cleared")),
        float(standing.get("age") or 0),
        int(standing.get("restages") or 0),
        KEYWORD,
        SOURCE,
        quorum_ended=bool(standing.get("quorum_ended")),
    )


def held(row: dict, parked, judged: bool) -> bool:
    """Whether a queue reader leaves `row` out: a parked order (`parked`
    holds queue ids), or, before any hold pass has `judged` since start-up,
    any queued order of this module's own."""
    if int(row.get("id") or 0) in parked:
        return True
    return (
        not judged
        and row.get("source") == SOURCE
        and str(row.get("keyword")) == KEYWORD
        and row.get("status") == campaignqueue.QUEUED
    )


@dataclass(frozen=True)
class Decision:
    """What this pass does for one family, and the line to log."""

    action: str
    line: str
    slot: spirerun.Slot | None = None


def enabled(environ=None) -> bool:
    """Whether the operator turned the self-order on. Off when unset."""
    env = os.environ if environ is None else environ
    return str(env.get(ENV, "")).strip().lower() in ("1", "true", "yes", "on")


def off_line(decision: Decision) -> str:
    """Why no order is written while the self-order is off, and what `decision`
    says would come next with it on."""
    then = "the raid is ordered now" if decision.action == ORDER else decision.line
    return "the self-order is off (%s), so no order is written; if on: %s" % (
        ENV,
        then,
    )


def waiting(rows: list, last: spirerun.Last | None, now: float) -> str:
    """Why no order is owed yet, or "" when the family may be read.

    Cheap: it reads only the queue, so a family that waits costs no guild read.
    """
    for row in rows:
        if str(row.get("keyword")) == KEYWORD:
            return "waits: a Molten Core order is already %s" % row.get("status")
    ahead = spirerun._stands_ahead(rows)
    if ahead:
        return "waits behind %s" % ", ".join(
            "%s (%s)" % (r.get("keyword"), r.get("status"))
            for r in sorted(ahead, key=lambda r: int(r["position"]))
        )
    if last is not None and spirerun.order_slot([], last, now, KEYWORD) is None:
        return spirerun.wait_line(last, now)
    return ""


def shortage(roster: raidrun.FirstKillRoster, quorum: tuple) -> str:
    """What the eligible seats lack against the quorum, with the role named."""
    roles = [m.get("role") for m in _members(roster.lineup)]
    gaps = _gaps(
        (len(roster.seats), roles.count("tank"), roles.count("healer")), quorum
    )
    return "short by " + ", ".join(gaps) if gaps else ""


def decide(
    rows: list,
    last: spirerun.Last | None,
    now: float,
    roster: raidrun.FirstKillRoster,
    quorum: tuple,
    ready: Readiness,
) -> Decision:
    """Order, say short, or wait. Never rewrites the approved lineup.

    The seats the roster forms must also be able to enter (gate): an order
    for a raid nobody can walk into would stand at the door and hold the
    family out of every other run.
    """
    why = waiting(rows, last, now)
    if why:
        return Decision(WAIT, why)
    if roster.refusal:
        return Decision(SHORT, shortage(roster, quorum) or roster.refusal)
    gap = gate(roster.lineup, ready, quorum)
    if gap:
        return Decision(SHORT, gap)
    slot = spirerun.order_slot(rows, last, now, KEYWORD)
    if slot is None:
        return Decision(WAIT, "waits out its last order")
    return Decision(ORDER, roster.line, slot)
