"""The Runs preview at #/next/runs: one v3 read per list tab or detail.

The shell keeps its own reads. Fixtures are synthetic and follow
apiv3/runs.py: the server decides every verdict and null is not measured.
"""

import json
import pathlib
import re
import time
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
NOW = int(time.time())


def run(run_id=7, **over):
    row = {
        "id": run_id,
        "guild": "Alphaguild",
        "place": "Test Deep",
        "keyword": "testdeep",
        "band": "55-60",
        "state": "inside",
        "live": True,
        "party": [{"name": "Alpha", "seat": "tank", "class": "Warrior", "level": 60}],
        "bosses_done": 2,
        "bosses_total": 7,
        "named_bosses": 2,
        "last_boss_at": NOW - 300,
        "unverified": False,
        "deaths": 1,
        "seconds_inside": 3600,
        "started_at": NOW - 3600,
        "ended_at": None,
        "verdict": {"tone": "ok", "label": "Progressing"},
    }
    row.update(over)
    return row


def payload(data, **over):
    got = {
        "generated_at": NOW - 12,
        "version": "synthetic",
        "partial": False,
        "sources": {"runs": {"state": "ok", "checked_at": NOW - 12}},
        "unknowns": [],
        "data": data,
    }
    got.update(over)
    return got


def live(**over):
    data = {
        "status": "live",
        "runs": [run()],
        "next_cursor": None,
        "truncated": False,
        "basis": "Groups queued or inside, worst verdict first.",
    }
    data.update(over)
    return payload(data)


def render(read, params=None, query=None):
    script = (
        "const read = %s;\n"
        "const asked = [];\n"
        "const ctx = {params: %s, query: %s, "
        "get: (k) => { asked.push(k); return read; }};\n"
        "console.log(JSON.stringify({markup: M.default.render(ctx).s, asked, "
        "reads: M.default.reads(ctx), every: M.default.every, css: M.default.css}));"
    ) % (json.dumps(read), json.dumps(params or {}), json.dumps(query or {}))
    return node_module("views/nextruns.js", script)


def ready(data=None, **over):
    read = {
        "data": live() if data is None else data,
        "at": NOW * 1000,
        "error": None,
        "failures": 0,
        "loading": False,
        "saved": False,
    }
    read.update(over)
    return read


def text(markup):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup))


@needs_node
class TheRouteAndReads(unittest.TestCase):
    def test_next_runs_resolves_beside_production(self):
        script = """
const r = (h) => M.resolve(M.parse(h));
console.log(JSON.stringify({
  sections: M.SECTIONS,
  routes: ["#/next/runs", "#/next/runs/7", "#/next/runs/7/extra",
    "#/runs/7", "#/next"].map(r),
}));
"""
        got = node_module("router.js", script)
        self.assertNotIn("next", got["sections"])
        self.assertEqual(
            got["routes"][0], {"view": "nextruns", "section": "", "params": {}}
        )
        self.assertEqual(got["routes"][1]["params"], {"id": "7"})
        self.assertEqual(got["routes"][2]["view"], "notfound")
        self.assertEqual(got["routes"][3]["view"], "run")
        self.assertEqual(got["routes"][4]["view"], "notfound")

    def test_each_screen_makes_one_v3_read(self):
        self.assertEqual(render(ready())["reads"], ["/api/v3/runs?status=live"])
        recent = render(ready(), query={"tab": "recent", "cursor": "9"})
        self.assertEqual(
            recent["reads"], ["/api/v3/runs?status=recent&limit=20&cursor=9"]
        )
        detail = render(ready(), params={"id": "7"})
        self.assertEqual(detail["reads"], ["/api/v3/runs/7"])
        self.assertEqual(render(ready(), params={"id": "7x"})["reads"], [])
        self.assertEqual(
            render(ready(), query={"tab": "recent", "cursor": "x"})["reads"], []
        )


