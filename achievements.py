"""Pure builder for the Chronicle: what the family has DONE.

The view was called Achievements until infra#2597 redesigned it; the tickets
below and several comments in this file still use the old name, and they are
about the same view. What the redesign changed here is that the WORDS on a
card are built in this module now - the kind, the hue it is drawn in, the body
line and the character's own line about it - rather than being assembled in
JavaScript where no test in this suite could reach them.

Every other tab answers a present-tense question - where are they, are they
all right, what are they wearing, what are they working on. This one answers
"what happened", as an achievement screen would: a dungeon run with its loot
and its deaths, a quest turned in with what it paid, a level reached, and the
handful of firsts that only ever happen once.

NOTHING HERE IS RECORDED AS AN ACHIEVEMENT. There is no table of them. Every
card is assembled after the fact from three tables the module already keeps:

  overseer_dungeon_run   one row per instance visit (leader, map, times)
  overseer_event         item_equip / item_loot / quest_complete /
                         quest_reward / level_up, de-duplicated per hour,
                         each stamped with the map it happened on
  overseer_death         one row per death, with map and killer

and loot is bound to a run by the only two facts they share: the run's map
and the run's time window. First equips and recorded pickups on the run's map
are shown as separate evidence. That rule is why this module exists as a pure
one - it is a judgement, and the judgement is what the tests reach.

BOSS KILLS ARE NOT RECORDED YET. The module emits no event when a boss dies,
so a run's bosses are INFERRED from its loot: Smite's Mighty Hammer means Mr.
Smite fell. That is honest as far as it goes and no further - a boss whose
drop nobody equipped or looted is "not confirmed", never "not killed" - and every card
says which it is. mod-overseer#159 asks the module for a `boss_kill` event
kind (subject_id = creature entry, subject_name = boss name); it slots
straight in, because infer_bosses reads those rows first and falls back to
loot only for bosses no event names.

Same seam rule as family, armory and questlog (infra#2597): the HTTP adapter
fetches rows and does nothing else. Which run an item belongs to, which boss
a drop proves, what counts as a first, and what order the timeline runs in
are all decided here.

THE mod-overseer TICKETS BELOW ARE IN THE MODULE'S OWN TRACKER, and are
spelled that way on purpose (infra#2597, just above, is this repository's).
The run coordinator that writes overseer_dungeon_run is C++ and lives over
there, so the epic that owns "what a run IS" does too. A bare #88 here is a
closed issue about an SNMP collector with nothing to do with any of this,
which is exactly the kind of confident wrong citation that stops the next
reader from going to look.

Tickets: mod-overseer#88 (the epic), mod-overseer#152, mod-overseer#159.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta, timezone

import places
from armory import QUALITY_NAMES, UNKNOWN_QUALITY, ItemBook, template_tooltip
from core import _ALLIANCE_RACES, _HORDE_RACES
from recap import LOOT_CAVEAT, first_equips, run_state, slots_for

# --- the vocabulary the module writes, and this reads --------------------
#
# Spelled once. overseer_event.kind is a free varchar; these are the values
# mod_overseer.cpp actually writes today, plus the two this page is designed
# to grow into the moment the module records them.
ITEM_EQUIP = "item_equip"
ITEM_LOOT = "item_loot"
QUEST_COMPLETE = "quest_complete"  # objectives done; the log says "complete"
QUEST_REWARD = "quest_reward"  # turned in; the reward was taken
LEVEL_UP = "level_up"
BOSS_KILL = "boss_kill"  # the module writes it; when absent, see infer_bosses
FLIGHT = "flight"  # not emitted yet - see first_flight

# Card kinds, in the order they win a tie on the same second. A run ends
# with a turn-in and a level-up in the same instant more often than seems
# likely; the run is the bigger fact, so it is read first.
RUN = "run"
FIRST = "first"
QUEST = "quest"
LEVEL = "level"
_KIND_ORDER = {RUN: 0, FIRST: 1, QUEST: 2, LEVEL: 3}

# A quest's chosen reward is not in the event (detail is empty), so it is
# read from the item_equip the same character makes straight afterwards -
# bots equip an upgrade the moment they hold it. Five minutes is generous;
# the observed gap is seconds.
CHOICE_WINDOW = timedelta(minutes=5)
# A level gained by a turn-in lands in the same second as the reward event or
# the one after; two minutes leaves room for a slow save.
LEVEL_WINDOW = timedelta(minutes=2)

# Levels that get a card of their own on the timeline. Every level_up is
# still in the payload - a run lists the ones inside it - but sixty small
# cards would bury the ten that matter, and the ten that matter are the
# round ones.
MILESTONE_LEVELS = frozenset({10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 70, 80})
# The firsts the page names by number: the first of the family to reach
# each of these gets a "First to N" card, in addition to the level card.
FIRST_LEVELS = (10, 20, 25, 30, 40, 50, 60, 70, 80)

# The instance maps this realm's family can reach, by map id, in the order
# their bosses are met. acore_world has no map table (that is DBC, client
# data) and no "which creatures are this dungeon's bosses" table either, so
# the boss LIST is frozen here; what each boss DROPS is read from
# creature_loot_template at fetch time and passed in, so the inference
# tracks the world database rather than anybody's memory of it. The last
# boss in a list is the one whose fall means the dungeon was cleared.
#
# Only Deadmines is filled in because only Deadmines has been run. Adding a
# dungeon is one entry here; the page needs nothing else.
DUNGEONS = {
    36: {
        "name": "The Deadmines",
        "bosses": [
            (644, "Rhahk'Zor"),
            (642, "Sneed's Shredder"),
            (643, "Sneed"),
            (1763, "Gilnid"),
            (646, "Mr. Smite"),
            (645, "Cookie"),
            (647, "Captain Greenskin"),
            (639, "Edwin VanCleef"),
        ],
    },
    43: {"name": "Wailing Caverns", "bosses": []},
    389: {"name": "Ragefire Chasm", "bosses": []},
    33: {"name": "Shadowfang Keep", "bosses": []},
    34: {"name": "The Stockade", "bosses": []},
    48: {"name": "Blackfathom Deeps", "bosses": []},
    90: {"name": "Gnomeregan", "bosses": []},
    47: {"name": "Razorfen Kraul", "bosses": []},
    189: {"name": "Scarlet Monastery", "bosses": []},
    129: {"name": "Razorfen Downs", "bosses": []},
    70: {"name": "Uldaman", "bosses": []},
    209: {"name": "Zul'Farrak", "bosses": []},
    349: {"name": "Maraudon", "bosses": []},
    109: {"name": "Sunken Temple", "bosses": []},
    230: {"name": "Blackrock Depths", "bosses": []},
    229: {"name": "Blackrock Spire", "bosses": []},
    289: {"name": "Scholomance", "bosses": []},
    329: {"name": "Stratholme", "bosses": []},
    429: {"name": "Dire Maul", "bosses": []},
}

# How the run was confirmed. The page draws these differently and says which.
BY_EVENT = "event"
BY_LOOT = "loot"

# Rare and up. A green can drop from any trash mob in the instance, so only
# a rare or better drop is evidence of WHICH creature died.
SIGNATURE_QUALITY = 3

# The timeline is capped; the firsts are not. A first is computed over every
# row handed in, so it stays a first however long the realm runs, and the
# timeline shows the newest of everything else.
MAX_CARDS = 200


# The same table by map id alone, for callers that want the names and not the
# boss lists. recap.py takes one of these rather than importing DUNGEONS and
# reaching into it, so the shape of an entry stays this module's business.
MAP_NAMES = {map_id: entry["name"] for map_id, entry in DUNGEONS.items()}


def dungeon_name(map_id: int) -> str:
    entry = DUNGEONS.get(map_id)
    return entry["name"] if entry else places.map_name(map_id)


def boss_creatures(map_id: int) -> list[int]:
    """Creature entries whose loot the adapter should fetch for this map."""
    entry = DUNGEONS.get(map_id)
    return [creature for creature, _ in entry["bosses"]] if entry else []


# --- time --------------------------------------------------------------------


def _iso(t: datetime | None) -> str | None:
    return None if t is None else t.strftime("%Y-%m-%dT%H:%M:%S")


def run_window(run: dict, now: datetime) -> tuple[datetime, datetime]:
    """When a run's loot may have dropped: started_at to ended_at, or to now.

    A run still marked active has no ended_at, and its loot is still landing
    - so its window runs to the moment of the read rather than to nothing.
    """
    end = run.get("ended_at") or now
    return run["started_at"], end


def in_run(run: dict, when: datetime, map_id: int, now: datetime) -> bool:
    """Whether something that happened at `when` on `map_id` belongs to a run.

    BOTH facts, always. Time alone would claim a quest turned in outside the
    instance while the run row was still open - overseer_dungeon_run is closed
    by a cold heartbeat, so a row can outlive the visit by two minutes and
    open before it by hours (id 18392 opened at 08:47 for a clear that ran
    15:16 to 16:01). Map alone would claim last week's Deadmines loot for
    today's run.
    """
    if map_id != run["map_id"]:
        return False
    start, end = run_window(run, now)
    return start <= when <= end


def death_scope(run_rows: list[dict]) -> tuple:
    """The part of overseer_death the run cards can use: (since, maps).

    A death counts only inside a run, on its map and in its window (in_run),
    so nothing older than the oldest run's start and nothing off the runs'
    maps can reach a card. The read is bounded by that, not by the whole
    history of the table (#795). No runs is (None, ()): no death can count,
    and the caller reads none.
    """
    starts = [r["started_at"] for r in run_rows if r.get("started_at") is not None]
    if not starts:
        return None, ()
    return min(starts), tuple(sorted({int(r["map_id"]) for r in run_rows}))


def _duration(start: datetime, end: datetime) -> str:
    seconds = max(0, int((end - start).total_seconds()))
    hours, rest = divmod(seconds, 3600)
    minutes = rest // 60
    if hours:
        return "%dh %02dm" % (hours, minutes)
    return "%dm" % minutes


# --- items ----------------------------------------------------------------------

# BOTH COLUMN SPELLINGS, READ IN ONE PLACE. These rows used to arrive with
# the world table's own names (name, Quality) and now arrive aliased, beside
# every other column a tooltip needs. Two readers rather than four call sites
# each guessing, so a fixture written against either spelling stays a true row
# and a widened query cannot quietly blank a name somewhere nobody looked.


def _item_quality(row: dict):
    return row.get("quality", row.get("Quality"))


def _item_name(row: dict) -> str | None:
    return row.get("item_name") or row.get("name")


def item_payload(
    entry: int, items: dict, icons: dict, book: ItemBook | None = None
) -> dict:
    """One item, as the page draws it: name in its quality colour, an icon
    when the frozen book knows one, and the lines its tooltip draws.

    `items` is entry -> item_template row; `icons` is displayid -> icon name
    from the frozen ItemBook. An entry the world database no longer knows (a
    custom item, a removed one) still renders, by entry, rather than
    vanishing from the loot list.

    BOTH COLUMN SPELLINGS ARE READ, the same tolerance recap.item_payload
    carries and for the same reason: this row used to arrive with the world
    table's own names (name, Quality, ItemLevel) and now arrives aliased
    alongside every other column a tooltip needs. A fixture written against
    either spelling is still a true row.

    `book` is an armory.ItemBook and is the only thing here a caller can be
    missing. Without it the item renders exactly as it did before, with a
    link out instead of a tooltip.
    """
    row = items.get(entry) or {}
    quality = _item_quality(row)
    displayid = row.get("displayid")
    return {
        "entry": entry,
        "name": _item_name(row) or ("item %d" % entry),
        "quality": quality,
        "quality_name": QUALITY_NAMES.get(quality, UNKNOWN_QUALITY)
        if quality is not None
        else UNKNOWN_QUALITY,
        "ilvl": row.get("item_level", row.get("ItemLevel")),
        "icon": icons.get(displayid) if displayid is not None else None,
        "wowhead": "https://www.wowhead.com/wotlk/item=%d" % entry,
        # Built from our own tables, never fetched from Wowhead's script.
        # recap.item_payload says why at length; the short version is that
        # this page already refuses to let a browser reach that CDN.
        # `entry` is handed over rather than read off the row, for the
        # reason recap.item_payload gives at length: the entry the caller
        # resolved is the one this page is drawing.
        "tooltip": (
            template_tooltip(dict(row, entry=entry), book)
            if book is not None and row
            else None
        ),
    }


def _loot_line(
    event: dict, items: dict, icons: dict, book: ItemBook | None = None
) -> dict:
    line = item_payload(int(event["subject_id"]), items, icons, book)
    line["who"] = event["character_name"]
    line["at"] = _iso(event["first_seen"])
    line["slot"] = event.get("detail") or ""
    line["item_guid"] = int(event.get("item_guid") or 0)
    return line


def _run_item_loot(
    inside: list[dict],
    items: dict,
    icons: dict,
    book: ItemBook | None = None,
) -> list[dict]:
    """Notable wearable items actually recorded as looted during this run."""
    out = []
    for event in inside:
        if event.get("kind") != ITEM_LOOT:
            continue
        entry = int(event["subject_id"])
        template = items.get(entry) or {}
        if not slots_for(template.get("inventory_type")):
            continue
        item = item_payload(entry, items, icons, book)
        source = (event.get("source") or "").strip()
        out.append(
            {
                "item": item,
                "who": event["character_name"],
                "at": _iso(event["first_seen"]),
                "source": source,
                "source_line": event.get("detail")
                or ("looted from " + source if source else "source not recorded"),
                "via": event.get("via") or "",
                "item_guid": int(event.get("item_guid") or 0),
            }
        )
    out.sort(key=lambda row: row["at"])
    return out


# --- bosses -------------------------------------------------------------------


def infer_bosses(
    map_id: int, loot_entries: set[int], boss_drops: dict, kill_events: list[dict]
) -> dict:
    """Which of a dungeon's bosses fell, and how anyone knows.

    `boss_drops` is creature entry -> set of item entries that creature drops
    (rare and up), from creature_loot_template. `kill_events` are boss_kill
    rows for this run, if the module ever writes them; they win over loot.

    Returns {"known": [...], "unconfirmed": [...], "final": bool, "how": str}
    where `how` is BY_EVENT when at least one kill event was seen, else
    BY_LOOT - so the page can say "inferred from loot" rather than let a list
    of four names read as a list of four kills.
    """
    entry = DUNGEONS.get(map_id) or {"bosses": []}
    killed = {int(e["subject_id"]) for e in kill_events}
    known, unconfirmed = [], []
    for creature, name in entry["bosses"]:
        if creature in killed:
            known.append({"entry": creature, "name": name, "how": BY_EVENT})
        elif loot_entries & set(boss_drops.get(creature, ())):
            known.append({"entry": creature, "name": name, "how": BY_LOOT})
        else:
            unconfirmed.append({"entry": creature, "name": name})
    bosses = entry["bosses"]
    final = bool(bosses) and any(b["entry"] == bosses[-1][0] for b in known)
    return {
        "known": known,
        "unconfirmed": unconfirmed,
        "final": final,
        "how": BY_EVENT if kill_events else BY_LOOT,
        "total": len(bosses),
    }


# --- runs -------------------------------------------------------------------------


def _run_loot(
    inside: list[dict],
    items: dict,
    icons: dict,
    first_worn: dict,
    book: ItemBook | None = None,
) -> list[dict]:
    """The run's loot: gear FIRST worn inside it, not gear worn during it.

    THIS FILTER IS THE FIX FOR A CARD THAT SHIPPED WRONG. `inside` is already
    narrowed to the run's map and window, and that used to be the whole rule,
    which made this list "everything the party had on while they were in
    there". The card for the Wailing Caverns run of 2026-09-05 read LOOT 9 and
    two of the nine were from that run. recap.py's header has the mechanism
    and the measurements.

    `first_worn` is recap.first_equips over the WHOLE event history, so a row
    survives only if it is the earliest the record has ever seen that
    character in that item. The rule lives over there because the live recap,
    the Armory's provenance line and this card must not be able to disagree
    about what counts as loot.
    """
    loot = []
    for event in inside:
        if event["kind"] != ITEM_EQUIP:
            continue
        first = first_worn.get((event["character_name"], int(event["subject_id"])))
        # Compared by time rather than by identity: the caller is free to hand
        # in a filtered copy of the rows, and a rule that quietly depended on
        # getting the same dict objects back would fail silently if it did.
        if first is None or first["first_seen"] != event["first_seen"]:
            continue
        loot.append(_loot_line(event, items, icons, book))
    loot.sort(key=lambda line: line["at"])
    return loot


def _run_levels(inside: list[dict]) -> list[dict]:
    return [
        {
            "who": e["character_name"],
            "level": int(e["level"]),
            "at": _iso(e["first_seen"]),
        }
        for e in inside
        if e["kind"] == LEVEL_UP
    ]


def _run_quests(inside: list[dict]) -> list[dict]:
    return [
        {
            "who": e["character_name"],
            "quest": int(e["subject_id"]),
            "title": e["subject_name"],
            "turned_in": e["kind"] == QUEST_REWARD,
            "at": _iso(e["first_seen"]),
        }
        for e in inside
        if e["kind"] in (QUEST_COMPLETE, QUEST_REWARD)
    ]


def _run_deaths(died: list[dict]) -> list[dict]:
    return [
        {
            "who": d["character_name"],
            "killer": d.get("killer_name") or "",
            "at": _iso(d["created_at"]),
        }
        for d in died
    ]


def _who_was_there(run: dict, inside: list[dict], died: list[dict]) -> set:
    """Anyone the tables place inside the instance during the window, plus the
    leader the run row names.

    A member who neither looted nor died nor levelled inside is invisible to
    this, which is the honest answer and why the card says "seen", not
    "present".
    """
    present = {run["leader_name"]}
    present.update(e["character_name"] for e in inside)
    present.update(d["character_name"] for d in died)
    return present


def _activity_span(inside: list[dict], died: list[dict]) -> tuple:
    """When anything actually happened, as against when the row was open.

    The run row's span is when the module THOUGHT they were inside. For 18392
    the two are seven hours and twenty minutes apart, and this one is what a
    person means by "how long did it take".
    """
    moments = [e["first_seen"] for e in inside] + [d["created_at"] for d in died]
    if not moments:
        return None, None
    return min(moments), max(moments)


def _all_together(roster: list[str], present: set) -> bool:
    """Whether the WHOLE family was inside, which is a first worth a card.

    An empty roster is not "everybody", which a bare subset test would call
    true and then award a first to nobody.
    """
    return bool(roster) and set(roster) <= present


def _run_active_duration(active_from, active_to) -> str | None:
    return _duration(active_from, active_to) if active_from else None


def _run_members(roster: list[str], present: set) -> list[str]:
    """The roster in its own order first, then anyone else who was inside.

    Roster order is seniority (bonds.speaking_order), the same order the
    Family tab draws; sorting the whole set by name instead would put a
    passing stranger between two members of the family.
    """
    return [n for n in roster if n in present] + sorted(present - set(roster))


def _gained(loot: list, bosses: dict, levels: list, quests: list) -> bool:
    """Whether the visit produced anything at all.

    A visit that gained nothing - a death at the door, a look inside - is an
    ATTEMPT, and the card says so. Calling a four-minute wipe a "run" would
    put it on the same footing as the forty-six minutes that took four
    bosses, and the first of these is not the first dungeon run.
    """
    return bool(loot or bosses["known"] or levels or quests)


def _run_state(run: dict) -> str:
    """What the row says it is, and what it must be when the row says nothing.

    THE RULE MOVED TO recap.run_state AND THIS DELEGATES. It was written out
    twice, and the copies disagreed about a row with a NULL state and no
    ended_at: this file called it active, the recap called it ended. Both are
    drawn on the Chronicle, so the tab could say "no dungeon run is open right
    now" directly above a card for that row saying they were still inside.
    """
    return run_state(run)


def _card_moment(run: dict, active_to: datetime | None, start: datetime) -> datetime:
    """Where the run sits on the timeline.

    Its END, not its start: a card that appears when the party walked in
    would sort above everything that happened during the run it describes.
    Falls back to the last thing that happened, then to the start, so a run
    still open is still placed.
    """
    return run.get("ended_at") or active_to or start


def assemble_run(
    run: dict,
    events: list[dict],
    deaths: list[dict],
    items: dict,
    icons: dict,
    boss_drops: dict,
    roster: list[str],
    now: datetime,
    first_worn: dict | None = None,
    book: ItemBook | None = None,
) -> dict:
    """One dungeon run, with everything that happened inside it.

    `events` and `deaths` are the WHOLE tables (or the fetched horizon); the
    binding to this run is done here, by in_run, so the rule lives in one
    place and the tests can hand in a stray row and watch it stay out. What
    each section of the card is made of lives in the helpers above, so this
    reads as the shape of a card rather than as five list comprehensions.
    """
    start, end = run_window(run, now)
    inside = [e for e in events if in_run(run, e["first_seen"], int(e["map"]), now)]
    died = [d for d in deaths if in_run(run, d["created_at"], int(d["map"]), now)]
    map_id = int(run["map_id"])
    loot = _run_loot(
        inside,
        items,
        icons,
        first_worn if first_worn is not None else first_equips(events),
        book,
    )
    drops = _run_item_loot(inside, items, icons, book)
    drops_by_guid = {row["item_guid"]: row for row in drops if row["item_guid"]}
    for item in loot:
        dropped = drops_by_guid.get(int(item.get("item_guid") or 0))
        if dropped:
            item["loot_source"] = dropped["source"]
            item["loot_via"] = dropped["via"]
    levels = _run_levels(inside)
    quests = _run_quests(inside)
    bosses = infer_bosses(
        map_id,
        {line["entry"] for line in loot} | {int(row["item"]["entry"]) for row in drops},
        boss_drops,
        [e for e in inside if e["kind"] == BOSS_KILL],
    )
    present = _who_was_there(run, inside, died)
    active_from, active_to = _activity_span(inside, died)
    gained = _gained(loot, bosses, levels, quests)
    name = dungeon_name(map_id)
    return {
        "kind": RUN,
        "id": int(run["id"]),
        "at": _iso(_card_moment(run, active_to, start)),
        "title": "%s: %s" % ("Dungeon run" if gained else "Dungeon attempt", name),
        "gained": gained,
        "map_id": map_id,
        "dungeon": name,
        "leader": run["leader_name"],
        "state": _run_state(run),
        "started_at": _iso(start),
        "ended_at": _iso(run.get("ended_at")),
        "duration": _duration(start, end),
        "active_from": _iso(active_from),
        "active_to": _iso(active_to),
        "active_duration": _run_active_duration(active_from, active_to),
        "ended_reason": run.get("ended_reason") or "",
        "members": _run_members(roster, present),
        "all_together": _all_together(roster, present),
        "bosses": bosses,
        "cleared": bosses["final"],
        "deaths": _run_deaths(died),
        "loot": loot,
        "item_loot": drops,
        # Printed under the loot list by the page. The count in the header and
        # the rows in the list are now the same rows, and this says what those
        # rows do and do not prove.
        "loot_caveat": LOOT_CAVEAT,
        "level_ups": levels,
        "quests": quests,
    }


def _index_by_map(
    rows: list[dict], time_key: str
) -> dict[int, tuple[list[datetime], list, bool]]:
    """Group rows by int(map) into sorted (timestamps, items, was_sorted) buckets.

    Already-sorted buckets store rows directly so `_slice_window` returns a
    plain slice. Unsorted buckets sort `(ts, orig_idx, row)` and store
    `(orig_idx, row)` so matched slices restore exact input order.
    """
    grouped: dict[int, list[tuple[datetime, int, dict]]] = {}
    sorted_flags: dict[int, bool] = {}
    last_ts: dict[int, datetime] = {}
    for idx, row in enumerate(rows):
        mid = int(row["map"])
        ts = row[time_key]
        bucket = grouped.get(mid)
        if bucket is None:
            grouped[mid] = [(ts, idx, row)]
            sorted_flags[mid] = True
            last_ts[mid] = ts
        else:
            if sorted_flags[mid] and ts < last_ts[mid]:
                sorted_flags[mid] = False
            last_ts[mid] = ts
            bucket.append((ts, idx, row))
    index: dict[int, tuple[list[datetime], list, bool]] = {}
    for mid, entries in grouped.items():
        if sorted_flags[mid]:
            index[mid] = (
                [ts for ts, _, _ in entries],
                [row for _, _, row in entries],
                True,
            )
        else:
            entries.sort(key=lambda item: (item[0], item[1]))
            index[mid] = (
                [ts for ts, _, _ in entries],
                [(orig_idx, row) for _, orig_idx, row in entries],
                False,
            )
    return index


def _slice_window(
    bucket: tuple[list[datetime], list, bool] | None,
    start: datetime,
    end: datetime,
) -> list[dict]:
    """Return rows from a per-map bucket within inclusive `start <= ts <= end`."""
    if not bucket or start > end:
        return []
    timestamps, items, was_sorted = bucket
    lo = bisect_left(timestamps, start)
    hi = bisect_right(timestamps, end, lo)
    if lo >= hi:
        return []
    if was_sorted:
        return items[lo:hi]
    matched = sorted(items[lo:hi], key=lambda item: item[0])
    return [row for _, row in matched]


def assemble_runs(
    run_rows: list[dict],
    events: list[dict],
    death_rows: list[dict],
    items: dict,
    icons: dict,
    boss_drops: dict,
    roster: list[str],
    now: datetime,
    first_worn: dict | None = None,
    book: ItemBook | None = None,
) -> list[dict]:
    """Assemble every run card using pre-indexed per-map event and death windows."""
    if not run_rows:
        return []
    worn = first_worn if first_worn is not None else first_equips(events)
    events_by_map = _index_by_map(events, "first_seen")
    deaths_by_map = _index_by_map(death_rows, "created_at")
    runs = []
    for run in run_rows:
        start, end = run_window(run, now)
        map_id = int(run["map_id"])
        run_events = _slice_window(events_by_map.get(map_id), start, end)
        run_deaths = _slice_window(deaths_by_map.get(map_id), start, end)
        runs.append(
            assemble_run(
                run,
                run_events,
                run_deaths,
                items,
                icons,
                boss_drops,
                roster,
                now,
                worn,
                book,
            )
        )
    return runs


# --- quests --------------------------------------------------------------------------


def _after(
    events: list[dict], who: str, kind: str, since: datetime, window: timedelta
) -> list[dict]:
    return [
        e
        for e in events
        if e["character_name"] == who
        and e["kind"] == kind
        and since <= e["first_seen"] <= since + window
    ]


def _index_quest_events(
    events: list[dict],
) -> dict[tuple[str, str], tuple[list[datetime], list[dict]]]:
    """Group ITEM_EQUIP and LEVEL_UP events by (character, kind), sorted by first_seen."""
    grouped: dict[tuple[str, str], list[dict]] = {}
    for e in events:
        kind = e["kind"]
        if kind != ITEM_EQUIP and kind != LEVEL_UP:
            continue
        key = (e["character_name"], kind)
        bucket = grouped.get(key)
        if bucket is None:
            grouped[key] = [e]
        else:
            bucket.append(e)
    index: dict[tuple[str, str], tuple[list[datetime], list[dict]]] = {}
    for key, rows in grouped.items():
        rows.sort(key=lambda e: e["first_seen"])
        index[key] = ([e["first_seen"] for e in rows], rows)
    return index


def _after_indexed(
    event_index: dict[tuple[str, str], tuple[list[datetime], list[dict]]],
    who: str,
    kind: str,
    since: datetime,
    window: timedelta,
) -> list[dict]:
    bucket = event_index.get((who, kind))
    if not bucket:
        return []
    timestamps, rows = bucket
    lo = bisect_left(timestamps, since)
    hi = bisect_right(timestamps, since + window, lo)
    return rows[lo:hi]


def assemble_quest(
    event: dict,
    events: list[dict],
    quest_rewards: dict,
    items: dict,
    icons: dict,
    book: ItemBook | None = None,
    *,
    _event_index: dict[tuple[str, str], tuple[list[datetime], list[dict]]]
    | None = None,
) -> dict:
    """One turn-in: who, what it paid, and whether it was the level.

    `quest_rewards` is quest id -> {"items": [(entry, count)], "choices":
    [entry]} from quest_template. The fixed rewards are certain; the CHOSEN
    reward is not recorded anywhere, so it is the first item_equip by the
    same character within CHOICE_WINDOW whose entry is one of the choices -
    and when no such equip exists the card says the choice is unknown rather
    than guessing at one.
    """
    who = event["character_name"]
    qid = int(event["subject_id"])
    template = quest_rewards.get(qid) or {"items": [], "choices": []}
    at = event["first_seen"]
    rewards = []
    for entry, count in template["items"]:
        line = item_payload(int(entry), items, icons, book)
        line["count"] = int(count or 1)
        line["chosen"] = False
        rewards.append(line)
    chosen = None
    if template["choices"]:
        choices = {int(c) for c in template["choices"]}
        equips = (
            _after_indexed(_event_index, who, ITEM_EQUIP, at, CHOICE_WINDOW)
            if _event_index is not None
            else sorted(
                _after(events, who, ITEM_EQUIP, at, CHOICE_WINDOW),
                key=lambda e: e["first_seen"],
            )
        )
        for equip in equips:
            if int(equip["subject_id"]) in choices:
                chosen = item_payload(int(equip["subject_id"]), items, icons, book)
                chosen["count"] = 1
                chosen["chosen"] = True
                rewards.append(chosen)
                break
    gained = (
        _after_indexed(_event_index, who, LEVEL_UP, at, LEVEL_WINDOW)
        if _event_index is not None
        else _after(events, who, LEVEL_UP, at, LEVEL_WINDOW)
    )
    turned_in = event["kind"] == QUEST_REWARD
    return {
        "kind": QUEST,
        "id": "%s:%d:%s" % (who, qid, _iso(at)),
        "at": _iso(at),
        "title": "Quest: %s" % (event.get("subject_name") or ("quest %d" % qid)),
        "quest_name": event.get("subject_name") or ("quest %d" % qid),
        "quest": qid,
        "who": who,
        "level": int(event.get("level") or 0),
        "turned_in": turned_in,
        "rewards": rewards,
        "choice_unknown": bool(template["choices"]) and chosen is None,
        "level_gained": max((int(e["level"]) for e in gained), default=None),
        "map_id": int(event.get("map") or 0),
    }


def quest_cards(
    events: list[dict],
    quest_rewards: dict,
    items: dict,
    icons: dict,
    book: ItemBook | None = None,
) -> list[dict]:
    """A card per turn-in, and one per completion that was never turned in.

    quest_complete fires when the objectives are done and quest_reward when
    the reward is taken; the second is the achievement, so a quest with both
    gets one card, from the reward. A completion with no reward event for the
    same character and quest is still a thing that happened - the card just
    says "objectives done" instead of "turned in".
    """
    rewarded = {
        (e["character_name"], int(e["subject_id"]))
        for e in events
        if e["kind"] == QUEST_REWARD
    }
    event_index = _index_quest_events(events)
    cards = []
    for e in events:
        if e["kind"] == QUEST_REWARD:
            cards.append(
                assemble_quest(
                    e,
                    events,
                    quest_rewards,
                    items,
                    icons,
                    book,
                    _event_index=event_index,
                )
            )
        elif e["kind"] == QUEST_COMPLETE:
            if (e["character_name"], int(e["subject_id"])) not in rewarded:
                cards.append(
                    assemble_quest(
                        e,
                        events,
                        quest_rewards,
                        items,
                        icons,
                        book,
                        _event_index=event_index,
                    )
                )
    return cards


# --- levels ---------------------------------------------------------------------------


def level_cards(events: list[dict]) -> list[dict]:
    cards = []
    for e in events:
        if e["kind"] != LEVEL_UP:
            continue
        level = int(e["level"])
        cards.append(
            {
                "kind": LEVEL,
                "id": "%s:%d" % (e["character_name"], level),
                "at": _iso(e["first_seen"]),
                "title": "Level %d!" % level,
                "who": e["character_name"],
                "level": level,
                "milestone": level in MILESTONE_LEVELS,
                "map_id": int(e.get("map") or 0),
            }
        )
    return cards


# --- firsts ---------------------------------------------------------------------------


def _first_card(key: str, title: str, at: str | None, who, detail: str) -> dict:
    return {
        "kind": FIRST,
        "id": "first:" + key,
        "key": key,
        "at": at,
        "title": title,
        "who": who,
        "detail": detail,
    }


def _earliest(rows, key):
    """The earliest row by `key`, or None. THE rule every first is built on.

    min() rather than sorted()[0] because the answer is one row, and because
    naming it here is what stops one of the firsts below quietly becoming
    "the last one" during an edit.
    """
    rows = [r for r in rows if r[key] is not None]
    return min(rows, key=lambda r: r[key]) if rows else None


def _run_firsts(runs: list[dict], roster: list[str]) -> list[dict]:
    """The three firsts that are facts about a RUN rather than about a row."""
    firsts = []
    first_run = _earliest([r for r in runs if r["gained"]], "active_from")
    if first_run:
        firsts.append(
            _first_card(
                "dungeon_run",
                "First dungeon run",
                first_run["active_from"],
                first_run["members"],
                "%s, led by %s" % (first_run["dungeon"], first_run["leader"]),
            )
        )
    cleared = _earliest([r for r in runs if r["cleared"]], "at")
    if cleared:
        firsts.append(
            _first_card(
                "dungeon_clear",
                "First dungeon clear",
                cleared["at"],
                cleared["members"],
                "%s: the final boss fell" % cleared["dungeon"],
            )
        )
    together = _earliest([r for r in runs if r["all_together"]], "at")
    if together:
        firsts.append(
            _first_card(
                "all_together",
                "All %d in one instance" % len(roster),
                together["at"],
                together["members"],
                "%s, the whole family inside at once" % together["dungeon"],
            )
        )
    return firsts


def _quality_firsts(events: list[dict], items: dict) -> list[dict]:
    """First rare, first epic: the earliest equip of that quality OR BETTER.

    Or better, because an epic equipped before any rare still means the day
    they first wore something rare has passed - a first that could be missed
    by an exact-quality test is a first that never appears at all.
    """
    firsts = []
    equips = [e for e in events if e["kind"] == ITEM_EQUIP]
    for quality, key, title in (
        (3, "rare_item", "First rare item"),
        (4, "epic_item", "First epic item"),
    ):
        good = [
            e
            for e in equips
            if (_item_quality(items.get(int(e["subject_id"])) or {}) or -1) >= quality
        ]
        hit = _earliest(good, "first_seen")
        if hit:
            firsts.append(
                _first_card(
                    key,
                    title,
                    _iso(hit["first_seen"]),
                    hit["character_name"],
                    _item_name(items[int(hit["subject_id"])]),
                )
            )
    return firsts


def _level_firsts(events: list[dict]) -> list[dict]:
    """First of the family to reach each round level."""
    ups = sorted(
        (e for e in events if e["kind"] == LEVEL_UP), key=lambda e: e["first_seen"]
    )
    firsts = []
    for level in FIRST_LEVELS:
        hit = next((e for e in ups if int(e["level"]) >= level), None)
        if hit:
            firsts.append(
                _first_card(
                    "level_%d" % level,
                    "First to level %d" % level,
                    _iso(hit["first_seen"]),
                    hit["character_name"],
                    "%s reached %d" % (hit["character_name"], int(hit["level"])),
                )
            )
    return firsts


def _flight_first(events: list[dict]) -> list[dict]:
    """Waits for an event kind the module does not write yet, and says nothing
    until it does rather than inventing one from a zone change."""
    hit = _earliest([e for e in events if e["kind"] == FLIGHT], "first_seen")
    if not hit:
        return []
    return [
        _first_card(
            "flight",
            "First flight",
            _iso(hit["first_seen"]),
            hit["character_name"],
            hit.get("subject_name") or hit.get("detail") or "",
        )
    ]


def first_cards(
    runs: list[dict], events: list[dict], items: dict, roster: list[str]
) -> list[dict]:
    """The things that only happen once, each found from the whole history.

    `runs` are assembled run cards (assemble_run output), oldest or newest,
    the order does not matter here. Every first is the EARLIEST qualifying
    row, so the list is stable however many rows arrive after it - which is
    why each group above goes through _earliest rather than through its own
    sort.
    """
    return (
        _run_firsts(runs, roster)
        + _quality_firsts(events, items)
        + _level_firsts(events)
        + _flight_first(events)
    )


# --- reading the world tables --------------------------------------------------
#
# Two row-to-dict helpers, here rather than in the adapter, because which
# column carries a boss's drop and how many reward slots a quest has are
# facts about acore_world's spellings - decisions, and testable ones.

REWARD_SLOTS = 4
CHOICE_SLOTS = 6


def quest_rewards_from_rows(rows: list[dict]) -> dict:
    """quest_template rows -> quest id -> {"items": [(entry, count)], "choices": [entry]}."""
    out = {}
    for row in rows:
        fixed = []
        for i in range(1, REWARD_SLOTS + 1):
            entry = int(row.get("RewardItem%d" % i) or 0)
            if entry:
                fixed.append((entry, int(row.get("RewardAmount%d" % i) or 1)))
        choices = [
            int(row.get("RewardChoiceItemID%d" % i) or 0)
            for i in range(1, CHOICE_SLOTS + 1)
        ]
        out[int(row["ID"])] = {"items": fixed, "choices": [c for c in choices if c]}
    return out


def boss_drops_from_rows(rows: list[dict]) -> dict:
    """(creature entry, item entry) rows -> creature entry -> set of item entries."""
    out: dict[int, set[int]] = {}
    for row in rows:
        out.setdefault(int(row["creature"]), set()).add(int(row["item"]))
    return out


def wanted_entries(
    event_rows: list[dict], quest_rewards: dict, boss_drops: dict
) -> list[int]:
    """Every item entry the cards may name, so the adapter fetches them in one query."""
    entries = {
        int(e["subject_id"]) for e in event_rows if e["kind"] in (ITEM_EQUIP, ITEM_LOOT)
    }
    for reward in quest_rewards.values():
        entries.update(entry for entry, _ in reward["items"])
        entries.update(reward["choices"])
    for drops in boss_drops.values():
        entries.update(drops)
    return sorted(entries)


def wanted_quests(event_rows: list[dict]) -> list[int]:
    return sorted(
        {
            int(e["subject_id"])
            for e in event_rows
            if e["kind"] in (QUEST_COMPLETE, QUEST_REWARD)
        }
    )


def wanted_bosses(run_rows: list[dict]) -> list[int]:
    creatures: set[int] = set()
    for run in run_rows:
        creatures.update(boss_creatures(int(run["map_id"])))
    return sorted(creatures)


# --- the Chronicle's card furniture (infra#2597) -----------------------------------------
#
# A card is drawn as a date, a KIND in a hue, a title, a muted body, and the
# line the character gets to say about it. All five are judgement and all five
# live here. They used to be assembled in the page - "led by X, 21m in the
# instance" was three JavaScript ternaries - which meant the sentence a reader
# saw was written somewhere no test in this suite could reach.
#
# THE HUE IS A TOKEN NAME, NEVER A COLOUR. index.html owns what --cyan looks
# like and it owns it twice, once per theme; a hex chosen here would be mixed
# for one ground and wrong on the other.

# The word each kind is announced by. Status words, in the mono face.
KIND_WORDS = {RUN: "DUNGEON RUN", QUEST: "QUEST", LEVEL: "LEVEL", FIRST: "FIRST"}
# A run nobody got anything out of is not a run, and calling it one flatters
# the family. It gets its own word and its own quiet hue.
ATTEMPT_WORD = "ATTEMPT"
ATTEMPT_HUE = "muted"
KIND_HUES = {RUN: "cyan", QUEST: "green", LEVEL: "amber", FIRST: "vermilion"}


def card_word(card: dict) -> str:
    """The kind, as the word the page prints."""
    if card["kind"] == RUN and not card.get("gained"):
        return ATTEMPT_WORD
    return KIND_WORDS.get(card["kind"], card["kind"].upper())


def card_hue(card: dict) -> str:
    """The token name the kind is drawn in."""
    if card["kind"] == RUN and not card.get("gained"):
        return ATTEMPT_HUE
    return KIND_HUES.get(card["kind"], "muted")


def _run_body(card: dict) -> str:
    """How long they were in there, and who took them.

    The run ROW and the time anything actually happened are two different
    spans, and the difference matters: a row left open by a crash says three
    hours while the family was inside for twenty minutes. Both are reported
    when they disagree, and only the honest one when they do not.
    """
    fight = card.get("active_duration") or card["duration"]
    if card.get("active_duration") and card["duration"] != card["active_duration"]:
        fight = "%s in the instance (the run row stayed open %s)" % (
            card["active_duration"],
            card["duration"],
        )
    elif card.get("active_duration"):
        fight = "%s in the instance" % card["active_duration"]
    body = "led by %s, %s" % (card["leader"], fight)
    if card.get("state") == "active":
        body += ", still inside"
    return body


def card_body(card: dict) -> str:
    """The muted line under the title: who, and how it went."""
    kind = card["kind"]
    if kind == RUN:
        return _run_body(card)
    if kind == QUEST:
        return "%s %s at level %d" % (
            card["who"],
            "turned it in" if card["turned_in"] else "finished the objectives",
            card["level"],
        )
    if kind == LEVEL:
        return str(card["who"])
    if kind == FIRST:
        who = card["who"]
        who = ", ".join(who) if isinstance(who, list) else str(who)
        return who + (": " + card["detail"] if card.get("detail") else "")
    return ""


def _first_name(who) -> str:
    if isinstance(who, list):
        return str(who[0]) if who else ""
    return str(who or "")


def card_line(card: dict) -> dict | None:
    """The line the character gets to say about it, or None.

    SHORT, PRESENT TENSE, AND TIED TO A FACT ON THE CARD. Everyone in this
    family talks the same way - bonds.py says so, and says why - so these are
    written in that register rather than in five. Every one of them names
    something the row actually contains: the dungeon, the level, the deed.
    Nothing here invents an event; it only says the one on the card out loud.

    A card with nobody to attribute a line to gets None, and the page draws
    nothing. An unattributed quote is the worst of both: it reads as a voice
    and belongs to no one.
    """
    kind = card["kind"]
    if kind == RUN:
        where = card["dungeon"]
        if card.get("gained"):
            if card.get("cleared"):
                return {"who": card["leader"], "text": "We finished %s." % where}
            return {
                "who": card["leader"],
                "text": "We got into %s, and we got out again." % where,
            }
        if card.get("deaths"):
            return {"who": card["deaths"][0]["who"], "text": "%s put me down." % where}
        return {
            "who": card["leader"],
            "text": "We walked into %s and nothing came of it." % where,
        }
    if kind == QUEST:
        if card["turned_in"]:
            return {
                "who": card["who"],
                "text": "I gave it back. That is one less thing.",
            }
        return {
            "who": card["who"],
            "text": "The work is done. The walking back is not.",
        }
    if kind == LEVEL:
        return {"who": card["who"], "text": "%d now." % card["level"]}
    if kind == FIRST:
        who = _first_name(card["who"])
        if not who:
            return None
        return {"who": who, "text": "Nobody in the family had done that before."}
    return None


def dress(card: dict) -> dict:
    """One card, with the four things the page is not allowed to decide."""
    card["word"] = card_word(card)
    card["hue"] = card_hue(card)
    card["body"] = card_body(card)
    card["line"] = card_line(card)
    return card


def strip(
    visits: int, runs: int, attempts: int, firsts: int, boss_kills_recorded: bool
) -> list[dict]:
    """The stat strip over the timeline: five counted things, in mono.

    The last tile is not a count and is the most useful one on the strip. Boss
    kills are INFERRED from loot somebody equipped, because the module does not
    write boss_kill events yet, and a strip that quietly showed a number would
    be presenting a guess as a measurement. The day those events arrive the
    tile turns into the word RECORDED on its own.
    """
    return [
        {"label": "RUNS", "value": str(runs)},
        {"label": "ATTEMPTS", "value": str(attempts)},
        {"label": "VISITS", "value": str(visits)},
        {"label": "FIRSTS", "value": str(firsts)},
        {
            "label": "BOSS KILLS",
            "value": "RECORDED" if boss_kills_recorded else "INFERRED",
        },
    ]


def provenance(boss_kills_recorded: bool) -> str:
    """What the reader has to know to read the strip honestly. Empty when nothing does."""
    if boss_kills_recorded:
        return ""
    return (
        "Boss kills are not recorded yet. Where this page names a boss it "
        "inferred one from a drop somebody equipped, so a boss it does not "
        "name may well have fallen."
    )


# --- the timeline -----------------------------------------------------------------------


def sort_key(card: dict) -> tuple:
    """Newest first; on the same second, the bigger kind of fact first."""
    return (card["at"] or "", -_KIND_ORDER.get(card["kind"], 9))


def timeline(cards: list[dict]) -> list[dict]:
    """Newest first, capped, with the undated (never) dropped."""
    dated = [c for c in cards if c["at"]]
    dated.sort(key=sort_key, reverse=True)
    return dated[:MAX_CARDS]


# --- the story (both families) ------------------------------------------------
#
# THE CARDS ABOVE ARE ONE PER CHARACTER PER EVENT, and that is the right shape
# for evidence and the wrong one for reading. Three of them turning in the same
# two quests in the same minute was six near-identical cards, and the operator
# asked what the page was for. The story tells the same rows as sentences: a
# run keeps its whole card, because a run is the richest thing on the page, and
# everything else that happened TOGETHER is said once, naming everyone in it.
#
# "TOGETHER" IS A WINDOW, NOT A GUESS. Events of one kind whose stamps sit
# within STORY_WINDOW of the one before are one moment; a gap longer than that
# starts a new sentence. The window bounds the GAP, not the moment: a party
# handing in quests every few minutes stays one sentence however long the
# round takes. Ten minutes of silence is longer than a turn-in walk for a
# party that shares its quests, and short enough that two separate trips
# are never merged.

STORY_WINDOW = timedelta(minutes=10)
# The most entries a chapter carries. The page shows them a day at a time.
STORY_LIMIT = 150
# How many quest names one sentence lists before it counts the rest.
STORY_QUESTS = 4

ALLIANCE = "Alliance"
HORDE = "Horde"

_QUEST_DONE = "quest_done"


def names_phrase(names: list[str]) -> str:
    """ "Og", "Og and Bork", "Grog, Og and Bork"."""
    names = [str(n) for n in names]
    if len(names) <= 1:
        return names[0] if names else ""
    return ", ".join(names[:-1]) + " and " + names[-1]


def _quests_phrase(titles: list[str]) -> str:
    if len(titles) <= STORY_QUESTS:
        return names_phrase(titles)
    rest = len(titles) - (STORY_QUESTS - 1)
    return ", ".join(titles[: STORY_QUESTS - 1]) + " and %d more" % rest


def faction_of(race_ids) -> str:
    """ALLIANCE or HORDE when every race agrees, "" when they do not or none
    are known. A family is one faction by construction (the game will not
    group across it), so a mixed answer is a data problem and is left blank
    rather than guessed."""
    races = {int(r) for r in race_ids if r is not None}
    if races and races <= _ALLIANCE_RACES:
        return ALLIANCE
    if races and races <= _HORDE_RACES:
        return HORDE
    return ""


def chapter_heading(family_name: str, faction: str) -> str:
    """ "Grug's family, Alliance". The family key is its head's name."""
    who = "%s's family" % family_name if family_name else "The family"
    return who + (", " + faction if faction else "")


def _clusters(items: list[dict]) -> list[list[dict]]:
    """Items of ONE kind, oldest first, chained into moments by STORY_WINDOW."""
    out: list[list[dict]] = []
    for item in sorted(items, key=lambda i: i["at"]):
        if out and item["at"] - out[-1][-1]["at"] <= STORY_WINDOW:
            out[-1].append(item)
        else:
            out.append([item])
    return out


def _order_by_roster(names, roster: list[str]) -> list[str]:
    place = {name: i for i, name in enumerate(roster)}
    return sorted(set(names), key=lambda n: (place.get(n, len(place)), n))


def _quest_entries(
    cluster: list[dict], turned_in: bool, roster: list[str]
) -> list[dict]:
    """One sentence per group of characters who did the same quests."""
    done: dict[str, list[str]] = {}
    for item in cluster:
        titles = done.setdefault(item["who"], [])
        if item["name"] not in titles:
            titles.append(item["name"])
    by_titles: dict[tuple, list[str]] = {}
    for who in _order_by_roster(done, roster):
        by_titles.setdefault(tuple(done[who]), []).append(who)
    at = max(i["at"] for i in cluster)
    entries = []
    for titles, who in by_titles.items():
        verb = "turned in" if turned_in else "finished the objectives of"
        tail = (
            ""
            if turned_in
            else ", and still has to hand %s in"
            % ("it" if len(titles) == 1 else "them")
        )
        if not turned_in and len(who) > 1:
            tail = tail.replace("has", "have")
        entries.append(
            {
                "kind": QUEST,
                "at": _iso(at),
                "who": who,
                "word": KIND_WORDS[QUEST],
                "hue": KIND_HUES[QUEST],
                "text": "%s %s %s%s."
                % (names_phrase(who), verb, _quests_phrase(list(titles)), tail),
            }
        )
    return entries


def _level_entries(cluster: list[dict], roster: list[str]) -> list[dict]:
    """One sentence per level reached: "Oz, Uzza and Zrog reached level 11"."""
    top: dict[str, int] = {}
    for item in cluster:
        top[item["who"]] = max(top.get(item["who"], 0), item["level"])
    by_level: dict[int, list[str]] = {}
    for who in _order_by_roster(top, roster):
        by_level.setdefault(top[who], []).append(who)
    at = max(i["at"] for i in cluster)
    return [
        {
            "kind": LEVEL,
            "at": _iso(at),
            "who": who,
            "word": KIND_WORDS[LEVEL],
            "hue": KIND_HUES[LEVEL],
            "text": "%s reached level %d." % (names_phrase(who), level),
        }
        for level, who in sorted(by_level.items(), reverse=True)
    ]


def _run_entries(runs: list[dict]) -> list[dict]:
    """A run keeps its whole card: it is the richest thing on the page."""
    return [
        {
            "kind": RUN,
            "at": run["at"],
            "card": run,
            "who": list(run.get("members") or []),
        }
        for run in runs
        if run.get("at")
    ]


def _first_entries(firsts: list[dict]) -> list[dict]:
    """A first is one sentence: its title, then who and what."""
    return [
        {
            "kind": FIRST,
            "at": first["at"],
            "who": first["who"] if isinstance(first["who"], list) else [first["who"]],
            "word": first["word"],
            "hue": first["hue"],
            "text": "%s. %s." % (first["title"], first["body"]),
        }
        for first in firsts
        if first.get("at")
    ]


def _moments(quests: list[dict], levels: list[dict]) -> dict[str, list[dict]]:
    """Dated quest and level cards, split by what kind of sentence they make."""
    by_kind: dict[str, list[dict]] = {QUEST: [], _QUEST_DONE: [], LEVEL: []}
    for q in (q for q in quests if q.get("at")):
        by_kind[QUEST if q["turned_in"] else _QUEST_DONE].append(
            {
                "at": datetime.fromisoformat(q["at"]),
                "who": q["who"],
                "name": q.get("quest_name") or q["title"],
            }
        )
    for lv in (lv for lv in levels if lv.get("at")):
        by_kind[LEVEL].append(
            {
                "at": datetime.fromisoformat(lv["at"]),
                "who": lv["who"],
                "level": lv["level"],
            }
        )
    return by_kind


def story(
    runs: list[dict],
    quests: list[dict],
    levels: list[dict],
    firsts: list[dict],
    roster: list[str],
) -> list[dict]:
    """The family's story, newest first, as the page draws it.

    `runs` and `firsts` are DRESSED cards; `quests` and `levels` are the raw
    quest and level cards, every level and not only the milestones, because a
    story at level 11 is mostly levels. A run entry carries its whole card
    under `card`; every other entry is one sentence under `text`.
    """
    entries = _run_entries(runs) + _first_entries(firsts)
    by_kind = _moments(quests, levels)
    for cluster in _clusters(by_kind[QUEST]):
        entries += _quest_entries(cluster, True, roster)
    for cluster in _clusters(by_kind[_QUEST_DONE]):
        entries += _quest_entries(cluster, False, roster)
    for cluster in _clusters(by_kind[LEVEL]):
        entries += _level_entries(cluster, roster)
    entries.sort(key=lambda e: (e["at"], -_KIND_ORDER.get(e["kind"], 9)), reverse=True)
    return entries[:STORY_LIMIT]


UNREAD_CHAPTER = (
    "this family's record could not be read this time; the other chapters are current"
)


def unread_chapter(family_name: str) -> dict:
    """The chapter for a family whose own read failed, said out loud rather
    than dropped, so one bad read does not blank the other family too."""
    return {
        "family": family_name,
        "faction": "",
        "heading": chapter_heading(family_name, ""),
        "roster": [],
        "strip": [],
        "story": [],
        "empty": UNREAD_CHAPTER,
    }


def chapter(payload: dict, family_name: str, faction: str) -> dict:
    """One family's part of the Chronicle, cut from its build_achievements."""
    return {
        "family": family_name,
        "faction": faction,
        "heading": chapter_heading(family_name, faction),
        "roster": payload["roster"],
        "strip": payload["strip"],
        "story": payload["story"],
        "empty": (
            "nothing this family did is on the record yet"
            if not payload["story"]
            else ""
        ),
    }


def build_achievements(
    run_rows: list[dict],
    event_rows: list[dict],
    death_rows: list[dict],
    items: dict,
    icons: dict,
    boss_drops: dict,
    quest_rewards: dict,
    roster: list[str],
    now: datetime | None = None,
    book: ItemBook | None = None,
) -> dict:
    """Rows in, the Chronicle's JSON out.

    run_rows      overseer_dungeon_run rows
    event_rows    overseer_event rows, any kind
    death_rows    overseer_death rows
    items         item entry -> item_template row, read wide enough for a
                  tooltip (map_server._ITEM_TEMPLATE_COLUMNS)
    icons         displayid -> icon name (armory.ItemBook.icons)
    book          the armory.ItemBook itself, for the tooltip lines
    boss_drops    creature entry -> iterable of item entries (rare and up)
    quest_rewards quest id -> {"items": [(entry, count)], "choices": [entry]}
    roster        the family, from family.roster()
    """
    # No db_now passed: naive UTC (THE CLOCK, realmread.py), not local time.
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    events = [e for e in event_rows if e["kind"] != "death"]
    # Computed once over the whole history rather than per run: the earliest
    # equip of a pair is a fact about the record, not about any one visit, and
    # recomputing it inside assemble_run would be the same answer 200 times.
    first_worn = first_equips(event_rows)
    runs = assemble_runs(
        run_rows,
        events,
        death_rows,
        items,
        icons,
        boss_drops,
        roster,
        now,
        first_worn,
        book,
    )
    # A visit in which nothing happened at all - opened by a heartbeat at the
    # door and closed by the next cold one - is not even an attempt. It is
    # still in the payload's count so the page can say how many there were.
    visits = len(runs)
    runs = [r for r in runs if r["active_from"]]
    quests = quest_cards(events, quest_rewards, items, icons, book)
    every_level = level_cards(events)
    levels = [c for c in every_level if c["milestone"]]
    firsts = first_cards(runs, events, items, roster)
    cards = [dress(c) for c in timeline(runs + quests + levels + firsts)]
    told = story(
        [dress(r) for r in runs],
        quests,
        every_level,
        [dress(f) for f in firsts],
        list(roster),
    )
    recorded = any(e["kind"] == BOSS_KILL for e in events)
    done = sum(1 for r in runs if r["gained"])
    tried = sum(1 for r in runs if not r["gained"])
    return {
        "generated_at": _iso(now),
        "roster": list(roster),
        "visits": visits,
        "runs": done,
        "attempts": tried,
        "firsts": firsts,
        "cards": cards,
        "boss_kills_recorded": recorded,
        # The stat strip and the sentence under it. Counted here rather than
        # composed in the page, for the same reason every card's body is: a
        # number with a word beside it is a claim, and a claim is judgement.
        "strip": strip(visits, done, tried, len(firsts), recorded),
        "provenance": provenance(recorded),
        # The same rows told as sentences, newest first (see story()).
        "story": told,
    }
