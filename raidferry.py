"""A guild mage carries raid seats to the raid's continent (#4748).

WHY THIS EXISTS. A raid cannot gather while most of one guild's seats stand
on the other continent, and the realm only lets two characters cross by boat
or zeppelin at once. A mage who has learned the faction's portal, and who
still has a rune, walks a party of seats to the inn on the continent they
are stuck on and opens the portal. The portal stands for about a minute and
closes when its mage leaves the map, so the party's leader is a passenger
and steps through first, the other passengers follow, and a mage who also
holds a seat steps through last.

ONE PORTAL, ONE MINUTE. A click takes some fifteen seconds to be answered, so
the clicks are not made one by one: the leader goes first, because the
worldserver refuses a follower while the party's leader stands on the portal's
map, and then everybody else clicks at once. A party stays together when its
leader crosses, unless the worldserver's party poll falls into the instant the
leader is between two maps. So nothing is guessed: the party is formed again
only when a click says there is none, and the portal is opened again only when
a click says there is none. Both are bounded.

NOBODY WAITS FOR EVERYBODY. The members walk at the same time. One who does
not arrive is left out, and the others go.

A mage who holds a seat, stands on the wrong continent and has nobody to
carry casts Teleport instead, with no party and no walk. A portal party is
preferred whenever one can form: the mage is not teleported away from seats
it could carry.

ONE FERRY PER GUILD. A ferry that carried nobody waits half an hour. No row
this module returns is a boat or a zeppelin.

KALIMDOR TO THE EASTERN KINGDOMS, ONE ROUTE A FACTION. The Horde meets at the
innkeeper of Orgrimmar and takes Portal: Undercity. The Alliance has no city
its members can all walk to on Kalimdor, so it meets at the innkeeper of
Gadgetzan, a neutral town, and takes Portal: Stormwind. A seat whose raid is
on Kalimdor, or who is not standing there, is not this ferry's to carry. The
caller reads the innkeeper's spawn and passes its guid in; this module never
invents one.

PURE. Facts in, one action out, then a run the caller feeds with the answers
of the rows it asked for. No MySQL and no clock of its own: `now` is a fact.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, replace
from types import SimpleNamespace

import bonkers
import classic
import classparty
import guildroute
import jobs
import racespells
import raidroles
import retrygate

SOURCE = "raidferry"
ENV_SWITCH = "RAID_PORTAL_FERRY"


@dataclass(frozen=True)
class Route:
    """One faction's way across: the portal, the same city's teleport, the
    teleport to the city they meet in (0 for none), and the innkeeper (creature
    entry on MEETING_MAP) they meet at."""

    portal: int
    teleport: int
    hop: int
    meeting_entry: int
    city: str


# The levels are the trainer's: a portal is taught at 40, a teleport at 20. A
# portal eats a rune of portals (item 17032); a teleport a rune of
# teleportation (item 17031).
HORDE = bonkers.HORDE
ALLIANCE = "alliance"
ROUTES = {
    HORDE: Route(11418, 3563, 3567, 6929, "Undercity"),
    ALLIANCE: Route(10059, 3561, 0, 7733, "Stormwind"),
}
# Map 530 (Silvermoon / Exodar) portal routes onto the Eastern Kingdoms (#4874).
OUTLAND_MAP = 530
MAP530_ROUTES = {
    HORDE: Route(11418, 3563, 32272, 16618, "Undercity"),
    ALLIANCE: Route(10059, 3561, 32271, 16739, "Stormwind"),
}
SPELLS = tuple(
    sorted(
        {
            spell
            for table in (ROUTES, MAP530_ROUTES)
            for route in table.values()
            for spell in (route.portal, route.teleport, route.hop)
            if spell
        }
    )
)
RUNE_PORTALS = 17032
RUNE_TELEPORT = 17031
PORTAL_LEVEL = 40
TELEPORT_LEVEL = 20
MAGE_CLASS = 8

# Kalimdor and map 530, and the Eastern Kingdoms the portals open onto.
MEETING_MAP = 1
MEETING_MAPS = (MEETING_MAP, OUTLAND_MAP)
ROUTES_BY_MAP = {MEETING_MAP: ROUTES, OUTLAND_MAP: MAP530_ROUTES}
DEST_MAP = 0
LEVEL_CAP = classic.MAX_LEVEL

# A party is five. The mage is one of them, so at most four seats ride, and
# at most three of those sit beside the leader.
PARTY_MAX = 5
MAX_RIDERS = PARTY_MAX - 1

# Beyond this a mage who can teleports to the meeting city before it walks to
# the inn. Up to it a walk needs none of the realm's few far walk turns.
SHORT_WALK_YARDS = 600.0
# A ferry for one is not worth a rune and the mage's time: the boat takes one.
MIN_CROSSING = 2

# A ferry that carried nobody waits this long before the guild's next one.
FAIL_WAIT_SECONDS = 30 * 60
CYCLE_SECONDS = 60.0
# How long the first to arrive wait for the rest. After it the ferry goes with
# whoever stands at the inn, as soon as that is a party. It is well inside the
# time a walker is held at the inn (classparty.MEET_STAY_SECONDS).
GATHER_SECONDS = 15 * 60
# The bounds of one ferry: portals opened, invites asked, a leader's clicks,
# and times the others click.
MAX_CASTS = 3
MAX_INVITES = 6
MAX_LEADS = 3
MAX_RESTS = 4
# A moment for a fight to end before the same thing is asked again.
RETRY_SECONDS = 10.0
# How often a member that is busy for the moment is asked again to come to the
# inn. It is asked for no longer than the first to arrive wait: GATHER_SECONDS.
BUSY_SECONDS = 30.0
# The refusals that end by themselves, in the worldserver's own words. Nothing
# the bridge can read says that a character is on a flight.
PASSING = (
    "on a flight path",
    "in flight",
    "in combat",
    "held by another verb",
    "is moving",
    "already casting",
    "on a transport",
    "a walk is already under way",
)
# A far walk that came less than this nearer in all its time stands where no
# road leads out, a ledge or a mountain top.
STRANDED_YARDS = 50.0
# A seat that died this often within the hour, alone and in the zone it stands
# in, while the ferry could not fetch it, uses its own hearthstone (dies_waiting).
DYING_DEATHS = 2
DYING_GAP_MINUTES = 10
# What a member must carry for the worldserver to offer its far walk a flight.
FLY_COMMAND = "nc +new rpg"
# The walk goes out after this long, also when that order has no answer yet.
FLY_SECONDS = 30.0

# The words. FERRY is a portal party. TELEPORT is a mage crossing alone.
# NONE is the honest no-op.
FERRY = "ferry"
TELEPORT = "teleport"
NONE = "none"

# What a click's detail says, in the worldserver's own words.
NOT_IN_PARTY = "the character is not in the portal owner's party"
NO_PORTAL = "no portal stands within reach"
# A family campaign the party gate refuses: a dungeon job, or a town run.
# Farm and craft are not that gate.
TOWN_HOLD = "town run"

USE_PORTAL = "use-portal"


def enabled(environ=None) -> bool:
    """On unless RAID_PORTAL_FERRY is 0, off, false or no."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def campaign_armed(job) -> bool:
    """Whether a roster job arms the family-campaign party gate.

    The worldserver refuses a party while a family member's job is a dungeon
    or a town run. Farm and craft do not.
    """
    text = str(job or "").strip().lower()
    return text == TOWN_HOLD or jobs.is_dungeon_job(text)


