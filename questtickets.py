"""Each broken quest becomes one GitHub issue under the questers epic (#926).

WHY THIS EXISTS. The quest ledger (questledger.py) records broken quests with
a reason, and a list of hundreds is read by nobody. A daily pass files one
issue per newly broken quest, so a broken quest reaches the people and lanes
that fix it.

ONE ISSUE PER QUEST, EVER. Several questers can break one quest, and that is
one issue. The ledger's `ticket` column holds the issue number on each broken
row of the quest; a later row of a filed quest takes the same number and
files nothing. The column reads FILING while a filing is in flight, set
before the request, so a crash between the request and the write can never
file twice: that row stays at FILING and `plan` reports it for a person.
Reopening an issue is the brain's call, never this pass's.

BOUNDED. Each pass files at most MAX_PER_PASS issues and retires at most
MAX_RETIRE_PER_PASS open issues whose quests have completion evidence and
only quester-bound rows (refusals and stalls, QUESTER_BOUND, and a timed
quest's bare failures, TIMED_FAILURE_REASON). Retired
tickets keep their ledger links.

NO CREDENTIAL, NO PASS. `client_from_env` answers None until the App's Secret
is mounted and the three settings below name it, and the bridge then skips.

PURE but for `SqlStore` (a cursor) and `client_from_env` (HTTPS).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime

import questledger
import raidteams
import similar_issues

# The open quest epic. #922 closed on 2026-11-01 and its part 2 is #1575,
# which reached GitHub's 100 sub-issue limit, so part 3 is #3758. A ticket filed
# under a closed epic fails the plan check's epic row, and one filed under a full
# epic is left unlinked.
EPIC = int(os.environ.get("QUEST_TICKET_EPIC", "3758"))
REPO = os.environ.get("QUEST_TICKET_REPO", "quadseven/wow-overseer")
# The station holds a ticket with no `area:` label until a person adds one
# (#2759), so every issue filed here goes out under exactly one area. STATE
# is what any bridge-filed ticket carries; AREA is this filer's area of play
# (docs/agents/area-taxonomy.md). Another filer passes its own labels.
STATE_LABELS = ("loom:ticket", "loom:queued")
AREA = "area:questing"
LABELS = STATE_LABELS + (AREA,)
MAX_PER_PASS = 5
MAX_RETIRE_PER_PASS = 10
FILING = 0
MEMO_KIND = "quest_tickets"
MEMO_SUBJECT = "last_pass"
# Asked for at mint time, whatever the App could grant: sub-issues are part
# of the issues permission.
TOKEN_PERMISSIONS = {"issues": "write"}

HAS_COLUMN_SQL = (
    "SELECT COUNT(*) AS n FROM INFORMATION_SCHEMA.COLUMNS "
    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'overseer_quest_ledger' "
    "AND COLUMN_NAME = 'ticket'"
)
ADD_COLUMN_SQL = (
    "ALTER TABLE overseer_quest_ledger ADD COLUMN ticket INT UNSIGNED NULL AFTER reason"
)
BROKEN_SQL = (
    "SELECT quest, guid, character_name, reason, ticket FROM overseer_quest_ledger "
    "WHERE state = %s ORDER BY quest, guid"
)
COMPLETED_SQL = "SELECT DISTINCT quest FROM overseer_quest_ledger WHERE state = %s"
COMPLETION_SQL = (
    "SELECT COUNT(*) AS questers, MAX(finished) AS newest "
    "FROM overseer_quest_ledger WHERE quest = %s AND state = %s"
)
# A refusal the world gave one quester at its place and in its bags: the take or
# the hand-in was turned down ("no giver in reach", "not eligible", "the core
# will not reward it now"). Where another quester has completed the quest, such
# a row says nothing about the quest, so it files nothing by itself.
QUESTER_REFUSALS = (
    "the quest giver would not give it",
    "the turn-in NPC would not take it",
)
# The quester ledger keeps a broken reason once written. Explain this stored
# reason from the quest's world rows when it has no objective rows.
SCRIPTED_EVENT_REASON = (
    "the quest completes only by a scripted event no lone quester drives"
)
SCRIPTED_EVENT_NOTE = (
    "The world rows list no required item or creature/object objectives, "
    "so the stored reason is the only evidence of how it completes: a scripted event."
)
# questers.STALLED and questers.NO_OBJECTIVES. A stall on a quest with no
# objective rows is explained from those rows: no counter could move.
STALLED_REASON = questledger.STALLED
NO_OBJECTIVES_REASON = (
    "the world rows define no required creature, item, or object objective "
    "a quester can work"
)
NO_OBJECTIVES_NOTE = (
    "The world rows list no required item or creature/object objectives, so "
    "no objective counter could move: the quester pass now names such a quest "
    "'" + NO_OBJECTIVES_REASON + "' and drops it. No quester can finish it "
    "with the hunt, loot, use and hand-in moves questers make, and the stored "
    "rows name no other way it completes."
)
STALL_REASON = questledger.STALLED
STALL_SUMMARY = (
    "One quester's objectives did not move for 2 hours of play. That stall "
    "does not establish that the quest cannot be finished."
)
STALL_REASON_NOTE = (
    "The stored stall reason records one quester's attempt; it does not show "
    "that the quest cannot be finished."
)
# questers.STALLED_UNSOURCED. The pass writes it only when the quest is not
# chested (questers._chested): no chest use for a required item has a spawn in
# the rows it read. Where the world rows name a gameobject loot source for
# every required item, that is the one way the reason arises (#3494).
UNSOURCED_STALL_REASON = (
    STALL_REASON
    + ", no huntable source supplies what it asks for, and questers cannot buy items from vendors"
)
CHESTED_UNSOURCED_NOTE = (
    "The world rows above name a gameobject loot source for every required "
    "item. The quester pass opens a spawned chest for such an item "
    "(use-gameobject), and it stores the 'no huntable source' stall only when "
    "the chest spawns it read held none of these chests. The loot rows above "
    "are template rows: they do not show whether those chests are spawned."
)
# A STALL IS ONE QUESTER'S HOURS, NOT A FACT ABOUT THE QUEST (#1867). Every
# stall reason the quester pass writes begins with STALL_REASON (questers
# STALLED, STALLED_UNSOURCED and the blocked-route suffix), and the pass itself
# reads such a row as LEDGER_STALLED, never as the quest being broken. Where
# another quester completed the quest, a stall says no more than a refusal:
# the quest can be finished, and that quester's clock did not see it move.
# Many such stalls were judged by stall clocks since replaced (#1809, #2678).
QUESTER_BOUND = QUESTER_REFUSALS + (STALL_REASON,)
# A TIMED QUEST'S FAILURE IS ONE QUESTER'S CLOCK TOO (#2291). The ledger writes
# questledger.FAILED_REASON for a quest the log holds as failed, and the log
# fails a quest with a TimeAllowed when its time runs out (A Hunter's Boast,
# quest 257, allows 900 seconds; its failed rows came 13 and 16 minutes after
# the ledger first saw it in the log). Where another quester completed such a quest, a bare failure says
# no more than a stall. A failure the quester pass wrote with a world note
# (questers._failed_reason) is not bare, and still files.
TIMED_FAILURE_REASON = questledger.FAILED_REASON
# The stored take reason from questers._giver_failure and the module's
# QuestErrandRefusal. The module uses different reasons for an object
# starter and for a quest without a starter relation.
NO_GIVER_IN_REACH = "the quest giver would not give it: no giver of that quest in reach"
ALREADY_IN_LOG_REFUSAL = "already in the quest log"
ALREADY_IN_LOG_NOTE = (
    "The take refusal records that the quest was already in the character's "
    "quest log at the time. It is a log-state observation, not evidence that "
    "the quest's objectives cannot be completed."
)
# The stored hand-in reason when the core's CanRewardQuest refused a quest the
# quester's log held complete with its taker in reach (questers.REFUSED_TURN_IN
# and the module's QUEST_CORE_WILL_NOT_REWARD, which it marks retryable).
REWARD_REFUSAL_REASON = (
    "the turn-in NPC would not take it: the core will not reward it now"
)
REWARD_REFUSAL_NOTE = (
    "At that hand-in, the quester's log held the quest complete and the "
    "turn-in NPC was in reach, but the core's reward check refused it; the "
    "module counts that refusal as retryable. The check can turn on the "
    "quester's own state at that moment, such as whether the chosen reward "
    "fits in its bags. The stored rows do not show which part of the check "
    "refused, so the refusal is not evidence that the quest cannot be finished."
)
TICKET_SQL = (
    "SELECT ticket FROM overseer_quest_ledger "
    "WHERE quest = %s AND ticket IS NOT NULL ORDER BY ticket DESC LIMIT 1"
)
LAST_PASS_SQL = (
    "SELECT since FROM overseer_bridge_memo WHERE kind = %s AND subject = %s"  # noqa: S105 - filing pass time, not a password
)
RECORD_PASS_SQL = (
    "INSERT INTO overseer_bridge_memo (kind, subject, value, since, expires) "  # noqa: S105 - filing pass time, not a password
    "VALUES (%s, %s, '{}', %s, %s) "
    "ON DUPLICATE KEY UPDATE since = VALUES(since), expires = VALUES(expires)"
)
SET_TICKET_SQL = (
    "UPDATE overseer_quest_ledger SET ticket = %s "
    "WHERE quest = %s AND state = %s AND ticket IS NULL"
)
FILED_SQL = (
    "UPDATE overseer_quest_ledger SET ticket = %s WHERE quest = %s AND ticket = %s"
)
RELEASE_SQL = (
    "UPDATE overseer_quest_ledger SET ticket = NULL WHERE quest = %s AND ticket = %s"
)
OBJECTIVES_SQL = (
    "SELECT guid, mobcount1, mobcount2, mobcount3, mobcount4, itemcount1, "
    "itemcount2, itemcount3, itemcount4, itemcount5, itemcount6 "
    "FROM character_queststatus WHERE quest = %s"
)
OBJECTIVE_COLUMNS = (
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


def ensure_column(cur) -> None:
    """Add `ticket` to a ledger table made before it existed. MySQL has no
    ADD COLUMN IF NOT EXISTS, so the catalog is asked first."""
    cur.execute(HAS_COLUMN_SQL)
    row = cur.fetchone()
    if not (row and int(row["n"])):
        cur.execute(ADD_COLUMN_SQL)


@dataclass(frozen=True)
class Plan:
    new: tuple  # (quest, rows) to file, oldest quest id first
    copies: tuple  # (quest, ticket): rows of a filed quest with no number yet
    stuck: tuple  # quest ids left at FILING by a filing that never finished
    retire: tuple  # (quest, ticket) to check for retirement


def _quest_ticket(group, quest: int, ticket_for) -> tuple[int | None, bool]:
    """(filed_ticket, has_filing_in_flight) for a quest's rows."""
    tickets = [r["ticket"] for r in group if r.get("ticket") is not None]
    filed = next((int(t) for t in tickets if int(t) != FILING), None)
    if filed is not None:
        return filed, False
    if tickets:
        return None, True
    if ticket_for:
        num = ticket_for(quest) if callable(ticket_for) else ticket_for.get(quest)
        if num is not None:
            if int(num) == FILING:
                return None, True
            return int(num), False
    return None, False


