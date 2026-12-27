"""GET /api/v2/roster and /api/v2/stuck: every family-guild member, and who is stuck.

WHO. The families on the roster table and every member of the guilds they
are in, as the database reports the guilds. Nothing from the request reaches
the SQL: neither read takes a parameter. A guild's questers (raidteams.QUESTERS)
carry `group` "quester"; every other member an empty one.

WHAT EACH MEMBER IS DOING is nowstatus.compose's sentence, the same one the
Watch wall prints under a stream: the module's intent book, the steps the
bridge stored from its own log (overseer_now_step), and the roster's job.

WHO IS STUCK, AND SINCE WHEN. Two records, both the bridge's own, read and
never written here:

  a class quest it cannot do alone   classquest names the blocker and, once
                                     every class quest of a member waits on
                                     help, classask asks the guild for it
                                     (overseer_guild_ask, kind 'quest'). The
                                     ask is repeated every pass the blocker
                                     stands. A member whose latest ask is
                                     under ASK_LIVE_SECONDS old is stuck, and
                                     the first ask of that unbroken run (no
                                     gap over STREAK_GAP_SECONDS, the same
                                     quest) is the first-seen time.
  a hold that does not lift          a stored step with a reason to wait (bag
                                     room, a vendor, the queue) that has stood
                                     for HOLD_STUCK_SECONDS or more. Its
                                     first-seen time is the step's own.

A DEATH LOOP (deathloop.py, #1464) is a third record, the module's own
overseer_death rows: deathloop.MIN_DEATHS deaths in one zone within an hour at
one level, with no level gained since and a death in the last two hours, or
the slow loop of deathloop.SLOW_MIN_DEATHS deaths in one zone within a day
(#2615), which is why this reader reads deathloop.SLOW_READ_SECONDS of
deaths. It is read for a dead or released member too, since a member in that
loop is dead half the time, and it comes before the other two: the deaths
are the cause. Its first-seen time is the window's first death. It stands only
while the member is still in that zone: once its fresh snapshot places it
in another zone, the plan has changed and the record clears, rather than
lingering on the death history until the two hours run out (standing_loop,
#2152).

A MEMBER THAT ONLY FOLLOWS has neither record of its own. Near its leader it
is stuck when the leader is, since the leader's hold began, and its blocker
names that hold (`follows` is the leader); far behind or on another map it is
stuck on being left there (follower_blocker).

`since` is None when the blocker is known but nothing recorded when it began;
the page says "since not measured" and never guesses.

ONLINE AND GHOSTS are presence.of's reading, the same one the Guild page and
the gear table serve: online is a snapshot written in the last minute, and
`life` is "alive", "dead" (a corpse), "ghost" (a released spirit) or None (an
offline member the save says nothing about). Where a member stands and whether
it is fighting come from that snapshot, read only for the members it reads as
online.
"""

from __future__ import annotations

import json
import logging
import re

import agenda
import deathloop
import guildrun
import nowstatus
import raidteams
import situation
import standstill
from panel import _CLASS_NAMES, _RACE_NAMES

from . import activity
from ._context import shared_build
from ._scope import holes

log = logging.getLogger(__name__)

# A class quest ask newer than this means the blocker still stands: the bridge
# asks again every pass it stands, ASK_COOLDOWN_MINUTES (15) apart at the most
# in a quiet guild, so two hours is several asks missed in a row.
ASK_LIVE_SECONDS = 2 * 3600
# Asks for the same quest closer together than this are one run of the same
# blocker; a longer silence starts a new one (the bridge was down, or the
# member did something else in between).
STREAK_GAP_SECONDS = 6 * 3600
# An ask whose party a step stopped before it formed keeps that step in its
# reason column after this (the bridge's classask.STOPPED, #1001).
STOPPED = "stopped: "
# How far back the ask history is read. A run that reaches the edge reports
# the oldest ask it can see, and the basis says so.
ASK_DAYS = 14
# A hold that has stood this long is stuck rather than a pause.
HOLD_STUCK_SECONDS = 30 * 60
# Doings that are not a hold: out of play, or a walk that is still walking.
NOT_HOLDS = frozenset(
    {"Logged out", "Dead", "Fighting", "Idle", "Buying a bank bag slot"}
    | nowstatus.READ_DOINGS
)
WALKING = "to get there"
CHARS_SQL = (
    "SELECT name, race, gender, class AS class_id, level, zone, map "
    "FROM characters WHERE name IN ({holes})"
)
# Where the members presence.of reads as online stand. Freshness is that
# reading's rule, so this read does not restate it.
WHERE_SQL = (
    "SELECT name, zone_id, map_id, in_combat FROM overseer_snapshot "
    "WHERE name IN ({holes})"
)
# The newest guild job each member was given, for a member whose step the
# now-step feed cannot name: guildjobs writes its rows with the source
# "guildjobs:<job>:<name>", and the row's status is the realm's answer.
JOBS_SQL = (
    "SELECT target_name AS name, source, command, status, detail, "
    "LEFT(result, 600) AS result, "
    "UNIX_TIMESTAMP(created_at) AS at FROM overseer_command "
    "WHERE target_name IN ({holes}) AND source LIKE 'guildjobs:%%' "
    "AND created_at > NOW() - INTERVAL %s MINUTE ORDER BY id DESC"
)
JOB_MINUTES = 30
# Each member's newest level gained (#2178).
LEVELED_SQL = (
    "SELECT character_name AS name, UNIX_TIMESTAMP(MAX(created_at)) AS at "
    "FROM overseer_level WHERE character_name IN ({holes}) "
    "AND created_at > NOW() - INTERVAL %s DAY GROUP BY character_name"
)
LEVEL_DAYS = 30
# When each family member last made progress: the Now page's STALLED reading
# (agenda.MOVEMENT_KINDS, a quest, level or gear change; deaths are not).
# Grouped by (character_name, kind) to match idx_character_kind_last_seen
# for a loose index scan; newest_moved() folds per-kind rows to {name: max(at)}.
MOVED_SQL = (
    "SELECT character_name AS name, kind, UNIX_TIMESTAMP(MAX(last_seen)) AS at "
    "FROM overseer_event WHERE character_name IN ({holes}) "
    "AND kind IN ({kinds}) GROUP BY character_name, kind"
)
# Each family leader's newest boss credit (#1314). A campaign repeating one
# dungeon writes no quest, level or equip to overseer_event, and the encounter
# credit in the run's event log is its only progress: Zug's family was called
# stuck 33 minutes on its ninth Blackfathom run while two bosses fell. Only
# `boss` rows are read, so phase changes, dc_on and deaths cannot reset a stall.
# Joined against a (leader_name, kind) derived table so InnoDB resolves MAX(id)
# via idx_leader_kind (leader_name, kind, id) with one seek per leader.
BOSS_SQL = (
    "SELECT e.leader_name AS name, UNIX_TIMESTAMP(e.created_at) AS at, e.detail "
    "FROM overseer_dungeon_run_event e "
    "JOIN ("
    "SELECT leader_name, MAX(id) AS id FROM overseer_dungeon_run_event "
    "WHERE leader_name IN ({holes}) AND kind = %s GROUP BY leader_name, kind"
    ") latest ON e.id = latest.id"
)
# The asker key is named because MySQL drops both keys for a long asker list
# (every guild member) and reads the whole, never-pruned table: EXPLAIN type
# ALL over 40k rows with a filesort. idx_asker (asker, created_at) is a range
# that also serves the ORDER BY (#795).
ASKS_SQL = (
    "SELECT asker, target, target_label, reason, state, UNIX_TIMESTAMP(created_at) AS at, "
    "(SELECT COUNT(*) FROM overseer_guild_answer an "
    "WHERE an.ask_id = overseer_guild_ask.id) AS yeses "
    "FROM overseer_guild_ask FORCE INDEX (idx_asker) "
    "WHERE kind = 'quest' AND asker IN ({holes}) "
    "AND created_at > NOW() - INTERVAL %s DAY ORDER BY asker, created_at, id"
)

