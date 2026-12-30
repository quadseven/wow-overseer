"""What needs the operator on Now: the chips and the summary agree.

The operator once saw "6 ghosts" on the ghost chip and "4 ghosts" in the
Attention list on one Now page. Since the Stitch port both are drawn by
one render() from one value: the view reads /api/v3/now once per draw,
data.js shapes its counts once (needsCounts), and the chips and the
summary are both handed that one shaping, so the two cannot disagree:

- the 5 s quick pace polls only /api/v3/now, and any answer redraws the
  whole page from the api.js cache, so no timer refreshes one of the two
  without the other;
- a source the payload marks failed is "not measured" in both places,
  never a number in one and not in the other;
- ghost names ride the payload's attention rows, and are only said when
  the payload's list is complete (attention_total == rows shown), so a
  capped list never reads as everyone.

And the stuck count takes a stalled family's leader as one stuck member
like the rest (the bridge counts them in the guilds' stuck sums, #1257),
and the summary says how many of the stuck lead a stalled family.
"""

import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"

NODE = shutil.which("node")
needs_node = unittest.skipIf(NODE is None, "node is not on PATH")

# Just enough of a browser for views/now.js and what it imports to load.
# `reads` maps a path to its payload; every other read is still loading.
RENDER = r"""
const noop = () => {};
globalThis.window = globalThis;
globalThis.addEventListener = noop;
globalThis.matchMedia = () => ({ matches: false, addEventListener: noop });
globalThis.localStorage = { getItem: () => null, setItem: noop };
globalThis.document = {
  addEventListener: noop, removeEventListener: noop,
  querySelector: () => null, querySelectorAll: () => [], getElementById: () => null,
  createElement: () => ({ style: {}, setAttribute: noop, appendChild: noop }),
  documentElement: { setAttribute: noop, getAttribute: () => null },
  head: { appendChild: noop }, body: { appendChild: noop },
};
const fixture = JSON.parse(process.argv[2]);
const { learn } = await import("./app/families.js");
learn({ families: fixture.families.map((key) => ({ key })), guilds: [] });
const now = (await import("./app/views/now.js")).default;
const waiting = { data: undefined, at: 0, error: null, loading: true };
const get = (path) => (path in fixture.reads ? { data: fixture.reads[path], at: 1, error: null, loading: false } : waiting);
const out = now.render({ get, isPhone: false, previousVisit: 0, params: {}, query: {} });
console.log(JSON.stringify({ markup: String(out && out.s !== undefined ? out.s : out), quick: now.quick, every: now.every }));
process.exit(0);
"""