@dataclass(frozen=True)
class Seat:
    """One guild member as the caller read them this pass."""

    name: str
    guild: str = ""
    faction: str = ""
    race: int = 0
    class_id: int = 0
    level: int = 0
    map_id: int = 0
    x: float = 0.0
    y: float = 0.0
    raid_map: int | None = None
    online: bool = True
    alive: bool = True
    in_combat: bool = False
    grouped: bool = False
    follows: bool = False
    on_roster: bool = False
    family_campaign: bool = False
    spells: tuple = ()
    portal_runes: int = 0
    teleport_runes: int = 0
    role: str = ""
    yards_from_meeting: float | None = None
    busy: bool = False
    class_quest_away: bool = False


@dataclass(frozen=True)
class Facts:
    """One guild, this pass. `now` and `failed_at` are the caller's clock."""

    guild: str
    faction: str
    now: float
    seats: tuple = ()
    meeting_guid: int | None = None
    walk_cap: float = 0
    running: bool = False
    failed_at: float | None = None
    taken: tuple = ()
    meeting_map: int = MEETING_MAP


@dataclass(frozen=True)
class Action:
    """The pass's answer.

    `passengers` never names the mage. `walks` is (name, command) for everyone
    who has to stand at the inn. `hop` says the mage teleports to the meeting
    city before its walk. `mage_crosses` is a mage that holds a seat and so
    clicks last. `hold` is who the caller keeps off every other errand until
    the ferry ends. `roster` is the passengers the party gate refuses as
    leader. `runes` is how many portals the mage can open.
    """

    word: str
    guild: str = ""
    mage: str = ""
    passengers: tuple = ()
    walks: tuple = ()
    hop: bool = False
    mage_crosses: bool = False
    why: str = ""
    hold: tuple = ()
    roster: tuple = ()
    runes: int = 0
    route: Route | None = None


