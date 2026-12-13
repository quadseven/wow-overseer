"""Accessibility tests for shared form/filter primitives and operator forms (#748).

Covers:
- Shared `filterField` primitive in app/ui.js and its adoption in Guild Bank
  (app/views/economy.js), Roster (app/views/members.js), and Member Bags
  (app/views/member.js) with persistent visible <label for="..."> elements.
- Shared `formField` primitive in app/ui.js with aria-required, deterministic
  hint/error IDs, aria-invalid, and aria-describedby.
- Operator form persistent <form> and [data-op-footer] DOM patching across
  validation, live error clearing, confirmation, sending (including fanout),
  cancellation, and focus restoration onto .op-answer[tabindex="-1"].
- Non-nested priority ranker controls: no tabindex/aria-label on <li>, sibling
  drag-handle button, Alt+Arrow keyboard reordering on row buttons with focus
  retention, and mounted role="status" rank announcements.
"""

import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"

NODE = unittest.skipUnless(
    shutil.which("node"), "node is needed to run the app's modules"
)

REALM = {
    "families": [{"key": "Grug", "names": ["Grug"]}, {"key": "Zug", "names": ["Zug"]}],
    "guilds": [
        {"name": "Cave", "family": "Grug"},
        {"name": "Bonkers", "family": "Zug"},
    ],
}

DECREE = {
    "sections": [
        {"key": "job", "does": "Tells every member to switch to this job."},
        {"key": "campaign", "does": "Sets how many runs the family wants."},
    ],
    "job": {
        "line": "Set to quest.",
        "chips": [{"mode": "quest", "sendable": True}],
    },
    "travel": {
        "line": "Nobody is walking anywhere.",
        "who": ["Grug", "Zug"],
        "chips": [{"role": "vendor"}],
    },
    "will": {"audience": ["Grug", "Bork"]},
    "queue": {"example": "ragefire 50"},
    "families": [
        {
            "key": "Grug",
            "label": "Grug's family",
            "job": {"line": "Set to quest."},
            "campaign": {"line": "0 of 5 runs done."},
            "queue": {"line": "nothing is queued."},
        }
    ],
    "orders": [],
    "priorities": {
        "section": "priorities",
        "order": ["alive", "quest", "dungeons"],
        "entries": [
            {"id": "alive", "label": "Stay alive", "sentence": "Keep health up."},
            {"id": "quest", "label": "Questing", "sentence": "Work open quests."},
            {"id": "dungeons", "label": "Dungeons", "sentence": "Run group doors."},
        ],
        "state_says": "Default order.",
        "takes_effect": "Takes effect on the next pass.",
    },
}

DIRECTOR = {
    "watcher": "Watcher",
    "enabled": True,
    "active": False,
    "spec": "",
    "target": "",
    "note": "",
    "expires_in": 0,
    "usage": "watch <character> | off",
}