BASIS = (
    "Stuck means one of three records the bridge keeps: five or more deaths "
    "in one zone within an hour, or twelve or more deaths in one zone within "
    "a day, with no level gained, until it gains a level, "
    "leaves the zone, or goes two hours without dying there (first seen at "
    "the first of those deaths), a class quest it has "
    "asked the guild for help with in the last two hours (first seen at the "
    "first ask of that run), or a reason to wait it has logged for 30 minutes "
    "or more (first seen when the reason was first logged). A family's leader "
    "is also stuck when the family is STALLED on the Now page (no quest, level, "
    "gear change or boss credit for 20 minutes; first seen when it last made "
    "one), named by "
    "what the leader is doing and waiting for. A member that only "
    "follows is stuck when its leader is (first seen when the leader's reason "
    "was) or when it is left far behind. Ghost is a released "
    "spirit, read from the last minute's snapshot or, offline, the last save."
)


# --------------------------------------------------------------------- reads --


def fetch(ctx) -> dict:
    """Every row build() reads, on the request's reader."""
    server = ctx.server
    families = ctx.families.families()
    names = ctx.families.names()
    rows = {
        "guild": [],
        "chars": [],
        "readings": {},
        "snaps": [],
        "asks": [],
        "jobs": [],
        "moved": {},
        "credits": {},
        "deaths": [],
        "standstill": {},
        "now_at": 0,
    }
    if names:
        rows = _read(ctx, names)
    everyone = sorted(set(names) | {r["name"] for r in rows["guild"]})
    facts = server.fetch_now_facts(everyone, rd=ctx.read) if everyone else {}
    return dict(rows, families=families, facts=facts or {})


def _side_read(read, empty, what: str):
    """`read()`, or `empty` when it raises: a read that only re-words an idle
    member must degrade that one field, not turn the roster into a 503."""
    try:
        return read()
    except Exception:
        log.exception("%s could not be read; the roster is served without it", what)
        return empty


def reread_idle(rd, name: str, now: dict) -> dict:
    """`nowstatus.idle_reading` for one member off its own reads, so a surface
    that composes a single member (the current-goal banner) words an idle
    member as the roster does (#2192). A read that fails leaves the member
    as composed, never raises."""
    if now.get("doing") != "Idle":
        return now

    def look():
        level = rd.rows(CHARS_SQL.format(holes=holes(1)), (name,), what="characters")
        leveled = rd.rows(
            LEVELED_SQL.format(holes=holes(1)),
            (name, LEVEL_DAYS),
            what="overseer_level",
        )
        clock = rd.must("SELECT UNIX_TIMESTAMP() AS now_at")
        at = leveled[0].get("at") if leveled else None
        return nowstatus.idle_reading(
            now,
            name in guildrun.active_names(rd),
            level[0].get("level") if level else None,
            int(at) if at else None,
            int(clock[0]["now_at"]) if clock else 0,
        )

    return _side_read(look, now, "idle re-read")


def idle_rereader(rd, names):
    """A `(name, now) -> now` re-reader for a whole surface (the Watch wall).

    Loads characters, recent level-ups, active guild-run seats, and the
    database clock in one batched pass on the first Idle member, rather than
    issuing four queries per Idle tile. Surfaces with no Idle tiles run zero
    queries. Any read error degrades that pass and leaves tiles as composed.
    """
    candidates = list(dict.fromkeys(n for n in (names or ()) if n))
    state: dict = {"loaded": False, "ok": False}

    def _load() -> None:
        state["loaded"] = True
        if not candidates:
            return

        def read_batch():
            h = holes(len(candidates))
            chars = rd.rows(
                CHARS_SQL.format(holes=h), tuple(candidates), what="characters"
            )
            leveled = rd.rows(
                LEVELED_SQL.format(holes=h),
                (*candidates, LEVEL_DAYS),
                what="overseer_level",
            )
            clock = rd.must("SELECT UNIX_TIMESTAMP() AS now_at")
            active = guildrun.active_names(rd)
            return {
                "levels": {r["name"]: r.get("level") for r in chars or ()},
                "leveled": {
                    r["name"]: int(r["at"]) for r in leveled or () if r.get("at")
                },
                "now_at": int(clock[0]["now_at"]) if clock else 0,
                "active": active,
            }

        data = _side_read(read_batch, None, "idle re-read")
        if data is not None:
            state.update(data)
            state["ok"] = True

    def reread(name: str, now: dict) -> dict:
        if now.get("doing") != "Idle":
            return now
        if not state["loaded"]:
            _load()
        if not state["ok"]:
            return now
        return nowstatus.idle_reading(
            now,
            name in state["active"],
            state["levels"].get(name),
            state["leveled"].get(name),
            state["now_at"],
        )

    return reread


