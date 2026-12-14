"""Every response tells the browser not to leak the page's address.

WHY THIS SUITE EXISTS. The site can be mounted under an unguessable path, and
that path is the whole access control: whoever holds the link can open the
site. Two things would quietly give the link away. A link followed from the
page sends the page's address as a referrer, and a crawler that finds the link
once indexes it. So every response says `Referrer-Policy: no-referrer` and
`X-Robots-Tag: noindex, nofollow`, whatever kind of response it is: a page,
JSON, an error, or a 304.
"""

from html.parser import HTMLParser
import io
import pathlib
import sys
import unittest

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

with stub_modules(pymysql=PYMYSQL):
    import basepath
    import map_server


class FakeSocketHandler(map_server.Handler):
    """The real Handler with the socket replaced by a buffer."""

    def __init__(self, if_none_match=""):
        self.wfile = io.BytesIO()
        self.rfile = io.BytesIO()
        self.request_version = "HTTP/1.1"
        self.requestline = "GET / HTTP/1.1"
        self.command = "GET"
        self.client_address = ("127.0.0.1", 0)
        self.close_connection = True
        self.headers = {"If-None-Match": if_none_match} if if_none_match else {}

    def log_message(self, *args):
        return None


class FakeReadOnlySocketHandler(map_server.ReadOnlyHandler):
    """The real ReadOnlyHandler with the socket replaced by a buffer."""

    def __init__(self, command="GET", if_none_match=""):
        self.wfile = io.BytesIO()
        self.rfile = io.BytesIO()
        self.request_version = "HTTP/1.1"
        self.requestline = f"{command} / HTTP/1.1"
        self.command = command
        self.client_address = ("127.0.0.1", 0)
        self.close_connection = True
        self.headers = {"If-None-Match": if_none_match} if if_none_match else {}

    def log_message(self, *args):
        return None


class _ScriptTagParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_head = False
        self.in_script = False
        self.current = None
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "head":
            self.in_head = True
        elif tag == "script":
            self.in_script = True
            self.current = {
                "attrs": {k.lower(): ("" if v is None else v) for k, v in attrs},
                "in_head": self.in_head,
                "body": "",
            }

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "head":
            self.in_head = False
        elif tag == "script" and self.in_script:
            self.scripts.append(self.current)
            self.current = None
            self.in_script = False

    def handle_data(self, data):
        if self.in_script and self.current is not None:
            self.current["body"] += data


def headers_of(raw: bytes) -> dict:
    head = raw.split(b"\r\n\r\n", 1)[0].decode("latin-1")
    lines = head.split("\r\n")[1:]
    return {k.lower(): v.strip() for k, v in (ln.split(":", 1) for ln in lines)}


def header_counts(raw: bytes) -> dict[str, int]:
    head = raw.split(b"\r\n\r\n", 1)[0].decode("latin-1")
    counts: dict[str, int] = {}
    for line in head.split("\r\n")[1:]:
        name = line.split(":", 1)[0].strip().lower()
        counts[name] = counts.get(name, 0) + 1
    return counts


def parse_csp(policy: str) -> dict[str, list[str]]:
    directives: dict[str, list[str]] = {}
    for part in policy.split(";"):
        tokens = part.strip().split()
        if tokens:
            directives[tokens[0].lower()] = tokens[1:]
    return directives


