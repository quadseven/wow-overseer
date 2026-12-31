"""A member whose place is not read gets no class move, and stops no pass (#1447).

The members' read gives the saved map when the snapshot is old, and no
coordinates. A raid seat in that state reached classquest's distance sum with no
x, the sum raised, and the guild jobs pass of the whole family ended there.
Names here are invented.
"""

import unittest

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import guildjobs

    from test_blackrock_idle_evac import _member, _world
    from test_raidferry_class_quest_leave import SHAMAN_CLASS, _book

UNREAD = {"x": None, "y": None}


def _shaman(name="Totemdo", **kw):
    base = dict(
        name=name,
        guild="Redguild",
        role="raid",
        level=60,
        class_id=SHAMAN_CLASS,
        race=2,
        online=True,
        map_id=1,
        x=0.0,
        y=0.0,
    )
    return guildjobs.Member(**(base | kw))


class ClassMoveWithoutAPositionTest(unittest.TestCase):
    def test_a_member_whose_place_is_read_has_a_move(self):
        move, _ = guildjobs._class_move(_shaman(), _book(), (), None, 0.0)
        self.assertIsNotNone(move)

    def test_a_member_whose_place_is_not_read_has_none(self):
        for unread in (UNREAD, {"x": None}, {"y": None}, {"map_id": None}):
            with self.subTest(unread=unread):
                self.assertEqual(
                    guildjobs._class_move(_shaman(**unread), _book(), (), None, 0.0),
                    (None, []),
                )

    def test_one_such_raid_seat_does_not_end_the_leave_of_the_others(self):
        lost = _shaman("Lostdo", raid_map=0, **UNREAD)
        seen = _shaman("Seendo", raid_map=0)
        out = guildjobs.with_class_leave([lost, seen], _book())
        self.assertEqual(
            {m.name: m.raid_map for m in out}, {"Lostdo": 0, "Seendo": None}
        )

    def test_one_such_member_does_not_stop_the_way_out_of_blackrock(self):
        # Whoever idles in the mountain has the plan ask every member for class
        # quest work there, and the distance sum then met the unread place.
        lost = _shaman("Lostdo", **UNREAD)
        idler = _member("Idler")
        res = guildjobs.plan(
            [lost, idler],
            classes=_book(),
            leveling=_world(),
            blackrock_idle={"Idler": 6.0},
        )
        self.assertEqual(["Idler"], [s.holder for s in res.steps])


if __name__ == "__main__":
    unittest.main()
