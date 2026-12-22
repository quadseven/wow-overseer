"""A timed-out guild-gift route does not stop vendor sales (#4391).

The clearance segment of the vendor pass writes the family's guild gifts
before the pass queues any sale. Its holder-walk read re-raises a database
read timeout, so one slow optional route used to end the whole pass even
when a seller was already standing at a vendor counter - measured live
for family Zug on 2026-12-18, after the auction route got the same rule
in #3615. The fake gift writer below raises that same timeout; the rest
of the pass is the real vendor pass from ``test_bag_withheld_stall``.
"""

import asyncio
import types
import unittest
from unittest import mock

import bag_pressure
import clearance
import guildshare
import readtimeout
from _stub_modules import PYMYSQL
from test_bag_withheld_stall import (
    _FakeEconomySelf,
    _load,
    _Log,
    _run_vendor_once,
)

TIMEOUT = PYMYSQL.err.OperationalError(
    2013, "Lost connection to MySQL server during query (timed out)"
)


def _route(holder="Zug", taker="Oz"):
    return types.SimpleNamespace(
        route=clearance.FAMILY,
        stack=types.SimpleNamespace(
            holder=holder, name="Pattern: Big Bag", entry=1, count=1, guid=42
        ),
        taker=taker,
        why="Oz can use it",
    )


def _real_clearance(log):
    return _load(
        ["_route_clearance"],
        {
            "clearance": clearance,
            "guildshare": guildshare,
            "bag_pressure": bag_pressure,
            "_log_capped": lambda prefix, notes: None,
            "pymysql": PYMYSQL,
            "readtimeout": readtimeout,
            "log": log,
        },
    )["_route_clearance"]


class _GiftSelf:
    """The two things `_route_clearance` calls, one of them failing."""

    def __init__(self, failure):
        self.failure = failure
        self.posted = []

    async def _write_guild_gifts(self, gifts, cohort=None):
        raise self.failure

    async def _walk_to_post(self, pressed, leader, cohort):
        self.posted.append((set(pressed), leader))


class ATimeoutInTheGiftRouteCarriesOn(unittest.TestCase):
    def _run(self, failure):
        log = _Log()
        me = _GiftSelf(failure)
        route = _real_clearance(log)
        asyncio.run(route(me, ["Zug"], "Zug", [_route()], {"Zug": 1}))
        return me, log.lines

    def test_the_timeout_is_named_and_the_mailbox_step_still_runs(self):
        me, lines = self._run(TIMEOUT)
        self.assertEqual([({"Zug"}, "Zug")], me.posted)
        self.assertTrue(
            any("clearance gifts" in line and "timed out" in line for line in lines),
            lines,
        )

    def test_another_database_failure_still_fails_the_segment(self):
        with self.assertRaises(PYMYSQL.err.OperationalError):
            self._run(PYMYSQL.err.OperationalError(2006, "gone away"))

    def test_a_programmer_fault_is_not_logged_away(self):
        with self.assertRaises(KeyError):
            self._run(KeyError("holder"))


class ATimeoutInTheGiftRouteDoesNotStopVendorSales(unittest.TestCase):
    def _run(self, failure):
        log = _Log()

        async def gifts(self, *args, **kwargs):
            raise failure

        async def plan(self, names, leader, auction_open=True):
            return (_route(),)

        async def post(self, *args, **kwargs):
            return None

        with (
            mock.patch.object(_FakeEconomySelf, "_clearance_plan", plan),
            mock.patch.object(
                _FakeEconomySelf, "_write_guild_gifts", gifts, create=True
            ),
            mock.patch.object(_FakeEconomySelf, "_walk_to_post", post, create=True),
            mock.patch.object(
                _FakeEconomySelf, "_route_clearance", _real_clearance(log)
            ),
        ):
            sells, _claims, _lines = _run_vendor_once(queued=True, at_vendor=True)
        return sells, log.lines

    def test_the_counter_sale_still_queues_and_the_timeout_is_named(self):
        sells, lines = self._run(TIMEOUT)
        self.assertEqual([9001], [sale.item_guid for sale in sells])
        self.assertTrue(
            any("clearance gifts" in line and "timed out" in line for line in lines),
            lines,
        )

    def test_another_database_failure_still_fails_the_pass(self):
        with self.assertRaises(PYMYSQL.err.OperationalError):
            self._run(PYMYSQL.err.OperationalError(2006, "gone away"))

    def test_a_programmer_fault_still_fails_the_pass(self):
        with self.assertRaises(KeyError):
            self._run(KeyError("holder"))


if __name__ == "__main__":
    unittest.main()
