"""A quester buys a held quest's item from a vendor (#2002).

Look To The Stars (quest 174) asks for one Bronze Tube (item 4371). The best
droppers outside Gnomeregan give it in 0.87 to 1.9 percent of kills, and a
vendor near the quest's giver in Duskwood sells it for 800 copper, two in stock
every three hours.

Oracles: the item, the price, the stock and the spots are acore_world rows
(item_template, npc_vendor, creature) read 2026-12-30. The refusal words are
mod-overseer's own, from its buy verb. The bounds (a tenth of the purse, a free
slot, no buy for a quest that is not in the log) are the ticket's.
"""

import contextlib
import dataclasses
import pathlib
import unittest
from unittest import mock

import classquest
import followhold
import guildjobs
import questers
import test_quest_174_look_to_the_stars as stars
from ephemeral import lint
from ephemeral.miniyaml import loads
from test_guildsocial_bridge import bridge
from test_questers import ORC, ended, giver, quest

TUBE, PRICE = 4371, 800
DARKSHIRE_SHOP, RATCHET_SHOP = 3133, 3495
ALLIANCE_BIT, HORDE_BIT = 2, 4
DECREE = (
    pathlib.Path(__file__).resolve().parent.parent
    / "data"
    / "decrees"
    / "look-to-the-stars-quest-174-buys-its-tube.yaml"
)
BOX = (
    "After the change ships, the quest ledger shows completion or an explained reason."
)


def shop(entry, x, y, map_id=0, **kw):
    row = {
        "item": TUBE,
        "guid": entry * 10,
        "entry": entry,
        "name": "Vendor %d" % entry,
        "map_id": map_id,
        "x": x,
        "y": y,
        "z": 40.0,
        "price": PRICE,
        "buy_count": 1,
        "faction_group": 0,
        "enemy_group": 0,
    }
    row.update(kw)
    return row


SHOPS = (
    shop(DARKSHIRE_SHOP, -10587, -1272),
    shop(RATCHET_SHOP, -838, -3725, map_id=1),
)


def world(shops=SHOPS, **kw):
    return dataclasses.replace(
        stars.look_world(**kw), shops=questers.shops_by_item(shops)
    )


def buyer(**kw):
    base = dict(
        map_id=0,
        zone_id=stars.DUSKWOOD,
        x=-10575.0,
        y=-1320.0,
        money=20000,
        free_slots=4,
    )
    base.update(kw)
    return stars.holder(**base)


def tried(command, status="error", reason="", age=5):
    return questers.Attempt("Mirra", command, status, reason=reason, age_minutes=age)


BUY = "entry:%d count:1 max:%d" % (TUBE, PRICE)
WALK = "walk-to-vendor item:%d cap:300" % TUBE


def move_of(member, cat=None, rows=(), **kw):
    return questers.plan(
        cat or world(), member, questers.Clock(), 0.0, tried=rows, **kw
    ).move


def kind_of(*args, **kw):
    return getattr(move_of(*args, **kw), "kind", None)


class TheBuy(unittest.TestCase):
    def test_a_holder_beside_the_shop_walks_there_and_buys_the_one_tube(self):
        member = buyer()
        move = move_of(member)
        self.assertEqual((move.kind, move.quest), (questers.BUY, 174))
        self.assertEqual(move.spot.entry, DARKSHIRE_SHOP)
        step = questers.step_for(member, move, 300, world().quest(174))
        self.assertEqual([(r.kind, r.command) for r in step.rows], [("buy", BUY)])
        self.assertEqual(step.walk.kind, "buy")
        self.assertTrue(step.walk.command.startswith("walk-to-vendor item:%d" % TUBE))

    def test_its_rows_are_read_back_as_the_questers_own_attempts(self):
        member = buyer()
        step = questers.step_for(member, move_of(member), 300, None)
        rows = [
            {
                "id": i,
                "target_name": "Mirra",
                "command": r.command,
                "source": r.source,
                "status": "pending",
                "result": None,
                "age": 1,
            }
            for i, r in enumerate((step.walk, *step.rows), 1)
        ]
        self.assertEqual(len(questers.attempts(rows)), 2)
        self.assertNotEqual(kind_of(member, rows=questers.attempts(rows)), questers.BUY)

    def test_a_rare_drop_is_bought_even_with_a_dropper_nearer(self):
        # Beside the Machine Smiths: 0.87 percent a kill, the shop 4500 yards off.
        member = buyer(map_id=1, zone_id=17, x=1610.0, y=150.0, level=22)
        self.assertEqual(move_of(member).spot.entry, RATCHET_SHOP)

    def test_a_fair_drop_nearer_than_the_shop_is_hunted(self):
        loot = [{"item": TUBE, "entry": 3993, "chance": 40.0}]
        member = buyer(map_id=1, zone_id=17, x=1610.0, y=150.0, level=22)
        self.assertEqual(kind_of(member, world(loot=loot)), classquest.HUNT)

    def test_a_fair_drop_farther_than_the_shop_is_bought(self):
        loot = [{"item": TUBE, "entry": 3993, "chance": 40.0}]
        member = buyer(map_id=1, zone_id=17, x=-830.0, y=-3700.0, level=22)
        self.assertEqual(kind_of(member, world(loot=loot)), questers.BUY)

    def test_the_aim_is_bought_for_too(self):
        self.assertEqual(kind_of(buyer(), aim=174), questers.BUY)


