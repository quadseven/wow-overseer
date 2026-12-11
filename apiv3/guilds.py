"""The guild screens in one read each, with the server's verdicts.

    GET /api/v3/guilds            the comparison
    GET /api/v3/guilds/{id}       one guild's overview
    GET /api/v3/guild-raid/{id}   one guild's raid milestones

The apiv3 router hands over one trailing `{id}` segment, so the raid read
is its own prefix rather than a second segment under the guild: no router
change, and no query parameter a page could misspell. The id is a family
guild's name, matched without case against the same closed set every v2
guild read answers for (apiv2/_scope.py), and anything else is refused
before a source is read.

Nothing here is a second opinion. The guild and family summaries are the
Now read's own (apiv3/now.py), the runs carry the shared v3 run verdicts
(apiv3/_runs.py), and readiness is the cached Ragnaros read the Now read
already composes. What this module adds is the raid page's whole story:
every milestone with its state, the blockers ranked by the seats they hold
back, and attunement worded as what the server data supports.

PLACED IS NEVER READY. Nothing in the readiness read counts a seat that
passes every milestone, so no such field is invented: a guild whose
milestones all pass is told exactly that, and one short a milestone is
told how many. ATTUNEMENT IS A SHORTCUT, NOT AN ENTRY GATE: the read
counts seats with Attunement to the Core rewarded (either of the core's
two quest rows), and the Molten Core window itself asks only a raid group
and level 50 (raidready.ATTUNEMENT_QUESTS), so milestone E is drawn as
the shortcut it is. H is the attempt, not a readiness milestone.

Null always means not measured. A milestone nobody could read keeps its
unread count and nulls its have, percent and seats short, because the
source's zero there is an empty tally and not a measured zero. A measured
zero (no ghosts, no attempts entered) stays zero. A guild with no approved
raid is a fact (`none`), a failed read is a partial answer with its section
null, and no exception words reach a page.
"""

from __future__ import annotations

import time
from dataclasses import replace

from apiv2 import _scope, members, presence
from apiv2._context import shared_build

from . import _envelope, _runs
from . import now as now_read

TTL_SECONDS = 5.0
STALE_SECONDS = 30.0
ID_MAX = 64

_ATTUNEMENT_BASIS = (
    "Seats with Attunement to the Core rewarded in the server read, "
    "either of the quest's two rows. Unread seats are neither attuned "
    "nor unattuned."
)
_ATTUNEMENT_NOTE = (
    "A shortcut to the portal, not the Molten Core entry gate: the "
    "window itself asks only a raid group and level 50."
)
_KINDS = {"E": "shortcut", "H": "attempt"}


def _gate(row: dict) -> dict:
    """One milestone as a page draws it: its state, and nulls when unread."""
    measured = bool(row.get("measured"))
    have, want = row.get("have"), row.get("want")
    if not measured or have is None or want is None:
        state = "not_measured"
    elif have >= want:
        state = "passing"
    elif not row.get("seats_short") and row.get("unread"):
        # Seats nobody read, and no measured failure: the gap may be
        # only the unread seats, so it is not a measured shortfall.
        state = "not_measured"
    else:
        state = "short"
    out = {
        field: row.get(field)
        for field in ("key", "label", "rule", "unit", "want", "unread", "reason")
    }
    out.update(
        kind=_KINDS.get(row.get("key"), "milestone"),
        state=state,
        measured=measured,
        # An unmeasured milestone's tally is empty, not a measured zero.
        have=have if measured else None,
        percent=row.get("percent") if measured else None,
        seats_short=row.get("seats_short") if measured else None,
        blockers=list(row.get("blockers") or ()) if measured else [],
    )
    return out


def _gates(payload: dict) -> list:
    return [_gate(row) for row in payload.get("milestones") or ()]


def _blockers(payload: dict, gates: list) -> list:
    """Ranked blockers on measured milestones only: the source can carry
    a held-seat note on a milestone nobody read, and ranking that note
    would draw an unread gate as a measured shortfall."""
    measured = {g["key"] for g in gates if g["measured"]}
    return sorted(
        (
            b
            for b in payload.get("blockers") or ()
            if b.get("seats_short") and b.get("milestone") in measured
        ),
        key=lambda b: (-b["seats_short"], b.get("milestone") or "", b.get("key") or ""),
    )


