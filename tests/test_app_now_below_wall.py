"""Now below the wall, after the Stitch port: one runs list, one needs
surface, a watcher line, and the guild progress foot.

Renders the Now view under node from fixed reads and pins:
- each live run and each problem count appears exactly once on Now;
- there is no fold: no campaigns block, no last-roll block and no second
  problem statement below the families;
- on phone the head block (realm verdict and needs chips) sits above the
  families;
- the watcher is one line naming the payload's worst attention row, or
  its worded not-measured state; the spectate camera card is gone;
- guild progress is one foot row per covered guild, its counts worded as
  seats at level 60 and fire resistance, never "ready";
- the ported live run card keeps boss pips, seat chips, duration and
  emphasised deaths (the Jump in spectate action did not port).
"""

import html.parser
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"
NOW_CSS = (APP / "views" / "now.css").read_text(encoding="utf-8")

NODE = shutil.which("node")
needs_node = unittest.skipIf(NODE is None, "node is not on PATH")

RENDER = r"""
const noop = () => {};
const fixture = JSON.parse(process.argv[2]);
globalThis.window = globalThis;
globalThis.addEventListener = noop;
globalThis.matchMedia = () => ({ matches: !!fixture.narrow, addEventListener: noop });
globalThis.localStorage = { getItem: () => null, setItem: noop };
globalThis.document = {
  addEventListener: noop, removeEventListener: noop,
  querySelector: () => null, querySelectorAll: () => [], getElementById: () => null,
  createElement: () => ({ style: {}, setAttribute: noop, appendChild: noop }),
  documentElement: { setAttribute: noop, getAttribute: () => null },
  head: { appendChild: noop }, body: { appendChild: noop },
};
const { learn } = await import("./app/families.js");
learn({
  families: fixture.families.map((key) => ({ key })),
  guilds: fixture.guilds || [],
});
const now = (await import("./app/views/now.js")).default;
const waiting = { data: undefined, at: 0, error: null, loading: true };
const get = (path) => (path in fixture.reads
  ? { data: fixture.reads[path], at: 1000, error: null, loading: false }
  : waiting);
const out = now.render({
  get,
  isPhone: !!fixture.narrow,
  previousVisit: 0,
  params: {},
  query: {},
});
console.log(JSON.stringify(String(out && out.s !== undefined ? out.s : out)));
process.exit(0);
"""