def _read(ctx, names: list) -> dict:
    server = ctx.server
    rd = ctx.read
    # S608 below: `holes` is a run of placeholders sized by the roster;
    # every value is bound by the driver.
    guild = rd.rows(
        server.LINEUP_GUILD.format(holes=holes(len(names))),
        tuple(names),
        what="guild_member",
    )
    everyone = sorted(set(names) | {r["name"] for r in guild})
    h = holes(len(everyone))
    chars = rd.rows(CHARS_SQL.format(holes=h), tuple(everyone), what="characters")
    readings = ctx.presence(everyone)
    online = [n for n in everyone if readings[n]["online"]]
    snaps = []
    if online:
        snaps = rd.rows(
            WHERE_SQL.format(holes=holes(len(online))),
            tuple(online),
            what="overseer_snapshot",
        )
    asks = rd.rows(
        ASKS_SQL.format(holes=h),
        (*everyone, ASK_DAYS),
        what="overseer_guild_ask",
    )
    jobs = rd.rows(
        JOBS_SQL.format(holes=h),
        (*everyone, JOB_MINUTES),
        what="overseer_command",
    )
    kinds = sorted(agenda.MOVEMENT_KINDS)
    moved = rd.rows(
        MOVED_SQL.format(holes=holes(len(names)), kinds=holes(len(kinds))),
        (*names, *kinds),
        what="overseer_event",
    )
    credits = rd.rows(
        BOSS_SQL.format(holes=holes(len(names))),
        (*names, agenda.BOSS_KIND),
        what="overseer_dungeon_run_event",
    )
    deaths = rd.rows(
        deathloop.SQL.format(holes=h),
        (*everyone, deathloop.SLOW_READ_SECONDS),
        what="overseer_death",
    )
    leveled = _side_read(
        lambda: rd.rows(
            LEVELED_SQL.format(holes=h), (*everyone, LEVEL_DAYS), what="overseer_level"
        ),
        [],
        "overseer_level",
    )
    clock = rd.must("SELECT UNIX_TIMESTAMP() AS now_at")
    now_at = int(clock[0]["now_at"]) if clock else 0
    return {
        "guild": guild,
        "chars": chars,
        "readings": readings,
        "snaps": snaps,
        "asks": asks,
        "jobs": jobs,
        "moved": newest_moved(moved),
        "credits": {
            r["name"]: {"at": int(r["at"]), "detail": str(r.get("detail") or "")}
            for r in credits or ()
            if r.get("at")
        },
        "deaths": deaths or [],
        "in_run": _side_read(lambda: guildrun.active_names(rd), set(), "guild runs"),
        "run_of": _side_read(lambda: guildrun.inside_runs(rd), {}, "guild runs"),
        "leveled": {r["name"]: int(r["at"]) for r in leveled or () if r.get("at")},
        "standstill": _standstill_anchors(ctx),
        "now_at": now_at,
    }


def newest_moved(rows) -> dict[str, int]:
    """Fold per-(name, kind) MOVED_SQL rows to {name: max(at)}."""
    out: dict[str, int] = {}
    for r in rows or ():
        at = r.get("at")
        if at:
            name = r["name"]
            val = int(at)
            if name not in out or val > out[name]:
                out[name] = val
    return out


# --------------------------------------------------------------------- words --


def place_words(name: str) -> str:
    """'SwampOfSorrows' -> 'Swamp of Sorrows': the client's zone keys in words."""
    words = re.findall(r"[A-Z][a-z']*|[a-z']+|\d+", name or "") or [name or ""]
    small = {"Of", "The", "And"}
    out = [w.lower() if i and w in small else w for i, w in enumerate(words)]
    return " ".join(out).strip()


def _first(row: dict, *keys):
    """The first of `keys` with a value: a present None does not count."""
    return next((row[k] for k in keys if row.get(k) is not None), None)


def zone_of(snap: dict | None, char: dict | None) -> str:
    """Where a member stands: the fresh snapshot's zone, else the last save's."""
    row = snap or char or {}
    zone = _first(row, "zone_id", "zone")
    map_id = _first(row, "map_id", "map")
    if zone is None and map_id is None:
        return ""
    name = situation.zone_name(int(zone or 0), None if map_id is None else int(map_id))
    return place_words(name)


def job_step(row: dict | None) -> str:
    """'guildjobs:classquest-walk:Chopp' -> 'Guild job: classquest walk'."""
    if not row:
        return ""
    parts = str(row.get("source") or "").split(":")
    job = (
        parts[1].replace("-", " ").replace("classquest", "class quest")
        if len(parts) > 2
        else ""
    )
    return "Guild job: " + job if job else ""


def job_answer(row: dict | None) -> str:
    """The realm's answer to that job: its status, and why when it refused."""
    if not row:
        return ""
    return activity.answer_words(
        row.get("status"), row.get("detail"), row.get("result")
    )


# -------------------------------------------------------------------- stuck --


def ask_streaks(asks: list) -> dict:
    """asker -> the newest run of asks for one quest, oldest first."""
    by: dict = {}
    for row in asks or ():
        by.setdefault(str(row.get("asker")), []).append(row)
    out = {}
    for asker, rows in by.items():
        rows = sorted(rows, key=lambda r: int(r.get("at") or 0))
        run = [rows[-1]]
        for row in reversed(rows[:-1]):
            gap = int(run[0].get("at") or 0) - int(row.get("at") or 0)
            if row.get("target") != run[0].get("target") or gap > STREAK_GAP_SECONDS:
                break
            run.insert(0, row)
        out[asker] = run
    return out


def _ask_blocker_tail(run: list) -> str:
    """The latest reason a class quest ask remains stuck."""
    ran = sum(1 for r in run if r.get("state") == "ran")
    latest_failure = next(
        (
            str(r.get("reason") or "")[8:]
            for r in reversed(run)
            if r.get("state") == "ran"
            and str(r.get("reason") or "").startswith("failed: ")
        ),
        "",
    )
    if latest_failure:
        return ", the last party %s" % latest_failure
    elif ran:
        return ", a party went %d time%s and it is still not done" % (
            ran,
            "" if ran == 1 else "s",
        )
    yeses = sum(int(r.get("yeses") or 0) for r in run)
    stopped = _latest_reason(run, STOPPED)
    if stopped:
        return ", %d said yes, the party stopped: %s" % (yeses, stopped)
    return ", %d said yes, no party formed" % yeses


