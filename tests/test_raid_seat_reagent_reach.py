"""A raid seat at the cap looks for its class reagents as far as a mage walks.

WHY THIS EXISTS. Most reagents are sold in the capitals and a few towns, and a
guild member looked 1,500 yards around itself. A raid seat stands farther out
nearly always, so its step was never ordered however much gold it held: a
shaman went into the raid without the item that brings it back from death.
"""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

import classreagents
import guildjobs
import restsupply
from test_class_reagents import ANKH, REINCARNATION, _load_bridge, _shaman

SEAT = "Mukwa"


def shaman(name=SEAT, level=60):
    return _shaman(name=name, level=level)


class HowFarItLooks(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(restsupply, "RAID_SEATS", frozenset({SEAT}))
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_raid_seat_at_the_cap_looks_as_far_as_a_mage_walks(self):
        self.assertEqual(
            classreagents.OWN_WALK_YARDS, guildjobs.reagent_vendor_yards(shaman())
        )

    def test_a_seat_still_levelling_and_everybody_else_look_as_before(self):
        near = guildjobs.GUILD_GEAR_VENDOR_YARDS
        self.assertEqual(near, guildjobs.reagent_vendor_yards(shaman(level=59)))
        self.assertEqual(near, guildjobs.reagent_vendor_yards(shaman("Zinnby")))

    def test_the_vendor_read_asks_with_each_members_own_reach(self):
        bridge = _load_bridge()
        asked = {}

        def vendors(here, _entries, yards):
            asked[here.name] = yards
            return []

        client = object.__new__(bridge.Bridge)
        with (
            mock.patch.object(
                bridge, "_fetch_sold_reagent_entries", lambda _e: frozenset({ANKH})
            ),
            mock.patch.object(bridge, "_fetch_class_reagent_vendors", vendors),
        ):
            asyncio.run(
                client._job_class_reagent_offers(
                    [shaman(), shaman("Zinnby")],
                    (),
                    {REINCARNATION: ((ANKH, 1),)},
                )
            )
        self.assertEqual(
            {
                SEAT: classreagents.OWN_WALK_YARDS,
                "Zinnby": guildjobs.GUILD_GEAR_VENDOR_YARDS,
            },
            asked,
        )


if __name__ == "__main__":
    unittest.main()
