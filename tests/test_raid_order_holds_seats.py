"""A seat called to a raid is on no guild errand while the raid gathers (#2571).

Two raids in a row never got past the gathering, and in the third the guild
job pass sent one of the two warlocks who summon the others to a banker, five
minutes after the call.
"""

import asyncio
import inspect
import types
import unittest
from unittest import mock

import claims
import guildrun
from test_guildsocial_bridge import bridge

MINUTE = 60


def seat(name, phase="ASSEMBLE", seat_age=5, phase_age=5, keyword="ubrs"):
    return {
        "family": "Oak",
        "keyword": keyword,
        "name": name,
        "seat_age_seconds": seat_age * MINUTE,
        "latest_phase": phase,
        "phase_age_seconds": None if phase_age is None else phase_age * MINUTE,
    }


class WhoIsCalled(unittest.TestCase):
    def test_a_fresh_order_holds_its_seats_before_any_phase(self):
        rows = [seat("Warlock", None, 1, None), seat("Healer", None, 1, None)]
        self.assertEqual(guildrun.called_raid_seats(rows), {"Warlock", "Healer"})

    def test_a_raid_that_still_gathers_keeps_them_past_the_fresh_window(self):
        for phase in ("FORM", "ASSEMBLE", "RESTAGE"):
            with self.subTest(phase):
                rows = [seat("Warlock", phase, 45, 40)]
                self.assertEqual(guildrun.live_raid_seats(rows)[0], {"Warlock"})
                self.assertEqual(guildrun.called_raid_seats(rows), {"Warlock"})

    def test_a_long_gathering_keeps_them_for_three_hours(self):
        for minutes, held in ((84, {"Warlock"}), (179, {"Warlock"}), (181, set())):
            with self.subTest(minutes=minutes):
                rows = [seat("Warlock", "ASSEMBLE", 200, minutes)]
                self.assertEqual(guildrun.called_raid_seats(rows), held)

    def test_a_raid_inside_keeps_them(self):
        self.assertEqual(
            guildrun.called_raid_seats([seat("Warlock", "CLEAR", 90, 10)]), {"Warlock"}
        )

    def test_a_raid_that_stopped_gathering_lets_them_go(self):
        rows = [
            seat("Over", "IDLE", 90, 5, "ubrs"),
            seat("Hung", "ASSEMBLE", 200, 181, "moltencore"),
            seat("Never", None, 9 * 24 * 60, None, "zulgurub"),
        ]
        self.assertEqual(guildrun.called_raid_seats(rows), frozenset())


class TheRegister(unittest.TestCase):
    def owner(self):
        owner = types.SimpleNamespace(_claims=claims.Claims(), _pvp_held={})
        return owner

    def read(self, owner, names):
        source = mock.Mock(side_effect=names)
        with mock.patch.object(bridge, "_fetch_called_raid_seats", source):
            asyncio.run(bridge.Bridge._hold_called_raid_seats(owner))

    def test_a_called_seat_is_busy_for_every_guild_pass(self):
        owner = self.owner()
        self.assertEqual(owner._claims.guild_busy(owner), set())
        self.read(owner, [frozenset({"Warlock"})])
        self.assertEqual(owner._claims.guild_busy(owner), {"Warlock"})

    def test_it_is_free_again_when_the_raid_is_over(self):
        owner = self.owner()
        self.read(owner, [frozenset({"Warlock"})])
        self.read(owner, [frozenset()])
        self.assertEqual(owner._claims.guild_busy(owner), set())

    def test_a_failed_read_keeps_what_was_read_before(self):
        owner = self.owner()
        self.read(owner, [frozenset({"Warlock"})])
        with self.assertLogs(bridge.log, "ERROR"):
            self.read(owner, [bridge.pymysql.err.OperationalError(2006, "gone")])
        self.assertEqual(owner._claims.guild_busy(owner), {"Warlock"})

    def test_the_raids_own_ferry_still_takes_them(self):
        owner = self.owner()
        self.read(owner, [frozenset({"Warlock"})])
        with mock.patch.object(bridge, "_errand_names", return_value=set()):
            self.assertEqual(bridge._raid_ferry_busy(owner), set())


class TheCallers(unittest.TestCase):
    def test_every_queue_pass_reads_it_with_or_without_a_queue(self):
        source = inspect.getsource(bridge.Bridge._campaign_queue_once)
        self.assertLess(source.index("hold_called()"), source.index("if not pending:"))

    def test_the_job_pass_reads_it_before_it_asks_who_is_busy(self):
        source = inspect.getsource(bridge.Bridge._start_guild_job_pass)
        read = source.index("hold_called()")
        self.assertLess(read, source.index("self._claims.guild_busy(self)"))


if __name__ == "__main__":
    unittest.main()
