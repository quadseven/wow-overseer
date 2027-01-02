"""A seat's destroy the world refused for good is not asked again (#4431).

A raid seat at the bag floor (1 free slot; its seat plan sold 1 stack, banked
26 and destroyed 1) had one stack to destroy every pass: Blood Elf
Communication (item 23910, class 15, it starts quest 9616). The module refused
it at once each time, "item is a quest item", `"retry":"never"`,
`"quest_hold":"available starter"`: the holder can still take the quest the
item starts. The world's destroy verb re-checks the quest log on purpose
(#2607), and that refusal is right. What was wrong is that nothing here read it
back: the destroy is the top rung of the seat's bag loop and its clock is 20
minutes, so the same refused row was asked again every few hours, and on the
passes between it the step was planned and held while the sale and the bank
walk below it waited. The rows below are that refusal as the bridge's recent
read returns it, with an invented holder name and guids.

The rule now: a stack whose seat destroy the module refused with
`"retry":"never"` in this pass's recent rows (the bridge's one-day read) is
left out of the destroy step. With nothing left to destroy, the loop goes on
to the sale and the bank. A refusal the world may lift (a claim that expired
at a bridge restart, a holder offline) still lets the stack be asked again.
"""

from __future__ import annotations

import unittest
from unittest import mock

import guildcorps
import guildjobs
from test_guild_seat_bags import BANKER, carried
from test_guildjobs import member, only_step, plan

EKKA = "Mukwa"

# The module's refusal, as the bridge's _JOB_RECENT_SQL reads it (the result
# cut to 400 characters; this one is shorter).
EKKA_REFUSED = {
    "id": 101,
    "target_name": EKKA,
    "command": "destroy guid:5001 count:1",
    "source": "guildjobs:seat-destroy:Mukwa",
    "status": "error",
    "target_arg": "",
    "result": (
        '{"outcome":"refused","reason":"item is a quest item","retry":"never",'
        '"holder":"Mukwa","request":"destroy guid:5001 count:1","item":'
        '{"guid":5001,"entry":23910,"name":"Blood Elf Communication",'
        '"class":15,"quality":1,"count":1,"stack":1},'
        '"quest_hold":"available starter"}'
    ),
    "age": 184,
}

# A destroy whose claim expired when the bridge restarted: no result at all.
# Nothing in it says the stack may not be destroyed.
CLAIM_EXPIRED = {
    "id": 102,
    "target_name": EKKA,
    "command": "destroy guid:5001 count:1",
    "source": "guildjobs:seat-destroy:Mukwa",
    "status": "error",
    "target_arg": "",
    "result": None,
    "age": 184,
}

# The module refuses a destroy of an offline holder for now, not for good.
OFFLINE = dict(
    EKKA_REFUSED,
    result=(
        '{"outcome":"refused","reason":"target not online","retry":"later",'
        '"holder":"Mukwa","request":"destroy guid:5001 count:1"}'
    ),
)

COMMUNICATION = carried(5001, entry=23910, item_class=15, quality=1, sell_price=0)
OTHER_LEFTOVER = carried(5002, entry=4000, item_class=12, quality=1, sell_price=0)
PRICED = carried(5003, entry=4100, item_class=15, quality=1, sell_price=40)


def seat(**over):
    base = dict(
        role=guildjobs.RAIDER,
        level=59,
        class_id=9,
        free_slots=1,
        bag_slots=36,
        alive=True,
        plan_destroy=(COMMUNICATION,),
        plan_sales=(PRICED,),
        plan_bank=tuple(carried(5100 + i, item_class=12) for i in range(26)),
        banker=BANKER,
    )
    base.update(over)
    return member(EKKA, **base)


def recent(*rows):
    return guildjobs.recent_from_rows(rows)


class TheRefusedStacks(unittest.TestCase):
    def test_a_quest_item_refusal_names_the_stack(self):
        self.assertEqual(
            guildjobs.destroy_refused_guids(EKKA, recent(EKKA_REFUSED)),
            frozenset({5001}),
        )

    def test_another_members_refusal_is_not_this_ones(self):
        other = dict(EKKA_REFUSED, target_name="Tozzle")
        self.assertEqual(
            guildjobs.destroy_refused_guids(EKKA, recent(other)), frozenset()
        )

    def test_a_claim_expiry_or_an_offline_holder_names_nothing(self):
        self.assertEqual(
            guildjobs.destroy_refused_guids(EKKA, recent(CLAIM_EXPIRED, OFFLINE)),
            frozenset(),
        )


