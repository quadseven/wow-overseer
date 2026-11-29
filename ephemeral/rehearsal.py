"""The rehearsal measures: what one raid night in a rehearsal world reports (#2574).

A rehearsal world is an ephemeral world whose databases are a logical copy of
the realm's, so a forty-seat raid can be formed, walked in and pulled long
before the realm earns one. This module turns the rows that night leaves into
the numbers the ticket asks for:

- raid formed to all inside: the FORM -> ASSEMBLE phase row to the ENTER ->
  HOLD one (the head goes through the door last), with the ASSEMBLE -> ENTER
  row's "N of M raiders at the door";
- each wipe, its attempt and its recovery time: the wipe row to the next
  phase row out of RECOVER;
- first pull to first boss: the first HOLD -> CLEAR row to the first boss row.
  The rows cannot tell trash from the boss fight, so this is both;
- the loot council: each drop of the night on the raid map, by status and by
  who decided it, and how long each decision took;
- stall rows (regroup, dc_skip, stalled, staging_stall) by kind, and the travel
  refusals of seated raiders inside the night.

PURE MODULE: rows in, numbers and sentences out. `READS` holds the SELECTs a
caller runs through the guard's read-only `query()`; every time comes back as
Unix seconds, and `eph rehearsal-report` measures those rows. The row shapes
are the ones mod-overseer writes:
`RaidTimelineEvents` for `overseer_dungeon_run_event`, the loot council and the
travel refusal tables for the rest.

The grant flag's scope rule lives here too: `grant_flag_carriers` names every
deployment file, outside the ephemeral and rehearsal example configs, whose
text carries the harness grants line or a variable that carries it, so the
organic deployment can never enable grants; `eph grants-scope` runs it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

MOLTEN_CORE = "moltencore"
MOLTEN_CORE_MAP = 409
STALL_KINDS = ("regroup", "dc_skip", "stalled", "staging_stall")

# The harness grants line and the two variables that carry it.
GRANT_FLAG_MARKERS = (
    "grants: enabled",
    "EPH_HARNESS_GRANTS",
    "REHEARSAL_GRANTS_ENABLED",
)
# The only deployment files allowed to carry it: the two example configs.
GRANT_FLAG_HOMES = frozenset(
    {"data/ephemeral/config.example.env", "data/rehearsal/config.example.env"}
)
# Not deployment files: the guard, its tests and the docs name the flag by design.
GRANT_FLAG_EXEMPT_PREFIXES = ("ephemeral/", "rehearsal/", "tests/", "docs/")

_AT_DOOR = re.compile(r"(\d+) of (\d+) raiders at the door")

READ_COLUMNS = {
    "overseer_dungeon_run_event": (
        "family", "portal", "run_number", "phase", "kind", "detail", "created_at",
    ),
    "overseer_loot_council": (
        "family", "map", "item_name", "status", "decided_by", "opened_at", "decided_at",
    ),
    "overseer_travel_refusal": ("name", "refused_target", "reason", "refused_at"),
    "overseer_raid_seat": ("family", "keyword", "name"),
}  # fmt: skip
READS = {
    "events": (
        "SELECT `family`, `portal`, `run_number`, `phase`, `kind`, `detail`, "
        "UNIX_TIMESTAMP(`created_at`) AS `created_at` "
        "FROM `acore_characters`.`overseer_dungeon_run_event` "
        "WHERE `family` = %s AND `portal` = %s ORDER BY `created_at`, `id`"
    ),
    "loot": (
        "SELECT `family`, `map`, `item_name`, `status`, `decided_by`, "
        "UNIX_TIMESTAMP(`opened_at`) AS `opened_at`, "
        "UNIX_TIMESTAMP(`decided_at`) AS `decided_at` "
        "FROM `acore_characters`.`overseer_loot_council` WHERE `family` = %s"
    ),
    "refusals": (
        "SELECT `name`, `refused_target`, `reason`, `refused_at` "
        "FROM `acore_characters`.`overseer_travel_refusal`"
    ),
    "seats": (
        "SELECT `name` FROM `acore_characters`.`overseer_raid_seat` "
        "WHERE `family` = %s AND `keyword` = %s"
    ),
}


@dataclass(frozen=True)
class Wipe:
    attempt: int
    at: int
    recovery_seconds: int | None


@dataclass(frozen=True)
class Loot:
    drops: int
    by_status: dict
    decided_by: dict
    decision_seconds: tuple


@dataclass(frozen=True)
class Measures:
    formed_at: int | None
    inside_at: int | None
    ended_at: int | None
    at_door: int | None
    in_raid: int | None
    wipes: tuple
    first_pull_to_first_boss_seconds: int | None
    bosses: int
    stalls: dict
    loot: Loot
    travel_refusals: tuple

    @property
    def formed_to_inside_seconds(self) -> int | None:
        if self.formed_at is None or self.inside_at is None:
            return None
        return self.inside_at - self.formed_at


def _is_phase(row: dict, start: str) -> bool:
    return row.get("kind") == "phase" and str(row.get("detail") or "").startswith(start)


def _first(rows: list, test, after: int | None = None) -> dict | None:
    for row in rows:
        if (after is None or row["created_at"] >= after) and test(row):
            return row
    return None


def _at(row: dict | None) -> int | None:
    return None if row is None else row["created_at"]


def _night(events: list, family: str, keyword: str) -> list:
    """The family's raid rows from the raid forming to the row back to IDLE."""
    rows = sorted(
        (e for e in events if e.get("family") == family and e.get("portal") == keyword),
        key=lambda e: e["created_at"],
    )
    formed = _first(rows, lambda r: _is_phase(r, "FORM -> ASSEMBLE"))
    if formed is None:
        return []
    start = rows.index(formed)
    for i, row in enumerate(rows[start:], start):
        if _is_back_to_idle(row):
            return rows[start : i + 1]
    return rows[start:]


