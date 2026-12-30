// Operator actions. Talking to a character, decrees and pointing the Watcher
// queue commands the realm acts on, so they
// live here, apart from the read-only app.
//
// LOCKED UNLESS THE SERVER SAYS OTHERWISE. Nothing on this route draws a form
// until GET /api/v2/operator answers {enabled: true}; while that read is
// loading, failed, or off, the page is the read-only console state and a lock.
//
// WHEN ON, each action is one form with one submit button, and every submit
// asks to be confirmed before anything is sent. The body sent is the one shown
// in the confirmation, captured at that moment. Nothing is drawn as done until
// the server answers, and a refusal is the server's own sentence, printed as
// it arrived: the handlers (map_server.POST_ROUTES) and decree.plan_order hold
// every rule about what an order may be, and this page holds none of them.
//
// /api/frame is the one POST route with no form: it is how the stream agent
// uploads a picture, not something a person does.

import { html, raw, esc, pageHead, readState, sectionHead, cardHead, state, skeletons, plural, notMeasured, ready, formField } from "../ui.js";
import { post, refreshNow } from "../api.js";

// What each action sends. `fixed` is merged into every body; `fields` are the
// inputs, named exactly as the handler reads them. `header` sends one field as
// a request header instead of in the body. tests/test_operator_view.py checks
// every path and name here against map_server.py and decree.py.
const RUN_ORDERS = "/api/v2/run-orders";
const FAMILY = { name: "family", label: "Family", choices: "families", typed: "the family key", hint: "Needed when the realm runs more than one family.", need: "Pick which family this is for." };
export const ACTIONS = {
  job: {
    path: "/api/decree", fixed: { section: "job" }, submit: "Set the family's job",
    fields: [FAMILY, { name: "mode", label: "Job mode", choices: "modes", typed: "a job mode", need: "Pick a job mode." }],
  },
  muster: {
    path: "/api/decree", fixed: { section: "muster" }, submit: "Send to the guild",
    fields: [{ name: "guild", label: "Guild name", typed: "a guild name", need: "Name the guild." },
      { name: "command", label: "Order", kind: "textarea", need: "Type the order." }],
  },
  guildrun: {
    path: "/api/decree", fixed: { section: "guildrun" }, submit: "Form the run",
    fields: [{ name: "guild", label: "Guild name", typed: "a guild name", need: "Name the guild." },
      { name: "keyword", label: "Dungeon keyword", typed: "a dungeon keyword such as scarlet-armory", need: "Type a dungeon keyword." }],
  },
  talk: {
    path: "/api/decree", fixed: { section: "talk" }, submit: "Order the run",
    fields: [{ name: "text", label: "Say it in one sentence", typed: "run UBRS with Grug's family", need: "Type the run, for example: run UBRS with Grug's family." }],
  },
  cap: {
    path: "/api/decree", fixed: { section: "campaign" }, submit: "Set the run cap",
    fields: [FAMILY, { name: "wanted", label: "Runs wanted", kind: "number", hint: "0 stops the campaign outright.", need: "Type how many runs are wanted. 0 stops the campaign." }],
  },
  restart: {
    path: "/api/decree", fixed: { section: "campaign", restart: true }, submit: "Start the count again",
    fields: [FAMILY],
  },
  queue: {
    path: "/api/decree", fixed: { section: "queue" }, submit: "Set the queue",
    fields: [FAMILY, { name: "entries", label: "Dungeons and runs, in order", kind: "textarea", example: "queue", need: "Type the dungeons and runs, in order." }],
  },
  unqueue: {
    path: "/api/decree", fixed: { section: "queue", clear: true }, submit: "Clear the queue",
    fields: [FAMILY],
  },
  aim: {
    path: "/api/decree", fixed: { section: "travel" }, submit: "Send them",
    fields: [{ name: "name", label: "Character", choices: "who", typed: "a character name", need: "Pick who to send." }, { name: "role", label: "Where to", choices: "roles", typed: "a role or a creature entry", need: "Pick where to send them." }],
  },
  standdown: {
    // role "" is travel.NONE: the value that clears the aim.
    path: "/api/decree", fixed: { section: "travel", role: "" }, submit: "Stand them down",
    fields: [{ name: "name", label: "Character", choices: "who", typed: "a character name", need: "Pick who to stand down." }],
  },
  chat: {
    path: "/api/chat", submit: "Send",
    fields: [{ name: "name", label: "Character", choices: "who", typed: "a character name", need: "Pick who to talk to." }, { name: "text", label: "What to say", kind: "textarea", need: "Type what to say." }],
  },
  priorities: {
    // The whole ranking, highest first. decree.py holds it to a full
    // permutation of the fixed list (priorities.validate) and refuses
    // anything else; this page only reorders what the read gave it.
    path: "/api/decree", fixed: { section: "priorities" }, submit: "Save this order",
    fields: [{ name: "order", label: "Highest first", kind: "ranked", need: "The saved order is not read yet." }],
  },
  unrank: {
    path: "/api/decree", fixed: { section: "priorities", reset: true }, submit: "Reset to default",
    fields: [],
  },
  will: {
    // The will is the chat route once per character, oldest first, in the
    // order /api/decree's will.audience gives. decree.py refuses section
    // "will" on its own route for exactly this reason. `section` here is
    // not sent (it is not in `fixed`); it names the console card whose
    // can_send this form honours.
    path: "/api/chat", fanout: true, section: "will", submit: "Let the family overhear it",
    fields: [{ name: "text", label: "The decree", kind: "textarea", need: "Type the decree." }],
  },
  director: {
    path: "/api/director", submit: "Point the Watcher",
    fields: [
      { name: "watch", label: "Order", example: "usage", need: "Type the Watcher's order." },
      { name: "token", label: "Director token", kind: "password", header: "X-Director-Token", need: "Type the director token." },
    ],
  },
};

// Per action: the drafted values, where it is in send -> confirm -> answer,
// and the body captured when it was confirmed. Kept here, not in the DOM,
// because every poll redraws the page.
const forms = {};
function form(id) {
  if (!forms[id]) {
    const draft = {};
    ACTIONS[id].fields.forEach((f) => { draft[f.name] = f.initial || ""; });
    forms[id] = { draft, phase: "idle", body: null, headers: null, answer: null, invalid: null, invalidField: null, touched: false, sentCount: 0, rankAnnouncement: "" };
  }
  return forms[id];
}

let lastCtx = null;
let lastOn = false;
let bound = false;
let dragging = null;

// ---- what the forms are given to choose from ------------------------------------

function choices(key, dec) {
  const d = dec || {};
  if (key === "families") return (d.families || []).map((f) => ({ value: f.key, label: f.label || f.key }));
  if (key === "modes") return ((d.job && d.job.chips) || []).map((c) => ({ value: c.mode, label: c.sendable ? c.mode : c.mode + " (not built)" }));
  if (key === "who") return ((d.travel && d.travel.who) || []).map((n) => ({ value: n, label: n }));
  if (key === "roles") return ((d.travel && d.travel.chips) || []).map((c) => ({ value: c.role, label: c.role }));
  return [];
}

