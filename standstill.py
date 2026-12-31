"""How long each guild member has stood on one spot.

WHY THIS EXISTS. Measured on the dev realm on 2026-10-10: Highlights, a level 7
Blood Elf of Bonkers, stood at one point in Eversong Woods for 10.8 hours
played at her level. Her own AI chose a grind spot or an innkeeper every few
minutes and gave each up, "stuck when moving far", 119 times in 3.2 hours, from
that same point. The guild jobs pass wrote her nothing: she had no job left, no
outgrown zone and no class quest, and the pass keeps no position history, so a
member that cannot move looked exactly like one that does not need to. Diggo,
Dug and Totta of Cave stood the same way for hours to days.

WHAT IS KEPT. Per member, the spot it was first read at (map, x, y), its level
there, and when. Each pass a member read within STILL_YARDS of that spot, on the
same map and at the same level, keeps it; any other reading starts it again.
Nothing in the realm keeps a position history (overseer_snapshot holds one row
per character), so this lives in the bridge's memory like situation.Tracker,
and a restart starts every clock again: a stand is then counted from the first
pass after it, which only delays the hearth.

WHAT IT IS FOR. guildjobs.stood_still_step: a member that has stood
STILL_MINUTES with nothing asked of it hearths home, the way a player gets a
stuck character moving.

PURE: members and a clock in, anchors and minutes out.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import classic
import guildrun
import situation

# Less than this from where it was first read is the same spot: a bot shuffling
# where it stands, never a walk (situation.STILL_YARDS).
STILL_YARDS = situation.STILL_YARDS

# Standing this long with nothing asked of it is stuck, not resting. A rest, a
# revive hold, a cast or a wait for a boat lasts minutes; the guild jobs pass
# reads every member about every fifteen, so an hour is four readings or more.
STILL_MINUTES = 60

# A raid seat below the cap that levels first (guildjobs.levelling_first) is
# given no step while it waits for its dungeon group, so it stands by design;
# the hearth for it comes after this long.
SEAT_STILL_MINUTES = 3 * STILL_MINUTES

# A member no pass has read for this long is dropped: two guilds' passes share
# the anchors, and each reads only its own members.
FORGET_SECONDS = 3 * 3600.0
# Dedicated kind in overseer_bridge_memo for persisted guild standstill anchors.
MEMO_KIND = "standstill"


@dataclass(frozen=True)
class Anchor:
    """Where a member was first read standing, at what level, since when, and
    when a pass last read it there (seconds on the caller's clock)."""

    map_id: int
    x: float
    y: float
    level: int
    since: float
    seen: float


def _standing(m) -> bool:
    return bool(
        m.online
        and getattr(m, "alive", True)
        and m.map_id is not None
        and m.x is not None
        and m.y is not None
    )


def track(anchors, members, now) -> dict:
    """name -> Anchor after one pass's reading of `members` at `now`.

    A member read on its anchor's map, at its level and within STILL_YARDS of
    it keeps the anchor; one read anywhere else gets a new one from now. A
    member offline, dead or unread has none. Members not in this reading keep
    theirs until FORGET_SECONDS after they were last read."""
    now = float(now)
    out = {
        name: a
        for name, a in (anchors or {}).items()
        if now - float(a.seen) <= FORGET_SECONDS
    }
    for m in members or ():
        name = str(m.name)
        if not _standing(m):
            out.pop(name, None)
            continue
        here = (int(m.map_id), float(m.x), float(m.y), int(m.level))
        old = out.get(name)
        if old is not None and _same_spot(old, here):
            out[name] = Anchor(old.map_id, old.x, old.y, old.level, old.since, now)
        else:
            out[name] = Anchor(*here, since=now, seen=now)
    return out


def walking(anchors, members) -> frozenset:
    """Names read away from the spot an earlier pass anchored them at (#2401).

    A member whose last reading is more than STILL_YARDS from its anchor, on
    the same map, was on the move between the two passes; the module refuses a
    cast while a character walks ("character is moving"). A member with no
    anchor, or on another map, is not named: there is nothing to compare. Call
    it before `track`, which moves the anchors to this reading."""
    out = set()
    for m in members or ():
        old = (anchors or {}).get(str(m.name))
        if old is None or not _standing(m) or int(m.map_id) != int(old.map_id):
            continue
        if math.hypot(old.x - float(m.x), old.y - float(m.y)) >= STILL_YARDS:
            out.add(str(m.name))
    return frozenset(out)


# Faster than any mount on the ground (14 yards a second) and slower than any
# flight path (about 30); a port covers more than the upper bound.
FLIGHT_SPEED = 20.0
PORT_SPEED = 80.0


def flying(before, after, over: float = FLIGHT_SPEED) -> set:
    """Names that moved at a flight's speed (faster than `over`) between two
    readings, each name -> (map, x, y, seconds on the realm's clock). A name in one reading only, on
    another map, or with no time between the two is not named."""
    out = set()
    for name, (map_id, x, y, at) in (after or {}).items():
        old = (before or {}).get(name)
        if old is None or old[0] != map_id or at <= old[3]:
            continue
        speed = math.hypot(x - old[1], y - old[2]) / (at - old[3])
        if over < speed < PORT_SPEED:
            out.add(name)
    return out


def _same_spot(anchor: Anchor, here) -> bool:
    map_id, x, y, level = here
    return (
        anchor.map_id == map_id
        and anchor.level == level
        and math.hypot(anchor.x - x, anchor.y - y) < STILL_YARDS
    )


def minutes(anchors, name, now) -> int:
    """Whole minutes `name` has stood on its anchor, 0 when it has none."""
    anchor = (anchors or {}).get(str(name))
    if anchor is None:
        return 0
    return max(0, int((float(now) - float(anchor.since)) // 60))


def all_minutes(anchors, now) -> dict:
    """name -> minutes stood, for every anchored member."""
    return {name: minutes(anchors, name, now) for name in anchors or {}}


def _field(m, name, default=None):
    """Read `name` from a guildjobs.Member (attribute) or a roster dict (key)."""
    val = getattr(m, name, None)
    if val is None and hasattr(m, "get"):
        val = m.get(name, default)
    return val


def classify(m, classes) -> str:
    """Why a stood-still member is not moving: fighting in place, bag floor,
    class-quest hold, or no job offered.

    `m` is either a guildjobs.Member (with in_combat/free_slots/quest_log
    attributes) or a roster dict (with doing/waiting strings). `classes` is
    the classquest.Book: only quests in it are class quests, so a member is
    held by a class-quest hold only when its quest_log names one of them.
    The order matters: a member in combat is fighting in place even if its
    bags are also full; a member below the bag floor cannot be sent on a job;
    a member with class quests in its log is held by them; anything else is
    no job offered.
    """
    in_combat = _field(m, "in_combat")
    if in_combat is None:
        in_combat = _field(m, "doing", "") == "Fighting"
    if in_combat:
        return "fighting in place"
    free_slots = _field(m, "free_slots")
    if free_slots is not None and int(free_slots) < guildrun.BAG_ROOM_FREE_SLOTS:
        return "bag floor"
    if classes is not None:
        class_quest_ids = classes.quests
    else:
        class_quest_ids = {}
    quest_log = _field(m, "quest_log") or {}
    if any(qid in class_quest_ids for qid in quest_log):
        return "class-quest hold"
    doing = str(_field(m, "doing", ""))
    waiting = str(_field(m, "waiting", ""))
    if doing.startswith("Last class quest hold") or "class quest" in waiting.lower():
        return "class-quest hold"
    if "bag" in waiting.lower():
        return "bag floor"
    return "no job offered"


def memo_entries(
    anchors: dict | None,
    mono_now: float,
    wall_now: float,
    zones: dict | None = None,
    reasons: dict | None = None,
) -> dict:
    """Convert active anchors on a monotonic clock into wall-clock memo payloads.

    `reasons` name -> why the last guild jobs pass started nothing for the
    member (guildjobs.still_reasons), kept as `why` for the stuck list."""
    mono_now = float(mono_now)
    wall_now = float(wall_now)
    zones = zones or {}
    out = {}
    for name, anchor in (anchors or {}).items():
        since_wall = wall_now - max(0.0, mono_now - float(anchor.since))
        seen_wall = wall_now - max(0.0, mono_now - float(anchor.seen))
        entry = {
            "map_id": int(anchor.map_id),
            "x": round(float(anchor.x), 2),
            "y": round(float(anchor.y), 2),
            "level": int(anchor.level),
            "since": int(since_wall),
            "seen": int(seen_wall),
        }
        zone_id = zones.get(str(name))
        if zone_id is not None:
            entry["zone_id"] = int(zone_id)
        why = str((reasons or {}).get(str(name)) or "")
        if why:
            entry["why"] = why
        out[str(name)] = entry
    return out


def memo_drops(previous_names, active_names, pass_names) -> list[str]:
    """Sorted member names that should be pruned from standstill memos."""
    active = {str(n) for n in (active_names or ())}
    candidates = {str(n) for n in (previous_names or ())} | {
        str(n) for n in (pass_names or ())
    }
    return sorted(n for n in candidates - active if n)


def restore_memos(
    memos: dict | None,
    mono_now: float,
    wall_now: float,
) -> dict:
    """Convert persisted wall-clock standstill memos back into monotonic Anchors.

    Accepts `_memo_read(MEMO_KIND)` rows (`name -> (payload, since)`) or plain
    `name -> payload` dicts. Invalid or stale (older than FORGET_SECONDS)
    entries are ignored.
    """
    mono_now = float(mono_now)
    wall_now = float(wall_now)
    out = {}
    for name, raw in (memos or {}).items():
        if isinstance(raw, tuple) and len(raw) == 2:
            payload, fallback_since = raw
        elif isinstance(raw, dict):
            payload, fallback_since = raw, None
        else:
            continue
        if not isinstance(payload, dict):
            continue
        try:
            map_id = int(payload["map_id"])
            x = float(payload["x"])
            y = float(payload["y"])
            level = int(payload["level"])
            since_raw = payload.get("since", fallback_since)
            if since_raw is None:
                continue
            since_wall = float(since_raw)
            seen_wall = float(payload.get("seen", since_wall))
        except (KeyError, TypeError, ValueError):
            continue
        if not (
            math.isfinite(x)
            and math.isfinite(y)
            and math.isfinite(since_wall)
            and math.isfinite(seen_wall)
        ):
            continue
        seen_age = max(0.0, wall_now - seen_wall)
        if seen_age > FORGET_SECONDS:
            continue
        since_age = max(seen_age, wall_now - since_wall)
        out[str(name)] = Anchor(
            map_id=map_id,
            x=x,
            y=y,
            level=level,
            since=mono_now - since_age,
            seen=mono_now - seen_age,
        )
    return out


# -- the starting lands' random bots (#2614) ----------------------------------
#
# WHY. Random bots on map 530 stand still far more often than bots elsewhere,
# and low-level blood elves are left standing in The North Sea. The realm limits
# playerbots' random teleports to maps 0 and 1, and the module at the pin drops
# every teleport location on another map, so a bot on map 530 is never sent
# anywhere. The guild jobs pass hearths a guild member that has stood still
# (guildjobs.stood_still_step); nothing looked at a bot outside the managed
# guilds. This is the same answer for those bots: the bot's own hearthstone,
# used only when it lands in a starting land or on a classic continent, so no
# bot of any level is sent into Outland.

START_LAND_SOURCE = "start-land-hearth"
# The sea north of Eversong Woods, where stuck blood elves stand. A starting land
# since mod-overseer#1528 (classic.NORTH_SEA); kept named here for readers.
NORTH_SEA_ZONE = 3455
# A rest, a drink or a wait for a boat lasts minutes; a stuck bot stands for
# hours. Half the guild members' hour, because these bots have no other pass.
START_LAND_STILL_MINUTES = 30
# A stone that lands closer than this to where the bot stands moves nothing.
START_LAND_BIND_NEAR_YARDS = 50.0
# Rows written per pass at most, so a backlog drains over a few passes.
START_LAND_HEARTHS_PER_PASS = 25
START_LAND_CYCLE_SECONDS = 300.0


@dataclass(frozen=True)
class StartBot:
    """A random bot read on map 530, as `track` reads a member."""

    name: str
    level: int
    map_id: int
    zone_id: int
    x: float
    y: float
    alive: bool
    in_combat: bool
    online: bool = True


def in_start_waters(map_id, zone_id) -> bool:
    """A starting land, or The North Sea beside Eversong Woods."""
    if classic.is_starting_land(map_id, zone_id):
        return True
    return (
        int(map_id or 0) == classic.OUTLAND_MAP and int(zone_id or 0) == NORTH_SEA_ZONE
    )


def _start_bot(r) -> StartBot | None:
    if r.get("pos_x") is None or r.get("pos_y") is None:
        return None
    if not in_start_waters(r.get("map_id"), r.get("zone_id")):
        return None
    return StartBot(
        name=str(r["name"]),
        level=int(r.get("level") or 0),
        map_id=int(r["map_id"]),
        zone_id=int(r["zone_id"]),
        x=float(r["pos_x"]),
        y=float(r["pos_y"]),
        alive=int(r.get("health") or 0) > 0,
        in_combat=bool(int(r.get("in_combat") or 0)),
    )


def start_land_bots(rows, managed_guilds) -> list:
    """The bots in `rows` standing in the starting lands or The North Sea,
    outside the managed guilds (the guild jobs pass owns those)."""
    managed = set(managed_guilds or ())
    out = []
    for r in rows or ():
        if r.get("guild_name") and r.get("guild_name") in managed:
            continue
        b = _start_bot(r)
        if b is not None:
            out.append(b)
    return out


def start_land_due(anchors, bots, now) -> list:
    """The bots alive, out of combat, that have stood START_LAND_STILL_MINUTES."""
    return [
        b
        for b in bots or ()
        if b.alive
        and not b.in_combat
        and minutes(anchors, b.name, now) >= START_LAND_STILL_MINUTES
    ]


def start_land_why_not(bot, bind, bind_zone, hearthed, held) -> str:
    """Why `bot` is not hearthed, or "" when its stone may be used. `bind` is
    its situation.Point, `bind_zone` the zone the stone lands in."""
    if bot.name in hearthed:
        return "its hearthstone is still cooling"
    if bot.name in held:
        return "its last hearth was refused, backing off"
    if bind is None:
        return "no hearthstone point read"
    if classic.outside_at(bind.map, bind_zone):
        return "its stone lands outside the classic world"
    near = math.hypot(bind.x - bot.x, bind.y - bot.y) < START_LAND_BIND_NEAR_YARDS
    if bind.map == bot.map_id and near:
        return "its stone lands where it stands"
    return ""


def start_land_choose(due, binds, bind_zones, hearthed, held) -> tuple:
    """([names to hearth], [(name, why not)]) for the due bots, at most
    START_LAND_HEARTHS_PER_PASS hearthed."""
    sent, skipped = [], []
    for b in due or ():
        why = start_land_why_not(
            b, (binds or {}).get(b.name), (bind_zones or {}).get(b.name), hearthed, held
        )
        if not why and len(sent) >= START_LAND_HEARTHS_PER_PASS:
            why = "over this pass's cap, next pass"
        if why:
            skipped.append((b.name, why))
        else:
            sent.append(b.name)
    return sent, skipped


def start_land_summary(read, watching, sent, skipped) -> str:
    """One line per pass: bots read, bots due, who was hearthed, who was not."""
    line = "start-land hearth: read %d bot(s), %d stood still, hearthed %d" % (
        int(read),
        int(watching),
        len(sent),
    )
    if sent:
        line += " (%s)" % ", ".join(sent)
    if skipped:
        line += "; not: " + ", ".join("%s (%s)" % (n, why) for n, why in skipped)
    return line
