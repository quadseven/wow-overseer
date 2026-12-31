"""The guild social layer: members ask in guild chat, guildmates answer (#568, #569).

WHY THIS EXISTS. Decided in #521: nothing in a guild is assigned like a unit.
A member with a real need says so in guild chat ("Anyone up for The Deadmines?
Need a tank and a healer. Hoping for Cape of the Black Baron."), guildmates who
are free and would gain answer yes in chat, and the coordinator only turns an
ask and its yeses into a group. guildrun.py keeps the doors, the level fit, the
coverage and shield gates, the finder row and the learning record; this module
replaces only its picking of members.

WHO ASKS. A free member (guildrun.why_not, and not mid-job) with a real need at
a door that fits its own level and its guild's side (guildrun.fitting_doors over
GUILD_DOORS): a boss drop it can use now that scores higher for its spec than
what it wears (gearscore, gated by recap.verdict for class, proficiency, armor
grade and required level), a pre-raid best-in-slot pick above all, or a quest
for that dungeon in its log. One open ask per member, ASK_MINUTES to live,
ASK_COOLDOWN_MINUTES before an ask that came to nothing is asked again (and
ASK_REPEAT_COOLDOWN_MINUTES, #1636, before the SAME member asks for the SAME
door again), and the existing rest after a run (guildrun's resting set). At
most MAX_OPEN_ASKS_PER_GUILD asks are open in a guild, one new one a pass,
and none while every group the realm may run is already out or waiting. An
ask nobody answered expires silently: no line is said for it (#1636).

THE DOOR'S RECORD AND JEV (#584). A member never asks for a door that is failing
for the shape of group its guild can seat now (a real tank or not, a real healer
or not; guildrun.shape_records, the runs the finder turned away counted). When
it could ask for more than one door, Jev chooses which (choose_door) at
guildrun's floor; below it the best need's door stands.

A DOOR THE GUILD KEEPS LOSING RESTS (#4457). After costly losses in a row a door
is left out of what the guild's members may ask for, for a bounded time
(guildrun.GuildDoor, the numbers and their reason). It only leaves the list: need
still orders the doors that are left, and the door's own need is asked for again
when the rest ends. A resting door is still asked for when nobody free near the
asker's level needs another. The post says which record it passed over.

The families' campaigns post too: when a family's queue starts a dungeon, its
head says so in guild chat once. The campaign itself runs exactly as before
(the family is its own group), so that ask is recorded as ran at once, with
no guild run behind it.

WHO ANSWERS. A free member of the same guild, not the asker, not asking itself
and not already counted on another ask, whose answer is worth more than what it
is doing now:

  need   the door fits its level, within BAND_SPREAD of the asker, and it
         would gain there (an upgrade, a quest, or simply its XP band);
  help   up to HELPER_LEVELS above the door's ceiling, at most MAX_HELPERS a
         group, for goodwill and guild standing.

  worth  NEED_UPGRADE (+ PRERAID_BONUS), NEED_QUEST or XP_BAND, or HELP; less
         what it is doing (QUESTING out in the world, nothing in a capital);
         less the travel to the door (YARDS_PER_POINT on its own continent,
         OTHER_CONTINENT across the sea). Far away usually means no.

A seat comes from the tree it plays (raidroles): a tank or healer seat only to
a member that passes guildrun.tank_ready or guildrun.covered, and stands at or
over the level of the door's bosses (guildrun.carries; a tank or healer under
it neither asks for that door nor answers for its seat). A member whose seat
is taken answers as damage. At most ANSWERS_PER_PASS answers an ask a
pass, so yeses trickle in the way people type them.

FORMING (#569). When an ask's yeses seat a tank, a healer and three damage
dealers with the asker, the group is those members and nobody else, the tank
leads, and the run row and a chat line credit the proposer ("Auren's Deadmines
group is heading in"). A member no longer free withdraws; a surplus yes is
declined. Nothing here seats anyone who did not say yes.

A DOOR OPENER BESIDE THE CORE FRAGMENT'S SEEKER (#4101). The fragment lies
behind Blackrock Depths' Shadowforge gates, so an ask there with a member on
Attunement to the Core in its party draws a yes from a free guildmate who opens
them (guildrun.opens_lock), in a damage seat. With none free the run goes
anyway, and Formation.opener says so.

PURE: rows in, a Pass out. The bridge reads, writes the rows and the chat lines,
and writes the finder row exactly as the old coordinator did.
"""

from __future__ import annotations

import collections
import json
import math
import os
import zlib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

import armory
import campaignplan
import classquest
import fireplan
import gearscore
import gearupgrades
import guildrun
import guildsaid
import jev
import preraid
import raidroles
import recap

ENV_SWITCH = "GUILD_SOCIAL"
SOURCE = "overseer:guildsocial"

# --- pacing -------------------------------------------------------------------

ASK_MINUTES = 10
# A filled ask waits for the realm's run spacing; it is given this much longer.
FILLED_GRACE_MINUTES = 10
ASK_COOLDOWN_MINUTES = 15
# THE SAME DOOR STAYS QUIET FOR HOURS (#1636). The 15 minutes above bar a
# member from asking for anything right after an ask came to nothing; this
# longer, per-(member, door) bar is what stops the cycle a reader watched in
# the guild feed: ask, lapse, the identical ask again minutes later. It is
# keyed on the INTENT (asker, door), in the spirit of chat.py's say-once, so
# no rewording of the same ask gets around it. Four hours is longer than a
# viewing sitting and shorter than a day: tomorrow the need is news again.
ASK_REPEAT_COOLDOWN_MINUTES = 240
# How far back the bridge reads ended asks: far enough for the longest bar
# above to see the asks that carry it.
ASKS_READ_MINUTES = max(ASK_COOLDOWN_MINUTES, ASK_REPEAT_COOLDOWN_MINUTES)
# MANY GROUPS AT ONCE (operator, 2026-10-05: "let all groups run stuff at the
# same time") set this to 8, and the guild channel became mostly LFG posts
# cycling. Three (#1636) still lets a guild of 40 to 50 free members form
# groups in parallel - a formed ask leaves the open set at once - without
# the channel reading as a noticeboard.
MAX_OPEN_ASKS_PER_GUILD = 3
NEW_ASKS_PER_PASS = 2

# LEVELLING SEATS ASK FIRST. A guild holds MAX_OPEN_ASKS_PER_GUILD asks and a
# freed slot goes to whoever asks next. Ranked by gear need alone, a member at
# level 50 or more (a pre-raid pick above all) took a slot it could seldom fill:
# the order's seats at 50 and over have few partners in a door for 50 to 60, and
# nobody under 50 can answer. Measured over 24 hours on the dev realm: the
# guilds' open asks averaged 3.0 and 3.3 (every slot always taken); 337 of 883
# asks came from members at 50 or more and formed 7 runs (2.1 percent), 297 came
# from raid seats under 50 and formed 75 (25.3 percent). A seat that has levels
# to gain asks before other members under the gate, with approved healer seats
# first within that group. Gear need ranks within a tier as before. A member
# under the gate keeps that tier only while its guild has ASKER_COMPANY_MIN
# members, itself included, who could come now; else it stands in tier 3 with
# everyone else and its need decides. Random bots are not guildmates and do
# not count. SEATS_LEVEL_FIRST=off restores the old order.
SEATS_LEVEL_FIRST_ENV = "SEATS_LEVEL_FIRST"
# A levelling ask asks first only while its guild could fill a dungeon group
# around it: five members within the spread, itself included.
ASKER_COMPANY_MIN = 5
# The Molten Core order's gate: every seat at 50 or more.
ORDER_LEVEL_GATE = 50
ANSWERS_PER_PASS = 4

# --- who may answer -----------------------------------------------------------

MAX_HELPERS = 2
MAX_CARRIERS = 1
HELPER_LEVELS = 10

# --- what an answer is worth --------------------------------------------------

NEED_UPGRADE = 3.0
PRERAID_BONUS = 1.0
NEED_QUEST = 2.5
# A passenger for a rare node: over XP_BAND, under NEED_UPGRADE (memberloop.py).
NEED_NODE = 2.5
XP_BAND = 2.0
HELP = 1.5
CARRY = 2.0
QUESTING = 1.0
YARDS_PER_POINT = 1500.0
OTHER_CONTINENT = 2.5
MAX_TRAVEL = 4.0
# A drop is an upgrade when it scores this much over what it replaces.
MIN_GAIN_SHARE = 0.1

# Capitals: a member standing in one is idle, so its time is worth nothing.
# Stormwind, Ironforge, Darnassus, Orgrimmar, Thunder Bluff, Undercity,
# Silvermoon, the Exodar.
CAPITAL_ZONES = frozenset({1519, 1537, 1657, 1637, 1638, 1497, 3487, 3557})

TANK, HEALER, DPS = "tank", "healer", "dps"
SEATS = (TANK, HEALER, DPS, DPS, DPS)
NEED, HELPS, CARRIES = "need", "help", "carry"
# A random bot from outside the guild who answered the asker's call in
# LookingForGroup for a tank or a healer (guildpug.py, #591).
PUG = "pug"

# Ask and answer states, as the tables hold them.
OPEN, FILLED, RAN, EXPIRED, CANCELLED = "open", "filled", "ran", "expired", "cancelled"
YES, SEATED, DECLINED, WITHDRAWN = "yes", "seated", "declined", "withdrawn"
LIVE_ASKS = (OPEN, FILLED)
# Why a member is held that passes in a moment: an ask or a yes waits it out
# rather than closing over it.
PASSING = frozenset({"in combat"})
# The hold the bridge sets for a member on a guild job (bridge._ON_A_GUILD_JOB).
# Its own ask waits the walk out too (the walk is one of the guild jobs pass's
# own steps, and the ask forms as soon as the walk ends), so a member that takes
# an errand while its ask stands does not lose the ask with it.
ON_A_GUILD_JOB = "on a guild job"

KIND_DUNGEON = "dungeon"
KIND_DEATHLOOP = "deathloop"

ASK_TABLE_SQL = (
    "CREATE TABLE IF NOT EXISTS overseer_guild_ask ("
    " id INT NOT NULL AUTO_INCREMENT,"
    " guild VARCHAR(32) NOT NULL,"
    " asker VARCHAR(12) NOT NULL,"
    " kind ENUM('dungeon','quest','battleground','deathloop') NOT NULL,"
    " target VARCHAR(64) NOT NULL,"
    " target_label VARCHAR(96) NOT NULL DEFAULT '',"
    " roles_needed VARCHAR(32) NOT NULL DEFAULT '',"
    " reason VARCHAR(160) NOT NULL DEFAULT '',"
    " said VARCHAR(255) NOT NULL DEFAULT '',"
    " created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,"
    " expires_at DATETIME NOT NULL,"
    " state ENUM('open','filled','ran','expired','cancelled') NOT NULL"
    " DEFAULT 'open',"
    " run_id INT NULL DEFAULT NULL,"
    " PRIMARY KEY (id), KEY idx_state (state), KEY idx_created (created_at),"
    " KEY idx_guild (guild, created_at),"
    " KEY idx_asker (asker, created_at)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"
)

ANSWER_TABLE_SQL = (
    "CREATE TABLE IF NOT EXISTS overseer_guild_answer ("
    " id INT NOT NULL AUTO_INCREMENT,"
    " ask_id INT NOT NULL,"
    " member VARCHAR(12) NOT NULL,"
    " role ENUM('tank','healer','dps') NOT NULL,"
    " stance ENUM('need','help','carry','pug') NOT NULL,"
    " said VARCHAR(255) NOT NULL DEFAULT '',"
    " created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,"
    " state ENUM('yes','seated','declined','withdrawn') NOT NULL DEFAULT 'yes',"
    " PRIMARY KEY (id), KEY idx_ask (ask_id), KEY idx_member (member, state)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"
)
ASK_KIND_SQL = (
    "ALTER TABLE overseer_guild_ask "
    "MODIFY COLUMN kind ENUM('dungeon','quest','battleground','deathloop') NOT NULL"
)
ANSWER_STANCE_SQL = (
    "ALTER TABLE overseer_guild_answer "
    "MODIFY COLUMN stance ENUM('need','help','carry','pug') NOT NULL"
)

# The asks still in play, and every ask made within the cooldown (for "one
# open ask per member" and "not again so soon").
ASKS_SQL = (
    "SELECT id, guild, asker, kind, target, target_label, roles_needed, reason, "
    "said, created_at, expires_at, state, run_id FROM overseer_guild_ask "
    "WHERE state IN ('open', 'filled') UNION "
    "SELECT id, guild, asker, kind, target, target_label, roles_needed, reason, "
    "said, created_at, expires_at, state, run_id FROM overseer_guild_ask "
    "WHERE created_at > NOW() - INTERVAL %s MINUTE ORDER BY id"
)
ANSWERS_SQL = (
    "SELECT id, ask_id, member, role, stance, said, state, created_at "
    "FROM overseer_guild_answer "
    "WHERE ask_id IN ({holes}) ORDER BY id"
)
INSERT_ASK_SQL = (
    "INSERT INTO overseer_guild_ask (guild, asker, kind, target, target_label, "
    "roles_needed, reason, said, created_at, expires_at, state) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW() + INTERVAL %s MINUTE, %s)"
)
INSERT_ANSWER_SQL = (
    "INSERT INTO overseer_guild_answer (ask_id, member, role, stance, said, "
    "created_at, state) VALUES (%s, %s, %s, %s, %s, NOW(), 'yes')"
)
# Guarded on the states it moves from, so a pass that read an older table
# cannot revive an ask another pass already closed.
ASK_STATE_SQL = (
    "UPDATE overseer_guild_ask SET state = %s WHERE id = %s "
    "AND state IN ('open', 'filled')"
)
ASK_RAN_SQL = (
    "UPDATE overseer_guild_ask SET state = 'ran', run_id = %s WHERE id = %s "
    "AND state IN ('open', 'filled')"
)
ANSWER_STATE_SQL = (
    "UPDATE overseer_guild_answer SET state = %s WHERE id = %s AND state = 'yes'"
)
# The step that stopped a class quest ask's party (classask.stopped).
ASK_REASON_SQL = "UPDATE overseer_guild_ask SET reason = %s WHERE id = %s"

