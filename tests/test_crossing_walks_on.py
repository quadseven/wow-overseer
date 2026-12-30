"""A crossing for a finished quest goes on to the hand-in when it lands (#4400).

THE RECORDED CASE. A member with a complete class quest crossed the sea for it. The
module gave it its own AI back on the dock the moment it landed, and nothing else
was asked of it. Seventy-nine seconds later it was on the map it came from: the
same ship had taken it back. The members here are invented.
"""

import asyncio
import json
import unittest
from unittest import mock

import classquest
import guildcorps
import guildjobs
import jobwalks
from test_classquest import EASTERN, KALIMDOR, book
from test_classquest_crossing import eastern
from test_guildsocial_bridge import bridge
from test_job_walks_resume import (  # noqa: F401 - unittest calls the last two
    ENDED,
    NAME,
    Process,
    Realm,
    setUpModule,
    tearDownModule,
)

COMPLETE = classquest.STATUS_COMPLETE
WALK, HAND_IN = "walk-to-spawn creature:36094 max:20000", "turnin quest:8254"
ISLE = "cross-to-map map:530"
_REAL_SLEEP = asyncio.sleep


def crossing(*after):
    """A step that crosses to Kalimdor, then does `after`."""
    rows = [("job", "cross-to-map map:1", classquest.CROSS_ACTION)]
    rows += [
        (
            "quest" if c.startswith("turnin") else "job",
            c,
            classquest.CROSS_ACTION
            if c.startswith("cross")
            else classquest.ACTION + ("-walk" if c.startswith("walk") else ""),
        )
        for c in after
    ]
    return guildcorps.Step(
        NAME,
        classquest.ACTION,
        8254,
        NAME + " crosses to Kalimdor",
        rows=tuple(
            guildcorps.Row(kind, command, "", guildjobs.source_for(action, NAME))
            for kind, command, action in rows
        ),
    )


def landed(**over):
    return json.dumps({"outcome": "arrived", "reason": "", "map": 1, **over})


class Sea(Realm):
    """The realm, where a crossing takes its time as a walk does."""

    SLOW = ("walk-to-", "cross-to-map")

    def land(self, status="applied", body=None, detail=""):
        # Ashore first: a bridge that reads between the two must not find a row
        # that landed and a member still at sea.
        self.stand(1300.0, -4400.0, continent=1)
        self.end_walk(status, body or landed(), detail)


class Timeline:
    """A fake monotonic clock: polls advance it, and the sea acts on schedule."""

    def __init__(self, sea, land_at=None, walk_ends_after=None):
        self.sea = sea
        self.t = 0.0
        self.land_at = land_at
        self.walk_ends_after = walk_ends_after
        self.walk_started = None

    def time(self):
        return self.sea.now

    def monotonic(self):
        return self.t

    async def sleep(self, seconds):
        self.t += float(seconds)
        self.tick()
        await _REAL_SLEEP(0)

    def rows(self):
        return [
            dict(row)
            for row in self.sea.db.execute(
                "SELECT command, status FROM overseer_command ORDER BY id"
            )
        ]

    def tick(self):
        rows = self.rows()
        if not rows:
            return
        first = rows[0]
        if (
            self.land_at is not None
            and len(rows) == 1
            and first["command"].startswith("cross-to-map")
            and first["status"] == "verifying"
            and self.t >= self.land_at
        ):
            self.sea.land()
            rows = self.rows()
        if self.walk_ends_after is None or len(rows) < 2:
            return
        walking = [
            row
            for row in rows[1:]
            if row["command"].startswith("walk-to-") and row["status"] == "verifying"
        ]
        if not walking:
            return
        if self.walk_started is None:
            self.walk_started = self.t
        if self.t - self.walk_started >= self.walk_ends_after:
            self.sea.end_walk()


def run_with_clock(process, clock, coroutine):
    with (
        process.patched(),
        mock.patch.object(bridge, "time", clock),
        mock.patch.object(bridge.asyncio, "sleep", clock.sleep),
    ):
        return asyncio.run(asyncio.wait_for(coroutine, 20))


