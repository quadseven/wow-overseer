"""Tests for stand-still family alchemy brewing (wow-overseer#2410 Slice 1)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import alchbrew
import craft
import craft_rhythm
import raidsupply


def _alchemist(**overrides) -> alchbrew.Candidate:
    base = dict(
        name="Uzza",
        family="Zug",
        online=True,
        alive=True,
        in_combat=False,
        moving=False,
        casting=False,
        trading=False,
        at_counter=False,
        called_for_raid=False,
        map_id=1,
        job="quest",
        travel_npc="",
        skill_value=70,
        skill_max=150,
        known_spells=frozenset({2330, 2337}),
        bags={2447: 5, 765: 18, 3371: 12},  # Peacebloom, Silverleaf, Empty Vial
        partial_stacks=frozenset(),
        free_slots=12,
        open_alchbrew=False,
        last_applied_age=None,
        last_refused_age=None,
    )
    base.update(overrides)
    return alchbrew.Candidate(**base)


class TestAlchBrewDecision(unittest.TestCase):
    def test_brews_current_ladder_recipe_when_standing_still(self):
        c = _alchemist()
        d = alchbrew.decide(c)
        self.assertEqual(d.spell_id, 2330)
        self.assertEqual(d.recipe_name, "Minor Healing Potion")
        self.assertEqual(d.output_entry, 118)
        self.assertEqual(d.skip_reason, "")

    def test_bolt_fed_brews_minor_healing_for_lesser_healing_when_short(self):
        # Ugga at 93 is on Lesser Healing Potion (2337), which eats Minor
        # Healing Potion (118) + Briarthorn (2450). With 0 Minor Healing
        # Potion but Peacebloom + Silverleaf + Empty Vial, brew 2330 first.
        c = _alchemist(
            name="Ugga",
            family="Grug",
            skill_value=93,
            skill_max=150,
            known_spells=frozenset({2330, 2337}),
            bags={2447: 4, 765: 7, 3371: 16, 2450: 3},
        )
        d = alchbrew.decide(c)
        self.assertEqual(d.spell_id, 2330)
        self.assertEqual(d.output_entry, 118)

    def test_bolt_fed_brews_lesser_healing_when_minor_and_briarthorn_held(self):
        c = _alchemist(
            name="Ugga",
            family="Grug",
            skill_value=93,
            skill_max=150,
            known_spells=frozenset({2330, 2337}),
            bags={118: 2, 2450: 3},
        )
        d = alchbrew.decide(c)
        self.assertEqual(d.spell_id, 2337)
        self.assertEqual(d.output_entry, 858)

    # Condition (1): never start while casting, trading, walking, waiting at a
    # counter, called for a raid, in combat, dead, offline, or in a run.
    def test_condition_1_blocks_busy_or_unsafe_states(self):
        cases = [
            {"online": False},
            {"alive": False},
            {"in_combat": True},
            {"moving": True},
            {"casting": True},
            {"trading": True},
            {"at_counter": True},
            {"called_for_raid": True},
            {"travel_npc": "Kor'geld"},
            {"job": "raid:ubrs"},
            {"job": "town run"},
            {"job": "train"},
            {"job": "craft"},
            {"map_id": 229},  # inside an instance
        ]
        for kw in cases:
            with self.subTest(**kw):
                d = alchbrew.decide(_alchemist(**kw))
                self.assertEqual(d.spell_id, 0)
                self.assertTrue(d.skip_reason)

    def test_dungeon_job_allowed_on_open_map_blocked_inside_instance(self):
        d = alchbrew.decide(_alchemist(job="dungeon:brd", map_id=1))
        self.assertEqual(d.spell_id, 2330)
        d_in = alchbrew.decide(_alchemist(job="dungeon:brd", map_id=230))
        self.assertEqual(d_in.spell_id, 0)

    # Condition (2): no new potion that fills the bags: only a kind whose
    # stack it already holds (with room) or that leaves 8 free slots.
    def test_condition_2_requires_8_free_slots_left_for_new_stack(self):
        # 8 free slots -> a new stack would leave 7 (< 8): blocked.
        d = alchbrew.decide(_alchemist(free_slots=8, partial_stacks=frozenset()))
        self.assertEqual(d.spell_id, 0)
        self.assertIn("free", d.skip_reason)

        # 9 free slots -> a new stack leaves 8: allowed.
        d = alchbrew.decide(_alchemist(free_slots=9, partial_stacks=frozenset()))
        self.assertEqual(d.spell_id, 2330)

        # Unread free_slots (None) -> fail closed.
        d = alchbrew.decide(_alchemist(free_slots=None, partial_stacks=frozenset()))
        self.assertEqual(d.spell_id, 0)

    def test_condition_2_allows_existing_partial_stack_even_with_low_free_slots(self):
        # Already holds a partial stack of Minor Healing Potion (118), so
        # brewing uses 0 new bag slots.
        d = alchbrew.decide(_alchemist(free_slots=2, partial_stacks=frozenset({118})))
        self.assertEqual(d.spell_id, 2330)

        # Holding a partial stack of some OTHER potion does not help 118.
        d = alchbrew.decide(_alchemist(free_slots=2, partial_stacks=frozenset({858})))
        self.assertEqual(d.spell_id, 0)

    # Condition (3): one cast row open at a time, a real cooldown, and a
    # refusal counts.
    def test_condition_3_open_row_cooldown_and_refusal(self):
        d = alchbrew.decide(_alchemist(open_alchbrew=True))
        self.assertEqual(d.spell_id, 0)
        self.assertIn("open", d.skip_reason)

        d = alchbrew.decide(_alchemist(last_applied_age=5.0))
        self.assertEqual(d.spell_id, 0)
        self.assertIn("cooling", d.skip_reason)

        d = alchbrew.decide(
            _alchemist(last_applied_age=alchbrew.COOLDOWN_SECONDS + 1.0)
        )
        self.assertEqual(d.spell_id, 2330)

        d = alchbrew.decide(_alchemist(last_refused_age=60.0))
        self.assertEqual(d.spell_id, 0)
        self.assertIn("refusal", d.skip_reason)

        d = alchbrew.decide(
            _alchemist(last_refused_age=alchbrew.REFUSAL_COOLDOWN_SECONDS + 1.0)
        )
        self.assertEqual(d.spell_id, 2330)

    # Condition (4): raid herbs (Dreamfoil, Icecap, Golden Sansam, Mountain
    # Silversage, Black Lotus) are never spent on skill.
    def test_condition_4_never_spends_raid_herbs(self):
        self.assertEqual(
            alchbrew.RAID_HERBS,
            frozenset(
                {
                    raidsupply.DREAMFOIL,
                    raidsupply.ICECAP,
                    raidsupply.GOLDEN_SANSAM,
                    raidsupply.MOUNTAIN_SILVERSAGE,
                    raidsupply.BLACK_LOTUS,
                }
            ),
        )
        # Major Healing Potion (17556, 275..300) uses Golden Sansam + Mountain
        # Silversage: must NEVER be cast for skill.
        c = _alchemist(
            skill_value=280,
            skill_max=300,
            known_spells=frozenset({17556}),
            bags={
                raidsupply.GOLDEN_SANSAM: 10,
                raidsupply.MOUNTAIN_SILVERSAGE: 10,
                8925: 10,  # Crystal Vial
            },
        )
        d = alchbrew.decide(c)
        self.assertEqual(d.spell_id, 0)
        self.assertIn("raid herb", d.skip_reason)

    # Condition (5): at rank cap (e.g. 150/150 or 225/225), stop brewing so
    # learnaim / profloop visits the trainer for the next rank.
    def test_condition_5_stops_at_rank_cap_and_at_300(self):
        for val, mx in ((150, 150), (225, 225), (300, 300), (0, 0)):
            with self.subTest(val=val, mx=mx):
                d = alchbrew.decide(_alchemist(skill_value=val, skill_max=mx))
                self.assertEqual(d.spell_id, 0)
                self.assertTrue(d.skip_reason)

    def test_missing_reagents_or_unknown_recipe_skips(self):
        # 0 Peacebloom -> skip
        d = alchbrew.decide(_alchemist(bags={765: 18, 3371: 12}))
        self.assertEqual(d.spell_id, 0)
        # Spell 2330 (Minor Healing Potion) counts as known with Alchemy even
        # when absent from character_spell.
        d = alchbrew.decide(_alchemist(known_spells=frozenset()))
        self.assertEqual(d.spell_id, 2330)
        # A trained recipe (e.g. 2337 Lesser Healing Potion) still requires
        # being known in character_spell.
        d = alchbrew.decide(
            _alchemist(
                skill_value=93,
                known_spells=frozenset(),
                bags={118: 2, 2450: 3},
            )
        )
        self.assertEqual(d.spell_id, 0)

    def test_every_alchemy_ladder_recipe_has_output_entry(self):
        for recipe in craft.RECIPES[craft.SKILL_IDS["alchemy"]]:
            self.assertIn(
                recipe.spell_id,
                alchbrew.RECIPE_OUTPUTS,
                f"missing output entry for {recipe.spell_id} {recipe.name}",
            )
            self.assertIn(
                recipe.spell_id,
                craft_rhythm.GATHERED,
                f"missing GATHERED entry for {recipe.spell_id}",
            )


class TestAlchBrewStillnessTracker(unittest.TestCase):
    def test_requires_two_matching_samples_to_confirm_still(self):
        tracker = alchbrew.StillnessTracker()
        # First sample -> not confirmed still yet (fail closed).
        self.assertTrue(tracker.is_moving("Uzza", 1, 100.0, 200.0))
        # Second sample at same spot -> standing still.
        self.assertFalse(tracker.is_moving("Uzza", 1, 100.2, 200.1))
        # Moved > 1 yard -> moving again.
        self.assertTrue(tracker.is_moving("Uzza", 1, 105.0, 200.1))
        # Stopped at new spot -> still again on next sample.
        self.assertFalse(tracker.is_moving("Uzza", 1, 105.0, 200.1))


class TestBridgeAlchBrewPass(unittest.TestCase):
    def test_bridge_writes_single_cast_row_for_eligible_alchemist(self):
        from test_class_reagents import _load_bridge

        bridge = _load_bridge()

        c = _alchemist()
        written = []

        def fake_insert(holder, row):
            written.append((holder, row))
            return 9001

        with (
            patch.object(bridge, "_alch_brew_candidates", return_value=[c]),
            patch.object(bridge, "_insert_corps_row", side_effect=fake_insert),
        ):
            count = bridge._alch_brew_once()

        self.assertEqual(count, 1)
        self.assertEqual(len(written), 1)
        holder, row = written[0]
        self.assertEqual(holder, "Uzza")
        self.assertEqual(row.kind, "cast")
        self.assertEqual(row.command, "2330")
        self.assertEqual(row.source, alchbrew.SOURCE)

    def test_bridge_skips_when_decide_skips(self):
        from test_class_reagents import _load_bridge

        bridge = _load_bridge()

        c = _alchemist(in_combat=True)
        with (
            patch.object(bridge, "_alch_brew_candidates", return_value=[c]),
            patch.object(bridge, "_insert_corps_row") as mock_insert,
        ):
            count = bridge._alch_brew_once()

        self.assertEqual(count, 0)
        mock_insert.assert_not_called()

    def test_bridge_alch_brew_once_is_sync_for_to_thread(self):
        import inspect

        from test_class_reagents import _load_bridge

        bridge = _load_bridge()
        self.assertFalse(inspect.iscoroutinefunction(bridge._alch_brew_once))
        self.assertTrue(inspect.iscoroutinefunction(bridge.Bridge._alch_brew_loop))


if __name__ == "__main__":
    unittest.main()
