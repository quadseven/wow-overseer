"""Tests for #2410 Slice 3b: bounded personal-bank starved-herb withdrawal."""

from __future__ import annotations

import unittest

import alchbrew
import guildjobs
import seatbags

# Capital zone id (Orgrimmar = 1637, Stormwind = 1519) vs non-capital (Silithus = 1377).
ORGRIMMAR = 1637
SILITHUS = 1377


def _spot(spawn=9001, map_id=1, x=10.0, y=10.0):
    return guildjobs.Spot(
        kind="creature",
        spawn=spawn,
        map_id=map_id,
        x=x,
        y=y,
        name="Banker",
    )


def _member(
    name,
    guild="Bonkers",
    role=guildjobs.RAIDER,
    zone_id=ORGRIMMAR,
    map_id=1,
    free_slots=12,
    money=1000,
    carried=(),
    plan_bank=(),
    starved_herbs=frozenset({2447}),
    raid_called=False,
    in_combat=False,
    banked_herbs=(),
    banker=None,
):
    return guildjobs.Member(
        name=name,
        guild=guild,
        role=role,
        level=60,
        online=True,
        alive=True,
        in_combat=in_combat,
        eligible=True,
        map_id=map_id,
        zone_id=zone_id,
        x=0.0,
        y=0.0,
        free_slots=free_slots,
        money=money,
        carried=tuple(carried),
        plan_bank=tuple(plan_bank),
        starved_herbs=starved_herbs,
        raid_called=raid_called,
        banked_herbs=tuple(banked_herbs),
        banker=banker,
    )


class TestFallbackHerbsSync(unittest.TestCase):
    def test_guildjobs_fallback_herbs_match_alchbrew(self):
        # Cross-module drift guard promised on #4905 review 6563078990.
        expected = tuple(
            (
                fb.min_skill,
                fb.max_skill,
                tuple(e for e, _n in fb.reagents if e != 3371),
            )
            for fb in alchbrew.PEACEBLOOM_FREE_FALLBACKS
        )
        self.assertEqual(guildjobs._ALCH_FALLBACK_HERBS, expected)


class TestSeatbagsAttachHerbs(unittest.TestCase):
    def test_attaches_banked_herbs_only_in_capital_and_at_least_min(self):
        coiffure = _member("Coiffure", zone_id=ORGRIMMAR)
        dairymoo = _member("Dairymoo", zone_id=SILITHUS)  # NOT in a capital
        lipgloss = _member("Lipgloss", zone_id=ORGRIMMAR)  # only 2 (< 5)
        banked = [
            ("Coiffure", 5001, 20),
            ("Dairymoo", 5002, 14),
            ("Lipgloss", 5003, 2),
        ]
        got = {
            m.name: m
            for m in seatbags.attach_herbs(
                [coiffure, dairymoo, lipgloss],
                banked,
                lambda _maps: [_spot()],
                cap=600.0,
            )
        }
        self.assertEqual(got["Coiffure"].banked_herbs, (5001,))
        self.assertIsNotNone(got["Coiffure"].banker)
        self.assertEqual(got["Dairymoo"].banked_herbs, ())
        self.assertEqual(got["Lipgloss"].banked_herbs, ())


class TestGuildJobsHerbFetchStep(unittest.TestCase):
    def test_withdraws_bounded_stacks_when_in_capital_and_room_allows(self):
        coiffure = _member(
            "Coiffure",
            zone_id=ORGRIMMAR,
            free_slots=10,
            banked_herbs=(5001, 5002, 5003, 5004, 5005, 5006),
            banker=_spot(),
        )
        step = guildjobs._herb_fetch_step(coiffure, cap=600.0)
        self.assertIsNotNone(step)
        self.assertEqual(step.action, guildjobs.SEAT_BANK_ACTION)
        # Bounded by HERB_FETCH_MAX (4).
        self.assertEqual(len(step.rows), guildjobs.HERB_FETCH_MAX)
        self.assertEqual(step.rows[0].kind, "bank")
        self.assertEqual(step.rows[0].command, "withdraw guid:5001")

    def test_respects_free_slot_floor_capital_raid_called_and_combat(self):
        # Too few free slots (4 <= HERB_FETCH_FREE=4) -> blocked.
        tight = _member(
            "Coiffure",
            zone_id=ORGRIMMAR,
            free_slots=guildjobs.HERB_FETCH_FREE,
            banked_herbs=(5001,),
            banker=_spot(),
        )
        self.assertIsNone(guildjobs._herb_fetch_step(tight, cap=600.0))

        # Not in a capital -> blocked.
        outside = _member(
            "Coiffure",
            zone_id=SILITHUS,
            free_slots=12,
            banked_herbs=(5001,),
            banker=_spot(),
        )
        self.assertIsNone(guildjobs._herb_fetch_step(outside, cap=600.0))

        # Called to a raid -> blocked.
        called = _member(
            "Coiffure",
            zone_id=ORGRIMMAR,
            free_slots=12,
            raid_called=True,
            banked_herbs=(5001,),
            banker=_spot(),
        )
        self.assertIsNone(guildjobs._herb_fetch_step(called, cap=600.0))

        # In combat -> blocked.
        fighting = _member(
            "Coiffure",
            zone_id=ORGRIMMAR,
            free_slots=12,
            in_combat=True,
            banked_herbs=(5001,),
            banker=_spot(),
        )
        self.assertIsNone(guildjobs._herb_fetch_step(fighting, cap=600.0))


