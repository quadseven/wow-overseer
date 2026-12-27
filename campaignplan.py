"""The next dungeon for a family whose campaign queue has run out.

WHY THIS EXISTS. The campaign queue (campaignqueue.py, #209) runs whatever the
operator ordered and then returns the family to questing. Nothing chose the
next dungeon by itself, so a family that finished "Ragefire Chasm 50" sat on
the quest job until somebody wrote another order. This module is that choice,
made the way a group of players makes it: a dungeon the weakest member can
survive, that the group has not already run to its fill, on the continent the
group is standing on, and not one the overseer withholds.

WHEN IT PLANS (`due`). Only when the family has nothing else to do: the queue
is empty, or its last entry has reached its count, or the planner's own entry
has been outgrown. An operator's order is never replaced, reordered or cut
short; a planned entry is appended after it.

WHAT IT MAY CHOOSE (`options`). Every door mod-overseer has a portal for is a
`Run` here, or an alternate door into a `Run`'s wing (`ALTERNATES`), and a test
holds that to jobs.PORTAL_KEYWORDS. A run is offered when:

  * council.door_refusal has nothing to say against it: a portal the module
    runs, not withheld, not in the other faction's capital, not more than
    council.NEAR_ENOUGH levels above the weakest member, and on the family's
    continent or across a crossing that can be made. The same rules an
    operator's queue order is held to (#204, #205, #207).
  * the weakest member has not outgrown it (`Run.ceiling`). At the level cap
    that holds for every door whose band stops under the cap, whatever its
    loot reads (#3282): a family of 60s runs the level 60 dungeons.
  * its door does not need a key nobody in the family holds (DOOR_KEYS): the
    Scarlet Armory and Cathedral wait for the Scarlet Key from the Library,
    Dire Maul West and North for the Crescent Key from the East wing.
  * the family's two latest runs there did not both stall, the later no
    further in than the earlier (`Facts.stalled`, dungeonstall.py): a third
    run would stall at the same wall.
  * it has not been run to its target count (`target`).
  * it is not a poor door (`Option.poor`) while a sound one is ready: one the
    family has never cleared, whose guild runs that went in cleared under
    POOR_CLEAR_RATE of at least POOR_CLEAR_RUNS in the last CLEAR_RECORD_DAYS
    (`Facts.door_record`). Measured 2026-11-01: Zul'Farrak cleared 2 of 11
    guild runs in a day, neither family had cleared it in 9 ended runs, and Uldaman
    earned about 6,300 xp a member-hour. With nothing sound ready a poor door
    is still offered, and a door that advances the raid stays: the record
    ages out, so the door is offered again once it improves. Jev is asked over
    the same options, so it cannot pick one either.

HOW MANY RUNS (`target`). Not a fixed fifty:

  * a levelling family runs a dungeon until the weakest member would outgrow
    it, estimated at RUNS_PER_LEVEL runs a level;
  * a family at the level cap farms each dungeon AT_CAP_RUNS runs a round, and
    starts another round once every dungeon it can reach has had one;
  * a dungeon that holds quests the family has not finished gets a quest pass
    of QUEST_PASS_RUNS more runs on top.

WHICH ONE (`heuristic`). A ready run before one the family would be carried
through, and a run the family has not died its way out of (`Option.troubled`:
never completed, with TROUBLE_WIPES wipes or TROUBLE_DEATHS deaths on its map
in DEATH_HOURS) before one it has. Then, for a levelling family, a run that
drops a planned fire resistance piece for one of its tanks (from
preraid.FIRE_FLOOR, Blackrock Depths' band: preraid.fire_plan, #759), because
the tanks reach the cap short of Molten Core's fire resistance otherwise;
then a run the family as a whole is not outgrowing (`Option.outgrowing`, the
mean level within OUTGROWING_LEVELS of the ceiling, because the xp falls away:
measured over the week to 2026-11-01, a family at 45 to 49 made about 2,100 xp
a member-hour in Razorfen Downs against about 6,300 in Uldaman; a run under way
keeps its count, and DRY_RUNS ends a door that stops teaching); then the run
they will outgrow soonest, because a group levelling through a band uses a dungeon before it
loses it; then the one with the least of its target done; then path order.

AT THE LEVEL CAP THE GEAR DECIDES, the way a raid guild gears for Molten
Core (#280). preraid.py reads every level 60 dungeon's loot tables against
what each member wears, and each Option carries what one run is worth:
`expected`, the item levels the family should gain per run (each upgrade's
drop chance times its item level gain, summed over the members), and
`progress`, the raid progression a run gives (the Molten Core attunement in
Blackrock Depths, the Upper Spire key in the Lower Spire). A capped family
runs, in order: a run that advances the attunement now; one that advances
the key; while a member must walk to Lothos Riftwaker and the family stands
off the Eastern Kingdoms, a Blackrock Mountain door, then another Eastern
Kingdoms door, and no door on its own continent is offered while one over
there is ready (`_toward_lothos`, #4092); a run in the family's band
before one whose bosses top out well under its weakest member
(BELOW_BAND, #2715), unless that run drops a planned fire resistance
piece; then the most expected item levels, halved
for a run across a continent crossing; the least of its target done; path
order. While a run in the band is only held back as stalled, a run below
the band is not offered in its place (#2715). A door whose band stops
under the cap is never offered at the cap (#3282). Each dungeon is still
run AT_CAP_RUNS times a round before the next round starts, so the family
works through the dungeons as it outgrows their loot rather than living in
one.

Jev is asked the same question over the same options, told the same facts
(jev_choices.dungeon_ask) and the history behind them: the bosses' levels,
the family's deaths and wipes there, what the loot council has handed out
from there. Its answer is carried out when it is confident enough, and the
queue entry then carries SOURCE_JEV; otherwise the heuristic's is, with
SOURCE.

AT MOST ONE PLANNED ENTRY, AND NEVER BEFORE THE OPERATOR'S (`due`). The
planner writes only when the family's queue is empty, or holds one entry
that has reached its count; an operator entry still waiting to start, or a
planned entry still running, stops it.

PURE MODULE: no MySQL, no Discord, no clock. Rows in, choices and sentences
out. The statements the bridge and the site read with are written here.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace

import council
import dungeonpath
import jobs

# The source a planned queue entry carries, so the queue's own rows say which
# entries the operator ordered and which this module chose: SOURCE_JEV when
# Jev's answer was carried out (alone, or agreeing with the heuristic),
# SOURCE when the heuristic's was because Jev was off, unsure or unanswered.
SOURCE = "overseer:planner"
SOURCE_JEV = "overseer:jev"
PLANNED_SOURCES = (SOURCE, SOURCE_JEV)
# A step-down entry queued AHEAD of a door the family keeps wiping in
# (dungeonpace.py, mod-overseer#767). Not a planned source: it is never the
# planner's to outgrow or append after.
SOURCE_STEPDOWN = "overseer:stepdown"


def source_for(by_jev: bool) -> str:
    """The queue source for a planned entry, by who chose it."""
    return SOURCE_JEV if by_jev else SOURCE


# THE HISTORY THAT COUNTS AGAINST A DUNGEON. A run never completed, with this
# many wipes on the ledger or this many of the family's deaths on its map in
# the last DEATH_HOURS, goes behind every run that is not. Two wipes is not
# bad luck; ten deaths is two whole parties.
TROUBLE_WIPES = 2
TROUBLE_DEATHS = 10
DEATH_HOURS = 168

# How far the bosses may stand from the weakest member's level before the fit
# is said as above or below them. Words for Jev and the page; the gate is
# council's floor and the Run's ceiling.
FIT_ABOVE = 3
FIT_BELOW = 6

# At the level cap a run whose bosses, as read, top out this far or more
# under the weakest member ranks behind every run in the family's band,
# however much its loot scores: an empty slot counts any drop as all gain,
# so raw expected gain alone pulls a capped family into the lowest dungeon
# that drops anything (#2715). A planned fire resistance piece excepts
# it: the tanks reach the cap short of the raid's fire floor without those
# pieces. A door whose band stops under the cap never gets this far at the
# cap (`_outgrown_run`, #3282).
BELOW_BAND = 5

# DOORS THAT NEED A KEY, and the run a player earns it in. mod-dungeon-clear
# opens a keyed door only for a party member who carries the key or picks the
# lock (quadseven/wow-overseer#785), so a run aimed at one before anybody
# holds the key stands at a door that will not move. Families (here) and guild
# runs (guildrun.opens_for) read this one table. Keyed by Run keyword: (item
# entry, the key, the run it comes from).
#
#   the Scarlet Key        Doan's Strongbox, in the Library, every time
#   the Crescent Key       Pusillin, in Dire Maul East, every time
#   the Shadowforge Key    the quest Dark Iron Legacy (3802): Fineous
#                          Darkvire's hammer laid at the Shrine of Thaurissan,
#                          in Blackrock Depths
#   the Key to the City    Magistrate Barthilas, on Stratholme's main gate side
#
# Each door's key stands between the finder's start and the wing's last boss:
# Herod's Door and the Chapel Door, Dire Maul West's Crescent doors (and the
# North wing's outer door, on a family's walk in), Blackrock Depths' Shadowforge
# gates and the Lyceum, Stratholme's Service Entrance Gate.
DOOR_KEYS = {
    "scarlet-armory": (7146, "the Scarlet Key", "scarlet-library"),
    "scarlet-cathedral": (7146, "the Scarlet Key", "scarlet-library"),
    "dire-maul-west-north": (18249, "the Crescent Key", "dire-maul-east-east"),
    "dire-maul-north": (18249, "the Crescent Key", "dire-maul-east-east"),
    "blackrock-depths": (11000, "the Shadowforge Key", "blackrock-depths"),
    "stratholme-undead": (12382, "the Key to the City", "stratholme-live"),
}
KEY_ITEMS = tuple(sorted({key for key, _name, _where in DOOR_KEYS.values()}))


def door_lock(keyword: str):
    """(item entry, the key, the run it comes from) that locks `keyword`'s run,
    or None when nothing does.

    A DOOR THAT IS ITS OWN KEY'S SOURCE IS NOT LOCKED (#1964). The Shadowforge
    Key comes from inside Blackrock Depths (Dark Iron Legacy), so a lock on
    that run would keep every family and guild run out of the one place the
    key is earned, and nobody would ever carry it. The keyless run is the run
    that earns it: it clears up to the Shadowforge gates. A key from another
    wing (the Scarlet Key, the Crescent Key, the Key to the City) still locks.
    """
    need = DOOR_KEYS.get(keyword)
    if need is None or need[2] == keyword:
        return None
    return need


# Why a run is not offered, beyond council's door refusals.
REFUSED_OUTGROWN = "outgrown"
# A door the family keeps clearing and learns nothing from (#1400).
REFUSED_DRY = "dry"
REFUSED_LOCKED = "locked"
# The family's two latest runs there stalled, the later no further in
# (dungeonstall.py, #1041): a third would stall the same way.
REFUSED_STALLED = "stalled"

# A door across the sea the family was queued for and never started. The
# module's `boards` build fact is realm-wide, so it cannot say whether THIS
# family's origin has a berth; an entry that sits unstarted can.
# Long enough for a ship to dock and the family to board and reach the door.
UNSTARTED_WAIT_SECONDS = 30 * 60
# Long enough for the berths to change, short enough not to bar a door all day.
UNSTARTED_COOLDOWN_SECONDS = 3 * 3600

# One row per queue entry of the family, with the map of each run that leader
# started since the entry was made (NULL when none did). The run ledger keeps
# no door keyword, so `unstarted` matches the entry to a run by map in Python:
# a run at some other dungeon must not clear this door.
UNSTARTED_SQL = (
    "SELECT q.id AS entry, q.keyword AS keyword, "
    "TIMESTAMPDIFF(SECOND, q.created_at, NOW()) AS age_s, r.map_id AS map_id "
    "FROM overseer_dungeon_queue q LEFT JOIN overseer_dungeon_run r "
    "ON r.leader_name IN ({holes}) AND r.started_at >= q.created_at "
    "WHERE q.family = %s AND q.created_at >= NOW() - INTERVAL %s SECOND"
)


def unstarted_args(key: str, names) -> tuple:
    """UNSTARTED_SQL's arguments (the `{holes}` count is len(names))."""
    return (
        *[str(n) for n in names],
        key,
        UNSTARTED_WAIT_SECONDS + UNSTARTED_COOLDOWN_SECONDS,
    )


