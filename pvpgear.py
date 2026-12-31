"""PvP for upgrades: a member whose next upgrade is PvP gear earns it (#589).

THE DECISION (#530, binding). PvP is for gear. A member whose next upgrade by
the gear scorer is a PvP item queues battlegrounds with anyone of its faction,
grinds honor until it can pay, and buys the item at the vendor. Mostly at 60;
below 60 only for a strong upgrade. On this 3.3.5 server every level 60 PvP
reward is sold for honor alone, with no rank and no reputation gate (#520).

THE NEXT UPGRADE (`next_upgrade`). gearscore's own order: the pre-raid list
first, then the raid list once nothing pre-raid beats what is worn. The PvP
stock the member's side can buy competes in the pre-raid round, because it is
bought now, not raided for. Every candidate is scored by guildsocial.drop_gain,
which is gearscore's score gated by recap.verdict (class, proficiency, armor
grade, required level) and asks for MIN_GAIN_SHARE over the worn piece. Across
slots the largest gain is the next upgrade. When that item is a PvP item the
member's activity becomes "PvP for <item>".

STRONG ENOUGH (`wants`). At LEVEL_CAP any such upgrade counts. Below it the
member must gain at least STRONG_BELOW_CAP of the worn piece's score (an empty
slot always does), because a member still levelling outgrows a blue in a few
levels and its time is better spent levelling.

WHICH BATTLEGROUND (`battleground_for`). The vendor names the currency. A
battleground's own supply officer (Stormpike or Frostwolf, Silverwing or
Warsong, Arathor or Defilers) sells for honor, and the member earns it in that
battleground, the way a player grinds its reputation there. A legacy rank
quartermaster takes honor from any battleground: the member follows a
guildmate already queued for one this pass, so they go in together, else the
first of HONOR_ORDER its level fits. Brackets are this realm's own (#520):
Alterac Valley 51-60, Warsong Gulch from 10, Arathi Basin from 20.

ONLY AN ITEM IT CAN BUY WHERE IT STANDS (`offers_on`). On wow-dev on
2026-10-05 ten Cave and five Bonkers members held the 300 honor for a Warsong
Gulch reward from 07:00 to 08:01 UTC and bought nothing. Both supply officers
stand on Kalimdor (map 1), while the Undead buyers were in Tirisfal and
Silverpine (map 0), the Draenei and the Blood Elf on map 530 and the Humans in
Elwynn: every walk came back "no vendor on this map sells that item to this
character", because a vendor walk stays on its map and no guild walk boards
a boat. So a member counts only the stock whose vendor has a spawn on the
map it stands on; on another continent it levels and travels as before,
and PvP takes over when its travels bring it to the vendor's continent.

THE CROSSING TO THE VENDOR (#603, slice 1, outbound only). Decided on
2026-10-26: a buyer that already holds the honor takes the boat or zeppelin
to the vendor's continent, as a player would, but only while its family is
idle in town, so the trip never pulls a member out of a run, a quest walk or
a group. The bridge reads the gate per member (`Crossing`): the member is in
no step, run or walk and its family is idle in town (`family_idle_in_town`),
the dock serves it (`dock_reachable`: no wall the module named for that map,
no refusal still cooling, no walk to the berth that gave up on the ground),
and its last walk to a PvP vendor did not fail. With the gate open an offer
on the other classic continent counts when the member already holds its
price (`across`), and `next_move` makes it CROSS (`crossing_move`): one
`cross-to-map map:<id>` row (classquest.CROSSING_VERB), the module's own
crossing, written by the guild job step as the class quest's is. On the far
side the vendor stands on the member's map and the buy goes as before. With
the gate shut nothing changes: the member counts only the stock where it
stands. The trip back (#1649) is the same lone crossing: a buyer that carries
its purchase on the far continent while its family stands on the other one
crosses home (`return_move`), through the dock gate alone (the family need
not be idle: the buyer is in no run or group out there, and a stranded buyer
waits on no one). It starts no trip while the dock cannot be reached.
Inside a battleground the rule is not read: the member plays out its game.
An unread map is not a continent, so a member without a fresh snapshot
counts nothing.

A REPUTATION OR RANK GATE IS NEVER PICKED. Nothing here reads whether a
member meets one (character_reputation holds standing relative to a race's
base, which lives in Faction.dbc), so a line whose item asks for a
reputation faction or an honor rank is left out of the stock. Read on wow-dev
on 2026-10-05: none of the 739 honor lines of these vendors asks for either
(item_template RequiredReputationFaction and RequiredHonorRank are 0, and no
`conditions` row gates the two Warsong Gulch officers), so this leaves out
nothing today.

A BATTLEGROUND NEEDS A COHORT (`gate`, #959). A battleground does not start
until each team holds its minimum (`battleground_template.MinPlayersPerTeam`
of the world database, or the PVP_BG_MIN_PER_TEAM override), so two members
queueing alone sit in a queue that never pops while they skip their dungeon and
quest work. Per battleground, level bracket and faction, the gate counts the
members who want PvP, are online and idle, plus those already in the queue.
Only when every side that members must fill reaches its minimum does the whole
cohort queue, in the same pass; below it nobody queues and each member does
its ordinary job (GATHERING). Idle members of the bracket who need no upgrade
may fill the gap, and only when they close it. A queue that has not popped is
not left by its cohort, which stays WAITING, and the WAITING_MINUTES bound
asks again for a member whose queue silently dropped. A member whose `bg-leave` the module accepted does not
queue again for LEAVE_COOLDOWN_MINUTES; a refused or undelivered one is not a
leave. The counts are said in the cohort's line and in guild chat. Natural
play only: nothing is granted or teleported.

WHAT IT DOES NEXT (`next_move`):
  inside    standing in a battleground (the snapshot's map): it plays; nothing
            else is asked of it.
  carried   the bought item sits in its bags; the module's equip drive wears
            it, so nothing is bought or queued again.
  buy       its honor covers the price: walk to the vendor that stocks the
            item, named in the line, and buy it with an `honor:` ceiling at
            the price. A walk to it that failed is not asked again at once
            (guildjobs.pvp_walk_cooldown).
  cross     its honor covers the price and the vendor stands on the other
            classic continent: the module's boat or zeppelin crossing there
            (crossing_move), held while the crossing is under way.
  waiting   its newest `bg-queue` row was accepted (queued/already), did
            not fail, and is under WAITING_MINUTES old. Older, it is asked
            again (queue) and the member stays held meanwhile (Move.holds).
  queue     otherwise: `bg-queue <key>` (quadseven/mod-overseer, kind
            'guild'). A member that leads a group queues the group.

ATTUNEMENT COMES BEFORE PVP (`attuned_first`). A queued member is asked to no
dungeon, and the attunement to the Core needs a Blackrock Depths run, so a
raid seat that owes it neither queues nor fills a cohort, and an earlier queue
does not hold it. It leaves that queue (`leaves`) whatever errand it is on:
the module refuses a whole dungeon run over one named member still waiting in
one. It plays out a battleground it is already in, and still
spends honor it has.

SO DOES A CLASS QUEST. A raid seat with a class quest it can work on
(guildjobs.class_quest_first) is kept out of the queue the same way. One whose
quest can only wait queues as before.

GUILD CHAT (`chat_lines`). A member starting a PvP session (no PvP row for
CHAT_QUIET_MINUTES) says so in guild chat through the social layer's path
("Queueing AV for honor, anyone?"); a guildmate starting one for the same
battleground in the same pass answers that it is in. A member off to buy says
so once. Nothing here assigns anybody: each member queues for its own item.

PURE: rows in, decisions out. The bridge reads the rows and writes the steps.
"""

