"""The guild coordinator: a bot guild's own five-mans, by the dungeon finder.

WHY THIS EXISTS. Only the two families are directed. The rest of each bot
guild, most of seventy-one members, levels alone and never groups, while the
operator's goal is the whole guild getting ready for Molten Core. The dungeon
finder is the way in now (mod-overseer's finder rung), so a guild group can be
sent into a dungeon without a walk, a crossing or a coordinate. This module
decides who goes where; mod-overseer's `finder-run` verb forms the party,
queues it, arms mod-dungeon-clear inside and reads the run back to its end.

WHAT IT DECIDES, and what Jev decides.

  groups       Online members of one guild, not in a family, a group or an
               instance, alive (no corpse: a ghost still reports health),
               out of combat and rested (COOLDOWN_MINUTES since their last
               run that went in), sorted by level. Nobody is picked until the
               worldserver has been up SETTLE_SECONDS, so a restart's
               logouts and logins are over first. A group is five within
               BAND_SPREAD levels of each other with a tank and a healer by the
               talent tree each plays (raidroles), or by the seat the raid plan
               gave them (overseer_raid_spec) when no talent is spent yet.
  composition  When the pool can seat the group more than one way (another
               tank, another healer), up to three compositions are offered.
               Jev chooses (a Choice with a confidence); the prior below is
               the heuristic.
  dungeon      Every door mod-overseer has a portal for whose band fits the
               group (campaignplan.RUNS, council's floors) and whose finder
               minimum every member meets. Jev chooses; the prior is the
               heuristic.

THE LEARNING LOOP. Every run is a row in overseer_guild_run, beside the
decision that made it: the options, Jev's answer and confidence, who acted,
and the outcome (cleared, wiped, abandoned, timed out, stalled, not entered), deaths,
time inside, bosses, loot and gear. `rates` folds the last ROLLING runs of each
(dungeon, level band, composition) into a smoothed success rate, (cleared + 1)
/ (runs + 2). Each option Jev is shown says its own record, and the heuristic
picks by that rate once an option has MIN_SAMPLES runs behind it, else by level
fit. Below Jev's confidence floor, or with no answer, the heuristic acts, so
the prior is what the coordinator falls back on.

GUARDRAILS. Off unless GUILD_RUNS is on. At most MAX_GROUPS groups in flight
(the realm runs two map-update threads, sized for its two continents; each
dungeon is one more active map), and each group makes its five always active
(playerbots' AllowActive exempts dungeons), far under the 250-bot throttle.
One new group per FORM_EVERY_SECONDS realm-wide, except that a run the module
refused over one named member is formed again at once without that member
(BENCH_MINUTES), up to MAX_SWAPS times in a row. mod-overseer has its own
switch and cap (Overseer.GuildFinder.Enable, .MaxGroups) behind this one.

WITH THE SOCIAL LAYER ON (GUILD_SOCIAL, the default), none of the picking
above runs: a group forms only from a member's ask in guild chat and the yeses
it drew (guildsocial.py, #569), and this module lends it the doors, the level
fit, the coverage and shield gates, the finder row and the record. Off, the
picking above is the fallback; the bridge never runs both.

PURE: facts in, groups, questions and judgments out. The bridge reads and
writes; the only I/O here is the Jev client the caller hands in.

Carry XP is logged as: `carry run <keyword>: <member> gained <N> xp (gap <G>)`.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
from dataclasses import dataclass, field, replace

import campaignplan
import council
import dungeonpath
import jev
import places
import raidroles
import raidsupply
import raidlineup
import restsupply

# --- the switch and the limits ---------------------------------------------

ENV_SWITCH = "GUILD_RUNS"
MAX_GROUPS = 2
# The operator wants every guild group that forms to run at once (2026-10-05:
# "let all groups run stuff at the same time, no limits"). Thirty covers every
# member of both guilds in five-man groups; GUILD_RUNS_MAX sets the live cap.
HARD_MAX_GROUPS = 30
FORM_EVERY_SECONDS = 300
COOLDOWN_MINUTES = 40
BAND_SPREAD = 4
# The guide minimum: a group goes in when its average reaches the door's floor,
# the lowest level public guides recommend. Attempts are how the guild learns,
# and the decision tools learn from every one; holding groups home for more
# levels starves that loop (operator, 2026-09-28).
LEVEL_MARGIN = 0
ROLLING = 20
MIN_SAMPLES = 3
MAX_OPTIONS = 3
MAX_DUNGEONS = 4
LEGACY_GUILDS = (("Cave", "Alliance"), ("Bonkers", "Horde"))
DEFAULT_GUILDS = tuple(name for name, _ in LEGACY_GUILDS)
MAX_EXTRA_GUILDS = 2
# The continents a queue may start from: never from inside an instance.
OPEN_WORLD_MAPS = (0, 1, 530)
# A run no row has ended by now is lost (a worldserver restart, a sweep).
LOST_AFTER_MINUTES = 180
# A run whose command row still says "inside" this long after it was created is
# lost too (wow-overseer#2654): the row answers every poll, so the bound above
# never fired and the run held its five seats for hours. Longer than any real
# run, which is two to three hours at most.
INSIDE_LOST_MINUTES = 300
# Nobody is picked until the worldserver has been up this long. The first run
# after a restart went to five members the old process had just logged out,
# two seconds after the new one started; random bots log in over minutes.
SETTLE_SECONDS = 600
# A member the module refused (dead, locked out, already queued) sits out this
# long, and the run is formed again without them rather than waiting out
# FORM_EVERY_SECONDS. MAX_SWAPS refusals in a row fall back to the spacing, so
# a refusal no swap can fix cannot turn into a run a minute.
BENCH_MINUTES = 15
QUEUE_BENCH_MINUTES = 60
FAMILY_SEAT_BENCH_HOURS = 6
# After a run lost at WIPE_BAR_DEATHS or more, two deaths a seat, the same
# members do not get the same wing again for this many hours (#2422).
WIPE_STEP_DOWN_DOOR_HOURS = 6
WIPE_BAR_DEATHS = 10
SHORT_ABANDON_SECONDS = 10 * 60
MAX_SWAPS = 3

SOURCE = "overseer:guildrun"

# THE STONE ON COOLDOWN IS NOT ASKED AGAIN AT ONCE (#2183). The module refuses
# a hearth with these words when the stone is still cooling; the refusal carries
# no end time, and the spacing by the stone's cooldown counts only hearths that went
# through, so a stranded member was asked again every cycle. A refusal for the
# cooldown holds the member for this long, which stays well inside the stone's
# own time (jev_movement.HEARTH_COOLDOWN_SECONDS), so a stone that becomes ready
# is not left unused for long. Any other answer is asked again at once.
HEARTH_COOLDOWN_WORDS = "hearthstone is on cooldown"
HEARTH_BACKOFF_SECONDS = 900


# A CLASS QUEST WALK IS NOT HEARTHED OVER (#2187). The hearth cast holds the
# character, so a class walk that arrives during it is refused as held and then
# waits classquest.HELD_BACKOFF_MINUTES, while the next cycle wrote another
# hearth. A member with a class walk row (guildjobs source `classquest` or
# `classquest-cross`) inside that window is left alone, and a hearth the world
# refused as held, or left unchanged, is not written again inside it either.
# A member still stranded when the window passes is sent home as before.
CLASS_WALK_WINDOW_SECONDS = 12 * 60
CLASS_WALK_SOURCE_PREFIXES = ("guildjobs:classquest:", "guildjobs:classquest-cross:")
HEARTH_HELD_WORDS = "character is held by another verb"

# A REGROUP HEARTH IS NOT CAST AT A MEMBER THAT IS WALKING (#2895). The module
# refuses a cast with these words while the character is in motion, and a
# member following the family does not stop until the family does, so the
# regroup's retry every pass landed nothing (118 refusals in eight hours on the
# dev realm). A caller that asks for it (the town errand's regroup) holds the
# member for this long after such a refusal; the guild run keeps asking at once.
HEARTH_MOVING_WORDS = "character is moving"
REGROUP_MOVING_BACKOFF_SECONDS = 180


def class_walk_busy(rows: list) -> set:
    """The members with a class quest walk row younger than
    CLASS_WALK_WINDOW_SECONDS. `rows` is one per member: {name, age} with the
    age in seconds."""
    return {
        str(row["name"])
        for row in rows or ()
        if int(row.get("age") or 0) < CLASS_WALK_WINDOW_SECONDS
    }


def hearth_backed_off(newest: list, moving_seconds: int = 0) -> set:
    """The members whose newest hearth row for this source was refused for the
    stone's cooldown less than HEARTH_BACKOFF_SECONDS ago, or was refused as
    held or left unchanged less than CLASS_WALK_WINDOW_SECONDS ago. `newest` is
    one row per member: {name, status, detail, age} with the age in seconds.

    `moving_seconds`, when positive, also holds a member whose newest hearth was
    refused for being in motion that recently (HEARTH_MOVING_WORDS)."""
    out = set()
    for row in newest or ():
        status = str(row.get("status") or "")
        detail = str(row.get("detail") or "")
        age = int(row.get("age") or 0)
        if status == "error" and HEARTH_COOLDOWN_WORDS in detail:
            held = age < HEARTH_BACKOFF_SECONDS
        elif status == "unchanged" or (
            status == "error" and HEARTH_HELD_WORDS in detail
        ):
            held = age < CLASS_WALK_WINDOW_SECONDS
        elif status == "error" and HEARTH_MOVING_WORDS in detail:
            held = age < int(moving_seconds)
        else:
            held = False
        if held:
            out.add(str(row["name"]))
    return out


def carry_xp_lines(keyword, carrier, start, end, xp_for_level):
    """Format XP gained by each carried member, counting level-ups."""
    if not carrier or carrier not in start:
        return []
    carrier_level = int(start[carrier][0])
    lines = []
    for name, (start_level, start_xp) in start.items():
        if name == carrier or name not in end:
            continue
        end_level, end_xp = end[name]
        total = -int(start_xp) + int(end_xp)
        for level in range(int(start_level), int(end_level)):
            total += int(xp_for_level[level])
        lines.append(
            "carry run %s: %s gained %d xp (gap %d)"
            % (keyword, name, total, carrier_level - int(start_level))
        )
    return lines


KIND_DUNGEON = "guild_dungeon"
KIND_COMPOSITION = "guild_composition"
DEFAULT_THRESHOLD = 0.6

TANK, HEALER, DPS = raidroles.SEAT_TANK, raidroles.SEAT_HEALER, raidroles.SEAT_DAMAGE
# The classes that take no healer seat of a five-man group for now (#2422). Take one
# out again once its bot casts its heals in a live run.
NO_HEALER_CLASSES = frozenset({7})  # shaman

# Run states and outcomes, as overseer_guild_run holds them.
QUEUED, INSIDE, ENDED = "queued", "inside", "ended"
CLEARED = "cleared"
PROGRESS_BOSSES = 3
OUTCOMES = (
    CLEARED,
    "wiped",
    "abandoned",
    "timed out",
    "stalled",
    "not entered",
    "refused",
    "lost",
)
# The outcomes of a run that went in. Only these say anything about the
# dungeon, and only these rest the members afterwards.
WENT_IN = (CLEARED, "wiped", "abandoned", "timed out", "stalled")


def every_boss_fell(done: int, total: int) -> bool:
    """Does the count hold every boss the run expects? `cleared` alone does not
    say: the finder finishes a dungeon on its last boss, side bosses standing."""
    return total > 0 and done >= total


def enabled(environ=None) -> bool:
    """On only when GUILD_RUNS says so: this sends bots into dungeons."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw in ("on", "1", "true", "yes")


def _int_env(env, key: str, default: int, low: int, high: int) -> int:
    try:
        value = int(str(env.get(key, "") or default).strip())
    except ValueError:
        return default
    return max(low, min(high, value))


@dataclass(frozen=True)
class Limits:
    max_groups: int = MAX_GROUPS
    form_every_seconds: int = FORM_EVERY_SECONDS
    cooldown_minutes: int = COOLDOWN_MINUTES
    guilds: tuple = DEFAULT_GUILDS


def limits(environ=None) -> Limits:
    """The guardrails, from the environment, each clamped to a sane range."""
    env = os.environ if environ is None else environ
    guilds = tuple(
        g.strip()
        for g in str(env.get("GUILD_RUNS_GUILDS", "") or "").split(",")
        if g.strip()
    )
    return Limits(
        max_groups=_int_env(env, "GUILD_RUNS_MAX", MAX_GROUPS, 0, HARD_MAX_GROUPS),
        form_every_seconds=_int_env(
            env, "GUILD_RUNS_EVERY_SECONDS", FORM_EVERY_SECONDS, 0, 86400
        ),
        cooldown_minutes=_int_env(
            env, "GUILD_RUNS_COOLDOWN_MINUTES", COOLDOWN_MINUTES, 0, 1440
        ),
        guilds=guilds or run_guild_names(),
    )


def _legacy_rows() -> list:
    """The two family guilds, always registered, with raidteams as lineup."""
    return [
        {
            "name": name,
            "faction": faction,
            "raid_nights": (),
            "size_target": 40,
            "lineup_override": True,
        }
        for name, faction in LEGACY_GUILDS
    ]


def _natural_sixties(candidate: dict) -> list:
    """The candidate's naturally levelled level-60 members, nobody else."""
    naturalized = set(candidate.get("naturalized", ()))
    return [
        m
        for m in candidate.get("members", ())
        if m.get("level") == 60 and m.get("name") in naturalized
    ]


def _fills_template(members: list) -> bool:
    """Do these members fill the Molten Core template: 8 tanks, 11 healers,
    21 damage and a fire resistance source in every group."""
    plan = raidlineup.plan_molten_core(members)
    roles = [m.get("seat") for group in plan["groups"] for m in group["members"]]
    return (
        roles.count("tank") == 8
        and roles.count("healer") == 11
        and roles.count("dps") == 21
        and all(group["fire_resistance"] for group in plan["groups"])
    )


def _enrol_row(candidate: dict, taken_names: set, taken_factions: set):
    """The registry row for a candidate that qualifies, else None."""
    name = str(candidate.get("name") or "").strip()
    faction = candidate.get("faction")
    if (
        not name
        or faction not in ("Alliance", "Horde")
        or faction in taken_factions
        or name in taken_names
    ):
        return None
    if not _fills_template(_natural_sixties(candidate)):
        return None
    return {
        "name": name,
        "faction": faction,
        "raid_nights": tuple(candidate.get("raid_nights", ())),
        "size_target": int(candidate.get("size_target") or 40),
        "lineup_override": False,
    }


def guild_registry(
    candidates=(), max_extra: int = MAX_EXTRA_GUILDS
) -> tuple[dict, ...]:
    """Return legacy guilds and eligible, faction-balanced raid guilds.

    Candidate rows carry name, faction, raid_nights, size_target, members and
    naturalized names. Only naturally restarted level-60 characters count.
    """
    registry = _legacy_rows()
    allowed = max(0, int(max_extra))
    factions = set()
    for candidate in candidates or ():
        if len(registry) - len(LEGACY_GUILDS) >= allowed:
            break
        row = _enrol_row(candidate, {r["name"] for r in registry}, factions)
        if row:
            registry.append(row)
            factions.add(row["faction"])
    return tuple(registry)


def run_guild_names(candidates=()) -> tuple:
    """The names of the guilds the coordinator runs: the registry's rows."""
    return tuple(row["name"] for row in guild_registry(candidates))


# --- who can go -------------------------------------------------------------


@dataclass(frozen=True)
class Member:
    """One online guild member as the coordinator sees them."""

    name: str
    guild: str
    level: int
    class_id: int
    tree: str = ""
    # The raid plan's tree for this member (overseer_raid_spec), which the
    # module spends talent points toward; used when no talent is spent yet.
    target_tree: str = ""
    map_id: int = 0
    grouped: bool = False
    group_leader: int = 0
    in_combat: bool = False
    alive: bool = True
    online: bool = True
    race: int = 0
    zone_id: int = 0
    # Average item level of what it wears (None when unread).
    gear_ilvl: float | None = None
    # Armor slots it wears (head to back, no shirt), and whether it holds a
    # main-hand weapon; None when unread.
    worn_slots: int | None = None
    has_weapon: bool | None = None
    # A shield worn in the off hand; None when unread.
    has_shield: bool | None = None
    # Whether it knows the spell its class tanks with (raidroles.TANK_KIT:
    # Defensive Stance, Bear Form); None when unread.
    has_tank_kit: bool | None = None
    # The door keys it carries in its bags or key ring (campaignplan.KEY_ITEMS;
    # the bank does not count), empty when none or unread.
    keys: frozenset = frozenset()
    # Its Lockpicking skill (633), 0 when it has none or it was not read. A
    # locked gate opens for a rogue at the lock's skill (LOCKS).
    lockpicking: int = 0
    # The units of drink in its bags; None when unread.
    drinks: int | None = None

    @property
    def played_tree(self) -> str:
        return self.tree or self.target_tree

    def plays(self, seat: str) -> bool:
        """Does this member actually PLAY the seat: its spent talents are a tree
        that tanks or heals. The raid plan's target tree does not count, and a
        class that only could tank or heal does not either (#575): Cave seated
        Enhancement shamans, Retribution paladins and Balance druids in the tank
        and healer seats, they played as damage dealers, and dungeon clear
        logged "no tank in the party" in 7 of 9 of its runs."""
        return bool(self.tree) and raidroles.fits_seat(self.class_id, self.tree, seat)

    def deals_damage(self) -> bool:
        """May this member fill a damage seat: its spent talents are not a tree
        that tanks or heals. A bot plays its tree whatever seat the coordinator
        gave it (a Protection warrior runs `tank`, `tank assist` and `pull`; a
        Holy or Discipline priest runs `heal`), so a tank or healer tree in a
        damage seat is a second tank pulling and taunting against the first, or
        a damage seat that heals. Guild runs 247, 256 and 265 each took one or
        two Protection warriors as damage dealers and all three wiped; run 271
        took a Holy priest and its pulls lasted twice as long as run 272's."""
        return not (self.plays(TANK) or self.plays(HEALER))

    def fit(self, seat: str) -> str:
        """ "spec" when the tree plays the seat, "class" when only the class
        can, "" when it cannot take the seat at all."""
        if not raidroles.can_seat(self.class_id, seat):
            return ""
        return (
            "spec"
            if raidroles.fits_seat(self.class_id, self.played_tree, seat)
            else "class"
        )


def _alive(row: dict) -> bool:
    """A released ghost reports a health of 1 and has a corpse row, and
    Player::IsAlive is false for it. A corpse row alone is not death: one
    resurrected without the corpse turning to bones keeps its row while it
    fights at full health."""
    health = int(row.get("health") or 0)
    return health > 1 or (health == 1 and not row.get("has_corpse"))


def alive_or_unread(row: dict) -> bool:
    """_alive, except a row with no health (no fresh snapshot: the member is
    offline) is taken as alive, so it reads as offline and not as dead."""
    return row.get("health") is None or _alive(row)


def _optional(row: dict, key: str, cast):
    """`cast(row[key])`, or None when the read had no value for it."""
    value = row.get(key)
    return None if value is None else cast(value)


