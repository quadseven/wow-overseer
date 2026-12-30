"""One copy of a piece is kept per member it upgrades (#4485).

The upgrade rule judged each copy alone, so a holder of twelve common shields
that upgrade one guildmate kept all twelve and had no room for a dungeon run.
The holder's further copies now fall to the policy's next rule. The relief at
the bag floor read only uncommon gear and up, so it never saw those shields,
and a grant it made was lost on the next pass: both are driven here too.

Expected values come from the ticket's own case (twelve copies, one member:
one kept, eleven let go) and from the policy order in lootpolicy's docstring.
"""

from __future__ import annotations

import itertools
import sqlite3
import types
import unittest
from unittest import mock

import bag_pressure
import disposition
import gearscore
import lootpolicy
from _stub_modules import PYMYSQL, fresh_import
from lootpolicy import BANK_OR_AUCTION, DISENCHANT, HOLD, UPGRADE, VENDOR
from test_bag_floor_vendor_sales import _gear
from test_loot_policy import EVERY_CLASS, piece, unread, yes

SHIELD = dict(quality=1, inventory_type=14, subclass=6, bonding=0, disenchant_id=0)
# What the vendor read says of a piece that is no quest item and no stock.
NOT_STOCK = dict(quest_item=False, reagent=False, profession_needed=False)
TWELVE = tuple(range(101, 113))
BOUND = 1


def copies(*guids, bound=()):
    found = [
        {
            "item_guid": guid,
            "instance_flags": BOUND if guid in bound else 0,
            "bonding": 2,
        }
        for guid in guids
    ]
    return lambda row: found


def verdict(guid, wanted, judge, **fields):
    row = piece(item_guid=guid, holder="Mule", holder_level=60, **fields)
    upgrade = wanted if callable(wanted) else yes(wanted)
    return lootpolicy.decide(row, EVERY_CLASS, upgrade, copies=judge)


def kept(guids, wanted, judge, **fields):
    return [
        g for g in guids if verdict(g, wanted, judge, **fields).route in (UPGRADE, HOLD)
    ]


class OneCopyPerMember(unittest.TestCase):
    def test_twelve_shields_and_one_member_keep_one(self):
        judge = copies(*TWELVE)
        routes = [verdict(g, ("Zrog",), judge, **SHIELD).route for g in TWELVE]
        # The ticket's box: one kept, eleven to the next rule, which sells a
        # common piece nobody would wear over their own.
        self.assertEqual(routes, [UPGRADE] + [VENDOR] * 11)

    def test_two_members_keep_two(self):
        judge = copies(*TWELVE)
        self.assertEqual(kept(TWELVE, ("Og", "Zrog"), judge, **SHIELD), [101, 102])

    def test_an_uncommon_further_copy_is_sold_and_still_banked(self):
        # One member would wear it. The spare is sold and may still be banked.
        # The copy kept for that member is not sold.
        judge = copies(1, 2)
        fields = dict(quality=2, entry=9000, sell_price=2500)
        spare = verdict(2, ("Zrog",), judge, **fields)
        kept = verdict(1, ("Zrog",), judge, **fields)
        self.assertEqual(spare.route, VENDOR)
        self.assertTrue(spare.bankable)
        self.assertTrue(lootpolicy.allowed(spare, "sell"))
        self.assertTrue(lootpolicy.allowed(spare, lootpolicy.GUILD_DEPOSIT))
        self.assertEqual(kept.route, UPGRADE)
        self.assertFalse(lootpolicy.allowed(kept, "sell"))

    def test_a_single_copy_is_kept(self):
        self.assertEqual(verdict(7, ("Zrog",), copies(7)).route, UPGRADE)

    def test_a_ring_is_kept_twice_for_a_member_with_two_fingers(self):
        judge = copies(1, 2, 3)
        self.assertEqual(
            [verdict(g, ("Zrog",), judge, inventory_type=11).route for g in (1, 2, 3)],
            [UPGRADE, UPGRADE, BANK_OR_AUCTION],
        )


def _fire_catalog_entry() -> int:
    """One committed fire-plan piece, read from the plan's own list."""
    slots = gearscore.load_situational()["fire_resistance_by_slot"]["slots"]
    return int(slots["legs"][0]["id"])


