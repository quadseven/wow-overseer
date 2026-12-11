"""GET /api/v3/members: the roster in one read, with the server's verdicts.

The screen this replaces polls the roster, guild gear, watch state and one
series read per guild, then joins them in the browser and re-decides state,
gear problems and shared family blockers there. This composes the reads
that already exist, in process, and decides here:

  the roster     apiv2.members.roster, the shared build v2 already caches
  gear           the map server's guild gear rows through guildgear.build,
                 the same rows and rules /api/guildgear serves
  series         the cached apiv2 series read per family guild, for the
                 one recent-progress rate per member it already measures
  raid seats     raidteams.GROUPS, the approved lineup, matched the way
                 the raid read matches it (approved name, else the name
                 before a rename, and only for a member of that guild)

EVERY VERDICT IS THE SERVER'S. A member's state keeps the old browser
order (ghost or dead, stuck, online, offline) with one honesty change: a
life nothing measured is unknown, never a plain offline row. The top
problem is ranked here: a measured ghost or corpse first, then a stalled
family, then the member's own stuck record, then the gear read's flags,
then its flagged weakest slot. A stalled family's blocker is stated once
under `shared_blockers` and referenced by id, never repeated on every
member. Placed in an approved seat is never called ready; `raid_seat`
null means no approved seat, a fact from the lineup data.

A SOURCE THAT FAILS NULLS ITS FACTS and the answer is still a 200, with
the source named in the envelope and no exception words anywhere. Gear
down keeps every roster row with gear null, and a member with no higher
ranked roster problem carries `top_problem_measured` false, so a missing
gear problem is never drawn as no problem. One
guild's series failing keeps the other guild's rates. The roster down is
a roster this read cannot describe at all, so it raises and the map
server's shared 503 answers.

The lazy overview, GET /api/v3/members/{id}, is one member's row from the
same shared build plus its shared blocker. Gear, quests, bags, bank and
activity tabs are not here and never ride in the roster.

The whole build is shared for five seconds with a thirty second stale
window, generated_at stamped inside it, so callers inside the window read
identical bytes and the shared send's ETag can answer a 304.
"""

from __future__ import annotations

import logging
import time
from dataclasses import replace

import guildgear
import raidteams
from apiv2 import _scope, presence
from apiv2 import members as roster_read
from apiv2 import series as series_read
from apiv2._context import shared_build

from . import _envelope

log = logging.getLogger(__name__)

TTL_SECONDS = 5.0
STALE_SECONDS = 30.0


def _read(label: str, fetch):
    """(the source's answer, None), or (None, the failure), logged here."""
    try:
        return fetch(), None
    except Exception as err:  # one source down is a null section
        log.exception("v3 members: the %s read failed", label)
        return None, err


def _gear_by_name(payload: dict | None) -> dict | None:
    if payload is None:
        return None
    return {
        row["name"]: row
        for guild in payload.get("guilds") or ()
        for row in guild.get("members") or ()
        if isinstance(row, dict) and row.get("name")
    }


def _series_one(ctx, name: str) -> dict:
    code, payload = series_read.series({"guild": [name]}, ctx)
    if code != 200:
        raise OSError(f"series answered {code}")
    return payload


def _series_reads(ctx, roster: dict, now_at: int) -> tuple[dict, dict]:
    """(member name -> its rate row, the series source reading).

    Only family guilds the roster actually holds are asked, each through
    the cached v2 read; one failing keeps the others.
    """
    held = {row.get("guild") for row in roster.get("members") or ()}
    names, err = _read(
        "guild list",
        lambda: [row["name"] for row in ctx.families.guilds() if row["name"] in held],
    )
    if err is not None:
        return {}, _envelope.source(_envelope.FAILED, now_at, guilds={})
    rates, states = {}, {}
    for name in names:
        got, failed = _read("series", lambda name=name: _series_one(ctx, name))
        states[name] = _envelope.source(
            _envelope.FAILED if failed else _envelope.OK, now_at
        )
        if got is not None:
            rates.update(got.get("by_member") or {})
    seen = {row["state"] for row in states.values()}
    if not seen:
        state = _envelope.NONE
    elif seen == {_envelope.FAILED}:
        state = _envelope.FAILED
    elif _envelope.FAILED in seen:
        state = _envelope.PARTIAL
    else:
        state = _envelope.OK
    return rates, _envelope.source(state, now_at, guilds=states)


