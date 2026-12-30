"""A party wiping inside a live guild run is a run wipe, counted and labelled.

Measured on the dev realm on 2026-11-18: five level 60 members of one guild
died 28 times in 83 minutes to Scholomance trash inside one guild run that was
still going. The death-loop reader listed them as "Dying in Scholomance", the
same line as a lone bot that keeps walking into a zone. They are still stuck, so
they are still counted, but the cause is the run's and the reader names it:
"run wipe (run N)", its own kind, its own line in the digest.
"""

import json
import pathlib
import sys
import types
import asyncio
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import, stub_modules

with stub_modules(pymysql=PYMYSQL):
    HERE = pathlib.Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(HERE))

    import campaignplan
    import deathloop
    import guildjobs
    import guildroute
    import guildrun
    from apiv2 import health, members
    from test_guild_rest_supply import member

NOW = 1_800_000_000
MINUTE = 60
ZONE, MAP = 2057, 289
RUN = 6257


def _inside_result(map_id=MAP, seconds_inside=1, phase="inside"):
    return json.dumps({"phase": phase, "map": map_id, "seconds_inside": seconds_inside})


def death(age_minutes, name="Clunk", level=60, killer="Diseased Ghoul"):
    return {
        "name": name,
        "zone": ZONE,
        "map": MAP,
        "level": level,
        "killer": killer,
        "age": int(age_minutes * MINUTE),
    }


def five():
    return [death(2 + i * 8) for i in range(5)]


GUILD = [
    {"name": "Grug", "level": 60, "guild": "Cave", "rank": 0},
    {"name": "Clunk", "level": 60, "guild": "Cave", "rank": 3},
]


def roster(rows, run_of=None):
    readings = {
        "Grug": {"online": True, "life": "alive", "fresh_at": NOW},
        "Clunk": {"online": True, "life": "alive", "fresh_at": NOW},
    }
    return members.build(
        {"Grug": ["Grug"]},
        [dict(g) for g in GUILD],
        [],
        [],
        [],
        {},
        NOW,
        readings=readings,
        deaths=rows,
        run_of=run_of,
    )


class TheLoopCarriesItsRun(unittest.TestCase):
    def test_a_loop_in_a_run_says_run_wipe_with_the_run_number(self):
        loop = deathloop.loops(five(), {"Clunk": 60})["Clunk"]
        self.assertEqual(loop.run, 0)
        tagged = deathloop.tag_runs({"Clunk": loop}, {"Clunk": RUN})["Clunk"]
        self.assertEqual(tagged.run, RUN)
        self.assertTrue(tagged.reason().startswith("run wipe (run 6257): died 5 times"))
        self.assertEqual((tagged.deaths, tagged.zone), (loop.deaths, loop.zone))

    def test_a_loop_outside_a_run_reads_as_ever(self):
        loop = deathloop.loops(five(), {"Clunk": 60})["Clunk"]
        self.assertEqual(deathloop.tag_runs({"Clunk": loop}, {}), {"Clunk": loop})
        self.assertEqual(deathloop.tag_runs({"Clunk": loop}, None), {"Clunk": loop})
        self.assertTrue(loop.reason().startswith("died 5 times"))

    def test_tagging_does_not_drop_or_add_loops(self):
        loop = deathloop.loops(five(), {"Clunk": 60})["Clunk"]
        out = deathloop.tag_runs({"Clunk": loop}, {"Other": 9})
        self.assertEqual(list(out), ["Clunk"])
        self.assertEqual(out["Clunk"].run, 0)


class RunStepDownDecision(unittest.TestCase):
    def tagged(self, runs):
        rows = []
        for name in runs:
            rows += [dict(d, name=name) for d in five()]
        found = deathloop.loops(rows, {n: 60 for n in runs})
        return deathloop.tag_runs(found, runs)

    def test_two_looping_members_of_one_run_give_one_step_down(self):
        found = self.tagged({"Clunk": RUN, "Brann": RUN})
        out = deathloop.run_step_downs(found)
        self.assertEqual(list(out), [RUN])
        self.assertEqual(out[RUN].members, ("Brann", "Clunk"))
        self.assertEqual(out[RUN].zone, ZONE)
        self.assertEqual(
            out[RUN].reason(),
            "run wipe (run 6257): 2 members died 10 times in all; "
            "stepping the run down once",
        )

    def test_one_looping_member_of_a_run_gives_nothing(self):
        self.assertEqual(deathloop.run_step_downs(self.tagged({"Clunk": RUN})), {})

    def test_loops_outside_a_run_are_never_grouped(self):
        self.assertEqual(
            deathloop.run_step_downs(self.tagged({"Clunk": 0, "Brann": 0})), {}
        )

    def test_a_run_that_clears_is_untouched_on_the_next_pass(self):
        runs = {"Clunk": RUN, "Brann": RUN}
        self.assertEqual(list(deathloop.run_step_downs(self.tagged(runs))), [RUN])
        # Next pass: the run cleared, so only one member still has the deaths
        # of a loop and the other has none in the window.
        rows = [dict(d, name="Clunk") for d in five()]
        found = deathloop.tag_runs(deathloop.loops(rows, {n: 60 for n in runs}), runs)
        self.assertEqual(list(found), ["Clunk"])
        self.assertEqual(deathloop.run_step_downs(found), {})
        # And once no member dies at all, nothing is grouped.
        cleared = deathloop.tag_runs(deathloop.loops([], {n: 60 for n in runs}), runs)
        self.assertEqual(deathloop.run_step_downs(cleared), {})

    def test_two_runs_are_judged_apart(self):
        found = self.tagged({"Clunk": RUN, "Brann": RUN + 1})
        self.assertEqual(deathloop.run_step_downs(found), {})
        self.assertEqual(deathloop.run_step_downs(None), {})


