"""The Clips preview at #/next/clips: one capped v3 page at a time (#4126).

Router and view are the public seams, run under node like the other app
tests. Fixtures are synthetic and follow apiv3/clips.py.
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


def clip(ident=101, **over):
    row = {
        "id": ident,
        "at": "2031-03-10T12:00:00Z",
        "kind": "loot",
        "character": "Brun",
        "view_owner": "Brun",
        "subject": "Azure Blade",
        "url": "/clips/clip-%d.mp4" % ident,
    }
    row.update(over)
    return row


def envelope(data, **over):
    row = {
        "generated_at": AT_SEC,
        "version": "x",
        "partial": False,
        "sources": {"clips": {"state": "ok", "checked_at": AT_SEC}},
        "unknowns": [],
        "data": data,
    }
    row.update(over)
    return row


_UNSET = object()


def page_data(clips=_UNSET, **over):
    if clips is _UNSET:
        clips = [clip()]
    page = {
        "limit": 30,
        "returned": len(clips) if isinstance(clips, list) else None,
        "next_cursor": None,
        "more_in_window": False,
        "source_limit": 200,
        "source_clips": len(clips) if isinstance(clips, list) else None,
        "source_at_limit": False,
    }
    page.update(over.pop("page", {}))
    data = {
        "clips": clips,
        "empty": "No clips have been saved yet.",
        "page": page,
    }
    data.update(over)
    return data


def render(query=None, payloads=None, now_ms=NOW_MS, setup="", **read_over):
    reads = {}
    default_payloads = (
        payloads
        if payloads is not None
        else {"/api/v3/clips?limit=30": envelope(page_data())}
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
    return node_module("views/nextclips.js", script, setup=setup)


@needs_node
class NextClipsRoute(unittest.TestCase):
    def test_route_is_separate_non_cutover_and_rejects_extra_segments(self):
        script = (
            "const out = {\n"
            "  sections: M.SECTIONS,\n"
            "  clips: M.resolve(M.parse('#/next/clips')),\n"
            "  cursor: M.resolve(M.parse('#/next/clips?cursor=abc_123')),\n"
            "  extra: M.resolve(M.parse('#/next/clips/sub')),\n"
            "};\n"
            "console.log(JSON.stringify(out));"
        )
        out = node_module("router.js", script)
        self.assertNotIn("next", out["sections"])
        self.assertEqual(
            out["clips"], {"view": "nextclips", "section": "", "params": {}}
        )
        self.assertEqual(out["cursor"]["view"], "nextclips")
        self.assertEqual(out["extra"]["view"], "notfound")

    def test_opening_preview_makes_one_capped_v3_read_and_phone_css_has_44px_controls(
        self,
    ):
        out = render()
        self.assertEqual(out["declared"], ["/api/v3/clips?limit=30"])
        self.assertEqual(out["asked"], ["/api/v3/clips?limit=30"])
        self.assertEqual(out["css"], ["views/nextclips.css", "views/clips.css"])
        css = (HERE / "app/views/nextclips.css").read_text(encoding="utf-8")
        self.assertIn("min-height: 44px", css)
        self.assertIn("overflow-wrap: anywhere", css)
        self.assertIn("min-width: 0", css)


@needs_node
class NextClipsPagingAndIdentity(unittest.TestCase):
    def test_two_page_cursor_has_no_repeat_or_skip_by_recorded_id(self):
        c1 = clip(10, at="2031-03-10T12:05:00Z")
        c2 = clip(20, at="2031-03-10T12:00:00Z")
        c3 = clip(15, at="2031-03-10T12:00:00Z", subject="Silver Ring")
        c4 = clip(5, at="2031-03-10T11:50:00Z", kind="event", subject="Iron Helm")
        cursor1 = (
            base64.urlsafe_b64encode(
                json.dumps(
                    {"v": 1, "after": ["2031-03-10T12:00:00Z", 20]},
                    separators=(",", ":"),
                ).encode()
            )
            .decode()
            .rstrip("=")
        )
        p1 = envelope(
            page_data(
                [c1, c2],
                page={
                    "limit": 2,
                    "returned": 2,
                    "next_cursor": cursor1,
                    "more_in_window": True,
                },
            )
        )
        p2 = envelope(
            page_data(
                [c3, c4],
                page={
                    "limit": 2,
                    "returned": 2,
                    "next_cursor": None,
                    "more_in_window": False,
                },
            )
        )
        out1 = render(payloads={"/api/v3/clips?limit=30": p1})
        self.assertIn('id="nc-more"', out1["markup"])
        self.assertIn(f'data-cursor="{cursor1}"', out1["markup"])
        self.assertIn('data-clip-key="10"', out1["markup"])
        self.assertIn('data-clip-key="20"', out1["markup"])

        out2 = render(
            query={"cursor": cursor1},
            payloads={f"/api/v3/clips?limit=30&cursor={cursor1}": p2},
        )
        self.assertNotIn('id="nc-more"', out2["markup"])
        self.assertIn('data-clip-key="15"', out2["markup"])
        self.assertIn('data-clip-key="5"', out2["markup"])

        merge_script = (
            "const merged = M.mergeClips(%s, %s);\n"
            "console.log(JSON.stringify(merged.map((c) => M.clipKey(c))));"
            % (
                json.dumps(p1["data"]["clips"]),
                json.dumps([p1["data"]["clips"][-1]] + p2["data"]["clips"]),
            )
        )
        keys = node_module("views/nextclips.js", merge_script)
        self.assertEqual(keys, ["10", "20", "15", "5"])

    def test_load_more_uses_site_prefix_and_loaded_pages_survive_refresh(self):
        cursor1 = "cursor_page_2"
        c0 = clip(99, at="2031-03-10T12:10:00Z", subject="New drop on top.")
        c1 = clip(10, at="2031-03-10T12:05:00Z")
        c2 = clip(20, at="2031-03-10T12:00:00Z")
        c3 = clip(15, at="2031-03-10T11:55:00Z", subject="Page 2 clip A.")
        c4 = clip(5, at="2031-03-10T11:50:00Z", subject="Page 2 clip B.")
        p1 = envelope(page_data([c1, c2], page={"next_cursor": cursor1}))
        p1_refresh = envelope(page_data([c0, c1, c2], page={"next_cursor": cursor1}))
        p2 = envelope(page_data([c3, c4], page={"next_cursor": None}))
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
            'const keys = [...afterRefresh.matchAll(/data-clip-key="([^"]+)"/g)].map((m) => m[1]);\n'
            "console.log(JSON.stringify({ fetched, res, keys, hasMoreBefore: before.includes('id=\"nc-more\"'), hasMoreAfter: afterRefresh.includes('id=\"nc-more\"') }));"
            % (
                json.dumps(p1),
                json.dumps(p1_refresh),
                json.dumps(p2),
                json.dumps(NOW_MS),
                json.dumps(AT_SEC * 1000),
                json.dumps(cursor1),
            )
        )
        out = node_module("views/nextclips.js", script, setup=base_setup)
        self.assertEqual(
            out["fetched"], [f"/overseer/api/v3/clips?limit=30&cursor={cursor1}"]
        )
        self.assertEqual(out["res"], {"count": 2, "nextCursor": None})
        self.assertTrue(out["hasMoreBefore"])
        self.assertFalse(out["hasMoreAfter"])
        self.assertEqual(out["keys"], ["99", "10", "20", "15", "5"])

    def test_load_more_in_flight_does_not_draw_over_another_page_after_leaving(self):
        # A Load more click starts a fetch; while it is in flight the reader
        # leaves for another page entirely. The answering page must not be
        # drawn over the page the reader moved to.
        cursor1 = "cursor_page_2"
        c1 = clip(10, subject="Shelf clip one.")
        c2 = clip(40, subject="Page two clip.")
        p1 = envelope(page_data([c1], page={"next_cursor": cursor1}))
        p2 = envelope(page_data([c2], page={"next_cursor": None}))
        clips_hash = "#/next/clips"
        dom_setup = (
            "globalThis.document = { addEventListener() {}, querySelector() { return null; } };\n"
            "globalThis.location = { hash: %s };\n" % json.dumps(clips_hash)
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
            "  querySelector(sel) { return sel === '#nc-more' ? this._btn : null; },\n"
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
                json.dumps("/api/v3/clips?limit=30"),
                json.dumps(clips_hash),
            )
        )
        out = node_module("views/nextclips.js", script, setup=dom_setup)
        self.assertEqual(out["fetched"], [f"/api/v3/clips?limit=30&cursor={cursor1}"])
        # The page the reader left for keeps the screen.
        self.assertEqual(out["children"], "NOW PAGE")


@needs_node
class NextClipsStatesAndSafety(unittest.TestCase):
    def test_cap_unknowns_and_partial_states_are_labeled_honestly(self):
        payload = envelope(
            page_data(
                [clip()],
                page={
                    "source_limit": 200,
                    "source_clips": 200,
                    "source_at_limit": True,
                },
            ),
            partial=True,
            sources={"clips": {"state": "partial", "checked_at": AT_SEC}},
            unknowns=["clips.older_clips", "clips.unreadable_clips"],
        )
        out = render(payloads={"/api/v3/clips?limit=30": payload})
        markup = out["markup"]
        self.assertIn("Older clips are", markup)
        self.assertIn("200 of 200 source clips read", markup)
        self.assertIn("Some data is missing.", markup)
        self.assertIn("Some unreadable clips were skipped.", markup)

    def test_null_clips_says_not_measured_never_empty_shelf(self):
        payload = envelope(
            page_data(clips=None, empty=None),
            partial=True,
            sources={"clips": {"state": "failed", "checked_at": AT_SEC}},
            unknowns=["clips", "empty"],
        )
        out = render(payloads={"/api/v3/clips?limit=30": payload})
        self.assertIn("not measured", out["markup"])
        self.assertNotIn("No clips have been saved yet.", out["markup"])

    def test_measured_empty_uses_read_empty_words(self):
        payload = envelope(
            page_data(clips=[], empty="No clips saved in the last fortnight.")
        )
        out = render(payloads={"/api/v3/clips?limit=30": payload})
        self.assertIn("No clips saved in the last fortnight.", out["markup"])

    def test_saved_and_failed_refresh_states_show_age_against_render_clock(self):
        saved_out = render(saved=True, at=NOW_MS - 300_000, now_ms=NOW_MS)
        self.assertIn("Saved copy (5m ago).", saved_out["markup"])
        failed_out = render(error="timeout", at=NOW_MS - 120_000, now_ms=NOW_MS)
        self.assertIn("Latest read failed (2m ago).", failed_out["markup"])

    def test_hostile_text_is_escaped_and_clip_url_stays_same_origin(self):
        evil = '<script>alert("x")</script>'
        cards = [clip(1, subject=evil, character=evil, view_owner=evil, kind=evil)]
        payload = envelope(page_data(cards))
        out = render(payloads={"/api/v3/clips?limit=30": payload})
        markup = out["markup"]
        self.assertNotIn("<script>", markup)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", markup)
        self.assertIn('data-clip="/clips/clip-1.mp4"', markup)


@needs_node
class NextClipsMeasuredPayload(unittest.TestCase):
    def test_a_full_page_preview_consumes_a_payload_under_budget(self):
        cards = [
            clip(
                100 - n,
                subject="A sword of the test realm",
                context="A dungeon, on a run with the guild",
            )
            for n in range(30)
        ]
        payload = envelope(
            page_data(
                cards,
                page={
                    "limit": 30,
                    "returned": 30,
                    "source_clips": 100,
                    "source_limit": 100,
                },
            )
        )
        raw = json.dumps(payload).encode()
        print(f"clips preview fixture: v3 page {len(raw)} json bytes")
        self.assertLess(len(raw), 20000)
        out = render(payloads={"/api/v3/clips?limit=30": payload})
        self.assertIn('data-clip-key="100"', out["markup"])
        self.assertIn('data-clip-key="71"', out["markup"])


if __name__ == "__main__":
    unittest.main()
