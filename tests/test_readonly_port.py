"""The read-only listener: the same GETs as the main port, and no writes.

Both handlers are served on loopback ports the OS picks, so a GET can be
compared byte for byte and a POST can be shown to reach the write route on
the main handler and nothing at all on the read-only one.
"""

from __future__ import annotations

import http.client
from http.server import ThreadingHTTPServer
import pathlib
import sys
import threading
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules
import sandbox_caps

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import map_server

WRITE_ROUTES = sorted(map_server.Handler.POST_ROUTES)


def _serve(test: unittest.TestCase, handler) -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop():
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    test.addCleanup(stop)
    return server.server_address[1]


def _request(port: int, method: str, path: str, body: bytes | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        headers = {"Content-Type": "application/json"} if body is not None else {}
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        return resp.status, dict(resp.getheaders()), resp.read()
    finally:
        conn.close()


class TheReadOnlyHandlerHasNoWriteRoute(unittest.TestCase):
    def test_post_routes_are_empty(self):
        self.assertEqual(map_server.ReadOnlyHandler.POST_ROUTES, {})

    def test_get_routes_are_the_main_handlers(self):
        self.assertIs(
            map_server.ReadOnlyHandler.GET_ROUTES, map_server.Handler.GET_ROUTES
        )

    def test_the_write_routes_this_suite_covers_exist(self):
        for route in (
            "/api/chat",
            "/api/decree",
            "/api/watch",
            "/api/frame",
            "/api/director",
        ):
            self.assertIn(route, WRITE_ROUTES)

    def test_default_port_is_8081(self):
        self.assertEqual(map_server.READONLY_PORT, 8081)


class MainStartsBothListeners(unittest.TestCase):
    def test_main_binds_the_read_only_handler_to_its_own_port(self):
        bound = []

        class Fake:
            def __init__(self, addr, handler):
                bound.append((addr, handler))

            def serve_forever(self):
                pass

        with (
            mock.patch.object(map_server, "_ensure_stream_store"),
            mock.patch.object(map_server, "start_stream_sweeper"),
            mock.patch.object(map_server, "start_clip_scanner"),
            mock.patch.object(map_server, "ThreadingHTTPServer", Fake),
            mock.patch("logging.basicConfig"),
        ):
            map_server.main()
        self.assertEqual(
            bound,
            [
                (
                    (map_server.LISTEN_HOST, map_server.READONLY_PORT),
                    map_server.ReadOnlyHandler,
                ),
                ((map_server.LISTEN_HOST, map_server.PORT), map_server.Handler),
            ],
        )


@unittest.skipUnless(sandbox_caps.LOCALHOST, sandbox_caps.NO_LOCALHOST)
class TheReadOnlyPortOverHttp(unittest.TestCase):
    def setUp(self):
        self.main_port = _serve(self, map_server.Handler)
        self.ro_port = _serve(self, map_server.ReadOnlyHandler)

    def test_a_get_answers_the_same_body_on_both_ports(self):
        for path in ("/healthz", "/shapes.json", "/"):
            with self.subTest(path=path):
                main = _request(self.main_port, "GET", path)
                ro = _request(self.ro_port, "GET", path)
                self.assertEqual(main[0], 200)
                self.assertEqual(ro[0], main[0])
                self.assertEqual(ro[2], main[2])

    def test_every_write_route_is_refused_and_changes_nothing(self):
        spies = {route: mock.Mock(name=route) for route in WRITE_ROUTES}

        def answered(handler):
            handler._send(200, "text/plain", b"wrote")

        for spy in spies.values():
            spy.side_effect = answered
        frames_before = dict(map_server._FRAMES)
        with (
            mock.patch.dict(map_server.Handler.POST_ROUTES, spies),
            mock.patch.object(map_server.v2_operator, "enabled", return_value=True),
            mock.patch.object(map_server, "_insert_command") as insert_command,
            mock.patch.object(map_server, "_insert_thought") as insert_thought,
            mock.patch.object(map_server, "_request_stream") as request_stream,
        ):
            for route in WRITE_ROUTES:
                with self.subTest(route=route):
                    status, headers, body = _request(
                        self.ro_port, "POST", route, b'{"name": "Ugga"}'
                    )
                    self.assertEqual(status, 405)
                    self.assertEqual(headers.get("Allow"), "GET")
                    self.assertEqual(body, b"read-only port: GET only")
            for spy in spies.values():
                spy.assert_not_called()
            insert_command.assert_not_called()
            insert_thought.assert_not_called()
            request_stream.assert_not_called()

            # The control: the same POST on the main port does reach the
            # write route, so the spies above were wired to something real.
            status, _, body = _request(
                self.main_port, "POST", "/api/decree", b'{"name": "Ugga"}'
            )
            self.assertEqual((status, body), (200, b"wrote"))
            spies["/api/decree"].assert_called_once()
        self.assertEqual(map_server._FRAMES, frames_before)

    def test_every_other_method_is_refused(self):
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS", "HEAD", "BREW"):
            with self.subTest(method=method):
                status, headers, _ = _request(self.ro_port, method, "/api/decree")
                self.assertEqual(status, 405)
                self.assertEqual(headers.get("Allow"), "GET")

    def test_a_refusal_closes_the_connection(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.ro_port, timeout=5)
        try:
            conn.request("POST", "/api/chat", body=b"x" * 64)
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 405)
            self.assertEqual(resp.getheader("Connection"), "close")
        finally:
            conn.close()


