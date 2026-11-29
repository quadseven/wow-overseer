"""Pure builders for the thought timeline and the web chat box.

The overseer's memory (overseer_thought) is written by the Discord bridge
and read by the map page; this module is everything that happens between
the rows and the screen - how a page of history ends, what "3m ago" means,
who spoke a line, exactly what the inner voice is asked, and what a garbled
or absent model reply degrades to.

Same seam rule as map_core/panel (infra#2597): map_server.py fetches rows,
calls in here, and writes bytes. No SQL, no HTTP, no LLM below this line,
which is what lets the stdlib suite test the whole feature.

One mind across surfaces: a line said on Discord and a line typed on the
web page land in the same table with the same shape, so each surface shows
the other's half of the conversation.

THE SECOND HALF OF THIS MODULE IS THE RULES FOR SAYING A THING AT ALL
(infra#3197), and it is here rather than in a module of its own because it
is the same subject seen from the other end: everything below decides what
reaches a chat window, and the four rules are shared by every module that
puts words in a character's mouth. They are pure predicates over facts the
caller supplies - no roster, no SQL, no clock of their own - so each one is
a function a test can hold, which is the point. What the operator watched on stream
is what named them:

    [Party] [Grog]: Grog give Og 20 Linen Cloth. Og need it for tailoring.
    [Party] [Grug]: Grug give Og 19 Linen Cloth. Og need it for tailoring.
    [Party] [Og]:   Og need cloth? Og know tailoring. Og make it, family
                    just bring the stuff.          (x58 in three minutes)

  SAY IT ONCE          keyed on the INTENT (speaker, subject, listener), so
                       a count drifting from 20 to 19, or the voice layer
                       rewording the same meaning, cannot defeat it.
  NEVER ADDRESS        a plea excludes its own speaker and a response
  YOURSELF             excludes whoever raised it. "Og need cloth? Og know
                       tailoring" is Og answering Og, which is also the
                       feedback loop that produced the 58.
  NEVER CLAIM A SKILL  checked against `character_skills` AT THE MOMENT OF
  YOU DO NOT HAVE      SPEAKING, never against a plan or a queued trade. Og
                       does not know tailoring: `overseer_trade` has held
                       `learn tailoring` at 'planned' since 2026-08-26 and
                       `character_skills` gives him Herbalism and nothing
                       else. A viewer cannot tell that line is wrong, which
                       is what makes it the worst of the three.
  READ THE ROOM        crafting chatter stands down while a dungeon run is
                       active. The operator, watching a Deadmines pull stop for a
                       cloth handover: "Why the fuck is the whole game
                       pausing to give Og cloth? They should say shut up we
                       are in a dungeon just wait."

Tickets: infra#2604, infra#3197; mod-overseer#169.
"""

from __future__ import annotations

import json
import re
import zlib
from collections.abc import Collection, Mapping, MutableMapping
from datetime import datetime

import voice

# overseer_thought.text is VARCHAR(2000); every string this module hands to
# the adapter is already short enough for the column.
MAX_TEXT = 2000

# One page must never be a whole-table scan serialized into one response:
# a busy character accumulates event thoughts every 30s forever.
DEFAULT_PAGE = 50
MAX_PAGE = 100

# What the human may type in one go. Longer than a playerbot command
# (core.MAX_COMMAND_LEN) because this is conversation, not a command line.
MAX_MESSAGE = 500

# How much history the model is shown. Bounded because the prompt is built
# per message and a character's history only grows.
RECENT_FOR_PROMPT = 8
# One history line in the prompt; a 2000-char event narration must not
# crowd out the seven other thoughts.
MAX_HISTORY_LINE = 200

# Both halves of a web exchange persist as source 'chat' - the enum has one
# value for conversation, and adding one is a schema change the worldserver
# image would have to agree with. This marker is what tells both surfaces
# (and the model, which sees the history verbatim) who spoke a line.
OVERSEER_PREFIX = "Overseer: "

# What gets persisted when the model says nothing usable. An honest line in
# the stream beats an invented in-character reply, and beats a lost message.
SILENT_LINE = "(the voice is silent - nothing came back)"

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_JSON_OBJECT_RE = re.compile(r"\{[^{}]*\}")


def page_size(raw: str | None) -> int:
    """Clamp a caller-supplied page size into the bounded range."""
    try:
        asked = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return DEFAULT_PAGE
    if asked < 1:
        return DEFAULT_PAGE
    return min(asked, MAX_PAGE)


def clean_message(raw: str) -> str:
    """The human's typed line, trimmed and bounded. Empty means no message."""
    return raw.strip()[:MAX_MESSAGE]


def overseer_line(text: str) -> str:
    """The human's words as they persist into the character's stream."""
    return (OVERSEER_PREFIX + text)[:MAX_TEXT]


def outage_line(name: str) -> str:
    """The reply row written when the inner voice cannot be reached.

    The human's message is already in the stream by this point; leaving the
    exchange half-written would read as the character ignoring them.
    """
    return f"{name} hears you, but the voice that speaks for them is silent right now."[
        :MAX_TEXT
    ]