class TheStuckReaderNamesTheWipe(unittest.TestCase):
    def test_a_member_in_a_live_run_is_listed_as_a_run_wipe_and_still_counted(self):
        view = members.stuck_view(roster(five(), {"Clunk": RUN}))
        rows = {r["name"]: r for r in view["members"]}
        self.assertEqual(rows["Clunk"]["kind"], "run-wipe")
        self.assertEqual(rows["Clunk"]["step"], "Run wipe (run 6257) in Scholomance")
        self.assertTrue(
            rows["Clunk"]["blocker"].startswith("Run wipe (run 6257): died 5 times")
        )
        self.assertEqual(view["digest"]["count"], 1)

    def test_the_digest_gives_wipes_their_own_line(self):
        view = members.stuck_view(roster(five(), {"Clunk": RUN}))
        digest = view["digest"]
        self.assertEqual(digest["run_wipes"], 1)
        self.assertTrue(digest["causes"][0]["cause"].startswith("run-wipe: "))

    def test_without_a_run_it_stays_a_death_loop(self):
        view = members.stuck_view(roster(five(), {}))
        row = view["members"][0]
        self.assertEqual(row["kind"], "death-loop")
        self.assertEqual(row["step"], "Dying in Scholomance")
        self.assertEqual(view["digest"]["run_wipes"], 0)

    def test_a_wipe_is_the_members_own_blocker_not_a_followers(self):
        self.assertTrue(members._asking({"kind": deathloop.RUN_KIND}))

    def test_the_roster_read_hands_the_runs_to_build(self):
        source = (HERE / "apiv2" / "members.py").read_text(encoding="utf-8")
        self.assertIn("guildrun.inside_runs(rd)", source)
        self.assertIn('f.get("run_of")', source)


class TheHealthReadFilesWipesUnderDeaths(unittest.TestCase):
    def test_a_run_wipe_is_a_deaths_finding_on_its_own_step(self):
        self.assertEqual(health.STUCK_AREAS.get("run-wipe"), "deaths")
        view = members.stuck_view(roster(five(), {"Clunk": RUN}))
        found = health.stuck_findings(
            {"members": [dict(view["members"][0], since=NOW - 3 * 3600)]}, NOW
        )
        self.assertEqual(len(found), 1)
        self.assertIn("Run wipe", found[0]["title"])
        self.assertEqual(found[0]["area"], "deaths")


class FakeReader:
    def __init__(self, rows):
        self.rows_ = rows
        self.sql = ""

    def rows(self, sql, params=(), fallback="", what=""):
        self.sql = sql
        return self.rows_


class TheRunsAMemberIsInside(unittest.TestCase):
    def test_inside_runs_maps_each_member_to_its_run(self):
        reader = FakeReader(
            [
                {"id": 6258, "members": "Hurk:tank:warrior:45,Fumma:healer:priest:43"},
                {"id": 6257, "members": "Gronk:tank:warrior:60,Hurk:dps:warrior:45"},
            ]
        )
        got = guildrun.inside_runs(reader)
        self.assertEqual(got["Gronk"], 6257)
        # Rows come newest first: the newest run a member is in wins.
        self.assertEqual(got["Hurk"], 6258)
        self.assertEqual(got["Fumma"], 6258)
        self.assertIn("'inside'", reader.sql)
        self.assertNotIn("'queued'", reader.sql)

    def test_a_row_with_no_id_names_no_run(self):
        reader = FakeReader([{"members": "Gronk:tank:warrior:60"}])
        self.assertEqual(guildrun.inside_runs(reader), {})


# A bridge imported with stubbed pymysql and a stand-in discord, so the
# pass can be driven against a fake DB connection.
_BRIDGE = None


def bridge_module():
    global _BRIDGE
    if _BRIDGE is None:
        stub = types.ModuleType("discord")

        class Client:
            def __init__(self, *args, **kwargs):
                pass

        stub.Client = Client
        _BRIDGE = fresh_import("bridge", discord=stub, pymysql=PYMYSQL)
    return _BRIDGE


class _WipeCursor:
    """A fake DB cursor that records writes and answers configured reads."""

    def __init__(self, reads=None):
        self.reads = list(reads or [])
        self.writes = []
        self.lastrowid = 0
        self.rows = []
        self._row_index = 0
        self.rowcount = 0

    def execute(self, sql, args=()):
        self.writes.append((sql.strip(), tuple(args)))
        if sql.lstrip().upper().startswith("SELECT"):
            self.rows = self.reads.pop(0) if self.reads else []
            self._row_index = 0
            self.rowcount = len(self.rows)
        else:
            self.lastrowid += 1
            self.rows = []
            self.rowcount = 1

    def fetchall(self):
        return self.rows

    def fetchone(self):
        if self.rows:
            row = self.rows[self._row_index]
            self._row_index += 1
            return row
        return None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _WipeConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_connect_wipe(cursor):
    def connect():
        return _WipeConnection(cursor)

    return connect


