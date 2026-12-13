"""Regression tests for pruned view polls, one-time static reads, dynamic badges,
and shared backend caching (#1858)."""

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"
NODE = shutil.which("node")
needs_node = unittest.skipIf(NODE is None, "node is not on PATH")

sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import map_server
    import readcache
    import test_app_shell as shell
    from apiv2 import chronicle
    from apiv2._context import Context


def _run_node(script: str):
    """Run an ES module script against a copy of app/ and return parsed JSON."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        shutil.copytree(APP, root / "app")
        (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        (root / "run.js").write_text(script, encoding="utf-8")
        out = subprocess.run(
            [NODE, str(root / "run.js")],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout.strip().splitlines()[-1])


NODE_DOM_PRELUDE = r"""
const noop = () => {};
globalThis.window = globalThis;
globalThis.addEventListener = noop;
globalThis.matchMedia = () => ({ matches: false, addEventListener: noop });
globalThis.localStorage = { getItem: () => null, setItem: noop, removeItem: noop, length: 0, key: () => null };
globalThis.document = {
  hidden: false,
  addEventListener: noop, removeEventListener: noop,
  querySelector: () => null, querySelectorAll: () => [], getElementById: () => null,
  createElement: () => ({ style: {}, setAttribute: noop, appendChild: noop }),
  documentElement: { setAttribute: noop, getAttribute: () => null },
  head: { appendChild: noop }, body: { appendChild: noop },
};
"""


@needs_node
class NowAndMapViewReads(unittest.TestCase):
    def test_now_reads_omits_series_stuck_shapes_and_operator(self):
        got = _run_node(
            NODE_DOM_PRELUDE
            + r"""
const { learn } = await import("./app/families.js");
learn({
  families: [{ key: "Grug" }],
  guilds: [{ name: "Cave", slug: "cave" }, { name: "Bonkers", slug: "bonkers" }],
});
const now = (await import("./app/views/now.js")).default;
const reads = now.reads();
const once = Array.isArray(now.once) ? now.once : [];
const guildOnly = {
  "/api/v2/guild?guild=cave": {
    data: {
      count: 1,
      now: 1790000000,
      members: [{ name: "MemberA" }],
      dungeons: [{ place: "Deadmines", floor: 17, ceiling: 26, runs: 2, cleared: 1 }],
    },
    at: 1,
    error: null,
    loading: false,
  },
};
const ctx = {
  get: (p) => guildOnly[p] || { data: undefined, at: 0, error: null, loading: true },
  isPhone: false,
  previousVisit: 0,
  params: {},
  query: {},
};
const markup = String(now.render(ctx).s);
console.log(JSON.stringify({ reads, once, markup }));
process.exit(0);
"""
        )
        reads = got["reads"]
        self.assertIn("/api/v2/roster", reads)
        self.assertIn("/api/v2/guild?guild=cave", reads)
        self.assertNotIn("/api/v2/stuck", reads)
        self.assertNotIn("/shapes.json", reads)
        self.assertNotIn("/api/v2/operator", reads)
        self.assertFalse(any(p.startswith("/api/v2/series") for p in reads))
        self.assertEqual(sorted(got["once"]), ["/api/v2/operator", "/shapes.json"])
        cave_card = got["markup"].split("<h3>Cave</h3>")[1].split("</article>")[0]
        self.assertIn("1</span><span> of 1 dungeons cleared</span>", cave_card)
        self.assertNotIn("Guild metrics are not measured yet.", cave_card)

    def test_map_reads_omits_guildgear_when_roster_healthy_and_falls_back_on_error(
        self,
    ):
        got = _run_node(
            NODE_DOM_PRELUDE
            + r"""
