"""Watch on any character, Stop, the Watcher tile and the Live now list.

Drawn by app/views/_spectate.js and app/views/now/live.js, run under node like
test_app_spectate. Markup is checked as text; a fake document checks that a
click sends the name or the stop and nothing else.
"""

import json
import unittest

from test_app_flagship import app_file, needs_node, run_node
from test_app_spectate import CLICK, FILES, OFF, ON, cam, markup, run

OK = {"ok": True, "status": 200, "body": {"ok": True}, "failed": ""}


def click(answer, value, attr):
    return run(CLICK % (json.dumps(value), json.dumps(attr), json.dumps(answer)))


@needs_node
class TheCharacterButton(unittest.TestCase):
    def mk(self, sp, op, name="Ugga"):
        return markup(
            "S.charButton(%s, %s, %s)"
            % (json.dumps(name), json.dumps(sp), json.dumps(op))
        )

    def test_an_idle_camera_offers_watch_with_the_name(self):
        m = self.mk(cam(), ON)
        self.assertIn('data-spectate-char="Ugga"', m)
        self.assertNotIn("disabled", m)
        self.assertNotIn("Watch instead", m)

    def test_the_character_on_screen_says_now_watching_with_no_button(self):
        m = self.mk(cam(active=True, character="Ugga", spec="character Ugga"), ON)
        self.assertIn("Now watching", m)
        self.assertNotIn("<button", m)

    def test_another_target_reads_watch_instead_with_the_wait_in_the_title(self):
        m = self.mk(cam(active=True, character="Grug", switch_in=40), ON)
        self.assertIn("Watch instead", m)
        self.assertIn("switched in 40 seconds", m)

    def test_operator_off_is_disabled_with_the_reason(self):
        m = self.mk(cam(), OFF)
        self.assertIn("disabled", m)
        self.assertNotIn("data-spectate-char", m)
        self.assertIn("Operator actions are off", m)

    def test_an_unread_camera_is_disabled(self):
        m = self.mk({"data": None, "loading": True}, ON)
        self.assertIn("disabled", m)
        self.assertNotIn("data-spectate-char", m)

    def test_a_hostile_name_is_escaped(self):
        m = self.mk(cam(), ON, name='"><img src=x>')
        self.assertNotIn("<img", m)


@needs_node
class TheJumpButton(unittest.TestCase):
    def mk(self, order, sp, op):
        return markup(
            "S.jumpButton(%s, %s, %s)"
            % (json.dumps(order), json.dumps(sp), json.dumps(op))
        )

    def test_a_run_order_carries_the_run_id(self):
        m = self.mk({"run": 285}, cam(), ON)
        self.assertIn('data-spectate-run="285"', m)
        self.assertIn("Jump in", m)

    def test_a_character_order_carries_the_name(self):
        m = self.mk({"character": "Tanky"}, cam(), ON)
        self.assertIn('data-spectate-char="Tanky"', m)

    def test_the_group_the_camera_is_on_says_now_watching(self):
        self.assertIn(
            "Now watching", self.mk({"run": 285}, cam(active=True, run=285), ON)
        )
        on = cam(active=True, character="Tanky")
        self.assertIn("Now watching", self.mk({"character": "Tanky"}, on, ON))

    def test_operator_off_disables_it(self):
        m = self.mk({"run": 285}, cam(), OFF)
        self.assertIn("disabled", m)
        self.assertNotIn("data-spectate-run", m)


@needs_node
class TheStopAndTheTile(unittest.TestCase):
    def mk(self, sp, op, idle=False):
        return markup(
            "S.stage(%s, [], %s, %s)"
            % (json.dumps(sp), json.dumps(op), json.dumps(idle))
        )

    def test_a_character_order_reads_now_watching_the_name_with_a_stop_button(self):
        sp = cam(active=True, character="Ugga", target="Ugga", spec="character Ugga")
        m = self.mk(sp, ON)
        self.assertIn("Now watching Ugga", m)
        self.assertIn("data-spectate-stop", m)
        self.assertIn("data-spectate-slot", m)

    def test_no_stop_button_while_operator_actions_are_off(self):
        m = self.mk(cam(active=True, character="Ugga", target="Ugga"), OFF)
        self.assertNotIn("data-spectate-stop", m)

    def test_an_idle_tile_says_so_and_draws_no_picture(self):
        m = self.mk(cam(), ON, idle=True)
        self.assertIn("not following anyone", m)
        self.assertNotIn("data-spectate-slot", m)
        self.assertNotIn("data-spectate-stop", m)

    def test_an_idle_card_is_not_drawn_unless_asked_for(self):
        self.assertNotIn("not following anyone", self.mk(cam(), ON, idle=False))


