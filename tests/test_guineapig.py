"""The corps' guinea pigs, and the vial buy they try first (#2398).

Measured on the dev realm on 2026-11-13: the four corps alchemists (Chopp,
Snipp, Lipgloss, Gutsy) sat at Alchemy 1 carrying 100+ Peacebloom and
Silverleaf, because Minor Healing Potion needs an Empty Vial and nothing
bought one for a guild member.

Pure unit tests against guineapig and guildjobs.
"""

import pathlib
import unittest

import guildjobs
import guineapig

HERE = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")

H, ALC, TAIL, FA = guildjobs.HERBALISM, 171, 197, guildjobs.FIRST_AID
COOK = guildjobs.COOKING
PEACEBLOOM, SILVERLEAF, EMPTY_VIAL = 2447, 765, 3371


def stack(guid, entry, count):
    return guildjobs.Carried(
        guid=guid, entry=entry, count=count, item_class=7, subclass=9, sell_price=5
    )


def member(name, guild="Cave", role=guildjobs.MAINTENANCE, skills=None, **over):
    base = dict(
        name=name,
        guild=guild,
        role=role,
        level=55,
        class_id=3,
        race=3,
        online=True,
        map_id=0,
        x=0.0,
        y=0.0,
        money=50000,
        eligible=True,
        skills=skills or {H: (75, 150), ALC: (1, 75), FA: (40, 75), COOK: (1, 75)},
    )
    base.update(over)
    return guildjobs.Member(**base)


def alchemist(name="Chopp", vials=0, **over):
    carried = [stack(1, PEACEBLOOM, 20), stack(2, SILVERLEAF, 20)]
    if vials:
        carried.append(stack(3, EMPTY_VIAL, vials))
    return member(name, carried=tuple(carried), **over)


class PickingTheGuineaPigs(unittest.TestCase):
    def test_the_highest_skill_maintenance_member_per_trade_and_guild(self):
        members = [
            member("Chopp", skills={ALC: (1, 75)}),
            member("Snipp", skills={ALC: (3, 75)}),
            member("Whakk", skills={TAIL: (50, 150)}),
            member("Nobody", guild="Bonkers", skills={TAIL: (49, 75)}),
        ]
        pigs = guineapig.pick(members)
        self.assertEqual({ALC: "Snipp", TAIL: "Whakk"}, pigs["Cave"])
        self.assertEqual({TAIL: "Nobody"}, pigs["Bonkers"])

    def test_a_tie_goes_to_the_first_name(self):
        pigs = guineapig.pick([member("Snipp"), member("Chopp")])
        self.assertEqual("Chopp", pigs["Cave"][ALC])

    def test_raiders_and_unnatural_members_are_never_picked(self):
        members = [
            member("Bonk", role=guildjobs.RAIDER, skills={ALC: (90, 150)}),
            member("Fresh", eligible=False, skills={ALC: (80, 150)}),
            member("Chopp", skills={ALC: (1, 75)}),
        ]
        self.assertEqual("Chopp", guineapig.pick(members)["Cave"][ALC])

    def test_the_line_names_each_pig_and_each_gap(self):
        members = [member("Chopp", skills={ALC: (1, 75)})]
        (line,) = guineapig.lines(guineapig.pick(members), members)
        self.assertTrue(line.startswith("Cave guinea pigs: Alchemy Chopp 1"), line)
        self.assertIn("nobody in the corps holds Tailoring, Leatherworking", line)


class TheGate(unittest.TestCase):
    def test_a_corps_feature_reaches_only_that_trades_pig(self):
        f = guineapig.VENDOR_REAGENTS
        corps = {f: guineapig.CORPS}
        self.assertTrue(guineapig.allows(f, ALC, frozenset({ALC}), corps))
        self.assertFalse(guineapig.allows(f, ALC, frozenset({TAIL}), corps))
        self.assertFalse(guineapig.allows(f, ALC, frozenset(), corps))

    def test_a_family_feature_reaches_everyone(self):
        stages = {guineapig.VENDOR_REAGENTS: guineapig.FAMILY}
        self.assertTrue(
            guineapig.allows(guineapig.VENDOR_REAGENTS, ALC, frozenset(), stages)
        )

    def test_an_unknown_feature_reaches_nobody(self):
        self.assertFalse(guineapig.allows("nothing", ALC, frozenset({ALC})))

    def test_the_vial_buy_is_promoted_to_every_crafter(self):
        # #470: the corps stage held every alchemist but one per guild at its
        # first rung; the stage is now family, so every crafter buys.
        self.assertEqual(
            guineapig.FAMILY, guineapig.FEATURES[guineapig.VENDOR_REAGENTS]
        )