def _quester_bound(group, timed=False) -> bool:
    """Every broken row of the quest is one quester's: a refusal to it, a
    stall of its clock (QUESTER_BOUND), or, on a timed quest, a bare failure
    in the log (TIMED_FAILURE_REASON)."""
    return all(
        reason.startswith(QUESTER_BOUND) or (timed and reason == TIMED_FAILURE_REASON)
        for reason in (str(r.get("reason") or "") for r in group)
    )


def plan(rows, ticket_for=None, completed=(), timed=()) -> Plan:
    """What a pass does with the broken rows of the ledger. A quest in
    `completed` (some quester finished it) whose broken rows are all
    quester-bound (refusals and stalls, and bare failures when the quest is
    in `timed`) qualifies for retirement if it has a ticket, and files
    nothing if it has none."""
    by_quest: dict = {}
    for row in rows or ():
        by_quest.setdefault(int(row["quest"]), []).append(row)
    new, copies, stuck, retire = [], [], [], []
    for quest, group in sorted(by_quest.items()):
        filed, has_filing = _quest_ticket(group, quest, ticket_for)
        tickets = [r["ticket"] for r in group if r.get("ticket") is not None]
        works = quest in completed and _quester_bound(group, quest in timed)
        if filed is not None:
            if len(tickets) < len(group):
                copies.append((quest, filed))
            if works:
                retire.append((quest, filed))
        elif has_filing:
            stuck.append(quest)
        elif not works:
            new.append((quest, tuple(group)))
    return Plan(tuple(new), tuple(copies), tuple(stuck), tuple(retire))