function example(key, dec, dir) {
  if (key === "queue") return (dec && dec.queue && dec.queue.example) || "";
  if (key === "usage") return (dir && dir.usage) || "";
  return "";
}

// ---- the console's word on whether a card may be sent ------------------------------
//
// The decree read carries per-section can_send, why_not and instead
// (decree.py). A section that cannot be sent renders its form disabled
// with the read's own sentences where the submit was: the page never
// decides this for itself, and a section the read does not mention, or
// one whose can_send is not false, is left as it was.

function sectionOf(id, dec) {
  const a = ACTIONS[id];
  const key = (a.fixed && a.fixed.section) || a.section || "";
  if (!key) return null;
  return ((dec && dec.sections) || []).find((x) => x.key === key) || null;
}

function blockedOf(id, dec) {
  const s = sectionOf(id, dec);
  return !!(s && s.can_send === false);
}

function blockedBlock(id, dec) {
  const s = sectionOf(id, dec) || {};
  const tag = (dec && dec.refusal_tag) || "This cannot be sent from here";
  return html`<div class="op-blocked" role="note"><p class="t">${tag}</p>${s.why_not ? html`<p>${s.why_not}</p>` : ""}${s.instead ? html`<p>${s.instead}</p>` : ""}</div>`;
}

// ---- the family's priorities (decree.py's priorities card, #1559) ----------------

// The saved order, as the console read gives it, or [] before it answers.
function savedOrder(dec) {
  return ((dec && dec.priorities && dec.priorities.order) || []).slice();
}

function sameSet(a, b) {
  return a.length === b.length && a.every((x) => b.includes(x)) && new Set(a).size === a.length;
}

// What the list shows: the operator's unsaved reorder while it is still a
// ranking of the same priorities, else the saved order.
function shownOrder(id, dec) {
  const saved = savedOrder(dec);
  const draft = form(id).draft.order;
  return Array.isArray(draft) && sameSet(draft, saved) ? draft.slice() : saved;
}

// `pid` moved to `rank` (1 is highest), the rest shifted rather than swapped:
// the same rule as priorities.move.
export function moveTo(order, pid, rank) {
  const rest = order.filter((x) => x !== pid);
  if (rest.length === order.length) return order.slice();
  const at = Math.max(0, Math.min(rest.length, rank - 1));
  rest.splice(at, 0, pid);
  return rest;
}

function entryOf(dec, pid) {
  return ((dec && dec.priorities && dec.priorities.entries) || []).find((e) => e.id === pid) || { id: pid, label: pid, sentence: "" };
}

const GRIP_ICON = raw('<svg class="op-rank-grip" viewBox="0 0 16 16" width="16" height="16" fill="currentColor" aria-hidden="true"><circle cx="5.5" cy="3.5" r="1.25"/><circle cx="10.5" cy="3.5" r="1.25"/><circle cx="5.5" cy="8" r="1.25"/><circle cx="10.5" cy="8" r="1.25"/><circle cx="5.5" cy="12.5" r="1.25"/><circle cx="10.5" cy="12.5" r="1.25"/></svg>');

function rankedListMarkup(id, f, dec) {
  const st = form(id);
  const order = shownOrder(id, dec);
  const locked = st.phase === "confirm" || st.phase === "sending" || blockedOf(id, dec);
  const fid = "op-" + id + "-" + f.name;
  const dis = locked ? raw(" disabled") : "";
  if (!order.length) {
    return html`<span class="unmeasured">The saved order is not read yet. It comes from the decree console read.</span>`;
  }
  const rows = order.map((pid, i) => {
    const e = entryOf(dec, pid);
    const up = locked || i === 0 ? raw(" disabled") : "";
    const down = locked || i === order.length - 1 ? raw(" disabled") : "";
    return html`<li class="op-rank-item" data-op-rank="${id}" data-pid="${pid}"${locked ? "" : raw(' draggable="true"')}><span class="op-rank-n" aria-hidden="true">${i + 1}</span><span class="op-rank-text"><span class="op-rank-label">${e.label}</span><span class="op-rank-sentence">${e.sentence}</span></span><span class="op-rank-moves"><button type="button" class="btn btn-ghost op-rank-btn op-rank-handle" data-op-handle="${id}" data-op-rank="${id}" data-pid="${pid}" aria-label="Reorder ${e.label}, rank ${i + 1} of ${order.length}"${dis}>${GRIP_ICON}</button><button type="button" class="btn btn-ghost op-rank-btn" data-op-move="up" data-op-rank="${id}" data-pid="${pid}" aria-label="Move ${e.label} up"${up}><i class="ph ph-arrow-up" aria-hidden="true"></i></button><button type="button" class="btn btn-ghost op-rank-btn" data-op-move="down" data-op-rank="${id}" data-pid="${pid}" aria-label="Move ${e.label} down"${down}><i class="ph ph-arrow-down" aria-hidden="true"></i></button></span></li>`;
  });
  return html`<ol class="op-rank" id="${fid}-list" aria-labelledby="${fid}-label">${rows}</ol>`;
}

function rankedControl(id, f, dec) {
  const st = form(id);
  const order = shownOrder(id, dec);
  const locked = st.phase === "confirm" || st.phase === "sending" || blockedOf(id, dec);
  const fid = "op-" + id + "-" + f.name;
  const errorId = fid + "-error";
  const hasErr = st.invalidField === f.name && !!st.invalid;
  const dis = locked ? raw(" disabled") : "";
  const changed = order.join(",") !== savedOrder(dec).join(",");
  const list = rankedListMarkup(id, f, dec);
  return html`<div class="op-field form-field"><span class="op-flabel field-label" id="${fid}-label">${f.label}</span><div data-op-ranked-list="${id}">${list}</div><input type="hidden" id="${fid}" name="${f.name}" data-op-field="${id}" data-error-id="${errorId}" value="${order.join(",")}"${dis}><p class="field-error" id="${errorId}" data-field-error="${fid}"${hasErr ? raw(' role="alert"') : raw(" hidden")}>${hasErr ? st.invalid : ""}</p><span class="op-hint"><span class="op-hint-fine">Drag a row, use its arrows, or press Alt with the up or down arrow on a row button.</span></span><span class="op-hint op-unsaved" data-op-unsaved="${id}"${changed ? "" : raw(" hidden")}>${changed ? "Not saved yet. Until it is, the family keeps the saved order." : ""}</span><span class="sr-only" data-op-rank-live="${id}" role="status" aria-live="polite" aria-atomic="true">${st.rankAnnouncement || ""}</span></div>`;
}