def relative_when(created_at: datetime, now: datetime) -> str:
    """A "3m ago"-style label, from a caller-supplied now (so it is testable).

    The caller passes the DATABASE clock, not the pod clock: created_at is
    stamped by MySQL, and a few seconds of drift between the two machines
    would otherwise render fresh thoughts as happening in the future.
    """
    seconds = int((now - created_at).total_seconds())
    if seconds < 10:
        # Includes rows stamped "ahead" of now - a row written between the
        # SELECT and the NOW() read is legitimately newer than now.
        return "just now"
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def _speaker_and_text(source: str, text: str) -> tuple[str, str]:
    """Who said this line, and the line without its bookkeeping marker."""
    if text.startswith(OVERSEER_PREFIX):
        return "overseer", text[len(OVERSEER_PREFIX) :]
    # A Discord directive persists as source 'command' with the raw order
    # as its text - that is the Overseer speaking too, on the other surface.
    if source == "command":
        return "overseer", text
    return "character", text


def build_timeline(name: str, rows: list[dict], now: datetime, limit: int) -> dict:
    """One page of a character's thought history, newest first.

    `rows` are newest-first overseer_thought rows (id, source, text,
    created_at). The page ends with a cursor the caller passes back as
    `before` to walk further into the past; a short page means there is no
    more history, which is how the page knows to stop asking.
    """
    thoughts = []
    for row in rows:
        speaker, text = _speaker_and_text(row["source"], row["text"])
        thoughts.append(
            {
                "id": row["id"],
                "source": row["source"],
                "speaker": speaker,
                "text": text,
                "created_at": row["created_at"].isoformat(),
                "when": relative_when(row["created_at"], now),
            }
        )
    # A full page might be the exact end of history; the next request
    # returning nothing is cheaper than counting the whole table here.
    full = len(rows) == limit and limit > 0
    next_before = min(t["id"] for t in thoughts) if (full and thoughts) else None
    return {
        "name": name,
        "thoughts": thoughts,
        "next_before": next_before,
        "has_more": next_before is not None,
    }


def build_chat_prompt(
    *,
    name: str,
    level: int,
    race_name: str,
    class_name: str,
    zone: str,
    personality: str | None,
    health: int,
    max_health: int,
    in_combat: bool,
    recent: list[dict],
    text: str,
) -> str:
    """Everything the inner voice needs to answer as this character.

    Grounding, not invention: identity, body, place, and the character's own
    recent thoughts are handed to the model. It supplies voice and intent
    only - and its command choice is gated by voice.parse_decision, so the
    web surface can never deliver a string the vocabulary never sanctioned.
    """
    persona = f" Personality: {personality}." if personality else ""
    body = f"Your body: {health}/{max_health} health"
    body += ", and you are fighting right now." if in_combat else "."
    # Oldest first: the model reads history like a transcript, and the most
    # recent thought sits closest to the question being asked.
    lines = [
        f"  [{row['source']}] {row['text'][:MAX_HISTORY_LINE]}"
        for row in reversed(recent[:RECENT_FOR_PROMPT])
    ]
    history = "\n".join(lines) if lines else "  (nothing recent comes to mind)"
    vocab = "\n".join(f"  {cmd} - {what}" for cmd, what in voice.VOCABULARY.items())
    return (
        f"You are {name}, a level {level} {race_name} {class_name} standing in "
        f"{zone}, a character in World of Warcraft.{persona}\n"
        f"{body}\n"
        "Your recent thoughts, oldest first:\n"
        f"{history}\n\n"
        f'The Overseer speaks to you: "{text}"\n\n'
        "Answer them in character - one or two short sentences, your own voice, "
        "grounded in where you are and what just happened to you.\n"
        "If they asked you to DO something, also pick the ONE command from this "
        "list that carries it out:\n"
        f"{vocab}\n\n"
        "Answer with ONLY a JSON object, no other text:\n"
        '{"command": "<exactly one command from the list, or none>", '
        '"say": "<what you say back, in character>"}\n'
        'If they are only talking, use "none" for the command.'
    )


def _strip_reasoning(content: str) -> str:
    """Drop think-aloud blocks, including one the model never closed."""
    body = _THINK_TAG_RE.sub(" ", content)
    opened = body.lower().find("<think>")
    if opened != -1:
        # Unclosed: the model spent its whole budget thinking and never
        # answered. Everything from here on is private reasoning.
        body = body[:opened]
    return body


def _last_prose(body: str) -> str:
    """The last paragraph that reads like an answer rather than JSON debris."""
    for block in reversed(re.split(r"\n\s*\n", body)):
        lines = [
            line.strip()
            for line in block.splitlines()
            # A truncated object ('{"say": ') is debris, not something to
            # put in a character's mouth.
            if line.strip() and not line.strip().startswith(("{", "}", '"'))
        ]
        if lines:
            return " ".join(lines)
    return ""


