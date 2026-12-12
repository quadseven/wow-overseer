"""A sell row is written only while its holder still stands at a counter.

Refs #2220. Over 30 hours on the dev realm the economy pass wrote 97 sell rows
for family members and the world refused 55 of them "vendor not in range",
every one with the nearest living vendor 10 to 28 yards away (or none within
30). The pass read where each holder stood ONCE, at its start, and then spent
about a second and a half per row on the loot-policy checks, so a holder read
at a counter was written to minutes later, after it had walked on. The item
plan route's rows are written last of all, after every other holder's, so they
were the stalest: one family member was refused the same three route stacks in
four passes out of four.

The fix reads the holder again immediately before each write (at the
snapshot's own refresh cadence) and leaves the row for the next pass when the
holder has left the counter.
"""

from __future__ import annotations

import asyncio
import pathlib
import sys
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bag_pressure  # noqa: E402
import itemplan_vendor as vendor  # noqa: E402

# The nearest vendor's (entry, dx, dy, dz), inside the module's 5 yard sell
# reach (#4222), so "at a counter" here is what each fake town says.
IN_REACH = (1275, 2.3, 1.1, 0.1)


def import_bridge():
    discord = types.ModuleType("discord")
    discord.Client = object
    return fresh_import("bridge", discord=discord, pymysql=PYMYSQL)


def grey(holder, guid):
    return bag_pressure.SellCandidate(
        holder=holder,
        item_guid=guid,
        count=1,
        item=bag_pressure.ItemForSale(quality=0, sell_price=5),
    )


def route_sale(holder, guid):
    return vendor.Sale(
        holder=holder,
        name="Held Stack",
        count=1,
        copper=400,
        key=(holder, guid),
        candidate=grey(holder, guid),
    )


