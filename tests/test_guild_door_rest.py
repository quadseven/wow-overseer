"""A door a guild keeps losing rests for it, for a bounded time (#4457).

The asks that choose a guild's dungeon judged a door only by whether anybody
had ever cleared it, so a guild that won one run in five of a hard dungeon was
sent straight back after every loss. These pin the rule (guildrun.guild_doors),
the ask that reads it (guildsocial) and the run row that keeps it (bridge).
"""

import datetime
import types
import unittest
from unittest import mock

import guildrun
import guildsocial as gs
import test_guildsocial_bridge as social_bridge
from _stub_modules import PYMYSQL
from test_guildpug import _Conn
from test_guildsocial import (
    MAGE,
    NOW,
    ROGUE,
    ask,
    five,
    five_yeses,
    mate,
    plan,
)

bridge = social_bridge.bridge

SCHOLO, DIRE = "scholomance", "dire-maul-east-east"
LOWER = "lower-blackrock-spire"


def ran(keyword, outcome, deaths, hours_ago, guild="Cave"):
    """One ended run, as the bridge's history read returns it."""
    return {
        # Later runs have higher ids: 990 ended an hour ago, 980 two.
        "id": 1000 - int(hours_ago * 10),
        "guild": guild,
        "keyword": keyword,
        "band": "60",
        "composition": "spec-tank/spec-healer",
        "state": "ended",
        "outcome": outcome,
        "deaths": deaths,
        "ended_at": NOW - datetime.timedelta(hours=hours_ago),
    }


# The shape of the runs #4457 reports: inside each time, a boss or two at the
# most, a party's worth of deaths and more, and one clear well before them.
SCHOLOMANCE_RUNS = [
    ran(SCHOLO, "abandoned", 13, 1),
    ran(SCHOLO, "timed out", 25, 5),
    ran(SCHOLO, "stalled", 9, 9),
    ran(SCHOLO, "wiped", 20, 14),
    ran(SCHOLO, "cleared", 17, 30),
]

# Each door cleared once, longer ago than the record reads: a door the guild
# has never cleared is asked for ahead of one it has, whatever the need.
LONG_AGO = [ran(k, "cleared", 0, 24 * 9) for k in (SCHOLO, DIRE, LOWER)]
LONG_AGO.append(ran(gs.ATTUNEMENT_DOOR, "cleared", 0, 24 * 9))

# What the log and the site say of SCHOLOMANCE_RUNS at NOW (20:00).
SAID = (
    "Scholomance rests for Cave until 2026-10-05 07:00 UTC: runs 950 and 990 were "
    "lost at 25 and 13 deaths; 1 cleared of 5 runs (20%), 16.8 deaths a run"
)


def need(name, keyword, item="Robe", gain=6.0):
    return gs.Need(name, keyword, item, entry=2, gain=gain, slot="chest", preraid=True)


def both(name):
    """Scholomance is the better need, Dire Maul the next one."""
    return [need(name, SCHOLO, "Fine Robe", 9.0), need(name, DIRE)]


def asked(rows, mates=None, needs=None, asks=(), changed=None, **kw):
    mates = mates or [mate("Auren", 60, ROGUE)]
    rows = [*rows, *LONG_AGO]
    return plan(
        mates,
        asks=asks,
        needs=needs or {"Auren": both("Auren")},
        cleared=guildrun.cleared_doors(rows),
        door_runs=guildrun.guild_doors(rows, NOW, changed),
        **kw,
    ).posts


def targets(rows, **kw):
    return [p.target for p in asked(rows, **kw)]


