"""The model-viewer cache: what is fetched, what is kept, what is refused.

The rules here are the ones a general-purpose proxy would get wrong and
this one must not: a path off the allowlist never leaves the pod, a path
with ".." in it never reaches the disk, an unreachable upstream is a 502
the page can act on, and the cache is bounded in bytes with the oldest
untouched file going first. All exercised with a fake fetcher, so none of
it needs a network.

Ticket: infra#88.
"""

import hashlib
import http.client
import os
import pathlib
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import modelviewer
from modelviewer import DiskCache, Store, classify

try:
    from tests import sandbox_caps
    from tests._stub_modules import PYMYSQL, stub_modules
except ImportError:
    import sandbox_caps
    from _stub_modules import PYMYSQL, stub_modules

_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
with stub_modules(pymysql=PYMYSQL):
    import map_server


class WhatIsAllowed(unittest.TestCase):
    def test_every_prefix_the_viewer_uses_is_admitted(self):
        for path in (
            "meta/character/1.json",
            "meta/charactercustomization/1.json",
            "meta/armor/1/1170.json",
            "meta/item/20379.json",
            "m2/121087.m2",
            "skin/471401.skin",
            "anim/1.anim",
            "bone/12.bone",
            "textures/1234.webp",
        ):
            self.assertIsNotNone(classify(path), path)

    def test_the_content_type_is_the_files_own(self):
        self.assertEqual(classify("meta/item/1.json")[1], "application/json")
        self.assertEqual(classify("m2/1.m2")[1], "application/octet-stream")
        self.assertEqual(classify("skin/1.skin")[1], "application/octet-stream")
        self.assertEqual(classify("textures/1.webp")[1], "image/webp")

    def test_anything_off_the_allowlist_is_refused(self):
        """A cache for one page's known requests, not a proxy."""
        for path in (
            "",
            "meta/npc/1.json",
            "meta/object/1.json",
            "etc/passwd",
            "modelviewer/m2/1.m2",
            "viewer/viewer.min.js",
            "mo3/1.mo3",
            "deployment/viewer/0000000/viewer.min.js",
            "deployment/viewer/c3f890f/other.js",
            "../meta/item/1.json",
        ):
            self.assertIsNone(classify(path), path)

    def test_a_path_that_climbs_or_hides_is_refused(self):
        for path in (
            "meta/item/../../x.json",
            "meta/item//1.json",
            "meta/item/1.json?x=1",
            "meta/item/%2e%2e/1.json",
            "meta/item/1.json/",
            "m2/a b.m2",
            "textures/1.php",
        ):
            self.assertIsNone(classify(path), path)

    def test_an_extension_with_no_content_type_is_refused(self):
        self.assertIsNone(classify("m2/1.wasm"))
        self.assertIsNone(classify("m2/model"))


class Fetcher:
    """A fake upstream: answers from a table, counts every call."""

    def __init__(self, table=None, fail=False):
        self.table = table or {}
        self.fail = fail
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        if self.fail:
            raise OSError("unreachable")
        if url in self.table:
            return 200, self.table[url]
        return 404, b""


def store(fetcher, cap=modelviewer.DEFAULT_CAP_BYTES, clock=None):
    directory = tempfile.mkdtemp(prefix="mv-test-")
    kwargs = {"clock": clock} if clock else {}
    return Store(DiskCache(directory, cap), fetcher, **kwargs)


