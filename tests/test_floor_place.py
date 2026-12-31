"""The bag-floor picker leaves out what this pass must not sell (#4581).

bag_floor_sales keeps about four places and fills them cheapest first.
Tier 0 is "nobody in the family fits it". Before that cut, a piece takes
no place when the writer would refuse it, when its facts cannot be read,
when a bank or auction piece has no readable price, when a route row or a
pending give, mail, trade, or disenchant already names it, when the
writer's own reservation refuses it, or when the bank policy keeps it.
The clock keeps running. Only a failed read of the whole batch sells
nothing from the floor relief.
"""

from __future__ import annotations

import re
import sqlite3
import unittest
from unittest import mock

import bag_pressure
import disposition
import keep
import lootpolicy
from test_bag_floor_vendor_sales import _gear
from test_command_log_reads import NOW, as_sqlite
from test_loot_further_copies import NOT_STOCK, BridgeCase
from test_loot_policy import EVERY_CLASS

WANTED = lootpolicy.Verdict(lootpolicy.UPGRADE, "an upgrade for Brakk", ("Brakk",))
SHELVED = lootpolicy.Verdict(
    lootpolicy.BANK_OR_AUCTION, "the guild bank or the auction house"
)


def piece(guid, price, holder="Grug"):
    return _gear(
        guid,
        holder=holder,
        sell_price=price,
        quality=2,
        item_level=20,
        **NOT_STOCK,
    )


