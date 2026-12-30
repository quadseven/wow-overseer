"""The Watch control on a live dungeon group, drawn by app/views/_spectate.js.

Run under node against stand-ins for the browser, like the clips shelf. The
markup is checked as text; a fake document checks that a click sends the run
id and nothing else, and that a refusal is shown in words.
"""

import json
import re
import time
import unittest

from test_app_flagship import app_file, needs_node, run_node

# api.js: reads are canned, post and load are recorded on globalThis.
API_STUB = (
    'export const u = (p) => "/m" + p;\n'
    "export const peek = () => ({ data: undefined });\n"
    "export const load = (p) => { (globalThis.loads ||= []).push(p);"
    " return Promise.resolve(); };\n"
    "export const post = (p, b) => { (globalThis.posts ||= []).push([p, b]);"
    " return Promise.resolve(globalThis.answer); };\n"
)
WHEP_STUB = (
    "export function makePlayer(video, note) {"
    " const p = { starts: [], stops: 0, note,"
    " start(n, u) { p.starts.push([n, u]); }, stop() { p.stops += 1; } };"
    " (globalThis.players ||= []).push(p); return p; }\n"
)

FILES = {
    "views/_spectate.js": None,
    "views/now/whep.js": WHEP_STUB,
    "focus.js": None,
    "ui.js": None,
    "api.js": API_STUB,
}

STREAM = "https://stream.example.test/devwatcher"
RUN = {"id": 285, "guild": "Bonkers", "place": "Scarlet Monastery (the Library)"}


def run(script):
    files = {k: (v if v is not None else app_file(k)) for k, v in FILES.items()}
    return run_node(files, "globalThis.window = { addEventListener() {} };\n" + script)


def cam(**kw):
    base = {
        "active": False,
        "run": None,
        "spec": "",
        "target": "",
        "note": "",
        "expires_in": 0,
        "switch_in": 0,
        "stream": STREAM,
    }
    base.update(kw)
    # A camera the tests call active has arrived unless a test says otherwise:
    # the card says "Now watching" only for an arrived camera.
    if base["active"] and "state" not in base:
        base["state"], base["arrived"] = "arrived", True
    return {"data": base, "loading": False}


ON = {"data": {"enabled": True}, "loading": False}
OFF = {"data": {"enabled": False}, "loading": False}


def markup(expr):
    out = run(
        'const S = await import("./views/_spectate.js");\n'
        "console.log(JSON.stringify({m: String(%s)}));\n" % expr
    )
    return out["m"]


def control(sp, op, run_=RUN):
    return markup(
        "S.control(%s, %s, %s)" % (json.dumps(run_), json.dumps(sp), json.dumps(op))
    )


def stage(sp, runs=(RUN,)):
    return markup("S.stage(%s, %s)" % (json.dumps(sp), json.dumps(list(runs))))


@needs_node
class TheButton(unittest.TestCase):
    def test_an_idle_camera_offers_watch_with_the_run_id(self):
        m = control(cam(), ON)
        self.assertIn('data-spectate-run="285"', m)
        self.assertIn("Watch", m)
        self.assertNotIn("Watch instead", m)
        self.assertNotIn("disabled", m)

    def test_the_group_on_screen_says_now_watching_and_has_no_button(self):
        m = control(cam(active=True, run=285, target="Tanky", switch_in=40), ON)
        self.assertIn("Now watching", m)
        self.assertNotIn("<button", m)

    def test_another_group_reads_watch_instead_with_the_wait(self):
        m = control(cam(active=True, run=286, switch_in=40), ON)
        self.assertIn("Watch instead", m)
        self.assertIn('data-spectate-run="285"', m)
        self.assertIn("switched in 40 seconds", m)

    def test_after_the_dwell_no_wait_is_promised(self):
        m = control(cam(active=True, run=286, switch_in=0), ON)
        self.assertIn("Watch instead", m)
        self.assertNotIn("seconds", m)

    def test_operator_actions_off_is_a_disabled_button_with_the_reason(self):
        m = control(cam(), OFF)
        self.assertIn("disabled", m)
        self.assertNotIn("data-spectate-run", m)
        self.assertIn("Operator actions are off", m)

    def test_an_unread_camera_is_disabled_and_says_so(self):
        m = control({"data": None, "loading": True}, ON)
        self.assertIn("disabled", m)
        self.assertIn("not been read", m)
        self.assertNotIn("data-spectate-run", m)


