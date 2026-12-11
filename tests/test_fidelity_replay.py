"""The fidelity suite's replay (#2281): captured realm reads go through the
real read path offline, and the output is held to the credited record.

The scenarios built here are SYNTHETIC: minimal rows that exercise the
machinery, not captures of the realm. A realm capture lives under
fidelity/scenarios with provenance kind `realm`.
"""

import pathlib
import socket
import sys
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import guildrun
    import realmread
    from apiv2 import chronicle
    from apiv2 import run as apiv2_run
    from fidelity import fixture, record, replay

GUILD = "Cave"
RUN_WHERE = (
    "guild IN (%s) AND ended_at >= NOW() - INTERVAL %%s DAY AND outcome IN (%s)"
    % ("%s", ", ".join(["%s"] * len(guildrun.WENT_IN)))
)


def run_row(run_id, outcome, done, total, keyword="blackrock-depths"):
    return {
        "id": run_id,
        "guild": GUILD,
        "keyword": keyword,
        "outcome": outcome,
        "members": "",
        "bosses_done": done,
        "bosses_total": total,
        "ended_unix": 1000 + run_id,
    }


def scenario(rows, claims, name="synthetic-test"):
    """A synthetic Chronicle scenario: the reads the feed makes for one guild
    with no levels, kills or deaths, and `rows` as its went-in runs."""
    run_sql = guildrun._RUN_SQL.format(where=RUN_WHERE)
    return {
        "format": 1,
        "name": name,
        "provenance": {"kind": "synthetic", "source": "unit test machinery"},
        "surface": "chronicle",
        "args": {"guilds": [GUILD], "maps": {"230": "Blackrock Depths"}},
        "reads": [
            {
                "sql": chronicle._GUILDS_SQL.format(holes="%s"),
                "params": [GUILD],
                "rows": [{"guildid": 7, "name": GUILD}],
            },
            {
                "sql": chronicle._LEVELS_SQL.format(holes="%s"),
                "params": [7, chronicle.DAYS, chronicle.MAX_ROWS],
                "rows": [],
            },
            {
                "sql": run_sql,
                "params": [
                    GUILD,
                    chronicle.DAYS,
                    *guildrun.WENT_IN,
                    chronicle.MAX_ROWS,
                ],
                "rows": rows,
            },
            {
                "sql": chronicle._MEMBERS_SQL.format(holes="%s"),
                "params": [7],
                "rows": [],
            },
        ],
        "expect": {"runs": claims},
    }


NOT_A_FULL_CLEAR = scenario(
    [run_row(41, "cleared", 18, 19)],
    [{"run": 41, "credited": 18, "of": 19, "clear": False}],
    "synthetic-not-a-full-clear",
)
FULL_CLEAR = scenario(
    [run_row(42, "cleared", 19, 19)],
    [{"run": 42, "credited": 19, "of": 19, "clear": True}],
    "synthetic-full-clear",
)


class Replay(unittest.TestCase):
    def test_a_run_ending_one_short_credits_no_clear(self):
        result = replay.run(fixture.parse(NOT_A_FULL_CLEAR))
        self.assertEqual(result.problems, [])

    def test_a_run_with_every_encounter_credited_is_a_clear(self):
        result = replay.run(fixture.parse(FULL_CLEAR))
        self.assertEqual(result.problems, [])

    def test_a_wrong_expectation_fails_naming_the_run(self):
        wrong = scenario(
            [run_row(41, "cleared", 18, 19)],
            [{"run": 41, "credited": 18, "of": 19, "clear": True}],
        )
        result = replay.run(fixture.parse(wrong))
        self.assertEqual(len(result.problems), 1)
        self.assertIn("run 41", result.problems[0])

    def test_a_completion_flag_shortcut_turns_the_scenario_red(self):
        def shortcut(done, total):
            return True  # believes the run's own cleared word

        with mock.patch.object(guildrun, "every_boss_fell", shortcut):
            result = replay.run(fixture.parse(NOT_A_FULL_CLEAR))
        self.assertTrue(result.problems)
        self.assertIn("run 41", result.problems[0])

    def test_a_read_the_capture_does_not_hold_fails_instead_of_degrading(self):
        broken = dict(NOT_A_FULL_CLEAR, reads=NOT_A_FULL_CLEAR["reads"][:2])
        result = replay.run(fixture.parse(broken))
        self.assertTrue(result.problems)
        self.assertIn("not in the capture", result.problems[0])

    def test_replay_opens_no_socket(self):
        def refuse(*args, **kwargs):
            raise AssertionError("the replay opened a socket")

        with mock.patch.object(socket, "socket", refuse):
            result = replay.run(fixture.parse(NOT_A_FULL_CLEAR))
        self.assertEqual(result.problems, [])


