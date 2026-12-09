"""`python3 -m ephemeral questdecree`: the at-level quest decree for one ticket.

A quest ticket whose quest no live quester can take (every quester is more than
`questers.WORTH_BELOW` levels over it) can only be proven in a proving world.
infra#9880's live-close step queues such a ticket with a `Proof queue: proving
world` line; this writes its decree in the shape the shipped at-level quest
decrees share (`forgotten-heirloom-quest-64-at-quest-level`,
`the-rescue-quest-498-at-quest-level`): one named quester of the quest's
faction, held at the quest's level with the quest in its log and two free bag
slots, placed at the quest giver, given the quest as its aim and the `quest`
job, and judged on a `completed` row in `overseer_quest_ledger`.

The `criterion` is the ticket's live box copied as written, so a proven batch
ticks that box (the collector matches the full box text). The caller supplies
what needs a world read: the quester, the giver's exact creature name and the
quest's level. The output is linted before it is written.
"""

from __future__ import annotations

import pathlib
import re

from . import lint

_SHA = re.compile(r"^[0-9a-f]{40}$")
_REPO = re.compile(r"^[\w.-]+/[\w.-]+$")
_WHO = re.compile(r"^[A-Za-z]{2,12}$")
_NAME = re.compile(r"^[A-Za-z][A-Za-z' .:-]{0,60}$")
_ID = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
_TOKEN = re.compile(r"<<([A-Z_]+)>>")
BAG_SLOTS = 2
DURATION = "45m"

# The decree. render() fills each <<TOKEN>> from a checked value; nothing is
# formatted into the SQL text from an unchecked input.
TEMPLATE = """\
# Quest <<QUEST>> "<<TITLE>>": <<WHO>>, held at the quest's level (<<LEVEL>>) with the
# quest in its log, starts beside <<GIVER>> and works it to a hand-in. Written
# by `python3 -m ephemeral questdecree` for #<<ISSUE>>: no live quester is in
# this quest's band, so only a proving world can show the live box.
decree: v1
id: <<ID>>
proves:
  - {repo: <<REPO>>, issue: <<ISSUE>>, criterion: <<CRITERION>>}
fix: {repo: <<REPO>>, commit: "<<FIX>>"}
world: {class: lean, image: follow-dev, bridge: "on", random_bots: 0, config: {}}
runs: {control: 3, treatment: 3}
duration: <<DURATION>>
cast:
  - who: <<WHO>>
    set: {alive: true, level: <<LEVEL>>, quests: {<<QUEST>>: incomplete}, at: {creature: <<GIVER_Q>>}, free_backpack_slots: <<BAGS>>}
    ceiling: "level <<LEVEL>> to <<LEVEL>>, quest <<QUEST>> status, position at the quest giver, and <<BAGS>> free backpack slots for quest items; no items, gold, or gear"
act:
  - at: 0s
    quest_aim: {who: <<WHO>>, quest: <<QUEST>>}
  - at: 0s
    roster: {who: <<WHO>>, job: "quest"}
observe:
  - name: cast-is-online
    role: precondition
    when: start
    online: cast
  - name: quest-<<QUEST>>-is-incomplete-at-the-start
    role: precondition
    when: start
    sql: |
      SELECT COUNT(*) FROM character_queststatus
      WHERE guid = @<<WHO>> AND quest = <<QUEST>> AND status = 3
    expect: {scalar: "= 1"}
  - name: quest-job-reaches-the-character
    role: precondition
    when: end
    sql: |
      SELECT COUNT(*) FROM overseer_command
      WHERE target_name = '<<WHO>>' AND source = 'eph-judge' AND kind = 'job'
        AND command = 'quest' AND status = 'applied' AND created_at >= @t0
    expect: {scalar: ">= 1"}
  - name: quest-<<QUEST>>-was-completed-in-ledger
    role: check
    when: end
    sql: |
      SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
      WHERE quest = <<QUEST>> AND guid = @<<WHO>> AND state = 'completed'
    expect: {scalar: ">= 1"}
"""


class QuestDecreeError(ValueError):
    """An input the decree cannot be written from."""


def decree_id(quest: int) -> str:
    return f"quest-{quest}-at-quest-level"


def _quoted(text: str) -> str:
    if any(c in text for c in '\\\n\r"'):
        raise QuestDecreeError(
            f"cannot quote {text!r}: no backslash, double quote or line break"
        )
    return f'"{text}"'


def render(
    *,
    issue: int,
    quest: int,
    title: str,
    level: int,
    who: str,
    giver: str,
    fix: str,
    criterion: str,
    repo: str = "quadseven/wow-overseer",
    decree: str | None = None,
) -> str:
    """The decree text. Raises QuestDecreeError on an input it cannot carry."""
    if not (
        isinstance(issue, int) and issue > 0 and isinstance(quest, int) and quest > 0
    ):
        raise QuestDecreeError("issue and quest must be positive numbers")
    if not (isinstance(level, int) and 1 <= level <= 80):
        raise QuestDecreeError(f"level {level!r} is not a quest level")
    if not _SHA.match(fix or ""):
        raise QuestDecreeError(
            "fix must be the merged squash commit, a full 40-hex sha"
        )
    if not _REPO.match(repo or ""):
        raise QuestDecreeError("repo must be owner/name")
    if not _WHO.match(who or ""):
        raise QuestDecreeError(f"who {who!r} is not a character name")
    if not _NAME.match(giver or ""):
        raise QuestDecreeError(f"giver {giver!r} is not a creature name")
    did = decree or decree_id(quest)
    if not _ID.match(did):
        raise QuestDecreeError(f"id {did!r} is not kebab-case")
    criterion = " ".join((criterion or "").split())
    if not criterion:
        raise QuestDecreeError("criterion must be the ticket's live box text")
    values = {
        "QUEST": str(quest),
        "TITLE": " ".join((title or "").split()).replace('"', "'"),
        "WHO": who,
        "LEVEL": str(level),
        "GIVER": giver,
        "GIVER_Q": _quoted(giver),
        "ISSUE": str(issue),
        "ID": did,
        "REPO": repo,
        "CRITERION": _quoted(criterion),
        "FIX": fix,
        "DURATION": DURATION,
        "BAGS": str(BAG_SLOTS),
    }
    return _TOKEN.sub(lambda m: values[m.group(1)], TEMPLATE)


def write(out: pathlib.Path, text: str, anchors=None, schema=None) -> list:
    """Lint TEXT and write it to OUT when it has no finding; the findings."""
    findings = lint.lint_text(text, anchors, schema)
    if findings:
        return findings
    if out.exists():
        raise QuestDecreeError(f"{out} exists; pass another --id")
    out.write_text(text, encoding="utf-8")
    return []