from __future__ import annotations

import math
import os
import zlib
from dataclasses import dataclass, replace

import classquest
import gearscore
import guildrun
import guildsocial

ENV_SWITCH = "PVP_FOR_UPGRADES"
LEVEL_CAP = 60
# LEVELLING COMES BEFORE PVP. A battleground queue that does not pop held a
# member under this level for hours, out of every dungeon and quest, while its
# raid seat stood still (7 of 42 seats below 60 ran no dungeon in a day). Below
# it a member neither seeks a PvP upgrade nor is drafted as a cohort filler.
LEVELLING_FIRST_LEVEL = LEVEL_CAP
# Below the cap, a PvP upgrade must add this share of the worn piece's score.
STRONG_BELOW_CAP = 0.3
# The PvP cooldown: a queue row this fresh is not asked again (guildjobs).
QUEUE_MINUTES = 15
# An accepted queue row holds the member WAITING this long. Nothing writes a
# PvP row while a member is inside, after a game ends or after a queue drops,
# so an unbounded wait held a member up to a day (#913). The bound spans two
# guild jobs passes (about 15m20s apart): a member still queued is asked again
# after it, the module answers "already", and the fresh row holds it again.
WAITING_MINUTES = 45
# A member with no PvP row this long starts a new session, and says so.
CHAT_QUIET_MINUTES = 60
ACTION = "pvp"
# After the module accepts its leave, a member does not queue again for this long.
LEAVE_COOLDOWN_MINUTES = 60
# A leave the core did not carry out is asked again this soon: it lets nobody
# out of a queue in a fight, and a fight is short.
LEAVE_RETRY_MINUTES = 4
# The realm's override of the minimum per team: "wsg=5,ab=8" (battleground key
# = players a team). Unset, the world database's own minimum rules.
ENV_MIN_PER_TEAM = "PVP_BG_MIN_PER_TEAM"


@dataclass(frozen=True)
class Battleground:
    key: str
    name: str
    short: str
    map_id: int
    min_level: int
    # The battleground_template.ID row that holds its team sizes.
    template_id: int = 0


AV = Battleground("av", "Alterac Valley", "AV", 30, 51, 1)
WSG = Battleground("wsg", "Warsong Gulch", "WSG", 489, 10, 2)
AB = Battleground("ab", "Arathi Basin", "AB", 529, 20, 3)
BATTLEGROUNDS = {bg.key: bg for bg in (AV, WSG, AB)}
BATTLEGROUND_MAPS = frozenset(bg.map_id for bg in BATTLEGROUNDS.values())
# Where honor comes from when any battleground pays it: Alterac Valley first,
# forty a side with the most bonus honor a win, then Arathi Basin, then
# Warsong Gulch, whose flag games run longest.
HONOR_ORDER = ("av", "ab", "wsg")

ALLIANCE, HORDE = "Alliance", "Horde"
# The PvP vendors of the 3.3.5 world data (#520): npc -> (the battleground
# whose supply officer it is, or "" for a legacy rank quartermaster, side).
PVP_VENDORS = {
    13216: ("av", ALLIANCE),
    13217: ("av", ALLIANCE),
    13218: ("av", HORDE),
    13219: ("av", HORDE),
    14753: ("wsg", ALLIANCE),
    14754: ("wsg", HORDE),
    15127: ("ab", ALLIANCE),
    15126: ("ab", HORDE),
    12781: ("", ALLIANCE),
    12784: ("", ALLIANCE),
    12785: ("", ALLIANCE),
    12805: ("", ALLIANCE),
    12793: ("", HORDE),
    12794: ("", HORDE),
    12795: ("", HORDE),
    12799: ("", HORDE),
}

# The PvP stock: every weapon and armor line the vendors above sell through
# an ExtendedCost, with the columns guildsocial.drop_gain reads.
# The vendor's name and the maps its spawns stand on (`cr.id` is the spawn's
# template on this world), and the item's reputation and rank gates.
STOCK_SQL = (
    # S608: _ITEM_COLUMNS is a constant column list; every value is bound.
    "SELECT nv.entry AS vendor, nv.ExtendedCost AS extended_cost, "  # noqa: S608
    "ct.name AS vendor_name, (SELECT GROUP_CONCAT(DISTINCT cr.map) "
    "FROM acore_world.creature cr WHERE cr.id = nv.entry) AS vendor_maps, "
    "it.RequiredReputationFaction AS required_reputation_faction, "
    "it.RequiredHonorRank AS required_honor_rank, "
    "it.entry AS Item, " + guildsocial._ITEM_COLUMNS + " "
    "FROM acore_world.npc_vendor nv "
    "JOIN acore_world.creature_template ct ON ct.entry = nv.entry "
    "JOIN acore_world.item_template it ON it.entry = nv.item "
    "WHERE nv.entry IN ({holes}) AND nv.ExtendedCost > 0 AND it.class IN (2, 4) "
    "AND it.RequiredLevel <= %s"
)


# The team sizes the world database holds for the battlegrounds above.
MINIMUMS_SQL = (
    "SELECT ID AS id, MinPlayersPerTeam AS minimum "
    "FROM acore_world.battleground_template WHERE ID IN ({holes})"
)


def parse_override(text) -> dict:
    """PVP_BG_MIN_PER_TEAM ("wsg=5,ab=8") as {key: players}; a part that
    names no battleground or no positive number is ignored."""
    out = {}
    for part in str(text or "").split(","):
        key, _, number = part.partition("=")
        key, number = key.strip().lower(), number.strip()
        if key in BATTLEGROUNDS and number.isdecimal() and int(number) > 0:
            out[key] = int(number)
    return out


def minimums_from_rows(rows, environ=None) -> dict:
    """battleground key -> players a team needs, from MINIMUMS_SQL rows with
    the server's override laid over them. A battleground with neither is left
    out, and `gate` queues nobody for it."""
    ids = {bg.template_id: bg.key for bg in BATTLEGROUNDS.values()}
    out = {}
    for row in rows or ():
        try:
            key, minimum = ids.get(int(row["id"])), int(row["minimum"])
        except (KeyError, TypeError, ValueError):
            continue
        if key and minimum > 0:
            out[key] = minimum
    env = os.environ if environ is None else environ
    out.update(parse_override(env.get(ENV_MIN_PER_TEAM, "")))
    return out


