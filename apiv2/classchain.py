"""GET /api/v2/classchain?name=X: a member's class quest chains, step by step.

THE BRIDGE'S OWN BOOK. classquest builds its table of class quests from the
world at run time (QUESTS_SQL): a quest is a class quest when it names one
class, and a reward quest when it grants a spell; its chain is the PrevQuestID
links back to the first quest. This reads the same rows and lays out, for one
member, every reward chain of its class and race the way classquest does:

  a reward a trainer sells for coin is not a class quest's (TRAINED_SQL), and
  a quest nothing in the world starts (no creature, gameobject or item, and no
  earlier quest that is itself still offered) is retired, so neither is listed.

EACH STEP'S STATE, from the member's own rows and nothing inferred:

  done        rewarded (character_queststatus_rewarded)
  ready       in the log and complete, waiting to be handed in
  in progress in the log, not complete
  failed      in the log and failed (a timed quest whose clock ran out): the
              member drops it and takes it again (classquest.STATUS_FAILED)
  blocked     the member's latest class quest ask (overseer_guild_ask) names it
              and is under members.ASK_LIVE_SECONDS old
  locked      not taken, and its level is above the member's
  open        not taken, and its level is reached

A chain is done when the member knows its reward spell or was rewarded any
quest that grants it (classquest.has_reward's rule).

Gated like every v2 read that takes a name. The world rows are read once.
"""

from __future__ import annotations

import logging
import threading

import classquest
from panel import _CLASS_NAMES

from . import members as roster
from ._scope import NOT_A_MEMBER, holes, may_answer, wanted_name

_log = logging.getLogger(__name__)

CHAR_SQL = "SELECT guid, level, class AS class_id, race FROM characters WHERE name = %s"
KNOWN_SQL = "SELECT spell FROM character_spell WHERE guid = %s"
STARTED_SQL = (
    "SELECT quest FROM acore_world.creature_queststarter WHERE quest IN ({holes}) "
    "UNION SELECT quest FROM acore_world.gameobject_queststarter WHERE quest IN ({holes}) "
    "UNION SELECT startquest FROM acore_world.item_template WHERE startquest IN ({holes})"
)
ASK_SQL = (
    "SELECT asker, target, target_label, state, UNIX_TIMESTAMP(created_at) AS at "
    "FROM overseer_guild_ask WHERE kind = 'quest' AND asker = %s "
    "AND created_at > NOW() - INTERVAL %s DAY ORDER BY created_at, id"
)

_WORLD: dict = {}
_LOCK = threading.Lock()


def _prev_id(value) -> int:
    """A PrevQuestID as the book stores it: the absolute quest id, else 0."""
    try:
        return abs(int(value or 0))
    except (TypeError, ValueError):
        return 0


def _outside_prevs(quests, ids: set) -> list:
    """Previous quests this class read does not hold, once each, in row order.

    `started` is built from the class-quest ids only, so a previous quest such
    as 10638 (not a class quest) is never in that read.
    """
    found = []
    seen = set()
    for row in quests:
        prev = _prev_id(row.get("prev"))
        if prev and prev not in ids and prev not in seen:
            seen.add(prev)
            found.append(prev)
    return found


def _outside_started(rd, prevs: list) -> set | None:
    """Which of `prevs` a creature, object, or item starts.

    Return None on failure so the caller can keep the openers for this request
    and retry the read on the next one.
    """
    try:
        before = len(rd.unavailable())
        rows = rd.rows(
            STARTED_SQL.format(holes=holes(len(prevs))),
            tuple(prevs) * 3,
            what="outside queststarter",
        )
    except Exception:
        _log.exception(
            "classchain: cannot read what starts a quest outside the book; "
            "those openers stay live"
        )
        return None
    if len(rd.unavailable()) > before:
        return None
    return {int(r["quest"]) for r in rows}


