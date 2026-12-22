"""Shared focus helper: preserving focus across redraws, handoffs, and jumps.

app/focus.js keeps keyboard and screen reader focus from resetting to
document.body during 15-second background polling redraws, local view
redraws, hidden/replaced controls, and in-page section jumps (WCAG 2.2
SC 2.4.3 Focus Order). Its capture and resolution helpers operate over
plain element-shaped objects so Node can test the full cascade without a
browser DOM, matching app/scrollanchor.js.
"""

import pathlib
import re
import shutil
import unittest

from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"

NODE = unittest.skipUnless(
    shutil.which("node"), "node is needed to run the app's modules"
)

HARNESS = r"""
function makeEl(tag, opts = {}, children = []) {
  const attrs = { ...(opts.attrs || {}) };
  if (opts.id) attrs.id = opts.id;
  const el = {
    tagName: tag.toUpperCase(),
    id: opts.id || "",
    attrs,
    hidden: !!opts.hidden,
    disabled: !!opts.disabled,
    controls: !!opts.controls,
    children: [],
    parentElement: null,
    focusCalls: [],
    scrollCalls: [],
    selectionCalls: [],
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); },
    hasAttribute(k) { return k in this.attrs; },
    focus(o) { this.focusCalls.push(o || null); },
    scrollIntoView(o) { this.scrollCalls.push(o || null); },
  };
  if (typeof opts.selectionStart === "number") {
    el.selectionStart = opts.selectionStart;
    el.selectionEnd = typeof opts.selectionEnd === "number" ? opts.selectionEnd : opts.selectionStart;
    el.setSelectionRange = (s, e) => { el.selectionCalls.push([s, e]); };
  }
  for (const c of children) {
    c.parentElement = el;
    el.children.push(c);
  }
  return el;
}
"""


def run(body):
    return node_module(
        "focus.js",
        "console.log(JSON.stringify((() => {\n" + HARNESS + "\n" + body + "\n})()));",
    )


@NODE
class CaptureFocusCascade(unittest.TestCase):
    def test_identity_cascade_prefers_id_then_data_focus_then_semantic_then_path(self):
        script = """
        const byId = makeEl("button", { id: "save-btn", attrs: { "data-focus": "f1", "data-kind": "x" } });
        const byDf = makeEl("button", { attrs: { "data-focus": "f2", "data-kind": "y" } });
        const byHref = makeEl("a", { attrs: { href: "#/m/Zug" } });
        const byData = makeEl("button", { attrs: { "data-gc-kind": "upgrades", "data-extra": "1" } });
        const byName = makeEl("input", { attrs: { name: "search" }, selectionStart: 2, selectionEnd: 5 });
        const summary = makeEl("summary");
        const details = makeEl("details", { attrs: { "data-path": "mc/ragnaros" } }, [summary]);
        const plain = makeEl("button");
        const root = makeEl("main", { id: "main" }, [byId, byDf, byHref, byData, byName, details, plain]);
        return {
          id: M.captureFocus(root, byId),
          df: M.captureFocus(root, byDf),
          href: M.captureFocus(root, byHref),
          data: M.captureFocus(root, byData),
          name: M.captureFocus(root, byName),
          summary: M.captureFocus(root, summary),
          plain: M.captureFocus(root, plain),
          rootItself: M.captureFocus(root, root),
          outside: M.captureFocus(root, makeEl("button")),
        };
        """
        got = run(script)
        self.assertEqual(got["id"]["kind"], "id")
        self.assertEqual(got["id"]["value"], "save-btn")
        self.assertEqual(got["df"]["kind"], "data-focus")
        self.assertEqual(got["df"]["value"], "f2")
        self.assertEqual(got["href"]["kind"], "href")
        self.assertEqual(got["href"]["value"], "#/m/Zug")
        self.assertEqual(got["data"]["kind"], "data")
        self.assertEqual(
            got["data"]["attrs"], [["data-extra", "1"], ["data-gc-kind", "upgrades"]]
        )
        self.assertEqual(got["name"]["kind"], "name")
        self.assertEqual(got["name"]["value"], "search")
        self.assertEqual(got["name"]["selection"], [2, 5])
        self.assertEqual(got["summary"]["kind"], "summary")
        self.assertEqual(got["summary"]["detailsAttr"], "data-path")
        self.assertEqual(got["summary"]["detailsValue"], "mc/ragnaros")
        self.assertEqual(got["plain"]["kind"], "path")
        self.assertEqual(got["plain"]["path"], [6])
        self.assertIsNone(got["rootItself"])
        self.assertIsNone(got["outside"])


