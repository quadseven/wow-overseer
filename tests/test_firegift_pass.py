"""The bridge around the fire resistance gifts (#4768).

A seat's own best piece is refused by every writer that lets go of an item,
without a raid order. A planned gift goes ahead of the spec score's routes, is
not sold while it waits, and comes out of its holder's bank and stays out.
"""

import types
import unittest
from dataclasses import replace
from unittest import mock

import bank
import firegift
import gearroutingread
import guildjobs
import itemplan_route
import keep
import seatbags
from test_firegift import CHEST, HEAD, fire, healer, other
from test_fireoutfit_keep import WRITERS, candidate, row
from test_fireoutfit_pass import OutfitCase
from test_guild_seat_bags import BANKER, SEAT, carried
from test_guildjobs import member, only_step, plan
from test_guildsocial_bridge import bridge

BEST, FREE = 11, 77


class NoWriterLetsASeatsBestGo(OutfitCase):
    def setUp(self):
        super().setUp()
        self.queue = []  # no raid order stands
        self.patch(
            _FIRE_BEST=keep.Keep(bridge._fetch_fire_best, clock=lambda: 0.0),
            _FIRE_GIFTS={},
            _epic_blocks=lambda *a, **k: False,
            _loot_policy_blocks=lambda *a, **k: (None, True),
            _quest_log_holds=lambda *a: False,
            _held_as_follower=lambda *a: False,
            _insert_give_once=self.give_once,
        )

    def give_once(self, *args, **kwargs):
        self.db.execute("INSERT INTO overseer_command (command) VALUES ('given')")
        return 1

    def written(self, writer, guid):
        self.db.execute("DELETE FROM overseer_command")
        writer(guid)
        return len(self.orders())

    def test_each_writer(self):
        for name, writer in WRITERS.items():
            if name in ("own bank", "corps bank", "crafter bank"):
                continue
            with self.subTest(writer=name):
                self.assertEqual(0, self.written(writer, BEST))
                self.assertEqual(1, self.written(writer, FREE))

    def test_its_own_bank_may_have_it(self):
        self.assertEqual(1, self.written(WRITERS["own bank"], BEST))

    def test_a_failed_read_keeps_the_operators_list(self):
        self.db.execute("INSERT INTO overseer_keep VALUES ('Testbear', 0, ?)", (FREE,))
        self.patch(_fetch_wearers=mock.Mock(side_effect=OSError("gone")))
        self.assertTrue(bridge._KEEP.blocks("Testbear", "guid:%d" % FREE))

    def test_a_waiting_gift_is_not_sold_listed_or_broken_down(self):
        bridge._note_fire_gifts(
            firegift.Gifts(
                routes=(
                    types.SimpleNamespace(guid=FREE, holder="Testbear", wearer="Mendy"),
                )
            )
        )
        for writer in (
            lambda g: bridge._insert_sell(candidate(g)),
            lambda g: bridge._insert_auction("Testbear", "list guid:%d" % g),
            lambda g: bridge._insert_corps_row(
                "Testbear", row("disenchant", "guid:%d count:1" % g)
            ),
            lambda g: bridge._insert_crafter_row(
                "Testbear", "guid:%d count:1" % g, "disenchant", "t"
            ),
        ):
            self.assertEqual(0, self.written(writer, FREE))
            self.assertEqual(1, self.written(writer, 78))
        self.assertEqual(1, self.written(WRITERS["route"], FREE))


MEMBERS = [healer("Ann"), other("Zed")]


