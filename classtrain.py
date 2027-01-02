"""A guild member's class spells, bought at its class trainer with its own gold.

WHY THIS EXISTS. Measured on the dev realm on 2026-10-10 at about 12:50 ET:
134 of the 142 members of the two family guilds had class spells waiting at a
trainer, 1,569 in all and a median of ten each. A level 25 mage in Cave
waited on 25 of them (6 gold 1 silver), and the members who could afford
some of theirs had not bought them either. A guild member off the roster is a
random playerbot running the `new rpg` strategy, which never visits a trainer,
and no guild pass walked one to its class trainer: the module's
`walk-to-trainer` row bought trades (`skill:`) and talent resets
(`talents:`) only.

WHAT A PLAYER DOES. Rides to its class trainer when it has the gold and buys
what the trainer teaches it, the cheapest and lowest first. So a member that
can pay for at least one waiting spell is walked there by the module's
`walk-to-trainer class` row (quadseven/mod-overseer, the sibling of this
change), and on arrival the module buys each spell through the core's own
Trainer::TeachSpell, which takes the money and checks every requirement.
Nothing is taught for free and nothing here can teach.

TRAINING COMES FIRST (the operator, 2026-10-10: "Members keep gold for
training first, guild funds the rest"). `due` is also what the guild dues
leave in a member's purse (guildwork.dues_for's `reserve`) and what the guild
fund tops a short member up to (guildfund.py).

THE RULE IS THE PROFILE'S. Which spells count is `spell_state`, the same rule
the Standing card shows (apiv2/training.py reads it from here). The card lists
every spell a class trainer in the world would teach; the pass leaves out those
no trainer the member can reach teaches (`reachable`).

A TRAINER IT CAN REACH (#4463). In the week to 2026-12-22 seven level 60 mages
took 190 of the 410 crossings that landed, back and forth between the two
classic continents, for spells taught on map 530 alone: the teleport to
Shattrath, and the portals to the Exodar and Silvermoon City. Each continent has
a mage trainer, and none there teaches those. A spell counts as waiting only while a trainer
of the member's side teaches it on the classic continents, on the land the
member stands on or on the one its hearthstone is bound on, and a crossing goes
only to a map where one teaches a spell the member can buy on arrival.

PURE MODULE: rows in, a plan and sentences out. No MySQL and no clock.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

import classcasts
import classic
import classquest
import dungeonplan
import guildjobs
import guildlevel
import guildroute
import places
import racespells
import situation
import taughtspells
from townerrand import TOWN_SERVICE_YARDS

LOG_PREFIX = "guild training:"
# The command log's source for a class trainer walk: `guildtrain:<member>`.
SOURCE = "guildtrain"
# The module's row, kind='cast' like every trainer walk.
VERB = "walk-to-trainer class"
KIND = "cast"

# How many members of one guild start a walk in one pass, so a guild of
# seventy is spread over a few passes rather than walked at once.
WALKS_PER_GUILD = 3
# A member walked in the last this many minutes is not walked again, whatever
# the walk answered: a trainer that taught what the purse covered has nothing
# more to sell it until it earns more or levels.
COOLDOWN_MINUTES = 180
# A death knight on the start map is walked for the module's gryphon click, not
# for a purchase, so the three-hour wait for a purse to refill does not apply:
# one still on that map this long after its last walk is walked again. A knight
# with no hearthstone has no other way off that map, so a three-hour gap leaves
# it exposed to the creatures there for hours.
KNIGHT_COOLDOWN_MINUTES = 20
# A walk the module turned away for a passing reason (the member was held by
# another verb, in combat, dead or on a flight path, or entered combat on the
# way) bought nothing and learned nothing about the purse, so the three-hour
# wait for a purse to refill does not apply: the member is asked again after
# this short pause (#771). Without it the members who could pay for training
# sat out three hours for a refusal that lasted a minute.
TRANSIENT_RETRY_MINUTES = 10
# A worldserver that does not know the class walk answers this, and is not
# asked again for this long.
MALFORMED = "malformed walk-to-trainer command"
UNSUPPORTED_SECONDS = 6 * 3600.0

# A FAMILY MEMBER WALKS BY ITS OWN AIM (#4483). The module's training stop goes
# where the leader goes, so a follower far from him never comes to a trainer.
# Outside a run a member of an individual family may walk an aim of its own
# (individual.py); under this one the module buys the class spells on arrival.
# Its travel drive ends the walk after twenty minutes at the latest, and the
# member goes back to its leader as after any errand.
FAMILY_AIM = "class trainer"
# The module's own bound for a training trip.
FAMILY_TRIP_YARDS = 3000.0
# After a visit that left as many spells waiting as before it, whatever the
# reason (an older worldserver, a walk cut short), the member rests this long.
FAMILY_MISS_SECONDS = 24 * 3600.0


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _needs(row) -> list:
    return [_int(row.get(k)) for k in ("req1", "req2", "req3") if _int(row.get(k))]


PROFICIENCY_SPELLS = {
    750: 293,  # Plate Mail
    8737: 413,  # Mail
}


def spell_state(row, known, level, cap, skills=None) -> str:
    """'learned', 'trainable', 'needs', 'above' or '' (past the level cap).

    `row` is one class trainer spell: its id, the level it asks and the spells
    it requires first (ReqAbility1-3). Trainable now: not known, its level is
    reached, and every spell it requires is known.
    """
    spell = _int(row["spell"])
    if taughtspells.held(spell, known) or PROFICIENCY_SPELLS.get(spell) in {
        _int(k) for k in skills or ()
    }:
        return "learned"
    asks = _int(row.get("level"))
    if asks > level:
        return "above" if asks <= cap else ""
    if all(n in known for n in _needs(row)):
        return "trainable"
    return "needs"


@dataclass(frozen=True)
class Due:
    """What one member's class trainer would sell it now."""

    copper: int = 0  # every spell trainable now, together
    count: int = 0
    cheapest: int = 0  # the cheapest one, 0 when there is none
    # (spell, cost) of each one whose required spells are all known already, so
    # a trainer that teaches it and nothing else would sell it.
    ready: tuple = field(default=(), compare=False)
    # The spells that would wait too, had a trainer in reach taught them.
    out_of_reach: tuple = field(default=(), compare=False)

    def affords(self, money) -> bool:
        """Whether the purse covers at least one waiting spell."""
        return self.count > 0 and _int(money) >= self.cheapest


