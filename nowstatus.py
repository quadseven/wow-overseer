"""What each streamed character is doing, and what it is waiting for.

WHY THIS EXISTS. The Watch tab showed "in Stormwind" or "inside an instance"
under a live picture. A character standing still for eight minutes looked
exactly like a character that was working, and nobody could tell a hold from a
fault. This module turns facts that already exist into one plain sentence,
"Doing: <what>. Waiting for: <what> (for 4 min).", and into the last few
steps behind it.

TWO KINDS OF SOURCE, CHOSEN BY WHERE THE FACT LIVES.

  tables the site already reads    the roster's job and aim, the module's intent
                                   book (`overseer_family_intent`: who holds the
                                   leader's walk, to where, since when, and the
                                   state of each member). Composed on the site,
                                   every request, with nothing stored.

  reasons that live only in logs   "waits for bag room", "withheld: bags are
                                   near full", "no guest at ...". The bridge
                                   writes these itself, as INFO lines, and
                                   nothing else records them. A `NowTap` on the
                                   bridge's logger classifies those lines and a
                                   bridge loop stores them as steps in
                                   `overseer_now_step`.

THE WORLDSERVER MODULE'S OWN LOG LINES ARE NOT IN THE SECOND KIND. The bridge
cannot read another process's log, so a refused walk or a post-revival hold is
visible here only through what the module publishes in its intent book (the
owner, the aim and how long it has held). A walk that keeps ending and starting
again shows as a count of restarts, which is a fact, instead of a reason, which
would be a guess.

NO REASON IS A VISIBLE ANSWER. When nothing explains a still character the
sentence says "Idle: no errand and no hold found". A blank would read as a
healthy character; a sentence that names the gap makes the gap a bug report.

PURE: strings and numbers in, strings and numbers out. The suite calls it with
no database, no clock and no browser.
"""

from __future__ import annotations

import logging
import re

import jev_family_intent
import threading
from collections import deque
from dataclasses import dataclass

import places
import situation

# --------------------------------------------------------------------- storage --

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS overseer_now_step ("
    " id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,"
    " subject VARCHAR(24) NOT NULL,"
    " scope ENUM('character','family') NOT NULL,"
    " kind VARCHAR(24) NOT NULL,"
    " doing VARCHAR(200) NOT NULL,"
    " waiting VARCHAR(200) NOT NULL DEFAULT '',"
    " occurrences INT UNSIGNED NOT NULL DEFAULT 1,"
    " first_seen TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,"
    " last_seen TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,"
    " PRIMARY KEY (id),"
    " KEY idx_subject (subject, last_seen),"
    " KEY idx_last (last_seen)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"
)
INSERT_SQL = (
    "INSERT INTO overseer_now_step (subject, scope, kind, doing, waiting) "
    "VALUES (%s, %s, %s, %s, %s)"
)
BUMP_SQL = (
    "UPDATE overseer_now_step SET occurrences = occurrences + 1, last_seen = NOW() "
    "WHERE id = %s"
)
# The same step stored by an earlier bridge: a restart empties the in-memory
# map, and a fresh row would restart every clock read from first_seen.
FIND_SQL = (
    "SELECT id FROM overseer_now_step WHERE subject = %s AND scope = %s "
    "AND kind = %s AND doing = %s AND waiting = %s "
    "AND last_seen > NOW() - INTERVAL %s SECOND ORDER BY id DESC LIMIT 1"
)
PRUNE_SQL = "DELETE FROM overseer_now_step WHERE last_seen < NOW() - INTERVAL %s HOUR"
READ_SQL = (
    "SELECT subject, scope, kind, doing, waiting, occurrences, "
    "UNIX_TIMESTAMP(first_seen) AS first_at, UNIX_TIMESTAMP(last_seen) AS last_at, "
    "UNIX_TIMESTAMP() AS now_at FROM overseer_now_step "
    "WHERE last_seen > NOW() - INTERVAL %s HOUR ORDER BY last_seen DESC, id DESC "
    "LIMIT 600"
)
KEEP_HOURS = 6
# An identical step seen again inside this window is the same step, bumped.
SAME_STEP_SECONDS = 900
# A vendor wait's sightings come at most every 600 s (the say-once line, bridge
# _VENDOR_REACH_SAID_SECONDS) on a 300 s vendor cycle, so one wait can sit 900 to
# 1800 s between its rows (dev realm 2026-12-07: 14 of 51 gaps). Its window is
# the trip's own bound, so one wait keeps one clock.
VENDOR_WAIT_CONTINUITY_SECONDS = 1800
MAX_CONTINUITY_SECONDS = max(SAME_STEP_SECONDS, VENDOR_WAIT_CONTINUITY_SECONDS)


def continuity_seconds(kind: str) -> int:
    """How long an identical step still counts as the same step. One rule for
    every kind; only the vendor wait has the longer window."""
    if kind == "no_vendor":
        return VENDOR_WAIT_CONTINUITY_SECONDS
    return SAME_STEP_SECONDS