class TheRoutingPass(unittest.TestCase):
    def report(self, gear, banked=(), seats=None, **broken):
        fields = dict(
            _fire_seat_roles=lambda: {"Ann": "healer"} if seats is None else seats,
            _read_banked_fire=lambda names: list(banked),
            _FIRE_GIFTS={},
        )
        fields.update(broken)
        with mock.patch.multiple(bridge, **fields):
            report = bridge._routing_report(["Zed"], MEMBERS, gear, [], (), frozenset())
            return report, dict(bridge._FIRE_GIFTS)

    def test_the_gift_is_routed_and_noted(self):
        hood = fire("Fire Hood", HEAD, 10, holder="Zed", guid=5)
        report, noted = self.report([hood])
        self.assertEqual(
            [("Zed", "Ann", 5)], [(r.holder, r.wearer, r.guid) for r in report.routes]
        )
        self.assertEqual({("Zed", 5)}, set(noted["pieces"]))

    def test_a_banked_gift_is_noted_and_not_routed_yet(self):
        hood = fire("Fire Hood", HEAD, 10, holder="Zed", guid=5)
        report, noted = self.report([], banked=[hood])
        self.assertEqual((), report.routes)
        self.assertEqual({("Zed", 5): "Ann"}, noted["pieces"])

    def test_the_spec_score_does_not_send_a_seats_best_away(self):
        """Zed, no seat, would wear Ann's robe by the spec score."""
        robe = fire(
            "Fire Robe",
            CHEST,
            10,
            holder="Ann",
            guid=6,
            level=60,
            stats=((5, 60), (7, 60)),
        )
        better = fire(
            "Best Robe",
            CHEST,
            1,
            holder="Ann",
            slot=4,
            level=80,
            stats=((5, 400), (7, 400), (6, 400)),
        )
        report, _ = self.report([robe, better], seats={})
        self.assertEqual(["Zed"], [r.wearer for r in report.routes])
        report, _ = self.report([robe, better])
        self.assertEqual((), report.routes)

    def test_a_failed_read_leaves_the_other_routes(self):
        robe = fire("Robe", CHEST, 0, holder="Ann", guid=6, level=60, stats=((5, 60),))
        better = fire(
            "Best Robe",
            CHEST,
            0,
            holder="Ann",
            slot=4,
            level=80,
            stats=((5, 400), (7, 400), (6, 400)),
        )
        report, _ = self.report(
            [robe, better], _read_banked_fire=mock.Mock(side_effect=OSError("gone"))
        )
        self.assertEqual(["Zed"], [r.wearer for r in report.routes])


GIFT = firegift.Gifts(
    routes=(types.SimpleNamespace(guid=5, holder="Zed", wearer="Ann"),)
)


class TheBankPlan(unittest.TestCase):
    def test_the_bank_read_takes_the_bank_slots_alone(self):
        self.assertIn("ci.slot BETWEEN 39 AND 66", gearroutingread.BANKED_FIRE)
        self.assertIn("bag.slot BETWEEN 67 AND 73", gearroutingread.BANKED_FIRE)
        self.assertNotIn("ci.slot < 19)", gearroutingread.BANKED_FIRE)
        self.assertNotIn("BETWEEN 19 AND", gearroutingread.BANKED_FIRE)

    def test_the_item_plan_does_not_bank_a_gift_again(self):
        def move(guid):
            return bank.Move("Zed", bank.DEPOSIT, guid, "x", 1, "", bank.PERSONAL, 0)

        routed = itemplan_route.Routed((move(5), move(6)))
        with mock.patch.object(bridge, "_FIRE_GIFTS", {}):
            bridge._note_fire_gifts(
                firegift.Gifts(
                    routes=(types.SimpleNamespace(guid=5, holder="Zed", wearer="Ann"),)
                )
            )
            self.assertEqual({5: "Ann"}, bridge._fire_gift_routes(["Zed"]))
            self.assertEqual({}, bridge._fire_gift_routes(["Bork"]))
            left = bridge._without_fire_gifts(routed, ["Zed"])
        self.assertEqual([6], [m.guid for m in left.moves])

    def test_a_banked_gift_is_taken_out_by_the_plan(self):
        """The whole `_plan_bank`, its reads stood in for."""
        taken = {}

        def storage_from(*args, routed, **kwargs):
            taken.update(routed)
            raise LookupError("far enough")

        with (
            mock.patch.object(bridge, "_FIRE_GIFTS", {}),
            mock.patch.object(bridge.bank, "storage_from", storage_from),
            mock.patch.multiple(
                bridge,
                _bank_plan_leaves=lambda names: ({}, False, {}),
                _crafter_plan=lambda names: types.SimpleNamespace(routed={}),
                _bank_forecast=lambda names: types.SimpleNamespace(over_target={}),
                **{
                    name: lambda *a, **k: {}
                    for name in (
                        "_fetch_bank_items",
                        "_fetch_trade_skills",
                        "_worked_by",
                        "_fetch_guild_bank_setup",
                        "_bank_role_routes",
                        "_banked_surplus_leaves",
                        "_tidy_routes",
                        "_withdrawn_for_sale_routes",
                        "_withdrawn_book_routes",
                        "_bank_policy",
                        "_bank_spare",
                        "_craft_plans_of",
                        "_bank_dropped_second_sets",
                        "_bank_plan_stays",
                        "_fetch_lock_pickers",
                    )
                },
            ),
        ):
            bridge._note_fire_gifts(GIFT)
            with self.assertRaises(LookupError):
                bridge._plan_bank(["Zed"])
        self.assertEqual({5: "Ann"}, taken)

    def test_an_old_plan_counts_no_more(self):
        with mock.patch.object(bridge, "_FIRE_GIFTS", {}):
            bridge._note_fire_gifts(
                firegift.Gifts(
                    routes=(types.SimpleNamespace(guid=5, holder="Zed", wearer="Ann"),)
                )
            )
            bridge._FIRE_GIFTS["at"] -= bridge.FIRE_GIFT_SECONDS + 1
            self.assertEqual({}, bridge._fire_gift_routes(["Zed"]))