def render(reads, families=("Grug",)):
    """The Now view's markup (and its paces) for these reads."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        shutil.copytree(APP, root / "app")
        (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        (root / "run.js").write_text(RENDER, encoding="utf-8")
        out = subprocess.run(
            [
                NODE,
                str(root / "run.js"),
                json.dumps({"families": list(families), "reads": reads}),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout.strip().splitlines()[-1])


def chip_text(markup, tone):
    m = re.search(
        r'<a class="nchip" href="[^"]*" data-tone="' + tone + r'"[^>]*>(.*?)</a>',
        markup,
        re.S,
    )
    assert m, "no %s chip" % tone
    return re.sub(r"<[^>]+>", "", m.group(1))


def summary_text(markup):
    m = re.search(r'<p class="summary[^"]*"[^>]*>(.*?)</p>', markup, re.S)
    return None if m is None else re.sub(r"<[^>]+>", "", m.group(1))


def count(text, noun):
    m = re.fullmatch(noun + r" (\d+)", text)
    return None if m is None else int(m.group(1))


def guild(name, stuck=0, ghosts=0):
    return {
        "name": name,
        "size": 80,
        "online": 80,
        "at_60": 50,
        "stuck": stuck,
        "ghosts": ghosts,
        "levels": {"min": 12, "median": 60, "max": 60},
        "families": [],
        "active_runs": 0,
        "readiness": None,
    }


def family(key, stalled=False, leader=None):
    return {
        "key": key,
        "leader": leader or key,
        "guild": "Cave",
        "members": [],
        "online": 5,
        "levels": {},
        "stalled": stalled,
        "blocker": "bags full" if stalled else None,
        "since": None,
        "verdict": {
            "tone": "bad" if stalled else "ok",
            "label": "Stalled" if stalled else "Moving",
        },
    }


def row(kind, subject, problem, since=None, zone=None):
    return {
        "id": kind + "-" + subject,
        "kind": kind,
        "severity": 50,
        "tone": "bad",
        "subject": subject,
        "problem": problem,
        "since": since,
        "guild": "Cave",
        "family": "Grug",
        "to": {"type": "member", "id": subject},
        "zone": zone,
    }


def v3(
    realm_state="ON",
    online="42",
    roster="ok",
    runs_state="ok",
    guilds=(),
    families=(),
    live=0,
    attention=(),
    attention_total=None,
    generated_at=1000,
):
    strip = [] if online is None else [{"label": "IN WORLD", "value": online}]
    runs = [{"id": 100 + i, "live": True} for i in range(live)]
    return {
        "generated_at": generated_at,
        "version": "v3",
        "partial": False,
        "sources": {
            "shell": {"state": "ok"},
            "eye": {"state": "ok"},
            "roster": {"state": roster},
            "runs": {"state": runs_state},
            "readiness": {},
        },
        "unknowns": [],
        "data": {
            "shell": {"families": [], "guilds": []},
            "realm": {
                "verdict": {"tone": "ok", "label": "The realm is answering"},
                "worst_tier": "REALM",
                "tiers": [{"key": "REALM", "state": realm_state}],
                "strip": strip,
                "honest": {},
            },
            "attention": list(attention),
            "attention_total": len(attention)
            if attention_total is None
            else attention_total,
            "guilds": list(guilds),
            "runs": runs,
            "families": list(families),
            "recent_runs": [],
        },
    }


def render3(payload, families=("Grug",)):
    return render({"/api/v3/now": payload}, families=families)


@needs_node
class GhostsAreOneCount(unittest.TestCase):
    def payload(self):
        return v3(
            guilds=[guild("Cave", ghosts=2), guild("Bonkers", ghosts=2)],
            attention=[
                row("ghost", "Grug", "Released spirit"),
                row("dead", "Og", "Dead"),
                row("ghost", "Mate", "Released spirit"),
                row("dead", "Corpse", "Dead"),
            ],
        )

    def test_the_chip_is_the_only_ghost_count_and_no_fold_attention_row_exists(self):
        markup = render3(self.payload())["markup"]
        self.assertEqual(count(chip_text(markup, "ghost"), "Ghosts"), 4)
        self.assertNotIn('class="arow"', markup)
        self.assertNotIn('class="needs-note', markup)

    def test_it_is_every_corpse_and_spirit_of_both_guilds(self):
        # Not the families only, and a corpse counts with a released spirit.
        markup = render3(self.payload())["markup"]
        self.assertEqual(chip_text(markup, "ghost"), "Ghosts 4")
        self.assertIn("4 ghosts (Grug, Og, Mate, Corpse)", summary_text(markup))

    def test_a_capped_attention_list_names_nobody(self):
        p = self.payload()
        p["data"]["attention_total"] = 9
        markup = render3(p)["markup"]
        text = summary_text(markup)
        self.assertIn("4 ghosts", text)
        self.assertNotIn("Grug, Og", text)

    def test_a_roster_not_answered_is_not_measured(self):
        # No payload at all: the roster never answered, so the ghost
        # count is not measured in the chip or the summary, never zero.
        markup = render({})["markup"]
        self.assertEqual(chip_text(markup, "ghost"), "Ghosts not measured")
        text = summary_text(markup)
        self.assertIn("ghosts", text.lower())
        self.assertIn("not measured", text.lower())

    def test_a_roster_with_no_life_read_is_not_measured(self):
        # The roster source says ok, but a guild row carries no ghost
        # number: the sum is unmeasured, so the chip says so too.
        markup = render3(v3(guilds=[guild("Cave", ghosts=None)]))["markup"]
        self.assertEqual(chip_text(markup, "ghost"), "Ghosts not measured")
        text = summary_text(markup)
        self.assertIn("ghosts", text.lower())
        self.assertIn("not measured", text.lower())

    def test_a_failed_roster_source_is_not_measured(self):
        markup = render3(v3(roster="failed"))["markup"]
        self.assertEqual(chip_text(markup, "ghost"), "Ghosts not measured")
        text = summary_text(markup)
        self.assertIn("ghosts", text.lower())
        self.assertIn("not measured", text.lower())

    def test_no_quick_timer_refreshes_the_roster_alone(self):
        # The 5 s pace reads the one payload only; the roster and the
        # stuck list are not refreshed on their own, and every answer
        # redraws the whole page, so the chip and the summary move
        # together.
        got = render3(v3())
        self.assertEqual(sorted(got["quick"]["reads"]), ["/api/v3/now"])
        self.assertNotIn("/api/v2/roster", got["quick"]["reads"])
        self.assertNotIn("/api/v2/stuck", got["quick"]["reads"])

    def test_the_view_reads_the_payload_once_per_draw(self):
        src = (APP / "views" / "now.js").read_text(encoding="utf-8")
        self.assertEqual(src.count('"/api/v3/now"'), 1)
        self.assertEqual(src.count("D.needsCounts(m)"), 1)
        self.assertNotIn("/api/v2/roster", src)
        self.assertNotIn("/api/v2/stuck", src)


@needs_node
class AStallIsAStuckMemberAndSaysSo(unittest.TestCase):
    def test_the_stall_counts_and_the_summary_says_it_leads_a_stalled_family(self):
        p = v3(guilds=[guild("Cave", stuck=3)], families=[family("Grug", stalled=True)])
        markup = render3(p)["markup"]
        # The Members badge counts every stuck member; the chip does too.
        self.assertEqual(count(chip_text(markup, "stuck"), "Stuck"), 3)
        text = summary_text(markup)
        self.assertIn("3 stuck", text)
        self.assertIn("1 leads a stalled family", text)

    def test_two_stalls_are_said_as_two(self):
        p = v3(
            guilds=[guild("Cave", stuck=2)],
            families=[
                family("Grug", stalled=True),
                family("Zug", stalled=True, leader="Zug"),
            ],
        )
        markup = render3(p, families=("Grug", "Zug"))["markup"]
        self.assertEqual(count(chip_text(markup, "stuck"), "Stuck"), 2)
        text = summary_text(markup)
        self.assertIn("2 stuck", text)
        self.assertIn("2 lead stalled families", text)

    def test_no_stall_adds_nothing(self):
        p = v3(guilds=[guild("Cave", stuck=1)], families=[family("Grug")])
        markup = render3(p)["markup"]
        self.assertEqual(count(chip_text(markup, "stuck"), "Stuck"), 1)
        text = summary_text(markup)
        self.assertIn("1 stuck", text)
        self.assertNotIn("stalled", text)

    def test_summary_names_longest_stuck_bot_zone_wait_and_blocker(self):
        now_s = 1_790_000_000
        p = v3(
            online="14",
            guilds=[guild("Cave", stuck=2)],
            families=[family("Grug", stalled=True)],
            live=1,
            attention=[
                row(
                    "stuck",
                    "Zug",
                    "Waiting for the mage to catch up.",
                    since=now_s - 8100,
                    zone="Razorfen Kraul",
                ),
                row("stuck", "Og", "bag room", since=now_s - 600, zone="Westfall"),
            ],
            generated_at=now_s,
        )
        markup = render3(p)["markup"]
        text = summary_text(markup)
        self.assertIn("2 stuck (longest Zug in Razorfen Kraul, ", text)
        self.assertIn("Waiting for the mage to catch up", text)
        self.assertIn("1 leads a stalled family", text)
        self.assertEqual(text.count("."), 1, text)

    def test_summary_omits_zone_when_roster_has_no_zone_for_longest_stuck_bot(self):
        p = v3(
            guilds=[guild("Cave", stuck=1)],
            attention=[row("stuck", "Og", "bag room", since=400)],
            generated_at=1000,
        )
        markup = render3(p)["markup"]
        text = summary_text(markup)
        self.assertIn("1 stuck (longest Og, ", text)
        self.assertIn("bag room)", text)
        self.assertNotIn("Og in ", text)


@needs_node
class UnifiedStatusSummary(unittest.TestCase):
    def _healthy(self, runs=2):
        return v3(
            guilds=[guild("Cave")],
            families=[family("Grug")],
            live=runs,
        )

    def test_page_head_renders_now_heading_and_summary_before_the_chips(self):
        markup = render3(self._healthy())["markup"]
        self.assertIn('<header class="page-head now-head">', markup)
        self.assertNotIn('class="needs-note', markup)
        h1 = markup.index("<h1>Now</h1>")
        summ = markup.index('<p class="summary summary-ok" data-tone="ok">')
        chips = markup.index('<div class="nchips"')
        self.assertLess(h1, summ)
        self.assertLess(summ, chips)
        # The realm line is the bar's pill now (shell.js), said once.
        self.assertNotIn('<a class="realm"', markup)

    def test_calm_realm_renders_explicit_calm_sentence(self):
        markup = render3(self._healthy(runs=2))["markup"]
        self.assertEqual(
            summary_text(markup),
            "Realm is up with 42 online, 2 runs inside, and no families stalled, ghosts, or members stuck.",
        )

    def test_calm_realm_with_zero_runs_reports_zero_runs_explicitly(self):
        markup = render3(self._healthy(runs=0))["markup"]
        self.assertEqual(
            summary_text(markup),
            "Realm is up with 42 online, 0 runs inside, and no families stalled, ghosts, or members stuck.",
        )

    def test_degraded_worldserver_down_leads_in_priority_order(self):
        now_s = 1_790_000_000
        p = v3(
            realm_state="OFF",
            online="0",
            guilds=[guild("Cave", stuck=2, ghosts=2)],
            families=[family("Grug", stalled=True)],
            live=1,
            attention=[
                row("ghost", "Grug", "Released spirit"),
                row("dead", "Og", "Dead"),
                row("stuck", "Pogg", "a hold", since=now_s - 600, zone="Westfall"),
            ],
            generated_at=now_s,
        )
        markup = render3(p)["markup"]
        text = summary_text(markup)
        self.assertEqual(chip_text(markup, "stalled"), "Families stalled 1")
        self.assertEqual(chip_text(markup, "ghost"), "Ghosts 2")
        self.assertEqual(chip_text(markup, "stuck"), "Stuck 2")
        self.assertEqual(chip_text(markup, "inside"), "Runs inside 1")
        i_ws = text.index("Worldserver is not answering")
        i_stalled = text.index("1 family stalled")
        i_ghost = text.index("2 ghosts (Grug, Og)")
        i_stuck = text.index("2 stuck (longest ")
        i_runs = text.index("1 run inside")
        self.assertLess(i_ws, i_stalled)
        self.assertLess(i_stalled, i_ghost)
        self.assertLess(i_ghost, i_stuck)
        self.assertLess(i_stuck, i_runs)
        self.assertIn("1 leads a stalled family", text)

    def test_degraded_worldserver_up_puts_issues_before_realm_context(self):
        p = v3(
            guilds=[guild("Cave", stuck=1, ghosts=1)],
            families=[family("Grug", stalled=True)],
            live=1,
            attention=[row("ghost", "Og", "Released spirit")],
        )
        markup = render3(p)["markup"]
        text = summary_text(markup)
        self.assertEqual(
            text,
            "1 family stalled, 1 ghost (Og), and 1 stuck (longest wait not measured, 1 leads a stalled family); realm is up with 42 online and 1 run inside.",
        )

    def test_all_unmeasured_never_substitutes_zero(self):
        markup = render({})["markup"]
        text = summary_text(markup)
        self.assertEqual(
            text,
            "Worldserver, stalled families, ghosts, stuck members, and runs inside are not measured.",
        )
        self.assertNotIn("0", text)

    def test_partial_reads_report_measured_facts_and_name_unmeasured_sources(self):
        # The roster source failed, so stalled families, ghosts and stuck
        # members are all unmeasured; the realm and the runs answered.
        p = v3(online="19", roster="failed", live=1)
        markup = render3(p)["markup"]
        self.assertEqual(
            summary_text(markup),
            "Realm is up with 19 online and 1 run inside; stalled families, ghosts, and stuck members are not measured.",
        )

    def test_missing_online_count_is_reported_not_measured(self):
        p = self._healthy(runs=0)
        p["data"]["realm"]["strip"] = []
        markup = render3(p)["markup"]
        self.assertEqual(
            summary_text(markup),
            "Realm is up, 0 runs inside, and no families stalled, ghosts, or members stuck; online count is not measured.",
        )

    def test_copy_rules_ascii_only_single_sentence_no_em_dash(self):
        cases = [
            self._healthy(runs=2),
            None,
            v3(
                realm_state="OFF",
                online="0",
                guilds=[guild("Cave", stuck=2, ghosts=2)],
                families=[family("Grug", stalled=True)],
                attention=[
                    row("ghost", "Grug", "Released spirit"),
                    row("dead", "Og", "Dead"),
                ],
            ),
        ]
        for p in cases:
            markup = render({} if p is None else {"/api/v3/now": p})["markup"]
            text = summary_text(markup)
            self.assertTrue(text.isascii(), text)
            self.assertNotIn("--", text)
            self.assertTrue(text.endswith("."), text)
            self.assertEqual(text.count("."), 1, text)

    def test_page_head_summary_tones_reflect_realm_state(self):
        ok_markup = render3(self._healthy(runs=1))["markup"]
        self.assertIn('<p class="summary summary-ok" data-tone="ok">', ok_markup)

        warn_p = self._healthy(runs=1)
        warn_p["data"]["families"] = [family("Grug", stalled=True)]
        warn_markup = render3(warn_p)["markup"]
        self.assertIn('<p class="summary summary-warn" data-tone="warn">', warn_markup)

        bad_p = self._healthy(runs=1)
        bad_p["data"]["realm"]["tiers"] = [{"key": "REALM", "state": "OFF"}]
        bad_markup = render3(bad_p)["markup"]
        self.assertIn('<p class="summary summary-bad" data-tone="bad">', bad_markup)

        unmeasured_markup = render({})["markup"]
        self.assertIn('<p class="summary">', unmeasured_markup)
        self.assertNotIn('data-tone="', unmeasured_markup.split("</header>", 1)[0])


if __name__ == "__main__":
    unittest.main()