@dataclass(frozen=True)
class Ending:
    """How a ferry finished. `failed` is a ferry that carried nobody, and is
    the half-hour wait. `disband` asks the caller to write party-disband."""

    crossed: tuple
    missed: tuple
    failed: bool
    disband: bool
    leader: str
    log: str


# What the run asks for next. WALK is the caller's to do (it follows the walks
# and takes the far walk turns); the others are rows from `next_rows`.
WALK = "walk"
FORM = "form"
CAST = "cast"
LEAD = "lead"
REST = "rest"
MAGE = "mage"
SOLO = "solo"
DONE = "done"


@dataclass(frozen=True)
class Run:
    """A ferry under way. `waiting` is the passengers still to cross, in the
    order they may lead; `pause` is how long to wait before the next rows."""

    action: Action
    phase: str
    waiting: tuple = ()
    leader: str = ""
    crossed: tuple = ()
    missed: tuple = ()
    party: bool = False
    portal: bool = False
    casts: int = 0
    invites: int = 0
    leads: int = 0
    rests: int = 0
    pause: float = 0.0
    said: str = ""
    ending: Ending | None = None

    @property
    def done(self) -> bool:
        return self.phase == DONE


def plan(facts: Facts) -> Action:
    """The next ferry for one guild, or NONE and the reason."""
    route = _route(facts)
    if route is None:
        return _none(facts, "no portal route is known for this faction")
    if facts.running:
        return _none(facts, "a ferry already runs for this guild")
    if _cooling(facts):
        return _none(facts, "the last ferry failed and the wait has not passed")
    taken = frozenset(facts.taken or ())
    seats = _seats(facts)
    meet_map = int(facts.meeting_map)
    mages = [seat for seat in seats if not _portal_fault(seat, taken, route, meet_map)]
    mages.sort(key=lambda seat: _mage_key(seat, route, meet_map))
    mage = mages[0] if mages else None
    riders = []
    if mage is not None:
        riders = [
            seat
            for seat in seats
            if seat.name != mage.name and not _rider_fault(seat, taken, route, meet_map)
        ]
        riders.sort(key=_rider_key)
    leaders = [seat for seat in riders if not seat.on_roster]
    if mage is not None and leaders and facts.meeting_guid:
        if (
            len(riders[:MAX_RIDERS]) + _holds_seat(mage, route, meet_map)
            >= MIN_CROSSING
        ):
            return _ferry(facts, mage, leaders[0], riders)
    teleports = [
        seat
        for seat in seats
        if not _teleport_fault(seat, taken, route, meet_map)
        and not _needed(seat, seats, route, meet_map)
    ]
    teleports.sort(key=_teleport_key)
    if teleports:
        return _teleport(facts, teleports[0])
    return _none(facts, _idle_why(facts, seats, taken, mage, riders, leaders))


