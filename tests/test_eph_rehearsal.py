"""The rehearsal measures: one raid night's rows in, the ticket's numbers out.

Fixture rows take their shape from the code that writes them, in the pinned
mod-overseer submodule:

- `overseer_dungeon_run_event` detail strings: overseer_decisions.cpp
  `RaidTimelineEvents` (phase rows "A -> B", "boss", "wipe", "regroup",
  "dc_skip", "cleared"; the ASSEMBLE -> ENTER row's "N of M raiders at the
  door"), written by mod_overseer.cpp `WriteRaidTimeline`. A wipe row and the
  phase change it causes come from one poll, decisions first.
- `overseer_loot_council` statuses and `decided_by` values: the table's own
  CREATE statement (2026_09_24_01_overseer_loot_council.sql).
- `overseer_travel_refusal` columns: 2026_10_18_00_overseer_travel_refusal.sql,
  written by mod_overseer.cpp `REPLACE INTO overseer_travel_refusal`.

Times are Unix seconds, as the read statements select them.
"""

import io
import json
import pathlib
import re
import tempfile
import unittest
from contextlib import redirect_stdout

from ephemeral import __main__ as cli
from ephemeral import dbschema, guard, rehearsal

T0 = 1_800_000_000
FAMILY = "Tankard"


def ev(at, kind, detail, run_number=1, phase=""):
    return {
        "family": FAMILY,
        "portal": "moltencore",
        "run_number": run_number,
        "phase": phase,
        "kind": kind,
        "detail": detail,
        "created_at": T0 + at,
    }


NIGHT = [
    ev(0, "phase", "IDLE -> FORM: the order names moltencore", phase="FORM"),
    ev(60, "phase", "FORM -> ASSEMBLE: forty in the raid", phase="ASSEMBLE"),
    ev(900, "regroup", "CLEAR stalled; regroup 1 at HOLD and arm again"),
    ev(1500, "phase", "ASSEMBLE -> ENTER: 38 of 40 raiders at the door", phase="ENTER"),
    ev(1680, "phase", "ENTER -> HOLD", phase="HOLD"),
    ev(
        1700,
        "main_tank",
        "the head is marked main tank, so the dungeon brain elects him",
    ),
    ev(1800, "phase", "HOLD -> CLEAR", phase="CLEAR"),
    ev(2400, "wipe", "the raid wiped (wipe 1)", run_number=2, phase="RECOVER"),
    ev(
        2400, "phase", "CLEAR -> RECOVER: the raid wiped", run_number=2, phase="RECOVER"
    ),
    ev(3000, "phase", "RECOVER -> HOLD", run_number=2, phase="HOLD"),
    ev(3100, "phase", "HOLD -> CLEAR", run_number=2, phase="CLEAR"),
    ev(
        3200,
        "dc_skip",
        "CLEAR stalled past its regroups; 'dc skip' 1 issued",
        run_number=2,
    ),
    ev(4000, "boss", "1 encounter done, 1 of 10 in all", run_number=2, phase="CLEAR"),
    ev(5000, "phase", "CLEAR -> IDLE: the order ended", run_number=2, phase="IDLE"),
]


def council(at, status, decided_by="", decided_after=None, family=FAMILY, map_id=409):
    return {
        "family": family,
        "map": map_id,
        "item_name": "Some Drop",
        "status": status,
        "decided_by": decided_by,
        "opened_at": T0 + at,
        "decided_at": None if decided_after is None else T0 + at + decided_after,
    }


def refusal(name, at):
    return {
        "name": name,
        "refused_target": "moltencore",
        "reason": "the road was killing the character",
        "refused_at": T0 + at,
    }


class FormedToInsideTest(unittest.TestCase):
    def test_raid_formed_to_all_inside_is_the_form_and_enter_phase_rows(self):
        m = rehearsal.measure(NIGHT, [], [], seats=(), family=FAMILY)
        self.assertEqual(m.formed_at, T0 + 60)
        self.assertEqual(m.inside_at, T0 + 1680)
        self.assertEqual(m.formed_to_inside_seconds, 1620)
        self.assertEqual((m.at_door, m.in_raid), (38, 40))

    def test_a_raid_that_never_got_inside_has_no_time(self):
        m = rehearsal.measure(NIGHT[:4], [], [], seats=(), family=FAMILY)
        self.assertIsNone(m.inside_at)
        self.assertIsNone(m.formed_to_inside_seconds)

    def test_a_raid_that_never_formed_measures_nothing(self):
        m = rehearsal.measure(NIGHT[:1], [], [], seats=(), family=FAMILY)
        self.assertIsNone(m.formed_at)
        self.assertEqual(m.wipes, ())

    def test_another_familys_rows_and_another_raid_are_left_out(self):
        other = dict(NIGHT[1], family="Other", created_at=T0 + 5)
        dungeon = dict(NIGHT[1], portal="ragefire", created_at=T0 + 6)
        m = rehearsal.measure([other, dungeon, *NIGHT], [], [], seats=(), family=FAMILY)
        self.assertEqual(m.formed_at, T0 + 60)