LOOT_RUN = 88
LOOT_RUN_WINDOW = ("2026-12-01 20:00:00", "2026-12-01 21:00:00")
LOOT_ROWS = {
    "overseer_event": [
        {
            "member": "Alpha",
            "entry": 19019,
            "name": "Thunderfury",
            "quality": 5,
            "kind": "item_loot",
            "at": "2026-12-01 20:30:00",
        },
        {
            "member": "Bravo",
            "entry": 12345,
            "name": "Stormhelm",
            "quality": 4,
            "kind": "item_equip",
            "at": "2026-12-01 20:40:00",
        },
    ],
    "overseer_loot_council": [
        {
            "member": "Bravo",
            "entry": 22222,
            "name": "Ring of Vigor",
            "quality": 4,
            "outcome": "won",
            "at": "2026-12-01 20:50:00",
        },
    ],
}
LOOT_CLAIMS = [
    {"member": "Alpha", "entry": 19019, "source": "looted"},
    {"member": "Bravo", "entry": 12345, "source": "equipped"},
    {"member": "Bravo", "entry": 22222, "source": "won by loot council"},
]


def loot_run_row():
    return {
        "id": LOOT_RUN,
        "guild": GUILD,
        "keyword": "blackrock-depths",
        "band": "50-60",
        "composition": "",
        "tank": "Alpha",
        "members": "Alpha:tank:warrior:60,Bravo:healer:priest:60",
        "state": guildrun.ENDED,
        "outcome": "cleared",
        "bosses_done": 8,
        "bosses_total": 8,
        "created_at": LOOT_RUN_WINDOW[0],
        "ended_at": LOOT_RUN_WINDOW[1],
        "created_unix": 1000,
        "ended_unix": 2000,
        "proposer": "Alpha",
    }


class LootSource(realmread.Reader):
    """An in-memory realm holding one ended run with loot SYNTHETIC rows.

    It answers the run table and the two gear reads, and nothing else."""

    def __init__(self, events=None, council=None):
        self.events = LOOT_ROWS["overseer_event"] if events is None else events
        self.council = (
            LOOT_ROWS["overseer_loot_council"] if council is None else council
        )

    def _run(self, sql, params):
        if "FROM overseer_guild_run" in sql:
            return [loot_run_row()]
        if "FROM overseer_event" in sql and "item_loot" in sql:
            return [dict(r) for r in self.events]
        if "FROM overseer_loot_council" in sql:
            return [dict(r) for r in self.council]
        return []


def loot_fixture(source=None, name="synthetic-run-loot-attribution"):
    doc = record.record(
        "run",
        {"run": LOOT_RUN},
        source or LootSource(),
        name=name,
        kind="synthetic",
        source="unit test machinery",
    )
    return doc