class RunWipePassEndsWipingRun(unittest.TestCase):
    """An inside run whose members cross the run-wipe threshold inside the
    run's map is ended as abandoned once, with the reason logged."""

    def test_two_looping_members_in_run_map_end_the_run(self):
        bridge = bridge_module()
        run_reads = [
            {
                "id": 6257,
                "keyword": "scholomance",
                "result": _inside_result(),
                "members": "Clunk:tank:warrior:60,Brann:healer:priest:60",
                "command_age": 2000,
                "created_age": 5000,
            }
        ]
        scholo_map = campaignplan.BY_KEYWORD["scholomance"].map_id
        deaths = []
        for name in ("Clunk", "Brann"):
            for i in range(5):
                deaths.append(
                    {
                        "name": name,
                        "zone": 2057,
                        "map": scholo_map,
                        "level": 60,
                        "killer": "Diseased Ghoul",
                        "age": 60 + i * 300,
                    }
                )
        cursor = _WipeCursor(reads=[run_reads, deaths])
        with mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)):
            changed, ended = bridge._run_wipe_pass()
        self.assertEqual(changed, 1)
        self.assertEqual(set(ended), {"Clunk", "Brann"})
        update_sql, args = cursor.writes[-1]
        self.assertIn("UPDATE overseer_guild_run SET state = 'ended'", update_sql)
        self.assertIn("outcome = 'abandoned'", update_sql)
        self.assertIn("deaths = %s", update_sql)
        self.assertIn("seconds_inside = %s", update_sql)
        self.assertIn("WHERE id = %s AND state = 'inside'", update_sql)
        self.assertEqual(args[3], 6257)
        expected_reason = deathloop.RunStepDown(
            6257, ("Brann", "Clunk"), ZONE, 10
        ).reason()
        self.assertEqual(args[0], expected_reason[:255])
        self.assertEqual(args[1], 10)
        self.assertEqual(args[2], 2001)

    def test_a_concurrent_end_is_not_reported_twice(self):
        bridge = bridge_module()
        run = {
            "id": 6257,
            "keyword": "scholomance",
            "result": _inside_result(),
            "members": "Clunk:tank:warrior:60,Brann:healer:priest:60",
            "command_age": 2000,
            "created_age": 5000,
        }
        deaths = [
            {
                "name": name,
                "zone": 2057,
                "map": 289,
                "level": 60,
                "killer": "Diseased Ghoul",
                "age": 60 + i * 300,
            }
            for name in ("Clunk", "Brann")
            for i in range(5)
        ]

        class _AlreadyEndedCursor(_WipeCursor):
            def execute(self, sql, args=()):
                super().execute(sql, args)
                if sql.lstrip().upper().startswith("UPDATE"):
                    self.rowcount = 0

        cursor = _AlreadyEndedCursor(reads=[[run], deaths])
        with mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)):
            changed, ended = bridge._run_wipe_pass()
        update_sql = cursor.writes[-1][0]
        self.assertIn("WHERE id = %s AND state = 'inside'", update_sql)
        self.assertEqual((changed, ended), (0, []))

    def test_deaths_in_another_map_do_not_step_the_run_down(self):
        bridge = bridge_module()
        run_reads = [
            {
                "id": 6257,
                "keyword": "scholomance",
                "result": _inside_result(),
                "members": "Clunk:tank:warrior:60,Brann:healer:priest:60",
                "command_age": 2000,
                "created_age": 5000,
            }
        ]
        deaths = []
        for name in ("Clunk", "Brann"):
            for i in range(5):
                deaths.append(
                    {
                        "name": name,
                        "zone": 1,
                        "map": 0,
                        "level": 60,
                        "killer": "Great Goretusk",
                        "age": 60 + i * 300,
                    }
                )
        cursor = _WipeCursor(reads=[run_reads, deaths])
        with mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)):
            changed, ended = bridge._run_wipe_pass()
        self.assertEqual(changed, 0)
        self.assertFalse(
            any("outcome = 'abandoned'" in sql for sql, _ in cursor.writes)
        )

    def test_an_unknown_keyword_never_matches_open_world_deaths(self):
        """Map 0 is Eastern Kingdoms: a run with no known instance map must
        not be stepped down by wipes there."""
        bridge = bridge_module()
        run_reads = [
            {
                "id": 6258,
                "keyword": "not-a-known-door",
                "members": "Clunk:tank:warrior:60,Brann:healer:priest:60",
                "command_age": 2000,
                "created_age": 5000,
            }
        ]
        deaths = []
        for name in ("Clunk", "Brann"):
            for i in range(5):
                deaths.append(
                    {
                        "name": name,
                        "zone": 1,
                        "map": 0,
                        "level": 60,
                        "killer": "Great Goretusk",
                        "age": 60 + i * 300,
                    }
                )
        cursor = _WipeCursor(reads=[run_reads, deaths])
        with mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)):
            changed, ended = bridge._run_wipe_pass()
        self.assertEqual(changed, 0)
        self.assertFalse(
            any("outcome = 'abandoned'" in sql for sql, _ in cursor.writes)
        )

    def test_the_reason_is_logged(self):
        bridge = bridge_module()
        run_reads = [
            {
                "id": 6257,
                "keyword": "scholomance",
                "result": _inside_result(),
                "members": "Clunk:tank:warrior:60,Brann:healer:priest:60",
                "command_age": 2000,
                "created_age": 5000,
            }
        ]
        scholo_map = campaignplan.BY_KEYWORD["scholomance"].map_id
        deaths = []
        for name in ("Clunk", "Brann"):
            for i in range(5):
                deaths.append(
                    {
                        "name": name,
                        "zone": 2057,
                        "map": scholo_map,
                        "level": 60,
                        "killer": "Diseased Ghoul",
                        "age": 60 + i * 300,
                    }
                )
        cursor = _WipeCursor(reads=[run_reads, deaths])
        with mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)):
            with self.assertLogs("wow-overseer", level="INFO") as captured:
                _, ended = bridge._run_wipe_pass()
        self.assertEqual(set(ended), {"Clunk", "Brann"})
        output = "\n".join(captured.output)
        self.assertIn("run 6257 ended - abandoned", output)
        self.assertIn("run wipe (run 6257): 2 members died 10 times", output)

    def test_deaths_before_run_started_are_not_counted(self):
        """Deaths older than the guild run's entry are scoped out: they are
        open-world wipes, not this run's."""
        bridge = bridge_module()
        run_reads = [
            {
                "id": 6257,
                "keyword": "scholomance",
                "result": _inside_result(),
                "members": "Clunk:tank:warrior:60,Brann:healer:priest:60",
                "command_age": 1000,
                "created_age": 5000,
            }
        ]
        # The command observation plus its one inside second gives an entry
        # age of 1001; every death is older and must be excluded.
        scholo_map = campaignplan.BY_KEYWORD["scholomance"].map_id
        deaths = []
        for name in ("Clunk", "Brann"):
            for i in range(5):
                deaths.append(
                    {
                        "name": name,
                        "zone": 2057,
                        "map": scholo_map,
                        "level": 60,
                        "killer": "Diseased Ghoul",
                        "age": 1260 + i * 300,
                    }
                )
        cursor = _WipeCursor(reads=[run_reads, deaths])
        with (
            mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)),
            mock.patch.object(
                bridge.deathloop, "loops", wraps=bridge.deathloop.loops
            ) as select_loops,
        ):
            changed, ended = bridge._run_wipe_pass()
        self.assertEqual(changed, 0)
        self.assertFalse(
            any("outcome = 'abandoned'" in sql for sql, _ in cursor.writes)
        )
        self.assertEqual(select_loops.call_args.args[0], [])