def due(
    trainer_rows,
    known,
    level,
    class_id=None,
    race_id=None,
    own_class=None,
    skills=None,
    reachable=None,
) -> Due:
    """The class spells one trainer visit can teach, and what they cost.

    A visit teaches in dependency order, so a spell counts not only when
    every spell it requires is already known, but also when each one is
    itself taught earlier in the same visit: a member several ranks
    behind owes the whole chain up to its level at once (#792), not just
    the next rank. A spell above the member's level, or one requiring a
    spell no row in the chain teaches (a talent), stays out.

    With `race_id` and `own_class` (the member's race and class), a spell
    the member's race can never learn is left out (racespells.py, #792):
    the core refuses it, so counting it walked the member to a trainer that
    would not teach it.

    A row that is a learn spell counts as known when the member holds the
    spell it teaches, and the race check runs on every taught spell too;
    with `own_class`, a rogue has Dual Wield and a druid without Bear Form
    is refused the bear-only spells (taughtspells.py, #792).

    With `class_id`, only the spells a member of that class casts or holds
    passively (classcasts.py): what the member's purchase order saves for
    first (purse.py, #771).

    With `reachable` (the function of that name), only the spells in it; the
    others are named in `out_of_reach`. None judges nothing: a world that could
    not be read keeps nobody from its trainer.
    """
    known = taughtspells.with_held_rows(known, own_class)
    known.update(
        spell
        for spell, skill in PROFICIENCY_SPELLS.items()
        if skill in {_int(k) for k in skills or ()}
    )
    level = _int(level)
    pending = [
        row
        for row in trainer_rows or ()
        if _int(row["spell"]) not in known
        and _int(row.get("level")) <= level
        and (class_id is None or classcasts.casts(class_id, row["spell"]))
        and (
            race_id is None
            or all(
                racespells.fits(spell, race_id, own_class)
                for spell in (_int(row["spell"]),) + taughtspells.taught(row["spell"])
            )
        )
        and not taughtspells.refused(row["spell"], known, own_class)
    ]
    every = _chain(pending, known)
    costs = (
        every
        if reachable is None
        else _chain([r for r in pending if _int(r["spell"]) in reachable], known)
    )
    out_of_reach = tuple(sorted(set(every) - set(costs)))
    if not costs:
        return Due(out_of_reach=out_of_reach)
    ready = tuple(
        sorted(
            (_int(row["spell"]), costs[_int(row["spell"])])
            for row in pending
            if _int(row["spell"]) in costs and all(n in known for n in _needs(row))
        )
    )
    return Due(
        sum(costs.values()), len(costs), min(costs.values()), ready, out_of_reach
    )


def _chain(pending, known) -> dict:
    """spell -> cost of every `pending` row a visit teaches in dependency order."""
    costs = {}
    taught = set(known)
    progressed = True
    while progressed:
        progressed = False
        for row in pending:
            spell = _int(row["spell"])
            if spell in costs:
                continue
            if all(n in taught for n in _needs(row)):
                taught.add(spell)
                costs[spell] = _int(row.get("cost"))
                progressed = True
    return costs


def payable(due_now, money) -> frozenset | None:
    """The waiting spells the purse covers and nothing else holds back, None
    when the `Due` does not name its spells."""
    if not due_now.ready:
        return None
    return frozenset(spell for spell, cost in due_now.ready if cost <= _int(money))


# Map 530 is two lands: Outland, and the isles and woods the Draenei and the
# Blood Elves start in, which boats and orbs join to the classic continents.
STARTING_LANDS = "the starting lands"


def ground(map_id, zone_id):
    """The land a place is on: its map, or STARTING_LANDS, None when unread."""
    if classic.is_starting_land(map_id, zone_id):
        return STARTING_LANDS
    return None if map_id is None else _int(map_id, -1)


def grounds(row) -> frozenset:
    """The lands a member can be trained on: the classic continents, the one it
    stands on (`map`, `zone`) and the one its hearthstone is bound on
    (`bind_map`, `bind_zone`)."""
    stands = ground(row.get("map"), row.get("zone"))
    bound = ground(row.get("bind_map"), row.get("bind_zone"))
    return frozenset({*classic.CLASSIC_CONTINENTS, stands, bound} - {None})


def with_spells(spawns, teaches) -> list:
    """The class trainer spawn rows, each with the `ground` it stands on and the
    `spells` it teaches, out of (trainer, spell) rows. With `teaches` None (that
    read failed) the rows come back without `spells`, and nothing is judged by
    them. A spawn row carries no zone id, so its position names the zone."""
    if teaches is None:
        return [dict(row) for row in spawns or ()]
    lists: dict = {}
    for row in teaches:
        lists.setdefault(_int(row["trainer"]), set()).add(_int(row["spell"]))
    out = []
    for row in spawns or ():
        map_id = _int(row["map"], -1)
        zone = (
            places.zone_id_at(map_id, row["x"], row["y"])
            if map_id == classic.OUTLAND_MAP
            else 0
        )
        spells = frozenset(lists.get(_int(row["trainer"]), ()))
        out.append(dict(row, ground=ground(map_id, zone), spells=spells))
    return out


def reachable(class_id, race_id, trainer_spawns, at) -> frozenset | None:
    """The spells a trainer of the member's class and side teaches on the lands
    `at` (see `grounds`), None when who teaches what is unread."""
    rows = list(trainer_spawns or ())
    if not rows or any("spells" not in row for row in rows):
        return None
    spells: set = set()
    for row in _friendly(class_id, race_id, rows):
        if row["ground"] in at:
            spells |= row["spells"]
    return frozenset(spells)


def out_of_reach_notes(trainees) -> list:
    """One sentence per member with a spell no trainer it can reach teaches."""
    return [
        "%s is taken to no trainer for class spell(s) %s: none it can reach "
        "teaches them" % (t.name, ", ".join(map(str, t.due.out_of_reach)))
        for t in trainees or ()
        if t.due.out_of_reach
    ]


@dataclass(frozen=True)
class Trainee:
    """One guild member off the roster, as the bridge read it."""

    name: str
    guild: str
    level: int
    money: int
    due: Due
    online: bool = False
    class_id: int = 0
    race_id: int = 0


@dataclass(frozen=True)
class Cross:
    """One stranded member planned onto a boat toward a friendly class trainer."""

    name: str
    guild: str
    target_map: int
    transport: str
    command: str
    source: str
    kind: str = "job"
    said: str = ""


@dataclass(frozen=True)
class Hearth:
    """One stranded member hearthed home to a map with a friendly class
    trainer, where no boat the module can sail takes it (see ISLAND_ZONES)."""

    name: str
    guild: str
    bind_map: int
    source: str
    command: str = "use"
    kind: str = "hearth"
    said: str = ""


