"""Which bound gear a member with full bags may sell (boundgear.py, #1592)."""

import collections
import dataclasses
import json
import pathlib
import unittest
from unittest import mock

import armory
import bag_pressure
import boundgear
import equipscore
import guildjobs
import lootpolicy
import seatbags
import vendorsale
from test_guild_sale_policy import tight
from test_questers_sell import ARMOR, CHEST, item_facts, stack

PALADIN = 2
PLATE, CLOTH_ARMOR, SHIELD_SUB = 4, 1, 6
STAMINA, STRENGTH, INTELLECT, SPELL_POWER, DEFENSE = 7, 4, 5, 45, 12

RET = equipscore.Wearer(
    name="Bonk",
    class_id=PALADIN,
    level=60,
    race=1,
    spec="paladin-retribution",
    role="melee",
    skills=frozenset({43, 44, 54, 55, 160, 413, 293, 433}),
)


def scored(guid, stats=(), slot=None, **over):
    row = dict(
        holder="Bonk",
        equipment_slot=slot,
        item_guid=guid,
        entry=guid,
        random_property_id=0,
        enchantments="",
        name="Piece %d" % guid,
        quality=2,
        item_level=50,
        required_level=45,
        item_class=ARMOR,
        item_subclass=PLATE,
        inventory_type=CHEST,
        allowable_class=-1,
        allowable_race=-1,
        required_skill=0,
        required_skill_rank=0,
        required_spell=0,
        required_reputation=0,
        max_count=0,
        item_flags=0,
        armor=400,
        block=0,
        fire_res=0,
        frost_res=0,
        nature_res=0,
        shadow_res=0,
        arcane_res=0,
        dmg_min1=0,
        dmg_max1=0,
        delay=0,
    )
    for n in range(1, 11):
        kind, amount = stats[n - 1] if n <= len(stats) else (0, 0)
        row["stat_type%d" % n], row["stat_value%d" % n] = kind, amount
    for n in range(1, 6):
        row["spellid_%d" % n] = row["spelltrigger_%d" % n] = 0
    row.update(over)
    return row


WORN = scored(1, ((STRENGTH, 30), (STAMINA, 20)), slot=4, item_level=65, quality=3)
WEAK = scored(2, ((STRENGTH, 5),))


def fact(row, **over):
    out = dict(
        item_guid=row["item_guid"],
        quality=row["quality"],
        item_class=row["item_class"],
        instance_flags=1,
        sell_price=9000,
        fire_res=row["fire_res"],
        itemset=0,
    )
    out.update(over)
    return out


def why(row, wearer=RET, worn=(WORN,), book=None, facts=None):
    gear = [*worn, row]
    kept = boundgear.kept([facts or fact(row)], wearer, gear, book)
    return kept.get(row["item_guid"], "")


class WhatStaysOut(unittest.TestCase):
    def test_a_green_piece_nobody_needs_may_go(self):
        self.assertEqual(why(WEAK), "")

    def test_a_piece_with_fire_resistance_stays(self):
        self.assertIn("fire", why(dict(WEAK, fire_res=5)))

    def test_a_piece_whose_suffix_names_fire_stays(self):
        book = armory.ItemBook({}, {}, {}, {}, {}, {}, {})
        book.properties[77] = ("of Fire Resistance", ())
        book.properties[78] = ("of the Whale", ())
        self.assertIn("fire", why(dict(WEAK, random_property_id=77), book=book))
        self.assertEqual(why(dict(WEAK, random_property_id=78), book=book), "")

    def test_a_suffix_nobody_can_read_stays(self):
        self.assertIn("could not be read", why(dict(WEAK, random_property_id=77)))

    def test_a_set_piece_stays(self):
        self.assertIn("set", why(WEAK, facts=fact(WEAK, itemset=209)))

    def test_an_unread_set_or_fire_fact_stays(self):
        for name in ("itemset", "fire_res"):
            with self.subTest(name):
                facts = fact(WEAK)
                del facts[name]
                self.assertIn("could not be read", why(WEAK, facts=facts))

    def test_an_unbound_piece_and_one_without_a_price_stay(self):
        self.assertTrue(why(WEAK, facts=fact(WEAK, instance_flags=0)))
        self.assertTrue(why(WEAK, facts=fact(WEAK, sell_price=0)))

    def test_an_epic_stays(self):
        self.assertTrue(why(dict(WEAK, quality=4)))

    def test_what_another_spec_would_wear_stays(self):
        healing = scored(3, ((INTELLECT, 30), (SPELL_POWER, 40)))
        self.assertIn("paladin-holy", why(healing))

    def test_only_the_best_piece_of_a_slot_stays_for_another_spec(self):
        best = scored(3, ((INTELLECT, 30), (SPELL_POWER, 40)))
        less = scored(4, ((INTELLECT, 29), (SPELL_POWER, 38)))
        kept = boundgear.kept([fact(best), fact(less)], RET, [WORN, best, less], None)
        self.assertEqual(set(kept), {3})

    def test_a_member_whose_spec_is_unread_keeps_everything(self):
        self.assertTrue(why(WEAK, wearer=None))
        self.assertTrue(why(WEAK, wearer=dataclasses.replace(RET, spec=None)))

    def test_a_piece_without_scored_facts_stays(self):
        kept = boundgear.kept([fact(WEAK)], RET, [WORN], None)
        self.assertIn("could not be read", kept[2])


