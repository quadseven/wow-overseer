"""A vendor walk still closing distance keeps the column from gathering (#4185).

Measured on wow-dev 2026-12-11, after #4165 shipped, in the same second:

    20:57:57 town slot: gather takes the traveller Grug from economy:
             'vendor' has held the family's one travel column for 892s, past
             its 300s lease, and an errand that cannot finish must not hold it
             for ever (infra#3703)
    20:57:52 gather: Grog at 0 free bag slot(s), at or below 3, so a
             gathering walk yields the travel column to the vendor and bank
             trips

Gathering yields the column to the vendor and bank trips (#170), so taking it
off a vendor walk that is still getting nearer hands it to a pass that defers
to that very walk, and no family reached a vendor. The lease still ends an
errand that is not closing: that is infra#3703's rule and the second test.
"""

import unittest

import townslot

AIM = "at:0:-4884.7,-3813.8,304.1"


def economy(aim):
    """The releasable predicate: economy keywords and ground aims."""
    return aim in ("vendor", "banker", "repair") or str(aim).startswith("at:")


def vendor_walk(yards_by_time):
    """A slot whose economy pass took 'vendor' and re-asked at each time."""
    slot = townslot.Slot(releasable=economy, long_leases={"gather": 1500.0})
    column = ""
    for now, yards in yards_by_time:
        decision = slot.want(
            claimant="economy",
            character="Grug",
            aim="vendor",
            leader="Grug",
            column=column,
            retaskable=("", "vendor"),
            now=now,
            urgent=True,
            closing_yards=yards,
        )
        assert decision.granted, decision.reason
        slot.settle(decision, True, now)
        column = "vendor"
    return slot


def gather_asks(slot, now):
    return slot.want(
        claimant="gather",
        character="Grug",
        aim=AIM,
        leader="Grug",
        column="vendor",
        retaskable=("", AIM),
        now=now,
    )


class AVendorWalkStillClosingKeepsTheColumn(unittest.TestCase):
    def test_gathering_does_not_take_a_closing_vendor_walk_past_its_lease(self):
        slot = vendor_walk([(0.0, 2400.0), (300.0, 1700.0), (600.0, 900.0),
                            (850.0, 300.0)])
        decision = gather_asks(slot, 892.0)
        self.assertEqual(townslot.SLOT_WAIT, decision.verdict, decision.reason)
        self.assertIsNone(decision.release)
        self.assertEqual("economy", slot.holder.claimant)
        self.assertIn("closing", decision.reason)


class AStalledErrandStillYields(unittest.TestCase):
    def test_a_vendor_walk_that_gains_nothing_for_the_stall_window_is_taken(self):
        slot = vendor_walk([(0.0, 2400.0), (300.0, 2400.0), (600.0, 2399.0),
                            (850.0, 2400.0)])
        decision = gather_asks(slot, 892.0)
        self.assertEqual(townslot.SLOT_PREEMPT, decision.verdict, decision.reason)
        self.assertEqual("vendor", decision.release.aim)

    def test_a_vendor_walk_with_no_reading_keeps_the_plain_lease(self):
        slot = vendor_walk([(0.0, None), (850.0, None)])
        decision = gather_asks(slot, 892.0)
        self.assertEqual(townslot.SLOT_PREEMPT, decision.verdict, decision.reason)


if __name__ == "__main__":
    unittest.main()
