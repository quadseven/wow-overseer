// The live tiles on Now: one picture per streamed character, playing the
// broadcast /api/wall names over WHEP (whep.js).
//
// The pictures are built once and moved, never rebuilt. A view redraws its
// markup every time a read answers, and rebuilding a <video> would tear down
// its PeerConnection and re-buffer a stream that was playing fine. So the
// view draws an empty slot (`data-stream="<name>"`) and mount() moves the
// living picture into it. A slot that is still in the next body stays in the
// page across the redraw (keepslots.js), so its picture is not moved at all.
// Leaving Now stops every picture; it never stops a broadcast, which is not
// this page's to stop.
//
// Full screen takes the living picture itself (its video, badge and the
// control that brings it back), so the WHEP stream plays on untouched. While
// it is full screen the picture is held at the foot of <body>: a redraw
// replaces the slot it came from, and a full screen element taken out of the
// document leaves full screen. Leaving full screen moves it back into its slot.

import { html, memberHref, duration, classVar } from "../../ui.js";
import { makePlayer, hasSound } from "./whep.js";
import { darkSampler, darkReason, frameStalled, badgeWord, clientDownText } from "./dark.js";
import { makeReader } from "./chatvoice.js";
import { u } from "../../api.js";
import { familyKeys } from "../../families.js";

const tiles = new Map(); // name -> tile
let heard = null;        // the one tile heard; off on every load (autoplay policy)
let allPaused = false;   // global pause state across all live stream tiles
const RETRY_MS = 20000;

function el(tag, cls) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  return n;
}

function setState(t, state, text) {
  const prev = t.state;
  t.state = state;
  t.pic.dataset.state = state;
  t.badge.lastChild.textContent =
    t.userPaused ? "PAUSED" :
    state === "live" ? badgeWord(state, false, t.client) :
    state === "connecting" ? "CONNECTING" :
    state === "dark" ? "DARK" : "OFF";
  t.offT.textContent =
    state === "connecting" ? "Connecting to the stream" :
    state === "dark" ? "Picture is dark" : "No picture";
  t.offB.textContent = text || "";
  if (state === "live" && !t.userPaused) {
    t.sampler.start();
  } else if (state !== "dark" || t.userPaused) {
    t.sampler.stop();
  }
  if (prev !== state && typeof window !== "undefined" && typeof window.dispatchEvent === "function" && typeof CustomEvent === "function") {
    window.dispatchEvent(new CustomEvent("overseer:streamstate", { detail: { name: t.name, state } }));
  }
}

// requestVideoFrameCallback says when a frame was actually painted, which is
// the frame age the caption shows. Without it, timeupdate is the fallback.
function trackFrames(t) {
  const v = t.video;
  if (typeof v.requestVideoFrameCallback === "function") {
    const loop = () => { t.lastFrame = Date.now(); v.requestVideoFrameCallback(loop); };
    v.requestVideoFrameCallback(loop);
  } else {
    v.addEventListener("timeupdate", () => { t.lastFrame = Date.now(); });
  }
}