def begin(action: Action) -> Run:
    """The run of a planned ferry, before its first row."""
    if action.word == TELEPORT:
        return Run(action=action, phase=SOLO)
    return Run(action=action, phase=WALK, waiting=tuple(action.passengers))


def next_rows(run: Run) -> tuple:
    """The (name, kind, command) rows to write now, all at the same time.
    Empty while the members walk and when the run is done."""
    mage = run.action.mage
    if run.phase == FORM:
        others = [name for name in run.waiting if name != run.leader]
        helpers = tuple(others[: classparty.MAX_HELPERS - 1]) + (mage,)
        return ((run.leader, "guild", classparty.up_command(helpers)),)
    if run.phase == CAST:
        return ((mage, "cast", str(run.action.route.portal)),)
    if run.phase == SOLO:
        return ((mage, "cast", str(run.action.route.teleport)),)
    if run.phase == LEAD:
        return ((run.leader, "quest", USE_PORTAL),)
    if run.phase == REST:
        return tuple((name, "quest", USE_PORTAL) for name in run.waiting)
    if run.phase == MAGE:
        return ((mage, "quest", USE_PORTAL),)
    return ()


def passes(why) -> bool:
    """Whether a refused walk or teleport is worth asking again in a moment."""
    text = str(why or "")
    return any(words in text for words in PASSING)


def far(command) -> bool:
    """Whether a walk to the inn is a far one, which may take a flight."""
    return " max:" in str(command or "")


def stranded(answer) -> bool:
    """Whether the worldserver's answer to a walk says that the member could not
    leave the spot it stood on, far from the inn. An answer without both
    distances says nothing."""
    if not isinstance(answer, dict) or answer.get("outcome") != "stalled":
        return False
    try:
        start = float(answer["start_yards"])
        now = float(answer["yards_now"])
    except (KeyError, TypeError, ValueError):
        return False
    return start > SHORT_WALK_YARDS and start - now < STRANDED_YARDS


def waits_alive(words) -> bool:
    """Whether a walk was refused to a member that stands alive where it is: the
    worldserver holds it (after a spirit healer it does so for minutes), or has
    no far walk free. Of a dead or fighting member it says so instead."""
    said = str(words or "")
    return guildroute.HELD_WORDS in said or guildroute.refused_far_full(said)


def dies_waiting(zone, home_zone, deaths, hearths) -> bool:
    """Whether a member the ferry cannot fetch keeps dying where it stands, and
    its hearthstone leads off that ground (#3844).

    `deaths` is zone -> its lone deaths there in the last hour, `hearths` the
    (minutes ago, status) of its hearth rows in that hour: none that was not
    refused, and none at all in the last DYING_GAP_MINUTES."""
    try:
        here, home = int(zone or 0), int(home_zone or 0)
    except (TypeError, ValueError):
        return False
    if not here or not home or here == home:
        return False
    if int((deaths or {}).get(here, 0)) < DYING_DEATHS:
        return False
    return all(
        status in retrygate.FAILED and int(age) >= DYING_GAP_MINUTES
        for age, status in hearths or ()
    )


def may_leave(action: Action, arrived) -> bool:
    """Whether those who stand at the inn are a party worth a portal: the mage,
    somebody who may lead, and MIN_CROSSING who cross."""
    here = [name for name in action.passengers if name in arrived]
    return (
        action.mage in arrived
        and any(name not in action.roster for name in here)
        and len(here) + action.mage_crosses >= MIN_CROSSING
    )


def gathered(run: Run, arrived, missed) -> Run:
    """The walks are over: go with `arrived`; `missed` is name -> why."""
    for name in run.action.passengers:
        if name not in arrived:
            run = _drop(run, name, missed.get(name) or "still on the way")
    if run.action.mage not in arrived:
        why = missed.get(run.action.mage) or "still on the way"
        return _finish(run, "%s: %s" % (run.action.mage, why))
    return _onward(run)


