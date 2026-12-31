"""The Chat preview at #/next/chat: one capped raw scan of a closed scope (#4126).

Router and view are the public seams, run under node like the other app
tests. Fixtures are synthetic and follow apiv3/chat.py and apiv2/chat.py.
No channel is widened: the preview offers only the seam's own closed channels.
"""

import json
import pathlib
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
AT_SEC = 1700000000
NOW_MS = 1700000600000  # 10 minutes after AT_SEC * 1000

REALM = {
    "families": [{"key": "Grug", "names": ["Brun", "Pella"]}],
    "guilds": [{"name": "Alphaguild", "family": "Grug"}],
}
GUILD_PATH = "/api/v3/chat?channel=guild&guild=alphaguild&limit=50&hours=24"
PARTY_PATH = "/api/v3/chat?channel=party&family=grug&limit=50&hours=24"


def line(ident=101, **over):
    row = {
        "id": ident,
        "speaker": "Brun",
        "channel": "guild",
        "text": "Hello the guild.",
        "at": "2031-03-10T12:00:00Z",
    }
    row.update(over)
    return row


def envelope(data, **over):
    row = {
        "generated_at": AT_SEC,
        "version": "x",
        "partial": False,
        "sources": {"chat": {"state": "ok", "checked_at": AT_SEC}},
        "unknowns": ["lines.membership_at_line_time"],
        "data": data,
    }
    row.update(over)
    return row


_UNSET = object()


def page_data(lines=_UNSET, **over):
    if lines is _UNSET:
        lines = [line()]
    page = {
        "limit": 50,
        "hours": 24,
        "returned": len(lines) if isinstance(lines, list) else None,
        "raw_scanned": len(lines) if isinstance(lines, list) else None,
        "addon_dropped": 0 if isinstance(lines, list) else None,
        "older_raw_rows": False,
        "next_cursor": None,
    }
    page.update(over.pop("page", {}))
    data = {
        "channel": "guild",
        "guild": "Alphaguild",
        "order": "newest first",
        "markup": "stripped",
        "lines": lines,
        "page": page,
    }
    data.update(over)
    return data


def render(
    query=None, payloads=None, now_ms=NOW_MS, setup="", realm=REALM, **read_over
):
    reads = {}
    default_payloads = (
        payloads if payloads is not None else {GUILD_PATH: envelope(page_data())}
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
    return node_module("views/nextchat.js", script, setup=setup, realm=realm)


@needs_node
class NextChatRoute(unittest.TestCase):
    def test_route_is_separate_non_cutover_and_rejects_extra_segments(self):
        script = (
            "const out = {\n"
            "  sections: M.SECTIONS,\n"
            "  chat: M.resolve(M.parse('#/next/chat')),\n"
            "  scope: M.resolve(M.parse('#/next/chat?channel=party&family=grug')),\n"
            "  extra: M.resolve(M.parse('#/next/chat/sub')),\n"
            "};\n"
            "console.log(JSON.stringify(out));"
        )
        out = node_module("router.js", script)
        self.assertNotIn("next", out["sections"])
        self.assertEqual(out["chat"], {"view": "nextchat", "section": "", "params": {}})
        self.assertEqual(out["scope"]["view"], "nextchat")
        self.assertEqual(out["extra"]["view"], "notfound")

    def test_opening_preview_makes_one_capped_closed_scope_read_and_44px_controls(self):
        out = render()
        self.assertEqual(out["declared"], [GUILD_PATH])
        self.assertEqual(out["asked"], [GUILD_PATH])
        self.assertEqual(out["css"], ["views/nextchat.css"])
        css = (HERE / "app/views/nextchat.css").read_text(encoding="utf-8")
        self.assertIn("min-height: 44px", css)
        self.assertIn("overflow-wrap: anywhere", css)
        self.assertIn("min-width: 0", css)

    def test_party_channel_reads_a_family_scope_and_offers_only_closed_channels(self):
        out = render(
            query={"channel": "party"},
            payloads={
                PARTY_PATH: envelope(
                    page_data([line(channel="party")], channel="party", family="Grug")
                )
            },
        )
        self.assertEqual(out["declared"], [PARTY_PATH])
        for channel in ("party", "raid", "say", "guild"):
            self.assertIn(channel, out["markup"])
        # No channel outside the seam's closed set is offered.
        self.assertNotIn("trade", out["markup"])
        self.assertNotIn("world", out["markup"])


@needs_node
class NextChatPagingAndIdentity(unittest.TestCase):
    def test_two_page_cursor_has_no_repeat_or_skip_by_line_id(self):
        l1 = line(10, at="2031-03-10T12:05:00Z")
        l2 = line(20, at="2031-03-10T12:00:00Z")
        l3 = line(15, at="2031-03-10T11:55:00Z", text="Page 2 line A.")
        l4 = line(5, at="2031-03-10T11:50:00Z", text="Page 2 line B.")
        cursor1 = "cursor_page_2"
        p1 = envelope(
            page_data(
                [l1, l2],
                page={
                    "limit": 2,
                    "returned": 2,
                    "raw_scanned": 4,
                    "next_cursor": cursor1,
                    "older_raw_rows": True,
                },
            )
        )
        p2 = envelope(
            page_data(
                [l3, l4],
                page={"limit": 2, "returned": 2, "raw_scanned": 4, "next_cursor": None},
            )
        )
        out1 = render(payloads={GUILD_PATH: p1})
        self.assertIn('id="nch-more"', out1["markup"])
        self.assertIn(f'data-cursor="{cursor1}"', out1["markup"])
        self.assertIn('data-line-key="10"', out1["markup"])
        self.assertIn('data-line-key="20"', out1["markup"])
        self.assertIn("raw lines scanned", out1["markup"])
        self.assertIn("addon lines dropped", out1["markup"])

        out2 = render(
            query={"cursor": cursor1}, payloads={GUILD_PATH + f"&cursor={cursor1}": p2}
        )
        self.assertNotIn('id="nch-more"', out2["markup"])
        self.assertIn('data-line-key="15"', out2["markup"])
        self.assertIn('data-line-key="5"', out2["markup"])

        merge_script = (
            "const merged = M.mergeLines(%s, %s);\n"
            "console.log(JSON.stringify(merged.map((l) => M.lineKey(l))));"
            % (
                json.dumps(p1["data"]["lines"]),
                json.dumps([p1["data"]["lines"][-1]] + p2["data"]["lines"]),
            )
        )
        keys = node_module("views/nextchat.js", merge_script, realm=REALM)
        self.assertEqual(keys, ["10", "20", "15", "5"])

    def test_load_more_uses_site_prefix_and_loaded_pages_survive_refresh(self):
        cursor1 = "cursor_page_2"
        l0 = line(99, at="2031-03-10T12:10:00Z", text="New line on top.")
        l1 = line(10, at="2031-03-10T12:05:00Z")
        l2 = line(20, at="2031-03-10T12:00:00Z")
        l3 = line(15, at="2031-03-10T11:55:00Z")
        l4 = line(5, at="2031-03-10T11:50:00Z")
        p1 = envelope(page_data([l1, l2], page={"next_cursor": cursor1}))
        p1_refresh = envelope(page_data([l0, l1, l2], page={"next_cursor": cursor1}))
        p2 = envelope(page_data([l3, l4], page={"next_cursor": None}))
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
            "const res = await M.loadNextPage(%s, %s, async (url) => { fetched.push(url); return { ok: true, status: 200, async json() { return p2; } }; });\n"
            "const afterRefresh = String(M.default.render(makeCtx(p1r)));\n"
            'const keys = [...afterRefresh.matchAll(/data-line-key="([^"]+)"/g)].map((m) => m[1]);\n'
            "console.log(JSON.stringify({ fetched, res, keys, hasMoreBefore: before.includes('id=\"nch-more\"'), hasMoreAfter: afterRefresh.includes('id=\"nch-more\"') }));"
            % (
                json.dumps(p1),
                json.dumps(p1_refresh),
                json.dumps(p2),
                json.dumps(NOW_MS),
                json.dumps(AT_SEC * 1000),
                json.dumps(GUILD_PATH),
                json.dumps(cursor1),
            )
        )
        out = node_module("views/nextchat.js", script, setup=base_setup, realm=REALM)
        self.assertEqual(out["fetched"], [f"/overseer{GUILD_PATH}&cursor={cursor1}"])
        self.assertEqual(out["res"], {"count": 2, "nextCursor": None})
        self.assertTrue(out["hasMoreBefore"])
        self.assertFalse(out["hasMoreAfter"])
        self.assertEqual(out["keys"], ["99", "10", "20", "15", "5"])