class TheVialBuy(unittest.TestCase):
    def test_the_alchemy_pig_with_herbs_and_no_vial_buys_a_batch(self):
        m = alchemist(pig_skills=frozenset({ALC}))
        step = guildjobs.reagent_buy_step(m, 600)
        self.assertEqual("reagent", step.action)
        self.assertTrue(step.walk.command.startswith("walk-to-vendor item:3371"))
        (row,) = step.rows
        self.assertEqual("buy", row.kind)
        self.assertTrue(row.command.startswith("entry:3371 count:10 "), row.command)
        self.assertIn("Empty Vial", step.said)
        self.assertIn("guinea pig", step.said)

    def test_at_stage_corps_an_alchemist_that_is_not_the_pig_buys_nothing(self):
        stages = {guineapig.VENDOR_REAGENTS: guineapig.CORPS}
        self.assertIsNone(guildjobs.reagent_buy_step(alchemist(), 600, stages))

    def test_at_the_live_stage_an_alchemist_that_is_not_the_pig_buys(self):
        step = guildjobs.reagent_buy_step(alchemist(), 600)
        self.assertEqual("reagent", step.action)
        self.assertNotIn("guinea pig", step.said)

    def test_at_stage_family_every_crafter_buys(self):
        stages = {guineapig.VENDOR_REAGENTS: guineapig.FAMILY}
        self.assertIsNotNone(guildjobs.reagent_buy_step(alchemist(), 600, stages))

    def test_a_vial_in_the_bags_needs_no_buy(self):
        m = alchemist(vials=5, pig_skills=frozenset({ALC}))
        self.assertIsNone(guildjobs.reagent_buy_step(m, 600))

    def test_no_herbs_no_buy(self):
        m = member("Chopp", pig_skills=frozenset({ALC}))
        self.assertIsNone(guildjobs.reagent_buy_step(m, 600))

    def test_a_short_purse_buys_what_it_can_pay_for(self):
        m = alchemist(money=70, pig_skills=frozenset({ALC}))
        step = guildjobs.reagent_buy_step(m, 600)
        self.assertTrue(step.rows[0].command.startswith("entry:3371 count:3 "))

    def test_the_plan_marks_the_pig_and_gives_it_the_buy(self):
        result = guildjobs.plan(
            [alchemist("Chopp"), alchemist("Snipp")],
            masters={"Cave": "Grug"},
        )
        self.assertEqual("Chopp", result.pigs["Cave"][ALC])
        actions = {s.holder: s.action for s in result.steps}
        self.assertEqual("reagent", actions.get("Chopp"))
        self.assertEqual("reagent", actions.get("Snipp"))


class RoomForTheBuy(unittest.TestCase):
    """#470: a buy with no free bag slot is refused, so room is made first."""

    def test_full_bags_make_room_before_the_buy(self):
        junk = guildjobs.Carried(
            guid=9,
            entry=4865,
            count=3,
            item_class=15,
            subclass=0,
            sell_price=12,
            quality=0,
        )
        m = alchemist(free_slots=0)
        m = guildjobs.Member(**{**m.__dict__, "carried": m.carried + (junk,)})
        step = guildjobs._reagent_or_room(m, None, (), 600, {}, "Grug")
        self.assertEqual(guildjobs.ROOM_ACTION, step.action)
        self.assertIn("to buy Empty Vial", step.said)

    def test_a_free_slot_buys_at_once(self):
        step = guildjobs._reagent_or_room(
            alchemist(free_slots=3), None, (), 600, {}, "Grug"
        )
        self.assertEqual("reagent", step.action)

    def test_a_raid_seat_at_sixty_buys_its_vials(self):
        m = alchemist("Bigmon", role=guildjobs.RAIDER, level=60, free_slots=4)
        step, _note = guildjobs._town_trades_step(m, {}, None, (), 600, {}, "Grug")
        self.assertEqual("reagent", step.action)


class CraftingHasItsOwnAllowance(unittest.TestCase):
    def test_craft_and_reagent_steps_do_not_spend_the_jobs_allowance(self):
        counters = guildjobs._plan_counters()
        for action in ("craft", "reagent"):
            step = guildjobs.guildcorps.Step("Chopp", action, 1, "x")
            counter, cap = guildjobs._allowance(step, counters, 4)
            self.assertIs(counters["craft"], counter)
            self.assertEqual(guildjobs.CRAFT_STEPS_PER_GUILD, cap)


class TheBridgeLogsThem(unittest.TestCase):
    def test_the_guild_jobs_pass_logs_the_guinea_pigs(self):
        self.assertTrue("guineapig.lines(plan.pigs" in BRIDGE)

    def test_the_image_ships_the_module(self):
        self.assertTrue(
            "guineapig.py" in (HERE / "Dockerfile").read_text(encoding="utf-8")
        )


if __name__ == "__main__":
    unittest.main()