class NoBuy(unittest.TestCase):
    def refuse(self, member, cat=None, rows=()):
        self.assertNotEqual(kind_of(member, cat, rows), questers.BUY)

    def test_a_quest_not_in_the_log_buys_nothing(self):
        self.refuse(buyer(quest_log={}))

    def test_the_tube_in_the_counter_or_in_the_bags_buys_nothing(self):
        self.refuse(buyer(tubes=1))
        self.refuse(buyer(carried=frozenset({TUBE})))

    def test_the_price_is_at_most_a_tenth_of_the_purse(self):
        self.assertEqual(kind_of(buyer(money=PRICE * 10)), questers.BUY)
        self.refuse(buyer(money=PRICE * 10 - 1))
        self.refuse(buyer(money=None))

    def test_a_price_over_the_cap_is_not_paid_by_a_rich_member(self):
        rich = buyer(money=10**8)
        at_cap = shop(DARKSHIRE_SHOP, -10587, -1272, price=questers.BUY_MAX_COPPER)
        over = dict(at_cap, price=questers.BUY_MAX_COPPER + 1)
        self.assertEqual(kind_of(rich, world(shops=(at_cap,))), questers.BUY)
        self.refuse(rich, world(shops=(over,)))

    def test_no_free_slot_or_an_unread_bag_buys_nothing(self):
        self.refuse(buyer(free_slots=0))
        self.refuse(buyer(free_slots=None))

    def test_a_shop_of_the_other_side_is_none(self):
        for mark in ({"enemy_group": ALLIANCE_BIT}, {"faction_group": HORDE_BIT}):
            theirs = (shop(DARKSHIRE_SHOP, -10587, -1272, **mark),)
            self.refuse(buyer(), world(shops=theirs))
            self.assertEqual(
                kind_of(buyer(race=ORC), world(shops=theirs)), questers.BUY
            )

    def test_a_shop_on_the_other_continent_is_none(self):
        self.refuse(buyer(), world(shops=SHOPS[1:]))

    def test_a_grouped_follower_s_buy_walk_is_held(self):
        # The family's order moves its followers: a sale walk has a pass here
        # (#1962), a buy has none.
        step = questers.step_for(buyer(), move_of(buyer()), 300, None)
        group = followhold.Group(guid=1, leader_guid=2, leader="Grug")
        sale = guildjobs.action_of(step.walk.source) == questers.SELL_WALK_ACTION
        self.assertTrue(
            followhold.Holds().held(
                "Mirra", step.walk.command, group, 0.0, sale=sale, bank=False
            )
        )


class TheWait(unittest.TestCase):
    def waits(self, minutes, *row, **kw):
        """The buy waits `minutes` after `row`, and is planned again then."""
        self.assertNotEqual(
            kind_of(buyer(), rows=(tried(*row, age=minutes - 1, **kw),)), questers.BUY
        )
        self.assertEqual(
            kind_of(buyer(), rows=(tried(*row, age=minutes, **kw),)), questers.BUY
        )

    def test_an_empty_stock_waits_the_three_hours_of_the_slowest_restock(self):
        self.waits(180, BUY, "error", "vendor is out of stock")

    def test_a_bought_tube_is_not_bought_again_before_the_log_is_saved(self):
        self.waits(questers.BUY_RETRY_MINUTES, BUY, "delivered")

    def test_a_walk_that_failed_waits(self):
        self.waits(
            questers.BUY_RETRY_MINUTES, WALK, "unchanged", "did not reach the vendor"
        )

    def test_a_refusal_no_wait_mends_holds_for_the_whole_day_that_is_read(self):
        for reason in (
            "price exceeds the cap the row set",
            "item is for the other faction",
            "item is not bought with gold",
        ):
            row = tried(BUY, "error", reason, age=23 * 60)
            self.assertNotEqual(kind_of(buyer(), rows=(row,)), questers.BUY)

    def test_another_item_s_row_holds_nothing(self):
        # 43710 begins with the tube's digits.
        for command in ("entry:43710 count:1 max:9", "walk-to-vendor item:43710"):
            self.assertEqual(kind_of(buyer(), rows=(tried(command),)), questers.BUY)


