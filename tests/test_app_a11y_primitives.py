"""Accessibility tests for shared copy buttons, target sizing, scrollable
histogram, Refresh control, and disableable slash shortcut (#748).
"""

import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"
AUDIT_URI = (HERE / "tests" / "touch_audit.mjs").as_uri()

NODE = unittest.skipUnless(
    shutil.which("node"), "node is needed to run the app's modules"
)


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


@NODE
class CopyButtonPrimitive(unittest.TestCase):
    def test_copy_button_renders_native_button_with_code_icon_and_label(self):
        got = run_node(
            r"""
import { copyButton } from "__APP__/ui.js";
const markup = String(copyButton({
  value: "a4f9c21d8b031111222233334444555566667777",
  preview: "a4f9c21d8b03",
  label: "Commit",
  title: "Copy the full commit",
}));
console.log(JSON.stringify({ markup }));
"""
        )
        m = got["markup"]
        self.assertIn('<button type="button" class="copy-btn"', m)
        self.assertIn('data-copy="a4f9c21d8b031111222233334444555566667777"', m)
        self.assertIn('aria-label="Copy Commit a4f9c21d8b03"', m)
        self.assertIn("<code>a4f9c21d8b03</code>", m)
        self.assertIn('<svg class="copy-ic"', m)
        self.assertIn('aria-hidden="true"', m)

    def test_whatslive_replaces_all_four_copy_codes_with_copy_buttons(self):
        got = run_node(
            r"""
import { whatsLiveSection } from "__APP__/views/whatslive.js";
const read = {
  data: {
    checked_at: "2026-11-27T21:30:09Z",
    bridge: {
      commit: "a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1",
      short: "a1a1a1a1a1a1",
      digest: "sha256:" + "b2".repeat(32),
      deployed_at: "2026-11-27T20:40:01Z",
      deployed_seconds: 1795812001,
      ship_pr: 418,
    },
    realm: {
      state: "UP",
      module_commit: "c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3",
      core_revision: "d4d4d4d4d4d4",
      started_at: "2026-11-25T00:23:13Z",
      pins: "match",
    },
    prs_state: "ready",
    window_hours: 48,
    prs: [],
    unmeasured: {},
  },
  error: null,
  loading: false,
  at: 1,
};
const markup = String(whatsLiveSection(read, 1795812060));
console.log(JSON.stringify({ markup }));
"""
        )
        m = got["markup"]
        self.assertEqual(m.count('<button type="button" class="copy-btn"'), 4)
        self.assertNotIn("<code data-copy=", m)
        self.assertIn('aria-label="Copy Commit a1a1a1a1a1a1"', m)
        self.assertIn('aria-label="Copy Image sha256:b2b2b2b2b2b2"', m)
        self.assertIn('aria-label="Copy mod-overseer c3c3c3c3c3c3"', m)
        self.assertIn('aria-label="Copy Core d4d4d4d4d4d4"', m)

    def test_bind_copy_buttons_announces_success_and_failure_to_live_region(self):
        got = run_node(
            r"""
import { bindCopyButtons } from "__APP__/ui.js";

function makeBtn(val) {
  const attrs = { "data-copy": val };
  const listeners = {};
  const badge = {
    textContent: "",
    attrs: {},
    classList: { contains: (c) => c === "copy-state" },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    removeAttribute(k) { delete this.attrs[k]; },
  };
  return {
    attrs,
    listeners,
    nextElementSibling: badge,
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    setAttribute(k, v) { attrs[k] = String(v); },
    removeAttribute(k) { delete attrs[k]; },
    addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
    click() { (listeners.click || []).forEach((fn) => fn({})); },
  };
}

const live = { textContent: "" };
const btnOk = makeBtn("full-commit-sha");
const btnFail = makeBtn("full-digest-sha");
const btnMissing = makeBtn("full-core-sha");

const copied = [];
const rootOk = { querySelectorAll: () => [btnOk] };
bindCopyButtons(rootOk, {
  live,
  resetMs: 5000,
  clipboard: { writeText: (t) => { copied.push(t); return Promise.resolve(); } },
});
btnOk.click();
await new Promise((r) => setTimeout(r, 10));
const afterOk = {
  copied: copied.slice(),
  live: live.textContent,
  badge: btnOk.nextElementSibling.textContent,
  state: btnOk.attrs["data-copy-state"],
};

const rootFail = { querySelectorAll: () => [btnFail] };
bindCopyButtons(rootFail, {
  live,
  resetMs: 5000,
  clipboard: { writeText: () => Promise.reject(new Error("denied")) },
});
btnFail.click();
await new Promise((r) => setTimeout(r, 10));
const afterFail = {
  live: live.textContent,
  badge: btnFail.nextElementSibling.textContent,
  state: btnFail.attrs["data-copy-state"],
};

const rootMissing = { querySelectorAll: () => [btnMissing] };
bindCopyButtons(rootMissing, { live, resetMs: 5000, clipboard: null });
btnMissing.click();
const afterMissing = {
  live: live.textContent,
  badge: btnMissing.nextElementSibling.textContent,
  state: btnMissing.attrs["data-copy-state"],
};

if (btnOk._copyTimer) clearTimeout(btnOk._copyTimer);
if (btnFail._copyTimer) clearTimeout(btnFail._copyTimer);
if (btnMissing._copyTimer) clearTimeout(btnMissing._copyTimer);

console.log(JSON.stringify({ afterOk, afterFail, afterMissing }));
"""
        )
        self.assertEqual(
            got["afterOk"],
            {
                "copied": ["full-commit-sha"],
                "live": "Copied",
                "badge": "Copied",
                "state": "ok",
            },
        )
        self.assertEqual(
            got["afterFail"],
            {"live": "Copy failed", "badge": "Copy failed", "state": "error"},
        )
        self.assertEqual(
            got["afterMissing"],
            {"live": "Copy failed", "badge": "Copy failed", "state": "error"},
        )


