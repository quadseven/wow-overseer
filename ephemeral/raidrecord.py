"""The record a rehearsal raid leaves for the site (#5041).

A run's result says whether a fix held. It is deleted once it is posted, and it
keeps the first 20 rows of each read. This record says what a visitor asks of a
raid: which guild, who was in it, each boss with its time and deaths, and where
it ended and why. The judge writes it as a ConfigMap of its own,
`eph-raid-<run>`, with no verdict label, so `eph collect` never removes it.
Collect copies it as one key into the one map `eph-raids`, the only object of
this namespace the site may read.

NOTHING IS GUESSED. A read that fails leaves null, which the page shows as
"not recorded". Only a run in which a raid began to clear a raid map leaves a
record: a dungeon, or a raid that never pulled, leaves none.

Deaths are counted from the boss before, because the tables hold when a boss
died and not when its fight began.
"""

import collections
import datetime
import json

RAIDS = {
    249: "Onyxia's Lair",
    309: "Zul'Gurub",
    409: "Molten Core",
    469: "Blackwing Lair",
    509: "Ruins of Ahn'Qiraj",
    531: "Temple of Ahn'Qiraj",
    533: "Naxxramas",
}
CLASSES = {
    1: "Warrior",
    2: "Paladin",
    3: "Hunter",
    4: "Rogue",
    5: "Priest",
    7: "Shaman",
    8: "Mage",
    9: "Warlock",
    11: "Druid",
}
MOLTEN_CORE_BOSSES = (
    "Lucifron",
    "Magmadar",
    "Gehennas",
    "Garr",
    "Shazzrah",
    "Baron Geddon",
    "Golemagg the Incinerator",
    "Sulfuron Harbinger",
    "Majordomo Executus",
    "Ragnaros",
)
LABEL = "eph/raid"
NAME = "eph-raid-"
KEY = "raid.json"
# The one map of all raids: a right names whole objects, so the site gets one.
ALL = "eph-raids"
# One map holds 1 MiB. Forty members and ten bosses are about 4 KB, so a record
# past this is broken, and must not use up the room of the raids after it.
MAX_BYTES = 12 * 1024
# The cluster refuses a map past this, and the runner may take no record out.
MAP_BYTES = 1024 * 1024
# A wipe is the last deaths before it: a gap this long parts two fights.
FIGHT_GAP = datetime.timedelta(seconds=60)
MAX_ROWS = 1000
MAX_RAID = 40


def _quote(text):
    return "'" + str(text).replace("\\", "\\\\").replace("'", "''") + "'"


def _time(value):
    if isinstance(value, datetime.datetime):
        return value.replace(microsecond=0)
    return datetime.datetime.fromisoformat(str(value)[:19])


def _stamp(value):
    return None if value is None else _time(value).isoformat() + "Z"


def _rows(world, sql, log):
    """The rows of one read, or None when it failed: unread is never empty."""
    try:
        return list(world.select(sql))
    except Exception as exc:  # noqa: BLE001 - the record must not touch the verdict
        log(f"raid record: a read failed: {exc!r}")
        return None


def read(world, run_id, t0, decree, log=print):
    """The record of the raid this run held, or None when it held none."""
    runs = _rows(
        world,
        "SELECT family, leader_name, portal_keyword, map_id, started_at, ended_at "  # noqa: S608 - quoted by _quote
        "FROM overseer_dungeon_run "
        f"WHERE started_at >= {_quote(t0)} "
        f"AND map_id IN ({', '.join(map(str, RAIDS))}) ORDER BY id LIMIT 1",
        log,
    )
    if not runs:
        return None
    family, leader, keyword, map_id, started, _ended = runs[0]
    events = _rows(
        world,
        "SELECT created_at, kind, phase, detail FROM overseer_dungeon_run_event "  # noqa: S608 - quoted by _quote
        f"WHERE family = {_quote(family)} AND created_at >= {_quote(t0)} "
        f"AND kind IN ('phase', 'boss', 'wipe') ORDER BY id LIMIT {MAX_ROWS}",
        log,
    )
    deaths = _rows(
        world,
        "SELECT created_at, character_name, killer_name FROM overseer_death "  # noqa: S608 - quoted by _quote
        f"WHERE map = {int(map_id)} AND created_at >= {_quote(t0)} "
        f"ORDER BY id LIMIT {MAX_ROWS}",
        log,
    )
    seats = _rows(
        world,
        "SELECT s.name, c.class, s.role, s.duty FROM overseer_raid_seat s "  # noqa: S608 - quoted by _quote
        "JOIN characters c ON c.name = s.name "
        f"WHERE s.family = {_quote(family)} AND s.keyword = {_quote(keyword)} "
        "ORDER BY s.name",
        log,
    )
    guild = _rows(
        world,
        "SELECT g.name FROM guild g JOIN guild_member m ON m.guildid = g.guildid "  # noqa: S608 - quoted by _quote
        f"JOIN characters c ON c.guid = m.guid WHERE c.name = {_quote(leader)}",
        log,
    )
    return build(
        run_id=run_id,
        decree=decree,
        place=RAIDS[int(map_id)],
        started=started,
        guild=guild[0][0] if guild else None,
        seats=seats,
        events=events,
        deaths=deaths,
    )