@dataclass(frozen=True)
class Walk:
    """One member walked to its class trainer to buy what it can afford."""

    name: str
    guild: str
    level: int
    spells: int
    cost: int
    money: int
    cap: float = guildroute.FAR_WALK_YARDS
    kind: str = KIND
    # A death knight on the start map, walked for the module's gryphon click
    # rather than for a purchase.
    gryphon: bool = False

    @property
    def command(self) -> str:
        return VERB + guildroute.errand_cap_word(self.cap)

    @property
    def source(self) -> str:
        return "%s:%s" % (SOURCE, self.name)

    @property
    def said(self) -> str:
        if self.gryphon:
            return (
                "%s %s (%s, level %d) is a death knight on the start map: the "
                "class walk asks the module for its gryphon click"
                % (LOG_PREFIX, self.name, self.guild, self.level)
            )
        return (
            "%s %s (%s, level %d) walks to its class trainer with %dc for %d "
            "waiting spell(s) costing %dc"
            % (
                LOG_PREFIX,
                self.name,
                self.guild,
                self.level,
                self.money,
                self.spells,
                self.cost,
            )
        )


def trainee_rows(rows, roster, seated_tanks) -> list:
    """The guild rows this pass may walk, out of the rows the bridge read.

    A roster (family) member's row is left out: the families' own passes
    fund and train them. The one exception is a roster member holding a
    raid tank seat (#2361): the family visit walks a capped follower
    only, so a seated tank joins this pass's rows like any other member. `seated_tanks` carries every name a tank seat may be
    found under, approved or current.
    """
    roster = {str(n) for n in roster or ()}
    seated = {str(n) for n in seated_tanks or ()}
    return [
        r
        for r in rows or ()
        if str(r.get("name") or "") not in roster or str(r.get("name") or "") in seated
    ]


@dataclass(frozen=True)
class FamilyVisit:
    """One family member sent to its class trainer on its own."""

    name: str
    waiting: int
    yards: float
    spot: tuple  # (map, x, y, z) of the trainer


def family_visit(trainees, leader, rows, visits, trainer_spawns, wall):
    """(FamilyVisit | None, notes): the one member of a family that goes now.

    `rows` is name -> its snapshot and roster row, `visits` name -> (spells that
    waited when it last set out, when that was). Only a member at the level cap
    goes, never the leader, and nobody while a relative is still on such a walk.
    The caller has asked already whether a run, a raid or a fight has the family.
    """
    if any(str(r.get("travel_npc") or "") == FAMILY_AIM for r in rows.values()):
        return None, []
    head = rows.get(leader)
    if head is None:
        return None, []
    ready, notes = [], []
    for t in trainees or ():
        row = rows.get(t.name)
        if (
            t.name == leader
            or row is None
            or not t.online
            or t.level < classic.MAX_LEVEL
            or not t.due.affords(t.money)
            or row.get("travel_npc")
        ):
            continue
        waited, since = visits.get(t.name, (None, 0.0))
        if waited is not None:
            missed = t.due.count >= waited
            rest = FAMILY_MISS_SECONDS if missed else COOLDOWN_MINUTES * 60.0
            if wall - since < rest:
                if missed:
                    notes.append(
                        "%s still has %d spell(s) waiting after its own visit and "
                        "rests from the walk for a day" % (t.name, t.due.count)
                    )
                continue
        if _int(row.get("map_id"), -1) != _int(head.get("map_id"), -2):
            notes.append("%s waits: its leader is on another map" % t.name)
            continue
        near = _nearest_trainer(t, row, trainer_spawns)
        if near is None:
            notes.append(
                "%s can pay for a spell, and its nearest class trainer teaches none "
                "of them or is more than %d yards away" % (t.name, FAMILY_TRIP_YARDS)
            )
            continue
        ready.append(FamilyVisit(t.name, t.due.count, *near))
    return min(ready, key=lambda v: (-v.waiting, v.name), default=None), notes


def _nearest_trainer(t, row, trainer_spawns):
    """(yards, (map, x, y, z)) of the trainer the module would pick, the nearest
    of the member's class on its map; None when it is past the trip's bound or
    teaches nothing the member can buy now."""
    here = guildroute.point_of(row.get("pos_x"), row.get("pos_y"), row.get("pos_z"))
    map_id = _int(row.get("map_id"), -1)
    if here is None:
        return None
    near = None
    for spawn in _friendly(t.class_id, t.race_id, trainer_spawns):
        at = guildroute.point_of(spawn.get("x"), spawn.get("y"), spawn.get("z"))
        if at is None or _int(spawn.get("map"), -1) != map_id:
            continue
        yards = math.dist(here[:2], at[:2])
        if near is None or yards < near[0]:
            near = (yards, (map_id, *at), spawn.get("spells", frozenset()))
    spells = payable(t.due, t.money)
    if near is None or near[0] > FAMILY_TRIP_YARDS or not (spells and near[2] & spells):
        return None
    return near[:2]


def trainees_from_rows(rows, dues) -> list:
    """Trainee rows out of the bridge's guild rows and classtrain.due's map."""
    return [
        Trainee(
            str(r["name"]),
            str(r.get("guild_name") or ""),
            _int(r.get("level")),
            _int(r.get("money")),
            (dues or {}).get(str(r["name"]), Due()),
            bool(_int(r.get("online"))),
            class_id=_int(r.get("class_id")),
            race_id=_int(r.get("race")),
        )
        for r in rows or ()
        if r.get("name")
    ]


def within(rows, seconds) -> list:
    """The log rows no older than `seconds` (their `age` is in minutes)."""
    return [r for r in rows or () if _int(r.get("age"), 10**9) * 60 <= seconds]


def pass_line(trainees, started) -> str:
    """The training pass's one line for the log."""
    return (
        "%s %d class spell(s) wait for %d member(s); %d can pay for one; started %d trainer walk(s)"
        % (
            LOG_PREFIX,
            sum(t.due.count for t in trainees),
            sum(1 for t in trainees if t.due.count),
            sum(1 for t in trainees if t.due.affords(t.money)),
            started,
        )
    )