def parse_reply(content: str) -> voice.Decision:
    """Whatever the model said, turned into something safe to persist.

    Defensive on purpose, and in this order (learned live on 2026-08-21):
    reasoning models narrate before they answer, so the answer is the LAST
    well-formed JSON object, not the first. A model that ignores the JSON
    ask and simply talks is still a perfectly good chat reply, so prose
    falls back to prose. Only when there is nothing usable at all does the
    exchange degrade to an admitted silence.

    Command validation is deliberately NOT re-implemented here:
    voice.parse_decision owns the select-and-parameterize gate, so there is
    exactly one place in the service that decides what may reach the game.
    """
    body = _strip_reasoning(content)
    data = None
    for candidate in reversed(_JSON_OBJECT_RE.findall(body)):
        try:
            data = json.loads(candidate)
            break
        except ValueError:
            continue
    if isinstance(data, dict) and str(data.get("say", "")).strip():
        return voice.parse_decision(body)
    prose = _last_prose(body)
    if prose:
        return voice.Decision(None, prose[: voice.MAX_SAY])
    if isinstance(data, dict):
        # A well-formed answer with no words in it: keep the command gate's
        # verdict, but say something rather than showing an empty bubble.
        return voice.Decision(voice.parse_decision(body).command, SILENT_LINE)
    return voice.Decision(None, SILENT_LINE)


# ---------------------------------------------------------------------------
# The rules for saying a thing out loud (infra#3197).
#
# Pure predicates over facts the caller supplies. Nothing below reads a
# roster, a database or a clock: `now` and `held` and `run` are arguments
# precisely so that the rule is the part a test can hold, and so that the
# same rule serves craftpleas.py, materials.py and bridge.py without any of
# them growing a private copy that drifts.
# ---------------------------------------------------------------------------

# How long one INTENT stays said before it may be said again.
#
# Thirty minutes, and the number is a viewing decision rather than an
# engineering one: the bar the operator set is that he never sees the same sentence
# twice in a screenful of party chat, and a screenful is a couple of minutes
# of a busy fight. kin.COOLDOWN_SECONDS is 90s for the opposite reason - a
# second real emergency in the same fight still deserves an answer, while a
# second announcement of the same handover never does.
SAY_ONCE_SECONDS = 1800.0


def say_key(*, speaker: str, subject: str, listener: str = "") -> tuple:
    """What a line MEANS, as the thing that gets remembered.

    THE KEY IS THE INTENT AND NEVER THE RENDERED SENTENCE. Two things defeat
    a key made of words, and both were on screen: the count in a handover
    drifts (20 Linen Cloth, then 19, because the stack is a different one),
    and the voice layer turns one meaning into two wordings ("Og make it,
    family just bring the stuff" and "Og make cloth. Family bring stuff.").
    Speaker, subject and listener are what is actually the same about those
    lines.

    Casefolded, because bots and people spell each other's names either way
    and "og" must not be a second Og.
    """
    return (
        (speaker or "").strip().casefold(),
        (subject or "").strip().casefold(),
        (listener or "").strip().casefold(),
    )


def should_say(
    said: Mapping, key: tuple, *, now: float, cooldown: float = SAY_ONCE_SECONDS
) -> bool:
    """Has this intent gone quiet long enough to be said again?

    `said` is the caller's ledger of key -> the monotonic moment it was last
    spoken, held for the life of the process the same way bridge.py holds
    `_last_muster_at` for kin and `_last_overheard_at` for overhear. A
    restart forgets, deliberately: the ledger is about a viewer's screen, and
    a process that has just come back has not filled anybody's screen.
    """
    last = said.get(key)
    if last is None:
        return True
    return (now - last) >= cooldown


def remember_said(
    said: MutableMapping, key: tuple, *, now: float, cooldown: float = SAY_ONCE_SECONDS
) -> None:
    """Stamp this intent as just said, and forget the ones that have expired.

    Pruning here rather than in a sweep keeps the ledger bounded by what is
    actually being repeated, which is the only thing it is ever asked about.
    """
    for old, when in list(said.items()):
        if (now - when) >= cooldown:
            del said[old]
    said[key] = now


def addressed_to_self(speaker: str, listener: str) -> bool:
    """Is this character about to talk to itself?

    The whole of "Og need cloth? Og know tailoring" is this predicate being
    absent: craftpleas answered a line without checking that the crafter it
    named was the character that asked, so Og answered Og, and his own answer
    then parsed as a fresh ask and answered itself 58 times.

    An empty listener is nobody, which is not the same as being yourself.
    """
    them = (listener or "").strip().casefold()
    if not them:
        return False
    return them == (speaker or "").strip().casefold()


# What a character's relationship to a trade can be. Three states and not a
# boolean, because "planned" is the case the family is actually in and the
# honest line for it is neither the claim nor silence.
HELD = "has"
LEARNING = "learning"
UNSKILLED = "neither"


def _for(table: Mapping, who: str) -> Collection:
    """One character's row from a name-keyed table, however it is spelled."""
    for name, skills in (table or {}).items():
        if str(name).strip().casefold() == who:
            return skills or ()
    return ()


