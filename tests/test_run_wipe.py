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


def death(age_minutes, name="Clunk", level=60, killer="Diseased Ghoul", map_id=MAP):
    return {
        "name": name,
        "zone": ZONE,
        "map": map_id,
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


def two_wipe_deaths():
    """Five deaths each for the run's two members, all inside its instance
    map and after the run entered (deaths ten to fourteen minutes old)."""
    return [death(10 + i, "Clunk") for i in range(5)] + [
        death(10 + i, "Brann") for i in range(5)
    ]


def run_row(
    run_id,
    keyword,
    members,
    state="inside",
    started=None,
    bosses_done=1,
    seconds_inside=3600,
):
    """An inside run row as the pass reads it: the members as formed, with
    the follow pass's progress columns already on the row."""
    if started is None:
        started = NOW - 3600
    return {
        "id": run_id,
        "keyword": keyword,
        "members": members,
        "state": state,
        "started": started,
        "bosses_done": bosses_done,
        "seconds_inside": seconds_inside,
    }


class _WipeCursor:
    """A cursor that replays canned runs, levels and deaths and applies the
    abandon update in memory, so the pass can be run and repeated without a
    database. It answers the pass's own reads: the inside runs, the members'
    levels (characters), the deaths (deathloop.SQL) and the clock
    (UNIX_TIMESTAMP)."""

    def __init__(self, runs, deaths, now=NOW):
        self.runs = [dict(r) for r in runs]
        self.deaths = list(deaths)
        self.now = now
        self.calls = []
        self.updates = []
        self.rows = []
        self.rowcount = 0
        # A write finds its row; a test flips this to replay the race where
        # the follow pass ended the run between the read and the write.
        self.matches = True
        # The realm's level for each member, as characters holds it: the run
        # row's formation level stands in until a test says otherwise.
        self.char_levels = {}
        for r in self.runs:
            for m in guildrun._member_list(r.get("members") or ""):
                self.char_levels[m["name"]] = m["level"]

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        lower = sql.lower()
        self.rows = []
        self.rowcount = 0
        if lower.startswith("update"):
            run_id = params[1] if len(params) > 1 else None
            reason = params[0] if len(params) > 0 else ""
            self.updates.append((int(run_id), reason))
            if not self.matches:
                return
            for r in self.runs:
                if int(r.get("id")) == int(run_id):
                    r["state"] = "ended"
                    r["outcome"] = "abandoned"
                    r["why"] = reason
                    r["ended_at"] = self.now
                    self.rowcount = 1
            return
        if "overseer_death" in lower:
            # The deaths read asks for the members by name, one batch at a
            # time: a batch sees only the deaths of the names it asked for.
            asked = {str(p) for p in params[:-1]}
            self.rows = [d for d in self.deaths if str(d.get("name")) in asked]
            return
        if "from characters" in lower:
            self.rows = [
                {"name": str(p), "level": self.char_levels.get(str(p))} for p in params
            ]
            return
        if "overseer_guild_run" in lower:
            # The runs read and the active-run ownership read: both see only
            # what still reads as inside.
            self.rows = [r for r in self.runs if str(r.get("state")) == "inside"]
            return
        if "unix_timestamp" in lower:
            self.rows = [{"now": self.now}]
            return

    def fetchall(self):
        return list(self.rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None


class _BrokenCursor:
    """A cursor whose reads fault the way the driver faults when the realm
    is unreachable, so a helper's failure path runs without a database."""

    def execute(self, sql, params=()):
        raise PYMYSQL.err.MySQLError(2006, "the read failed")

    def fetchone(self):
        return None

    def fetchall(self):
        return []


class _LevelReads:
    """A cursor that answers the characters read one execute at a time and
    counts the reads, so a test sees the batches the helper asks for."""

    def __init__(self, levels, fault_on=0):
        self.levels = dict(levels)
        self.fault_on = fault_on
        self.reads = []
        self.rows = []
        self.rowcount = 0

    def execute(self, sql, params=()):
        self.reads.append(tuple(params))
        if len(self.reads) == self.fault_on:
            raise PYMYSQL.err.MySQLError(2006, "the read failed")
        self.rows = [{"name": str(p), "level": self.levels.get(str(p))} for p in params]

    def fetchall(self):
        return list(self.rows)


class _DeathReads:
    """A cursor that answers the deaths read the way the realm answers one
    IN (...): a batch sees only the deaths of the names it asked for."""

    def __init__(self, deaths, fault_on=0):
        self.deaths = list(deaths)
        self.fault_on = fault_on
        self.reads = []
        self.rows = []
        self.rowcount = 0

    def execute(self, sql, params=()):
        # The read's last parameter is the window's seconds, not a name.
        self.reads.append(tuple(params[:-1]))
        if len(self.reads) == self.fault_on:
            raise PYMYSQL.err.MySQLError(2006, "the read failed")
        asked = set(self.reads[-1])
        self.rows = [dict(d) for d in self.deaths if str(d.get("name")) in asked]

    def fetchall(self):
        return list(self.rows)


class TheRunWipePass(unittest.TestCase):
    def two_looping_members(self):
        return _WipeCursor(
            [
                run_row(
                    RUN,
                    "scholomance",
                    "Clunk:dps:warrior:60,Brann:tank:warrior:60",
                )
            ],
            two_wipe_deaths(),
        )

    def test_two_looping_members_of_one_run_end_it_once(self):
        cur = self.two_looping_members()
        with mock.patch.object(bridge.log, "info") as info:
            ended, released = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 1)
        self.assertEqual(sorted(released), ["Brann", "Clunk"])
        self.assertEqual(len(cur.updates), 1)
        run_id, reason = cur.updates[0]
        self.assertEqual(run_id, RUN)
        self.assertTrue(reason.startswith("run wipe (run 6257): 2 members died"))
        # The ending update carries ended_at like every run end, so the
        # ended-run readers (the members' cooldown, the site) see the row.
        update_sql = next(
            sql for sql, _params in cur.calls if sql.lower().startswith("update")
        )
        self.assertIn("ended_at = NOW()", update_sql)
        self.assertTrue(info.call_args_list)
        self.assertEqual(info.call_args_list[0].args[1], RUN)
        self.assertIn("ended - abandoned", info.call_args_list[0].args[0])
        self.assertEqual(info.call_args_list[0].args[2], reason)
        # Post-transition: the run no longer reads as inside, so its members
        # leave the stuck list on the next read.
        self.assertEqual(cur.runs[0]["state"], "ended")
        self.assertEqual(cur.runs[0]["outcome"], "abandoned")
        self.assertTrue(
            cur.runs[0]["why"].startswith("run wipe (run 6257): 2 members died")
        )

    def test_the_released_members_leave_the_active_run_ownership_read(self):
        cur = self.two_looping_members()
        held = bridge._guild_run_state_names(cur, ("queued", "inside"))
        self.assertEqual(set(held), {"Clunk", "Brann"})
        with mock.patch.object(bridge.log, "info"):
            ended, released = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 1)
        self.assertEqual(sorted(released), ["Brann", "Clunk"])
        # The active-run ownership read has refreshed: the released members
        # are named by no queued or inside run, so the escape a death-loop
        # member gets is offered to them on the next pass.
        self.assertEqual(bridge._guild_run_state_names(cur, ("queued", "inside")), [])
        # And the written row reads as an ended run to the members' cooldown
        # gate, so the same door is not relaunched with the same party while
        # the escape hears them out.
        self.assertTrue(guildrun.rests_members(cur.runs[0]))

    def test_a_member_that_dinged_inside_the_run_clears_the_judgment(self):
        # Clunk dinged inside the run: characters says 60 while every death
        # the ledger holds is at 59, so Clunk is not looping and Brann alone
        # is below the run-wipe threshold. A recovering run is untouched.
        cur = _WipeCursor(
            [
                run_row(
                    RUN,
                    "scholomance",
                    "Clunk:dps:warrior:59,Brann:tank:warrior:59",
                )
            ],
            [death(10 + i, "Clunk", level=59) for i in range(5)]
            + [death(10 + i, "Brann", level=59) for i in range(5)],
        )
        cur.char_levels = {"Clunk": 60, "Brann": 59}
        ended, released = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(released, [])
        self.assertEqual(len(cur.updates), 0)
        self.assertEqual(cur.runs[0]["state"], "inside")

    def test_a_write_that_matches_nothing_counts_nothing(self):
        # The follow pass ended the run between this pass's read and its
        # write: the update matches no inside row, so the pass counts and
        # says nothing, and the row stands as that ending wrote it.
        cur = self.two_looping_members()
        cur.matches = False
        with mock.patch.object(bridge.log, "info") as info:
            ended, released = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(released, [])
        self.assertEqual(info.call_args_list, [])
        self.assertEqual(cur.runs[0]["state"], "inside")

    def test_repeating_the_pass_writes_nothing(self):
        cur = self.two_looping_members()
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
            [death(10 + i, "Clunk") for i in range(5)],
        )
        ended, released = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(released, [])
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
            [death(10 + i, "Clunk") for i in range(5)],
        )
        ended, released = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(released, [])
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
            [death(10 + i, "Clunk", map_id=1) for i in range(5)]
            + [death(10 + i, "Brann", map_id=1) for i in range(5)],
        )
        ended, released = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(released, [])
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
            [death(120, "Clunk") for i in range(5)]
            + [death(120, "Brann") for i in range(5)],
        )
        ended, released = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(released, [])
        self.assertEqual(len(cur.updates), 0)
        self.assertEqual(cur.runs[0]["state"], "inside")

    def test_two_runs_are_judged_apart(self):
        cur = _WipeCursor(
            [
                run_row(RUN, "scholomance", "Clunk:dps:warrior:60"),
                run_row(RUN + 1, "scholomance", "Brann:tank:warrior:60"),
            ],
            two_wipe_deaths(),
        )
        ended, released = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 0)
        self.assertEqual(released, [])
        self.assertEqual(len(cur.updates), 0)
        self.assertEqual(cur.runs[0]["state"], "inside")
        self.assertEqual(cur.runs[1]["state"], "inside")