class TheRule(unittest.TestCase):
    """guildrun.guild_doors: two costly losses in a row rest the door."""

    def rests(self, rows, changed=None, keyword=SCHOLO, guild="Cave"):
        found = guildrun.guild_doors(rows, NOW, changed).get((guild, keyword))
        return bool(found and found.rests(NOW))

    def test_two_costly_losses_in_a_row_rest_it(self):
        self.assertTrue(self.rests(SCHOLOMANCE_RUNS))
        self.assertTrue(self.rests(SCHOLOMANCE_RUNS[:2]))

    def test_one_loss_is_too_few(self):
        self.assertFalse(self.rests(SCHOLOMANCE_RUNS[:1]))
        self.assertFalse(self.rests([]))

    def test_the_rest_ends_twelve_hours_after_the_last_loss(self):
        def at(hours):
            return [ran(SCHOLO, "wiped", 20, hours), ran(SCHOLO, "wiped", 20, 40)]

        self.assertTrue(self.rests(at(11.9)))
        self.assertFalse(self.rests(at(12)))

    def test_a_loss_on_the_try_after_the_rest_rests_it_again(self):
        rows = [ran(SCHOLO, "wiped", 20, h) for h in (1, 20, 30)]
        self.assertTrue(self.rests(rows))

    def test_a_clear_ends_the_streak(self):
        rows = [
            ran(SCHOLO, "wiped", 20, 1),
            ran(SCHOLO, "cleared", 17, 4),
            ran(SCHOLO, "wiped", 20, 9),
        ]
        self.assertFalse(self.rests(rows))

    def test_a_run_refused_before_it_got_inside_is_no_loss(self):
        for outcome in ("refused", "not entered", "lost"):
            rows = [ran(SCHOLO, outcome, 5, h) for h in range(1, 9)]
            self.assertFalse(self.rests(rows), outcome)
            # Nor does it hide the losses on either side of it.
            between = [
                ran(SCHOLO, "wiped", 20, 1),
                ran(SCHOLO, outcome, 0, 2),
                ran(SCHOLO, "wiped", 20, 3),
            ]
            self.assertTrue(self.rests(between), outcome)

    def test_a_loss_that_cost_less_than_a_death_a_seat_is_skipped(self):
        cheap = [ran(DIRE, "stalled", 4, h) for h in range(1, 9)]
        self.assertFalse(self.rests(cheap, keyword=DIRE))
        self.assertTrue(
            self.rests([ran(DIRE, "stalled", 5, h) for h in (1, 2)], keyword=DIRE)
        )

    def test_another_guilds_losses_are_not_this_ones(self):
        self.assertFalse(self.rests(SCHOLOMANCE_RUNS, guild="Bonkers"))

    def test_losses_older_than_a_week_do_not_count(self):
        rows = [ran(SCHOLO, "wiped", 20, 1), ran(SCHOLO, "wiped", 20, 24 * 7 + 1)]
        self.assertFalse(self.rests(rows))

    def test_the_newest_run_is_the_one_that_ended_last(self):
        # Rows come by id; a long run can end after one that started later.
        rows = [ran(SCHOLO, "cleared", 3, 1), *SCHOLOMANCE_RUNS]
        self.assertFalse(self.rests(rows))
        self.assertFalse(self.rests(list(reversed(rows))))

    def test_a_changed_dungeon_module_starts_the_record_again(self):
        changed = NOW - datetime.timedelta(minutes=30)
        self.assertFalse(self.rests(SCHOLOMANCE_RUNS, changed))
        # One loss on the new module is one, not the third in a row.
        rows = [ran(SCHOLO, "wiped", 20, 0.1), *SCHOLOMANCE_RUNS]
        self.assertFalse(self.rests(rows, changed))
        rows = [ran(SCHOLO, "wiped", 20, 0.2), *rows]
        self.assertTrue(self.rests(rows, changed))

    def test_the_rate_counts_every_run_that_went_in(self):
        rows = [*SCHOLOMANCE_RUNS, ran(SCHOLO, "refused", 0, 2)]
        rate = guildrun.guild_doors(rows, NOW)[("Cave", SCHOLO)].rate
        self.assertEqual((rate.runs, rate.cleared, rate.deaths), (5, 1, 84))