class RunWipePassDistinctIds(unittest.TestCase):
    """A run needs its own confirmed inside observation, not a matching
    overseer_dungeon_run id or an unverified created_at fallback."""

    def test_guild_run_without_a_dungeon_row_uses_its_own_started_age(self):
        """Run 7984 has a confirmed inside observation on map 289, 4215 seconds
        inside, and command age 4221, but no matching dungeon row. The observed
        timing scopes the run; the two unrelated row ids are never equated."""
        bridge = bridge_module()
        run_reads = [
            {
                "id": 7984,
                "keyword": "scholomance",
                "members": "Clunk:tank:warrior:60,Brann:healer:priest:60",
                "result": _inside_result(289, 4215),
                "command_age": 4221,
                "created_age": 8442,
            }
        ]
        # The command's observed map (289) is Scholomance, not the keyword's
        # inference, and its updated_at (4221s ago) is the entry evidence, not
        # created_at (8442s ago).
        scholo_map = 289
        deaths = []
        for name in ("Clunk", "Brann"):
            for i in range(5):
                deaths.append(
                    {
                        "name": name,
                        "zone": 2057,
                        "map": scholo_map,
                        "level": 60,
                        "killer": "Diseased Ghoul",
                        "age": 60 + i * 300,
                    }
                )
        cursor = _WipeCursor(reads=[run_reads, deaths])
        with mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)):
            changed, ended = bridge._run_wipe_pass()
        self.assertEqual(changed, 1)
        self.assertEqual(set(ended), {"Clunk", "Brann"})
        update_sql, args = cursor.writes[-1]
        self.assertIn("UPDATE overseer_guild_run SET state = 'ended'", update_sql)
        self.assertIn("outcome = 'abandoned'", update_sql)
        self.assertIn("seconds_inside = %s", update_sql)
        self.assertEqual(args[3], 7984)
        # Entry age is the command observation age plus its measured time
        # already spent inside, not the run's created_at.
        self.assertEqual(args[2], 4221 + 4215)


