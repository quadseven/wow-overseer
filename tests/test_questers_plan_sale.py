"""A full quester whose own sale finds nothing sells by its item plan (#1813).

The questers' sale keeps every item a quest it may still take names, and sells
nothing above common quality. A quester whose bags hold only such stacks sold
nothing and stayed full, though the item plan sold some of them and the guild
loot policy let them go. Then, and only then, the plan's stacks are sold, less
what a quest in its own log asks for.
"""

import functools
import unittest
from dataclasses import replace
from unittest import mock

import guildjobs
import questers
import seatbags
import test_questers_bridge
from test_questers_bank import ON, read
from test_questers_bridge import bridge
from test_questers_sell import (
    TRADE_GOODS,
    catalogue,
    item_facts,
    kept,
    quester,
    run_pass,
    sold,
    stack,
)
from test_questers_sell_policy import GEM, GREEN

# The one catalogue quest (40) asks for item 504.
WANTED = stack(30, 504, TRADE_GOODS, price=10, count=20)
RESERVED = stack(6, 505, TRADE_GOODS, price=10)


def full(**kw):
    return quester(**{**dict(level=20, free_slots=0), **kw})


def sale(planned, carried, member=None, guard=None, recent=(), soon=()):
    return questers.plan_sell_step(
        member or full(),
        planned,
        carried,
        kept(),
        catalogue(),
        recent,
        0,
        (),
        guard,
        soon,
    )


class ThePlansSale(unittest.TestCase):
    def test_what_the_plan_sells_is_sold_though_a_quest_not_held_names_it(self):
        carried = (WANTED, GEM, GREEN)
        self.assertEqual(
            sorted(sold(sale((WANTED, GEM), carried))), ["guid:20", "guid:30"]
        )

    def test_an_item_a_quest_in_the_log_asks_for_stays(self):
        member = full(quest_log={40: {}})
        self.assertEqual(
            sold(sale((WANTED, GEM), (WANTED, GEM), member=member)), ["guid:20"]
        )

    def test_an_item_the_next_quest_asks_for_stays(self):
        both = (WANTED, GEM)
        self.assertEqual(sold(sale(both, both, soon=(40,))), ["guid:20"])

    def test_nothing_is_sold(self):
        just = guildjobs.Recent(
            name="Mirra", action=questers.SELL_ACTION, age_minutes=5, status="applied"
        )
        for why, kw in {
            "the plan sells nothing": dict(planned=()),
            "the stack left the bags": dict(carried=()),
            "the loot policy refuses it": dict(guard=lambda c: False),
            "it is reserved": dict(planned=(RESERVED,), carried=(RESERVED,)),
            "its bags have room": dict(member=full(free_slots=5)),
            "it just sold": dict(recent=[just]),
            "it is dead": dict(member=full(alive=False)),
        }.items():
            with self.subTest(why=why):
                self.assertIsNone(
                    sale(**{**dict(planned=(GEM,), carried=(GEM,)), **kw})
                )


class TheSeatPlansSales(unittest.TestCase):
    def plans(self, environ):
        asked = []

        def reads(names):
            asked.append(names)
            return read(names)

        got = seatbags.sale_plans([full()], reads, 0.0, seatbags.Memo(), environ)
        return got, asked

    def test_nothing_is_read_while_the_vendor_route_is_off(self):
        self.assertEqual(self.plans({}), (({}, ()), []))

    def test_the_plan_is_read_once_while_it_is_on(self):
        (_sales, lines), asked = self.plans(ON)
        self.assertEqual(asked, [["Mirra"]])
        self.assertTrue(lines)


class ThroughTheBridge(unittest.TestCase):
    """Through the bridge's quester pass and the REAL loot-policy guard, in a
    world whose quest 40 the quester may still take and asks for WANTED."""

    def go(self, carried, facts=None, aims=None, level=55, cat=None):
        plan = mock.Mock(return_value=(WANTED,))
        cat = cat or catalogue(level=53)
        party = functools.partial(test_questers_bridge.Pass, aims=aims, cat=cat)
        with (
            mock.patch.object(test_questers_bridge, "Pass", party),
            mock.patch.object(bridge, "_quester_plan_sales", plan),
            mock.patch.object(bridge, "_quester_bank_plan", lambda _m, _cap: None),
        ):
            run, _ = run_pass(quester(level=level, x=0.0, free_slots=0), carried, facts)
        self.moves = [r.command for s in run.started for r in s.rows]
        return [
            (s.action, sold(s)) for s in run.started if s.action == questers.SELL_ACTION
        ], plan

    def test_a_quester_with_no_sale_of_its_own_sells_by_the_plan(self):
        self.assertEqual(
            self.go((WANTED, GEM))[0], [(questers.SELL_ACTION, ["guid:30"])]
        )

    def test_what_the_loot_policy_keeps_is_not_sold(self):
        started, plan = self.go((WANTED,), {30: item_facts(WANTED, quest_needed=1)})
        plan.assert_called_once()
        self.assertEqual(started, [])

    def test_what_its_aimed_quest_asks_for_is_not_sold(self):
        started, plan = self.go((WANTED,), aims={"Mirra": 40})
        plan.assert_called_once()
        self.assertEqual(started, [])

    def test_what_the_quest_it_goes_to_take_asks_for_is_not_sold(self):
        cat = catalogue()
        cat.book.quests[1] = replace(cat.book.quests[1], provided=(504,))
        started, plan = self.go((WANTED,), level=2, cat=cat)
        plan.assert_called_once()
        self.assertEqual((started, self.moves), ([], ["take quest:1"]))

    def test_the_plan_is_not_asked_when_its_own_sale_finds_something(self):
        white = stack(22, 602, TRADE_GOODS, subclass=8, price=100, count=20)
        started, plan = self.go((WANTED, white))
        self.assertEqual(started, [(questers.SELL_ACTION, ["guid:22"])])
        plan.assert_not_called()

    def test_a_failed_plan_sells_nothing_and_the_pass_goes_on(self):
        with (
            mock.patch.object(seatbags, "sale_plans", side_effect=ValueError("rows")),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            self.assertEqual(bridge._quester_plan_sales(full()), ())


if __name__ == "__main__":
    unittest.main()