class TheSeatsBagLoop(unittest.TestCase):
    def test_the_refused_stack_is_not_asked_again(self):
        m = seat(plan_sales=(), plan_bank=())
        self.assertIsNone(guildjobs.seat_loop_first(m, None, recent(EKKA_REFUSED), 0))

    def test_with_nothing_left_to_destroy_the_seat_sells(self):
        step = guildjobs.seat_loop_first(seat(), None, recent(EKKA_REFUSED), 0)
        self.assertEqual(step.action, guildjobs.SEAT_SELL_ACTION)

    def test_with_nothing_to_sell_the_seat_banks(self):
        step = guildjobs.seat_loop_first(
            seat(plan_sales=()), None, recent(EKKA_REFUSED), 0
        )
        self.assertEqual(step.action, guildjobs.SEAT_BANK_ACTION)

    def test_another_stack_in_the_plan_is_still_destroyed(self):
        m = seat(plan_destroy=(COMMUNICATION, OTHER_LEFTOVER))
        step = guildjobs.seat_loop_first(m, None, recent(EKKA_REFUSED), 0)
        self.assertEqual(step.action, guildjobs.SEAT_DESTROY_ACTION)
        self.assertEqual([r.command for r in step.rows], ["destroy guid:5002 count:1"])

    def test_a_claim_expiry_asks_the_stack_again(self):
        step = guildjobs.seat_loop_first(seat(), None, recent(CLAIM_EXPIRED), 0)
        self.assertEqual(step.action, guildjobs.SEAT_DESTROY_ACTION)
        self.assertEqual([r.command for r in step.rows], ["destroy guid:5001 count:1"])

    def test_an_offline_refusal_asks_the_stack_again(self):
        step = guildjobs.seat_loop_first(seat(), None, recent(OFFLINE), 0)
        self.assertEqual(step.action, guildjobs.SEAT_DESTROY_ACTION)

    def test_with_no_refusal_the_destroy_still_comes_first(self):
        step = guildjobs.seat_loop_first(seat(), None, (), 0)
        self.assertEqual(step.action, guildjobs.SEAT_DESTROY_ACTION)


class TheWholePass(unittest.TestCase):
    def test_the_seat_sells_instead_of_asking_the_refused_destroy(self):
        step = only_step(plan([seat()], recent=recent(EKKA_REFUSED)), EKKA)
        self.assertIsNotNone(step)
        self.assertEqual(step.action, guildjobs.SEAT_SELL_ACTION)
        self.assertEqual([r.command for r in step.rows], ["guid:5003"])


class EveryMakeRoomStepReadsTheRefusal(unittest.TestCase):
    """The make-room ladder ends in the same bag plan. A craft, a reagent buy
    and a vendor buy went down it without the pass's recent rows, so a stack
    refused for good was asked again at every one of them."""

    def steps(self, rows):
        m = seat(free_slots=0, plan_sales=(), plan_bank=())
        buy = guildcorps.Step(m.name, "reagent", 2320, "buys Coarse Thread")
        craft = guildcorps.Step(m.name, "craft", guildjobs.FIRST_AID, "crafts")
        with (
            mock.patch.object(guildjobs, "_craft_step", return_value=craft),
            mock.patch.object(guildjobs, "reagent_buy_step", return_value=buy),
        ):
            return {
                "craft": guildjobs._craft_or_room(m, None, rows, 600, {}, "")[0],
                "reagent": guildjobs._reagent_or_room(m, None, rows, 600, {}, ""),
                "buy": guildjobs._buy_room(
                    m, "mount", "a mount", rows, 600, None, None, {}, ""
                )[0],
            }

    def test_with_no_refusal_each_destroys_the_stack(self):
        for name, step in self.steps(()).items():
            with self.subTest(name):
                self.assertIsNotNone(step)
                self.assertEqual(
                    [r.command for r in step.rows], ["destroy guid:5001 count:1"]
                )

    def test_a_stack_refused_for_good_is_not_asked_again(self):
        for name, step in self.steps(recent(EKKA_REFUSED)).items():
            with self.subTest(name):
                self.assertIsNone(step)


if __name__ == "__main__":
    unittest.main()