def _latest_reason(run: list, prefix: str) -> str:
    """The newest reason in the run that starts with `prefix`, without it."""
    return next(
        (
            str(r.get("reason") or "")[len(prefix) :]
            for r in reversed(run)
            if str(r.get("reason") or "").startswith(prefix)
        ),
        "",
    )


def ask_blocker(run: list, now_at: int) -> dict | None:
    """The stuck entry for a run of class quest asks, or None when it is over."""
    if not run or now_at - int(run[-1].get("at") or 0) > ASK_LIVE_SECONDS:
        return None
    title = run[-1].get("target_label") or "a class quest"
    asked = "asked the guild for help %d time%s" % (
        len(run),
        "" if len(run) == 1 else "s",
    )
    return {
        "step": "Class quest: " + title,
        "blocker": "Cannot finish %s alone: %s%s."
        % (
            title,
            asked,
            _ask_blocker_tail(run),
        ),
        "since": int(run[0].get("at") or 0) or None,
        "kind": "class quest",
    }


def hold_blocker(now: dict, now_at: int) -> dict | None:
    """The stuck entry for a hold that has stood HOLD_STUCK_SECONDS, or None."""
    doing, waiting = now.get("doing") or "", now.get("waiting") or ""
    if doing in NOT_HOLDS or not waiting or waiting == WALKING:
        return None
    held = now.get("for_s")
    if held is not None and held < HOLD_STUCK_SECONDS:
        return None
    kind = "walk restarts" if nowstatus.RESTART_WAITING in waiting else "hold"
    return {
        "step": doing,
        "blocker": "Waiting for " + waiting + ".",
        "since": (now_at - int(held)) if held is not None and now_at else None,
        "kind": kind,
    }


# A follower this close to its leader stands with him, so whatever holds the
# leader holds it too (vendor_stall.FAMILY_COHESION_YARDS, the yards the
# bridge's vendor trip reads as a family that follows).
FOLLOW_NEAR_YARDS = 100


def follower_blocker(leader: str, yards: str, lead: dict | None) -> dict | None:
    """The stuck entry for a member the module reads as following `leader`.

    A plain follower has no clock and no hold of its own (#1059): read alone,
    "Following Zug (0 yards behind)" with "Waiting for Zug to move on" was
    stuck the moment it was read, since not measured, beside a leader the list
    did not name. So a follower near its leader is stuck exactly when the
    leader is, since the leader's hold began, and its blocker names that hold
    (`lead`, the leader's own stuck entry). A follower far behind, on another
    map, or with its leader out of the world is not following in fact: it stays
    stuck on that, since not measured, with the leader's hold named when he has
    one.
    """
    near = yards.isdigit() and int(yards) <= FOLLOW_NEAR_YARDS
    if near and lead is None:
        return None
    if near:
        own = "Waiting for %s to move on." % leader
    elif yards.isdigit():
        own = "Left %s yards behind %s, read as following, not walking back." % (
            yards,
            leader,
        )
    elif yards == "another map":
        own = "On another map than %s, read as following, not walking back." % leader
    else:
        own = "Waiting for %s, who is not in the world." % leader
    if lead is not None:
        own += " %s's own hold: %s" % (leader, lead["blocker"])
    return {
        "step": "",
        "blocker": own,
        "since": lead["since"] if near else None,
        "kind": lead["kind"] if near else "hold",
        "follows": leader,
    }


def _asking(entry: dict | None) -> bool:
    """A class quest ask or a death loop is the member's own blocker, follower
    or not."""
    return entry is not None and entry["kind"] in (
        "class quest",
        deathloop.KIND,
        deathloop.RUN_KIND,
    )


def _resolve_followers(members: list, found: dict, follows: dict) -> None:
    """Each plain follower's stuck entry from its leader's (follower_blocker)."""
    for m in members:
        if m["name"] not in follows:
            continue
        leader, yards = follows[m["name"]]
        entry = follower_blocker(leader, yards, found.get(leader))
        if entry is not None:
            entry["step"] = m["doing"]
        found[m["name"]] = entry


# -------------------------------------------------------------------- build --


def _presence(reading: dict, snap: dict | None) -> dict:
    """What nowstatus.compose reads about a character's presence."""
    life = reading["life"]
    return {
        "present": reading["online"],
        "condition": "dead" if life in ("dead", "ghost") else "ok",
        "combat": bool(snap and snap.get("in_combat")),
        "life": life,
    }


def _family_of(families: dict) -> dict:
    out = {}
    for key, names in (families or {}).items():
        for i, n in enumerate(names):
            out[n] = (key, i == 0)
    return out


def _either(char: dict, row: dict, key: str) -> int:
    """A number from the character's own row, else from the guild row."""
    return int(char.get(key) or row.get(key) or 0)


def group_of(name: str, guild: str) -> str:
    """'quester' for a guild's quester (raidteams.QUESTERS), else ''."""
    return "quester" if guild and name in raidteams.quester_names(guild) else ""


def _identity(name: str, row: dict, char: dict, family_of: dict) -> dict:
    family, lead = family_of.get(name, ("", False))
    guild = row.get("guild_name") or ""
    return {
        "name": name,
        "guild": guild,
        "family": family,
        "group": group_of(name, guild),
        "lead": lead,
        "level": _either(char, row, "level"),
        "class": _CLASS_NAMES.get(_either(char, row, "class_id"), ""),
        "race": _RACE_NAMES.get(_either(char, row, "race"), ""),
        "gender": "female" if char.get("gender") else "male",
    }


def _doing(now: dict, job: dict | None) -> dict:
    return {
        "doing": now.get("doing") or "",
        "waiting": now.get("waiting") or "",
        "for_s": now.get("for_s"),
        "line": now.get("line") or "",
        "job": job_step(job),
        "job_answer": job_answer(job),
        "job_at": int(job["at"]) if job and job.get("at") else None,
    }


# A member presence.of was not asked about: nothing is known.
UNREAD = {"online": False, "life": None, "fresh_at": None}


