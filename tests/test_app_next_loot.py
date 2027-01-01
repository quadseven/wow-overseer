"""The Loot preview at #/next/loot: one capped v3 page at a time (#4174).

Router and view are the public seams, run under node like the other app
tests. Fixtures are synthetic and follow apiv3/loot.py.
"""

import base64
import json
import pathlib
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
AT_SEC = 1700000000
NOW_MS = 1700000600000  # 10 minutes after AT_SEC * 1000


def story(ident=101, id_kind="item_guid", **over):
    row = {
        "id": ident,
        "id_kind": id_kind,
        "item": {
            "entry": 19019,
            "name": "Azure Blade",
            "quality": 4,
            "quality_name": "epic",
        },
        "guild": "Alphaguild",
        "line": "Brun won Azure Blade in Molten Core.",
        "at": "2031-03-10T12:00:00Z",
        "since": "2031-03-10T11:55:00Z",
    }
    row.update(over)
    return row


def envelope(data, **over):
    row = {
        "generated_at": AT_SEC,
        "version": "x",
        "partial": False,
        "sources": {"loot": {"state": "ok", "checked_at": AT_SEC}},
        "unknowns": [],
        "data": data,
    }
    row.update(over)
    return row


_UNSET = object()


def page_data(stories=_UNSET, **over):
    if stories is _UNSET:
        stories = [story()]
    page = {
        "limit": 30,
        "returned": len(stories) if isinstance(stories, list) else None,
        "next_cursor": None,
        "more_in_window": False,
        "source_limit": 2000,
        "source_rows": len(stories) if isinstance(stories, list) else None,
        "source_stories": len(stories) if isinstance(stories, list) else None,
        "source_at_limit": False,
    }
    page.update(over.pop("page", {}))
    data = {
        "stories": stories,
        "empty": "Nothing notable in the last fortnight.",
        "basis": "notable drops from the last 14 days",
        "page": page,
    }
    data.update(over)
    return data


def render(query=None, payloads=None, now_ms=NOW_MS, setup="", **read_over):
    reads = {}
    default_payloads = (
        payloads
        if payloads is not None
        else {"/api/v3/loot?limit=30": envelope(page_data())}
    )
    for path, payload in default_payloads.items():
        read = {
            "data": payload,
            "at": AT_SEC * 1000,
            "error": None,
            "failures": 0,
            "loading": False,
            "saved": False,
        }
        read.update(read_over)
        reads[path] = read
    script = (
        "const reads = %s; const asked = [];\n"
        "const ctx = { params: {}, query: %s, now: %s, "
        "get(p) { asked.push(p); return reads[p]; } };\n"
        "const declared = M.default.reads(ctx);\n"
        "const markup = String(M.default.render(ctx));\n"
        "console.log(JSON.stringify({ declared, asked, markup, css: M.default.css, title: M.default.title() }));"
        % (json.dumps(reads), json.dumps(query or {}), json.dumps(now_ms))
    )
    return node_module("views/nextloot.js", script, setup=setup)


@needs_node
class NextLootRoute(unittest.TestCase):
    def test_route_is_separate_non_cutover_and_rejects_extra_segments(self):
        script = (
            "const out = {\n"
            "  sections: M.SECTIONS,\n"
            "  loot: M.resolve(M.parse('#/next/loot')),\n"
            "  cursor: M.resolve(M.parse('#/next/loot?cursor=abc_123')),\n"
            "  extra: M.resolve(M.parse('#/next/loot/sub')),\n"
            "};\n"
            "console.log(JSON.stringify(out));"
        )
        out = node_module("router.js", script)
        self.assertNotIn("next", out["sections"])
        self.assertEqual(out["loot"], {"view": "nextloot", "section": "", "params": {}})
        self.assertEqual(out["cursor"]["view"], "nextloot")
        self.assertEqual(out["extra"]["view"], "notfound")

    def test_opening_preview_makes_one_capped_v3_read_and_phone_css_has_44px_controls(
        self,
    ):
        out = render()
        self.assertEqual(out["declared"], ["/api/v3/loot?limit=30"])
        self.assertEqual(out["asked"], ["/api/v3/loot?limit=30"])
        self.assertEqual(out["css"], ["views/nextloot.css", "views/clips.css"])
        css = (HERE / "app/views/nextloot.css").read_text(encoding="utf-8")
        self.assertIn("min-height: 44px", css)
        self.assertIn("overflow-wrap: anywhere", css)
        self.assertIn("min-width: 0", css)
        self.assertNotIn(
            "px;",
            css.replace("14px;", "")
            .replace("8px;", "")
            .replace("1040px;", "")
            .replace("10px 12px 12px;", "")
            .replace("10px 12px;", "")
            .replace("44px;", "")
            .replace("6px 0 4px;", "")
            .replace("4px 0 0;", "")
            .replace("1px ", ""),
        )


