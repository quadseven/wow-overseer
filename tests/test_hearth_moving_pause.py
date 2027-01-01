"""A hearth refused as moving is cast by the worldserver's own hold (#3844).

WHY THIS EXISTS. The worldserver holds a member it refused as moving, and that hold
casts the stone some ten seconds later. The row that asked is never told. The step
asked again into that cast, met "already casting", then a spent stone, and let go of
a member that stood at home, so its walk on to safer ground was never written.

A guild step asks for a hearth up to RECALL_ATTEMPTS times, some
seconds apart, for the gap in a fight. A member whose feet do not stop has no
such gap: nearly every ask after the third "moving" in a row met the same answer,
and one member was asked fifteen times in a quarter of an hour.
"""

import asyncio
import types
import unittest
from unittest import mock

import guildjobs
from test_guildsocial_bridge import bridge

MOVING = ("error", "character is moving")
FIGHT = ("error", "character is in combat")
CASTING = ("error", "character is already casting")
HOME = ("applied", "")


def asked(answers, command="use", home=(), slept=None, walk=None, kept=()):
    """(went home, how many asks) of one hearth row met by `answers`. `home` is
    what each look at where the member stands reads: elsewhere when it ends. `kept`
    is whether it is dead or in a fight before each ask: free when it ends."""
    row = guildjobs.guildcorps.Row("hearth", command, "", "guildjobs:hearth:Pebble")
    step = guildjobs.guildcorps.Step("Pebble", "hearth", 0, "goes home", rows=(row,))
    queue, rows = list(answers), []

    async def answer(row_id, seconds):
        status, detail = queue.pop(0)
        return {"status": status, "detail": detail}

    this = types.SimpleNamespace(_await_corps_answer=answer)
    looks, holds = iter(home), iter(kept)
    nap = mock.AsyncMock(
        side_effect=lambda s: slept.append(s) if slept is not None else None
    )
    insert = mock.Mock(side_effect=lambda *a: rows.append(a) or len(rows))
    with (
        mock.patch.object(bridge, "_insert_corps_row", insert),
        mock.patch.object(bridge.asyncio, "sleep", nap),
        mock.patch.object(bridge, "_stands_at_home", lambda name: next(looks, False)),
        mock.patch.object(bridge, "_own_walk_open", lambda name: walk or {}),
        mock.patch.object(
            bridge, "_cannot_hearth_now", lambda name: next(holds, False)
        ),
    ):
        went = asyncio.run(bridge.Bridge._recall_row(this, step, row))
    return went, len(rows)


class TheHoldCastsTheStone(unittest.TestCase):
    def test_a_member_home_after_one_moving_is_not_asked_again(self):
        slept = []
        self.assertEqual((True, 1), asked([MOVING], home=(True,), slept=slept))
        self.assertEqual([guildjobs.HOLD_CASTS_SECONDS], slept)

    def test_already_casting_after_a_moving_is_that_cast(self):
        self.assertEqual((True, 2), asked([MOVING, CASTING], home=(False, True)))

    def test_already_casting_alone_is_another_cast(self):
        slept = []
        self.assertEqual((True, 2), asked([CASTING, HOME], home=(True,), slept=slept))
        self.assertEqual([guildjobs.RECALL_ASK_SECONDS], slept)

    def test_where_it_stands_is_read_off_the_snapshot_and_the_bind(self):
        row = {"map_id": 1, "pos_x": 10.0, "pos_y": 5.0, "pos_z": 0.0}
        home = {"home_map": 1, "home_x": 12.0, "home_y": 5.0, "home_z": 0.0}
        for got, want in (
            ({**row, **home}, True),
            ({**row, **home, "home_x": 900.0}, False),
            (None, False),
        ):
            conn = mock.MagicMock()
            conn.__enter__.return_value = conn
            cur = conn.cursor.return_value.__enter__.return_value
            cur.fetchone.return_value = got
            with mock.patch.object(bridge, "_connect", return_value=conn):
                self.assertIs(want, bridge._stands_at_home("Pebble"))