def walk_refusal(walker, name, start_map_knight=False) -> str:
    """Why this member is not walked to a trainer now, "" when it can be.

    The mailbox walk's own refusals (guildroute) without its mailbox distance:
    the module chooses the trainer, on the walker's own map.

    THE STARTING LANDS ARE OPEN. A Draenei or a Blood Elf on Azuremyst or
    Bloodmyst Isle, in Eversong, the Ghostlands or either capital stands on map
    530, and the module walks it to a trainer inside those lands
    (mod-overseer#765), which is where its race's class trainers stand. Measured
    on the dev realm on 2026-10-10: 13 of Cave's members and 6 of Bonkers'.
    """
    if walker is None or walker.map_id is None:
        return "%s is not in the world" % name
    if walker.unwalkable:
        return "%s is %s" % (name, walker.unwalkable)
    if walker.in_combat:
        return "%s is in combat" % name
    if start_map_knight:
        # Map 609 is an instance to the classic lists; the module walks a
        # knight there (its class walk and gryphon click) all the same.
        return (
            ""
            if walker.by_row
            else "%s cannot be walked by the trainer walk row" % name
        )
    starting = classic.is_starting_land(walker.map_id, getattr(walker, "zone_id", None))
    if classic.stands_outside(walker):
        return classic.outside_note_for(name, walker)
    if walker.map_id not in dungeonplan.CONTINENT_MAPS and not starting:
        return "%s is inside an instance" % name
    if not walker.by_row:
        return "%s cannot be walked by the trainer walk row" % name
    return ""


def _is_no_trainer_refusal(result: dict) -> bool:
    """True when a trainer walk needs a route change before it can succeed."""
    reason = str(result.get("reason") or "")
    return (_nonretryable(result) and reason.startswith(NO_TRAINER_REASONS)) or (
        result.get("outcome") == "refused" and reason.startswith(WATER_TRAINER_REASON)
    )


def _passing_refusal(row) -> bool:
    """True when the module's answer says the member was not walked for a
    reason that passes: its own `transient` flag, or a dead member."""
    result = _result_of(row)
    if result.get("outcome") not in ("refused", "entered_combat"):
        return False
    return (
        result.get("transient") is True or result.get("reason") == "character is dead"
    )


def _nonretryable(result: dict) -> bool:
    # The module emits the same flag its walk_refusals.json fixture catalogs.
    return result.get("outcome") == "refused" and result.get("retryable") is False


def recent_walkers(
    rows, minutes=COOLDOWN_MINUTES, knights=(), *, levels=None, walkers=None
) -> set:
    """Members cooling down or held by their latest non-retryable refusal.

    No-trainer refusals go through stranded() so the planner can offer a
    crossing. A member in knights has a shorter time-based cooldown, and it holds
    after such a refusal too: no crossing leaves the start map, and a knight that
    fights its way about is on a new spot at every pass (`refused_here`). A passing
    refusal (`_passing_refusal`) holds the member only TRANSIENT_RETRY_MINUTES.
    """
    out = set()
    newest = {}
    knights = {str(n) for n in knights or ()}
    for row in rows or ():
        source = str(row.get("source") or "")
        if not source.startswith(SOURCE + ":"):
            continue
        who = str(row.get("target_name") or source.split(":", 1)[1])
        result = _result_of(row)
        age = _int(row.get("age"), 10**9)
        order = (age, -_int(row.get("id")))
        if who not in newest or order < newest[who][0]:
            newest[who] = (order, row, result)
        if age <= _pause_minutes(row, result, minutes, who in knights):
            out.add(who)
    if walkers is not None:
        levels = levels or {}
        for who, (_, row, result) in newest.items():
            if _holds_walk(result, row, levels.get(who), walkers.get(who)):
                out.add(who)
    return out


def _pause_minutes(row, result, minutes, knight) -> int:
    """How long after this row its member is not walked again, -1 for not at all
    (recent_walkers says why)."""
    if _is_no_trainer_refusal(result) and not knight:
        return -1
    pause = min(minutes, KNIGHT_COOLDOWN_MINUTES) if knight else minutes
    return min(pause, TRANSIENT_RETRY_MINUTES) if _passing_refusal(row) else pause


def _same_level(row, level) -> bool:
    # Older commands did not record a level, but still hold on the refused map.
    queued_level = _int(row.get("target_arg"))
    return level is None or not queued_level or queued_level == level


def _holds_walk(result, row, level, walker) -> bool:
    """Whether a refusal other than a trainer strand still applies."""
    map_id = getattr(walker, "map_id", None)
    return (
        map_id is not None
        and _nonretryable(result)
        and not _is_no_trainer_refusal(result)
        and not _passing_refusal(row)
        and result.get("reason") != MALFORMED
        and _int(result.get("map"), -1) == map_id
        and _same_level(row, level)
    )


# The module's own refusal when no trainer of the member's class stands on the
# map it stands on (mod-overseer's walk_refusals fixture, ticket 2624).
NO_TRAINER_REASON = "no trainer of this character's class on this map"
# The module's other way of saying the same for a class walk: a trainer stands
# on the map but no safe crossing reaches one with a spell to teach. Also not
# retryable and also true for as long as the member stays, so it strands the
# member the same way: a crossing is planned, no walk is repeated (#792).
NO_REACHABLE_TRAINER_REASON = (
    "no trainer of this character's class with a class spell to teach it "
    "is reachable by a safe crossing"
)
NO_TRAINER_REASONS = (NO_TRAINER_REASON, NO_REACHABLE_TRAINER_REASON)
# What the module says of a death knight's way up to Acherus, since it judges that
# way by legs (#4498); before, it gave NO_REACHABLE_TRAINER_REASON. It marks both
# retryable, because another spot may have a way, so they hold the spot alone. Its two
# other sentences (no gryphon on the map, a gryphon that would not take the knight)
# are not retryable and hold the whole map like any such refusal (_holds_walk).
GRYPHON_REASONS = (
    "no way on foot leads from here to the gryphon up to Acherus",
    "the way on foot to the gryphon up to Acherus is too long to judge from here",
)
# The module marks this refusal retryable, but repeating the same class walk
# cannot cross the island's shore. The bridge must ask for a boat or hearth.
WATER_TRAINER_REASON = "the destination is across the water from Teldrassil"
# The module gives a walk no ground to set out on, or runs out of it on the way.
# It marks this retryable, because another start may have ground.
BAD_GROUND_REASON = "the ground toward the trainer does not hold"
# How far back the talent reset pass (healerrespec) reads the log for such a
# refusal: a member left on a map with no trainer is not asked again for as long
# as it stays. The class walks need no bound: each member's newest row decides.
STRANDED_READ_DAYS = 30
# A walk refused for having no trainer it can reach is not asked again from the
# same spot (#4483). Two death knights on the start map were asked 71 times in a
# day from where they stood, and got the same answer each time. The answer is
# about the ground the walk starts from, so it holds within this many yards of
# that spot, for the day the bridge reads the log back. So does the answer that
# the ground does not hold (#4486): one member got it 36 times in five days
# without having moved.
SPOT_YARDS = 50.0
SPOT_MINUTES = 24 * 60
# Acherus floats over the start map's ground: its decks lie above this height
# and the ground, gryphons included, under it.
ACHERUS_DECK_Z = 300.0


