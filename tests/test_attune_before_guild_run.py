"""A raid seat goes to Lothos before its next guild run (#4152).

On 2026-12-11 the guild job rung that walks a level 60 raid seat to Lothos
Riftwaker (#4102) gave the Molten Core attunement quest to no seat of 70 in
6.5 hours: the seats it planned were picked for guild runs first. A seat the
guild jobs pass names due (guildjobs.attune_due) is now held out of a guild
run that has not formed, within a bound, while the guild jobs pass walks it to
Lothos. A run already queued or inside is not touched, and a seat still
levelling is never held (#2106).
"""

import asyncio
import unittest
from dataclasses import replace
from unittest import mock

import attunestep
import guildjobs
import guildrun
from test_guild_seat_bags import SEAT
from test_guildjobs import only_step, plan
from test_guildsocial import ask
from test_guildsocial_bridge import _Self, bridge, facts, row
from test_seat_attunement import LOTHOS_GUID, ready_seat

MINUTE = 60.0
LOTHOS = guildjobs.Spot(
    kind="creature",
    spawn=LOTHOS_GUID,
    map_id=0,
    x=-7508.63,
    y=-1039.84,
    name="Lothos Riftwaker",
    near=int(attunestep.REACH_YARDS),
)


def due_seat(**over):
    """A level 60 raid seat with Attunement to the Core still to take."""
    (m,) = guildjobs.with_attunement(
        [ready_seat(**over)], {SEAT: "take quest:7848"}, LOTHOS
    )
    return m


class TheHoldIsBounded(unittest.TestCase):
    def test_a_due_seat_is_held_and_clocked(self):
        held, clock = guildrun.attune_holds({"Brug"}, {}, 1000.0)
        self.assertEqual(held, {"Brug"})
        self.assertEqual(clock, {"Brug": 1000.0})

    def test_past_the_wait_the_seat_is_free_to_runs_and_the_clock_is_kept(self):
        start = 1000.0
        last = start + guildrun.ATTUNE_HOLD_SECONDS - 1
        held, clock = guildrun.attune_holds({"Brug"}, {"Brug": start}, last)
        self.assertEqual(held, {"Brug"})
        past = start + guildrun.ATTUNE_HOLD_SECONDS
        held, clock = guildrun.attune_holds({"Brug"}, clock, past)
        self.assertEqual(held, frozenset(), "the guild's runs are not starved")
        self.assertEqual(clock, {"Brug": start})

    def test_a_seat_still_due_is_held_again_only_after_the_interval(self):
        start = 1000.0
        before = start + guildrun.ATTUNE_HOLD_EVERY_SECONDS - 1
        held, _ = guildrun.attune_holds({"Brug"}, {"Brug": start}, before)
        self.assertEqual(held, frozenset())
        again = start + guildrun.ATTUNE_HOLD_EVERY_SECONDS
        held, clock = guildrun.attune_holds({"Brug"}, {"Brug": start}, again)
        self.assertEqual(held, {"Brug"})
        self.assertEqual(clock, {"Brug": again})

    def test_at_most_one_hold_in_each_interval(self):
        self.assertLess(
            guildrun.ATTUNE_HOLD_SECONDS, guildrun.ATTUNE_HOLD_EVERY_SECONDS / 3
        )

    def test_a_seat_no_longer_due_is_forgotten(self):
        held, clock = guildrun.attune_holds((), {"Brug": 1000.0}, 1001.0)
        self.assertEqual((held, clock), (frozenset(), {}))

    def test_a_levelling_seat_is_neither_held_nor_clocked(self):
        held, clock = guildrun.attune_holds({"Brug", "Low"}, {}, 1000.0, exempt={"Low"})
        self.assertEqual(held, {"Brug"})
        self.assertEqual(clock, {"Brug": 1000.0})


class WhoIsDue(unittest.TestCase):
    def test_a_level_60_seat_with_the_walk_to_make_is_due(self):
        self.assertEqual(guildjobs.attune_due([due_seat()]), {SEAT})

    def test_a_seat_with_no_walk_is_not_due(self):
        self.assertEqual(guildjobs.attune_due([ready_seat()]), frozenset())

    def test_a_seat_below_the_cap_is_not_due(self):
        self.assertEqual(guildjobs.attune_due([due_seat(level=57)]), frozenset())


def social_pass(this, rows=None, asks=None, due=()):
    written = []
    this._attune_due = frozenset(due)

    def the_facts(bounds):
        out = facts()
        if rows is not None:
            out["rows"] = rows
        if asks is not None:
            out["asks"] = asks
        return out

    def write(social):
        written.append(social)
        return 41 if social.form else 0

    stubs = {
        "_guild_run_gate": lambda: {"uptime": 99999, "latest": []},
        "_guild_runs_in_flight": lambda: 0,
        "_fetch_guild_social_facts": the_facts,
        "_write_guild_social": write,
        "_guild_social_names": lambda: set(),
        "_guild_seat_gains": lambda names, levels: {},
    }
    # These pin the answered asks; seatlift forms its groups before them.
    asks_only = mock.patch.object(bridge.seatlift, "enabled", lambda: False)
    with mock.patch.multiple(bridge, **stubs), asks_only:
        asyncio.run(bridge.Bridge._guild_social_once(this))
    return written[0]