const mapView = (await import("./app/views/map.js")).default;
const healthy = mapView.reads({ get: () => ({ data: { members: [] }, error: null }) });
const loading = mapView.reads({ get: () => ({ data: undefined, error: null }) });
const failed = mapView.reads({ get: (p) => (p === "/api/v2/roster" ? { data: undefined, error: new Error("HTTP 503") } : { data: undefined, error: null }) });
const once = Array.isArray(mapView.once) ? mapView.once : [];
console.log(JSON.stringify({ healthy, loading, failed, once }));
"""
        )
        for label in ("healthy", "loading"):
            self.assertNotIn("/api/guildgear", got[label])
            self.assertNotIn("/shapes.json", got[label])
            self.assertIn("/api/v2/roster", got[label])
        self.assertIn("/api/guildgear", got["failed"])
        self.assertNotIn("/shapes.json", got["failed"])
        self.assertEqual(got["once"], ["/shapes.json"])


@needs_node
class OneTimeStaticReadsAndHealth(unittest.TestCase):
    def test_static_reads_load_once_reuse_boot_cache_skip_timers_and_stay_fresh(self):
        got = _run_node(
            r"""
const fetches = [];
const scheduled = [];
let nowMs = 1_700_000_000_000;
Date.now = () => nowMs;
globalThis.document = {
  hidden: false,
  querySelector: () => null,
  addEventListener: () => {},
};
globalThis.window = {
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {}, length: 0, key: () => null },
  setTimeout: (fn, ms) => { scheduled.push({ fn, ms }); return scheduled.length; },
  clearTimeout: () => {},
};
globalThis.fetch = (url, opts) => {
  fetches.push({ url, cache: opts && opts.cache });
  return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ enabled: true }) });
};
const api = await import("./app/api.js");

// Boot loads /api/v2/operator once.
await api.load("/api/v2/operator");
const afterBoot = fetches.length;

// First watch loads live reads + /shapes.json once, reusing boot /api/v2/operator.
await api.watch(["/api/eye"], 30000, null, ["/shapes.json", "/api/v2/operator"]);
const afterFirstWatch = fetches.length;

// Advance 10 minutes and fire the recurring timer: only /api/eye should re-fetch.
nowMs += 600_000;
const timer = scheduled[scheduled.length - 1];
timer.fn();
await new Promise((resolve) => setTimeout(resolve, 0));
const afterTick = fetches.slice();

// Re-watching on a route revisit must not re-fetch /shapes.json or /api/v2/operator.
await api.watch(["/api/eye"], 30000, null, ["/shapes.json", "/api/v2/operator"]);
const afterSecondWatch = fetches.slice();

// health() must not let the 10-minute-old static read drag `at` backward.
const healthWithStatic = api.health(["/api/eye", "/shapes.json", "/api/v2/operator"]);
const healthLiveOnly = api.health(["/api/eye"]);

console.log(JSON.stringify({
  afterBoot,
  afterFirstWatch,
  afterTick,
  afterSecondWatch,
  healthWithStatic,
  healthLiveOnly,
}));
"""
        )
        self.assertEqual(got["afterBoot"], 1)
        # Only /api/eye and /shapes.json were fetched; /api/v2/operator reused boot cache.
        self.assertEqual(got["afterFirstWatch"], 3)
        tick_urls = [f["url"] for f in got["afterTick"]]
        self.assertEqual(tick_urls.count("/api/v2/operator"), 1)
        self.assertEqual(tick_urls.count("/shapes.json"), 1)
        self.assertEqual(tick_urls.count("/api/eye"), 2)
        # Revisit does not refetch static paths.
        revisit_urls = [f["url"] for f in got["afterSecondWatch"]]
        self.assertEqual(revisit_urls.count("/api/v2/operator"), 1)
        self.assertEqual(revisit_urls.count("/shapes.json"), 1)
        # /shapes.json used browser cache ("default") so Cache-Control max-age works on reload.
        shapes_fetch = next(
            f for f in got["afterSecondWatch"] if f["url"] == "/shapes.json"
        )
        self.assertEqual(shapes_fetch["cache"], "default")
        # Succeeded static reads do not drag live health() age backward or mark it stale.
        self.assertEqual(got["healthWithStatic"]["state"], "fresh")
        self.assertEqual(got["healthWithStatic"]["at"], got["healthLiveOnly"]["at"])

    def test_failed_or_saved_static_read_does_not_pollute_live_health(self):
        got = _run_node(
            r"""
