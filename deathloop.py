"""A member that keeps dying in one zone without gaining a level (#1464).

WHY THIS EXISTS. Measured on the dev realm on 2026-10-25: Cave's lowest member,
a level 21 priest, died 167 times in a day and stayed level 21, four to ten
deaths every hour, nearly all in Redridge Mountains and the Wetlands, half of
them to Great Goretusks four levels under it. The stuck reader counted no
deaths, so it listed two other members and not this one, and no step ever
walked it out: its own AI kept picking the same zone after every spirit
healer and corpse run. A player who dies five times in an hour in one place
stops, goes to town, and quests somewhere else.

WHAT A DEATH LOOP IS (`loops`). Read off overseer_death, the module's own row
per death with the level and zone recorded at the moment of death:

  * MIN_DEATHS or more deaths in one zone within WINDOW_SECONDS of each
    other,
  * every one of them at the same level, and the member's level now still
    that level (no level was gained in the hour, or since),
  * and the member's newest death in that zone under QUIET_SECONDS old.

So the entry clears by itself once the member gains a level or goes
QUIET_SECONDS without dying in the loop zone. The quiet clock is the zone's
own (#1569): a member that left the zone and died once or twice elsewhere is
out of the loop, where a clock over every zone kept a loop three hours old
listed. Nothing is kept between passes: each read sees the last READ_SECONDS
of deaths and judges them again.

A SLOW LOOP (#2615). Measured on 2026-11-15 over a day of overseer_death: 5 of
the 69 members with 24 or more deaths were never a loop by the rule above,
because they die one to two times an hour and never five (one died 32 times
to the same guard at the same three places). `loops(..., slow=True)` adds a
second rule for a reader that asks for it and reads SLOW_READ_SECONDS of
rows: SLOW_MIN_DEATHS or more deaths in one zone within SLOW_WINDOW_SECONDS of
the zone's newest death, all at the member's level now, the newest under the
same QUIET_SECONDS clock. Its sentence says "in a day" (`Loop.slow`). The
hourly rule is judged first and over the same READ_SECONDS of rows as ever,
so the longer read never widens it. Only the stuck reader asks for it; what
the guild jobs pass does with a slow loop is that pass's own decision, and
its reads keep the default.

WHAT IT IS FOR. The stuck reader (apiv2/members.py) lists the member with kind
KIND and the blocker sentence (`Loop.blocker`), and the guild jobs pass
(guildjobs.death_loop_step) sends the member to town and plans its next quest
hub outside the zone.

PURE: rows in, loops out. No MySQL, no clock: SQL returns each death's age in
seconds, measured by the database's own clock.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace

import levelroute

# Five deaths in one zone inside an hour is a loop.
MIN_DEATHS = 5
WINDOW_SECONDS = 3600
# Three deaths in one zone inside an hour is a loop forming (#3196): flagged for
# the hold, never escaped.
FORMING_DEATHS = 3
# A member that has not died for this long is out of the loop.
QUIET_SECONDS = 2 * 3600
# How far back the deaths are read: a window that ended up to QUIET_SECONDS ago
# is still seen whole.
READ_SECONDS = WINDOW_SECONDS + QUIET_SECONDS
# A dozen deaths in one zone inside a day is a slow loop (#2615).
SLOW_MIN_DEATHS = 12
SLOW_WINDOW_SECONDS = 24 * 3600
# How far back a reader that judges slow loops reads, by the same reasoning.
SLOW_READ_SECONDS = SLOW_WINDOW_SECONDS + QUIET_SECONDS
# A formed loop leaves its zone avoided for this long after the member's newest
# death there, or until a level gain, whichever comes first (#2591, #3703): a
# level-60 member never gains a level, so "until a level gain" alone would ban
# it from the zone for ever. Under SLOW_READ_SECONDS, which is what is read.
AVOID_SECONDS = 24 * 3600
# A risk judged from deaths this fresh only: an old pair of deaths is no risk.
RISK_READ_SECONDS = WINDOW_SECONDS
# The stuck reader's kind for the entry.
KIND = "death-loop"
# The stuck reader's kind for a loop whose member is inside a live guild run: a
# whole party wiping on a run's trash is the run's cause, not one bot's habit,
# and it is still counted as stuck, under its own kind and its own digest line.
RUN_KIND = "run-wipe"
# Level-60 solo jobless open-world shut-zone rules (#4341):
#   - per member: two idle open-world deaths in one zone inside 24 hours shut it;
#   - guild experience: ten distinct level-60 members dying alone and jobless in
#     one open-world zone inside 24 hours shut it for every level-60 member;
#   - floor: never shut more than leaves this many zones of the member's level open.
IDLE_CAP_MIN_DEATHS = 2
GUILD_ZONE_MIN_MEMBERS = 10
IDLE_CAP_MIN_OPEN_ZONES = 2
OPEN_WORLD_MAPS = frozenset({0, 1})

SQL = (
    "SELECT character_name AS name, zone, map, level, killer_name AS killer, "
    "job, travel_target, grouped, "
    "TIMESTAMPDIFF(SECOND, created_at, NOW()) AS age, "
    "UNIX_TIMESTAMP(created_at) AS at FROM overseer_death "
    "WHERE character_name IN ({holes}) "
    "AND created_at > NOW() - INTERVAL %s SECOND ORDER BY id"
)

GUILD_EXPERIENCE_SQL = (
    "SELECT d.zone, COUNT(*) AS deaths, "
    "COUNT(DISTINCT d.character_name) AS who, "
    "MIN(TIMESTAMPDIFF(SECOND, d.created_at, NOW())) AS newest_age "
    "FROM overseer_death d "
    "JOIN guild_member gm ON gm.guid = d.character_guid "
    "WHERE d.created_at > NOW() - INTERVAL %s SECOND "
    "AND d.map IN (0, 1) AND d.level >= %s "
    "AND d.grouped = 0 AND d.job = '' AND d.travel_target = '' "
    "GROUP BY d.zone"
)


@dataclass(frozen=True)
class Loop:
    """One member's death loop: where, how many deaths, to what, at what level.

    `first_age` and `last_age` are the seconds since the window's oldest and
    newest death. `slow` is the day-long rule (#2615), and words the reason."""

    name: str
    zone: int
    map_id: int
    deaths: int
    killer: str
    level: int
    first_age: int
    last_age: int
    slow: bool = False
    run: int = 0
    first_at: int | None = None

    @property
    def place(self) -> str:
        return levelroute.zone_name(self.zone, self.map_id)

    def reason(self) -> str:
        """'died 7 times in Redridge Mountains within an hour, mostly to Great
        Goretusk, with no level gained'; a slow loop says 'in a day'. A member
        inside a live guild run (`run`) says 'run wipe (run 6257): ' first."""
        killer = ", mostly to %s" % self.killer if self.killer else ""
        said = "died %d times in %s %s%s, with no level gained" % (
            self.deaths,
            self.place,
            "in a day" if self.slow else "within an hour",
            killer,
        )
        return "run wipe (run %d): %s" % (self.run, said) if self.run else said

    def blocker(self) -> str:
        """The stuck reader's sentence: `reason`, capitalised, with a stop."""
        reason = self.reason()
        return reason[0].upper() + reason[1:] + "."


@dataclass(frozen=True)
class _Death:
    age: int
    zone: int
    map_id: int
    level: int
    killer: str
    at: int | None = None
    job: str | None = None
    travel_target: str | None = None
    grouped: bool = False


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _opt_str(value) -> str | None:
    return None if value is None else str(value).strip()


def _deaths_of(rows) -> dict:
    """name -> its deaths, newest first. A row without an age is skipped."""
    out: dict = {}
    for row in rows or ():
        name = str(row.get("name") or "")
        age = row.get("age")
        if not name or age is None:
            continue
        at = row.get("at")
        grouped = row.get("grouped")
        out.setdefault(name, []).append(
            _Death(
                age=max(0, _int(age)),
                zone=_int(row.get("zone")),
                map_id=_int(row.get("map")),
                level=_int(row.get("level")),
                killer=str(row.get("killer") or ""),
                at=_int(at) if at is not None else None,
                job=_opt_str(row.get("job")),
                travel_target=_opt_str(row.get("travel_target")),
                grouped=bool(_int(grouped)) if grouped is not None else False,
            )
        )
    for deaths in out.values():
        deaths.sort(key=lambda d: d.age)
    return out


def _top_killer(window) -> str:
    """The killer named most often in the window, the newest of a tie."""
    counts = Counter(d.killer for d in window if d.killer)
    if not counts:
        return ""
    newest = {}
    for d in window:
        newest.setdefault(d.killer, d.age)
    return min(counts, key=lambda k: (-counts[k], newest[k], k))


def _zone_loop(name, deaths, level_now, min_deaths=MIN_DEATHS) -> Loop | None:
    """The newest window of one zone's deaths (newest first) that is a loop."""
    for i, newest in enumerate(deaths):
        window = [d for d in deaths[i:] if d.age - newest.age <= WINDOW_SECONDS]
        if len(window) < min_deaths:
            continue
        levels = {d.level for d in window}
        if len(levels) != 1:
            continue
        level = levels.pop()
        if level_now is not None and int(level_now) != level:
            continue
        return Loop(
            name=name,
            zone=newest.zone,
            map_id=newest.map_id,
            deaths=len(window),
            killer=_top_killer(window),
            level=level,
            first_age=window[-1].age,
            last_age=newest.age,
            first_at=window[-1].at,
        )
    return None


def _slow_streak(deaths, level_now) -> list:
    """The deaths (newest first) the day-long rules count: back from the newest
    over SLOW_WINDOW_SECONDS, ended by the first death at another level, and
    none at all once the member's level has moved on."""
    newest = deaths[0]
    if level_now is not None and int(level_now) != newest.level:
        return []
    streak = []
    for d in deaths:
        if d.age - newest.age > SLOW_WINDOW_SECONDS or d.level != newest.level:
            break
        streak.append(d)
    return streak


def _slow_zone_loop(name, deaths, level_now) -> Loop | None:
    """The slow loop in one zone's deaths (newest first), or None (#2615).

    Counted from the zone's newest death back over SLOW_WINDOW_SECONDS, and
    only while the level holds: a death at another level ends the count, so a
    level gained inside the day starts it again."""
    window = _slow_streak(deaths, level_now)
    if len(window) < SLOW_MIN_DEATHS:
        return None
    newest = window[0]
    return Loop(
        name=name,
        zone=newest.zone,
        map_id=newest.map_id,
        deaths=len(window),
        killer=_top_killer(window),
        level=newest.level,
        first_age=window[-1].age,
        last_age=newest.age,
        slow=True,
        first_at=window[-1].at,
    )


RISK_WINDOW_SECONDS = 30 * 60
RISK_DEATHS = 3


@dataclass(frozen=True)
class Risk:
    """One member heading into a death loop (#2591): where its newest death
    was, how many deaths the trigger counts, to what, at what level, and the
    trigger phrase naming the rule that flagged it."""

    name: str
    zone: int
    map_id: int
    deaths: int
    killer: str
    level: int
    first_age: int
    last_age: int
    trigger: str

    @property
    def place(self) -> str:
        return levelroute.zone_name(self.zone, self.map_id)

    def reason(self) -> str:
        return "%s, with no level gained" % self.trigger

    def blocker(self) -> str:
        reason = self.reason()
        return reason[0].upper() + reason[1:] + "."


def _risk_at(name, window, trigger) -> Risk:
    newest = window[0]
    return Risk(
        name=name,
        zone=newest.zone,
        map_id=newest.map_id,
        deaths=len(window),
        killer=_top_killer(window),
        level=newest.level,
        first_age=window[-1].age,
        last_age=newest.age,
        trigger=trigger,
    )


def _anchored_window(deaths, span):
    """The deaths within `span` seconds of the newest one (deaths[0])."""
    return [d for d in deaths if d.age - deaths[0].age <= span]


def _level_flat(window, level_now) -> bool:
    """Every death in the window is at one level, and the member's level
    now is still that level: a level gained since the first of those
    deaths clears the risk, as it clears a loop."""
    return len({d.level for d in window}) == 1 and (
        level_now is None or int(level_now) == window[0].level
    )


def _same_killer_risk(name, window) -> Risk | None:
    """The risk when one killer killed the member twice in the window."""
    killers = Counter(d.killer for d in window if d.killer)
    if killers and max(killers.values()) >= 2:
        group = [d for d in window if d.killer == _top_killer(window)]
        return _risk_at(
            name,
            group,
            "died %d times to the same killer within 30 minutes" % len(group),
        )
    return None


def _same_zone_risk(name, window) -> Risk | None:
    """The risk when one zone saw the member die twice in the window."""
    zones = Counter(d.zone for d in window if d.zone)
    if zones and max(zones.values()) >= 2:
        zone = max(zones, key=lambda z: zones[z])
        group = [d for d in window if d.zone == zone]
        return _risk_at(
            name, group, "died %d times in the same zone within 30 minutes" % len(group)
        )
    return None


def _window_risk(name, deaths, level_now) -> Risk | None:
    """The risk in the window anchored at deaths[0] (newest first), or None.

    A window counts only when every death in it is at one level and the
    member's level now is still that level: a level gained since the first
    of those deaths clears the risk, as it clears a loop."""
    window = _anchored_window(deaths, WINDOW_SECONDS)
    if len(window) >= RISK_DEATHS and _level_flat(window, level_now):
        return _risk_at(name, window, "died %d times within an hour" % len(window))
    window = _anchored_window(deaths, RISK_WINDOW_SECONDS)
    if len(window) < 2 or not _level_flat(window, level_now):
        return None
    return _same_killer_risk(name, window) or _same_zone_risk(name, window)


def risks(rows, levels=None) -> dict:
    """name -> Risk for every member heading into a death loop (#2591).

    At risk when (a) two or more deaths to the same killer or in the same
    zone within 30 minutes, or (b) three or more deaths across any zones
    within an hour, in each case with no level gained since the first of
    those deaths. Pure, like `loops`: rows in, risk entries out."""
    levels = levels or {}
    out = {}
    for name, deaths in _deaths_of(rows).items():
        for i in range(len(deaths)):
            found = _window_risk(name, deaths[i:], levels.get(name))
            if found is not None:
                out[name] = found
                break
    return out


def _rover_zones(deaths, level_now) -> set:
    """The zones a day of same-level deaths spread over zones leaves avoided.

    A rover (#4341) dies all day at one level without ever reaching a per-zone
    rule, so those rules hold out nothing and the member keeps walking back
    into the same zones. This reads the slow rule's streak over the member's
    whole death list: SLOW_MIN_DEATHS or more hold out every zone that took
    one. A level gain clears it, and so do AVOID_SECONDS without a death
    anywhere. Pure."""
    if deaths[0].age > AVOID_SECONDS:
        return set()
    streak = _slow_streak(deaths, level_now)
    if len(streak) < SLOW_MIN_DEATHS:
        return set()
    return {d.zone for d in streak if d.zone}


def avoided_zones(rows, levels=None) -> dict:
    """name -> the zones a formed loop leaves avoided until a level gain.

    `loops` clears on its quiet window alone; a loop's zone stays avoided
    after that window lapses (#2591), so this read ignores the quiet clock
    and judges every window the rows hold. A level gained since the loop
    (the member's level now differs from the loop's) clears the avoidance, and
    so does AVOID_SECONDS without a death in the zone. The slow rule counts
    too (#3664): a member dying a dozen times a day in one zone, never five in
    an hour, is still held out of it for the same bound. And the rover rule
    (#4341) counts the member's whole day: a dozen same-level deaths spread
    over zones - none of them twelve in one, so no per-zone rule fires - hold
    out every zone that took one. The stuck listing stays zone-keyed: this
    widens only what the contract holds out, never what a reader lists."""
    levels = levels or {}
    out = {}
    for name, deaths in _deaths_of(rows).items():
        by_zone: dict = {}
        for d in deaths:
            by_zone.setdefault(d.zone, []).append(d)
        zones = {
            zone
            for zone, zone_deaths in by_zone.items()
            if zone
            and zone_deaths[0].age <= AVOID_SECONDS
            and (
                _zone_loop(name, zone_deaths, levels.get(name)) is not None
                or _slow_zone_loop(name, zone_deaths, levels.get(name)) is not None
            )
        } | _rover_zones(deaths, levels.get(name))
        if zones:
            out[name] = zones
    return out


def _is_idle_cap_open_death(d: _Death, level_now=None) -> bool:
    """Whether `d` is a solo, jobless, no-travel open-world death at the level cap
    within AVOID_SECONDS (#4341)."""
    if d.zone <= 0 or d.map_id not in OPEN_WORLD_MAPS or d.age > AVOID_SECONDS:
        return False
    if d.level < levelroute.LEVEL_CAP:
        return False
    if level_now is not None and int(level_now) != d.level:
        return False
    return d.job == "" and d.travel_target == "" and not d.grouped


def deadly_homes(rows, levels, home_zones, excluded=()) -> dict:
    """name -> the zone its hearthstone is bound in, for a level-60 member that
    zone killed alone and jobless as often as shuts any other zone (#3844).

    idle_shut_zones never shuts the zone of a member's own inn (Guard 3), so its
    own wandering may go on there; the stone bound there is still a bad one."""
    out = {}
    for name, deaths in _deaths_of(rows).items():
        home = _int((home_zones or {}).get(name))
        if home <= 0 or name in excluded:
            continue
        if home in _personal_idle_zones(deaths, (levels or {}).get(name)):
            out[name] = home
    return out


def guild_deadly_zones(rows, *, guild_zones=None) -> dict:
    """zone -> (deaths_per_member, newest_age) for open-world zones where at
    least GUILD_ZONE_MIN_MEMBERS distinct level-60 members died alone and
    jobless within AVOID_SECONDS (#4341). Pure."""
    if guild_zones is not None:
        out = {}
        for row in guild_zones:
            zone = _int(row.get("zone"))
            who = _int(row.get("who"))
            deaths = _int(row.get("deaths"))
            age = max(0, _int(row.get("newest_age"), AVOID_SECONDS))
            if zone > 0 and who >= GUILD_ZONE_MIN_MEMBERS and age <= AVOID_SECONDS:
                out[zone] = (deaths / who, age)
        return out
    by_zone: dict = {}
    for name, deaths in _deaths_of(rows).items():
        for d in deaths:
            if not _is_idle_cap_open_death(d):
                continue
            stat = by_zone.setdefault(d.zone, [0, set(), d.age])
            stat[0] += 1
            stat[1].add(name)
            stat[2] = min(stat[2], d.age)
    return {
        zone: (count / len(members), newest_age)
        for zone, (count, members, newest_age) in by_zone.items()
        if len(members) >= GUILD_ZONE_MIN_MEMBERS
    }


def _personal_idle_zones(deaths, level_now) -> dict:
    """zone -> (deaths_count, newest_age) for one member's >=2 idle open-world
    cap deaths in 24h."""
    by_zone: dict = {}
    for d in deaths:
        if not _is_idle_cap_open_death(d, level_now):
            continue
        by_zone.setdefault(d.zone, []).append(d)
    return {
        zone: (len(z_deaths), z_deaths[0].age)
        for zone, z_deaths in by_zone.items()
        if len(z_deaths) >= IDLE_CAP_MIN_DEATHS
    }


def _cap_shut_zones(personal, guild_deadly, open_pool, base_shut) -> set:
    """Apply the two-open-zones floor (Guard 2): never shut more than leaves
    IDLE_CAP_MIN_OPEN_ZONES of `open_pool` open. When the cap bites, fewest
    deaths/member opens first for guild-experience zones, and oldest newest-death
    opens first for personal-only zones."""
    candidates = set(personal) | set(guild_deadly)
    if not open_pool:
        return candidates
    outside_pool = candidates - open_pool
    in_pool = list((candidates & open_pool) - base_shut)
    allowed_extra = max(0, len(open_pool - base_shut) - IDLE_CAP_MIN_OPEN_ZONES)
    if len(in_pool) <= allowed_extra:
        return outside_pool | set(in_pool)
    if guild_deadly:
        in_pool.sort(
            key=lambda z: (
                -(guild_deadly[z][0] if z in guild_deadly else float(personal[z][0])),
                guild_deadly[z][1] if z in guild_deadly else personal[z][1],
                z,
            )
        )
    else:
        in_pool.sort(key=lambda z: (personal[z][1], -personal[z][0], z))
    return outside_pool | set(in_pool[:allowed_extra])


def idle_shut_zones(
    rows,
    levels=None,
    *,
    home_zones=None,
    level_zones=None,
    already_avoided=None,
    guild_zones=None,
    excluded=(),
) -> dict:
    """name -> set of open-world zones shut for a level-60 member with no job
    and no travel target (#4341).

    Combines per-member experience (>= IDLE_CAP_MIN_DEATHS idle open-world
    deaths in 24h) and guild experience (>= GUILD_ZONE_MIN_MEMBERS distinct
    level-60 members dying alone and jobless in 24h), subject to:
      - Guard (1): non-idle / grouped / errand / quest / raid deaths excluded;
      - Guard (2): never shut more than leaves IDLE_CAP_MIN_OPEN_ZONES open;
      - Guard (3): the member's inn zone (`home_zones`) is never shut;
      - Guard (4): members in `excluded` (raid seats of an order under way)
        are left alone.
    Pure: rows in, shut zones out."""
    levels = levels or {}
    home_zones = home_zones or {}
    level_zones = level_zones or {}
    already_avoided = already_avoided or {}
    excluded_set = {str(n) for n in excluded or ()}
    by_member = _deaths_of(rows)
    guild_deadly = guild_deadly_zones(rows, guild_zones=guild_zones)
    names = sorted((set(levels) | set(by_member)) - excluded_set)
    out = {}
    for name in names:
        level_now = levels.get(name)
        if level_now is not None and int(level_now) < levelroute.LEVEL_CAP:
            continue
        if level_now is None and not by_member.get(name):
            continue
        personal = _personal_idle_zones(by_member.get(name, ()), level_now)
        home = _int(home_zones.get(name))
        if home > 0:
            personal.pop(home, None)
        member_guild = {z: v for z, v in guild_deadly.items() if z != home}
        if not personal and not member_guild:
            continue
        open_pool = {int(z) for z in level_zones.get(name, ()) if int(z) > 0}
        base_shut = {int(z) for z in already_avoided.get(name, ()) if int(z) > 0}
        shut = _cap_shut_zones(personal, member_guild, open_pool, base_shut)
        if shut:
            out[name] = shut
    return out


def judge(rows, levels=None) -> tuple:
    """(loops, risks, avoided) for one read of SLOW_READ_SECONDS of deaths.

    The guild jobs pass's single judgement (#2152, #2591): the loops with the
    slow rule, the risks over only the newest RISK_READ_SECONDS of rows, and
    the zones left avoided (bounded by AVOID_SECONDS). Pure."""
    rows = list(rows or ())
    fresh = [
        r
        for r in rows
        if _int(r.get("age"), RISK_READ_SECONDS + 1) <= RISK_READ_SECONDS
    ]
    return (
        loops(rows, levels, slow=True),
        risks(fresh, levels),
        avoided_zones(rows, levels),
    )


def _zone_found(name, zone_deaths, level_now, slow) -> Loop | None:
    """One zone's loop: the hourly rule over its READ_SECONDS of deaths, as
    every read has judged it, and with `slow` the day-long rule after it."""
    recent = [d for d in zone_deaths if d.age <= READ_SECONDS] if slow else zone_deaths
    found = _zone_loop(name, recent, level_now)
    if found is None and slow:
        found = _slow_zone_loop(name, zone_deaths, level_now)
    return found


def loops(rows, levels=None, slow=False) -> dict:
    """name -> Loop for every member of SQL's rows in a death loop.

    `levels` is name -> the member's level now; a member it does not name is
    judged by its deaths' levels alone. `slow` also judges the day-long rule
    (#2615) and expects SLOW_READ_SECONDS of rows; the hourly rule still sees
    only the newest READ_SECONDS of them."""
    levels = levels or {}
    out = {}
    for name, deaths in _deaths_of(rows).items():
        by_zone: dict = {}
        for d in deaths:
            by_zone.setdefault(d.zone, []).append(d)
        # The quiet clock is each zone's own (#1569): deaths elsewhere do not
        # keep a zone the member has left listed.
        found = [
            loop
            for zone, zone_deaths in by_zone.items()
            if zone and zone_deaths[0].age <= QUIET_SECONDS
            for loop in (_zone_found(name, zone_deaths, levels.get(name), slow),)
            if loop is not None
        ]
        if found:
            out[name] = min(
                found, key=lambda lp: (lp.slow, lp.last_age, -lp.deaths, lp.zone)
            )
    return out


def forming(rows, levels=None) -> dict:
    """name -> the newest zone's Loop at FORMING_DEATHS or more deaths (#3196).

    The realm's death-loop figure counts three deaths in one zone inside an
    hour; `loops` judges five. This is the same rule as `loops` (one level, the
    level held, the zone's own quiet clock) at the lower count, for the flag
    that holds the member's own wandering (deathhold.plan) only. It never feeds
    the escape step. The member's newest zone wins, so a member that moved on
    to a second zone is flagged there. Pure."""
    levels = levels or {}
    out = {}
    for name, deaths in _deaths_of(rows).items():
        by_zone: dict = {}
        for d in deaths:
            by_zone.setdefault(d.zone, []).append(d)
        found = [
            loop
            for zone, zone_deaths in by_zone.items()
            if zone and zone_deaths[0].age <= QUIET_SECONDS
            for loop in (
                _zone_loop(name, zone_deaths, levels.get(name), FORMING_DEATHS),
            )
            if loop is not None
        ]
        if found:
            out[name] = min(found, key=lambda lp: (lp.last_age, -lp.deaths, lp.zone))
    return out


def tag_runs(found, run_of) -> dict:
    """`found` (name -> Loop) with each member inside a live guild run tagged
    with that run's number (name -> run id in `run_of`). Never drops or adds a
    loop: a wipe is still counted, only named. Pure."""
    run_of = run_of or {}
    return {
        name: replace(loop, run=int(run_of[name])) if run_of.get(name) else loop
        for name, loop in (found or {}).items()
    }


# Members of one run that must each be looping before the run itself is judged
# to be wiping: one looping member is that member's habit, not the run's.
RUN_WIPE_MIN_MEMBERS = 2
# Two separate wipe waves in one live guild run step the run down (#2422):
# each wave is at least WIPE_WAVE_MIN_MEMBERS distinct members of that run
# dying inside the run's map within WIPE_WAVE_WINDOW_SECONDS of each other.
WIPE_WAVE_MIN_MEMBERS = 3
WIPE_WAVE_WINDOW_SECONDS = 120
RUN_WIPE_WAVES = 2
# One member dying this many times inside the run's map since the last boss
# (or since entry) with no boss killed since steps the run down (#2422).
LONE_MEMBER_WIPE_DEATHS = 4


@dataclass(frozen=True)
class RunStepDown:
    """One run's step-down decision: which run, which members, why."""

    run: int
    members: tuple
    zone: int
    deaths: int
    waves: int = 0
    lone_member: str = ""

    def reason(self) -> str:
        if self.waves >= RUN_WIPE_WAVES:
            return (
                f"run wipe (run {self.run}): {self.waves} wipe waves "
                f"({len(self.members)} members, {self.deaths} deaths); "
                f"stepping the run down once"
            )
        if self.lone_member:
            return (
                f"run wipe (run {self.run}): {self.lone_member} died "
                f"{self.deaths} times with no boss down since; "
                f"stepping the run down once"
            )
        return (
            f"run wipe (run {self.run}): {len(self.members)} members died "
            f"{self.deaths} times in all; stepping the run down once"
        )


def _death_time(row: dict) -> int | None:
    """Monotonic death timestamp in seconds from DB `at` or `-age`."""
    at = row.get("at")
    if isinstance(at, int) and not isinstance(at, bool):
        return at
    if isinstance(at, str) and at.strip().isdecimal():
        return int(at.strip())
    age = row.get("age")
    if isinstance(age, int) and not isinstance(age, bool) and age >= 0:
        return -age
    if isinstance(age, str) and age.strip().isdecimal():
        return -int(age.strip())
    return None


def run_wipe_wave_step_downs(
    death_rows,
    run_of,
    *,
    min_members: int = WIPE_WAVE_MIN_MEMBERS,
    window_seconds: int = WIPE_WAVE_WINDOW_SECONDS,
    min_waves: int = RUN_WIPE_WAVES,
) -> dict:
    """run id -> RunStepDown for each live guild run with at least `min_waves`
    separate wipe waves inside the run's map (#2422).

    Each wave is at least `min_members` distinct members of that run dying
    within `window_seconds` of the wave's first death; waves are disjoint so
    one 5-member wipe counts once. Computed solely from death timestamps and
    `run_of` (no in-memory state across bridge restarts). Pure.
    """
    if not death_rows or not run_of:
        return {}
    by_run: dict[int, list[tuple[int, str, int]]] = {}
    for row in death_rows:
        name = str(row.get("name") or "")
        run_id = int(run_of.get(name) or 0)
        if not name or run_id <= 0:
            continue
        when = _death_time(row)
        if when is None:
            continue
        zone = int(row.get("zone") or 0)
        by_run.setdefault(run_id, []).append((when, name, zone))
    out: dict[int, RunStepDown] = {}
    for run_id, events in by_run.items():
        events.sort(key=lambda item: (item[0], item[1]))
        waves = 0
        wave_members: set[str] = set()
        zones: list[int] = []
        i = 0
        n = len(events)
        while i < n:
            start = events[i][0]
            j = i
            while j + 1 < n and events[j + 1][0] - start <= window_seconds:
                j += 1
            distinct = {events[k][1] for k in range(i, j + 1)}
            if len(distinct) >= min_members:
                waves += 1
                wave_members.update(distinct)
                zones.extend(events[k][2] for k in range(i, j + 1))
                i = j + 1
            else:
                i += 1
        if waves >= min_waves:
            out[run_id] = RunStepDown(
                run=run_id,
                members=tuple(sorted(wave_members)),
                zone=max(set(zones), key=zones.count) if zones else 0,
                deaths=n,
                waves=waves,
            )
    return out


def _death_age(row: dict) -> int | None:
    """Non-negative death age in seconds from DB `age`, or None."""
    age = row.get("age")
    if isinstance(age, int) and not isinstance(age, bool) and age >= 0:
        return age
    if isinstance(age, str) and age.strip().isdecimal():
        return int(age.strip())
    return None


def run_lone_member_step_downs(
    death_rows,
    run_of,
    *,
    min_deaths: int = LONE_MEMBER_WIPE_DEATHS,
    since_age: dict | None = None,
) -> dict:
    """run id -> RunStepDown when any single member of a live guild run has
    at least `min_deaths` deaths inside the run's map since the last boss kill
    (`since_age[run_id]`, when set) or since entry (#2422). Pure."""
    if not death_rows or not run_of:
        return {}
    by_run_member: dict[int, dict[str, list[int]]] = {}
    for row in death_rows:
        name = str(row.get("name") or "")
        run_id = int(run_of.get(name) or 0)
        if not name or run_id <= 0:
            continue
        limit = since_age.get(run_id) if since_age else None
        if limit is not None:
            age = _death_age(row)
            if age is None or age >= limit:
                continue
        zone = int(row.get("zone") or 0)
        by_run_member.setdefault(run_id, {}).setdefault(name, []).append(zone)
    out: dict[int, RunStepDown] = {}
    for run_id, per_member in by_run_member.items():
        ranked = [
            (len(zones), name, zones)
            for name, zones in per_member.items()
            if len(zones) >= min_deaths
        ]
        if not ranked:
            continue
        ranked.sort(key=lambda item: (-item[0], item[1]))
        count, member, zones = ranked[0]
        out[run_id] = RunStepDown(
            run=run_id,
            members=(member,),
            zone=max(set(zones), key=zones.count) if zones else 0,
            deaths=count,
            lone_member=member,
        )
    return out


def run_step_downs(found, min_members=RUN_WIPE_MIN_MEMBERS) -> dict:
    """run id -> RunStepDown for each run whose tagged loops (see `tag_runs`)
    number at least `min_members`. The loops already crossed the reader's
    threshold, so no second threshold is applied. Loops outside a run
    (`run == 0`) are never grouped, and a run with one looping member yields
    nothing. Pure: it decides, it writes nothing."""
    by_run = {}
    for loop in (found or {}).values():
        if loop.run:
            by_run.setdefault(loop.run, []).append(loop)
    out = {}
    for run, loops_ in by_run.items():
        if len(loops_) < min_members:
            continue
        zones = sorted(lp.zone for lp in loops_)
        out[run] = RunStepDown(
            run=run,
            members=tuple(sorted(lp.name for lp in loops_)),
            zone=max(set(zones), key=zones.count),
            deaths=sum(lp.deaths for lp in loops_),
        )
    return out