def member_from_row(row: dict) -> Member | None:
    """A Member from one bridge read, or None when the row cannot say who."""
    name = str(row.get("name") or "")
    if not name:
        return None
    try:
        level = int(row.get("level") or 0)
        class_id = int(row.get("class_id") or 0)
        map_id = int(row.get("map_id") or 0)
    except (TypeError, ValueError):
        return None
    tree = raidroles.tree_of(class_id, row.get(raidroles.KEY))
    return Member(
        name=name,
        guild=str(row.get("guild_name") or ""),
        level=level,
        class_id=class_id,
        tree=tree,
        target_tree=str(row.get("target_tree") or ""),
        map_id=map_id,
        grouped=bool(row.get("group_leader")),
        group_leader=int(row.get("group_leader") or 0),
        in_combat=bool(row.get("in_combat")),
        alive=_alive(row),
        online=bool(row.get("online", 1)),
        race=int(row.get("race") or 0),
        zone_id=int(row.get("zone_id") or 0),
        gear_ilvl=_optional(row, "gear_ilvl", float),
        worn_slots=_optional(row, "worn_slots", int),
        has_weapon=_optional(row, "has_weapon", bool),
        has_shield=_optional(row, "has_shield", bool),
        has_tank_kit=_optional(row, "has_tank_kit", bool),
        keys=keys_of(row.get("door_keys")),
        lockpicking=int(row.get("lockpicking") or 0),
        drinks=_optional(row, "drinks", int),
    )


def keys_of(text) -> frozenset:
    """The key entries in a `door_keys` column (comma-separated), or none."""
    out = set()
    for part in str(text or "").split(","):
        part = part.strip()
        if part.isdigit():
            out.add(int(part))
    return frozenset(out)


# why_not's word for a member already in a party. A class quest party's own
# members read it too (classparty.py) and stay free to their ask.
GROUPED = "already in a group"
# why_not's word for a member of a run that is queued or inside.
IN_A_RUN = "in a guild run"
# why_not's word for a member inside its cooldown; seatlift ends it early.
RESTING = "resting after a run"
# why_not's word for a member that owes a class quest (classquest.owed).
OWES_CLASS_QUEST = "owes a class quest"
# why_not's word for a family member; familyseat.release lends one of an idle
# family to a tank or healer seat (#784).
FAMILY_MEMBER = "a family member"
# why_not's word for a character that holds a seat in an ordered raid (#2105).
# The seat rows preserve the operator's choice: the bridge reads them on every
# pass and applies the live-order window below. Deleting the rows removes the
# seats entirely (the order ended, was cancelled, or was stood down).
SEATED_IN_RAID = "seated in an ordered raid"
SEATED_SQL = (
    "SELECT s.family, s.keyword, s.name, "
    "TIMESTAMPDIFF(SECOND, s.written_at, NOW()) AS seat_age_seconds, "
    "(SELECT e.phase FROM overseer_dungeon_run_event e "
    "WHERE e.family = s.family AND e.portal = s.keyword AND e.kind = 'phase' "
    "ORDER BY e.id DESC LIMIT 1) AS latest_phase, "
    "(SELECT TIMESTAMPDIFF(SECOND, e.created_at, NOW()) "
    "FROM overseer_dungeon_run_event e WHERE e.family = s.family "
    "AND e.portal = s.keyword AND e.kind = 'phase' "
    "ORDER BY e.id DESC LIMIT 1) AS phase_age_seconds "
    "FROM overseer_raid_seat s"
)

# A SEAT BELOW 60 IS NOT HELD (2026-12-05, Refs #3733). The Molten Core order's
# seat rows stand for as long as the order is queued, so the hold above kept
# every seated raider out of every finder run, death ask and dungeon ask for
# days. guildjobs leaves a seat below the cap to "its dungeon group"
# (levelling_first), so those seats got no dungeon and no quest work at all:
# 21 seated raiders at 50-59 sat at their levels while no Sunken Temple, BRD,
# Blackrock Spire, Dire Maul, Stratholme or Scholomance run formed. A seat
# levels in those dungeons; only a seat at the raid level is kept for the pull.
SEAT_HOLD_LEVEL = 60

RAID_SEAT_LIVE_SECONDS = 30 * 60
RAID_SEAT_PROGRESS_PHASES = frozenset({"ENTER", "HOLD", "CLEAR", "RECOVER"})


def _group_seat_orders(rows) -> dict[tuple[str, str], dict]:
    """Group seat rows by (family, keyword), keeping the freshest row.

    Each value holds the seated names and the row with the smallest
    seat_age_seconds. Rows missing family, keyword or name are skipped.
    """
    orders = {}
    for row in rows or ():
        family = str(row.get("family") or "")
        keyword = str(row.get("keyword") or "")
        name = str(row.get("name") or "")
        if not family or not keyword or not name:
            continue
        key = (family, keyword)
        order = orders.setdefault(key, {"names": set(), "row": row})
        order["names"].add(name)
        age = row.get("seat_age_seconds")
        prior_age = order["row"].get("seat_age_seconds")
        if age is not None and (prior_age is None or int(age) < int(prior_age)):
            order["row"] = row
    return orders


def _order_is_live(row) -> bool:
    """An order is live while its seat row is fresh, or while its latest
    phase event is recent progress past ASSEMBLE."""
    seat_age = row.get("seat_age_seconds")
    phase = str(row.get("latest_phase") or "").upper()
    phase_age = row.get("phase_age_seconds")
    recent_seat = seat_age is not None and int(seat_age) < RAID_SEAT_LIVE_SECONDS
    recent_progress = (
        phase in RAID_SEAT_PROGRESS_PHASES
        and phase_age is not None
        and int(phase_age) < RAID_SEAT_LIVE_SECONDS
    )
    return recent_seat or recent_progress


# A raid that gathers: called, and not yet inside. The module ends a gathering
# itself by writing the next phase, and one phase may last well over an hour, so
# the bound here is only for a module that writes no more.
RAID_GATHER_PHASES = frozenset({"FORM", "ASSEMBLE", "RESTAGE"})
RAID_GATHER_SECONDS = 3 * 60 * 60


def _order_gathers(row) -> bool:
    phase = str(row.get("latest_phase") or "").upper()
    age = row.get("phase_age_seconds")
    return (
        phase in RAID_GATHER_PHASES
        and age is not None
        and int(age) < RAID_GATHER_SECONDS
    )


def gathering_raids(rows) -> dict:
    """(family, keyword) -> the seats of every raid that is called and not yet
    inside."""
    return {
        key: frozenset(order["names"])
        for key, order in _group_seat_orders(rows).items()
        if _order_gathers(order["row"])
    }


def called_raid_seats(rows) -> frozenset:
    """The names a raid has called: the seats of every live order, and of one
    whose raid still gathers. No guild errand takes one of them (#2571)."""
    called = set()
    for order in _group_seat_orders(rows).values():
        row = order["row"]
        if _order_gathers(row) or _order_is_live(row):
            called.update(order["names"])
    return frozenset(called)


