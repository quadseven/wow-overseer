"""A quester the sale leaves short of room banks what the item plan banks
(#3995).

A quester holds no raid seat, so the seat bag loop never planned its bags,
and the questers pass only sold the common goods the loot policy lets go:
full bags, an empty personal bank, and no bank row at all. The seams driven
are the seat loop's own plan (`seatbags.bank_plans`, the item plan over the
whole bags), `questers.bank_step` (the banker walk and the deposits), and
the bridge's quester pass itself, so removing the call fails here too.
Nothing is granted: the step only moves what the quester already carries,
into its own bank.
"""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest import mock

import guildjobs
import itemplan_shadow as shadow
import keep
import questers
import seatbags

ON = {"ITEMPLAN_SELL_VENDOR": "on"}
BANKER = guildjobs.Spot(
    kind="creature", spawn=777, map_id=0, x=20.0, y=0.0, name="Banker"
)


def quester(**kw):
    base = dict(
        name="Mirra",
        level=60,
        race=1,
        class_id=5,
        map_id=0,
        x=10.0,
        y=0.0,
        zone_id=12,
        online=True,
        free_slots=0,
    )
    base.update(kw)
    return questers.Member(**base)


def rows():
    """Two unpriced quest-class stacks the item plan banks (the seat loop's
    own fixture shape, tests/test_guild_seat_bags.py)."""
    return [
        dict(
            holder="Mirra",
            item_guid=guid,
            entry=entry,
            name=name,
            quality=1,
            count=1,
            sell_price=0,
            item_class=12,
            bag_family=0,
            quest_item=True,
            reagent=False,
            profession_needed=False,
        )
        for guid, entry, name in ((2, 200, "Tattered Letter"), (3, 201, "Old Map"))
    ]


def read(names, bank_free=28):
    bag = rows()
    extras = shadow.Extras(
        templates={
            r["entry"]: {
                "subclass": 0,
                "bonding": 0,
                "req_level": 1,
                "item_level": 1,
                "container_slots": None,
                "fire_res": 0,
                "required_skill_rank": None,
            }
            for r in bag
        },
        instance_soulbound={r["item_guid"]: False for r in bag},
        fire_gear=frozenset(),
        open_quest_items={"Mirra": frozenset()},
        bank_free={"Mirra": bank_free},
    )
    return ("seats", bag, {"Mirra": 0}, extras, (), (), ())


def planned(member=None, bank_free=28):
    plans, _lines = seatbags.bank_plans(
        [member or quester()],
        lambda names: read(names, bank_free),
        lambda maps: [BANKER],
        5000,
        0.0,
        seatbags.Memo(),
        ON,
    )
    return plans


def step(member=None, recent=()):
    member = member or quester()
    stacks, banker = planned()[member.name]
    return questers.bank_step(member, stacks, banker, recent, 5000)


class TheBankStep(unittest.TestCase):
    def test_full_bags_and_an_empty_bank_walk_to_the_banker_and_deposit(self):
        got = step()
        self.assertIsNotNone(got)
        self.assertEqual(got.holder, "Mirra")
        self.assertEqual(got.action, questers.BANK_ACTION)
        self.assertTrue(got.walk.command.startswith("walk-to-spawn creature:777"))
        # One deposit row per planned stack, and only what is carried moves.
        self.assertEqual(
            [(r.kind, r.command) for r in got.rows],
            [("bank", "deposit guid:2"), ("bank", "deposit guid:3")],
        )
        self.assertEqual(
            {guildjobs.action_of(r.source) for r in got.rows},
            {questers.BANK_ACTION},
        )

    def test_a_full_bank_plans_no_deposit(self):
        self.assertEqual(planned(bank_free=0), {})

    def test_a_quester_whose_sale_freed_room_is_not_sent(self):
        self.assertIsNone(step(quester(free_slots=questers.SELL_FLOOR + 1)))
        self.assertIsNone(step(quester(free_slots=12)))

    def test_a_bank_visit_cooling_down_is_not_asked_again(self):
        young = guildjobs.Recent(
            name="Mirra",
            action=questers.BANK_ACTION,
            age_minutes=5,
            status="applied",
        )
        self.assertIsNone(step(recent=(young,)))
        self.assertTrue(questers.bank_cooling("Mirra", (young,)))
        old = guildjobs.Recent(
            name="Mirra",
            action=questers.BANK_ACTION,
            age_minutes=questers.BANK_COOLDOWN_MINUTES,
            status="applied",
        )
        self.assertIsNotNone(step(recent=(old,)))

    def test_no_banker_or_no_quester_in_the_world_means_no_step(self):
        stacks, _banker = planned()["Mirra"]
        self.assertIsNone(questers.bank_step(quester(), stacks, None, (), 5000))
        self.assertIsNone(questers.bank_step(quester(), (), BANKER, (), 5000))
        for who in (quester(online=False), quester(alive=False), quester(x=None)):
            self.assertIsNone(questers.bank_step(who, stacks, BANKER, (), 5000), who)

    def test_nothing_is_read_while_the_vendor_route_is_off(self):
        plans, lines = seatbags.bank_plans(
            [quester()],
            lambda names: self.fail("read while the switch is off"),
            lambda maps: [BANKER],
            5000,
            0.0,
            seatbags.Memo(),
            {},
        )
        self.assertEqual((plans, lines), ({}, ()))


