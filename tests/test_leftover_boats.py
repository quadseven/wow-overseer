"""A crossing nobody took goes to the next member that waits for one (#4431).

In the 24 hours to 2026-12-26 09:45 UTC the realm's two crossings were both under
way 54 percent of the time and neither 15 percent. A guild jobs pass comes about
every 20 minutes, and between two passes only a finished class quest or a loop
escape was offered a crossing that came free: 21 members were told in one hour that
they wait for a boat. The rest of the members a pass turned away for the ceiling now
wait on the same list, behind those two kinds, and are offered what is left once the
questers' pass has taken its own. The members here are invented.
"""

import asyncio
import unittest
from unittest import mock

import boatqueue
import classquest
import guildjobs
from test_boat_queue import EASTERN, KALIMDOR, NOW, Realm, fact, looping, waiting
from test_crossing_slots import AT_ONCE, HAND_IN, attuner, crosser, plan, row
from test_crossing_slots_bridge import boat
from test_guildsocial_bridge import bridge


def other(name, map_id=EASTERN):
    return boatqueue.Waiting(name, None, map_id, boat(name), reason=boatqueue.OTHER)


class ThePlanNamesThem(unittest.TestCase):
    def names(self, members, slots, recent=()):
        return [w.name for w in plan(members, slots, recent).boat_others]

    def test_a_crossing_for_an_unfinished_quest_waits(self):
        for slots in (0, 1):
            with self.subTest(slots=slots):
                self.assertEqual(
                    set(self.names([crosser("Aa"), crosser("Bb")], slots)), {"Aa", "Bb"}
                )

    def test_a_crossing_for_the_attunement_waits(self):
        self.assertEqual(self.names([attuner()], 0), ["Brug"])

    def test_a_finished_quest_keeps_its_own_list(self):
        result = plan([crosser("Aa"), crosser("Done", **HAND_IN)], 0)
        self.assertEqual([w.name for w in result.boat_others], ["Aa"])
        self.assertEqual([w.name for w in result.boat_queue], ["Done"])

    def test_a_member_that_had_a_crossing_in_three_hours_does_not_wait(self):
        tried = row("Aa", 60, refusal="the character died on the way")
        full = row("Bb", 20, refusal=AT_ONCE)
        self.assertEqual(
            self.names([crosser("Aa"), crosser("Bb")], 0, (tried, full)), ["Bb"]
        )

    def test_a_campaign_family_s_member_does_not_wait(self):
        boats = guildjobs._Boats(classquest.CrossSlots(0))
        member = crosser("Aa", role=guildjobs.FAMILY)
        boats.ask(member, boat("Aa"), set())
        self.assertEqual(boats.others, [])

    def test_with_the_count_unread_nobody_is_on_a_list(self):
        self.assertEqual(self.names([crosser("Aa")], None), [])


class TheList(unittest.TestCase):
    def queue(self):
        q = boatqueue.BoatQueue()
        q.replace("Cave", [looping("Loop"), other("Aa"), other("Bb")], NOW)
        q.replace("Oaks", [waiting("Done"), other("Cc")], NOW)
        return q

    def names(self, found):
        return [w.name for w in found]

    def test_the_first_offer_never_names_them(self):
        self.assertEqual(self.names(self.queue().waiting(NOW)), ["Loop", "Done"])

    def test_they_take_turns_between_the_guilds(self):
        self.assertEqual(self.names(self.queue().leftover(NOW)), ["Aa", "Cc", "Bb"])

    def test_they_are_let_go_before_the_finished_quests(self):
        """Nothing in the member's row says that such a crossing is still due, so
        its entry lives only a little longer than the wait between two passes."""
        late = NOW + boatqueue.OTHER_KEEP_SECONDS
        self.assertEqual(self.queue().leftover(late), [])
        self.assertEqual(self.names(self.queue().waiting(late)), ["Loop", "Done"])
        self.assertGreater(boatqueue.OTHER_KEEP_SECONDS, 32 * 60)

    def test_a_turn_of_theirs_is_no_turn_of_the_other_kinds(self):
        q = self.queue()
        q.give("Loop")
        q.drop("Loop")
        q.give("Aa")
        q.replace("Cave", [looping("Loop2")], NOW)
        self.assertEqual(self.names(q.waiting(NOW)), ["Done", "Loop2"])

    def test_one_that_can_still_go_is_ready_without_a_finished_quest(self):
        self.assertTrue(boatqueue.ready(other("Aa"), fact("Aa", complete=set())))
        for over in ({"online": 0}, {"health": 0}, {"map_id": KALIMDOR}):
            with self.subTest(over=over):
                self.assertFalse(boatqueue.ready(other("Aa"), fact("Aa", **over)))


class LeftoverRealm(Realm):
    def wait_others(self, *names):
        now = bridge.time.time() - 600
        self.runner._boats_waiting().replace("Oaks", [other(n) for n in names], now)

    def others(self):
        now = bridge.time.time()
        return [w.name for w in self.runner._boats_waiting().leftover(now)]

    async def serve_left(self):
        self.runner._boat_claim_lock = None  # each asyncio.run has its own loop
        await self.runner._boats_left_over(300.0)
        while self.runner._mail_walk_tasks:
            await asyncio.gather(*self.runner._mail_walk_tasks)
            await asyncio.sleep(0)