class TheRunWipePassReadsInSteps(unittest.TestCase):
    """The pass is split the way the Elder's complexity finding asks: the
    reads, the judgment and the ending writes each live in their own
    helper, and _run_wipe_pass stays orchestration. Every helper is pinned
    on its own, and every read fails safe - a fault aborts the pass
    without judging a run."""

    def wipe_cursor(self):
        return _WipeCursor(
            [
                run_row(
                    RUN,
                    "scholomance",
                    "Clunk:dps:warrior:60,Brann:tank:warrior:60",
                )
            ],
            two_wipe_deaths(),
        )

    def test_the_clock_judges_nothing_off_a_clock_that_reads_nothing(self):
        cur = self.wipe_cursor()
        self.assertEqual(bridge._run_wipe_clock(cur), NOW)
        cur.now = 0
        self.assertEqual(bridge._run_wipe_clock(cur), 0)
        self.assertEqual(bridge._run_wipe_clock(_BrokenCursor()), 0)

    def test_the_reads_fail_safe_without_judging(self):
        broken = _BrokenCursor()
        self.assertIsNone(bridge._run_wipe_read_runs(broken))
        self.assertIsNone(bridge._run_wipe_char_levels(broken, ["Clunk"], {}))
        self.assertIsNone(
            bridge._run_wipe_run_deaths(
                broken,
                ["Clunk"],
                NOW,
                {"Clunk": RUN},
                {RUN: NOW - 3600},
                {RUN: MAP},
                {"Clunk": 60},
            )
        )

    def test_the_index_gives_a_member_two_runs_names_the_newest(self):
        run_of, run_members, run_started, run_map, levels = bridge._run_wipe_index(
            [
                run_row(RUN + 1, "scholomance", "Clunk:dps:warrior:60"),
                run_row(RUN, "scholomance", "Clunk:dps:warrior:59"),
            ]
        )
        # Rows come newest first: the newest run a member is in wins, as
        # guildrun.inside_runs resolves it. Both rows still list him among
        # their own members, and the formation level read off the rows is
        # the last row's until characters says better.
        self.assertEqual(run_of, {"Clunk": RUN + 1})
        self.assertEqual(run_members, {RUN: ["Clunk"], RUN + 1: ["Clunk"]})
        self.assertEqual(run_map, {RUN: MAP, RUN + 1: MAP})
        self.assertEqual(run_started[RUN], NOW - 3600)
        self.assertEqual(levels, {"Clunk": 59})

    def test_the_characters_read_says_level_now(self):
        cur = self.wipe_cursor()
        cur.char_levels = {"Clunk": 60, "Brann": 61}
        levels = bridge._run_wipe_char_levels(
            cur, ["Clunk", "Brann"], {"Clunk": 59, "Brann": 59}
        )
        self.assertEqual(levels, {"Clunk": 60, "Brann": 61})

    def test_the_deaths_read_counts_only_the_runs_own_deaths(self):
        cur = _WipeCursor(
            [],
            [death(10 + i, "Clunk") for i in range(5)]
            + [death(120, "Brann", map_id=1)],
        )
        run_deaths, run_levels = bridge._run_wipe_run_deaths(
            cur,
            ["Clunk", "Brann"],
            NOW,
            {"Clunk": RUN, "Brann": RUN},
            {RUN: NOW - 3600},
            {RUN: MAP},
            {"Clunk": 60, "Brann": 60},
        )
        # Brann's death is in another map and two hours old - before the
        # run entered - so only Clunk's deaths are the run's business.
        self.assertEqual([d["name"] for d in run_deaths], ["Clunk"] * 5)
        self.assertEqual(run_levels, {"Clunk": 60})

    def test_the_ending_writes_count_only_what_matched(self):
        downs = {
            RUN: deathloop.RunStepDown(
                run=RUN, members=("Brann", "Clunk"), zone=ZONE, deaths=5
            )
        }
        cur = self.wipe_cursor()
        ended, released = bridge._run_wipe_end_runs(
            cur, downs, {RUN: ["Clunk", "Brann"]}
        )
        self.assertEqual((ended, released), (1, ["Clunk", "Brann"]))
        self.assertIn("ended_at = NOW()", cur.calls[-1][0])
        # The follow pass ended the run between the read and this write:
        # the write matches nothing and counts nothing.
        cur.matches = False
        ended, released = bridge._run_wipe_end_runs(
            cur, downs, {RUN: ["Clunk", "Brann"]}
        )
        self.assertEqual((ended, released), (0, []))
        # A write that faults ends nothing either.
        ended, released = bridge._run_wipe_end_runs(
            _BrokenCursor(), downs, {RUN: ["Clunk", "Brann"]}
        )
        self.assertEqual((ended, released), (0, []))


