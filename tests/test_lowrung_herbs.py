"""Tests for #2410 Slice 2: low-rung herb feeds and Peacebloom-free alchemy fallback."""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import alchbrew
import gatheraim
import guildjobs
import lowrung


def _member(name, guild="Bonkers", level=60, skills=None, map_id=1, x=0.0, y=0.0):
    return guildjobs.Member(
        name=name,
        guild=guild,
        role=guildjobs.MAINTENANCE,
        level=level,
        skills=skills or {},
        map_id=map_id,
        x=x,
        y=y,
        eligible=True,
        online=True,
    )


class TestLowRungSlice2(unittest.TestCase):
    def test_single_trade_skinner_takes_leather_leaving_herbalist_for_peacebloom(self):
        # Bonkers scenario: Ruined Leather Scraps (52 short) beats Peacebloom
        # (15 short) by raw count. Lokkie holds BOTH Skinning + Herbalism,
        # Mellowmon and Barkskin hold Skinning only. Pure skinners must take
        # leather so Lokkie stays free to feed Peacebloom.
        members = [
            _member("Barkskin", skills={guildjobs.SKINNING: (300, 300)}),
            _member(
                "Lokkie",
                skills={
                    guildjobs.SKINNING: (300, 300),
                    guildjobs.HERBALISM: (75, 150),
                },
            ),
            _member("Mellowmon", skills={guildjobs.SKINNING: (300, 300)}),
        ]
        starved = {"Bonkers": {2934: 52, 2447: 15}}  # Ruined Leather, Peacebloom
        room = {"Bonkers": lowrung.Room(vault=10)}
        feeds = lowrung.plan(members, starved, room=room)
        self.assertEqual(feeds["Barkskin"].entry, 2934)
        self.assertEqual(feeds["Mellowmon"].entry, 2934)
        self.assertEqual(feeds["Lokkie"].entry, 2447)

    def test_raid_called_member_is_never_assigned_a_low_rung_feed(self):
        members = [
            _member("Snotgob", skills={guildjobs.HERBALISM: (154, 225)}),
            _member("Yamon", skills={guildjobs.HERBALISM: (124, 150)}),
        ]
        starved = {"Bonkers": {2447: 20}}
        room = {"Bonkers": lowrung.Room(vault=10)}
        feeds = lowrung.plan(members, starved, room=room, raid_called={"Snotgob"})
        self.assertNotIn("Snotgob", feeds)
        self.assertEqual(feeds["Yamon"].entry, 2447)

    def test_unreachable_line_formats_clear_log_sentence(self):
        feed = lowrung.Feed(
            name="Skinna",
            guild="Cave",
            entry=2447,
            label="Peacebloom",
            kind=lowrung.HERB,
            band=(1, 20),
            locks=(29,),
            short=26,
            crafters=("Ugga",),
        )
        msg = lowrung.unreachable_line(feed)
        self.assertIn("Skinna", msg)
        self.assertIn("Peacebloom", msg)
        self.assertIn("Cave", msg)

    def test_feed_max_yards_exceeds_default_gather_max_yards(self):
        self.assertGreater(lowrung.FEED_MAX_YARDS, gatheraim.MAX_YARDS)