def _result_of(row) -> dict:
    """The module's JSON answer in a log row, {} when it is not one."""
    result = row.get("result")
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError:
            return {}
    return result if isinstance(result, dict) else {}


def stranded(rows, source_prefix: str = SOURCE, *, levels=None) -> dict:
    """name -> the map each member's newest class trainer walk was refused on,
    for those whose newest walk was refused for no trainer of their class on
    that map. A later walk or a different level frees the member, so a read that
    leaves a later walk out strands a member that is free. `rows` carry
    target_name, source, age (minutes) and result. `source_prefix` names the
    pass whose rows are read (the healer respec pass writes its own)."""
    newest: dict = {}
    for row in rows or ():
        source = str(row.get("source") or "")
        if not source.startswith(source_prefix + ":"):
            continue
        name = str(row.get("target_name") or source.split(":", 1)[1])
        order = (_int(row.get("age"), 10**9), -_int(row.get("id")))
        if name not in newest or order < newest[name][0]:
            newest[name] = (order, row)
    out = {}
    levels = levels or {}
    for name, (_, row) in newest.items():
        result = _result_of(row)
        if (
            _is_no_trainer_refusal(result)
            and result.get("map") is not None
            and _same_level(row, levels.get(name))
        ):
            out[name] = _int(result.get("map"))
    return out


def refused_here(rows, walkers, *, levels=None) -> dict:
    """name -> map for each member that stands where a class walk of its own was
    refused for having no trainer, or no gryphon, it can reach, inside SPOT_MINUTES.

    `stranded` knows the newest walk alone, by its map: a member that crossed,
    was refused over there and came back is asked again from the first spot. This
    one reads every refusal of the day. A walk that went well, a move of
    SPOT_YARDS or a new level frees the member."""
    spots = _refused_spots(rows, walkers, levels, _has_no_way)
    return {name: _int(result.get("map")) for name, result in spots.items()}


def rode_up(result) -> bool:
    """True when a class walk's result (its JSON text) says the gryphon took the
    knight up to Acherus."""
    try:
        got = json.loads(result or "{}")
    except (TypeError, ValueError):
        return False
    return isinstance(got, dict) and got.get("outcome") == "aboard"


def _is_gryphon_refusal(result: dict) -> bool:
    return str(result.get("reason") or "").startswith(GRYPHON_REASONS)


def _has_no_way(result: dict) -> bool:
    return _is_no_trainer_refusal(result) or _is_gryphon_refusal(result)


def bad_ground_here(rows, walkers, *, levels=None) -> dict:
    """name -> the trainer it was sent to, for each member that stands where a
    class walk of its own began that found no ground, inside SPOT_MINUTES. The
    trainer is "its trainer" when the answer does not name it. The same things
    free the member as in `refused_here`."""
    spots = _refused_spots(rows, walkers, levels, _is_bad_ground)
    return {name: _trainer_name(result) for name, result in spots.items()}


def _trainer_name(result: dict) -> str:
    trainer = result.get("trainer")
    named = trainer.get("name") if isinstance(trainer, dict) else ""
    return str(named or "its trainer")


def _is_bad_ground(result: dict) -> bool:
    return result.get("reason") == BAD_GROUND_REASON


def _refused_spots(rows, walkers, levels, holds) -> dict:
    """name -> the module's answer to the newest walk of the member's day that
    `holds` and that began where the member stands, unless a walk went well
    since."""
    levels = levels or {}
    out, freed = {}, set()
    for row in sorted(rows or (), key=_newest_first):
        source = str(row.get("source") or "")
        if not source.startswith(SOURCE + ":"):
            continue
        name = str(row.get("target_name") or source.split(":", 1)[1])
        if name in freed or name in out:
            continue
        if str(row.get("status")) == "applied":
            freed.add(name)
            continue
        result = _result_of(row)
        if (
            holds(result)
            and _int(row.get("age"), 10**9) <= SPOT_MINUTES
            and _same_level(row, levels.get(name))
            and _same_spot(result, (walkers or {}).get(name))
        ):
            out[name] = result
    return out


def _newest_first(row) -> tuple:
    return (_int(row.get("age"), 10**9), -_int(row.get("id")))


def _same_spot(result, walker) -> bool:
    """Whether the walker stands within SPOT_YARDS of where the walk began."""
    start = result.get("from")
    if not isinstance(start, dict) or getattr(walker, "at", None) is None:
        return False
    refused_at = guildroute.point_of(start.get("x"), start.get("y"), start.get("z"))
    return (
        refused_at is not None
        and _int(result.get("map"), -1) == walker.map_id
        and math.dist(refused_at, walker.at) <= SPOT_YARDS
    )


def held_knight_notes(rows, walkers, *, levels=None) -> list:
    """One sentence for each death knight that refused_here holds on the start map,
    for the log.

    A module that judges the way to the gryphon by legs says itself what is wrong with
    it (GRYPHON_REASONS). An older one names trainers: it wants one navmesh path that
    ends at the gryphon, and the core cuts a path at a few hundred yards."""
    notes = []
    spots = _refused_spots(rows, walkers, levels, _has_no_way)
    for name, result in sorted(spots.items()):
        walker = walkers[name]
        if walker.map_id != classquest.DEATH_KNIGHT_START_MAP:
            continue
        why = "too far for one path to the gryphon"
        if _is_gryphon_refusal(result):
            why = str(result["reason"])
        elif walker.at[2] > ACHERUS_DECK_Z:
            why = "no path from the deck to the gryphon"
        notes.append("%s waits where its class walk was refused: %s" % (name, why))
    return notes


def bad_ground_notes(bad_ground) -> list:
    """One sentence for each member bad_ground_here holds, for the log."""
    return [
        "%s waits where its class walk began: the ground toward %s does not hold"
        % (name, trainer)
        for name, trainer in sorted(bad_ground.items())
    ]


def _friendly(class_id, race_id, trainer_spawns):
    """The spawn rows of the class's trainers that do not attack the race."""
    cid = _int(class_id)
    if cid <= 0:
        return
    for row in situation.friendly_rows(trainer_spawns, _int(race_id)):
        if _int(row.get("class_id")) == cid:
            yield row


def trainer_maps(
    class_id: int, race_id: int, trainer_spawns, spells=None
) -> frozenset[int]:
    """Map IDs holding at least one class trainer for (class_id, race_id). With
    `spells`, one that teaches at least one of them; a row that does not say
    what it teaches counts."""
    return frozenset(
        _int(row["map"])
        for row in _friendly(class_id, race_id, trainer_spawns)
        if row.get("map") is not None
        and (spells is None or "spells" not in row or row["spells"] & spells)
    )


