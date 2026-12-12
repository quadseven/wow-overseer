"""GET /api/v3/quests: broken quests first, one bounded page at a time.

The v2 quest read already joins the classic catalogue to the quest ledger,
but it answers the whole catalogue in catalogue order and its list rows
carry no broken reason. This composes that read in process, ranks broken
work first by a server verdict, and makes one bounded extra ledger read
for the broken rows on the page being served, never for the catalogue.
Attempts stay lazy: the detail read below is the only one that names them.

An unrecognised state is unknown, not healthy. A broken row whose reason
was not recorded, or whose reason read failed, carries null and is named
in the envelope. Nothing here writes to the ledger or repairs a quest.
"""

from __future__ import annotations

import base64
import json
import logging
import time

import questcatalogue
import questledger
from apiv2 import quests as quests_read

from . import _envelope

log = logging.getLogger(__name__)

DEFAULT_LIMIT = 30
MAX_LIMIT = 50
# The page holds at most MAX_LIMIT broken quests; their broken attempt rows
# are read with one row past this bound so a cut read can say it was cut.
MAX_REASON_ROWS = 500
REASON_SQL = (
    "SELECT q.quest, q.reason FROM overseer_quest_ledger q "
    "WHERE q.quest IN ({holes}) AND q.state = %s AND q.reason <> '' "
    "AND NOT EXISTS (SELECT 1 FROM overseer_quest_ledger e "
    "WHERE e.quest = q.quest AND e.state = q.state AND e.reason <> '' "
    "AND (e.first_taken < q.first_taken "
    "OR (e.first_taken = q.first_taken AND e.guid < q.guid))) "
    "ORDER BY q.quest LIMIT 501"
)
# Triage order. Unknown sits behind broken and ahead of every measured
# healthy state, so it can never be drawn as fine.
_RANK = {
    "broken": 0,
    None: 1,
    "abandoned": 2,
    "taken": 3,
    "not_reached": 4,
    "completed": 5,
}
_VERDICTS = {
    "broken": ("bad", "Broken"),
    None: ("unknown", "State not measured"),
    "abandoned": ("warn", "Abandoned"),
    "taken": ("neutral", "Taken"),
    "not_reached": ("neutral", "Not reached"),
    "completed": ("ok", "Completed"),
}
_FIELDS = ("title", "level", "min_level", "zone", "zone_name", "faction")


def _one(query: dict, name: str) -> str | None:
    values = query.get(name)
    return None if not values else str(values[0]).strip()


def _bounded(raw: str | None, low: int, high: int):
    """(value, ok): an absent value is (None, True)."""
    if raw is None or raw == "":
        return None, True
    if not raw.isascii() or not raw.isdigit():
        return None, False
    value = int(raw)
    return (value, True) if low <= value <= high else (None, False)


def _filters(query: dict) -> dict | None:
    faction = (_one(query, "faction") or "").lower()
    status = (_one(query, "status") or "").lower()
    if faction and faction not in questcatalogue.FACTIONS:
        return None
    if status and status not in questledger.STATUS_ORDER:
        return None
    out = {"faction": faction or None, "status": status or None}
    for name, low, high in (
        ("zone", 1, 100000),
        ("level_min", 1, 60),
        ("level_max", 1, 60),
    ):
        value, ok = _bounded(_one(query, name), low, high)
        if not ok:
            return None
        out[name] = value
    if (
        out["level_min"] is not None
        and out["level_max"] is not None
        and out["level_min"] > out["level_max"]
    ):
        return None
    return out


def _limit(query: dict) -> int | None:
    raw = _one(query, "limit")
    if raw is None or raw == "":
        return DEFAULT_LIMIT
    value, ok = _bounded(raw, 1, MAX_LIMIT)
    return value if ok and value is not None else None


def _row(row) -> dict | None:
    if not isinstance(row, dict):
        return None
    ident, attempts = row.get("id"), row.get("attempts")
    if (
        not isinstance(ident, int)
        or isinstance(ident, bool)
        or ident < 1
        or not isinstance(attempts, int)
        or isinstance(attempts, bool)
        or attempts < 0
        or not isinstance(row.get("title"), str)
    ):
        return None
    status = row.get("status")
    status = status if status in questledger.STATUS_ORDER else None
    tone, label = _VERDICTS[status]
    return {
        "id": ident,
        **{field: row.get(field) for field in _FIELDS},
        "status": status,
        "attempts": attempts,
        "reason": None,
        "verdict": {"tone": tone, "label": label},
    }


