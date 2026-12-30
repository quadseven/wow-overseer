"""One visit does not put a stack in and take the same item out (#4710).

The bank joins stacks of one item. A visit that deposited twenty of an item and
fetched the five already there took the joined stack of twenty back out, so the
bags gained nothing and the next visit swapped the two again.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bank  # noqa: E402
from test_bank_plan_fetch import HELD, NAMES, banked_row  # noqa: E402

ESSENCE = dict(name="Essence", item_class=7, quality=2, entry=12803, sell_price=60)
BAG_SLOT = 23
WHY = "the item plan sells it to a vendor"


def moves(rows, **facts):
    """(deposited guids, withdrawn guids) of one visit."""
    storage = bank.storage_from(HELD, **facts)
    result = bank.plan(
        bank.members_from_rows(rows, NAMES),
        bank.family_from_skills(HELD),
        storage=storage,
    )
    return tuple(
        [m.guid for m in result.moves if m.verb == verb]
        for verb in (bank.DEPOSIT, bank.WITHDRAW)
    )


class OneVisit(unittest.TestCase):
    def carried(self, **kw):
        return banked_row(11, BAG_SLOT, **{**ESSENCE, "count": 20, **kw})

    def banked(self, **kw):
        return banked_row(12, 40, **{**ESSENCE, "count": 5, **kw})

    def test_the_stack_it_would_join_stays_in_the_bank(self):
        rows = [self.carried(), self.banked()]
        self.assertEqual(([11], []), moves(rows, plan_leaves={12: WHY}))

    def test_the_next_visit_fetches_what_is_left_to_sell(self):
        rows = [self.banked()]
        self.assertEqual(([], [12]), moves(rows, plan_leaves={12: WHY}))

    def test_another_item_is_still_fetched(self):
        rows = [self.carried(), self.banked(entry=9012, name="Moss")]
        self.assertEqual(([11], [12]), moves(rows, plan_leaves={12: WHY}))

    def test_an_item_of_no_known_entry_joins_nothing(self):
        rows = [self.carried(entry=0), self.banked(entry=0)]
        self.assertEqual([12], moves(rows, plan_leaves={12: WHY})[1])

    def test_gear_and_recipes_do_not_stack_so_their_copies_still_come_out(self):
        for item_class in (4, 9):
            holding = bank.members_from_rows(
                [
                    self.carried(item_class=item_class, count=1),
                    self.banked(item_class=item_class, count=1),
                ],
                ["Ugga"],
            )[0]
            put_in = [
                bank.Move("Ugga", bank.DEPOSIT, 11, "Copy", 1, "kept"),
            ]
            left = bank._without_swaps(holding, put_in, None)
            self.assertEqual([12], [h.guid for h in left.banked], item_class)


if __name__ == "__main__":
    unittest.main()
