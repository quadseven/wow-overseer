"""The Members preview at #/next/members: one v3 read, no cutover.

Router and view are the public seams, run under node like the other app
tests. Fixtures are synthetic and follow apiv3/members.py.
"""

import json
import pathlib
import re
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent


def member(name="Alpha", **over):
    row = {
        "name": name,
        "guild": "Alphaguild",
        "family": "Alpha",
        "group": "",
        "lead": False,
        "level": 60,
        "class": "Mage",
        "zone": "Test Zone",
        "online": True,
        "life": "alive",
        "state": {"key": "online", "tone": "ok", "label": "Online"},
        "activity": {
            "doing": "Questing",
            "step": "A <test> step",
            "line": "",
            "waiting": "",
            "for_s": None,
            "job": "",
        },
        "item_level": 61.5,
        "gear": {"worn": 17, "of": 17, "empty": 0, "flags": [], "weakest": None},
        "xp_per_hour_24h": 1200,
        "xp_hours_measured": 24,
        "raid_seat": None,
        "top_problem": None,
        "top_problem_measured": True,
    }
    row.update(over)
    return row


def shared_problem():
    return {
        "kind": "stalled_family",
        "severity": 3,
        "tone": "bad",
        "label": "Family stalled",
        "since": 1699990000,
        "shared_id": "stalled_family:Alpha",
    }


def envelope(members=None, **over):
    if members is None:
        members = [
            member(top_problem=shared_problem()),
            member("Alphab", top_problem=shared_problem()),
            member(
                "Beta",
                guild="Betaguild",
                family="",
                level=None,
                **{"class": None},
                zone=None,
                life=None,
                online=False,
                state={"key": "unknown", "tone": "unknown", "label": "Not measured"},
                item_level=None,
                gear=None,
                xp_per_hour_24h=None,
                xp_hours_measured=None,
                top_problem=None,
                top_problem_measured=False,
            ),
            member(
                "Gamma",
                guild="Betaguild",
                family="",
                level=58,
                raid_seat={
                    "group": 2,
                    "seat": "mage",
                    "tree": "frost",
                    "approved": "Gamma",
                },
            ),
        ]
    row = {
        "generated_at": 1700000000,
        "version": "x",
        "partial": False,
        "sources": {"roster": {"state": "ok", "checked_at": 1700000000}},
        "unknowns": [],
        "data": {
            "members": members,
            "shared_blockers": [
                {
                    "id": "stalled_family:Alpha",
                    "kind": "stalled_family",
                    "family": "Alpha",
                    "leader": "Alpha",
                    "members": ["Alpha", "Alphab"],
                    "label": "Waiting at a <door>",
                    "since": 1699990000,
                    "severity": 3,
                }
            ],
            "guilds": ["Alphaguild", "Betaguild"],
        },
    }
    row.update(over)
    return row


def ready(data, **over):
    row = {
        "data": data,
        "at": 1,
        "error": None,
        "failures": 0,
        "loading": False,
        "saved": False,
    }
    row.update(over)
    return row


def render(query=None, payload=None, **read_over):
    reads = {"/api/v3/members": ready(payload or envelope(), **read_over)}
    script = (
        "const reads = %s; const asked = [];\n"
        "const ctx = { params: {}, query: %s,"
        " get: (k) => { asked.push(k); return reads[k]; } };\n"
        "console.log(JSON.stringify({markup: M.default.render(ctx).s, asked,"
        " reads: M.default.reads(ctx), css: M.default.css}));"
    ) % (json.dumps(reads), json.dumps(query or {}))
    return node_module("views/nextmembers.js", script)