@needs_node
class TheClicks(unittest.TestCase):
    def test_a_character_click_posts_the_name_only(self):
        got = click(OK, "Ugga", "data-spectate-char")
        self.assertEqual(got["posts"], [["/api/spectate", {"character": "Ugga"}]])

    def test_a_stop_click_posts_stop_true_only(self):
        got = click(OK, "", "data-spectate-stop")
        self.assertEqual(got["posts"], [["/api/spectate", {"stop": True}]])

    def test_a_refused_character_shows_the_servers_sentence(self):
        body = {"error": "The camera is on run 7. It can be switched in 70 seconds."}
        got = click(
            {"ok": False, "status": 409, "body": body, "failed": ""},
            "Ugga",
            "data-spectate-char",
        )
        self.assertIn("switched in 70 seconds", got["text"])


RUN = {
    "id": 285,
    "guild": "Bonkers",
    "place": "Scarlet Monastery",
    "keyword": "",
    "live": True,
    "bosses_done": 1,
    "bosses_total": 4,
    "deaths": 2,
    "seconds_inside": 900,
    "party": [
        {"name": "Tanky", "seat": "tank", "class": "Warrior", "level": 40},
        {"name": "Heely", "seat": "healer", "class": "Priest", "level": 40},
    ],
}


def envelope(runs, runs_state="ok"):
    return {
        "generated_at": 1700000000,
        "version": "3",
        "partial": False,
        "sources": {"runs": {"state": runs_state}},
        "unknowns": [],
        "data": {
            "shell": None,
            "realm": None,
            "attention": [],
            "attention_total": 0,
            "guilds": [],
            "families": [],
            "runs": runs,
        },
    }


RAID = {
    "id": 301,
    "guild": "Cave",
    "place": "Molten Core",
    "keyword": "mc",
    "band": "raid",
    "live": True,
    "bosses_done": 2,
    "bosses_total": 10,
    "deaths": 0,
    "seconds_inside": 1800,
    "party": [
        {"name": "Tanky", "seat": "tank", "class": "Warrior", "level": 60},
        {"name": "Heely", "seat": "healer", "class": "Priest", "level": 60},
    ],
}


def live_section(read):
    files = {k: (v if v is not None else app_file(k)) for k, v in FILES.items()}
    for path in (
        "views/now/live.js",
        "views/now/data.js",
        "views/_runs.js",
        "families.js",
        "modal.js",
        "models/time.js",
        "models/guildruns.js",
    ):
        files[path] = app_file(path)
    failed = "true" if read.get("error") else "false"
    out = run_node(
        files,
        "globalThis.window = { addEventListener() {} };\n"
        'const D = await import("./views/now/data.js");\n'
        'const L = await import("./views/now/live.js");\n'
        "console.log(JSON.stringify({m: String(L.section(D.nowModel(%s), %s))}));\n"
        % (json.dumps(read), failed),
    )
    return out["m"]


