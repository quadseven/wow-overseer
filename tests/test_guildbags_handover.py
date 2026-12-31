"""A raid seat's spare bag is posted to the seat that wears the least (#3731).

A bag no larger than any its owner wears is cargo: it takes a place and gives
none. In the same guild other seats wear bags of six slots, or none at all.
"""

import unittest
from types import SimpleNamespace
from unittest import mock

import bag_upgrade
import guildbags
import guildjobs
import guildroute
from test_guildjobs import member

HERE = guildroute.FAR_WALK_YARDS


def seat(name, **changes):
    facts = dict(role=guildjobs.RAIDER, level=60, money=90000, free_slots=9)
    return member(name, **{**facts, "bag_slots": 72, **changes})


def bags(name, worn=(14, 14, 14, 14), spare=(), **changes):
    """What `name` wears and carries; a spare is a size or a Bag's facts."""
    base = 1000 * (sum(ord(c) for c in name))
    loose = []
    for n, facts in enumerate(spare):
        facts = facts if isinstance(facts, dict) else {"slots": facts}
        made = {"name": "Sack of %d" % facts["slots"], "guid": base + n, "entry": 7}
        loose.append(bag_upgrade.Bag(**{**made, **facts}))
    return bag_upgrade.Member(
        name,
        4,
        worn=tuple(
            bag_upgrade.Bag("Worn", size, guid=base + 100 + n, entry=8, position=19 + n)
            for n, size in enumerate(worn)
        ),
        carried=tuple(loose),
        **changes,
    )


class WhoGetsTheBag(unittest.TestCase):
    def posts(self, seats, containers, in_post=(), busy=(), recent=()):
        steps = guildbags.handovers(seats, containers, in_post, busy, recent, HERE)
        return {
            giver: [(r.target_arg, r.command.split()[1]) for r in found.step.rows]
            for giver, found in steps.items()
        }

    def takers(self, *args, **kw):
        return [t for rows in self.posts(*args, **kw).values() for t, _ in rows]

    def test_the_seat_without_a_bag_comes_before_the_one_with_small_bags(self):
        seats = [seat("Abel"), seat("Bert"), seat("Cora")]
        have = [
            bags("Abel", spare=(12,)),
            bags("Bert", worn=(6, 6, 6, 6)),
            bags("Cora", worn=()),
        ]
        self.assertEqual(self.takers(seats, have), ["Cora"])

    def test_the_largest_spare_goes_to_the_seat_with_the_least(self):
        seats = [seat("Abel"), seat("Bert"), seat("Cora"), seat("Dora")]
        have = [
            bags("Abel", spare=(8,)),
            bags("Bert", spare=(12,)),
            bags("Cora", worn=(6, 6, 6, 6)),
            bags("Dora", worn=()),
        ]
        posts = self.posts(seats, have)
        self.assertEqual([t for t, _ in posts["Bert"]], ["Dora"])
        self.assertEqual([t for t, _ in posts["Abel"]], ["Cora"])

    def test_one_giver_posts_several_bags_in_one_walk_one_to_each_seat(self):
        seats = [seat("Abel"), seat("Bert"), seat("Cora")]
        have = [
            bags("Abel", spare=(12, 12, 12)),
            bags("Bert", worn=()),
            bags("Cora", worn=(6, 6, 6, 6)),
        ]
        self.assertEqual(sorted(self.takers(seats, have)), ["Bert", "Cora"])
        found = guildbags.handovers(seats, have, (), (), (), HERE)["Abel"].step
        self.assertIn("mailbox", found.walk.command)
        self.assertEqual({r.kind for r in found.rows}, {"mail"})

    def test_a_bag_the_owner_would_wear_itself_stays(self):
        seats = [seat("Abel"), seat("Bert")]
        for worn in ((8, 8, 8, 8), (14, 14, 14)):
            have = [bags("Abel", worn=worn, spare=(12,)), bags("Bert", worn=())]
            self.assertEqual(self.takers(seats, have), [], worn)

    def test_the_second_of_two_is_posted_when_the_owner_wears_only_one(self):
        seats = [seat("Abel"), seat("Bert")]
        have = [bags("Abel", worn=(14, 14, 14, 8), spare=(12, 12)), bags("Bert", ())]
        self.assertEqual(self.takers(seats, have), ["Bert"])

    def test_a_bag_that_brings_too_little_is_not_worth_the_walk(self):
        seats = [seat("Abel"), seat("Bert")]
        for size in (6, 8):
            have = [bags("Abel", spare=(size,)), bags("Bert", worn=(8, 8, 8, 8))]
            self.assertEqual(self.takers(seats, have), [], size)

    def test_a_filled_a_bound_and_a_special_bag_stay(self):
        seats = [seat("Abel"), seat("Bert")]
        for facts in ({"used": 1}, {"bound": True}, {"general": False}, {"guid": 0}):
            have = [
                bags("Abel", spare=({"slots": 12, **facts},)),
                bags("Bert", worn=()),
            ]
            self.assertEqual(self.takers(seats, have), [], facts)

    def test_a_seat_with_a_bag_in_the_post_or_in_its_pack_waits(self):
        seats = [seat("Abel"), seat("Bert")]
        have = [bags("Abel", spare=(12,)), bags("Bert", worn=(6, 6, 6, 6))]
        self.assertEqual(self.takers(seats, have, in_post={"Bert"}), [])
        have[1] = bags("Bert", worn=(12, 12, 12, 6), spare=(12,))
        self.assertEqual(self.takers(seats, have), [])

    def test_it_stays_in_the_guild_and_among_the_raid_seats(self):
        have = [bags("Abel", spare=(12,)), bags("Bert", worn=())]
        for other in (
            seat("Bert", guild="Another"),
            seat("Bert", role=guildjobs.MAINTENANCE),
        ):
            self.assertEqual(self.takers([seat("Abel"), other], have), [])
        giver = seat("Abel", role=guildjobs.MAINTENANCE)
        self.assertEqual(self.takers([giver, seat("Bert")], have), [])

    def test_only_a_giver_that_can_walk_and_pay_posts(self):
        have = [bags("Abel", spare=(12,)), bags("Bert", worn=())]
        for facts in (
            {"online": False},
            {"in_combat": True},
            {"alive": False},
            {"eligible": False},
            {"map_id": 429},
            {"money": guildjobs.POSTAGE_COPPER - 1},
        ):
            self.assertEqual(
                self.takers([seat("Abel", **facts), seat("Bert")], have), []
            )
        self.assertEqual(
            self.takers([seat("Abel"), seat("Bert")], have, busy={"Abel"}), []
        )

    def test_a_seat_that_is_away_or_busy_still_gets_its_letter(self):
        have = [bags("Abel", spare=(12,)), bags("Bert", worn=())]
        away = seat("Bert", online=False)
        self.assertEqual(
            self.takers([seat("Abel"), away], have, busy={"Bert"}), ["Bert"]
        )

    def test_the_purse_sets_how_many_letters_go(self):
        seats = [
            seat("Abel", money=guildjobs.POSTAGE_COPPER),
            seat("Bert"),
            seat("Cora"),
        ]
        have = [bags("Abel", spare=(12, 12)), bags("Bert", ()), bags("Cora", ())]
        self.assertEqual(len(self.takers(seats, have)), 1)

    def test_an_unread_seat_gets_and_gives_nothing(self):
        seats = [seat("Abel"), seat("Bert")]
        self.assertEqual(self.takers(seats, [bags("Abel", spare=(12,))]), [])


