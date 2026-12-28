"""A guild mage carries raid seats to the raid's continent (#4748).

WHY THIS EXISTS. A raid cannot gather while most of one guild's seats stand
on the other continent, and the realm only lets two characters cross by boat
or zeppelin at once. A mage who has learned the faction's portal, and who
still has a rune, walks a party of seats to the inn on the continent they
are stuck on and opens the portal. The portal stands for about a minute and
closes when its mage leaves the map, so the party's leader is a passenger
and steps through first, the other passengers follow, and a mage who also
holds a seat steps through last.

THE PARTY COMES APART WHEN THE LEADER CROSSES. The worldserver's quest-party
poll treats a member who is out of the world as gone, and a portal crossing
takes the character out of the world. This module does not change that. When
the party is down after someone is already through, the ferry forms it once
more under the next passenger. It casts again only when a later click says
the portal object is gone, and only once, so a rune is not spent on a guess.
A second time the party ends, the ferry ends with it.

A mage who holds a seat, stands on the wrong continent and has nobody to
carry casts Teleport instead, with no party and no walk. A portal party is
preferred whenever one can form: the mage is not teleported away from seats
it could carry.

ONE FERRY PER GUILD. A ferry that fails waits half an hour. A ferry that
lands everybody does not. No row this module returns is a boat or a zeppelin.

HORDE, KALIMDOR TO THE EASTERN KINGDOMS. Portal: Undercity leaves from
Kalimdor and arrives in the Eastern Kingdoms, so a seat whose raid is on
Kalimdor, or who is not standing on Kalimdor, is not this ferry's to carry.
The meeting place is the innkeeper of that city (creature entry 6929 on map
1); the caller reads the spawn guid and passes it in. This module never
invents one.

PURE. Facts in, one action out, then a run the caller feeds with each row's
answer. No MySQL and no clock of its own: `now` is a fact.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, replace
from types import SimpleNamespace

import bonkers
import classic
import classparty
import jobs
import racespells
import raidroles

SOURCE = "raidferry"
ENV_SWITCH = "RAID_PORTAL_FERRY"

# Portal: Undercity and Teleport: Undercity. The levels are the trainer's:
# portal is taught at 40, teleport at 20. A portal eats a rune of portals
# (item 17032); a teleport eats a rune of teleportation (item 17031).
PORTAL_SPELL = 11418
TELEPORT_SPELL = 3563
RUNE_PORTALS = 17032
RUNE_TELEPORT = 17031
PORTAL_LEVEL = 40
TELEPORT_LEVEL = 20
MAGE_CLASS = 8

# Kalimdor, and the Eastern Kingdoms the portal opens onto. The meeting
# creature is Innkeeper Gryshka; the caller looks the spawn up by entry and
# map and passes the guid.
HORDE = bonkers.HORDE
MEETING_ENTRY = 6929
MEETING_MAP = 1
DEST_MAP = 0
LEVEL_CAP = classic.MAX_LEVEL

# A party is five. The mage is one of them, so at most four seats ride, and
# at most three of those sit beside the leader.
PARTY_MAX = 5
MAX_RIDERS = PARTY_MAX - 1
NEAR_YARDS = 100.0

# A failed ferry waits this long before the guild's next one. Success does
# not. The cycle the bridge sleeps is its own constant, not a switch.
FAIL_WAIT_SECONDS = 30 * 60
CYCLE_SECONDS = 60.0

# The words. FERRY is a portal party. TELEPORT is a mage crossing alone.
# NONE is the honest no-op.
FERRY = "ferry"
TELEPORT = "teleport"
NONE = "none"

# What a click's detail says, in the worldserver's own words.
NOT_IN_PARTY = "the character is not in the portal owner's party"
NO_PORTAL = "no portal stands within reach"
LEADER_FIRST = "the party leader crosses first"

# A family campaign the party gate refuses: a dungeon job, or a town run.
# Farm and craft are not that gate.
TOWN_HOLD = "town run"

# Verbs that spend one of the realm's two crossings. A ferry must not.
CROSSING_VERBS = ("cross-to-map", "ride")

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


def crosses(action) -> bool:
    """True when any row is a boat or a zeppelin crossing."""
    for row in action.rows or ():
        command = row[2] if len(row) > 2 else ""
        verb = str(command).split(" ", 1)[0]
        if verb in CROSSING_VERBS:
            return True
    return False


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


@dataclass(frozen=True)
class Action:
    """The pass's answer. `rows` are (target, kind, command) in write order.

    `passengers` is the leader first and never the mage. `click_order` is
    who must step through: the same passengers, then the mage last when the
    mage holds a seat. `hold` is who the caller keeps off every other errand
    until the ferry ends. `roster` is the passengers who cannot lead a
    reform, because the party gate refuses a roster member as leader.
    """

    word: str
    guild: str = ""
    mage: str = ""
    leader: str = ""
    passengers: tuple = ()
    click_order: tuple = ()
    rows: tuple = ()
    mage_holds_seat: bool = False
    why: str = ""
    hold: tuple = ()
    roster: tuple = ()


@dataclass(frozen=True)
class Ending:
    """How a ferry finished. `failed` is the half-hour wait. `disband` asks
    the caller to write party-disband; a teleport never does."""

    crossed: tuple
    missed: tuple
    failed: bool
    disband: bool
    leader: str
    log: str


@dataclass(frozen=True)
class Run:
    """A ferry under way. The caller writes `next_row` and feeds the answer."""

    guild: str
    word: str
    mage: str
    party_leader: str
    passengers: tuple
    click_order: tuple
    roster: tuple
    pending: tuple
    crossed: tuple = ()
    reformed: bool = False
    recast: bool = False
    party: bool = False
    awaiting_party: bool = False
    done: bool = False
    ending: Ending | None = None


def plan(facts: Facts) -> Action:
    """The next ferry for one guild, or NONE and the reason."""
    if str(facts.faction or "").strip().lower() != HORDE:
        return _none(facts, "this ferry is Horde only")
    if facts.running:
        return _none(facts, "a ferry already runs for this guild")
    if _cooling(facts):
        return _none(facts, "the last ferry failed and the wait has not passed")
    taken = frozenset(facts.taken or ())
    seats = _seats(facts)
    mages = [seat for seat in seats if not _portal_fault(seat, taken)]
    mages.sort(key=_mage_key)
    mage = mages[0] if mages else None
    riders = []
    if mage is not None:
        riders = [
            seat
            for seat in seats
            if seat.name != mage.name and not _rider_fault(seat, taken)
        ]
        riders.sort(key=_rider_key)
    leaders = [seat for seat in riders if not seat.on_roster]
    if mage is not None and leaders and facts.meeting_guid:
        return _ferry(facts, mage, leaders[0], riders)
    teleports = [seat for seat in seats if not _teleport_fault(seat, taken)]
    teleports.sort(key=_teleport_key)
    if teleports:
        return _teleport(facts, teleports[0])
    return _none(facts, _idle_why(facts, seats, taken, mage, riders, leaders))


def begin(action: Action) -> Run:
    """A run ready to write `action.rows`. The disband waits for the end."""
    rows = tuple(action.rows)
    if rows and rows[-1][1] == "guild" and rows[-1][2] == classparty.DISBAND:
        rows = rows[:-1]
    return Run(
        guild=action.guild,
        word=action.word,
        mage=action.mage,
        party_leader=action.leader,
        passengers=tuple(action.passengers),
        click_order=tuple(action.click_order),
        roster=tuple(action.roster),
        pending=rows,
    )


def next_row(run: Run):
    """The next (target, kind, command), or None when the run is waiting
    on a party read or has finished."""
    if run.done or run.awaiting_party or not run.pending:
        return None
    return run.pending[0]


def feed(run: Run, answer) -> Run:
    """Advance on one row's answer. A hard refusal ends the ferry."""
    if run.done:
        return run
    answer = answer or {}
    if answer.get("written") is False:
        why = str(answer.get("why") or "the row was not written")
        return _finish(run, why, True)
    if not run.pending:
        return _finish(run, "the ferry had no row to write", True)
    target, kind, command = run.pending[0]
    command = str(command)
    if kind == "job":
        if answer.get("arrived"):
            return replace(run, pending=run.pending[1:])
        why = str(answer.get("why") or "the meeting was missed")
        return _finish(run, why, True)
    if command.startswith(classparty.UP + " ") or command == classparty.UP:
        if answer.get("formed"):
            return replace(run, pending=run.pending[1:], party=True)
        why = str(answer.get("why") or "the invite was refused")
        return _finish(run, why, True)
    if kind == "cast":
        return _on_cast(run, answer)
    if command == USE_PORTAL:
        return _on_click(run, target, answer)
    return _finish(run, "the row was not a ferry order", True)


