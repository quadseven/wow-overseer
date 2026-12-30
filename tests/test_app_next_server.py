"""The Server preview at #/next/server: one v3 read, no cutover.

Router and view are the public seams, run under node like the other app
tests. Fixtures are synthetic and follow apiv3/server.py.
"""

import json
import pathlib
import re
import time
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
AT = 1700000000


def envelope(**over):
    data = {
        "verdict": {
            "tone": "bad",
            "label": "Realm partial: World off",
            "tiers_on": 1,
            "tiers_total": 2,
            "stale": False,
        },
        "eye": {
            "checked_at": AT - 5,
            "stale": False,
            "tiers": [
                {
                    "tier": "world",
                    "state": "OFF",
                    "value": "down",
                    "headline": "World <off>",
                    "switch": "start it",
                    "expanded": True,
                },
                {
                    "tier": "site",
                    "state": "ON",
                    "value": "up",
                    "headline": "Site up",
                    "switch": "",
                    "expanded": False,
                },
            ],
            "strip": [{"label": "PLAYERS", "value": None}],
        },
        "whats_live": {
            "expanded": False,
            "checked_at": AT - 10,
            "bridge": {"short": "abc1234", "deployed_at": AT - 3600, "ship_pr": 7},
            "realm": {
                "state": "UP",
                "roll": "roll 1",
                "module_short": "def5678",
                "started_at": AT - 7200,
            },
            "prs_state": "ready",
            "prs_checked_at": AT - 20,
            "window_hours": 24,
            "prs": [
                {
                    "component": "site",
                    "number": 7,
                    "title": "A <change>",
                    "state": "merged",
                    "merged_at": AT - 3600,
                    "url": "https://example.com/pull/7",
                }
            ],
            "unmeasured": [],
        },
        "upstream": {
            "expanded": False,
            "checked_at": AT - 30,
            "state": "ready",
            "limited_until": None,
            "rows": [
                {
                    "name": "core",
                    "label": "Core",
                    "pinned": "abc1234",
                    "behind": 3,
                    "carried": 1,
                    "status": "behind",
                    "reason": None,
                    "stale": False,
                    "checked_at": AT - 30,
                    "url": "javascript:bad()",
                }
            ],
        },
    }
    row = {
        "generated_at": AT,
        "version": "x",
        "partial": False,
        "sources": {"eye": {"state": "ok", "checked_at": AT}},
        "unknowns": [],
        "data": data,
    }
    row.update(over)
    return row


def render(payload=None, **read_over):
    read = {
        "data": payload or envelope(),
        "at": 1,
        "error": None,
        "failures": 0,
        "loading": False,
        "saved": False,
    }
    read.update(read_over)
    reads = {"/api/v3/server": read}
    script = (
        "const reads = %s; const asked = [];\n"
        "const ctx = { params: {}, query: {},"
        " get: (k) => { asked.push(k); return reads[k]; } };\n"
        "console.log(JSON.stringify({markup: M.default.render(ctx).s, asked,"
        " reads: M.default.reads(ctx), css: M.default.css, every: M.default.every}));"
    ) % json.dumps(reads)
    return node_module("views/nextserver.js", script)


