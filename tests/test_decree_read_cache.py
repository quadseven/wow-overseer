"""The decree console's GET is shared, and an accepted order drops it (#3624).

The console polls GET /api/decree every ten seconds, and a cold build pays the
Jev card's realm reads. It now shares a build and a stale window like the other
slow reads (#2051). A POST on the same path gives an order, so the answer kept
before it must be forgotten rather than served stale for the window; a refusal
wrote nothing and leaves it.
"""

import contextlib
import pathlib
import sys
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import decree
    import map_server


def _order(refusal=None):
    return types.SimpleNamespace(section=decree.JOB, asked=1, refusal=refusal)


class _Handler:
    """The little of the request handler _decree_post uses, faked."""

    def __init__(self, body):
        self.body = body
        self.sent = []

    def _read_json_body(self):
        return self.body

    def _send(self, code, ctype, body, cache_control="no-store"):
        self.sent.append((code, body))


class TheDecreeReadIsShared(unittest.TestCase):
    def test_the_get_is_a_shared_slow_read(self):
        self.assertIn("/api/decree", map_server.SHARED_GET_PATHS)
        self.assertIn("/api/decree", map_server.SHARED_READ_WINDOWS)
        ttl, stale = map_server.SHARED_READ_WINDOWS["/api/decree"]
        self.assertGreater(ttl, 0)
        self.assertGreater(stale, 0)

    def _post(self, order):
        cache = mock.Mock()
        handler = _Handler({"section": decree.JOB})
        with (
            mock.patch.object(
                map_server,
                "_mysql_lock",
                side_effect=lambda *args, **kwargs: contextlib.nullcontext(),
            ),
            mock.patch.object(map_server, "SHARED_READS", cache),
            mock.patch.object(map_server, "_note_module_crossing"),
            mock.patch.object(map_server, "_fetch_roster_rows", return_value=[]),
            mock.patch.object(map_server.decree, "plan_order", return_value=order),
            mock.patch.object(map_server, "_apply_order", return_value=1),
            mock.patch.object(
                map_server.decree, "order_result", return_value={"ok": True}
            ),
        ):
            map_server.Handler._decree_post(handler)
        return cache, handler

    def test_an_accepted_order_drops_the_cached_get(self):
        cache, handler = self._post(_order())
        cache.discard.assert_called_once_with(map_server._shared_key("/api/decree", {}))
        self.assertEqual(handler.sent[-1][0], 200)

    def test_a_refused_order_leaves_the_cached_get(self):
        cache, handler = self._post(_order(refusal="not from here"))
        cache.discard.assert_not_called()
        self.assertEqual(handler.sent[-1][0], 400)


if __name__ == "__main__":
    unittest.main()
