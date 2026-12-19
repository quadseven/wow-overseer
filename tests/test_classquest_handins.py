"""A complete class quest is handed in, whether or not it grants a missing spell (#4400).

Read on the dev realm on 2026-12-19: ten level-60 raid seats held class quests at
status 1 (Cenarion Aid 8254, Magecraft 8250, Call of Air 1531 and 9554, and more).
The class planner walked a member only along the chain of a reward spell it
lacked, so a complete quest that grants no spell, or whose spell the seat already
knows, never became a turn-in errand.
"""

import unittest

import classquest
from test_classquest import (
    PRIEST,
    UZZEK,
    class_plan,
    class_steps,
    qrow,
    who,
)

CENARION_AID = 8254
CALL_OF_AIR_A, CALL_OF_AIR_B = 1531, 9554
SHAMAN = 7
AID_ENDER = dict(UZZEK, guid=90001, entry=15191, name="Windcaller Proudhorn")


def ender_of(*quests, spawn=AID_ENDER):
    return [dict(spawn, quest=q, role="end") for q in quests]


def aid_book(extra_rows=(), extra_givers=()):
    rows = [
        qrow(CENARION_AID, "Cenarion Aid", sort=-262, classes=16, min_level=50),
        *extra_rows,
    ]
    return classquest.build(
        quest_rows=rows,
        giver_rows=ender_of(CENARION_AID) + list(extra_givers),
        spawn_rows=[],
        loot_rows=[],
    )


def priest(**over):
    base = dict(class_id=PRIEST, level=60, quest_log={CENARION_AID: 1})
    base.update(over)
    return who("Uzza", **base)


class TheLeftoverHandIn(unittest.TestCase):
    def test_a_complete_quest_that_grants_no_spell_is_handed_in(self):
        move, blocked = classquest.next_move(aid_book(), priest())
        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.TURN_IN, CENARION_AID, AID_ENDER["entry"]),
        )
        self.assertEqual(blocked, [])

    def test_an_incomplete_quest_is_not_handed_in(self):
        m = priest(quest_log={CENARION_AID: 3})
        self.assertIsNone(classquest.next_move(aid_book(), m)[0])

    def test_a_quest_of_another_class_is_not_this_members_to_hand_in(self):
        m = priest(class_id=1)
        self.assertIsNone(classquest.next_move(aid_book(), m)[0])

    def test_a_variant_whose_spell_is_known_is_still_handed_in(self):
        rows = [
            qrow(CALL_OF_AIR_A, "Call of Air", classes=64, reward=8385, min_level=30),
            qrow(CALL_OF_AIR_B, "Call of Air", classes=64, reward=8385, min_level=30),
        ]
        b = aid_book(rows, ender_of(CALL_OF_AIR_A, CALL_OF_AIR_B))
        m = priest(
            class_id=SHAMAN,
            known=frozenset({8385}),
            quest_log={CALL_OF_AIR_B: 1},
        )
        move, _ = classquest.next_move(b, m)
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, CALL_OF_AIR_B))

    def test_an_ender_on_another_map_is_named_not_dropped(self):
        m = priest(map_id=530, x=0.0, y=0.0, no_crossing={0: "no transport"})
        move, blocked = classquest.next_move(aid_book(), m)
        self.assertIsNone(move)
        self.assertIn("Cenarion Aid", blocked[0])

    def test_the_guild_job_writes_the_turnin_row(self):
        m = priest(
            x=AID_ENDER["x"] + 10.0, y=AID_ENDER["y"], map_id=AID_ENDER["map_id"]
        )
        steps = class_steps(class_plan([m], aid_book()))
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].rows[0].command, "turnin quest:%d" % CENARION_AID)


if __name__ == "__main__":
    unittest.main()
