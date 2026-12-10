"""A full quester's sale plans only what the guild loot policy lets go (#1813).

Since the one guild loot policy went in front of every sell row (#2723,
2026-11-16), a `sell` row is written only for a gray or a common item no guild
rule claims (lootpolicy.decide), and the first row it refuses ends the step.
The quester sale still planned the priciest stacks first, an uncommon gem or a
green piece, so on the dev realm from 2026-11-17 every sale walk that arrived
sold nothing: 1,054 walks arrived in three days and no quester sell row was
written, while the white goods behind the refused row stayed in the bags.

A sale the shared retry gate holds wrote nothing either, and no sale row meant
no cooldown, so the next pass chose the same held sale again in place of the
quester's move: 4,935 sales chosen against 1,314 walks written over
2026-11-28 to 2026-12-01. A held sale now leaves the quester its move.

Fixtures are the live shapes (counts by item class and quality only): a level
55 quester at 0 free slots carrying an uncommon gem, a green chest piece, a
stack of white cloth and a stack of white meat."""

import types
import unittest
from unittest import mock

import guildjobs
import keep
import questers
from test_questers_bridge import Pass, bridge
from test_questers_sell import (
    ARMOR,
    CHEST,
    QUEST_ITEM,
    TRADE_GOODS,
    catalogue,
    item_facts,
    kept,
    quester,
    run_pass,
    sold,
    stack,
    worn,
)

GEM_CLASS, CLOTH_SUBCLASS, MEAT_SUBCLASS = 3, 5, 8

# The live quester's sale named an uncommon gem and a green piece worth 13450c.
GEM = stack(20, 600, GEM_CLASS, quality=2, price=4000)
GREEN = stack(
    21,
    601,
    ARMOR,
    subclass=1,
    quality=2,
    price=9450,
    item_level=40,
    required_level=35,
    inventory_type=CHEST,
)
CLOTH = stack(22, 602, TRADE_GOODS, subclass=CLOTH_SUBCLASS, price=100, count=20)
MEAT = stack(23, 603, TRADE_GOODS, subclass=MEAT_SUBCLASS, price=25, count=5)

HELD = "character is held by another verb"


def full(**kw):
    return quester(level=55, free_slots=0, **kw)


def sale(carried, guard=None):
    return questers.sell_step(
        full(), carried, worn(), kept(), catalogue(), (), 0, (), guard
    )


def refused(age, reason=HELD):
    return {
        "status": "error",
        "age": age,
        "result": '{"outcome":"refused","reason":"%s"}' % reason,
    }


class TheSalePlansOnlyWhatThePolicyLetsGo(unittest.TestCase):
    def test_the_gem_and_the_green_piece_stay_and_the_white_goods_sell(self):
        step = sale((GEM, GREEN, CLOTH))
        self.assertEqual(sold(step), ["guid:22"])

    def test_nothing_above_common_quality_is_ever_planned(self):
        for c in (GEM, GREEN):
            self.assertFalse(questers.policy_may_sell(c), c)
        for c in (CLOTH, stack(1, 500, ARMOR, quality=0, price=7)):
            self.assertTrue(questers.policy_may_sell(c), c)

    def test_a_quester_carrying_only_uncommon_stacks_is_not_sent(self):
        self.assertIsNone(sale((GEM, GREEN)))

    def test_a_stack_the_guard_refuses_is_not_planned(self):
        step = sale((CLOTH, MEAT), guard=lambda c: c.guid != CLOTH.guid)
        self.assertEqual(sold(step), ["guid:23"])

    def test_the_guard_is_asked_before_the_sale_limit(self):
        # Pricier refused stacks do not crowd an allowed one out of the cut.
        dear = tuple(
            stack(100 + i, 800 + i, TRADE_GOODS, subclass=CLOTH_SUBCLASS, price=500)
            for i in range(guildjobs.MAX_SALES + 2)
        )
        step = sale(dear + (CLOTH,), guard=lambda c: c.guid == CLOTH.guid)
        self.assertEqual(sold(step), ["guid:22"])

    def test_with_every_stack_refused_nobody_is_sent(self):
        self.assertIsNone(sale((CLOTH, MEAT), guard=lambda c: False))


