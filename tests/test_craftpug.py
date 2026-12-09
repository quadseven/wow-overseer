"""Holds the gap pug's grouping and its order precedence to the rules.

WHY THIS SUITE EXISTS. craftpug answers "who groups for the trip while the
gap holds", and every name in its payloads is a body the family owns: the
head's time is the raid's, a member on any job is already spoken for by the
profession loop, and a member on a raid job is the freeze #3765 records. The
tests below hold the grouping rules (the head never leads, the highest trade
leads, only free mates join, the party cap, one trip per member) and the one
precedence rule (an order always wins; a queued order waiting for the craft
turn does not end the gap) against one family fixture, then sweep every
payload the planner can emit to prove no raid-job member is ever named.
"""

import unittest

import craftpug
import jobs

NOW = 10_000

# THE FAMILY. Cave is the raid head (the ticket's family); Ugga is his master
# alchemist at 91 (the live read of 2026-12-09); Rok is frozen on the raid
# job; Zug carries a profession-loop job; Mog, Dak, Fal, Hark and Lun are the
# five free guildmates - one more than a party can hold, so the cap bites.
ROSTER = {
    "Cave": "",
    "Ugga": "",
    "Rok": "raid:moltencore",
    "Zug": "train",
    "Mog": "",
    "Dak": "",
    "Fal": "",
    "Hark": "",
    "Lun": "",
}
TRADES = {"Cave": 40, "Ugga": 91, "Rok": 30}


def facts(**kw):
    base = dict(
        now=NOW,
        order_live=False,
        order_queued=False,
        gap_live=True,
        jobs=dict(ROSTER),
        head="Cave",
        trades=dict(TRADES),
        trade="alchemy",
        kind="hunt",
        aim="Lower Blackrock Spire",
    )
    base.update(kw)
    return craftpug.Facts(**base)


class TestGrouping(unittest.TestCase):
    def test_the_master_crafter_leads_and_never_the_head(self):
        got = craftpug.plan(facts())
        self.assertEqual(got.word, craftpug.FORM)
        self.assertEqual(got.trip.leader, "Ugga")
        # Even with the head holding a trade value, the head is never the
        # leader and never a helper.
        self.assertNotIn("Cave", got.trip.names())

    def test_ties_break_by_name(self):
        got = craftpug.plan(facts(trades={"Cave": 91, "Bonk": 91, "Ard": 91}))
        self.assertEqual(got.word, craftpug.FORM)
        self.assertEqual(got.trip.leader, "Ard")

    def test_a_gap_job_does_not_bar_the_leader(self):
        # The trip IS the master crafter's gap work; a profession-loop word on
        # them is not the freeze.
        got = craftpug.plan(facts(jobs=dict(ROSTER, Ugga="train")))
        self.assertEqual(got.word, craftpug.FORM)
        self.assertEqual(got.trip.leader, "Ugga")

    def test_a_raid_job_bars_the_leader(self):
        got = craftpug.plan(facts(jobs=dict(ROSTER, Ugga="raid:moltencore")))
        # Ugga is out; no other alchemist may lead, so nothing forms.
        self.assertEqual(got.word, craftpug.NONE)
        # With a second crafter the next-highest leads instead.
        got = craftpug.plan(
            facts(
                jobs=dict(ROSTER, Ugga="raid:moltencore"), trades=dict(TRADES, Dak=50)
            )
        )
        self.assertEqual(got.word, craftpug.FORM)
        self.assertEqual(got.trip.leader, "Dak")

    def test_only_free_mates_join(self):
        got = craftpug.plan(facts())
        self.assertEqual(got.word, craftpug.FORM)
        self.assertNotIn("Rok", got.trip.helpers, "a raid-job member was named")
        self.assertNotIn("Zug", got.trip.helpers, "a member on any job was named")

    def test_the_party_cap_is_the_games_five(self):
        got = craftpug.plan(facts())
        self.assertEqual(got.word, craftpug.FORM)
        self.assertEqual(len(got.trip.names()), craftpug.MAX_TRIP_MEMBERS)
        # Alphabetical, so two passes over the same facts agree: of the five
        # free mates, the first four by name come along and Lun... Mog waits.
        self.assertEqual(got.trip.helpers, ("Dak", "Fal", "Hark", "Lun"))

    def test_one_trip_per_member(self):
        taken = frozenset({"Ugga", "Mog"})
        got = craftpug.plan(facts(), taken=taken)
        # The master is already on another trip: he cannot lead again, and no
        # other alchemist may lead, so nothing forms.
        self.assertEqual(got.word, craftpug.NONE)
        got = craftpug.plan(
            facts(trades=dict(TRADES, Dak=50)), taken=frozenset({"Ugga", "Mog"})
        )
        self.assertEqual(got.word, craftpug.FORM)
        self.assertEqual(got.trip.leader, "Dak")
        self.assertNotIn("Mog", got.trip.names())

    def test_no_crafter_no_form(self):
        got = craftpug.plan(facts(trades={"Cave": 91}))
        self.assertEqual(got.word, craftpug.NONE)
        got = craftpug.plan(facts(trades={}))
        self.assertEqual(got.word, craftpug.NONE)

    def test_the_payload_carries_the_trips_purpose(self):
        got = craftpug.plan(facts(kind="gather", aim="Icecap, Winterspring"))
        self.assertEqual(got.trip.kind, "gather")
        self.assertEqual(got.trip.aim, "Icecap, Winterspring")
        self.assertEqual(got.trip.names()[0], "Ugga")

    def test_two_passes_agree(self):
        self.assertEqual(craftpug.plan(facts()), craftpug.plan(facts()))


