"""GET /api/v3/now: the Now page in one read, with the server's verdicts.
GET /api/v3/attention: every attention row of that same build.

The page this replaces polls the eye, the roster, the stuck list, the runs,
the wall, the map and more, then decides in the browser what is wrong. This
composes the reads that already exist, in process, and decides here:

  the eye        map_server.eye_reading, the rollup /api/eye serves
  the roster     apiv2.members.roster, the shared build v2 already caches
  the runs       guildrun's active and recent runs (apiv3/_runs.py)
  readiness      the cached apiv2 Ragnaros read, per guild with an approved
                 raid (raidteams.GROUPS names the approved seats; a guild
                 with none has no readiness, which is null and not a failure)

The shell's facts (the families and guilds the nav draws) ride in the same
answer, so a page needs no separate shell read. Nothing else is here: no
agenda, chronicle, series, wall, map, decree, council, wealth or recap.

EVERY VERDICT IS THE SERVER'S. The realm's is its worst tier. Attention is
ranked and deduped here, and capped for the Now page alone: a stalled family
is one row that subsumes its members' stuck, ghost and corpse records, a ghost
or a corpse needs a measured life, a stuck member nobody covers keeps its own
row, and a slow or unverified run names itself. A guild's placed seats are never called ready:
nothing in the readiness read counts a seat that passes every gate, so no
such field is invented.

A SOURCE THAT FAILS NULLS ITS SECTION and the answer is still a 200, with
the source named in the envelope and no exception words anywhere. One
guild's readiness failing keeps the other guild's. The eye and the roster
down together is a realm this read cannot describe at all, so it raises and
the map server's shared 503 answers.

The whole build is shared for five seconds with a thirty second stale
window, generated_at stamped inside it, so callers inside the window read
identical bytes and the shared send's ETag can answer a 304.
"""

from __future__ import annotations

import logging
import statistics
import time
from dataclasses import replace

import raidteams
from apiv2 import members, presence
from apiv2 import ragnaros as ragnaros_read
from apiv2._context import shared_build

from . import _envelope, _runs

log = logging.getLogger(__name__)

TTL_SECONDS = 5.0
STALE_SECONDS = 30.0
ATTENTION_SHOWN = 12

_TIER_TONES = {"OFF": "bad", "PARTIAL": "warn", "ON": "ok"}
_TIER_RANK = {"OFF": 0, "PARTIAL": 1, "ON": 2}
_KIND_RANK = {"run": 0, "stalled_family": 1, "stuck": 2, "ghost": 3, "dead": 3}
_UNSET = object()


def _read(label: str, fetch):
    """(the source's answer, None), or (None, the failure), logged here.

    The failure's words stay in the log: the envelope names the source and
    its state, and a page is never handed an exception to draw.
    """
    try:
        return fetch(), None
    except Exception as err:  # noqa: BLE001 - one source down is a null section
        log.exception("v3 now: the %s read failed", label)
        return None, err


def _shell(ctx) -> dict:
    return {
        "families": [
            {"key": key, "names": list(names)}
            for key, names in ctx.families.families().items()
        ],
        "guilds": [
            {"name": row["name"], "family": row.get("family") or ""}
            for row in ctx.families.guilds()
        ],
    }


def _realm(eye: dict | None) -> dict | None:
    if eye is None:
        return None
    tiers = eye.get("tiers") or []
    worst = min(
        tiers, key=lambda row: _TIER_RANK.get(row.get("state"), 1), default=None
    )
    tone = _TIER_TONES.get((worst or {}).get("state"), "unknown")
    return {
        "verdict": {
            "tone": tone,
            "label": (worst or {}).get("headline") or "Realm not measured",
        },
        "worst_tier": worst,
        "tiers": tiers,
        "strip": eye.get("strip") or [],
        "honest": eye.get("honest") or "",
    }


