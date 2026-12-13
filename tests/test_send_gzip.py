"""Handler._send gzips a large JSON answer for a caller that accepts it (#2051),
and the quest wire drops the columns the page never reads."""

import gzip
import io
import json
import pathlib
import sys
import unittest

from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import map_server
    import questcatalogue as qc
    from apiv2 import quests as v2quests
    from apiv2 import series as v2series


class Wire(map_server.Handler):
    """A Handler with the socket amputated: records headers and body."""

    def __init__(self, headers=None, command="GET"):
        self.headers = headers or {}
        self.command = command
        self.sent_headers = {}
        self.status = None
        self.wfile = io.BytesIO()

    def send_response(self, code, message=None):
        self.status = code

    def send_header(self, key, value):
        self.sent_headers[key] = value

    def end_headers(self):
        pass


BIG = json.dumps(
    {"rows": [{"id": i, "name": "row %d" % i} for i in range(800)]}
).encode()
SMALL = b'{"ok": true}'


def send(body, ctype="application/json", headers=None, command="GET"):
    handler = Wire(headers, command)
    handler._send(200, ctype, body)
    return handler


class GzipOnTheWire(unittest.TestCase):
    def test_a_big_json_answer_round_trips_through_gzip(self):
        got = send(BIG, headers={"Accept-Encoding": "gzip, deflate"})
        self.assertEqual(got.sent_headers["Content-Encoding"], "gzip")
        sent = got.wfile.getvalue()
        self.assertEqual(gzip.decompress(sent), BIG)
        self.assertEqual(got.sent_headers["Content-Length"], str(len(sent)))
        self.assertLess(len(sent), len(BIG) // 2)

    def test_no_header_means_no_gzip(self):
        got = send(BIG)
        self.assertNotIn("Content-Encoding", got.sent_headers)
        self.assertEqual(got.wfile.getvalue(), BIG)
        self.assertEqual(got.sent_headers["Content-Length"], str(len(BIG)))

    def test_json_always_varies_on_accept_encoding(self):
        for headers in ({}, {"Accept-Encoding": "gzip"}):
            self.assertEqual(
                send(BIG, headers=headers).sent_headers["Vary"], "Accept-Encoding"
            )
            self.assertEqual(
                send(SMALL, headers=headers).sent_headers["Vary"], "Accept-Encoding"
            )

    def test_gzip_refused_with_q_zero(self):
        got = send(BIG, headers={"Accept-Encoding": "gzip;q=0"})
        self.assertNotIn("Content-Encoding", got.sent_headers)

    def test_gzip_refused_after_another_coding(self):
        got = send(BIG, headers={"Accept-Encoding": "deflate, gzip;q=0"})
        self.assertNotIn("Content-Encoding", got.sent_headers)

    def test_a_wildcard_alone_is_not_taken_as_gzip(self):
        # Not honoured on purpose: the plain body is always a valid answer.
        got = send(BIG, headers={"Accept-Encoding": "*"})
        self.assertNotIn("Content-Encoding", got.sent_headers)
        self.assertEqual(got.wfile.getvalue(), BIG)

    def test_the_coding_name_is_case_blind(self):
        got = send(BIG, headers={"Accept-Encoding": "GZIP"})
        self.assertEqual(got.sent_headers.get("Content-Encoding"), "gzip")

    def test_a_malformed_weight_is_not_a_server_error(self):
        got = send(BIG, headers={"Accept-Encoding": "gzip;q=abc"})
        self.assertEqual(got.status, 200)

    def test_a_small_answer_is_not_compressed(self):
        got = send(SMALL, headers={"Accept-Encoding": "gzip"})
        self.assertNotIn("Content-Encoding", got.sent_headers)
        self.assertEqual(got.wfile.getvalue(), SMALL)

    def test_a_picture_is_never_compressed(self):
        jpeg = b"\xff\xd8" + b"\x00" * 10000
        got = send(jpeg, ctype="image/jpeg", headers={"Accept-Encoding": "gzip"})
        self.assertNotIn("Content-Encoding", got.sent_headers)
        self.assertNotIn("Vary", got.sent_headers)
        self.assertEqual(got.wfile.getvalue(), jpeg)

    def test_the_frame_route_sends_its_jpeg_as_it_is(self):
        jpeg = b"\xff\xd8" + b"\x00" * 10000
        handler = Wire({"Accept-Encoding": "gzip"})
        handler.path = "/api/frame?name=Odo"
        map_server._FRAMES["Odo"] = {"jpeg": jpeg}
        try:
            handler._frame_get({"name": ["Odo"]})
        finally:
            map_server._FRAMES.pop("Odo", None)
        self.assertNotIn("Content-Encoding", handler.sent_headers)
        self.assertEqual(handler.wfile.getvalue(), jpeg)

    def test_the_two_forms_have_different_tags_and_each_revalidates(self):
        plain = send(BIG).sent_headers["ETag"]
        packed = send(BIG, headers={"Accept-Encoding": "gzip"}).sent_headers["ETag"]
        self.assertNotEqual(plain, packed)
        again = send(BIG, headers={"Accept-Encoding": "gzip", "If-None-Match": packed})
        self.assertEqual(again.status, 304)
        self.assertEqual(again.wfile.getvalue(), b"")


class SemanticEtagAndGzipCache(unittest.TestCase):
    def setUp(self):
        map_server._GZIP_JSON_KEPT.clear()
        self.addCleanup(map_server._GZIP_JSON_KEPT.clear)

    def _big_payload(self, **extra):
        data = {"rows": [{"id": i, "name": f"row {i}"} for i in range(400)]}
        data.update(extra)
        return json.dumps(data).encode()

    def test_clock_only_fields_share_weak_etag_304_and_gzip_cache(self):
        for field, v1, v2 in (
            ("freshest_seconds", 9, 10),
            ("checked_at", 1700000000, 1700000005),
            ("now", 1700000000, 1700000005),
            ("uptime_seconds", 99, 105),
            ("when_seconds", 40, 45),
            ("generated_at", "2026-11-08T17:39:16", "2026-11-08T17:39:21"),
        ):
            with self.subTest(field=field):
                map_server._GZIP_JSON_KEPT.clear()
                body1 = self._big_payload(**{field: v1})
                body2 = self._big_payload(**{field: v2})

                with mock.patch.object(
                    map_server.gzip, "compress", wraps=map_server.gzip.compress
                ) as compress:
                    first = send(body1, headers={"Accept-Encoding": "gzip"})
                    tag1 = first.sent_headers["ETag"]
                    self.assertTrue(tag1.startswith('W/"'))
                    self.assertTrue(tag1.endswith('-gz"'))
                    self.assertEqual(compress.call_count, 1)

                    # Warm client gets 304 without calling gzip.compress.
                    warm = send(
                        body2,
                        headers={"Accept-Encoding": "gzip", "If-None-Match": tag1},
                    )
                    self.assertEqual(warm.status, 304)
                    self.assertEqual(warm.sent_headers["ETag"], tag1)
                    self.assertEqual(warm.wfile.getvalue(), b"")
                    self.assertEqual(compress.call_count, 1)

                    # RFC 9110 weak comparison also matches strong form and lists.
                    strong_form = tag1[2:]
                    warm_strong = send(
                        body2,
                        headers={
                            "Accept-Encoding": "gzip",
                            "If-None-Match": f'"other", {strong_form}',
                        },
                    )
                    self.assertEqual(warm_strong.status, 304)

                    # Cold client after clock-only rebuild reuses _GZIP_JSON_KEPT.
                    cold = send(body2, headers={"Accept-Encoding": "gzip"})
                    self.assertEqual(cold.status, 200)
                    self.assertEqual(cold.sent_headers["ETag"], tag1)
                    self.assertEqual(cold.wfile.getvalue(), first.wfile.getvalue())
                    self.assertEqual(compress.call_count, 1)

    def test_plain_and_gzip_weak_etags_stay_distinct(self):
        body1 = self._big_payload(freshest_seconds=3)
        body2 = self._big_payload(freshest_seconds=8)
        plain = send(body1).sent_headers["ETag"]
        packed = send(body1, headers={"Accept-Encoding": "gzip"}).sent_headers["ETag"]
        self.assertTrue(plain.startswith('W/"'))
        self.assertTrue(packed.startswith('W/"'))
        self.assertNotEqual(plain, packed)
        # Plain tag must not match gzipped representation.
        mismatch = send(
            body2, headers={"Accept-Encoding": "gzip", "If-None-Match": plain}
        )
        self.assertEqual(mismatch.status, 200)
        # Matching plain tag revalidates plain representation.
        matched = send(body2, headers={"If-None-Match": plain})
        self.assertEqual(matched.status, 304)

    def test_real_data_change_and_non_clock_now_bust_etag(self):
        # Real data change produces new ETag and 200.
        body1 = self._big_payload(checked_at=100, count=1)
        body2 = self._big_payload(checked_at=105, count=2)
        tag1 = send(body1, headers={"Accept-Encoding": "gzip"}).sent_headers["ETag"]
        resp = send(body2, headers={"Accept-Encoding": "gzip", "If-None-Match": tag1})
        self.assertEqual(resp.status, 200)
        self.assertNotEqual(resp.sent_headers["ETag"], tag1)

        # Top-level string `now` and nested object `now` are NOT clock fields.
        s1 = json.dumps({"now": "Questing in Barrens", "where": "Barrens"}).encode()
        s2 = json.dumps({"now": "At the level cap", "where": "Barrens"}).encode()
        self.assertNotEqual(
            send(s1).sent_headers["ETag"], send(s2).sent_headers["ETag"]
        )

        n1 = json.dumps({"slots": [{"now": {"entry": 100, "gain": 5}}]}).encode()
        n2 = json.dumps({"slots": [{"now": {"entry": 101, "gain": 8}}]}).encode()
        self.assertNotEqual(
            send(n1).sent_headers["ETag"], send(n2).sent_headers["ETag"]
        )

    def test_series_rolling_timestamps_share_weak_etag_until_data_changes(self):
        table = {lvl: 1000 * lvl for lvl in range(1, 61)}
        char = {"guid": 1, "name": "Hero1", "level": 20, "xp": 0}
        events = [
            {"guid": 1, "old_level": 19, "new_level": 20, "at": 1700000000 - 36000}
        ]
        # Member series at t0 vs t0 + 5
        m1 = json.dumps(
            v2series.member_series(char, events, table, 1700000000)
        ).encode()
        m2 = json.dumps(
            v2series.member_series(char, events, table, 1700000005)
        ).encode()
        m_tag = send(m1).sent_headers["ETag"]
        self.assertTrue(m_tag.startswith('W/"'))
        m_reval = send(m2, headers={"If-None-Match": m_tag})
        self.assertEqual(m_reval.status, 304)

        # Member level change busts the ETag.
        char_up = dict(char, level=21)
        m3 = json.dumps(
            v2series.member_series(char_up, events, table, 1700000005)
        ).encode()
        self.assertEqual(send(m3, headers={"If-None-Match": m_tag}).status, 200)

        # Guild series at t0 vs t0 + 5
        chars = [char, {"guid": 2, "name": "Hero2", "level": 22, "xp": 0}]
        g_events = events + [
            {"guid": 2, "old_level": 21, "new_level": 22, "at": 1700000000 - 18000}
        ]
        g1 = json.dumps(
            v2series.guild_series("Cave", chars, g_events, table, 1700000000)
        ).encode()
        g2 = json.dumps(
            v2series.guild_series("Cave", chars, g_events, table, 1700000005)
        ).encode()
        g_tag = send(g1).sent_headers["ETag"]
        self.assertTrue(g_tag.startswith('W/"'))
        self.assertEqual(send(g2, headers={"If-None-Match": g_tag}).status, 304)

    def test_strip_volatile_json_preserves_ordinary_values_unchanged(self):
        ordinary_obj = {
            "now": "Questing in Barrens | c | r",
            "title": "<b>Elwynn & Westfall</b> |cffff0000note|r",
            "uptime_label": "uptime_seconds=42, checked_at=100",
            "items": [
                {"id": 1, "now": 12345, "text": "plain | pipe & <brackets>"},
                ["nested", "a|b", 7, True, None],
            ],
        }
        cleaned_obj, changed_obj = map_server._strip_volatile_json(ordinary_obj)
        self.assertFalse(changed_obj)
        self.assertEqual(cleaned_obj, ordinary_obj)

        ordinary_list = [
            "plain text | x",
            {"label": "ok", "now": {"entry": 100}},
            [1, 2, "<tag>"],
        ]
        cleaned_list, changed_list = map_server._strip_volatile_json(ordinary_list)
        self.assertFalse(changed_list)
        self.assertEqual(cleaned_list, ordinary_list)

        ordinary_str = 'ordinary text | a | b <tag> & "quotes" generated_at'
        cleaned_str, changed_str = map_server._strip_volatile_json(ordinary_str)
        self.assertFalse(changed_str)
        self.assertEqual(cleaned_str, ordinary_str)


class TheQuestWire(unittest.TestCase):
    def test_the_columns_the_page_never_reads_are_not_sent(self):
        row = {
            "quest": 7,
            "title": "Q",
            "level": 12,
            "min_level": 10,
            "sort": 12,
            "races": 1101,
            "classes": 8,
            "follows": 6,
        }
        (q,) = qc.build(
            [row], [{"quest": 7, "role": r, "map_id": 0} for r in ("start", "end")]
        )
        payload = v2quests.build_quest(q, [])
        self.assertEqual(
            sorted(payload["quest"]),
            sorted(
                [
                    "id",
                    "title",
                    "level",
                    "min_level",
                    "zone",
                    "zone_name",
                    "faction",
                    "status",
                    "attempts",
                    "ticket",
                ]
            ),
        )
        listed = v2quests.build_quests([q], [])["quests"][0]
        for gone in ("races", "classes", "follows"):
            self.assertNotIn(gone, listed)
