"""What a class quest use row answered, and what the bridge does next.

THE ROWS. classquest.py writes `use-item-on creature:<entry> item:<entry>` and
`use-gameobject <entry>` as kind='quest' rows beside `take quest:` and
`turnin quest:` (quadseven/mod-overseer#865). The module answers a use in the
status column and in the result JSON:

  applied    outcome `progressed` (a quest counter or status moved) or `spent`
             (nothing counted, but the item was used up, a loot window opened
             or the item's cooldown started: the bridge re-reads the quest log)
  unchanged  outcome `nothing`: the use changed nothing the character could be
             read for
  error      a refusal, or `unreadable` (the character left the world). The
             result carries `reason` (the literal in `detail`) and `retry`: `never` (the row is wrong: ask someone), `elsewhere`
             (the character stands in an instance: leave and walk again) or
             `later` (too far, no target in reach, the creature dead, a fight,
             a move: wait, and walk again when the target is out of reach)

A WORLDSERVER BEFORE #865 knows neither verb. Its quest parser answers any
other command `malformed request: want take quest:<id> or turnin quest:<id>`.
That is UNSUPPORTED, and the bridge plans from classquest.Book.plain() for
WALK_UNSUPPORTED_SECONDS (guildroute), as it does for a walk row the module
does not know: every use quest is named as blocked, as it was, and nothing is
asked of the world until the window passes.

The result's `outcome` is the word to read; `verdict` is only the read-back
and says nothing for a refusal.

PURE MODULE: a row's answer in, a verdict out. No MySQL, no clock, no sleeping.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import classquest

# Verdicts.
PROGRESSED = "progressed"
SPENT = "spent"
NOTHING = "nothing"
RETRY = "retry"
ELSEWHERE = "elsewhere"
NEVER = "never"
UNREADABLE = "unreadable"
UNSUPPORTED = "unsupported"
WAITING = "waiting"

# The use did something: the quest log is read again next pass.
DONE = frozenset({PROGRESSED, SPENT})

# What an older worldserver says to a quest command it cannot parse.
OLD_QUEST_PARSER = "malformed request: want take quest:"

# The module's refusal literals (mod-overseer QuestUseRefusal), for a result
# that carries no `retry`. Anything not named here is worth asking again.
NEVER_REASONS = (
    "malformed use-item-on command",
    "malformed use-gameobject command",
    "character has no bot AI",
    "that item has no spell that takes a creature target",
    "the character does not carry that item",
    "the core will not let this character use that item",
    "malformed use-spell-on command",
    "the character does not know that spell",
    "that spell takes no creature target",
    "malformed fly-eye command",
    "no eye serves that quest",
    "a building of the quest has no marker on this map",
    "expected talk creature:<entry> menu:<id> option:<index> quest:<id>",
    "no known dialogue for this quest and option",
)
ELSEWHERE_REASONS = ("character is inside an instance or battleground",)
# A target out of reach: one walk toward it again may fix it.
# A main-hand cast beside a spell focus names the forge it cannot reach in its own
# words: the member is not near a Runeforge yet, so it walks to one again.
OUT_OF_REACH = (
    "no such target within reach on this map",
    "the target is too far to use the item or object",
    "no Runeforge is within spell range",
)
# A target that is not there yet: it respawns, so the wait is long.
TARGET_DEAD = "the creature is dead"

# Asks per step: the first and, after a wait or a walk, two more.
MAX_ATTEMPTS = 3
# Walks toward the target again within one step.
REWALKS = 1
# Seconds to wait before asking again, by what refused.
LATER_WAIT_SECONDS = 20.0
# Asks at a circle a script summons, each after a walk back to it: they fit into
# the two minutes it stands.
FOCUS_ATTEMPTS = 4
DEAD_WAIT_SECONDS = 60.0


# Refusals in a row, the same words each time with no use done between, after
# which the use is a defect and not a wait (#678): three steps of
# MAX_ATTEMPTS asks each.
STREAK_LIMIT = 9
# A talk is asked once a step, and given up after this many that did not
# complete the quest, whatever each one said (#4431).
TALK_LIMIT = 3
# A spirit that a use brings rises when the fight is won and stays two minutes:
# the talk is asked every few seconds for this long, fight included.
SPIRIT_SECONDS = 300.0
SPIRIT_WAIT_SECONDS = 10.0
# On arrival the walk back lets the member go, and its own play had it 158 yards
# off half a minute later, with the spirit standing there. The walk back therefore
# asks for a stay past the next ask and the walk up to the spirit; each new walk
# takes the stay over.
SPIRIT_STAY_SECONDS = 40
# The module's words while it takes a member up to a creature that is near but
# out of a dialogue's reach: on its way, so no failed talk.
WALKS_UP = "walking up to the quest creature"


class RefusalStreaks:
    """Per (member, quest): how many times in a row the module refused the use
    with the same reason."""

    def __init__(self):
        self._by: dict = {}

    def refused(self, name, quest, reason, limit=STREAK_LIMIT) -> bool:
        """Record one refusal; True when the same reason has now stood
        `limit` times running. The quest is then given up and the run is over:
        after the hold-off it needs `limit` refusals again."""
        key = (name, int(quest))
        last, count = self._by.get(key, ("", 0))
        count = count + 1 if last == reason else 1
        if count >= limit:
            self._by.pop(key, None)
            return True
        self._by[key] = (reason, count)
        return False

    def done(self, name, quest) -> None:
        self._by.pop((name, int(quest)), None)


@dataclass(frozen=True)
class UseAnswer:
    """One reading of a use row: `state`, the sentence for the log, whether to
    walk toward the target again, and the seconds to wait before asking again."""

    state: str
    said: str = ""
    rewalk: bool = False
    wait: float = 0.0


def is_use_row(command) -> bool:
    """True for a quest row that uses an item, a gameobject or a spell, flies the
    Eye of Acherus, or hears a creature out."""
    head = str(command or "").split(" ", 1)[0]
    return head in (
        classquest.USE_ITEM,
        classquest.USE_OBJECT,
        classquest.USE_HERE,
        classquest.USE_SPELL,
        classquest.CAST_MAINHAND,
        classquest.FLY_EYE,
        classquest.TALK,
    )


def spirit_walk(command) -> str:
    """The walk row back to where the spirit rises, held there on arrival."""
    return "%s stay:%d" % (command, SPIRIT_STAY_SECONDS)


def walks_up(answer) -> bool:
    """Whether a talk row's answer says the member is walking up to it."""
    return str((answer or {}).get("detail") or "") == WALKS_UP


