"""POST body reads in map_server.py enforce a total monotonic wall-clock deadline.

A slow-trickle client sending one byte at a time resets a per-recv socket
timeout on every read. Bounding the whole body read to a single monotonic
deadline aborts slow uploads with HTTP 408 and Connection: close, and rejects
early-EOF truncated bodies with HTTP 400.
"""

from http.server import ThreadingHTTPServer
import io
import json
import socket
import threading
import time
import unittest
from unittest import mock

import sandbox_caps
from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import map_server

JPEG_BODY = b"\xff\xd8\xff\xe0123456"


class _StubHandler(map_server.Handler):
    def __init__(self, path, body, ctype, length=None, connection=None, timeout=1.0):
        self.path = path
        self.rfile = body if hasattr(body, "read") else io.BytesIO(body)
        if length is None:
            length = len(body) if isinstance(body, (bytes, bytearray)) else 0
        self.headers = {
            "Content-Length": str(length),
            "Content-Type": ctype,
        }
        if connection is not None:
            self.connection = connection
        self.timeout = timeout
        self.sent = []

    def _send(self, code, ctype, body, *args, **kwargs):
        self.sent.append((code, ctype, body))


class _TimeoutSpy:
    def __init__(self):
        self.calls = []

    def settimeout(self, seconds):
        self.calls.append(seconds)


class ReadBodyWithinDeadlineUnitTests(unittest.TestCase):
    def test_zero_length_returns_empty_without_touching_timeout(self):
        conn = _TimeoutSpy()
        handler = _StubHandler(
            "/api/frame?name=Testchar&status=black",
            b"",
            "image/jpeg",
            length=0,
            connection=conn,
            timeout=5.0,
        )
        self.assertEqual(handler._read_body_within_deadline(0), b"")
        self.assertEqual(conn.calls, [])

    def test_stubbed_bytesio_without_read1_or_connection_succeeds(self):
        handler = _StubHandler(
            "/api/spectate",
            b'{"stop": true}',
            "application/json",
            timeout=5.0,
        )
        self.assertEqual(handler._read_body_within_deadline(14), b'{"stop": true}')

    def test_timeout_error_returns_none_and_restores_socket_timeout(self):
        class _SlowReader:
            def read(self, _n):
                raise TimeoutError("timed out")

            def read1(self, _n):
                raise TimeoutError("timed out")

        conn = _TimeoutSpy()
        handler = _StubHandler(
            "/api/spectate",
            _SlowReader(),
            "application/json",
            length=10,
            connection=conn,
            timeout=2.5,
        )
        self.assertIsNone(handler._read_body_within_deadline(10))
        self.assertGreaterEqual(len(conn.calls), 2)
        self.assertEqual(conn.calls[-1], 2.5)

    def test_frame_post_short_body_returns_400(self):
        saved = dict(map_server._FRAMES)
        map_server._FRAMES.clear()
        self.addCleanup(
            lambda: (map_server._FRAMES.clear(), map_server._FRAMES.update(saved))
        )
        handler = _StubHandler(
            "/api/frame?name=Testchar&status=ok",
            JPEG_BODY[:4],
            "image/jpeg",
            length=len(JPEG_BODY),
        )
        with mock.patch.object(map_server, "_FRAME_TOKEN", ""):
            handler._frame_post()
        self.assertEqual(handler.sent[-1][0], 400)
        self.assertEqual(
            json.loads(handler.sent[-1][2]),
            {"error": "body shorter than Content-Length"},
        )
        self.assertEqual(map_server._FRAMES, {})

    def test_read_json_body_short_body_returns_400(self):
        # Even when the truncated prefix is itself valid JSON, short bodies
        # must be refused rather than parsed as complete requests.
        prefix = b'{"stop":true}'
        handler = _StubHandler(
            "/api/spectate",
            prefix,
            "application/json",
            length=len(prefix) + 5,
        )
        self.assertIsNone(handler._read_json_body())
        self.assertEqual(handler.sent[-1][0], 400)
        self.assertEqual(
            json.loads(handler.sent[-1][2]),
            {"error": "body shorter than Content-Length"},
        )


class _ShortTimeoutHandler(map_server.Handler):
    timeout = 1.0


