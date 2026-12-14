"""Unit tests for the shared pageHead primitive in app/ui.js and its styles."""

import pathlib
import re
import shutil
import unittest

from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class PageHeadPrimitive(unittest.TestCase):
    def test_positional_invocations_keep_backward_compatibility(self):
        got = node_module(
            "ui.js",
            """
const extra = M.html`<div class="realm-line">Live</div>`;
console.log(JSON.stringify([
  String(M.pageHead("Now")),
  String(M.pageHead("Now", "All 40 raiders are online.")),
  String(M.pageHead("Now", "All 40 raiders are online.", extra)),
  String(M.pageHead("Now", "All 40 raiders are online.", extra, "now-head")),
  String(M.pageHead(M.html`<span>Safe title</span>`, "Summary line.")),
]));""",
        )
        self.assertEqual(got[0], '<header class="page-head"><h1>Now</h1></header>')
        self.assertEqual(
            got[1],
            '<header class="page-head"><h1>Now</h1><p class="summary">All 40 raiders are online.</p></header>',
        )
        self.assertEqual(
            got[2],
            '<header class="page-head"><h1>Now</h1><p class="summary">All 40 raiders are online.</p><div class="realm-line">Live</div></header>',
        )
        self.assertEqual(
            got[3],
            '<header class="page-head now-head"><h1>Now</h1><p class="summary">All 40 raiders are online.</p><div class="realm-line">Live</div></header>',
        )
        self.assertEqual(
            got[4],
            '<header class="page-head"><h1><span>Safe title</span></h1><p class="summary">Summary line.</p></header>',
        )

    def test_structured_options_render_all_slots(self):
        got = node_module(
            "ui.js",
            """
const pick = M.html`<div class="seg" role="group" aria-label="Guild"><a href="#/raid/mc/cave" aria-current="page">Cave</a><a href="#/raid/mc/bonkers">Bonkers</a></div>`;
const extra = M.html`<p class="muted">Updated 10s ago.</p>`;
console.log(JSON.stringify(String(M.pageHead({
  title: "Molten Core",
  aside: "40 seats",
  actions: pick,
  back: { href: "#/now", label: "Back to Now" },
  summary: "12 of 40 seated raiders are ready.",
  tone: "warn",
  extra,
  cls: "raid-head",
}))));""",
        )
        self.assertIn('<header class="page-head raid-head">', got)
        self.assertIn(
            '<a class="page-head-back" href="#/now"><i class="ph ph-arrow-left" aria-hidden="true"></i>Back to Now</a>',
            got,
        )
        self.assertIn('<div class="page-head-row">', got)
        self.assertIn(
            '<div class="page-head-title"><h1>Molten Core</h1><span class="page-head-aside">40 seats</span></div>',
            got,
        )
        self.assertIn('<div class="page-head-actions"><div class="seg"', got)
        self.assertIn(
            '<p class="summary summary-warn" data-tone="warn">12 of 40 seated raiders are ready.</p>',
            got,
        )
        self.assertIn('<p class="muted">Updated 10s ago.</p></header>', got)

    def test_back_slot_accepts_safe_markup_and_rejects_unsafe_href(self):
        got = node_module(
            "ui.js",
            """
const safeBack = M.html`<a href="#/quests">All quests</a>`;
console.log(JSON.stringify([
  String(M.pageHead({ title: "Quest 42", back: safeBack })),
  String(M.pageHead({ title: "Quest 42", back: { href: "javascript:alert(1)", label: "Bad" } })),
  String(M.pageHead({ title: "Quest 42", back: { href: "https://example.com/docs", label: "Docs" } })),
  String(M.pageHead({ title: "Quest 42", back: { href: "#/quests", label: "" } })),
]));""",
        )
        self.assertIn(
            '<div class="page-head-back"><a href="#/quests">All quests</a></div>',
            got[0],
        )
        self.assertNotIn("javascript:", got[1])
        self.assertNotIn("page-head-back", got[1])
        self.assertIn(
            '<a class="page-head-back" href="https://example.com/docs">',
            got[2],
        )
        self.assertNotIn("page-head-back", got[3])

    def test_status_tone_classes_and_neutral_fallback(self):
        got = node_module(
            "ui.js",
            """
console.log(JSON.stringify([
  String(M.pageHead({ title: "A", summary: "All clear.", tone: "ok" })),
  String(M.pageHead({ title: "B", summary: "Needs review.", tone: "warn" })),
  String(M.pageHead({ title: "C", summary: "Blocked.", tone: "bad" })),
  String(M.pageHead({ title: "D", summary: "Plain status." })),
  String(M.pageHead({ title: "E", summary: "Neutral.", tone: "neutral" })),
  String(M.pageHead({ title: "F", summary: "Invalid.", tone: "bad\\" onclick=x" })),
]));""",
        )
        self.assertIn(
            '<p class="summary summary-ok" data-tone="ok">All clear.</p>', got[0]
        )
        self.assertIn(
            '<p class="summary summary-warn" data-tone="warn">Needs review.</p>', got[1]
        )
        self.assertIn(
            '<p class="summary summary-bad" data-tone="bad">Blocked.</p>', got[2]
        )
        self.assertIn('<p class="summary">Plain status.</p>', got[3])
        self.assertNotIn("data-tone", got[3])
        self.assertIn('<p class="summary">Neutral.</p>', got[4])
        self.assertNotIn("data-tone", got[4])
        self.assertIn('<p class="summary">Invalid.</p>', got[5])
        self.assertNotIn("onclick", got[5])
        self.assertNotIn("data-tone", got[5])

    def test_optional_slots_are_omitted_when_absent(self):
        got = node_module(
            "ui.js",
            """
console.log(JSON.stringify([
  String(M.pageHead({ title: "Quests" })),
  String(M.pageHead({ title: "Quests", aside: "120 total" })),
  String(M.pageHead({ title: "Quests", actions: M.html`<button class="btn">Refresh</button>` })),
  String(M.pageHead({ title: "Quests", summary: "", extra: null, back: null })),
]));""",
        )
        self.assertEqual(got[0], '<header class="page-head"><h1>Quests</h1></header>')
        self.assertNotIn("page-head-row", got[0])
        self.assertNotIn("page-head-back", got[0])
        self.assertNotIn('class="summary"', got[0])

        self.assertIn("page-head-row", got[1])
        self.assertIn('<span class="page-head-aside">120 total</span>', got[1])
        self.assertNotIn("page-head-actions", got[1])

        self.assertIn("page-head-row", got[2])
        self.assertIn("page-head-actions", got[2])
        self.assertNotIn("page-head-aside", got[2])

        self.assertEqual(got[3], '<header class="page-head"><h1>Quests</h1></header>')

    def test_not_measured_and_structured_summary_render_cleanly(self):
        got = node_module(
            "ui.js",
            """
console.log(JSON.stringify([
  String(M.pageHead({ title: "Server", summary: M.notMeasured() })),
  String(M.pageHead({ title: "Server", summary: M.html`Realm load: ${M.notMeasured("not reported")}.`, tone: "warn" })),
]));""",
        )
        self.assertIn(
            '<p class="summary"><span class="unmeasured">not measured</span></p>',
            got[0],
        )
        self.assertIn(
            '<p class="summary summary-warn" data-tone="warn">Realm load: <span class="unmeasured">not reported</span>.</p>',
            got[1],
        )

    def test_untrusted_strings_are_escaped_in_all_slots(self):
        got = node_module(
            "ui.js",
            r"""
const evil = '<script>alert(1)</script>"&\'';
console.log(JSON.stringify(String(M.pageHead({
  title: evil,
  summary: evil,
  back: { href: "#/" + evil, label: evil },
  aside: evil,
  actions: evil,
  extra: evil,
  cls: evil,
}))));""",
        )
        self.assertNotIn("<script>", got)
        self.assertNotIn("\"&'", got)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", got)
        self.assertIn("&quot;&amp;&#39;", got)
        self.assertNotRegex(got, r"&(?!(?:lt|gt|amp|quot|#39);)")


class PageHeadStyles(unittest.TestCase):
    CSS = (APP / "app.css").read_text(encoding="utf-8")

    def test_page_head_interactive_controls_meet_44px_tap_height(self):
        for selector in (
            ".page-head-back, .page-head-back a, .page-head-back button",
            ".page-head-actions a, .page-head-actions button",
        ):
            m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", self.CSS)
            self.assertIsNotNone(m, selector)
            self.assertIn("min-height: 44px", m.group(1), selector)

    def test_page_head_actions_seg_contains_inline_scroll(self):
        m = re.search(r"\.page-head-actions\s+\.seg\s*\{([^}]*)\}", self.CSS)
        self.assertIsNotNone(m)
        self.assertIn("max-width: 100%", m.group(1))
        self.assertIn("overscroll-behavior-inline: contain", m.group(1))

    def test_page_head_summary_tones_are_styled(self):
        for tone in ("ok", "warn", "bad"):
            self.assertIn(
                f'.page-head .summary[data-tone="{tone}"]',
                self.CSS,
            )
            self.assertIn(f"border-left-color: var(--{tone})", self.CSS)
