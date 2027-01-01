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

import ast
import pathlib
import unittest
from dataclasses import replace

import classquest
import deathloop
import guildjobs
import places
from test_classquest import book as class_book
from test_classquest import class_plan, class_steps, qrow, who
from test_classquest_crossing import eastern
from test_classquest_item_start import TOME_DWARF, paladin, tome_in_bags
from test_classquest_item_start import book as tome_book
from test_classquest_unblock import GRATE, affray_book, member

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


class ATripAsksBeforeItSails(unittest.TestCase):
    """A head's trip sailed for The Affray and met the hold on the far shore: a
    crossing carries no spot, so nothing had asked for the quest's own ground."""

    BARRENS, STRANGLETHORN = 17, 33
    EAST = dict(map_id=0, x=2300.0, y=400.0, zone_id=85, level=60)

    def hold(self, zones, loop=None, **over):
        m = member(**{**self.EAST, "quest_log": {1719: 3}, **over})
        return guildjobs.class_trip_hold(m, affray_book([GRATE]), (), loop, zones)

    def test_the_ground_across_the_sea_is_asked_for(self):
        m = member(**self.EAST, quest_log={1719: 3})
        move, _blocked = classquest.next_move(affray_book([GRATE]), m)
        self.assertEqual((move.kind, move.to_map), (classquest.CROSS, 1))
        self.assertIn("no walk to it", self.hold({self.BARRENS}))
        self.assertEqual(self.hold({self.STRANGLETHORN}), "")
        self.assertEqual(self.hold(()), "")

    def test_the_giver_is_asked_for_before_the_take(self):
        self.assertIn("no walk to it", self.hold({self.BARRENS}, quest_log={}))

    def test_one_open_spot_is_enough(self):
        far = {**GRATE, "guid": 1, "x": 1600.0, "y": -4400.0}
        m = member(**self.EAST, quest_log={1719: 3})
        self.assertNotEqual(places.zone_id_at(1, far["x"], far["y"]), self.BARRENS)
        book = affray_book([GRATE])
        quest = book.quests[1719]
        spots = (*quest.fields, replace(quest.fields[0], x=far["x"], y=far["y"]))
        book.quests[1719] = replace(quest, fields=spots)
        self.assertEqual(
            guildjobs.class_trip_hold(m, book, (), None, {self.BARRENS}), ""
        )

    def test_the_step_on_the_near_shore_is_held_as_the_walk_is(self):
        here = dict(map_id=1, x=-1600.0, y=-4300.0, zone_id=17)
        self.assertIn("no walk to it", self.hold({self.BARRENS}, **here))
        self.assertEqual(self.hold({self.STRANGLETHORN}, **here), "")

    def test_the_line_names_the_quests_zone_and_not_the_loops(self):
        loop = replace(loop_of("Zug"), zone=self.STRANGLETHORN, map_id=0)
        note = self.hold({self.BARRENS, self.STRANGLETHORN}, loop)
        self.assertIn("keeps dying in The Barrens,", note)
        self.assertNotIn("Stranglethorn", note)


class AMoveWithNoSpot(unittest.TestCase):
    """#4469: a move that carries no spawn has no objective on anyone's death
    ground. The hold read a spawn from it all the same and raised, and that
    ended the pass for every member it planned."""

    # The status the core gives a quest its member failed.
    FAILED = 5

    def cases(self):
        """kind -> (the member, its book, the row its step must write)."""
        return {
            classquest.ABANDON: (
                member(quest_log={1719: self.FAILED}),
                affray_book([GRATE]),
                "abandon quest:1719",
            ),
            classquest.TAKE: (
                paladin(
                    quests_done=frozenset({2997, 1645}),
                    carried=tome_in_bags(TOME_DWARF),
                ),
                tome_book(),
                "take quest:1646",
            ),
            classquest.CROSS: (eastern(), None, "cross-to-map map:1"),
        }

    def test_every_kind_classquest_builds_with_no_spot_has_a_case(self):
        """The kinds are read from classquest's own Move calls, so a new kind
        with no spot fails here until it is planned below."""
        tree = ast.parse(pathlib.Path(classquest.__file__).read_text("utf-8"))
        kinds = {
            getattr(classquest, call.args[0].id)
            for call in ast.walk(tree)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "Move"
            and isinstance(call.args[0], ast.Name)
            and isinstance(call.args[3], ast.Constant)
            and call.args[3].value is None
        }
        self.assertEqual(kinds - {classquest.BLOCKED}, set(self.cases()))

    def test_each_kind_is_planned_while_a_zone_is_avoided(self):
        # Redridge is not where these members stand. A spotless move is not
        # death ground (#4469), so an avoided zone the member is outside
        # does not hold it. Standing in the avoided zone is the escape's
        # pass (test_guildjobs_avoided_stand), ahead of this move.
        for kind, (m, quests, command) in self.cases().items():
            with self.subTest(kind=kind):
                move, _blocked = classquest.next_move(quests or class_book(), m)
                self.assertEqual((move.kind, move.spot), (kind, None))
                self.assertNotEqual(int(m.zone_id), 44)
                result = class_plan([m], b=quests, avoided={m.name: {44}})
                self.assertEqual(
                    [r.command for s in class_steps(result) for r in s.rows],
                    [command],
                )


if __name__ == "__main__":
    unittest.main()