@NODE
class TargetSizingAndScrollableHistogram(unittest.TestCase):
    def test_desktop_24px_and_coarse_44px_target_rules(self):
        script = (
            "import { parseCssRules } from %s;\n"
            "import fs from 'node:fs';\n"
            "const css = fs.readFileSync(%s, 'utf8');\n"
            "const fine = parseCssRules(css, { width: 1280, height: 800, pointer: 'fine' });\n"
            "const coarse = parseCssRules(css, { width: 390, height: 844, pointer: 'coarse' });\n"
            "function computed(rules, sel) {\n"
            "  const out = {};\n"
            "  for (const r of rules) {\n"
            "    if (r.sel === sel) Object.assign(out, r.decls);\n"
            "  }\n"
            "  return out;\n"
            "}\n"
            "const sels = ['.item', 'a.member', '.table th button', '.copy-btn', '.refresh-btn', '.histo a.hit'];\n"
            "const res = { fine: {}, coarse: {} };\n"
            "for (const s of sels) {\n"
            "  res.fine[s] = computed(fine, s);\n"
            "  res.coarse[s] = computed(coarse, s);\n"
            "}\n"
            "res.histoScroll = computed(fine, '.histo-scroll');\n"
            "console.log(JSON.stringify(res));\n"
            % (json.dumps(AUDIT_URI), json.dumps(str(APP / "app.css")))
        )
        got = run_node(script)
        for sel in (
            ".item",
            "a.member",
            ".table th button",
            ".copy-btn",
            ".refresh-btn",
            ".histo a.hit",
        ):
            mh = int(got["fine"][sel].get("min-height", "0px").replace("px", ""))
            mw = int(got["fine"][sel].get("min-width", "0px").replace("px", ""))
            self.assertGreaterEqual(mh, 24, f"fine {sel} min-height={mh}")
            self.assertGreaterEqual(mw, 24, f"fine {sel} min-width={mw}")

            cmh = int(got["coarse"][sel].get("min-height", "0px").replace("px", ""))
            cmw = int(got["coarse"][sel].get("min-width", "0px").replace("px", ""))
            self.assertGreaterEqual(cmh, 44, f"coarse {sel} min-height={cmh}")
            self.assertGreaterEqual(cmw, 44, f"coarse {sel} min-width={cmw}")

        self.assertEqual(got["histoScroll"].get("overflow-x"), "auto")
        self.assertEqual(got["histoScroll"].get("scrollbar-width"), "thin")
        self.assertEqual(got["histoScroll"].get("overscroll-behavior-x"), "contain")

    def test_histogram_wraps_in_no_swipe_scroller_and_bind_updates_axis_readout(self):
        got = run_node(
            r"""
import { histogram, bindHistogram } from "__APP__/ui.js";
const markup = String(histogram([
  { label: "10-11", n: 2, href: "#/a" },
  { label: "12-13", n: 5, href: "#/b" },
], { label: "Levels" }));

const read = { textContent: "" };
const axis = { querySelector: (s) => (s === "[data-histo-read]" ? read : null) };
const wrap = {
  classList: { contains: (c) => c === "histo-scroll" },
  nextElementSibling: axis,
};
let clickHandler = null;
const bar1 = {
  tagName: "A",
  attrs: { "aria-label": "10-11: 2 members" },
  getBoundingClientRect: () => ({ left: 0, right: 24 }),
  getAttribute(k) { return this.attrs[k] || null; },
  setAttribute(k, v) { this.attrs[k] = String(v); },
  removeAttribute(k) { delete this.attrs[k]; },
};
const histo = {
  parentElement: wrap,
  nextElementSibling: null,
  querySelectorAll: () => [bar1],
  addEventListener(t, fn) { if (t === "click") clickHandler = fn; },
};
bindHistogram({ querySelectorAll: () => [histo] });
clickHandler({ clientX: 12, pointerType: "mouse", preventDefault() {} });
console.log(JSON.stringify({ markup, readText: read.textContent }));
"""
        )
        self.assertIn(
            '<div class="histo-scroll" data-no-swipe><div class="histo"', got["markup"]
        )
        # Expected value: the bar aria-label is the announcement text the PR (Refs #748, WCAG 2.2 SC 4.1.3 status messages) requires the histogram live region to repeat verbatim.
        self.assertEqual(got["readText"], "10-11: 2 members")


