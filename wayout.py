"""Who died a moment ago on ground shut to it and still stands there (#3844).

WHY THIS EXISTS. Two lone, jobless deaths in an open zone within a day shut it
for a level 60 member (deathloop.idle_shut_zones, #4341), and the server's own
wandering stops choosing it. What took the member OUT of it was a rung of its
guild's pass, behind every errand. So the next death came sooner than the next
pass, or the pass sent the member on foot to a vendor or a mailbox through the
same ground, and hardly anybody was asked out between two deaths in one zone.

So a look of its own, once a minute, asks one question: who died alone and
jobless in the last hour in the zone it stands in now? The step itself is
guildjobs.way_out. This module holds the read, its rows and the live fields.

BOUNDED. One read, one step out a member, never two inside guildjobs'
WAY_OUT_GAP_MINUTES, and nobody a walk, a run or a raid already holds (the
bridge's busy register). `WAY_OUT=off` in the bridge's environment stops it.

PURE: rows in, candidates out. No MySQL, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import deathloop
import levelroute

# How often the bridge looks.
LOOK_SECONDS = 60.0
# A death this fresh in the zone the member stands in.
FRESH_SECONDS = 3600
# A snapshot older than this says nothing about where the member stands.
SNAPSHOT_SECONDS = 120

# Every join is on a guid. The name is still given the death table's collation, as
# every statement over both groups of the overseer's tables names one
# (tests/test_collation_split.py).
SQL = (
    "SELECT c.name COLLATE utf8mb4_unicode_ci AS name, d.zone AS death_zone, COUNT(*) AS deaths, "
    "MIN(TIMESTAMPDIFF(SECOND, d.created_at, NOW())) AS newest, "
    "s.map_id, s.zone_id, s.pos_x, s.pos_y, s.pos_z, s.health, s.in_combat, "
    "s.group_leader, "
    "EXISTS (SELECT 1 FROM corpse k WHERE k.guid = c.guid) AS has_corpse, "
    "hb.mapId AS home_map, hb.zoneId AS home_zone, "
    "hb.posX AS home_x, hb.posY AS home_y "
    "FROM (SELECT DISTINCT character_guid AS guid FROM overseer_death "
    "WHERE created_at > NOW() - INTERVAL %s SECOND AND level >= %s "
    "AND grouped = 0 AND job = '' AND travel_target = '' AND map IN (0, 1)) w "
    "JOIN characters c ON c.guid = w.guid "
    "JOIN overseer_snapshot s ON s.guid = w.guid "
    "AND s.updated_at > NOW() - INTERVAL %s SECOND "
    "JOIN overseer_death d ON d.character_guid = w.guid "
    "AND d.created_at > NOW() - INTERVAL %s SECOND "
    "AND d.level >= %s AND d.grouped = 0 AND d.job = '' "
    "AND d.travel_target = '' AND d.map IN (0, 1) "
    "LEFT JOIN character_homebind hb ON hb.guid = c.guid "
    "GROUP BY c.guid, d.zone"
)
ARGS = (
    FRESH_SECONDS,
    levelroute.LEVEL_CAP,
    SNAPSHOT_SECONDS,
    deathloop.AVOID_SECONDS,
    levelroute.LEVEL_CAP,
)


@dataclass(frozen=True)
class Seen:
    """One member the read named: its live row, and zone -> its deaths there."""

    name: str
    row: dict
    deaths: dict = field(default_factory=dict)


def enabled(env) -> bool:
    return str(env.get("WAY_OUT", "on")).strip().lower() != "off"


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def candidates(rows) -> dict:
    """name -> Seen for each member that died in the last hour in the zone it
    stands in now. One row a member and zone, as SQL groups them."""
    deaths: dict = {}
    here: dict = {}
    for r in rows or ():
        name, zone = str(r.get("name") or ""), _int(r.get("death_zone"))
        if not name or zone <= 0:
            continue
        deaths.setdefault(name, {})[zone] = _int(r.get("deaths"))
        fresh = r.get("newest") is not None and _int(r["newest"]) <= FRESH_SECONDS
        if fresh and zone == _int(r.get("zone_id")):
            here[name] = r
    return {n: Seen(n, r, deaths[n]) for n, r in sorted(here.items())}


def _opt(row, key, cast):
    value = row.get(key)
    return None if value is None else cast(value)


def refreshed(member, seen, *, alive: bool):
    """The member its guild's pass left, minutes old, with what the look read."""
    r = seen.row
    return replace(
        member,
        online=True,
        alive=alive,
        in_combat=bool(_int(r.get("in_combat"))),
        grouped=bool(_int(r.get("group_leader"))),
        map_id=_opt(r, "map_id", int),
        zone_id=_opt(r, "zone_id", int),
        x=_opt(r, "pos_x", float),
        y=_opt(r, "pos_y", float),
        z=_opt(r, "pos_z", float),
        home_map=_opt(r, "home_map", int),
        home_zone=_opt(r, "home_zone", int),
        home_x=_opt(r, "home_x", float),
        home_y=_opt(r, "home_y", float),
    )