def _member(row: dict) -> dict:
    out = {
        "name": row.get("name") or "",
        "class": row.get("class") or "",
        # The roster reads a level nobody saved as 0; here that is null.
        "level": row.get("level") or None,
        "guild": row.get("guild") or "",
        "lead": bool(row.get("lead")),
        "online": bool(row.get("online")),
        "life": row.get("life"),
        "zone": row.get("zone") or None,
        "doing": row.get("doing") or "",
        "line": row.get("line") or "",
    }
    if row.get("stuck"):
        out["stuck"] = True
        out["stuck_kind"] = row.get("stuck_kind") or ""
        out["since"] = row.get("since")
        if row.get("follows"):
            out["follows"] = row["follows"]
    return out


def _levels(rows: list) -> dict | None:
    levels = [int(row["level"]) for row in rows if row.get("level")]
    if not levels:
        return None
    median = statistics.median(levels)
    return {
        "min": min(levels),
        "median": int(median) if float(median).is_integer() else median,
        "max": max(levels),
    }


def _placed(payload: dict) -> int | None:
    """Seats with a member in them, or None when the seat read was not made.

    An open seat fails the first milestone and is named as its blocker, so a
    measured first milestone with no open seat blocker has every seat placed.
    Placed is not ready, and is never called it.
    """
    first = next(
        (row for row in payload.get("milestones") or () if row.get("key") == "A"),
        None,
    )
    if not first or not first.get("measured"):
        return None
    seats = payload.get("seats")
    if not isinstance(seats, int) or isinstance(seats, bool):
        return None
    blocker = next(
        (
            row
            for row in first.get("blockers") or ()
            if isinstance(row, dict) and row.get("key") == "open-seat"
        ),
        None,
    )
    if blocker is None:
        return seats
    open_seats = blocker.get("seats_short")
    if not isinstance(open_seats, int) or isinstance(open_seats, bool):
        return None
    return seats - open_seats


def _readiness(payload: dict | None) -> dict | None:
    if payload is None:
        return None
    blockers = payload.get("blockers") or []
    top = blockers[0] if blockers else None
    return {
        "seats": payload.get("seats"),
        "placed": _placed(payload),
        "total_percent": (payload.get("total") or {}).get("percent"),
        "milestones": [
            {
                field: row.get(field)
                for field in (
                    "key",
                    "label",
                    "unit",
                    "have",
                    "want",
                    "percent",
                    "measured",
                    "unread",
                    "seats_short",
                )
            }
            for row in payload.get("milestones") or ()
        ],
        "top_blocker": (
            {
                field: top.get(field)
                for field in ("key", "text", "seats_short", "milestone")
            }
            if top
            else None
        ),
        "attempts": payload.get("attempts"),
    }


def _guild_names(shell: dict | None, roster: dict) -> list:
    """The shell's guilds in its order, then any the roster alone names."""
    names = [row["name"] for row in (shell or {}).get("guilds") or ()]
    extra = sorted(
        {row.get("guild") for row in roster.get("members") or () if row.get("guild")}
        - set(names)
    )
    return names + extra


def _ragnaros(ctx, name: str) -> dict:
    """The cached Ragnaros payload, or a failure when it does not answer 200
    (a guild the roster names and the shell does not is outside its set)."""
    code, payload = ragnaros_read.ragnaros({"guild": [name]}, ctx)
    if code != 200:
        raise OSError("readiness answered %d" % code)
    return payload


def _readiness_reads(ctx, names: list, now_at: int) -> tuple[dict, dict]:
    """(guild -> payload or None, guild -> its source reading).

    A guild with no approved raid is `none`, a guild whose read failed is
    `failed`, and neither takes the other guild's readiness with it.
    """
    payloads, states = {}, {}
    for name in names:
        if name not in raidteams.GROUPS:
            payloads[name] = None
            states[name] = _envelope.source(_envelope.NONE, now_at)
            continue
        got, err = _read("readiness", lambda name=name: _ragnaros(ctx, name))
        payloads[name] = None if err else got
        checked = (got or {}).get("checked_at") or now_at
        states[name] = _envelope.source(
            _envelope.FAILED if err else _envelope.OK, checked
        )
    return payloads, states


def _readiness_source(states: dict, now_at: int) -> dict:
    seen = {row["state"] for row in states.values()}
    if not seen or seen == {_envelope.NONE}:
        state = _envelope.NONE
    elif seen == {_envelope.FAILED}:
        state = _envelope.FAILED
    elif _envelope.FAILED in seen:
        state = _envelope.PARTIAL
    else:
        state = _envelope.OK
    return _envelope.source(state, now_at, guilds=states)