def render(reads, families=("Grug", "Zug"), guilds=(), narrow=False):
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        shutil.copytree(APP, root / "app")
        (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        (root / "run.js").write_text(RENDER, encoding="utf-8")
        out = subprocess.run(
            [
                NODE,
                str(root / "run.js"),
                json.dumps(
                    {
                        "families": list(families),
                        "guilds": list(guilds),
                        "reads": reads,
                        "narrow": narrow,
                    }
                ),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout.strip().splitlines()[-1])


class Node:
    def __init__(self, tag, attrs, parent):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parent = parent
        self.children = []
        self.text = []

    @property
    def classes(self):
        return (self.attrs.get("class") or "").split()

    def walk(self):
        for c in self.children:
            yield c
            yield from c.walk()

    def all_text(self):
        return "".join(self.text) + "".join(c.all_text() for c in self.children)


VOID = {"br", "img", "input", "meta", "link", "hr", "source", "wbr"}


class Tree(html.parser.HTMLParser):
    def __init__(self, markup):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", [], None)
        self.at = self.root
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        n = Node(tag, attrs, self.at)
        self.at.children.append(n)
        if tag not in VOID:
            self.at = n

    def handle_endtag(self, tag):
        n = self.at
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:
            self.at = n.parent

    def handle_data(self, data):
        self.at.text.append(data)

    def find(self, cls):
        return [n for n in self.root.walk() if cls in n.classes]


def milestone(key, label, have, want):
    return {
        "key": key,
        "label": label,
        "unit": "seats",
        "have": have,
        "want": want,
        "percent": 0,
        "measured": True,
        "unread": False,
        "seats_short": max(want - have, 0),
    }


def full_reads():
    run = {
        "id": 285,
        "guild": "Bonkers",
        "place": "The Deadmines",
        "keyword": "dm",
        "band": "dungeon",
        "state": "inside",
        "live": True,
        "party": [
            {"name": "Tanky", "seat": "tank", "class": "Warrior", "level": 60},
            {"name": "Healy", "seat": "healer", "class": "Priest", "level": 60},
        ],
        "bosses_done": 3,
        "bosses_total": 5,
        "named_bosses": [],
        "last_boss_at": None,
        "unverified": False,
        "deaths": 2,
        "seconds_inside": 1260,
        "started_at": None,
        "ended_at": None,
        "verdict": {"tone": "ok", "label": "Inside"},
    }
    payload = {
        "generated_at": 1000,
        "version": "v3",
        "partial": False,
        "sources": {
            "shell": {"state": "ok"},
            "eye": {"state": "ok"},
            "roster": {"state": "ok"},
            "runs": {"state": "ok"},
            "readiness": {"Cave": {"state": "ok"}, "Bonkers": {"state": "none"}},
        },
        "unknowns": [],
        "data": {
            "shell": {"families": [], "guilds": []},
            "realm": {
                "verdict": {"tone": "ok", "label": "The realm is answering"},
                "worst_tier": "REALM",
                "tiers": [{"key": "REALM", "state": "ON"}],
                "strip": [{"label": "IN WORLD", "value": "12"}],
                "honest": {},
            },
            "attention": [
                {
                    "id": "g1",
                    "kind": "ghost",
                    "severity": 90,
                    "tone": "bad",
                    "subject": "Grug",
                    "problem": "Released spirit",
                    "since": None,
                    "guild": "Cave",
                    "family": "Grug",
                    "to": {"type": "member", "id": "Grug"},
                    "life": "ghost",
                    "zone": "Stormwind",
                },
                {
                    "id": "d1",
                    "kind": "dead",
                    "severity": 80,
                    "tone": "bad",
                    "subject": "Og",
                    "problem": "Dead",
                    "since": None,
                    "guild": "Cave",
                    "family": "Grug",
                    "to": {"type": "member", "id": "Og"},
                    "life": "dead",
                    "zone": "Westfall",
                },
                {
                    "id": "s1",
                    "kind": "stuck",
                    "severity": 70,
                    "tone": "warn",
                    "subject": "Zug",
                    "problem": "a hold",
                    "since": 100,
                    "guild": "Bonkers",
                    "family": "Zug",
                    "to": {"type": "member", "id": "Zug"},
                    "zone": "Razorfen Kraul",
                    "stuck_kind": "stall",
                },
            ],
            "attention_total": 3,
            "guilds": [
                {
                    "name": "Cave",
                    "size": 81,
                    "online": 81,
                    "at_60": 59,
                    "stuck": 2,
                    "ghosts": 2,
                    "levels": {"min": 12, "median": 60, "max": 60},
                    "families": ["Grug"],
                    "active_runs": 0,
                    "readiness": {
                        "seats": 40,
                        "placed": 40,
                        "total_percent": 44,
                        "milestones": [
                            milestone("C", "40 seats at level 60", 28, 40),
                            milestone("F", "Fire resistance and supplies", 0, 40),
                        ],
                        "top_blocker": "no Attunement to the Core",
                        "attempts": [],
                    },
                },
                {
                    "name": "Bonkers",
                    "size": 92,
                    "online": 92,
                    "at_60": 69,
                    "stuck": 0,
                    "ghosts": 0,
                    "levels": {"min": 9, "median": 60, "max": 60},
                    "families": ["Zug"],
                    "active_runs": 1,
                    "readiness": None,
                },
            ],
            "runs": [run],
            "families": [
                {
                    "key": "Grug",
                    "leader": "Grug",
                    "guild": "Cave",
                    "members": [],
                    "online": 5,
                    "levels": {},
                    "stalled": False,
                    "blocker": None,
                    "since": None,
                    "verdict": {"tone": "ok", "label": "Moving"},
                },
                {
                    "key": "Zug",
                    "leader": "Zug",
                    "guild": "Bonkers",
                    "members": [],
                    "online": 5,
                    "levels": {},
                    "stalled": True,
                    "blocker": "bags full",
                    "since": 100,
                    "verdict": {"tone": "bad", "label": "Stalled"},
                },
            ],
            "recent_runs": [],
        },
    }
    return {
        "/api/v3/now": payload,
        "/api/agenda?family=Grug": {
            "family": "Grug",
            "headline": "Running The Deadmines",
            "queue": {
                "line": "Queue: The Deadmines x3",
                "done": 1,
                "entries": [{"place": "The Deadmines", "runs": 3, "status": "active"}],
            },
            "detail": [],
            "stalled": False,
            "stall_line": "",
            "moved_seconds": 120,
        },
        "/api/agenda?family=Zug": {
            "family": "Zug",
            "headline": "Walking to Razorfen Kraul",
            "queue": {"line": "", "done": 0, "entries": []},
            "detail": [],
            "stalled": True,
            "stall_line": "No progress for 2 hours.",
            "moved_seconds": 7200,
        },
    }


@needs_node
class SingleStatementRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.markup = render(full_reads(), families=("Grug", "Zug"))
        cls.tree = Tree(cls.markup)

    def test_each_live_run_appears_once_in_live_now_with_rich_card(self):
        # Run 285 links once in the inside chip and once in Live now.
        self.assertEqual(self.markup.count("#/runs/285"), 2)
        (live,) = self.tree.find("sp-live")
        (heading,) = [n for n in live.walk() if n.tag == "h2"]
        self.assertIn("1", heading.all_text())
        cards = [n for n in live.walk() if "sp-live-group" in n.classes]
        self.assertEqual(len(cards), 1)
        card = cards[0]
        # The dungeon, then the guild, boss pips, seat chips, duration, emphasised deaths.
        self.assertIn("The Deadmines", card.all_text())
        (guild,) = [n for n in card.walk() if "lr-guild" in n.classes]
        self.assertEqual(guild.all_text(), "Bonkers")
        self.assertTrue([n for n in card.walk() if "pips" in n.classes])
        self.assertTrue([n for n in card.walk() if "seat-chips" in n.classes])
        self.assertIn("21m inside", card.all_text())
        deaths = [n for n in card.walk() if "sp-deaths" in n.classes]
        self.assertEqual(len(deaths), 1)
        self.assertIn("2 deaths", deaths[0].all_text())
        # The Jump in spectate action did not port with the section.
        self.assertNotIn("data-spectate-run", self.markup)

    def test_there_is_no_fold_and_no_second_problem_statement(self):
        self.assertEqual(self.tree.find("nfold"), [])
        self.assertNotIn("Campaigns and last roll", self.markup)
        self.assertFalse([n for n in self.tree.root.walk() if "runcard" in n.classes])
        self.assertFalse([n for n in self.tree.root.walk() if "arow" in n.classes])

    def test_each_problem_has_one_chip_link_and_one_unified_summary(self):
        # One link per problem, no duplicate Attention list or needs-note.
        self.assertEqual(self.markup.count('href="#/members?stuck=1"'), 1)
        self.assertEqual(self.markup.count('href="#/members?ghost=1"'), 1)
        self.assertEqual(self.tree.find("needs-note"), [])
        # Ghost names and longest stuck folded into the page-head summary.
        (summary,) = self.tree.find("summary")
        summary_text = summary.all_text()
        self.assertIn("1 family stalled", summary_text)
        self.assertIn("2 ghosts (Grug, Og)", summary_text)
        self.assertIn("2 stuck (longest ", summary_text)
        self.assertIn("1 leads a stalled family", summary_text)


@needs_node
class PhoneHeadLeads(unittest.TestCase):
    def test_head_block_sits_above_families_on_phone(self):
        markup = render(full_reads(), narrow=True)
        self.assertLess(markup.index("now-head"), markup.index('class="fams"'))
        self.assertLess(markup.index('class="nchips"'), markup.index('class="fams"'))


@needs_node
class WatcherLine(unittest.TestCase):
    def test_the_watcher_is_one_line_naming_the_worst_row(self):
        tree = Tree(render(full_reads()))
        lines = [n for n in tree.root.walk() if n.attrs.get("aria-label") == "Watcher"]
        self.assertEqual(len(lines), 1)
        text = lines[0].all_text()
        self.assertIn("Grug", text)
        self.assertIn("Released spirit", text)
        self.assertIn("All 3", text)
        self.assertIn('href="#/attention"', render(full_reads()))
        # The spectate camera card is gone from Now.
        self.assertEqual(tree.find("sp-stage"), [])
        self.assertNotIn("data-spectate", render(full_reads()))

    def test_the_watcher_line_is_not_measured_without_the_payload(self):
        tree = Tree(render({}))
        (line,) = [
            n for n in tree.root.walk() if n.attrs.get("aria-label") == "Watcher"
        ]
        self.assertIn("not measured", line.all_text())


@needs_node
class GuildProgressFoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.markup = render(full_reads(), families=("Grug", "Zug"))
        cls.tree = Tree(cls.markup)

    def test_the_foot_words_counts_as_level_60_never_ready(self):
        (foot,) = self.tree.find("guildfoot")
        rows = [n for n in foot.walk() if "gf-row" in n.classes]
        # Bonkers' readiness source says none: no row is invented for it.
        self.assertEqual(len(rows), 1)
        text = rows[0].all_text()
        self.assertIn("Cave", text)
        self.assertIn("28 of 40 seats at level 60", text)
        self.assertIn("fire resistance and supplies 0 of 40", text)
        self.assertIn("Top blocker: no Attunement to the Core", text)
        self.assertNotIn("ready", foot.all_text().lower().replace("readiness", ""))

    def test_a_failed_readiness_read_is_not_measured(self):
        reads = full_reads()
        p = reads["/api/v3/now"]
        p["sources"]["readiness"] = {"Cave": {"state": "failed"}}
        p["data"]["guilds"][0]["readiness"] = None
        tree = Tree(render(reads, families=("Grug", "Zug")))
        (foot,) = tree.find("guildfoot")
        self.assertIn("progress not measured", foot.all_text())
        self.assertNotIn("seats at level 60", foot.all_text())


@needs_node
class RemovedSectionsAreExchangedNotDropped(unittest.TestCase):
    """The port removed the fold's sections: the spectate camera card
    (idle and active states, its operator link and its closed fold), the
    campaigns block, the last-roll block and the guild ladder. The tests
    that pinned those sections are exchanged, not dropped: each one here
    pins the removed markup's absence and the section that replaced it
    rendering, so a regression that brings a removed section back, or
    loses its replacement, fails."""

    @classmethod
    def setUpClass(cls):
        cls.markup = render(full_reads(), families=("Grug", "Zug"))
        cls.tree = Tree(cls.markup)

    def test_no_camera_card_no_spectate_no_operator_link_watcher_line_instead(self):
        # Exchanges the three idle-camera tests: the card that said the
        # camera was on, off, or that operator actions were off is gone,
        # and the watcher is the one line that replaced it.
        self.assertEqual(self.tree.find("sp-stage"), [])
        self.assertNotIn("data-spectate", self.markup)
        operators = [
            n
            for n in self.tree.root.walk()
            if n.tag == "a" and n.attrs.get("href") == "#/operator"
        ]
        self.assertEqual(operators, [])
        lines = [
            n for n in self.tree.root.walk() if n.attrs.get("aria-label") == "Watcher"
        ]
        self.assertEqual(len(lines), 1)

    def test_no_camera_fold_and_no_camera_explanation(self):
        # Exchanges the active-card fold test: no closed <details> fold
        # carries the camera's permanent explanation any more.
        folds = [n for n in self.tree.root.walk() if n.tag == "details"]
        self.assertEqual(folds, [])
        self.assertNotIn("belongs to the camera", self.markup)

    def test_campaigns_with_a_queued_campaign_show_no_campaign_rows(self):
        # Exchanges the active-plus-summary campaigns test: Grug's agenda
        # has an active queue entry, and still no campaign row is drawn;
        # the families and the guild foot render instead.
        self.assertEqual([n for n in self.tree.root.walk() if "crow" in n.classes], [])
        self.assertIn('data-family="Grug"', self.markup)
        self.assertEqual(len(self.tree.find("guildfoot")), 1)

    def test_campaigns_with_empty_queues_show_no_campaign_rows(self):
        # Exchanges the no-campaigns collapse test: with every queue
        # empty there is still no campaigns block and no summary row.
        reads = full_reads()
        reads["/api/agenda?family=Grug"]["queue"] = {
            "line": "",
            "done": 0,
            "entries": [],
        }
        markup = render(reads, families=("Grug", "Zug"))
        tree = Tree(markup)
        self.assertEqual([n for n in tree.root.walk() if "crow" in n.classes], [])
        self.assertEqual(tree.find("nfold"), [])
        self.assertIn('data-family="Grug"', markup)
        self.assertEqual(len(tree.find("guildfoot")), 1)

    def test_last_roll_block_is_gone_and_the_foot_renders(self):
        # Exchanges the last-roll test: no shipped list and no build
        # line; the guild progress foot is the block at the page's foot.
        self.assertEqual(self.tree.find("shipped"), [])
        self.assertNotIn("Last roll", self.markup)
        self.assertNotIn("build-", self.markup)
        (foot,) = self.tree.find("guildfoot")
        rows = [n for n in foot.walk() if "gf-row" in n.classes]
        self.assertEqual(len(rows), 1)

    def test_the_ladder_is_gone_from_the_progress_surface(self):
        # Exchanges the ladder-legend test: the progress surface is the
        # guild foot, and it carries no ladder axis, key or bar.
        (foot,) = self.tree.find("guildfoot")
        for cls in ("lad-axis", "lad-key", "lad-bar"):
            self.assertEqual([n for n in foot.walk() if cls in n.classes], [], cls)
        self.assertIn("28 of 40 seats at level 60", foot.all_text())

    def test_live_cards_have_no_jump_in_action_row(self):
        # Exchanges the 44px Jump-in row test: the live run card renders
        # with no spectate action row in it.
        (live,) = self.tree.find("sp-live")
        self.assertEqual([n for n in live.walk() if "sp-live-act" in n.classes], [])
        cards = [n for n in live.walk() if "sp-live-group" in n.classes]
        self.assertEqual(len(cards), 1)
        self.assertNotIn("Jump in", self.markup)


class LayoutRules(unittest.TestCase):
    def test_ladder_axis_stays_single_line_at_390px(self):
        m = re.search(r"(?m)^\.lad-axis\s*\{([^}]*)\}", NOW_CSS)
        self.assertIsNotNone(m, ".lad-axis rule missing from now.css")
        body = m.group(1)
        self.assertIn("flex-wrap: nowrap", body)
        self.assertIn("white-space: nowrap", body)
        self.assertNotIn("flex-wrap: wrap", body)
        self.assertNotIn(".lad-axis { flex-wrap: wrap", NOW_CSS)


if __name__ == "__main__":
    unittest.main()
