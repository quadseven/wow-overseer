"""A hunter that has learned Tame Beast tames its first pet, as a player does.

WHY THIS EXISTS. Measured on the dev realm on 2026-10-10: 0 of the two guilds'
14 hunters had a pet, and the hunters died 1,551 times in a day, 110.8 each,
three times a mage's 36.7; 1,192 of those deaths were to creatures at or below
the hunter's level. A hunter without a pet fights every mob alone.

WHAT A PLAYER DOES. Finishes the level 10 Taming the Beast chain at its own
trainer (classquest.py walks it there), which teaches Tame Beast (spell 1515,
taught by the chain's Tame Beast spell 1579). The rods of the chain only charm a
beast for 15 minutes; the hunter's own pet comes from casting Tame Beast at a
beast of its level or below, standing still for the 20 second channel. Then it
calls the pet, mends it, revives it after a death and keeps it fed: the bot's
own hunter strategy (mod-playerbots `call pet`, `mend pet`, `revive pet`).

WHAT THIS DOES. For a hunter that knows Tame Beast and has no pet (no
character_pet row), the nearest tameable beast (creature_template type 1, the
tameable type flag, a pet family, rank 0, not an exotic family) whose top level
is at or below the hunter's and at most LEVEL_BELOW under it, within reach of
the pass's walk (BEAST_YARDS, or FAR_BEAST_YARDS on a far walk): a walk to that
spawn, then `use-spell-on creature:<entry> spell:1515` (quadseven/mod-overseer,
the cast a client sends at its target). The core tames it or does not. A beast
this hunter was walked to lately is left for another (AVOID_MINUTES), so a beast
that died, wandered or could not be reached is not asked for again at once. A
walk refused for the hunter's own passing state (a fight, a flight, another
verb's hold: PASSING_WALK_REASONS) leaves the beast free, and a death on the
way leaves every beast near that spawn for DEATH_AVOID_MINUTES (avoided).

NOTHING IS GRANTED. No pet is created here: the core's TAME_CREATURE effect
makes it when the channel ends with the beast alive.

PURE MODULE: rows in, a choice out. No MySQL, no clock.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

HUNTER = 3
TAME_BEAST = 1515

# The step's action word, in the command log's source (guildjobs.source_for).
ACTION = "hunterpet"
# A tame row waits this long before the next is asked: the walk, the 20 second
# channel and a save of the new pet row fit well inside it.
COOLDOWN_MINUTES = 20
# A beast walked to lately is left for another this long.
AVOID_MINUTES = 90
# A WALK REFUSED FOR THE HUNTER'S OWN STATE SAYS NOTHING ABOUT THE BEAST
# (2026-12-07). Read on the dev realm: of a petless level 50 hunter's 19 tame
# walks from 2026-12-04 21:00 to 2026-12-07 13:43 UTC, 10 were refused "held by
# another verb", "on a flight path" or "a walk is already under way", and each
# left its beast avoided for AVOID_MINUTES and the step cooling, so the hunter
# was sent ever farther, across lethal ground, while the near beasts stood
# untried. These words (mod-overseer's SpawnWalkRefusal, matched exactly) leave
# the beast free; the step asks again on the short clock (guildjobs).
PASSING_WALK_REASONS = frozenset(
    {
        "character is in combat",
        "character is on a flight path",
        "character is logging out",
        "character is not in the world",
        "character is inside an instance or battleground",
        "a walk is already under way for this character",
        "character is held by another verb",
        "entered combat on the way to the spawn",
        "took a flight on the way to the spawn",
        "left the world on the way to the spawn",
        "the realm has as many far walks under way as it allows",
    }
)
# A DEATH ON THE WAY MARKS THE GROUND, NOT ONE SPAWN. The same hunter died on
# the way to beasts in Searing Gorge, then was sent to the next spawn of the
# same pack. After a death on the way, every beast within DEATH_YARDS of that
# spawn is left for DEATH_AVOID_MINUTES (classquest.DEATH_BACKOFF_MINUTES, the
# hold a class quest spawn gets after deaths on the way).
DEATH_REASON = "died on the way to the spawn"
DEATH_YARDS = 400.0
DEATH_AVOID_MINUTES = 360
# At most this many tame steps per guild per pass.
STEPS_PER_GUILD = 4
# How far a hunter is sent for a beast on a walk the module takes without a
# far cap (its errand walks reach 1,000 yards).
BEAST_YARDS = 800.0
# How far a hunter is sent for a beast on a far walk, when the pass carries the
# far cap: the next zone over. The level walk does not keep a hunter where
# beasts of its level live. Read on the dev realm from 2026-10-18 18:30 to
# 2026-10-19 20:19 UTC: Cowpoke (20) stood in Mulgore and Pokka (16) in
# Darnassus, and 104 and 97 passes found "0 tameable beast spawn(s)" within
# 800 yards, so neither was sent to a beast. The bridge reads this far; the
# nearest beast still wins.
FAR_BEAST_YARDS = 5000.0
# A beast at most this many levels under the hunter: a pet levels with its
# master from where it is tamed, and a much lower one dies in the next fight.
LEVEL_BELOW = 4
# creature_template.type 1 is a beast; type_flags 1 is CREATURE_TYPE_FLAG_TAMEABLE.
BEAST_TYPE = 1
TAMEABLE_FLAG = 1
# The exotic families (Beast Mastery's 51-point talent): chimaera, devilsaur,
# silithid, worm, rhino, core hound, spirit beast. Tame Beast refuses them.
EXOTIC_FAMILIES = frozenset({38, 39, 41, 42, 43, 45, 46})

# The tameable beasts around one hunter, nearest first (BEAST_TYPE and
# TAMEABLE_FLAG written out, so the query is one literal). The %s are, in order:
# x, y, map, the hunter's level (top), the lowest level, x, the box, y, the box,
# and the radius.
BEASTS_SQL = (
    "SELECT c.guid AS guid, c.id AS entry, c.map AS map_id, c.position_x AS x, "
    "c.position_y AS y, ct.name AS name, ct.maxlevel AS level, ct.family AS family, "
    "SQRT(POW(c.position_x - %s, 2) + POW(c.position_y - %s, 2)) AS yards "
    "FROM acore_world.creature c "
    "JOIN acore_world.creature_template ct ON ct.entry = c.id "
    "WHERE c.map = %s AND ct.type = 1 "
    "AND (ct.type_flags & 1) <> 0 AND ct.family > 0 "
    "AND ct.`rank` = 0 AND ct.maxlevel <= %s AND ct.maxlevel >= %s "
    "AND ABS(c.position_x - %s) <= %s AND ABS(c.position_y - %s) <= %s "
    "HAVING yards <= %s ORDER BY yards, guid LIMIT 60"
)

# The hunters (class HUNTER) that know Tame Beast (TAME_BEAST) and have no pet,
# by name. The %s is the names' placeholders, one per name, bound by the driver.
UNPETTED_SQL = (
    "SELECT c.name AS name FROM characters c "
    "JOIN character_spell s ON s.guid = c.guid AND s.spell = 1515 "
    "WHERE c.class = 3 AND c.name IN (%s) "
    "AND NOT EXISTS (SELECT 1 FROM character_pet p WHERE p.owner = c.guid)"
)


@dataclass(frozen=True)
class Beast:
    """A tameable beast spawn: the spawn id, the creature entry, where it is."""

    guid: int
    entry: int
    map_id: int
    x: float
    y: float
    name: str = ""
    level: int = 0
    family: int = 0


def wants_pet(m, unpetted) -> bool:
    """True for a hunter that knows Tame Beast and has no pet (`unpetted`, the
    names UNPETTED_SQL read), online, alive, out of combat and placed."""
    return (
        int(getattr(m, "class_id", 0) or 0) == HUNTER
        and m.name in (unpetted or ())
        and bool(m.online)
        and bool(getattr(m, "alive", True))
        and not m.in_combat
        and m.map_id is not None
        and m.x is not None
        and m.y is not None
    )


def lowest_level(level) -> int:
    """The lowest beast level a hunter of `level` tames."""
    return max(1, int(level) - LEVEL_BELOW)


def beasts_from_rows(rows) -> tuple:
    """Beast spawns from BEASTS_SQL rows, without the exotic families."""
    out = []
    for r in rows or ():
        family = int(r.get("family") or 0)
        if family <= 0 or family in EXOTIC_FAMILIES:
            continue
        out.append(
            Beast(
                guid=int(r["guid"]),
                entry=int(r["entry"]),
                map_id=int(r["map_id"]),
                x=float(r["x"]),
                y=float(r["y"]),
                name=str(r.get("name") or ""),
                level=int(r.get("level") or 0),
                family=family,
            )
        )
    return tuple(out)


def passing_walk(r) -> bool:
    """Whether a tame walk row failed for the hunter's own passing state
    (PASSING_WALK_REASONS), which says nothing about the beast or the way."""
    return (
        r.action == ACTION
        and r.walk
        and r.status in ("error", "unchanged")
        and (getattr(r, "refusal", "") or getattr(r, "reason", ""))
        in PASSING_WALK_REASONS
    )


def _died_on_way(r) -> bool:
    return (getattr(r, "refusal", "") or getattr(r, "reason", "")) == DEATH_REASON


def avoided(name, recent, beasts=()) -> frozenset:
    """The beast spawns this hunter is not sent to now: each it was walked to
    inside AVOID_MINUTES, unless the walk failed for a passing reason
    (passing_walk), and every beast in `beasts` within DEATH_YARDS of a spawn
    it died on the way to inside DEATH_AVOID_MINUTES."""
    rows = [
        r for r in recent or ()
        if r.name == name and r.action == ACTION and r.walk and r.spawn
    ]  # fmt: skip
    out = {
        int(r.spawn)
        for r in rows
        if int(r.age_minutes) < AVOID_MINUTES and not passing_walk(r)
    }
    dead = {
        int(r.spawn)
        for r in rows
        if _died_on_way(r) and int(r.age_minutes) < DEATH_AVOID_MINUTES
    }
    out |= dead
    marks = [b for b in beasts or () if b.guid in dead]
    for b in beasts or ():
        if any(
            b.map_id == d.map_id and math.hypot(b.x - d.x, b.y - d.y) <= DEATH_YARDS
            for d in marks
        ):
            out.add(b.guid)
    return frozenset(out)


def reach(cap) -> float:
    """How far a hunter is sent for a beast on a pass whose walk rows carry
    `cap`: BEAST_YARDS on a near walk, up to FAR_BEAST_YARDS on a far one."""
    return min(FAR_BEAST_YARDS, max(BEAST_YARDS, float(cap)))


def choose(m, beasts, avoid=frozenset(), yards=BEAST_YARDS):
    """The beast the hunter tames: on its map, within `yards` (reach), at or
    below its level and at most LEVEL_BELOW under it, not avoided, the nearest;
    the higher level first between two equally near. None when there is none."""
    if m.map_id is None or m.x is None or m.y is None:
        return None
    top, low = int(m.level), lowest_level(m.level)
    fits = [
        b
        for b in beasts or ()
        if b.map_id == int(m.map_id)
        and low <= b.level <= top
        and b.guid not in avoid
        and math.hypot(b.x - float(m.x), b.y - float(m.y)) <= float(yards)
    ]
    if not fits:
        return None
    return min(
        fits,
        key=lambda b: (
            round(math.hypot(b.x - float(m.x), b.y - float(m.y))),
            -b.level,
            b.guid,
        ),
    )


def command(beast) -> str:
    """The quest row that casts Tame Beast at the beast."""
    return "use-spell-on creature:%d spell:%d" % (int(beast.entry), TAME_BEAST)