def feed(run: Run, answers: dict) -> Run:
    """Advance on the answers of the rows of `next_rows`, by name. An answer
    is status, detail and, for a cast, outcome; for an invite, formed, why
    and helper (the one member the refusal names)."""
    run = replace(run, pause=0.0)
    if run.phase == FORM:
        return _fed_form(run, answers.get(run.leader) or {})
    if run.phase in (CAST, SOLO):
        return _fed_cast(run, answers.get(run.action.mage) or {})
    if run.phase == LEAD:
        return _fed_lead(run, answers.get(run.leader) or {})
    if run.phase == REST:
        return _fed_rest(run, answers)
    if run.phase == MAGE:
        return _fed_mage(run, answers.get(run.action.mage) or {})
    return run


def abort(run: Run, why: str) -> Run:
    """End a run the caller could not finish. A finished one stays as it is."""
    return run if run.done else _finish(run, why)


def _route(facts: Facts) -> Route | None:
    routes = ROUTES_BY_MAP.get(int(facts.meeting_map), ())
    if not routes:
        return None
    return routes.get(str(facts.faction or "").strip().lower())


def _none(facts: Facts, why: str) -> Action:
    return Action(word=NONE, guild=facts.guild, why=why)


def _cooling(facts: Facts) -> bool:
    if facts.failed_at is None:
        return False
    return (float(facts.now) - float(facts.failed_at)) < FAIL_WAIT_SECONDS


def _seats(facts: Facts) -> tuple:
    return tuple(
        seat
        for seat in facts.seats or ()
        if not seat.guild or seat.guild == facts.guild
    )


def _known(seat: Seat) -> set:
    found = set()
    for spell in seat.spells or ():
        found.add(_as_int(spell, -1))
    found.discard(-1)
    return found


def _free_fault(seat: Seat, taken: frozenset) -> str:
    if seat.name in taken or seat.busy:
        return "the character is already held"
    if not seat.online:
        return "the character is offline"
    if not seat.alive:
        return "the character is dead"
    if seat.in_combat:
        return "the character is in combat"
    if seat.grouped:
        return "the character is already in a group"
    if seat.follows:
        return "the character is following someone"
    if seat.family_campaign:
        return "a family campaign is armed"
    if seat.class_quest_away:
        return "the character is away on a class quest"
    return ""


def _portal_fault(
    seat: Seat, taken: frozenset, route: Route, meeting_map: int = MEETING_MAP
) -> str:
    """Why `seat` cannot open the portal, or "" when they can."""
    if _as_int(seat.class_id) != MAGE_CLASS:
        return "not a mage"
    if not racespells.fits(route.portal, seat.race, seat.class_id):
        return "the mage's race cannot learn Portal: %s" % route.city
    if _as_int(seat.level) < PORTAL_LEVEL:
        return "the mage is below the level Portal: %s is taught" % route.city
    if route.portal not in _known(seat):
        return "the mage has not learned Portal: %s" % route.city
    if _as_int(seat.portal_runes) < 1:
        return "the mage has no rune of portals"
    fault = _free_fault(seat, taken)
    if fault:
        return fault
    if _as_int(seat.map_id) != meeting_map:
        where = "Kalimdor" if meeting_map == MEETING_MAP else f"map {meeting_map}"
        return f"the mage stands off {where}, where this portal leaves from"
    return ""


def _opens(seat: Seat, route: Route) -> bool:
    """The mage knows the portal and has a rune for it, wherever it stands."""
    return route.portal in _known(seat) and _as_int(seat.portal_runes) > 0


def _rider_fault(
    seat: Seat, taken: frozenset, route: Route, meeting_map: int = MEETING_MAP
) -> str:
    """Why `seat` is not a passenger, or "" when they are."""
    if _as_int(seat.level) < LEVEL_CAP:
        return "a member below the cap is not a raid seat"
    if seat.raid_map is None:
        return "a member with no raid continent is not a raid seat"
    if _as_int(seat.raid_map) != DEST_MAP:
        return (
            "a seat whose raid is on Kalimdor cannot be helped by Portal: %s"
            % route.city
        )
    if _as_int(seat.map_id) == _as_int(seat.raid_map):
        return "a seat already stands on the raid's continent"
    if _as_int(seat.map_id) != meeting_map:
        where = "Kalimdor" if meeting_map == MEETING_MAP else f"map {meeting_map}"
        return f"a seat stands off {where}, where this portal leaves from"
    return _free_fault(seat, taken)