@needs_node
class Preview(unittest.TestCase):
    def test_route_is_separate_and_current_members_stay(self):
        got = node_module(
            "router.js",
            """
console.log(JSON.stringify({sections: M.SECTIONS, routes:
 ["#/next/members", "#/next/members/extra", "#/members", "#/m/Alpha/gear"]
 .map((h) => M.resolve(M.parse(h)))}));
""",
        )
        self.assertNotIn("next", got["sections"])
        self.assertEqual(got["routes"][0]["view"], "nextmembers")
        self.assertEqual(got["routes"][1]["view"], "notfound")
        self.assertEqual(got["routes"][2]["view"], "members")
        self.assertEqual(got["routes"][3]["view"], "member")

    def test_one_read_dense_rows_escaped_and_blocker_once(self):
        got = render()
        out = got["markup"]
        self.assertEqual(got["reads"], ["/api/v3/members"])
        self.assertEqual(set(got["asked"]), {"/api/v3/members"})
        self.assertIn("A &lt;test&gt; step", out)
        self.assertEqual(out.count("Waiting at a &lt;door&gt;"), 1)
        self.assertIn("Level 60", out)
        self.assertIn("Mage", out)
        self.assertIn("Item level 62", out)
        self.assertIn("1,200 XP per hour", out)
        self.assertIn("Approved seat", out)
        self.assertIn("placed, not ready", out)
        self.assertIn('href="#/m/Alpha"', out)

    def test_unnamed_shared_blocker_says_family_once(self):
        payload = envelope()
        payload["data"]["shared_blockers"][0].update(family="", leader="")
        out = render(payload=payload)["markup"]
        self.assertIn("A family stalled.", out)
        self.assertNotIn("Family family", out)

    def test_a_control_redraw_reads_the_roster_again(self):
        # A poll can replace the cached read while the shell holds its
        # redraw (a touch or a recent scroll) or gates an identical body
        # out, leaving these handlers bound. The next keystroke must draw
        # the roster the cache holds now, not the one at binding time.
        first = ready(envelope())
        second = ready(envelope([member("Delta", guild="Betaguild", family="")]))
        script = (
            "globalThis.location = {hash: '#/next/members'};\n"
            "globalThis.history = {replaceState: (a, b, url) => {"
            " location.hash = url; }};\n"
            "let current = " + json.dumps(first) + ";\n"
            "const ctx = {params: {}, query: {}, get: () => current};\n"
            "const region = {innerHTML: ''};\n"
            "const search = {value: '', handler: null,"
            " addEventListener: (kind, fn) => { search.handler = fn; }};\n"
            "const main = {querySelector: (s) =>"
            " s === '[data-region=nextmembers]' ? region :"
            " s === '#nm-search' ? search : null};\n"
            "M.default.after(main, ctx);\n"
            "current = " + json.dumps(second) + ";\n"
            "search.handler();\n"
            "console.log(JSON.stringify({markup: region.innerHTML,"
            " hash: location.hash}));\n"
        )
        got = node_module("views/nextmembers.js", script)
        self.assertIn("Delta", got["markup"])
        self.assertNotIn("Alphab", got["markup"])
        self.assertEqual(got["hash"], "#/next/members")

    def test_unknown_is_not_zero_or_green(self):
        out = render({"q": "beta", "show": "unknown"})["markup"]
        self.assertIn("Beta", out)
        self.assertNotIn("Gamma", out)
        self.assertIn("not measured", out)
        self.assertIn("Top problem not measured", out)
        self.assertNotIn("Level 0", out)
        self.assertNotIn('data-tone="ok"', out)

    def test_url_search_filter_and_sort_are_local(self):
        out = render({"guild": "betaguild", "sort": "name"})["markup"]
        self.assertLess(out.index("Beta"), out.index("Gamma"))
        self.assertNotIn("Alphab", out)
        out = render({"show": "problems"})["markup"]
        self.assertIn("Alpha", out)
        self.assertNotIn("Gamma", out)
        out = render({"q": "mage test zone", "sort": "level"})["markup"]
        self.assertIn("Alpha", out)
        self.assertIn("Alpha", render({"guild": "nope"})["markup"])
        out = render({"q": "nobodyhere"})["markup"]
        self.assertIn("No members match", out)

    def test_partial_and_stale_are_labeled(self):
        payload = envelope(
            partial=True,
            sources={"gear": {"state": "failed", "checked_at": 1}},
        )
        out = render(payload=payload, saved=True)["markup"]
        self.assertIn("Some data is missing", out)
        self.assertIn("gear", out)
        self.assertIn("Saved copy", out)

    def test_old_state_order_and_the_one_honesty_change(self):
        old = node_module(
            "models/roster.js",
            """
console.log(JSON.stringify([
 {life: "ghost", stuck: true, online: true},
 {life: "alive", stuck: true, online: true},
 {life: "alive", stuck: false, online: true},
 {life: null, stuck: false, online: false},
].map((m) => M.stateOf(m))));
""",
        )
        self.assertEqual(old, ["ghost", "stuck", "online", "offline"])
        rows = [
            member(
                "Ghosty",
                life="ghost",
                state={"key": "ghost", "tone": "bad", "label": "Released spirit"},
            ),
            member(
                "Stucky",
                state={"key": "stuck", "tone": "warn", "label": "Stuck"},
            ),
            member(
                "Beta",
                life=None,
                online=False,
                state={"key": "unknown", "tone": "unknown", "label": "Not measured"},
            ),
        ]
        out = render(payload=envelope(rows))["markup"]
        self.assertIn("Released spirit", out)
        self.assertIn("Stuck", out)
        self.assertIn("Not measured", out)

    def test_css_targets_and_copy(self):
        css = (HERE / "app/views/nextmembers.css").read_text()
        js = (HERE / "app/views/nextmembers.js").read_text()
        link = re.search(r"\.nm-link \{([^}]*)\}", css)
        self.assertIsNotNone(link)
        self.assertIn("min-width: 44px", link.group(1))
        self.assertIn("min-height: 44px", link.group(1))
        controls = re.search(r"\.nm-controls \.input \{([^}]*)\}", css)
        self.assertIsNotNone(controls)
        self.assertIn("font-size: var(--fs-3)", controls.group(1))
        tokens = (HERE / "app/tokens.css").read_text()
        self.assertRegex(tokens, r"--fs-3:\s*16px;")
        self.assertIn("min-width: 0", css)
        self.assertNotIn("—", js + css)
        self.assertTrue(all(ord(c) < 128 for c in js + css))
        self.assertNotIn("_model.js", js)
        self.assertNotIn("/api/v2/", js)


if __name__ == "__main__":
    unittest.main()