def note_party(run: Run, standing: bool) -> Run:
    """After a click landed, whether the party is still together.

    Standing: click the next person. Not standing, and someone is already
    through: reform once, or let a remaining mage click as the portal's
    owner. A second collapse ends the ferry.
    """
    if run.done or not run.awaiting_party:
        return run
    if standing:
        return replace(run, awaiting_party=False)
    return _on_party_down(run, "the party ended")


def party_stands(rows, leader: str, members, meeting_map: int) -> bool:
    """True when `leader` still stands on the meeting map at the head of
    `members`, and every other member's group points at the leader's guid."""
    by_name = {}
    for row in rows or ():
        name = str(row.get("name") or "")
        if name:
            by_name[name] = row
    lead = by_name.get(leader)
    if lead is None:
        return False
    if _as_int(lead.get("map_id"), -1) != int(meeting_map):
        return False
    guid = _as_int(lead.get("guid"), 0)
    if guid <= 0:
        return False
    if _as_int(lead.get("group_leader"), 0) not in (0, guid):
        return False
    for name in members:
        if name == leader:
            continue
        row = by_name.get(name)
        if row is None:
            return False
        if _as_int(row.get("map_id"), -1) != int(meeting_map):
            return False
        if _as_int(row.get("group_leader"), 0) != guid:
            return False
    return True