class TheCount(unittest.TestCase):
    def test_a_stack_of_five_is_bought_once_for_a_need_of_four(self):
        offer = questers.shops_by_item(
            (shop(DARKSHIRE_SHOP, -10587, -1272, price=100, buy_count=5),)
        )[TUBE][0]
        self.assertEqual(questers.purchases(offer, 4), 1)
        self.assertEqual(questers.purchases(offer, 6), 2)


class TheWorldRows(unittest.TestCase):
    def test_a_row_without_a_gold_price_or_a_spot_is_no_shop(self):
        self.assertEqual(
            questers.shops_by_item([shop(1, 0, 0, price=0), shop(2, None, 0)]), {}
        )

    def test_the_read_takes_gold_lines_of_real_spawns_only(self):
        sql = questers.SHOP_SQL
        self.assertIn("nv.ExtendedCost = 0", sql)
        self.assertIn("game_event_creature", sql)
        self.assertIn("{items}", sql)

    def test_the_purse_is_read_with_the_member(self):
        self.assertIn("c.money", questers.MEMBERS_SQL)
        self.assertEqual(
            questers.members_from_rows(
                [
                    {
                        "guid": 1,
                        "name": "Mirra",
                        "class_id": 5,
                        "race": 1,
                        "level": 22,
                        "money": 900,
                    }
                ],
                [],
                [],
                [],
                [],
            )[0].money,
            900,
        )

    def test_the_bridge_reads_the_shops_of_the_items_its_quests_ask_for(self):
        row = quest(174, stars.DUSKWOOD, 25, min_level=20)
        row.update(item1=TUBE, item_count1=1)
        world_rows = {
            "quester quests": [row],
            "quester quest givers": [giver(174, "start", 1, 276, 0.0, 0.0)],
        }
        asked = {}

        def class_rows(_cur, what, sql, key, values):
            asked[what] = (sql, key, set(values))
            return list(SHOPS) if what == "quester shops" else []

        def job_read(_cur, what, sql, params=()):
            if sql == questers.STARTERS_SQL:
                return [{"quest": 174, "kind": "creature", "entry": 276}]
            if sql == questers.ENDERS_SQL:
                return [ended(174, 276)]
            if sql == questers.QUESTS_SQL:
                return [row]
            return world_rows.get(what, [])

        conn = mock.MagicMock()
        with mock.patch.multiple(
            bridge,
            _QUESTER_CATALOGUE=None,
            _connect=lambda: contextlib.nullcontext(conn),
            _class_rows=class_rows,
            _job_read=job_read,
        ):
            cat = bridge._quester_catalogue()
        self.assertEqual(asked["quester shops"], (questers.SHOP_SQL, "items", {TUBE}))
        self.assertEqual(len(cat.shops[TUBE]), len(SHOPS))


class TheProvingWorld(unittest.TestCase):
    """The decree's start is one from which the planner makes the buy it counts."""

    @classmethod
    def setUpClass(cls):
        cls.text = DECREE.read_text(encoding="utf-8")
        cls.doc = loads(cls.text)
        cls.seed = cls.doc["cast"][0]["set"]

    def test_it_lints_and_names_the_box(self):
        self.assertEqual(lint.lint_text(self.text), [])
        self.assertEqual(
            self.doc["proves"],
            [{"repo": "quadseven/wow-overseer", "issue": 2002, "criterion": BOX}],
        )

    def test_the_quest_is_the_aim_from_the_first_second(self):
        self.assertEqual(self.seed["quests"], {"174": "incomplete"})
        self.assertIn(
            {"at": "0s", "quest_aim": {"who": "Mirra", "quest": 174}}, self.doc["act"]
        )

    def test_from_that_start_the_planner_buys_the_tube(self):
        # The giver's spot, a creature row of acore_world.
        member = buyer(
            x=-10581.1,
            y=-1321.31,
            level=self.seed["level"],
            money=self.seed["money"],
            free_slots=self.seed["free_backpack_slots"],
        )
        move = move_of(member, aim=174)
        self.assertEqual((move.kind, move.quest), (questers.BUY, 174))
        row = questers.step_for(member, move, 300, None).rows[0]
        bought = self.doc["observe"][-2]
        self.assertEqual(bought["name"], "the-quester-bought-the-tube")
        self.assertIn("command LIKE 'entry:%d %%'" % TUBE, bought["sql"])
        self.assertIn("source = '%s'" % row.source, bought["sql"])
        self.assertTrue(row.command.startswith("entry:%d " % TUBE))


if __name__ == "__main__":
    unittest.main()