def unstarted(rows) -> dict | None:
    """Facts.unstarted off UNSTARTED_SQL's rows: Run keyword -> seconds since
    its oldest entry, or None when unread."""
    if rows is None:
        return None
    ages: dict = {}
    started: set = set()
    for row in rows:
        door = wing_of(str(row.get("keyword") or ""))
        age = row.get("age_s")
        if not door or age is None:
            continue
        entry = row.get("entry")
        ages[(entry, door)] = int(age)
        map_id = row.get("map_id")
        if map_id is not None and int(map_id) == BY_KEYWORD[door].map_id:
            started.add((entry, door))
    out: dict = {}
    for (entry, door), age in ages.items():
        if (entry, door) not in started:
            out[door] = max(age, out.get(door, 0))
    return out


LEVEL_CAP = 60

# LOTHOS RIFTWAKER stands on Blackrock Mountain, on the Eastern Kingdoms, and
# gives Attunement to the Core and takes its Core Fragment back. The attunement
# step (attunestep.py) walks a family to him only once it is on that
# continent, and leaves getting there to this planner (#4092). The doors of
# Blackrock Mountain stand beside him, and Blackrock Depths drops the fragment.
EASTERN_KINGDOMS = 0
BLACKROCK_MOUNTAIN = frozenset({"blackrock-depths", "lower-blackrock-spire"})
# Option.lothos, said.
LOTHOS_SAID = {
    2: "stands on Blackrock Mountain beside Lothos Riftwaker",
    1: "takes the family to the Eastern Kingdoms, where Lothos Riftwaker stands",
}

# How close the family's mean level may come to a door's ceiling before the
# next door goes first (see WHICH ONE above).
OUTGROWING_LEVELS = 1

# THE RECORD THAT MAKES A DOOR POOR (`Option.poor`). The rate and the run count
# are the Health page's bar for a dungeon that does not clear (apiv2/health.py
# reads these). The days are wider than that page's one, so a good or bad
# evening does not flip the planner. Measured 2026-11-01 over a week, only
# Zul'Farrak fell under this bar.
POOR_CLEAR_RATE = 0.30
POOR_CLEAR_RUNS = 8
CLEAR_RECORD_DAYS = 7

# Runs of a level-appropriate dungeon it takes the weakest member to gain a
# level. An estimate for sizing an entry, not a promise: the planner looks
# again when the entry ends, and ends its own entry early once it is outgrown.
RUNS_PER_LEVEL = 4

# The extra runs a dungeon with unfinished quests gets, so the family can pick
# them up, carry them in and hand them back. Most dungeon quests are one kill
# or one drop, and a drop can take a second or third clear.
QUEST_PASS_RUNS = 3

# A level-capped family's pass at one dungeon before it moves to the next, per
# round. Long enough to see a dungeon's loot table drop, short enough that
# every dungeon it can reach comes round again the same week.
AT_CAP_RUNS = 10

# The most runs one planned entry asks for, whatever the estimate says.
MAX_RUNS = 30

# How many planned entries `sequence` looks ahead.
LOOKAHEAD = 8

# How long a family with nothing to plan waits before its facts are read
# again. Nothing it could be offered changes faster than a level or a run.
IDLE_SECONDS = 600

# The switch. On unless the operator turns it off.
ENV_SWITCH = "CAMPAIGN_PLANNER"


def enabled(environ=None) -> bool:
    """Whether the planner may queue anything, from CAMPAIGN_PLANNER."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


@dataclass(frozen=True)
class Run:
    """One wing a family can be sent to, by the door the planner uses.

    zone     quest_template.QuestSortID for the dungeon's own quests
    ceiling  the level at which the weakest member has outgrown it
    """

    keyword: str
    zone: int
    ceiling: int

    @property
    def map_id(self) -> int:
        return int(dungeonpath.PORTAL_MAPS[self.keyword])

    @property
    def floor(self) -> int:
        """The level council.door_refusal holds this door to, so the planner
        and an operator's order agree about when a family may go."""
        return council.door_floor(self.keyword)

    @property
    def place(self) -> str:
        return council.keyword_place(self.keyword)


# EVERY WING THE OVERSEER HAS A DOOR INTO, lowest band first. The floors are
# council's (Scarlet wings, council.PLACES, then dungeonpath.PATH); the
# ceilings are dungeonpath.PATH's band tops, narrowed per wing where one map
# holds wings for different levels (Scarlet Monastery, Dire Maul).
RUNS: tuple = (
    Run("ragefire", 2437, 21),
    Run("wailing", 718, 24),
    Run("deadmines", 1581, 26),
    Run("shadowfang", 209, 30),
    Run("blackfathom", 719, 32),
    Run("stockades", 717, 32),
    Run("scarlet", 796, 34),
    Run("gnomeregan", 133, 38),
    Run("scarlet-library", 796, 38),
    Run("razorfen-kraul", 1717, 40),
    Run("scarlet-armory", 796, 41),
    Run("scarlet-cathedral", 796, 45),
    Run("razorfen-downs", 722, 47),
    Run("uldaman", 1517, 51),
    Run("zulfarrak", 978, 54),
    Run("maraudon-orange", 2100, 55),
    Run("maraudon-purple", 2100, 55),
    Run("sunken-temple", 1417, 55),
    Run("blackrock-depths", 1584, LEVEL_CAP),
    Run("lower-blackrock-spire", 1583, LEVEL_CAP),
    Run("dire-maul-east-east", 2557, LEVEL_CAP),
    Run("dire-maul-west-north", 2557, LEVEL_CAP),
    Run("dire-maul-north", 2557, LEVEL_CAP),
    Run("scholomance", 2057, LEVEL_CAP),
    Run("stratholme-live", 2017, LEVEL_CAP),
    Run("stratholme-undead", 2017, LEVEL_CAP),
)

