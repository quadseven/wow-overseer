"""What the town slot must not forget when the bridge starts again.

A pause after a walk that could not land grows to four hours and a low rung
moves up after six. The bridge starts again about once an hour, and both lived
in memory only.
"""

import asyncio
import types
import unittest
from unittest import mock

import claims
import levelroute
import townerrand
import townslot
from test_bridge_clock_memos import (
    Clock,
    ExpiringStore,
    SOURCE,
    TREE,
    _bridge_method,
    _bridge_nodes,
    _clocks,
    _memo_module,
)

import ast

FUND = townslot.GUILD_FUND_CLAIMANT
AIM = "at:0:1.0:2.0:3.0"
HALF_HOUR = townslot.SPENT_SECONDS


def _method(name):
    bridge = next(n for n in TREE.body if getattr(n, "name", "") == "Bridge")
    return next(n for n in bridge.body if getattr(n, "name", "") == name)


class Process:
    """One bridge process: its town slots and its quests put aside, restored."""

    def __init__(self, clock, store):
        space = dict(vars(_memo_module(clock, store)))
        nodes = _bridge_nodes("LEVEL_SKIP_SECONDS")
        exec(compile(ast.Module(nodes, []), "bridge.py", "exec"), space)  # noqa: S102 - bridge.py's own source
        space.update(townslot=townslot, levelroute=levelroute)
        self.space, self.clock = space, clock
        memo = types.SimpleNamespace(**space)
        self.pauses, self.waits, self.aside = (
            _clocks(memo, name)
            for name in ("_slot_pauses", "_slot_waits", "_level_skip")
        )
        self.claims = claims.Claims(pauses=self.pauses, waits=self.waits)
        # As Bridge.__init__ does: the own family's slot is there before the store is read.
        self.own = self.claims.slot_for(None)
        for clocks in (self.pauses, self.waits, self.aside):
            clocks.restore()
        self.claims.recall()

    @property
    def now(self):
        return self.clock.monotonic()

    def drop(self, slot, began=True):
        slot.abandon("mail", AIM, True, self.now, began=began)

    def ask(self, slot, claimant=FUND, column="vendor"):
        return slot.want(
            claimant=claimant,
            character="Leader",
            aim=AIM,
            leader="Leader",
            column=column,
            retaskable=("",),
            now=self.now,
        )


