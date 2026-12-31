"""Boss credit is read where the core writes it in the old dungeons.

`log_encounter` is filled in Wrath raids only. 24 trials took their credit from it
and could never pass; one compared a death to its empty time and could never fail.
"""

import calendar
import pathlib
import re
import sqlite3
import time
import unittest

from ephemeral import anchors, dbschema, gamedata, lint
from ephemeral.miniyaml import loads

from test_eph_judge import HANDOFF, Clock, FakeWorld, run

ROOT = pathlib.Path(__file__).resolve().parents[1]
DECREES = sorted((ROOT / "data" / "decrees").glob("*.yaml"))
SCHEMA = dbschema.Schema.load()
ANCHORS = anchors.Anchors.load()


def shipped(name):
    return loads((ROOT / "data" / "decrees" / f"{name}.yaml").read_text("utf-8"))


def errors(d):
    return [
        str(f) for f in lint.lint_document(d, ANCHORS, SCHEMA) if f.level == "error"
    ]


class LintTest(unittest.TestCase):
    def with_sql(self, sql):
        d = shipped("deadmines-gunpowder-no-opener")
        d["observe"].append(
            {"name": "added", "role": "check", "when": "end", "sql": sql, "expect": {"rows": 0}}
        )  # fmt: skip
        return [e for e in errors(d) if "[credit]" in e]

    def test_the_table_is_refused_on_every_map_a_trial_may_arrange(self):
        for map_id in sorted(gamedata.INSTANCE_MAPS.values()):
            with self.subTest(map_id=map_id):
                sql = f"SELECT 1 FROM log_encounter WHERE map = {map_id}"  # noqa: S608 - a map ID of ours
                self.assertEqual(len(self.with_sql(sql)), 1)

    def test_it_is_refused_with_no_map_and_inside_a_subquery(self):
        for sql in (
            "SELECT 1 FROM log_encounter WHERE time >= @t0",
            "SELECT 1 FROM overseer_death d WHERE d.created_at >= "
            "(SELECT MAX(e.time) FROM log_encounter e WHERE e.map = 230)",
            "SELECT 1 FROM log_encounter e WHERE e.map = 603 OR e.map = 230",
        ):
            with self.subTest(sql=sql):
                self.assertEqual(len(self.with_sql(sql)), 1)

    def test_a_wrath_raid_and_a_mere_word_pass(self):
        for sql in (
            "SELECT 1 FROM log_encounter WHERE map = 603 AND time >= @t0",
            "SELECT 1 FROM characters WHERE name = 'log_encounter'",
        ):
            with self.subTest(sql=sql):
                self.assertEqual(self.with_sql(sql), [])


class TwoInstancesTest(unittest.TestCase):
    NAME = "long-dungeon-exits-count-walking-progress"

    def test_each_selector_reads_the_copy_on_its_own_map(self):
        d = shipped(self.NAME)
        found = [
            lint.encounter_instance(d, o) for o in d["observe"] if "encounter" in o
        ]
        self.assertEqual(found, [("uld", 70), ("mara", 349)])

    def test_two_copies_of_one_map_are_refused(self):
        d = shipped(self.NAME)
        d["arrange"].append(
            {"instance": {"map": "Uldaman", "as": "again", "bind": "family:grug"}}
        )
        o = next(o for o in d["observe"] if "encounter" in o)
        self.assertIsNone(lint.encounter_instance(d, o))

    def test_a_selector_on_the_other_copy_is_refused(self):
        d = shipped(self.NAME)
        o = next(o for o in d["observe"] if "encounter" in o)
        o["encounter"]["instance"] = "mara"
        self.assertIsNone(lint.encounter_instance(d, o))