def is_talk_row(command) -> bool:
    """True for a row that hears a quest's creature out (classquest.TALK)."""
    return str(command or "").split(" ", 1)[0] == classquest.TALK


def _body(result) -> dict:
    if isinstance(result, dict):
        return result
    try:
        parsed = json.loads(result or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def unsupported(status, detail) -> bool:
    """True when this answer says the worldserver does not carry the verbs."""
    return str(status or "").strip().lower() == "error" and str(
        detail or ""
    ).startswith(OLD_QUEST_PARSER)


def _retry_word(detail, body) -> str:
    word = str(body.get("retry") or "").strip().lower()
    if word in (NEVER, ELSEWHERE, "later"):
        return word
    if detail in NEVER_REASONS:
        return NEVER
    if detail in ELSEWHERE_REASONS:
        return ELSEWHERE
    return "later"


def only_a_pet(result) -> bool:
    """Whether all a use changed is that the member has a pet it had not.

    That is the whole success of a tame. At a summoning circle it is the
    member's own demon back at its side: the quest's demon is no pet, and it
    has not come."""
    body = _body(result)
    return bool(body.get("pet_gained")) and body.get("counter_before") == body.get(
        "counter_after"
    )


def _applied(holder, body) -> UseAnswer:
    """An 'applied' row: the module says progressed or spent, nothing else."""
    word = str(body.get("outcome") or "").lower()
    if word == PROGRESSED:
        return UseAnswer(PROGRESSED, "%s's use moved its quest" % holder)
    if word == SPENT:
        return UseAnswer(
            SPENT, "%s's use was spent; the quest log is read again" % holder
        )
    return UseAnswer(
        UNREADABLE,
        "%s's use row read 'applied' without a reading in its result" % holder,
    )


def _refused(holder, detail, body) -> UseAnswer:
    """An 'error' row: unreadable, or a refusal with its retry word."""
    if str(body.get("outcome") or "").lower() == UNREADABLE:
        return UseAnswer(
            UNREADABLE, "%s left the world before its use could be read" % holder
        )
    retry = _retry_word(detail, body)
    why = detail or "the world refused the use and said nothing about why"
    if retry == NEVER:
        return UseAnswer(NEVER, "%s cannot do this use: %s" % (holder, why))
    if retry == ELSEWHERE:
        return UseAnswer(
            ELSEWHERE, "%s cannot use it here: %s" % (holder, why), rewalk=True
        )
    wait = DEAD_WAIT_SECONDS if detail == TARGET_DEAD else LATER_WAIT_SECONDS
    return UseAnswer(
        RETRY,
        "%s's use is refused for now: %s" % (holder, why),
        detail in OUT_OF_REACH,
        wait,
    )


def judge(holder, status, detail, result, command="") -> UseAnswer:
    """What one use row's status, detail and result say. `command` is the row's
    own: a worldserver older than `fly-eye` still carries every other verb, so
    that answer ends this one quest and not every use quest of the guild."""
    status = str(status or "").strip().lower()
    detail = str(detail or "").strip()
    body = _body(result)
    if status in ("pending", "claimed", "verifying", ""):
        return UseAnswer(WAITING, "%s's use row has not been answered" % holder)
    talk = is_talk_row(command)
    if unsupported(status, detail) and talk:
        return UseAnswer(
            NEVER,
            "this worldserver does not carry the %s order yet, so %s cannot hear "
            "the quest's creature out" % (classquest.TALK, holder),
        )
    if unsupported(status, detail):
        if str(command or "").split(" ", 1)[0] == classquest.FLY_EYE:
            return UseAnswer(
                NEVER,
                "this worldserver does not carry the %s order yet, so %s cannot fly "
                "the Eye of Acherus" % (classquest.FLY_EYE, holder),
            )
        return UseAnswer(
            UNSUPPORTED,
            "this worldserver answered the use as %r, so it cannot use a quest "
            "item or object yet; use quests are named as blocked until it can" % detail,
        )
    if status == "applied" and talk:
        # Its result carries the quest's status and no outcome word: the module
        # writes `applied` only when the quest is complete.
        return UseAnswer(PROGRESSED, "%s heard its quest's creature out" % holder)
    if status == "applied":
        return _applied(holder, body)
    if status == "unchanged":
        return UseAnswer(
            NOTHING, "%s's use changed nothing: %s" % (holder, detail or "no reading")
        )
    return _refused(holder, detail, body)
