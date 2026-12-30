"""GET /api/v3/chat: one bounded raw scan, truncation said honestly.

The seams are the existing chat module's public scoped scan and the v3
route over it. The fake reader answers the grouped rows the one SELECT
names, newest recorded line id first, so a page filled with addon
traffic can be told from a quiet window. Every line here is synthetic.
"""

import base64
import datetime
import gzip
import json
import logging
import pathlib
import sys
import types
import unittest

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    import families
    from apiv2 import chat as seam

FAMILIES = families.Families(
    families.MemoryStore(
        {"Grug": ["Grug", "Og"], "Zug": ["Zug", "Oz"]},
        {"Cave": ["Grug", "Og", "Bonk"], "Bonkers": ["Zug", "Oz"]},
    ),
    fallback=lambda: [],
)
T0 = datetime.datetime(2026, 12, 1, 12, 0, 0)


def setUpModule():
    logging.getLogger("apiv3.chat").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.chat").disabled = False


def row(ident, who="Og", channel="party", text=None):
    return {
        "line_id": ident,
        "sender_name": who,
        "channel": channel,
        "text": f"synthetic line {ident}" if text is None else text,
        "created_at": T0 + datetime.timedelta(seconds=ident),
    }


def addon(ident, **over):
    return row(ident, text="MBOT\tPING", **over)


class Reader:
    """The grouped utterances the SELECT names: one channel, recorded
    line ids below the HAVING bound when there is one, newest first, at
    most the LIMIT the caller bound."""

    def __init__(self, rows=(), error=None):
        self.rows_held = list(rows)
        self.error = error
        self.asked = []

    def rows(self, sql, params, what=None):
        self.asked.append((sql, params))
        if self.error is not None:
            raise self.error
        held = [r for r in self.rows_held if r["channel"] == params[0]]
        if params[-2] is not None:
            held = [r for r in held if r["line_id"] < params[-2]]
        held.sort(key=lambda r: r["line_id"], reverse=True)
        return [dict(r) for r in held[: params[-1]]]


def context(reader):
    return types.SimpleNamespace(
        read=reader, families=FAMILIES, server=types.SimpleNamespace()
    )


def get(reader, **query):
    asked = {key: [str(value)] for key, value in query.items()}
    return apiv3.handle("/api/v3/chat", asked, context(reader))


def party(reader, **query):
    return get(reader, channel="party", family="Grug", **query)


class ThePublicScan(unittest.TestCase):
    def test_addon_traffic_filling_a_page_is_not_a_quiet_window(self):
        reader = Reader([row(1), addon(2), addon(3), addon(4)])
        ctx = context(reader)
        scope = seam.scope_for(ctx, "party", "grug")
        held = seam.scan(ctx, scope, hours=24, scan_limit=3)
        self.assertEqual(held["lines"], [])
        self.assertEqual(held["raw_scanned"], 3)
        self.assertEqual(held["addon_dropped"], 3)
        self.assertTrue(held["older_raw_rows"])
        self.assertEqual(held["oldest_line_id"], 2)
        # One row past the scan cap is what measured the older row.
        self.assertEqual(reader.asked[0][1][-1], 4)

    def test_a_quiet_window_says_nothing_older_remains(self):
        reader = Reader([row(1), addon(2)])
        ctx = context(reader)
        scope = seam.scope_for(ctx, "party", "Grug")
        held = seam.scan(ctx, scope, hours=24, scan_limit=3)
        self.assertEqual([line["id"] for line in held["lines"]], [1])
        self.assertEqual(held["raw_scanned"], 2)
        self.assertEqual(held["addon_dropped"], 1)
        self.assertFalse(held["older_raw_rows"])

    def test_exactly_a_full_scan_with_nothing_past_it_is_not_truncated(self):
        reader = Reader([row(1), row(2), row(3)])
        ctx = context(reader)
        scope = seam.scope_for(ctx, "party", "Grug")
        held = seam.scan(ctx, scope, hours=24, scan_limit=3)
        self.assertEqual(held["raw_scanned"], 3)
        self.assertFalse(held["older_raw_rows"])

    def test_before_bounds_the_grouped_line_id_not_a_listener_row(self):
        reader = Reader([row(1), row(2), row(3)])
        ctx = context(reader)
        scope = seam.scope_for(ctx, "party", "Grug")
        seam.scan(ctx, scope, hours=24, scan_limit=3, before=3)
        sql, params = reader.asked[0]
        self.assertIn("GROUP BY sender_name, channel, text, created_at", sql)
        self.assertIn("HAVING (%s IS NULL OR MAX(id) < %s)", sql)
        self.assertEqual(params[-2:], (3, 4))

    def test_guild_scope_keeps_speaker_guid_and_listener_rules(self):
        reader = Reader([row(1, channel="guild")])
        ctx = context(reader)
        scope = seam.scope_for(ctx, "guild", "cave")
        seam.scan(ctx, scope, hours=24, scan_limit=3)
        sql, params = reader.asked[0]
        self.assertIn("sender_guid IN", sql)
        self.assertIn("heard_by IN", sql)
        self.assertEqual(list(params[:3]), ["guild", "Cave", "Cave"])