class ThePlan(unittest.TestCase):
    def step(self, **over):
        m = eastern(quest_log={1498: COMPLETE}, quests_done=frozenset({1505}), **over)
        return guildjobs.class_step(m, book(), [], 20000.0)[0]

    def test_a_finished_quest_crosses_walks_and_hands_in(self):
        commands = [r.command for r in self.step().rows]
        self.assertEqual(commands[0], "cross-to-map map:1")
        self.assertTrue(commands[1].startswith("walk-to-spawn creature:"))
        self.assertEqual(commands[2:], ["turnin quest:1498"])

    def test_the_landing_step_is_the_walk_and_then_the_hand_in(self):
        step = self.step()
        ashore = guildjobs.landing_step(step, step.rows[1:])
        self.assertEqual(ashore.walk, step.rows[1])
        self.assertEqual([r.command for r in ashore.rows], ["turnin quest:1498"])

    def test_a_second_boat_is_a_crossing_and_takes_its_turn_like_one(self):
        step = crossing(ISLE)
        ashore = guildjobs.landing_step(step, step.rows[1:])
        self.assertIsNone(ashore.walk)
        self.assertTrue(bridge._is_crossing(ashore))

    def test_without_the_room_the_reward_needs_it_only_walks(self):
        b = book()
        b.quests[1498] = classquest.replace(b.quests[1498], reward_items=(5178,))
        m = eastern(
            quest_log={1498: COMPLETE}, quests_done=frozenset({1505}), free_slots=0
        )
        step = guildjobs.class_step(m, b, [], 20000.0)[0]
        self.assertEqual(len(step.rows), 2)
        self.assertTrue(step.rows[1].command.startswith("walk-to-spawn"))

    def test_a_crossing_for_an_unfinished_quest_is_one_row(self):
        step = guildjobs.class_step(eastern(), book(), [], 20000.0)[0]
        self.assertEqual([r.command for r in step.rows], ["cross-to-map map:1"])

    def test_the_book_puts_the_two_sides_where_the_case_needs_them(self):
        self.assertEqual(int(eastern().map_id), EASTERN)
        self.assertEqual({s.map_id for s in book().quests[1498].enders}, {KALIMDOR})