@unittest.skipUnless(sandbox_caps.LOCALHOST, sandbox_caps.NO_LOCALHOST)
class SlowPostDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.saved_frames = dict(map_server._FRAMES)
        map_server._FRAMES.clear()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _ShortTimeoutHandler)
        self.port = self.server.server_address[1]
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()

        def stop():
            self.server.shutdown()
            self.server.server_close()
            thread.join(timeout=2)
            map_server._FRAMES.clear()
            map_server._FRAMES.update(self.saved_frames)

        self.addCleanup(stop)

    def _trickle_post(
        self, path: bytes, ctype: bytes, body: bytes
    ) -> tuple[bytes, float]:
        headers = (
            b"POST "
            + path
            + b" HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: "
            + ctype
            + b"\r\nContent-Length: "
            + str(len(body)).encode()
            + b"\r\n\r\n"
        )
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(headers)
            start = time.monotonic()
            reply = b""
            for i in range(len(body)):
                try:
                    sock.sendall(body[i : i + 1])
                except OSError:
                    break
                sock.settimeout(0.30)
                try:
                    chunk = sock.recv(65536)
                except TimeoutError:
                    continue
                if chunk:
                    reply += chunk
                    break
            sock.settimeout(1.0)
            while True:
                try:
                    chunk = sock.recv(65536)
                except (TimeoutError, OSError):
                    break
                if not chunk:
                    break
                reply += chunk
            elapsed = time.monotonic() - start
        return reply, elapsed

    def test_slow_frame_post_returns_408_and_closes_connection(self):
        with mock.patch.object(map_server, "_FRAME_TOKEN", ""):
            raw, elapsed = self._trickle_post(
                b"/api/frame?name=Testchar&status=ok",
                b"image/jpeg",
                JPEG_BODY,
            )
        head, _, body = raw.partition(b"\r\n\r\n")
        self.assertTrue(head.startswith(b"HTTP/1.1 408 "), head[:80])
        self.assertIn(b"Connection: close", head)
        self.assertEqual(json.loads(body), {"error": "body not received in time"})
        self.assertLess(elapsed, 1.8)
        self.assertNotIn("Testchar", map_server._FRAMES)

    def test_slow_spectate_json_post_returns_408_and_closes_connection(self):
        with mock.patch.object(map_server.v2_operator, "enabled", return_value=True):
            raw, elapsed = self._trickle_post(
                b"/api/spectate",
                b"application/json",
                b'{"a":1234}',
            )
        head, _, body = raw.partition(b"\r\n\r\n")
        self.assertTrue(head.startswith(b"HTTP/1.1 408 "), head[:80])
        self.assertIn(b"Connection: close", head)
        self.assertEqual(json.loads(body), {"error": "body not received in time"})
        self.assertLess(elapsed, 1.8)

    def test_early_eof_short_body_returns_400_and_closes_connection(self):
        cases = (
            (b"/api/frame?name=Testchar&status=ok", b"image/jpeg", JPEG_BODY[:4], 10),
            (b"/api/spectate", b"application/json", b'{"a":1}', 10),
        )
        with (
            mock.patch.object(map_server, "_FRAME_TOKEN", ""),
            mock.patch.object(map_server.v2_operator, "enabled", return_value=True),
        ):
            for path, ctype, sent, declared in cases:
                with self.subTest(path=path):
                    with socket.create_connection(
                        ("127.0.0.1", self.port), timeout=5
                    ) as sock:
                        sock.sendall(
                            b"POST "
                            + path
                            + b" HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: "
                            + ctype
                            + b"\r\nContent-Length: "
                            + str(declared).encode()
                            + b"\r\n\r\n"
                            + sent
                        )
                        sock.shutdown(socket.SHUT_WR)
                        raw = b""
                        while chunk := sock.recv(65536):
                            raw += chunk
                    head, _, body = raw.partition(b"\r\n\r\n")
                    self.assertTrue(head.startswith(b"HTTP/1.1 400 "), head[:80])
                    self.assertIn(b"Connection: close", head)
                    self.assertEqual(
                        json.loads(body),
                        {"error": "body shorter than Content-Length"},
                    )

    def test_normal_frame_post_within_deadline_keeps_connection_alive(self):
        with mock.patch.object(map_server, "_FRAME_TOKEN", ""):
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
                sock.sendall(
                    b"POST /api/frame?name=Testchar&status=ok HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Content-Length: "
                    + str(len(JPEG_BODY)).encode()
                    + b"\r\n\r\n"
                    + JPEG_BODY
                    + b"GET /healthz HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
                )
                raw = b""
                while chunk := sock.recv(65536):
                    raw += chunk
        self.assertTrue(raw.startswith(b"HTTP/1.1 200 "), raw[:80])
        self.assertEqual(raw.count(b"HTTP/1.1 200 "), 2, raw)
        self.assertIn("Testchar", map_server._FRAMES)


if __name__ == "__main__":
    unittest.main()
