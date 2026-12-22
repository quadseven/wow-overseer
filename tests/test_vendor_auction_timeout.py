"""A timed-out auction route does not stop vendor sales (#3615).

The item-plan auction route runs before the vendor pass judges its mode,
takes an aim, and queues sales. Its auctioneer-map read re-raises a database
read timeout, so one slow optional route used to end the whole pass even
when a seller was already standing at a vendor counter. The fake auction
route below raises that same timeout; the rest of the pass is the real
vendor pass from ``test_bag_withheld_stall``.
"""

import unittest
from unittest import mock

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


def _real_runner(log):
    return _load(
        ["_run_itemplan_auction"],
        {"pymysql": PYMYSQL, "readtimeout": readtimeout, "log": log},
    )["_run_itemplan_auction"]


class ATimeoutInTheAuctionRouteDoesNotStopVendorSales(unittest.TestCase):
    def _run(self, failure):
        log = _Log()

        async def auction(self, *args):
            raise failure

        with mock.patch.object(
            _FakeEconomySelf, "_itemplan_auction", auction, create=True
        ):
            sells, _claims, _lines = _run_vendor_once(
                queued=True,
                at_vendor=True,
                extra={"_run_itemplan_auction": _real_runner(log)},
            )
        return sells, log.lines

    def test_the_counter_sale_still_queues_and_the_timeout_is_named(self):
        sells, lines = self._run(TIMEOUT)
        self.assertEqual([9001], [sale.item_guid for sale in sells])
        self.assertTrue(
            any("itemplan auction" in line and "timed out" in line for line in lines),
            lines,
        )

    def test_another_database_failure_still_fails_the_pass(self):
        with self.assertRaises(PYMYSQL.err.OperationalError):
            self._run(PYMYSQL.err.OperationalError(2006, "gone away"))

    def test_a_programmer_fault_is_not_logged_away(self):
        with self.assertRaises(KeyError):
            self._run(KeyError("holder"))


if __name__ == "__main__":
    unittest.main()