@needs_node
class NextLootPagingAndIdentity(unittest.TestCase):
    def test_two_page_cursor_with_shared_time_tie_and_identical_sentences_has_no_repeat_or_skip(
        self,
    ):
        # Four synthetic stories: two share the exact same timestamp (tie broken by id_kind/id),
        # and two carry the exact same sentence text with different recorded identities.
        shared_at = "2031-03-10T12:00:00Z"
        same_line = "Brun won Azure Blade in Molten Core."
        s1 = story(10, "item_guid", at="2031-03-10T12:05:00Z", line=same_line)
        s2 = story(20, "item_guid", at=shared_at, line=same_line)
        s3 = story(15, "item_guid", at=shared_at, line="Pella won Silver Ring.")
        s4 = story(5, "event", at="2031-03-10T11:50:00Z", line="Durg won Iron Helm.")
        cursor1 = (
            base64.urlsafe_b64encode(
                json.dumps(
                    {"v": 1, "after": [shared_at, "item_guid", 20]},
                    separators=(",", ":"),
                ).encode()
            )
            .decode()
            .rstrip("=")
        )
        p1 = envelope(
            page_data(
                [s1, s2],
                page={
                    "limit": 2,
                    "returned": 2,
                    "next_cursor": cursor1,
                    "more_in_window": True,
                    "source_rows": 4,
                    "source_stories": 4,
                },
            )
        )
        p2 = envelope(
            page_data(
                [s3, s4],
                page={
                    "limit": 2,
                    "returned": 2,
                    "next_cursor": None,
                    "more_in_window": False,
                    "source_rows": 4,
                    "source_stories": 4,
                },
            )
        )

        out1 = render(payloads={"/api/v3/loot?limit=30": p1})
        self.assertIn('id="nl-more"', out1["markup"])
        self.assertIn(f'data-cursor="{cursor1}"', out1["markup"])
        self.assertIn('data-story-key="item_guid:10"', out1["markup"])
        self.assertIn('data-story-key="item_guid:20"', out1["markup"])

        out2 = render(
            query={"cursor": cursor1},
            payloads={f"/api/v3/loot?limit=30&cursor={cursor1}": p2},
        )
        self.assertNotIn('id="nl-more"', out2["markup"])
        self.assertIn('data-story-key="item_guid:15"', out2["markup"])
        self.assertIn('data-story-key="event:5"', out2["markup"])

        # Verify mergeStories preserves all 4 stories in order with no repeat or skip,
        # even when page 2 includes an overlapping row and two stories share a sentence.
        merge_script = (
            "const merged = M.mergeStories(%s, %s);\n"
            "console.log(JSON.stringify(merged.map((s) => M.storyKey(s))));"
            % (
                json.dumps(p1["data"]["stories"]),
                json.dumps([p1["data"]["stories"][-1]] + p2["data"]["stories"]),
            )
        )
        keys = node_module("views/nextloot.js", merge_script)
        self.assertEqual(
            keys, ["item_guid:10", "item_guid:20", "item_guid:15", "event:5"]
        )

    def test_load_more_uses_site_prefix_and_loaded_pages_survive_refresh_with_new_stories_on_top(
        self,
    ):
        cursor1 = "cursor_page_2"
        s0 = story(99, "item_guid", at="2031-03-10T12:10:00Z", line="New drop on top.")
        s1 = story(10, "item_guid", at="2031-03-10T12:05:00Z")
        s2 = story(20, "item_guid", at="2031-03-10T12:00:00Z")
        s3 = story(15, "item_guid", at="2031-03-10T11:55:00Z", line="Page 2 story A.")
        s4 = story(5, "event", at="2031-03-10T11:50:00Z", line="Page 2 story B.")
        p1 = envelope(page_data([s1, s2], page={"next_cursor": cursor1}))
        p1_refresh = envelope(page_data([s0, s1, s2], page={"next_cursor": cursor1}))
        p2 = envelope(page_data([s3, s4], page={"next_cursor": None}))
        base_setup = (
            "globalThis.document = { addEventListener() {}, querySelector(sel) { "
            "return sel.includes('overseer-base') ? { getAttribute(k) { return k === 'content' ? '/overseer' : null; } } : null; "
            "} };\n"
        )
        script = (
            "const p1 = %s; const p1r = %s; const p2 = %s;\n"
            "const fetched = [];\n"
            "const makeCtx = (payload) => ({ params: {}, query: {}, now: %s, "
            "get() { return { data: payload, at: %s, error: null, failures: 0, loading: false, saved: false }; } });\n"
            "const before = String(M.default.render(makeCtx(p1)));\n"
            "const res = await M.loadNextPage(%s, async (url) => { fetched.push(url); return { ok: true, status: 200, async json() { return p2; } }; });\n"
            "const afterRefresh = String(M.default.render(makeCtx(p1r)));\n"
            'const keys = [...afterRefresh.matchAll(/data-story-key="([^"]+)"/g)].map((m) => m[1]);\n'
            "console.log(JSON.stringify({ fetched, res, keys, hasMoreBefore: before.includes('id=\"nl-more\"'), hasMoreAfter: afterRefresh.includes('id=\"nl-more\"') }));"
            % (
                json.dumps(p1),
                json.dumps(p1_refresh),
                json.dumps(p2),
                json.dumps(NOW_MS),
                json.dumps(AT_SEC * 1000),
                json.dumps(cursor1),
            )
        )
        out = node_module("views/nextloot.js", script, setup=base_setup)
        self.assertEqual(
            out["fetched"], [f"/overseer/api/v3/loot?limit=30&cursor={cursor1}"]
        )
        self.assertEqual(out["res"], {"count": 2, "nextCursor": None})
        self.assertTrue(out["hasMoreBefore"])
        self.assertFalse(out["hasMoreAfter"])
        self.assertEqual(
            out["keys"],
            ["item_guid:99", "item_guid:10", "item_guid:20", "item_guid:15", "event:5"],
        )

    def test_refresh_keeps_pushed_off_page1_tail_when_one_new_story_arrives(self):
        cursor1 = "cursor_page_2"
        s0 = story(100, "item_guid", at="2031-03-10T12:10:00Z", line="Brand new drop.")
        s1 = story(10, "item_guid", at="2031-03-10T12:05:00Z")
        s2 = story(20, "item_guid", at="2031-03-10T12:00:00Z")  # tail pushed off page 1
        s3 = story(30, "item_guid", at="2031-03-10T11:55:00Z")
        s4 = story(40, "event", at="2031-03-10T11:50:00Z")
        p1 = envelope(page_data([s1, s2], page={"limit": 2, "next_cursor": cursor1}))
        p2 = envelope(page_data([s3, s4], page={"limit": 2, "next_cursor": None}))
        # One new story arrives: page 1 now carries [s0, s1]; s2 fell off page 1
        # and is not in extras, so held must retain s2 (5 rows total, not 4).
        p1_shifted = envelope(
            page_data([s0, s1], page={"limit": 2, "next_cursor": "cursor_shifted"})
        )
        script = (
            "const p1 = %s; const p2 = %s; const p1s = %s;\n"
            "const makeCtx = (payload) => ({ params: {}, query: {}, now: %s, "
            "get() { return { data: payload, at: %s, error: null, failures: 0, loading: false, saved: false }; } });\n"
            "M.default.render(makeCtx(p1));\n"
            "await M.loadNextPage(%s, async () => ({ ok: true, status: 200, async json() { return p2; } }));\n"
            "const afterShift = String(M.default.render(makeCtx(p1s)));\n"
            'const keys = [...afterShift.matchAll(/data-story-key="([^"]+)"/g)].map((m) => m[1]);\n'
            "console.log(JSON.stringify({ keys, summaryMatch: afterShift.includes('5 notable loot stories shown') }));"
            % (
                json.dumps(p1),
                json.dumps(p2),
                json.dumps(p1_shifted),
                json.dumps(NOW_MS),
                json.dumps(AT_SEC * 1000),
                json.dumps(cursor1),
            )
        )
        out = node_module("views/nextloot.js", script)
        self.assertEqual(
            out["keys"],
            [
                "item_guid:100",
                "item_guid:10",
                "item_guid:20",
                "item_guid:30",
                "event:40",
            ],
        )
        self.assertTrue(out["summaryMatch"])

    def test_refresh_with_disjoint_page1_drops_held_and_extras_to_avoid_hole(self):
        cursor1 = "cursor_page_2"
        cursor_fresh = "cursor_fresh_page_2"
        s1 = story(10, "item_guid", at="2031-03-10T12:05:00Z")
        s2 = story(20, "item_guid", at="2031-03-10T12:00:00Z")
        s3 = story(30, "item_guid", at="2031-03-10T11:55:00Z")
        n1 = story(201, "item_guid", at="2031-03-10T13:05:00Z")
        n2 = story(202, "item_guid", at="2031-03-10T13:00:00Z")
        p1 = envelope(page_data([s1, s2], page={"limit": 2, "next_cursor": cursor1}))
        p2 = envelope(page_data([s3], page={"limit": 2, "next_cursor": None}))
        p1_disjoint = envelope(
            page_data([n1, n2], page={"limit": 2, "next_cursor": cursor_fresh})
        )
        script = (
            "const p1 = %s; const p2 = %s; const p1d = %s;\n"
            "const makeCtx = (payload) => ({ params: {}, query: {}, now: %s, "
            "get() { return { data: payload, at: %s, error: null, failures: 0, loading: false, saved: false }; } });\n"
            "M.default.render(makeCtx(p1));\n"
            "await M.loadNextPage(%s, async () => ({ ok: true, status: 200, async json() { return p2; } }));\n"
            "const afterReset = String(M.default.render(makeCtx(p1d)));\n"
            'const keys = [...afterReset.matchAll(/data-story-key="([^"]+)"/g)].map((m) => m[1]);\n'
            "console.log(JSON.stringify({ keys, hasFreshCursor: afterReset.includes('data-cursor=\"' + %s + '\"') }));"
            % (
                json.dumps(p1),
                json.dumps(p2),
                json.dumps(p1_disjoint),
                json.dumps(NOW_MS),
                json.dumps(AT_SEC * 1000),
                json.dumps(cursor1),
                json.dumps(cursor_fresh),
            )
        )
        out = node_module("views/nextloot.js", script)
        self.assertEqual(out["keys"], ["item_guid:201", "item_guid:202"])
        self.assertTrue(out["hasFreshCursor"])

    def test_load_more_in_flight_does_not_draw_over_another_page_after_leaving(self):
        # A Load more click starts a fetch; while it is in flight the reader
        # leaves for another page entirely. The answering page must not be
        # drawn over the page the reader moved to.
        cursor1 = "cursor_page_2"
        s1 = story(10, line="Brun won Azure Blade in Molten Core.")
        s2 = story(40, line="Brun won Silver Ring in Zul'Gurub.")
        p1 = envelope(page_data([s1], page={"next_cursor": cursor1}))
        p2 = envelope(page_data([s2], page={"next_cursor": None}))
        loot_hash = "#/next/loot"
        dom_setup = (
            "globalThis.document = { addEventListener() {}, querySelector() { return null; } };\n"
            "globalThis.location = { hash: %s };\n" % json.dumps(loot_hash)
        )
        script = (
            "const p1 = %s; const p2 = %s;\n"
            "const NOW = %s; const AT = %s;\n"
            "const rd = (payload) => ({ data: payload, at: AT, error: null, failures: 0, loading: false, saved: false });\n"
            "const reads = { %s: rd(p1) };\n"
            "const ctx = { params: {}, query: {}, hash: %s, now: NOW, get(p) { return reads[p]; } };\n"
            "function makeBtn(cursor) { return { _c: cursor, disabled: false, textContent: 'Load more', _click: null,\n"
            "  getAttribute(k) { return k === 'data-cursor' ? this._c : null; },\n"
            "  addEventListener(ev, fn) { if (ev === 'click') this._click = fn; } }; }\n"
            "const main = { _btn: null, _children: null,\n"
            "  querySelector(sel) { return sel === '#nl-more' ? this._btn : null; },\n"
            "  querySelectorAll() { return []; },\n"
            "  replaceChildren(node) { this._children = node; } };\n"
            "globalThis.DOMParser = class { parseFromString(s) { return { body: { firstElementChild: { _markup: s } } }; } };\n"
            "const markup = String(M.default.render(ctx));\n"
            'const cursor = markup.match(/data-cursor="([^"]+)"/)[1];\n'
            "main._btn = makeBtn(cursor);\n"
            "M.default.after(main, ctx);\n"
            "const fetched = []; let resolveFetch;\n"
            "globalThis.fetch = (url) => { fetched.push(url); return new Promise((res) => { resolveFetch = res; }); };\n"
            "const h1 = main._btn._click();\n"
            "globalThis.location.hash = '#/now';\n"
            "main._children = { _markup: 'NOW PAGE' };\n"
            "main._btn = null;\n"
            "resolveFetch({ ok: true, status: 200, async json() { return p2; } });\n"
            "await h1;\n"
            "console.log(JSON.stringify({ fetched, children: main._children ? main._children._markup : null }));"
            % (
                json.dumps(p1),
                json.dumps(p2),
                json.dumps(NOW_MS),
                json.dumps(AT_SEC * 1000),
                json.dumps("/api/v3/loot?limit=30"),
                json.dumps(loot_hash),
            )
        )
        out = node_module("views/nextloot.js", script, setup=dom_setup)
        self.assertEqual(out["fetched"], [f"/api/v3/loot?limit=30&cursor={cursor1}"])
        # The page the reader left for keeps the screen.
        self.assertEqual(out["children"], "NOW PAGE")