function reorder(id, pid, rank) {
  const dec = lastCtx && lastCtx.get("/api/decree").data;
  const st = form(id);
  if (st.phase !== "idle") return;
  if (blockedOf(id, dec)) return;
  st.touched = true;
  if (st.invalidField === "order") { st.invalid = null; st.invalidField = null; }
  const prev = shownOrder(id, dec);
  const prevRank = prev.indexOf(pid) + 1;
  const next = moveTo(prev, pid, rank);
  const nextRank = next.indexOf(pid) + 1;
  const label = entryOf(dec, pid).label;
  st.draft.order = next;
  st.rankAnnouncement = nextRank !== prevRank
    ? label + " moved to rank " + nextRank + " of " + next.length + "."
    : label + " is already at rank " + nextRank + " of " + next.length + ".";
  st.answer = null;
  redrawForm(id);
}

function rankOf(id, pid) {
  const dec = lastCtx && lastCtx.get("/api/decree").data;
  return shownOrder(id, dec).indexOf(pid) + 1;
}

function prioritiesCard(d, agendaRead) {
  const p = (d && d.priorities) || null;
  const a = agendaRead && agendaRead.data;
  const now = a && a.headline
    ? html`<p class="op-pri-now">${a.headline}</p>`
    : agendaRead && agendaRead.error
      ? html`<p class="unmeasured">What the family is doing now did not answer (${agendaRead.error.message || "no answer"}).</p>`
      : html`<p class="unmeasured">What the family is doing now is not read yet.</p>`;
  const said = p ? html`<p class="op-hint">${p.state_says}</p>` : "";
  return html`<div class="card op-card op-pri"><div class="op-pri-side">${cardHead("Doing now", 3, "op-form-title")}${now}<p class="op-hint">${(p && p.takes_effect) || ""}</p>${said}</div><div class="op-pri-main">${formOf("priorities", "Family priorities", sectionDoes(d, "priorities"), d)}${formOf("unrank", "Reset to default", "Puts the default order back through the same save.", d)}</div></div>`;
}

// A select when the console read says what the choices are, a text box when it
// did not answer: the server checks the value either way.
function control(id, f, dec, dir) {
  if (f.kind === "ranked") return rankedControl(id, f, dec);
  const st = form(id);
  const fid = "op-" + id + "-" + f.name;
  const locked = st.phase === "confirm" || st.phase === "sending" || blockedOf(id, dec);
  const val = st.draft[f.name];
  // With no choices to offer, the box says what to type in their place.
  // The Watcher's grammar is too long for a placeholder, so it is a hint.
  const said = f.example ? example(f.example, dec, dir) : "";
  const ph = f.example === "usage" ? "" : said || (f.typed ? "Type " + f.typed : "");
  const hint = f.hint || (f.example === "usage" && said ? "Orders: " + said : "");
  const err = st.invalidField === f.name ? st.invalid : "";
  const opts = f.choices ? choices(f.choices, dec) : [];
  const dis = locked ? raw(" disabled") : "";
  return formField({
    id: fid,
    label: f.label,
    required: true,
    hint,
    error: err,
    cls: "op-field",
    control: ({ attrs }) => {
      if (opts.length) {
        const known = opts.some((o) => o.value === val);
        return html`<select class="input" id="${fid}" name="${f.name}" data-op-field="${id}"${attrs}${dis}>${known ? "" : html`<option value="${val}" selected>${val ? val : "Pick one"}</option>`}${opts.map((o) => html`<option value="${o.value}"${o.value === val ? raw(" selected") : ""}>${o.label}</option>`)}</select>`;
      }
      if (f.kind === "textarea") {
        return html`<textarea class="input op-text" id="${fid}" name="${f.name}" data-op-field="${id}" rows="3"${ph ? raw(' placeholder="' + esc(ph) + '"') : ""}${attrs}${dis}>${val}</textarea>`;
      }
      const type = f.kind === "password" ? "password" : "text";
      const mode = f.kind === "number" ? raw(' inputmode="numeric"') : "";
      const value = f.kind === "password" ? "" : raw(' value="' + esc(val) + '"');
      return html`<input class="input" type="${type}" id="${fid}" name="${f.name}" data-op-field="${id}" autocomplete="off" spellcheck="false"${value}${mode}${ph ? raw(' placeholder="' + esc(ph) + '"') : ""}${attrs}${dis}>`;
    },
  });
}

// ---- the body, and what a person is asked to confirm ------------------------------

// A whole number typed as digits goes as a number; anything else goes as typed
// and the server's refusal says what was wrong with it.
function typed(f, v) {
  if (f.kind === "ranked") return Array.isArray(v) ? v.slice() : String(v == null ? "" : v).split(",").filter(Boolean);
  const s = String(v == null ? "" : v);
  if (f.kind === "number" && /^\s*\d+\s*$/.test(s)) return Number(s);
  return f.kind === "textarea" ? s : s.trim();
}

export function bodyOf(id, draft) {
  const a = ACTIONS[id];
  const body = Object.assign({}, a.fixed || {});
  const headers = {};
  a.fields.forEach((f) => {
    const v = typed(f, draft[f.name]);
    if (f.header) headers[f.header] = String(v);
    else body[f.name] = v;
  });
  return { body, headers };
}

// The first field with nothing in it, or null when the form is complete.
// Every field is required: an empty one is a sentence the server would
// refuse, said here first with the field's own name for what is missing.
// A typed 0 is a value (it stops a campaign), not a blank.
function missingField(id, st) {
  for (const f of ACTIONS[id].fields) {
    const v = typed(f, st.draft[f.name]);
    if (Array.isArray(v) ? v.length === 0 : String(v).trim() === "") return f;
  }
  return null;
}

// ---- what a person is asked to confirm, in plain words ---------------------------
//
// The confirm names the action, not the wire: family labels rather than
// keys, the words being sent in quotes, and nothing the person did not
// type (the fixed fields and the director token are never shown). The five
// destructive actions carry a consequence line and their own verb on the
// button, so they cannot be mistaken for a reversible send.

function familyLabel(dec, key) {
  const f = ((dec && dec.families) || []).find((x) => x.key === key);
  return (f && f.label) || key;
}

function quoted(s) { return '"' + String(s == null ? "" : s) + '"'; }

