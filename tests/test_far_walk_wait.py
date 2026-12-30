"""A far walk refused for a full realm waits its turn, not the gate (#4431).

The pass bursts its far walks (several members can be refused in the same
second), and a member refused because the realm has as many far walks under
way as it allows used to end its step and take the planner's backoff, even
though a slot usually frees within minutes. It now waits in a line, in the
step, and asks again when a slot frees. The members and rows here are
invented; the ceiling and the refusal are the realm's own words.
"""

import asyncio
import json
import types
import unittest
from unittest import mock

import classquest
import guildcorps
import guildjobs
import guildlevel
import guildroute
import jobwalks
import retrygate
from test_guildsocial_bridge import bridge

FULL = classquest.REALM_FULL_REASON
NAME = "Wulfrun"
OTHER = "Aab"
WALK = "walk-to-spawn max:%d" % guildroute.FAR_WALK_YARDS
CAP = float(guildroute.FAR_WALK_YARDS)


def result(reason, retryable=True):
    return json.dumps(
        {"outcome": "refused", "reason": reason, "retryable": retryable},
        separators=(",", ":"),
    )


def refused(reason=FULL, age=1, row_id=700, command=WALK):
    return {
        "id": row_id,
        "target_name": NAME,
        "source": guildjobs.source_for(guildjobs.SEAT_BANK_ACTION, 12),
        "command": command,
        "status": "error",
        "age": age,
        "result": result(reason),
    }


def walk_answer(said=FULL):
    """What _follow_guild_walk returns while the walk never started."""
    return mock.Mock(state="refused", said=said)


def row_answer(said=FULL):
    """What _await_corps_answer returns for a refused walk row."""
    return {"status": "error", "detail": said}


def connection(rows=()):
    cur = mock.MagicMock()
    cur.fetchall.return_value = list(rows)
    conn = mock.MagicMock()
    conn.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = cur
    return conn, cur


def runner():
    return bridge.Bridge.__new__(bridge.Bridge)


def bank_step():
    return guildcorps.Step(
        NAME,
        guildjobs.SEAT_BANK_ACTION,
        12,
        "%s walks to its bank",
        walk=guildcorps.Row("walk", WALK),
    )


def class_step():
    return guildcorps.Step(
        NAME,
        classquest.ACTION,
        7,
        "%s walks to its class quest",
        walk=guildcorps.Row("walk", WALK),
    )


def attune_step():
    return guildcorps.Step(
        NAME,
        guildjobs.ATTUNE_ACTION,
        9,
        "%s walks to its attunement",
        walk=guildcorps.Row("walk", WALK),
    )


def level_step():
    # A level step's walk is one of its rows, not the step's walk
    # (guildjobs:level): the second path a far walk takes.
    return guildcorps.Step(
        NAME,
        guildlevel.ACTION,
        40,
        "%s walks toward level 41",
        rows=(guildcorps.Row("walk", WALK),),
    )


def fact(name=NAME, health=100, online=1, map_id=0):
    return {
        "name": name,
        "online": online,
        "health": health,
        "map_id": map_id,
        "zone_id": None,
        "quest": None,
        "complete": set(),
    }


def living(name=NAME, **over):
    return {name: fact(name, **over)}


class TheGateDoesNotCountARealmFullWalk(unittest.TestCase):
    """A member waiting for a slot is not a member the gate gives up on."""

    def rows(self, count=retrygate.GIVE_UP_AFTER + 1, reason=FULL, command=WALK):
        return [
            refused(reason, age=1 + 25 * i, row_id=700 + i, command=command)
            for i in range(count)
        ]

    def test_a_full_realm_walk_row_counts_no_refusal(self):
        hold = retrygate.hold(self.rows(), walk_passing=frozenset({FULL}))
        self.assertIsNone(hold)

    def test_the_same_reason_outside_a_walk_still_counts(self):
        hold = retrygate.hold(
            self.rows(command="train skill:375"), walk_passing=frozenset({FULL})
        )
        self.assertEqual(hold.kind, retrygate.GAVE_UP)

    def test_a_walk_refused_for_combat_still_counts(self):
        hold = retrygate.hold(
            self.rows(reason="character is in combat"), walk_passing=frozenset({FULL})
        )
        self.assertIsNotNone(hold)

    def test_the_shared_hold_skips_it_for_a_seat(self):
        source = guildjobs.source_for(guildjobs.SEAT_BANK_ACTION, 12)
        self.assertIsNone(guildjobs.retry_hold(source, WALK, self.rows()))

    def test_the_shared_hold_skips_it_for_a_level_step(self):
        source = guildjobs.source_for(guildlevel.ACTION, 40)
        self.assertIsNone(guildjobs.retry_hold(source, WALK, self.rows()))

    def test_the_shared_hold_still_holds_a_walk_refused_for_good(self):
        source = guildjobs.source_for(guildjobs.SEAT_BANK_ACTION, 12)
        hold = guildjobs.retry_hold(
            source, WALK, self.rows(reason="character is in combat")
        )
        self.assertIsNotNone(hold)


