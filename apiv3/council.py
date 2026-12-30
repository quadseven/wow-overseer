"""GET /api/v3/council: one family sitting, with recorded identity.

The council itself is the map server's public council read, the same
fetch and judgement /api/council serves, without the Chronicle cards
or the prospects a transcript page never draws. The unit is one
family sitting with its consensus, in speaking order: paging
arbitrary lines by time would break the conversation, and the first
family is never repeated at the top level the way the older payload
repeats it for older readers.

Every line carries the thought id the store recorded, never a hash of
its words. The thought read is capped across the roster, so the cap
rides the answer: a sitting the window cannot prove whole names its
earlier lines unknown rather than absent. A family that holds no
council, a quiet council and a failed source are three states, and
the failure is null with named unknowns, never an empty transcript.
No exception words ride here.

The raw read is one shared build, stamped inside it, so callers in
the same window read the same bytes and the shared send's ETag and
gzip can do their work. Which family is drawn is picked outside the
build, so a bad name mints no cache key.
"""

from __future__ import annotations

import logging
import time

from apiv2._context import shared_build

from . import _envelope

log = logging.getLogger(__name__)

TTL_SECONDS = 5.0
STATES = ("sitting", "quiet", "no_council")
_TEXT = ("family", "title", "faction", "note", "quiet", "undecided")


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _line(row) -> dict | None:
    """One transcript line this read can stand behind, or None."""
    if not isinstance(row, dict):
        return None
    if not all(isinstance(row.get(field), str) for field in ("who", "hue", "text")):
        return None
    if row.get("at") is not None and not isinstance(row.get("at"), str):
        return None
    ident = row.get("thought_id")
    if ident is not None and not (_whole(ident) and ident >= 1):
        return None
    return {
        "who": row["who"],
        "hue": row["hue"],
        "text": row["text"],
        "at": row.get("at"),
        "thought_id": ident,
    }


def _view_ok(view) -> bool:
    """Whether one family view has the shape the council builder writes."""
    return (
        isinstance(view, dict)
        and all(isinstance(view.get(field), str) for field in _TEXT)
        and bool(view["family"])
        and view.get("state") in STATES
        and isinstance(view.get("holds_council"), bool)
        and isinstance(view.get("sitting_may_be_cut"), bool)
        and isinstance(view.get("members"), list)
        and all(isinstance(name, str) for name in view["members"])
        and isinstance(view.get("transcript"), list)
        and isinstance(view.get("spoke"), list)
        and (view.get("consensus") is None or isinstance(view.get("consensus"), dict))
    )


def _payload_ok(payload) -> bool:
    return (
        isinstance(payload, dict)
        and isinstance(payload.get("families"), list)
        and bool(payload["families"])
        and all(_view_ok(view) for view in payload["families"])
        and _whole(payload.get("source_rows"))
        and _whole(payload.get("source_limit"))
        and isinstance(payload.get("source_at_limit"), bool)
    )


def _failed(now_at: int, family: str | None) -> dict:
    data = {
        "family": family,
        "families": None,
        "title": None,
        "faction": None,
        "members": None,
        "holds_council": None,
        "state": None,
        "note": None,
        "quiet": None,
        "undecided": None,
        "sitting": None,
        "consensus": None,
        "source": {"rows": None, "limit": None, "at_limit": None},
    }
    sources = {"council": _envelope.source(_envelope.FAILED, now_at)}
    unknowns = ["consensus", "families", "members", "sitting", "state"]
    return _envelope.envelope(now_at, sources, unknowns, data)


def _sitting(view: dict) -> tuple[dict, int]:
    """The sitting in this read's shape, and how many lines were unreadable."""
    checked = [_line(row) for row in view["transcript"]]
    lines = [line for line in checked if line is not None]
    ids = [line["thought_id"] for line in lines if line["thought_id"] is not None]
    whole = len(ids) == len(lines) and bool(ids)
    sitting = {
        "lines": lines,
        "spoke": [name for name in view["spoke"] if isinstance(name, str)],
        "first_thought_id": min(ids) if whole else None,
        "last_thought_id": max(ids) if whole else None,
        "may_be_cut": view["sitting_may_be_cut"],
    }
    return sitting, len(checked) - len(lines)


def _unknowns(view: dict, sitting: dict, unreadable: int, at_limit: bool) -> list:
    unknowns = []
    if sitting["may_be_cut"]:
        unknowns.append("sitting.earlier_lines")
    elif at_limit and view["holds_council"]:
        unknowns.append("council.older_sittings")
    if unreadable:
        unknowns.append("sitting.unreadable_lines")
    if sitting["lines"] and sitting["first_thought_id"] is None:
        unknowns.append("sitting.thought_ids")
    if not view["faction"]:
        unknowns.append("faction")
    return unknowns


def _answer(now_at: int, payload: dict, view: dict) -> dict:
    sitting, unreadable = _sitting(view)
    data = {
        "family": view["family"],
        "families": [row["family"] for row in payload["families"]],
        "title": view["title"],
        "faction": view["faction"] or None,
        "members": view["members"],
        "holds_council": view["holds_council"],
        "state": view["state"],
        "note": view["note"],
        "quiet": view["quiet"],
        "undecided": view["undecided"],
        "sitting": sitting,
        "consensus": view["consensus"],
        "source": {
            "rows": payload["source_rows"],
            "limit": payload["source_limit"],
            "at_limit": payload["source_at_limit"],
        },
    }
    state = _envelope.PARTIAL if unreadable else _envelope.OK
    sources = {"council": _envelope.source(state, now_at)}
    unknowns = _unknowns(view, sitting, unreadable, payload["source_at_limit"])
    return _envelope.envelope(now_at, sources, unknowns, data)


def _read(ctx) -> tuple[int, dict | None]:
    """(clock, payload) for one shared build; None when the source failed."""
    now_at = int(time.time())
    try:
        return now_at, ctx.server.council_read()
    except Exception:  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 council: the council read failed")
        return now_at, None


def council(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/council?family=Grug - one family sitting and its consensus, with recorded thought identity and the source cap said."""
    values = query.get("family")
    if values is not None and len(values) != 1:
        return 400, {"error": "give family once"}
    family = str(values[0]) if values else None
    if family is not None and not 1 <= len(family) <= 64:
        return 400, {"error": "bad family"}
    now_at, payload = shared_build(ctx, "/api/v3/council", _read, ttl=TTL_SECONDS)
    if not _payload_ok(payload):
        return 200, _failed(now_at, family)
    names = [view["family"] for view in payload["families"]]
    if family is not None and family not in names:
        return 404, {"error": "no such family", "families": names}
    view = next(
        (row for row in payload["families"] if row["family"] == family),
        payload["families"][0],
    )
    return 200, _answer(now_at, payload, view)


ROUTES = {"/api/v3/council": council}
