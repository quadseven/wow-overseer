"""An approved seat can level while its class quest has no work for it."""

import unittest
from unittest.mock import patch

import classquest
import guildjobs
from test_classquest import HIDE, LIZARD, book, class_plan, who
from test_classquest_crossing import crossing_row, eastern
from test_guildlevel import world

NAME = "Shieldfern"


class SeatClassWait(unittest.TestCase):
    def setUp(self):
        names = patch.object(guildjobs, "SEAT_NAMES", frozenset({NAME}))
        names.start()
        self.addCleanup(names.stop)

    def actions(self, member, **kwargs):
        result = class_plan([member], leveling=world(), **kwargs)
        return [step.action for step in result.steps]

    def test_cooling_walk_yields_then_the_class_step_returns(self):
        member = who(NAME)
        recent = (guildjobs.Recent(NAME, classquest.ACTION, 1, "applied", walk=True),)
        self.assertEqual(self.actions(member, recent=recent), ["level"])
        self.assertEqual(self.actions(member), [classquest.ACTION])

    def test_a_class_crossing_on_cooldown_yields(self):
        member = eastern(NAME, level=18, x=1900.0, y=200.0, zone_id=85)
        self.assertEqual(
            self.actions(member, recent=(crossing_row(NAME, 10),)), ["level"]
        )
        self.assertEqual(self.actions(member), [classquest.ACTION])

    def test_a_class_crossing_still_in_flight_is_left_alone(self):
        member = eastern(NAME, level=18, x=1900.0, y=200.0, zone_id=85)
        self.assertEqual(
            self.actions(member, recent=(crossing_row(NAME, 10, "verifying"),)), []
        )

    def test_no_boat_slot_falls_back_to_a_walk_before_a_stood_still_hearth(self):
        member = eastern(
            NAME,
            level=18,
            x=1900.0,
            y=200.0,
            zone_id=85,
            home_map=0,
            home_x=2500.0,
            home_y=200.0,
        )
        self.assertEqual(
            self.actions(member, cross_slots=0, still={NAME: 180}), ["level"]
        )
        self.assertEqual(self.actions(member, cross_slots=1), [classquest.ACTION])

    def test_objective_far_above_the_seat_yields_before_a_stood_still_hearth(self):
        member = who(
            NAME,
            quest_log={1498: 3},
            quests_done=frozenset({1505}),
            home_map=1,
            home_x=2500.0,
            home_y=-4100.0,
        )
        high = book(spawn_rows=[dict(LIZARD, level=40), dict(HIDE, level=40)])
        self.assertEqual(self.actions(member, b=high, still={NAME: 180}), ["level"])

    def test_passive_hunt_at_the_pack_is_left_alone(self):
        member = who(
            NAME,
            x=LIZARD["x"],
            y=LIZARD["y"],
            quest_log={1498: 3},
            quests_done=frozenset({1505}),
        )
        self.assertEqual(self.actions(member), [])

    def test_a_non_seat_does_not_change_priority(self):
        member = who("Alderward")
        recent = (
            guildjobs.Recent(member.name, classquest.ACTION, 1, "applied", walk=True),
        )
        self.assertEqual(self.actions(member, recent=recent), [])
