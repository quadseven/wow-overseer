"""The planned restart announcement: the site's entry, the bridge's one line.

#2366 box 3, site half. The acceptance pinned here is the lead's six points
(board, 2026-12-31T13:38:19Z): the entry takes the same caller check as the
site's other machine entries; the text is built from a fixed reason list and
the two times only, never the caller's free words; times carry a zone, until
is after from, and the window is bounded; a window is said once across a
repeat send and a bridge restart; a window already over is never announced.

Expected values are hand-worked from the ticket's own window example
(2026-12-31, a 14:20-14:35 UTC bridge ship), not from the code under test.
"""

import ast
import asyncio
import io
import json
import logging
import pathlib
import sys
import time
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
with stub_modules(pymysql=PYMYSQL):
    import map_server
    import restartnotice

HERE = pathlib.Path(__file__).resolve().parent.parent

# Hand-worked unix seconds for the worked example (stdlib datetime, UTC):
# 2026-12-31T13:00:00Z, 14:20:00Z, 14:35:00Z, 23:50:00Z and 2027-01-01T00:10:00Z.
NOW = 1798722000
FROM_TS = 1798726800
UNTIL_TS = 1798727700
LATE_FROM_TS = 1798761000
LATE_UNTIL_TS = 1798762200

BODY = {
    "reason": "bridge ship",
    "from": "2026-12-31T14:20:00Z",
    "until": "2026-12-31T14:35:00Z",
}
NOTICE = {"reason": "bridge ship", "from": FROM_TS, "until": UNTIL_TS}
LINE = (
    "Planned restart (bridge ship): the site may be unreachable from "
    "14:20 to 14:35 UTC on 2026-12-31 (15 minutes). It comes back on its own."
)
LATE_LINE = (
    "Planned restart (worldserver roll): the site may be unreachable "
    "from 2026-12-31 23:50 to 2027-01-01 00:10 UTC (20 minutes). "
    "It comes back on its own."
)