@NODE
class ResolveAndFallback(unittest.TestCase):
    def test_semantic_identity_survives_list_reordering(self):
        script = """
        const a1 = makeEl("a", { attrs: { href: "#/m/First" } });
        const a2 = makeEl("a", { attrs: { href: "#/m/Second" } });
        const before = makeEl("main", {}, [makeEl("ul", {}, [makeEl("li", {}, [a1]), makeEl("li", {}, [a2])])]);
        const snap = M.captureFocus(before, a2);

        const b0 = makeEl("a", { attrs: { href: "#/m/NewTop" } });
        const b1 = makeEl("a", { attrs: { href: "#/m/First" } });
        const b2 = makeEl("a", { attrs: { href: "#/m/Second" } });
        const after = makeEl("main", {}, [makeEl("ul", {}, [makeEl("li", {}, [b0]), makeEl("li", {}, [b1]), makeEl("li", {}, [b2])])]);
        const match = M.resolveFocusMatch(after, snap);
        return { exact: match.exact, href: match.element && match.element.getAttribute("href") };
        """
        self.assertEqual(run(script), {"exact": True, "href": "#/m/Second"})

    def test_duplicate_href_preserves_occurrence_index(self):
        script = """
        const l1 = makeEl("a", { attrs: { href: "#/m/Zug" } });
        const l2 = makeEl("a", { attrs: { href: "#/m/Zug" } });
        const before = makeEl("main", {}, [l1, l2]);
        const snap = M.captureFocus(before, l2);

        const n1 = makeEl("a", { attrs: { href: "#/m/Zug", "data-n": "1" } });
        const n2 = makeEl("a", { attrs: { href: "#/m/Zug", "data-n": "2" } });
        const after = makeEl("main", {}, [n1, n2]);
        const hit = M.resolveFocus(after, snap);
        return hit && hit.getAttribute("data-n");
        """
        self.assertEqual(run(script), "2")

    def test_positional_path_fallback_resolves_when_no_semantic_identity(self):
        script = """
        const btn = makeEl("button");
        const before = makeEl("main", {}, [makeEl("div", {}, [makeEl("button"), btn])]);
        const snap = M.captureFocus(before, btn);

        const nb0 = makeEl("button", { attrs: { "data-n": "0" } });
        const nb1 = makeEl("button", { attrs: { "data-n": "1" } });
        const after = makeEl("main", {}, [makeEl("div", {}, [nb0, nb1])]);
        const match = M.resolveFocusMatch(after, snap);
        return { exact: match.exact, n: match.element && match.element.getAttribute("data-n") };
        """
        self.assertEqual(run(script), {"exact": True, "n": "1"})

    def test_removed_element_falls_back_to_nearest_interactive_sibling(self):
        script = """
        const b0 = makeEl("button", { attrs: { "data-chip": "stuck" } });
        const b1 = makeEl("button", { attrs: { "data-chip": "gone" } });
        const b2 = makeEl("button", { attrs: { "data-chip": "ghost" } });
        const before = makeEl("main", {}, [makeEl("div", {}, [b0, b1, b2])]);
        const snap = M.captureFocus(before, b1);

        const n0 = makeEl("button", { attrs: { "data-chip": "stuck" } });
        const n2 = makeEl("button", { attrs: { "data-chip": "ghost" } });
        const after = makeEl("main", {}, [makeEl("div", {}, [n0, n2])]);
        const match = M.resolveFocusMatch(after, snap);
        return { exact: match.exact, chip: match.element && match.element.getAttribute("data-chip") };
        """
        self.assertEqual(run(script), {"exact": False, "chip": "ghost"})

    def test_removed_controls_fall_back_to_section_heading_then_main(self):
        script = """
        const btn = makeEl("button", { attrs: { "data-mark-seen": "all" } });
        const secBefore = makeEl("section", {}, [makeEl("h2", { id: "sec-h" }), btn]);
        const before = makeEl("main", { id: "main" }, [secBefore]);
        const snap = M.captureFocus(before, btn);

        const h2 = makeEl("h2", { id: "sec-h" });
        const afterWithHeading = makeEl("main", { id: "main" }, [makeEl("section", {}, [h2])]);
        const hitHeading = M.restoreFocus(afterWithHeading, snap);

        const afterEmpty = makeEl("main", { id: "main" }, [makeEl("p")]);
        const hitMain = M.restoreFocus(afterEmpty, snap);

        return {
          headingId: hitHeading && hitHeading.id,
          headingTabindex: h2.getAttribute("tabindex"),
          headingPreventScroll: h2.focusCalls,
          mainId: hitMain && hitMain.id,
          mainTabindex: afterEmpty.getAttribute("tabindex"),
        };
        """
        got = run(script)
        self.assertEqual(got["headingId"], "sec-h")
        self.assertEqual(got["headingTabindex"], "-1")
        self.assertEqual(got["headingPreventScroll"], [{"preventScroll": True}])
        self.assertEqual(got["mainId"], "main")
        self.assertEqual(got["mainTabindex"], "-1")

    def test_restore_focus_preserves_caret_only_on_exact_match(self):
        script = """
        const inp = makeEl("input", { id: "ro-filter", selectionStart: 3, selectionEnd: 7 });
        const before = makeEl("main", {}, [inp]);
        const snap = M.captureFocus(before, inp);

        const inp2 = makeEl("input", { id: "ro-filter", selectionStart: 0, selectionEnd: 0 });
        const afterExact = makeEl("main", {}, [inp2]);
        M.restoreFocus(afterExact, snap);

        const other = makeEl("input", { id: "other", selectionStart: 0, selectionEnd: 0 });
        const afterFallback = makeEl("main", {}, [other]);
        M.restoreFocus(afterFallback, snap);

        return {
          exactFocus: inp2.focusCalls,
          exactSelection: inp2.selectionCalls,
          fallbackFocus: other.focusCalls,
          fallbackSelection: other.selectionCalls,
        };
        """
        got = run(script)
        self.assertEqual(got["exactFocus"], [{"preventScroll": True}])
        self.assertEqual(got["exactSelection"], [[3, 7]])
        self.assertEqual(got["fallbackFocus"], [{"preventScroll": True}])
        self.assertEqual(got["fallbackSelection"], [])