class TheReadThrough(unittest.TestCase):
    def test_the_first_request_fetches_and_the_second_does_not(self):
        f = Fetcher({modelviewer.UPSTREAM + "meta/item/1.json": b'{"a":1}'})
        s = store(f)
        first = s.serve("meta/item/1.json")
        second = s.serve("meta/item/1.json")
        self.assertEqual((first.status, first.body), (200, b'{"a":1}'))
        self.assertEqual((second.status, second.body), (200, b'{"a":1}'))
        self.assertEqual(len(f.calls), 1)

    def test_the_fetch_goes_to_the_wrath_environment_and_nowhere_else(self):
        f = Fetcher({modelviewer.UPSTREAM + "m2/1.m2": b"m"})
        store(f).serve("m2/1.m2")
        self.assertEqual(f.calls, ["https://wow.zamimg.com/modelviewer/wrath/m2/1.m2"])

    def test_a_refused_path_makes_no_outbound_call(self):
        f = Fetcher()
        r = store(f).serve("meta/npc/1.json")
        self.assertEqual(r.status, 404)
        self.assertEqual(f.calls, [])

    def test_a_kept_file_tells_the_browser_to_keep_it_too(self):
        f = Fetcher({modelviewer.UPSTREAM + "textures/1.webp": b"w"})
        r = store(f).serve("textures/1.webp")
        self.assertEqual(r.cache_control, "public, max-age=86400")
        self.assertEqual(r.content_type, "image/webp")

    def test_an_unreachable_upstream_is_a_502_not_a_hang_or_a_blank(self):
        """The page keys its fallback off a failed load; a 502 fails it."""
        r = store(Fetcher(fail=True)).serve("meta/character/1.json")
        self.assertEqual(r.status, 502)
        self.assertEqual(r.cache_control, "no-store")

    def test_an_upstream_error_is_a_502_and_is_not_kept(self):
        class Angry(Fetcher):
            def __call__(self, url):
                self.calls.append(url)
                return 503, b"later"

        f = Angry()
        s = store(f)
        self.assertEqual(s.serve("meta/item/1.json").status, 502)
        self.assertEqual(s.serve("meta/item/1.json").status, 502)
        self.assertEqual(len(f.calls), 2)

    def test_an_upstream_404_is_remembered_so_the_probe_stops_hitting_zamimg(self):
        """The viewer tries meta/armor and meta/item in turn for a weapon."""
        f = Fetcher()
        s = store(f)
        self.assertEqual(s.serve("meta/armor/5/9.json").status, 404)
        self.assertEqual(s.serve("meta/armor/5/9.json").status, 404)
        self.assertEqual(len(f.calls), 1)

    def test_a_remembered_404_expires(self):
        now = [1000.0]
        f = Fetcher()
        s = store(f, clock=lambda: now[0])
        s.serve("meta/armor/5/9.json")
        now[0] += modelviewer.MISS_TTL_SECONDS + 1
        s.serve("meta/armor/5/9.json")
        self.assertEqual(len(f.calls), 2)