def _place(row: dict) -> tuple:
    return (_RANK[row["status"]], -row["attempts"], row["id"])


def _cursor(filters: dict, row: dict) -> str:
    raw = json.dumps(
        {"v": 1, "filters": filters, "after": list(_place(row))},
        separators=(",", ":"),
        sort_keys=True,
    )
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _after(raw: str, filters: dict) -> tuple | None:
    if len(raw) > 2048:
        return None
    try:
        held = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(held, dict) or set(held) != {"v", "filters", "after"}:
        return None
    after = held["after"]
    if (
        held["v"] != 1
        or held["filters"] != filters
        or not isinstance(after, list)
        or len(after) != 3
        or not all(isinstance(n, int) and not isinstance(n, bool) for n in after)
        or not 0 <= after[0] <= 5
        or after[1] > 0
        or after[2] < 1
    ):
        return None
    return tuple(after)


def _explained(reason: str) -> str:
    kind = questledger.classify_reason(reason)
    if kind is questledger.BrokenKind.FAILED:
        return "The quest log reported a failure. The cause was not recorded."
    if kind is questledger.BrokenKind.STALLED:
        return quests_read.STALL_REASON_EXPLAINED
    return reason


def _reasons(ctx, page: list) -> tuple[str, list]:
    """Fill broken reasons on this page. (source state, unknowns)."""
    broken = [row for row in page if row["status"] == "broken"]
    if not broken:
        return _envelope.NONE, []
    ids = tuple(row["id"] for row in broken)
    try:
        rows = ctx.read.rows(
            REASON_SQL.format(holes=questledger.holes(len(ids))),
            (*ids, questledger.BROKEN),
            what="overseer_quest_ledger",
        )
    except Exception:  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 quests: the reason read failed")
        return _envelope.FAILED, ["quests.reason"]
    cut = len(rows) > MAX_REASON_ROWS
    first = {}
    for row in rows[:MAX_REASON_ROWS]:
        if isinstance(row, dict) and str(row.get("reason") or "").strip():
            first.setdefault(row.get("quest"), str(row["reason"]).strip())
    for row in broken:
        if row["id"] in first:
            row["reason"] = _explained(first[row["id"]])
    unknowns = []
    if cut:
        unknowns.append("quests.reasons_beyond_the_bound")
    if any(row["reason"] is None for row in broken):
        unknowns.append("quests.reason")
    return (_envelope.PARTIAL if unknowns else _envelope.OK), unknowns


def _failed(now_at: int, filters: dict, limit: int) -> dict:
    data = {
        "filters": filters,
        "quests": None,
        "totals": None,
        "page": {
            "limit": limit,
            "returned": None,
            "next_cursor": None,
            "has_more": None,
        },
    }
    sources = {"quests": _envelope.source(_envelope.FAILED, now_at)}
    return _envelope.envelope(now_at, sources, ["quests", "totals"], data)


def _read_list(filters: dict, ctx) -> dict | None:
    """The v2 list payload, or None when that source did not answer."""
    asked = {k: [str(v)] for k, v in filters.items() if v is not None}
    try:
        code, payload = quests_read.quests(asked, ctx)
    except Exception:  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 quests: the quest read failed")
        return None
    rows = payload.get("quests") if isinstance(payload, dict) else None
    if code != 200 or not isinstance(rows, list):
        log.warning("v3 quests: the quest read answered %d", code)
        return None
    return payload


def _ordered_page(rows: list, after, limit: int) -> tuple[list, bool, int]:
    """(page, has_more, unreadable): shaped, de-duplicated, triage order."""
    shaped = [_row(row) for row in rows]
    unreadable = sum(1 for row in shaped if row is None)
    held = {row["id"]: row for row in shaped if row is not None}
    unreadable += sum(1 for row in shaped if row is not None) - len(held)
    ordered = sorted(held.values(), key=_place)
    if after is not None:
        ordered = [row for row in ordered if _place(row) > after]
    return ordered[:limit], len(ordered) > limit, unreadable


