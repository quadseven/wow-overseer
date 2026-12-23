"""Quest 368 "A New Plague" (#3147): a level 9 quester takes, hunts and hands in.

The world rows, read from the dev world on 2026-12-19. The quest is level 9
with minimum level 6, in Tirisfal Glades (85), Horde races only (690), and
follows quest 367. It asks for five Vile Fin Scales (item 2859). Nine creature
entries drop the scale at 40 percent: 1543 (level 8, 34 spawns), 1544 (level 9,
56), 1545 (level 10, 60), 1767 (level 13), 1768 (level 14), 1957 (level 17),
1958 (level 18), 1909 (level 19) and 1908 (level 20). Apothecary Johaan
(1518, one spawn at 2259.04, 347.048) starts and ends the quest.

A hunt refuses a creature three or more levels over the hunter
(classquest.OVERLEVEL_MAX), so a level 9 quester works entries 1543, 1544 and
1545 and the others wait for its levels. The spawns below are real rows of the
entries that bound that choice: the nearest of each entry to Johaan, and the
nearest spawn of an entry over the band. Oracles are hand-worked from the rows
above, never from the code under test.
"""

import unittest

import classhunt
import classquest
import questers
from test_questers import ORC, ended, giver, mirra, quest, spawn

PLAGUE = 368
BEFORE = 367
TIRISFAL = 85
SCALE = 2859
SCALES = 5
JOHAAN = 1518
JOHAAN_AT = (2259.04, 347.048)
# The nearest spawn of each band entry to Johaan, with the real world's guid,
# position and creature level, and its distance to Johaan in yards.
PUDDLEJUMPER = (44482, 1543, 2912.85, 203.02, 8)
MINOR_ORACLE = (44280, 1544, 2914.98, 139.63, 9)
MUCKDWELLER = (39008, 1545, 2922.19, 111.39, 10)
# Level 13: three levels over a level 9 quester, so out of its band.
SHREDDER = (17883, 1767, 1338.47, 634.64, 13)
BAND = (1543, 1544, 1545)
DROPPERS = (1543, 1544, 1545, 1767, 1768, 1908, 1909, 1957, 1958)


def plague_world(spawns=(PUDDLEJUMPER, MINOR_ORACLE, MUCKDWELLER, SHREDDER)):
    row = quest(PLAGUE, TIRISFAL, 9, min_level=6, races=690, prev=BEFORE)
    row.update(title="A New Plague", item1=SCALE, item_count1=SCALES)
    spots = [
        spawn(guid, entry, x, y, level=level, name="Vile Fin")
        for guid, entry, x, y, level in spawns
    ]
    return questers.catalogue(
        [row],
        [
            giver(PLAGUE, "start", 35231, JOHAAN, *JOHAAN_AT, name="Apothecary Johaan"),
            giver(PLAGUE, "end", 35231, JOHAAN, *JOHAAN_AT, name="Apothecary Johaan"),
        ],
        spots,
        [{"item": SCALE, "entry": e} for e in DROPPERS],
        [{"quest": PLAGUE, "kind": "creature", "entry": JOHAAN}],
        [ended(PLAGUE, JOHAAN)],
    )


def quester(scales=None, log=questers.STATUS_INCOMPLETE, **kw):
    """Grakk's shape: a level 9 Orc at Johaan with the quest in its log."""
    held = {} if scales is None else {SCALE: scales}
    base = dict(
        name="Grakk",
        level=9,
        race=ORC,
        class_id=9,
        map_id=0,
        x=JOHAAN_AT[0],
        y=JOHAAN_AT[1],
        zone_id=TIRISFAL,
        online=True,
        quest_log={PLAGUE: log},
        quest_progress={PLAGUE: scales or 0},
        quest_item_objectives={PLAGUE: held},
        quests_done=frozenset({BEFORE}),
    )
    base.update(kw)
    return mirra(**base)


def move_of(cat, member):
    return questers.plan(cat, member, questers.Clock(), 0.0).move


