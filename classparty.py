"""A filled class quest ask becomes a party that walks to the objective.

THE ROWS (quadseven/mod-overseer#866). classask.py asks guild chat for help with
a class quest and picks the answerers; this module is what the bridge does once
an ask has them:

  party-up      kind='guild', target = the asker, who leads:
                `party-up <helper> [<helper> ...]` (1 to 4 names), source
                `classask`. Answered `applied` with result {"phase":"formed"}, or
                `error` with {"phase":"refused","why":<literal>} (the detail
                column reads "refused: see result").
  party-walk    kind='job', target = the leader: `party-walk creature:<spawn id>
                [max:<yards>]`. The leader walks as `walk-to-spawn` does with the
                party following, and is held at the objective.
  party-disband kind='guild', target = the leader: ends the party and gives back
                every follow and strategy change. `unchanged` when there is no
                party, so a late one is harmless. The module ends a party itself
                after 30 minutes, a death, a member lost or an instance.

THE FLOW, one task per party (the bridge's _run_class_party):

  meet      the leader and every helper walk to the objective spawn
            (`walk-to-spawn creature:<spawn id>`), each walk followed as a
            guild walk is, all of them within MEET_SECONDS. Then the snapshot
            must show each helper within classask.SEAT_RANGE_YARDS of the
            leader on its map (judge_meeting). A helper whose walk fails, is
            cut off by MEET_SECONDS or ends too far from the leader has its yes
            taken back and is barred from this ask; the party forms with the
            helpers who met the leader. The leader not arriving (its walk
            failed or was cut off) or no helper meeting it fails the meeting,
            which counts as one failure of the ask. Each member that did not
            arrive is named with why its walk ended (walk_why), so a walk the
            module refused because another verb holds the walker says so. A
            meeting stopped only by such a hold walks again after
            MEET_HELD_WAIT_SECONDS, at most MEET_HELD_RETRIES walks: the hold
            is transient, so failing the ask for it only makes the asker ask
            again, and nobody's yes is taken back for a walk the meeting
            retries.
            Log line:
            `class party: <helpers> meet <leader> at <spawn> for <quest>`.
  form      write party-up, read its answer. FORMED goes on. A refusal that names
            a helper (HELPER) takes that helper's yes back, bars the helper from
            this ask and ends the attempt: the ask's next pass picks another.
            A refusal that names the leader (LEADER) waits LEADER_WAIT_SECONDS
            and writes the row again. One that says the leader is in combat
            (leader_busy) is transient, like the meeting's held walks: it is
            waited out inside the attempt without counting a failure, at most
            LEADER_BUSY_RETRIES times, and only then does the attempt count
            its one failure (#1222). UNSUPPORTED (a worldserver before the
            verbs, or one with Overseer.PartyWalk.Enable off) keeps today's
            behaviour: the ask runs out unformed and nothing is asked again for
            guildroute.WALK_UNSUPPORTED_SECONDS. After MAX_FAILURES failures of
            one ask the ask is given up and its asker does not ask again for
            GIVE_UP_COOLDOWN_MINUTES.
  walk      write party-walk to the objective spawn (classquest.objective_spot).
            A walk that ends without arriving keeps why on PartyRun.outcome.
  hunt      the leader hunts the objective creature at the spawn
            (`hunt-spawn`, classhunt.command) and the helpers fight what it
            fights. The party-walk holds the leader on the spawn, and a held
            bot only fights what comes to it, so a party that only stood there
            ran out of time with no quest credit (#871). A hunt row that ends is
            followed by another (PartyHunt); a refusal for good, or a
            worldserver that does not hunt, leaves the party standing.
  watch     read the asker's quest log every WATCH_SECONDS: complete (or handed
            in, or gone) ends it and its hunt row, so does its ask no longer
            being live or PARTY_SECONDS passing.
  disband   write party-disband and mark the answerers' yes rows seated (or
            withdrawn when no party formed). The members are free again the
            moment the PartyRun leaves the Board.

WHERE IT STOPPED (#1001). A party that does not form keeps the step that
stopped it in PartyRun.outcome: the meeting (each helper that did not reach
the objective or stood too far from the leader, judge_meeting) or the invite
(refused, with the module's reason, or not answered, invite_stopped). The
bridge writes it on the ask's reason column (classask.stopped), and the
members page names that step in place of "no party formed".

THE HOLD. A member is held out of the dungeon passes and the guild jobs while a
PartyRun with its name is on the Board: from the pass that decides to form the
party, through the meeting (PartyRun.meeting, at most MEET_SECONDS of
walking), to its disband. Before that the ask holds its asker and its helpers
from the pass a yes stands on it (classask.gathering, #1001), so no dungeon ask
or guild job holds one when the party walks. That hold ends with the ask, or
for a helper with its yes taken back (lost at the meeting, refused at the
invite).

FAMILY MEMBERS are never touched: classask answerers come from the guild
members free of every campaign (guildrun.why_not holds a family member), and the
module refuses a family member of an armed campaign by itself.

PURE: rows in, decisions out. No MySQL, no clock of its own, no sleeping.
"""

