"""The Now preview at #/next/now: the view's data in one /api/v3/now read.

The shell keeps its own reads; nothing here claims the whole page is one.

The router and view are public seams run under node, like the other app
tests. Fixtures are synthetic and follow apiv3/now.py: the server decides
every verdict, and null always means not measured.
"""

import copy
import json
import pathlib
import re
import time
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
NOW = int(time.time())
# The parallel suite imports a whole batch before it runs any of it, so a
# fixture stamped at import can be minutes old when this module finally
# draws. Node reads the same frozen clock the fixtures were stamped from;
# the ages below are then exact, however long the batch took to get here.
CLOCK = "Date.now = () => %d;\n" % (NOW * 1000)


def run(run_id=7, live=True, **over):
    row = {
        "id": run_id,
        "guild": "Alphaguild",
        "place": "Test Deep",
        "keyword": "testdeep",
        "band": "55-60",
        "state": "inside" if live else "ended",
        "live": live,
        "party": [
            {"name": "Alpha", "seat": "tank", "class": "Warrior", "level": 60},
            {"name": "Alphab", "seat": "healer", "class": "Priest", "level": 59},
        ],
        "bosses_done": 2,
        "bosses_total": 7,
        "named_bosses": 2,
        "last_boss_at": NOW - 300,
        "unverified": False,
        "deaths": 1,
        "seconds_inside": 3600,
        "started_at": NOW - 3600,
        "ended_at": None if live else NOW - 600,
        "verdict": {
            "tone": "ok",
            "label": "Progressing" if live else "Cleared",
        },
    }
    row.update(over)
    return row


def payload():
    return {
        "generated_at": NOW - 12,
        "version": "synthetic",
        "partial": False,
        "sources": {
            name: {"state": "ok", "checked_at": NOW - 12}
            for name in ("shell", "eye", "roster", "runs", "readiness")
        },
        "unknowns": [],
        "data": {
            "shell": {
                "families": [{"key": "Alpha", "names": ["Alpha", "Alphab"]}],
                "guilds": [{"name": "Alphaguild", "family": "Alpha"}],
            },
            "realm": {
                "verdict": {"tone": "ok", "label": "Every tier is on."},
                "worst_tier": {"tier": "REALM", "state": "ON"},
                "tiers": [],
                "strip": [],
                "honest": "",
            },
            "attention": [
                {
                    "id": "stuck:Alphab",
                    "kind": "stuck",
                    "severity": 2,
                    "tone": "warn",
                    "subject": "Alphab",
                    "problem": "Waiting for bag room",
                    "since": NOW - 7200,
                    "guild": "Alphaguild",
                    "family": "Alpha",
                    "to": {"type": "member", "id": "Alphab"},
                }
            ],
            "attention_total": 1,
            "guilds": [
                {
                    "name": "Alphaguild",
                    "size": 42,
                    "online": 30,
                    "at_60": 35,
                    "stuck": 1,
                    "ghosts": 0,
                    "levels": {"min": 51, "median": 60, "max": 60},
                    "families": ["Alpha"],
                    "active_runs": 1,
                    "readiness": {
                        "seats": 40,
                        "placed": 38,
                        "total_percent": 61,
                        "milestones": [
                            {
                                "key": "A",
                                "label": "Seats placed",
                                "unit": "seats",
                                "have": 38,
                                "want": 40,
                                "percent": 95,
                                "measured": True,
                                "unread": 0,
                                "seats_short": 2,
                            }
                        ],
                        "top_blocker": {
                            "key": "level-60",
                            "text": "below level 60",
                            "seats_short": 5,
                            "milestone": "C",
                        },
                        "attempts": {"measured": True, "entered": 0, "killed": False},
                    },
                }
            ],
            "runs": [run()],
            "families": [
                {
                    "key": "Alpha",
                    "leader": "Alpha",
                    "guild": "Alphaguild",
                    "members": [
                        {
                            "name": "Alpha",
                            "class": "Warrior",
                            "level": 60,
                            "guild": "Alphaguild",
                            "lead": True,
                            "online": True,
                            "life": "alive",
                            "zone": "Test Zone",
                            "doing": "Questing",
                            "line": "Questing in Test Zone.",
                        }
                    ],
                    "online": 1,
                    "levels": {"min": 60, "median": 60, "max": 60},
                    "stalled": False,
                    "blocker": None,
                    "since": None,
                    "verdict": {"tone": "ok", "label": "Moving"},
                }
            ],
            "recent_runs": [run(6, live=False, place="Old Deep")],
        },
    }