def _world(rd) -> dict:
    """The class quest rows, which of them something starts, and the reward
    spells a trainer sells: read once and kept.

    `started` is those class quests, plus a previous quest the class read does
    not hold when something starts it. When that second read cannot be made,
    every such previous quest counts as started for this call only.
    """
    with _LOCK:
        if _WORLD:
            return _WORLD
        quests = rd.rows(classquest.QUESTS_SQL, (), what="quest_template")
        ids = [int(r["id"]) for r in quests]
        started, trained = [], []
        if ids:
            h = holes(len(ids))
            started = rd.rows(
                STARTED_SQL.format(holes=h),
                tuple(ids) * 3,
                what="creature_queststarter",
            )
            spells = sorted(
                {int(r.get(k) or 0) for r in quests for k in ("reward", "display")}
                - {0}
            )
            if spells:
                trained = rd.rows(
                    classquest.TRAINED_SQL.format(spells=holes(len(spells))),
                    tuple(spells),
                    what="trainer_spell",
                )
        found_started = {int(r["quest"]) for r in started}
        outside = _outside_prevs(quests, set(ids))
        outside_started = _outside_started(rd, outside) if outside else set()
        found_started.update(outside if outside_started is None else outside_started)
        found = {
            "quests": quests,
            "started": found_started,
            "trained": trained,
        }
        if quests and outside_started is not None:
            _WORLD.update(found)
        return found


def fetch(ctx, name: str) -> dict | None:
    rd = ctx.read
    world = _world(rd)
    chars = rd.rows(CHAR_SQL, (name,), what="characters")
    if not chars:
        return None
    char = chars[0]
    guid = int(char["guid"])
    ids = [int(r["id"]) for r in world["quests"]]
    log, rewarded = [], []
    if ids:
        h = holes(len(ids))
        log = rd.rows(
            classquest.LOG_SQL.format(guids="%s", quests=h),
            (guid, *ids),
            what="character_queststatus",
        )
        rewarded = rd.rows(
            classquest.REWARDED_SQL.format(guids="%s", quests=h),
            (guid, *ids),
            what="character_queststatus_rewarded",
        )
    known = rd.rows(KNOWN_SQL, (guid,), what="character_spell")
    asks = rd.rows(ASK_SQL, (name, roster.ASK_DAYS), what="overseer_guild_ask")
    clock = rd.must("SELECT UNIX_TIMESTAMP() AS now_at")
    now_at = int(clock[0]["now_at"]) if clock else 0
    return dict(
        world,
        char=char,
        log=log,
        rewarded=rewarded,
        known=known,
        asks=asks,
        now_at=now_at,
    )


# --------------------------------------------------------------------- pure --


def book_of(quest_rows, started: set, trained_rows) -> classquest.Book:
    """classquest's Book, with retired quests (nothing starts them) left out.

    A quest is live when something starts it, or when its previous quest is
    live. A previous quest this class book does not hold is live only when
    something starts that previous quest. A child of a class quest that was
    itself retired is retired too, so a level 60 seat is not owed a reward
    nothing offers.
    """
    book = classquest.build(quest_rows, [], [], [], trained_rows)
    ids = set(book.quests)
    live = {
        qid
        for qid, q in book.quests.items()
        if qid in started or (q.prev and q.prev not in ids and q.prev in started)
    }
    growing = True
    while growing:
        growing = False
        for qid, q in book.quests.items():
            if qid not in live and q.prev in live:
                live.add(qid)
                growing = True
    keep = {qid: q for qid, q in book.quests.items() if qid in live}
    groups = {k: [q for q in v if q in keep] for k, v in book.groups.items()}
    return classquest.Book(keep, {k: v for k, v in groups.items() if v}, book.trained)


def blocked_quest(asks, now_at: int) -> int:
    """The quest the member's live class quest ask names, 0 when none."""
    run = next(iter(roster.ask_streaks(asks).values()), [])
    if not run or now_at - int(run[-1].get("at") or 0) > roster.ASK_LIVE_SECONDS:
        return 0
    head, _, tail = str(run[-1].get("target") or "").partition(":")
    return int(tail) if head == "quest" and tail.isdigit() else 0


def step_state(q, status: dict, done: set, blocked: int, level: int) -> str:
    if q.id in done:
        return "done"
    if q.id == blocked:
        return "blocked"
    if q.id in status:
        if status[q.id] == classquest.STATUS_COMPLETE:
            return "ready"
        if status[q.id] == classquest.STATUS_FAILED:
            return "failed"
        return "in progress"
    return "locked" if q.min_level > level else "open"