from __future__ import annotations

import json
import math
import re
import types
from dataclasses import dataclass, field

import classask
import classhunt
import classquest
import guildroute
import guildrun
from guildsocial import FILLED, LIVE_ASKS, PASSING, YES

SOURCE = "classask"
UP, WALK, DISBAND = "party-up", "party-walk", "party-disband"
MEET = "walk-to-spawn"
MAX_HELPERS = 4

# Seconds the leader and the helpers have to reach the objective. Their far
# walk is followed for 2,100 seconds; one poll interval lets its final read
# return before this outer meeting deadline cuts it off.
MEET_SECONDS = guildroute.follow_seconds(guildroute.FAR_WALK_YARDS) + 10.0
# Reads of the snapshot after the walks, and the seconds between them, before a
# member that arrived and is not seen beside the leader counts as far: the
# module refreshes the snapshot every few seconds.
MEET_READS = 3
MEET_READ_SECONDS = 10.0
# Seconds a member that reaches the objective first is held there for the rest
# (#888): the meeting walk's `stay:` word. On 2026-11-07 a helper arrived, was
# let go, and walked 2,478 yards to a weapon vendor 5 s later; the leader
# landed four minutes after and the meeting failed "stood too far". The hold
# covers the slowest walk, the snapshot reads and a margin, and stays inside the
# module's ceiling for the word (SPAWN_WALK_STAY_MAX_SECONDS, 2400).
MEET_STAY_SECONDS = int(MEET_SECONDS + MEET_READS * MEET_READ_SECONDS + 30)
# A helper who missed this objective is passed over on the next ask. The
# ban is short: a later change in its route or position may make it useful.
MEET_MISS_SECONDS = 60 * 60

# Seconds the bridge reads a party-up row's answer before it counts as lost.
UP_FOLLOW_SECONDS = 90.0
# Seconds to wait before writing party-up again after the leader was refused.
LEADER_WAIT_SECONDS = 60.0
# A party-up refusal that says the leader is in combat is waited out inside
# the attempt, without counting a failure of the ask, this many times before
# the attempt counts its one failure: the leader stands at a hostile
# objective (the meeting walked it there), a fight there outlasts the old
# three-refusal budget of about two minutes, and each refusal spending a
# failure gave the ask up under a party that only had to wait for the fight
# to end (#1222). A retry here is only a row write, unlike a meeting re-walk,
# so the bound sits above MEET_HELD_RETRIES.
LEADER_BUSY_RETRIES = 5
# A meeting walk refused because another verb holds the walker is not a lost
# member: the hold is transient (classquest backs the same refusal off
# HELD_BACKOFF_MINUTES), so the meeting walks again after this wait instead of
# failing the ask (#1275). Bounded by MEET_HELD_RETRIES walks; a hold that
# outlasts them fails the meeting as before.
MEET_HELD_WAIT_SECONDS = 60.0
MEET_HELD_RETRIES = 3
# Failures of one ask (a helper refused, the leader refused, no answer) before
# the ask is given up, and how long its asker then does not ask again.
MAX_FAILURES = 3
GIVE_UP_COOLDOWN_MINUTES = 30
# After a party ends with its quest not done, the asker waits this long.
ENDED_COOLDOWN_MINUTES = classask.ASK_COOLDOWN_MINUTES
# A party stands this long at most: the module's own ceiling is 1800 seconds.
PARTY_SECONDS = 1680.0
# Seconds between reads of the quest log while the party works.
WATCH_SECONDS = 30.0
# Seconds before the leader's next hunt row after one that killed nothing or
# was refused for now (PartyHunt).
HUNT_WAIT_SECONDS = classhunt.LATER_WAIT_SECONDS
# A hunt that answers done while the quest is still open is asked again, so a
# counter the log has not caught up with can land. DONE is also a timeout that
# got kills (classhunt.py): a slow drop needs more than three of those. Past
# this many done answers whose kills and items did not move, the same answer
# is not progress (#2188). Any movement sets that count back to 0.
# The counters in character_queststatus reach the database only when the
# character is saved. The realm runs the stock PlayerSaveInterval, 900000 ms
# = 15 minutes (worldserver.conf.dist 1805). A hunt lasts at most
# classhunt.MAX_SECONDS (480 s), so three hunts can lie inside one save, with
# items won that nobody can read yet. Stopping on the count alone ends a
# party that is making progress. Stop only when BOTH hold: that many done
# answers without movement, AND this long since the last movement (or the
# first hunt). The party's own clock (PARTY_SECONDS, 1680) stays above it.
# Refused roads (#2071, #4544) are a different hold and are not touched.
DONE_WHILE_OPEN = 3
STILL_SINCE_SAVE_SECONDS = 16 * 60
# Hunt answers that end the party's hunting (not the party): the module will
# not hunt here, or this worldserver does not hunt at all.
HUNT_STOPS = (
    classhunt.NEVER,
    classhunt.ELSEWHERE,
    classhunt.UNSUPPORTED,
    classhunt.UNREADABLE,
    classhunt.BAGS_FULL,
)
# Hunt answers that end the PARTY, not just its hunting (#871): the leader's
# bags are full, or the module refuses the hunt for good (never) or for the
# party's one pack (elsewhere). Nothing else will bring the objective home, so
# standing idle until the party's clock runs out only delays the ask's next
# plan by PARTY_SECONDS. The party ends with the module's own words, the ask
# counts the failure, and the member levels or makes room before it asks again.
HUNT_ENDS_PARTY = (
    classhunt.BAGS_FULL,
    classhunt.NEVER,
    classhunt.ELSEWHERE,
)
# An ask with some yes but not all waits this long from its post for the rest.
PARTIAL_WAIT_MINUTES = 3.0