@needs_node
class NextLootStatesAndSafety(unittest.TestCase):
    def test_cap_unknowns_and_partial_states_are_labeled_honestly(self):
        payload = envelope(
            page_data(
                [story()],
                page={
                    "source_limit": 2000,
                    "source_rows": 2000,
                    "source_at_limit": True,
                },
            ),
            partial=True,
            sources={"loot": {"state": "partial", "checked_at": AT_SEC}},
            unknowns=[
                "stories.older_stories",
                "stories.unreadable_stories",
                "council.reasons",
            ],
        )
        out = render(payloads={"/api/v3/loot?limit=30": payload})
        html = out["markup"]
        self.assertIn("Older stories are", html)
        self.assertIn("2000 of 2000 source rows read", html)
        self.assertIn('<p class="nl-meta nl-cap">', html)
        self.assertGreater(
            html.index('<p class="nl-meta nl-cap">'), html.index("</ul>")
        )
        self.assertIn("Council reasons are", html)
        self.assertIn("Some data is missing.", html)
        self.assertIn("Some unreadable stories were skipped.", html)

    def drawn(self, *stories):
        payload = envelope(page_data(list(stories)))
        return render(payloads={"/api/v3/loot?limit=30": payload})["markup"]

    def test_an_item_wears_its_quality_ring_and_opens_the_shared_tooltip(self):
        out = self.drawn(story())
        self.assertIn('class="item q4"', out)
        self.assertIn('data-item="19019"', out)
        self.assertIn('<span class="noicon" aria-hidden="true">AB</span>', out)
        self.assertIn('<span class="nm">Azure Blade</span>', out)

    def test_an_item_with_no_number_or_no_quality_claims_neither(self):
        bare = self.drawn(story(item={"name": "Odd Thing", "quality": 4}))
        self.assertIn('<strong class="nl-plain">Odd Thing</strong>', bare)
        self.assertNotIn("data-item=", bare)
        odd = self.drawn(story(item={"entry": 7, "name": "Odd", "quality": "4 x"}))
        self.assertIn('class="item q1"', odd)

    def test_the_tiles_count_the_stories_in_view_by_quality_and_guild(self):
        rare = {"entry": 5, "name": "Oak Ring", "quality": 3, "quality_name": "rare"}
        out = self.drawn(
            story(1), story(2, item=rare), story(3, item=rare, guild="Betaguild")
        )
        tile = '<span class="v">%d</span><span class="k">%s, in view</span>'
        for count, name in (
            (2, "Rare"),
            (1, "Epic"),
            (2, "Alphaguild"),
            (1, "Betaguild"),
        ):
            with self.subTest(name=name):
                self.assertIn(tile % (count, name), out)
        self.assertNotIn("in view", self.drawn())

    def test_null_stories_says_not_measured_never_empty_fortnight(self):
        payload = envelope(
            page_data(stories=None, empty=None, basis=None),
            partial=True,
            sources={"loot": {"state": "failed", "checked_at": AT_SEC}},
            unknowns=["stories", "empty", "basis"],
        )
        out = render(payloads={"/api/v3/loot?limit=30": payload})
        self.assertIn("not measured", out["markup"])
        self.assertNotIn("fortnight", out["markup"].lower())
        self.assertNotIn("No notable loot stories", out["markup"])

    def test_measured_empty_uses_read_empty_words(self):
        payload = envelope(
            page_data(stories=[], empty="No epic drops recorded in the last 14 days.")
        )
        out = render(payloads={"/api/v3/loot?limit=30": payload})
        self.assertIn("No epic drops recorded in the last 14 days.", out["markup"])

    def test_saved_and_failed_refresh_states_show_age_against_render_clock(self):
        saved_out = render(saved=True, at=NOW_MS - 300_000, now_ms=NOW_MS)
        self.assertIn("Saved copy (5m ago).", saved_out["markup"])

        failed_out = render(error="timeout", at=NOW_MS - 120_000, now_ms=NOW_MS)
        self.assertIn("Latest read failed (2m ago).", failed_out["markup"])

    def test_hostile_text_is_escaped_and_only_https_clips_become_links(self):
        evil = '<script>alert("x")</script>'
        stories = [
            story(
                1,
                item={
                    "entry": 1,
                    "name": evil,
                    "quality": 4,
                    "quality_name": "<b>epic</b>",
                },
                guild=evil,
                line=evil,
                clip={"url": "javascript:alert(1)", "kind": "mp4"},
            ),
            story(
                2,
                line="Plain HTTP clip is refused.",
                clip={"url": "http://clips.example.test/watch/2", "kind": "mp4"},
            ),
            story(
                3,
                line="HTTPS clip object is allowed.",
                clip={
                    "url": "https://clips.example.test/watch/3",
                    "kind": "mp4",
                    "view_note": "from guild POV",
                },
            ),
            story(
                4,
                line="Same-origin /clips/ object uses prefix and clip shelf.",
                at="2026-12-30T04:56:25",
                clip={
                    "url": "/clips/clip-4.mp4",
                    "kind": "mp4",
                    "view_note": "from raid POV",
                },
            ),
            story(
                5,
                line="Protocol-relative clip is refused.",
                clip={"url": "//evil.example.test/clip", "kind": "mp4"},
            ),
            story(
                6,
                line="Clip note without URL still renders.",
                clip_note="Clip expires soon",
            ),
        ]
        base_setup = (
            "globalThis.document = { addEventListener() {}, querySelector(sel) { "
            "return sel.includes('overseer-base') ? { getAttribute(k) { return k === 'content' ? '/overseer' : null; } } : null; "
            "} };\n"
        )
        # 2026-12-30T05:01:25Z is 5 minutes after 2026-12-30T04:56:25 (bare UTC)
        now_ms = 1798606885000
        payload = envelope(page_data(stories, basis=evil))
        out = render(
            payloads={"/api/v3/loot?limit=30": payload},
            now_ms=now_ms,
            setup=base_setup,
        )
        html = out["markup"]
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", html)
        self.assertNotIn("javascript:alert(1)", html)
        self.assertNotIn("http://clips.example.test/watch/2", html)
        self.assertNotIn("//evil.example.test/clip", html)
        self.assertIn('href="https://clips.example.test/watch/3"', html)
        self.assertNotIn("/overseerhttps://", html)
        self.assertIn("from guild POV", html)
        self.assertIn('href="/overseer/clips/clip-4.mp4"', html)
        self.assertIn('data-clip="/clips/clip-4.mp4"', html)
        self.assertIn("from raid POV", html)
        self.assertIn("Clip expires soon", html)
        self.assertIn(
            '<time datetime="2026-12-30T04:56:25" title="2026-12-30T04:56:25">5m ago</time>',
            html,
        )
        self.assertIn('rel="noopener noreferrer"', html)


if __name__ == "__main__":
    unittest.main()
