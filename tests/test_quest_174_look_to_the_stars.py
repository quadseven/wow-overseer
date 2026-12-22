"""Look To The Stars (quest 174, level 25, minimum level 20): the hunt for its one
Bronze Tube (item 4371) goes to a dropper that can give it.

Bronze Tube is dropped by 21 creature entries. Each of the three Bael'dun
diggers (3374, 3375, 3377) drops it at 0.02 percent, one kill in five thousand,
and they are the densest pack of the dropper spawns outside Gnomeregan: a
quester picked them and its objective never moved in two hours of play
(wow-overseer#2002). The Techbot (6231, map 0), XT:4 and XT:9 (4073, 4074) and
the Venture Co. Machine Smith (3993) drop it at 0.87 to 1.9 percent.

The fixtures copy those world rows (creature_loot_template chances, creature
spawn rows of acore_world read 2026-12-19; the diggers and Machine Smiths are
cut to the first spawns of each). The quest row and its giver, Viktori
Prism'Antras (276, Duskwood), are the world's too. Oracles are the world's
chances and the quest's one-tube count, never the code under test.
"""

import unittest

import classhunt
import classquest
import questers
import questledger
import questworld
from test_questers import ended, giver, mirra, quest, spawn

DUSKWOOD = 10
LOOK_TO_THE_STARS = 174
BRONZE_TUBE = 4371
VIKTORI = 276

DIGGERS = (3374, 3375, 3377)
GOOD_DROPPERS = (6231, 4073, 4074, 3993)
# creature_loot_template.Chance of the Bronze Tube, percent.
CHANCE = {
    3374: 0.02,
    3375: 0.02,
    3377: 0.02,
    6231: 1.5,
    4073: 1.88,
    4074: 1.62,
    3993: 0.87,
}
BARRENS = 1
EASTERN_KINGDOMS = 0


def _spawns():
    rows = [
        spawn(10996, 6231, -4925, 828, level=26, name="Techbot"),
        spawn(32295, 4073, 1407, 114, level=23, map_id=1, name="XT:4"),
        spawn(32296, 4074, 1222, 199, level=23, map_id=1, name="XT:9"),
        spawn(
            29582, 3993, 1604, 181, level=21, map_id=1, name="Venture Co. Machine Smith"
        ),
        spawn(
            29583, 3993, 1617, 149, level=21, map_id=1, name="Venture Co. Machine Smith"
        ),
        spawn(
            29584, 3993, 1615, 96, level=21, map_id=1, name="Venture Co. Machine Smith"
        ),
    ]
    diggers = (
        (13581, 3374, -4198, -2284, 21, "Bael'dun Excavator"),
        (13582, 3374, -4080, -2195, 21, "Bael'dun Excavator"),
        (13583, 3374, -4066, -2189, 21, "Bael'dun Excavator"),
        (13584, 3374, -4219, -2282, 21, "Bael'dun Excavator"),
        (13585, 3374, -4181, -2167, 21, "Bael'dun Excavator"),
        (13590, 3374, -4202, -2240, 21, "Bael'dun Excavator"),
        (13625, 3375, -4124, -2194, 22, "Bael'dun Foreman"),
        (13626, 3375, -4136, -2159, 22, "Bael'dun Foreman"),
        (13627, 3375, -4149, -2202, 22, "Bael'dun Foreman"),
        (13663, 3377, -4093, -2378, 24, "Bael'dun Rifleman"),
        (13664, 3377, -4087, -2389, 24, "Bael'dun Rifleman"),
    )
    rows += [
        spawn(guid, entry, x, y, level=level, map_id=BARRENS, name=name)
        for guid, entry, x, y, level, name in diggers
    ]
    return rows


def _loot(entries=tuple(CHANCE), chance=True):
    rows = []
    for entry in entries:
        row = {"item": BRONZE_TUBE, "entry": entry}
        if chance:
            row["chance"] = CHANCE[entry]
        rows.append(row)
    return rows