def bracket_of(level) -> int:
    """The level bracket a battleground groups by: the decade, 60 alone."""
    return min(int(level), LEVEL_CAP) // 10 * 10


def enabled(environ=None) -> bool:
    """On only when PVP_FOR_UPGRADES says so: members queue nothing until the
    realm's playerbots run level 60 battlegrounds (see the pull request)."""
    env = os.environ if environ is None else environ
    return str(env.get(ENV_SWITCH, "")).strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Offer:
    """One PvP item a vendor sells for honor alone."""

    entry: int
    vendor: int
    honor: int
    row: dict
    # The maps the vendor's spawns stand on; empty when unread.
    maps: frozenset = frozenset()
    vendor_name: str = ""

    def sold_on(self, map_id) -> bool:
        """Whether a member standing on `map_id` can walk to this vendor."""
        return map_id is not None and int(map_id) in self.maps

    @property
    def battleground(self) -> str:
        return PVP_VENDORS.get(self.vendor, ("", ""))[0]

    @property
    def side(self) -> str:
        return PVP_VENDORS.get(self.vendor, ("", ""))[1]

    @property
    def name(self) -> str:
        return str(self.row.get("item_name") or "item %d" % self.entry)

    @property
    def required_level(self) -> int:
        return int(self.row.get("required_level") or 0)


def _maps(value) -> frozenset:
    """STOCK_SQL's vendor_maps ("1", "0,1") as a set of map ids."""
    out = set()
    for part in str(value if value is not None else "").split(","):
        part = part.strip()
        if part.isdecimal():
            out.add(int(part))
    return frozenset(out)


def gated(row: dict) -> bool:
    """Whether the item asks for a reputation or an honor rank, which
    nothing here can read a member's standing in (see the module notes)."""
    return bool(
        int(row.get("required_reputation_faction") or 0)
        or int(row.get("required_honor_rank") or 0)
    )


def offers_from_rows(rows, costs: dict) -> list:
    """Offers from STOCK_SQL rows. `costs` is itemsource.load_costs: a line
    whose cost asks for arena points or a token, or no honor, is left out, and
    so is an item gated by reputation or honor rank."""
    out = []
    for row in rows or ():
        try:
            vendor = int(row["vendor"])
            entry = int(row["Item"])
            cost = costs.get(int(row["extended_cost"])) or {}
            if gated(row):
                continue
        except (KeyError, TypeError, ValueError):
            continue
        if vendor not in PVP_VENDORS:
            continue
        honor = int(cost.get("honor") or 0)
        if honor <= 0 or cost.get("arena") or cost.get("items"):
            continue
        out.append(
            Offer(
                entry,
                vendor,
                honor,
                dict(row),
                _maps(row.get("vendor_maps")),
                str(row.get("vendor_name") or ""),
            )
        )
    return out


def offers_for(side: str, offers) -> list:
    """The offers a member of `side` can buy: its own side's vendors."""
    return [o for o in offers if o.side == side]


def offers_on(map_id, offers) -> list:
    """The offers a member standing on `map_id` can walk to: every one inside
    a battleground (it plays its game out), else those whose vendor stands on
    that map, and none on an unread map."""
    if map_id is not None and int(map_id) in BATTLEGROUND_MAPS:
        return list(offers)
    return [o for o in offers if o.sold_on(map_id)]


# --- the crossing to the vendor (#603) ----------------------------------------

# The action of a buyer's crossing row: guildjobs.CROSS_ACTIONS holds it, so it
# shares every crossing's clock and walls (guildjobs.crossing_cooling).
CROSS_ACTION = ACTION + "-cross"
# The roster jobs a family idles in town on: the town run a campaign waits on
# (jobs.TOWN_RUN), and the craft job, whose casts run where the family stands.
IN_TOWN_JOBS = frozenset({"town run", "craft"})


def other_continent(map_id) -> int | None:
    """The classic continent across the sea from `map_id`, None off the two
    (Outland, an instance, unread)."""
    if map_id is None or int(map_id) not in classquest.CONTINENTS:
        return None
    return next(m for m in classquest.CONTINENTS if m != int(map_id))


def far_continent(map_id, maps) -> int | None:
    """The classic continent a vendor on `maps` stands on when the member
    stands on the other one and the vendor has no spawn there, else None."""
    there = other_continent(map_id)
    stands = {int(m) for m in maps or ()}
    if there is None or int(map_id) in stands or there not in stands:
        return None
    return there


def across(map_id, offers, honor) -> list:
    """The offers on the other classic continent whose price `honor` covers."""
    return [
        o
        for o in offers or ()
        if far_continent(map_id, o.maps) is not None and o.honor <= int(honor or 0)
    ]


@dataclass(frozen=True)
class Crossing:
    """One buyer's gate for the crossing, as the bridge read it."""

    # In no run, step or walk, and its family idle in town.
    idle_in_town: bool = False
    # The module serves the crossing: no wall, no refusal still cooling.
    dock_reachable: bool = False
    # Its last walk to a PvP vendor did not fail.
    vendor_reachable: bool = False
    # Another crossing row is still young (guildjobs.crossing_cooling) and it
    # is not this buyer's own crossing under way: no crossing row would be
    # written this pass, so the buyer waits (ACROSS) and is not held (#1921).
    cooling: bool = False
    # The classic continent its family stands on (`home_continent`), None when
    # it cannot be read: the trip back is made only to a known home (#1649).
    home_map: int | None = None

    @property
    def open(self) -> bool:
        return self.idle_in_town and self.dock_reachable and self.vendor_reachable


def family_rows_for(name: str, guild: str, roster_rows) -> list:
    """The enabled roster rows of a buyer's family (#1921): the family its own
    roster row names, else the family with the most members in its guild
    (families.guilds, ties by key), none when no family plays there. Rows
    carry `name`, `family` and `guild_name`; a row with no family is in none."""
    rows = [r for r in roster_rows or () if str(r.get("family") or "")]
    family = next((str(r["family"]) for r in rows if r.get("name") == name), "")
    if not family:
        counts: dict = {}
        for r in rows:
            if str(r.get("guild_name") or "") == guild:
                key = str(r["family"])
                counts[key] = counts.get(key, 0) + 1
        if not counts:
            return []
        family = min(counts, key=lambda k: (-counts[k], k))
    return [r for r in rows if str(r["family"]) == family]


def home_continent(name: str, family_rows) -> int | None:
    """The classic continent most of a buyer's family stands on, the family
    rows' `snapshot_map` read for every member but the buyer itself; ties go
    to the lower map id. None when no other member is read on one (#1649)."""
    counts: dict = {}
    for row in family_rows or ():
        where = row.get("snapshot_map")
        if row.get("name") == name or where is None:
            continue
        if int(where) in classquest.CONTINENTS:
            counts[int(where)] = counts.get(int(where), 0) + 1
    if not counts:
        return None
    return min(counts, key=lambda m: (-counts[m], m))


