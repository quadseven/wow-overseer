"""GET /api/v3/map: every fresh member, with how each dot was placed.

The map itself is the map server's public map read, the same read
/api/map serves, so the snapshot window, geometry and zone names are
decided once. This read says what a dot alone could not: whether it was
measured inside a region, clamped to a region edge, or surfaced at an
instance entrance. Members no geometry can place are named with the
facts the snapshot recorded and no position at all, and no zone center
is ever invented.

A continent scope narrows the drawn members without dropping anybody
silently: the other continents keep their member names, instance
members in scope are listed, and the unplaced ride every scope. A
failed source is a partial answer with null members, never an empty
world, and an empty world that was measured keeps its clock null,
because nothing was fresh.

The payload is shared for five seconds, the window the existing map
route keeps, across every scope: callers inside it make one build, not
one each, and age_seconds cannot move the content version inside the
window. No stale window, matching that route, and a failed build is
never kept (readcache). The answer builder never mutates the payload
it reads, so scopes can share it.
"""

from __future__ import annotations

import logging
import time

from apiv2._context import shared_build

from . import _envelope

log = logging.getLogger(__name__)

PLACEMENTS = (
    "measured",
    "clamped",
    "instance_entrance",
    "instance_entrance_clamped",
)
FACTIONS = ("alliance", "horde", "neutral")
TTL_SECONDS = 5.0


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _member(row) -> dict | None:
    if not isinstance(row, dict):
        return None
    if (
        not isinstance(row.get("name"), str)
        or not row["name"]
        or not _whole(row.get("level"))
        or not _whole(row.get("map_id"))
        or row.get("faction") not in FACTIONS
        or not isinstance(row.get("zone"), str)
        or not isinstance(row.get("combat"), bool)
        or not isinstance(row.get("bot"), bool)
        or not _whole(row.get("age_seconds"))
    ):
        return None
    fields = (
        "name",
        "level",
        "map_id",
        "faction",
        "zone",
        "combat",
        "bot",
        "age_seconds",
    )
    held = {field: row[field] for field in fields}
    # A row stamped slightly ahead of the database clock reads as a
    # negative age; the row is readable, so the age clamps to zero.
    held["age_seconds"] = max(0, held["age_seconds"])
    return held


def _dot(row, continents: dict) -> dict | None:
    member = _member(row)
    if member is None:
        return None
    if (
        not isinstance(row.get("continent"), str)
        or row["continent"] not in continents
        or row.get("placement") not in PLACEMENTS
        or not isinstance(row.get("instance"), bool)
        or any(
            not isinstance(row.get(axis), (int, float))
            or isinstance(row.get(axis), bool)
            or not 0.0 <= row[axis] <= 1.0
            for axis in ("u", "v")
        )
    ):
        return None
    return {
        **member,
        "continent": row["continent"],
        "u": row["u"],
        "v": row["v"],
        "placement": row["placement"],
        "instance": row["instance"],
    }


def _data(continent, **over) -> dict:
    held = {
        "continent": continent,
        "continents": None,
        "members": None,
        "instance_members": None,
        "other_continents": None,
        "unplaced_members": None,
        "freshest_seconds": None,
    }
    held.update(over)
    return held


def _failed(now_at: int, continent) -> dict:
    unknowns = [
        "continents",
        "freshest_seconds",
        "instance_members",
        "members",
        "other_continents",
        "unplaced_members",
    ]
    sources = {"map": _envelope.source(_envelope.FAILED, now_at)}
    return _envelope.envelope(now_at, sources, unknowns, _data(continent))


def _continent_counts(continents: dict, held: list) -> list:
    return [
        {
            "id": key,
            "name": str(region.get("name") or key),
            "placed": sum(1 for row in held if row["continent"] == key),
        }
        for key, region in continents.items()
    ]


def _other_continents(continents: dict, held: list, continent) -> list:
    if continent is None:
        return []
    return [
        {
            "id": key,
            "name": str(region.get("name") or key),
            "members": [row["name"] for row in held if row["continent"] == key],
        }
        for key, region in continents.items()
        if key != continent
    ]


def _parse_rows(dots: list, lost: list, continents: dict) -> tuple[list, list, int]:
    placed = [_dot(row, continents) for row in dots]
    unplaced = [_member(row) for row in lost]
    unreadable = sum(1 for row in placed if row is None) + sum(
        1 for row in unplaced if row is None
    )
    return (
        [row for row in placed if row is not None],
        [row for row in unplaced if row is not None],
        unreadable,
    )


def _answer(now_at, continent, continents, payload) -> dict:
    if not isinstance(payload, dict):
        return _failed(now_at, continent)
    dots, lost = payload.get("dots"), payload.get("unplaced_members")
    if not isinstance(dots, list) or not isinstance(lost, list):
        return _failed(now_at, continent)
    # The clock alone never fails the world: a future stamp clamps to
    # zero, and a clock of any other shape is unmeasured, named below.
    clock = payload.get("freshest_seconds")
    freshest = max(0, clock) if _whole(clock) else None
    held, unplaced, unreadable = _parse_rows(dots, lost, continents)
    shown = (
        held
        if continent is None
        else [row for row in held if row["continent"] == continent]
    )
    unknowns = []
    if unreadable:
        unknowns.append("members.unreadable_members")
    if freshest is None:
        unknowns.append("freshest_seconds")
    data = _data(
        continent,
        continents=_continent_counts(continents, held),
        members=shown,
        instance_members=[row["name"] for row in shown if row["instance"]],
        other_continents=_other_continents(continents, held, continent),
        unplaced_members=unplaced,
        freshest_seconds=freshest,
    )
    # Members with no measured clock are a partial answer, never an
    # ok source with an unnamed cost; an empty world keeps its null
    # clock and stays measured, because nothing was fresh.
    unclocked = freshest is None and bool(dots or lost)
    state = _envelope.PARTIAL if unreadable or unclocked else _envelope.OK
    sources = {"map": _envelope.source(state, now_at)}
    return _envelope.envelope(now_at, sources, unknowns, data)


def worldmap(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/map?continent=0 - every fresh member with a named placement, instance and unplaced members explicit."""
    continents = ctx.server.GEO.continents
    values = query.get("continent")
    continent = None if values is None else str(values[0]) if values else ""
    # A repeated parameter is refused, never first wins: a good first
    # value must not smuggle a bad second one past the check.
    if (values and len(values) > 1) or (
        continent is not None and continent not in continents
    ):
        return 400, {
            "error": "bad continent",
            "continents": sorted(continents),
        }
    now_at = int(time.time())
    try:
        # The read opens its own connection, so the shared build needs
        # nothing from this request's reader.
        payload = shared_build(
            ctx,
            "/api/v3/map:payload",
            lambda shared_ctx: shared_ctx.server.map_read(),
            ttl=TTL_SECONDS,
            stale=0.0,
        )
    except Exception:  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 map: the map read failed")
        return 200, _failed(now_at, continent)
    return 200, _answer(now_at, continent, continents, payload)


ROUTES = {"/api/v3/map": worldmap}
