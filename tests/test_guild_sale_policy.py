"""The guild members' sale plans only what the loot policy lets go (#1592).

Since the one guild loot policy went in front of every sell row (#2723,
2026-11-16), a `sell` row is written only for a gray or a common item no guild
rule claims (lootpolicy.decide), and the first row it refuses ends the step.
The quester sale was fixed for this in #3530. The guild members' sale paths
(the make-room step, the full bag sale, the raid seat's item plan sale and the
counter walks before a purchase) still planned the priciest stacks first, an
uncommon gem or a green piece, so on the dev realm in the 71 hours to
2026-12-01 15:40Z their make-room, sale and seat sale walks arrived 630 times
and wrote 4 sell rows, while 362 of 564 planned steps were followed within
three minutes by a "kept ... no vendor sale" line for the same member.

Fixtures are the live shapes (item class and quality only): a member at 0 free
slots carrying an uncommon gem, a green piece, white cloth and a gray piece.
"""

import unittest
from unittest import mock

import guildjobs
from test_questers_sell import (
    ARMOR,
    CHEST,
    TRADE_GOODS,
    item_facts,
    stack,
)
from test_member_income import bonk

GEM_CLASS, CLOTH_SUBCLASS = 3, 5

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
GRAY = stack(23, 603, ARMOR, quality=0, price=7)

BAGS = (GEM, GREEN, CLOTH, GRAY)
LETS_GO = frozenset({CLOTH.guid, GRAY.guid})


def tight(**over):
    base = dict(carried=BAGS, free_slots=0, reserved=frozenset(), bag_slots=16)
    base.update(over)
    return bonk(**base)


def rows(step):
    return [r.command for r in step.rows if r.kind == "sell"]


class VendorStacksPlansOnlyWhatThePolicyLetsGo(unittest.TestCase):
    def test_without_the_pass_policy_nothing_changes(self):
        names = {c.guid for c in guildjobs.vendor_stacks(tight(), None)}
        self.assertIn(GEM.guid, names)

    def test_the_gem_and_the_green_piece_are_left_out(self):
        with guildjobs.sale_policy({"Bonk": LETS_GO}):
            got = [c.guid for c in guildjobs.vendor_stacks(tight(), None)]
        self.assertEqual(got, [CLOTH.guid, GRAY.guid])

    def test_the_policy_is_asked_before_the_sale_limit(self):
        dear = tuple(
            stack(100 + i, 800 + i, GEM_CLASS, quality=2, price=5000)
            for i in range(guildjobs.MAX_SALES + 2)
        )
        member = tight(carried=dear + (CLOTH,))
        with guildjobs.sale_policy({"Bonk": frozenset({CLOTH.guid})}):
            got = [c.guid for c in guildjobs.vendor_stacks(member, None)]
        self.assertEqual(got, [CLOTH.guid])

    def test_a_member_the_read_does_not_name_is_planned_as_before(self):
        with guildjobs.sale_policy({"Someone else": frozenset()}):
            got = {c.guid for c in guildjobs.vendor_stacks(tight(), None)}
        self.assertIn(GEM.guid, got)

    def test_the_read_ends_with_the_plan(self):
        with guildjobs.sale_policy({"Bonk": frozenset()}):
            pass
        self.assertIn(
            GEM.guid, {c.guid for c in guildjobs.vendor_stacks(tight(), None)}
        )
        with self.assertRaises(RuntimeError):
            with guildjobs.sale_policy({"Bonk": frozenset()}):
                raise RuntimeError("plan failed")
        self.assertIn(
            GEM.guid, {c.guid for c in guildjobs.vendor_stacks(tight(), None)}
        )

    def test_plan_holds_the_read_for_its_own_run(self):
        seen = []

        def spy(members, **kw):
            seen.append(guildjobs.policy_allows(tight(), GEM))
            return "planned"

        with mock.patch.object(guildjobs, "_plan", spy):
            out = guildjobs.plan([tight()], sale_ok={"Bonk": LETS_GO})
        self.assertEqual((out, seen), ("planned", [False]))
        self.assertTrue(guildjobs.policy_allows(tight(), GEM))


