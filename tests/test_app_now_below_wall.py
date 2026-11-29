"""Now below the wall (#3368): one runs list, one needs surface, a Watcher
that can act, compact campaigns and guild progress.

Renders the Now view under node from fixed reads and pins:
- each live run and each problem count appears exactly once on Now;
- the fold contains no runs block and no problem statement;
- on phone the head block (realm verdict and needs chips) sits above the families;
- the Watcher has its own headed section, a working action in the idle card,
  and accurate 3-state vocabulary (off, camera on not following anyone, off
  because operator actions are off);
- campaigns collapse idle families into one muted row (or one row total);
- guild progress is one compact card per guild with a phone-safe ladder axis.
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
SPECTATE_CSS = (APP / "views" / "spectate.css").read_text(encoding="utf-8")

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


def full_reads(
    spectate=None,
    operator_on=True,
    live=None,
    grug_queue=None,
    zug_queue=None,
):
    run = {
        "id": 285,
        "guild": "Bonkers",
        "place": "The Deadmines",
        "keyword": "dm",
        "run_state": "inside",
        "state": "inside",
        "bosses_done": 3,
        "bosses_total": 5,
        "deaths": 2,
        "seconds_inside": 1260,
        "members": [
            {"name": "Tanky", "class": "warrior", "seat": "tank"},
            {"name": "Healy", "class": "priest", "seat": "healer"},
        ],
    }
    if live is None:
        live = {
            "dungeons": [
                {
                    "kind": "dungeon",
                    "run": 285,
                    "guild": "Bonkers",
                    "title": "Bonkers in The Deadmines",
                    "place": "The Deadmines",
                    "seats": [
                        {"name": "Tanky", "seat": "tank"},
                        {"name": "Healy", "seat": "healer"},
                    ],
                    "progress": "3 of 5 bosses down, 2 deaths, 21 min inside",
                    "order": {"run": 285},
                }
            ],
            "raids": [],
            "battlegrounds": [],
        }
    if spectate is None:
        spectate = {
            "active": False,
            "run": None,
            "character": "",
            "spec": "",
            "target": "",
            "note": "",
            "expires_in": 0,
            "switch_in": 0,
            "state": "",
            "arrived": False,
            "reason": "",
            "stream": "https://stream.example.test/watcher",
        }
    return {
        "/api/eye": {
            "tiers": [{"tier": "REALM", "state": "ON"}],
            "strip": [{"label": "IN WORLD", "value": "12"}],
        },
        "/api/v2/roll": {
            "build": "build-42",
            "uptime_seconds": 3600,
            "when_seconds": 1800,
            "channel": "stable",
            "shipped": ["Fix one", "Fix two"],
        },
        "/api/agenda?family=Grug": {
            "family": "Grug",
            "headline": "Running The Deadmines",
            "queue": grug_queue
            if grug_queue is not None
            else {
                "line": "Queue: The Deadmines x3",
                "done": 1,
                "entries": [
                    {"place": "The Deadmines", "runs": 3, "status": "active"},
                    {"place": "Wailing Caverns", "runs": 2, "status": "queued"},
                ],
            },
            "detail": [],
            "stalled": False,
            "stall_line": "",
            "moved_seconds": 120,
        },
        "/api/agenda?family=Zug": {
            "family": "Zug",
            "headline": "Walking to Razorfen Kraul",
            "queue": zug_queue
            if zug_queue is not None
            else {"line": "", "done": 0, "entries": []},
            "detail": [],
            "stalled": True,
            "stall_line": "No progress for 2 hours.",
            "moved_seconds": 7200,
        },
        "/api/guildruns": {"active": [run], "recent": []},
        "/api/live": live,
        "/api/spectate": spectate,
        "/api/v2/operator": {"enabled": operator_on},
        "/api/v2/stuck": {
            "checked_at": 1000,
            "members": [
                {
                    "name": "Zug",
                    "step": "walking",
                    "blocker": "waiting",
                    "since": 100,
                    "kind": "stall",
                },
                {
                    "name": "Og",
                    "step": "bags",
                    "blocker": "bag room",
                    "since": 400,
                    "kind": "hold",
                },
            ],
        },
        "/api/v2/roster": {
            "checked_at": 1000,
            "members": [
                {"name": "Grug", "guild": "Cave", "life": "ghost", "online": True},
                {"name": "Og", "guild": "Cave", "life": "dead", "online": True},
                {"name": "Pogg", "guild": "Cave", "life": "alive", "online": True},
            ],
        },
        "/api/v2/guild?guild=cave": {
            "count": 5,
            "now": 1790000000,
            "members": [{"name": "Grug"}, {"name": "Og"}],
            "dungeons": [
                {
                    "place": "Ragefire Chasm",
                    "floor": 15,
                    "ceiling": 22,
                    "runs": 4,
                    "cleared": 3,
                },
                {
                    "place": "The Deadmines",
                    "floor": 17,
                    "ceiling": 26,
                    "runs": 2,
                    "cleared": 0,
                    "inside": True,
                },
                {
                    "place": "Scholomance",
                    "floor": 58,
                    "ceiling": 60,
                    "runs": 0,
                    "cleared": 0,
                },
            ],
        },
        "/api/v2/series?guild=cave": {
            "level": [[1, 20], [86401, 22]],
            "level_60_projection": {"at": 1793620800, "why": ""},
        },
    }


@needs_node
class SingleStatementRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.markup = render(
            full_reads(),
            families=("Grug", "Zug"),
            guilds=({"name": "Cave", "slug": "cave"},),
        )
        cls.tree = Tree(cls.markup)

    def test_each_live_run_appears_once_in_live_now_with_rich_card(self):
        # Run 285 links once in Live now and nowhere in the fold.
        self.assertEqual(
            self.markup.count("#/runs/285"), 2
        )  # chip + single Live now card
        (live,) = self.tree.find("sp-live")
        (heading,) = [n for n in live.walk() if n.tag == "h2"]
        self.assertIn("1", heading.all_text())
        cards = [n for n in live.walk() if "sp-live-group" in n.classes]
        self.assertEqual(len(cards), 1)
        card = cards[0]
        # Guild named first, boss pips, seat chips, duration, emphasised deaths,
        # and Jump in in its own action row.
        self.assertIn("Bonkers | The Deadmines", card.all_text())
        self.assertTrue([n for n in card.walk() if "pips" in n.classes])
        self.assertTrue([n for n in card.walk() if "seat-chips" in n.classes])
        self.assertIn("21m inside", card.all_text())
        deaths = [n for n in card.walk() if "sp-deaths" in n.classes]
        self.assertEqual(len(deaths), 1)
        self.assertIn("2 deaths", deaths[0].all_text())
        act_rows = [n for n in card.walk() if "sp-live-act" in n.classes]
        self.assertEqual(len(act_rows), 1)
        self.assertIn('data-spectate-run="285"', self.markup)

    def test_the_fold_has_no_runs_block_and_no_problem_statement(self):
        (fold,) = self.tree.find("nfold")
        text = fold.all_text()
        self.assertNotIn("Guild runs inside", text)
        self.assertNotIn("Attention", text)
        self.assertNotIn("stuck", text.lower())
        self.assertNotIn("ghost", text.lower())
        self.assertFalse([n for n in fold.walk() if "runcard" in n.classes])
        self.assertFalse([n for n in fold.walk() if "arow" in n.classes])

    def test_each_problem_count_appears_once_with_one_needs_sentence(self):
        text = self.tree.root.all_text()
        self.assertEqual(text.count("1 family stalled"), 1)
        self.assertEqual(text.count("2 stuck"), 1)
        self.assertEqual(text.count("2 ghosts"), 1)
        # One link per problem.
        self.assertEqual(self.markup.count('href="#/members?stuck=1"'), 1)
        self.assertEqual(self.markup.count('href="#/members?ghost=1"'), 1)
        # Ghost names and longest stuck in one sentence under the chips.
        (note,) = self.tree.find("needs-note")
        note_text = note.all_text()
        self.assertIn("Grug, Og", note_text)
        self.assertIn("longest stuck", note_text)
        self.assertIn("1 leads a stalled family", note_text)


@needs_node
class PhoneHeadLeads(unittest.TestCase):
    def test_head_block_sits_above_families_on_phone(self):
        markup = render(full_reads(), narrow=True)
        self.assertLess(markup.index("now-head"), markup.index('class="fams"'))
        self.assertLess(markup.index('class="nchips"'), markup.index('class="fams"'))


@needs_node
class WatcherSectionAndStates(unittest.TestCase):
    def test_watcher_has_its_own_headed_section(self):
        tree = Tree(render(full_reads()))
        watchers = [
            n for n in tree.root.walk() if n.attrs.get("aria-label") == "Watcher"
        ]
        self.assertEqual(len(watchers), 1)
        headings = [n for n in watchers[0].walk() if n.tag == "h2"]
        self.assertEqual(len(headings), 1)
        self.assertEqual(headings[0].all_text().strip(), "Watcher")

    def test_idle_camera_on_unassigned_says_so_and_has_jump_in_action(self):
        tree = Tree(render(full_reads(operator_on=True)))
        (card,) = tree.find("sp-stage")
        text = card.all_text()
        self.assertIn("camera on, not following anyone", text.lower())
        btns = [
            n
            for n in card.walk()
            if n.tag == "button" and "data-spectate-run" in n.attrs
        ]
        self.assertEqual(len(btns), 1)
        self.assertEqual(btns[0].attrs["data-spectate-run"], "285")

    def test_idle_camera_off_says_off_and_has_working_action(self):
        sp = {
            "active": False,
            "run": None,
            "character": "",
            "spec": "",
            "target": "",
            "note": "",
            "expires_in": 0,
            "switch_in": 0,
            "state": "",
            "arrived": False,
            "reason": "",
            "stream": "",
        }
        tree = Tree(
            render(
                full_reads(
                    spectate=sp,
                    operator_on=True,
                    live={"dungeons": [], "raids": [], "battlegrounds": []},
                )
            )
        )
        (card,) = tree.find("sp-stage")
        text = card.all_text().lower()
        self.assertIn("camera off", text)
        self.assertNotIn("camera on", text)
        actions = [n for n in card.walk() if n.tag in ("a", "button")]
        self.assertTrue(actions, "idle camera off card must contain a working action")

    def test_idle_operator_actions_off_says_so_and_links_to_operator(self):
        tree = Tree(render(full_reads(operator_on=False)))
        (card,) = tree.find("sp-stage")
        self.assertIn("operator actions are off", card.all_text().lower())
        links = [
            n
            for n in card.walk()
            if n.tag == "a" and n.attrs.get("href") == "#/operator"
        ]
        self.assertEqual(len(links), 1)

    def test_active_card_moves_permanent_explanation_into_closed_fold(self):
        sp = {
            "active": True,
            "run": 285,
            "character": "",
            "spec": "run 285",
            "target": "Tanky",
            "note": "moving to Tanky",
            "expires_in": 60,
            "switch_in": 0,
            "state": "moving",
            "arrived": False,
            "reason": "",
            "stream": "https://stream.example.test/watcher",
        }
        tree = Tree(render(full_reads(spectate=sp, operator_on=True)))
        (card,) = tree.find("sp-stage")
        folds = [n for n in card.walk() if n.tag == "details"]
        self.assertEqual(len(folds), 1)
        self.assertNotIn("open", folds[0].attrs)
        self.assertIn("belongs to the camera", folds[0].all_text())
        # At most one note paragraph directly in the card (outside the fold).
        direct_notes = [
            c for c in card.children if c.tag == "p" and "sp-note" in c.classes
        ]
        self.assertLessEqual(len(direct_notes), 1)


@needs_node
class CompactCampaignsAndRoll(unittest.TestCase):
    def test_campaigns_shows_active_plus_one_muted_summary_row(self):
        reads = full_reads()
        reads["/api/agenda?family=Mok"] = {
            "family": "Mok",
            "headline": "Questing",
            "queue": {"line": "", "done": 0, "entries": []},
            "detail": [],
            "stalled": False,
            "stall_line": "",
            "moved_seconds": 60,
        }
        tree = Tree(render(reads, families=("Grug", "Zug", "Mok")))
        (fold,) = tree.find("nfold")
        crows = [n for n in fold.walk() if "crow" in n.classes]
        self.assertEqual(len(crows), 2)
        self.assertIn("Grug's family: The Deadmines", crows[0].all_text())
        self.assertIn("Zug, Mok", crows[1].all_text())
        self.assertIn("no campaign", crows[1].all_text().lower())

    def test_no_campaigns_anywhere_collapses_to_one_row(self):
        reads = full_reads(
            grug_queue={"line": "", "done": 0, "entries": []},
            zug_queue={"line": "", "done": 0, "entries": []},
        )
        tree = Tree(render(reads))
        (fold,) = tree.find("nfold")
        crows = [n for n in fold.walk() if "crow" in n.classes]
        self.assertEqual(len(crows), 1)
        self.assertIn("No campaigns queued", crows[0].all_text())

    def test_last_roll_is_one_line_with_no_shipped_list(self):
        tree = Tree(render(full_reads()))
        (fold,) = tree.find("nfold")
        self.assertFalse([n for n in fold.walk() if "shipped" in n.classes])
        self.assertIn("build-42", fold.all_text())


@needs_node
class CompactGuildProgress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.markup = render(
            full_reads(),
            families=("Grug", "Zug"),
            guilds=({"name": "Cave", "slug": "cave"},),
        )
        cls.tree = Tree(cls.markup)

    def test_guild_card_is_compact_without_table_blocker_or_projection(self):
        (card,) = self.tree.find("nr-guild")
        text = card.all_text()
        self.assertIn("1 of 3 dungeons cleared", text)
        self.assertIn("Next up", text)
        self.assertIn("The Deadmines", text)
        self.assertTrue([n for n in card.walk() if "lad-bar" in n.classes])
        # Links to the guild page, which inherits table, blocker and projection.
        links = [
            n
            for n in card.walk()
            if n.tag == "a" and n.attrs.get("href") == "#/guilds/cave"
        ]
        self.assertEqual(len(links), 1)
        # No table, no unreached details, no Top blocker, no projection foot.
        self.assertFalse([n for n in card.walk() if "lad-list" in n.classes])
        self.assertFalse([n for n in card.walk() if "lad-head" in n.classes])
        self.assertFalse([n for n in card.walk() if "lad-more" in n.classes])
        self.assertFalse([n for n in card.walk() if "nr-facts" in n.classes])
        self.assertFalse([n for n in card.walk() if "nr-foot" in n.classes])
        self.assertNotIn("Top blocker", text)
        self.assertNotIn("Level 60", text)

    def test_ladder_axis_has_no_wrapping_legend_inside_it(self):
        (card,) = self.tree.find("nr-guild")
        (axis,) = [n for n in card.walk() if "lad-axis" in n.classes]
        self.assertFalse([n for n in axis.walk() if "lad-key" in n.classes])
        self.assertIn("L15", axis.all_text())
        self.assertIn("L60", axis.all_text())


class LayoutRules(unittest.TestCase):
    def test_jump_in_action_row_button_is_at_least_44px(self):
        self.assertIn(".sp-live-act", SPECTATE_CSS)
        self.assertIn("min-height: 44px", SPECTATE_CSS)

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
