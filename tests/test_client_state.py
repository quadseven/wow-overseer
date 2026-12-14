"""A streamed head whose game client is out of the world must not read LIVE.

infra#10400: after slow-auth failures two heads' clients sat at the login
screen for 4 days 18 hours. The world held both characters headless, so every
card said present and the Now page's badge said LIVE the whole time. The
client host's watchdog now reports each client's own world connection to
POST /api/streamclient; every streamed card carries it as `client`, and a live
tile whose client is disconnected says "client disconnected since HH:MM".
"""

import io
import pathlib
import shutil
import sys
import time
import unittest

from _stub_modules import PYMYSQL, stub_modules

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
with stub_modules(pymysql=PYMYSQL):
    import clientstate
    import map_server

from test_app_shell import node_module
from test_app_now_keepslots import run as page_run

NODE = unittest.skipUnless(
    shutil.which("node"), "node is needed to run the app's modules"
)


class Record(unittest.TestCase):
    def test_a_new_state_starts_now_without_a_reported_since(self):
        rec = clientstate.accept(None, clientstate.DISCONNECTED, None, 1000.0)
        self.assertEqual(rec, {"state": "disconnected", "since": 1000.0, "at": 1000.0})

    def test_the_same_state_keeps_its_start(self):
        rec = clientstate.accept(None, "disconnected", None, 1000.0)
        rec = clientstate.accept(rec, "disconnected", None, 1060.0)
        self.assertEqual(rec["since"], 1000.0)
        self.assertEqual(rec["at"], 1060.0)

    def test_a_changed_state_starts_again(self):
        rec = clientstate.accept(None, "disconnected", None, 1000.0)
        rec = clientstate.accept(rec, "connected", None, 1060.0)
        self.assertEqual(rec["since"], 1060.0)

    def test_a_reported_since_wins(self):
        rec = clientstate.accept(None, "disconnected", 500.0, 1000.0)
        self.assertEqual(rec["since"], 500.0)

    def test_since_is_clamped_to_now_and_to_thirty_days(self):
        now = 10_000_000.0
        self.assertEqual(clientstate.parse_since(str(now + 99), now), now)
        self.assertEqual(
            clientstate.parse_since("1", now), now - clientstate.MAX_SINCE_AGE
        )
        self.assertIsNone(clientstate.parse_since("soon", now))
        self.assertIsNone(clientstate.parse_since("nan", now))

    def test_only_the_two_states_are_accepted(self):
        self.assertEqual(clientstate.refusal("connected"), "")
        self.assertEqual(clientstate.refusal("disconnected"), "")
        self.assertIn("state must be one of", clientstate.refusal("maybe"))


class Describe(unittest.TestCase):
    def test_a_disconnected_client_says_since_when(self):
        rec = clientstate.accept(None, "disconnected", 1000.0, 1300.0)
        self.assertEqual(
            clientstate.describe(rec, 1300.0),
            {"connected": False, "since": 1000, "age_seconds": 300},
        )

    def test_a_stale_report_is_unknown(self):
        rec = clientstate.accept(None, "disconnected", 1000.0, 1000.0)
        self.assertIsNone(
            clientstate.describe(rec, 1000.0 + clientstate.STALE_SECONDS + 1)
        )

    def test_no_report_is_unknown(self):
        self.assertIsNone(clientstate.describe(None, 1000.0))

    def test_only_streamed_cards_are_annotated(self):
        cards = [
            {"name": "Zug", "broadcast_url": "https://stream.example/devzug"},
            {"name": "Uzza", "broadcast_url": None},
        ]
        recs = {"Zug": clientstate.accept(None, "disconnected", 900.0, 1000.0)}
        clientstate.annotate(cards, recs, 1000.0)
        self.assertEqual(
            cards[0]["client"], {"connected": False, "since": 900, "age_seconds": 100}
        )
        self.assertNotIn("client", cards[1])


class FakeHandler(map_server.Handler):
    def __init__(self, query):
        self.path = "/api/streamclient?" + query
        self.rfile = io.BytesIO(b"")
        self.headers = {"Content-Length": "0"}
        self.sent = []

    def _send(self, code, ctype, body):
        self.sent.append((code, ctype, body))


