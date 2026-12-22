"""Every probe in fixprobes.py can fail, and reads what it says (#4453).

The refusal test runs over the file, so a probe that its fix's own past already
passes cannot merge. The world tests run each probe's own SQL over SQLite, on
rows from before its fix and rows from after it. The members are invented.
"""

import re
import sqlite3
import unittest

import fixproof
import fixprobes
from fixproof import LIVE, NO_CHANCE, NO_EFFECT, Reading, judge
from liveproof.run import check_select_only

HOUR = 3600
LIVE_AT = 10_000_000
PROBES = {p.pr: p for p in fixprobes.PROBES}
COMPLETE, INCOMPLETE = 1, 3

STANDS_THERE = '{"reason":"home is where the character already stands"}'
NEVER = '{"outcome":"refused","reason":"item is a quest item","retry":"never"}'
LATER = '{"outcome":"refused","reason":"character is offline","retry":true}'
TAKEN = '{"outcome":"taken"}'
HANDED_IN = '{"outcome":"handed in"}'
REFUSED = '{"outcome":"refused"}'

SCHEMA = """
CREATE TABLE overseer_command (id INTEGER PRIMARY KEY, target_name, command,
  source, status, result, created_at, kind);
CREATE TABLE overseer_death (character_name, created_at);
CREATE TABLE overseer_raid_seat (name);
CREATE TABLE characters (guid INTEGER PRIMARY KEY, name, level, map);
CREATE TABLE character_queststatus (guid, quest, status);
CREATE TABLE character_queststatus_rewarded (guid, quest);
CREATE TABLE overseer_guild_run (id INTEGER PRIMARY KEY, keyword, members,
  seconds_inside, created_at, guild, proposer, dungeon_by, outcome, deaths, ended_at);
ATTACH ':memory:' AS acore_world;
CREATE TABLE acore_world.quest_template (ID, MinLevel);
CREATE TABLE acore_world.quest_template_addon (ID, AllowableClasses);
INSERT INTO acore_world.quest_template VALUES (8254, 50), (1525, 10), (7848, 55);
INSERT INTO acore_world.quest_template_addon VALUES (8254, 16), (1525, 64), (7848, 0);
"""


