"""The map server's side of the clip ledger: the table, the scan, the timer.

The realm reads are patched out and `_connect` is a fake that records every
statement, so a test sees exactly what would reach overseer_clip. No database.
"""

import os
import logging
import pathlib
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import clipledger
    import map_server

NOW = datetime(2026, 11, 9, 12, 0, 0)


class FakeStore:
    """overseer_clip behind `_connect`. The two ledger reads are told apart by
    their SQL: the retention read asks for ready rows, the key read for keys."""

    rowcount = 1

    def __init__(self, ready=(), keys=(), fail_first_with=None, inflight=()):
        self.inflight = list(inflight)
        self.ready = list(ready)
        self.keys = [{"event_key": k} for k in keys]
        self.statements = []
        self.many = []
        self.fail_first_with = fail_first_with
        self._last = ""

    def connect(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        self.statements.append((sql, tuple(params)))
        self._last = sql

    def executemany(self, sql, seq):
        self.many.append((sql, [tuple(p) for p in seq]))

    def fetchall(self):
        if "state = 'ready'" in self._last:
            return list(self.ready)
        if "state IN ('pending', 'cutting')" in self._last:
            return list(self.inflight)
        return list(self.keys)

    def reads(self):
        return [s for s in self.statements if s[0].lstrip().startswith("SELECT")]

    def writes(self):
        return [
            s
            for s in self.statements
            if not s[0].lstrip().startswith(("SELECT", "CREATE"))
        ]


def loot_row():
    return {
        "id": 7,
        "character_name": "Alder",
        "kind": "item_loot",
        "subject_id": 1,
        "subject_name": "Test Blade",
        "subject_quality": 4,
        "item_guid": 9,
        "guild": "Lantern Wardens",
        "first_seen": NOW - timedelta(minutes=8),
    }


def kill(event_id, boss, at, who="Alder"):
    return {
        "id": event_id,
        "character_name": who,
        "kind": "boss_kill",
        "subject_id": boss,
        "subject_name": "Boss %d" % boss,
        "first_seen": at,
    }


# The columns _fetch_achievements selects from overseer_event. There is no id.
HISTORY_COLUMNS = (
    "character_name",
    "kind",
    "subject_id",
    "subject_name",
    "detail",
    "level",
    "map",
    "zone",
    "first_seen",
    "last_seen",
    "occurrences",
    "item_guid",
    "via",
    "source",
)


def history_row(event):
    """An event as the history read returns it: the real columns, no id."""
    return {c: event.get(c) for c in HISTORY_COLUMNS}


class Realm:
    """The realm reads, patched: narrow candidates and the history read."""

    def __init__(
        self,
        loot=(),
        events=(),
        runs=(),
        history_events=(),
        cleared=(),
        open_runs=(),
        boss_rows=None,
        final_clear_rows=None,
    ):
        # The narrow boss read. Unless a test sets it, it holds the boss kills
        # of the history rows, which is what an uncapped read would return.
        self.boss_rows = boss_rows
        self.history_source = list(history_events)
        self.boss_reads = []
        self.candidates = {
            "loot_rows": list(loot),
            "event_rows": list(events),
            "run_rows": list(runs),
            "open_run_rows": list(open_runs),
            "now": NOW,
        }
        self.history = {
            "event_rows": [history_row(e) for e in history_events],
            "cleared_runs": list(cleared),
        }
        self.history_reads = 0
        self.clear_rows = list(
            final_clear_rows if final_clear_rows is not None else cleared
        )
        self.clear_reads = []
        self.candidate_reads = 0
        self.minutes = []
        self.fail_next = False

    def read_candidates(self, roster, minutes=20):
        self.candidate_reads += 1
        self.minutes.append(minutes)
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("the realm read failed")
        return self.candidates

    def read_history(self, roster, maps=()):
        self.history_reads += 1
        return self.history

    def read_boss_kills(self, roster, subjects):
        self.boss_reads.append((list(roster), sorted(subjects)))
        if self.boss_rows is not None:
            return list(self.boss_rows)
        return [
            e
            for e in self.history_source
            if e["kind"] == "boss_kill"
            and e["character_name"] in roster
            and e["subject_id"] in subjects
        ]

    def read_clip_clears(self, roster, maps, families):
        self.clear_reads.append((list(roster), sorted(maps), dict(families)))
        return list(self.clear_rows)


def scan(store, realm, roster=("Alder",), path_of=lambda name: "wd" + name):
    with (
        mock.patch.object(map_server, "_connect", store.connect),
        mock.patch.object(map_server, "_read_clip_candidates", realm.read_candidates),
        mock.patch.object(map_server, "_read_clip_history", realm.read_history),
        mock.patch.object(map_server, "_read_boss_kills", realm.read_boss_kills),
        mock.patch.object(map_server, "_read_clip_clears", realm.read_clip_clears),
        mock.patch.object(
            map_server,
            "_clip_who",
            lambda: (list(roster), ["Lantern Wardens"], {"one": list(roster)}),
        ),
        mock.patch.object(map_server, "_clip_path", path_of),
    ):
        return map_server.scan_clips()


def key_read_minutes(store):
    reads = [s for s in store.reads() if "created_at >=" in s[0]]
    return reads[-1][1][0]


class TheScanGap(unittest.TestCase):
    """The late horizon follows the gap since the last completed scan."""

    def setUp(self):
        last = mock.patch.object(map_server, "_clip_last_scan", None)
        last.start()
        self.addCleanup(last.stop)
        self.clock = [datetime(2026, 11, 9, 12, 0, 0, tzinfo=timezone.utc)]
        clock = mock.patch.object(map_server, "_clip_now", lambda: self.clock[0])
        clock.start()
        self.addCleanup(clock.stop)

    def later(self, **delta):
        self.clock[0] += timedelta(**delta)

    def test_the_first_scan_after_a_start_reads_a_day_back_on_both_reads(self):
        store, realm = FakeStore(), Realm()
        scan(store, realm)
        self.assertEqual([1440], realm.minutes)
        self.assertEqual(1440, key_read_minutes(store))

    def test_a_scan_after_a_completed_scan_keeps_the_steady_spans(self):
        realm = Realm()
        scan(FakeStore(), realm)
        self.later(minutes=1)
        store = FakeStore()
        scan(store, realm)
        self.assertEqual([1440, 20], realm.minutes)
        self.assertEqual(30, key_read_minutes(store))

    def test_a_scan_after_a_long_gap_reads_back_to_the_last_scan_on_both_reads(self):
        realm = Realm()
        scan(FakeStore(), realm)
        self.later(minutes=90)
        store = FakeStore()
        scan(store, realm)
        self.assertEqual([1440, 90], realm.minutes)
        self.assertEqual(90, key_read_minutes(store))

    def test_a_scan_that_failed_does_not_move_the_last_scan(self):
        realm = Realm()
        scan(FakeStore(), realm)
        self.later(minutes=60)
        realm.fail_next = True
        with self.assertRaises(RuntimeError):
            scan(FakeStore(), realm)
        self.later(minutes=1)
        scan(FakeStore(), realm)
        self.assertEqual([1440, 60, 61], realm.minutes)

    def test_a_late_event_in_the_gap_is_written_once_and_a_second_scan_writes_nothing(
        self,
    ):
        late = dict(loot_row(), first_seen=NOW - timedelta(minutes=60))
        realm = Realm(loot=[late])
        first = FakeStore()
        scan(first, realm)
        (write,) = first.writes()
        self.assertEqual("loot:7", write[1][3])
        self.assertEqual("failed", write[1][7])
        self.later(minutes=1)
        second = FakeStore(keys=["loot:7"])
        scan(second, realm)
        self.assertEqual([], second.writes())


class TheTable(unittest.TestCase):
    def test_the_table_is_created_idempotently_with_a_unique_event_key(self):
        store = FakeStore()
        with mock.patch.object(map_server, "_connect", store.connect):
            map_server._ensure_clip_store()
        (create,) = [s for s in store.statements if s[0].startswith("CREATE")]
        sql = create[0]
        self.assertIn("CREATE TABLE IF NOT EXISTS overseer_clip", sql)
        self.assertIn("UNIQUE KEY", sql)
        for column in (
            "id",
            "kind",
            "`character`",
            "stream_path",
            "event_key",
            "event_at",
            "window_start",
            "window_end",
            "state",
            "file_name",
            "detail",
            "created_at",
            "updated_at",
        ):
            self.assertIn(column, sql)
        self.assertEqual(
            ("pending", "cutting", "ready", "no_view", "failed", "expired", "deleted"),
            clipledger.STATES,
        )

    def test_the_scan_creates_the_table_itself_before_anything_else(self):
        store = FakeStore()
        scan(store, Realm(loot=[loot_row()]))
        self.assertTrue(store.statements[0][0].startswith("CREATE TABLE IF NOT EXISTS"))


class TheScan(unittest.TestCase):
    def test_a_trigger_is_inserted_with_insert_ignore_so_the_key_stays_unique(self):
        store = FakeStore()
        result = scan(store, Realm(loot=[loot_row()]))
        (write,) = store.writes()
        self.assertTrue(
            write[0].lstrip().startswith("INSERT IGNORE INTO overseer_clip")
        )
        self.assertIn("loot:7", write[1])
        self.assertIn("pending", write[1])
        self.assertEqual(1, result["written"])

    def test_a_restart_with_the_row_already_stored_writes_nothing(self):
        store = FakeStore(keys=["loot:7"])
        result = scan(store, Realm(loot=[loot_row()]))
        self.assertEqual([], store.writes())
        self.assertEqual(0, result["written"])

    def test_the_key_read_is_bounded_to_recent_rows_and_has_no_in_list(self):
        store = FakeStore()
        scan(store, Realm(loot=[loot_row()]))
        keyreads = [s for s in store.reads() if "created_at >=" in s[0]]
        (read,) = keyreads
        self.assertIn("created_at >= NOW() - INTERVAL %s MINUTE", read[0])
        self.assertNotIn(" IN ", read[0])
        self.assertEqual(1, len(read[1]))

    def test_a_quiet_minute_costs_three_small_ledger_reads_and_no_writes(self):
        store = FakeStore()
        result = scan(store, Realm())
        self.assertEqual(3, len(store.reads()))
        self.assertTrue(any("state = 'ready'" in s[0] for s in store.reads()))
        self.assertTrue(
            any("state IN ('pending', 'cutting')" in s[0] for s in store.reads())
        )
        self.assertEqual([], store.writes())
        self.assertEqual(
            {"written": 0, "expired": 0, "timed_out": {"no_view": 0, "failed": 0}},
            result,
        )

    def test_the_scan_times_out_stale_rows_with_conditional_updates(self):
        store = FakeStore(
            inflight=[
                {
                    "id": 5,
                    "state": "pending",
                    "window_end": NOW - timedelta(minutes=20),
                    "updated_at": NOW,
                },
                {
                    "id": 6,
                    "state": "cutting",
                    "window_end": NOW,
                    "updated_at": NOW - timedelta(hours=2),
                },
            ]
        )
        result = scan(store, Realm())
        self.assertEqual({"no_view": 0, "failed": 2}, result["timed_out"])
        writes = store.writes()
        self.assertEqual(2, len(writes))
        for sql, _params in writes:
            self.assertIn("AND state = %s", sql)
        self.assertEqual(
            ("failed", clipledger.PENDING_FAILED_DETAIL, 5, "pending"), writes[0][1]
        )

    def test_retention_updates_state_one_id_at_a_time_and_never_deletes(self):
        old = NOW - timedelta(days=45)
        ready = [
            {"id": 3, "event_key": "loot:1", "state": "ready", "created_at": old},
            {"id": 4, "event_key": "loot:2", "state": "ready", "created_at": old},
        ]
        store = FakeStore(ready=ready)
        result = scan(store, Realm())
        (sql, params) = store.many[0]
        self.assertEqual(
            "UPDATE overseer_clip SET state = 'expired', detail = "
            "CONCAT_WS('; ', NULLIF(detail, ''), NULLIF(%s, ''))"
            " WHERE id = %s AND state = 'ready'",
            sql,
        )
        why = "expired: age cap (30 days)"
        self.assertEqual([(why, 3), (why, 4)], params)
        self.assertEqual(2, result["expired"])
        self.assertFalse(any("DELETE" in s[0].upper() for s in store.statements))

    def test_a_burst_over_the_count_cap_keeps_the_newest_and_touches_no_file(self):
        ready = [
            {
                "id": i,
                "event_key": "loot:%d" % i,
                "state": "ready",
                "created_at": NOW - timedelta(minutes=i),
            }
            for i in range(1, 7)
        ]
        store = FakeStore(ready=ready)
        with mock.patch.dict(os.environ, {"CLIP_MAX_COUNT": "4"}):
            result = scan(store, Realm())
        (sql, params) = store.many[0]
        why = "expired: count cap (4)"
        self.assertEqual([(why, 5), (why, 6)], params)
        self.assertEqual(2, result["expired"])
        self.assertNotIn("file_name", sql)
        self.assertFalse(any("DELETE" in s[0].upper() for s in store.statements))


class TheCandidateRead(unittest.TestCase):
    """Candidates come from one narrow read; history is read only for a
    firstness decision, and only when a candidate exists."""

    def test_with_no_recent_candidate_there_is_no_history_read(self):
        realm = Realm(history_events=[kill(1, 5, NOW - timedelta(days=2))])
        store = FakeStore()
        scan(store, realm)
        self.assertEqual(0, realm.history_reads)

    def test_a_recent_first_kill_reads_history_and_writes_the_row(self):
        recent = kill(9, 5, NOW - timedelta(minutes=3))
        realm = Realm(events=[recent], history_events=[recent])
        store = FakeStore()
        result = scan(store, realm)
        self.assertEqual(1, realm.history_reads)
        self.assertEqual(1, result["written"])
        (write,) = store.writes()
        self.assertIn("boss_kill:5:one", write[1])

    def test_a_candidate_missing_from_a_truncated_history_is_still_judged(self):
        recent = kill(9, 5, NOW - timedelta(minutes=3))
        realm = Realm(events=[recent], history_events=[])
        result = scan(FakeStore(), realm)
        self.assertEqual(1, result["written"])

    def test_a_recent_kill_of_a_boss_with_an_older_kill_writes_nothing(self):
        old = kill(1, 5, NOW - timedelta(days=2))
        recent = kill(9, 5, NOW - timedelta(minutes=3))
        realm = Realm(events=[recent], history_events=[old, recent])
        store = FakeStore()
        result = scan(store, realm)
        self.assertEqual(1, realm.history_reads)
        self.assertEqual(0, result["written"])
        self.assertEqual([], store.writes())

    def test_history_rows_without_an_id_merge_with_candidates_on_the_natural_key(self):
        recent = kill(9, 5, NOW - timedelta(minutes=3))
        realm = Realm(events=[recent], history_events=[recent])
        self.assertNotIn("id", realm.history["event_rows"][0])
        result = scan(FakeStore(), realm)
        self.assertEqual(1, result["written"])

    def test_an_empty_roster_reads_nothing_and_writes_nothing(self):
        realm = Realm(events=[kill(9, 5, NOW - timedelta(minutes=3))])
        store = FakeStore()
        result = scan(store, realm, roster=())
        self.assertEqual(0, realm.candidate_reads)
        self.assertEqual(0, realm.history_reads)
        self.assertEqual({"written": 0, "expired": 0}, result)
        self.assertEqual([], store.reads())

    def test_a_level_sixty_needs_no_history_read(self):
        up = {
            "id": 4,
            "character_name": "Alder",
            "kind": "level_up",
            "level": 60,
            "first_seen": NOW - timedelta(minutes=3),
        }
        realm = Realm(events=[up])
        result = scan(FakeStore(), realm)
        self.assertEqual(0, realm.history_reads)
        self.assertEqual(1, result["written"])

    def test_a_recently_ended_run_triggers_the_history_read_for_clears(self):
        at = NOW - timedelta(minutes=3)
        cleared = {"map_id": 36, "dungeon": "Test Mines", "leader": "Alder", "at": at}
        ended = {
            "id": 1,
            "leader_name": "Alder",
            "map_id": 36,
            "started_at": at - timedelta(minutes=30),
            "ended_at": at,
        }
        realm = Realm(runs=[ended], cleared=[cleared])
        store = FakeStore()
        scan(store, realm)
        self.assertEqual(1, realm.history_reads)
        (write,) = store.writes()
        self.assertIn("clear:36:one", write[1])


TWO_FAMILIES = {"oaks": ["Alder", "Birch"], "pines": ["Cedar", "Dogwood"]}


def scan_families(store, realm, families=None):
    families = families or TWO_FAMILIES
    roster = [n for names in families.values() for n in names]
    with (
        mock.patch.object(map_server, "_connect", store.connect),
        mock.patch.object(map_server, "_read_clip_candidates", realm.read_candidates),
        mock.patch.object(map_server, "_read_clip_history", realm.read_history),
        mock.patch.object(map_server, "_read_boss_kills", realm.read_boss_kills),
        mock.patch.object(map_server, "_read_clip_clears", realm.read_clip_clears),
        mock.patch.object(
            map_server,
            "_clip_who",
            lambda: (roster, ["Lantern Wardens"], families),
        ),
        mock.patch.object(map_server, "_clip_path", lambda name: "wd" + name),
    ):
        return map_server.scan_clips()


class TheBossFirst(unittest.TestCase):
    """A boss first is decided by the narrow boss read, per family."""

    def test_an_earlier_kill_past_the_history_cap_still_blocks_a_later_member(self):
        old = kill(1, 5, NOW - timedelta(days=30), who="Birch")
        recent = kill(9, 5, NOW - timedelta(minutes=3), who="Alder")
        # The capped history lost the old kill; the narrow read holds it.
        realm = Realm(events=[recent], history_events=[recent], boss_rows=[old, recent])
        store = FakeStore()
        result = scan_families(store, realm)
        self.assertEqual(0, result["written"])
        self.assertEqual([], store.writes())

    def test_two_families_each_write_their_own_row_for_one_boss(self):
        first = kill(1, 5, NOW - timedelta(minutes=9), who="Alder")
        second = kill(2, 5, NOW - timedelta(minutes=3), who="Cedar")
        realm = Realm(events=[first, second], history_events=[first, second])
        store = FakeStore()
        result = scan_families(store, realm)
        self.assertEqual(2, result["written"])
        keys = sorted(w[1][3] for w in store.writes())
        self.assertEqual(["boss_kill:5:oaks", "boss_kill:5:pines"], keys)

    def test_the_boss_read_asks_for_the_roster_and_the_candidate_subjects(self):
        recent = kill(9, 6, NOW - timedelta(minutes=3), who="Alder")
        realm = Realm(events=[recent], history_events=[recent])
        scan_families(FakeStore(), realm)
        self.assertEqual(
            [(["Alder", "Birch", "Cedar", "Dogwood"], [6])], realm.boss_reads
        )

    def test_a_boss_read_at_its_cap_writes_no_boss_first_and_logs_an_error(self):
        recent = kill(9, 5, NOW - timedelta(minutes=3), who="Alder")
        up = {
            "id": 4,
            "character_name": "Birch",
            "kind": "level_up",
            "subject_id": None,
            "level": 60,
            "first_seen": NOW - timedelta(minutes=3),
        }
        realm = Realm(events=[recent, up], history_events=[recent])
        store = FakeStore()
        with (
            mock.patch.object(map_server, "_CLIP_BOSS_CAP", 1),
            self.assertLogs("wow-map", level=logging.ERROR) as logs,
        ):
            result = scan_families(store, realm)
        self.assertEqual(1, result["written"])
        (write,) = store.writes()
        self.assertIn("level_60:Birch", write[1])
        self.assertEqual(1, len(logs.records))
        self.assertIn("clip boss kills", logs.output[0])

    def test_a_row_under_the_old_key_is_not_touched_and_does_not_block(self):
        recent = kill(9, 5, NOW - timedelta(minutes=3), who="Alder")
        realm = Realm(events=[recent], history_events=[recent])
        store = FakeStore(keys=["boss_kill:5"])
        result = scan_families(store, realm)
        self.assertEqual(1, result["written"])
        (write,) = store.writes()
        self.assertTrue(write[0].lstrip().startswith("INSERT IGNORE"))
        self.assertIn("boss_kill:5:oaks", write[1])
        self.assertEqual([], [s for s in store.statements if "boss_kill:5'" in s[0]])


class TheViewRule(unittest.TestCase):
    def test_a_run_still_open_gives_the_scan_its_leader_view(self):
        open_run = {
            "id": 1,
            "leader_name": "Alder",
            "map_id": 33,
            "state": "active",
            "started_at": NOW - timedelta(minutes=40),
            "ended_at": None,
        }
        row = dict(loot_row(), character_name="Birch", map=33)
        store = FakeStore()
        realm = Realm(loot=[row], open_runs=[open_run])
        scan(
            store,
            realm,
            roster=("Alder", "Birch"),
            path_of=lambda name: "wdalder" if name == "Alder" else "",
        )
        self.assertEqual(0, realm.history_reads)
        (write,) = store.writes()
        self.assertIn("view: Alder (leader)", write[1][-1])

    def test_the_clip_reads_carry_the_event_map_and_the_open_run_read_exists(self):
        self.assertIn("e.map", map_server._CLIP_LOOT_SQL)
        self.assertIn(" map,", map_server._CLIP_EVENT_SQL)
        self.assertIn("ended_at IS NULL", map_server._CLIP_OPEN_RUN_SQL)
        self.assertIn("{holes}", map_server._CLIP_OPEN_RUN_SQL)


class TheSuppressionLog(unittest.TestCase):
    def test_a_trigger_with_no_view_logs_one_line_naming_the_tiers_tried(self):
        store = FakeStore()
        with self.assertLogs("wow-map", level=logging.INFO) as logs:
            result = scan(store, Realm(loot=[loot_row()]), path_of=lambda name: "")
        self.assertEqual(1, result["written"])
        lines = [m for m in logs.output if "clip suppressed" in m]
        self.assertEqual(1, len(lines))
        self.assertIn("subject Alder: not streamed", lines[0])
        self.assertIn("loot:7", lines[0])

    def test_a_trigger_with_a_view_logs_no_suppression(self):
        with self.assertNoLogs("wow-map", level=logging.INFO):
            scan(FakeStore(), Realm(loot=[loot_row()]))


class TheLiveViewRule(unittest.TestCase):
    """The scan passes over a streamed view the cutter's clocks call down."""

    OPEN_RUN = {
        "id": 1,
        "leader_name": "Alder",
        "map_id": 33,
        "state": "active",
        "started_at": NOW - timedelta(minutes=40),
        "ended_at": None,
    }

    def scan_with(self, seen, segment):
        row = dict(loot_row(), character_name="Birch", map=33)
        store = FakeStore()
        realm = Realm(loot=[row], open_runs=[self.OPEN_RUN])
        with (
            mock.patch.object(map_server, "_VIEW_SEEN", seen),
            mock.patch.object(map_server, "_VIEW_SEGMENT", segment),
        ):
            scan(store, realm, roster=("Alder", "Birch"))
        (write,) = store.writes()
        return write[1]

    def test_a_stale_subject_view_gives_way_to_the_live_leader_view(self):
        now = map_server.time.time()
        # Both recorders were polled a moment ago; the subject's newest
        # segment is minutes old (a stale, flat picture), the leader's fresh.
        params = self.scan_with(
            {"wdBirch": now, "wdAlder": now},
            {"wdBirch": now - 600, "wdAlder": now - 4},
        )
        self.assertIn("wdAlder", params)
        self.assertNotIn("wdBirch", params)
        self.assertIn("pending", params)
        self.assertIn("view: Alder (leader)", params[-1])

    def test_a_live_subject_view_is_kept(self):
        now = map_server.time.time()
        params = self.scan_with(
            {"wdBirch": now, "wdAlder": now},
            {"wdBirch": now - 4, "wdAlder": now - 4},
        )
        self.assertIn("wdBirch", params)
        self.assertNotIn("view:", params[-1])

    def test_with_empty_clocks_the_subject_view_is_still_asked(self):
        params = self.scan_with({}, {})
        self.assertIn("wdBirch", params)
        self.assertIn("pending", params)

    def test_the_loot_story_read_carries_the_detail_that_names_the_view(self):
        self.assertIn(" detail ", map_server._LOOT_CLIPS_SQL)


class TheSql(unittest.TestCase):
    def test_the_loot_interval_is_a_bound_parameter_not_formatted_in(self):
        self.assertIn("INTERVAL %s MINUTE", map_server._CLIP_LOOT_SQL)
        self.assertNotIn("INTERVAL 20", map_server._CLIP_LOOT_SQL)

    def test_the_candidate_event_read_is_bounded_and_narrow(self):
        sql = map_server._CLIP_EVENT_SQL
        self.assertIn("INTERVAL %s MINUTE", sql)
        self.assertIn("boss_kill", sql)
        self.assertIn("level_up", sql)
        self.assertIn("{holes}", sql)


class TheRunCardRead(unittest.TestCase):
    def test_the_run_clips_read_carries_what_the_card_matches_on(self):
        sql = map_server._RUN_CLIPS_SQL
        for column in ("event_key", "kind", "`character`", "stream_path", "detail"):
            self.assertIn(column, sql)
        for kind in ("'clear'", "'boss_kill'", "'loot'"):
            self.assertIn(kind, sql)
        self.assertIn("'failed'", sql)
        self.assertIn("INTERVAL %s HOUR", sql)

    def test_the_run_clips_read_keeps_the_newest_rows_under_its_cap(self):
        # A cap that sorts oldest first would drop the latest runs' clips.
        self.assertIn("ORDER BY event_at DESC LIMIT", map_server._RUN_CLIPS_SQL)


class TheTimer(unittest.TestCase):
    def test_the_scanner_thread_runs_the_scan_on_its_timer(self):
        ran = threading.Event()
        stop = threading.Event()
        thread = map_server.start_clip_scanner(every=0.01, scan=ran.set, stop=stop)
        self.assertTrue(ran.wait(2))
        stop.set()
        thread.join(2)

    def test_a_failed_scan_is_logged_as_the_clip_scan_not_the_stream_sweep(self):
        stop = threading.Event()

        def boom():
            stop.set()
            raise RuntimeError("x")

        with self.assertLogs("wow-map", level=logging.ERROR) as logs:
            map_server._sweep_until(stop, 0, boom, "clip scan failed")
        text = " ".join(logs.output)
        self.assertIn("clip scan failed", text)
        self.assertNotIn("stream sweep failed", text)


class TheClipClearFirstness(unittest.TestCase):
    def run_with_clear_rows(self, rows, *, families=None, ended_reason="cleared"):
        families = families or {"one": ["Alder"]}
        run_rows = [
            {
                "id": i + 1,
                "leader_name": row["leader"],
                "map_id": row["map_id"],
                "started_at": row["at"] - timedelta(minutes=20),
                "ended_at": row["at"],
                "ended_reason": ended_reason,
            }
            for i, row in enumerate(rows[-2:])
        ]
        events = [
            dict(kill(i + 1, 639, row["at"], who=row["leader"]), map=row["map_id"])
            for i, row in enumerate(rows[-2:])
        ]
        realm = Realm(events=events, runs=run_rows, final_clear_rows=rows)
        store = FakeStore()
        result = (
            scan_families(store, realm, families)
            if len(families) > 1
            else scan(store, realm, roster=tuple(next(iter(families.values()))))
        )
        keys = [write[1][3] for write in store.writes()]
        return result, keys, realm

    def test_first_final_boss_kill_is_written_when_the_event_history_has_capped_out(
        self,
    ):
        at = NOW - timedelta(minutes=3)
        result, keys, realm = self.run_with_clear_rows(
            [{"map_id": 36, "leader": "Alder", "at": at}]
        )
        self.assertIn("clear:36:one", keys)
        self.assertEqual(1, len(realm.clear_reads))

    def test_an_older_final_boss_kill_outside_event_history_blocks_a_repeat(self):
        old = NOW - timedelta(days=30)
        recent = NOW - timedelta(minutes=3)
        result, keys, _ = self.run_with_clear_rows(
            [
                {"map_id": 36, "leader": "Alder", "at": old},
                {"map_id": 36, "leader": "Alder", "at": recent},
            ]
        )
        self.assertNotIn("clear:36:one", keys)

    def test_two_families_get_separate_first_clear_rows_for_one_map(self):
        rows = [
            {"map_id": 36, "leader": "Alder", "at": NOW - timedelta(minutes=9)},
            {"map_id": 36, "leader": "Cedar", "at": NOW - timedelta(minutes=3)},
        ]
        _result, keys, _realm = self.run_with_clear_rows(rows, families=TWO_FAMILIES)
        self.assertEqual(
            ["clear:36:oaks", "clear:36:pines"],
            sorted(key for key in keys if key.startswith("clear:")),
        )

    def test_a_complete_run_without_a_credited_final_boss_kill_is_not_a_clear(self):
        at = NOW - timedelta(minutes=3)
        old_card = {"map_id": 36, "dungeon": "Test Mines", "leader": "Alder", "at": at}
        realm = Realm(
            runs=[
                {
                    "id": 1,
                    "leader_name": "Alder",
                    "map_id": 36,
                    "started_at": at - timedelta(minutes=20),
                    "ended_at": at,
                }
            ],
            cleared=[old_card],
            final_clear_rows=[],
        )
        store = FakeStore()
        scan(store, realm)
        self.assertNotIn("clear:36:one", [write[1][3] for write in store.writes()])

    def test_matching_boss_loot_without_a_credited_final_kill_is_not_a_clear(self):
        at = NOW - timedelta(minutes=3)
        old_card = {"map_id": 36, "dungeon": "Test Mines", "leader": "Alder", "at": at}
        loot = dict(loot_row(), map=36, first_seen=at)
        realm = Realm(
            loot=[loot],
            runs=[
                {
                    "id": 1,
                    "leader_name": "Alder",
                    "map_id": 36,
                    "started_at": at - timedelta(minutes=20),
                    "ended_at": at,
                }
            ],
            cleared=[old_card],
            final_clear_rows=[],
        )
        store = FakeStore()
        scan(store, realm)
        keys = [write[1][3] for write in store.writes()]
        self.assertEqual([loot], realm.candidates["loot_rows"])
        self.assertNotIn("clear:36:one", keys)

    def test_a_credited_kill_counts_even_when_its_run_outcome_is_not_cleared(self):
        at = NOW - timedelta(minutes=3)
        _result, keys, _realm = self.run_with_clear_rows(
            [{"map_id": 36, "leader": "Alder", "at": at}],
            ended_reason="timed_out",
        )
        self.assertIn("clear:36:one", keys)

    def test_more_than_500_newer_runs_still_find_the_earliest_clear(self):
        rows = [
            {"map_id": 36, "leader": "Alder", "at": NOW - timedelta(days=60)},
            *[
                {
                    "map_id": 36,
                    "leader": "Alder",
                    "at": NOW - timedelta(days=30) + timedelta(minutes=i),
                }
                for i in range(501)
            ],
            {"map_id": 36, "leader": "Alder", "at": NOW - timedelta(minutes=3)},
        ]
        _result, keys, _realm = self.run_with_clear_rows(rows)
        self.assertNotIn("clear:36:one", keys)

    def test_the_deciding_read_matches_kill_time_leader_and_map_and_is_oldest_first(
        self,
    ):
        sql = map_server._CLIP_CLEAR_SQL
        self.assertIn("r.map_id = e.map", sql)
        self.assertIn("e.first_seen >= r.started_at", sql)
        self.assertIn("e.first_seen <= r.ended_at", sql)
        self.assertIn("r.leader_name COLLATE utf8mb4_unicode_ci IN ({leaders})", sql)
        self.assertIn("ORDER BY e.first_seen ASC LIMIT %s", sql)

    def test_shared_map_clear_requires_the_actual_wings_final_boss(self):
        # World encounter rows 445 and 447 are the graveyard and library
        # finishes respectively. Only the library kill in its own run counts.
        at = NOW - timedelta(minutes=3)
        kills = [
            {
                "map_id": 189,
                "character_name": "Alder",
                "leader": "Alder",
                "subject_id": 6487,
                "run_id": 1,
                "at": at,
            },
            {
                "map_id": 189,
                "character_name": "Alder",
                "leader": "Alder",
                "subject_id": 4543,
                "run_id": 2,
                "at": at + timedelta(seconds=10),
            },
            {
                "map_id": 189,
                "character_name": "Alder",
                "leader": "Alder",
                "subject_id": 6487,
                "run_id": 3,
                "at": at + timedelta(seconds=20),
            },
        ]
        portals = [
            {"id": 1, "portal_keyword": "scarlet-library"},
            {"id": 2, "portal_keyword": "scarlet-library"},
            {"id": 3, "portal_keyword": ""},
        ]

        class Reader:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def rows(self, sql, params, **kwargs):
                if "JOIN overseer_dungeon_run r" in sql:
                    return kills
                if "portal_keyword" in sql:
                    return portals
                return []

        with mock.patch.object(map_server.realmread, "Session", return_value=Reader()):
            result = map_server._read_clip_clears(["Alder"], {189}, {"one": ["Alder"]})
        self.assertEqual(
            result, [{"map_id": 189, "leader": "Alder", "at": at, "dungeon": ""}]
        )

    def test_shared_map_portal_read_falls_back_to_the_run_timeline(self):
        # Older run rows lack portal_keyword; the timeline is the same run's
        # door source (campaignplan.RUNS_SQL_TIMELINE).
        rd = map_server.realmread.Memory(
            {
                map_server._CLIP_CLEAR_PORTALS_SQL: map_server.realmread.MISSING_COLUMN,
                map_server._CLIP_CLEAR_PORTALS_TIMELINE_SQL: [
                    {"id": 7, "portal_keyword": "dire-maul-east-west"}
                ],
            }
        )
        rows = [{"run_id": 7, "map_id": 429}, {"run_id": 8, "map_id": 36}]
        self.assertEqual(
            map_server._clip_clear_portals(rd, rows), {7: "dire-maul-east-west"}
        )
        self.assertEqual([params for _sql, params in rd.asked], [(7,), (7,)])

    def test_a_clear_read_at_its_cap_fails_closed_and_logs_the_read(self):
        rows = [
            {
                "map_id": 36,
                "character_name": "Alder",
                "leader": "Alder",
                "subject_id": 639,
                "at": NOW - timedelta(days=i),
            }
            for i in range(2)
        ]

        class Reader:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def rows(self, sql, params, **kwargs):
                if "FROM acore_world.instance_encounters" in sql:
                    return [{"entry": 167, "creditEntry": 639, "name": "Edwin"}]
                return rows

        with (
            mock.patch.object(map_server.realmread, "Session", return_value=Reader()),
            mock.patch.object(
                map_server.v2_run, "_boss_creatures", return_value=[(639, "Edwin")]
            ),
            mock.patch.object(map_server, "_CLIP_CLEAR_CAP", 2),
            self.assertLogs("wow-map", level=logging.ERROR) as logs,
        ):
            result = map_server._read_clip_clears(["Alder"], {36}, {"one": ["Alder"]})
        self.assertIsNone(result)
        self.assertIn("clip final-boss clears read hit its cap", logs.output[0])


if __name__ == "__main__":
    unittest.main()