@NODE
class RefreshAndSlashShortcutControls(unittest.TestCase):
    def test_shell_mounts_clipboard_live_region_refresh_buttons_and_shortcut_toggle(
        self,
    ):
        got = run_node(
            r"""
import * as S from "__APP__/shell.js";
const root = { innerHTML: "" };
S.mount(root);
const html = root.innerHTML;
const mainEnd = html.indexOf("</main>");
const clipPos = html.indexOf('data-slot="clipboard-status"');
console.log(JSON.stringify({
  html,
  clipOutsideMain: clipPos > mainEnd,
  refreshCount: (html.match(/data-action="refresh"/g) || []).length,
}));
"""
        )
        self.assertTrue(got["clipOutsideMain"])
        self.assertIn(
            'role="status" aria-live="polite" data-slot="clipboard-status"', got["html"]
        )
        # Sidebar footer, mobile stage strip, mobile topbar = 3 refresh triggers.
        # Expected value 3: the three places the PR body (Refs #748) lists for the Refresh control; each is a separate mount in app/shell.js.
        self.assertEqual(got["refreshCount"], 3)
        self.assertIn(
            'data-action="slash-shortcut" data-slot="slash-toggle"', got["html"]
        )
        self.assertIn('data-slot="slash-kbd"', got["html"])

    def test_shell_update_syncs_shortcut_toggle_kbd_badge_and_refresh_busy(self):
        got = run_node(
            r"""
import * as S from "__APP__/shell.js";
function makeEl() {
  const attrs = {};
  return {
    innerHTML: "", textContent: "", hidden: false, disabled: false,
    classList: { contains: () => false },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] || null; },
    attrs,
  };
}
const slots = {
  sidenav: makeEl(), tabbar: makeEl(), op: makeEl(),
  age: makeEl(), "age-short": makeEl(), "age-state": makeEl(),
  "realm-state": makeEl(), "slash-kbd": makeEl(), "slash-toggle": makeEl(),
};
const refreshBtns = [makeEl(), makeEl(), makeEl()];
const root = {
  querySelector(sel) {
    const m = /data-slot="([^"]+)"/.exec(sel);
    return m ? slots[m[1]] || null : null;
  },
  querySelectorAll(sel) {
    if (sel === '[data-action="refresh"]') return refreshBtns;
    return [];
  },
};
S.update(root, {
  section: "now", hash: "#/now", health: { state: "fresh", at: Date.now() },
  theme: "dark", slashShortcut: false, refreshing: true,
});
const offBusy = {
  kbdHidden: slots["slash-kbd"].hidden,
  togglePressed: slots["slash-toggle"].attrs["aria-pressed"],
  toggleHtml: slots["slash-toggle"].innerHTML,
  allDisabled: refreshBtns.every((b) => b.disabled && b.attrs["aria-busy"] === "true"),
  ageState: slots["age-state"].textContent,
};
S.update(root, {
  section: "now", hash: "#/now", health: { state: "fresh", at: Date.now() },
  theme: "dark", slashShortcut: true, refreshing: false,
});
const onIdle = {
  kbdHidden: slots["slash-kbd"].hidden,
  togglePressed: slots["slash-toggle"].attrs["aria-pressed"],
  toggleHtml: slots["slash-toggle"].innerHTML,
  allEnabled: refreshBtns.every((b) => !b.disabled && b.attrs["aria-busy"] === "false"),
};
console.log(JSON.stringify({ offBusy, onIdle }));
"""
        )
        self.assertTrue(got["offBusy"]["kbdHidden"])
        self.assertEqual(got["offBusy"]["togglePressed"], "false")
        self.assertIn("Slash shortcut: Off", got["offBusy"]["toggleHtml"])
        self.assertTrue(got["offBusy"]["allDisabled"])
        self.assertEqual(got["offBusy"]["ageState"], "Refreshing data")

        self.assertFalse(got["onIdle"]["kbdHidden"])
        self.assertEqual(got["onIdle"]["togglePressed"], "true")
        self.assertIn("Slash shortcut: On", got["onIdle"]["toggleHtml"])
        self.assertTrue(got["onIdle"]["allEnabled"])

    def test_store_slash_shortcut_persists_and_falls_back_in_memory(self):
        got = run_node(
            r"""
const mem = {};
globalThis.window = {
  localStorage: {
    getItem: (k) => (k in mem ? mem[k] : null),
    setItem: (k, v) => { mem[k] = String(v); },
  },
};
const S = await import("__APP__/store.js");
const initial = S.savedSlashShortcut();
S.saveSlashShortcut(false);
const afterOff = S.savedSlashShortcut();
const storedOff = mem["overseer.shortcut.slash"];
S.saveSlashShortcut(true);
const afterOn = S.savedSlashShortcut();
const storedOn = mem["overseer.shortcut.slash"];

// When localStorage throws, in-memory fallback still holds the toggled value.
globalThis.window.localStorage = {
  getItem() { throw new Error("blocked"); },
  setItem() { throw new Error("blocked"); },
};
S.saveSlashShortcut(false);
const blockedOff = S.savedSlashShortcut();
console.log(JSON.stringify({ initial, afterOff, storedOff, afterOn, storedOn, blockedOff }));
"""
        )
        self.assertEqual(
            got,
            {
                "initial": True,
                "afterOff": False,
                "storedOff": "off",
                "afterOn": True,
                "storedOn": "on",
                "blockedOff": False,
            },
        )

    def test_should_open_search_key_supports_ctrl_cmd_k_and_disableable_slash(self):
        got = run_node(
            r"""
import { shouldOpenSearchKey } from "__APP__/search.js";
const body = { tagName: "BODY", isContentEditable: false };
const input = { tagName: "INPUT", isContentEditable: false };
const editable = { tagName: "DIV", isContentEditable: true };
console.log(JSON.stringify({
  slashOn: shouldOpenSearchKey({ key: "/" }, { isOpen: false, slashEnabled: true, activeElement: body }),
  slashOff: shouldOpenSearchKey({ key: "/" }, { isOpen: false, slashEnabled: false, activeElement: body }),
  slashInInput: shouldOpenSearchKey({ key: "/" }, { isOpen: false, slashEnabled: true, activeElement: input }),
  slashInEditable: shouldOpenSearchKey({ key: "/" }, { isOpen: false, slashEnabled: true, activeElement: editable }),
  ctrlKWhenSlashOff: shouldOpenSearchKey({ key: "k", ctrlKey: true }, { isOpen: false, slashEnabled: false, activeElement: body }),
  cmdKWhenSlashOff: shouldOpenSearchKey({ key: "K", metaKey: true }, { isOpen: false, slashEnabled: false, activeElement: input }),
  ctrlKWhenOpen: shouldOpenSearchKey({ key: "k", ctrlKey: true }, { isOpen: true, slashEnabled: true, activeElement: body }),
}));
"""
        )
        self.assertEqual(
            got,
            {
                "slashOn": True,
                "slashOff": False,
                "slashInInput": False,
                "slashInEditable": False,
                "ctrlKWhenSlashOff": True,
                "cmdKWhenSlashOff": True,
                "ctrlKWhenOpen": False,
            },
        )


if __name__ == "__main__":
    unittest.main()