def family_idle_in_town(family_rows) -> bool:
    """Whether a family is idle in town: every roster row on an IN_TOWN_JOBS
    job and read on an open world map. Rows carry `job` and `snapshot_map`;
    an unread snapshot (None) may be anywhere, so it is not idle (#1921). A
    family with no rows is not idle."""
    rows = list(family_rows or ())
    if not rows:
        return False
    for row in rows:
        if str(row.get("job") or "").strip().lower() not in IN_TOWN_JOBS:
            return False
        where = row.get("snapshot_map")
        if where is None or int(where) not in guildrun.OPEN_WORLD_MAPS:
            return False
    return True


def _refusal_wait(newest) -> int:
    """Minutes a refused crossing row keeps the dock shut (classquest's clock)."""
    if newest.refusal == classquest.CROSS_GROUND_GAVE_UP:
        return classquest.CROSS_GROUND_HOLD_MINUTES
    if newest.retryable:
        return classquest.CROSS_RETRY_MINUTES
    return classquest.CROSS_COOLDOWN_MINUTES


def crossing_under_way(cross_rows) -> bool:
    """Whether the member's newest crossing row is its own crossing to a
    vendor (CROSS_ACTION), not refused and younger than the module's
    crossing backstop: the member is on its way and stays on it."""
    rows = list(cross_rows or ())
    if not rows:
        return False
    newest = min(rows, key=lambda r: int(r.age_minutes))
    return (
        newest.action == CROSS_ACTION
        and not newest.refusal
        and int(newest.age_minutes) < classquest.CROSS_COOLDOWN_MINUTES
    )


def dock_reachable(to_map, walls, cross_rows) -> bool:
    """Whether the crossing to `to_map` may be asked: the module named no wall
    for that map (`walls`, guildjobs.class_walls), and the member's newest
    crossing row (`cross_rows`, its guildjobs.CROSS_ACTIONS rows) is no
    refusal still inside its wait. A walk to the berth that gave up on the
    ground holds the dock shut for classquest.CROSS_GROUND_HOLD_MINUTES, so a
    berth that cannot be walked to spends no far walk every pass."""
    if to_map is None or int(to_map) in (walls or {}):
        return False
    rows = list(cross_rows or ())
    if not rows:
        return True
    newest = min(rows, key=lambda r: int(r.age_minutes))
    if not newest.refusal:
        return True
    return int(newest.age_minutes) >= _refusal_wait(newest)


def list_ids(spec: str, phase: str) -> frozenset:
    """Every item id one of the spec's lists names (gearscore.PREFER_PHASES)."""
    lists = gearscore.load_spec(spec)["lists"].get(phase, {}).get("slots", {})
    return frozenset(int(i) for entries in lists.values() for i in entries)


@dataclass(frozen=True)
class Upgrade:
    """The member's next upgrade: the item, what it adds, and its share of the
    worn piece's score (math.inf over an empty slot)."""

    entry: int
    name: str
    gain: float
    share: float
    offer: Offer | None = None

    @property
    def pvp(self) -> bool:
        return self.offer is not None


def _best(candidates, gear: dict, spec: str, level: int, offers: dict):
    best = None
    for row in candidates:
        gain, index = guildsocial.drop_gain(row, gear, spec, level)
        if index is None or gain <= 0:
            continue
        entry = int(row.get("Item") or row.get("entry") or 0)
        new = gearscore.score(
            gearscore.stats_from_row(row),
            spec,
            level,
            guildsocial._WEAPON_SLOT.get(int(row.get("inventory_type") or 0), ""),
        )
        old = new - gain
        share = gain / old if old > 0 else math.inf
        name = str(row.get("item_name") or "item %d" % entry)
        found = Upgrade(entry, name, round(gain, 1), share, offers.get(entry))
        key = (found.gain, found.pvp, -entry)
        if best is None or key > best[0]:
            best = (key, found)
    return best[1] if best else None


def next_upgrade(
    gear: dict, spec: str, level: int, list_rows: dict, offers
) -> Upgrade | None:
    """The member's next upgrade, by gearscore, or None when nothing beats
    what it wears.

    `gear` is recap's member dict (guildsocial.gear_by_name), `list_rows`
    item id -> item_template row (guildsocial's columns, `Item` or `entry` the
    id) for every id the spec's lists name, `offers` the Offers its side can
    buy. The pre-raid list and the PvP stock first, then the raid list.
    """
    by_entry = {o.entry: o for o in offers or ()}
    stock = {o.entry: o.row for o in offers or ()}
    for phase in gearscore.PREFER_PHASES:
        ids = list_ids(spec, phase)
        pool = {i: r for i, r in list_rows.items() if int(i) in ids}
        if phase == gearscore.PREFER_PHASES[0]:
            pool.update(stock)
        found = _best(pool.values(), gear, spec, level, by_entry)
        if found is not None:
            return found
    return None


def wants(level: int, upgrade: Upgrade | None) -> bool:
    """Whether this upgrade sends the member to PvP: a PvP item, and at the
    cap any gain, below it at least STRONG_BELOW_CAP, and a battleground its
    level may enter."""
    if upgrade is None or not upgrade.pvp:
        return False
    if int(level) < LEVELLING_FIRST_LEVEL:
        return False
    if battleground_for(upgrade.offer, level) is None:
        return False
    return int(level) >= LEVEL_CAP or upgrade.share >= STRONG_BELOW_CAP


def battleground_for(offer: Offer, level: int, follow: str = "") -> Battleground | None:
    """The battleground that earns this offer's honor at this level: its own
    supply officer's battleground, else `follow` (a guildmate's), else the
    first of HONOR_ORDER the level fits."""
    if offer.battleground:
        bg = BATTLEGROUNDS[offer.battleground]
        return bg if int(level) >= bg.min_level else None
    for key in ((follow,) if follow else ()) + HONOR_ORDER:
        bg = BATTLEGROUNDS.get(key)
        if bg is not None and int(level) >= bg.min_level:
            return bg
    return None


@dataclass(frozen=True)
class Aim:
    """A member playing PvP for one item."""

    name: str
    guild: str
    level: int
    entry: int
    item: str
    honor: int
    held: int
    battleground: Battleground
    vendor_name: str = ""
    faction: str = ""
    # A filler needs no upgrade: it joins a cohort to close its gap.
    filler: bool = False
    # The cohort's count line, said with the queue (#959).
    cohort: str = ""
    # The maps the vendor's spawns stand on; empty when unread.
    maps: frozenset = frozenset()

    @property
    def vendor(self) -> str:
        """The vendor's name for a line, "the vendor" when unread."""
        return self.vendor_name or "the vendor"

    @property
    def short(self) -> int:
        return max(0, self.honor - self.held)

    @property
    def line(self) -> str:
        if self.filler:
            return "PvP to fill %s for honor" % self.battleground.short
        return "PvP for %s: %s for honor, %d of %d" % (
            self.item,
            self.battleground.short,
            min(self.held, self.honor),
            self.honor,
        )


