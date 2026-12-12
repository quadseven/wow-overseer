"""Lazy v3 member tabs: gear, quests, bags, bank and activity, one per read.

Each route composes the current per-member read in process and changes none
of its facts: the armory member profile, the client quest log, the client
bags and bank frames, and the v2 activity read. Nothing here rides in the
v3 roster or overview, and no route reads another tab.

A name must be shaped like a character name and be on the v3 roster before
any tab source is asked. A tab source that fails nulls that tab in a partial
200, with the source named and no exception words anywhere. An unmeasured
fact stays null, never zero, empty or green. Bounds the current reads
already hold are stated in every answer: the quest log's slots, the
inventory frames' containers, and activity's command limit and level days.
The heavy model and paperdoll drawing stay in the browser's lazy boundary;
the gear tab carries the same profile facts the current gear tab reads.
"""

from __future__ import annotations

import logging
import time

import questlog
from apiv2 import _scope
from apiv2 import activity as activity_read

from . import _envelope
from . import members as members_read

log = logging.getLogger(__name__)

_BOUNDS = {
    "gear": {"members": 1},
    "quests": {"log_slots": questlog.LOG_SLOTS},
    "bags": {"max_containers": 5},
    "bank": {"max_containers": 8},
    "activity": {
        "commands": activity_read.LIMIT,
        "level_days": activity_read.LEVEL_DAYS,
    },
}


def _roster_name(query: dict, ctx):
    """(canonical roster name, None) or (None, the refusal answer)."""
    wanted = ((query.get("id") or [""])[0] or "").strip()
    if not _scope.name_shaped(wanted):
        return None, (400, {"error": "the member is a character name"})
    _code, answer = members_read.members({}, ctx)
    row = next(
        (
            candidate
            for candidate in answer["data"]["members"]
            if candidate["name"].lower() == wanted.lower()
        ),
        None,
    )
    if row is None:
        return None, (404, {"error": "no such roster member", "name": wanted})
    return row["name"], None


def _unknowns(tab: str, payload) -> list:
    if payload is None:
        return [tab]
    if tab == "gear" and payload.get("origin") is None:
        return ["gear.origin"]
    if tab == "quests" and payload.get("member") is None:
        return ["quests.member"]
    if tab == "activity" and payload.get("level") is None:
        return ["activity.level"]
    if tab in ("bags", "bank") and payload.get("money") is None:
        # A bank note is null when no empty-bank sentence is owed, so
        # only the null purse is an unknown here.
        return [f"{tab}.money"]
    return []


def _answer(tab: str, query: dict, ctx, fetch, extra_sources=None):
    name, refusal = _roster_name(query, ctx)
    if refusal is not None:
        return refusal
    now_at = int(time.time())
    sources = {"roster": _envelope.source(_envelope.OK, now_at)}
    try:
        payload = fetch(name)
        if not isinstance(payload, dict):
            raise OSError("the tab read carried no payload")
        sources[tab] = _envelope.source(_envelope.OK, now_at)
    except Exception:
        log.exception("v3 member tabs: the %s read failed", tab)
        payload = None
        sources[tab] = _envelope.source(_envelope.FAILED, now_at)
    if payload is not None and extra_sources:
        sources.update(extra_sources(payload, now_at))
    data = {"name": name, "tab": tab, "bounds": dict(_BOUNDS[tab]), tab: payload}
    return 200, _envelope.envelope(now_at, sources, _unknowns(tab, payload), data)


def _gear(ctx, name: str) -> dict:
    payload, origin_measured = ctx.server.member_gear_payload(name)
    if not origin_measured:
        payload = {**payload, "origin": None}
    return payload


def _origin_source(payload: dict, now_at: int) -> dict:
    state = _envelope.FAILED if payload.get("origin") is None else _envelope.OK
    return {"gear_origin": _envelope.source(state, now_at)}


def _activity(ctx, name: str) -> dict:
    code, payload = activity_read.activity({"name": [name]}, ctx)
    if code != 200:
        raise OSError(f"activity answered {code}")
    return payload


def gear(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/member-gear/{id} - one roster member's gear profile,
    read only when the gear tab opens."""
    return _answer("gear", query, ctx, lambda name: _gear(ctx, name), _origin_source)


def quests(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/member-quests/{id} - one roster member's quest log,
    read only when the quests tab opens."""
    return _answer("quests", query, ctx, ctx.server.member_quests_payload)


def bags(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/member-bags/{id} - one roster member's bags,
    read only when the bags tab opens."""
    return _answer(
        "bags",
        query,
        ctx,
        lambda name: ctx.server.member_inventory_payload(name, "bags"),
    )


def bank(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/member-bank/{id} - one roster member's bank,
    read only when the bank tab opens."""
    return _answer(
        "bank",
        query,
        ctx,
        lambda name: ctx.server.member_inventory_payload(name, "bank"),
    )


def activity(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/member-activity/{id} - one roster member's bounded
    command and level activity, read only when the activity tab opens."""
    return _answer("activity", query, ctx, lambda name: _activity(ctx, name))


ROUTES = {
    "/api/v3/member-gear/{id}": gear,
    "/api/v3/member-quests/{id}": quests,
    "/api/v3/member-bags/{id}": bags,
    "/api/v3/member-bank/{id}": bank,
    "/api/v3/member-activity/{id}": activity,
}