def initial_delay(
    last_pass: float | None,
    cycle: float,
    now: float,
    startup: float = 300.0,
) -> float:
    """How long the loop sleeps before its first pass.

    A fresh realm or an idle one waits min(cycle, startup) so the realm is
    up before the pass runs. When a pass ran inside cycle, a restart waits
    the rest of the cycle so a restart never starts a second pass inside a day.
    """
    if last_pass is None:
        return min(cycle, startup)
    elapsed = now - last_pass
    if elapsed < 0:
        return min(cycle, max(startup, cycle))
    if elapsed >= cycle:
        return min(cycle, startup)
    return max(min(cycle, startup), cycle - elapsed)


def url(number: int) -> str:
    return "https://github.com/%s/issues/%d" % (REPO, int(number))


def ticket_of(rows) -> dict | None:
    """The API's ticket for a quest's ledger rows: {number, url}, or None."""
    for row in rows or ():
        number = row.get("ticket")
        if number is not None and int(number) != FILING:
            return {"number": int(number), "url": url(int(number))}
    return None


def party_of(name: str) -> str:
    """The quester's guild and the names beside it in its questing party."""
    guild = questledger.guild_of(name)
    names = [q.name for q in raidteams.QUESTERS.get(guild, ()) if q.name != name]
    return "%s: %s" % (guild, ", ".join(names)) if guild else "party not measured"


