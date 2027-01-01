"""The meeting stone anchor stands beside the stone, not inside its collider.

A seat set down on the meeting stone's own spawn cannot take its first step on the build
where it waits for its raid: every bearing is refused with something in the way at eye
height. The anchor is the creature spawn just beside the stone, on open ground, still
within the meeting stone's reach so the summon decrees can walk a clicker onto it.

Expected values come from game-written rows: the creature spawn at guid 5363 (map 0,
-7596.0, -1115.0, 252.791, orientation 0.471) and the meeting stone gameobject at guid 427
(map 0, -7590.69, -1139.77, 260.681).
"""

import math
import unittest

from ephemeral import anchors as anchors_mod

BESIDE = (0, -7596.0, -1115.0, 252.791, 0.471)
STONE = (-7590.69, -1139.77)
REACH_YARDS = 35.0


class MeetingStoneAnchorBesideTest(unittest.TestCase):
    def test_the_anchor_is_the_ground_beside_the_stone(self):
        map_id, _zone, x, y, z, orient = anchors_mod.Anchors.load().position(
            "brm-meeting-stone"
        )
        self.assertEqual((map_id, x, y, z, orient), BESIDE)

    def test_the_anchor_is_some_yards_from_the_stone_and_in_its_reach(self):
        _map, x, y, _z, _o = BESIDE[0], BESIDE[1], BESIDE[2], BESIDE[3], BESIDE[4]
        yards = math.hypot(x - STONE[0], y - STONE[1])
        self.assertGreater(yards, 5.0)
        self.assertLess(yards, REACH_YARDS)


if __name__ == "__main__":
    unittest.main()
