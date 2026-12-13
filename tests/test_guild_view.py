"""The Guild view (app/views/guild.js): the Chronicle's chat feed (#570).

Rendered under node from canned reads, the way test_measured_views.py renders
its views: one ask in each state, and the state badge shows on every one.
"""

import json
import pathlib
import shutil
import subprocess
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"

REALM = {
    "families": [{"key": "Grug", "names": ["Grug"]}],
    "guilds": [{"name": "Cave", "family": "Grug"}],
}

SEED = {
    "/api/v2/guild?guild=cave": {
        "guild": "Cave",
        "count": 1,
        "gaining": [],
        "deaths": {"ghosts": [], "total": 0},
        "class_quests": {"done": 0, "open": 0, "blocked": 0},
        "online": 1,
        "faction": "Alliance",
    },
    "/api/guildruns": [],
    "/api/v2/chronicle?guild=cave": {"items": []},
    "/api/loot": {
        "stories": [
            {
                "guild": "Cave",
                "at": "2026-11-01T17:29:12",
                "line": "Sogg won Buzzer Blade on a need roll from Sneed's "
                "Shredder in The Deadmines and equipped it.",
                "item": {"entry": 5196, "name": "Buzzer Blade", "quality": 3},
            }
        ],
        "empty": "none",
        "basis": "",
    },
    "/api/recap": {"families": []},
    "/api/council": {"families": []},
    "/api/guildchat?guild=Cave": {
        "guild": "Cave",
        "guilds": ["Cave"],
        "ready": True,
        "asks": [
            {
                "id": 1,
                "asker": "A",
                "said": "open ask",
                "created_at": "2026-10-04 12:00:00",
                "state": "open",
                "answers": [],
                "run": None,
            },
            {
                "id": 2,
                "asker": "B",
                "said": "filled ask",
                "created_at": "2026-10-04 12:00:00",
                "state": "filled",
                "answers": [{"member": "C", "said": "yes", "created_at": "x"}],
                "run": None,
            },
            {
                "id": 3,
                "asker": "D",
                "said": "ran ask",
                "created_at": "2026-10-04 12:00:00",
                "state": "ran",
                "answers": [{"member": "E", "said": "yes"}],
                "run": {
                    "outcome": "cleared",
                    "state": "ended",
                    "bosses_done": 1,
                    "bosses_total": 1,
                },
            },
            {
                "id": 4,
                "asker": "F",
                "said": "expired ask",
                "created_at": "2026-10-04 12:00:00",
                "state": "expired",
                "answers": [{"member": "G", "said": "late"}],
                "run": None,
            },
            {
                "id": 5,
                "asker": "H",
                "said": "unentered ask",
                "created_at": "2026-10-04 12:00:00",
                "state": "ran",
                "answers": [{"member": "I", "said": "yes"}],
                "run": {"outcome": "not entered", "state": "ended"},
            },
            {
                "id": 6,
                "asker": "J",
                "said": "short ask",
                "created_at": "2026-10-04 12:00:00",
                "state": "ran",
                "answers": [{"member": "K", "said": "yes"}],
                "run": {
                    "outcome": "cleared",
                    "state": "ended",
                    "bosses_done": 5,
                    "bosses_total": 6,
                },
            },
        ],
    },
    "/api/v2/achievements?guild=cave": {"items": [], "guilds": ["Cave"]},
}


