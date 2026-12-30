"""Libram of Rumination (quest 4463): the gum is a quest reward, not unsourced.

The ticket's world rows: QuestLevel 55, MinLevel 50, Burning Steppes.
Required item 11754 (Black Diamond) is dropped by creature 7034, among
others. Required item 11752 (Black Blood of the Tormented) is gameobject
loot 160845. Required item 8424 (Gizzard Gum) is rewarded by quests 2603
and 2604. Required item 11732 (Libram of Rumination) is dropped by
creature 1801, among others. The ledger reason on Bromli, Fizzik and
Pindle is questers.UNSOURCED_ITEM for 8424: no quest hands it over.

The rows below keep one dropper and one spawn from each of those lists.
The giver entries, the spawn guids, the positions, and the level and zone
of quests 2603 and 2604 are fixture-only: the ticket lists none of them.
Their level is 50 so a level 55 quester stands one level past
questers.WORTH_BELOW, and their zone is not Burning Steppes, so the ordinary
take (this zone, not a grey quest) never walks to the gum.
"""

import unittest

import classquest
import questers
import questledger
from test_questers import ORC, WARRIOR, ended, giver, mirra, quest, spawn, started

LIBRAM, VIGOR, DOMINATION = 4463, 2603, 2604
BURNING_STEPPES, BLASTED_LANDS = 46, 4
GUM, DIAMOND, BLOOD, TOME = 8424, 11754, 11752, 11732
DIAMOND_DROPPER, TOME_DROPPER, BLOOD_CHEST = 7034, 1801, 160845
# Fixture-only: the ticket names no giver or spawn rows.
GIVER = 9836
EASTERN_KINGDOMS = 0


def libram_world(gum_reward=True):
    libram = quest(
        LIBRAM,
        BURNING_STEPPES,
        55,
        min_level=50,
        title="Libram of Rumination",
    )
    libram.update(
        npc_count1=0,
        item1=DIAMOND,
        item_count1=1,
        item2=BLOOD,
        item_count2=1,
        item3=GUM,
        item_count3=1,
        item4=TOME,
        item_count4=1,
    )
    vigor = quest(VIGOR, BLASTED_LANDS, 50, min_level=45, title="Quest 2603")
    domination = quest(DOMINATION, BLASTED_LANDS, 50, min_level=45, title="Quest 2604")
    vigor["npc_count1"] = 0
    domination["npc_count1"] = 0
    if gum_reward:
        vigor["ritem1"] = GUM
        domination["ritem1"] = GUM
    quests = (LIBRAM, VIGOR, DOMINATION)
    return questers.catalogue(
        [libram, vigor, domination],
        [
            giver(q, role, 9400 + q, GIVER, 0.0 if q == LIBRAM else 800.0, 0.0)
            for q in quests
            for role in ("start", "end")
        ],
        [
            spawn(9701, DIAMOND_DROPPER, 40.0, 0.0, level=55, name="Dropper"),
            spawn(9702, TOME_DROPPER, 80.0, 0.0, level=55, name="Dropper"),
        ],
        [
            {"item": DIAMOND, "entry": DIAMOND_DROPPER},
            {"item": TOME, "entry": TOME_DROPPER},
        ],
        [started(q, GIVER) for q in quests],
        [ended(q, GIVER) for q in quests],
        chest_rows=[{"item": BLOOD, "entry": BLOOD_CHEST}],
        object_rows=[
            {
                "guid": 9703,
                "entry": BLOOD_CHEST,
                "map_id": EASTERN_KINGDOMS,
                "x": 20.0,
                "y": 0.0,
                "name": "Chest",
                "rank": 0,
                "level": 0,
                "z": 0.0,
            }
        ],
    )


def quester(done=(), **kw):
    base = dict(
        name="Bromli",
        level=55,
        race=ORC,
        class_id=WARRIOR,
        zone_id=BURNING_STEPPES,
        quests_done=frozenset(done),
    )
    base.update(kw)
    return mirra(**base)


def libram_broken(plan):
    return [b.reason for b in plan.broken if b.quest == LIBRAM]


def unsourced_gum():
    return questledger.format_reason(questledger.BrokenKind.UNSOURCED_ITEM, GUM)


