"""The guild hand-over rows (#174): how they are keyed, and what the Bags page says.

WHO GETS A GUILDMATE'S LOOT IS NOT DECIDED HERE. `gear.rank_receivers`,
`gear.route_plan` and `gear.route_deliverable` decide it, through
`bag_pressure`'s adapters, because gear.py is the one opinion about what is
an upgrade and bag_pressure is the one place rows become its shapes. This
module owns only the two ends of the row the bridge writes:

    source   "guildroute:<gain>" on every overseer_command row the pass
             writes, so its retry window and the Bags page find its rows and
             the page can say why the item moved without a second table.
    view     one sentence per recent row, for the Bags tab.

And one decision of its own (#185): which holder to WALK to a mailbox so a
route that is waiting on one can be posted. `plan_mail_runs` below.

PURE MODULE: no MySQL and no clock. Times are passed in.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, replace

import classic
import classquest
import dungeonplan
import travel

SOURCE = "guildroute"

# The verb a posted hand-over is written with (kind='mail'), and the only two
# kinds a hand-over row may carry: a trade between two characters standing
# together, or a letter. Never 'give', which moves an item across any distance.
MAIL = "mail"
VERBS = ("trade", MAIL)

VIEW_LABEL = "guild hand-overs"
VIEW_INDEX = "04"
VIEW_EMPTY = (
    "Nothing handed over across the guild lately. A guildmate's item moves "
    "only by a trade when the two are together, or by post from a mailbox."
)

_ITEM_GUID = re.compile(r"(?:^|\s)(?:guid|item):(\d+)")
_STATUS_WORDS = {
    "pending": "waiting for the world",
    "claimed": "under way",
    "delivered": "done",
}


# The gain a hand-over carries when the wearer's slot is empty or holds a piece
# the scorer prices at nothing for it: no ratio exists, and it outranks every
# one. It sits far above any real percentage and is worded, never added up.
EMPTY_SLOT_GAIN = 100000


def settled(routes, wears) -> tuple:
    """(routes, notes): each hand-over goes to the first ranked member whose own
    bot would put the piece on (#3731).

    `wears(name, guid)` answers that. A piece nobody ranked would wear stays
    with its holder: handed over, it would only fill the receiver's bags."""
    kept, notes = [], []
    for route in routes:
        options = [
            replace(option, alternates=())
            for option in (route,) + tuple(route.alternates)
            if wears(option.taker, option.guid)
        ]
        if options:
            kept.append(replace(options[0], alternates=tuple(options[1:])))
        else:
            notes.append(
                "%s stays with %s: %s would not put it on"
                % (route.name, route.holder, route.taker)
            )
    return tuple(kept), tuple(notes)


def gain_words(gain) -> str:
    """How a gain reads in a log line: item levels, or the empty or dead slot."""
    if int(gain) >= EMPTY_SLOT_GAIN:
        return "an empty or dead slot"
    return "+%d item levels" % int(gain)


def source_for(gain) -> str:
    """The `source` a hand-over row is written with."""
    return "%s:%d" % (SOURCE, max(0, int(gain)))


def gain_of(source) -> int:
    """The gain a row's `source` carries, 0 when it carries none."""
    text = str(source or "")
    if not text.startswith(SOURCE + ":"):
        return 0
    tail = text[len(SOURCE) + 1 :]
    return int(tail) if tail.isdigit() else 0


def guid_of(command) -> int:
    """The item_instance guid a trade or mail command names, 0 for none."""
    match = _ITEM_GUID.search(str(command or ""))
    return int(match.group(1)) if match else 0


def view(rows, item_names=None) -> dict:
    """One sentence per hand-over row, in the order given, for the Bags page.

    `rows` are overseer_command rows this pass wrote (target_name, target_arg,
    kind, command, status, detail, source). `item_names` maps item guid to the
    item's name, read by the caller; a guid it does not know is named by
    number rather than dropped. A delivered letter is POSTED, not received:
    the receiver still has to reach a mailbox, and the page says so.
    """
    names = dict(item_names or {})
    lines = []
    for row in rows or ():
        guid = guid_of(row.get("command"))
        item = names.get(guid) or ("item %d" % guid if guid else "an item")
        posted = row.get("kind") == MAIL
        status = str(row.get("status") or "")
        if status == "delivered" and posted:
            outcome = "posted, waiting at the mailbox"
        elif status == "error":
            outcome = "refused: %s" % (row.get("detail") or "no reason given")
        else:
            outcome = _STATUS_WORDS.get(status, status or "unknown")
        lines.append(
            "%s to %s: %s %s, %s - %s"
            % (
                row.get("target_name") or "?",
                row.get("target_arg") or "?",
                item,
                "by post" if posted else "by trade",
                gain_words(gain_of(row.get("source"))),
                outcome,
            )
        )
    return {
        "index": VIEW_INDEX,
        "label": VIEW_LABEL,
        "lines": lines,
        "empty": VIEW_EMPTY,
    }


# ---------------------------------------------------------------------------
# THE MAIL RUN (#185)
#
# A route waits when the holder is beside no receiver and at no mailbox. On
# the dev realm that was every one of 59 routes. A player in that position
# walks to the nearest mailbox and posts the item; this is that walk, and
# nothing else. It is never a `give`: when no walk is possible the item stays
# where it is and one note says why.
#
# WHO CAN BE WALKED, AND HOW. A roster family's LEADER, the one carrying
# `new rpg`, is walked through `overseer_roster.travel_npc` by the town slot's
# ground aim. A guild bot OFF the roster is walked by the module's own
# `kind='mail'` `walk-to-mailbox` row (quadseven/mod-overseer#570): the row
# reads 'verifying' while the bot walks, 'applied' with `reached` when it
# stands at the box (held there MAIL_WALK_HOLD_SECONDS), 'unchanged' when the
# walk timed out, stalled or the ground refused, and 'error' otherwise. The
# `send` row is written from the same bot as soon as the walk reads 'applied'
# (see `judge_walk`). A worldserver older than #570 answers the row as a
# malformed mail command; that is read as "cannot walk bots here yet", and
# the pass backs off for WALK_UNSUPPORTED_SECONDS instead of asking again.
# A roster member who is not its family's leader is not walked at all.
#
# THE BOUNDS. One run per holder at a time. The nearest mailbox on the
# holder's own map, and only within MAIL_RUN_YARDS. At most MAIL_RUNS_PER_DAY
# runs in any day. Never a holder in combat or inside an instance. Each run is
# logged with the gain that justified it. The letter itself is written by the
# ordinary route pass once the holder stands at the box, and the receiving
# family collects it on its own mail pass, the town trip's mailbox stop.

# The town slot's claimant name for a mail run.
MAIL_RUN_CLAIMANT = "guild route"
# The furthest mailbox worth a walk, in yards on the holder's own map.
MAIL_RUN_YARDS = 600.0
# Mail runs the realm may start in any 24 hours.
MAIL_RUNS_PER_DAY = 6
# A run that has not posted in this long is over, and its holder may be sent
# again once the day allows it.
MAIL_RUN_SECONDS = 1800.0
DAY_SECONDS = 86400.0

# Why a holder off the roster waits while the worldserver cannot walk one:
# it answered the walk row as a malformed mail command (before #570).
OFF_ROSTER = (
    "a guild bot off the roster, and this worldserver cannot walk one to a "
    "mailbox yet (quadseven/mod-overseer#570)"
)

# The module's walk row (quadseven/mod-overseer#570), capped at the run's own
# distance cap, which the module also enforces (MAIL_WALK_MAX_YARDS, 600).
WALK_VERB = "walk-to-mailbox"
# How long the module holds an arrived bot at the box for the letter.
MAIL_WALK_HOLD_SECONDS = 120
# How long the bridge follows one walk row before it stops asking: the
# module's own ceiling (300 s) plus a margin for the poll.
WALK_FOLLOW_SECONDS = 360.0
# How long a worldserver that does not know the walk is left alone before
# the pass asks once more (it may have been updated meanwhile).
WALK_UNSUPPORTED_SECONDS = 3600.0
# What a worldserver older than #570 answers a `walk-to-mailbox` row with:
# DoMail's parser, which knows only its five verbs.
UNKNOWN_MAIL_VERB = "malformed mail command"
NOT_LEADING = "follows its family's leader, and only a leader can be walked"

# ---------------------------------------------------------------------------
# THE FAR WALK (quadseven/mod-overseer#633)
#
# A walk row may ask for a cap up to FAR_WALK_YARDS. When the destination the
# module chooses lies past the verb's own near cap (600 yards for a mailbox,
# 1,000 for a trainer or a vendor), the module walks the bot the way the family
# travels: mounted, by a flight path it knows where one beats the road, and
# along the travel survey, on the Eastern Kingdoms and Kalimdor only, two far
# walks per bot per hour and four under way on the realm. A fight pauses any
# walk and it walks on afterwards. Measured before it: most guild corps and
# dues walks ended "nearest mailbox is beyond the cap" at 1,000 to 2,300 yards.
#
# A worldserver older than #633 answers a far row as a malformed walk; that is
# read as "no far walks here yet", and the guild passes go back to the near cap
# for WALK_UNSUPPORTED_SECONDS.

# The far cap a guild walk row asks for: the module's own FAR_WALK_MAX_YARDS.
FAR_WALK_YARDS = 20000.0
# The near caps the module keeps for a row that names no larger one.
TRAINER_WALK_YARDS = 1000.0
# How long a far walk row is followed: the module's far ceiling (1,800 s), its
# fighting allowance (180 s) and a margin for the polls.
FAR_WALK_FOLLOW_SECONDS = 2100.0
# How long a guild pass keeps a holder reserved for one step: the far follow
# and a margin for the rows written after the arrival.
GUILD_STEP_SECONDS = FAR_WALK_FOLLOW_SECONDS + 600.0
# A walk a fight ended is written once more, after this long.
WALK_COMBAT_RETRIES = 1
WALK_COMBAT_RETRY_SECONDS = 30.0
# What the three walks answer a row they cannot parse with (#570, #621): on a
# far row, a worldserver older than #633.
MALFORMED_WALK = "malformed walk-to-"
# The endings a fight gives a walk, whichever destination it was for.
COMBAT_ENDING = "entered combat on the way to the"


# THE REALM'S FAR WALK CEILING, as the module's Overseer.FarWalk.AtOnce (its
# default is this 4). The bridge reads FAR_WALKS_AT_ONCE so the two are set
# together; a walk past the ceiling is refused and written for nothing.
FAR_WALKS_AT_ONCE = 4


def far_slots_free(open_rows, at_once=FAR_WALKS_AT_ONCE):
    """The far walks the realm can still take, from the walk rows still open
    (pending, claimed or verifying); None when the count could not be read."""
    if open_rows is None:
        return None
    return max(0, int(at_once) - int(open_rows))


WALK_IN_FLIGHT_REASON = "character is on a flight path"
CROSS_IN_FLIGHT_REASON = "the character is in flight"
CROSS_ALREADY_THERE_REASON = "the character is already on that map"
# What the module says to a crossing of a character that is busy for a moment. A
# head on its class quest trip asks again inside its step (bridge._class_cross_row).
CROSS_BUSY_REASONS = frozenset(
    {
        "the character is on a walk or held by another job",
        "the character is in combat",
    }
)
IN_FLIGHT_REASONS = frozenset({WALK_IN_FLIGHT_REASON, CROSS_IN_FLIGHT_REASON})


def refused_far_full(words) -> bool:
    """Whether a walk was refused because the realm has as many far walks
    under way as it allows (classquest.REALM_FULL_REASON): the one refusal a
    guild job's step waits out in the step (Bridge._wait_far_turn) instead of
    ending on it (#4431)."""
    return classquest.REALM_FULL_REASON in str(words or "")


def refused_in_flight(words) -> bool:
    """Whether a walk or crossing was refused because the character is on a
    flight path: the step waits for landing instead of spending the try
    (#4431)."""
    text = str(words or "")
    return any(reason in text for reason in IN_FLIGHT_REASONS)


def walk_cap(far_supported) -> float:
    """The cap a guild pass asks for: far while the worldserver carries it."""
    return FAR_WALK_YARDS if far_supported else MAIL_RUN_YARDS


def mailbox_walk_command(cap=MAIL_RUN_YARDS) -> str:
    """The `walk-to-mailbox` row at this cap."""
    return "%s max:%d" % (WALK_VERB, int(cap))


def errand_cap_word(cap) -> str:
    """` max:<cap>` for a trainer or vendor row asking past its near cap, else ""."""
    return " max:%d" % int(cap) if float(cap) > TRAINER_WALK_YARDS else ""


_WALK_MAX = re.compile(r"\bmax:(\d+)\b")


def walk_max(command):
    """The `max:` yards a walk row's command names, or None when it names none."""
    found = str(command or "").startswith("walk-to-") and _WALK_MAX.search(command)
    return float(found.group(1)) if found else None


def follow_seconds(cap) -> float:
    """How long a walk row at this cap is followed."""
    return (
        FAR_WALK_FOLLOW_SECONDS
        if float(cap) > TRAINER_WALK_YARDS
        else WALK_FOLLOW_SECONDS
    )


def retry_after_combat(answer, attempt) -> bool:
    """Is a walk a fight ended worth writing once more? `attempt` counts from 1."""
    return (
        getattr(answer, "state", "") == ENDED
        and bool(getattr(answer, "combat", False))
        and int(attempt) <= WALK_COMBAT_RETRIES
    )


# A WALK OUT OF TIME ON THE RIGHT ROAD GOES ON (#3731). The realm gives a walk
# its time by the straight line, and a winding road takes longer. Most walks that
# ran out of time had come closer, and the bot then stood where it was until a
# later pass planned the walk anew. One that came this share of its way closer is
# written again from there, so many rows more at most.
WALK_ONWARD_SHARE = 0.25
WALK_ONWARD_ROWS = 4


def _came_closer(body) -> bool:
    """Whether a walk's result says that it ran out of time on its way."""
    if body.get("outcome") != "timed_out":
        return False
    try:
        start, now = float(body["start_yards"]), float(body["yards_now"])
    except (KeyError, TypeError, ValueError):
        return False
    return start > 0 and now <= start * (1 - WALK_ONWARD_SHARE)


@dataclass(frozen=True)
class Walker:
    """What the pass knows about one holder it might walk to a mailbox.

    `unwalkable` is "" when the module can walk this holder, else the reason
    it cannot. `cohort` names the family whose town slot the walk goes
    through; `by_row` is True for a bot off the roster, walked by the
    module's `walk-to-mailbox` row instead. `yards` and `aim` describe the
    nearest mailbox on the holder's map; `aim` is "" when there is none that
    can be named.
    """

    name: str
    map_id: int | None = None
    in_combat: bool = False
    unwalkable: str = ""
    cohort: str = ""
    yards: float | None = None
    aim: str = ""
    no_aim: str = ""
    by_row: bool = False
    # The snapshot's zone, so a planner can tell the Draenei and Blood Elf
    # starting lands (classic.is_starting_land) from the rest of map 530.
    zone_id: int | None = None
    # Where it stands on that map, (x, y, z), or None when the snapshot did not
    # say: a planner holds a walk refused from the same spot (classtrain).
    at: tuple | None = None


def walker_from(
    name, state, leader_of, roster, spawn, row_walks=True, row_walkers=frozenset()
) -> Walker:
    """One Walker out of the facts the bridge read.

    `state` is the holder's fresh snapshot row (map_id, its position and
    in_combat) or None.
    `leader_of` maps a roster family leader to its family key; `roster` holds
    every roster name. `spawn` is the nearest mailbox row, with `d2` measured
    from this holder, or None. `row_walks` is False while the worldserver is
    known not to carry the walk row (see WALK_UNSUPPORTED_SECONDS).
    `row_walkers` names roster members the caller has cleared to be walked by
    the row: a member sitting out its family's campaign (guildpost).
    """
    name = str(name)
    by_row = False
    if name in leader_of:
        unwalkable, cohort = "", str(leader_of[name])
    elif name in roster and name not in row_walkers:
        unwalkable, cohort = NOT_LEADING, ""
    elif row_walks:
        unwalkable, cohort, by_row = "", "", True
    else:
        unwalkable, cohort = OFF_ROSTER, ""
    if not state:
        return Walker(name=name, unwalkable=unwalkable, cohort=cohort, by_row=by_row)
    try:
        map_id = int(state.get("map_id"))
    except (TypeError, ValueError):
        map_id = None
    try:
        zone_id = int(state.get("zone_id"))
    except (TypeError, ValueError):
        zone_id = None
    yards = None
    if spawn and spawn.get("d2") is not None:
        try:
            yards = math.sqrt(max(0.0, float(spawn["d2"])))
        except (TypeError, ValueError):
            yards = None
    post = travel.mailbox_aim(spawn, map_id)
    no_aim = post.refused or ""
    if not spawn:
        no_aim = "no mailbox is spawned on map %s" % map_id
    return Walker(
        name=name,
        map_id=map_id,
        in_combat=bool(int(state.get("in_combat") or 0)),
        unwalkable=unwalkable,
        cohort=cohort,
        yards=yards,
        aim=post.aim or "",
        no_aim=no_aim,
        by_row=by_row,
        zone_id=zone_id,
        at=point_of(state.get("pos_x"), state.get("pos_y"), state.get("pos_z")),
    )


def point_of(x, y, z) -> tuple | None:
    """(x, y, z) as numbers, or None when one of them is missing."""
    try:
        return float(x), float(y), float(z)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class MailRun:
    """One character walked to post one holder's item to one receiver.

    Shaped like a posted route where the bridge's route writer reads one
    (`verb`, `name`, `command`, `gain`), so the letter written on arrival goes
    through the same `_insert_route` and the same retry window.
    """

    holder: str
    taker: str
    item: str
    guid: int
    gain: int
    cohort: str
    aim: str
    yards: float
    by_row: bool = False
    walker_name: str = ""

    verb = MAIL

    @property
    def name(self) -> str:
        return self.item

    @property
    def command(self) -> str:
        """The letter: the same `send` a posted route writes."""
        return "send item:%d subject:%s" % (int(self.guid), self.item)

    @property
    def walk_command(self) -> str:
        """The module's walk row for a bot off the roster (#570)."""
        return "%s max:%d" % (WALK_VERB, int(MAIL_RUN_YARDS))

    @property
    def said(self) -> str:
        """The log line: who walks where, with what, for whom, and the gain."""
        walker = self.walker_name or self.holder
        if walker != self.holder:
            return (
                "%s walks %d yards to the mailbox at %s to post %s (item %d) "
                "from %s to %s, %s"
                % (
                    walker,
                    int(round(self.yards)),
                    self.aim,
                    self.item,
                    int(self.guid),
                    self.holder,
                    self.taker,
                    gain_words(self.gain),
                )
            )
        return (
            "%s walks %d yards to the mailbox at %s to post %s (item %d) to %s, %s"
            % (
                self.holder,
                int(round(self.yards)),
                self.aim,
                self.item,
                int(self.guid),
                self.taker,
                gain_words(self.gain),
            )
        )


@dataclass(frozen=True)
class MailRunPlan:
    runs: tuple = ()
    notes: tuple = ()


def live_runs(running, now, seconds=MAIL_RUN_SECONDS) -> dict:
    """The runs still under way: holder -> start time, the stale ones dropped."""
    return {
        str(name): float(start)
        for name, start in dict(running or {}).items()
        if float(now) - float(start) < float(seconds)
    }


def runs_today(starts, now, posted=0) -> int:
    """Runs spent from today's budget.

    `starts` are the start times this process remembers; `posted` is how many
    mailbox walk rows the command log holds for the same day, which survives a
    restart that the memory does not. A family leader's walk leaves no row and
    is in the memory alone. The larger of the two is spent.
    """
    recent = sum(1 for t in starts or () if float(now) - float(t) < DAY_SECONDS)
    return max(recent, int(posted or 0))


def _family_option(route):
    """The best-ranked family receiver on this route, or None."""
    for option in (route,) + tuple(getattr(route, "alternates", ()) or ()):
        if option.family:
            return option
    return None


def plan_mail_runs(
    routes,
    walkers,
    running,
    spent,
    max_yards=MAIL_RUN_YARDS,
    per_day=MAIL_RUNS_PER_DAY,
    family_only=True,
) -> MailRunPlan:
    """Which waiting routes start a walk to a mailbox this pass.

    `routes` are the routes that could not happen in the world this pass,
    best gain first. `walkers` maps holder name to Walker. `running` holds
    the holders already on a run, `spent` the runs used today. Only a family
    receiver is posted to, because only the family's mail pass collects.
    One note per route that does not start a run, and never a `give`. A
    family's leader may walk for an item held by one of its followers; the
    `Walker.name` then owns the run while `MailRun.holder` remains the sender.
    """
    runs, notes = [], []
    busy = {str(n) for n in running or ()}
    budget = max(0, int(per_day) - int(spent))
    for route in routes or ():
        option = _family_option(route)
        if option is None and family_only:
            continue
        option = option or route
        holder = str(route.holder)
        wait = "%s stays with %s" % (route.name, holder)
        walker = walkers.get(holder)
        walker_name = str(getattr(walker, "name", "") or holder)
        if walker_name in busy:
            if not any((r.walker_name or r.holder) == walker_name for r in runs):
                notes.append(
                    "%s: %s is already walking to a mailbox" % (wait, walker_name)
                )
            continue
        why = _cannot_walk(walker, walker_name, max_yards)
        if why:
            notes.append("%s: %s" % (wait, why))
            continue
        if len(runs) >= budget:
            notes.append(
                "%s: %d mail runs a day is the limit, and it is spent"
                % (wait, int(per_day))
            )
            continue
        runs.append(
            MailRun(
                holder=holder,
                taker=option.taker,
                item=route.name,
                guid=int(route.guid),
                gain=int(option.gain),
                cohort=walker.cohort,
                aim=walker.aim,
                yards=float(walker.yards),
                by_row=walker.by_row,
                walker_name=walker_name,
            )
        )
        busy.add(walker_name)
    return MailRunPlan(runs=tuple(runs), notes=tuple(notes))


def cannot_walk(walker, holder, max_yards=MAIL_RUN_YARDS) -> str:
    """Why this holder is not walked to a mailbox now, "" when it can be.

    Public for the guild dues pass (`guildwork.py`), which walks the same bots
    by the same row and must refuse exactly what this refuses.
    """
    return _cannot_walk(walker, holder, max_yards)


def _cannot_walk(walker, holder, max_yards) -> str:
    """Why this holder is not walked to a mailbox now, "" when it can be."""
    if walker is None or walker.map_id is None:
        return "%s is not in the world" % holder
    if walker.unwalkable:
        return "%s is %s" % (holder, walker.unwalkable)
    if walker.in_combat:
        return "%s is in combat" % holder
    if classic.stands_outside(walker):
        return classic.outside_note_for(holder, walker)
    starting = classic.is_starting_land(walker.map_id, getattr(walker, "zone_id", None))
    if walker.map_id not in dungeonplan.CONTINENT_MAPS and not starting:
        return "%s is inside an instance" % holder
    if not walker.aim or walker.yards is None:
        return "no mailbox can be walked to: %s" % (walker.no_aim or "none on its map")
    if walker.yards > float(max_yards):
        return "the nearest mailbox is %d yards away, past the %d a run may walk" % (
            int(round(walker.yards)),
            int(max_yards),
        )
    return ""


# ---------------------------------------------------------------------------
# WHAT THE WALK ROW ANSWERED (#185, quadseven/mod-overseer#570)

WALKING = "walking"
ARRIVED = "arrived"
ENDED = "ended"
UNSUPPORTED = "unsupported"
FAR_UNSUPPORTED = "far unsupported"


@dataclass(frozen=True)
class WalkAnswer:
    """One reading of a walk row: `state` and the sentence for the log.

    WALKING: not answered yet, ask again. ARRIVED: the bot stands at
    `mailbox` and the letter may be written now. ENDED: the walk is over
    without arriving (`retryable` says whether a later run may try again).
    UNSUPPORTED: the worldserver does not know the walk row at all.
    FAR_UNSUPPORTED: it knows the walk but not a far cap (#633). `combat` is
    True when a fight ended the walk. `yards` is how far the arrival's result
    put the bot from what it reached (`reached.yards`), None when it says not.
    `closer` is True when it ran out of time on its way (WALK_ONWARD_SHARE).
    """

    state: str
    said: str = ""
    mailbox: str = ""
    retryable: bool = False
    combat: bool = False
    yards: float | None = None
    closer: bool = False


def _result_of(result) -> dict:
    """The row's result JSON as a dict, {} when absent or unreadable."""
    if isinstance(result, dict):
        return result
    try:
        parsed = json.loads(result or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


# What a walk row's verb walks to, for the log line when it ends without
# arriving. A vendor walk logged as "cannot walk to a mailbox" sent the PvP
# buyers' refusals (#589) to the wrong place on 2026-10-05.
_WALK_GOALS = (
    ("walk-to-vendor", "a vendor"),
    ("walk-to-trainer", "a trainer"),
    ("walk-to-spawn", "its spot"),
    (WALK_VERB, "a mailbox"),
)


def walk_goal(command) -> str:
    """Where a walk row's command walks to, by its verb; "a mailbox" for a
    command it does not know, as every guild walk was once."""
    command = str(command or "")
    for verb, goal in _WALK_GOALS:
        if command.startswith(verb):
            return goal
    return "a mailbox"


# A WALK WHOSE FIRST STEP THE GROUND REFUSED (#625). Measured on wow-dev
# 2026-10-05: both guild tailors' mailbox walks ended "the ground toward the
# mailbox does not hold", seven of seven, one standing at z -474 under
# Kalimdor and one in Lordamere Lake. A walk cannot leave that spot; a player
# stuck there uses the hearthstone, and so does the bot, at most once in
# GROUND_HEARTH_SECONDS (the stone's own hour).
GROUND_REFUSALS = ("does not hold", "gave no step")
GROUND_HEARTH_SECONDS = 3600.0
GROUND_HEARTH_SOURCE = "guildwalk:ground"


def grounded(answer) -> bool:
    """True when a walk ended because the ground gave it no first step."""
    return answer.state == ENDED and any(
        words in str(answer.said or "") for words in GROUND_REFUSALS
    )


def hearth_due(name, last_hearths, now, on_roster) -> bool:
    """Should this grounded walker use its hearthstone now?

    Never a roster family member: its family's own movement choice owns its
    hearthstone. Otherwise once per GROUND_HEARTH_SECONDS.
    """
    if on_roster:
        return False
    last = last_hearths.get(name)
    return last is None or now - last >= GROUND_HEARTH_SECONDS


def lands_in_avoided(bind_zone, avoided, here=None) -> bool:
    """Whether this stone would carry a grounded walker into a zone it keeps
    dying in (#3844).

    `avoided` is the zones its death loops keep it out of (deathavoid.py). The
    loop's own escape does not use such a stone, and this one brought a member
    back to the loop it had just left. A walker that stands in that very zone
    may use it: the inn is safer than the ground it is stuck on. A bind or a
    zone that was not read refuses nothing."""
    bind = int(bind_zone or 0)
    return bind > 0 and bind in (avoided or ()) and bind != int(here or 0)


# A REFUSED MAILBOX WALK IS NOT WRITTEN AGAIN AT ONCE (#2895). Eight hours on
# the dev realm read 17 "character is held by another verb" and 9 "the road to
# the mailbox crosses ground far above its level" refusals of `walk-to-mailbox`
# rows: every writer (gear route, dues, post, crafters) forgot the refusal and
# wrote the same walk again. The hold lapses in about 11.5 minutes (guildpost
# keeps it 12). The above-level refusal is the module's own judgement of the
# road to the nearest box, which the bridge cannot change, so that holder is
# passed over for the hour a ground refusal waits (GROUND_HEARTH_SECONDS).
HELD_WORDS = "character is held by another verb"
HELD_BACKOFF_SECONDS = 12 * 60
ABOVE_LEVEL_WORDS = "ground far above its level"
ABOVE_LEVEL_BACKOFF_SECONDS = 3600


def refusal_backoff(detail) -> int:
    """Seconds a holder is left alone after the module refused its mailbox walk
    with `detail`; 0 for a refusal that is no reason to wait."""
    text = str(detail or "")
    if HELD_WORDS in text:
        return HELD_BACKOFF_SECONDS
    if ABOVE_LEVEL_WORDS in text:
        return ABOVE_LEVEL_BACKOFF_SECONDS
    return 0


def walk_waits(detail, age_seconds) -> bool:
    """Whether a walk row refused `age_seconds` ago still bars the next one."""
    if age_seconds is None:
        return False
    return int(age_seconds) < refusal_backoff(detail)


def judge_walk(
    holder, status, detail, result, far=False, goal="a mailbox"
) -> WalkAnswer:
    """What one walk row's status, detail and result say.

    `far` is True when the row asked for a cap past the near one, so a
    malformed answer means a worldserver older than #633. `goal` is where it
    walks ("a vendor", "Kelm Hargunth"), for the line when it cannot.
    """
    status = str(status or "").strip().lower()
    detail = str(detail or "").strip()
    body = _result_of(result)
    if status in ("pending", "claimed", "verifying", ""):
        return WalkAnswer(WALKING)
    if status == "applied":
        return _arrival(holder, body)
    if status == "unchanged":
        why = detail or str(body.get("reason") or "did not reach the mailbox")
        return WalkAnswer(
            ENDED, "%s %s" % (holder, why), retryable=True, closer=_came_closer(body)
        )
    return _refusal(holder, status, detail, body, far, goal)


def _arrival(holder, body) -> WalkAnswer:
    """An 'applied' walk row. The module answers 'applied' only on arrival, and
    says so in the result; a body that does not say "arrived" is not trusted."""
    reached = body.get("reached") if isinstance(body.get("reached"), dict) else {}
    if body.get("outcome") != "arrived" or not reached.get("name"):
        return WalkAnswer(
            ENDED,
            "%s's walk row read 'applied' without an arrival in its result" % holder,
        )
    box = str(reached["name"])
    yards = reached.get("yards")
    if isinstance(yards, bool) or not isinstance(yards, (int, float)):
        yards = None
    return WalkAnswer(
        ARRIVED, "%s stands at %s" % (holder, box), mailbox=box, yards=yards
    )


def _refusal(holder, status, detail, body, far, goal="a mailbox") -> WalkAnswer:
    """An 'error' walk row, or one with a status nothing here knows."""
    minutes = int(WALK_UNSUPPORTED_SECONDS // 60)
    if status == "error" and far and detail.startswith(MALFORMED_WALK):
        return WalkAnswer(
            FAR_UNSUPPORTED,
            "this worldserver answered a far walk as %r, so it cannot walk a guild "
            "bot past the near cap yet; the near cap is asked for %d minutes"
            % (detail, minutes),
        )
    if status == "error" and UNKNOWN_MAIL_VERB in detail:
        return WalkAnswer(
            UNSUPPORTED,
            "this worldserver answered the walk as %r, so it cannot walk a "
            "guild bot yet; not asking again for %d minutes" % (detail, minutes),
        )
    why = detail or "the world refused the walk and said nothing about why"
    return WalkAnswer(
        ENDED,
        "%s cannot walk to %s: %s" % (holder, goal or "a mailbox", why),
        retryable=bool(body.get("retryable")),
        combat=why.startswith(COMBAT_ENDING),
    )