class Parse(unittest.TestCase):
    def test_the_worked_example_is_taken(self):
        notice, why = restartnotice.parse(BODY, NOW)
        self.assertEqual(why, "")
        self.assertEqual(notice, NOTICE)

    def test_a_reason_outside_the_list_is_refused(self):
        # Point 2: the caller picks a reason, never writes the announcement.
        for reason in ("free words of the caller", "", "Bridge Ship", None):
            with self.subTest(reason=reason):
                body = dict(BODY, reason=reason)
                notice, why = restartnotice.parse(body, NOW)
                self.assertIsNone(notice)
                self.assertTrue(why)

    def test_every_reason_in_the_list_is_taken(self):
        for reason in restartnotice.REASONS:
            with self.subTest(reason=reason):
                notice, why = restartnotice.parse(dict(BODY, reason=reason), NOW)
                self.assertEqual(why, "")
                self.assertEqual(notice["reason"], reason)

    def test_a_time_without_a_zone_is_refused(self):
        # Point 3: times carry a zone.
        for key in ("from", "until"):
            with self.subTest(key=key):
                body = dict(BODY)
                body[key] = body[key].rstrip("Z")
                notice, why = restartnotice.parse(body, NOW)
                self.assertIsNone(notice)
                self.assertTrue(why)

    def test_a_time_that_is_not_a_time_is_refused(self):
        for value in ("soon", 1798726800, None, True):
            with self.subTest(value=value):
                notice, why = restartnotice.parse(dict(BODY, **{"from": value}), NOW)
                self.assertIsNone(notice)
                self.assertTrue(why)

    def test_an_offset_zone_is_taken_as_utc(self):
        body = {
            "reason": "bridge ship",
            "from": "2026-12-31T16:20:00+02:00",
            "until": "2026-12-31T16:35:00+02:00",
        }
        notice, why = restartnotice.parse(body, NOW)
        self.assertEqual(why, "")
        self.assertEqual(notice, NOTICE)

    def test_until_must_be_after_from(self):
        for until in ("2026-12-31T14:20:00Z", "2026-12-31T14:19:00Z"):
            with self.subTest(until=until):
                notice, why = restartnotice.parse(dict(BODY, until=until), NOW)
                self.assertIsNone(notice)
                self.assertTrue(why)

    def test_a_window_already_over_is_refused(self):
        # Point 5: nothing is stored for a window in the past.
        notice, why = restartnotice.parse(BODY, UNTIL_TS)
        self.assertIsNone(notice)
        self.assertTrue(why)

    def test_a_window_already_started_is_refused(self):
        notice, why = restartnotice.parse(BODY, FROM_TS + 60)
        self.assertIsNone(notice)
        self.assertTrue(why)

    def test_from_more_than_a_few_hours_ahead_is_refused(self):
        # NOW + MAX_AHEAD_SECONDS = 1798743600 = 2026-12-31T19:00:00Z, hand-worked.
        body = {
            "reason": "bridge ship",
            "from": "2026-12-31T19:00:01Z",
            "until": "2026-12-31T19:10:01Z",
        }
        notice, why = restartnotice.parse(body, NOW)
        self.assertIsNone(notice)
        self.assertTrue(why)

    def test_a_window_longer_than_a_few_hours_is_refused(self):
        body = {
            "reason": "bridge ship",
            "from": "2026-12-31T14:20:00Z",
            "until": "2026-12-31T20:20:01Z",
        }
        notice, why = restartnotice.parse(body, NOW)
        self.assertIsNone(notice)
        self.assertTrue(why)

    def test_the_bounds_themselves_are_taken(self):
        ahead = restartnotice.MAX_AHEAD_SECONDS
        window = restartnotice.MAX_WINDOW_SECONDS
        start = NOW + ahead
        body = {
            "reason": "maintenance",
            "from": _iso(start),
            "until": _iso(start + window),
        }
        notice, why = restartnotice.parse(body, NOW)
        self.assertEqual(why, "")
        self.assertEqual(
            notice, {"reason": "maintenance", "from": start, "until": start + window}
        )

    def test_extra_words_of_the_caller_are_not_kept(self):
        notice, why = restartnotice.parse(dict(BODY, message="say anything"), NOW)
        self.assertEqual(why, "")
        self.assertEqual(notice, NOTICE)

    def test_a_body_that_is_not_a_dict_is_refused(self):
        for body in (None, [], "restart"):
            with self.subTest(body=body):
                notice, why = restartnotice.parse(body, NOW)
                self.assertIsNone(notice)
                self.assertTrue(why)


def _iso(ts):
    """ISO 8601 UTC for a unix second, by the stdlib (not the code under test)."""
    import datetime

    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()


class Line(unittest.TestCase):
    def test_the_worked_example_line(self):
        self.assertEqual(restartnotice.line(NOTICE), LINE)

    def test_a_window_over_midnight_names_both_dates(self):
        notice = {
            "reason": "worldserver roll",
            "from": LATE_FROM_TS,
            "until": LATE_UNTIL_TS,
        }
        self.assertEqual(restartnotice.line(notice), LATE_LINE)

    def test_the_line_carries_only_the_reason_and_the_times(self):
        notice = dict(NOTICE, message="free words")
        self.assertEqual(restartnotice.line(notice), LINE)