@needs_node
class TheCameraCard(unittest.TestCase):
    def test_an_idle_camera_draws_only_the_status_line(self):
        m = stage(cam())
        self.assertIn("data-spectate-msg", m)
        self.assertNotIn("Now watching", m)
        self.assertNotIn("data-spectate-slot", m)

    def test_it_names_the_group_the_target_and_the_picture_slot(self):
        m = stage(cam(active=True, run=285, target="Tanky"))
        self.assertIn("Now watching Bonkers in Scarlet Monastery (the Library)", m)
        self.assertIn("Following Tanky", m)
        self.assertIn('data-spectate-slot data-spectate-stream="%s"' % STREAM, m)

    def test_it_says_whose_interface_is_on_screen(self):
        m = stage(cam(active=True, run=285, target="Tanky"))
        self.assertIn("belongs to the camera", m)

    def test_with_no_target_yet_it_shows_the_directors_reason(self):
        m = stage(cam(active=True, run=285, note="the Watcher is not in the world"))
        self.assertIn("Waiting: the Watcher is not in the world", m)
        self.assertNotIn("Following", m)

    def test_a_run_that_is_not_listed_is_named_by_its_number(self):
        m = stage(cam(active=True, run=999, target="Tanky"), runs=())
        self.assertIn("Now watching run 999", m)

    def test_no_stream_address_is_said_in_words_not_an_empty_player(self):
        m = stage(cam(active=True, run=285, stream=""))
        self.assertIn("no stream address", m)
        self.assertNotIn("data-spectate-slot", m)

    def test_names_from_the_realm_are_escaped(self):
        bad = dict(RUN, guild="<img src=x onerror=alert(1)>")
        m = stage(cam(active=True, run=285), runs=(bad,))
        self.assertNotIn("<img", m)

    def test_the_confirmed_watch_names_the_character_guild_and_place(self):
        w = {
            "watcher": "Watcher",
            "target": "Crag",
            "target_guild": "Cave",
            "zone": "Gnomeregan",
            "subzone": "Engineering Labs",
            "map": 90,
            "instance": 1,
            "attached": True,
            "attached_since": time.time() - 180,
            "last_replace_reason": "",
            "refusal_reason": "",
        }
        m = stage(cam(active=True, run=285, target="Crag", watch=w, expires_in=27 * 60))
        self.assertIn("data-spectate-watch", m)
        self.assertIn("Watching Crag (Cave), Gnomeregan, Engineering Labs", m)
        self.assertIn("for 3 minutes", m)
        self.assertIn("lapses in 27 minutes", m)

    def test_a_refused_watch_renders_its_reason(self):
        w = {
            "watcher": "Watcher",
            "target": "Crag",
            "target_guild": "Cave",
            "zone": "",
            "subzone": "",
            "map": 0,
            "instance": 0,
            "attached": False,
            "attached_since": None,
            "last_replace_reason": "",
            "refusal_reason": "Crag is offline",
        }
        m = stage(
            cam(
                active=True,
                run=285,
                target="Crag",
                state="refused",
                arrived=False,
                reason="Crag is offline",
                watch=w,
            )
        )
        self.assertIn("data-spectate-refusal", m)
        self.assertIn("Could not watch Crag (Cave): Crag is offline", m)
        self.assertNotIn("Now watching", m)

    def test_a_refusal_is_escaped(self):
        w = {
            "watcher": "Watcher",
            "target": "<img src=x onerror=alert(1)>",
            "target_guild": "",
            "zone": "",
            "subzone": "",
            "map": 0,
            "instance": 0,
            "attached": False,
            "attached_since": None,
            "last_replace_reason": "",
            "refusal_reason": "<script>alert(1)</script>",
        }
        m = stage(
            cam(
                active=True,
                run=285,
                target="Crag",
                state="refused",
                arrived=False,
                reason="<script>alert(1)</script>",
                watch=w,
            )
        )
        self.assertNotIn("<script>", m)
        self.assertNotIn("<img", m)

    def test_the_confirmed_watch_caption_is_in_figure_and_not_printed_twice(self):
        # Expected caption wording comes from #3809 acceptance criteria:
        # "Watching Crag (Cave), Gnomeregan, Engineering Labs, for 3 minutes; lapses in 27 minutes"
        w = {
            "watcher": "Watcher",
            "target": "Crag",
            "target_guild": "Cave",
            "zone": "Gnomeregan",
            "subzone": "Engineering Labs",
            "map": 90,
            "instance": 1,
            "attached": True,
            "attached_since": time.time() - 180,
            "last_replace_reason": "",
            "refusal_reason": "",
        }
        m = stage(cam(active=True, run=285, target="Crag", watch=w, expires_in=27 * 60))
        fig = re.search(
            r"<figure\b[^>]*>.*?data-spectate-slot.*?<figcaption\b[^>]*data-spectate-caption[^>]*>(.*?)</figcaption></figure>",
            m,
            re.DOTALL,
        )
        self.assertIsNotNone(fig, m)
        cap = fig.group(1)
        self.assertIn("Watching Crag (Cave), Gnomeregan, Engineering Labs", cap)
        self.assertIn("for 3 minutes", cap)
        self.assertIn("lapses in 27 minutes", cap)
        self.assertEqual(
            m.count("Watching Crag (Cave), Gnomeregan, Engineering Labs"), 1
        )

    def test_a_refused_watch_caption_is_escaped_and_not_printed_twice(self):
        # Expected refusal caption comes from #3809 acceptance criteria:
        # refusal reason rendered in the Watcher figure's figcaption, HTML-escaped, once.
        w = {
            "watcher": "Watcher",
            "target": "<img src=x onerror=alert(1)>",
            "target_guild": "Cave",
            "zone": "",
            "subzone": "",
            "map": 0,
            "instance": 0,
            "attached": False,
            "attached_since": None,
            "last_replace_reason": "",
            "refusal_reason": "<script>alert(1)</script>",
        }
        m = stage(
            cam(
                active=True,
                run=285,
                target="Crag",
                state="refused",
                arrived=False,
                reason="<script>alert(1)</script>",
                watch=w,
            )
        )
        fig = re.search(
            r"<figure\b[^>]*>.*?data-spectate-slot.*?<figcaption\b[^>]*data-spectate-caption[^>]*>(.*?)</figcaption></figure>",
            m,
            re.DOTALL,
        )
        self.assertIsNotNone(fig, m)
        cap = fig.group(1)
        self.assertIn("Could not watch", cap)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", cap)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", cap)
        self.assertNotIn("<script>", m)
        self.assertNotIn("<img", m)
        self.assertEqual(m.count("Could not watch"), 1)

    def test_caption_has_no_text_when_nothing_is_confirmed_or_refused(self):
        # Expected empty caption when no watch row is confirmed and state is not refused (#3809).
        for sp in (
            cam(active=True, run=285, target="Tanky"),
            cam(
                active=True,
                run=285,
                target="Crag",
                state="moving",
                arrived=False,
                watch={"watcher": "Watcher", "target": "Crag", "attached": False},
            ),
        ):
            m = stage(sp)
            fig = re.search(
                r"<figure\b[^>]*>.*?data-spectate-slot.*?<figcaption\b[^>]*data-spectate-caption[^>]*>(.*?)</figcaption></figure>",
                m,
                re.DOTALL,
            )
            self.assertIsNotNone(fig, m)
            self.assertEqual(fig.group(1), "")