class Route(unittest.TestCase):
    def setUp(self):
        saved = dict(map_server._CLIENTS)
        map_server._CLIENTS.clear()
        self.addCleanup(
            lambda: (map_server._CLIENTS.clear(), map_server._CLIENTS.update(saved))
        )

    def post(self, query):
        h = FakeHandler(query)
        h.do_POST()
        return h.sent[-1]

    def test_it_is_a_post_route(self):
        self.assertIs(
            map_server.Handler.POST_ROUTES["/api/streamclient"],
            map_server.Handler._clientstate_post,
        )

    def test_a_report_lands_on_the_streamed_card(self):
        since = int(time.time()) - 600
        code, _, _ = self.post("name=Zug&state=disconnected&since=%d" % since)
        self.assertEqual(code, 200)
        cards = [{"name": "Zug", "broadcast_url": "https://stream.example/devzug"}]
        map_server._with_client_state(cards)
        self.assertFalse(cards[0]["client"]["connected"])
        self.assertEqual(cards[0]["client"]["since"], since)

    def test_a_bad_name_or_state_is_refused(self):
        self.assertEqual(self.post("name=Z&state=connected")[0], 400)
        self.assertEqual(self.post("name=Zug&state=gone")[0], 400)
        self.assertEqual(map_server._CLIENTS, {})

    def test_the_family_and_wall_reads_annotate_their_cards(self):
        src = pathlib.Path(map_server.__file__).read_text(encoding="utf-8")
        family = src[src.index("def _family(") : src.index("def _wall(")]
        wall = src[src.index("def _wall(") : src.index("def _auras(")]
        self.assertIn('_with_client_state(payload.get("members"))', family)
        self.assertIn('_with_client_state(payload["observers"])', family)
        self.assertIn('_with_client_state(built_payload.get("members"))', wall)
        self.assertIn("_with_client_state(observers)", wall)


def dark(script):
    return node_module(
        "views/now/dark.js", "console.log(JSON.stringify(" + script + "));"
    )


@NODE
class Badge(unittest.TestCase):
    # 2026-12-08T05:18:00Z
    SINCE = 1765171080

    def test_a_disconnected_client_replaces_live(self):
        got = dark("M.clientDownText({connected: false, since: %d}, true)" % self.SINCE)
        self.assertEqual(got, "client disconnected since 05:18")

    def test_the_badge_word_says_it_in_place_of_live(self):
        got = dark(
            "M.badgeWord('live', false, {connected: false, since: %d})" % self.SINCE
        )
        self.assertRegex(got, r"^client disconnected since \d\d:\d\d$")

    def test_it_wins_over_stalled_too(self):
        got = dark(
            "M.badgeWord('live', true, {connected: false, since: %d})" % self.SINCE
        )
        self.assertRegex(got, r"^client disconnected since ")

    def test_a_connected_or_unknown_client_changes_nothing(self):
        got = dark(
            "[M.badgeWord('live', false, {connected: true, since: 1}),"
            " M.badgeWord('live', false, null), M.badgeWord('live', true)]"
        )
        self.assertEqual(got, ["LIVE", "LIVE", "STALLED"])

    def test_other_states_still_are_not_its_business(self):
        self.assertIsNone(
            dark("M.badgeWord('off', false, {connected: false, since: 1})")
        )


@NODE
class NowPage(unittest.TestCase):
    """The whole Now page, drawn as main.js draws it, with a live picture."""

    def test_a_live_tile_whose_client_is_gone_says_so_and_recovers(self):
        got = page_run(
            """
            const since = Math.floor(Date.now() / 1000) - 3600;
            const wall = (client) => {
              const w = wallRead();
              w.data.members[1].client = client;
              return w;
            };
            await draw(ctx("clears Ragefire", wall({ connected: false, since })));
            for (const pc of open) {
              try { pc.ontrack({ streams: [{}] }); } catch (e) { /* play() is not in this DOM */ }
            }
            const badge = () => slot("Zugling").querySelector(".st-badge").lastChild.textContent;
            const down = badge();
            const grug = slot("Grugling").querySelector(".st-badge").lastChild.textContent;
            await draw(ctx("clears Ragefire", wall({ connected: true, since })));
            return { down, grug, back: badge(), state: streams.stateOf("Zugling") };
            """
        )
        self.assertEqual(got["state"], "live")
        self.assertRegex(got["down"], r"^client disconnected since \d\d:\d\d$")
        self.assertEqual(got["grug"], "LIVE")
        self.assertEqual(got["back"], "LIVE")


if __name__ == "__main__":
    unittest.main()
