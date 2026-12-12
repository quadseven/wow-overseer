"""What happened to each quest a quester took (#923): the quest ledger.

WHY THIS EXISTS. The questers (#922) prove that quests work, and proving
needs a record: which quests were taken, which were finished, which broke and
why. The realm keeps only the present. character_queststatus is the log as it
is now and character_queststatus_rewarded is (guid, quest) with no time on it,
so a quest dropped an hour ago, or the hour a quest was taken, is gone.

THE TABLE (`TABLE_SQL`): overseer_quest_ledger, one row per quest and
character, in acore_characters beside the other overseer_* tables. `state`:

  taken      in the quester's log now (complete or not, but not failed)
  completed  rewarded (character_queststatus_rewarded)
  broken     cannot be finished; `reason` says why. Today that is a quest
             the log holds as failed (an escort died, a timer ran out); the
             bridge's quester mode (#924) adds the failures it can name
  abandoned  was taken, and has left the log without being rewarded;
             `reason` is ABANDONED_REASON

`first_taken` is when the ledger first saw the quest in the log, and
`finished` when it saw it completed, broken or abandoned. Both stay NULL
when the ledger never saw that moment: a quest already rewarded the first
time the ledger looks is completed with no `finished`, because the realm
does not say when, and a made-up time would read as a measurement.

WHO (`QUESTERS`): the questers of raidteams.QUESTERS, ten per guild (#922's
five and five more so every class has one). #927 recruits
them; until a name is on the realm it simply has no rows.

THE PASS (`changes`): the ledger rows, the quest log and the rewarded quests
of the questers in; the rows to write out. bridge.py reads and writes.

PURE: no MySQL, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from enum import StrEnum

import questlog
import raidteams

TAKEN = "taken"
COMPLETED = "completed"
BROKEN = "broken"
ABANDONED = "abandoned"
STATES = (TAKEN, COMPLETED, BROKEN, ABANDONED)

FAILED_REASON = "the quest failed in the log"

# THE STALL SENTENCE, ONCE (#3767). The quester pass stores this as a broken
# row's reason when a held quest's objectives do not move for its clock, alone
# or followed by a detail: "; <detail>" (STALLED_INSTANCE_CHEST, STALLED_GROUP_ONLY,
# the blocked-route suffix) or ", <detail>" (STALLED_UNSOURCED,
# STALLED_UNSOURCED_ITEM). questers writes it, questtickets and apiv2 read it
# back; each used to keep its own copy of the words. Every form is a stall to
# the ledger (is_stall). The ", " form alone also records a world-data finding,
# that nothing supplies a required item (is_unsourced_stall), so the ticket
# filer titles it "is broken" rather than "stalled" (#3494).
STALLED = "its objectives did not move for 2 hours of play"
STALL_DETAIL_SEPARATORS = (";", ",")
UNSOURCED_STALL_PREFIX = STALLED + ", "


def is_stall(reason) -> bool:
    """True when `reason` is the stall sentence, bare or with a detail after
    one of STALL_DETAIL_SEPARATORS."""
    text = str(reason or "")
    return text == STALLED or text.startswith(
        tuple(STALLED + sep for sep in STALL_DETAIL_SEPARATORS)
    )


def is_unsourced_stall(reason) -> bool:
    """True for a stall whose detail says no source supplies a required item
    (questers.STALLED_UNSOURCED, STALLED_UNSOURCED_ITEM)."""
    return str(reason or "").startswith(UNSOURCED_STALL_PREFIX)


# An abandoned row's reason (#1745). A quester that drops a quest it found
# broken keeps it in its broken memo, and its pass writes the row broken with
# the reason it dropped it (bridge._quester_ledger), so a row left abandoned is
# one no quester recorded broken: dropped by another hand, or by the bot itself.
ABANDONED_REASON = (
    "it left the quest log without a reward, and no quester recorded it broken"
)


# --- THE VERDICT PROTOCOL (#3767) ---------------------------------------------
#
# A broken row's reason is the ledger's verdict on the quest: English prose in
# the `reason` column. Before this protocol each reader parsed it for itself,
# with its own copy of the words: questtickets and apiv2 each matched prefixes
# and whole sentences, and one punctuation drift split a verdict (the
# comma-suffixed stalls, #3494). BrokenKind is the one taxonomy. Every reason
# the quester pass writes classifies into a kind, format_reason writes a kind
# back, and the predicates below answer the questions readers ask. The prose
# stays the stored form, so every row written before the protocol, and every
# row a module writes in its own words, still classifies.


class BrokenKind(StrEnum):
    """The verdict one broken-quest reason carries (#3767)."""

    # A stall of one quester's clock, not a fact about the quest. The sentence
    # takes a ";" or "," detail, and every form is a stall (is_stall).
    STALLED = "stalled"
    # The ", " form also names missing world data: nothing supplies a required
    # item (is_unsourced_stall).
    STALLED_UNSOURCED = "stalled-unsourced"
    STALLED_UNSOURCED_ITEM = "stalled-unsourced-item"
    STALLED_INSTANCE_CHEST = "stalled-instance-chest"
    STALLED_GROUP_ONLY = "stalled-group-only"
    STALLED_BLOCKED_ROUTE = "stalled-blocked-route"
    # The log held it failed, bare, or with notes the world rows support.
    FAILED = "failed"
    FAILED_EXPLAINED = "failed-explained"
    # The world rows say why no quester can work it.
    NO_OBJECTIVES = "no-objectives"
    SCRIPTED_EVENT = "scripted-event"
    AREA_TRIGGER = "area-trigger"
    GIVER_MISSING = "giver-missing"
    ENDER_MISSING = "ender-missing"
    OBJECT_ENDER_MISSING = "object-ender-missing"
    NO_TURN_IN_NAMED = "no-turn-in-named"
    SOURCE_MISSING = "source-missing"
    UNSOURCED_ITEM = "unsourced-item"
    # A quest-specific diagnosis of what questers cannot do, and every reason
    # this protocol does not recognize: its own prose is the detail.
    UNSUPPORTED = "unsupported"
    # The world's answer to a take or a hand-in, with its own words as detail.
    REFUSED_TAKE = "refused-take"
    REFUSED_TAKE_NO_GIVER = "refused-take-no-giver"
    REFUSED_TAKE_IN_LOG = "refused-take-in-log"
    REFUSED_TURN_IN = "refused-turn-in"
    REFUSED_TURN_IN_REWARD = "refused-turn-in-reward"
    CANNOT_TURN_IN = "cannot-turn-in"
    CANNOT_TURN_IN_REWARD = "cannot-turn-in-reward"
    ABANDONED = "abandoned"


# The module's words for a hand-in it will not reward (mod-overseer's
# QUEST_CORE_WILL_NOT_REWARD, retryable). questers keeps its own name for them.
REWARD_REFUSAL = "the core will not reward it now"
# The module's answers about the quest log's state at that moment, not about
# the quest: a later read of the log settles them (questers.LOG_STATE_REFUSALS).
ALREADY_IN_LOG = "already in the quest log"
LOG_STATE_WORDS = ("already turned in", "not in the quest log", ALREADY_IN_LOG)

_UNSOURCED_ITEM_PREFIX = "requires item "
_UNSOURCED_ITEM = (
    _UNSOURCED_ITEM_PREFIX
    + "{detail}, which no creature drops, no chest holds and no quest hands "
    "over; questers cannot buy items from vendors"
)
_UNSOURCED_STALL_DETAIL = (
    "no huntable source supplies what it asks for, "
    "and questers cannot buy items from vendors"
)


@dataclass(frozen=True)
class _Verdict:
    """One kind's stored prose: `text`, with {detail} where the detail goes
    inside it, and `glue` for a detail appended after it."""

    text: str
    glue: str = ""


_STALLED_CHEST = (
    STALLED + "; its required-item chests are only in instance maps outside questers' "
    "routes"
)
_STALLED_GROUP = (
    STALLED + "; an objective creature is elite or rare at every spawn, so it is a "
    "group's quest and a lone quester cannot finish it"
)
_NO_OBJECTIVES = (
    "the world rows define no required creature, item, or object objective "
    "a quester can work"
)
_SCRIPTED_EVENT = "the quest completes only by a scripted event no lone quester drives"
_AREA_TRIGGER = "requires area-trigger credit that the lone-quester planner cannot earn"
_SOURCE_MISSING = "an objective's creature or item is never found in the world"
_REFUSED_TAKE = "the quest giver would not give it"
_REFUSED_TURN_IN = "the turn-in NPC would not take it"
_CANNOT_TURN_IN = "the world says no hand-in of it can go through"

_VERDICTS = {
    BrokenKind.STALLED: _Verdict(STALLED),
    BrokenKind.STALLED_UNSOURCED: _Verdict(STALLED + ", " + _UNSOURCED_STALL_DETAIL),
    BrokenKind.STALLED_UNSOURCED_ITEM: _Verdict(STALLED + ", " + _UNSOURCED_ITEM),
    BrokenKind.STALLED_INSTANCE_CHEST: _Verdict(_STALLED_CHEST),
    BrokenKind.STALLED_GROUP_ONLY: _Verdict(_STALLED_GROUP),
    BrokenKind.STALLED_BLOCKED_ROUTE: _Verdict(
        STALLED, "; objective route is blocked: "
    ),
    BrokenKind.FAILED: _Verdict(FAILED_REASON),
    BrokenKind.FAILED_EXPLAINED: _Verdict(FAILED_REASON, "; "),
    BrokenKind.NO_OBJECTIVES: _Verdict(_NO_OBJECTIVES),
    BrokenKind.SCRIPTED_EVENT: _Verdict(_SCRIPTED_EVENT),
    BrokenKind.AREA_TRIGGER: _Verdict(_AREA_TRIGGER),
    BrokenKind.GIVER_MISSING: _Verdict("the quest giver is not in the world"),
    BrokenKind.ENDER_MISSING: _Verdict("the turn-in NPC is not in the world"),
    BrokenKind.OBJECT_ENDER_MISSING: _Verdict("the turn-in object is not in the world"),
    BrokenKind.NO_TURN_IN_NAMED: _Verdict(
        "the quest names no creature or object to take it in"
    ),
    BrokenKind.SOURCE_MISSING: _Verdict(_SOURCE_MISSING),
    BrokenKind.UNSOURCED_ITEM: _Verdict(_UNSOURCED_ITEM),
    BrokenKind.UNSUPPORTED: _Verdict("{detail}"),
    BrokenKind.REFUSED_TAKE: _Verdict(_REFUSED_TAKE, ": "),
    BrokenKind.REFUSED_TAKE_NO_GIVER: _Verdict(
        _REFUSED_TAKE + ": no giver of that quest in reach"
    ),
    BrokenKind.REFUSED_TAKE_IN_LOG: _Verdict(_REFUSED_TAKE + ": " + ALREADY_IN_LOG),
    BrokenKind.REFUSED_TURN_IN: _Verdict(_REFUSED_TURN_IN, ": "),
    BrokenKind.REFUSED_TURN_IN_REWARD: _Verdict(
        _REFUSED_TURN_IN + ": " + REWARD_REFUSAL
    ),
    BrokenKind.CANNOT_TURN_IN: _Verdict(_CANNOT_TURN_IN, ": "),
    BrokenKind.CANNOT_TURN_IN_REWARD: _Verdict(_CANNOT_TURN_IN + ": " + REWARD_REFUSAL),
    BrokenKind.ABANDONED: _Verdict(ABANDONED_REASON),
}


def format_reason(kind, detail="") -> str:
    """The stored prose of one verdict `kind`, with `detail` where the kind
    takes one: a required item id, the world's words after a refusal, the
    notes after a failure, a blocked route's wall, or an unsupported quest's
    own diagnosis."""
    kind = BrokenKind(kind)
    verdict = _VERDICTS[kind]
    if "{detail}" in verdict.text:
        if detail in ("", None):
            raise ValueError("%s needs a detail" % kind)
        return verdict.text.replace("{detail}", str(detail))
    if detail not in ("", None) and verdict.glue:
        return verdict.text + verdict.glue + str(detail)
    return verdict.text


def add_detail(reason, kind, detail) -> str:
    """`reason` with the detail of `kind` added after it: a stall that learns
    its route is blocked keeps the stall it already said."""
    return str(reason) + _VERDICTS[BrokenKind(kind)].glue + str(detail)


_STALL_MARKERS = (
    (BrokenKind.STALLED_UNSOURCED, ", " + _UNSOURCED_STALL_DETAIL),
    (BrokenKind.STALLED_UNSOURCED_ITEM, ", " + _UNSOURCED_ITEM_PREFIX),
    (BrokenKind.STALLED_INSTANCE_CHEST, "; its required-item chests"),
    (BrokenKind.STALLED_GROUP_ONLY, "; an objective creature is elite or rare"),
    (BrokenKind.STALLED_BLOCKED_ROUTE, "; objective route is blocked: "),
)


def _stall_kind(text):
    """The stall kind of `text`, or None when it is not a stall at all."""
    if not text.startswith(STALLED):
        return None
    rest = text.removeprefix(STALLED)
    if not rest:
        return BrokenKind.STALLED
    for kind, marker in _STALL_MARKERS:
        if marker in rest:
            return kind
    if rest.startswith(tuple(sep + " " for sep in STALL_DETAIL_SEPARATORS)):
        return BrokenKind.STALLED
    return None


# The fixed reasons, whole: no detail follows them.
_EXACT_KINDS = (
    BrokenKind.NO_OBJECTIVES,
    BrokenKind.SCRIPTED_EVENT,
    BrokenKind.AREA_TRIGGER,
    BrokenKind.GIVER_MISSING,
    BrokenKind.ENDER_MISSING,
    BrokenKind.OBJECT_ENDER_MISSING,
    BrokenKind.NO_TURN_IN_NAMED,
    BrokenKind.SOURCE_MISSING,
    BrokenKind.ABANDONED,
)
# Each refusal base and the named details readers tell apart.
_REFUSALS = (
    (
        BrokenKind.REFUSED_TAKE,
        (BrokenKind.REFUSED_TAKE_NO_GIVER, BrokenKind.REFUSED_TAKE_IN_LOG),
    ),
    (BrokenKind.REFUSED_TURN_IN, (BrokenKind.REFUSED_TURN_IN_REWARD,)),
    (BrokenKind.CANNOT_TURN_IN, (BrokenKind.CANNOT_TURN_IN_REWARD,)),
)


def classify_reason(reason) -> BrokenKind:
    """The kind of one stored reason. Stored prose is parsed here and nowhere
    else, so a row written before this protocol, or by a module in its own
    words, still classifies. Prose the taxonomy does not recognize is
    UNSUPPORTED, which is also the kind of a quest-specific diagnosis."""
    text = str(reason or "")
    stall = _stall_kind(text)
    if stall is not None:
        return stall
    if text == FAILED_REASON:
        return BrokenKind.FAILED
    if text.startswith(FAILED_REASON + "; "):
        return BrokenKind.FAILED_EXPLAINED
    for kind in _EXACT_KINDS:
        if text == _VERDICTS[kind].text:
            return kind
    if text.startswith(_UNSOURCED_ITEM_PREFIX):
        return BrokenKind.UNSOURCED_ITEM
    for base, named in _REFUSALS:
        head = _VERDICTS[base].text
        if text != head and not text.startswith(head + ": "):
            continue
        for kind in named:
            if text == _VERDICTS[kind].text:
                return kind
        return base
    return BrokenKind.UNSUPPORTED


STALL_KINDS = frozenset(
    {
        BrokenKind.STALLED,
        BrokenKind.STALLED_UNSOURCED,
        BrokenKind.STALLED_UNSOURCED_ITEM,
        BrokenKind.STALLED_INSTANCE_CHEST,
        BrokenKind.STALLED_GROUP_ONLY,
        BrokenKind.STALLED_BLOCKED_ROUTE,
    }
)
UNSOURCED_STALL_KINDS = frozenset(
    {BrokenKind.STALLED_UNSOURCED, BrokenKind.STALLED_UNSOURCED_ITEM}
)
TAKE_REFUSAL_KINDS = frozenset(
    {
        BrokenKind.REFUSED_TAKE,
        BrokenKind.REFUSED_TAKE_NO_GIVER,
        BrokenKind.REFUSED_TAKE_IN_LOG,
    }
)
FAILED_KINDS = frozenset({BrokenKind.FAILED, BrokenKind.FAILED_EXPLAINED})
# One quester's attempt, not a fact about the quest: its clock or a refusal to
# it.
QUESTER_BOUND_KINDS = STALL_KINDS | frozenset(
    {
        BrokenKind.REFUSED_TAKE,
        BrokenKind.REFUSED_TAKE_NO_GIVER,
        BrokenKind.REFUSED_TAKE_IN_LOG,
        BrokenKind.REFUSED_TURN_IN,
        BrokenKind.REFUSED_TURN_IN_REWARD,
    }
)
# What the quester pass retries instead of holding as a fact about the quest
# (questers.ledger_state reads these as LEDGER_STALLED).
RETRYABLE_KINDS = STALL_KINDS | TAKE_REFUSAL_KINDS | FAILED_KINDS


def _kind(kind_or_reason) -> BrokenKind:
    return (
        kind_or_reason
        if isinstance(kind_or_reason, BrokenKind)
        else classify_reason(kind_or_reason)
    )


def is_stall(reason) -> bool:
    """True when `reason` is a stall in any form: the bare sentence, or the
    sentence followed by a ";" or "," detail."""
    return _kind(reason) in STALL_KINDS


def is_unsourced_stall(reason) -> bool:
    """True for a stall whose detail names missing world data: nothing supplies
    a required item (the ", " forms)."""
    return _kind(reason) in UNSOURCED_STALL_KINDS


def is_quester_bound(reason) -> bool:
    """True when `reason` records one quester's attempt rather than a fact
    about the quest: a stall of its clock or a refusal to it."""
    return _kind(reason) in QUESTER_BOUND_KINDS


def is_retryable_in_pass(reason) -> bool:
    """True when the quester pass retries the hold instead of treating it as a
    fact about the quest: a stall, a refused take, or a failed attempt."""
    return _kind(reason) in RETRYABLE_KINDS


def is_take_refusal(reason) -> bool:
    """True when the world refused a take of the quest (its words follow)."""
    return _kind(reason) in TAKE_REFUSAL_KINDS


def is_failed(reason) -> bool:
    """True when the log held the quest failed, bare or with world notes."""
    return _kind(reason) in FAILED_KINDS


# The questers of #922, by guild: Cave is the Alliance guild, Bonkers the
# Horde one. #927 recruits each at level 1 in its race's starting zone.
# Read from the approved teams, never copied: a copy kept the first ten and
# would have hidden the second ten from the ledger and the site.
QUESTERS = {
    guild: tuple(q.name for q in seats) for guild, seats in raidteams.QUESTERS.items()
}


def quester_names() -> list:
    """Every quester's name, guild by guild in table order."""
    return [name for guild in QUESTERS for name in QUESTERS[guild]]


def guild_of(name: str) -> str:
    for guild, names in QUESTERS.items():
        if name in names:
            return guild
    return ""


TABLE_SQL = (
    "CREATE TABLE IF NOT EXISTS overseer_quest_ledger ("
    "quest INT UNSIGNED NOT NULL, "
    "guid INT UNSIGNED NOT NULL, "
    "character_name VARCHAR(12) NOT NULL DEFAULT '', "
    "state VARCHAR(16) NOT NULL, "
    "first_taken DATETIME NULL, "
    "finished DATETIME NULL, "
    "reason VARCHAR(255) NOT NULL DEFAULT '', "
    "ticket INT UNSIGNED NULL, "
    "updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP "
    "ON UPDATE CURRENT_TIMESTAMP, "
    "PRIMARY KEY (quest, guid), KEY by_guid (guid)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"
)

NOW_SQL = "SELECT NOW() AS now"
CHARACTERS_SQL = (
    "SELECT guid, name, level, race, class, zone, online FROM characters "
    "WHERE name IN ({holes})"
)
LOG_SQL = (
    "SELECT guid, quest, status FROM character_queststatus WHERE guid IN ({holes})"
)
REWARDED_SQL = (
    "SELECT guid, quest FROM character_queststatus_rewarded WHERE guid IN ({holes})"
)
LEDGER_SQL = (
    "SELECT quest, guid, character_name, state, first_taken, finished, reason "
    "FROM overseer_quest_ledger WHERE guid IN ({holes})"
)
WRITE_SQL = (
    "INSERT INTO overseer_quest_ledger "
    "(quest, guid, character_name, state, first_taken, finished, reason) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s) "
    "ON DUPLICATE KEY UPDATE character_name = VALUES(character_name), "
    "state = VALUES(state), first_taken = VALUES(first_taken), "
    "finished = VALUES(finished), reason = VALUES(reason)"
)


def holes(n: int) -> str:
    """The placeholders of an IN list. An empty list is the caller's to skip:
    `IN ()` is a syntax error, not an empty answer."""
    if n < 1:
        raise ValueError("holes needs at least one value")
    return ", ".join(["%s"] * n)


@dataclass(frozen=True)
class Entry:
    quest: int
    guid: int
    character_name: str
    state: str
    first_taken: object  # a datetime, or None
    finished: object
    reason: str

    def args(self) -> tuple:
        """WRITE_SQL's values."""
        return (
            self.quest,
            self.guid,
            self.character_name,
            self.state,
            self.first_taken,
            self.finished,
            self.reason,
        )


def _entry(row) -> Entry:
    return Entry(
        quest=int(row["quest"]),
        guid=int(row["guid"]),
        character_name=str(row.get("character_name") or ""),
        state=str(row.get("state") or ""),
        first_taken=row.get("first_taken"),
        finished=row.get("finished"),
        reason=str(row.get("reason") or ""),
    )


def _rewarded(old: Entry | None, now) -> tuple | None:
    """A quest the character was rewarded for."""
    if old and old.state == COMPLETED:
        return None
    # Seen finishing only when the ledger was already watching it.
    seen = old is not None and old.state == TAKEN
    return COMPLETED, old.first_taken if old else None, now if seen else None, ""


def _in_log(old: Entry | None, status: int, now) -> tuple | None:
    """A quest in the log, failed or still under way."""
    first = old.first_taken if old else None
    if status == questlog.FAILED:
        if old and old.state == BROKEN:
            return None
        return BROKEN, first or now, now, FAILED_REASON
    if old and old.state in (TAKEN, COMPLETED):
        # A completed quest back in the log is a repeatable taken again:
        # the ledger keeps that it was proven.
        return None
    return TAKEN, first or now, None, ""


def _next(old: Entry | None, status, rewarded: bool, now) -> tuple | None:
    """(state, first_taken, finished, reason) for one quest and character,
    or None to leave it as it is. `status` is its log status, or None when
    the quest is not in the log. Reward and log transitions live in their
    helpers so this function only selects which transition applies. It has
    four branches: rewarded, in log, abandoned, and unchanged."""
    if rewarded:
        return _rewarded(old, now)
    if status is not None and (
        int(status) == questlog.FAILED or int(status) in questlog.IN_LOG
    ):
        return _in_log(old, int(status), now)
    if old and old.state == TAKEN:
        return ABANDONED, old.first_taken, now, ABANDONED_REASON
    return None


def _index(names: dict, ledger_rows, log_rows, rewarded_rows) -> tuple:
    """(old, status, rewarded) keyed by (quest, guid), known guids only."""
    old = {}
    for row in ledger_rows or ():
        entry = _entry(row)
        if entry.guid in names:
            old[(entry.quest, entry.guid)] = entry
    status = {}
    for row in log_rows or ():
        guid = int(row["guid"])
        if guid in names:
            status[(int(row["quest"]), guid)] = row.get("status")
    rewarded = {
        (int(r["quest"]), int(r["guid"]))
        for r in rewarded_rows or ()
        if int(r["guid"]) in names
    }
    return old, status, rewarded


def changes(characters, ledger_rows, log_rows, rewarded_rows, now) -> list:
    """The Entry rows to write for these questers.

    `characters` maps guid -> name. A quester's quest is written when its
    state moves, or when the character's name has changed since.
    """
    names = {int(g): str(n) for g, n in (characters or {}).items()}
    old, status, rewarded = _index(names, ledger_rows, log_rows, rewarded_rows)
    out = []
    for key in sorted(set(old) | set(status) | rewarded):
        quest, guid = key
        was = old.get(key)
        moved = _next(was, status.get(key), key in rewarded, now)
        if moved is None:
            # names[guid] cannot miss: _index keeps only the questers' rows.
            if was is not None and was.character_name != names[guid]:
                out.append(replace(was, character_name=names[guid]))
            continue
        state, first, finished, reason = moved
        out.append(Entry(quest, guid, names[guid], state, first, finished, reason))
    return out


# --- what the endpoints read off it ------------------------------------------

# Which state a quest shows when several questers tried it: the best news
# first. A quest nobody tried is NOT_REACHED.
NOT_REACHED = "not_reached"
STATUS_ORDER = (COMPLETED, BROKEN, TAKEN, ABANDONED, NOT_REACHED)


def quest_status(states) -> str:
    """The one status of a quest off its attempts' states."""
    found = set(states or ())
    for state in STATUS_ORDER:
        if state in found:
            return state
    return NOT_REACHED