class SpareUncommonCopiesLeave(unittest.TestCase):
    """A pile past the members who would wear it is sold and may still be banked.

    Twelve copies and one member: keep the first, sell the other eleven.
    A pile nobody would wear is the same, except nothing is kept as an upgrade.
    One copy alone stays on the shelf. A fire-plan piece and a row that
    carries fire resistance stay on the shelf. A rare spare stays on the shelf.
    """

    GREEN = dict(quality=2, entry=9000, sell_price=2500)

    def test_twelve_uncommon_copies_and_one_member_keep_one(self):
        judge = copies(*TWELVE)
        routes = [verdict(g, ("Zrog",), judge, **self.GREEN).route for g in TWELVE]
        self.assertEqual(routes, [UPGRADE] + [VENDOR] * 11)
        spare = verdict(TWELVE[1], ("Zrog",), judge, **self.GREEN)
        self.assertTrue(lootpolicy.allowed(spare, "sell"))
        self.assertTrue(lootpolicy.allowed(spare, lootpolicy.GUILD_DEPOSIT))
        self.assertTrue(lootpolicy.allowed(spare, lootpolicy.BANK_DEPOSIT))
        kept = verdict(TWELVE[0], ("Zrog",), judge, **self.GREEN)
        self.assertFalse(lootpolicy.allowed(kept, "sell"))

    def test_a_pile_nobody_would_wear_is_sold(self):
        judge = copies(1, 2, 3)
        routes = [verdict(g, (), judge, **self.GREEN).route for g in (1, 2, 3)]
        self.assertEqual(routes, [VENDOR, VENDOR, VENDOR])
        spare = verdict(2, (), judge, **self.GREEN)
        self.assertTrue(lootpolicy.allowed(spare, "sell"))
        self.assertTrue(lootpolicy.allowed(spare, lootpolicy.GUILD_DEPOSIT))

    def test_one_unwanted_copy_stays_on_the_shelf(self):
        alone = verdict(7, (), copies(7), **self.GREEN)
        self.assertEqual(alone.route, BANK_OR_AUCTION)
        self.assertFalse(lootpolicy.allowed(alone, "sell"))

    def test_a_fire_piece_in_the_pile_is_not_sold(self):
        judge = copies(1, 2)
        named = verdict(
            2, ("Zrog",), judge, quality=2, entry=_fire_catalog_entry(), sell_price=2500
        )
        self.assertNotEqual(named.route, VENDOR)
        self.assertFalse(lootpolicy.allowed(named, "sell"))
        carried = verdict(2, (), judge, **dict(self.GREEN, fire_res=12))
        self.assertNotEqual(carried.route, VENDOR)
        self.assertFalse(lootpolicy.allowed(carried, "sell"))
        kept = verdict(
            1, ("Zrog",), judge, quality=2, entry=_fire_catalog_entry(), sell_price=2500
        )
        self.assertEqual(kept.route, UPGRADE)
        self.assertFalse(lootpolicy.allowed(kept, "sell"))

    def test_a_rare_spare_stays_on_the_shelf(self):
        rare = verdict(
            2, ("Zrog",), copies(1, 2), quality=3, entry=9000, sell_price=2500
        )
        self.assertEqual(rare.route, BANK_OR_AUCTION)
        self.assertFalse(lootpolicy.allowed(rare, "sell"))

    def test_a_spare_with_no_price_stays_on_the_shelf(self):
        free = verdict(2, ("Zrog",), copies(1, 2), quality=2, entry=9000, sell_price=0)
        self.assertNotEqual(free.route, VENDOR)
        self.assertFalse(lootpolicy.allowed(free, "sell"))


class TheCopyThatCanReachTheMember(unittest.TestCase):
    def test_a_bound_copy_does_not_stand_in_for_a_free_one(self):
        # 1 is soulbound: only 2 can be handed to Zrog, and 3 is spare.
        judge = copies(1, 2, 3, bound=(1,))
        self.assertEqual(verdict(2, ("Zrog",), judge).route, UPGRADE)
        self.assertEqual(verdict(3, ("Zrog",), judge).route, BANK_OR_AUCTION)

    def test_the_holder_keeps_its_bound_copy_and_hands_on_the_free_one(self):
        judge = copies(1, 2, 3, bound=(3,))
        wanted = ("Mule", "Zrog")
        bound = verdict(3, wanted, judge, instance_flags=BOUND)
        self.assertEqual((bound.route, bound.wanted_by), (UPGRADE, ("Mule",)))
        self.assertEqual(verdict(1, wanted, judge).route, UPGRADE)
        self.assertEqual(verdict(2, wanted, judge).route, BANK_OR_AUCTION)

    def test_a_second_bound_copy_of_the_holders_upgrade_is_broken_down(self):
        judge = copies(1, 2, bound=(1, 2))
        bound = dict(instance_flags=BOUND)
        self.assertEqual(verdict(1, ("Mule",), judge, **bound).route, UPGRADE)
        self.assertEqual(verdict(2, ("Mule",), judge, **bound).route, DISENCHANT)