def _objectives(row) -> str:
    if not row:
        return "not in the log now"
    return (
        ", ".join(
            "%s %d" % (c, int(row.get(c) or 0))
            for c in OBJECTIVE_COLUMNS
            if int(row.get(c) or 0)
        )
        or "all zero"
    )


def _has_stall(rows) -> bool:
    return any(_is_stall_reason(str(row.get("reason") or "")) for row in rows or ())


def _is_stall_reason(reason: str) -> bool:
    # A stall says only that one quester's clock ran out, except the unsourced
    # form, which also names missing world data: that quest is broken (#3494).
    return questledger.is_stall(reason) and not questledger.is_unsourced_stall(reason)


def _stall_only(rows) -> bool:
    reasons = [str(row.get("reason") or "") for row in rows or ()]
    return bool(reasons) and all(_is_stall_reason(reason) for reason in reasons)


# Loom reads a criterion that starts with `Live:` as one only a live result can
# meet, and a standalone `Proof:` line under What as the read-only check that
# answers it (loom bus/criteria_gate.py `kind`, bus/tickets.py
# `has_proof_request`). Without them a lane is told its pull request ticks a
# criterion that only a quester in the live world can meet.
LIVE_FINISH = "Live: A quester can finish this quest, or the ticket says why no one can"
LIVE_REASON = "Live: The ledger reason is gone or explained"
PROOF_LINE = (
    "Proof: read-only, after the change ships: SELECT state, reason, finished "
    "FROM overseer_quest_ledger WHERE quest = %d ORDER BY guid "
    "(a completed row, or a reason the ticket explains)"
)


def title(quest: int, info, rows=()) -> str:
    state = "stalled" if _stall_only(rows) else "is broken"
    return "Quest %d %s: %s" % (
        quest,
        state,
        info.title if info else "not in the catalogue",
    )


