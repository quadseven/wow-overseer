"""GET /api/v2/run-orders - live status and run records for talk-ordered runs (#4623).

Read-only, like every route under /api/v2. Reads `overseer_ordered_run` and
joins each order's live state against `overseer_dungeon_queue`,
`overseer_dungeon_run`, and `overseer_dungeon_run_event` via
`talkorder.derive_state`.
"""

from __future__ import annotations

import council
import raidrun
import realmread
import talkorder

DEFAULT_LIMIT = 10
MAX_LIMIT = 50

_QUEUE_SQL = (
    "SELECT id, family, keyword, status, created_at, started_at, finished_at "
    "FROM overseer_dungeon_queue "
    "WHERE family = %s AND keyword = %s AND created_at >= %s - INTERVAL 10 SECOND "
    "ORDER BY id DESC LIMIT 1"
)

_RUN_SQL = (
    "SELECT id, leader_name, map_id, state, outcome, ended_reason, "
    "started_at, ended_at "
    "FROM overseer_dungeon_run "
    "WHERE map_id = %s AND started_at >= %s - INTERVAL 10 SECOND "
    "ORDER BY started_at DESC, id DESC LIMIT 1"
)

_EVENTS_SQL = (
    "SELECT kind, detail, created_at "
    "FROM overseer_dungeon_run_event "
    "WHERE family = %s AND created_at >= %s - INTERVAL 10 SECOND "
    "ORDER BY id ASC LIMIT 200"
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


def run_orders(query: dict, ctx) -> tuple[int, dict]:
    """Return recent talk-ordered runs with their live derived state."""
    limit = _parse_limit(query or {})
    orders: list[dict] = []
    with realmread.Session(ctx.connect) as rd:
        rows = rd.rows(talkorder.RECENT_SQL, (limit,), what=talkorder.TABLE)
        for row in rows:
            family = str(row.get("family") or "")
            keyword = str(row.get("keyword") or "")
            created_at = row.get("created_at")
            q_rows = (
                rd.rows(
                    _QUEUE_SQL,
                    (family, keyword, created_at),
                    what="overseer_dungeon_queue",
                )
                if created_at
                else []
            )
            queue_row = q_rows[0] if q_rows else None
            map_id = _map_id_for(keyword)
            r_rows = (
                rd.rows(
                    _RUN_SQL,
                    (map_id, created_at),
                    what="overseer_dungeon_run",
                )
                if map_id is not None and created_at
                else []
            )
            run_row = r_rows[0] if r_rows else None
            events = (
                rd.rows(
                    _EVENTS_SQL,
                    (family, created_at),
                    what="overseer_dungeon_run_event",
                )
                if created_at
                else []
            )
            orders.append(
                talkorder.derive_state(
                    row,
                    queue_row=queue_row,
                    run_row=run_row,
                    events=events,
                )
            )
    return 200, {"orders": orders}


ROUTES = {"/api/v2/run-orders": run_orders}