def run_node(script):
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "app"
        shutil.copytree(APP, root)
        (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        out = subprocess.run(
            [
                shutil.which("node"),
                "--input-type=module",
                "-e",
                script.replace("__APP__", root.as_uri()),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


# Lightweight HTML-parsing DOM for Node so operator.js runs its real
# persistent-DOM patching path (querySelector, querySelectorAll, focus, etc.)
# without replacing <form> nodes.
MINI_DOM = r"""
const VOID = new Set(["input", "img", "br", "hr", "circle", "path"]);

function parseAttrs(raw) {
  const attrs = {};
  const re = /([a-zA-Z0-9_:-]+)(?:\s*=\s*"([^"]*)")?/g;
  let m;
  while ((m = re.exec(raw))) {
    attrs[m[1]] = m[2] === undefined ? "" : m[2]
      .replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'")
      .replace(/&lt;/g, "<")
      .replace(/&gt;/g, ">")
      .replace(/&amp;/g, "&");
  }
  return attrs;
}

class NodeEl {
  constructor(tag, attrs = {}) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.children = [];
    this.parentNode = null;
    this.parentElement = null;
    this._text = "";
    for (const [k, v] of Object.entries(attrs)) this.setAttribute(k, v);
  }
  get id() { return this.attrs.id || ""; }
  set id(v) { this.attrs.id = String(v); }
  get name() { return this.attrs.name || ""; }
  get value() { return this._value !== undefined ? this._value : (this.attrs.value || ""); }
  set value(v) { this._value = String(v); this.attrs.value = String(v); }
  get disabled() { return "disabled" in this.attrs; }
  set disabled(v) { if (v) this.attrs.disabled = ""; else delete this.attrs.disabled; }
  get hidden() { return "hidden" in this.attrs; }
  set hidden(v) { if (v) this.attrs.hidden = ""; else delete this.attrs.hidden; }
  get textContent() {
    if (!this.children.length) return this._text;
    return this._text + this.children.map((c) => c.textContent).join("");
  }
  set textContent(v) {
    this.children = [];
    this._text = String(v);
  }
  get form() { return this.closest("form"); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; }
  appendChild(child) {
    child.parentNode = this;
    child.parentElement = this;
    this.children.push(child);
    return child;
  }
  replaceChild(next, prev) {
    const idx = this.children.indexOf(prev);
    if (idx >= 0) {
      next.parentNode = this;
      next.parentElement = this;
      this.children[idx] = next;
    }
    return prev;
  }
  contains(node) {
    let cur = node;
    while (cur) { if (cur === this) return true; cur = cur.parentNode; }
    return false;
  }
  set innerHTML(markup) {
    this.children = [];
    this._text = "";
    const parsed = parseHtml(String(markup));
    for (const c of parsed) this.appendChild(c);
  }
  focus() {
    globalThis.document.activeElement = this;
  }
  matches(selector) {
    return selector.split(",").map((s) => s.trim()).some((part) => matchCompound(this, part));
  }
  closest(selector) {
    let cur = this;
    while (cur) {
      if (cur.matches(selector)) return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  querySelectorAll(selector) {
    const out = [];
    const parts = selector.split(",").map((s) => s.trim());
    const walk = (node) => {
      for (const c of node.children) {
        if (parts.some((p) => matchDescendant(c, p, this))) out.push(c);
        walk(c);
      }
    };
    walk(this);
    return out;
  }
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
}

function matchSimple(el, sel) {
  let rest = sel.trim();
  if (!rest) return false;
  const tagM = rest.match(/^[a-zA-Z0-9-]+/);
  if (tagM) {
    if (el.tagName !== tagM[0].toUpperCase()) return false;
    rest = rest.slice(tagM[0].length);
  }
  while (rest.length) {
    if (rest.startsWith(":not(")) {
      let depth = 0, i = 4;
      for (; i < rest.length; i++) {
        if (rest[i] === "(") depth++;
        else if (rest[i] === ")") { depth--; if (depth === 0) break; }
      }
      const inner = rest.slice(5, i);
      if (matchSimple(el, inner)) return false;
      rest = rest.slice(i + 1);
    } else if (rest.startsWith("#")) {
      const m = rest.match(/^#([a-zA-Z0-9_-]+)/);
      if (!m || el.id !== m[1]) return false;
      rest = rest.slice(m[0].length);
    } else if (rest.startsWith(".")) {
      const m = rest.match(/^\.([a-zA-Z0-9_-]+)/);
      const classes = (el.attrs.class || "").split(/\s+/).filter(Boolean);
      if (!m || !classes.includes(m[1])) return false;
      rest = rest.slice(m[0].length);
    } else if (rest.startsWith("[")) {
      const m = rest.match(/^\[([a-zA-Z0-9_-]+)(?:=(?:"([^"]*)"|([^\]]*)))?\]/);
      if (!m) return false;
      const [, k, qv, uv] = m;
      if (!el.hasAttribute(k)) return false;
      const val = qv !== undefined ? qv : uv;
      if (val !== undefined && el.getAttribute(k) !== val) return false;
      rest = rest.slice(m[0].length);
    } else {
      return false;
    }
  }
  return true;
}

function matchCompound(el, sel) {
  const segs = sel.trim().split(/\s+/);
  if (!matchSimple(el, segs[segs.length - 1])) return false;
  let cur = el.parentNode;
  for (let i = segs.length - 2; i >= 0; i--) {
    while (cur && !matchSimple(cur, segs[i])) cur = cur.parentNode;
    if (!cur) return false;
    cur = cur.parentNode;
  }
  return true;
}

function matchDescendant(el, sel, scope) {
  const segs = sel.trim().split(/\s+/);
  if (!matchSimple(el, segs[segs.length - 1])) return false;
  let cur = el.parentNode;
  for (let i = segs.length - 2; i >= 0; i--) {
    while (cur && cur !== scope && !matchSimple(cur, segs[i])) cur = cur.parentNode;
    if (!cur || cur === scope) return false;
    cur = cur.parentNode;
  }
  return true;
}

function parseHtml(markup) {
  const root = new NodeEl("root");
  const stack = [root];
  const re = /<(\/?)([a-zA-Z0-9-]+)([^>]*)>|([^<]+)/g;
  let m;
  while ((m = re.exec(markup))) {
    const top = stack[stack.length - 1];
    if (m[4] !== undefined) {
      const text = m[4]
        .replace(/&quot;/g, '"')
        .replace(/&#39;/g, "'")
        .replace(/&lt;/g, "<")
        .replace(/&gt;/g, ">")
        .replace(/&amp;/g, "&");
      if (top.tagName === "TEXTAREA") top._value = (top._value || "") + text;
      else top._text += text;
    } else if (m[1]) {
      const closeTag = m[2].toUpperCase();
      for (let i = stack.length - 1; i >= 1; i--) {
        if (stack[i].tagName === closeTag) { stack.length = i; break; }
      }
    } else {
      const tag = m[2].toLowerCase();
      const rawAttrs = m[3] || "";
      const selfClose = rawAttrs.trim().endsWith("/") || VOID.has(tag);
      const el = new NodeEl(tag, parseAttrs(rawAttrs.replace(/\/$/, "")));
      top.appendChild(el);
      if (!selfClose) stack.push(el);
    }
  }
  return root.children;
}
"""


@NODE
class SharedFilterFieldPrimitive(unittest.TestCase):
    def test_filter_field_renders_persistent_visible_label_above_search_input(self):
        got = run_node(
            """
            const UI = await import("__APP__/ui.js");
            const out = UI.filterField({
              id: "demo-filter",
              label: "Filter items",
              value: "Linen",
              placeholder: "Filter by item name",
              icon: "ph ph-funnel",
              cls: "custom-filter",
              attrs: { "data-demo-q": true, autocomplete: "off" },
            }).s;
            console.log(JSON.stringify(out));
            """
        )
        self.assertIn('class="filter-field custom-filter"', got)
        self.assertIn(
            '<label class="field-label" for="demo-filter">Filter items</label>', got
        )
        self.assertIn('id="demo-filter"', got)
        self.assertIn('type="search"', got)
        self.assertIn('value="Linen"', got)
        self.assertIn('placeholder="Filter by item name"', got)
        self.assertIn("data-demo-q", got)
        self.assertIn('autocomplete="off"', got)
        self.assertLess(got.index("<label"), got.index("<input"))

    def test_guild_bank_roster_and_member_bags_adopt_filter_field(self):
        got = run_node(
            f"""
            globalThis.window = {{ setTimeout: (f) => f(), addEventListener() {{}}, matchMedia: () => ({{ matches: false }}) }};
            globalThis.location = {{ hash: "#/members?q=Warrior" }};
            globalThis.history = {{ replaceState() {{}} }};
            globalThis.document = {{ querySelector: () => null, addEventListener() {{}} }};
            (await import("__APP__/families.js")).learn({json.dumps(REALM)});
            const Eco = (await import("__APP__/views/economy.js")).default;
            const Members = (await import("__APP__/views/members.js")).default;
            const Member = (await import("__APP__/views/member.js")).default;

            const bankReads = {{
              "/api/client/guildbank?name=Grug": {{
                guild: "Cave",
                money: {{ gold: 1, silver: 0, copper: 0 }},
                tabs: [{{ tab: 0, name: "Cloth", used: 1, total: 98, cells: [{{ entry: 2589, name: "Linen Cloth", quality: 1, icon: "x", count: 20 }}] }}],
              }},
            }};
            const ecoHtml = Eco.render({{
              view: "economy", section: "economy", params: {{ tab: "bank" }}, query: {{}}, hash: "#/economy/bank", isPhone: false,
              get: (p) => (p in bankReads ? {{ data: bankReads[p], at: 1, error: null }} : {{ data: undefined, at: 0, error: null }}),
            }}).s;

            const rosterReads = {{
              "/api/v2/roster": {{ checked_at: 1000, basis: "", members: [{{ name: "Grug", level: 60, class: "Warrior", guild: "Cave", zone: "Stormwind", online: true, life: "alive", stuck: false, step: "questing" }}] }},
              "/api/guildgear": {{ guilds: [] }},
            }};
            const membersHtml = Members.render({{
              view: "members", section: "members", params: {{}}, query: {{ q: "Warrior" }}, hash: "#/members?q=Warrior", isPhone: false,
              get: (p) => (p in rosterReads ? {{ data: rosterReads[p], at: 1, error: null }} : {{ data: undefined, at: 0, error: null }}),
            }}).s;

            globalThis.location.hash = "#/m/Grug/bags?bagq=Potion";
            const bagReads = {{
              "/api/v2/roster": rosterReads["/api/v2/roster"],
              "/api/client/bags?name=Grug": {{ used: 1, total: 16, money: {{ gold: 1, silver: 0, copper: 0 }}, containers: [{{ name: "Backpack", cells: [{{ entry: 118, name: "Minor Healing Potion", quality: 1, icon: "x", count: 5 }}] }}] }},
            }};
            const memberHtml = Member.render({{
              view: "member", section: "members", params: {{ name: "Grug", tab: "bags" }}, query: {{ bagq: "Potion" }}, hash: "#/m/Grug/bags?bagq=Potion", isPhone: false,
              get: (p) => (p in bagReads ? {{ data: bagReads[p], at: 1, error: null }} : {{ data: undefined, at: 0, error: null }}),
            }}).s;

            console.log(JSON.stringify({{ ecoHtml, membersHtml, memberHtml }}));
            """
        )
        # Guild Bank
        self.assertIn('class="filter-field eco-bank-filter"', got["ecoHtml"])
        self.assertIn(
            '<label class="field-label" for="eco-bank-filter">Filter items</label>',
            got["ecoHtml"],
        )
        self.assertIn('id="eco-bank-filter" type="search"', got["ecoHtml"])
        self.assertIn("data-bank-q", got["ecoHtml"])

        # Roster
        self.assertIn('class="filter-field ro-filter"', got["membersHtml"])
        self.assertIn(
            '<label class="field-label" for="ro-filter">Filter members</label>',
            got["membersHtml"],
        )
        self.assertIn('id="ro-filter" type="search"', got["membersHtml"])
        self.assertIn('value="Warrior"', got["membersHtml"])

        # Member bags
        self.assertIn('class="filter-field ro-filter inv-filter"', got["memberHtml"])
        self.assertIn(
            '<label class="field-label" for="inv-bag-filter">Filter items</label>',
            got["memberHtml"],
        )
        self.assertIn('id="inv-bag-filter" type="search"', got["memberHtml"])
        self.assertIn('value="Potion"', got["memberHtml"])
        self.assertIn('data-focus="bag-filter"', got["memberHtml"])


@NODE
class SharedFormFieldPrimitive(unittest.TestCase):
    def test_form_field_emits_required_hint_and_error_aria_links(self):
        got = run_node(
            """
            const UI = await import("__APP__/ui.js");
            const valid = UI.formField({
              id: "f-cap",
              label: "Runs wanted",
              required: true,
              hint: "0 stops the campaign outright.",
              error: "",
              control: ({ id, attrs }) => UI.html`<input class="input" id="${id}"${attrs}>`,
            }).s;
            const invalid = UI.formField({
              id: "f-cap",
              label: "Runs wanted",
              required: true,
              hint: "0 stops the campaign outright.",
              error: "Type how many runs are wanted.",
              control: ({ id, attrs }) => UI.html`<input class="input" id="${id}"${attrs}>`,
            }).s;
            console.log(JSON.stringify({ valid, invalid }));
            """
        )
        self.assertIn('aria-required="true"', got["valid"])
        self.assertIn('aria-describedby="f-cap-hint"', got["valid"])
        self.assertNotIn('aria-invalid="true"', got["valid"])
        self.assertIn('id="f-cap-error" data-field-error="f-cap" hidden', got["valid"])

        self.assertIn('aria-required="true"', got["invalid"])
        self.assertIn('aria-invalid="true"', got["invalid"])
        self.assertIn('aria-describedby="f-cap-error f-cap-hint"', got["invalid"])
        self.assertIn(
            'id="f-cap-error" data-field-error="f-cap" role="alert">Type how many runs are wanted.</p>',
            got["invalid"],
        )


@NODE
class OperatorPersistentFormAndFocus(unittest.TestCase):
    def _run_dom(self, script):
        reads = {
            "/api/v2/operator": {"data": {"enabled": True}, "at": 1, "error": None},
            "/api/decree": {"data": DECREE, "at": 1, "error": None},
            "/api/director": {"data": DIRECTOR, "at": 1, "error": None},
            "/api/agenda": {"data": {"headline": "Questing."}, "at": 1, "error": None},
        }
        return run_node(
            MINI_DOM
            + f"""
            const listeners = {{}};
            const rootMain = new NodeEl("main", {{ id: "main" }});
            rootMain.addEventListener = (k, fn) => {{ listeners[k] = fn; }};
            globalThis.window = {{ setTimeout: (f) => f(), setInterval: () => 1, clearInterval() {{}} }};
            globalThis.location = {{ hash: "#/operator" }};
            globalThis.document = {{
              activeElement: null,
              body: new NodeEl("body"),
              querySelector: (sel) => rootMain.querySelector(sel),
              querySelectorAll: (sel) => rootMain.querySelectorAll(sel),
              getElementById: (id) => rootMain.querySelector("#" + id),
              createElement: (tag) => new NodeEl(tag),
              addEventListener() {{}},
            }};
            const V = (await import("__APP__/views/operator.js")).default;
            const reads = {json.dumps(reads)};
            const c = {{
              view: "operator", section: "", params: {{}}, query: {{}}, hash: "#/operator", isPhone: false,
              get: (p) => (p in reads ? reads[p] : {{ data: undefined, at: 0, error: null, loading: true }}),
            }};
            rootMain.innerHTML = V.render(c).s;
            V.after(rootMain, c);
            {script}
            """
        )

    def test_validation_live_clearing_confirm_send_cancel_keep_form_mounted_and_focus_answer(
        self,
    ):
        got = self._run_dom(
            """
            const gates = [];
            globalThis.fetch = async (url, opts) => new Promise((res) => {
              gates.push(() => res({
                ok: true, status: 200,
                json: async () => ({ say: "Heard.", command_id: 42, command: "hello" }),
                text: async () => "{}",
              }));
            });

            const formNode = rootMain.querySelector('form[data-op="chat"]');
            const nameEl = formNode.querySelector('[name="name"]');
            const textEl = formNode.querySelector('[name="text"]');
            const errEl = formNode.querySelector('#op-chat-text-error');
            const footNode = formNode.querySelector('[data-op-footer="chat"]');
            const statusNode = formNode.querySelector('[data-op-status="chat"]');

            // Fill character, leave text empty, submit -> invalid state in place.
            nameEl.value = "Grug";
            listeners.input({ target: nameEl });
            listeners.submit({ target: formNode, preventDefault() {} });

            const afterInvalid = {
              sameForm: rootMain.querySelector('form[data-op="chat"]') === formNode,
              sameText: formNode.querySelector('[name="text"]') === textEl,
              sameFooter: formNode.querySelector('[data-op-footer="chat"]') === footNode,
              ariaRequired: textEl.getAttribute("aria-required"),
              ariaInvalid: textEl.getAttribute("aria-invalid"),
              ariaDescribedby: textEl.getAttribute("aria-describedby"),
              errVisible: !errEl.hidden,
              errRole: errEl.getAttribute("role"),
              errText: errEl.textContent,
              focusedText: document.activeElement === textEl,
            };

            // Typing clears aria-invalid and inline error immediately in keep().
            textEl.value = "hello";
            listeners.input({ target: textEl });
            const afterEdit = {
              ariaInvalid: textEl.getAttribute("aria-invalid"),
              ariaDescribedby: textEl.getAttribute("aria-describedby"),
              errHidden: errEl.hidden,
              errRole: errEl.getAttribute("role"),
              errText: errEl.textContent,
            };

            // Submit -> confirm (form stays mounted, fields disabled, confirm focused).
            listeners.submit({ target: formNode, preventDefault() {} });
            const confirmBtn = formNode.querySelector('[data-op-confirm="chat"]');
            const afterConfirm = {
              sameForm: rootMain.querySelector('form[data-op="chat"]') === formNode,
              textDisabled: textEl.disabled,
              focusedConfirm: document.activeElement === confirmBtn,
            };

            // Cancel -> idle (form stays mounted, fields re-enabled, submit focused).
            const cancelBtn = formNode.querySelector('[data-op-cancel="chat"]');
            listeners.click({ target: cancelBtn, preventDefault() {} });
            const afterCancel = {
              sameForm: rootMain.querySelector('form[data-op="chat"]') === formNode,
              textDisabled: textEl.disabled,
              focusedSubmit: document.activeElement === formNode.querySelector('button[type="submit"]'),
            };

            // Submit -> Confirm -> Sending -> Answer.
            listeners.submit({ target: formNode, preventDefault() {} });
            listeners.click({ target: formNode.querySelector('[data-op-confirm="chat"]'), preventDefault() {} });
            const whileSending = {
              sameForm: rootMain.querySelector('form[data-op="chat"]') === formNode,
              sameStatus: formNode.querySelector('[data-op-status="chat"]') === statusNode,
              ariaBusy: formNode.getAttribute("aria-busy"),
              statusText: statusNode.textContent,
            };

            gates[0]();
            await new Promise((r) => setTimeout(r, 30));
            const answerEl = formNode.querySelector(".op-answer");
            const afterAnswer = {
              sameForm: rootMain.querySelector('form[data-op="chat"]') === formNode,
              sameText: formNode.querySelector('[name="text"]') === textEl,
              sameStatus: formNode.querySelector('[data-op-status="chat"]') === statusNode,
              ariaBusy: formNode.getAttribute("aria-busy"),
              textDisabled: textEl.disabled,
              statusText: statusNode.textContent,
              answerTabindex: answerEl && answerEl.getAttribute("tabindex"),
              answerRole: answerEl && answerEl.getAttribute("role"),
              answerLabelledby: answerEl && answerEl.getAttribute("aria-labelledby"),
              answerTitleId: answerEl && answerEl.querySelector(".t") && answerEl.querySelector(".t").id,
              focusedAnswer: document.activeElement === answerEl,
            };

            console.log(JSON.stringify({ afterInvalid, afterEdit, afterConfirm, afterCancel, whileSending, afterAnswer }));
            """
        )
        self.assertEqual(
            got["afterInvalid"],
            {
                "sameForm": True,
                "sameText": True,
                "sameFooter": True,
                "ariaRequired": "true",
                "ariaInvalid": "true",
                "ariaDescribedby": "op-chat-text-error",
                "errVisible": True,
                "errRole": "alert",
                "errText": "Type what to say.",
                "focusedText": True,
            },
        )
        self.assertEqual(
            got["afterEdit"],
            {
                "ariaInvalid": None,
                "ariaDescribedby": None,
                "errHidden": True,
                "errRole": None,
                "errText": "",
            },
        )
        self.assertEqual(
            got["afterConfirm"],
            {"sameForm": True, "textDisabled": True, "focusedConfirm": True},
        )
        self.assertEqual(
            got["afterCancel"],
            {"sameForm": True, "textDisabled": False, "focusedSubmit": True},
        )
        self.assertEqual(
            got["whileSending"],
            {
                "sameForm": True,
                "sameStatus": True,
                "ariaBusy": "true",
                "statusText": "Sending. Waiting for the server's answer.",
            },
        )
        self.assertEqual(
            got["afterAnswer"],
            {
                "sameForm": True,
                "sameText": True,
                "sameStatus": True,
                "ariaBusy": None,
                "textDisabled": False,
                "statusText": "",
                "answerTabindex": "-1",
                "answerRole": "region",
                "answerLabelledby": "op-chat-answer-title",
                "answerTitleId": "op-chat-answer-title",
                "focusedAnswer": True,
            },
        )

    def test_fanout_updates_mounted_status_region_without_unmounting_form(self):
        got = self._run_dom(
            """
            const gates = [];
            globalThis.fetch = async () => new Promise((res) => {
              gates.push(() => res({
                ok: true, status: 200,
                json: async () => ({ say: "Heard." }),
                text: async () => "{}",
              }));
            });
            const formNode = rootMain.querySelector('form[data-op="will"]');
            const textEl = formNode.querySelector('[name="text"]');
            const statusNode = formNode.querySelector('[data-op-status="will"]');
            textEl.value = "Hold the bridge.";
            listeners.input({ target: textEl });
            listeners.submit({ target: formNode, preventDefault() {} });
            listeners.click({ target: formNode.querySelector('[data-op-confirm="will"]'), preventDefault() {} });
            const startStatus = statusNode.textContent;
            gates[0]();
            await new Promise((r) => setTimeout(r, 20));
            const midStatus = statusNode.textContent;
            const sameStatusMid = formNode.querySelector('[data-op-status="will"]') === statusNode;
            gates[1]();
            await new Promise((r) => setTimeout(r, 30));
            const answerEl = formNode.querySelector(".op-answer");
            console.log(JSON.stringify({
              startStatus,
              midStatus,
              sameStatusMid,
              sameFormEnd: rootMain.querySelector('form[data-op="will"]') === formNode,
              endStatus: statusNode.textContent,
              answerRole: answerEl && answerEl.getAttribute("role"),
              focusedAnswer: document.activeElement === answerEl,
            }));
            """
        )
        self.assertEqual(got["startStatus"], "Sending to 2 of them, one by one.")
        self.assertEqual(got["midStatus"], "Sent 1 of 2.")
        self.assertTrue(got["sameStatusMid"])
        self.assertTrue(got["sameFormEnd"])
        self.assertEqual(got["endStatus"], "")
        self.assertEqual(got["answerRole"], "region")
        self.assertTrue(got["focusedAnswer"])

    def test_priority_ranker_has_non_nested_controls_keyboard_reorder_and_live_status(
        self,
    ):
        got = self._run_dom(
            """
            const formNode = rootMain.querySelector('form[data-op="priorities"]');
            const liveNode = formNode.querySelector('[data-op-rank-live="priorities"]');
            const items = formNode.querySelectorAll("li.op-rank-item");
            const liHasTabindex = items.some((li) => li.hasAttribute("tabindex"));
            const liHasAriaLabel = items.some((li) => li.hasAttribute("aria-label"));
            const handleCount = formNode.querySelectorAll('button[data-op-handle="priorities"]').length;

            // Alt+ArrowUp on the drag-handle button of row 2 ("quest") moves it to rank 1,
            // keeps focus on its handle button, and announces in the mounted status region.
            const questHandle = formNode.querySelector('[data-op-handle="priorities"][data-pid="quest"]');
            questHandle.focus();
            listeners.keydown({ altKey: true, key: "ArrowUp", target: questHandle, preventDefault() {} });
            const afterAltUp = {
              order: formNode.querySelectorAll("li.op-rank-item").map((li) => li.getAttribute("data-pid")),
              sameLive: formNode.querySelector('[data-op-rank-live="priorities"]') === liveNode,
              liveRole: liveNode.getAttribute("role"),
              liveText: liveNode.textContent,
              focusedPid: document.activeElement && document.activeElement.getAttribute("data-pid"),
              focusedIsHandle: document.activeElement && document.activeElement.hasAttribute("data-op-handle"),
            };

            // Clicking Move up on row 2 ("alive") moves it to rank 1 where its up button is
            // now disabled; focus falls back to the sibling drag-handle button, never <li>.
            const aliveUp = formNode.querySelector('[data-op-move="up"][data-pid="alive"]');
            listeners.click({ target: aliveUp, preventDefault() {} });
            const afterClickTop = {
              order: formNode.querySelectorAll("li.op-rank-item").map((li) => li.getAttribute("data-pid")),
              liveText: liveNode.textContent,
              focusedTag: document.activeElement && document.activeElement.tagName,
              focusedPid: document.activeElement && document.activeElement.getAttribute("data-pid"),
              focusedIsHandle: document.activeElement && document.activeElement.hasAttribute("data-op-handle"),
            };

            console.log(JSON.stringify({ liHasTabindex, liHasAriaLabel, handleCount, afterAltUp, afterClickTop }));
            """
        )
        self.assertFalse(got["liHasTabindex"])
        self.assertFalse(got["liHasAriaLabel"])
        self.assertEqual(got["handleCount"], 3)
        self.assertEqual(
            got["afterAltUp"],
            {
                "order": ["quest", "alive", "dungeons"],
                "sameLive": True,
                "liveRole": "status",
                "liveText": "Questing moved to rank 1 of 3.",
                "focusedPid": "quest",
                "focusedIsHandle": True,
            },
        )
        self.assertEqual(
            got["afterClickTop"],
            {
                "order": ["alive", "quest", "dungeons"],
                "liveText": "Stay alive moved to rank 1 of 3.",
                "focusedTag": "BUTTON",
                "focusedPid": "alive",
                "focusedIsHandle": True,
            },
        )


class FocusRingAndCssRules(unittest.TestCase):
    def test_op_answer_and_tabindex_targets_show_focus_visible_outline(self):
        app_css = (APP / "app.css").read_text(encoding="utf-8")
        op_css = (APP / "views" / "operator.css").read_text(encoding="utf-8")
        self.assertNotIn('[tabindex="-1"]:focus-visible { outline: none; }', app_css)
        self.assertRegex(
            app_css,
            r'\[tabindex="-1"\]:focus-visible\s*\{[^}]*outline:\s*2px solid var\(--color-accent\)',
        )
        self.assertRegex(
            op_css,
            r'\.op-answer\[tabindex="-1"\]:focus-visible[^{]*\{[^}]*outline:\s*2px solid var\(--color-accent\)',
        )


if __name__ == "__main__":
    unittest.main()