class Once(unittest.TestCase):
    def test_the_same_window_has_one_subject(self):
        self.assertEqual(
            restartnotice.subject(NOTICE), restartnotice.subject(dict(NOTICE))
        )
        other = dict(NOTICE, until=UNTIL_TS + 60)
        self.assertNotEqual(restartnotice.subject(NOTICE), restartnotice.subject(other))

    def test_an_unposted_window_is_said(self):
        memo = {restartnotice.subject(NOTICE): (restartnotice.value(NOTICE), NOW)}
        got = restartnotice.actions(memo, NOW)
        self.assertEqual(got, [(restartnotice.subject(NOTICE), NOTICE, True)])

    def test_a_posted_window_is_not_said_again(self):
        # Point 4: a bridge that restarts in between reads the posted flag.
        value = restartnotice.posted(restartnotice.value(NOTICE))
        memo = {restartnotice.subject(NOTICE): (value, NOW)}
        self.assertEqual(restartnotice.actions(memo, NOW), [])

    def test_a_window_already_over_is_marked_without_a_word(self):
        # Point 5: the bridge never announces a window that has passed.
        memo = {restartnotice.subject(NOTICE): (restartnotice.value(NOTICE), NOW)}
        got = restartnotice.actions(memo, UNTIL_TS)
        self.assertEqual(got, [(restartnotice.subject(NOTICE), NOTICE, False)])

    def test_a_malformed_row_is_marked_without_a_word(self):
        memo = {"junk|1|2": ({"posted": False, "junk": 1}, NOW)}
        got = restartnotice.actions(memo, NOW)
        self.assertEqual(got, [("junk|1|2", None, False)])

    def test_posted_flips_the_flag_and_keeps_the_window(self):
        value = restartnotice.value(NOTICE)
        self.assertFalse(value["posted"])
        marked = restartnotice.posted(value)
        self.assertTrue(marked["posted"])
        self.assertEqual(marked["reason"], NOTICE["reason"])
        self.assertEqual(marked["from"], FROM_TS)
        self.assertEqual(marked["until"], UNTIL_TS)

    def test_the_row_lives_an_hour_past_the_window(self):
        self.assertEqual(
            restartnotice.expires(NOTICE), UNTIL_TS + restartnotice.KEEP_AFTER_SECONDS
        )


class FakeCursor:
    def __init__(self, log, fail=False):
        self.log = log
        self.fail = fail

    def execute(self, sql, params=()):
        if self.fail:
            raise PYMYSQL.err.MySQLError("world unreachable")
        self.log.append((sql, params))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConn:
    def __init__(self, log, fail=False):
        self.log = log
        self.fail = fail

    def cursor(self):
        return FakeCursor(self.log, self.fail)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeHandler(map_server.Handler):
    """A Handler with the socket amputated, as test_operator_gate does."""

    def __init__(self, body=None, ctype="application/json"):
        raw = json.dumps(body).encode() if body is not None else b""
        self.path = "/api/restart-notice"
        self.rfile = io.BytesIO(raw)
        self.headers = {"Content-Length": str(len(raw)), "Content-Type": ctype}
        self.timeout = 5
        self.sent = []

    def _send(self, code, ctype, body):
        self.sent.append((code, ctype, body))


class Route(unittest.TestCase):
    def setUp(self):
        self.log = []
        patcher = mock.patch.object(map_server, "_connect", lambda: FakeConn(self.log))
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, body=None, ctype="application/json", fail=False):
        if fail:
            with mock.patch.object(
                map_server, "_connect", lambda: FakeConn(self.log, fail=True)
            ):
                h = FakeHandler(body, ctype)
                h.do_POST()
                return h.sent[-1]
        h = FakeHandler(body, ctype)
        h.do_POST()
        return h.sent[-1]

    def test_it_is_a_post_route_and_not_an_operator_route(self):
        self.assertIs(
            map_server.Handler.POST_ROUTES["/api/restart-notice"],
            map_server.Handler._restart_notice_post,
        )
        self.assertNotIn("/api/restart-notice", map_server.OPERATOR_ROUTES)

    def test_the_worked_example_is_stored_once(self):
        code, _, body = self.post(BODY)
        self.assertEqual(code, 200)
        self.assertEqual(len(self.log), 1)
        sql, params = self.log[0]
        self.assertIn("INSERT IGNORE", sql)
        kind, subject, value, since, expires = params
        self.assertEqual(kind, restartnotice.KIND)
        self.assertEqual(subject, restartnotice.subject(NOTICE))
        self.assertEqual(json.loads(value), restartnotice.value(NOTICE))
        self.assertEqual(expires, UNTIL_TS + restartnotice.KEEP_AFTER_SECONDS)
        self.assertAlmostEqual(since, time.time(), delta=5)
        self.assertEqual(json.loads(body)["line"], LINE)

    def test_a_simple_content_type_is_refused_and_stores_nothing(self):
        # Point 1: the same caller check as the site's other machine entries
        # (_read_json_body takes application/json only).
        code, _, _ = self.post(BODY, ctype="text/plain")
        self.assertEqual(code, 415)
        self.assertEqual(self.log, [])

    def test_a_refused_window_stores_nothing(self):
        # Points 2, 3 and 5: each refusal is a 400 with a reason, no row.
        cases = [
            dict(BODY, reason="free words"),
            dict(BODY, **{"from": "2026-12-31T14:20:00"}),
            dict(BODY, until="2026-12-31T14:19:00Z"),
        ]
        for body in cases:
            with self.subTest(body=body):
                self.log.clear()
                code, _, raw = self.post(body)
                self.assertEqual(code, 400)
                self.assertTrue(json.loads(raw)["error"])
                self.assertEqual(self.log, [])

    def test_a_world_unreachable_is_a_503(self):
        code, _, _ = self.post(BODY, fail=True)
        self.assertEqual(code, 503)


