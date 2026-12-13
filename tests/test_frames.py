"""A picture of a character's own screen, and the honesty around it.

The whole point of the status field is that three different things look
identical on a panel otherwise: a bot that is genuinely standing still, a
capture that came back black, and a capture that never happened.
"""

import io
import json
import pathlib
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

import frames

with stub_modules(pymysql=PYMYSQL):
    import map_server

JPEG = b"\xff\xd8\xff" + b"body"


class WhatIsAccepted(unittest.TestCase):
    def test_a_real_jpeg_is_taken(self):
        self.assertEqual("", frames.refusal("Grug", frames.OK, JPEG, ""))

    def test_a_png_posing_as_a_frame_is_refused(self):
        """Stored happily, it renders as a broken image with nothing anywhere
        saying why - the exact silent-failure shape this file exists against."""
        png = b"\x89PNG\r\n\x1a\n" + b"body"
        self.assertIn("jpeg", frames.refusal("Grug", frames.OK, png, ""))

    def test_an_ok_with_no_frame_is_refused(self):
        self.assertIn("needs a frame", frames.refusal("Grug", frames.OK, b"", ""))

    def test_an_unknown_status_is_refused(self):
        self.assertIn("status must be", frames.refusal("Grug", "fine", JPEG, ""))

    def test_an_oversized_frame_is_refused(self):
        big = b"\xff\xd8\xff" + b"x" * frames.MAX_FRAME_BYTES
        self.assertIn("larger than", frames.refusal("Grug", frames.OK, big, ""))

    def test_the_size_cap_is_bounded_in_absolute_bytes(self):
        """Pinned to real numbers rather than to the constant, so raising it to
        something absurd is a failing test and not a silent policy change."""
        self.assertLessEqual(frames.MAX_FRAME_BYTES, 2 * 1024 * 1024)
        self.assertGreaterEqual(frames.MAX_FRAME_BYTES, 128 * 1024)

    def test_a_failure_needs_no_frame(self):
        for status in (frames.BLACK, frames.FAILED):
            self.assertEqual(
                "", frames.refusal("Grug", status, b"", "no client"), status
            )

    def test_an_overlong_reason_is_refused_rather_than_silently_cut(self):
        self.assertIn(
            "longer than", frames.refusal("Grug", frames.FAILED, b"", "x" * 500)
        )


class AFailureKeepsTheLastGoodPicture(unittest.TestCase):
    """Throwing away the only picture because the newest capture went black
    replaces something useful with nothing. Its age already stops it passing
    as live."""

    def test_black_keeps_the_frame_and_records_why(self):
        first = frames.accept(None, frames.OK, JPEG, "", 1000.0)
        then = frames.accept(first, frames.BLACK, b"", "d3d returned black", 1100.0)
        self.assertEqual(JPEG, then["jpeg"])
        self.assertEqual(frames.BLACK, then["status"])
        self.assertEqual("d3d returned black", then["detail"])

    def test_the_picture_keeps_its_own_age_not_the_failures(self):
        """Two clocks on purpose: when the PICTURE was taken, and when anything
        last tried. A viewer looking at a stale image needs the second one -
        it is the difference between 'nobody is looking' and 'we are looking
        and it is failing'."""
        first = frames.accept(None, frames.OK, JPEG, "", 1000.0)
        then = frames.accept(first, frames.FAILED, b"", "client died", 1100.0)
        got = frames.describe(then, 1150.0)
        self.assertEqual(150, got["captured_seconds_ago"])
        self.assertEqual(50, got["tried_seconds_ago"])

    def test_a_new_good_frame_replaces_the_old_one(self):
        first = frames.accept(None, frames.OK, JPEG, "", 1000.0)
        fresh = b"\xff\xd8\xff" + b"newer"
        then = frames.accept(first, frames.OK, fresh, "", 1100.0)
        self.assertEqual(fresh, then["jpeg"])
        self.assertEqual(100, frames.describe(then, 1200.0)["captured_seconds_ago"])

    def test_nothing_ever_posted_says_so_plainly(self):
        got = frames.describe(None, 1000.0)
        self.assertFalse(got["has_frame"])
        self.assertIsNone(got["status"])
        self.assertIsNone(got["captured_seconds_ago"])


class ReasonsAreReadable(unittest.TestCase):
    def test_whitespace_is_collapsed_not_rendered(self):
        self.assertEqual(
            "no client logged in", frames.clean_detail("  no   client\nlogged in  ")
        )

    def test_a_reason_is_capped(self):
        self.assertEqual(frames.MAX_DETAIL_CHARS, len(frames.clean_detail("x" * 900)))

    def test_a_non_string_reason_is_not_rendered_as_one(self):
        self.assertEqual("", frames.clean_detail(None))
        self.assertEqual("", frames.clean_detail(12))


