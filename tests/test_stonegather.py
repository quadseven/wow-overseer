"""Two seats at the meeting stone gather a raid at its door (#3734)."""

import dataclasses
import unittest

import stonegather
from guildjobs import Spot
from stonegather import Ask, Seat, Walk

STONE = Spot("gameobject", 700, 0, 100.0, 200.0, "Meeting Stone")
INSIDE = 409


def seat(name, x=0.0, **facts):
    """A seat `x` yards east of the stone, on its continent."""
    return Seat(name, map_id=facts.pop("map_id", 0), x=100.0 + x, y=200.0, **facts)


class ThePair(unittest.TestCase):
    def step(self, seats, walks=None, waited=0.0):
        return stonegather.pair(seats, STONE, walks or {}, waited)

    def test_two_at_the_stone_start_the_order(self):
        step = self.step([seat("Ana", 10), seat("Bo", 5), seat("Cy", 900)])
        self.assertTrue(step.ready)
        self.assertEqual(step.clickers, ("Bo", "Ana"))
        self.assertEqual(step.walkers, ())

    def test_the_two_nearest_free_seats_walk_there(self):
        seats = [seat("Ana", 3000), seat("Bo", 800), seat("Cy", 900)]
        step = self.step(seats)
        self.assertFalse(step.ready)
        self.assertEqual(step.walkers, ("Bo", "Cy"))
        self.assertIn("Bo, Cy", step.why)

    def test_one_there_needs_one_more(self):
        step = self.step([seat("Ana", 3), seat("Bo", 800), seat("Cy", 900)])
        self.assertEqual((step.clickers, step.walkers), (("Ana",), ("Bo",)))

    def test_a_walk_under_way_is_not_asked_twice(self):
        walks = {"Bo": Walk(300, True), "Cy": Walk(300, True)}
        step = self.step([seat("Ana", 100), seat("Bo", 800), seat("Cy", 900)], walks)
        self.assertEqual(step.walkers, ())
        self.assertEqual(step.names, ("Bo", "Cy"))

    def test_a_failed_walker_rests_and_the_next_goes(self):
        walks = {"Bo": Walk(300, False)}
        step = self.step([seat("Ana", 4000), seat("Bo", 800), seat("Cy", 900)], walks)
        self.assertEqual(step.walkers, ("Cy", "Ana"))
        rested = {"Bo": Walk(stonegather.WALK_REST_SECONDS, False)}
        step = self.step([seat("Ana", 4000), seat("Bo", 800), seat("Cy", 900)], rested)
        self.assertEqual(step.walkers, ("Bo", "Cy"))

    def test_who_never_walks_there(self):
        for facts in (
            {"head": True},
            {"family": True},
            {"busy": True},
            {"group": 5},
            {"alive": False},
            {"in_combat": True},
            {"map_id": 1},
        ):
            with self.subTest(facts):
                step = self.step([seat("Ana", 50, **facts)])
                self.assertEqual(step.walkers, ())
                self.assertFalse(step.ready)
                self.assertIn("no free seat", step.why)

    def test_the_wait_ends(self):
        step = self.step([seat("Ana", 800)], waited=stonegather.PAIR_WAIT_SECONDS)
        self.assertTrue(step.ready)
        self.assertEqual(step.clickers, ())

    def test_a_shorter_wait_ends_sooner_and_says_how_long(self):
        near = [seat("Ana", 800)]
        step = stonegather.pair(near, STONE, {}, 1200.0, 1200.0)
        self.assertEqual((step.ready, step.why[-10:]), (True, "20 minutes"))
        self.assertFalse(stonegather.pair(near, STONE, {}, 1199.0, 1200.0).ready)

    def test_the_family_at_the_stone_is_no_pair(self):
        seats = [seat("Zed", 1, family=True), seat("Yan", 2, family=True)]
        step = self.step([*seats, seat("Ana", 3)])
        self.assertEqual((step.ready, step.clickers), (False, ("Ana",)))

    def test_an_active_raid_may_walk_its_own_members_and_not_another_group(self):
        # Ticket #2571: once the raid forms (group=9), its own non-family seats
        # may still walk to the stone while seats in another group (group=4) may not.
        head = seat("Zed", 5000, head=True, family=True, group=9)
        kin = seat("Yan", 50, family=True, group=9)
        own = seat("Ana", 800, group=9)
        ungrouped = seat("Bo", 900, group=0)
        other = seat("Cy", 100, group=4)
        seats = (head, kin, own, ungrouped, other)
        self.assertEqual(stonegather.raid_group(seats), 9)
        self.assertEqual(stonegather.raid_group((kin, own)), 9)
        self.assertEqual(stonegather.raid_group((own, ungrouped)), 0)
        step = stonegather.pair(seats, STONE, {}, 0.0, raid=9)
        self.assertFalse(step.ready)
        self.assertEqual(step.walkers, ("Ana", "Bo"))
        # Before the raid starts (raid=0), a grouped seat is still skipped.
        before = stonegather.pair(seats, STONE, {}, 0.0)
        self.assertEqual(before.walkers, ("Bo",))