def as_sqlite(sql):
    """The probe's MySQL in SQLite's words. Times here are Unix seconds."""
    sql = re.sub(r"FROM_UNIXTIME\((\d+)\)", r"\1", sql)
    sql = re.sub(r"INTERVAL (\d+) HOUR", lambda m: str(int(m[1]) * HOUR), sql)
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
        self.db.create_function("CONCAT", -1, lambda *a: "".join(map(str, a)))
        self.db.executescript(SCHEMA)

    def row(self, action, member, hour, command="", result="", source=""):
        """One guild job row, `hour` hours after the fix went live. `source` is
        another pass's name, for a row that is no guild job's."""
        self.db.execute(
            "INSERT INTO overseer_command (target_name, command, source, status, "
            "result, created_at, kind) VALUES (?, ?, ?, 'delivered', ?, ?, ?)",
            (
                member,
                command,
                source or "guildjobs:%s:%s" % (action, member),
                result,
                LIVE_AT + hour * HOUR,
                action if action == "hearth" else "",
            ),
        )

    def death(self, member, hour):
        self.db.execute(
            "INSERT INTO overseer_death VALUES (?, ?)", (member, LIVE_AT + hour * HOUR)
        )

    def seat(self, guid, name, quests=None, level=60, continent=0, done=()):
        self.db.execute("INSERT INTO overseer_raid_seat VALUES (?)", (name,))
        self.db.execute(
            "INSERT INTO characters VALUES (?, ?, ?, ?)", (guid, name, level, continent)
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


class TheFile(unittest.TestCase):
    def test_no_probe_is_refused(self):
        for probe in fixprobes.PROBES:
            with self.subTest(pr=probe.pr):
                self.assertEqual(fixproof.refusals(probe), [])

    def test_each_fix_has_one_probe(self):
        self.assertEqual(len(PROBES), len(fixprobes.PROBES))

    def test_the_fixes_the_ticket_names_each_have_one(self):
        self.assertLessEqual({4439, 4440, 4442, 4444, 4445, 4446}, set(PROBES))

    def test_every_read_is_one_plain_select(self):
        for probe in fixprobes.PROBES:
            for sql in (
                *fixproof.count_sql(probe, 1, 2),
                fixproof.shown_sql(probe, 1, 2),
            ):
                with self.subTest(pr=probe.pr, sql=sql[:60]):
                    check_select_only(sql)
                    self.assertNotIn("{", sql)

    def test_every_probe_reads_no_chance_on_an_empty_realm(self):
        for probe in fixprobes.PROBES:
            with self.subTest(pr=probe.pr):
                world = World(self, probe)
                self.assertEqual(world.counts(), (0, 0))
                self.assertEqual(world.verdict(), NO_CHANCE)


class StoodStillHearth(unittest.TestCase):
    """#4439: no hearth is asked of a member standing at its bind."""

    def world(self, pointless):
        world = World(self, PROBES[4439])
        for n in range(20):
            world.row("hearth", "Amber", 1 + n / 10, result="{}")
        for _ in range(pointless):
            world.row("hearth", "Birch", 5, result=STANDS_THERE)
        return world

    def test_before_the_fix_it_reads_no_effect_and_shows_the_member(self):
        world = self.world(pointless=2)
        self.assertEqual(world.counts(), (22, 2))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertEqual(world.shown(), ["Birch", "Birch"])

    def test_after_the_fix_it_reads_live(self):
        self.assertEqual(self.world(pointless=0).verdict(), LIVE)

    def test_the_death_loops_hearth_is_another_path(self):
        world = self.world(pointless=0)
        world.death("Cedar", 5)
        world.row("hearth", "Cedar", 6, result=STANDS_THERE)
        self.assertEqual(world.counts(), (20, 0))
        # Three hours after its death a hearth is the stood-still one again.
        world.row("hearth", "Cedar", 8, result=STANDS_THERE)
        self.assertEqual(world.counts(), (21, 1))


class EveryHearth(unittest.TestCase):
    """#4461: no pass asks a hearth of a member standing at its bind."""

    def world(self):
        world = World(self, PROBES[4461])
        for n in range(220):
            world.row("hearth", "Amber", 1 + n / 10, result="{}")
        return world

    def test_before_the_fix_it_reads_no_effect_whoever_asked(self):
        world = self.world()
        world.death("Birch", 4)
        world.row("hearth", "Birch", 5, result=STANDS_THERE)
        world.row("hearth", "Cedar", 6, result=STANDS_THERE, source="strand-hearth")
        self.assertEqual(world.counts(), (222, 2))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertEqual(set(world.shown()), {"Birch", "Cedar"})

    def test_after_the_fix_it_reads_live(self):
        self.assertEqual(self.world().verdict(), LIVE)


class SeatDestroy(unittest.TestCase):
    """#4440: a stack refused for good is not asked again."""

    def test_before_the_fix_it_reads_no_effect(self):
        world = World(self, PROBES[4440])
        for hour in (1, 2, 3):
            world.row("seat-destroy", "Amber", hour, "destroy guid:7", NEVER)
        self.assertEqual(world.counts(), (1, 2))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_after_the_fix_it_reads_live(self):
        world = World(self, PROBES[4440])
        world.row("seat-destroy", "Amber", 1, "destroy guid:7", NEVER)
        world.row("seat-destroy", "Birch", 1, "destroy guid:9", NEVER)
        self.assertEqual(world.counts(), (2, 0))
        self.assertEqual(world.verdict(), LIVE)

    def test_a_refusal_the_world_may_lift_may_be_asked_again(self):
        world = World(self, PROBES[4440])
        world.row("seat-destroy", "Amber", 1, "destroy guid:7", LATER)
        world.row("seat-destroy", "Amber", 2, "destroy guid:7", REFUSED)
        world.row("seat-destroy", "Birch", 1, "destroy guid:9", NEVER)
        world.row("seat-destroy", "Cedar", 2, "destroy guid:9", REFUSED)
        self.assertEqual(world.counts(), (1, 0))


class AttuneWalk(unittest.TestCase):
    """#4442: the walk to the attunement giver has its own allowance."""

    def world(self, sent):
        world = World(self, PROBES[4442])
        for n in range(20):
            world.seat(n, "Seat%d" % n)
        for n in range(sent):
            world.row("attune-walk", "Seat%d" % n, 1)
            world.row("attune-walk", "Seat%d" % n, 3)
        return world

    def test_at_the_old_rate_it_reads_no_effect(self):
        world = self.world(sent=9)
        self.assertEqual(world.counts(), (20, 9))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_with_the_walks_going_out_it_reads_live(self):
        self.assertEqual(self.world(sent=13).verdict(), LIVE)

    def test_a_crossing_is_not_the_walk_and_a_seat_with_the_quest_is_no_chance(self):
        world = World(self, PROBES[4442])
        world.seat(1, "Amber", {7848: INCOMPLETE})
        world.seat(2, "Birch", done=(7487,))
        world.seat(3, "Cedar", level=54)
        world.seat(4, "Dale", continent=1)
        world.row("attune-cross", "Dale", 1)
        self.assertEqual(world.counts(), (0, 0))


class AttuneOutcome(unittest.TestCase):
    """#4444: more seats reach the giver and take the quest."""

    def world(self, took):
        world = World(self, PROBES[4444])
        for n in range(12):
            world.row("attune-walk", "Seat%d" % n, 1)
        for n in range(took):
            world.row("attune", "Seat%d" % n, 2, "take quest:7848", TAKEN)
        return world

    def test_at_the_old_rate_it_reads_no_effect_and_shows_seats_sent(self):
        world = self.world(took=6)
        self.assertEqual(world.counts(), (12, 6))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertEqual(len(world.shown()), fixproof.SHOWN)

    def test_with_more_seats_served_it_reads_live(self):
        world = self.world(took=7)
        world.row("attune", "Seat9", 2, "turnin quest:7848", HANDED_IN)
        self.assertEqual(world.verdict(), LIVE)

    def test_one_seat_taking_it_again_is_one_seat_and_a_refusal_is_none(self):
        world = self.world(took=1)
        world.row("attune", "Seat0", 5, "take quest:7848", TAKEN)
        world.row("attune", "Seat5", 5, "take quest:7848", REFUSED)
        self.assertEqual(world.counts(), (12, 1))


class LateClassQuest(unittest.TestCase):
    """#4445: a complete class quest past the classic cap is handed in."""

    def world(self):
        world = World(self, PROBES[4445])
        world.seat(1, "Amber", {8254: COMPLETE})
        world.seat(2, "Birch", {8254: INCOMPLETE, 1525: COMPLETE, 7848: COMPLETE})
        return world

    def test_before_the_fix_it_reads_no_effect_and_shows_who_waits(self):
        world = self.world()
        world.row("classquest", "Birch", 1, "turnin quest:1525", HANDED_IN)
        world.row("classquest", "Amber", 1, "turnin quest:8254", REFUSED)
        self.assertEqual(world.counts(), (1, 0))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertEqual(world.shown(), ["Amber"])

    def test_after_a_hand_in_it_reads_live(self):
        world = self.world()
        world.row("classquest", "Cedar", 1, "turnin quest:8254", HANDED_IN)
        self.assertEqual(world.counts(), (1, 1))
        self.assertEqual(world.verdict(), LIVE)


class CoreFragment(unittest.TestCase):
    """#4446: a party with a seeker reaches the Core Fragment."""

    PARTY = "Amber:tank:warrior:60,Birch:healer:priest:60"

    def test_a_cleared_run_without_the_fragment_reads_no_effect(self):
        world = World(self, PROBES[4446])
        world.seat(1, "Birch", {7848: INCOMPLETE})
        world.run(1, self.PARTY)
        self.assertEqual(world.counts(), (1, 0))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_a_seeker_with_the_fragment_reads_live(self):
        for has in ({"quests": {7848: COMPLETE}}, {"done": (7848,)}):
            with self.subTest(has=has):
                world = World(self, PROBES[4446])
                world.seat(1, "Birch", **has)
                world.run(1, self.PARTY)
                self.assertEqual(world.counts(), (1, 1))
                self.assertEqual(world.verdict(), LIVE)

    def test_only_a_run_that_got_inside_with_a_seeker_is_a_chance(self):
        world = World(self, PROBES[4446])
        world.seat(1, "Birch", {7848: INCOMPLETE})
        # "Birchy" is another member, whose name starts the same way.
        world.seat(2, "Amber")
        world.run(1, self.PARTY, inside=0)
        world.run(1, self.PARTY, keyword="scholomance")
        world.run(1, "Birchy:tank:warrior:60,Amber:dps:mage:60")
        self.assertEqual(world.counts(), (0, 0))


class CrossingCap(unittest.TestCase):
    """#4459: no planner asks for a crossing the realm has no room for."""

    FULL = '{"reason":"the realm already has as many crossings as it allows"}'

    def world(self, refused):
        world = World(self, PROBES[4459])
        for n in range(40):
            action = ("classquest-cross", "train-cross", "level-cross")[n % 3]
            world.row(action, "Seat%d" % n, 1, "cross-to-map map:1", "{}")
        for n in range(refused):
            command = ("cross-to-map map:0", "ride-to-stop map:1 x:1.0 y:2.0")[n % 2]
            world.row("quester-cross", "Seat%d" % (n % 40), 5, command, self.FULL)
        return world

    def test_at_the_old_rate_it_reads_no_effect(self):
        world = self.world(refused=149)
        self.assertEqual(world.counts(), (40, 149))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_with_the_slots_counted_it_reads_live(self):
        self.assertEqual(self.world(refused=0).verdict(), LIVE)
        self.assertEqual(self.world(refused=24).verdict(), LIVE)
        self.assertEqual(self.world(refused=25).verdict(), NO_EFFECT)

    def test_another_refusal_and_another_row_are_left_out(self):
        world = World(self, PROBES[4459])
        world.row("level-cross", "Amber", 1, "cross-to-map map:1", REFUSED)
        world.row("classquest-walk", "Birch", 1, "walk-to-spawn creature:7", self.FULL)
        self.assertEqual(world.counts(), (1, 0))


class DoorThatShouldRest(unittest.TestCase):
    """#4457: a guild is not sent back to a door it has just lost twice."""

    def world(self):
        return World(self, PROBES[4462])

    def test_a_guild_sent_back_after_every_loss_reads_no_effect(self):
        world = self.world()
        # Two hours apart: the third run on is formed at a door that should rest.
        for n in range(10):
            world.asked(2 * n, "wiped", 20)
        self.assertEqual(world.counts(), (10, 8))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_a_guild_that_leaves_the_door_alone_reads_live(self):
        world = self.world()
        # Two losses, then one try each time the twelve hours are over.
        for hour in (0, 2, 16, 30, 44):
            world.asked(hour, "wiped", 20)
        for n in range(150):
            world.asked(n * 0.3, "cleared", 1, keyword="uldaman")
        self.assertEqual(world.counts(), (155, 0))
        self.assertEqual(world.verdict(), LIVE)

    def test_only_a_costly_loss_behind_two_others_is_counted(self):
        for name, runs in {
            "one loss before it": [(0, "wiped", 20), (2, "wiped", 20)],
            "a clear between": [
                (0, "wiped", 20),
                (2, "cleared", 9),
                (4, "wiped", 20),
                (6, "wiped", 20),
            ],
            "it cost four deaths": [
                (0, "wiped", 20),
                (2, "wiped", 20),
                (4, "stalled", 4),
            ],
            "it cleared": [(0, "wiped", 20), (2, "wiped", 20), (4, "cleared", 9)],
            "the rest was over": [(0, "wiped", 20), (2, "wiped", 20), (15, "wiped", 9)],
        }.items():
            with self.subTest(name):
                world = self.world()
                for run in runs:
                    world.asked(*run)
                self.assertEqual(world.counts()[1], 0)

    def test_another_guilds_losses_are_not_this_ones(self):
        world = self.world()
        world.asked(0, "wiped", 20)
        world.asked(2, "wiped", 20)
        world.asked(4, "wiped", 20, guild="Pines")
        self.assertEqual(world.counts(), (3, 0))


if __name__ == "__main__":
    unittest.main()
