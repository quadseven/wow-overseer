"""The clip scan's history read covers only the dungeons its candidates are
in (#2251).

`scan_clips` reads history to decide a first clear. It used to call the whole
Chronicle read, `_fetch_achievements` over every family event: measured on the
dev realm on 2026-11-30, about 0.6 s of database time (20,000 events, 500
runs, every death since the oldest run) on each 60 s tick with a boss kill or
an ended run among its candidates. That read is also capped at the OLDEST
20,000 events, so on a realm with more it held no event of a recent run, and
a recent run could not read as cleared.

A first clear is decided per (dungeon map, family), so the history it needs
is the runs on the candidates' maps and the events on those maps. These tests
pin that the scan asks for exactly those maps, and that the read narrows its
run and event SQL to them while the Chronicle's own read stays whole.
"""

import datetime
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import map_server

NOW = datetime.datetime(2026, 11, 30, 3, 0, 0, tzinfo=datetime.timezone.utc)
FAMILY = ["Grug", "Ugga"]


class Cursor:
    """Answers a statement by the first table it reads; records them all."""

    def __init__(self, tables):
        self.tables, self.calls, self._rows = tables, [], []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        self._rows = next(
            (rows for name, rows in self.tables.items() if "FROM " + name in sql), []
        )

    def fetchall(self):
        return list(self._rows)


class Conn:
    def __init__(self, cur):
        self.cur = cur

    def cursor(self):
        return self.cur

    def close(self):
        pass


def _fetch(**kw):
    cur = Cursor({})
    with mock.patch.object(map_server, "_connect", return_value=Conn(cur)):
        map_server._fetch_achievements(FAMILY, **kw)
    return cur


def _reads(cur, table):
    return [(sql, params) for sql, params in cur.calls if "FROM " + table in sql]


class TheReadNarrowsToTheMaps(unittest.TestCase):
    def test_the_run_read_names_only_the_given_maps(self):
        ((sql, params),) = _reads(_fetch(maps=[230, 36]), "overseer_dungeon_run")
        self.assertIn("map_id IN (%s, %s)", sql)
        self.assertEqual(params, (*FAMILY, 36, 230))

    def test_the_event_read_names_only_the_given_maps(self):
        ((sql, params),) = _reads(_fetch(maps=[230]), "overseer_event")
        self.assertIn("map IN (%s)", sql)
        self.assertEqual(params, (*FAMILY, 230))

    def test_the_chronicle_read_is_still_whole(self):
        cur = _fetch()
        ((run_sql, _),) = _reads(cur, "overseer_dungeon_run")
        ((event_sql, event_params),) = _reads(cur, "overseer_event")
        self.assertNotIn("map_id IN", run_sql)
        self.assertNotIn("map IN", event_sql)
        self.assertEqual(event_params, tuple(FAMILY))

    def test_the_clip_history_passes_its_maps_through(self):
        seen = []

        def fetch(names, maps=None):
            seen.append((list(names), maps))
            return {
                "event_rows": [],
                "run_rows": [],
                "death_rows": [],
                "items": {},
                "icons": {},
                "book": None,
                "boss_drops": {},
                "roster": list(names),
                "now": NOW,
            }

        with mock.patch.object(map_server, "_fetch_achievements", fetch):
            history = map_server._read_clip_history(FAMILY, [409])
        self.assertEqual(seen, [(FAMILY, [409])])
        self.assertEqual(history, {"event_rows": [], "cleared_runs": []})


def _kill(boss, map_id, at):
    return {
        "id": boss,
        "character_name": "Grug",
        "kind": "boss_kill",
        "subject_id": boss,
        "subject_name": "Boss %d" % boss,
        "map": map_id,
        "first_seen": at,
    }


def _ended(rid, map_id, at):
    return {
        "id": rid,
        "leader_name": "Grug",
        "map_id": map_id,
        "state": "ended",
        "started_at": at - datetime.timedelta(minutes=40),
        "last_progress_at": at,
        "ended_at": at,
        "ended_reason": "",
    }


class Store:
    """The ledger connection: no keys, no ready rows, writes recorded."""

    def __init__(self):
        self.statements = []

    def connect(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        self.statements.append((sql, params))

    def executemany(self, sql, seq):
        self.statements.append((sql, list(seq)))

    def fetchall(self):
        return []

    def close(self):
        pass


class TheScanAsksForItsCandidatesMaps(unittest.TestCase):
    def scan(self, events=(), runs=()):
        asked = []

        def history(roster, maps):
            asked.append(sorted(maps))
            return {"event_rows": [], "cleared_runs": []}

        candidates = {
            "loot_rows": [],
            "event_rows": list(events),
            "run_rows": list(runs),
            "open_run_rows": [],
            "now": NOW,
        }
        store = Store()
        with (
            mock.patch.object(map_server, "_clip_last_scan", None),
            mock.patch.object(map_server, "_clip_now", lambda: NOW),
            mock.patch.object(map_server, "_connect", store.connect),
            mock.patch.object(
                map_server, "_read_clip_candidates", lambda roster, minutes: candidates
            ),
            mock.patch.object(map_server, "_read_clip_history", history),
            mock.patch.object(map_server, "_read_boss_kills", lambda r, s: []),
            mock.patch.object(
                map_server,
                "_clip_who",
                lambda: (["Grug"], ["Lantern Wardens"], {"one": ["Grug"]}),
            ),
            mock.patch.object(map_server, "_clip_path", lambda name: "wd" + name),
        ):
            map_server.scan_clips()
        return asked

    def test_an_ended_run_asks_for_its_own_map(self):
        at = NOW - datetime.timedelta(minutes=3)
        self.assertEqual(self.scan(runs=[_ended(1, 230, at)]), [[230]])

    def test_a_boss_kill_asks_for_the_map_it_fell_on(self):
        at = NOW - datetime.timedelta(minutes=3)
        self.assertEqual(self.scan(events=[_kill(9019, 230, at)]), [[230]])

    def test_runs_and_kills_on_two_maps_ask_for_both_once(self):
        at = NOW - datetime.timedelta(minutes=3)
        asked = self.scan(
            events=[_kill(9019, 230, at), _kill(9018, 230, at)],
            runs=[_ended(1, 36, at)],
        )
        self.assertEqual(asked, [[36, 230]])

    def test_a_level_sixty_alone_reads_no_history(self):
        up = {
            "id": 4,
            "character_name": "Grug",
            "kind": "level_up",
            "level": 60,
            "map": 0,
            "first_seen": NOW - datetime.timedelta(minutes=3),
        }
        self.assertEqual(self.scan(events=[up]), [])


if __name__ == "__main__":
    unittest.main()
