"""The planned restart announcement: the site's entry, the bridge's one line.

#2366 box 3, site half. The acceptance pinned here is the lead's six points
(board, 2026-12-31T13:38:19Z), the lead's rate limit (board, 13:49:09Z: ten
minutes between new windows, six stored in 24 hours, a repeat a quiet yes)
and the reviewer's four mends (board, 13:49:44Z: the real channel alone, one
message across a failed mark, rows kept 24 hours from their own storing, and
the entry's openness said plainly in its docstring).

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
DAY = 24 * 3600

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


def _iso(ts):
    """ISO 8601 UTC for a unix second, by the stdlib (not the code under test)."""
    import datetime

    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()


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

    def test_a_window_that_truncates_to_nothing_is_refused_at_the_door(self):
        # Fractional seconds inside one whole second (14:20:00.4 -> .7) pass a
        # raw end > start check, but the stored whole seconds would be equal,
        # so the bridge would call the row malformed and mark it posted without
        # a word — the announcement quietly never said. Judge the whole seconds
        # that are stored and refuse it at the door with an actionable reason.
        body = {
            "reason": "bridge ship",
            "from": "2026-12-31T14:20:00.4Z",
            "until": "2026-12-31T14:20:00.7Z",
        }
        notice, why = restartnotice.parse(body, NOW)
        self.assertIsNone(notice)
        self.assertTrue(why)

    def test_a_fractional_window_over_whole_seconds_is_taken_as_those_seconds(self):
        # A valid window sent with fractional seconds keeps its whole seconds:
        # 14:20:00.4 -> 14:35:00.7 stores the worked example's 14:20 -> 14:35.
        body = {
            "reason": "bridge ship",
            "from": "2026-12-31T14:20:00.4Z",
            "until": "2026-12-31T14:35:00.7Z",
        }
        notice, why = restartnotice.parse(body, NOW)
        self.assertEqual(why, "")
        self.assertEqual(notice, NOTICE)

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


class Expires(unittest.TestCase):
    def test_a_row_lives_24_hours_from_its_storing(self):
        # Mend 3: stored + 24h is later than until + 1h for any window the
        # entry takes, so the limit can be read from the rows themselves.
        self.assertEqual(restartnotice.expires(NOTICE, NOW), NOW + DAY)

    def test_the_later_of_the_two_wins(self):
        far = {"reason": "maintenance", "from": NOW, "until": NOW + 100000}
        self.assertEqual(restartnotice.expires(far, NOW), NOW + 100000 + 3600)


class Limit(unittest.TestCase):
    """The lead's limit: ten minutes between new windows, six in 24 hours,
    a repeat of a stored window a quiet yes. `stored` is {subject: since}."""

    def six(self):
        return {"w%d" % i: NOW - 3600 - i for i in range(6)}

    def test_a_new_window_after_a_quiet_hour_is_taken(self):
        stored = {"last": NOW - 3600}
        self.assertEqual(restartnotice.limit_refusal(stored, "new", NOW), "")

    def test_a_seventh_within_24_hours_is_refused(self):
        # Mend 3: the six windows are long over, but their rows are still
        # stored, so the count can still be read from them.
        self.assertTrue(restartnotice.limit_refusal(self.six(), "new", NOW))

    def test_a_new_window_within_ten_minutes_is_refused(self):
        stored = {"last": NOW - 599}
        self.assertTrue(restartnotice.limit_refusal(stored, "new", NOW))

    def test_ten_minutes_exactly_is_taken(self):
        stored = {"last": NOW - 600}
        self.assertEqual(restartnotice.limit_refusal(stored, "new", NOW), "")

    def test_rows_older_than_a_day_do_not_count(self):
        stored = {"w%d" % i: NOW - DAY - 60 - i for i in range(6)}
        self.assertEqual(restartnotice.limit_refusal(stored, "new", NOW), "")

    def test_the_same_window_again_is_a_quiet_yes_even_at_the_limit(self):
        stored = self.six()
        stored["same"] = NOW - 60
        self.assertEqual(restartnotice.limit_refusal(stored, "same", NOW), "")

    def test_no_rows_is_taken(self):
        self.assertEqual(restartnotice.limit_refusal({}, "new", NOW), "")


class FakeCursor:
    def __init__(self, log, rows, fail=False):
        self.log = log
        self.rows = rows
        self.fail = fail
        self._selected = []

    def execute(self, sql, params=()):
        if self.fail:
            raise PYMYSQL.err.MySQLError("world unreachable")
        self.log.append((sql, params))
        if sql.lstrip().upper().startswith("SELECT"):
            self._selected = self.rows

    def fetchall(self):
        return self._selected

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConn:
    def __init__(self, log, rows=None, fail=False):
        self.log = log
        self.rows = rows or []
        self.fail = fail

    def cursor(self):
        return FakeCursor(self.log, self.rows, self.fail)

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
        self.rows = []
        patcher = mock.patch.object(
            map_server, "_connect", lambda: FakeConn(self.log, self.rows)
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        # The worked example is a fixed window (14:20-14:35Z); freeze the route's
        # clock to NOW (13:00Z, before it) so the entry judges the same window
        # whenever the suite runs, not only while that window is still future.
        clock = mock.patch.object(map_server.time, "time", lambda: NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def post(self, body=None, ctype="application/json", fail=False):
        if fail:
            with mock.patch.object(
                map_server, "_connect", lambda: FakeConn(self.log, self.rows, fail=True)
            ):
                h = FakeHandler(body, ctype)
                h.do_POST()
                return h.sent[-1]
        h = FakeHandler(body, ctype)
        h.do_POST()
        return h.sent[-1]

    def inserts(self):
        return [(sql, p) for sql, p in self.log if "INSERT" in sql]

    def test_it_is_a_post_route_and_not_an_operator_route(self):
        self.assertIs(
            map_server.Handler.POST_ROUTES["/api/restart-notice"],
            map_server.Handler._restart_notice_post,
        )
        self.assertNotIn("/api/restart-notice", map_server.OPERATOR_ROUTES)

    def test_the_worked_example_is_stored_once(self):
        code, _, body = self.post(BODY)
        self.assertEqual(code, 200)
        self.assertEqual(len(self.inserts()), 1)
        sql, params = self.inserts()[0]
        self.assertIn("INSERT IGNORE", sql)
        kind, subject, value, since, expires = params
        self.assertEqual(kind, restartnotice.KIND)
        self.assertEqual(subject, restartnotice.subject(NOTICE))
        self.assertEqual(json.loads(value), restartnotice.value(NOTICE))
        self.assertAlmostEqual(since, time.time(), delta=5)
        self.assertAlmostEqual(expires, since + DAY, delta=5)
        self.assertEqual(json.loads(body)["line"], LINE)

    def test_a_simple_content_type_is_refused_and_stores_nothing(self):
        # The body-form check (_read_json_body takes application/json only).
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

    def test_a_new_window_within_ten_minutes_is_a_429(self):
        # The lead's limit: a window stored less than ten minutes ago holds
        # a new one back, with a reason and nothing stored.
        self.rows = [{"subject": "last", "since": time.time() - 60}]
        code, _, raw = self.post(BODY)
        self.assertEqual(code, 429)
        self.assertTrue(json.loads(raw)["error"])
        self.assertEqual(self.inserts(), [])

    def test_a_seventh_window_in_a_day_is_a_429(self):
        now = time.time()
        self.rows = [{"subject": "w%d" % i, "since": now - 3600 - i} for i in range(6)]
        code, _, raw = self.post(BODY)
        self.assertEqual(code, 429)
        self.assertTrue(json.loads(raw)["error"])
        self.assertEqual(self.inserts(), [])

    def test_the_same_window_again_is_a_quiet_200_at_the_limit(self):
        now = time.time()
        subject = restartnotice.subject(NOTICE)
        self.rows = [{"subject": "w%d" % i, "since": now - 3600 - i} for i in range(6)]
        self.rows.append({"subject": subject, "since": now - 60})
        code, _, _ = self.post(BODY)
        self.assertEqual(code, 200)
        # INSERT IGNORE runs and keeps the stored row's posted flag.
        self.assertEqual(len(self.inserts()), 1)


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
        "pymysql": PYMYSQL,
        "OVERSEER_CHANNEL_ID": "123",
        "log": logging.getLogger("test_restart_notice"),
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source
    return ns["_restart_notice_once"]


class BridgePass(unittest.TestCase):
    def setUp(self):
        self.upserts = []
        self.fail_marks = 0
        self.db_down = False
        self.channel = FakeChannel()
        self.me = types.SimpleNamespace(get_channel=lambda cid: self.channel)
        self.once = _pass_once()

    def memo(self, value=None, since=NOW):
        value = restartnotice.value(NOTICE) if value is None else value
        return {restartnotice.subject(NOTICE): (value, since)}

    def run_once(self, memo, now=NOW, channel=None):
        if channel is not None:
            self.channel = channel
            self.me.get_channel = lambda cid: self.channel

        def read(kind, *, strict=False):
            # The real _memo_read: a failed read raises when strict, else
            # logs and returns an empty dict.
            if self.db_down:
                if strict:
                    raise PYMYSQL.err.MySQLError("read failed")
                return {}
            return memo

        def upsert(*args, **kwargs):
            if self.fail_marks > 0:
                self.fail_marks -= 1
                raise PYMYSQL.err.MySQLError("write failed")
            self.upserts.append((args, kwargs))

        with mock.patch.dict(
            self.once.__globals__,
            {
                "_memo_read": read,
                "_memo_upsert": upsert,
                "time": types.SimpleNamespace(time=lambda: now),
            },
        ):
            try:
                asyncio.run(self.once(self.me))
            except PYMYSQL.err.MySQLError:
                # A strict read that fails raises out of the pass; the loop
                # catches it and retries next cycle without touching `said`.
                pass

    def test_an_unposted_window_is_said_once_and_marked(self):
        self.run_once(self.memo())
        self.assertEqual(self.channel.said, [LINE])
        self.assertEqual(len(self.upserts), 1)
        args, kwargs = self.upserts[0]
        kind, subject, value, since, expires = args
        self.assertEqual(kind, restartnotice.KIND)
        self.assertEqual(subject, restartnotice.subject(NOTICE))
        self.assertTrue(value["posted"])
        # Mend 3: the row keeps its own storing time, lives 24 hours from it.
        self.assertEqual(since, NOW)
        self.assertEqual(expires, NOW + DAY)
        self.assertTrue(kwargs.get("strict"))

    def test_a_posted_window_is_not_said_again(self):
        value = restartnotice.posted(restartnotice.value(NOTICE))
        self.run_once(self.memo(value))
        self.assertEqual(self.channel.said, [])
        self.assertEqual(self.upserts, [])

    def test_a_window_already_over_is_marked_without_a_word(self):
        self.run_once(self.memo(), now=UNTIL_TS)
        self.assertEqual(self.channel.said, [])
        self.assertEqual(len(self.upserts), 1)
        self.assertTrue(self.upserts[0][0][2]["posted"])
        self.assertEqual(self.upserts[0][0][3], NOW)

    def test_a_failed_send_leaves_the_row_unposted_and_tries_again(self):
        memo = self.memo()
        self.run_once(memo, channel=FakeChannel(fail=True))
        self.assertEqual(self.upserts, [])
        good = FakeChannel()
        self.run_once(memo, channel=good)
        self.assertEqual(good.said, [LINE])
        self.assertEqual(len(self.upserts), 1)

    def test_a_malformed_row_is_marked_without_a_word(self):
        self.run_once({"junk|1|2": ({"posted": False}, NOW)})
        self.assertEqual(self.channel.said, [])
        self.assertEqual(len(self.upserts), 1)
        self.assertTrue(self.upserts[0][0][2]["posted"])

    def test_no_channel_leaves_the_row_unposted_until_it_returns(self):
        # Mend 1: the log fallback is not a channel; the row waits unsaid
        # and unmarked, and is said once the real channel is there again.
        memo = self.memo()
        self.me.get_channel = lambda cid: None
        self.run_once(memo)
        self.assertEqual(self.channel.said, [])
        self.assertEqual(self.upserts, [])
        self.me.get_channel = lambda cid: self.channel
        self.run_once(memo)
        self.assertEqual(self.channel.said, [LINE])
        self.assertEqual(len(self.upserts), 1)

    def test_a_failed_mark_never_says_the_window_twice(self):
        # Mend 2: the mark write fails twice; one message goes out, and the
        # mark is tried again on every pass until it lands.
        memo = self.memo()
        self.fail_marks = 2
        self.run_once(memo)
        self.run_once(memo)
        self.run_once(memo)
        self.assertEqual(self.channel.said, [LINE])
        self.assertEqual(len(self.upserts), 1)

    def test_a_failed_read_does_not_forget_what_was_said(self):
        # Mend 6: the window is said, its mark fails, then a read fails. A
        # non-strict read returns an empty dict and wipes the in-process said
        # set, so the still-unposted row is said a second time when the read
        # recovers. A strict read raises instead, the loop retries, and the
        # window stays said once.
        memo = self.memo()
        self.fail_marks = 1
        self.run_once(memo)
        self.assertEqual(self.channel.said, [LINE])
        self.db_down = True
        self.run_once(memo)
        self.db_down = False
        self.run_once(memo)
        self.assertEqual(self.channel.said, [LINE])


if __name__ == "__main__":
    unittest.main()
