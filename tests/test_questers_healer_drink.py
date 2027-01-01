"""A quester of a class that drinks buys its own drink (#2422).

The guild jobs pass buys the members' food and drink and drives no quester; the
questers' pass bought none. At first only the healers among them did, and only
at their last cup: a walk that could not start then left them dry for hours.
"""

import unittest
from unittest import mock

import guildjobs
import keep
import questers
import raidteams
import restsupply
from test_guildsocial_bridge import bridge
from test_questers_bridge import Pass, quester
from test_questers_sell import GREY

HEALER = "Mirra"
FIGHTER = next(
    q.name for party in raidteams.QUESTERS.values() for q in party if q.role != "healer"
)
WARRIOR, MAGE, WARLOCK = 1, 8, 9
INN = (
    dict(
        vendor=295,
        vendor_name="Innkeeper Test",
        map_id=0,
        yards=40.0,
        entry=159,
        item_name="Refreshing Spring Water",
        price=25,
        buy_count=5,
        required_level=1,
        category=restsupply.DRINK_CATEGORY,
        enemy_group=0,
    ),
)


def mirra(**kw):
    return quester(HEALER, **{**dict(level=60, money=50000, free_slots=4), **kw})


def step(member=None, rations=(20, 0), offer=INN, recent=()):
    return questers.drink_step(member or mirra(), rations, offer, recent, 0)[0]


class TheDrinkStep(unittest.TestCase):
    def test_a_healer_without_drink_walks_to_a_vendor_and_buys(self):
        got = step()
        self.assertEqual((got.holder, got.action), (HEALER, restsupply.ACTION))
        self.assertTrue(got.walk.command.startswith("walk-to-vendor item:159"))
        self.assertEqual({r.kind for r in got.rows}, {"buy"})

    def test_a_caster_that_heals_nobody_buys_too(self):
        for class_id in (MAGE, WARLOCK):
            caster = quester(
                FIGHTER, level=60, money=50000, free_slots=4, class_id=class_id
            )
            self.assertEqual(step(caster).action, restsupply.ACTION)

    def test_it_buys_before_the_last_drink_is_gone(self):
        low = restsupply.LOW_UNITS
        self.assertEqual(step(rations=(20, low - 1)).action, restsupply.ACTION)
        self.assertIsNone(step(rations=(20, low)))
        self.assertFalse(questers.short_of_drink((20, low)))

    def test_nothing_is_bought(self):
        tried = guildjobs.Recent(
            name=HEALER, action=restsupply.ACTION, age_minutes=5, status="applied"
        )
        for why, kw in {
            "it carries enough drink": dict(rations=(0, 5)),
            "its rations are unread": dict(rations=None),
            "no vendor was read": dict(offer=()),
            "it just bought": dict(recent=[tried]),
            "its class does not drink": dict(member=mirra(class_id=WARRIOR)),
            "its purse is unread": dict(member=mirra(money=None)),
            "it fights": dict(member=mirra(in_combat=True)),
            "it is dead": dict(member=mirra(alive=False)),
            "it is offline": dict(member=mirra(online=False)),
            "its place is unread": dict(member=mirra(x=None)),
            "full bags wait for the sale": dict(member=mirra(free_slots=0)),
            "its bags' room is unread": dict(member=mirra(free_slots=None)),
        }.items():
            with self.subTest(why=why):
                self.assertIsNone(step(**kw))


class ThroughTheBridge(unittest.TestCase):
    def go(self, member, rations=(20, 0), error=None):
        run = Pass([member])
        read = mock.Mock(return_value=({member.name: rations}, ()), side_effect=error)
        with mock.patch.multiple(
            bridge,
            _fetch_quester_rations=read,
            _fetch_supply_vendors=lambda here, cap: list(INN),
        ):
            run.run()
        return [s.action for s in run.started], read

    def test_the_pass_starts_the_drink_step_in_the_moves_place(self):
        self.assertEqual(self.go(mirra())[0], [restsupply.ACTION])

    def test_a_healer_with_full_bags_goes_on_to_its_sale(self):
        full = mirra(free_slots=0)
        with (
            mock.patch.object(
                bridge, "_fetch_quester_bags", lambda names: ({HEALER: (GREY,)}, {}, ())
            ),
            mock.patch.object(bridge, "_KEEP", mock.Mock(now=keep.Reservations)),
            mock.patch.object(bridge, "_loot_policy_blocks", lambda *a, **k: None),
        ):
            self.assertEqual(self.go(full)[0], [questers.SELL_ACTION])

    def test_a_healer_with_drink_makes_its_move(self):
        self.assertNotIn(restsupply.ACTION, self.go(mirra(), (20, 5))[0])

    def test_the_pass_starts_it_for_a_caster_with_a_little_drink(self):
        mage = quester(FIGHTER, level=60, money=50000, free_slots=4, class_id=MAGE)
        self.assertEqual(self.go(mage, (20, 2))[0], [restsupply.ACTION])

    def test_no_rations_are_read_for_a_party_without_a_buyer(self):
        _, read = self.go(mirra(class_id=WARRIOR))
        read.assert_not_called()

    def test_a_failed_read_does_not_stop_the_pass(self):
        with self.assertLogs(bridge.log, "ERROR"):
            started, _ = self.go(mirra(), error=bridge.pymysql.err.MySQLError("gone"))
        self.assertNotIn(restsupply.ACTION, started)


if __name__ == "__main__":
    unittest.main()
