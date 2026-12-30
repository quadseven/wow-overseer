"""GET /api/v3/server: the server page in one read, verdict included.

The page this replaces polls the eye, what is live and upstream, then
decides in the browser which tier is worst and whether the eye is stale
(app/views/server.js). This composes those same three reads in process
and decides here:

  the eye        map_server.eye_reading, the rollup /api/eye serves
  what is live   apiv2.whats_live, cluster and banner reads plus its
                 cached recent pull requests
  upstream       apiv2.upstream, its cached pin drift, never blocking

THE VERDICT IS THE WORST TIER. An off tier is bad, a tier state this
read does not recognise is unknown and never green, a partial tier or a
stale eye warns, and only a fresh eye with every tier on is ok. The
stale bound is the current page's: the eye reads every few seconds, so
a reading older than two minutes is not a live verdict. Abnormal tiers
come first and arrive expanded; healthy tiers arrive collapsed. Each problem is
said once: one row per tier, and the verdict counts the tiers, so the
strip drops its tier count and the eye's recounting sentence stays out.

What is live and upstream are collapsed sections, expanded when
abnormal. Drift between rolls is expected, so upstream rows behind
their pins do not expand the section on their own; a row not measured,
a stale row, a limited or still checking board does. What is live
expands when anything in it went unmeasured, its pull requests are not
ready, or the worldserver is not simply up. An unmeasured reason from
the v2 read can carry an exception's words, so only the names ride
here, in the envelope's unknowns.

The watch tiles are not here either: the composed eye reading
(map_server.eye_reading) does not carry them. Health and production are
likewise deliberately not here: reading them showed member
findings and per-member jobs, not server tiers, and health
already re-reads realm status and the roster to build its list.

A SOURCE THAT FAILS NULLS ITS SECTION and the answer is still a 200,
with the source named in the envelope. Nothing answering at all raises,
so the map server's shared 503 answers instead of a page of nulls. The
whole build is shared briefly, since what is live asks the cluster and
the page refreshes every thirty seconds.
"""

from __future__ import annotations

import datetime
import logging
import math
import time

from apiv2 import upstream as upstream_read
from apiv2 import whats_live as live_read
from apiv2._context import shared_build

from . import _envelope

log = logging.getLogger(__name__)

TTL_SECONDS = 15.0
STALE_SECONDS = 60.0
# The current server page's bound (app/views/server.js): the eye reads
# every few seconds and the page refreshes every thirty.
EYE_STALE_AFTER = 120

_RANK = {"OFF": 0, "UNKNOWN": 1, "PARTIAL": 2, "ON": 3}
_WORD = {"OFF": "off", "UNKNOWN": "unknown", "PARTIAL": "partial"}
# A v2 what-is-live unmeasured name, by the section here that lost it.
_LIVE_LOST = {
    "merge": "bridge",
    "digest": "bridge",
    "deployed_at": "bridge",
    "banner": "realm",
    "module_commit": "realm",
    "image_digest": "realm",
}


def _read(label: str, fetch):
    """(the source's answer, None), or (None, the failure), logged here."""
    try:
        return fetch(), None
    except Exception as err:  # noqa: BLE001 - one source down is a null section
        log.exception("v3 server: the %s read failed", label)
        return None, err


