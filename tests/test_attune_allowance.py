"""The walk to Lothos has an allowance of its own per guild per pass (#4092).

WHY THIS EXISTS. Read on the dev realm on 2026-12-21: of the 13 attunement
steps the guild jobs passes of 20:28, 20:33 and 21:05 planned, 10 were held.
The step counted against STEPS_PER_GUILD, the 4 steps a guild's post, sale,
bank, field and door errands share, and each of those passes had used all 4.
One refusal is in the log, "Gakk waits: 4 guild job steps per guild per pass";
the others are past the five notes a pass logs.

Only the walk has the new allowance. A crossing stays on the shared one: the
realm takes 2 crossings at once, and from 2026-12-15 to 2026-12-21 it refused
42 of 65 attunement crossings for that limit and completed 3.

The members are the ones of the 20:28 and 20:33 passes, with their recorded
level, race and class and the continent their planned step names. They go the
way the live pass sends them: bridge._seat_attunement over a fake database,
then guildjobs.plan.
"""

import unittest
from unittest import mock

import guildjobs
from test_guildjobs import member, only_step, plan
from test_guildsocial_bridge import bridge
from test_seat_attunement import FakeConn, world

# name, level, race, class, the map the planned step was for
CAVE_SEATS = (("Durg", 60, 7, 1, 0), ("Flintt", 60, 1, 1, 0), ("Gakk", 60, 3, 2, 0))
BONKERS_SEATS = (
    ("Chillmon", 60, 8, 1, 0),
    ("Deadbeat", 56, 5, 4, 1),
    ("Elfabulous", 56, 10, 4, 0),
    ("Funkymon", 60, 8, 3, 1),
)
# The members whose errands took the shared steps of each pass. The errand
# here is post to open; live they were post, sales, a field and doors.
CAVE_ERRANDS = ("Fizzog", "Nubb", "Pokka", "Yugg")
BONKERS_ERRANDS = ("Nobody", "Prettyboi", "Zugzugz", "Swoleblood")

SKILLS = {guildjobs.FIRST_AID: (300, 300), guildjobs.COOKING: (300, 300)}


def raid_seat(guild, row, **over):
    name, level, race, class_id, map_id = row
    base = dict(
        role=guildjobs.RAIDER,
        guild=guild,
        level=level,
        race=race,
        class_id=class_id,
        map_id=map_id,
        alive=True,
        free_slots=30,
        bag_slots=60,
        rewarded=frozenset(),
        skills=dict(SKILLS),
    )
    base.update(over)
    return member(name, **base)


def errand_runner(name, guild):
    trades = {guildjobs.HERBALISM: (1, 75), guildjobs.MINING: (1, 75)}
    return member(name, guild=guild, level=5, skills=trades)


def attune_steps(result):
    return [s for s in result.steps if s.action == guildjobs.ATTUNE_ACTION]


class GuildPass(unittest.TestCase):
    def pass_of(self, guild, seats, errands, **over):
        """The bridge's read of `seats`, each with the member fields in `over`,
        then the plan of the whole guild."""
        chars = [{"name": r[0], "level": r[1], "race": r[2]} for r in seats]
        rows = world(**{"FROM characters WHERE": chars})
        with (
            mock.patch.object(bridge, "_connect", lambda: FakeConn([], rows)),
            mock.patch.object(bridge, "_SEAT_ATTUNE_SAID", {}),
        ):
            crew, _ = bridge._seat_attunement(
                [errand_runner(n, guild) for n in errands]
                + [raid_seat(guild, r, **over) for r in seats]
            )
        mail = {n: ("take-item mail:1 item:2",) for n in errands}
        return plan(crew, mail=mail, cap=20000.0)