def _portal_exit(team: str, valid_maps, wall_set) -> tuple[int, str] | None:
    """The boat off map 530, unless it is walled or no classic continent holds a
    trainer: the other continent is one more crossing from where it lands."""
    boat_map = guildlevel.BOAT_EXITS.get(team)
    if boat_map is None:
        return None
    dest = int(boat_map)
    open_maps = set(valid_maps) - set(wall_set)
    if dest not in wall_set and open_maps & set(classic.CLASSIC_CONTINENTS):
        return dest, guildlevel.EXITS[team]
    return None


def crossing_for(
    team: str, map_id: int, zone_id: int, valid_maps, walls=()
) -> tuple[int, str] | None:
    """Next (target_map, transport_name) toward a valid trainer map, or None."""
    here = -1 if map_id is None else _int(map_id, -1)
    if not team or here < 0:
        return None
    wall_set = frozenset(walls or ())
    ground = guildlevel.ground_of(team, here, zone_id)
    rides = [
        (transport, int(far_map), far_ground)
        for transport, far_map, far_ground in guildlevel.rides_from(
            team, here, ground, zone_id
        )
        if int(far_map) in valid_maps and int(far_map) not in wall_set
    ]
    main = [r for r in rides if r[2] == guildlevel.MAIN_GROUND]
    pick = next(iter(main or rides), None)
    if pick is not None:
        return pick[1], pick[0].name
    if here == 530:
        return _portal_exit(team, valid_maps, wall_set)
    return None


# A MEMBER ON TELDRASSIL HEARTHS RATHER THAN SAILS (#2640). The island stands
# on map 1 with the rest of Kalimdor, and the module's first leg off it is the
# Rut'theran boat. Read on the dev realm in late 2026-11: the module refused
# every `cross-to-map` row for a member standing in Teldrassil (zone 141) or
# Darnassus (zone 1657) "no transport the module knows sails from this map to
# that map for this faction" (no berth at the Rut'theran stop,
# mod-overseer#1481). That refusal walls the map for
# classquest.CROSS_WALL_MINUTES, and the member asked again after each wall, so
# Draenei shamans that could pay for their class spells stayed on the island for
# days, though their hearthstones were bound at their starting inn on map 530,
# where Alliance shaman trainers stand. A player whose boat will not sail uses
# its hearthstone. So a stranded member on the island, or one no boat takes
# toward a trainer map, whose hearthstone is bound on a map with a friendly
# trainer of its class, hearths there instead; the walk then goes on from the
# inn the next pass. A hearth used inside the hour (`hearthed`) waits for the
# stone's cooldown.
ISLAND_MAP = 1
ISLAND_ZONES = frozenset({141, 1657})
HEARTH_SOURCE = "guildtrain-hearth"


def on_island(walker) -> bool:
    """Whether the walker stands on Teldrassil (ISLAND_ZONES on ISLAND_MAP)."""
    return (
        _int(getattr(walker, "map_id", -1), -1) == ISLAND_MAP
        and _int(getattr(walker, "zone_id", 0)) in ISLAND_ZONES
    )


def _hearth_home(trainee, here, bind_map, valid_maps, hearthed, why=""):
    """(Hearth or None, note) for a stranded member whose hearthstone is bound
    on a trainer map other than `here`; (None, "") when it is not."""
    if bind_map is None or _int(bind_map, -1) == here:
        return None, ""
    target = _int(bind_map, -1)
    if target not in valid_maps:
        return None, ""
    if trainee.name in (hearthed or ()):
        return (
            None,
            "%s waits to hearth to map %d for its class trainer: its "
            "hearthstone was used inside the hour" % (trainee.name, target),
        )
    return (
        Hearth(
            name=trainee.name,
            guild=trainee.guild,
            bind_map=target,
            source="%s:%s" % (HEARTH_SOURCE, trainee.name),
            said="%s hearths to map %d for its class trainer: %s"
            % (
                trainee.name,
                target,
                why or "no boat the module sails takes it off map %d" % here,
            ),
        ),
        "",
    )


def _near_payable_trainer(trainee, bind, trainer_spawns, spells, cap) -> bool:
    """A nearby friendly trainer on the bind's land explicitly teaches a payable spell."""
    if not spells:
        return False
    land = ground(bind.map, places.zone_id_at(bind.map, bind.x, bind.y))
    for row in _friendly(trainee.class_id, trainee.race_id, trainer_spawns):
        if _int(row.get("map"), -1) != bind.map or row.get("ground") != land:
            continue
        if not row.get("spells", frozenset()) & spells:
            continue
        at = guildroute.point_of(row.get("x"), row.get("y"), row.get("z"))
        if at is not None and math.dist((bind.x, bind.y, bind.z), at) <= min(
            TOWN_SERVICE_YARDS, cap
        ):
            return True
    return False


def _hearth_state(binds, hearthed, ready_binds) -> dict:
    """plan's state entries for the stranded members' hearths."""
    return {
        "binds": dict(binds or {}),
        "hearthed": frozenset(hearthed or ()),
        "ready_binds": dict(ready_binds or {}),
    }


def _active_crossings_by_guild(
    cross_recent, guild_of: dict[str, str]
) -> dict[str, int]:
    """Count active in-flight crossings per guild across all CROSS_ACTIONS."""
    counts: dict[str, int] = {}
    for row in cross_recent or ():
        if row.action not in guildjobs.CROSS_ACTIONS:
            continue
        if row.status not in ("pending", "claimed", "verifying"):
            continue
        if int(row.age_minutes) >= classquest.CROSS_COOLDOWN_MINUTES:
            continue
        guild = guild_of.get(row.name, "")
        if guild:
            counts[guild] = counts.get(guild, 0) + 1
    return counts


# A cap refusal is asked again after a few minutes, spread so the refused
# seats do not return together. That is right for one full boat. It is not
# right when the realm stays full: train-cross then asks the same member all
# day, and twenty of those refusals with nothing applied is the corps
# dead-loop (#4253). After this many, inside a day and with nothing else
# ending the streak, the member waits out the long backoff and is written no
# row. The first tries still use the short retry.
TRAIN_CAP_BURST = 3
TRAIN_CAP_HOLD_MINUTES = 120
TRAIN_CAP_WINDOW_MINUTES = 24 * 60