def party_watch(run: Run) -> tuple:
    """Who must still be in the party, the current leader first.

    The leader is included even after they have crossed, so a read can see
    that they have left the map.
    """
    names = []
    if run.party_leader:
        names.append(run.party_leader)
    for name in run.passengers:
        if name in run.crossed or name in names:
            continue
        names.append(name)
    if run.mage and run.mage not in run.crossed and run.mage not in names:
        names.append(run.mage)
    return tuple(names)


def abort(run: Run, why: str) -> Run:
    """End a ferry the caller could not finish. A finished run stays as it is."""
    if run.done:
        return run
    return _finish(run, why, True)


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
    return ""


def _portal_fault(seat: Seat, taken: frozenset) -> str:
    """Why `seat` cannot open the portal, or "" when they can."""
    if _as_int(seat.class_id) != MAGE_CLASS:
        return "not a mage"
    if not racespells.fits(PORTAL_SPELL, seat.race, seat.class_id):
        return "the mage's race cannot learn Portal: Undercity"
    if _as_int(seat.level) < PORTAL_LEVEL:
        return "the mage is below the level Portal: Undercity is taught"
    if PORTAL_SPELL not in _known(seat):
        return "the mage has not learned Portal: Undercity"
    if _as_int(seat.portal_runes) < 1:
        return "the mage has no rune of portals"
    fault = _free_fault(seat, taken)
    if fault:
        return fault
    if _as_int(seat.map_id) != MEETING_MAP:
        return "the mage stands off Kalimdor, where this portal leaves from"
    return ""


def _rider_fault(seat: Seat, taken: frozenset) -> str:
    """Why `seat` is not a passenger, or "" when they are."""
    if _as_int(seat.level) < LEVEL_CAP:
        return "a member below the cap is not a raid seat"
    if seat.raid_map is None:
        return "a member with no raid continent is not a raid seat"
    if _as_int(seat.raid_map) != DEST_MAP:
        return "a seat whose raid is on Kalimdor cannot be helped by Portal: Undercity"
    if _as_int(seat.map_id) == _as_int(seat.raid_map):
        return "a seat already stands on the raid's continent"
    if _as_int(seat.map_id) != MEETING_MAP:
        return "a seat stands off Kalimdor, where this portal leaves from"
    return _free_fault(seat, taken)


def _holds_seat(seat: Seat) -> bool:
    """A cap seat on Kalimdor whose raid is in the Eastern Kingdoms."""
    return not _rider_fault(seat, frozenset())