class TestAlchBrewPeacebloomFreeFallback(unittest.TestCase):
    def _cand(self, **overrides):
        base = {
            "name": "Ugga",
            "family": "Grug",
            "online": True,
            "alive": True,
            "in_combat": False,
            "moving": False,
            "casting": False,
            "trading": False,
            "at_counter": False,
            "called_for_raid": False,
            "map_id": 1,
            "job": "quest",
            "travel_npc": "",
            "skill_value": 93,
            "skill_max": 150,
            "known_spells": frozenset({2330, 2337, 3171}),
            "bags": {785: 2, 2450: 4, 3371: 10},  # Mageroyal, Briarthorn, Empty Vial
            "partial_stacks": frozenset(),
            "free_slots": 12,
            "open_alchbrew": False,
            "last_applied_age": None,
            "last_refused_age": None,
        }
        base.update(overrides)
        return alchbrew.Candidate(**base)

    def test_ugga_at_93_brews_elixir_of_wisdom_without_peacebloom(self):
        # 0 Peacebloom, 0 Minor Healing Potion, but Mageroyal + 2x Briarthorn +
        # Empty Vial and knows 3171 (Elixir of Wisdom): skips Peacebloom rung.
        d = alchbrew.decide(self._cand())
        self.assertEqual(d.spell_id, 3171)
        self.assertEqual(d.recipe_name, "Elixir of Wisdom")
        self.assertEqual(d.output_entry, 3383)

    def test_uzza_at_70_brews_minor_mana_potion_without_peacebloom(self):
        # 0 Peacebloom, but Mageroyal + Silverleaf + Empty Vial and knows 2331
        # (Minor Mana Potion): skips Peacebloom rung.
        d = alchbrew.decide(
            self._cand(
                name="Uzza",
                family="Zug",
                skill_value=70,
                known_spells=frozenset({2330, 2331}),
                bags={785: 2, 765: 18, 3371: 12},
            )
        )
        self.assertEqual(d.spell_id, 2331)
        self.assertEqual(d.recipe_name, "Minor Mana Potion")
        self.assertEqual(d.output_entry, 2455)

    def test_fallback_respects_known_spells_and_bag_room(self):
        # Does not know 3171 -> cannot brew fallback.
        d = alchbrew.decide(self._cand(known_spells=frozenset({2330, 2337})))
        self.assertEqual(d.spell_id, 0)
        # Knows 3171, tight bags (8 free, no partial stack of 3383) -> blocked.
        d = alchbrew.decide(self._cand(free_slots=8, partial_stacks=frozenset()))
        self.assertEqual(d.spell_id, 0)


class TestBridgeLowRungFarReachAndDeathAvoid(unittest.TestCase):
    def test_fed_field_reaches_beyond_default_max_yards_and_avoids_death_zones(self):
        from test_class_reagents import _load_bridge

        bridge = _load_bridge()

        # Member at x=0, y=0; Peacebloom spawns in zone 14 (death-closed, 5000 yd)
        # and zone 215 (safe, 6000 yd) — both > gatheraim.MAX_YARDS (2704 yd).
        spawns = [
            gatheraim.Spawn(
                guid=101,
                name="Peacebloom",
                map_id=1,
                zone_id=14,
                x=5000.0,
                y=0.0,
                z=0.0,
                lock_id=29,
            ),
            gatheraim.Spawn(
                guid=102,
                name="Peacebloom",
                map_id=1,
                zone_id=215,
                x=6000.0,
                y=0.0,
                z=0.0,
                lock_id=29,
            ),
        ]
        m = _member(
            "Yamon", skills={guildjobs.HERBALISM: (124, 150)}, map_id=1, x=0.0, y=0.0
        )
        feed = lowrung.Feed(
            name="Yamon",
            guild="Bonkers",
            entry=2447,
            label="Peacebloom",
            kind=lowrung.HERB,
            band=(1, 20),
            locks=(29,),
            short=15,
            crafters=("Uzza",),
        )
        m = guildjobs.Member(**{**m.__dict__, "feed": feed})

        fake_self = SimpleNamespace()

        async def fake_levels(candidates):
            return {c.zone_id: 10 for c in candidates}

        async def fake_guarded(candidates, side):
            return set()

        async def fake_cloth(member, band=None):
            return None

        fake_self._gathering_zone_levels = fake_levels
        fake_self._gathering_guarded_zones = fake_guarded
        fake_self._cloth_field = fake_cloth
        fake_self._gathering_field = bridge.Bridge._gathering_field.__get__(fake_self)
        fake_self._fed_field = bridge.Bridge._fed_field.__get__(fake_self)
        fake_self._job_fields = bridge.Bridge._job_fields.__get__(fake_self)

        with patch.object(bridge, "_survey_job_nodes", return_value=spawns):
            # Zone 14 is closed after deaths -> must choose zone 215 (spawn 102).
            fields = asyncio.run(
                fake_self._job_fields([m], focus=None, busy=(), avoided={"Yamon": {14}})
            )
        self.assertIn("Yamon", fields)
        self.assertEqual(fields["Yamon"].spawn, 102)

        # Busy member is NOT sent on a low-rung far feed.
        with patch.object(bridge, "_survey_job_nodes", return_value=spawns):
            fields_busy = asyncio.run(
                fake_self._job_fields(
                    [m], focus=None, busy={"Yamon"}, avoided={"Yamon": {14}}
                )
            )
        # Busy maintenance member must not receive the far Peacebloom feed.
        if "Yamon" in fields_busy:
            self.assertNotEqual(fields_busy["Yamon"].spawn, 102)


if __name__ == "__main__":
    unittest.main()
