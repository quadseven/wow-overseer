// The Now preview: this view's data is one /api/v3/now read, drawn from
// that payload alone. The shell around it keeps its own reads.
//
// The server ranks attention and decides every verdict. This view does not
// repair or reinterpret its answer: a null section or number says not
// measured, placed raid seats are never called ready, and a boss count that
// named kills do not verify is named as a disagreement. There are no streams
// here. Polling, the last good copy, and pausing while hidden stay in api.js.

import {
  duration,
  html,
  member,
  memberHref,
  notMeasured,
  pageHead,
  pendingRead,
  plural,
  readState,
  sectionHead,
  state,
  value,
} from "../ui.js";
import { since, toSeconds } from "../models/time.js";

const READ = "/api/v3/now";
const TONES = ["ok", "warn", "bad", "unknown", "neutral"];
const SOURCE_LABELS = {
  shell: "realm lists",
  eye: "realm verdict",
  roster: "roster",
  runs: "runs",
  readiness: "raid readiness",
};
const KIND_LABELS = {
  run: "Run",
  stalled_family: "Stalled family",
  ghost: "Ghost",
  stuck: "Stuck",
};

const rows = (v) => (Array.isArray(v) ? v : null);
// Own keys only: a server word such as "constructor" is data, not a label
// found on Object.prototype.
const labelFrom = (labels, key) =>
  Object.prototype.hasOwnProperty.call(labels, key) ? labels[key] : "";
const tone = (v) => (TONES.includes(v) ? v : "unknown");
const present = (v) => v !== null && v !== undefined && v !== "";

function sentence(v) {
  const text = String(v || "");
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
}

function joined(parts) {
  const out = [];
  parts.filter((part) => part !== null && part !== undefined && part !== "" && part !== false)
    .forEach((part, i) => {
      if (i) out.push("; ");
      out.push(part);
    });
  return out;
}

function link(href, label, cls) {
  return href
    ? html`<a class="${cls || "nn-link"}" href="${href}">${label}</a>`
    : html`<span>${label}</span>`;
}

// The router only keeps guild and family slugs the realm lists. When the
// payload carries those shell lists, a roster-only name is shown without a
// link that would redirect somewhere else. A missing shell proves nothing,
// so the ordinary route is still used then.
function routeNames(data) {
  const shell = data.shell;
  if (!shell) return { guilds: null, families: null, familySizes: new Map() };
  const families = rows(shell.families) || [];
  return {
    guilds: new Set((rows(shell.guilds) || []).map((row) => row.name)),
    families: new Set(families.map((row) => row.key)),
    // The shell names a whole family. A roster row can carry only the
    // members it measured, so its length is never a family size.
    familySizes: new Map(families.map((row) =>
      [row.key, (rows(row.names) || []).length])),
  };
}

const guildHref = (name, links) =>
  present(name) && (!links.guilds || links.guilds.has(name))
    ? "#/guilds/" + encodeURIComponent(String(name).toLowerCase()) : "";
const familyHref = (key, links) =>
  present(key) && (!links.families || links.families.has(key))
    ? "#/now/family/" + encodeURIComponent(String(key).toLowerCase()) : "";
const runHref = (id) => (present(id) ? "#/runs/" + encodeURIComponent(String(id)) : "");

const verdictLabel = (v) =>
  v && String(v.label || "").trim() ? v.label : "";

function verdict(v, fallback) {
  const row = v || {};
  const label = verdictLabel(row);
  // No label is not measured, whatever tone rode along with it.
  return html`<span class="nn-verdict" data-tone="${label ? tone(row.tone) : "unknown"}">${label || fallback || "Not measured"}</span>`;
}