def look_world(loot=None, spawns=None):
    row = quest(
        LOOK_TO_THE_STARS,
        DUSKWOOD,
        25,
        min_level=20,
        races=1101,
        title="Look To The Stars",
    )
    row.update(item1=BRONZE_TUBE, item_count1=1)
    return questers.catalogue(
        [row],
        [
            giver(LOOK_TO_THE_STARS, "start", 9901, VIKTORI, -10581, -1321),
            giver(LOOK_TO_THE_STARS, "end", 9901, VIKTORI, -10581, -1321),
        ],
        _spawns() if spawns is None else spawns,
        _loot() if loot is None else loot,
        [{"quest": LOOK_TO_THE_STARS, "kind": "creature", "entry": VIKTORI}],
        [ended(LOOK_TO_THE_STARS, VIKTORI)],
    )


def holder(tubes=0, **kw):
    base = dict(
        level=22,
        zone_id=17,
        map_id=BARRENS,
        x=-4100.0,
        y=-2200.0,
        quest_log={LOOK_TO_THE_STARS: questers.STATUS_INCOMPLETE},
        quest_progress={LOOK_TO_THE_STARS: tubes},
        quest_item_objectives={LOOK_TO_THE_STARS: {BRONZE_TUBE: tubes}},
    )
    base.update(kw)
    return mirra(**base)


def hunted(cat, member):
    move = questers.plan(cat, member, questers.Clock(), 0.0).move
    return move.kind, move.spot.entry if move.spot else None


class TubeHuntGoesToADropperThatGivesIt(unittest.TestCase):
    def test_the_quest_tracks_one_tube_and_every_dropper_stays_listed(self):
        quest_row = look_world().quest(LOOK_TO_THE_STARS)
        self.assertEqual(quest_row.items, ((BRONZE_TUBE, 1),))
        self.assertEqual(classhunt.wanted(quest_row), 1)
        listed = {e for i, e in quest_row.drops if i == BRONZE_TUBE}
        self.assertEqual(listed, set(CHANCE))
        self.assertIn(BRONZE_TUBE, quest_row.droppable)

    def test_the_diggers_at_two_in_ten_thousand_are_no_hunt_target(self):
        fielded = {s.entry for s in look_world().quest(LOOK_TO_THE_STARS).fields}
        self.assertEqual(fielded, set(GOOD_DROPPERS))
        self.assertFalse(fielded & set(DIGGERS))

    def test_a_holder_in_the_barrens_hunts_a_machine_smith_not_a_digger(self):
        kind, entry = hunted(look_world(), holder())
        self.assertEqual(kind, classquest.HUNT)
        self.assertIn(entry, GOOD_DROPPERS)
        self.assertNotIn(entry, DIGGERS)

    def test_the_hunt_row_counts_the_one_tube(self):
        quest_row = look_world().quest(LOOK_TO_THE_STARS)
        command = classhunt.command(quest_row, 3993, held=lambda _item: 0)
        self.assertTrue(
            command.startswith(
                "hunt-spawn creature:3993 item:%d count:1 " % BRONZE_TUBE
            ),
            command,
        )

    def test_a_holder_with_the_tube_hands_in(self):
        at_viktori = holder(
            tubes=1, map_id=EASTERN_KINGDOMS, zone_id=DUSKWOOD, x=-10575.0, y=-1320.0
        )
        move = questers.plan(look_world(), at_viktori, questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest), (classquest.TURN_IN, LOOK_TO_THE_STARS)
        )

    def test_the_quest_is_open_and_taken_at_level_twenty_two(self):
        cat = look_world()
        taker = mirra(level=22, zone_id=DUSKWOOD, x=-10581.0, y=-1321.0)
        self.assertTrue(questers.open_to(cat, taker, LOOK_TO_THE_STARS))
        move = questers.plan(cat, taker, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, LOOK_TO_THE_STARS))


class TubeHuntOnTheEasternKingdoms(unittest.TestCase):
    def on_map_zero(self, level):
        return holder(
            level=level,
            map_id=EASTERN_KINGDOMS,
            zone_id=DUSKWOOD,
            x=-10500.0,
            y=-1300.0,
        )

    def test_level_twenty_four_hunts_the_one_techbot_on_the_map(self):
        self.assertEqual(
            hunted(look_world(), self.on_map_zero(24)), (classquest.HUNT, 6231)
        )

    def test_level_twenty_two_crosses_to_where_a_dropper_is_in_reach(self):
        # The Techbot is level 26, three over a level 23 member: it is no target.
        move = questers.plan(
            look_world(), self.on_map_zero(22), questers.Clock(), 0.0
        ).move
        self.assertEqual(move.kind, classquest.CROSS)