class BluePieces(unittest.TestCase):
    def test_a_blue_piece_below_the_worn_one_may_go(self):
        self.assertEqual(why(dict(WEAK, quality=3)), "")

    def test_a_blue_piece_level_with_the_worn_one_stays(self):
        # No gain of a tenth, so no judge calls it an upgrade.
        same = scored(3, ((STRENGTH, 30), (STAMINA, 20)), quality=3)
        self.assertIn("not below", why(same))

    def test_a_green_piece_level_with_the_worn_one_may_go(self):
        same = scored(3, ((STRENGTH, 30), (STAMINA, 20)))
        self.assertEqual(why(same), "")

    def test_a_blue_piece_for_an_empty_slot_stays(self):
        with mock.patch.object(boundgear, "other_specs", lambda wearer: ()):
            self.assertIn("nothing worn", why(dict(WEAK, quality=3), worn=()))

    def test_a_blue_ring_must_be_below_both_worn_rings(self):
        ring = dict(inventory_type=11, item_subclass=0, armor=0)
        good = scored(5, ((STRENGTH, 20),), slot=10, **ring)
        poor = scored(6, ((STRENGTH, 5),), slot=11, **ring)
        between = scored(7, ((STRENGTH, 5),), quality=3, **ring)
        self.assertIn("not below", why(between, worn=(good, poor)))
        self.assertEqual(why(dict(between, stat_value1=1), worn=(good, poor)), "")


class TheMemberIsAskedAboutIt(unittest.TestCase):
    BOUND = stack(
        40,
        640,
        ARMOR,
        subclass=PLATE,
        quality=2,
        price=9000,
        item_level=40,
        required_level=35,
        inventory_type=CHEST,
        bound=True,
    )

    def asked(self, piece, **over):
        over.setdefault("plan_lets_go", frozenset({piece.guid}))
        member = tight(carried=(piece,), **over)
        return piece.guid in {c.guid for c in guildjobs.sale_candidates(member)}

    def test_a_bound_green_piece_the_plan_lets_go_is_asked_about(self):
        self.assertTrue(self.asked(self.BOUND))

    def test_a_piece_the_item_plan_keeps_is_not(self):
        self.assertFalse(self.asked(self.BOUND, plan_lets_go=frozenset()))

    def test_an_unbound_an_epic_and_an_unpriced_piece_are_not(self):
        for change in ({"bound": False}, {"quality": 4}, {"sell_price": 0}):
            with self.subTest(change):
                self.assertFalse(self.asked(dataclasses.replace(self.BOUND, **change)))

    def test_a_member_with_room_is_not_asked(self):
        self.assertFalse(self.asked(self.BOUND, free_slots=12, bag_slots=16))

    def test_no_read_of_the_policy_sells_no_bound_piece(self):
        member = tight(carried=(self.BOUND,))
        self.assertEqual(guildjobs.vendor_stacks(member, None), [])
        with guildjobs.sale_policy({"Bonk": frozenset({40})}):
            got = guildjobs.vendor_stacks(member, None)
        self.assertEqual([c.guid for c in got], [40])