def render(read):
    script = CLOCK + (
        "const read = %s;\n"
        "const asked = [];\n"
        "const ctx = { get: (k) => { asked.push(k); return read; } };\n"
        "console.log(JSON.stringify({markup: M.default.render(ctx).s, asked, "
        "reads: M.default.reads(ctx), every: M.default.every, css: M.default.css}));"
    ) % json.dumps(read)
    return node_module("views/nextnow.js", script)


def ready(data=None, **over):
    read = {
        "data": payload() if data is None else data,
        "at": NOW * 1000,
        "error": None,
        "failures": 0,
        "loading": False,
        "saved": False,
    }
    read.update(over)
    return read


@needs_node
class TheRouteAndRead(unittest.TestCase):
    def test_next_resolves_now_only_and_production_routes_stay_put(self):
        script = """
const r = (h) => M.resolve(M.parse(h));
console.log(JSON.stringify({
  sections: M.SECTIONS,
  routes: ["#/next/now", "#/next", "#/next/members", "#/next/now/extra",
    "#/now", "#/now/server", "#/nothing"].map(r),
  legacy: ["#watch", "#eye", "#/next/now"].map(M.legacy),
}));
"""
        got = node_module("router.js", script)
        self.assertNotIn("next", got["sections"])
        self.assertEqual(
            got["routes"][0], {"view": "nextnow", "section": "", "params": {}}
        )
        self.assertEqual([r["view"] for r in got["routes"][1:4]], ["notfound"] * 3)
        self.assertEqual(got["routes"][4]["view"], "now")
        self.assertEqual(got["routes"][5]["view"], "server")
        self.assertEqual(got["routes"][6]["view"], "notfound")
        self.assertEqual(got["legacy"], ["#/now", "#/now/server", ""])

    def test_the_view_reads_exactly_one_path_every_fifteen_seconds(self):
        got = render(ready())
        self.assertEqual(got["reads"], ["/api/v3/now"])
        self.assertEqual(set(got["asked"]), {"/api/v3/now"})
        self.assertEqual(got["every"], 15000)
        self.assertEqual(got["css"], ["views/nextnow.css"])


@needs_node
class TheHealthyPage(unittest.TestCase):
    def test_verdict_age_and_sections_lead_in_order_with_real_links(self):
        out = render(ready())["markup"]
        self.assertLess(out.index("Every tier is on."), out.index("Needs attention"))
        self.assertRegex(out, "Data generated 12s ago")
        order = [
            'data-section="attention"',
            'data-section="guilds"',
            'data-section="runs"',
            'data-section="families"',
            'data-section="recent-runs"',
        ]
        self.assertEqual(
            [out.index(x) for x in order], sorted(out.index(x) for x in order)
        )
        for href in (
            "#/now/server",
            "#/m/Alphab",
            "#/guilds/alphaguild",
            "#/runs/7",
            "#/now/family/alpha",
            "#/runs/6",
        ):
            self.assertIn('href="%s"' % href, out)
        self.assertIn("38 of 40 seats placed", out)
        self.assertNotRegex(out, r"seats ready|ready seats")
        self.assertIn("2 named bosses down of 7", out)
        self.assertNotIn("<video", out)
        self.assertNotIn("data-stream", out)
        # The shell keeps its own reads; the claim covers this view only.
        self.assertIn("This view&#39;s data in one read", out)


def text(markup):
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup))
    return re.sub(r" ([.;,])", r"\1", plain)