function tile(name) {
  let t = tiles.get(name);
  if (t) return t;
  const pic = el("div", "st-pic");
  const video = el("video", "st-video");
  video.muted = true; video.autoplay = true; video.playsInline = true;
  video.setAttribute("muted", ""); video.setAttribute("playsinline", "");
  video.setAttribute("aria-label", name + "'s stream");
  const off = el("div", "st-off");
  const icon = el("i", "ph ph-video-camera-slash");
  icon.setAttribute("aria-hidden", "true");
  const offT = el("span", "st-off-t");
  const offB = el("span", "st-off-b");
  off.append(icon, offT, offB);
  const badge = el("span", "st-badge");
  badge.append(el("span", "st-badge-dot"), el("span"));
  const ctls = el("div", "media-ctl-bar st-ctls");
  ctls.setAttribute("role", "group");
  ctls.setAttribute("aria-label", name + "'s stream controls");
  // Stable ids and data-focus attributes so poll redraws keep focus.
  const pause = el("button", "btn btn-icon st-pause");
  pause.type = "button";
  pause.id = "st-pause-" + name;
  pause.setAttribute("data-focus", "st-pause-" + name);
  pause.append(el("i"));
  const full = el("button", "btn btn-icon st-full");
  full.type = "button";
  full.id = "st-full-" + name;
  full.setAttribute("data-focus", "st-full-" + name);
  full.append(el("i"));
  ctls.append(pause, full);
  pic.append(video, off, badge, ctls);
  const sampler = darkSampler(video, (dark) => {
    if (t.userPaused) return;
    if (dark && (t.state === "live" || t.state === "dark")) setState(t, "dark", darkReason());
    else if (!dark && t.state === "dark") setState(t, "live", "");
  });
  t = { name, pic, video, off, offT, offB, badge, pause, full, sampler, isFull: false, userPaused: allPaused, state: "off", started: false, lastAttempt: 0, lastFrame: 0, url: "", client: null };
  if (t.userPaused) video.autoplay = false;
  pause.addEventListener("click", () => togglePause(t.name));
  full.addEventListener("click", () => toggleFullscreen(t));
  video.addEventListener("webkitendfullscreen", () => leftFullscreen(t));
  pauseLabel(t);
  fullLabel(t);
  t.player = makePlayer(video, (text, kind) => {
    if (kind === "live") setState(t, "live", "");
    else if (kind === "warn") setState(t, "off", text);
    else setState(t, "connecting", text);
  }, () => t.userPaused);
  trackFrames(t);
  setState(t, "off", "");
  tiles.set(name, t);
  return t;
}

// ---- pause: per-tile and global stream pause --------------------------------
function pauseLabel(t) {
  const on = Boolean(t.userPaused);
  t.pause.setAttribute("aria-pressed", String(on));
  t.pause.setAttribute("aria-label", (on ? "Resume " : "Pause ") + t.name + "'s stream");
  t.pause.title = on ? "Resume stream" : "Pause stream";
  t.pause.firstChild.className = on ? "ph-fill ph-play" : "ph-fill ph-pause-circle";
  t.pause.firstChild.setAttribute("aria-hidden", "true");
  if (on) t.pic.dataset.paused = "1";
  else delete t.pic.dataset.paused;
}

function syncPauseAllButtons() {
  if (typeof document === "undefined" || typeof document.querySelectorAll !== "function") return;
  const on = isAllPaused();
  document.querySelectorAll("button[data-pause-all]").forEach((b) => {
    b.setAttribute("aria-pressed", String(on));
    const icon = typeof b.querySelector === "function" ? b.querySelector("i") : null;
    if (icon) icon.className = on ? "ph-fill ph-play-circle" : "ph-fill ph-pause-circle";
    const word = typeof b.querySelector === "function" ? b.querySelector("span") : null;
    if (word) word.textContent = on ? "Resume all streams" : "Pause all streams";
  });
}

function setPaused(t, paused) {
  const on = Boolean(paused);
  t.userPaused = on;
  pauseLabel(t);
  if (on) {
    if (typeof t.video.pause === "function") t.video.pause();
    t.sampler.stop();
    delete t.pic.dataset.stalled;
  } else {
    if (t.state === "live") {
      t.lastFrame = Date.now();
      t.sampler.start();
    }
    if (t.video.srcObject && t.video.paused && typeof t.video.play === "function") {
      t.video.play().catch(() => {});
    }
  }
  applyBadge(t);
  ageTick();
}

export function togglePause(name) {
  const t = tiles.get(name);
  if (!t) return false;
  const next = !t.userPaused;
  if (!next) allPaused = false;
  setPaused(t, next);
  syncPauseAllButtons();
  return next;
}

export function isPaused(name) {
  const t = tiles.get(name);
  return Boolean(t && t.userPaused);
}

export function isAllPaused() {
  if (allPaused) return true;
  if (!tiles.size) return false;
  for (const t of tiles.values()) {
    if (!t.userPaused) return false;
  }
  return true;
}

export function togglePauseAll() {
  const next = !isAllPaused();
  allPaused = next;
  tiles.forEach((t) => setPaused(t, next));
  syncPauseAllButtons();
  return next;
}

