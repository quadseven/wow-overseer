"""Levelling seats ask first: a guild has three open asks and, on the dev
realm, a day of them went mostly to members who cannot level in a dungeon.

Measured over 24 hours on the dev realm: 883 dungeon asks, the guilds' open
asks averaging 3.0 and 3.3 against a cap of 3, so every freed slot was taken at
once. Asks by a member at level 50 or more were 337 (38 percent) and formed 7
runs (2.1 percent); asks by a raid seat under 50 were 297 and formed 75 runs
(25.3 percent). The slot went to whoever had the strongest gear need, so a
level 55 member's best-in-slot ask took a slot a seat that still has levels to
gain could have used.

These pin the order the social layer picks askers in: a raid seat under the
order's level gate first, any other member under it next, everyone else last,
the gear need ranking within each tier. Since #2702 a member under the gate
keeps that first place only while its guild has at least five members, itself
included, who could come now; otherwise it stands in tier 3 and need decides.
They use the public seam, plan_pass.
"""

import unittest

import guildrun
import guildsocial as gs
from test_guildsocial import (
    HOLY,
    MAGE,
    PRIEST,
    PROTECTION,
    ROGUE,
    WARLOCK,
    WARRIOR,
    ask,
    mate,
    plan,
)

BLOOD = "Combat"


def need(name, keyword, gain, preraid=False):
    return gs.Need(
        name,
        keyword,
        "Item of " + name,
        entry=1,
        gain=gain,
        preraid=preraid,
        slot="chest",
    )


def askers(out):
    return [p.asker for p in out.posts]


def company(count, level=20, guild="Cave"):
    return [mate("Ally%d" % i, level, ROGUE, guild=guild) for i in range(count)]


class TheAskerOrder(unittest.TestCase):
    def setUp(self):
        # A level 55 member whose pre-raid pick outranks any gear need by rank,
        # a level 20 raid seat with a weak need, a level 20 member with no seat
        # and a strong need.
        self.old = mate("Cole", 55, MAGE, target_tree="Fire")
        self.seat = mate("Bree", 20, ROGUE, target_tree=BLOOD)
        self.plain = mate("Dane", 20, WARLOCK)
        self.needs = {
            "Cole": [need("Cole", "maraudon-orange", 9.0, preraid=True)],
            "Bree": [need("Bree", "deadmines", 1.0)],
            "Dane": [need("Dane", "wailing", 8.0)],
        }

    def test_a_raid_seat_under_the_gate_asks_before_a_stronger_need_at_level_55(self):
        out = plan(
            [self.old, self.seat, self.plain, *company(4)],
            needs=self.needs,
        )
        # Two new asks a guild a pass: the seat, then the other member under the
        # gate. The level 55 pre-raid ask waits for a free slot.
        self.assertEqual(askers(out), ["Bree", "Dane"])

    def test_without_a_seat_under_the_gate_the_level_55_member_still_asks(self):
        out = plan([self.old], needs={"Cole": self.needs["Cole"]})
        self.assertEqual(askers(out), ["Cole"])

    def test_a_member_under_the_gate_without_a_seat_asks_before_level_55(self):
        out = plan([self.old, self.plain, *company(4)], needs=self.needs)
        self.assertEqual(askers(out), ["Dane", "Cole"])

    def test_within_a_tier_the_stronger_need_still_goes_first(self):
        other = mate("Ewan", 21, ROGUE, target_tree=BLOOD)
        needs = dict(self.needs)
        needs["Ewan"] = [need("Ewan", "deadmines", 6.0)]
        out = plan([self.seat, other, self.old, *company(4)], needs=needs)
        self.assertEqual(askers(out), ["Ewan", "Bree"])

    def test_an_approved_healer_seat_asks_before_a_same_level_damage_seat(self):
        healer = mate("Faye", 20, PRIEST, target_tree="Discipline")
        damage = mate("Ewan", 20, PRIEST, target_tree="Shadow", talent_spells=HOLY)
        needs = {
            "Faye": [need("Faye", "deadmines", 1.0)],
            "Ewan": [need("Ewan", "deadmines", 6.0)],
        }
        for switch, expected in (("on", ["Faye", "Ewan"]), ("off", ["Ewan", "Faye"])):
            with (
                self.subTest(switch=switch),
                unittest_env(gs.SEATS_LEVEL_FIRST_ENV, switch),
            ):
                self.assertEqual(
                    askers(plan([damage, healer, *company(3)], needs=needs)),
                    expected,
                )

    def test_the_switch_off_restores_the_old_order(self):
        with unittest_env(gs.SEATS_LEVEL_FIRST_ENV, "off"):
            out = plan([self.old, self.seat, self.plain], needs=self.needs)
        self.assertEqual(askers(out), ["Cole", "Dane"])

    def test_the_gate_is_the_orders_level_50(self):
        self.assertEqual(gs.ORDER_LEVEL_GATE, 50)
        at_gate = mate("Fynn", 50, PRIEST, target_tree="Holy")
        out = plan(
            [at_gate, self.plain, *company(4)],
            needs={
                "Fynn": [need("Fynn", "maraudon-orange", 9.0, preraid=True)],
                "Dane": self.needs["Dane"],
            },
        )
        self.assertEqual(askers(out), ["Dane", "Fynn"])


