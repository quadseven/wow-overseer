"""A stranded member is gone back for before any town errand (#3183).

Replays the Tug family as read on the dev realm on 2026-12-11, split for more
than 30 hours. Trog walked back to its leader Tug and stopped closing; the
module's fetch carried Tug back to the foot limit and ended there, so the gap
shrank and the strand-hearth clock started again from zero each time. Between
fetches the town passes aimed Tug at about twenty errands in two hours, and
each one held off the next fetch ("does not go back for 'Trog' yet - its travel
column holds ..."). Seconds are counted from 14:34:41Z, the fetch that found
Trog 1,869 yards out; the yards are the logged ones.
"""

import asyncio
import unittest

import hearthcast as hc
import situation
import strandhearth as sh
import townerrand
from test_errand_recall_loop import FUNCTIONS, World, _load

WALKING = sh.WALKING_BACK
# (seconds, Trog's yards from Tug), as the strand-hearth pass and the module
# logged them.
TROG = (
    (0, 1869),  # 14:34:41 the fetch goes back for Trog
    (90, 827),  # 14:36:11 the fetch ends at the foot limit; Trog walks the rest
    (1267, 1787),  # 14:55:48 Tug takes a town errand; the fetch waits on it
    (1600, 2350),
    (2104, 2391),  # 15:09:45 the next fetch
    (2164, 1207),  # 15:10:45 it ends at the foot limit again
    (3116, 682),  # 15:26:37 bind_farther
    (3179, 662),
    (3241, 666),
    (3303, 852),
)
# Tug at Thorium Point, and Trog bound at Kharanos: about 1,546 yards from Tug,
# farther than Trog stands, so its stone was refused as bind_farther.
TUG_AT = {"map_id": 0, "pos_x": -6524.0, "pos_y": -1188.7}
KHARANOS = situation.Point(0, -6240.3, 331.0, 382.8)


def replay(until):
    watch = {}
    stranded = []
    for at, yards in TROG:
        if at > until:
            break
        stranded = sh.observe(watch, "Tug", {"Trog": (WALKING, float(yards))}, at)
    return watch, stranded


def trog():
    return hc.Member(
        name="Trog",
        at=None,
        bind=KHARANOS,
        stone=True,
        cooldown=0.0,
        alive=True,
    )


class TheLeaderGoesBackFirst(unittest.TestCase):
    def test_the_errand_at_1455_is_held_for_the_fetch(self):
        watch, _ = replay(1267)
        self.assertEqual(sh.fetch_first(watch, "Tug", 1267.0), "Trog")

    def test_not_before_the_member_has_stopped_closing(self):
        watch, _ = replay(90)
        self.assertEqual(sh.fetch_first(watch, "Tug", 90.0 + sh.STRAND_SECONDS - 1), "")

    def test_not_for_another_leader(self):
        watch, _ = replay(1267)
        self.assertEqual(sh.fetch_first(watch, "Zug", 1267.0), "")

    def test_bounded_within_one_split(self):
        watch, _ = replay(1267)
        late = float(sh.FETCH_FIRST_SECONDS)
        self.assertEqual(sh.fetch_first(watch, "Tug", late), "")

    def test_a_rejoined_member_ends_the_split(self):
        watch, _ = replay(1267)
        sh.observe(watch, "Tug", {"Trog": ("following", 12.0)}, 1300.0)
        self.assertEqual(sh.apart_seconds(watch, "Tug", "Trog", 1300.0), 0.0)
        self.assertEqual(sh.fetch_first(watch, "Tug", 1300.0), "")

    def test_a_stone_used_starts_a_new_split(self):
        watch, _ = replay(1267)
        sh.forget(watch, "Tug", "Trog")
        self.assertEqual(sh.apart_seconds(watch, "Tug", "Trog", 1300.0), 0.0)


class TheLongStrandReadsTheSplit(unittest.TestCase):
    def test_the_fetch_restarted_the_not_closing_clock(self):
        watch, _ = replay(3303)
        self.assertLess(
            sh.stranded_seconds(watch, "Tug", "Trog", 3303.0), sh.LONG_STRAND_SECONDS
        )
        self.assertGreaterEqual(
            sh.apart_seconds(watch, "Tug", "Trog", 3303.0), sh.LONG_STRAND_SECONDS
        )

    def test_trog_no_longer_uses_its_stone_once_it_stops_closing_again(self):
        # Replaces test_trog_uses_its_stone_once_it_stops_closing_again: the
        # same split (Trog 852 yards from Tug, read at 3179 + STRAND_SECONDS)
        # once fired the stone on the split clock; the farther bind now
        # refuses on both clocks and no long-strand override is left.
        watch, _ = replay(3303)
        now = 3179.0 + sh.STRAND_SECONDS
        stranded = sh.observe(watch, "Tug", {"Trog": (WALKING, 852.0)}, now)
        self.assertEqual(stranded, ["Trog"])
        old = sh.stranded_seconds(watch, "Tug", "Trog", now)
        self.assertEqual(sh.why_not(trog(), TUG_AT, 852.0, old), sh.NO_NEARER)
        apart = sh.apart_seconds(watch, "Tug", "Trog", now)
        self.assertGreaterEqual(apart, sh.LONG_STRAND_SECONDS)
        self.assertEqual(sh.why_not(trog(), TUG_AT, 852.0, apart), sh.NO_NEARER)
        self.assertFalse(hasattr(sh, "long_strand"))