// Start (or retry) the picture for `name` at `url`. A tile with no URL is
// not streamed: it says so and connects to nothing.
export function connect(name, url) {
  const t = tile(name);
  if (!url) {
    if (t.started) { t.player.stop(); t.started = false; }
    setState(t, "off", "This character is not streamed.");
    return;
  }
  const now = Date.now();
  if (!t.started || t.url !== url) {
    t.started = true; t.url = url; t.lastAttempt = now;
    t.player.start(name, url);
  } else if (t.state === "off" && now - t.lastAttempt > RETRY_MS) {
    t.lastAttempt = now;
    t.player.stop();
    t.player.start(name, url);
  }
}

// What the card says about `name`'s game client (the wall member's `client`,
// null when unknown). A live tile's badge then says "client disconnected
// since HH:MM" in place of LIVE (dark.js clientDownText). A tile never made
// is left alone.
export function setClient(name, client) {
  const t = tiles.get(name);
  if (!t) return;
  t.client = client || null;
  applyBadge(t);
}

// Let a picture go: its connection stops and it reads as off. A tile never
// made is left alone. The broadcast itself is not this page's to stop.
export function disconnect(name) {
  const t = tiles.get(name);
  if (!t || (!t.started && t.state === "off")) return;
  t.player.stop();
  t.started = false;
  setState(t, "off", "");
}

// Let go of every picture not named in `names`: its connection stops, it
// leaves the page and it is forgotten. A family that left the wall has no
// slot any more, and its picture would otherwise play on unseen for as long
// as Now is open.
export function keepOnly(names) {
  const want = new Set(names);
  Array.from(tiles.keys()).forEach((name) => {
    if (want.has(name)) return;
    const t = tiles.get(name);
    if (t.isFull && fullscreenElement(document) === t.pic) exitFullscreen(document);
    t.isFull = false;
    t.player.stop();
    t.started = false;
    setState(t, "off", "");
    t.pic.remove();
    if (heard === name) heard = null;
    tiles.delete(name);
  });
}

// The names of the pictures held, for a test to count.
export function held() {
  return Array.from(tiles.keys());
}

// The picture state of `name` ("live", "connecting", "dark", "off").
export function stateOf(name) {
  const t = tiles.get(name);
  return t ? t.state : "off";
}

// Reconnect `name`'s stream immediately (used by the compact stage Retry control).
export function retry(name) {
  const t = tiles.get(name);
  if (!t || !t.url) return false;
  t.lastAttempt = Date.now();
  t.player.stop();
  t.player.start(t.name, t.url);
  return true;
}

// True when a connect() now would retry a picture that has been off a while.
// A view that skips identical redraws asks, so the retry is not skipped too.
export function retryDue() {
  const now = Date.now();
  for (const t of tiles.values()) {
    if (t.started && t.state === "off" && now - t.lastAttempt > RETRY_MS) return true;
  }
  return false;
}

// Move every living picture into its slot under `root`.
export function mount(root) {
  root.querySelectorAll("[data-stream]").forEach((slot) => {
    // The Watcher's card (_spectate.js) plays its own picture: a wall tile put
    // in its slot would stretch over the whole page.
    if (typeof slot.hasAttribute === "function" && slot.hasAttribute("data-spectate-slot")) return;
    const t = tile(slot.getAttribute("data-stream"));
    if (t.isFull) return;
    if (t.pic.parentElement !== slot) slot.appendChild(t.pic);
    if (!t.userPaused && t.video.srcObject && t.video.paused) t.video.play().catch(() => {});
  });
  applyAudio();
  ageTick();
}

export function stopAll() {
  if (fullscreenElement(document)) exitFullscreen(document);
  if (reader && reader.on()) reader.stop();
  allPaused = false;
  tiles.forEach((t) => {
    t.userPaused = false;
    pauseLabel(t);
    t.player.stop();
    t.started = false;
    setState(t, "off", "");
  });
  heard = null;
}

