"""Quest 566, WANTED: Baron Vardus (#3447): the world rows and the real hunt.

The ticket's one ledger row is a stall ("its objectives did not move for 2
hours of play") for one quester, Grakk. The stored reason records that one
attempt; it does not show the quest cannot be finished. The rows below were
read from the dev realm (2026-12-08, read-only), not typed in:

  566 WANTED: Baron Vardus (Hillsbrad Foothills, zone 267, quest level 40,
      minimum level 17): item 3626 x1, dropped by creature 2306.
  The poster gameobject 1763 starts it, with one spawn (guid 16999) at
  about -42.73, -937.63 on map 0. High Executor Darthalia (creature 2215,
  guid 15542) ends it. Baron Vardus (creature 2306) has one spawn
  (guid 16905) at about 1180.59, -555.90 on map 0, level 40, and respawns
  in 300 s. Item 3626 is a 100 percent quest-required drop from 2306.

The fixture carries those rows so the tests prove the hunt at the real
spawn, not a placeholder. The live attempts read the same way: Grakk's walk
was refused with "the road to the spawn crosses ground far above its level"
(a route refusal, so the stall clock did not count it), and Morwick's hunt
was refused with "the character has no free bag slot" after arriving beside
Vardus. No cause is keyed on a quest id: the lane cannot read the live
world, and such strings have claimed causes the world database contradicts
(#1953).
"""

import json
import unittest

import classhunt
import classquest
import questers
from test_questers import giver, mirra, quest, spawn

HILLSBRAD = 267
QUEST_ID, ITEM, VARDUS = 566, 3626, 2306
POSTER, ENDER = 1763, 2215
POSTER_GUID, ENDER_GUID, VARDUS_GUID = 16999, 15542, 16905
LEVEL, MIN_LEVEL = 40, 17
ABOVE = 3
VARDUS_AT = (1180.59, -555.904)
DARTHALIA_AT = (-33.3555, -927.892)
LETHAL_ROAD = "the road to the spawn crosses ground far above its level"
BAGS_FULL = "the character has no free bag slot"


def vardus_world():
    row = quest(
        QUEST_ID, HILLSBRAD, LEVEL, min_level=MIN_LEVEL, title="WANTED: Baron Vardus"
    )
    row.update(item1=ITEM, item_count1=1)
    poster = giver(
        QUEST_ID, "start", POSTER_GUID, POSTER, -42.7292, -937.625, name="WANTED"
    )
    poster["creature"] = 0
    ender = giver(
        QUEST_ID,
        "end",
        ENDER_GUID,
        ENDER,
        DARTHALIA_AT[0],
        DARTHALIA_AT[1],
        name="High Executor Darthalia",
    )
    vardus = spawn(
        VARDUS_GUID,
        VARDUS,
        VARDUS_AT[0],
        VARDUS_AT[1],
        level=LEVEL,
        name="Baron Vardus",
    )
    vardus["respawn"] = 300
    return questers.catalogue(
        [row],
        [poster, ender],
        [vardus],
        [{"item": ITEM, "entry": VARDUS}],
        [{"quest": QUEST_ID, "kind": "gameobject", "entry": POSTER}],
        [{"quest": QUEST_ID, "kind": "creature", "entry": ENDER}],
    )


def quester(level):
    return mirra(level=level, zone_id=HILLSBRAD, quests_done=frozenset())


def holder(**kw):
    base = dict(
        level=LEVEL,
        race=2,
        class_id=1,
        map_id=0,
        x=DARTHALIA_AT[0],
        y=DARTHALIA_AT[1],
        zone_id=HILLSBRAD,
        quest_log={QUEST_ID: questers.STATUS_INCOMPLETE},
        quest_progress={QUEST_ID: 0},
        quest_item_objectives={QUEST_ID: {}},
    )
    base.update(kw)
    return mirra(**base)


