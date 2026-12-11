"""GET /api/v3/runs and /api/v3/runs/{id}: the Runs page, one read at a time.

The list is one tab per read. `status=live` is the groups queued or inside,
attention first. `status=recent` is one bounded page of ended runs, newest
first, walked with an id cursor. `status=records` is each dungeon, band and
composition record guildrun already learns from, over a bounded window the
answer names. The detail is one run with the bosses its kill rows name.

Every verdict is apiv3/_runs.py, the same one the Now read draws, so the two
pages cannot disagree. A boss count the named kills do not account for stays
unverified in either direction, the named kills are never padded into a boss
list with the rest drawn alive, and nothing here invents health, wipes, loot
or readiness the run row does not hold. Null is not measured.

The run table is the one source. A realm whose schema lacks it raises, so the
map server's shared 503 answers rather than an empty page that reads as no
runs. Builds are shared for five seconds with a thirty second stale window,
generated_at stamped inside, so callers in the window read identical bytes
and the shared send's ETag can answer a 304.
"""

from __future__ import annotations

import time

import guildrun
from apiv2 import run as run_read
from apiv2._context import shared_build

from . import _envelope, _runs

TTL_SECONDS = 5.0
STALE_SECONDS = 30.0
RECENT_DEFAULT = 20
RECENT_MAX = 50
# The live read asks for one more than it draws, so truncation is measured.
ACTIVE_READ = 200
# The window /api/guildruns has always learned its records from.
RECORDS_READ = 500
STATUSES = ("live", "recent", "records")
_TONE_RANK = {"bad": 0, "warn": 1, "unknown": 2, "neutral": 3, "ok": 4}


def _guard(reader, before: int) -> None:
    if len(reader.unavailable()) > before:
        raise OSError("the run table is unavailable on this realm")


def _answer(now_at: int, unknowns: list, data: dict, partial: bool = False) -> dict:
    # Partial when the kill table could not be read: the runs answered,
    # their named bosses did not, and ok would claim both.
    state = _envelope.PARTIAL if partial else _envelope.OK
    return _envelope.envelope(
        now_at, {"runs": _envelope.source(state, now_at)}, unknowns, data
    )


def _attention_first(runs: list) -> list:
    """Worst verdict first, then the longest out; no clock sorts last."""
    return sorted(
        runs,
        key=lambda run: (
            _TONE_RANK.get(run["verdict"]["tone"], 2),
            run["started_at"] is None,
            run["started_at"] or 0,
            run["id"] or 0,
        ),
    )


def _live(ctx, now_at: int) -> dict:
    before = len(ctx.read.unavailable())
    views = guildrun.active_runs(ctx.read, ACTIVE_READ + 1)
    _guard(ctx.read, before)
    kills_before = len(ctx.read.unavailable())
    runs = _attention_first(_runs.compact_all(ctx.read, views[:ACTIVE_READ], now_at))
    data = {
        "status": "live",
        "runs": runs,
        "next_cursor": None,
        "truncated": len(views) > ACTIVE_READ,
        "basis": "Groups queued or inside, worst verdict first.",
    }
    return _answer(
        now_at,
        _runs.unknowns("runs", runs),
        data,
        partial=len(ctx.read.unavailable()) > kills_before,
    )


def _recent(ctx, now_at: int, cursor: int | None, limit: int) -> dict:
    before = len(ctx.read.unavailable())
    rows = guildrun.ended_before(ctx.read, cursor, limit + 1)
    _guard(ctx.read, before)
    page, more = rows[:limit], len(rows) > limit
    kills_before = len(ctx.read.unavailable())
    runs = _runs.compact_all(ctx.read, [guildrun.run_view(row) for row in page], now_at)
    data = {
        "status": "recent",
        "runs": runs,
        "next_cursor": page[-1]["id"] if more and page else None,
        "truncated": False,
        "basis": "Ended runs, newest first, one page at a time.",
    }
    return _answer(
        now_at,
        _runs.unknowns("runs", runs),
        data,
        partial=len(ctx.read.unavailable()) > kills_before,
    )


