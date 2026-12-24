"""An auction entry the plan did not prime is priced on its own (#4095).

During one plan the first ask for a holder prices every primed entry. An
entry that was not in that list used to come back with no quote, which
can make it count as trash. It is read on its own, once, and that answer is kept
for the rest of the plan.
"""

import ast
import pathlib
import types
import unittest
from unittest import mock

import itemplan
import itemplan_data
import itemplan_reads
import lootpolicy
from test_loot_disenchant import decide, green

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)


class _Log:
    def exception(self, *a, **k):
        pass


class _Cur:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Conn:
    def cursor(self):
        return _Cur()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _load(prices, cache):
    nodes = [
        n
        for n in ast.parse(BRIDGE).body
        if isinstance(n, ast.FunctionDef)
        and n.name in {"_expected_auction_copper", "_shared_auction_prices"}
    ]
    ns = {
        "itemplan": itemplan,
        "itemplan_reads": types.SimpleNamespace(_prices=prices),
        "_plan_cache": lambda: cache,
        "_connect": _Conn,
        "log": _Log(),
        "pymysql": types.SimpleNamespace(err=types.SimpleNamespace(MySQLError=OSError)),
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"), ns)  # noqa: S102
    return ns["_expected_auction_copper"]


class AnUnprimedEntryIsReadOnItsOwn(unittest.TestCase):
    def test_an_entry_outside_the_primed_list_is_priced_once(self):
        calls = []

        def prices(cur, names, entries, *, strict=False):
            calls.append(list(entries))
            return {int(e): (int(e) * 100, 1) for e in entries}, ""

        cache = {"entries": [100]}
        quote = _load(prices, cache)
        row = {"entry": 200, "sell_price": 1}
        got = quote("Ot", row)
        self.assertEqual(itemplan.expected_auction_copper((20000, 1), 1), got)
        self.assertEqual([[100], [200]], calls)
        again = quote("Ot", row)
        self.assertEqual(got, again)
        self.assertEqual([[100], [200]], calls)
        primed = quote("Ot", {"entry": 100, "sell_price": 1})
        self.assertEqual(itemplan.expected_auction_copper((10000, 1), 1), primed)
        self.assertEqual([[100], [200]], calls)

    def test_a_valuable_unprimed_piece_is_not_disenchanted(self):
        def prices(_cur, _names, entries, *, strict=False):
            return {entry: (20000, 1) for entry in entries}, ""

        quote = _load(prices, {"entries": [100]})
        row = green(entry=200, sell_price=100)
        value = quote("Ot", row)
        # A 20,000 copper quote less the five percent cut is 19,000.
        self.assertEqual(19000, value)
        self.assertGreater(value, 10000)
        verdict = decide(row, value=lambda item: quote("Ot", item))
        self.assertEqual(lootpolicy.BANK_OR_AUCTION, verdict.route)


class FailedSharedPricesAreReadSingly(unittest.TestCase):
    def test_failed_batch_history_retries_entries_and_preserves_valuable_piece(self):
        history_calls = []

        def fetch(_cur, sql, params):
            if "SELECT race" in sql:
                return [{"race": 2}]
            if sql == itemplan_data.LISTINGS_SQL:
                return []
            history_calls.append(list(params))
            if len(params) > 1:
                raise OSError("batch history unavailable")
            return [
                dict(
                    house=2,
                    item_entry=params[0],
                    item_count=1,
                    price_paid=20000,
                    outcome="sold",
                )
            ]

        cache = {"entries": [100, 200]}
        quote = _load(itemplan_reads._prices, cache)
        row = green(entry=100, sell_price=100)
        with mock.patch.object(itemplan_reads, "_fetch", side_effect=fetch):
            verdict = decide(row, value=lambda item: quote("Ot", item))
            # The history row sold for 20,000 less the five percent cut.
            self.assertEqual(19000, quote("Ot", {"entry": 200, "sell_price": 100}))
        self.assertEqual(lootpolicy.BANK_OR_AUCTION, verdict.route)
        self.assertEqual([[100, 200], [100], [200]], history_calls)
        self.assertNotIn("Ot", cache["prices"])

    def test_failed_batch_live_listings_retry_singly_without_cached_prices(self):
        history_calls = []
        first_listing = True

        def fetch(_cur, sql, params):
            nonlocal first_listing
            if "SELECT race" in sql:
                return [{"race": 2}]
            if sql == itemplan_data.LISTINGS_SQL:
                if first_listing:
                    first_listing = False
                    raise OSError("live listings unavailable")
                return []
            history_calls.append(list(params))
            return [
                dict(
                    house=2,
                    item_entry=params[0],
                    item_count=1,
                    price_paid=20000,
                    outcome="sold",
                )
            ]

        cache = {"entries": [100, 200]}
        quote = _load(itemplan_reads._prices, cache)
        with mock.patch.object(itemplan_reads, "_fetch", side_effect=fetch):
            # A failed batch leaves no history result; each singleton is read.
            self.assertEqual(19000, quote("Ot", {"entry": 100, "sell_price": 100}))
            self.assertEqual(19000, quote("Ot", {"entry": 200, "sell_price": 100}))
        self.assertEqual([[100], [200]], history_calls)
        self.assertNotIn("Ot", cache["prices"])


class FailedSinglePricesKeepThePiece(unittest.TestCase):
    def test_single_history_failure_outside_the_plan_keeps_the_piece(self):
        def fetch(_cur, sql, _params):
            if "SELECT race" in sql:
                return [{"race": 2}]
            if sql == itemplan_data.LISTINGS_SQL:
                return []
            raise RuntimeError("history unavailable")

        quote = _load(itemplan_reads._prices, None)
        row = green(entry=200, sell_price=100)
        with mock.patch.object(itemplan_reads, "_fetch", side_effect=fetch):
            self.assertIsNone(quote("Ot", row))
            # A failed history read must not turn the vendor fallback into trash.
            self.assertEqual(
                lootpolicy.BANK_OR_AUCTION,
                decide(row, value=lambda item: quote("Ot", item)).route,
            )

    def test_failed_unprimed_single_history_read_keeps_and_retries(self):
        history_calls = []

        def fetch(_cur, sql, params):
            if "SELECT race" in sql:
                return [{"race": 2}]
            if sql == itemplan_data.LISTINGS_SQL:
                return []
            history_calls.append(list(params))
            if params == [200] and history_calls.count([200]) == 1:
                raise RuntimeError("history unavailable")
            return [
                dict(
                    house=2,
                    item_entry=params[0],
                    item_count=1,
                    price_paid=20000,
                    outcome="sold",
                )
            ]

        cache = {"entries": [100]}
        quote = _load(itemplan_reads._prices, cache)
        row = green(entry=200, sell_price=100)
        with mock.patch.object(itemplan_reads, "_fetch", side_effect=fetch):
            self.assertEqual(
                lootpolicy.BANK_OR_AUCTION,
                decide(row, value=lambda item: quote("Ot", item)).route,
            )
            self.assertNotIn(("Ot", 200), cache["single"])
            # The retry reads the history row sold for 20,000 less the cut.
            self.assertEqual(19000, quote("Ot", row))
            self.assertEqual(19000, quote("Ot", row))
        self.assertEqual([[100], [200], [200]], history_calls)

    def test_type_error_in_row_keeps_piece_and_the_next_piece_is_priced(self):
        def prices(_cur, _names, entries, *, strict=False):
            return {entry: (20000, 1) for entry in entries}, ""

        quote = _load(prices, {"entries": [100]})
        # A non-empty list cannot be converted to an integer.
        row = green(entry=[200], sell_price=100)
        self.assertIsNone(quote("Ot", row))
        self.assertEqual(
            lootpolicy.BANK_OR_AUCTION,
            decide(row, value=lambda item: quote("Ot", item)).route,
        )
        self.assertEqual(19000, quote("Ot", {"entry": 100, "sell_price": 100}))


if __name__ == "__main__":
    unittest.main()
