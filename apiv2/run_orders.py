"""GET /api/v2/run-orders - live status and run records for talk-ordered runs (#4623).

Read-only, like every route under /api/v2. Reads `overseer_ordered_run` and
joins each order's live state against `overseer_dungeon_queue`,
`overseer_dungeon_run`, and `overseer_dungeon_run_event` via
`talkorder.derive_state`.
"""

from __future__ import annotations

import json

import council
import raidrun
import talkorder

DEFAULT_LIMIT = 10
MAX_LIMIT = 50

_QUEUE_SQL = (
    "SELECT id, family, keyword, status, created_at, started_at, finished_at "
    "FROM overseer_dungeon_queue "
    "WHERE family = %s AND keyword = %s AND created_at >= %s - INTERVAL 10 SECOND "
    "ORDER BY id ASC LIMIT 1"
)

_QUEUE_BOUNDED_SQL = (
    "SELECT id, family, keyword, status, created_at, started_at, finished_at "
    "FROM overseer_dungeon_queue "
    "WHERE family = %s AND keyword = %s AND created_at >= %s - INTERVAL 10 SECOND "
    "AND created_at < %s "
    "ORDER BY id ASC LIMIT 1"
)

_RUN_SQL = (
    "SELECT id, leader_name, map_id, state, outcome, ended_reason, "
    "started_at, ended_at "
    "FROM overseer_dungeon_run "
    "WHERE leader_name = %s AND map_id = %s "
    "AND started_at >= %s - INTERVAL 10 SECOND "
    "ORDER BY started_at ASC, id ASC LIMIT 1"
)

_RUN_BOUNDED_SQL = (
    "SELECT id, leader_name, map_id, state, outcome, ended_reason, "
    "started_at, ended_at "
    "FROM overseer_dungeon_run "
    "WHERE leader_name = %s AND map_id = %s "
    "AND started_at >= %s - INTERVAL 10 SECOND AND started_at < %s "
    "ORDER BY started_at ASC, id ASC LIMIT 1"
)

_EVENTS_SQL = (
    "SELECT kind, detail, created_at "
    "FROM overseer_dungeon_run_event "
    "WHERE family = %s AND created_at >= %s - INTERVAL 10 SECOND "
    "ORDER BY id ASC LIMIT 200"
)

_EVENTS_BOUNDED_SQL = (
    "SELECT kind, detail, created_at "
    "FROM overseer_dungeon_run_event "
    "WHERE family = %s AND created_at >= %s - INTERVAL 10 SECOND "
    "AND created_at < %s "
    "ORDER BY id ASC LIMIT 200"
)


def _leader_for(row: dict, family: str) -> str:
    raw = row.get("party_json")
    if isinstance(raw, str) and raw:
        try:
            party = json.loads(raw)
            if isinstance(party, list) and party and isinstance(party[0], str):
                return party[0]
        except (TypeError, ValueError):
            pass
    return family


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
    rd = ctx.read
    rows = rd.rows(talkorder.RECENT_SQL, (limit,), what=talkorder.TABLE)
    # `rows` is newest-first; track the immediately newer order's `created_at`
    # per (family, keyword) and per family so an older order never inherits a
    # later order's queue row, run row, or events.
    next_for_fk: dict[tuple[str, str], object] = {}
    next_for_family: dict[str, object] = {}
    for row in rows:
        family = str(row.get("family") or "")
        keyword = str(row.get("keyword") or "")
        leader = _leader_for(row, family)
        created_at = row.get("created_at")
        fk = (family.lower(), keyword.lower())
        fk_upper = next_for_fk.get(fk)
        fam_upper = next_for_family.get(family.lower())
        if created_at:
            next_for_fk[fk] = created_at
            next_for_family[family.lower()] = created_at

        if not created_at:
            q_rows = []
            r_rows = []
            events = []
        else:
            if fk_upper is not None:
                q_rows = rd.rows(
                    _QUEUE_BOUNDED_SQL,
                    (family, keyword, created_at, fk_upper),
                    what="overseer_dungeon_queue",
                )
            else:
                q_rows = rd.rows(
                    _QUEUE_SQL,
                    (family, keyword, created_at),
                    what="overseer_dungeon_queue",
                )
            map_id = _map_id_for(keyword)
            if map_id is None:
                r_rows = []
            elif fk_upper is not None:
                r_rows = rd.rows(
                    _RUN_BOUNDED_SQL,
                    (leader, map_id, created_at, fk_upper),
                    what="overseer_dungeon_run",
                )
            else:
                r_rows = rd.rows(
                    _RUN_SQL,
                    (leader, map_id, created_at),
                    what="overseer_dungeon_run",
                )
            if fam_upper is not None:
                events = rd.rows(
                    _EVENTS_BOUNDED_SQL,
                    (family, created_at, fam_upper),
                    what="overseer_dungeon_run_event",
                )
            else:
                events = rd.rows(
                    _EVENTS_SQL,
                    (family, created_at),
                    what="overseer_dungeon_run_event",
                )
        queue_row = q_rows[0] if q_rows else None
        run_row = r_rows[0] if r_rows else None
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