function confirmSpec(id, st, dec) {
  const b = st.body || {};
  const fam = b.family !== undefined ? familyLabel(dec, b.family) : "";
  switch (id) {
    case "job":
      return { heading: "Set the family's job", lines: [["Family", fam], ["Job mode", b.mode]] };
    case "muster":
      return { heading: "Send to the guild", lines: [["Guild", b.guild], ["Order", quoted(b.command)]] };
    case "guildrun":
      return { heading: "Form the run", lines: [["Guild", b.guild], ["Dungeon", b.keyword]] };
    case "talk":
      return {
        heading: "Order the run", lines: [quoted(b.text)],
        note: "The family drops what it is doing, and the runs waiting in its queue are replaced by this one.",
      };
    case "cap":
      if (Number(b.wanted) === 0) {
        return {
          heading: "Stop the campaign", lines: [["Family", fam], ["Runs wanted", 0]],
          danger: { verb: "Yes, stop the campaign", consequence: "The campaign stops outright. The family runs no more dungeons until the cap is set above 0 again." },
        };
      }
      return { heading: "Set the run cap", lines: [["Family", fam], ["Runs wanted", b.wanted]] };
    case "restart":
      return {
        heading: "Start the count again", lines: [["Family", fam]],
        danger: { verb: "Yes, start the count again", consequence: "Every member's runs done count goes back to the start. The runs themselves are not undone." },
      };
    case "queue":
      return { heading: "Set the queue", lines: [["Family", fam], ["Queue", quoted(b.entries)]] };
    case "unqueue":
      return {
        heading: "Clear the queue", lines: [["Family", fam]],
        danger: { verb: "Yes, clear the queue", consequence: "The waiting dungeons are wiped. A run already going is not stopped." },
      };
    case "aim":
      return { heading: "Send them", lines: [["Character", b.name], ["Where to", b.role]] };
    case "standdown":
      return {
        heading: "Stand them down", lines: [["Character", b.name]],
        danger: { verb: "Yes, stand them down", consequence: "Their errand is cleared outright rather than replaced. Whatever they were walking to is given up." },
      };
    case "chat":
      return { heading: "Send this to " + b.name, lines: [quoted(b.text)] };
    case "priorities": {
      const names = (b.order || []).map((pid, i) => (i + 1) + ". " + entryOf(dec, pid).label).join(", ");
      return { heading: "Save this order", lines: [["Highest first", names]] };
    }
    case "unrank":
      return {
        heading: "Reset the priorities", lines: [],
        danger: { verb: "Yes, reset the priorities", consequence: "The ranking goes back to the default order. The order on screen now is lost." },
      };
    case "will": {
      const who = audience(dec);
      return {
        heading: "Let the family overhear it",
        lines: [quoted(b.text), ["Heard by", who.length + " of them: " + who.join(", ")]],
        note: "It goes to each of them one by one, and a line already sent cannot be unsent.",
      };
    }
    case "director":
      return { heading: "Point the Watcher", lines: [["Order", quoted(b.watch)]] };
    default:
      return { heading: ACTIONS[id].submit, lines: [] };
  }
}

function confirmBlock(id, st, dec) {
  const spec = confirmSpec(id, st, dec);
  const danger = spec.danger || null;
  const lines = spec.lines.length
    ? html`<ul class="op-sent">${spec.lines.map((l) => Array.isArray(l)
      ? html`<li><span class="op-k">${l[0]}</span> ${l[1]}</li>`
      : html`<li>${l}</li>`)}</ul>`
    : "";
  return html`<div class="op-confirm"${danger ? raw(' data-danger="1"') : ""} role="group" aria-labelledby="op-${id}-ask"><p class="t" id="op-${id}-ask">${spec.heading}</p>${lines}${spec.note ? html`<p class="op-hint">${spec.note}</p>` : ""}${danger ? html`<p class="op-consequence">${danger.consequence}</p>` : ""}<div class="row"><button type="button" class="btn ${danger ? "btn-danger" : "btn-primary"}" data-op-confirm="${id}" id="op-${id}-yes"><i class="ph ph-paper-plane-tilt" aria-hidden="true"></i>${danger ? danger.verb : "Yes, send it"}</button><button type="button" class="btn btn-secondary" data-op-cancel="${id}">Cancel</button></div></div>`;
}

function audience(dec) { return (dec && dec.will && dec.will.audience) || []; }

// ---- answers ----------------------------------------------------------------------

function refusalOf(res) {
  if (res.failed) return "The request did not get an answer (" + res.failed + "). It is not known whether it landed; the state on this page is read again.";
  const b = res.body;
  if (b && typeof b.error === "string" && b.error) return b.error;
  return "The server answered HTTP " + res.status + " without a reason.";
}

function successOf(id, res) {
  const b = res.body || {};
  if (id === "chat") {
    const parts = [b.say || ""];
    if (b.command) parts.push("Queued command row " + b.command_id + ": " + b.command + ".");
    if (b.degraded) parts.push("The inner voice did not answer, so this is the plain reply.");
    return { kind: b.present === false ? "neutral" : "ok", text: parts.filter(Boolean).join(" ") || "Sent." };
  }
  if (ACTIONS[id].path === "/api/decree") {
    return { kind: b.ok ? "ok" : "neutral", text: [b.says, b.note].filter(Boolean).join(" ") || "Sent." };
  }
  if (id === "director") {
    const mins = Math.round((Number(b.expires_in) || 0) / 60);
    return { kind: "ok", text: b.spec ? "The Watcher's order is now: " + b.spec + (mins ? ", for " + plural(mins, "minute") + "." : ".") : "The Watcher's order is cleared." };
  }
  return { kind: "ok", text: "The server took it." };
}

function answerBlock(id, st) {
  const a = st.answer;
  if (!a) return "";
  const titleId = "op-" + id + "-answer-title";
  if (a.list) {
    return html`<div class="op-answer" data-kind="list" role="region" aria-labelledby="${titleId}" tabindex="-1"><div class="t" id="${titleId}">Answers, in the order they were asked</div><ul class="op-heard">${a.list.map((r) => html`<li data-ok="${r.ok ? "1" : "0"}"><span class="op-k">${r.name}</span> ${r.text}</li>`)}</ul></div>`;
  }
  const title = a.kind === "refused" ? "Refused" : a.kind === "neutral" ? "Sent, nothing changed" : "Done";
  const icon = a.kind === "refused" ? "ph-warning-octagon" : a.kind === "neutral" ? "ph-info" : "ph-check-circle";
  return html`<div class="op-answer" data-kind="${a.kind}" role="region" aria-labelledby="${titleId}" tabindex="-1"><i class="ph ${icon}" aria-hidden="true"></i><div><div class="t" id="${titleId}">${title}</div><div class="b">${a.text}</div></div></div>`;
}

// ---- one form ------------------------------------------------------------------------

function liveStatusText(id, st, dec) {
  if (st.phase !== "sending") return "";
  if (ACTIONS[id].fanout) {
    const total = audience(dec).length;
    return st.sentCount ? "Sent " + st.sentCount + " of " + total + "." : "Sending to " + total + " of them, one by one.";
  }
  return "Sending. Waiting for the server's answer.";
}

function footerBody(id, st, dec) {
  const a = ACTIONS[id];
  if (blockedOf(id, dec)) {
    return blockedBlock(id, dec);
  }
  if (st.phase === "confirm") {
    return confirmBlock(id, st, dec);
  }
  if (st.phase === "sending") {
    return html`<div class="op-sending"><i class="ph ph-spinner-gap" aria-hidden="true"></i>${liveStatusText(id, st, dec)}</div>`;
  }
  return html`${answerBlock(id, st)}<div class="row"><button type="submit" class="btn btn-primary" id="op-${id}-send">${a.submit}</button></div>`;
}

function formOf(id, title, lede, dec, dir) {
  const st = form(id);
  const a = ACTIONS[id];
  st.title = title; st.lede = lede;
  return html`<form class="op-form" data-op="${id}" data-path="${a.path}" novalidate${st.phase === "sending" ? raw(' aria-busy="true"') : ""}>${cardHead(title, 3, "op-form-title")}${lede ? html`<p class="op-lede">${lede}</p>` : ""}${a.fields.map((f) => control(id, f, dec, dir))}<div class="op-footer" data-op-footer="${id}"><div class="op-footer-body" data-op-footer-body="${id}">${footerBody(id, st, dec)}</div><div class="sr-only" data-op-status="${id}" role="status" aria-live="polite" aria-atomic="true">${liveStatusText(id, st, dec)}</div></div></form>`;
}