def _world_rows(info) -> list[str]:
    """Render the catalogue's objective and source rows for a ticket."""
    lines = ["## World rows", ""]
    if info is None:
        return lines + ["World rows are not in the catalogue.", ""]
    lines.extend(
        [
            "- QuestLevel: %s; MinLevel: %s"
            % (
                getattr(info, "level", "not measured"),
                getattr(info, "min_level", "not measured"),
            ),
        ]
    )
    if getattr(info, "follows", 0):
        lines.append("- Previous quest: %d" % info.follows)
    for item in getattr(info, "items", ()):
        label = item["name"] or "item"
        source = []
        if item.get("provided"):
            source.append("provided when this quest is accepted")
        if item["droppers"]:
            source.append(
                "dropped by creature entries " + ", ".join(map(str, item["droppers"]))
            )
        if item["rewards"]:
            source.append("rewarded by quests " + ", ".join(map(str, item["rewards"])))
        if item.get("objects"):
            source.append(
                "gameobject loot entries " + ", ".join(map(str, item["objects"]))
            )
        if item["vendors"]:
            source.append(
                "sold by vendor entries " + ", ".join(map(str, item["vendors"]))
            )
        lines.append(
            "- Required item %d x%d (%s): %s"
            % (
                item["id"],
                item["count"],
                label,
                "; ".join(source) or "no source in the world rows",
            )
        )
    for objective in getattr(info, "objectives", ()):
        label = objective["name"] or "objective"
        lines.append(
            "- Required creature/object %d x%d (%s): %d spawn(s) on the quest's map, %d total"
            % (
                objective["entry"],
                objective["count"],
                label,
                objective["map_count"],
                objective["total_count"],
            )
        )
    if not getattr(info, "items", ()) and not getattr(info, "objectives", ()):
        lines.append("- No required item or creature/object rows.")
    return lines + [""]


def _unsourced_item_note(info) -> str:
    """Explain required items with no source among the world rows shown."""
    items = getattr(info, "items", ()) if info is not None else ()
    missing = [
        item
        for item in items
        if not (
            item.get("provided")
            or item.get("droppers")
            or item.get("rewards")
            or item.get("vendors")
            or item.get("objects")
        )
    ]
    if not missing:
        return ""
    label = "item" if len(missing) == 1 else "items"
    names = ", ".join(
        "%s (%d)" % (item.get("name") or "item", int(item["id"])) for item in missing
    )
    return (
        "The world rows show no source for required %s %s. Questers cannot buy "
        "items from vendors, so the listed rows give them no supported way to "
        "obtain the required copies."
    ) % (label, names)


def _no_objectives_note(info, rows) -> str:
    """The note explaining stored reasons on a quest with no objective rows:
    a scripted event, or a stall (or its NO_OBJECTIVES successor). "" when
    the quest has objective rows or no stored reason needs one."""
    if info is None or getattr(info, "items", ()) or getattr(info, "objectives", ()):
        return ""
    reasons = [str(row.get("reason") or "") for row in rows or ()]
    if SCRIPTED_EVENT_REASON in reasons:
        return SCRIPTED_EVENT_NOTE
    if any(r == NO_OBJECTIVES_REASON or r.startswith(STALLED_REASON) for r in reasons):
        return NO_OBJECTIVES_NOTE
    return ""


def _chested_unsourced(info, rows) -> bool:
    """A stored UNSOURCED_STALL_REASON on a quest whose world rows name a
    gameobject loot source for every required item (CHESTED_UNSOURCED_NOTE)."""
    items = getattr(info, "items", ()) if info is not None else ()
    return (
        bool(items)
        and all(item.get("objects") for item in items)
        and any(row.get("reason") == UNSOURCED_STALL_REASON for row in rows)
    )


