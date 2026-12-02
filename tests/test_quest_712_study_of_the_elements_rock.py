"""Quest 712's item drop remains actionable after one quester's stall."""

import unittest

import classhunt
import classquest
import questers
from test_questers import HUMAN, PRIEST, giver, mirra, quest, spawn

STUDY_OF_THE_ELEMENTS_ROCK = 712
PREVIOUS_QUEST = 711
BADLANDS = 15
BRACERS_OF_ROCK_BINDING = 4628
ROCK_ELEMENTAL = 2736


def study_world():
    """Use the ticket's quest, prerequisite, item, and creature entries."""
    study = quest(
        STUDY_OF_THE_ELEMENTS_ROCK,
        BADLANDS,
        42,
        min_level=35,
        prev=PREVIOUS_QUEST,
        title="Study of the Elements: Rock",
    )
    study.update(item1=BRACERS_OF_ROCK_BINDING, item_count1=5)
    # The brief gives no giver, ender, or spawn rows. These use the shapes
    # read by questers.GIVERS_SQL and questers.SPAWNS_SQL for this fixture.
    givers = [
        giver(STUDY_OF_THE_ELEMENTS_ROCK, "start", 9712, 9712, 0.0, 0.0),
        giver(STUDY_OF_THE_ELEMENTS_ROCK, "end", 9713, 9712, 0.0, 0.0),
    ]
    droppers = [spawn(92736, ROCK_ELEMENTAL, 100.0, 0.0, level=40)]
    return questers.catalogue(
        [study],
        givers,
        droppers,
        [{"item": BRACERS_OF_ROCK_BINDING, "entry": ROCK_ELEMENTAL}],
        [{"quest": STUDY_OF_THE_ELEMENTS_ROCK, "kind": "creature", "entry": 9712}],
        [{"quest": STUDY_OF_THE_ELEMENTS_ROCK, "kind": "creature", "entry": 9712}],
    )


def holder(item_count=0, status=questers.STATUS_INCOMPLETE):
    return mirra(
        name="SampleQuester",
        level=42,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=BADLANDS,
        x=100.0,
        y=0.0,
        quests_done=frozenset({PREVIOUS_QUEST}),
        quest_log={STUDY_OF_THE_ELEMENTS_ROCK: status},
        quest_progress={STUDY_OF_THE_ELEMENTS_ROCK: item_count},
        quest_item_objectives={
            STUDY_OF_THE_ELEMENTS_ROCK: {BRACERS_OF_ROCK_BINDING: item_count}
        },
    )


class StudyOfTheElementsRock(unittest.TestCase):
    def test_the_catalogue_keeps_the_required_item_and_its_dropper(self):
        study = study_world().quest(STUDY_OF_THE_ELEMENTS_ROCK)

        self.assertEqual(study.items, ((BRACERS_OF_ROCK_BINDING, 5),))
        self.assertEqual(study.drops, ((BRACERS_OF_ROCK_BINDING, ROCK_ELEMENTAL),))
        self.assertEqual({field.entry for field in study.fields}, {ROCK_ELEMENTAL})

    def test_a_stored_stall_does_not_hold_the_quest_from_its_dropper(self):
        cat = study_world()
        ledger = {
            ("SampleQuester", STUDY_OF_THE_ELEMENTS_ROCK): questers.ledger_state(
                questers.LEDGER_BROKEN, questers.STALLED
            )
        }
        held = questers.known_broken("SampleQuester", {}, ledger)

        plan = questers.plan(cat, holder(), questers.Clock(), 0.0, broken=held)

        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.HUNT, 712))
        self.assertEqual(plan.move.spot.entry, ROCK_ELEMENTAL)
        step = questers.step_for(holder(), plan.move, 0, cat.quest(712))
        self.assertEqual(
            [row.command for row in step.rows],
            [
                "hunt-spawn creature:2736 item:4628 count:5 max:%d"
                % classhunt.MAX_SECONDS
            ],
        )

    def test_a_quester_with_the_required_items_can_hand_the_quest_in(self):
        cat = study_world()
        member = holder(
            item_count=5,
            status=questers.STATUS_COMPLETE,
        )

        plan = questers.plan(cat, member, questers.Clock(), 0.0)

        self.assertEqual(
            (plan.move.kind, plan.move.quest),
            (classquest.TURN_IN, STUDY_OF_THE_ELEMENTS_ROCK),
        )


if __name__ == "__main__":
    unittest.main()