class AnUnreadFactKeepsEveryCopy(unittest.TestCase):
    def test_no_answer_keeps_all(self):
        half_read = [
            {"item_guid": 101, "instance_flags": 0, "bonding": None},
            *copies(*TWELVE[1:])(None),
        ]
        judges = {
            "no judge": None,
            "read failed": unread,
            "this copy is not in the list": copies(1, 2, 3),
            "a copy's binding is unread": lambda row: half_read,
        }
        for why, judge in judges.items():
            with self.subTest(why):
                self.assertEqual(kept(TWELVE, ("Zrog",), judge, **SHIELD), list(TWELVE))

    def test_an_unread_upgrade_judge_keeps_all(self):
        self.assertEqual(kept(TWELVE, unread, copies(*TWELVE), **SHIELD), list(TWELVE))


class Cursor:
    """The driver's cursor over a SQLite realm: %s placeholders, dict rows."""

    def __init__(self, db):
        self.db, self.rows = db, []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        self.rows = [dict(r) for r in self.db.execute(sql.replace("%s", "?"), params)]

    def fetchall(self):
        return self.rows


PLAIN = "0 0 0 "


class BridgeCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def patch(self, **returns):
        for name, value in returns.items():
            patcher = mock.patch.object(self.bridge, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)


class TheBridgeCountsTheHoldersBags(BridgeCase):
    """`_carried_copies` runs its own SQL over SQLite."""

    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript(
            "ATTACH ':memory:' AS acore_world;"
            "CREATE TABLE characters (guid, name);"
            "CREATE TABLE character_inventory (guid, bag, slot, item);"
            "CREATE TABLE item_instance "
            "(guid, itemEntry, flags, randomPropertyId, enchantments);"
            "CREATE TABLE acore_world.item_template (entry, bonding, class);"
            "INSERT INTO characters VALUES (1, 'Mule'), (2, 'Og');"
            "INSERT INTO acore_world.item_template VALUES (9000, 2, 4), (9001, 2, 4);"
        )
        self.db = db
        self.carry(1, 900, 0, 19, entry=1)  # Mule's worn bag
        self.carry(1, 101, 0, 23)  # backpack
        self.carry(1, 102, 900, 4)  # in the worn bag
        self.patch(_connect=Cursor(db))
        self.addCleanup(self.bridge._forget_carried_copies, ["Mule"])

    def carry(self, owner, guid, bag, slot, entry=9000, suffix=0, enchants=PLAIN):
        self.db.execute(
            "INSERT INTO character_inventory VALUES (?, ?, ?, ?)",
            (owner, bag, slot, guid),
        )
        self.db.execute(
            "INSERT INTO item_instance VALUES (?, ?, 0, ?, ?)",
            (guid, entry, suffix, enchants),
        )

    def counted(self, guid):
        found = self.bridge._carried_copies("Mule", piece(item_guid=guid))
        return None if found is None else sorted(r["item_guid"] for r in found)

    def test_the_backpack_and_the_worn_bags_are_counted(self):
        self.assertEqual(self.counted(101), [101, 102])

    def test_what_is_not_a_carried_copy_is_left_out(self):
        self.carry(1, 201, 0, 16)  # worn
        self.carry(1, 202, 0, 40)  # in the personal bank
        self.carry(2, 203, 0, 23)  # another member's
        self.carry(1, 204, 0, 24, entry=9001)  # another item
        self.carry(1, 205, 0, 25, suffix=512)  # another random suffix
        self.carry(1, 206, 0, 26, enchants="1900 0 0 ")  # enchanted
        self.assertEqual(self.counted(101), [101, 102])

    def test_a_piece_no_longer_carried_is_not_judged(self):
        self.assertIsNone(self.counted(999))

    def test_a_failed_read_is_none(self):
        self.patch(_connect=mock.MagicMock(__enter__=mock.Mock(side_effect=OSError)))
        with self.assertLogs(level="ERROR"):
            self.assertIsNone(self.counted(101))

    def routes(self, guids):
        self.patch(_rare_wanted_by=("Zrog",))
        rows = [piece(item_guid=guid, **SHIELD) for guid in guids]
        return [
            self.bridge._policy_verdict("Mule", row, EVERY_CLASS).route for row in rows
        ]

    def test_one_read_answers_for_every_stack_of_a_holder(self):
        self.routes((101, 102, 101, 102))
        self.assertEqual(self.bridge._connect.call_count, 1)
        self.bridge._forget_carried_copies(["Mule"])
        self.routes((101, 102))
        self.assertEqual(self.bridge._connect.call_count, 2)

    def test_the_read_is_taken_again_after_two_minutes(self):
        clock = mock.Mock(return_value=1000.0)
        with mock.patch.object(self.bridge.time, "monotonic", clock):
            self.counted(101)
            self.carry(1, 103, 0, 24)
            clock.return_value = 1119.9
            self.assertEqual(self.counted(101), [101, 102])
            clock.return_value = 1120.0
            self.assertEqual(self.counted(101), [101, 102, 103])

    def test_a_copy_looted_since_the_read_is_kept(self):
        self.counted(101)
        self.carry(1, 103, 0, 24)
        self.assertEqual(self.routes((103,)), [UPGRADE])

    def test_the_last_copy_stays_while_a_kept_read_outlives_the_sales(self):
        # Whatever order the copies are sold in, and whether the count is the
        # kept read or a fresh one, the policy lets go of all but the first.
        self.carry(1, 103, 0, 24)
        for order in itertools.permutations((101, 102, 103)):
            for fresh in (False, True):
                with self.subTest(order=order, fresh=fresh):
                    self.bridge._forget_carried_copies(["Mule"])
                    self.db.execute("SAVEPOINT bags")
                    for guid in order * 2:
                        if fresh:
                            self.bridge._forget_carried_copies(["Mule"])
                        if self.routes((guid,)) == [VENDOR]:
                            self.db.execute(
                                "DELETE FROM character_inventory WHERE item = ?",
                                (guid,),
                            )
                    left = self.db.execute(
                        "SELECT item FROM character_inventory WHERE item <> 900"
                    ).fetchall()
                    self.db.execute("ROLLBACK TO bags")
                    self.assertEqual([r["item"] for r in left], [101])

    def test_the_policy_the_writers_ask_counts_them(self):
        self.assertEqual(self.routes((101, 102)), [UPGRADE, VENDOR])