def body(quest: int, info, rows, objectives, site: str) -> str:
    """The issue body. `site` is the site's public base; without one the
    Quests page is named by its route, since no host may be guessed."""
    rows = list(rows or ())
    counts = {int(r["guid"]): r for r in objectives or ()}
    stalled = _has_stall(rows)
    stall_only = _stall_only(rows)
    why = (
        STALL_SUMMARY
        if stall_only
        else (
            "The questers found this quest cannot be finished, and a broken quest "
            "stays broken until a ticket reaches someone who can fix it."
        )
    )
    what = (
        "Check this stalled attempt against the world rows and fix any confirmed blocker."
        if stall_only
        else "Find out why this quest cannot be finished, and fix it."
    )
    lines = [
        "## Why",
        "",
        why,
        "",
        "## What",
        "",
        what,
        "",
        PROOF_LINE % quest,
        "",
        "- Quest: %d, %s" % (quest, info.title if info else "not in the catalogue"),
        "- Zone: %s" % (info.zone_name if info and info.zone_name else "not measured"),
        "- Level: %s" % (info.level if info else "not measured"),
        "- Quests page: %s#/quests/%d"
        % (site.rstrip("/") + "/" if site else "", quest),
        "",
    ]
    lines.extend(_world_rows(info))
    unsourced_note = _unsourced_item_note(info)
    if unsourced_note:
        lines += [unsourced_note, ""]
    no_giver_in_reach = False
    already_in_log = False
    for row in rows:
        name = str(row.get("character_name") or "")
        reason = str(row.get("reason") or "no reason recorded")
        no_giver_in_reach |= reason == NO_GIVER_IN_REACH
        already_in_log |= reason.endswith(": " + ALREADY_IN_LOG_REFUSAL)
        lines += [
            "- Quester: %s (%s)" % (name, party_of(name)),
            "  - Reason: %s" % reason,
            "  - Last objective counts: %s" % _objectives(counts.get(int(row["guid"]))),
        ]
    note = _no_objectives_note(info, rows)
    if note:
        lines += ["", note]
    if no_giver_in_reach:
        note = (
            "At that take, the quest command found no live creature giver within "
            "its 20-yard arrival radius. The stored rows explain the refusal but "
            "do not identify why the lookup found no giver."
        )
        if info is not None and any(
            item.get("droppers") for item in getattr(info, "items", ())
        ):
            note += (
                " The creature entries listed above are required-item drop "
                "sources, not evidence of which creature starts the quest."
            )
        lines += [
            "",
            note,
        ]
    if already_in_log:
        lines += ["", ALREADY_IN_LOG_NOTE]
    if any(row.get("reason") == REWARD_REFUSAL_REASON for row in rows):
        lines += ["", REWARD_REFUSAL_NOTE]
    if _chested_unsourced(info, rows):
        lines += ["", CHESTED_UNSOURCED_NOTE]
    if stalled:
        lines += ["", STALL_REASON_NOTE]
    lines += [
        "",
        "## Acceptance criteria",
        "",
        "- [ ] " + LIVE_FINISH,
        "- [ ] A test or a ledger row shows it",
        "- [ ] " + LIVE_REASON,
        "",
        "## Size",
        "",
        "S",
        "",
        "## Out of scope",
        "",
        "Any other broken quest. A reason string keyed on this quest's id: "
        "lanes cannot read the live world, and such strings have claimed causes "
        "the world database contradicts (#1953). Name a cause only from the "
        "world rows above or a fixture of them.",
        "",
        "Part of #%d" % EPIC,
    ]
    return "\n".join(lines)


class SqlStore:
    """The ledger through a cursor."""

    def __init__(self, cur):
        self.cur = cur

    def broken(self) -> list:
        self.cur.execute(BROKEN_SQL, (questledger.BROKEN,))
        return list(self.cur.fetchall())

    def completed(self) -> list:
        self.cur.execute(COMPLETED_SQL, (questledger.COMPLETED,))
        return [int(r["quest"]) for r in self.cur.fetchall()]

    def completion(self, quest: int) -> tuple[int, datetime | None]:
        self.cur.execute(COMPLETION_SQL, (quest, questledger.COMPLETED))
        row = self.cur.fetchone()
        return int(row["questers"]), row["newest"]

    def objectives(self, quest: int) -> list:
        self.cur.execute(OBJECTIVES_SQL, (quest,))
        return list(self.cur.fetchall())

    def ticket(self, quest: int) -> int | None:
        self.cur.execute(TICKET_SQL, (quest,))
        row = self.cur.fetchone()
        return int(row["ticket"]) if row and row.get("ticket") is not None else None

    def last_pass(self) -> float | None:
        self.cur.execute(LAST_PASS_SQL, (MEMO_KIND, MEMO_SUBJECT))
        row = self.cur.fetchone()
        return float(row["since"]) if row and row.get("since") is not None else None

    def record_pass(self, when: float) -> None:
        self.cur.execute(
            RECORD_PASS_SQL,
            (MEMO_KIND, MEMO_SUBJECT, float(when), float(when) + 30 * 86400.0),
        )

    def take(self, quest: int, ticket: int) -> None:
        self.cur.execute(SET_TICKET_SQL, (ticket, quest, questledger.BROKEN))

    def filed(self, quest: int, ticket: int) -> None:
        self.cur.execute(FILED_SQL, (ticket, quest, FILING))

    def release(self, quest: int) -> None:
        self.cur.execute(RELEASE_SQL, (quest, FILING))