class PrivacyHeadersTest(unittest.TestCase):
    def assert_private(self, raw: bytes):
        got = headers_of(raw)
        counts = header_counts(raw)
        self.assertEqual(got.get("referrer-policy"), "no-referrer")
        self.assertEqual(got.get("x-robots-tag"), "noindex, nofollow")
        self.assertEqual(got.get("x-content-type-options"), "nosniff")
        self.assertEqual(got.get("x-frame-options"), "DENY")
        csp = got.get("content-security-policy", "")
        self.assertTrue(csp)
        directives = parse_csp(csp)
        self.assertEqual(directives.get("default-src"), ["'self'"])
        self.assertEqual(directives.get("script-src"), ["'self'"])
        self.assertNotIn("'unsafe-inline'", directives.get("script-src", []))
        self.assertNotIn("'unsafe-eval'", directives.get("script-src", []))
        self.assertEqual(directives.get("object-src"), ["'none'"])
        self.assertEqual(directives.get("base-uri"), ["'self'"])
        self.assertEqual(directives.get("frame-ancestors"), ["'none'"])
        for header_name in (
            "referrer-policy",
            "x-robots-tag",
            "x-content-type-options",
            "x-frame-options",
            "content-security-policy",
        ):
            self.assertEqual(counts.get(header_name), 1, header_name)

    def test_the_policy_is_named_in_one_place(self):
        self.assertIn(("Referrer-Policy", "no-referrer"), basepath.PRIVACY_HEADERS)
        self.assertIn(("X-Robots-Tag", "noindex, nofollow"), basepath.PRIVACY_HEADERS)
        self.assertIn(("X-Content-Type-Options", "nosniff"), basepath.SECURITY_HEADERS)
        self.assertIn(("X-Frame-Options", "DENY"), basepath.SECURITY_HEADERS)
        self.assertIn(
            ("Content-Security-Policy", basepath.CONTENT_SECURITY_POLICY),
            basepath.SECURITY_HEADERS,
        )

    def test_a_page_carries_them(self):
        h = FakeSocketHandler()
        h._send(200, "text/html; charset=utf-8", b"<html></html>")
        self.assert_private(h.wfile.getvalue())

    def test_a_json_answer_carries_them(self):
        h = FakeSocketHandler()
        h._send(200, "application/json", b'{"a": 1}')
        self.assert_private(h.wfile.getvalue())

    def test_an_error_carries_them(self):
        for code in (404, 500, 503):
            with self.subTest(code=code):
                h = FakeSocketHandler()
                h._send(code, "application/json", b'{"error": "x"}')
                self.assert_private(h.wfile.getvalue())

    def test_a_not_modified_answer_carries_them(self):
        first = FakeSocketHandler()
        first._send(200, "application/json", b'{"a": 1}')
        etag = headers_of(first.wfile.getvalue())["etag"]
        again = FakeSocketHandler(if_none_match=etag)
        again._send(200, "application/json", b'{"a": 1}')
        raw = again.wfile.getvalue()
        self.assertTrue(b" 304 " in raw.split(b"\r\n", 1)[0], raw[:40])
        self.assert_private(raw)

    def test_the_stock_error_page_carries_them(self):
        h = FakeSocketHandler()
        h.send_error(400, "bad request")
        self.assert_private(h.wfile.getvalue())

    def test_readonly_handler_carries_them_once(self):
        h = FakeReadOnlySocketHandler()
        h._send(200, "text/html; charset=utf-8", b"<html></html>")
        self.assert_private(h.wfile.getvalue())

        refused = FakeReadOnlySocketHandler(command="POST")
        refused._send(
            405,
            "text/plain",
            b"read-only port: GET only",
            extra_headers=(("Allow", "GET"), ("Connection", "close")),
        )
        self.assert_private(refused.wfile.getvalue())

    def test_each_header_is_sent_once(self):
        h = FakeSocketHandler()
        h._send(200, "application/json", b"{}")
        raw = h.wfile.getvalue().split(b"\r\n\r\n", 1)[0].lower()
        for header_name in (
            b"referrer-policy:",
            b"x-robots-tag:",
            b"x-content-type-options:",
            b"x-frame-options:",
            b"content-security-policy:",
        ):
            self.assertEqual(raw.count(header_name), 1, header_name)

    def test_index_html_has_no_inline_script_and_loads_theme_sync_in_head(self):
        parser = _ScriptTagParser()
        parser.feed((HERE / "index.html").read_text(encoding="utf-8"))
        self.assertTrue(parser.scripts)
        for script in parser.scripts:
            self.assertEqual(script["body"].strip(), "", script)
            self.assertTrue(script["attrs"].get("src"), script)
        theme_scripts = [
            s
            for s in parser.scripts
            if s["attrs"].get("src", "").endswith("/theme-init.js")
        ]
        self.assertEqual(len(theme_scripts), 1)
        theme = theme_scripts[0]
        self.assertTrue(theme["in_head"])
        self.assertNotIn("async", theme["attrs"])
        self.assertNotIn("defer", theme["attrs"])
        self.assertNotEqual(theme["attrs"].get("type"), "module")


if __name__ == "__main__":
    unittest.main()