def _holds_seat(seat: Seat, route: Route, meeting_map: int = MEETING_MAP) -> bool:
    """A cap seat on `meeting_map` whose raid is in the Eastern Kingdoms."""
    return not _rider_fault(seat, frozenset(), route, meeting_map)


def _teleport_fault(
    seat: Seat, taken: frozenset, route: Route, meeting_map: int = MEETING_MAP
) -> str:
    if _as_int(seat.class_id) != MAGE_CLASS:
        return "not a mage"
    fault = _rider_fault(seat, taken, route, meeting_map)
    if fault:
        return fault
    if not racespells.fits(route.teleport, seat.race, seat.class_id):
        return "the mage's race cannot learn Teleport: %s" % route.city
    if _as_int(seat.level) < TELEPORT_LEVEL:
        return "the mage is below the level Teleport: %s is taught" % route.city
    if route.teleport not in _known(seat):
        return "the mage has not learned Teleport: %s" % route.city
    if _as_int(seat.teleport_runes) < 1:
        return "the mage has no rune of teleportation"
    return ""


def _mage_yards(seat: Seat, route: Route) -> float:
    """How far the mage is from the inn, a mage that teleports there being near."""
    return min(_yards(seat), SHORT_WALK_YARDS) if _hops(seat, route) else _yards(seat)


def _yards(seat: Seat) -> float:
    if seat.yards_from_meeting is None:
        return math.inf
    return float(seat.yards_from_meeting)


def _near(seat: Seat) -> bool:
    return _yards(seat) <= SHORT_WALK_YARDS


def _priority_role(seat: Seat) -> bool:
    return str(seat.role or "") in (raidroles.SEAT_TANK, raidroles.SEAT_HEALER)


def _mage_key(seat: Seat, route: Route, meeting_map: int = MEETING_MAP):
    """Near and holding a seat weigh the same; closer wins; then the seat."""
    bonus = _near(seat) or _holds_seat(seat, route, meeting_map)
    seated = 0 if _holds_seat(seat, route, meeting_map) else 1
    return (0 if bonus else 1, _mage_yards(seat, route), seated, seat.name)


def _rider_key(seat: Seat):
    """Close and a healer or tank weigh the same; closer wins; then the role."""
    bonus = _near(seat) or _priority_role(seat)
    return (
        0 if bonus else 1,
        _yards(seat),
        0 if _priority_role(seat) else 1,
        seat.name,
    )


def _teleport_key(seat: Seat):
    return (_yards(seat), seat.name)


def _needed(
    seat: Seat, seats: tuple, route: Route, meeting_map: int = MEETING_MAP
) -> bool:
    """A mage that can open the portal stays while another seat still stands on
    this continent, also one that is busy this minute: it can ride later."""
    return _opens(seat, route) and any(
        other.name != seat.name
        and other.raid_map == DEST_MAP
        and _as_int(other.map_id) == meeting_map
        and not other.class_quest_away
        for other in seats
    )


def _hops(seat: Seat, route: Route) -> bool:
    """The mage stands far from the inn and can teleport to its city. One rune
    is kept for a mage that may have to cross by its own teleport."""
    return (
        route.hop > 0
        and _yards(seat) > SHORT_WALK_YARDS
        and route.hop in _known(seat)
        and racespells.fits(route.hop, seat.race, seat.class_id)
        and _as_int(seat.teleport_runes) >= 2
    )


def _walk_command(seat: Seat, facts: Facts, hops: bool) -> str:
    """The walk to the inn, at the near cap when it is short: that takes none
    of the realm's far walk turns."""
    near = hops or _yards(seat) <= SHORT_WALK_YARDS
    cap = guildroute.TRAINER_WALK_YARDS if near else facts.walk_cap
    spot = SimpleNamespace(guid=int(facts.meeting_guid))
    return classparty.meet_command(spot, cap)