class TheAskReadsIt(unittest.TestCase):
    def test_a_door_the_guild_keeps_losing_is_passed_over_for_the_next_need(self):
        self.assertEqual(targets([]), [SCHOLO])
        self.assertEqual(targets(SCHOLOMANCE_RUNS), [DIRE])

    def test_the_ask_says_which_record_decided_it(self):
        (post,) = asked(SCHOLOMANCE_RUNS)
        self.assertEqual(post.rested, SAID)
        self.assertEqual(asked([])[0].rested, "")

    def test_the_need_is_asked_for_again_when_the_rest_ends(self):
        rows = [ran(SCHOLO, "wiped", 20, h) for h in (12, 20)]
        self.assertEqual(targets(rows), [SCHOLO])

    def test_need_still_orders_the_doors_that_are_left(self):
        needs = {
            "Auren": [
                need("Auren", SCHOLO, gain=9.0),
                need("Auren", LOWER, gain=8.0),
                need("Auren", DIRE, gain=7.0),
            ]
        }
        rows = [*SCHOLOMANCE_RUNS, *[ran(DIRE, "cleared", 0, h) for h in (1, 2, 3)]]
        rows.append(ran(LOWER, "cleared", 0, 9))
        self.assertEqual(targets(rows, needs=needs), [LOWER])

    def test_a_guild_with_no_other_door_still_goes(self):
        needs = {"Auren": [need("Auren", SCHOLO)]}
        (post,) = asked(SCHOLOMANCE_RUNS, needs=needs)
        self.assertEqual((post.target, post.rested), (SCHOLO, ""))

    def test_an_asker_with_no_other_door_leaves_the_turn_to_a_guildmate(self):
        mates = [mate("Auren", 60, ROGUE), mate("Zappy", 58, MAGE)]
        needs = {"Auren": [need("Auren", SCHOLO)], "Zappy": [need("Zappy", DIRE)]}
        posts = asked(SCHOLOMANCE_RUNS, mates=mates, needs=needs)
        self.assertEqual([(p.asker, p.target) for p in posts], [("Zappy", DIRE)])

    def test_a_guildmate_too_far_in_level_offers_no_other_door(self):
        # The level 20 cannot join a level 60 party, so its door is no answer.
        mates = [mate("Auren", 60, ROGUE), mate("Zappy", 20, MAGE)]
        needs = {
            "Auren": [need("Auren", SCHOLO)],
            "Zappy": [need("Zappy", "deadmines")],
        }
        posts = asked(SCHOLOMANCE_RUNS, mates=mates, needs=needs)
        self.assertEqual({p.target for p in posts}, {SCHOLO, "deadmines"})

    def test_an_ask_already_out_for_the_other_door_keeps_this_one_resting(self):
        mates = [mate("Auren", 60, ROGUE), mate("Zappy", 60, MAGE)]
        out = asked(SCHOLOMANCE_RUNS, mates=mates, asks=[ask(7, "Zappy", target=DIRE)])
        self.assertEqual([p.target for p in out], [])

    def test_every_door_resting_asks_for_the_best_need(self):
        rows = [*SCHOLOMANCE_RUNS, *[ran(DIRE, "wiped", 9, h) for h in (1, 3)]]
        self.assertEqual(targets(rows), [SCHOLO])

    def test_the_core_fragments_door_rests_too(self):
        fragment = gs.Need(
            "Auren",
            gs.ATTUNEMENT_DOOR,
            "Attunement to the Core",
            quest=7848,
            attunement=True,
        )
        needs = {"Auren": [fragment, need("Auren", DIRE)]}
        self.assertEqual(targets([], needs=needs), [gs.ATTUNEMENT_DOOR])
        rows = [ran(gs.ATTUNEMENT_DOOR, "wiped", 9, h) for h in (1, 3)]
        self.assertEqual(targets(rows, needs=needs), [DIRE])


class TheRunKeepsTheRecord(unittest.TestCase):
    def form(self, rows):
        return plan(
            five(),
            asks=[ask(7, "Auren")],
            answers=five_yeses(),
            door_runs=guildrun.guild_doors(rows, NOW),
        ).form

    def written(self, rows):
        """column -> value of the overseer_guild_run row the ask's run writes."""
        sql = []
        with mock.patch.object(bridge, "_connect", lambda: _Conn(sql)):
            bridge._start_social_run(self.form(rows))
        text, args = next(s for s in sql if "INSERT INTO overseer_guild_run " in s[0])
        columns = text[text.index("(") + 1 : text.index(")")].split(", ")
        values = text[text.index("VALUES (") + 8 : text.rindex(")")].split(", ")
        given = iter(args)
        return {
            c: next(given) if v == "%s" else v.strip("'")
            for c, v in zip(columns, values, strict=True)
        }

    def test_an_asked_run_is_written_with_its_doors_rate_and_count(self):
        rows = [ran("deadmines", "cleared", 0, h) for h in (2, 4)]
        rows.append(ran("deadmines", "wiped", 9, 6))
        row = self.written(rows)
        self.assertEqual(row["dungeon_by"], "ask")
        # The stored rate is smoothed: (2 cleared + 1) / (3 runs + 2).
        self.assertEqual((row["prior_rate"], row["prior_runs"]), (0.6, 3))

    def test_a_door_with_no_record_writes_none(self):
        row = self.written([])
        self.assertEqual((row["prior_rate"], row["prior_runs"]), (None, 0))

    def test_the_site_says_the_record_of_an_asked_run(self):
        view = guildrun.run_view(
            {
                "id": 1,
                "guild": "Cave",
                "keyword": "deadmines",
                "dungeon_by": "ask",
                "proposer": "Auren",
                "state": "ended",
                "outcome": "cleared",
                "composition": "spec-tank/spec-healer",
                "prior_rate": 0.6,
                "prior_runs": 3,
            }
        )
        self.assertIn("record before this run: 2 cleared of 3 runs", view["lines"])


