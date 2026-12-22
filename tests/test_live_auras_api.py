"""The live aura endpoint is a separate, bounded read through probe commands."""

import pathlib
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from _stub_modules import PYMYSQL, stub_modules

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

# map_server's pure payload helpers need no database driver: the stand-in
# serves for the import and leaves sys.modules again (#1648).
with stub_modules(pymysql=PYMYSQL):
    import map_server


class FakeCursor:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.lastrowid = 0
        self.current = []
        self.inserted = []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, sql, params=None):
        if sql.lstrip().upper().startswith("INSERT"):
            self.lastrowid += 1
            self.inserted.append((sql, params))
            self.current = []
        else:
            self.current = list(self.rows)

    def fetchall(self):
        return self.current


class FakeConnection:
    def __init__(self, rows=()):
        self.fake_cursor = FakeCursor(rows)
        self.closed = False

    def cursor(self):
        return self.fake_cursor

    def close(self):
        self.closed = True


class AuraResponseContract(unittest.TestCase):
    def test_core_family_buffs_have_readable_names(self):
        auras = map_server._normalize_auras(
            [
                {
                    "spell": spell,
                    "stacks": 1,
                    "remaining_ms": 60000,
                    "positive": True,
                    "caster": "Ugga",
                }
                for spell in (976, 1126, 1245, 1461, 14752)
            ]
        )
        self.assertEqual(
            [aura["name"] for aura in auras],
            [
                "Shadow Protection",
                "Mark of the Wild",
                "Power Word: Fortitude",
                "Arcane Intellect",
                "Divine Spirit",
            ],
        )

    def test_shape_and_unknown_spell_id_are_preserved(self):
        payload = map_server._build_auras_payload(
            {"Grug's Family": ["Ugga"]},
            {
                ("Grug's Family", "Ugga"): {
                    "status": "online",
                    "auras": map_server._normalize_auras(
                        [
                            {
                                "spell": 987654321,
                                "stacks": 2,
                                "remaining_ms": 45000,
                                "positive": True,
                                "caster": "Ugga",
                            }
                        ]
                    ),
                }
            },
            sampled_at=123,
        )
        self.assertEqual(set(payload), {"sampled_at", "members"})
        self.assertEqual(payload["sampled_at"], 123)
        member = payload["members"][0]
        self.assertEqual(member["family"], "Grug's Family")
        self.assertEqual(member["name"], "Ugga")
        self.assertEqual(member["status"], "online")
        self.assertEqual(
            member["auras"],
            [
                {
                    "spell": 987654321,
                    "stacks": 2,
                    "remaining_ms": 45000,
                    "positive": True,
                    "caster": "Ugga",
                }
            ],
        )

    def test_permanent_duration_sentinel_is_preserved(self):
        aura = map_server._normalize_auras(
            [
                {
                    "spell": 987654321,
                    "stacks": 1,
                    "remaining_ms": -1,
                    "positive": False,
                    "caster": "",
                }
            ]
        )[0]
        self.assertEqual(aura["remaining_ms"], -1)

    def test_offline_and_error_members_are_explicit(self):
        roster = {"Horde": ["Zug", "Oz"]}
        payload = map_server._build_auras_payload(
            roster,
            {
                ("Horde", "Zug"): {
                    "status": "offline",
                    "error": "target not online",
                    "auras": [],
                },
                ("Horde", "Oz"): {
                    "status": "error",
                    "error": "bad probe JSON",
                    "auras": [],
                },
            },
            sampled_at=456,
        )
        self.assertEqual(
            [m["status"] for m in payload["members"]], ["offline", "error"]
        )
        self.assertEqual([m["auras"] for m in payload["members"]], [[], []])
        self.assertEqual(payload["members"][0]["error"], "target not online")

    def test_probe_command_failures_become_offline_or_error_states(self):
        conn = FakeConnection(
            [
                {
                    "id": 1,
                    "status": "error",
                    "detail": "target not online",
                    "result": None,
                },
                {
                    "id": 2,
                    "status": "error",
                    "detail": "queue rejected",
                    "result": None,
                },
            ]
        )
        with patch.object(map_server, "_connect", return_value=conn):
            responses = map_server._sample_auras({"Horde": ["Zug", "Oz"]})
        self.assertEqual(responses[("Horde", "Zug")]["status"], "offline")
        self.assertEqual(responses[("Horde", "Oz")]["status"], "error")
        self.assertTrue(all("auras" in r for r in responses.values()))
        self.assertTrue(conn.closed)

    def test_worldserver_wait_is_bounded_and_reports_timeout(self):
        conn = FakeConnection()
        with patch.object(map_server, "_connect", return_value=conn):
            responses = map_server._sample_auras({"Alliance": ["Grug"]}, timeout=0)
        self.assertEqual(responses[("Alliance", "Grug")]["status"], "error")
        self.assertIn("timed out", responses[("Alliance", "Grug")]["error"])
        self.assertEqual(len(conn.fake_cursor.inserted), 1)

    def _route_handler(self):
        """A bare handler whose sends are captured: the route cache sits in _shared_get."""
        handler = map_server.Handler.__new__(map_server.Handler)
        handler.sent = []
        handler._send = lambda *args, **kwargs: handler.sent.append(args)
        return handler

    def test_short_window_reuses_aura_sample(self):
        map_server.SHARED_READS.clear()
        self.addCleanup(map_server.SHARED_READS.clear)
        rosters = {"Alliance": ["Grug"]}
        handler = self._route_handler()
        with (
            patch.object(map_server, "FAMILIES") as families,
            patch.object(map_server, "_sample_auras", return_value={}) as sample,
        ):
            families.families.return_value = rosters
            handler._shared_get(map_server.Handler._auras, "/api/auras", {})
            handler._shared_get(map_server.Handler._auras, "/api/auras", {})
        sample.assert_called_once_with(rosters)
        self.assertEqual(handler.sent[0], handler.sent[1])
        self.assertEqual(handler.sent[0][0], 200)

    def test_concurrent_cold_requests_share_one_sample(self):
        map_server.SHARED_READS.clear()
        self.addCleanup(map_server.SHARED_READS.clear)
        rosters = {"Alliance": ["Grug"]}
        handler = self._route_handler()
        entered_sample = threading.Event()
        release_sample = threading.Event()

        def sample(_roster):
            entered_sample.set()
            self.assertTrue(release_sample.wait(timeout=2))
            return {}

        with (
            patch.object(map_server, "FAMILIES") as families,
            patch.object(map_server, "_sample_auras", side_effect=sample) as mocked,
        ):
            families.families.return_value = rosters
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(
                    handler._shared_get, map_server.Handler._auras, "/api/auras", {}
                )
                self.assertTrue(entered_sample.wait(timeout=2))
                second = pool.submit(
                    handler._shared_get, map_server.Handler._auras, "/api/auras", {}
                )
                time.sleep(0.02)
                release_sample.set()
                first.result(timeout=2)
                second.result(timeout=2)
            mocked.assert_called_once_with(rosters)

    def test_endpoint_rejects_character_selectors(self):
        handler = map_server.Handler.__new__(map_server.Handler)
        sent = []
        handler._send = lambda *args, **kwargs: sent.append(args)
        with patch.object(map_server, "FAMILIES") as rosters:
            handler._auras({"name": ["arbitrary character"]})
        self.assertEqual(sent[0][0], 400)
        rosters.families.assert_not_called()


if __name__ == "__main__":
    unittest.main()
