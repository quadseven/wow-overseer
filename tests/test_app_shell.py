"""The operations app's shell: the page, the files it loads, the router, the
fetch layer's server half and the /api/v2 namespace.

The page is index.html; its modules live in app/ and are served one file at a
time from /app/. The classic page it replaced is gone, and /classic with it.
The router and the markup helpers are pure modules, run under node.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv2
    import basepath
    import map_server
    from apiv2 import operator as v2operator

PAGE = (HERE / "index.html").read_text(encoding="utf-8")
APP = HERE / "app"
APP_FILES = sorted(p for p in APP.rglob("*") if p.suffix in (".js", ".css"))


def node_module(module, script, realm=None, setup=""):
    """Run `script` (ES module code) with `module` (a file in app/) imported
    as M. The app is copied whole beside a package.json saying it is ES
    modules, so a module's own imports resolve whatever node's version.
    `realm`, when given, is an /api/realm payload families.js learns first.
    `setup`, when given, runs before importing families.js and `module`."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "app"
        shutil.copytree(APP, root)
        (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        dst = root / module
        if setup:
            learn = ""
            if realm is not None:
                learn = "const F = await import(%s);\nF.learn(%s);\n" % (
                    json.dumps((root / "families.js").as_uri()),
                    json.dumps(realm),
                )
            code = "const APP_ROOT = %s;\n%s\n%sconst M = await import(%s);\n%s" % (
                json.dumps(root.as_uri() + "/"),
                setup,
                learn,
                json.dumps(dst.as_uri()),
                script,
            )
        else:
            learn = ""
            if realm is not None:
                learn = "import * as F from %s;\nF.learn(%s);\n" % (
                    json.dumps((root / "families.js").as_uri()),
                    json.dumps(realm),
                )
            code = "%simport * as M from %s;\n%s" % (
                learn,
                json.dumps(dst.as_uri()),
                script,
            )
        out = subprocess.run(
            [shutil.which("node"), "--input-type=module", "-e", code],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


class FakeHandler(map_server.Handler):
    """A Handler with the socket cut off: a request in, what was sent out."""

    def __init__(self, path="/", headers=None, command="GET"):
        self.path = path
        self.command = command
        self.headers = headers or {}
        self.sent = []
        self.lines = []
        self.wfile = self

    # The real _send runs; only the socket is fake.
    def send_response(self, code, message=None):
        self.lines.append(("status", code))

    def send_header(self, key, value):
        self.lines.append((key, value))

    def end_headers(self):
        self.lines.append(("end", None))

    def write(self, body):
        self.sent.append(body)

    def status(self):
        return next(v for k, v in self.lines if k == "status")

    def header(self, name):
        return next((v for k, v in self.lines if k == name), None)

    def body(self):
        return b"".join(self.sent)


def get(path, headers=None):
    h = FakeHandler(path, headers)
    h.do_GET()
    return h


class _PageURLs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []
        self.asset_urls = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        for name in ("href", "src"):
            url = attributes.get(name)
            if url is not None:
                self.urls.append(url)
                rels = set(attributes.get("rel", "").split())
                if tag == "script" or (
                    tag == "link" and rels.intersection({"stylesheet", "preconnect"})
                ):
                    self.asset_urls.append(url)


def page_urls(page):
    parser = _PageURLs()
    parser.feed(page)
    return parser


class ThePage(unittest.TestCase):
    def test_every_url_on_the_page_starts_at_the_mount(self):
        # A root-anchored URL on a page served under a prefix reads the realm
        # at the root (basepath.py). Every URL here is built on the placeholder.
        for url in page_urls(PAGE).urls:
            self.assertTrue(url.startswith(basepath.PLACEHOLDER + "/"), url)

    def test_the_served_page_has_no_third_party_asset_or_preconnect_url(self):
        page = get("/").body().decode("utf-8")
        for url in page_urls(page).asset_urls:
            self.assertFalse(url.startswith(("http://", "https://")), url)

    def test_the_page_tells_the_app_where_it_is_mounted(self):
        self.assertIn(
            '<meta name="overseer-base" content="%s">' % basepath.PLACEHOLDER, PAGE
        )
        app = (APP / "api.js").read_text(encoding="utf-8")
        self.assertIn('meta[name="overseer-base"]', app)
        self.assertIn("export function u(path)", app)

    def test_the_app_never_fetches_outside_the_mount_helper(self):
        for path in APP_FILES:
            if path.suffix != ".js":
                continue
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"""fetch\(\s*["'`]/""", path.name)
            self.assertNotRegex(text, r"""import\(\s*["'`]/""", path.name)

    def test_the_font_and_icon_styles_are_local(self):
        self.assertIn('href="__OVERSEER_BASE__/app/__OVERSEER_BUILD__/fonts.css"', PAGE)
        self.assertNotRegex(PAGE, r"https?://(?:fonts\.|unpkg\.)")

    def test_it_opens_full_screen_from_the_home_screen(self):
        for tag in (
            '<meta name="apple-mobile-web-app-capable" content="yes">',
            '<meta name="mobile-web-app-capable" content="yes">',
            "viewport-fit=cover",
            'rel="manifest" href="__OVERSEER_BASE__/manifest.webmanifest"',
            'rel="apple-touch-icon" href="__OVERSEER_BASE__/apple-touch-icon.png"',
        ):
            self.assertIn(tag, PAGE)

    def test_jquery_is_gone_from_the_app(self):
        # One exception, and only one: the paperdoll's model stage reuses the
        # classic Armory's 3D viewer, a third-party script that needs jQuery.
        # It loads both lazily, when a model comes near the screen; the page
        # and every other module stay free of it.
        self.assertNotIn("jquery", PAGE.lower())
        for path in APP_FILES:
            if path.relative_to(APP).as_posix() == "views/_model.js":
                continue
            self.assertNotIn(
                "jquery", path.read_text(encoding="utf-8").lower(), path.name
            )

    def test_the_theme_is_set_before_the_first_paint(self):
        tag = '<script src="__OVERSEER_BASE__/app/__OVERSEER_BUILD__/theme-init.js"></script>'
        boot = PAGE.index(tag)
        self.assertLess(boot, PAGE.index("/tokens.css"))
        theme_script = (APP / "theme-init.js").read_text(encoding="utf-8")
        self.assertIn('localStorage.getItem("overseer.theme")', theme_script)
        self.assertIn('setAttribute("data-theme"', theme_script)

    def test_the_module_loads_last(self):
        self.assertTrue(
            PAGE.rstrip().endswith(
                '<script type="module" src="__OVERSEER_BASE__/app/__OVERSEER_BUILD__/main.js"></script>\n</body>\n</html>'.strip()
            )
        )


class TheTokens(unittest.TestCase):
    TOKENS = (APP / "tokens.css").read_text(encoding="utf-8")
    CSS = (APP / "app.css").read_text(encoding="utf-8")

    def test_dark_and_light_both_exist_and_the_system_decides_by_default(self):
        self.assertIn("--color-bg: #17130B;", self.TOKENS)
        self.assertIn(':root[data-theme="light"]', self.TOKENS)
        self.assertIn("@media (prefers-color-scheme: light)", self.TOKENS)
        self.assertIn(':root:not([data-theme="dark"])', self.TOKENS)

    def test_the_type_scale_and_status_colours(self):
        for token in (
            "--fs-0: 11px",
            "--fs-2: 14px",
            "--fs-5: 28px",
            "--ok:",
            "--warn:",
            "--bad:",
            "--warn-line:",
            "--bad-line:",
        ):
            self.assertIn(token, self.TOKENS)

    def test_every_class_colour_exists_in_both_themes(self):
        for cls in (
            "warrior",
            "paladin",
            "rogue",
            "priest",
            "mage",
            "shaman",
            "druid",
            "hunter",
            "warlock",
        ):
            self.assertEqual(self.TOKENS.count("--cls-%s:" % cls), 3, cls)

    def test_focus_is_visible_and_taps_are_44px(self):
        self.assertIn(
            ":focus-visible { outline: 2px solid var(--color-accent); outline-offset: 2px;",
            self.CSS,
        )
        self.assertIn(
            "min-height: 44px",
            self.CSS[self.CSS.index(".btn {") : self.CSS.index(".btn:disabled")],
        )
        self.assertIn("min-height: 48px", self.CSS[self.CSS.index(".tab {") :])

    def test_script_focus_targets_have_inset_outline(self):
        self.assertIn(
            ":focus-visible { outline: 2px solid var(--color-accent); outline-offset: 2px; border-radius: 2px; }",
            self.CSS,
        )
        self.assertIn(
            'main:focus-visible, [tabindex="-1"]:focus-visible { outline: 2px solid var(--color-accent); outline-offset: -2px; }',
            self.CSS,
        )
        self.assertNotIn(
            'main:focus-visible, [tabindex="-1"]:focus-visible { outline: none; }',
            self.CSS,
        )

    def test_headings_never_go_above_500(self):
        for weight in re.findall(r"font-weight:\s*(\d+)", self.TOKENS + self.CSS):
            self.assertLessEqual(int(weight), 500)

    def test_the_tooltip_stays_dark_in_both_themes(self):
        light = self.TOKENS[self.TOKENS.index(':root[data-theme="light"]') :]
        self.assertNotIn("--tip-bg", light)


class TheHouseRules(unittest.TestCase):
    def test_ascii_and_no_em_dashes(self):
        for path in [
            HERE / "index.html",
            *APP_FILES,
            *sorted((HERE / "apiv2").glob("*.py")),
        ]:
            text = path.read_text(encoding="utf-8")
            self.assertTrue(text.isascii(), path.name)


class TheServer(unittest.TestCase):
    def test_a_worn_bonus_is_read_as_its_score(self):
        # /api/upgrades sends a worn item's extras as {enchants, stats, score};
        # the panel once printed the object as a number: "+NaN".
        src = (APP / "views" / "_members.js").read_text(encoding="utf-8")
        self.assertIn("function bonusScore(b)", src)
        self.assertNotIn("score(s.worn.bonus)", src)

    def test_a_name_outside_the_roster_reads_only_the_roster(self):
        src = (APP / "views" / "member.js").read_text(encoding="utf-8")
        # Until the roster is in and holds the name, only the roster is read:
        # main.js widens the reads once it holds the name.
        self.assertIn(
            'if (!roster || !byName(roster.members).has(ctx.params.name)) return ["/api/v2/roster"];',
            src,
        )
        main = (APP / "main.js").read_text(encoding="utf-8")
        self.assertIn("module.reads(ctx)", main)

    def test_search_takes_the_keys_typed_straight_after_the_slash(self):
        # The box was focused on a timer, so a quick "/Grug" lost its letters
        # to the page and Enter opened nothing. open() focuses it at once.
        src = (APP / "search.js").read_text(encoding="utf-8")
        opener = src[src.index("export function open()") :]
        opener = opener[: opener.index("\n}\n")]
        self.assertIn("input.focus();", opener)
        self.assertNotIn("setTimeout", opener)

    def test_ghosts_and_stuck_are_counted_from_the_roster_everywhere(self):
        # The wall carries no ghost state, so Now said "Ghosts not measured"
        # while Members listed ghosts; the guild's Stuck tile never counted.
        # Since the Stitch port the counts come from the one /api/v3/now
        # payload, which the bridge composes from the same roster, shaped
        # once per draw by data.js and handed to both the chips and the
        # summary, so the two say one count (test_app_now_port.py).
        views = APP / "views"
        now = (views / "now.js").read_text(encoding="utf-8")
        guild = (views / "guild.js").read_text(encoding="utf-8")
        self.assertIn('"/api/v3/now"', now)
        self.assertNotIn('"/api/v2/roster"', now)
        self.assertNotIn('"/api/v2/stuck"', now)
        self.assertEqual(now.count("D.needsCounts(m)"), 1)
        self.assertNotIn("m.ghost === true", now)
        self.assertNotIn(
            "m.ghost === true", (views / "map.js").read_text(encoding="utf-8")
        )
        self.assertRegex(guild, r'progress:\s*\[[^\]]*"roster"')
        self.assertNotIn('tile("Stuck", notMeasured()', guild)

    def test_nothing_still_points_at_the_classic_page(self):
        # Every section has its own view now: no stub, no link to /classic.
        self.assertFalse((APP / "views" / "_pending.js").exists())
        self.assertNotIn("classicFor", (APP / "router.js").read_text(encoding="utf-8"))
        self.assertNotIn("/classic", PAGE)

    def test_the_root_serves_the_app_and_the_classic_page_is_gone(self):
        app = get("/")
        self.assertEqual(app.status(), 200)
        self.assertRegex(
            app.body().decode("utf-8"),
            r'<script type="module" src="/app/[0-9a-f]{12}/main\.js">',
        )
        for old in ("/classic", "/classic.html"):
            self.assertNotIn(old, map_server.Handler.GET_ROUTES)
            self.assertEqual(get(old).status(), 404, old)
        self.assertFalse((HERE / "classic.html").exists())

    def test_a_prefixed_realm_gets_its_prefix_in_the_app(self):
        original = map_server.BASE_PATH
        map_server.BASE_PATH = "/dev"
        try:
            body = get("/").body().decode("utf-8")
        finally:
            map_server.BASE_PATH = original
        self.assertIn('<meta name="overseer-base" content="/dev">', body)
        self.assertRegex(body, r'src="/dev/app/[0-9a-f]{12}/main\.js"')
        self.assertNotIn(basepath.PLACEHOLDER, body)

    def test_app_files_are_served_with_their_types(self):
        js = get("/app/main.js")
        self.assertEqual(js.status(), 200)
        self.assertEqual(js.header("Content-Type"), "text/javascript; charset=utf-8")
        css = get("/app/tokens.css")
        self.assertEqual(css.header("Content-Type"), "text/css; charset=utf-8")
        self.assertEqual(get("/app/views/operator.js").status(), 200)

    def test_an_app_file_is_opened_at_the_real_path_that_was_checked(self):
        # _app_file hands _send_file the real path it resolved and checked,
        # and _send_file opens exactly that path, never one rebuilt from the
        # request (CodeQL alert 26).
        sent = []
        real = map_server.Handler._send_file

        def spy(
            handler, name, ctype, transform=None, path="", cache_control="no-store"
        ):
            sent.append(path)
            return real(
                handler, name, ctype, transform, path=path, cache_control=cache_control
            )

        with mock.patch.object(map_server.Handler, "_send_file", spy):
            self.assertEqual(get("/app/views/now.js").status(), 200)
        app = os.path.realpath(os.path.join(map_server.HERE, "app"))
        self.assertEqual(sent, [os.path.join(app, "views", "now.js")])

    def test_nothing_else_is_reachable_through_the_app_prefix(self):
        for path in (
            "/app/../map_server.py",
            "/app/..%2Fmap_server.py",
            "/app/x.py",
            "/app/Main.js",
            "/app/views/../../bridge.py",
            "/app/",
            "/app/missing.js",
            "/app/.hidden.js",
            "/app//main.js",
        ):
            self.assertEqual(get(path).status(), 404, path)

    def test_a_get_carries_an_etag_and_an_unchanged_one_is_a_304(self):
        first = get("/app/app.css")
        tag = first.header("ETag")
        self.assertRegex(tag, r'^"[0-9a-f]{24}"$')
        self.assertEqual(first.header("Cache-Control"), "no-cache")
        again = get("/app/app.css", {"If-None-Match": tag})
        self.assertEqual(again.status(), 304)
        self.assertEqual(again.body(), b"")
        other = get("/app/app.css", {"If-None-Match": '"0000"'})
        self.assertEqual(other.status(), 200)

    def test_posts_and_errors_stay_uncached(self):
        h = FakeHandler("/api/chat", command="POST")
        h._send(200, "application/json", b"{}")
        self.assertEqual(h.header("Cache-Control"), "no-store")
        self.assertIsNone(h.header("ETag"))
        missing = get("/nope")
        self.assertEqual(missing.header("Cache-Control"), "no-store")

    def test_the_realm_reports_the_pages_version(self):
        # `page` and `app_page` stay in the payload (the contract is kept);
        # with the classic page gone both are the app's page.
        h = FakeHandler("/api/realm")
        with (
            mock.patch.object(map_server, "_fetch_realm", return_value={}),
            mock.patch.object(map_server.realm, "build_realm", return_value={}),
        ):
            h._realm({})
        payload = json.loads(h.body())
        self.assertEqual(
            payload["page"], basepath.page_version((HERE / "index.html").read_bytes())
        )
        self.assertEqual(
            payload["app_page"],
            basepath.page_version((HERE / "index.html").read_bytes()),
        )

    def test_the_post_routes_are_unchanged(self):
        self.assertEqual(
            sorted(map_server.Handler.POST_ROUTES),
            [
                "/api/chat",
                "/api/clips/claim",
                "/api/clips/file",
                "/api/clips/result",
                "/api/decree",
                "/api/director",
                "/api/frame",
                "/api/spectate",
                "/api/streamclient",
                "/api/watch",
            ],
        )


class TheV2Namespace(unittest.TestCase):
    def test_operator_actions_are_off_unless_the_server_says_so(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(v2operator.ENV_VAR, None)
            h = get("/api/v2/operator")
        self.assertEqual(h.status(), 200)
        self.assertFalse(json.loads(h.body())["enabled"])
        with mock.patch.dict(os.environ, {v2operator.ENV_VAR: "on"}):
            self.assertTrue(json.loads(get("/api/v2/operator").body())["enabled"])
        for word in ("", "0", "off", "no", "maybe"):
            self.assertFalse(v2operator.enabled({v2operator.ENV_VAR: word}), word)

    def test_an_unknown_v2_path_is_a_json_404(self):
        h = get("/api/v2/nothing-here")
        self.assertEqual(h.status(), 404)
        self.assertIn("/api/v2/operator", json.loads(h.body())["endpoints"])

    def test_every_v2_route_lives_under_the_prefix(self):
        self.assertTrue(apiv2.ROUTES)
        for path in apiv2.ROUTES:
            self.assertTrue(path.startswith(apiv2.PREFIX), path)

    def test_a_failing_handler_is_a_503_not_a_crash(self):
        def boom(_q, _ctx):
            raise RuntimeError("world gone")

        with mock.patch.dict(apiv2.ROUTES, {"/api/v2/boom": boom}):
            h = get("/api/v2/boom")
        self.assertEqual(h.status(), 503)


# The families and guilds /api/realm reports for a realm like the live one.
REALM = {
    "families": [
        {"key": "Grug", "names": ["Grug", "Bork"]},
        {"key": "Zug", "names": ["Zug", "Oz"]},
    ],
    "guilds": [
        {"name": "Cave", "family": "Grug"},
        {"name": "Bonkers", "family": "Zug"},
    ],
}


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheRouter(unittest.TestCase):
    def test_every_old_address_has_a_new_home(self):
        cases = {
            "#armory": "#/members/gear",
            "#bags": "#/economy",
            "#upgrades": "#/members/gear/upgrades",
            "#lineup": "#/members/gear/table",
            "#trades": "#/economy/trades",
            "#family": "#/now/family/grug",
            "#family/Zug": "#/now/family/zug",
            "#watch": "#/now",
            "#dungeons": "#/guilds/cave/runs",
            "#dungeons/33": "#/guilds/cave/runs",
            "#guild": "#/guilds/cave/runs",
            "#guildchat": "#/guilds/cave/chronicle",
            "#chronicle": "#/guilds/cave/chronicle",
            "#achievements": "#/guilds/cave/chronicle",
            "#council": "#/guilds/cave/chronicle",
            "#raid": "#/raid/mc",
            "#eye": "#/now/server",
            "#map": "#/now/map",
            "#map/kalimdor": "#/now/map?c=kal",
            "#decree": "#/operator",
            "#aprof-Grog": "#/m/Grog/gear",
            "#aprof-Some%20One": "#/m/Some%20One/gear",
            "#nonsense": "#/now",
        }
        got = node_module(
            "router.js",
            "console.log(JSON.stringify(%s.map((h) => M.legacy(h))));"
            % json.dumps(list(cases)),
            realm=REALM,
        )
        self.assertEqual(dict(zip(cases, got)), cases)

    def test_a_legacy_hash_never_reaches_object_prototype(self):
        # LEGACY is a plain object: "#constructor" once called Object() and
        # handed the router an object instead of a hash (CodeQL alert 27).
        names = [
            "#constructor",
            "#toString",
            "#__proto__",
            "#hasOwnProperty",
            "#valueOf",
        ]
        got = node_module(
            "router.js",
            "console.log(JSON.stringify(%s.map((h) => M.legacy(h))));"
            % json.dumps(names),
        )
        self.assertEqual(got, ["#/now"] * len(names))

    def test_new_routes_are_not_redirected(self):
        got = node_module(
            "router.js",
            'console.log(JSON.stringify(["#/now", "#/m/Grug", "", "#"].map(M.legacy)));',
        )
        self.assertEqual(got, ["", "", "", ""])

    def test_routes_resolve_to_views_and_bad_ones_redirect(self):
        script = """
const r = (h) => M.resolve(M.parse(h));
console.log(JSON.stringify([
  r("#/now"), r("#/now/family/zug"), r("#/now/family/x"), r("#/now/map?c=ek"), r("#/guilds/bonkers/runs"),
  r("#/guilds/elsewhere"), r("#/runs/391"), r("#/members?stuck=1"), r("#/members/gear/table"),
  r("#/m/Grug/bags"), r("#/m/Grug/nope"), r("#/raid/mc"), r("#/raid/mc/bonkers"), r("#/economy/trades"),
  r("#/operator"), r("#/nothing"), r("")
]));"""
        got = node_module("router.js", script, realm=REALM)
        self.assertEqual(got[0], {"view": "now", "section": "now", "params": {}})
        self.assertEqual(got[1]["params"], {"family": "zug"})
        self.assertEqual(got[2], {"redirect": "#/now/family/grug"})
        self.assertEqual(got[3]["params"], {"continent": "ek"})
        self.assertEqual(got[4]["params"], {"guild": "bonkers", "tab": "runs"})
        self.assertEqual(got[5], {"redirect": "#/guilds/cave"})
        self.assertEqual(got[6]["params"], {"id": "391"})
        self.assertEqual(got[7]["view"], "members")
        self.assertEqual(got[8]["params"], {"tab": "table"})
        self.assertEqual(got[9]["params"], {"name": "Grug", "tab": "bags"})
        self.assertEqual(got[10]["params"]["tab"], "overview")
        self.assertEqual(got[11], {"redirect": "#/raid/mc/cave"})
        self.assertEqual(got[12]["params"], {"guild": "bonkers"})
        self.assertEqual(got[13]["params"], {"tab": "trades"})
        self.assertEqual(got[14]["view"], "operator")
        self.assertEqual(got[15]["view"], "notfound")
        self.assertEqual(got[16], {"redirect": "#/now"})

    def test_the_families_and_guilds_are_the_realms_own(self):
        """Another realm's names route the same way: nothing is written in."""
        realm = {
            "families": [{"key": "Ard", "names": ["Ard"]}],
            "guilds": [{"name": "Ironpact", "family": "Ard"}],
        }
        script = """
const r = (h) => M.resolve(M.parse(h));
console.log(JSON.stringify([
  r("#/guilds/ironpact"), r("#/guilds/cave"), r("#/now/family/grug"), r("#/raid/mc/ironpact"),
  r("#/raid/mc"), M.legacy("#family"), M.legacy("#guild")
]));"""
        got = node_module("router.js", script, realm=realm)
        self.assertEqual(got[0]["params"], {"guild": "ironpact", "tab": "progress"})
        self.assertEqual(got[1], {"redirect": "#/guilds/ironpact"})
        self.assertEqual(got[2], {"redirect": "#/now/family/ard"})
        self.assertEqual(got[3]["params"], {"guild": "ironpact"})
        self.assertEqual(got[4], {"redirect": "#/raid/mc/ironpact"})
        self.assertEqual(got[5:], ["#/now/family/ard", "#/guilds/ironpact/runs"])

    def test_before_the_realm_answers_a_route_keeps_its_slug(self):
        script = """
const r = (h) => M.resolve(M.parse(h));
console.log(JSON.stringify([r("#/guilds/cave/runs"), r("#/guilds"), r("#/now/family/zug"), r("#/raid/mc")]));"""
        got = node_module("router.js", script)
        self.assertEqual(got[0]["params"], {"guild": "cave", "tab": "runs"})
        self.assertEqual(got[1], {"redirect": "#/now"})
        self.assertEqual(got[2]["params"], {"family": "zug"})
        self.assertEqual(got[3], {"redirect": "#/now"})

    def test_the_nav_lists_the_realms_families_and_guilds(self):
        realm = {
            "families": [{"key": "Ard", "names": ["Ard"]}],
            "guilds": [{"name": "Ironpact", "family": "Ard"}],
        }
        got = node_module(
            "shell.js",
            "console.log(JSON.stringify([M.SUBS.now, M.SUBS.guilds, M.SUBS.raid]));",
            realm=realm,
        )
        self.assertIn(["Ard family", "#/now/family/ard"], got[0])
        self.assertEqual(got[1], [["Ironpact", "#/guilds/ironpact"]])
        self.assertEqual(got[2], [["Ironpact", "#/raid/mc/ironpact"]])

    def test_a_realm_answer_without_the_names_keeps_what_was_learned(self):
        got = node_module(
            "families.js",
            """
const before = M.learn({realm: "older server"});
const after = M.learn({families: null, guilds: null});
console.log(JSON.stringify([before, after, M.guildSlugs(), M.familyKeys(), M.guildFamily("bonkers")]));""",
            realm=REALM,
        )
        self.assertEqual(
            got, [False, False, ["cave", "bonkers"], ["Grug", "Zug"], "Zug"]
        )

    def test_queries_round_trip(self):
        got = node_module(
            "router.js",
            """
const p = M.parse("#/members?stuck=1&lvl=10-20&q=Gr%C3%BCg");
console.log(JSON.stringify([p, M.build(p.parts, p.query), M.build(["m", "Some One"], {})]));""",
        )
        self.assertEqual(got[0]["query"], {"stuck": "1", "lvl": "10-20", "q": "Grüg"})
        self.assertEqual(got[1], "#/members?stuck=1&lvl=10-20&q=Gr%C3%BCg")
        self.assertEqual(got[2], "#/m/Some%20One")

    def test_a_mangled_escape_in_a_link_is_kept_not_thrown(self):
        # decodeURIComponent throws on an escape that is not UTF-8; a throw
        # from parse() lands in route() with nothing drawn, so the query
        # keeps the raw text the way the path parts already did.
        got = node_module(
            "router.js",
            """
const p = M.parse("#/members/Gr%E0g?q=%E0&k%E0=1&ok=Gr%C3%BCg");
console.log(JSON.stringify(p));""",
        )
        self.assertEqual(got["parts"], ["members", "Gr%E0g"])
        self.assertEqual(got["query"], {"q": "%E0", "k%E0": "1", "ok": "Grüg"})

    def test_a_swipe_walks_the_tab_row(self):
        got = node_module(
            "router.js",
            """
console.log(JSON.stringify([M.swipeSiblings(["a", "b", "c"], "b"), M.swipeSiblings(["a", "b"], "a"), M.swipeSiblings(["a"], "z")]));""",
        )
        self.assertEqual(
            got,
            [
                {"prev": "a", "next": "c"},
                {"prev": "", "next": "b"},
                {"prev": "", "next": ""},
            ],
        )

    def test_every_view_the_router_names_exists(self):
        views = {p.stem for p in (APP / "views").glob("*.js")}
        router = (APP / "router.js").read_text(encoding="utf-8")
        named = set(re.findall(r'view: "([a-z]+)"', router))
        self.assertTrue(named)
        self.assertLessEqual(named, views)


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheMarkup(unittest.TestCase):
    def test_text_from_the_realm_never_becomes_markup(self):
        got = node_module(
            "ui.js",
            r"""
const evil = '<img src=x onerror=alert(1)>"&\'';
console.log(JSON.stringify([
  String(M.html`<b>${evil}</b>`),
  String(M.html`<a title="${evil}">x</a>`),
  String(M.html`<i>${[evil, M.html`<u>${evil}</u>`]}</i>`),
  String(M.member({name: evil, cls: "Warrior"})),
  String(M.item({entry: 5, name: evil, quality: 9})),
]));""",
        )
        for out in got:
            self.assertNotIn("<img", out)
            self.assertNotIn("\"&'", out)

    def test_a_missing_number_says_not_measured(self):
        got = node_module(
            "ui.js",
            """
console.log(JSON.stringify([String(M.value(null)), String(M.value(undefined)), String(M.value(0)), M.ago(null), M.ago(42), M.ago(3700), M.gold(123456), M.gold(null)]));""",
        )
        self.assertIn("not measured", got[0])
        self.assertIn("not measured", got[1])
        self.assertEqual(got[2], "0")
        self.assertEqual(got[3], "not measured")
        self.assertEqual(got[4:7], ["42s ago", "1h ago", "12g 34s"])
        self.assertIsNone(got[7])

    def test_a_sparkline_needs_two_points(self):
        got = node_module(
            "ui.js",
            """
console.log(JSON.stringify([String(M.sparkline([5])), String(M.sparkline([1, null, 3]))]));""",
        )
        self.assertIn("not measured", got[0])
        self.assertIn("<polyline", got[1])

    def test_the_status_vocabulary(self):
        got = node_module(
            "ui.js", "console.log(JSON.stringify(Object.keys(M.STATUS)));"
        )
        self.assertEqual(
            got,
            [
                "stuck",
                "stalled",
                "ghost",
                "live",
                "online",
                "offline",
                "upgrade",
                "best",
                "near",
                "inside",
                "cleared",
                "wiped",
                "new",
            ],
        )


class TheImage(unittest.TestCase):
    def test_the_image_carries_the_app_and_v2_and_not_the_old_page(self):
        docker = (HERE / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY app /app/app", docker)
        self.assertIn("COPY apiv2 /app/apiv2", docker)
        self.assertNotIn("classic.html", docker)


def _css_block(css, selector):
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return m.group(1) if m else ""


def _min_px(body, prop="min-height"):
    m = re.search(re.escape(prop) + r":\s*(\d+)px", body)
    return int(m.group(1)) if m else 0


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class PhoneShellAndSearch(unittest.TestCase):
    CSS = (APP / "app.css").read_text(encoding="utf-8")
    NOW_CSS = (APP / "views" / "now.css").read_text(encoding="utf-8")
    SPECTATE_CSS = (APP / "views" / "spectate.css").read_text(encoding="utf-8")
    SHELL = (APP / "shell.js").read_text(encoding="utf-8")

    def test_phone_tab_bar_is_one_row_for_any_number_of_sections(self):
        # A fixed column count wrapped the seventh section (Gaming) onto a
        # second row, under the iOS toolbar (#3475).
        nav = re.findall(r'\{ key: "([a-z]+)", label:', self.SHELL)
        self.assertGreater(len(nav), 6)
        rules = re.findall(r"\.tabbar\s*\{([^}]*)\}", self.CSS)
        self.assertTrue(any("grid-auto-flow: column" in r for r in rules), rules)
        for rule in rules:
            self.assertNotRegex(rule, r"grid-template-columns:\s*repeat\(\d")

    def test_phone_now_drops_topbar_and_puts_controls_in_stage_strip(self):
        self.assertIn(
            ".stage:not([hidden])[data-compact] + .topbar { display: none; }", self.CSS
        )
        self.assertIn(
            ".stage:not([hidden]):not([data-compact]) + .topbar { position: static;",
            self.CSS,
        )
        self.assertIn(
            ".stage:not([hidden])[data-compact] + .topbar { display: none; }",
            self.NOW_CSS,
        )
        self.assertIn(
            ".stage:not([hidden]):not([data-compact]) + .topbar { position: static;",
            self.NOW_CSS,
        )
        strip_start = self.SHELL.index('<div class="stage-strip"')
        strip_end = self.SHELL.index("</div>", strip_start)
        strip = self.SHELL[strip_start:strip_end]
        self.assertIn('data-action="search"', strip)
        self.assertIn('data-action="theme"', strip)
        self.assertIn('href="#/operator"', strip)
        self.assertIn('data-slot="op-icon"', strip)

    def test_topbar_carries_age_search_operator_lock_and_theme_only(self):
        bar_start = self.SHELL.index('<header class="topbar">')
        bar_end = self.SHELL.index("</header>", bar_start)
        bar = self.SHELL[bar_start:bar_end]
        self.assertNotIn("brand-name", bar)
        self.assertIn('data-slot="age-short"', bar)
        self.assertIn('data-action="search"', bar)
        self.assertIn('href="#/operator"', bar)
        self.assertIn('data-slot="op-icon"', bar)
        self.assertIn('data-action="theme"', bar)

    def test_operator_lock_state_is_reflected_without_sidebar(self):
        script = r"""
const makeEl = () => {
  const attrs = {};
  return {
    innerHTML: "", textContent: "", hidden: false,
    classList: { contains: () => true },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] || null; },
    attrs,
  };
};
const slots = {
  sidenav: makeEl(), tabbar: makeEl(), op: makeEl(),
  age: makeEl(), "age-short": makeEl(), "age-state": makeEl(),
  "realm-state": makeEl(),
};
const opIcons = [makeEl(), makeEl()];
const root = {
  querySelector(sel) {
    const m = /data-slot="([^"]+)"/.exec(sel);
    return m ? slots[m[1]] || null : null;
  },
  querySelectorAll(sel) {
    if (sel === '[data-slot="op-icon"]') return opIcons;
    return [];
  },
};
M.setOperator(false);
M.update(root, { section: "now", hash: "#/now", health: { state: "fresh", at: Date.now() }, theme: "dark" });
const offState = opIcons.map((e) => ({ html: e.innerHTML, label: e.attrs["aria-label"], state: e.attrs["data-state"] }));
M.setOperator(true);
M.update(root, { section: "now", hash: "#/now", health: { state: "fresh", at: Date.now() }, theme: "dark" });
const onState = opIcons.map((e) => ({ html: e.innerHTML, label: e.attrs["aria-label"], state: e.attrs["data-state"] }));
console.log(JSON.stringify({ offState, onState }));
"""
        got = node_module("shell.js", script)
        for item in got["offState"]:
            self.assertEqual(item["state"], "off")
            self.assertIn('ph-lock-simple"', item["html"])
            self.assertIn("off", item["label"])
        for item in got["onState"]:
            self.assertEqual(item["state"], "on")
            self.assertIn("ph-lock-simple-open", item["html"])
            self.assertIn("on", item["label"])

    def test_tabbar_uses_plain_dot_and_sidebar_keeps_number(self):
        script = r"""
const slots = {
  sidenav: { innerHTML: "" }, tabbar: { innerHTML: "" },
  op: { innerHTML: "" }, age: { innerHTML: "" },
  "age-short": { innerHTML: "" }, "age-state": { textContent: "" },
  "realm-state": { hidden: true, setAttribute() {}, textContent: "" },
};
const root = {
  querySelector(sel) {
    const m = /data-slot="([^"]+)"/.exec(sel);
    return m ? slots[m[1]] || null : null;
  },
  querySelectorAll() { return []; },
};
M.setBadge("members", { n: 7, tone: "warn", label: "7 stuck", href: "#/members?stuck=1" });
M.update(root, { section: "now", hash: "#/now", health: { state: "fresh", at: Date.now() }, theme: "dark" });
console.log(JSON.stringify({ sidenav: slots.sidenav.innerHTML, tabbar: slots.tabbar.innerHTML }));
"""
        got = node_module("shell.js", script)
        self.assertIn(">7</span>", got["sidenav"])
        self.assertIn('class="dot dot-warn"', got["tabbar"])
        self.assertIn('aria-label="7 stuck"></span>', got["tabbar"])
        self.assertNotIn(">7</span>", got["tabbar"])

    def test_shell_controls_meet_44px_minimum(self):
        for sel in (
            ".navlink",
            ".search-btn",
            ".subnav",
            ".op-link",
            ".stage-retry",
            ".search-hit",
            ".more-close",
        ):
            body = _css_block(self.CSS, sel)
            self.assertGreaterEqual(_min_px(body), 44, "%s: %s" % (sel, body))
        more_link = _css_block(self.CSS, ".more-link")
        self.assertGreaterEqual(_min_px(more_link), 48, ".more-link: %s" % more_link)
        self.assertGreaterEqual(
            _min_px(more_link, "min-width"), 44, ".more-link: %s" % more_link
        )
        sp_body = _css_block(self.SPECTATE_CSS, ".sp-mini")
        self.assertGreaterEqual(_min_px(sp_body), 44, ".sp-mini: %s" % sp_body)

    def test_phone_tabbar_renders_four_primary_tabs_plus_more_while_sidebar_keeps_all_seven(
        self,
    ):
        script = r"""
const slots = {
  sidenav: { innerHTML: "" }, tabbar: { innerHTML: "" },
  op: { innerHTML: "" }, age: { innerHTML: "" },
  "age-short": { innerHTML: "" }, "age-state": { textContent: "" },
  "realm-state": { hidden: true, setAttribute() {}, textContent: "" },
};
const root = {
  querySelector(sel) {
    const m = /data-slot="([^"]+)"/.exec(sel);
    return m ? slots[m[1]] || null : null;
  },
  querySelectorAll() { return []; },
};
M.update(root, { section: "now", hash: "#/now", health: { state: "fresh", at: Date.now() }, theme: "dark" });
const onNow = { sidenav: slots.sidenav.innerHTML, tabbar: slots.tabbar.innerHTML };
M.update(root, { section: "quests", hash: "#/quests", health: { state: "fresh", at: Date.now() }, theme: "dark" });
const onQuests = {
  tabbar: slots.tabbar.innerHTML,
  sheet: M.moreSheetItems("quests").map(String).join(""),
};
console.log(JSON.stringify({ onNow, onQuests }));
"""
        got = node_module("shell.js", script)
        # Desktop sidebar keeps all 7 top-level sections.
        self.assertEqual(got["onNow"]["sidenav"].count('class="navlink"'), 7)
        for label in (
            "Now",
            "Guilds",
            "Members",
            "Quests",
            "Raid",
            "Economy",
            "Gaming",
        ):
            self.assertIn(label, got["onNow"]["sidenav"])
        # Mobile tabbar has 4 primary links + 1 More button (5 items total).
        tabbar = got["onNow"]["tabbar"]
        self.assertEqual(tabbar.count('class="tab"'), 4)
        self.assertEqual(tabbar.count('class="tab tab-more"'), 1)
        for label in ("Now", "Guilds", "Members", "Raid", "More"):
            self.assertIn(label, tabbar)
        for overflow in ("Quests", "Economy", "Gaming"):
            self.assertNotIn(overflow, tabbar)
        self.assertIn('aria-expanded="false"', tabbar)
        self.assertNotIn('data-active="true"', tabbar)
        # Active overflow section highlights More and marks the sheet link current.
        self.assertIn('data-active="true"', got["onQuests"]["tabbar"])
        self.assertIn('href="#/quests" aria-current="page"', got["onQuests"]["sheet"])
        for overflow in ("Quests", "Economy", "Gaming"):
            self.assertIn(overflow, got["onQuests"]["sheet"])

    def test_more_button_and_sheet_propagate_overflow_section_badges(self):
        script = r"""
const slots = {
  sidenav: { innerHTML: "" }, tabbar: { innerHTML: "" },
  op: { innerHTML: "" }, age: { innerHTML: "" },
  "age-short": { innerHTML: "" }, "age-state": { textContent: "" },
  "realm-state": { hidden: true, setAttribute() {}, textContent: "" },
};
const root = {
  querySelector(sel) {
    const m = /data-slot="([^"]+)"/.exec(sel);
    return m ? slots[m[1]] || null : null;
  },
  querySelectorAll() { return []; },
};
M.setBadge("quests", { n: 2, tone: "accent", label: "2 quest updates" });
M.update(root, { section: "now", hash: "#/now", health: { state: "fresh", at: Date.now() }, theme: "dark" });
const accentOnly = {
  tabbar: slots.tabbar.innerHTML,
  sheet: M.moreSheetItems("now").map(String).join(""),
};
M.setBadge("economy", { n: 1, tone: "warn", label: "1 bag alert" });
M.update(root, { section: "now", hash: "#/now", health: { state: "fresh", at: Date.now() }, theme: "dark" });
const withWarn = {
  tabbar: slots.tabbar.innerHTML,
  sheet: M.moreSheetItems("now").map(String).join(""),
};
console.log(JSON.stringify({ accentOnly, withWarn }));
"""
        got = node_module("shell.js", script)
        self.assertIn(
            'class="dot dot-accent" aria-label="2 quest updates"',
            got["accentOnly"]["tabbar"],
        )
        self.assertIn(
            'class="dot dot-accent" aria-label="2 quest updates"',
            got["accentOnly"]["sheet"],
        )
        self.assertIn('class="dot dot-warn"', got["withWarn"]["tabbar"])
        self.assertIn("2 quest updates", got["withWarn"]["tabbar"])
        self.assertIn("1 bag alert", got["withWarn"]["tabbar"])
        self.assertIn(
            'class="dot dot-warn" aria-label="1 bag alert"', got["withWarn"]["sheet"]
        )

    def test_more_sheet_modal_open_close_and_focus_restoration(self):
        script = r"""
class FakeEl {
  constructor(tag) {
    this.tag = tag;
    this.attrs = {};
    this.hidden = false;
    this.children = [];
    this.listeners = {};
    this.markup = "";
    this.focused = 0;
    this.isConnected = true;
    this.parts = {};
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  appendChild(c) { this.children.push(c); return c; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  focus() { this.focused++; globalThis.document.activeElement = this; }
  contains(n) { return n === this || this.children.includes(n) || Object.values(this.parts).includes(n); }
  closest(sel) {
    if (sel === "[data-close]" && this.attrs["data-close"] !== undefined) return this;
    if (sel === ".more-link" && this.attrs.class === "more-link") return this;
    return null;
  }
  set innerHTML(v) {
    this.markup = String(v);
    if (this.markup.includes("more-sheet")) {
      this.parts[".more-sheet"] = new FakeEl("div");
      this.parts[".more-list"] = new FakeEl("nav");
      const closeBtn = new FakeEl("button");
      closeBtn.setAttribute("data-close", "");
      this.parts["[data-close]"] = closeBtn;
      const link = new FakeEl("a");
      link.setAttribute("class", "more-link");
      this.parts[".more-link"] = link;
    }
  }
  get innerHTML() { return this.markup; }
  querySelector(sel) {
    if (sel === '.more-link[aria-current="page"]') {
      return this.parts[".more-list"] && this.parts[".more-list"].markup.includes('aria-current="page"')
        ? this.parts[".more-link"]
        : null;
    }
    return this.parts[sel] || null;
  }
  querySelectorAll() { return []; }
}
const docListeners = {};
const winListeners = {};
const appEl = new FakeEl("div");
const moreBtn = new FakeEl("button");
globalThis.document = {
  body: new FakeEl("body"),
  activeElement: moreBtn,
  createElement: (t) => new FakeEl(t),
  addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
  querySelectorAll: (sel) => (sel.includes("#app") ? [appEl] : []),
  getElementById: () => null,
  contains: () => true,
};
globalThis.window = {
  addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
};
const slots = {
  sidenav: new FakeEl("nav"), tabbar: new FakeEl("nav"),
  op: new FakeEl("a"), age: new FakeEl("div"),
  "age-short": new FakeEl("span"), "age-state": new FakeEl("span"),
  "realm-state": new FakeEl("div"),
};
const root = {
  querySelector(sel) {
    if (sel === '[data-action="more"]') return moreBtn;
    const m = /data-slot="([^"]+)"/.exec(sel);
    return m ? slots[m[1]] || null : null;
  },
  querySelectorAll() { return []; },
};
M.update(root, { section: "now", hash: "#/now", health: { state: "fresh", at: Date.now() }, theme: "dark" });

// 1. Open via toggleMore, verify expanded + inert + focus moved into sheet.
M.toggleMore(root);
const scrim = document.body.children[0];
const afterOpen = {
  open: M.isMoreOpen(),
  expanded: moreBtn.getAttribute("aria-expanded"),
  bgInert: appEl.getAttribute("inert") === "",
  linkFocused: scrim.parts[".more-link"].focused,
};

// 2. Second tap on More closes and restores focus to More button.
const beforeToggleClose = moreBtn.focused;
M.toggleMore(root);
const afterToggleClose = {
  open: M.isMoreOpen(),
  expanded: moreBtn.getAttribute("aria-expanded"),
  bgInert: appEl.getAttribute("inert") !== null,
  focusRestored: moreBtn.focused > beforeToggleClose,
};

// 3. Escape closes and restores focus.
M.openMore(root);
const beforeEsc = moreBtn.focused;
(docListeners.keydown || []).forEach((fn) => fn({ key: "Escape", defaultPrevented: false, preventDefault() {} }));
const afterEsc = {
  open: M.isMoreOpen(),
  focusRestored: moreBtn.focused > beforeEsc,
};

// 4. Scrim tap closes and restores focus.
M.openMore(root);
const beforeScrim = moreBtn.focused;
(scrim.listeners.click || []).forEach((fn) => fn({ target: scrim }));
const afterScrim = {
  open: M.isMoreOpen(),
  focusRestored: moreBtn.focused > beforeScrim,
};

// 5. Close button closes and restores focus.
M.openMore(root);
const beforeCloseBtn = moreBtn.focused;
(scrim.listeners.click || []).forEach((fn) => fn({ target: scrim.parts["[data-close]"] }));
const afterCloseBtn = {
  open: M.isMoreOpen(),
  focusRestored: moreBtn.focused > beforeCloseBtn,
};

// 6. Link click closes quietly without stealing focus back to More button.
M.openMore(root);
const beforeNav = moreBtn.focused;
(scrim.listeners.click || []).forEach((fn) => fn({ target: scrim.parts[".more-link"] }));
const afterNav = {
  open: M.isMoreOpen(),
  focusStayedQuiet: moreBtn.focused === beforeNav,
};

// 7. hashchange closes quietly.
M.openMore(root);
const beforeHash = moreBtn.focused;
(winListeners.hashchange || []).forEach((fn) => fn());
const afterHash = {
  open: M.isMoreOpen(),
  focusStayedQuiet: moreBtn.focused === beforeHash,
};

console.log(JSON.stringify({
  afterOpen, afterToggleClose, afterEsc, afterScrim, afterCloseBtn, afterNav, afterHash,
}));
"""
        got = node_module("shell.js", script)
        self.assertEqual(
            got["afterOpen"],
            {"open": True, "expanded": "true", "bgInert": True, "linkFocused": 1},
        )
        self.assertEqual(
            got["afterToggleClose"],
            {
                "open": False,
                "expanded": "false",
                "bgInert": False,
                "focusRestored": True,
            },
        )
        self.assertEqual(got["afterEsc"], {"open": False, "focusRestored": True})
        self.assertEqual(got["afterScrim"], {"open": False, "focusRestored": True})
        self.assertEqual(got["afterCloseBtn"], {"open": False, "focusRestored": True})
        self.assertEqual(got["afterNav"], {"open": False, "focusStayedQuiet": True})
        self.assertEqual(got["afterHash"], {"open": False, "focusStayedQuiet": True})

    def test_search_rows_are_one_line_ellipsis_without_overflow(self):
        for sel in (".search-hit .name", ".search-hit .sub"):
            body = _css_block(self.CSS, sel)
            self.assertIn("white-space: nowrap", body, sel)
            self.assertIn("text-overflow: ellipsis", body, sel)
            self.assertIn("overflow: hidden", body, sel)
            self.assertIn("min-width: 0", body, sel)

    def test_search_empty_state_has_three_quick_rows_and_group_order(self):
        got = node_module(
            "search.js",
            """
const ordered = M.orderGroups([
  { label: "Pages", rows: [1] },
  { label: "Quests", rows: [1] },
  { label: "Items", rows: [1] },
  { label: "Dungeons", rows: [1] },
  { label: "Runs", rows: [1] },
  { label: "Members", rows: [1] },
]).map((g) => g.label);
console.log(JSON.stringify({ quick: M.QUICK_ROWS, ordered }));
""",
        )
        self.assertEqual(
            [r["name"] for r in got["quick"]],
            ["Live now", "Stuck members", "World map"],
        )
        self.assertEqual(
            [r["href"] for r in got["quick"]],
            ["#/now", "#/members?stuck=1", "#/now/map"],
        )
        self.assertEqual(
            got["ordered"],
            ["Members", "Runs", "Dungeons", "Pages", "Items", "Quests"],
        )

    def test_search_items_say_tap_to_view_and_quests_link_to_quest(self):
        script = r"""
globalThis.location = { hash: "#/now" };
globalThis.window = { setTimeout: () => 0 };
const payload = {
  members: [{ name: "Grug", level: 40, class: "Warrior", guild: "Cave", online: true }],
  runs: [{ id: 12, place: "The Deadmines", guild: "Cave", run_state: "cleared", when: "" }],
  dungeons: [{ map: 36, name: "The Deadmines", guild: "Cave" }],
  items: [{ entry: 2589, name: "Linen Cloth", quality: 1, item_level: 5 }],
  quests: [{ quest: 83, title: "Red Linen Goods", holders: ["Bork", "Og"] }],
};
console.log(JSON.stringify(M.groups(payload)));
"""
        got = node_module("searchv2.js", script)
        self.assertEqual(
            [g["label"] for g in got],
            ["Members", "Runs", "Dungeons", "Items", "Quests"],
        )
        by = {g["label"]: g["rows"][0] for g in got}
        self.assertIn("Tap to view", by["Items"]["sub"])
        self.assertEqual(by["Quests"]["href"], "#/quests/83")
        self.assertIn("Bork", by["Quests"]["sub"])


if __name__ == "__main__":
    unittest.main()