class RunWipeEvidenceValidation(unittest.TestCase):
    def _candidate_deaths(self):
        return [
            {
                "name": name,
                "zone": 2057,
                "map": 289,
                "level": 60,
                "killer": "Diseased Ghoul",
                "age": 60 + i * 300,
            }
            for name in ("Clunk", "Brann")
            for i in range(5)
        ]

    def test_invalid_or_unconfirmed_evidence_is_rejected_before_loop_selection(self):
        valid = {
            "id": 6257,
            "keyword": "scholomance",
            "members": "Clunk:tank:warrior:60,Brann:healer:priest:60",
            "result": _inside_result(289, 300),
            "command_age": 1000,
            "created_age": 5000,
        }
        cases = {
            "missing result": {**valid, "result": None},
            "malformed result": {**valid, "result": "not-json"},
            "missing phase": {
                **valid,
                "result": json.dumps({"map": 289, "seconds_inside": 300}),
            },
            "not inside": {**valid, "result": _inside_result(289, 300, "outside")},
            "missing timing": {
                **valid,
                "result": json.dumps({"phase": "inside", "map": 289}),
            },
            "malformed timing": {
                **valid,
                "result": json.dumps(
                    {"phase": "inside", "map": 289, "seconds_inside": "bad"}
                ),
            },
            "zero inside duration": {**valid, "result": _inside_result(289, 0)},
            "negative inside duration": {
                **valid,
                "result": _inside_result(289, -1),
            },
            "missing command age": {**valid, "command_age": None},
            "malformed command age": {**valid, "command_age": "bad"},
            "negative command age": {**valid, "command_age": -1},
            "unknown keyword": {**valid, "keyword": "not-a-known-door"},
            "missing observed map": {
                **valid,
                "result": json.dumps({"phase": "inside", "seconds_inside": 300}),
            },
            "malformed observed map": {
                **valid,
                "result": json.dumps(
                    {"phase": "inside", "map": "bad", "seconds_inside": 300}
                ),
            },
            "mismatched observed map": {**valid, "result": _inside_result(0, 300)},
        }
        for label, run in cases.items():
            with self.subTest(evidence=label):
                bridge = bridge_module()
                cursor = _WipeCursor(reads=[[run], self._candidate_deaths()])
                with (
                    mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)),
                    mock.patch.object(
                        bridge.deathloop, "loops", wraps=bridge.deathloop.loops
                    ) as select_loops,
                ):
                    changed, ended = bridge._run_wipe_pass()
                self.assertEqual((changed, ended), (0, []))
                select_loops.assert_not_called()

    def test_missing_or_malformed_death_timing_and_map_are_filtered_first(self):
        run = {
            "id": 6257,
            "keyword": "scholomance",
            "members": "Clunk:tank:warrior:60,Brann:healer:priest:60",
            "result": _inside_result(289, 300),
            "command_age": 1000,
            "created_age": 5000,
        }
        cases = {
            "missing age": ("age", None),
            "malformed age": ("age", "bad"),
            "missing map": ("map", None),
            "malformed map": ("map", "bad"),
        }
        for label, (bad_field, bad_value) in cases.items():
            with self.subTest(evidence=label):
                bridge = bridge_module()
                deaths = self._candidate_deaths()
                for name in ("Clunk", "Brann"):
                    row = next(
                        item
                        for item in deaths
                        if item["name"] == name and item["age"] == 1260
                    )
                    row[bad_field] = bad_value
                cursor = _WipeCursor(reads=[[run], deaths])
                with (
                    mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)),
                    mock.patch.object(
                        bridge.deathloop, "loops", wraps=bridge.deathloop.loops
                    ) as select_loops,
                ):
                    changed, ended = bridge._run_wipe_pass()
                # 4 valid deaths remain per member, crossing LONE_MEMBER_WIPE_DEATHS (#2422).
                self.assertEqual((changed, ended), (1, ["Brann", "Clunk"]))
                selected_deaths = select_loops.call_args.args[0]
                self.assertEqual(len(selected_deaths), 8)
                if bad_field == "age":
                    self.assertTrue(
                        all(isinstance(row["age"], int) for row in selected_deaths)
                    )
                else:
                    self.assertTrue(all(row["map"] == 289 for row in selected_deaths))

    def test_competing_map_deaths_are_removed_before_loop_selection(self):
        bridge = bridge_module()
        run = {
            "id": 6257,
            "keyword": "scholomance",
            "members": "Clunk:tank:warrior:60,Brann:healer:priest:60",
            "result": _inside_result(289, 300),
            "command_age": 1000,
            "created_age": 5000,
        }
        deaths = []
        for name in ("Clunk", "Brann"):
            deaths.extend(
                {
                    "name": name,
                    "zone": 2057,
                    "map": 289,
                    "level": 60,
                    "killer": "Diseased Ghoul",
                    "age": 60 + i * 300,
                }
                for i in range(5)
            )
            deaths.extend(
                {
                    "name": name,
                    "zone": 1,
                    "map": 0,
                    "level": 60,
                    "killer": "Great Goretusk",
                    "age": 10 + i * 300,
                }
                for i in range(6)
            )
        cursor = _WipeCursor(reads=[[run], deaths])
        with (
            mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)),
            mock.patch.object(
                bridge.deathloop, "loops", wraps=bridge.deathloop.loops
            ) as select_loops,
        ):
            changed, ended = bridge._run_wipe_pass()
        self.assertEqual(changed, 1)
        self.assertEqual(set(ended), {"Clunk", "Brann"})
        selected_deaths = select_loops.call_args.args[0]
        self.assertEqual(len(selected_deaths), 10)
        self.assertTrue(all(row["map"] == 289 for row in selected_deaths))


class RunWipeLiveWitnesses(unittest.TestCase):
    """Live witnesses pinning both sides of the death filter: a pre-entry or
    wrong-map death is excluded, and an after-entry grouped death on the
    run's map is counted."""

    def _run(
        self, run_id, keyword, members, result_map, command_age, created_age, deaths
    ):
        bridge = bridge_module()
        run_reads = [
            {
                "id": run_id,
                "keyword": keyword,
                "members": members,
                "result": _inside_result(result_map),
                "command_age": command_age,
                "created_age": created_age,
            }
        ]
        cursor = _WipeCursor(reads=[run_reads, deaths])
        with mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)):
            changed, ended = bridge._run_wipe_pass()
        return changed, ended, cursor

    def test_pre_entry_outdoor_deaths_on_another_map_do_not_count(self):
        """Run 8007 is active Dire Maul on map 429. Hungrygrunt's 16 solo
        outdoor deaths on map 1, all before the run, are excluded."""
        deaths = []
        for i in range(16):
            deaths.append(
                {
                    "name": "Hungrygrunt",
                    "zone": 1,
                    "map": 1,
                    "level": 60,
                    "killer": "Great Goretusk",
                    "age": 60 + i * 300,
                }
            )
        changed, ended, cursor = self._run(
            8007, "diremaul", "Hungrygrunt:tank:warrior:60", 429, 1000, 5000, deaths
        )
        self.assertEqual(changed, 0)
        self.assertEqual(set(ended), set())
        self.assertFalse(
            any("outcome = 'abandoned'" in sql for sql, _ in cursor.writes)
        )

    def test_after_entry_grouped_deaths_on_run_map_count(self):
        """Run 8008 is active Scholomance on map 289. The ticket's live
        witness (#3124): a stuck read at 03:31 UTC found Tukk and a
        guildmate with six grouped deaths each between 02:59:47 and
        03:20:20 UTC, so the death ages run from 640 seconds
        (03:31:00 - 03:20:20) to 1873 seconds (03:31:00 - 02:59:47). The
        command observed the run 5000 seconds ago with 1 second inside,
        so entry was 5001 seconds ago and every death is inside the run.
        The run is ended, and the persisted row records 12 deaths and
        5001 seconds inside."""
        deaths = [
            {
                "name": name,
                "zone": 2057,
                "map": 289,
                "level": 60,
                "killer": "Diseased Ghoul",
                "age": age,
            }
            for name in ("Tukk", "Guildmate")
            for age in (640, 887, 1133, 1380, 1626, 1873)
        ]
        changed, ended, cursor = self._run(
            8008,
            "scholomance",
            "Tukk:tank:warrior:60,Guildmate:healer:priest:60",
            289,
            5000,
            10000,
            deaths,
        )
        self.assertEqual(changed, 1)
        self.assertEqual(set(ended), {"Tukk", "Guildmate"})
        update_sql, args = cursor.writes[-1]
        self.assertIn("UPDATE overseer_guild_run SET state = 'ended'", update_sql)
        # Hand-worked totals: two members with six scoped deaths each, and
        # the 5001-second entry age (command_age 5000 + seconds_inside 1).
        self.assertEqual(args[1], 12)
        self.assertEqual(args[2], 5000 + 1)

    def _grouped_deaths(self, newest_age):
        return [
            {
                "name": name,
                "zone": 2057,
                "map": 289,
                "level": 60,
                "killer": "Diseased Ghoul",
                "age": newest_age - i * 10,
            }
            for name in ("Tukk", "Guildmate")
            for i in range(6)
        ]

    def test_the_entry_boundary_keeps_the_last_second_inside_and_drops_entry(self):
        """The run entered 1001 seconds ago (command_age 1000 plus 1 second
        inside at that reading). Six deaths each between 950 and 1000 seconds
        ago are after entry and end the run; six at 1001 seconds ago and older
        are at or before entry and end nothing."""
        members = "Tukk:tank:warrior:60,Guildmate:healer:priest:60"
        changed, _ended, _ = self._run(
            8009, "scholomance", members, 289, 1000, 5000, self._grouped_deaths(1000)
        )
        self.assertEqual(changed, 1)
        changed, _ended, _ = self._run(
            8010, "scholomance", members, 289, 1000, 5000, self._grouped_deaths(1061)
        )
        self.assertEqual(changed, 0)

    def test_solo_outdoor_deaths_on_another_map_do_not_count(self):
        """Run 8008 is active Scholomance on map 289. Tukk's six solo outdoor
        deaths on map 1 do not count even though the run is on map 289."""
        deaths = []
        for i in range(6):
            deaths.append(
                {
                    "name": "Tukk",
                    "zone": 1,
                    "map": 1,
                    "level": 60,
                    "killer": "Great Goretusk",
                    "age": 7000 + i * 300,
                }
            )
        changed, ended, cursor = self._run(
            8008, "scholomance", "Tukk:tank:warrior:60", 289, 5000, 10000, deaths
        )
        self.assertEqual(changed, 0)
        self.assertEqual(set(ended), set())
        self.assertFalse(
            any("outcome = 'abandoned'" in sql for sql, _ in cursor.writes)
        )


