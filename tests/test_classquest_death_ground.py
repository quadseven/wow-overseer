"""A class step holds out of the ground a member keeps dying in (#3047).

Two level-60 knights of guild Bonkers stood on the death knight start map
(map 609, The Scarlet Enclave) and kept dying at the Havenshire stables for
a week - one of them 51 times, 30 of them to the stable master there - while
the pass that kept walking them in was the class quest's own rung. Every
other rung already honors a death loop's zone avoidance (#2591), and the
loop's own rung plans no quest while the loop is listed; but on the passes
where the rolling window dips and the loop goes unlisted, the zone stays
avoided for deathloop.AVOID_SECONDS after the newest death, the rungs open
up, and the class step walked the knight straight back into the killing
ground. Map 609 carries no zone geometry in zones.json, so a spot there
reads zone id 0 and the hold falls back to the member's own live zone read.
The quest below is one of the chain quests the pair held (a gameobject
objective on the start map, read from a negative RequiredNpcOrGo); rows are
built as the bridge reads them.
"""

import unittest

import classquest
import deathloop
import guildjobs
from test_classquest import class_plan, class_steps, qrow, who

DK = 6
ENCLAVE = 609
STABLES_ZONE = 4298
# A spot on the Havenshire stables' ground; map 609 has no zone geometry,
# so places.zone_id_at reads 0 for it and the member's live zone decides.
STABLES = (2363.0, -5884.0)
QUEST = 12641
REWARD_SPELL = 53428
GATE = 65931
NAME = "Saevor"
HOLD_IN = "keeps dying in"


def knight(name=NAME, **over):
    return who(
        name,
        class_id=DK,
        level=60,
        map_id=ENCLAVE,
        x=STABLES[0],
        y=STABLES[1],
        zone_id=STABLES_ZONE,
        quest_log={QUEST: classquest.STATUS_INCOMPLETE},
        **over,
    )


def gate_spawn():
    return {
        "guid": 90001,
        "entry": GATE,
        "map_id": ENCLAVE,
        "x": STABLES[0],
        "y": STABLES[1],
        "name": "a Scourge gryphon perch",
        "rank": 0,
    }


def dk_book():
    quest = qrow(
        QUEST,
        "Death Comes From On High",
        sort=-372,
        min_level=55,
        races=0,
        reward=REWARD_SPELL,
        npc1=-GATE,
        npc_count1=1,
    )
    return classquest.build(
        [quest],
        [],
        [],
        [],
        object_rows=[gate_spawn()],
    )


def loop_of(name=NAME):
    return deathloop.Loop(
        name=name,
        zone=STABLES_ZONE,
        map_id=ENCLAVE,
        deaths=6,
        killer="Stable Master Kitrik",
        level=60,
        first_age=5400,
        last_age=600,
    )


def held(result):
    notes = " ".join(result.notes) + " " + result.lines.get(NAME, "")
    return [n for n in result.notes if HOLD_IN in n], notes


class TheHold(unittest.TestCase):
    """The integration path: plan through the roster's own rung order."""

    def test_the_class_walk_into_the_avoided_ground_is_held(self):
        result = class_plan(
            [knight()], avoided={NAME: {STABLES_ZONE}}, classes=dk_book()
        )
        self.assertEqual(class_steps(result), [])
        found, notes = held(result)
        self.assertTrue(found, notes)
        self.assertIn(HOLD_IN, result.lines.get(NAME, "") + " ".join(result.notes))

    def test_without_an_avoid_the_walk_is_planned_as_before(self):
        result = class_plan([knight()], classes=dk_book())
        self.assertEqual(len(class_steps(result)), 1)
        found, _notes = held(result)
        self.assertEqual(found, [])

    def test_the_hold_lets_go_once_the_deaths_have_aged_out(self):
        young = class_plan(
            [knight()],
            avoided={NAME: {STABLES_ZONE}},
            classes=dk_book(),
        )
        self.assertEqual(class_steps(young), [])
        # An avoid set the clock has emptied plans the walk again.
        aged = class_plan([knight()], avoided={NAME: set()}, classes=dk_book())
        self.assertEqual(len(class_steps(aged)), 1)

    def test_an_objective_outside_the_avoided_zone_is_walked(self):
        # The warrior fixture's objective resolves into a real zone on a
        # continent; a different zone in the avoid set holds nothing there.
        m = who(quest_log={1498: 3}, quests_done=frozenset({1505}))
        result = class_plan([m], avoided={"Bigzug": {12}})
        self.assertEqual(len(class_steps(result)), 1)


class TheGround(unittest.TestCase):
    """The hold's own reading: which spot stands on which ground."""

    def move(self, **over):
        spot = classquest.Spawn(
            guid=90001,
            entry=GATE,
            map_id=ENCLAVE,
            x=STABLES[0],
            y=STABLES[1],
            name="a Scourge gryphon perch",
        )
        fields = dict(
            kind=classquest.USE,
            quest=QUEST,
            klass=DK,
            spot=spot,
            why="its death knight class quest",
            use=classquest.Use(classquest.USE_OBJECT, 0, 1, (GATE,), (spot,)),
        )
        fields.update(over)
        return classquest.Move(**fields)

    def test_a_map_609_objective_is_held_through_the_members_own_zone(self):
        note = guildjobs._death_ground_hold(knight(), self.move(), None, {STABLES_ZONE})
        self.assertIn(HOLD_IN, note)
        self.assertIn("no walk to it", note)

    def test_no_avoid_holds_nothing(self):
        self.assertEqual(
            guildjobs._death_ground_hold(knight(), self.move(), None, ()), ""
        )
        self.assertEqual(
            guildjobs._death_ground_hold(knight(), self.move(), None, {12}), ""
        )

    def test_a_loop_of_another_zone_holds_nothing_here(self):
        elsewhere = deathloop.Loop(
            name=NAME,
            zone=12,
            map_id=0,
            deaths=6,
            killer="Blackrock Slayer",
            level=60,
            first_age=600,
            last_age=60,
        )
        self.assertEqual(
            guildjobs._death_ground_hold(knight(), self.move(), elsewhere, ()), ""
        )

    def test_a_crossing_back_into_the_loop_map_is_held(self):
        cross = self.move(kind=classquest.CROSS, spot=None, to_map=ENCLAVE)
        note = guildjobs._death_ground_hold(knight(), cross, loop_of(), ())
        self.assertIn(HOLD_IN, note)
        self.assertIn("no crossing back", note)

    def test_a_crossing_away_is_never_held(self):
        off = self.move(kind=classquest.CROSS, spot=None, to_map=0)
        self.assertEqual(guildjobs._death_ground_hold(knight(), off, loop_of(), ()), "")

    def test_a_crossing_without_a_loop_is_never_held(self):
        cross = self.move(kind=classquest.CROSS, spot=None, to_map=ENCLAVE)
        self.assertEqual(
            guildjobs._death_ground_hold(knight(), cross, None, {STABLES_ZONE}), ""
        )


if __name__ == "__main__":
    unittest.main()
