"""GET /api/v3/feed: one bounded, filtered page of the real chronicle.

The seam is the route. The source is the v2 chronicle handler, stood in for
here with payloads in its documented shape ({guilds, days, items}, each item
{kind, at, guild, who, text} plus place, run or a clip link where the record
has one), so the tests judge filtering, paging and honesty, not SQL the v2
suite already covers.
"""

import json
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    from apiv2 import chronicle as chronicle_read
    from apiv2._context import Context

AT = 1_700_000_000


def item(
    kind="level", at=AT, guild="Alphaguild", text="Alpha reached level 60.", **over
):
    row = {"kind": kind, "at": at, "guild": guild, "who": ["Alpha"], "text": text}
    row.update(over)
    return row


def context():
    families = SimpleNamespace(
        guilds=lambda: [
            {"name": "Alphaguild", "family": "Alpha"},
            {"name": "Betaguild", "family": "Beta"},
        ],
        families=lambda: {"Alpha": ["Alpha"], "Beta": ["Beta"]},
    )
    return Context(read=None, server=SimpleNamespace(), families=families)


def read(query, items, guilds=("Alphaguild", "Betaguild")):
    payload = {"guilds": list(guilds), "days": chronicle_read.DAYS, "items": items}
    with mock.patch.object(
        chronicle_read, "chronicle", return_value=(200, payload)
    ) as source:
        code, answer = apiv3.handle("/api/v3/feed", query, context())
    return code, answer, source