def _guilds(roster: dict, names: list, readiness: dict, runs: list | None) -> list:
    rows = roster.get("members") or []
    out = []
    for name in names:
        mine = [row for row in rows if row.get("guild") == name]
        out.append(
            {
                "name": name,
                "size": len(mine),
                "online": sum(1 for row in mine if row.get("online")),
                "at_60": sum(1 for row in mine if int(row.get("level") or 0) >= 60),
                "stuck": sum(1 for row in mine if row.get("stuck")),
                "ghosts": sum(1 for row in mine if row.get("life") == "ghost"),
                "levels": _levels(mine),
                "families": sorted(
                    {row["family"] for row in mine if row.get("family")}
                ),
                # A run read that failed counts no runs, and says so.
                "active_runs": (
                    None
                    if runs is None
                    else sum(1 for run in runs if run["guild"] == name)
                ),
                "readiness": _readiness(readiness.get(name)),
            }
        )
    return out


def _family_verdict(stalled: bool, names: list, rows: list) -> dict:
    if stalled:
        return {"tone": "bad", "label": "Stalled"}
    if not rows:
        return {"tone": "unknown", "label": "Not measured"}
    if any(row.get("stuck") for row in rows):
        return {"tone": "warn", "label": "A member is stuck"}
    if any(row.get("life") == "ghost" for row in rows):
        return {"tone": "warn", "label": "A member is a ghost"}
    if any(row.get("life") == "dead" for row in rows):
        return {"tone": "warn", "label": "A member is dead"}
    if len(rows) < len(names) or any(row.get("life") is None for row in rows):
        # A member the roster does not hold (the leader included), or a life
        # nothing measured: the rest moving is not the family moving.
        return {"tone": "unknown", "label": "Not fully measured"}
    if not any(row.get("online") for row in rows):
        return {"tone": "unknown", "label": "Nobody online"}
    return {"tone": "ok", "label": "Moving"}


def _families(roster: dict) -> list:
    by_name = {row.get("name"): row for row in roster.get("members") or ()}
    stalls = {row.get("leader"): row for row in roster.get("stalled_families") or ()}
    out = []
    for key, names in (roster.get("families") or {}).items():
        rows = [by_name[name] for name in names if name in by_name]
        stall = stalls.get(names[0]) if names else None
        out.append(
            {
                "key": key,
                "leader": names[0] if names else "",
                "guild": next((row["guild"] for row in rows if row.get("guild")), ""),
                "members": [_member(row) for row in rows],
                "online": sum(1 for row in rows if row.get("online")),
                "levels": _levels(rows),
                "stalled": stall is not None,
                "blocker": (stall or {}).get("blocker") or None,
                "since": (stall or {}).get("since"),
                "verdict": _family_verdict(stall is not None, names, rows),
            }
        )
    return out


def _item(
    kind,
    severity,
    subject,
    problem,
    since,
    guild,
    family,
    to,
    life=None,
    zone=_UNSET,
    stuck_kind=None,
    member=None,
) -> dict:
    row = {
        "id": "%s:%s" % (kind, to["id"]),
        "kind": kind,
        "severity": severity,
        "tone": "bad" if severity >= 3 else "warn",
        "subject": subject,
        "problem": problem,
        "since": since,
        "guild": guild or "",
        "family": family or "",
        "to": to,
    }
    if life is not None:
        row["life"] = life
    if zone is not _UNSET:
        row["zone"] = zone or None
    if stuck_kind is not None:
        row["stuck_kind"] = stuck_kind
    if member is not None:
        row["class"] = member.get("class") or ""
        row["level"] = member.get("level")
    return row


def _family_key(roster: dict, leader: str) -> str:
    return next(
        (
            key
            for key, names in (roster.get("families") or {}).items()
            if names and names[0] == leader
        ),
        "",
    )