class TheRunWipeReadsStayBounded(unittest.TestCase):
    """The Elder's unbounded-growth findings on the reads the pass judges
    with: the characters levels and the run's own deaths are asked in
    batches of _RUN_WIPE_NAME_BATCH names, so each IN (...) clause is
    bounded however many members the realm's inside runs hold, every member
    is still read, and a batch that faults judges nothing - the same
    fail-safe the pass had when it read whole."""

    def test_the_level_read_asks_in_batches_and_loses_no_name(self):
        names = [f"Member{i:02d}" for i in range(5)]
        levels = {n: 60 - i for i, n in enumerate(names)}
        cur = _LevelReads(levels)
        with mock.patch.object(bridge, "_RUN_WIPE_NAME_BATCH", 2):
            got = bridge._run_wipe_char_levels(cur, names, {})
        self.assertEqual(got, levels)
        self.assertEqual(
            [list(r) for r in cur.reads], [names[:2], names[2:4], names[4:]]
        )

    def test_a_level_batch_fault_judges_nothing(self):
        cur = _LevelReads({"A": 60}, fault_on=2)
        with mock.patch.object(bridge, "_RUN_WIPE_NAME_BATCH", 2):
            self.assertIsNone(bridge._run_wipe_char_levels(cur, ["A", "B", "C"], {}))
        # The first batch read, then the fault: the pass judges nothing.
        self.assertEqual(len(cur.reads), 2)

    def test_the_deaths_read_asks_in_batches_and_loses_no_death(self):
        rows = [death(10 + i, "Brann") for i in range(5)] + [
            death(120, "Clunk", map_id=1)
        ]
        cur = _DeathReads(rows)
        with mock.patch.object(bridge, "_RUN_WIPE_NAME_BATCH", 2):
            run_deaths, run_levels = bridge._run_wipe_run_deaths(
                cur,
                ["Brann", "Clunk", "Hurk"],
                NOW,
                {"Brann": RUN, "Clunk": RUN, "Hurk": RUN},
                {RUN: NOW - 3600},
                {RUN: MAP},
                {"Brann": 60, "Clunk": 60, "Hurk": 60},
            )
        # Clunk's death is in another map and two hours old, Hurk's batch
        # holds none of its own: only Brann's deaths are the run's business.
        self.assertEqual([d["name"] for d in run_deaths], ["Brann"] * 5)
        self.assertEqual(run_levels, {"Brann": 60})
        self.assertEqual([list(r) for r in cur.reads], [["Brann", "Clunk"], ["Hurk"]])

    def test_a_deaths_batch_fault_judges_nothing(self):
        cur = _DeathReads(two_wipe_deaths(), fault_on=2)
        with mock.patch.object(bridge, "_RUN_WIPE_NAME_BATCH", 2):
            self.assertIsNone(
                bridge._run_wipe_run_deaths(
                    cur,
                    ["Clunk", "Brann", "Hurk"],
                    NOW,
                    {"Clunk": RUN, "Brann": RUN, "Hurk": RUN},
                    {RUN: NOW - 3600},
                    {RUN: MAP},
                    {"Clunk": 60, "Brann": 60, "Hurk": 60},
                )
            )
        self.assertEqual(len(cur.reads), 2)

    def test_the_pass_judges_the_same_way_through_batched_reads(self):
        # A run of three judged with a batch smaller than its member list:
        # the reads chunk, the judgment and the ending are what they were.
        cur = _WipeCursor(
            [
                run_row(
                    RUN,
                    "scholomance",
                    "Clunk:dps:warrior:60,Brann:tank:warrior:60,Hurk:healer:priest:60",
                )
            ],
            two_wipe_deaths(),
        )
        with mock.patch.object(bridge, "_RUN_WIPE_NAME_BATCH", 2):
            with mock.patch.object(bridge.log, "info") as info:
                ended, released = bridge._run_wipe_pass(cur)
        self.assertEqual(ended, 1)
        self.assertEqual(sorted(released), ["Brann", "Clunk", "Hurk"])
        char_reads = [p for sql, p in cur.calls if "from characters" in sql.lower()]
        self.assertEqual([len(p) for p in char_reads], [2, 1])
        death_reads = [p for sql, p in cur.calls if "overseer_death" in sql.lower()]
        self.assertEqual([len(p) - 1 for p in death_reads], [2, 1])
        self.assertTrue(info.call_args_list)

    def test_the_batch_bound_is_a_constant_the_reads_share(self):
        self.assertEqual(bridge._RUN_WIPE_NAME_BATCH, 500)


if __name__ == "__main__":
    unittest.main()