class TheBridgeAsksIt(unittest.IsolatedAsyncioTestCase):
    def row(self, holder, guid, slots, bag, slot):
        return dict(
            holder=holder, guid=guid, name="Sack", slots=slots, bag=bag, slot=slot,
            used=0, entry=7, subclass=0, instance_flags=0, bonding=0,
        )  # fmt: skip

    async def steps(self, seats, rows, in_post=frozenset(), busy=()):
        from test_guildsocial_bridge import bridge

        with (
            mock.patch.object(bridge, "_fetch_bag_state", return_value=rows),
            mock.patch.object(bridge, "_fetch_backpack_used", return_value={}),
            mock.patch.object(bridge, "_fetch_bag_vendors", return_value=[]),
            mock.patch.object(
                bridge, "_fetch_bags_in_post", return_value=in_post
            ) as post,
        ):
            steps = await bridge.Bridge._job_bag_steps(
                SimpleNamespace(), seats, (), set(busy), HERE
            )
        return steps, post

    async def test_the_spare_is_posted_also_to_a_seat_on_another_job(self):
        rows = [self.row("Abel", 10 + n, 14, 0, 19 + n) for n in range(4)]
        rows.append(self.row("Abel", 50, 12, 0, 23))
        seats = [seat("Abel"), seat("Bert", bag_slots=16)]
        steps, _ = await self.steps(seats, rows, busy={"Bert"})
        self.assertEqual(steps["Abel"].step.rows[0].target_arg, "Bert")
        self.assertIn("send item:50 ", steps["Abel"].step.rows[0].command)
        steps, _ = await self.steps(seats, rows, in_post=frozenset({"Bert"}))
        self.assertNotIn("Abel", steps)

    async def test_the_post_is_not_read_when_nobody_carries_a_bag(self):
        _, post = await self.steps([seat("Abel")], [])
        post.assert_not_called()

    def test_when_the_mail_cannot_be_read_everybody_waits(self):
        from test_guildsocial_bridge import bridge

        broken = bridge.pymysql.err.MySQLError("gone")
        with (
            mock.patch.object(bridge, "_connect", side_effect=broken),
            self.assertLogs("wow-overseer", "ERROR"),
        ):
            found = bridge._fetch_bags_in_post(["Abel", "Bert"])
        self.assertEqual(found, {"Abel", "Bert"})


if __name__ == "__main__":
    unittest.main()
