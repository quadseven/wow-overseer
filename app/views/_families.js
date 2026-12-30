// The four families at the top of Members: a card each, with its five
// members, what each is doing and who is stuck. Read from the roster payload
// the page already holds, so it asks the server for nothing more.

import { html, duration, classVar, memberHref, notMeasured, plural } from "../ui.js";
import { stuckFor } from "../models/roster.js";

// Every family in the roster's own order, with its members in the family's
// order and its entry on the stalled list, when it has one.
export function familyCards(roster) {
  const byName = new Map((roster.members || []).map((m) => [m.name, m]));
  return Object.entries(roster.families || {}).map(([leader, names]) => {
    const members = names.map((n) => byName.get(n)).filter(Boolean);
    return {
      leader, members,
      head: byName.get(leader) || members[0] || null,
      stalled: (roster.stalled_families || []).find((s) => s.leader === leader) || null,
    };
  }).filter((f) => f.members.length);
}

function mark(m, at) {
  if (m.life === "dead" || m.life === "ghost") return html`<span class="fm-tag" data-tone="bad">${m.life}</span>`;
  if (m.stuck) {
    const waited = stuckFor(m, at);
    return html`<span class="fm-tag" data-tone="warn">stuck${waited ? " " + waited : ""}</span>`;
  }
  const d = m.for_s ? duration(m.for_s) : null;
  return d ? html`<span class="fm-for"><span class="sr-only">for </span>${d}</span>` : "";
}

function row(m, at) {
  return html`<a class="fm-row" href="${memberHref(m.name)}"><span class="fm-av" style="background:${classVar(m.class)}" aria-hidden="true">${m.name.charAt(0)}</span><span class="fm-who"><span class="fm-line"><span class="fm-name" style="color:${classVar(m.class)}">${m.name}</span> <span class="fm-meta">${m.class} ${m.level} | ${m.zone || "zone not measured"}</span></span><span class="fm-doing">${m.step || notMeasured("step not measured")}</span></span>${mark(m, at)}</a>`;
}

function card(f, at) {
  const since = f.stalled ? f.stalled.since : null;
  const waited = since === null || since === undefined ? null : duration(at - since);
  const tag = f.stalled
    ? html`<span class="fm-tag" data-tone="stalled">Stalled${waited ? " " + waited : ""}</span>`
    : html`<span class="fm-tag" data-tone="ok">Moving on</span>`;
  const at0 = f.head;
  return html`<section class="fm-card"${f.stalled ? html` data-stalled` : ""} aria-label="${f.leader} family"><div class="fm-head"><h3>${f.leader} family</h3><span class="fm-meta">${at0.guild || "no guild"} | ${at0.zone || "zone not measured"}</span>${tag}</div>${f.stalled && f.stalled.blocker ? html`<p class="fm-why">${f.stalled.blocker}</p>` : ""}${f.members.map((m) => row(m, at))}</section>`;
}

export function familySection(roster) {
  const all = familyCards(roster);
  if (!all.length) return "";
  const stalled = all.filter((f) => f.stalled).length;
  return html`<section class="fm" aria-labelledby="fm-h"><div class="fm-top"><h2 id="fm-h">Families</h2><span class="fm-aside">${stalled ? stalled + " of " + plural(all.length, "family", "families") + " stalled" : "none stalled"}</span></div><div class="fm-grid">${all.map((f) => card(f, roster.checked_at))}</div></section><h2 class="fm-all">Everyone</h2>`;
}