// ---- the console state (GET /api/decree) ---------------------------------------------

function sectionDoes(dec, key) {
  const s = ((dec && dec.sections) || []).find((x) => x.key === key);
  return s ? s.does : "";
}

function consoleState(read) {
  const wait = read.data === undefined
    ? (read.error
      ? html`<div class="state" data-kind="error" role="alert"><i class="ph ph-warning-octagon" aria-hidden="true"></i><div><div class="t">The decree console did not answer</div><div class="b">GET /api/decree failed (${read.error.message || "no answer"}). On a busy realm this read is slow and can time out, so the current job, run counts and queues are not known. The forms still send: the server checks every order itself. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button></div></div></div>`
      : html`<div class="op-loading" role="status">${skeletons(1)}<span class="muted">Reading the decree console. This read can take a while.</span></div>`)
    : null;
  if (wait) return wait;
  const d = read.data;
  const fams = d.families || [];
  const stale = read.error ? state("stale", "Showing the last answer", "The decree read failed; this is from earlier.") : "";
  const famRows = fams.length
    ? fams.map((f) => html`<div class="op-fam"><div class="op-fam-name">${f.label || f.key}</div><ul class="op-lines"><li><span class="op-k">Job</span> ${(f.job && f.job.line) || html`<span class="unmeasured">not measured</span>`}${f.job && f.job.split_line ? html` <span class="muted">(${f.job.split_line})</span>` : ""}</li>${f.job && f.job.members_line ? html`<li><span class="op-k">Each member</span> ${f.job.members_line}</li>` : ""}${f.job && f.job.link && f.job.link.line ? html`<li><span class="op-k">Linked</span> ${f.job.link.line}</li>` : ""}<li><span class="op-k">Campaign</span> ${(f.campaign && f.campaign.line) || html`<span class="unmeasured">not measured</span>`}${f.campaign && f.campaign.means ? " " + f.campaign.means : ""}${f.campaign && f.campaign.warning ? html` <span class="op-warn">${f.campaign.warning}</span>` : ""}</li><li><span class="op-k">Queue</span> ${(f.queue && f.queue.line) || html`<span class="unmeasured">not measured</span>`}</li></ul></div>`)
    : html`<p class="muted">${(d.job && d.job.line) || "No family is on the roster."}</p>`;
  const travel = d.travel && d.travel.line ? html`<div class="op-fam"><div class="op-fam-name">Travel</div><p class="muted">${d.travel.line}</p></div>` : "";
  const orders = (d.orders || []).slice(0, 4);
  const recent = orders.length
    ? html`<div class="op-fam"><div class="op-fam-name">Recent orders</div><ul class="op-lines">${orders.map((o) => html`<li data-tone="${o.tone || ""}">${o.verdict}${o.ago ? html` <span class="muted">${o.ago}</span>` : ""}</li>`)}</ul></div>`
    : "";
  return html`${stale}<div class="card op-console">${famRows}${travel}${recent}</div>`;
}

// ---- the runs ordered in a sentence (GET /api/v2/run-orders, #4623) -------------------
//
// The server says where each order stands and why it ended; this only draws it.

const RUN_STATES = { accepted: "Accepted", grouping: "Grouping", traveling: "Traveling", inside: "Inside", finished: "Finished", failed: "Failed" };

function orderedRuns(read) {
  if (!read || read.data === undefined) {
    return read && read.error ? html`<p class="op-hint">The ordered runs could not be read.</p>` : "";
  }
  const orders = (read.data.orders || []).slice(0, 5);
  if (!orders.length) return "";
  return html`<ul class="op-lines">${orders.map((o) => html`<li data-run-state="${o.state}"><span class="op-k">${RUN_STATES[o.state] || o.state}</span> ${o.dungeon}, ${o.family}'s family. <span class="muted">${o.detail}</span></li>`)}</ul>`;
}

// ---- the Watcher (GET /api/director) ------------------------------------------------

function watcherState(read) {
  if (read.data === undefined) {
    return read.error
      ? state("error", "The Watcher's state did not answer", "GET /api/director failed (" + (read.error.message || "no answer") + "). Its current order is not known.")
      : skeletons(1);
  }
  const d = read.data;
  const off = d.enabled ? "" : html`<p class="op-warn">This server has no director token set, so it refuses every order.</p>`;
  const now = d.active
    ? html`Watching <strong>${d.spec}</strong>${d.target ? html` (${d.target})` : ""}, for ${plural(Math.max(1, Math.round((d.expires_in || 0) / 60)), "more minute")}.`
    : "No order. The Watcher is idle.";
  return html`<div class="card op-console"><p>${d.watcher || "The Watcher"}: ${now}</p>${d.note ? html`<p class="muted">${d.note}</p>` : ""}${off}</div>`;
}

// ---- the page ---------------------------------------------------------------------------

function lockCard(op) {
  if (op.data === undefined && !op.error) return skeletons(1);
  if (op.data === undefined) {
    return html`<div class="card op-lock">${cardHead(html`<i class="ph ph-lock-simple" aria-hidden="true"></i>Off on this deployment`, 2, "op-lock-title")}<span class="muted">The operator setting could not be read, so the controls stay locked. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button></span></div>`;
  }
  return html`<div class="card op-lock">${cardHead(html`<i class="ph ph-lock-simple" aria-hidden="true"></i>Off on this deployment`, 2, "op-lock-title")}<span class="muted">Talking to a character, decrees, starting and stopping streams, and pointing the Watcher all queue commands the realm acts on. The rest of this app is read-only. These live on this separate route, which only works when the operator setting is turned on on the server.</span></div>`;
}

const LOCKED_CARDS = [
  { key: "job", title: "Standing job", send: "Set the family's job" },
  { key: "muster", title: "Guild muster", send: "Send to the guild" },
  { key: "campaign", title: "Campaign counter", send: "Set the run cap" },
  { key: "queue", title: "Dungeon queue", send: "Set the queue" },
];

function joinParts(parts, sep) {
  const out = [];
  parts.forEach((p, i) => {
    if (i) out.push(sep);
    out.push(p);
  });
  return out;
}