def _member(name, row, ctx_rows) -> dict:
    char = ctx_rows["chars"].get(name) or {}
    reading = ctx_rows["readings"].get(name) or UNREAD
    snap = ctx_rows["snaps"].get(name) if reading["online"] else None
    facts = ctx_rows["facts"].get(name)
    job = ctx_rows["jobs"].get(name)
    now_at = ctx_rows["now_at"]
    now = nowstatus.compose(
        _presence(reading, snap),
        facts,
        now_at or None,
    )
    if not job:
        now = nowstatus.idle_reading(
            now,
            name in ctx_rows["in_run"],
            _either(char, row, "level"),
            ctx_rows["leveled"].get(name),
            now_at,
        )
        now = nowstatus.idle_class_hold(now, facts, now_at)
    out = _identity(name, row, char, ctx_rows["family"])
    out.update(zone=zone_of(snap, char), online=reading["online"], life=reading["life"])
    out.update(_doing(now, job))
    out["stalled_s"] = now.get("stalled_s")
    if not job and now.get("doing") in ("Idle", nowstatus.STALLED):
        reason = nowstatus.planner_hold_reason(facts, now_at)
        if reason:
            out["waiting"] = reason
            out["line"] = f"Waiting for a quest errand: {reason}."
    return out


# A LOOP THE MEMBER HAS WALKED AWAY FROM IS HISTORY, NOT A STUCK RECORD
# (#2152). deathloop.loops judges the death record alone, so a loop stands
# for up to two hours after the last death in its zone, wherever the member
# has gone since: a member that hearthed out, walked on to another hub, or
# went into a dungeon on a different plan altogether is still listed as
# dying in the zone it left, for as long as the record takes to age out.
# The stuck record is about where a member is stuck now, so
# the loop is listed only while the member is still in its zone: once its
# fresh snapshot places it in another zone, the plan has changed and the
# record clears, because the dying there stopped, not because the window
# moved. The snapshot is the one the member's own zone is read from; with
# none (an offline member, an unread snapshot) the loop stands, since
# nothing shows the member left. guildjobs keeps the full loop map: the
# escape's walk on and the level walk's avoidance still need the loop after
# the member has left the zone.
def standing_loop(name: str, loops: dict, rows: dict):
    """The member's death loop while it still stands in that zone, else None."""
    loop = (loops or {}).get(name)
    if loop is None:
        return None
    # A slow loop (#2615) dies once or twice an hour, so between deaths the
    # member is routinely out of the zone (at its graveyard, on a corpse run,
    # on the road back): a zone gate would hide most slow loops at any moment.
    # It clears on its quiet clock or a level gain, as deathloop.loops judges.
    if loop.slow:
        return loop
    reading = rows["readings"].get(name) or {}
    snap = rows["snaps"].get(name) if reading.get("online") else None
    if not snap:
        return loop
    zone_id = snap.get("zone_id")
    if zone_id is None or int(zone_id) == int(loop.zone):
        return loop
    return None


def loop_blocker(loop, now_at: int) -> dict | None:
    """The stuck entry for a deathloop.Loop, or None for no loop."""
    if loop is None:
        return None
    first_at = getattr(loop, "first_at", None)
    since = (
        int(first_at)
        if first_at is not None
        else ((int(now_at) - int(loop.first_age)) if now_at else None)
    )
    return {
        "step": (
            "Run wipe (run %d) in %s" % (loop.run, loop.place)
            if loop.run
            else "Dying in " + loop.place
        ),
        "blocker": loop.blocker(),
        "since": since,
        "kind": deathloop.RUN_KIND if loop.run else deathloop.KIND,
    }


def _stuck_entry(member: dict, run: list, now_at: int, loop=None) -> dict | None:
    found = loop_blocker(loop, now_at)
    if found is not None:
        # A class quest run beside deaths is the cause and the deaths the
        # symptom (a death knight refused its Runeforge cast for 24 hours and
        # read as a death loop): name the quest, keep the deaths in its words.
        cause = ask_blocker(run, now_at)
        if cause is not None and not loop.run:
            cause["blocker"] += " Deaths meanwhile: " + found["blocker"]
            cause["since"] = (
                min(cause["since"] or found["since"], found["since"] or 0)
                or cause["since"]
            )
            return cause
        return found
    if member["life"] in ("dead", "ghost"):
        return None
    return ask_blocker(run, now_at) or hold_blocker(member, now_at)


# A member idle and level-less for this long is filed even with no blocker
# recorded (#2248); the one-day stall reading alone files nothing.
MEMBER_STALL_BOUND_SECONDS = 7 * 24 * 3600


def member_stall_entry(member: dict, now_at: int | None) -> dict | None:
    """The stuck entry for a member whose stall reading (nowstatus.idle_reading)
    passed MEMBER_STALL_BOUND_SECONDS with no other blocker, or None.

    The reason is `unknown` and says so, so the stall is a record with a name
    rather than an empty blocker. A dead, offline or in-run member is not filed:
    the reading only runs for a member with no job, and idle_reading clears it
    for a member in a run."""
    held = member.get("stalled_s")
    if not held or not now_at or held < MEMBER_STALL_BOUND_SECONDS:
        return None
    if member["life"] in ("dead", "ghost") or not member.get("online"):
        return None
    reason = member.get("waiting")
    blocker = (
        f"No level gained for {agenda.span(int(held))}: {reason}."
        if reason
        else "unknown: no level gained for %s, with no errand, hold or refusal "
        "recorded." % agenda.span(int(held))
    )
    return {
        "step": member["doing"],
        "blocker": blocker,
        "since": int(now_at) - int(held),
        "kind": "stall",
    }


def _standstill_cause(member: dict) -> str:
    """Why a stood-still member is not moving, read from its roster fields:
    fighting in place, bag floor, class-quest hold, or no job offered.

    Delegates to standstill.classify, the same classifier the guild jobs
    pass uses to decide a hearth, so the API and the pass can never disagree.
    """
    return standstill.classify(member, None)


def standstill_entry(
    member: dict, anchor: dict | None, now_at: int | None
) -> dict | None:
    """The stuck entry for an online, alive member with a persisted standstill
    anchor at or past standstill.STILL_MINUTES, or None."""
    if not anchor or not now_at:
        return None
    if not member.get("online") or member.get("life") in ("dead", "ghost"):
        return None
    try:
        since = int(anchor["since"])
    except (KeyError, TypeError, ValueError):
        return None
    dwell = int(now_at) - since
    if dwell < standstill.STILL_MINUTES * 60:
        return None
    place = member.get("zone") or zone_of(anchor, None)
    where = f" in {place}" if place else ""
    cause = _standstill_cause(member)
    # What the last guild jobs pass said of it, when it started nothing (#4431).
    why = str(anchor.get("why") or "")
    if why:
        cause = f"{cause} ({why})"
    return {
        "step": f"Standing still{where}",
        "blocker": f"Stood still{where} for {agenda.span(dwell)}: {cause}.",
        "since": since,
        "kind": "standstill",
    }