def _clock(value) -> int | None:
    """Unix seconds from a source clock: seconds, or an ISO time whose
    naive form is UTC (eye.py stamps naive UTC, realmmaint stamps Z)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if math.isfinite(value) else None
    if not isinstance(value, str):
        return None
    try:
        when = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    return int(when.timestamp())


def _text(value) -> str | None:
    """A measured string, or None: the v2 reads spell unmeasured
    "unknown", and null is the only unmeasured in v3."""
    if not isinstance(value, str) or not value or value == "unknown":
        return None
    return value


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _rows(value) -> list:
    return (
        [row for row in value if isinstance(row, dict)]
        if isinstance(value, list)
        else []
    )


def _tier(row: dict) -> dict | None:
    name = _text(row.get("tier"))
    if name is None:
        return None
    state = (
        row.get("state") if row.get("state") in ("ON", "PARTIAL", "OFF") else "UNKNOWN"
    )
    return {
        "tier": name,
        "state": state,
        "value": _text(row.get("value")),
        "headline": _text(row.get("headline")) or "",
        "switch": _text(row.get("switch")) or "",
        "expanded": state != "ON",
    }


def _tiers(eye: dict) -> tuple[list, bool]:
    """(one row per tier, the worst reading kept, abnormal first and the
    eye's ladder order kept inside a state; whether a row was lost)."""
    raw = eye.get("tiers")
    kept: dict = {}
    lost = not isinstance(raw, list)
    for index, row in enumerate(raw if isinstance(raw, list) else []):
        tier = _tier(row) if isinstance(row, dict) else None
        if tier is None:
            lost = True
            continue
        old = kept.get(tier["tier"])
        if old is None or _RANK[tier["state"]] < _RANK[old[1]["state"]]:
            kept[tier["tier"]] = (old[0] if old else index, tier)
    ordered = sorted(kept.values(), key=lambda pair: (_RANK[pair[1]["state"]], pair[0]))
    return [tier for _index, tier in ordered], lost


def _label(tiers: list) -> str:
    offenders = [row for row in tiers if row["state"] != "ON"]
    if not offenders:
        return "Realm up"
    names = ", ".join(
        "%s %s" % (row["tier"].title(), _WORD[row["state"]]) for row in offenders
    )
    if all(row["state"] == "OFF" for row in tiers):
        return "Realm down: " + names
    if all(row["state"] == "UNKNOWN" for row in offenders):
        return "Realm not fully measured: " + names
    return "Realm partial: " + names


def _verdict(tiers: list | None, stale: bool, lost: bool = False) -> dict:
    if not tiers:
        return {
            "tone": "unknown",
            "label": "Realm not measured",
            "tiers_on": None,
            "tiers_total": None,
            "stale": stale,
        }
    states = {row["state"] for row in tiers}
    if "OFF" in states:
        tone = "bad"
    elif "UNKNOWN" in states or lost:
        tone = "unknown"
    elif "PARTIAL" in states or stale:
        tone = "warn"
    else:
        tone = "ok"
    return {
        "tone": tone,
        "label": _label(tiers) + (" (stale eye)" if stale else ""),
        "tiers_on": sum(1 for row in tiers if row["state"] == "ON"),
        "tiers_total": len(tiers),
        "stale": stale,
    }


def _eye(eye: dict | None, now_at: int) -> tuple[dict | None, dict, list]:
    """(the section, the verdict, the unknowns it names)."""
    if not isinstance(eye, dict):
        return None, _verdict(None, True), ["eye"]
    checked = _clock(eye.get("generated_at"))
    stale = checked is None or abs(now_at - checked) > EYE_STALE_AFTER
    strip = [
        {"label": _text(row.get("label")) or "", "value": _text(row.get("value"))}
        for row in _rows(eye.get("strip"))
        if row.get("label") != "TIERS ON"
    ]
    tiers, lost = _tiers(eye)
    unknowns = [
        "eye.tiers." + row["tier"] for row in tiers if row["state"] == "UNKNOWN"
    ]
    if checked is None:
        unknowns.append("eye.checked_at")
    if not tiers or lost:
        unknowns.append("eye.tiers")
    section = {
        "checked_at": checked,
        "stale": stale,
        "tiers": tiers,
        "strip": strip,
    }
    return section, _verdict(tiers, stale, lost), unknowns


def _pull(row: dict) -> dict:
    return {
        "component": _text(row.get("component")) or "",
        "number": _count(row.get("number")),
        "title": _text(row.get("title")) or "",
        "state": _text(row.get("state")),
        "merged_at": _clock(row.get("merged_at")),
        "url": _text(row.get("url")),
    }


def _whats_live(live: dict | None) -> tuple[dict | None, list]:
    if not isinstance(live, dict):
        return None, ["whats_live"]
    bridge = live.get("bridge") if isinstance(live.get("bridge"), dict) else {}
    realm = live.get("realm") if isinstance(live.get("realm"), dict) else {}
    unmeasured = live.get("unmeasured")
    names = (
        sorted(str(name) for name in unmeasured) if isinstance(unmeasured, dict) else []
    )
    checked = _clock(live.get("checked_at"))
    unknowns = ["whats_live." + _LIVE_LOST.get(name, name) for name in names]
    if checked is None:
        unknowns.append("whats_live.checked_at")
    state = _text(realm.get("state"))
    section = {
        "expanded": bool(names) or live.get("prs_state") != "ready" or state != "UP",
        "checked_at": checked,
        "bridge": {
            "short": _text(bridge.get("short")),
            "deployed_at": _count(bridge.get("deployed_seconds")),
            "ship_pr": _count(bridge.get("ship_pr")),
        },
        "realm": {
            "state": state,
            "roll": _text(realm.get("roll")),
            "module_short": _text(realm.get("module_short")),
            "started_at": _clock(realm.get("started_at")),
        },
        "prs_state": _text(live.get("prs_state")),
        "prs_checked_at": _count(live.get("prs_checked_at")),
        "window_hours": _count(live.get("window_hours")),
        "prs": [_pull(row) for row in _rows(live.get("prs"))],
        "unmeasured": names,
    }
    return section, unknowns


def _upstream_row(row: dict) -> dict | None:
    name = _text(row.get("name"))
    if name is None:
        return None
    return {
        "name": name,
        "label": _text(row.get("label")) or name,
        "pinned": _text(row.get("pinned")),
        "behind": _count(row.get("behind")),
        "carried": _count(row.get("carried")),
        "status": _text(row.get("status")),
        "reason": _text(row.get("reason")),
        "stale": bool(row.get("stale")),
        "checked_at": _count(row.get("checked_at")),
        "url": _text(row.get("url")),
    }


def _upstream(board: dict | None) -> tuple[dict | None, list]:
    if not isinstance(board, dict):
        return None, ["upstream"]
    rows = [row for row in (_upstream_row(r) for r in _rows(board.get("rows"))) if row]
    checked = _count(board.get("checked_at"))
    unknowns = [
        "upstream." + row["name"]
        for row in rows
        if row["status"] not in ("current", "behind") or row["stale"]
    ]
    if checked is None:
        unknowns.append("upstream.checked_at")
    section = {
        "expanded": board.get("state") != "ready"
        or checked is None
        or bool(unknowns)
        or any(row["stale"] for row in rows),
        "checked_at": checked,
        "state": _text(board.get("state")),
        "limited_until": _count(board.get("limited_until")),
        "rows": rows,
    }
    return section, unknowns


def _source(section, unknowns: list, now_at: int) -> dict:
    if section is None:
        state = _envelope.FAILED
    elif unknowns:
        state = _envelope.PARTIAL
    else:
        state = _envelope.OK
    # The source's own clock, or when this build asked it; a section
    # whose own clock is unknown names that in the unknowns.
    checked = section.get("checked_at") if section else None
    return _envelope.source(state, checked if checked is not None else now_at)


def build_server(ctx, now_at: int) -> dict:
    """The whole answer from its sources, at `now_at` Unix seconds."""
    # The shared build hands this context a reader it owns. The eye read
    # must use that reader, the same way the Now read does, or a refresh
    # after the request closes uses a reader that is already shut.
    eye, eye_err = _read("eye", lambda: ctx.server.eye_reading(rd=ctx.read))
    live, live_err = _read("whats_live", lambda: live_read.whats_live({}, ctx)[1])
    board, board_err = _read("upstream", lambda: upstream_read.upstream({}, ctx)[1])
    eye_section, verdict, eye_unknowns = _eye(eye, now_at)
    live_section, live_unknowns = _whats_live(live)
    board_section, board_unknowns = _upstream(board)
    if eye_section is None and live_section is None and board_section is None:
        raise eye_err or live_err or board_err or OSError("no server source answered")
    sources = {
        "eye": _source(eye_section, eye_unknowns, now_at),
        "whats_live": _source(live_section, live_unknowns, now_at),
        "upstream": _source(board_section, board_unknowns, now_at),
    }
    data = {
        "verdict": verdict,
        "eye": eye_section,
        "whats_live": live_section,
        "upstream": board_section,
    }
    return _envelope.envelope(
        now_at, sources, eye_unknowns + live_unknowns + board_unknowns, data
    )


def server(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/server - the server verdict, eye tiers abnormal first,
    with what is live and upstream collapsed unless abnormal."""
    return 200, shared_build(
        ctx,
        "/api/v3/server",
        lambda shared_ctx: build_server(shared_ctx, int(time.time())),
        ttl=TTL_SECONDS,
        stale=STALE_SECONDS,
    )


ROUTES = {"/api/v3/server": server}