class TestPrecedence(unittest.TestCase):
    def test_a_live_order_forms_nothing(self):
        got = craftpug.plan(facts(order_live=True))
        self.assertEqual(got.word, craftpug.NONE)

    def test_a_live_order_ends_a_live_trip(self):
        state = craftpug.TripState("Ugga", ("Mog", "Dak"), formed=NOW - 60)
        got = craftpug.plan(facts(order_live=True), state)
        self.assertEqual(got.word, craftpug.DISBAND)

    def test_no_gap_no_form(self):
        got = craftpug.plan(facts(gap_live=False))
        self.assertEqual(got.word, craftpug.NONE)

    def test_a_trip_cannot_outlive_the_gap(self):
        state = craftpug.TripState("Ugga", ("Mog",), formed=NOW - 60)
        got = craftpug.plan(facts(gap_live=False), state)
        self.assertEqual(got.word, craftpug.DISBAND)

    def test_a_fresh_trip_holds(self):
        state = craftpug.TripState("Ugga", ("Mog",), formed=NOW - 600)
        got = craftpug.plan(facts(), state)
        self.assertEqual(got.word, craftpug.HOLD)

    def test_a_stale_trip_disbands_at_the_cap(self):
        state = craftpug.TripState(
            "Ugga", ("Mog",), formed=NOW - craftpug.PARTY_SECONDS
        )
        got = craftpug.plan(facts(), state)
        self.assertEqual(got.word, craftpug.DISBAND)

    def test_a_queued_order_does_not_end_the_gap(self):
        # Back-to-back orders: the next order waits for the craft turn, the
        # gap rule keeps the gap, and both a form and a hold ride it.
        got = craftpug.plan(facts(order_queued=True))
        self.assertEqual(got.word, craftpug.FORM)
        state = craftpug.TripState("Ugga", ("Mog",), formed=NOW - 600)
        got = craftpug.plan(facts(order_queued=True), state)
        self.assertEqual(got.word, craftpug.HOLD)

    def test_the_order_beats_a_stale_trip_too(self):
        # Precedence order: the order check runs before the expiry check.
        state = craftpug.TripState("Ugga", (), formed=0)
        got = craftpug.plan(facts(order_live=True, now=NOW + 9000), state)
        self.assertEqual(got.word, craftpug.DISBAND)


class TestNoRaidJobPayloads(unittest.TestCase):
    """The sweep: no payload ever names a member whose job is a raid job."""

    def test_no_trip_names_a_raid_job_member(self):
        jobs_by_name = dict(ROSTER)
        raid_members = frozenset(
            name for name, job in jobs_by_name.items() if jobs.is_raid_job(job)
        )
        self.assertTrue(raid_members, "the fixture lost its frozen member")
        checked = 0
        for order_live in (False, True):
            for order_queued in (False, True):
                for gap_live in (False, True):
                    for leader_job in ("", "train", "raid:moltencore"):
                        table = dict(jobs_by_name, Ugga=leader_job)
                        for state in (
                            None,
                            craftpug.TripState("Ugga", ("Mog", "Rok"), formed=NOW - 10),
                            craftpug.TripState("Zug", ("Lun",), formed=NOW - 9000),
                        ):
                            for taken in (frozenset(), frozenset({"Mog"})):
                                got = craftpug.plan(
                                    facts(
                                        order_live=order_live,
                                        order_queued=order_queued,
                                        gap_live=gap_live,
                                        jobs=table,
                                    ),
                                    state,
                                    taken=taken,
                                )
                                checked += 1
                                if got.trip is not None:
                                    for name in got.trip.names():
                                        self.assertNotIn(name, raid_members, name)
                                        self.assertFalse(
                                            jobs.is_raid_job(table.get(name, "")),
                                            "%s named with a raid job" % name,
                                        )
                                        if name != got.trip.leader:
                                            # The leader may carry a gap job
                                            # (the trip IS his gap work);
                                            # every helper must be free.
                                            self.assertEqual(
                                                table.get(name, ""),
                                                "",
                                                "%s named with a job word" % name,
                                            )
        self.assertGreater(checked, 100)

    def test_a_mid_trip_freeze_disbands(self):
        # A trip the caller still believes is live whose member the raid just
        # froze: the disband answer ends it even though the gap still holds.
        state = craftpug.TripState("Ugga", ("Mog", "Rok"), formed=NOW - 10)
        got = craftpug.plan(facts(), state)
        self.assertEqual(got.word, craftpug.DISBAND)
        self.assertIn("Rok", got.why)


if __name__ == "__main__":
    unittest.main()