def _records(ctx, now_at: int) -> dict:
    before = len(ctx.read.unavailable())
    rows = guildrun.recent(ctx.read, None, RECORDS_READ + 1)
    _guard(ctx.read, before)
    records = [
        {
            key: row[key]
            for key in ("keyword", "place", "band", "composition", "runs", "cleared")
        }
        for row in guildrun.run_records(rows[:RECORDS_READ])
    ]
    data = {
        "status": "records",
        "records": records,
        "truncated": len(rows) > RECORDS_READ,
        "basis": (
            "The last %d entered runs of each dungeon, band and composition "
            "among the newest %d runs read. Counts only: no smoothed rate is "
            "drawn as a measured one." % (guildrun.ROLLING, RECORDS_READ)
        ),
    }
    return _answer(now_at, [], data)


def build_runs(ctx, now_at: int, status: str, cursor: int | None, limit: int) -> dict:
    """One tab of the Runs page at `now_at` Unix seconds."""
    if status == "recent":
        return _recent(ctx, now_at, cursor, limit)
    if status == "records":
        return _records(ctx, now_at)
    return _live(ctx, now_at)


def build_run(ctx, now_at: int, wanted: int) -> dict:
    """One run at `now_at`, or LookupError when the table holds no such run."""
    before = len(ctx.read.unavailable())
    rows = guildrun.by_ids(ctx.read, [wanted])
    _guard(ctx.read, before)
    if not rows:
        raise LookupError(wanted)
    view = guildrun.run_view(rows[0])
    kills_before = len(ctx.read.unavailable())
    run, named = _runs.one(ctx.read, view, now_at)
    run["composition"] = view.get("composition") or ""
    run["composition_line"] = guildrun.composition_words(run["composition"])
    run["why"] = view.get("why") or None
    run["named_kills"] = named
    unknowns = _runs.unknowns("run", [run])
    unknowns = [name.replace("run.%d." % wanted, "run.", 1) for name in unknowns]
    if named is None:
        unknowns.append("run.named_kills")
    return _answer(
        now_at,
        unknowns,
        {"run": run},
        partial=len(ctx.read.unavailable()) > kills_before,
    )


def _one(query: dict, name: str) -> str | None:
    values = query.get(name)
    if values is None:
        return None
    return values[0] if len(values) == 1 else ""


def _list_params(query: dict) -> tuple[str, int | None, int] | None:
    """(status, cursor, limit), or None when the query is not one this read
    answers: an unknown or repeated parameter, a status it does not draw, a
    cursor that is no run id, a limit outside its bounds, or a page parameter
    on a tab that does not page."""
    if set(query) - {"status", "cursor", "limit"}:
        return None
    status = _one(query, "status")
    cursor_text = _one(query, "cursor")
    limit_text = _one(query, "limit")
    if "" in (status, cursor_text, limit_text):
        return None
    status = status or "live"
    if status not in STATUSES:
        return None
    if status != "recent" and (cursor_text is not None or limit_text is not None):
        return None
    cursor = run_read.run_id(cursor_text) if cursor_text is not None else None
    if cursor_text is not None and cursor is None:
        return None
    if limit_text is None:
        return status, cursor, RECENT_DEFAULT
    if len(limit_text) > 10 or not (limit_text.isascii() and limit_text.isdigit()):
        return None
    limit = int(limit_text)
    return (status, cursor, limit) if 1 <= limit <= RECENT_MAX else None


def runs(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/runs?status=X&cursor=X&limit=X - one Runs tab: live groups attention first, a page of ended runs, or the records."""
    params = _list_params(query)
    if params is None:
        return 400, {"error": "status, cursor or limit is not one this read answers"}
    status, cursor, limit = params
    key = "/api/v3/runs?status=%s&cursor=%s&limit=%d" % (status, cursor or "", limit)
    return 200, shared_build(
        ctx,
        key,
        lambda shared: build_runs(shared, int(time.time()), status, cursor, limit),
        ttl=TTL_SECONDS,
        stale=STALE_SECONDS,
    )


def run(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/runs/{id} - one guild run with its verdict and named kills."""
    if set(query) - {"id"}:
        return 400, {"error": "this read takes only a run id"}
    wanted = run_read.run_id(_one(query, "id") or "")
    if wanted is None:
        return 400, {"error": "id must be a positive whole number"}
    try:
        payload = shared_build(
            ctx,
            "/api/v3/runs/%d" % wanted,
            lambda shared: build_run(shared, int(time.time()), wanted),
            ttl=TTL_SECONDS,
            stale=STALE_SECONDS,
        )
    except LookupError:
        return 404, {"error": "no such run", "id": wanted}
    return 200, payload


ROUTES = {"/api/v3/runs": runs, "/api/v3/runs/{id}": run}