CLICK = (
    'const S = await import("./views/_spectate.js");\n'
    "const messages = { text: '' };\n"
    "Object.defineProperty(messages, 'textContent', { set(v) { this.text = v; },"
    " get() { return this.text; } });\n"
    "globalThis.document = { querySelectorAll: () => [messages],"
    " createElement(tag) { return { tag, setAttribute() {}, append() {} }; } };\n"
    "let click;\n"
    "const button = { disabled: false, getAttribute: () => %s,"
    " hasAttribute: (n) => n === %s, addEventListener(_t, f) { click = f; } };\n"
    "const main = { querySelectorAll: (q) => (q.startsWith('button') ? [button] : []),"
    " querySelector: () => null };\n"
    "S.bind(main);\n"
    "globalThis.answer = %s;\n"
    "click();\n"
    "await new Promise((r) => setTimeout(r, 0));\n"
    "console.log(JSON.stringify({posts: globalThis.posts, loads: globalThis.loads,"
    " text: messages.text, disabled: button.disabled}));\n"
)


@needs_node
class TheClick(unittest.TestCase):
    def click(self, answer):
        return run(
            CLICK
            % (json.dumps("285"), json.dumps("data-spectate-run"), json.dumps(answer))
        )

    def test_a_click_posts_the_run_id_and_only_that_then_rereads_the_camera(self):
        got = self.click(
            {"ok": True, "status": 200, "body": {"ok": True}, "failed": ""}
        )
        self.assertEqual(got["posts"], [["/api/spectate", {"run": 285}]])
        self.assertEqual(got["loads"], ["/api/spectate"])
        self.assertEqual(got["text"], "")
        self.assertFalse(got["disabled"])

    def test_a_second_group_inside_the_dwell_shows_the_servers_sentence(self):
        body = {"error": "The camera is on run 7. It can be switched in 70 seconds."}
        got = self.click({"ok": False, "status": 409, "body": body, "failed": ""})
        self.assertIn("switched in 70 seconds", got["text"])
        self.assertFalse(got["disabled"])

    def test_the_operator_switch_being_off_is_said_plainly(self):
        got = self.click({"ok": False, "status": 403, "body": None, "failed": ""})
        self.assertIn("Operator actions are off", got["text"])

    def test_an_unreachable_world_is_said_and_the_button_comes_back(self):
        got = self.click({"ok": False, "status": 503, "body": None, "failed": ""})
        self.assertIn("did not answer", got["text"])
        self.assertFalse(got["disabled"])

    def test_no_answer_at_all_names_the_failure(self):
        got = self.click({"ok": False, "status": 0, "body": None, "failed": "timeout"})
        self.assertIn("did not go through", got["text"])
        self.assertIn("timeout", got["text"])