class RunWipeEscapeDatabaseErrors(unittest.TestCase):
    def _bridge_with_error(self, code):
        bridge = bridge_module()

        class _ErrorCursor(_WipeCursor):
            def execute(self, sql, args=()):
                raise PYMYSQL.err.MySQLError(code, "database read failed")

        cursor = _ErrorCursor()
        return bridge, cursor, _fake_connect_wipe(cursor)

    def test_missing_member_table_warns_that_escape_was_skipped(self):
        bridge, _cursor, connect = self._bridge_with_error(1146)
        with mock.patch.object(bridge, "_connect", connect):
            with self.assertLogs("wow-overseer", level="WARNING") as captured:
                result = bridge.Bridge._fetch_ended_members(
                    types.SimpleNamespace(), ["Clunk"]
                )
        self.assertEqual(result, [])
        self.assertIn(
            "run-wipe ended members read failed on this schema (1146)",
            captured.output[0],
        )

    def test_other_database_errors_propagate_from_member_read(self):
        bridge, _cursor, connect = self._bridge_with_error(1205)
        with mock.patch.object(bridge, "_connect", connect):
            with self.assertRaises(PYMYSQL.err.MySQLError):
                bridge.Bridge._fetch_ended_members(types.SimpleNamespace(), ["Clunk"])


class RunWipeEscapeJustEnded(unittest.TestCase):
    """_run_wipe_escape runs after the same-pass _guild_run_names refresh, so
    members of a run that just ended are eligible for escape while members
    still held by another active run or social party are not."""

    def _bridge(self):
        return bridge_module()

    def test_just_ended_members_are_escaped_after_refresh(self):
        bridge = self._bridge()
        escaped = []

        def fake_fetch_ended_members(_self, eligible):
            return [
                guildjobs.Member(
                    name=n,
                    guild="",
                    role=guildjobs.UNASSIGNED,
                    level=60,
                    map_id=0,
                    zone_id=0,
                )
                for n in eligible
            ]

        def fake_death_facts(_members):
            return {}

        def fake_death_loop_step(_self, m, _death_facts, _cap, _mono, _slots):
            escaped.append(m.name)

        async def fake_to_thread(fn, *a, **kw):
            return fn(*a, **kw)

        this = types.SimpleNamespace(
            _guild_run_names={"StillBusy"},
            _job_steps={},
        )
        this._fetch_ended_members = types.MethodType(fake_fetch_ended_members, this)
        this._quester_death_loop_step = types.MethodType(fake_death_loop_step, this)

        with (
            mock.patch.object(bridge, "_fetch_quester_death_facts", fake_death_facts),
            mock.patch.object(bridge, "_crossings_open", return_value=0),
            mock.patch.object(bridge, "_crossings_held", dict),
            mock.patch.object(bridge.asyncio, "to_thread", fake_to_thread),
            mock.patch.object(bridge.time, "monotonic", return_value=1234.0),
        ):
            asyncio.run(
                bridge.Bridge._run_wipe_escape(this, ["JustEnded", "StillBusy"])
            )

        self.assertEqual(escaped, ["JustEnded"])