def skill_state(name: str, skill: str, *, held: Mapping, planned: Mapping) -> str:
    """Does this character HAVE this trade, is it only planned, or neither?

    `held` is name -> the professions `character_skills` actually gives them,
    read at the moment of speaking. `planned` is name -> the professions the
    family has DECIDED they will end up with (professions.assigned, or the
    'planned' rows of overseer_trade). The two are separate arguments because
    conflating them is the bug: `professions.crafter_for` answers "who is
    assigned tailoring" and every caller read it as "who can make cloth".

    Order matters. HELD is checked first, so a trade that is both held and
    still queued reads as held - the world is the authority, never the queue.
    """
    who = (name or "").strip().casefold()
    what = (skill or "").strip().casefold()
    if not who or not what:
        return UNSKILLED
    if what in {str(s).strip().casefold() for s in _for(held, who)}:
        return HELD
    if what in {str(s).strip().casefold() for s in _for(planned, who)}:
        return LEARNING
    return UNSKILLED


# Words that turn a mention of a trade into an admission rather than a claim.
# "Og learning tailoring" names the trade and claims nothing; "Og know
# tailoring" names it and claims everything.
_HEDGE_RE = re.compile(
    r"\b(?:learn|learns|learning|learned|soon|some\s?day|going\s+to|will|"
    r"not\s+yet|no\s+yet|no\s+know|not\s+know|no\s+can)\b",
    re.I,
)


def honest_claim(text: str, *, skill: str, state: str) -> bool:
    """Is this sentence still true once the voice layer has reworded it?

    The last gate, and it exists because the plain line goes through an LLM
    between the decision and the chat window. A hedged line can come back
    unhedged ("Og learning tailoring" -> "Og know tailoring") and it would be
    a lie in the family's mouth with nothing between it and the stream. The
    caller falls back to the plain line when this says no.

    HELD claims are always honest, whatever the wording: the character really
    does have the trade. LEARNING may name the trade only with a hedge.
    UNSKILLED may not name it at all - there is nothing true to say.
    """
    body = text or ""
    what = (skill or "").strip()
    if state == HELD or not what:
        return True
    if not re.search(rf"\b{re.escape(what)}\b", body, re.I):
        return True
    if state == LEARNING:
        return bool(_HEDGE_RE.search(body))
    return False


# The jobs during which the family has something better to do than talk about
# reagents. From jobs.MODES, named here rather than imported so this module
# keeps its no-dependency shape; test_chat.py asserts the two agree.
BUSY_JOBS = frozenset({"dungeon"})


def mid_run(name: str, *, run: Mapping | None, jobs: Mapping) -> bool:
    """Is this character in the middle of a dungeon run right now?

    `run` is the `overseer_dungeon_run` row whose state is 'active', or None
    when there is no run. `jobs` is name -> `overseer_roster.job`.

    THE MEMBER LIST IS PREFERRED AND THE JOB IS THE FALLBACK. A run row
    carries the names that were on the instance map, which is the precise
    answer; rows written before that column was filled carry an empty string,
    and for those the roster's job='dungeon' is what is left to go on. Asking
    the job alone would be wrong on its own - all five sit at job='dungeon'
    between runs as well, and that is not a reason to go quiet forever.
    """
    if not run or str(run.get("state") or "").strip().lower() != "active":
        return False
    who = (name or "").strip().casefold()
    if not who:
        return False
    members = run.get("members") or ()
    if isinstance(members, str):
        members = members.replace(";", ",").split(",")
    named = {str(m).strip().casefold() for m in members if str(m).strip()}
    if named:
        return who in named
    for roster_name, job in (jobs or {}).items():
        if str(roster_name).strip().casefold() == who:
            return str(job or "").strip().lower() in BUSY_JOBS
    return False


def _run_map_id(run: Mapping) -> int | None:
    try:
        return int(run["map_id"])
    except (KeyError, TypeError, ValueError):
        return None


def _run_member_names(run: Mapping) -> set[str]:
    members = run.get("members") or ()
    if isinstance(members, str):
        members = members.replace(";", ",").split(",")
    return {str(member).strip().casefold() for member in members if str(member).strip()}


def _leader_left_run(run: Mapping, live_maps: Mapping[str, int], map_id: int) -> bool:
    leader = str(run.get("leader_name") or "").strip().casefold()
    if not leader:
        return False
    leader_map = next(
        (
            int(member_map)
            for name, member_map in live_maps.items()
            if str(name).strip().casefold() == leader
        ),
        None,
    )
    return leader_map is not None and leader_map != map_id


def run_has_present_member(
    run: Mapping | None, live_maps: Mapping[str, int] | None
) -> bool:
    """Whether an active run still contains a member in its instance.

    The durable run row can outlive the party after a crash or an incomplete
    exit. When fresh snapshot rows are available, they are the authority for
    whether the family is still on that run's map. ``None`` means the snapshot
    read failed, so callers must fail closed and retain the busy state.
    """
    if not run or str(run.get("state") or "").strip().lower() != "active":
        return False
    if live_maps is None:
        return True
    map_id = _run_map_id(run)
    if map_id is None:
        return True
    names = _run_member_names(run)
    if not names:
        return bool(live_maps)
    if _leader_left_run(run, live_maps, map_id):
        return False
    return any(
        str(name).strip().casefold() in names and int(member_map) == map_id
        for name, member_map in live_maps.items()
    )


