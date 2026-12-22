"""A class quest is taken from and handed in to a giver of the member's own side
(#4506).

A quest both sides may do has givers on each. The planner took the nearest by
yards alone, so Alliance shamans on Kalimdor were walked to the Horde's shaman
trainers for Elemental Mastery and the module refused the walk. The givers below
are that quest's own, with their faction template and the EnemyGroup the client
gives it (2 attacks the Alliance, 4 the Horde); they are read with the book's own
GIVERS_SQL. The quest is given a spell reward so that the planner owes it.
"""

from __future__ import annotations

import unittest

import classquest
from test_classquest import class_plan, class_steps, qrow, who
from test_classquest_late_handins import (
    COMPLETE,
    EASTERN,
    KALIMDOR,
    SHAMAN,
    insert,
    realm,
)

ORC, DRAENEI = 2, 11
QUEST, SPELL = 8410, 16166
SILN, JAVAD, BATHRAH = 26656, 1815, 4500
HORDE, ALLIANCE, NEUTRAL = (104, 2), (1638, 4), (35, 0)
# spawn guid: (name, map, x, y, (faction template, its EnemyGroup))
PEOPLE = {
    SILN: ("Siln Skychaser", KALIMDOR, -996.9, 278.5, HORDE),
    JAVAD: ("Farseer Javad", EASTERN, -4720.3, -1150.1, ALLIANCE),
    BATHRAH: ("Bath'rah the Windwatcher", EASTERN, 190.0, -1400.0, NEUTRAL),
}


def book(case, starters=(SILN, JAVAD), enders=(BATHRAH,)):
    db = realm({})
    case.addCleanup(db.close)
    for faction, enemy in {person[-1] for person in PEOPLE.values()}:
        insert(db, "acore_world.factiontemplate_dbc", ID=faction, EnemyGroup=enemy)
    for guid, (name, map_id, x, y, (faction, _enemy)) in PEOPLE.items():
        insert(
            db, "acore_world.creature_template", entry=guid, name=name, faction=faction
        )
        insert(
            db,
            "acore_world.creature",
            guid=guid,
            id=guid,
            map=map_id,
            position_x=x,
            position_y=y,
        )
    for table, people in (("starter", starters), ("ender", enders)):
        for guid in people:
            insert(db, "acore_world.creature_quest" + table, id=guid, quest=QUEST)
    givers = db.execute(classquest.GIVERS_SQL.format(quests=QUEST))
    return classquest.build(
        quest_rows=[qrow(QUEST, "Elemental Mastery", sort=-82, races=0, reward=SPELL)],
        giver_rows=[dict(r) for r in givers],
        spawn_rows=[],
        loot_rows=[],
    )


def shaman(race, **over):
    """A shaman in Thunder Bluff, beside the Horde's giver."""
    base = dict(
        class_id=SHAMAN, race=race, level=51, map_id=KALIMDOR, x=-990.0, y=270.0
    )
    base.update(over)
    return who(**base)


class TheGiver(unittest.TestCase):
    def move(self, member, b):
        return classquest.next_move(b, member)

    def test_the_horde_shaman_takes_it_beside_it(self):
        move, _ = self.move(shaman(ORC), book(self))
        self.assertEqual((move.kind, move.spot.guid), (classquest.TAKE, SILN))

    def test_the_alliance_shaman_crosses_to_its_own_giver(self):
        move, _ = self.move(shaman(DRAENEI), book(self))
        self.assertEqual((move.kind, move.to_map), (classquest.CROSS, EASTERN))
        ashore = shaman(DRAENEI, map_id=EASTERN, x=-4700.0, y=-1100.0)
        move, _ = self.move(ashore, book(self))
        self.assertEqual((move.kind, move.spot.guid), (classquest.TAKE, JAVAD))

    def test_with_no_giver_of_its_side_it_stays_and_the_line_says_why(self):
        move, blocked = self.move(shaman(DRAENEI), book(self, starters=(SILN,)))
        self.assertIsNone(move)
        self.assertIn(
            "every giver of Elemental Mastery serves the other side", "; ".join(blocked)
        )

    def test_the_plan_writes_no_walk_to_the_other_sides_giver(self):
        steps = class_steps(class_plan([shaman(DRAENEI)], book(self)))
        commands = [r.command for s in steps for r in (*s.rows, s.walk) if r]
        self.assertNotIn(str(SILN), " ".join(commands))


class TheHandIn(unittest.TestCase):
    def done(self, race, **over):
        return shaman(race, quest_log={QUEST: COMPLETE}, **over)

    def test_it_is_handed_in_on_the_members_own_side(self):
        b = book(self, enders=(SILN, JAVAD))
        move, _ = classquest.next_move(b, self.done(ORC))
        self.assertEqual((move.kind, move.spot.guid), (classquest.TURN_IN, SILN))
        move, _ = classquest.next_move(b, self.done(DRAENEI))
        self.assertEqual((move.kind, move.to_map), (classquest.CROSS, EASTERN))

    def test_a_neutral_ender_takes_it_from_both(self):
        for race in (ORC, DRAENEI):
            with self.subTest(race=race):
                there = self.done(race, map_id=EASTERN, x=0.0, y=-1400.0)
                move, _ = classquest.next_move(book(self), there)
                self.assertEqual(
                    (move.kind, move.spot.guid), (classquest.TURN_IN, BATHRAH)
                )

    def test_the_hand_in_of_any_complete_quest_picks_the_side_too(self):
        b = book(self, enders=(SILN, JAVAD))
        guids = {
            race: [m.spot.guid for m in classquest.handins(b, member) if m.spot]
            for race, member in ((ORC, self.done(ORC)), (DRAENEI, self.done(DRAENEI)))
        }
        self.assertEqual(guids, {ORC: [SILN], DRAENEI: []})


if __name__ == "__main__":
    unittest.main()
