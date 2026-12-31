"""A walk that ran out of time on the right road is walked on at once (#3731).

The realm gives a walk its time by the straight line, and on a winding road that
is too short. The bot had come closer and then stood until the next pass that
planned the walk."""

import asyncio
import json
import types
import unittest
from unittest import mock

import guildroute
from test_guildsocial_bridge import bridge


def answered(start, now, outcome="timed_out", status="unchanged"):
    """One vendor walk as the realm answers it."""
    body = {"outcome": outcome, "start_yards": start, "yards_now": now}
    return guildroute.judge_walk(
        "Testa", status, "did not reach the vendor in time", json.dumps(body)
    )


ARRIVED = guildroute.WalkAnswer(guildroute.ARRIVED, "Testa is there")


class WhatCameCloser(unittest.TestCase):
    def test_a_quarter_of_the_way_is_closer(self):
        for start, now, closer in (
            (480.0, 300.0, True),
            (400.0, 300.0, True),
            (400.0, 301.0, False),
            (400.0, 500.0, False),
            (0.0, 0.0, False),
            (None, 10.0, False),
            (400.0, None, False),
        ):
            with self.subTest(start=start, now=now):
                self.assertEqual(answered(start, now).closer, closer)

    def test_only_a_walk_out_of_time_is(self):
        self.assertFalse(answered(400.0, 100.0, outcome="stalled").closer)
        self.assertFalse(answered(400.0, 100.0, status="error").closer)


class TheWalkGoesOn(unittest.TestCase):
    steps = {"Testa": 0.0}

    def follow(self, answers, inserts):
        """(answer, row id) of a followed walk whose rows answer in turn."""
        answers = iter(answers)

        async def told(*_a):
            return next(answers)

        self.bot = bot = types.SimpleNamespace(
            _await_mail_walk=told, _job_steps=dict(self.steps)
        )
        self.insert = mock.Mock(side_effect=inserts)
        with mock.patch.object(bridge.asyncio, "sleep", mock.AsyncMock()):
            return asyncio.run(
                bridge.Bridge._follow_guild_walk(
                    bot, "guild jobs", "Testa", 7, 20000.0, self.insert, "a vendor"
                )
            )

    def test_it_is_written_again_until_it_arrives(self):
        got = self.follow(
            [answered(480.0, 300.0), answered(300.0, 170.0), ARRIVED], [8, 9]
        )
        self.assertEqual(got, (ARRIVED, 9))

    def test_its_job_step_counts_anew_and_no_other_does(self):
        on = [answered(480.0, 300.0), ARRIVED]
        self.follow(on, [8])
        self.assertGreater(self.bot._job_steps["Testa"], 0.0)
        self.steps = {"Testb": 0.0}
        self.follow(on, [8])
        self.assertEqual(self.bot._job_steps, {"Testb": 0.0})

    def test_not_when_it_came_no_closer(self):
        stood = answered(480.0, 470.0)
        self.assertEqual(self.follow([stood], []), (stood, 7))
        self.insert.assert_not_called()

    def test_no_more_often_than_its_bound(self):
        on = answered(480.0, 300.0)
        rows = list(range(8, 8 + guildroute.WALK_ONWARD_ROWS))
        got = self.follow([on] * (len(rows) + 1), rows)
        self.assertEqual(got, (on, rows[-1]))

    def test_a_row_that_is_not_written_ends_it(self):
        on = answered(480.0, 300.0)
        self.assertEqual(self.follow([on], [0]), (on, 7))


if __name__ == "__main__":
    unittest.main()
