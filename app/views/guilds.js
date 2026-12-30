// Guilds (#/guilds): both guilds' Molten Core readiness, seat by seat.
//
// Reads /api/v2/ragnaros for each guild: `roster` is its raid groups with what
// the goal asks of each raider. A guild with no approved lineup answers null
// there and gets a link to its own page. ?guild=<slug> shows one guild alone;
// a phone shows a guild's first group until it is opened that way.

import { html, pageHead, pendingRead, readState, notMeasured, classVar, memberHref, plural } from "../ui.js";
import { guilds } from "../families.js";
import { CORE_LEVEL, coreReady } from "../models/core.js";

const road = (g) => "/api/v2/ragnaros?guild=" + encodeURIComponent(g.slug);
const ROLE = { tank: "tank", healer: "healer", dps: "damage" };

// The four things asked of a raider: how a seat passes, true, false or null
// for not measured, and what the seat's own cell says.
const ASKS = [
  { key: "level", label: "At " + CORE_LEVEL, test: (s) => (s.level === null ? null : s.level >= CORE_LEVEL) },
  { key: "class_quests", label: "Class quests", test: (s) => s.class_quests },
  { key: "attuned", label: "Attuned", test: (s) => s.attuned },
  { key: "fire_resistance", label: "Fire measured", test: (s) => (s.fire_resistance === null ? null : true) },
];

function verdict(ok) {
  if (ok === null) return notMeasured();
  return html`<span data-tone="${ok ? "ok" : "todo"}">${ok ? "Done" : "Missing"}</span>`;
}

function seatRow(s) {
  if (!s.name) return html`<li class="gl-seat gl-open"><span class="gl-name">Open seat</span><span class="gl-role">${s.class} ${ROLE[s.seat] || ""}</span></li>`;
  const cell = (label, v) => html`<span class="gl-cell"><span class="gl-k">${label}</span> ${v}</span>`;
  const fire = s.fire_resistance === null ? notMeasured() : s.fire_resistance;
  return html`<li class="gl-seat"><a class="gl-name" href="${memberHref(s.name)}" style="color:${classVar(s.class)}">${s.name}</a><span class="gl-role">${s.class} ${ROLE[s.seat] || ""}</span>${cell("Level", s.level === null ? notMeasured() : html`<span data-tone="${s.level >= CORE_LEVEL ? "ok" : "todo"}">${s.level}</span>`)}${cell("Quests", verdict(s.class_quests))}${cell("Attuned", verdict(s.attuned))}${cell("Fire", fire)}</li>`;
}

function meter(ask, seats) {
  const got = seats.map((s) => (s.name ? ask.test(s) : false));
  const have = got.filter((v) => v === true).length;
  const unread = got.filter((v) => v === null).length;
  return html`<div class="gl-meter"><span class="gl-k">${ask.label}</span><span class="gl-n">${have}<span class="dim"> / ${seats.length}</span></span><span class="gl-bar" aria-hidden="true"><span style="width:${seats.length ? Math.round((have / seats.length) * 100) : 0}%"></span></span>${unread ? html`<span class="gl-k">${unread} not measured</span>` : ""}</div>`;
}

function group(seats, i, family) {
  const title = i === 0 && family ? family + "\u2019s family" : "Group " + (i + 1);
  return html`<div class="gl-group"><h3>${title}</h3><ul>${seats.map(seatRow)}</ul></div>`;
}

function card(g, read, whole) {
  const head = (aside) => html`<div class="gl-head"><h2 id="${"gl-" + g.slug}"><a href="${"#/guilds/" + g.slug}">${g.name}</a></h2>${aside}</div>`;
  const wait = pendingRead(read, 1);
  if (wait) return html`<section class="gl-card" aria-labelledby="${"gl-" + g.slug}">${head("")}${wait}</section>`;
  if (readState(read) !== "ready") return html`<section class="gl-card" aria-labelledby="${"gl-" + g.slug}">${head(html`<span class="gl-ready">${notMeasured()}</span>`)}</section>`;
  const groups = read.data.roster;
  const seats = groups.flat();
  const ready = seats.filter((s) => s.name && coreReady(s)).length;
  const shown = whole ? groups : groups.slice(0, 1);
  const left = seats.length - shown.flat().length;
  return html`<section class="gl-card" aria-labelledby="${"gl-" + g.slug}">${head(html`<span class="gl-ready">${ready} / ${seats.length} ready</span>`)}<div class="gl-meters">${ASKS.map((a) => meter(a, seats))}</div><div class="gl-groups">${shown.map((s, i) => group(s, i, g.family))}</div>${left ? html`<a class="gl-more" href="${"#/guilds?guild=" + g.slug}">The other ${plural(left, "seat")} of ${g.name}</a>` : ""}<p class="gl-links"><a href="${"#/raid/mc/" + g.slug}">Raid plan</a><a href="${"#/guilds/" + g.slug}">Progress</a><a href="${"#/guilds/" + g.slug + "/runs"}">Runs</a><a href="${"#/guilds/" + g.slug + "/chronicle"}">Chronicle</a></p></section>`;
}

// A guild whose road answered with no lineup raises no raid.
const raids = (read) => readState(read) !== "ready" || Array.isArray(read.data.roster);

// The page's first line: how many seats are ready, over the guilds that answered.
function summary(raiding, ctx) {
  const reads = raiding.map((g) => ctx.get(road(g)));
  const seats = reads.filter((r) => readState(r) === "ready").flatMap((r) => r.data.roster.flat());
  const rule = "level " + CORE_LEVEL + ", class quests done, attuned, fire resistance measured";
  if (seats.length) return { summary: seats.filter((s) => s.name && coreReady(s)).length + " of " + seats.length + " seats are ready: " + rule + ".", tone: "" };
  if (reads.some((r) => readState(r) === "loading")) return { summary: "Reading the seats...", tone: "" };
  return { summary: html`Readiness is ${notMeasured()}: the world did not answer.`, tone: "bad" };
}

export default {
  css: ["views/guilds.css"],
  every: 60000,
  reads: () => guilds().map(road),
  title: () => "Guilds",
  render(ctx) {
    const all = guilds();
    if (!all.length) return html`${pageHead({ title: "Molten Core readiness", summary: "Reading the guilds...", cls: "gl-page-head" })}${pendingRead({}, 2)}`;
    const raiding = all.filter((g) => raids(ctx.get(road(g))));
    const others = all.filter((g) => !raiding.includes(g));
    const one = raiding.find((g) => g.slug === ctx.query.guild);
    const chip = (label, href, on) => html`<a class="chip" href="${href}"${on ? html` aria-current="true"` : ""}>${label}</a>`;
    return html`${pageHead({ title: "Molten Core readiness", ...summary(one ? [one] : raiding, ctx), cls: "gl-page-head" })}
<nav class="gl-pick" aria-label="Guild">${chip("Both guilds", "#/guilds", !one)}${raiding.map((g) => chip(g.name, "#/guilds?guild=" + g.slug, g === one))}</nav>
<div class="${"gl-grid" + (one ? " gl-one" : "")}">${(one ? [one] : raiding).map((g) => card(g, ctx.get(road(g)), !!one || !ctx.isPhone))}</div>
${others.length ? html`<p class="gl-links"><span class="muted">No raid lineup:</span>${others.map((g) => html`<a href="${"#/guilds/" + g.slug}">${g.name}</a>`)}</p>` : ""}`;
  },
};