function failedSources(payload) {
  const sources = payload.sources || {};
  const failed = [];
  Object.keys(sources).forEach((name) => {
    const source = sources[name] || {};
    if (name === "readiness") {
      const guilds = source.guilds || {};
      const down = Object.keys(guilds).filter((guild) =>
        ["failed", "partial"].includes((guilds[guild] || {}).state));
      down.forEach((guild) => failed.push("raid readiness for " + guild));
      if (!down.length && ["failed", "partial"].includes(source.state)) {
        failed.push(SOURCE_LABELS.readiness);
      }
      return;
    }
    if (["failed", "partial"].includes(source.state)) {
      failed.push(labelFrom(SOURCE_LABELS, name) || name);
    }
  });
  return failed;
}

// The oldest clock among the sources whose data is on screen, like the
// shell's data age (api.health). The envelope can be fresh while a source
// it composed, the roster or one guild's readiness, is hours old, so
// generated_at alone would hide that. A failed source shows no data and
// its attempt time is not an age. Readiness keeps one clock per guild;
// its top-level clock is this build's, not the data's.
function oldestSource(payload) {
  const clocks = [];
  let unclocked = false;
  const add = (label, source) => {
    if (!source || !["ok", "partial"].includes(source.state)) return;
    const at = toSeconds(source.checked_at);
    if (at === null || at <= 0) unclocked = true;
    else clocks.push({ label, at });
  };
  const sources = payload.sources || {};
  Object.keys(sources).forEach((name) => {
    const source = sources[name] || {};
    const guilds = name === "readiness" ? Object.keys(source.guilds || {}) : [];
    if (guilds.length) guilds.forEach((guild) => add("raid readiness for " + guild, source.guilds[guild]));
    else add(labelFrom(SOURCE_LABELS, name) || name, source);
  });
  return unclocked ? null : clocks.sort((a, b) => a.at - b.at)[0] || null;
}

function dataAge(payload, read) {
  const age = present(payload.generated_at)
    ? "Data generated " + since(payload.generated_at) + "."
    : html`Data age ${notMeasured()}.`;
  const oldest = oldestSource(payload);
  const source = oldest
    ? " Oldest source (" + oldest.label + ") checked " + since(oldest.at) + "."
    : html` Source age ${notMeasured()}.`;
  if (read.failures) {
    return html`${read.saved ? "Stale saved copy." : "Stale data."} ${age}${source} The latest read did not answer.`;
  }
  if (read.saved) return html`Saved copy. ${age}${source} Reading the world for fresh data.`;
  return html`${age}${source}`;
}

function lead(payload, read) {
  const realm = (payload.data || {}).realm;
  const failed = failedSources(payload);
  const partial = payload.partial || failed.length
    ? html`<div class="nn-partial" role="status"><strong>Some data is missing.</strong> ${failed.length
        ? html`Did not answer: ${failed.join(", ")}.`
        : "The read did not name the failed source."} Sections without data say not measured.</div>`
    : "";
  const realmLabel = verdictLabel(realm && realm.verdict);
  return html`<div class="card nn-lead" data-tone="${realmLabel ? tone(realm.verdict.tone) : "unknown"}">
    <div class="nn-lead-main">
      <p class="nn-lead-verdict">${realmLabel || "Realm verdict not measured"}</p>
      <p class="nn-age">${dataAge(payload, read)}</p>
    </div>
    <a class="btn btn-secondary nn-server" href="#/now/server">Server details</a>
    ${partial}
  </div>`;
}

function unmeasured(title) {
  return state("unmeasured", title + " not measured", "This section was not measured in the latest read.");
}

function attentionHref(row, links) {
  const to = row.to || {};
  if (to.type === "run") return runHref(to.id);
  if (to.type === "family") return familyHref(to.id, links);
  if (to.type === "member" && present(to.id)) return memberHref(to.id);
  return "";
}

