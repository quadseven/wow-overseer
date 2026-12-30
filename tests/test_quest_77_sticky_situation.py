"""A Sticky Situation (quest 77): a quester on the other continent crosses to
the supply crates, then opens one.

The rows are the world's for quest 77: QuestLevel 48, MinLevel 42, the previous
quest 650, ten of item 8684 (Hinterlands Honey Ripple), which only gameobject
loot 6751 holds, the Horde Supply Crate 142191 (type 3 chest) spawned on
Eastern Kingdoms, and creature 7801 as giver and ender. Gorvash holds it as a
level 60 orc in Winterspring on Kalimdor (#2553): the crossing was priced on
creature fields and gameobject objectives only, so the chest opener never ran.
"""

import dataclasses
import pathlib
import unittest

import classquest
import questers
from ephemeral import lint
from ephemeral.miniyaml import loads
from test_questers import ORC, WARRIOR, ended, giver, mirra, quest

STICKY, HINTERLANDS, WINTERSPRING = 77, 47, 618
HONEY_RIPPLE, SUPPLY_CRATE, GIVER = 8684, 142191, 7801
KALIMDOR, EASTERN_KINGDOMS = 1, 0
FILLER = 9998
FILLER_GIVER = 9997
DECREE = (
    pathlib.Path(__file__).resolve().parent.parent
    / "data"
    / "decrees"
    / "sticky-situation-quest-77-opens-supply-crates.yaml"
)
CHEST_PASS = "d9e347ce008eead0d121c4fda824846d56054713"
BOX = "A quester can finish this quest, or the ticket says why no one can"
# spawn guid, x, y (the world's gameobject rows for entry 142191)
CRATES = (
    (46245, 376.004, -3884.55),
    (46354, 475.376, -3801.4),
    (46355, 412.035, -3779.88),
)


def crate(guid, x, y, map_id=EASTERN_KINGDOMS):
    return {
        "guid": guid,
        "entry": SUPPLY_CRATE,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": "Horde Supply Crate",
        "rank": 0,
        "level": 0,
        "z": 100.0,
    }


def sticky_world(crates=CRATES, crate_map=EASTERN_KINGDOMS):
    row = quest(
        STICKY, HINTERLANDS, 48, min_level=42, prev=650, title="A Sticky Situation"
    )
    row.update(item1=HONEY_RIPPLE, item_count1=10)
    # A creature-given quest in the same zone keeps the zone on the classic list.
    filler = quest(FILLER, HINTERLANDS, 45, title="Filler")
    givers = [
        giver(STICKY, "start", 92883, GIVER, 219.417, -2603.37, name="Giver"),
        giver(STICKY, "end", 92883, GIVER, 219.417, -2603.37, name="Giver"),
        giver(FILLER, "start", 9996, FILLER_GIVER, 219.0, -2600.0, name="Filler"),
        giver(FILLER, "end", 9996, FILLER_GIVER, 219.0, -2600.0, name="Filler"),
    ]
    return questers.catalogue(
        [row, filler],
        givers,
        [],
        [],
        [
            {"quest": STICKY, "kind": "creature", "entry": GIVER},
            {"quest": FILLER, "kind": "creature", "entry": FILLER_GIVER},
        ],
        [ended(STICKY, GIVER), ended(FILLER, FILLER_GIVER)],
        chest_rows=[{"item": HONEY_RIPPLE, "entry": SUPPLY_CRATE}],
        object_rows=[crate(g, x, y, crate_map) for g, x, y in crates],
    )


def gorvash(map_id=KALIMDOR, x=7875.5, y=-3912.31, zone=WINTERSPRING, honey=0):
    return mirra(
        name="Gorvash",
        level=60,
        race=ORC,
        class_id=WARRIOR,
        zone_id=zone,
        map_id=map_id,
        x=x,
        y=y,
        quest_log={STICKY: questers.STATUS_INCOMPLETE},
        quests_done=frozenset({650, FILLER}),
        quest_progress={STICKY: honey},
        quest_item_objectives={STICKY: {HONEY_RIPPLE: honey}},
    )


