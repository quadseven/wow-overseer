"""A death knight on the start map is sent the class walk, which carries the
module's gryphon click, whether or not it has a spell to buy."""

import dataclasses
import unittest

import classquest
import classtrain
import guildroute


def knight(name="Knight", money=0, class_id=classquest.DEATH_KNIGHT):
    return classtrain.Trainee(
        name, "Guild", 60, money, classtrain.Due(), True, class_id=class_id
    )


GROUND = (2398.0, -5727.0, 154.0)  # beside the gryphon
DECK = (2397.0, -5572.0, 421.0)  # a knight refused there on 2026-12-31


def walker(name, map_id, at=None):
    return guildroute.Walker(
        name=name, map_id=map_id, unwalkable="", by_row=True, aim="at:0:1,2,3", at=at
    )


class KnightGryphonWalk(unittest.TestCase):
    def plan(self, trainee, map_id, recent=(), busy=()):
        return classtrain.plan(
            [trainee],
            {trainee.name: walker(trainee.name, map_id)},
            set(recent),
            set(busy),
        )

    def test_penniless_knight_on_start_map_gets_the_class_walk(self):
        walks, _ = self.plan(knight(), classquest.DEATH_KNIGHT_START_MAP)
        self.assertEqual([w.name for w in walks], ["Knight"])
        self.assertTrue(walks[0].gryphon)
        self.assertTrue(walks[0].command.startswith(classtrain.VERB))

    def test_stranded_refusal_history_does_not_block_it(self):
        walks, _ = classtrain.plan(
            [knight()],
            {"Knight": walker("Knight", 609)},
            set(),
            set(),
            stranded={"Knight": 609},
        )
        self.assertEqual(len(walks), 1)

    def test_knight_elsewhere_is_not_walked_without_a_spell(self):
        walks, _ = self.plan(knight(), 0)
        self.assertEqual(walks, [])

    def test_other_class_on_start_map_is_not_walked(self):
        walks, _ = self.plan(knight(class_id=8), 609)
        self.assertEqual(walks, [])

    def test_cooldown_and_busy_hold_it(self):
        self.assertEqual(self.plan(knight(), 609, recent=["Knight"])[0], [])
        self.assertEqual(self.plan(knight(), 609, busy=["Knight"])[0], [])

    def plan_at(self, at, trainee=None, map_id=609, **state):
        trainee = trainee or knight()
        return classtrain.plan(
            [trainee],
            {trainee.name: walker(trainee.name, map_id, at)},
            set(),
            set(),
            **state,
        )

    def test_a_knight_up_in_acherus_is_not_sent_to_the_gryphon(self):
        """The gryphon brings a knight up there: 14 of 15 refusals of a day
        began on the decks (#4483)."""
        walks, notes = self.plan_at(DECK)
        self.assertEqual(walks, [])
        self.assertEqual(
            notes,
            [
                "Knight is up in Acherus already: no walk to the "
                "gryphon that brings it there"
            ],
        )

    def test_a_knight_on_the_ground_still_rides(self):
        self.assertTrue(self.plan_at(GROUND)[0][0].gryphon)

    def test_a_knight_whose_place_is_unread_still_rides(self):
        self.assertTrue(self.plan_at(None)[0][0].gryphon)

    def test_the_decks_begin_above_the_line(self):
        x, y, _ = DECK
        line = classtrain.ACHERUS_DECK_Z
        self.assertEqual(len(self.plan_at((x, y, line))[0]), 1)
        self.assertEqual(self.plan_at((x, y, line + 0.1))[0], [])

    def test_a_knight_up_there_that_can_buy_a_spell_is_walked_to_its_trainer(self):
        buyer = dataclasses.replace(knight(money=500), due=classtrain.Due(100, 1, 100))
        self.assertEqual([w.name for w in self.plan_at(DECK, buyer)[0]], ["Knight"])

    def test_a_knight_up_there_that_cannot_pay_waits(self):
        poor = dataclasses.replace(knight(money=50), due=classtrain.Due(100, 1, 100))
        self.assertEqual(self.plan_at(DECK, poor)[0], [])


if __name__ == "__main__":
    unittest.main()