def _newest(rows) -> dict:
    """name -> the first row seen for it (the reads are newest first)."""
    out: dict = {}
    for r in rows or ():
        out.setdefault(r["name"], r)
    return out


def _step_of(m: dict, found: dict | None) -> str:
    if found:
        return found["step"]
    if m["doing"] in ("", "Idle") and m["job"]:
        return m["job"]
    return m["doing"]


def _with_stuck(m: dict, found: dict | None) -> dict:
    """The member with its stuck reading: the blocker, or none."""
    m["stuck"] = found is not None
    m["step"] = _step_of(m, found)
    found = found or {"blocker": "", "since": None, "kind": ""}
    m.update(
        blocker=found["blocker"],
        since=found["since"],
        stuck_kind=found["kind"],
        follows=found.get("follows", ""),
    )
    return m


def stall_entry(
    leader: dict, moved_at: int | None, now_at: int, credit: str = ""
) -> dict | None:
    """The stuck entry for a family that is STALLED (agenda.stalled: no quest,
    level, gear change or boss credit for agenda.STALL_AFTER), on its leader,
    or None.

    The Now page called Grug's family STALLED while its realm report said "No
    current blocker recorded": a stall was not a stuck record, and a hold had
    to stand 30 minutes before it was one. So the stall is its own record,
    since the family last moved, named by the leader's own reading
    (agenda.stall_blocker), the same sentence the agenda's STALLED line ends
    with. A dead or released leader is not stuck, as for every other record.

    `credit` is the newest boss credit's words when that credit is the
    family's newest movement (#1314); the sentence then names it.
    """
    if not moved_at or not now_at or leader["life"] in ("dead", "ghost"):
        return None
    still = now_at - int(moved_at)
    if still <= agenda.STALL_AFTER.total_seconds():
        return None
    if credit:
        quiet = (
            "No quest, level, gear change or boss credit for the family for %s"
            " (last boss credit: %s)." % (agenda.span(still), credit)
        )
    else:
        quiet = "No quest, level or gear change for the family for %s." % agenda.span(
            still
        )
    return {
        "step": leader["doing"],
        "blocker": "%s %s" % (quiet, agenda.stall_blocker(leader["name"], leader)),
        "since": int(moved_at),
        "kind": "stall",
    }


def _stalled_leaders(
    families, members, found, moved: dict, now_at: int, credits: dict | None = None
) -> list:
    """A stalled family's leader is stuck on the stall, unless a record of
    its own already holds it (a class quest ask or a long hold).

    `credits` is leader -> its newest boss credit ({"at", "detail"}); a boss
    falling is movement, as a quest, level or gear change is (#1314).

    Returns every stalled family, whether or not its leader has a record of
    its own: {leader, members, since, blocker, zone} (#2246). The stuck list names a
    stalled family only through a leader that has nothing else to say, so the
    family itself had to be read from here."""
    credits = credits or {}
    by_name = {m["name"]: m for m in members}
    stalls = []
    for names in (families or {}).values():
        leader = by_name.get(names[0]) if names else None
        if leader is None:
            continue
        moved_at = max((moved.get(n) or 0 for n in names), default=0)
        boss = max(
            (credits[n] for n in names if (credits.get(n) or {}).get("at")),
            key=lambda c: c["at"],
            default=None,
        )
        words = ""
        if boss and int(boss["at"]) >= moved_at:
            moved_at = int(boss["at"])
            words = agenda.boss_credit_words(boss.get("detail"))
        entry = stall_entry(leader, moved_at or None, now_at, words)
        if entry is not None:
            stalls.append(
                {
                    "leader": leader["name"],
                    "members": list(names),
                    "since": entry["since"],
                    "blocker": entry["blocker"],
                    "zone": leader.get("zone") or None,
                }
            )
        if found.get(leader["name"]) is None:
            found[leader["name"]] = entry
    return stalls


def _order(families: dict, guild_of: dict) -> list:
    """The families first, lead first, then the guilds by name."""
    names = [n for group in families.values() for n in group]
    return names + sorted(n for n in guild_of if n not in names)


def _lookups(
    families, chars, snaps, facts, now_at, jobs, readings, in_run=None, leveled=None
) -> dict:
    """The rows build() reads, keyed by name."""
    return {
        "jobs": _newest(jobs),
        "chars": {r["name"]: r for r in chars or ()},
        "readings": readings or {},
        "snaps": {r["name"]: r for r in snaps or ()},
        "family": _family_of(families),
        "facts": facts or {},
        "now_at": int(now_at or 0),
        "in_run": in_run or set(),
        "leveled": leveled or {},
    }


def _levels(chars: dict, guild_of: dict) -> dict:
    """name -> level now, off the character row, else the guild row."""
    return {
        name: _either(chars.get(name) or {}, guild_of.get(name) or {}, "level")
        for name in set(chars) | set(guild_of)
    }


