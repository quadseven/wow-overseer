"""A hearth refused as moving three times in a row waits for the next pass (#3844).

WHY THIS EXISTS. A guild step asks for a hearth up to RECALL_ATTEMPTS times, some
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
HOME = ("applied", "")


def asked(answers, command="use"):
    """(went home, how many asks) of one hearth row met by `answers`."""
    row = guildjobs.guildcorps.Row("hearth", command, "", "guildjobs:hearth:Pebble")
    step = guildjobs.guildcorps.Step("Pebble", "hearth", 0, "goes home", rows=(row,))
    queue, rows = list(answers), []

    async def answer(row_id, seconds):
        status, detail = queue.pop(0)
        return {"status": status, "detail": detail}

    this = types.SimpleNamespace(_await_corps_answer=answer)
    insert = mock.Mock(side_effect=lambda *a: rows.append(a) or len(rows))
    with (
        mock.patch.object(bridge, "_insert_corps_row", insert),
        mock.patch.object(bridge.asyncio, "sleep", mock.AsyncMock()),
    ):
        went = asyncio.run(bridge.Bridge._recall_row(this, step, row))
    return went, len(rows)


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