@dataclass(frozen=True)
class Seeker:
    """One member's facts for `plan_aims`."""

    name: str
    guild: str
    level: int
    honor: int
    upgrade: Upgrade | None
    faction: str = ""
    # Not in a dungeon, raid run, campaign or another queue.
    idle: bool = True


def plan_aims(seekers) -> dict:
    """name -> Aim for every member `wants` sends to PvP.

    A member whose honor any battleground pays follows the battleground a
    guildmate before it chose, so members of one guild queue together. The
    order is by guild, the member closest to its item first, then name.
    """
    out = {}
    chosen: dict = {}
    wanting = [s for s in seekers or () if wants(s.level, s.upgrade)]
    wanting.sort(key=lambda s: (s.guild, s.upgrade.offer.honor - s.honor, s.name))
    for s in wanting:
        offer = s.upgrade.offer
        bg = battleground_for(offer, s.level, chosen.get(s.guild, ""))
        if bg is None:
            continue
        chosen.setdefault(s.guild, bg.key)
        out[s.name] = Aim(
            s.name, s.guild, s.level, offer.entry, offer.name, offer.honor,
            int(s.honor), bg, offer.vendor_name, s.faction, maps=offer.maps,
        )  # fmt: skip
    return out


INSIDE, CARRIED, BUY, WAITING, QUEUE = "inside", "carried", "buy", "waiting", "queue"
# CROSS: the boat or zeppelin to the vendor's continent (#603). ACROSS: the
# vendor is across the sea and the crossing's gate is shut, so it waits.
CROSS, ACROSS = "cross", "across"
# GATHERING: the cohort is short, nobody queues (#959). COOLING: the module
# accepted a leave from it lately.
GATHERING, COOLING = "gathering", "cooling"
# LEAVE: out of a queue the member no longer waits in (leaves).
LEAVE = "leave"
FAILED = frozenset({"error", "unchanged"})


@dataclass(frozen=True)
class Move:
    kind: str
    said: str
    # A queue accepted past WAITING_MINUTES: asked again (kind QUEUE), but the
    # member is still in the game's queue and stays held until the answer.
    queued: bool = False
    # For a CROSS move, the continent map id it crosses to.
    to_map: int | None = None

    @property
    def holds(self) -> bool:
        """Whether the member is held from other jobs: inside, or queued."""
        return self.kind in (INSIDE, WAITING) or self.queued

    @property
    def keeps(self) -> bool:
        """Whether the guild job pass keeps the member from other jobs: held,
        or crossing (a row written mid-crossing would turn it around). Not
        counted in a battleground's cohort, which counts `holds`."""
        return self.holds or self.kind == CROSS


def _pvp_rows(name: str, recent):
    return [r for r in recent or () if r.name == name and r.action == ACTION]


def last_pvp_age(name: str, recent) -> int | None:
    """Minutes since this member's newest PvP row, None when it has none."""
    rows = _pvp_rows(name, recent)
    return min(int(r.age_minutes) for r in rows) if rows else None


def _accepted(row, verb: str, outcomes: tuple) -> bool:
    """A `<verb>` row the module answered with one of `outcomes` (by status or
    by the outcome in its result), and that did not fail."""
    command = str(getattr(row, "command", "") or "")
    status = str(row.status or "").lower()
    result = str(getattr(row, "result", "") or "").lower()
    accepted = status in outcomes or any(
        '"outcome":"%s"' % outcome in result for outcome in outcomes
    )
    failed = status in FAILED or any(
        marker in result for marker in ('"outcome":"error"', '"outcome":"unchanged"')
    )
    return command.startswith(verb + " ") and accepted and not failed


def _queue_accepted(row) -> bool:
    """A `bg-queue` row the module answered "queued" or "already"."""
    return _accepted(row, "bg-queue", ("queued", "already"))


def _leave_accepted(row) -> bool:
    """A `bg-leave` row the module answered "left" or "already"."""
    return _accepted(row, "bg-leave", ("left", "already"))


def crossing_move(
    aim: Aim, map_id, idle_in_town: bool, dock: bool, vendor: bool
) -> Move | None:
    """The CROSS move to the vendor's continent, or None: only for a buyer
    that holds the honor for its item, whose vendor stands on the other
    classic continent, whose family is idle in town, and whose dock and
    vendor are reachable (see the module notes)."""
    if aim.filler or aim.held < aim.honor:
        return None
    to_map = far_continent(map_id, aim.maps)
    if to_map is None or not (idle_in_town and dock and vendor):
        return None
    return Move(
        CROSS,
        "%s has the %d honor for %s and crosses to %s by boat or zeppelin for %s"
        % (aim.name, aim.honor, aim.item, classquest.CONTINENTS[to_map], aim.vendor),
        to_map=to_map,
    )


def return_move(aim: Aim, map_id, gate: Crossing | None) -> Move | None:
    """The CROSS move home after the purchase (#1649), or None: only for a
    buyer that carries its item on a classic continent other than its
    family's, whose dock is reachable and whose crossing is not cooling.
    The crossing is the same lone `cross-to-map` row as the way out; it
    needs neither an idle family nor a reachable vendor."""
    to_map = gate.home_map if gate else None
    if to_map is None or other_continent(map_id) != to_map:
        return None
    if not gate.dock_reachable or gate.cooling:
        return None
    return Move(
        CROSS,
        "%s carries %s and crosses back to %s by boat or zeppelin"
        % (aim.name, aim.item, classquest.CONTINENTS[to_map]),
        to_map=to_map,
    )


def _buy_move(aim: Aim, map_id, crossing: Crossing | None) -> Move:
    """BUY where the vendor stands on the member's map, else the crossing to
    it, else ACROSS: the gate is shut and the member waits."""
    if far_continent(map_id, aim.maps) is None:
        return Move(
            BUY,
            "%s has the %d honor for %s and walks to %s"
            % (aim.name, aim.honor, aim.item, aim.vendor),
        )
    gate = crossing or Crossing()
    move = crossing_move(
        aim, map_id, gate.idle_in_town, gate.dock_reachable, gate.vendor_reachable
    )
    if move is not None and gate.cooling:
        # A CROSS that writes no row would still hold the member (#1921).
        move = None
    return move or Move(
        ACROSS,
        "%s has the %d honor for %s, sold across the sea, and waits"
        % (aim.name, aim.honor, aim.item),
    )