def build(
    families,
    guild,
    chars,
    snaps,
    asks,
    facts,
    now_at,
    jobs=(),
    readings=None,
    moved=None,
    credits=None,
    deaths=None,
    in_run=None,
    leveled=None,
    run_of=None,
    standstills=None,
) -> dict:
    """The roster: one row per member, family first, with its stuck reading.

    `readings` is presence.of's answer for every member; `snaps` is where the
    online ones stand; `moved` is name -> when it last made progress (Unix
    seconds), for a stalled family (stall_entry); `credits` is leader -> its
    newest boss credit ({"at", "detail"}), which counts as movement too;
    `deaths` is deathloop.SQL's rows, judged against each member's level
    (deathloop.loops)."""
    families = families or {}
    rows = _lookups(
        families, chars, snaps, facts, now_at, jobs, readings, in_run, leveled
    )
    guild_of = {r["name"]: r for r in guild or ()}
    streaks = ask_streaks(asks)
    members, found, follows = [], {}, {}
    loops = deathloop.tag_runs(
        deathloop.loops(deaths, _levels(rows["chars"], guild_of), slow=True), run_of
    )
    standstills = standstills or {}
    for name in _order(families, guild_of):
        if name not in rows["chars"] and name not in guild_of:
            continue
        m = _member(name, guild_of.get(name, {}), rows)
        found[name] = (
            _stuck_entry(
                m,
                streaks.get(name, []),
                rows["now_at"],
                standing_loop(name, loops, rows),
            )
            or member_stall_entry(m, rows["now_at"])
            or standstill_entry(m, standstills.get(name), rows["now_at"])
        )
        followed = nowstatus.followed(rows["facts"].get(name), m)
        if followed and not _asking(found[name]):
            follows[name] = followed
        members.append(m)
    stalls = _stalled_leaders(
        families, members, found, moved or {}, rows["now_at"], credits or {}
    )
    # Leaders first: a follower's reading is its leader's (follower_blocker).
    _resolve_followers(members, found, follows)
    members = [_with_stuck(m, found[m["name"]]) for m in members]
    return {
        "members": members,
        "families": {k: list(v) for k, v in families.items()},
        "stalled_families": stalls,
        # The guilds with an approved Molten Core lineup: the ones a page may
        # ask /api/v2/raidteams about.
        "raid_guilds": list(raidteams.GROUPS),
        "checked_at": rows["now_at"] or None,
        "basis": BASIS,
    }


# Nobody stays stuck longer than this (#868): the digest counts who is past
# it, so a tick reads the breach without doing the sum.
STUCK_BOUND_SECONDS = 2 * 3600
STUCK_REPORT_INTERVAL_SECONDS = 3600
STUCK_SINCE_TOLERANCE_SECONDS = 10
STUCK_NOTE_MEMO_KIND = "stuck_watch"
STUCK_NOTE_SQL = (
    "SELECT subject AS name, value FROM overseer_bridge_memo "
    "WHERE kind = %s AND expires > UNIX_TIMESTAMP()"
)
# A follower's blocker ends with its leader's: the leader's hold is the cause.
LEADER_HOLD = "'s own hold: "
_DIGITS = re.compile(r"\d+")


def stuck_cause(row: dict) -> str:
    """What a stuck row is held by, as one group of the digest.

    A class quest is one cause, whatever the quest. A hold is its blocker (the
    leader's own hold, for a follower) with every number made "#", so a retry
    time, a yard count or an ask count does not split one cause in two."""
    if row["kind"] == "class quest":
        return "class quest"
    blocker = row["blocker"]
    if LEADER_HOLD in blocker:
        blocker = blocker.split(LEADER_HOLD, 1)[1]
    return "%s: %s" % (row["kind"], _DIGITS.sub("#", blocker))


def _waited(row: dict, checked_at: int | None) -> int | None:
    """Seconds a row has been stuck at `checked_at`, None when not measured."""
    if row["since"] is None or not checked_at:
        return None
    return max(0, int(checked_at) - int(row["since"]))


def _same_since(a, b) -> bool:
    """Whether two episode `since` timestamps match within small clock drift."""
    if a is None or b is None:
        return False
    try:
        ia, ib = int(a), int(b)
    except (TypeError, ValueError):
        return False
    return ia > 0 and ib > 0 and abs(ia - ib) <= STUCK_SINCE_TOLERANCE_SECONDS


def measured_stuck_rows(rows: list, checked_at: int | None) -> list:
    """All stuck rows with a measured start time at `checked_at`."""
    return [row for row in rows or () if _waited(row, checked_at) is not None]


def over_bound_rows(rows: list, checked_at: int | None) -> list:
    """Measured stuck rows strictly past the bound used by the digest."""
    return [
        row
        for row in rows or ()
        if (waited := _waited(row, checked_at)) is not None
        and waited > STUCK_BOUND_SECONDS
    ]


# The last refusal a filed stall carries when none is on record: the reader
# files the stall, and no later step acts on it (see stuck_watch_updates).
STALL_NO_RESCUE = "no rescue path acts on a filed stall"


def stuck_watch_updates(
    rows: list,
    checked_at: int | None,
    refusals: dict,
    previous: dict,
    now: int | float,
) -> tuple[dict, list[str]]:
    """Return durable note values for measured stuck rows and hourly lines for
    over-bound rows."""
    notes = {}
    lines = []
    for row in measured_stuck_rows(rows, checked_at):
        name = str(row.get("name") or "")
        if not name:
            continue
        waited = _waited(row, checked_at)
        is_over_bound = waited is not None and waited > STUCK_BOUND_SECONDS
        saved = previous.get(name)
        old = saved[0] if saved else {}
        since = int(row["since"])
        same_episode = _same_since(old.get("since"), since)
        last_logged = old.get("last_logged_at") if same_episode else None
        log_due = is_over_bound and (
            last_logged is None
            or now - float(last_logged) >= STUCK_REPORT_INTERVAL_SECONDS
        )
        kind = re.sub(r"\s+", " ", str(row.get("kind") or "unknown")).strip()
        refusal = re.sub(r"\s+", " ", str(refusals.get(name) or "")).strip()
        # A filed stall has no rescue path to refuse it: nothing in the stuck
        # reader's chain assigns a job, places a hold or writes a command for
        # it (#2248). Say that, instead of the generic line that reads as a
        # refusal nobody wrote down.
        refusal = refusal or (
            STALL_NO_RESCUE if kind == "stall" else "no refusal reason recorded"
        )
        note = {
            "kind": kind,
            "last_refusal": refusal,
            "since": since,
            "observed_at": int(now),
            "last_logged_at": (
                int(now)
                if log_due
                else (int(last_logged) if last_logged is not None else None)
            ),
        }
        notes[name] = note
        if log_due:
            lines.append(
                "stuck guard: member=%s kind=%s last_refusal=%s"
                % (re.sub(r"\s+", " ", name).strip(), kind, refusal)
            )
    return notes, lines


