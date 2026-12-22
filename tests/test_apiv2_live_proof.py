"""GET /api/v2/live-proof lists every fix with its verdict (#4453)."""

import json
import types
import unittest

import apiv2
import fixpass
import fixprobes

NOW = 2_000_000
PATH = "/api/v2/live-proof"


class Reader:
    """The request's reader, answering the two reads the endpoint makes."""

    def __init__(self, memos):
        self.memos = memos

    def must(self, _sql):
        return [{"now_at": NOW}]

    def rows(self, sql, params, what):
        assert (sql, params) == (fixpass.ROWS_SQL, (fixpass.KIND,))
        return self.memos


def get(memos):
    ctx = types.SimpleNamespace(read=Reader(memos))
    status, body = apiv2.handle(PATH, {}, ctx)
    # What is served is plain JSON.
    return status, json.loads(json.dumps(body))


def memo(pr, verdict, checked_at=NOW - 60, **more):
    value = {"pr": pr, "verdict": verdict, "checked_at": checked_at, **more}
    return {"subject": str(pr), "value": json.dumps(value), "since": NOW - 90_000.5}


class LiveProof(unittest.TestCase):
    def test_every_probe_is_listed_with_its_verdict_and_when_it_went_live(self):
        prs = [p.pr for p in fixprobes.PROBES]
        status, body = get([memo(pr, "LIVE") for pr in prs])
        self.assertEqual(status, 200)
        self.assertEqual([f["pr"] for f in body["fixes"]], sorted(prs))
        self.assertEqual(body["verdicts"], {"LIVE": len(prs)})
        self.assertEqual({f["live_since"] for f in body["fixes"]}, {NOW - 90_001})

    def test_a_no_effect_shows_its_reason_and_rows(self):
        rows = [{"id": 7, "member": "Birch", "at": NOW - 100}]
        _, body = get(
            [memo(4440, "NO EFFECT", why="2 in the last 12 hours", rows=rows)]
        )
        found = next(f for f in body["fixes"] if f["pr"] == 4440)
        self.assertEqual(found["verdict"], "NO EFFECT")
        self.assertEqual(found["why"], "2 in the last 12 hours")
        self.assertEqual(found["rows"], rows)
        self.assertEqual(found["ticket"], 4431)

    def test_with_nothing_stored_every_probe_is_unread(self):
        _, body = get([])
        self.assertEqual(body["verdicts"], {"UNREAD": len(fixprobes.PROBES)})

    def test_a_bridge_that_stopped_leaves_no_live_standing(self):
        _, body = get([memo(4440, "LIVE", checked_at=NOW - 3 * 3600)])
        found = next(f for f in body["fixes"] if f["pr"] == 4440)
        self.assertEqual(found["verdict"], "UNREAD")


if __name__ == "__main__":
    unittest.main()