class TheViewerScript(unittest.TestCase):
    """The viewer build comes through this cache, pinned by hash (#1849).

    Its host refuses CORS requests, so the page could not pin it with an
    integrity hash, and an unpinned third-party script runs with the page's
    full rights. One exact path is admitted, and a body that is not the
    pinned build is neither kept nor served.
    """

    BODY = b"window.ZamModelViewer = function () {};"

    def setUp(self):
        import base64

        pin = base64.b64encode(hashlib.sha384(self.BODY).digest()).decode()
        self._saved = modelviewer.VIEWER_SHA384
        modelviewer.VIEWER_SHA384 = pin
        self.url = modelviewer.UPSTREAM + modelviewer.VIEWER_SCRIPT

    def tearDown(self):
        modelviewer.VIEWER_SHA384 = self._saved

    def test_the_pinned_build_is_admitted_as_javascript(self):
        self.assertEqual(
            classify("deployment/viewer/c3f890f/viewer.min.js"),
            ("deployment/viewer/c3f890f/viewer.min.js", "text/javascript"),
        )

    def test_the_pinned_build_is_fetched_once_kept_and_served(self):
        f = Fetcher({self.url: self.BODY})
        s = store(f)
        first = s.serve(modelviewer.VIEWER_SCRIPT)
        second = s.serve(modelviewer.VIEWER_SCRIPT)
        self.assertEqual((first.status, first.body), (200, self.BODY))
        self.assertEqual(first.content_type, "text/javascript")
        self.assertEqual((second.status, second.body), (200, self.BODY))
        self.assertEqual(f.calls, [self.url])

    def test_a_changed_build_upstream_is_a_502_and_is_not_kept(self):
        f = Fetcher({self.url: self.BODY + b" /* changed */"})
        s = store(f)
        r = s.serve(modelviewer.VIEWER_SCRIPT)
        self.assertEqual((r.status, r.cache_control), (502, "no-store"))
        self.assertIsNone(s.cache.get(modelviewer.VIEWER_SCRIPT))
        self.assertEqual(s.serve(modelviewer.VIEWER_SCRIPT).status, 502)
        self.assertEqual(len(f.calls), 2)

    def test_a_kept_copy_that_is_not_the_pin_is_not_served(self):
        f = Fetcher({self.url: self.BODY})
        s = store(f)
        s.cache.put(modelviewer.VIEWER_SCRIPT, b"tampered")
        r = s.serve(modelviewer.VIEWER_SCRIPT)
        self.assertEqual((r.status, r.body), (200, self.BODY))
        self.assertEqual(f.calls, [self.url])

    def test_the_shipped_pin_is_a_sha384(self):
        import base64

        self.assertEqual(len(base64.b64decode(self._saved)), 48)

    def test_the_page_loads_the_script_from_this_server(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(
            os.path.join(here, "app", "views", "_model.js"), encoding="utf-8"
        ) as f:
            src = f.read()
        self.assertIn(
            'const MODEL_SCRIPT = "/modelviewer/%s";' % modelviewer.VIEWER_SCRIPT, src
        )
        self.assertIn("loadScript(u(MODEL_SCRIPT))", src)
        self.assertNotIn("zamimg", src)


class TheDisk(unittest.TestCase):
    def test_files_are_named_by_hash_not_by_path(self):
        """No path from the request ever becomes a path on the disk."""
        c = DiskCache(tempfile.mkdtemp(prefix="mv-test-"))
        c.put("meta/item/1.json", b"x")
        names = os.listdir(c.directory)
        self.assertEqual(len(names), 1)
        self.assertNotIn("/", names[0])
        self.assertTrue(names[0].endswith(".json"))
        self.assertEqual(c.get("meta/item/1.json"), b"x")

    def test_the_cap_holds_and_the_least_recently_touched_goes_first(self):
        c = DiskCache(tempfile.mkdtemp(prefix="mv-test-"), cap_bytes=25)
        c.put("m2/a.m2", b"a" * 10)
        old = c._name("m2/a.m2")
        c.put("m2/b.m2", b"b" * 10)
        # Touch a so b is the older one; mtimes need to differ on a coarse
        # filesystem, so set them explicitly rather than sleep.
        os.utime(c._name("m2/b.m2"), (time.time() - 100, time.time() - 100))
        self.assertIsNotNone(c.get("m2/a.m2"))
        evicted = []
        c.put("m2/c.m2", b"c" * 10)
        evicted = [n for n in ("a", "b", "c") if c.get(f"m2/{n}.m2") is None]
        self.assertEqual(evicted, ["b"])
        self.assertTrue(os.path.exists(old))

    def test_a_missing_directory_reads_as_empty_not_an_error(self):
        c = DiskCache(os.path.join(tempfile.mkdtemp(prefix="mv-test-"), "nope"))
        self.assertIsNone(c.get("m2/a.m2"))
        self.assertEqual(c.evict(), [])

    def test_the_default_directory_is_the_pods_when_the_pod_says_so(self):
        os.environ["MODEL_CACHE_DIR"] = "/var/cache/modelviewer"
        try:
            self.assertEqual(modelviewer.default_cache_dir(), "/var/cache/modelviewer")
        finally:
            del os.environ["MODEL_CACHE_DIR"]
        self.assertTrue(modelviewer.default_cache_dir().endswith("wow-modelviewer"))


class TheCacheStaysInsideItsDirectory(unittest.TestCase):
    """Alerts 8-10 (py/path-injection): no path reaches a file outside the cache."""

    def setUp(self):
        self.outer = os.path.realpath(tempfile.mkdtemp(prefix="mv-test-"))
        self.dir = os.path.join(self.outer, "cache")
        os.makedirs(self.dir)
        self.cache = DiskCache(self.dir)

    def test_valid_file_round_trips(self):
        self.cache.put("m2/1.m2", b"abc")
        self.assertEqual(self.cache.get("m2/1.m2"), b"abc")
        self.assertEqual(len(os.listdir(self.dir)), 1)

    def test_hostile_paths_are_refused_by_cache_and_store(self):
        for bad in (
            "m2/..%2f..%2fx.m2",
            "m2/../../etc/passwd",
            "/etc/passwd",
            "m2/./1.m2",
            "m2/1.m2\x00.png",
            "m2/a/../b.m2",
            "meta/item/1.json/",
        ):
            self.assertIsNone(classify(bad), bad)
            r = Store(self.cache, lambda url: (200, b"x")).serve(bad)
            self.assertEqual(r.status, 404, bad)
        self.assertEqual(os.listdir(self.dir), [])

    def test_cache_itself_refuses_a_bad_extension(self):
        self.assertIsNone(self.cache.get("m2/1.m-2"))
        with self.assertRaises(OSError):
            self.cache.put("m2/1.m-2", b"no")
        self.assertEqual(os.listdir(self.outer), ["cache"])

    def test_symlinked_cache_file_pointing_out_is_not_read(self):
        secret = os.path.join(self.outer, "secret.m2")
        with open(secret, "wb") as f:
            f.write(b"secret")
        digest = hashlib.sha256(b"m2/9.m2").hexdigest()
        os.symlink(secret, os.path.join(self.dir, digest + ".m2"))
        self.assertIsNone(self.cache.get("m2/9.m2"))


class TheEndpoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cls.server = open(os.path.join(here, "map_server.py")).read()

    def test_the_route_is_a_prefix_and_the_prefix_is_the_pages_content_path(self):
        self.assertIn('MODEL_PREFIX = "/modelviewer/"', self.server)
        self.assertIn("if path.startswith(MODEL_PREFIX):", self.server)

    def test_the_fetch_carries_a_browser_user_agent_and_a_timeout(self):
        """zamimg answers 403 to anything that does not look like a browser,
        and an upstream that hangs must become a 502 rather than a stuck
        thread per request."""
        fetch = self.server[self.server.index("def _fetch_upstream") :]
        fetch = fetch[: fetch.index("MODELS = ")]
        self.assertIn('"User-Agent": modelviewer.USER_AGENT', fetch)
        self.assertIn("timeout=modelviewer.UPSTREAM_TIMEOUT_SECONDS", fetch)
        self.assertIn("except urllib.error.HTTPError", fetch)

    def test_max_asset_bytes_is_32_mib_and_below_cache_cap(self):
        self.assertEqual(modelviewer.MAX_ASSET_BYTES, 32 * 1024 * 1024)
        self.assertLess(modelviewer.MAX_ASSET_BYTES, modelviewer.DEFAULT_CAP_BYTES)

    # test_the_cache_is_an_emptydir_on_the_pod removed here: it asserted
    # against quadseven/infra's path/to/wow/80-map.yaml,
    # which this repo does not carry (infra owns the deployment manifests).
    # An equivalent assertion should live in infra's own render-test suite
    # for that manifest instead - see the tracking issue for this split.


def _start_server(test: unittest.TestCase, handler_cls) -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop():
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    test.addCleanup(stop)
    return server.server_address[1]


@unittest.skipUnless(sandbox_caps.LOCALHOST, sandbox_caps.NO_LOCALHOST)
class TheUpstreamFetch(unittest.TestCase):
    """_fetch_upstream refuses redirects and caps response reads."""

    def test_a_302_redirect_is_refused_without_contacting_target_and_returns_502(self):
        canary_hits = []

        class CanaryHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                canary_hits.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"secret-internal")

            def log_message(self, format, *args):
                pass

        canary_port = _start_server(self, CanaryHandler)

        class RedirectUpstream(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header(
                    "Location", f"http://127.0.0.1:{canary_port}/internal-canary"
                )
                self.end_headers()

            def log_message(self, format, *args):
                pass

        upstream_port = _start_server(self, RedirectUpstream)
        app_port = _start_server(self, map_server.Handler)

        status, body = map_server._fetch_upstream(
            f"http://127.0.0.1:{upstream_port}/meta/item/1.json"
        )
        self.assertEqual((status, body), (302, b""))
        self.assertEqual(canary_hits, [])

        test_store = store(map_server._fetch_upstream)
        with (
            mock.patch.object(
                modelviewer, "UPSTREAM", f"http://127.0.0.1:{upstream_port}/"
            ),
            mock.patch.object(map_server, "MODELS", test_store),
        ):
            conn = http.client.HTTPConnection("127.0.0.1", app_port, timeout=5)
            try:
                conn.request("GET", "/modelviewer/meta/item/1.json")
                resp = conn.getresponse()
                resp.read()
            finally:
                conn.close()

        self.assertEqual(resp.status, 502)
        self.assertEqual(canary_hits, [])
        self.assertIsNone(test_store.cache.get("meta/item/1.json"))

    def test_oversized_responses_with_and_without_content_length_return_502(self):
        cap = 64

        class SizedUpstream(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                if self.path == "/meta/item/fixed.json":
                    payload = b"x" * (cap + 1)
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                elif self.path == "/meta/item/chunked.json":
                    self.send_response(200)
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    chunk = b"y" * 40
                    for _ in range(2):
                        self.wfile.write(
                            f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n"
                        )
                    self.wfile.write(b"0\r\n\r\n")
                elif self.path == "/meta/item/exact.json":
                    payload = b"z" * cap
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        upstream_port = _start_server(self, SizedUpstream)
        test_store = store(map_server._fetch_upstream)

        with (
            mock.patch.object(modelviewer, "MAX_ASSET_BYTES", cap),
            mock.patch.object(
                modelviewer, "UPSTREAM", f"http://127.0.0.1:{upstream_port}/"
            ),
        ):
            with self.assertRaises(ValueError):
                map_server._fetch_upstream(
                    f"http://127.0.0.1:{upstream_port}/meta/item/fixed.json"
                )
            with self.assertRaises(ValueError):
                map_server._fetch_upstream(
                    f"http://127.0.0.1:{upstream_port}/meta/item/chunked.json"
                )

            fixed = test_store.serve("meta/item/fixed.json")
            self.assertEqual((fixed.status, fixed.cache_control), (502, "no-store"))
            self.assertIsNone(test_store.cache.get("meta/item/fixed.json"))

            chunked = test_store.serve("meta/item/chunked.json")
            self.assertEqual((chunked.status, chunked.cache_control), (502, "no-store"))
            self.assertIsNone(test_store.cache.get("meta/item/chunked.json"))

            exact = test_store.serve("meta/item/exact.json")
            self.assertEqual((exact.status, exact.body), (200, b"z" * cap))

    def test_direct_200_and_404_responses_continue_to_work(self):
        class DirectUpstream(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/meta/item/1.json":
                    payload = b'{"ok":true}'
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        upstream_port = _start_server(self, DirectUpstream)
        test_store = store(map_server._fetch_upstream)

        with mock.patch.object(
            modelviewer, "UPSTREAM", f"http://127.0.0.1:{upstream_port}/"
        ):
            ok = test_store.serve("meta/item/1.json")
            self.assertEqual((ok.status, ok.body), (200, b'{"ok":true}'))
            missing = test_store.serve("meta/item/2.json")
            self.assertEqual(missing.status, 404)


if __name__ == "__main__":
    unittest.main()