class TestTwoPassWithdrawThenPost(unittest.TestCase):
    def test_withdrawn_starved_herb_is_posted_not_rebanked_on_second_pass(self):
        # Pass 1: Coiffure in Orgrimmar has 20 Peacebloom in bank -> withdraw.
        coiffure_p1 = _member("Coiffure", zone_id=ORGRIMMAR, free_slots=10)
        [coiffure_p1] = seatbags.attach_herbs(
            [coiffure_p1],
            [("Coiffure", 5001, 20)],
            lambda _maps: [_spot()],
            cap=600.0,
        )
        step1 = guildjobs.seat_loop_first(coiffure_p1, kept=None, recent=(), cap=600.0)
        self.assertIsNotNone(step1)
        self.assertEqual(step1.action, guildjobs.SEAT_BANK_ACTION)
        self.assertEqual(step1.rows[0].command, "withdraw guid:5001")

        # Pass 2: 20 Peacebloom is now in Coiffure's bags, banked_herbs is empty,
        # and the seat's bag relief plan wants to deposit that stack right back.
        peacebloom = guildjobs.Carried(
            guid=5001,
            entry=2447,
            name="Peacebloom",
            count=20,
            item_class=7,
            subclass=9,
            sell_price=10,
        )
        coiffure_p2 = _member(
            "Coiffure",
            zone_id=ORGRIMMAR,
            free_slots=2,
            carried=(peacebloom,),
            plan_bank=(peacebloom,),
            banker=_spot(),
        )
        # attach_herbs strips carried starved herbs (>=5) out of plan_bank even
        # when banked_herbs is empty.
        [attached_p2] = seatbags.attach_herbs(
            [coiffure_p2],
            (),
            lambda _maps: [_spot()],
            cap=600.0,
        )
        self.assertEqual(attached_p2.plan_bank, ())
        # Defense-in-depth: even if plan_bank still carried it, seat_loop_first
        # must NOT bank it back to the banker.
        self.assertIsNone(
            guildjobs.seat_loop_first(coiffure_p2, kept=None, recent=(), cap=600.0)
        )
        self.assertIsNone(
            guildjobs.seat_loop_first(attached_p2, kept=None, recent=(), cap=600.0)
        )
        # Instead, crafter_post_first posts the withdrawn Peacebloom to Uzza!
        crafters = {"Bonkers": {guildjobs.ALCHEMY: [("Uzza", 70)]}}
        step2 = guildjobs.crafter_post_first(
            attached_p2,
            crafters,
            "BonkersLead",
            kept=None,
            recent=(),
            cap=600.0,
        )
        self.assertIsNotNone(step2)
        self.assertEqual(step2.action, "post")
        self.assertEqual(
            step2.rows[0].command,
            "send item:5001 subject:%s" % guildjobs.POST_SUBJECT,
        )
        self.assertEqual(step2.rows[0].target_arg, "Uzza")

    def test_carried_starved_herbs_below_min_remain_bankable(self):
        # Only 2 Peacebloom (< STARVED_HERB_POST_MIN = 5) -> crafter_post_first
        # will not post it, so plan_bank keeps it.
        two_peacebloom = guildjobs.Carried(
            guid=5009,
            entry=2447,
            name="Peacebloom",
            count=2,
            item_class=7,
            subclass=9,
            sell_price=10,
        )
        lipgloss = _member(
            "Lipgloss",
            zone_id=ORGRIMMAR,
            free_slots=2,
            carried=(two_peacebloom,),
            plan_bank=(two_peacebloom,),
            banker=_spot(),
        )
        [attached] = seatbags.attach_herbs(
            [lipgloss],
            (),
            lambda _maps: [_spot()],
            cap=600.0,
        )
        self.assertEqual(attached.plan_bank, (two_peacebloom,))
        step = guildjobs.seat_loop_first(attached, kept=None, recent=(), cap=600.0)
        self.assertIsNotNone(step)
        self.assertEqual(step.rows[0].command, "deposit guid:5009")


if __name__ == "__main__":
    unittest.main()
