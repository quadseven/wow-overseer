"""Background refreshes: bounded in number, one kept answer per key, and a reader of their own.

A stale answer is served at once and one background build refreshes it. These
pin three things about that refresh: it never runs more builds than the
cache's worker cap at once, a caller over the cap gets the old answer and
starts nothing, and a build that reads through the database opens a reader of
its own each time and closes it, so no refresh touches a closed request reader.
"""

import pathlib
import sys
import threading
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import readcache  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class Reader:
    """Stands in for realmread.Session: records that it was opened and closed."""

    opened: list = []

    def __init__(self):
        self.closed = False
        Reader.opened.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.closed = True


class BoundedRefresh(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.gate = threading.Event()
        self.lock = threading.Lock()
        self.running = 0
        self.peak = 0
        self.built = []

    def slow_new(self, key):
        def build():
            with self.lock:
                self.running += 1
                self.peak = max(self.peak, self.running)
                self.built.append(key)
            self.gate.wait(5)
            with self.lock:
                self.running -= 1
            return "new " + key
        return build

    def test_refreshes_never_run_more_builds_than_the_worker_cap(self):
        cache = readcache.ReadCache(5.0, clock=self.clock, stale=20.0, refresh_workers=2)
        keys = ["/a", "/b", "/c", "/d", "/e"]
        for key in keys:
            cache.get(key, lambda: "old")
        self.clock.now += 6
        for key in keys:
            self.assertEqual(cache.get(key, self.slow_new(key)), "old")
        self.gate.set()
        cache.close()
        self.assertLessEqual(self.peak, 2)
        self.assertGreaterEqual(len(self.built), 1)

    def test_a_caller_over_the_cap_gets_the_old_answer_and_starts_nothing(self):
        cache = readcache.ReadCache(5.0, clock=self.clock, stale=20.0, refresh_workers=1)
        cache.get("/a", lambda: "old a")
        cache.get("/b", lambda: "old b")
        self.clock.now += 6
        self.assertEqual(cache.get("/a", self.slow_new("/a")), "old a")
        # The one worker is busy with /a; /b is over the cap.
        self.assertEqual(cache.get("/b", self.slow_new("/b")), "old b")
        self.assertEqual(self.built, ["/a"])
        self.gate.set()
        cache.close()
        self.assertEqual(self.built, ["/a"])

    def test_a_refused_refresh_is_tried_by_the_next_caller(self):
        cache = readcache.ReadCache(5.0, clock=self.clock, stale=20.0, refresh_workers=1)
        cache.get("/a", lambda: "old a")
        cache.get("/b", lambda: "old b")
        self.clock.now += 6
        cache.get("/a", self.slow_new("/a"))
        cache.get("/b", self.slow_new("/b"))
        self.gate.set()
        cache.close()
        self.clock.now += 1
        self.assertEqual(cache.get("/b", self.slow_new("/b")), "new /b")


class RefreshOpensItsOwnReader(unittest.TestCase):
    def setUp(self):
        Reader.opened = []
        self.clock = Clock()

    def test_each_share_build_gets_a_reader_it_closes(self):
        cache = readcache.ReadCache(5.0, clock=self.clock, stale=20.0, open_reader=Reader)
        seen = []

        def build(rd):
            seen.append(rd)
            return "v%d" % len(seen)

        self.assertEqual(cache.share("/roster", build), "v1")
        self.clock.now += 6
        self.assertEqual(cache.share("/roster", build), "v1")
        cache.close()
        self.assertEqual(len(Reader.opened), 2)
        self.assertTrue(all(rd.closed for rd in Reader.opened))
        self.assertIsNot(seen[0], seen[1])
        self.assertEqual(cache.share("/roster", build), "v2")

    def test_a_reader_is_closed_even_when_the_build_fails(self):
        cache = readcache.ReadCache(5.0, clock=self.clock, open_reader=Reader)

        def build(rd):
            raise ValueError("boom")

        with self.assertRaises(ValueError):
            cache.share("/roster", build)
        self.assertEqual(len(Reader.opened), 1)
        self.assertTrue(Reader.opened[0].closed)

    def test_share_needs_an_opener(self):
        cache = readcache.ReadCache(5.0)
        with self.assertRaises(RuntimeError):
            cache.share("/roster", lambda rd: "x")


class KeptAnswer(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def test_peek_returns_the_kept_answer_inside_the_window_only(self):
        cache = readcache.ReadCache(5.0, clock=self.clock, stale=10.0)
        cache.get("/a", lambda: "x")
        self.assertEqual(cache.peek("/a"), "x")
        self.clock.now += 6
        self.assertEqual(cache.peek("/a"), "x")
        self.clock.now += 10
        self.assertIsNone(cache.peek("/a"))

    def test_peek_never_builds(self):
        cache = readcache.ReadCache(5.0, clock=self.clock)
        self.assertIsNone(cache.peek("/nothing"))


if __name__ == "__main__":
    unittest.main()