class TheRefusedPieceTakesNoPlace(BridgeCase):
    def setUp(self):
        self.verdicts = {}
        self.missing = set()
        self.fail_read = False
        self.moving = set()
        self.unpriced = set()
        self.rows = []
        self.addCleanup(self.bridge._FLOOR_WAIT_SINCE.clear)
        # Kept over a restart by test_floor_wait_memo; no row is written here.
        store = mock.patch.object(self.bridge, "_store_floor_waits")
        store.start()
        self.addCleanup(store.stop)
        self.addCleanup(self.bridge._drop_floor_relief, ["Grug"])
        # The hand-off earlier in this pass has already read the reservations.
        previous = (
            self.bridge._KEEP._reservations,
            self.bridge._KEEP._read_at,
        )
        self.bridge._KEEP._reservations = keep.Reservations()
        self.bridge._KEEP._read_at = self.bridge._KEEP._clock()

        def restore_keep():
            self.bridge._KEEP._reservations, self.bridge._KEEP._read_at = previous

        self.addCleanup(restore_keep)
        self.patch(
            _floor_relief_gear_inputs=(set(), set()),
            _floor_relief_recipe_inputs=([], {}, {}),
            _guild_classes=EVERY_CLASS,
        )

        def facts(guids):
            if self.fail_read:
                raise RuntimeError("facts unread")
            by_guid = {int(row["item_guid"]): row for row in self.rows}
            return [
                by_guid[int(guid)]
                for guid in guids
                if int(guid) in by_guid and int(guid) not in self.missing
            ]

        def verdict(_holder, row, _classes):
            return self.verdicts[int(row["item_guid"])]

        def price(_holder, row):
            if int(row["item_guid"]) in self.unpriced:
                return None
            return 4000

        real_copies = self.bridge._floor_copies_on_the_way
        self.real_trade = False

        def on_the_way(guids):
            if self.real_trade:
                return real_copies(guids)
            return set(self.moving)

        for hook, answer in {
            "_fetch_epic_facts": facts,
            "_policy_verdict": verdict,
            "_fetch_floor_sale_scope": lambda names, guids: {
                (holder, int(guid)) for holder in names for guid in guids
            },
            "_floor_copies_on_the_way": on_the_way,
            "_expected_auction_copper": price,
        }.items():
            patcher = mock.patch.object(self.bridge, hook, side_effect=answer)
            patcher.start()
            self.addCleanup(patcher.stop)

    def sell(self, rows, free=0, bank_keeps=None):
        self.rows = list(rows)
        fits = {int(row["item_guid"]): disposition.FIT_NOBODY for row in rows}
        sales = self.bridge._bag_floor_relief_sales(
            ["Grug"], {"Grug": free}, rows, fits, {}, bank_keeps
        )
        return sorted(sale.item_guid for sale in sales)

    def granted(self):
        return {guid for (_holder, guid) in self.bridge._FLOOR_RELIEF_SALES}

    def test_a_full_member_sells_the_declined_pieces_not_the_guild_wanted(self):
        # Four cheap pieces only Brakk wants, three declined ones the writer
        # allows now. A full member needs about four. The three go; the four
        # take no place, and their clock is already running.
        wanted = [
            piece(guid, price)
            for guid, price in zip(range(101, 105), (100, 200, 300, 400), strict=True)
        ]
        declined = [
            piece(guid, price)
            for guid, price in zip(range(105, 108), (500, 600, 700), strict=True)
        ]
        for row in wanted:
            self.verdicts[row["item_guid"]] = WANTED
        for row in declined:
            self.verdicts[row["item_guid"]] = SHELVED
        rows = wanted + declined
        clock = mock.Mock(return_value=1000.0)
        with mock.patch.object(self.bridge.time, "monotonic", clock):
            self.assertEqual(self.sell(rows), [105, 106, 107])
            self.assertEqual(
                set(self.bridge._FLOOR_WAIT_SINCE),
                {("Grug", guid) for guid in range(101, 108)},
            )
            granted = {guid for (_holder, guid) in self.bridge._FLOOR_RELIEF_SALES}
            self.assertEqual(granted, {105, 106, 107})
            clock.return_value = 1000.0 + lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS
            # After the wait the four are cheaper, so they fill the places.
            self.assertEqual(self.sell(rows), [101, 102, 103, 104])

    def test_nobody_wanting_anything_sells_as_today(self):
        rows = [piece(guid, 100 * guid) for guid in range(101, 108)]
        for row in rows:
            self.verdicts[row["item_guid"]] = SHELVED
        fits = {int(row["item_guid"]): disposition.FIT_NOBODY for row in rows}
        expected = bag_pressure.bag_floor_sales(
            {"Grug": 0},
            rows,
            (),
            fits=fits,
            holder_upgrades=set(),
            declined_guids=set(),
            waited_seconds={int(row["item_guid"]): 0.0 for row in rows},
            keep_names=self.bridge.OWNER_KEEPS,
            existing_counts={},
            already_selling=frozenset(),
        )
        self.assertEqual(self.sell(rows), sorted(sale.item_guid for sale in expected))
        self.assertEqual(len(expected), 4)

    def test_an_unreadable_batch_sells_nothing(self):
        rows = [piece(guid, 100 * guid) for guid in range(101, 106)]
        for row in rows:
            self.verdicts[row["item_guid"]] = SHELVED
        self.fail_read = True
        with self.assertLogs("wow-overseer", level="ERROR") as caught:
            self.assertEqual(self.sell(rows), [])
        self.assertEqual(self.bridge._FLOOR_RELIEF_SALES, {})
        self.assertTrue(
            any(
                "floor relief" in line and "sells nothing this pass" in line
                for line in caught.output
            )
        )

    def test_one_unreadable_piece_takes_no_place(self):
        # Free slot 1 needs three. Five pieces the writer would allow, the
        # cheapest with no facts. Three others are sold. The unread one is
        # not among them and did not consume a place.
        rows = [piece(guid, 100 * guid) for guid in range(1, 6)]
        for row in rows:
            self.verdicts[row["item_guid"]] = SHELVED
        self.missing.add(1)
        self.assertEqual(self.sell(rows, free=1), [2, 3, 4])
        self.assertNotIn(1, self.granted())
        self.assertEqual(self.granted(), {2, 3, 4})

    def test_an_unreadable_price_takes_no_place(self):
        rows = [piece(guid, 100 * guid) for guid in range(1, 6)]
        for row in rows:
            self.verdicts[row["item_guid"]] = SHELVED
        self.unpriced.add(1)
        self.assertEqual(self.sell(rows, free=1), [2, 3, 4])
        self.assertNotIn(1, self.granted())
        self.assertEqual(self.granted(), {2, 3, 4})

    def test_a_copy_already_on_its_way_takes_no_place(self):
        wanted = [
            piece(guid, price)
            for guid, price in zip(range(1, 5), (100, 200, 300, 400), strict=True)
        ]
        declined = [
            piece(guid, price)
            for guid, price in zip(range(5, 8), (500, 600, 700), strict=True)
        ]
        for row in wanted + declined:
            self.verdicts[row["item_guid"]] = SHELVED
        self.moving = {1, 2, 3, 4}
        self.assertEqual(self.sell(wanted + declined), [5, 6, 7])
        self.assertEqual(self.granted(), {5, 6, 7})

    def _four(self):
        # Three cheap pieces and one dearer saleable piece. One free place
        # remains, so the cheapest would take it unless the three are out.
        rows = [
            piece(guid, price)
            for guid, price in zip((1, 2, 3, 4), (100, 200, 300, 900), strict=True)
        ]
        for row in rows:
            self.verdicts[row["item_guid"]] = SHELVED
        return rows

    def test_three_reserved_pieces_leave_the_place_for_the_saleable_one(self):
        rows = self._four()
        self.bridge._KEEP._reservations = keep.Reservations(
            frozenset({("grug", 1), ("grug", 2), ("grug", 3)})
        )
        self.bridge._KEEP._read_at = self.bridge._KEEP._clock()

        def queried():
            raise AssertionError("the reservations were already read")

        with mock.patch.object(self.bridge._KEEP, "_fetch", side_effect=queried):
            self.assertEqual(self.sell(rows, free=3), [4])
        self.assertEqual(self.granted(), {4})

    def test_three_bank_keeps_leave_the_place_for_the_saleable_one(self):
        rows = self._four()
        self.assertEqual(
            self.sell(rows, free=3, bank_keeps={1: "a", 2: "b", 3: "c"}),
            [4],
        )
        self.assertEqual(self.granted(), {4})

    def test_a_claimed_trade_is_not_picked_and_gets_no_grant(self):
        # guid:N is the command _hand_gear and _hand_recipes write for a trade.
        rows = [piece(1, 100), piece(4, 900)]
        for row in rows:
            self.verdicts[row["item_guid"]] = SHELVED
        seen = []

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def cursor(self):
                return self

            def execute(self, sql, params=()):
                seen.append((sql, tuple(params)))

            def fetchall(self):
                return [{"command": "guid:1"}]

        self.real_trade = True
        patcher = mock.patch.object(self.bridge, "_connect", return_value=Conn())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertEqual(self.sell(rows, free=3), [4])
        self.assertNotIn(1, self.granted())
        self.assertEqual(self.granted(), {4})
        self.assertEqual(len(seen), 1)
        sql, params = seen[0]
        self.assertIn("'trade'", sql)
        self.assertIn("guid:1", params)

    def test_a_pending_plan_disenchant_row_is_not_picked_and_gets_no_grant(self):
        # guid:N count:1 is the command the item plan writes for a breakdown.
        # The row is pending from the plan's own source, so the piece is
        # already on its way: it takes no place and gets no grant. The read
        # runs over SQLite, so the query itself decides.
        rows = [piece(1, 100), piece(4, 900)]
        for row in rows:
            self.verdicts[row["item_guid"]] = SHELVED
        self.real_trade = True
        log = _CommandLog()
        self.addCleanup(log.db.close)
        log.seed_plan_disenchant(1, "pending")
        patcher = mock.patch.object(self.bridge, "_connect", side_effect=log.connection)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertEqual(self.sell(rows, free=3), [4])
        self.assertNotIn(1, self.granted())
        self.assertEqual(self.granted(), {4})

    def test_a_price_good_at_the_pick_and_unread_at_the_write_writes_nothing(self):
        # One pass, the same piece: the pick prices it, so it takes a place
        # and draws its grant; the write cannot price it, and the grant does
        # not sell it. No row of any kind goes out (#4581).
        rows = [piece(1, 100), piece(4, 900)]
        for row in rows:
            self.verdicts[row["item_guid"]] = SHELVED
        self.rows = list(rows)
        # The hand-off earlier in this pass has already read the reservations.
        self.bridge._KEEP._seen = True
        log = _CommandLog()
        self.addCleanup(log.db.close)
        connect = mock.patch.object(self.bridge, "_connect", side_effect=log.connection)
        connect.start()
        self.addCleanup(connect.stop)
        route_on = mock.patch.object(self.bridge, "DISENCHANT_ROUTE", True)
        route_on.start()
        self.addCleanup(route_on.stop)
        asked = []

        def facts(item_guid):
            asked.append(int(item_guid))
            return bag_pressure.DisenchantFacts(4, 2, 60, 25, False)

        route = mock.patch.object(self.bridge, "_disenchant_facts", side_effect=facts)
        route.start()
        self.addCleanup(route.stop)
        enchanters = mock.patch.object(
            self.bridge, "_family_enchanters", return_value={"Og": 60}
        )
        enchanters.start()
        self.addCleanup(enchanters.stop)
        fits = {int(row["item_guid"]): disposition.FIT_NOBODY for row in rows}
        sales = self.bridge._bag_floor_relief_sales(
            ["Grug"], {"Grug": 0}, rows, fits, {}
        )
        # Picked with a readable price, both granted.
        self.assertEqual(sorted(sale.item_guid for sale in sales), [1, 4])
        self.assertEqual(self.granted(), {1, 4})
        # At the write the price read fails for both.
        self.unpriced.update(sale.item_guid for sale in sales)
        wrote = [self.bridge._insert_sell(sale) for sale in sales]
        self.assertEqual(wrote, [0, 0])
        self.assertEqual(
            [dict(row) for row in log.db.execute("SELECT * FROM overseer_command")],
            [],
        )
        self.assertEqual(asked, [])