class TheEndpointIsWired(unittest.TestCase):
    """map_server imports pymysql and index.html is a browser page, so both are
    asserted against their source."""

    @classmethod
    def setUpClass(cls):
        here = pathlib.Path(__file__).resolve().parent.parent
        cls.server = (here / "map_server.py").read_text()

    def test_both_verbs_reach_the_right_half(self):
        get = self.server[self.server.index("GET_ROUTES = {") :]
        get = get[: get.index("}")]
        post = self.server[self.server.index("POST_ROUTES = {") :]
        post = post[: post.index("}")]
        self.assertIn('"/api/frame": _frame_get', get)
        self.assertIn('"/api/frame": _frame_post', post)

    def test_the_store_is_bounded_and_not_on_disk(self):
        """History would need a cleanup job, and base64 in a TEXT column is how
        a table becomes unqueryable."""
        self.assertIn("_FRAMES: dict = {}", self.server)
        self.assertIn("_FRAMES_LOCK", self.server)
        # The name check admits any 2-12 letters, so the "one per
        # character" bound needs a ceiling of its own (test_frame_store_bound).
        self.assertIn("MAX_FRAMES = 4 * stream.MAX_CHANNELS", self.server)


class _FakeFrameHandler(map_server.Handler):
    def __init__(self, path, body=b"", ctype="image/jpeg", auth=None):
        self.path = path
        self.rfile = io.BytesIO(body)
        self.headers = {"Content-Length": str(len(body))}
        if ctype is not None:
            self.headers["Content-Type"] = ctype
        if auth is not None:
            self.headers["Authorization"] = auth
        self.sent = []

    def _send(self, code, ctype, body):
        self.sent.append((code, ctype, body))

    @property
    def code(self):
        return self.sent[-1][0]

    @property
    def payload(self):
        return json.loads(self.sent[-1][2])


class FramePostGuards(unittest.TestCase):
    def setUp(self):
        self.saved = dict(map_server._FRAMES)
        map_server._FRAMES.clear()
        self.addCleanup(self._restore)

    def _restore(self):
        map_server._FRAMES.clear()
        map_server._FRAMES.update(self.saved)

    def test_simple_and_missing_content_types_return_415_unread(self):
        bad_types = (
            "text/plain",
            "text/plain; charset=utf-8",
            "application/x-www-form-urlencoded",
            "multipart/form-data",
            "multipart/form-data; boundary=----abc",
            "",
            None,
        )
        for status in (frames.OK, frames.BLACK, frames.FAILED):
            for ctype in bad_types:
                with self.subTest(status=status, ctype=ctype):
                    body = JPEG if status == frames.OK else b"probe"
                    handler = _FakeFrameHandler(
                        f"/api/frame?name=Grug&status={status}&detail=csrf-probe",
                        body=body,
                        ctype=ctype,
                    )
                    handler.do_POST()
                    self.assertEqual(handler.code, 415)
                    self.assertEqual(
                        handler.payload,
                        {"error": "send image/jpeg or application/json"},
                    )
                    self.assertEqual(handler.rfile.tell(), 0)
                    self.assertEqual(map_server._FRAMES, {})

    def test_ok_requires_image_jpeg_and_refuses_application_json(self):
        handler = _FakeFrameHandler(
            "/api/frame?name=Grug&status=ok",
            body=JPEG,
            ctype="application/json",
        )
        handler.do_POST()
        self.assertEqual(handler.code, 415)
        self.assertEqual(handler.rfile.tell(), 0)
        self.assertEqual(map_server._FRAMES, {})

    def test_non_simple_content_types_are_accepted(self):
        cases = (
            (frames.OK, JPEG, "image/jpeg"),
            (frames.OK, JPEG, "IMAGE/JPEG; charset=binary"),
            (frames.BLACK, b"", "image/jpeg"),
            (frames.BLACK, b"", "application/json"),
            (frames.FAILED, b"", "application/json; charset=utf-8"),
            (frames.FAILED, b"", "image/jpeg"),
        )
        for status, body, ctype in cases:
            with self.subTest(status=status, ctype=ctype):
                map_server._FRAMES.clear()
                handler = _FakeFrameHandler(
                    f"/api/frame?name=Grug&status={status}&detail=note",
                    body=body,
                    ctype=ctype,
                )
                handler.do_POST()
                self.assertEqual(handler.code, 200)
                self.assertIn("Grug", map_server._FRAMES)
                self.assertEqual(map_server._FRAMES["Grug"]["status"], status)

    def test_optional_frame_token_refuses_missing_or_wrong_bearer_unread(self):
        bad_auths = (
            None,
            "",
            "Bearer",
            "Bearer ",
            "Bearer wrong-token",
            "Basic frame-secret",
            "frame-secret",
        )
        with mock.patch.object(map_server, "_FRAME_TOKEN", "frame-secret"):
            for auth in bad_auths:
                with self.subTest(auth=auth):
                    handler = _FakeFrameHandler(
                        "/api/frame?name=Grug&status=ok",
                        body=JPEG,
                        ctype="image/jpeg",
                        auth=auth,
                    )
                    handler.do_POST()
                    self.assertEqual(handler.code, 401)
                    self.assertEqual(handler.rfile.tell(), 0)
                    self.assertEqual(map_server._FRAMES, {})

    def test_optional_frame_token_accepts_matching_bearer(self):
        with mock.patch.object(map_server, "_FRAME_TOKEN", "frame-secret"):
            for auth in ("Bearer frame-secret", "bearer frame-secret"):
                with self.subTest(auth=auth):
                    map_server._FRAMES.clear()
                    handler = _FakeFrameHandler(
                        "/api/frame?name=Grug&status=ok",
                        body=JPEG,
                        ctype="image/jpeg",
                        auth=auth,
                    )
                    handler.do_POST()
                    self.assertEqual(handler.code, 200)
                    self.assertIn("Grug", map_server._FRAMES)
