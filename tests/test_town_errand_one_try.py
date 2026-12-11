"""A town errand whose walk never lands is one try, then the campaign (#4106).

wow-dev 2026-12-11: Tug's family was held at the dungeon door for bag room,
with two members at 0 free slots. The bag-room errand aimed the leader at an
auctioneer for its listings, the module kept the leader on a fetch for a
member who could not come back alone, mail and the guild bank were refused
the traveller while the errand held it, and the walk was released unlanded
after GO_SECONDS. The one-errand-per-run wait (#3066) let a member with no
free slot skip it, so the same errand could start again UNLANDED_RETRY_SECONDS
later, and the family made no progress for 8.5 hours. The test names and
numbers follow that cycle; the positions are invented.
"""

import pathlib
import unittest

import townerrand as te

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)
AUCTIONEER = {
    "map_id": 0,
    "x": -8821.5,
    "y": 659.9,
    "z": 97.5,
    "place": "the auctioneer Auctioneer Fitch",
}
# Ot and Trog at 0 free slots, Tork at 2, Tug at 7, Utta at 1 (12:20Z).
FREE = {"Ot": 0, "Tork": 2, "Trog": 0, "Tug": 7, "Utta": 1}


def unlanded_errand():
    """The bag-room errand at the auctioneer, walked tick by tick until the
    walk is released: the leader inches about on the module's fetch, so the
    stall bound never trips, and the aim is lost twice to the lease handover
    (12:55 and 13:02 'the column was free')."""
    state = te.start(0.0, AUCTIONEER, te.BAG_PRESSURE_WHY)
    state = te.aimed(state)
    yards = 900.0
    line = ""
    for tick in range(1, 200):
        now = tick * 30.0
        yards -= 21.0 if tick % 15 == 0 else 0.0
        state, line = te.advance(
            state,
            now,
            leader_at_hub=False,
            bag_pressure_needed=True,
            stalled=te.HOLD_CEILING_SECONDS + now,
            hub_yards=yards,
            aim_lost=tick in (25, 34),
        )
        if not state.active:
            return state, line
    raise AssertionError("the errand never ended: %r" % (state,))


class OneTryThenTheCampaign(unittest.TestCase):
    def test_the_walk_is_released_unlanded_at_its_bound(self):
        state, line = unlanded_errand()
        self.assertEqual(te.DONE, state.phase)
        self.assertTrue(state.unlanded, line)
        self.assertIn(te.DID_NOT_LAND, line)
        self.assertEqual(te.GO_SECONDS, state.ended)

    def test_the_errand_still_asks_to_go_again(self):
        # The ask itself is unchanged: the hold still wants bag room.
        state, _line = unlanded_errand()
        why = te.should_start(
            state,
            now=state.ended + te.UNLANDED_RETRY_SECONDS + 1,
            in_run=False,
            mail_gear={"Tork": 1},
            facts={},
            bag_pressure_needed=True,
        )
        self.assertEqual(te.BAG_PRESSURE_WHY, why)

    def test_a_member_with_no_room_does_not_restart_an_unlanded_errand(self):
        state, _line = unlanded_errand()
        no_room = any(free <= 0 for free in FREE.values())
        self.assertTrue(no_room)
        for gap in (te.UNLANDED_RETRY_SECONDS + 1, te.RUN_WAIT_SECONDS - 1):
            until = te.run_wait_until(
                state, state.ended + gap, run_queued=True, no_room=no_room
            )
            self.assertEqual(state.ended + te.RUN_WAIT_SECONDS, until, gap)

    def test_the_wait_is_bounded(self):
        state, _line = unlanded_errand()
        self.assertEqual(
            0.0,
            te.run_wait_until(
                state,
                state.ended + te.RUN_WAIT_SECONDS + 1,
                run_queued=True,
                no_room=True,
            ),
        )

    def test_a_run_since_ends_the_wait(self):
        state, _line = unlanded_errand()
        self.assertEqual(
            0.0,
            te.run_wait_until(
                te.note_run(state),
                state.ended + 60.0,
                run_queued=True,
                no_room=True,
            ),
        )

    def test_a_landed_errand_keeps_the_no_room_retry(self):
        # #3066: an errand that reached its counter and still left a member
        # with no free slot may go again at once.
        state = te.start(0.0, AUCTIONEER, te.BAG_PRESSURE_WHY)
        done, _line = te.advance(state, 10.0, in_run=True)
        self.assertFalse(done.unlanded)
        self.assertEqual(
            0.0, te.run_wait_until(done, 70.0, run_queued=True, no_room=True)
        )


class TheCauseIsNamed(unittest.TestCase):
    def test_the_modules_other_walk_is_named(self):
        said = te.unlanded_cause("Tug", "fetch", True)
        self.assertIn("Tug", said)
        self.assertIn("'fetch'", said)

    def test_a_book_on_the_errand_walk_names_the_walk_itself(self):
        said = te.unlanded_cause("Tug", te.WALKING_KIND, True)
        self.assertIn("errand walk", said)
        self.assertNotIn("'%s'" % te.WALKING_KIND, said)

    def test_a_stale_or_silent_book_says_so(self):
        for kind, fresh in (("fetch", False), ("none", True), ("", True)):
            said = te.unlanded_cause("Tug", kind, fresh)
            self.assertIn("no fresh", said, (kind, fresh))

    def test_the_bridge_says_it_on_an_unlanded_release(self):
        self.assertTrue("townerrand.unlanded_cause(" in BRIDGE)


if __name__ == "__main__":
    unittest.main()