PLAY = (
    'const S = await import("./views/_spectate.js");\n'
    "const made = [];\n"
    "globalThis.document = { createElement(tag) { const e = { tag, setAttribute() {},"
    " append() {} }; made.push(e); return e; } };\n"
    "const slot = (url) => ({ getAttribute: () => url, append(...n) { this.got = n; } });\n"
    "const mainWith = (s) => ({ querySelectorAll: () => [], querySelector: () => s });\n"
)


@needs_node
class ThePicture(unittest.TestCase):
    def test_the_stream_starts_once_and_the_same_video_survives_a_redraw(self):
        out = run(
            PLAY
            + "const a = slot('%s'), b = slot('%s');\n" % (STREAM, STREAM)
            + "S.bind(mainWith(a)); S.bind(mainWith(b));\n"
            "console.log(JSON.stringify({starts: globalThis.players[0].starts,"
            " players: globalThis.players.length, same: a.got[0] === b.got[0],"
            " video: made.filter((e) => e.tag === 'video').length}));\n"
        )
        self.assertEqual(out["starts"], [["the camera", STREAM]])
        self.assertEqual((out["players"], out["same"], out["video"]), (1, True, 1))

    def test_a_card_that_goes_away_stops_the_picture(self):
        out = run(
            PLAY
            + "S.bind(mainWith(slot('%s'))); S.bind(mainWith(null));\n" % STREAM
            + "console.log(JSON.stringify({stops: globalThis.players[0].stops}));\n"
        )
        self.assertEqual(out["stops"], 1)