class TheLineOfWaiters(unittest.TestCase):
    """The pass's own order: class quests and attunement before the rest."""

    def setUp(self):
        patched = mock.patch.object(bridge, "_FAR_WALK_WAITERS", [])
        patched.start()
        self.addCleanup(patched.stop)

    def test_the_passs_own_order_class_and_attune_before_the_rest(self):
        bridge._far_wait_join(NAME, bridge._far_walk_kind(bank_step()))
        bridge._far_wait_join(NAME + "b", bridge._far_walk_kind(class_step()))
        bridge._far_wait_join(NAME + "c", bridge._far_walk_kind(attune_step()))
        self.assertEqual(
            [w.name for w in bridge._far_wait_line()],
            [NAME + "b", NAME + "c", NAME],
        )

    def test_attunement_waits_with_the_class_quests(self):
        self.assertEqual(bridge._far_walk_kind(attune_step()), 0)
        self.assertEqual(bridge._far_walk_kind(class_step()), 0)

    def test_a_bank_walk_waits_behind_them(self):
        self.assertEqual(bridge._far_walk_kind(bank_step()), 1)
        self.assertEqual(bridge._far_walk_kind(level_step()), 1)

    def test_who_joined_first_of_a_kind_is_served_first(self):
        first = bridge._far_wait_join(NAME, 1)
        second = bridge._far_wait_join(OTHER, 1)
        self.assertIs(bridge._far_wait_line()[0], first)
        self.assertTrue(bridge._far_wait_turn_ok(first))
        self.assertFalse(bridge._far_wait_turn_ok(second))

    def test_a_left_waiter_frees_the_turn_for_the_next(self):
        first = bridge._far_wait_join(NAME, 1)
        second = bridge._far_wait_join(OTHER, 1)
        bridge._far_wait_leave(first)
        self.assertTrue(bridge._far_wait_turn_ok(second))
        self.assertEqual(len(bridge._far_wait_line()), 1)


