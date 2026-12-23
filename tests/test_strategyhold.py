"""No strategy command goes to a member under a hold (#4490).

The bot module saves the whole live list on each `nc` and `co` command, and a hold
has `new rpg` off. The rules come from the ticket and from the module: which rows
place a hold (HoldStillAndReport's callers), the two minutes an arrived walk keeps
its own (MAIL_WALK_LINGER_SECONDS), and the ten minutes of Resurrection Sickness
after a revival. Every member here is invented.
"""

import asyncio
import unittest
from dataclasses import replace
from unittest import mock

import core
import goals
import guildgather
import strategyhold
from test_command_log_reads import DAY, HOUR, NOW, Connection, LogCase, bridge

WALK = "walk-to-trainer class max:20000"
MINUTE = 60


def row(kind="cast", command=WALK, status="verifying", quiet=0):
    return {"kind": kind, "command": command, "status": status, "quiet": quiet}


class WhichCommandsSave(unittest.TestCase):
    def test_a_sign_on_either_engine_saves(self):
        for command in (
            "nc +gather",
            "nc -new rpg",
            "co +retreat from danger",
            "nc ~grind",
            "nc !",
            "NC  +grind,-loot",
        ):
            self.assertTrue(strategyhold.saves(command), command)

    def test_a_question_another_engine_and_a_plain_order_do_not(self):
        for command in ("nc ?", "nc", "de +stay", "react +flee", "follow", "", None):
            self.assertFalse(strategyhold.saves(command), command)

    def test_every_strategy_the_bridge_hands_out_is_one_of_them(self):
        for command in (
            *goals.GATHER_STRATEGIES,
            goals.LIFE_STRATEGY,
            goals.NEGATE_LIFE_STRATEGY,
            goals.RETREAT_STRATEGY,
            goals.GRIND_OFF,
        ):
            self.assertTrue(strategyhold.saves(command), command)