def _seats(roster: dict) -> dict:
    """(guild, name) -> the approved seat, for roster members only."""
    held = {
        (row.get("guild") or "", row.get("name")) for row in roster.get("members") or ()
    }
    out = {}
    for guild, groups in raidteams.GROUPS.items():
        for number, group in enumerate(groups, start=1):
            for seat in group:
                name = next(
                    (
                        candidate
                        for candidate in (seat.name, seat.was)
                        if candidate and (guild, candidate) in held
                    ),
                    None,
                )
                if name:
                    out[(guild, name)] = {
                        "group": number,
                        "seat": seat.seat,
                        "tree": seat.tree,
                        "approved": seat.name,
                    }
    return out


def _family_key(roster: dict, leader: str) -> str:
    return next(
        (
            key
            for key, names in (roster.get("families") or {}).items()
            if names and names[0] == leader
        ),
        "",
    )


def _shared_blockers(roster: dict) -> list:
    held = {row.get("name") for row in roster.get("members") or ()}
    out = []
    for stall in roster.get("stalled_families") or ():
        if not isinstance(stall, dict) or not stall.get("leader"):
            continue
        leader = stall["leader"]
        family = _family_key(roster, leader)
        out.append(
            {
                "id": f"stalled_family:{family or leader}",
                "kind": "stalled_family",
                "family": family,
                "leader": leader,
                "members": [
                    name for name in stall.get("members") or () if name in held
                ],
                "label": stall.get("blocker") or "Stalled",
                "since": stall.get("since"),
                "severity": 3,
            }
        )
    return out


def _state(row: dict) -> dict:
    life = row.get("life")
    if life in ("ghost", "dead"):
        return {
            "key": life,
            "tone": "bad",
            "label": "Released spirit" if life == "ghost" else "Dead",
        }
    if row.get("stuck"):
        return {"key": "stuck", "tone": "warn", "label": "Stuck"}
    if life is None:
        # Nothing measured this member's life: unknown, never offline by
        # absence and never green.
        return {"key": "unknown", "tone": "unknown", "label": "Not measured"}
    if row.get("online"):
        return {"key": "online", "tone": "ok", "label": "Online"}
    return {"key": "offline", "tone": "unknown", "label": "Offline"}


def _problem(kind: str, severity: int, label: str, since, shared_id=None) -> dict:
    return {
        "kind": kind,
        "severity": severity,
        "tone": "bad" if severity >= 3 else "warn",
        "label": label,
        "since": since,
        "shared_id": shared_id,
    }


def _gear_problem(gear: dict | None) -> dict | None:
    if gear is None:
        return None
    flags = [str(flag) for flag in gear.get("flags") or ()]
    if flags:
        return _problem("gear", 2, "; ".join(flags), None)
    weakest = gear.get("weakest_verdict") or {}
    if weakest.get("flagged"):
        return _problem(
            "gear",
            1,
            f"Weakest: {weakest.get('slot') or 'slot'}, "
            f"item level {weakest.get('item_level')}",
            None,
        )
    return None


def _top_problem(row: dict, gear: dict | None, shared: dict | None) -> dict | None:
    life = row.get("life")
    if life in ("ghost", "dead"):
        return _problem(life, 3, "Released spirit" if life == "ghost" else "Dead", None)
    if shared is not None:
        return _problem(
            "stalled_family", 3, "Family stalled", shared["since"], shared["id"]
        )
    if row.get("stuck"):
        return _problem(
            "stuck",
            2,
            row.get("blocker") or row.get("step") or "Stuck",
            row.get("since"),
        )
    return _gear_problem(gear)


def _gear_facts(gear: dict | None) -> dict | None:
    if gear is None:
        return None
    weakest = gear.get("weakest_verdict")
    return {
        "worn": gear.get("worn"),
        "of": gear.get("of"),
        "empty": gear.get("empty"),
        "flags": list(gear.get("flags") or ()),
        "weakest": (
            {
                field: weakest.get(field)
                for field in ("slot", "item_level", "shortfall", "flagged")
            }
            if isinstance(weakest, dict)
            else None
        ),
    }