def stand_down(speaker: str, *, subject: str = "", place: str = "") -> str:
    """What a character says instead, when it is asked mid-run.

    The operator's own words for the line he wanted: "They should say shut up we are
    in a dungeon just wait." Said ONCE, keyed like every other intent - the
    fault being fixed is a loop that cannot read the room, and a stand-down
    repeated every tick would be the same loop wearing better manners.
    """
    where = (place or "").strip() or "the deep place"
    thing = (subject or "").strip()
    # Capitalised because it opens its own sentence: "... in The Deadmines.
    # cloth wait." reads as a typo rather than as caveman grammar, and the
    # register is deliberate.
    tail = f" {thing[:1].upper()}{thing[1:]} wait." if thing else ""
    return f"{speaker} say not now. Family fight in {where}.{tail}"


# --- RUN TALK: the party and the guild say something about what happened ---
#
# WHY (#2153). The families played whole dungeon runs in near silence: five
# hours in Maraudon and party chat said nothing about a boss going down, a
# member dying or an epic dropping, and guild chat carried only the canned
# asks. People talk about what is in front of them. These rules turn the run's
# own rows into a few short lines, and nothing else into any.
#
# HONESTY. Every line is keyed to one event row the caller read: a boss kill
# row, a death row, a loot row, a run's end. No row, no line, so a run's party
# chat names only kills and deaths that happened in it.
#
# SPARSE. At most PARTY_LINES_PER_PASS lines a run a pass. Three or more
# deaths in one pass are one line naming them all, the way a wipe is called,
# not a line a corpse. A drop below rare quality says nothing.
#
# NEVER THE SAME LINE TWICE IN A RUN. Each run keeps the lines it said; a
# wording already said is skipped for the next one in its pool, and a pool
# with every wording said stays silent rather than repeat. The guild keeps the
# same ledger, bounded to GUILD_SAID_KEEP lines. Only the LEDGERS_KEEP most
# recently spoken-in runs and guilds keep a ledger (and a guild its last
# moment spoken); an older one is forgotten, so a long-lived process does not
# grow a ledger for every run it ever saw.
#
# THE GUILD AT A HUMAN RATE. Guild chat answers only notable events (an epic
# or better drop, a boss the guild's families had never killed, a level that
# is a multiple of ten), once each, never once per member. It waits
# GUILD_DELAY_SECONDS so the answer reads as somebody noticing, lets an event
# older than GUILD_STALE_SECONDS lapse, and speaks at most one line a guild
# every GUILD_GAP_SECONDS. The speaker is a guildmate from another family when
# one is there, so the guild's celebration shows on another family's stream.
#
# PURE: rows in, lines out. The caller holds one RunTalk for the process and
# passes the clock; a restart forgets, and RunTalk.prime keeps it from
# answering what happened before it started.

RUN_TALK_SOURCE = "overseer:runtalk"
GUILD_TALK_SOURCE = "overseer:guildtalk"

PARTY_LINES_PER_PASS = 3
BURST_DEATHS = 3
RARE_QUALITY = 3
EPIC_QUALITY = 4
DING_EVERY = 10
# A worn piece is "genuinely old" when its required level is this far below
# the level of the member who just replaced it.
OLD_GEAR_LEVELS = 10
GUILD_DELAY_SECONDS = 45
GUILD_STALE_SECONDS = 900
GUILD_GAP_SECONDS = 240
# An event older than this when RunTalk first reads it happened before the
# process started listening, and is not answered.
PRIME_SECONDS = 120
ANSWERED_KEEP = 5000
GUILD_SAID_KEEP = 500
LEDGERS_KEEP = 200

# The colors the client draws an item name in, by quality.
_QUALITY_COLOR = {
    0: "ff9d9d9d",
    1: "ffffffff",
    2: "ff1eff00",
    3: "ff0070dd",
    4: "ffa335ee",
    5: "ffff8000",
    6: "ffe6cc80",
}

_PARTY_WORDS = {
    "boss_kill": (
        "{boss} down. Nice.",
        "There goes {boss}.",
        "gg {boss}",
        "{boss} done, keep moving",
        "Clean kill on {boss}.",
        "That's {boss}. Next.",
        "{boss} dead, drink up and go",
    ),
    "death": (
        "{who} down!",
        "rip {who}",
        "lost {who}, careful",
        "{who} is down, res after this pull",
        "{who}! hang on",
    ),
    "death_by": (
        "{killer} got {who}",
        "{who} down to {killer}, watch it",
        "{killer} just flattened {who}",
    ),
    "burst": (
        "{names} down. Regroup.",
        "Ouch. {names} dead.",
        "{names} gone, that pull was too big",
    ),
    "wipe": (
        "Wipe. Run back and go again?",
        "well that went badly",
        "ugh, wipe",
        "everyone dead? ok, run back",
    ),
    "clear": (
        "{door} done. gg all",
        "That's {door} cleared, good run",
        "{door} finished, nice work everyone",
    ),
    "stall": (
        "We're stuck in {door}, calling it",
        "This {door} run is going nowhere",
        "Can't get any further in {door}. Out.",
    ),
    "loot_3": (
        "{item}, nice",
        "ooh {item}",
        "got {item}",
    ),
    "loot_4": (
        "{item}!! yes",
        "EPIC. {item}",
        "no way, {item}",
        "{item}, finally",
    ),
    "loot_5": (
        "{item}... I'm shaking",
        "{item}!!! cannot believe it",
    ),
}

