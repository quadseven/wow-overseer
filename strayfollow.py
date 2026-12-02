"""A GUILD MEMBER LED OFF BY A STRANGER'S BOT LEAVES THAT GROUP.

Random bots of the realm invite guild members they pass, and a member that
accepts follows that leader. Read on the dev realm in November 2026: 13 guild
members were followers in four groups led by random bots in no guild, some on
another continent from their leader, and the bridge holds every walk of a
grouped follower (followhold.py), so two of them wrote no row for days.

A member (not on the roster) whose leader is in none of the guilds and not on
the roster, and who has stood apart from that leader (another map, the leader
offline, or more than RANGE_YARDS away) for STRAY_MINUTES running, is sent
mod-overseer's `leave-group` (kind='guild'): the member alone leaves, as a
player's /leave does. Nothing is done to the leader or its group. A member
grouped with a guildmate or with the family is never asked.

A leave that does not take is not asked about forever. The module answers each
row (overseer_command.status and detail), and `cause` names from the newest
answer why the member is still grouped: the module refused it (a battleground
or dungeon finder group the core owns, or a leader it will not leave), it said
the leave was done and the member is grouped again, or it has not answered. A
finder or battleground refusal stops the asking after one row; any other cause
after MAX_TRIES rows in a day. `gave_up` logs one line a member with that cause.

STRAY_MINUTES is 30: a group that is really playing together is on one map and
within sight, and a dungeon run or a quest party never spends half an hour
with its members on different continents. Pure: the bridge reads the rows,
keeps the clock and writes the rows.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

STRAY_MINUTES = 30
RANGE_YARDS = 1000.0
COOLDOWN_MINUTES = 60
# A member asked this many times in a day and still grouped is not asked again
# that day: the leave does not take for it (a battleground or finder group, or
# a leader the module refuses), and another row would only be refused again.
MAX_TRIES = 3
# Words in the module's refusal that name a group the core owns: no later row
# gets the member out of it, so one refused row is enough.
FINDER_WORDS = ("battleground", "finder", "arena", "lfg")
REFUSED = frozenset({"error", "refused"})
TOOK = frozenset({"applied", "done", "completed"})
LEAVES_PER_PASS = 3

VERB = "leave-group"
SOURCE = "strayfollow"


@dataclass(frozen=True)
class Follower:
    """A guild member grouped as a follower, and its leader as read."""

    name: str
    guild: str
    map_id: int | None
    x: float | None
    y: float | None
    in_combat: bool
    leader: str
    leader_guild: str
    leader_roster: bool
    leader_online: bool
    leader_map: int | None
    leader_x: float | None
    leader_y: float | None


@dataclass(frozen=True)
class Row:
    name: str
    command: str
    source: str


def source_for(name) -> str:
    return "%s:%s" % (SOURCE, name)


def stranger(f: Follower, guilds) -> bool:
    """Whether the leader is in none of `guilds` and not on the roster."""
    return not f.leader_roster and (f.leader_guild or "") not in set(guilds)


def apart(f: Follower) -> str:
    """Why the member stands apart from its leader, "" when it does not."""
    if not f.leader_online or f.leader_map is None:
        return "the leader is offline"
    if f.map_id is None or int(f.map_id) != int(f.leader_map):
        return "the leader is on another map"
    if None in (f.x, f.y, f.leader_x, f.leader_y):
        return ""
    yards = math.hypot(float(f.x) - float(f.leader_x), float(f.y) - float(f.leader_y))
    if yards > RANGE_YARDS:
        return "the leader is %d yards away" % int(yards)
    return ""


def track(since: dict, followers, now: float) -> dict:
    """name -> when (seconds) the member was first read apart from its leader,
    for the members apart now; a member together again, or no longer grouped,
    is dropped."""
    out = {}
    for f in followers or ():
        if apart(f):
            out[f.name] = since.get(f.name, now)
    return out


def answers_from_rows(rows) -> dict:
    """name -> (status, detail) of its newest leave row; `rows` come newest
    first (target_name, status, detail)."""
    out = {}
    for r in rows or ():
        name = str(r.get("target_name") or "")
        if name and name not in out:
            out[name] = (str(r.get("status") or ""), str(r.get("detail") or ""))
    return out


def finder_refusal(answer) -> bool:
    """Whether the module refused the row for a group the core owns."""
    if not answer or answer[0] not in REFUSED:
        return False
    detail = (answer[1] or "").lower()
    return any(w in detail for w in FINDER_WORDS)


def cause(answer) -> str:
    """Why the member is still grouped, named from the module's answer to its
    newest leave row (status, detail), or None when none was read."""
    if not answer:
        return "the module's answer was not read"
    status, detail = answer
    if finder_refusal(answer):
        return "refused: a battleground or dungeon finder group (%s)" % detail
    if status in REFUSED:
        return "refused by the module: %s" % (detail or "no reason given")
    if status in TOOK:
        return "the module applied the leave but the member is still grouped"
    return "the module has not answered the last row (%s)" % (status or "no status")


def backed_off(name, tries: dict, answers: dict) -> bool:
    """Whether the member is asked no more today: MAX_TRIES rows, or one row
    the module refused for a finder or battleground group."""
    count = int(tries.get(name, 0))
    return count >= MAX_TRIES or (count >= 1 and finder_refusal(answers.get(name)))


def plan(
    followers,
    since: dict,
    now: float,
    recent: dict,
    guilds,
    tries: dict | None = None,
    answers: dict | None = None,
) -> tuple:
    """(rows, lines): a `leave-group` row and one log line for each stray
    member apart for STRAY_MINUTES, out of a fight and off its cooldown
    (`recent`: name -> minutes since its last leave row) and not backed off
    (`tries`: name -> leave rows in the last day; `answers`: name -> the
    module's answer to the newest), at most LEAVES_PER_PASS, longest apart
    first."""
    tries = tries or {}
    answers = answers or {}
    due = []
    for f in followers or ():
        why = apart(f)
        if not why or not stranger(f, guilds) or f.in_combat:
            continue
        first = since.get(f.name)
        if first is None or now - first < STRAY_MINUTES * 60.0:
            continue
        last = recent.get(f.name)
        if last is not None and int(last) < COOLDOWN_MINUTES:
            continue
        if backed_off(f.name, tries, answers):
            continue
        due.append((first, f, why))
    due.sort(key=lambda d: (d[0], d[1].name))
    rows, lines = [], []
    for first, f, why in due[:LEAVES_PER_PASS]:
        rows.append(Row(f.name, VERB, source_for(f.name)))
        lines.append(
            "%s leaves the group of %s, a bot in no guild of ours: %s for %d minutes"
            % (f.name, f.leader, why, int((now - first) // 60))
        )
    return tuple(rows), tuple(lines)


def gave_up(
    followers, since: dict, now: float, tries: dict, guilds, answers: dict | None = None
) -> tuple:
    """One log line for each member plan() has stopped asking (backed_off), a
    stray apart for STRAY_MINUTES, naming the cause from the module's answer,
    so the cause is read from the log and not guessed from a stream of rows."""
    answers = answers or {}
    lines = []
    for f in followers or ():
        why = apart(f)
        first = since.get(f.name)
        if not why or not stranger(f, guilds) or first is None:
            continue
        if now - first < STRAY_MINUTES * 60.0 or not backed_off(f.name, tries, answers):
            continue
        lines.append(
            "%s is still in the group of %s after %d leave-group rows today and is "
            "not asked again until the count falls: the leave did not take, %s (%s)"
            % (
                f.name,
                f.leader,
                int(tries.get(f.name, 0)),
                cause(answers.get(f.name)),
                why,
            )
        )
    return tuple(lines)


def _int(value):
    return None if value is None else int(value)


def _float(value):
    return None if value is None else float(value)


def followers_from_rows(rows) -> tuple:
    out = []
    for r in rows or ():
        out.append(
            Follower(
                name=str(r.get("name") or ""),
                guild=str(r.get("guild") or ""),
                map_id=_int(r.get("map_id")),
                x=_float(r.get("pos_x")),
                y=_float(r.get("pos_y")),
                in_combat=bool(int(r.get("in_combat") or 0)),
                leader=str(r.get("leader") or ""),
                leader_guild=str(r.get("leader_guild") or ""),
                leader_roster=bool(int(r.get("leader_roster") or 0)),
                leader_online=bool(int(r.get("leader_online") or 0)),
                leader_map=_int(r.get("leader_map")),
                leader_x=_float(r.get("leader_x")),
                leader_y=_float(r.get("leader_y")),
            )
        )
    return tuple(out)