class WipesAndKillsTest(unittest.TestCase):
    def test_each_wipe_carries_its_attempt_and_recovery_time(self):
        m = rehearsal.measure(NIGHT, [], [], seats=(), family=FAMILY)
        self.assertEqual(
            m.wipes, (rehearsal.Wipe(attempt=1, at=T0 + 2400, recovery_seconds=600),)
        )

    def test_a_wipe_still_recovering_has_no_recovery_time(self):
        m = rehearsal.measure(NIGHT[:9], [], [], seats=(), family=FAMILY)
        self.assertEqual(m.wipes[0].recovery_seconds, None)

    def test_first_pull_to_first_boss_includes_the_trash(self):
        m = rehearsal.measure(NIGHT, [], [], seats=(), family=FAMILY)
        self.assertEqual(m.first_pull_to_first_boss_seconds, 2200)
        self.assertEqual(m.bosses, 1)

    def test_the_night_ends_at_the_row_back_to_idle(self):
        m = rehearsal.measure(NIGHT, [], [], seats=(), family=FAMILY)
        self.assertEqual(m.ended_at, T0 + 5000)

    def test_stall_rows_are_counted_by_kind(self):
        m = rehearsal.measure(NIGHT, [], [], seats=(), family=FAMILY)
        self.assertEqual(m.stalls, {"regroup": 1, "dc_skip": 1})


class LootAndRefusalTest(unittest.TestCase):
    def test_loot_council_counts_one_decision_per_drop_by_who_decided(self):
        rows = [
            council(2000, "given", "jev", 30),
            council(2100, "given", "heuristic", 90),
            council(2200, "open"),
            council(2300, "given", "jev", 60, family="Other"),
            council(2300, "given", "jev", 60, map_id=230),
            council(9000, "given", "jev", 60),
        ]
        m = rehearsal.measure(NIGHT, rows, [], seats=(), family=FAMILY)
        self.assertEqual(m.loot.drops, 3)
        self.assertEqual(m.loot.by_status, {"given": 2, "open": 1})
        self.assertEqual(m.loot.decided_by, {"jev": 1, "heuristic": 1})
        self.assertEqual(m.loot.decision_seconds, (30, 90))

    def test_seats_must_be_a_list_or_tuple_of_names(self):
        for seats in ("Ashe", None):
            with self.assertRaises(TypeError):
                rehearsal.measure(NIGHT, [], [], seats=seats, family=FAMILY)

    def test_travel_refusals_are_the_seated_raiders_inside_the_night(self):
        rows = [refusal("Ashe", 400), refusal("Bram", 400), refusal("Ashe", 9000)]
        m = rehearsal.measure(NIGHT, [], rows, seats=("Ashe",), family=FAMILY)
        self.assertEqual(m.travel_refusals, (("Ashe", T0 + 400, "moltencore"),))


class ReportTest(unittest.TestCase):
    def test_the_report_names_every_measure(self):
        rows = [council(2000, "given", "jev", 30)]
        lines = rehearsal.report_lines(
            rehearsal.measure(NIGHT, rows, [], seats=(), family=FAMILY)
        )
        text = "\n".join(lines)
        for want in (
            "formed to all inside: 1620 s (38 of 40 at the door)",
            "wipe 1: recovered in 600 s",
            "first pull to first boss (trash included): 2200 s",
            "loot council: 1 drops",
            "stall rows: dc_skip 1, regroup 1",
            "travel refusals: none",
        ):
            self.assertIn(want, text)
        self.assertTrue(text.isascii())

    def test_the_report_says_what_was_not_reached(self):
        lines = rehearsal.report_lines(
            rehearsal.measure(NIGHT[:4], [], [], seats=(), family=FAMILY)
        )
        self.assertIn("formed to all inside: not reached", "\n".join(lines))


class RehearsalReportCommandTest(unittest.TestCase):
    """`eph rehearsal-report` is the entry point that runs `measure`."""

    def run_cli(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(list(argv))
        return code, buf.getvalue()

    def test_the_command_prints_the_measures_of_the_rows_file(self):
        rows = {
            "events": NIGHT,
            "loot": [council(2000, "given", "jev", 30)],
            "refusals": [refusal("Ashe", 2000)],
            "seats": [{"name": "Ashe"}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "night.json"
            path.write_text(json.dumps(rows), encoding="utf-8")
            code, out = self.run_cli("rehearsal-report", str(path), "--family", FAMILY)
        self.assertEqual(code, 0)
        self.assertIn("formed to all inside: 1620 s (38 of 40 at the door)", out)
        self.assertIn("loot council: 1 drops", out)
        self.assertIn("travel refusals: Ashe (moltencore)", out)

    def test_an_unreadable_rows_file_exits_2_and_says_why(self):
        code, out = self.run_cli(
            "rehearsal-report", "/nonexistent/night.json", "--family", FAMILY
        )
        self.assertEqual(code, 2)
        self.assertIn("error: /nonexistent/night.json", out)


class ReadStatementsTest(unittest.TestCase):
    SCHEMA = dbschema.Schema.load()

    def test_every_read_passes_the_guards_read_only_rule(self):
        for sql in rehearsal.READS.values():
            self.assertTrue(sql.lstrip().upper().startswith("SELECT"), sql)
            self.assertIsNone(guard._READ_ONLY_FORBIDDEN.search(sql), sql)

    def test_every_read_names_columns_the_schema_has(self):
        # The names come from the SQL itself, so a column renamed inside a
        # READS statement (ORDER BY included) cannot pass against a stale list.
        for key, sql in rehearsal.READS.items():
            source = re.search(r"FROM `([^`]+)`\.`([^`]+)`", sql)
            self.assertIsNotNone(source, key)
            db, table = source.groups()
            have = self.SCHEMA.columns(table, db)
            self.assertIsNotNone(have, f"{key}: {db}.{table}")
            named = set(re.findall(r"`([^`]+)`", sql)) - {db, table}
            self.assertTrue(named, key)
            self.assertLessEqual(
                named, set(have), f"{key}: {sorted(named - set(have))}"
            )


if __name__ == "__main__":
    unittest.main()