def _is_timeout(exc: Exception) -> bool:
    if isinstance(exc, TimeoutError) or "Timeout" in type(exc).__name__:
        return True
    reason = getattr(exc, "reason", None)
    if isinstance(reason, Exception) and reason is not exc:
        return _is_timeout(reason)
    return False


def run(
    store,
    client,
    catalogue,
    site: str = "",
    now: float | None = None,
) -> dict:
    """One pass: {filed, matched, copied, stuck, unlinked, retired}. A refused
    filing frees its quest for the next pass and is raised, so the pass stops
    and the bridge logs it. A timed-out filing stays at FILING so it is not
    retried before a person looks. unlinked lists issues filed but not linked
    under the epic.

    BEFORE A NEW ISSUE, AN OPEN ONE. A client that can read the
    open issues (`similar`) is asked first: an open issue that already covers
    the quest gets a comment and the quest's rows take its number (`matched`),
    and a new issue names up to three related open ones. A read that fails
    files the new issue as before."""
    ticket_for = getattr(store, "ticket", None)
    catalogue = tuple(catalogue or ())
    done = store.completed() if hasattr(store, "completed") else ()
    timed = frozenset(q.id for q in catalogue if getattr(q, "time_allowed", 0) > 0)
    todo = plan(
        store.broken(),
        ticket_for=ticket_for,
        completed=frozenset(done),
        timed=timed,
    )
    for quest, ticket in todo.copies:
        store.take(quest, ticket)
    # Record the pass before GitHub writes so a restart respects the daily
    # limit even after a partial pass.
    if hasattr(store, "record_pass"):
        store.record_pass(time.time() if now is None else float(now))
    known = {q.id: q for q in catalogue or ()}
    filed = matched = 0
    for quest, rows in todo.new[:MAX_PER_PASS]:
        info = known.get(quest)
        heading = title(quest, info, rows)
        text = body(quest, info, rows, store.objectives(quest), site)
        verdict = _similar(client, heading)
        store.take(quest, FILING)
        try:
            if verdict.match is not None:
                number = client.note_match(verdict.match, quest, heading)
            else:
                text += similar_issues.related_section(verdict.related)
                number = client.file(heading, text)
        except Exception as exc:
            if not _is_timeout(exc):
                store.release(quest)
            raise
        store.filed(quest, number)
        if verdict.match is not None:
            matched += 1
        else:
            filed += 1
    retired = 0
    for quest, ticket in todo.retire:
        if retired >= MAX_RETIRE_PER_PASS:
            break
        count, newest = store.completion(quest)
        if count and client.retire(ticket, quest, count, newest):
            retired += 1
    unlinked, client.unlinked = client.unlinked, []
    return {
        "filed": filed,
        "matched": matched,
        "copied": len(todo.copies),
        "stuck": list(todo.stuck),
        "unlinked": unlinked,
        "retired": retired,
    }


def _similar(client, heading: str):
    """The client's read of the open issues for `heading`; an empty verdict
    (file a new issue, name none) when the client cannot read them or the read
    fails."""
    similar = getattr(client, "similar", None)
    if similar is None:
        return similar_issues.Verdict(None)
    try:
        return similar(heading)
    except (OSError, RuntimeError, ValueError):
        # The read's own faults: a refused or failed request (RuntimeError,
        # OSError, a timeout) or an unparsable page. A bug in the scorer
        # itself is not one of them and is raised.
        log = getattr(client, "log", None)
        if log:
            log.exception("questtickets: open issues not read for %r", heading)
        return similar_issues.Verdict(None)


