"""Unit tests for level_cross_step death-on-the-way hearth escape (#3844).

When a crossing to the boat/zeppelin ends with "the character died on the way":
- died once with hearth ready and bound outside the current zone -> cast hearth
  alone (and once that hearth lands, the crossing can proceed from the inn);
- hearth cooling or bound in the same zone -> wait CROSS_DEATH_HOLD_MINUTES
  (3 hours) with no doing hold so the member can do something where it stands;
- refused for combat (retryable) -> unchanged from today (ordinary short retry).
"""

from __future__ import annotations

import unittest

import classquest
import guildjobs
import guildlevel


def _member(
    name: str = "Whakk",
    *,
    zone_id: int = 139,  # Eastern Plaguelands
    map_id: int = 0,
    x: float = 2000.0,
    y: float = -4000.0,
    home_map: int = 1,
    home_zone: int = 1637,  # Orgrimmar
    home_x: float = 1500.0,
    home_y: float = -4400.0,
    raid_map: int | None = None,
) -> guildjobs.Member:
    return guildjobs.Member(
        name=name,
        guild="Bonkers",
        role=guildjobs.RAIDER,
        level=58,
        online=True,
        alive=True,
        in_combat=False,
        eligible=True,
        race=2,  # Orc (Horde)
        map_id=map_id,
        zone_id=zone_id,
        x=x,
        y=y,
        home_map=home_map,
        home_zone=home_zone,
        home_x=home_x,
        home_y=home_y,
        raid_map=raid_map,
    )


def _cross_row(
    name: str = "Whakk",
    *,
    refusal: str = classquest.CROSS_DIED_REFUSAL,
    retryable: bool = False,
    age: int = 25,
    dest: int = 1,
    row_id: int = 10,
) -> guildjobs.Recent:
    return guildjobs.Recent(
        name=name,
        action=guildlevel.CROSS_ACTION,
        age_minutes=age,
        status="error",
        refusal=refusal,
        reason=refusal,
        retryable=retryable,
        dest=dest,
        row_id=row_id,
    )


class CrossingDeathHearthEscape(unittest.TestCase):
    def setUp(self):
        self.choice = guildlevel.Choice(
            cross_to=1,
            band=(55, 60),
            transport="the zeppelin to Kalimdor",
        )

    def test_died_once_returns_hearth_cast_alone_and_allows_crossing_after_hearth(self):
        m = _member()
        died = (_cross_row(age=25),)
        step, doing, note = guildjobs.level_cross_step(m, self.choice, "outgrown", died)
        self.assertIsNotNone(step)
        self.assertEqual(step.action, "hearth")
        self.assertEqual([(r.kind, r.command) for r in step.rows], [("hearth", "use")])
        self.assertIn("hearths home", doing)
        self.assertEqual(note, "")

        # Once the hearth lands (younger than the death row), crossing proceeds.
        hearthed = guildjobs.Recent(
            name="Whakk",
            action="hearth",
            age_minutes=5,
            status="applied",
            row_id=20,
        )
        self.assertFalse(guildjobs.crossing_cooling("Whakk", died + (hearthed,)))
        step2, _doing2, _note2 = guildjobs.level_cross_step(
            m, self.choice, "outgrown", died + (hearthed,)
        )
        self.assertIsNotNone(step2)
        self.assertEqual(step2.action, guildlevel.ACTION)
        self.assertEqual(step2.rows[0].command, "cross-to-map map:1")

    def test_stone_cooling_or_same_zone_bind_waits_three_hours_without_holding_member(
        self,
    ):
        m = _member()
        died = _cross_row(age=25)
        recent_hearth = guildjobs.Recent(
            name="Whakk",
            action="hearth",
            age_minutes=30,
            status="applied",
            row_id=5,
        )
        self.assertTrue(guildjobs.crossing_cooling("Whakk", (died, recent_hearth)))
        step, doing, note = guildjobs.level_cross_step(
            m, self.choice, "outgrown", (died, recent_hearth)
        )
        self.assertIsNone(step)
        self.assertEqual(doing, "")
        self.assertIn("180 minutes", note)

        # Bound in the same zone it died in (EPL = 139): cannot use stone, waits 3h.
        same_zone = _member(
            zone_id=139, home_map=0, home_zone=139, home_x=2200.0, home_y=-4200.0
        )
        step_sz, doing_sz, note_sz = guildjobs.level_cross_step(
            same_zone, self.choice, "outgrown", (died,)
        )
        self.assertIsNone(step_sz)
        self.assertEqual(doing_sz, "")
        self.assertIn("180 minutes", note_sz)

        # Past the 3-hour hold, crossing is allowed again.
        old_died = (_cross_row(age=classquest.CROSS_DEATH_HOLD_MINUTES + 1),)
        self.assertFalse(guildjobs.crossing_cooling("Whakk", old_died))
        step_after, _d, _n = guildjobs.level_cross_step(
            m, self.choice, "outgrown", old_died
        )
        self.assertIsNotNone(step_after)
        self.assertEqual(step_after.rows[0].command, "cross-to-map map:1")

    def test_refused_for_combat_behaves_as_today(self):
        m = _member()
        combat_fresh = (
            _cross_row(refusal="character is in combat", retryable=True, age=2),
        )
        self.assertTrue(guildjobs.crossing_cooling("Whakk", combat_fresh))
        step, doing, note = guildjobs.level_cross_step(
            m, self.choice, "outgrown", combat_fresh
        )
        self.assertIsNone(step)
        self.assertTrue(doing)
        self.assertEqual(note, "")

        combat_past = (
            _cross_row(
                refusal="character is in combat",
                retryable=True,
                age=classquest.CROSS_RETRY_MINUTES + 1,
            ),
        )
        self.assertFalse(guildjobs.crossing_cooling("Whakk", combat_past))
        step2, _d2, _n2 = guildjobs.level_cross_step(
            m, self.choice, "outgrown", combat_past
        )
        self.assertIsNotNone(step2)
        self.assertEqual(step2.rows[0].command, "cross-to-map map:1")

    def test_missing_home_or_zone_does_not_raise(self):
        died = (_cross_row(age=25),)
        no_home = _member(home_map=None, home_zone=None, home_x=None, home_y=None)
        step_nh, doing_nh, note_nh = guildjobs.level_cross_step(
            no_home, self.choice, "outgrown", died
        )
        self.assertIsNone(step_nh)
        self.assertEqual(doing_nh, "")
        self.assertIn("180 minutes", note_nh)

        no_zone = _member(zone_id=None)
        step_nz, _doing_nz, _note_nz = guildjobs.level_cross_step(
            no_zone, self.choice, "outgrown", died
        )
        self.assertIsNotNone(step_nz)
        self.assertEqual(step_nz.action, "hearth")


