"""The answered share rows read stays fast, and a failed one does not take the
quester pass down (Refs #2342).

Live on 2026-12-01 the read behind the share backoff timed out on most
passes: written as a row-value `IN (subquery)`, MySQL ran it as a semijoin
that walked each holder's whole share history once per recent answered row.
Each timeout failed the whole quester pass, although every quester's move
had already been started before sharing ran.

These drive the bridge with the database stubbed: the statements the read
sends and the parameters it binds, which holders are asked about, and what a
failed share does to the quester pass. The SQL itself parses in
test_sql_parse and runs over SQLite in test_command_log_reads; the read's plan
and timing are the live measurement in the PR.
"""

import logging
import unittest
from unittest import mock

import readtimeout
from test_guildsocial_bridge import bridge


class _Cursor:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=()):
        self.calls.append((sql, tuple(params)))

    def fetchall(self):
        return self.rows


class _Conn:
    def __init__(self, cur):
        self.cur = cur

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self.cur


class _Timeout(Exception):
    """The driver's lost-connection error, as readtimeout recognises it."""


def _timeout():
    exc = _Timeout(
        readtimeout.LOST_CONNECTION,
        "Lost connection to MySQL server during query (timed out)",
    )
    exc.read_name, exc.read_seconds = "answered share rows", 10.0
    return exc


class TheReadNamesTheRefusedTriples(unittest.TestCase):
    ROW = {
        "target_name": "Velo",
        "target_arg": "Bromli",
        "command": "share quest:1",
        "status": "error",
        "result": '{"reason":"x"}',
        "age_s": 60,
    }

    def read(self, holders, rows=()):
        cur = _Cursor(rows)
        with mock.patch.object(bridge, "_connect", lambda: _Conn(cur)):
            out = bridge._answered_share_rows(90, 8, 168, holders)
        return cur, out

    def test_the_refused_triples_are_values_and_no_join_order_is_forced(self):
        """A subquery in the IN is the semijoin of #2342, and a pinned order
        would keep the index on the triple from being used (#4473)."""
        other = {**self.ROW, "command": "share quest:2"}
        cur, _ = self.read(["Velo"], [self.ROW, other])
        _, (sql, params) = cur.calls
        self.assertIn(
            "(o.target_name, o.target_arg, o.command) IN ((%s,%s,%s),(%s,%s,%s))", sql
        )
        self.assertNotIn("JOIN", sql)
        self.assertEqual(
            params,
            (
                90,
                "Velo",
                "Bromli",
                "share quest:1",
                "Velo",
                "Bromli",
                "share quest:2",
                8,
            ),
        )
        self.assertEqual(sql.count("%s"), len(params))

    def test_only_the_asking_holders_are_read(self):
        cur, _ = self.read(["Velo", "Bromli", "Velo"])
        ((sql, params),) = cur.calls
        self.assertEqual(params, (168, "Bromli", "Velo"))
        self.assertEqual(sql.count("%s"), len(params))
        self.assertIn("target_name IN (%s,%s)", sql)

    def test_no_holder_reads_nothing(self):
        def connect():
            raise AssertionError("no holder must not open a connection")

        with mock.patch.object(bridge, "_connect", connect):
            self.assertEqual(bridge._answered_share_rows(90, 8, 168, []), [])

    def test_the_rows_come_back_as_backed_off_reads_them(self):
        _, out = self.read(["Velo"], [self.ROW])
        self.assertEqual(
            out, [("Velo", "Bromli", "share quest:1", "error", '{"reason":"x"}', 60)]
        )


class TheShareAsksAboutItsOwnHolders(unittest.TestCase):
    def test_the_family_names_reach_the_read(self):
        asked = []
        with mock.patch.multiple(
            bridge,
            _fetch_family_quests=lambda names: ([], {}),
            _fetch_parties=lambda names: None,
            _recent_share_keys=lambda minutes: set(),
            _answered_share_rows=lambda days, depth, recent_hours, holders: (
                asked.append(list(holders)) or []
            ),
            _insert_share=lambda grant: 1,
        ):
            bridge._share_family_quests(["Bromli", "Velo"])
        self.assertEqual(asked, [["Bromli", "Velo"]])


class AFailedShareLeavesTheQuesterPassStanding(unittest.TestCase):
    def test_one_guilds_timeout_is_said_and_the_next_guild_still_shares(self):
        guilds = list(bridge.raidteams.QUESTERS)
        self.assertGreater(len(guilds), 1)
        names = set()
        for g in guilds:
            names |= set(bridge.raidteams.quester_names(g))
        shared = []

        def share(party, zone, label):
            if not shared:
                shared.append(label)
                raise _timeout()
            shared.append(label)

        with (
            mock.patch.object(bridge, "_share_family_quests", share),
            self.assertLogs(bridge.log, logging.WARNING) as logs,
        ):
            bridge._share_quester_quests(names)
        self.assertEqual(len(shared), len(guilds))
        self.assertEqual(len(logs.records), 1)
        self.assertIn(
            "questers (%s) sharing: pass failed; the 'answered share rows' read timed out"
            % guilds[0],
            logs.output[0],
        )
        self.assertIsNone(logs.records[0].exc_info)


if __name__ == "__main__":
    unittest.main()