def _verdict(state: str, payload: dict | None) -> dict:
    """The raid verdict: milestones, never a ready count. E is the
    attunement shortcut and H the attempt, and both are left out, so a
    guild is not short a milestone for a shortcut it does not need or
    for not having killed Ragnaros yet."""
    if state == _envelope.FAILED or (payload is None and state != _envelope.NONE):
        return {"tone": "unknown", "label": "Raid readiness not measured"}
    if state == _envelope.NONE:
        return {"tone": "neutral", "label": "No approved raid"}
    gates = [g for g in _gates(payload) if g["kind"] == "milestone"]
    short = [g for g in gates if g["state"] == "short"]
    if short:
        word = "milestone" if len(short) == 1 else "milestones"
        return {"tone": "warn", "label": "%d raid %s short" % (len(short), word)}
    if any(g["state"] == "not_measured" for g in gates) or not gates:
        return {"tone": "unknown", "label": "Raid milestones not fully measured"}
    return {"tone": "ok", "label": "Every raid milestone passes"}


def _summary_readiness(payload: dict | None) -> dict | None:
    """The Now readiness summary, its milestones normalized like the raid
    page's gates so the two screens cannot disagree about a zero."""
    got = now_read._readiness(payload)
    if got is None:
        return None
    gates = _gates(payload)
    got["milestones"] = [
        {field: gate[field] for field in gate if field not in ("rule", "blockers")}
        for gate in gates
    ]
    ranked = _blockers(payload, gates)
    got["top_blocker"] = (
        {
            field: ranked[0].get(field)
            for field in ("key", "text", "seats_short", "milestone")
        }
        if ranked
        else None
    )
    return got


def _augment(rows: list, roster: dict, readiness: dict, states: dict) -> list:
    members_rows = roster.get("members") or []
    for row in rows:
        mine = [m for m in members_rows if m.get("guild") == row["name"]]
        state = (states.get(row["name"]) or {}).get("state", _envelope.NONE)
        row["dead"] = sum(1 for m in mine if m.get("life") == "dead")
        row["life_unmeasured"] = sum(1 for m in mine if m.get("life") is None)
        row["readiness"] = _summary_readiness(readiness.get(row["name"]))
        row["readiness_state"] = state
        row["verdict"] = _verdict(state, readiness.get(row["name"]))
    return rows


def _compose(ctx, now_at: int, wanted: str | None = None) -> dict:
    """The shared reads behind the comparison and the overview."""
    ctx = replace(ctx, presence=lambda names: presence.of(ctx.read, names))
    shell, _err = now_read._read("shell", lambda: now_read._shell(ctx))
    roster, _err = now_read._read("roster", lambda: members.roster({}, ctx)[1])
    runs, _err = now_read._read("runs", lambda: _runs.fetch(ctx.read, now_at))
    if roster is None:
        names = []
    elif wanted:
        names = [wanted]
    else:
        names = now_read._guild_names(shell, roster)
    readiness, states = now_read._readiness_reads(ctx, names, now_at)
    sources = {
        label: _envelope.source(
            _envelope.FAILED if got is None else _envelope.OK, now_at
        )
        for label, got in (("shell", shell), ("roster", roster), ("runs", runs))
    }
    if roster is not None and roster.get("checked_at"):
        sources["roster"]["checked_at"] = int(roster["checked_at"])
    sources["readiness"] = now_read._readiness_source(states, now_at)
    return {
        "shell": shell,
        "roster": roster,
        "runs": runs,
        "names": names,
        "readiness": readiness,
        "states": states,
        "sources": sources,
    }


def _summaries(got: dict) -> list | None:
    if got["roster"] is None:
        return None
    live = got["runs"][0] if got["runs"] is not None else None
    rows = now_read._guilds(got["roster"], got["names"], got["readiness"], live)
    return _augment(rows, got["roster"], got["readiness"], got["states"])


def _unknowns(got: dict, prefix: str) -> list:
    named = []
    if got["shell"] is None:
        named.append("shell")
    if got["roster"] is None:
        named += [prefix] if prefix == "guilds" else [prefix, "families", "classes"]
    if got["runs"] is None:
        named.append("runs")
    named += [
        "guilds.%s.readiness" % name
        for name, row in got["states"].items()
        if row["state"] == _envelope.FAILED
    ]
    for name, payload in got["readiness"].items():
        if payload:
            named += [
                "guilds.%s.raid.gates.%s" % (name, gate["key"])
                for gate in _gates(payload)
                if gate["state"] == "not_measured"
            ]
            if now_read._placed(payload) is None:
                named.append("guilds.%s.readiness.placed" % name)
            if not (payload.get("attempts") or {}).get("measured"):
                named.append("guilds.%s.readiness.attempts" % name)
    return named


def build_guilds(ctx, now_at: int) -> dict:
    """The comparison from its sources, at `now_at` Unix seconds."""
    got = _compose(ctx, now_at)
    data = {"shell": got["shell"], "guilds": _summaries(got)}
    return _envelope.envelope(now_at, got["sources"], _unknowns(got, "guilds"), data)


