"""A warlock's stones and a mage's mana gems stay with their maker: destroyed
for room, each is made again within minutes and the slot is never gained."""

import unittest

import itemplan
from itemplan import DESTROY, KEEP_CARRY, Context
from test_itemplan import decide, member, stack

WARLOCK, MAGE = itemplan.WARLOCK, itemplan.MAGE

# (entry, name, item class, required level, bind), as the world has them.
HEALTH = (9421, "Major Healthstone", 0, 48, 1)
OLD_HEALTH = (5510, "Greater Healthstone", 0, 36, 1)
SOUL = (16896, "Major Soulstone", 0, 0, 1)
SPELL = (41193, "Major Spellstone", 0, 0, 1)
RUBY = (8008, "Mana Ruby", 0, 58, 1)
AGATE = (5514, "Mana Agate", 4, 28, 1)


def item(row, **kw):
    entry, name, item_class, req, bind = row
    return stack(
        entry=entry, name=name, item_class=item_class, req_level=req, bind=bind,
        soulbound=True, **kw,
    )  # fmt: skip


class SpellMade(unittest.TestCase):
    def routes(self, rows, cls, slots=2):
        """name -> the route of each item, in bags with no room to spare."""
        stacks = [item(row) for row in rows]
        junk = [stack(entry=900 + n, name="Junk %d" % n) for n in range(4)]
        me = member(level=60, cls=cls, carried_slots=slots, bank_slots=0)
        by_key, _plan = decide([*stacks, *junk], [me], Context(fire_gear=frozenset()))
        self.assertIn(DESTROY, {by_key[j.key].route for j in junk})
        return {s.name: by_key[s.key].route for s in stacks}

    def test_the_maker_keeps_one_of_each_kind_in_full_bags(self):
        for rows, cls in (((HEALTH, SOUL, SPELL), WARLOCK), ((RUBY, AGATE), MAGE)):
            with self.subTest(cls=cls):
                got = self.routes(rows, cls)
                self.assertEqual(set(got.values()), {KEEP_CARRY})

    def test_the_best_of_a_kind_is_the_one_kept(self):
        got = self.routes((OLD_HEALTH, HEALTH), WARLOCK)
        self.assertEqual(
            got, {"Major Healthstone": KEEP_CARRY, "Greater Healthstone": DESTROY}
        )

    def test_a_glyph_of_a_stone_is_no_stone(self):
        """It asks a higher level than a soulstone, so as a stone it would be
        the better one and the soulstone the spare."""
        glyph = (42470, "Glyph of Soulstone", 16, 18, 1)
        self.assertEqual(
            self.routes((SOUL, glyph), WARLOCK)["Major Soulstone"], KEEP_CARRY
        )
        self.assertEqual(itemplan._spell_made_kind(item(glyph), WARLOCK), "")

    def test_another_class_and_another_item_go_the_way_they_went(self):
        self.assertEqual(
            self.routes((HEALTH,), itemplan.ROGUE), {"Major Healthstone": DESTROY}
        )
        whetstone = (1, "Old Whetstone", 0, 0, 1)
        self.assertEqual(self.routes((whetstone,), WARLOCK), {"Old Whetstone": DESTROY})


if __name__ == "__main__":
    unittest.main()