class TheBridge(unittest.TestCase):
    def setUp(self):
        self.sea = Sea(self)

    def cut(self, step, rows=1):
        Process(self.sea).stopped_after(step, rows)

    def full(self):
        return crossing(WALK, HAND_IN)

    def run_through(self, step, *events, process=None):
        """One bridge, `events` played each time a row is under way."""
        process = process or Process(self.sea)

        async def life():
            task = bridge_task(process, step)
            for event in events:
                want = len(self.sea.commands()) + 1
                await process._until(lambda want=want: len(self.sea.commands()) >= want)
                event()
            await task

        run(process, life())
        return process

    def test_it_lands_walks_and_hands_in_without_another_pass(self):
        process = self.run_through(self.full(), self.sea.land, self.sea.end_walk)
        self.assertEqual(self.sea.commands(), ["cross-to-map map:1", WALK, HAND_IN])
        self.assertEqual(process.bridge._job_steps, {})
        self.assertEqual(self.sea.memos, {})

    def test_the_second_boat_is_asked_for_once_where_the_first_lands(self):
        for refused in (False, True):
            with self.subTest(refused=refused):
                self.sea = sea = Sea(self)
                end = (ENDED, landed(outcome="refused"), "no route") if refused else ()
                process = self.run_through(
                    crossing(ISLE), sea.land, lambda s=sea, e=end: s.land(*e)
                )
                self.assertEqual(self.sea.commands(), ["cross-to-map map:1", ISLE])
                self.assertEqual(process.bridge._job_steps, {})
                self.assertEqual(self.sea.memos, {})

    def test_a_restart_on_the_first_boat_still_asks_for_the_second(self):
        self.cut(crossing(ISLE))
        process = Process(self.sea)

        async def life():
            await process.bridge._resume_job_walks_once()
            self.sea.land()
            await process._until(lambda: len(self.sea.commands()) == 2)
            self.sea.land()
            await asyncio.gather(*process.bridge._mail_walk_tasks)

        run(process, life())
        self.assertEqual(self.sea.commands(), ["cross-to-map map:1", ISLE])

    def test_a_crossing_that_ends_without_landing_writes_nothing_more(self):
        self.run_through(
            self.full(),
            lambda: self.sea.land(ENDED, landed(outcome="refused"), "it died"),
        )
        self.assertEqual(self.sea.commands(), ["cross-to-map map:1"])
        self.assertEqual(self.sea.memos, {})

    def test_walks_refused_before_the_crossing_do_not_leave_it_on_the_dock(self):
        """Five refused walks hold the member's next one for hours, which is
        longer than the trip. They were asked on the other side of the sea."""
        refused = {
            "status": "error",
            "command": WALK,
            "result": '{"outcome":"refused","reason":"no road","retryable":true}',
        }
        asked = []

        def rows(_holder, source, *_command):
            asked.append(source)
            walks = source == guildjobs.source_for(classquest.ACTION + "-walk", NAME)
            return [dict(refused, id=n, age=30 + n) for n in range(5) if walks]

        process = Process(self.sea)
        del process.bridge._retry_held  # the real gate
        with (
            mock.patch.object(bridge, "_retry_rows", rows),
            mock.patch.object(bridge, "_retry_rows_of", rows),
            mock.patch.object(bridge, "_crossings_held", dict),
        ):
            walk = guildjobs.landing_step(self.full(), self.full().rows[1:])
            with process.patched():
                self.assertTrue(asyncio.run(process.bridge._retry_held("gate", walk)))
            asked.clear()
            self.run_through(
                self.full(), self.sea.land, self.sea.end_walk, process=process
            )
        self.assertEqual(self.sea.commands(), ["cross-to-map map:1", WALK, HAND_IN])
        # The crossing itself still asks the gate.
        self.assertEqual(asked, [guildjobs.source_for(classquest.CROSS_ACTION, NAME)])

    def test_a_landed_walk_taking_twenty_minutes_gets_its_hand_in(self):
        timeline = Timeline(self.sea, land_at=10.0, walk_ends_after=1200.0)
        process = Process(self.sea)

        async def life():
            await process.bridge._run_job_step(self.full(), 600.0)

        run_with_clock(process, timeline, life())
        self.assertEqual(self.sea.commands(), ["cross-to-map map:1", WALK, HAND_IN])
        self.assertEqual(self.sea.memos, {})

    def test_a_near_walk_without_a_max_stays_on_the_near_clock(self):
        near = "walk-to-spawn creature:36094"
        for ends_after, handed_in in ((300.0, True), (400.0, False)):
            with self.subTest(ends_after=ends_after):
                sea = Sea(self)
                timeline = Timeline(sea, land_at=10.0, walk_ends_after=ends_after)
                process = Process(sea)

                async def life(process=process, near=near):
                    await process.bridge._run_job_step(crossing(near, HAND_IN), 600.0)

                run_with_clock(process, timeline, life())
                expected = ["cross-to-map map:1", near]
                if handed_in:
                    expected.append(HAND_IN)
                self.assertEqual(sea.commands(), expected)

    def test_a_restart_in_the_middle_keeps_the_walks_own_cap(self):
        process = Process(self.sea)

        async def first():
            task = asyncio.create_task(process.bridge._run_job_step(self.full(), 600.0))
            await process._until(lambda: len(self.sea.commands()) >= 1)
            self.sea.land()
            await process._until(
                lambda: (
                    (self.sea.read(jobwalks.KIND).get(NAME) or ({},))[0]
                    .get("walk", {})
                    .get("command")
                    == WALK
                )
            )
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        with process.patched():
            asyncio.run(asyncio.wait_for(first(), 20))
        memo = self.sea.read(jobwalks.KIND)[NAME][0]
        timeline = Timeline(self.sea, walk_ends_after=1200.0)
        resumed = Process(self.sea)

        async def second():
            await resumed.bridge._resume_job_walks_once()
            await asyncio.gather(*resumed.bridge._mail_walk_tasks)

        run_with_clock(resumed, timeline, second())
        self.assertEqual(
            (float(memo["cap"]), self.sea.commands()),
            (20000.0, ["cross-to-map map:1", WALK, HAND_IN]),
        )

    def test_a_broken_max_changes_nothing(self):
        for walk in (
            "walk-to-spawn creature:36094 max:",
            "walk-to-spawn creature:36094 max: ",
            "walk-to-spawn creature:36094 max:-5",
            "walk-to-spawn creature:36094 max:abc",
        ):
            with self.subTest(walk=walk):
                sea = Sea(self)
                timeline = Timeline(sea, land_at=10.0, walk_ends_after=400.0)
                process = Process(sea)

                async def life(process=process, walk=walk):
                    await process.bridge._run_job_step(crossing(walk, HAND_IN), 600.0)

                run_with_clock(process, timeline, life())
                self.assertEqual(sea.commands(), ["cross-to-map map:1", walk])

    def test_a_restart_at_sea_carries_it_on(self):
        self.cut(self.full())
        self.assertEqual(self.sea.commands(), ["cross-to-map map:1"])
        process = Process(self.sea)

        async def life():
            await process.bridge._resume_job_walks_once()
            held = set(process.bridge._job_steps)
            self.sea.land()
            await process._until(lambda: len(self.sea.commands()) == 2)
            self.sea.end_walk()
            await process._until(lambda: len(self.sea.commands()) == 3)
            return held

        self.assertEqual(run(process, life()), {NAME})
        self.assertEqual(self.sea.commands()[1:], [WALK, HAND_IN])

    def test_a_restart_over_the_landing_carries_on_only_where_it_landed(self):
        for name, continent, health, rows in (
            ("still there", 1, 100, 2),
            ("back on the ship", 0, 100, 1),
            ("dead", 1, 0, 1),
        ):
            with self.subTest(name=name):
                self.sea = Sea(self)
                self.cut(self.full())
                self.sea.land()
                self.sea.stand(1500.0, -4300.0, continent=continent, health=health)
                process = Process(self.sea)

                async def life(process=process, rows=rows):
                    await process.bridge._resume_job_walks_once()
                    if rows == 2:
                        await process._until(lambda: len(self.sea.commands()) == 2)
                        self.sea.end_walk()
                    tasks = list(process.bridge._mail_walk_tasks)
                    await asyncio.gather(*tasks)

                run(process, life())
                self.assertEqual(len(self.sea.commands()), rows + (rows == 2))


def bridge_task(process, step):
    process.bridge._job_steps[NAME] = 1.0
    return asyncio.create_task(process.bridge._run_job_step(step, 20000.0))


def run(process, coroutine):
    with process.patched():
        return asyncio.run(asyncio.wait_for(coroutine, 20))


if __name__ == "__main__":
    unittest.main()