function decreeSummaryPart(dec) {
  if (!ready(dec)) return html`Decree console ${notMeasured()}`;
  const fams = dec.data.families || [];
  if (!fams.length) return (dec.data.job && dec.data.job.line) || "No family on the roster";
  const withJob = fams.filter((f) => f.job && (f.job.standing || (f.job.line && !/no standing job|not set|none/i.test(f.job.line)))).length;
  const anyJobLine = fams.some((f) => f.job && (f.job.standing || f.job.line));
  const withCampaign = fams.filter((f) => f.campaign && (f.campaign.wanted > 0 || (f.campaign.line && !/no campaign|stopped|0 of 0|not set/i.test(f.campaign.line)))).length;
  const anyCampaignLine = fams.some((f) => f.campaign && f.campaign.line);
  const withQueue = fams.filter((f) => f.queue && ((Array.isArray(f.queue.entries) && f.queue.entries.length > 0) || (f.queue.line && !/nothing is queued|empty|no queue/i.test(f.queue.line)))).length;
  const anyQueueLine = fams.some((f) => f.queue && f.queue.line);
  const details = [
    anyJobLine ? (withJob ? plural(withJob, "standing job") : "no standing jobs") : html`jobs ${notMeasured()}`,
    anyCampaignLine ? (withCampaign ? plural(withCampaign, "active campaign") : "no active campaigns") : html`campaigns ${notMeasured()}`,
    anyQueueLine ? (withQueue ? plural(withQueue, "active queue") : "no queued dungeons") : html`queues ${notMeasured()}`,
  ];
  return html`${plural(fams.length, "family", "families")}: ${joinParts(details, ", ")}`;
}

function watcherSummaryPart(dirRead) {
  if (!ready(dirRead)) return html`Watcher ${notMeasured()}`;
  const d = dirRead.data;
  const name = d.watcher || "Watcher";
  if (d.active) return name + " watching " + d.spec + (d.target ? " (" + d.target + ")" : "");
  return name + " idle";
}

function operatorSummary(on, dec, dirRead, agendaRead) {
  if (!on) {
    const st = readState(dec);
    return {
      summary: html`${decreeSummaryPart(dec)}.`,
      tone: st === "failed" || st === "refused" ? "bad" : "",
    };
  }
  const agendaPart = ready(agendaRead) && agendaRead.data.headline
    ? String(agendaRead.data.headline).replace(/\.$/, "")
    : html`Agenda ${notMeasured()}`;
  const states = [readState(agendaRead), readState(dec), readState(dirRead)];
  const anyFailed = states.some((s) => s === "failed" || s === "refused");
  const allReady = states.every((s) => s === "ready");
  const tone = anyFailed ? (states.every((s) => s !== "ready") ? "bad" : "warn") : allReady ? "ok" : "";
  return {
    summary: html`${joinParts([agendaPart, decreeSummaryPart(dec), watcherSummaryPart(dirRead)], ". ")}.`,
    tone,
  };
}

function lockedView(op, dec) {
  const wait = dec.data === undefined ? consoleState(dec) : null;
  const d = dec.data || {};
  const cards = wait || html`<div class="grid">${LOCKED_CARDS.map((c) => {
    const lines = (d.families || []).map((f) => f[c.key] && f[c.key].line).filter(Boolean);
    return html`<div class="card op-locked-card">${cardHead(c.title, 2)}${lines.length ? lines.map((l) => html`<span class="muted">${l}</span>`) : html`<span class="unmeasured">Current state not measured</span>`}<span class="op-hint">${sectionDoes(d, c.key)}</span><button type="button" class="btn btn-primary" disabled><i class="ph ph-lock-simple" aria-hidden="true"></i>${c.send}</button></div>`;
  })}</div>`;
  const aside = op.data === undefined && !op.error ? "" : "Read-only";
  return html`${pageHead({ title: "Operator actions", aside, ...operatorSummary(false, dec) })}${lockCard(op)}${dec.error && dec.data ? state("stale", "Showing the last answer", "The decree read failed; the cards below are from earlier.") : ""}${cards}`;
}

function onView(dec, dirRead, agendaRead, runsRead) {
  const d = dec.data;
  const dir = dirRead.data;
  const willReady = audience(d).length > 0;
  // Sections run in the order a phone reaches for them: Talk and Travel
  // first, the decree console behind them, the Watcher last.
  return html`${pageHead({ title: "Operator actions", aside: "Controls enabled", ...operatorSummary(true, dec, dirRead, agendaRead) })}
<div class="card op-lock">${cardHead(html`<i class="ph ph-lock-simple-open" aria-hidden="true"></i>On for this deployment`, 2, "op-lock-title")}<span class="muted">The operator setting is on, so these controls send orders to the realm. Every action asks you to confirm before it sends. The server checks each order and its answer is shown as it was given.</span></div>
<section class="op-sec" aria-labelledby="op-h-talk">${sectionHead("01", "Talk to a character", null, { id: "op-h-talk" })}<div class="op-grid"><div class="card op-card">${formOf("chat", "One character", "Your words are kept even if the character does not answer.", d)}</div></div></section>
<section class="op-sec" aria-labelledby="op-h-travel">${sectionHead("02", "Travel", null, { id: "op-h-travel" })}<div class="op-grid"><div class="card op-card">${formOf("aim", "Send them somewhere", (d && d.travel && d.travel.caveat) || sectionDoes(d, "travel"), d)}${formOf("standdown", "Stand them down", "", d)}</div></div></section>
<section class="op-sec" aria-labelledby="op-h-decree">${sectionHead("03", "Decree console", null, { id: "op-h-decree" })}${consoleState(dec)}
${prioritiesCard(d, agendaRead)}
<div class="op-grid">
<div class="card op-card">${formOf("job", "Standing job", sectionDoes(d, "job"), d)}</div>
<div class="card op-card">${formOf("muster", "Guild muster", sectionDoes(d, "muster"), d)}</div>
<div class="card op-card">${formOf("guildrun", "Guild finder run", sectionDoes(d, "guildrun"), d)}</div>
<div class="card op-card">${formOf("talk", "Order a run", "One dungeon and one family, and for Upper Blackrock Spire up to five more members by name.", d)}${orderedRuns(runsRead)}</div>
<div class="card op-card">${formOf("cap", "Campaign counter", sectionDoes(d, "campaign"), d)}${formOf("restart", "Start the count again", "Sets the runs done back to the start on every member of the family.", d)}</div>
<div class="card op-card">${formOf("queue", "Dungeon queue", sectionDoes(d, "queue"), d)}${formOf("unqueue", "Clear the queue", "", d)}</div>
<div class="card op-card">${willReady ? formOf("will", "Speak to the family", "Every one of them hears it and answers in their own words, oldest first.", d) : html`${cardHead("Speak to the family", 3, "op-form-title")}${state("unmeasured", "Waiting for the console", "Who hears the decree comes from the decree console read, which has not answered.")}`}</div>
</div></section>
<section class="op-sec" aria-labelledby="op-h-watcher">${sectionHead("04", "The Watcher", null, { id: "op-h-watcher" })}${watcherState(dirRead)}<div class="op-grid"><div class="card op-card">${formOf("director", "Point the Watcher", "", d, dir)}</div></div></section>
<p class="op-hint op-foot">The stream agent's picture upload (POST /api/frame) is not an operator action and has no form here.</p>`;
}

// ---- sending -------------------------------------------------------------------------