class TheChatPage(unittest.TestCase):
    def test_one_envelope_page_says_scanned_dropped_and_remaining(self):
        reader = Reader([row(1), row(2), addon(3), row(4), row(5)])
        code, body = party(reader, limit=3)
        self.assertEqual(code, 200)
        self.assertFalse(body["partial"])
        self.assertEqual(body["sources"]["chat"]["state"], "ok")
        self.assertTrue(body["generated_at"])
        self.assertTrue(body["version"])
        data = body["data"]
        self.assertEqual([line["id"] for line in data["lines"]], [5, 4])
        self.assertEqual(data["channel"], "party")
        self.assertEqual(data["family"], "Grug")
        self.assertEqual(data["page"]["limit"], 3)
        self.assertEqual(data["page"]["returned"], 2)
        self.assertEqual(data["page"]["raw_scanned"], 3)
        self.assertEqual(data["page"]["addon_dropped"], 1)
        self.assertTrue(data["page"]["older_raw_rows"])
        self.assertTrue(data["page"]["next_cursor"])
        self.assertIn("lines.membership_at_line_time", body["unknowns"])
        self.assertEqual(len(reader.asked), 1)

    def test_paging_an_unchanged_window_repeats_and_skips_nothing(self):
        rows = [addon(i) if i % 3 == 0 else row(i) for i in range(1, 14)]
        reader = Reader(rows)
        seen, cursor = [], None
        for _ in range(10):
            query = {"limit": 4}
            if cursor:
                query["cursor"] = cursor
            code, body = party(reader, **query)
            self.assertEqual(code, 200)
            seen += [line["id"] for line in body["data"]["lines"]]
            cursor = body["data"]["page"]["next_cursor"]
            if cursor is None:
                self.assertFalse(body["data"]["page"]["older_raw_rows"])
                break
        else:
            self.fail("paging never ended")
        self.assertEqual(seen, [i for i in range(13, 0, -1) if i % 3])

    def test_a_newer_line_moves_no_page_already_being_read(self):
        reader = Reader([row(i) for i in range(1, 8)])
        _c, first = party(reader, limit=3)
        reader.rows_held.append(row(99))
        _c, second = party(reader, limit=3, cursor=first["data"]["page"]["next_cursor"])
        self.assertEqual([line["id"] for line in second["data"]["lines"]], [4, 3, 2])

    def test_a_cursor_is_refused_for_another_channel_scope_or_window(self):
        reader = Reader([row(i) for i in range(1, 8)])
        _c, first = party(reader, limit=3)
        cursor = first["data"]["page"]["next_cursor"]
        asked = len(reader.asked)
        refusals = [
            {"channel": "say", "family": "Grug", "cursor": cursor},
            {"channel": "party", "family": "Zug", "cursor": cursor},
            {"channel": "party", "family": "Grug", "hours": 12, "cursor": cursor},
            {"channel": "guild", "guild": "Cave", "cursor": cursor},
        ]
        for query in refusals:
            self.assertEqual(get(reader, **query)[0], 400, query)
        self.assertEqual(len(reader.asked), asked, "a refused cursor reads nothing")

    def test_closed_channels_and_bad_bounds_are_refused_before_any_read(self):
        reader = Reader([row(1)])
        for channel in ("officer", "whisper", "yell", "channel", ""):
            code, _b = get(reader, channel=channel, family="Grug")
            self.assertEqual(code, 400, channel)
        for query in (
            {"limit": 0},
            {"limit": seam.MAX_LIMIT + 1},
            {"limit": "x"},
            {"hours": 0},
            {"hours": seam.MAX_HOURS + 1},
            {"hours": "x"},
            {"cursor": "not-a-cursor"},
            {"cursor": "e30"},
        ):
            self.assertEqual(party(reader, **query)[0], 400, query)
        self.assertEqual(reader.asked, [])

    def test_bad_bounded_integers_are_400_never_a_raise(self):
        # #4186: a superscript passes str.isdigit and then raises in
        # int(), and a 5000 digit spelling raises the integer string
        # conversion limit, so both escaped the route as a failed read.
        reader = Reader([row(1)])
        bad = (
            "\u00b2",  # superscript two
            "\u0662",  # Arabic-Indic two
            "\uff11",  # fullwidth one
            "9" * 5000,
            "0" * 5000 + "1",
            "1" * 19,
            "",
            "+1",
            "-1",
            " 1",
            "1.0",
        )
        for name in ("limit", "hours"):
            for value in bad:
                code, _b = party(reader, **{name: value})
                self.assertEqual(code, 400, (name, value[:20], len(value)))
        self.assertEqual(reader.asked, [], "a refused bound reads nothing")
        code, body = party(reader, limit="0003")
        self.assertEqual(code, 200)
        self.assertEqual(body["data"]["page"]["limit"], 3)

    def test_a_repeated_recognized_parameter_is_refused(self):
        reader = Reader([row(1)])
        base = {"channel": ["party"], "family": ["Grug"]}
        repeated = [
            {**base, "channel": ["party", "say"]},
            {**base, "family": ["Grug", "Zug"]},
            {"channel": ["guild"], "guild": ["Cave", "Bonkers"]},
            {**base, "limit": ["1", "200"]},
            {**base, "hours": ["1", "24"]},
            {**base, "cursor": ["one", "two"]},
        ]
        for query in repeated:
            code, _b = apiv3.handle("/api/v3/chat", query, context(reader))
            self.assertEqual(code, 400, query)
        self.assertEqual(reader.asked, [], "a repeated parameter reads nothing")
        code, _b = apiv3.handle(
            "/api/v3/chat", {**base, "unknown": ["a", "b"]}, context(reader)
        )
        self.assertEqual(code, 200, "an unknown parameter stays ignored")

    def test_a_cursor_line_id_wider_than_a_row_id_is_refused(self):
        reader = Reader([row(1)])
        held = {
            "v": 1,
            "channel": "party",
            "kind": "family",
            "name": "Grug",
            "hours": 24,
            "before": 10**30,
        }
        raw = json.dumps(held).encode()
        cursor = base64.urlsafe_b64encode(raw).decode().rstrip("=")
        self.assertEqual(party(reader, cursor=cursor)[0], 400)
        self.assertEqual(reader.asked, [])

    def test_unknown_or_missing_scope_is_refused_before_any_read(self):
        reader = Reader([row(1)])
        self.assertEqual(get(reader, channel="party", family="Nope")[0], 404)
        self.assertEqual(get(reader, channel="guild", guild="Nope")[0], 404)
        self.assertEqual(get(reader, channel="party")[0], 400)
        self.assertEqual(get(reader, channel="guild")[0], 400)
        self.assertEqual(reader.asked, [])

    def test_guild_page_carries_its_scope_and_only_the_line(self):
        reader = Reader(
            [row(2, channel="guild", text="nice |cff00ff00|Hitem:1:0|h[Club]|h|r")]
        )
        code, body = get(reader, channel="guild", guild="cave")
        self.assertEqual(code, 200)
        self.assertEqual(body["data"]["guild"], "Cave")
        self.assertNotIn("family", body["data"])
        line = body["data"]["lines"][0]
        self.assertEqual(set(line), {"id", "speaker", "channel", "text", "at"})
        self.assertEqual(line["text"], "nice [Club]")

    def test_a_failed_source_is_null_lines_never_a_quiet_window(self):
        reader = Reader(error=RuntimeError("synthetic secret words"))
        code, body = party(reader, limit=3)
        self.assertEqual(code, 200)
        self.assertTrue(body["partial"])
        self.assertEqual(body["sources"]["chat"]["state"], "failed")
        self.assertIsNone(body["data"]["lines"])
        self.assertIsNone(body["data"]["page"]["raw_scanned"])
        self.assertIsNone(body["data"]["page"]["addon_dropped"])
        self.assertIsNone(body["data"]["page"]["older_raw_rows"])
        self.assertIn("lines", body["unknowns"])
        self.assertNotIn("synthetic secret", json.dumps(body))

    def test_an_unreadable_row_fails_the_source_rather_than_drawing_it(self):
        bad = row(2)
        bad["line_id"] = "two"
        code, body = party(Reader([row(1), bad]))
        self.assertEqual(code, 200)
        self.assertIsNone(body["data"]["lines"])
        self.assertTrue(body["partial"])

    def test_a_measured_empty_window_is_empty_not_unknown(self):
        code, body = party(Reader([]))
        self.assertEqual(code, 200)
        self.assertEqual(body["data"]["lines"], [])
        self.assertEqual(body["data"]["page"]["raw_scanned"], 0)
        self.assertFalse(body["data"]["page"]["older_raw_rows"])
        self.assertIsNone(body["data"]["page"]["next_cursor"])
        self.assertNotIn("lines", body["unknowns"])

    def test_measured_synthetic_payload(self):
        rows = [addon(i) if i % 4 == 0 else row(i) for i in range(1, 401)]
        reader = Reader(rows)
        _c, body = party(reader)
        raw = json.dumps(body, separators=(",", ":")).encode()
        print(
            f"v3 chat fixture: {len(raw)} json bytes, "
            f"{len(gzip.compress(raw, mtime=0))} gzip bytes, "
            f"{len(reader.asked)} source read"
        )
        self.assertEqual(body["data"]["page"]["raw_scanned"], seam.DEFAULT_LIMIT)
        self.assertLess(len(raw), 20000)

    def test_api_document_lists_the_route(self):
        doc = (HERE / "docs" / "API.md").read_text()
        section = doc.split("## `GET /api/v3/chat`")[1].split("## ")[0]
        for key in ("channel", "family", "guild", "limit", "hours", "cursor"):
            self.assertIn("`" + key + "`", section)


if __name__ == "__main__":
    unittest.main()