def _roster_attention(roster: dict) -> list:
    rows = roster.get("members") or []
    by_name = {row.get("name"): row for row in rows}
    items, covered = [], set()
    for stall in roster.get("stalled_families") or ():
        leader = stall.get("leader") or ""
        covered.update(stall.get("members") or ())
        covered.add(leader)
        key = _family_key(roster, leader)
        covered.update((roster.get("families") or {}).get(key) or ())
        items.append(
            _item(
                "stalled_family",
                3,
                leader,
                stall.get("blocker") or "Stalled",
                stall.get("since"),
                (by_name.get(leader) or {}).get("guild"),
                key,
                {"type": "family", "id": key or leader},
                zone=stall.get("zone") or (by_name.get(leader) or {}).get("zone"),
            )
        )
    # Stuck members lead ordinary dead or ghost rows so death-looping and
    # run-wiping bots keep their blocker and wait duration; life rides along
    # when the stuck member is dead or a released spirit. One inside a stalled
    # family is that family's row already.
    stuck = [row for row in rows if row.get("stuck") and row.get("name") not in covered]
    covered.update(row.get("name") for row in stuck)
    items += [
        _item(
            "stuck",
            2,
            row.get("name") or "",
            row.get("blocker") or row.get("step") or "Stuck",
            row.get("since"),
            row.get("guild"),
            row.get("family"),
            {"type": "member", "id": row.get("name") or ""},
            life=row["life"] if row.get("life") in ("ghost", "dead") else None,
            zone=row.get("zone"),
            stuck_kind=row.get("stuck_kind") or "",
            member=row,
        )
        for row in stuck
    ]
    # A ghost or a corpse is a measured life and nothing else: a member the
    # save says nothing about is unknown, never dead by absence. One inside
    # a stalled family or already emitted as stuck is covered already.
    down = [
        row
        for row in rows
        if row.get("life") in ("ghost", "dead") and row.get("name") not in covered
    ]
    covered.update(row.get("name") for row in down)
    items += [
        _item(
            row["life"],
            2,
            row.get("name") or "",
            "Released spirit" if row["life"] == "ghost" else "Dead",
            None,
            row.get("guild"),
            row.get("family"),
            {"type": "member", "id": row.get("name") or ""},
            zone=row.get("zone"),
            member=row,
        )
        for row in down
    ]
    return items


def _run_attention(runs: list) -> list:
    return [
        _item(
            "run",
            3 if run["verdict"]["tone"] == "bad" else 2,
            run["place"],
            run["verdict"]["label"],
            run["last_boss_at"] or run["started_at"],
            run["guild"],
            "",
            {"type": "run", "id": str(run["id"])},
        )
        for run in runs
        if run["live"] and run["verdict"]["tone"] in ("warn", "bad")
    ]


def _attention(
    roster: dict | None, runs: list | None
) -> tuple[list | None, int | None]:
    """(every row, ranked, and how many there are), or (None, None)
    when neither source that can name a problem answered. The total is null
    when one source failed: the rows that answered still draw, but their
    count is no exact total for a realm half read."""
    if roster is None and runs is None:
        return None, None
    items = _roster_attention(roster) if roster is not None else []
    items += _run_attention(runs) if runs is not None else []
    deduped = list({row["id"]: row for row in reversed(items)}.values())
    deduped.sort(
        key=lambda row: (
            -row["severity"],
            _KIND_RANK[row["kind"]],
            row["since"] is None,
            row["since"] or 0,
            row["id"],
        )
    )
    total = len(deduped) if roster is not None and runs is not None else None
    return deduped, total


def _unknowns(readings: dict, states: dict, data: dict) -> list:
    named = []
    if readings["shell"] is None:
        named.append("shell")
    if readings["eye"] is None:
        named.append("realm")
    if readings["roster"] is None:
        named += ["attention.roster", "families", "guilds"]
    if readings["runs"] is None:
        named += ["attention.runs", "recent_runs", "runs"]
    else:
        live, back, window_unknowns = readings["runs"]
        named += (
            _runs.unknowns("runs", live)
            + _runs.unknowns("recent_runs", back)
            + window_unknowns
        )
    named += [
        "guilds.%s.readiness" % name
        for name, row in states.items()
        # `none` is no approved raid, a fact; only a failure is unmeasured.
        if row["state"] == _envelope.FAILED
    ]
    if data["attention"] is None:
        named.append("attention")
    if data["attention_total"] is None:
        named.append("attention_total")
    for guild in data["guilds"] or ():
        for field in ("active_runs", "levels"):
            if guild[field] is None:
                named.append("guilds.%s.%s" % (guild["name"], field))
        readiness = guild["readiness"]
        if readiness is not None and readiness["placed"] is None:
            named.append("guilds.%s.readiness.placed" % guild["name"])
    for family in data["families"] or ():
        if family["levels"] is None:
            named.append("families.%s.levels" % family["key"])
    return named


