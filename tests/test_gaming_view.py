"""The gaming section view (app/views/gaming.js) and its route, for #2075.

Rendered under node from the shapes the existing reads really return. No new
data source: families, realm, roster, loot and recap are the existing reads.
"""

import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"
NOW = 1793530800000  # 2026-11-01T11:00:00Z, 1h after fixture timestamps
STORY = (
    "Avenah looted Staff from Boss in Blackrock Depths and gave it to Grog "
    "by overseer command, then Grog equipped it."
)

REALM = {
    "families": [{"key": "Grug", "names": ["Grug"]}, {"key": "Zug", "names": ["Zug"]}],
    "guilds": [
        {"name": "Cave", "family": "Grug"},
        {"name": "Bonkers", "family": "Zug"},
    ],
}

READS = {
    "/api/realm": REALM,
    "/api/family?family=Grug": {
        "family": "Grug",
        "members": [
            {
                "name": "Grug",
                "level": 42,
                "class": "Warrior",
                "present": True,
                "zone": "Elwynn",
                "condition": "ok",
            },
            {"name": "Wug", "class": "Mage", "present": False},
        ],
    },
    "/api/family?family=Zug": {
        "family": "Zug",
        "members": [
            {"name": "Zug", "class": "Druid", "present": False},
        ],
    },
    "/api/v2/roster": {
        "checked_at": 1700000000,
        "members": [
            {
                "name": "Grug",
                "level": 42,
                "class": "Warrior",
                "guild": "Cave",
                "online": True,
                "doing": "Following the head",
            },
            {
                "name": "Wug",
                "level": 17,
                "class": "Mage",
                "guild": "Cave",
                "online": False,
            },
            {"name": "A", "level": 60, "guild": "Cave", "online": False},
            {"name": "C", "level": 60, "guild": "Cave", "online": False},
            {
                "name": "Zug",
                "level": 60,
                "class": "Druid",
                "guild": "Bonkers",
                "online": False,
            },
            {"name": "B", "level": 60, "guild": "Bonkers", "online": False},
            {"name": "Unassigned", "level": 60, "online": False},
        ],
    },
    "/api/loot": {
        "stories": [
            {
                "item": {
                    "entry": 123,
                    "name": "Staff",
                    "quality": 4,
                    "quality_name": "epic",
                },
                "guild": "Cave",
                "line": STORY,
                "at": "2026-11-01T10:00:00",
            },
            {
                "item": {"name": "Rare", "quality": 3},
                "guild": "Cave",
                "line": "Sogg looted Rare.",
                "at": "2026-11-01T09:00:00",
            },
        ]
    },
    "/api/v2/chronicle": {
        "items": [
            {
                "kind": "first_kill",
                "at": 1793527200,
                "guild": "Cave",
                "text": "Grug landed the family's first kill of Hogger.",
            },
            {
                "kind": "clear",
                "at": 1793527100,
                "guild": "Bonkers",
                "text": "Bonkers cleared Blackrock Depths, 6 of 6 bosses down.",
            },
            {
                "kind": "level",
                "at": 1793527000,
                "guild": "Cave",
                "text": "Reached a new level: Grug 55 and Wug 58.",
            },
            {
                "kind": "level",
                "at": 1793526900,
                "guild": "Cave",
                "text": "Wug reached level 44.",
            },
        ]
    },
    "/api/recap": {
        "family": "Grug",
        "live": True,
        "headline": "Grug is in Blackrock Depths",
        "run": {
            "id": 42,
            "dungeon": "Blackrock Depths",
            "leader": "Grug",
            "started_at": "2026-11-01T10:00:00",
        },
        "party_line": "5 inside",
        "progress": {"line": "2 of 6 bosses down"},
    },
}


