"""A member that lost `new rpg` gets it back and keeps it (#4490).

The rules are the ticket's: a member outside a hold whose list lacks `new rpg`, or
has a `stay` nobody asked for, is given the right ones; one that is meant to stand
still is not touched. The lists below are cut down from the shape the bot module
saves ("+chat,+default,..."); every member is invented.
"""

import sqlite3
import unittest
from unittest import mock

import strategybook
import strategyhold
import strategymend
from test_command_log_reads import bridge

RIGHT = "+chat,+default,+gather,+grind,+loot,+mount,+nc,+new rpg,+quest"
LOST = RIGHT.replace("+new rpg,", "")
HELD = LOST + ",+stay"
CAST = HELD.replace("+mount,", "")  # a hold for a cast takes the mount off too
MEND = "nc +new rpg,-stay"
NOW = 100_000.0


def saved_after(saved, command):
    """The list the bot module saves after `command`: every live strategy, sorted."""
    live = {item[1:] for item in saved.split(",")}
    for item in command.split(" ", 1)[1].split(","):
        (live.add if item[0] == "+" else live.discard)(item[1:])
    return ",".join("+" + name for name in sorted(live))


def member(name="Uzza", saved=HELD, **where):
    return strategymend.Member(name, saved, **where)


class TheCommand(unittest.TestCase):
    def test_it_gives_back_what_is_missing_and_takes_the_stay(self):
        self.assertEqual(strategymend.command_for(member()), MEND)
        self.assertEqual(strategymend.command_for(member(saved=LOST)), "nc +new rpg")
        self.assertEqual(
            strategymend.command_for(member(saved=CAST)), "nc +new rpg,+mount,-stay"
        )
        both = member(saved=RIGHT + ",+stay")
        self.assertEqual(strategymend.command_for(both), "nc -stay")

    def test_a_right_list_needs_none_and_a_mended_one_is_right(self):
        """The saved list is what the next login loads, so it lasts."""
        self.assertEqual(strategymend.command_for(member(saved=RIGHT)), "")
        for broken in (HELD, LOST, CAST):
            mended = saved_after(broken, strategymend.command_for(member(saved=broken)))
            self.assertEqual(mended, RIGHT)
            self.assertEqual(strategymend.command_for(member(saved=mended)), "")

    def test_a_strategy_that_only_begins_the_same_is_another(self):
        odd = member(saved=RIGHT.replace("new rpg", "new rpg two") + ",+stay circle")
        self.assertEqual(strategymend.command_for(odd), "nc +new rpg")

    def test_the_guard_looks_at_it_like_at_every_other(self):
        self.assertTrue(strategyhold.saves(MEND))
        self.assertFalse(strategyhold.from_a_person(strategymend.SOURCE))


class WhoIsMended(unittest.TestCase):
    def names(self, *members, roster=(), orders=(), told=None):
        memo = {}
        for name, command in orders:
            memo.update(
                (s, (sign, 0.0)) for s, sign in strategybook.rows(name, command)
            )
        planned = strategymend.plan(
            members, set(roster), strategybook.book(memo), told or {}, NOW
        )
        return [name for name, _command in planned]

    def test_a_member_whose_list_is_broken(self):
        self.assertEqual(
            self.names(member("Zork"), member("Uzza", LOST), member("Mokk", RIGHT)),
            ["Uzza", "Zork"],
        )

    def test_a_member_of_a_family_is_left_to_its_own_passes(self):
        self.assertEqual(self.names(member(), roster=["Uzza"]), [])

    def test_a_member_a_person_told_to_stand_still_is_not_touched(self):
        for order in ("nc +stay", "nc -new rpg"):
            self.assertEqual(self.names(member(), orders=[("uzza", order)]), [], order)

    def test_another_order_of_a_person_does_not_keep_the_stay(self):
        for order in ("nc +grind", "co +stay", "nc -stay"):
            self.assertEqual(
                self.names(member(), orders=[("Uzza", order)]), ["Uzza"], order
            )

    def test_a_mount_a_person_took_off_stays_off(self):
        memo = {s: (sign, 0.0) for s, sign in strategybook.rows("Uzza", "nc -mount")}
        planned = strategymend.plan(
            [member(saved=CAST)], set(), strategybook.book(memo), {}, NOW
        )
        self.assertEqual(planned, [("Uzza", MEND)])

    def test_not_while_it_is_dead_fighting_grouped_or_in_an_instance(self):
        for where in (
            {"alive": False},
            {"in_combat": True},
            {"grouped": True},
            {"in_instance": True},
        ):
            self.assertEqual(self.names(member(**where)), [], where)

    def test_one_told_is_told_again_only_after_half_an_hour(self):
        self.assertEqual(self.names(member(), told={"Uzza": NOW - 1799}), [])
        self.assertEqual(self.names(member(), told={"Uzza": NOW - 1800}), ["Uzza"])