class TheWaitForATurn(unittest.TestCase):
    """One waiter asks at a time, far apart, for no longer than the backoff."""

    def setUp(self):
        clock = {"now": 0.0}
        fake_time = types.SimpleNamespace(monotonic=lambda: clock["now"])
        self.clock = clock
        self.sleeps = []

        async def fake_sleep(seconds):
            self.sleeps.append(seconds)
            clock["now"] += seconds

        for patched in (
            mock.patch.object(bridge, "_FAR_WALK_WAITERS", []),
            mock.patch.object(bridge, "_FAR_WALKS_STARTING", set()),
            mock.patch.object(bridge, "time", fake_time),
            mock.patch.object(bridge.asyncio, "sleep", fake_sleep),
            mock.patch.object(bridge, "_errand_names", lambda: set()),
        ):
            patched.start()
            self.addCleanup(patched.stop)
        self.runner = runner()

    def wait_far(self, step, deadline):
        return asyncio.run(self.runner._wait_far_turn(step, deadline))

    def test_a_member_whose_wait_is_over_asks_nothing(self):
        slots = mock.AsyncMock(side_effect=AssertionError("asked past its deadline"))
        with mock.patch.object(bridge, "_far_slots_now", slots):
            self.assertFalse(self.wait_far(bank_step(), 0.0))
        self.assertEqual(bridge._FAR_WALK_WAITERS, [])

    def test_it_takes_the_first_free_slot(self):
        with (
            mock.patch.object(
                bridge, "_boat_facts", mock.MagicMock(return_value=living())
            ),
            mock.patch.object(bridge, "_far_slots_now", mock.AsyncMock(return_value=1)),
        ):
            self.assertTrue(self.wait_far(bank_step(), 900.0))
        self.assertEqual(self.sleeps, [])
        self.assertEqual(bridge._FAR_WALK_WAITERS, [])
        # The walk it is about to write counts against the next waiter.
        self.assertEqual(bridge._FAR_WALKS_STARTING, {NAME})

    def test_an_unread_count_does_not_hold_the_wait_back(self):
        with (
            mock.patch.object(
                bridge, "_boat_facts", mock.MagicMock(return_value=living())
            ),
            mock.patch.object(
                bridge, "_far_slots_now", mock.AsyncMock(return_value=None)
            ),
        ):
            self.assertTrue(self.wait_far(bank_step(), 900.0))

    def test_it_polls_behind_the_waiter_before_it(self):
        bridge._far_wait_join(OTHER, 1)
        facts = mock.MagicMock(side_effect=[living(), living(), living(NAME, health=0)])
        with mock.patch.object(bridge, "_boat_facts", facts):
            self.assertFalse(self.wait_far(bank_step(), 900.0))
        self.assertTrue(self.sleeps)
        self.assertEqual(bridge._FAR_WALKS_STARTING, set())
        for delay in self.sleeps:
            self.assertGreaterEqual(delay, bridge.FAR_SLOT_POLL_SECONDS)
            self.assertLessEqual(
                delay,
                bridge.FAR_SLOT_POLL_SECONDS + 3 * bridge.FAR_SLOT_STAGGER_SECONDS,
            )

    def test_a_member_that_died_stops_waiting(self):
        facts = mock.MagicMock(side_effect=[living(), living(NAME, health=0)])
        with mock.patch.object(bridge, "_boat_facts", facts):
            self.assertFalse(self.wait_far(bank_step(), 900.0))
        self.assertEqual(self.sleeps, [])

    def test_a_member_that_went_offline_stops_waiting(self):
        facts = mock.MagicMock(side_effect=[living(), living(NAME, online=0)])
        with mock.patch.object(bridge, "_boat_facts", facts):
            self.assertFalse(self.wait_far(bank_step(), 900.0))

    def test_a_member_in_an_instance_stops_waiting(self):
        facts = mock.MagicMock(side_effect=[living(), living(NAME, map_id=1)])
        with mock.patch.object(bridge, "_boat_facts", facts):
            self.assertFalse(self.wait_far(bank_step(), 900.0))

    def test_a_member_given_other_work_stops_waiting(self):
        with (
            mock.patch.object(
                bridge, "_boat_facts", mock.MagicMock(return_value=living())
            ),
            mock.patch.object(bridge, "_errand_names", lambda: {NAME}),
        ):
            self.assertFalse(self.wait_far(bank_step(), 900.0))

    def test_a_member_gone_from_the_world_does_not_wait_at_all(self):
        with mock.patch.object(bridge, "_boat_facts", mock.MagicMock(return_value={})):
            self.assertFalse(self.wait_far(bank_step(), 900.0))
        self.assertEqual(bridge._FAR_WALK_WAITERS, [])

    def test_two_waiters_do_not_take_the_one_free_slot_at_once(self):
        slots = mock.AsyncMock(return_value=1)

        async def both():
            return await asyncio.gather(
                self.runner._wait_far_turn(bank_step(), 900.0),
                self.runner._wait_far_turn(level_step(), 900.0),
            )

        with (
            mock.patch.object(
                bridge, "_boat_facts", mock.MagicMock(return_value=living())
            ),
            mock.patch.object(bridge, "_far_slots_now", slots),
        ):
            granted = asyncio.run(both())
        self.assertEqual(sum(granted), 1)
        # The one who took it is still marked (its row is not written yet);
        # the other waited out its deadline and left nothing behind.
        self.assertEqual(bridge._FAR_WALKS_STARTING, {NAME})
        self.assertEqual(bridge._FAR_WALK_WAITERS, [])

    def test_the_wait_ends_at_the_backoff_it_replaces(self):
        bridge._far_wait_join(OTHER, 1)
        with (
            mock.patch.object(
                bridge, "_boat_facts", mock.MagicMock(return_value=living())
            ),
            mock.patch.object(bridge, "_far_slots_now", mock.AsyncMock(return_value=0)),
        ):
            self.assertFalse(self.wait_far(bank_step(), 900.0))
        self.assertTrue(self.sleeps)
        self.assertAlmostEqual(self.clock["now"], 900.0, delta=max(self.sleeps))
        self.assertNotIn(NAME, [w.name for w in bridge._far_wait_line()])

    def test_the_wait_is_no_longer_than_the_backoff_it_replaces(self):
        self.assertEqual(
            bridge.FAR_WAIT_SECONDS, classquest.REALM_FULL_BACKOFF_MINUTES * 60
        )