class TheDoorYields(unittest.TestCase):
    """The one door every town errand goes through, loaded from bridge.py."""

    def world(self, watch, clock):
        world = World()
        world.clock[0] = clock
        world.positions["Tug"] = dict(world.positions["Zug"])
        ns = world.namespace()
        ns["_head_now"] = lambda: "Tug"
        ns["strandhearth"] = sh
        self.assertIn("_strand_fetch_first", FUNCTIONS)
        _load(["_strand_fetch_first"], ns)
        adapter = world.adapter()
        adapter._strand_watch = watch
        return world, ns, adapter

    def ask(self, ns, adapter, aim, claimant="mail", **over):
        return asyncio.run(
            ns["_claim_town_slot"](adapter, claimant, "Tug", aim, **over)
        )

    def test_no_new_errand_while_trog_is_stranded(self):
        watch, _ = replay(1267)
        world, ns, adapter = self.world(watch, 1267.0)
        self.assertFalse(self.ask(ns, adapter, "at:0:-5603.6,-513.8,401.6"))
        self.assertEqual(world.writes, [])
        self.assertTrue(any("#3183" in str(line[0]) for line in world.logs))

    def test_a_walk_nobody_cuts_short_is_finished_before_a_longer_way_back(self):
        """Trog stands 827 yards back at its nearest."""
        aim = "at:0:-5603.6,-513.8,401.6"
        for claimant, yards, taken in (
            ("attunement", 379.0, True),
            ("attunement", 1500.0, False),
            ("mail", 379.0, False),
        ):
            with self.subTest(claimant=claimant, yards=yards):
                watch, _ = replay(1267)
                world, ns, adapter = self.world(watch, 1267.0)
                got = self.ask(ns, adapter, aim, claimant, closing_yards=yards)
                self.assertEqual(got, taken)
                self.assertEqual(world.writes, [("Tug", aim)] if taken else [])

    def test_the_module_holding_the_leader_reaches_the_slot(self):
        """Only a fresh regroup hold pauses the clock of the walk to Lothos, and
        only a fresh errand says that the module drives it."""
        aim = "at:0:-5603.6,-513.8,401.6"
        walks = townerrand.WALKING_KIND
        for claimant, intent, held, driven in (
            ("attunement", ("regroup", True), True, False),
            ("attunement", ("regroup", False), False, False),
            ("attunement", (walks, True), False, True),
            ("attunement", (walks, False), False, False),
            ("mail", ("regroup", True), False, False),
            ("mail", (walks, True), False, False),
        ):
            with self.subTest(claimant=claimant, intent=intent):
                _world, ns, adapter = self.world({}, 1000.0)
                ns["_walk_intent_signal"] = lambda _leader, _said=intent: (
                    *_said,
                    (),
                    5.0,
                )
                want = adapter._claims.want_column
                asked = []
                adapter._claims.want_column = lambda *a, _w=want, _n=asked, **k: (
                    _n.append((k["walk_held"], k["walk_driven"])) or _w(*a, **k)
                )
                self.ask(ns, adapter, aim, claimant, closing_yards=240.0)
                self.assertEqual(asked, [(held, driven)])

    def test_no_errand_before_the_head_has_used_the_stone_others_wait_for(self):
        """Its family cannot leave a finished run until it stands at their inn."""
        aim = "at:0:-5603.6,-513.8,401.6"
        for heads, taken in (({"Tug"}, False), ({"Zug"}, True), (set(), True)):
            with self.subTest(heads=heads):
                world, ns, adapter = self.world({}, 1000.0)
                adapter._heads_home = heads
                self.assertEqual(self.ask(ns, adapter, aim), taken)
                self.assertEqual(world.writes, [("Tug", aim)] if taken else [])

    def test_the_errand_is_taken_once_the_family_is_together(self):
        watch, _ = replay(1267)
        sh.observe(watch, "Tug", {"Trog": ("following", 12.0)}, 1300.0)
        world, ns, adapter = self.world(watch, 1300.0)
        self.assertTrue(self.ask(ns, adapter, "at:0:-5603.6,-513.8,401.6"))
        self.assertEqual(world.writes, [("Tug", "at:0:-5603.6,-513.8,401.6")])


if __name__ == "__main__":
    unittest.main()