def _list_answer(now_at, filters, limit, after, payload, ctx) -> dict:
    page, more, unreadable = _ordered_page(payload["quests"], after, limit)
    reason_state, unknowns = _reasons(ctx, page)
    if unreadable:
        unknowns.append("quests.unreadable_rows")
    if any(row["status"] is None for row in page):
        unknowns.append("quests.state")
    if not isinstance(payload.get("totals"), dict):
        unknowns.append("totals")
    data = {
        "filters": filters,
        "quests": page,
        "totals": payload.get("totals")
        if isinstance(payload.get("totals"), dict)
        else None,
        "page": {
            "limit": limit,
            "returned": len(page),
            "next_cursor": _cursor(filters, page[-1]) if more else None,
            "has_more": more,
        },
    }
    state = (
        _envelope.PARTIAL if unreadable or "quests.state" in unknowns else _envelope.OK
    )
    sources = {
        "quests": _envelope.source(state, now_at),
        "reasons": _envelope.source(reason_state, now_at),
    }
    return _envelope.envelope(now_at, sources, unknowns, data)


def quests(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/quests?faction=X&zone=X&level_min=X&level_max=X&status=X&limit=X&cursor=X - broken quests first, one bounded page with recorded reasons."""
    filters, limit = _filters(query), _limit(query)
    if filters is None:
        return 400, {"error": "bad quest filters"}
    if limit is None:
        return 400, {"error": f"limit must be 1 to {MAX_LIMIT}"}
    raw = _one(query, "cursor")
    after = _after(raw, filters) if raw is not None else None
    if raw is not None and after is None:
        return 400, {"error": "bad cursor"}
    now_at = int(time.time())
    payload = _read_list(filters, ctx)
    if payload is None:
        return 200, _failed(now_at, filters, limit)
    return 200, _list_answer(now_at, filters, limit, after, payload, ctx)


def _read_detail(raw: str, ctx) -> tuple[int, object]:
    try:
        return quests_read.quest({"id": [raw]}, ctx)
    except Exception:  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 quests: the detail read failed")
        return 0, None


def _broken_reason(attempts: list) -> str | None:
    return next(
        (
            str(a["reason"])
            for a in attempts
            if a.get("state") == "broken" and str(a.get("reason") or "").strip()
        ),
        None,
    )


def _detail(code: int, payload) -> tuple[dict, list] | None:
    """(row, attempts) from a usable v2 detail payload, else None."""
    row = _row(payload.get("quest")) if isinstance(payload, dict) else None
    attempts = payload.get("attempts") if isinstance(payload, dict) else None
    if code != 200 or row is None or not isinstance(attempts, list):
        return None
    if payload["quest"].get("ticket") is not None:
        row["ticket"] = payload["quest"]["ticket"]
    attempts = [a for a in attempts if isinstance(a, dict)]
    if row["status"] == "broken":
        row["reason"] = _broken_reason(attempts)
    return row, attempts


def _detail_unknowns(row: dict) -> list:
    unknowns = ["quests.state"] if row["status"] is None else []
    if row["status"] == "broken" and row["reason"] is None:
        unknowns.append("quests.reason")
    return unknowns


def quest(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/quests/{id} - one quest with its recorded attempts."""
    raw = _one(query, "id") or ""
    if not raw.isascii() or not raw.isdigit() or int(raw) < 1:
        return 400, {"error": "a quest id is a positive whole number"}
    now_at = int(time.time())
    code, payload = _read_detail(raw, ctx)
    if code == 404:
        return 404, {"error": "no such quest"}
    held = _detail(code, payload)
    if held is None:
        sources = {"quests": _envelope.source(_envelope.FAILED, now_at)}
        data = {"quest": None, "attempts": None}
        return 200, _envelope.envelope(now_at, sources, ["attempts", "quest"], data)
    row, attempts = held
    unknowns = _detail_unknowns(row)
    sources = {
        "quests": _envelope.source(
            _envelope.PARTIAL if unknowns else _envelope.OK, now_at
        )
    }
    return 200, _envelope.envelope(
        now_at, sources, unknowns, {"quest": row, "attempts": attempts}
    )


ROUTES = {"/api/v3/quests": quests, "/api/v3/quests/{id}": quest}
