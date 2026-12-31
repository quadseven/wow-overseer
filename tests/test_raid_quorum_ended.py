"""End an active raid self-order when mod-overseer ended it for no quorum (#2571).

Invented family names only (Oak, Ash, Elm, Fir, Yew).
"""

import sqlite3
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import campaignqueue
    import jobs
    import mcorder
    import raidrun
    import spirerun
    from test_guildsocial_bridge import bridge


def _active_order(
    entry_id: int = 391,
    keyword: str = spirerun.KEYWORD,
    source: str = spirerun.SOURCE,
):
    return {
        "id": entry_id,
        "family": "Oak",
        "keyword": keyword,
        "runs_wanted": 1,
        "status": campaignqueue.ACTIVE,
        "position": 0,
        "source": source,
    }


class QuorumEndedOrderReleasesFamily(unittest.TestCase):
    def test_spire_ending_finishes_active_order_when_module_ended_for_quorum(self):
        # Ticket #2571: when mod-overseer transitions ASSEMBLE -> IDLE ("the order ends"),
        # spirerun.ending must finish the active order immediately rather than waiting 4h.
        move = spirerun.ending(
            [_active_order()],
            cleared=False,
            age_seconds=6400,
            restages=0,
            quorum_ended=True,
        )
        self.assertIsNotNone(move)
        self.assertEqual(move.finish, 391)
        self.assertTrue(move.quest)
        self.assertEqual(move.released_raid_job, jobs.raid_job(spirerun.KEYWORD))
        self.assertIn("quorum", move.why)

    def test_the_end_names_both_reasons_the_module_has(self):
        # The module closes its IDLE row with the same words when a raid that went
        # in has spent its tries at the bosses, and that raid had its quorum.
        move = spirerun.ending(
            [_active_order()], cleared=False, age_seconds=6400, quorum_ended=True
        )
        self.assertIn("tries", move.why)

    def test_spire_ending_does_not_end_without_quorum_ended_before_ceiling(self):
        # A wipe IDLE (not quorum_ended) leaves the order running so the module can re-form.
        move = spirerun.ending(
            [_active_order()],
            cleared=False,
            age_seconds=6400,
            restages=0,
            quorum_ended=False,
        )
        self.assertIsNone(move)

    def test_persons_order_is_never_ended_by_quorum_ended(self):
        move = spirerun.ending(
            [_active_order(source="discord:7")],
            cleared=False,
            age_seconds=6400,
            restages=0,
            quorum_ended=True,
        )
        self.assertIsNone(move)

    def test_mcorder_ending_forwards_quorum_ended(self):
        rows = [_active_order(412, keyword=mcorder.KEYWORD, source=mcorder.SOURCE)]
        move = mcorder.ending(
            rows, {"cleared": 0, "age": 6400, "restages": 0, "quorum_ended": 1}
        )
        self.assertIsNotNone(move)
        self.assertEqual(move.finish, 412)
        self.assertTrue(move.quest)
        self.assertEqual(move.released_raid_job, jobs.raid_job(raidrun.MOLTEN_CORE))

    def test_standing_sql_reads_quorum_ended_from_idle_order_ends_event(self):
        sql = spirerun.STANDING_SQL
        self.assertIn("AS quorum_ended", sql)
        self.assertIn("e.phase = 'IDLE'", sql)
        self.assertIn(spirerun.ORDER_ENDED, sql)
        self.assertIn("e.created_at >= q.started_at", sql)
        # Ensure PyMySQL format substitution (%s) has no stray unescaped %.
        formatted = sql % (391,)
        self.assertIn("391", formatted)

        # Execute STANDING_SQL on real SQLite to prove quorum-ended IDLE vs wipe IDLE vs later FORM.
        def run_events(*events):
            db = sqlite3.connect(":memory:")
            try:
                db.row_factory = sqlite3.Row
                db.execute(
                    "CREATE TABLE overseer_dungeon_queue ("
                    "id INTEGER PRIMARY KEY, family TEXT, started_at INTEGER, created_at INTEGER)"
                )
                db.execute(
                    "CREATE TABLE overseer_dungeon_run_event ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, family TEXT, kind TEXT, "
                    "phase TEXT, detail TEXT, created_at INTEGER)"
                )
                db.execute(
                    "INSERT INTO overseer_dungeon_queue VALUES (391, 'Oak', 1000, 900)"
                )
                for phase, detail, ts in events:
                    db.execute(
                        "INSERT INTO overseer_dungeon_run_event "
                        "(family, kind, phase, detail, created_at) VALUES ('Oak', 'phase', ?, ?, ?)",
                        (phase, detail, ts),
                    )
                sqlite_sql = (
                    sql.replace("COLLATE utf8mb4_unicode_ci", "")
                    .replace("TIMESTAMPDIFF(SECOND, q.started_at, NOW())", "6400")
                    .replace("TIMESTAMPDIFF(SECOND, q.created_at, NOW())", "6500")
                    .replace("%s", "?")
                )
                return dict(db.execute(sqlite_sql, (391,)).fetchone())
            finally:
                db.close()

        quorum_row = run_events(
            ("FORM", "IDLE -> FORM", 1010),
            (
                "IDLE",
                "ASSEMBLE -> IDLE: the raid never reached a quorum at the door; the order ends",
                7400,
            ),
        )
        self.assertTrue(bool(quorum_row["quorum_ended"]))

        wipe_row = run_events(
            ("FORM", "IDLE -> FORM", 1010),
            ("IDLE", "CLEAR -> IDLE: raid wiped; waiting out sickness", 7400),
        )
        self.assertFalse(bool(wipe_row["quorum_ended"]))

        reformed_row = run_events(
            (
                "IDLE",
                "ASSEMBLE -> IDLE: the raid never reached a quorum at the door; the order ends",
                2000,
            ),
            ("FORM", "IDLE -> FORM", 2100),
        )
        self.assertFalse(bool(reformed_row["quorum_ended"]))

    def test_bridge_spire_family_passes_quorum_ended_and_releases_family(self):
        rows = [_active_order(391)]
        fam = {"names": ["Oak", "Ash", "Elm", "Fir", "Yew"]}
        cur = mock.MagicMock()
        cur.fetchone.return_value = {
            "age": 6400,
            "queued_age": 6500,
            "cleared": 0,
            "restages": 0,
            "quorum_ended": 1,
        }
        conn = mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.cursor.return_value.__enter__.return_value = cur

        with (
            mock.patch.object(bridge, "_connect", return_value=conn),
            mock.patch.object(
                bridge, "_apply_queue_move", return_value="done"
            ) as apply_move,
        ):
            moved = bridge._spire_family("Oak", fam, rows)

        self.assertTrue(moved)
        apply_move.assert_called_once()
        move = apply_move.call_args.args[0]
        self.assertEqual(move.finish, 391)
        self.assertTrue(move.quest)


if __name__ == "__main__":
    unittest.main()