class TheCompanyRule(unittest.TestCase):
    def setUp(self):
        self.old = mate("Cole", 55, MAGE, target_tree="Fire")
        self.young = mate("Dane", 20, WARLOCK)
        self.needs = {
            "Cole": [need("Cole", "maraudon-orange", 9.0, preraid=True)],
            "Dane": [need("Dane", "deadmines", 1.0)],
        }

    def test_five_free_within_the_spread_lets_the_young_asker_go_first(self):
        out = plan([self.old, self.young, *company(4)], needs=self.needs)
        self.assertEqual(askers(out), ["Dane", "Cole"])

    def test_four_free_within_the_spread_leaves_the_order_to_need(self):
        out = plan([self.old, self.young, *company(3)], needs=self.needs)
        self.assertEqual(askers(out), ["Cole", "Dane"])

    def test_both_ends_of_the_spread_count(self):
        high = [mate("High", 20 + guildrun.BAND_SPREAD, ROGUE)]
        high += company(3)
        too_high = [mate("TooHigh", 20 + guildrun.BAND_SPREAD + 1, ROGUE)]
        too_high += company(3)
        low = [mate("Low", 20 - guildrun.BAND_SPREAD, ROGUE)]
        low += company(3)
        too_low = [mate("TooLow", 20 - guildrun.BAND_SPREAD - 1, ROGUE)]
        too_low += company(3)
        for extra, expected in (
            (high, ["Dane", "Cole"]),
            (too_high, ["Cole", "Dane"]),
            (low, ["Dane", "Cole"]),
            (too_low, ["Cole", "Dane"]),
        ):
            with self.subTest(levels=[m.member.level for m in extra]):
                out = plan([self.old, self.young, *extra], needs=self.needs)
                self.assertEqual(askers(out), expected)

    def test_a_lent_member_is_not_company(self):
        mates = company(4)
        out = plan(
            [self.old, self.young, *mates],
            needs=self.needs,
            lent=[mates[0].name],
        )
        self.assertEqual(askers(out), ["Cole", "Dane"])

    def test_a_held_member_is_not_company(self):
        mates = company(4)
        out = plan(
            [self.old, self.young, *mates],
            needs=self.needs,
            held={mates[0].name: "already in a group"},
        )
        self.assertEqual(askers(out), ["Cole", "Dane"])

    def test_a_member_who_cannot_take_a_seat_is_not_company(self):
        mates = [mate("Unready", 20, WARRIOR, talent_spells=PROTECTION, has_shield=0)]
        mates += company(3)
        out = plan([self.old, self.young, *mates], needs=self.needs)
        self.assertEqual(askers(out), ["Cole", "Dane"])

    def test_a_member_spoken_for_by_a_live_ask_is_not_company(self):
        mates = company(4)
        live = ask(1, mates[0].name, roles="tank", target="wailing")
        out = plan(
            [self.old, self.young, *mates],
            asks=[live],
            needs=self.needs,
            room=3,
        )
        self.assertEqual(askers(out), ["Cole", "Dane"])

    def test_a_recent_expired_asker_still_counts_as_company(self):
        mates = company(4)
        expired = ask(1, mates[0].name, state="expired")
        out = plan(
            [self.old, self.young, *mates],
            asks=[expired],
            needs=self.needs,
        )
        self.assertEqual(askers(out), ["Dane", "Cole"])

    def test_members_of_the_other_guild_do_not_count(self):
        mates = company(3)
        other = mate("Other", 20, ROGUE, guild="Bonkers")
        out = plan([self.old, self.young, *mates, other], needs=self.needs)
        self.assertEqual(askers(out), ["Cole", "Dane"])

    def test_a_lone_healer_seat_under_the_gate_gets_no_first_place(self):
        healer = mate("Faye", 20, PRIEST, target_tree="Discipline")
        needs = {
            "Faye": [need("Faye", "deadmines", 1.0)],
            "Cole": self.needs["Cole"],
        }
        out = plan([self.old, healer], needs=needs)
        self.assertEqual(askers(out), ["Cole", "Faye"])

    def test_switch_off_keeps_the_old_need_order_with_five_and_with_four(self):
        for extras in (4, 3):
            with (
                self.subTest(company=extras),
                unittest_env(gs.SEATS_LEVEL_FIRST_ENV, "off"),
            ):
                out = plan(
                    [self.old, self.young, *company(extras)],
                    needs=self.needs,
                )
                self.assertEqual(askers(out), ["Cole", "Dane"])


