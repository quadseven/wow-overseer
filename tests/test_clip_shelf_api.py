"""GET /api/clips: the ready clips, newest first, for the shelf."""

import json
import pathlib
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules
from sandbox_caps import LOCALHOST, NO_LOCALHOST

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    from clip_fakes import FakeLedger, clip_row, fact_row, run_row, serving
    import achievements
    import map_server
    import recap


@unittest.skipUnless(LOCALHOST, NO_LOCALHOST)
class ShelfList(unittest.TestCase):
    def ask(self, rows):
        with serving(FakeLedger(rows), "") as get:
            status, _headers, body = get("/api/clips")
        return status, json.loads(body)

    def test_ready_clips_newest_first_with_kind_character_time_and_url(self):
        status, payload = self.ask(
            [
                clip_row(
                    id=1,
                    detail="Test Blade",
                    file_name="clip-1-loot.mp4",
                    event_at=datetime(2026, 11, 9, 10, 0, 0),
                ),
                clip_row(
                    id=2,
                    kind="boss_kill",
                    character="Otherchar",
                    event_key="boss_kill:7",
                    detail="Test Warden",
                    file_name="clip-2-boss_kill.mp4",
                    event_at=datetime(2026, 11, 9, 11, 30, 0),
                ),
            ]
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            payload["clips"],
            [
                {
                    "id": 2,
                    "kind": "boss_kill",
                    "character": "Otherchar",
                    "view_owner": "Otherchar",
                    "subject": "Test Warden",
                    "at": "2026-11-09T11:30:00",
                    "url": "/clips/clip-2-boss_kill.mp4",
                },
                {
                    "id": 1,
                    "kind": "loot",
                    "character": "Testchar",
                    "view_owner": "Testchar",
                    "subject": "Test Blade",
                    "at": "2026-11-09T10:00:00",
                    "url": "/clips/clip-1-loot.mp4",
                },
            ],
        )

    def test_only_ready_rows_are_listed(self):
        at = datetime(2026, 11, 9, 10, 0, 0)
        rows = [
            clip_row(id=i, state=state, file_name="clip-%d-loot.mp4" % i, event_at=at)
            for i, state in enumerate(
                [
                    "pending",
                    "cutting",
                    "ready",
                    "no_view",
                    "failed",
                    "expired",
                    "deleted",
                ],
                1,
            )
        ]
        _status, payload = self.ask(rows)
        self.assertEqual([c["id"] for c in payload["clips"]], [3])

    def test_no_clips_is_an_empty_list_with_a_line_to_say_so(self):
        status, payload = self.ask([])
        self.assertEqual(status, 200)
        self.assertEqual(payload["clips"], [])
        self.assertTrue(payload["empty"])

    def test_missed_moments_are_counted_per_day_and_never_listed(self):
        day = datetime(2026, 11, 9, 10, 0, 0)
        later = datetime(2026, 11, 10, 8, 0, 0)
        rows = [
            clip_row(id=1, file_name="clip-1-loot.mp4", event_at=day),
            clip_row(id=2, state="no_view", file_name=None, event_at=day),
            clip_row(id=3, state="failed", file_name=None, event_at=day),
            clip_row(id=4, state="no_view", file_name=None, event_at=later),
            clip_row(id=5, state="pending", file_name=None, event_at=later),
        ]
        _status, payload = self.ask(rows)
        self.assertEqual([c["id"] for c in payload["clips"]], [1])
        self.assertEqual(
            payload["missed"],
            [
                {"day": "2026-11-10", "no_view": 1, "failed": 0},
                {"day": "2026-11-09", "no_view": 1, "failed": 1},
            ],
        )

    def test_no_missed_moments_is_an_empty_list(self):
        _status, payload = self.ask([])
        self.assertEqual(payload["missed"], [])


DUNGEON_MAP, DUNGEON = sorted(achievements.MAP_NAMES.items())[0]
ZONE_AREA, ZONE = sorted(recap.zone_names(map_server.GEO.continents).items())[0]
ICONS = {777: "inv_sword_01"}