class TheStepAsksAgainWhenASlotFrees(unittest.TestCase):
    """The walk block: a refusal for a full realm is asked again in the step."""

    def setUp(self):
        clock = {"now": 0.0}
        fake_time = types.SimpleNamespace(monotonic=lambda: clock["now"])
        self.sleeps = []

        async def fake_sleep(seconds):
            self.sleeps.append(seconds)
            clock["now"] += seconds

        for patched in (
            mock.patch.object(bridge, "_FAR_WALK_WAITERS", []),
            mock.patch.object(bridge, "_FAR_WALKS_STARTING", set()),
            mock.patch.object(bridge, "time", fake_time),
            mock.patch.object(bridge.asyncio, "sleep", fake_sleep),
            mock.patch.object(
                bridge.Bridge, "_retry_held", mock.AsyncMock(return_value=False)
            ),
            mock.patch.object(bridge, "_memo_delete", lambda *a: None),
            mock.patch.object(bridge, "_errand_names", lambda: set()),
        ):
            patched.start()
            self.addCleanup(patched.stop)
        self.runner = runner()
        self.runner._job_steps = {}

    def test_a_refused_far_walk_is_asked_again_when_a_slot_frees(self):
        inserts = mock.MagicMock(side_effect=[101, 102])
        # A fact for the join, one for the wait's own check, then a dead
        # member the second wait reads twice (join, then its alive check).
        facts = mock.MagicMock(
            side_effect=[
                living(),
                living(),
                living(NAME, health=0),
                living(NAME, health=0),
            ]
        )
        with (
            mock.patch.object(bridge, "_insert_job_walk", inserts),
            mock.patch.object(
                bridge.Bridge,
                "_follow_guild_walk",
                mock.AsyncMock(side_effect=[(walk_answer(), 0), (walk_answer(), 0)]),
            ),
            mock.patch.object(bridge, "_far_slots_now", mock.AsyncMock(return_value=1)),
            mock.patch.object(bridge, "_boat_facts", facts),
        ):
            asyncio.run(self.runner._run_job_step(bank_step(), CAP))
        self.assertEqual(inserts.call_count, 2, "the walk was asked again")
        self.assertEqual(self.sleeps, [], "it asked at once, it did not poll")
        self.assertEqual(bridge._FAR_WALK_WAITERS, [])

    def test_a_member_that_stops_waiting_asks_nothing_more(self):
        inserts = mock.MagicMock(return_value=101)
        facts = mock.MagicMock(return_value=living(NAME, health=0))
        with (
            mock.patch.object(bridge, "_insert_job_walk", inserts),
            mock.patch.object(
                bridge.Bridge,
                "_follow_guild_walk",
                mock.AsyncMock(return_value=(walk_answer(), 0)),
            ),
            mock.patch.object(bridge, "_boat_facts", facts),
        ):
            asyncio.run(self.runner._run_job_step(bank_step(), CAP))
        self.assertEqual(inserts.call_count, 1, "no walk was written past the wait")
        self.assertEqual(bridge._FAR_WALK_WAITERS, [])


class TheLevelWalkRowWaitsToo(unittest.TestCase):
    """A level step's walk is one of its rows; it waits the same way."""

    def setUp(self):
        clock = {"now": 0.0}
        fake_time = types.SimpleNamespace(monotonic=lambda: clock["now"])

        async def fake_sleep(seconds):
            clock["now"] += seconds

        for patched in (
            mock.patch.object(bridge, "_FAR_WALK_WAITERS", []),
            mock.patch.object(bridge, "_FAR_WALKS_STARTING", set()),
            mock.patch.object(bridge, "time", fake_time),
            mock.patch.object(bridge.asyncio, "sleep", fake_sleep),
            mock.patch.object(bridge, "_errand_names", lambda: set()),
        ):
            patched.start()
            self.addCleanup(patched.stop)
        self.runner = runner()

    def test_a_refused_level_walk_row_is_asked_again_when_a_slot_frees(self):
        inserts = mock.MagicMock(side_effect=[201, 202])
        step = level_step()
        with (
            mock.patch.object(bridge, "_insert_job_walk", inserts),
            mock.patch.object(
                bridge.Bridge,
                "_await_corps_answer",
                mock.AsyncMock(side_effect=[row_answer(), row_answer()]),
            ),
            mock.patch.object(bridge, "_far_slots_now", mock.AsyncMock(return_value=1)),
            mock.patch.object(
                bridge, "_boat_facts", mock.MagicMock(return_value=living())
            ),
        ):
            ok = asyncio.run(self.runner._job_row(step, step.rows[0], CAP))
        self.assertFalse(ok, "the second ask was refused too")
        self.assertEqual(inserts.call_count, 2, "the row was asked again")