def _release_reason(row) -> str:
    """Why a stale order releases its seats."""
    seat_age = row.get("seat_age_seconds")
    if seat_age is None:
        reason = "seat age unavailable"
    else:
        reason = "seat rows are %d minutes old" % (int(seat_age) // 60)
    phase = str(row.get("latest_phase") or "").upper()
    phase_age = row.get("phase_age_seconds")
    if phase:
        if phase_age is None:
            reason += "; latest phase %s age unavailable" % phase
        else:
            reason += "; latest phase %s is %d minutes old" % (
                phase,
                int(phase_age) // 60,
            )
    else:
        reason += "; no phase event"
    return reason


# THE PHASES IN WHICH MOD-OVERSEER LETS A SEAT LEAVE ITS RAID FOR A FINDER RUN
# (OverseerDecisions::RaidRunOwnsTheParty, #3801): idle, forming and restaging.
# From ASSEMBLE on the raid run owns its party, and the module refuses every
# finder-run that names one of its members with "is already in a group".
RAID_LEAVABLE_PHASES = frozenset({"", "IDLE", "FORM", "RESTAGE"})


def leavable_raid_heads(rows) -> frozenset:
    """The raid heads (overseer_raid_seat.family) whose seats the module lets
    leave the raid for a finder run: every order of that family is in a phase
    the module does not own (RAID_LEAVABLE_PHASES).

    A released seat counts as free only when its group leader is one of these
    (why_not's `raid_heads`). A stale order released by age alone (#3749) can
    still sit in ASSEMBLE, and then the module refuses the member; picking it
    only wrote a refused finder-run row, 271 of them in a day (#3801)."""
    owned = set()
    heads = set()
    for (family, _keyword), order in _group_seat_orders(rows).items():
        heads.add(family)
        phase = str(order["row"].get("latest_phase") or "").upper()
        if phase not in RAID_LEAVABLE_PHASES:
            owned.add(family)
    return frozenset(heads - owned)


def live_raid_seats(rows) -> tuple[frozenset, tuple[dict, ...]]:
    """Return held names and stale raid orders, without changing seat rows.

    An order is live while its seat row is fresh, while its latest phase event
    is recent progress past ASSEMBLE, or while it is still gathering
    (FORM, ASSEMBLE, RESTAGE within RAID_GATHER_SECONDS). Release details are
    grouped by (family, keyword) for the bridge's per-order log line.
    """
    held = set()
    released = []
    for (family, keyword), order in sorted(_group_seat_orders(rows).items()):
        row = order["row"]
        if _order_is_live(row) or _order_gathers(row):
            held.update(order["names"])
            continue
        released.append(
            {
                "family": family,
                "keyword": keyword,
                "count": len(order["names"]),
                "reason": _release_reason(row),
            }
        )
    return frozenset(held), tuple(released)


def raid_hold(seated, rows) -> frozenset:
    """The seated names the raid holds: those whose guild row is at
    SEAT_HOLD_LEVEL or above. A seat with no row here (not in these guilds,
    or unread) stays held, so an unread level never frees a seat."""
    levels = {
        str(r.get("name")): SEAT_HOLD_LEVEL
        if r.get("level") is None
        else int(r["level"])
        for r in rows or ()
        if r.get("name")
    }
    return frozenset(
        name for name in seated if levels.get(name, SEAT_HOLD_LEVEL) >= SEAT_HOLD_LEVEL
    )


def why_not(
    member: Member,
    busy: set,
    resting: set,
    family: set,
    benched=frozenset(),
    owed=frozenset(),
    seated=frozenset(),
    seated_in_raid=frozenset(),
    raid_heads=frozenset(),
) -> str:
    """Why this member cannot be picked now, or "".

    `seated` is the names the raid holds (guildrun.raid_hold): a finder run
    never takes one, so the raid keeps every held seat to the pull (#2105).

    `seated_in_raid` is every name that holds a seat in an ordered raid
    (overseer_raid_seat), held or released. A released seat whose only group
    is its own family's ordered raid is free for a finder run or ask (#3761).

    `raid_heads` is the group-leader guids of the raid heads: a released seat
    is free only when its group leader is one of them, so a released seat that
    has joined another party (a death-loop or class-quest party) stays GROUPED.

    `owed` is the names of the members that owe a class quest: the operator's
    rule is that a class quest comes before any dungeon, so none is picked."""
    if member.name in family:
        return FAMILY_MEMBER
    if member.name in seated:
        return SEATED_IN_RAID
    if not member.online:
        return "offline"
    if member.name in busy:
        return IN_A_RUN
    if member.name in resting:
        return RESTING
    if member.name in benched:
        return "refused a run just now"
    if member.name in owed:
        return OWES_CLASS_QUEST
    # Where a member stands is read before its gear: a member left inside a
    # dungeon read as "gear too weak", which hid 50 of them (2026-10-04).
    if member.map_id not in OPEN_WORLD_MAPS:
        return "inside " + places.map_name(member.map_id)
    if not member.alive:
        return "dead"
    if member.in_combat:
        return "in combat"
    if member.grouped:
        if (
            member.name in seated_in_raid
            and member.name not in seated
            and member.group_leader in raid_heads
        ):
            return ""
        return GROUPED
    return ""


def free_members(
    rows: list[dict],
    busy: set[str],
    resting: set[str],
    family: set[str],
    benched: frozenset[str] = frozenset(),
    owed: frozenset[str] = frozenset(),
    seated: frozenset[str] = frozenset(),
) -> tuple[list[Member], dict[str, int]]:
    """The free guild roster and the reasons each other member was held."""
    free = []
    held = {}
    for row in rows:
        member = member_from_row(row)
        if member is None:
            continue
        why = why_not(member, busy, resting, family, benched, owed, seated)
        if why:
            held[why] = held.get(why, 0) + 1
            continue
        free.append(member)
    return free, held


# ROOM TO LOOT BEFORE THE DOOR (#1568). Three Deadmines guild runs stalled at
# the Iron Clad Door on 2026-10-27 because every member out of combat that
# knew Opening had full bags, so nobody could loot the Defias Gunpowder. A
# member with fewer than BAG_ROOM_FREE_SLOTS free general-bag slots is held
# out of a run, its ask or yes taken back, so it is no longer spoken for and
# the guild jobs pass sends it to sell (guildjobs.loot_room_short already asks
# a sale of it there); with room again it is free to ask or answer. The wait
# is bounded: once a member has been short for BAG_ROOM_WAIT_SECONDS it is
# free to a run again, so one who cannot reach a vendor, or carries nothing a
# vendor will buy, does not hold the run for ever. The family's own campaign has its hold at the resume
# floor (bag_pressure.campaign_resume_short).
SHORT_OF_BAG_ROOM = "short of bag room"
BAG_ROOM_FREE_SLOTS = 4
BAG_ROOM_WAIT_SECONDS = 20 * 60


# A RAID SEAT UNDER THIS LEVEL IS THERE TO LEVEL. The hold above exists so a
# door can be looted; on 2026-11-15 about 38 of 81 members per guild sat in it
# at once while 5 to 12 were free to a group, the largest single hold. A seat
# below the cap is never held for room: its group needs five, and a full bag
# costs it a loot, not a run.
SEAT_LEVEL_TARGET = 60


def levelling_seats(rows) -> frozenset:
    """The names of the approved raid seats still below SEAT_LEVEL_TARGET.

    `rows` are the guild member rows; an approved seat carries its plan tree
    (`target_tree`, from overseer_raid_spec). An unread level counts as none."""
    out = set()
    for row in rows or ():
        name = str(row.get("name") or "")
        level = row.get("level")
        if not name or not row.get("target_tree"):
            continue
        if isinstance(level, bool) or not isinstance(level, int):
            continue
        if level < SEAT_LEVEL_TARGET:
            out.add(name)
    return frozenset(out)


def bag_room_holds(
    free_slots: dict,
    since: dict,
    now: float,
    floor: int = BAG_ROOM_FREE_SLOTS,
    wait: float = BAG_ROOM_WAIT_SECONDS,
    exempt=frozenset(),
) -> tuple:
    """(names held for bag room now, the clock to keep for the next pass).

    `free_slots` is name -> free general-bag slots; `since` is the clock this
    returned last time (name -> when it was first read short). A member short
    of `floor` is held until it has been short for `wait` seconds; a member
    with room, or one whose bags were not read, is forgotten, so a later
    shortage starts a new wait. An unread or negative reading holds nobody: a
    broken read must not keep a guild out of its dungeons. A name in `exempt`
    (levelling_seats) is neither held nor clocked."""
    clock = {}
    held = set()
    for name, free in (free_slots or {}).items():
        if name in exempt:
            continue
        if not isinstance(free, int) or isinstance(free, bool):
            continue
        if free < 0 or free >= floor:
            continue
        start = (since or {}).get(name, now)
        clock[name] = start
        if now - start < wait:
            held.add(name)
    return frozenset(held), clock


# ONE SALE AFTER EVERY RUN (#3731). A run fills the bags, and the next one took
# the seat before it reached a vendor, though its plan named what to sell. A
# raid seat the guild jobs pass names as due (guildjobs.sale_due) is held out of
# the next run until it has sold once since its last run, for at most
# SALE_HOLD_SECONDS after that run ended. The bound is the run's own end, so it
# needs no clock, outlives a restart, and starts again only with a new run.
SELLS_FIRST = "sells before its next run"
SALE_HOLD_SECONDS = 45 * 60


def unsold_since_run(runs, sold: dict) -> frozenset:
    """The members of `runs` (ended within SALE_HOLD_SECONDS) with no sale since
    their last one ended.

    `sold` is name -> when its latest sale was done, on the clock of
    `ended_at`. A run that never went in, or was left at once (rests_members),
    filled no bag and counts for nobody."""
    ended: dict = {}
    for row in runs or ():
        at = row.get("ended_at")
        if at is None or not rests_members(row):
            continue
        for member in _member_list(row["members"]):
            name = member["name"]
            ended[name] = max(at, ended.get(name, at))
    return frozenset(n for n, at in ended.items() if n not in sold or sold[n] < at)


# THE CORE ATTUNEMENT BEFORE THE NEXT RUN (#4152). The guild jobs pass walks a
# level 60 raid seat without Attunement to the Core to Lothos Riftwaker
# (guildjobs.attune_step, #4102), but a seat picked for a run is spoken for, so
# on 2026-12-11 no seat of 70 reached him in 6.5 hours. A seat the guild jobs
# pass names as due (guildjobs.attune_due) is held out of a run that has not
# formed, its ask or yes taken back, for ATTUNE_HOLD_SECONDS, while the guild
# jobs pass sends it. The hold is bounded: once that time is spent the seat is
# free to runs again, and it is held again no sooner than ATTUNE_HOLD_EVERY_SECONDS
# after the hold began, so a seat that cannot reach Lothos does not keep its
# guild out of its dungeons. A run already queued or inside is never touched,
# and a seat still levelling is never held (#2106).
GOES_TO_LOTHOS = "goes to Lothos for the Core attunement"
ATTUNE_HOLD_SECONDS = 60 * 60
ATTUNE_HOLD_EVERY_SECONDS = 4 * 3600


def attune_holds(
    due,
    since: dict,
    now: float,
    wait: float = ATTUNE_HOLD_SECONDS,
    every: float = ATTUNE_HOLD_EVERY_SECONDS,
    exempt=frozenset(),
) -> tuple:
    """(names held for the attunement walk now, the clock to keep).

    `due` is the names with a walk to Lothos to make; `since` is the clock this
    returned last time (name -> when its hold began). A due name is held for
    `wait` seconds from the start of its hold; a new hold starts once `every`
    seconds have passed since the last began. A name no longer due (it took or
    handed in the quest) is forgotten, and a name in `exempt` (levelling_seats)
    is neither held nor clocked."""
    clock = {}
    held = set()
    for name in due or ():
        if name in exempt:
            continue
        start = (since or {}).get(name)
        if start is None or now - start >= every:
            start = now
        clock[name] = start
        if now - start < wait:
            held.add(name)
    return frozenset(held), clock


# A FULL SEAT SELLS BEFORE IT GOES IN (#3731). The hold above ends 45 minutes
# after the last run, sold or not, and never touches a seat that has been out
# for longer. So seats with no free slot and a dozen stacks to sell went in
# again, and what they won there had no place. A raid seat the guild jobs pass
# names as due (guildjobs.sale_due) is held on a clock of its own, kept as the
# attunement's is (attune_holds): at most SELL_HOLD_SECONDS, and again no sooner
# than SELL_HOLD_EVERY_SECONDS after that hold began, so a seat that reaches no
# vendor still gets its runs. A seat no longer due loses its clock.
SELL_HOLD_SECONDS = 45 * 60
SELL_HOLD_EVERY_SECONDS = 3 * 3600


# A MEMBER THAT STANDS STILL SITS OUT THE ASKS (#4431). The guild jobs pass gives
# no step to a member that is spoken for, and an ask nobody fills lives ten
# minutes, with the next one answered about a minute later. In the 12 hours to
# 2026-12-26 09:00 UTC, 33 of 575 dungeon asks became a run; Booga was spoken for
# at 25 of the 26 Cave passes from 00:17 on, and stood on one spot for eight hours
# with its hearth planned. A member that has stood still for
# standstill.STILL_MINUTES is held out of a run that has not formed, its ask or yes
# taken back, for STILL_HOLD_SECONDS: longer than the 32 minutes that were the
# longest wait between two passes that day, so one pass always finds it free.
# It is held again no sooner than STILL_HOLD_EVERY_SECONDS after the hold began,
# which is also when the hearth of a seat that levels first falls due
# (standstill.SEAT_STILL_MINUTES). A run already queued or inside is never
# touched, and a seat still levelling is never held (#2106).
STOOD_STILL = "stood still for an hour, waits for a guild job"
STILL_HOLD_AFTER_MINUTES = 60  # standstill.STILL_MINUTES, which imports this module
STILL_HOLD_SECONDS = 40 * 60
STILL_HOLD_EVERY_SECONDS = 2 * 3600


def still_holds(still, since: dict, now: float, exempt=frozenset()) -> tuple:
    """(names held out of the asks for a guild job now, the clock to keep).

    `still` is name -> minutes stood on one spot (standstill.all_minutes);
    `since` is the clock this returned last time. Bounded as attune_holds is; a
    member that moved is forgotten."""
    due = [n for n, stood in (still or {}).items() if stood >= STILL_HOLD_AFTER_MINUTES]
    return attune_holds(
        due, since, now, STILL_HOLD_SECONDS, STILL_HOLD_EVERY_SECONDS, exempt
    )


# A MOLTEN CORE SEAT WITH AN ACTIONABLE CLASS QUEST SITS OUT NEW 5-MAN GUILD
# RUNS (#4431). Mirrors attune_holds (#4152) with five bounds:
#   (a) only seats of the Molten Core list at level 60;
#   (b) 6 hours held without a step forward on that quest, then 6 hours
#       runnable (12-hour cycle), resetting if the quest advances;
#   (c) a seat whose class quest itself needs that dungeon is not held out of
#       that dungeon (class_quest_doors);
#   (d) a run already formed is never broken;
#   (e) tanks and healers stay held too, unless that leaves a guild with fewer
#       than CLASS_HOLD_TANK_FLOOR runnable tanks, in which case the hold yields
#       for its tanks, or with fewer than CLASS_HOLD_HEALER_FLOOR runnable
#       healers, in which case it lets as many go as are missing (#2422).
MC_CLASS_QUEST_HOLD = "owes an actionable class quest (Molten Core seat)"
CLASS_HOLD_SECONDS = 6 * 3600
CLASS_HOLD_EVERY_SECONDS = 12 * 3600
CLASS_HOLD_TANK_FLOOR = 3
CLASS_HOLD_HEALER_FLOOR = 3


def mc_seats_at_cap(rows, seats=None) -> frozenset:
    """Molten Core seat names at level SEAT_LEVEL_TARGET (60) or above.

    A row qualifies when its level is an int >= 60 and it is either on the
    supplied `seats` list or carries an approved raid plan `target_tree`."""
    out = set()
    for row in rows or ():
        name = str(row.get("name") or "")
        level = row.get("level")
        if not name or isinstance(level, bool) or not isinstance(level, int):
            continue
        if level < SEAT_LEVEL_TARGET:
            continue
        if row.get("target_tree") or (seats is not None and name in seats):
            out.add(name)
    return frozenset(out)


def _unpack_class_clock(prev):
    if isinstance(prev, (tuple, list)) and len(prev) == 2:
        return float(prev[0]), prev[1]
    return float(prev), None


def _seats_tank(member: Member) -> bool:
    return member.plays(TANK) and tank_ready(member)


def _seats_healer(member: Member) -> bool:
    return may_heal(member) and covered(member)


def _runnable_by_guild(rows, already_held, seats) -> dict:
    """guild -> names of its members free to run now whom `seats` takes, those
    of `already_held` left out."""
    held = set(already_held or ())
    by_guild: dict = {}
    for row in rows or ():
        member = member_from_row(row)
        if member is None or member.name in held:
            continue
        if not (
            member.online
            and member.alive
            and not member.in_combat
            and member.map_id in OPEN_WORLD_MAPS
        ):
            continue
        if seats(member):
            by_guild.setdefault(member.guild, set()).add(member.name)
    return by_guild


# HOW MANY OF A GUILD THE SALE HOLD LEAVES FREE FOR EACH SCARCE SEAT (#3731).
# Nearly every ask that found no group found no healer, and a guild asks for
# several doors at a time, so one free healer is not enough: three.
SELL_HOLD_TANKS_FREE = 1
SELL_HOLD_HEALERS_FREE = 3


def _let_go(held: set, free: set, floor: int, first) -> None:
    """Take names out of `held`, by `first`, until `floor` of `free` are out."""
    short = floor - len(free - held)
    if short > 0:
        held.difference_update(sorted(free & held, key=first)[:short])


def enough_go(held, rows, taken=(), room=None, fresh=(), promised=()) -> frozenset:
    """`held` less the tanks and healers a guild cannot do without.

    A guild whose free healers are held to sell forms no group. Of those held,
    the ones with the most free slots (`room`, name -> slots) go in as they are,
    until SELL_HOLD_TANKS_FREE and SELL_HOLD_HEALERS_FREE are free. `taken` are
    the members any other hold keeps out of a run: they are not free.

    `fresh` are those just out of a run, who sell before the next one: of them
    only the last tank and the last healer goes. `promised` are the members of an
    open ask: a healer among them, not fresh, keeps the word given, or the ask
    would lose its healer when another one comes free."""
    held = set(held or ())
    fresh = held & set(fresh or ())
    promised = set(promised or ())
    room = room or {}

    def first(name):
        return -int(room.get(name) or 0), name

    for free in _runnable_by_guild(rows, taken, _seats_tank).values():
        _let_go(held, free, SELL_HOLD_TANKS_FREE, first)
    for free in _runnable_by_guild(rows, taken, _seats_healer).values():
        held -= (free & promised) - fresh
        _let_go(held, free - (fresh & held), SELL_HOLD_HEALERS_FREE, first)
        _let_go(held, free, 1, first)
    return frozenset(held)


def class_quest_holds(
    due,
    since: dict,
    now: float,
    *,
    rows=(),
    already_held=frozenset(),
    mc_seats=None,
    wait: float = CLASS_HOLD_SECONDS,
    every: float = CLASS_HOLD_EVERY_SECONDS,
    tank_floor: int = CLASS_HOLD_TANK_FLOOR,
    healer_floor: int = CLASS_HOLD_HEALER_FLOOR,
) -> tuple:
    """(names held for an actionable class quest now, the clock to keep).

    `due` is name -> progress token (or an iterable of names, treated as empty
    token). `since` is name -> (start_monotonic, last_progress_token).
    """
    eligible = mc_seats_at_cap(rows, seats=mc_seats)
    due_map = due if isinstance(due, dict) else {name: "" for name in (due or ())}
    prev_map = since or {}
    clock = {}
    held = set()
    for name, mark in due_map.items():
        if name not in eligible:
            continue
        prev = prev_map.get(name)
        if prev is None:
            start = now
        else:
            prev_start, prev_mark = _unpack_class_clock(prev)
            if mark != prev_mark or now - prev_start >= every:
                start = now
            else:
                start = prev_start
        clock[name] = (start, mark)
        if now - start < wait:
            held.add(name)
    due_held = frozenset(held)
    for tanks in _runnable_by_guild(rows, already_held, _seats_tank).values():
        if len(tanks - held) < tank_floor:
            held -= tanks

    def held_longest(name):
        return clock[name][0], name

    for healers in _runnable_by_guild(rows, already_held, _seats_healer).values():
        _let_go(held, healers, healer_floor, held_longest)
    for name in due_held - held:
        if name in prev_map:
            clock[name] = prev_map[name]
        else:
            clock.pop(name, None)
    return frozenset(held), clock


def _quest_spawn_maps(quest) -> set:
    maps = set()
    for spot in (*getattr(quest, "starters", ()), *getattr(quest, "enders", ())):
        map_id = getattr(spot, "map_id", None)
        if map_id is not None:
            maps.add(int(map_id))
    for spot in getattr(quest, "fields", ()):
        map_id = getattr(spot, "map_id", None)
        if map_id is not None:
            maps.add(int(map_id))
    return maps


def class_quest_doors(needs, due_quests=None, book=None, doors=()) -> dict:
    """name -> frozenset of dungeon door keywords needed by the seat's own
    class quest (from guildsocial Needs and, when present, classquest.Book)."""
    out: dict = {}
    for name, items in (needs or {}).items():
        for need in items or ():
            if getattr(need, "class_quest", False) and getattr(need, "keyword", ""):
                out.setdefault(name, set()).add(str(need.keyword))
    if book is not None and due_quests and doors:
        by_map: dict = {}
        for door in doors:
            by_map.setdefault(int(door.map_id), set()).add(door.keyword)
        quests = getattr(book, "quests", {}) or {}
        for name, qid in due_quests.items():
            quest = quests.get(int(qid)) if qid else None
            if quest is None:
                continue
            for map_id in _quest_spawn_maps(quest):
                if map_id in by_map:
                    out.setdefault(name, set()).update(by_map[map_id])
    return {name: frozenset(kws) for name, kws in out.items() if kws}


def settling(uptime_seconds, settle_seconds: int = SETTLE_SECONDS) -> bool:
    """Whether the worldserver is too newly started to pick anyone. An
    unknown uptime (no uptime table) does not hold the coordinator back."""
    if uptime_seconds is None:
        return False
    return int(uptime_seconds) < settle_seconds


def refused_member(why: str) -> str:
    """The member a module refusal names ("'Daidanden' is dead"), or ""
    when the refusal is about the realm or the door rather than one member."""
    text = str(why or "")
    if not text.startswith("'"):
        return ""
    end = text.find("'", 1)
    return text[1:end] if end > 1 else ""


# A refusal over something that passes in seconds benches nobody: a member
# refused for being in a fight is free again the moment the fight ends.
PASSING_REFUSALS = ("in combat",)


def benched(recent: list) -> set:
    """Members named by recent refusals: BENCH_MINUTES back, or QUEUE_BENCH_MINUTES
    for a battleground-queue refusal, except one that passes (PASSING_REFUSALS).
    A row whose age_minutes is missing or None counts as fresh (age 0)."""
    out = set()
    for row in recent:
        if str(row.get("outcome") or "") != "refused":
            continue
        if any(word in str(row.get("why") or "") for word in PASSING_REFUSALS):
            continue
        queue_refusal = "waiting in a battleground queue" in str(row.get("why") or "")
        window = QUEUE_BENCH_MINUTES if queue_refusal else BENCH_MINUTES
        if int(row.get("age_minutes") or 0) >= window:
            continue
        name = refused_member(row.get("why"))
        if name:
            out.add(name)
    return out


# A SEAT IN A BATTLEGROUND QUEUE IS NOT PROPOSED (#2654). The module refuses a
# run over one named member waiting in a battleground queue. Only a raid seat
# that owes the attunement is sent out of one (pvpgear.leaves); a queue the pvp
# rung opened before levelling came first (#2583) stands until the
# worldserver restarts, and each seat in one cost a run's whole minute as a
# refusal while the run was formed again without it. The module's own answers
# say who is queued: a `bg-queue` row it answered "queued" or "already", newer
# than the worldserver's start and with no accepted `bg-leave` since.
#
# Below the cap a queue is held for as long as the worldserver has been up (a
# restart empties every queue), at the cap only while the row is fresh: the pvp
# rung asks again inside QUEUED_FRESH_MINUTES (pvpgear.WAITING_MINUTES).
#
# A `bg-leave` the core did not carry out (STILL_IN_QUEUE) says the seat is in
# the queue now: the core lets nobody out in a fight. The pvp pass asks again
# (pvpgear.LEAVE_RETRY_MINUTES), so it too holds only while fresh.
STILL_IN_QUEUE = "the core did not remove the character from the queue"
QUEUED_FRESH_MINUTES = 45
QUEUED_LEVEL_CAP = 60
QUEUED_LOOKBACK_HOURS = 24
QUEUED_SEATS_SQL = (
    "SELECT o.target_name AS name, c.level AS level, "
    "IF(o.command LIKE 'bg-leave %%', 'bg-leave', 'bg-queue') AS verb, "
    "CASE WHEN o.result LIKE '%%" + STILL_IN_QUEUE + "%%' THEN 'still in' "
    "WHEN o.status = 'error' THEN '' "
    "WHEN o.result LIKE '%%\"outcome\":\"queued\"%%' THEN 'queued' "
    "WHEN o.result LIKE '%%\"outcome\":\"already\"%%' THEN 'already' "
    "WHEN o.result LIKE '%%\"outcome\":\"left\"%%' THEN 'left' "
    "ELSE '' END AS answer, "
    "TIMESTAMPDIFF(MINUTE, o.created_at, NOW()) AS age_minutes "
    "FROM overseer_command o LEFT JOIN characters c ON c.name = o.target_name "
    "WHERE (o.command LIKE 'bg-queue %%' OR o.command LIKE 'bg-leave %%') "
    "AND o.created_at > NOW() - INTERVAL %s HOUR ORDER BY o.id DESC"
)
UPTIME_SQL = "SELECT UNIX_TIMESTAMP() - MAX(starttime) AS up FROM acore_auth.uptime"


def queued_seats(rows, uptime_minutes) -> set:
    """Names the module's answers say sit in a battleground queue now.

    `rows` are QUEUED_SEATS_SQL's, newest first; the newest accepted answer of
    a member decides, a refused or failed one says nothing. `uptime_minutes` is
    the worldserver's age, None when unread (the lookback bounds it then)."""
    lookback = QUEUED_LOOKBACK_HOURS * 60
    decided: set = set()
    held: set = set()
    for row in sorted(rows or (), key=lambda r: int(r.get("age_minutes") or 0)):
        name = str(row.get("name") or "")
        verb, said = str(row.get("verb") or ""), str(row.get("answer") or "")
        age = int(row.get("age_minutes") or 0)
        if not name or name in decided:
            continue
        if verb == "bg-leave" and said in ("left", "already"):
            decided.add(name)
        elif verb == "bg-leave" and said == "still in":
            decided.add(name)
            if age <= QUEUED_FRESH_MINUTES:
                held.add(name)
        elif verb == "bg-queue" and said in ("queued", "already"):
            decided.add(name)
            level = row.get("level")
            below = level is not None and int(level) < QUEUED_LEVEL_CAP
            window = (
                lookback
                if uptime_minutes is None
                else min(lookback, int(uptime_minutes))
            )
            if age <= (window if below else QUEUED_FRESH_MINUTES):
                held.add(name)
    return held


def read_queued_seats(cur) -> set:
    """queued_seats, read on `cur`; empty when the reads fail, so a broken
    read never keeps a guild out of its dungeons."""
    try:
        cur.execute(UPTIME_SQL)
        up = (cur.fetchone() or {}).get("up")
        cur.execute(QUEUED_SEATS_SQL, (QUEUED_LOOKBACK_HOURS,))
        rows = list(cur.fetchall())
    except Exception:  # noqa: BLE001 - any read failure holds nobody
        _log.exception("guild runs: the queued seats are unreadable; none is held")
        return set()
    return queued_seats(rows, None if up is None else int(up) // 60)


def family_seat_benched(recent: list) -> set:
    """Members in recent runs abandoned for missing live tank/healer roles."""
    return {
        member["name"]
        for row in recent
        if str(row.get("outcome") or "") == "abandoned"
        and "not both alive inside" in str(row.get("why") or "")
        and int(row.get("bosses_done") or 0) == 0
        for member in _member_list(row.get("members"))
        if member.get("name")
    }


def wipe_step_down_doors(recent: list) -> frozenset:
    """(member name, keyword) pairs barred for WIPE_STEP_DOWN_DOOR_HOURS after
    a run that went in, was not cleared and cost WIPE_BAR_DEATHS (#2422). Read
    off the end the realm gave the run, so a run cleared after wipes bars
    nobody."""
    return frozenset(
        (member["name"], str(row.get("keyword") or ""))
        for row in (recent or ())
        if str(row.get("outcome") or "") in WENT_IN
        and str(row.get("outcome") or "") != CLEARED
        and int(row.get("deaths") or 0) >= WIPE_BAR_DEATHS
        and str(row.get("keyword") or "")
        for member in _member_list(row.get("members"))
        if member.get("name")
    )


def rests_members(row: dict) -> bool:
    """Whether an ended run should put its members on cooldown."""
    if str(row.get("outcome") or "") not in WENT_IN:
        return False
    return not (
        str(row.get("outcome") or "") == "abandoned"
        and int(row.get("bosses_done") or 0) == 0
        and int(row.get("seconds_inside") or 0) < SHORT_ABANDON_SECONDS
        and int(row.get("deaths") or 0) == 0
    )


def swap_now(latest: list, max_swaps: int = MAX_SWAPS) -> bool:
    """Whether to form again without waiting FORM_EVERY_SECONDS. `latest` is
    the newest runs of any state, newest first. True when the newest was
    refused over one named member and fewer than `max_swaps` such refusals
    came in a row; a run formed since (queued, inside) heads the list and
    ends the streak."""
    streak = 0
    for row in latest:
        if str(row.get("outcome") or "") != "refused" or not refused_member(
            row.get("why")
        ):
            break
        streak += 1
    return 0 < streak < max_swaps


# --- the doors ----------------------------------------------------------------


@dataclass(frozen=True)
class Door:
    keyword: str
    place: str
    floor: int
    ceiling: int
    map_id: int
    finder_floor: int
    # The level the tank and healer seats must stand at (carries); 0 unread.
    carry_floor: int = 0
    # THE KEY THE WING NEEDS, item entry and name (campaignplan.door_lock), or
    # 0 and "": a run there seats a member who carries it (opens_for).
    key: int = 0
    key_name: str = ""


# THE SEATS THAT CARRY A GROUP STAND AT ITS BOSSES' LEVEL. Measured on wow-dev
# (2026-10-07 to 10-09): 0 of 57 guild runs cleared the Deadmines. 60 of the 68
# Deadmines runs ever made sat a tank or a healer under its bosses' level 20
# (level-17 to 19 priests and an 18 to 19 paladin tank), and the tank died
# first in 33 of the 51 runs with deaths read. The same line splits the doors
# the guilds do clear: Ragefire runs whose tank and healer both stood at its
# bosses' 16 cleared 21 of 38, those under it 10 of 89; Wailing Caverns at its
# bosses' 20, 3 of 11 against 3 of 111. A damage dealer goes in at the door's
# floor as before; only the two seats that carry the group wait for the level.
#
# The bosses' level is the highest credited encounter on the door's map
# (BOSS_LEVELS_SQL), never more than the top of the door's first band (floor
# plus BAND_SPREAD, so the Graveyard is not held to the Cathedral's bosses on
# the Monastery's shared map) or its ceiling (a level-60 door's skull bosses
# read 62 and 63).
BOSS_LEVELS_SQL = (
    "SELECT cr.map AS map_id, MAX(ct.maxlevel) AS level "
    "FROM acore_world.instance_encounters ie "
    "JOIN acore_world.creature_template ct ON ct.entry = ie.creditEntry "
    "JOIN acore_world.creature cr ON cr.id = ie.creditEntry "
    "WHERE ie.creditType = 0 GROUP BY cr.map"
)


def carry_floor(boss_level: int, floor: int, ceiling: int) -> int:
    """The level a door's tank and healer must stand at: its bosses', capped
    at the top of its first band and at its ceiling; 0 (no hold) unread."""
    if int(boss_level) <= 0:
        return 0
    return min(int(boss_level), int(floor) + BAND_SPREAD, int(ceiling))


def doors(finder_floors: dict | None = None, boss_levels: dict | None = None) -> list:
    """Every door mod-overseer has a portal for, with the level it wants
    (council's floor), the level it is outgrown at (campaignplan's ceiling),
    the finder's own minimum (dungeon_access_template, by map, read by
    the bridge; the council floor when unread) and the level its tank and
    healer must stand at (carry_floor, off BOSS_LEVELS_SQL by map)."""
    floors = finder_floors or {}
    bosses = boss_levels or {}
    out = []
    for run in campaignplan.RUNS:
        if run.keyword in dungeonpath.WITHHELD_DOORS:
            continue
        floor = council.door_floor(run.keyword)
        key, key_name, _where = campaignplan.door_lock(run.keyword) or (0, "", "")
        out.append(
            Door(
                keyword=run.keyword,
                place=council.keyword_place(run.keyword),
                floor=floor,
                ceiling=int(run.ceiling),
                map_id=run.map_id,
                finder_floor=int(floors.get(run.map_id, floor)),
                carry_floor=carry_floor(
                    int(bosses.get(run.map_id, 0)), floor, int(run.ceiling)
                ),
                key=int(key),
                key_name=key_name,
            )
        )
    return out


# A KEYED WING SEATS A MEMBER WHO CARRIES THE KEY (#785). mod-dungeon-clear
# opens a keyed door only for a party member who carries its key or picks its
# lock, as a party of players would, so a group without one stops at the door:
# the Armory at Herod's Door, the Cathedral at the Chapel Door, Dire Maul West
# at its Crescent doors, Blackrock Depths at the Shadowforge gates. Nothing
# grants a key. Each comes the way a player gets it: the Scarlet Key from
# Doan's Strongbox in the Library, the Crescent Key from Pusillin in Dire Maul
# East, the Shadowforge Key from the quest Dark Iron Legacy, the Key to the
# City from Magistrate Barthilas.
def key_holder(members, door) -> Member | None:
    """The first of `members` who carries `door`'s key, or None (also None
    for a door that needs no key)."""
    if not getattr(door, "key", 0):
        return None
    return next((m for m in members if door.key in m.keys), None)


def opens_for(members, door) -> bool:
    """Whether these members can get through `door`: it needs no key, or one
    of them carries it."""
    return not getattr(door, "key", 0) or key_holder(members, door) is not None


def key_words(members, door) -> str:
    """ "'Name' carries the Scarlet Key" for a keyed door, "" for any other."""
    holder = key_holder(members, door)
    return "'%s' carries %s" % (holder.name, door.key_name) if holder else ""


# A LOCK INSIDE A DUNGEON (#2056, #4101). It bars no run, as a keyed wing's
# door does: a party without an opener clears up to the gate. A family seats a
# stand-in for it (standin.py), and a guild party with a member after the Core
# Fragment, which lies behind it, seats an opener (guildsocial.py).
ROGUE = 4


@dataclass(frozen=True)
class Lock:
    """A gate inside a dungeon that opens for a party member carrying `item`
    or a rogue at Lockpicking `skill`."""

    item: int
    skill: int
    gate: str
    key_name: str


# By the dungeon's map id (Door.map_id). Blackrock Depths: the Shadowforge Gate
# (gameobject 170559) and the other Shadowforge gates take the Shadowforge Key
# (11000) or Lockpicking 250.
LOCKS = {
    230: Lock(11000, 250, "the Shadowforge Gate", "the Shadowforge Key"),
}


def lock_of(door) -> Lock | None:
    """The lock inside `door`'s dungeon the party must open, or None."""
    if door is None:
        return None
    return LOCKS.get(int(getattr(door, "map_id", 0) or 0))


def opens_lock(member: Member, lock: Lock) -> bool:
    """Whether `member` gets `lock` open: it carries the key, or it is a rogue
    at the lock's Lockpicking."""
    if lock.item in (member.keys or ()):
        return True
    return int(member.class_id) == ROGUE and int(member.lockpicking) >= lock.skill


def lock_words(member: Member, lock: Lock) -> str:
    """How `member` opens `lock`: "Whakk picks the Shadowforge Gate
    (Lockpicking 250)"."""
    if lock.item in (member.keys or ()):
        return "%s carries %s" % (member.name, lock.key_name)
    return "%s picks %s (Lockpicking %d)" % (member.name, lock.gate, member.lockpicking)


# A SEAT IS LEVEL-MATCHED, OR IT COSTS THE GROUP ITS EXPERIENCE. The core gives
# a member nothing when it is above the highest member the victim is not gray
# to, halves every member's experience when the victim is gray to the highest
# member, and splits a kill by level share, so a level 54 tank or a lent
# level 60 healer in a door for levels 35 to 44 takes the largest share of
# kills that are gray to it and halves the four members who are levelling.
# `gray_cutoff` is the core's own gray level (a mob at or under it is gray); a
# door's mobs are taken at its floor, the lowest level the door asks for, which
# only ever reads them lower than they are, so the rule errs toward refusing.
def gray_cutoff(level: int) -> int:
    """The highest mob level that is gray to a character of `level`."""
    level = int(level)
    if level <= 5:
        return 0
    if level < 40:
        return level - 5 - level // 10
    if level < 60:
        return level - 1 - level // 5
    return level - 9


def kills_gray(level: int, door: Door) -> bool:
    """Whether a member of `level` in `door` makes the door's mobs gray to it."""
    floor = getattr(door, "floor", None)
    if floor is None:
        return False  # an unread floor holds nobody, as an unread bosses' level does
    return int(floor) <= gray_cutoff(level)


def carries(member: Member, door: Door) -> bool:
    """May this member take the tank or healer seat at this door: at or over
    its carry_floor. An unread bosses' level holds nobody."""
    return int(member.level) >= int(door.carry_floor)


def band_of(levels) -> str:
    """The five-level band a group's average falls in: "15-19"."""
    levels = [int(x) for x in levels]
    if not levels:
        return "?"
    mean = sum(levels) / len(levels)
    low = int(mean) // 5 * 5
    return "%d-%d" % (low, low + 4)


ALLIANCE_RACES = frozenset({1, 3, 4, 7, 11})
HORDE_RACES = frozenset({2, 5, 6, 8, 10})


def faction_of(members) -> str:
    """ "Alliance", "Horde" or "" off the members' own races."""
    races = {int(m.race) for m in members if m.race}
    if races and races <= ALLIANCE_RACES:
        return "Alliance"
    if races and races <= HORDE_RACES:
        return "Horde"
    return ""


# THE OTHER FACTION'S HOME GROUND, where its guards kill a member on sight.
# Measured on wow-dev (2026-09-28): 60 of 159 guild deaths in 30 minutes were
# Alliance members killed by Razor Hill Grunts (level 30 to 32) in Durotar,
# after Cave runs into Ragefire Chasm, a door inside Orgrimmar, left them on
# the Horde side. Zones: Durotar and Orgrimmar; Elwynn Forest and Stormwind.
HOSTILE_HOME_ZONES = {"Alliance": frozenset({14, 1637}), "Horde": frozenset({12, 1519})}
# The dungeon maps whose doors stand inside a capital (council._inside_capital).
HOSTILE_CAPITAL_DUNGEONS = {"Alliance": frozenset({389}), "Horde": frozenset({34})}


# THE ONLY NON-CONTINENT MAP A MEMBER LIVES ON ALONE: Acherus, the death
# knights' starting land, is a map of its own and no dungeon.
SOLO_HOME_MAPS = frozenset({609})


# Alterac Valley, Warsong Gulch and Arathi Basin. A member playing one for
# honor (pvpgear, #589) is not stranded: a hearthstone out of a battleground
# would end its game and mark it a deserter.
BATTLEGROUND_MAPS = frozenset({30, 489, 529})


def left_inside(member: Member) -> bool:
    """Alone, ungrouped, inside a dungeon: what a lost or timed-out guild run
    leaves behind. Measured on wow-dev (2026-10-04): 30 Bonkers members alone
    in Ragefire Chasm and 20 Cave members alone in Wailing Caverns, none
    grouped, there since the runs of 2026-09-30 and 2026-10-01 ended without
    them. Nothing walks a random bot out of an instance, and why_not holds
    every one of them from the next run. A battleground is not a dungeon."""
    return (
        member.map_id not in OPEN_WORLD_MAPS
        and member.map_id not in SOLO_HOME_MAPS
        and member.map_id not in BATTLEGROUND_MAPS
    )


def stranded(member: Member, faction: str) -> bool:
    """A living member standing on the other faction's home ground, inside a
    dungeon whose door is in the other faction's capital, or left alone inside
    any dungeon (left_inside): it hearths home."""
    if not member.alive or member.in_combat or member.grouped:
        return False
    if left_inside(member):
        return True
    if not faction:
        return False
    return member.zone_id in HOSTILE_HOME_ZONES.get(
        faction, ()
    ) or member.map_id in HOSTILE_CAPITAL_DUNGEONS.get(faction, ())


def stranded_names(members: list, busy: set) -> list:
    """Names of members stranded on the other faction's ground (`stranded`),
    each judged by its own guild's faction, leaving out anyone in a run."""
    factions = {
        guild: faction_of([m for m in members if m.guild == guild])
        for guild in {m.guild for m in members}
    }
    return [
        m.name
        for m in members
        if m.name not in busy and stranded(m, factions.get(m.guild, ""))
    ]


# THE DOORS EACH SIDE USES. 12 guild runs entered Ragefire Chasm and none
# cleared (wow-dev, 2026-09-28), and Cave's left its members among the Horde's
# guards. Each guild goes only to its own side's five-mans for its band.
GUILD_DOORS = {
    "Alliance": frozenset(
        {
            "deadmines", "wailing", "shadowfang", "blackfathom", "stockades",
            "scarlet", "gnomeregan", "razorfen-kraul", "scarlet-library",
            "scarlet-armory", "scarlet-cathedral",
            "razorfen-downs", "uldaman", "zulfarrak", "maraudon-orange",
            "maraudon-purple", "sunken-temple", "blackrock-depths",
            "lower-blackrock-spire", "dire-maul-east-east", "dire-maul-west-north",
            "dire-maul-north", "scholomance",
        }
    ),
    "Horde": frozenset(
        {
            "ragefire", "deadmines", "wailing", "shadowfang", "blackfathom",
            "scarlet", "gnomeregan", "razorfen-kraul", "scarlet-library",
            "scarlet-armory", "scarlet-cathedral",
            "razorfen-downs", "uldaman", "zulfarrak", "maraudon-orange",
            "maraudon-purple", "sunken-temple", "blackrock-depths",
            "lower-blackrock-spire", "dire-maul-east-east", "dire-maul-west-north",
            "dire-maul-north", "scholomance",
        }
    ),
}  # fmt: skip
# WHICH FINDER WING A DOOR GETS. mod-overseer's FinderDungeonForDoor takes the
# normal, non-holiday LFGDungeons.dbc rows on the door's map: one row is the
# door's dungeon outright, and with several the row whose lfg_dungeon_template
# start is within 60 yards of the door's landing wins. Measured (wow-dev,
# 2026-10-10): the Library's landing is the Library row's start (165, 0
# yards), and the Spire has one normal row (32, Lower Blackrock Spire; the
# Upper Spire is not a five-man row). Dire Maul's East door lands 683 yards
# from the East row's start and its West North door 95 yards from the West
# row's, so those two are matched by the landing of the door into the same
# wing that the finder starts at (mod-overseer's FinderWingDoorFor).
#
# THE KEYED WINGS. The Armory and the Cathedral (the Scarlet Key), Dire Maul
# West and North (the Crescent Key) and Blackrock Depths (the Shadowforge Key)
# are on the ladder for a group that seats a member who carries the key
# (opens_for, campaignplan.DOOR_KEYS); mod-dungeon-clear opens the doors only
# for such a party. Dire Maul North's Gordok doors take keys the run itself
# finds: Fengus's Chest and Guard Mol'dar.
#
# DOORS NEITHER SIDE IS OFFERED, each for a reason read off the realm's own
# world data. None today. Stratholme is separate:
# dungeonpath.WITHHELD_DOORS (mod-overseer#582).
BLOCKED_DOORS: dict = {}
# DOORS THE DUNGEON CLEAR CANNOT FINISH (wow-overseer#782). A guild run is
# driven by mod-dungeon-clear, which needs data for any dungeon whose bosses sit
# behind a scripted event. Without it the run walks to the shut door and holds
# there until the two-hour ceiling: Blackfathom Deeps took 9 guild runs on
# wow-dev from 2026-10-08 and cleared none, five of them timing out at 1 to 4
# of 7 bosses, about 10 member-hours each. These doors stay on GUILD_DOORS (the
# finder can queue them) but no run forms for them until the module can finish
# them, and fitting_doors says so for every caller.
#
# Blackfathom Deeps is no longer held: mod-dungeon-clear 19 and 21 (the
# Blackfathom route, the four fires, surfacing for breath, followers swimming)
# rolled onto the worldserver in roll 48 on 2026-10-10.
# Gnomeregan is no longer held (#807). Its route needs no new data, read off
# the realm's own map 90 navmesh and world data on 2026-10-18:
# - The finder lands a group at the front entrance (-332, -2, -150). The
#   Workshop Door (gameobject 90858, lock 92: the Workshop Key or lockpicking
#   150) is the only way between the Train Depot side and the rest of the
#   dungeon, and no boss is on that side. The route between the four derived
#   bosses never comes within 150 yards of it.
# - The Final Chamber (142207), in front of Mekgineer Thermaplugg, is lock 86:
#   one Quick Open slot, no key, no skill, no GO_FLAG_LOCKED, and no script
#   drives it. The tank opens it with a click, as it opens the Deadmines
#   Heavy Doors on the same lock.
# - Grubbis comes only with Blastmaster Emi Shortfuse's escort, but the
#   finder's finish is Thermaplugg (instance_encounters.lastEncounterDungeon
#   14), so a run ends cleared without him.
# Razorfen Kraul is not here: its derived boss order ends at Charlga
# Razorflank, the finder's finish, with no scripted door on the way.
NO_CLEAR_DATA: dict = {}
# NO ITEM-LEVEL GATE BELOW 60, A COVERAGE GATE FOR THE TWO SEATS THAT CARRY A
# GROUP (decided in #532, 2026-10-04). The old gate held a member out when its
# worn gear averaged more than 6 item levels under its level: on wow-dev that
# held 117 of 132 members out of the dungeons that gear them, and no guild run
# formed after 10-01. Real players run Deadmines in quest whites. A damage
# dealer goes in whatever it wears; a tank or a healer needs a main-hand weapon
# and COVERED_SLOTS of the 8 body-armor slots (head, shoulders, chest, waist,
# legs, feet, wrists, hands), because a naked tank or healer wipes the group.
#
# BODY ARMOR, NOT EVERY SLOT. The first version counted 10 of 15 slots,
# including neck, rings, trinkets and back, which a level-15 player rarely
# fills: live, every one of 21 tank-fit and 30 healer-fit members wore 4 to 7
# of the 15 and none could be seated, so no run formed at all.
COVERED_SLOTS = 4


# A WARRIOR OR PALADIN TANKS BEHIND A SHIELD (the operator, on #544). A druid
# tanks in bear form and needs none. Live 2026-10-04: 7 of 35 warriors and
# paladins in the two guilds wore one, 3 more carried one in their bags.
SHIELD_TANK_CLASSES = frozenset({1, 2})


def has_kit(member: Member) -> bool:
    """Whether the member knows the spell its class tanks with (Defensive
    Stance for a warrior, Bear Form for a druid), or needs none. An unread spell
    list is not held, as unread gear is not."""
    if not raidroles.tank_kit(member.class_id) or member.has_tank_kit is None:
        return True
    return bool(member.has_tank_kit)


def tank_ready(member: Member) -> bool:
    """May this member take the tank seat: covered, knows the spell its class
    tanks with, and a warrior or paladin wears a shield. Unread gear and an
    unread spell list are not held.

    No tank in a free window means no group forms: guildrun.compositions gives
    nothing and the social layer seats nobody, so the class quest that gives
    the spell (a mandatory one, classquest.py) is what unblocks the dungeon."""
    if not has_kit(member) or not covered(member):
        return False
    if int(member.class_id) not in SHIELD_TANK_CLASSES or member.has_shield is None:
        return True
    return bool(member.has_shield)


def covered(member: Member) -> bool:
    """May this member take a tank or healer seat? Unread gear is not held."""
    if member.worn_slots is None or member.has_weapon is None:
        return True
    return bool(member.has_weapon) and int(member.worn_slots) >= COVERED_SLOTS


# A RAID RECIPE NOBODY IN THE GUILD KNOWS BREAKS A TIE (#893). Nobody in
# either guild holds Recipe: Greater Fire Protection Potion (it drops from the
# Firebrand Invokers and Pyromancers in Blackrock Spire, about 4 percent) or a
# flask recipe (Ras Frostwhisper's in Scholomance; Drakkisath's and
# Balnazzar's stand behind no door here), and the level fit alone never sent a
# group for one. From RAID_RECIPE_LEVEL up, a door that drops one is preferred
# over every door that fits about as well.
#
# ABOUT AS WELL IS RECIPE_FIT_SLACK LEVELS. No two doors share a band's
# middle, so an exact tie never happens: a group averaging 56 sits on
# Blackrock Depths' middle and 1.5 from the Spire's, and the Spire would never
# win one. Three levels takes the Spire over the Depths and the Sunken Temple
# for a group of 55 to 57, and never over a door three levels closer.
#
# BY MAP. The recipes are read by the map their creatures spawn on
# (RECIPE_DROPS_SQL), so the Upper Spire's Drakkisath counts for the Lower
# Spire's door, which shares map 229; his flask recipe is named after the
# fire potion's, which the Lower Spire does drop.
RAID_RECIPE_LEVEL = 52
RECIPE_FIT_SLACK = 3

# The drops the trades page reads (map_server._TRADE_DROPS), narrowed to the
# raid recipes: direct loot rows only, a creature placed by its lowest spawn.
RECIPE_DROPS_SQL = (
    "SELECT clt.Item AS item, it.name AS item_name, cr.map AS map_id "
    "FROM acore_world.creature_loot_template clt "
    "JOIN acore_world.item_template it ON it.entry = clt.Item "
    "JOIN acore_world.creature_template ct ON ct.lootid = clt.Entry "
    "JOIN acore_world.creature cr ON cr.guid = "
    "(SELECT MIN(guid) FROM acore_world.creature WHERE id = ct.entry) "
    "WHERE clt.Reference = 0 AND clt.Item IN ({holes})"
)
# Who in each guild knows a raid recipe's craft: its character_spell row, the
# same proof the trades page takes for "knows it".
RECIPE_KNOWN_SQL = (
    "SELECT g.name AS guild, cs.spell FROM guild g "
    "JOIN guild_member gm ON gm.guildid = g.guildid "
    "JOIN character_spell cs ON cs.guid = gm.guid "
    "WHERE g.name IN ({guilds}) AND cs.spell IN ({spells})"
)


def known_by_guild(rows) -> dict:
    """guild -> the raid recipe craft spells some member knows."""
    out: dict = {}
    for row in rows:
        guild, spell = str(row.get("guild") or ""), int(row.get("spell") or 0)
        if guild and spell:
            out.setdefault(guild, set()).add(spell)
    return out


def unknown_recipes(drop_rows, known=frozenset()) -> dict:
    """map id -> the names of the raid recipes (raidsupply.DROP_RECIPES) that
    drop inside that dungeon and whose craft no spell in `known` is, in the
    night's order. A drop on a continent is left out: no door leads there."""
    order = list(raidsupply.DROP_RECIPES)
    found: dict = {}
    for row in drop_rows:
        entry = int(row.get("item") or 0)
        map_id = row.get("map_id")
        if entry not in raidsupply.DROP_RECIPES or map_id is None:
            continue
        if int(map_id) in OPEN_WORLD_MAPS:
            continue
        if raidsupply.DROP_RECIPES[entry] in known:
            continue
        name = str(row.get("item_name") or "") or "Recipe %d" % entry
        found.setdefault(int(map_id), {})[entry] = name
    return {
        map_id: tuple(names[e] for e in sorted(names, key=order.index))
        for map_id, names in found.items()
    }


def door_recipe(door, recipes, levels) -> str:
    """The first raid recipe nobody in the guild knows that drops behind
    `door` (`recipes`, unknown_recipes for the guild), for a group whose
    average is RAID_RECIPE_LEVEL or more; "" otherwise."""
    levels = [int(x) for x in levels]
    if not recipes or not levels or sum(levels) / len(levels) < RAID_RECIPE_LEVEL:
        return ""
    names = recipes.get(door.map_id, ())
    return names[0] if names else ""


def recipe_words(name: str) -> str:
    """ "for Recipe: Greater Fire Protection Potion (nobody knows it)"."""
    return "for %s (nobody knows it)" % name


def fitting_doors(
    levels, all_doors: list, faction: str = "", members=None, recipes=None
) -> list:
    """The doors this set of levels fits, best fit first.

    `members`, when given, is the group itself: a keyed wing none of them can
    open (opens_for) is left out before the best MAX_DUNGEONS are kept, so a
    group with no Scarlet Key is offered Zul'Farrak, not the Armory.

    A door inside the other faction's capital (council._other_capital) is
    never offered: its members come out among that capital's guards. A
    faction that cannot be read (no race in the snapshot, a mixed roster)
    counts as the other one, as council does, so only the doors both sides
    use are offered.

    A door the dungeon clear cannot finish (NO_CLEAR_DATA) is never offered.

    Fits: every member at or over the finder's minimum, the average at least
    the door's floor (plus LEVEL_MARGIN), and nobody past its ceiling.
    Best fit is the door whose band's middle is nearest the average.

    `recipes`, when given, is unknown_recipes for the group's guild: from
    RAID_RECIPE_LEVEL up, a door that drops one goes first when it fits
    within RECIPE_FIT_SLACK levels of the best fit (door_recipe).
    """
    levels = [int(x) for x in levels]
    if not levels:
        return []
    low, high = min(levels), max(levels)
    mean = sum(levels) / len(levels)
    allowed = GUILD_DOORS.get(faction) or frozenset.intersection(*GUILD_DOORS.values())
    out = []
    for door in all_doors:
        if council._other_capital(door.map_id, faction):
            continue
        if door.keyword not in allowed:
            continue
        if door.keyword in NO_CLEAR_DATA:
            continue
        if low < door.finder_floor:
            continue
        if mean < door.floor + LEVEL_MARGIN:
            continue
        if high > door.ceiling:
            continue
        if members is not None and not opens_for(members, door):
            continue
        out.append(door)

    def fit(d) -> float:
        return abs((d.floor + d.ceiling) / 2.0 - mean)

    best = min((fit(d) for d in out), default=0.0)

    def wanted(d) -> bool:
        return fit(d) <= best + RECIPE_FIT_SLACK and bool(
            door_recipe(d, recipes, levels)
        )

    out.sort(key=lambda d: (not wanted(d), fit(d), d.floor, d.keyword))
    return out[:MAX_DUNGEONS]


# --- compositions ------------------------------------------------------------


@dataclass(frozen=True)
class Composition:
    """Five members in their seats: the tank leads."""

    tank: Member
    healer: Member
    dps: tuple

    @property
    def members(self) -> tuple:
        return (self.tank, self.healer) + tuple(self.dps)

    @property
    def names(self) -> tuple:
        return tuple(m.name for m in self.members)

    @property
    def key(self) -> str:
        """The shape the learning loop keys on: how well the tank and the
        healer fit their seats. Small on purpose, so a rate has runs behind
        it within a day."""
        return "%s-tank/%s-healer" % (self.tank.fit(TANK), self.healer.fit(HEALER))

    @property
    def levels(self) -> list:
        return [m.level for m in self.members]

    def describe(self) -> str:
        def one(m: Member, seat: str) -> str:
            return "%s (level %d %s%s, %s)" % (
                m.name,
                m.level,
                raidroles_class_name(m.class_id),
                (" " + m.played_tree) if m.played_tree else "",
                seat,
            )

        parts = [one(self.tank, "tank"), one(self.healer, "healer")]
        parts += [one(m, "damage") for m in self.dps]
        return "; ".join(parts)

    def command(self, keyword: str) -> str:
        """The mod-overseer row, targeted at the tank."""
        return "finder-run %s %s %s" % (
            keyword,
            self.healer.name,
            " ".join(m.name for m in self.dps),
        )


_CLASS_NAMES = {
    1: "warrior",
    2: "paladin",
    3: "hunter",
    4: "rogue",
    5: "priest",
    6: "death knight",
    7: "shaman",
    8: "mage",
    9: "warlock",
    11: "druid",
}


def raidroles_class_name(class_id: int) -> str:
    return _CLASS_NAMES.get(int(class_id), "adventurer")


def _seat_rank(member: Member, seat: str) -> int:
    fit = member.fit(seat)
    return 0 if fit == "spec" else 1 if fit == "class" else 9


def short_of_drink(member: Member) -> bool:
    """Whether a healer carries less than one stack of drink. An unread count is
    no lack.

    A healer without drink sits out its mana between pulls and the group waits
    for it, or it enters the next pull empty (#2422)."""
    return member.drinks is not None and int(member.drinks) < restsupply.STACK


def may_heal(member: Member) -> bool:
    """May this member take the healer seat of a five-man group: its spent talents
    heal, and its class is not one whose bot leaves the group to die.

    THE ONE RULE FOR EVERY ROAD TO A GROUP: the coordinator's (compositions), the
    guild chat's asks and answers, the seat lift and the stand-ins
    (guildsocial.role_of, can_take) and the family carry. A Restoration shaman's
    bot leaves nearly all its mana unspent while the tank dies, so a group it heals
    dies many times as often as any other healer's (#2422). A group without another
    healer waits for one instead of going in to die."""
    return member.plays(HEALER) and member.class_id not in NO_HEALER_CLASSES


def _dps_rank(member: Member) -> int:
    """Damage dealers first, then anyone whose tree is not a tank or healer."""
    if member.fit(TANK) == "spec" or member.fit(HEALER) == "spec":
        return 2
    return 0 if member.played_tree else 1


def compositions(window: list) -> list:
    """Up to MAX_OPTIONS ways to seat five of `window`, best first.

    The best tank by fit, the best healer by fit, and three damage dealers
    from the rest; then the same with the next tank, and with the next
    healer, so each alternative changes one seat. A shaman takes no healer
    seat (may_heal). Of two healers of one level, one
    with drink goes first (short_of_drink); the level stays ahead of it, for
    the first group's levels choose the doors. A window that cannot seat a
    tank and a healer who fit at least by class gives nothing.
    """
    tanks = sorted(
        (m for m in window if m.plays(TANK) and tank_ready(m)),
        key=lambda m: (_seat_rank(m, TANK), -m.level, m.name),
    )
    healers = sorted(
        (m for m in window if may_heal(m) and covered(m)),
        key=lambda m: (_seat_rank(m, HEALER), -m.level, short_of_drink(m), m.name),
    )
    out = []
    seen = set()

    def build(tank: Member, healer: Member):
        if tank.name == healer.name:
            return None
        rest = [
            m
            for m in window
            if m.name not in (tank.name, healer.name) and m.deals_damage()
        ]
        rest.sort(key=lambda m: (_dps_rank(m), -m.level, m.name))
        if len(rest) < 3:
            return None
        return Composition(tank, healer, tuple(rest[:3]))

    pairs = []
    for t in tanks[:2]:
        for h in healers[:2]:
            pairs.append((t, h))
    for tank, healer in pairs:
        comp = build(tank, healer)
        if comp is None or frozenset(comp.names) in seen:
            continue
        seen.add(frozenset(comp.names))
        out.append(comp)
        if len(out) >= MAX_OPTIONS:
            break
    return out


@dataclass(frozen=True)
class Pool:
    """The members one group is drawn from: one guild, one level band."""

    guild: str
    members: tuple

    @property
    def levels(self) -> list:
        return [m.level for m in self.members]


def pools(members: list, all_doors: list) -> list:
    """Windows of free members, one guild at a time, highest level first.

    A window is everyone within BAND_SPREAD levels below its top member. A
    window that can seat a group and fits a door is a pool; its members are
    then left out of the windows below it, so two pools never share a member.
    """
    out = []
    for guild in sorted({m.guild for m in members}):
        free = sorted(
            (m for m in members if m.guild == guild), key=lambda m: (-m.level, m.name)
        )
        taken: set = set()
        for top in free:
            if top.name in taken:
                continue
            window = [
                m
                for m in free
                if m.name not in taken
                and top.level - BAND_SPREAD <= m.level <= top.level
            ]
            if len(window) < 5:
                continue
            comps = compositions(window)
            if not comps:
                continue
            if not fitting_doors(
                comps[0].levels, all_doors, faction_of(window), comps[0].members
            ):
                continue
            out.append(Pool(guild=guild, members=tuple(window)))
            taken.update(m.name for m in window)
    return out


# --- the record, and the prior it gives ------------------------------------------


@dataclass(frozen=True)
class Rate:
    runs: int
    cleared: int
    deaths: int
    progress: int = 0
    seconds_inside: int = 0
    bosses_done: int = 0

    @property
    def smoothed(self) -> float:
        return (self.cleared + 1.0) / (self.runs + 2.0)

    def words(self) -> str:
        if not self.runs:
            return "no runs yet"
        words = "%d cleared of %d run%s (%.0f%%), %.1f deaths a run" % (
            self.cleared,
            self.runs,
            "" if self.runs == 1 else "s",
            100.0 * self.cleared / self.runs,
            self.deaths / float(self.runs),
        )
        if self.bosses_done:
            seconds_per_boss = self.seconds_inside // self.bosses_done
            if seconds_per_boss < 60:
                count = seconds_per_boss
                pace = "about %d second%s a boss" % (count, "" if count == 1 else "s")
            else:
                count = round(seconds_per_boss / 60)
                pace = "about %d minute%s a boss" % (count, "" if count == 1 else "s")
            words += "; %s" % pace
        return words


NO_RATE = Rate(0, 0, 0)


def _progress_run(row: dict, outcome: str) -> bool:
    return (
        outcome == "timed out" and int(row.get("bosses_done") or 0) >= PROGRESS_BOSSES
    )


def rates(rows: list, rolling: int = ROLLING) -> dict:
    """(keyword, band, composition) -> Rate over the last `rolling` ended
    runs of each. Rows are overseer_guild_run rows, newest first. A run that
    never entered (refused, not entered, lost) says nothing about the dungeon
    and is not counted. A timeout with at least PROGRESS_BOSSES counts as
    progress, while the smoothed clear rate still counts clears only."""
    counted: dict = {}
    out: dict = {}
    for row in rows:
        if str(row.get("state") or "") != ENDED:
            continue
        outcome = str(row.get("outcome") or "")
        if outcome not in WENT_IN:
            continue
        key = (
            str(row.get("keyword") or ""),
            str(row.get("band") or ""),
            str(row.get("composition") or ""),
        )
        n = counted.get(key, 0)
        if n >= rolling:
            continue
        counted[key] = n + 1
        rate = out.get(key, NO_RATE)
        bosses_done = int(row.get("bosses_done") or 0)
        out[key] = Rate(
            rate.runs + 1,
            rate.cleared + (1 if outcome == CLEARED else 0),
            rate.deaths + int(row.get("deaths") or 0),
            rate.progress + int(_progress_run(row, outcome)),
            rate.seconds_inside
            + (int(row.get("seconds_inside") or 0) if bosses_done > 0 else 0),
            rate.bosses_done + bosses_done,
        )
    return out


def door_rate(table: dict, keyword: str, band: str, composition: str = "") -> Rate:
    """The record for a door: this composition's when it has one, else every
    composition's at this band together."""
    if composition:
        exact = table.get((keyword, band, composition))
        if exact and exact.runs:
            return exact
    runs = cleared = deaths = progress = seconds_inside = bosses_done = 0
    for (k, b, _c), rate in table.items():
        if k == keyword and b == band:
            runs += rate.runs
            cleared += rate.cleared
            deaths += rate.deaths
            progress += rate.progress
            seconds_inside += rate.seconds_inside
            bosses_done += rate.bosses_done
    return Rate(runs, cleared, deaths, progress, seconds_inside, bosses_done)


# THE RECORD BY SHAPE, COUNTING THE RUNS THAT NEVER GOT IN (#583, #584). The
# social layer asks for a door before any group exists, so the only group it
# can judge is the shape the asker's guild can seat: a real tank or not, a real
# healer or not (Member.plays). `rates` drops a run the finder turned away, yet
# Ragefire at 10 to 14 ran 92 times and 72 never got in; that is the strongest
# record there is, so it is counted here. A door is closed for a shape after
# FAILING_RUNS runs in with no clear or three-boss timeout progress, or
# TURNED_AWAY_RUNS turn-aways in a row.
# Only RECORD_DAYS of runs count: the record moves only when the door is run,
# so a door closed for a shape opens again a week after its last run.
RECORD_DAYS = 7
TURNED_AWAY = ("not entered", "refused")
TURNED_AWAY_RUNS = 5


def shape_key(real_tank: bool, real_healer: bool) -> str:
    """The shape a record is kept under, in Composition.key's words."""
    return "%s-tank/%s-healer" % (
        "spec" if real_tank else "class",
        "spec" if real_healer else "class",
    )


@dataclass(frozen=True)
class ShapeRecord:
    """One (door, band, shape)'s runs: those that went in, and those the
    finder turned away (`streak` of them newest first, before any run in)."""

    went_in: int = 0
    cleared: int = 0
    deaths: int = 0
    progress: int = 0
    turned_away: int = 0
    streak: int = 0

    @property
    def rate(self) -> Rate:
        return Rate(self.went_in, self.cleared, self.deaths, self.progress)

    @property
    def failing(self) -> bool:
        return (
            self.went_in >= FAILING_RUNS and self.cleared == 0 and self.progress == 0
        ) or self.streak >= TURNED_AWAY_RUNS

    def words(self) -> str:
        text = self.rate.words()
        if self.turned_away:
            text += "; the dungeon finder turned %s away" % _n(
                self.turned_away, "group"
            )
        return text


NO_SHAPE_RECORD = ShapeRecord()


def _shape_row(row: dict, oldest) -> tuple | None:
    """(key, entered) for a run the shape record counts, or None: not ended,
    lost, or older than `oldest`. The helper suffix ("+1help") is dropped
    from the composition, since helpers do not change the shape."""
    if str(row.get("state") or "") != ENDED:
        return None
    outcome = str(row.get("outcome") or "")
    entered = outcome in WENT_IN
    if not entered and outcome not in TURNED_AWAY:
        return None
    ended_at = row.get("ended_at")
    if oldest is not None and ended_at is not None and ended_at < oldest:
        return None
    key = (
        str(row.get("keyword") or ""),
        str(row.get("band") or ""),
        str(row.get("composition") or "").split("+", 1)[0],
    )
    return key, entered


def _counted(rec: ShapeRecord, row: dict, entered: bool, streaking: bool):
    """`rec` with one more run: in (and how it went) or turned away."""
    if entered:
        outcome = str(row.get("outcome") or "")
        return replace(
            rec,
            went_in=rec.went_in + 1,
            cleared=rec.cleared + (1 if outcome == CLEARED else 0),
            deaths=rec.deaths + int(row.get("deaths") or 0),
            progress=rec.progress + int(_progress_run(row, outcome)),
        )
    return replace(
        rec, turned_away=rec.turned_away + 1, streak=rec.streak + int(streaking)
    )


def shape_records(
    rows: list, now=None, rolling: int = ROLLING, days: int = RECORD_DAYS
) -> dict:
    """(keyword, band, shape) -> ShapeRecord over the last `rolling` ended runs
    of each within `days` of `now` (every run when `now` or a row's ended_at is
    unknown). Rows are overseer_guild_run rows, newest first; a lost run says
    nothing either way and is skipped (_shape_row)."""
    counted: dict = {}
    got_in: set = set()
    out: dict = {}
    oldest = None if now is None else now - datetime.timedelta(days=days)
    for row in rows:
        seen = _shape_row(row, oldest)
        if seen is None:
            continue
        key, entered = seen
        if counted.get(key, 0) >= rolling:
            continue
        counted[key] = counted.get(key, 0) + 1
        rec = out.get(key, NO_SHAPE_RECORD)
        out[key] = _counted(rec, row, entered, key not in got_in)
        if entered:
            got_in.add(key)
    return out


# A DOOR THE GUILD KEEPS LOSING RESTS (#4457). ShapeRecord.failing needs
# FAILING_RUNS runs with no clear at all, and a door the guild has once cleared
# is not read for it (guildsocial._tiered_options), so a guild that cleared one
# run in five of a hard dungeon went straight back to it after every loss. Here
# a guild's last REST_LOSSES counted runs at a door, both costly losses, rest
# that door for that guild until REST_HOURS after the later one ended.
#
# A costly loss got inside, did not clear and cost COSTLY_DEATHS, a death for
# each seat. A cheaper loss is skipped: a run that stalls at a gate with nobody
# hurt says little, and counting those rested doors the guilds mostly clear. A
# clear ends the streak, and a run that never went in is not read at all.
#
# IT IS BOUNDED. The streak stands when the rest ends, so the door gets one try
# and a costly loss there rests it again; #604 is why it never closes for days.
# The numbers come from replaying two weeks of runs, in the ticket's pull
# request: a longer rest lost more clears than the deaths it saved were worth.
REST_LOSSES = 2
COSTLY_DEATHS = 5
REST_HOURS = 12

# A DOOR WITH A BAD REALM RECORD IS ASKED RARELY (#4863). When fewer than one
# in three of a door's last BAD_RECORD_RUNS entered guild runs on the realm in
# BAD_RECORD_DAYS were cleared AND those runs averaged BAD_RECORD_DEATHS_PER_RUN
# or more deaths per run, each guild starts it at most once in
# BAD_RECORD_CAP_HOURS hours and its members move to their next choice. No
# dungeon is named in code; the one run a day is the probe that frees the door
# once its record improves.
BAD_RECORD_DAYS = RECORD_DAYS
BAD_RECORD_RUNS = 10
BAD_RECORD_CLEAR_DENOMINATOR = 3
BAD_RECORD_DEATHS_PER_RUN = 10
BAD_RECORD_CAP_HOURS = 24


@dataclass(frozen=True)
class GuildDoor:
    """One guild's runs that went in at one door, within RECORD_DAYS."""

    rate: Rate = NO_RATE
    # Costly losses since the guild's last clear there, and when the newest
    # of them ended.
    losses: int = 0
    lost_at: datetime.datetime | None = None
    # (run id, deaths) of the last REST_LOSSES of them, oldest first.
    lost: tuple = ()
    # Realm-wide bad-record cap (#4863): when this guild's 24h cap ends, and
    # the realm-wide Rate over the last BAD_RECORD_RUNS entered runs.
    bad_record_until: datetime.datetime | None = None
    realm_rate: Rate = NO_RATE

    @property
    def loss_rest_ends(self) -> datetime.datetime | None:
        """When the per-guild costly-loss rest ends, or None."""
        if self.losses < REST_LOSSES or self.lost_at is None:
            return None
        return self.lost_at + datetime.timedelta(hours=REST_HOURS)

    @property
    def rest_ends(self) -> datetime.datetime | None:
        """When the door's rest ends, or None when it has earned none."""
        ends = [
            t for t in (self.loss_rest_ends, self.bad_record_until) if t is not None
        ]
        return max(ends) if ends else None

    def rests(self, now, *, exempt_bad_record: bool = False) -> bool:
        ends = self.loss_rest_ends if exempt_bad_record else self.rest_ends
        return ends is not None and now is not None and now < ends

    def words(self, guild: str, place: str) -> str:
        """Who rests what until when, and the runs that decided it."""
        loss_ends = self.loss_rest_ends
        if loss_ends is not None and (
            self.bad_record_until is None or loss_ends >= self.bad_record_until
        ):
            return (
                "%s rests for %s until %s UTC: runs %s were lost at %s deaths; %s"
                % (
                    place,
                    guild,
                    loss_ends.strftime("%Y-%m-%d %H:%M"),
                    " and ".join(str(run) for run, _deaths in self.lost),
                    " and ".join(str(deaths) for _run, deaths in self.lost),
                    self.rate.words(),
                )
            )
        if self.bad_record_until is not None:
            return (
                "%s rests for %s until %s UTC: realm record %s "
                "(capped to once in %dh)"
                % (
                    place,
                    guild,
                    self.bad_record_until.strftime("%Y-%m-%d %H:%M"),
                    self.realm_rate.words(),
                    BAD_RECORD_CAP_HOURS,
                )
            )
        return ""


NO_GUILD_DOOR = GuildDoor()


def _bad_record_rates(went: list) -> dict:
    """keyword -> realm Rate over its last BAD_RECORD_RUNS entered runs when
    fewer than 1 in 3 were cleared AND deaths/run >= BAD_RECORD_DEATHS_PER_RUN."""
    by_keyword: dict = {}
    for row in went:
        keyword = str(row.get("keyword") or "")
        if keyword:
            by_keyword.setdefault(keyword, []).append(row)
    out: dict = {}
    for keyword, runs in by_keyword.items():
        recent = runs[-BAD_RECORD_RUNS:]
        if len(recent) < BAD_RECORD_RUNS:
            continue
        cleared = sum(1 for r in recent if str(r.get("outcome") or "") == CLEARED)
        deaths = sum(int(r.get("deaths") or 0) for r in recent)
        if cleared * BAD_RECORD_CLEAR_DENOMINATOR < len(
            recent
        ) and deaths >= BAD_RECORD_DEATHS_PER_RUN * len(recent):
            out[keyword] = Rate(len(recent), cleared, deaths)
    return out


def _record_start(starts: dict, row: dict, fallback) -> None:
    """Record the newest start timestamp for one guild-run row."""
    guild = str(row.get("guild") or "")
    keyword = str(row.get("keyword") or "")
    started = row.get("created_at") or fallback
    if not guild or not keyword or started is None:
        return
    key = (guild, keyword)
    if key not in starts or started > starts[key]:
        starts[key] = started


def _latest_starts(went: list, active, now) -> dict:
    """(guild, keyword) -> newest start time across entered and active runs."""
    starts: dict = {}
    for row in went:
        _record_start(starts, row, row.get("ended_at"))
    for row in active or ():
        _record_start(starts, row, now)
    return starts


def guild_doors(
    rows: list, now, changed=None, days: int = RECORD_DAYS, active=()
) -> dict:
    """(guild, keyword) -> GuildDoor over the runs that went in and ended
    within `days` of `now`. Rows are overseer_guild_run rows in any order.

    `changed` is when the running dungeon module last changed (module_change),
    or None: runs that ended before it were lost to the old one, so the record
    starts again there and every door gets a fresh try. `active` holds live
    queued/inside guild runs so a second group in the same guild cannot start
    a bad-record door concurrently (#4863)."""
    oldest = now - datetime.timedelta(days=days)
    if changed is not None:
        oldest = max(oldest, changed)
    went = sorted(
        (
            r
            for r in rows
            if str(r.get("outcome") or "") in WENT_IN
            and r.get("ended_at") is not None
            and r["ended_at"] >= oldest
        ),
        key=lambda r: r["ended_at"],
    )
    out: dict = {}
    # Oldest first, by the end: a clear empties the streak behind it.
    for row in went:
        key = (str(row.get("guild") or ""), str(row.get("keyword") or ""))
        out[key] = _with_run(out.get(key, NO_GUILD_DOOR), row)
    bad_rates = _bad_record_rates(went)
    if bad_rates:
        for key, started in _latest_starts(went, active, now).items():
            realm_rate = bad_rates.get(key[1])
            if realm_rate is None:
                continue
            until = started + datetime.timedelta(hours=BAD_RECORD_CAP_HOURS)
            if until > now:
                out[key] = replace(
                    out.get(key, NO_GUILD_DOOR),
                    bad_record_until=until,
                    realm_rate=realm_rate,
                )
    return out


def _with_run(door: GuildDoor, row: dict) -> GuildDoor:
    """`door` with one later run that went in."""
    deaths = int(row.get("deaths") or 0)
    cleared = str(row.get("outcome") or "") == CLEARED
    rate = Rate(
        door.rate.runs + 1, door.rate.cleared + int(cleared), door.rate.deaths + deaths
    )
    if cleared:
        return GuildDoor(rate)
    if deaths < COSTLY_DEATHS:
        return replace(door, rate=rate)
    lost = (*door.lost, (int(row.get("id") or 0), deaths))[-REST_LOSSES:]
    return GuildDoor(rate, door.losses + 1, row["ended_at"], lost)


# The module that walks a party through a dungeon, as the worldserver's build
# report names it (overseer_build.name).
DUNGEON_MODULE = "mod-dungeon-clear"
# Where the bridge keeps the last commit it saw of it (module_change), for its
# own passes and for the site's list of resting doors.
MODULE_SEEN_KIND = "module_commit"
MODULE_SEEN_SQL = (
    "SELECT value FROM overseer_bridge_memo WHERE kind = %s AND subject = %s"
)


def module_change(seen: dict | None, commit: str, reported_at) -> tuple:
    """(when the running dungeon module last changed or None, what to keep or
    None when nothing is new).

    `seen` is what was kept last time, {"commit", "at"}; `commit` and
    `reported_at` are the worldserver's report, which it writes again at every
    start, so only another commit is a change. The first commit seen is none:
    nobody knows when it began to run."""
    if commit and (seen is None or seen["commit"] != commit):
        at = reported_at if seen is not None else None
        return at, {"commit": commit, "at": at.isoformat() if at else ""}
    at = (seen or {}).get("at")
    return (datetime.datetime.fromisoformat(at) if at else None), None


def cleared_doors(rows: list) -> set:
    """(guild, keyword) for every door a guild has cleared in `rows`
    (overseer_guild_run rows). Guilds clear dungeons in level order, so a
    door a guild has cleared ranks below one it has not (guildsocial)."""
    return {
        (str(r.get("guild") or ""), str(r.get("keyword") or ""))
        for r in rows
        if str(r.get("outcome") or "") == "cleared" and r.get("guild")
    }


def comp_rate(table: dict, composition: str, band: str) -> Rate:
    runs = cleared = deaths = progress = seconds_inside = bosses_done = 0
    for (_k, b, c), rate in table.items():
        if c == composition and b == band:
            runs += rate.runs
            cleared += rate.cleared
            deaths += rate.deaths
            progress += rate.progress
            seconds_inside += rate.seconds_inside
            bosses_done += rate.bosses_done
    return Rate(runs, cleared, deaths, progress, seconds_inside, bosses_done)


# --- the plan for one pool, and the heuristic -------------------------------------


@dataclass(frozen=True)
class Plan:
    """Everything one decision is made from."""

    pool: Pool
    options: tuple  # compositions, labelled "a", "b", "c"
    doors: tuple  # Door
    band: str
    table: dict = field(default_factory=dict)
    # map id -> raid recipes nobody in the pool's guild knows (unknown_recipes).
    recipes: dict = field(default_factory=dict)
    # place -> (preraid.Gain per pool member): what one run of each level 60
    # dungeon is worth to each seated raider (#760). Empty when unread.
    gains: dict = field(default_factory=dict)

    @property
    def labels(self) -> tuple:
        return tuple("abc"[i] for i in range(len(self.options)))

    def composition(self, label: str) -> Composition:
        return self.options[self.labels.index(label)]


def plan_for(
    pool: Pool,
    all_doors: list,
    table: dict,
    recipes: dict | None = None,
    gains: dict | None = None,
) -> Plan | None:
    """The plan for one pool. `recipes` is unknown_recipes for its guild;
    `gains` is preraid.run_gains over the pool's members (#760)."""
    comps = compositions(list(pool.members))
    if not comps:
        return None
    best = [
        door
        for door in fitting_doors(
            comps[0].levels,
            all_doors,
            faction_of(pool.members),
            comps[0].members,
            recipes,
        )
        if carries(comps[0].tank, door) and carries(comps[0].healer, door)
    ]
    if not best:
        return None
    return Plan(
        pool=pool,
        options=tuple(comps),
        doors=tuple(best),
        band=band_of(comps[0].levels),
        table=dict(table),
        recipes=dict(recipes or {}),
        gains=dict(gains or {}),
    )


# A DOOR THAT KEEPS FAILING IS RETIRED AT THAT BAND (#575). Wailing Caverns
# was 0 cleared of 48 runs over 30 days, and the heuristic kept re-picking it by
# level fit because no single composition had MIN_SAMPLES runs. A door with at
# least FAILING_RUNS runs at the band, pooled over compositions, no clear and
# no three-boss timeout progress is skipped while any other door fits.
#
# IT IS A PREFERENCE, NOT A BAN. When the failing door is the ONLY door that
# fits the band it is still chosen: the record is a rolling window that only
# moves when the door is run, so a hard ban would retire it for good, and the
# failures behind it were made by groups #575 found misseated.
FAILING_RUNS = 6


def failing_doors(plan: Plan) -> set:
    """Keywords of doors that have failed FAILING_RUNS times at this band with
    no clear or three-boss timeout progress. Callers prefer other doors over
    these; see FAILING_RUNS."""
    out = set()
    for door in plan.doors:
        rate = door_rate(plan.table, door.keyword, plan.band)
        if rate.runs >= FAILING_RUNS and rate.cleared == 0 and rate.progress == 0:
            out.add(door.keyword)
    return out


# AN UNTRIED DOOR CAN WIN (#583, #584). Every door is scored by its smoothed
# rate at the band, and a door with fewer than MIN_SAMPLES runs scores the
# untried prior (Rate.smoothed of no runs, 0.5) instead of being left out. So a
# door at 0 cleared of 10 loses to a door nobody has run, where before the
# known failure won every time (Wailing Caverns, 0 of 48). The level fit
# breaks a tie.
UNTRIED_PRIOR = NO_RATE.smoothed


def _door_score(rate: Rate) -> float:
    return rate.smoothed if rate.runs >= MIN_SAMPLES else UNTRIED_PRIOR


# PRE-RAID UPGRADES FOR THE SEATED RAIDERS (#760). From UPGRADE_FLOOR (the
# level preraid starts reading, preraid.FIRE_FLOOR) a group's door is also
# weighed by what one run drops for the five members in it: preraid.run_gains
# per member, read by the bridge for the pool. It breaks a tie between doors
# and is named in the choice's reason, so the bridge log says what a run was
# chosen for. It never overrides a record: no gain moves a door past one that
# scores better by its clear rate.
UPGRADE_FLOOR = 52
MAX_UPGRADE_NAMES = 3


def _seat_gains(plan: Plan, door: Door, composition: Composition) -> list:
    """The Gain of each member of `composition` for one run of `door`, or []
    below UPGRADE_FLOOR or when the gains are unread."""
    return _gains_for(plan.gains, door, composition)


def _gains_for(gains: dict, door: Door, composition: Composition) -> list:
    if not gains or min(composition.levels) < UPGRADE_FLOOR:
        return []
    seated = set(composition.names)
    return [g for g in gains.get(door.keyword, ()) if g.name in seated]


def upgrade_levels(plan: Plan, door: Door, composition: Composition) -> float:
    """Expected item levels one run of `door` adds across the composition."""
    return round(sum(float(g.levels) for g in _seat_gains(plan, door, composition)), 2)


def upgrade_words(plan: Plan, door: Door, composition: Composition) -> str:
    """ "upgrades for Name (best piece), ...", the members a run of `door`
    helps most; "" when none or unread."""
    return gain_words(plan.gains, door, composition)


def gain_words(gains: dict, door: Door, composition: Composition) -> str:
    """upgrade_words from gains read without a Plan: the guild social pass,
    where live guild runs form, names its seats' upgrades with it (#760)."""
    helped = sorted(
        (g for g in _gains_for(gains, door, composition) if g.upgrades and g.best),
        key=lambda g: (-g.levels, g.name),
    )
    if not helped:
        return ""
    shown = ", ".join(
        "%s (%s)" % (g.name, g.best.split(" (")[0]) for g in helped[:MAX_UPGRADE_NAMES]
    )
    more = len(helped) - MAX_UPGRADE_NAMES
    return "upgrades for %s%s" % (shown, " and %d more" % more if more > 0 else "")


def heuristic_door(plan: Plan, composition: Composition) -> tuple:
    """(keyword, why). The best score among the doors that fit (_door_score:
    the smoothed rate at this band, or the untried prior under MIN_SAMPLES
    runs), the closest level fit on a tie. A failing door (failing_doors) is
    skipped while another door fits. An untried door that drops a raid recipe
    nobody in the guild knows says so (door_recipe)."""
    failing = failing_doors(plan)
    healthy = [d for d in plan.doors if d.keyword not in failing]
    # Only failing doors fit: still go (FAILING_RUNS says why).
    doors = healthy if healthy else list(plan.doors)
    scored = []
    for door in doors:
        rate = door_rate(plan.table, door.keyword, plan.band, composition.key)
        scored.append((_door_score(rate), door, rate))
    # Stable: on a tie the earlier door, the closer level fit, stays first.
    # With the seats' pre-raid gains read (#760), a tie goes to the door that
    # drops the most for them first.
    scored.sort(key=lambda t: (-t[0], -upgrade_levels(plan, t[1], composition)))
    _score, door, rate = scored[0]
    said = upgrade_words(plan, door, composition)
    if rate.runs >= MIN_SAMPLES:
        return door.keyword, "the best record at band %s: %s%s" % (
            plan.band,
            rate.words(),
            "; " + said if said else "",
        )
    recipe = door_recipe(door, plan.recipes, composition.levels)
    if recipe:
        return door.keyword, recipe_words(recipe) + ("; " + said if said else "")
    if said:
        return door.keyword, "the most pre-raid upgrades for the seats: %s" % said
    if door.keyword != doors[0].keyword:
        return door.keyword, "untried at band %s, over records that lose" % plan.band
    return door.keyword, "the closest level fit (%s wants %d to %d)" % (
        door.place,
        door.floor,
        door.ceiling,
    )


def heuristic_composition(plan: Plan) -> tuple:
    """(label, why). The best record at this band with MIN_SAMPLES runs,
    else the first option, which seats the best-fitting tank and healer."""
    best = None
    for label, comp in zip(plan.labels, plan.options, strict=True):
        rate = comp_rate(plan.table, comp.key, plan.band)
        if rate.runs >= MIN_SAMPLES and (best is None or rate.smoothed > best[0]):
            best = (rate.smoothed, label, rate)
    first = plan.labels[0]
    first_rate = comp_rate(plan.table, plan.options[0].key, plan.band)
    if (
        best
        and best[1] != first
        and (first_rate.runs < MIN_SAMPLES or best[0] > first_rate.smoothed)
    ):
        return best[1], "the best record at band %s: %s" % (plan.band, best[2].words())
    return first, "the best-fitting tank and healer (%s)" % plan.options[0].key


# --- Jev ------------------------------------------------------------------------


def policy(kind: str, environ=None) -> jev.Policy:
    """Act by default, at a 0.6 floor.

    AN AGREEMENT BELOW THE FLOOR IS THE HEURISTIC'S (#584). #356 credited Jev
    with any agreement; #583 then found 30 Wailing Caverns runs recorded
    dungeon_by=both at confidence 0.02 to 0.64, a coin flip or worse, so a read
    of overseer_guild_run by chooser credited Jev with picks it was not sure
    of. The action is the same either way; only the record changes, and the
    `agree` column still says the two answers matched."""
    return jev.policy(
        kind,
        environ=environ,
        default_mode=jev.ACT,
        default_threshold=DEFAULT_THRESHOLD,
    )


def state_for(plan: Plan) -> dict:
    members = plan.pool.members
    return {
        "guild": plan.pool.guild,
        "level_band": plan.band,
        "pool": [
            {
                "name": m.name,
                "level": m.level,
                "class": raidroles_class_name(m.class_id),
                "talent_tree": m.played_tree or "none yet",
            }
            for m in members
        ],
        "how_runs_are_judged": (
            "cleared = the dungeon finder marks the dungeon finished; a wipe, an "
            "abandoned run, a stall or a timeout is a failure"
        ),
    }


def questions(plan: Plan) -> dict:
    """Two Choices in one request: the composition and the dungeon."""
    comp_criteria = {}
    for label, comp in zip(plan.labels, plan.options, strict=True):
        comp_criteria[label] = "%s. Shape %s; record at band %s: %s" % (
            comp.describe(),
            comp.key,
            plan.band,
            comp_rate(plan.table, comp.key, plan.band).words(),
        )
    door_criteria = {}
    for door in plan.doors:
        door_criteria[door.keyword] = (
            "%s, for levels %d to %d (the dungeon finder lets in level %d and up); "
            "record for this band: %s"
            % (
                door.place,
                door.floor,
                door.ceiling,
                door.finder_floor,
                door_rate(plan.table, door.keyword, plan.band).words(),
            )
        )
        recipe = door_recipe(door, plan.recipes, plan.options[0].levels)
        if recipe:
            door_criteria[door.keyword] += (
                "; it drops %s, a raid recipe nobody in the guild knows" % recipe
            )
    return {
        "composition": jev.choice(
            "A World of Warcraft guild is sending five of its members into a "
            "dungeon together through the dungeon finder. `pool` is who is free "
            "at this level band. Choose the group most likely to clear a dungeon "
            "without dying: a tank whose talents are for tanking and a healer "
            "whose talents are for healing matter most, and each option says how "
            "groups of its shape have done before.",
            comp_criteria,
        ),
        "dungeon": jev.choice(
            "Choose the dungeon this group should run now: one it can clear at "
            "its level, which teaches it the most. Each option gives the "
            "dungeon's level range and how groups at this band have done there. "
            "Prefer a dungeon with a good record; a low-level group in a "
            "dungeon near the top of its range dies.",
            door_criteria,
        ),
    }


# Read before the class, whose own `jev` field shadows the module inside it.
_HEURISTIC, _JEV, _BOTH = jev.HEURISTIC, jev.JEV, jev.BOTH


@dataclass(frozen=True)
class GuildJudgment:
    """One of the two decisions, shaped for overseer_jev_judgment."""

    kind: str
    subject: str
    holder: str
    heuristic: str
    heuristic_why: str
    mode: str
    status: str = ""
    item_guid: int = 0
    item_entry: int = 0
    item_name: str = ""
    facts: str = ""
    jev: str = ""
    confidence: float | None = None
    probabilities: dict | None = None
    latency_ms: int = 0
    model: str = ""
    acted: str = _HEURISTIC

    @property
    def agree(self) -> bool | None:
        return None if not self.jev else self.jev == self.heuristic

    @property
    def chosen(self) -> str:
        return self.jev if self.acted in (_JEV, _BOTH) and self.jev else self.heuristic

    @property
    def chosen_by(self) -> str:
        return self.acted if self.jev else _HEURISTIC

    def probabilities_json(self, limit: int = 1000) -> str:
        if not self.probabilities:
            return ""
        ranked = sorted(self.probabilities.items(), key=lambda kv: (-kv[1], kv[0]))
        text = json.dumps({k: round(v, 4) for k, v in ranked}, separators=(",", ":"))
        return text if len(text) <= limit else ""

    def line(self) -> str:
        answer = (
            "jev=%s conf=%.2f" % (self.jev, self.confidence or 0.0)
            if self.jev
            else "jev=-"
        )
        return "guild run: %s for %s chose %s (acted=%s); heuristic=%s %s status=%s" % (
            self.kind,
            self.subject,
            self.chosen,
            self.acted,
            self.heuristic,
            answer,
            self.status,
        )


@dataclass(frozen=True)
class Decision:
    plan: Plan
    composition: GuildJudgment
    dungeon: GuildJudgment

    @property
    def chosen(self) -> Composition:
        return self.plan.composition(self.composition.chosen)

    @property
    def door(self) -> Door:
        keyword = self.dungeon.chosen
        return next(d for d in self.plan.doors if d.keyword == keyword)

    @property
    def prior(self) -> Rate:
        return door_rate(
            self.plan.table, self.door.keyword, self.plan.band, self.chosen.key
        )


def _options_text(criteria: dict) -> str:
    text = json.dumps(criteria, separators=(",", ":"))
    return text[:1000]


async def decide(client, plan: Plan, environ=None) -> Decision:
    """Ask Jev both questions at once; each is carried out when its answer
    reaches its floor, and the heuristic's otherwise. A composition Jev
    picks that changes the level band keeps the door only if it still fits."""
    comp_rule = policy(KIND_COMPOSITION, environ)
    door_rule = policy(KIND_DUNGEON, environ)
    comp_label, comp_why = heuristic_composition(plan)
    qs = questions(plan)
    base_comp = GuildJudgment(
        kind=KIND_COMPOSITION,
        subject=plan.pool.guild[:12],
        holder=plan.options[0].tank.name,
        heuristic=comp_label,
        heuristic_why=comp_why,
        mode=comp_rule.mode,
        item_name=("band %s: %s" % (plan.band, ", ".join(plan.labels)))[:120],
        facts=_options_text(qs["composition"]["criteria"]),
    )
    door_keyword, door_why = heuristic_door(plan, plan.composition(comp_label))
    base_door = GuildJudgment(
        kind=KIND_DUNGEON,
        subject=plan.pool.guild[:12],
        holder=plan.options[0].tank.name,
        heuristic=door_keyword,
        heuristic_why=door_why,
        mode=door_rule.mode,
        item_name=(
            "band %s: %s" % (plan.band, ", ".join(d.keyword for d in plan.doors))
        )[:120],
        facts=_options_text(qs["dungeon"]["criteria"]),
    )
    if comp_rule.mode == jev.OFF and door_rule.mode == jev.OFF:
        return Decision(
            plan, replace(base_comp, status="off"), replace(base_door, status="off")
        )
    outcome = await client.ask("guild_run", state_for(plan), qs, wait=2.0)
    if outcome.answers is None:
        return Decision(
            plan,
            replace(base_comp, status=outcome.status, latency_ms=outcome.latency_ms),
            replace(base_door, status=outcome.status, latency_ms=outcome.latency_ms),
        )
    comp_answer = outcome.answers["composition"]
    door_answer = outcome.answers["dungeon"]
    comp = replace(
        base_comp,
        status=outcome.status,
        latency_ms=outcome.latency_ms,
        model=outcome.model,
        jev=comp_answer.choice,
        confidence=comp_answer.confidence,
        probabilities=comp_answer.probabilities,
        acted=comp_rule.acted(
            comp_label,
            comp_answer.choice,
            comp_answer.confidence,
            can_act=comp_answer.choice in plan.labels,
        ),
    )
    chosen = plan.composition(comp.chosen)
    fits = {
        d.keyword
        for d in fitting_doors(chosen.levels, list(plan.doors))
        if opens_for(chosen.members, d)
    }
    # Jev may not send a group to a door that keeps failing either, unless only
    # failing doors fit (FAILING_RUNS says why).
    healthy_fits = fits - failing_doors(plan)
    if healthy_fits:
        fits = healthy_fits
    if door_keyword not in fits and fits:
        # The heuristic's door, re-asked for the composition that was chosen,
        # among the doors its members can open (opens_for).
        door_keyword, door_why = heuristic_door(
            replace(
                plan, doors=tuple(d for d in plan.doors if opens_for(chosen.members, d))
            ),
            chosen,
        )
        base_door = replace(base_door, heuristic=door_keyword, heuristic_why=door_why)
    door = replace(
        base_door,
        status=outcome.status,
        latency_ms=outcome.latency_ms,
        model=outcome.model,
        jev=door_answer.choice,
        confidence=door_answer.confidence,
        probabilities=door_answer.probabilities,
        acted=door_rule.acted(
            door_keyword,
            door_answer.choice,
            door_answer.confidence,
            # An agreement with the heuristic's own door is recorded as such
            # even when no door fits (#2134): the heuristic door stands then.
            can_act=door_answer.choice in fits or door_answer.choice == door_keyword,
        ),
    )
    return Decision(plan, comp, door)


def resolve_guild(name, guilds) -> str:
    """The configured guild `name` spells, in its own capitals, or "" when it
    names none of `guilds` (limits().guilds, the guilds the planner forms for)."""
    wanted = name.strip().lower() if isinstance(name, str) else ""
    return next((g for g in guilds if wanted and g.lower() == wanted), "")


def decide_by_order(plan: Plan, keyword: str) -> Decision:
    """The planner's own composition, and the door an operator named.

    No Jev call: the person chose the door, and the composition is the
    heuristic's pick (heuristic_composition). Both judgments are recorded as
    off, the same shape decide gives when Jev is off, so a reader of the run
    sees who chose. `keyword` must be one of plan.doors."""
    label, comp_why = heuristic_composition(plan)
    holder = plan.options[0].tank.name
    subject = plan.pool.guild[:12]
    comp = GuildJudgment(
        kind=KIND_COMPOSITION,
        subject=subject,
        holder=holder,
        heuristic=label,
        heuristic_why=comp_why,
        mode=jev.OFF,
        status="off",
        item_name=("band %s: %s" % (plan.band, ", ".join(plan.labels)))[:120],
    )
    door = GuildJudgment(
        kind=KIND_DUNGEON,
        subject=subject,
        holder=holder,
        heuristic=keyword,
        heuristic_why="ordered from the operator console",
        mode=jev.OFF,
        status="off",
        item_name=("band %s: %s" % (plan.band, keyword))[:120],
    )
    return Decision(plan, comp, door)


def order_facts(cur, cooldown_minutes: int) -> dict:
    """What the run table says a new run must respect, read on `cur`: the
    members in a run (busy), the guilds with a run going (active), the
    members resting after one, those benched by a refusal, and the record
    the door rates are made from. The same reads the bridge's pass makes."""
    busy: set = set()
    active: dict = {}
    cur.execute(
        "SELECT guild, members FROM overseer_guild_run WHERE state IN (%s, %s)",
        (QUEUED, INSIDE),
    )
    for run in cur.fetchall():
        busy |= {m["name"] for m in _member_list(run["members"])}
        active[run["guild"]] = active.get(run["guild"], 0) + 1
    cur.execute(
        "SELECT members, outcome, bosses_done, seconds_inside "
        "FROM overseer_guild_run WHERE state = 'ended' "
        "AND ended_at > NOW() - INTERVAL %s MINUTE AND outcome IN ("
        + ",".join(["%s"] * len(WENT_IN))
        + ")",
        (cooldown_minutes, *WENT_IN),
    )
    resting: set = set()
    for run in cur.fetchall():
        if rests_members(run):
            resting |= {m["name"] for m in _member_list(run["members"])}
    cur.execute(
        "SELECT outcome, why, TIMESTAMPDIFF(MINUTE, ended_at, NOW()) AS age_minutes "
        "FROM overseer_guild_run WHERE state = 'ended' "
        "AND ended_at > NOW() - INTERVAL %s MINUTE",
        (QUEUE_BENCH_MINUTES,),
    )
    benched_now = benched(list(cur.fetchall())) | read_queued_seats(cur)
    cur.execute(
        "SELECT guild, keyword, band, composition, state, outcome, deaths, ended_at "
        "FROM overseer_guild_run WHERE state = 'ended' ORDER BY id DESC LIMIT 2000"
    )
    return {
        "busy": busy,
        "active": active,
        "resting": resting,
        "benched": benched_now,
        "history": list(cur.fetchall()),
    }


RUN_INSERT_SQL = (
    "INSERT INTO overseer_guild_run (guild, band, composition, keyword, tank, "
    "members, dungeon_by, dungeon_jev, dungeon_confidence, composition_by, "
    "composition_jev, composition_confidence, prior_rate, prior_runs) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)


def run_row(decision: Decision) -> tuple:
    """The parameters of RUN_INSERT_SQL for one decision."""
    comp = decision.chosen
    door = decision.door
    prior = decision.prior
    return (
        decision.plan.pool.guild[:24],
        decision.plan.band[:8],
        comp.key[:40],
        door.keyword[:32],
        comp.tank.name[:12],
        members_text(comp)[:255],
        decision.dungeon.chosen_by[:10],
        decision.dungeon.jev[:40] or None,
        decision.dungeon.confidence,
        decision.composition.chosen_by[:10],
        decision.composition.jev[:40] or None,
        decision.composition.confidence,
        prior.smoothed if prior.runs else None,
        prior.runs,
    )


def start_run(cur, decision: Decision) -> int | None:
    """The run's row and its finder command, linked, on one cursor. Returns
    the run id, or None when the guild already has a run going.

    The check is made again HERE, locking the guild's live rows, because the
    planner's read was taken earlier and the bridge forms runs on its own
    clock: a run that began in between must not be started over.
    The statements and the command are the bridge's own."""
    cur.execute(
        "SELECT id FROM overseer_guild_run WHERE guild = %s "
        "AND state IN (%s, %s) LIMIT 1 FOR UPDATE",
        (decision.plan.pool.guild[:24], QUEUED, INSIDE),
    )
    if cur.fetchone():
        return None
    cur.execute(RUN_INSERT_SQL, run_row(decision))
    run_id = int(cur.lastrowid)
    cur.execute(
        "INSERT INTO overseer_command (target_name, command, kind, source) "
        "VALUES (%s, %s, 'guild', %s)",
        (
            decision.chosen.tank.name,
            decision.chosen.command(decision.door.keyword),
            SOURCE,
        ),
    )
    command_id = int(cur.lastrowid)
    cur.execute(
        "UPDATE overseer_guild_run SET command_id = %s WHERE id = %s",
        (command_id, run_id),
    )
    return run_id


# --- the run's record -------------------------------------------------------------


def members_text(comp: Composition) -> str:
    """name:seat:class:level, comma-separated, tank first."""
    seats = ["tank", "healer", "dps", "dps", "dps"]
    return ",".join(
        "%s:%s:%s:%d" % (m.name, seat, raidroles_class_name(m.class_id), m.level)
        for m, seat in zip(comp.members, seats, strict=True)
    )


def _num(result: dict, key: str) -> int:
    try:
        return int(result.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _result_of(row: dict) -> dict:
    try:
        result = json.loads(row.get("result") or "{}")
    except (TypeError, ValueError):
        return {}
    return result if isinstance(result, dict) else {}


def _levels_gained(members) -> int:
    levels = 0
    for m in members if isinstance(members, list) else []:
        if not isinstance(m, dict):
            continue
        start, end = _num(m, "level_start"), _num(m, "level_end")
        if start and end:
            levels += max(0, end - start)
    return levels


def _progress(result: dict) -> dict:
    return {
        key: _num(result, key)
        for key in ("deaths", "seconds_inside", "bosses_done", "bosses_total")
    }


def blackfathom_room(position: dict, bosses: list) -> str:
    """The last known position, labelled by its closest encounter spawn."""
    x, y, z = (float(position["pos_" + axis]) for axis in "xyz")
    location = "x %.0f, y %.0f, z %.0f" % (x, y, z)
    if not bosses:
        return "map 48 (%s)" % location
    boss = min(
        bosses,
        key=lambda b: (
            (x - float(b["x"])) ** 2
            + (y - float(b["y"])) ** 2
            + (z - float(b["z"])) ** 2
        ),
    )
    return "near %s (%s)" % (boss["name"], location)


# A Blackfathom run that went this long without a boss falling stopped moving
# (#1012: runs 1527 and 1531 sat 56 and 83 minutes on the underwater stretch
# from Ghamoo-ra to Lady Sarevess); a shorter gap was still progressing when
# the limit came (runs 1512 and 1514, 16 and 4 minutes after a kill).
BLACKFATHOM_STALL_MINUTES = 30


def _blackfathom_stop(row: dict, result: dict, why: str) -> str:
    """Why a timed-out Blackfathom run stopped: stalled, or cut off mid-progress."""
    done, total = _num(result, "bosses_done"), _num(result, "bosses_total")
    if row.get("seconds_since_boss") is None or not done:
        return why or "the run ran out of time"
    minutes = round(_num(row, "seconds_since_boss") / 60)
    cause = "stalled" if minutes >= BLACKFATHOM_STALL_MINUTES else "still progressing"
    return (
        "%s: the 2-hour limit ended the run at %d of %d bosses, %d minutes after the last boss"
        % (
            cause,
            done,
            total,
            minutes,
        )
    )


def _ended(row: dict, result: dict) -> dict:
    outcome = str(result.get("outcome") or "")
    notable = result.get("loot_notable") or []
    ilvl_start, ilvl_end = _num(result, "ilvl_start"), _num(result, "ilvl_end")
    why = str(result.get("why") or row.get("detail") or "")
    room = str(row.get("last_room") or "")
    if outcome == "timed out" and row.get("keyword") == "blackfathom" and room:
        why = "Last room: %s; %s" % (room, _blackfathom_stop(row, result, why))
    out = {
        "state": ENDED,
        "outcome": outcome if outcome in OUTCOMES else "lost",
        "why": why[:255],
        "loot_items": _num(result, "loot_items"),
        "loot_notable": ",".join(str(x) for x in notable if str(x).isdigit())[:200],
        "ilvl_gained": (ilvl_end - ilvl_start) if (ilvl_start and ilvl_end) else 0,
        "levels_gained": _levels_gained(result.get("members")),
    }
    out.update(_progress(result))
    return out


def outcome_from_row(row: dict) -> dict | None:
    """What an overseer_command row says about its run, or None while it is
    still queued. Keys are overseer_guild_run's columns. An ended row whose
    result names no known outcome (a sweep, a restart) is lost."""
    status = str(row.get("status") or "")
    result = _result_of(row)
    if status == "verifying":
        if str(result.get("phase") or "") != "inside":
            return None
        return _count_kept(row, dict(_progress(result), state=INSIDE))
    if status not in ("applied", "error", "delivered", "unchanged"):
        return None
    return _count_kept(row, _ended(row, result))


def _count_kept(row: dict, seen: dict) -> dict:
    """A boss once down stays down. The module reads bosses_done off the tank's
    instance bind on each poll, and that reads nothing while the tank stands
    outside the dungeon, so a run's last word can be a lower count than it
    reached. `row` carries what the run's row already holds."""
    seen["bosses_done"] = max(_num(row, "bosses_done"), _num(seen, "bosses_done"))
    return seen


def lost_verdict(row: dict, seen: dict | None) -> dict | None:
    """The `lost` ending for a run nothing has ended, or None to leave it.

    `row` carries the read's `stale` (created before LOST_AFTER_MINUTES) and
    `stuck` (created before INSIDE_LOST_MINUTES) flags, and `seen` is
    `outcome_from_row`'s answer. A row with no answer is lost once stale; a
    row that answers "inside" is lost once stuck. An ended answer stands."""
    if seen is None and row.get("stale"):
        minutes = LOST_AFTER_MINUTES
        why = "no outcome from the worldserver within %d minutes" % minutes
    elif seen is not None and seen.get("state") == INSIDE and row.get("stuck"):
        why = "still inside %d minutes after it was formed" % INSIDE_LOST_MINUTES
    else:
        return None
    return {
        "state": ENDED,
        "outcome": "lost",
        "why": why,
        "bosses_done": row.get("bosses_done", 0),
        "bosses_total": row.get("bosses_total", 0),
    }


# --- the Guild tab ---------------------------------------------------------------


def _member_list(text: str) -> list:
    out = []
    for part in str(text or "").split(","):
        bits = part.split(":")
        if len(bits) != 4:
            continue
        name, seat, cls, level = bits
        try:
            out.append({"name": name, "seat": seat, "class": cls, "level": int(level)})
        except ValueError:
            continue
    return out


def _n(count: int, word: str) -> str:
    """ "1 death", "3 deaths": the count with its noun agreeing."""
    return "%d %s%s" % (count, word, "" if count == 1 else "s")


def _choice_line(label: str, by: str, answer: str, confidence) -> str:
    """Who chose the dungeon or the group, in words (#567).

    A group answer is an option letter ("a"), so it is said as "lineup a";
    a dungeon answer is a portal keyword and is said as its place. "The
    prior" is the usual rule, the heuristic Jev is measured against.
    """
    if not by:
        return "%s: not recorded" % label
    if answer and confidence is not None:
        said = _place(answer) if label == "dungeon" else "lineup %s" % answer
        sure = round(100 * float(confidence))
        if by == _HEURISTIC:
            return (
                "%s: the usual rule chose; Jev suggested %s but was only %d%% sure"
                % (label, said, sure)
            )
        return "%s: Jev chose %s, %d%% sure" % (label, said, sure)
    return "%s: no answer from Jev, so the usual rule chose" % label


def _minutes(seconds) -> str:
    return "%d min" % round(int(seconds or 0) / 60.0)


# A run formed from a guild-chat ask (guildsocial) records who chose instead
# of a Jev judgment: the proposer chose the dungeon, the yeses the group.
ASKED, ANSWERED = "ask", "answers"
# A run formed for the raid seats below 60 (seatlift) records this for both.
LIFTED = "seatlift"


def _asked_lines(view: dict) -> list:
    who = view.get("proposer")
    asked = (
        "dungeon: %s asked for it in guild chat" % who
        if who
        else "dungeon: asked for in guild chat; this run's row does not name who asked"
    )
    return [
        asked,
        "group: the guildmates who answered yes; %s"
        % composition_words(view["composition"]),
    ]


# How well a seat's member fits it (Member.fit), as Composition.key spells it.
_FIT_WORDS = {"spec": "by spec", "class": "by class (not spec)"}


def _seat_fit(word: str, seat: str) -> tuple:
    fit, _, named = word.partition("-")
    return (named or seat), _FIT_WORDS.get(fit, "fit not recorded (%s)" % fit)


def composition_words(key: str) -> str:
    """Composition.key, plus guildsocial's helper and pug counts, in words.

    "spec-tank/spec-healer+1help" -> "seats: a tank and a healer chosen by
    spec, plus 1 helper above the dungeon's levels". The key is what the
    learning loop groups runs by; a reader needs the seats it describes.
    """
    key = str(key or "").strip()
    if not key:
        return "seats: not recorded on this run"
    shape, *extras = key.split("+")
    tank, _, healer = shape.partition("/")
    tank_seat, tank_fit = _seat_fit(tank, "tank")
    healer_seat, healer_fit = _seat_fit(healer, "healer")
    if tank_fit == healer_fit:
        said = "a %s and a %s chosen %s" % (tank_seat, healer_seat, tank_fit)
    else:
        said = "a %s chosen %s and a %s chosen %s" % (
            tank_seat,
            tank_fit,
            healer_seat,
            healer_fit,
        )
    if extras:
        said += ", plus " + " and ".join(_extra_words(e) for e in extras)
    return "seats: " + said


def _extra_words(extra: str) -> str:
    """ "1help" -> "1 helper above the dungeon's levels", "2pug" -> "2
    pick-up players from outside the guild"."""
    # The count leads ("2pug"); a digit later in a kind word is part of it.
    digits = extra[: len(extra) - len(extra.lstrip("0123456789"))]
    kind = extra[len(digits) :]
    n = int(digits or 0)
    if kind == "help":
        return "%s above the dungeon's levels" % (_n(n, "helper") if n else "no helper")
    if kind == "pug":
        said = (
            "%d pick-up player%s" % (n, "" if n == 1 else "s")
            if n
            else "no pick-up player"
        )
        return said + " from outside the guild"
    return "%s (%s)" % (extra, "a seat kind this page does not know")


def _prior_cleared(view: dict) -> int:
    """The clears behind the stored rate, which is Rate.smoothed and so never
    0%: (cleared + 1) / (runs + 2)."""
    runs = view["prior_runs"]
    return max(0, round((view["prior"] or 0.0) * (runs + 2) - 1))


def _run_lines(view: dict) -> list:
    if view["dungeon"]["by"] == ASKED:
        return _asked_lines(view) + _prior_lines(view) + _outcome_lines(view)
    if view["dungeon"]["by"] == LIFTED:
        return [
            "dungeon: the most experience for its raid seats below level %d"
            % SEAT_LEVEL_TARGET,
            "group: %s" % composition_words(view["composition"]),
            *_prior_lines(view),
            *_outcome_lines(view),
        ]
    lines = [
        _choice_line(
            "dungeon",
            view["dungeon"]["by"],
            view["dungeon"]["jev"],
            view["dungeon"]["confidence"],
        ),
        _choice_line(
            "group",
            view["choice"]["by"],
            view["choice"]["jev"],
            view["choice"]["confidence"],
        )
        + "; %s" % composition_words(view["composition"]),
    ]
    return lines + _prior_lines(view) + _outcome_lines(view)


def _prior_lines(view: dict) -> list:
    """The door's record the run was chosen on, when the row holds one."""
    if not view["prior_runs"]:
        return []
    return [
        "record before this run: %d cleared of %s"
        % (_prior_cleared(view), _n(view["prior_runs"], "run"))
    ]


def _outcome_lines(view: dict) -> list:
    lines = []
    bosses = (
        "%d of %d bosses" % (view["bosses_done"], view["bosses_total"])
        if view["bosses_total"]
        else ""
    )
    if view["state"] == ENDED:
        parts = [
            _n(view["deaths"], "death"),
            _minutes(view["seconds_inside"]) + " inside",
        ]
        if bosses:
            parts.append(bosses)
        parts.append(_n(view["loot_items"], "item") + " looted")
        if view["levels_gained"]:
            parts.append(_n(view["levels_gained"], "level") + " gained")
        if view["ilvl_gained"]:
            parts.append("%d item levels gained" % view["ilvl_gained"])
        lines.append(", ".join(parts))
        if view["why"]:
            lines.append(view["why"])
    elif view["state"] == INSIDE:
        parts = [
            _minutes(view["seconds_inside"]) + " inside",
            _n(view["deaths"], "death"),
        ]
        if bosses:
            parts.append(bosses)
        lines.append(", ".join(parts))
    else:
        lines.append("queued in the dungeon finder")
    return lines


def _confidence(value):
    return None if value is None else round(float(value), 2)


def _judged(row: dict, prefix: str) -> dict:
    return {
        "by": row.get(prefix + "_by") or "",
        "jev": row.get(prefix + "_jev") or "",
        "confidence": _confidence(row.get(prefix + "_confidence")),
    }


_TEXT = ("guild", "band", "composition", "keyword", "state", "outcome", "why")
_COUNTS = (
    "prior_runs",
    "deaths",
    "seconds_inside",
    "bosses_done",
    "bosses_total",
    "loot_items",
    "ilvl_gained",
    "levels_gained",
)


def run_state(row: dict) -> str:
    """Where a run is, as one word: "queued" or "inside" while it is out,
    else how it came back (OUTCOMES). An ended row with no known outcome is
    lost, as outcome_from_row says. The app reads this field and no other."""
    state = str(row.get("state") or "")
    if state in (QUEUED, INSIDE):
        return state
    outcome = str(row.get("outcome") or "")
    return outcome if outcome in OUTCOMES else "lost"


def run_view(row: dict) -> dict:
    """One overseer_guild_run row as the site shows a run. `run_state` is the
    pinned state; `state`, `outcome` and `status` stay for older readers."""
    view = {key: row.get(key) or "" for key in _TEXT}
    view.update({key: _num(row, key) for key in _COUNTS})
    view.update(
        {
            "id": row.get("id"),
            "proposer": str(row.get("proposer") or ""),
            "place": _place(view["keyword"]),
            "members": _member_list(row.get("members")),
            "dungeon": _judged(row, "dungeon"),
            "choice": _judged(row, "composition"),
            "prior": _confidence(row.get("prior_rate")),
            "created_at": str(row.get("created_at") or ""),
            "ended_at": str(row.get("ended_at") or ""),
        }
    )
    ended_run = view["state"] == ENDED
    view["title"] = "%s - %s" % (view["guild"], view["place"])
    view["band_line"] = band_words(view["band"])
    view["composition_line"] = composition_words(view["composition"])
    view["status"] = view["outcome"] if ended_run else view["state"]
    view["tone"] = (
        "good" if view["outcome"] == CLEARED else ("bad" if ended_run else "")
    )
    view["lines"] = _run_lines(view)
    view["run_state"] = run_state(row)
    return view


def band_words(band: str) -> str:
    """ "20-24" -> "levels 20 to 24": the level band the run was formed for."""
    low, _, high = str(band or "").partition("-")
    if low.isdigit() and high.isdigit():
        return "levels %s to %s" % (low, high)
    return "level band %s" % band if band else "level band not recorded"


def _place(keyword: str) -> str:
    try:
        return council.keyword_place(keyword)
    except Exception:  # an unknown keyword is shown as itself
        return keyword


def page(rows: list) -> dict:
    """The Guild tab's payload from overseer_guild_run rows, newest first."""
    active = [
        run_view(r) for r in rows if str(r.get("state") or "") in (QUEUED, INSIDE)
    ]
    recent = [run_view(r) for r in rows if str(r.get("state") or "") == ENDED][:30]
    table = rates(rows)
    records = [
        {
            "keyword": k,
            "place": _place(k),
            "band": b,
            "composition": c,
            "runs": r.runs,
            "cleared": r.cleared,
            "rate": round(r.smoothed, 2),
            "words": r.words(),
            "line": "%s, %s, %s: %s"
            % (_place(k), band_words(b), composition_words(c), r.words()),
        }
        for (k, b, c), r in sorted(
            table.items(), key=lambda kv: (kv[0][1], kv[0][0], kv[0][2])
        )
    ]
    head = "%s out, %d back" % (_n(len(active), "group"), len(recent))
    return {
        "head": head,
        "active": active,
        "recent": recent,
        "records": records,
        "empty_active": "No guild group is out.",
        "empty_recent": "No guild group has come back yet.",
        "empty_records": "Nothing learned yet: no run has an outcome.",
    }


# --- the site's reads --------------------------------------------------------------
#
# Every read the site makes of overseer_guild_run is here: one column list, the
# run view above and its story. The bridge never calls these. `reader` is the
# site's realm reader (realmread, #731): _rows is the only function that
# touches it, and its rows() is the guard for a world without the table (1146)
# or a column (1054); any other fault still raises.

_log = logging.getLogger("wow-map")
_HERE = os.path.dirname(os.path.abspath(__file__))

# The columns of a whole run: what run_view shapes, plus the two times as Unix
# seconds off the database's own clock for the reads that count by time.
_RUN_SQL = (
    "SELECT id, guild, band, composition, keyword, tank, members, dungeon_by, "
    "dungeon_jev, dungeon_confidence, composition_by, composition_jev, "
    "composition_confidence, prior_rate, prior_runs, state, outcome, why, deaths, "
    "seconds_inside, bosses_done, bosses_total, loot_items, loot_notable, "
    "ilvl_gained, levels_gained, created_at, ended_at, proposer, "
    "UNIX_TIMESTAMP(created_at) AS created_unix, UNIX_TIMESTAMP(ended_at) AS ended_unix "
    "FROM overseer_guild_run WHERE {where} ORDER BY id DESC LIMIT %s"
)
# Who asked for a run in guild chat (`proposer`, which the bridge adds). A
# world whose table predates the column reads the rest, and an asked run's
# first line says its row does not name the asker.
_RUN_SQL_THIN = _RUN_SQL.replace(" proposer,", "")


def _holes(n: int) -> str:
    return ", ".join(["%s"] * n)


def _rows(reader, sql: str, params: tuple, what: str, thin: str = "") -> list:
    """`sql`'s rows; on a degraded schema `thin`'s, then none. Any other
    fault is raised, so it reaches the handler's 503 instead of reading as
    no runs."""
    return [dict(r) for r in reader.rows(sql, params, fallback=thin, what=what)]


def _runs(reader, where: str, params: tuple, n: int) -> list:
    sql = _RUN_SQL.format(where=where)  # noqa: S608 - placeholders only
    thin = _RUN_SQL_THIN.format(where=where)  # noqa: S608 - placeholders only
    return _rows(reader, sql, params + (n,), "overseer_guild_run", thin)


def active_runs(reader) -> list:
    """Active runs (queued or inside) shaped with run_view, newest first.

    Used by /api/live so it reads only in-flight runs instead of scanning
    hundreds of ended runs through recent() + page()."""
    rows = _runs(reader, "state IN ('queued', 'inside')", (), 200)
    return [run_view(r) for r in rows]


def active_names(reader) -> set:
    """Everyone in a run that is queued or inside, for the roster's reading of
    a member the bridge records no step for (nowstatus.idle_reading)."""
    rows = _runs(reader, "state IN (%s)" % ", ".join(["'queued'", "'inside'"]), (), 200)
    return {m["name"] for r in rows for m in _member_list(r.get("members"))}


def inside_runs(reader) -> dict:
    """name -> the id of the run it is inside now (state 'inside', not queued),
    the newest run when a name is in two. The stuck reader names a party's
    deaths after the run they happen in."""
    out: dict = {}
    for r in _runs(reader, "state = 'inside'", (), 200):
        if not r.get("id"):
            continue
        for m in _member_list(r.get("members")):
            out.setdefault(m["name"], int(r["id"]))
    return out


def recent(reader, guild: str | None = None, n: int = 30) -> list:
    """The newest `n` runs in any state, of one guild or of every guild, as
    rows newest first (page folds them; run_view shapes one)."""
    if guild is None:
        return _runs(reader, "1 = 1", (), n)
    return _runs(reader, "guild = %s", (guild,), n)


def by_ids(reader, ids) -> list:
    """The runs with these ids, as rows newest first; none for no ids."""
    ids = list(ids)
    if not ids:
        return []
    return _runs(reader, "id IN (%s)" % _holes(len(ids)), tuple(ids), len(ids))


def by_id(reader, run_id: int) -> dict | None:
    """One run as the site shows it (run_view), with its story once it has
    ended; None when the table holds no such run."""
    rows = by_ids(reader, [run_id])
    if not rows:
        return None
    view = run_view(rows[0])
    if view["state"] == ENDED:
        with_stories(reader, [view])
    return view


def came_back(reader, guilds: list, days: int, n: int) -> list:
    """The guilds' runs that went in (WENT_IN) and ended in the last `days`
    days by the database's clock, as rows newest first."""
    if not guilds:
        return []
    where = (
        "guild IN (%s) AND ended_at >= NOW() - INTERVAL %%s DAY AND outcome IN (%s)"
        % (
            _holes(len(guilds)),
            _holes(len(WENT_IN)),
        )
    )
    return _runs(reader, where, (*guilds, days, *WENT_IN), n)


# Every guild's runs that went in over the last N days, by door and outcome,
# for `door_record`. {holes} takes WENT_IN.
DOOR_RECORD_SQL = (
    "SELECT keyword, outcome, COUNT(*) AS n FROM overseer_guild_run "
    "WHERE ended_at >= NOW() - INTERVAL %s DAY AND outcome IN ({holes}) "
    "GROUP BY keyword, outcome"
)


def door_record(rows) -> dict:
    """Run keyword -> (cleared, went in), from DOOR_RECORD_SQL rows. An
    alternate door counts toward its wing (campaignplan.Facts.door_record)."""
    out: dict = {}
    for row in rows or ():
        keyword = campaignplan.wing_of(str(row.get("keyword") or ""))
        if not keyword:
            continue
        count = int(row.get("n") or 0)
        cleared, went = out.get(keyword, (0, 0))
        hit = str(row.get("outcome") or "") == CLEARED
        out[keyword] = (cleared + (count if hit else 0), went + count)
    return out


# What guild_doors reads, with the database's own clock on each row. {holes}
# takes WENT_IN.
GUILD_DOORS_SQL = (
    "SELECT id, guild, keyword, outcome, deaths, created_at, ended_at, NOW() AS now "
    "FROM overseer_guild_run "
    "WHERE ended_at >= NOW() - INTERVAL %s DAY AND outcome IN ({holes})"
)


def resting_doors(reader) -> list:
    """The doors resting now (GuildDoor.rests), the rest that ends last first,
    judged as the bridge's asks judge them. A resting door is still asked for
    when nobody free near the asker's level needs another
    (guildsocial._rests), so one here can still see a run."""
    rows = _rows(
        reader,
        GUILD_DOORS_SQL.format(holes=_holes(len(WENT_IN))),  # noqa: S608 - placeholders only
        (RECORD_DAYS, *WENT_IN),
        "overseer_guild_run",
    )
    if not rows:
        return []
    now = rows[0]["now"]
    kept = _rows(
        reader,
        MODULE_SEEN_SQL,
        (MODULE_SEEN_KIND, DUNGEON_MODULE),
        "overseer_bridge_memo",
    )
    seen = json.loads(kept[0]["value"]) if kept else None
    changed, _keep = module_change(seen, "", None)
    resting = [
        (guild, keyword, door)
        for (guild, keyword), door in guild_doors(rows, now, changed).items()
        if door.rests(now)
    ]
    resting.sort(key=lambda r: (-r[2].rest_ends.timestamp(), r[0], r[1]))
    return [
        {
            "guild": guild,
            "keyword": keyword,
            "place": _place(keyword),
            "until": door.rest_ends.isoformat(sep=" ", timespec="seconds"),
            "lost_runs": [run for run, _deaths in door.lost],
            "runs": door.rate.runs,
            "cleared": door.rate.cleared,
            "deaths": door.rate.deaths,
            "line": door.words(guild, _place(keyword)),
        }
        for guild, keyword, door in resting
    ]


def ended_since(reader, guilds: list, days: int, n: int) -> list:
    """The guilds' runs that ended, whatever their outcome (a refusal at the
    door included), formed in the last `days` days, as rows newest first.
    The announcer's achievements read these (apiv2/achievements.py)."""
    if not guilds:
        return []
    where = (
        "guild IN (%s) AND state = 'ended' AND created_at >= NOW() - INTERVAL %%s DAY"
        % (_holes(len(guilds)),)
    )
    return _runs(reader, where, (*guilds, days), n)


def formed_since(reader, guilds: list, days: int, n: int) -> list:
    """The guilds' runs formed in the last `days` days, in any state, as rows
    newest first. The goal endpoint reads these (apiv2/goal.py)."""
    if not guilds:
        return []
    where = "guild IN (%s) AND created_at >= NOW() - INTERVAL %%s DAY" % (
        _holes(len(guilds)),
    )
    return _runs(reader, where, (*guilds, days), n)


def keyword_runs(reader, guild: str, keyword: str, n: int) -> list:
    """One guild's runs at one door, in any state, as rows newest first. The
    Ragnaros road reads the Molten Core ones (apiv2/ragnaros.py)."""
    return _runs(reader, "guild = %s AND keyword = %s", (guild, keyword), n)


def matching(reader, keywords: list, members_like: str, n: int) -> list:
    """Runs at one of `keywords`, or with a member whose lowered seat list
    matches the LIKE pattern `members_like`, as rows newest first."""
    where = "LOWER(members) LIKE %s"
    if keywords:
        where = "keyword IN (%s) OR %s" % (_holes(len(keywords)), where)
    return _runs(reader, where, (*keywords, members_like), n)


# WHY A RUN WENT THE WAY IT DID (runstory). The deaths of the runs' members
# inside those runs' own windows, and which creatures are bosses. A world
# without overseer_death reads no deaths, and each story then says only what
# the run's own counts say. `{holes}` and `{spans}` are sized by
# runstory.death_scope; every value is bound.
_DEATHS_SQL = (
    "SELECT character_name, level, map, zone, killer_name, killer_type, killer_entry, "
    "created_at FROM overseer_death WHERE character_name IN ({holes}) AND ({spans}) "
    "ORDER BY id DESC LIMIT %s"
)
_DEATHS_SPAN = "created_at BETWEEN %s AND %s"
DEATHS_LIMIT = 3000
# The bosses, by creature entry: what tells a boss's kill from a trash pull.
BOSSES_SQL = (
    "SELECT DISTINCT creditEntry FROM acore_world.instance_encounters "
    "WHERE creditType = 0"
)
# map id -> its bosses' level, read once per process: the world's bosses do
# not change under a running site. An empty read is not kept, so it is tried
# again.
_BOSSES: set = set()
_BOSS_LEVELS: dict = {}
_ZONES: dict = {}


def _bosses(reader) -> frozenset:
    """Boss creature entries from instance_encounters, read once per process.

    An empty read is not kept, matching _boss_levels below."""
    if _BOSSES:
        return frozenset(_BOSSES)
    rows = _rows(reader, BOSSES_SQL, (), "instance_encounters")
    found = frozenset(int(r["creditEntry"]) for r in rows if r.get("creditEntry"))
    if found:
        _BOSSES.update(found)
    return found


def _boss_levels(reader) -> dict:
    """map id -> its bosses' level (BOSS_LEVELS_SQL), the level a story holds
    each seat to; {} unread, and then no seat is called low."""
    if _BOSS_LEVELS:
        return _BOSS_LEVELS
    rows = _rows(reader, BOSS_LEVELS_SQL, (), "instance_encounters")
    found = {
        int(r["map_id"]): int(r["level"])
        for r in rows
        if r.get("map_id") is not None and r.get("level") is not None
    }
    if found:
        _BOSS_LEVELS.update(found)
        _log.info(
            "run stories: a seat is told against the bosses' level of %d dungeon "
            "map(s) (the Deadmines' %s); one healer is never a cause",
            len(found),
            found.get(36, "unread"),
        )
    return found


def _zone_names() -> dict:
    """area id -> zone name, from the client zone table the map draws with."""
    if not _ZONES:
        # Here, not at the top: these are the site's modules, not the bridge's.
        import recap
        from transform import Geometry

        _ZONES.update(recap.zone_names(Geometry.load(_HERE).continents))
    return _ZONES


def with_stories(reader, runs: list) -> list:
    """Add runstory's story, cause and causes to each run (a run_view, or a
    row), from one read of the members' deaths. A run still out gets an empty
    story. Returns `runs`."""
    if not runs:
        return runs
    # Here, not at the top: runstory imports this module.
    import runstory

    names, spans = runstory.death_scope(runs)
    deaths = []
    if names and spans:
        sql = _DEATHS_SQL.format(  # noqa: S608 - placeholders only
            holes=_holes(len(names)), spans=" OR ".join([_DEATHS_SPAN] * len(spans))
        )
        params = tuple(names) + tuple(t for span in spans for t in span)
        deaths = _rows(reader, sql, params + (DEATHS_LIMIT,), "overseer_death")
    return runstory.tell_guild_runs(
        runs, deaths, _bosses(reader), _zone_names(), _boss_levels(reader)
    )
