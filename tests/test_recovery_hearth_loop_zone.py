"""A walk's recovery hearth does not carry a member back into its death loop (#3844).

A guild walk whose first step the ground refuses ends in a hearth (#625). The death
loop's own escape does not use a stone bound in the zone the member keeps dying in;
the walk's recovery did, and the member died there again within minutes. The member
and the zones here are invented.
"""

import asyncio
import types
import unittest
from unittest import mock

import guildroute
from test_guildsocial_bridge import bridge

LOOP, OTHER = 618, 361


class WhereTheStoneLands(unittest.TestCase):
    def test_a_stone_into_an_avoided_zone_is_refused(self):
        self.assertTrue(guildroute.lands_in_avoided(LOOP, {LOOP, 440}, OTHER))

    def test_a_stone_that_lands_elsewhere_is_not(self):
        self.assertFalse(guildroute.lands_in_avoided(OTHER, {LOOP}, 1377))
        self.assertFalse(guildroute.lands_in_avoided(LOOP, (), OTHER))
        self.assertFalse(guildroute.lands_in_avoided(LOOP, None, OTHER))

    def test_a_walker_stuck_in_that_zone_goes_to_its_inn(self):
        self.assertFalse(guildroute.lands_in_avoided(LOOP, {LOOP}, LOOP))

    def test_an_unread_bind_refuses_nothing(self):
        for bind in (None, 0):
            self.assertFalse(guildroute.lands_in_avoided(bind, {LOOP, 0}, OTHER))


class TheRecovery(unittest.TestCase):
    """_hearth_grounded with the realm's reads stubbed."""

    def run_it(self, memos, bind=LOOP, here=OTHER, times=1):
        sent = []
        client = types.SimpleNamespace(_ground_hearths={})
        with mock.patch.multiple(
            bridge,
            _on_roster=lambda name: False,
            _death_avoid_memos=lambda: memos,
            _movement_reads=lambda names: {"bind_zones": dict.fromkeys(names, bind)},
            _member_zones=lambda names: dict.fromkeys(names, here),
            _insert_hearth=lambda name, source: sent.append((name, source)) or 7,
        ):
            with self.assertLogs("wow-overseer", level="INFO") as said:
                for _ in range(times):
                    asyncio.run(bridge.Bridge._hearth_grounded(client, "Mira"))
        return sent, "\n".join(said.output)

    def test_it_does_not_send_the_member_back_into_the_loop(self):
        sent, said = self.run_it({"Mira": ({"zones": [LOOP]}, 9.0)}, times=2)
        self.assertEqual(sent, [])
        self.assertEqual(said.count("the stone is not used"), 1, "once an hour")

    def test_a_member_in_no_loop_hearths_as_before(self):
        for memos in ({}, None, {"Somebody": ({"zones": [LOOP]}, 9.0)}):
            with self.subTest(memos=memos):
                sent, _said = self.run_it(memos)
                self.assertEqual(sent, [("Mira", guildroute.GROUND_HEARTH_SOURCE)])

    def test_a_stone_bound_outside_the_loop_is_used(self):
        sent, _said = self.run_it({"Mira": ({"zones": [LOOP]}, 9.0)}, bind=1377)
        self.assertEqual(len(sent), 1)

    def test_a_bind_that_cannot_be_read_keeps_the_stone(self):
        lost = bridge.pymysql.err.OperationalError(2013, "lost")
        with mock.patch.object(bridge, "_member_zones", side_effect=lost):
            with (
                mock.patch.object(
                    bridge, "_death_avoid_memos", lambda: {"Mira": ({"zones": [1]}, 9)}
                ),
                mock.patch.object(
                    bridge, "_movement_reads", lambda names: {"bind_zones": {}}
                ),
                self.assertLogs("wow-overseer", level="ERROR"),
            ):
                self.assertEqual(bridge._loop_zone_of_bind("Mira"), 0)


if __name__ == "__main__":
    unittest.main()
