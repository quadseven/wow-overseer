"""Deaths in the Family (quest 354, level 11, Tirisfal Glades): a quester can
plan every step from the world rows, and what its hunt waits on.

The ticket's world rows (#3021): QuestLevel 11, MinLevel 7, and three required
items of one each, Gregor's Remains (2829), Nissa's Remains (2828) and
Thurman's Remains (2830), dropped at full chance by creature entries 1654, 1655
and 1656, each with a single spawn that respawns in five minutes. The giver and
ender is Coleman Farthing (entry 1500). Names, levels and positions below copy
those rows; the quester is invented. Oracles come from the ticket's rows and
hand-worked values, never from the code under test.
"""

import unittest

import classhunt
import classquest
import questers
from test_questers import HORDE_MASK, ORC, WARRIOR, ended, giver, mirra, quest, spawn

DEATHS = 354
TIRISFAL = 85
GIVER = 1500
# item entry -> the one creature entry that drops it
DROPPER = {2829: 1654, 2828: 1655, 2830: 1656}
ITEMS = tuple(DROPPER)


def deaths_world():
    row = quest(DEATHS, TIRISFAL, 11, min_level=7, races=HORDE_MASK, title="Deaths")
    row.update(
        item1=2829,
        item_count1=1,
        item2=2828,
        item_count2=1,
        item3=2830,
        item_count3=1,
    )
    spawns = [
        spawn(44626, 1654, 2954.67, 921.348, level=10, name="Gregor Agamand"),
        spawn(44990, 1655, 2742.71, 785.519, level=10, name="Nissa Agamand"),
        spawn(44988, 1656, 2824.05, 1044.97, level=10, name="Thurman Agamand"),
    ]
    return questers.catalogue(
        [row],
        [
            giver(DEATHS, "start", 29801, GIVER, 2262.26, 244.257, name="Giver"),
            giver(DEATHS, "end", 29801, GIVER, 2262.26, 244.257, name="Giver"),
        ],
        spawns,
        [{"item": item, "entry": entry} for item, entry in DROPPER.items()],
        [{"quest": DEATHS, "kind": "creature", "entry": GIVER}],
        [ended(DEATHS, GIVER)],
    )


def quester(held=(), status=None, **kw):
    """An orc warrior at level 11 beside the giver. `held` names the items
    already in its bags; `status` None leaves the quest out of its log."""
    base = dict(
        name="Mirra",
        level=11,
        race=ORC,
        class_id=WARRIOR,
        zone_id=TIRISFAL,
        x=2262.0,
        y=244.0,
    )
    if status is not None:
        counts = {item: int(item in held) for item in ITEMS}
        base.update(
            quest_log={DEATHS: status},
            quest_progress={DEATHS: sum(counts.values())},
            quest_item_objectives={DEATHS: counts},
        )
    base.update(kw)
    return mirra(**base)


class TheWorldRowsAreSound(unittest.TestCase):
    def test_each_item_has_one_dropper_with_a_spawn(self):
        row = deaths_world().quest(DEATHS)
        self.assertEqual(dict(row.items), {item: 1 for item in ITEMS})
        self.assertEqual(classhunt.wanted(row), 3)
        self.assertEqual(
            {(item, entry) for item, entry in row.drops},
            set(DROPPER.items()),
        )
        self.assertEqual(sorted(s.entry for s in row.fields), sorted(DROPPER.values()))

    def test_a_level_eleven_horde_quester_is_offered_it(self):
        self.assertTrue(questers.open_to(deaths_world(), quester(), DEATHS))

    def test_a_fresh_quester_takes_it_from_the_giver(self):
        move = questers.plan(deaths_world(), quester(), questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.TAKE, DEATHS, GIVER),
        )