# A step older than this no longer describes what the character is doing now.
FRESH_SECONDS = 600
# Guild jobs sleep this long after each pass. Keep an idle roster's last
# observed class hold visible through that interval and one pass's grace.
GUILD_JOBS_DEFAULT_CYCLE_SECONDS = 900
# Two cycles plus the freshness margin. A family's pass is written about every
# 30 minutes on the live realm (2026-12-09), more than one cycle with its grace,
# so one cycle plus grace let the last reason expire before the next pass and
# the seat read "Idle: no errand and no hold found" for part of every cycle.
CLASS_HOLD_HISTORY_SECONDS = 2 * GUILD_JOBS_DEFAULT_CYCLE_SECONDS + FRESH_SECONDS
CLASS_QUEST_HELD = "class_quest_held"
PLANNER_HELD = "planner_held"
SHEET_STEPS = 5

# ----------------------------------------------------------------- the log tap --


@dataclass(frozen=True)
class Step:
    subject: str
    scope: str  # "character" or "family"
    kind: str
    doing: str
    waiting: str = ""


def _standin_words(why: str) -> str:
    """How a stand-in log line is said. Most of them are the pass explaining
    why nobody sits out, so only one that names a short party says so."""
    said = re.sub(r" ?\(spell \d+\)", "", why)
    return ("Running short-handed: " if "-handed" in why else "Stand-in: ") + said


# Each rule: pattern over the bridge's INFO message, then how to say it. The
# patterns are anchored on the start of the message so another line that merely
# mentions a name never matches. Every message here is one the bridge writes
# itself (the tests carry a real example of each).
_RULES = (
    (
        re.compile(r"^(?:questers|guild jobs): (?P<s>\w+) held: (?P<why>.+)$"),
        "character",
        PLANNER_HELD,
        lambda m: ("Waiting for a quest errand", m["why"]),
    ),
    (
        re.compile(r"^guild class quest: (?P<s>\w+) held: (?P<why>.+)$"),
        "character",
        CLASS_QUEST_HELD,
        lambda m: ("Waiting for a class quest", m["why"]),
    ),
    (
        re.compile(
            r"^economy: vendor aim yielded; bag room could not be freed "
            r"within the bounded wait; leader=(?P<s>\w+)"
        ),
        "character",
        "bag_room_yield",
        lambda m: (
            "Yielding a vendor trip",
            "bag room could not be freed within two hours",
        ),
    ),
    (
        re.compile(
            r"^dungeon quests: (?P<s>\w+)'s family waits for bag room; (?P<why>.+)$"
        ),
        "family",
        "bag_room",
        lambda m: (
            "Clearing bag space before the dungeon quests",
            "bag room (" + m["why"] + ")",
        ),
    ),
    (
        re.compile(r"^queue: (?P<s>\w+)'s family: withheld: (?P<why>.+)$"),
        "family",
        "queue_held",
        lambda m: ("Holding the next dungeon run back", m["why"]),
    ),
    (
        re.compile(
            r"^queue: (?P<s>\w+)'s family holds (?P<kw>\S+) while the family's "
            r"sell interlude runs"
        ),
        "family",
        "queue_held",
        lambda m: (
            "Selling before the " + m["kw"] + " run",
            "the sell interlude to finish",
        ),
    ),
    (
        # The record line holds its own "(0%)", and the bridge appends the
        # notes in a second pair: "holds (5 fought, 0 wiped (0%), ...) (six or
        # more empty slots: Zork 6)". A greedy match split them mid-way.
        re.compile(
            r"^pace: (?P<s>\w+)'s family: (?P<dg>.+?) holds "
            r"\((?P<why>[^()]*(?:\([^()]*\)[^()]*)*)\)(?: \((?P<note>.+)\))?$"
        ),
        "family",
        "pace_hold",
        lambda m: (
            "Holding the " + m["dg"] + " run",
            m["why"] + ("; " + m["note"] if m["note"] else ""),
        ),
    ),
    (
        # The Molten Core hold (mcorder.standing, #3805): the order stands
        # queued and the family prepares, so the tile says why the raid waits.
        re.compile(
            r"^moltencore: (?P<s>\w+)'s family: Molten Core waits: (?P<why>.+)$"
        ),
        "family",
        "raid_wait",
        lambda m: ("Preparing for Molten Core", m["why"]),
    ),
    (
        re.compile(r"^standin: (?P<s>\w+)'s family: (?P<why>.+)$"),
        "family",
        "standin",
        lambda m: (_standin_words(m["why"]), ""),
    ),
    (
        re.compile(r"^activity: (?P<s>\w+)'s family waits in town for its campaign"),
        "family",
        "town_wait",
        lambda m: ("Selling in town", "the family's dungeon campaign"),
    ),
    (
        re.compile(
            r"^town slot: (?P<s>\w+)'s campaign waits in town for bag room "
            r"\((?P<short>.+?) short of"
        ),
        "family",
        "town_wait",
        lambda m: (
            "Waiting in town",
            "bag room (" + m["short"] + " short of free slots)",
        ),
    ),
    (
        re.compile(
            r"^town slot: (?P<f>\w+)'s campaign owns the traveller (?P<s>\w+) "
            r"\((?P<what>.+?)\) - town errands wait"
        ),
        "character",
        "town_wait",
        lambda m: ("Held for the campaign", "the campaign to release the traveller"),
    ),
    (
        re.compile(
            r"^town slot: town errand takes the traveller (?P<s>\w+) for '(?P<aim>[^']*)'"
        ),
        "character",
        "town_errand",
        lambda m: ("Walking " + places.walk_words(m["aim"]) + " on a town errand", ""),
    ),
    (
        re.compile(
            r"^equip: (?P<s>\w+) keeps .+? over (?P<item>.+?): .+; tries again at (?P<due>\d{2}:\d{2})"
        ),
        "character",
        "equip_held",
        lambda m: (
            "Trying to wear " + m["item"],
            "the game to accept it (tries again at " + m["due"] + ")",
        ),
    ),
    (
        re.compile(
            r"^equip: (?P<s>\w+) still carries (?P<item>.+?) after (?P<n>\d+) "
            r"equip command\(s\); held until"
        ),
        "character",
        "equip_held",
        lambda m: (
            "Trying to wear " + m["item"],
            "the game to accept it (" + m["n"] + " tries)",
        ),
    ),
    # An upgrade left in the bags for want of room (gear._room_note, #1088),
    # while the room may still be made: at most gear.ROOM_WAIT_MINUTES, then
    # the upgrade is settled with a plain reason ("waits for bag room"), which
    # is no stuck reason. Without this the member carried it unworn for days
    # and no reader saw it: Bonk and Cronk 4.8 days, Gorvash and Blingz.
    (
        re.compile(
            r"^equip: (?P<s>\w+) leaves (?P<item>.+?) in its bags: putting it on"
            r"(?: over .+)? needs (?P<n>\d+) free bag slot\(s\) and it has "
            r"(?P<free>\d+)$"
        ),
        "character",
        "equip_held",
        lambda m: (
            "Trying to wear " + m["item"],
            "room in its bags ("
            + m["n"]
            + " free slot(s) needed, "
            + m["free"]
            + " free)",
        ),
    ),
    (
        re.compile(
            r"^economy: (?P<n>\d+) carried candidate\(s\) for (?P<s>\w+) but no "
            r"vendor within reach"
        ),
        "character",
        "no_vendor",
        lambda m: ("Carrying things to sell", "a vendor within reach"),
    ),
    (
        re.compile(
            r"^bank bags: (?P<s>\w+) buys bank bag slot .* it waits for a banker"
        ),
        "character",
        "bank_wait",
        lambda m: ("Buying a bank bag slot", "a banker"),
    ),
    (
        re.compile(
            r"^guild social: (?P<s>\w+)'s group waits: (?P<who>.+?) still in combat"
        ),
        "character",
        "group_wait",
        lambda m: ("Forming a dungeon group", m["who"] + " to leave combat"),
    ),
)


