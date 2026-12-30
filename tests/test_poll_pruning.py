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
    def test_now_reads_omits_roster_series_stuck_and_operator(self):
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
        self.assertIn("/api/v3/now", reads)
        self.assertIn("/api/wall", reads)
        self.assertIn("/api/map", reads)
        self.assertIn("/api/agenda?family=Grug", reads)
        self.assertNotIn("/api/v2/roster", reads)
        self.assertNotIn("/api/v2/stuck", reads)
        self.assertNotIn("/shapes.json", reads)
        self.assertNotIn("/api/v2/operator", reads)
        self.assertFalse(any(p.startswith("/api/v2/series") for p in reads))
        self.assertFalse(any(p.startswith("/api/v2/guild?") for p in reads))
        self.assertEqual(sorted(got["once"]), ["/shapes.json"])
        # Every read in the fixture is still loading, so the page words
        # its counts as not measured rather than as zeroes.
        self.assertIn("not measured", got["markup"])
        # With a populated v3 read the guild foot renders its measured
        # counts instead: the populated-render seam this test guarded
        # before the port, now on the v3 fixture.
        populated = _run_node(
            NODE_DOM_PRELUDE
            + r"""
const { learn } = await import("./app/families.js");
learn({
  families: [{ key: "Grug" }],
  guilds: [{ name: "Cave", slug: "cave" }],
});
const now = (await import("./app/views/now.js")).default;
const v3 = {
  generated_at: 1766000000, version: "v3", partial: false,
  sources: {
    shell: { state: "ok" }, eye: { state: "ok" }, roster: { state: "ok" },
    runs: { state: "ok" }, readiness: { Cave: { state: "ok" } },
  },
  unknowns: [],
  data: {
    shell: { families: [], guilds: [] },
    realm: {
      verdict: { tone: "ok", label: "The realm is answering" },
      worst_tier: "REALM", tiers: [], strip: [], honest: {},
    },
    attention: [], attention_total: 0,
    guilds: [{
      name: "Cave", size: 81, online: 81, at_60: 59, stuck: 0, ghosts: 0,
      levels: {}, families: [], active_runs: 0,
      readiness: {
        milestones: [
          { key: "C", label: "40 seats at level 60", unit: "seats", have: 28, want: 40, percent: 70, measured: true, unread: false, seats_short: 12 },
          { key: "F", label: "Fire resistance and supplies", unit: "members", have: 0, want: 40, percent: 0, measured: true, unread: false, seats_short: 40 },
        ],
        top_blocker: "no Attunement to the Core",
      },
    }],
    runs: [], families: [], recent_runs: [],
  },
};
const ctx = {
  get: (p) => p === "/api/v3/now"
    ? { data: v3, at: 1, error: null, loading: false }
    : { data: undefined, at: 0, error: null, loading: true },
  isPhone: false,
  previousVisit: 0,
  params: {},
  query: {},
};
console.log(JSON.stringify({ markup: String(now.render(ctx).s) }));
process.exit(0);
"""
        )
        self.assertIn("28 of 40 seats at level 60", populated["markup"])
        self.assertIn("no Attunement to the Core", populated["markup"])
        self.assertNotIn("Guild progress not measured", populated["markup"])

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
class FailedOnceAndStartupRetries(unittest.TestCase):
    def test_failed_once_retries_with_bounded_backoff_and_stops_after_success(self):
        got = _run_node(
            r"""
const timers = new Map();
let nextId = 1;
const docOn = {};
globalThis.document = {
  hidden: false,
  querySelector: () => null,
  addEventListener: (t, fn) => { docOn[t] = fn; },
};
globalThis.window = {
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {}, length: 0, key: () => null },
  setTimeout: (fn, ms) => { const id = nextId++; timers.set(id, { fn, ms }); return id; },
  clearTimeout: (id) => { timers.delete(id); },
};
let shapeAttempts = 0;
const fetches = [];
globalThis.fetch = (url, opts) => {
  fetches.push({ url, cache: opts && opts.cache });
  if (url === "/shapes.json") {
    shapeAttempts += 1;
    if (shapeAttempts <= 6) {
      return Promise.resolve({ ok: false, status: 503, text: async () => "unavailable" });
    }
    return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ kalimdor: {} }) });
  }
  return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ ok: true }) });
};
const settle = async () => { for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r)); };
const retryTimers = () => [...timers.entries()].filter(([, t]) => t.ms !== 60000);

const api = await import("./app/api.js");
await api.watch(["/api/eye"], 60000, null, ["/shapes.json"]);
await settle();

const delays = [];
for (let i = 0; i < 6; i++) {
  const active = retryTimers();
  delays.push(active.map(([, t]) => t.ms));
  const [id, t] = active[0];
  timers.delete(id);
  t.fn();
  await settle();
}
const afterSuccessTimers = retryTimers().map(([, t]) => t.ms);
const beforeRefresh = fetches.filter((f) => f.url === "/shapes.json").length;
await api.refreshNow();
await settle();
const afterRefresh = fetches.filter((f) => f.url === "/shapes.json").length;
const shapesData = api.peek("/shapes.json").data;
const shapesCaches = fetches.filter((f) => f.url === "/shapes.json").map((f) => f.cache);

console.log(JSON.stringify({
  delays,
  afterSuccessTimers,
  beforeRefresh,
  afterRefresh,
  shapesData,
  shapesCaches,
}));
"""
        )
        self.assertEqual(
            got["delays"], [[2000], [4000], [8000], [16000], [30000], [30000]]
        )
        self.assertEqual(got["afterSuccessTimers"], [])
        self.assertEqual(got["beforeRefresh"], 7)
        self.assertEqual(got["afterRefresh"], 7)
        self.assertEqual(got["shapesData"], {"kalimdor": {}})
        self.assertEqual(set(got["shapesCaches"]), {"default"})

    def test_refresh_now_and_visibilitychange_retry_pending_once_immediately_and_hide_cancels_timer(
        self,
    ):
        got = _run_node(
            r"""
const timers = new Map();
let nextId = 1;
const docOn = {};
globalThis.document = {
  hidden: false,
  querySelector: () => null,
  addEventListener: (t, fn) => { docOn[t] = fn; },
};
globalThis.window = {
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {}, length: 0, key: () => null },
  setTimeout: (fn, ms) => { const id = nextId++; timers.set(id, { fn, ms }); return id; },
  clearTimeout: (id) => { timers.delete(id); },
};
let shapeAttempts = 0;
let opAttempts = 0;
globalThis.fetch = (url) => {
  if (url === "/shapes.json") {
    shapeAttempts += 1;
    if (shapeAttempts < 3) {
      return Promise.resolve({ ok: false, status: 503, text: async () => "unavailable" });
    }
    return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ ok: 1 }) });
  }
  if (url === "/api/v2/operator") {
    opAttempts += 1;
    return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ enabled: true }) });
  }
  return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ ok: true }) });
};
const settle = async () => { for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r)); };
const activeMs = () => [...timers.values()].map((t) => t.ms).sort((a, b) => a - b);

const api = await import("./app/api.js");
await api.watch(["/api/eye"], 60000, null, ["/shapes.json", "/api/v2/operator"]);
await settle();
const afterFirstFail = { shapeAttempts, opAttempts, timers: activeMs() };

// refreshNow() retries pending /shapes.json immediately, skips already-loaded /api/v2/operator.
await api.refreshNow();
await settle();
const afterRefreshFail = { shapeAttempts, opAttempts, timers: activeMs() };

// Hiding the tab cancels both poll and retry timers.
document.hidden = true;
docOn.visibilitychange();
const whileHidden = activeMs();

// Returning to visible retries pending /shapes.json immediately and stops retry timers on success.
document.hidden = false;
docOn.visibilitychange();
await settle();
const afterVisible = {
  shapeAttempts,
  opAttempts,
  timers: activeMs(),
  shapesData: api.peek("/shapes.json").data,
};

console.log(JSON.stringify({ afterFirstFail, afterRefreshFail, whileHidden, afterVisible }));
"""
        )
        self.assertEqual(got["afterFirstFail"]["shapeAttempts"], 1)
        self.assertEqual(got["afterFirstFail"]["opAttempts"], 1)
        self.assertEqual(got["afterFirstFail"]["timers"], [2000, 60000])
        self.assertEqual(got["afterRefreshFail"]["shapeAttempts"], 2)
        self.assertEqual(got["afterRefreshFail"]["opAttempts"], 1)
        self.assertEqual(got["afterRefreshFail"]["timers"], [4000, 60000])
        self.assertEqual(got["whileHidden"], [])
        self.assertEqual(got["afterVisible"]["shapeAttempts"], 3)
        self.assertEqual(got["afterVisible"]["opAttempts"], 1)
        self.assertEqual(got["afterVisible"]["timers"], [60000])
        self.assertEqual(got["afterVisible"]["shapesData"], {"ok": 1})

    def test_stale_inflight_once_failure_does_not_schedule_after_route_change_or_hide(
        self,
    ):
        got = _run_node(
            r"""
const timers = new Map();
let nextId = 1;
const docOn = {};
globalThis.document = {
  hidden: false,
  querySelector: () => null,
  addEventListener: (t, fn) => { docOn[t] = fn; },
};
globalThis.window = {
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {}, length: 0, key: () => null },
  setTimeout: (fn, ms) => { const id = nextId++; timers.set(id, { fn, ms }); return id; },
  clearTimeout: (id) => { timers.delete(id); },
};
let failShapes;
let failOp;
globalThis.fetch = (url) => {
  if (url === "/shapes.json") {
    return new Promise((resolve) => {
      failShapes = () => resolve({ ok: false, status: 503, text: async () => "unavailable" });
    });
  }
  if (url === "/api/v2/operator") {
    return new Promise((resolve) => {
      failOp = () => resolve({ ok: false, status: 503, text: async () => "unavailable" });
    });
  }
  return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ ok: true }) });
};
const settle = async () => { for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r)); };
const activeMs = () => [...timers.values()].map((t) => t.ms).sort((a, b) => a - b);

const api = await import("./app/api.js");
// Route A starts /shapes.json; navigate to Route B before it fails.
const routeA = api.watch(["/api/map"], 60000, null, ["/shapes.json"]);
await api.watch(["/api/quests"], 45000);
failShapes();
await routeA;
await settle();
const afterRouteChange = activeMs();

// Route C starts /api/v2/operator; hide tab before it fails.
const routeC = api.watch(["/api/eye"], 30000, null, ["/api/v2/operator"]);
document.hidden = true;
docOn.visibilitychange();
failOp();
await routeC;
await settle();
const afterHideFail = activeMs();

console.log(JSON.stringify({ afterRouteChange, afterHideFail }));
"""
        )
        self.assertEqual(got["afterRouteChange"], [45000])
        self.assertEqual(got["afterHideFail"], [])

    def test_startup_boot_reads_recover_and_keep_realm_out_of_static_paths(self):
        got = _run_node(
            r"""
const timers = new Map();
let nextId = 1;
globalThis.document = {
  hidden: false,
  querySelector: () => null,
  addEventListener: () => {},
};
globalThis.window = {
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {}, length: 0, key: () => null },
  setTimeout: (fn, ms) => { const id = nextId++; timers.set(id, { fn, ms }); return id; },
  clearTimeout: (id) => { timers.delete(id); },
};
let nowMs = 1_700_000_000_000;
Date.now = () => nowMs;
let realmAttempts = 0;
let opAttempts = 0;
globalThis.fetch = (url) => {
  if (url === "/api/realm") {
    realmAttempts += 1;
    if (realmAttempts === 1) {
      return Promise.resolve({ ok: false, status: 503, text: async () => "unavailable" });
    }
    return Promise.resolve({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ realm: "Dev", families: [], guilds: [] }),
    });
  }
  if (url === "/api/v2/operator") {
    opAttempts += 1;
    if (opAttempts === 1) {
      return Promise.resolve({ ok: false, status: 503, text: async () => "unavailable" });
    }
    return Promise.resolve({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ enabled: true }),
    });
  }
  return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ ok: true }) });
};
const settle = async () => { for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r)); };

const api = await import("./app/api.js");
const seen = [];
api.onChange((path) => {
  const d = api.peek(path).data;
  if (d !== undefined) seen.push({ path, data: d });
});

await Promise.all([api.loadBoot("/api/realm"), api.loadBoot("/api/v2/operator")]);
await settle();
const healthWhileFailed = api.health(["/api/realm"]);
const pendingDelays = [...timers.values()].map((t) => t.ms);

// Fire the single backoff timer: both startup reads recover and notify listeners.
const [[id, t]] = [...timers.entries()];
timers.delete(id);
t.fn();
await settle();

const realmAt = api.peek("/api/realm").at;
nowMs += 60_000;
await api.load("/api/eye");
const healthCombined = api.health(["/api/eye", "/api/realm"]);
const healthAfterRecovery = api.health(["/api/realm"]);
const timersAfterRecovery = [...timers.values()].map((t) => t.ms);

// Subsequent refreshNow() must not re-fetch recovered startup reads.
await api.refreshNow();
await settle();

console.log(JSON.stringify({
  healthWhileFailed,
  pendingDelays,
  seen,
  realmAt,
  healthCombined,
  healthAfterRecovery,
  timersAfterRecovery,
  realmAttempts,
  opAttempts,
}));
"""
        )
        self.assertEqual(got["healthWhileFailed"]["state"], "error")
        self.assertEqual(got["pendingDelays"], [2000])
        self.assertEqual(got["healthAfterRecovery"]["state"], "fresh")
        # /api/realm is not in staticPaths, so its older timestamp stays visible in combined health().
        self.assertEqual(got["healthCombined"]["at"], got["realmAt"])
        self.assertEqual(got["timersAfterRecovery"], [])
        self.assertEqual(got["realmAttempts"], 2)
        self.assertEqual(got["opAttempts"], 2)
        paths = {item["path"]: item["data"] for item in got["seen"]}
        self.assertEqual(paths["/api/realm"]["realm"], "Dev")
        self.assertEqual(paths["/api/v2/operator"], {"enabled": True})

    def test_once_and_boot_paths_are_pruned_on_success_route_change_and_capped(self):
        got = _run_node(
            r"""
const timers = new Map();
let nextId = 1;
globalThis.document = {
  hidden: false,
  querySelector: () => null,
  addEventListener: () => {},
};
globalThis.window = {
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {}, length: 0, key: () => null },
  setTimeout: (fn, ms) => { const id = nextId++; timers.set(id, { fn, ms }); return id; },
  clearTimeout: (id) => { timers.delete(id); },
};
let fetches = [];
const succeed = new Set();
globalThis.fetch = (url) => {
  fetches.push(url);
  if (url.startsWith("/once/") || url.startsWith("/boot/")) {
    if (succeed.has(url)) {
      return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ ok: url }) });
    }
    return Promise.resolve({ ok: false, status: 503, text: async () => "unavailable" });
  }
  return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({ ok: true }) });
};
const settle = async () => { for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r)); };

const api = await import("./app/api.js");

// Route 1 registers failing once reads; navigating to Route 2 must prune stale ones.
await api.watch(["/api/map"], 60000, null, ["/once/a", "/once/b", "/once/a"]);
await api.watch(["/api/quests"], 60000, null, ["/once/c"]);
fetches = [];
await api.refreshNow();
await settle();
const afterRouteChange = fetches.filter((u) => u.startsWith("/once/"));

// Once /once/c succeeds, it is pruned and no longer retried on refreshNow().
succeed.add("/once/c");
await api.refreshNow();
await settle();
fetches = [];
await api.refreshNow();
await settle();
const afterOnceSuccess = fetches.filter((u) => u.startsWith("/once/"));

// Repeated distinct failing loadBoot() calls must stay bounded (cap = 16).
await api.watch(["/api/quests"], 60000);
for (let i = 0; i < 25; i++) {
  await api.loadBoot(`/boot/${i}`);
}
fetches = [];
await api.refreshNow();
await settle();
const bootRetried = fetches.filter((u) => u.startsWith("/boot/")).sort();

// Once a failing boot path succeeds, it is removed from bootPaths and not retried again.
succeed.add("/boot/24");
await api.refreshNow();
await settle();
fetches = [];
await api.refreshNow();
await settle();
const bootAfterSuccess = fetches.filter((u) => u.startsWith("/boot/")).sort();

console.log(JSON.stringify({
  afterRouteChange,
  afterOnceSuccess,
  bootRetried,
  bootAfterSuccess,
}));
"""
        )
        self.assertEqual(got["afterRouteChange"], ["/once/c"])
        self.assertEqual(got["afterOnceSuccess"], [])
        expected_capped = sorted(f"/boot/{i}" for i in range(9, 25))
        self.assertEqual(got["bootRetried"], expected_capped)
        self.assertEqual(len(got["bootRetried"]), 16)
        self.assertNotIn("/boot/24", got["bootAfterSuccess"])
        self.assertEqual(len(got["bootAfterSuccess"]), 15)

    def test_main_wires_load_boot_and_syncs_shell_on_startup_recovery(self):
        main = (APP / "main.js").read_text(encoding="utf-8")
        self.assertIn('const realmReady = api.loadBoot("/api/realm");', main)
        self.assertIn('api.loadBoot("/api/v2/operator");', main)
        on_change = main.split('if (path === "/api/realm")', 1)[1]
        self.assertIn("shell.setRealmTag(d.realm)", on_change)
        self.assertIn('else if (path === "/api/v2/operator")', on_change)
        self.assertIn("shell.setOperator(!!d.enabled)", on_change)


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
