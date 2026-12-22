"""The pass that owns the traveller does not queue behind one it holds back (#4106).

A town errand reserved the leader, so the auction pass was refused the slot. The
errand's own ask was then refused because the auction pass had waited longer, and
the aim both waited on was a leftover `banker` whose writer nobody knew, which an
urgent ask may not cut short. Neither pass could take the leader, so the errand's
walk was never written and the errand gave up ten minutes later.

The asks and their seconds are the ones the bridge logged; the names and the
places are invented.
"""

import unittest

import townslot

LEADER = "Leader"
MAILBOX = "at:0:100.0,200.0,30.0"
ERRAND, AUCTION, ECONOMY = "town errand", "auction", "economy"
AIMS = {ERRAND: MAILBOX, AUCTION: "auctioneer", ECONOMY: "vendor"}
# Seconds after the auction pass's first ask, from the log in the ticket.
RESERVED_AT = 236.0
FIRST_ASK = 273.0


class TheOwnerOfTheTraveller(unittest.TestCase):
    def setUp(self):
        self.slot = townslot.Slot(releasable=lambda aim: True)
        self.column = "banker"

    def ask(self, claimant, now, urgent=True):
        return self.slot.want(
            now=now,
            claimant=claimant,
            character=LEADER,
            aim=AIMS[claimant],
            leader=LEADER,
            column=self.column,
            retaskable=(),
            urgent=urgent,
        )

    def reserve(self, now):
        self.assertTrue(self.slot.reserve(ERRAND, now, "the family's town errand"))

    def test_the_errand_takes_the_leader_from_a_leftover_aim(self):
        self.assertEqual(self.ask(AUCTION, 0.0).verdict, townslot.SLOT_WAIT)
        self.assertEqual(self.ask(ECONOMY, 1.0).verdict, townslot.SLOT_WAIT)
        self.reserve(RESERVED_AT)

        got = self.ask(ERRAND, FIRST_ASK)

        self.assertEqual(got.verdict, townslot.SLOT_PREEMPT, got.reason)
        self.assertEqual((got.aim, got.release.aim), (MAILBOX, "banker"))

    def test_an_errand_whose_urgency_is_spent_still_takes_a_free_leader(self):
        # `fruitless` puts the errand back in the ordinary queue, where a pass
        # that had the leader last yields a free column to an older wait.
        self.column = ""
        first = self.ask(ERRAND, -10.0)
        self.slot.settle(first, True, -10.0)
        self.column = "banker"
        self.ask(AUCTION, 0.0)
        self.column = ""
        self.slot.fruitless(ERRAND, RESERVED_AT)
        self.reserve(RESERVED_AT)

        got = self.ask(ERRAND, FIRST_ASK)

        self.assertEqual(got.verdict, townslot.SLOT_TAKE, got.reason)

    def test_the_leftover_aim_keeps_its_lease(self):
        self.ask(AUCTION, 0.0)
        self.reserve(1.0)

        # An orphan bag-room aim is held for ORPHAN_GROUND_GRACE_SECONDS (120).
        self.assertEqual(self.ask(ERRAND, 119.0).verdict, townslot.SLOT_WAIT)
        self.assertEqual(self.ask(ERRAND, 121.0).verdict, townslot.SLOT_PREEMPT)

    def test_the_other_pass_still_waits_for_the_owner(self):
        self.ask(AUCTION, 0.0)
        self.reserve(RESERVED_AT)

        got = self.ask(AUCTION, 892.0)

        self.assertEqual(got.verdict, townslot.SLOT_WAIT)
        self.assertIn("town errand owns the traveller", got.reason)

    def test_a_starved_pass_still_goes_before_the_owner(self):
        # STARVED_SECONDS is an hour (#1601), and a pass past it is not held
        # back by the reservation (#2299), so it is owed the turn and takes it.
        self.ask(AUCTION, 0.0)
        self.reserve(2900.0)
        self.ask(AUCTION, 3000.0)

        errand = self.ask(ERRAND, 3601.0)
        self.assertEqual(errand.verdict, townslot.SLOT_WAIT)
        self.assertIn("auction has waited 3601s", errand.reason)
        self.assertEqual(self.ask(AUCTION, 3602.0).verdict, townslot.SLOT_PREEMPT)

    def test_without_the_reservation_the_older_wait_goes_first(self):
        self.ask(AUCTION, 0.0)

        got = self.ask(ERRAND, FIRST_ASK)

        self.assertEqual(got.verdict, townslot.SLOT_WAIT)
        self.assertIn("auction has been waiting 273s longer", got.reason)

    def test_a_lapsed_reservation_gives_no_turn(self):
        # A reservation ends after RESERVE_SECONDS, 1200.
        self.ask(AUCTION, 0.0)
        self.reserve(10.0)
        self.ask(AUCTION, 1000.0)

        got = self.ask(ERRAND, 1210.0)

        self.assertEqual(got.verdict, townslot.SLOT_WAIT)
        self.assertIn("auction has been waiting", got.reason)


if __name__ == "__main__":
    unittest.main()