def build_overview(ctx, name: str, now_at: int) -> dict:
    """One guild's overview from its sources, at `now_at` Unix seconds."""
    got = _compose(ctx, now_at, wanted=name)
    roster, runs = got["roster"], got["runs"]
    summaries = _summaries(got)
    mine = (
        [m for m in roster.get("members") or () if m.get("guild") == name]
        if roster is not None
        else []
    )
    classes = {}
    for row in mine:
        if row.get("class"):
            classes[row["class"]] = classes.get(row["class"], 0) + 1
    data = {
        "shell": got["shell"],
        "guild": summaries[0] if summaries else None,
        "families": (
            None
            if roster is None
            else [f for f in now_read._families(roster) if f["guild"] == name]
        ),
        "classes": (
            None
            if roster is None
            else [{"class": key, "members": classes[key]} for key in sorted(classes)]
        ),
        "runs": (
            None
            if runs is None
            else {
                "live": [r for r in runs[0] if r["guild"] == name],
                "recent": [r for r in runs[1] if r["guild"] == name],
            }
        ),
    }
    unknowns = _unknowns(got, "guild")
    if runs is not None:
        unknowns += _runs.unknowns("runs.live", data["runs"]["live"])
        unknowns += _runs.unknowns("runs.recent", data["runs"]["recent"])
    return _envelope.envelope(now_at, got["sources"], unknowns, data)


def _attunement(gates: list) -> dict | None:
    gate = next((g for g in gates if g["key"] == "E"), None)
    if gate is None:
        return None
    return {
        field: gate[field]
        for field in ("kind", "state", "measured", "have", "want", "unread", "percent")
    } | {"basis": _ATTUNEMENT_BASIS, "note": _ATTUNEMENT_NOTE}


def _raid(payload: dict) -> dict:
    gates = _gates(payload)
    blockers = _blockers(payload, gates)
    return {
        "seats": payload.get("seats"),
        "placed": now_read._placed(payload),
        "verdict": _verdict(_envelope.OK, payload),
        "total": payload.get("total"),
        "gates": gates,
        "blockers": blockers,
        "attunement": _attunement(gates),
        "attempts": payload.get("attempts"),
        "projected_60": payload.get("projected_60"),
    }


def build_raid(ctx, name: str, now_at: int) -> dict:
    """One guild's raid milestones, at `now_at` Unix seconds. The readiness
    read alone: no roster or run read can fail this page."""
    ctx = replace(ctx, presence=lambda names: presence.of(ctx.read, names))
    readiness, states = now_read._readiness_reads(ctx, [name], now_at)
    payload, state = readiness.get(name), states[name]["state"]
    raid = _raid(payload) if payload else None
    unknowns = []
    if state == _envelope.FAILED:
        unknowns.append("raid")
    if raid is not None:
        unknowns += [
            "raid.gates.%s" % g["key"]
            for g in raid["gates"]
            if g["state"] == "not_measured"
        ]
        if raid["placed"] is None:
            unknowns.append("raid.placed")
        if raid["projected_60"] is None:
            unknowns.append("raid.projected_60")
        if not (raid["attempts"] or {}).get("measured"):
            unknowns.append("raid.attempts")
    data = {"guild": name, "readiness_state": state, "raid": raid}
    sources = {"readiness": now_read._readiness_source(states, now_at)}
    return _envelope.envelope(now_at, sources, unknowns, data)


def _guild_or_404(query: dict, ctx):
    asked = (query.get("id") or [""])[0]
    name = _scope.guild(ctx, asked) if len(asked) <= ID_MAX else None
    return name, (None if name else (404, _scope.no_such_guild(ctx)))


def guilds(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/guilds - the guild comparison in one read: summaries, raid milestones and server verdicts."""
    return 200, shared_build(
        ctx,
        "/api/v3/guilds",
        lambda shared: build_guilds(shared, int(time.time())),
        ttl=TTL_SECONDS,
        stale=STALE_SECONDS,
    )


def overview(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/guilds/{id} - one guild in one read: its summary, families, classes and runs."""
    name, refusal = _guild_or_404(query, ctx)
    if refusal:
        return refusal
    return 200, shared_build(
        ctx,
        "/api/v3/guilds/%s" % name,
        lambda shared: build_overview(shared, name, int(time.time())),
        ttl=TTL_SECONDS,
        stale=STALE_SECONDS,
    )


def raid(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/guild-raid/{id} - one guild's raid milestones, ranked blockers and attempts."""
    name, refusal = _guild_or_404(query, ctx)
    if refusal:
        return refusal
    return 200, shared_build(
        ctx,
        "/api/v3/guild-raid/%s" % name,
        lambda shared: build_raid(shared, name, int(time.time())),
        ttl=TTL_SECONDS,
        stale=STALE_SECONDS,
    )


ROUTES = {
    "/api/v3/guilds": guilds,
    "/api/v3/guilds/{id}": overview,
    "/api/v3/guild-raid/{id}": raid,
}
