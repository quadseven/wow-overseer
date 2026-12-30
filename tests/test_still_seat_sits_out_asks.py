"""A member that has stood still sits out the group asks for a bounded while (#4431).

The guild jobs pass gives no step to a member that is spoken for: the asker of a
live dungeon ask and everybody who said yes to it. An ask that nobody fills lives
ten minutes, and a free member says yes to the next one about a minute later. Read
on the dev realm on 2026-12-26: Booga stood in Silithus from 00:22 to 09:00 UTC
with its hearth planned, was spoken for at 25 of the 26 Cave guild jobs passes from
00:17 on, and none of those asks became a run. A member that has stood still for
standstill.STILL_MINUTES is now held out of the asks long enough for a guild jobs
pass to reach it, and no more often than guildrun.STILL_HOLD_EVERY_SECONDS.
"""

import asyncio
import unittest
from unittest import mock

import guildrun
import standstill
from test_guildsocial_bridge import _Self, bridge, facts, row

MINUTE = 60.0
# The longest wait between two guild jobs passes of one guild on the dev realm
# in the 24 hours to 2026-12-26 09:00 UTC.
LONGEST_PASS_GAP_SECONDS = 32 * MINUTE


def stood(minutes, map_id=1):
    """An anchor of a member that has stood on its spot for `minutes`."""
    now = bridge.time.monotonic()
    return standstill.Anchor(map_id, 1.0, 2.0, 60, now - minutes * MINUTE, now)


class TheHoldIsBounded(unittest.TestCase):
    def test_a_member_is_held_from_the_hour_and_not_before(self):
        still = {
            "Booga": standstill.STILL_MINUTES,
            "Zotz": standstill.STILL_MINUTES - 1,
        }
        held, clock = guildrun.still_holds(still, {}, 1000.0)
        self.assertEqual(held, {"Booga"})
        self.assertEqual(clock, {"Booga": 1000.0})

    def test_the_hour_is_the_standstill_reading_s_own(self):
        self.assertEqual(guildrun.STILL_HOLD_AFTER_MINUTES, standstill.STILL_MINUTES)

    def test_past_the_hold_it_is_free_to_the_asks_and_the_clock_is_kept(self):
        past = 1000.0 + guildrun.STILL_HOLD_SECONDS
        held, clock = guildrun.still_holds({"Booga": 100}, {"Booga": 1000.0}, past)
        self.assertEqual(held, frozenset())
        self.assertEqual(clock, {"Booga": 1000.0})

    def test_still_standing_it_is_held_again_only_after_the_interval(self):
        again = 1000.0 + guildrun.STILL_HOLD_EVERY_SECONDS
        held, _ = guildrun.still_holds({"Booga": 170}, {"Booga": 1000.0}, again - 1)
        self.assertEqual(held, frozenset())
        held, clock = guildrun.still_holds({"Booga": 180}, {"Booga": 1000.0}, again)
        self.assertEqual((held, clock), ({"Booga"}, {"Booga": again}))

    def test_a_member_that_moved_is_forgotten(self):
        held, clock = guildrun.still_holds({"Booga": 0}, {"Booga": 1000.0}, 1001.0)
        self.assertEqual((held, clock), (frozenset(), {}))

    def test_a_levelling_seat_is_neither_held_nor_clocked(self):
        held, clock = guildrun.still_holds(
            {"Booga": 90, "Low": 90}, {}, 1000.0, exempt={"Low"}
        )
        self.assertEqual((held, clock), ({"Booga"}, {"Booga": 1000.0}))

    def test_one_hold_always_covers_a_guild_jobs_pass(self):
        self.assertGreater(guildrun.STILL_HOLD_SECONDS, LONGEST_PASS_GAP_SECONDS)

    def test_the_asks_keep_most_of_a_still_member_s_time(self):
        self.assertLessEqual(
            guildrun.STILL_HOLD_SECONDS, guildrun.STILL_HOLD_EVERY_SECONDS / 3
        )

    def test_a_hold_runs_when_a_seat_s_hearth_falls_due(self):
        """The hearth of a seat that levels first waits for SEAT_STILL_MINUTES."""
        first = standstill.STILL_MINUTES * MINUTE
        due = standstill.SEAT_STILL_MINUTES * MINUTE
        held, _ = guildrun.still_holds(
            {"Booga": standstill.SEAT_STILL_MINUTES}, {"Booga": first}, due
        )
        self.assertEqual(held, {"Booga"})


def social_pass(this, rows=None):
    written = []

    def the_facts(bounds):
        out = facts()
        if rows is not None:
            out["rows"] = rows
        return out

    def write(social):
        written.append(social)
        return 41 if social.form else 0

    # These pin the answered asks; seatlift forms its groups before them.
    asks_only = mock.patch.object(bridge.seatlift, "enabled", lambda: False)
    with (
        asks_only,
        mock.patch.multiple(
            bridge,
            _guild_run_gate=lambda: {"uptime": 99999, "latest": []},
            _guild_runs_in_flight=lambda: 0,
            _fetch_guild_social_facts=the_facts,
            _write_guild_social=write,
            _guild_social_names=lambda: set(),
            _guild_seat_gains=lambda names, levels: {},
        ),
    ):
        asyncio.run(bridge.Bridge._guild_social_once(this))
    return written[0]


class AStillMemberIsFreeToTheGuildJobsPass(unittest.TestCase):
    def test_its_yes_is_taken_back_and_it_is_spoken_for_no_more(self):
        this = _Self()
        this._guild_still = {"Zappy": stood(90)}
        social = social_pass(this)
        self.assertIsNone(social.form)
        self.assertEqual(social.withdraw, (3,))
        self.assertIn("Zappy", this._still_hold_since)

    def test_a_member_that_stood_a_short_while_is_seated(self):
        this = _Self()
        this._guild_still = {"Zappy": stood(30)}
        social = social_pass(this)
        self.assertIsNotNone(social.form)
        self.assertIn("Zappy", social.form.composition.names)

    def test_past_the_hold_it_is_seated_after_all(self):
        this = _Self()
        this._guild_still = {"Zappy": stood(110)}
        this._still_hold_since = {
            "Zappy": bridge.time.monotonic() - guildrun.STILL_HOLD_SECONDS - MINUTE
        }
        self.assertIsNotNone(social_pass(this).form)

    def test_a_bridge_that_has_read_no_member_yet_holds_nobody(self):
        self.assertIsNotNone(social_pass(_Self()).form)

    def test_a_levelling_seat_never_holds_back_the_run(self):
        rows = facts()["rows"]
        for r in rows:
            if r["name"] == "Zappy":
                r["target_tree"] = "Fury"  # an approved seat at level 19
        this = _Self()
        this._guild_still = {"Zappy": stood(90)}
        self.assertIsNotNone(social_pass(this, rows=rows).form)

    def test_a_member_already_in_a_run_keeps_it(self):
        held, _lent, _needs = bridge._hold_bag_room(
            {"Zappy": "in a guild run"}, set(), {}, {"Zappy"}, guildrun.STOOD_STILL
        )
        self.assertEqual(held["Zappy"], "in a guild run")

    def test_the_old_picker_skips_it_too(self):
        this = _Self()
        this._class_owed_by = {}
        this._class_board = None
        this._guild_still = {"Still": stood(90)}
        seen = []
        the_facts = facts()
        the_facts.update(rows=[row("Still", 60, 1), row("Other", 60, 8)], bag_room={})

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


if __name__ == "__main__":
    unittest.main()