class TheBridgeSellsWhatThePolicyLetsGo(unittest.TestCase):
    """Through the bridge's quester pass and the REAL loot-policy guard."""

    def test_the_full_quester_sells_its_white_goods(self):
        run, _asked = run_pass(full(x=0.0), (GEM, GREEN, CLOTH))
        (step,) = run.started
        self.assertEqual(step.action, questers.SELL_ACTION)
        self.assertEqual(sold(step), ["guid:22"])

    def test_a_white_stack_the_policy_holds_is_not_planned(self):
        # A quest in the log names the cloth: the policy holds it, so the
        # sale carries the meat only.
        facts = {
            CLOTH.guid: item_facts(CLOTH, quest_needed=1),
            MEAT.guid: item_facts(MEAT),
        }
        run, _asked = run_pass(full(x=0.0), (CLOTH, MEAT), facts=facts)
        (step,) = run.started
        self.assertEqual(sold(step), ["guid:23"])

    def test_with_nothing_the_policy_lets_go_the_quester_makes_its_move(self):
        run, _asked = run_pass(quester(level=2, x=0.0, free_slots=0), (GEM, GREEN))
        (step,) = run.started
        self.assertEqual([r.command for r in step.rows], ["take quest:1"])

    def test_a_quester_with_nothing_to_sell_is_not_judged_every_pass(self):
        member = quester(level=2, x=0.0, free_slots=0)
        facts = {CLOTH.guid: item_facts(CLOTH, quest_needed=1)}
        reads = []

        def read(guids):
            reads.append(list(guids))
            return [facts[int(g)] for g in guids if int(g) in facts]

        run = Pass([member])
        with mock.patch.multiple(
            bridge,
            _fetch_quester_bags=lambda names: (
                {member.name: (CLOTH, QUEST_ITEM)},
                {member.name: worn()},
                (),
            ),
            _KEEP=types.SimpleNamespace(now=lambda: keep.Reservations()),
            _fetch_epic_facts=read,
            _guild_classes=lambda: frozenset({5}),
        ):
            run.run()
            run.run()
        self.assertEqual(len(reads), 1)
        self.assertEqual(
            [[r.command for r in s.rows] for s in run.started],
            [["take quest:1"], ["take quest:1"]],
        )


class AHeldSaleLeavesTheQuesterItsMove(unittest.TestCase):
    def test_a_sale_walk_the_retry_gate_gave_up_on_lets_the_quester_take(self):
        rows = [refused(30 + i) for i in range(5)]
        run, _asked = run_pass(
            quester(level=2, x=0.0, free_slots=0), (CLOTH,), retry_rows=rows
        )
        (step,) = run.started
        self.assertEqual([r.command for r in step.rows], ["take quest:1"])

    def test_a_sale_walk_in_its_backoff_lets_the_quester_take(self):
        run, _asked = run_pass(
            quester(level=2, x=0.0, free_slots=0),
            (CLOTH,),
            retry_rows=[refused(2, "character is in combat")],
        )
        (step,) = run.started
        self.assertEqual([r.command for r in step.rows], ["take quest:1"])

    def test_a_sale_walk_that_last_arrived_still_goes(self):
        arrived = {"status": "applied", "age": 25, "result": '{"outcome":"arrived"}'}
        run, _asked = run_pass(
            quester(level=2, x=0.0, free_slots=0),
            (CLOTH,),
            retry_rows=[arrived, refused(40), refused(45)],
        )
        (step,) = run.started
        self.assertEqual(step.action, questers.SELL_ACTION)


if __name__ == "__main__":
    unittest.main()
