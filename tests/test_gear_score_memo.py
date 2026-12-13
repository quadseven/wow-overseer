"""Gear scoring values each piece once, not once per candidate (#3992).

On the dev realm on 2026-12-10 the campaign queue pass ran past 25 minutes
while the bridge's one core went to gear scoring: `stats_from_row`,
`parse_enchantments`, `spec_ids` and `score` were most of the samples. The
judges value every worn piece again for every candidate they weigh
(`wanted_by` runs `choose` per candidate and per member), so a family's gear
was scored thousands of times a pass. These tests hold a family-sized
fixture to a bound on the valuing work and on the time the step takes.
"""

from __future__ import annotations

import pathlib
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import armory  # noqa: E402
import equipscore  # noqa: E402
import gearscore  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parents[1]
BOOK = armory.ItemBook.load(str(HERE))

PROTECTION = "12666,12753,12764,12803,12804,12809,12818"
WARRIOR_SKILLS = "43,44,54,55,413,414,415,433,293"
STR, AGI, STA = 4, 3, 7
# inventory type -> the equipment slot it is worn in.
WORN_SLOTS = {1: 0, 3: 2, 5: 4, 6: 5, 7: 6, 8: 7, 9: 8, 10: 9, 16: 14, 2: 1}
MEMBERS = ("Ana", "Bo", "Cy", "Di", "Ed")
CARRIED_PER_MEMBER = 30


def piece(holder, guid, inv, *, slot=None, level=50, enchant=0, extra=0):
    entry = 20000 + guid
    return {
        "holder": holder,
        "equipment_slot": slot,
        "item_guid": guid,
        "entry": entry,
        "name": "Piece %d" % guid,
        "quality": 2,
        "item_level": level,
        "required_level": 40,
        "item_class": 4,
        "item_subclass": 4,
        "inventory_type": inv,
        "allowable_class": -1,
        "allowable_race": -1,
        "required_skill": 0,
        "required_skill_rank": 0,
        "required_spell": 0,
        "required_reputation": 0,
        "max_count": 0,
        "item_flags": 0,
        "armor": 300 + guid % 50,
        "block": 0,
        "dmg_min1": 0,
        "dmg_max1": 0,
        "delay": 0,
        "stat_type1": STR,
        "stat_value1": 5 + guid % 7 + extra,
        "stat_type2": STA,
        "stat_value2": 4 + guid % 5,
        "stat_type3": AGI,
        "stat_value3": guid % 3,
        "random_property_id": 0,
        "enchantments": ("%d 0 0 " % enchant) + "0 0 0 " * 11,
    }


def family():
    """Member rows, and each member's worn and carried rows."""
    members, gear = [], []
    guid = 1
    for name in MEMBERS:
        members.append(
            {
                "name": name,
                "class_id": 1,
                "level": 60,
                "race": 1,
                "talent_spells": PROTECTION,
                "target_tree": "",
                "skills": WARRIOR_SKILLS,
            }
        )
        for inv, slot in WORN_SLOTS.items():
            gear.append(piece(name, guid, inv, slot=slot, enchant=1043))
            guid += 1
        kinds = list(WORN_SLOTS)
        for n in range(CARRIED_PER_MEMBER):
            gear.append(
                piece(
                    name,
                    guid,
                    kinds[n % len(kinds)],
                    level=45 + n % 15,
                    extra=30 * (n % 4 == 0),
                )
            )
            guid += 1
    return members, gear


def judge(members, gear):
    """The step's gear work: the family's plan, then each carried piece
    asked of every member, the way the item plan asks `wanted_by`."""
    worn = [r for r in gear if r["equipment_slot"] is not None]
    names = [m["name"] for m in members]
    plan = equipscore.plan((), members, gear, names, book=BOOK)
    wanted = {
        r["item_guid"]: equipscore.wanted_by(r, members, worn, BOOK)
        for r in gear
        if r["equipment_slot"] is None
    }
    return plan, wanted


