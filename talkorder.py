"""Natural-language run orders on the Overseer site (#4623).

A constrained sentence typed on the operator page, for example
"run UBRS with Grug's family" or
"run UBRS with Grug's family and Krag, Morn, Tusk, Vex, Zul now",
is parsed deterministically, checked against live realm pre-flight facts,
and turned into a single structured order through the existing campaign
queue seam (`overseer_dungeon_queue` via `campaignqueue` + `decree`).

Nothing here opens a database connection or performs progression shortcuts.
Every refusal carries a plain-language reason and writes nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import re

import campaignqueue
import council
import jobs
import raidrun
import runtimeline
import spirerun

MAX_ORDER_CHARS = 300
MAX_EXTRA_MEMBERS = 5
DEFAULT_FIVE_MAN_SEATS = 5
TABLE = "overseer_ordered_run"

# The answer's words for an order whose record could not be written.
UNRECORDED = (
    "This run is not recorded: its record could not be written, so its progress "
    "and its end will not be shown."
)
STATES = ("accepted", "grouping", "traveling", "inside", "finished", "failed")

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS overseer_ordered_run ("
    "id INT AUTO_INCREMENT PRIMARY KEY, "
    "family VARCHAR(32) NOT NULL, "
    "keyword VARCHAR(64) NOT NULL, "
    "dungeon VARCHAR(128) NOT NULL, "
    "party_json TEXT NOT NULL, "
    "extra_json TEXT NOT NULL, "
    "order_text VARCHAR(320) NOT NULL, "
    "state VARCHAR(32) NOT NULL DEFAULT 'accepted', "
    "outcome VARCHAR(64) NOT NULL DEFAULT '', "
    "failure_point VARCHAR(255) NOT NULL DEFAULT '', "
    "run_id INT NULL, "
    "source VARCHAR(64) NOT NULL DEFAULT 'web:talk', "
    "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP "
    "ON UPDATE CURRENT_TIMESTAMP, "
    "ended_at DATETIME NULL, "
    "INDEX idx_ordered_run_family (family, id), "
    "INDEX idx_ordered_run_created (created_at, id)"
    ") CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
)

INSERT_SQL = (
    "INSERT INTO overseer_ordered_run "
    "(family, keyword, dungeon, party_json, extra_json, order_text, state, source) "
    "VALUES (%s, %s, %s, %s, %s, %s, 'accepted', %s)"
)

RECENT_SQL = (
    "SELECT id, family, keyword, dungeon, party_json, extra_json, order_text, "
    "state, outcome, failure_point, run_id, source, created_at, updated_at, ended_at "
    "FROM overseer_ordered_run "
    "ORDER BY id DESC LIMIT %s"
)

ACTIVE_EXTRAS_SQL = (
    "SELECT extra_json FROM overseer_ordered_run "
    "WHERE family = %s AND keyword = %s AND ended_at IS NULL "
    "ORDER BY id DESC LIMIT 1"
)

UPDATE_STATE_SQL = (
    "UPDATE overseer_ordered_run "
    "SET state = %s, outcome = %s, failure_point = %s, run_id = %s, "
    "ended_at = COALESCE(ended_at, %s) "
    "WHERE id = %s"
)

EVIDENCE_SQL = (
    "SELECT id, family, keyword, dungeon, party_json, extra_json, order_text, "
    "state, outcome, failure_point, run_id, created_at, ended_at "
    "FROM overseer_ordered_run "
    "WHERE created_at >= %s "
    "ORDER BY created_at DESC, id DESC LIMIT %s"
)

_LEAD_VERBS = re.compile(
    r"^(?:please\s+)?(?:go\s+)?(?:run|do|clear|start|send|order|queue|take)\b\s*",
    re.IGNORECASE,
)
_TRAIL_WORDS = re.compile(
    r"(?:[\s,!?.]+(?:right\s+now|now|immediately|please|asap))+$",
    re.IGNORECASE,
)
_WITH_SPLIT = re.compile(r"\b(?:with|using|for)\b", re.IGNORECASE)
_FAMILY_SUFFIX = re.compile(r"(?:'s|\u2019s)?\s+family\b", re.IGNORECASE)
_EXTRAS_LEAD = re.compile(
    r"^(?:and\s+|plus\s+|\+\s*)?(?:these\s+)?(?:\d+\s+)?(?:(?:other|others|extra|extras|more)\b\s*)?[:\-]?\s*",
    re.IGNORECASE,
)
_UNNAMED_OTHERS = re.compile(
    r"^(?:and\s+|plus\s+|\+\s*)?(?:these\s+)?(?:\d+\s+)?(?:other|others|extra|extras|more)(?:\s+members|\s+players|\s+bots)?$",
    re.IGNORECASE,
)
_NAME_TOKEN = re.compile(r"^[A-Za-z][A-Za-z0-9'\-]{0,31}$")

# The module's own phase words: a five-man run's (DungeonRunPhaseName) and a
# raid's (RaidRunPhaseName).
_TRAVEL_PHASES = frozenset(
    {
        "RESET",
        "REPAIRING",
        "GATHERING",
        "BARRIER",
        "ASSEMBLE",
        "RESTAGE",
        "STAGE",
        "TRAVEL",
    }
)
_INSIDE_PHASES = frozenset(
    {
        "ENTER",
        "STAGED_INSIDE",
        "CLEARING",
        "CLEAR",
        "HOLD",
        "EXIT",
        "RECOVERING",
        "RECOVER",
    }
)
_GROUP_PHASES = frozenset({"FORM"})
_PHASE_ROW = re.compile(
    r"(?:(?P<before>[A-Z_]+) -> )?(?P<phase>[A-Z_]+)(?:: (?P<why>.+))?", re.DOTALL
)
# The width of `failure_point`; the module's own details run to 500.
FAILURE_POINT_CHARS = 255


@dataclass(frozen=True)
class ParsedOrder:
    """Result of parsing one natural-language run order."""

    text: str
    keyword: str = ""
    dungeon_label: str = ""
    family: str = ""
    family_members: tuple[str, ...] = ()
    extra_members: tuple[str, ...] = ()
    seat_cap: int = 0
    refusal: str = ""

    @property
    def party(self) -> tuple[str, ...]:
        return self.family_members + self.extra_members

    @property
    def ok(self) -> bool:
        return not self.refusal


@dataclass(frozen=True)
class PreflightResult:
    """Result of live realm pre-flight checks for a parsed order."""

    ok: bool
    refusal: str = ""
    party: tuple[str, ...] = ()
    extra_members: tuple[str, ...] = ()


@dataclass(frozen=True)
class TalkOrder:
    """Validated talk-order payload attached to a decree.Order."""

    family: str
    keyword: str
    dungeon: str
    party: tuple[str, ...]
    extra_members: tuple[str, ...]
    text: str
    source: str = campaignqueue.TALK_SOURCE
    # The database's error number when the record could not be written; the
    # adapter adds it, and the answer to the order then says so (#4623).
    unrecorded: list = field(default_factory=list, compare=False, repr=False)


def seat_cap(keyword: str) -> int:
    """Maximum seats allowed for `keyword`."""
    if keyword == raidrun.UPPER_SPIRE:
        return spirerun.SEATS
    if keyword == raidrun.MOLTEN_CORE:
        return raidrun.QUORUM_SEATS
    return DEFAULT_FIVE_MAN_SEATS


def dungeon_label(keyword: str) -> str:
    """Human-readable dungeon/raid name for `keyword`."""
    if raidrun.is_raid(keyword):
        return raidrun.place(keyword)
    if keyword in jobs.PORTAL_KEYWORDS:
        return council.keyword_place(keyword)
    return keyword


def _clean_sentence(text: str) -> str:
    cleaned = " ".join(str(text or "").strip().split())
    cleaned = cleaned.replace("\u2019", "'")
    return cleaned


def _split_extras(raw: str) -> tuple[tuple[str, ...], str]:
    """Extract extra member names from the tail after the family clause."""
    tail = raw.strip().lstrip(",;+").strip()
    if not tail:
        return (), ""
    if _UNNAMED_OTHERS.match(tail):
        return (
            (),
            "Name the extra members explicitly (for example: "
            "run UBRS with Grug's family and Krag, Morn, Tusk, Vex, Zul now).",
        )
    stripped = _EXTRAS_LEAD.sub("", tail).strip()
    if not stripped:
        return (
            (),
            "Name the extra members explicitly (for example: "
            "run UBRS with Grug's family and Krag, Morn, Tusk, Vex, Zul now).",
        )
    # Split on commas, semicolons, plus signs, and "and"
    parts = re.split(r"\s*(?:,|;|\+|\band\b)\s*", stripped, flags=re.IGNORECASE)
    names: list[str] = []
    seen: set[str] = set()
    for part in parts:
        token = part.strip(" .!?")
        if not token:
            continue
        if not _NAME_TOKEN.match(token):
            return (
                (),
                "Could not read extra member %r. Separate member names with commas or 'and'."
                % token,
            )
        low = token.lower()
        if low not in seen:
            seen.add(low)
            names.append(token)
    if not names:
        return (
            (),
            "Name the extra members explicitly after the family.",
        )
    return tuple(names), ""


def _resolve_family(
    clause: str, families: dict[str, tuple[str, ...] | list[str]]
) -> tuple[str, str, str]:
    """Return (family_key, remainder_after_family, refusal)."""
    canon = {str(k).lower(): str(k) for k in (families or {})}
    # Look for "<word>'s family" or "<word> family" first
    match = re.match(
        r"^([A-Za-z][A-Za-z0-9\-]*)(?:'s)?\s+family\b(.*)$",
        clause,
        re.IGNORECASE,
    )
    if match:
        cand = match.group(1)
        rest = match.group(2).strip()
        fam = canon.get(cand.lower())
        if not fam:
            known = ", ".join(sorted(families))
            return (
                "",
                "",
                "Unknown family %r. Known families: %s." % (cand, known or "none"),
            )
        return fam, rest, ""

    # Fallback: clause starts with a known family name directly ("with Grug and Alice, Bob")
    head_match = re.match(r"^([A-Za-z][A-Za-z0-9'\-]*)\b(.*)$", clause)
    if head_match:
        cand = head_match.group(1)
        rest = head_match.group(2).strip()
        fam = canon.get(cand.lower())
        if fam:
            return fam, rest, ""
        known = ", ".join(sorted(families))
        return (
            "",
            "",
            "Unknown family %r. Known families: %s." % (cand, known or "none"),
        )
    known = ", ".join(sorted(families))
    return "", "", "Name a family after 'with'. Known families: %s." % (known or "none")


def parse(text: str, families: dict[str, tuple[str, ...] | list[str]]) -> ParsedOrder:
    """Parse a natural-language run order into a structured ParsedOrder."""
    cleaned = _clean_sentence(text)
    if not cleaned:
        return ParsedOrder(
            text="",
            refusal="Enter a run order, for example: run UBRS with Grug's family.",
        )
    if len(cleaned) > MAX_ORDER_CHARS:
        return ParsedOrder(
            text=cleaned,
            refusal="Order is %d characters; the maximum is %d."
            % (len(cleaned), MAX_ORDER_CHARS),
        )

    body = _TRAIL_WORDS.sub("", cleaned).strip(" .!?")
    body = _LEAD_VERBS.sub("", body).strip()

    parts = _WITH_SPLIT.split(body, maxsplit=1)
    if len(parts) != 2:
        return ParsedOrder(
            text=cleaned,
            refusal="Specify both a dungeon and a family, for example: "
            "run UBRS with Grug's family.",
        )
    dungeon_raw = parts[0].strip(" .!?,")
    who_raw = parts[1].strip(" .!?,")
    if not dungeon_raw:
        return ParsedOrder(
            text=cleaned,
            refusal="Name a dungeon before 'with', for example: run UBRS with Grug's family.",
        )

    words, first_kill = raidrun.strip_first_kill(dungeon_raw.lower().split())
    keyword = campaignqueue.keyword_for(" ".join(words))
    if first_kill and keyword != raidrun.MOLTEN_CORE:
        return ParsedOrder(
            text=cleaned, refusal="A first kill is an order for Molten Core only."
        )
    if not keyword:
        return ParsedOrder(
            text=cleaned,
            refusal="Unknown dungeon %r. Name a known dungeon or raid such as UBRS or Deadmines."
            % dungeon_raw,
        )

    family, tail, fam_refusal = _resolve_family(who_raw, families)
    if fam_refusal:
        return ParsedOrder(text=cleaned, keyword=keyword, refusal=fam_refusal)

    family_members = tuple(str(n) for n in families.get(family) or ())
    extras, extras_refusal = _split_extras(tail)
    if extras_refusal:
        return ParsedOrder(
            text=cleaned,
            keyword=keyword,
            family=family,
            family_members=family_members,
            refusal=extras_refusal,
        )

    # Drop any extra name that already belongs to the chosen family.
    family_lower = {n.lower() for n in family_members}
    dedup_extras = tuple(n for n in extras if n.lower() not in family_lower)

    cap = seat_cap(keyword)
    label = dungeon_label(keyword)

    if len(dedup_extras) > MAX_EXTRA_MEMBERS:
        return ParsedOrder(
            text=cleaned,
            keyword=keyword,
            dungeon_label=label,
            family=family,
            family_members=family_members,
            extra_members=dedup_extras,
            seat_cap=cap,
            refusal="Too many extra members (%d named); at most %d extra members "
            "(%d seats max for %s)."
            % (len(dedup_extras), MAX_EXTRA_MEMBERS, cap, label),
        )

    total = len(family_members) + len(dedup_extras)
    if total > cap:
        return ParsedOrder(
            text=cleaned,
            keyword=keyword,
            dungeon_label=label,
            family=family,
            family_members=family_members,
            extra_members=dedup_extras,
            seat_cap=cap,
            refusal="Too many seats requested (%d); %s admits at most %d seats."
            % (total, label, cap),
        )

    return ParsedOrder(
        text=cleaned,
        keyword=keyword,
        dungeon_label=label,
        family=family,
        family_members=family_members,
        extra_members=dedup_extras,
        seat_cap=cap,
    )


def _found(names, characters: dict) -> tuple[list[str], list[str]]:
    """(the realm's own spelling of each of `names` it has, the ones it lacks)."""
    known = {str(k).lower(): str(k) for k in characters or {}}
    return (
        [known[n.lower()] for n in names if n.lower() in known],
        [n for n in names if n.lower() not in known],
    )


def _unready(party, presence: dict) -> str:
    """Why somebody in `party` cannot set out now, or ""."""
    read = {str(k).lower(): v or {} for k, v in (presence or {}).items()}
    offline, dead = [], []
    for name in party:
        reading = read.get(name.lower()) or {}
        life = str(reading.get("life") or "").lower()
        if not reading.get("online"):
            offline.append(name)
        elif life in ("dead", "ghost"):
            dead.append("%s (%s)" % (name, life))
    if offline:
        return "Offline %s: %s (every named member must be online)." % (
            _noun(offline),
            ", ".join(offline),
        )
    if dead:
        return "Dead or unrecovered %s: %s (must recover before ordering a run)." % (
            _noun(dead),
            ", ".join(dead),
        )
    return ""


def _unfit(keyword: str, party, characters: dict) -> str:
    """Who an Upper Spire raid would leave out (spirerun.lineup), or ""."""
    if keyword != raidrun.UPPER_SPIRE:
        return ""
    rows = [characters.get(name) or {} for name in party]
    knights = [
        str(r.get("name"))
        for r in rows
        if int(r.get("class_id") or 0) == spirerun.DEATH_KNIGHT
    ]
    if knights:
        return "A Death Knight never sits in this raid: %s." % ", ".join(knights)
    young = [
        "%s (%d)" % (r.get("name"), int(r.get("level") or 0))
        for r in rows
        if int(r.get("level") or 0) < spirerun.FLOOR
    ]
    if young:
        return "Below level %d: %s." % (spirerun.FLOOR, ", ".join(young))
    return ""


def _noun(names) -> str:
    return "member" if len(names) == 1 else "members"


def preflight(
    parsed: ParsedOrder,
    *,
    characters: dict[str, dict],
    presence: dict[str, dict],
    active_runs: dict[str, dict],
) -> PreflightResult:
    """Validate live realm pre-flight conditions before writing any order."""
    if not parsed.ok:
        return PreflightResult(ok=False, refusal=parsed.refusal)
    family, no_family = _found(parsed.family_members, characters)
    extras, no_extras = _found(parsed.extra_members, characters)
    missing = no_family + no_extras
    if missing:
        return PreflightResult(
            ok=False,
            refusal="Unknown %s: %s (not found on this realm)."
            % (_noun(missing), ", ".join(missing)),
        )
    party = tuple(family + extras)
    unready = _unready(party, presence) or _unfit(parsed.keyword, party, characters)
    if unready:
        return PreflightResult(ok=False, refusal=unready)
    active = (active_runs or {}).get(parsed.family)
    if active:
        where = active.get("dungeon") or active.get("keyword") or "another dungeon"
        return PreflightResult(
            ok=False,
            refusal="%s's family is already inside a run (%s)."
            % (parsed.family, where),
        )
    return PreflightResult(ok=True, party=party, extra_members=tuple(extras))


def _parse_json_list(raw) -> list[str]:
    if isinstance(raw, (list, tuple)):
        return [str(x) for x in raw]
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [str(x) for x in parsed] if isinstance(parsed, list) else []


def _format_ts(val) -> str:
    if val is None:
        return ""
    if hasattr(val, "isoformat"):
        return val.isoformat(sep=" ", timespec="seconds")
    return str(val)


@dataclass(frozen=True)
class _Verdict:
    """Where an order stands. `ended_at` is set once it can no longer change."""

    state: str
    detail: str
    outcome: str = ""
    failure_point: str = ""
    run_id: int | None = None
    ended_at: object = None


@dataclass
class _Attempt:
    """What the timeline says of the family's newest try at the dungeon."""

    # When the family left IDLE for it, or None when that row was not read.
    began: object = None
    phase: str = ""
    # Its last wipe or missed staging, and the words of its last step: what an
    # order that closes with no clear is remembered by, in that order.
    stopped: str = ""
    last_step: str = ""
    ended: dict | None = None
    # The dungeon's clear. It stands whatever the family tries afterwards.
    cleared: dict | None = None

    @property
    def point(self) -> str:
        return self.stopped or self.last_step


def _attempt(events: list[dict]) -> _Attempt:
    """The newest attempt in `events`, which are oldest first.

    A clear is a five-man's `complete` row, written at its last boss credit,
    or a raid's `cleared` row. `stalled` and `released` rows are not ends: a
    stalled run writes `ended` when it is over, and a raid releases its corpses
    to run back and go on.
    """
    now = _Attempt()
    for event in events or ():
        kind = str(event.get("kind") or "").lower()
        detail = str(event.get("detail") or "").strip()
        if kind == "phase":
            now = _step(now, _PHASE_ROW.match(detail), event.get("created_at"))
        elif kind == "wipe":
            now.stopped = detail
        elif kind == "ended":
            now.ended = event
        elif kind in ("complete", "cleared"):
            now.cleared = now.cleared or event
    return now


def _step(now: _Attempt, row: re.Match | None, at) -> _Attempt:
    """`now` after one phase row; a row out of IDLE opens a new attempt."""
    if row is None:
        return now
    if row["before"] == "IDLE":
        now = _Attempt(began=at, cleared=now.cleared)
    if row["phase"] != "IDLE":
        now.phase = row["phase"]
        now.last_step = row["why"] or now.last_step
        if row["phase"] == "RESTAGE":
            now.stopped = now.last_step
    return now


def _ended_words(event: dict | None) -> tuple[str, str]:
    """An `ended` row's outcome and reason: "stalled: no movement"."""
    outcome, _, reason = str((event or {}).get("detail") or "").partition(":")
    return outcome.strip().lower(), reason.strip()


def _finished(dungeon: str, run_id, ended_at, detail: str = "") -> _Verdict:
    return _Verdict(
        state="finished",
        detail=detail or "Cleared %s." % dungeon,
        outcome="complete",
        run_id=run_id,
        ended_at=ended_at,
    )


def _failed(outcome: str, point: str, run_id=None, ended_at=None) -> _Verdict:
    point = (point or runtimeline.OUTCOMES.get(outcome, outcome))[:FAILURE_POINT_CHARS]
    return _Verdict(
        state="failed",
        detail="Failed (%s): %s" % (outcome, point),
        outcome=outcome,
        failure_point=point,
        run_id=run_id,
        ended_at=ended_at,
    )


def _clear(dungeon: str, run_row: dict, attempt: _Attempt) -> _Verdict | None:
    """The order's clear, or None: its run row's outcome, or what the timeline
    says when no row does. A raid writes no 'complete' row, and a family that
    never walks out together leaves a cleared run to close as 'emptied'."""
    if str(run_row.get("outcome") or "").lower() == "complete":
        return _finished(
            dungeon,
            run_row["id"],
            run_row.get("ended_at"),
            str(run_row.get("ended_reason") or ""),
        )
    event = attempt.cleared
    if event is None and _ended_words(attempt.ended)[0] == "complete":
        event = attempt.ended
    if event is None:
        return None
    return _finished(
        dungeon, event.get("run_id") or run_row.get("id"), event.get("created_at")
    )


def _failure(run_row: dict, attempt: _Attempt, closed_at) -> _Verdict | None:
    """How the newest attempt failed, or None. The order itself ends only when
    its queue entry closes: until then the family goes back in."""
    if run_row.get("ended_at"):
        outcome = str(run_row.get("outcome") or "").lower() or "failed"
        reason = str(run_row.get("ended_reason") or "").strip()
        return _failed(outcome, reason, run_row["id"], closed_at)
    if attempt.ended is None:
        return None
    outcome, reason = _ended_words(attempt.ended)
    run_id = attempt.ended.get("run_id") or None
    return _failed(outcome or "failed", reason, run_id, closed_at)


def _closed(status: str, attempt: _Attempt, closed_at) -> _Verdict | None:
    """An order whose queue entry closed with no run to judge, or None.

    'done' is no clear by itself: it says the queue let go of the entry, and
    a clear is judged first, from what the module recorded (_clear)."""
    if status == campaignqueue.DONE:
        point = attempt.point or "the order closed with no clear recorded"
        return _failed("not_cleared", point, ended_at=closed_at)
    if status == campaignqueue.CANCELLED:
        point = attempt.point or "order cancelled before entry"
        return _failed("cancelled", point, ended_at=closed_at)
    return None


def _is_retry(status: str, run_row: dict, attempt: _Attempt) -> bool:
    """Whether the newest attempt began after `run_row` ended, and has more to
    say than it: the order still stands, or this attempt has ended too."""
    if not (run_row.get("ended_at") and attempt.began):
        return False
    stands = status in (campaignqueue.QUEUED, campaignqueue.ACTIVE)
    return attempt.began > run_row["ended_at"] and (stands or attempt.ended is not None)


def _under_way(dungeon: str, status: str, run_row: dict, phase: str) -> _Verdict:
    words = runtimeline.PHASES.get(phase, phase.lower())
    if run_row or phase in _INSIDE_PHASES:
        detail = "Inside %s%s." % (dungeon, " (%s)" % words if words else "")
        return _Verdict("inside", detail, run_id=run_row.get("id"))
    if phase in _TRAVEL_PHASES:
        return _Verdict("traveling", "Traveling to %s (%s)." % (dungeon, words))
    if phase in _GROUP_PHASES or status == campaignqueue.ACTIVE:
        return _Verdict("grouping", "Grouping party for %s." % dungeon)
    return _Verdict("accepted", "Order accepted and queued for %s." % dungeon)


def _judge(
    order_row: dict,
    dungeon: str,
    queue_row: dict | None,
    run_row: dict | None,
    events: list[dict],
) -> _Verdict:
    if order_row.get("ended_at"):
        run_id, ended_at = order_row.get("run_id"), order_row["ended_at"]
        if order_row.get("state") == "finished":
            return _finished(dungeon, run_id, ended_at)
        return _failed(
            str(order_row.get("outcome") or ""),
            str(order_row.get("failure_point") or ""),
            run_id,
            ended_at,
        )
    run_row, queue_row = run_row or {}, queue_row or {}
    attempt = _attempt(events)
    status = str(queue_row.get("status") or "").lower()
    clear = _clear(dungeon, run_row, attempt)
    if clear is not None:
        return clear
    if _is_retry(status, run_row, attempt):
        run_row = {}
    if not run_row or run_row.get("ended_at"):
        closed_at = queue_row.get("finished_at")
        over = _failure(run_row, attempt, closed_at) or _closed(
            status, attempt, closed_at
        )
        if over is not None:
            return over
    return _under_way(dungeon, status, run_row, attempt.phase)


def _dungeon_of(order_row: dict) -> str:
    return str(
        order_row.get("dungeon") or dungeon_label(str(order_row.get("keyword") or ""))
    )


def derive_state(
    order_row: dict,
    *,
    queue_row: dict | None,
    run_row: dict | None,
    events: list[dict],
) -> dict:
    """Derive the live state and run-record fields for one ordered run."""
    dungeon = _dungeon_of(order_row)
    now = _judge(order_row, dungeon, queue_row, run_row, events)
    return {
        "id": int(order_row["id"]) if order_row.get("id") is not None else 0,
        "family": str(order_row.get("family") or ""),
        "keyword": str(order_row.get("keyword") or ""),
        "dungeon": dungeon,
        "party": _parse_json_list(order_row.get("party_json")),
        "extra_members": _parse_json_list(order_row.get("extra_json")),
        "text": str(order_row.get("order_text") or ""),
        "state": now.state,
        "detail": now.detail,
        "outcome": now.outcome,
        "failure_point": now.failure_point,
        "run_id": now.run_id,
        "created_at": _format_ts(order_row.get("created_at")),
        "updated_at": _format_ts(order_row.get("updated_at")),
    }


def write_back(
    order_row: dict,
    *,
    queue_row: dict | None,
    run_row: dict | None,
    events: list[dict],
) -> tuple | None:
    """UPDATE_STATE_SQL's values for one order, or None when its record is
    over or already says what the realm says."""
    if order_row.get("ended_at"):
        return None
    now = _judge(order_row, _dungeon_of(order_row), queue_row, run_row, events)
    found = (now.state, now.outcome, now.failure_point, now.run_id)
    stored = tuple(
        order_row.get(k) for k in ("state", "outcome", "failure_point", "run_id")
    )
    if found == stored and now.ended_at is None:
        return None
    return (*found, now.ended_at, order_row["id"])
