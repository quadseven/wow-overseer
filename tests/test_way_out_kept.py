"""An aim that is a member's way out of the dungeon it stands in is not handed
back as an errand.

After a finished run the game server aims each member at the door of the dungeon.
That aim has the form of a town errand, so the passes that hand errands back took
it, every minute, and the server wrote it again.
"""

import unittest
from unittest import mock

from test_guildsocial_bridge import bridge

DOOR = "at:429:4.3,-837.1,-33.0"
VENDOR = "at:1:-7203.1,-3821.1,8.6"


class Cursor:
    def __init__(self, ran):
        self.ran, self.rowcount = ran, 1

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    cursor = __enter__

    def execute(self, _sql, args):
        self.ran.append(args)


class TheWayOutIsKept(unittest.TestCase):
    def release(self, aim, stands_on):
        ran = []
        with mock.patch.multiple(
            bridge,
            _connect=lambda: Cursor(ran),
            _fetch_live_maps=lambda names: (
                {} if stands_on is None else dict.fromkeys(names, stands_on)
            ),
        ):
            return bridge._release_trade_errand("Oz", aim), ran

    def test_the_door_of_the_dungeon_it_stands_in_is_kept(self):
        self.assertEqual(self.release(DOOR, 429), (False, []))

    def test_the_same_aim_is_handed_back_once_it_is_out(self):
        for stands_on in (1, 230, None):
            with self.subTest(stands_on=stands_on):
                self.assertEqual(self.release(DOOR, stands_on), (True, [("Oz", DOOR)]))

    def test_a_world_without_the_positions_hands_back_as_before(self):
        with mock.patch.object(bridge, "_fetch_live_maps", lambda names: None):
            self.assertFalse(bridge._is_way_out_of_run("Oz", DOOR))

    def test_a_town_errand_carried_inside_is_handed_back(self):
        for aim in (VENDOR, "vendor"):
            with self.subTest(aim=aim):
                self.assertEqual(self.release(aim, 429), (True, [("Oz", aim)]))

    def test_the_passes_that_hand_back_leave_it_and_do_not_say_they_did(self):
        with (
            mock.patch.multiple(
                bridge,
                _fetch_live_maps=lambda names: dict.fromkeys(names, 429),
                _current_travel_npc=lambda name: DOOR,
            ),
            self.assertNoLogs(bridge.log, "INFO"),
        ):
            self.assertEqual(bridge._release_instance_economy_aims(["Oz"]), [])
            ages = {"Oz": (bridge.dungeonstall.ERRAND_STATE, 1200.0)}
            self.assertEqual(bridge._recall_door_errands("Zug", ages, -7), [])


if __name__ == "__main__":
    unittest.main()