let nowMs = 1_700_000_000_000;
Date.now = () => nowMs;
const saveKey = "overseer.read:%2F:unversioned:/shapes.json";
const store = {
  [saveKey]: JSON.stringify({ text: JSON.stringify({ zones: [] }), at: nowMs - 3_600_000 }),
};
globalThis.document = {
  hidden: false,
  querySelector: () => null,
  addEventListener: () => {},
};
globalThis.window = {
  localStorage: {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => { store[k] = v; },
    removeItem: (k) => { delete store[k]; },
    get length() { return Object.keys(store).length; },
    key: (i) => Object.keys(store)[i] ?? null,
  },
  setTimeout: () => 1,
  clearTimeout: () => {},
};
globalThis.fetch = (url) => {
  if (url === "/shapes.json") {
    return Promise.resolve({ ok: false, status: 503, text: async () => "unavailable" });
  }
  return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ ok: true }) });
};
const api = await import("./app/api.js");
await api.watch(["/api/eye"], 30000, null, ["/shapes.json"]);
console.log(JSON.stringify({
  combined: api.health(["/api/eye", "/shapes.json"]),
  liveOnly: api.health(["/api/eye"]),
  staticOnly: api.health(["/shapes.json"]),
}));
"""
        )
        self.assertEqual(got["combined"]["state"], "fresh")
        self.assertEqual(got["combined"]["failures"], 0)
        self.assertEqual(got["combined"]["at"], got["liveOnly"]["at"])
        self.assertEqual(got["staticOnly"]["state"], "stale")
        self.assertGreaterEqual(got["staticOnly"]["failures"], 1)


@needs_node
class DynamicBadgeReads(unittest.TestCase):
    def test_guilds_badge_skips_reads_on_first_visit_and_fetches_on_return(self):
        got = _run_node(
            NODE_DOM_PRELUDE
            + r"""
const providers = (await import("./app/badges.js")).default;
const guilds = providers.find((b) => b.section === "guilds");
console.log(JSON.stringify({
  firstVisit: guilds.reads({ previousVisit: 0 }),
  missingVisit: guilds.reads({}),
  returningVisit: guilds.reads({ previousVisit: 1790000000000 }),
  firstCompute: guilds.compute(() => ({ data: { guilds: ["Cave"], items: [{ guild: "Cave", at: 1790000100 }] } }), { previousVisit: 0 }),
}));
"""
        )
        self.assertEqual(got["firstVisit"], [])
        self.assertEqual(got["missingVisit"], [])
        self.assertEqual(got["returningVisit"], ["/api/v2/chronicle", "/api/loot"])
        self.assertIsNone(got["firstCompute"])

    def test_members_badge_reuses_roster_when_active_view_polls_it_and_falls_back_to_stuck(
        self,
    ):
        got = _run_node(
            NODE_DOM_PRELUDE
            + r"""