class ItHuntsTheDropperOfEachItemStillShort(unittest.TestCase):
    def hunted(self, held):
        status = questers.STATUS_INCOMPLETE
        plan = questers.plan(
            deaths_world(), quester(held, status), questers.Clock(), 0.0
        )
        return plan.move

    def test_it_hunts_a_dropper_of_an_item_it_lacks(self):
        for held in ((), (2829,), (2829, 2828), (2828, 2830)):
            with self.subTest(held=held):
                move = self.hunted(held)
                lacking = {DROPPER[i] for i in ITEMS if i not in held}
                self.assertEqual((move.kind, move.quest), (classquest.HUNT, DEATHS))
                self.assertIn(move.spot.entry, lacking)

    def test_each_hunt_row_names_its_creature_item_and_count_of_one(self):
        quest_row = deaths_world().quest(DEATHS)
        for item, entry in DROPPER.items():
            with self.subTest(entry=entry):
                row = classhunt.command(quest_row, entry, held=lambda _item: 0)
                self.assertTrue(
                    row.startswith(
                        "hunt-spawn creature:%d item:%d count:1 " % (entry, item)
                    ),
                    row,
                )

    def test_with_every_item_held_it_hands_in(self):
        done = quester(ITEMS, questers.STATUS_COMPLETE)
        move = questers.plan(deaths_world(), done, questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.TURN_IN, DEATHS, GIVER),
        )

    def test_an_aim_on_the_quest_hunts_it(self):
        member = quester((), questers.STATUS_INCOMPLETE)
        move = questers.plan(
            deaths_world(), member, questers.Clock(), 0.0, aim=DEATHS
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, DEATHS))

    def test_played_forward_it_takes_hunts_three_creatures_and_hands_in(self):
        cat = deaths_world()
        held = []
        status = None
        kinds = []
        hunted = []
        for minute in range(8):
            member = quester(tuple(held), status)
            move = questers.plan(cat, member, questers.Clock(), 60.0 * minute).move
            if move is None:
                break
            kinds.append(move.kind)
            if move.kind == classquest.TAKE:
                status = questers.STATUS_INCOMPLETE
            elif move.kind == classquest.HUNT:
                hunted.append(move.spot.entry)
                held.append(next(i for i, e in DROPPER.items() if e == move.spot.entry))
                if len(held) == len(ITEMS):
                    status = questers.STATUS_COMPLETE
            else:
                break
        self.assertEqual(
            kinds,
            [classquest.TAKE] + [classquest.HUNT] * 3 + [classquest.TURN_IN],
        )
        self.assertEqual(sorted(hunted), sorted(DROPPER.values()))


BAGS_FULL = "the character has no free bag slot"


def refused_for_bags(age):
    """The hunt row of Nissa's remains, refused after the corpse's other loot
    filled the last slot: the kill happened and the item stayed on the body."""
    return questers.Attempt(
        "Mirra",
        "hunt-spawn creature:1655 item:2828 count:1 max:480",
        "error",
        reason=BAGS_FULL,
        age_minutes=age,
    )


class AHuntRefusedForBagRoomResumesOnceTheSaleMadeRoom(unittest.TestCase):
    """Every recorded hunt of these three droppers on the realm was refused for
    a bag slot (#3021), and the refusal then held the quester off the quest for
    four hours whatever its bags read afterwards. With three separate kills to
    make, one refusal ended the quest's day. A read of at least four free
    general slots, after the sale, ends the hold; one the core still refuses
    is held for the full window by the second refusal."""

    def held(self, tried, **kw):
        member = quester((), questers.STATUS_INCOMPLETE, **kw)
        return questers.plan(deaths_world(), member, questers.Clock(), 0.0, tried=tried)

    def test_a_refusal_with_the_bags_still_cramped_holds_the_hunt(self):
        for free in (None, 0, 2, 3):
            with self.subTest(free_slots=free):
                plan = self.held([refused_for_bags(10)], free_slots=free)
                self.assertIsNone(plan.move)

    def test_a_refusal_followed_by_four_free_slots_hunts_again(self):
        plan = self.held([refused_for_bags(10)], free_slots=4)
        self.assertEqual(
            (plan.move.kind, plan.move.quest),
            (classquest.HUNT, DEATHS),
        )

    def test_a_second_refusal_in_the_window_holds_whatever_the_bags_read(self):
        both = [refused_for_bags(10), refused_for_bags(100)]
        plan = self.held(both, free_slots=8)
        self.assertIsNone(plan.move)

    def test_the_hold_ends_by_itself_after_the_retry_window(self):
        old = [refused_for_bags(questers.BAG_HUNT_RETRY_MINUTES)]
        plan = self.held(old, free_slots=0)
        self.assertEqual(plan.move.kind, classquest.HUNT)


if __name__ == "__main__":
    unittest.main()