class FeedTest(unittest.TestCase):
    def test_the_route_is_served(self):
        self.assertIn("/api/v3/feed", apiv3.ROUTES)

    def test_empty_values_on_the_wire_are_invalid(self):
        from test_apiv3_now import FakeHandler

        for key in ("kind", "limit", "cursor"):
            with (
                self.subTest(key=key),
                mock.patch.object(chronicle_read, "chronicle") as source,
            ):
                handler = FakeHandler("/api/v3/feed?" + key + "=")
                handler.do_GET()
                self.assertEqual(handler.codes, [400])
                source.assert_not_called()

    def test_one_page_keeps_the_recorded_fields_and_adds_a_stable_id(self):
        rows = [
            item(
                "clear", AT, text="Alphaguild cleared a place.", place="A Place", run=7
            ),
            item(
                "first_kill",
                AT - 60,
                text="Alpha landed a first kill.",
                clip={"url": "/clips/a.mp4", "kind": "boss_kill"},
            ),
        ]
        code, answer, _ = read({}, rows)
        self.assertEqual(code, 200)
        self.assertFalse(answer["partial"])
        self.assertEqual(answer["sources"]["chronicle"]["state"], "ok")
        self.assertIn("generated_at", answer)
        first, second = answer["data"]["items"]
        self.assertEqual(first["run"], 7)
        self.assertEqual(first["place"], "A Place")
        self.assertEqual(second["clip"]["url"], "/clips/a.mp4")
        self.assertTrue(first["id"])
        again = read({}, rows)[1]["data"]["items"]
        self.assertEqual([r["id"] for r in again], [first["id"], second["id"]])

    def test_guild_and_kind_filters(self):
        rows = [
            item("level", AT),
            item("death", AT - 1, text="Alpha died in a place.", place="A Place"),
            item("death", AT - 2, guild="Betaguild", text="Beta fell."),
        ]
        code, answer, source = read({"guild": ["alphaguild"], "kind": ["death"]}, rows)
        self.assertEqual(code, 200)
        self.assertEqual(source.call_args[0][0], {"guild": ["Alphaguild"]})
        self.assertEqual(answer["data"]["guild"], "Alphaguild")
        self.assertEqual([r["kind"] for r in answer["data"]["items"]], ["death"])

    def test_the_real_chronicle_formats_the_run_on_a_scoped_read(self):
        # The v2 read transforms one completed guild run into a clear with
        # the recorded run id, place and member names. Keep that shape.
        run = {
            "id": 26,
            "guild": "Alphaguild",
            "keyword": "deadmines",
            "members": "Alpha:tank:warrior:23",
            "outcome": "cleared",
            "bosses_done": 1,
            "bosses_total": 1,
            "ended_unix": AT,
        }
        server = SimpleNamespace(achievements=SimpleNamespace(MAP_NAMES={}))
        reader = mock.Mock()
        reader.must.side_effect = [[{"guildid": 7, "name": "Alphaguild"}], [], []]
        reader.rows.return_value = []
        ctx = Context(reader, server, families=context().families)
        with mock.patch.object(
            chronicle_read.guildrun, "came_back", return_value=[run]
        ):
            code, result = apiv3.handle("/api/v3/feed", {"guild": ["alphaguild"]}, ctx)
        self.assertEqual(code, 200)
        self.assertEqual(reader.must.call_args_list[0].args[1], ("Alphaguild",))
        self.assertEqual(result["data"]["items"][0]["run"], 26)
        self.assertEqual(result["data"]["items"][0]["who"], ["Alpha"])
        self.assertEqual(result["data"]["items"][0]["kind"], "clear")

    def test_several_kinds_in_one_filter(self):
        rows = [
            item("level", AT),
            item("death", AT - 1, text="died."),
            item("run", AT - 2, text="came back.", run=3),
        ]
        _, answer, _ = read({"kind": ["level,run"]}, rows)
        self.assertEqual(answer["data"]["kinds"], ["level", "run"])
        self.assertEqual([r["kind"] for r in answer["data"]["items"]], ["level", "run"])

    def test_bad_parameters_are_refused_before_the_source(self):
        for query, code in (
            ({"kind": ["loot"]}, 400),
            ({"kind": [""]}, 400),
            ({"limit": ["0"]}, 400),
            ({"limit": [""]}, 400),
            ({"cursor": [""]}, 400),
            ({"limit": ["51"]}, 400),
            ({"limit": ["many"]}, 400),
            ({"limit": ["²"]}, 400),
            ({"limit": ["9" * 5000]}, 400),
            ({"limit": ["1", "2"]}, 400),
            ({"guild": ["Alphaguild", "Betaguild"]}, 400),
            ({"cursor": ["x", "y"]}, 400),
            ({"cursor": ["x" * 5000]}, 400),
            ({"cursor": ["not a cursor"]}, 400),
            ({"guild": ["Nowhere"]}, 404),
            ({"guild": [""]}, 404),
        ):
            with self.subTest(query=query):
                got, _, source = read(query, [item()])
                self.assertEqual(got, code)
                source.assert_not_called()

    def test_the_page_is_capped_by_default(self):
        # The default and maximum follow the existing v3 clips page.
        rows = [item(at=AT - n, text=f"line {n}.") for n in range(80)]
        _, answer, _ = read({}, rows)
        self.assertEqual(len(answer["data"]["items"]), 30)
        self.assertEqual(answer["data"]["page"]["returned"], 30)
        self.assertEqual(answer["data"]["page"]["source_items"], 80)
        self.assertTrue(answer["data"]["page"]["more_in_window"])
        self.assertTrue(answer["data"]["page"]["next_cursor"])
        _, maximum, _ = read({"limit": ["50"]}, rows)
        self.assertEqual(len(maximum["data"]["items"]), 50)

    def test_paging_repeats_and_skips_nothing_even_at_one_time(self):
        rows = [
            item(kind, AT, guild=guild, text=f"{guild} {kind}.")
            for guild in ("Alphaguild", "Betaguild")
            for kind in ("level", "death", "run")
        ] + [item(at=AT - 10, text="older.")]
        seen, cursor = [], None
        for _ in range(10):
            query = {"limit": ["2"]}
            if cursor:
                query["cursor"] = [cursor]
            _, answer, _ = read(query, rows)
            seen += [r["id"] for r in answer["data"]["items"]]
            cursor = answer["data"]["page"]["next_cursor"]
            if cursor is None:
                break
        self.assertEqual(len(seen), len(rows))
        self.assertEqual(len(set(seen)), len(rows))
        self.assertFalse(answer["data"]["page"]["more_in_window"])

    def test_matching_rows_survive_a_tie_and_a_clip_becoming_ready(self):
        # Two identical records and another run share the same second. An
        # excluded death in between consumes none of the two places.
        filters = {"guild": ["alphaguild"], "kind": ["run,level"], "limit": ["2"]}
        rows = [item(), item("death"), item(), item("run", run=4)]
        _, first, _ = read(filters, rows)
        ids = [row["id"] for row in first["data"]["items"]]
        self.assertEqual(len(ids), 2)
        cursor = first["data"]["page"]["next_cursor"]
        updated = [dict(row, clip_note="No angle.") for row in reversed(rows)]
        _, last, _ = read(
            {**filters, "kind": ["level", "run"], "cursor": [cursor]}, updated
        )
        self.assertEqual(len(last["data"]["items"]), 1)
        ids.append(last["data"]["items"][0]["id"])
        self.assertEqual(len(set(ids)), 3)
        self.assertIsNone(last["data"]["page"]["next_cursor"])
        _, whole, _ = read({**filters, "limit": ["50"]}, updated)
        self.assertEqual([row["id"] for row in whole["data"]["items"]], ids)

    def test_a_cursor_for_other_filters_is_refused(self):
        rows = [item(at=AT - n, text=f"line {n}.") for n in range(5)]
        _, answer, _ = read({"limit": ["2"], "kind": ["level"]}, rows)
        cursor = answer["data"]["page"]["next_cursor"]
        code, _, _ = read({"cursor": [cursor], "kind": ["death"]}, rows)
        self.assertEqual(code, 400)
        code, _, _ = read({"cursor": [cursor], "guild": ["Alphaguild"]}, rows)
        self.assertEqual(code, 400)

    def test_a_newer_item_does_not_move_a_cursor_page(self):
        rows = [item(at=AT - n, text=f"line {n}.") for n in range(5)]
        _, first, _ = read({"limit": ["2"]}, rows)
        cursor = first["data"]["page"]["next_cursor"]
        _, before, _ = read({"limit": ["2"], "cursor": [cursor]}, rows)
        newer = [item(at=AT + 99, text="brand new.")] + rows
        _, after, _ = read({"limit": ["2"], "cursor": [cursor]}, newer)
        self.assertEqual(
            [r["id"] for r in before["data"]["items"]],
            [r["id"] for r in after["data"]["items"]],
        )

    def test_a_long_line_still_returns_a_usable_cursor(self):
        rows = [item(text="Long " * 500), item(at=AT - 1)]
        _, first, _ = read({"limit": ["1"]}, rows)
        cursor = first["data"]["page"]["next_cursor"]
        code, tail, _ = read({"cursor": [cursor]}, rows)
        self.assertEqual(code, 200)
        self.assertEqual([r["at"] for r in tail["data"]["items"]], [AT - 1])
        self.assertEqual(read({"cursor": [cursor + "!"]}, rows)[0], 400)

    def test_a_window_at_its_cap_names_older_items_unknown(self):
        rows = [item(at=AT - n, text=f"line {n}.") for n in range(chronicle_read.LIMIT)]
        _, answer, _ = read({"kind": ["death"]}, rows)
        self.assertEqual(answer["data"]["items"], [])
        self.assertTrue(answer["data"]["page"]["source_at_limit"])
        self.assertIn("feed.older_items", answer["unknowns"])
        self.assertFalse(answer["data"]["page"]["more_in_window"])
        self.assertIsNone(answer["data"]["page"]["next_cursor"])

    def test_chronicle_links_and_notes_survive_intact(self):
        clip = {"who": "Alpha", "clip": {"url": "/clips/level.mp4", "kind": "level"}}
        rows = [item(clips=[clip]), item("first_kill", at=AT - 1, clip_note="Missed.")]
        _, answer, _ = read({}, rows)
        for expected, got in zip(rows, answer["data"]["items"], strict=True):
            self.assertEqual({k: v for k, v in got.items() if k != "id"}, expected)

    def test_a_measured_empty_window_is_empty_not_unknown(self):
        _, answer, _ = read({}, [])
        self.assertEqual(answer["data"]["items"], [])
        self.assertFalse(answer["partial"])
        self.assertNotIn("feed.older_items", answer["unknowns"])

    def test_a_failed_source_is_partial_with_null_items(self):
        with (
            self.assertLogs("apiv3.feed", level="ERROR"),
            mock.patch.object(
                chronicle_read, "chronicle", side_effect=OSError("secret words")
            ),
        ):
            code, answer = apiv3.handle("/api/v3/feed", {}, context())
        self.assertEqual(code, 200)
        self.assertTrue(answer["partial"])
        self.assertIsNone(answer["data"]["items"])
        self.assertIsNone(answer["data"]["page"]["more_in_window"])
        self.assertEqual(answer["sources"]["chronicle"]["state"], "failed")
        self.assertIn("items", answer["unknowns"])
        self.assertNotIn("secret words", json.dumps(answer))

    def test_missing_window_is_a_failed_read(self):
        code, result, _ = read({}, None)
        self.assertEqual(code, 200)
        self.assertTrue(result["partial"])
        self.assertIsNone(result["data"]["items"])
        self.assertIn("page.source_at_limit", result["unknowns"])

    def test_a_source_refusal_is_not_an_empty_feed(self):
        with (
            self.assertLogs("apiv3.feed", level="WARNING"),
            mock.patch.object(
                chronicle_read, "chronicle", return_value=(404, {"error": "x"})
            ),
        ):
            code, answer = apiv3.handle(
                "/api/v3/feed", {"guild": ["Alphaguild"]}, context()
            )
        self.assertEqual(code, 200)
        self.assertTrue(answer["partial"])
        self.assertIsNone(answer["data"]["items"])

    def test_malformed_source_rows_are_not_drawn_as_events(self):
        rows = [item(), "junk", {"kind": "level"}, item(kind="loot", text="invented.")]
        _, answer, _ = read({}, rows)
        self.assertEqual(len(answer["data"]["items"]), 1)
        self.assertTrue(answer["partial"])
        self.assertIn("feed.unreadable_items", answer["unknowns"])


if __name__ == "__main__":
    unittest.main()