class TheCeilingStays(unittest.TestCase):
    """The wait spends no slot the realm did not have."""

    def test_a_realm_at_its_ceiling_has_no_slot(self):
        self.assertEqual(
            guildroute.far_slots_free(
                bridge.FAR_WALKS_AT_ONCE, bridge.FAR_WALKS_AT_ONCE
            ),
            0,
        )

    def test_the_count_is_the_open_rows_not_the_free_slots(self):
        with mock.patch.object(bridge, "_far_walks_open_now", lambda: 3):
            self.assertEqual(
                asyncio.run(bridge._far_slots_now()), bridge.FAR_WALKS_AT_ONCE - 3
            )

    def test_an_unread_count_holds_nothing_back(self):
        with mock.patch.object(bridge, "_far_walks_open_now", lambda: None):
            self.assertIsNone(asyncio.run(bridge._far_slots_now()))


class RaidStoneFarWalkReserve(unittest.TestCase):
    """#2571: while a raid gathers, two far-walk slots stay free for its stone clickers."""

    def setUp(self):
        bridge._RAID_STONE_HELD.clear()
        bridge._RAID_STONE_GATHERING.clear()
        bridge._RAID_STONE_WAIT.clear()

    def tearDown(self):
        bridge._RAID_STONE_HELD.clear()
        bridge._RAID_STONE_GATHERING.clear()
        bridge._RAID_STONE_WAIT.clear()

    def test_no_reserve_when_no_raid_gathers(self):
        self.assertEqual(bridge._raid_stone_far_reserve(), 0)
        with (
            mock.patch.object(bridge, "FAR_WALKS_AT_ONCE", 12),
            mock.patch.object(bridge, "_far_walks_open_now", lambda: 10),
        ):
            self.assertEqual(asyncio.run(bridge._far_slots_now()), 2)

    def test_two_slots_reserved_while_a_raid_gathers(self):
        bridge._RAID_STONE_GATHERING.add("Grug")
        self.assertEqual(bridge._raid_stone_far_reserve(), 2)
        with (
            mock.patch.object(bridge, "FAR_WALKS_AT_ONCE", 12),
            mock.patch.object(bridge, "_far_walks_open_now", lambda: 10),
        ):
            self.assertEqual(asyncio.run(bridge._far_slots_now()), 0)
        with (
            mock.patch.object(bridge, "FAR_WALKS_AT_ONCE", 12),
            mock.patch.object(bridge, "_far_walks_open_now", lambda: 8),
        ):
            self.assertEqual(asyncio.run(bridge._far_slots_now()), 2)

    def test_reserve_ends_when_the_raid_order_ends_or_releases(self):
        bridge._RAID_STONE_GATHERING.add("Grug")
        bridge._RAID_STONE_HELD["Grug"] = {"Krag", "Vex"}
        self.assertEqual(bridge._raid_stone_far_reserve(), 2)
        # Order ends -> _raid_stone_forget clears both sets.
        bridge._raid_stone_forget([])
        self.assertEqual(bridge._raid_stone_far_reserve(), 0)
        with (
            mock.patch.object(bridge, "FAR_WALKS_AT_ONCE", 12),
            mock.patch.object(bridge, "_far_walks_open_now", lambda: 10),
        ):
            self.assertEqual(asyncio.run(bridge._far_slots_now()), 2)

    def test_reserve_ends_on_raid_stone_release(self):
        bridge._RAID_STONE_GATHERING.add("Grug")
        bridge._RAID_STONE_HELD["Grug"] = {"Krag", "Vex"}
        book = {"seats": {}, "released": False}
        fake_self = types.SimpleNamespace(
            _raid_stone_hold=lambda: None,
        )
        stone = mock.MagicMock()
        with mock.patch.object(bridge, "_insert_corps_row", lambda *a, **k: 1):
            asyncio.run(
                bridge.Bridge._raid_stone_release(fake_self, "Grug", stone, book)
            )
        self.assertTrue(book["released"])
        self.assertEqual(bridge._raid_stone_far_reserve(), 0)


class AfterARestart(unittest.TestCase):
    """The line is memory-only: a restart loses the wait, no more than that."""

    def test_a_line_nobody_waited_on_is_empty(self):
        self.assertEqual(bridge._FAR_WALK_WAITERS, [])
        self.assertEqual(bridge._FAR_WALKS_STARTING, set())

    def test_a_walk_refused_before_the_restart_is_not_carried_on(self):
        walk = mock.Mock(step=bank_step(), cap=CAP)
        kind, why = jobwalks.judge(
            walk,
            {"status": "error", "detail": FULL, "result": "{}", "ended": 0},
            None,
            None,
        )
        self.assertEqual(kind, jobwalks.LET_GO, why)
