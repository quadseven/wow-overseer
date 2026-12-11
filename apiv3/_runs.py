"""Guild runs for /api/v3, compact, with the run's own verdict.

The runs are guildrun's: active_runs for the groups out now and a bounded
recent read for the ones that came back. What this module adds is the
contradiction the v2 run page already refuses to draw over (apiv2/run.py):
`bosses_done` is the module's count, and a boss kill row names a boss. A
count and the named kills disagreeing either way is unverified, said as its
own field rather than drawn as bosses alive or bosses down, and a cleared
run is green only when the two agree.

The named kills are ONE read for every run on the page, narrowed to the
parties, the maps and the window the runs span, then matched to each run the
way apiv2/run.py matches its one run: a party member, the run's map
(dungeonpath.PORTAL_MAPS) and the run's own window. A run whose door has no
known map, whose party is empty, or whose kill table this realm does not
have names no bosses at all: named_bosses, last_boss_at and unverified are
null, never a zero that reads as "no boss fell".

Times are Unix seconds. A run view carries the database's naive timestamps,
read as UTC (THE CLOCK, realmread.py), and the kill rows are read on the
same clock, so a window and a threshold never compare two zones. A run's
start is when it was formed (created_at), the clock guildrun's own lost
bounds count from; seconds_inside is the module's snapshot from its last
poll, so no verdict ages a run by it. No named boss yet ages from the
forming time at the same lines a stale last boss does, and a run still out
past guildrun's lost bound needs attention even when its kills were never
measured. A queue has no shorter line in the repo to borrow, so a queued
run is judged by the lost bound alone.
"""

from __future__ import annotations

import datetime

import dungeonpath
import guildrun

# The newest runs read to find the ones that came back, and how many of those
# a page is handed. The read is wider than the answer because the groups out
# now sit in it too.
RECENT_READ = 60
RECENT_SHOWN = 12
# A group inside with no named boss for this long is slow, and for this long
# it needs the operator. Strictly over, both: at the line is not past it.
WARN_AFTER_SECONDS = 25 * 60
BAD_AFTER_SECONDS = 40 * 60
# The batched kill read's ceiling. A read that reaches it was cut, and a cut
# read names no bosses rather than naming some of them.
KILLS_LIMIT = 5000

# Boss kills for every run on the page: overseer_event rows of kind
# 'boss_kill' (subject_id the boss's creature entry, character_name who
# landed the killing blow), narrowed to the parties, the maps and the span.
# {names} and {maps} are runs of placeholders; every value is bound.
_KILLS_SQL = (
    "SELECT character_name AS member, subject_id AS entry, "
    "subject_name AS name, map, last_seen AS at FROM overseer_event "
    "WHERE character_name IN ({names}) AND map IN ({maps}) "
    "AND kind = 'boss_kill' AND last_seen >= %s AND last_seen <= %s "
    "ORDER BY last_seen LIMIT %s"
)


def _at(value) -> int | None:
    """A naive database timestamp as Unix seconds in UTC, or None."""
    if isinstance(value, datetime.datetime):
        when = value.replace(tzinfo=None)
    else:
        text = str(value or "").strip()
        if not text:
            return None
        try:
            when = datetime.datetime.fromisoformat(text.replace(" ", "T"))
        except ValueError:
            return None
        when = when.replace(tzinfo=None)
    return int(when.replace(tzinfo=datetime.timezone.utc).timestamp())


def _stamp(at: int) -> str:
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def _map_id(view: dict) -> int | None:
    return dungeonpath.PORTAL_MAPS.get(str(view.get("keyword") or "").lower())


def _window(view: dict, now_at: int) -> tuple[int | None, int]:
    """(started, ended or now) for one run."""
    return _at(view.get("created_at")), _at(view.get("ended_at")) or now_at


def _window_known(view: dict, now_at: int) -> bool:
    """A start, and for a run that came back an end at or after it.

    An ended run with no end time has no window: running it to now would
    absorb kills that fell after the run came back.
    """
    start = _window(view, now_at)[0]
    if start is None:
        return False
    if view.get("run_state") in (guildrun.QUEUED, guildrun.INSIDE):
        return True
    ended = _at(view.get("ended_at"))
    return ended is not None and ended >= start


