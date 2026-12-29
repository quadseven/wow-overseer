"""A Blood Elf reaches a creature-started class quest on the starting isles.

The Horde has no boat to map 530. The Undercity orb is the way back, and it
already carries a Blood Elf to a gameobject-started quest there. A quest whose
only giver is a creature on that map is the same walk: the giver is still
only on the isles. A race with no orb is still told that no boat sails there.
"""

import unittest

import classquest
import guildjobs
from test_classquest import who

PALADIN = 2
BLOOD_ELF = 10
ORC = 2
OUTLAND = 530
EASTERN = 0
KALIMDOR = 1
QUEST = 9678
SPELL = 7328
ORB_ENTRY = 184503
ORB = {
    "guid": 4401,
    "entry": ORB_ENTRY,
    "map_id": EASTERN,
    "x": 1805.0,
    "y": 349.0,
    "z": 70.9,
    "name": "Orb of Translocation",
}
GIVER = {
    "guid": 4402,
    "entry": 17717,
    "map_id": OUTLAND,
    "x": 9700.0,
    "y": -7200.0,
    "name": "Isle quest giver",
    "creature": 1,
}


def qrow():
    row = {
        "id": QUEST,
        "title": "The First Trial",
        "sort": 0,
        "min_level": 12,
        "races": 0,
        "classes": 1 << (PALADIN - 1),
        "prev": 0,
        "reward": 0,
        "display": SPELL,
        "grp": 0,
    }
    for i in range(1, 5):
        row["npc%d" % i] = 0
        row["npc_count%d" % i] = 0
    for i in range(1, 7):
        row["item%d" % i] = 0
        row["item_count%d" % i] = 0
    return row


def book(givers=()):
    rows = [dict(GIVER, quest=QUEST, role="start"), *givers]
    return classquest.build(
        quest_rows=[qrow()],
        giver_rows=rows,
        spawn_rows=[],
        loot_rows=[],
        start_rows=[],
        isle_orb_rows=[ORB],
    )


def paladin(race, **over):
    member = dict(
        class_id=PALADIN,
        race=race,
        level=60,
        map_id=EASTERN,
        x=1900.0,
        y=250.0,
        quest_log={},
        quests_done=frozenset(),
        known=frozenset(),
    )
    member.update(over)
    return who("Test Paladin", **member)


class CreatureGiverOnTheIsles(unittest.TestCase):
    def test_a_blood_elf_on_the_eastern_kingdoms_takes_the_orb(self):
        move, blocked = classquest.next_move(book(), paladin(BLOOD_ELF))
        self.assertEqual(
            (move.kind, move.quest, move.spot.entry, move.to_map),
            (classquest.ISLE_ORB, QUEST, ORB_ENTRY, OUTLAND),
        )
        self.assertEqual(blocked, [])

    def test_the_class_step_walks_to_the_orb_and_uses_it(self):
        step, _doing, _note = guildjobs.class_step(paladin(BLOOD_ELF), book(), [], 5000)
        self.assertIsNotNone(step)
        self.assertEqual(step.rows[0].command, "use-gameobject 184503")
        self.assertEqual(
            step.walk.command, "walk-to-spawn gameobject:4401 near:3 max:5000"
        )

    def walk_from(self, dx, dz):
        member = paladin(BLOOD_ELF, x=ORB["x"] + dx, y=ORB["y"], z=ORB["z"] + dz)
        step, _doing, _note = guildjobs.class_step(member, book(), [], 5000)
        return step.walk

    def test_a_member_beside_the_orb_uses_it_where_it_stands(self):
        self.assertIsNone(self.walk_from(2, 0))

    def test_a_member_on_the_floor_below_walks_up_to_it(self):
        self.assertIsNotNone(self.walk_from(2, -15))

    def test_a_member_across_the_room_walks_closer(self):
        self.assertIsNotNone(self.walk_from(9, 0))

    def test_the_quest_it_owes_is_not_named_as_out_of_reach(self):
        owed = classquest.owed(book(), paladin(BLOOD_ELF))
        self.assertEqual((owed.quest, owed.blocker), (QUEST, ""))
        self.assertIn("Orb of Translocation", owed.said)
        self.assertEqual(owed.to_map, OUTLAND)

    def test_the_quest_an_orc_owes_still_names_the_missing_boat(self):
        owed = classquest.owed(book(), paladin(ORC))
        self.assertEqual(owed.blocker, classquest.MAP)
        self.assertIn("no boat or zeppelin", owed.said)

    def test_a_blood_elf_on_kalimdor_crosses_to_the_orb_first(self):
        move, _blocked = classquest.next_move(
            book(), paladin(BLOOD_ELF, map_id=KALIMDOR, x=0.0, y=0.0)
        )
        self.assertEqual(
            (move.kind, move.quest, move.to_map),
            (classquest.CROSS, QUEST, EASTERN),
        )

    def test_a_race_with_no_orb_is_still_told_no_boat_sails_there(self):
        move, blocked = classquest.next_move(book(), paladin(ORC))
        self.assertIsNone(move)
        self.assertIn("no boat or zeppelin", blocked[0])

    def test_a_giver_on_the_members_own_map_is_walked_to(self):
        local = dict(GIVER, guid=4403, map_id=EASTERN, x=1910.0, y=260.0)
        move, blocked = classquest.next_move(
            book([dict(local, quest=QUEST, role="start")]), paladin(BLOOD_ELF)
        )
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, QUEST))
        self.assertEqual(move.spot.guid, 4403)
        self.assertEqual(blocked, [])


if __name__ == "__main__":
    unittest.main()