def run(module, script):
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "app"
        shutil.copytree(APP, root)
        (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        code = (
            "globalThis.window = {setTimeout: (f) => f()};\n"
            "const F = await import(%s); F.learn(%s);\n"
            "const NS = await import(%s);\n"
            "const M = NS; const V = NS.default || NS;%s"
        ) % (
            json.dumps((root / "families.js").as_uri()),
            json.dumps(REALM),
            json.dumps((root / module).as_uri()),
            script,
        )
        out = subprocess.run(
            [shutil.which("node"), "--input-type=module", "-e", code],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def render(
    error_path=None,
    ats=None,
    saved_path=None,
    missing_path=None,
    overrides=None,
    loading_paths=None,
):
    reads = {}
    loading_set = set(loading_paths or [])
    for path, data in READS.items():
        if path in loading_set:
            reads[path] = {
                "at": 0,
                "error": None,
                "failures": 0,
                "saved": False,
                "loading": True,
            }
            continue
        entry = {
            "at": (ats or {}).get(path, NOW),
            "error": None,
            "failures": 0,
            "saved": path == saved_path,
            "loading": False,
        }
        if path != missing_path:
            entry["data"] = (overrides or {}).get(path, data)
        if path == error_path:
            entry["error"] = "no answer"
            entry["failures"] = 1
        reads[path] = entry
    script = (
        "Date.now = () => %d;\n"
        "const reads = %s;\n"
        "const ctx = {view:'gaming', section:'gaming', params:{}, query:{}, hash:'#/gaming', "
        "get:(p)=> reads[p] || {data: undefined, at: 0, error: null, loading: true}};\n"
        "console.log(JSON.stringify({reads: V.reads(ctx), every: V.every, "
        "html: String(V.render(ctx).s || V.render(ctx))}));"
    ) % (NOW, json.dumps(reads))
    return run("views/gaming.js", script)


@unittest.skipUnless(shutil.which("node"), "node is needed")
class GamingView(unittest.TestCase):
    def test_reads_cover_every_source_and_refresh_daily(self):
        got = render()
        for path in READS:
            self.assertIn(path, got["reads"])
        self.assertEqual(got["every"], 86400000)

    def test_renders_both_families_with_real_levels_and_activity(self):
        html = render()["html"]
        self.assertIn("Grug", html)
        self.assertIn("Zug", html)
        self.assertIn("Elwynn, Following the head", html)
        self.assertIn("L60", html)
        self.assertIn("offline", html)

    def test_a_guild_counts_its_level_60s_and_calls_nobody_raid_ready(self):
        html = render()["html"]
        self.assertIn("Cave", html)
        self.assertIn("Bonkers", html)
        self.assertIn("2 at level 60", html)
        self.assertIn("4 members", html)
        self.assertIn("2 members", html)
        self.assertNotIn("3 at level 60", html)
        self.assertNotIn("raid-ready", html)
        self.assertNotIn("needed", html)

    def test_major_moments_render_the_full_story_source_time_and_chronicle_link(self):
        html = render()["html"]
        self.assertIn(STORY, html)
        self.assertIn("Cave Chronicle 1h ago", html)
        self.assertNotIn("2026-11-01T10:00:00", html)
        self.assertIn("#/guilds/cave/chronicle?kind=loot", html)
        self.assertNotIn("Rare", html)

    def test_major_moments_render_first_kills_clears_and_level_milestones(self):
        html = render()["html"]
        self.assertIn("Grug landed the family&#39;s first kill of Hogger.", html)
        self.assertIn("Bonkers cleared Blackrock Depths, 6 of 6 bosses down.", html)
        self.assertIn("Reached a new level: Grug 55 and Wug 58.", html)
        self.assertIn(">First kill</span>", html)
        self.assertIn(">Dungeon clear</span>", html)
        self.assertIn(">Level milestone</span>", html)
        self.assertIn("#/guilds/cave/chronicle?kind=levels", html)
        self.assertIn("#/guilds/bonkers/chronicle?kind=levels", html)
        self.assertNotIn("Wug reached level 44.", html)

    def test_recap_supplies_the_latest_run_card_and_run_link(self):
        html = render()["html"]
        self.assertIn("Grug is in Blackrock Depths", html)
        self.assertIn("2 of 6 bosses down", html)
        self.assertIn("#/runs/42", html)
        self.assertIn(">Open run recap</a>", html)
        self.assertNotIn("Open the overseer story", html)
        self.assertIn('<span class="muted">1h ago</span>', html)

    def test_last_sync_is_the_oldest_read_not_the_newest_answer(self):
        html = render(ats={"/api/loot": NOW - 5000})["html"]
        self.assertIn("Last sync 5s ago", html)
        self.assertNotIn("Last sync 0s ago", html)
        self.assertNotIn("2026-11-01T", html)
        self.assertNotIn("stale", html.lower())

    def test_failed_read_keeps_the_last_good_data_and_marks_it_stale(self):
        html = render(error_path="/api/loot")["html"]
        self.assertIn(
            "stale: showing the last good data because a daily refresh failed", html
        )
        self.assertIn(STORY, html)
        self.assertIn("Last sync 0s ago", html)
        self.assertNotIn("2026-11-01T", html)

    def test_saved_data_is_labelled_until_the_world_confirms_it(self):
        html = render(saved_path="/api/loot")["html"]
        self.assertIn("showing the copy saved on this device", html)
        self.assertIn(STORY, html)

    def test_a_first_failure_does_not_claim_a_successful_sync(self):
        html = render(error_path="/api/loot", missing_path="/api/loot")["html"]
        self.assertIn("Last sync not yet completed", html)
        self.assertIn("The world did not answer", html)

    def test_a_partial_failed_first_sync_keeps_available_moments_and_marks_them_stale(
        self,
    ):
        html = render(error_path="/api/loot", missing_path="/api/loot")["html"]
        self.assertIn("stale: showing available data after a failed read", html)
        self.assertIn("Grug landed the family&#39;s first kill of Hogger.", html)
        self.assertIn("Bonkers cleared Blackrock Depths, 6 of 6 bosses down.", html)

    def test_header_summary_shows_live_plain_language_status_in_normal_state(self):
        html = render()["html"]
        self.assertIn(
            '<p class="summary summary-ok" data-tone="ok">Grug is in Blackrock Depths. '
            "4 members at level 60 across 2 guilds, 4 major moments.</p>",
            html,
        )
        self.assertNotIn("from the overseer reads", html)
        self.assertNotIn("\u2014", html)

    def test_header_summary_leads_with_warning_when_stale_or_failed(self):
        failed_html = render(error_path="/api/loot")["html"]
        self.assertIn(
            '<p class="summary summary-warn" data-tone="warn">Refresh failed, showing stale data. '
            "Grug is in Blackrock Depths. "
            "4 members at level 60 across 2 guilds, 4 major moments.</p>",
            failed_html,
        )
        overdue_html = render(ats={"/api/loot": NOW - 86400000})["html"]
        self.assertIn(
            '<p class="summary summary-warn" data-tone="warn">Daily refresh is overdue, showing stale data. '
            "Grug is in Blackrock Depths. "
            "4 members at level 60 across 2 guilds, 4 major moments.</p>",
            overdue_html,
        )

    def test_header_summary_shows_loading_status_while_initial_reads_load(self):
        html = render(loading_paths=["/api/loot"])["html"]
        self.assertIn('<p class="summary">Reading gaming status...</p>', html)

    def test_header_summary_skips_unmeasured_guild_readiness(self):
        html = render(error_path="/api/v2/roster", missing_path="/api/v2/roster")[
            "html"
        ]
        self.assertIn(
            '<p class="summary summary-warn" data-tone="warn">Refresh failed, showing stale data. '
            "Grug is in Blackrock Depths. 4 major moments.</p>",
            html,
        )
        self.assertNotIn("at level 60 across", html)

    def test_header_summary_shows_not_measured_when_all_reads_fail(self):
        got = run(
            "views/gaming.js",
            "const err = {data: undefined, at: 0, error: 'HTTP 503', failures: 1, loading: false};\n"
            "const c = {view: 'gaming', section: 'gaming', params: {}, query: {}, hash: '#/gaming',\n"
            "  isPhone: false, get: () => err};\n"
            "console.log(JSON.stringify(V.render(c).s));",
        )
        self.assertIn('<p class="summary summary-bad" data-tone="bad">', got)
        self.assertIn("not measured", got)

    def test_missing_source_time_renders_not_measured(self):
        recap_no_time = {
            **READS["/api/recap"],
            "run": {
                "id": 42,
                "dungeon": "Blackrock Depths",
                "leader": "Grug",
                "started_at": "",
            },
        }
        html = render(overrides={"/api/recap": recap_no_time})["html"]
        self.assertIn('<span class="unmeasured">source time not measured</span>', html)


@unittest.skipUnless(shutil.which("node"), "node is needed")
class GamingRoute(unittest.TestCase):
    def test_gaming_resolves_and_is_a_section(self):
        got = run(
            "router.js",
            "console.log(JSON.stringify([M.resolve(M.parse('#/gaming')), M.SECTIONS]));",
        )
        self.assertEqual(got[0], {"view": "gaming", "section": "gaming", "params": {}})
        self.assertIn("gaming", got[1])


if __name__ == "__main__":
    unittest.main()