class OneQueryForCopiesOnTheWay(BridgeCase):
    def test_one_query_names_every_guid(self):
        seen = []

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def cursor(self):
                return self

            def execute(self, sql, params=()):
                seen.append((sql, params))

            def fetchall(self):
                return [
                    {"command": "guid:2 count:1"},
                    {"command": "guid:4 count:3"},
                    {"command": "send item:7 to Brakk"},
                    {"command": "guid:99 count:1"},
                ]

        patcher = mock.patch.object(self.bridge, "_connect", return_value=Conn())
        patcher.start()
        self.addCleanup(patcher.stop)
        moving = self.bridge._floor_copies_on_the_way([1, 2, 4, 7, 12])
        self.assertEqual(moving, {2, 4, 7})
        self.assertEqual(len(seen), 1)
        sql, params = seen[0]
        self.assertEqual(sql.count("SELECT"), 1)
        self.assertIn("disenchant-route", params)
        self.assertIn(24, params)
        for guid in (1, 2, 4, 7, 12):
            self.assertIn("guid:%d" % guid, params)
            self.assertIn("guid:%d count:1" % guid, params)
        pattern = params[-1]
        # The longer guid is tried before a shorter one that is its prefix.
        self.assertLess(pattern.index("(12|"), pattern.index("|1|"))


