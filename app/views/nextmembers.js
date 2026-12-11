// The Members preview: one v3 roster read, beside the current Members page.
//
// The server decides state, the ranked top problem and shared family
// blockers. This view only searches, filters and sorts the rows it already
// holds, with that state in the URL. A null says not measured, never zero
// or green. No detail tab, model, watch or Operator payload is read here;
// a row links to the current member page.

import { html, raw, notMeasured, pageHead, pendingRead, readState, state } from "../ui.js";
import { parse, build } from "../router.js";

const READ = "/api/v3/members";
const TONES = ["ok", "warn", "bad", "unknown", "neutral"];
const SHOWS = ["", "problems", "stuck", "dead", "unknown", "family"];
const SORTS = [
  ["problem", "Problems first"],
  ["level", "Level, high first"],
  ["ilvl", "Item level"],
  ["xp", "XP per hour"],
  ["name", "Name"],
];
const present = (v) => v !== null && v !== undefined && v !== "";
const rows = (v) => (Array.isArray(v) ? v.filter((r) => r && typeof r === "object") : null);
const tone = (v) => (TONES.includes(v) ? v : "unknown");
const lower = (v) => String(v || "").toLowerCase();

function choices(query) {
  const q = query || {};
  return {
    text: String(q.q || ""),
    guild: lower(q.guild),
    show: SHOWS.includes(q.show) ? q.show : "",
    sort: SORTS.some(([key]) => key === q.sort) ? q.sort : "problem",
  };
}

function knownGuild(data, f) {
  const guilds = (Array.isArray(data.guilds) ? data.guilds : []).map(lower);
  return guilds.includes(f.guild) ? f : { ...f, guild: "" };
}

function keep(m, f) {
  if (f.guild && lower(m.guild) !== f.guild) return false;
  const key = (m.state || {}).key;
  if (f.show === "problems" && !m.top_problem) return false;
  if (f.show === "stuck" && key !== "stuck") return false;
  if (f.show === "dead" && !["ghost", "dead"].includes(key)) return false;
  if (f.show === "unknown" && key !== "unknown") return false;
  if (f.show === "family" && !m.family) return false;
  const words = lower(f.text).split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const a = m.activity || {};
  const hay = lower([
    m.name, m.class, m.zone, m.guild, m.family, (m.state || {}).label,
    a.doing, a.step, (m.top_problem || {}).label,
  ].join(" "));
  return words.every((word) => hay.includes(word));
}

// Measured numbers first in a high-first sort; an unmeasured member is
// never sorted as a measured zero, it follows every measured row.
function highFirst(value) {
  return (a, b) => {
    const x = value(a);
    const y = value(b);
    if (!present(x) && !present(y)) return 0;
    if (!present(x)) return 1;
    if (!present(y)) return -1;
    return Number(y) - Number(x);
  };
}

function sorter(sort) {
  let by = (a, b) =>
    Number((b.top_problem || {}).severity || 0) -
      Number((a.top_problem || {}).severity || 0) ||
    highFirst((m) => m.level)(a, b);
  if (sort === "level") by = highFirst((m) => m.level);
  else if (sort === "ilvl") by = highFirst((m) => m.item_level);
  else if (sort === "xp") by = highFirst((m) => m.xp_per_hour_24h);
  else if (sort === "name") by = () => 0;
  return (a, b) => by(a, b) || String(a.name || "").localeCompare(String(b.name || ""));
}

function verdict(v) {
  const label = v && String(v.label || "").trim() ? v.label : "";
  return html`<span class="nm-verdict" data-tone="${label ? tone(v.tone) : "unknown"}">${label || "Not measured"}</span>`;
}

function problem(m) {
  if (m.top_problem && m.top_problem.label) {
    return html`<span class="nm-problem" data-tone="${tone(m.top_problem.tone)}">${m.top_problem.label}</span>`;
  }
  return m.top_problem_measured
    ? html`<span class="nm-quiet">No top problem in this read</span>`
    : notMeasured("Top problem not measured");
}

function seat(m) {
  const s = m.raid_seat;
  if (!s || typeof s !== "object") return "";
  const parts = [
    present(s.group) ? "group " + s.group : "",
    s.seat || "",
    s.tree || "",
  ].filter(Boolean).join(", ");
  return html`<span class="nm-seat">Approved seat${parts ? ": " + parts : ""} (placed, not ready)</span>`;
}

function row(m) {
  const a = m.activity || {};
  const activity = a.step || a.doing || a.line || "";
  const facts = [
    present(m.level) ? "Level " + m.level : null,
    m.class || null,
    ...(m.guild ? [m.guild] : []),
    ...(m.family ? [m.family + " family"] : []),
    m.zone || null,
  ];
  return html`<li class="nm-row">
    <div class="nm-head">
      <a class="nm-link" href="${"#/m/" + encodeURIComponent(String(m.name || ""))}">${m.name || "Unnamed member"}</a>
      ${verdict(m.state)}
    </div>
    <p class="nm-meta">${facts.map((fact, i) => html`${i ? "; " : ""}${fact || notMeasured()}`)}</p>
    <p class="nm-activity">${activity || notMeasured("Activity not measured")}</p>
    <p class="nm-meta">Item level ${present(m.item_level) ? Math.round(Number(m.item_level)) : notMeasured()}; ${present(m.xp_per_hour_24h) ? Number(m.xp_per_hour_24h).toLocaleString("en-US") + " XP per hour" : html`XP per hour ${notMeasured()}`}</p>
    <p class="nm-tail">${problem(m)}${seat(m)}</p>
  </li>`;
}