# Second doors into a wing a Run already covers. A run through one counts as
# a run of the wing; the planner sends the family through the Run's door.
ALTERNATES = {
    "gnomeregan-depot": "gnomeregan",
    "uldaman-back": "uldaman",
    "dire-maul-east-west": "dire-maul-east-east",
    "dire-maul-east-south": "dire-maul-east-east",
    "dire-maul-west-south": "dire-maul-west-north",
}

BY_KEYWORD = {run.keyword: run for run in RUNS}
ZONES = tuple(sorted({run.zone for run in RUNS}))
MAPS = tuple(sorted({run.map_id for run in RUNS}))


def wing_of(keyword: str) -> str:
    """The Run keyword a door counts toward, or "" for none."""
    keyword = str(keyword or "").strip().lower()
    keyword = ALTERNATES.get(keyword, keyword)
    return keyword if keyword in BY_KEYWORD else ""


def _front_run(map_id: int) -> str:
    """The first Run on a map, which a ledger row with no door counts toward."""
    return next((r.keyword for r in RUNS if r.map_id == int(map_id)), "")


# --- the reads ---------------------------------------------------------------
#
# Every statement names its tables and binds its values; `{holes}` is a run
# of placeholders sized by the family, never a value.

SUCCESS = "complete"
# What the dungeon module says when it has killed every boss it can reach. On a
# map two doors share (the Lower and Upper Spire, map 229) the ledger can never
# close the row 'complete', because the other wing's encounters stay open, so a
# finished clear is closed 'stalled' with this in its reason.
CLEARED_REASON = "All bosses cleared!"


def finished_clear(outcome, reason) -> bool:
    """A run the ledger closed 'stalled' only because the module had nothing
    left to kill: the door was cleared, not stuck."""
    return str(outcome or "") == "stalled" and CLEARED_REASON in str(reason or "")


RUNS_SQL = (
    "SELECT leader_name, map_id, portal_keyword, outcome, ended_reason "
    "FROM overseer_dungeon_run WHERE state = 'ended' AND leader_name IN ({holes})"
)
# A realm whose ledger predates `portal_keyword` reads each run's door off its
# own timeline (dungeonstall.RUNS_SQL_TIMELINE, the same read), so a wing on a
# shared map is still counted as itself.
RUNS_SQL_TIMELINE = (
    "SELECT r.leader_name, r.map_id, (SELECT e.portal FROM "
    "overseer_dungeon_run_event e WHERE e.run_id = r.id "
    "AND e.portal <> _utf8mb4'' COLLATE utf8mb4_unicode_ci "
    "ORDER BY e.id LIMIT 1) AS portal_keyword, r.outcome, r.ended_reason "
    "FROM overseer_dungeon_run r WHERE r.state = 'ended' "
    "AND r.leader_name IN ({holes})"
)
# A realm with neither still counts by map.
RUNS_SQL_OLD = (
    "SELECT leader_name, map_id, outcome, ended_reason "
    "FROM overseer_dungeon_run WHERE state = 'ended' AND leader_name IN ({holes})"
)

# S608 on the three statements below: the only interpolated parts are this
# module's own integer constants (ZONES, GEAR_SLOTS, MAPS), passed through
# int() or range(); no value from outside reaches them.
QUESTS_SQL = (
    "SELECT q.ID AS quest, q.QuestSortID AS zone, q.MinLevel AS min_level, "  # noqa: S608
    "q.AllowableRaces AS races, a.PrevQuestID AS prev_quest "
    "FROM acore_world.quest_template q "
    "LEFT JOIN acore_world.quest_template_addon a ON a.ID = q.ID "
    "WHERE q.QuestSortID IN (" + ", ".join(str(int(z)) for z in ZONES) + ") "
    "AND q.LogTitle NOT LIKE '<%%' "
    "AND EXISTS (SELECT 1 FROM acore_world.creature_queststarter s "
    "WHERE s.quest = q.ID) AND EXISTS (SELECT 1 FROM acore_world.creature_questender e "
    "WHERE e.quest = q.ID)"
)

REWARDED_SQL = (
    "SELECT c.name, r.quest FROM character_queststatus_rewarded r "
    "JOIN characters c ON c.guid = r.guid WHERE c.name IN ({holes})"
)

# The equipment slots a member can fill (bag 0, slots 0-17) less the shirt.
GEAR_SLOTS = tuple(s for s in range(18) if s != 3)

GEAR_SQL = (
    "SELECT c.name, AVG(it.ItemLevel) AS item_level, COUNT(*) AS worn "  # noqa: S608
    "FROM character_inventory ci JOIN characters c ON c.guid = ci.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE ci.bag = 0 AND ci.slot IN ("
    + ", ".join(str(s) for s in GEAR_SLOTS)
    + ") AND c.name IN ({holes}) GROUP BY c.name"
)

# What a dungeon's bosses drop, as one number: the mean item level of their
# uncommon-or-better weapons and armour. Static per world, read once.
LOOT_SQL = (
    "SELECT cr.map AS map_id, AVG(it.ItemLevel) AS item_level "  # noqa: S608
    "FROM acore_world.creature_loot_template clt "
    "JOIN acore_world.creature_template ct ON ct.lootid = clt.Entry "
    "JOIN acore_world.item_template it ON it.entry = clt.Item "
    "JOIN (SELECT DISTINCT id, map FROM acore_world.creature WHERE map IN ("
    + ", ".join(str(int(m)) for m in MAPS)
    + ")) cr ON cr.id = ct.entry "
    "WHERE clt.Reference = 0 AND it.Quality >= 2 AND it.class IN (2, 4) "
    "AND ct.entry IN (SELECT creditEntry FROM acore_world.instance_encounters "
    "WHERE creditType = 0) GROUP BY cr.map"
)


# The family's deaths per dungeon map in the last DEATH_HOURS (bound).
DEATHS_SQL = (
    "SELECT map AS map_id, COUNT(*) AS n FROM overseer_death "  # noqa: S608
    "WHERE character_name IN ({holes}) AND map IN ("
    + ", ".join(str(int(m)) for m in MAPS)
    + ") AND created_at > NOW() - INTERVAL %s HOUR GROUP BY map"
)

# The pieces the loot council handed to a member, per map, for one family.
WON_SQL = (
    "SELECT map AS map_id, COUNT(*) AS n FROM overseer_loot_council "
    "WHERE family = %s AND status = 'given' AND recipient <> '' GROUP BY map"
)

# The level range of each dungeon's bosses, off the world's own encounter
# credits. Static per world, read once.
BOSSES_SQL = (
    "SELECT cr.map AS map_id, MIN(ct.minlevel) AS low, "  # noqa: S608
    "MAX(ct.maxlevel) AS high FROM acore_world.instance_encounters ie "
    "JOIN acore_world.creature_template ct ON ct.entry = ie.creditEntry "
    "JOIN (SELECT DISTINCT id, map FROM acore_world.creature WHERE map IN ("
    + ", ".join(str(int(m)) for m in MAPS)
    + ")) cr ON cr.id = ct.entry WHERE ie.creditType = 0 GROUP BY cr.map"
)