def train_cap_backoff(name, recent) -> str:
    """Why `name` waits out a train-cross cap backoff, "" when it may ask."""
    rows = sorted(
        (
            r
            for r in recent or ()
            if r.name == name
            and r.action == guildjobs.TRAIN_CROSS_ACTION
            and int(r.age_minutes) < TRAIN_CAP_WINDOW_MINUTES
        ),
        key=lambda r: int(r.age_minutes),
    )
    streak = 0
    for row in rows:
        if not classquest.is_cross_cap_refusal(row.refusal):
            break
        streak += 1
    if streak < TRAIN_CAP_BURST:
        return ""
    newest = int(rows[0].age_minutes)
    if newest >= TRAIN_CAP_HOLD_MINUTES:
        return ""
    left = TRAIN_CAP_HOLD_MINUTES - newest
    return "%s waits %d more minute%s to cross for its class trainer: %s" % (
        name,
        left,
        "" if left == 1 else "s",
        classquest.CROSS_AT_ONCE_PREFIX,
    )


def _plan_stranded_crossing(
    trainee: Trainee,
    walker,
    trainer_spawns,
    cross_recent,
    started_cross: dict[str, int],
    cross_limit: int,
    binds=None,
    hearthed=frozenset(),
    counted=False,
    ready_bind=None,
    cap=guildroute.FAR_WALK_YARDS,
) -> tuple[Cross | Hearth | None, str]:
    """Plan one crossing step for a stranded trainee, or explain why it waits.
    With the realm's free crossings `counted`, plan gives them out and the
    guild's own allowance (`cross_limit`) is not read."""
    here = _int(getattr(walker, "map_id", -1), -1)
    if trainer_spawns is None:
        return (
            None,
            "%s waits on a map change: no class trainer stands on map %d for it"
            % (trainee.name, here),
        )
    why = walk_refusal(walker, trainee.name)
    if why:
        return None, "%s waits: %s" % (trainee.name, why)
    team = guildlevel.side_of(trainee.race_id)
    if not team:
        return (
            None,
            "%s waits on a map change: unknown side for class trainer crossing"
            % trainee.name,
        )
    spells = payable(trainee.due, trainee.money)
    valid_maps = trainer_maps(trainee.class_id, trainee.race_id, trainer_spawns, spells)
    if (
        ready_bind is not None
        and ready_bind.map != here
        and trainee.name not in hearthed
        and _near_payable_trainer(trainee, ready_bind, trainer_spawns, spells, cap)
    ):
        return _hearth_home(
            trainee,
            here,
            ready_bind.map,
            valid_maps,
            hearthed,
            why="its bind is near a trainer with a spell it can buy",
        )
    walls = guildjobs.class_walls(trainee.name, cross_recent)
    trip = crossing_for(
        team, here, _int(getattr(walker, "zone_id", 0)), valid_maps, walls
    )
    if trip is None or on_island(walker):
        home, note = _hearth_home(
            trainee, here, (binds or {}).get(trainee.name), valid_maps, hearthed
        )
        if home is not None or note:
            return home, note
    if trip is None:
        return (
            None,
            "%s waits on a map change: no boat reaches a map with its class trainer from map %d"
            % (trainee.name, here),
        )
    if guildjobs.crossing_cooling(trainee.name, cross_recent):
        return (
            None,
            "%s waits to cross for its class trainer: crossing cooldown is active"
            % trainee.name,
        )
    held = train_cap_backoff(trainee.name, cross_recent)
    if held:
        return None, held
    if not counted and started_cross.get(trainee.guild, 0) >= cross_limit:
        return (
            None,
            "%s waits to cross for its class trainer: guild crossing allowance (%d) is full"
            % (trainee.name, cross_limit),
        )
    target_map, transport = trip
    started_cross[trainee.guild] = started_cross.get(trainee.guild, 0) + 1
    return (
        Cross(
            name=trainee.name,
            guild=trainee.guild,
            target_map=target_map,
            transport=transport,
            command=classquest.cross_command(target_map),
            source=guildjobs.source_for(guildjobs.TRAIN_CROSS_ACTION, trainee.name),
            said="%s crosses (%s) toward map %d for its class trainer"
            % (trainee.name, transport, target_map),
        ),
        "",
    )


def unsupported(rows) -> bool:
    """Whether the worldserver refused the class walk as a malformed row."""
    return any(
        str(row.get("source") or "").startswith(SOURCE + ":")
        and MALFORMED in str(row.get("detail") or "")
        for row in rows or ()
    )


def is_stranded_knight(trainee: Trainee, walker) -> bool:
    """A death knight standing on the start map (Acherus, map 609)."""
    return (
        trainee.class_id == classquest.DEATH_KNIGHT
        and getattr(walker, "map_id", None) == classquest.DEATH_KNIGHT_START_MAP
    )


def _in_acherus(walker) -> bool:
    """Whether a knight on the start map stands on a deck of Acherus. One whose
    place was not read does not count."""
    at = getattr(walker, "at", None)
    return at is not None and at[2] > ACHERUS_DECK_Z


def _plan_walk_step(
    trainee: Trainee,
    walker,
    state: dict,
    gryphon: bool = False,
) -> tuple[Walk | None, str]:
    """Plan one trainer walk for a ready trainee, or explain why it waits."""
    if trainee.name in state["bad_ground"]:
        return None, ""  # bad_ground_notes says why
    started, per_guild = state["started"], state["per_guild"]
    why = walk_refusal(walker, trainee.name, gryphon)
    if why:
        return None, "%s waits: %s" % (trainee.name, why)
    if started.get(trainee.guild, 0) >= per_guild:
        return (
            None,
            "%s waits: %d trainer walks per guild per pass" % (trainee.name, per_guild),
        )
    started[trainee.guild] = started.get(trainee.guild, 0) + 1
    return (
        Walk(
            trainee.name,
            trainee.guild,
            trainee.level,
            trainee.due.count,
            trainee.due.copper,
            trainee.money,
            state["cap"],
            gryphon=gryphon,
        ),
        "",
    )


def _step_for_trainee(
    t: Trainee, state: dict
) -> tuple[Walk | Cross | Hearth | None, str]:
    """Return (step or None, waiting_note) for one ordered trainee."""
    knight = is_stranded_knight(t, state["walkers"].get(t.name))
    if knight and t.online and t.name not in state["recent"]:
        # The module's class walk is the only caller of its gryphon click for
        # a knight whose class step and crossing are walled; it does not wait
        # on a purchase, so the knight needs neither a due spell nor gold.
        if _in_acherus(state["walkers"][t.name]) and not t.due.affords(t.money):
            return None, (
                "%s is up in Acherus already: no walk to the gryphon that "
                "brings it there" % t.name
            )
        if t.name in state["refused_here"]:
            return None, ""  # held_knight_notes says why
        if t.name in state["busy"]:
            return None, "%s is already on a guild walk" % t.name
        return _plan_walk_step(t, state["walkers"][t.name], state, gryphon=True)
    if not t.due.count:
        return None, ""
    if not t.due.affords(t.money):
        return (
            None,
            "%s saves for its trainer: %d spell(s) wait, the cheapest %dc, "
            "it carries %dc" % (t.name, t.due.count, t.due.cheapest, t.money),
        )
    if not t.online or t.name in state["recent"]:
        return None, ""
    if t.name in state["busy"]:
        return None, "%s is already on a guild walk" % t.name
    walker = state["walkers"].get(t.name)
    here = getattr(walker, "map_id", None)
    if here is not None and state["stranded"].get(t.name) == _int(here, -1):
        return _plan_stranded_crossing(
            t,
            walker,
            state["trainer_spawns"],
            state["cross_recent"],
            state["started_cross"],
            state["cross_limit"],
            state["binds"],
            state["hearthed"],
            counted=state["counted"],
            ready_bind=state["ready_binds"].get(t.name),
            cap=state["cap"],
        )
    return _plan_walk_step(t, walker, state)


