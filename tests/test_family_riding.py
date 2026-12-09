"""A roster family member learns to ride between runs (tickets 2625, 3727).

Read on the dev realm on 2026-11-15: 9 of the 10 level 60 family members held
no Riding skill though each carried far more than the 4 gold Apprentice Riding
costs. guildjobs.riding_step serves guild members off the roster through their
purchase order; a family member has none. The first fix planned the same
`walk-to-trainer` row for family members, but mod-overseer refuses that walk
for any roster character ("aim it through travel_npc"), so the rank could
never be bought (#3727). A family member's riding rank now rides the roster
learn errand like a profession rank: bridge._ranks_due appends skill 762 to
the member's due ranks and learnaim.rank_errand names it.
"""

import pathlib
import unittest

import guildjobs
import guildroute
import familyclass
import purse
from test_classquest import who
from test_classquest_item_start import book

GOLD = 10000
RIDING = purse.RIDING_SKILL


def seat(**over):
    base = dict(
        name="Grugg",
        role=guildjobs.FAMILY,
        level=60,
        money=300 * GOLD,
        skills={},
        eligible=True,
    )
    base.update(over)
    return who(**base)


def ago(minutes, action=guildjobs.RIDING_ACTION, name="Grugg", **over):
    return guildjobs.Recent(
        name=name, action=action, age_minutes=minutes, status="ok", walk=True, **over
    )


class TheRidingDueRule(unittest.TestCase):
    def due(self, member):
        return guildjobs.riding_due_skill(member.level, member.money, member.skills)

    def test_a_level_60_member_with_gold_and_no_riding_is_due_apprentice(self):
        self.assertEqual((RIDING,), self.due(seat()))

    def test_apprentice_held_and_the_gold_for_journeyman_buys_it(self):
        # The journeyman rank is due: riding_due_skill names 762, and the
        # learn errand buys it (the old walk row this test name pinned is
        # refused for roster characters, #3727).
        self.assertEqual((RIDING,), self.due(seat(skills={RIDING: (75, 75)})))

    def test_apprentice_held_and_too_little_gold_for_journeyman_waits(self):
        poor = seat(skills={RIDING: (75, 75)}, money=20 * GOLD)
        self.assertEqual((), self.due(poor))

    def test_journeyman_held_at_60_wants_nothing_more(self):
        self.assertEqual((), self.due(seat(skills={RIDING: (150, 150)})))

    def test_below_level_20_there_is_no_rank_to_buy(self):
        self.assertEqual((), self.due(seat(level=19)))

    def test_a_member_at_40_with_no_riding_is_due_apprentice_first(self):
        self.assertEqual((RIDING,), self.due(seat(level=40)))

    def test_the_apprentice_fee_leaves_the_member_a_float(self):
        broke = seat(money=purse.APPRENTICE.cost + guildjobs.FAMILY_RIDING_FLOAT - 1)
        self.assertEqual((), self.due(broke))
        flush = seat(money=purse.APPRENTICE.cost + guildjobs.FAMILY_RIDING_FLOAT)
        self.assertEqual((RIDING,), self.due(flush))

    def test_the_due_rank_becomes_a_roster_learn_errand(self):
        # Acceptance for #3727: bridge._ranks_due appends 762 to Row.ranks,
        # and learnaim.rank_errand is what writes learn_skill=762 with the
        # trainer aim. No walk-to-trainer cast row is involved.
        import learnaim

        row = learnaim.Row(
            character="Grugg",
            learn_skill=0,
            ranks=guildjobs.riding_due_skill(60, 300 * GOLD, {}),
        )
        self.assertEqual(("Grugg", RIDING), learnaim.rank_errand([row]))


class WhenTheErrandIsHeld(unittest.TestCase):
    """The holds the deleted walk step was gated by, now named by
    `family_riding_hold`: each still decides whether the learn errand is
    due this pass (#3727 kept the gates, retired the walk)."""

    def hold(self, member, recent=()):
        return guildjobs.family_riding_hold(member, list(recent))

    def test_not_while_offline_dead_or_fighting(self):
        self.assertEqual("offline", self.hold(seat(online=False)))
        self.assertEqual("dead", self.hold(seat(alive=False)))
        self.assertEqual("in_combat", self.hold(seat(in_combat=True)))

    def test_not_while_following_its_leader(self):
        self.assertEqual("following", self.hold(seat(follows=True)))

    def test_not_twice_inside_the_riding_cooldown(self):
        self.assertEqual("cooldown", self.hold(seat(), [ago(30)]))

    def test_asked_again_after_the_cooldown(self):
        self.assertEqual("learn_errand", self.hold(seat(), [ago(600)]))

    def test_a_refusal_for_no_trainer_on_the_map_is_not_asked_again_there(self):
        refused = ago(
            600,
            refusal=guildjobs.NO_TRAINER_ON_MAP_REFUSAL,
            skill_id=RIDING,
            map_id=1,
        )
        self.assertEqual("no_trainer_on_map", self.hold(seat(map_id=1), [refused]))

    def test_unread_ground_is_not_a_bounded_walk(self):
        self.assertEqual("unread_ground", self.hold(seat(x=None)))