function syncFieldError(inp, errorText, scope) {
  if (!inp || typeof inp.getAttribute !== "function") return;
  const errId = inp.getAttribute("data-error-id");
  const hintId = inp.getAttribute("data-hint-id") || "";
  const hasErr = !!errorText;
  if (typeof inp.setAttribute === "function" && typeof inp.removeAttribute === "function") {
    if (hasErr) inp.setAttribute("aria-invalid", "true");
    else inp.removeAttribute("aria-invalid");
    const describedBy = [hasErr && errId ? errId : "", hintId].filter(Boolean).join(" ");
    if (describedBy) inp.setAttribute("aria-describedby", describedBy);
    else inp.removeAttribute("aria-describedby");
  }
  if (!errId) return;
  const errEl = (scope && typeof scope.querySelector === "function" && scope.querySelector("#" + errId))
    || (typeof document !== "undefined" && typeof document.getElementById === "function" && document.getElementById(errId));
  if (!errEl) return;
  errEl.textContent = hasErr ? errorText : "";
  errEl.hidden = !hasErr;
  if (typeof errEl.setAttribute === "function" && typeof errEl.removeAttribute === "function") {
    if (hasErr) errEl.setAttribute("role", "alert");
    else errEl.removeAttribute("role");
  }
}

function redrawForm(id) {
  const el = document.querySelector('form[data-op="' + id + '"]');
  if (!el || !lastCtx) return;
  const st = form(id);
  const dec = lastCtx.get("/api/decree").data;
  const dir = lastCtx.get("/api/director").data;
  const foot = typeof el.querySelector === "function" ? el.querySelector("[data-op-footer]") : null;
  if (!foot) {
    // Fallback when rendered inside minimal DOM stubs without a persistent footer node.
    const tmp = document.createElement("div");
    // nosemgrep: elder-js-unescaped-html-sink -- formOf builds escaped Safe markup via html()
    tmp.innerHTML = formOf(id, st.title, st.lede, dec, dir).s;
    if (el.parentNode && el.parentNode.replaceChild) el.parentNode.replaceChild(tmp.firstChild, el);
    return;
  }
  // Keep <form> and its fields mounted; patch only field states and the footer.
  if (typeof el.setAttribute === "function" && typeof el.removeAttribute === "function") {
    if (st.phase === "sending") el.setAttribute("aria-busy", "true");
    else el.removeAttribute("aria-busy");
  }
  const locked = st.phase === "confirm" || st.phase === "sending" || blockedOf(id, dec);
  if (typeof el.querySelectorAll === "function") {
    el.querySelectorAll("[data-op-field]").forEach((inp) => {
      inp.disabled = locked;
      const err = st.invalidField === inp.name ? st.invalid : "";
      syncFieldError(inp, err, el);
    });
  }
  const rankedWrap = el.querySelector("[data-op-ranked-list]");
  if (rankedWrap) {
    const rf = ACTIONS[id].fields.find((x) => x.kind === "ranked");
    if (rf) {
      // nosemgrep: elder-js-unescaped-html-sink -- rankedListMarkup builds escaped Safe markup via html()
      rankedWrap.innerHTML = rankedListMarkup(id, rf, dec).s;
      const order = shownOrder(id, dec);
      const hidden = el.querySelector('[data-op-field][name="' + rf.name + '"]');
      if (hidden) hidden.value = order.join(",");
      const unsaved = el.querySelector("[data-op-unsaved]");
      if (unsaved) {
        const changed = order.join(",") !== savedOrder(dec).join(",");
        unsaved.hidden = !changed;
        unsaved.textContent = changed ? "Not saved yet. Until it is, the family keeps the saved order." : "";
      }
      const rankLive = el.querySelector("[data-op-rank-live]");
      if (rankLive) rankLive.textContent = st.rankAnnouncement || "";
    }
  }
  const footBody = foot.querySelector ? foot.querySelector("[data-op-footer-body]") : null;
  if (footBody) {
    // nosemgrep: elder-js-unescaped-html-sink -- footerBody builds escaped Safe markup via html()
    footBody.innerHTML = footerBody(id, st, dec).s;
  }
  const statusEl = foot.querySelector ? foot.querySelector("[data-op-status]") : null;
  if (statusEl) statusEl.textContent = liveStatusText(id, st, dec);
}

function focusIn(id, sel) {
  const formEl = document.querySelector('form[data-op="' + id + '"]');
  const el = formEl && typeof formEl.querySelector === "function"
    ? formEl.querySelector(sel)
    : document.querySelector('form[data-op="' + id + '"] ' + sel);
  if (el) el.focus();
}

async function sendOne(id, st) {
  const res = await post(ACTIONS[id].path, st.body, st.headers);
  if (res.ok) {
    const s = successOf(id, res);
    st.answer = { kind: s.kind, text: s.text };
  } else {
    st.answer = { kind: "refused", text: refusalOf(res) };
  }
}

async function sendFanout(id, st) {
  const list = [];
  for (const name of audience(lastCtx && lastCtx.get("/api/decree").data)) {
    const res = await post(ACTIONS[id].path, Object.assign({ name }, st.body), st.headers);
    list.push({ name, ok: res.ok, text: res.ok ? successOf("chat", res).text : refusalOf(res) });
    // The send is one by one and cannot be hurried; say how far it got.
    st.sentCount = list.length;
    redrawForm(id);
  }
  st.answer = { list };
}

async function confirmed(id) {
  const st = form(id);
  if (st.phase !== "confirm" || !lastOn) return;
  st.phase = "sending";
  st.sentCount = 0;
  redrawForm(id);
  if (ACTIONS[id].fanout) await sendFanout(id, st);
  else await sendOne(id, st);
  // A reset or a save hands the list back to the saved order once the read
  // comes round: the draft was the operator's, the order is now the realm's.
  if (id === "unrank" && st.answer && st.answer.kind !== "refused") form("priorities").draft.order = "";
  st.phase = "idle";
  st.touched = false;
  st.body = null; st.headers = null;
  redrawForm(id);
  focusIn(id, ".op-answer, button[type=submit]");
  // What the realm says now belongs to the reads, not to this answer.
  refreshNow();
}