class TheBridgeServesThem(unittest.TestCase):
    def test_a_crossing_left_over_goes_to_the_first_of_them(self):
        realm = LeftoverRealm(self, open_rows=1)
        realm.wait_others("Aa", "Bb")
        with self.assertLogs("wow-overseer", level="INFO") as said:
            asyncio.run(realm.serve_left())
        self.assertEqual((realm.rows, realm.others()), (["Aa"], ["Bb"]))
        self.assertIn(
            "Aa gets a boat that was left over after 10 minute(s)",
            "\n".join(said.output),
        )
        self.assertEqual(realm.runner._job_steps, {})

    def test_the_first_offer_leaves_them_alone(self):
        realm = LeftoverRealm(self)
        realm.wait_others("Aa")
        asyncio.run(realm.serve())
        self.assertEqual((realm.rows, realm.others()), ([], ["Aa"]))

    def test_a_full_realm_asks_nobody(self):
        realm = LeftoverRealm(self, open_rows=2)
        realm.wait_others("Aa")
        with mock.patch.object(bridge, "_boat_facts", side_effect=AssertionError):
            asyncio.run(realm.serve_left())
        self.assertEqual(realm.rows, [])

    def test_a_member_on_a_job_is_passed_over(self):
        realm = LeftoverRealm(self, open_rows=1)
        realm.runner._job_steps["Aa"] = 1.0
        realm.wait_others("Aa", "Bb")
        asyncio.run(realm.serve_left())
        self.assertEqual(realm.rows, ["Bb"])

    def test_a_failure_does_not_stop_the_questers_loop(self):
        realm = LeftoverRealm(self)
        realm.wait_others("Aa")
        with (
            mock.patch.object(bridge, "_boat_facts", side_effect=OSError("lost")),
            self.assertLogs("wow-overseer", level="ERROR"),
        ):
            asyncio.run(realm.serve_left())
        self.assertEqual(realm.rows, [])


class TheTrainersKeepTheirTurn(unittest.TestCase):
    """A training pass comes about every ten minutes. With every crossing filled
    from the list as it comes free, the pass would find one free almost never."""

    def owed(self, open_rows=1):
        realm = LeftoverRealm(self, open_rows=open_rows)
        realm.wait_others("Aa", "Bb", "Cc")
        asyncio.run(realm.serve_left())  # Aa takes the last one
        realm.runner._training_boats(True, False)
        realm.open = 1
        return realm

    def test_after_one_left_over_the_next_is_the_trainers(self):
        realm = self.owed()
        asyncio.run(realm.serve_left())
        self.assertEqual(realm.rows, ["Aa"], "kept free for the training pass")

    def test_the_training_pass_that_had_its_boat_ends_the_debt(self):
        realm = self.owed()
        realm.runner._training_boats(False, True)
        asyncio.run(realm.serve_left())
        self.assertEqual(realm.rows, ["Aa", "Bb"])

    def test_the_other_guild_s_pass_with_nobody_waiting_leaves_the_debt(self):
        realm = self.owed()
        realm.runner._training_boats(False, False)
        asyncio.run(realm.serve_left())
        self.assertEqual(realm.rows, ["Aa"])

    def test_the_debt_ends_by_itself(self):
        realm = self.owed()
        late = bridge.time.monotonic() + bridge.TRAINERS_BOAT_SECONDS + 1
        with mock.patch.object(bridge.time, "monotonic", return_value=late):
            asyncio.run(realm.serve_left())
        self.assertEqual(realm.rows, ["Aa", "Bb"])

    def test_a_wait_the_list_did_not_cause_owes_nothing(self):
        realm = LeftoverRealm(self, open_rows=1)
        realm.wait_others("Aa")
        realm.runner._training_boats(True, False)
        asyncio.run(realm.serve_left())
        self.assertEqual(realm.rows, ["Aa"])

    def test_a_trainer_that_still_waits_is_owed_one_boat_and_not_every_boat(self):
        realm = self.owed()
        late = bridge.time.monotonic() + bridge.TRAINERS_BOAT_SECONDS + 1
        realm.runner._training_boats(True, False)  # the same debt, not a new one
        with mock.patch.object(bridge.time, "monotonic", return_value=late):
            asyncio.run(realm.serve_left())
        self.assertEqual(realm.rows, ["Aa", "Bb"])


class WhereItIsAsked(unittest.TestCase):
    def test_the_questers_loop_asks_after_its_own_pass(self):
        calls = []

        class Stop(Exception):
            pass

        async def note(name):
            calls.append(name)

        this = mock.Mock()
        this.wait_until_ready = lambda: note("ready")
        this._resume_job_walks_once = lambda: note("resume")
        this.is_closed = lambda: False
        this._boats_first = lambda cap: note("first")
        this._quester_once = lambda: note("questers")
        this._boats_left_over = lambda cap: note("left over")
        with (
            mock.patch.object(bridge.asyncio, "sleep", side_effect=Stop),
            self.assertRaises(Stop),
        ):
            asyncio.run(bridge.Bridge._quester_loop(this))
        self.assertEqual(calls[2:], ["first", "questers", "left over"])


if __name__ == "__main__":
    unittest.main()