@needs_node
class NextChatStatesAndSafety(unittest.TestCase):
    def test_null_lines_says_not_measured_never_empty_channel(self):
        payload = envelope(
            page_data(lines=None),
            partial=True,
            sources={"chat": {"state": "failed", "checked_at": AT_SEC}},
            unknowns=[
                "lines",
                "page.raw_scanned",
                "page.addon_dropped",
                "page.next_cursor",
            ],
        )
        out = render(payloads={GUILD_PATH: payload})
        self.assertIn("not measured", out["markup"])
        self.assertNotIn("No lines in this channel", out["markup"])

    def test_measured_empty_uses_quiet_empty_words(self):
        payload = envelope(page_data(lines=[]))
        out = render(payloads={GUILD_PATH: payload})
        self.assertIn("No lines in this channel", out["markup"])

    def test_saved_and_failed_refresh_states_show_age_against_render_clock(self):
        saved_out = render(saved=True, at=NOW_MS - 300_000, now_ms=NOW_MS)
        self.assertIn("Saved copy (5m ago).", saved_out["markup"])
        failed_out = render(error="timeout", at=NOW_MS - 120_000, now_ms=NOW_MS)
        self.assertIn("Latest read failed (2m ago).", failed_out["markup"])

    def test_hostile_text_is_escaped(self):
        evil = '<script>alert("x")</script>'
        payload = envelope(page_data([line(1, speaker=evil, text=evil)]))
        out = render(payloads={GUILD_PATH: payload})
        markup = out["markup"]
        self.assertNotIn("<script>", markup)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", markup)


@needs_node
class NextChatMeasuredPayload(unittest.TestCase):
    def test_a_full_page_preview_consumes_a_payload_under_budget(self):
        lines = [
            line(200 - n, text="A spoken line of the test realm.") for n in range(50)
        ]
        payload = envelope(
            page_data(lines, page={"limit": 50, "returned": 50, "raw_scanned": 50})
        )
        raw = json.dumps(payload).encode()
        print(f"chat preview fixture: v3 page {len(raw)} json bytes")
        self.assertLess(len(raw), 20000)
        out = render(payloads={GUILD_PATH: payload})
        self.assertIn('data-line-key="200"', out["markup"])
        self.assertIn('data-line-key="151"', out["markup"])


if __name__ == "__main__":
    unittest.main()