@unittest.skipUnless(LOCALHOST, NO_LOCALHOST)
class ShelfCardFacts(unittest.TestCase):
    """The loot cards' quality, icon and context, through the real shelf and
    item statements (clip_fakes returns only the columns they select)."""

    def ask(self, rows, facts, **fake):
        with (
            mock.patch.object(map_server, "ITEMS", SimpleNamespace(icons=ICONS)),
            serving(FakeLedger(rows, facts, **fake), "") as get,
        ):
            status, _headers, body = get("/api/clips")
        self.assertEqual(status, 200)
        return json.loads(body)

    def loot(self, n, hour, **over):
        return clip_row(
            id=n,
            event_key="loot:%d" % n,
            detail="Test Blade",
            file_name="clip-%d-loot.mp4" % n,
            event_at=datetime(2026, 11, 12, hour, 0, 0),
            **over,
        )

    def test_two_drops_of_one_item_are_two_cards_with_their_own_runs(self):
        rows = [
            self.loot(1, 10),
            self.loot(2, 22),
            clip_row(
                id=3,
                state="failed",
                file_name=None,
                event_key="loot:3",
                event_at=datetime(2026, 11, 12, 23, 0, 0),
            ),
            clip_row(
                id=4,
                state="no_view",
                file_name=None,
                event_key="loot:4",
                event_at=datetime(2026, 11, 12, 23, 5, 0),
            ),
        ]
        facts = [
            fact_row(
                event_id=1, map=DUNGEON_MAP, first_seen=datetime(2026, 11, 12, 10, 0)
            ),
            fact_row(
                event_id=2, map=DUNGEON_MAP, first_seen=datetime(2026, 11, 12, 22, 0)
            ),
        ]
        runs = [
            run_row(id=41, map_id=DUNGEON_MAP),
            run_row(
                id=42,
                map_id=DUNGEON_MAP,
                started_at=datetime(2026, 11, 12, 21, 0),
                ended_at=None,
            ),
        ]
        payload = self.ask(rows, facts, runs=runs)
        self.assertEqual([c["id"] for c in payload["clips"]], [2, 1])
        newest, older = payload["clips"]
        self.assertEqual("%s run 42" % DUNGEON, newest["context"])
        self.assertEqual("%s run 41" % DUNGEON, older["context"])
        for clip in payload["clips"]:
            self.assertEqual(4, clip["quality"])
            self.assertEqual(4242, clip["entry"])
            self.assertEqual("inv_sword_01", clip["icon"])
            self.assertNotIn("count", clip)
        self.assertEqual(
            [{"day": "2026-11-12", "no_view": 1, "failed": 1}], payload["missed"]
        )

    def test_drops_of_one_item_in_one_run_fold_into_one_card_with_a_count(self):
        rows = [self.loot(1, 10), self.loot(2, 10)]
        rows[1]["event_at"] = datetime(2026, 11, 12, 10, 20, 0)
        facts = [fact_row(event_id=n, map=DUNGEON_MAP, run_id=41) for n in (1, 2)]
        (card,) = self.ask(rows, facts)["clips"]
        self.assertEqual(2, card["id"])
        self.assertEqual(2, card["count"])
        self.assertEqual(
            [{"url": "/clips/clip-1-loot.mp4", "at": "2026-11-12T10:00:00"}],
            card["earlier"],
        )

    def test_drops_with_no_known_place_are_never_folded(self):
        rows = [self.loot(1, 10), self.loot(2, 11)]
        facts = [fact_row(event_id=n) for n in (1, 2)]
        clips = self.ask(rows, facts)["clips"]
        self.assertEqual(2, len(clips))
        self.assertTrue(all("context" not in c and "count" not in c for c in clips))

    def test_an_open_world_drop_names_its_zone(self):
        (card,) = self.ask([self.loot(1, 10)], [fact_row(zone=ZONE_AREA)])["clips"]
        self.assertEqual(ZONE, card["context"])

    def test_a_realm_without_the_run_table_still_gets_quality_and_icon(self):
        (card,) = self.ask(
            [self.loot(1, 10)],
            [fact_row(map=DUNGEON_MAP)],
            runs=[run_row(map_id=DUNGEON_MAP)],
            no_runs=True,
        )["clips"]
        self.assertEqual(DUNGEON, card["context"])
        self.assertEqual(4, card["quality"])
        self.assertEqual("inv_sword_01", card["icon"])

    def test_a_boss_clip_is_not_looked_up(self):
        ledger = FakeLedger(
            [
                clip_row(
                    id=5,
                    kind="boss_kill",
                    event_key="boss_kill:5",
                    detail="Test Warden",
                    file_name="clip-5-boss_kill.mp4",
                    event_at=datetime(2026, 11, 12, 10, 0, 0),
                )
            ]
        )
        with serving(ledger, "") as get:
            _status, _headers, body = get("/api/clips")
        (card,) = json.loads(body)["clips"]
        self.assertNotIn("quality", card)
        self.assertFalse(any("overseer_event" in sql for sql, _p in ledger.asked))


if __name__ == "__main__":
    unittest.main()