def _ferry(facts: Facts, mage: Seat, leader: Seat, riders: list) -> Action:
    route = _route(facts)
    others = [seat for seat in riders if seat.name != leader.name][: MAX_RIDERS - 1]
    seats = (leader, *others)
    names = tuple(seat.name for seat in seats)
    hops = _hops(mage, route)
    walks = [(seat.name, _walk_command(seat, facts, False)) for seat in seats]
    walks.append((mage.name, _walk_command(mage, facts, hops)))
    return Action(
        word=FERRY,
        guild=facts.guild,
        mage=mage.name,
        passengers=names,
        walks=tuple(walks),
        hop=hops,
        mage_crosses=_holds_seat(mage, route),
        why="%s opens the portal for %s" % (mage.name, ", ".join(names)),
        hold=(*names, mage.name),
        roster=tuple(seat.name for seat in seats if seat.on_roster),
        runes=_as_int(mage.portal_runes),
        route=route,
    )


def _teleport(facts: Facts, mage: Seat) -> Action:
    return Action(
        word=TELEPORT,
        guild=facts.guild,
        mage=mage.name,
        mage_crosses=True,
        why="%s teleports alone: no party can form" % mage.name,
        hold=(mage.name,),
        route=_route(facts),
    )


def _idle_why(facts, seats, taken, mage, riders, leaders) -> str:
    route = _route(facts)
    if mage is not None and leaders and not facts.meeting_guid:
        return "the meeting place was not read"
    if mage is not None and riders and not leaders:
        return "nobody may lead: every seat stands on the roster"
    if mage is not None and riders:
        return "one seat alone is not worth a portal"
    if mage is not None:
        others = [seat for seat in seats if seat.name != mage.name]
        if not others:
            return "no raid seat stands on Kalimdor off the raid's continent"
        others.sort(key=lambda seat: seat.name)
        return _rider_fault(others[0], taken, route) or (
            "no raid seat stands on Kalimdor off the raid's continent"
        )
    mages = [seat for seat in seats if _as_int(seat.class_id) == MAGE_CLASS]
    if not mages:
        return "no mage stands with this guild"
    # Of several mages, one that could open the portal but for what holds it now
    # says more than one that never learned it or has no rune.
    mages.sort(key=lambda seat: (not _opens(seat, route), seat.name))
    fault = _portal_fault(mages[0], taken, route)
    return "%s: %s" % (mages[0].name, fault) if fault else "no mage can open the portal"


def _onward(run: Run) -> Run:
    """The next phase from what is known: who waits, party, portal."""
    if run.waiting:
        if not run.party:
            leader = next(
                (name for name in run.waiting if name not in run.action.roster), ""
            )
            if not leader:
                return _finish(run, "nobody left may lead the party")
            if run.invites >= MAX_INVITES:
                return _finish(run, run.said or "the party did not form")
            return replace(run, phase=FORM, leader=leader)
        if not run.portal:
            return _open(run)
        return replace(run, phase=LEAD if run.leader in run.waiting else REST)
    if not run.action.mage_crosses or run.action.mage in run.crossed:
        return _finish(run, "")
    if not run.crossed and not run.portal:
        return _finish(run, "no passenger is left to carry")
    return replace(run, phase=MAGE) if run.portal else _open(run)


def _open(run: Run) -> Run:
    """Cast the portal, inside the ferry's bound and the mage's runes."""
    if run.casts >= min(MAX_CASTS, run.action.runes):
        return _finish(run, run.said or NO_PORTAL)
    return replace(run, phase=CAST)


def _drop(run: Run, name: str, why: str) -> Run:
    """`name` does not cross with this ferry."""
    return replace(
        run,
        waiting=tuple(one for one in run.waiting if one != name),
        missed=(*run.missed, (name, why)),
    )


def _said(answer) -> str:
    return str(answer.get("detail") or answer.get("why") or "")


def _applied(answer) -> bool:
    return str(answer.get("status") or "").strip().lower() == "applied"