class LootAttribution(unittest.TestCase):
    def test_a_loot_run_replays_green_with_no_network(self):
        fx = fixture.parse(loot_fixture())
        with mock.patch.object(socket, "socket", lambda *a, **k: 1 / 0):
            result = replay.run(fx)
        self.assertEqual(result.problems, [])
        self.assertEqual(fx.expect, {"items": LOOT_CLAIMS})

    def test_an_item_credited_to_the_wrong_member_turns_the_replay_red(self):
        fx = fixture.parse(loot_fixture())
        real = apiv2_run._gear_item

        def swapped(row, source):
            item = real(row, source)
            item["member"] = "Bravo" if item["member"] == "Alpha" else "Alpha"
            return item

        with mock.patch.object(apiv2_run, "_gear_item", swapped):
            result = replay.run(fx)
        self.assertTrue(result.problems)
        self.assertIn("19019", " ".join(result.problems))

    def test_a_looted_item_reported_as_equipped_turns_the_replay_red(self):
        fx = fixture.parse(loot_fixture())
        real = apiv2_run._gear_item

        def as_equipped(row, source):
            return real(row, "equipped" if source == "looted" else source)

        with mock.patch.object(apiv2_run, "_gear_item", as_equipped):
            result = replay.run(fx)
        self.assertTrue(result.problems)
        self.assertIn("19019", " ".join(result.problems))

    def test_chronicle_failure_messages_keep_their_wording(self):
        wrong = scenario(
            [run_row(41, "cleared", 18, 19)],
            [{"run": 41, "credited": 18, "of": 19, "clear": True}],
        )
        result = replay.run(fixture.parse(wrong))
        self.assertTrue(
            result.problems[0].startswith("run 41: the record says "),
            result.problems[0],
        )
        self.assertIn(", the overseer said ", result.problems[0])


GOAL_TALLIES = {
    "formed": 8,
    "refused": 1,
    "not_entered": 1,
    "in_flight": 1,
    "entered": 5,
    "cleared": 1,
    "wiped": 1,
    "abandoned": 1,
    "timed_out": 1,
    "clears_per_attempt": 0.2,
}


def goal_run_rows():
    outcomes = [
        "refused",
        "not entered",
        "cleared",
        "wiped",
        "abandoned",
        "timed out",
        "stalled",
    ]
    rows = [
        {
            "id": 100 + n,
            "guild": GUILD,
            "state": guildrun.ENDED,
            "outcome": outcome,
        }
        for n, outcome in enumerate(outcomes)
    ]
    rows.append({"id": 107, "guild": GUILD, "state": guildrun.INSIDE, "outcome": ""})
    return rows


class GoalSource(realmread.Reader):
    """An in-memory realm for one SYNTHETIC goal window: a clock, the run
    rows, and empty rows for every other read the goal page makes."""

    def __init__(self, rows=None):
        self.rows = goal_run_rows() if rows is None else rows

    def _run(self, sql, params):
        if "UNIX_TIMESTAMP() AS now" in sql:
            return [{"now": 100000}]
        if "FROM overseer_guild_run" in sql:
            return [dict(r) for r in self.rows]
        return []


def goal_fixture(source=None, name="synthetic-goal-run-tallies"):
    return record.record(
        "goal",
        {"guild": GUILD},
        source or GoalSource(),
        name=name,
        kind="synthetic",
        source="unit test machinery",
    )


class GoalTallies(unittest.TestCase):
    def test_a_goal_window_replays_green_with_no_network(self):
        fx = fixture.parse(goal_fixture())
        with mock.patch.object(socket, "socket", lambda *a, **k: 1 / 0):
            result = replay.run(fx)
        self.assertEqual(result.problems, [])
        self.assertEqual(fx.expect, {"runs": GOAL_TALLIES})

    def test_an_outcome_dropped_from_entered_turns_the_replay_red(self):
        fx = fixture.parse(goal_fixture())
        with mock.patch.object(
            guildrun,
            "WENT_IN",
            tuple(o for o in guildrun.WENT_IN if o != "wiped"),
        ):
            result = replay.run(fx)
        self.assertTrue(result.problems)
        self.assertIn("runs.entered", " ".join(result.problems))


if __name__ == "__main__":
    unittest.main()