def clear_memos():
    for memo in (
        equipscore._VALUES,
        equipscore._DRIVE_SCORES,
        gearscore._ROW_STATS,
        gearscore._SCORES,
    ):
        memo.clear()


class EachPieceIsValuedOnce(unittest.TestCase):
    def setUp(self):
        clear_memos()
        self.members, self.gear = family()

    def test_a_piece_is_valued_once_per_member_and_hand(self):
        real = equipscore._value
        with mock.patch.object(equipscore, "_value", side_effect=real) as valued:
            judge(self.members, self.gear)
            judge(self.members, self.gear)
        # Every (piece, member, hand) at most once over two whole passes: 800
        # valuations here. Before #3992 each worn piece was valued again for
        # every candidate, 18410 times, six times this bound.
        hands = 3
        bound = len(self.gear) * len(MEMBERS) * hands
        self.assertLess(valued.call_count, bound)
        # The second pass computes nothing new.
        calls_after_first = valued.call_count
        judge(self.members, self.gear)
        self.assertEqual(valued.call_count, calls_after_first)

    def test_template_stats_are_read_once_per_distinct_template(self):
        real = gearscore._stats_from_row
        with mock.patch.object(gearscore, "_stats_from_row", side_effect=real) as read:
            judge(self.members, self.gear)
        self.assertLessEqual(read.call_count, len(self.gear))

    def test_the_answers_are_the_unkept_answers(self):
        plan, wanted = judge(self.members, self.gear)
        clear_memos()
        with mock.patch.object(
            gearscore.BoundedMemo, "get", lambda self, key, compute: compute()
        ):
            bare_plan, bare_wanted = judge(self.members, self.gear)
        self.assertEqual(plan, bare_plan)
        self.assertEqual(wanted, bare_wanted)
        self.assertTrue(any(wanted.values()))

    def test_the_step_takes_under_a_second(self):
        started = time.perf_counter()
        for _ in range(3):
            judge(self.members, self.gear)
        # Three passes of a five-member family: 1.2 s before #3992 on a
        # laptop core, 0.12 s with the memo.
        self.assertLess(time.perf_counter() - started, 1.0)


class TheMemoKeysOnEveryInput(unittest.TestCase):
    def setUp(self):
        clear_memos()

    def test_a_changed_column_is_valued_again(self):
        members, gear = family()
        wearer = equipscore.wearer_from_row(members[0])
        row = gear[0]
        before = equipscore.value(row, wearer, "", BOOK)
        stronger = dict(row, stat_value1=row["stat_value1"] + 40)
        self.assertGreater(equipscore.value(stronger, wearer, "", BOOK), before)
        self.assertEqual(equipscore.value(row, wearer, "", BOOK), before)

    def test_another_enchant_is_valued_again(self):
        members, gear = family()
        wearer = equipscore.wearer_from_row(members[0])
        bare = dict(gear[0], enchantments="")
        enchanted = gear[0]
        self.assertNotEqual(
            equipscore.value(bare, wearer, "", BOOK),
            equipscore.value(enchanted, wearer, "", BOOK),
        )

    def test_a_row_with_an_unhashable_value_is_still_valued(self):
        members, gear = family()
        wearer = equipscore.wearer_from_row(members[0])
        row = dict(gear[0], extra=[1, 2])
        self.assertEqual(
            equipscore.value(row, wearer, "", BOOK),
            equipscore.value(gear[0], wearer, "", BOOK),
        )

    def test_the_memo_forgets_when_full(self):
        memo = gearscore.BoundedMemo(2)
        for n in range(3):
            memo.get(n, lambda n=n: n * 10)
        self.assertEqual(len(memo), 1)
        self.assertEqual(memo.get(2, lambda: -1), 20)

    def test_spec_ids_is_a_fresh_list_each_call(self):
        ids = gearscore.spec_ids()
        ids.append("not-a-spec")
        self.assertNotIn("not-a-spec", gearscore.spec_ids())

    def test_parse_enchantments_is_a_fresh_list_each_call(self):
        text = "1043 0 0 " + "0 0 0 " * 11
        ids = armory.parse_enchantments(text)
        ids[0] = 0
        self.assertEqual(armory.parse_enchantments(text)[0], 1043)