def build(*, run_id, decree, place, started, guild, seats, events, deaths):
    """The record from the rows, or None when the raid never began to clear."""
    if not any(phase == "CLEAR" for _at, _kind, phase, _detail in events or ()):
        return None
    events = [(_time(at), kind, str(detail or "")) for at, kind, _p, detail in events]
    if deaths is not None:
        deaths = [(_time(at), name, killer) for at, name, killer in deaths]
    bosses = _bosses(events, deaths)
    return {
        "schema": 1,
        "run": run_id,
        "trial": decree,
        "place": place,
        "guild": guild,
        "started_at": _stamp(started),
        "members": _members(seats),
        "bosses": [{**b, "at": _stamp(b["at"])} for b in bosses],
        "deaths": None if deaths is None else len(deaths),
        "end": _end(events, deaths, bosses),
    }


def _members(seats):
    """Who was in it, or None when unread: a raid of nobody is no reading.

    Nobody stands in it twice, and more than forty is a wrong reading, so it is
    left out: a record once added to the site's map can never be corrected."""
    members = {
        name: {
            "name": name,
            "class": CLASSES.get(int(cls)),
            "duty": duty or role or None,
        }
        for name, cls, role, duty in seats or ()
    }
    return list(members.values()) if 0 < len(members) <= MAX_RAID else None


def _boss_names(events):
    """[(when, name or None)] of each boss credited. A count row stands for as
    many bosses as it counts, and the rows beside it give their names."""
    counted, named = collections.OrderedDict(), collections.defaultdict(list)
    for at, kind, detail in events:
        if kind != "boss":
            continue
        head, _, tail = detail.partition(" ")
        if head.isdigit() and tail.startswith("encounter"):
            counted[at] = counted.get(at, 0) + int(head)
        elif detail.endswith(" done"):
            named[at].append(detail[: -len(" done")])
    out = []
    for at in sorted(set(counted) | set(named)):
        names = named[at]
        out += [(at, n) for n in names]
        out += [(at, None)] * (counted.get(at, 0) - len(names))
    return out


def _bosses(events, deaths):
    out, before = [], None
    for at, name in _boss_names(events):
        count = None
        if deaths is not None:
            count = sum(
                d[0] <= at and (before is None or d[0] > before) for d in deaths
            )
        out.append({"name": name, "at": at, "deaths": count})
        before = at
    return out


def _end(events, deaths, bosses):
    """Where the raid ended and why: its last wipe, or the test's own clock."""
    wipes = [at for at, kind, _d in events if kind == "wipe"]
    last_boss = bosses[-1]["at"] if bosses else None
    if not wipes or (last_boss and last_boss > wipes[-1]):
        return {
            "kind": "time",
            "at": None,
            "boss": None,
            "deaths": None,
            "why": "The raid was still going when the test's time ran out.",
        }
    end = {
        "kind": "wiped",
        "at": _stamp(wipes[-1]),
        "boss": None,
        "deaths": None,
        "why": None,
    }
    if deaths is None:
        return end
    fight = _last_fight(deaths, wipes[-1])
    end["deaths"] = len(fight)
    if fight:
        end["boss"] = _boss_of(fight)
        end["why"] = _sentence(fight, end["boss"])
    return end


def _last_fight(deaths, wiped):
    """The deaths of the wipe: back from it, to the first long gap, and on to
    the last who still stood when it was called."""
    fight = []
    for death in reversed([d for d in deaths if d[0] <= wiped]):
        if fight and fight[0][0] - death[0] > FIGHT_GAP:
            break
        fight.insert(0, death)
    after = [d for d in deaths if wiped < d[0] <= wiped + FIGHT_GAP]
    return fight + after if fight else []


def _boss_of(fight):
    """The boss that killed someone in this fight, or None."""
    killers = {killer for _at, _name, killer in fight}
    return next((b for b in MOLTEN_CORE_BOSSES if b in killers), None)


def _sentence(fight, boss):
    seconds = int((fight[-1][0] - fight[0][0]).total_seconds())
    killers = collections.Counter(k for _a, _n, k in fight if k)
    where = f" at {boss}" if boss else ""
    when = f"within {seconds} seconds" if seconds else "in the same second"
    text = f"The raid wiped{where}: {len(fight)} died {when}"
    if killers:
        worst, count = killers.most_common(1)[0]
        share = "most" if count * 2 > len(fight) else "the largest part"
        text += f", {share} of them to {worst} ({count})"
    return text + "."


def configmap(record, namespace):
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {
            "name": NAME + record["run"],
            "namespace": namespace,
            "labels": {LABEL: "true"},
        },
        "data": {KEY: json.dumps(record, ensure_ascii=False, sort_keys=True)},
    }