class RunWipeEscapeMembersAreRealShaped(unittest.TestCase):
    """`_fetch_ended_members` reads the quester pass's own member read, so the
    run-wipe escape grades the member shape the death-loop pass grades.

    The first cut read four characters columns and seated the rest at their
    defaults: the escape was asked to route a member it read as offline, of
    no class and race, with no home bind and no taxi mask, and a member with
    a judged loop met the adapter's taxi-mask read on a member type
    (`guildjobs.Member`) that never carried one."""

    # One characters row shaped like questers.MEMBERS_SQL reads it: a level 60
    # human warrior, online and placed in the loop's zone, hearthed to a home
    # outside it (zone 12, Elwynn Forest), a taxi mask of one word holding
    # bits 0 and 1, and quest 1727 rewarded.
    ROW = {
        "guid": 12,
        "name": "Clunk",
        "class_id": 1,
        "race": 1,
        "level": 60,
        "online": 1,
        "map_id": 0,
        "saved_zone": ZONE,
        "taximask": "3",
        "pos_x": -11000.0,
        "pos_y": -2000.0,
        "zone_id": ZONE,
        "health": 5000,
        "in_combat": 0,
        "home_map": 0,
        "home_zone": 12,
        "home_x": -9460.0,
        "home_y": 110.0,
        "has_corpse": 0,
    }

    def _fetched(self):
        bridge = bridge_module()
        cursor = _WipeCursor(reads=[[dict(self.ROW)], [{"guid": 12, "quest": 1727}]])
        with mock.patch.object(bridge, "_connect", _fake_connect_wipe(cursor)):
            (member,) = bridge.Bridge._fetch_ended_members(
                types.SimpleNamespace(), ["Clunk"]
            )
        return member

    def test_the_read_fills_class_race_online_home_and_taxi(self):
        member = self._fetched()
        self.assertEqual(member.name, "Clunk")
        self.assertEqual(member.class_id, 1)
        self.assertEqual(member.race, 1)
        self.assertTrue(member.online)
        self.assertTrue(member.alive)
        self.assertEqual((member.map_id, member.zone_id), (0, ZONE))
        self.assertEqual((member.home_map, member.home_zone), (0, 12))
        # Hand-worked: mask word 3 holds bits 0 and 1, and bit N-1 of word W
        # is node W*32 + N, so flightlearn reads it as nodes 1 and 2.
        self.assertEqual(member.taxi_mask, "3")
        self.assertEqual(member.quests_done, frozenset({1727}))

    def test_the_death_loop_rung_escapes_a_looping_ended_member(self):
        """The fetched member carries the class, home and online state the
        shared escape judges, so the rung plans its hearth out of the loop's
        zone instead of refusing a member it read as offline."""
        bridge = bridge_module()
        member = self._fetched()
        loop = deathloop.loops(five(), {"Clunk": 60})["Clunk"]
        started = []
        this = types.SimpleNamespace(_job_steps={}, _quester_last={})
        this._start_quester_step = lambda step, cap: started.append(step)
        facts = {
            "loops": {"Clunk": loop},
            "recent": (),
            "leveling": None,
            "avoided": {},
            "worn": {},
        }
        bridge.Bridge._quester_death_loop_step(this, member, facts, 300.0, 1.0)
        self.assertEqual([s.holder for s in started], ["Clunk"])
        self.assertEqual(started[0].action, "hearth")


# --- #3583: the measured Hinterlands run wipe ------------------------------

# The measured sample: a member died 18 times in a day in The Hinterlands
# (zone 47) at level 49, mostly to Vilebranch Warrior, inside run 7198, and
# gained no level. No five deaths fall inside an hour, so only the slow
# (day-long) rule classifies it.
HINTERLANDS = 47
ELFABULOUS = "Elfabulous"
RUN_7198 = 7198
# A home bind outside the loop's zone (Elwynn Forest).
ELWYNN = 12


def hinterlands_death(age_minutes, level=49, killer="Vilebranch Warrior"):
    return {
        "name": ELFABULOUS,
        "zone": HINTERLANDS,
        "map": 0,
        "level": level,
        "killer": killer,
        "age": int(age_minutes * MINUTE),
    }


def eighteen_slow_deaths():
    # An hour apart over 17 hours: never five inside an hour, all inside the
    # day-long window, newest inside the quiet clock.
    return [hinterlands_death(60 + i * 60) for i in range(18)]


def elfabulous_roster(rows, run_of=None):
    readings = {
        ELFABULOUS: {"online": True, "life": "alive", "fresh_at": NOW},
    }
    guild = [{"name": ELFABULOUS, "level": 49, "guild": "Cave", "rank": 0}]
    return members.build(
        {ELFABULOUS: [ELFABULOUS]},
        guild,
        [],
        [],
        [],
        {},
        NOW,
        readings=readings,
        deaths=rows,
        run_of=run_of,
    )