// ---- full screen ------------------------------------------------------------
// The standard API on the picture where the browser has it (desktop, iPad,
// Android), webkit's prefixed one on older Safari, and on iPhone, where only
// a video may go full screen, the video's own native player. Returns which
// one it asked: "element", "webkit", "video", or "" when there is none.
// `refused` is called if the browser turns the standard request down.
export function enterFullscreen(pic, video, refused) {
  if (typeof pic.requestFullscreen === "function") {
    const p = pic.requestFullscreen();
    if (p && typeof p.catch === "function") p.catch(() => { if (refused) refused(); });
    return "element";
  }
  if (typeof pic.webkitRequestFullscreen === "function") { pic.webkitRequestFullscreen(); return "webkit"; }
  if (typeof video.webkitEnterFullscreen === "function") { video.webkitEnterFullscreen(); return "video"; }
  return "";
}

export function fullscreenElement(doc) {
  return doc.fullscreenElement || doc.webkitFullscreenElement || null;
}

function exitFullscreen(doc) {
  if (typeof doc.exitFullscreen === "function") return doc.exitFullscreen().catch(() => {});
  if (typeof doc.webkitExitFullscreen === "function") doc.webkitExitFullscreen();
  return null;
}

function fullLabel(t) {
  const on = t.isFull;
  t.full.setAttribute("aria-label", (on ? "Exit full screen, " : "Full screen, ") + t.name + "'s stream");
  t.full.title = on ? "Exit full screen" : "Full screen";
  t.full.firstChild.className = on ? "ph ph-corners-in" : "ph ph-corners-out";
  t.full.firstChild.setAttribute("aria-hidden", "true");
  t.pic.classList.toggle("is-full", on);
}

export function toggleFullscreen(t) {
  if (t.isFull && fullscreenElement(document) === t.pic) { exitFullscreen(document); return "exit"; }
  // Held at the foot of <body> first, so no redraw can take it out of the page.
  t.isFull = true;
  document.body.appendChild(t.pic);
  t.full.focus({ preventScroll: true });
  const how = enterFullscreen(t.pic, t.video, () => { if (t.isFull) leftFullscreen(t); });
  if (!how) { leftFullscreen(t); return ""; }
  fullLabel(t);
  if (!t.userPaused && t.video.srcObject && t.video.paused) t.video.play().catch(() => {});
  return how;
}

// Back into its slot (if Now is still on screen) and playing.
function leftFullscreen(t) {
  t.isFull = false;
  fullLabel(t);
  const slot = document.querySelector('[data-stream="' + CSS.escape(t.name) + '"]');
  if (slot) { slot.appendChild(t.pic); t.full.focus({ preventScroll: true }); }
  else t.pic.remove();
  if (!t.userPaused && t.video.srcObject && t.video.paused) t.video.play().catch(() => {});
}

function onFullscreenChange() {
  const now = fullscreenElement(document);
  tiles.forEach((t) => { if (t.isFull && now !== t.pic && !t.video.webkitDisplayingFullscreen) leftFullscreen(t); });
}
document.addEventListener("fullscreenchange", onFullscreenChange);
document.addEventListener("webkitfullscreenchange", onFullscreenChange);

// ---- sound: exactly one tile is ever heard -----------------------------
function applyAudio() {
  tiles.forEach((t) => {
    const on = t.name === heard;
    if (t.video.muted === on) t.video.muted = !on;
    if (on && !t.userPaused && t.video.paused && t.video.srcObject) t.video.play().catch(() => {});
  });
  document.querySelectorAll("[data-hear]").forEach((b) => {
    const name = b.getAttribute("data-hear");
    const on = name === heard;
    b.setAttribute("aria-pressed", String(on));
    const icon = b.querySelector("i");
    if (icon) icon.className = on ? "ph-fill ph-speaker-high" : "ph ph-speaker-slash";
    const word = b.querySelector(".st-hear-l");
    if (word) word.textContent = on ? "Hearing" : "Hear";
    const t = tiles.get(name);
    let say = "";
    if (on && (!t || !t.video.srcObject)) say = "Waiting for " + name + "'s stream.";
    else if (on && !hasSound(t.video)) say = name + "'s stream has no sound yet.";
    const note = document.querySelector('[data-hear-note="' + CSS.escape(name) + '"]');
    if (note && note.textContent !== say) note.textContent = say;
  });
}

// Called from a click, which is what lets the unmute past the autoplay policy.
export function toggleHear(name) {
  heard = heard === name ? null : name;
  applyAudio();
}