def _matchable(views: list, now_at: int) -> list:
    """The runs a kill row could name a boss for: a party, a map, a window."""
    return [
        view
        for view in views
        if view.get("members")
        and _map_id(view) is not None
        and _window_known(view, now_at)
    ]


def _kill_rows(reader, views: list, now_at: int) -> list | None:
    """Every named kill the runs could hold, or None when not measured.

    None when there is nothing to match, when this realm has no event table
    (the reader's empty answer, named in its unavailable list) and when the
    read reached its ceiling and was cut.
    """
    wanted = _matchable(views, now_at)
    if not wanted:
        return None
    names = sorted({m["name"] for view in wanted for m in view["members"]})
    maps = sorted({_map_id(view) for view in wanted})
    windows = [_window(view, now_at) for view in wanted]
    before = len(reader.unavailable())
    rows = reader.rows(
        _KILLS_SQL.format(  # noqa: S608 - placeholders only
            names=", ".join(["%s"] * len(names)),
            maps=", ".join(["%s"] * len(maps)),
        ),
        (
            *names,
            *maps,
            _stamp(min(start for start, _end in windows)),
            _stamp(max(end for _start, end in windows)),
            KILLS_LIMIT,
        ),
        what="overseer_event",
    )
    if len(reader.unavailable()) > before or len(rows) >= KILLS_LIMIT:
        return None
    return rows


def _matched(view: dict, rows: list | None, now_at: int) -> list | None:
    """The named kills this run's rows hold, one per boss, or None.

    None is not measured: no kill read, or a run no kill row could name a
    boss for. A measured run with no named kill is an empty list.
    """
    if rows is None or not _matchable([view], now_at):
        return None
    party = {m["name"] for m in view["members"]}
    start, end = _window(view, now_at)
    mine = {}
    for row in rows:
        when = _at(row.get("at"))
        entry = int(row.get("entry") or 0)
        # A row naming no creature names no boss, and its time is no boss's
        # time either: counted for one and not the other, it read as progress.
        if (
            entry
            and row.get("member") in party
            and int(row.get("map") or 0) == _map_id(view)
            and when is not None
            and start <= when <= end
            and (entry not in mine or when > mine[entry]["at"])
        ):
            mine[entry] = {
                "entry": entry,
                "name": str(row.get("name") or ""),
                "by": str(row.get("member") or ""),
                "at": when,
            }
    return sorted(mine.values(), key=lambda row: (row["at"], row["entry"]))


def _named(view: dict, rows: list | None, now_at: int) -> tuple[int | None, int | None]:
    """(bosses a kill row names, when the last one fell), or (None, None)."""
    mine = _matched(view, rows, now_at)
    if mine is None:
        return None, None
    return len(mine), max((row["at"] for row in mine), default=None)


def _inside_verdict(named, last_boss_at, unverified, started, now_at: int) -> dict:
    """A group inside: how long since a boss was named, then the count.

    No boss named yet counts from when the run was formed, but only when the
    kills were measured: time inside alone is no stall, since a real run
    lasts hours. Past guildrun's lost bound it is one either way.
    """
    if started is not None and now_at - started > guildrun.INSIDE_LOST_MINUTES * 60:
        return {
            "tone": "bad",
            "label": "Still inside over %d minutes after it was formed"
            % guildrun.INSIDE_LOST_MINUTES,
        }
    since = last_boss_at
    if since is None and named is not None:
        since = started
    if since is not None and now_at - since > BAD_AFTER_SECONDS:
        return {"tone": "bad", "label": "No named boss for over 40 minutes"}
    if since is not None and now_at - since > WARN_AFTER_SECONDS:
        return {"tone": "warn", "label": "No named boss for over 25 minutes"}
    if unverified:
        return {"tone": "warn", "label": "Boss count not verified by named kills"}
    if named is None:
        return {"tone": "unknown", "label": "Boss kills not measured"}
    if last_boss_at is not None:
        return {"tone": "ok", "label": "Progressing"}
    return {"tone": "unknown", "label": "No named boss yet"}


