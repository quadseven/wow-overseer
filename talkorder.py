"""Natural-language run orders on the Overseer site (#4623).

A constrained sentence from the Now page's talk box — for example
"run UBRS with Grug's family" or
"run UBRS with Grug's family and Krag, Morn, Tusk, Vex, Zul now" —
is parsed deterministically, checked against live realm pre-flight facts,
and turned into a single structured order through the existing campaign
queue seam (`overseer_dungeon_queue` via `campaignqueue` + `decree`).

Nothing here opens a database connection or performs progression shortcuts.
Every refusal carries a plain-language reason and writes nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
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
SOURCE_PREFIX = "web:talk"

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
    "WHERE family = %s AND keyword = %s AND state IN ('accepted', 'grouping', 'traveling', 'inside') "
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

_TRAVEL_PHASES = frozenset(
    {"RESET", "REPAIRING", "GATHERING", "BARRIER", "ASSEMBLE", "STAGE", "TRAVEL"}
)
_INSIDE_PHASES = frozenset(
    {"ENTER", "STAGED_INSIDE", "CLEARING", "CLEAR", "HOLD", "EXIT", "RECOVERING"}
)
_GROUP_PHASES = frozenset({"FORM"})
_FAILURE_OUTCOMES = frozenset(
    {
        "wipe",
        "split_failed",
        "staging_failed",
        "reset_failed",
        "evacuated",
        "abandoned",
        "stalled",
        "failed",
        "timeout",
    }
)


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
    source: str = SOURCE_PREFIX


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

    keyword = campaignqueue.keyword_for(dungeon_raw)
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

    char_by_lower = {str(k).lower(): str(k) for k in (characters or {})}
    pres_by_lower = {str(k).lower(): v for k, v in (presence or {}).items()}

    missing: list[str] = []
    canonical_family: list[str] = []
    canonical_extras: list[str] = []

    for name in parsed.family_members:
        found = char_by_lower.get(name.lower())
        if not found:
            missing.append(name)
        else:
            canonical_family.append(found)

    for name in parsed.extra_members:
        found = char_by_lower.get(name.lower())
        if not found:
            missing.append(name)
        else:
            canonical_extras.append(found)

    if missing:
        noun = "member" if len(missing) == 1 else "members"
        return PreflightResult(
            ok=False,
            refusal="Unknown %s: %s (not found on this realm)."
            % (noun, ", ".join(missing)),
        )

    party = tuple(canonical_family + canonical_extras)

    offline: list[str] = []
    dead: list[str] = []
    for name in party:
        reading = pres_by_lower.get(name.lower()) or {}
        if not reading.get("online"):
            offline.append(name)
            continue
        life = str(reading.get("life") or "").lower()
        if life in ("dead", "ghost"):
            dead.append("%s (%s)" % (name, life))

    if offline:
        noun = "member" if len(offline) == 1 else "members"
        return PreflightResult(
            ok=False,
            refusal="Offline %s: %s (every named member must be online)."
            % (noun, ", ".join(offline)),
        )

    if dead:
        noun = "member" if len(dead) == 1 else "members"
        return PreflightResult(
            ok=False,
            refusal="Dead or unrecovered %s: %s (must recover before ordering a run)."
            % (noun, ", ".join(dead)),
        )

    active = (active_runs or {}).get(parsed.family)
    if active:
        where = active.get("dungeon") or active.get("keyword") or "another dungeon"
        return PreflightResult(
            ok=False,
            refusal="%s's family is already inside a run (%s)."
            % (parsed.family, where),
        )

    return PreflightResult(
        ok=True,
        party=party,
        extra_members=tuple(canonical_extras),
    )


def _extract_phase(detail: str) -> str:
    head = str(detail or "").split(" (", 1)[0]
    if " -> " in head:
        return head.split(" -> ", 1)[1].strip().upper()
    return head.strip().upper()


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


def derive_state(
    order_row: dict,
    *,
    queue_row: dict | None,
    run_row: dict | None,
    events: list[dict],
) -> dict:
    """Derive the live state and run-record fields for one ordered run."""
    party = _parse_json_list(order_row.get("party_json"))
    extras = _parse_json_list(order_row.get("extra_json"))
    dungeon = str(
        order_row.get("dungeon") or dungeon_label(str(order_row.get("keyword") or ""))
    )
    run_id = (
        int(run_row["id"])
        if run_row and run_row.get("id") is not None
        else order_row.get("run_id")
    )

    state = "accepted"
    detail = "Order accepted and queued for %s." % dungeon
    outcome = str(order_row.get("outcome") or "")
    failure_point = str(order_row.get("failure_point") or "")

    # 1. Terminal states from run_row (strongest truth)
    run_outcome = str((run_row or {}).get("outcome") or "").strip().lower()
    run_reason = str((run_row or {}).get("ended_reason") or "").strip()
    run_state = str((run_row or {}).get("state") or "").strip().lower()

    if run_outcome == "complete" or run_state == "complete":
        state = "finished"
        outcome = "complete"
        failure_point = ""
        detail = run_reason or "Cleared %s." % dungeon
    elif run_outcome in _FAILURE_OUTCOMES or (
        run_outcome and run_outcome not in ("complete", "active", "running")
    ):
        state = "failed"
        outcome = run_outcome
        failure_point = run_reason or runtimeline.OUTCOMES.get(run_outcome, run_outcome)
        detail = "Failed (%s): %s" % (run_outcome, failure_point)
    else:
        # 2. Check events for ended / stall / phase transitions
        last_phase = ""
        ended_event = None
        stall_event = None
        for ev in events or ():
            kind = str(ev.get("kind") or "").lower()
            ev_detail = str(ev.get("detail") or "").strip()
            if kind == "phase":
                last_phase = _extract_phase(ev_detail)
            elif kind == "ended":
                ended_event = ev_detail
            elif kind in ("stalled", "released"):
                stall_event = (kind, ev_detail)

        if ended_event:
            ev_outcome, _, ev_reason = ended_event.partition(":")
            ev_outcome = ev_outcome.strip().lower()
            ev_reason = ev_reason.strip()
            if ev_outcome == "complete":
                state = "finished"
                outcome = "complete"
                detail = ev_reason or "Cleared %s." % dungeon
            else:
                state = "failed"
                outcome = ev_outcome or "failed"
                failure_point = ev_reason or runtimeline.OUTCOMES.get(
                    ev_outcome, ev_outcome
                )
                detail = "Failed (%s): %s" % (outcome, failure_point)
        elif stall_event:
            kind, ev_detail = stall_event
            state = "failed"
            outcome = kind
            failure_point = ev_detail or ("%s during %s" % (kind, last_phase or "run"))
            detail = "Failed (%s): %s" % (kind, failure_point)
        elif run_row and not run_row.get("ended_at"):
            state = "inside"
            phase_words = runtimeline.PHASES.get(last_phase, "inside %s" % dungeon)
            detail = "Inside %s (%s)." % (dungeon, phase_words)
        elif last_phase in _INSIDE_PHASES:
            state = "inside"
            detail = "Inside %s (%s)." % (
                dungeon,
                runtimeline.PHASES.get(last_phase, last_phase.lower()),
            )
        elif last_phase in _TRAVEL_PHASES:
            state = "traveling"
            detail = "Traveling to %s (%s)." % (
                dungeon,
                runtimeline.PHASES.get(last_phase, last_phase.lower()),
            )
        elif last_phase in _GROUP_PHASES or (
            queue_row and str(queue_row.get("status") or "").lower() == "active"
        ):
            state = "grouping"
            detail = "Grouping party for %s." % dungeon
        elif queue_row and str(queue_row.get("status") or "").lower() == "done":
            state = "finished"
            outcome = outcome or "complete"
            detail = "Finished %s." % dungeon
        elif queue_row and str(queue_row.get("status") or "").lower() == "cancelled":
            state = "failed"
            outcome = "cancelled"
            failure_point = "order cancelled before entry"
            detail = "Failed (cancelled): %s." % failure_point

    return {
        "id": int(order_row["id"]) if order_row.get("id") is not None else 0,
        "family": str(order_row.get("family") or ""),
        "keyword": str(order_row.get("keyword") or ""),
        "dungeon": dungeon,
        "party": party,
        "extra_members": extras,
        "text": str(order_row.get("order_text") or ""),
        "state": state,
        "detail": detail,
        "outcome": outcome,
        "failure_point": failure_point,
        "run_id": run_id,
        "created_at": _format_ts(order_row.get("created_at")),
        "updated_at": _format_ts(order_row.get("updated_at")),
    }