def _teleport_fault(seat: Seat, taken: frozenset) -> str:
    if _as_int(seat.class_id) != MAGE_CLASS:
        return "not a mage"
    fault = _rider_fault(seat, taken)
    if fault:
        return fault
    if not racespells.fits(TELEPORT_SPELL, seat.race, seat.class_id):
        return "the mage's race cannot learn Teleport: Undercity"
    if _as_int(seat.level) < TELEPORT_LEVEL:
        return "the mage is below the level Teleport: Undercity is taught"
    if TELEPORT_SPELL not in _known(seat):
        return "the mage has not learned Teleport: Undercity"
    if _as_int(seat.teleport_runes) < 1:
        return "the mage has no rune of teleportation"
    return ""


def _yards(seat: Seat) -> float:
    if seat.yards_from_meeting is None:
        return math.inf
    return float(seat.yards_from_meeting)


def _near(seat: Seat) -> bool:
    return seat.yards_from_meeting is not None and _yards(seat) <= NEAR_YARDS


def _priority_role(seat: Seat) -> bool:
    return str(seat.role or "") in (raidroles.SEAT_TANK, raidroles.SEAT_HEALER)


def _mage_key(seat: Seat):
    """Near and holding a seat weigh the same; closer wins; then the seat."""
    bonus = _near(seat) or _holds_seat(seat)
    return (0 if bonus else 1, _yards(seat), 0 if _holds_seat(seat) else 1, seat.name)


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


def _ferry(facts: Facts, mage: Seat, leader: Seat, riders: list) -> Action:
    others = [seat for seat in riders if seat.name != leader.name][: MAX_RIDERS - 1]
    passengers = (leader,) + tuple(others)
    holds = _holds_seat(mage)
    clicks = tuple(seat.name for seat in passengers)
    if holds:
        clicks = clicks + (mage.name,)
    helpers = tuple(seat.name for seat in others) + (mage.name,)
    spot = SimpleNamespace(guid=int(facts.meeting_guid))
    rows = [
        (seat.name, "job", classparty.meet_command(spot, facts.walk_cap))
        for seat in passengers + (mage,)
    ]
    rows.append((leader.name, "guild", classparty.up_command(helpers)))
    rows.append((mage.name, "cast", str(PORTAL_SPELL)))
    for name in clicks:
        rows.append((name, "quest", USE_PORTAL))
    rows.append((leader.name, "guild", classparty.DISBAND))
    roster = tuple(seat.name for seat in passengers if seat.on_roster)
    hold = tuple(seat.name for seat in passengers) + (mage.name,)
    return Action(
        word=FERRY,
        guild=facts.guild,
        mage=mage.name,
        leader=leader.name,
        passengers=tuple(seat.name for seat in passengers),
        click_order=clicks,
        rows=tuple(rows),
        mage_holds_seat=holds,
        why="%s opens the portal for %s" % (mage.name, ", ".join(clicks)),
        hold=hold,
        roster=roster,
    )


def _teleport(facts: Facts, mage: Seat) -> Action:
    return Action(
        word=TELEPORT,
        guild=facts.guild,
        mage=mage.name,
        click_order=(mage.name,),
        rows=((mage.name, "cast", str(TELEPORT_SPELL)),),
        mage_holds_seat=True,
        why="%s teleports alone: nobody else can ride this portal" % mage.name,
        hold=(mage.name,),
    )


def _idle_why(facts, seats, taken, mage, riders, leaders) -> str:
    if mage is not None and leaders and not facts.meeting_guid:
        return "the meeting place was not read"
    if mage is not None and riders and not leaders:
        return "nobody may lead: every seat stands on the roster"
    if mage is not None:
        others = [seat for seat in seats if seat.name != mage.name]
        if not others:
            return "no raid seat stands on Kalimdor off the raid's continent"
        others.sort(key=lambda seat: seat.name)
        return _rider_fault(others[0], taken) or (
            "no raid seat stands on Kalimdor off the raid's continent"
        )
    mages = [seat for seat in seats if _as_int(seat.class_id) == MAGE_CLASS]
    if not mages:
        return "no mage stands with this guild"
    mages.sort(key=lambda seat: seat.name)
    return _portal_fault(mages[0], taken) or "no mage can open the portal"