const providers = (await import("./app/badges.js")).default;
const members = providers.find((b) => b.section === "members");
const withRosterCtx = { viewReads: ["/api/eye", "/api/v2/roster"] };
const withoutRosterCtx = { viewReads: ["/api/wealth"] };
const rosterPayload = {
  checked_at: 1000,
  members: [
    { name: "Grug", stuck: true, stuck_kind: "stall" },
    { name: "Og", stuck: false },
    { name: "Pogg", stuck: true, stuck_kind: "hold" },
  ],
};
const stuckPayload = { members: [{ name: "Grug" }] };
const get = (p) => {
  if (p === "/api/v2/roster") return { data: rosterPayload, at: 1, error: null };
  if (p === "/api/v2/stuck") return { data: stuckPayload, at: 1, error: null };
  return { data: undefined, at: 0, error: null };
};
console.log(JSON.stringify({
  readsWithRoster: members.reads(withRosterCtx),
  readsWithoutRoster: members.reads(withoutRosterCtx),
  badgeFromRoster: members.compute(get, withRosterCtx),
  badgeFromStuck: members.compute(get, withoutRosterCtx),
}));
"""
        )
        self.assertEqual(got["readsWithRoster"], [])
        self.assertEqual(got["readsWithoutRoster"], ["/api/v2/stuck"])
        self.assertEqual(
            got["badgeFromRoster"],
            {"n": 2, "tone": "warn", "label": "2 stuck", "href": "#/members?stuck=1"},
        )
        self.assertEqual(
            got["badgeFromStuck"],
            {"n": 1, "tone": "warn", "label": "1 stuck", "href": "#/members?stuck=1"},
        )


class ShapesCacheHeaders(unittest.TestCase):
    def test_shapes_file_sends_long_lived_cache_control_and_etag_304(self):
        first = shell.get("/shapes.json")
        self.assertEqual(first.status(), 200)
        self.assertEqual(first.header("Cache-Control"), "public, max-age=86400")
        etag = first.header("ETag")
        self.assertTrue(etag, "shapes.json must send an ETag for revalidation")

        again = shell.get("/shapes.json", {"If-None-Match": etag})
        self.assertEqual(again.status(), 304)
        self.assertEqual(again.header("Cache-Control"), "public, max-age=86400")
        self.assertEqual(again.header("ETag"), etag)
        self.assertEqual(again.body(), b"")


class ChronicleAndLootSharedCaching(unittest.TestCase):
    def _make_ctx(self, shared):
        server = types.SimpleNamespace(
            achievements=types.SimpleNamespace(MAP_NAMES={}),
            SLOW_READ_STALE_SECONDS=map_server.SLOW_READ_STALE_SECONDS,
        )
        fams = types.SimpleNamespace(
            guilds=lambda: [
                {"name": "Cave", "family": "Grug"},
                {"name": "Bonkers", "family": "Zug"},
            ],
            families=lambda: {},
        )
        return Context(
            read=mock.MagicMock(), server=server, families=fams, shared=shared
        )

    def test_chronicle_uses_shared_build_once_across_back_to_back_calls(self):
        now = [1000.0]
        cache = readcache.ReadCache(
            map_server.SHARED_READ_SECONDS,
            clock=lambda: now[0],
            open_reader=lambda: mock.MagicMock(),
        )
        ctx = self._make_ctx(cache)
        calls = []

        def fake_build(rd, guilds, maps, kin):
            calls.append(tuple(guilds))
            return {"guilds": sorted(guilds), "days": 7, "items": []}

        with mock.patch.object(chronicle, "build", side_effect=fake_build):
            c1, p1 = chronicle.chronicle({}, ctx)
            c2, p2 = chronicle.chronicle({}, ctx)
            # Inside SLOW_READ_STALE_SECONDS, stale-while-revalidate still serves cached entry.
            now[0] += map_server.SHARED_READ_SECONDS + 1.0
            c3, p3 = chronicle.chronicle({}, ctx)

        self.assertEqual((c1, c2, c3), (200, 200, 200))
        self.assertEqual(p1, p2)
        self.assertEqual(p1, p3)
        # Back-to-back calls inside TTL shared a single build.
        self.assertEqual(calls[0], ("Cave", "Bonkers"))
        self.assertLessEqual(len(calls), 2)

    def test_chronicle_does_not_cache_404_responses(self):
        cache = readcache.ReadCache(
            map_server.SHARED_READ_SECONDS,
            open_reader=lambda: mock.MagicMock(),
        )
        ctx = self._make_ctx(cache)
        calls = []

        def fake_build(rd, guilds, maps, kin):
            calls.append(tuple(guilds))
            return {"guilds": [], "days": 7, "items": []}

        with mock.patch.object(chronicle, "build", side_effect=fake_build):
            c1, p1 = chronicle.chronicle({"guild": ["cave"]}, ctx)
            c2, p2 = chronicle.chronicle({"guild": ["cave"]}, ctx)

        self.assertEqual(c1, 404)
        self.assertEqual(c2, 404)
        self.assertEqual(p1, {"error": "no such guild", "guild": "cave"})
        self.assertEqual(p2, p1)
        self.assertEqual(len(calls), 2)

    def test_api_loot_is_registered_in_shared_read_windows(self):
        self.assertIn("/api/loot", map_server.SHARED_READ_WINDOWS)
        self.assertEqual(
            map_server.SHARED_READ_WINDOWS["/api/loot"],
            (map_server.SHARED_READ_SECONDS, map_server.SLOW_READ_STALE_SECONDS),
        )


if __name__ == "__main__":
    unittest.main()