class StickySituation(unittest.TestCase):
    def test_on_kalimdor_the_quester_crosses_to_the_crates(self):
        move = questers.plan(sticky_world(), gorvash(), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.CROSS, STICKY))
        self.assertEqual(move.to_map, EASTERN_KINGDOMS)

    def test_on_eastern_kingdoms_the_quester_opens_the_nearest_crate(self):
        move = questers.plan(
            sticky_world(),
            gorvash(map_id=EASTERN_KINGDOMS, x=410.0, y=-3780.0, zone=HINTERLANDS),
            questers.Clock(),
            0.0,
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.USE, STICKY))
        self.assertEqual(move.spot.guid, 46355)
        step = questers.step_for(
            gorvash(map_id=EASTERN_KINGDOMS, x=410.0, y=-3780.0, zone=HINTERLANDS),
            move,
            0,
            sticky_world().quest(STICKY),
        )
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % SUPPLY_CRATE)

    def test_ten_ripples_in_the_bag_need_no_crate(self):
        move = questers.plan(
            sticky_world(), gorvash(honey=10), questers.Clock(), 0.0
        ).move
        self.assertNotEqual(getattr(move, "kind", None), classquest.CROSS)

    def test_crates_in_an_instance_are_no_crossing(self):
        move = questers.plan(
            sticky_world(crate_map=33), gorvash(), questers.Clock(), 0.0
        ).move
        self.assertNotEqual(getattr(move, "kind", None), classquest.CROSS)


class StickySituationDecree(unittest.TestCase):
    """The first decree seeded no level, aim, position or bag room and proved
    nothing: neither arm sent a crate row."""

    @classmethod
    def setUpClass(cls):
        cls.text = DECREE.read_text(encoding="utf-8")
        cls.doc = loads(cls.text)
        cls.cast = cls.doc["cast"][0]

    def at_the_giver(self):
        """The cast where the decree puts it: at the giver, at its level, with
        a nearer quest it could take."""
        start = gorvash(
            map_id=EASTERN_KINGDOMS, x=219.417, y=-2603.37, zone=HINTERLANDS
        )
        return dataclasses.replace(
            start, level=self.cast["set"]["level"], quests_done=frozenset({650})
        )

    def test_it_lints_and_names_the_box_and_the_chest_pass(self):
        self.assertEqual(lint.lint_text(self.text), [])
        self.assertEqual(
            self.doc["proves"],
            [{"repo": "quadseven/wow-overseer", "issue": 2553, "criterion": BOX}],
        )
        self.assertEqual(self.doc["fix"]["commit"], CHEST_PASS)

    def test_the_cast_starts_at_the_giver_at_quest_level_with_room(self):
        seed = self.cast["set"]
        self.assertEqual(self.cast["who"], "Gorvash")
        self.assertEqual(seed["level"], 48)
        self.assertEqual(seed["at"], {"creature": "Gilveradin Sunchaser"})
        self.assertEqual(seed["quests"], {"77": "incomplete"})
        self.assertGreater(seed["free_backpack_slots"], 3)

    def test_the_quest_is_the_aim_from_the_first_second(self):
        self.assertIn(
            {"at": "0s", "quest_aim": {"who": "Gorvash", "quest": 77}},
            self.doc["act"],
        )

    def test_from_that_start_the_aim_goes_to_a_crate_before_a_nearer_take(self):
        member, clock = self.at_the_giver(), questers.Clock()
        free = questers.plan(sticky_world(), member, clock, 0.0).move
        self.assertEqual(free.quest, FILLER)
        aimed = questers.plan(sticky_world(), member, clock, 0.0, aim=STICKY).move
        self.assertEqual((aimed.kind, aimed.quest), (classquest.USE, STICKY))


if __name__ == "__main__":
    unittest.main()