RECOVERY_ENV = (
    'const S = await import("./views/_spectate.js");\n'
    "const timers = { timeouts: [], intervals: [], clearedT: [], clearedI: [], nextId: 1 };\n"
    "globalThis.setTimeout = (fn, ms) => { const id = timers.nextId++; timers.timeouts.push({ id, fn, ms, cleared: false }); return id; };\n"
    "globalThis.clearTimeout = (id) => { timers.clearedT.push(id); const t = timers.timeouts.find((x) => x.id === id); if (t) t.cleared = true; };\n"
    "globalThis.setInterval = (fn, ms) => { const id = timers.nextId++; timers.intervals.push({ id, fn, ms, cleared: false }); return id; };\n"
    "globalThis.clearInterval = (id) => { timers.clearedI.push(id); const t = timers.intervals.find((x) => x.id === id); if (t) t.cleared = true; };\n"
    "const made = [];\n"
    "function mkEl(tag) {\n"
    "  const attrs = {}; const listeners = {};\n"
    "  const e = {\n"
    "    tag, attrs, listeners, children: [], hidden: false, textContent: '', style: {},\n"
    "    setAttribute(k, v) { attrs[k] = String(v); },\n"
    "    getAttribute(k) { return attrs[k]; },\n"
    "    append(...ns) { this.children.push(...ns); },\n"
    "    addEventListener(t, fn) { (listeners[t] ||= []).push(fn); },\n"
    "  };\n"
    "  made.push(e); return e;\n"
    "}\n"
    "globalThis.document = { createElement: mkEl, querySelectorAll: () => [] };\n"
    "const slot = (url) => ({ getAttribute: () => url, append(...n) { this.got = n; }, querySelector: () => null });\n"
    "const mainWith = (s) => ({ querySelectorAll: () => [], querySelector: () => s });\n"
    "const byAttr = (a) => made.find((e) => a in e.attrs);\n"
    "const fireNextTimeout = () => { const t = timers.timeouts.find((x) => !x.cleared); if (!t) return false; t.cleared = true; t.fn(); return true; };\n"
)