class WhoIsHeld(unittest.TestCase):
    def test_a_row_that_places_a_hold_and_is_not_finished(self):
        for kind, command in (
            ("cast", WALK),
            ("job", "walk-to-spawn creature:1 max:20000"),
            ("mail", "walk-to-mailbox"),
            ("buy", "walk-to-vendor any"),
            ("job", "cross-to-map map:0"),
            ("job", "ride-to-stop map:1 x:1 y:2"),
            ("job", "hunt-spawn creature:1 max:480"),
            ("hearth", "use"),
            ("quest", "use-gameobject 7"),
            ("conjure", "water"),
        ):
            for status in ("pending", "claimed", "verifying"):
                with self.subTest(command=command, status=status):
                    held = strategyhold.why_held([row(kind, command, status)], None)
                    self.assertIn("under way", held)

    def test_a_row_that_places_none_is_no_reason(self):
        for kind, command in (
            ("bot", "nc +follow"),
            ("chat", "hello"),
            ("mail", "take-item mail:1 item:2"),
            ("job", "town"),
            ("guild", "invite"),
        ):
            self.assertEqual(
                "", strategyhold.why_held([row(kind, command, "pending")], None)
            )

    def test_an_arrived_walk_keeps_its_hold_for_two_minutes(self):
        held = strategyhold.why_held([row(status="applied", quiet=119)], None)
        self.assertIn("a moment ago", held)
        self.assertEqual(
            "", strategyhold.why_held([row(status="applied", quiet=120)], None)
        )

    def test_an_arrived_spawn_walk_stays_held_for_its_requested_seconds(self):
        # The module holds the walker on arrival for stay: seconds, then the
        # strategy gate leaves the existing two-minute safety margin.
        for stay in (1, 600, 2400):
            command = f"walk-to-spawn creature:1 stay:{stay} near:4"
            with self.subTest(stay=stay):
                self.assertTrue(
                    strategyhold.why_held(
                        [row("job", command, "applied", stay + 119)], None
                    )
                )
                self.assertEqual(
                    "",
                    strategyhold.why_held(
                        [row("job", command, "applied", stay + 120)], None
                    ),
                )

    def test_unreadable_stay_uses_the_modules_maximum_hold(self):
        # SPAWN_WALK_STAY_MAX_SECONDS is 2400; malformed values must not
        # shorten the hold. Include the gate's existing 120-second linger.
        for token in (
            "stay:",
            "stay:bad",
            "stay:0",
            "stay:-1",
            "stay:2401",
            "stay:000001",
            "stay:1 stay:2",
            "stay",
        ):
            command = f"walk-to-spawn creature:1 {token}"
            with self.subTest(token=token):
                self.assertTrue(
                    strategyhold.why_held([row("job", command, "applied", 2519)], None)
                )
                self.assertEqual(
                    "",
                    strategyhold.why_held([row("job", command, "applied", 2520)], None),
                )

    def test_spawn_walk_without_stay_keeps_the_existing_linger(self):
        command = "walk-to-spawn creature:1 max:20000 near:4"
        self.assertTrue(
            strategyhold.why_held([row("job", command, "applied", 119)], None)
        )
        self.assertEqual(
            "", strategyhold.why_held([row("job", command, "applied", 120)], None)
        )

    def test_a_spawn_walk_that_did_not_arrive_uses_only_the_existing_linger(self):
        # The module records unsuccessful walks as error or unchanged. Only
        # an applied spawn walk is known to have arrived and entered its stay.
        for status in ("error", "unchanged", "delivered"):
            for token in ("stay:1800", "stay:bad"):
                command = f"walk-to-spawn creature:1 {token}"
                with self.subTest(status=status, token=token):
                    self.assertTrue(
                        strategyhold.why_held([row("job", command, status, 119)], None)
                    )
                    self.assertEqual(
                        "",
                        strategyhold.why_held([row("job", command, status, 120)], None),
                    )

    def test_a_death_holds_through_the_sickness_after_the_revival(self):
        # The two traced members: 8 and 9 minutes after death, held until minute 12.
        for minutes in (0, 8, 9, 12, 19):
            self.assertIn("died", strategyhold.why_held([], minutes * MINUTE))
        self.assertEqual("", strategyhold.why_held([], 20 * MINUTE))
        self.assertEqual("", strategyhold.why_held([], None))


