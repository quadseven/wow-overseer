"""The walk out of a death loop is asked as soon as the revival hold ends.

A revived member is held still for some minutes, and a walk ordered in that
time is refused. The wait before the next order ran from the refusal, so it
outlasted the hold by as many minutes as the order came after the death. The
member was free in that gap, went back to the ground that kills it and died
there before the next order.
"""

import dataclasses
import unittest

import classquest
import guildjobs
import guildlevel
import guildroute
from test_death_loop_capped_bind_escape import NAME, at, loop_of, of, world
from test_death_loop_shelter import LEVEL, zones_that_fit
from test_guildlevel_open_quests import SILITHUS

HOLD = guildjobs.REVIVAL_HOLD_MINUTES
WAIT = classquest.HELD_BACKOFF_MINUTES


def died(minutes, name=NAME):
    return dataclasses.replace(loop_of(), name=name, last_age=60 * minutes)


def refused(age, reason=classquest.HELD_REASON, name=NAME):
    return guildjobs.recent_from_rows(
        (
            {
                "id": 800000 + age,
                "source": guildjobs.source_for(guildlevel.ACTION, name),
                "target_name": name,
                "command": "walk-to-spawn creature:90001 max:%d"
                % guildroute.FAR_WALK_YARDS,
                "status": "error",
                "result": '{"outcome":"refused","reason":"%s","retryable":true}'
                % reason,
                "age": age,
            },
        )
    )


def left(age, loop, reason=classquest.HELD_REASON):
    return guildjobs.job_walk_backoff(NAME, refused(age, reason), loop)[1]


class ThePass(unittest.TestCase):
    """Refused eight minutes after the death, planned again five later."""

    def walks(self, loop, rows):
        member = at("silithus", level=LEVEL)
        plan = guildjobs.plan(
            [member],
            masters={"Cave": "Grug", "Bonkers": "Zug"},
            leveling=world(),
            cap=guildroute.FAR_WALK_YARDS,
            loops={NAME: loop},
            recent=rows,
            avoided={NAME: tuple(zones_that_fit(member) | {SILITHUS})},
        )
        return of(plan, guildlevel.ACTION)

    def test_the_walk_goes_on_the_first_pass_after_the_hold(self):
        self.assertEqual(len(self.walks(died(HOLD), refused(5))), 1)

    def test_it_is_not_asked_inside_the_hold(self):
        self.assertEqual(self.walks(died(HOLD - 1), refused(5)), [])


class TheWait(unittest.TestCase):
    def test_it_runs_from_the_death(self):
        self.assertEqual(left(1, died(9)), HOLD - 9)

    def test_it_is_never_longer_than_the_plain_wait(self):
        self.assertEqual(left(0, died(0)), WAIT)

    def test_a_refusal_after_the_hold_keeps_the_plain_wait(self):
        """Some other hold refused it, and nothing says when that one ends."""
        self.assertEqual(left(2, died(HOLD + 2)), WAIT - 2)

    def test_a_death_after_the_refusal_keeps_the_plain_wait(self):
        self.assertEqual(left(6, died(1)), WAIT - 6)

    def test_a_member_in_no_loop_keeps_the_plain_wait(self):
        self.assertEqual(left(5, None), WAIT - 5)

    def test_the_realm_s_own_walls_are_not_shortened(self):
        wall = classquest.REALM_FULL_REASON
        self.assertEqual(
            left(5, died(HOLD), wall), classquest.BACKOFF_MINUTES[wall] - 5
        )


if __name__ == "__main__":
    unittest.main()
