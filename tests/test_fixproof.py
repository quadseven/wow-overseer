"""The verdict on a merged fix, decided from counts alone (#4453).

The counts of #4401, #4438, #4439 and #4440 are the ones the ticket's table and
its follow-up record. Every other expected value is worked out by hand beside it.
"""

import contextlib
import dataclasses
import io
import sqlite3
import unittest

import fixproof
from fixproof import Reading, at_least, at_most, judge

HOUR = 3600
LIVE_AT = 1_000_000


def probe(**changes):
    base = fixproof.Probe(
        pr=1,
        ticket=2,
        what="walks sent",
        covers="the walk rung alone",
        chances="SELECT id, who AS member, t AS at FROM chance",
        effects="SELECT id, who AS member, t AS at FROM effect "
        "WHERE t >= {since} AND t < {until}",
        expect=at_least(1),
        hours=6,
        before=0,
        before_chances=9,
    )
    return dataclasses.replace(base, **changes)


def after(hours, chances, effects, **changes):
    """What a pass read `hours` after the fix went live."""
    return Reading(
        live_since=LIVE_AT,
        now=LIVE_AT + hours * HOUR,
        chances=chances,
        effects=effects,
        **changes,
    )


class RecordedFixes(unittest.TestCase):
    """The ticket's table, row by row."""

    def test_4401_handed_in_nothing_and_reads_no_effect(self):
        p = probe(expect=at_least(1), hours=32, before=0, before_chances=9)
        self.assertEqual(judge(p, after(32, 9, 0)).word, "NO EFFECT")

    def test_4440_stopped_the_repeats_and_reads_live(self):
        p = probe(expect=at_most(0), hours=15, before=35, before_chances=20)
        self.assertEqual(judge(p, after(15, 20, 0)).word, "LIVE")

    def test_4439_stopped_the_pointless_hearths_and_reads_live(self):
        p = probe(expect=at_most(0), hours=16, before=8, before_chances=231)
        self.assertEqual(judge(p, after(16, 231, 0)).word, "LIVE")

    def test_4438_met_its_expectation_before_the_fix_and_is_unproven(self):
        # 59 such hearths before the fix, 82 after it, "at least one" expected.
        p = probe(expect=at_least(1), hours=6, before=59, before_chances=5)
        self.assertEqual(judge(p, after(17, 5, 82)).word, "UNPROVEN")


class Verdicts(unittest.TestCase):
    def test_a_fix_that_is_not_running_is_not_deployed(self):
        reading = Reading(live_since=None, now=LIVE_AT, chances=None, effects=None)
        self.assertEqual(judge(probe(), reading).word, "NOT DEPLOYED")

    def test_no_chance_is_never_live(self):
        for expect, before in ((at_least(1), 0), (at_most(0), 30)):
            for hours in (1, 6, 600):
                for effects in (0, 5):
                    p = probe(expect=expect, before=before)
                    with self.subTest(expect=expect, hours=hours, effects=effects):
                        self.assertEqual(
                            judge(p, after(hours, 0, effects)).word, "NO CHANCE"
                        )

    def test_a_failed_read_is_unread_and_keeps_its_error(self):
        # Even with counts that would read LIVE.
        said = judge(probe(), after(9, 9, 9, error="1267 Illegal mix of collations"))
        self.assertEqual(said.word, "UNREAD")
        self.assertIn("1267 Illegal mix of collations", said.why)

    def test_a_count_that_was_never_read_is_unread(self):
        for chances, effects in ((None, 5), (5, None), (None, None)):
            with self.subTest(chances=chances, effects=effects):
                self.assertEqual(
                    judge(probe(), after(9, chances, effects)).word, "UNREAD"
                )

    def test_a_failed_read_of_the_start_time_is_unread_not_undeployed(self):
        reading = Reading(None, LIVE_AT, None, None, error="lost connection")
        self.assertEqual(judge(probe(), reading).word, "UNREAD")

    def test_an_expected_effect_is_live_as_soon_as_it_is_there(self):
        self.assertEqual(judge(probe(), after(1, 9, 1)).word, "LIVE")

    def test_an_absent_effect_waits_out_the_settle_time(self):
        self.assertEqual(judge(probe(), after(5.9, 9, 0)).word, "WAITING")
        self.assertEqual(judge(probe(), after(6, 9, 0)).word, "NO EFFECT")

    def test_a_stopped_effect_waits_out_the_settle_time_either_way(self):
        p = probe(expect=at_most(0), before=30)
        self.assertEqual(judge(p, after(5.9, 9, 0)).word, "WAITING")
        self.assertEqual(judge(p, after(5.9, 9, 1)).word, "WAITING")
        self.assertEqual(judge(p, after(6, 9, 1)).word, "NO EFFECT")

    def test_too_few_chances_to_show_a_rare_fault_is_not_live(self):
        # 8 faults in 240 chances is one in 30. Three faults are expected in 90
        # chances, so none in 89 may be luck and none in 90 is the fix.
        p = probe(expect=at_most(0), before=8, before_chances=240)
        self.assertEqual(judge(p, after(6, 89, 0)).word, "WAITING")
        self.assertEqual(judge(p, after(6, 90, 0)).word, "LIVE")

    def test_one_fault_in_few_chances_is_still_no_effect(self):
        p = probe(expect=at_most(0), before=8, before_chances=240)
        self.assertEqual(judge(p, after(6, 5, 1)).word, "NO EFFECT")

    def test_fewer_chances_than_the_effects_expected_is_not_no_effect(self):
        p = probe(expect=at_least(4), before=2)
        self.assertEqual(judge(p, after(6, 3, 0)).word, "WAITING")
        self.assertEqual(judge(p, after(6, 4, 0)).word, "NO EFFECT")

    def test_the_reason_gives_the_numbers(self):
        why = judge(probe(expect=at_least(4), before=2), after(6, 7, 3)).why
        self.assertEqual(why, "3 in the last 6 hours, expected at least 4, 7 chances")

    def test_the_reason_says_how_far_a_waiting_verdict_has_to_go(self):
        # One in 30 before the fix, so 90 chances settle it.
        p = probe(expect=at_most(0), before=8, before_chances=240)
        self.assertEqual(
            judge(p, after(2, 5, 0)).why,
            "0 in the 2.0 hours since it went live, of 6, expected at most 0, "
            "5 chances of the 90 that would settle it",
        )