class EveryMemberSalePathPlansASellableFirstRow(unittest.TestCase):
    def test_the_full_bag_sale_starts_with_the_white_goods(self):
        with guildjobs.sale_policy({"Bonk": LETS_GO}):
            step = guildjobs._sell_step(tight(), None, 600.0)
        self.assertEqual(rows(step), ["guid:22", "guid:23"])

    def test_a_full_bag_member_with_nothing_the_policy_lets_go_is_not_sent(self):
        with guildjobs.sale_policy({"Bonk": frozenset()}):
            self.assertIsNone(guildjobs._sell_step(tight(), None, 600.0))

    def test_the_make_room_sale_starts_with_the_white_goods(self):
        with guildjobs.sale_policy({"Bonk": LETS_GO}):
            step = guildjobs._room_sale(tight(), "Bonk makes room", None, None, 600.0)
        self.assertEqual(rows(step), ["guid:22", "guid:23"])

    def test_the_make_room_sale_of_materials_skips_a_stack_the_policy_keeps(self):
        # The lowest value stacks go first and the cut is `need`: a refused
        # gem must not be one of them.
        gem = stack(30, 610, GEM_CLASS, quality=2, price=50)
        cloth = stack(31, 611, TRADE_GOODS, subclass=CLOTH_SUBCLASS, price=60)
        member = tight(carried=(gem, cloth))
        with guildjobs.sale_policy({"Bonk": frozenset({cloth.guid})}):
            step = guildjobs._room_material_sale(member, "Bonk", None, None, 600.0, 1)
        self.assertEqual(rows(step), ["guid:31"])

    def test_the_counter_walk_before_a_purchase_sells_the_white_goods(self):
        with guildjobs.sale_policy({"Bonk": LETS_GO}):
            got = [r.command for r in guildjobs.junk_sales(tight(), None)]
        self.assertEqual(got, ["guid:22", "guid:23"])

    def test_the_seat_sale_plans_only_the_item_plan_sales_the_policy_lets_go(self):
        # A raid seat's item plan sells a green piece and white cloth; the
        # policy keeps the green piece (an upgrade for a guildmate).
        seat = tight(plan_sales=(GREEN, CLOTH), carried=(GREEN, CLOTH, GEM))
        with guildjobs.sale_policy({"Bonk": LETS_GO}):
            step = guildjobs._seat_sell_step(seat, None, 600.0)
        self.assertEqual(rows(step), ["guid:22"])

    def test_the_seat_sale_without_a_stack_the_policy_lets_go_is_not_sent(self):
        seat = tight(plan_sales=(GREEN,), carried=(GREEN,))
        with guildjobs.sale_policy({"Bonk": frozenset()}):
            self.assertIsNone(guildjobs._seat_sell_step(seat, None, 600.0))


class SaleCandidates(unittest.TestCase):
    def test_a_tight_member_is_asked_about_gray_and_common_stacks(self):
        got = {c.guid for c in guildjobs.sale_candidates(tight())}
        self.assertEqual(got, LETS_GO)

    def test_a_member_with_room_is_not_asked(self):
        roomy = tight(free_slots=12, bag_slots=16)
        self.assertEqual(guildjobs.sale_candidates(roomy), ())

    def test_unread_bags_are_not_asked(self):
        self.assertEqual(guildjobs.sale_candidates(tight(free_slots=None)), ())

    def test_the_seat_plan_sales_are_asked_whatever_their_quality(self):
        seat = tight(plan_sales=(GREEN,))
        self.assertIn(GREEN.guid, {c.guid for c in guildjobs.sale_candidates(seat)})


class TheBridgeReadsTheSamePolicyTheWriterAsks(unittest.TestCase):
    """Through the REAL loot policy over the live fact shapes."""

    def setUp(self):
        from test_questers_bridge import bridge

        self.bridge = bridge
        self.bridge._SALE_POLICY_READ.clear()
        self.addCleanup(self.bridge._SALE_POLICY_READ.clear)
        self.reads = []

        def read(guids):
            self.reads.append(list(guids))
            return [item_facts(c) for c in BAGS if c.guid in set(guids)]

        patcher = mock.patch.multiple(
            bridge,
            _fetch_epic_facts=read,
            _guild_classes=lambda: frozenset({5}),
            _rare_wanted_by=lambda holder, item: (),
            _expected_auction_copper=lambda holder, item: None,
            _family_enchanters=lambda holder: {},
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_it_lists_the_stacks_a_sell_row_may_be_written_for(self):
        got = self.bridge._guild_sale_policy([tight()])
        self.assertEqual(got, {"Bonk": LETS_GO})

    def test_each_listed_stack_is_one_the_writer_lets_through(self):
        for c in BAGS:
            blocked = self.bridge._loot_policy_blocks("Bonk", "guid:%d" % c.guid)
            self.assertEqual(blocked is None, c.guid in LETS_GO, c.name)

    def test_the_facts_are_read_in_one_batch_and_reused(self):
        self.bridge._guild_sale_policy([tight()])
        self.bridge._guild_sale_policy([tight()])
        self.assertEqual(len(self.reads), 1)
        self.assertEqual(set(self.reads[0]), LETS_GO)

    def test_a_stack_whose_facts_are_missing_is_not_listed(self):
        with mock.patch.object(self.bridge, "_fetch_epic_facts", lambda guids: []):
            got = self.bridge._guild_sale_policy([tight()])
        self.assertEqual(got, {"Bonk": frozenset()})

    def test_a_member_with_room_is_left_out_of_the_read(self):
        self.assertEqual(self.bridge._guild_sale_policy([tight(free_slots=12)]), {})
        self.assertEqual(self.reads, [])

    def test_a_failed_read_raises_for_the_caller_to_plan_without_it(self):
        def broken(guids):
            raise OSError("db down")

        with mock.patch.object(self.bridge, "_fetch_epic_facts", broken):
            with self.assertRaises(OSError):
                self.bridge._guild_sale_policy([tight()])


if __name__ == "__main__":
    unittest.main()