def rows_of(cat, member, move):
    step = questers.step_for(member, move, 0, quest=cat.quest(move.quest))
    return [r.command for r in step.rows]


class ANewPlagueIsOpenToALevelNineOrc(unittest.TestCase):
    def test_the_quest_follows_367_and_takes_a_level_six_horde_member(self):
        cat = plague_world()
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(cat, fresh, PLAGUE))
        self.assertFalse(
            questers.open_to(
                cat,
                quester(
                    quest_log={},
                    quest_progress={},
                    quest_item_objectives={},
                    quests_done=frozenset(),
                ),
                PLAGUE,
            )
        )

    def test_the_quest_is_not_open_to_an_alliance_race(self):
        cat = plague_world()
        human = quester(
            quest_log={}, quest_progress={}, quest_item_objectives={}, race=1
        )
        self.assertFalse(questers.open_to(cat, human, PLAGUE))

    def test_the_quest_wants_five_scales_from_the_droppers_that_spawn(self):
        quest_row = plague_world().quest(PLAGUE)
        self.assertEqual(dict(quest_row.items), {SCALE: SCALES})
        self.assertEqual(classhunt.wanted(quest_row), SCALES)
        # The book keeps the droppers that have a spawn: the four fixture entries.
        self.assertEqual({e for _i, e in quest_row.drops}, {1543, 1544, 1545, 1767})


class ALevelNineHolderHuntsTheNearestBandDropper(unittest.TestCase):
    def test_it_hunts_the_puddlejumper_nearest_johaan_for_all_five(self):
        cat = plague_world()
        member = quester(scales=0)
        move = move_of(cat, member)
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, PLAGUE))
        self.assertEqual((move.spot.entry, move.spot.guid), (1543, 44482))
        self.assertEqual(
            rows_of(cat, member, move),
            ["hunt-spawn creature:1543 item:2859 count:5 max:480"],
        )

    def test_four_scales_in_the_bag_still_ask_for_the_full_five(self):
        # The module compares the row's count with everything the bot holds,
        # so the row names the total, not the one still missing.
        cat = plague_world()
        member = quester(scales=4)
        move = move_of(cat, member)
        self.assertEqual(move.kind, classquest.HUNT)
        self.assertIn("count:5 ", rows_of(cat, member, move)[0])

    def test_the_level_thirteen_shredder_is_not_in_the_band(self):
        cat = plague_world()
        member = quester(scales=0)
        quest_row = cat.quest(PLAGUE)
        band = classquest.within_level(member, classquest.solo_fields(quest_row))
        self.assertEqual({s.entry for s in band}, {1543, 1544, 1545})
        self.assertNotIn(1767, {s.entry for s in band})

    def test_with_only_shredders_it_waits_for_levels_and_is_not_filed_broken(self):
        cat = plague_world(spawns=(SHREDDER,))
        member = quester(scales=0)
        clock = questers.Clock()
        plan = questers.plan(cat, member, clock, 0.0, last_quest=PLAGUE)
        for minute in range(1, 25):
            plan = questers.plan(cat, member, clock, 600.0 * minute, last_quest=PLAGUE)
        self.assertEqual([b.reason for b in plan.broken if b.quest == PLAGUE], [])


class FiveScalesAreHandedInAtJohaan(unittest.TestCase):
    def test_five_scales_turn_the_quest_in_at_johaan(self):
        cat = plague_world()
        member = quester(scales=SCALES)
        move = move_of(cat, member)
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, PLAGUE))
        self.assertEqual((move.spot.entry, move.spot.x), (JOHAAN, JOHAAN_AT[0]))
        self.assertEqual(rows_of(cat, member, move), ["turnin quest:368"])

    def test_the_core_s_complete_status_turns_it_in_too(self):
        cat = plague_world()
        member = quester(
            scales=SCALES,
            log=questers.STATUS_COMPLETE,
            x=PUDDLEJUMPER[2],
            y=PUDDLEJUMPER[3],
        )
        move = move_of(cat, member)
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, PLAGUE))


if __name__ == "__main__":
    unittest.main()