function bind(main) {
  if (bound) return;
  bound = true;
  const fieldOf = (e) => e.target.closest && e.target.closest("[data-op-field]");
  const keep = (e) => {
    const el = fieldOf(e);
    if (!el) return;
    const st = form(el.getAttribute("data-op-field"));
    st.draft[el.name] = el.value;
    st.touched = true;
    // Typing in the named field answers its reason and clears aria-invalid and
    // the inline field error immediately without rebuilding the input.
    if (st.invalidField === el.name) {
      st.invalid = null;
      st.invalidField = null;
      syncFieldError(el, "", el.form || main);
    }
  };
  main.addEventListener("input", keep);
  main.addEventListener("change", keep);
  main.addEventListener("submit", (e) => {
    const f = e.target.closest && e.target.closest("form[data-op]");
    if (!f) return;
    e.preventDefault();
    const id = f.getAttribute("data-op");
    const st = form(id);
    if (!lastOn || st.phase !== "idle") return;
    if (blockedOf(id, lastCtx && lastCtx.get("/api/decree").data)) return;
    // The ranking sent is the one on screen at this moment.
    if (ACTIONS[id].fields.some((x) => x.kind === "ranked")) {
      st.draft.order = shownOrder(id, lastCtx && lastCtx.get("/api/decree").data);
    }
    const miss = missingField(id, st);
    if (miss) {
      st.invalid = miss.need || "Type " + (miss.typed || "a value") + ".";
      st.invalidField = miss.name;
      st.answer = null;
      redrawForm(id);
      focusIn(id, '[name="' + miss.name + '"]:not([type="hidden"]), button[type="submit"]');
      return;
    }
    st.invalid = null;
    st.invalidField = null;
    const sent = bodyOf(id, st.draft);
    st.body = sent.body; st.headers = sent.headers; st.answer = null;
    st.phase = "confirm";
    redrawForm(id);
    focusIn(id, "[data-op-confirm]");
  });
  main.addEventListener("click", (e) => {
    const mv = e.target.closest && e.target.closest("[data-op-move]");
    if (mv) {
      e.preventDefault();
      const id = mv.getAttribute("data-op-rank");
      const pid = mv.getAttribute("data-pid");
      const step = mv.getAttribute("data-op-move") === "up" ? -1 : 1;
      reorder(id, pid, rankOf(id, pid) + step);
      // Focus follows the row: its same arrow while it can still move that
      // way, else the sibling drag-handle button once it reaches the end.
      const dir = mv.getAttribute("data-op-move");
      focusIn(id, '[data-op-move="' + dir + '"][data-pid="' + pid + '"]:not([disabled])');
      if (!document.activeElement || document.activeElement.getAttribute("data-pid") !== pid) {
        focusIn(id, '[data-op-handle][data-pid="' + pid + '"]:not([disabled])');
      }
      return;
    }
    const yes = e.target.closest && e.target.closest("[data-op-confirm]");
    if (yes) { e.preventDefault(); confirmed(yes.getAttribute("data-op-confirm")); return; }
    const no = e.target.closest && e.target.closest("[data-op-cancel]");
    if (no) {
      e.preventDefault();
      const id = no.getAttribute("data-op-cancel");
      const st = form(id);
      st.phase = "idle"; st.body = null; st.headers = null;
      // The confirm was put down on purpose; the draft stays in the
      // fields, and the poll may draw the page again.
      st.touched = false;
      redrawForm(id);
      focusIn(id, "button[type=submit]");
    }
  });
  // Alt+ArrowUp / Alt+ArrowDown on a priority row button moves it one place
  // and keeps focus on the active control.
  main.addEventListener("keydown", (e) => {
    if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    const btn = e.target.closest && e.target.closest("[data-op-handle], [data-op-move]");
    const li = e.target.closest && e.target.closest("li[data-op-rank]");
    const src = btn || li;
    if (!src) return;
    e.preventDefault();
    const id = src.getAttribute("data-op-rank");
    const pid = src.getAttribute("data-pid");
    reorder(id, pid, rankOf(id, pid) + (e.key === "ArrowUp" ? -1 : 1));
    if (btn) {
      const move = btn.getAttribute("data-op-move");
      if (move) {
        focusIn(id, '[data-op-move="' + move + '"][data-pid="' + pid + '"]:not([disabled])');
        if (!document.activeElement || document.activeElement.getAttribute("data-pid") !== pid) {
          focusIn(id, '[data-op-handle][data-pid="' + pid + '"]:not([disabled])');
        }
        return;
      }
    }
    focusIn(id, '[data-op-handle][data-pid="' + pid + '"]:not([disabled])');
  });
  // Drag a row onto another: it takes that row's place and the rest shift.
  main.addEventListener("dragstart", (e) => {
    const li = e.target.closest && e.target.closest("li[data-op-rank]");
    if (!li) return;
    dragging = { id: li.getAttribute("data-op-rank"), pid: li.getAttribute("data-pid") };
    if (e.dataTransfer) { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", dragging.pid); }
  });
  main.addEventListener("dragover", (e) => {
    const li = e.target.closest && e.target.closest("li[data-op-rank]");
    if (li && dragging) e.preventDefault();
  });
  main.addEventListener("drop", (e) => {
    const li = e.target.closest && e.target.closest("li[data-op-rank]");
    if (!li || !dragging) return;
    e.preventDefault();
    const { id, pid } = dragging;
    dragging = null;
    if (li.getAttribute("data-op-rank") !== id) return;
    reorder(id, pid, rankOf(id, li.getAttribute("data-pid")));
    focusIn(id, '[data-op-handle][data-pid="' + pid + '"]:not([disabled])');
  });
  main.addEventListener("dragend", () => { dragging = null; });
}

// ---- the poll waits for the operator --------------------------------------------
//
// main.js offers a view its own swap, to keep what a plain swap would
// take out of the document. Here what it would take out is the operator:
// a form being typed in, a confirm standing open, a send in flight, a
// priority row mid drag. While any of those is live the swap is claimed
// and the page left exactly as it is, so the 30 second poll never
// redraws over a draft, a focus, a caret or a scroll. The next poll
// whose moment is quiet draws the page whole again.

function editingNow(main) {
  if (!main || typeof main.querySelector !== "function" || !main.querySelector('form[data-op]')) return false;
  if (dragging) return true;
  for (const id of Object.keys(forms)) {
    if (forms[id].phase === "confirm" || forms[id].phase === "sending") return true;
    // An unsent draft is an edit in progress whether or not its field
    // still holds the focus: a tap elsewhere must not cost the typing.
    if (forms[id].touched) return true;
  }
  const ae = typeof document !== "undefined" ? document.activeElement : null;
  if (ae && typeof ae.getAttribute === "function" && ae.getAttribute("data-op-field")
    && typeof main.contains === "function" && main.contains(ae)) return true;
  return false;
}

export default {
  css: ["views/operator.css"],
  reads: (ctx) => {
    const op = ctx.get("/api/v2/operator");
    const on = !!(op.data && op.data.enabled);
    return on ? ["/api/v2/operator", "/api/decree", "/api/director", "/api/agenda", RUN_ORDERS] : ["/api/v2/operator", "/api/decree"];
  },
  every: 30000,
  title: () => "Operator actions",
  swap(main, body) {
    if (editingNow(main)) return true;
    main.innerHTML = body;
    return true;
  },
  render(ctx) {
    lastCtx = ctx;
    const op = ctx.get("/api/v2/operator");
    lastOn = !!(op.data && op.data.enabled);
    const dec = ctx.get("/api/decree");
    if (!lastOn) return lockedView(op, dec);
    return onView(dec, ctx.get("/api/director"), ctx.get("/api/agenda"), ctx.get(RUN_ORDERS));
  },
  after(main) {
    if (!lastOn) return;
    bind(main);
    // A password is never written into the markup; it is put back here.
    main.querySelectorAll('input[type="password"][data-op-field]').forEach((el) => {
      el.value = form(el.getAttribute("data-op-field")).draft[el.name] || "";
    });
  },
};
