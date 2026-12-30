// What is live right now across the bridge follower, the running realm,
// and merged pull requests from the last 48 hours (/api/v2/whats-live).
//
// The section leads with one sentence computed from the read itself, and
// the detail sits in a fold under it. PR states are toned, because on this
// page the whole question is whether a PR actually reached the realm:
// Live proven is not Merged, and the tags must not pretend otherwise.

import {
  html,
  raw,
  copyButton,
  isHttps,
  kpi,
  notMeasured,
  pendingRead,
  sectionHead,
  state,
  unmeasuredSection,
} from "../ui.js";
import { since } from "../models/time.js";

export const READ = "/api/v2/whats-live";

function heldCopy(read) {
  return !!(read && (read.saved || read.failures || (read.error && read.data != null)));
}

function isRow(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

const STATE_LABEL = {
  "live-proven": "Live proven",
  deployed: "Deployed",
  merged: "Merged",
  unknown: "Unknown",
};

const STATE_TONE = {
  "live-proven": "tag-ok",
  deployed: "tag-accent",
  merged: "tag-neutral",
  unknown: "tag-outline",
};

function shortDigest(d) {
  if (!d || d === "unknown") return "";
  return d.length > 19 ? d.slice(0, 19) : d;
}

function unmeasuredText(v, reason) {
  return html`${notMeasured(reason || v || "unknown")}`;
}

// The realm state arrives in the realm's own capitals ("UP"); the tiers
// above say "Up", and so does this panel.
function stateWord(s) {
  const v = String(s);
  return v === v.toUpperCase() ? v.charAt(0) + v.slice(1).toLowerCase() : v;
}

// One sentence from what the read already carries: where the bridge is,
// what the realm runs, whether the pins agree, and the PR counts by state.
function verdictLine(data) {
  const b = data.bridge || {};
  const r = data.realm || {};
  const bits = [];
  if (b.commit && b.commit !== "unknown") bits.push("Bridge at " + (b.short || b.commit.slice(0, 12)));
  if (r.module_commit && r.module_commit !== "unknown") bits.push("realm module " + r.module_commit.slice(0, 12));
  if (r.pins === "match") bits.push("pins match");
  else if (r.pins === "stale") bits.push("pins stale");
  const prs = Array.isArray(data.prs) ? data.prs : [];
  const counts = [];
  for (const key of Object.keys(STATE_LABEL)) {
    const n = prs.filter((p) => isRow(p) && p.state === key).length;
    if (n) counts.push(n + " " + STATE_LABEL[key].toLowerCase());
  }
  const parts = [];
  if (bits.length) parts.push(bits.join(", "));
  if (counts.length) {
    // The window is stated only when the read reports it; an unreported
    // window is not filled in with the server's usual 48.
    parts.push(counts.join(", ") + (data.window_hours ? " in the last " + data.window_hours + " hours" : ""));
  } else if (data.prs_state === "checking") {
    parts.push("PR check running");
  }
  return parts.length ? parts.join("; ") + "." : "Nothing measured yet.";
}

function shipPr(data) {
  const n = (data.bridge || {}).ship_pr;
  if (!n) return notMeasured("unknown");
  const pr = (Array.isArray(data.prs) ? data.prs : []).find((p) => isRow(p) && p.number === n);
  if (pr && isHttps(pr.url)) {
    return html`<a href="${pr.url}" target="_blank" rel="noopener">#${n}</a>`;
  }
  return "#" + n;
}

function bridgePanel(data, now) {
  const b = data.bridge || {};
  const reason = (data.unmeasured && data.unmeasured.bridge) || "";
  const commit = (!b.commit || b.commit === "unknown")
    ? unmeasuredText("unknown", reason)
    : copyButton({ value: b.commit, preview: b.short || b.commit.slice(0, 12), label: "Commit", title: "Copy the full commit" });
  const digest = (!b.digest || b.digest === "unknown")
    ? notMeasured("unknown")
    : copyButton({ value: b.digest, preview: shortDigest(b.digest), label: "Image", title: "Copy the full digest" });
  const rolled = (!b.deployed_at || b.deployed_at === "unknown")
    ? notMeasured("unknown")
    : since(b.deployed_seconds !== undefined && b.deployed_seconds !== null ? b.deployed_seconds : b.deployed_at, now);
  return html`<div class="panel">
    <h3 class="kicker">Bridge</h3>
    <div class="kpis">
      ${kpi("Commit", commit)}
      ${kpi("Image", digest)}
      ${kpi("Rolled", rolled)}
      ${kpi("Ship PR", shipPr(data))}
    </div>
    ${reason ? html`<p class="small">${reason}</p>` : ""}
  </div>`;
}

function realmPanel(data, now) {
  const r = data.realm || {};
  const reason = (data.unmeasured && data.unmeasured.realm) || "";
  const realmState = (!r.state || r.state === "unknown")
    ? unmeasuredText("unknown", reason)
    : stateWord(r.state);
  const modCommit = (!r.module_commit || r.module_commit === "unknown")
    ? unmeasuredText("unknown", reason)
    : copyButton({ value: r.module_commit, preview: r.module_commit.slice(0, 12), label: "mod-overseer", title: "Copy the full commit" });
  const coreRev = (!r.core_revision || r.core_revision === "unknown")
    ? notMeasured("unknown")
    : copyButton({ value: r.core_revision, preview: r.core_revision.slice(0, 12), label: "Core", title: "Copy the full revision" });
  const started = (!r.started_at || r.started_at === "unknown")
    ? notMeasured("unknown")
    : since(r.started_at, now);
  return html`<div class="panel">
    <h3 class="kicker">Realm</h3>
    <div class="kpis">
      ${kpi("State", realmState)}
      ${kpi("mod-overseer", modCommit)}
      ${kpi("Core", coreRev)}
      ${kpi("Started", started)}
    </div>
    ${reason ? html`<p class="small">${reason}</p>` : ""}
  </div>`;
}

function missingPr() {
  return html`<li class="upstream-row"><span class="b">Missing pull request</span> not measured</li>`;
}

function prRow(pr, now, held) {
  const label = STATE_LABEL[pr.state] || pr.state || "Unknown";
  let tone = STATE_TONE[pr.state] || "tag-outline";
  if (held && tone === "tag-ok") tone = "tag-neutral";
  const comp = pr.component === "module" ? "Module" : "Bridge";
  const num = "#" + pr.number;
  const heading = isHttps(pr.url)
    ? html`<a class="upstream-link" href="${pr.url}" target="_blank" rel="noopener">${num} ${pr.title || "(untitled)"}</a>`
    : html`<span class="upstream-title">${num} ${pr.title || "(untitled)"}</span>`;
  const sha = pr.merge_short || (pr.merge_commit && pr.merge_commit !== "unknown" ? pr.merge_commit.slice(0, 12) : "unknown");
  const merged = pr.merged_at ? since(pr.merged_at, now) : "unknown";
  const refs = (pr.refs && pr.refs.length) ? "Refs " + pr.refs.map((n) => "#" + n).join(", ") : "";
  return html`<li class="upstream-row">
    <div class="upstream-tags">
      <span class="tag ${tone}">${label}</span>
      <span class="tag">${comp}</span>
    </div>
    <div class="grow">
      ${heading}
      <div class="meta small"><code>${sha}</code> - ${merged}${refs ? " - " + refs : ""}</div>
    </div>
  </li>`;
}

export function whatsLiveSection(read, now) {
  const wait = pendingRead(read, 2);
  if (wait) {
    return html`<section class="section" id="sv-live">${sectionHead("", "What's live")}${wait}</section>`;
  }
  const data = read && read.data;
  // An object with an error field is the refused read. Null, and a payload
  // that is not an object, are open and not measured.
  if (isRow(data) && data.error) {
    return html`<section class="section" id="sv-live">${sectionHead("", "What's live")}${state("error", "What's live failed", data.error)}</section>`;
  }
  if (!isRow(data)) return unmeasuredSection("sv-live", "What's live");
  const prs = Array.isArray(data.prs) ? data.prs : [];
  const prReason = (data.unmeasured && data.unmeasured.prs) || "";
  let prsBody;
  if (prs.length) {
    prsBody = html`<ul class="upstream-rows">${prs.map((pr) => isRow(pr) ? prRow(pr, now, heldCopy(read)) : missingPr())}</ul>`;
  } else if (data.prs_state === "checking") {
    prsBody = state("unmeasured", "Checking recent merged PRs", "GitHub lookup in progress.");
  } else if (data.prs_state === "unknown") {
    prsBody = state("unmeasured", "Recent merged PRs unknown", prReason || "GitHub unavailable.");
  } else {
    prsBody = state("empty", "No merged PRs in window", "No PRs merged in the last " + (data.window_hours || 48) + " hours.");
  }
  // A check in flight does not blank the list: the last good one stays,
  // under a banner that says that is what it is.
  const checking = data.prs_state === "checking" && prs.length
    ? state("stale", "Checking GitHub", "The list below is the last good one while the check runs.")
    : "";
  const needsAction = Object.keys(data.unmeasured || {}).length > 0 || data.prs_state === "unknown";
  const aside = data.checked_at ? "Checked " + since(data.checked_at, now) : "";
  return html`<section class="section" id="sv-live">
    ${sectionHead("", "What's live", aside)}
    <details class="fold sv-fold"${needsAction ? raw(" open") : ""}>
      <summary><span class="sv-line">${verdictLine(data)}</span></summary>
      <div class="sv-body">
        ${bridgePanel(data, now)}
        ${realmPanel(data, now)}
        ${prReason && prs.length ? state("stale", "PR states partial", prReason) : ""}
        ${checking}
        ${prsBody}
      </div>
    </details>
  </section>`;
}