def next_move(
    aim: Aim, map_id, carried: bool, recent, crossing: Crossing | None = None
) -> Move:
    """What the member does about its aim this pass (see the module notes).
    `recent` is guildjobs.Recent rows; `crossing` the member's gate for the
    crossing to its vendor (#603), shut when None."""
    bg = aim.battleground
    map_id = _map_number(map_id)
    if map_id in BATTLEGROUND_MAPS:
        return Move(
            INSIDE, "%s plays a battleground for honor toward %s" % (aim.name, aim.item)
        )
    if carried:
        back = return_move(aim, map_id, crossing)
        if back is not None:
            return back
        return Move(CARRIED, "%s carries %s and puts it on" % (aim.name, aim.item))
    if not aim.filler and aim.held >= aim.honor:
        return _buy_move(aim, map_id, crossing)
    rows = _pvp_rows(aim.name, recent)
    if rows:
        newest = min(rows, key=lambda r: int(r.age_minutes))
        if _queue_accepted(newest) and int(newest.age_minutes) < WAITING_MINUTES:
            return Move(
                WAITING,
                "%s waits in the %s queue, %d honor short of %s"
                % (aim.name, bg.name, aim.short, aim.item),
            )
        stale = _queue_accepted(newest)
    else:
        stale = False
    if aim.filler:
        return Move(
            QUEUE, "%s queues %s to fill the cohort" % (aim.name, bg.name), stale
        )
    return Move(
        QUEUE,
        "%s queues %s for honor toward %s (%d of %d)"
        % (aim.name, bg.name, aim.item, min(aim.held, aim.honor), aim.honor),
        stale,
    )


def queue_command(aim: Aim) -> str:
    return "bg-queue %s" % aim.battleground.key


def is_queue_row(command: str) -> bool:
    """Whether a guild row is a battleground queue (queue_command)."""
    return command.startswith("bg-queue ")


def leave_command(aim: Aim) -> str:
    """The row that takes the member out of the queue (`leaves`)."""
    return "bg-leave %s" % aim.battleground.key


def buy_command(aim: Aim) -> str:
    """The kind='buy' row: one piece, capped at its honor price."""
    return "entry:%d count:1 honor:%d" % (int(aim.entry), int(aim.honor))


# --- the cohort gate (#959) ---------------------------------------------------


@dataclass(frozen=True)
class Cohort:
    """One battleground, bracket and faction: who is counted against its
    minimum per team."""

    battleground: Battleground
    bracket: int
    faction: str
    minimum: int
    # Members already in the queue or inside, those about to queue, fillers.
    joined: tuple = ()
    fresh: tuple = ()
    fillers: tuple = ()
    # Whether the whole battleground and bracket queues this pass.
    go: bool = False

    @property
    def count(self) -> int:
        return len(self.joined) + len(self.fresh) + len(self.fillers)

    @property
    def line(self) -> str:
        name = self.battleground.name
        if self.minimum <= 0:
            return "%s: the minimum per team is not known, nobody queues" % name
        head = "%s %d/%d" % (name, self.count, self.minimum)
        if self.count < self.minimum:
            return "%s, waiting for %d more" % (head, self.minimum - self.count)
        if not self.go:
            return head + ", waiting on the other side"
        return head + ", queueing together"


def _newest_pvp(name: str, recent):
    rows = _pvp_rows(name, recent)
    return min(rows, key=lambda r: int(r.age_minutes)) if rows else None


def left_lately(name: str, recent) -> bool:
    """Whether the module accepted this member's leave from a battleground
    queue inside the cooldown. A refused or undelivered `bg-leave` is no leave:
    the member is still queued in the game (#967)."""
    return any(
        _leave_accepted(r) and int(r.age_minutes) < LEAVE_COOLDOWN_MINUTES
        for r in _pvp_rows(name, recent)
    )


def _queued_key(name: str, recent):
    """(battleground key, minutes in the queue) of a member whose newest PvP
    row is an accepted `bg-queue`, else None."""
    row = _newest_pvp(name, recent)
    if row is None or not _queue_accepted(row):
        return None
    words = str(row.command).split()
    key = words[1] if len(words) > 1 else ""
    return (key, int(row.age_minutes)) if key in BATTLEGROUNDS else None


# A FILLER IS NEVER A MEMBER STILL LEVELLING (#2178). A filler has no upgrade to
# win, only a seat to lend, and the queue holds it ahead of its level walk and
# its supply runs. Under this level new filler seats are left to class quests
# and level walks; preserve only an existing under-40 queue or game hold.
FILLER_MIN_LEVEL = LEVELLING_FIRST_LEVEL
# Keep only legacy holds below level 40; the floor's existing behavior at and
# above 40 remains unchanged.
FILLER_HOLD_MIN_LEVEL = 40


def _filler(s, bg: Battleground, cohort: str = "") -> Aim:
    return Aim(s.name, s.guild, s.level, 0, "", 0, 0, bg, "", s.faction, True, cohort)


def _hold_fillers(by_name: dict, aims: dict, moves: dict, recent, maps) -> None:
    """Keep existing queue and battleground holds, including below the floor."""
    for name, s in by_name.items():
        if name in aims:
            continue
        queued = _queued_key(name, recent)
        level = int(s.level)
        if level < FILLER_HOLD_MIN_LEVEL:
            bg = _battleground_at(maps.get(name))
            if bg is None and queued is not None and queued[1] < WAITING_MINUTES:
                bg = BATTLEGROUNDS[queued[0]]
            if bg is None:
                continue
        elif level < FILLER_MIN_LEVEL:
            continue
        elif queued is not None:
            bg = BATTLEGROUNDS[queued[0]]
        else:
            continue
        aims[name] = _filler(s, bg)
        moves[name] = next_move(aims[name], maps.get(name), False, recent)


def _map_number(map_id) -> int | None:
    """Normalize the snapshot map without discarding independent queue evidence."""
    # A map read can fail while the module's queue acknowledgement still holds.
    try:
        return int(map_id)
    except (TypeError, ValueError, OverflowError):
        return None


def _battleground_at(map_id):
    """The battleground on `map_id`, or None when the map is elsewhere."""
    map_id = _map_number(map_id)
    return next((bg for bg in BATTLEGROUNDS.values() if bg.map_id == map_id), None)


def _group_members(aims: dict, moves: dict, by_name: dict, cooling: set) -> dict:
    """(battleground, bracket, faction) -> (joined, fresh) names; a member that
    cannot be counted gets its COOLING or GATHERING move (moves, in place)."""
    groups: dict = {}
    for name, a in aims.items():
        move = moves[name]
        key = (a.battleground.key, bracket_of(a.level), a.faction)
        if move.holds:
            groups.setdefault(key, ([], []))[0].append(name)
        elif move.kind == QUEUE and not a.filler:
            s = by_name.get(name)
            if name in cooling:
                moves[name] = Move(
                    COOLING, "%s cools down after leaving a queue" % name
                )
            elif s is not None and not s.idle:
                moves[name] = Move(GATHERING, "%s is busy and is not counted" % name)
            else:
                groups.setdefault(key, ([], []))[1].append(name)
    return groups