def _member(row: dict, gear: dict | None, rate: dict, seat, shared) -> dict:
    problem = _top_problem(row, gear, shared)
    return {
        "name": row.get("name") or "",
        "guild": row.get("guild") or "",
        "family": row.get("family") or "",
        "group": row.get("group") or "",
        "lead": bool(row.get("lead")),
        # The roster reads a level nobody saved as 0; here that is null.
        "level": row.get("level") or None,
        "class": row.get("class") or None,
        "zone": row.get("zone") or None,
        "online": bool(row.get("online")),
        "life": row.get("life"),
        "state": _state(row),
        "activity": {
            "doing": row.get("doing") or "",
            "step": row.get("step") or "",
            "line": row.get("line") or "",
            "waiting": row.get("waiting") or "",
            "for_s": row.get("for_s"),
            "job": row.get("job") or "",
        },
        # Nothing worn averages 0.0 in the gear read; that is no item
        # level, not a measured zero.
        "item_level": (gear.get("avg_item_level") or None) if gear else None,
        "gear": _gear_facts(gear),
        "xp_per_hour_24h": rate.get("xp_per_hour_24h"),
        "xp_hours_measured": rate.get("xp_hours_measured"),
        "raid_seat": seat,
        "top_problem": problem,
        # False only when gear was not read and no higher ranked roster
        # problem stands, so a null top problem is never a clean bill.
        "top_problem_measured": gear is not None or problem is not None,
    }


def _unknowns(rows: list, gear_failed: bool) -> list:
    named = []
    if gear_failed or any(row["gear"] is None for row in rows):
        named += ["members.gear", "members.item_level"]
    checks = (
        ("life", "members.life"),
        ("level", "members.level"),
        ("class", "members.class"),
        ("zone", "members.zone"),
        ("xp_per_hour_24h", "members.xp_per_hour_24h"),
    )
    named += [path for field, path in checks if any(row[field] is None for row in rows)]
    return named


def build_members(ctx, now_at: int) -> dict:
    """The whole answer from its sources, at `now_at` Unix seconds."""
    # The context's presence reader is bound to the request's reader, and a
    # stale window refreshes this build after that request has closed it.
    ctx = replace(ctx, presence=lambda names: presence.of(ctx.read, names))
    roster, roster_err = _read("roster", lambda: roster_read.roster({}, ctx)[1])
    if roster_err is not None:
        raise roster_err
    roster = {
        **roster,
        "members": [
            row
            for row in roster.get("members") or ()
            if isinstance(row, dict) and row.get("name")
        ],
    }
    gear_payload, gear_err = _read(
        "gear", lambda: guildgear.build(ctx.server._fetch_guild_gear())
    )
    gear = _gear_by_name(gear_payload)
    rates, series_source = _series_reads(ctx, roster, now_at)
    seats = _seats(roster)
    shared = _shared_blockers(roster)
    shared_of = {name: blocker for blocker in shared for name in blocker["members"]}
    rows = [
        _member(
            row,
            (gear or {}).get(row.get("name")),
            rates.get(row.get("name")) or {},
            seats.get((row.get("guild") or "", row.get("name"))),
            shared_of.get(row.get("name")),
        )
        for row in roster["members"]
    ]
    sources = {
        "roster": _envelope.source(_envelope.OK, roster.get("checked_at") or now_at),
        "gear": _envelope.source(
            _envelope.FAILED if gear_err else _envelope.OK, now_at
        ),
        "series": series_source,
        "raid_seats": _envelope.source(_envelope.OK, now_at),
    }
    data = {
        "members": rows,
        "shared_blockers": shared,
        "guilds": sorted({row["guild"] for row in rows if row["guild"]}),
    }
    return _envelope.envelope(
        now_at, sources, _unknowns(rows, gear_err is not None), data
    )


def _payload(ctx) -> dict:
    return shared_build(
        ctx,
        "/api/v3/members",
        lambda shared_ctx: build_members(shared_ctx, int(time.time())),
        ttl=TTL_SECONDS,
        stale=STALE_SECONDS,
    )


def members(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/members - the roster in one read: activity, server
    state, item level, recent XP, ranked top problem and approved seat."""
    return 200, _payload(ctx)


def member_overview(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/members/{id} - one roster member's overview row and its
    shared blocker, with no detail tab payload."""
    name = ((query.get("id") or [""])[0] or "").strip()
    if not _scope.name_shaped(name):
        return 400, {"error": "the member is a character name"}
    answer = _payload(ctx)
    row = next(
        (
            candidate
            for candidate in answer["data"]["members"]
            if candidate["name"].lower() == name.lower()
        ),
        None,
    )
    if row is None:
        return 404, {"error": "no such roster member", "name": name}
    shared = next(
        (
            blocker
            for blocker in answer["data"]["shared_blockers"]
            if row["name"] in blocker["members"]
        ),
        None,
    )
    return 200, _envelope.envelope(
        answer["generated_at"],
        answer["sources"],
        _unknowns([row], False),
        {"member": row, "shared_blocker": shared},
    )


ROUTES = {
    "/api/v3/members": members,
    "/api/v3/members/{id}": member_overview,
}