def plan(
    trainees,
    walkers,
    recent,
    busy,
    per_guild=WALKS_PER_GUILD,
    cap=guildroute.FAR_WALK_YARDS,
    stranded=None,
    trainer_spawns=None,
    cross_recent=(),
    cross_per_guild=None,
    guild_of=None,
    binds=None,
    hearthed=frozenset(),
    cross_slots=None,
    refused_here=(),
    bad_ground=(),
    ready_binds=None,
) -> tuple:
    """(walks, notes): which members walk or cross to their class trainer.

    A member walks when it is online, can pay for at least one waiting spell
    from its own purse, was not walked inside COOLDOWN_MINUTES, is not on
    another guild walk, and the walk row can move it. Inside a guild the
    member with the most spells it can pay for goes first. A member in
    `stranded` (name -> map, see `stranded`) on that refused map plans a
    boat crossing toward a friendly trainer map up to `cross_per_guild` active
    crossings, or is named once in the notes and written no row. A stranded
    member on the island, or one no boat takes, whose hearthstone is bound on
    a trainer map (`binds`, name -> map) hearths there instead, unless it is
    in `hearthed` (a hearth used inside the hour). Prefer a ready stone
    (`ready_binds`, name -> bind point) over a crossing when its bind on another
    map is near a trainer that teaches a spell the member can buy.

    `cross_slots` (classquest.CrossSlots) is the crossings the realm has room
    for, shared with every other planner (#4454): the crossings go to them in
    guildjobs.cross_turns' order, and a member left without one is recorded in
    `cross_slots.waits` and written no row.

    A death knight on the start map takes no boat, so its strand alone holds
    nothing: it waits while it is in `refused_here` (the function of that name),
    and held_knight_notes names it. One that stands up in Acherus with no spell
    to buy is not walked either: the gryphon would only bring it there again. One
    that can pay keeps its walk, for its trainers stand up there.

    A member in `bad_ground` (see bad_ground_here) is not walked, and
    bad_ground_notes names it. A stranded one still crosses.
    """
    slots = cross_slots or classquest.CrossSlots()
    known_guilds = dict(guild_of or {})
    for t in trainees or ():
        known_guilds.setdefault(t.name, t.guild)
    cross_limit = (
        guildjobs.CROSS_STEPS_PER_GUILD
        if cross_per_guild is None
        else int(cross_per_guild)
    )
    state = {
        "walkers": walkers or {},
        "recent": {str(n) for n in recent or ()},
        "busy": {str(n) for n in busy or ()},
        "stranded": stranded or {},
        "trainer_spawns": trainer_spawns,
        "cross_recent": cross_recent,
        "started": {},
        "started_cross": _active_crossings_by_guild(cross_recent, known_guilds),
        "per_guild": per_guild,
        "cross_limit": cross_limit,
        "cap": cap,
        "counted": slots.free is not None,
        "refused_here": frozenset(refused_here),
        "bad_ground": frozenset(bad_ground),
        **_hearth_state(binds, hearthed, ready_binds),
    }
    walks, notes = [], []

    def key(t):
        return (-min(t.due.count, _affordable(t)), -t.level, t.name)

    for t in sorted(trainees or (), key=key):
        step, note = _step_for_trainee(t, state)
        if step is not None:
            walks.append(step)
        elif note:
            notes.append(note)
    return _with_boats(walks, state["walkers"], cross_recent, slots), notes


def _with_boats(walks, walkers, cross_recent, slots) -> list:
    """`walks` with only the crossings the realm has a slot for; all of them
    when its free crossings are not counted."""
    walks = [w for w in walks if not _held_boat(w, slots)]
    if slots.free is None:
        return walks
    asks = [
        (w.name, _boat_only(walkers.get(w.name)), w)
        for w in walks
        if isinstance(w, Cross)
    ]
    boats = []
    for name, _first, crossing in guildjobs.cross_turns(asks, cross_recent):
        if slots.take(name):
            boats.append(crossing)
        else:
            slots.wait(name)
    return [w for w in walks if not isinstance(w, Cross)] + boats


def _held_boat(walk, slots) -> bool:
    """Whether `walk` is a crossing that ran out of time and waits
    (crosshold.py); its line is recorded with the pass's other waits."""
    line = isinstance(walk, Cross) and slots.held_line(walk.name, walk.command)
    if line:
        slots.waits[walk.name] = line
    return bool(line)


def _boat_only(walker) -> bool:
    """Whether the walker stands where only a boat leads out
    (guildjobs.off_mainland; the walker carries its zone, not its place)."""
    here = getattr(walker, "map_id", None)
    return guildjobs.off_mainland(here, None, None) or on_island(walker)


def _affordable(trainee) -> int:
    """How many waiting spells the purse could cover, cheapest first, judged
    from the total and the cheapest alone (the bridge reads no more)."""
    if not trainee.due.count or trainee.money < trainee.due.cheapest:
        return 0
    if trainee.money >= trainee.due.copper:
        return trainee.due.count
    return max(1, trainee.due.count * trainee.money // max(1, trainee.due.copper))


def summary(rows) -> str:
    """One sentence over the class walks of the last day, from the log rows.

    `rows` carry status and result (the module's JSON, as text or a dict).
    """
    walks = learned = spells = 0
    for row in rows or ():
        if not str(row.get("source") or "").startswith(SOURCE + ":"):
            continue
        if _int(row.get("age"), 0) > 24 * 60:
            continue  # read for a strand (stranded), not a walk of the day
        walks += 1
        result = row.get("result")
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except ValueError:
                result = {}
        taught = (result or {}).get("taught") or ()
        if str(row.get("status")) == "applied" and taught:
            learned += 1
            spells += len(taught)
    return (
        "%s %d class trainer walk(s) in the last day, %d bought spells, %d spell(s) learned"
        % (LOG_PREFIX, walks, learned, spells)
    )