_OLD_GEAR_WORDS = (
    " Bye {worn}, worn since level {worn_level}.",
    " Retiring my level {worn_level} {worn}.",
    " That {worn} from level {worn_level} can go.",
)

_GUILD_WORDS = {
    "first": (
        "Guild first {boss}! gz {who} and crew",
        "{boss} down for the first time, gz {who}",
        "First {boss} kill for the guild, nice {who}",
    ),
    "epic": (
        "gz {who} on {item}",
        "{item}? grats {who}!",
        "nice {item} {who}, jealous",
    ),
    "ding": (
        "gz on {level} {who}!",
        "{level} already {who}? grats",
        "ding {level}! gz {who}",
    ),
}


def item_link(entry, name: str, quality, level=0) -> str:
    """`name` linked the way the client links an item in chat.

    The 3.3.5 shape: a color span around |Hitem:<entry>:<enchant>:<four gems>:
    <suffix>:<unique>:<link level>|h[<name>]|h. The relay strips it back to
    "[name]" before Discord sees it (relay.sanitize).
    """
    color = _QUALITY_COLOR.get(_int(quality), _QUALITY_COLOR[1])
    return "|c%s|Hitem:%d:0:0:0:0:0:0:0:%d|h[%s]|h|r" % (
        color,
        _int(entry),
        _int(level),
        name,
    )


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _seed(key: str) -> int:
    """A stable number for `key`: the same event picks the same way on every
    run of the process, unlike hash() of a str."""
    return zlib.crc32(str(key).encode("utf-8"))


def _fresh(pool, values: Mapping, said: Collection, key: str) -> str:
    """The first wording of `pool`, from a place `key` picks, whose line was
    not said yet. "" when every wording has been said."""
    if not pool:
        return ""
    start = _seed(key) % len(pool)
    for step in range(len(pool)):
        line = pool[(start + step) % len(pool)].format(**values)
        if _folded(line) not in said:
            return line
    return ""


def _folded(line: str) -> str:
    return " ".join(str(line).split()).casefold()


def _pick(names, key: str, avoid: str = "") -> str:
    """One of `names`, not `avoid` when anyone else is there, chosen by `key`."""
    others = [n for n in names if n and n.casefold() != (avoid or "").casefold()]
    pool = others or [n for n in names if n]
    if not pool:
        return ""
    return sorted(pool)[_seed(key) % len(pool)]


def _names_said(names) -> str:
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def old_gear(worn: Mapping | None, level) -> bool:
    """Is the worn piece genuinely old for the member's level?"""
    if not worn:
        return False
    worn_level = _int(worn.get("level"))
    return worn_level > 0 and _int(level) - worn_level >= OLD_GEAR_LEVELS


def _loot_values(event: Mapping) -> dict:
    return {
        "item": item_link(
            event.get("entry"),
            event.get("name", ""),
            event.get("quality"),
            event.get("level"),
        ),
    }


def _loot_line(event: Mapping, said: Collection) -> tuple[str, str]:
    """(speaker, line) for a drop: the winner says it, louder the rarer."""
    quality = min(_int(event.get("quality")), 5)
    if quality < RARE_QUALITY:
        return "", ""
    key = event["key"]
    line = _fresh(_PARTY_WORDS["loot_%d" % quality], _loot_values(event), said, key)
    worn = event.get("worn")
    if line and old_gear(worn, event.get("level")):
        tail = _OLD_GEAR_WORDS[_seed(key) % len(_OLD_GEAR_WORDS)]
        line += tail.format(
            worn=worn.get("name", ""), worn_level=_int(worn.get("level"))
        )
    return event.get("who", ""), line


def _party_line(event: Mapping, members, said: Collection) -> tuple[str, str]:
    """(speaker, line) for one party event, or ("", "") for silence."""
    kind = event.get("kind")
    key = event["key"]
    who = event.get("who", "")
    if kind == "loot":
        return _loot_line(event, said)
    if kind == "death" and event.get("killer"):
        kind = "death_by"
    pool = _PARTY_WORDS.get(kind, ())
    values = {
        "boss": event.get("boss", ""),
        "who": who,
        "killer": event.get("killer", ""),
        "names": _names_said(event.get("names", ())),
        "door": event.get("door", "") or "this place",
    }
    speaker = _pick(members, key, avoid=who if kind != "boss_kill" else "")
    if kind in ("death", "death_by") and speaker.casefold() == who.casefold():
        return "", ""
    return speaker, _fresh(pool, values, said, key)


