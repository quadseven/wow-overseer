"""A held seat-bag step gives its member's raid flight point walk the pass.

The recorded case of #765: six raid seats spend the guild's six
seat-bag steps before a late seat's turn; its destroy is refused
("waits: 6 guild job steps per guild per pass"), the member ends the
pass unassigned, and no guildjobs:flightpoint row is ever written.
When the refused step is a seat-bag step and the member has room in
its bags and a flight point walk waiting, the planner now starts that
walk in the same pass: one per guild per pass, far walks under their
own budget, and a walk the commit cannot take gives its far slot back,
so a refused flight point step costs nobody else its place.
"""

import types
import unittest

import classquest
import guildjobs

from test_guildjobs import member


def carried(guid):
    return guildjobs.Carried(guid=guid, entry=1000 + guid, name="item %d" % guid)


def walker(name, **over):
    """A raid seat short of room, with its flight point walk waiting."""
    over.setdefault("role", guildjobs.RAIDER)
    over.setdefault("level", 60)
    over.setdefault("alive", True)
    over.setdefault("free_slots", 2)
    over.setdefault(
        "flightpoint",
        guildjobs.FlightpointWalk(
            kargath=guildjobs.Spot(
                kind="creature",
                spawn=1234,
                map_id=0,
                x=-7800.0,
                y=-1100.0,
                name="Kargath",
            ),
            thorium=guildjobs.Spot(
                kind="creature",
                spawn=1235,
                map_id=0,
                x=-6900.0,
                y=-4500.0,
                name="Thorium Point",
            ),
        ),
    )
    return member(name, **over)


def spender(name):
    """A raid seat whose bag loop runs: a stack to destroy, no walk due."""
    return member(
        name,
        role=guildjobs.RAIDER,
        level=60,
        alive=True,
        free_slots=2,
        plan_destroy=(carried(1),),
    )


def the_pass(late=1):
    """Six spenders, then the late seat(s): the seatbag counter is spent.

    The pass commits in name order, so the spenders are named before the
    late seats: exactly the raid's shape, where the seats ahead of a late
    seat spend the guild's six seat-bag steps first."""
    members = [spender("Bonk%d" % i) for i in range(1, 7)]
    names = ["Dreadlox", "Eyeliner"][:late]
    members += [walker(n, plan_destroy=(carried(9),)) for n in names]
    return guildjobs.plan(members, cap=20000.0)


def inputs():
    return types.SimpleNamespace(recent=(), cap=20000.0, per_guild=4)


def state(far=None):
    return types.SimpleNamespace(
        busy=set(), counters=guildjobs._plan_counters(), far=far
    )


class RecordedCase(unittest.TestCase):
    def test_the_held_destroy_gives_the_walk_the_pass(self):
        result = the_pass()
        walks = [s for s in result.steps if s.action == guildjobs.FLIGHTPOINT_ACTION]
        self.assertEqual(len(walks), 1)
        self.assertEqual(walks[0].holder, "Dreadlox")
        self.assertTrue(walks[0].said.startswith("Dreadlox goes to"))
        joined = "\n".join(result.notes)
        self.assertIn("Dreadlox waits: 6 guild job steps per guild per pass", joined)
        self.assertIn(
            "Dreadlox starts the flight point walk instead of waiting", joined
        )

    def test_one_flight_point_walk_per_guild_and_pass(self):
        result = the_pass(late=2)
        walks = [s for s in result.steps if s.action == guildjobs.FLIGHTPOINT_ACTION]
        self.assertEqual(len(walks), 1)
        self.assertEqual(walks[0].holder, "Dreadlox")

    def test_a_running_bag_step_keeps_its_place(self):
        result = the_pass()
        ran = [s for s in result.steps if s.action == guildjobs.SEAT_DESTROY_ACTION]
        self.assertEqual(len(ran), 6)


class FarBudget(unittest.TestCase):
    def test_a_refused_walk_gives_its_far_slot_back(self):
        m = walker("Dreadlox")
        far = classquest.FarSlots(1)
        st = state(far)
        st.counters["flightpoint"]["Cave"] = 1
        self.assertIsNone(guildjobs.flightpoint_instead(m, inputs(), st))
        self.assertEqual(far.free, 1)
        self.assertNotIn("Dreadlox", far.holders)

    def test_an_accepted_walk_keeps_its_far_slot(self):
        m = walker("Dreadlox")
        far = classquest.FarSlots(1)
        st = state(far)
        step = guildjobs.flightpoint_instead(m, inputs(), st)
        self.assertIsNotNone(step)
        self.assertEqual(step.action, guildjobs.FLIGHTPOINT_ACTION)
        self.assertEqual(far.free, 0)
        self.assertIn("Dreadlox", far.holders)


class RoomGate(unittest.TestCase):
    def test_no_room_no_walk(self):
        m = walker("Bongo", free_slots=0, plan_bank=None)
        self.assertIsNone(guildjobs.flightpoint_instead(m, inputs(), state()))

    def test_no_count_known_no_walk(self):
        m = walker("Funkymon", free_slots=None)
        self.assertIsNone(guildjobs.flightpoint_instead(m, inputs(), state()))


if __name__ == "__main__":
    unittest.main()