def stuck_digest(rows: list, checked_at: int | None) -> dict:
    """The stuck list in the numbers a tick journals (#868): how many are
    stuck, who has waited longest, how many are past STUCK_BOUND_SECONDS, and
    the causes (stuck_cause) ranked by member-hours lost, the biggest first.

    `rows` are the /api/v2/stuck members. A row whose start was not measured
    is counted as stuck but adds no hours; `unmeasured` says how many."""
    groups: dict = {}
    longest = None
    total = over = unmeasured = 0
    for row in rows:
        waited = _waited(row, checked_at)
        group = groups.setdefault(
            stuck_cause(row), {"members": [], "seconds": 0, "longest_s": None}
        )
        group["members"].append(row["name"])
        if waited is None:
            unmeasured += 1
            continue
        total += waited
        over += waited > STUCK_BOUND_SECONDS
        group["seconds"] += waited
        group["longest_s"] = max(group["longest_s"] or 0, waited)
        if longest is None or waited > longest["seconds"]:
            longest = {"name": row["name"], "seconds": waited}
    causes = [
        {
            "cause": cause,
            "members": group["members"],
            "member_hours": round(group["seconds"] / 3600, 2),
            "longest_s": group["longest_s"],
        }
        for cause, group in groups.items()
    ]
    causes.sort(key=lambda c: (-c["member_hours"], -len(c["members"]), c["cause"]))
    return {
        "count": len(rows),
        "longest": longest,
        "member_hours": round(total / 3600, 2),
        "bound_s": STUCK_BOUND_SECONDS,
        "over_bound": over,
        "run_wipes": sum(1 for row in rows if row["kind"] == deathloop.RUN_KIND),
        "unmeasured": unmeasured,
        "causes": causes,
    }


def _stuck_notes(ctx) -> dict:
    # Notes are optional decoration; a context without memo reads still serves
    # the roster's stuck members.
    if ctx.read is None:
        return {}
    rows = ctx.read.rows(
        STUCK_NOTE_SQL, (STUCK_NOTE_MEMO_KIND,), what="overseer_bridge_memo"
    )
    out = {}
    for row in rows or ():
        try:
            value = json.loads(row["value"])
        except (KeyError, TypeError, ValueError):
            continue
        if isinstance(value, dict):
            out[str(row.get("name") or "")] = value
    return out


def _standstill_anchors(ctx) -> dict:
    """Persisted guild standstill anchors from overseer_bridge_memo, or {}."""
    if ctx.read is None:
        return {}

    def read():
        rows = ctx.read.rows(
            STUCK_NOTE_SQL, (standstill.MEMO_KIND,), what="overseer_bridge_memo"
        )
        out = {}
        for row in rows or ():
            try:
                value = json.loads(row["value"])
            except (KeyError, TypeError, ValueError):
                continue
            if not isinstance(value, dict):
                continue
            if value.get("map_id") is None or value.get("since") is None:
                continue
            name = str(row.get("name") or "")
            if name:
                out[name] = value
        return out

    return _side_read(read, {}, "standstill anchors")


def _stall_refusal(roster: dict, notes: dict) -> dict:
    """Name a concrete refusal on the same measured stall episode.

    A measured stall is one the member's own reading filed (stalled_s set,
    member_stall_entry). A family stall (stall_entry) or a follower's
    inherited entry carries stalled_s null: its true sentence already names
    the family's or the leader's hold, and a rewrite there would hang an
    unrelated refusal on a stall nobody measured (#3986)."""
    for member in roster["members"]:
        if member.get("stuck_kind") != "stall":
            continue
        if member.get("stalled_s") is None:
            continue
        note = notes.get(member["name"]) or {}
        if note.get("kind") != "stall" or not _same_since(
            note.get("since"), member.get("since")
        ):
            continue
        refusal = re.sub(r"\s+", " ", str(note.get("last_refusal") or "")).strip()
        if refusal and refusal not in (STALL_NO_RESCUE, "no refusal reason recorded"):
            duration = f" for {agenda.span(int(member['stalled_s']))}"
            member["blocker"] = f"No level gained{duration}: {refusal}."
    return roster


def stuck_view(roster: dict, notes: dict | None = None) -> dict:
    """The /api/v2/stuck shape: the stuck members only, longest first, and
    their digest (stuck_digest)."""
    stuck = [m for m in roster["members"] if m["stuck"]]
    stuck.sort(key=lambda m: (m["since"] is None, m["since"] or 0, m["name"]))
    rows = [
        {
            "name": m["name"],
            "step": m["step"],
            "blocker": m["blocker"],
            "since": m["since"],
            "kind": m["stuck_kind"],
            "follows": m["follows"],
            "zone": m.get("zone", ""),
            "guild": m.get("guild", ""),
            "family": m.get("family", ""),
            "online": bool(m.get("online", False)),
            "life": m.get("life"),
            "job": m.get("job", ""),
            "job_answer": m.get("job_answer", ""),
        }
        for m in stuck
    ]
    saved = notes or {}
    for member, row in zip(stuck, rows, strict=True):
        note = saved.get(row["name"])
        waited = _waited(row, roster["checked_at"])
        if (
            note
            and waited is not None
            and _same_since(note.get("since"), row["since"])
            and not (row["kind"] == "stall" and member.get("stalled_s") is None)
        ):
            row["note"] = note
    return {
        "members": rows,
        "digest": stuck_digest(rows, roster["checked_at"]),
        "stalled_families": roster.get("stalled_families", []),
        "checked_at": roster["checked_at"],
        "basis": roster["basis"],
    }


# ------------------------------------------------------------------ handlers --


def _roster_payload(ctx) -> dict:
    # /api/v2/roster and /api/v2/stuck are the same build, and a cold page
    # load asks for both at once (the view and the nav badge): one build
    # serves both when the server shares its reads.
    return shared_build(ctx, "/api/v2/roster", _build_roster)


def _build_roster(ctx) -> dict:
    f = fetch(ctx)
    roster = build(
        f["families"],
        f["guild"],
        f["chars"],
        f["snaps"],
        f["asks"],
        f["facts"],
        f["now_at"],
        f["jobs"],
        f["readings"],
        f.get("moved"),
        f.get("credits"),
        f.get("deaths"),
        f.get("in_run"),
        f.get("leveled"),
        f.get("run_of"),
        f.get("standstill"),
    )
    if any(m["stuck_kind"] == "stall" for m in roster["members"]):
        return _stall_refusal(roster, _stuck_notes(ctx))
    return roster


def roster(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v2/roster: every family-guild member, what each is doing, who is stuck, and which guilds raid."""
    return 200, _roster_payload(ctx)


def stuck(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v2/stuck: the stuck members only, longest first, and their
    digest; measured over-bound rows may also include persisted kind, last
    refusal, first-seen time and last report time."""
    return 200, stuck_view(_roster_payload(ctx), _stuck_notes(ctx))


ROUTES = {"/api/v2/roster": roster, "/api/v2/stuck": stuck}