class WhatTheItemPlanLetsGo(unittest.TestCase):
    @staticmethod
    def decision(route, options, skipped=(), stuck=False):
        return mock.Mock(route=route, options=options, skipped=skipped, stuck=stuck)

    def test_only_a_first_choice_to_sell_or_break_down_lets_go(self):
        bank, sell = seatbags.itemplan.BANK_PERSONAL, seatbags.itemplan.SELL_VENDOR
        broken = seatbags.itemplan.DISENCHANT
        full = "its share of gear %s" % seatbags.itemplan_vendor.SHARE_FULL
        for route, options, skipped, lets in (
            (sell, (sell,), (), True),
            (broken, (broken, sell), (), True),
            (bank, (bank, sell), (), False),
            (sell, (bank, sell), ("the bank has no room",), False),
            (sell, (bank, sell), (full,), True),
            (sell, (), (), True),
        ):
            with self.subTest(route=route, options=options, skipped=skipped):
                got = seatbags.lets_go(self.decision(route, options, skipped))
                self.assertIs(got, lets)

    def test_a_piece_the_full_bank_cannot_take_is_let_go(self):
        carry, bank = seatbags.itemplan.KEEP_CARRY, seatbags.itemplan.BANK_PERSONAL
        give = seatbags.itemplan.GIVE
        no_room = ("the carried bags are at their budget",)
        for options, stuck, lets in (
            ((bank,), True, True),
            ((bank,), False, False),
            ((carry,), True, False),
            ((give, bank), True, False),
        ):
            with self.subTest(options=options, stuck=stuck):
                got = seatbags.lets_go(self.decision(carry, options, no_room, stuck))
                self.assertIs(got, lets)

    def test_the_memo_and_the_member_carry_it(self):
        plan = seatbags.SeatPlan(lets_go={"Bonk": frozenset({40})})
        memo = seatbags.Memo()
        memo.keep(["Bonk"], plan, 0.0)
        merged = memo.merged(["Bonk"], seatbags.SeatPlan())
        (member,) = seatbags.attach([tight()], merged, (), 600.0)
        self.assertEqual(member.plan_lets_go, frozenset({40}))