class TheMeasuredHinterlandsRunWipe(unittest.TestCase):
    """Regression for #3583: 18 deaths in a day in The Hinterlands at level 49
    inside run 7198. The slow (day-long) rule classifies it because no five
    deaths fall within an hour, the run tag names the cause, and the escape
    sends the member out of the zone instead of letting it die there again."""

    def loop(self):
        found = deathloop.loops(eighteen_slow_deaths(), {ELFABULOUS: 49}, slow=True)
        return found[ELFABULOUS]

    def tagged(self):
        found = {ELFABULOUS: self.loop()}
        return deathloop.tag_runs(found, {ELFABULOUS: RUN_7198})[ELFABULOUS]

    def test_eighteen_deaths_in_a_day_classify_as_a_slow_loop(self):
        loop = self.loop()
        self.assertEqual((loop.deaths, loop.zone, loop.level), (18, HINTERLANDS, 49))
        self.assertTrue(loop.slow)
        self.assertEqual(loop.killer, "Vilebranch Warrior")
        self.assertEqual(loop.place, "The Hinterlands")

    def test_tagged_with_run_7198_it_is_a_run_wipe(self):
        tagged = self.tagged()
        self.assertEqual(tagged.run, RUN_7198)
        self.assertTrue(
            tagged.reason().startswith("run wipe (run 7198): died 18 times")
        )

    def test_the_stuck_reader_lists_it_as_a_run_wipe(self):
        view = members.stuck_view(
            elfabulous_roster(eighteen_slow_deaths(), {ELFABULOUS: RUN_7198})
        )
        rows = {r["name"]: r for r in view["members"]}
        self.assertEqual(rows[ELFABULOUS]["kind"], "run-wipe")
        self.assertEqual(
            rows[ELFABULOUS]["step"], "Run wipe (run 7198) in The Hinterlands"
        )
        self.assertEqual(view["digest"]["run_wipes"], 1)

    def test_health_files_it_under_deaths(self):
        view = members.stuck_view(
            elfabulous_roster(eighteen_slow_deaths(), {ELFABULOUS: RUN_7198})
        )
        found = health.stuck_findings(
            {"members": [dict(view["members"][0], since=NOW - 3 * 3600)]}, NOW
        )
        self.assertEqual(len(found), 1)
        self.assertIn("Run wipe", found[0]["title"])
        self.assertEqual(found[0]["area"], "deaths")

    def test_the_escape_hearths_the_member_out_of_the_hinterlands(self):
        m = member(name=ELFABULOUS, level=49, zone_id=HINTERLANDS, home_zone=ELWYNN)
        tagged = self.tagged()
        # The hearth goes to the member's home bind, so prove that bind is not
        # the loop's zone before trusting the step's action alone.
        self.assertFalse(guildjobs.home_in_loop_zone(m, tagged))
        found = guildjobs.death_loop_first(
            m, tagged, None, (), guildroute.FAR_WALK_YARDS, supply={}
        )
        self.assertIsNotNone(found)
        self.assertEqual(found[0].action, "hearth")
        self.assertEqual(found[0].rows[0].kind, "hearth")
        self.assertIn("run wipe (run 7198)", found[1])

    def test_a_hearthstone_bound_in_the_hinterlands_issues_no_hearth(self):
        m = member(
            name=ELFABULOUS, level=49, zone_id=HINTERLANDS, home_zone=HINTERLANDS
        )
        self.assertTrue(guildjobs.home_in_loop_zone(m, self.tagged()))
        self.assertIsNone(guildjobs.death_loop_hearth(m, self.tagged(), ()))


class TheDeathReadBatchesTheNameList(unittest.TestCase):
    """_run_wipe_read_deaths binds the inside roster in bounded IN clauses so a
    large roster never produces one statement with hundreds of placeholders,
    and returns the same rows, in the same id order, with the same filters as
    a single read would."""

    def names(self, count: int) -> list[str]:
        return [f"Member{i:04d}" for i in range(count)]

    def death_row(self, name: str, at: int, row_id: int) -> dict:
        return {
            "name": name,
            "zone": ZONE,
            "map": MAP,
            "level": 60,
            "killer": "Diseased Ghoul",
            "age": at,
            "id": row_id,
        }

    def test_250_names_read_in_batches_of_one_hundred(self):
        bridge = bridge_module()
        batch = bridge._DEATH_READ_BATCH
        names = self.names(250)
        expected_batches = (len(names) + batch - 1) // batch
        reads = [[] for _ in range(expected_batches)]
        cursor = _WipeCursor(reads=reads)
        bridge._run_wipe_read_deaths(cursor, names)
        selects = [
            sql for sql, _ in cursor.writes if sql.lstrip().upper().startswith("SELECT")
        ]
        self.assertEqual(
            len(selects),
            expected_batches,
            "one SELECT per batch, not one statement for all 250 names",
        )
        for sql in selects:
            self.assertIn("WHERE character_name IN (", sql)
            self.assertIn("AND created_at > NOW() - INTERVAL %s SECOND", sql)
            self.assertIn("ORDER BY id", sql)
            # name placeholders plus the one interval placeholder
            self.assertLessEqual(sql.count("%s"), batch + 1)

    def test_batches_return_all_rows_once_in_id_order_with_no_id_key(self):
        bridge = bridge_module()
        batch = bridge._DEATH_READ_BATCH
        names = self.names(250)
        # Build every death row once, keyed by id, then deal them out of order
        # across the three batch reads so only a global id sort is correct.
        all_rows = {
            1000 + i: self.death_row(names[i], 60 + i, 1000 + i) for i in range(250)
        }
        reads = []
        for start in range(0, len(names), batch):
            end = min(start + batch, 250)
            ids = list(range(1000 + start, 1000 + end))
            reads.append([all_rows[rid] for rid in reversed(ids)])
        cursor = _WipeCursor(reads=reads)
        got = bridge._run_wipe_read_deaths(cursor, names)
        self.assertEqual(len(got), 250)
        # Identical rows to a single ORDER BY id read, no internal key leaked.
        self.assertEqual([r["name"] for r in got], names)
        self.assertEqual([r["age"] for r in got], [60 + i for i in range(250)])
        expected_keys = {"name", "zone", "map", "level", "killer", "age"}
        self.assertTrue(all(set(r) == expected_keys for r in got))
        # Each batch bound only its own names, then the interval seconds.
        indexed = [
            w for w in cursor.writes if w[0].lstrip().upper().startswith("SELECT")
        ]
        for index, (sql, args) in enumerate(indexed):
            start = index * batch
            batch_names = names[start : start + batch]
            self.assertEqual(args[:-1], tuple(batch_names))
            self.assertEqual(args[-1], deathloop.SLOW_READ_SECONDS)
            self.assertIn("ORDER BY id", sql)

    def test_empty_name_list_reads_nothing(self):
        bridge = bridge_module()
        cursor = _WipeCursor(reads=[])
        self.assertEqual(bridge._run_wipe_read_deaths(cursor, []), [])
        self.assertEqual(cursor.writes, [])


if __name__ == "__main__":
    unittest.main()