class InThePlan(unittest.TestCase):
    def plan(self, family):
        return guildjobs.plan(
            [],
            classes=book(),
            family_members=family,
            now=1000.0,
            far_slots=None,
        )

    def test_the_walk_is_bounded_like_a_family_class_walk(self):
        # The bound is now absolute for roster members (#3727): no
        # walk-to-trainer row is written at any distance, because the world
        # refuses it; the rank rides the learn errand instead.
        plan = self.plan([seat()])
        for step in plan.steps:
            for row in step.rows:
                self.assertNotIn("walk-to-trainer", row.command)

    def test_an_idle_family_member_gets_no_walk_to_trainer_row(self):
        # #3727: the plan must not write the row the world refuses. The rank
        # arrives through the learn errand (TheRidingDueRule above), so an
        # idle member with no Riding and no mount offer plans no step here.
        plan = self.plan([seat()])
        self.assertEqual(plan.steps, ())
        for step in plan.steps:
            for row in step.rows:
                self.assertNotIn("walk-to-trainer", row.command)

    def test_a_member_with_riding_is_planned_nothing(self):
        plan = self.plan([seat(skills={RIDING: (150, 150)})])
        self.assertEqual(plan.steps, ())

    def test_the_family_switch_turns_the_walk_off(self):
        import os
        from unittest import mock

        with mock.patch.dict(os.environ, {familyclass.ENV_SWITCH: "off"}):
            plan = self.plan([seat()])
        self.assertEqual(plan.steps, ())


class TheGuildStepIsUnchanged(unittest.TestCase):
    def test_a_guild_member_still_needs_its_purchase_order(self):
        member = who(level=60, role=guildjobs.RAIDER, money=300 * GOLD, eligible=True)
        step, _note = guildjobs.riding_step(member, [])
        self.assertIsNone(step)
        self.assertGreater(guildroute.FAR_WALK_YARDS, familyclass.WALK_YARDS)


if __name__ == "__main__":
    unittest.main()


class WhichHoldDecides(unittest.TestCase):
    def hold(self, member, recent=()):
        return guildjobs.family_riding_hold(member, list(recent))

    def test_each_hold_name(self):
        refused = ago(
            600,
            refusal=guildjobs.NO_TRAINER_ON_MAP_REFUSAL,
            skill_id=RIDING,
            map_id=1,
        )
        cases = [
            ("not_family_or_ineligible", seat(eligible=False), ()),
            ("not_family_or_ineligible", seat(role="member"), ()),
            ("riding_not_due", seat(skills={RIDING: (150, 150)}), ()),
            ("saving_for_fee", seat(money=purse.APPRENTICE.cost), ()),
            ("offline", seat(online=False), ()),
            ("dead", seat(alive=False), ()),
            ("in_combat", seat(in_combat=True), ()),
            ("following", seat(follows=True), ()),
            ("unread_ground", seat(x=None), ()),
            ("no_trainer_on_map", seat(map_id=1), (refused,)),
            ("cooldown", seat(), (ago(30),)),
            ("learn_errand", seat(), ()),
        ]
        for name, member, recent in cases:
            self.assertEqual(self.hold(member, recent), name)
        self.assertEqual({c[0] for c in cases}, set(guildjobs.RIDING_HOLDS))

    def test_one_log_line_per_change_of_hold(self):
        guildjobs._riding_hold_logged.clear()
        member = seat()
        with self.assertLogs(guildjobs.log, level="INFO") as got:
            guildjobs.log_riding_hold(member, "cooldown")
            guildjobs.log_riding_hold(member, "cooldown")
            guildjobs.log_riding_hold(member, "learn_errand")
        self.assertEqual(len(got.records), 2)
        self.assertIn("hold: cooldown", got.output[0])

    def test_a_member_with_riding_is_not_logged(self):
        guildjobs._riding_hold_logged.clear()
        member = seat(skills={RIDING: (75, 75)})
        with self.assertNoLogs(guildjobs.log, level="INFO"):
            guildjobs.log_riding_hold(member, "cooldown")


class RankFactsReadRidingTest(unittest.TestCase):
    """#3959: _RANK_FACTS_SQL names the skills it reads, and Riding (762) was
    not among them. Every family member then read a Riding ceiling of 0, was
    asked for Apprentice Riding forever, and kept a learn errand that
    learnaim.finished never clears, which held the family's travel aim."""

    BRIDGE = pathlib.Path(__file__).resolve().parent.parent / "bridge.py"

    def test_the_rank_facts_query_reads_riding(self):
        source = self.BRIDGE.read_text(encoding="utf-8")
        start = source.index("_RANK_FACTS_SQL = (")
        end = source.index("\n)\n", start)
        self.assertIn("purse.RIDING_SKILL", source[start:end])

    def test_a_member_at_riding_225_is_not_due_apprentice(self):
        # A member at Riding 225 with the gold for Apprentice Riding is not
        # due a riding rank: the ceiling it has already reached decides it.
        self.assertEqual(
            guildjobs.riding_due_skill(60, 74615, {RIDING: (225, 225)}), ()
        )
