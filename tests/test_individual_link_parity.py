"""individual.links names the same jobs as mod-overseer's IsLinkingJob (#2405).

The bridge decides a family is linked (one formation, one job) with
`individual.links`; the module decides the same thing with
`OverseerDecisions::IsLinkingJob`. If the two drift, one side walks members on
their own errands while the other holds them in formation. This test reads the
module's rule from the pinned submodule as text, rebuilds it from its literals,
and checks the bridge's answer on every job shape the two must agree on. A
change to either rule without the other fails here, in the same change that
bumps the pin.
"""

import re
import unittest

import individual
import jobs
import modsource

DECISIONS = modsource.read(modsource.DECISIONS)
DECISIONS_H = modsource.read(modsource.DECISIONS_H)

JOBS = [
    "dungeon",
    "Dungeon",
    "  dungeon  ",
    "dungeon:brd",
    "DUNGEON:Lower-Blackrock-Spire",
    "dungeonx",
    "dungeons:brd",
    "raid:moltencore",
    " RAID:moltencore ",
    "raid",
    "raidx:moltencore",
    "quest",
    "craft",
    "farm:mining",
    "",
    " ",
]


def _module_rule():
    """The module's IsLinkingJob, rebuilt from the literals it compares with."""
    match = re.search(
        r"bool IsLinkingJob\(std::string const& job\)\s*\{(?P<body>.*?)\n\}",
        DECISIONS,
        re.S,
    )
    assert match, "IsLinkingJob not found in the pinned overseer_decisions.cpp"
    body = match.group("body")
    exact = re.findall(r'value == "([^"]+)"', body)
    prefixes = re.findall(r'value\.rfind\("([^"]+)", 0\) == 0', body)
    named = re.findall(r"value\.rfind\(([A-Z_]+), 0\) == 0", body)
    for name in named:
        const = re.search(r"constexpr char %s\[\] = \"([^\"]+)\";" % name, DECISIONS_H)
        assert const, "%s not found in overseer_decisions.h" % name
        prefixes.append(const.group(1))
    # The C++ trims spaces and tabs and lowercases before comparing.
    lowered = "tolower" in body
    trimmed = 'find_first_not_of(" \\t")' in body

    def rule(job: str) -> bool:
        value = job.strip(" \t") if trimmed else job
        value = value.lower() if lowered else value
        return value in exact or any(value.startswith(p) for p in prefixes)

    return rule, exact, prefixes


class TheTwoLinkRulesAgree(unittest.TestCase):
    def test_the_module_rule_is_read_from_the_pin(self):
        _, exact, prefixes = _module_rule()
        self.assertEqual(exact, ["dungeon"])
        self.assertEqual(sorted(prefixes), ["dungeon:", "raid:"])

    def test_the_raid_prefix_is_the_same_on_both_sides(self):
        _, _, prefixes = _module_rule()
        self.assertIn(jobs.RAID_PREFIX, prefixes)

    def test_every_job_shape_gets_the_same_answer(self):
        rule, _, _ = _module_rule()
        for job in JOBS:
            with self.subTest(job=job):
                self.assertEqual(individual.links(job), rule(job))


if __name__ == "__main__":
    unittest.main()