class ASeatGoesToLothosBeforeTheRunStarts(unittest.TestCase):
    """Box 1: a level 60 seat without the attunement, with a guild run about
    to form from an answered ask, is held out of it and sent to Lothos."""

    def test_the_answered_ask_forms_without_the_hold(self):
        social = social_pass(_Self())
        self.assertIsNotNone(social.form)
        self.assertIn("Zappy", social.form.composition.names)

    def test_a_due_seat_s_yes_is_taken_back_and_the_run_does_not_start(self):
        this = _Self()
        social = social_pass(this, due={"Zappy"})
        self.assertIsNone(social.form)
        self.assertEqual(social.withdraw, (3,))
        self.assertIn("Zappy", this._attune_hold_since)

    def test_held_it_is_free_to_the_guild_jobs_pass_which_walks_it_to_lothos(self):
        held, lent, needs = bridge._hold_bag_room(
            {SEAT: "on a guild job"}, {SEAT}, {SEAT: 1}, {SEAT}, guildrun.GOES_TO_LOTHOS
        )
        self.assertEqual(held[SEAT], guildrun.GOES_TO_LOTHOS)
        self.assertEqual((lent, needs), (set(), {}))
        step = only_step(plan([due_seat()], cap=20000.0), SEAT)
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)
        self.assertIn("walk-to-spawn creature:%d" % LOTHOS_GUID, step.walk.command)
        self.assertEqual([r.command for r in step.rows], ["take quest:7848"])

    def test_past_the_hold_the_seat_is_seated_after_all(self):
        this = _Self()
        this._attune_hold_since = {
            "Zappy": bridge.time.monotonic() - guildrun.ATTUNE_HOLD_SECONDS - MINUTE
        }
        social = social_pass(this, due={"Zappy"})
        self.assertIsNotNone(social.form)

    def test_a_seat_already_in_a_run_keeps_it(self):
        held, _lent, _needs = bridge._hold_bag_room(
            {"Zappy": "in a guild run"}, set(), {}, {"Zappy"}, guildrun.GOES_TO_LOTHOS
        )
        self.assertEqual(held["Zappy"], "in a guild run")

    def test_a_levelling_seat_never_holds_back_the_run(self):
        rows = facts()["rows"]
        for r in rows:
            if r["name"] == "Zappy":
                r["target_tree"] = "Fury"  # an approved seat at level 19
        social = social_pass(_Self(), rows=rows, due={"Zappy"})
        self.assertIsNotNone(social.form)

    def test_the_old_picker_skips_a_due_seat(self):
        this = _Self()
        this._class_owed_by = {}
        this._class_board = None
        this._attune_due = frozenset({"Due"})
        seen = []
        the_facts = facts()
        the_facts.update(rows=[row("Due", 60, 1), row("Other", 60, 8)], bag_room={})

        def pools(members, doors):
            seen.extend(m.name for m in members)
            return []

        with (
            mock.patch.multiple(
                bridge,
                _guild_run_gate=lambda: {"uptime": 99999, "latest": []},
                _guild_runs_in_flight=lambda: 0,
                _fetch_guild_run_facts=lambda bounds: the_facts,
            ),
            mock.patch.object(guildrun, "pools", pools),
        ):
            asyncio.run(bridge.Bridge._guild_run_once(this))
        self.assertEqual(seen, ["Other"])


def depths_rows():
    """The social fixture's five at the level of Blackrock Depths."""
    return [dict(r, level=56 + (i % 3)) for i, r in enumerate(facts()["rows"])]


def depths_ask():
    return ask(7, "Auren", target="blackrock-depths", target_label="Blackrock Depths")


class ASeatBoundForBlackrockDepthsTakesTheQuestFirst(unittest.TestCase):
    """Box 2: a seat whose next guild run is Blackrock Depths, the run that
    drops the Core Fragment, takes the quest at Lothos before it goes in."""

    def test_the_depths_ask_forms_without_the_hold(self):
        social = social_pass(_Self(), rows=depths_rows(), asks=[depths_ask()])
        self.assertIsNotNone(social.form)
        self.assertEqual(social.form.door.keyword, "blackrock-depths")
        self.assertIn("Zappy", social.form.composition.names)

    def test_a_due_seat_is_held_out_of_the_depths_and_takes_the_quest(self):
        this = _Self()
        social = social_pass(
            this, rows=depths_rows(), asks=[depths_ask()], due={"Zappy"}
        )
        self.assertIsNone(social.form)
        self.assertEqual(social.withdraw, (3,))
        step = only_step(plan([due_seat()], cap=20000.0), SEAT)
        self.assertEqual(step.goal, "Lothos Riftwaker")
        self.assertEqual([r.command for r in step.rows], ["take quest:7848"])

    def test_a_seat_holding_the_quest_is_not_due_and_goes_in(self):
        holder = replace(ready_seat(), attune=None)
        self.assertEqual(guildjobs.attune_due([holder]), frozenset())


class TheHoldSurvivesARestart(unittest.TestCase):
    def test_the_bridge_keeps_the_hold_clock_in_the_memo_store(self):
        text = open(bridge.__file__, encoding="utf-8").read()
        self.assertRegex(
            text, r'_attune_hold_since[^\n]*=\s*_ClockMemo\(\s*"attune_hold"'
        )
        self.assertIn('"_attune_hold_since", "_class_roads"', text)

    def test_the_guild_jobs_pass_names_the_due_seats(self):
        text = open(bridge.__file__, encoding="utf-8").read()
        self.assertIn("self._attune_due = guildjobs.attune_due(members)", text)


if __name__ == "__main__":
    unittest.main()