def _is_back_to_idle(row: dict) -> bool:
    transition = str(row.get("detail") or "").split(":", 1)[0]
    return row.get("kind") == "phase" and transition.endswith("-> IDLE")


def _door(rows: list) -> tuple:
    row = _first(rows, lambda r: _is_phase(r, "ASSEMBLE -> ENTER"))
    found = _AT_DOOR.search(str(row.get("detail") or "")) if row else None
    return (int(found[1]), int(found[2])) if found else (None, None)


def _wipes(rows: list) -> tuple:
    out = []
    for n, row in enumerate((r for r in rows if r.get("kind") == "wipe"), 1):
        back = _first(rows, lambda r: _is_phase(r, "RECOVER -> "), row["created_at"])
        seconds = None if back is None else back["created_at"] - row["created_at"]
        out.append(Wipe(attempt=n, at=row["created_at"], recovery_seconds=seconds))
    return tuple(out)


def _first_boss(rows: list) -> int | None:
    pull = _at(_first(rows, lambda r: _is_phase(r, "HOLD -> CLEAR")))
    if pull is None:
        return None
    boss = _at(_first(rows, lambda r: r.get("kind") == "boss", pull))
    return None if boss is None else boss - pull


def _inside(start: int | None, end: int | None, at) -> bool:
    return start is not None and at is not None and start <= at <= end


def _loot(rows: list, family: str, map_id: int, start, end) -> Loot:
    drops = [
        r
        for r in rows
        if r.get("family") == family
        and r.get("map") == map_id
        and _inside(start, end, r.get("opened_at"))
    ]
    decided = [r for r in drops if r.get("decided_by")]
    return Loot(
        drops=len(drops),
        by_status=dict(Counter(str(r.get("status") or "") for r in drops)),
        decided_by=dict(Counter(r["decided_by"] for r in decided)),
        decision_seconds=tuple(
            r["decided_at"] - r["opened_at"]
            for r in decided
            if r.get("decided_at") is not None
        ),
    )


