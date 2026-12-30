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

BOUNDED. Each pass files at most MAX_PER_PASS issues, the
QUEST_TICKET_MAX_PER_PASS setting (a whole number from 0 on, default 0: at 0
nothing is filed and no similar ticket is commented on). At 0 the cold frees,
the numbers for new rows and the retirement of finished quests still run. A
pass retires at most MAX_RETIRE_PER_PASS open issues whose quests have
completion evidence and only quester-bound rows (questledger.is_quester_bound,
and a timed quest's bare failures). Completion evidence is a quester's
completed ledger row, or a reward on a character whose naturalize reset
proves it was earned by play (played_completions, #3529, #3418). Retired
tickets keep their ledger links.

NO CREDENTIAL, NO PASS. `client_from_env` answers None until the App's Secret
is mounted and the three settings below name it, and the bridge then skips.

PURE but for `SqlStore` (a cursor) and `client_from_env` (HTTPS).
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

import questledger
import raidteams
import similar_issues

log = logging.getLogger(__name__)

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
LIMIT_SETTING = "QUEST_TICKET_MAX_PER_PASS"
DEFAULT_MAX_PER_PASS = 0


def max_per_pass(environ=None) -> int:
    """QUEST_TICKET_MAX_PER_PASS as a whole number from 0 on.

    An unset setting is the default 0 with no line; a set value that is no
    whole number from 0 on also counts as 0 and adds one warning line."""
    env = os.environ if environ is None else environ
    raw = env.get(LIMIT_SETTING)
    if raw is None:
        return DEFAULT_MAX_PER_PASS
    text = str(raw).strip()
    value = -1
    if text.isascii() and text.isdigit():
        try:
            value = int(text)
        except ValueError:
            value = -1
    if value >= 0:
        return value
    log.warning(
        "questtickets: %s=%r is not a whole number from 0 on; using %d",
        LIMIT_SETTING,
        raw,
        DEFAULT_MAX_PER_PASS,
    )
    return DEFAULT_MAX_PER_PASS


MAX_PER_PASS = max_per_pass()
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
    "SELECT quest, guid, character_name, reason, ticket, updated_at "
    "FROM overseer_quest_ledger WHERE state = %s ORDER BY quest, guid"
)
COMPLETED_SQL = "SELECT DISTINCT quest FROM overseer_quest_ledger WHERE state = %s"
COMPLETION_SQL = (
    "SELECT COUNT(*) AS questers, MAX(finished) AS newest "
    "FROM overseer_quest_ledger WHERE quest = %s AND state = %s"
)
# THE REALM'S OWN PLAYED COMPLETIONS (#3418). A quest no quester has finished
# may still be finished by another character under the same world rows, but a
# random-bot character can be granted quest rewards when the factory creates
# it, so a bare character_queststatus_rewarded row proves nothing (#3529).
# The naturalize ledger is the boundary: a `reset` row starts that character
# over at level 1 with nothing and deletes every rewarded quest (mod-overseer
# NaturalizeReset). A reward still present after that reset was therefore
# earned by play. The core records no completion time for such a reward.
REWARDED_SQL = (
    "SELECT r.quest AS quest, COUNT(*) AS n "
    "FROM character_queststatus_rewarded r "
    "JOIN overseer_naturalized n ON n.guid = r.guid AND n.part = 'reset' "
    "WHERE r.quest IN ({holes}) GROUP BY r.quest"
)
# A stored reason is read by its kind (questledger.classify_reason, #3767): a
# refusal the world gave one quester at its place and in its bags says nothing
# about the quest where another quester completed it, and a stall is one
# quester's clock, not a fact about the quest (#1867). The notes below explain
# the kinds that need it.
SCRIPTED_EVENT_NOTE = (
    "The world rows list no required item or creature/object objectives, "
    "so the stored reason is the only evidence of how it completes: a scripted event."
)
_NO_OBJECTIVES = questledger.format_reason(questledger.BrokenKind.NO_OBJECTIVES)
NO_OBJECTIVES_NOTE = (
    "The world rows list no required item or creature/object objectives, so "
    "no objective counter could move: the quester pass now names such a quest "
    "'" + _NO_OBJECTIVES + "' and drops it. No quester can finish it "
    "with the hunt, loot, use and hand-in moves questers make, and the stored "
    "rows name no other way it completes."
)
STALL_SUMMARY = (
    "One quester's objectives did not move for 2 hours of play. That stall "
    "does not establish that the quest cannot be finished."
)
STALL_REASON_NOTE = (
    "The stored stall reason records one quester's attempt; it does not show "
    "that the quest cannot be finished."
)
CHESTED_UNSOURCED_NOTE = (
    "The world rows above name a gameobject loot source for every required "
    "item. The quester pass opens a spawned chest for such an item "
    "(use-gameobject), and it stores the 'no huntable source' stall only when "
    "the chest spawns it read held none of these chests. The loot rows above "
    "are template rows: they do not show whether those chests are spawned."
)
ALREADY_IN_LOG_NOTE = (
    "The take refusal records that the quest was already in the character's "
    "quest log at the time. It is a log-state observation, not evidence that "
    "the quest's objectives cannot be completed."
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
# THE COLD GATE (#4540, dir-wow's rule of 2026-12-23 02:57Z). A waiting quest
# whose every row's verdict is older than COLD_DAYS days is not filed again:
# its broken rows are freed for the questers to try again, and only a fresh
# failure of the same kind makes a ticket. At most MAX_FREE_PER_PASS a night,
# so the questers are not sent out in crowds; a freed quest costs the
# questers one new try each, and frees use none of the filing places.
COLD_DAYS = 14
MAX_FREE_PER_PASS = 5
# The free's marker lives under this filer's own memo kind, subject
# freed_<quest>. The kind's every other reader bears the exact subject
# "last_pass", and the table's key is (kind, subject), so a marker never
# collides with a reader of the kind.
FREED_PREFIX = "freed_"
# The questers' own memo kind and the bridge's stall-clock key inside its
# values. The free's lift reaches into those values and must name both
# exactly as bridge.py does; tests/test_questtickets_bridge.py ties the two
# sides, so a rename on either fails there and not in the realm at 02:00.
QUESTER_MEMO_KIND = "quester_broken"
QUESTER_CLOCK_KEY = "_stall_clock"
# The markers, one read per pass. The expiry is the database's own clock (the
# rows' since is), and FROM_UNIXTIME answers the since in the database's own
# time zone, so a marker's since and a row's updated_at are one clock when
# the gate compares them.
FREED_SQL = (
    "SELECT subject, FROM_UNIXTIME(since) AS since_at FROM overseer_bridge_memo "
    "WHERE kind = %s AND subject LIKE %s AND expires > UNIX_TIMESTAMP()"  # noqa: S105 - filing marker, not a password
)
# INSERT IGNORE keeps the first free's since, so completing a half free never
# moves the clock a fresh failure is measured against. The since is converted
# in the database, from the same NOW() the gate's horizon came from.
RECORD_FREED_SQL = (
    "INSERT IGNORE INTO overseer_bridge_memo (kind, subject, value, since, expires) "  # noqa: S105 - filing marker, not a password
    "VALUES (%s, %s, '{}', UNIX_TIMESTAMP(%s), UNIX_TIMESTAMP(%s) + %s)"
)
QUESTER_HOLDS_SQL = "SELECT subject, value FROM overseer_bridge_memo WHERE kind = %s"  # noqa: S105 - quester memo, not a password
MEMO_LIFT_SQL = (
    "UPDATE overseer_bridge_memo SET value = %s WHERE kind = %s AND subject = %s"  # noqa: S105 - quester memo, not a password
)
MEMO_DELETE_SQL = "DELETE FROM overseer_bridge_memo WHERE kind = %s AND subject = %s"
FREE_SQL = "DELETE FROM overseer_quest_ledger WHERE quest = %s AND state = %s"
NOW_SQL = "SELECT NOW() AS now_at"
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
    """Every broken row of the quest is one quester's: a refusal to it or a
    stall of its clock (questledger.is_quester_bound), or, on a timed quest, a
    bare failure in the log (#2291)."""
    for row in group:
        kind = questledger.classify_reason(row.get("reason"))
        if questledger.is_quester_bound(kind):
            continue
        if timed and kind is questledger.BrokenKind.FAILED:
            continue
        return False
    return True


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
    kinds = {questledger.classify_reason(row.get("reason")) for row in rows or ()}
    if questledger.BrokenKind.SCRIPTED_EVENT in kinds:
        return SCRIPTED_EVENT_NOTE
    if any(
        kind is questledger.BrokenKind.NO_OBJECTIVES or questledger.is_stall(kind)
        for kind in kinds
    ):
        return NO_OBJECTIVES_NOTE
    return ""


def _chested_unsourced(info, rows) -> bool:
    """A stored unsourced stall on a quest whose world rows name a gameobject
    loot source for every required item (CHESTED_UNSOURCED_NOTE)."""
    items = getattr(info, "items", ()) if info is not None else ()
    if not (items and all(item.get("objects") for item in items)):
        return False
    kinds = {questledger.classify_reason(row.get("reason")) for row in rows}
    return questledger.BrokenKind.STALLED_UNSOURCED in kinds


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
    reward_refused = False
    for row in rows:
        name = str(row.get("character_name") or "")
        reason = str(row.get("reason") or "no reason recorded")
        kind = questledger.classify_reason(reason)
        if kind is questledger.BrokenKind.REFUSED_TAKE_NO_GIVER:
            no_giver_in_reach = True
        if kind is questledger.BrokenKind.REFUSED_TAKE_IN_LOG:
            already_in_log = True
        if kind is questledger.BrokenKind.REFUSED_TURN_IN_REWARD:
            reward_refused = True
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
    if reward_refused:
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

    def rewarded(self, quests) -> dict:
        """{quest: characters rewarded it after a naturalize reset} for those
        of `quests` that have such a played completion. An older realm whose
        naturalize ledger is missing answers {}: a ledger that cannot be read
        proves nothing, as natural.why_not says for contributions."""
        quests = sorted({int(q) for q in quests})
        if not quests:
            return {}
        try:
            self.cur.execute(
                REWARDED_SQL.format(holes=",".join(["%s"] * len(quests))), quests
            )
        except Exception as exc:  # noqa: BLE001 - only a missing table/column is read as none
            if getattr(exc, "args", (None,))[0] in (1054, 1146):
                log.warning(
                    "questtickets: no naturalize ledger to read played completions: %s",
                    exc,
                )
                return {}
            raise
        return {int(r["quest"]): int(r["n"]) for r in self.cur.fetchall()}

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

    def now(self):
        """The database's own clock: a row's updated_at and the cold gate's
        horizon are one clock and one time zone. The pod's clock never
        compares against a ledger row."""
        self.cur.execute(NOW_SQL)
        return self.cur.fetchone()["now_at"]

    def freed_quests(self) -> dict:
        """{quest: the free's since, in the database's own datetime}, one
        read per pass, for the kind's unexpired freed_<quest> markers. The
        kind's every other subject is another reader's (last_pass) and is no
        free."""
        self.cur.execute(FREED_SQL, (MEMO_KIND, FREED_PREFIX + "%"))
        freed = {}
        for row in self.cur.fetchall():
            tail = str(row["subject"])[len(FREED_PREFIX) :]
            if tail.isdigit():
                freed[int(tail)] = row["since_at"]
        return freed

    def record_freed(self, quest: int, since) -> None:
        """The free's marker, INSERT IGNORE: completing a half free keeps
        the first free's since."""
        self.cur.execute(
            RECORD_FREED_SQL,
            (MEMO_KIND, FREED_PREFIX + str(int(quest)), since, since, 30 * 86400),
        )

    def lift(self, quest: int) -> int:
        """The free's lift: every quester's held-broken memo value loses
        `quest` (the bridge's stall-clock key stays; a value left holding
        only it loses its row).

        THE BRIDGE'S OWN COPY IS SEPARATE: bridge.py loads the memo once per
        process and writes it back whole every cycle, so a lift in the store
        alone is undone by the quester pass's next write. The pass lifts its
        copy itself by reading the freed markers (bridge's
        _quester_freed_quests). Every value here is parsed before the first
        write: one bad value frees nothing that night. Returns the number of
        memo rows written or deleted."""
        self.cur.execute(QUESTER_HOLDS_SQL, (QUESTER_MEMO_KIND,))
        parsed = []
        for row in self.cur.fetchall():
            try:
                value = json.loads(row["value"])
                new_value = lifted_value(quest, value)
            except (TypeError, ValueError):
                raise ValueError(
                    "questtickets: quest %d cannot be freed; quester %s's "
                    "held memo does not parse" % (quest, row["subject"])
                ) from None
            parsed.append((row["subject"], value, new_value))
        changed = 0
        for subject, value, new_value in parsed:
            if new_value is None:
                self.cur.execute(MEMO_DELETE_SQL, (QUESTER_MEMO_KIND, subject))
                changed += 1
            elif new_value is not value:
                self.cur.execute(
                    MEMO_LIFT_SQL,
                    (json.dumps(new_value), QUESTER_MEMO_KIND, subject),
                )
                changed += 1
        return changed

    def free(self, quest: int) -> None:
        """The free's last step: the quest's broken rows go (completed rows
        survive). A later failure writes a new, fresh-dated row, ticket NULL
        — the ledger shows the why again, with this month's date."""
        self.cur.execute(FREE_SQL, (quest, questledger.BROKEN))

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


def played_completions(store, broken, done, catalogue) -> dict:
    """{quest: characters rewarded it after a naturalize reset} for each broken
    quest no quester has finished, the realm has played, and one character may
    do: a quest the catalogue holds and does not suggest a group for. Each such
    reward was earned after the reset removed every rewarded quest, so the
    stored stall or refusal is one quester's attempt, not a fact about the
    quest (#1867, #3418, #3529)."""
    ask = getattr(store, "rewarded", None)
    quests = {int(r["quest"]) for r in broken or ()} - set(done)
    if ask is None or not quests:
        return {}
    solo = {
        q.id
        for q in catalogue
        if q.id in quests and int(getattr(q, "group", 0) or 0) <= 1
    }
    return {q: n for q, n in ask(solo).items() if n > 0}


def lifted_value(quest: int, value) -> dict | None:
    """One quester's held-broken memo value without `quest`.

    The bridge's stall-clock key is no hold and stays; a value left holding
    only it holds no quest and its row goes (None). A value that does not
    hold `quest` is answered as is, so the caller writes nothing. A value
    the bridge could not have written raises."""
    if not isinstance(value, dict):
        raise ValueError("questtickets: a held memo value does not parse")
    if not value:
        return None
    key = str(int(quest))
    if key not in value:
        return value
    rest = {k: v for k, v in value.items() if k != key}
    if not any(k != QUESTER_CLOCK_KEY for k in rest):
        return None
    return rest


def _newest_updated(rows) -> datetime | None:
    """The newest verdict time among a quest's dated rows; None when the
    ledger dates none of them."""
    dated = [r["updated_at"] for r in rows if r.get("updated_at") is not None]
    return max(dated) if dated else None


def _is_cold(rows, cold_from) -> bool:
    """Whether every one of the quest's rows was last written before
    `cold_from`. A row the ledger cannot date counts fresh: the gate frees
    only on readable evidence."""
    return bool(rows) and all(
        r.get("updated_at") is not None and r["updated_at"] < cold_from for r in rows
    )


def _free(store, quest: int, now_at) -> None:
    """A cold quest's free, in the order that cannot leave the rows gone
    while a hold stands (the bridge's autocommit: every statement commits
    alone, so the order carries the atomicity): every quester's memo lift
    first, then the marker that guards the bridge's in-memory copy, then the
    rows. A break before the rows still leaves the quest fully held and the
    next night retries idempotently; the marker already guards the memory
    copy before the rows can go."""
    store.lift(quest)
    store.record_freed(quest, now_at)
    store.free(quest)
    log.info(
        "questtickets: quest %d waited more than %d days without a ticket; "
        "its broken rows are freed for the questers to try again (at most "
        "%d a night; a freed quest costs the questers one new try each)",
        quest,
        COLD_DAYS,
        MAX_FREE_PER_PASS,
    )


def _cold_split(new, cold_from, freed) -> tuple:
    """Split the waiting quests once into (the cold ones to free, the rest
    to file), so a night's frees cannot be starved by filings and a night's
    filings cannot be spent on frees.

    A quest is cold when every one of its rows was last written before
    `cold_from`; THE MARKER RULE IS INSIDE: a cold quest whose newest row is
    at or after its free's since is the freed quest's fresh failure and goes
    to the filing side. THE EQUAL SECOND FILES TOO: a verdict written in the
    marker's own second cannot be ordered against it, and filing is the side
    that never turns a persistent break into a silent monthly re-free. The
    frees come back coldest first — the oldest newest verdict leads, ties by
    quest number — so a short night's attempts are spent on the quests that
    waited longest."""
    if cold_from is None:
        return [], list(new)
    frees, rest = [], []
    for quest, rows in new:
        newest = _newest_updated(rows)
        since = freed.get(quest)
        if _is_cold(rows, cold_from) and not (
            since is not None and newest is not None and newest >= since
        ):
            frees.append((newest, quest, rows))
        else:
            rest.append((quest, rows))
    frees.sort(key=lambda item: (item[0], item[1]))
    return [(quest, rows) for _newest, quest, rows in frees], rest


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
    done = frozenset(store.completed() if hasattr(store, "completed") else ())
    timed = frozenset(q.id for q in catalogue if getattr(q, "time_allowed", 0) > 0)
    broken = store.broken()
    # THE COLD GATE (#4540, dir-wow's rule of 2026-12-23 02:57Z): a waiting
    # quest whose every row's verdict is older than COLD_DAYS days is not
    # filed — its rows are freed for the questers to try again, and only a
    # fresh failure of the same kind makes a ticket. The age and the
    # marker's since are the database's own clock; a store that cannot say
    # now, or says None, files as before. A failed read raises here, before
    # anything is written: nothing filed, nothing freed this night.
    now_at = store.now() if hasattr(store, "now") else None
    cold_from = None if now_at is None else now_at - timedelta(days=COLD_DAYS)
    freed = store.freed_quests() if hasattr(store, "freed_quests") else {}
    played = played_completions(store, broken, done, catalogue)
    todo = plan(
        broken,
        ticket_for=ticket_for,
        completed=done | frozenset(played),
        timed=timed,
    )
    for quest, ticket in todo.copies:
        store.take(quest, ticket)
    # Record the pass before GitHub writes so a restart respects the daily
    # limit even after a partial pass.
    if hasattr(store, "record_pass"):
        store.record_pass(time.time() if now is None else float(now))
    known = {q.id: q for q in catalogue or ()}
    # THE NIGHT'S SHAPE (#4540): the waiting quests are split once into the
    # cold ones to free and the rest to file. THE FREES GO FIRST, so low
    # quest numbers cannot starve them and a filing that raises cannot stop
    # them; the filing then walks the rest with its own budget, as before.
    cold, todo_filing = _cold_split(todo.new, cold_from, freed)
    freed_count = freed_ok = 0
    for quest, _rows in cold:
        if freed_count >= MAX_FREE_PER_PASS:
            break
        # The budget counts ATTEMPTS, success or not: a lift that cannot be
        # read, parsed or written spends its place like a success, so one
        # bad hold costs the night five attempts at most, not one per cold
        # quest. A failed free is one log line — no file, no free.
        freed_count += 1
        try:
            _free(store, quest, now_at)
            freed_ok += 1
        except Exception:
            log.warning(
                "questtickets: quest %d could not be freed; skipped this pass",
                quest,
                exc_info=True,
            )
    filed = matched = 0
    for quest, rows in todo_filing[:MAX_PER_PASS]:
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
    retired = client.noted = 0
    for quest, ticket in todo.retire:
        if retired + client.noted >= MAX_RETIRE_PER_PASS:
            break
        count, newest = store.completion(quest)
        if count and client.retire(ticket, quest, count, newest):
            retired += 1
        elif not count and quest in played:
            if client.retire(ticket, quest, played[quest], None, played=True):
                retired += 1
    unlinked, client.unlinked = client.unlinked, []
    return {
        "filed": filed,
        "matched": matched,
        "freed": freed_ok,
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


# The proof line an awaiting-live-check ticket names, and the label the due
# selector reads. The bridge image ships only its own module list (see the
# Dockerfile COPY block and tests/test_image_closure.py), so questtickets
# cannot import ephemeral.due at runtime. These two constants mirror
# ephemeral.due.LABEL_WAITING and ephemeral.due.PROOF_RE / proof_decree
# exactly, and tests/test_questtickets.py asserts they agree with the runner
# grammar on the same bodies, so retirement and the due selector keep
# agreeing on which tickets wait on a live check.
_LABEL_WAITING = "awaiting-live-check"
_PROOF_DECREE_RE = re.compile(
    r"^[ 	]*Proof:[ 	]+decree[ 	]+[a-z0-9][a-z0-9-]*[ 	]*$", re.M
)


def _holds_pending_proof(issue) -> bool:
    """True when an open ticket carries an active proof that must settle
    before retirement: an awaiting-live-check ticket whose body carries a
    `Proof: decree` line and an unchecked `Live:` criterion. Missing body or
    labels read as not protected, so ordinary tickets are unaffected."""
    data = issue.json() if hasattr(issue, "json") else dict(issue)
    labels = data.get("labels") or []
    names = []
    for label in labels:
        if isinstance(label, dict):
            names.append(str(label.get("name", "")))
        else:
            names.append(str(label))
    if _LABEL_WAITING not in names:
        return False
    body = data.get("body") or ""
    if not _PROOF_DECREE_RE.search(body):
        return False
    if not re.search(r"(?m)^- \[ \]\s+Live:", body):
        return False
    return True


# An unticked box anywhere in the text, also inside a code fence: the doubt
# keeps the ticket open.
_OPEN_BOX_RE = re.compile(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+\[ \]")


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
        self.noted = 0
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
        self,
        number: int,
        quest: int,
        count: int,
        newest: datetime | None,
        played: bool = False,
    ) -> bool:
        """Close an open issue once its quest completion is documented.
        A ticket with an unticked box is never closed here, whoever finished
        the quest: it gets the one comment that says so and stays open, for a
        person to tick with proof or to close. That answers False, and `noted`
        counts the comments so a pass can bound them.
        `played` says the count is characters of the realm, none of them a
        quester, whose reward followed a naturalize reset and was therefore
        earned by play, as the core records no time for it."""
        path = f"/issues/{number}"
        issue = self.github.call("GET", path, ok=(200, 404))
        if issue.status == 404 or issue.json()["state"] != "open":
            return False
        if _holds_pending_proof(issue):
            if self.log:
                self.log.info(
                    "questtickets: #%d for quest %d holds a pending proof; not retired",
                    number,
                    quest,
                )
            return False
        questers = "quester" if count == 1 else "questers"
        when = (
            f"The newest recorded completion was at {newest}."
            if newest is not None
            else "The newest completion time is unknown."
        )
        if played:
            questers = "character" if count == 1 else "characters"
            when = (
                "Each was reset to level 1 with nothing before the reward, and "
                "the reset deletes every rewarded quest, so these rewards were "
                "earned by play rather than granted at creation. The core "
                "records no completion time."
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
        if _OPEN_BOX_RE.search(issue.json().get("body") or ""):
            if previous is None:
                self.github.comment(number, text)
                self.noted += 1
            if self.log:
                self.log.info(
                    "questtickets: #%d for quest %d is finished but holds an"
                    " unticked box; it stays open",
                    number,
                    quest,
                )
            return False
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