class TheRecordedPasses(GuildPass):
    def test_the_cave_seats_walk_beside_four_errands(self):
        result = self.pass_of("Cave", CAVE_SEATS, CAVE_ERRANDS)
        self.assertEqual(
            {s.holder for s in attune_steps(result)}, {r[0] for r in CAVE_SEATS}
        )
        for name in CAVE_ERRANDS:
            self.assertEqual(only_step(result, name).action, "collect", name)

    def test_the_bonkers_walks_start_and_the_crossings_wait_their_turn(self):
        result = self.pass_of("Bonkers", BONKERS_SEATS, BONKERS_ERRANDS)
        self.assertEqual(
            {s.holder for s in attune_steps(result)}, {"Chillmon", "Elfabulous"}
        )
        for name in ("Deadbeat", "Funkymon"):
            self.assertIn(
                "%s waits: 4 guild job steps per guild per pass" % name, result.notes
            )

    def test_a_crossing_starts_on_a_free_shared_step(self):
        result = self.pass_of("Bonkers", BONKERS_SEATS, BONKERS_ERRANDS[:3])
        crossed = [
            s.holder
            for s in attune_steps(result)
            if [r.command for r in s.rows] == ["cross-to-map map:0"]
        ]
        self.assertEqual(len(crossed), 1, result.notes)

    def test_a_pass_starts_no_more_than_the_allowance(self):
        seats = CAVE_SEATS + (("Hurk", 60, 11, 1, 0), ("Gugga", 60, 11, 5, 0))
        self.assertGreater(len(seats), guildjobs.ATTUNE_STEPS_PER_GUILD)
        result = self.pass_of("Cave", seats, CAVE_ERRANDS)
        self.assertEqual(len(attune_steps(result)), guildjobs.ATTUNE_STEPS_PER_GUILD)
        waits = "waits: %d guild job steps per guild per pass" % (
            guildjobs.ATTUNE_STEPS_PER_GUILD
        )
        self.assertEqual(sum(waits in n for n in result.notes), 1, result.notes)


class TheSeatWhoseOwnErrandWaits(GuildPass):
    """At 21:01 the bank trips of Erg and Rubba, both at 0 free bag slots,
    ranked above their walk to Lothos and were held, with the guild's 4 shared
    steps used. They have an allowance of their own since (#2611), used up here
    the same way. A refused step writes no row, so it was asked for and refused
    again the next pass and the walk below it was never reached."""

    SEATS = (("Erg", 60, 1, 1, 0), ("Rubba", 60, 1, 8, 0))
    ERRANDS = CAVE_ERRANDS
    BANKER = guildjobs.Spot("creature", 777, 0, -9010.0, 110.0, name="Banker")
    FULL = dict(
        free_slots=0,
        plan_bank=tuple(
            guildjobs.Carried(guid=1000 + i, entry=2589, item_class=7)
            for i in range(12)
        ),
        banker=BANKER,
    )

    def full(self, **over):
        # A whole pair of trades, so no profession errand comes first.
        skills = dict(SKILLS)
        skills.update({guildjobs.HERBALISM: (300, 300), guildjobs.MINING: (300, 300)})
        return dict(self.FULL, skills=skills, **over)

    def bag_steps_used(self):
        return mock.patch.object(guildjobs, "SEAT_BAG_STEPS_PER_GUILD", 0)

    def test_the_seat_walks_to_lothos_when_its_bank_trip_waits(self):
        with self.bag_steps_used():
            result = self.pass_of("Cave", self.SEATS, self.ERRANDS, **self.full())
        for name in self.ERRANDS:
            self.assertEqual(only_step(result, name).action, "collect", name)
        self.assertEqual({s.holder for s in attune_steps(result)}, {"Erg", "Rubba"})
        for name in ("Erg", "Rubba"):
            self.assertIn("Lothos Riftwaker", result.lines[name])

    def test_the_bank_trip_still_comes_first_on_a_free_step(self):
        result = self.pass_of("Cave", self.SEATS, self.ERRANDS, **self.full())
        self.assertEqual(attune_steps(result), [])
        for name in ("Erg", "Rubba"):
            self.assertEqual(only_step(result, name).action, guildjobs.SEAT_BANK_ACTION)

    def test_a_seat_in_a_fight_is_not_sent_instead(self):
        full = self.full(in_combat=True)
        with self.bag_steps_used():
            result = self.pass_of("Cave", self.SEATS, self.ERRANDS, **full)
        self.assertEqual(attune_steps(result), [])

    def test_a_crossing_is_not_started_instead(self):
        seats = tuple(r[:4] + (1,) for r in self.SEATS)
        banker = guildjobs.Spot("creature", 777, 1, -9010.0, 110.0, name="Banker")
        full = dict(self.full(), banker=banker)
        with self.bag_steps_used():
            result = self.pass_of("Cave", seats, self.ERRANDS, **full)
        self.assertEqual(attune_steps(result), [])


if __name__ == "__main__":
    unittest.main()