def _on_cast(run: Run, answer) -> Run:
    status = str(answer.get("status") or "").strip().lower()
    outcome = str(answer.get("outcome") or "").strip().lower()
    why = str(answer.get("why") or answer.get("detail") or "the cast was refused")
    if run.word == TELEPORT:
        if status == "applied" and outcome == "moved":
            return _succeed(replace(run, crossed=run.crossed + (run.mage,), pending=()))
        return _finish(run, why, True)
    if status == "applied" and outcome == "made":
        return replace(run, pending=run.pending[1:])
    return _finish(run, why, True)


def _on_click(run: Run, target: str, answer) -> Run:
    status = str(answer.get("status") or "").strip().lower()
    detail = str(answer.get("detail") or answer.get("why") or "")
    if LEADER_FIRST in detail:
        return _finish(run, detail or LEADER_FIRST, True)
    if NOT_IN_PARTY in detail:
        return _on_party_down(run, detail)
    if NO_PORTAL in detail:
        return _on_portal_gone(run, detail)
    if status == "applied":
        crossed = run.crossed + (target,)
        pending = run.pending[1:]
        stepped = replace(run, crossed=crossed, pending=pending)
        if _all_across(stepped):
            return _succeed(stepped)
        return replace(stepped, awaiting_party=True)
    return _finish(run, detail or "the portal click was refused", True)


def _on_party_down(run: Run, why: str) -> Run:
    if run.reformed:
        return _finish(run, "the party ended again after one reform", True)
    if not run.crossed:
        return _finish(run, why, True)
    remaining = [name for name in run.click_order if name not in run.crossed]
    if remaining == [run.mage]:
        return replace(run, awaiting_party=False, party=False)
    leader = _next_leader(run)
    if not leader:
        return _finish(run, "nobody left may lead the party", True)
    helpers = _reform_helpers(run, leader)
    if not helpers:
        return _finish(run, "nobody is left to form a party", True)
    row = (leader, "guild", classparty.up_command(helpers))
    return replace(
        run,
        party_leader=leader,
        pending=(row,) + tuple(run.pending),
        reformed=True,
        awaiting_party=False,
        party=False,
    )


def _on_portal_gone(run: Run, why: str) -> Run:
    if run.recast:
        return _finish(run, why or NO_PORTAL, True)
    cast = (run.mage, "cast", str(PORTAL_SPELL))
    return replace(
        run,
        pending=(cast,) + tuple(run.pending),
        recast=True,
        awaiting_party=False,
    )


def _next_leader(run: Run) -> str:
    blocked = set(run.roster)
    for name in run.passengers:
        if name == run.mage or name in run.crossed or name in blocked:
            continue
        return name
    return ""


def _reform_helpers(run: Run, leader: str) -> tuple:
    helpers = [
        name
        for name in run.passengers
        if name != leader and name not in run.crossed and name != run.mage
    ]
    if run.mage and run.mage != leader and run.mage not in run.crossed:
        helpers.append(run.mage)
    return tuple(helpers[: classparty.MAX_HELPERS])


def _all_across(run: Run) -> bool:
    return all(name in run.crossed for name in run.click_order)


def _succeed(run: Run) -> Run:
    return _finish(run, "", False)


def _finish(run: Run, why: str, failed: bool) -> Run:
    missed = []
    if failed:
        for name in run.click_order:
            if name not in run.crossed:
                missed.append((name, why or "the ferry ended before they crossed"))
    ending = Ending(
        crossed=tuple(run.crossed),
        missed=tuple(missed),
        failed=failed,
        disband=run.word == FERRY,
        leader=run.party_leader,
        log=_log_line(run.guild, run.crossed, missed),
    )
    return replace(run, done=True, awaiting_party=False, pending=(), ending=ending)


def _log_line(guild, crossed, missed) -> str:
    who = ", ".join(crossed) if crossed else "nobody"
    if not missed:
        return "raid ferry: %s: crossed %s" % (guild, who)
    left = ", ".join("%s (%s)" % (name, reason) for name, reason in missed)
    return "raid ferry: %s: crossed %s; did not cross %s" % (guild, who, left)


def _as_int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
