"""GET /api/v2/run-orders?limit= - live status and run records for talk-ordered runs (#4623).

Read-only, like every route under /api/v2. Reads `overseer_ordered_run` and
joins each order's live state against `overseer_dungeon_queue`,
`overseer_dungeon_run`, and `overseer_dungeon_run_event` via
`talkorder.derive_state`.
"""

from __future__ import annotations

import council
import raidrun
import talkorder

DEFAULT_LIMIT = 10
MAX_LIMIT = 50

# No newer order bounds the family's latest one.
_NO_UPPER = "9999-12-31 00:00:00"

_QUEUE_SQL = (
    "SELECT id, family, keyword, status, created_at, started_at, finished_at "
    "FROM overseer_dungeon_queue "
    "WHERE family = %s AND keyword = %s "
    "AND created_at >= %s - INTERVAL 10 SECOND AND created_at < %s "
    "ORDER BY id ASC LIMIT 1"
)

# The family's newest run, by the family the module stamps on the row: the
# leader's name there is whoever crossed the door first. Wings share a map, and
# only a completed run's row names its door, so a run whose timeline names
# another door is left out.
_RUN_SQL = (
    "SELECT r.id, r.leader_name, r.map_id, r.state, r.outcome, r.ended_reason, "
    "r.started_at, r.ended_at "
    "FROM overseer_dungeon_run r "
    "WHERE r.family = %s AND r.map_id = %s "
    "AND r.started_at >= %s - INTERVAL 10 SECOND AND r.started_at < %s "
    "AND r.portal_keyword IN ('', %s) "
    "AND NOT EXISTS (SELECT 1 FROM overseer_dungeon_run_event e "
    "WHERE e.run_id = r.id "
    "AND e.portal COLLATE utf8mb4_unicode_ci NOT IN ('', %s)) "
    "ORDER BY r.started_at DESC, r.id DESC LIMIT 1"
)

# The newest events, so a long night's clear is never past the limit.
_EVENTS_SQL = (
    "SELECT run_id, kind, detail, created_at "
    "FROM overseer_dungeon_run_event "
    "WHERE family = %s "
    "AND created_at >= %s - INTERVAL 10 SECOND AND created_at < %s "
    "AND portal IN ('', %s) "
    "ORDER BY id DESC LIMIT 200"
)


def _map_id_for(keyword: str) -> int | None:
    if keyword == raidrun.UPPER_SPIRE:
        return raidrun.UPPER_SPIRE_MAP
    if keyword == raidrun.MOLTEN_CORE:
        return raidrun.MOLTEN_CORE_MAP
    entry = council.DUNGEON_KEYWORDS.get(keyword)
    return entry[0] if entry else None


def _parse_limit(query: dict) -> int:
    raw = (query.get("limit") or [str(DEFAULT_LIMIT)])[0]
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_LIMIT
    return max(1, min(n, MAX_LIMIT))


def live_facts(rd, rows: list):
    """Yield (order row, its queue row, its newest run row, its events
    oldest first) for each of `rows`, which are newest first.

    The queue and run reads stop at the family's next newer order for the same
    dungeon, and the event read at its next newer order for any, so an older
    order never inherits a later one's. An order that has ended is its own
    record, and nothing is read for it.
    """
    next_for_fk: dict[tuple[str, str], object] = {}
    next_for_family: dict[str, object] = {}
    for row in rows:
        family = str(row.get("family") or "")
        keyword = str(row.get("keyword") or "")
        created_at = row.get("created_at")
        fk = (family.lower(), keyword.lower())
        fk_upper = next_for_fk.get(fk, _NO_UPPER)
        fam_upper = next_for_family.get(family.lower(), _NO_UPPER)
        if created_at:
            next_for_fk[fk] = created_at
            next_for_family[family.lower()] = created_at
        if not created_at or row.get("ended_at"):
            yield row, None, None, []
            continue
        queue_rows = rd.rows(
            _QUEUE_SQL,
            (family, keyword, created_at, fk_upper),
            what="overseer_dungeon_queue",
        )
        map_id = _map_id_for(keyword)
        run_rows = (
            []
            if map_id is None
            else rd.rows(
                _RUN_SQL,
                (family, map_id, created_at, fk_upper, keyword, keyword),
                what="overseer_dungeon_run",
            )
        )
        events = rd.rows(
            _EVENTS_SQL,
            (family, created_at, fam_upper, keyword),
            what="overseer_dungeon_run_event",
        )
        yield (
            row,
            queue_rows[0] if queue_rows else None,
            run_rows[0] if run_rows else None,
            events[::-1],
        )


def run_orders(query: dict, ctx) -> tuple[int, dict]:
    """Return recent talk-ordered runs with their live derived state."""
    limit = _parse_limit(query or {})
    rows = ctx.read.rows(talkorder.RECENT_SQL, (limit,), what=talkorder.TABLE)
    orders = [
        talkorder.derive_state(row, queue_row=queue, run_row=run, events=events)
        for row, queue, run, events in live_facts(ctx.read, rows)
    ]
    return 200, {"orders": orders}


ROUTES = {"/api/v2/run-orders": run_orders}