class FakeChannel:
    def __init__(self, fail=False):
        self.said = []
        self.fail = fail

    async def send(self, text):
        if self.fail:
            raise RuntimeError("gateway down")
        self.said.append(text)


def _pass_once():
    """The bridge's _restart_notice_once, loaded in isolation as
    test_bridge_memos loads its adapters: bridge.py imports discord at
    module level, which the stdlib suite does not install."""
    source = (HERE / "bridge.py").read_text(encoding="utf-8")
    node = next(
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "_restart_notice_once"
    )
    ns = {
        "restartnotice": restartnotice,
        "asyncio": asyncio,
        "log": logging.getLogger("test_restart_notice"),
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source
    return ns["_restart_notice_once"]


class BridgePass(unittest.TestCase):
    def run_once(self, memo, channel, now=NOW):
        said_upserts = []
        ns_self = types.SimpleNamespace(_rhythm_channel=lambda: channel)
        once = _pass_once()
        with mock.patch.dict(
            once.__globals__,
            {
                "_memo_read": lambda kind: memo,
                "_memo_upsert": lambda *args: said_upserts.append(args),
                "time": types.SimpleNamespace(time=lambda: now),
            },
        ):
            asyncio.run(once(ns_self))
        return said_upserts

    def test_an_unposted_window_is_said_once_and_marked(self):
        subject = restartnotice.subject(NOTICE)
        memo = {subject: (restartnotice.value(NOTICE), NOW)}
        channel = FakeChannel()
        upserts = self.run_once(memo, channel)
        self.assertEqual(channel.said, [LINE])
        self.assertEqual(len(upserts), 1)
        kind, got_subject, value, since, expires = upserts[0]
        self.assertEqual(kind, restartnotice.KIND)
        self.assertEqual(got_subject, subject)
        self.assertTrue(value["posted"])
        self.assertEqual(expires, UNTIL_TS + restartnotice.KEEP_AFTER_SECONDS)

    def test_a_posted_window_is_not_said_again(self):
        subject = restartnotice.subject(NOTICE)
        value = restartnotice.posted(restartnotice.value(NOTICE))
        channel = FakeChannel()
        upserts = self.run_once({subject: (value, NOW)}, channel)
        self.assertEqual(channel.said, [])
        self.assertEqual(upserts, [])

    def test_a_window_already_over_is_marked_without_a_word(self):
        subject = restartnotice.subject(NOTICE)
        memo = {subject: (restartnotice.value(NOTICE), NOW)}
        channel = FakeChannel()
        upserts = self.run_once(memo, channel, now=UNTIL_TS)
        self.assertEqual(channel.said, [])
        self.assertEqual(len(upserts), 1)
        self.assertTrue(upserts[0][2]["posted"])

    def test_a_failed_send_leaves_the_row_unposted(self):
        subject = restartnotice.subject(NOTICE)
        memo = {subject: (restartnotice.value(NOTICE), NOW)}
        channel = FakeChannel(fail=True)
        upserts = self.run_once(memo, channel)
        self.assertEqual(channel.said, [])
        self.assertEqual(upserts, [])

    def test_a_malformed_row_is_marked_without_a_word(self):
        channel = FakeChannel()
        upserts = self.run_once({"junk|1|2": ({"posted": False}, NOW)}, channel)
        self.assertEqual(channel.said, [])
        self.assertEqual(len(upserts), 1)
        self.assertTrue(upserts[0][2]["posted"])


if __name__ == "__main__":
    unittest.main()