class DeadOrInAFight(unittest.TestCase):
    def test_it_is_asked_once_when_the_fight_is_over(self):
        slept = []
        got = asked([HOME], kept=(True, True, False), slept=slept)
        self.assertEqual((True, 1), got)
        self.assertEqual([guildjobs.RECALL_ASK_SECONDS] * 2, slept)

    def test_after_a_refusal_it_waits_for_the_end_of_the_fight(self):
        self.assertEqual(
            (True, 2), asked([FIGHT, HOME], kept=(False, True, True, False))
        )

    def test_the_last_try_always_asks_so_a_row_stands_for_the_hours_brake(self):
        tries = guildjobs.RECALL_ATTEMPTS
        for answer in (FIGHT, ("error", "character is dead")):
            with self.subTest(answer=answer):
                self.assertEqual((False, 1), asked([answer], kept=(True,) * tries))

    def test_the_wait_is_said_once(self):
        with self.assertLogs(bridge.log, "INFO") as said:
            asked([HOME], kept=(True, True, True, False))
        self.assertEqual(1, sum("waits" in line for line in said.output))

    def test_the_knights_recall_is_asked_as_before(self):
        self.assertEqual((True, 1), asked([HOME], command="recall", kept=(True,)))

    def test_who_cannot_hearth(self):
        for health, fights, want in (
            (0, 0, True),
            (1, 0, True),
            (900, 1, True),
            (900, 0, False),
            (None, 0, False),
        ):
            conn = mock.MagicMock()
            cur = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
            cur.fetchone.return_value = (
                None if health is None else {"health": health, "in_combat": fights}
            )
            with (
                self.subTest(health=health, fights=fights),
                mock.patch.object(bridge, "_connect", return_value=conn),
            ):
                self.assertIs(want, bridge._cannot_hearth_now("Pebble"))


class AWalkOfOursHasTheMember(unittest.TestCase):
    WALK = {"id": 7, "command": "walk-to-mailbox 5 max:20000"}

    def test_no_hearth_is_asked_while_it_is_open(self):
        self.assertEqual((False, 0), asked([HOME], walk=self.WALK))

    def test_the_line_is_said_once_for_each_walk(self):
        with self.assertLogs(bridge.log, "INFO") as said:
            for row_id in (71, 71, 71, 72):
                asked([HOME], walk={**self.WALK, "id": row_id})
        lines = [m for m in said.output if "no hearth for Pebble" in m]
        self.assertEqual(2, len(lines))

    def test_a_stranded_knights_recall_is_asked_all_the_same(self):
        self.assertEqual((True, 1), asked([HOME], "recall", walk=self.WALK))

    def test_a_failed_read_asks_as_before(self):
        down = bridge.pymysql.err.OperationalError(2003, "down")
        with (
            mock.patch.object(bridge, "_connect", side_effect=down),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            self.assertEqual({}, bridge._own_walk_open("Pebble"))


class ThePause(unittest.TestCase):
    def test_the_third_moving_in_a_row_ends_the_asking(self):
        self.assertEqual((False, 3), asked([MOVING] * 10))

    def test_the_second_still_asks_again(self):
        self.assertEqual((True, 3), asked([MOVING, MOVING, HOME]))

    def test_another_answer_between_starts_the_count_again(self):
        self.assertEqual(
            (True, 6), asked([MOVING, MOVING, FIGHT, MOVING, MOVING, HOME])
        )

    def test_a_fight_is_asked_to_the_end(self):
        self.assertEqual((False, guildjobs.RECALL_ATTEMPTS), asked([FIGHT] * 10))

    def test_a_stranded_knights_recall_is_as_before(self):
        self.assertEqual(
            (False, guildjobs.RECALL_ATTEMPTS), asked([MOVING] * 10, "recall")
        )


if __name__ == "__main__":
    unittest.main()