def _with_bursts(events: list) -> list:
    """Three or more deaths of one run in a pass become one line naming all."""
    deaths = [e for e in events if e.get("kind") == "death"]
    if len(deaths) < BURST_DEATHS:
        return events
    names = sorted({e.get("who", "") for e in deaths if e.get("who")})
    burst = {
        "kind": "burst",
        "key": "burst:" + ",".join(e["key"] for e in deaths),
        "names": names,
        "covers": [e["key"] for e in deaths],
    }
    return [burst] + [e for e in events if e.get("kind") != "death"]


_PARTY_ORDER = {"burst": 0, "death": 0, "boss_kill": 1, "loot": 2}


class RunTalk:
    """What the party and the guild have said, and what was answered.

    `answered` holds event keys already spoken for, or let lapse; `said`
    holds, per run (and per guild), the folded lines already spoken there.
    """

    def __init__(self) -> None:
        self.answered: dict = {}
        self.said: dict = {}
        self.guild_spoke: dict = {}
        self.primed = False

    def _answer(self, key: str) -> None:
        self.answered[key] = True
        while len(self.answered) > ANSWERED_KEEP:
            del self.answered[next(iter(self.answered))]

    def _ledger(self, scope: tuple) -> set:
        """The lines said in this run or guild, kept most recent last."""
        said = self.said.pop(scope, set())
        self.said[scope] = said
        while len(self.said) > LEDGERS_KEEP:
            del self.said[next(iter(self.said))]
        return said

    def _spoke(self, guild, now: float) -> None:
        self.guild_spoke.pop(guild, None)
        self.guild_spoke[guild] = now
        while len(self.guild_spoke) > LEDGERS_KEEP:
            del self.guild_spoke[next(iter(self.guild_spoke))]

    def prime(self, events) -> None:
        """Mark what happened before the process listened as answered."""
        if self.primed:
            return
        self.primed = True
        for event in events:
            if _int(event.get("age"), PRIME_SECONDS + 1) > PRIME_SECONDS:
                self._answer(event["key"])

    def party(self, events, members: Mapping) -> list:
        """[(speaker, line, scope)] for the party events of this pass.

        `events` carry `run` (the run they happened in); `members` maps a run
        to the names in it. Each event is answered once, spoken or not.
        """
        by_run: dict = {}
        for event in events:
            if event["key"] not in self.answered:
                by_run.setdefault(event.get("run"), []).append(event)
        lines = []
        for run, todo in by_run.items():
            lines.extend(self._party_run(run, todo, members.get(run, ())))
        return lines

    def _party_run(self, run, todo: list, members) -> list:
        said = self._ledger(("run", run))
        lines = []
        ordered = sorted(
            _with_bursts(todo), key=lambda e: _PARTY_ORDER.get(e.get("kind"), 3)
        )
        for event in ordered:
            for key in event.get("covers", [event["key"]]):
                self._answer(key)
            if len(lines) >= PARTY_LINES_PER_PASS:
                continue
            speaker, line = _party_line(event, members, said)
            if speaker and line:
                said.add(_folded(line))
                lines.append((speaker, line, run))
        return lines

    def guild(self, events, speakers: Mapping, now: float) -> list:
        """[(speaker, line, guild)] for the notable guild events of this pass.

        `events` carry `guild` and `age` (seconds since it happened);
        `speakers` maps a guild to {name: family} of members who may speak.
        """
        lines = []
        for event in sorted(events, key=lambda e: -_int(e.get("age"))):
            line = self._guild_event(event, speakers.get(event.get("guild"), {}), now)
            if line:
                lines.append(line)
        return lines

    def _guild_event(self, event: Mapping, speakers: Mapping, now: float):
        key = event["key"]
        age = _int(event.get("age"))
        if key in self.answered or age < GUILD_DELAY_SECONDS:
            return None
        if age > GUILD_STALE_SECONDS:
            self._answer(key)
            return None
        guild = event.get("guild")
        last = self.guild_spoke.get(guild)
        if last is not None and now - last < GUILD_GAP_SECONDS:
            return None
        self._answer(key)
        speaker = _guild_speaker(event, speakers)
        said = self._ledger(("guild", guild))
        line = _fresh(
            _GUILD_WORDS.get(event.get("kind"), ()), _guild_values(event), said, key
        )
        if not speaker or not line:
            return None
        said.add(_folded(line))
        while len(said) > GUILD_SAID_KEEP:
            said.pop()
        self._spoke(guild, now)
        return (speaker, line, guild)


def _guild_speaker(event: Mapping, speakers: Mapping) -> str:
    """A guildmate from another family when one is there, else any other."""
    who = event.get("who", "")
    family = speakers.get(who)
    others = [n for n, f in speakers.items() if f != family and n != who]
    if others:
        return _pick(others, event["key"])
    return _pick([n for n in speakers if n != who], event["key"])


