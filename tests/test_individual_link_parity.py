"""individual.links agrees with the pinned module's IsLinkingJob (#2405).

The bridge and mod-overseer each decide which job links a family again
(individual.links here, OverseerDecisions::IsLinkingJob in the module). If they
disagree, the bridge writes per-member aims for a family the module holds in
formation, or the reverse. This reads the module's rule as text from the pinned
submodule, so a change to it on either side fails here until the other follows.
"""

from __future__ import annotations

import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import individual  # noqa: E402
import jobs  # noqa: E402

DECISIONS_CPP = ROOT / "mod-overseer" / "src" / "overseer_decisions.cpp"
DECISIONS_H = ROOT / "mod-overseer" / "src" / "overseer_decisions.h"

# The module's rule, as it reads at the pin: trim, lower-case, then one of
# these three tests. Each entry is the C++ text the body must hold.
MODULE_TESTS = (
    'value == "dungeon"',
    'value.rfind("dungeon:", 0) == 0',
    "value.rfind(RAID_JOB_PREFIX, 0) == 0",
)

SAMPLES = (
    "dungeon",
    "dungeon:deadmines",
    "  Dungeon:Shadowfang ",
    "raid:moltencore",
    "RAID:onyxia",
    "raid prep",
    "town run",
    "quest",
    "farm:mining",
    "dungeons",
    "",
    None,
)


def _body(text: str, name: str) -> str:
    """The body of the free function `bool <name>(...)`, braces balanced."""
    start = re.search(r"\bbool\s+%s\s*\([^)]*\)\s*\{" % re.escape(name), text)
    if start is None:
        raise AssertionError("%s is not defined in %s" % (name, DECISIONS_CPP))
    depth, i = 1, start.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    return text[start.end() : i - 1]


def _module_rule(job) -> bool:
    """The module's IsLinkingJob, written out in Python from MODULE_TESTS."""
    value = str(job or "").strip(" \t").lower()
    return (
        value == "dungeon"
        or value.startswith("dungeon:")
        or value.startswith(jobs.RAID_PREFIX)
    )


class LinkParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = _body(DECISIONS_CPP.read_text(encoding="utf-8"), "IsLinkingJob")

    def test_the_module_rule_is_the_three_tests_this_file_names(self):
        flat = " ".join(self.body.split())
        for test in MODULE_TESTS:
            self.assertIn(test, flat)
        returned = flat.split("return value", 1)[1]
        self.assertEqual(returned.count("||"), len(MODULE_TESTS) - 1, flat)

    def test_the_raid_prefix_is_the_same_on_both_sides(self):
        header = DECISIONS_H.read_text(encoding="utf-8")
        found = re.search(r'RAID_JOB_PREFIX\[\]\s*=\s*"([^"]*)"', header)
        self.assertIsNotNone(found, "RAID_JOB_PREFIX is not declared in the header")
        self.assertEqual(found.group(1), jobs.RAID_PREFIX)

    def test_the_bridge_links_exactly_what_the_module_links(self):
        for job in SAMPLES:
            self.assertEqual(individual.links(job), _module_rule(job), repr(job))


if __name__ == "__main__":
    unittest.main()