def _variant(book, rewards: list, race: int, status: dict, done: set):
    """The variant of a reward group this member follows: one already begun,
    else the lowest level one its race may take."""
    options = [book.quests[q] for q in rewards if book.quests[q].admits(race)]
    if not options:
        return None
    for q in options:
        if any(s in status or s in done for s in classquest.chain(book, q.id)):
            return q
    return min(options, key=lambda q: (q.min_level, q.id))


def _chain(book, key, last, learned: bool, look: tuple) -> dict:
    """One reward chain as the page draws it, oldest step first."""
    status, done, blocked, level = look
    steps = [book.quests[i] for i in classquest.chain(book, last.id)]
    return {
        "title": last.title,
        "done": learned,
        "opens": steps[0].min_level if steps else last.min_level,
        "steps": [
            {
                "id": q.id,
                "title": q.title,
                "level": q.min_level,
                "state": "done"
                if learned and q.id not in status
                else step_state(q, status, done, blocked, level),
            }
            for q in steps
        ],
    }


def _learned(key, rewards, known: set, done: set) -> bool:
    """classquest.has_reward's rule: the spell is known, or any quest that
    grants it was rewarded."""
    return any(s in known for s in key[1]) or any(q in done for q in rewards)


def race_groups(book, klass: int, race: int):
    """(key, reward quest ids) for each reward group of the class that a quest
    sold by no trainer offers and the race may take. A race that was not read
    (0) cannot be tested against a race mask, so it is owed every group."""
    for key, rewards in book.groups.items():
        if key[0] != klass or book.trained.intersection(key[1]):
            continue
        if race < 1 or any(book.quests[q].admits(race) for q in rewards):
            yield key, rewards


def chains(book, char: dict, status: dict, done: set, known: set, blocked: int) -> list:
    klass, race = int(char.get("class_id") or 0), int(char.get("race") or 0)
    look = (status, done, blocked, int(char.get("level") or 0))
    out = []
    for key, rewards in race_groups(book, klass, race):
        last = _variant(book, rewards, race, status, done)
        if last is not None:
            out.append(
                _chain(book, key, last, _learned(key, rewards, known, done), look)
            )
    out.sort(key=lambda c: (c["opens"], c["title"]))
    return without_prefixes(out)


def without_prefixes(found: list) -> list:
    """Drop a chain that is the opening of a longer one: two reward groups on
    one road (a pet's taming, then its training) are drawn once."""
    ids = [[s["id"] for s in c["steps"]] for c in found]
    keep = []
    for i, c in enumerate(found):
        mine = ids[i]
        if any(
            j != i and len(o) > len(mine) and o[: len(mine)] == mine
            for j, o in enumerate(ids)
        ):
            continue
        keep.append(c)
    return keep


def build(name: str, f: dict) -> dict:
    char = f["char"]
    book = book_of(f["quests"], f["started"], f["trained"])
    status = {int(r["quest"]): int(r["status"]) for r in f.get("log") or ()}
    done = {int(r["quest"]) for r in f.get("rewarded") or ()}
    known = {int(r["spell"]) for r in f.get("known") or ()}
    blocked = blocked_quest(f.get("asks") or [], int(f.get("now_at") or 0))
    found = chains(book, char, status, done, known, blocked)
    finished = sum(1 for c in found if c["done"])
    return {
        "name": name,
        "level": int(char.get("level") or 0),
        "class": _CLASS_NAMES.get(int(char.get("class_id") or 0), ""),
        "chains": found,
        "line": "%d of %d class quest chains done" % (finished, len(found)),
        "basis": (
            "The bridge's own class quest book: every reward chain of this class "
            "and race the world starts, and not the rewards a trainer sells."
        ),
    }


def classchain(query: dict, ctx) -> tuple[int, dict]:
    name = wanted_name(query)
    if not may_answer(ctx, name):
        return 404, dict(NOT_A_MEMBER)
    f = fetch(ctx, name)
    if f is None:
        return 404, dict(NOT_A_MEMBER)
    return 200, build(name, f)


ROUTES = {"/api/v2/classchain": classchain}
