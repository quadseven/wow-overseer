import json
import unittest
from dataclasses import replace

import guildcorps
import guildjobs


def walker():
    return guildjobs.Member(
        "Walker", "Guild", guildjobs.RAIDER, map_id=0, x=300, y=400, z=0
    )


def step(command="walk-to-spawn creature:41 near:6 max:20000"):
    return guildcorps.Step(
        "Walker",
        "seat-bank",
        41,
        "Walker goes to the bank",
        walk=guildcorps.Row("job", command, "", "guildjobs:seat-bank-walk:Walker"),
        goal="the bank",
    )


def row(reason="did not reach the spawn in time", **changes):
    return {
        "id": 1,
        "target_name": "Walker",
        "source": "guildjobs:seat-bank-walk:Walker",
        "command": "walk-to-spawn creature:41 near:6 max:20000",
        "status": "unchanged",
        "result": json.dumps({"reason": reason}, separators=(",", ":")),
        "walk_route": json.dumps(
            [0, {"x": 0, "y": 0, "z": 0}, {"x": 2800, "y": 0, "z": 0}, True]
        ),
        "age": 70,
        "end_age": 40,
        **changes,
    }


def held(member, candidate, *rows):
    return guildjobs.job_walk_held(member, candidate, guildjobs.recent_from_rows(rows))


class FailedSpawnRoad(unittest.TestCase):
    def test_long_walk_repeats_a_recent_failed_approach(self):
        for reason, status in (
            ("did not reach the spawn in time", "unchanged"),
            ("stopped getting nearer the spawn", "unchanged"),
            ("died on the way to the spawn", "error"),
        ):
            with self.subTest(reason=reason):
                failed = row(reason, status=status, age=380, end_age=355)
                self.assertIn("5 more minutes", held(walker(), step(), failed))

    def test_moving_or_changing_destination_releases_the_road(self):
        failed = row()
        for member, candidate in (
            (replace(walker(), x=1001), step()),
            (replace(walker(), map_id=1), step()),
            (replace(walker(), z=1001), step()),
            (walker(), step("walk-to-spawn gameobject:41 max:20000")),
            (walker(), step("walk-to-spawn creature:42 max:20000")),
        ):
            with self.subTest(member=member, candidate=candidate):
                self.assertEqual(held(member, candidate, failed), "")

    def test_short_walk_is_free_even_if_it_requests_a_far_cap(self):
        failed = row(
            walk_route=json.dumps(
                [0, {"x": 0, "y": 0, "z": 0}, {"x": 1100, "y": 400, "z": 0}, True]
            )
        )
        self.assertEqual(held(walker(), step(), failed), "")

    def test_combat_or_unread_route_does_not_make_a_road_hold(self):
        for failed in (
            row("entered combat on the way to the spawn", status="error"),
            row(walk_route=None),
            row(walk_route="[]"),
            row(end_age=360),
        ):
            self.assertEqual(held(walker(), step(), failed), "")

    def test_newer_arrival_clears_the_hold_even_in_a_different_job(self):
        failed = row(id=2)
        arrival = row(
            id=3,
            status="applied",
            result="{}",
            walk_route=None,
            source="guildjobs:level:Walker",
            end_age=20,
        )
        self.assertEqual(held(walker(), step(), arrival, failed), "")
        self.assertIn("the bank", held(walker(), step(), failed, {**arrival, "id": 1}))