class TheBridgeAsksBothRules(unittest.TestCase):
    def setUp(self):
        from test_questers_bridge import bridge

        self.bridge = bridge
        self.wanted_by = bridge._rare_wanted_by
        bridge._SALE_POLICY_READ.clear()
        self.addCleanup(bridge._SALE_POLICY_READ.clear)
        self.piece = TheMemberIsAskedAboutIt.BOUND
        self.row = scored(40, ((STRENGTH, 5),))
        self.facts = dict(
            item_facts(self.piece),
            instance_flags=1,
            holder_class=PALADIN,
            holder_level=60,
            fire_res=0,
            itemset=0,
        )
        patcher = mock.patch.multiple(
            bridge,
            _fetch_epic_facts=lambda guids: [self.facts],
            _guild_classes=lambda: frozenset({PALADIN}),
            _rare_wanted_by=lambda holder, item: (),
            _expected_auction_copper=lambda holder, item: None,
            _family_enchanters=lambda holder: {},
            _fetch_scored_gear=lambda names: [WORN, self.row],
            _sale_wearers=lambda names: {"Bonk": RET},
            _jev_item_book=lambda: None,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def read(self):
        member = tight(carried=(self.piece,), plan_lets_go=frozenset({40}))
        return self.bridge._guild_sale_policy([member])

    def test_a_bound_piece_both_rules_let_go_is_listed(self):
        self.assertEqual(self.read(), {"Bonk": frozenset({40})})

    def test_the_vetoes_hold_it(self):
        self.facts["itemset"] = 209
        self.assertEqual(self.read(), {"Bonk": frozenset()})

    def test_a_quest_that_names_it_holds_it(self):
        self.facts["quest_needed"] = 1
        self.assertEqual(self.read(), {"Bonk": frozenset()})

    def test_only_an_enchanter_who_holds_the_piece_keeps_it_from_the_sale(self):
        # A bound piece cannot be handed to another member's enchanter.
        self.facts.update(disenchant_id=1, disenchant_skill=200)
        for enchanters, sold in (({"Og": 300}, {40}), ({"Bonk": 300}, set())):
            with self.subTest(enchanters):
                self.bridge._SALE_POLICY_READ.clear()
                with mock.patch.object(
                    self.bridge, "_family_enchanters", return_value=enchanters
                ):
                    self.assertEqual(self.read(), {"Bonk": frozenset(sold)})

    def test_better_armor_a_member_never_put_on_is_not_sold(self):
        # A roster row without a tree gives the server no gear role, so it
        # dresses the member in nothing new (#2381). The role here comes from
        # the talents: a warrior in a leather chest keeps the better plate.
        who = dict(
            name="Bonk",
            class_id=1,
            level=60,
            race=1,
            talent_spells="12809",
            target_tree="",
            skills="43,44,54,55,160,172,413,293,433",
        )
        self.assertEqual(equipscore.wearer_from_row(who).spec, "warrior-protection")
        leather = scored(1, slot=4, item_subclass=2, armor=150, item_level=45)
        poor = dict(leather, item_guid=40, equipment_slot=None, armor=100)
        plate = scored(40, ((STAMINA, 12),), armor=500, item_level=52)
        self.facts.update(holder_class=1)
        for piece, sold in ((plate, set()), (poor, {40})):
            with self.subTest(armor=piece["armor"]):
                self.bridge._SALE_POLICY_READ.clear()
                with mock.patch.multiple(
                    self.bridge,
                    _rare_wanted_by=self.wanted_by,
                    _carried_copies=lambda holder, row: None,
                    _fetch_scored_gear=mock.Mock(return_value=[leather, piece]),
                    _guild_wearers=mock.Mock(return_value=([who], [leather])),
                    _sale_wearers=mock.Mock(
                        return_value={"Bonk": equipscore.wearer_from_row(who)}
                    ),
                ):
                    self.assertEqual(self.read(), {"Bonk": frozenset(sold)})
                    route = self.bridge._loot_route("Bonk", 40)
                self.assertEqual(
                    route, lootpolicy.VENDOR if sold else lootpolicy.UPGRADE
                )

    def test_the_facts_read_names_both_new_columns(self):
        for column in ("it.fire_res AS fire_res", "it.itemset AS itemset"):
            self.assertIn(column, self.bridge._EPIC_FACTS_SQL)


SAMPLE = pathlib.Path(__file__).parent / "fixtures" / "bound_gear_sample.json"
ROOT = pathlib.Path(armory.__file__).parent


def sample_verdicts(head, pieces, book) -> collections.Counter:
    """What becomes of one sampled member's bound pieces, by both sale rules."""
    head = dict(head)
    enchanting, resist = head.pop("enchanting"), set(head.pop("resist_slots"))
    head["skills"] = frozenset(head["skills"])
    wearer = equipscore.Wearer(name="Bonk", **head)
    gear = [dict(scored(0), armor=0, required_level=0, item_level=0) for _ in pieces]
    for row, piece in zip(gear, pieces, strict=True):
        row.update({"quality": 0, "item_subclass": 0, "inventory_type": 0}, **piece)
    worn = [r for r in gear if r["equipment_slot"] is not None]
    bags = [r for r in gear if r["equipment_slot"] is None]
    unsaid = dict.fromkeys(
        ("disenchant_id", "disenchant_skill", "itemset", "quest_needed", "bonding"), 0
    )
    facts = [
        {
            **unsaid,
            "sell_price": 0,
            **row,
            "subclass": row["item_subclass"],
            "instance_flags": 1,
            "holder_class": wearer.class_id,
            "holder_level": wearer.level,
        }
        for row in bags
    ]
    state = bag_pressure.member_characters(
        dict(
            name="Bonk",
            class_id=wearer.class_id,
            level=wearer.level,
            equipment_slot=r["equipment_slot"],
            inventory_type=r["inventory_type"],
            item_level=r["item_level"],
            resistance_only=int(r["equipment_slot"] in resist),
        )
        for r in worn
    )["Bonk"]
    judge = vendorsale.Judge(level=wearer.level, worn=state)
    carried = [
        guildjobs.Carried(
            guid=f["item_guid"],
            entry=f["entry"],
            item_class=f["item_class"],
            subclass=f["subclass"],
            quality=f["quality"],
            sell_price=f["sell_price"],
            item_level=f["item_level"],
            required_level=f["required_level"],
            inventory_type=f["inventory_type"],
            allowable_class=f["allowable_class"],
            bound=True,
        )
        for f in facts
    ]
    second = vendorsale.redundant_upgrades(carried, judge)
    kept = boundgear.kept(facts, wearer, gear, book)
    out: collections.Counter = collections.Counter()
    for fact, piece in zip(facts, carried, strict=True):
        route = lootpolicy.decide(
            fact,
            frozenset({wearer.class_id}),
            upgrade=lambda row: (
                tuple(e.name for e in equipscore.choose(wearer, worn, [row], book))
                and ("Bonk",)
            ),
            enchanters=lambda: {"Og": enchanting},
        ).route
        if route != lootpolicy.VENDOR:
            out["policy: %s" % route] += 1
        elif not (vendorsale.sells(piece, judge) or piece.guid in second):
            out["counter rule keeps it"] += 1
        elif piece.guid in kept:
            out["kept: %s" % kept[piece.guid].split(" as ")[0]] += 1
        else:
            out["may go"] += 1
    return out


class TheSampleFromTheRealm(unittest.TestCase):
    """The 91 bound pieces of eight members, with no name of a member in them."""

    def test_the_count_for_each_verdict(self):
        book = armory.ItemBook.load(str(ROOT))
        total: collections.Counter = collections.Counter()
        for member in json.loads(SAMPLE.read_text(encoding="utf-8")):
            total += sample_verdicts(member["member"], member["pieces"], book)
        self.assertEqual(
            dict(total),
            {
                "may go": 59,
                "counter rule keeps it": 10,
                "policy: UPGRADE": 5,
                "kept: the best for its holder": 9,
                "kept: a blue piece not below the worn one": 4,
                "kept: it is a set piece": 4,
            },
        )


if __name__ == "__main__":
    unittest.main()
