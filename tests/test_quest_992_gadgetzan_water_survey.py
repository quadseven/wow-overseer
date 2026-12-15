"""Gadgetzan Water Survey (quest 992, Tanaris, level 46): the Tapped Dowsing
Widget it requires (item 8585) has no source in the world rows.

The ticket names the world rows: QuestLevel 46, MinLevel 38, an item objective
(RequiredItemId1 = 8585, RequiredItemCount1 = 1). No creature drops item 8585,
no chest holds it, and no quest hands it over. A quester can never collect it,
so the quest is broken with an unsourced-item stall.
"""

import unittest

import classquest
import questledger
import questers
from test_questers import giver, mirra, quest, world

TANARIS = 440
GADGETZAN_WATER_SURVEY = 992
TAPPED_DOWSING_WIDGET = 8585
GIVER = 9002


def water_survey_world():
    row = quest(
        GADGETZAN_WATER_SURVEY,
        TANARIS,
        46,
        min_level=38,
        title="Gadgetzan Water Survey",
    )
    row.update(item1=TAPPED_DOWSING_WIDGET, item_count1=1, npc_count1=0)
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(GADGETZAN_WATER_SURVEY, "start", 9901, GIVER, 0, 0),
            giver(GADGETZAN_WATER_SURVEY, "end", 9901, GIVER, 0, 0),
        ],
    )


def holder(**kw):
    base = dict(
        level=46,
        zone_id=TANARIS,
        quest_log={GADGETZAN_WATER_SURVEY: questers.STATUS_INCOMPLETE},
        quest_progress={GADGETZAN_WATER_SURVEY: 0},
        quest_item_objectives={GADGETZAN_WATER_SURVEY: {TAPPED_DOWSING_WIDGET: 0}},
    )
    base.update(kw)
    return mirra(**base)


class GadgetzanWaterSurveyHasNoSourceForTheWidget(unittest.TestCase):
    def test_the_widget_has_no_source_at_all(self):
        cat = water_survey_world()
        self.assertEqual(
            classquest.unsourced_items(cat.quest(GADGETZAN_WATER_SURVEY)),
            ((TAPPED_DOWSING_WIDGET, 1),),
        )

    def test_two_idle_hours_give_an_unsourced_item_stall(self):
        cat = water_survey_world()
        member = holder()
        vendor_item = questers._vendor_item(
            cat.quest(GADGETZAN_WATER_SURVEY),
            member.quest_item_objectives.get(GADGETZAN_WATER_SURVEY, {}),
        )
        reason = questers._broken_reason(
            cat.quest(GADGETZAN_WATER_SURVEY),
            cat.facts[GADGETZAN_WATER_SURVEY],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
            vendor_item=vendor_item,
        )
        self.assertTrue(questledger.is_unsourced_stall(reason))
        self.assertIn(str(TAPPED_DOWSING_WIDGET), reason)


if __name__ == "__main__":
    unittest.main()