class TheSecondAsk(unittest.TestCase):
    """The first asker of a pass is spoken for when the second is chosen (#2702)."""

    def setUp(self):
        self.old = mate("Cole", 55, MAGE, target_tree="Fire")
        self.young = mate("Dane", 20, WARLOCK)

    def test_five_free_and_two_in_need_give_the_young_one_then_the_older(self):
        needs = {
            "Cole": [need("Cole", "maraudon-orange", 9.0, preraid=True)],
            "Dane": [need("Dane", "deadmines", 2.0)],
            "Ally0": [need("Ally0", "wailing", 1.0)],
        }
        out = plan([self.old, self.young, *company(4)], needs=needs)
        self.assertEqual(askers(out), ["Dane", "Cole"])

    def test_two_bands_of_five_give_both_young_ones_first(self):
        other = [mate("Erin", 35, WARLOCK)]
        other += [mate("Band%d" % i, 35, ROGUE) for i in range(4)]
        needs = {
            "Cole": [need("Cole", "maraudon-orange", 9.0, preraid=True)],
            "Dane": [need("Dane", "deadmines", 2.0)],
            "Erin": [need("Erin", "uldaman", 1.0)],
        }
        out = plan([self.old, self.young, *company(4), *other], needs=needs)
        self.assertEqual(askers(out), ["Dane", "Erin"])

    def test_one_member_in_need_asks_once(self):
        needs = {"Dane": [need("Dane", "deadmines", 2.0)]}
        out = plan([self.young, *company(4)], needs=needs)
        self.assertEqual(askers(out), ["Dane"])

    def test_switch_off_posts_the_two_strongest_needs_for_one_door(self):
        needs = {
            "Cole": [need("Cole", "maraudon-orange", 1.0)],
            "Dane": [need("Dane", "deadmines", 3.0)],
            "Ally0": [need("Ally0", "deadmines", 2.0)],
        }
        with unittest_env(gs.SEATS_LEVEL_FIRST_ENV, "off"):
            out = plan([self.old, self.young, *company(4)], needs=needs)
        self.assertEqual(
            [(p.asker, p.target) for p in out.posts],
            [("Dane", "deadmines"), ("Ally0", "deadmines")],
        )


class unittest_env:
    """Set one environment variable for a block and restore it after."""

    def __init__(self, key, value):
        self.key, self.value = key, value

    def __enter__(self):
        import os

        self.old = os.environ.get(self.key)
        os.environ[self.key] = self.value

    def __exit__(self, *exc):
        import os

        if self.old is None:
            os.environ.pop(self.key, None)
        else:
            os.environ[self.key] = self.old


if __name__ == "__main__":
    unittest.main()
