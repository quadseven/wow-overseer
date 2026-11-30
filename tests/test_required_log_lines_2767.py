"""Two lines the bridge now writes so a decree can require them (#2767).

- the on-call summoner's sentence, from the guild job plan, once per change;
- one line at the start of a raid prep drive naming the family and the passes.

Both are log lines only: nothing here changes what the bridge decides.
"""

import asyncio
import types
import unittest

from test_family_economy_parity import FAKE_ASYNCIO, _function, _load  # noqa: F401
from test_bank_log_rate import _Clock, _Log

import raidprep  # noqa: E402

ON_CALL = "waits on call at the meeting stone at"


class _Plan:
    def __init__(self, lines):
        self.lines = lines


def _on_call_ns(log, clock):
    ns = {
        "log": log,
        "time": clock,
        "GUILD_ROUTE_NOTE_LINES": 5,
        "LOG_RESAY_SECONDS": 6 * 3600.0,
        "_SAID": {},
        "asyncio": FAKE_ASYNCIO,
    }
    return _load(["_log_capped", "_unsaid", "_log_changed", "_log_on_call_lines"], ns)


class TheOnCallLine(unittest.TestCase):
    def setUp(self):
        self.log, self.clock = _Log(), _Clock()
        self.ns = _on_call_ns(self.log, self.clock)

    def said(self):
        return [line for line in self.log.lines if ON_CALL in line]

    def test_the_sentence_is_logged_with_the_member_and_the_place(self):
        self.ns["_log_on_call_lines"](
            _Plan(
                {
                    "Hrunt": "Hrunt waits on call at the meeting stone at Blackrock Mountain"
                }
            )
        )
        self.assertEqual(
            [
                "guild jobs: Hrunt waits on call at the meeting stone at Blackrock Mountain"
            ],
            self.said(),
        )

    def test_the_standing_form_without_a_name_is_given_one(self):
        self.ns["_log_on_call_lines"](
            _Plan({"Hrunt": "waits on call at the meeting stone at Blackrock Mountain"})
        )
        self.assertEqual(
            [
                "guild jobs: Hrunt waits on call at the meeting stone at Blackrock Mountain"
            ],
            self.said(),
        )

    def test_the_walking_and_standing_forms_are_one_line(self):
        walking = {
            "Hrunt": "Hrunt waits on call at the meeting stone at Blackrock Mountain"
        }
        standing = {"Hrunt": "waits on call at the meeting stone at Blackrock Mountain"}
        self.ns["_log_on_call_lines"](_Plan(walking))
        self.ns["_log_on_call_lines"](_Plan(standing))
        self.assertEqual(1, len(self.said()), self.log.lines)

    def test_many_polls_with_the_same_state_log_one_line(self):
        plan = _Plan(
            {"Hrunt": "waits on call at the meeting stone at Blackrock Mountain"}
        )
        for _ in range(12):
            self.ns["_log_on_call_lines"](plan)
        self.assertEqual(1, len(self.said()), self.log.lines)

    def test_a_new_place_is_a_new_line(self):
        for place in ("Blackrock Mountain", "Blackrock Mountain", "Zul'Gurub"):
            self.ns["_log_on_call_lines"](
                _Plan({"Hrunt": "waits on call at the meeting stone at %s" % place})
            )
        self.assertEqual(2, len(self.said()), self.log.lines)

    def test_other_status_sentences_are_not_logged(self):
        self.ns["_log_on_call_lines"](
            _Plan(
                {
                    "Hrunt": "farms near the meeting stone at Blackrock Mountain between summons",
                    "Zug": "answers a summon at Blackrock Mountain",
                    "Oz": "Idle",
                }
            )
        )
        self.assertEqual([], self.log.lines)

    def test_the_plan_log_calls_it(self):
        import ast

        source = ast.get_source_segment(
            __import__("test_family_economy_parity").BRIDGE,
            _function("_log_guild_job_plan"),
        )
        self.assertIn("_log_on_call_lines(plan)", source)


class _Bridge:
    def __init__(self):
        self.calls = []

    async def _mail_once(self):
        self.calls.append("mail")

    async def _craft_once(self):
        self.calls.append("craft")

    async def _guild_bank_once(self):
        self.calls.append("bank")


def _drive(members, log):
    ns = {
        "log": log,
        "asyncio": types.SimpleNamespace(
            to_thread=lambda fn, *a, **k: _async(fn, *a, **k)
        ),
        "raidprep": raidprep,
        "_raidprep_members": lambda: members,
        "bonds": types.SimpleNamespace(head_of_family=lambda: "Grug"),
    }
    _load(["_drive_raid_prep"], ns)
    bridge = _Bridge()
    asyncio.run(ns["_drive_raid_prep"](bridge))
    return bridge


async def _async(fn, *a, **k):
    return fn(*a, **k)


def _members(job="raid prep"):
    return [raidprep.Member(name=n, job=job) for n in ("Grug", "Grog", "Og")]


class TheRaidPrepCycleLine(unittest.TestCase):
    def prep_lines(self, log):
        return [line for line in log.lines if line.startswith("raid prep:")]

    def test_one_line_names_the_family_and_the_passes(self):
        log = _Log()
        _drive(_members(), log)
        lines = self.prep_lines(log)
        starts = [line for line in lines if "cycle" in line]
        self.assertEqual(1, len(starts), lines)
        self.assertIn("family 'Grug'", starts[0])
        self.assertIn("mail", starts[0])
        self.assertIn("guild bank", starts[0])

    def test_the_line_comes_before_the_passes_and_does_not_change_them(self):
        log = _Log()
        bridge = _drive(_members(), log)
        self.assertEqual(["mail", "craft", "bank"], bridge.calls)

    def test_it_is_said_even_when_the_plan_finds_nothing_to_report(self):
        # No profession gap and mail_items=0: plan() answers why_not, the
        # report line is never written, and the passes still run.
        log = _Log()
        bridge = _drive(_members(), log)
        self.assertTrue(raidprep.plan(_members(), mail_items=0).why_not)
        self.assertEqual(1, len([line for line in log.lines if "cycle" in line]))
        self.assertEqual(3, len(bridge.calls))

    def test_one_drive_is_one_line_with_no_report_line_duplicated(self):
        log = _Log()
        _drive(_members(), log)
        self.assertEqual(1, len([line for line in log.lines if "cycle" in line]))


if __name__ == "__main__":
    unittest.main()
