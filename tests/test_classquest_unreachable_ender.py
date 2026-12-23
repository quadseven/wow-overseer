"""A finished class quest whose ender can never be reached does not cause a
crossing (Haggo, quest 7623).

own_side drops an ender that attacks the member's side. The hand-in is then
SOURCE ("every ender serves the other side") and that quest itself is not a
crossing. next_move used to skip the blocked hand-in and take the next
quest's crossing, so the finished quest still put the member on a boat.
A SOURCE hand-in now holds later crossings. An ender the member can deal
with still crosses, and work on this continent still goes ahead.
"""

from __future__ import annotations

import unittest

import classquest
from test_classquest import qrow, who

GNOME = 7
WARLOCK = 9
BANE, LATER = 7623, 7631
COMPLETE = classquest.STATUS_COMPLETE
# EnemyGroup 2 attacks the Alliance, 4 the Horde (test_classquest_own_side).
ATTACKS_ALLIANCE, ATTACKS_HORDE, NEUTRAL = 2, 4, 0


def giver(guid, name, quest, role, map_id, x, y, enemy_group):
    return dict(
        guid=guid,
        entry=guid,
        map_id=map_id,
        x=x,
        y=y,
        name=name,
        quest=quest,
        role=role,
        enemy_group=enemy_group,
        creature=1,
    )


def book(enders, starters):
    return classquest.build(
        quest_rows=[
            qrow(BANE, "Lord Banehollow", sort=-61, races=0),
            qrow(LATER, "Mor'zul's Orders", sort=-61, races=0, reward=5784),
        ],
        giver_rows=[*enders, *starters],
        spawn_rows=[],
        loot_rows=[],
    )


def bane(enemy_group, map_id):
    return giver(1, "Lord Banehollow", BANE, "end", map_id, 5100.0, -300.0, enemy_group)


def morzul(map_id):
    return giver(
        2, "Mor'zul Bloodbringer", LATER, "start", map_id, -7500.0, -700.0, NEUTRAL
    )


def haggo(**over):
    """A gnome warlock on Kalimdor, where Haggo stands, with 7623 finished."""
    base = dict(
        name="Haggo",
        race=GNOME,
        class_id=WARLOCK,
        level=60,
        map_id=1,
        x=6795.0,
        y=-4742.0,
        zone_id=618,
        quest_log={BANE: COMPLETE},
    )
    base.update(over)
    return who(**base)


class TheUnreachableEnder(unittest.TestCase):
    def move(self, enders, starters, **over):
        return classquest.next_move(book(enders, starters), haggo(**over))

    def test_a_hostile_hand_in_does_not_cross_for_a_later_quest(self):
        move, blocked = self.move((bane(ATTACKS_ALLIANCE, 1),), (morzul(0),))
        self.assertIsNone(move)
        text = "; ".join(blocked)
        self.assertIn("every ender of Lord Banehollow serves the other side", text)
        self.assertIn("does not cross", text)

    def test_the_hostile_hand_in_itself_is_not_a_crossing(self):
        only = classquest.build(
            quest_rows=[qrow(BANE, "Lord Banehollow", sort=-61, races=0)],
            giver_rows=[bane(ATTACKS_ALLIANCE, 0)],
            spawn_rows=[],
            loot_rows=[],
        )
        move, blocked = classquest.next_move(only, haggo())
        self.assertIsNone(move)
        text = "; ".join(blocked)
        self.assertIn("serves the other side", text)
        self.assertNotIn("does not cross", text)

    def test_an_ender_he_can_deal_with_on_the_other_continent_still_crosses(self):
        move, _blocked = self.move((bane(NEUTRAL, 0),), (morzul(0),))
        self.assertEqual(
            (move.kind, move.to_map, move.quest), (classquest.CROSS, 0, BANE)
        )
        move, _blocked = self.move((bane(ATTACKS_HORDE, 0),), (morzul(0),))
        self.assertEqual((move.kind, move.quest), (classquest.CROSS, BANE))

    def test_work_on_this_continent_still_goes_ahead(self):
        move, _blocked = self.move(
            (bane(ATTACKS_ALLIANCE, 1),),
            (morzul(1),),
        )
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, LATER))
        self.assertNotEqual(move.kind, classquest.CROSS)


if __name__ == "__main__":
    unittest.main()
