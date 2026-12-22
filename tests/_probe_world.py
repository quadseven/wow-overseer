"""A small realm in SQLite for the fix probes' tests (#4453).

Each probe's own SQL runs over it, on rows from before its fix and rows from after
it. The members are invented.
"""

import json
import math
import re
import sqlite3

import fixproof
from fixproof import Reading, judge

HOUR = 3600
LIVE_AT = 10_000_000
COMPLETE, INCOMPLETE = 1, 3

STANDS_THERE = '{"reason":"home is where the character already stands"}'
NEVER = '{"outcome":"refused","reason":"item is a quest item","retry":"never"}'
LATER = '{"outcome":"refused","reason":"character is offline","retry":true}'
TAKEN = '{"outcome":"taken"}'
HANDED_IN = '{"outcome":"handed in"}'
REFUSED = '{"outcome":"refused"}'

SCHEMA = """
CREATE TABLE overseer_command (id INTEGER PRIMARY KEY, target_name, command,
  source, status, result, created_at, kind, updated_at, target_arg);
CREATE TABLE overseer_death (character_name, created_at);
CREATE TABLE overseer_raid_seat (name);
CREATE TABLE characters (guid INTEGER PRIMARY KEY, name, level, map, class, race);
CREATE TABLE character_spell (guid, spell);
CREATE TABLE guild_member (guildid, guid);
CREATE TABLE character_queststatus (guid, quest, status);
CREATE TABLE character_queststatus_rewarded (guid, quest);
CREATE TABLE overseer_guild_run (id INTEGER PRIMARY KEY, keyword, members,
  seconds_inside, created_at, guild, proposer, dungeon_by, outcome, deaths, ended_at);
CREATE TABLE overseer_roster (name);
ATTACH ':memory:' AS acore_playerbots;
CREATE TABLE acore_playerbots.playerbots_db_store (guid, key, value);
ATTACH ':memory:' AS acore_world;
CREATE TABLE acore_world.quest_template (ID, MinLevel,
  RewardItem1 DEFAULT 0, RewardChoiceItemID1 DEFAULT 0);
CREATE TABLE acore_world.quest_template_addon (ID, AllowableClasses);
CREATE TABLE acore_world.trainer (Id, Type, Requirement);
CREATE TABLE acore_world.trainer_spell (TrainerId, SpellId, ReqLevel, ReqAbility1);
CREATE TABLE acore_world.creature_default_trainer (CreatureId, TrainerId);
CREATE TABLE acore_world.creature (id, map, guid);
CREATE TABLE acore_world.creature_template (entry, faction);
CREATE TABLE acore_world.creature_queststarter (id, quest);
CREATE TABLE acore_world.creature_questender (id, quest);
CREATE TABLE acore_world.factiontemplate_dbc (ID, EnemyGroup);
INSERT INTO acore_world.quest_template (ID, MinLevel)
  VALUES (8254, 50), (1525, 10), (7848, 55);
INSERT INTO acore_world.quest_template_addon VALUES (8254, 16), (1525, 64), (7848, 0);
"""


def as_sqlite(sql):
    """The probe's MySQL in SQLite's words. Times here are Unix seconds."""
    sql = re.sub(r"FROM_UNIXTIME\((\d+)\)", r"\1", sql)
    sql = re.sub(r"INTERVAL (\d+) HOUR", lambda m: str(int(m[1]) * HOUR), sql)
    sql = re.sub(r"INTERVAL (\d+) MINUTE", lambda m: str(int(m[1]) * 60), sql)
    sql = re.sub(
        r"CAST\(SUBSTRING_INDEX\((\S+), '([^']+)', -1\) AS UNSIGNED\)",
        r"CAST(REPLACE(\1, '\2', '') AS INTEGER)",
        sql,
    )
    return re.sub(r" COLLATE utf8mb4_\w+", "", sql).replace("NOW()", "0")