class TheReliefSeesCommonGear(BridgeCase):
    """`_bag_floor_relief_sales`: a full member's common gear may go too."""

    def setUp(self):
        self.shields = [
            _gear(g, holder="Mule", sell_price=8725, **NOT_STOCK, **SHIELD)
            for g in (101, 102, 103)
        ]
        self.wanted = lootpolicy.Verdict(UPGRADE, "an upgrade for Zrog", ("Zrog",))
        self.sold = lootpolicy.Verdict(VENDOR, "a common piece")
        self.verdicts = {101: self.wanted, 102: self.wanted, 103: self.wanted}
        self.patch(
            _floor_relief_gear_inputs=(set(), set()),
            _floor_relief_recipe_inputs=([], {}, {}),
            _guild_classes=EVERY_CLASS,
            _fetch_epic_facts=[dict(r, holder="Mule") for r in self.shields],
            _bank_policy={},
        )
        blocks = mock.patch.object(self.bridge._KEEP, "blocks", return_value=False)
        blocks.start()
        self.addCleanup(blocks.stop)
        self.addCleanup(self.bridge._FLOOR_WAIT_SINCE.clear)
        for name, answer in {
            "_policy_verdict": lambda holder, row, classes: self.verdicts[
                row["item_guid"]
            ],
            "_fetch_floor_sale_scope": lambda names, guids: {
                ("Mule", g) for g in guids
            },
        }.items():
            patcher = mock.patch.object(self.bridge, name, side_effect=answer)
            patcher.start()
            self.addCleanup(patcher.stop)
        fits = mock.patch.object(
            bag_pressure,
            "family_fits",
            side_effect=lambda rows, worn, names: {
                r["item_guid"]: disposition.FIT_SIBLING for r in rows
            },
        )
        fits.start()
        self.addCleanup(fits.stop)
        way = mock.patch.object(
            self.bridge, "_floor_copies_on_the_way", return_value=set()
        )
        way.start()
        self.addCleanup(way.stop)
        self.addCleanup(self.bridge._drop_floor_relief, ["Mule"])

    def relieve(self, free=0, **over):
        reads = dict(rows=self.shields, equip_rows=self.shields, worn=())
        reads.update(over)
        reads["refused"] = self.bridge._refused_ordinary_sales(
            ["Mule"], reads["rows"], [], {}
        )
        sales = self.bridge._bag_floor_relief_sales(
            ["Mule"], {"Mule": free}, [], {}, {}, **reads
        )
        return sorted(s.item_guid for s in sales)

    def written(self, guid):
        row = next(r for r in self.shields if r["item_guid"] == guid)
        return self.bridge._policy_refusal("Mule", row, EVERY_CLASS) is None

    def test_a_full_member_waits_before_the_writer_agrees(self):
        self.assertFalse(self.written(101))
        # A guildmate upgrade the writer would refuse takes no place. The
        # clock still starts, and after the wait the writer agrees.
        clock = mock.Mock(return_value=5000.0)
        with mock.patch.object(self.bridge.time, "monotonic", clock):
            self.assertEqual(self.relieve(), [])
            self.assertFalse(any(self.written(g) for g in (101, 102, 103)))
            self.assertEqual(
                set(self.bridge._FLOOR_WAIT_SINCE),
                {("Mule", 101), ("Mule", 102), ("Mule", 103)},
            )
            clock.return_value = 5000.0 + lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS
            self.assertEqual(self.relieve(), [101, 102, 103])
            self.assertTrue(all(self.written(g) for g in (101, 102, 103)))

    def test_the_copy_the_policy_keeps_is_released_last(self):
        # One slot short of the target of four: of three equal copies the
        # highest guid goes, and the policy keeps the lowest.
        picked = bag_pressure.bag_floor_sales(
            {"Mule": 3}, self.shields, declined_guids={101, 102, 103}
        )
        self.assertEqual([s.item_guid for s in picked], [103])

    def test_a_member_with_room_is_left_alone(self):
        self.assertEqual(self.relieve(free=4), [])
        self.assertFalse(self.written(101))

    def test_what_the_policy_already_sells_counts_toward_the_target(self):
        # At 2 free slots two more reach the target: 102 and 103 are sold by
        # the ordinary rows, so the guildmate's copy is not touched.
        self.verdicts.update({102: self.sold, 103: self.sold})
        self.assertEqual(self.relieve(free=2), [])
        self.assertFalse(self.written(101))

    def test_a_piece_no_vendor_is_offered_is_not_read(self):
        quest = [dict(r, quest_item=True) for r in self.shields]
        self.assertEqual(self.relieve(rows=quest), [])

    def test_a_piece_the_bank_keeps_is_not_sold(self):
        # The shields upgrade a guildmate, so the writer allows them only
        # once the wait is over. The bank then still keeps 101.
        clock = mock.Mock(return_value=5000.0)
        with mock.patch.object(self.bridge.time, "monotonic", clock):
            self.relieve()
            clock.return_value = 5000.0 + lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS
            self.assertEqual(
                self.relieve(bank_keeps={101: object()}),
                [102, 103],
            )

    def test_a_grant_is_made_again_on_the_next_pass(self):
        # The permission is given again on the next pass once the wait is over.
        clock = mock.Mock(return_value=5000.0)
        with mock.patch.object(self.bridge.time, "monotonic", clock):
            self.relieve()
            self.assertFalse(self.written(101))
            clock.return_value = 5000.0 + lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS
            for _pass in range(2):
                self.assertEqual(self.relieve(), [101, 102, 103])
                self.assertIn(("Mule", 101), self.bridge._FLOOR_RELIEF_SALES)
                self.assertTrue(self.written(101))

    def test_the_drop_leaves_another_family_alone(self):
        # After the wait the other family's permission is kept.
        clock = mock.Mock(return_value=5000.0)
        with mock.patch.object(self.bridge.time, "monotonic", clock):
            self.relieve()
            clock.return_value = 5000.0 + lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS
            self.relieve()
            self.assertTrue(self.written(101))
            self.bridge._drop_floor_relief(["Og"])
            self.assertIn(("Mule", 101), self.bridge._FLOOR_RELIEF_SALES)
            self.assertTrue(self.written(101))

    def test_a_guildmates_upgrade_is_released_after_the_wait(self):
        # Two free slots: the relief releases it after the thirty minutes
        # lootpolicy.floor_relief_allows states, and not before.
        clock = mock.Mock(return_value=5000.0)
        with mock.patch.object(self.bridge.time, "monotonic", clock):
            self.relieve(free=2)
            self.assertFalse(self.written(103))
            clock.return_value = 5000.0 + 1799
            self.relieve(free=2)
            self.assertFalse(self.written(103))
            clock.return_value = 5000.0 + 1800
            self.assertEqual(self.relieve(free=2), [102, 103])
            self.assertTrue(self.written(103))
            # Four free slots is the target, so the lowest copy stays.
            self.assertFalse(self.written(101))

    def test_leaving_the_floor_starts_the_wait_again(self):
        clock = mock.Mock(return_value=5000.0)
        with mock.patch.object(self.bridge.time, "monotonic", clock):
            self.relieve(free=2)
            clock.return_value += 1000
            self.relieve(free=4)
            clock.return_value += 1000
            self.relieve(free=2)
            self.assertFalse(self.written(103))
            self.assertEqual(
                set(self.bridge._FLOOR_WAIT_SINCE.values()), {clock.return_value}
            )

    def test_a_piece_that_left_the_bags_loses_its_clock(self):
        self.relieve(free=2)
        self.shields.pop()
        self.relieve(free=2)
        self.assertEqual(
            set(self.bridge._FLOOR_WAIT_SINCE), {("Mule", 101), ("Mule", 102)}
        )


