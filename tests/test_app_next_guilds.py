"""The Guilds preview at #/next/guilds: v3 reads only, no cutover.

Router and view are the public seams, run under node like the other app
tests. Fixtures are synthetic and follow apiv3/guilds.py.
"""

import json
import pathlib
import re
import time
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent


def guild(name="Alphaguild", **over):
    row = {
        "name": name,
        "size": 81,
        "online": 40,
        "at_60": 22,
        "stuck": 3,
        "ghosts": 0,
        "dead": 0,
        "life_unmeasured": 1,
        "levels": {"min": 20, "median": 60, "max": 60},
        "families": ["Alpha"],
        "active_runs": 1,
        "readiness": {
            "seats": 40,
            "placed": 38,
            "total_percent": 61,
            "milestones": [],
            "top_blocker": {
                "key": "level-60",
                "text": "below level 60",
                "seats_short": 12,
                "milestone": "C",
            },
            "attempts": {"measured": True, "entered": 0},
        },
        "readiness_state": "ok",
        "verdict": {"tone": "warn", "label": "4 raid milestones short"},
    }
    row.update(over)
    return row


def envelope(data, **over):
    row = {
        "generated_at": 1700000000,
        "version": "x",
        "partial": False,
        "sources": {},
        "unknowns": [],
        "data": data,
    }
    row.update(over)
    return row


def comparison():
    return envelope(
        {"shell": None, "guilds": [guild(), guild("Betaguild", active_runs=None)]}
    )


def overview():
    return envelope(
        {
            "shell": None,
            "guild": guild(),
            "families": [
                {
                    "key": "Alpha",
                    "leader": "Alpha",
                    "guild": "Alphaguild",
                    "members": [],
                    "online": 5,
                    "levels": None,
                    "stalled": False,
                    "blocker": None,
                    "since": None,
                    "verdict": {"tone": "unknown", "label": "Not fully measured"},
                }
            ],
            "classes": [{"class": "Mage", "members": 9}],
            "runs": {
                "live": [
                    {
                        "id": 7,
                        "place": "Test <Deep>",
                        "guild": "Alphaguild",
                        "verdict": {"tone": "warn", "label": "Boss count not verified"},
                        "bosses_done": 2,
                        "bosses_total": None,
                        "named_bosses": None,
                    }
                ],
                "recent": [],
            },
        }
    )


def raid():
    gates = [
        {
            "key": "C",
            "label": "40 seats at level 60",
            "rule": "level 60",
            "unit": "seats",
            "kind": "milestone",
            "state": "short",
            "measured": True,
            "have": 28,
            "want": 40,
            "unread": 0,
            "percent": 70,
            "seats_short": 12,
            "blockers": [],
            "reason": None,
        },
        {
            "key": "E",
            "label": "Molten Core attunement",
            "rule": "Attunement to the Core rewarded",
            "unit": "seats",
            "kind": "shortcut",
            "state": "not_measured",
            "measured": False,
            "have": None,
            "want": 40,
            "unread": 40,
            "percent": None,
            "seats_short": None,
            "blockers": [],
            "reason": "no read",
        },
    ]
    return envelope(
        {
            "guild": "Alphaguild",
            "readiness_state": "ok",
            "raid": {
                "seats": 40,
                "placed": 38,
                "verdict": {"tone": "warn", "label": "1 raid milestone short"},
                "total": {
                    "percent": 61,
                    "counted": ["C"],
                    "left_out": ["E"],
                    "how": "E is left out.",
                },
                "gates": gates,
                "blockers": [
                    {
                        "key": "level-60",
                        "text": "below <level> 60",
                        "seats_short": 12,
                        "names": ["Alphab"],
                        "milestone": "C",
                    }
                ],
                "attunement": {
                    "kind": "shortcut",
                    "state": "not_measured",
                    "measured": False,
                    "have": None,
                    "want": 40,
                    "unread": 40,
                    "percent": None,
                    "basis": "Attunement to the Core rewarded.",
                    "note": "A shortcut, not the Molten Core entry gate.",
                },
                "attempts": {"measured": True, "entered": 0, "killed": False},
                "projected_60": None,
            },
        }
    )


def ready(data):
    return {
        "data": data,
        "at": 1,
        "error": None,
        "failures": 0,
        "loading": False,
        "saved": False,
    }


def render(params, reads):
    script = (
        "const reads = %s; const asked = [];\n"
        "const ctx = { params: %s, get: (k) => { asked.push(k); return reads[k]; } };\n"
        "console.log(JSON.stringify({markup: M.default.render(ctx).s, asked,"
        " reads: M.default.reads(ctx), every: M.default.every, css: M.default.css}));"
    ) % (json.dumps(reads), json.dumps(params))
    return node_module("views/nextguilds.js", script)