class Restarts(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.store = ExpiringStore(self.clock)

    def start(self, after=0.0):
        if after:
            self.clock.restart(after)
        return Process(self.clock, self.store)


class ThePauseLastsOverADeploy(Restarts):
    def test_the_aim_is_still_refused_after_the_restart_and_free_in_time(self):
        for family in (None, "Family"):
            with self.subTest(family=family):
                self.setUp()
                first = self.start()
                first.drop(first.claims.slot_for(family))
                second = self.start(600.0)
                slot = second.claims.slot_for(family)
                self.assertTrue(slot.spent("mail", AIM, second.now))
                self.assertFalse(second.ask(slot, "mail", "").granted)
                self.clock.tick(HALF_HOUR - 599.0)
                self.assertFalse(slot.spent("mail", AIM, second.now))

    def test_the_pause_goes_on_growing_with_a_restart_every_hour(self):
        drops = 0
        for hour in range(12):
            process = self.start(60.0 if hour else 0.0)
            for _minute in range(59):
                if not process.own.spent("mail", AIM, process.now):
                    process.drop(process.own)
                    drops += 1
                self.clock.tick(60.0)
        # At 0, 0.5, 1.5, 3.5, 7.5 and 11.5 hours; in memory only it was two an hour.
        self.assertEqual(6, drops)

    def test_a_pause_is_one_familys_own(self):
        first = self.start()
        first.drop(first.claims.slot_for("Family"))
        second = self.start(60.0)
        self.assertFalse(second.own.spent("mail", AIM, second.now))
        self.assertFalse(second.claims.slot_for("Fam").spent("mail", AIM, second.now))


class AWalkThatNeverBeganCountsNoStrike(Restarts):
    def test_it_is_refused_for_half_an_hour_however_often(self):
        process = self.start()
        for _ in range(6):
            process.drop(process.own, began=False)
            self.assertTrue(process.own.spent("mail", AIM, process.now + HALF_HOUR - 1))
            self.assertFalse(
                process.own.spent("mail", AIM, process.now + HALF_HOUR + 1)
            )
            self.clock.tick(HALF_HOUR + 1)

    def test_it_leaves_the_strikes_of_real_walks_as_they_are(self):
        process = self.start()
        process.drop(process.own)
        self.clock.tick(HALF_HOUR + 1)
        process.drop(process.own)
        self.assertEqual(2 * HALF_HOUR, process.own.spent_window("mail", AIM))
        self.clock.tick(2 * HALF_HOUR + 1)
        process.drop(process.own, began=False)
        self.assertFalse(process.own.spent("mail", AIM, process.now + HALF_HOUR + 1))
        self.clock.tick(HALF_HOUR + 1)
        process.drop(process.own)
        self.assertEqual(4 * HALF_HOUR, process.own.spent_window("mail", AIM))

    def test_the_slots_own_give_up_is_taken_back_too(self):
        for began, windows in ((True, 2), (False, 1)):
            with self.subTest(began=began):
                self.setUp()
                process = self.start()
                slot = process.own
                process.drop(slot)
                self.clock.tick(HALF_HOUR + 1)
                column = ""
                for _ in range(3):
                    decision = slot.want(
                        claimant="mail",
                        character="Leader",
                        aim=AIM,
                        leader="Leader",
                        column=column,
                        retaskable=("",),
                        now=process.now,
                        distance=900.0,
                    )
                    if decision.verdict == townslot.SLOT_GIVE_UP:
                        break
                    slot.settle(decision, True, process.now)
                    column = AIM
                    self.clock.tick(townslot.STALL_SECONDS + 1)
                self.assertEqual(townslot.SLOT_GIVE_UP, decision.verdict)
                slot.gave_up(decision, True, process.now, began=began)
                self.assertEqual(windows * HALF_HOUR, slot.spent_window("mail", AIM))

    def test_the_modules_book_says_whether_it_began(self):
        ends = [(1, 1, 900, 40)]
        for kind, fresh, rows, held, began in (
            ("errand", True, [], 60.0, True),
            ("errand", False, [], 60.0, False),
            ("regroup", True, [], 60.0, False),
            ("regroup", True, None, 60.0, False),
            ("regroup", True, ends, 60.0, True),
            # Ended before the module could read this aim: an older walk.
            ("regroup", True, ends, 45.0, False),
        ):
            with self.subTest(kind=kind, fresh=fresh, rows=rows, held=held):
                space = {
                    "townerrand": townerrand,
                    "_walk_intent_signal": lambda _l, k=kind, f=fresh: (k, f, (), 1.0),
                    "_leader_walk_ends": lambda _l, r=rows: r,
                }
                nodes = _bridge_nodes("_errand_walk_began")
                exec(compile(ast.Module(nodes, []), "bridge.py", "exec"), space)  # noqa: S102 - bridge.py's own source
                self.assertIs(began, space["_errand_walk_began"]("Leader", held))

    def test_the_question_is_asked_for_an_owned_walk_only(self):
        reader = mock.Mock(return_value=False)
        space = {"asyncio": asyncio, "_errand_walk_began": reader}
        nodes = _bridge_nodes("_town_walk_began")
        exec(compile(ast.Module(nodes, []), "bridge.py", "exec"), space)  # noqa: S102 - bridge.py's own source

        def ask(holder):
            return asyncio.run(space["_town_walk_began"](holder, 100.0))

        self.assertTrue(ask(None))
        self.assertTrue(ask(townslot.Holder("", "Leader", AIM, 40.0)))
        reader.assert_not_called()
        self.assertFalse(ask(townslot.Holder("mail", "Leader", AIM, 40.0)))
        reader.assert_called_once_with("Leader", 60.0)

    def test_every_give_up_asks_before_the_aim_goes(self):
        for name, uses, releases in (
            (
                "_claim_town_slot",
                2,
                "slot.gave_up(decision, released, now, began=began)",
            ),
            ("_carry_out_movement", 1, "began=began)"),
        ):
            with self.subTest(method=name):
                text = ast.get_source_segment(SOURCE, _method(name))
                self.assertEqual(uses, text.count('globals().get("_town_walk_began")'))
                self.assertEqual(uses, text.count("began=began"))
                self.assertIn(releases, text)
                self.assertLess(
                    text.index("_town_walk_began"), text.index("_release_trade_errand")
                )


class ALowRungsWaitLastsOverADeploy(Restarts):
    def _hours(self, hours):
        """The fund asks every ten minutes behind another walk, a restart an hour."""
        for hour in range(hours):
            process = self.start(60.0 if hour else 0.0)
            for _ in range(5):
                process.ask(process.own)
                self.clock.tick(600.0)
        return process

    def test_it_moves_up_after_its_six_hours(self):
        for hours, rises in ((6, False), (8, True)):
            with self.subTest(hours=hours):
                self.setUp()
                process = self._hours(hours)
                since = townslot._own_wait(FUND, process.own.wants, process.now)
                rung = townslot._queue_rung(FUND, process.now - since)
                self.assertEqual(rises, rung < townslot._queue_rung(FUND))

    def test_a_wait_that_was_served_or_dropped_does_not_come_back(self):
        for end in ("served", "dropped"):
            with self.subTest(end=end):
                self.setUp()
                process = self._hours(2)
                if end == "served":
                    granted = process.ask(process.own, column="")
                    self.assertTrue(granted.granted)
                    process.own.settle(granted, True, process.now)
                else:
                    process.own.forget(FUND)
                self.assertEqual([], self.start(60.0).own.wants)

    def test_a_wait_nobody_asked_for_in_two_hours_is_forgotten(self):
        self._hours(1)
        self.assertEqual([], self.start(townslot.WAIT_KEEP_SECONDS + 1).own.wants)

    def test_the_other_passes_waits_stay_in_memory(self):
        process = self.start()
        process.ask(process.own, claimant="mail")
        self.assertEqual({}, dict(process.waits))

    def test_a_recalled_wait_queues_only_once_its_pass_asks(self):
        self._hours(1)
        process = self.start(1200.0)
        self.assertEqual([], townslot.fresh_wants(process.own.wants, process.now))


class AQuestPutAsideStaysAside(Restarts):
    def _aim(self, process, aimed):
        """bridge._level_aim up to its first question to the realm."""
        space = process.space
        space.update(
            asyncio=asyncio,
            campaignqueue=types.SimpleNamespace(_family=str),
            LEVEL_AIM_SECONDS=1200.0,
            _level_quest_rows=None,
        )
        owner = types.SimpleNamespace(_level_skip=process.aside, _level_aims=aimed)
        method = types.MethodType(_bridge_method(space, "_level_aim"), owner)
        try:
            asyncio.run(method("Family", ["Leader"], None, None))
        except (NameError, TypeError, AttributeError):
            pass  # past the part under test

    def test_it_is_still_aside_after_a_restart_and_back_after_its_time(self):
        first = self.start()
        self.clock.tick(5000.0)
        self._aim(first, {"Family": (123, first.now - 1300.0)})
        self.assertEqual([123], list(first.aside["Family"]))
        second = self.start(600.0)
        self.assertGreater(second.aside["Family"][123], second.now)
        self.assertEqual({}, dict(self.start(7200.0).aside))

    def test_a_second_quest_is_stored_beside_the_first(self):
        process = self.start()
        self.clock.tick(5000.0)
        for quest in (123, 456):
            self._aim(process, {"Family": (quest, process.now - 1300.0)})
        self.assertEqual({123, 456}, set(self.start(60.0).aside["Family"]))


if __name__ == "__main__":
    unittest.main()