function blockers(data, shown) {
  const names = new Set(shown.map((m) => m.name));
  const list = (rows(data.shared_blockers) || []).filter((b) =>
    (Array.isArray(b.members) ? b.members : []).some((name) => names.has(name)));
  if (!list.length) return "";
  return html`<div class="nm-blockers">${list.map((b) => html`<p><strong>${b.family || b.leader || "A"} family stalled.</strong> ${b.label || "Stalled"} (${(b.members || []).join(", ")})</p>`)}</div>`;
}

function body(data, f) {
  const all = rows(data.members);
  if (!all) return html`<p class="nm-note">Members ${notMeasured()}.</p>`;
  const shown = all.filter((m) => keep(m, f)).slice().sort(sorter(f.sort));
  if (!shown.length) {
    return all.length
      ? state("empty", "No members match", "No member fits every filter you have on. Nothing is hidden by the server.")
      : state("empty", "No members in this read", "The roster answered and named none.");
  }
  return html`<p class="nm-count">${shown.length} of ${all.length} members</p>
    ${blockers(data, shown)}
    <ul class="nm-list">${shown.map(row)}</ul>`;
}

function option(value, label, current) {
  return html`<option value="${value}"${value === current ? raw(" selected") : ""}>${label}</option>`;
}

function controls(data, f) {
  const guilds = (Array.isArray(data.guilds) ? data.guilds : []).filter(Boolean);
  const shows = [
    ["", "Everyone"], ["problems", "With a top problem"], ["stuck", "Stuck"],
    ["dead", "Dead or ghost"], ["unknown", "Not measured"], ["family", "Families"],
  ];
  return html`<div class="nm-controls">
    <label><span class="sr-only">Search members</span><input class="input" id="nm-search" type="search" placeholder="Search name, class, zone" value="${f.text}" aria-label="Search members" autocomplete="off"></label>
    <label><span class="sr-only">Guild</span><select class="input" id="nm-guild" aria-label="Guild">${option("", "All guilds", f.guild)}${guilds.map((g) => option(lower(g), g, f.guild))}</select></label>
    <label><span class="sr-only">Show</span><select class="input" id="nm-show" aria-label="Show">${shows.map(([v, l]) => option(v, l, f.show))}</select></label>
    <label><span class="sr-only">Sort members</span><select class="input" id="nm-sort" aria-label="Sort members">${SORTS.map(([v, l]) => option(v, l, f.sort))}</select></label>
  </div>`;
}

function notices(read, payload) {
  const out = [];
  if (read.saved) {
    out.push(html`<p class="nm-notice"><strong>Saved copy.</strong> This roster is stale until the world answers again.</p>`);
  } else if (read.error) {
    out.push(html`<p class="nm-notice"><strong>Latest read failed.</strong> Showing the last roster that answered.</p>`);
  }
  if (payload.partial) {
    const down = Object.entries(payload.sources || {})
      .filter(([, s]) => ["failed", "partial"].includes((s || {}).state))
      .map(([name]) => name);
    out.push(html`<p class="nm-notice"><strong>Some data is missing.</strong> ${down.length ? "Did not fully answer: " + down.join(", ") + "." : ""}</p>`);
  }
  return out;
}

function answer(read) {
  const payload = read && read.data;
  return readState(read) !== "refused" && payload && typeof payload === "object" &&
    payload.data && typeof payload.data === "object" ? payload : null;
}

function setQuery(patch) {
  const parsed = parse(location.hash);
  const q = Object.assign({}, parsed.query, patch);
  Object.keys(q).forEach((k) => {
    if (q[k] === "" || q[k] === null || q[k] === undefined) delete q[k];
  });
  history.replaceState(null, "", build(parsed.parts, q));
  return q;
}

export default {
  css: ["views/nextmembers.css"],
  reads: () => [READ],
  every: 15000,
  title: () => "Members preview",
  render(ctx) {
    const head = pageHead("Members preview", "One server roster, beside the current Members page.");
    const read = ctx.get(READ);
    const wait = pendingRead(read, 4);
    if (wait) return html`<div class="nextmembers">${head}${wait}</div>`;
    const payload = answer(read);
    if (!payload) {
      return html`<div class="nextmembers">${head}${state("error", "The preview did not answer", html`The latest read carried no roster. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`)}</div>`;
    }
    const f = knownGuild(payload.data, choices(ctx.query));
    return html`<div class="nextmembers">${head}${notices(read, payload)}
      ${controls(payload.data, f)}
      <div data-region="nextmembers">${body(payload.data, f)}</div>
    </div>`;
  },
  after(main, ctx) {
    const payload = answer(ctx.get(READ));
    const region = main.querySelector("[data-region=nextmembers]");
    if (!payload || !region) return;
    const redraw = (patch) => {
      // The shell can hold or gate out a poll redraw, so the cache may
      // hold a newer roster than the one these handlers were bound with.
      const fresh = answer(ctx.get(READ)) || payload;
      region.innerHTML = body(fresh.data, knownGuild(fresh.data, choices(setQuery(patch)))).s;
    };
    const search = main.querySelector("#nm-search");
    if (search) search.addEventListener("input", () => redraw({ q: search.value }));
    [["#nm-guild", "guild"], ["#nm-show", "show"], ["#nm-sort", "sort"]].forEach(([id, key]) => {
      const el = main.querySelector(id);
      if (el) el.addEventListener("change", () => redraw({ [key]: el.value }));
    });
  },
};