def _fillers_for(bg, bracket, faction, gap, by_name, aims, cooling) -> tuple:
    """The idle members outside `aims` that close a gap of `gap`, else none."""
    pool = sorted(
        n for n, s in by_name.items()
        if n not in aims and n not in cooling and s.idle
        and s.faction == faction and bracket_of(s.level) == bracket
        and int(s.level) >= max(bg.min_level, FILLER_MIN_LEVEL)
    )  # fmt: skip
    return tuple(pool[:gap]) if len(pool) >= gap else ()


def _cohorts_of(groups, minimums, by_name, aims, cooling) -> dict:
    cohorts = {}
    for (bg_key, bracket, faction), (joined, fresh) in groups.items():
        bg, minimum = BATTLEGROUNDS[bg_key], int(minimums.get(bg_key) or 0)
        count = len(joined) + len(fresh)
        fillers = ()
        if fresh and minimum > count:
            fillers = _fillers_for(
                bg, bracket, faction, minimum - count, by_name, aims, cooling
            )
        cohorts[(bg_key, bracket, faction)] = Cohort(
            bg, bracket, faction, minimum, tuple(joined), tuple(fresh), fillers
        )
    return cohorts


def _ready_sides(cohorts: dict) -> dict:
    """(battleground, bracket) -> whether every side the members fill is full."""
    ready: dict = {}
    for (bg_key, bracket, _), c in cohorts.items():
        ok = c.minimum > 0 and c.count >= c.minimum
        ready[(bg_key, bracket)] = ready.get((bg_key, bracket), True) and ok
    return ready


def attuned_first(aims: dict, moves: dict, seekers, owing, maps) -> tuple:
    """(aims, moves, seekers) without the battleground queue of each member in
    `owing`, the raid seats that still owe the attunement or have a class quest
    to work on (see the module notes). One standing in a battleground keeps its
    place."""
    barred = {n for n in owing or () if _battleground_at(maps.get(n)) is None}
    queued = {n for n in barred if n in moves and moves[n].kind in (QUEUE, WAITING)}
    return (
        {n: a for n, a in aims.items() if n not in queued},
        {n: m for n, m in moves.items() if n not in queued},
        [s for s in seekers or () if s.name not in barred],
    )


def still_queued(name: str, recent) -> str | None:
    """The battleground whose queue this member still sits in by the module's
    own answers: an accepted `bg-queue` with no accepted `bg-leave` since."""
    rows = sorted(_pvp_rows(name, recent), key=lambda r: int(r.age_minutes))
    for row in rows:
        if _leave_accepted(row):
            return None
        if _queue_accepted(row):
            words = str(row.command).split()
            key = words[1] if len(words) > 1 else ""
            return key if key in BATTLEGROUNDS else None
    return None


def _queue_wait_minutes(name: str, recent) -> int | None:
    """How many minutes `name` has been waiting in its current BG queue, or
    None when it is not queued."""
    if still_queued(name, recent) is None:
        return None
    for row in sorted(_pvp_rows(name, recent), key=lambda r: int(r.age_minutes)):
        if _leave_accepted(row):
            return None
        if _queue_accepted(row):
            return int(row.age_minutes)
    return None


def tank_releases(
    seekers, tank_asks_by_guild: dict, recent, maps, tank_names
) -> frozenset:
    """Names of up to `tank_asks_by_guild[guild]` answerable tank-capable
    members per guild to keep out of or release from a waiting BG queue (#4863).

    Counts answerable tanks already out of a queue first so a tank already
    released stays kept out while the ask lacks one instead of draining the
    queue one per pass; only the remaining need is taken from queued tanks,
    longest-waiting first, and never a tank already inside a battleground."""
    if not tank_asks_by_guild or not tank_names:
        return frozenset()
    maps = maps or {}
    by_guild: dict = {}
    for s in seekers or ():
        if s.name not in tank_names or _battleground_at(maps.get(s.name)) is not None:
            continue
        if int(tank_asks_by_guild.get(s.guild, 0)) <= 0:
            continue
        by_guild.setdefault(s.guild, []).append(s.name)
    out = set()
    for guild, names in by_guild.items():
        need = int(tank_asks_by_guild.get(guild, 0))
        queued = []
        unqueued = []
        for name in names:
            wait = _queue_wait_minutes(name, recent)
            if wait is not None:
                queued.append((-wait, name))
            else:
                unqueued.append(name)
        queued.sort()
        unqueued.sort()
        ordered = unqueued + [name for _, name in queued]
        out.update(ordered[:need])
    return frozenset(out)


def healer_releases(seekers, healers_short: dict, recent, maps) -> frozenset:
    """The healers to take out of a waiting battleground queue, as
    tank_releases does for tanks. `healers_short` is the guild social pass's
    own reading (guildsocial.Pass.healers_short): guild -> (asks no healer
    answered, the queued healers who could answer one)."""
    short = healers_short or {}
    return tank_releases(
        seekers,
        {guild: count for guild, (count, _names) in short.items()},
        recent,
        maps,
        frozenset().union(*(names for _count, names in short.values())),
    )


def leaves(
    seekers, owing, recent, maps, questing=(), tank_needed=(), healer_needed=()
) -> dict:
    """name -> (Aim, LEAVE Move) for each member in `owing`, `questing`,
    `tank_needed` or `healer_needed` still in a queue.

    One inside a battleground stays. A leave asked in the last QUEUE_MINUTES
    is not asked again, a failed one after LEAVE_RETRY_MINUTES."""
    out = {}
    for s in seekers or ():
        if s.name in (owing or ()):
            first = "the attunement"
        elif s.name in (questing or ()):
            first = "its class quest"
        elif s.name in (tank_needed or ()):
            first = "a guild dungeon ask needs a tank"
        elif s.name in (healer_needed or ()):
            first = "a guild dungeon ask needs a healer"
        else:
            continue
        if _battleground_at(maps.get(s.name)):
            continue
        key = still_queued(s.name, recent)
        asked = any(
            str(r.command).startswith("bg-leave ")
            and int(r.age_minutes)
            < (LEAVE_RETRY_MINUTES if r.status in FAILED else QUEUE_MINUTES)
            for r in _pvp_rows(s.name, recent)
        )
        if key is None or asked:
            continue
        bg = BATTLEGROUNDS[key]
        said = "%s leaves the %s queue: %s comes first" % (s.name, bg.name, first)
        out[s.name] = (_filler(s, bg), Move(LEAVE, said))
    return out