class TheDungeonModuleChanged(unittest.TestCase):
    """guildrun.module_change: when the running dungeon module last changed."""

    AT = NOW - datetime.timedelta(hours=2)

    def test_the_first_commit_seen_is_no_change(self):
        self.assertEqual(
            guildrun.module_change(None, "aaa", self.AT),
            (None, {"commit": "aaa", "at": ""}),
        )

    def test_another_commit_is_a_change_at_its_worldservers_start(self):
        seen = {"commit": "aaa", "at": ""}
        self.assertEqual(
            guildrun.module_change(seen, "bbb", self.AT),
            (self.AT, {"commit": "bbb", "at": "2026-10-04T18:00:00"}),
        )

    def test_a_restart_on_the_same_commit_keeps_the_time_of_the_change(self):
        seen = {"commit": "bbb", "at": "2026-10-04T18:00:00"}
        self.assertEqual(guildrun.module_change(seen, "bbb", NOW), (self.AT, None))

    def test_a_realm_that_reports_no_commit_keeps_what_was_seen(self):
        seen = {"commit": "bbb", "at": "2026-10-04T18:00:00"}
        self.assertEqual(guildrun.module_change(seen, "", None), (self.AT, None))
        self.assertEqual(guildrun.module_change(None, "", None), (None, None))


class _Reader:
    """The site's realm reader, answering each read by the table it names."""

    def __init__(self, runs, memo=()):
        self.runs = [dict(r, now=NOW) for r in runs if r["outcome"] in guildrun.WENT_IN]
        self.memo = list(memo)

    def rows(self, sql, params, fallback="", what=""):
        return self.memo if what == "overseer_bridge_memo" else self.runs


class TheSiteShowsIt(unittest.TestCase):
    """guildrun.resting_doors: why nobody goes to a door, for /api/guildruns."""

    def test_a_resting_door_is_listed_with_the_runs_that_decided_it(self):
        rows = [*SCHOLOMANCE_RUNS, *[ran(DIRE, "cleared", 1, h) for h in (1, 2)]]
        self.assertEqual(
            guildrun.resting_doors(_Reader(rows)),
            [
                {
                    "guild": "Cave",
                    "keyword": SCHOLO,
                    "place": "Scholomance",
                    "until": "2026-10-05 07:00:00",
                    "lost_runs": [950, 990],
                    "runs": 5,
                    "cleared": 1,
                    "deaths": 84,
                    "line": SAID,
                }
            ],
        )

    def test_the_rest_that_ends_last_comes_first(self):
        rows = [*SCHOLOMANCE_RUNS, *[ran(DIRE, "wiped", 9, h) for h in (0.5, 2)]]
        found = guildrun.resting_doors(_Reader(rows))
        self.assertEqual([r["keyword"] for r in found], [DIRE, SCHOLO])

    def test_it_starts_again_with_the_dungeon_module_as_the_bridge_does(self):
        memo = [{"value": '{"commit": "bbb", "at": "2026-10-04T19:30:00"}'}]
        self.assertEqual(guildrun.resting_doors(_Reader(SCHOLOMANCE_RUNS, memo)), [])

    def test_a_realm_with_no_runs_rests_nothing(self):
        self.assertEqual(guildrun.resting_doors(_Reader([])), [])