class TheOneWriter(LogCase):
    """bridge._insert_command over SQLite, with the queue's insert recorded."""

    def setUp(self):
        super().setUp()
        self.db.execute("CREATE TABLE overseer_death (character_name, created_at)")
        self.sent = []

    def send(self, command="nc +gather", source="overseer:guildgather", name="Uzza"):
        def insert(_store, order):
            self.sent.append((order.target, order.command))
            return len(self.sent)

        with (
            mock.patch.object(bridge, "_connect", self.connect),
            mock.patch.object(bridge.orders, "send", insert),
            mock.patch.object(bridge, "_record_strategy"),
        ):
            return bridge._insert_command(core.InsertCommand(name, command, source))

    def connect(self):
        self.cursor.fetchone = lambda: dict(self.cursor.rows[0])
        return Connection(self.cursor)

    def walk(self, name="Uzza", status="verifying", asked=MINUTE, changed=0):
        self.add("cast", name, status, NOW - asked, NOW - changed, command=WALK)

    def die(self, ago, name="Uzza"):
        self.db.execute("INSERT INTO overseer_death VALUES (?, ?)", (name, NOW - ago))

    def test_a_member_on_a_walk_is_not_sent_it_and_is_once_the_walk_is_over(self):
        self.walk()
        with self.assertLogs(bridge.log, "INFO") as logged:
            self.assertEqual(self.send(), 0)
        self.assertEqual(self.sent, [])
        self.assertIn(WALK, logged.output[0])
        self.db.execute(
            "UPDATE overseer_command SET status = 'applied', updated_at = ?",
            (NOW - 3 * MINUTE,),
        )
        self.assertEqual(self.send(), 1)
        self.assertEqual(self.sent, [("Uzza", "nc +gather")])

    def test_a_landed_stay_still_blocks_the_strategy_writer(self):
        # A 600-second stay and 120-second linger are still active at 719s.
        self.add(
            "job",
            "Uzza",
            "applied",
            NOW - 1000,
            NOW - 719,
            command="walk-to-spawn creature:1 stay:600",
        )
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.sent, [])
        self.db.execute("UPDATE overseer_command SET updated_at = ?", (NOW - 720,))
        self.assertEqual(self.send(), 1)

    def test_a_failed_stay_does_not_block_the_strategy_writer_after_linger(self):
        self.add(
            "job",
            "Uzza",
            "error",
            NOW - 200,
            NOW - 120,
            command="walk-to-spawn creature:1 stay:1800",
        )
        self.assertEqual(self.send(), 1)
        self.assertEqual(self.sent, [("Uzza", "nc +gather")])

    def test_a_member_that_died_minutes_ago_is_not_sent_it(self):
        self.die(9 * MINUTE)
        self.assertEqual(self.send(), 0)
        self.db.execute("DELETE FROM overseer_death")
        self.die(21 * MINUTE)
        self.assertEqual(self.send(), 1)

    def test_every_pass_that_sends_one_is_held(self):
        self.walk()
        for source in (
            "overseer:guildgather",
            "overseer:life",
            "overseer:goal",
            "overseer:reapply",
            "kin:Zork",
            "heard:Zork",
        ):
            for command in ("nc +new rpg", "co +retreat from danger"):
                self.assertEqual(self.send(command, source), 0, (source, command))
        self.assertEqual(self.sent, [])

    def test_a_persons_order_and_another_command_go_out_at_once(self):
        self.walk()
        self.assertEqual(self.send(source="discord:1"), 1)
        self.assertEqual(self.send(command="follow"), 2)

    def test_another_members_hold_and_an_old_row_are_no_reason(self):
        self.walk(name="Zork")
        self.die(MINUTE, name="Zork")
        self.walk(asked=3 * HOUR, changed=3 * HOUR)
        self.die(DAY)
        self.assertEqual(self.send(), 1)

    def test_a_realm_without_the_death_log_is_judged_by_the_rows(self):
        error = bridge.pymysql.err.ProgrammingError(1146, "no such table")
        plain = self.cursor.execute

        def execute(sql, args=()):
            if "overseer_death" in sql:
                raise error
            return plain(sql, args)

        with mock.patch.object(self.cursor, "execute", execute):
            self.assertEqual(self.send(), 1)
            self.walk()
            self.assertEqual(self.send(), 0)


class TheGatheringPass(unittest.TestCase):
    def run_pass(self, seats, held, seen):
        bot = bridge.Bridge.__new__(bridge.Bridge)
        sent = []

        def insert(cmd):
            if cmd.target_name in held:
                return 0
            sent.append((cmd.target_name, cmd.command))
            return len(sent)

        with (
            mock.patch.object(bridge.guildjobs, "entrances", return_value={}),
            mock.patch.object(bridge, "_fetch_gather_seats", return_value=seats),
            mock.patch.object(bridge, "_insert_command", side_effect=insert),
            self.assertLogs(bridge.log, "INFO") as logged,
        ):
            asyncio.run(bot._guild_gather_once(seen))
        return sent, logged.output[-1]

    def test_a_held_seat_is_told_on_the_next_pass(self):
        seats = [
            guildgather.Seat(name, 40, {182: 5}, True, True, False, False, False)
            for name in ("Uzza", "Zork")
        ]
        seats = [replace(seat, saved="+chat") for seat in seats]
        seen = {}
        sent, line = self.run_pass(seats, {"Uzza"}, seen)
        self.assertEqual(sent, [("Zork", "nc +gather,+loot")])
        self.assertIn("1 of 2", line)
        self.assertNotIn("Uzza", line)
        sent, _line = self.run_pass(seats, set(), seen)
        self.assertEqual(sent, [("Uzza", "nc +gather,+loot")])


if __name__ == "__main__":
    unittest.main()
