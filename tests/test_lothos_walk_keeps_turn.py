"""The attunement's walk keeps the leader while it closes on Lothos (#4714).

The vendor pass handed the walk back 131 yards from him, inside its own lease,
and a pass that had waited past the starvation bound then flew the leader home.
"""

import ast
import asyncio
import logging
import os
import types
import unittest

import attunestep
import claims
import townerrand
import townslot
import travel

LEADER = "Lead"
WAY = attunestep.WAY_AIM
LEASE = 781.0
VAULT = "at:0:-8902.2,621.3,100.9"
CLOSING = ((0.0, 2300.0), (240.0, 963.0), (480.0, 542.0), (720.0, 131.0))
# A town trip flies the leader back from 1,461 yards out, and it starts again.
SET_BACK = ((0.0, 3300.0), (120.0, 1461.0), (240.0, 3109.0), (420.0, 9507.0))
COMING_BACK = SET_BACK + ((600.0, 9328.0), (720.0, 7652.0))
STANDING = ((0.0, 2300.0), (240.0, 963.0), (480.0, 963.0), (720.0, 962.0))


def releasable(aim):
    return aim in ("vendor", "banker") or str(aim).startswith("at:")


def ask(slot, claimant, aim, column, now, **over):
    return slot.want(
        claimant=claimant,
        character=LEADER,
        aim=aim,
        leader=LEADER,
        column=column,
        retaskable=("", aim),
        now=now,
        **over,
    )


# Near him, then held still for a member who walks back, then let go.
HELD = ((0.0, 900.0), (240.0, 154.0), (360.0, 240.0), (480.0, 240.0), (720.0, 239.0))


def walking(readings, claimant="attunement", held=()):
    """A slot whose leader walks to Lothos, with a pass starved behind it."""
    slot = townslot.Slot(releasable=releasable, long_leases={claimant: LEASE})
    column = ""
    for now, yards in readings:
        over = {"walk_held": True} if now in held else {}
        got = ask(slot, claimant, WAY, column, now, closing_yards=yards, **over)
        assert got.granted, got.reason
        slot.settle(got, True, now)
        column = WAY
    slot._wants["guild bank"] = townslot.Want("guild bank", -4000.0, 700.0)
    return slot


class WhileItCloses(unittest.TestCase):
    def test_a_starved_pass_waits_past_the_lease(self):
        slot = walking(CLOSING)
        got = ask(slot, "guild bank", VAULT, WAY, 800.0)
        self.assertEqual(got.verdict, townslot.SLOT_WAIT, got.reason)
        self.assertIn("still closing", got.reason)

    def test_an_urgent_vendor_trip_waits_inside_it(self):
        slot = walking(CLOSING)
        slot._wants.clear()
        got = ask(slot, "economy", "vendor", WAY, 730.0, urgent=True)
        self.assertEqual(got.verdict, townslot.SLOT_WAIT, got.reason)

    def test_a_pass_that_wants_the_leader_idle_waits(self):
        def idle(slot):
            slot._wants.clear()
            return slot.want_idle(
                claimant="craft",
                character=LEADER,
                leader=LEADER,
                column=WAY,
                now=800.0,
            )

        self.assertEqual(idle(walking(CLOSING)).verdict, townslot.SLOT_WAIT)
        self.assertEqual(idle(walking(STANDING)).verdict, townslot.SLOT_CLEAR)

    def test_bag_pressure_does_not_hand_it_back(self):
        slot = walking(CLOSING)
        self.assertTrue(slot.walk_kept(WAY, 730.0))
        self.assertTrue(slot.walk_kept(WAY, 800.0))
        self.assertFalse(slot.walk_kept(VAULT, 730.0))


class AfterItWasCarriedOff(unittest.TestCase):
    def test_a_walk_that_closes_again_keeps_the_column(self):
        got = ask(walking(COMING_BACK), "guild bank", VAULT, WAY, 800.0)
        self.assertEqual(got.verdict, townslot.SLOT_WAIT, got.reason)
        self.assertIn("still closing", got.reason)

    def test_going_away_is_no_ground_gained(self):
        got = ask(walking(SET_BACK), "guild bank", VAULT, WAY, 800.0)
        self.assertEqual(got.verdict, townslot.SLOT_PREEMPT, got.reason)

    def test_a_short_step_back_does_not_move_the_mark(self):
        near = CLOSING[:2] + ((480.0, 1200.0), (720.0, 1000.0))
        got = ask(walking(near), "guild bank", VAULT, WAY, 800.0)
        self.assertEqual(got.verdict, townslot.SLOT_PREEMPT, got.reason)


class WhileTheModuleHoldsHim(unittest.TestCase):
    def bank_asks(self, now, held):
        return ask(walking(HELD, held=held), "guild bank", VAULT, WAY, now)

    def test_waiting_for_a_member_is_not_standing_still(self):
        got = self.bank_asks(800.0, (360.0, 480.0, 720.0))
        self.assertEqual(got.verdict, townslot.SLOT_WAIT, got.reason)
        self.assertIn("still closing", got.reason)

    def test_the_same_walk_with_no_hold_has_stopped(self):
        got = self.bank_asks(800.0, ())
        self.assertEqual(got.verdict, townslot.SLOT_PREEMPT, got.reason)

    def test_once_let_go_he_has_the_usual_time_to_gain_ground(self):
        got = self.bank_asks(720.0 + townslot.STALL_SECONDS, (720.0,))
        self.assertEqual(got.verdict, townslot.SLOT_PREEMPT, got.reason)

    def test_a_hold_does_not_help_any_other_walk(self):
        slot = walking(HELD, claimant="economy", held=(360.0, 480.0, 720.0))
        self.assertFalse(slot.walk_kept(WAY, 800.0))
        self.assertEqual(slot._closing[("economy", WAY)], (154.0, 240.0))


