"""The read-only port never runs a GET that writes.

GET /api/auras and GET /api/meter insert probe rows on the command queue, and
GET /api/watch expires stream rows. Each is marked writes_probe in ROUTE_META.
On the read-only port such a path serves an answer the cache already holds, or
answers 503 when it holds none, and never reaches the route, the database or
an INSERT or UPDATE.
"""

from __future__ import annotations

import pathlib
import sys
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules
import sandbox_caps

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import map_server

from test_readonly_port import _request, _serve  # noqa: E402

WRITES_PROBE = {"/api/auras", "/api/meter", "/api/watch"}


class TheWriteProbesAreMarked(unittest.TestCase):
    def test_exactly_the_write_producing_gets_are_marked(self):
        marked = {p for p, meta in map_server.ROUTE_META.items() if meta.writes_probe}
        self.assertEqual(marked, WRITES_PROBE)

    def test_the_marked_paths_are_read_routes(self):
        for path in WRITES_PROBE:
            with self.subTest(path=path):
                self.assertIn(path, map_server.Handler.GET_ROUTES)


@unittest.skipUnless(sandbox_caps.LOCALHOST, sandbox_caps.NO_LOCALHOST)
class TheReadOnlyPortRefusesWritingGets(unittest.TestCase):
    def setUp(self):
        self.ro_port = _serve(self, map_server.ReadOnlyHandler)

    def test_an_uncached_probe_is_503_and_writes_nothing(self):
        with (
            mock.patch.object(map_server, "_connect") as connect,
            mock.patch.object(map_server, "_insert_command") as insert_command,
            mock.patch.object(map_server, "_build_auras_payload") as build_auras,
            mock.patch.object(map_server, "_sample_meter") as sample_meter,
            mock.patch.object(map_server, "_fetch_streams") as fetch_streams,
            mock.patch.object(map_server, "stream_expire") as stream_expire,
        ):
            map_server.SHARED_READS.clear()
            for path in sorted(WRITES_PROBE):
                with self.subTest(path=path):
                    status, _headers, _body = _request(self.ro_port, "GET", path)
                    self.assertEqual(status, 503)
            connect.assert_not_called()
            insert_command.assert_not_called()
            build_auras.assert_not_called()
            sample_meter.assert_not_called()
            fetch_streams.assert_not_called()
            stream_expire.assert_not_called()

    def test_a_kept_answer_is_served_and_nothing_is_written(self):
        kept = (200, "application/json", b'{"kept": true}', "no-store")
        with mock.patch.object(map_server, "_connect") as connect:
            map_server.SHARED_READS.clear()
            map_server.SHARED_READS.get(
                map_server._shared_key("/api/auras", {}), lambda: kept
            )
            status, _headers, body = _request(self.ro_port, "GET", "/api/auras")
            self.assertEqual(status, 200)
            self.assertEqual(body, b'{"kept": true}')
            connect.assert_not_called()
            map_server.SHARED_READS.clear()


if __name__ == "__main__":
    unittest.main()