def gate(
    aims: dict,
    moves: dict,
    seekers,
    minimums: dict,
    recent,
    maps=None,
    owing=(),
    questing=(),
    tank_needed=(),
    healer_needed=(),
):
    """(aims, moves, cohorts) once a battleground needs its cohort.

    `aims` and `moves` are plan_aims and next_move's; `seekers` every member
    read (the fillers come from those that want no PvP); `minimums` is
    minimums_from_rows. A member about to queue (QUEUE) queues only when
    every side the members fill reaches its minimum, fillers included; else
    it is GATHERING. A member whose leave the module accepted lately is
    COOLING. A queue that has not popped stays WAITING (see the module notes).
    `owing` are the raid seats without the attunement, `questing` those with
    a class quest to work on, and `tank_needed` and `healer_needed` the tanks
    and healers needed for open dungeon asks (#4863); one still in a queue gets the move out of it
    (leaves).
    """
    maps = maps or {}
    leaving = leaves(seekers, owing, recent, maps, questing, tank_needed, healer_needed)
    kept_out = (
        frozenset(owing or ())
        | frozenset(questing or ())
        | frozenset(tank_needed or ())
        | frozenset(healer_needed or ())
    )
    aims, moves, seekers = attuned_first(aims, moves, seekers, kept_out, maps)
    by_name = {s.name: s for s in seekers or ()}
    aims, moves = dict(aims), dict(moves)
    cooling = {n for n in by_name if left_lately(n, recent)}
    _hold_fillers(by_name, aims, moves, recent, maps)
    groups = _group_members(aims, moves, by_name, cooling)
    cohorts = _cohorts_of(groups, minimums, by_name, aims, cooling)
    ready = _ready_sides(cohorts)
    out = []
    for key, c in cohorts.items():
        c = replace(c, go=ready[(key[0], key[1])])
        out.append(c)
        for name in c.fresh:
            if c.go:
                aims[name] = replace(aims[name], cohort=c.line)
            else:
                moves[name] = Move(GATHERING, "%s: %s" % (name, c.line))
        for name in c.fillers if c.go else ():
            aims[name] = _filler(by_name[name], c.battleground, c.line)
            moves[name] = next_move(aims[name], maps.get(name), False, recent)
    for name, (aim, move) in leaving.items():
        aims[name], moves[name] = aim, move
    return aims, moves, out


def gathering_lines(cohorts, said: dict) -> list:
    """[(speaker, line)] for cohorts still short, said once per count: `said`
    (key -> count last said) is updated in place."""
    out = []
    live = set()
    for c in cohorts:
        key = (c.battleground.key, c.bracket, c.faction)
        if c.go or not c.fresh or c.minimum <= 0:
            continue
        live.add(key)
        if said.get(key) == c.count:
            continue
        said[key] = c.count
        out.append((c.fresh[0], "%s. Anyone else for it?" % c.line))
    for key in [k for k in said if k not in live]:
        del said[key]
    return out


_ASK = (
    "Queueing {bg} for honor, anyone? Saving up for {item}.",
    "Anyone up for {bg}? Grinding honor for {item}.",
    "Heading into {bg} for honor, come along if you need gear.",
)
_JOIN = (
    "I'm in, queueing {bg} too. Need honor for {item}.",
    "Same here, {bg} it is. Still short on honor for {item}.",
    "Count me in for {bg}, I'm after {item}.",
)
_FILL = (
    "Short of a team in {bg}, I'll fill a spot for honor.",
    "I'll make up the numbers in {bg}, honor is honor.",
    "{bg} is a man short, I'll jump in for the honor.",
    "I've got the time, I'll queue {bg} and fill the gap.",
    "Need bodies for {bg}? I'll go, I can use the honor.",
)
_BOUGHT = (
    "Finally have the honor for {item}, off to the quartermaster.",
    "Enough honor for {item} at last. Buying it now.",
)


def _pick(options: tuple, *keys) -> str:
    seed = zlib.crc32("|".join(str(k) for k in keys).encode("utf-8"))
    return options[seed % len(options)]


def chat_lines(moves: dict, aims: dict, recent) -> list:
    """[(speaker, line)] for guild chat this pass.

    `moves` name -> Move, `aims` name -> Aim. A queuing member starting a
    session (no PvP row for CHAT_QUIET_MINUTES) asks; the next ones of its
    guild for the same battleground in this pass answer that they are in. A
    member off to buy says so as it sets out.
    """
    out = []
    asked: set = set()
    for name in sorted(moves):
        move, aim = moves[name], aims.get(name)
        if aim is None:
            continue
        age = last_pvp_age(name, recent)
        fresh = age is None or age >= CHAT_QUIET_MINUTES
        bg = aim.battleground
        if move.kind == BUY:
            out.append((name, _pick(_BOUGHT, name, aim.entry).format(item=aim.item)))
        elif move.kind == QUEUE and aim.filler and fresh:
            out.append((name, _pick(_FILL, name, bg.key).format(bg=bg.short)))
        elif move.kind == QUEUE and fresh:
            key = (aim.guild, bg.key)
            options = _JOIN if key in asked else _ASK
            asked.add(key)
            text = _pick(options, name, aim.entry).format(bg=bg.short, item=aim.item)
            if aim.cohort:
                text += " (%s)" % aim.cohort
            out.append((name, text))
    return out


# --- from the bridge's rows -------------------------------------------------


def specs_list_ids(specs) -> list:
    """Every item id the given specs' pre-raid and raid lists name, sorted."""
    ids: set = set()
    for spec in {s for s in specs if s}:
        for phase in gearscore.PREFER_PHASES:
            ids |= list_ids(spec, phase)
    return sorted(ids)


def spec_of_row(row: dict) -> str | None:
    """The gear spec of one member row (name, level, class_id, talent_spells)."""
    member = guildrun.member_from_row(row)
    return guildsocial.spec_of(member) if member is not None else None


def seekers_from_rows(
    member_rows, gear_by_name: dict, list_rows: dict, offers, busy=(), crossings=None
) -> list:
    """A Seeker per member row whose level could use any offer.

    `member_rows` carry name, guild_name, level, class_id, race, honor,
    talent_spells and snapshot_map (the map it stands on, None unread);
    `gear_by_name` is guildsocial.gear_by_name over them; `list_rows` item id
    -> item_template row for every list id their specs name; `offers` every
    Offer, both sides (each member sees its own side's, on its own map:
    offers_on); `busy` the names in a dungeon, raid run, campaign or other
    queue, who are not idle for a cohort; `crossings` name -> Crossing: with
    its gate open a member also counts the offers across the sea whose price
    it holds (across, #603).
    """
    crossings = crossings or {}
    floor = min((o.required_level for o in offers or ()), default=LEVEL_CAP + 1)
    out = []
    for row in member_rows or ():
        member = guildrun.member_from_row(row)
        if member is None or member.level < floor:
            continue
        gear = gear_by_name.get(member.name)
        spec = guildsocial.spec_of(member)
        if not gear or not spec:
            continue
        faction = guildrun.faction_of([member])
        side = offers_for(faction, offers)
        mine = offers_on(row.get("snapshot_map"), side)
        honor = int(row.get("honor") or 0)
        if crossings.get(member.name, Crossing()).open:
            mine += across(row.get("snapshot_map"), side, honor)
        upgrade = next_upgrade(gear, spec, member.level, list_rows, mine)
        out.append(
            Seeker(
                member.name, member.guild, member.level, honor, upgrade, faction,
                member.name not in busy,
            )
        )  # fmt: skip
    return out
