"""A family's dungeon campaign queue: run A N times, then B M times (#209).

A family's campaign on its own is one dungeon keyword (the roster's
`job = 'dungeon:<keyword>'`) and one cap (`dungeon_runs_wanted` against
`dungeon_runs_done`). Nothing moved a family on to its next dungeon when a
cap was reached, so an order like "Ragefire Chasm 50 times, then Wailing
Caverns 50 times" needed a person to switch it by hand a day or more in.

THE QUEUE IS AN ORDERED LIST OF (keyword, runs) PER FAMILY, held in a table
the bridge owns (TABLE below). The bridge's queue pass starts the head entry,
advances when the leader's `dungeon_runs_done` reaches the head's count, and
returns the family to `quest` when the list is empty. This module decides;
bridge.py and map_server.py only read rows in and run the statements named
here.

PER FAMILY, KEYED BY THE ROSTER'S `family` VALUE, which is the head's name
(decree.family_label says "Zug's family" off the same key). mod-overseer runs
one run coordinator today and is moving to one per family
(quadseven/mod-overseer#555); every family's queue is advanced off its own
leader's row either way, so nothing here changes when that lands. A realm
whose roster predates the `family` column has one family, keyed ''.

PURE MODULE: no MySQL, no Discord. Rows in, decisions and sentences out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

import achievements
import bag_pressure
import campaignplan
import council
import gearup
import jobs
import raidrun

TABLE = "overseer_dungeon_queue"

QUEUED = "queued"
ACTIVE = "active"
DONE = "done"
CANCELLED = "cancelled"
PENDING = (QUEUED, ACTIVE)

# The source every job row the queue writes carries, so the Decree's read-back
# and the log can tell a queue advance from any other job order.
SOURCE = "overseer:queue"
# The Molten Core first-kill order the bridge writes for itself (mcorder.py).
# It starts only once its raid can enter, so a queued one says so.
MC_FIRST_KILL_SOURCE = "overseer:mc-first-kill"
# Planner-chosen dungeon campaigns that yield to a queued raid once the
# current run ends (#2571). A person's order, a goal-item order, and a
# step-down campaign are excluded and keep their full turn.
RAID_YIELD_SOURCES = frozenset({campaignplan.SOURCE, campaignplan.SOURCE_JEV})


class StoneWait(str):
    """A raid withhold reason that is only the meeting-stone wait (#2571).

    Told apart by type rather than by reading its sentence: a stone wait ends
    by itself, so a yielding planner campaign finishes and returns to quest
    instead of staying on the dungeon and opening another run during the walk.
    """


# The campaign columns are SMALLINT UNSIGNED (decree.CAMPAIGN_CEILING says
# why), and an entry's count is written straight into dungeon_runs_wanted.
RUNS_CEILING = 65535

# A queue is a plan for days, not a playlist. Ten entries is more than the
# classic path has doors a family could use at one level, and a bound keeps a
# pasted paragraph from becoming a hundred rows.
MAX_ENTRIES = 10

# The key column is the roster's own `family` value, the head's name.
FAMILY_WIDTH = 32

# The source of a run ordered in one sentence on the site (#4623). A person's order,
# so it starts with no "overseer:", and one that asks for a single run now.
TALK_SOURCE = "web:talk"

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS overseer_dungeon_queue ("
    " id INT UNSIGNED NOT NULL AUTO_INCREMENT,"
    " family VARCHAR(32) NOT NULL DEFAULT '',"
    " position SMALLINT UNSIGNED NOT NULL,"
    " keyword VARCHAR(32) NOT NULL,"
    " runs_wanted SMALLINT UNSIGNED NOT NULL,"
    " goal_item INT UNSIGNED NOT NULL DEFAULT 0,"
    " goal_notice_pending TINYINT UNSIGNED NOT NULL DEFAULT 0,"
    " first_kill TINYINT UNSIGNED NOT NULL DEFAULT 0,"
    " status ENUM('queued','active','done','cancelled') NOT NULL"
    " DEFAULT 'queued',"
    " source VARCHAR(64) NOT NULL DEFAULT '',"
    " created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,"
    " started_at TIMESTAMP NULL DEFAULT NULL,"
    " finished_at TIMESTAMP NULL DEFAULT NULL,"
    " PRIMARY KEY (id), KEY idx_family_status (family, status, position)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"
)

# `source` rides along so the planner (campaignplan.py) can tell its own
# entries from an operator's order.
SELECT_PENDING_SQL = (
    "SELECT id, family, position, keyword, runs_wanted, status, source, goal_item, first_kill, "
    "TIMESTAMPDIFF(SECOND, started_at, NOW()) AS active_seconds "
    "FROM overseer_dungeon_queue WHERE status IN ('queued', 'active') "
    "ORDER BY family, position, id"
)

# Setting a queue REPLACES the family's pending one: an order is the whole
# plan, never an append, so two orders cannot interleave into a third plan
# nobody gave.
CANCEL_SQL = (
    "UPDATE overseer_dungeon_queue SET status = 'cancelled', "
    "finished_at = NOW() WHERE family = %s AND status IN ('queued', 'active')"
)

INSERT_SQL = (
    "INSERT INTO overseer_dungeon_queue "
    "(family, position, keyword, runs_wanted, source) "
    "VALUES (%s, %s, %s, %s, %s)"
)

ITEM_INSERT_SQL = (
    "INSERT INTO overseer_dungeon_queue "
    "(family, position, keyword, runs_wanted, source, goal_item) "
    "VALUES (%s, %s, %s, %s, %s, %s)"
)

FIRST_KILL_INSERT_SQL = (
    "INSERT INTO overseer_dungeon_queue "
    "(family, position, keyword, runs_wanted, source, first_kill) "
    "VALUES (%s, %s, %s, %s, %s, 1)"
)


def insert_order(family: str, position: int, entry, source: str) -> tuple:
    """(statement, values) that write one queue entry, for every surface that
    writes an order: one that chose the plain statement by itself lost what the
    entry asks for besides its dungeon, the item or the first kill (#4623)."""
    values = (family, position, entry.keyword, entry.runs, source)
    if entry.goal_item:
        return ITEM_INSERT_SQL, (*values, entry.goal_item)
    return (FIRST_KILL_INSERT_SQL if entry.first_kill else INSERT_SQL), values


# Guarded on the status it moves FROM, so a queue replaced between the read
# and the write is not revived by a pass that read the old one.
START_SQL = (
    "UPDATE overseer_dungeon_queue SET status = 'active', started_at = NOW() "
    "WHERE id = %s AND status = 'queued'"
)
FINISH_SQL = (
    "UPDATE overseer_dungeon_queue SET status = 'done', finished_at = NOW() "
    "WHERE id = %s AND status = 'active'"
)

FINISH_ITEM_SQL = (
    "UPDATE overseer_dungeon_queue SET status = 'done', finished_at = NOW(), "
    "goal_notice_pending = 1 WHERE id = %s AND status IN ('queued', 'active')"
)
ITEM_NOTICES_SQL = (
    "SELECT id, family, keyword, goal_item FROM overseer_dungeon_queue "
    "WHERE status = 'done' AND goal_notice_pending = 1 ORDER BY id LIMIT 20"
)
ACK_ITEM_NOTICE_SQL = (
    "UPDATE overseer_dungeon_queue SET goal_notice_pending = 0 "
    "WHERE id = %s AND status = 'done'"
)

# THE TRADE TURN'S RECORD (tradeturn.py, #2262), beside the queue's own table
# so a restart resumes a turn with its remaining time. One row per family: the
# finished run the turn follows, when it began (epoch seconds), and whether it
# is over (a skipped turn is stored over, so its skip is said once per run).
TURN_TABLE = "overseer_dungeon_queue_turn"
TURN_CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS overseer_dungeon_queue_turn ("
    " family VARCHAR(32) NOT NULL,"
    " run_ended BIGINT UNSIGNED NOT NULL,"
    " started_at DOUBLE NOT NULL,"
    " finished TINYINT UNSIGNED NOT NULL DEFAULT 0,"
    " PRIMARY KEY (family)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"
)
# Added after the first release, so an existing table gains them at start-up:
# the seconds counted on a trade job, the allowance used off one, and whether
# a town errand was released already, and the cooldown after a completed turn.
TURN_ADDED_COLUMNS = (
    ("counted_seconds", "DOUBLE NOT NULL DEFAULT 0"),
    ("off_seconds", "DOUBLE NOT NULL DEFAULT 0"),
    ("released", "TINYINT UNSIGNED NOT NULL DEFAULT 0"),
    ("finished_at", "DOUBLE NOT NULL DEFAULT 0"),
)
TURN_SELECT_SQL = (
    "SELECT family, run_ended, started_at, finished, counted_seconds, "
    "off_seconds, released, finished_at FROM overseer_dungeon_queue_turn"
)
TURN_UPSERT_SQL = (
    "INSERT INTO overseer_dungeon_queue_turn (family, run_ended, started_at, "
    "finished, counted_seconds, off_seconds, released, finished_at) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON DUPLICATE KEY UPDATE "
    "run_ended = VALUES(run_ended), started_at = VALUES(started_at), "
    "finished = VALUES(finished), counted_seconds = VALUES(counted_seconds), "
    "off_seconds = VALUES(off_seconds), released = VALUES(released), "
    "finished_at = VALUES(finished_at)"
)
# A PERSON'S ORDER ENDS THE FAMILY'S LIVE TURN (#3805). The decree promises
# that the first entry starts within a minute, and a live turn makes the queue
# yield the job for up to an hour. On 2026-12-06 Tug's and Jug's families
# started a turn at 20:44:49, and the operator's orders written at 20:45 sat
# queued behind it with the heads on the default job. The turn is stored
# over, so its family takes no new one until a run ends or the ownership
# ceiling passes again (tradeturn.ceiling_due).
TURN_END_SQL = (
    "UPDATE overseer_dungeon_queue_turn SET finished = 1, "
    "finished_at = UNIX_TIMESTAMP() "
    "WHERE family = %s AND finished = 0"
)


def ordered_by_person(source: str) -> bool:
    """Whether a person wrote the queue row with this `source`: the overseer's
    own writers are all named "overseer:..."."""
    text = str(source or "")
    return bool(text) and not text.startswith("overseer:")


def ends_trade_turn(source: str) -> bool:
    """Whether a queue written by `source` ends the family's live trade turn:
    a person's order does; the overseer's own writers do not."""
    return ordered_by_person(source)


# The newest finished run of a leader, as epoch seconds; NULL with none.
# THE FAMILY'S, NOT THE LEADER'S (#3805). Read by the leader alone, a change of
# leader read another member's old run as a run that had just ended: on
# 2026-12-06 Tug's family, with no run in 48 hours, took a ceiling turn under
# Ot (stored run 0), and when Tug led two minutes after it ended, Tug's older
# run read as newer than 0 and a second turn held the operator's order.
LAST_RUN_END_SQL = (
    "SELECT UNIX_TIMESTAMP(MAX(ended_at)) AS ended FROM overseer_dungeon_run "
    "WHERE leader_name IN ({holes}) AND state = 'ended'"
)

# What the validation reads: each member's saved level, race and map. The
# `characters` row and not the snapshot, for the reason
# map_server._fetch_council gives: a family that logged out ten minutes ago
# still has a level.
LEVEL_ROWS_SQL = (
    "SELECT name, level, race, map AS map_id FROM characters WHERE name IN (%s)"
)


def level_rows_sql(count: int) -> str:
    """LEVEL_ROWS_SQL with `count` placeholders; values are always bound."""
    return LEVEL_ROWS_SQL % ", ".join(["%s"] * max(count, 1))


@dataclass(frozen=True)
class Entry:
    keyword: str
    runs: int
    families: tuple[str, ...] = ()
    # The family keys this entry covers. () means a single family, the one the
    # plan is written for; two keys are a combined run, one dungeon step two
    # families enter together (a 10-man raid such as UBRS: two 5-man parties
    # on the same keyword).
    goal_item: int = 0
    item_name: str = ""
    # A Molten Core order that forms the raid from the eligible seats only
    # (raidrun.first_kill_roster).
    first_kill: bool = False


@dataclass(frozen=True)
class Plan:
    """A queue order: a refusal, or the entries to write. Never both."""

    family: str
    refusal: str
    entries: tuple
    clear: bool
    says: str
    # Who the entries are written for, when it is not the surface writing them.
    source: str = ""


@dataclass(frozen=True)
class Move:
    """One queue pass for one family.

    finish    queue id to mark done, or 0
    acquired_item item id whose ownership ended the queue entry, or 0
    start     queue id to mark active once its job is written, or 0
    keyword   the dungeon job to write to every enabled member, or ""
    wanted    the cap written with it
    reset     set dungeon_runs_done back to 0, because a new entry counts
              from nothing
    quest     return every member to job=quest (the queue ran out)
    why       the sentence the bridge logs
    released_raid_job  the raid job this completion may replace with quest
    yield_to_raid      defer finish until the raid job lands, so a withheld
                       raid keeps the planner campaign active
    """

    finish: int = 0
    acquired_item: int = 0
    start: int = 0
    keyword: str = ""
    wanted: int = 0
    reset: bool = False
    quest: bool = False
    why: str = ""
    first_kill: bool = False
    released_raid_job: str | None = None
    yield_to_raid: bool = False
    order_source: str = ""

    @property
    def writes(self) -> bool:
        return bool(self.finish or self.start or self.keyword or self.quest)


# --- naming a dungeon ----------------------------------------------------------


def _fold(text: str) -> str:
    text = str(text or "").lower().replace("'", "")
    return " ".join(re.sub(r"[^a-z0-9-]+", " ", text).split())


def _names() -> dict:
    """Every way a person may name a door, folded, -> its keyword.

    The keyword itself, the keyword with spaces for hyphens, the place as
    council.keyword_place says it, and the dungeon's own name for the map's
    front door. "the" is optional everywhere, so "deadmines" and "the
    deadmines" are one name.
    """
    names: dict = {}
    for keyword in sorted(jobs.PORTAL_KEYWORDS):
        for said in (
            keyword,
            keyword.replace("-", " "),
            council.keyword_place(keyword),
        ):
            names.setdefault(_fold(said), keyword)
    for keyword, (map_id, _wing) in council.DUNGEON_KEYWORDS.items():
        if keyword in jobs.PORTAL_KEYWORDS and council.front_door(map_id) == keyword:
            names.setdefault(_fold(achievements.dungeon_name(map_id)), keyword)
    for said, keyword in list(names.items()):
        if said.startswith("the "):
            names.setdefault(said[4:], keyword)
    return names


def keyword_for(text: str) -> str | None:
    """The portal or raid keyword `text` names, or None.

    A raid is named here and nowhere in the planner's vocabulary: an order is
    the only road to one (raidrun.py).
    """
    said = _fold(text)
    if said.startswith("the "):
        said = said[4:]
    return _names().get(said) or raidrun.keyword_for(said)


def job_words(job) -> str:
    """A stored job as a person says it: "Shadowfang Keep runs" (#567).

    Every key in jobs.MODES is already an English phrase ("gear hunt", "town
    run") and is printed as it is. Only the dungeon and raid forms carry a
    portal keyword ("dungeon:shadowfang"), which is the module's spelling and
    not a reader's.
    """
    text = str(job or "").strip()
    if jobs.is_raid_job(text):
        return "the %s raid" % raidrun.place(text.split(":", 1)[1])
    if jobs.is_dungeon_job(text):
        keyword = text.split(":", 1)[1] if ":" in text else ""
        return "%s runs" % council.keyword_place(keyword) if keyword else "dungeon runs"
    return text


def _place(keyword: str) -> str:
    """How a queue entry's door is said: a raid by name, a dungeon as council says."""
    if raidrun.is_raid(keyword):
        return raidrun.place(keyword)
    return council.keyword_place(keyword)


# --- reading an order ----------------------------------------------------------

_SPLIT = re.compile(r",|;|\bthen\b|\band\b|\bafter that\b", re.IGNORECASE)
# A count is one whole word, "50", "x50" or "50x", matched against that word
# alone: no pattern here ever scans a whole sentence for digits.
_COUNT = re.compile(r"x?(\d{1,6})x?")
_FILLER = frozenset({"run", "runs", "times", "time", "clear", "of"})

# Longer than any real order; a pasted paragraph is refused before it is read.
MAX_ORDER_CHARS = 400


def parse_entries(text: str) -> tuple:
    """(entries, refusal) from "ragefire 50, then wailing caverns 50 times".

    Each part names one door and one count, in either order. The whole order
    is refused on the first part that does not, because a queue with a hole
    in it is a different plan from the one that was asked for.
    """
    text = str(text or "")
    if len(text) > MAX_ORDER_CHARS:
        return (), "That order is %d characters; a queue order is at most %d." % (
            len(text),
            MAX_ORDER_CHARS,
        )
    normalized = " ".join(text.split())
    split_at = normalized.lower().find(" until ")
    if split_at > 0 and normalized.lower().endswith(" drops"):
        dungeon = normalized[:split_at]
        item_name = normalized[split_at + len(" until ") : -len(" drops")].strip()
        if not item_name:
            return (), "Name the item to wait for. Nothing was written."
        # Item names can contain commas, numbers and "and". Parse only the
        # dungeon/count portion with the ordinary queue grammar.
        if not any(_COUNT.fullmatch(w) for w in _fold(dungeon).split()):
            dungeon += " %d" % RUNS_CEILING
        entries, refusal = parse_entries(dungeon)
        if refusal:
            return (), refusal
        if len(entries) != 1:
            return (), "An item-goal order names one dungeon."
        return (replace(entries[0], item_name=item_name.strip()),), ""
    parts = [p.strip() for p in _SPLIT.split(text) if p and p.strip()]
    if not parts:
        return (), (
            "Say which dungeons, and how many runs of each: "
            '"ragefire 50, then wailing 50".'
        )
    if len(parts) > MAX_ENTRIES:
        return (), "A queue holds at most %d dungeons; that order names %d." % (
            MAX_ENTRIES,
            len(parts),
        )
    entries = []
    for part in parts:
        words = _fold(part).split()
        counts = [m.group(1) for m in map(_COUNT.fullmatch, words) if m]
        if len(counts) != 1:
            return (), ('"%s" needs exactly one number: how many runs of it.' % part)
        runs = int(counts[0])
        if not 1 <= runs <= RUNS_CEILING:
            return (), (
                '"%s" asks for %d runs; a queue entry is 1 to %d runs, the '
                "campaign column's own range." % (part, runs, RUNS_CEILING)
            )
        name = " ".join(
            w for w in words if w not in _FILLER and not _COUNT.fullmatch(w)
        )
        name_words, first_kill = raidrun.strip_first_kill(name.split())
        name = " ".join(name_words)
        keyword = keyword_for(name)
        if keyword is None:
            return (), (
                '"%s" is not a dungeon the overseer has a door for. The doors '
                "are: %s."
                % (
                    " ".join(name.split()),
                    ", ".join(sorted(jobs.PORTAL_KEYWORDS | jobs.RAID_KEYWORDS)),
                )
            )
        if first_kill and keyword != raidrun.MOLTEN_CORE:
            return (), ('"%s": a first kill is an order for Molten Core only.' % part)
        entries.append(Entry(keyword, runs, first_kill=first_kill))
    return tuple(entries), ""


def resolve_items(entries: tuple, candidates: dict) -> tuple:
    """Resolve every named goal before allowing any queue row to be written."""
    resolved = []
    for entry in entries:
        if not entry.item_name:
            resolved.append(entry)
            continue
        rows = candidates.get(entry.item_name, [])
        exact = [
            r for r in rows if str(r["name"]).casefold() == entry.item_name.casefold()
        ]
        matches = exact or rows
        if len(matches) != 1:
            choices = ", ".join(
                "%s (item %s)" % (r["name"], r["entry"]) for r in matches
            )
            return (), (
                "Which item did you mean by %s? %s Nothing was written."
                % (entry.item_name, choices or "No item matches.")
            )
        row = matches[0]
        resolved.append(
            replace(entry, goal_item=int(row["entry"]), item_name=str(row["name"]))
        )
    return tuple(resolved), ""


def plan(family: str, entries: tuple, level_rows: list) -> Plan:
    """Validate a whole queue for one family against its members' rows.

    Every entry must be a door this family can use today: a known portal
    keyword, not withheld, not inside the other faction's capital, not above
    the weakest member's level, and on their continent or reachable from it.
    council.door_refusal is the one place those rules are written (#204,
    #207), the same rules the council proposes by.
    """
    if not entries:
        return Plan(family, "The queue names no dungeon.", (), False, "")
    for entry in entries:
        if entry.item_name and not entry.goal_item:
            return Plan(
                family,
                "The goal item has not been resolved. Nothing was written.",
                (),
                False,
                "",
            )
        why = (
            raidrun.refusal(entry.keyword, entry.runs, level_rows)
            if raidrun.is_raid(entry.keyword)
            else council.door_refusal(entry.keyword, level_rows)
        )
        if why:
            return Plan(
                family,
                "Not queued: %s for %s - %s. Nothing was written."
                % (_place(entry.keyword), _family(family), why),
                (),
                False,
                "",
            )
    return Plan(
        family,
        "",
        tuple(entries),
        False,
        "Queued for %s: %s." % (_family(family), _plain(entries)),
    )


def combined_plan(
    family_a: str, family_b: str, entries: tuple, level_rows_a: list, level_rows_b: list
) -> Plan:
    """Validate the same step for two families: one combined run.

    A combined run is one dungeon step two families enter together (a 10-man
    raid such as UBRS: two 5-man parties on the same keyword). Both families
    must clear the door, and a refusal from either family refuses the combined
    run - neither family goes in without the other. Each entry carries both
    family keys so the bridge can write one row per family on the same step.
    """
    if not entries:
        return Plan(family_a, "The queue names no dungeon.", (), False, "")
    if len(entries) != 1:
        # A combined run is ONE dungeon step the two families enter together.
        # Stamping both families on every entry of a longer list would send the
        # pair through steps neither family asked to share.
        return Plan(
            family_a,
            "Not queued: a combined run for %s and %s names one dungeon step, "
            "not %d. Nothing was written."
            % (_family(family_a), _family(family_b), len(entries)),
            (),
            False,
            "",
        )
    factions = {
        achievements.faction_of(r.get("race") for r in rows)
        for rows in (level_rows_a, level_rows_b)
    }
    if len(factions - {""}) > 1:
        # AllowTwoSide.Interaction.Group = 0: the core refuses this group, so a
        # combined step would stand two families at a door neither can enter.
        return Plan(
            family_a,
            "Not queued: %s and %s are opposite factions, and the realm refuses "
            "a group holding both. Nothing was written."
            % (_family(family_a), _family(family_b)),
            (),
            False,
            "",
        )
    for entry in entries:
        for level_rows in (level_rows_a, level_rows_b):
            why = (
                raidrun.refusal(entry.keyword, entry.runs, level_rows)
                if raidrun.is_raid(entry.keyword)
                else council.door_refusal(entry.keyword, level_rows)
            )
            if why:
                return Plan(
                    family_a,
                    "Not queued: %s for %s and %s - %s. Nothing was written."
                    % (
                        _place(entry.keyword),
                        _family(family_a),
                        _family(family_b),
                        why,
                    ),
                    (),
                    False,
                    "",
                )
    combined = tuple(replace(e, families=(family_a, family_b)) for e in entries)
    return Plan(
        family_a,
        "",
        combined,
        False,
        # NO GROUPING YET (#1509): the module half that turns the two parties
        # into one raid (#1384) is not built, so the reply must not promise it.
        "Combined run for %s and %s: %s. Each family runs it as its own "
        "5-man for now; grouping the two into one run waits on the module "
        "half." % (_family(family_a), _family(family_b), _plain(combined)),
    )


def clear(family: str) -> Plan:
    return Plan(
        family,
        "",
        (),
        True,
        "The queue for %s is cleared. The job it last wrote stays until "
        "another order changes it." % _family(family),
    )


def _family(family: str) -> str:
    return "%s's family" % family if family else "the family"


def _plain(entries) -> str:
    return ", then ".join(
        (
            "%s [%s] until %s (item %d) drops, at most %d runs"
            % (_place(e.keyword), e.keyword, e.item_name, e.goal_item, e.runs)
        )
        if e.goal_item
        else "%s %d%s"
        % (_place(e.keyword), e.runs, " (first kill)" if e.first_kill else "")
        for e in entries
    )


# --- the Discord order form ----------------------------------------------------

_ORDER = re.compile(
    r"^\s*queue\b\s*(?:for\s+)?"
    r"(?:(?P<family>[a-z]+)(?:'s)?(?:\s+family)?"
    r"(?:(?:\s*\+\s*|\s+and\s+)(?P<partner>[a-z]+)(?:'s)?(?:\s+family)?)?"
    r"\s*:)?(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class Order:
    """A queue order heard in the overseer's own channel.

    family  the family named before the colon, "" when none was
    text    what follows: the entries, "clear", or "" to be told the queue
    partner the second family of a combined run ("queue Zug and Thrak:"),
            "" for a single family's order
    """

    family: str
    text: str
    partner: str = ""

    @property
    def clear(self) -> bool:
        return _fold(self.text) in ("clear", "stop", "cancel", "empty")


def parse_order(text: str) -> Order | None:
    """ "queue Zug: ragefire 50, then wailing 50" -> Order, or None.

    Only a message that STARTS with "queue" is one. A dungeon's name inside
    an ordinary sentence is not an order, the same rule jobs.parse_order keeps.
    """
    found = _ORDER.match(str(text or ""))
    if found is None:
        return None
    return Order(
        family=(found.group("family") or ""),
        text=(found.group("rest") or "").strip(),
        partner=(found.group("partner") or ""),
    )


def pick_family(asked: str, keys: list) -> tuple:
    """(family key, refusal) for a name matched against the roster's keys."""
    if asked:
        for key in keys:
            if key.lower() == asked.lower():
                return key, ""
        return "", "%s is not a family on the roster. The families are: %s." % (
            asked,
            ", ".join(k or "(unnamed)" for k in keys) or "none",
        )
    if len(keys) == 1:
        return keys[0], ""
    return "", (
        'Name the family: "queue <family>: ragefire 50, then wailing 50". '
        "The families are: %s." % (", ".join(k or "(unnamed)" for k in keys) or "none")
    )


# --- advancing -----------------------------------------------------------------


def pending_by_family(queue_rows: list) -> dict:
    """family -> its queued and active rows, in queue order."""
    out: dict = {}
    for row in sorted(
        queue_rows or [],
        key=lambda r: (int(r.get("position") or 0), int(r.get("id") or 0)),
    ):
        if str(row.get("status") or "") in PENDING:
            out.setdefault(str(row.get("family") or ""), []).append(row)
    return out


def standing_raid_job(rows: list) -> str | None:
    """The job of the raid order that stands for one family, or None.

    `rows` are its pending rows. An order stands from its start until its row is
    finished; a queued raid has written no job yet, and a finished one is gone
    from the rows, so what it left on the roster may be replaced."""
    head = rows[0] if rows else {}
    if str(head.get("status") or "") != ACTIVE:
        return None
    return jobs.raid_job(str(head.get("keyword") or ""))


def families(roster_rows: list) -> dict:
    """family -> {"leader": row, "names": [enabled names]} off the roster.

    The leader is the `lead = 1` row, failing that the member whose name is
    the family key (the column defaults to the head's name), failing both the
    first by name, which is the rule townslot.other_cohorts keeps. Only
    enabled rows count: a disabled character is not driven by anything.
    """
    grouped: dict = {}
    for row in roster_rows or []:
        if _flag(row, "enabled", 1) and str(row.get("name") or "").strip():
            grouped.setdefault(str(row.get("family") or "").strip(), []).append(row)
    out = {}
    for key, rows in grouped.items():
        rows = sorted(rows, key=lambda r: str(r.get("name")))
        out[key] = {
            "leader": _leader_of(key, rows),
            "names": [str(r["name"]) for r in rows],
        }
    return out


def _flag(row: dict, column: str, default: int = 0) -> bool:
    try:
        return int(row.get(column, default) or 0) == 1
    except (TypeError, ValueError):
        return False


def _leader_of(key: str, rows: list) -> dict:
    return (
        next((r for r in rows if _flag(r, "lead")), None)
        or next((r for r in rows if str(r.get("name")) == key), None)
        or rows[0]
    )


def raid_waits_behind_planned(rows: list) -> bool:
    """True when a queued raid sits behind an active planner campaign that may yield.

    A person's order, a goal-item order, and a step-down campaign keep their
    full turn; only a planner-chosen dungeon campaign (campaignplan.SOURCE or
    campaignplan.SOURCE_JEV) yields to a queued raid once the current run ends.
    """
    if len(rows) < 2:
        return False
    head, nxt = rows[0], rows[1]
    return (
        str(head.get("status") or "") == ACTIVE
        and not raidrun.is_raid(str(head.get("keyword") or ""))
        and str(head.get("source") or "") in RAID_YIELD_SOURCES
        and not int(head.get("goal_item") or 0)
        and str(nxt.get("status") or "") == QUEUED
        and raidrun.is_raid(str(nxt.get("keyword") or ""))
    )


def step(
    rows: list,
    leader: dict | None,
    owned_items: set | None = None,
    in_run: bool = False,
) -> Move:
    """What one pass does for one family's pending rows.

    `leader` is the family's leader's roster row (job, dungeon_runs_done):
    both columns are per character and the coordinator counts against the
    leader's, so that is the row read. None or a missing count is "cannot be
    seen", and nothing is written on it.

    Advances when done reaches the head's count, writing the next entry's job
    and resetting the cap; returns the family to quest when none is left. An
    active entry whose job has been knocked off the leader's row (a relog, or
    the vendor pass evacuating a full-bagged party) is re-asserted, which is
    the queue owning the family's job while it is active.
    """
    if not rows:
        return Move(why="nothing is queued")
    head = rows[0]
    keyword = str(head["keyword"])
    runs = int(head["runs_wanted"])
    place = _place(keyword)
    target = int(head.get("goal_item") or 0)
    acquired = bool(target and owned_items is not None and target in owned_items)
    if str(head["status"]) == QUEUED and not acquired:
        return Move(
            start=int(head["id"]),
            keyword=keyword,
            wanted=runs,
            first_kill=bool(head.get("first_kill")),
            order_source=str(head.get("source") or ""),
            reset=True,
            why="starting %s, %d runs" % (place, runs),
        )
    if not acquired and (leader is None or leader.get("dungeon_runs_done") is None):
        return Move(why="the leader's run count cannot be read, so %s holds" % place)
    done = (
        int((leader or {}).get("dungeon_runs_done") or 0)
        if str(head["status"]) == ACTIVE
        else 0
    )
    if done >= runs or acquired:
        if len(rows) > 1:
            nxt = rows[1]
            if keyword == raidrun.MOLTEN_CORE:
                # Finish this order first. The next pass offers the persisted
                # trade turn before the queued successor may take the job.
                return Move(
                    finish=int(head["id"]),
                    acquired_item=target if acquired else 0,
                    quest=True,
                    released_raid_job=jobs.raid_job(keyword),
                    why=("item %d is owned; " % target if acquired else "")
                    + "%s is done at %d of %d; the next order waits for a trade turn"
                    % (place, done, runs),
                )
            return Move(
                finish=int(head["id"]),
                acquired_item=target if acquired else 0,
                start=int(nxt["id"]),
                keyword=str(nxt["keyword"]),
                wanted=int(nxt["runs_wanted"]),
                first_kill=bool(nxt.get("first_kill")),
                order_source=str(nxt.get("source") or ""),
                reset=True,
                why=("item %d is owned; " % target if acquired else "")
                + "%s is done at %d of %d; moving on to %s, %d runs"
                % (
                    place,
                    done,
                    runs,
                    _place(str(nxt["keyword"])),
                    int(nxt["runs_wanted"]),
                ),
            )
        return Move(
            finish=int(head["id"]),
            acquired_item=target if acquired else 0,
            quest=True,
            released_raid_job=jobs.raid_job(keyword),
            why=("item %d is owned; " % target if acquired else "")
            + "%s is done at %d of %d and the queue is empty; back to %s"
            % (place, done, runs, jobs.DEFAULT),
        )
    if not in_run and raid_waits_behind_planned(rows):
        nxt = rows[1]
        return Move(
            finish=int(head["id"]),
            start=int(nxt["id"]),
            keyword=str(nxt["keyword"]),
            wanted=int(nxt["runs_wanted"]),
            first_kill=bool(nxt.get("first_kill")),
            order_source=str(nxt.get("source") or ""),
            reset=True,
            yield_to_raid=True,
            why="%s yields at %d of %d to %s, %d runs"
            % (
                place,
                done,
                runs,
                _place(str(nxt["keyword"])),
                int(nxt["runs_wanted"]),
            ),
        )
    want = jobs.job_for(keyword)
    if str(leader.get("job") or "").strip().lower() != want:
        return Move(
            keyword=keyword,
            wanted=runs,
            first_kill=bool(head.get("first_kill")),
            order_source=str(head.get("source") or ""),
            why="%s is at %d of %d but the leader is on job=%s; re-asserting %s"
            % (place, done, runs, leader.get("job") or "(none)", want),
        )
    return Move(why="%s, %d of %d" % (place, done, runs))


# --- saying why a queue step waited ---------------------------------------------

# A family's queue step has several holds that return without a word, and a
# queue that sat `queued` for an hour could not be explained from the log. Each
# hold now says its name, at most once per family per hold per this many seconds.
HOLD_LOG_SECONDS = 600


class HoldLog:
    """Rate limit for "this family's queue step is held by <hold>" lines."""

    def __init__(self) -> None:
        self._said: dict = {}

    def due(self, family: str, hold: str, now: float) -> bool:
        """True when this (family, hold) has not been said in the last window.

        A quiet answer does not move the clock, so a hold that persists is said
        again every HOLD_LOG_SECONDS rather than never.
        """
        key = (family, hold)
        last = self._said.get(key)
        if last is not None and now - last < HOLD_LOG_SECONDS:
            return False
        self._said[key] = now
        return True


# --- saying it -----------------------------------------------------------------

# Who chose a planned entry, as the queue line says it. An operator's order is
# said bare: it is the queue's ordinary entry, and everything else is marked.
CHOOSERS = {
    campaignplan.SOURCE_JEV: "Jev's choice",
    campaignplan.SOURCE: "the planner's choice",
    campaignplan.SOURCE_STEPDOWN: "stepped down",
}


def chooser(row: dict) -> str:
    """ "Jev's choice", "the planner's choice", or "" for an operator's entry."""
    return CHOOSERS.get(str(row.get("source") or ""), "")


def _marked(row: dict, said: str) -> str:
    by = chooser(row)
    return "%s (%s)" % (said, by) if by else said


def progress_line(rows: list, done: int | None) -> str:
    """ "Ragefire Chasm 12 of 50 done, then Wailing Caverns 50", or "" when empty.

    `done` is the leader's dungeon_runs_done, which counts the ACTIVE head
    only. A head not yet started says so rather than borrowing a count that
    belongs to the campaign before it.
    """
    if not rows:
        return ""
    parts = []
    for i, row in enumerate(rows):
        place = _place(str(row["keyword"]))
        runs = int(row["runs_wanted"])
        if i == 0 and str(row["status"]) == ACTIVE and done is not None:
            said = "%s %d of %d done" % (place, min(int(done), runs), runs)
        elif row.get("source") == MC_FIRST_KILL_SOURCE and str(row["status"]) == QUEUED:
            # The bridge holds it until its raid can enter (mcorder.standing).
            said = "%s %d (starts once the raid can enter)" % (place, runs)
        elif i == 0:
            said = "%s %d (starting)" % (place, runs)
        else:
            said = "%s %d" % (place, runs)
        if row.get("goal_item"):
            said += " until item %d is owned" % int(row["goal_item"])
        parts.append(_marked(row, said))
    return ", then ".join(parts)


# WHERE A FAMILY'S CAMPAIGN STANDS, READ ONCE (#2249).
#
# The console drew the campaign from the leader's counter and the queue from
# its rows, each with its own idea of the state. The counter counts the ACTIVE
# head only, so while a queued head waited to start (the bridge withholds a
# start for bag room, a town errand or gear), the counter still held the
# campaign before: one section read "the campaign is over ... no other run
# will start" and the next read "(starting)". `campaign_state` is the one
# reading both sections take, so they cannot disagree.
STARTING = "starting"
RUNNING = "running"
OVER = "over"
STOPPED = "stopped"
NEVER_STARTED = "never started"
# An entry behind the head.
WAITING = "queued"


def _entry_after(rows: list) -> dict | None:
    if len(rows) < 2:
        return None
    return {
        "place": _place(str(rows[1]["keyword"])),
        "runs": int(rows[1]["runs_wanted"]),
    }


def _counted(counter: dict) -> int | None:
    done = counter.get("done")
    return None if done is None else int(done)


def _state(kind: str, reason: str, **said) -> dict:
    return {
        "state": kind,
        "place": said.get("place", ""),
        "runs": int(said.get("runs") or 0),
        "done": said.get("done"),
        "next": said.get("after"),
        "reason": reason,
    }


def _queue_state(rows: list, done: int | None) -> dict:
    """The state the pending rows give: the head decides."""
    head = rows[0]
    place, runs = _place(str(head["keyword"])), int(head["runs_wanted"])
    after = _entry_after(rows)
    if str(head["status"]) != ACTIVE:
        return _state(
            STARTING,
            "%s, %d run%s, is queued and has not started"
            % (place, runs, "" if runs == 1 else "s"),
            place=place,
            runs=runs,
            after=after,
        )
    if done is not None and done >= runs:
        return _state(
            OVER,
            "every run wanted is done (%d of %d)" % (done, runs),
            place=place,
            runs=runs,
            done=done,
            after=after,
        )
    return _state(RUNNING, "", place=place, runs=runs, done=done, after=after)


def campaign_state(rows: list, counter: dict | None) -> dict:
    """Where one family's campaign stands, for every section that says it.

    rows     the family's queue rows in order (only queued and active count)
    counter  agenda.campaign's answer off the leader's row, or None

    PENDING QUEUE ROWS DECIDE FIRST, because the queue owns the family's job
    and cap while it holds any: a queued head is STARTING whatever the counter
    still holds from the campaign before, and an active head is RUNNING until
    the leader's count reaches its runs, then OVER (the next pass moves on to
    `next`, or back to questing). With nothing pending the counter is all
    there is: NEVER_STARTED with nobody to count for, STOPPED at a cap of 0,
    OVER once the cap is reached, else RUNNING.
    """
    counter = counter or {}
    done = _counted(counter)
    pending = [r for r in rows or [] if str(r.get("status") or "") in PENDING]
    if pending:
        return _queue_state(pending, done)
    wanted = int(counter.get("wanted") or 0)
    if counter.get("recorded_by") is None:
        return _state(NEVER_STARTED, "nobody is on the roster to count for")
    if wanted == 0:
        return _state(STOPPED, "the number of runs wanted is 0", done=done)
    if (done or 0) >= wanted:
        return _state(
            OVER,
            "every run wanted is done (%d of %d)" % (done or 0, wanted),
            runs=wanted,
            done=done,
        )
    return _state(RUNNING, "", runs=wanted, done=done)


def _entry_state(index: int, state: dict) -> tuple:
    """(state, why it ended) for the entry at `index` of the pending rows."""
    if index:
        return WAITING, ""
    kind = str(state.get("state") or "")
    return kind, str(state.get("reason") or "") if kind == OVER else ""


def view(
    rows: list, done: int | None, family: str = "", state: dict | None = None
) -> dict:
    """The queue as the site draws it: a line and its entries.

    `state` is campaign_state's reading when the caller already took it (the
    console hands the same one to its campaign section); without it the rows
    and `done` give it. Each entry carries its own `state`: the head's is the
    campaign's, so a head whose runs are all done is marked over with the
    reason in `ended`, never left reading as starting or queued (#2249).
    """
    line = progress_line(rows, done)
    if state is None:
        state = campaign_state(rows, {"done": done}) if rows else {}
    entries = []
    for i, r in enumerate(rows or []):
        kind, ended = _entry_state(i, state)
        entries.append(
            {
                "keyword": str(r["keyword"]),
                "place": _place(str(r["keyword"])),
                "runs": int(r["runs_wanted"]),
                "status": str(r["status"]),
                "state": kind,
                "ended": ended,
                "by": chooser(r),
                "goal_item": int(r.get("goal_item") or 0),
            }
        )
    return {
        "line": ("Queue: %s." % line) if line else "",
        "done": done,
        "state": str(state.get("state") or ""),
        "entries": entries,
        "family": family,
    }


def views(queue_rows: list, roster_rows: list) -> dict:
    """family -> view(...) for every family on the roster or in the queue.

    Progress is read off each family's own leader, the row the coordinator
    counts against; a family with nothing queued gets an empty view, so the
    site can draw "nothing is queued" rather than guess.
    """
    pending = pending_by_family(queue_rows)
    fams = families(roster_rows)
    out = {}
    for key in sorted(set(pending) | set(fams)):
        leader = fams.get(key, {}).get("leader") or {}
        done = leader.get("dungeon_runs_done")
        out[key] = view(pending.get(key, []), None if done is None else int(done), key)
    return out


# ADMISSION: MAY THIS FAMILY ENTER THIS DUNGEON NOW (#738).
#
# The bridge answers it with a chain of five gates (town errand, gear, stuck
# bag hold, near-full bags, town first), each reading its own module-level
# hold clock and looking its helpers up with globals().get. `decide_admission`
# is the same question as ONE pure decision: everything the gates read arrives
# in `Facts` (the clocks as the monotonic time each hold began), and the answer
# is Admit or a Withhold naming the gate. It runs in SHADOW beside the chain
# (bridge._admission_shadow) and replaces nothing: the chain still decides, and
# the log says where the two disagree.

GATE_ERRAND = "town-errand"
GATE_CRAFT = "craft-window"
GATE_GEAR = "gear"
GATE_BAG_STUCK = "bag-hold-stuck"
GATE_BAG_FULL = "bags-near-full"
GATE_TOWN_FIRST = "town-first"

GEAR_EMPTY_SLOTS = 6
GEAR_MIN_PURSE = 20000


@dataclass(frozen=True)
class Admit:
    """The family may be sent in."""


@dataclass(frozen=True)
class Withhold:
    """The family waits, and `gate` is the gate that said so."""

    gate: str
    reason: str


@dataclass(frozen=True)
class Facts:
    """What the six gates read, as plain values.

    `gear` is name -> the gear-up reader's facts for that member, `mailed` is
    name -> pieces waiting in the post, `free_slots` is name -> free bag slots.
    `gear_since` and `town_since` are the monotonic times those holds began
    (None: not holding), `stall` the seconds the family's queue head has gone
    without a run, `hold` the previous bag hold reading, `armed` whether any
    member already carries this dungeon's job, `craft_window` whether the
    family's crafter is inside its bounded craft window (#2369).
    `cannot_relieve` is the members at the floor no vendor trip can free
    (bridge `_vendor_cannot_relieve`, #3731): a stuck hold does not wait on
    them, the same rule `_drive_dungeon` applies.
    """

    errand_active: bool = False
    gear: dict | None = None
    mailed: dict | None = None
    gear_since: float | None = None
    free_slots: dict | None = None
    hold: object = None
    armed: bool = False
    town_since: float | None = None
    stall: float = 0.0
    craft_window: bool = False
    cannot_relieve: frozenset = frozenset()


def _held(since: float | None, now: float, stall: float) -> float:
    """How long a hold has stood: its own clock, or the queue's stall if longer."""
    return max(now - (now if since is None else since), stall)


def _errand_gate(facts: Facts):
    if facts.errand_active:
        return Withhold(GATE_ERRAND, "the family is on its town errand (#365)")
    return None


def _craft_gate(facts: Facts):
    """A family whose crafter is inside its craft window waits (#2369)."""
    if facts.craft_window:
        return Withhold(
            GATE_CRAFT,
            "the family's crafter is in its craft window (#2369)",
        )
    return None


def _gear_gaps(facts: Facts) -> list:
    """The funded members with a gear gap worth holding for."""
    mailed = facts.mailed or {}
    short = []
    for name, character in (facts.gear or {}).items():
        if not gearup.needs_gear_hold(character, empty_slots=GEAR_EMPTY_SLOTS):
            continue
        if character["purse"] >= GEAR_MIN_PURSE or mailed.get(name, 0) > 0:
            short.append(name)
    return short


def _gear_gate(facts: Facts, now: float):
    short = _gear_gaps(facts)
    if not short:
        return None
    if _held(facts.gear_since, now, facts.stall) >= (
        bag_pressure.CAMPAIGN_RESUME_CEILING_SECONDS
    ):
        return None
    return Withhold(GATE_GEAR, "gear-up first: " + ", ".join(short))


def _stuck_members(facts: Facts, now: float, free_slots: dict) -> tuple:
    """The members a released hold names, or () while room is still being made,
    nobody is at the floor, or the hold stood past its forget bound."""
    progress = bag_pressure.bag_hold_progress(
        facts.hold, free_slots, now, running=facts.errand_active
    )
    if progress is None:
        return ()
    # As in bridge `_bag_hold_stuck` (#3615): only a hold an earlier
    # reading already released is forgotten, so a first reading after a
    # very long gap still names the stuck members.
    if (
        facts.hold is not None
        and facts.hold.released
        and progress.released
        and now - progress.since >= bag_pressure.BAG_HOLD_FORGET_SECONDS
    ):
        return ()
    return bag_pressure.bag_hold_stuck(progress)


def _without_unfreeable(facts: Facts, now: float, free_slots: dict) -> dict:
    """`free_slots` without the stuck members no vendor trip can free (#3731).

    A STUCK HOLD WAITS ONLY ON A MEMBER A VENDOR CAN RELIEVE, as in bridge
    `_drive_dungeon` since #4231. Read live on 2026-12-12 12:25: Zug's family
    withheld for "Zork, Zrog at the bag floor and no town pass has made room
    (Zork carries nothing a vendor will buy: 78 stack(s) kept ...)". A member
    the vendor pass never read is not in `cannot_relieve` and still holds.
    """
    cannot = set(facts.cannot_relieve or ())
    if not cannot:
        return free_slots
    stuck = _stuck_members(facts, now, free_slots)
    drop = cannot.intersection(stuck)
    if not drop:
        return free_slots
    return {name: free for name, free in free_slots.items() if name not in drop}


def _bag_stuck_gate(facts: Facts, now: float, free_slots: dict):
    stuck = _stuck_members(facts, now, free_slots)
    if not stuck:
        return None
    return Withhold(
        GATE_BAG_STUCK,
        "%s at the bag floor and no town pass has made room" % ", ".join(stuck),
    )


def _town_first_gate(facts: Facts, now: float, free_slots: dict):
    if facts.armed:
        return None
    short = bag_pressure.campaign_resume_short(
        free_slots, held_seconds=_held(facts.town_since, now, facts.stall)
    )
    if not short:
        return None
    return Withhold(
        GATE_TOWN_FIRST,
        "town first: %s below %d free slots"
        % (", ".join(short), bag_pressure.CAMPAIGN_ADMIT_FREE_SLOTS),
    )


def _near_full_gate(free_slots: dict):
    if bag_pressure.family_town_run_needed(free_slots):
        return Withhold(GATE_BAG_FULL, "bags are near full")
    return None


def decide_admission(family, keyword: str, facts: Facts, now: float):
    """Admit, or the Withhold of the first gate that holds `family` out.

    `family` is the member names, `keyword` the dungeon (for the caller's log),
    `now` the monotonic time the facts were read at. The gates run in the
    chain's order, and a gate that releases (a ceiling passed, nothing short)
    lets the next one speak.
    """
    free_slots = _without_unfreeable(facts, now, facts.free_slots or {})
    for gate in (
        _errand_gate(facts),
        _craft_gate(facts),
        _gear_gate(facts, now),
        _bag_stuck_gate(facts, now, free_slots),
        _near_full_gate(free_slots),
        _town_first_gate(facts, now, free_slots),
    ):
        if gate is not None:
            return replace(
                gate,
                reason="dungeon:%s for %d member(s) - %s"
                % (keyword or "(default)", len(family), gate.reason),
            )
    return Admit()
