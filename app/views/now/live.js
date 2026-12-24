// "Live now" on the Now page: the runs the realm says are live, from the
// one /api/v3/now read. Each row carries boss pips, class-coloured seat
// chips, time inside and deaths when above zero. Counts the payload marks
// unmeasured stay unmeasured here: no pips and the worded state, never a
// zero. The row's title links to the run's own page.

import { html, plural, state } from "../../ui.js";
import { seatChips, inside } from "../_runs.js";

function bossPips(done, total) {
  if (!total) return "";
  const cells = [];
  for (let i = 0; i < total; i++) cells.push(html`<span class="pip${i < done ? " on" : ""}"></span>`);
  return html`<div class="pips" role="img" aria-label="${done} of ${total} bosses down">${cells}</div>`;
}

function runRow(r) {
  const label = r.guild ? r.guild + " | " + (r.place || r.keyword || "A dungeon") : (r.place || r.keyword || "A dungeon");
  const title = r.id !== null && r.id !== undefined
    ? html`<a class="b g-name" href="#/runs/${encodeURIComponent(r.id)}">${label}</a>`
    : html`<span class="b g-name">${label}</span>`;
  const dur = inside(r);
  const measured = typeof r.bosses_total === "number" && typeof r.bosses_done === "number";
  const deaths = typeof r.deaths === "number" && r.deaths > 0
    ? html` | <span class="sp-deaths bad">${plural(r.deaths, "death")}</span>` : "";
  const meta = measured
    ? html`<div class="dim small">${r.bosses_done + " of " + r.bosses_total + " bosses down"}${deaths}</div>`
    : html`<div class="dim small">bosses not measured${deaths}</div>`;
  const seats = (r.party || []).length
    ? seatChips({ members: r.party })
    : html`<span class="dim small">no seats read</span>`;
  return html`<div class="card sp-live-group" data-live-kind="run">
<div class="sp-live-row">${title}${dur ? html`<span class="dim small">${dur}</span>` : ""}</div>
${measured ? bossPips(r.bosses_done, r.bosses_total) : ""}
${meta}
${seats}
</div>`;
}

// `model` is the shaped /api/v3/now payload from data.js (or null while the
// read has not landed). A failed runs source leaves model.runs null, which
// is not the same as no runs being live; a failed read (`failed`) is worded
// the same way rather than as a read still on its way.
export function section(model, failed) {
  const head = (n) => html`<h2 class="kicker">Live now${n !== null ? " (" + n + ")" : ""}</h2>`;
  if (!model) {
    return failed
      ? html`<section class="sp-live" id="live-now" aria-label="Live now">${head(null)}${state("unmeasured", "The runs read did not answer", "No run is listed, which is not the same as none being out.")}</section>`
      : html`<section class="sp-live" id="live-now" aria-label="Live now">${head(null)}<p class="muted">Reading the live runs...</p></section>`;
  }
  if (!model.runs) {
    return html`<section class="sp-live" id="live-now" aria-label="Live now">${head(null)}${state("unmeasured", "The runs read did not answer", "No run is listed, which is not the same as none being out.")}</section>`;
  }
  const live = model.runs.filter((r) => r && r.live);
  if (!live.length) {
    return html`<section class="sp-live" id="live-now" aria-label="Live now">${head(0)}${state("empty", "No dungeon, raid or battleground is live right now.")}</section>`;
  }
  return html`<section class="sp-live" id="live-now" aria-label="Live now">${head(live.length)}${live.map(runRow)}</section>`;
}