@needs_node
class TheRecoveryStateMachine(unittest.TestCase):
    def test_http_404_runs_bounded_backoff_posts_recover_once_and_exhausts(self):
        out = run(
            RECOVERY_ENV
            + "globalThis.answer = { ok: true, status: 200, body: { ok: true, recovering: true, queued: true, retry_in: 30, estimate_seconds: 30 } };\n"
            + "S.bind(mainWith(slot('%s')));\n" % STREAM
            + "const p = globalThis.players[0];\n"
            "const snapshots = [];\n"
            "for (let i = 0; i < 6; i++) {\n"
            "  p.note('Could not start the video: 404', 'warn', { code: 'http_404', status: 404 });\n"
            "  const rec = byAttr('data-spectate-recovery');\n"
            "  const txt = byAttr('data-spectate-rec-text');\n"
            "  const att = byAttr('data-spectate-rec-attempt');\n"
            "  const bar = byAttr('role');\n"
            "  const btn = byAttr('data-spectate-retry');\n"
            "  snapshots.push({ hidden: rec.hidden, text: txt.textContent, attempt: att.textContent, barHidden: bar.hidden, valuenow: bar.attrs['aria-valuenow'], btnHidden: btn.hidden });\n"
            "  if (i < 5) fireNextTimeout();\n"
            "}\n"
            "console.log(JSON.stringify({\n"
            "  delays: timers.timeouts.map((t) => t.ms),\n"
            "  posts: globalThis.posts,\n"
            "  starts: p.starts.length,\n"
            "  stops: p.stops,\n"
            "  snapshots,\n"
            "  barRole: byAttr('role').attrs,\n"
            "}));\n"
        )
        self.assertEqual(out["delays"], [3000, 6000, 12000, 20000, 25000])
        self.assertEqual(out["posts"], [["/api/spectate", {"recover": True}]])
        # Initial start + 5 retry starts, each preceded by stop()
        self.assertEqual(out["starts"], 6)
        self.assertEqual(out["stops"], 5)
        self.assertEqual(out["barRole"]["role"], "progressbar")
        self.assertEqual(out["barRole"]["aria-valuemin"], "0")
        self.assertEqual(out["barRole"]["aria-valuemax"], "100")
        self.assertEqual(out["snapshots"][0]["text"], "Watcher reconnecting, about 3 s")
        self.assertEqual(out["snapshots"][0]["attempt"], "Attempt 1 of 5")
        self.assertFalse(out["snapshots"][0]["barHidden"])
        self.assertTrue(out["snapshots"][0]["btnHidden"])
        self.assertEqual(
            out["snapshots"][2]["text"], "Watcher reconnecting, about 12 s"
        )
        self.assertEqual(out["snapshots"][2]["attempt"], "Attempt 3 of 5")
        # After 5 retries exhaust, progress bar hides and Retry stream button appears
        last = out["snapshots"][5]
        self.assertFalse(last["hidden"])
        self.assertTrue(last["barHidden"])
        self.assertFalse(last["btnHidden"])
        self.assertIn("5 attempts", last["text"])

    def test_retry_stream_button_starts_a_fresh_recovery_episode(self):
        out = run(
            RECOVERY_ENV
            + "globalThis.answer = { ok: true, status: 200, body: { ok: true } };\n"
            + "S.bind(mainWith(slot('%s')));\n" % STREAM
            + "const p = globalThis.players[0];\n"
            "for (let i = 0; i < 6; i++) {\n"
            "  p.note('dropped', 'warn', { code: 'webrtc_failed' });\n"
            "  if (i < 5) fireNextTimeout();\n"
            "}\n"
            "const btn = byAttr('data-spectate-retry');\n"
            "btn.listeners.click[0]();\n"
            "p.note('dropped again', 'warn', { code: 'webrtc_disconnected' });\n"
            "console.log(JSON.stringify({\n"
            "  posts: globalThis.posts.length,\n"
            "  starts: p.starts.length,\n"
            "  stops: p.stops,\n"
            "  text: byAttr('data-spectate-rec-text').textContent,\n"
            "  attempt: byAttr('data-spectate-rec-attempt').textContent,\n"
            "  btnHidden: btn.hidden,\n"
            "}));\n"
        )
        self.assertEqual(out["posts"], 2)
        self.assertEqual(out["starts"], 7)
        self.assertEqual(out["stops"], 6)
        self.assertEqual(out["text"], "Watcher reconnecting, about 3 s")
        self.assertEqual(out["attempt"], "Attempt 1 of 5")
        self.assertTrue(out["btnHidden"])

    def test_http_403_from_recover_still_runs_local_whep_retries(self):
        out = run(
            RECOVERY_ENV
            + "globalThis.answer = { ok: false, status: 403, body: null, failed: '' };\n"
            + "S.bind(mainWith(slot('%s')));\n" % STREAM
            + "const p = globalThis.players[0];\n"
            "p.note('404', 'warn', { code: 'http_404', status: 404 });\n"
            "const fired = fireNextTimeout();\n"
            "console.log(JSON.stringify({ fired, starts: p.starts.length, stops: p.stops, posts: globalThis.posts.length }));\n"
        )
        self.assertTrue(out["fired"])
        self.assertEqual(out["starts"], 2)
        self.assertEqual(out["stops"], 1)
        self.assertEqual(out["posts"], 1)

    def test_live_and_stop_picture_clear_all_timers_and_hide_recovery_ui(self):
        out = run(
            RECOVERY_ENV
            + "globalThis.answer = { ok: true, status: 200, body: { ok: true } };\n"
            + "S.bind(mainWith(slot('%s')));\n" % STREAM
            + "const p = globalThis.players[0];\n"
            "p.note('dropped', 'warn', { code: 'webrtc_disconnected' });\n"
            "const beforeLive = { t: timers.timeouts.filter((x) => !x.cleared).length, i: timers.intervals.filter((x) => !x.cleared).length };\n"
            "p.note('Live from the camera.', 'live', { code: 'live' });\n"
            "const afterLive = { t: timers.timeouts.filter((x) => !x.cleared).length, i: timers.intervals.filter((x) => !x.cleared).length, recHidden: byAttr('data-spectate-recovery').hidden };\n"
            "p.note('failed', 'warn', { code: 'webrtc_failed' });\n"
            "S.stopPicture();\n"
            "const afterStop = { t: timers.timeouts.filter((x) => !x.cleared).length, i: timers.intervals.filter((x) => !x.cleared).length, recHidden: byAttr('data-spectate-recovery').hidden };\n"
            "console.log(JSON.stringify({ beforeLive, afterLive, afterStop }));\n"
        )
        self.assertEqual(out["beforeLive"], {"t": 1, "i": 1})
        self.assertEqual(out["afterLive"], {"t": 0, "i": 0, "recHidden": True})
        self.assertEqual(out["afterStop"], {"t": 0, "i": 0, "recHidden": True})

    def test_tick_timer_clears_on_countdown_end_teardown_and_exhaustion_without_leaking(
        self,
    ):
        out = run(
            "const pageListeners = {};\n"
            "globalThis.window = { addEventListener(t, fn) { (pageListeners[t] ||= []).push(fn); } };\n"
            + RECOVERY_ENV
            + "globalThis.answer = { ok: true, status: 200, body: { ok: true } };\n"
            + "S.bind(mainWith(slot('%s')));\n" % STREAM
            + "const p = globalThis.players[0];\n"
            "const activeIntervals = () => timers.intervals.filter((x) => !x.cleared).length;\n"
            "const tickActive = () => { const iv = timers.intervals.find((x) => !x.cleared); if (iv) iv.fn(); };\n"
            # 1. Countdown ticks down from 3 -> 2 -> 1 and self-clears tickTimer at <= 1
            "p.note('404', 'warn', { code: 'http_404', status: 404 });\n"
            "const txt = byAttr('data-spectate-rec-text');\n"
            "tickActive();\n"
            "const afterTick1 = { text: txt.textContent, active: activeIntervals() };\n"
            "tickActive();\n"
            "const afterTick2 = { text: txt.textContent, active: activeIntervals(), clearedCount: timers.clearedI.length };\n"
            # 2. Exhausting all 5 attempts leaves zero active intervals
            "fireNextTimeout();\n"
            "for (let i = 1; i < 6; i++) {\n"
            "  p.note('404', 'warn', { code: 'http_404', status: 404 });\n"
            "  if (i < 5) fireNextTimeout();\n"
            "}\n"
            "const afterExhaust = { active: activeIntervals(), btnHidden: byAttr('data-spectate-retry').hidden };\n"
            # 3. Starting a fresh episode via Retry stream and ending with a non-recoverable error clears tickTimer
            "byAttr('data-spectate-retry').listeners.click[0]();\n"
            "p.note('404', 'warn', { code: 'http_404', status: 404 });\n"
            "const beforeNonRec = activeIntervals();\n"
            "p.note('Server error 502', 'warn', { code: 'http_error', status: 502 });\n"
            "const afterNonRec = activeIntervals();\n"
            # 4. stopPicture() clears tickTimer
            "p.note('dropped', 'warn', { code: 'webrtc_disconnected' });\n"
            "const beforeStop = activeIntervals();\n"
            "S.stopPicture();\n"
            "const afterStop = activeIntervals();\n"
            # 5. pagehide listener clears tickTimer and stops picture
            "S.bind(mainWith(slot('%s')));\n"
            % STREAM
            + "p.note('failed', 'warn', { code: 'webrtc_failed' });\n"
            "const beforePagehide = activeIntervals();\n"
            "(pageListeners.pagehide || []).forEach((fn) => fn());\n"
            "const afterPagehide = activeIntervals();\n"
            "console.log(JSON.stringify({\n"
            "  afterTick1, afterTick2, afterExhaust,\n"
            "  beforeNonRec, afterNonRec, beforeStop, afterStop,\n"
            "  beforePagehide, afterPagehide,\n"
            "  totalIntervals: timers.intervals.length,\n"
            "  clearedIntervals: timers.clearedI.length,\n"
            "}));\n"
        )
        self.assertEqual(
            out["afterTick1"], {"text": "Watcher reconnecting, about 2 s", "active": 1}
        )
        self.assertEqual(
            out["afterTick2"],
            {
                "text": "Watcher reconnecting, about 1 s",
                "active": 0,
                "clearedCount": 1,
            },
        )
        self.assertEqual(out["afterExhaust"], {"active": 0, "btnHidden": False})
        self.assertEqual((out["beforeNonRec"], out["afterNonRec"]), (1, 0))
        self.assertEqual((out["beforeStop"], out["afterStop"]), (1, 0))
        self.assertEqual((out["beforePagehide"], out["afterPagehide"]), (1, 0))
        self.assertGreaterEqual(out["clearedIntervals"], out["totalIntervals"])