class _CommandLog:
    """The bridge's command log over SQLite, so a read itself decides.

    `as_sqlite` (test_command_log_reads) is the translation. `NOW` reads a
    fixed time and `REGEXP` is Python's `re.search`: the two things the
    copies-on-the-way read asks of MySQL that SQLite lacks.
    """

    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.create_function("NOW", 0, lambda: NOW)
        self.db.create_function(
            "REGEXP",
            2,
            lambda pattern, value: re.search(pattern, str(value)) is not None,
        )
        self.db.executescript(
            "CREATE TABLE overseer_command (id INTEGER PRIMARY KEY, target_name, "
            "target_arg DEFAULT '', command DEFAULT '', kind, source, status, "
            "detail DEFAULT '', result, created_at INTEGER, updated_at INTEGER);"
        )

    def seed_plan_disenchant(self, guid, status):
        """The row the item plan writes for a breakdown of `guid`."""
        self.db.execute(
            "INSERT INTO overseer_command "
            "(target_name, command, kind, target_arg, source, status, "
            "created_at, updated_at) VALUES "
            "('Og', ?, 'disenchant', '', 'itemplan-disenchant', ?, ?, ?)",
            ("guid:%d count:1" % guid, status, NOW, NOW),
        )

    def connection(self):
        return _LogConnection(self.db)


class _LogCursor:
    def __init__(self, db):
        self._db = db
        self._cursor = None
        self.rowcount = 0
        self.lastrowid = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self._cursor = self._db.execute(as_sqlite(sql), tuple(params))
        self.rowcount = self._cursor.rowcount
        self.lastrowid = self._cursor.lastrowid

    def fetchone(self):
        row = self._cursor.fetchone()
        return None if row is None else dict(row)

    def fetchall(self):
        return [dict(row) for row in self._cursor.fetchall()]


class _LogConnection:
    def __init__(self, db):
        self._db = db

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return _LogCursor(self._db)


if __name__ == "__main__":
    unittest.main()
