"""The Watcher's director: who the observer character follows, and when it moves.

Pure module, the same seam as relay and guildrun: rows in, decisions out. No
database, no network, no clock read except the `now` the caller passes. The
bridge owns the loop and the writes (`_watch_loop`), the map server owns the
operator's HTTP door; both hand the SAME mandate row to this module.

WHAT THE WATCHER IS. One real client session logged in as a GM character, kept
invisible and flying, that the operator points at somebody ("watch Grug",
"watch dungeon ragefire") so the stream of that session shows them. It is a
camera, not a player: it never fights, loots, speaks or joins a group.

THE ONE CHANNEL. A dot-command reaches a client character the way every other
GM line in this project does: an `overseer_command` row of kind 'gm', which
mod-overseer runs through that character's own session at its own security
level (DoGmCommand). Nothing here opens a second road. `/follow` is different
in kind: it is a CLIENT command the worldserver never sees, so no row can carry
it. This module therefore does its smooth following with `.appear` and says,
as a hint, what the client-side command would be.

WHY AN ALLOW-LIST OF OBSERVER COMMANDS AND NOT relay.GM_ALLOWED_PREFIXES. That
list is generous on purpose (it moves and heals other characters, and admits
`group`). The Watcher must be able to do exactly two things to the world: put
itself into the observer state, and move itself next to someone. `observer_allows`
is that list, in full, and the bridge refuses to queue any line that fails it.

WHAT THE CORE DOES WITH `.appear` (azerothcore-wotlk cs_misc.cpp, the pinned
build):

  - to yourself: refused.
  - to a target in a battleground or arena: only with `.gm on`; the GM is added
    to that battleground. This module refuses arenas outright, because walking
    into a rated match as a participant is not observing it.
  - to a target in a dungeon: refused when the GM is in a group that is not the
    target's, and refused when the GM is not in GM mode and has no group. In
    GM mode the entry checks (level, key, full instance, raid in combat) are
    all bypassed (MapMgr::PlayerCannotEnter, InstanceMap::CannotEnter).
  - the GM is bound to the target's instance when it has no bind for that
    map and difficulty. A bind it already holds WINS: the GM is sent to its
    own bound instance, not the target's. Hence `.instance unbind all` before
    every appear into an instance from outside it (it skips the map the GM is
    standing in, so it cannot be run from inside).
  - a teleport to the SAME map id is a near teleport and stays in the GM's own
    instance, so moving between two instances of one map needs a hop out first.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence, TypedDict

WATCHER_NAME = os.environ.get("OVERSEER_WATCHER_NAME", "Watcher").strip() or "Watcher"


def attach_mode(env: Mapping[str, str]) -> bool:
    """Is the camera attached by viewpoint (#3807, a spike) instead of moved?

    On unless OVERSEER_WATCH_ATTACH says off. The module answers `watch` and
    `unwatch` only from the revision that parses them, so the setting is turned
    on for a world whose worldserver runs that revision."""
    value = (env.get("OVERSEER_WATCH_ATTACH") or "").strip().lower()
    return value not in ("0", "false", "off", "no")


ATTACH_MODE = attach_mode(os.environ)

_NAME_RE = re.compile(r"^[A-Za-z]{2,12}$")

# ---------------------------------------------------------------- allow-list --

MAX_SPEED = 6.0
FLY_SPEED = 3.0

# The state the Watcher is put in at every login: GM mode (which the core's
# entry checks key on, and which makes it unattackable and ignored by bots) and
# `visible off`. These are the only lines the module runs for the camera besides
# its moves (mod-overseer, DoGmCommand): kind='gm' is retired for every other
# character, and a line the module does not run comes back `error`, so asking for
# more at every login would only fill the queue with refusals.
# natural-only: the Watcher is the operator's camera; these commands only
# queue through bridge._insert_gm, which is operator-only.
BOOT_COMMANDS = (
    ".gm on",
    ".gm visible off",
)

# Where a hop out of an instance lands. Eastern Kingdoms, so never an instance.
HOP_COMMAND = ".tele stormwind"
UNBIND_COMMAND = ".instance unbind all"

# The viewpoint lines (mod-overseer, ParseObserveRow): `watch <name>` points the
# camera's view at a character on its own map and instance, and `unwatch` gives
# it back. The module's WATCH_VERB and UNWATCH_VERB are the same words, pinned
# by tests/test_director.py.
WATCH_VERB = "watch"
UNWATCH_COMMAND = "unwatch"

_FIXED = frozenset(
    c.lstrip(".") for c in BOOT_COMMANDS if not c.startswith(".modify")
) | {HOP_COMMAND.lstrip("."), UNBIND_COMMAND.lstrip("."), UNWATCH_COMMAND}
_NAMED_RE = re.compile(r"^(?:appear|" + WATCH_VERB + r") [a-z]{2,12}$")
_SPEED_RE = re.compile(r"^modify speed all ([0-9]{1,2}(?:\.[0-9])?)$")
_WS = re.compile(r"\s+")


def _normalize(command: str) -> str:
    return _WS.sub(" ", (command or "").strip().lstrip(".").strip()).lower()


def observer_allows(command: str) -> bool:
    """Is this the Watcher's to run? Whole-line match, never a prefix."""
    body = _normalize(command)
    if body in _FIXED or _NAMED_RE.match(body):
        return True
    m = _SPEED_RE.match(body)
    return bool(m) and 0.1 <= float(m.group(1)) <= MAX_SPEED


def is_watcher(name: str) -> bool:
    return (name or "").strip().lower() == WATCHER_NAME.lower()


# ------------------------------------------------------------------- the world --

BATTLEGROUND_MAPS = frozenset({30, 489, 529, 566, 607, 628})
ARENA_MAPS = frozenset({559, 562, 572, 617, 618})
RAID_MAPS = frozenset(
    {
        249,
        309,
        409,
        469,
        509,
        531,
        532,
        533,
        534,
        544,
        548,
        550,
        564,
        565,
        568,
        580,
        603,
        615,
        616,
        624,
        631,
        649,
        724,
    }
)
# Instance maps by id, for the one case instance_id cannot answer: a target on
# an instance map whose instance has not been assigned a row yet.
INSTANCE_MAPS = (
    BATTLEGROUND_MAPS
    | ARENA_MAPS
    | RAID_MAPS
    | frozenset(
        {
            33,
            34,
            36,
            43,
            47,
            48,
            70,
            90,
            109,
            129,
            189,
            209,
            229,
            230,
            289,
            329,
            349,
            389,
            429,
            540,
            542,
            543,
            545,
            546,
            547,
            552,
            553,
            554,
            555,
            556,
            557,
            558,
            560,
            574,
            575,
            576,
            578,
            585,
            595,
            599,
            600,
            601,
            602,
            604,
            608,
            619,
            632,
            650,
            658,
            668,
        }
    )
)

# /follow gives up past about forty yards; inside this the camera is held.
FOLLOW_RANGE = 35.0
MIN_APPEAR_GAP = 15.0
APPEAR_BUDGET = (12, 600.0)  # at most 12 moves in any 600 seconds
MANDATE_TTL = 1800  # seconds an order lives without being renewed
BOOT_SETTLE = 8.0  # seconds after queuing the boot lines before moving

# Refusal codes. The text is what the operator reads.
R_WATCHER_OFFLINE = "watcher_offline"
R_TARGET_OFFLINE = "target_offline"
R_SELF = "self"
R_ARENA = "arena"
R_GROUPED = "watcher_grouped"
R_UNRESOLVED = "instance_unresolved"
R_NO_TARGET = "no_target"
R_RATE = "rate_limited"
R_SETTLING = "settling"
R_AT_REST = "at_rest"
R_FAILED = "move_failed"
R_OTHER_MAP = "other_map"

REFUSALS = {
    R_WATCHER_OFFLINE: "the Watcher is not in the world (its client is not logged in)",
    R_TARGET_OFFLINE: "the target is not in the world",
    R_SELF: "the target is the Watcher itself",
    R_ARENA: "the target is in an arena; the Watcher does not enter a match as a participant",
    R_GROUPED: "the Watcher is in a group, and the core refuses `.appear` into a dungeon "
    "unless the GM is in the target's own group; the Watcher never joins one, "
    "so a group means something invited it and it must leave first",
    R_UNRESOLVED: "the target stands on an instance map whose instance is not resolved yet; "
    "trying again when it is",
    R_NO_TARGET: "nothing to watch matches that",
    R_RATE: "moves are rate limited",
    R_SETTLING: "the Watcher is still taking up its observer state",
    R_AT_REST: "the order has ended and the Watcher is out of every instance",
    R_FAILED: "the world refused the move",
    R_OTHER_MAP: "the target is on another map or instance, and the camera's view "
    "attaches only on its own; the view is given back before the Watcher is moved there",
}


@dataclass(frozen=True)
class Spot:
    """One character's row in the world snapshot, only what the director reads."""

    name: str
    map_id: int = 0
    instance_id: int = 0
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    in_combat: bool = False
    group_leader: int = 0

    @property
    def place(self) -> tuple[int, int]:
        return (self.map_id, self.instance_id)

    def distance(self, other: "Spot") -> float:
        return math.dist((self.x, self.y, self.z), (other.x, other.y, other.z))


def spot_from_row(row: Mapping) -> Spot:
    return Spot(
        name=str(row["name"]),
        map_id=int(row.get("map_id") or 0),
        instance_id=int(row.get("instance_id") or 0),
        x=float(row.get("pos_x") or 0),
        y=float(row.get("pos_y") or 0),
        z=float(row.get("pos_z") or 0),
        in_combat=bool(row.get("in_combat")),
        group_leader=int(row.get("group_leader") or 0),
    )


@dataclass(frozen=True)
class Run:
    """A guild run as overseer_guild_run records it."""

    id: int
    guild: str
    keyword: str
    tank: str
    members: tuple[str, ...]
    state: str
    created: float = 0.0


def run_from_row(row: Mapping) -> Run:
    members = tuple(
        part.split(":", 1)[0]
        for part in str(row.get("members") or "").split(",")
        if part
    )
    created = row.get("created")
    return Run(
        id=int(row["id"]),
        guild=str(row.get("guild") or ""),
        keyword=str(row.get("keyword") or ""),
        tank=str(row.get("tank") or ""),
        members=members,
        state=str(row.get("state") or ""),
        created=float(created) if created is not None else 0.0,
    )


# ------------------------------------------------------------------- the order --

KINDS = ("character", "family", "guild", "run", "dungeon", "bg", "raid", "off")

USAGE = (
    "watch <character> | family [key] | guild <name> | run <id> | "
    "dungeon <keyword> | bg | raid | off"
)


@dataclass(frozen=True)
class Spec:
    kind: str
    arg: str = ""

    def text(self) -> str:
        return f"{self.kind} {self.arg}".strip()


@dataclass(frozen=True)
class SpecError:
    why: str


@dataclass(frozen=True)
class WatchDirective:
    """The operator's order, as Discord or the HTTP door hands it over."""

    spec: str
    source: str


_WORD_RE = re.compile(r"^[a-z][a-z-]{1,31}$")
_GUILD_RE = re.compile(r"^[A-Za-z][A-Za-z' ]{1,23}$")


def _bad(what: str, text: str) -> SpecError:
    return SpecError(f"'{text}' is not {what}. {USAGE}")


def _arg_character(rest: str):
    return (
        Spec("character", rest)
        if _NAME_RE.match(rest)
        else _bad("a character name", rest)
    )


def _arg_family(rest: str):
    if rest and not _WORD_RE.match(rest.lower()):
        return _bad("a family key", rest)
    return Spec("family", rest.lower())


def _arg_guild(rest: str):
    return Spec("guild", rest) if _GUILD_RE.match(rest) else _bad("a guild name", rest)


def _arg_run(rest: str):
    ok = rest.isdigit() and len(rest) <= 9
    return Spec("run", rest) if ok else _bad("a run id", rest)


def _arg_dungeon(rest: str):
    ok = _WORD_RE.match(rest.lower())
    return Spec("dungeon", rest.lower()) if ok else _bad("a dungeon keyword", rest)


# The first word of an order -> how the rest of it is read.
_HEADS = {
    "off": lambda rest: Spec("off"),
    "stop": lambda rest: Spec("off"),
    "clear": lambda rest: Spec("off"),
    "bg": lambda rest: Spec("bg"),
    "battleground": lambda rest: Spec("bg"),
    "raid": lambda rest: Spec("raid"),
    "character": _arg_character,
    "char": _arg_character,
    "family": _arg_family,
    "guild": _arg_guild,
    "run": _arg_run,
    "dungeon": _arg_dungeon,
}


def parse_watch(text: str) -> Spec | SpecError:
    """The grammar of an order. `watch` in front is optional."""
    words = (text or "").strip().split()
    if words and words[0].lower() == "watch":
        words = words[1:]
    if not words:
        return SpecError(f"watch what? {USAGE}")
    head, rest = words[0].lower(), " ".join(words[1:]).strip()
    reader = _HEADS.get(head)
    if reader is not None:
        return reader(rest)
    if not rest and _NAME_RE.match(words[0]):
        return Spec("character", words[0])
    return SpecError(f"I do not know how to watch '{text.strip()}'. {USAGE}")


# ------------------------------------------------------------ the page's order --

# The dashboard's Watch button sends a run id and nothing else. It never sends
# a sentence for the grammar above to interpret, and it shares one camera with
# whoever else is looking: a click on a DIFFERENT group inside this many seconds
# of the last order is refused with the wait, so two viewers cannot flip the
# picture back and forth under each other. The same group renews at once.
SPECTATE_DWELL = 90.0
_MAX_RUN_ID = 999_999_999  # what _arg_run's nine digits can carry


def spectate_spec(run) -> Spec | SpecError:
    """`run <id>` for an integer id; anything else, a string included, is refused."""
    if isinstance(run, bool) or not isinstance(run, int) or not 1 <= run <= _MAX_RUN_ID:
        return SpecError("the run to watch must be a positive whole number")
    return parse_watch(f"run {run}")


def order_run(spec: str) -> int | None:
    """The run id an order names, or None when it names anything else."""
    parsed = parse_watch(spec or "")
    if isinstance(parsed, SpecError) or parsed.kind != "run":
        return None
    return int(parsed.arg)


def spectate_character(name) -> Spec | SpecError:
    """`character <name>` for a plain name string, through parse_watch's grammar.

    Only a string of the grammar's name shape gets that far; the Watcher itself
    is refused here, before anything is written, as the bridge would refuse it
    later with the same reason."""
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        return SpecError("the character to watch must be a name of 2 to 12 letters")
    if is_watcher(name):
        return SpecError(REFUSALS[R_SELF])
    return parse_watch(f"character {name}")


def spectate_stop() -> Spec:
    """The order that ends the watch."""
    return Spec("off")


def order_character(spec: str) -> str:
    """The character an order names, or '' when it names anything else."""
    parsed = parse_watch(spec or "")
    if isinstance(parsed, SpecError) or parsed.kind != "character":
        return ""
    return parsed.arg


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    switch_in: int = 0
    reason: str = ""


def _order_age(row: Mapping) -> float:
    """Seconds since the order was given. Each order lives MANDATE_TTL seconds
    from the moment it is written, so the time left says how old it is."""
    return max(0.0, MANDATE_TTL - float(row.get("ttl") or 0))


def spectate_verdict(row: Mapping | None, spec_text: str) -> Verdict:
    """May this order replace the one the camera is on?"""
    if not mandate_active(row):
        return Verdict(True)
    if str(row.get("spec") or "") == spec_text:
        return Verdict(True)
    age = _order_age(row)
    if age >= SPECTATE_DWELL:
        return Verdict(True)
    wait = max(1, math.ceil(SPECTATE_DWELL - age))
    on = str(row.get("spec") or "something else")
    return Verdict(
        False,
        wait,
        f"The camera is on {on}, pointed there {int(age)} seconds ago. "
        f"It can be switched in {wait} seconds.",
    )


# Cooldown between queueing Watcher encoder restarts in overseer_stream, and
# the honest wait estimate shown while the stream agent restarts the encoder.
RECOVERY_COOLDOWN_SECONDS = 30
RECOVERY_ESTIMATE_SECONDS = 30


@dataclass(frozen=True)
class RecoveryVerdict:
    queue: bool
    retry_in: int
    estimate_seconds: int
    state: str = ""
    waited_seconds: int | None = None


def _stream_waited(stream_row: Mapping, now: float) -> int | None:
    started = stream_row.get("requested_seconds")
    if started is None:
        return None
    try:
        return max(0, int(float(now) - float(started)))
    except (TypeError, ValueError):
        return None


def recovery_verdict(stream_row: Mapping | None, now: float) -> RecoveryVerdict:
    """Decide whether to queue a new Watcher encoder restart and compute the
    honest wait estimate.

    Coalesces concurrent viewer requests inside RECOVERY_COOLDOWN_SECONDS while
    an existing Watcher row is already requested or starting.
    """
    if not stream_row:
        return RecoveryVerdict(
            queue=True,
            retry_in=RECOVERY_COOLDOWN_SECONDS,
            estimate_seconds=RECOVERY_ESTIMATE_SECONDS,
        )
    state = str(stream_row.get("state") or "").strip().lower()
    waited = _stream_waited(stream_row, now)
    if (
        state in ("requested", "starting")
        and waited is not None
        and waited < RECOVERY_COOLDOWN_SECONDS
    ):
        remaining = max(1, RECOVERY_COOLDOWN_SECONDS - waited)
        estimate = max(1, RECOVERY_ESTIMATE_SECONDS - waited)
        return RecoveryVerdict(
            queue=False,
            retry_in=remaining,
            estimate_seconds=estimate,
            state=state,
            waited_seconds=waited,
        )
    return RecoveryVerdict(
        queue=True,
        retry_in=RECOVERY_COOLDOWN_SECONDS,
        estimate_seconds=RECOVERY_ESTIMATE_SECONDS,
        state=state,
        waited_seconds=waited,
    )


def recovery_summary(stream_row: Mapping | None, now: float) -> dict | None:
    """Optional recovery summary for GET /api/spectate from the Watcher's
    overseer_stream row, or None when no row is present."""
    if not stream_row:
        return None
    state = str(stream_row.get("state") or "").strip().lower()
    if not state:
        return None
    waited = _stream_waited(stream_row, now)
    if state in ("requested", "starting"):
        estimate = (
            max(1, RECOVERY_ESTIMATE_SECONDS - waited)
            if waited is not None
            else RECOVERY_ESTIMATE_SECONDS
        )
    else:
        estimate = 0
    return {
        "state": state,
        "waited_seconds": waited,
        "estimate_seconds": estimate,
    }


_NOTE_ACTION = re.compile(r"^[^:]*:\s*([a-z]+)\b")


def note_state(note: str, target: str) -> str:
    """What the director last did, as one word the card can draw.

    arrived: it saw the Watcher on the target's map and instance within follow
    range. moving: a move line is out and the Watcher has not been seen there.
    held: the rate limit is holding it. failed: the world refused the move.
    refused: the director would not move (offline, arena, no target). waiting:
    nothing has been decided yet. Read from the note the loop writes, so no
    schema change and no second source of truth for what the loop did."""
    if not target:
        return "waiting"
    m = _NOTE_ACTION.match(note or "")
    action = m.group(1) if m else ""
    if action == FOLLOW:
        return "arrived"
    if action in (APPEAR, HOP, BOOT):
        return "moving"
    if action == FAILED:
        return "failed"
    if action == REFUSE:
        return "refused"
    if action == HOLD:
        return "held" if "rate limited" in (note or "") else "moving"
    return "waiting"


_NOTE_REASON = re.compile(
    r"^[^:]*:\s*(?:failed,\s*the world refused the move:\s*|refuse,\s*|hold,\s*)(.*)$"
)


def note_reason(note: str) -> str:
    """The why in a failed, refused or held note, or '' for any other."""
    m = _NOTE_REASON.match(note or "")
    return m.group(1).strip() if m else ""


# The module's confirmed per-camera watch state (wow-overseer#3809).
#
# THE WRITER IS NOT IN THIS REPO. `quadseven/mod-overseer` at the pinned
# AC_OVERSEER_SHA must publish one row per camera to this table, and until it
# does the site has no confirmed viewpoint and therefore never claims one. The
# precise places the module must write from, at the pin
# fe0ca8f3c9f6e30c144b81fb2aeb19ba3b01db5d:
#
#   - `src/mod_overseer.cpp`, the `D::ObserveVerb::Watch` branch (~72156): a
#     row after the PLAYER_FARSIGHT read-back proves the view took, and a
#     refusal reason on the branch that returns one.
#   - `OverseerWatch::ReleaseView` (~9295) and
#     `OverseerWatch::ReleaseAround` (~9334): clear or detach the row when a
#     view is given back, a target leaves the map, or the Watcher logs out.
#
# The row is keyed by the camera (watcher) name. A queued `watch` line or the
# Watcher's body standing nearby is not a confirmed viewpoint; only a row with
# `attached` true is.
WATCH_STATE_TABLE = "overseer_watch_state"
WATCH_STATE_FIELDS = (
    "watcher",
    "target",
    "target_guild",
    "zone",
    "subzone",
    "map",
    "instance",
    "attached",
    "attached_since",
    "last_replace_reason",
    "refusal_reason",
)


def _epoch_seconds(value):
    """A row timestamp as epoch seconds, or None when it cannot be read."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    stamp = getattr(value, "timestamp", None)
    if callable(stamp):
        try:
            return float(stamp())
        except (OverflowError, OSError, ValueError):
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def watch_state(row: Mapping | None) -> dict | None:
    """The module's confirmed watch row, projected to the site's contract.

    Every named field is always present so a reader can tell a missing value
    from a missing row. A missing row projects to None: no confirmed state.
    """
    if not row:
        return None

    def text(key: str) -> str:
        return str(row.get(key) or "")

    def number(*keys: str) -> int:
        for key in keys:
            value = row.get(key)
            if value is None or value == "":
                continue
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
        return 0

    def flag(key: str) -> bool:
        value = row.get(key)
        if isinstance(value, str):
            return value.strip().lower() not in ("", "0", "false", "no", "off")
        return bool(value)

    return {
        "watcher": text("watcher") or WATCHER_NAME,
        "target": text("target"),
        "target_guild": text("target_guild"),
        "zone": text("zone"),
        "subzone": text("subzone"),
        "map": number("map", "map_id"),
        "instance": number("instance", "instance_id"),
        "attached": flag("attached"),
        "attached_since": _epoch_seconds(row.get("attached_since")),
        "last_replace_reason": text("last_replace_reason"),
        "refusal_reason": text("refusal_reason"),
    }


def spectate_state(row: Mapping | None, watch: Mapping | None = None) -> dict:
    """What the page draws its "now watching" state from.

    `arrived` is true only when `watch` is the module's confirmed row and its
    `attached` is true. The order's note and the Watcher's body standing near
    the target are intent, not proof: a follow note without a confirmed row is
    `unconfirmed`, never "arrived". A row from an inactive order is ignored so
    a stale row cannot keep claiming a watch after the order lapses.
    """
    if not mandate_active(row):
        return {
            "active": False,
            "run": None,
            "character": "",
            "spec": "",
            "target": "",
            "note": str(row.get("note") or "") if row else "",
            "expires_in": 0,
            "switch_in": 0,
            "state": "",
            "arrived": False,
            "reason": "",
            "watch": None,
        }
    spec = str(row.get("spec") or "")
    wait = max(0, math.ceil(SPECTATE_DWELL - _order_age(row)))
    note = str(row.get("note") or "")
    target = str(row.get("target") or "")
    state = note_state(note, target)
    reason = note_reason(note)
    if state == "arrived":
        state, reason = "unconfirmed", "the camera's viewpoint is not confirmed"
    confirmed = watch_state(watch)
    if confirmed is not None:
        target = confirmed["target"] or target
        if confirmed["attached"] and confirmed["target"]:
            state, reason = "arrived", ""
        elif confirmed["refusal_reason"]:
            state, reason = "refused", confirmed["refusal_reason"]
    return {
        "active": True,
        "run": order_run(spec),
        "character": order_character(spec),
        "spec": spec,
        "target": target,
        "note": str(row.get("note") or ""),
        "expires_in": int(row.get("ttl") or 0),
        "switch_in": wait,
        "state": state,
        "arrived": state == "arrived",
        "reason": reason,
        "watch": confirmed,
    }


# ------------------------------------------------------------------ live now --


class LiveNow(TypedDict):
    """GET /api/live: each list holds one group per live dungeon run, raid or
    battleground, every group with an `order` the POST on /api/spectate takes."""

    dungeons: list[dict]
    raids: list[dict]
    battlegrounds: list[dict]


MIN_CROWD = 2  # a raid or battleground needs this many to be worth a camera


def _seat_words(seat: Mapping) -> dict:
    return {"name": str(seat.get("name") or ""), "seat": str(seat.get("seat") or "")}


def _run_progress(run: Mapping) -> str:
    total = int(run.get("bosses_total") or 0)
    done = int(run.get("bosses_done") or 0)
    deaths = int(run.get("deaths") or 0)
    bosses = f"{done} of {total} bosses down" if total else "bosses not measured"
    out = f"{bosses}, {deaths} death{'' if deaths == 1 else 's'}"
    secs = int(run.get("seconds_inside") or 0)
    if secs:
        out += f", {max(1, secs // 60)} min inside"
    return out


def _crowd_groups(spots, maps, seats, place_name, kind):
    roles = {n: r for n, r in seats}
    places: dict = {}
    for s in spots:
        if s.map_id in maps and s.instance_id and not is_watcher(s.name):
            places.setdefault(s.place, []).append(s)
    out = []
    for (map_id, instance_id), group in places.items():
        if len(group) < MIN_CROWD:
            continue
        names = sorted(s.name for s in group)
        tanks = [n for n in names if roles.get(n) == "tank"]
        healers = [n for n in names if roles.get(n) == "healer"]
        pick = tanks[0] if tanks else _fight_centre(group).name
        fighting = sum(1 for s in group if s.in_combat)
        out.append(
            {
                "kind": kind,
                "map_id": map_id,
                "instance_id": instance_id,
                "place": place_name(map_id),
                "count": len(group),
                "fighting": fighting,
                "tanks": len(tanks),
                "healers": len(healers),
                "members": names[:40],
                "progress": f"{len(group)} inside, {fighting} fighting",
                "order": {"character": pick},
            }
        )
    out.sort(key=lambda g: (-g["count"], g["map_id"], g["instance_id"]))
    return out


def live_now(spots, runs, seats, place_name) -> LiveNow:
    """Every active dungeon run, raid and battleground, each with the order
    that jumps the Watcher into it. `runs` are the site's run views; a run is
    live only while it is inside. Raids and battlegrounds come from the fresh
    snapshot, one group per (map, instance), and are jumped into by a seated
    tank when there is one, else the middle of the fight. The Watcher itself
    is never counted."""
    dungeons = [
        {
            "kind": "dungeon",
            "run": int(r["id"]),
            "guild": str(r.get("guild") or ""),
            "title": str(r.get("title") or ""),
            "place": str(r.get("place") or ""),
            "seats": [_seat_words(m) for m in (r.get("members") or [])],
            "progress": _run_progress(r),
            "order": {"run": int(r["id"])},
        }
        for r in runs
        if str(r.get("state") or "") == "inside"
    ]
    dungeons.sort(key=lambda g: g["run"])
    return {
        "dungeons": dungeons,
        "raids": _crowd_groups(spots, RAID_MAPS, seats, place_name, "raid"),
        "battlegrounds": _crowd_groups(
            spots, BATTLEGROUND_MAPS, seats, place_name, "battleground"
        ),
    }


def parse_watch_message(text: str):
    """A Discord line that starts with `watch`, or None for anything else."""
    stripped = (text or "").strip()
    if not stripped.lower().startswith("watch") or (
        len(stripped) > 5 and not stripped[5].isspace()
    ):
        return None
    return stripped


# -------------------------------------------------------------- target choice --


@dataclass(frozen=True)
class Pick:
    name: str
    why: str


@dataclass(frozen=True)
class Refused:
    code: str
    text: str


def _fight_centre(spots: Sequence[Spot]) -> Spot:
    """The player with the most fighters within 40 yards, in-combat first.

    A flag carrier is not in the snapshot, and nothing here pretends it is: the
    fight is the next best thing to point a camera at.
    """

    def crowd(s: Spot) -> int:
        return sum(1 for o in spots if o.in_combat and s.distance(o) <= 40.0)

    return sorted(spots, key=lambda s: (-int(s.in_combat), -crowd(s), s.name))[0]


def _biggest_place(spots: Sequence[Spot]) -> list[Spot]:
    places: dict = {}
    for s in spots:
        places.setdefault(s.place, []).append(s)
    if not places:
        return []
    return sorted(places.values(), key=lambda g: (-len(g), g[0].place))[0]


def _run_pick(
    runs: Sequence[Run],
    by_name: Mapping[str, Spot],
    current: str,
    label: str,
    rotate: bool = False,
):
    inside = [r for r in runs if r.state == "inside"]
    if not inside:
        return Refused(R_NO_TARGET, f"no {label} run is inside a dungeon right now")

    def here(r: Run) -> list[str]:
        return [
            n
            for n in dict.fromkeys((r.tank, *r.members))
            if n in by_name and by_name[n].instance_id > 0
        ]

    ranked = sorted(inside, key=lambda r: (-len(here(r)), -r.created, -r.id))
    for run in ranked:
        names = here(run)
        if names:
            keep = current if current in names else names[0]
            if rotate and current in names:
                keep = names[(names.index(current) + 1) % len(names)]
            who = "tank" if keep == run.tank else "member"
            return Pick(keep, f"{who} of {run.guild} run {run.id} ({run.keyword})")
    return Refused(R_NO_TARGET, f"no {label} run has a member inside yet")


def _pick_character(spec, by_name, **_):
    name = {n.lower(): n for n in by_name}.get(spec.arg.lower())
    if name is None:
        return Refused(R_TARGET_OFFLINE, f"{spec.arg} is not in the world")
    return Pick(name, "the named character")


def _pick_family(spec, by_name, *, heads, families, current, rotate=False, **_):
    table = dict(heads or {})
    if not table:
        return Refused(R_NO_TARGET, "no family has a head on record")
    key = spec.arg or next(iter(table))
    head = table.get(key)
    if head is None:
        return Refused(R_NO_TARGET, f"no family '{key}' ({', '.join(table)})")
    members = [
        n for n in dict.fromkeys((head, *(families or {}).get(key, ()))) if n in by_name
    ]
    if current in members:
        chosen = (
            members[(members.index(current) + 1) % len(members)] if rotate else current
        )
        return Pick(chosen, f"member of the {key} family")
    if members:
        return Pick(members[0], f"member of the {key} family")
    if head not in by_name:
        text = f"{head}, head of the {key} family, is not in the world"
        return Refused(R_TARGET_OFFLINE, text)
    return Pick(head, f"head of the {key} family")


def _pick_guild(spec, by_name, *, runs, current, **_):
    mine = [r for r in runs if r.guild.lower() == spec.arg.lower()]
    return _run_pick(mine, by_name, current, spec.arg)


def _pick_dungeon(spec, by_name, *, runs, current, **_):
    mine = [r for r in runs if spec.arg in r.keyword.lower()]
    return _run_pick(mine, by_name, current, spec.arg)


def _pick_run(spec, by_name, *, runs, current, rotate=False, **_):
    run = next((r for r in runs if r.id == int(spec.arg)), None)
    if run is None:
        return Refused(R_NO_TARGET, f"there is no run {spec.arg}")
    if run.state != "inside":
        state = run.state or "not inside"
        return Refused(R_NO_TARGET, f"run {run.id} is {state}, not in a dungeon")
    return _run_pick([run], by_name, current, f"run {run.id}", rotate=rotate)


def _crowd_pick(by_name, maps, current, noun, seats=()):
    """The fullest place on `maps`: keep the current target if it is still
    there, else a seated tank, else the middle of the fight."""
    group = _biggest_place([s for s in by_name.values() if s.map_id in maps])
    if not group:
        return Refused(R_NO_TARGET, f"no {noun} has anyone in it")
    names = [s.name for s in group]
    if current in names:
        return Pick(current, f"still in the fullest {noun}")
    tanks = [n for n, role in seats if role == "tank" and n in names]
    if tanks:
        return Pick(sorted(tanks)[0], f"a tank of the fullest {noun}")
    return Pick(
        _fight_centre(group).name, f"the middle of the fight in the fullest {noun}"
    )


def _pick_bg(spec, by_name, *, current, **_):
    return _crowd_pick(by_name, BATTLEGROUND_MAPS, current, "battleground")


def _pick_raid(spec, by_name, *, current, seats, **_):
    return _crowd_pick(by_name, RAID_MAPS, current, "raid", seats)


_PICKERS = {
    "character": _pick_character,
    "family": _pick_family,
    "guild": _pick_guild,
    "dungeon": _pick_dungeon,
    "run": _pick_run,
    "bg": _pick_bg,
    "raid": _pick_raid,
}


def pick_target(
    spec: Spec,
    spots: Sequence[Spot],
    *,
    runs: Sequence[Run] = (),
    seats: Sequence[tuple[str, str]] = (),
    heads: Mapping[str, str] | None = None,
    families: Mapping[str, Sequence[str]] | None = None,
    current: str = "",
    excluded: Sequence[str] = (),
    rotate: bool = False,
) -> Pick | Refused:
    """Who the Watcher should be beside, from the order and the world."""
    picker = _PICKERS.get(spec.kind)
    if picker is None:
        return Refused(R_NO_TARGET, USAGE)
    by_name = {
        s.name: s for s in spots if not is_watcher(s.name) and s.name not in excluded
    }
    return picker(
        spec,
        by_name,
        runs=runs,
        seats=seats,
        heads=heads,
        families=families,
        current=current,
        rotate=rotate,
    )


# ----------------------------------------------------------------- the decision --

FAILED = "failed"
BOOT, HOLD, FOLLOW, HOP, APPEAR, REFUSE, RETREAT = (
    "boot",
    "hold",
    "follow",
    "hop",
    "appear",
    "refuse",
    "retreat",
)
ATTACH, ATTACHED, RELEASE = "attach", "attached", "release"

# An attach is written again after this long even when the director believes
# the view is held: the module releases the view before a far teleport that can
# still be aborted, and a target can leave and come back between two ticks, so
# the director's belief can go stale with nothing in the snapshot to show it.
# The module answers a `watch` for the view it already holds without touching it.
REATTACH_SECONDS = 30.0


@dataclass(frozen=True)
class View:
    """The last `watch` the module was sent and did not refuse."""

    name: str
    place: tuple[int, int]
    at: float


@dataclass(frozen=True)
class Decision:
    action: str
    commands: tuple[str, ...] = ()
    reason: str = ""
    code: str = ""
    client_hint: str = ""


def _is_instance(spot: Spot) -> bool:
    return spot.instance_id > 0 or spot.map_id in INSTANCE_MAPS


def _budget_left(moves: Sequence[float], now: float) -> bool:
    count, window = APPEAR_BUDGET
    return sum(1 for t in moves if now - t < window) < count


def budget_refill_in(moves: Sequence[float], now: float) -> int:
    """Whole seconds until the budget has room for one more move (0: it has).

    The budget is a sliding window, so room comes back when the oldest move
    inside it ages out, which is the figure the card tells the operator."""
    count, window = APPEAR_BUDGET
    live = sorted(t for t in moves if now - t < window)
    if len(live) < count:
        return 0
    # Room opens when enough of the oldest moves have left the window.
    frees = live[len(live) - count]
    return max(1, math.ceil(frees + window - now))


def _refuse(code: str) -> Decision:
    return Decision(REFUSE, reason=REFUSALS[code], code=code)


def _refusal_for(
    watcher: Spot | None, target: Spot | None, *, attach: bool = False
) -> Decision | None:
    """The reasons the Watcher must not move at all, in the order they are named.

    A group matters only to `.appear` into a dungeon, so a view set by `watch`
    is not refused for it."""
    if watcher is None:
        return _refuse(R_WATCHER_OFFLINE)
    if target is None:
        return _refuse(R_TARGET_OFFLINE)
    if is_watcher(target.name):
        return _refuse(R_SELF)
    if target.map_id in ARENA_MAPS:
        return _refuse(R_ARENA)
    if watcher.group_leader and not attach:
        return _refuse(R_GROUPED)
    return None


def _attach(
    watcher: Spot, target: Spot, attached: View | None, view_held: bool, now: float
) -> Decision:
    """One `watch` line, or none when the view is already on the target here.

    A target that changed map since the last attach is attached again: the
    module released the view when it left (OverseerWatchScript). A target on
    another map, while the camera may still hold a view on somebody else,
    gets that view released first, so the stream never shows the old target
    under a card that names the new one. `decide` moves the body after."""
    if watcher.place != target.place:
        return Decision(
            RELEASE, (UNWATCH_COMMAND,), REFUSALS[R_OTHER_MAP], code=R_OTHER_MAP
        )
    if (
        attached is not None
        and (attached.name, attached.place) == (target.name, target.place)
        and now - attached.at < REATTACH_SECONDS
    ):
        return Decision(ATTACHED, reason=f"the view is on {target.name}")
    return Decision(
        ATTACH, (f"{WATCH_VERB} {target.name}",), f"pointing the view at {target.name}"
    )


def _place_for_attach(
    watcher: Spot, target: Spot, moves, now: float, new_target: bool
) -> Decision:
    """Attach mode with the target on another map or instance: the body goes
    there by the old route (same unbind before an instance), with no move
    budget, no follow range and no appear gap, and the next tick on the same
    place writes the `watch` line."""
    if watcher.group_leader:
        return _refuse(R_GROUPED)
    if target.map_id in INSTANCE_MAPS and target.instance_id == 0:
        return _refuse(R_UNRESOLVED)
    return _route(watcher, target)


def _held(moves, now, new_target) -> Decision | None:
    """The rate limit: a gap between moves, and a budget over a window."""
    last = max(moves, default=None)
    if not new_target and last is not None and now - last < MIN_APPEAR_GAP:
        return Decision(HOLD, reason=REFUSALS[R_RATE], code=R_RATE)
    if not _budget_left(moves, now):
        wait = budget_refill_in(moves, now)
        return Decision(
            HOLD,
            reason=f"{REFUSALS[R_RATE]} (budget spent, refills in {wait} seconds)",
            code=R_RATE,
        )
    return None


def _route(watcher: Spot, target: Spot) -> Decision:
    """The command line that puts the Watcher beside the target."""
    hint = f"/follow {target.name}"
    appear = f".appear {target.name}"

    def move(cmds, why):
        return Decision(APPEAR, cmds, why, client_hint=hint)

    if not _is_instance(target):
        return move((appear,), f"to {target.name}")
    if watcher.map_id == target.map_id and watcher.instance_id != target.instance_id:
        why = (
            f"leaving this instance of map {watcher.map_id} first, because "
            "a teleport within a map stays in the instance the GM is in"
        )
        return Decision(HOP, (HOP_COMMAND,), why, client_hint=hint)
    if watcher.place == target.place:
        return move((appear,), f"{target.name} moved away")
    if target.map_id in BATTLEGROUND_MAPS:
        # Battlegrounds take no instance bind, so there is nothing to drop.
        return move((appear,), f"into {target.name}'s battleground")
    return move(
        (UNBIND_COMMAND, appear),
        f"into {target.name}'s instance (stale binds dropped first)",
    )


def decide(
    watcher: Spot | None,
    target: Spot | None,
    *,
    now: float,
    moves: Sequence[float] = (),
    booted_at: float | None = None,
    new_target: bool = False,
    attach: bool = False,
    attached: View | None = None,
    view_held: bool = False,
) -> Decision:
    """What to do this tick. The only function that turns a world into commands.

    `moves` are the times of the Watcher's past `.appear`/hop commands, the
    rate limiter's whole memory. `booted_at` is when the observer lines were
    last queued (None means they have not been since the last login).
    `attach` (ATTACH_MODE) points the view instead of moving the body, with no
    move budget, once the Watcher shares the target's map and instance; until
    then the body moves there as before. `attached` is the last attach the
    module took, and `view_held` says a `watch` went out since the last
    `unwatch`.
    """
    refusal = _refusal_for(watcher, target, attach=attach)
    if refusal is not None:
        return refusal
    if booted_at is None:
        return Decision(
            BOOT, BOOT_COMMANDS, "putting the Watcher into its observer state"
        )
    if now - booted_at < BOOT_SETTLE:
        return Decision(HOLD, reason=REFUSALS[R_SETTLING], code=R_SETTLING)
    if attach:
        if watcher.place != target.place and not view_held:
            return _place_for_attach(watcher, target, moves, now, new_target)
        return _attach(watcher, target, attached, view_held, now)
    if target.map_id in INSTANCE_MAPS and target.instance_id == 0:
        return _refuse(R_UNRESOLVED)
    if watcher.place == target.place and watcher.distance(target) <= FOLLOW_RANGE:
        return Decision(
            FOLLOW,
            reason=f"within {FOLLOW_RANGE:g} yards of {target.name}",
            client_hint=f"/follow {target.name}",
        )
    return _held(moves, now, new_target) or _route(watcher, target)


# How often the loop looks at an idle Watcher, and why it looks at all. The core
# refuses to reset an instance copy while any player (a GM too) stands in it, and
# keeps an empty copy loaded for as long as someone does, so an observer left in
# a dungeon after its order ends blocks the group's next reset.
REST_CHECK_SECONDS = 30.0


def retreat(
    watcher: Spot | None,
    *,
    now: float,
    moves: Sequence[float] = (),
    unbound: bool = False,
    attach: bool = False,
    view_held: bool = False,
) -> Decision:
    """What an idle Watcher does once its order has ended.

    A view still attached is released first, with one `unwatch` line.
    Inside an instance: hop out (`.instance unbind all` skips the map the GM
    stands in, so the hop comes first). Outside: drop its instance binds, once.
    Then nothing, until a new order. A grouped Watcher is still moved out: the
    hop is the way a stray group stops mattering, so it is not refused here.
    A Watcher that logged out lost its view with its session.
    """
    if watcher is None:
        return Decision(
            HOLD, reason=REFUSALS[R_WATCHER_OFFLINE], code=R_WATCHER_OFFLINE
        )
    if attach and view_held:
        return Decision(
            RELEASE, (UNWATCH_COMMAND,), "the order ended: releasing the view"
        )
    if _is_instance(watcher):
        last = max(moves, default=None)
        if last is not None and now - last < MIN_APPEAR_GAP:
            return Decision(HOLD, reason=REFUSALS[R_RATE], code=R_RATE)
        return Decision(
            RETREAT, (HOP_COMMAND,), "the order ended: leaving the instance"
        )
    if not unbound:
        return Decision(
            RETREAT, (UNBIND_COMMAND,), "the order ended: dropping instance binds"
        )
    return Decision(HOLD, reason=REFUSALS[R_AT_REST], code=R_AT_REST)


# After a move line is refused the director waits this long before sending it
# again, so a refusal that will not change is not sent every fifteen seconds.
FAIL_BACKOFF = 60.0


def failure_in(rows: Iterable[Mapping]) -> str:
    """The reason a queued line was refused, from its overseer_command rows.

    `error` is the module's answer to a line it did not run; `detail` says why.
    Pending, claimed, applied and verifying rows are not failures."""
    for r in rows:
        if str(r.get("status") or "") == "error":
            return str(r.get("detail") or "").strip() or "the world refused the line"
    return ""


def commands_ok(commands: Iterable[str]) -> bool:
    return all(observer_allows(c) for c in commands)


# --------------------------------------------------------------------- storage --

# Run by the bridge alone (bridge._ensure_watch_store, #740); the site reads
# and writes the row but never creates the table.
CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS overseer_watch ("
    " id TINYINT UNSIGNED NOT NULL,"
    " spec VARCHAR(48) NOT NULL,"
    " set_by VARCHAR(48) NOT NULL,"
    " set_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,"
    " expires_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,"
    " target VARCHAR(12) NOT NULL DEFAULT '',"
    " note VARCHAR(255) NOT NULL DEFAULT '',"
    " PRIMARY KEY (id)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"
)

# One row, id 1. The order and its renewal; the loop writes target and note.
SET_SQL = (
    "INSERT INTO overseer_watch (id, spec, set_by, set_at, expires_at, target, note) "
    "VALUES (1, %s, %s, NOW(), NOW() + INTERVAL %s SECOND, '', 'ordered') "
    "ON DUPLICATE KEY UPDATE spec = VALUES(spec), set_by = VALUES(set_by), "
    "set_at = VALUES(set_at), expires_at = VALUES(expires_at), target = '', note = 'ordered'"
)
CLEAR_SQL = "UPDATE overseer_watch SET expires_at = NOW(), target = '', note = 'stopped' WHERE id = 1"
READ_SQL = (
    "SELECT spec, set_by, target, note, "
    "GREATEST(0, UNIX_TIMESTAMP(expires_at) - UNIX_TIMESTAMP()) AS ttl "
    "FROM overseer_watch WHERE id = 1"
)
NOTE_SQL = "UPDATE overseer_watch SET target = %s, note = %s WHERE id = 1 AND spec = %s"

# The module's confirmed row, keyed by the camera. A missing table is not an
# error to the site: it means the worldserver does not publish watch state yet,
# so the site says no viewpoint is confirmed (see WATCH_STATE_TABLE above).
WATCH_STATE_SQL = (
    "SELECT watcher, target, target_guild, zone, subzone, map_id, instance_id, "
    "attached, attached_since, last_replace_reason, refusal_reason "
    "FROM " + WATCH_STATE_TABLE + " WHERE watcher = %s"
)


def mandate_active(row: Mapping | None) -> bool:
    return bool(row) and int(row.get("ttl") or 0) > 0


@dataclass
class Memory:
    """What the loop remembers between ticks (in memory: a restart re-boots)."""

    target: str = ""
    target_since: float | None = None
    spec: str = ""
    moves: list[float] = field(default_factory=list)
    booted_at: float | None = None
    was_present: bool = False
    at_rest: bool = False  # the order ended and the retreat is done
    unbound: bool = False  # the binds were dropped since the order ended
    rest_at: float = 0.0  # when an idle Watcher was last looked at
    sent_ids: list[int] = field(default_factory=list)  # move rows not yet answered
    sent_at: float = 0.0  # when those rows were queued
    sent_action: str = ""
    failure: str = ""  # the last refusal, shown until a move goes through
    fail_until: float = 0.0
    refused_targets: dict[str, float] = field(default_factory=dict)
    attached: View | None = None  # the last `watch` sent and not refused
    view_held: bool = False  # a `watch` went out since the last `unwatch`

    def on_results(self, rows: Sequence[Mapping], now: float) -> str:
        """Read back what became of the lines last sent.

        A refused line did not move the Watcher, so its move is returned to the
        budget (counting it spent the whole budget in three minutes on lines
        that never ran) and the director backs off. Unanswered rows are looked
        at again next tick; answered ones are forgotten."""
        if not self.sent_ids:
            return ""
        failure = failure_in(rows)
        if failure:
            if self.target and self.sent_action == ATTACH:
                self.refused_targets[self.target] = now + FAIL_BACKOFF
            self.moves = [t for t in self.moves if t != self.sent_at]
            self.sent_ids = []
            self.attached = None
            self.failure = failure
            self.fail_until = now + FAIL_BACKOFF
            return failure
        answered = {
            int(r["id"])
            for r in rows
            if str(r.get("status") or "") not in ("pending", "claimed")
        }
        self.sent_ids = [i for i in self.sent_ids if i not in answered]
        if answered:
            # A row answered without an error means the world is taking the
            # lines again, so an older refusal no longer holds the director.
            self.failure = ""
            self.fail_until = 0.0
        return ""

    def backing_off(self, now: float) -> bool:
        return now < self.fail_until

    def on_presence(self, present: bool) -> None:
        """A fresh login needs the observer lines again: the state is not
        guaranteed to survive a relog, and the lines are idempotent. A view
        ends with the session that held it."""
        if present and not self.was_present:
            self.booted_at = None
        if not present:
            self.attached, self.view_held = None, False
        self.was_present = present

    def on_decision(
        self, decision: "Decision", target: "Spot | None", now: float
    ) -> None:
        """Remember what a decision's lines did, once they are queued.

        A view the director did not just confirm is not assumed held: the
        module releases it whenever the target leaves the map. An attach spends
        no move budget, because the body does not move."""
        if decision.action not in (ATTACH, ATTACHED):
            self.attached = None
        if not decision.commands:
            return
        if decision.action == BOOT:
            self.booted_at = now
        elif decision.action == ATTACH and target is not None:
            self.attached = View(target.name, target.place, now)
            self.view_held = True
        elif decision.action == RELEASE:
            self.view_held = False
        else:
            self.record_move(now)

    def on_order(self, spec: str) -> bool:
        """True when the order changed, which resets the target."""
        changed = spec != self.spec
        if changed:
            self.spec, self.target = spec, ""
            self.target_since = None
            self.refused_targets.clear()
            self.sent_ids = []
            self.sent_action = ""
            self.failure = ""
            self.fail_until = 0.0
        return changed

    def order_active(self) -> None:
        """A live order re-arms the retreat for when it ends."""
        self.at_rest = False
        self.unbound = False
        self.rest_at = 0.0

    def rest_due(self, now: float) -> bool:
        """Is an idle Watcher worth reading the world for yet?"""
        return not self.at_rest and now - self.rest_at >= REST_CHECK_SECONDS

    def rest_checked(self, now: float) -> None:
        self.rest_at = now

    def record_move(self, now: float) -> None:
        self.moves = [t for t in self.moves if now - t < APPEAR_BUDGET[1]] + [now]