@needs_node
class Preview(unittest.TestCase):
    def test_route_is_separate_and_current_server_stays(self):
        got = node_module(
            "router.js",
            """
console.log(JSON.stringify({sections: M.SECTIONS, routes:
 ["#/next/server", "#/next/server/extra", "#/now/server", "#/operator"]
 .map((h) => M.resolve(M.parse(h)))}));
""",
        )
        self.assertNotIn("next", got["sections"])
        self.assertEqual(got["routes"][0]["view"], "nextserver")
        self.assertEqual(got["routes"][1]["view"], "notfound")
        self.assertEqual(got["routes"][2]["view"], "server")
        self.assertEqual(got["routes"][3]["view"], "operator")

    def test_one_read_verdict_abnormal_first_and_escaped(self):
        got = render()
        out = got["markup"]
        self.assertEqual(got["reads"], ["/api/v3/server"])
        self.assertEqual(set(got["asked"]), {"/api/v3/server"})
        self.assertIn("Realm partial: World off. 1 of 2 tiers on.", out)
        self.assertLess(out.index("World &lt;off&gt;"), out.index("Site up"))
        self.assertIn("1 of 2 tiers on", out)
        self.assertIn("A &lt;change&gt;", out)
        self.assertNotIn("javascript:", out)
        self.assertIn("not measured", out)

    def test_collapsed_depth_expands_only_when_the_server_says(self):
        def folds(markup):
            # (kind, open) per <details>, in page order: the tier rows
            # (abnormal first), then What is live, then Upstream.
            return [
                (kind, bool(flag))
                for kind, flag in re.findall(
                    r'<details class="(ns-row|ns-fold)"( open)?>', markup
                )
            ]

        out = render()["markup"]
        # Abnormal tier open, healthy tier and both depth sections shut.
        self.assertEqual(
            folds(out),
            [
                ("ns-row", True),
                ("ns-row", False),
                ("ns-fold", False),
                ("ns-fold", False),
            ],
        )
        payload = envelope()
        payload["data"]["upstream"]["expanded"] = True
        payload["data"]["upstream"]["rows"][0]["behind"] = None
        payload["data"]["upstream"]["rows"][0]["stale"] = True
        out = render(payload=payload)["markup"]
        # The server expanded Upstream, so that section alone opens.
        self.assertEqual(
            folds(out),
            [
                ("ns-row", True),
                ("ns-row", False),
                ("ns-fold", False),
                ("ns-fold", True),
            ],
        )
        self.assertIn("stale", out)
        self.assertNotIn("behind 0", out)

    def test_unknown_and_stale_are_never_green(self):
        payload = envelope()
        payload["data"]["verdict"] = {
            "tone": "unknown",
            "label": "Realm not measured",
            "tiers_on": None,
            "tiers_total": None,
            "stale": True,
        }
        payload["data"]["eye"]["stale"] = True
        payload["data"]["eye"]["tiers"] = [
            {
                "tier": "world",
                "state": "ON",
                "value": None,
                "headline": "",
                "switch": "",
                "expanded": False,
            },
            {
                "tier": "odd",
                "state": "SURPRISE",
                "value": None,
                "headline": "",
                "switch": "",
                "expanded": True,
            },
        ]
        out = render(payload=payload)["markup"]
        self.assertNotIn('data-tone="ok"', out)
        self.assertIn("stale, so this is not a live verdict", out)
        self.assertNotIn("SURPRISE", out)
        self.assertNotIn("0 of 0", out)

    def test_partial_null_sections_and_saved_copy_are_labeled(self):
        payload = envelope(
            partial=True,
            sources={
                "eye": {"state": "failed", "checked_at": AT},
                "upstream": {"state": "failed", "checked_at": AT},
            },
        )
        payload["data"]["eye"] = None
        payload["data"]["upstream"] = None
        out = render(payload=payload, saved=True)["markup"]
        self.assertIn("Some data is missing", out)
        self.assertIn("the state of the world, upstream versions", out)
        self.assertIn("Saved copy", out)
        self.assertIn("No tier is called healthy", out)
        self.assertIn("Upstream", out)

    def test_saved_or_failed_copy_ages_against_the_render_clock(self):
        payload = envelope()
        # Two hours and a minute old, so the age word is 2h whatever the
        # second the test runs in. The eye was checked 5s before that.
        payload["generated_at"] = int(time.time()) - 7260
        payload["data"]["eye"]["checked_at"] = payload["generated_at"] - 5
        payload["data"]["verdict"]["tone"] = "ok"
        payload["data"]["eye"]["tiers"][0]["state"] = "ON"
        fresh = render(payload=payload)["markup"]
        self.assertIn("World checked 5s ago", fresh)
        self.assertIn('data-tone="ok"', fresh)
        cases = [
            ({"saved": True}, "Saved copy."),
            ({"failures": 1, "error": "down"}, "Stale data."),
            ({"saved": True, "failures": 2, "error": "down"}, "Stale saved copy."),
        ]
        for over, word in cases:
            out = render(payload=payload, **over)["markup"]
            self.assertIn(word, out)
            self.assertIn("Server data generated 2h ago.", out)
            self.assertIn("World checked 2h ago", out)
            self.assertNotIn("checked 5s ago", out)
            self.assertNotIn('data-tone="ok"', out)
        failed = render(payload=payload, failures=1, error="down")["markup"]
        self.assertIn("The latest read did not answer.", failed)
        payload["generated_at"] = None
        out = render(payload=payload, saved=True)["markup"]
        self.assertIn("Server data age", out)
        self.assertNotIn("data generated", out)

    def test_changes_are_sorted_by_whether_they_are_live(self):
        def change(number, component, state, title="Mend it"):
            return {
                "component": component,
                "number": number,
                "title": title,
                "state": state,
                "merged_at": AT - 60,
                "url": "https://example.com/pull/%d" % number,
            }

        payload = envelope()
        payload["data"]["whats_live"]["prs"] = [
            change(1, "bridge", "deployed", "feat(site): draw the map (#12)"),
            change(2, "module", "merged"),
            change(3, "bridge", "merged"),
            change(4, "bridge", "unknown"),
            change(5, "bridge", "live-proven"),
        ]
        out = render(payload=payload)["markup"]
        groups = {
            key: [int(n) for n in re.findall(r"example\.com/pull/(\d+)", body)]
            for key, body in re.findall(
                r'data-group="(\w+)">(.*?)(?=data-group=|<div class="ns-depth">)',
                out,
                re.S,
            )
        }
        self.assertEqual(
            groups, {"restart": [2], "update": [3], "unknown": [4], "live": [1, 5]}
        )
        self.assertIn(">Draw the map</a>", out)
        self.assertIn("5 changes", out)

    def test_a_long_group_keeps_the_rest_one_tap_away(self):
        payload = envelope()
        first = payload["data"]["whats_live"]["prs"][0]
        payload["data"]["whats_live"]["prs"] = [
            dict(first, number=n, state="deployed") for n in range(1, 12)
        ]
        out = render(payload=payload)["markup"]
        shown, hidden = out.split('<details class="ns-more">')
        self.assertEqual(shown.count("; #"), 8)
        self.assertIn("Show 3 more", hidden)
        self.assertIn("; #11;", hidden)

    def test_a_malformed_section_is_open_like_a_null_section(self):
        nulls = envelope()
        nulls["data"]["whats_live"] = None
        nulls["data"]["upstream"] = None
        want = render(payload=nulls)["markup"]
        # The abnormal tier plus both depth folds.
        self.assertEqual(want.count(" open>"), 3)
        for bad in ("oops", 42, []):
            payload = envelope()
            payload["data"]["whats_live"] = bad
            payload["data"]["upstream"] = bad
            out = render(payload=payload)["markup"]
            self.assertEqual(out.count(" open>"), 3, bad)
            self.assertIn("What is live", out)
            self.assertIn("Upstream", out)
            self.assertGreaterEqual(out.count("not measured"), 2)

    def test_a_dropped_row_is_named_missing_never_silently_filtered(self):
        payload = envelope()
        payload["data"]["eye"]["tiers"] += [None, "oops"]
        payload["data"]["eye"]["strip"] += [None]
        payload["data"]["whats_live"]["prs"] += [None]
        payload["data"]["upstream"]["rows"] += [42]
        out = render(payload=payload)["markup"]
        self.assertIn("Missing tier rows: 2", out)
        self.assertIn("Missing strip rows: 1", out)
        self.assertIn("Missing recent change rows: 1", out)
        self.assertIn("Missing upstream rows: 1", out)
        # Every row dropped is not an empty answer.
        payload = envelope()
        payload["data"]["whats_live"]["prs"] = [None]
        payload["data"]["upstream"]["rows"] = [None]
        out = render(payload=payload)["markup"]
        self.assertIn("Missing recent change rows: 1", out)
        self.assertIn("Missing upstream rows: 1", out)
        self.assertNotIn("No recent changes in this read", out)
        self.assertNotIn("No upstream rows in this read", out)

    def test_css_targets_and_copy(self):
        css = (HERE / "app/views/nextserver.css").read_text()
        js = (HERE / "app/views/nextserver.js").read_text()
        self.assertIn("min-height: 44px", css)
        self.assertIn("min-width: 44px", css)
        self.assertIn("min-width: 0", css)
        self.assertTrue(all(ord(c) < 128 for c in js + css))
        self.assertNotIn("/api/v2/", js)
        self.assertNotIn("operator", js.lower())

    def test_a_refused_or_shapeless_read_calls_nothing_healthy(self):
        for payload in ({"error": "no"}, {"generated_at": AT}):
            out = render(payload=payload)["markup"]
            self.assertIn("The preview did not answer", out)
            self.assertIn("Nothing is called healthy", out)
            self.assertIn('data-action="retry"', out)
            self.assertNotIn('data-tone="ok"', out)


if __name__ == "__main__":
    unittest.main()