def _data(readings: dict, names: list, readiness: dict) -> dict:
    roster, runs = readings["roster"], readings["runs"]
    live, back = runs[:2] if runs is not None else (None, None)
    attention, total = _attention(roster, live)
    return {
        "shell": readings["shell"],
        "realm": _realm(readings["eye"]),
        "attention": attention,
        "attention_total": total,
        "guilds": (None if roster is None else _guilds(roster, names, readiness, live)),
        "runs": live,
        "families": None if roster is None else _families(roster),
        "recent_runs": back,
    }


def build_all(ctx, now_at: int) -> dict:
    """The whole answer from its sources, at `now_at` Unix seconds, with every
    attention row."""
    # The context's presence reader is bound to the request's reader, and a
    # stale window refreshes this build after that request has closed it.
    # Bind presence to the reader this build owns.
    ctx = replace(ctx, presence=lambda names: presence.of(ctx.read, names))
    shell, _shell_err = _read("shell", lambda: _shell(ctx))
    eye, eye_err = _read("eye", lambda: ctx.server.eye_reading(rd=ctx.read))
    roster, roster_err = _read("roster", lambda: members.roster({}, ctx)[1])
    if eye_err is not None and roster_err is not None:
        # No rollup and no roster is a realm this read cannot describe: the
        # map server's shared 503, never a page of nulls.
        raise roster_err
    runs, _runs_err = _read("runs", lambda: _runs.fetch(ctx.read, now_at))
    readings = {"shell": shell, "eye": eye, "roster": roster, "runs": runs}
    names = _guild_names(shell, roster) if roster is not None else []
    readiness, states = _readiness_reads(ctx, names, now_at)
    sources = {
        label: _envelope.source(
            _envelope.FAILED if readings[label] is None else _envelope.OK, now_at
        )
        for label in ("shell", "eye", "roster", "runs")
    }
    if roster is not None and roster.get("checked_at"):
        # The roster is a shared build of its own: its clock, not this one's.
        sources["roster"]["checked_at"] = int(roster["checked_at"])
    sources["readiness"] = _readiness_source(states, now_at)
    data = _data(readings, names, readiness)
    return _envelope.envelope(now_at, sources, _unknowns(readings, states, data), data)


def now_page(whole: dict) -> dict:
    """The Now page's share of a build: its first attention rows, and the count
    of them all."""
    data = whole["data"]
    if data["attention"] is None:
        return whole
    shown = data["attention"][:ATTENTION_SHOWN]
    return {**whole, "data": {**data, "attention": shown}}


def attention_page(whole: dict) -> dict:
    """The Attention page's share of a build: every row, the families and the runs."""
    keys = ("attention", "attention_total", "families", "runs", "recent_runs")
    return {**whole, "data": {key: whole["data"][key] for key in keys}}


def build_now(ctx, now_at: int) -> dict:
    """What /api/v3/now answers, at `now_at` Unix seconds."""
    return now_page(build_all(ctx, now_at))


def _shared(ctx) -> dict:
    """One build for both routes, so the two pages never disagree."""
    return shared_build(
        ctx,
        "/api/v3/now",
        lambda shared_ctx: build_all(shared_ctx, int(time.time())),
        ttl=TTL_SECONDS,
        stale=STALE_SECONDS,
    )


def now(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/now - the Now page in one read: shell facts, the realm's
    verdict, ranked attention, guilds, families and runs."""
    return 200, now_page(_shared(ctx))


def attention(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/attention - every family, member and run that needs a look,
    worst first, with the families and the runs."""
    return 200, attention_page(_shared(ctx))


ROUTES = {"/api/v3/now": now, "/api/v3/attention": attention}