class Refusals(unittest.TestCase):
    """What the test suite refuses in the probe file."""

    def test_a_sound_probe_is_not_refused(self):
        self.assertEqual(fixproof.refusals(probe()), [])

    def test_the_first_probe_of_4438_is_refused(self):
        found = fixproof.refusals(probe(expect=at_least(1), before=59))
        self.assertEqual(len(found), 1)
        self.assertIn("before", found[0])

    def test_a_fault_that_was_already_absent_is_refused(self):
        self.assertTrue(fixproof.refusals(probe(expect=at_most(0), before=0)))
        self.assertTrue(fixproof.refusals(probe(expect=at_most(3), before=3)))

    def test_a_before_window_with_no_chances_is_refused(self):
        self.assertTrue(fixproof.refusals(probe(before_chances=0)))

    def test_a_probe_that_names_no_path_is_refused(self):
        self.assertTrue(fixproof.refusals(probe(covers=" ")))
        self.assertTrue(fixproof.refusals(probe(what="")))

    def test_an_effect_read_without_both_ends_of_the_window_is_refused(self):
        for effects in (
            "SELECT id, who AS member, t AS at FROM effect",
            "SELECT id, who AS member, t AS at FROM effect WHERE t >= {since}",
            "SELECT id, who AS member, t AS at FROM effect WHERE t < {until}",
        ):
            with self.subTest(effects=effects):
                self.assertTrue(fixproof.refusals(probe(effects=effects)))

    def test_a_window_of_no_hours_or_over_a_week_is_refused(self):
        self.assertTrue(fixproof.refusals(probe(hours=0)))
        self.assertTrue(fixproof.refusals(probe(hours=169)))
        self.assertEqual(fixproof.refusals(probe(hours=168)), [])

    def test_the_counts_from_before_the_fix_have_no_default(self):
        named = {
            f.name: f.default
            for f in dataclasses.fields(fixproof.Probe)
            if f.name in ("before", "before_chances", "covers")
        }
        self.assertEqual(set(named), {"before", "before_chances", "covers"})
        self.assertEqual(set(named.values()), {dataclasses.MISSING})


class Reads(unittest.TestCase):
    """The SQL a probe runs, run over SQLite."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.create_function("UNIX_TIMESTAMP", 1, lambda at: at)
        for table in ("chance", "effect"):
            self.db.execute("CREATE TABLE %s (id, who, t)" % table)

    def add(self, table, *rows):
        self.db.executemany("INSERT INTO %s VALUES (?, ?, ?)" % table, rows)  # noqa: S608 - a fixture's own table name

    def test_the_window_starts_at_the_deploy_until_it_is_full(self):
        p = probe(hours=6)
        now = LIVE_AT + 2 * HOUR
        self.assertEqual(fixproof.window(p, LIVE_AT, now), (LIVE_AT, now))
        now = LIVE_AT + 10 * HOUR
        self.assertEqual(fixproof.window(p, LIVE_AT, now), (now - 6 * HOUR, now))

    def test_the_counts_take_only_the_window(self):
        self.add("chance", (1, "Ama", 5), (2, "Bel", 15))
        self.add("effect", (1, "Ama", 9), (2, "Bel", 10), (3, "Cor", 20))
        chances, effects = fixproof.count_sql(probe(), 10, 20)
        self.assertEqual(self.db.execute(chances).fetchone(), (2,))
        self.assertEqual(self.db.execute(effects).fetchone(), (1,))

    def test_a_fault_that_persists_shows_its_newest_rows(self):
        self.add("effect", *((n, "M%d" % n, n) for n in range(10, 20)))
        p = probe(expect=at_most(0), before=30)
        rows = self.db.execute(fixproof.shown_sql(p, 0, 100)).fetchall()
        self.assertEqual(
            rows,
            [
                (19, "M19", 19),
                (18, "M18", 18),
                (17, "M17", 17),
                (16, "M16", 16),
                (15, "M15", 15),
            ],
        )

    def test_an_effect_that_is_missing_shows_the_chances_it_missed(self):
        self.add("chance", (7, "Ama", 50))
        self.add("effect", (8, "Bel", 50))
        rows = self.db.execute(fixproof.shown_sql(probe(), 0, 100)).fetchall()
        self.assertEqual(rows, [(7, "Ama", 50)])


class PrintedReads(unittest.TestCase):
    """The command an author runs to fill in the counts from before the fix."""

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fixproof.main([probe(pr=44, hours=6)], list(argv))
        return code, out.getvalue()

    def test_it_prints_the_two_counts_over_the_window_before_the_fix(self):
        # 1970-01-02 00:00 UTC is 86400, and six hours before it is 64800.
        code, said = self.run_main("44", "1970-01-02 00:00")
        self.assertEqual(code, 0)
        self.assertIn("t >= 64800 AND t < 86400", said)
        self.assertEqual(said.count("SELECT COUNT(*)"), 2)

    def test_an_unknown_pull_request_says_so(self):
        with self.assertRaises(SystemExit) as raised:
            self.run_main("45", "1970-01-02 00:00")
        self.assertIn("45", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
