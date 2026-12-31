"""A family member that nothing moves gives its raid seat to a guildmate (#2571).

An Upper Spire order needs all ten of its seats at the door, and the family's
own were always among them. One of them stood in a place it could not leave, its
stone refused again and again, so every order waited for it and ended. The names
and places are invented.
"""

import unittest
from unittest import mock

import raidrun
import spirerun
from test_spirerun import FAMILY, guild, seated
from test_stonegather_runner import _World, bridge

HEAD, OTHER = "Head", "Rogue"


def tally(name, refused, landed=0):
    return {"name": name, "refused": refused, "landed": landed}


class WhoIsStuck(unittest.TestCase):
    def test_four_refused_stones_and_none_that_landed(self):
        rows = [tally("Ana", 4), tally("Bo", 3), tally("Cy", 9, 1), tally("Di", None)]
        self.assertEqual(spirerun.stuck(rows), {"Ana"})


class TheSeats(unittest.TestCase):
    def ten(self, stuck):
        members, names = spirerun.without_stuck(
            guild(Low={"level": 56}), FAMILY, HEAD, stuck
        )
        lineup = spirerun.lineup(members, names)
        self.assertEqual(lineup.short, "")
        return seated(lineup)

    def test_a_guildmate_takes_the_seat_of_a_stuck_family_member(self):
        ten = self.ten({OTHER})
        self.assertEqual(len(ten), spirerun.SEATS)
        self.assertNotIn(OTHER, ten)
        self.assertTrue(set(FAMILY) - {OTHER} <= set(ten))

    def test_the_head_keeps_its_seat(self):
        self.assertIn(HEAD, self.ten({HEAD}))

    def test_with_nobody_stuck_the_whole_family_sits(self):
        self.assertTrue(set(FAMILY) <= set(self.ten(frozenset())))


class TheBridge(_World):
    MEMBERS = [{"name": "Zed"}, {"name": "Yan"}, {"name": "Ana"}]

    def left(self, rows, keyword=raidrun.UPPER_SPIRE):
        cur = mock.Mock()
        cur.fetchall.return_value = rows
        if isinstance(rows, Exception):
            cur.execute.side_effect = rows
        members, names = bridge._without_stuck_seats(
            cur, keyword, "Zed", self.MEMBERS, ["Zed", "Yan"]
        )
        return [m["name"] for m in members], names

    def test_the_stuck_one_is_left_out_and_said(self):
        with self.assertLogs(bridge.log, "INFO") as said:
            self.assertEqual(self.left([tally("Yan", 5)]), (["Zed", "Ana"], ["Zed"]))
        self.assertIn("Yan", said.output[0])

    def test_another_raid_keeps_its_approved_seats(self):
        self.assertEqual(self.left([tally("Yan", 5)], "moltencore")[1], ["Zed", "Yan"])

    def test_a_failed_read_changes_nothing(self):
        lost = bridge.pymysql.err.OperationalError(2013, "lost")
        with self.assertLogs(bridge.log, "ERROR"):
            self.assertEqual(self.left(lost)[1], ["Zed", "Yan"])


if __name__ == "__main__":
    unittest.main()
