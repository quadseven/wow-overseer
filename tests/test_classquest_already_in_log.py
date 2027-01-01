"""A class-quest take refused "already in the quest log" feeds the live status into the log (#4431).

When the saved character_queststatus lags behind the live worldserver, DoQuest
refuses `take quest:<id>` with reason "already in the quest log" and writes the
live status (1=complete, 3=incomplete, 5=failed) into the JSON result. Mirror
questers.settled in guildjobs.recent_from_rows and guildjobs.with_recent_takes
so every class advances to HUNT/USE, TURN_IN, or ABANDON instead of asking
`take quest:` again, and leave ALREADY_IN_LOG out of retrygate.hold for
classquest.ACTION.
"""

import json
import unittest

import classquest
import guildjobs
import questledger
import retrygate
from test_classquest_use import giver, qrow, spawn

KALIMDOR = 1
DRUID, TAUREN = 11, 6
QUEST_6127, NEXT_6128, REWARD_SPELL = 6127, 6128, 8946
TARGET_NPC = 12345
GIVER = dict(spawn(42334, 11802, 8020.0, -2678.74, "Dendrite Starblaze", KALIMDOR))
TARGET = dict(spawn(50001, TARGET_NPC, 7950.0, -2550.0, "Poisoned Target", KALIMDOR))


def druid_book():
    return classquest.build(
        quest_rows=[
            qrow(
                QUEST_6127,
                "The Principal Source",
                sort=-263,
                classes=1 << (DRUID - 1),
                races=1 << (TAUREN - 1),
                min_level=14,
                npc1=TARGET_NPC,
                npc_count1=1,
            ),
            qrow(
                NEXT_6128,
                "Gathering the Cure",
                sort=-263,
                classes=1 << (DRUID - 1),
                races=1 << (TAUREN - 1),
                min_level=14,
                prev=QUEST_6127,
                reward=REWARD_SPELL,
                display=REWARD_SPELL,
            ),
        ],
        giver_rows=[
            giver(q, role, GIVER)
            for q in (QUEST_6127, NEXT_6128)
            for role in ("start", "end")
        ],
        spawn_rows=[TARGET],
        loot_rows=[],
    )


def hoofhearted(**over):
    base = dict(
        name="Hoofhearted",
        guild="Bonkers",
        role=guildjobs.RAIDER,
        level=60,
        class_id=DRUID,
        race=TAUREN,
        online=True,
        map_id=KALIMDOR,
        x=8000.0,
        y=-2650.0,
        zone_id=493,
        eligible=True,
        quest_log={},
    )
    base.update(over)
    return guildjobs.Member(**base)


def already_in_log_row(quest_id, status, age=2, name="Hoofhearted", truncated=False):
    if truncated:
        res = '{"outcome":"refused","reason":"already in the quest log"'
    else:
        res = json.dumps(
            {
                "outcome": "refused",
                "reason": questledger.ALREADY_IN_LOG,
                "quest_id": quest_id,
                "giver": 11802,
                "status": status,
                "retryable": True,
            },
            separators=(",", ":"),
        )
    return {
        "id": 2400092,
        "target_name": name,
        "source": guildjobs.source_for(classquest.ACTION, name),
        "command": "take quest:%d" % quest_id,
        "status": "error",
        "age": age,
        "result": res,
    }


class ClassQuestAlreadyInLogTests(unittest.TestCase):
    def test_status_3_advances_to_hunt_and_does_not_mark_recently_taken(self):
        recent = guildjobs.recent_from_rows([already_in_log_row(QUEST_6127, 3)])
        settled = guildjobs.with_recent_takes(hoofhearted(), recent)
        self.assertEqual(
            settled.quest_log.get(QUEST_6127), classquest.STATUS_INCOMPLETE
        )
        self.assertNotIn(QUEST_6127, settled.recently_taken)
        move, _ = classquest.next_move(druid_book(), settled)
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, QUEST_6127))

    def test_status_1_advances_to_turn_in(self):
        recent = guildjobs.recent_from_rows([already_in_log_row(QUEST_6127, 1)])
        settled = guildjobs.with_recent_takes(hoofhearted(), recent)
        self.assertEqual(settled.quest_log.get(QUEST_6127), classquest.STATUS_COMPLETE)
        move, _ = classquest.next_move(druid_book(), settled)
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QUEST_6127))

    def test_status_5_advances_to_abandon(self):
        recent = guildjobs.recent_from_rows([already_in_log_row(QUEST_6127, 5)])
        settled = guildjobs.with_recent_takes(hoofhearted(), recent)
        self.assertEqual(settled.quest_log.get(QUEST_6127), classquest.STATUS_FAILED)
        move, _ = classquest.next_move(druid_book(), settled)
        self.assertEqual((move.kind, move.quest), (classquest.ABANDON, QUEST_6127))

    def test_truncated_result_falls_back_to_incomplete(self):
        recent = guildjobs.recent_from_rows(
            [already_in_log_row(QUEST_6127, 0, truncated=True)]
        )
        settled = guildjobs.with_recent_takes(hoofhearted(), recent)
        self.assertEqual(
            settled.quest_log.get(QUEST_6127), classquest.STATUS_INCOMPLETE
        )

    def test_dropped_since_refusal_is_not_restored(self):
        rows = [
            already_in_log_row(QUEST_6127, 3, age=5),
            {
                "id": 2400099,
                "target_name": "Hoofhearted",
                "source": guildjobs.source_for(classquest.ACTION, "Hoofhearted"),
                "command": "abandon quest:%d" % QUEST_6127,
                "status": "delivered",
                "age": 2,
                "result": '{"outcome":"abandoned"}',
            },
        ]
        recent = guildjobs.recent_from_rows(rows)
        settled = guildjobs.with_recent_takes(hoofhearted(), recent)
        self.assertNotIn(QUEST_6127, settled.quest_log)

    def test_expired_refusal_is_ignored(self):
        recent = guildjobs.recent_from_rows(
            [already_in_log_row(QUEST_6127, 3, age=classquest.TAKE_SETTLE_MINUTES)]
        )
        settled = guildjobs.with_recent_takes(hoofhearted(), recent)
        self.assertNotIn(QUEST_6127, settled.quest_log)

    def test_retry_hold_leaves_out_already_in_log_for_classquest(self):
        source = guildjobs.source_for(classquest.ACTION, "Hoofhearted")
        rows = [
            already_in_log_row(QUEST_6127, 3, age=i + 1)
            for i in range(retrygate.GIVE_UP_AFTER + 2)
        ]
        self.assertIsNone(
            guildjobs.retry_hold(source, "turnin quest:%d" % QUEST_6127, rows)
        )


if __name__ == "__main__":
    unittest.main()