@needs_node
class TheStates(unittest.TestCase):
    def test_loading_failed_and_refused_reads(self):
        loading = render({"error": None, "at": 0, "failures": 0, "loading": True})
        self.assertIn('aria-label="Loading"', loading["markup"])
        down = render({"error": "HTTP 503", "at": 0, "failures": 1, "loading": False})
        self.assertIn("The world did not answer", down["markup"])
        self.assertIn('data-action="retry"', down["markup"])
        refused = render(ready({"error": "no data"}))
        self.assertIn("The preview did not answer", refused["markup"])
        self.assertIn('data-action="retry"', refused["markup"])

    def test_partial_names_failed_sources_and_never_says_all_clear(self):
        data = payload()
        data["partial"] = True
        data["sources"]["runs"] = {"state": "failed", "checked_at": NOW}
        data["sources"]["readiness"] = {
            "state": "partial",
            "checked_at": NOW,
            "guilds": {"Alphaguild": {"state": "failed", "checked_at": NOW}},
        }
        data["data"]["attention"] = []
        data["data"]["attention_total"] = 0
        data["data"]["runs"] = None
        data["data"]["recent_runs"] = None
        data["data"]["guilds"][0]["active_runs"] = None
        data["data"]["guilds"][0]["readiness"] = None
        out = text(render(ready(data))["markup"])
        self.assertIn("Some data is missing.", out)
        self.assertIn("Did not answer: runs, raid readiness for Alphaguild.", out)
        self.assertIn("No problems in the data that answered", out)
        self.assertNotIn("Nothing needs attention", out)
        self.assertIn("Live runs not measured", out)
        self.assertIn("Recent runs not measured", out)
        self.assertIn("Raid readiness not measured", out)

    def test_null_realm_and_roster_sections_say_not_measured(self):
        data = payload()
        data["partial"] = True
        data["sources"]["eye"] = {"state": "failed", "checked_at": NOW}
        data["sources"]["roster"] = {"state": "failed", "checked_at": NOW}
        data["data"].update(
            realm=None, attention=None, attention_total=None, guilds=None, families=None
        )
        out = text(render(ready(data))["markup"])
        self.assertIn("Realm verdict not measured", out)
        self.assertIn("Did not answer: realm verdict, roster.", out)
        for title in ("Attention", "Guilds", "Families"):
            self.assertIn(title + " not measured", out)

    def test_measured_empty_sections_are_not_failures(self):
        data = payload()
        data["data"].update(
            attention=[],
            attention_total=0,
            guilds=[],
            runs=[],
            families=[],
            recent_runs=[],
        )
        out = text(render(ready(data))["markup"])
        self.assertIn("Nothing needs attention", out)
        self.assertIn("No groups are out now", out)
        self.assertIn("No recent runs in this read", out)
        self.assertNotIn("Some data is missing", out)

    def test_attention_is_one_row_per_problem_with_the_server_total(self):
        data = payload()
        other = copy.deepcopy(data["data"]["attention"][0])
        other.update(id="ghost:Alpha", kind="ghost", subject="Alpha", since=None)
        other["to"] = {"type": "member", "id": "Alpha"}
        data["data"]["attention"] = [
            data["data"]["attention"][0],
            copy.deepcopy(data["data"]["attention"][0]),
            other,
        ]
        data["data"]["attention_total"] = 20
        markup = render(ready(data))["markup"]
        self.assertEqual(markup.count("nn-attention"), 2)
        self.assertIn("Showing 2 of 20 problems", text(markup))
        self.assertIn("Start time not measured", text(markup))

    def test_a_partial_attention_total_is_never_exact(self):
        for total in (0, None):
            data = payload()
            data["partial"] = True
            data["sources"]["runs"] = {"state": "failed", "checked_at": NOW}
            data["data"]["attention"] = []
            data["data"]["attention_total"] = total
            out = text(render(ready(data))["markup"])
            self.assertIn("Total not measured", out)
            self.assertNotIn("0 problems", out)
        data = payload()
        data["partial"] = True
        data["sources"]["roster"] = {"state": "partial", "checked_at": NOW}
        data["data"]["attention_total"] = 20
        out = text(render(ready(data))["markup"])
        self.assertIn("Total not measured", out)
        self.assertIn("Showing 1 of at least 20 problems", out)
        self.assertNotIn("Showing 1 of 20 problems", out)
        data = payload()
        del data["sources"]["runs"]
        data["data"]["attention"] = []
        data["data"]["attention_total"] = 0
        out = text(render(ready(data))["markup"])
        self.assertIn("Total not measured", out)
        self.assertNotIn("Nothing needs attention", out)

    def test_the_oldest_answered_source_names_its_age(self):
        data = payload()
        data["sources"]["roster"]["checked_at"] = NOW - 7200
        out = text(render(ready(data))["markup"])
        self.assertRegex(
            out, r"Data generated 12s ago\. Oldest source \(roster\) checked 2h ago\."
        )
        data = payload()
        data["sources"]["readiness"] = {
            "state": "ok",
            "checked_at": NOW,
            "guilds": {"Alphaguild": {"state": "ok", "checked_at": NOW - 10800}},
        }
        out = text(render(ready(data))["markup"])
        self.assertIn(
            "Oldest source (raid readiness for Alphaguild) checked 3h ago.", out
        )
        data = payload()
        data["partial"] = True
        data["sources"]["roster"] = {"state": "failed", "checked_at": NOW - 7200}
        out = text(render(ready(data))["markup"])
        self.assertNotIn("Oldest source (roster)", out)
        data = payload()
        del data["sources"]["roster"]["checked_at"]
        out = text(render(ready(data))["markup"])
        self.assertIn("Source age not measured.", out)
        self.assertNotIn("Oldest source", out)

    def test_a_family_denominator_comes_from_the_shell_or_is_left_out(self):
        # The shell names two members; the roster row carries one of them, so
        # the other member's presence was not measured. An exact family
        # count would draw that absence as offline (apiv3/now.py sums online
        # over the roster rows it holds, and a stuck or stalled verdict can
        # outrank its not-fully-measured one).
        out = text(render(ready())["markup"])
        self.assertIn("1 of 1 measured member online (2 in family)", out)
        self.assertNotIn("1 of 2 online", out)
        # Every shell member measured: the family count is exact.
        data = payload()
        other = copy.deepcopy(data["data"]["families"][0]["members"][0])
        other.update(name="Alphab", online=False)
        data["data"]["families"][0]["members"].append(other)
        self.assertIn("1 of 2 online", text(render(ready(data))["markup"]))
        data = payload()
        data["data"]["shell"] = None
        out = text(render(ready(data))["markup"])
        self.assertIn("1 of 1 measured member online", out)
        self.assertNotIn("in family", out)
        data["data"]["families"][0]["members"] = []
        data["data"]["families"][0]["online"] = 0
        out = text(render(ready(data))["markup"])
        self.assertIn("0 online", out)
        self.assertNotIn("0 of 0", out)

    def test_no_approved_raid_is_a_fact_not_an_unmeasured_readiness(self):
        # apiv3/now.py: a guild with no approved raid is source state
        # "none", null readiness and no failure. Only a failed read is
        # unmeasured, and the envelope says which.
        data = payload()
        data["sources"]["readiness"] = {
            "state": "none",
            "checked_at": NOW,
            "guilds": {"Alphaguild": {"state": "none", "checked_at": NOW}},
        }
        data["data"]["guilds"][0]["readiness"] = None
        out = text(render(ready(data))["markup"])
        self.assertIn("No approved raid.", out)
        self.assertNotIn("Raid readiness not measured", out)
        self.assertNotIn("Some data is missing", out)
        data["partial"] = True
        data["sources"]["readiness"] = {
            "state": "failed",
            "checked_at": NOW,
            "guilds": {"Alphaguild": {"state": "failed", "checked_at": NOW}},
        }
        out = text(render(ready(data))["markup"])
        self.assertIn("Raid readiness not measured", out)
        self.assertNotIn("No approved raid.", out)

    def test_a_verdict_without_a_label_is_unknown_never_ok(self):
        data = payload()
        data["data"]["realm"]["verdict"] = {"tone": "ok", "label": ""}
        data["data"]["families"][0]["verdict"] = {"tone": "ok", "label": None}
        data["data"]["runs"][0]["verdict"] = {"tone": "ok"}
        data["data"]["recent_runs"][0]["verdict"] = {"tone": "ok", "label": "  "}
        out = render(ready(data))["markup"]
        self.assertNotIn('data-tone="ok"', out)
        self.assertIn("Realm verdict not measured", text(out))
        self.assertIn("Not measured", text(out))

    def test_a_server_class_name_cannot_write_css(self):
        data = payload()
        data["data"]["families"][0]["members"][0]["class"] = "x);background:red;--a:("
        out = render(ready(data))["markup"]
        for style in re.findall(r'style="([^"]*)"', out):
            self.assertRegex(
                style,
                r"^color:var\(--(cls-[a-z0-9-]+, var\(--color-text\)|color-text)\)$",
            )

    def test_unverified_contradictory_and_unmeasured_boss_counts(self):
        data = payload()
        data["data"]["runs"] = [
            run(7, bosses_done=3, named_bosses=1, bosses_total=None, unverified=True),
            run(8, bosses_done=1, named_bosses=2, bosses_total=7, unverified=False),
            run(
                9, bosses_done=2, named_bosses=None, bosses_total=None, unverified=None
            ),
        ]
        out = text(render(ready(data))["markup"])
        self.assertIn(
            "Boss count not verified: the realm reports 3 bosses down, "
            "and named kills show 1. Boss total not measured.",
            out,
        )
        self.assertIn(
            "Boss count not verified: the realm reports 1 boss down, "
            "and named kills show 2. Boss total 7.",
            out,
        )
        self.assertIn(
            "Boss kills not measured. The realm reports 2 bosses down. "
            "Boss total not measured.",
            out,
        )

    def test_a_guild_the_shell_does_not_route_is_named_without_a_dead_link(self):
        data = payload()
        extra = copy.deepcopy(data["data"]["guilds"][0])
        extra["name"] = "Extraguild"
        data["data"]["guilds"].append(extra)
        out = render(ready(data))["markup"]
        self.assertIn("Extraguild", out)
        self.assertNotIn("#/guilds/extraguild", out)

    def test_saved_and_stale_copies_say_so_beside_the_age(self):
        saved = text(render(ready(saved=True))["markup"])
        self.assertRegex(saved, r"Saved copy\. Data generated 12s ago")
        stale = text(render(ready(failures=2))["markup"])
        self.assertRegex(stale, r"Stale data\. Data generated 12s ago")
        self.assertIn("The latest read did not answer.", stale)

    def test_server_text_is_escaped_and_long_names_stay_whole(self):
        data = payload()
        evil = '<img src=x onerror="alert(1)">'
        long_name = "A" * 80
        data["data"]["attention"][0]["subject"] = evil
        data["data"]["attention"][0]["problem"] = "<script>alert(1)</script>"
        data["data"]["guilds"][0]["name"] = long_name
        data["data"]["runs"][0]["place"] = evil
        out = render(ready(data))["markup"]
        self.assertNotIn("<img", out)
        self.assertNotIn("<script", out)
        self.assertIn("&lt;img", out)
        self.assertIn(long_name, out)

    def test_ten_changing_draws_never_duplicate_a_section(self):
        payloads = []
        for i in range(10):
            data = payload()
            data["version"] = "synthetic-%d" % i
            data["data"]["realm"]["verdict"]["label"] = "Verdict %d." % i
            data["data"]["runs"] = [run(7 + i)] if i % 2 else []
            data["data"]["attention_total"] = i
            payloads.append(data)
        script = CLOCK + (
            "const payloads = %s;\n"
            "console.log(JSON.stringify(payloads.map((data) => "
            "M.default.render({get: () => ({data, at: %d, error: null, "
            "failures: 0, loading: false, saved: false})}).s)));"
        ) % (json.dumps(payloads), NOW * 1000)
        draws = node_module("views/nextnow.js", script)
        self.assertEqual(len(draws), 10)
        for i, out in enumerate(draws):
            self.assertIn("Verdict %d." % i, out)
            for section in ("attention", "guilds", "runs", "families", "recent-runs"):
                self.assertEqual(out.count('data-section="%s"' % section), 1, section)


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
M.saveLastPage("#/next/now");
M.saveLastPage("#/next");
M.saveLastPage("#/operator");
const saved = M.lastPage();
mem.set("overseer.last", "#/next/now");
console.log(JSON.stringify([saved, M.lastPage()]));
"""
        self.assertEqual(node_module("store.js", script), ["#/now", ""])


class TheStylesheet(unittest.TestCase):
    CSS = (HERE / "app" / "views" / "nextnow.css").read_text(encoding="utf-8")
    JS = (HERE / "app" / "views" / "nextnow.js").read_text(encoding="utf-8")

    def test_repo_tokens_coarse_targets_and_wrapping_only(self):
        # A touch screen behind a fine primary pointer, and a phone width
        # with no coarse pointer reported, still get real touch targets.
        self.assertIn("@media (any-pointer: coarse), (max-width: 559.98px)", self.CSS)
        self.assertNotIn("@media (pointer: coarse)", self.CSS)
        self.assertRegex(
            self.CSS,
            r"(?s)\.nextnow \.nn-partial,[^}]*\.nextnow \.state \{[^}]*overflow-wrap: anywhere",
        )
        self.assertIn("min-width: 44px", self.CSS)
        self.assertIn("min-height: 44px", self.CSS)
        self.assertIn("content-visibility: auto", self.CSS)
        self.assertIn("overflow-wrap: anywhere", self.CSS)
        self.assertIn("minmax(min(100%, 320px), 1fr)", self.CSS)
        self.assertNotRegex(
            self.CSS, r"#[0-9a-fA-F]{3,8}\b|oklch\(|tailwind|transition|animation"
        )
        self.assertNotRegex(self.JS, r"fetch\(|XMLHttpRequest|data-stream|<video|react")
        self.assertTrue(self.CSS.isascii())
        self.assertTrue(self.JS.isascii())


if __name__ == "__main__":
    unittest.main()
