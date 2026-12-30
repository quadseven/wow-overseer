"""Missed-quorum cooldown is 90 minutes from when the module ended the order (#2571).

Invented family names only (Oak).
"""

import sqlite3
import unittest

import spirerun

NOW = 1_767_100_000.0


class MissedQuorumCooldown(unittest.TestCase):
    def test_missed_quorum_waits_90_minutes_from_module_end_not_queue_finish(self):
        # Module ended the order 90m+1s ago; queue row was closed only 10m ago.
        ready = spirerun.Last(
            finished_at=NOW - 600,
            cleared=False,
            entered=False,
            quorum_ended_at=NOW - spirerun.AFTER_NO_QUORUM_SECONDS - 1,
        )
        self.assertEqual(spirerun.AFTER_NO_QUORUM_SECONDS, 90 * 60)
        self.assertEqual(ready.wait, spirerun.AFTER_NO_QUORUM_SECONDS)
        self.assertIsNotNone(spirerun.order_slot([], ready, NOW))

        # 60s before the 90-minute mark: still waits, and wait_line counts from module end.
        waiting = spirerun.Last(
            finished_at=NOW - 600,
            cleared=False,
            entered=False,
            quorum_ended_at=NOW - spirerun.AFTER_NO_QUORUM_SECONDS + 120,
        )
        self.assertIsNone(spirerun.order_slot([], waiting, NOW))
        said = spirerun.wait_line(waiting, NOW)
        self.assertIn("2 minutes left", said)

    def test_other_no_entry_failure_keeps_three_hour_wait_from_finished_at(self):
        # Failed for another reason (restages / ceiling): quorum_ended_at is None -> 3h.
        other = spirerun.Last(
            finished_at=NOW - spirerun.AFTER_NO_QUORUM_SECONDS - 600,
            cleared=False,
            entered=False,
            quorum_ended_at=None,
        )
        self.assertEqual(other.wait, spirerun.AFTER_NO_ENTRY_SECONDS)
        self.assertIsNone(spirerun.order_slot([], other, NOW))

        past_three_hours = spirerun.Last(
            finished_at=NOW - spirerun.AFTER_NO_ENTRY_SECONDS - 1,
            cleared=False,
            entered=False,
            quorum_ended_at=None,
        )
        self.assertIsNotNone(spirerun.order_slot([], past_three_hours, NOW))

    def test_stopped_cleared_and_entered_keep_their_own_waits(self):
        stopped = spirerun.Last(
            finished_at=NOW - 600,
            cleared=False,
            cancelled=True,
            entered=False,
            quorum_ended_at=NOW - 99999,
        )
        self.assertEqual(stopped.wait, spirerun.AFTER_CANCEL_SECONDS)
        self.assertIsNone(spirerun.order_slot([], stopped, NOW))

        cleared = spirerun.Last(
            finished_at=NOW - 600,
            cleared=True,
            entered=True,
            quorum_ended_at=NOW - 99999,
        )
        self.assertEqual(cleared.wait, spirerun.AFTER_CLEAR_SECONDS)
        self.assertIsNone(spirerun.order_slot([], cleared, NOW))

        entered_failed = spirerun.Last(
            finished_at=NOW - 600,
            cleared=False,
            entered=True,
            quorum_ended_at=NOW - 99999,
        )
        self.assertEqual(entered_failed.wait, spirerun.AFTER_FAILURE_SECONDS)
        self.assertIsNone(spirerun.order_slot([], entered_failed, NOW))

    def test_last_of_and_last_sql_read_quorum_ended_at(self):
        row = {
            "finished_at": NOW - 600,
            "cleared": 0,
            "status": "done",
            "entered": 0,
            "quorum_ended_at": NOW - 5401,
        }
        last = spirerun.last_of(row)
        self.assertEqual(last.quorum_ended_at, NOW - 5401)
        self.assertIsNone(
            spirerun.last_of(dict(row, quorum_ended_at=None)).quorum_ended_at
        )

        # Verify LAST_SQL runs cleanly on SQLite and picks the module's IDLE timestamp.
        sql = spirerun.LAST_SQL
        self.assertIn("AS quorum_ended_at", sql)

        def query_last(*events):
            db = sqlite3.connect(":memory:")
            try:
                db.row_factory = sqlite3.Row
                db.execute(
                    "CREATE TABLE overseer_dungeon_queue ("
                    "id INTEGER PRIMARY KEY, family TEXT, keyword TEXT, "
                    "source TEXT, status TEXT, started_at INTEGER, "
                    "finished_at INTEGER, created_at INTEGER)"
                )
                db.execute(
                    "CREATE TABLE overseer_dungeon_run_event ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, family TEXT, kind TEXT, "
                    "phase TEXT, detail TEXT, created_at INTEGER)"
                )
                db.execute(
                    "INSERT INTO overseer_dungeon_queue VALUES "
                    "(391, 'Oak', 'ubrs', 'overseer:spire', 'done', 1000, 9000, 900)"
                )
                for phase, detail, ts in events:
                    db.execute(
                        "INSERT INTO overseer_dungeon_run_event "
                        "(family, kind, phase, detail, created_at) "
                        "VALUES ('Oak', 'phase', ?, ?, ?)",
                        (phase, detail, ts),
                    )
                sqlite_sql = (
                    sql.replace("COLLATE utf8mb4_unicode_ci", "")
                    .replace("UNIX_TIMESTAMP(q.finished_at)", "q.finished_at")
                    .replace("UNIX_TIMESTAMP(e.created_at)", "e.created_at")
                    .replace("q.finished_at - INTERVAL 10 SECOND", "q.finished_at - 10")
                    .replace("q.finished_at + INTERVAL 10 SECOND", "q.finished_at + 10")
                    .replace("LEFT(n.source, 9)", "SUBSTR(n.source, 1, 9)")
                    .replace("%s", "?")
                )
                return dict(
                    db.execute(sqlite_sql, ("Oak", "ubrs", "overseer:spire")).fetchone()
                )
            finally:
                db.close()

        q_row = query_last(
            ("FORM", "IDLE -> FORM", 1010),
            (
                "IDLE",
                "ASSEMBLE -> IDLE: the raid never reached a quorum at the door; the order ends",
                7400,
            ),
        )
        self.assertEqual(q_row["quorum_ended_at"], 7400)

        wipe_row = query_last(
            ("FORM", "IDLE -> FORM", 1010),
            ("IDLE", "CLEAR -> IDLE: raid wiped; waiting out sickness", 7400),
        )
        self.assertIsNone(wipe_row["quorum_ended_at"])


if __name__ == "__main__":
    unittest.main()