class ShippedTest(unittest.TestCase):
    def test_no_trial_reads_the_empty_table(self):
        for path in DECREES:
            d = loads(path.read_text(encoding="utf-8"))
            for o in d.get("observe") or []:
                with self.subTest(decree=path.stem, observation=o["name"]):
                    self.assertNotIn("log_encounter", str(o.get("sql", "")))

    def test_every_trial_with_an_unlocked_instance_can_show_a_credit(self):
        for path in DECREES:
            d = loads(path.read_text(encoding="utf-8"))
            found = [s["instance"] for s in d.get("arrange") or [] if "instance" in s]
            if found and not any("lock" in i for i in found):
                with self.subTest(decree=path.stem):
                    self.assertTrue(
                        any(lint.encounter_instance(d, o) for o in d["observe"] if "encounter" in o)
                    )  # fmt: skip

    def test_a_guardian_death_fails_the_magmus_trial_when_his_time_is_missing(self):
        d = shipped("brd-magmus-ironhand-guardian-survival")
        d["duration"] = "1m"
        for deaths, verdict in (([], "PASS"), ([(1, "Og", "x")], "FAIL")):
            with self.subTest(deaths=deaths):
                clock = Clock()
                world = FakeWorld(clock)
                world.answer(
                    "SELECT data FROM instance WHERE id = 7 AND map = 230",
                    lambda now: [("0 0 0 0 0 3 0 0 0" if now >= 10 else "",)],
                )
                world.answer("FROM overseer_death", deaths)
                world.answer("acore_world.creature g", [(5,)])
                result = run(d, world, clock, handoff=HANDOFF)
                self.assertEqual(result["verdict"], verdict, result["reasons"])
                sql = next(q for _, q in world.selects if "overseer_death" in q)
                self.assertIn("), 0)", sql)


class StartsInsideTest(unittest.TestCase):
    """A family that logs in inside a dungeon opens its run before the clock starts."""

    # Their run opens on the order, not on the login: a raid's own run, and a
    # guild that stands outside the door.
    OPENS_ON_THE_ORDER = frozenset(
        {
            "molten-core-timeline-names-credited-boss",
            "raid-durability-before-each-boss",
            "saved-lockout-refuses-guild-run",
        }
    )

    def test_a_trial_that_starts_inside_does_not_look_past_its_own_run(self):
        seen = 0
        for path in DECREES:
            d = loads(path.read_text(encoding="utf-8"))
            at = [(c.get("set") or {}).get("at") or {} for c in d.get("cast") or []]
            if (
                path.stem in self.OPENS_ON_THE_ORDER
                or not any("instance" in s for s in d.get("arrange") or [])
                or not at
                or "areatrigger" in at[0]
            ):
                continue
            seen += 1
            for o in d["observe"]:
                with self.subTest(decree=path.stem, observation=o["name"]):
                    self.assertNotRegex(
                        str(o.get("sql", "")), r"\bstarted_at\s*>=?\s*@t0"
                    )
        self.assertGreater(seen, 10)


def unix(text):
    return calendar.timegm(time.strptime(text, "%Y-%m-%d %H:%M:%S"))


def substring_index(text, sep, count):
    parts = text.split(sep)
    return sep.join(parts[:count] if count > 0 else parts[count:])


