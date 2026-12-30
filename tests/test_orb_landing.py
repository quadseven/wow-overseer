"""The orb must hand a member straight to its class quest on the isles."""

import asyncio
import unittest
from dataclasses import replace

import classquest
import guildjobs
import jobwalks
from test_classquest_gameobject_starters import blood_elf_warlock, book, RUNE_QUEST
from test_classquest_isle_creature_giver import (
    BLOOD_ELF,
    GIVER,
    book as creature_book,
    paladin,
)
from test_classquest_stall_release import died
from test_crossing_walks_on import run
from test_job_walks_resume import NAME, Process, Realm, result

# The orb and rune spawns and quest in the gameobject starter fixture.
CLICK = "use-gameobject 184503"
WALK = "walk-to-spawn gameobject:2002 max:5000"
TAKE = "take quest:9619"


def at_orb():
    member = replace(blood_elf_warlock(x=50, y=50, z=0), name=NAME)
    quests = book()
    quests = replace(quests, isle_orbs=(replace(quests.isle_orbs[0], z=0),))
    return guildjobs.class_step(member, quests, [], 5000)[0]


class Plan(unittest.TestCase):
    def test_creature_and_gameobject(self):
        step = guildjobs.class_step(paladin(BLOOD_ELF), creature_book(), [], 5000)[0]
        # GIVER and QUEST from the paladin fixture.
        self.assertEqual(
            [r.command for r in step.rows],
            [CLICK, "walk-to-spawn creature:4402 max:5000", "take quest:9678"],
        )
        self.assertEqual([r.command for r in at_orb().rows], [CLICK, WALK, TAKE])

    def full(self, **over):
        quests = book()
        quests.quests[RUNE_QUEST] = replace(quests.quests[RUNE_QUEST], provided=(123,))
        member = blood_elf_warlock(**over)
        return guildjobs.class_step(member, quests, [], 5000)

    def test_a_full_member_makes_room_before_the_orb(self):
        step, _doing, note = self.full(free_slots=0)[:3]
        self.assertIsNone(step)
        self.assertIn("no room for its class quest", note)
        grey = guildjobs.Carried(5, 9, quality=0, sell_price=7, name="Torn Bearskin")
        step = self.full(free_slots=0, carried=(grey,))[0]
        self.assertEqual(step.action, guildjobs.ROOM_ACTION)

    def test_one_free_slot_is_enough_for_the_provided_item(self):
        step = self.full(free_slots=1)[0]
        self.assertEqual([r.command for r in step.rows], [CLICK, WALK, TAKE])

    def test_lethal_walk_is_held(self):
        m = paladin(BLOOD_ELF)
        deaths = [died(age, GIVER["guid"], m.name) for age in (150, 400)]
        step = guildjobs.class_step(m, creature_book(), deaths, 5000)[0]
        self.assertEqual([r.command for r in step.rows], [CLICK])

    def test_an_unchanged_click_cannot_hold_a_crossing(self):
        source = guildjobs.source_for(classquest.CROSS_ACTION, NAME)
        row = dict(command=CLICK, status="unchanged", age=0)
        self.assertIsNone(guildjobs.retry_hold(source, CLICK, [row]))
        self.assertIsNotNone(
            guildjobs.retry_hold(source, CLICK, [dict(row, status="error")])
        )


class Landing(unittest.TestCase):
    def prepare(self):
        self.realm = Realm(self)
        self.realm.SLOW = ("walk-to-", "use-gameobject")

    def land(self, status="unchanged", **stand):
        stand.setdefault("continent", 530)
        self.realm.stand(50, 50, **stand)
        body = '{"pet_added":true}' if status == "applied" else '{"outcome":"nothing"}'
        self.realm.end_walk(status, body)

    def run_landing(self, fights=0):
        self.prepare()
        process = Process(self.realm)

        async def life():
            process.bridge._job_steps[NAME] = 1
            task = asyncio.create_task(process.bridge._run_job_step(at_orb(), 5000))
            await process._until(lambda: self.realm.commands() or task.done())
            self.land()
            # The ordinary giver walk retries combat once (guildroute).
            for i in range(fights):
                await process._until(
                    lambda i=i: len(self.realm.commands()) == 2 + i or task.done()
                )
                self.realm.end_walk(
                    "error", detail="entered combat on the way to the spawn"
                )
            await process._until(
                lambda: len(self.realm.commands()) == 2 + fights or task.done()
            )
            if not task.done():
                self.assertIn(NAME, process.bridge._job_steps)
                self.realm.end_walk()
            await task

        run(process, life())
        process.bridge._retry_held.assert_awaited_once()

    def test_unchanged_lands_and_takes_in_the_same_step(self):
        self.run_landing()
        self.assertEqual(self.realm.commands(), [CLICK, WALK, TAKE])

    def test_combat_retries_the_walk_once_and_never_repeats_the_orb(self):
        self.run_landing(fights=2)
        self.assertEqual(self.realm.commands(), [CLICK, WALK, WALK])

    def resume_to_walk(self, pending=False):
        process = Process(self.realm)

        async def life():
            await process.bridge._resume_job_walks_once()
            tasks = list(process.bridge._mail_walk_tasks)
            if pending:
                self.land()

            def saved_walk():
                memo = self.realm.read(jobwalks.KIND).get(NAME)
                return memo and memo[0]["walk"]["command"] == WALK

            await process._until(lambda: saved_walk() or all(t.done() for t in tasks))
            self.assertTrue(saved_walk())
            for task in tasks:
                task.cancel()
            for task in tasks:
                with self.assertRaises(asyncio.CancelledError):
                    await task

        run(process, life())
        self.assertEqual(self.realm.commands(), [CLICK, WALK])

    def test_restart_after_click_and_during_the_giver_walk(self):
        self.prepare()
        Process(self.realm).stopped_after(at_orb(), 1)
        self.land("applied")
        self.resume_to_walk()
        self.realm.end_walk(body=result(map=530, spawn={"x": 50, "y": 50}))
        Process(self.realm).started()
        self.assertEqual(self.realm.commands(), [CLICK, WALK, TAKE])

    def test_restart_during_click_and_failed_walk(self):
        self.prepare()
        Process(self.realm).stopped_after(at_orb(), 1)
        self.resume_to_walk(pending=True)
        self.realm.end_walk("error", detail="died on the way to the spawn")
        Process(self.realm).started()
        self.assertEqual(self.realm.commands(), [CLICK, WALK])

    def test_only_a_fresh_living_peaceful_landing_allows_the_walk(self):
        for over in (
            dict(age=1),
            dict(health=0),
            dict(combat=1),
            dict(continent=0),
            dict(age=121),
        ):
            with self.subTest(over=over):
                self.prepare()
                Process(self.realm).stopped_after(at_orb(), 1)
                self.land("applied", **over)
                Process(self.realm).started()
                self.assertEqual(self.realm.commands(), [CLICK])
                self.assertFalse(self.realm.read(jobwalks.KIND))