class TheGuildJobPass(unittest.TestCase):
    def test_the_relief_hands_each_member_its_banked_gift(self):
        one = member(SEAT, role=guildjobs.RAIDER, free_slots=12, bag_slots=36)
        gift = types.SimpleNamespace(guid=5, holder=SEAT, wearer="Ann")
        with (
            mock.patch.object(bridge, "_FIRE_GIFTS", {}),
            mock.patch.object(bridge, "_fetch_banker_spots", lambda maps: [BANKER]),
            mock.patch.object(
                bridge.seatbags, "relieve", lambda members, *a, **k: (members, ())
            ),
        ):
            bridge._note_fire_gifts(firegift.Gifts((gift,), from_bank={5: "Ann"}))
            ((out,), _lines) = bridge._seat_bag_relief([one], 3000.0)
        self.assertEqual((5,), out.banked_gifts)


class AGuildMemberFetchesItsBankedGift(unittest.TestCase):
    """A member no roster bank pass serves takes the piece out by itself."""

    def member(self, role=guildjobs.RAIDER, gifts=((SEAT, 5),), **over):
        base = dict(role=role, level=60, free_slots=12, bag_slots=36, alive=True)
        one = member(SEAT, **{**base, **over})
        (out,) = seatbags.attach_gifts(
            [one], frozenset(gifts), lambda maps: [BANKER], 3000.0
        )
        return out

    def step(self, one):
        return guildjobs.seat_loop_first(one, None, (), 3000.0)

    def test_it_walks_to_the_banker_and_takes_the_piece_out(self):
        step = self.step(self.member())
        self.assertEqual(["withdraw guid:5"], [r.command for r in step.rows])
        self.assertEqual("bank", step.rows[0].kind)
        self.assertIn("creature:777", step.walk.command)

    def test_a_member_without_a_seat_is_planned_too(self):
        for role in (guildjobs.RAIDER, guildjobs.MAINTENANCE):
            with self.subTest(role):
                step = only_step(plan([self.member(role)]), SEAT)
                self.assertEqual(["withdraw guid:5"], [r.command for r in step.rows])

    def test_nobody_goes_without_a_gift_room_or_a_banker(self):
        self.assertIsNone(self.step(self.member(gifts=(("Zork", 5),))))
        self.assertIsNone(self.step(self.member(free_slots=1)))
        self.assertIsNone(self.step(self.member(map_id=429)))
        self.assertIsNone(self.step(self.member(in_combat=True)))

    def test_the_family_is_left_to_its_own_bank_pass(self):
        self.assertEqual((), self.member(guildjobs.FAMILY).banked_gifts)

    def test_it_is_not_asked_again_inside_the_cooldown(self):
        asked = guildjobs.Recent(SEAT, guildjobs.SEAT_BANK_ACTION, 5.0)
        self.assertIsNone(
            guildjobs.seat_loop_first(self.member(), None, (asked,), 3000.0)
        )

    def test_a_gift_in_the_bags_is_not_banked_again(self):
        one = replace(
            member(SEAT, role=guildjobs.RAIDER, free_slots=2, bag_slots=36),
            plan_bank=(carried(5), carried(6)),
            banker=BANKER,
        )
        (out,) = seatbags.attach_gifts(
            [one], frozenset(), lambda maps: [], 3000.0, gifts={(SEAT, 5)}
        )
        self.assertEqual([6], [c.guid for c in out.plan_bank])


if __name__ == "__main__":
    unittest.main()