class TheSummon(unittest.TestCase):
    PAIR = (seat("Ana", 2, role="dps"), seat("Bo", 6, role="dps"))

    def next(self, *seats, asked=None):
        raid = [dataclasses.replace(s, group=9) for s in (*self.PAIR, *seats)]
        return stonegather.summon(raid, STONE, INSIDE, asked or {})

    def test_only_the_clickers_own_raid_is_summoned(self):
        cy = seat("Cy", map_id=1, group=4)
        pair = [dataclasses.replace(s, group=9) for s in self.PAIR]
        self.assertIsNone(stonegather.summon((*pair, cy), STONE, INSIDE, {}))
        cy = dataclasses.replace(cy, group=0)
        self.assertIsNone(stonegather.summon((*self.PAIR, cy), STONE, INSIDE, {}))

    def test_the_leader_comes_first_then_tanks_and_healers(self):
        head = seat("Zed", map_id=1, role="tank", head=True)
        tank = seat("Moe", map_id=1, role="tank")
        healer = seat("Lil", map_id=1, role="healer")
        dps = seat("Cy", map_id=1, role="dps")
        spares = [seat("Spare%d" % n, 8 + n) for n in range(4)]
        for at_stone, expected in (
            (spares, ["Zed", "Moe", "Lil", "Cy"]),
            (spares[:3], ["Moe", "Lil", "Cy", "Zed"]),
        ):
            with self.subTest(standing=2 + len(at_stone)):
                seats = (dps, healer, tank, head, *at_stone)
                asked = {}
                order = []
                for _ in range(4):
                    step = self.next(*seats, asked=asked)
                    order.append(step.who)
                    asked[step.who] = Ask(1, 0.0)
                self.assertEqual(order, expected)
                self.assertIsNone(self.next(*seats, asked=asked))

    def test_the_two_at_the_stone_click(self):
        step = self.next(seat("Cy", map_id=1))
        self.assertEqual(
            (step.command, step.clicker, step.helper), ("use Cy", "Ana", "Bo")
        )

    def test_nobody_is_summoned_without_two_at_the_stone(self):
        far = seat("Cy", map_id=1)
        self.assertIsNone(stonegather.summon((self.PAIR[0], far), STONE, INSIDE, {}))

    def test_a_seat_near_the_door_or_inside_is_left_alone(self):
        self.assertIsNone(self.next(seat("Cy", stonegather.NEAR_YARDS - 1)))
        self.assertIsNone(self.next(seat("Cy", map_id=INSIDE)))
        self.assertEqual(self.next(seat("Cy", stonegather.NEAR_YARDS + 1)).who, "Cy")

    def test_the_dead_and_the_fighting_wait(self):
        self.assertIsNone(self.next(seat("Cy", map_id=1, alive=False)))
        self.assertIsNone(self.next(seat("Cy", map_id=1, in_combat=True)))

    def test_a_refused_seat_comes_again_behind_the_others(self):
        cy, di = seat("Cy", map_id=1, role="tank"), seat("Di", map_id=1, role="dps")
        waited = stonegather.ASK_AGAIN_SECONDS
        self.assertEqual(self.next(cy, di, asked={"Cy": Ask(1, waited)}).who, "Di")
        asked = {"Cy": Ask(1, waited), "Di": Ask(1, 5.0)}
        self.assertEqual(self.next(cy, di, asked=asked).who, "Cy")

    def test_the_pair_is_let_go_when_nobody_can_still_come(self):
        cy = seat("Cy", map_id=1)

        def done(asked):
            return stonegather.gathered((*self.PAIR, cy), STONE, INSIDE, asked)

        self.assertFalse(done({}))
        self.assertFalse(done({"Cy": Ask(stonegather.MAX_TRIES - 1, 0.0)}))
        self.assertTrue(done({"Cy": Ask(stonegather.MAX_TRIES, 0.0)}))
        self.assertFalse(done({"Cy": Ask(0, 0.0, stonegather.MAX_WAITS - 1)}))
        self.assertTrue(done({"Cy": Ask(0, 0.0, stonegather.MAX_WAITS)}))
        self.assertTrue(stonegather.gathered(self.PAIR, STONE, INSIDE, {}))


class ARefusal(unittest.TestCase):
    def test_which_refusals_pass(self):
        for words, passing in (
            ("the character to summon is not in the same party", True),
            ("the character to summon is in flight", True),
            ("no second party member is at the stone", False),
            ("applied", False),
            (None, False),
        ):
            with self.subTest(words=words):
                self.assertEqual(stonegather.passes(words), passing)


class TheWords(unittest.TestCase):
    def test_the_walk_is_held_on_arrival_and_the_release_is_not(self):
        self.assertEqual(
            stonegather.walk_command(STONE),
            "walk-to-spawn gameobject:700 max:20000 stay:2400",
        )
        self.assertEqual(
            stonegather.release_command(STONE), "walk-to-spawn gameobject:700"
        )

    def test_the_switch(self):
        self.assertTrue(stonegather.enabled({}))
        self.assertFalse(stonegather.enabled({"RAID_STONE_GATHER": "0"}))


if __name__ == "__main__":
    unittest.main()