class WantedBaronVardus(unittest.TestCase):
    def test_the_world_rows_are_the_quest_and_its_real_spawn(self):
        cat = vardus_world()
        vardus = cat.quest(QUEST_ID)

        self.assertEqual(vardus.items, ((ITEM, 1),))
        self.assertEqual(vardus.drops, ((ITEM, VARDUS),))
        self.assertEqual(
            [(s.guid, s.entry) for s in vardus.fields], [(VARDUS_GUID, VARDUS)]
        )
        spot = vardus.fields[0]
        self.assertAlmostEqual(spot.x, VARDUS_AT[0], places=2)
        self.assertAlmostEqual(spot.y, VARDUS_AT[1], places=2)
        self.assertEqual((spot.level, spot.respawn), (LEVEL, 300))
        self.assertIn(("gameobject", POSTER), vardus.other_starts)

        poster, ender = vardus.starters[0], vardus.enders[0]
        self.assertEqual(
            (poster.guid, poster.entry, poster.creature), (POSTER_GUID, POSTER, False)
        )
        self.assertEqual((ender.guid, ender.entry), (ENDER_GUID, ENDER))

    def test_a_quester_three_levels_under_it_is_offered_it(self):
        cat = vardus_world()
        self.assertTrue(questers.open_to(cat, quester(LEVEL - ABOVE), QUEST_ID))

    def test_a_quester_further_under_it_is_not_offered_it(self):
        cat = vardus_world()
        self.assertFalse(questers.open_to(cat, quester(LEVEL - ABOVE - 1), QUEST_ID))
        self.assertFalse(questers.open_to(cat, quester(MIN_LEVEL), QUEST_ID))

    def test_the_poster_is_a_friendly_starter_for_the_take(self):
        cat = vardus_world()
        starters = questers.friendly_starters(cat, quester(LEVEL), cat.quest(QUEST_ID))
        self.assertEqual(
            [(s.guid, s.entry, s.creature) for s in starters],
            [(POSTER_GUID, POSTER, False)],
        )

    def test_a_holder_at_tarren_mill_hunts_vardus_at_his_real_spawn(self):
        cat = vardus_world()
        member = holder()
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(
            (plan.move.kind, plan.move.quest, plan.move.spot.guid),
            (classquest.HUNT, QUEST_ID, VARDUS_GUID),
        )

        step = questers.step_for(member, plan.move, 0, cat.quest(QUEST_ID))
        self.assertEqual(
            [r.command for r in step.rows],
            ["hunt-spawn creature:2306 item:3626 count:1 max:480"],
        )
        self.assertEqual(step.walk.command, "walk-to-spawn creature:16905 near:12")

    def test_a_lethal_road_refusal_is_not_work_on_the_quest(self):
        tried = [
            questers.Attempt(
                name="Grakk",
                command="walk-to-spawn creature:16905 near:12 max:20000",
                status="error",
                reason=LETHAL_ROAD,
                spawn=VARDUS_GUID,
                age_minutes=1,
            )
        ]
        self.assertIn(LETHAL_ROAD, questers.ROUTE_REFUSALS)
        self.assertTrue(questers.walk_refused("Grakk", tried))

    def test_a_full_bag_hunt_is_held_and_explains_the_attempt(self):
        answer = classhunt.judge(
            "Morwick",
            "error",
            BAGS_FULL,
            json.dumps(
                {
                    "outcome": "refused",
                    "reason": BAGS_FULL,
                    "retry": "later",
                    "entry": VARDUS,
                    "item": ITEM,
                }
            ),
            "hunt-spawn creature:2306 item:3626 count:1 max:480",
        )
        self.assertEqual(answer.state, classhunt.BAGS_FULL)

        tried = [
            questers.Attempt(
                name="Morwick",
                command="hunt-spawn creature:2306 item:3626 count:1 max:480",
                status="error",
                reason=BAGS_FULL,
                age_minutes=1,
            )
        ]
        self.assertTrue(questers.bags_full_hunt("Morwick", tried))

    def test_a_holder_with_the_looted_head_hands_in_at_darthalia(self):
        cat = vardus_world()
        member = holder(quest_progress={QUEST_ID: 1})
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(
            (plan.move.kind, plan.move.quest, plan.move.spot.guid),
            (classquest.TURN_IN, QUEST_ID, ENDER_GUID),
        )
        step = questers.step_for(member, plan.move, 0, cat.quest(QUEST_ID))
        self.assertEqual([r.command for r in step.rows], ["turnin quest:%d" % QUEST_ID])

    def test_the_full_hunt_loot_and_hand_in_loop_finishes_the_quest(self):
        cat = vardus_world()
        member = holder()
        log, done = dict(member.quest_log), set()
        for _ in range(6):
            plan = questers.plan(cat, member, questers.Clock(), 0.0)
            self.assertIsNotNone(plan.move, plan.line)
            if plan.move.kind == classquest.HUNT:
                log[QUEST_ID] = questers.STATUS_COMPLETE
            elif plan.move.kind == classquest.TURN_IN:
                self.assertEqual(plan.move.spot.guid, ENDER_GUID)
                log.pop(QUEST_ID)
                done.add(QUEST_ID)
                break
            member = questers.Member(
                **{
                    **member.__dict__,
                    "quest_log": log,
                    "quests_done": frozenset(done),
                    "quest_progress": {QUEST_ID: 1},
                }
            )
        self.assertEqual(done, {QUEST_ID})

    def test_a_level_sixty_holder_still_hunts_and_hands_in(self):
        # The proving world's quester: the live roster has levelled past the
        # quest, so only a holder at the realm's cap shows the loop works.
        cat = vardus_world()
        member = holder(level=60)
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(
            (plan.move.kind, plan.move.quest, plan.move.spot.guid),
            (classquest.HUNT, QUEST_ID, VARDUS_GUID),
        )
        looted = questers.Member(**{**member.__dict__, "quest_progress": {QUEST_ID: 1}})
        handed = questers.plan(cat, looted, questers.Clock(), 0.0)
        self.assertEqual(handed.move.kind, classquest.TURN_IN)
        self.assertEqual(handed.move.spot.guid, ENDER_GUID)

    def test_a_stall_in_the_ledger_is_one_attempt_not_a_fact_about_the_quest(self):
        cat = vardus_world()
        reason = questers._broken_reason(
            cat.quest(QUEST_ID),
            cat.facts[QUEST_ID],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertTrue(reason.startswith(questers.STALLED), reason)
        state = questers.ledger_state("broken", reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        held = questers.known_broken("Grakk", {}, {("Grakk", QUEST_ID): state})
        self.assertEqual(held, frozenset())


if __name__ == "__main__":
    unittest.main()