class ThePassItselfBanks(unittest.TestCase):
    """The gate in `_quester_once`: a full quester with nothing to destroy
    or sell is started on the bank step, a sale goes first, and a cooling
    bank visit is not even read for."""

    def run_pass(self, carried=None, recent=(), reads=None):
        from test_questers_bridge import Pass, bridge
        from test_questers_bridge import quester as bridge_quester

        run = Pass([bridge_quester(level=60, free_slots=0)])
        run.self._guild_walk_cap = lambda: 5000
        run.self._quester_itemplan = mock.AsyncMock()

        def bags(names):
            if reads is not None:
                reads.append(list(names))
            return read(names)

        with (
            mock.patch.dict(os.environ, ON),
            mock.patch.object(
                bridge,
                "_fetch_quester_bags",
                return_value=(carried or {}, {}, recent),
            ),
            mock.patch.object(
                bridge, "_KEEP", SimpleNamespace(now=lambda: keep.from_rows([]))
            ),
            mock.patch.object(bridge, "_read_seat_bags", bags),
            mock.patch.object(bridge, "_fetch_banker_spots", lambda maps: [BANKER]),
            mock.patch.object(bridge, "_QUESTER_BAG_MEMO", seatbags.Memo()),
            mock.patch.object(bridge, "_loot_policy_blocks", lambda *a: None),
        ):
            run.run(now=100.0)
        return run

    def test_a_full_quester_with_nothing_to_sell_banks(self):
        run = self.run_pass()
        self.assertEqual([s.action for s in run.started], [questers.BANK_ACTION])
        self.assertEqual(
            [r.command for r in run.started[0].rows],
            ["deposit guid:2", "deposit guid:3"],
        )
        self.assertTrue(
            run.started[0].walk.command.startswith("walk-to-spawn creature:777")
        )

    def test_the_sale_goes_first_and_the_bank_is_not_read_for(self):
        grey = guildjobs.Carried(
            guid=1,
            entry=500,
            count=1,
            item_class=4,
            quality=0,
            sell_price=7,
            name="Broken Armor",
        )
        reads = []
        run = self.run_pass(carried={"Mirra": (grey,)}, reads=reads)
        self.assertEqual([s.action for s in run.started], [questers.SELL_ACTION])
        self.assertEqual(reads, [])

    def test_a_cooling_bank_visit_is_not_read_for(self):
        young = guildjobs.Recent(
            name="Mirra",
            action=questers.BANK_ACTION,
            age_minutes=5,
            status="applied",
        )
        reads = []
        run = self.run_pass(recent=(young,), reads=reads)
        self.assertNotIn(questers.BANK_ACTION, [s.action for s in run.started])
        self.assertEqual(reads, [])


class AShamansTotemsComeHome(unittest.TestCase):
    """A quester shaman whose totems lie in its bank fetches them before its sale
    and its move: without them it casts nothing in any fight."""

    def run_pass(self, banked, recent=(), **who):
        from test_questers_bridge import Pass, bridge
        from test_questers_bridge import quester as bridge_quester

        facts = {"level": 44, "class_id": 7, "free_slots": 5, **who}
        run = Pass([bridge_quester(**facts)])
        run.self._guild_walk_cap = lambda: 5000
        with (
            mock.patch.object(
                bridge, "_quester_tools_to_fetch", return_value=(banked, recent)
            ),
            mock.patch.object(bridge, "_fetch_banker_spots", lambda maps: [BANKER]),
        ):
            return run.run(now=100.0).started

    def test_it_takes_them_out_before_its_move(self):
        got = self.run_pass({("Mirra", 91), ("Mirra", 90), ("Other", 92)})
        self.assertEqual([questers.BANK_ACTION], [s.action for s in got])
        self.assertEqual(
            ["withdraw guid:90", "withdraw guid:91"], [r.command for r in got[0].rows]
        )
        self.assertTrue(got[0].walk.command.startswith("walk-to-spawn creature:777"))

    def test_only_as_many_as_fit(self):
        got = self.run_pass({("Mirra", 90), ("Mirra", 91)}, free_slots=2)
        self.assertEqual(2, len(got[0].rows))
        self.assertEqual(
            1,
            len(
                questers.tools_step(
                    quester(class_id=7, free_slots=1), (90, 91), BANKER, (), 5000
                ).rows
            ),
        )

    def test_with_none_banked_the_move_goes_on(self):
        self.assertNotIn(questers.BANK_ACTION, [s.action for s in self.run_pass(set())])

    def test_another_class_is_not_read_for(self):
        got = self.run_pass({("Mirra", 90)}, class_id=5)
        self.assertNotIn(questers.BANK_ACTION, [s.action for s in got])

    def test_one_visit_per_cooldown(self):
        young = guildjobs.Recent("Mirra", questers.BANK_ACTION, 5, "error")
        got = self.run_pass({("Mirra", 90)}, recent=(young,))
        self.assertNotIn(questers.BANK_ACTION, [s.action for s in got])


if __name__ == "__main__":
    unittest.main()