def _refusals(rows: list, seats, start, end) -> tuple:
    # A bare string would split into letters and None would not iterate:
    # both are a caller's mistake, so say so instead of guessing.
    if not isinstance(seats, (list, tuple)):
        raise TypeError("seats must be a list or tuple of names")
    names = set(seats)
    # READS["refusals"] always selects name and refused_at, both NOT NULL in
    # the table, so a row without them is corrupt input: let the KeyError
    # stop the report rather than skip the row and under-count refusals.
    return tuple(
        (r["name"], r["refused_at"], r.get("refused_target") or "")
        for r in sorted(rows, key=lambda r: (r.get("refused_at") or 0, r["name"]))
        if r["name"] in names and _inside(start, end, r.get("refused_at"))
    )


def measure(
    events: list,
    councils: list,
    refusals: list,
    *,
    seats,
    family: str,
    keyword: str = MOLTEN_CORE,
    map_id: int = MOLTEN_CORE_MAP,
) -> Measures:
    """One family's raid night, from the rows the three tables hold."""
    rows = _night(events, family, keyword)
    start = _at(rows[0]) if rows else None
    end = _at(rows[-1]) if rows else None
    at_door, in_raid = _door(rows)
    return Measures(
        formed_at=start,
        inside_at=_at(_first(rows, lambda r: _is_phase(r, "ENTER -> HOLD"))),
        ended_at=end,
        at_door=at_door,
        in_raid=in_raid,
        wipes=_wipes(rows),
        first_pull_to_first_boss_seconds=_first_boss(rows),
        bosses=sum(1 for r in rows if r.get("kind") == "boss"),
        stalls=dict(Counter(r["kind"] for r in rows if r.get("kind") in STALL_KINDS)),
        loot=_loot(councils, family, map_id, start, end),
        travel_refusals=_refusals(refusals, seats, start, end),
    )


def _seconds(value: int | None) -> str:
    return "not reached" if value is None else f"{value} s"


def _counts(counts: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none"


def _wipe_line(wipe: Wipe) -> str:
    if wipe.recovery_seconds is None:
        return f"wipe {wipe.attempt}: not recovered"
    return f"wipe {wipe.attempt}: recovered in {wipe.recovery_seconds} s"


def report_lines(m: Measures) -> list:
    """The measures as plain sentences, one per line, for the ticket."""
    inside = _seconds(m.formed_to_inside_seconds)
    if m.formed_to_inside_seconds is not None and m.in_raid:
        inside += f" ({m.at_door} of {m.in_raid} at the door)"
    lines = [f"formed to all inside: {inside}"]
    lines.append(f"wipes: {len(m.wipes)}")
    lines.extend(_wipe_line(w) for w in m.wipes)
    lines.append(
        "first pull to first boss (trash included): "
        + _seconds(m.first_pull_to_first_boss_seconds)
    )
    lines.append(f"bosses credited: {m.bosses}")
    lines.append(
        f"loot council: {m.loot.drops} drops; status {_counts(m.loot.by_status)}; "
        f"decided by {_counts(m.loot.decided_by)}; decision seconds "
        + (", ".join(str(s) for s in m.loot.decision_seconds) or "none")
    )
    lines.append(f"stall rows: {_counts(m.stalls)}")
    refused = ", ".join(f"{name} ({aim})" for name, _, aim in m.travel_refusals)
    lines.append(f"travel refusals: {refused or 'none'}")
    return lines


def is_deployment_file(rel: str) -> bool:
    """Every tracked file outside the guard's own package, the tests and the docs."""
    return not rel.startswith(GRANT_FLAG_EXEMPT_PREFIXES)


def grant_flag_carriers(files, read) -> list:
    """The deployment files, outside the two homes, whose text carries the flag."""
    return [
        rel
        for rel in files
        if rel not in GRANT_FLAG_HOMES
        and is_deployment_file(rel)
        and any(marker in read(rel) for marker in GRANT_FLAG_MARKERS)
    ]