@needs_node
class WhepStructuredNotes(unittest.TestCase):
    def test_make_player_emits_structured_codes_and_preserves_text(self):
        out = run_node(
            {"whep.js": app_file("views/now/whep.js")},
            'import { makePlayer } from "./whep.js";\n'
            "globalThis.location = { protocol: 'https:' };\n"
            "const pcs = [];\n"
            "globalThis.RTCPeerConnection = class {\n"
            "  constructor() { this.iceGatheringState = 'complete'; this.connectionState = 'new'; pcs.push(this); }\n"
            "  addTransceiver() {}\n"
            "  async createOffer() { return { sdp: 'v=0' }; }\n"
            "  async setLocalDescription(d) { this.localDescription = d; }\n"
            "  async setRemoteDescription(d) { this.remoteDescription = d; }\n"
            "  close() {}\n"
            "};\n"
            "const notes = [];\n"
            "const video = { srcObject: null, paused: false, play: () => Promise.resolve() };\n"
            "const p = makePlayer(video, (text, kind, detail) => notes.push({ text, kind, detail }));\n"
            "globalThis.fetch = async () => ({ status: 404, headers: { get: () => null }, text: async () => '' });\n"
            "await p.start('Watcher', 'https://stream.example.test/watcher');\n"
            "p.stop();\n"
            "globalThis.fetch = async () => ({ status: 502, headers: { get: () => null }, text: async () => '' });\n"
            "await p.start('Watcher', 'https://stream.example.test/watcher');\n"
            "p.stop();\n"
            "globalThis.fetch = async () => { throw new TypeError('offline'); };\n"
            "await p.start('Watcher', 'https://stream.example.test/watcher');\n"
            "p.stop();\n"
            "globalThis.fetch = async () => ({ status: 201, headers: { get: () => null }, text: async () => 'v=0' });\n"
            "await p.start('Watcher', 'https://stream.example.test/watcher');\n"
            "const livePc = pcs[pcs.length - 1];\n"
            "livePc.ontrack({ streams: [{}] });\n"
            "livePc.connectionState = 'disconnected'; livePc.onconnectionstatechange();\n"
            "livePc.connectionState = 'failed'; livePc.onconnectionstatechange();\n"
            "console.log(JSON.stringify({ notes }));\n",
        )
        details = [
            (n["kind"], n.get("detail")) for n in out["notes"] if n.get("detail")
        ]
        self.assertEqual(
            details,
            [
                ("warn", {"code": "http_404", "status": 404}),
                ("warn", {"code": "http_error", "status": 502}),
                ("warn", {"code": "network_error"}),
                ("live", {"code": "live"}),
                ("warn", {"code": "webrtc_disconnected"}),
                ("warn", {"code": "webrtc_failed"}),
            ],
        )
        # Existing 404 warning copy is preserved
        four_oh_four = [
            n["text"]
            for n in out["notes"]
            if (n.get("detail") or {}).get("code") == "http_404"
        ][0]
        self.assertIn("encoder has not started publishing", four_oh_four)


class TheWiring(unittest.TestCase):
    def test_the_guilds_view_draws_it_on_each_live_group_and_binds_it(self):
        src = app_file("views/guild.js")
        self.assertIn('from "./_spectate.js"', src)
        self.assertIn("watchControl(r, sp, op)", src)
        self.assertIn("bindWatch(main)", src)
        self.assertIn("WATCH_CSS", src)
        self.assertIn('"camera", "operator"', src)

    def test_a_queued_group_has_no_watch_button(self):
        src = app_file("views/guild.js")
        self.assertIn('r.state === "queued" ? "" : watchControl', src)


if __name__ == "__main__":
    unittest.main()
