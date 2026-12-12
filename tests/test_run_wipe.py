"""A party wiping inside a live guild run is a run wipe, counted and labelled.

Measured on the dev realm on 2026-11-18: five level 60 members of one guild
died 28 times in 83 minutes to Scholomance trash inside one guild run that was
still going. The death-loop reader listed them as "Dying in Scholomance", the
same line as a lone bot that keeps walking into a zone. They are still stuck, so
they are still counted, but the cause is the run's and the reader names it:
"run wipe (run N)", its own kind, its own line in the digest.
"""

import pathlib
import sys
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import, stub_modules

with stub_modules(pymysql=PYMYSQL):
    HERE = pathlib.Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(HERE))

    import deathloop
    import guildjobs
    import guildroute
    import guildrun
    from apiv2 import health, members
    from test_guild_rest_supply import member

_discord = types.ModuleType("discord")


class _DiscordClient:
    def __init__(self, *args, **kwargs):
        pass


_discord.Client = _DiscordClient
bridge = fresh_import("bridge", discord=_discord, pymysql=PYMYSQL)

NOW = 1_800_000_000
MINUTE = 60
ZONE, MAP = 2057, 289
RUN = 6257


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
        self.assertTrue(out[RUN].reason().startswith("run wipe (run 6257): 2 members"))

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


# --- #3124: the run-wipe pass ends a wiping run once -----------------------

NOW = 1_800_000_000
RUN = 6257
MAP = 289
ZONE = 2057


def wipe_death(name, age_minutes=10, map_id=MAP, level=60):
    return {
        "name": name,
        "zone": ZONE,
        "map": map_id,
        "level": level,
        "killer": "Diseased Ghoul",
        "age": int(age_minutes * 60),
    }


def run_row(run_id, keyword, members, state="inside", started=None):
    if started is None:
        started = NOW - 3600
    return {
        "id": run_id,
        "keyword": keyword,
        "members": members,
        "state": state,
        "started": started,
    }


class _WipeCursor:
    """A cursor that replays canned runs and deaths and applies the abandon
    update in memory, so the pass can be run and repeated without a database."""

    def __init__(self, runs, deaths, now=NOW):
        self.runs = [dict(r) for r in runs]
        self.deaths = list(deaths)
        self.now = now
        self.calls = []
        self.updates = []
        self.rows = []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        lower = sql.lower()
        self.rows = []
        if lower.startswith("update"):
            run_id = params[1] if len(params) > 1 else None
            reason = params[0] if len(params) > 0 else ""
            for r in self.runs:
                if int(r.get("id")) == int(run_id):
                    r["state"] = "ended"
                    r["outcome"] = "abandoned"
                    r["why"] = reason
            self.updates.append((int(run_id), reason))
            return
        if "overseer_death" in lower:
            self.rows = list(self.deaths)
            return
        if "now()" in lower:
            self.rows = [{"now": self.now}]
            return
        if "overseer_guild_run" in lower:
            self.rows = [r for r in self.runs if str(r.get("state")) == "inside"]
            return

    def fetchall(self):
        return list(self.rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None


class TheRunWipePass(unittest.TestCase):
    def two_members_deaths(self):
        return (
            [wipe_death("Clunk", 10 + i) for i in range(5)]
            + [wipe_death("Brann", 10 + i) for i in range(5)]
        )

    def test_two_looping_members_of_one_run_end_it_once(self):
        cur = _WipeCursor(
            [
                run_row(
                    RUN,
                    "scholomance",
                    "Clunk:dps:warrior:60,Brann:tank:warrior:60",
                )
            ],
            self.two_members_deaths(),
        )
        with mock.patch.object(bridge.log, "info") as info:
            ended = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 1)
        self.assertEqual(len(cur.updates), 1)
        run_id, reason = cur.updates[0]
        self.assertEqual(run_id, RUN)
        self.assertTrue(
            reason.startswith("run wipe (run 6257): 2 members died")
        )
        self.assertTrue(info.call_args_list)
        self.assertEqual(info.call_args_list[0].args[1], RUN)
        self.assertIn("ended - abandoned", info.call_args_list[0].args[0])
        # Post-transition: the run no longer reads as inside, so its members
        # leave the stuck list on the next read.
        self.assertEqual(cur.runs[0]["state"], "ended")
        self.assertEqual(cur.runs[0]["outcome"], "abandoned")
        self.assertTrue(
            cur.runs[0]["why"].startswith("run wipe (run 6257): 2 members died")
        )

    def test_repeating_the_pass_writes_nothing(self):
        cur = _WipeCursor(
            [
                run_row(
                    RUN,
                    "scholomance",
                    "Clunk:dps:warrior:60,Brann:tank:warrior:60",
                )
            ],
            self.two_members_deaths(),
        )
        bridge._run_wipe_pass(cur)
        bridge._run_wipe_pass(cur)
        self.assertEqual(len(cur.updates), 1)
        self.assertEqual(cur.runs[0]["state"], "ended")

    def test_one_looping_member_ends_nothing(self):
        cur = _WipeCursor(
            [
                run_row(
                    RUN,
                    "scholomance",
                    "Clunk:dps:warrior:60,Brann:tank:warrior:60",
                )
            ],
            [wipe_death("Clunk", 10 + i) for i in range(5)],
        )
        ended = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(len(cur.updates), 0)
        self.assertEqual(cur.runs[0]["state"], "inside")

    def test_a_cleared_run_is_untouched(self):
        # Only Clunk still loops; Brann has no deaths in the window.
        cur = _WipeCursor(
            [
                run_row(
                    RUN,
                    "scholomance",
                    "Clunk:dps:warrior:60,Brann:tank:warrior:60",
                )
            ],
            [wipe_death("Clunk", 10 + i) for i in range(5)],
        )
        ended = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(len(cur.updates), 0)
        self.assertEqual(cur.runs[0]["state"], "inside")

    def test_deaths_in_another_map_are_excluded(self):
        cur = _WipeCursor(
            [
                run_row(
                    RUN,
                    "scholomance",
                    "Clunk:dps:warrior:60,Brann:tank:warrior:60",
                )
            ],
            [wipe_death("Clunk", 10 + i, map_id=1) for i in range(5)]
            + [wipe_death("Brann", 10 + i, map_id=1) for i in range(5)],
        )
        ended = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(len(cur.updates), 0)
        self.assertEqual(cur.runs[0]["state"], "inside")

    def test_a_death_before_run_entry_is_excluded(self):
        # The run entered an hour ago; these deaths are two hours old.
        cur = _WipeCursor(
            [
                run_row(
                    RUN,
                    "scholomance",
                    "Clunk:dps:warrior:60,Brann:tank:warrior:60",
                )
            ],
            [wipe_death("Clunk", 120) for i in range(5)]
            + [wipe_death("Brann", 120) for i in range(5)],
        )
        ended = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(len(cur.updates), 0)
        self.assertEqual(cur.runs[0]["state"], "inside")

    def test_two_runs_are_judged_apart(self):
        cur = _WipeCursor(
            [
                run_row(RUN, "scholomance", "Clunk:dps:warrior:60"),
                run_row(RUN + 1, "scholomance", "Brann:tank:warrior:60"),
            ],
            [wipe_death("Clunk", 10 + i) for i in range(5)]
            + [wipe_death("Brann", 10 + i) for i in range(5)],
        )
        ended = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(len(cur.updates), 0)
        self.assertEqual(cur.runs[0]["state"], "inside")
        self.assertEqual(cur.runs[1]["state"], "inside")


if __name__ == "__main__":
    unittest.main()