function attentionSection(data, payload, links) {
  const supplied = rows(data.attention);
  if (!supplied) {
    return html`<section class="section" data-section="attention">${sectionHead("01", "Needs attention")}${unmeasured("Attention")}</section>`;
  }
  // The server dedupes by id. Keeping that promise here too means a repeated
  // row can never turn one problem into two on screen.
  const seen = new Set();
  const items = supplied.filter((row) => {
    if (!row || !present(row.id)) return !!row;
    if (seen.has(row.id)) return false;
    seen.add(row.id);
    return true;
  });
  const total = data.attention_total;
  const sources = payload.sources || {};
  const incomplete = ["roster", "runs"].some((name) =>
    (sources[name] || {}).state !== "ok");
  // A source that can name problems did not answer, so a numeric total is
  // only the part that answered, never an exact count (the server may
  // also send null then; both read the same here).
  const aside = present(total) && !incomplete ? plural(total, "problem") : "Total not measured";
  const body = !items.length
    ? state("empty", incomplete ? "No problems in the data that answered" : "Nothing needs attention",
        incomplete ? "A source that can name problems did not answer, so this is not an all clear." : "The latest read names no problems.")
    : html`<div class="nn-list">${items.map((row) => html`<article class="nn-row nn-attention" data-tone="${tone(row.tone)}">
        <div class="nn-row-main">
          <h3>${link(attentionHref(row, links), row.subject || "Unnamed problem")}</h3>
          <p>${row.problem || "Problem not measured"}</p>
          <p class="nn-meta">${joined([
            labelFrom(KIND_LABELS, row.kind) || sentence(String(row.kind || "problem").replace(/_/g, " ")),
            row.guild ? link(guildHref(row.guild, links), row.guild) : "",
            row.family ? link(familyHref(row.family, links), row.family + " family") : "",
            present(row.since) ? "Since " + since(row.since) : html`Start time ${notMeasured()}`,
          ])}</p>
        </div>
      </article>`)}</div>
      ${present(total) && total > items.length
        ? html`<p class="nn-note">Showing ${items.length} of ${incomplete ? "at least " : ""}${plural(total, "problem")}, in the server's order.</p>`
        : ""}`;
  return html`<section class="section" data-section="attention">${sectionHead("01", "Needs attention", aside)}${body}</section>`;
}

function fact(label, shown) {
  return html`<div><dt>${label}</dt><dd>${shown}</dd></div>`;
}

function levels(row) {
  if (!row) return notMeasured();
  return row.min + " to " + row.max + ", median " + row.median;
}

function readiness(row, sourceState) {
  if (!row) {
    // Source state "none" is a fact about the realm, a guild with no
    // approved raid, not a read that failed to measure one.
    return sourceState === "none"
      ? html`<p class="nn-note">No approved raid.</p>`
      : html`<p class="nn-note">Raid readiness ${notMeasured()}.</p>`;
  }
  const placed = present(row.placed) && present(row.seats)
    ? row.placed + " of " + row.seats + " seats placed"
    : html`Placed seats ${notMeasured()}`;
  const blocker = row.top_blocker;
  const milestones = rows(row.milestones) || [];
  return html`<div class="nn-readiness">
    <p><strong>Raid readiness ${value(row.total_percent, (n) => n + "%")}</strong>; ${placed}.</p>
    ${blocker ? html`<p class="nn-note">Top blocker: ${blocker.text || "not measured"}${present(blocker.seats_short) ? " (" + plural(blocker.seats_short, "seat") + " short)" : ""}.</p>` : ""}
    ${milestones.length ? html`<ul class="nn-milestones">${milestones.map((item) => html`<li><span>${item.label || item.key || "Milestone"}</span><span>${item.measured ? value(item.percent, (n) => n + "%") : notMeasured()}</span></li>`)}</ul>` : ""}
  </div>`;
}

function guildSection(data, payload, links) {
  const guilds = rows(data.guilds);
  if (!guilds) {
    return html`<section class="section" data-section="guilds">${sectionHead("02", "Guilds")}${unmeasured("Guilds")}</section>`;
  }
  const states = (((payload.sources || {}).readiness || {}).guilds) || {};
  const body = !guilds.length
    ? state("empty", "No guilds in this read", "The roster answered and named no guilds.")
    : html`<div class="nn-grid">${guilds.map((guild) => html`<article class="card nn-card">
        <h3>${link(guildHref(guild.name, links), guild.name || "Unnamed guild")}</h3>
        <dl class="nn-facts">
          ${fact("Members", value(guild.size))}
          ${fact("Online", value(guild.online))}
          ${fact("At level 60", value(guild.at_60))}
          ${fact("Stuck", value(guild.stuck))}
          ${fact("Ghosts", value(guild.ghosts))}
          ${fact("Live runs", value(guild.active_runs))}
          ${fact("Levels", levels(guild.levels))}
        </dl>
        ${(rows(guild.families) || []).length
          ? html`<p class="nn-meta">Families: ${joined(guild.families.map((key) => link(familyHref(key, links), key)))}</p>`
          : ""}
        ${readiness(guild.readiness, (labelFrom(states, guild.name) || {}).state)}
      </article>`)}</div>`;
  return html`<section class="section" data-section="guilds">${sectionHead("02", "Guilds")}${body}</section>`;
}

function bossLine(row) {
  const done = row.bosses_done;
  const named = row.named_bosses;
  const total = row.bosses_total;
  const missingTotal = present(total) ? "" : html` Boss total ${notMeasured()}.`;
  if (!present(named)) {
    return html`Boss kills ${notMeasured()}. The realm reports ${present(done) ? plural(done, "boss", "bosses") : notMeasured()} down.${missingTotal}`;
  }
  if (row.unverified || done !== named) {
    return html`Boss count not verified: the realm reports ${present(done) ? plural(done, "boss", "bosses") : notMeasured()} down, and named kills show ${named}.${present(total) ? " Boss total " + total + "." : missingTotal}`;
  }
  return html`${named} named ${named === 1 ? "boss" : "bosses"} down${present(total) ? " of " + total : ""}.${missingTotal}`;
}

function party(row) {
  const members = rows(row.party) || [];
  if (!members.length) return html`<p class="nn-note">Party ${notMeasured()}.</p>`;
  return html`<ul class="nn-party">${members.map((person) => html`<li>
    ${person.name ? member({ name: person.name, class: person.class }) : html`<span>Unnamed member</span>`}
    <span class="nn-meta">${joined([
      sentence(person.seat),
      person.class || "",
      present(person.level) ? "Level " + person.level : html`Level ${notMeasured()}`,
    ])}</span>
  </li>`)}</ul>`;
}

function runCard(row, recent, links) {
  return html`<article class="card nn-card nn-run">
    <div class="nn-card-head">
      <h3>${link(runHref(row.id), row.place || "Unnamed place")}</h3>
      ${verdict(row.verdict)}
    </div>
    <p class="nn-meta">${joined([
      row.guild ? link(guildHref(row.guild, links), row.guild) : "",
      row.band ? "Levels " + row.band : "",
      present(row.started_at) ? "Started " + since(row.started_at) : html`Start time ${notMeasured()}`,
      recent
        ? (present(row.ended_at) ? "Ended " + since(row.ended_at) : html`End time ${notMeasured()}`)
        : (present(row.last_boss_at) ? "Last named boss " + since(row.last_boss_at) : ""),
    ])}</p>
    <p>${bossLine(row)}</p>
    <dl class="nn-facts nn-facts-small">
      ${fact("Deaths", value(row.deaths))}
      ${fact("Time inside", present(row.seconds_inside) ? duration(row.seconds_inside) : notMeasured())}
    </dl>
    ${party(row)}
  </article>`;
}

function runsSection(data, recent, links) {
  const list = rows(recent ? data.recent_runs : data.runs);
  const key = recent ? "recent-runs" : "runs";
  const title = recent ? "Recent runs" : "Live runs";
  const idx = recent ? "05" : "03";
  if (!list) {
    return html`<section class="section" data-section="${key}">${sectionHead(idx, title)}${unmeasured(title)}</section>`;
  }
  const body = !list.length
    ? state("empty", recent ? "No recent runs in this read" : "No groups are out now",
        recent ? "The run read answered and named no finished runs." : "The run read answered and named no live groups.")
    : html`<div class="nn-grid">${list.map((row) => runCard(row, recent, links))}</div>`;
  return html`<section class="section" data-section="${key}">${sectionHead(idx, title, plural(list.length, "run"))}${body}</section>`;
}

function familyMember(person) {
  return html`<li class="nn-member">
    <div>${person.name ? member({ name: person.name, class: person.class }) : html`<span>Unnamed member</span>`}
      <span class="nn-meta">${joined([
        present(person.level) ? "Level " + person.level : html`Level ${notMeasured()}`,
        person.class || "",
        person.online ? "Online" : "Offline",
        person.life ? sentence(person.life) : html`Life ${notMeasured()}`,
        person.zone || html`Zone ${notMeasured()}`,
      ])}</span>
    </div>
    ${person.line || person.doing ? html`<p class="nn-note">${person.line || person.doing}</p>` : ""}
  </li>`;
}

function familySection(data, links) {
  const families = rows(data.families);
  if (!families) {
    return html`<section class="section" data-section="families">${sectionHead("04", "Families")}${unmeasured("Families")}</section>`;
  }
  const body = !families.length
    ? state("empty", "No families in this read", "The roster answered and named no families.")
    : html`<div class="nn-grid">${families.map((family) => {
        const members = rows(family.members) || [];
        const size = links.familySizes.get(family.key);
        // The server sums online over the roster rows it holds. That is an
        // exact family count only when it holds every member the shell
        // names; a member it does not hold was not measured, not offline.
        const online = !present(family.online)
          ? html`Online count ${notMeasured()}`
          : size && members.length === size && family.online <= size
            ? family.online + " of " + size + " online"
            : members.length && family.online <= members.length
              ? family.online + " of " + plural(members.length, "measured member") +
                " online" + (size && size !== members.length ? " (" + size + " in family)" : "")
              : family.online + " online";
        return html`<article class="card nn-card">
          <div class="nn-card-head">
            <h3>${link(familyHref(family.key, links), (family.key || "Unnamed") + " family")}</h3>
            ${verdict(family.verdict)}
          </div>
          <p class="nn-meta">${joined([
            family.guild ? link(guildHref(family.guild, links), family.guild) : "",
            online,
            html`Levels ${levels(family.levels)}`,
            present(family.since) ? "Since " + since(family.since) : "",
          ])}</p>
          ${family.blocker ? html`<p class="nn-blocker">${family.blocker}</p>` : ""}
          ${members.length
            ? html`<ul class="nn-members">${members.map(familyMember)}</ul>`
            : html`<p class="nn-note">Members ${notMeasured()}.</p>`}
        </article>`;
      })}</div>`;
  return html`<section class="section" data-section="families">${sectionHead("04", "Families")}${body}</section>`;
}

export default {
  css: ["views/nextnow.css"],
  reads: () => [READ],
  every: 15000,
  title: () => "Now preview",
  render(ctx) {
    const read = ctx.get(READ);
    const head = pageHead("Now preview", "This view's data in one read, with the server's verdicts.");
    const wait = pendingRead(read, 3);
    if (wait) return html`<div class="nextnow">${head}${wait}</div>`;
    const payload = read.data;
    if (readState(read) === "refused" || !payload || typeof payload !== "object" ||
        !payload.data || typeof payload.data !== "object") {
      return html`<div class="nextnow">${head}${state("error", "The preview did not answer",
        html`The latest read carried no Now data. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`)}</div>`;
    }
    const data = payload.data;
    const links = routeNames(data);
    return html`<div class="nextnow">${head}${lead(payload, read)}
      ${attentionSection(data, payload, links)}
      ${guildSection(data, payload, links)}
      ${runsSection(data, false, links)}
      ${familySection(data, links)}
      ${runsSection(data, true, links)}
    </div>`;
  },
};