// ---- read chat aloud (chatvoice.js) ------------------------------------
// Off on every load, like the sound: only a click starts it, and the voices
// it reads in are the browser's own, so a browser without speechSynthesis
// offers no toggle at all.
let reader = null;

export function canReadAloud() {
  return typeof window.speechSynthesis !== "undefined" && typeof window.SpeechSynthesisUtterance === "function";
}

async function fetchJson(path) {
  const r = await fetch(u(path), { cache: "no-store" });
  if (!r.ok) throw new Error(path + " answered " + r.status);
  return r.json();
}

function heardVideo() {
  const t = heard && tiles.get(heard);
  return t ? t.video : null;
}

export function readingAloud() {
  return Boolean(reader && reader.on());
}

// Called from a click. The empty line spoken inside the click is what lets
// the browsers that want a gesture before any speech read the later lines.
export function toggleReadAloud() {
  if (!canReadAloud()) return false;
  if (!reader) {
    reader = makeReader({
      fetchJson, video: heardVideo,
      families: familyKeys,
      synth: window.speechSynthesis, Utterance: window.SpeechSynthesisUtterance,
      now: Date.now,
      setTimer: (fn, ms) => window.setTimeout(fn, ms), clearTimer: (id) => window.clearTimeout(id),
      warn: (...args) => console.warn(...args),
    });
  }
  if (reader.on()) {
    reader.stop();
    return false;
  }
  window.speechSynthesis.speak(new window.SpeechSynthesisUtterance(""));
  reader.start();
  return true;
}

// ---- frame age ------------------------------------------------------------
function ageText(t) {
  if (!t) return "no frame";
  if (t.userPaused) return "paused";
  if (t.state === "dark") return "picture is dark";
  if (t.state !== "live") return "no frame";
  if (!t.lastFrame) return "frame age not measured";
  const s = Math.max(0, Math.round((Date.now() - t.lastFrame) / 1000));
  return "frame " + s + "s old";
}

// A live tile whose frames have stalled says so on its badge until a frame
// paints again; the state itself stays "live" (the connection is not the
// problem), only the claim on the badge changes.
function applyStall(t) {
  if (t.userPaused) {
    if (t.pic.dataset.stalled === "1") delete t.pic.dataset.stalled;
    applyBadge(t);
    return;
  }
  const stalled = frameStalled(t.state, t.lastFrame, Date.now());
  const marked = t.pic.dataset.stalled === "1";
  if (stalled === marked) return;
  if (stalled) t.pic.dataset.stalled = "1";
  else delete t.pic.dataset.stalled;
  applyBadge(t);
}

// A live tile's badge word from its stall mark and its client (dark.js).
function applyBadge(t) {
  if (t.userPaused) {
    if (t.badge.lastChild.textContent !== "PAUSED") t.badge.lastChild.textContent = "PAUSED";
    return;
  }
  const word = badgeWord(t.state, t.pic.dataset.stalled === "1", t.client)
    ?? (t.state === "connecting" ? "CONNECTING" : t.state === "dark" ? "DARK" : "OFF");
  if (t.badge.lastChild.textContent !== word) t.badge.lastChild.textContent = word;
  if (clientDownText(t.client)) t.pic.dataset.client = "down";
  else delete t.pic.dataset.client;
}

function ageTick() {
  tiles.forEach(applyStall);
  document.querySelectorAll("[data-frame-age]").forEach((n) => {
    const text = ageText(tiles.get(n.getAttribute("data-frame-age")));
    if (n.textContent !== text) n.textContent = text;
  });
}

// A tile can still change while it is started (connecting, live, dark, or off
// and waiting for its retry) or while it is in any state but off: the stage
// Retry restarts a released tile without marking it started. Only a settled,
// unstarted, off tile has nothing for the tick to age, mark or retry.
function hasActiveTile() {
  for (const t of tiles.values()) {
    if (t.started || t.state !== "off") return true;
  }
  return false;
}

window.setInterval(() => {
  if (document.hidden || !hasActiveTile()) return;
  ageTick();
  if (heard !== null) applyAudio();
}, 1000);

