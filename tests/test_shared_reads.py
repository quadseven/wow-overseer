"""The slow reads are shared and briefly reused (#2319).

Each path in map_server.SHARED_READ_WINDOWS keeps a stale window on top of the
shared lifetime: within the lifetime the cached answer is served without a
build, within the window the old answer is served at once while one build
refreshes it, and past the window the caller waits. Every shared path is a
plain read keyed by path and query: no POST or operator route, and a handler
that takes only the query (and the request's realm context), so no caller's
own data can reach another caller's answer.
"""

import inspect
import json
import pathlib
import sys
import threading
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import map_server
    import readcache
    import test_app_shell as shell

# The slow reads #2319 names, by route: raid goals, level route, auras, meter,
# needs, wealth, the guild reads and the agenda.
SLOW_READS = {
    "/api/decree",
    "/api/raidgoals",
    "/api/levelroute",
    "/api/auras",
    "/api/meter",
    "/api/needs",
    "/api/wealth",
    "/api/guildgear",
    "/api/guildprofessions",
    "/api/guildrouting",
    "/api/guildruns",
    "/api/loot",
    "/api/agenda",
}

# What a shared handler may take: the request's query, and for a moved route
# (_get_route) the realm context _answer gives it. A bound method's `self` is
# the request handler, which is only used to send.
ALLOWED_PARAMETERS = {
    ("self", "query"),
    ("query", "_ctx"),
    ("_query", "_ctx"),
    ("query", "ctx"),
    ("_query", "ctx"),
}

# Per-caller data a shared handler must never read.
CALLER_DATA = ("headers", "client_address", "Cookie", "cookie", "rfile")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TheSlowReadsAreShared(unittest.TestCase):
    def test_every_slow_read_has_a_lifetime_and_a_stale_window(self):
        self.assertEqual(set(map_server.SHARED_READ_WINDOWS), SLOW_READS)
        for path, (ttl, stale) in map_server.SHARED_READ_WINDOWS.items():
            with self.subTest(path):
                self.assertIn(path, map_server.SHARED_GET_PATHS)
                self.assertGreater(ttl, 0)
                self.assertGreater(stale, 0)

    def test_the_older_shared_reads_keep_no_window(self):
        for path in (
            "/api/map",
            "/api/wall",
            "/api/runtimeline",
            "/api/live",
            "/api/eye",
        ):
            with self.subTest(path):
                self.assertIn(path, map_server.SHARED_GET_PATHS)
                self.assertNotIn(path, map_server.SHARED_READ_WINDOWS)

    def test_the_council_and_health_routes_are_not_added(self):
        for path in ("/api/council", "/healthz"):
            self.assertNotIn(path, map_server.SHARED_READ_WINDOWS)

    def test_the_decree_read_is_added(self):
        self.assertIn("/api/decree", map_server.SHARED_READ_WINDOWS)


class EverySharedPathIsAPlainRead(unittest.TestCase):
    def test_no_shared_path_is_a_post_or_operator_route(self):
        for path in sorted(map_server.SHARED_GET_PATHS):
            with self.subTest(path):
                self.assertIn(path, map_server.Handler.GET_ROUTES)
                if path == "/api/decree":
                    # The console's GET is a plain read and is shared; the
                    # same path's POST gives an order, is never shared, and
                    # stays behind the operator switch (OPERATOR_ROUTES gates
                    # POST only). An accepted order drops the cached GET.
                    self.assertIn(path, map_server.Handler.POST_ROUTES)
                    continue
                self.assertNotIn(path, map_server.Handler.POST_ROUTES)
                self.assertNotIn(path, map_server.OPERATOR_ROUTES)

    def test_each_handler_takes_only_the_query_and_the_realm_context(self):
        for path in sorted(map_server.SHARED_GET_PATHS):
            route = map_server.Handler.GET_ROUTES[path]
            handler = getattr(route, "__wrapped__", route)
            with self.subTest(path, handler=handler.__name__):
                params = tuple(inspect.signature(handler).parameters)
                self.assertIn(params, ALLOWED_PARAMETERS)
                source = inspect.getsource(handler)
                for word in CALLER_DATA:
                    self.assertNotIn(word, source)


class TheWindowThroughTheServer(unittest.TestCase):
    """One slow path, driven through do_GET with a fake clock."""

    PATH = "/api/needs"

    def setUp(self):
        self.clock = Clock()
        cache = readcache.ReadCache(map_server.SHARED_READ_SECONDS, clock=self.clock)
        patcher = mock.patch.object(map_server, "SHARED_READS", cache)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = 0
        self.answers = []
        self.refreshed = threading.Event()

        def handler(sender, _query):
            self.calls += 1
            sender._send(
                200, "application/json", json.dumps(self.answers.pop(0)).encode()
            )
            self.refreshed.set()

        routes = mock.patch.dict(map_server.Handler.GET_ROUTES, {self.PATH: handler})
        routes.start()
        self.addCleanup(routes.stop)
        self.ttl, self.stale = map_server.SHARED_READ_WINDOWS[self.PATH]

    def read(self):
        return json.loads(shell.get(self.PATH).body())

    def settle(self):
        """Wait until the background refresh has stored (or dropped) its build."""
        done = threading.Event()
        for _ in range(500):
            with map_server.SHARED_READS._lock:
                if not map_server.SHARED_READS._flights:
                    return
            done.wait(0.01)
        self.fail("the refresh never finished")

    def test_in_the_lifetime_no_build_runs(self):
        self.answers = [{"n": 1}]
        self.assertEqual(self.read(), {"n": 1})
        self.clock.now += self.ttl / 2
        self.assertEqual(self.read(), {"n": 1})
        self.assertEqual(self.calls, 1)

    def test_in_the_stale_window_the_old_answer_comes_at_once_and_one_build_refreshes(
        self,
    ):
        self.answers = [{"n": 1}, {"n": 2}]
        self.read()
        self.refreshed.clear()
        self.clock.now += self.ttl + self.stale / 2
        self.assertEqual(self.read(), {"n": 1})
        self.assertTrue(self.refreshed.wait(5))
        self.settle()
        self.assertEqual(self.read(), {"n": 2})
        self.assertEqual(self.calls, 2)

    def test_past_the_window_the_caller_waits_for_a_build(self):
        self.answers = [{"n": 1}, {"n": 2}]
        self.read()
        self.clock.now += self.ttl + self.stale + 1
        self.assertEqual(self.read(), {"n": 2})
        self.assertEqual(self.calls, 2)

    def test_a_failed_refresh_keeps_the_good_answer(self):
        self.answers = [{"n": 1}]
        self.read()
        failed = threading.Event()

        def broken(sender, _query):
            self.calls += 1
            sender._send(503, "application/json", b'{"error": "world unreachable"}')
            failed.set()

        with mock.patch.dict(map_server.Handler.GET_ROUTES, {self.PATH: broken}):
            self.clock.now += self.ttl + self.stale / 2
            self.assertEqual(self.read(), {"n": 1})
            self.assertTrue(failed.wait(5))
            self.settle()
            # The next caller still gets the good answer and asks again.
            failed.clear()
            self.assertEqual(self.read(), {"n": 1})
            self.assertTrue(failed.wait(5))
            self.settle()
        self.assertEqual(self.calls, 3)


if __name__ == "__main__":
    unittest.main()