class TheWorldRowsNameTheReward(unittest.TestCase):
    def test_the_gum_is_rewarded_by_2603_and_2604(self):
        q = libram_world().quest(LIBRAM)
        self.assertEqual(q.rewarded_by, ((GUM, VIGOR), (GUM, DOMINATION)))


class AStaleUnsourcedHold(unittest.TestCase):
    def test_the_hold_lifts_when_a_quest_hands_the_gum_over(self):
        cat = libram_world()
        reasons = {("Bromli", LIBRAM): unsourced_gum()}
        self.assertEqual(questers.lifted_unsourced(cat, "Bromli", reasons), {LIBRAM})
        self.assertEqual(questers.lifted_unsourced(cat, "Fizzik", reasons), frozenset())

    def test_without_the_reward_the_unsourced_reason_stands(self):
        cat = libram_world(gum_reward=False)
        plan = questers.plan(cat, quester(), questers.Clock(), 0.0)
        self.assertEqual(libram_broken(plan), [unsourced_gum()])
        self.assertEqual(
            questers.lifted_unsourced(
                cat, "Bromli", {("Bromli", LIBRAM): unsourced_gum()}
            ),
            frozenset(),
        )


class AQuesterGoesForTheGumThenFinishes(unittest.TestCase):
    def test_it_takes_a_source_quest_outside_its_zone(self):
        plan = questers.plan(libram_world(), quester(), questers.Clock(), 0.0)
        self.assertEqual(plan.move.kind, classquest.TAKE)
        self.assertIn(plan.move.quest, (VIGOR, DOMINATION))
        self.assertEqual(libram_broken(plan), [])

    def test_once_a_source_is_rewarded_it_takes_the_libram(self):
        plan = questers.plan(
            libram_world(), quester(done=(VIGOR,)), questers.Clock(), 0.0
        )
        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.TAKE, LIBRAM))
        self.assertEqual(libram_broken(plan), [])

    def test_short_the_drops_it_hunts_them(self):
        holder = quester(
            done=(VIGOR,),
            quest_log={LIBRAM: questers.STATUS_INCOMPLETE},
            quest_item_objectives={LIBRAM: {GUM: 1, BLOOD: 1, TOME: 1}},
            quest_progress={LIBRAM: 3},
        )
        plan = questers.plan(libram_world(), holder, questers.Clock(), 0.0)
        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.HUNT, LIBRAM))
        self.assertEqual(plan.move.spot.entry, DIAMOND_DROPPER)
        self.assertEqual(libram_broken(plan), [])

    def test_complete_it_is_handed_in(self):
        done = quester(
            done=(DOMINATION,),
            quest_log={LIBRAM: questers.STATUS_COMPLETE},
            quest_item_objectives={LIBRAM: {DIAMOND: 1, BLOOD: 1, GUM: 1, TOME: 1}},
            quest_progress={LIBRAM: 4},
        )
        plan = questers.plan(libram_world(), done, questers.Clock(), 0.0)
        self.assertEqual(
            (plan.move.kind, plan.move.quest), (classquest.TURN_IN, LIBRAM)
        )


def covered(**kw):
    """A quest whose one item gap is another quest's reward, and one kill."""
    base = dict(
        id=1,
        title="Fixture",
        klass=0,
        min_level=1,
        races=0,
        prev=0,
        reward=0,
        display=0,
        group=0,
        items=((1, 1),),
        rewarded_by=((1, 99),),
        kills=((555, 1),),
    )
    base.update(kw)
    return classquest.Quest(**base)


class AUseExcusesOnlyTheKillItFeeds(unittest.TestCase):
    def test_a_use_does_not_clear_a_kill_it_does_not_summon(self):
        quest = covered(uses=(classquest.Use(verb=classquest.USE_ITEM),))
        self.assertFalse(questers._reward_covers(quest))

    def test_a_use_clears_the_kill_it_summons(self):
        quest = covered(
            uses=(classquest.Use(verb=classquest.USE_ITEM, summons=(555,)),)
        )
        self.assertTrue(questers._reward_covers(quest))

    def test_a_spawned_kill_stays_covered_beside_an_unrelated_use(self):
        quest = covered(
            fields=(classquest.Spawn(1, 555, 0, 0.0, 0.0),),
            uses=(classquest.Use(verb=classquest.USE_ITEM, summons=(777,)),),
        )
        self.assertTrue(questers._reward_covers(quest))


if __name__ == "__main__":
    unittest.main()