# What each member wears, with the stats gearscore reads and the columns
# recap.verdict reads.
_ITEM_COLUMNS = (
    "it.name AS item_name, it.Quality AS quality, it.ItemLevel AS item_level, "
    "it.RequiredLevel AS required_level, it.AllowableClass AS allowable_class, "
    "it.class, it.subclass, it.InventoryType AS inventory_type, it.armor, it.block, "
    "it.delay, it.dmg_min1, it.dmg_max1, it.holy_res, it.fire_res, it.nature_res, "
    "it.frost_res, it.shadow_res, it.arcane_res, "
    + ", ".join("it.stat_type%d, it.stat_value%d" % (n, n) for n in range(1, 11))
)
WORN_SQL = (
    # S608: _ITEM_COLUMNS is a constant column list; every value is bound.
    "SELECT c.name, ci.slot, ii.itemEntry AS entry, " + _ITEM_COLUMNS + " "  # noqa: S608
    "FROM characters c JOIN character_inventory ci ON ci.guid = c.guid "
    "AND ci.bag = 0 AND ci.slot < 19 JOIN item_instance ii ON ii.guid = ci.item "
    "LEFT JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE c.name IN ({holes})"
)
SKILLS_SQL = (
    "SELECT c.name, cs.skill, cs.value FROM characters c "
    "JOIN character_skills cs ON cs.guid = c.guid WHERE c.name IN ({holes})"
)
# A dungeon quest in the log, not yet complete (status 3): QuestSortID is the
# dungeon's own zone (campaignplan.Run.zone).
# THE CORE FRAGMENT (#4101). A member holding Attunement to the Core (either
# of the core's rows, preraid.ATTUNEMENT_QUESTS) at status 3, incomplete, has
# not yet looted the Core Fragment, which drops only inside Blackrock Depths.
# The quest is read whatever zone the world files it under. needs_for keeps
# these rows out of its per-door quest needs, and attunement_need makes the
# need at ATTUNEMENT_DOOR.
ATTUNEMENT_QUESTS = tuple(int(q) for q in preraid.ATTUNEMENT_QUESTS)
ATTUNEMENT_DOOR = "blackrock-depths"
QUESTS_SQL = (
    "SELECT c.name, q.ID AS quest, q.LogTitle AS title, q.QuestSortID AS zone, "
    "COALESCE(a.AllowableClasses, 0) AS allowable_classes "
    "FROM character_queststatus s JOIN characters c ON c.guid = s.guid "
    "JOIN acore_world.quest_template q ON q.ID = s.quest "
    "LEFT JOIN acore_world.quest_template_addon a ON a.ID = q.ID "
    "WHERE s.status = 3 AND c.name IN ({holes}) AND (q.QuestSortID IN ({zones}) "
    "OR q.ID IN (%s))" % ", ".join(str(q) for q in ATTUNEMENT_QUESTS)  # noqa: S608 - ATTUNEMENT_QUESTS is a tuple of integer constants
)
# The bosses of each door's map, and their loot (map_server's dungeon plan
# reads, narrowed to green and better). The world does not change under a
# running bridge, so these are read once.
ENCOUNTERS_SQL = (
    "SELECT DISTINCT cr.map AS map_id, ie.creditEntry AS creature, ct.name "
    "FROM acore_world.instance_encounters ie "
    "JOIN acore_world.creature_template ct ON ct.entry = ie.creditEntry "
    "JOIN acore_world.creature cr ON cr.id = ie.creditEntry "
    "WHERE ie.creditType = 0 AND cr.map IN ({holes})"
)
LOOT_SQL = (
    # S608: _ITEM_COLUMNS is a constant column list; every value is bound.
    "SELECT clt.Item, ct.entry AS creature, " + _ITEM_COLUMNS + " "  # noqa: S608
    "FROM acore_world.creature_loot_template clt "
    "JOIN acore_world.creature_template ct ON ct.lootid = clt.Entry "
    "JOIN acore_world.item_template it ON it.entry = clt.Item "
    "WHERE clt.Reference = 0 AND it.Quality >= 2 AND ct.entry IN "
    "(SELECT DISTINCT id FROM acore_world.creature WHERE map IN ({holes})) "
    "AND ct.entry IN (SELECT creditEntry FROM acore_world.instance_encounters "
    "WHERE creditType = 0)"
)
# Loot of the dungeon-source NPCs the gear lists name (data/bis/items.json
# `sources[].npcs`), which instance_encounters never credits: Spellweaver's
# Turban, Diana's Pearl Necklace, Briarwood Reed and the other named upgrade
# targets drop from trash and mid-bosses the encounter read leaves out (#2208).
# One hop of reference loot is included, the same hop _GUILD_ITEM_SET_SQL
# takes. The item book already named the piece, so Quality is not filtered
# here. `npc_holes` is the bound creature-entry list.
_SOURCE_ITEM_COLUMNS = (
    "it.name AS item_name, it.Quality AS quality, it.ItemLevel AS item_level, "
    "it.RequiredLevel AS required_level, it.AllowableClass AS allowable_class, "
    "it.class, it.subclass, it.InventoryType AS inventory_type, it.armor, "
    "it.block, it.delay, it.dmg_min1, it.dmg_max1, it.holy_res, it.fire_res, "
    "it.nature_res, it.frost_res, it.shadow_res, it.arcane_res, "
    + ", ".join("it.stat_type%d, it.stat_value%d" % (n, n) for n in range(1, 11))
)
SOURCE_LOOT_SQL = (
    # S608: the column lists are constants; the npc list is bound.
    "SELECT clt.Item AS Item, ct.entry AS creature, " + _SOURCE_ITEM_COLUMNS + " "  # noqa: S608
    "FROM acore_world.creature_loot_template clt "
    "JOIN acore_world.creature_template ct ON ct.lootid = clt.Entry "
    "JOIN acore_world.item_template it ON it.entry = clt.Item "
    "WHERE clt.Reference = 0 AND ct.entry IN ({npc_holes}) "
    "UNION ALL "
    "SELECT r.Item AS Item, ct.entry AS creature, " + _SOURCE_ITEM_COLUMNS + " "  # noqa: S608
    "FROM acore_world.creature_loot_template clt "
    "JOIN acore_world.reference_loot_template r "
    "  ON r.Entry = clt.Reference AND r.Reference = 0 "
    "JOIN acore_world.creature_template ct ON ct.lootid = clt.Entry "
    "JOIN acore_world.item_template it ON it.entry = r.Item "
    "WHERE clt.Reference <> 0 AND ct.entry IN ({npc_holes})"
)
# The families' campaigns: the dungeon each queue is running now, and since
# when, so the head says so once per start.
CAMPAIGNS_SQL = (
    "SELECT q.family, q.keyword, q.started_at, g.name AS guild_name, "
    "(SELECT COUNT(*) FROM overseer_roster r "
    "WHERE r.family = q.family COLLATE utf8mb4_unicode_ci "
    "AND r.enabled = 1) AS size FROM overseer_dungeon_queue q "
    "JOIN characters c ON c.name = q.family "
    "JOIN guild_member gm ON gm.guid = c.guid JOIN guild g ON g.guildid = gm.guildid "
    "WHERE q.status = 'active' AND q.started_at IS NOT NULL"
)