@needs_node
class TheLiveList(unittest.TestCase):
    def test_a_live_run_is_listed_with_progress_and_seat_chips(self):
        m = live_section({"data": envelope([RUN]), "at": 1})
        self.assertIn(">Scarlet Monastery</a>", m)
        self.assertIn('<span class="lr-guild">Bonkers</span>', m)
        self.assertIn("1 of 4 bosses down", m)
        self.assertIn("2 deaths", m)
        self.assertIn("15m inside", m)
        self.assertIn("seat-chips", m)
        self.assertIn("Tanky", m)
        self.assertIn('aria-label="tank"', m)
        self.assertIn('href="#/runs/285"', m)
        # The camera is not offered from this list any more: the Now page
        # carries the watcher as a line, and no row jumps the camera in.
        self.assertNotIn("Jump in", m)
        self.assertNotIn("data-spectate", m)

    def test_a_raid_is_listed_with_progress_and_seat_chips_and_no_jump_in(self):
        # Exchange for the deleted every-kind listing test: a raid-band
        # compact renders through the same run row as a dungeon (title,
        # boss progress, seat chips, time inside), and no row of any
        # band offers the camera any more.
        m = live_section({"data": envelope([RAID]), "at": 1})
        self.assertIn(">Molten Core</a>", m)
        self.assertIn('<span class="lr-guild">Cave</span>', m)
        self.assertIn("2 of 10 bosses down", m)
        self.assertIn("30m inside", m)
        self.assertIn("seat-chips", m)
        self.assertIn("Tanky", m)
        self.assertIn('href="#/runs/301"', m)
        self.assertNotIn("Jump in", m)
        self.assertNotIn("data-spectate", m)

    def test_the_group_on_screen_is_not_marked_and_not_offered(self):
        # Exchange for the deleted on-screen marking test: the camera
        # left the Now page, so the live list neither marks a run as
        # being watched nor offers a Jump in for it.
        m = live_section({"data": envelope([RUN]), "at": 1})
        self.assertIn(">Scarlet Monastery</a>", m)
        self.assertIn('<span class="lr-guild">Bonkers</span>', m)
        self.assertNotIn("Now watching", m)
        self.assertNotIn("Jump in", m)
        self.assertNotIn("data-spectate", m)

    def test_nothing_live_is_said_in_words(self):
        m = live_section({"data": envelope([]), "at": 1})
        self.assertIn("No dungeon, raid or battleground is live right now", m)

    def test_a_failed_read_does_not_claim_nothing_is_live(self):
        m = live_section({"data": None, "error": "x"})
        self.assertIn("did not answer", m)
        self.assertNotIn("is live right now", m)

    def test_an_unmeasured_runs_source_is_worded_not_zero(self):
        env = envelope(None, runs_state="failed")
        del env["data"]["runs"]
        m = live_section({"data": env, "at": 1})
        self.assertIn("The runs read did not answer", m)
        self.assertNotIn("Live now (0)", m)


class TheWiring(unittest.TestCase):
    def test_now_reads_draws_the_watcher_line_and_the_live_list(self):
        src = app_file("views/now.js")
        for needle in (
            "NOW_READ",
            '"/api/v3/now"',
            "liveSection(",
            "watcherSection(",
            "data-theater-toggle",
        ):
            self.assertIn(needle, src, needle)
        # The Watcher stage and its camera controls left the Now page with
        # the port; they live on the family and member pages now.
        self.assertNotIn("watchStage(", src)
        self.assertNotIn("bindWatch(main)", src)

    def test_the_fetch_layer_and_the_watch_control_load_without_a_document(self):
        # The Node renderers (family view tests) import these with no DOM.
        out = run_node(
            {
                "api.js": app_file("api.js"),
                "focus.js": app_file("focus.js"),
                "ui.js": app_file("ui.js"),
                "views/_spectate.js": app_file("views/_spectate.js"),
                "views/now/whep.js": app_file("views/now/whep.js"),
            },
            'const S = await import("./views/_spectate.js");\n'
            "console.log(JSON.stringify({ok: typeof S.charButton}));\n",
        )
        self.assertEqual(out["ok"], "function")

    def test_bind_survives_a_view_whose_renderer_stubs_every_selector(self):
        # Node renderers (test_table_sort) answer querySelector with a stub that
        # is not an element; a view with no Watcher slot must still bind.
        out = run(
            'const S = await import("./views/_spectate.js");\n'
            "const main = { querySelectorAll: () => [], querySelector: () => ({ on: {} }) };\n"
            "S.bind(main);\n"
            "console.log(JSON.stringify({ok: true, players: (globalThis.players || []).length}));\n"
        )
        self.assertEqual(out, {"ok": True, "players": 0})

    def test_every_family_member_gets_a_button_present_or_not(self):
        # An absent member is refused in words by the bridge ("not in the
        # world"), which the tile shows; the page does not hide the button.
        src = app_file("views/family.js")
        self.assertNotIn("m.present ? charButton", src)
        self.assertIn("charButton(m.name", src)

    def test_roster_family_and_member_views_carry_and_bind_watch(self):
        for view in ("members", "family", "member"):
            src = app_file("views/%s.js" % view)
            for needle in ("charButton(", "bindWatch(", "WATCH_READ"):
                self.assertIn(needle, src, view + " " + needle)


if __name__ == "__main__":
    unittest.main()
