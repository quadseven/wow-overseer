"""Focused tests for the recipe_useless_for_family helpers (#3880).

The #3731 behaviour itself stays covered unchanged by
tests/test_bag_floor_vendor_sales.py; these tests pin the fail-closed edges
of each helper the complexity split (#3880) moved the branching into.
"""

from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bag_pressure  # noqa: E402


def _recipe(**extra):
    row = {
        "item_class": bag_pressure.RECIPE_CLASS,
        "taught_spell": 44001,
        "spellid_2": 0,
        "required_skill": 197,
    }
    row.update(extra)
    return row


class TaughtSpellRead(unittest.TestCase):
    def test_teaches_from_taught_spell(self):
        self.assertEqual(bag_pressure._recipe_taught_spell(_recipe()), 44001)

    def test_falls_back_to_spellid_2(self):
        row = _recipe(taught_spell=None, spellid_2=45555)
        self.assertEqual(bag_pressure._recipe_taught_spell(row), 45555)

    def test_junk_or_missing_spell_reads_zero(self):
        self.assertEqual(
            bag_pressure._recipe_taught_spell(_recipe(taught_spell="x")), 0
        )
        self.assertEqual(
            bag_pressure._recipe_taught_spell(_recipe(taught_spell=None)), 0
        )


class RequiredSkillRead(unittest.TestCase):
    def test_reads_the_needed_skill(self):
        self.assertEqual(bag_pressure._recipe_required_skill(_recipe()), 197)

    def test_junk_or_missing_skill_reads_zero(self):
        self.assertEqual(
            bag_pressure._recipe_required_skill(_recipe(required_skill="x")), 0
        )
        self.assertEqual(
            bag_pressure._recipe_required_skill(_recipe(required_skill=None)), 0
        )


class HolderKnownCheck(unittest.TestCase):
    def test_known_spell_is_true(self):
        self.assertTrue(bag_pressure._recipe_known_by_holder(_recipe(), {44001, 1}))

    def test_unknown_spell_is_false(self):
        self.assertFalse(bag_pressure._recipe_known_by_holder(_recipe(), {44002}))

    def test_recipe_without_a_taught_spell_is_false(self):
        row = _recipe(taught_spell=None)
        self.assertFalse(bag_pressure._recipe_known_by_holder(row, {44001}))

    def test_none_entries_in_known_spells_are_ignored(self):
        self.assertTrue(
            bag_pressure._recipe_known_by_holder(_recipe(), [None, 44001, None])
        )
        self.assertFalse(bag_pressure._recipe_known_by_holder(_recipe(), [None]))


class FamilyMemberLearns(unittest.TestCase):
    def test_dict_map_with_a_positive_rank_is_true(self):
        self.assertTrue(bag_pressure._family_member_learns(197, {"Trog": {197: 1}}))

    def test_dict_map_with_zero_or_missing_rank_is_false(self):
        self.assertFalse(bag_pressure._family_member_learns(197, {"Trog": {197: 0}}))
        self.assertFalse(bag_pressure._family_member_learns(197, {"Trog": {164: 200}}))

    def test_dict_map_reads_a_string_rank(self):
        self.assertTrue(bag_pressure._family_member_learns(197, {"Trog": {197: "200"}}))

    def test_non_dict_map_holding_the_skill_is_true(self):
        self.assertTrue(bag_pressure._family_member_learns(197, {"Trog": {164, 197}}))

    def test_empty_or_missing_non_dict_map_is_false(self):
        self.assertFalse(bag_pressure._family_member_learns(197, {"Trog": set()}))
        self.assertFalse(bag_pressure._family_member_learns(197, {"Trog": {164}}))


class UnlearnableByFamily(unittest.TestCase):
    def test_no_member_holds_the_skill_is_true(self):
        row = _recipe(required_skill=202)
        self.assertTrue(
            bag_pressure._recipe_unlearnable_by_family(
                row, {"Trog": {197: 200}, "Tug": {164: 225}}
            )
        )

    def test_a_member_holding_the_skill_is_false(self):
        self.assertFalse(
            bag_pressure._recipe_unlearnable_by_family(_recipe(), {"Trog": {197: 200}})
        )

    def test_recipe_without_a_required_skill_is_false(self):
        row = _recipe(required_skill=0)
        self.assertFalse(
            bag_pressure._recipe_unlearnable_by_family(row, {"Trog": {164: 200}})
        )

    def test_fail_closed_without_observed_skills(self):
        row = _recipe(required_skill=202)
        self.assertFalse(bag_pressure._recipe_unlearnable_by_family(row, None))
        self.assertFalse(bag_pressure._recipe_unlearnable_by_family(row, {}))
        self.assertFalse(
            bag_pressure._recipe_unlearnable_by_family(row, {"Trog": {}, "Tug": {}})
        )


class OrchestrationEquivalence(unittest.TestCase):
    def test_non_recipe_row_is_false(self):
        row = _recipe(item_class=4)
        self.assertFalse(
            bag_pressure.recipe_useless_for_family(row, holder_known_spells={44001})
        )
        self.assertFalse(bag_pressure.recipe_useless_for_family(row))

    def test_known_through_the_spellid_2_fallback_is_true(self):
        row = _recipe(taught_spell=None, spellid_2=45555)
        self.assertTrue(
            bag_pressure.recipe_useless_for_family(row, holder_known_spells={45555})
        )

    def test_unlearnable_row_is_true_at_the_top(self):
        row = _recipe(required_skill=202, taught_spell=44003)
        self.assertTrue(
            bag_pressure.recipe_useless_for_family(
                row, family_skills={"Trog": {197: 200}}
            )
        )


if __name__ == "__main__":
    unittest.main()