def enabled(environ=None) -> bool:
    """On unless GUILD_SOCIAL says off. Off, the old coordinator picks."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


# --- the rows ---------------------------------------------------------------------


@dataclass(frozen=True)
class Ask:
    """One overseer_guild_ask row."""

    id: int
    guild: str
    asker: str
    kind: str
    target: str
    target_label: str
    roles_needed: tuple
    reason: str
    said: str
    created_at: object
    expires_at: object
    state: str
    run_id: int | None = None


@dataclass(frozen=True)
class Answer:
    """One overseer_guild_answer row."""

    id: int
    ask_id: int
    member: str
    role: str
    stance: str
    said: str
    state: str
    created_at: object = None


def roles_text(roles) -> str:
    return ",".join(roles)


def roles_of(text) -> tuple:
    return tuple(r for r in (p.strip() for p in str(text or "").split(",")) if r)


def ask_from_row(row: dict) -> Ask:
    return Ask(
        id=int(row["id"]),
        guild=str(row.get("guild") or ""),
        asker=str(row.get("asker") or ""),
        kind=str(row.get("kind") or KIND_DUNGEON),
        target=str(row.get("target") or ""),
        target_label=str(row.get("target_label") or ""),
        roles_needed=roles_of(row.get("roles_needed")),
        reason=str(row.get("reason") or ""),
        said=str(row.get("said") or ""),
        created_at=row.get("created_at"),
        expires_at=row.get("expires_at"),
        state=str(row.get("state") or OPEN),
        run_id=None if row.get("run_id") is None else int(row["run_id"]),
    )


def answer_from_row(row: dict) -> Answer:
    return Answer(
        id=int(row["id"]),
        ask_id=int(row["ask_id"]),
        member=str(row.get("member") or ""),
        role=str(row.get("role") or DPS),
        stance=str(row.get("stance") or NEED),
        said=str(row.get("said") or ""),
        state=str(row.get("state") or YES),
        created_at=row.get("created_at"),
    )


# --- what a member would gain at a door ----------------------------------------------


@dataclass(frozen=True)
class Need:
    """Something a member would gain at a door: a drop, or a quest."""

    member: str
    keyword: str
    item: str
    entry: int = 0
    gain: float = 0.0
    preraid: bool = False
    slot: str = ""
    quest: int = 0
    # A rare gathering node at the door (memberloop.py): the member rides along
    # for it. It scores no gain; NEED_NODE is its worth.
    node: bool = False
    # The Core Fragment for the member's Attunement to the Core (#4101).
    attunement: bool = False
    # A class quest that needs this dungeon (#4863): exempt from the 24h
    # bad-record door cap beside attunement.
    class_quest: bool = False
    # A proved Molten Core fire-resistance drop for a tank or healer seat (#4750).
    fire_gear: bool = False

    @property
    def exempt_bad_record(self) -> bool:
        return self.attunement or self.class_quest

    @property
    def rank(self) -> tuple:
        """Best first: the Core Fragment, a class quest, a fire-resistance
        piece, a pre-raid pick, then a drop by its gain, then a quest."""
        return (
            not self.attunement,
            not self.class_quest,
            not self.fire_gear,
            not self.preraid,
            self.quest != 0,
            -self.gain,
            self.keyword,
            self.item,
        )


@dataclass(frozen=True)
class Mate:
    """One guild member as the social layer sees it."""

    member: guildrun.Member
    x: float | None = None
    y: float | None = None
    # recap.family_members' dict: by_slot, armour_grade, skills.
    gear: dict = field(default_factory=dict)
    # Whether this random bot has finished a death knight's starting quests
    # (13188, 13189); None when the row did not carry the read.
    first_quests_done: bool | None = None

    @property
    def name(self) -> str:
        return self.member.name


def gear_by_name(member_rows: list, worn_rows: list, skill_rows: list) -> dict:
    """name -> recap's member dict (by_slot, armour_grade, skills) for
    every member row (_GUILD_RUN_MEMBERS_SQL), from WORN_SQL and SKILLS_SQL."""
    chars = [
        {"name": r["name"], "level": r.get("level"), "class": r.get("class_id")}
        for r in member_rows
        if r.get("name")
    ]
    names = [c["name"] for c in chars]
    return {
        m["name"]: m for m in recap.family_members(chars, worn_rows, names, skill_rows)
    }


def quests_by_name(rows: list) -> dict:
    """name -> [(quest id, title, zone, allowable_classes)] from QUESTS_SQL rows."""
    out: dict = {}
    for row in rows:
        out.setdefault(str(row["name"]), []).append(
            (
                int(row["quest"]),
                str(row.get("title") or ""),
                int(row.get("zone") or 0),
                int(row.get("allowable_classes") or 0),
            )
        )
    return out


def _is_class_quest(zone: int, allowable_classes: int) -> bool:
    """Whether a quest is restricted to one class (classquest's own rule)."""
    return (
        int(allowable_classes) in classquest.SINGLE_CLASS_MASKS
        or int(zone) in classquest.CLASS_OF_SORT
    )


def mate_from_row(row: dict, gear: dict | None = None) -> Mate | None:
    member = guildrun.member_from_row(row)
    if member is None:
        return None

    def coord(key):
        value = row.get(key)
        try:
            return None if value is None else float(value)
        except (TypeError, ValueError):
            return None

    first_quests_done = row.get("first_quests_done")
    return Mate(
        member=member,
        x=coord("pos_x"),
        y=coord("pos_y"),
        gear=gear or {},
        first_quests_done=(
            None if first_quests_done is None else bool(first_quests_done)
        ),
    )


def spec_of(member: guildrun.Member) -> str | None:
    spec, _note = gearupgrades.choose_spec(
        guildrun.raidroles_class_name(member.class_id), member.played_tree or None
    )
    return spec


def _preraid_ids(spec: str | None) -> frozenset:
    if not spec:
        return frozenset()
    lists = gearscore.load_spec(spec)["lists"].get("preraid", {}).get("slots", {})
    return frozenset(int(i) for entries in lists.values() for i in entries)


# Weapon inventory types -> the gearscore slot whose weapon DPS weight applies.
_WEAPON_SLOT = {13: "main_hand", 21: "main_hand", 17: "two_hand", 22: "off_hand"}
_WEAPON_SLOT.update({15: "ranged", 25: "ranged", 26: "ranged", 28: "ranged"})
_SLOT_WORDS = {
    0: "head",
    1: "neck",
    2: "shoulders",
    4: "chest",
    5: "belt",
    6: "legs",
    7: "boots",
    8: "bracers",
    9: "gloves",
    10: "ring",
    11: "ring",
    12: "trinket",
    13: "trinket",
    14: "cloak",
    15: "weapon",
    16: "off hand",
    17: "ranged slot",
}
_USABLE = (recap.UPGRADE, recap.EMPTY, recap.SIDEGRADE, recap.WORSE)


def drop_gain(drop: dict, gear: dict, spec: str, level: int) -> tuple:
    """(gain, slot index) for a drop against what is worn, by the spec's
    score; (0.0, None) when the member cannot use it now (recap.verdict)."""
    who = dict(gear)
    who.setdefault("name", "")
    who.setdefault("by_slot", {})
    verdict = recap.verdict(drop, who)
    if verdict.get("verdict") not in _USABLE:
        return 0.0, None
    slots = recap.slots_for(drop.get("inventory_type"))
    key = _WEAPON_SLOT.get(int(drop.get("inventory_type") or 0), "")
    new = gearscore.score(gearscore.stats_from_row(drop), spec, level, key)
    weakest = None
    for index in slots:
        row = who["by_slot"].get(index)
        old = (
            0.0
            if row is None
            else gearscore.score(gearscore.stats_from_row(row), spec, level, key)
        )
        if weakest is None or old < weakest[0]:
            weakest = (old, index)
    if weakest is None:
        return 0.0, None
    old, index = weakest
    if new <= 0 or new <= old * (1.0 + MIN_GAIN_SHARE):
        return 0.0, None
    return new - old, index


def index_drops(encounter_rows: list, loot_rows: list) -> dict:
    """map id -> [(loot row, boss name)], each item once per wing: wings share a
    map id, and a door serves only its own wing's drops (_drops_at, #3532)."""
    boss_name: dict = {}
    bosses_on: dict = {}
    for row in encounter_rows:
        creature = int(row["creature"])
        boss_name[creature] = str(row.get("name") or "")
        bosses_on.setdefault(int(row["map_id"]), set()).add(creature)
    loot: dict = {}
    for row in loot_rows:
        loot.setdefault(int(row["creature"]), []).append(row)
    out: dict = {}
    for map_id, creatures in bosses_on.items():
        seen = set()
        for creature in sorted(creatures):
            wing = _wing_of(map_id, creature)
            for row in loot.get(creature, []):
                item = int(row.get("Item") or 0)
                if (wing, item) in seen:
                    continue
                seen.add((wing, item))
                out.setdefault(map_id, []).append((row, boss_name[creature]))
    return out


def source_encounter_rows(items: dict) -> list:
    """Synthetic encounter rows for every dungeon-source NPC in the item book.

    `items` is data/bis/items.json's `items` map. Each `sources` entry of
    type dungeon names a map and the NPCs that drop the piece; those NPCs are
    not instance_encounters credit entries, so ENCOUNTERS_SQL never sees them
    and their loot never reaches needs_for (#2208). One row per (map, npc);
    the display name is the piece the list named, which is what the need
    line says anyway.
    """
    out: list = []
    seen: set = set()
    for entry, item in sorted((items or {}).items(), key=lambda kv: int(kv[0])):
        name = str(item.get("name") or ("item %s" % entry))
        for source in item.get("sources") or ():
            if str(source.get("type") or "") != "dungeon":
                continue
            map_id = int(source.get("map") or 0)
            for npc in source.get("npcs") or ():
                try:
                    creature = int(npc)
                except (TypeError, ValueError):
                    continue
                key = (map_id, creature)
                if map_id and creature and key not in seen:
                    seen.add(key)
                    out.append({"map_id": map_id, "creature": creature, "name": name})
    return out


def source_npc_entries(items: dict) -> list:
    """The creature entries of source_encounter_rows, sorted, for the SQL."""
    return sorted({int(row["creature"]) for row in source_encounter_rows(items)})


def _wing_of(map_id: int, creature: int) -> str | None:
    """The door keyword whose wing a boss stands in (preraid.WING_BOSSES), None
    on a map with one door or for a boss that table does not list."""
    for keyword, bosses in preraid.WING_BOSSES.get(map_id, {}).items():
        if creature in bosses:
            return keyword
    return None


def _drops_at(door, drops_by_map: dict) -> list:
    """The drops reachable through this door: its map's, less another wing's.
    A boss in no listed wing stays credited to every door of its map."""
    return [
        (row, boss)
        for row, boss in drops_by_map.get(door.map_id, [])
        if _wing_of(door.map_id, int(row.get("creature") or 0)) in (None, door.keyword)
    ]


def level_doors(level: int, all_doors: list, faction: str) -> list:
    """The doors one member's own level fits, on its guild's side."""
    return guildrun.fitting_doors([int(level)], all_doors, faction)


# --- Molten Core fire-resistance dungeon asks (#4750) ----------------------------
# Proved fixed-FR drops in dungeons that succeed today (72h record:
# blackrock-depths 35/54 cleared, dire-maul-west-north 53/82 cleared).
# Stratholme (0 runs) and Lower Blackrock Spire (0/6) stay out until they clear.
FIRE_REASON_PREFIX = "fire resistance: "
FIRE_ASKS_PER_GUILD_DAY = 2
FIRE_ASK_DAY_HOURS = 24
FIRE_SEATS_SQL = (
    "SELECT s.name, s.role, s.duty, g.name AS guild "
    "FROM overseer_raid_seat s "
    "JOIN characters c ON c.name = s.name "
    "JOIN guild_member gm ON gm.guid = c.guid "
    "JOIN guild g ON g.guildid = gm.guildid "
    "WHERE s.keyword = %s AND s.role IN ('tank', 'healer')"
)
FIRE_OWNED_SQL = (
    "SELECT c.name, c.class AS class_id, it.entry, it.InventoryType, "
    "it.InventoryType AS inventory_type, it.subclass, it.fire_res, "
    "it.ItemLevel AS item_level, it.Quality AS quality, "
    "ii.randomPropertyId AS random_property_id, ii.enchantments AS enchantments "
    "FROM characters c "
    "JOIN character_inventory ci ON ci.guid = c.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE c.name IN ({holes}) "
    "AND (it.fire_res > 0 OR ii.randomPropertyId <> 0) AND it.class IN (2, 4)"
)
FIRE_ASKS_TODAY_SQL = (
    "SELECT guild, asker FROM overseer_guild_ask "
    "WHERE kind = 'dungeon' AND reason LIKE %s "
    "AND created_at >= NOW() - INTERVAL %s HOUR "
    "ORDER BY id LIMIT 500"
)
_INV_TYPE_SLOT = {
    1: 0,  # head
    2: 1,  # neck
    3: 2,  # shoulders
    5: 4,  # chest
    6: 5,  # waist
    7: 6,  # legs
    8: 7,  # feet
    9: 8,  # wrist
    10: 9,  # hands
    11: 10,  # finger
    12: 12,  # trinket
    14: 16,  # shield
    16: 14,  # back
    20: 4,  # robe
}


@dataclass(frozen=True)
class FireDrop:
    """One proved fire-resistance dungeon drop (#4750)."""

    entry: int
    name: str
    keyword: str
    fire_res: int
    slot: int
    subclass: int
    required_level: int
    inventory_type: int


FIRE_DROPS = (
    FireDrop(
        11812, "Cape of the Fire Salamander", "blackrock-depths", 12, 14, 1, 53, 16
    ),
    FireDrop(11767, "Emberplate Armguards", "blackrock-depths", 10, 8, 4, 52, 9),
    FireDrop(11766, "Flameweave Cuffs", "blackrock-depths", 10, 8, 1, 52, 9),
    FireDrop(11765, "Pyremail Wristguards", "blackrock-depths", 10, 8, 3, 52, 9),
    FireDrop(11764, "Cinderhide Armsplints", "blackrock-depths", 10, 8, 2, 52, 9),
    FireDrop(18397, "Elder Magus Pendant", "dire-maul-west-north", 10, 1, 0, 56, 2),
    FireDrop(18374, "Flamescarred Shoulders", "dire-maul-west-north", 10, 2, 2, 57, 3),
)


def _fire_armor_fits(
    role: str, class_id: int, inventory_type: int, subclass: int
) -> bool:
    """Whether a Molten Core seat can wear this fire-resistance piece for its role."""
    if inventory_type == 16 or subclass not in (1, 2, 3, 4):
        return True
    cap = fireplan.ARMOUR_OF_CLASS.get(int(class_id), 0)
    if role == fireplan.HEALER:
        return subclass <= cap
    return subclass == cap


def fire_seat_totals(fire_seats: dict, owned_rows: list, book=None) -> tuple:
    """(entries_by_name, slot_fire_by_name, totals_by_name) from FIRE_OWNED_SQL.

    Counts worn, bag, and personal-bank pieces that fit the seat's role armor
    rule (including random 'of Fire Resistance' endings via armory.fire_resistance)
    so already-owned pieces are not re-farmed and wrong-armor items do not
    inflate a tank's total.
    """
    entries: dict = {}
    slots: dict = {}
    active_book = armory.default_item_book() if book is None else book
    for row in owned_rows or ():
        name = str(row.get("name") or "")
        role = fire_seats.get(name, "")
        if not role:
            continue
        entry = int(row.get("entry") or 0)
        fire_res = armory.fire_resistance(row, active_book)
        inv = int(row.get("InventoryType") or 0)
        sub = int(row.get("subclass") or 0)
        class_id = int(row.get("class_id") or 0)
        if entry <= 0 or fire_res <= 0:
            continue
        entries.setdefault(name, set()).add(entry)
        if not _fire_armor_fits(role, class_id, inv, sub):
            continue
        slot = _INV_TYPE_SLOT.get(inv)
        if slot is None:
            continue
        by_slot = slots.setdefault(name, {})
        if fire_res > by_slot.get(slot, 0):
            by_slot[slot] = fire_res
    frozen_entries = {n: frozenset(v) for n, v in entries.items()}
    totals = {n: sum(by_slot.values()) for n, by_slot in slots.items()}
    return frozen_entries, slots, totals


def healers_unlocked(fire_seats: dict, seat_guilds: dict, totals: dict) -> frozenset:
    """Guilds whose Molten Core tanks are all at or above half their fire target."""
    by_guild: dict = {}
    for name, role in (fire_seats or {}).items():
        if role not in (fireplan.MAIN_TANK, fireplan.TANK):
            continue
        guild = seat_guilds.get(name, "")
        if guild:
            by_guild.setdefault(guild, []).append((name, role))
    return frozenset(
        guild
        for guild, tanks in by_guild.items()
        if tanks
        and all(
            int(totals.get(name, 0)) >= fireplan.FIRE_TARGET[role] // 2
            for name, role in tanks
        )
    )


def fire_gear_needs(
    member,
    all_doors: list,
    faction: str,
    fire_role: str = "",
    owned_entries=frozenset(),
    slot_fire=None,
    allow_healer: bool = False,
) -> list:
    """Proved fire-resistance dungeon needs for a Molten Core tank or healer seat."""
    if not fire_role or fire_role not in fireplan.FIRE_TARGET:
        return []
    if fire_role == fireplan.HEALER and not allow_healer:
        return []
    slot_map = slot_fire or {}
    if sum(slot_map.values()) >= fireplan.FIRE_TARGET[fire_role]:
        return []
    by_door = {d.keyword: d for d in all_doors}
    best_by_kw: dict = {}
    for drop in FIRE_DROPS:
        if int(member.level) < drop.required_level or drop.entry in owned_entries:
            continue
        if not _fire_armor_fits(
            fire_role, member.class_id, drop.inventory_type, drop.subclass
        ):
            continue
        gain = drop.fire_res - int(slot_map.get(drop.slot, 0))
        if gain <= 0:
            continue
        door = by_door.get(drop.keyword)
        if door is None or not guildrun.fitting_doors([member.level], [door], faction):
            continue
        prev = best_by_kw.get(drop.keyword)
        if prev is None or (gain, -drop.entry) > (int(prev.gain), -prev.entry):
            best_by_kw[drop.keyword] = Need(
                member=member.name,
                keyword=drop.keyword,
                item=drop.name,
                entry=drop.entry,
                gain=float(gain),
                fire_gear=True,
                slot=_SLOT_WORDS.get(drop.slot, ""),
            )
    return list(best_by_kw.values())


def needs_for(
    mate: Mate,
    drops_by_map: dict,
    all_doors: list,
    faction: str,
    quests=(),
    *,
    fire_role: str = "",
    fire_owned_entries=frozenset(),
    fire_slot_fire=None,
    allow_healer_fire: bool = False,
) -> list:
    """Everything this member would gain at a door its level fits, best first.

    `quests` are (quest id, title, zone) rows from its log (QUESTS_SQL).
    """
    member = mate.member
    spec = spec_of(member)
    preraid = _preraid_ids(spec)
    doors = level_doors(member.level, all_doors, faction)
    zones = guildrun_zones()
    dungeon_quests = [q for q in quests if int(q[0]) not in ATTUNEMENT_QUESTS]
    out = []
    for door in doors:
        best = None
        if spec:
            for drop, _boss in _drops_at(door, drops_by_map):
                gain, index = drop_gain(drop, mate.gear, spec, member.level)
                if index is None:
                    continue
                entry = int(drop.get("Item") or 0)
                need = Need(
                    member=member.name,
                    keyword=door.keyword,
                    item=str(drop.get("item_name") or "an unnamed item (%d)" % entry),
                    entry=entry,
                    gain=round(gain, 1),
                    preraid=entry in preraid,
                    slot=_SLOT_WORDS.get(index, ""),
                )
                if best is None or need.rank < best.rank:
                    best = need
        if best is not None:
            out.append(best)
        picked_quest = None
        for qrow in dungeon_quests:
            quest, title, zone = qrow[0], qrow[1], qrow[2]
            allowable = int(qrow[3]) if len(qrow) > 3 else 0
            if zones.get(door.keyword) != int(zone):
                continue
            is_cq = _is_class_quest(int(zone), allowable)
            candidate = Need(
                member=member.name,
                keyword=door.keyword,
                item=str(title),
                quest=int(quest),
                class_quest=is_cq,
            )
            if is_cq:
                picked_quest = candidate
                break
            if picked_quest is None:
                picked_quest = candidate
        if picked_quest is not None:
            out.append(picked_quest)
    fragment = attunement_need(member, all_doors, faction, quests)
    if fragment is not None:
        out.append(fragment)
    out.extend(
        fire_gear_needs(
            member,
            all_doors,
            faction,
            fire_role=fire_role,
            owned_entries=fire_owned_entries,
            slot_fire=fire_slot_fire,
            allow_healer=allow_healer_fire,
        )
    )
    out.sort(key=lambda n: n.rank)
    return out


def attunement_need(member, all_doors: list, faction: str, quests=()) -> Need | None:
    """The Blackrock Depths need of a member holding Attunement to the Core
    without its Core Fragment (#4101), or None.

    Not limited to level_doors: at the level cap guildrun.fitting_doors keeps
    the MAX_DUNGEONS doors nearest the member's level, and Blackrock Depths is
    never among them for a member at 60, so a seat holding the quest was never
    proposed the one dungeon that drops the fragment. Here the door only has
    to fit the member's level on its own (guildrun.fitting_doors); the bars on
    an ask are held where the ask is chosen (_fragment_first, _may_ask_for)."""
    held = next((q for q in quests or () if int(q[0]) in ATTUNEMENT_QUESTS), None)
    if held is None:
        return None
    door = next((d for d in all_doors if d.keyword == ATTUNEMENT_DOOR), None)
    if door is None or not guildrun.fitting_doors([member.level], [door], faction):
        return None
    return Need(
        member=member.name,
        keyword=door.keyword,
        item=str(held[1] or "Attunement to the Core"),
        quest=int(held[0]),
        attunement=True,
    )


def guildrun_zones() -> dict:
    """door keyword -> the dungeon's quest zone (campaignplan.Run.zone)."""
    return {run.keyword: int(run.zone) for run in campaignplan.RUNS}


# --- free, and what its time is worth ----------------------------------------------


def role_of(member: guildrun.Member) -> str:
    """The seat a member plays by its tree, gated as guildrun gates it."""
    if member.plays(guildrun.TANK) and guildrun.tank_ready(member):
        return TANK
    if guildrun.may_heal(member) and guildrun.covered(member):
        return HEALER
    return DPS


def can_take(member: guildrun.Member, seat: str, door=None) -> bool:
    """Only a member whose spent talents play the seat takes a tank or healer
    seat (guildrun.Member.plays, #575), and at `door` only at or over the
    level of its bosses (guildrun.carries)."""
    if (
        seat in (TANK, HEALER)
        and door is not None
        and not guildrun.carries(member, door)
    ):
        return False
    if seat == TANK:
        return member.plays(guildrun.TANK) and guildrun.tank_ready(member)
    if seat == HEALER:
        return guildrun.may_heal(member) and guildrun.covered(member)
    return True


def seatable(member: guildrun.Member) -> bool:
    """Can this member sit in any seat at all: the tank or healer seat its
    tree plays (role_of), or a damage seat when its tree is not a tank or
    healer tree (guildrun.Member.deals_damage). A Protection warrior without a
    shield plays a tank and takes no damage seat, so it sits out, and so does a
    healer whose class takes no healer seat (guildrun.may_heal)."""
    return role_of(member) != DPS or member.deals_damage()


def activity_value(mate: Mate) -> float:
    """What the member is doing now is worth: nothing in a capital, QUESTING
    anywhere else in the world."""
    return 0.0 if mate.member.zone_id in CAPITAL_ZONES else QUESTING


def travel_cost(mate: Mate, door, entrances: dict) -> float:
    """The walk to the door: YARDS_PER_POINT on the same continent,
    OTHER_CONTINENT across the sea, never more than MAX_TRAVEL. A door or a
    position nobody can read costs nothing extra."""
    spot = (entrances or {}).get(str(door.map_id))
    if not spot:
        return 0.0
    if int(spot.get("map", -1)) != int(mate.member.map_id):
        return OTHER_CONTINENT
    if mate.x is None or mate.y is None:
        return 0.0
    yards = math.hypot(float(spot["x"]) - mate.x, float(spot["y"]) - mate.y)
    return min(MAX_TRAVEL, yards / YARDS_PER_POINT)


def stance_of(mate: Mate, door, asker_level: int, faction: str, needs: list) -> tuple:
    """(stance, value, need) for this member and this door, or ("", 0, None)."""
    level = int(mate.member.level)
    if level > door.ceiling:
        # LEVEL-MATCHED (guildrun.gray_cutoff): a member over the door's band who
        # would make its mobs gray costs the group its experience, so it neither
        # helps nor carries there.
        if guildrun.kills_gray(level, door):
            return "", 0.0, None
        if level <= door.ceiling + HELPER_LEVELS:
            return HELPS, HELP, None
        if guildrun.fitting_doors([asker_level], [door], faction):
            return CARRIES, CARRY, None
        return "", 0.0, None
    if not guildrun.fitting_doors([level], [door], faction):
        return "", 0.0, None
    if abs(level - int(asker_level)) > guildrun.BAND_SPREAD:
        return "", 0.0, None
    here = [n for n in needs if n.keyword == door.keyword]
    if here:
        need = here[0]
        if need.quest:
            return NEED, NEED_QUEST, need
        if need.node:
            return NEED, NEED_NODE, need
        return NEED, NEED_UPGRADE + (PRERAID_BONUS if need.preraid else 0.0), need
    return NEED, XP_BAND, None


# A GUILD RUN GOES IN BY THE DUNGEON FINDER, which teleports the group to the
# instance and back (mod-overseer#770), so nobody walks to the door. Counting
# the walk made almost every ask worthless: on wow-dev on 2026-10-05, with 45
# of Bonkers' 61 members free, a Horde member on Kalimdor valued the Deadmines
# at 2.0 (the xp) - 1.0 (its questing) - 2.5 (the sea), and asks drew one damage
# dealer or none for hours. The walk counts again only if runs ever walk in.
FINDER_TELEPORTS = True


def worth(mate: Mate, door, value: float, entrances: dict) -> float:
    """What answering yes is worth over what the member is doing now."""
    walk = 0.0 if FINDER_TELEPORTS else travel_cost(mate, door, entrances)
    return value - activity_value(mate) - walk


# --- the words ------------------------------------------------------------------------


def _pick_new(options: tuple, avoid, render, *keys, vary: int = 0) -> str:
    """`_pick`, but the first template from the same start whose rendered line
    is not in `avoid` (what this member said lately, #1636); the stable pick
    when every template was used."""
    seed = zlib.crc32("|".join(str(k) for k in keys).encode("utf-8"))
    start = seed + vary
    for step in range(len(options)):
        template = options[(start + step) % len(options)]
        if render(template) not in avoid:
            return template
    return options[start % len(options)]


def _pick_unsaid(options: tuple, said, render, *keys, vary: int = 0):
    """`_pick_new` for a member whose lines are read with their age
    (guildsaid.lately): with every template used, the one said longest ago,
    or None when even that one was said this sitting (#1636)."""
    seed = zlib.crc32("|".join(str(k) for k in keys).encode("utf-8"))
    return guildsaid.pick(options, render, said, seed + vary)


def _pick(options: tuple, *keys, vary: int = 0) -> str:
    """A stable choice among templates, varied by who and what.

    `vary` shifts the choice by that many templates (#1636): the same
    member saying the same intent again - a re-ask after the long cooldown,
    a second answer - lands on a different wording instead of repeating the
    identical sentence, which is what made the feed read as a script."""
    seed = zlib.crc32("|".join(str(k) for k in keys).encode("utf-8"))
    return options[(seed + vary) % len(options)]


def roles_words(roles) -> str:
    """("tank", "dps", "dps") -> "a tank and 2 dps"."""
    counts = {seat: list(roles).count(seat) for seat in (TANK, HEALER, DPS)}
    parts = []
    for seat in (TANK, HEALER, DPS):
        n = counts[seat]
        if not n:
            continue
        if seat == DPS:
            parts.append("%d dps" % n if n > 1 else "a dps")
        else:
            parts.append(("a %s" % seat) if n == 1 else "%d %ss" % (n, seat))
    if not parts:
        return "nobody"
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


_ASK_ITEM = (
    "Anyone up for {place}? Need {roles}. Hoping for {item}.",
    "LF{n}M {place}, need {roles}. After {item} for my {slot}.",
    "{place} run? Looking for {roles}, I'm after {item}.",
    "Who wants to do {place}? Need {roles}. Want to try for {item}.",
    "Heading to {place} if I can get a group: {roles}. {item} would be huge for me.",
)
_ASK_QUEST = (
    "Anyone want to do {place}? I've got {item} to finish, need {roles}.",
    "{place} for {item}? Need {roles}.",
    "LF{n}M {place}, need {roles}. Still on {item}.",
)
_ASK_NODE = (
    "Anyone up for {place}? Need {roles}. I'm after the {item} in there.",
    "LF{n}M {place}, need {roles}. I want to pick {item}.",
)
_ASK_CAMPAIGN = (
    "{place} tonight with the family. Wish us luck!",
    "Family's heading into {place}. Shout if you want anything from there.",
    "We're running {place} again. See you on the other side.",
)
# SIX OR MORE WORDINGS PER SEAT AND STANCE (#1636). A busy member answers
# about two asks an hour; three wordings were used up inside one sitting, and
# the fourth answer repeated one of them.
_ANSWER = {
    (TANK, NEED): (
        "I'll tank {place}.",
        "Tank here, count me in.",
        "I can tank, inv me.",
        "I'll take the front for {place}.",
        "Been wanting to tank that one, I'm in.",
        "Shield's ready, invite me.",
        "I need that run too, I'll tank.",
    ),
    (HEALER, NEED): (
        "I'll heal {place}.",
        "Healer here, I'm in.",
        "I can heal, been wanting to go there.",
        "I'll keep you all standing in {place}.",
        "Heals here, invite me.",
        "I need that one as well, I'll heal.",
        "Got mana and time, I'll heal it.",
    ),
    (DPS, NEED): (
        "I'm in!",
        "Count me in for {place}.",
        "Sure, I'll come. Need the xp.",
        "Room for one more dps? I want {place} too.",
        "Yes please, invite me.",
        "I'll come along, I still need things in there.",
        "Dps here, I'm up for it.",
    ),
    (TANK, HELPS): (
        "I can tank it for you, I've outleveled it.",
        "Nothing left for me in there, but I'll tank it for you.",
        "I'll take the tank spot, it's an easy one for me now.",
        "I've tanked {place} enough to know it, I'll come.",
        "No drops for me there, happy to tank anyway.",
        "I'll hold them for you, invite me.",
    ),
    (HEALER, HELPS): (
        "I'll come heal, nothing in there for me but happy to help.",
        "I can heal it, I've got no reason to go but sure.",
        "Happy to heal this one for you, it's easy now.",
        "I'm past {place} but I'll heal it for you.",
        "Don't need anything there, I'll heal all the same.",
        "I'll come keep you alive, invite me.",
    ),
    (DPS, HELPS): (
        "I'll come help, I know the way.",
        "Nothing there for me but sure, I'll help out.",
        "I've done it plenty, I'll tag along and help.",
        "Sure, I'll come, I can show you where it goes wrong.",
        "I'm done with {place} but I'll lend a hand.",
        "I've got time, I'll come along for the company.",
        "No loot for me in there, I'll help anyway.",
    ),
    (TANK, CARRIES): (
        "I can tank this run and carry the group.",
        "I'll tank it, you'll get through easy with me up front.",
        "Tank here, I'll lead you through it.",
        "I'll walk you through {place}, stay behind me.",
        "Way past that one, I'll tank and we'll be quick.",
        "I'll pull the lot, just keep up.",
    ),
    (HEALER, CARRIES): (
        "I'll heal this run and carry the group.",
        "I'll keep everyone up, it's easy for me now.",
        "Healer here, I'll get you through it.",
        "Nobody dies in {place} while I'm healing, I'm in.",
        "Way past that one, I'll heal you through.",
        "I'll come heal, pull as much as you like.",
    ),
    (DPS, CARRIES): (
        "I'll come carry the group through.",
        "I'll come along and do the heavy lifting.",
        "I can carry the damage, count me in.",
        "Way past {place}, I'll burn it down for you.",
        "I'll come, things die fast with me there.",
        "Happy to speed that run up for you.",
    ),
}
_ANSWER_ITEM = (
    "I'm in, I want {item} too.",
    "Count me in, {item} would be nice.",
    "Yes! I need {item}.",
    "I'll come, still hunting {item}.",
    "In, {item} hasn't dropped for me yet.",
    "Me too, I'm after {item}.",
)
_FORMED_BY_OTHER = (
    "{proposer}'s {place} group is heading in. I'll lead.",
    "{proposer}'s {place} group is full, heading in now.",
)
_FORMED_BY_SELF = (
    "Got everyone, heading into {place} now. Thanks all!",
    "Group's full, {place} here we come.",
)


def _fit(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def ask_line(asker: str, door, roles, need: Need | None, vary: int = 0) -> str:
    n = len(roles)
    words = roles_words(roles)
    if need is not None and need.node:
        template = _pick(_ASK_NODE, asker, door.keyword, 0, vary=vary)
    elif need is not None and need.quest:
        template = _pick(_ASK_QUEST, asker, door.keyword, need.quest, vary=vary)
    else:
        template = _pick(
            _ASK_ITEM, asker, door.keyword, need.entry if need else 0, vary=vary
        )
    return _fit(
        template.format(
            place=door.place,
            roles=words,
            n=n,
            item=need.item if need else "",
            slot=(need.slot if need and need.slot else "gear"),
        ),
        255,
    )


def ask_reason(need: Need | None) -> str:
    if need is None:
        return ""
    if need.quest:
        return _fit("the quest %s" % need.item, 160)
    if need.fire_gear:
        return _fit(
            "%s%s for my %s slot"
            % (FIRE_REASON_PREFIX, need.item, need.slot or "gear"),
            160,
        )
    if need.node:
        return _fit("%s to gather" % need.item, 160)
    if need.preraid:
        return _fit("%s, a pre-raid pick for my %s slot" % (need.item, need.slot), 160)
    return _fit("%s for my %s slot" % (need.item, need.slot or "gear"), 160)


def answer_line(
    member: str,
    role: str,
    stance: str,
    door,
    need: Need | None,
    vary: int = 0,
    avoid=(),
) -> str:
    # An answer names a drop only when the answerer would actually gain
    # THAT drop at THIS door (#1636): a need at another door, or one with
    # no gain scored at this door, is not a reason to name it - the feed
    # showed a member answering with an item that belonged to neither the
    # ask nor their own business at that dungeon. Anything else answers
    # with the generic wording for its seat and stance.
    gains_here = (
        need is not None
        and not need.quest
        and need.keyword == door.keyword
        and need.gain > 0
    )

    def render(template: str) -> str:
        return _fit(
            template.format(place=door.place, item=need.item if need else ""), 255
        )

    # A member does not say a sentence again that it said lately: the first
    # wording it has not used, from where the stable pick starts. When
    # `avoid` carries each line's age (guildsaid.lately) and every wording
    # was used, the one said longest ago is said again, and none at all
    # ("") when that one too was said this sitting: the member still joins.
    choose = _pick_unsaid if isinstance(avoid, Mapping) else _pick_new
    pool = _ANSWER_ITEM if stance == NEED and gains_here else _ANSWER[(role, stance)]
    template = choose(pool, avoid, render, member, door.keyword, vary=vary)
    return render(template) if template is not None else ""


def short_place(place: str) -> str:
    """ "The Deadmines" -> "Deadmines", for "Auren's Deadmines group"."""
    return place[4:] if place.startswith("The ") else place


def formed_line(proposer: str, tank: str, door) -> str:
    if proposer == tank:
        template = _pick(_FORMED_BY_SELF, proposer, door.keyword)
    else:
        template = _pick(_FORMED_BY_OTHER, proposer, door.keyword)
    # "Auren's Deadmines group", but "heading into The Deadmines".
    place = door.place if proposer == tank else short_place(door.place)
    return _fit(template.format(proposer=proposer, place=place), 255)


# --- one pass ---------------------------------------------------------------


@dataclass(frozen=True)
class DoorOption:
    """One door an asker could ask for: what it would gain there, and the
    door's record for the shape of group its guild can seat (#584)."""

    need: Need
    door: object  # guildrun.Door
    record: guildrun.ShapeRecord = guildrun.NO_SHAPE_RECORD
    # A raid recipe nobody in the guild knows that drops here, the reason the
    # ask names when it is (guildrun.door_recipe, #893); "" otherwise.
    recipe: str = ""


@dataclass(frozen=True)
class Post:
    """A new ask to write, and say in guild chat.

    `options` are every door the asker could ask for, best need first (the
    first is `target`); `band` and `shape` are what their records are keyed
    by. Jev chooses among them (`choose_door`). None of the three is written.
    """

    guild: str
    asker: str
    kind: str
    target: str
    target_label: str
    roles_needed: str
    reason: str
    said: str
    state: str = OPEN
    minutes: int = ASK_MINUTES
    options: tuple = ()
    band: str = ""
    shape: str = ""
    # The resting doors this ask passed over and the records behind them, for
    # the log (_rested_words); "" when none. Not written.
    rested: str = ""


@dataclass(frozen=True)
class Reply:
    """A new yes to write, and say in guild chat."""

    ask_id: int
    member: str
    role: str
    stance: str
    said: str


@dataclass(frozen=True)
class Formation:
    """An ask turned into a group: the asker and the yeses that seat it."""

    ask: Ask
    door: object
    composition: object  # guildrun.Composition
    seated: tuple  # answer ids
    declined: tuple  # answer ids
    helpers: tuple  # names
    said: str
    # Seated members from outside the guild (guildpug, #591).
    pugs: tuple = ()
    # Who opens the gate before the Core Fragment, or that nobody does; ""
    # when nobody in the party is after the fragment (_opener_words).
    opener: str = ""
    # The guild's own record at the door when the group formed, kept on the
    # run's row (#4457).
    prior: guildrun.Rate = guildrun.NO_RATE

    @property
    def key(self) -> str:
        """The learning record's composition key, with its helpers and pugs
        counted."""
        base = self.composition.key
        base += "+%dhelp" % len(self.helpers) if self.helpers else ""
        return base + ("+%dpug" % len(self.pugs) if self.pugs else "")

    @property
    def speaker(self) -> str:
        """Who says the group is heading in, in guild chat: the tank, unless
        the tank is a pug, who is not in the guild; then the asker."""
        tank = self.composition.tank.name
        return self.ask.asker if tank in self.pugs else tank

    @property
    def band(self) -> str:
        helpers = set(self.helpers)
        levels = [m.level for m in self.composition.members if m.name not in helpers]
        return guildrun.band_of(levels)


@dataclass(frozen=True)
class Pass:
    """What one pass writes."""

    expire: tuple = ()  # (ask id, asker, line or "") the asker says the line
    cancel: tuple = ()  # ask ids
    withdraw: tuple = ()  # answer ids
    filled: tuple = ()  # ask ids whose seats are complete but cannot form yet
    posts: tuple = ()
    replies: tuple = ()
    form: Formation | None = None
    notes: tuple = ()
    reasons: tuple = ()  # (ask id, reason) the reason column to write
    # guild -> (asks no healer answered, the queued healers who could)
    healers_short: dict = field(default_factory=dict)


def _past(when, now) -> bool:
    return when is not None and now is not None and when <= now


def _minutes_since(when, now) -> float:
    if when is None or now is None:
        return 1e9
    return (now - when).total_seconds() / 60.0


def seats_so_far(ask: Ask, answers: list, free: dict, door=None) -> tuple | None:
    """({tank, healer} -> (member, answer) or None, [damage (member, answer)])
    for the asker and its yeses from members free now, as `seat` fills them
    at `door`; None when the asker is not free (guildpug reads which seat is
    short)."""
    asker = free.get(ask.asker)
    if asker is None:
        return None
    return _seats(asker, _yeses(answers, free), free, door)


def _yeses(answers: list, free: dict) -> list:
    """The yeses from members free now, oldest first, with only the first
    MAX_HELPERS helpers."""
    yes = sorted(
        (a for a in answers if a.state == YES and a.member in free), key=lambda a: a.id
    )
    helpers = {a.id for a in yes if a.stance == HELPS}
    carriers = {a.id for a in yes if a.stance == CARRIES}
    keep_helpers = set(sorted(helpers)[:MAX_HELPERS])
    keep_carrier = set(sorted(carriers)[:MAX_CARRIERS])
    return [
        a
        for a in yes
        if (a.stance != HELPS or a.id in keep_helpers)
        and (a.stance != CARRIES or a.id in keep_carrier)
    ]


def _seats(asker: guildrun.Member, yes: list, free: dict, door=None) -> tuple:
    """({tank, healer} -> (member, answer or None), [damage (member, answer)]):
    the asker in the seat its tree plays, then each yes in the seat it said.
    A tank or healer under `door`'s bosses' level (guildrun.carries) is not
    seated there."""
    seats = {TANK: None, HEALER: None}
    damage = []
    mine = role_of(asker)
    if mine in seats:
        if door is None or guildrun.carries(asker, door):
            seats[mine] = (asker, None)
    elif asker.deals_damage():
        damage.append((asker, None))
    for answer in yes:
        member = free[answer.member]
        open_seat = answer.role in seats and seats[answer.role] is None
        if open_seat and can_take(member, answer.role, door):
            seats[answer.role] = (member, answer)
        elif answer.role == DPS and len(damage) < 3 and member.deals_damage():
            damage.append((member, answer))
    return seats, damage


def _chosen(seats: dict, damage: list) -> list | None:
    """[tank, healer, damage x3] as (member, answer) pairs, or None short."""
    if seats[TANK] is None or seats[HEALER] is None or len(damage) < 3:
        return None
    return [seats[TANK], seats[HEALER]] + damage[:3]


def _helping(answer) -> bool:
    return answer is not None and answer.stance in (HELPS, CARRIES)


def _with_key(chosen: list, yes: list, free: dict, door) -> list | None:
    """`chosen`, or with a damage seat given to a yes that carries the door's
    key, or None when no yes carries it (guildrun.opens_for, #785). The asker
    keeps its seat; the damage dealer who gives way is declined."""
    if guildrun.opens_for([m for m, _a in chosen], door):
        return chosen
    seated = {m.name for m, _a in chosen}
    holder = next(
        (
            (free[a.member], a)
            for a in yes
            if a.role == DPS
            and a.member not in seated
            and door.key in free[a.member].keys
            and free[a.member].deals_damage()
        ),
        None,
    )
    if holder is None:
        return None
    # The last damage seat a yes holds gives way, never the asker's own.
    for i in range(len(chosen) - 1, 1, -1):
        if chosen[i][1] is not None:
            return chosen[:i] + [holder] + chosen[i + 1 :]
    return None


def _unopened(party, door, holders) -> guildrun.Lock | None:
    """The lock inside `door` that nobody in `party` opens, when one of them is
    in `holders` (_fragment_holders) and so needs what lies behind it."""
    lock = guildrun.lock_of(door)
    if lock is None or not any(m.name in holders for m in party):
        return None
    return None if any(guildrun.opens_lock(m, lock) for m in party) else lock


def _with_opener(chosen: list, yes: list, free: dict, door, holders) -> list:
    """`chosen`, with the last damage seat a yes holds given to a yes that opens
    the lock before the Core Fragment. Replace a non-holder first; if all
    replaceable seats are holders, one gives way so the others can reach it.
    The asker always keeps its seat."""
    lock = _unopened([m for m, _a in chosen], door, holders)
    if lock is None:
        return chosen
    opener = next(
        (
            (free[a.member], a)
            for a in yes
            if a.role == DPS
            and free[a.member].deals_damage()
            and guildrun.opens_lock(free[a.member], lock)
        ),
        None,
    )
    if opener is None:
        return chosen
    replaceable = [i for i in range(len(chosen) - 1, 1, -1) if chosen[i][1] is not None]
    if not replaceable:
        return chosen
    i = min(replaceable, key=lambda i: chosen[i][0].name in holders)
    return chosen[:i] + [opener] + chosen[i + 1 :]


def _fits(chosen: list, door, faction: str) -> bool:
    """Whether the levels of everyone but the helpers fit the door."""
    levels = [m.level for m, a in chosen if not _helping(a)]
    return bool(guildrun.fitting_doors(levels, [door], faction))


def seat(ask: Ask, answers: list, free: dict, door, faction: str, holders=frozenset()):
    """(Composition, seated answers, declined answers, helpers) from the
    asker and its yeses only, or None when they do not seat a group.

    `free` is name -> Member for the members free right now. The asker takes
    the seat its tree plays; the tank leads. `holders` are the names after the
    Core Fragment (_fragment_holders): one in the party seats a yes that opens
    the way to it, unless that would leave the party unfit for the door.
    """
    asker = free.get(ask.asker)
    if asker is None:
        return None
    yes = _yeses(answers, free)
    chosen = _chosen(*_seats(asker, yes, free, door))
    if chosen is None:
        return None
    chosen = _with_key(chosen, yes, free, door)
    if chosen is None:
        return None
    opened = _with_opener(chosen, yes, free, door, holders)
    if _fits(opened, door, faction):
        chosen = opened
    elif not _fits(chosen, door, faction):
        return None
    used = {a.id for _m, a in chosen if a is not None}
    helper_names = tuple(m.name for m, a in chosen if _helping(a))
    comp = guildrun.Composition(
        chosen[0][0], chosen[1][0], tuple(m for m, _a in chosen[2:])
    )
    declined = tuple(a.id for a in answers if a.state == YES and a.id not in used)
    return comp, tuple(sorted(used)), declined, helper_names


@dataclass
class _Board:
    """What every phase of one pass reads: who is free, the doors, the
    answers by ask, each guild's side, and the clock."""

    free_mates: dict
    held: dict
    doors: dict
    by_ask: dict
    factions: dict
    needs: dict
    entrances: dict
    now: object
    gone: set = field(default_factory=set)
    # guildrun.shape_records: (keyword, band, shape) -> ShapeRecord.
    records: dict = field(default_factory=dict)
    # guildrun.cleared_doors: (guild, keyword) for doors a guild has cleared.
    cleared: set = field(default_factory=set)
    # Family members lent while their family is idle (familyseat.py, #784):
    # they answer for a tank or healer seat only and never ask.
    lent: set = field(default_factory=set)
    # guild -> guildrun.unknown_recipes: the raid recipes nobody knows (#893).
    recipes: dict = field(default_factory=dict)
    # (asker, door keyword) pairs under the long repeat bar (#1636): an ask
    # for one of these doors came to nothing within
    # ASK_REPEAT_COOLDOWN_MINUTES, so the member is not offered it again yet.
    recent_doors: set = field(default_factory=set)
    # (member, door keyword) pairs barred for 6h after a run-wipe step-down
    # (#2422): none of those members asks, answers, or forms that same wing.
    wipe_barred_doors: frozenset = field(default_factory=frozenset)
    # Daily fire-gear ask caps (#4750): per-guild count and per-seat set in 24h.
    fire_asks_today: collections.Counter = field(default_factory=collections.Counter)
    fire_askers_today: set = field(default_factory=set)
    # member -> {answer line: minutes since it said it}, over the asks read
    # (ASKS_READ_MINUTES back, guildsaid.lately): an answer is worded to
    # differ from them (#1636).
    said: dict = field(default_factory=dict)
    # guildrun.guild_doors: (guild, keyword) -> GuildDoor (#4457).
    door_runs: dict = field(default_factory=dict)
    # guild -> the levels of its free members who need a door that is not
    # resting, kept for the pass (_levels_with_another_door).
    other_doors: dict = field(default_factory=dict)
    # Every mate read for the pass and tank names held only by a waiting BG
    # queue, so tank-needing asks are capped to available + releasable tanks
    # without deadlocking when every tank is in a queue (#4863).
    all_mates: tuple = ()
    releasable_tanks: frozenset = frozenset()
    # Molten Core seats held for a class quest except for the dungeon(s) that
    # their own class quest needs (#4431): name -> frozenset of door keywords.
    class_quest_doors: dict = field(default_factory=dict)

    @property
    def free(self) -> dict:
        return {name: m.member for name, m in self.free_mates.items()}

    def passing(self, name: str) -> bool:
        """Held for a moment only (combat): waited out, not closed over."""
        return self.held.get(name, "offline") in PASSING

    def blocked_for_door(self, name: str, keyword: str) -> bool:
        allowed = self.class_quest_doors.get(name)
        return allowed is not None and keyword not in allowed

    def current(self, ask: Ask) -> list:
        return [a for a in self.by_ask.get(ask.id, []) if a.id not in self.gone]


def _board(
    mates,
    held,
    answers,
    needs,
    all_doors,
    entrances,
    now,
    records=None,
    cleared=None,
    lent=None,
    recipes=None,
) -> _Board:
    by_ask: dict = {}
    for answer in answers:
        by_ask.setdefault(answer.ask_id, []).append(answer)
    factions = {
        guild: guildrun.faction_of([m.member for m in mates if m.member.guild == guild])
        for guild in {m.member.guild for m in mates}
    }
    return _Board(
        free_mates={m.name: m for m in mates if m.name not in held},
        held=dict(held),
        doors={d.keyword: d for d in all_doors},
        by_ask=by_ask,
        factions=factions,
        needs=dict(needs),
        entrances=entrances,
        now=now,
        records=dict(records or {}),
        cleared=set(cleared or ()),
        lent=set(lent or ()),
        recipes=dict(recipes or {}),
    )


def _ending(board: _Board, ask: Ask) -> tuple | None:
    """("expire", line) or ("cancel", "") for an ask that ends now, or None."""
    door = board.doors.get(ask.target)
    if ask.state == OPEN and _past(ask.expires_at, board.now):
        # SILENT (#1636). An unanswered ask lapses the way a person's LFG
        # post lapses: nobody announces "never mind" to the guild, and the
        # announcement was half of the cycle that filled the feed - ask,
        # never-mind, ask again. The ask still closes and its yeses are
        # still withdrawn; only the line is gone.
        return "expire", ""
    late = _minutes_since(ask.expires_at, board.now) > FILLED_GRACE_MINUTES
    if ask.state == FILLED and late:
        return "expire", ""
    # A WORKING ASKER KEEPS ITS ASK. A member on a guild job is not gone: the
    # jobs pass only gives its members steps that end again, so the ask waits
    # the walk out and forms once the walk ends. Any other hold means the
    # asker cannot come (offline, or held out of the runs on purpose), and the
    # ask closes so its yeses are not kept waiting on nobody.
    asker_held = board.held.get(ask.asker, "offline")
    asker_gone = ask.asker not in board.free_mates and (
        asker_held not in PASSING and asker_held != ON_A_GUILD_JOB
    )
    if door is None or asker_gone or board.blocked_for_door(ask.asker, ask.target):
        return "cancel", ""
    return None


def _close(board: _Board, live: list) -> tuple:
    """(expire, cancel, withdraw, still): the asks that end now, the yeses
    they or their members' leaving take back, and the asks still in play."""
    expire, cancel, withdraw, still = [], [], [], []
    for ask in live:
        ending = _ending(board, ask)
        yeses = [a for a in board.by_ask.get(ask.id, []) if a.state == YES]
        if ending is None:
            still.append(ask)
            withdraw += [
                a.id
                for a in yeses
                if (a.member not in board.free_mates and not board.passing(a.member))
                or board.blocked_for_door(a.member, ask.target)
            ]
            continue
        how, line = ending
        if how == "expire":
            expire.append((ask.id, ask.asker, line))
        else:
            cancel.append(ask.id)
        withdraw += [a.id for a in yeses]
    return expire, cancel, withdraw, still


def _form(board: _Board, still: list, can_form: bool) -> tuple:
    """(Formation or None, filled ask ids): the first ask whose yeses seat a
    group forms when the realm lets it; any other full ask waits as filled."""
    form, filled = None, []
    free = board.free
    for ask in still:
        if (ask.asker, ask.target) in board.wipe_barred_doors or board.blocked_for_door(
            ask.asker, ask.target
        ):
            continue
        door = board.doors[ask.target]
        holders = _fragment_holders(board, door)
        faction = board.factions.get(ask.guild, "")
        eligible = (
            {
                n: m
                for n, m in free.items()
                if (n, ask.target) not in board.wipe_barred_doors
                and not board.blocked_for_door(n, ask.target)
            }
            if board.wipe_barred_doors or board.class_quest_doors
            else free
        )
        seated = seat(ask, board.current(ask), eligible, door, faction, holders)
        if seated is None:
            continue
        if not can_form or form is not None:
            if ask.state == OPEN:
                filled.append(ask.id)
            continue
        comp, used, declined, helpers = seated
        pugs = tuple(
            a.member for a in board.current(ask) if a.id in used and a.stance == PUG
        )
        # A pug tank is not in the guild, so the asker says the group is in.
        speaker = ask.asker if comp.tank.name in pugs else comp.tank.name
        form = Formation(
            ask=ask,
            door=door,
            composition=comp,
            seated=used,
            declined=declined,
            helpers=helpers,
            said=formed_line(ask.asker, speaker, door),
            pugs=pugs,
            opener=_opener_words(board, ask.guild, comp.members, door, holders),
            prior=_record(board, ask.guild, door.keyword).rate,
        )
    return form, filled


def _fragment_holders(board: _Board, door) -> frozenset:
    """The free members after the Core Fragment behind `door` (Need.attunement)."""
    return frozenset(
        name
        for name, needs in board.needs.items()
        if any(n.attunement and n.keyword == door.keyword for n in needs)
    )


def _opener_words(board: _Board, guild: str, party, door, holders) -> str:
    """One line on the gate before the Core Fragment for a party with a member
    after it: who opens it, or why nobody does. "" for any other party."""
    lock = guildrun.lock_of(door)
    seekers = ", ".join(m.name for m in party if m.name in holders)
    if lock is None or not seekers:
        return ""
    if _unopened(party, door, holders) is None:
        opener = next(m for m in party if guildrun.opens_lock(m, lock))
        return guildrun.lock_words(opener, lock)
    unseated = sorted(
        m.name for m in _free_guildmates(board, guild) if guildrun.opens_lock(m, lock)
    )
    why = (
        "%s could and has no seat in this group" % ", ".join(unseated)
        if unseated
        else "nobody free in %s does" % guild
    )
    return (
        "no member opens %s (%s or Lockpicking %d), so %s cannot reach the Core Fragment; %s"
        % (
            lock.gate,
            lock.key_name,
            lock.skill,
            seekers,
            why,
        )
    )


def _open_seats(ask: Ask, current: list) -> list:
    open_seats = list(ask.roles_needed)
    for answer in current:
        if answer.state == YES and answer.role in open_seats:
            open_seats.remove(answer.role)
    return open_seats


def _candidates(board: _Board, ask: Ask, open_seats: list, spoken: set) -> list:
    """Who would say yes: scarce seats first, then fragment seekers, then worth."""
    door = board.doors[ask.target]
    faction = board.factions.get(ask.guild, "")
    before = {a.member for a in board.current(ask)}
    asker_level = board.free_mates[ask.asker].member.level
    said_yes = [
        board.free[a.member]
        for a in board.current(ask)
        if a.state == YES and a.member in board.free
    ]
    wants_key = not guildrun.opens_for(
        [board.free_mates[ask.asker].member, *said_yes], door
    )
    options = []
    for name, mate in board.free_mates.items():
        if (
            mate.member.guild != ask.guild
            or name in spoken
            or name in before
            or board.blocked_for_door(name, door.keyword)
        ):
            continue
        if (name, ask.target) in board.wipe_barred_doors:
            continue
        stance, value, need = stance_of(
            mate, door, asker_level, faction, board.needs.get(name, [])
        )
        net = worth(mate, door, value, board.entrances) if stance else 0.0
        if net <= 0:
            continue
        # The scarce seats first: a tank or healer for an open seat of its
        # own answers before another damage dealer, and for a keyed wing
        # nobody seated can open yet, the member who carries its key.
        scarce = 0 if _seat_for(mate.member, open_seats, door) in (TANK, HEALER) else 1
        # A lent family member answers for a tank or healer seat or not at all.
        if name in board.lent and scarce:
            continue
        if wants_key and door.key in mate.member.keys:
            scarce = -1
        # A successful trip can bring back a fragment for each holder. An
        # ordinary dungeon quest has the same worth and must not crowd them out.
        priority = (not (need and need.attunement), -net)
        options.append((scarce, priority, name, mate, stance, need))
    options.sort(key=lambda o: o[:3])
    return options


def _picks(board: _Board, ask: Ask, spoken: set) -> list:
    """(role, name, stance, need) of up to ANSWERS_PER_PASS members who say yes
    to this ask now, an opener among them when the party needs one."""
    door = board.doors[ask.target]
    current = board.current(ask)
    open_seats = _open_seats(ask, current)
    helpers = sum(1 for a in current if a.state == YES and a.stance == HELPS)
    carriers = sum(1 for a in current if a.state == YES and a.stance == CARRIES)
    options = _candidates(board, ask, open_seats, spoken)
    picks = []
    for _scarce, _priority, name, mate, stance, need in options:
        if len(picks) >= ANSWERS_PER_PASS:
            break
        role = _seat_for(mate.member, open_seats, door)
        if not role or (stance == HELPS and helpers >= MAX_HELPERS):
            continue
        if stance == CARRIES and carriers >= MAX_CARRIERS:
            continue
        if name in board.lent and role not in (TANK, HEALER):
            continue
        open_seats.remove(role)
        helpers += 1 if stance == HELPS else 0
        carriers += 1 if stance == CARRIES else 0
        picks.append((role, name, stance, need))
    return _with_opener_pick(board, ask, options, picks)


def _with_opener_pick(board: _Board, ask: Ask, options: list, picks: list) -> list:
    """`picks`, with a free opener of the lock before the Core Fragment when the
    party they make has a member after it and nobody who opens it.

    The opener takes the place of the last damage dealer picked now. When the
    damage seats were filled by earlier yeses it says a yes beside them, and
    `seat` gives it one of their seats. Only a member the door's band fits
    (NEED) is asked: it is no helper or carry beyond the group's own limits."""
    door = board.doors[ask.target]
    holders = _fragment_holders(board, door)
    free = board.free
    names = [ask.asker]
    names += [a.member for a in board.current(ask) if a.state == YES]
    names += [name for _role, name, _stance, _need in picks]
    party = [free[n] for n in names if n in free]
    lock = _unopened(party, door, holders)
    if lock is None:
        return picks
    opener = next(
        (
            (DPS, name, stance, need)
            for _scarce, _priority, name, mate, stance, need in options
            if stance == NEED
            and name not in board.lent
            and mate.member.deals_damage()
            and guildrun.opens_lock(mate.member, lock)
        ),
        None,
    )
    if opener is None:
        return picks
    for i in range(len(picks) - 1, -1, -1):
        role, name, _stance, _need = picks[i]
        if role == DPS and name not in holders:
            return picks[:i] + [opener] + picks[i + 1 :]
    return picks + [opener]


def _could_heal(board: _Board, ask: Ask, releasable) -> set:
    """The members of `releasable` who would answer `ask` as its healer if they
    were free: of its guild, fit for its door, and not asked before."""
    door = board.doors[ask.target]
    faction = board.factions.get(ask.guild, "")
    asker_level = board.free_mates[ask.asker].member.level
    before = {a.member for a in board.by_ask.get(ask.id, [])}
    out = set()
    for mate in board.all_mates:
        name = mate.name
        if (
            name not in releasable
            or name in before
            or mate.member.guild != ask.guild
            or (name, ask.target) in board.wipe_barred_doors
            or board.blocked_for_door(name, door.keyword)
            or not can_take(mate.member, HEALER, door)
        ):
            continue
        stance, value, _need = stance_of(
            mate, door, asker_level, faction, board.needs.get(name, [])
        )
        if stance and worth(mate, door, value, board.entrances) > 0:
            out.add(name)
    return out


def _healers_short(board: _Board, still: list, replies: list, releasable) -> dict:
    """guild -> (count, names): the live asks no healer has answered, this
    pass's answers counted, and the healers in a waiting battleground queue
    (`releasable`) who could answer one. An ask none of them fits counts for
    nothing: nobody leaves a queue for a door it cannot heal."""
    answered = {r.ask_id for r in replies if r.role == HEALER}
    counts: collections.Counter = collections.Counter()
    names: dict = {}
    for ask in still:
        if (
            ask.id in answered
            or ask.asker not in board.free_mates
            or HEALER not in _open_seats(ask, board.current(ask))
        ):
            continue
        could = _could_heal(board, ask, releasable)
        if could:
            counts[ask.guild] += 1
            names.setdefault(ask.guild, set()).update(could)
    return {g: (n, frozenset(names[g])) for g, n in counts.items()}


def _answers_to(board: _Board, ask: Ask, spoken: set) -> list:
    """The new yeses to one ask (_picks), each worded; each answerer joins
    `spoken`."""
    door = board.doors[ask.target]
    out = []
    # Lines already chosen for another helper on this ask are avoided too, so
    # two helpers never emit the same nonempty sentence (#3683); both keep
    # their yes replies. `said` carries each member's own recent wording.
    chosen: list = []
    for role, name, stance, need in _picks(board, ask, spoken):
        said = board.said.get(name, ())
        if isinstance(said, Mapping):
            avoid = {**said, **{line: 0 for line in chosen}}
        else:
            avoid = [*said, *chosen]
        line = answer_line(
            name,
            role,
            stance,
            door,
            need,
            # vary by the ask's id (#1636): the same member answering
            # two asks does not say the identical sentence twice.
            vary=ask.id,
            avoid=avoid,
        )
        out.append(Reply(ask.id, name, role, stance, line))
        if line:
            chosen.append(line)
        spoken.add(name)
    return out


def ask_shape(board: _Board, mate: Mate, guild: str) -> str:
    """The shape of group this asker's guild can seat now: a free member within
    BAND_SPREAD of it (itself included) that takes the tank seat, and one that
    takes the healer seat (can_take: a real tank, a real healer)."""
    level = int(mate.member.level)
    near = [
        m
        for m in board.free.values()
        if m.guild == guild and abs(int(m.level) - level) <= guildrun.BAND_SPREAD
    ]
    return guildrun.shape_key(
        any(can_take(m, TANK) for m in near), any(can_take(m, HEALER) for m in near)
    )


def _may_ask_for(member: guildrun.Member, door, faction: str, guildmates=()) -> bool:
    """Whether this member may ask for `door`: the door fits its level, a
    tank or healer can take its own seat there (can_take, the bosses' level),
    and a keyed wing's key is carried by the asker or a free guildmate
    (guildrun.opens_for): nobody asks for a door nobody free can open."""
    if not guildrun.fitting_doors([member.level], [door], faction):
        return False
    if not guildrun.opens_for([member, *guildmates], door):
        return False
    mine = role_of(member)
    return mine == DPS or can_take(member, mine, door)


def _free_guildmates(board: _Board, guild: str) -> list:
    """Every member of `guild` free now: whose keys a keyed ask may count on."""
    return [m for m in board.free.values() if m.guild == guild]


def _levels_with_another_door(board: _Board, guild: str) -> list:
    """The levels of the guild's free members who may ask for a door that is
    not resting. An ask already out for that door, or a recent one that came
    to nothing, does not count against it: those pass within hours, and a
    lapsed ask must not send the guild back to the door it keeps losing."""
    if guild not in board.other_doors:
        faction = board.factions.get(guild, "")
        guildmates = _free_guildmates(board, guild)
        board.other_doors[guild] = [
            int(member.level)
            for member in guildmates
            if member.name not in board.lent
            and seatable(member)
            and any(
                not _record(board, guild, need.keyword).rests(
                    board.now, exempt_bad_record=need.exempt_bad_record
                )
                and need.keyword in board.doors
                and _may_ask_for(member, board.doors[need.keyword], faction, guildmates)
                for need in board.needs.get(member.name, [])
            )
        ]
    return board.other_doors[guild]


def _record(board: _Board, guild: str, keyword: str) -> guildrun.GuildDoor:
    return board.door_runs.get((guild, keyword), guildrun.NO_GUILD_DOOR)


def _rests(
    board: _Board, guild: str, mate: Mate, keyword: str, *, need: Need | None = None
) -> bool:
    """Whether the door is resting for the guild (#4457, #4863), and somebody
    free within BAND_SPREAD of this asker, itself included, needs another one.
    With no other door for a party of its level, the guild still goes. A
    member's class quest or attunement is exempt from the 24h bad-record cap."""
    exempt = bool(need is not None and need.exempt_bad_record)
    return _record(board, guild, keyword).rests(
        board.now, exempt_bad_record=exempt
    ) and any(
        abs(level - int(mate.member.level)) <= guildrun.BAND_SPREAD
        for level in _levels_with_another_door(board, guild)
    )


def _rested_words(board: _Board, name: str, mate: Mate, guild: str) -> str:
    """The resting doors this asker needs and is not offered, each with the
    runs that rest it (GuildDoor.words); "" when none."""
    by_keyword: dict = {}
    for n in board.needs.get(name, []):
        by_keyword.setdefault(n.keyword, []).append(n)
    return "; ".join(
        _record(board, guild, k).words(guild, board.doors[k].place)
        for k, k_needs in by_keyword.items()
        if k in board.doors
        and all(_rests(board, guild, mate, k, need=n) for n in k_needs)
    )


def _asker_choice(board: _Board, name: str, mate: Mate, guild: str, asked: set):
    """(rank, name, mate, options, band, shape) for this member's ask, or None.

    `options` are DoorOptions, best need first, one per door: never a door the
    guild already has an ask out for. Doors are offered in tiers, the first
    tier that has any: doors the guild has not cleared with a good record,
    then ones it has not cleared that are failing for the shape of group it
    can seat (guildrun.ShapeRecord.failing), then doors it has cleared.
    Within an uncleared tier only the lowest door is offered: level order.
    Failing is a preference, not a ban: a failing door reopens only
    RECORD_DAYS after its last run and cannot be run while closed, so a ban
    stopped Cave asking for anything at levels 15 to 19. Cleared ranks last
    because guilds clear dungeons in level order: Jev, offered Ragefire beside
    Wailing Caverns, kept sending Bonkers back to the Ragefire it had cleared.
    A door resting for the guild (_rests, #4457) is in no tier.

    A RAID RECIPE NOBODY IN THE GUILD KNOWS GOES FIRST (#893). From
    guildrun.RAID_RECIPE_LEVEL up, a door in the tier that drops one and fits
    the asker within guildrun.RECIPE_FIT_SLACK levels of the best fit is asked
    for ahead of the level order, which is still offered beside it. AT THE
    LEVEL CAP THE HIGHEST NEED GOES FIRST INSTEAD (#3751): a capped asker
    levels nothing and its pre-raid list is the Molten Core goal's next
    sub-goal, so from campaignplan.LEVEL_CAP the recipe door ranks behind the
    needs - and a door that is both is offered once, as the need it is.
    """
    faction = board.factions.get(guild, "")
    band = guildrun.band_of([mate.member.level])
    shape = ask_shape(board, mate, guild)
    options, done = _tiered_options(board, name, mate, guild, asked, band, shape)
    recipe_option = _recipe_option(board, mate.member, guild, faction, options)
    # LEVEL ORDER WITHIN A TIER: of the doors a guild has not cleared, only the
    # lowest is offered, so Jev cannot skip ahead (it chose Shadowfang Keep for
    # Cave over the Deadmines it had never cleared). Cleared doors keep them all.
    if options and options is not done:
        lowest = min(o.door.floor for o in options)
        options = [o for o in options if o.door.floor == lowest]
    # AT THE LEVEL CAP THE OWN NEED LEADS (#3751): a capped asker gains no
    # experience and its pre-raid list is the Molten Core goal's next
    # sub-goal, so its highest need is asked for ahead of the recipe hunt.
    # Below the cap the recipe still goes first (#893).
    if int(mate.member.level) >= campaignplan.LEVEL_CAP:
        options = _needs_first(recipe_option, options)
    else:
        options = _recipe_first(recipe_option, options)
    options = _fire_first(board, name, mate, guild, asked, options)
    options = _fragment_first(board, name, mate, guild, asked, options)
    if not options:
        return None
    return (options[0].need.rank, name, mate, tuple(options), band, shape)


def _fire_allowed(board: _Board, guild: str, name: str) -> bool:
    """Whether `name` in `guild` may post a fire-gear ask today (#4750)."""
    return (
        name not in board.fire_askers_today
        and board.fire_asks_today[guild] < FIRE_ASKS_PER_GUILD_DAY
    )


def _fire_first(board: _Board, name: str, mate: Mate, guild: str, asked, options):
    """Put a tank/healer fire-gear need ahead of cleared-tier ordering (#4750),
    strictly behind attunement and any class quest."""
    if not _fire_allowed(board, guild, name):
        return options
    if any(o.need.attunement or o.need.class_quest for o in options):
        return options
    faction = board.factions.get(guild, "")
    guildmates = _free_guildmates(board, guild)
    band = guildrun.band_of([mate.member.level])
    shape = ask_shape(board, mate, guild)
    for need in board.needs.get(name, []):
        if not need.fire_gear or (guild, need.keyword) in asked:
            continue
        door = board.doors.get(need.keyword)
        if door is None or (name, door.keyword) in board.recent_doors:
            continue
        if not _may_ask_for(mate.member, door, faction, guildmates):
            continue
        if _rests(board, guild, mate, door.keyword, need=need):
            continue
        record = board.records.get(
            (door.keyword, band, shape), guildrun.NO_SHAPE_RECORD
        )
        if record.failing:
            continue
        first = DoorOption(need, door, record)
        return [first] + [o for o in options if o.door.keyword != door.keyword]
    return options


def _fragment_first(board: _Board, name: str, mate: Mate, guild: str, asked, options):
    """`options` with the Core Fragment's door put first (#4101).

    A member holding Attunement to the Core without its fragment asks for
    Blackrock Depths ahead of the tiers and the level order: a door the guild
    already cleared, or one above a lower door still uncleared, is still the
    only one that drops the fragment. Every bar on an ask still holds: the
    guild's own ask out for the door, the member's recent ask for it, the door's
    rest (_rests) and the door fitting its level (_may_ask_for)."""
    need = next((n for n in board.needs.get(name, []) if n.attunement), None)
    if need is None or (guild, need.keyword) in asked:
        return options
    door = board.doors.get(need.keyword)
    if door is None or (name, door.keyword) in board.recent_doors:
        return options
    if _rests(board, guild, mate, door.keyword, need=need):
        return options
    faction = board.factions.get(guild, "")
    if not _may_ask_for(mate.member, door, faction, _free_guildmates(board, guild)):
        return options
    shape = ask_shape(board, mate, guild)
    record = board.records.get(
        (door.keyword, guildrun.band_of([mate.member.level]), shape),
        guildrun.NO_SHAPE_RECORD,
    )
    first = DoorOption(need, door, record)
    return [first] + [o for o in options if o.door.keyword != door.keyword]


def _tiered_options(
    board: _Board, name: str, mate: Mate, guild: str, asked: set, band, shape
):
    """(options, done): the first tier of DoorOptions that has any, and the
    cleared tier, as _asker_choice describes them."""
    faction = board.factions.get(guild, "")
    guildmates = _free_guildmates(board, guild)
    options, failing, done, seen = [], [], [], set()
    for need in board.needs.get(name, []):
        if need.fire_gear and not _fire_allowed(board, guild, name):
            continue
        door = board.doors.get(need.keyword)
        if door is None or door.keyword in seen or (guild, door.keyword) in asked:
            continue
        if (name, door.keyword) in board.recent_doors:
            continue
        if not _may_ask_for(mate.member, door, faction, guildmates):
            continue
        if _rests(board, guild, mate, door.keyword, need=need):
            continue
        record = board.records.get(
            (door.keyword, band, shape), guildrun.NO_SHAPE_RECORD
        )
        seen.add(door.keyword)
        option = DoorOption(need, door, record)
        if (guild, door.keyword) in board.cleared:
            done.append(option)
        elif record.failing:
            failing.append(option)
        else:
            options.append(option)
    return options or failing or done, done


def _recipe_first(recipe_option, options: list) -> list:
    """`options` with the raid-recipe option, when there is one, put first."""
    if recipe_option is None:
        return options
    return [recipe_option] + [
        o for o in options if o.door.keyword != recipe_option.door.keyword
    ]


def _needs_first(recipe_option, options: list) -> list:
    """`options` in the needs' own order, the raid-recipe option - when there
    is one and no need already offers its door - offered behind them (#3751)."""
    if recipe_option is None:
        return options
    if any(o.door.keyword == recipe_option.door.keyword for o in options):
        return options
    return [*options, recipe_option]


def _recipe_option(board: _Board, member, guild: str, faction: str, options: list):
    """The option whose door guildrun.fitting_doors puts first for a raid
    recipe nobody in the guild knows, with that recipe named; else None."""
    recipes = board.recipes.get(guild)
    if not recipes or not options:
        return None
    levels = [member.level]
    order = guildrun.fitting_doors(
        levels, [o.door for o in options], faction, recipes=recipes
    )
    recipe = guildrun.door_recipe(order[0], recipes, levels) if order else ""
    if not recipe:
        return None
    option = next((o for o in options if o.door.keyword == order[0].keyword), None)
    return replace(option, recipe=recipe) if option is not None else None


def _post(
    guild: str, name: str, mate: Mate, options: tuple, band: str = "", shape: str = ""
) -> Post:
    roles = list(SEATS)
    roles.remove(role_of(mate.member))
    post = Post(
        guild=guild,
        asker=name,
        kind=KIND_DUNGEON,
        target="",
        target_label="",
        roles_needed=roles_text(roles),
        reason="",
        said="",
        options=tuple(options),
        band=band,
        shape=shape,
    )
    return asking_for(post, options[0])


def asking_for(post: Post, option: DoorOption) -> Post:
    """The post, asking for `option`'s door with its own need and line."""
    door, need = option.door, option.need
    return replace(
        post,
        target=door.keyword,
        target_label=door.place[:96],
        reason=(
            guildrun.recipe_words(option.recipe) if option.recipe else ask_reason(need)
        ),
        said=ask_line(post.asker, door, list(roles_of(post.roles_needed)), need),
    )


# --- which door to ask for: Jev (#584) -----------------------------------------
#
# The asker's best need picks the door (the heuristic). When it could ask for
# more than one door, Jev is asked which, once, the way guildrun.decide asks:
# the same client, a two-second queue for a slot, act at guildrun's floor, and
# below the floor or with no answer the heuristic's door stands. Each option
# carries what the asker would gain there and the door's record for the shape
# of group its guild can seat, the runs the finder turned away included.

KIND_ASK_DOOR = "guild_ask_door"


def door_criteria(post: Post) -> dict:
    """keyword -> what asking for that door means, with its record."""
    out = {}
    best_item = (
        post.options[0].need.item
        if post.options and post.options[0].need is not None
        else ""
    )
    for option in post.options:
        door, need = option.door, option.need
        gain = ask_reason(need) or "experience at this level"
        if option.recipe:
            gain += "; it drops %s, a raid recipe nobody in the guild knows" % (
                option.recipe
            )
        serves_best = door.keyword == post.target or (
            best_item and need is not None and need.item == best_item
        )
        need_tag = " (serves the asker's stated best need)" if serves_best else ""
        out[door.keyword] = (
            "%s, for levels %d to %d; the asker would gain %s%s; record for groups "
            "of shape %s at band %s: %s"
            % (
                door.place,
                door.floor,
                door.ceiling,
                gain,
                need_tag,
                post.shape,
                post.band,
                option.record.words(),
            )
        )
    return out


def door_state(post: Post) -> dict:
    return {
        "guild": post.guild,
        "asker": post.asker,
        "level_band": post.band,
        "group_shape": post.shape,
        "stated_best_need": post.reason or "experience at this level",
        "stated_best_need_door": post.target,
        "how_runs_are_judged": (
            "cleared = the dungeon finder marks the dungeon finished; a wipe, an "
            "abandoned run or a timeout is a failure; a group the finder turns "
            "away never got in"
        ),
    }


def door_question(post: Post) -> dict:
    return {
        "door": jev.choice(
            "A member of a World of Warcraft guild is about to ask guildmates in "
            "guild chat to run a dungeon with it. Choose the dungeon it should "
            "ask for: one a group of this shape can clear and get into, where it "
            "gains the most. Each option says what the asker would gain and how "
            "groups of this shape have done there. Rank the asker's stated best "
            "need ahead of historical clear rate among eligible doors: prefer a "
            "door that serves the stated best need unless groups of this shape "
            "keep wiping there or the dungeon finder keeps turning them away.",
            door_criteria(post),
        )
    }


def _skips_nonfailing_best_need(post: Post, option: DoorOption) -> bool:
    """Whether `option` skips a best-need door that has not failed for its shape."""
    if not post.options or post.options[0].recipe:
        return False
    best_need = post.options[0].need
    if best_need is None:
        return False
    best_item = best_need.item
    serving = [
        candidate
        for candidate in post.options
        if candidate.need is not None and candidate.need.item == best_item
    ]
    return bool(
        serving
        and any(not candidate.record.failing for candidate in serving)
        and option not in serving
    )


async def choose_door(client, post: Post, environ=None) -> tuple:
    """(post, judgment or None): use Jev's door when its answer respects the
    best-need rule, else the heuristic's. None when fewer than two doors are
    offered or this kind is off."""
    if len(post.options) < 2:
        return post, None
    rule = guildrun.policy(KIND_ASK_DOOR, environ)
    if rule.mode == jev.OFF:
        return post, None
    criteria = door_criteria(post)
    base = guildrun.GuildJudgment(
        kind=KIND_ASK_DOOR,
        subject=post.guild[:12],
        holder=post.asker[:12],
        heuristic=post.target,
        heuristic_why="the asker's best need: %s" % (post.reason or "its level"),
        mode=rule.mode,
        item_name=("band %s %s: %s" % (post.band, post.shape, ", ".join(criteria)))[
            :120
        ],
        facts=json.dumps(criteria, separators=(",", ":"))[:1000],
    )
    outcome = await client.ask(
        KIND_ASK_DOOR, door_state(post), door_question(post), 2.0
    )
    if outcome.answers is None:
        return post, replace(base, status=outcome.status, latency_ms=outcome.latency_ms)
    answer = outcome.answers["door"]
    judgment = replace(
        base,
        status=outcome.status,
        latency_ms=outcome.latency_ms,
        model=outcome.model,
        jev=answer.choice,
        confidence=answer.confidence,
        probabilities=answer.probabilities,
        acted=rule.acted(
            post.target,
            answer.choice,
            answer.confidence,
            can_act=answer.choice in criteria,
        ),
    )
    # jev.parse admits only an offered option and `can_act` gates JEV on it,
    # so the chosen door is always one of the options; a door that is not
    # still keeps the heuristic's rather than failing the pass.
    option = next((o for o in post.options if o.door.keyword == judgment.chosen), None)
    if judgment.chosen == post.target or option is None:
        return post, judgment
    if _skips_nonfailing_best_need(post, option):
        return post, replace(judgment, acted=jev.HEURISTIC)
    return asking_for(post, option), judgment


def _recent_askers(asks: list, now) -> set:
    """Members whose last ask came to nothing within ASK_COOLDOWN_MINUTES."""
    return {
        a.asker
        for a in asks
        if a.state not in LIVE_ASKS
        and _minutes_since(a.created_at, now) < ASK_COOLDOWN_MINUTES
    }


def _as_closed(asks: list, expire: list, cancel: list) -> list:
    """`asks` with the ones this pass ends set to how they end (#1636).

    THE ASK THAT LAPSES THIS PASS BARS ITS DOOR THIS PASS. The rows are read
    before the pass closes anything, so an ask whose time ran out a moment
    ago still reads `open`. Reading the bars from those rows let the same
    member post the same door in the very pass its last ask lapsed: on
    wow-dev, 2026-11-08, Bluk's Maraudon ask lapsed at 00:54:40 and Bluk
    asked for Maraudon again at 00:54:56, and the same for Workwork and
    others, so the guild feed read ask, ask, ask. The long per-door bar and
    the short per-member bar both read the closed states from here."""
    ended = {ask_id: EXPIRED for ask_id, _asker, _line in expire}
    ended.update({ask_id: CANCELLED for ask_id in cancel})
    return [replace(a, state=ended[a.id]) if a.id in ended else a for a in asks]


def _recent_doors(asks: list, now) -> set:
    """(asker, door) pairs whose ask EXPIRED within the long repeat bar
    (#1636). Only an expiry counts: an ask that ran, or one cancelled
    because its asker left, is not an ask that came to nothing, and the
    member may be offered that door again on the short bar alone."""
    return {
        (a.asker, a.target)
        for a in asks
        if a.state == EXPIRED
        and _minutes_since(a.created_at, now) < ASK_REPEAT_COOLDOWN_MINUTES
    }


def _near_guildmates(board: _Board, guild: str, spoken: set, level: int) -> int:
    """How many members of `guild` who could come now stand within
    BAND_SPREAD of `level`, the asker included. Lent members and members spoken
    for by another ask do not count; recent askers still do."""
    return sum(
        1
        for name, mate in board.free_mates.items()
        if mate.member.guild == guild
        and name not in board.lent
        and name not in spoken
        and seatable(mate.member)
        and abs(int(mate.member.level) - int(level)) <= guildrun.BAND_SPREAD
    )


def _best_askers(
    board: _Board, guild: str, barred: set, asked: set, spoken: set
) -> list:
    """This guild's members with a need to ask for, strongest first."""
    choices = []
    for name, mate in board.free_mates.items():
        if mate.member.guild != guild or name in barred or name in board.lent:
            continue
        if not seatable(mate.member):
            continue
        choice = _asker_choice(board, name, mate, guild, asked)
        if choice:
            company = _near_guildmates(board, guild, spoken, mate.member.level)
            choices.append(
                (
                    _asker_tier(mate.member, company=company >= ASKER_COMPANY_MIN),
                    choice,
                )
            )
    choices.sort(key=lambda c: (c[0], c[1][0], c[1][1]))
    return [choice for _tier, choice in choices]


def _pass_askers(board: _Board, guild: str, barred: set, asked: set, spoken: set):
    """This guild's askers for one pass, at most NEW_ASKS_PER_PASS of them.

    Each is chosen after the ones before it count as spoken for, so they are
    not company for it and do not ask twice. `barred` and `asked` stay as they
    stood at the start of the pass.
    """
    taken: set = set()
    for _ in range(NEW_ASKS_PER_PASS):
        choices = _best_askers(board, guild, barred | taken, asked, spoken | taken)
        if not choices:
            return
        taken.add(choices[0][1])
        yield choices[0]


def _asker_tier(member: guildrun.Member, environ=None, company=True) -> int:
    """Rank under-level healers, other raid seats, then other members.

    Use the approved tree for raid seats and put members at the gate last.
    A member under the gate keeps its tier only with enough company; else it
    joins tier 3. With SEATS_LEVEL_FIRST off, every member shares a tier.
    """
    env = os.environ if environ is None else environ
    raw = str(env.get(SEATS_LEVEL_FIRST_ENV, "") or "").strip().lower()
    if raw in ("off", "0", "false", "no"):
        return 0
    if int(member.level) >= ORDER_LEVEL_GATE or not company:
        return 3
    if not member.target_tree:
        return 2
    return (
        0
        if raidroles.fits_seat(
            member.class_id, member.target_tree, raidroles.SEAT_HEALER
        )
        else 1
    )


def _turn_order(guilds, asks: list) -> list:
    """The guilds in the order they ask: the one whose last ask is oldest first,
    one that has never asked before any. Alphabetical order let Bonkers take the
    realm's room every pass and Cave asked nothing for an hour (2026-10-05)."""
    last: dict = {}
    for a in asks:
        when = a.created_at
        if when is not None and (a.guild not in last or when > last[a.guild]):
            last[a.guild] = when
    return sorted(guilds, key=lambda g: (g in last, last.get(g) or 0, g))


def _tank_supply(board: _Board, guild: str, spoken: set) -> tuple[bool, int]:
    """(guild_has_tanks, available_tanks) for capping tank-needing asks (#4863).

    Counts free tanks not already spoken for plus tanks held only by a waiting
    battleground queue (`board.releasable_tanks`) so a guild whose tanks are
    all queued still opens one ask to release a tank."""
    has_tanks = any(
        m.member.guild == guild and role_of(m.member) == TANK for m in board.all_mates
    )
    free_tanks = {
        m.name
        for m in board.free_mates.values()
        if m.member.guild == guild
        and role_of(m.member) == TANK
        and m.name not in spoken
    }
    releasable = {
        m.name
        for m in board.all_mates
        if m.member.guild == guild
        and role_of(m.member) == TANK
        and m.name in board.releasable_tanks
    }
    return has_tanks, len(free_tanks | releasable)


def _open_needing_tank(board: _Board, still: list) -> dict:
    """guild -> count of live asks still missing a tank seat."""
    counts: dict = {}
    for a in still:
        if TANK in _open_seats(a, board.current(a)):
            counts[a.guild] = counts.get(a.guild, 0) + 1
    return counts


def _new_asks(board: _Board, asks: list, still: list, spoken: set, room: int) -> list:
    """The free member with the strongest need asks, per guild, while the
    realm has room for another group and its guild has room for another ask."""
    barred = spoken | _recent_askers(asks, board.now)
    asked = {(a.guild, a.target) for a in still}
    open_in = collections.Counter(a.guild for a in still)
    needing_tank = _open_needing_tank(board, still)
    # Every live ask may become a group, so they count against the room.
    spare = max(0, int(room) - len(still))
    posts = []
    for guild in _turn_order({m.member.guild for m in board.free_mates.values()}, asks):
        if spare <= 0:
            break
        if open_in[guild] >= MAX_OPEN_ASKS_PER_GUILD:
            continue
        has_tanks, tank_cap = _tank_supply(board, guild, spoken)
        for _rank, name, mate, options, band, shape in _pass_askers(
            board, guild, barred, asked, spoken
        ):
            post = replace(
                _post(guild, name, mate, options, band, shape),
                rested=_rested_words(board, name, mate, guild),
            )
            needs_tank = TANK in roles_of(post.roles_needed)
            if needs_tank and has_tanks and needing_tank.get(guild, 0) >= tank_cap:
                continue
            # A member who has asked for this door before says it
            # differently this time (#1636): the intent is the same, the
            # sentence is not the one they used last time.
            prior = sum(1 for a in asks if a.asker == name and a.target == post.target)
            if prior:
                door = board.doors[post.target]
                post = replace(
                    post,
                    said=ask_line(
                        name,
                        door,
                        list(roles_of(post.roles_needed)),
                        options[0].need,
                        vary=prior,
                    ),
                )
            posts.append(post)
            if options and options[0].need.fire_gear:
                board.fire_asks_today[guild] += 1
                board.fire_askers_today.add(name)
            if needs_tank:
                needing_tank[guild] = needing_tank.get(guild, 0) + 1
            spare -= 1
    return posts


def _spoken(board: _Board, still: list) -> set:
    """Spoken for: an asker with a live ask, a member with a live yes."""
    return {a.asker for a in still} | {
        ans.member for a in still for ans in board.current(a) if ans.state == YES
    }


def _replies(board: _Board, still: list, complete: set, spoken: set) -> list:
    """New yeses to every ask still short, the ask nearest a full group first.

    NEAREST FULL FIRST, THEN OLDEST (2026-10-05). Oldest first sent Bonkers'
    one free tank to an older ask with no healer while a newer one held its
    healer and three damage dealers and lacked only the tank, so neither ever
    formed. The ask with the fewest open seats takes the scarce answer.
    """
    replies = []
    order = sorted(still, key=lambda a: (len(_open_seats(a, board.current(a))), a.id))
    for ask in order:
        if ask.id not in complete and ask.asker in board.free_mates:
            replies += _answers_to(board, ask, spoken)
    return replies


def plan_pass(
    mates: list,
    held: dict,
    asks: list,
    answers: list,
    needs: dict,
    all_doors: list,
    entrances: dict,
    now,
    room: int,
    can_form: bool,
    campaigns=(),
    records=None,
    cleared=None,
    lent=(),
    recipes=None,
    door_runs=None,
    releasable_tanks=frozenset(),
    fire_asks_today=None,
    fire_askers_today=frozenset(),
    wipe_barred_doors=frozenset(),
    class_quest_doors=None,
    releasable_healers=frozenset(),
) -> Pass:
    """One pass of the social layer.

    mates     every online guild member read this pass (Mate), free or not
    held      name -> why_not reason for the members who are not free; a
              member mid-job is held by the caller with its own reason
    asks      Ask rows: the live ones and every one made within the cooldown
    answers   Answer rows for those asks
    needs     name -> [Need], best first (needs_for)
    room      groups the realm may still start (the cap less the runs out);
              live asks count against it, and no new ask is posted without it
    can_form  whether the realm's spacing lets a group start this pass
    campaigns family campaign rows (CAMPAIGNS_SQL)
    records   guildrun.shape_records over the guild's runs: no member asks
              for a door failing for the shape its guild can seat
    lent      family members free to a tank or healer seat while their
              family is idle (familyseat.lendable): they answer for those
              seats only and never ask
    recipes   guild -> guildrun.unknown_recipes: from guildrun.RAID_RECIPE_LEVEL
              up, an asker asks first for a door dropping one (#893)
    door_runs guildrun.guild_doors: no member asks for a door resting for its
              guild while a party of its level has another (#4457)
    releasable_healers healers held only by a waiting battleground queue: an
              ask no healer answers names those who could (Pass.healers_short)

    In order: asks that end now close, a full ask forms, the asks still short
    draw yeses, and members with a need ask.
    """
    board = _board(
        mates,
        held,
        answers,
        needs,
        all_doors,
        entrances,
        now,
        records,
        cleared,
        lent,
        recipes,
    )
    board.class_quest_doors = dict(class_quest_doors or {})
    live = [a for a in asks if a.state in LIVE_ASKS and a.kind == KIND_DUNGEON]
    expire, cancel, withdraw, still = _close(board, live)
    # The bars read the asks as this pass leaves them, not as they were read.
    asks = _as_closed(asks, expire, cancel)
    board.wipe_barred_doors = frozenset(wipe_barred_doors or ())
    board.recent_doors = _recent_doors(asks, now) | set(board.wipe_barred_doors)
    board.said = guildsaid.lately(answers, now)
    board.gone = set(withdraw)
    board.door_runs = dict(door_runs or {})
    board.all_mates = tuple(mates)
    board.releasable_tanks = frozenset(releasable_tanks or ())
    board.fire_asks_today = collections.Counter(fire_asks_today or {})
    board.fire_askers_today = set(fire_askers_today or ())
    form, filled = _form(board, still, can_form)
    complete = set(filled) | ({form.ask.id} if form else set())
    spoken = _spoken(board, still)
    replies = _replies(board, still, complete, spoken)
    posts = _new_asks(board, asks, still, spoken, room)
    posts += campaign_posts(campaigns, asks, board.doors, now)
    quiet = not (posts or replies or form)
    notes = (
        ("%d ask(s) open, nobody new to answer" % len(still),)
        if quiet and still
        else ()
    )
    return Pass(
        expire=tuple(expire),
        cancel=tuple(cancel),
        withdraw=tuple(withdraw),
        filled=tuple(filled),
        posts=tuple(posts),
        replies=tuple(replies),
        form=form,
        notes=notes,
        healers_short=_healers_short(board, still, replies, releasable_healers),
    )


def _seat_for(member: guildrun.Member, open_seats: list, door=None) -> str:
    """The seat this member answers for at `door`: its own tree's seat when
    open and it stands at the door's bosses' level (can_take), a tank or
    healer seat its class can take untalented, else damage when its tree is
    not a tank or healer tree, else none."""
    mine = role_of(member)
    if mine in open_seats and (
        can_take(member, mine, door) if mine != DPS else member.deals_damage()
    ):
        return mine
    if not member.played_tree:
        for seat_name in (TANK, HEALER):
            if seat_name in open_seats and can_take(member, seat_name, door):
                return seat_name
    return DPS if DPS in open_seats and member.deals_damage() else ""


def _said_since(asks: list, head: str, keyword: str, started) -> bool:
    return started is not None and any(
        a.asker == head
        and a.target == keyword
        and a.created_at is not None
        and a.created_at >= started
        for a in asks
    )


def _campaign_post(row: dict, asks: list, doors: dict, now) -> Post | None:
    head = str(row.get("family") or "")
    keyword = str(row.get("keyword") or "")
    guild = str(row.get("guild_name") or "")
    started = row.get("started_at")
    door = doors.get(keyword)
    if not head or not guild or door is None:
        return None
    if _minutes_since(started, now) >= ASK_MINUTES:
        return None
    if _said_since(asks, head, keyword, started):
        return None
    line = _pick(_ASK_CAMPAIGN, head, keyword).format(place=door.place)
    return Post(
        guild=guild,
        asker=head[:12],
        kind=KIND_DUNGEON,
        target=keyword,
        target_label=door.place[:96],
        roles_needed="",
        reason=_fit("%s's family campaign" % head, 160),
        said=_fit(line, 255),
        state=RAN,
    )


def campaign_posts(campaigns, asks: list, doors: dict, now) -> list:
    """A family head says its campaign's dungeon in guild chat, once, within
    ASK_MINUTES of the queue starting it. The family is its own group and its
    campaign runs as before, so the ask is recorded as ran at once (no guild
    run row: run_id stays NULL) and nobody is asked to answer it."""
    posts = (_campaign_post(row, asks, doors, now) for row in campaigns or ())
    return [p for p in posts if p is not None]


def census(mates: list, held: dict) -> str:
    """Per guild: members read, how many are free to answer an ask, and why
    the rest are held, most common first. An ask that draws no tank or healer
    is explained by this line, not by guessing (2026-10-05)."""
    out = []
    for guild in sorted({m.member.guild for m in mates}):
        names = [m.name for m in mates if m.member.guild == guild]
        reasons = collections.Counter(held[n] for n in names if n in held)
        free = len(names) - sum(reasons.values())
        detail = ", ".join("%s %d" % (why, n) for why, n in reasons.most_common(5))
        out.append(
            "%s %d read, %d free%s"
            % (guild, len(names), free, "; held: " + detail if detail else "")
        )
    return " | ".join(out) or "no guild member was read"


def healer_census(mates: list, held: dict, queued=()) -> str:
    """Per guild, each member who may heal a group and what holds it. The
    census counts reasons over the whole guild, so an ask that ended for want
    of a healer alone was not explained by it."""
    out = []
    for guild in sorted({m.member.guild for m in mates}):
        names = sorted(
            m.name
            for m in mates
            if m.member.guild == guild and role_of(m.member) == HEALER
        )
        if names:
            out.append(
                "%s: %s"
                % (
                    guild,
                    ", ".join(
                        "%s %s"
                        % (
                            n,
                            "waits in a battleground queue"
                            if n in held and n in queued
                            else held.get(n, "free"),
                        )
                        for n in names
                    ),
                )
            )
    return " | ".join(out)