# What an older worldserver says to a row it cannot parse, and what the module
# says with the switch off.
OLD_PARSER = "malformed request"
OLD_JOB_MODE = "unknown job mode"
SWITCH_OFF = "Overseer.PartyWalk.Enable is off"

# Verdicts on a party-up row.
FORMED = "formed"
HELPER = "helper"
LEADER = "leader"
UNSUPPORTED = "unsupported"
BAD = "bad"
WAITING = "waiting"

# Where the asker's quest stands.
COMPLETE = "complete"
INCOMPLETE = "incomplete"
GONE = "gone"
# character_queststatus.status of a quest ready to hand in.
STATUS_COMPLETE = 1

_HELPER_REFUSAL = re.compile(r"^'([^']+)'")
_LEADER_REFUSALS = (
    "the leader ",
    "the realm already has",
    "the core would not form a party",
)


# --- the answers --------------------------------------------------------------------


@dataclass(frozen=True)
class UpAnswer:
    """One reading of a party-up row: `state`, the sentence for the log, for a
    refusal that names a helper the helper, and for any refusal the module's
    reason (`why`)."""

    state: str
    said: str = ""
    name: str = ""
    why: str = ""


def _body(result) -> dict:
    if isinstance(result, dict):
        return result
    try:
        parsed = json.loads(result or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def unsupported(detail, why="") -> bool:
    """True when an answer says the worldserver does not carry the party verbs:
    the older parser's words, or the switch off."""
    for text in (str(detail or ""), str(why or "")):
        if text.startswith((OLD_PARSER, OLD_JOB_MODE)) or text == SWITCH_OFF:
            return True
    return False


def judge_up(leader, status, detail, result) -> UpAnswer:
    """What one party-up row's status, detail and result say."""
    status = str(status or "").strip().lower()
    detail = str(detail or "").strip()
    body = _body(result)
    why = str(body.get("why") or "").strip()
    if status in ("pending", "claimed", "verifying", ""):
        return UpAnswer(WAITING, "%s's party-up row has not been answered" % leader)
    if status == "applied":
        if str(body.get("phase") or "").lower() == "formed":
            return UpAnswer(FORMED, "%s's party is formed" % leader)
        return UpAnswer(
            BAD, "%s's party-up row read 'applied' without a formed party" % leader
        )
    if unsupported(detail, why):
        return UpAnswer(
            UNSUPPORTED,
            "this worldserver answered the party row as %r, so it cannot seat a "
            "quest party yet" % (why or detail),
        )
    reason = why or detail or "the world refused the party and said nothing about why"
    said = "%s's party was refused: %s" % (leader, reason)
    named = _HELPER_REFUSAL.match(reason)
    if named:
        return UpAnswer(HELPER, said, named.group(1), reason)
    if reason.startswith(_LEADER_REFUSALS):
        return UpAnswer(LEADER, said, why=reason)
    return UpAnswer(BAD, said, why=reason)


def leader_busy(verdict) -> bool:
    """True when a party-up refusal says the leader is in combat: the state
    clears on its own once the fight ends, so the refusal is transient,
    unlike the other leader refusals (already in a party, the realm's party
    cap, the core refusing), which waiting does not change."""
    return verdict.state == LEADER and "in combat" in verdict.why


def invite_stopped(verdict) -> str:
    """The step a party-up answer that formed no party stopped the party at,
    as the ask's reason column keeps it (classask.stopped)."""
    if verdict.state == WAITING:
        return "the invite was not answered"
    if verdict.state == UNSUPPORTED:
        return "this worldserver does not seat a quest party"
    return "the invite was refused: %s" % (verdict.why or verdict.said)


def walk_unsupported(said) -> bool:
    """True when a walk's sentence carries the older worldserver's answer."""
    return OLD_PARSER in str(said or "") or OLD_JOB_MODE in str(said or "")


def quest_state(status) -> str:
    """Where a quest stands from its character_queststatus status: None (no row:
    handed in, abandoned or never taken), 1 complete, anything else under way."""
    if status is None:
        return GONE
    return COMPLETE if int(status) == STATUS_COMPLETE else INCOMPLETE


@dataclass(frozen=True)
class QuestView:
    """One read of the leader's quest: the status word, and the kills and items
    still on the log (mobcount1..4, then itemcount1..6)."""

    state: str
    mark: tuple = ()


# The character_queststatus columns QuestView.mark is built from, in order.
COUNT_FIELDS = (
    "mobcount1",
    "mobcount2",
    "mobcount3",
    "mobcount4",
    "itemcount1",
    "itemcount2",
    "itemcount3",
    "itemcount4",
    "itemcount5",
    "itemcount6",
)


def objective_done(state) -> bool:
    word = state.state if isinstance(state, QuestView) else state
    return word in (COMPLETE, GONE)


def objective_mark(state):
    """The kills and items on `state`, or None when this read did not carry them.

    A status word alone (the tests' stubs, and a watch that has not been handed
    the log's counters) is not a mark, so it is not movement."""
    mark = getattr(state, "mark", None)
    if mark is None:
        return None
    return tuple(mark)


def mark_from_row(row) -> tuple:
    """Kills then items from one character_queststatus row."""
    return tuple(int((row or {}).get(name) or 0) for name in COUNT_FIELDS)


@dataclass(frozen=True)
class Meeting:
    """What one meeting at the objective came to. `met` when the party may be
    formed; `lost` the helpers whose yes is taken back; `unseen` the members
    whose walk arrived and whom the snapshot does not show beside the leader
    (yet: it may lag the walk); `why` the sentence when the meeting fails."""

    met: bool
    lost: tuple = ()
    unseen: tuple = ()
    why: str = ""


def _beside(at, lead) -> bool:
    """Whether a (map, x, y) stands within seat range of the leader's."""
    return (
        at is not None
        and int(at[0]) == int(lead[0])
        and math.hypot(at[1] - lead[1], at[2] - lead[2]) <= classask.SEAT_RANGE_YARDS
    )


def walk_why(holder, said) -> str:
    """Why a walk ended without arriving, without the walker's own name: the
    module's reason after guildroute's "<holder> cannot walk to <goal>: ", or
    the sentence with its leading holder dropped."""
    said = str(said or "").strip()
    head, sep, tail = said.partition(": ")
    if sep and "cannot walk to " in head:
        return tail
    prefix = "%s " % holder
    return said[len(prefix) :] if said.startswith(prefix) else said


def refused_road_members(run) -> tuple:
    """The party members whose meeting walk named a lasting spawn refusal."""
    lasting = classquest.SPAWN_REFUSALS - classquest.SPAWN_SHORT_REFUSALS
    return tuple(name for name in run.names() if run.walks.get(name) in lasting)


def leader_road_refused(run) -> bool:
    """True when the leader's own meeting walk was refused for good."""
    return run.leader in refused_road_members(run)


def _missed(run, name, where) -> str:
    """One member that did not reach the objective, and why when its walk said
    (PartyRun.walks): "character is held by another verb" names the verb
    contest that kept it away (#1001)."""
    why = run.walks.get(name)
    return "%s did not reach %s%s" % (name, where, " (%s)" % why if why else "")


def _lost_words(run, walked, far, stands) -> str:
    """Why each lost helper did not meet the leader, as the ask keeps it."""
    where = run.spot.name or "the objective"
    words = [_missed(run, h, where) for h in walked]
    words += [
        ("%s stood too far from %s" if h in stands else "%s was not seen beside %s")
        % (h, run.leader)
        for h in far
    ]
    return "; ".join(words)


# THE WALK REFUSALS THE NEXT MOMENT CHANGES (#1375), the module's own literals:
# held by another verb (#1275), and a member that was busy when its meeting
# walk was served - in a fight, on a flight, logging out, out of the world or
# already walking (the same passing walls guildjobs.PASSING_TRAIN_REASONS
# names for the trainer gate). A class quest meeting failed on these when a
# member was briefly in a fight or on a flight, each failure counted against
# the ask, and the quest stood stuck.
TRANSIENT_WALK_REASONS = (
    classquest.HELD_REASON,
    "character is in combat",
    "entered combat on the way",
    "character is on a flight path",
    "character is logging out",
    "character is not in the world",
    "a walk is already under way for this character",
)


def held_refusal(said) -> bool:
    """True when a walk's sentence is a refusal the next moment changes
    (TRANSIENT_WALK_REASONS): the walker was held by another verb or busy, so
    the hold is transient rather than a lost member."""
    text = str(said or "")
    return any(reason in text for reason in TRANSIENT_WALK_REASONS)


def meeting_held(run) -> tuple:
    """The meeting members whose walk ended on the worldserver's
    held-by-another-verb refusal, in meeting order: their hold may lapse, so
    the meeting may walk again instead of failing."""
    return tuple(n for n in run.names() if held_refusal(run.walks.get(n)))


def judge_meeting(run, arrived, stands) -> Meeting:
    """Whether the leader and the helpers of `run` met at the objective.

    arrived  the names whose meeting walk arrived
    stands   name -> (map, x, y) from the live snapshot

    A helper whose walk did not arrive, or that is not seen within
    classask.SEAT_RANGE_YARDS of the leader, is lost. The meeting fails when
    the leader did not arrive or is not seen, or when every helper is lost;
    then `why` names each helper and what kept it away."""
    walked = tuple(h for h in run.helpers if h not in arrived)
    where = run.spot.name or "the objective"
    if run.leader not in arrived:
        return Meeting(False, walked, why=_missed(run, run.leader, where))
    lead = stands.get(run.leader)
    if lead is None:
        return Meeting(
            False,
            walked,
            (run.leader,),
            "the snapshot does not show where %s stands" % run.leader,
        )
    far = tuple(
        h for h in run.helpers if h in arrived and not _beside(stands.get(h), lead)
    )
    lost = walked + far
    if len(lost) == len(run.helpers):
        why = "no helper met %s at %s: %s" % (
            run.leader,
            where,
            _lost_words(run, walked, far, stands),
        )
        return Meeting(False, lost, far, why)
    return Meeting(True, lost, far)


# --- the commands -------------------------------------------------------------------


def up_command(helpers) -> str:
    return "%s %s" % (UP, " ".join(helpers))


def walk_command(spot, cap) -> str:
    return "%s creature:%d%s" % (WALK, int(spot.guid), guildroute.errand_cap_word(cap))


def meet_command(spot, cap) -> str:
    """The walk one member makes alone to the objective spawn to meet the rest,
    held there on arrival until the others come (MEET_STAY_SECONDS)."""
    return "%s creature:%d%s stay:%d" % (
        MEET,
        int(spot.guid),
        guildroute.errand_cap_word(cap),
        MEET_STAY_SECONDS,
    )


def hunt_command(quest, spot, item_form=True) -> str:
    """The leader's `hunt-spawn` row for the creature at the party's objective
    spawn (classhunt.command), "" when there is no quest or no creature."""
    if quest is None or spot is None:
        return ""
    return classhunt.command(quest, getattr(spot, "entry", 0), None, item_form)


@dataclass
class PartyHunt:
    """The leader's hunt rows while the party stands at its objective (#871).

    `command` is the row to write, "" once the party stops hunting. `row_id`
    is the running row, 0 between rows. `next_at` is when the next row is due,
    on the bridge's monotonic clock."""

    command: str
    row_id: int = 0
    next_at: float = 0.0
    # Why the party must stop rather than wait (#1375, #871): the leader's bags
    # are full, or the module refuses the hunt for good, so no hunt row can
    # bring the objective home (HUNT_ENDS_PARTY). "" otherwise. Also set when
    # the hunt has answered done DONE_WHILE_OPEN times with the quest still
    # open (#2188).
    stop_why: str = ""
    # Done answers since the quest's kills and items last moved, while it stays
    # open (#2188). Other hunt answers set this back to 0.
    done_open: int = 0
    # When the kills and items last moved, or the first hunt when they have
    # not. The done-while-open stop waits STILL_SINCE_SAVE_SECONDS from here.
    still_since: float | None = None
    # Those kills and items the last time a hunt row was written or a done
    # answer was taken. None until the watch has handed a mark in.
    seen: tuple | None = None

    def due(self, now) -> bool:
        """True when a hunt row should be written now."""
        return bool(self.command) and not self.row_id and now >= self.next_at

    def note(self, progress) -> None:
        """Remember the kills and items at the moment a hunt row is written."""
        if progress is not None:
            self.seen = tuple(progress)

    def ended(self, verdict, now, progress=None) -> None:
        """Take a hunt row that is no longer running (classhunt.judge): a row
        that ran is followed by the next at once, until DONE_WHILE_OPEN done
        answers whose kills and items did not move AND
        STILL_SINCE_SAVE_SECONDS have passed since the last movement or the
        first hunt (#2188), when the hunt stops and the party ends. A done
        answer that moved either count sets that tally and that clock back.
        One that killed nothing or was refused for now
        waits HUNT_WAIT_SECONDS, an old worldserver's item key gives way to
        the plain row, and HUNT_STOPS stop the hunting."""
        self.row_id = 0
        if verdict.state in HUNT_ENDS_PARTY:
            self.stop_why = verdict.said
        if verdict.state in HUNT_STOPS:
            self.command = ""
        elif verdict.state == classhunt.ITEMLESS:
            self.command = classhunt.plain_form(self.command)
            self.next_at = now
        elif verdict.state == classhunt.DONE:
            # The watch calls this only after it has seen the quest still open.
            # `progress` is the leader's kills and items now; `seen` is what
            # they were before this hunt. No mark is not movement.
            moved = (
                progress is not None
                and self.seen is not None
                and tuple(progress) != self.seen
            )
            if progress is not None:
                self.seen = tuple(progress)
            if moved:
                self.done_open = 0
                self.still_since = now
                self.next_at = now
            else:
                if self.still_since is None:
                    self.still_since = now
                self.done_open += 1
                still = now - self.still_since
                if (
                    self.done_open >= DONE_WHILE_OPEN
                    and still >= STILL_SINCE_SAVE_SECONDS
                ):
                    self.command = ""
                    # The standstill is the reason the party ends. verdict.said
                    # is the hunt row's own words ("the hunt ended") and is
                    # hardly ever empty, so it must not replace this (#2188).
                    stood = (
                        "the hunt answered done %d times while the quest's "
                        "kills and items did not move for %d minutes"
                        % (self.done_open, int(still // 60))
                    )
                    said = (verdict.said or "").strip()
                    self.stop_why = (
                        "%s; the hunt said: %s" % (stood, said) if said else stood
                    )
                else:
                    self.next_at = now
        else:
            self.done_open = 0
            self.next_at = now + (verdict.wait or HUNT_WAIT_SECONDS)


def meet_line(run) -> str:
    return "class party: %s meet %s at %s for %s" % (
        ", ".join(run.helpers),
        run.leader,
        run.spot.name or "the objective",
        run.title,
    )


# --- one party ------------------------------------------------------------------------


@dataclass
class PartyRun:
    """One class quest party from the pass that decided it to its disband.

    `answers` is member name -> the id of its yes row. `meeting` is True from
    the pass that decides the party until its members have met at the
    objective. `formed_at` and `deadline` are on the bridge's monotonic clock,
    set when the module said formed. `walks` is member name -> why its meeting
    walk ended without arriving (walk_why), for the meeting's words."""

    ask_id: int
    leader: str
    helpers: tuple
    quest: int
    title: str
    spot: object
    answers: dict = field(default_factory=dict)
    meeting: bool = True
    formed_at: float | None = None
    deadline: float | None = None
    outcome: str = ""
    retry_after_miss: bool = False
    walks: dict = field(default_factory=dict)
    # Each member's level and map when the ask was planned: what a refused road
    # is held against (Board.refuse_road).
    level: int = 0
    map_id: int = 0
    route_context: dict = field(default_factory=dict)
    # The leader's remaining objectives from the pass that chose this pack.
    objective: classquest.Quest | None = None

    def names(self) -> tuple:
        return (self.leader,) + tuple(self.helpers)

    def helper_named(self, name) -> str:
        """The helper of this party whose name is `name` in any case, "" when
        none is (the module names a helper as the row wrote it)."""
        low = str(name).lower()
        return next((h for h in self.helpers if h.lower() == low), "")

    def drop(self, names) -> None:
        """Take these helpers out of the party, and their yes rows with them."""
        gone = set(names)
        self.helpers = tuple(h for h in self.helpers if h not in gone)
        self.answers = {n: i for n, i in self.answers.items() if n not in gone}

    def met(self) -> None:
        self.meeting = False

    def form(self, now) -> None:
        """The party is formed: no step stopped it, whatever an earlier
        refusal of the leader said."""
        self.outcome = ""
        self.meeting = False
        self.formed_at = now
        self.deadline = now + PARTY_SECONDS

    def left(self, now) -> float:
        """Seconds before the party's clock runs out."""
        return PARTY_SECONDS if self.deadline is None else self.deadline - now


class Board:
    """What the class quest parties have done, kept in memory by the bridge.

    A restart forgets it: the module's own parties end by themselves within 30
    minutes, and the ask rows run out. Times are seconds on one monotonic
    clock. The one exception is `roads`, the refused roads (refuse_road): the
    bridge passes a mapping that keeps them across a restart (#2071), because
    a road that stays refused does not stop being refused when the bridge is
    redeployed."""

    def __init__(self, roads=None):
        self.parties: dict = {}
        self._refused: dict = {}
        self._failures: dict = {}
        self._cooling: dict = {}
        self._roads: dict = {} if roads is None else roads
        self._missed: dict = {}
        self._unsupported_until = 0.0

    def runs(self) -> list:
        return list(self.parties.values())

    def names(self) -> set:
        return classask.held_names(self.parties.values())

    def partied_asks(self) -> set:
        return {p.ask_id for p in self.parties.values()}

    def begin(self, run: PartyRun) -> None:
        self.parties[run.leader] = run

    def end(self, run: PartyRun, now, done) -> None:
        """The party is over: its members are free at once. A party that formed
        and did not finish its quest keeps its asker from asking again for
        ENDED_COOLDOWN_MINUTES."""
        self.parties.pop(run.leader, None)
        if run.formed_at is not None and not done:
            self.cool(run.leader, now, ENDED_COOLDOWN_MINUTES)

    def refuse(self, ask_id, name) -> None:
        self._refused.setdefault(int(ask_id), set()).add(str(name))

    def miss_helper(self, run: PartyRun, name: str, now: float) -> None:
        """Pass over a helper that missed this quest on the next ask."""
        self._missed[(int(run.quest), str(name))] = now + MEET_MISS_SECONDS

    def refused(self) -> dict:
        return {k: frozenset(v) for k, v in self._refused.items()}

    def fail(self, ask_id) -> int:
        """One more failure for this ask; the count so far."""
        self._failures[int(ask_id)] = self._failures.get(int(ask_id), 0) + 1
        return self._failures[int(ask_id)]

    def give_up(self, ask_id) -> None:
        """Count the ask out at once: its failures reach MAX_FAILURES."""
        self._failures[int(ask_id)] = MAX_FAILURES

    def refuse_road(self, run, members=None) -> None:
        """Keep members' refused roads: their quest, level and map when the
        module refused the way for good (refused_road_members). The road stays
        refused at that quest, level and map (#2071). A different map lifts
        the hold temporarily; a different level forgets it. A cooldown is not
        enough: a member asked again from the same place, three hours apart,
        with the same road under it."""
        names = (run.leader,) if members is None else tuple(members)
        for name in names:
            context = run.route_context.get(name)
            if context is None and name == run.leader:
                context = (run.level, run.map_id)
            if context is None:
                continue
            level, map_id = context
            if int(level) > 0:
                self._roads[name] = (int(run.quest), int(level), int(map_id))

    def road_refused(self, helps) -> set:
        """The members among `helps` still on the road that was refused for
        them. A level change forgets the refusal. A different map or quest
        lifts the hold without erasing the old road."""
        held = set()
        for h in helps:
            road = self._roads.get(h.member)
            if road is None:
                continue
            if road[1] != int(h.level):
                del self._roads[h.member]
            elif road[2] == int(h.map_id) and road[0] == int(h.move.quest):
                held.add(h.member)
        return held

    def road_refused_helpers(self, mates, now=None) -> dict:
        """Quest id -> mates whose road was refused or recently missed."""
        refused = {}
        if now is not None:
            self._missed = {
                key: until for key, until in self._missed.items() if until > now
            }
        for mate in mates:
            name = mate.name
            road = self._roads.get(name)
            if road is None:
                continue
            level = int(mate.member.level)
            map_id = int(mate.member.map_id)
            if road[1] != level:
                del self._roads[name]
                continue
            if road[2] == map_id:
                refused.setdefault(road[0], set()).add(name)
        if now is not None:
            known = {mate.name for mate in mates}
            for (quest, name), _until in self._missed.items():
                if name in known:
                    refused.setdefault(quest, set()).add(name)
        return {quest: frozenset(names) for quest, names in refused.items()}

    def failures(self, ask_id) -> int:
        return self._failures.get(int(ask_id), 0)

    def exhausted(self, ask_id) -> bool:
        return self.failures(ask_id) >= MAX_FAILURES

    def cool(self, name, now, minutes) -> None:
        self._cooling[str(name)] = now + float(minutes) * 60.0

    def cooling(self, now) -> set:
        self._cooling = {n: t for n, t in self._cooling.items() if t > now}
        return set(self._cooling)

    def seats(self, now) -> bool:
        """False while this worldserver is known not to carry the party verbs."""
        return now >= self._unsupported_until

    def mark_unsupported(self, now) -> None:
        self._unsupported_until = now + guildroute.WALK_UNSUPPORTED_SECONDS

    def prune(self, live_ids) -> None:
        """Forget what was kept for asks that are over."""
        keep = {int(i) for i in live_ids} | self.partied_asks()
        for table in (self._refused, self._failures):
            for ask_id in [i for i in table if i not in keep]:
                del table[ask_id]


# --- who forms a party now --------------------------------------------------------------


def _minutes_since(when, now) -> float:
    if when is None or now is None:
        return 1e9
    return (now - when).total_seconds() / 60.0


def _at(mate):
    """What classquest.objective_spot reads of a member: where it stands."""
    return types.SimpleNamespace(
        map_id=mate.member.map_id,
        x=0.0 if mate.x is None else mate.x,
        y=0.0 if mate.y is None else mate.y,
    )


def _standing(ask, yes_by_ask, gone, free, taken) -> list:
    """The yes rows of one ask that stand: the member is free, its yes was not
    taken back this pass and it is on no other party."""
    return [
        y
        for y in yes_by_ask.get(ask.id, [])
        if y.id not in gone and y.member in free and y.member not in taken
    ]


def _ready(ask, standing, now) -> bool:
    wanted = max(1, len(ask.roles_needed))
    if len(standing) >= wanted:
        return True
    return (
        bool(standing) and _minutes_since(ask.created_at, now) >= PARTIAL_WAIT_MINUTES
    )


def plan_starts(asks, answers, quest_pass, helps, free, board, now, clock, book=None):
    """The parties to form now: one PartyRun per quest ask that has its answers
    (all it asked for, or some of them once PARTIAL_WAIT_MINUTES have passed),
    a leader and helpers free to it, and an objective spawn to walk to.

    asks         every overseer_guild_ask row; answers the answer rows
    quest_pass   the guildsocial.Pass classask.plan_pass made: asks it ends and
                 yeses it takes back are left alone
    helps        classquest.Help rows; free  name -> guildsocial.Mate
    board        the Board; clock  its monotonic now; now  the database's clock

    It returns only the parties, as it always has; the bridge calls plan for
    the skip notes as well.
    """
    return plan(asks, answers, quest_pass, helps, free, board, now, clock, book)[0]


def _skip_note(ask, need, why) -> str:
    return "%s's %s ask is full and no party is formed for it: %s" % (
        ask.asker,
        need.move.title,
        why,
    )


def _taken_why(ask, board, taken) -> str:
    """Why the asker cannot lead a party for this ask now, "" when it can: it
    is in another party, or this ask's failures are used up."""
    if ask.asker in board.parties or ask.asker in taken:
        return "%s is in another class quest party" % ask.asker
    if board.exhausted(ask.id):
        return "its party failed %d times and the ask is given up" % MAX_FAILURES
    return ""


def _asker_need(ask, ended, partied, free, by_member):
    """The asker's classquest.Help when this ask is live, not ended, not yet
    partied, its asker free and still on the ask's quest; None otherwise."""
    if (
        ask.state not in LIVE_ASKS
        or ask.id in ended
        or ask.id in partied
        or ask.asker not in free
    ):
        return None
    need = by_member.get(ask.asker)
    if need is None or need.move.quest != classask.quest_of(ask):
        return None
    return need


def _yes_by_ask(answers) -> dict:
    """ask id -> its yes rows."""
    out: dict = {}
    for a in answers or ():
        if a.state == YES:
            out.setdefault(a.ask_id, []).append(a)
    return out


def _run(ask, need, standing, spot, free) -> PartyRun:
    chosen = standing[:MAX_HELPERS]
    names = (ask.asker,) + tuple(y.member for y in chosen)
    route_context = {
        name: (
            int(free[name].member.level),
            int(free[name].member.map_id),
        )
        for name in names
        if name in free
    }
    return PartyRun(
        ask.id,
        ask.asker,
        tuple(y.member for y in chosen),
        need.move.quest,
        need.move.title,
        spot,
        {y.member: y.id for y in chosen},
        level=int(getattr(need, "level", 0) or 0),
        map_id=int(getattr(need, "map_id", 0) or 0),
        route_context=route_context,
        objective=need.objective,
    )


def _plan_ask(ask, need, board, taken, filled, yes_by_ask, gone, free, now, book):
    """Return a party or a skip note for one live ask, if either is ready."""
    why = _taken_why(ask, board, taken)
    if why:
        if ask.state == FILLED or ask.id in filled:
            return None, _skip_note(ask, need, why)
        return None, None
    standing = _standing(ask, yes_by_ask, gone, free, taken)
    if not _ready(ask, standing, now):
        return None, None
    spot = classquest.objective_spot(
        book, need.move, _at(free[ask.asker]), objective=need.objective
    )
    if spot is None:
        return None, _skip_note(
            ask, need, "its objective has no spawn for a party to walk to"
        )
    return _run(ask, need, standing, spot, free), None


def plan(asks, answers, quest_pass, helps, free, board, now, clock, book=None):
    """(plan_starts' parties, notes): each note names a filled ask that gets no
    party this pass and why (its asker is taken, its failures are used up, or
    its objective has no spawn to walk to), so no full ask waits in silence.
    The per-ask checks live in _asker_need, _plan_ask and _plan_asks so each
    piece stays small enough to read on its own."""
    if not board.seats(clock):
        return (), ()
    ended = {a for a, _who, _line in quest_pass.expire} | set(quest_pass.cancel)
    by_member = {}
    for h in helps:
        by_member.setdefault(h.member, h)
    return _plan_asks(
        asks, answers, quest_pass, ended, by_member, free, board, now, book
    )


def _plan_asks(asks, answers, quest_pass, ended, by_member, free, board, now, book):
    """plan's walk over the quest asks in id order: (parties, skip notes)."""
    gone = set(quest_pass.withdraw)
    yes_by_ask = _yes_by_ask(answers)
    taken = set(board.names())
    partied = board.partied_asks()
    filled = set(quest_pass.filled)
    starts, notes = [], []
    for ask in sorted(classask.quest_asks(asks), key=lambda a: a.id):
        need = _asker_need(ask, ended, partied, free, by_member)
        if need is None:
            continue
        run, note = _plan_ask(
            ask, need, board, taken, filled, yes_by_ask, gone, free, now, book
        )
        if note:
            notes.append(note)
        if run:
            taken.update(run.names())
            starts.append(run)
    return tuple(starts), tuple(notes)


def ask_held(held, board) -> dict:
    """`held` as classask.plan_pass should read it: a member of a party that is
    meeting or up is free to its ask though the core now reads it as grouped
    (or fighting on its way).
    Any other reason (offline, dead, in an instance) still holds it, and the ask
    is then cancelled, which ends the party."""
    mine = board.names()
    return {
        n: why
        for n, why in held.items()
        if not (n in mine and (why == guildrun.GROUPED or why in PASSING))
    }