def _guild_values(event: Mapping) -> dict:
    return {
        "who": event.get("who", ""),
        "boss": event.get("boss", ""),
        "level": _int(event.get("level")),
        "item": item_link(
            event.get("entry"),
            event.get("name", ""),
            event.get("quality"),
            event.get("level"),
        )
        if event.get("kind") == "epic"
        else "",
    }


# --- from the realm's rows to RunTalk's events ---
#
# The caller reads, over the last few minutes: overseer_event rows (boss_kill,
# item_loot, level_up) with `age` in seconds and, for a drop, `worn` (the
# piece in the slot it goes in); overseer_death rows; and the families'
# overseer_dungeon_run rows, active or lately ended, with `ended_age` and
# `door` (the map's name). `family_of` maps a roster name to its family.

_RUN_ENDS = {"wipe": "wipe", "complete": "clear", "stalled": "stall"}


def run_members(run: Mapping, family_of: Mapping) -> list:
    """The names in a run: its own member list, else its family's roster."""
    named = sorted(_run_member_names(run))
    by_fold = {str(n).casefold(): n for n in family_of}
    if named:
        return [by_fold.get(n, n) for n in named]
    family = family_of.get(run.get("leader_name"))
    return sorted(n for n, f in family_of.items() if family and f == family)


def _run_of(name: str, map_id, age, runs, family_of: Mapping):
    """The run `name` was in when a row `age` seconds old was written there."""
    family = family_of.get(name)
    for run in runs:
        if family is None or family_of.get(run.get("leader_name")) != family:
            continue
        if _int(run.get("map_id"), -1) != _int(map_id, -2):
            continue
        ended = run.get("ended_age")
        if str(run.get("state")) == "active" or (
            ended is not None and _int(age) >= _int(ended)
        ):
            return run
    return None


def _event_of(row: Mapping) -> dict | None:
    kind = row.get("kind")
    who = row.get("character_name", "")
    base = {"who": who, "age": _int(row.get("age"))}
    if kind == "boss_kill":
        return {
            **base,
            "kind": "boss_kill",
            "key": "boss:%s" % row.get("id"),
            "boss": row.get("subject_name", ""),
        }
    if kind == "item_loot":
        return {
            **base,
            "kind": "loot",
            "key": "loot:%s" % row.get("id"),
            "entry": row.get("subject_id"),
            "name": row.get("subject_name", ""),
            "quality": _int(row.get("subject_quality")),
            "level": _int(row.get("level")),
            "worn": row.get("worn"),
        }
    if kind == "death":
        return {
            **base,
            "kind": "death",
            "key": "death:%s" % row.get("id"),
            "killer": row.get("killer_name") or "",
        }
    return None


def party_events(event_rows, death_rows, runs, family_of: Mapping) -> tuple[list, dict]:
    """(events, members by run id) for the party lines of this pass.

    Only a row written on the map of its family's run, while that run was on,
    is the run's: a kill or a death anywhere else says nothing in party.
    """
    events = []
    for row in [*event_rows, *({**d, "kind": "death"} for d in death_rows)]:
        run = _run_of(
            row.get("character_name", ""),
            row.get("map"),
            row.get("age"),
            runs,
            family_of,
        )
        event = _event_of(row) if run else None
        if event:
            events.append({**event, "run": run.get("id")})
    for run in runs:
        kind = _RUN_ENDS.get(str(run.get("outcome") or ""))
        if kind and run.get("ended_age") is not None:
            events.append(
                {
                    "kind": kind,
                    "key": "end:%s" % run.get("id"),
                    "run": run.get("id"),
                    "door": run.get("door", ""),
                    "age": _int(run.get("ended_age")),
                }
            )
    members = {run.get("id"): run_members(run, family_of) for run in runs}
    return events, members


def guild_events(event_rows, guild_of: Mapping, first_kills: Collection) -> list:
    """The notable events of the families' guilds: an epic or better drop, a
    boss kill whose row id is in `first_kills` (the guild's first of that
    boss), and a level that is a multiple of DING_EVERY."""
    events = []
    for row in event_rows:
        who = row.get("character_name", "")
        guild = guild_of.get(who)
        event = _notable(row) if guild is not None else None
        if event and (event["kind"] != "first" or row.get("id") in first_kills):
            events.append(
                {**event, "who": who, "guild": guild, "age": _int(row.get("age"))}
            )
    return events


def _notable(row: Mapping) -> dict | None:
    kind = row.get("kind")
    if kind == "item_loot" and _int(row.get("subject_quality")) >= EPIC_QUALITY:
        return {
            "kind": "epic",
            "key": "epic:%s" % row.get("id"),
            "entry": row.get("subject_id"),
            "name": row.get("subject_name", ""),
            "quality": _int(row.get("subject_quality")),
            "level": _int(row.get("level")),
        }
    if kind == "boss_kill":
        return {
            "kind": "first",
            "key": "first:%s" % row.get("id"),
            "boss": row.get("subject_name", ""),
        }
    level = _int(row.get("subject_id"))
    if kind == "level_up" and level > 0 and level % DING_EVERY == 0:
        return {"kind": "ding", "key": "ding:%s" % row.get("id"), "level": level}
    return None
