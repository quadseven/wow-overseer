"""A town errand already under way is not held for the fetch (#4208).

Replays the Jug family as read on the dev realm on 2026-12-12. The bridge
restarted at 00:50:57Z and its strand watch started empty. Jork stood 5,702
yards from its leader Jug and never closed (its stone was refused as
bind_farther until 01:22:25, "has not closed on Jug for 1839 seconds"). The
bag-room town errand started at 01:00:41 and wrote Jug's aim at the Orgrimmar
mailbox at 01:01:16. The column was later found empty, and the errand's own
re-aim at 01:13:31 was refused by the #3183 door as a new errand ("Jug takes no
new errand (town errand asked for at:1:1657.9,-4433.0,17.5) while Jork has not
closed on it"). In the same second the errand was released unlanded: "the
leader, 125 yards out, gained no 20 yards in 643s". Seconds are counted from
the restart; the yards are the logged ones.
"""

import asyncio
import unittest

import strandhearth as sh
import townerrand
from test_errand_recall_loop import FUNCTIONS, World, _load

NAMES = ("Jork", "Jrog", "Jug", "Oj", "Ujja")
HUB_AIM = "at:1:1657.9,-4433.0,17.5"
FIRST_SEEN = 50  # 00:51:47, 1839 seconds before 01:22:25
ERRAND_STARTED = 584  # 01:00:41
ERRAND_AIMED = 619  # 01:01:16
REAIM = 1354  # 01:13:31


def jork_watch(until):
    """The strand watch as the pass built it: Jork at 5,702 yards, one read a
    minute from its first sighting."""
    watch = {}
    at = FIRST_SEEN
    while at <= until:
        sh.observe(watch, "Jug", {"Jork": (sh.WALKING_BACK, 5702.0)}, float(at))
        at += 61
    return watch


def errand(**changes):
    state = townerrand.State(
        phase=townerrand.GO,
        started=float(ERRAND_STARTED),
        phase_since=float(ERRAND_STARTED),
        why=townerrand.BAG_PRESSURE_WHY,
        hub={"map_id": 1, "pos_x": 1657.9, "pos_y": -4433.0, "pos_z": 17.5},
    )
    if changes.pop("aimed", True):
        # The aim went into the column at 01:01:16; `aimed` records when it
        # was first written.
        return townerrand.aimed(state, float(ERRAND_AIMED))
    return state


class TheErrandUnderWay(unittest.TestCase):
    """The door, loaded from bridge.py, at Jug's re-aim at 01:13:31."""

    def door(self, state):
        world = World()
        world.clock[0] = float(REAIM)
        world.positions["Jug"] = dict(world.positions["Zug"])
        ns = world.namespace()
        ns["_head_now"] = lambda: "Jug"
        ns["strandhearth"] = sh
        ns["townerrand"] = townerrand
        ns["TOWN_ERRAND_CLAIMANT"] = "town errand"
        ns["_TOWN_ERRANDS"] = {NAMES: state} if state is not None else {}
        _load(["_strand_fetch_first"], ns, optional=["_town_errand_underway"])
        adapter = world.adapter()
        adapter._strand_watch = jork_watch(REAIM)
        return world, ns, adapter

    def ask(self, ns, adapter, claimant, aim=HUB_AIM):
        return asyncio.run(
            ns["_claim_town_slot"](adapter, claimant, "Jug", aim, urgent=True)
        )

    def test_jork_is_named_for_the_fetch_at_the_reaim(self):
        watch = jork_watch(REAIM)
        self.assertEqual(sh.fetch_first(watch, "Jug", float(REAIM)), "Jork")

    def test_the_errand_under_way_walks_its_last_yards(self):
        """Fails on main: the re-aim was refused as a new errand, and the
        walk 125 yards from the mailbox was released unlanded."""
        world, ns, adapter = self.door(errand())
        self.assertTrue(self.ask(ns, adapter, "town errand"))
        self.assertEqual(world.writes, [("Jug", HUB_AIM)])
        self.assertFalse(any("#3183" in str(line[0]) for line in world.logs))

    def test_an_errand_at_its_steps_is_left_to_finish(self):
        """The vendor step aims the leader at its counter, which is not the
        column's aim either."""
        state = errand()
        state = townerrand.State(**{**state.__dict__, "phase": townerrand.STEPS})
        world, ns, adapter = self.door(state)
        self.assertTrue(self.ask(ns, adapter, "town errand", "vendor"))
        self.assertEqual(world.writes, [("Jug", "vendor")])

    def test_a_new_errand_still_waits_for_the_fetch(self):
        """An errand that has not yet written its aim is new (#3183)."""
        world, ns, adapter = self.door(errand(aimed=False))
        self.assertFalse(self.ask(ns, adapter, "town errand"))
        self.assertEqual(world.writes, [])
        self.assertTrue(any("#3183" in str(line[0]) for line in world.logs))

    def test_another_pass_still_waits_for_the_fetch(self):
        world, ns, adapter = self.door(errand())
        self.assertFalse(self.ask(ns, adapter, "mail"))
        self.assertEqual(world.writes, [])

    def test_no_errand_no_exemption(self):
        world, ns, adapter = self.door(None)
        self.assertFalse(self.ask(ns, adapter, "town errand"))
        self.assertEqual(world.writes, [])

    def test_an_ended_errand_is_not_under_way(self):
        state = townerrand.end(errand(), float(REAIM), "every step ran")[0]
        world, ns, adapter = self.door(state)
        self.assertFalse(self.ask(ns, adapter, "town errand"))


class TheHelper(unittest.TestCase):
    def test_it_is_in_bridge(self):
        self.assertIn("_town_errand_underway", FUNCTIONS)


if __name__ == "__main__":
    unittest.main()
