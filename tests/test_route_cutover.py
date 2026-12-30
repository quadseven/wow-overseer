"""The route cutover plan names every current surface (#4127).

docs/route-cutover.md is a plan only. It performs no cutover. This test
fails when a routed surface is missing from that plan, when a member tab
or a legacy bookmark is missing, or when a gate the ticket requires is
not stated.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLAN = ROOT / "docs" / "route-cutover.md"
SURFACES = ROOT / "tests" / "test_app_headers.py"

MEMBER_TABS = (
    "overview",
    "gear",
    "upgrades",
    "quests",
    "bags",
    "bank",
    "activity",
)
LEGACY = (
    "#watch",
    "#family",
    "#map",
    "#eye",
    "#decree",
    "#armory",
    "#bags",
    "#upgrades",
    "#lineup",
    "#trades",
    "#dungeons",
    "#guildchat",
    "#chronicle",
    "#achievements",
    "#council",
    "#aprof-",
    "#raid",
)
GATES = (
    "phone sized viewport",
    "desktop viewport",
    "real preview",
    "stale",
    "partial",
    "down",
    "unverified",
    "first paint",
    "verdict comparison",
    "own ticket",
    "Operator writes",
    "approved redesign",
)


def surface_hashes():
    """The hashes tests/test_app_headers.py already routes."""
    text = SURFACES.read_text(encoding="utf-8")
    block = text.split("SURFACES = [", 1)[1].split("]", 1)[0]
    return re.findall(r'"((?:#/[^"]+))"', block)


def route_patterns(text):
    """Backticked route patterns from the plan's route table."""
    found = re.findall(r"`(#/[^`]+)`", text)
    compiled = []
    for raw in found:
        body = re.sub(r"<[^>]+>", "[^/]+", raw)
        compiled.append((raw, re.compile("^" + body + "$")))
    return compiled


class RouteCutoverPlan(unittest.TestCase):
    def test_every_routed_surface_is_listed(self):
        text = PLAN.read_text(encoding="utf-8")
        patterns = route_patterns(text)
        missing = []
        for href in surface_hashes():
            if href.startswith("#/next/"):
                continue
            if not any(rx.match(href) for _, rx in patterns):
                missing.append(href)
        self.assertEqual(missing, [], "surfaces missing from the plan")

    def test_member_tabs_and_legacy_bookmarks_are_listed(self):
        text = PLAN.read_text(encoding="utf-8")
        for tab in MEMBER_TABS:
            self.assertIn("`#/m/<name>/" + tab + "`", text)
        for old in LEGACY:
            self.assertIn(old, text)
        self.assertIn("?c=kal", text)
        self.assertIn("?c=ek", text)

    def test_each_gate_is_required_and_operator_stays(self):
        text = PLAN.read_text(encoding="utf-8")
        for phrase in GATES:
            self.assertIn(phrase, text)
        self.assertIn("rollback", text.lower())
        self.assertIn("No cutover", text)


if __name__ == "__main__":
    unittest.main()