class ThePass(unittest.TestCase):
    """bridge._mend_strategies over SQLite, with the queue's insert recorded."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("NOW", 0, lambda: 1000)
        self.db.create_function("CONCAT", -1, lambda *a: "".join(map(str, a)))
        self.db.executescript(
            "CREATE TABLE overseer_snapshot (guid, name, map_id, in_combat, health, "
            "group_leader, is_bot, updated_at);"
            "ATTACH ':memory:' AS acore_playerbots;"
            "CREATE TABLE acore_playerbots.playerbots_db_store (guid, key, value);"
        )
        self.held = {}
        self.sent = []

    def add(self, guid, name, saved, is_bot=1, updated=990, map_id=1):
        self.db.execute(
            "INSERT INTO overseer_snapshot VALUES (?, ?, ?, 0, 100, '', ?, ?)",
            (guid, name, map_id, is_bot, updated),
        )
        self.save(guid, saved)
        self.db.execute(
            "INSERT INTO acore_playerbots.playerbots_db_store VALUES (?, 'co', '+aoe')",
            (guid,),
        )

    def save(self, guid, saved):
        table = "acore_playerbots.playerbots_db_store"
        self.db.execute("DELETE FROM %s WHERE guid = ? AND key = 'nc'" % table, (guid,))  # noqa: S608 - this file's table
        self.db.execute("INSERT INTO %s VALUES (?, 'nc', ?)" % table, (guid, saved))  # noqa: S608 - this file's table

    def run_pass(self, told, now=NOW):
        cursor = mock.MagicMock()
        cursor.__enter__.return_value = cursor

        def execute(sql, args=()):
            sql = sql.replace("INTERVAL 60 SECOND", "60")
            cursor.fetchall.return_value = self.db.execute(sql, args).fetchall()

        cursor.execute.side_effect = execute
        conn = mock.MagicMock()
        conn.__enter__.return_value.cursor.return_value = cursor

        def insert(_store, order):
            self.sent.append((order.target, order.command, order.source))
            return len(self.sent)

        with (
            mock.patch.object(bridge, "_connect", return_value=conn),
            mock.patch.object(bridge, "_roster_names", return_value={"Grok"}),
            mock.patch.object(bridge, "_memo_read", return_value={}),
            mock.patch.object(bridge.guildjobs, "entrances", return_value={429: ()}),
            mock.patch.object(
                bridge, "_strategy_held", side_effect=lambda n: self.held.get(n, "")
            ),
            mock.patch.object(bridge.orders, "send", insert),
        ):
            return bridge._mend_strategies(told, now)

    def test_only_a_bot_in_the_world_with_a_broken_list_is_told(self):
        self.add(1, "Uzza", HELD)
        self.add(2, "Mokk", RIGHT)
        self.add(3, "Grok", HELD)
        self.add(4, "Aplayer", HELD, is_bot=0)
        self.add(5, "Gone", HELD, updated=900)
        self.add(6, "Runner", HELD, map_id=429)
        self.add(7, "Walker", RIGHT.replace("+mount,", ""))
        self.assertEqual(self.run_pass({}), ["Uzza", "Walker"])
        self.assertEqual(
            self.sent,
            [
                ("Uzza", MEND, "overseer:mend"),
                ("Walker", "nc +mount", "overseer:mend"),
            ],
        )

    def test_a_member_with_resurrection_sickness_is_told_once_it_is_over(self):
        self.add(1, "Uzza", HELD)
        self.held = {"Uzza": "it died 9 minute(s) ago"}
        told = {}
        with self.assertLogs(bridge.log, "INFO"):
            self.assertEqual(self.run_pass(told), [])
        self.assertEqual((self.sent, told), ([], {}))
        self.held = {}
        self.assertEqual(self.run_pass(told, NOW + 300), ["Uzza"])

    def test_a_mended_member_is_not_told_again_and_a_broken_one_is(self):
        self.add(1, "Uzza", HELD)
        told = {}
        self.run_pass(told)
        self.save(1, saved_after(HELD, self.sent[0][1]))
        self.assertEqual(self.run_pass(told, NOW + 3600), [])
        self.save(1, HELD)
        self.assertEqual(self.run_pass(told, NOW + 7200), ["Uzza"])


if __name__ == "__main__":
    unittest.main()