class Clock:
    """A fake monotonic clock the insert advances, as the real one does."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


class TheGuardedInsert(unittest.TestCase):
    def setUp(self):
        self.bridge = import_bridge()
        self.clock = Clock()
        self.written = []
        self.reads = []
        self.at_counter = {"Ana": True}
        # (dx, dy, dz) to the nearest vendor; inside the 5 yard sell reach.
        self.offsets = {"Ana": (2.3, 1.1, 0.1)}

    def guard(self, holders=("Ana",)):
        bridge = self.bridge

        def insert(candidate):
            self.written.append(candidate.item_guid)
            self.clock.now += 1.5
            return 1

        def town(name):
            self.reads.append(name)
            return types.SimpleNamespace(vendor=self.at_counter.get(name, False))

        def reading(name):
            offsets = self.offsets.get(name)
            return (1275, *offsets) if offsets else None

        patches = (
            mock.patch.object(bridge, "_fetch_town", side_effect=town),
            mock.patch.object(bridge, "_nearest_vendor_reading", side_effect=reading),
            mock.patch.object(bridge, "time", self.clock),
            mock.patch.object(bridge, "log", mock.Mock()),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        towns = {name: types.SimpleNamespace(vendor=True) for name in holders}
        return bridge._insert_when_at_counter(insert, towns)

    def test_a_holder_standing_7_3_yards_off_gets_no_row(self):
        """#4222: Grug read 7.3 yards from Kyra Boucher (per-axis 4.3/5.9/0.1)
        is inside the 8 yard town box and outside the core's 5 yard reach;
        DoSell refuses the row at once. Nothing else holds his column here."""
        write = self.guard()
        self.offsets["Ana"] = (4.3, 5.9, 0.1)
        self.assertFalse(write(grey("Ana", 1)))
        self.assertEqual([], self.written)

    def test_a_holder_inside_the_sell_reach_gets_its_row(self):
        write = self.guard()
        self.offsets["Ana"] = (3.0, 4.0, 0.0)
        self.assertTrue(write(grey("Ana", 1)))
        self.assertEqual([1], self.written)

    def test_a_row_is_written_while_the_holder_is_still_at_the_counter(self):
        write = self.guard()
        self.assertTrue(write(grey("Ana", 1)))
        self.assertEqual([1], self.written)

    def test_a_holder_that_walked_off_since_the_pass_read_gets_no_row(self):
        write = self.guard()
        self.at_counter["Ana"] = False
        self.assertFalse(write(grey("Ana", 1)))
        self.assertEqual([], self.written)

    def test_a_holder_that_leaves_part_way_through_loses_the_rest(self):
        write = self.guard()
        for guid in range(1, 4):
            self.assertTrue(write(grey("Ana", guid)))
        self.at_counter["Ana"] = False
        self.clock.now += 10
        self.assertFalse(write(grey("Ana", 4)))
        self.assertFalse(write(grey("Ana", 5)))
        self.assertEqual([1, 2, 3], self.written)

    def test_the_holder_is_read_again_once_the_snapshot_can_have_changed(self):
        write = self.guard()
        for guid in range(1, 9):
            write(grey("Ana", guid))
        # Eight rows at 1.5 seconds each: a read at the start, then one for
        # about every five seconds of writing, never one per row.
        self.assertGreaterEqual(len(self.reads), 2)
        self.assertLess(len(self.reads), 8)

    def test_a_holder_the_pass_did_not_read_at_a_counter_is_read_too(self):
        # #4222: a leader walking to a counter (#297) was let through unread,
        # and the world refused its rows at once (Jug at 66.7 yards). Every
        # row now waits for its holder's own reach at the write.
        write = self.guard(holders=("Ana",))
        self.assertFalse(write(grey("Lead", 9)))
        self.assertEqual([], self.written)
        self.assertEqual(["Lead"], self.reads)


class TheSalePass(unittest.TestCase):
    """The real `_queue_vendor_sales` against a world that moves on."""

    def setUp(self):
        self.bridge = import_bridge()

    def run_pass(self, candidates, route_sales, leaves_after_rows):
        """`Bea` leaves the counter once `leaves_after_rows` rows are written."""
        bridge = self.bridge
        written, clock = [], Clock()

        async def no_reading(*args):
            return None

        def insert(candidate):
            written.append((candidate.holder, candidate.item_guid))
            clock.now += 1.5
            return 1

        def town(name):
            gone = name == "Bea" and len(written) >= leaves_after_rows
            return types.SimpleNamespace(vendor=not gone)

        fake_log = types.SimpleNamespace(
            info=lambda msg, *a: None, warning=lambda msg, *a: None
        )
        with (
            mock.patch.object(bridge, "_fetch_town", side_effect=town),
            mock.patch.object(bridge, "_nearest_vendor_reading", return_value=IN_REACH),
            mock.patch.object(bridge, "_insert_sell", side_effect=insert),
            mock.patch.object(bridge, "_recent_range_refusals", return_value={}),
            mock.patch.object(bridge, "_fetch_vendor_position", return_value=None),
            mock.patch.object(bridge, "_log_sale_reading", no_reading),
            mock.patch.object(bridge, "_SALE_WRITE_SPOT", {}),
            mock.patch.object(bridge, "time", clock),
            mock.patch.object(bridge, "log", fake_log),
        ):
            inserted = asyncio.run(
                bridge._queue_vendor_sales(
                    tuple(candidates),
                    "Lead",
                    False,
                    "trip",
                    (),
                    route_sales=tuple(route_sales),
                )
            )
        return inserted, written

    def test_a_route_sale_for_a_holder_that_moved_on_is_not_written(self):
        # Ana's ordinary rows take the pass past the time Bea walked off; Bea
        # was at a counter when the pass read her, and is not when her route
        # row would be written.
        ana = [grey("Ana", n) for n in range(1, 9)]
        inserted, written = self.run_pass(
            ana, [route_sale("Bea", 50)], leaves_after_rows=4
        )
        self.assertNotIn(("Bea", 50), written)
        self.assertEqual(8, inserted)

    def test_a_route_sale_for_a_holder_still_at_the_counter_is_written(self):
        ana = [grey("Ana", n) for n in range(1, 9)]
        inserted, written = self.run_pass(
            ana, [route_sale("Bea", 50)], leaves_after_rows=10**6
        )
        self.assertIn(("Bea", 50), written)
        self.assertEqual(9, inserted)

    def test_a_later_holders_ordinary_rows_stop_when_it_moved_on(self):
        rows = [grey("Ana", n) for n in range(1, 5)] + [
            grey("Bea", n) for n in range(10, 20)
        ]
        inserted, written = self.run_pass(rows, [], leaves_after_rows=7)
        bea = [guid for holder, guid in written if holder == "Bea"]
        self.assertLess(len(bea), 10)
        self.assertEqual(inserted, len(written))


class TheLeaderAlreadyAtTheCounter(unittest.TestCase):
    """#4202: the aim left as it is (`taken=False`) must not cost the rows.

    Live on the dev realm the leader stood at a vendor (counter=True), the
    errand step held the aim rather than re-taking it, and the pass logged
    `holder=Grug queued 15/15`, `holder=Bork queued 7/7`, then `queued 0/24
    ... (taken=False)`.
    """

    def setUp(self):
        self.bridge = import_bridge()

    def run_pass(self, candidates, at_counter, aimed):
        bridge = self.bridge
        written = []

        async def no_reading(*args):
            return None

        def insert(candidate):
            written.append((candidate.holder, candidate.item_guid))
            return 1

        def town(name):
            return types.SimpleNamespace(vendor=name in at_counter)

        fake_log = types.SimpleNamespace(
            info=lambda msg, *a: None, warning=lambda msg, *a: None
        )
        with (
            mock.patch.object(bridge, "_fetch_town", side_effect=town),
            mock.patch.object(bridge, "_nearest_vendor_reading", return_value=IN_REACH),
            mock.patch.object(bridge, "_insert_sell", side_effect=insert),
            mock.patch.object(bridge, "_recent_range_refusals", return_value={}),
            mock.patch.object(bridge, "_fetch_vendor_position", return_value=None),
            mock.patch.object(bridge, "_log_sale_reading", no_reading),
            mock.patch.object(bridge, "_SALE_WRITE_SPOT", {}),
            mock.patch.object(bridge, "_VENDOR_REACH_SAID", {}, create=True),
            mock.patch.object(bridge, "log", fake_log),
        ):
            inserted = asyncio.run(
                bridge._queue_vendor_sales(tuple(candidates), "Lead", aimed, "trip", ())
            )
        return inserted, written

    def test_holders_at_the_counter_get_their_rows_with_the_aim_left_as_is(self):
        rows = [grey("Lead", n) for n in range(1, 16)] + [
            grey("Bea", n) for n in range(20, 27)
        ]
        inserted, written = self.run_pass(rows, at_counter={"Lead", "Bea"}, aimed=False)
        self.assertEqual(22, inserted)
        self.assertEqual(22, len(written))

    def test_a_leader_away_from_a_counter_without_the_aim_gets_no_rows(self):
        rows = [grey("Lead", n) for n in range(1, 16)] + [
            grey("Bea", n) for n in range(20, 27)
        ]
        inserted, written = self.run_pass(rows, at_counter=set(), aimed=False)
        self.assertEqual(0, inserted)
        self.assertEqual([], written)


class TheHolderLineCountsRowsWritten(unittest.TestCase):
    """#4202: the live line read `holder=Grug queued 15/15` over a total of
    0, because every planned row was refused at the write by the loot
    policy. The per-holder line now counts rows written."""

    def test_rows_refused_at_the_write_are_not_reported_as_queued(self):
        bridge = import_bridge()
        lines = []

        async def no_reading(*args):
            return None

        fake_log = types.SimpleNamespace(
            info=lambda msg, *a: lines.append(msg % a),
            warning=lambda msg, *a: None,
        )
        with (
            mock.patch.object(
                bridge,
                "_fetch_town",
                side_effect=lambda name: types.SimpleNamespace(vendor=True),
            ),
            mock.patch.object(bridge, "_nearest_vendor_reading", return_value=IN_REACH),
            mock.patch.object(bridge, "_insert_sell", return_value=0),
            mock.patch.object(bridge, "_recent_range_refusals", return_value={}),
            mock.patch.object(bridge, "_fetch_vendor_position", return_value=None),
            mock.patch.object(bridge, "_log_sale_reading", no_reading),
            mock.patch.object(bridge, "_SALE_WRITE_SPOT", {}),
            mock.patch.object(bridge, "log", fake_log),
        ):
            inserted = asyncio.run(
                bridge._queue_vendor_sales(
                    tuple(grey("Lead", n) for n in range(1, 16)),
                    "Lead",
                    False,
                    "trip",
                    (),
                )
            )
        self.assertEqual(0, inserted)
        holder = [line for line in lines if "holder=Lead queued" in line]
        self.assertEqual(1, len(holder))
        self.assertIn("queued 0/15", holder[0])
        self.assertIn("refused at the write 15", holder[0])


if __name__ == "__main__":
    unittest.main()