class Client:
    """Files and retires issues. The epic link is best kept
    apart: the issue exists by then, so a refused link never files twice. It
    goes on unlinked for the pass to report, not silently."""

    def __init__(self, github, log=None, epic=None):
        self.github, self.log = github, log
        # The epic each issue is linked under: the quest epic unless a caller
        # names another (corpstickets.py files under its own).
        self.epic = EPIC if epic is None else int(epic)
        self.unlinked: list = []
        # The repository's open issues, read once per client (one pass).
        self._open: list | None = None

    def similar(self, heading: str):
        """similar_issues.find over the repository's open issues; an empty
        verdict from a GitHub client that cannot list them."""
        if not callable(getattr(self.github, "pages", None)):
            return similar_issues.Verdict(None)
        if self._open is None:
            self._open = list(self.github.pages("/issues?state=open"))
        return similar_issues.find(heading, self._open)

    def note_match(self, number: int, quest: int, heading: str) -> int:
        """Say on open issue `number` that the quest ledger now records the
        quest it covers, instead of filing a second issue; returns `number`."""
        marker = "<!-- questtickets: matched quest=%d -->" % quest
        self.github.comment(
            number,
            "The quest ledger now records quest %d as broken (%s). It is tracked "
            "here instead of in a new issue.\n\n%s" % (quest, heading, marker),
        )
        if self.log:
            self.log.info("questtickets: quest %d matched open #%d", quest, number)
        return int(number)

    def file(self, heading: str, text: str, labels=None) -> int:
        """`labels` default to a broken quest's. Any set with no `area:`
        label, or more than one, is refused before a request is made."""
        labels = list(LABELS if labels is None else labels)
        areas = [x for x in labels if str(x).startswith("area:")]
        if len(areas) != 1:
            raise ValueError(
                "a filed ticket carries exactly one area: label, got %r" % (areas,)
            )
        made = self.github.call(
            "POST",
            "/issues",
            {"title": heading, "body": text, "labels": labels},
            ok=(201,),
        ).json()
        try:
            self.github.call(
                "POST",
                "/issues/%d/sub_issues" % self.epic,
                {"sub_issue_id": made["id"]},
                ok=(201,),
            )
        except Exception:
            self.unlinked.append(int(made["number"]))
            if self.log:
                self.log.exception(
                    "tickets: #%d is not linked under #%d", made["number"], self.epic
                )
        return int(made["number"])

    def retire(
        self, number: int, quest: int, count: int, newest: datetime | None
    ) -> bool:
        """Close an open issue once its quest completion is documented."""
        path = f"/issues/{number}"
        issue = self.github.call("GET", path, ok=(200, 404))
        if issue.status == 404 or issue.json()["state"] != "open":
            return False
        questers = "quester" if count == 1 else "questers"
        when = (
            f"The newest recorded completion was at {newest}."
            if newest is not None
            else "The newest completion time is unknown."
        )
        # A comment can succeed even when the close fails. Reuse it on retry.
        marker = f"<!-- questtickets: retired quest={quest} -->"
        text = f"Quest {quest} was completed by {count} {questers}. {when}\n\n{marker}"
        previous = next(
            (
                comment
                for comment in self.github.pages(f"{path}/comments")
                if (comment.get("body") or "").endswith(marker)
            ),
            None,
        )
        if previous is None:
            self.github.comment(number, text)
        elif previous["body"] != text:
            self.github.call(
                "PATCH", f"/issues/comments/{previous['id']}", {"body": text}
            )
        self.github.call(
            "PATCH", path, {"state": "closed", "state_reason": "not_planned"}
        )
        if self.log:
            self.log.info("questtickets: retired #%d for quest %d", number, quest)
        return True


def client_from_env(log=None, env=None, epic=None) -> Client | None:
    """The client when the App's settings are all present, else None."""
    env = os.environ if env is None else env
    app_id = env.get("QUEST_TICKET_APP_ID", "").strip()
    installation = env.get("QUEST_TICKET_INSTALLATION_ID", "").strip()
    key_path = env.get("QUEST_TICKET_KEY_PATH", "").strip()
    if not (app_id and installation and key_path):
        return None
    import realmroller_act as act

    token = act.AppToken(
        app_id, installation, key_path, REPO, permissions=TOKEN_PERMISSIONS
    )
    return Client(act.GitHub(REPO, token), log, epic)