class _Rows:
    """A cursor that answers each read by the table it names."""

    def __init__(self, **tables):
        self.tables, self.row = tables, None

    def execute(self, sql, args=()):
        self.row = next((r for t, r in self.tables.items() if t in sql), None)
        if isinstance(self.row, Exception):
            raise self.row

    def fetchone(self):
        return self.row


class TheBridge(unittest.TestCase):
    AT = datetime.datetime(2026, 10, 4, 18, 0, 0)

    def read(self, **tables):
        kept = []
        with mock.patch.object(bridge, "_memo_upsert", lambda *a: kept.append(a[:3])):
            changed = bridge._dungeon_module_changed(_Rows(**tables))
        return changed, kept

    def test_it_keeps_the_commit_it_saw_and_when_it_changed(self):
        build = {"value": "bbb", "reported_at": self.AT}
        changed, kept = self.read(
            overseer_build=build,
            overseer_bridge_memo={"value": '{"commit": "aaa", "at": ""}'},
        )
        self.assertEqual(changed, self.AT)
        self.assertEqual(
            [k[2] for k in kept], [{"commit": "bbb", "at": "2026-10-04T18:00:00"}]
        )

    def test_nothing_is_written_while_the_commit_stands(self):
        build = {"value": "bbb", "reported_at": NOW}
        memo = {"value": '{"commit": "bbb", "at": "2026-10-04T18:00:00"}'}
        self.assertEqual(
            self.read(overseer_build=build, overseer_bridge_memo=memo), (self.AT, [])
        )

    def test_a_realm_with_no_build_report_has_no_change(self):
        missing = PYMYSQL.err.ProgrammingError(1146, "no such table")
        self.assertEqual(self.read(overseer_build=missing), (None, []))

    def test_another_database_error_is_raised(self):
        broken = PYMYSQL.err.OperationalError(2013, "lost connection")
        with self.assertRaises(PYMYSQL.err.OperationalError):
            self.read(overseer_build=broken)

    def test_a_rest_is_said_once_and_again_when_a_loss_moves_its_end(self):
        this = types.SimpleNamespace()
        found = guildrun.guild_doors(SCHOLOMANCE_RUNS, NOW)
        with self.assertLogs(bridge.log, "INFO") as logged:
            bridge._say_door_rests(this, found, NOW)
            bridge._say_door_rests(this, found, NOW)
        self.assertEqual(
            [r.getMessage() for r in logged.records], ["guild social: " + SAID]
        )
        later = guildrun.guild_doors(
            [ran(SCHOLO, "wiped", 8, 0.1), *SCHOLOMANCE_RUNS], NOW
        )
        with self.assertLogs(bridge.log, "INFO") as logged:
            bridge._say_door_rests(this, later, NOW)
        self.assertIn("runs 990 and 999 were lost at 13 and 8", logged.output[0])

    def pass_over(self, module_changed):
        rows = [
            mate_row
            for mate_row in social_bridge.facts()["rows"]
            if mate_row["name"] in ("Auren", "Healy")
        ]
        for r in rows:
            r["level"] = 60
        data = dict(
            social_bridge.facts(),
            rows=rows,
            asks=[],
            answers=[],
            history=[*SCHOLOMANCE_RUNS, *LONG_AGO],
            now=NOW,
            module_changed=module_changed,
        )
        needs = {"Auren": both("Auren"), "Healy": []}
        with (
            mock.patch.object(
                gs, "needs_for", side_effect=lambda m, *a, **k: needs[m.name]
            ),
            self.assertLogs(bridge.log, "INFO") as logged,
        ):
            (social,) = social_bridge.TheBridgePass().run_once(
                social_bridge._Self(), _fetch_guild_social_facts=lambda bounds: data
            )
        return [p.target for p in social.posts], "\n".join(logged.output)

    def test_the_pass_asks_for_the_next_door_and_logs_why(self):
        posts, said = self.pass_over(None)
        self.assertEqual(posts, [DIRE])
        self.assertIn(
            "Auren asks for Dire Maul (the East wing, east door); " + SAID, said
        )

    def test_the_pass_gives_a_changed_module_its_fresh_try(self):
        posts, said = self.pass_over(NOW - datetime.timedelta(minutes=5))
        self.assertEqual(posts, [SCHOLO])
        self.assertNotIn("rests for", said)


if __name__ == "__main__":
    unittest.main()
