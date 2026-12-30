"""The sale writer answers once: route, sell, or leave (#4581).

One verdict is read in `_insert_sell` and handed down. `_disenchant_instead`
does not ask again. Anything unread, the disenchant facts included, is left.
An upgrade or a hold is never routed; after the granted wait it is sold.
A bank or auction piece is left when the sale was refused, before any route
is asked, and takes the route when a floor grant let the sale go. A
disenchant takes the route. A vendor takes it when the sale was allowed.
With no route, a sale stands only when that one verdict allowed it.
A database fault leaves the piece. A programming error raises. The sale
INSERT is the statement that also proves no route row, give or mail is
pending for the guid.
"""

from __future__ import annotations

import inspect
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bag_pressure  # noqa: E402
import keep  # noqa: E402
import lootpolicy  # noqa: E402
import test_epic_kept as base  # noqa: E402
from test_floor_place import _CommandLog  # noqa: E402
from test_loot_policy import piece  # noqa: E402

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)
FACTS = bag_pressure.DisenchantFacts(4, 2, 60, 25, False)
BOUND = bag_pressure.DisenchantFacts(4, 2, 60, 25, True)


def function_text(name: str) -> str:
    start = BRIDGE.index("\ndef %s(" % name)
    return BRIDGE[start : BRIDGE.index("\ndef ", start + 1)]


def kinds(sql_rows):
    found = []
    for sql, params in sql_rows:
        if "INSERT INTO overseer_command" not in sql:
            continue
        if (
            params
            and len(params) >= 3
            and params[2]
            in (
                "give",
                "mail",
                "disenchant",
                "sell",
            )
        ):
            found.append(params[2])
        elif "'sell'" in sql:
            found.append("sell")
        elif "'disenchant'" in sql:
            found.append("disenchant")
    return found


