"""Desktop member upgrades retain their grid after visiting the Raid route."""

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class UpgradeGridIsolation(unittest.TestCase):
    def test_raid_styles_cannot_redefine_the_members_upgrade_row(self):
        # Route styles remain loaded after navigation. Raid styles must not
        # redefine the Members upgrades table or row classes.
        members = (ROOT / "app/views/members.css").read_text()
        raid = (ROOT / "app/views/raid.css").read_text()
        self.assertRegex(members, r"\.up-table\s*\{[^}]*table-layout:\s*fixed")
        rules = re.findall(r"([^{}]+)\{([^{}]*)\}", raid)
        selectors = [s.strip() for head, _ in rules for s in head.split(",")]
        self.assertFalse(
            [s for s in selectors if re.match(r"^\.up-(?:row|table)(?:\s|[{:>]|$)", s)],
            "Raid table styles must not match the Members upgrade table",
        )

    def test_raid_column_headings_can_wrap_inside_the_content_width(self):
        # The shared table header forbids wrapping; the expanded
        # roster otherwise grows beyond the content area at 1280 pixels.
        raid = (ROOT / "app/views/raid.css").read_text()
        self.assertRegex(raid, r"\.raid-table th\s*\{[^}]*white-space:\s*normal")
