"""Who is about to leave by its own hearthstone, read from its rows (#2571).
Names here are invented.
"""

import unittest

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import stonegather

    from test_stonegather_runner import _Cursor, bridge, mock

MOVING = '{"reason":"character is moving","hold_applied":true}'


def row(name="Lil", status="error", age=20, since=19, **more):
    facts = {"detail": "character is moving", "result": MOVING, **more}
    return dict(name=name, status=status, age=age, since=since, **facts)


class WhoIsAboutToLeave(unittest.TestCase):
    def leaves(self, *rows):
        return "Lil" in stonegather.hearthing(rows)

    def test_an_open_row_is_a_cast_to_come(self):
        for status in ("pending", "claimed", "verifying"):
            self.assertTrue(self.leaves(row(status=status, detail="", result="")))

    def test_an_open_row_left_behind_is_not(self):
        old = stonegather.HEARTH_OPEN_SECONDS
        self.assertFalse(self.leaves(row(status="claimed", age=old)))

    def test_a_refusal_for_moving_is_cast_by_the_hold(self):
        self.assertTrue(self.leaves(row()))

    def test_it_is_over_once_the_hold_has_ended(self):
        self.assertFalse(self.leaves(row(since=stonegather.HEARTH_OWED_SECONDS)))
        # The module's hold lasts 45 seconds and the cast with its answer 15 more.
        self.assertTrue(self.leaves(row(since=59)))
        self.assertFalse(self.leaves(row(since=75)))

    def test_without_a_hold_nothing_is_owed(self):
        for result in ('{"hold_applied":false}', "", None, "cut off {"):
            with self.subTest(result):
                self.assertFalse(self.leaves(row(result=result)))

    def test_every_other_answer_is_an_end(self):
        self.assertFalse(self.leaves(row(status="applied", detail="")))
        self.assertFalse(self.leaves(row(status="unchanged", detail="no cast")))
        self.assertFalse(self.leaves(row(detail="hearthstone is on cooldown")))

    def test_the_newest_row_speaks(self):
        self.assertFalse(self.leaves(row(), row(status="applied", detail="")))
        self.assertTrue(self.leaves(row(status="applied", detail=""), row()))


class TheBridgeReadsIt(unittest.TestCase):
    def read(self, names, cursor):
        conn = mock.MagicMock()
        conn.__enter__.return_value.cursor.return_value.__enter__.return_value = cursor
        with mock.patch.object(bridge, "_connect", return_value=conn):
            return bridge._raid_stone_hearthing(names)

    def test_it_asks_for_these_names_alone_whoever_sent_the_row(self):
        cursor = _Cursor([], [row()])
        self.assertEqual(self.read({"Zed", "Lil"}, cursor), {"Lil"})
        ((sql, args),) = cursor.asked
        self.assertEqual(args, ("Lil", "Zed"))
        self.assertIn("kind = 'hearth'", sql)
        self.assertNotIn("source", sql)
        self.assertTrue(sql.endswith("ORDER BY id"))

    def test_nobody_far_asks_nothing(self):
        cursor = _Cursor([], [row()])
        self.assertEqual(self.read(frozenset(), cursor), frozenset())
        self.assertEqual(cursor.asked, [])

    def test_an_unreadable_table_holds_nobody_back(self):
        cursor = mock.Mock()
        cursor.execute.side_effect = bridge.pymysql.err.MySQLError(2013)
        with self.assertLogs(bridge.log, "WARNING"):
            self.assertEqual(self.read({"Lil"}, cursor), frozenset())


if __name__ == "__main__":
    unittest.main()