def classify(message: str) -> list[Step]:
    """The steps one bridge log line carries, or none."""
    text = str(message or "").strip()
    for pattern, scope, kind, say in _RULES:
        m = pattern.match(text)
        if m:
            doing, waiting = say(m)
            return [Step(m["s"], scope, kind, doing[:200], waiting[:200])]
    return []


class NowTap(logging.Handler):
    """Collects classified steps from the bridge's logger, without I/O.

    A handler that wrote to the database would put a query inside every log
    call on whatever thread logged; this only appends to a bounded deque, and
    the bridge's own loop drains it.
    """

    def __init__(self, maxlen: int = 400):
        super().__init__(level=logging.INFO)
        self._steps: deque = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            steps = classify(record.getMessage())
        except Exception:  # a tap must never break the log call it listens to
            self.handleError(record)
            return
        if steps:
            with self._lock:
                self._steps.extend(steps)

    def drain(self) -> list[Step]:
        with self._lock:
            out = list(self._steps)
            self._steps.clear()
        return out


def intent_steps(
    prev: dict | None, row: dict, creatures: dict | None = None
) -> list[Step]:
    """The steps a change in the module's intent book represents.

    `prev` and `row` are rows of `overseer_family_intent` as the bridge reads
    them (`current_for` is the seconds the present intent has held). A change
    records what ended and what took over: the second sentence is what the
    world answered to the first. Neither carries a duration, so a loop of the
    same two sentences is one pair of steps with a count, not a stream of rows. The first sighting of a
    row records only what holds now.
    """
    who = str(row.get("leader_name") or "")
    if not who:
        return []
    key = _intent_key(row)
    held = key[0] not in ("", "none")
    if prev is None:
        return [_took(who, row, creatures)] if held else []
    # The same walk begun again shows as a shorter age than the last look.
    restarted = key == _intent_key(prev) and _age(row) + 2 < _age(prev)
    if key == _intent_key(prev) and not restarted:
        return []
    out = []
    if _intent_key(prev)[0] not in ("", "none"):
        try:
            arrived = (
                prev.get("current_owner") in _ERRAND_OWNERS
                and float(prev.get("goal_yards")) <= situation.ARRIVED_YARDS
            )
        except (TypeError, ValueError):
            arrived = False
        event = "arrived" if arrived else "ended"
        out.append(
            Step(
                who,
                "character",
                INTENT_ENDED,
                "%s %s (it was %s)"
                % (_owner(prev), event, _walk_words(prev, creatures)),
            )
        )
    if held:
        out.append(_took(who, row, creatures))
    return out


def _took(who: str, row: dict, creatures: dict | None = None) -> Step:
    return Step(
        who,
        "character",
        "intent",
        "%s took over: %s" % (_owner(row), _walk_words(row, creatures)),
    )


def _age(row: dict) -> int:
    try:
        return int(row.get("current_for") or 0)
    except (TypeError, ValueError):
        return 0


