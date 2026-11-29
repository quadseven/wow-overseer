// "Live now" on the Now page: the single list of active dungeon runs, raids
// and battlegrounds, each with boss pips, seat chips, duration, deaths when
// above zero, and a 44px Jump in button in its own action row. The server
// (GET /api/live) decides what is live and what order jumps in; /api/guildruns
// enriches dungeon cards with pips, class-coloured seats, duration and deaths.

import { html, duration, plural, state } from "../../ui.js";
import { seatChips } from "../_runs.js";
import { jumpButton } from "../_spectate.js";

export const READ = "/api/live";

function seatLine(g) {
  if (g.kind === "dungeon") {
    return (g.seats || []).map((s) => s.name + (s.seat ? " (" + s.seat + ")" : "")).join(", ") || "seats not recorded";
  }
  const roles = plural(g.tanks || 0, "tank") + ", " + plural(g.healers || 0, "healer");
  const names = (g.members || []).slice(0, 8).join(", ");
  return roles + ". " + names + ((g.members || []).length > 8 ? ", and others" : "");
}

function bossPips(done, total) {
  if (!total) return "";
  const cells = [];
  for (let i = 0; i < total; i++) cells.push(html`<span class="pip${i < done ? " on" : ""}"></span>`);
  return html`<div class="pips" role="img" aria-label="${done} of ${total} bosses down">${cells}</div>`;
}

function dungeonRow(g, r, sp, op) {
  const runId = (r && r.id) || g.run || (g.order && g.order.run);
  const guild = (r && r.guild) || g.guild || "";
  const place = (r && (r.place || r.keyword)) || g.place || g.title || "A dungeon";
  const label = guild ? guild + " | " + place : (g.title || place);
  const title = runId
    ? html`<a class="b g-name" href="#/runs/${encodeURIComponent(runId)}">${label}</a>`
    : html`<span class="b g-name">${label}</span>`;
  const dur = r && r.seconds_inside ? duration(r.seconds_inside) + " inside" : "";
  const total = Number((r && r.bosses_total) || 0);
  const done = Number((r && r.bosses_done) || 0);
  const deaths = Number((r && r.deaths) || 0);
  const deathSpan = deaths > 0 ? html` | <span class="sp-deaths bad">${plural(deaths, "death")}</span>` : "";
  const meta = r
    ? html`<div class="dim small">${total ? done + " of " + total + " bosses down" : "bosses not measured"}${deathSpan}${(r.members || []).length ? "" : " | no seats read"}</div>`
    : html`<span class="muted">${g.progress}</span>`;
  const seats = r && (r.members || []).length
    ? seatChips(r)
    : (g.seats || []).length
      ? seatChips({ members: g.seats })
      : html`<span class="dim small">${seatLine(g)}</span>`;
  return html`<div class="card sp-live-group" data-live-kind="dungeon">
<div class="sp-live-row">${title}${dur ? html`<span class="dim small">${dur}</span>` : ""}</div>
${bossPips(done, total)}
${meta}
${seats}
<div class="sp-live-act">${jumpButton(g.order, sp, op, false)}</div>
</div>`;
}

function crowdRow(g, sp, op) {
  const kind = g.kind === "raid" ? "Raid" : "Battleground";
  return html`<div class="card sp-live-group" data-live-kind="${g.kind}">
<div class="sp-live-row"><span class="g-name">${kind}: ${g.place}</span></div>
<span class="muted">${g.progress}</span>
<span class="dim small">${seatLine(g)}</span>
<div class="sp-live-act">${jumpButton(g.order, sp, op, false)}</div>
</div>`;
}

// `liveRead`, `spRead`, `opRead` and optional `runsRead` are ctx.get() or peek() results.
export function section(liveRead, spRead, opRead, runsRead) {
  if (!liveRead || !liveRead.data) {
    return html`<section class="sp-live" id="live-now" aria-label="Live now"><h2 class="kicker">Live now</h2>${liveRead && liveRead.error ? state("error", "The live list did not answer", "No group is listed, which is not the same as none being out.") : html`<p class="muted">Reading the live groups...</p>`}</section>`;
  }
  const d = liveRead.data;
  const all = [].concat(d.dungeons || [], d.raids || [], d.battlegrounds || []);
  const head = html`<h2 class="kicker">Live now (${all.length})</h2>`;
  if (!all.length) {
    return html`<section class="sp-live" id="live-now" aria-label="Live now">${head}${state("empty", "No dungeon, raid or battleground is live right now.")}</section>`;
  }
  const active = (runsRead && runsRead.data && runsRead.data.active) || [];
  const byId = new Map(active.map((r) => [Number(r.id), r]));
  const rows = all.map((g) => (
    g.kind === "dungeon"
      ? dungeonRow(g, byId.get(Number(g.run ?? (g.order && g.order.run))), spRead, opRead)
      : crowdRow(g, spRead, opRead)
  ));
  return html`<section class="sp-live" id="live-now" aria-label="Live now">${head}${rows}</section>`;
}