def render(seed=None, tab="chronicle", failed=None):
    seed = SEED if seed is None else seed
    failed = set(failed or ())
    hash_ = "#/guilds/cave" if tab == "progress" else "#/guilds/cave/" + tab
    view_uri = (APP / "views" / "guild.js").as_uri()
    code = (
        "globalThis.window = {setTimeout: (f) => f(), addEventListener() {},"
        " matchMedia: () => ({matches: false})};\n"
        "globalThis.location = {hash: %s};\n"
        "globalThis.document = {querySelector: () => null, addEventListener() {}};\n"
        "globalThis.history = {replaceState() {}};\n"
        "const FAM = await import(new URL('../families.js', %s).href);\n"
        "FAM.learn(%s);\n"
        "const API = await import(new URL('../api.js', %s).href);\n"
        "const SEED_DATA = %s;\n"
        "const FAILED = new Set(%s);\n"
        "globalThis.fetch = async (url) => {\n"
        "  if (FAILED.has(url)) return {ok: false, status: 503, text: async () => 'fail'};\n"
        "  return {ok: true, status: 200, text: async () => JSON.stringify(SEED_DATA[url])};\n"
        "};\n"
        "await Promise.all(Object.keys(SEED_DATA).concat([...FAILED]).map((p) => API.load(p)));\n"
        "const V = (await import(%s)).default;\n"
        "const out = V.render({view:'guild',section:'guild',params:{guild:'cave',tab:%s},query:{},hash:location.hash,isPhone:false,get:(p)=>API.peek(p)});\n"
        "console.log(JSON.stringify(String(out.s)));\n"
    ) % (
        json.dumps(hash_),
        json.dumps(view_uri),
        json.dumps(REALM),
        json.dumps(view_uri),
        json.dumps(seed),
        json.dumps(sorted(failed)),
        json.dumps(view_uri),
        json.dumps(tab),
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


def summary_of(out):
    start = out.index('<p class="summary')
    end = out.index("</p>", start)
    return out[start:end]


def asks(out):
    """Each ask's rendered block, keyed by what the asker said."""
    blocks = out.split('<div class="g-chat">')[1:]
    return {
        said: b
        for b in blocks
        for said in (
            "open ask",
            "filled ask",
            "ran ask",
            "expired ask",
            "unentered ask",
            "short ask",
        )
        if said in b
    }


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's views")
class TheGuildChatFeed(unittest.TestCase):
    def test_state_badge_on_every_ask(self):
        got = asks(render())
        want = {
            "open ask": ("accent", "open"),
            "filled ask": ("ok", "filled"),
            "ran ask": ("ok", "ran"),
            "unentered ask": ("ok", "ran"),
            "short ask": ("ok", "ran"),
            "expired ask": ("warn", "expired"),
        }
        self.assertEqual(set(got), set(want))
        for said, (tone, st) in want.items():
            with self.subTest(ask=said):
                self.assertIn(
                    'g-ask-state" data-gt="%s">%s</span>' % (tone, st), got[said]
                )

    def test_filled_and_expired_asks_with_answers_still_show_their_state(self):
        got = asks(render())
        for said, st in (("filled ask", "filled"), ("expired ask", "expired")):
            with self.subTest(ask=said):
                self.assertNotIn("No answer", got[said])
                self.assertIn(">%s</span>" % st, got[said])

    def test_a_run_with_bosses_left_is_not_called_cleared(self):
        self.assertIn(
            "The run finished, 5 of 6 bosses</a>", asks(render())["short ask"]
        )

    def test_a_run_that_never_went_in_reads_as_a_sentence(self):
        self.assertIn("The run never went in</a>", asks(render())["unentered ask"])

    def test_a_loot_line_holds_the_item_link_where_it_names_the_item(self):
        rendered = render()
        self.assertIn("Sogg won <a ", rendered)
        self.assertIn(
            "Buzzer Blade</span></a> on a need roll from Sneed&#39;s Shredder",
            rendered,
        )
        self.assertNotIn("Sogg won Buzzer Blade", rendered)

    def test_run_link_renders_for_an_ask_that_ran(self):
        got = asks(render())
        self.assertIn("The run cleared, 1 of 1 bosses</a>", got["ran ask"])


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's views")
class TheGuildTabSummaries(unittest.TestCase):
    def _guild_payload(self, blocked=2, ghosts=1):
        return {
            "guild": "Cave",
            "count": 4,
            "online": 3,
            "faction": "Alliance",
            "gaining": [{"name": "Grug"}],
            "deaths": {
                "total": 2,
                "ghosts": [{"name": "Og", "killer": "Wolf", "where": "Elwynn"}]
                if ghosts
                else [],
                "killers": [],
            },
            "class_quests": {"done": 10, "open": 3, "blocked": blocked, "rows": []},
            "dungeons": [],
            "members": [
                {"name": "Grug", "level": 60, "class": "Warrior", "ghost": False},
                {"name": "Ugga", "level": 50, "class": "Priest", "ghost": False},
                {"name": "Grog", "level": 40, "class": "Paladin", "ghost": False},
                {"name": "Og", "level": 30, "class": "Mage", "ghost": bool(ghosts)},
            ],
        }

    def test_progress_summary_includes_stuck_blocked_and_ghosts(self):
        seed = {
            "/api/v2/guild?guild=cave": self._guild_payload(blocked=2, ghosts=1),
            "/api/v2/roster": {
                "members": [
                    {"name": "Grug", "guild": "Cave", "stuck": True},
                    {"name": "Ugga", "guild": "Cave", "stuck": False},
                ],
                "checked_at": 1,
            },
        }
        line = summary_of(render(seed=seed, tab="progress"))
        self.assertIn("Cave: median level 50", line)
        self.assertIn("1 of 4 reached a new level in the last 24 hours", line)
        self.assertIn("1 stuck member", line)
        self.assertIn("2 blocked class quests", line)
        self.assertIn("1 ghost now", line)

    def test_progress_summary_reports_failed_roster_as_not_measured(self):
        seed = {
            "/api/v2/guild?guild=cave": self._guild_payload(blocked=0, ghosts=0),
        }
        line = summary_of(render(seed=seed, tab="progress", failed={"/api/v2/roster"}))
        self.assertIn('stuck <span class="unmeasured">not measured</span>', line)
        self.assertIn("no blocked class quests", line)
        self.assertNotIn("0 stuck", line)

    def test_runs_summary_reports_active_seat_gaps_and_recent_outcomes(self):
        seed = {
            "/api/v2/guild?guild=cave": self._guild_payload(blocked=0, ghosts=0),
            "/api/guildruns": {
                "active": [
                    {
                        "id": 10,
                        "guild": "Cave",
                        "place": "Scarlet Monastery (Armory)",
                        "run_state": "inside",
                        "bosses_done": 2,
                        "bosses_total": 4,
                    }
                ],
                "recent": [
                    {
                        "id": 9,
                        "guild": "Cave",
                        "place": "The Deadmines",
                        "run_state": "cleared",
                        "bosses_done": 5,
                        "bosses_total": 5,
                    },
                    {
                        "id": 8,
                        "guild": "Cave",
                        "place": "The Deadmines",
                        "run_state": "cleared",
                        "bosses_done": 5,
                        "bosses_total": 5,
                    },
                    {
                        "id": 7,
                        "guild": "Cave",
                        "place": "Shadowfang Keep",
                        "run_state": "wiped",
                        "bosses_done": 1,
                        "bosses_total": 6,
                    },
                ],
            },
            "/api/guildseats": {
                "guilds": [
                    {
                        "guild": "Cave",
                        "doors": [
                            {
                                "place": "The Deadmines",
                                "floor": 17,
                                "ceiling": 26,
                                "carry_floor": 24,
                                "tanks": 4,
                                "healers": 3,
                            },
                            {
                                "place": "Blackrock Depths",
                                "floor": 52,
                                "ceiling": 60,
                                "carry_floor": 58,
                                "tanks": 0,
                                "healers": 1,
                            },
                            {
                                "place": "Scholomance",
                                "floor": 58,
                                "ceiling": 60,
                                "carry_floor": 60,
                                "tanks": 1,
                                "healers": 0,
                            },
                        ],
                    }
                ]
            },
        }
        line = summary_of(render(seed=seed, tab="runs"))
        self.assertIn("1 group inside Scarlet Monastery (Armory)", line)
        self.assertIn("2 dungeon doors missing a tank or healer", line)
        self.assertIn("3 recent runs (2 cleared, 1 wiped)", line)

    def test_runs_summary_reports_failed_reads_as_not_measured(self):
        seed = {
            "/api/v2/guild?guild=cave": self._guild_payload(blocked=0, ghosts=0),
        }
        line = summary_of(
            render(
                seed=seed,
                tab="runs",
                failed={"/api/guildruns", "/api/guildseats"},
            )
        )
        self.assertIn('runs <span class="unmeasured">not measured</span>', line)
        self.assertIn(
            'dungeon seats <span class="unmeasured">not measured</span>', line
        )

    def test_chronicle_summary_reports_groups_events_loot_and_open_asks(self):
        line = summary_of(render(seed=SEED, tab="chronicle"))
        self.assertIn("no group out now", line)
        self.assertIn("0 chronicle events", line)
        self.assertIn("1 loot story", line)
        self.assertIn("1 open chat ask", line)

    def test_chronicle_summary_reports_missing_reads_as_not_measured(self):
        seed = {
            "/api/v2/guild?guild=cave": self._guild_payload(blocked=0, ghosts=0),
        }
        line = summary_of(
            render(
                seed=seed,
                tab="chronicle",
                failed={
                    "/api/guildruns",
                    "/api/v2/chronicle?guild=cave",
                    "/api/loot",
                    "/api/guildchat?guild=Cave",
                },
            )
        )
        self.assertIn(
            'active groups <span class="unmeasured">not measured</span>', line
        )
        self.assertIn(
            'chronicle events <span class="unmeasured">not measured</span>', line
        )
        self.assertIn('loot <span class="unmeasured">not measured</span>', line)
        self.assertIn(
            'guild chat asks <span class="unmeasured">not measured</span>', line
        )

    def test_structured_page_head_slots_and_tones_across_tabs(self):
        # Progress with ghosts -> bad tone, structured pageHead slots
        seed_bad = {
            "/api/v2/guild?guild=cave": self._guild_payload(blocked=0, ghosts=1),
            "/api/v2/roster": {"members": []},
        }
        out_bad = render(seed=seed_bad, tab="progress")
        self.assertIn('<header class="page-head g-head">', out_bad)
        self.assertIn('<div class="page-head-row">', out_bad)
        self.assertIn('<span class="page-head-aside">', out_bad)
        self.assertIn('<div class="page-head-actions">', out_bad)
        self.assertIn('data-tone="bad"', summary_of(out_bad))

        # Progress with zero stuck, zero blocked, zero ghosts -> ok tone
        seed_ok = {
            "/api/v2/guild?guild=cave": self._guild_payload(blocked=0, ghosts=0),
            "/api/v2/roster": {"members": []},
        }
        out_ok = render(seed=seed_ok, tab="progress")
        self.assertIn('data-tone="ok"', summary_of(out_ok))

        # Chronicle with open asks -> warn tone
        out_chron = render(seed=SEED, tab="chronicle")
        self.assertIn('data-tone="warn"', summary_of(out_chron))

    def test_failed_guild_read_renders_not_measured_summary(self):
        out = render(seed={}, tab="progress", failed={"/api/v2/guild?guild=cave"})
        line = summary_of(out)
        self.assertIn('data-tone="bad"', line)
        self.assertIn(
            'Guild status is <span class="unmeasured">not measured</span>', line
        )


if __name__ == "__main__":
    unittest.main()