def _fed_form(run: Run, answer) -> Run:
    run = replace(run, invites=run.invites + 1)
    if answer.get("formed"):
        return _onward(replace(run, party=True))
    why = str(answer.get("why") or "the invite was refused")
    run = replace(run, said=why)
    if "in combat" in why:
        return _onward(replace(run, pause=RETRY_SECONDS))
    named = str(answer.get("helper") or "")
    if named in run.waiting:
        return _onward(_drop(run, named, why))
    return _finish(run, why)


def _fed_cast(run: Run, answer) -> Run:
    outcome = str(answer.get("outcome") or "").strip().lower()
    why = _said(answer) or "the cast was not answered"
    if run.phase == SOLO:
        if _applied(answer) and outcome == "moved":
            return _finish(replace(run, crossed=(run.action.mage,)), "")
        run = replace(run, casts=run.casts + 1)
        if passes(why) and run.casts < MAX_CASTS:
            return replace(run, said=why, pause=RETRY_SECONDS)
        return _finish(run, why)
    run = replace(run, casts=run.casts + 1)
    if _applied(answer) and outcome == "made":
        return _onward(replace(run, portal=True))
    # A fight, a step or a cast still running ends by itself, and the casts are
    # bounded, so a refusal is asked again after a moment.
    return _onward(replace(run, said=why, pause=RETRY_SECONDS))


def _after_refusal(run: Run, said) -> Run:
    """What the refusals of one round of clicks say of party and portal."""
    if any(NOT_IN_PARTY in why for why in said):
        run = replace(run, party=False)
    if any(NO_PORTAL in why for why in said):
        run = replace(run, portal=False)
    return replace(run, said=said[-1] if said else run.said)


def _fed_lead(run: Run, answer) -> Run:
    if _applied(answer):
        return _onward(_cross(run, run.leader))
    run = replace(run, leads=run.leads + 1)
    run = _after_refusal(run, (_said(answer) or "the click was not answered",))
    if run.leads >= MAX_LEADS:
        return _finish(run, run.said)
    return _onward(run)


def _fed_rest(run: Run, answers) -> Run:
    said = []
    for name in run.waiting:
        answer = answers.get(name) or {}
        if _applied(answer):
            run = _cross(run, name)
        else:
            said.append(_said(answer) or "the click was not answered")
    run = _after_refusal(replace(run, rests=run.rests + 1), tuple(said))
    if run.waiting and run.rests >= MAX_RESTS:
        return _finish(run, run.said)
    return _onward(run)


def _fed_mage(run: Run, answer) -> Run:
    if _applied(answer):
        return _finish(_cross(run, run.action.mage), "")
    run = replace(run, rests=run.rests + 1)
    run = _after_refusal(run, (_said(answer) or "the click was not answered",))
    if run.rests >= MAX_RESTS:
        return _finish(run, run.said)
    return _onward(run)


def _cross(run: Run, name: str) -> Run:
    return replace(
        run,
        crossed=(*run.crossed, name),
        waiting=tuple(one for one in run.waiting if one != name),
    )


def _finish(run: Run, why: str) -> Run:
    """The end. Whoever still waits did not cross, and `why` is said of them."""
    left = list(run.waiting)
    mage = run.action.mage
    if run.action.mage_crosses and mage not in run.crossed:
        left.append(mage)
    missed = (*run.missed, *((name, why or "the ferry ended") for name in left))
    ending = Ending(
        crossed=run.crossed,
        missed=missed,
        failed=not run.crossed,
        disband=bool(run.leader),
        leader=run.leader,
        log=_log_line(run.action.guild, run.crossed, missed, why),
    )
    return replace(run, phase=DONE, pause=0.0, ending=ending)


def _log_line(guild, crossed, missed, why) -> str:
    who = ", ".join(crossed) if crossed else "nobody"
    line = "raid ferry: %s: crossed %s" % (guild, who)
    if missed:
        line += "; did not cross %s" % ", ".join("%s (%s)" % one for one in missed)
    if why and all(why != said for _name, said in missed):
        line += " (%s)" % why
    return line


def _as_int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