// Leaving Now stops the pictures (the broadcasts keep running).
window.addEventListener("hashchange", () => {
  if (!/^#\/now\/?(\?|$)/.test(location.hash)) stopAll();
});

// ---- the caption ----------------------------------------------------------
// The member's frames, each opened as a panel over Now (panel.js), never a
// page of its own: the pictures keep playing. [key, label, icon].
export const ACTIONS = [
  ["bags", "Bags", "ph-backpack"],
  ["bank", "Bank", "ph-vault"],
  ["guildbank", "Guild bank", "ph-bank"],
  ["gear", "Character", "ph-t-shirt"],
  ["social", "Social", "ph-users-three"],
  ["quests", "Quests", "ph-scroll"],
];

function trim(s) { return String(s).replace(/[.\s]+$/, ""); }

function doingLine(now) {
  if (!now || now.known === false || !now.doing) {
    return html`<div class="st-doing"><span class="dim">Doing:</span> <span class="unmeasured">not measured</span></div>`;
  }
  const forText = now.for_s !== null && now.for_s !== undefined ? " (for " + duration(now.for_s) + ")" : "";
  return html`<div class="st-doing"><span class="dim">Doing:</span> ${trim(now.doing)}.${now.waiting ? html` <span class="dim">Waiting for:</span> ${trim(now.waiting)}${forText}.` : ""}</div>`;
}

// One tile: the slot the picture moves into, then the caption. `m` is the
// /api/wall member, `t` its wall tile.
export function tileHtml(m, t) {
  const name = m.name;
  return html`<figure class="st" data-class="${m["class"] || ""}">
<div class="st-slot" data-stream="${name}"></div>
<figcaption class="st-cap">
${capHead(m, t)}
${capHear(name)}
${capActs(name)}
</figcaption></figure>`;
}

function capHead(m, t) {
  const name = m.name;
  const sub = [t && t.standing, t && t.line].filter(Boolean).join(", ");
  return html`<div class="st-head"><a class="st-name" href="${memberHref(name)}" style="color:${classVar(m["class"])}">${name}</a><span class="st-sub">${sub}</span><span class="st-age" data-frame-age="${name}">no frame</span></div>
${doingLine(t && t.now)}`;
}

function capHear(name) {
  return html`<div class="st-bar"><button type="button" class="st-hear" data-hear="${name}" data-focus="${"hear-" + name}" aria-pressed="false"><i class="ph ph-speaker-slash" aria-hidden="true"></i><span class="st-hear-l">Hear</span></button><span class="st-hear-note dim" data-hear-note="${name}" role="status"></span></div>`;
}

function capActs(name) {
  return html`<div class="st-acts" role="group" aria-label="${name + "'s frames"}">${ACTIONS.map(([key, label, icon]) => html`<button type="button" class="st-act" data-panel="${key}" data-name="${name}" data-focus="${"act-" + key + "-" + name}" aria-haspopup="dialog" aria-label="${label + ", " + name}"><i class="${"ph " + icon}" aria-hidden="true"></i><span>${label}</span></button>`)}</div>`;
}

// On a phone the picture is on the stage (stage.js), not in the page. The
// caption comes in two parts so the agenda card can sit between them: the
// name, Doing line and Hear (`hear` false for a family not on stage, whose
// stream is not connected), then the frame buttons.
export function captionTop(m, t, hear) {
  return html`<div class="st-cap st-cap-top" data-class="${m["class"] || ""}">${capHead(m, t)}${hear ? capHear(m.name) : ""}</div>`;
}

export function captionActs(m) {
  return html`<div class="st-cap st-cap-acts">${capActs(m.name)}</div>`;
}

// Bind the Hear buttons and the frame buttons under `root`. A frame button
// calls `openPanel(name, key, button)`: a panel over this page, no navigation.
export function bind(root, openPanel) {
  root.querySelectorAll("[data-hear]").forEach((b) => {
    b.addEventListener("click", () => toggleHear(b.getAttribute("data-hear")));
  });
  root.querySelectorAll("[data-panel]").forEach((b) => {
    b.addEventListener("click", () => openPanel(b.getAttribute("data-name"), b.getAttribute("data-panel"), b));
  });
}