@unittest.skipUnless(sandbox_caps.LOCALHOST, sandbox_caps.NO_LOCALHOST)
class TheReadOnlyPortBlocksProbeWrites(unittest.TestCase):
    """GETs that write (probe INSERTs into overseer_command) are refused on
    the read-only port unless a fresh cached snapshot is available."""

    def setUp(self):
        """{  "ro_port" : "_serve(self, map_server.ReadOnlyHandler)" }"""
        self.ro_port = _serve(self, map_server.ReadOnlyHandler)

    def test_auras_get_is_refused_when_uncached(self):
        """{ "Returns": "None", "Raises": "AssertionError" }"""
        status, headers, body = _request(self.ro_port, "GET", "/api/auras")
        self.assertEqual(status, 403)
        self.assertEqual(body, b"read-only port: probe writes are blocked")
        self.assertEqual(headers.get("Connection"), "close")

    def test_meter_get_is_refused_when_uncached(self):
        """{ "description": "Tests that a GET request to the read-only port's meter API is refused with a 403 status, returns a body indicating probe writes are blocked, and closes the connection." }"""
        status, headers, body = _request(self.ro_port, "GET", "/api/meter")
        self.assertEqual(status, 403)
        self.assertEqual(body, b"read-only port: probe writes are blocked")
        self.assertEqual(headers.get("Connection"), "close")

    def test_a_non_probe_shared_get_still_answers_on_read_only_port(self):
        """{
            "status": 200,
            "path": "/",
            "method": "GET",
            "port": "ro_port"
        }
        """
        status, _, _ = _request(self.ro_port, "GET", "/")
        self.assertEqual(status, 200)

    def test_a_fresh_cached_auras_snapshot_is_served_on_read_only_port(self):
        """{"cached": true}"""
        key = map_server._shared_key("/api/auras", {})
        cached = (200, "application/json", b'{"cached": true}', "no-cache")
        map_server.SHARED_READS._store(key, cached, 5.0, 10.0)
        self.addCleanup(map_server.SHARED_READS.clear)

        status, headers, body = _request(self.ro_port, "GET", "/api/auras")
        self.assertEqual(status, 200)
        self.assertEqual(body, b'{"cached": true}')

    def test_a_fresh_cached_meter_snapshot_is_served_on_read_only_port(self):
        """{ "description": "Verifies that a GET request to the read-only port for /api/meter returns the cached snapshot stored in SHARED_READS with a 200 status and the expected JSON body.", "setup": "Stores a cached meter response in map_server.SHARED_READS under the shared key for /api/meter and registers a cleanup to clear the cache.", "request": "Sends a GET request to the read-only port at /api/meter.", "assertions": ["The response status is 200.", "The response body is b'{\"cached\": true}'."] }"""
        key = map_server._shared_key("/api/meter", {})
        cached = (200, "application/json", b'{"cached": true}', "no-cache")
        map_server.SHARED_READS._store(key, cached, 5.0, 10.0)
        self.addCleanup(map_server.SHARED_READS.clear)

        status, headers, body = _request(self.ro_port, "GET", "/api/meter")
        self.assertEqual(status, 200)
        self.assertEqual(body, b'{"cached": true}')


if __name__ == "__main__":
    unittest.main()