@NODE
class RedrawHandoffAndJump(unittest.TestCase):
    def test_redraw_with_focus_preserves_chip_and_supports_explicit_target(self):
        script = """
        const chip = makeEl("button", { attrs: { "data-gc-kind": "upgrades" } });
        const region = makeEl("div", {}, [chip]);
        const doc = { activeElement: chip };

        let newChip;
        M.redrawWithFocus(region, () => {
          newChip = makeEl("button", { attrs: { "data-gc-kind": "upgrades" } });
          newChip.parentElement = region;
          region.children = [newChip];
        }, { document: doc });

        const more = makeEl("button", { attrs: { "data-more": "feed" } });
        const feed = makeEl("div", {}, [more]);
        const doc2 = { activeElement: more };
        let firstNew;
        M.redrawWithFocus(feed, () => {
          firstNew = makeEl("a", { attrs: { href: "#/r/1" } });
          firstNew.parentElement = feed;
          feed.children = [firstNew];
        }, { document: doc2, target: () => firstNew });

        const outsideDoc = { activeElement: makeEl("input", { id: "outside" }) };
        let untouched;
        M.redrawWithFocus(region, () => {
          untouched = makeEl("button", { attrs: { "data-gc-kind": "upgrades" } });
          untouched.parentElement = region;
          region.children = [untouched];
        }, { document: outsideDoc });

        return {
          chipFocused: newChip.focusCalls,
          firstNewFocused: firstNew.focusCalls,
          outsideUntouched: untouched.focusCalls,
        };
        """
        got = run(script)
        self.assertEqual(got["chipFocused"], [{"preventScroll": True}])
        self.assertEqual(got["firstNewFocused"], [{"preventScroll": True}])
        self.assertEqual(got["outsideUntouched"], [])

    def test_handoff_focus_handles_video_and_non_interactive_rows_and_fallback(self):
        script = """
        const video = makeEl("video", { controls: true });
        M.handoffFocus(video, null);

        const row = makeEl("div", { attrs: { "data-act-row": "1" } });
        M.handoffFocus(row, null);

        const hiddenTarget = makeEl("div", { hidden: true });
        const fallback = makeEl("button", { attrs: { "data-act-filter": "all" } });
        M.handoffFocus(hiddenTarget, fallback);

        return {
          videoFocused: video.focusCalls,
          videoTabindex: video.getAttribute("tabindex"),
          rowFocused: row.focusCalls,
          rowTabindex: row.getAttribute("tabindex"),
          hiddenFocused: hiddenTarget.focusCalls,
          fallbackFocused: fallback.focusCalls,
        };
        """
        got = run(script)
        self.assertEqual(got["videoFocused"], [{"preventScroll": True}])
        self.assertIsNone(got["videoTabindex"])
        self.assertEqual(got["rowFocused"], [{"preventScroll": True}])
        self.assertEqual(got["rowTabindex"], "-1")
        self.assertEqual(got["hiddenFocused"], [])
        self.assertEqual(got["fallbackFocused"], [{"preventScroll": True}])

    def test_jump_to_target_respects_reduced_motion_and_sets_tabindex_minus_one(self):
        script = """
        const sec = makeEl("section", { id: "sv-live" });
        const winReduced = { matchMedia: () => ({ matches: true }) };
        M.jumpToTarget(sec, { smooth: true, window: winReduced });

        const sec2 = makeEl("section", { id: "armory-Zug" });
        const winMotion = { matchMedia: () => ({ matches: false }) };
        M.jumpToTarget(sec2, { smooth: true, block: "start", inline: "start", window: winMotion });

        return {
          reducedScroll: sec.scrollCalls,
          reducedFocus: sec.focusCalls,
          reducedTabindex: sec.getAttribute("tabindex"),
          motionScroll: sec2.scrollCalls,
          motionFocus: sec2.focusCalls,
          motionTabindex: sec2.getAttribute("tabindex"),
        };
        """
        got = run(script)
        self.assertEqual(got["reducedScroll"], [{"behavior": "auto", "block": "start"}])
        self.assertEqual(got["reducedFocus"], [{"preventScroll": True}])
        self.assertEqual(got["reducedTabindex"], "-1")
        self.assertEqual(
            got["motionScroll"],
            [{"behavior": "smooth", "block": "start", "inline": "start"}],
        )
        self.assertEqual(got["motionFocus"], [{"preventScroll": True}])
        self.assertEqual(got["motionTabindex"], "-1")