class DeathTimeTest(unittest.TestCase):
    """The shipped queries themselves, run on made rows.

    `respawnTime` is the death plus the spawn's delay plus the time the corpse may
    lie there. Read on the realm on 2026-12-31: a boss credited at 05:38:14 stood
    at 05:43:13 by the first two alone, one credited at 05:40:40 at 05:45:40.
    """

    T0 = "2026-01-01 00:00:00"
    DELAY = 43200

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.create_function("UNIX_TIMESTAMP", 1, lambda t: t and unix(t))
        self.db.create_function("SUBSTRING_INDEX", 3, substring_index)
        self.db.executescript("""
            ATTACH ':memory:' AS acore_world;
            CREATE TABLE acore_world.creature (guid, id, spawntimesecs);
            CREATE TABLE acore_world.instance_encounters (creditEntry, creditType);
            CREATE TABLE creature_respawn (guid, respawnTime, mapId, instanceId);
            CREATE TABLE overseer_death (id, character_name, character_guid, killer_entry, created_at);
            CREATE TABLE overseer_dungeon_run (id, map_id, started_at, ended_at, family, leader_name, outcome);
            CREATE TABLE overseer_dungeon_run_event (id, run_id, family, kind, detail, created_at);
        """)

    def at(self, seconds):
        return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(unix(self.T0) + seconds))

    def falls(self, entry, seconds, corpse, map_id=229):
        self.db.execute(
            "INSERT INTO acore_world.creature VALUES (?, ?, ?)",
            (entry, entry, self.DELAY),
        )
        self.db.execute(
            "INSERT INTO acore_world.instance_encounters VALUES (?, 0)", (entry,)
        )
        self.db.execute(
            "INSERT INTO creature_respawn VALUES (?, ?, ?, 7)",
            (entry, unix(self.T0) + seconds + corpse + self.DELAY, map_id),
        )

    def ask(self, decree, name):
        sql = next(o["sql"] for o in shipped(decree)["observe"] if o["name"] == name)
        for key, value in {
            "@cast": "1, 2", "@brd": "7", "@lbrs": "7", "@t0": f"'{self.T0}'"
        }.items():  # fmt: skip
            sql = sql.replace(key, value)
        # SQLite knows no INTERVAL
        sql = re.sub(
            rf"DATE_SUB\('{self.T0}', INTERVAL (\d+) MINUTE\)",
            lambda m: f"'{self.at(-60 * int(m[1]))}'",
            sql,
        )
        return self.db.execute(sql).fetchall()

    def test_a_run_opened_by_the_login_inside_counts_and_an_old_one_does_not(self):
        # The login inside opens the run some seconds before the clock.
        for opened, count in ((-3, 1), (-600, 1), (5, 1), (-3600, 0)):
            with self.subTest(opened=opened):
                self.db.execute("DELETE FROM overseer_dungeon_run")
                self.db.execute(
                    "INSERT INTO overseer_dungeon_run VALUES (1, 230, ?, NULL, 'Grug', 'Grug', '')",
                    (self.at(opened),),
                )
                self.assertEqual(
                    self.ask("brd-ale-run-rested-party", "run-opened-in-brd"),
                    [(count,)],
                )

    def test_a_run_of_another_family_does_not_open_the_scene(self):
        self.db.execute("DELETE FROM overseer_dungeon_run")
        self.db.execute(
            "INSERT INTO overseer_dungeon_run VALUES (1, 230, ?, NULL, 'Jug', 'Jug', '')",
            (self.at(5),),
        )
        for did in ("brd-ale-run-rested-party", "brd-core-fragment-chest"):
            self.assertEqual(self.ask(did, "run-opened-in-brd"), [(0,)], did)

    def test_a_forbidden_end_is_seen_in_a_run_written_without_its_family(self):
        # A run that fails before the door has no family, and any member may lead it.
        for family, leader, count in (
            ("", "Bork", 1),
            ("Grug", "Og", 1),
            ("Jug", "Jork", 0),
        ):
            with self.subTest(family=family, leader=leader):
                self.db.execute("DELETE FROM overseer_dungeon_run")
                self.db.execute(
                    "INSERT INTO overseer_dungeon_run VALUES (1, 230, ?, NULL, ?, ?, 'stalled')",
                    (self.at(5), family, leader),
                )
                rows = self.ask(
                    "brd-paladin-without-redemption", "no-run-closed-stalled"
                )
                self.assertEqual(len(rows), count)

    def guardian_deaths(self, seconds):
        self.db.execute("DELETE FROM overseer_death")
        self.db.execute(
            "INSERT INTO overseer_death VALUES (1, 'Og', 1, 8982, ?)",
            (self.at(seconds),),
        )
        return len(
            self.ask(
                "brd-magmus-ironhand-guardian-survival",
                "no-family-member-dies-to-a-guardian-after-magmus-credit",
            )
        )

    def test_a_guardian_death_right_after_magmus_counts_however_long_he_lies(self):
        self.assertEqual(self.guardian_deaths(5), 1)  # no row for Magmus at all
        for corpse in (0, 60, 300):
            with self.subTest(corpse=corpse):
                self.db.execute("DELETE FROM creature_respawn")
                self.db.execute("DELETE FROM acore_world.creature")
                self.falls(9938, 600, corpse, 230)
                self.assertEqual(self.guardian_deaths(601), 1)
                self.assertEqual(self.guardian_deaths(299), 0)

    def run_with_skip(self, skipped, ended=None):
        self.db.execute(
            "INSERT INTO overseer_dungeon_run VALUES (3, 229, ?, ?, 'Grug', 'Grug', '')",
            (self.at(10), None if ended is None else self.at(ended)),
        )
        self.db.execute(
            "INSERT INTO overseer_dungeon_run_event VALUES (1, 3, 'Grug', 'dc_skip', '', ?)",
            (self.at(skipped),),
        )

    LBRS = "lbrs-skipped-voone-revisited-by-final-sweep"

    def test_wyrmthalak_before_the_skip_never_counts_as_after_it(self):
        self.run_with_skip(1000)
        for killed, corpse, count in (
            (900, 300, 0),
            (999, 0, 0),
            (1300, 0, 1),
            (1700, 300, 1),
        ):
            with self.subTest(killed=killed, corpse=corpse):
                self.db.execute("DELETE FROM creature_respawn")
                self.db.execute("DELETE FROM acore_world.creature")
                self.falls(9568, killed, corpse)
                self.assertEqual(
                    self.ask(self.LBRS, "wyrmthalak-was-credited-after-the-skip"),
                    [(count,)],
                )

    def voone(self, before, after, seconds):
        self.db.execute("DELETE FROM overseer_dungeon_run_event WHERE kind = 'boss'")
        self.db.execute(
            "INSERT INTO overseer_dungeon_run_event VALUES (2, 3, 'Grug', 'boss', ?, ?)",
            (
                f"1 encounter credited, 8 in all (mask {before} -> {after})",
                self.at(seconds),
            ),
        )
        return self.ask(self.LBRS, "voone-was-credited-after-the-terminal-boss")[0][0]

    def test_voone_counts_only_with_wyrmthalak_already_down(self):
        self.run_with_skip(1000, ended=5000)
        self.assertEqual(self.voone(491, 495, 4999), 1)  # one second before the end
        self.assertEqual(self.voone(3, 7, 1500), 0)  # the normal way, no Wyrmthalak
        self.assertEqual(self.voone(235, 491, 1500), 0)  # Wyrmthalak himself
        self.assertEqual(self.voone(239, 495, 1500), 0)  # Voone was there before him
        self.assertEqual(self.voone(235, 495, 1500), 0)  # both in one row, no order
        self.assertEqual(self.voone(491, 495, 900), 0)  # before the skip
        self.assertEqual(self.voone(491, 495, 5001), 0)  # after the run

    def test_no_kill_from_before_the_run_counts_in_the_upper_spire(self):
        for entry, killed, corpse, count in (
            (10363, -1, 300, 0), (10363, 400, 0, 1), (10363, 400, 300, 1), (10430, -900, 3600, 0)
        ):  # fmt: skip
            with self.subTest(entry=entry, killed=killed, corpse=corpse):
                for table in (
                    "creature_respawn",
                    "acore_world.creature",
                    "acore_world.instance_encounters",
                ):
                    self.db.execute(f"DELETE FROM {table}")  # noqa: S608 - names of this test
                self.falls(entry, killed, corpse)
                self.assertEqual(
                    self.ask("ubrs-ten-seat-run", "encounter-credited"), [(count,)]
                )


if __name__ == "__main__":
    unittest.main()