def _intent_key(row: dict) -> tuple:
    return (
        str(row.get("current_kind") or ""),
        str(row.get("current_owner") or ""),
        str(row.get("current_target") or ""),
    )


def _owner(row: dict) -> str:
    owner = str(row.get("current_owner") or "")
    return _OWNER_WORDS.get(owner, owner or "the module")


# The leader's stored ended walks, read for the movement pass (#4558).
WALK_ENDS_SQL = (
    "SELECT id, doing, occurrences, UNIX_TIMESTAMP(first_seen) AS first_at, "
    "UNIX_TIMESTAMP(last_seen) AS last_at, UNIX_TIMESTAMP() AS now_at "
    "FROM overseer_now_step "
    "WHERE subject = %s AND scope = 'character' AND kind = %s"
)
# Whose walks are errands: not a fetch, a regroup or a quest.
_ERRAND_OWNERS = ("town trip", "travel column")


def errand_walks(rows) -> list:
    """(id, occurrences, seconds since the first, seconds since the last) for
    each of WALK_ENDS_SQL's rows that is an errand walk's end."""
    prefixes = tuple("%s ended (" % _OWNER_WORDS[o] for o in _ERRAND_OWNERS)
    return [
        (
            int(r["id"]),
            int(r["occurrences"]),
            int(r["now_at"]) - int(r["first_at"]),
            int(r["now_at"]) - int(r["last_at"]),
        )
        for r in rows
        if str(r["doing"]).startswith(prefixes)
    ]


# --------------------------------------------------------------------- wording --


def aim_words(target: str, creatures: dict | None = None) -> str:
    """A module aim in words: `trigger:194` is "the way out of Shadowfang
    Keep", `at:0:-3898,-597,5` "the Menethil Harbor docks (Wetlands)", a
    creature entry its name (places.aim_place)."""
    return places.aim_place(target, creatures)


# Words the module and the bridge use for their own parts, as a reader says
# them: the travel column is the roster column that holds a walk's aim.
_OWNER_WORDS = {
    "travel column": "the errand walk",
    "quest drive": "the quest drive",
    "town trip": "the town trip",
    "dungeon run": "the dungeon run",
}
_REWORD = (
    (
        re.compile(r"walking to trigger (\d+)", re.I),
        lambda m: _cap(m[0], "walking " + places.walk_words("trigger:" + m[1])),
    ),
    # Stored steps were written by older bridges as "walking to creature
    # 8122": said honestly as it is read, with the number, never a bare id.
    # ("an unnamed creature (8122)" carries parens, so this never matches a
    # line already said right.)
    (
        re.compile(r"(?<!unnamed )creature (\d+)"),
        lambda m: "an unnamed creature (%s)" % m[1],
    ),
    (
        re.compile(r"the vendor trip keeps the travel column"),
        lambda m: "the vendor trip goes first and holds the leader's walk",
    ),
    (
        re.compile(r"^(travel column|quest drive|town trip|dungeon run)\b"),
        lambda m: _cap("A", _OWNER_WORDS[m[1]]),
    ),
)


def _cap(like: str, text: str) -> str:
    return text[:1].upper() + text[1:] if like[:1].isupper() else text


def reword(text: str) -> str:
    """A stored step's text with the module's ids and part names said in
    words. Steps are kept KEEP_HOURS and were written by older bridges too,
    so "walking to trigger 194" is named as it is read, not only as new rows
    are written."""
    out = str(text or "")
    for pattern, say in _REWORD:
        out = pattern.sub(say, out)
    return out