@needs_node
class TheStates(unittest.TestCase):
    def test_live_draws_the_server_verdict_and_a_lazy_detail_link(self):
        out = render(ready())["markup"]
        self.assertIn("Progressing", out)
        self.assertIn('href="#/next/runs/7"', out)
        self.assertIn("2 named bosses down of 7", text(out))
        self.assertRegex(text(out), r"Data generated \d+s ago")

    def test_a_bad_id_or_cursor_draws_the_plain_error_line(self):
        for out in (
            render(ready(), params={"id": "7x"}),
            render(ready(), query={"tab": "recent", "cursor": "x"}),
        ):
            self.assertEqual(out["reads"], [])
            self.assertIn(
                "That runs link is not one this preview answers", text(out["markup"])
            )

    def test_stale_empty_truncated_and_unmeasured_are_plain(self):
        stale = render(ready(failures=1))["markup"]
        self.assertIn("Stale data.", text(stale))
        empty = render(ready(live(runs=[], truncated=True)))["markup"]
        self.assertIn("No groups are out now", text(empty))
        self.assertIn("This read was cut", text(empty))
        unknown = live(
            runs=[
                run(
                    named_bosses=None,
                    unverified=None,
                    bosses_total=None,
                    party=[],
                    verdict={"tone": "unknown", "label": "Boss kills not measured"},
                )
            ]
        )
        out = text(render(ready(unknown))["markup"])
        self.assertIn("Boss kills not measured", out)
        self.assertIn("Party not measured", out)

    def test_failed_and_refused_reads(self):
        down = render({"error": "HTTP 503", "at": 0, "failures": 1, "loading": False})
        self.assertIn("The world did not answer", down["markup"])
        refused = render(ready({"error": "no data"}))
        self.assertIn("The preview did not answer", refused["markup"])
        missing = render(ready({"error": "no such run", "id": 9}), params={"id": "9"})
        self.assertIn("No such run", missing["markup"])

    def test_recent_cursor_records_and_detail(self):
        recent = payload(
            {
                "status": "recent",
                "runs": [run(6, live=False, ended_at=NOW - 600)],
                "next_cursor": 6,
                "truncated": False,
                "basis": "Ended runs, newest first, one page at a time.",
            }
        )
        out = render(ready(recent), query={"tab": "recent"})["markup"]
        self.assertIn("tab=recent&amp;cursor=6", out)
        records = payload(
            {
                "status": "records",
                "records": [
                    {
                        "keyword": "testdeep",
                        "place": "Test Deep",
                        "band": "55-60",
                        "composition": "1-1-3",
                        "runs": 4,
                        "cleared": 3,
                    }
                ],
                "truncated": True,
                "basis": "The last 20 entered runs among the newest 500 runs read.",
            }
        )
        out = text(render(ready(records), query={"tab": "records"})["markup"])
        self.assertIn("3 cleared of 4 entered runs", out)
        self.assertIn("newest 500", out)
        detail = payload(
            {
                "run": run(
                    bosses_done=5,
                    named_bosses=1,
                    unverified=True,
                    composition_line="one tank",
                    why="The group left.",
                    named_kills=[
                        {"entry": 1, "name": "Boss One", "by": "Alpha", "at": NOW - 300}
                    ],
                    verdict={"tone": "warn", "label": "Boss count not verified"},
                )
            }
        )
        out = text(render(ready(detail), params={"id": "7"})["markup"])
        self.assertIn("Boss count not verified", out)
        self.assertIn("Boss One", out)
        self.assertIn("The group left.", out)
        self.assertNotIn("alive", out)

    def test_server_text_is_escaped_and_tones_are_allowlisted(self):
        data = live(
            runs=[
                run(
                    place='<script>alert("x")</script>',
                    verdict={"tone": 'bad" onclick="x', "label": "<b>Bad</b>"},
                )
            ]
        )
        out = render(ready(data))["markup"]
        self.assertNotIn("<script>", out)
        self.assertNotIn('onclick="x"', out)
        self.assertIn('data-tone="unknown"', out)


@needs_node
class ThePreviewIsNotTheLandingPage(unittest.TestCase):
    def test_the_preview_is_neither_saved_nor_restored(self):
        script = """
const mem = new Map();
globalThis.window = { localStorage: {
  getItem: (k) => (mem.has(k) ? mem.get(k) : null),
  setItem: (k, v) => mem.set(k, String(v)),
} };
M.saveLastPage("#/now");
M.saveLastPage("#/next/runs");
const saved = M.lastPage();
mem.set("overseer.last", "#/next/runs/7");
console.log(JSON.stringify([saved, M.lastPage()]));
"""
        self.assertEqual(node_module("store.js", script), ["#/now", ""])


class TheStylesheet(unittest.TestCase):
    def test_phone_targets_and_copy(self):
        css = (HERE / "app/views/nextruns.css").read_text()
        js = (HERE / "app/views/nextruns.js").read_text()
        self.assertIn("min-height: 44px", css)
        self.assertIn("min-width: 44px", css)
        self.assertIn("overflow-wrap: anywhere", css)
        self.assertNotIn("\u2014", js)
        self.assertTrue(js.isascii())


if __name__ == "__main__":
    unittest.main()