class TheWriterAnswersOnce(unittest.TestCase):
    """`_insert_sell` against the same fake world the other writer tests use."""

    def setUp(self):
        self.inner = base.WriterGateTest("test_an_ordinary_sale_is_untouched")
        self.inner.setUp()
        self.addCleanup(self.inner.doCleanups)
        self.bridge = self.inner.bridge
        self.asks = []
        real = self.bridge._policy_verdict

        def once(holder, row, classes):
            self.asks.append(int(row["item_guid"]))
            return real(holder, row, classes)

        patches = (
            mock.patch.object(self.bridge, "_policy_verdict", side_effect=once),
            mock.patch.object(self.bridge, "DISENCHANT_ROUTE", True),
            mock.patch.object(self.bridge, "_disenchant_facts", return_value=FACTS),
            mock.patch.object(
                self.bridge, "_family_enchanters", return_value={"Og": 60}
            ),
            mock.patch.object(
                self.bridge, "_expected_auction_copper", return_value=800
            ),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def sell(self, guid, holder="Grug", quality=2):
        return self.bridge._insert_sell(self.inner.candidate(holder, guid, quality))

    def grant(self, guid, holder="Grug", waited=0.0, free=0):
        self.bridge._FLOOR_RELIEF_SALES[(holder, guid)] = {
            "free_slots": free,
            "waited_seconds": waited,
            "recipe_useless": False,
        }

    def use_keep(self, fetch, clock=None):
        keeper = keep.Keep(fetch, clock=clock or (lambda: 0.0))
        patch = mock.patch.object(self.bridge, "_KEEP", keeper)
        patch.start()
        self.addCleanup(patch.stop)
        return keeper

    def gray(self, guid):
        self.inner.facts[guid] = piece(
            item_guid=guid,
            quality=0,
            name="Linen Scrap",
            bonding=0,
            sell_price=1,
            quest_needed=False,
        )

    def test_the_verdict_is_read_once_and_handed_down(self):
        self.inner.facts[7101] = piece(
            item_guid=7101, quality=2, sell_price=100, quest_needed=False
        )
        self.inner.wanted[7101] = ()
        self.sell(7101)
        self.assertEqual(self.asks, [7101])
        body = function_text("_disenchant_instead")
        self.assertNotIn("_policy_verdict(", body)
        self.assertNotIn("_policy_refusal(", body)
        params = inspect.signature(self.bridge._disenchant_instead).parameters
        self.assertIn("verdict", params)
        call = function_text("_insert_sell")
        self.assertIn("verdict", call[call.index("_disenchant_instead(") :])

    def test_the_answer_is_route_sell_or_leave(self):
        self.assertTrue(
            hasattr(self.bridge, "_SaleAnswer"),
            "the writer still answers with a row id, 0, or None",
        )
        answer = self.bridge._SaleAnswer
        self.assertEqual([answer.ROUTE, answer.SELL, answer.LEAVE], list(answer))
        verdict = lootpolicy.Verdict(lootpolicy.VENDOR, "gray or junk")
        self.assertIs(
            self.bridge._disenchant_instead("Grug", 7102, verdict, True),
            answer.ROUTE,
        )

    def test_unread_policy_facts_leave_the_piece(self):
        wrote = self.sell(7103)
        self.assertFalse(wrote)
        self.assertEqual(self.inner.inserts(), [])

    def test_unread_disenchant_facts_leave_a_piece_the_policy_would_sell(self):
        self.inner.facts[7104] = piece(
            item_guid=7104, quality=0, name="Linen Scrap", bonding=0
        )
        with mock.patch.object(self.bridge, "_disenchant_facts", return_value=None):
            wrote = self.sell(7104, quality=0)
        self.assertFalse(wrote)
        self.assertEqual(kinds(self.inner.inserts()), [])

    def test_an_upgrade_is_never_routed_and_sells_only_after_the_wait(self):
        guid = 7105
        self.inner.facts[guid] = piece(
            item_guid=guid,
            quality=2,
            sell_price=100,
            quest_needed=False,
            holder_level=60,
        )
        self.inner.wanted[guid] = ("Zrog",)
        self.grant(guid, waited=0)
        self.assertFalse(self.sell(guid))
        self.assertEqual(kinds(self.inner.inserts()), [])
        self.inner.sql.clear()
        self.grant(guid, waited=lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS)
        self.assertTrue(self.sell(guid))
        self.assertEqual(kinds(self.inner.inserts()), ["sell"])

    def test_a_hold_is_never_routed_and_sells_only_after_the_grant(self):
        guid = 7106
        # Bound, and the holder has not reached its level: a judged hold.
        self.inner.facts[guid] = piece(
            item_guid=guid, instance_flags=1, sell_price=100, quest_needed=False
        )
        self.inner.wanted[guid] = ()
        with (
            mock.patch.object(self.bridge, "_disenchant_facts", return_value=BOUND),
            mock.patch.object(
                self.bridge, "_family_enchanters", return_value={"Grug": 300}
            ),
        ):
            self.assertFalse(self.sell(guid))
            self.assertEqual(kinds(self.inner.inserts()), [])
            self.inner.sql.clear()
            self.grant(guid)
            self.assertTrue(self.sell(guid))
            self.assertEqual(kinds(self.inner.inserts()), ["sell"])

    def test_an_upgrade_out_of_reach_is_never_routed(self):
        guid = 7107
        self.inner.facts[guid] = piece(
            item_guid=guid,
            quality=2,
            sell_price=100,
            quest_needed=False,
            holder_level=60,
        )
        shelved = lootpolicy.Verdict(
            lootpolicy.BANK_OR_AUCTION,
            "only members out of reach",
            wanted_by=("Zrog",),
            out_of_reach=True,
        )
        with mock.patch.object(self.bridge, "_policy_verdict", return_value=shelved):
            self.grant(guid, waited=0)
            self.assertFalse(self.sell(guid))
            self.assertEqual(kinds(self.inner.inserts()), [])
            self.inner.sql.clear()
            self.grant(guid, waited=lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS)
            self.assertTrue(self.sell(guid))
            self.assertEqual(kinds(self.inner.inserts()), ["sell"])

    def test_bank_auction_disenchant_and_vendor_take_the_route(self):
        # 7110 is bank or auction with the sale refused: nothing is written,
        # and the route is not asked. Disenchant, and vendor when the sale
        # was allowed, take the route.
        asked = []

        def facts(guid):
            asked.append(int(guid))
            return FACTS

        cases = (
            (7110, lootpolicy.BANK_OR_AUCTION, False, False),
            (7111, lootpolicy.DISENCHANT, False, True),
            (7112, lootpolicy.VENDOR, True, True),
        )
        with mock.patch.object(self.bridge, "_disenchant_facts", side_effect=facts):
            for guid, route, may, expect_route in cases:
                with self.subTest(route=route):
                    self.inner.sql.clear()
                    asked.clear()
                    self.inner.facts[guid] = piece(
                        item_guid=guid,
                        quality=2,
                        sell_price=100,
                        quest_needed=False,
                    )
                    self.inner.wanted[guid] = ()
                    verdict = lootpolicy.Verdict(route, route)
                    with mock.patch.object(
                        self.bridge, "_policy_verdict", return_value=verdict
                    ):
                        wrote = self.sell(guid)
                    if expect_route:
                        self.assertTrue(wrote)
                        self.assertEqual(kinds(self.inner.inserts()), ["give"])
                    else:
                        self.assertFalse(wrote)
                        self.assertEqual(self.inner.inserts(), [])
                        self.assertEqual(asked, [])
                    self.assertTrue(may or route != lootpolicy.VENDOR)

    def test_a_bank_or_auction_floor_grant_takes_the_route(self):
        guid = 7113
        self.inner.facts[guid] = piece(
            item_guid=guid, quality=2, sell_price=100, quest_needed=False
        )
        self.inner.wanted[guid] = ()
        self.grant(guid, free=0)
        verdict = lootpolicy.Verdict(
            lootpolicy.BANK_OR_AUCTION, lootpolicy.BANK_OR_AUCTION
        )
        with mock.patch.object(self.bridge, "_policy_verdict", return_value=verdict):
            wrote = self.sell(guid)
        self.assertTrue(wrote)
        self.assertEqual(kinds(self.inner.inserts()), ["give"])

    def test_a_floor_grant_logs_the_substitution_before_the_write(self):
        guid = 7114
        free = 2
        self.inner.facts[guid] = piece(
            item_guid=guid, quality=2, sell_price=100, quest_needed=False
        )
        self.inner.wanted[guid] = ()
        self.grant(guid, free=free)
        self.inner.lines.clear()
        verdict = lootpolicy.Verdict(
            lootpolicy.BANK_OR_AUCTION, lootpolicy.BANK_OR_AUCTION
        )
        seen = []
        connect = self.bridge._connect

        def watching():
            seen.append(
                any(line.startswith("floor relief:") for line in self.inner.lines)
            )
            return connect()

        with (
            mock.patch.object(self.bridge, "_policy_verdict", return_value=verdict),
            mock.patch.object(self.bridge, "_connect", side_effect=watching),
        ):
            wrote = self.sell(guid)
        line = "floor relief: holder=%s guid=%d free=%d verdict=%s substitute=%s" % (
            "Grug",
            guid,
            free,
            lootpolicy.BANK_OR_AUCTION,
            "route",
        )
        self.assertEqual([line], [row for row in self.inner.lines if row == line])
        self.assertTrue(wrote)
        self.assertEqual(kinds(self.inner.inserts()), ["give"])
        self.assertTrue(seen)
        self.assertTrue(seen[0])

    def test_an_unread_price_leaves_a_granted_piece(self):
        # A bank or auction piece a floor grant would sell, whose auction
        # price cannot be read at the write: no sale, the route is not even
        # asked, so no disenchant and no give (#4581). The same question
        # `_floor_relief_kept_rows` asks at the pick, asked at the write.
        guid = 7115
        self.inner.facts[guid] = piece(
            item_guid=guid, quality=2, sell_price=100, quest_needed=False
        )
        self.inner.wanted[guid] = ()
        self.grant(guid, free=0)
        asked = []

        def facts(item_guid):
            asked.append(int(item_guid))
            return FACTS

        verdict = lootpolicy.Verdict(
            lootpolicy.BANK_OR_AUCTION, lootpolicy.BANK_OR_AUCTION
        )
        with (
            mock.patch.object(self.bridge, "_policy_verdict", return_value=verdict),
            mock.patch.object(
                self.bridge, "_expected_auction_copper", return_value=None
            ),
            mock.patch.object(self.bridge, "_disenchant_facts", side_effect=facts),
        ):
            wrote = self.sell(guid)
        self.assertFalse(wrote)
        self.assertEqual(self.inner.inserts(), [])
        self.assertEqual(asked, [])

    def test_a_readable_price_keeps_the_grant_selling_as_today(self):
        # The control: the same grant on the same piece, with a price the
        # write can read, sells as before the gate (#4581).
        guid = 7116
        self.inner.facts[guid] = piece(
            item_guid=guid, quality=2, sell_price=100, quest_needed=False
        )
        self.inner.wanted[guid] = ()
        self.grant(guid, free=0)
        verdict = lootpolicy.Verdict(
            lootpolicy.BANK_OR_AUCTION, lootpolicy.BANK_OR_AUCTION
        )
        with (
            mock.patch.object(self.bridge, "_policy_verdict", return_value=verdict),
            mock.patch.object(
                self.bridge, "_expected_auction_copper", return_value=800
            ),
        ):
            wrote = self.sell(guid)
        self.assertTrue(wrote)
        self.assertEqual(kinds(self.inner.inserts()), ["give"])

    def test_no_route_sells_only_when_the_verdict_allowed_it(self):
        # The core will not break this down, so there is no route.
        none = bag_pressure.DisenchantFacts(4, 2, 60, 500, False)
        allowed = (
            (7120, lootpolicy.VENDOR, True, ["sell"]),
            (7121, lootpolicy.BANK_OR_AUCTION, False, []),
            (7122, lootpolicy.DISENCHANT, False, []),
        )
        for guid, route, _may, expect in allowed:
            with self.subTest(route=route):
                self.inner.sql.clear()
                self.inner.facts[guid] = piece(
                    item_guid=guid, quality=2, sell_price=100, quest_needed=False
                )
                verdict = lootpolicy.Verdict(route, route)
                with (
                    mock.patch.object(
                        self.bridge, "_policy_verdict", return_value=verdict
                    ),
                    mock.patch.object(
                        self.bridge, "_disenchant_facts", return_value=none
                    ),
                ):
                    self.sell(guid)
                self.assertEqual(kinds(self.inner.inserts()), expect)

    def test_a_database_fault_leaves_the_piece(self):
        self.inner.facts[7130] = piece(
            item_guid=7130, quality=0, name="Linen Scrap", bonding=0
        )
        err = self.bridge.pymysql.err.MySQLError(2003, "down")
        with mock.patch.object(self.bridge, "_disenchant_facts", side_effect=err):
            wrote = self.sell(7130, quality=0)
        self.assertFalse(wrote)
        self.assertEqual(kinds(self.inner.inserts()), [])

    def test_a_programming_error_raises(self):
        self.inner.facts[7131] = piece(
            item_guid=7131, quality=2, sell_price=100, quest_needed=False
        )
        self.inner.wanted[7131] = ()
        with (
            mock.patch.object(
                self.bridge, "_family_enchanters", side_effect=TypeError("bug")
            ),
            self.assertRaises(TypeError),
        ):
            self.sell(7131)

    def test_the_sale_insert_proves_nothing_is_pending_for_the_guid(self):
        body = function_text("_insert_sell")
        insert = body[body.index("INSERT INTO overseer_command") :]
        self.assertIn("NOT EXISTS", insert)
        self.assertIn("kind IN ('give', 'mail', 'trade', 'disenchant')", insert)
        self.assertIn("kind IN ('disenchant', 'give')", insert)
        self.assertLess(body.index("_loot_policy_blocks("), body.index("INSERT"))
        guid = 7140
        self.inner.facts[guid] = piece(
            item_guid=guid, quality=0, name="Linen Scrap", bonding=0
        )
        # The route is off, so a gray the policy sells reaches the INSERT.
        cases = (
            ("nothing pending", [], ["sell"]),
            (
                "a pending give",
                [
                    {
                        "kind": "give",
                        "command": "guid:%d" % guid,
                        "status": "pending",
                        "source": "guildshare",
                    }
                ],
                ["give"],
            ),
            (
                "a pending letter",
                [
                    {
                        "kind": "mail",
                        "command": "send item:%d subject:x" % guid,
                        "status": "claimed",
                        "source": "guildshare",
                    }
                ],
                ["mail"],
            ),
            (
                "a route row",
                [
                    {
                        "kind": "disenchant",
                        "command": "guid:%d count:1" % guid,
                        "status": "pending",
                        "source": "disenchant-route",
                    }
                ],
                ["disenchant"],
            ),
            (
                "a claimed trade",
                [
                    {
                        "kind": "trade",
                        "command": "guid:%d" % guid,
                        "status": "claimed",
                        "source": "gear",
                    }
                ],
                ["trade"],
            ),
        )
        for name, seeded, expect in cases:
            with self.subTest(name=name):
                pending = [dict(row) for row in seeded]
                conn = _PendingConnection(pending)

                def connect(conn=conn):
                    return conn

                with (
                    mock.patch.object(self.bridge, "DISENCHANT_ROUTE", False),
                    mock.patch.object(self.bridge, "_connect", side_effect=connect),
                ):
                    wrote = self.sell(guid, quality=0)
                self.assertEqual([row["kind"] for row in pending], expect)
                self.assertEqual(bool(wrote), expect == ["sell"])

    def test_a_reservation_list_never_read_sells_nothing_and_disenchants_nothing(self):
        calls = {"n": 0}

        def fetch():
            calls["n"] += 1
            raise RuntimeError("down")

        self.use_keep(fetch)
        guid = 7301
        self.inner.facts[guid] = piece(
            item_guid=guid, quality=2, sell_price=100, quest_needed=False
        )
        self.inner.wanted[guid] = ()
        self.inner.lines.clear()
        self.assertFalse(self.sell(guid))
        self.assertEqual(kinds(self.inner.inserts()), [])
        never = [line for line in self.inner.lines if "never read" in line]
        self.assertEqual(len(never), 1, self.inner.lines)
        self.assertEqual(calls["n"], 1)
        self.inner.sql.clear()
        self.inner.lines.clear()
        verdict = lootpolicy.Verdict(lootpolicy.VENDOR, "gray or junk")
        answer = self.bridge._disenchant_instead("Grug", guid, verdict, True)
        self.assertIs(answer, self.bridge._SaleAnswer.LEAVE)
        self.assertEqual(kinds(self.inner.inserts()), [])
        never = [line for line in self.inner.lines if "never read" in line]
        self.assertEqual(len(never), 1, self.inner.lines)
        self.assertEqual(calls["n"], 1)

    def test_a_failed_refresh_keeps_a_reserved_piece_and_sells_the_free_one(self):
        clock = [0.0]
        calls = {"n": 0}
        reserved = 7302
        free = 7303

        def fetch():
            calls["n"] += 1
            if calls["n"] > 1:
                raise RuntimeError("down")
            return [
                {
                    "character_name": "Grug",
                    "item_entry": 1,
                    "item_guid": reserved,
                }
            ]

        self.use_keep(fetch, clock=lambda: clock[0])
        self.gray(reserved)
        self.gray(free)
        with mock.patch.object(self.bridge, "DISENCHANT_ROUTE", False):
            self.assertFalse(self.sell(reserved, quality=0))
            self.assertEqual(kinds(self.inner.inserts()), [])
            clock[0] = 120.0
            self.inner.sql.clear()
            self.assertFalse(self.sell(reserved, quality=0))
            self.assertEqual(kinds(self.inner.inserts()), [])
            self.inner.sql.clear()
            self.assertTrue(self.sell(free, quality=0))
        self.assertEqual(kinds(self.inner.inserts()), ["sell"])
        self.assertEqual(calls["n"], 2)

    def test_an_empty_reservation_list_that_was_read_still_sells(self):
        calls = {"n": 0}

        def fetch():
            calls["n"] += 1
            return []

        keeper = self.use_keep(fetch)
        guid = 7304
        self.gray(guid)
        with mock.patch.object(self.bridge, "DISENCHANT_ROUTE", False):
            self.assertTrue(self.sell(guid, quality=0))
        self.assertEqual(kinds(self.inner.inserts()), ["sell"])
        self.assertFalse(keeper.unread)
        self.assertEqual(calls["n"], 1)


class APlanDisenchantRowHoldsTheSale(unittest.TestCase):
    """A pending `itemplan-disenchant` row for the guid holds the sale (#4581).

    The sale INSERT runs over SQLite here, so the statement itself decides:
    a pending or claimed `disenchant` row from any source holds the sale,
    and an `error` row holds nothing, because the breakdown never went out.
    """

    def setUp(self):
        self.inner = base.WriterGateTest("test_an_ordinary_sale_is_untouched")
        self.inner.setUp()
        self.addCleanup(self.inner.doCleanups)
        self.bridge = self.inner.bridge
        self.log = _CommandLog()
        self.addCleanup(self.log.db.close)
        patches = (
            mock.patch.object(self.bridge, "DISENCHANT_ROUTE", False),
            mock.patch.object(self.bridge, "_connect", side_effect=self.log.connection),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def sell(self, guid):
        self.inner.facts[guid] = piece(
            item_guid=guid,
            quality=0,
            name="Linen Scrap",
            bonding=0,
            sell_price=1,
            quest_needed=False,
        )
        return self.bridge._insert_sell(self.inner.candidate("Grug", guid, quality=0))

    def seed(self, guid, status):
        self.log.seed_plan_disenchant(guid, status)

    def sales(self):
        return [
            dict(row)
            for row in self.log.db.execute(
                "SELECT command FROM overseer_command WHERE kind = 'sell'"
            ).fetchall()
        ]

    def test_a_pending_plan_disenchant_row_holds_the_sale(self):
        self.seed(7601, "pending")
        self.assertFalse(self.sell(7601))
        self.assertEqual(self.sales(), [])

    def test_an_error_plan_disenchant_row_holds_nothing(self):
        self.seed(7602, "error")
        self.assertTrue(self.sell(7602))
        self.assertEqual(
            [row["command"] for row in self.sales()],
            ["guid:%d count:1" % 7602],
        )


class TwoFactRowsAreBothJudged(unittest.TestCase):
    """With `answer=True` every fact row of the command is judged (#4581).

    The first refusal ends the read with `(that verdict, False)`, as without
    `answer`. Only when every row allows the sale does the read answer with
    the FIRST row's verdict. One row changes nothing.
    """

    def setUp(self):
        self.inner = base.WriterGateTest("test_an_ordinary_sale_is_untouched")
        self.inner.setUp()
        self.addCleanup(self.inner.doCleanups)
        self.bridge = self.inner.bridge
        patch = mock.patch.object(self.bridge, "DISENCHANT_ROUTE", False)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_hold_after_an_allowed_row_ends_the_read_and_the_sale(self):
        guid = 7701
        allowed = piece(
            item_guid=guid,
            quality=0,
            name="Linen Scrap",
            bonding=0,
            sell_price=1,
            quest_needed=False,
        )
        # Bound, and the holder has not reached its level: a judged hold.
        held = piece(
            item_guid=guid, instance_flags=1, sell_price=100, quest_needed=False
        )
        patch = mock.patch.object(
            self.bridge, "_fetch_epic_facts", side_effect=lambda guids: [allowed, held]
        )
        patch.start()
        self.addCleanup(patch.stop)
        verdict, may_sell = self.bridge._loot_policy_blocks(
            "Grug", "guid:%d count:1" % guid, answer=True
        )
        self.assertEqual(verdict.route, lootpolicy.HOLD)
        self.assertFalse(may_sell)
        wrote = self.bridge._insert_sell(self.inner.candidate("Grug", guid, quality=0))
        self.assertFalse(wrote)
        self.assertEqual(self.inner.inserts(), [])


class _PendingCursor:
    def __init__(self, rows):
        self.rows = rows
        self.lastrowid = 0
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.rowcount = 0
        if "INSERT INTO overseer_command" in sql and "NOT EXISTS" in sql:
            exact, like_a, like_b = params[3], params[4], params[5]
            prefixes = (like_a[:-1], like_b[:-1])
            route_cmds = {params[8], params[9]}
            taken = False
            for row in self.rows:
                command = row["command"]
                if (
                    row["kind"] in ("give", "mail", "trade", "disenchant")
                    and row["status"] in ("pending", "claimed")
                    and (command == exact or command.startswith(prefixes))
                ):
                    taken = True
                if (
                    row["kind"] in ("disenchant", "give")
                    and row.get("source") == params[6]
                    and command in route_cmds
                ):
                    taken = True
            if taken:
                return
            self.rows.append(
                {
                    "kind": "sell",
                    "command": params[1],
                    "status": "pending",
                    "source": params[2],
                }
            )
            self.lastrowid = len(self.rows)
            self.rowcount = 1
            return
        if "INSERT INTO overseer_command" in sql:
            kind = params[2] if len(params) > 2 else "sell"
            if kind not in ("give", "mail", "disenchant", "sell"):
                kind = "sell"
            self.rows.append(
                {
                    "kind": kind,
                    "command": params[1],
                    "status": "pending",
                    "source": params[-1] if params else "",
                }
            )
            self.lastrowid = len(self.rows)
            self.rowcount = 1

    def fetchone(self):
        return None

    def fetchall(self):
        return []


class _PendingConnection:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return _PendingCursor(self.rows)


if __name__ == "__main__":
    unittest.main()