# The door keys any member carries, anywhere in their bags or key ring.
KEYS_SQL = (
    "SELECT DISTINCT ii.itemEntry AS entry FROM character_inventory ci "  # noqa: S608
    "JOIN characters c ON c.guid = ci.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "WHERE c.name IN ({holes}) AND ii.itemEntry IN ("
    + ", ".join(str(int(k)) for k in KEY_ITEMS)
    + ")"
)


def holes(count: int) -> str:
    return ", ".join(["%s"] * max(int(count), 1))


def per_map(rows: list) -> dict:
    """map id -> n, off DEATHS_SQL or WON_SQL rows."""
    return {int(r["map_id"]): int(r.get("n") or 0) for r in rows or []}


def bosses(rows: list) -> dict:
    """map id -> (lowest, highest) boss level, off BOSSES_SQL rows."""
    return {
        int(r["map_id"]): (int(r["low"] or 0), int(r["high"] or 0))
        for r in rows or []
        if r.get("low") is not None and r.get("high") is not None
    }


def keys_held(rows: list) -> frozenset:
    """The door key entries somebody in the family carries, off KEYS_SQL."""
    return frozenset(int(r["entry"]) for r in rows or [])


def ledger(rows: list, names: list) -> tuple:
    """(completed runs, failed attempts) per Run keyword, off the run ledger.

    Only runs the family's own members led count. A completed run is outcome
    'complete'; every other ended row is a failed attempt. A row with no door
    (a ledger that predates `portal_keyword`) counts toward its map's first
    Run.
    """
    members = set(names)
    done: dict = {}
    failed: dict = {}
    for row in rows or []:
        if str(row.get("leader_name") or "") not in members:
            continue
        keyword = wing_of(str(row.get("portal_keyword") or "")) or _front_run(
            int(row.get("map_id") or 0)
        )
        if not keyword:
            continue
        won = str(row.get("outcome") or "") == SUCCESS or finished_clear(
            row.get("outcome"), row.get("ended_reason")
        )
        bucket = done if won else failed
        bucket[keyword] = bucket.get(keyword, 0) + 1
    return done, failed


WIPE = "wipe"
STAGING_FAILED = "staging_failed"


def outcomes(rows: list, names: list) -> dict:
    """Run keyword -> {outcome: ended runs}, off the same ledger rows and by
    the same rules as `ledger`."""
    members = set(names)
    out: dict = {}
    for row in rows or []:
        if str(row.get("leader_name") or "") not in members:
            continue
        keyword = wing_of(str(row.get("portal_keyword") or "")) or _front_run(
            int(row.get("map_id") or 0)
        )
        if not keyword:
            continue
        said = str(row.get("outcome") or "") or "unrecorded"
        tally = out.setdefault(keyword, {})
        tally[said] = tally.get(said, 0) + 1
    return out


def _race_bit(race) -> int:
    try:
        race = int(race or 0)
    except (TypeError, ValueError):
        return 0
    return 1 << (race - 1) if race > 0 else 0


def _can_do(row: dict, member: tuple, done_by: dict) -> bool:
    """Whether one member (name, level, race bit) can still do one quest."""
    name, level, bit = member
    races = int(row.get("races") or 0)
    previous = int(row.get("prev_quest") or 0)
    done = done_by.get(name, set())
    return (
        (not races or bool(races & bit))
        and level >= int(row.get("min_level") or 0)
        and (not previous or abs(previous) in done)
        and int(row["quest"]) not in done
    )


def open_quests(quest_rows: list, rewarded_rows: list, level_rows: list) -> dict:
    """zone -> how many of its quests somebody in the family can still do.

    A quest counts when at least one member is of a race it allows, is at or
    above its minimum level, and has not been rewarded for it.
    """
    done_by: dict = {}
    for row in rewarded_rows or []:
        done_by.setdefault(str(row.get("name") or ""), set()).add(int(row["quest"]))
    members = [
        (str(r.get("name") or ""), int(r.get("level") or 0), _race_bit(r.get("race")))
        for r in level_rows
    ]
    out: dict = {}
    for row in quest_rows or []:
        if any(_can_do(row, member, done_by) for member in members):
            zone = int(row["zone"])
            out[zone] = out.get(zone, 0) + 1
    return out


def gear(rows: list) -> dict:
    """name -> (mean item level of what is worn, empty gear slots)."""
    out = {}
    for row in rows or []:
        worn = int(row.get("worn") or 0)
        out[str(row["name"])] = (
            round(float(row.get("item_level") or 0), 1),
            max(len(GEAR_SLOTS) - worn, 0),
        )
    return out


def loot(rows: list) -> dict:
    """map id -> the mean item level of its bosses' gear drops."""
    return {int(r["map_id"]): int(round(float(r["item_level"] or 0))) for r in rows}


# --- the facts ---------------------------------------------------------------


@dataclass(frozen=True)
class Facts:
    """Everything one plan is made from, for one family.

    level_rows  each member's name, level, race, map id and whether they lead
    done        Run keyword -> completed runs
    failed      Run keyword -> ended attempts that did not complete
    quests      zone -> open quest count, or None when unread
    gear        name -> (mean worn item level, empty gear slots), or None
    loot        map id -> boss gear item level, or None
    upgrades    preraid place -> (preraid.Gain per member), or None
    progress    preraid place -> preraid.Progress, or None
    outcomes    Run keyword -> {outcome: ended runs}, or None when unread
    deaths      map id -> the family's deaths there in DEATH_HOURS, or None
    won         map id -> pieces the loot council gave a member, or None
    bosses      map id -> (lowest, highest) boss level, or None
    keys        door key entries somebody carries (DOOR_KEYS), or None
    stalled     Run keyword -> why it stalled twice running
                (dungeonstall.barred), or None when unread
    unstarted   Run keyword -> seconds since the oldest queue entry for it
                that started no run (UNSTARTED_SQL), or None when unread
    """

    family: str
    level_rows: tuple
    done: dict
    failed: dict
    quests: dict | None = None
    gear: dict | None = None
    loot: dict | None = None
    upgrades: dict | None = None
    progress: dict | None = None
    outcomes: dict | None = None
    deaths: dict | None = None
    won: dict | None = None
    bosses: dict | None = None
    keys: frozenset | None = None
    stalled: dict | None = None
    unstarted: dict | None = None
    # Run keyword -> completed runs since the family's last level (#1400,
    # `dry_doors`), or None when unread.
    dry: dict | None = None
    # Run keyword -> (guild runs cleared, guild runs that went in) over
    # CLEAR_RECORD_DAYS (guildrun.door_record), or None when unread.
    door_record: dict | None = None
    # (doors the stall breaker left with no run formed since the family's
    # last run, seconds since the newest of them), off dungeonstall.UNFORMED_SQL
    # (`unformed_rest`), or None when unread.
    unformed: tuple | None = None

    @property
    def mean_level(self) -> float:
        """The family's mean level, 0.0 when unread."""
        known = [
            int(r.get("level") or 0)
            for r in self.level_rows
            if str(r.get("name") or "") and int(r.get("level") or 0) > 0
        ]
        return sum(known) / len(known) if known else 0.0

    @property
    def weakest(self) -> tuple:
        """(name, level) of the lowest member, or ("", 0) when unread."""
        known = [
            (int(r.get("level") or 0), str(r.get("name") or ""))
            for r in self.level_rows
            if str(r.get("name") or "") and int(r.get("level") or 0) > 0
        ]
        if not known:
            return "", 0
        level, name = min(known)
        return name, level


@dataclass(frozen=True)
class Option:
    """One run the family could be queued for now."""

    keyword: str
    place: str
    floor: int
    ceiling: int
    ready: bool
    done: int
    failed: int
    target: int
    runs: int
    quests: int | None
    loot_level: int | None
    below: tuple  # members whose worn gear is under the loot level
    capped: bool = False  # sized as a level-cap round, not by levels
    gains: tuple = ()  # preraid.Gain per member for one run, () when unread
    expected: float | None = None  # item levels the family gains per run
    progress: str = ""  # the attunement or key progress a run gives, said
    progress_rank: int = 0  # 2 the attunement, 1 the key, 0 neither now
    continent: str = ""  # the continent the door stands on
    crossing: bool = False  # the door is across a continent crossing
    # For a capped family off the Eastern Kingdoms whose members must walk
    # to Lothos Riftwaker (`_lothos`): 2 a Blackrock Mountain door, 1 another
    # Eastern Kingdoms door, 0 otherwise.
    lothos: int = 0
    level: int = 0  # the weakest member's level
    mean_level: float = 0.0  # the family's mean level
    bosses: tuple | None = None  # (lowest, highest) boss level, None unread
    deaths: int | None = None  # the family's deaths on its map, DEATH_HOURS
    wipes: int = 0  # ledger runs that ended in a wipe
    staged: int = 0  # ledger runs that never got in (staging_failed)
    won: int | None = None  # pieces the loot council gave a member there
    guild_cleared: int = 0  # guild runs cleared there, CLEAR_RECORD_DAYS
    guild_went_in: int = 0  # guild runs that went in there, the same days

    @property
    def outgrowing(self) -> bool:
        """The family as a whole is within OUTGROWING_LEVELS of the ceiling."""
        return self.ceiling - self.mean_level <= OUTGROWING_LEVELS

    @property
    def below_band(self) -> bool:
        """Its bosses, as read, top out BELOW_BAND or more under the
        weakest member. Unread bosses say nothing, so the run keeps its
        place: a wing that shares its map reads None for them."""
        if not self.bosses or not self.level:
            return False
        return self.level - self.bosses[1] >= BELOW_BAND

    @property
    def poor(self) -> bool:
        """The guilds rarely clear it and this family never has."""
        return (
            self.done == 0
            and self.guild_went_in >= POOR_CLEAR_RUNS
            and self.guild_cleared / self.guild_went_in < POOR_CLEAR_RATE
        )

    @property
    def troubled(self) -> bool:
        """Never completed, and the family keeps dying there."""
        return self.done == 0 and (
            self.wipes >= TROUBLE_WIPES or (self.deaths or 0) >= TROUBLE_DEATHS
        )

    @property
    def fit(self) -> str:
        """The bosses' levels against the weakest member's, said; "" unread."""
        if not self.bosses or not self.level:
            return ""
        low, high = self.bosses
        span = "%d" % low if low == high else "%d to %d" % (low, high)
        if high - self.level > FIT_ABOVE:
            where = "above"
        elif self.level - high > FIT_BELOW:
            where = "below"
        else:
            where = "about right for"
        return "its bosses are level %s, %s a weakest of %d" % (
            span,
            where,
            self.level,
        )

    @property
    def history(self) -> str:
        """The family's record there, said."""
        parts = ["%d completed" % self.done]
        if self.wipes:
            parts.append("%d wiped" % self.wipes)
        other = self.failed - self.wipes - self.staged
        if other > 0:
            parts.append("%d ended early" % other)
        if self.staged:
            parts.append("%d never got in" % self.staged)
        if self.deaths is not None:
            parts.append(
                "%d death%s there in the last %d days"
                % (self.deaths, "" if self.deaths == 1 else "s", DEATH_HOURS // 24)
            )
        if self.won:
            parts.append(
                "%d piece%s the loot council gave a member"
                % (self.won, "" if self.won == 1 else "s")
            )
        return ", ".join(parts)

    @property
    def fire(self) -> str:
        """The planned fire resistance pieces a run drops for the family's
        tanks (preraid.Gain.fire_best, #759), said; "" for none."""
        return "; ".join(
            "%s for %s" % (g.fire_best, g.name)
            for g in self.gains
            if getattr(g, "fire_best", "")
        )

    @property
    def value(self) -> float:
        """`expected`, halved for a run across a continent crossing."""
        worth = float(self.expected or 0.0)
        return round(worth / 2 if self.crossing else worth, 2)

    @property
    def why(self) -> str:
        """The run count, said: how it was sized."""
        if self.capped:
            how = "a round at the level cap"
        else:
            how = "until the weakest member outgrows it at %d" % self.ceiling
        if self.quests:
            how += ", with a quest pass for its %d open quest%s" % (
                self.quests,
                "" if self.quests == 1 else "s",
            )
        return how


def _rounds(facts: Facts, runs: list) -> int:
    """How many full at-cap rounds every reachable cap dungeon has had."""
    counts = [int(facts.done.get(r.keyword, 0)) // AT_CAP_RUNS for r in runs]
    return min(counts) if counts else 0


def target(run: Run, level: int, quests: int | None, rounds: int = 0) -> int:
    """How many completed runs of `run` make it done for a family at `level`.

    A levelling family: RUNS_PER_LEVEL for every level until it is outgrown.
    A capped family: AT_CAP_RUNS for every round, this one included. Either
    way a quest pass on top while the dungeon holds open quests.
    """
    if level >= LEVEL_CAP:
        base = AT_CAP_RUNS * (rounds + 1)
    else:
        base = max(run.ceiling - level + 1, 0) * RUNS_PER_LEVEL
    if quests:
        base += QUEST_PASS_RUNS
    return base


def _outgrown_run(run: Run, level: int) -> str:
    """Why the family has outgrown `run`, or "" while it has not.

    A run is outgrown once the weakest member passes its ceiling, at the
    level cap too (#3282). The cap used to keep a lower door open while its
    loot held any upgrade (#2207), and an empty or two-tier-down slot counts
    any drop as one, so a family of 60s was queued for a door whose band
    stops at 55 (Maraudon). The guard that ranks such a door
    behind the band (`Option.below_band`, #2715) reads bosses per map and
    is blind on a shared map such as Maraudon's. A capped family gears in
    the doors whose band reaches the cap, as players at 60 do.
    """
    if level <= run.ceiling:
        return ""
    return "outgrown: it tops out at %d" % run.ceiling


# A DOOR THAT TEACHES NOTHING IS LEFT FOR ANOTHER (#1400).
#
# `_outgrown_run` ends a door only once the weakest member passes its ceiling,
# and below that a planned entry runs to its count whatever the runs yield.
# Measured on the dev realm 2026-10-24: Zug's family, all five at level 35, on
# run 20 of a 27-run Gnomeregan entry (ceiling 38), gained about six hundred
# experience a member over a complete run, and the Now page read it stalled
# for hours. While the family levels, a door it has cleared DRY_RUNS times
# since any member last gained a level is done for now: the planner chooses
# another, or nothing, and the family quests until a level makes it a door
# worth running again. Its own wing is judged by its door, so the record of
# a wing that shares its map cannot bar the others.
DRY_RUNS = 3

# The family's last level, then its completed runs per map since then, for
# `dry_doors`: two reads, because the run ledger and the level ledger sit on
# the two sides of the collation split (bridge.COLLATIONS). A family with no
# level on record counts every completed run.
LAST_LEVEL_SQL = (
    "SELECT MAX(created_at) AS at FROM overseer_level WHERE character_name IN ({holes})"
)
DRY_SQL = (
    "SELECT map_id, COUNT(*) AS n FROM overseer_dungeon_run "
    "WHERE state = 'ended' AND outcome = 'complete' AND leader_name IN ({holes}) "
    "AND started_at > %s GROUP BY map_id"
)


def dry_doors(rows) -> dict:
    """Run keyword -> completed runs since the family's last level, from
    DRY_SQL rows. A map that holds more than one wing names no door."""
    out: dict = {}
    for row in rows or ():
        try:
            map_id, count = int(row["map_id"]), int(row["n"])
        except (KeyError, TypeError, ValueError):
            continue
        wings = [run for run in RUNS if run.map_id == map_id]
        if len(wings) == 1:
            out[wings[0].keyword] = count
    return out


def _dry(dry: dict | None, keyword: str, level: int) -> str:
    """Why the door teaches the family nothing now, or ""."""
    if not dry or level >= LEVEL_CAP:
        return ""
    count = int(dry.get(wing_of(keyword), 0) or 0)
    if count < DRY_RUNS:
        return ""
    return (
        "cleared %d times since the family's last level, so it teaches nothing now"
        % count
    )


def _locked(facts: Facts, run: Run) -> str:
    """Why the family cannot get through `run`'s door without a key, or ""."""
    need = door_lock(run.keyword)
    if need is None:
        return ""
    entry, name, where = need
    if facts.keys is not None and entry in facts.keys:
        return ""
    return "locked: it needs %s, which comes from %s, and %s" % (
        name,
        council.keyword_place(where),
        "nobody carries one"
        if facts.keys is not None
        else "nothing says anybody carries one",
    )


def _stalled(facts: Facts, run: Run) -> str:
    """Why the family's last two runs of `run` say a third would stall, or ""."""
    return str((facts.stalled or {}).get(run.keyword) or "")


def _unstarted(facts: Facts, run: Run) -> str:
    """Why a door across the sea is refused for the family: it was queued
    and no run started within UNSTARTED_WAIT_SECONDS, or "". Never applies on
    the door's own continent, so it clears when the leader crosses."""
    age = (facts.unstarted or {}).get(run.keyword)
    if age is None:
        return ""
    door = council.continent_of(run.map_id)
    home = council._home_continent(list(facts.level_rows))
    if door is None or home is None or door == home:
        return ""
    left = UNSTARTED_WAIT_SECONDS + UNSTARTED_COOLDOWN_SECONDS - int(age)
    if int(age) < UNSTARTED_WAIT_SECONDS or left <= 0:
        return ""
    return "queued across the sea and never started; held for %.1f more hour(s)" % (
        left / 3600
    )


def _refusal_kind(facts: Facts, run: Run, level: int) -> tuple:
    """(kind, why) `run` is not offered, ("", "") when it is."""
    kind, why = council.door_refusal_kind(run.keyword, list(facts.level_rows))
    if why:
        return kind, why
    for kind, why in (
        (council.REFUSED_CROSSING, _unstarted(facts, run)),
        (REFUSED_OUTGROWN, _outgrown_run(run, level)),
        (REFUSED_LOCKED, _locked(facts, run)),
        (REFUSED_STALLED, _stalled(facts, run)),
        (REFUSED_DRY, _dry(facts.dry, run.keyword, level)),
    ):
        if why:
            return kind, why
    return "", ""


def refusal_kinds(facts: Facts) -> dict:
    """Run keyword -> (kind, why) it is not offered, for every run that is
    not. The kinds are council's REFUSED_* and this module's."""
    _who, level = facts.weakest
    out = {}
    for run in RUNS:
        kind, why = _refusal_kind(facts, run, level)
        if why:
            out[run.keyword] = (kind, why)
    return out


def refusals(facts: Facts) -> dict:
    """Run keyword -> why it is not offered, for every run that is not."""
    return {keyword: why for keyword, (_k, why) in refusal_kinds(facts).items()}


def _gear_facts(facts: Facts, run: Run) -> dict:
    """The preraid fields of one run's Option, from the facts.

    Below the level cap the upgrades are the tanks' fire pieces alone
    (preraid.fire_plan, #759): the gains say them, but they are no measure of
    the item levels a run is worth, so `expected` stays unknown.
    """
    out: dict = {}
    if facts.upgrades is not None:
        gains = tuple(facts.upgrades.get(run.keyword, ()))
        out["gains"] = gains
        if facts.weakest[1] >= LEVEL_CAP:
            out["expected"] = round(sum(float(g.levels) for g in gains), 2)
    moved = (facts.progress or {}).get(run.keyword)
    if moved is not None and moved.needed:
        out["progress"] = moved.line
        out["progress_rank"] = int(moved.rank)
    door = council.continent_of(run.map_id)
    home = council._home_continent(list(facts.level_rows))
    out["continent"] = council.CONTINENT_NAMES.get(door, "")
    out["crossing"] = door is not None and home is not None and door != home
    out["lothos"] = _lothos(facts, run, door, home)
    return out


def _lothos(facts: Facts, run: Run, door: int | None, home: int | None) -> int:
    """How far a run takes a capped family toward Lothos Riftwaker (#4092).

    Only for a family whose members must walk to him (preraid.Progress.lothos)
    and that stands off the Eastern Kingdoms: 2 for a Blackrock Mountain door,
    1 for another Eastern Kingdoms door, 0 for the rest. A family already on
    the Eastern Kingdoms is the attunement step's to walk, and an attuned one
    has no need of him, so both keep the planner's ordinary choice."""
    if facts.weakest[1] < LEVEL_CAP or door != EASTERN_KINGDOMS:
        return 0
    if home is None or home == EASTERN_KINGDOMS:
        return 0
    attune = (facts.progress or {}).get("blackrock-depths")
    if attune is None or not attune.needed or not attune.lothos:
        return 0
    return 2 if run.keyword in BLACKROCK_MOUNTAIN else 1


def shares_map(run: Run) -> bool:
    """Whether another Run's wing stands on the same map (Scarlet Monastery,
    Maraudon, Dire Maul, Stratholme)."""
    return sum(1 for r in RUNS if r.map_id == run.map_id) > 1


def _history_facts(facts: Facts, run: Run) -> dict:
    """The record fields of one run's Option, from the facts.

    Deaths, the loot council's awards and the bosses' levels are read per
    map, so a wing that shares its map is told None for them: ten deaths in
    the Graveyard are not the Cathedral's, nor are the Cathedral's bosses the
    Graveyard's. The ledger's wipes are per door already.
    """
    tally = (facts.outcomes or {}).get(run.keyword, {})

    def own(found: dict | None):
        if found is None or shares_map(run):
            return None
        return found.get(run.map_id)

    deaths = own(facts.deaths)
    won = own(facts.won)
    return {
        "level": facts.weakest[1],
        "mean_level": facts.mean_level,
        "bosses": own(facts.bosses),
        "deaths": None if facts.deaths is None or shares_map(run) else int(deaths or 0),
        "wipes": int(tally.get(WIPE, 0)),
        "staged": int(tally.get(STAGING_FAILED, 0)),
        "won": None if facts.won is None or shares_map(run) else int(won or 0),
    }


def options(facts: Facts) -> list:
    """Every run the family could be queued for now, in path order."""
    _who, level = facts.weakest
    if not level:
        return []
    kinds = refusal_kinds(facts)
    refused = {keyword: why for keyword, (_k, why) in kinds.items()}
    open_runs = [r for r in RUNS if r.keyword not in refused]
    rounds = _rounds(facts, [r for r in open_runs if r.ceiling >= LEVEL_CAP])
    out = []
    for run in open_runs:
        quests = None if facts.quests is None else int(facts.quests.get(run.zone, 0))
        want = target(run, level, quests, rounds)
        done = int(facts.done.get(run.keyword, 0))
        if done >= want:
            continue
        loot_level = None if facts.loot is None else facts.loot.get(run.map_id)
        guild_cleared, guild_went_in = (facts.door_record or {}).get(
            run.keyword, (0, 0)
        )
        below = ()
        if facts.gear is not None and loot_level:
            below = tuple(
                sorted(n for n, (ilvl, _e) in facts.gear.items() if ilvl < loot_level)
            )
        out.append(
            Option(
                keyword=run.keyword,
                place=run.place,
                floor=run.floor,
                ceiling=run.ceiling,
                ready=level >= run.floor,
                done=done,
                failed=int(facts.failed.get(run.keyword, 0)),
                target=want,
                runs=max(1, min(want - done, MAX_RUNS)),
                quests=quests,
                loot_level=loot_level,
                below=below,
                capped=level >= LEVEL_CAP,
                guild_cleared=guild_cleared,
                guild_went_in=guild_went_in,
                **_gear_facts(facts, run),
                **_history_facts(facts, run),
            )
        )
    if _band_is_held(facts, kinds, level):
        out = [
            o for o in out if not o.below_band or o.fire or o.progress_rank or o.lothos
        ]
    return _toward_lothos(_without_poor_doors(out))


def _band_is_held(facts: Facts, kinds: dict, level: int) -> bool:
    """Whether a capped family has a run in its band that is only held back,
    its two latest runs having stalled (REFUSED_STALLED), so a run below the
    band is not a stand-in for it (#2715). Ranking alone cannot say that:
    with the band's runs refused, a below-band run is the only one left to
    rank, and the family would spend hours in a dungeon its loot cannot
    justify until the stall window passes. Better to plan nothing then."""
    if level < LEVEL_CAP or not facts.bosses:
        return False
    for run in RUNS:
        if kinds.get(run.keyword, ("", ""))[0] != REFUSED_STALLED:
            continue
        found = None if shares_map(run) else facts.bosses.get(run.map_id)
        if not found or level - found[1] < BELOW_BAND:
            return True
    return False


def _without_poor_doors(opts: list) -> list:
    """`opts` less every poor door, when a ready, untroubled, sound one is
    there to take. A door that advances the raid stays."""
    if not any(o.ready and not o.troubled and not o.poor for o in opts):
        return opts
    return [o for o in opts if not o.poor or o.progress_rank or o.lothos]


def _toward_lothos(opts: list) -> list:
    """`opts` less every door that leaves a capped family off the Eastern
    Kingdoms while its members must walk to Lothos Riftwaker, when a ready,
    untroubled door over there is offered (#4092). Ranking alone leaves the
    choice open: Jev is asked over the same options, and on 2026-12-11 the
    planner kept queueing Dire Maul for Jug's and Zug's families, so neither
    ever crossed."""
    if not any(o.lothos and o.ready and not o.troubled for o in opts):
        return opts
    return [o for o in opts if o.lothos]


def _order(option: Option) -> int:
    return next(i for i, r in enumerate(RUNS) if r.keyword == option.keyword)


def rank(option: Option) -> tuple:
    """The heuristic's sort key: smallest first. See the module docstring."""
    if option.capped:
        return (
            not option.ready,
            option.troubled,
            -option.progress_rank,
            -option.lothos,
            option.below_band and not option.fire,
            -option.value,
            option.done / max(option.target, 1),
            _order(option),
        )
    return (
        not option.ready,
        option.troubled,
        not option.fire,
        option.outgrowing,
        option.ceiling,
        option.done / max(option.target, 1),
        _order(option),
    )


def heuristic(opts: list) -> Option | None:
    """The run a group of players would pick. See the module docstring."""
    if not opts:
        return None
    return min(opts, key=rank)


def heuristic_why(pick: Option) -> str:
    said = _heuristic_why(pick)
    if pick.troubled:
        said += "; every run left has cost the family (%s)" % pick.history
    return said


def _heuristic_why(pick: Option) -> str:
    if pick.capped and pick.lothos:
        return "%s %s, and the family needs him for Attunement to the Core (%s)" % (
            pick.place,
            LOTHOS_SAID[pick.lothos],
            pick.why,
        )
    if pick.capped and pick.progress_rank:
        return "%s advances the raid's progression: %s (%s)" % (
            pick.place,
            pick.progress,
            pick.why,
        )
    if pick.capped and pick.expected is not None:
        return (
            "%s gives the family the most expected upgrades of the dungeons "
            "it can reach, %.1f item levels a run over every member's slots%s%s (%s)"
            % (
                pick.place,
                pick.expected,
                ", with fire resistance: %s" % pick.fire if pick.fire else "",
                ", across a continent crossing" if pick.crossing else "",
                pick.why,
            )
        )
    if pick.fire:
        return (
            "%s drops a planned fire resistance piece for a tank: %s, and the "
            "weakest member %s (%s)"
            % (
                pick.place,
                pick.fire,
                "is ready for it" if pick.ready else "would be carried through",
                pick.why,
            )
        )
    return (
        "%s the weakest member %s, and the soonest outgrown of those the family is not already outgrowing (%s)"
        % (
            pick.place,
            "is ready for" if pick.ready else "would be carried through",
            pick.why,
        )
    )


# A FAMILY THAT FORMS NO RUN IS NOT HANDED ANOTHER DOOR (#1261). The stall
# breaker bars one door at a time (dungeonstall.HELD_SQL), so a family whose
# runs never form walks the planner down every door it can reach with no run
# started, while the quest job would have turned in work meanwhile. When the same
# family leaves a second door with no run formed since its last run, the door
# is not what holds it: the planner rests for UNFORMED_REST_HOURS from the
# newest leave and the family works its default job, then tries one door.
# An operator's order is never touched: the planner does not write those.
UNFORMED_LEAVES = 2
UNFORMED_REST_HOURS = 6


def unformed_rest(facts: Facts) -> str:
    """Why the planner queues no door now (see UNFORMED_LEAVES), or ""."""
    if not facts.unformed:
        return ""
    count, age = facts.unformed
    rest = UNFORMED_REST_HOURS * 3600 - int(age or 0)
    if int(count or 0) < UNFORMED_LEAVES or age is None or rest <= 0:
        return ""
    return (
        "the family left %d doors with no run formed since its last run, so "
        "the door is not what holds it; no door is planned for %.1f more "
        "hour(s) and the family works its default job" % (int(count), rest / 3600)
    )


# --- when to plan ------------------------------------------------------------


@dataclass(frozen=True)
class Due:
    """Why the planner should queue a run now ("" for not), and the entry to
    mark done first (0 for none)."""

    reason: str = ""
    finish: int = 0
    # A dry door (#1400) or a lower door at the cap (#3282) is retired even
    # when there is no replacement.
    finish_without_replacement: bool = False


def due(rows: list, leader: dict | None, level_rows: list, dry=None) -> Due:
    """Whether this family needs a planned run, from its pending queue rows.

    rows      the family's queued and active entries, in order, each with its
              `source` (campaignqueue.SELECT_PENDING_SQL)
    leader    the leader's roster row; its dungeon_runs_done counts the head
    level_rows  each member's level and map (campaignqueue.LEVEL_ROWS_SQL)

    Conservative on purpose: nothing is planned while any entry waits behind
    the head, or while the head (the operator's or a planned one) is short of
    its count. So an operator's order always runs first and to its end, and
    at most one planned entry is ever pending.
    """
    if not rows:
        return Due("the queue is empty")
    if len(rows) > 1:
        return Due()
    head = rows[0]
    if str(head.get("status")) != "active" or leader is None:
        return Due()
    done = leader.get("dungeon_runs_done")
    if done is not None and int(done) >= int(head.get("runs_wanted") or 0):
        return Due(
            "%s is done at %d of %d"
            % (
                council.keyword_place(str(head["keyword"])),
                int(done),
                int(head["runs_wanted"]),
            )
        )
    return _outgrown(head, level_rows, dry)


# How long an entry the overseer wrote itself has the family before the walk to
# Lothos Riftwaker may end it (#4714). The walk has as long
# (attunestep.HOLD_LIMIT_SECONDS), so the two take turns.
OWN_ENTRY_TURN_SECONDS = 7200


def yielding_entry(rows: list) -> int:
    """The entry that gives way to the walk to Lothos (#4714), or 0.

    The family's only entry, active for its turn, and written by the overseer:
    the planner, or the switch off an idle quest drive. Such an entry is
    replaced by the next plan, and one whose family never comes to its door
    kept the family from the attunement for as long as it stood. An
    operator's order never gives way, and neither does an entry whose age was
    not read. Whether a run is under way is the caller's to judge.
    """
    if len(rows or ()) != 1:
        return 0
    head = rows[0]
    if str(head.get("source") or "") not in (*PLANNED_SOURCES, IDLE_QUEST_SOURCE):
        return 0
    if str(head.get("status")) != "active":
        return 0
    if int(head.get("active_seconds") or 0) < OWN_ENTRY_TURN_SECONDS:
        return 0
    return int(head["id"])


def _planned_run(head: dict) -> Run | None:
    """The run of a planner's own entry; None for an operator's order, which
    runs to its count, and for a door the planner does not know."""
    if str(head.get("source") or "") not in PLANNED_SOURCES:
        return None
    return BY_KEYWORD.get(wing_of(str(head.get("keyword") or "")))


def _inside(run: Run, level_rows: list) -> bool:
    """Whether any member stands on `run`'s map: a run of it is under way."""
    return any(
        r.get("map_id") is not None and int(r["map_id"]) == run.map_id
        for r in level_rows
    )


def _outgrown(head: dict, level_rows: list, dry=None) -> Due:
    """An active planner entry the weakest member has outgrown ends early.

    Only the planner's own entries: an operator's order runs to its count.
    While the family levels the ceiling alone ends it. At the level cap an
    entry for a door whose band stops under the cap, queued before #3282,
    ends too, by the rule the plan now refuses that door by
    (`_outgrown_run`). It ends between runs, never during one: while a
    member stands on the door's map the entry runs on, and the next pass
    after the party is out ends it.
    """
    run = _planned_run(head)
    if run is None:
        return Due()
    weakest = [int(r.get("level") or 0) for r in level_rows if r.get("level")]
    if weakest and run.ceiling < min(weakest) < LEVEL_CAP:
        return Due(
            "the family has outgrown %s (the weakest is %d, it tops out at %d)"
            % (run.place, min(weakest), run.ceiling),
            finish=int(head["id"]),
        )
    if weakest and run.ceiling < LEVEL_CAP <= min(weakest):
        if _inside(run, level_rows):
            return Due()
        return Due(
            "the family has outgrown %s (every member is at the level cap of "
            "%d, it tops out at %d)" % (run.place, LEVEL_CAP, run.ceiling),
            finish=int(head["id"]),
            finish_without_replacement=True,
        )
    why = _dry(dry, run.keyword, min(weakest) if weakest else 0)
    if weakest and why:
        return Due(
            "%s is %s" % (run.place, why),
            finish=int(head["id"]),
            finish_without_replacement=True,
        )
    return Due()


# --- saying it ---------------------------------------------------------------


def entry_line(option: Option) -> str:
    return "%s, %d run%s" % (option.place, option.runs, "" if option.runs == 1 else "s")


def planned_line(option: Option, reason: str, chooser: str) -> str:
    """The log line for a written plan."""
    worth = ""
    if option.expected is not None:
        worth = "; %.1f expected item levels a run over every slot" % (option.expected)
    if option.fire:
        worth += "; fire resistance: %s" % option.fire
    if option.progress:
        worth += "; %s" % option.progress
    if option.fit:
        worth += "; %s" % option.fit
    return "queued %s (%s; %s done of %d%s; record: %s) because %s; chosen by %s" % (
        entry_line(option),
        option.why,
        option.done,
        option.target,
        worth,
        option.history,
        reason,
        chooser,
    )


def nothing_line(facts: Facts) -> str:
    """Why nothing could be planned, grouped by reason."""
    who, level = facts.weakest
    if not level:
        return "nobody's level can be read, so nothing is planned"
    grouped: dict = {}
    for keyword, why in sorted(refusals(facts).items()):
        grouped.setdefault(why.split(" - ")[0].split(":")[0], []).append(keyword)
    said = "; ".join("%s (%s)" % (why, ", ".join(k)) for why, k in grouped.items())
    return (
        "nothing to plan for a family whose weakest is %s at %d: every run is "
        "refused or done%s" % (who, level, (" - " + said) if said else "")
    )


# --- looking ahead -----------------------------------------------------------


def _after(facts: Facts, keyword: str, runs: int) -> Facts:
    """The facts once `runs` more runs of `keyword` are done: the count grows,
    its quests are handed in, and every member gains RUNS_PER_LEVEL's worth
    of levels, capped."""
    done = dict(facts.done)
    wing = wing_of(keyword)
    if wing:
        done[wing] = done.get(wing, 0) + int(runs)
    quests = facts.quests
    if quests is not None and wing:
        quests = dict(quests)
        quests[BY_KEYWORD[wing].zone] = 0
    gained = int(runs) // RUNS_PER_LEVEL
    rows = tuple(
        dict(r, level=min(int(r.get("level") or 0) + gained, LEVEL_CAP))
        for r in facts.level_rows
    )
    return replace(facts, done=done, quests=quests, level_rows=rows)


def sequence(facts: Facts, queued: list | None = None, count: int = LOOKAHEAD) -> list:
    """The planned entries after `queued` [(keyword, runs still to go)], as
    the heuristic would choose them: [(Option, weakest level at the time)].

    A forecast for the page and the report, not a commitment: Jev may choose
    differently when the time comes, and the family may level faster or
    slower than RUNS_PER_LEVEL says.
    """
    for keyword, runs in queued or []:
        facts = _after(facts, keyword, runs)
    out = []
    for _ in range(max(int(count), 0)):
        pick = heuristic(options(facts))
        if pick is None:
            break
        out.append((pick, facts.weakest[1]))
        facts = _after(facts, pick.keyword, pick.runs)
    return out


# The latest dungeon choice recorded for one family: what Jev said, what the
# heuristic said and why, which was carried out, and how long ago.
CHOICE_SQL = (
    "SELECT heuristic, heuristic_why, jev, confidence, probabilities, acted, "
    "status, item_name, TIMESTAMPDIFF(SECOND, created_at, NOW()) AS age_seconds "
    "FROM overseer_jev_judgment WHERE kind = %s AND subject = %s "
    "ORDER BY id DESC LIMIT 1"
)
CHOICE_KIND = "dungeon_choice"  # jev_choices.KIND_DUNGEON, which imports this


def _runner_up(row: dict, chosen: str) -> str:
    """ "; next Razorfen Kraul at 0.12" off the recorded probabilities."""
    try:
        probs = json.loads(str(row.get("probabilities") or "") or "{}")
    except ValueError:
        return ""
    others = sorted(
        ((float(p), k) for k, p in probs.items() if k != chosen), reverse=True
    )
    if not others:
        return ""
    p, keyword = others[0]
    return "; next %s at %.2f" % (council.keyword_place(keyword), p)


def choice_line(row: dict | None) -> str:
    """Jev's last dungeon choice for a family and its reasons, said; "" for
    none on record."""
    if not row:
        return ""
    heuristic = str(row.get("heuristic") or "")
    answer = str(row.get("jev") or "")
    acted = str(row.get("acted") or "")
    why = str(row.get("heuristic_why") or "")
    when = council.ago(row.get("age_seconds"))
    asked = str(row.get("item_name") or "")
    head = "Jev's last dungeon choice%s%s: " % (
        (", " + when) if when else "",
        (", asked because " + asked) if asked else "",
    )
    if not answer:
        return head + (
            "Jev gave no answer (%s), so the heuristic's %s was queued, because %s."
            % (row.get("status") or "no status", council.keyword_place(heuristic), why)
        )
    sure = "%.2f" % float(row.get("confidence") or 0.0)
    runner = _runner_up(row, answer)
    if acted == "both":
        return head + (
            "Jev chose %s (sure at %s%s), as the heuristic did, because %s. "
            "That was queued." % (council.keyword_place(answer), sure, runner, why)
        )
    if acted == "jev":
        return head + (
            "Jev chose %s (sure at %s%s) over the heuristic's %s, which it "
            "picked because %s. Jev's choice was queued."
            % (
                council.keyword_place(answer),
                sure,
                runner,
                council.keyword_place(heuristic),
                why,
            )
        )
    return head + (
        "Jev leaned to %s at %s%s, short of its floor, so the heuristic's %s was "
        "queued, because %s."
        % (
            council.keyword_place(answer),
            sure,
            runner,
            council.keyword_place(heuristic),
            why,
        )
    )


def page_view(
    queue_view: dict, facts: Facts | None, done: int | None, choice: dict | None = None
) -> dict:
    """The Dungeons tab's lines for one family: now, next planned, and the
    last dungeon choice Jev was asked for, with its reasons.

    `queue_view` is campaignqueue.view's; `done` the leader's run count;
    `choice` the CHOICE_SQL row, or None.
    """
    entries = list((queue_view or {}).get("entries") or [])
    if entries:
        head = entries[0]
        count = (
            "%d of %d" % (min(int(done), head["runs"]), head["runs"])
            if head["status"] == "active" and done is not None
            else "%d runs, starting" % head["runs"]
        )
        now = "Now: %s, %s." % (head["place"], count)
    else:
        now = "Now: no dungeon; the family quests."
    if len(entries) > 1:
        nxt = "Next: %s, %d runs, as queued." % (
            entries[1]["place"],
            entries[1]["runs"],
        )
    elif facts is None:
        nxt = ""
    else:
        queued = []
        if entries:
            head = entries[0]
            left = head["runs"] - (min(int(done or 0), head["runs"]))
            queued = [(head["keyword"], left)]
        ahead = sequence(facts, queued, count=1)
        if ahead:
            option, _level = ahead[0]
            nxt = "Next planned: %s (%s)." % (entry_line(option), option.why)
        else:
            nxt = "Next planned: nothing in range on this continent, so the family quests."
    return {
        "now": now,
        "next": nxt,
        "line": " ".join(p for p in (now, nxt) if p),
        "jev": choice_line(choice),
    }


def portal_coverage() -> set:
    """Every portal keyword the planner sends a family through or counts."""
    return set(BY_KEYWORD) | set(ALTERNATES)


# Source tag for jobs or queue entries written when a level-60 family's quest
# drive stands idle with no target (quadseven/wow-overseer#3829).
IDLE_QUEST_SOURCE = "overseer:idle-quest"

# Level-60 dungeon doors (Dire Maul, Blackrock Depths, Scholomance, Lower
# Blackrock Spire, Stratholme) that a capped family can run.
CAP_DOORS = frozenset(run.keyword for run in RUNS if run.ceiling >= LEVEL_CAP)


@dataclass(frozen=True)
class IdleQuestSwitch:
    """Productive level-60 job for a capped family stuck on job=quest with no
    quest target (quadseven/wow-overseer#3829).

    `job` is '' when the family keeps its current job. Otherwise `kind` is
    'dungeon' or 'gather', `job` is the writable job string, `keyword` and
    `runs` describe a dungeon campaign entry, and `why` explains the switch in
    one line.
    """

    kind: str = ""
    job: str = ""
    keyword: str = ""
    runs: int = 0
    why: str = ""


def empty_quest_drive(intent: dict | None) -> bool:
    """Whether `intent` (a row of overseer_family_intent) shows the quest drive
    active with no target ('Working its quests, waiting for to get there')."""
    if not intent:
        return False
    kind = str(intent.get("current_kind") or "").strip().lower()
    target = str(intent.get("current_target") or "").strip()
    return kind == jobs.DEFAULT and not target


def idle_quest_switch(
    job: str,
    level_rows: list,
    intent: dict | None,
    *,
    dungeon_options: list | None = None,
    gather_job: str = "",
    gather_why: str = "",
    held_order: bool = False,
) -> IdleQuestSwitch:
    """Hand a level-60 family off an empty quest drive (wow-overseer#3829).

    Only acts when the family is on `quest` (or empty default), every member is
    at `LEVEL_CAP`, and `overseer_family_intent` shows `current_kind='quest'`
    with an empty `current_target`. Priority order:

      1. the family's level-60 dungeon campaign (Dire Maul, Blackrock Depths,
         Scholomance, Lower Blackrock Spire, Stratholme);
      2. gathering for its crafters (`farm:<trade>` or `farm:<item>`).

    A held dungeon order is already the next campaign, so no new door is
    chosen while its retry clock runs.
    """
    standing = str(job or "").strip().lower()
    if standing not in ("", jobs.DEFAULT):
        return IdleQuestSwitch()
    levels = [
        int(row["level"]) for row in (level_rows or ()) if row.get("level") is not None
    ]
    if not levels or min(levels) < LEVEL_CAP:
        return IdleQuestSwitch()
    if not empty_quest_drive(intent):
        return IdleQuestSwitch()

    cap_opts = [
        opt
        for opt in (() if held_order else (dungeon_options or ()))
        if opt.keyword in CAP_DOORS and jobs.dungeon_job(opt.keyword) is not None
    ]
    pick = heuristic(cap_opts)
    if pick is not None:
        djob = jobs.dungeon_job(pick.keyword)
        return IdleQuestSwitch(
            kind="dungeon",
            job=djob,
            keyword=pick.keyword,
            runs=int(pick.runs or AT_CAP_RUNS),
            why=(
                "level-%d family on job=quest with no quest target; "
                "switching to dungeon campaign %s (%s)" % (LEVEL_CAP, pick.place, djob)
            ),
        )

    farm = jobs.farm_order(gather_job)
    if farm is not None:
        detail = " (%s)" % gather_why if gather_why else ""
        absence = (
            "a held dungeon order awaiting retry"
            if held_order
            else "no level-%d dungeon door ready" % LEVEL_CAP
        )
        return IdleQuestSwitch(
            kind="gather",
            job=farm,
            why=(
                "level-%d family on job=quest with no quest target and %s; "
                "switching to gathering %s%s" % (LEVEL_CAP, absence, farm, detail)
            ),
        )

    return IdleQuestSwitch()