def _verdict(view: dict, named, last_boss_at, unverified, started, now_at: int) -> dict:
    state = view.get("run_state") or ""
    if state == guildrun.INSIDE:
        return _inside_verdict(named, last_boss_at, unverified, started, now_at)
    if state == guildrun.QUEUED:
        if started is not None and now_at - started > guildrun.LOST_AFTER_MINUTES * 60:
            return {
                "tone": "bad",
                "label": "Queued over %d minutes since it was formed"
                % guildrun.LOST_AFTER_MINUTES,
            }
        return {"tone": "neutral", "label": "Queued"}
    if state == guildrun.CLEARED:
        # Cleared is the module's word; green needs the named kills to agree.
        if unverified:
            return {
                "tone": "warn",
                "label": "Cleared, boss count not verified by named kills",
            }
        if named is None:
            return {"tone": "unknown", "label": "Cleared, boss kills not measured"}
        return {"tone": "ok", "label": "Cleared"}
    return {"tone": "neutral", "label": (state or "ended").capitalize()}


def compact(view: dict, rows: list | None, now_at: int) -> dict:
    """One run as a page draws it: no story, no lines, no guess."""
    named, last_boss_at = _named(view, rows, now_at)
    done = int(view.get("bosses_done") or 0)
    total = int(view.get("bosses_total") or 0)
    state = view.get("run_state") or ""
    # Either direction disagrees, and a cleared run with no named kill at all
    # is one the rows do not account for whatever its count says (apiv2/run.py).
    unverified = (
        None
        if named is None
        else done != named or (state == guildrun.CLEARED and not named)
    )
    started, _end = _window(view, now_at)
    return {
        "id": view.get("id"),
        "guild": view.get("guild") or "",
        "place": view.get("place") or "",
        "keyword": view.get("keyword") or "",
        "band": view.get("band") or "",
        "state": state,
        "live": state in (guildrun.QUEUED, guildrun.INSIDE),
        "party": [
            {
                "name": m.get("name") or "",
                "seat": m.get("seat") or "",
                "class": m.get("class") or "",
                "level": m.get("level"),
            }
            for m in view.get("members") or ()
        ],
        "bosses_done": done,
        # A total the module never counted is not measured, never zero.
        "bosses_total": total or None,
        "named_bosses": named,
        "last_boss_at": last_boss_at,
        "unverified": unverified,
        "deaths": int(view.get("deaths") or 0),
        "seconds_inside": int(view.get("seconds_inside") or 0),
        "started_at": started,
        "ended_at": _at(view.get("ended_at")),
        "verdict": _verdict(view, named, last_boss_at, unverified, started, now_at),
    }


def fetch(reader, now_at: int) -> tuple[list, list]:
    """(the groups out now, the ones that came back last), compact.

    One active read, one bounded recent read and one batched kill read for
    both lists together.
    """
    before = len(reader.unavailable())
    live = guildrun.active_runs(reader)
    out = {view.get("id") for view in live}
    back = [
        guildrun.run_view(row)
        for row in guildrun.recent(reader, None, RECENT_READ)
        if str(row.get("state") or "") == guildrun.ENDED and row.get("id") not in out
    ][:RECENT_SHOWN]
    if len(reader.unavailable()) > before:
        # The guarded reader answered a run read with an empty list because
        # this realm's schema lacks the table or a column both statements
        # need. That is a failed source, never no runs out. The kill read
        # below is judged apart: its absence leaves bosses unmeasured.
        raise OSError("the run table is unavailable on this realm")
    rows = _kill_rows(reader, live + back, now_at)
    return (
        [compact(view, rows, now_at) for view in live],
        [compact(view, rows, now_at) for view in back],
    )


def compact_all(reader, views: list, now_at: int) -> list:
    """Every view compact, with one batched kill read for the lot."""
    rows = _kill_rows(reader, views, now_at)
    return [compact(view, rows, now_at) for view in views]


def one(reader, view: dict, now_at: int) -> tuple[dict, list | None]:
    """(one run compact, its named kills or None), from one kill read.

    The named kills are only what kill rows name. They are never a boss
    list with the rest drawn alive: a count they do not account for stays
    unverified on the run itself.
    """
    rows = _kill_rows(reader, [view], now_at)
    return compact(view, rows, now_at), _matched(view, rows, now_at)


def unknowns(prefix: str, runs: list) -> list:
    """The run fields that are null because nothing measured them."""
    named = []
    for run in runs:
        fields = ["bosses_total", "named_bosses", "unverified", "started_at"]
        if run["named_bosses"] is None:
            fields.append("last_boss_at")
        if not run["live"]:
            fields.append("ended_at")
        for field in fields:
            if run[field] is None:
                named.append("%s.%s.%s" % (prefix, run["id"], field))
    return named
