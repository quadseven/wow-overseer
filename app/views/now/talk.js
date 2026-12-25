// Talk to order a run: natural-language run order box on the Now page (#4623).
// Posts { section: "talk", text } to POST /api/decree (the existing operator
// order seam) and reads live state from GET /api/v2/run-orders.

import { html } from "../../ui.js";
import { u } from "../../api.js";

const ORDERS_URL = "/api/v2/run-orders";
const DECREE_URL = "/api/decree";
const POLL_MS = 5000;

export const STATE_LABELS = {
  accepted: "Accepted",
  grouping: "Grouping",
  traveling: "Traveling",
  inside: "Inside",
  finished: "Finished",
  failed: "Failed",
};

export function stateTone(state) {
  if (state === "finished") return "ok";
  if (state === "failed") return "bad";
  if (state === "inside") return "live";
  return "active";
}

function escapeHtml(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function renderOrdersHtml(orders) {
  if (!Array.isArray(orders) || !orders.length) return "";
  return orders
    .slice(0, 10)
    .map((o) => {
      const st = String(o.state || "accepted").toLowerCase();
      const label = STATE_LABELS[st] || st;
      const tone = stateTone(st);
      const party = Array.isArray(o.party) ? o.party.join(", ") : "";
      const detail =
        st === "failed" && o.failure_point
          ? `${o.outcome ? o.outcome + ": " : ""}${o.failure_point}`
          : o.detail || "";
      return (
        `<li class="talk-item" data-state="${escapeHtml(st)}" data-tone="${escapeHtml(tone)}">` +
        `<span class="talk-badge" data-tone="${escapeHtml(tone)}">${escapeHtml(label)}</span>` +
        `<span class="talk-main">` +
        `<span class="talk-title">${escapeHtml(o.dungeon || o.keyword || "")} &middot; ${escapeHtml(o.family || "")}'s family</span>` +
        (party ? `<span class="talk-party">${escapeHtml(party)}</span>` : "") +
        (detail ? `<span class="talk-detail">${escapeHtml(detail)}</span>` : "") +
        `</span>` +
        `</li>`
      );
    })
    .join("");
}

export function section() {
  return html`<section class="talk-box" aria-label="Order a run">
<div class="talk-head">
<h2 class="kicker">Order a run</h2>
<span class="talk-hint">One dungeon, one family, optionally up to 5 named extras (10 seats max for UBRS).</span>
</div>
<form class="talk-form" data-talk-order-form>
<input class="talk-input" type="text" name="text" data-talk-input autocomplete="off" maxlength="300" aria-label="Run order" placeholder="run UBRS with Grug's family and Krag, Morn, Tusk, Vex, Zul now">
<button class="talk-submit" type="submit" data-talk-submit>Order run</button>
</form>
<div class="talk-feedback" data-talk-feedback role="status" aria-live="polite"></div>
<ul class="talk-orders" data-talk-orders></ul>
</section>`;
}

let pollTimer = null;

export function mount(main) {
  const form = main && main.querySelector("form[data-talk-order-form]");
  if (!form || form.dataset.talkBound === "1") return;
  form.dataset.talkBound = "1";

  const input = form.querySelector("[data-talk-input]");
  const submit = form.querySelector("[data-talk-submit]");
  const feedback = main.querySelector("[data-talk-feedback]");
  const list = main.querySelector("[data-talk-orders]");

  function setFeedback(text, tone) {
    if (!feedback) return;
    feedback.textContent = text || "";
    if (tone) feedback.setAttribute("data-tone", tone);
    else feedback.removeAttribute("data-tone");
  }

  async function refreshOrders() {
    if (!list || !list.isConnected) {
      if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
      return;
    }
    try {
      const res = await fetch(u(ORDERS_URL), { headers: { Accept: "application/json" } });
      if (!res.ok) return;
      const body = await res.json();
      if (body && Array.isArray(body.orders)) {
        list.innerHTML = renderOrdersHtml(body.orders);
      }
    } catch (_) {
      // Keep the last rendered state on transient poll errors.
    }
  }

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const text = input ? input.value.trim() : "";
    if (!text) {
      setFeedback("Enter a run order, for example: run UBRS with Grug's family.", "bad");
      return;
    }
    if (submit) submit.disabled = true;
    setFeedback("Checking pre-flight and sending order...", "active");
    try {
      const res = await fetch(u(DECREE_URL), {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ section: "talk", text }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        setFeedback(body.error || `Order refused (HTTP ${res.status}).`, "bad");
        return;
      }
      setFeedback(body.says || "Order accepted.", "ok");
      if (input) input.value = "";
      if (body.order && list) {
        const preview = Object.assign({ detail: body.says || "Order accepted." }, body.order);
        list.innerHTML = renderOrdersHtml([preview]);
      }
      await refreshOrders();
    } catch (err) {
      setFeedback("Could not reach the server to place that order.", "bad");
    } finally {
      if (submit) submit.disabled = false;
    }
  });

  if (typeof fetch === "function") {
    refreshOrders();
    if (pollTimer) clearInterval(pollTimer);
    if (typeof setInterval === "function") {
      pollTimer = setInterval(refreshOrders, POLL_MS);
    }
  }
}