@needs_node
class Preview(unittest.TestCase):
    def test_route_is_separate_and_current_guilds_stay(self):
        got = node_module(
            "router.js",
            """
console.log(JSON.stringify({sections: M.SECTIONS, routes:
 ["#/next/guilds", "#/next/guilds/alphaguild", "#/next/guilds/a/b",
  "#/guilds/alphaguild", "#/raid/mc/alphaguild"].map((h) => M.resolve(M.parse(h)))}));
""",
        )
        self.assertNotIn("next", got["sections"])
        self.assertEqual(got["routes"][0]["view"], "nextguilds")
        self.assertEqual(got["routes"][1]["params"], {"guild": "alphaguild"})
        self.assertEqual(got["routes"][2]["view"], "notfound")
        self.assertEqual(got["routes"][3]["view"], "guild")
        self.assertEqual(got["routes"][4]["view"], "raid")

    def test_comparison_one_read_placed_never_ready_null_not_zero(self):
        got = render({}, {"/api/v3/guilds": ready(comparison())})
        out = got["markup"]
        self.assertEqual(got["reads"], ["/api/v3/guilds"])
        self.assertIn("Alphaguild", out)
        self.assertIn("38 of 40 seats placed", out)
        self.assertNotRegex(out, r"seats ready|ready seats")
        # Betaguild's null active runs reads not measured, never zero, on
        # its own card; the page carries "not measured" for other reasons.
        cards = re.sub(r"<[^>]+>", "", out).split("Betaguild")
        self.assertEqual(len(cards), 2)
        self.assertIn("active runs 1.", cards[0])
        self.assertIn("active runs not measured.", cards[1])
        self.assertNotIn("active runs 0", cards[1])
        self.assertIn('href="#/next/guilds/alphaguild"', out)

    def test_guild_page_overview_and_raid_escaped_and_honest(self):
        reads = {
            "/api/v3/guilds/alphaguild": ready(overview()),
            "/api/v3/guild-raid/alphaguild": ready(raid()),
        }
        got = render({"guild": "alphaguild"}, reads)
        out = got["markup"]
        self.assertEqual(got["reads"], list(reads))
        self.assertIn("Not fully measured", out)
        self.assertIn("Test &lt;Deep&gt;", out)
        self.assertIn("below &lt;level&gt; 60", out)
        self.assertIn("not the Molten Core entry gate", out)
        self.assertIn("not measured", out)
        self.assertIn("0 entered", re.sub(r"<[^>]+>", " ", out))
        self.assertNotRegex(out, r"seats ready|ready seats")

    def test_partial_and_null_sections_say_not_measured(self):
        data = envelope(
            {"shell": None, "guilds": None},
            partial=True,
            sources={"roster": {"state": "failed", "checked_at": 1}},
        )
        out = render({}, {"/api/v3/guilds": ready(data)})["markup"]
        self.assertIn("Some data is missing", out)
        self.assertIn("not measured", out)

    def test_one_refused_read_keeps_the_other_section(self):
        reads = {
            "/api/v3/guilds/alphaguild": ready(overview()),
            "/api/v3/guild-raid/alphaguild": ready({"error": "no"}),
        }
        out = render({"guild": "alphaguild"}, reads)["markup"]
        self.assertIn("Alphaguild", out)
        self.assertIn("Families", out)
        self.assertIn("not measured", out)
        self.assertNotIn("The preview did not answer", out)

    def test_null_gates_and_blockers_are_not_empty_facts(self):
        data = raid()
        data["data"]["raid"]["gates"] = None
        data["data"]["raid"]["blockers"] = None
        data["data"]["raid"]["seats"] = None
        reads = {
            "/api/v3/guilds/alphaguild": ready(overview()),
            "/api/v3/guild-raid/alphaguild": ready(data),
        }
        out = render({"guild": "alphaguild"}, reads)["markup"]
        self.assertNotIn("No blockers in this read", out)
        self.assertIn("Blockers", out)
        self.assertNotIn("of null", out)
        self.assertGreaterEqual(out.count("not measured"), 2)

    def test_saved_and_failed_reads_are_labeled_with_their_age(self):
        data = comparison()
        # Two hours and a minute old, so the age word is 2h whatever the
        # second the test runs in.
        data["generated_at"] = int(time.time()) - 7260
        fresh = render({}, {"/api/v3/guilds": ready(data)})["markup"]
        self.assertNotIn("Saved copy", fresh)
        self.assertNotIn("Stale", fresh)
        saved_read = dict(ready(data), saved=True)
        saved = render({}, {"/api/v3/guilds": saved_read})["markup"]
        self.assertNotEqual(saved, fresh)
        self.assertIn("Saved copy.", saved)
        self.assertIn("Guilds data generated 2h ago.", saved)
        failed_read = dict(saved_read, failures=2, error="down")
        failed = render({}, {"/api/v3/guilds": failed_read})["markup"]
        self.assertIn("Stale saved copy.", failed)
        self.assertIn("Guilds data generated 2h ago.", failed)
        self.assertIn("The latest read did not answer.", failed)
        stale_read = dict(ready(data), failures=1, error="down")
        stale = render({}, {"/api/v3/guilds": stale_read})["markup"]
        self.assertIn("Stale data.", stale)

    def test_guild_page_labels_each_read_and_an_unmeasured_age(self):
        one = overview()
        one["generated_at"] = None
        reads = {
            "/api/v3/guilds/alphaguild": dict(ready(one), saved=True),
            "/api/v3/guild-raid/alphaguild": ready(raid()),
        }
        out = render({"guild": "alphaguild"}, reads)["markup"]
        self.assertEqual(out.count("Saved copy."), 1)
        self.assertIn("Guild overview data age", out)
        self.assertIn("not measured", out)
        self.assertNotIn("Raid data generated", out)
        self.assertNotIn("Raid data age", out)
        bad = comparison()
        bad["generated_at"] = "not a time"
        out = render(
            {}, {"/api/v3/guilds": dict(ready(bad), failures=1, error="down")}
        )["markup"]
        self.assertIn("Guilds data age", out)
        self.assertNotIn("data generated", out)

    def test_css_targets_and_copy(self):
        css = (HERE / "app/views/nextguilds.css").read_text()
        js = (HERE / "app/views/nextguilds.js").read_text()
        link = re.search(r"\.ng-link \{([^}]*)\}", css)
        self.assertIsNotNone(link)
        self.assertIn("min-width: 44px", link.group(1))
        self.assertIn("min-height: 44px", link.group(1))
        self.assertNotIn("—", js + css)
        self.assertTrue(all(ord(c) < 128 for c in js + css))


if __name__ == "__main__":
    unittest.main()