def weapon(guid, inv, *, slot=None):
    row = piece("Ana", guid, inv, slot=slot)
    row.update(
        item_class=2,
        item_subclass=7,
        delay=2600,
        dmg_min1=40 + guid % 9,
        dmg_max1=80 + guid % 11,
        armor=0,
    )
    return row


def big_bags():
    """A wearer, its worn pieces, and bags the routing pass hands `choose`:
    the member's own pieces plus every pooled piece of the family."""
    members, gear = family()
    wearer = equipscore.wearer_from_row(members[0])
    worn = [r for r in gear if r["holder"] == "Ana" and r["equipment_slot"] is not None]
    worn.append(weapon(9000, 13, slot=15))
    carried = [r for r in gear if r["equipment_slot"] is None]
    carried += [weapon(9100 + n, 13) for n in range(40)]
    carried += [dict(piece("Ana", 9200 + n, 14), item_subclass=6) for n in range(20)]
    return wearer, worn, carried


class TheChooserWalksEachPieceOnce(unittest.TestCase):
    def setUp(self):
        clear_memos()

    def test_each_hand_piece_is_valued_once_not_once_per_set(self):
        wearer, worn, carried = big_bags()
        hands = [r for r in carried + worn if r["inventory_type"] in (13, 14)]
        with (
            mock.patch.object(
                equipscore, "_main_value", side_effect=equipscore._main_value
            ) as main,
            mock.patch.object(
                equipscore, "_off_value", side_effect=equipscore._off_value
            ) as off,
        ):
            equipscore.choose(wearer, worn, carried, BOOK)
        # Before #3992 every main beside every off-hand piece valued both
        # again: about 41 * 62 sets, 2600 calls each. Now each once, plus the
        # worn set.
        self.assertLessEqual(main.call_count + off.call_count, 2 * len(hands) + 2)

    def test_a_single_slot_reads_its_rows_once(self):
        wearer, worn, carried = big_bags()

        class Counted(dict):
            asked = 0

            def get(self, *args):
                Counted.asked += 1
                return super().get(*args)

        with mock.patch.object(equipscore, "SINGLE", Counted(equipscore.SINGLE)):
            equipscore._singles(wearer, worn, carried, BOOK)
        # One look per carried row, not one per row per slot group (12 groups).
        self.assertLessEqual(Counted.asked, len(carried) + len(equipscore.SINGLE))

    def test_the_choice_is_unchanged(self):
        wearer, worn, carried = big_bags()
        picks = equipscore.choose(wearer, worn, carried, BOOK)
        self.assertTrue(picks)
        pool = equipscore._hand_pool(wearer, worn[-1], None, carried)
        shield = wearer.shield_tank and any(
            equipscore._inv(r) == equipscore.SHIELD for r in pool.offs
        )
        # The sets as they were built before: each valued by _set_value.
        old_sets = (
            []
            if shield
            else [
                ((r, None), equipscore._main_value(r, wearer, BOOK)) for r in pool.twos
            ]
        )
        old_sets += [
            ((m, o), equipscore._set_value(m, o, wearer, BOOK))
            for m in pool.mains + [None]
            for o in pool.offs + [None]
            if equipscore._set_allowed(m, o, pool, shield)
        ]
        new_sets = equipscore._hand_sets(wearer, pool, BOOK)
        self.assertGreater(len(new_sets), 40)
        self.assertEqual(
            [(id(m), id(o), v) for (m, o), v in old_sets],
            [(id(m), id(o), v) for (m, o), v in new_sets],
        )

    def test_choose_over_big_bags_is_quick(self):
        wearer, worn, carried = big_bags()
        started = time.perf_counter()
        for _ in range(20):
            equipscore.choose(wearer, worn, carried, BOOK)
        self.assertLess(time.perf_counter() - started, 1.0)


if __name__ == "__main__":
    unittest.main()