class WhenItsTurnComes(unittest.TestCase):
    """The vendor's lease is over and the guild bank has waited longer."""

    def asked(self, bank_waited, **over):
        slot = townslot.Slot(releasable=releasable)
        got = ask(slot, "economy", "vendor", "", 0.0)
        slot.settle(got, True, 0.0)
        now = 400.0
        slot._wants["guild bank"] = townslot.Want("guild bank", now - bank_waited, now)
        return ask(slot, "attunement", WAY, "vendor", now, **over)

    def test_the_walk_goes_before_a_pass_that_only_waited_longer(self):
        self.assertEqual(self.asked(2690.0).verdict, townslot.SLOT_WAIT)
        got = self.asked(2690.0, priority_after=0.0)
        self.assertEqual(got.verdict, townslot.SLOT_PREEMPT, got.reason)

    def test_a_starved_pass_still_goes_first(self):
        got = self.asked(townslot.STARVED_SECONDS + 1, priority_after=0.0)
        self.assertEqual(got.verdict, townslot.SLOT_WAIT, got.reason)


class OnceItStops(unittest.TestCase):
    def test_a_starved_pass_takes_the_column_after_the_lease(self):
        slot = walking(STANDING)
        got = ask(slot, "guild bank", VAULT, WAY, 800.0)
        self.assertEqual(got.verdict, townslot.SLOT_PREEMPT, got.reason)

    def test_bag_pressure_may_hand_it_back_after_the_lease(self):
        slot = walking(STANDING)
        self.assertTrue(slot.walk_kept(WAY, 730.0))
        self.assertFalse(slot.walk_kept(WAY, 800.0))

    def test_no_other_walk_is_kept(self):
        slot = walking(CLOSING, claimant="level")
        self.assertFalse(slot.walk_kept(WAY, 730.0))
        got = ask(slot, "guild bank", VAULT, WAY, 800.0)
        self.assertEqual(got.verdict, townslot.SLOT_PREEMPT, got.reason)


def bridge_method(name, **space):
    """One method of the bridge, compiled alone."""
    with open(os.path.join(os.path.dirname(__file__), "..", "bridge.py")) as f:
        tree = ast.parse(f.read())
    node = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
    )
    ns = {"asyncio": asyncio, "travel": travel, "log": logging.getLogger("t"), **space}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own method
    return ns[name], ast.unparse(node)


class TheBridge(unittest.TestCase):
    def released(self, slot, now):
        freed = []
        release, _ = bridge_method(
            "_release_stale_ground_aim_for_vendor",
            time=types.SimpleNamespace(monotonic=lambda: now),
            _release_trade_errand=lambda who, aim: freed.append((who, aim)) or True,
        )
        book = types.SimpleNamespace(
            release_ground=claims.ground_release,
            member_released=lambda _names: False,
        )
        me = types.SimpleNamespace(_claims=book, _cohort_town_slot=lambda _c: slot)
        asyncio.run(release(me, [LEADER], LEADER, WAY, True, False, False, "key"))
        return freed

    def test_the_vendor_pass_leaves_a_walk_that_closes(self):
        self.assertEqual(self.released(walking(CLOSING), 800.0), [])

    def test_the_vendor_pass_still_frees_one_that_stands(self):
        self.assertEqual(self.released(walking(STANDING), 800.0), [(LEADER, WAY)])

    def errand_started(self, slot, now, column=WAY):
        """Whether one tick of the town errand starts one for the family."""
        started = []

        async def start(state, *_rest):
            started.append(now)
            return state

        async def no(*_a):
            return False

        waits, _ = bridge_method(
            "_errand_waits_for_walk",
            _current_travel_npc=lambda _leader: column,
            _ERRAND_HOLD_SAID={},
        )
        once, _ = bridge_method(
            "_town_errand_once",
            time=types.SimpleNamespace(monotonic=lambda: now),
            townerrand=townerrand,
            _pass_completed=lambda _name: True,
            _family_of=lambda _cohort: ([LEADER], LEADER),
            _family_label=lambda _cohort: "",
            _cohort_key=lambda _cohort: "key",
            _TOWN_ERRANDS={},
            _errand_waits_for_walk=waits,
        )
        me = types.SimpleNamespace(
            _mid_run=no,
            _cohort_town_slot=lambda _key: slot,
            _town_errand_start=start,
        )
        asyncio.run(once(me))
        return bool(started)

    def test_no_town_errand_starts_under_a_walk_that_closes(self):
        self.assertFalse(self.errand_started(walking(CLOSING), 800.0))

    def test_a_town_errand_starts_once_the_walk_stands(self):
        self.assertTrue(self.errand_started(walking(STANDING), 800.0))

    def test_a_town_errand_starts_when_the_leader_walks_nowhere(self):
        self.assertTrue(self.errand_started(walking(CLOSING), 800.0, column=""))

    def test_the_claim_says_how_far_the_walk_has_to_go(self):
        _, source = bridge_method("_attune_carry_out")
        self.assertIn("closing_yards=step.yards", source)
        self.assertIn("priority_after=0.0", source)


if __name__ == "__main__":
    unittest.main()