def duration_words(seconds) -> str:
    """4 min, 40 s, 2 h 5 min: short, and never a negative."""
    try:
        s = max(0, int(seconds))
    except (TypeError, ValueError):
        return "an unknown time"
    if s < 90:
        return "%d s" % s
    if s < 3600:
        return "%d min" % round(s / 60)
    return "%d h %d min" % (s // 3600, (s % 3600) // 60)


_KIND_WORDS = {
    "quest": "working its quests",
    "economy": "walking to {aim} for upkeep",
    "errand": "walking to {aim} on a town errand",
    "respec": "walking to its class trainer to reset talents",
    "training": "walking to {aim} so a member can train",
    "regroup": "holding still for a member walking back",
    "fetch": "walking back for a member held far away",
    "hearth": "heading home to its inn",
    "dungeon": "walking to {aim} for the dungeon run",
    "operator": "following an operator's order to {aim}",
}
# How a stored step ends when the walk is the dungeon run's own.
_DUNGEON_WALK_TAIL = _KIND_WORDS["dungeon"].rsplit("}", 1)[1]


def _walk_words(row: dict, creatures: dict | None = None) -> str:
    kind = str(row.get("current_kind") or "")
    pattern = _KIND_WORDS.get(kind, kind or "nothing")
    walk = places.walk_words(row.get("current_target"), creatures)
    return pattern.replace("walking to {aim}", "walking " + walk).format(
        aim=aim_words(row.get("current_target"), creatures)
    )


# The member state the module writes for a member it is doing nothing else with:
# it follows its leader (mod-overseer MemberStateWord's last answer).
FOLLOWING = "following"
_MEMBER_STATES = {
    FOLLOWING: ("Following {leader}", "{leader} to move on"),
    "on an errand of its own": ("On an errand of its own", "the errand to finish"),
    "walking back": ("Walking back to {leader}", "the walk back to {leader} to finish"),
    "held too far to walk": (
        "Held where it stands, too far to walk back",
        "{leader} to come back for it",
    ),
    "held off a deadly walk": (
        "Held back from a deadly walk",
        "{leader} to find a safer way",
    ),
    # mod-overseer MemberStateWord's words, as it writes them today.
    "held off a walk that kept killing it": (
        "Held back from a walk that kept killing it",
        "{leader} to find a safer way",
    ),
    "held where it stands, too far to walk back": (
        "Held where it stands, too far to walk back",
        "{leader} to come back for it",
    ),
    "walking back to the leader": (
        "Walking back to {leader}",
        "the walk back to {leader} to finish",
    ),
    "walking to the inn": ("Walking to the inn", ""),
    "held still": ("Held still", "the hold to end"),
    "fighting": ("Fighting", "the fight to end"),
    "not in the world": ("Not in the world", "a login"),
    "dead": ("Dead", "a release or a resurrection"),
}


# ------------------------------------------------------------------- composing --


def member_states(rows) -> dict:
    """name -> (leader, state, detail) from every `members_state` column."""
    out = {}
    for r in rows or ():
        leader = str(r.get("leader_name") or "")
        for line in str(r.get("members_state") or "").splitlines():
            parts = line.split("|", 2)
            if len(parts) >= 2 and parts[0].strip():
                out[parts[0].strip()] = (
                    leader,
                    parts[1].strip(),
                    (parts[2] if len(parts) > 2 else "").strip(),
                )
    return out


def _roster_families(roster):
    by_name = {str(r.get("name")): r for r in roster or ()}
    families = {}
    for n, r in by_name.items():
        families.setdefault(str(r.get("family") or n), []).append(n)
    return by_name, families


def _intent_age(row):
    """The row's module_age in seconds, or None when it is missing or not a number."""
    try:
        return int(row.get("module_age"))
    except (TypeError, ValueError):
        return None


def _is_fresh_intent(row):
    age = _intent_age(row)
    return age is not None and age <= jev_family_intent.FRESH_SECONDS


def _current_intents(intents, by_name, families):
    current_leaders = {}
    for family, family_names in families.items():
        lead = next((n for n in family_names if by_name[n].get("lead")), None)
        current_leaders[family] = lead or family_names[0]
    return [
        r
        for r in intents or ()
        if _is_fresh_intent(r)
        and current_leaders.get(str(r.get("family") or ""))
        == str(r.get("leader_name") or "")
    ]


def _attach_steps(facts, families, steps):
    for s in steps or ():
        subject = str(s.get("subject"))
        targets = (
            [subject] if s.get("scope") == "character" else families.get(subject, [])
        )
        for n in targets:
            if n in facts:
                facts[n]["steps"].append(s)


def build_facts(names, roster, intents, steps, now_at=None, creatures=None) -> dict:
    """name -> the facts `compose` reads, from the three table reads.

    `roster` is a list of overseer_roster rows, `intents` the intent-book rows,
    `steps` the stored steps (READ_SQL rows) and `now_at` the database clock in
    epoch seconds, the same clock the steps' times are read on. Each step is offered to the
    character it names and to every character of the family it names.
    `creatures` names numeric aims the way places.aim_place reads them:
    entry -> a name or a naming row.
    """
    by_name, families = _roster_families(roster)
    current_intents = _current_intents(intents, by_name, families)
    leaders = {str(r.get("leader_name")): r for r in current_intents}
    members = member_states(current_intents)
    facts = {}
    for n in names:
        member = members.get(n)
        facts[n] = {
            "roster": by_name.get(n),
            "intent": leaders.get(n),
            "member": member,
            "leader_roster": by_name.get(member[0]) if member else None,
            "steps": [],
            "now_at": now_at,
            "creatures": creatures,
        }
    _attach_steps(facts, families, steps)
    return facts


# Steps that note a side hold and never say what the character is doing: the
# equip pass holding a piece back rides along while the member walks, fights or
# runs a dungeon, and read as its whole state it showed ten members "stuck".
# A stand-in note is the craft pass talking about one member and an ended walk
# is the past: neither says what anyone is doing now, and both stay on the sheet.
INTENT_ENDED = "intent_end"
SIDE_KINDS = frozenset(
    {"equip_held", "bank_wait", "standin", INTENT_ENDED, PLANNER_HELD}
)
# The side notes that may still speak when nothing else does. The bank bag slot
# note is left out on purpose: the slot is bought on any banker visit and holds
# nothing, so "waiting for a banker" is never a true answer, even alone.
SPEAKS_ALONE = frozenset({"equip_held"})


def _main(steps):
    return [s for s in steps if s.get("kind") not in SIDE_KINDS]


def _fresh(steps, now_at):
    return [s for s in steps if now_at - int(s.get("last_at") or 0) <= FRESH_SECONDS]


def _clock(f: dict, steps: list, now_at):
    """The database clock: the argument, else the facts', else a step's."""
    if now_at is None:
        now_at = int(f.get("now_at") or 0)
    if not now_at and steps and steps[0].get("now_at"):
        now_at = int(steps[0]["now_at"])
    return now_at


def _out_of_play(member: dict, f: dict):
    """Doing and waiting for a character who is gone, dead or fighting, else None."""
    if not member.get("present"):
        on = (f.get("roster") or {}).get("enabled", 1)
        return "Logged out", "a login" if on else "being switched on in the roster"
    if member.get("condition") == "dead":
        if member.get("life") == "ghost":
            return "Ghost", "a resurrection"
        return "Dead", "a release or a resurrection"
    if member.get("combat"):
        return "Fighting", "the fight to end"
    return None


def _stored_reason(fresh: list, doing: str, waiting: str, since):
    """A reason from a stored step beats a guess from the intent book, when it
    is still being repeated: the bridge writes the step again on every pass."""
    held = [s for s in fresh if s.get("waiting")]
    if not held:
        return doing, waiting, since
    top = held[0]
    return (doing or reword(top["doing"])), reword(top["waiting"]), int(top["first_at"])


def compose(member: dict, facts: dict | None, now_at: int | None = None) -> dict:
    """The sentence and the sheet for one character.

    Returns {"doing", "waiting", "for_s", "line", "steps"}; `for_s` is None
    when there is no clock to quote. Precedence for DOING: logged out, dead,
    fighting, a fresh step the bridge recorded for this character, the module's
    intent (leader) or member state, a fresh family step, the roster's job, and
    last the visible "Idle" answer.
    """
    f = facts or {}
    steps = list(f.get("steps") or ())
    now_at = _clock(f, steps, now_at)
    fresh = _fresh(steps, now_at) if now_at else []
    since = None
    stopped = _out_of_play(member, f)
    if stopped:
        doing, waiting = stopped
    else:
        doing, waiting, since = _live(member, f, _main(fresh), now_at)
        doing, waiting, since = _stored_reason(_main(fresh), doing, waiting, since)
        if not doing:
            side = [s for s in fresh if s.get("kind") in SPEAKS_ALONE]
            if side:
                doing, waiting, since = _from_step(side[0])
    if not doing:
        doing, waiting, since = "Idle", "no errand and no hold found", None
    elapsed = max(0, now_at - since) if (since is not None and now_at) else None
    return {
        "doing": doing,
        "waiting": waiting,
        "for_s": elapsed,
        "line": _sentence(doing, waiting, elapsed),
        "known": doing != "Idle",
        "steps": sheet(steps, now_at),
    }


# AN IDLE SEAT IS EARNED (#2178). A member with no step, no intent and no guild
# job used to read "Idle: no errand and no hold found" whatever it was doing:
# the bridge records no step for a guildmate in a guild run or one the module's
# own play is leveling. `idle_reading` re-reads such a member off records the
# bridge keeps: an active guild run, the newest level gained (overseer_level),
# and the raid tracker's next level milestone (roadtoragnaros, B: 40).
IN_RUN = "In a guild run"
OWN_PLAY = "Playing on its own"
STALLED = "Stalled"
READ_DOINGS = frozenset({IN_RUN, OWN_PLAY, STALLED})
MILESTONE_LEVEL = 40
STALL_SECONDS = 24 * 3600


def idle_reading(now: dict, in_run, level, last_level_at, now_at) -> dict:
    """`compose`'s answer for a member that came out Idle, re-read; anything
    else is returned as it is. Adds `stalled_s`: seconds without a level for a
    member below the milestone with none gained in STALL_SECONDS (a member with
    no level on record is stalled for at least that long), else None.
    """
    out = dict(now, stalled_s=None)
    if now.get("doing") != "Idle":
        return out
    since = None
    if last_level_at and now_at:
        since = max(0, int(now_at) - int(last_level_at))
    if in_run:
        doing, line, held = IN_RUN, "Doing: a guild run.", None
    elif since is not None and since < STALL_SECONDS:
        doing, held = OWN_PLAY, since
        line = "Playing on its own; last level %s ago." % duration_words(since)
    elif int(level or 0) < MILESTONE_LEVEL:
        held = max(since or 0, STALL_SECONDS)
        doing = STALLED
        line = "Stalled: no level gained for %s%s." % (
            "" if since is not None else "at least ",
            duration_words(held),
        )
        out["stalled_s"] = held
    else:
        return out
    return dict(out, doing=doing, waiting="", for_s=held, line=line, known=True)


def planner_hold_reason(facts: dict | None, now_at: int | None) -> str:
    """The member's recent planner reason, independent of its stall clock."""
    if not now_at:
        return ""
    for step in (facts or {}).get("steps") or ():
        if step.get("kind") == PLANNER_HELD:
            age = now_at - int(step.get("last_at") or 0)
            if 0 <= age <= CLASS_HOLD_HISTORY_SECONDS:
                return reword(step.get("waiting") or "").rstrip(".")
            break
    return ""


def idle_class_hold(now: dict, facts: dict | None, now_at: int | None) -> dict:
    """Show the last observed reason while a seat has no current activity."""
    if now.get("doing") != "Idle" or not now_at:
        return now
    for step in (facts or {}).get("steps") or ():
        if step.get("kind") == CLASS_QUEST_HELD and step.get("waiting"):
            age = now_at - int(step.get("last_at") or 0)
            if 0 <= age <= CLASS_HOLD_HISTORY_SECONDS:
                reason = reword(step["waiting"]).rstrip(".")
                line = f"Last class quest hold: {reason}."
                return dict(now, doing=line, line=line, waiting="", known=True)
            break
    return now


# The waiting text for a walk that keeps ending and restarting. apiv2/members.py
# matches on RESTART_WAITING, so both read the wording from here.
RESTART_WAITING = "the walk has ended and restarted"


def restart_words(restarts: int) -> str:
    """The waiting reason for a walk that has restarted this many times."""
    return "a way there; %s %d times" % (RESTART_WAITING, restarts)


def _from_intent(intent: dict, steps, now_at, creatures: dict | None = None):
    doing = _walk_words(intent, creatures)
    doing = doing[:1].upper() + doing[1:]
    age = intent.get("current_for")
    since = (now_at - int(age)) if (age is not None and now_at) else None
    restarts = _walk_restarts(steps, now_at)
    if restarts >= 3:
        return doing, restart_words(restarts), _first_restart(steps, now_at) or since
    target = str(intent.get("current_target") or "").strip()
    if target:
        return doing, "the walk " + places.walk_words(target, creatures), since
    return doing, "to get there", since


def _walk_words_of(text: str) -> str:
    """The walk a stored step names, as a Doing line: a 'took over' step
    names the walk it began, the sentence after the prefix, capitalized."""
    if " took over: " in text:
        return _cap("A", reword(text.split(" took over: ", 1)[1]))
    return reword(text)


def _from_step(step: dict):
    return (
        _walk_words_of(step["doing"]),
        reword(step.get("waiting")),
        int(step["first_at"]),
    )


def _from_member_state(state):
    leader, st, detail = state
    said = _MEMBER_STATES.get(st)
    if not said:
        return "In state '%s' with %s" % (st, leader), "", None
    doing = said[0].format(leader=leader)
    if detail:
        doing += " (" + _detail_words(detail) + ")"
    return doing, said[1].format(leader=leader), None


def followed(facts: dict | None, now: dict) -> tuple[str, str] | None:
    """(leader, yards) when `now`, compose's answer, is the plain following
    member state, else None. `yards` is the module's own word: a number, "another
    map", or "unknown" when the leader is not in the world."""
    state = (facts or {}).get("member")
    if not state or state[1] != FOLLOWING or not state[0]:
        return None
    leader = state[0]
    if now.get("waiting") != _MEMBER_STATES[FOLLOWING][1].format(leader=leader):
        return None
    return leader, state[2]


_JOB_WORDS = {"craft": "Crafting", "town run": "On a town run"}


def _from_job(roster: dict, creatures: dict | None = None):
    """The roster's word when no live source spoke. A travel aim is a walk
    outside a campaign; on one the coordinator parks members with aims that
    stay set while they stand still (agenda.errand)."""
    job = str(roster.get("job") or "")
    aim = str(roster.get("travel_npc") or "")
    if aim and not job.startswith("dungeon:"):
        return _cap("A", "walking " + places.walk_words(aim, creatures)), "", None
    return _job_phrase(roster), "", None


def _job_phrase(roster: dict) -> str:
    """The roster job as words, or '' for no job or the plain quest job."""
    job = str((roster or {}).get("job") or "")
    if job.startswith("dungeon:"):
        done = roster.get("dungeon_runs_done")
        wanted = roster.get("dungeon_runs_wanted")
        run = " (run %d of %d)" % (int(done) + 1, int(wanted)) if wanted else ""
        import council  # armory, which council pulls in, imports this module

        place = council.keyword_place(job.split(":", 1)[1])
        return "On the " + place + " campaign" + run
    if job in _JOB_WORDS:
        return _JOB_WORDS[job]
    if job and job != "quest":
        return "On the '" + job + "' job"
    return ""


def _intent_is_active(intent) -> bool:
    """True when the intent row names a current kind of work."""
    return bool(intent) and str(intent.get("current_kind") or "") not in ("", "none")


def _live(member, f, fresh, now_at):
    """Doing, waiting, since for a character in the world and not fighting."""
    intent = f.get("intent")
    steps = f.get("steps") or ()
    creatures = f.get("creatures")
    restarting = _from_restarts(intent, steps, now_at, creatures)
    if restarting:
        return restarting
    if _intent_is_active(intent):
        return _from_intent(intent, steps, now_at, creatures)
    return _from_scopes(f, fresh)


def _from_scopes(f, fresh):
    """A fresh character step, the member state, a fresh family step, then the job."""
    for scope in ("character", None, "family"):
        if scope is None:
            if f.get("member"):
                return _from_member_state(f["member"])
            continue
        mine = [s for s in fresh if s.get("scope") == scope]
        if mine:
            return _with_leader_job(f, mine[0], _from_step(mine[0]))
    return _from_job(f.get("roster") or {}, f.get("creatures"))


def _with_leader_job(f, step, said):
    """A follower's own intent step, led by its leader's job when it has one:
    the walk alone hides what the family is out doing. #1784"""
    member = f.get("member")
    if step.get("kind") != "intent" or not member or not member[0]:
        return said
    job = _job_phrase(f.get("leader_roster") or {})
    if not job:
        return said
    doing, waiting, since = said
    # A took-over walk was capitalized to stand alone; it now follows a clause.
    took = " took over: " in str(step.get("doing"))
    walk = doing[:1].lower() + doing[1:] if took else doing
    return "%s with %s; %s" % (job, member[0], walk), waiting, since


def _from_restarts(intent, steps, now_at, creatures: dict | None = None):
    """Doing, waiting, since for a walk that keeps restarting, or None."""
    restarts = _walk_restarts(steps, now_at)
    if restarts < 3:
        return None
    if _intent_is_active(intent):
        return _from_intent(intent, steps, now_at, creatures)
    doing = _walk_from_steps(steps) or "Walking"
    return doing, restart_words(restarts), _first_restart(steps, now_at)


def _walk_from_steps(steps):
    """The walk described by the newest 'took over' intent step, or ''."""
    for s in steps:
        if s.get("kind") == "intent":
            doing = str(s.get("doing") or "")
            if " took over: " in doing:
                walk = doing.split(" took over: ", 1)[1]
                out = reword(walk)
                return out[:1].upper() + out[1:]
    return ""


def _detail_words(detail: str) -> str:
    d = str(detail).strip()
    return d + " yards behind" if d.isdigit() else d


def _restarts(steps, now_at, window=900) -> int:
    n = 0
    for s in steps:
        if s.get("kind") == "intent" and " took over: " in str(s.get("doing")):
            if not now_at or now_at - int(s.get("last_at") or 0) <= window:
                n += int(s.get("occurrences") or 1)
    return n


def _is_resumed_default(doing: str) -> bool:
    """True for the quest drive taking the leader. It is the lowest-ranked
    intent, the one every higher walk hands the leader back to when it ends, so
    each hand-back is the default resuming, not a walk the leader could not
    finish. Counting it read a head that was merely between errands and dungeon
    walks as one whose walk "has ended and restarted" nine times."""
    return doing.split(" took over: ", 1)[0].removeprefix("the ") == "quest drive"


def _walk_restarts(steps, now_at, window=900) -> int:
    """The most times any ONE walk took over inside the window.

    A restart is the same walk begun again. Different walks taking the leader
    in turn (a vendor trip, then an errand leg, then the quest drive) are
    hand-overs that each finished, and summing them read a healthy family as
    "the walk has ended and restarted" with a count that was a sum of
    separate walks. The dungeon stall breaker keeps the sum in `restart_count`: its steps are one
    walk already.
    """
    per_walk: dict = {}
    for s in steps:
        doing = str(s.get("doing") or "")
        if (
            s.get("kind") == "intent"
            and " took over: " in doing
            and not _is_resumed_default(doing)
        ):
            if not now_at or now_at - int(s.get("last_at") or 0) <= window:
                walk = doing.split(" took over: ", 1)[1]
                per_walk[walk] = per_walk.get(walk, 0) + int(s.get("occurrences") or 1)
    return max(per_walk.values(), default=0)


def restart_count(steps, now_at, since_at=0, window=900, completed=()) -> int:
    """The restart fold above for the dungeon run's own walk, for a caller
    outside this module: the bridge's stall breaker judges a door by it
    (#2151).

    Only a walk the dungeon run took over counts, and only one begun at or
    after `since_at`, when the run being judged started. A town errand that
    keeps restarting is not this door refusing the leader, and a walk begun
    under an earlier run carries that run's restarts in its count.

    `completed` is the (started, ended) unix times of the leader's runs that
    ended `complete`. A walk that began inside one of those is the way OUT of a
    run that cleared its door (the exit trigger could not be walked and the
    exit hearth took over), and is not the door refusing the leader, so it is
    not counted.
    """

    def inside(first_at: int) -> bool:
        return any(int(a) <= first_at <= int(b) for a, b in completed or ())

    own = [
        s
        for s in steps
        if str(s.get("doing") or "").endswith(_DUNGEON_WALK_TAIL)
        and int(s.get("first_at") or 0) >= int(since_at or 0)
        and not inside(int(s.get("first_at") or 0))
    ]
    return _restarts(own, now_at, window)


def _first_restart(steps, now_at, window=900):
    firsts = [
        int(s["first_at"])
        for s in steps
        if s.get("kind") == "intent"
        and " took over: " in str(s.get("doing"))
        and not _is_resumed_default(str(s.get("doing")))
        and (not now_at or now_at - int(s.get("last_at") or 0) <= window)
    ]
    return min(firsts) if firsts else None


def _sentence(doing: str, waiting: str, elapsed) -> str:
    if doing == "Idle":
        return "Idle: " + waiting + "."
    if not waiting:
        return "Doing: %s. Waiting for: nothing it reports." % doing
    tail = "" if elapsed is None else " (for %s)" % duration_words(elapsed)
    return "Doing: %s. Waiting for: %s%s." % (doing, waiting, tail)


def sheet(steps, now_at: int) -> list[dict]:
    """The last few steps, newest first, each with a clock and how long ago."""
    out = []
    for s in steps[:SHEET_STEPS]:
        text = reword(s.get("doing"))
        if s.get("waiting"):
            text += ": waiting for " + reword(s["waiting"])
        last = int(s.get("last_at") or 0)
        out.append(
            {
                "at": last,
                "ago_s": max(0, now_at - last) if now_at else None,
                "times": int(s.get("occurrences") or 1),
                "text": text,
            }
        )
    return out


def unavailable() -> dict:
    """What a tile says when the step feed could not be read at all."""
    return {
        "doing": "Unknown",
        "waiting": "the status feed, which did not answer",
        "for_s": None,
        "line": "Doing: unknown. Waiting for: the status feed, which did not answer.",
        "known": False,
        "steps": [],
    }