class TubeHuntWithNothingBetter(unittest.TestCase):
    def test_diggers_alone_are_still_hunted(self):
        loot = _loot(DIGGERS)
        spawns = [s for s in _spawns() if s["entry"] in DIGGERS]
        cat = look_world(loot=loot, spawns=spawns)
        kind, entry = hunted(cat, holder())
        self.assertEqual(kind, classquest.HUNT)
        self.assertIn(entry, DIGGERS)

    def test_a_better_dropper_with_no_spawn_does_not_hide_the_diggers(self):
        spawns = [s for s in _spawns() if s["entry"] in DIGGERS]
        cat = look_world(spawns=spawns)
        kind, entry = hunted(cat, holder())
        self.assertEqual(kind, classquest.HUNT)
        self.assertIn(entry, DIGGERS)

    def test_rows_with_no_chance_plan_as_before(self):
        cat = look_world(loot=_loot(chance=False))
        fielded = {s.entry for s in cat.quest(LOOK_TO_THE_STARS).fields}
        self.assertEqual(fielded, set(CHANCE))
        self.assertEqual(hunted(cat, holder()), (classquest.HUNT, 3374))

    def test_a_dropper_with_one_good_row_among_poor_ones_stays_a_target(self):
        # Every loot row must be poor: one row at or over the line keeps it.
        loot = _loot() + [{"item": BRONZE_TUBE, "entry": 3375, "chance": 0.5}]
        fielded = {
            s.entry for s in look_world(loot=loot).quest(LOOK_TO_THE_STARS).fields
        }
        self.assertIn(3375, fielded)
        self.assertNotIn(3374, fielded)

    def test_a_dropper_with_one_unknown_row_among_poor_ones_stays_a_target(self):
        loot = _loot() + [{"item": BRONZE_TUBE, "entry": 3377, "chance": 0}]
        fielded = {
            s.entry for s in look_world(loot=loot).quest(LOOK_TO_THE_STARS).fields
        }
        self.assertIn(3377, fielded)
        self.assertNotIn(3374, fielded)

    def test_a_poor_dropper_that_is_also_a_kill_objective_stays_a_target(self):
        row = quest(LOOK_TO_THE_STARS, DUSKWOOD, 25, min_level=20, kill=3374, count=3)
        row.update(item1=BRONZE_TUBE, item_count1=1)
        book = classquest.build([row], [], _spawns(), _loot(), every=True)
        fielded = {s.entry for s in book.quests[LOOK_TO_THE_STARS].fields}
        self.assertIn(3374, fielded)
        self.assertNotIn(3375, fielded)


class TubeLoadReadsTheChance(unittest.TestCase):
    def test_drop_sql_selects_the_chance_of_every_branch(self):
        branches = questworld.DROP_SQL.split(" UNION ")
        self.assertEqual(len(branches), 3)
        self.assertIn("l.Chance AS chance", branches[0])

    def test_a_stall_reason_for_the_tube_is_still_the_plain_stall(self):
        # No quest-id reason: the held quest stalls like any other hunt.
        cat = look_world()
        clock = questers.Clock()
        member = holder()
        plan = questers.plan(cat, member, clock, 0.0, last_quest=LOOK_TO_THE_STARS)
        for minute in range(1, 14):
            plan = questers.plan(
                cat, member, clock, 600.0 * minute, last_quest=LOOK_TO_THE_STARS
            )
        reasons = [b.reason for b in plan.broken if b.quest == LOOK_TO_THE_STARS]
        self.assertEqual(reasons, [questers.STALLED], reasons)
        self.assertIs(
            questledger.classify_reason(reasons[0]), questledger.BrokenKind.STALLED
        )


if __name__ == "__main__":
    unittest.main()