class ClassQuestCrossingDeathHearth(unittest.TestCase):
    def setUp(self):
        self.move = classquest.Move(
            kind=classquest.CROSS,
            quest=1498,
            to_map=1,
            said="Ezzo crosses to Kalimdor for its class quest",
        )

    def _died(self, age: int = 25, row_id: int = 10) -> guildjobs.Recent:
        return guildjobs.Recent(
            name="Ezzo",
            action=classquest.CROSS_ACTION,
            age_minutes=age,
            status="error",
            refusal=classquest.CROSS_DIED_REFUSAL,
            reason=classquest.CROSS_DIED_REFUSAL,
            retryable=False,
            dest=1,
            row_id=row_id,
        )

    def test_died_once_returns_hearth_alone_then_crosses_after_hearth(self):
        m = _member(name="Ezzo")
        died = (self._died(age=25),)
        step, doing, note = guildjobs._cross_step(m, self.move, died)
        self.assertIsNotNone(step)
        self.assertEqual(step.action, "hearth")
        self.assertEqual([(r.kind, r.command) for r in step.rows], [("hearth", "use")])
        self.assertIn("hearths home", doing)
        self.assertEqual(note, "")

        # Once the hearth lands (and class_crossing_cooling is past), crossing proceeds.
        hearthed = guildjobs.Recent(
            name="Ezzo",
            action="hearth",
            age_minutes=5,
            status="applied",
            row_id=20,
        )
        older_died = (self._died(age=classquest.CROSS_COOLDOWN_MINUTES + 1),)
        step2, _d2, _n2 = guildjobs._cross_step(m, self.move, older_died + (hearthed,))
        self.assertIsNotNone(step2)
        self.assertEqual(step2.action, classquest.ACTION)
        self.assertEqual(step2.rows[0].command, "cross-to-map map:1")

    def test_no_usable_stone_falls_back_to_normal_crossing_without_holding_boat_queue(
        self,
    ):
        m = _member(name="Ezzo")
        died = self._died(age=classquest.CROSS_COOLDOWN_MINUTES + 1)
        cooling_hearth = guildjobs.Recent(
            name="Ezzo",
            action="hearth",
            age_minutes=20,
            status="applied",
            row_id=5,
        )
        step, _d, _n = guildjobs._cross_step(m, self.move, (died, cooling_hearth))
        self.assertIsNotNone(step)
        self.assertEqual(step.action, classquest.ACTION)
        self.assertEqual(step.rows[0].command, "cross-to-map map:1")

        # Same-zone bind: also falls through without 180m boat-queue hold.
        same_zone = _member(
            name="Ezzo",
            zone_id=139,
            home_map=0,
            home_zone=139,
            home_x=2200.0,
            home_y=-4200.0,
        )
        step_sz, _d_sz, _n_sz = guildjobs._cross_step(same_zone, self.move, (died,))
        self.assertIsNotNone(step_sz)
        self.assertEqual(step_sz.rows[0].command, "cross-to-map map:1")


if __name__ == "__main__":
    unittest.main()