class World:
    """The few tables the probes read, filled for one probe."""

    def __init__(self, case, probe):
        self.probe = probe
        self.db = sqlite3.connect(":memory:")
        case.addCleanup(self.db.close)
        self.db.create_function("UNIX_TIMESTAMP", 1, lambda at: at)
        self.db.create_function("FLOOR", 1, math.floor)
        self.db.create_function("CONCAT", -1, lambda *a: "".join(map(str, a)))
        self.db.executescript(SCHEMA)

    def row(
        self,
        action,
        member,
        hour,
        command="",
        result="",
        source="",
        status="delivered",
        ended=None,
    ):
        """One guild job row, `hour` hours after the fix went live. `source` is
        another pass's name, for a row that is no guild job's. `ended` is the hour
        its last change came."""
        self.db.execute(
            "INSERT INTO overseer_command (target_name, command, source, status, "
            "result, created_at, kind, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                member,
                command,
                source or "guildjobs:%s:%s" % (action, member),
                status,
                result,
                LIVE_AT + hour * HOUR,
                action if action == "hearth" else "",
                LIVE_AT + (hour if ended is None else ended) * HOUR,
            ),
        )

    def trainer_walk(
        self, name, hour, reason, x=0, map_id=609, level=60, status="error", result=None
    ):
        """A class trainer walk `hour` hours after the fix went live that ended
        for `reason`, begun `x` yards along. `result` is another answer."""
        answer = {"reason": reason, "map": map_id, "from": {"x": x, "y": 0, "z": 100}}
        at = LIVE_AT + hour * HOUR
        self.db.execute(
            "INSERT INTO overseer_command (target_name, command, source, kind, "
            "status, target_arg, result, created_at, updated_at) "
            "VALUES (?, 'walk-to-trainer class', ?, 'cast', ?, ?, ?, ?, ?)",
            (
                name,
                "guildtrain:" + name,
                status,
                str(level),
                json.dumps(answer) if result is None else result,
                at,
                at,
            ),
        )

    def quest(self, quest, level, classes, **rewards):
        """A quest of the world, with its reward columns."""
        row = dict(ID=quest, MinLevel=level, **rewards)
        # Column names are this file's callers' own; values are bound.
        self.db.execute(
            "INSERT INTO acore_world.quest_template (%s) VALUES (%s)"  # noqa: S608
            % (", ".join(row), ", ".join("?" * len(row))),
            tuple(row.values()),
        )
        self.db.execute(
            "INSERT INTO acore_world.quest_template_addon VALUES (?, ?)",
            (quest, classes),
        )

    def death(self, member, hour):
        self.db.execute(
            "INSERT INTO overseer_death VALUES (?, ?)", (member, LIVE_AT + hour * HOUR)
        )

    def seat(self, guid, name, quests=None, level=60, continent=0, done=()):
        self.db.execute("INSERT INTO overseer_raid_seat VALUES (?)", (name,))
        self.db.execute(
            "INSERT INTO characters (guid, name, level, map) VALUES (?, ?, ?, ?)",
            (guid, name, level, continent),
        )
        for quest, status in (quests or {}).items():
            self.db.execute(
                "INSERT INTO character_queststatus VALUES (?, ?, ?)",
                (guid, quest, status),
            )
        for quest in done:
            self.db.execute(
                "INSERT INTO character_queststatus_rewarded VALUES (?, ?)",
                (guid, quest),
            )

    def run(self, hour, members, keyword="blackrock-depths", inside=900):
        self.db.execute(
            "INSERT INTO overseer_guild_run (keyword, members, seconds_inside, "
            "created_at) VALUES (?, ?, ?, ?)",
            (keyword, members, inside, LIVE_AT + hour * HOUR),
        )

    def asked(self, hour, outcome, deaths, keyword="scholomance", guild="Oaks"):
        """A run a member's ask chose, formed `hour` hours after the fix went
        live and over an hour later."""
        formed = LIVE_AT + hour * HOUR
        self.db.execute(
            "INSERT INTO overseer_guild_run (keyword, guild, proposer, dungeon_by, "
            "outcome, deaths, created_at, ended_at) "
            "VALUES (?, ?, 'Birch', 'ask', ?, ?, ?, ?)",
            (keyword, guild, outcome, deaths, formed, formed + HOUR),
        )

    def counts(self):
        """(chances, effects) at the end of the probe's first full window."""
        now = LIVE_AT + self.probe.hours * HOUR
        ends = fixproof.window(self.probe, LIVE_AT, now)
        return tuple(
            self.db.execute(as_sqlite(sql)).fetchone()[0]
            for sql in fixproof.count_sql(self.probe, *ends)
        )

    def verdict(self):
        now = LIVE_AT + self.probe.hours * HOUR
        return judge(self.probe, Reading(LIVE_AT, now, *self.counts())).word

    def shown(self):
        now = LIVE_AT + self.probe.hours * HOUR
        ends = fixproof.window(self.probe, LIVE_AT, now)
        sql = as_sqlite(fixproof.shown_sql(self.probe, *ends))
        return [member for _id, member, _at in self.db.execute(sql)]