class FocusWiringAndGuardrails(unittest.TestCase):
    def test_main_uses_shared_focus_capture_and_restore(self):
        src = (APP / "main.js").read_text(encoding="utf-8")
        self.assertIn('from "./focus.js"', src)
        self.assertIn("captureFocus(main, document.activeElement)", src)
        self.assertIn("restoreFocus(main, focusSnap)", src)

    def test_local_redraw_views_use_redraw_with_focus(self):
        for rel in (
            "views/gearchanges.js",
            "views/guild.js",
            "views/quests.js",
            "views/members.js",
        ):
            src = (APP / rel).read_text(encoding="utf-8")
            with self.subTest(path=rel):
                self.assertIn("redrawWithFocus", src)

    def test_replaced_and_hidden_controls_use_handoff_focus(self):
        for rel in ("views/member.js", "views/_clips.js"):
            src = (APP / rel).read_text(encoding="utf-8")
            with self.subTest(path=rel):
                self.assertIn("handoffFocus", src)

    def test_in_page_jump_views_use_jump_to_target_without_ad_hoc_scroll(self):
        for rel in (
            "views/server.js",
            "views/_spectate.js",
            "views/guild.js",
            "views/gear.js",
            "views/economy.js",
        ):
            src = (APP / rel).read_text(encoding="utf-8")
            with self.subTest(path=rel):
                self.assertIn("jumpToTarget", src)
                self.assertNotIn("scrollIntoView", src)

    def test_focus_helper_never_blurs_or_assigns_positive_tabindex(self):
        src = (APP / "focus.js").read_text(encoding="utf-8")
        self.assertNotIn(".blur(", src)
        self.assertIsNone(re.search(r'tabindex["\'],\s*["\']?[1-9]', src))

    def test_app_css_keeps_focus_visible_and_scroll_padding_for_sticky_headers(self):
        css = (APP / "app.css").read_text(encoding="utf-8")
        self.assertIn(":focus-visible { outline: 2px solid var(--color-accent);", css)
        self.assertIn("scroll-padding-top:", css)


if __name__ == "__main__":
    unittest.main()