class TheCountIsWhatTheWriterWrites(BridgeCase):
    """ "carries N stack(s) a vendor will buy" names the rows that get written."""

    def setUp(self):
        def stack(guid, **fields):
            return _gear(guid, holder="Mule", **NOT_STOCK, **fields)

        cloth = dict(item_class=7, subclass=5, inventory_type=0, quality=1, bonding=0)
        self.rows = [
            stack(101, **SHIELD),
            stack(102, **SHIELD),
            stack(103, **SHIELD),
            stack(201, **dict(cloth, quality=0)),  # a gray
            stack(202, **dict(cloth, quest_needed=True)),
            stack(203, **cloth),  # the operator's keep list
            stack(204, **cloth),  # the bank policy's
            stack(205, **cloth),  # facts unread
        ]
        facts = {r["item_guid"]: r for r in self.rows if r["item_guid"] != 205}
        self.cursor = mock.MagicMock(lastrowid=1)
        conn = mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.cursor.return_value.__enter__.return_value = self.cursor
        placed = types.SimpleNamespace(holder="Mule", item="Cloth", where="the bank")
        self.banked = {204: placed}
        self.patch(
            _connect=conn,
            _guild_classes=EVERY_CLASS,
            _rare_wanted_by=("Zrog",),
            _carried_copies=copies(101, 102, 103)(None),
            _bank_policy=self.banked,
        )
        for target, name, answer in (
            (
                self.bridge,
                "_fetch_epic_facts",
                lambda guids: [facts[g] for g in guids if g in facts],
            ),
            (
                self.bridge._KEEP,
                "blocks",
                lambda holder, command: command.split()[0] == "guid:203",
            ),
        ):
            patcher = mock.patch.object(target, name, side_effect=answer)
            patcher.start()
            self.addCleanup(patcher.stop)

    def count(self):
        refused = self.bridge._refused_ordinary_sales(["Mule"], self.rows, [], {})
        return self.bridge._sellable_per_holder(self.rows, [], {}, ["Mule"], refused)

    def write(self):
        offered = bag_pressure.vendor_candidates(self.rows)
        self.assertEqual(len(offered), 8)
        kept_out = self.bridge._without_bank_keeps(offered, self.banked, "test")
        return sum(1 for sale in kept_out if self.bridge._insert_sell(sale))

    def test_the_count_is_the_rows_written(self):
        # By hand: two further shields and the gray. One shield is kept for
        # Zrog, and the quest, keep, bank and unread stacks stay.
        self.assertEqual(self.write(), 3)
        self.assertEqual(self.count(), {"Mule": 3})
        self.assertEqual(
            bag_pressure.floor_reason("Mule", self.count()["Mule"], self.rows),
            "Mule carries 3 stack(s) a vendor will buy",
        )

    def test_a_member_with_only_kept_stacks_is_told_why(self):
        self.rows = [r for r in self.rows if r["item_guid"] in (101, 202)]
        self.assertEqual(self.count(), {"Mule": 0})
        reason = bag_pressure.floor_reason("Mule", 0, self.rows)
        self.assertIn("nothing a vendor will buy: 2 stack(s) kept", reason)
        self.assertIn(bag_pressure.KEPT_BY_POLICY, reason)

    def test_an_unread_bank_policy_hides_no_sale(self):
        with mock.patch.object(self.bridge, "_bank_policy", side_effect=OSError):
            with self.assertLogs(level="ERROR"):
                self.assertEqual(self.count(), {"Mule": 4})


if __name__ == "__main__":
    unittest.main()
