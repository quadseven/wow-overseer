"""An item only a chest holds is worked by opening the chest.

The Pocket Watch of quest 64 is looted from a wardrobe, the Honey Ripple of
quest 77 from a supply crate and the four Fragments of quest 299 from relics
and loose soil: gameobject loot, no creature drops any of them. The questers
read creature fields only, so each quest had nothing to hunt, stalled two
hours and was filed broken. The catalogue now reads the chests
(classquest.CHEST_SQL) and the questers open them with the module's
`use-gameobject` row."""

import unittest

import classic
import classquest
import questers
import questledger
from test_questers import (
    HORDE_MASK,
    ORC,
    WESTFALL,
    ended,
    giver,
    mirra,
    quest,
    spawn,
)

WATCH, WARDROBE = 841, 290
SILVERPINE = 130
HILLSBRAD, RESCUE = 267, 498
WILD_HEARTS, WORG_HEART = 429, 3164
WORG_ENTRIES = (1765, 1766, 1923, 12431)
ARUGAL_FOLLY, REMEDY, ARUGAL_CHEST = 422, 3155, 1571
SHADOWFANG_KEEP = 33
# Fixture-only entries: the ticket does not include the giver or spawn rows.
WILD_GIVER, WILD_CHEST = 9002, 9003
SEEK_REDEMPTION, FEL_CONE, FEL_CONE_OBJECT = 489, 3418, 90003
TELDRASSIL = 141


def chest_spawn(guid, entry, x, y, map_id=0):
    return {
        "guid": guid,
        "entry": entry,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": "Wardrobe",
        "rank": 0,
        "level": 0,
        "z": 5.0,
    }


def heirloom_world(chests=True):
    heirloom = quest(64, WESTFALL, 12, title="The Forgotten Heirloom")
    heirloom.update(item1=WATCH, item_count1=1)
    return questers.catalogue(
        [heirloom],
        [giver(64, "start", 1064, 237, 0, 0), giver(64, "end", 1064, 237, 0, 0)],
        [],
        [],
        [{"quest": 64, "kind": "creature", "entry": 237}],
        [{"quest": 64, "kind": "creature", "entry": 237}],
        chest_rows=[{"item": WATCH, "entry": WARDROBE}] if chests else (),
        object_rows=[chest_spawn(2290, WARDROBE, 300.0, 0.0)] if chests else (),
    )


def wild_hearts_world(spawn_droppers=True, spawn_chest=False):
    wild_hearts = quest(WILD_HEARTS, SILVERPINE, 11, min_level=10, title="Wild Hearts")
    wild_hearts.update(item1=WORG_HEART, item_count1=6)
    giver_rows = [
        giver(WILD_HEARTS, "start", 9901, WILD_GIVER, 0, 0, name="Quest giver"),
        giver(WILD_HEARTS, "end", 9901, WILD_GIVER, 0, 0, name="Quest giver"),
    ]
    source_spawns = (
        [
            spawn(9910 + i, entry, 100.0 + 30.0 * i, 0.0, level=11, name="Worg")
            for i, entry in enumerate(WORG_ENTRIES)
        ]
        if spawn_droppers
        else []
    )
    object_rows = [chest_spawn(9990, WILD_CHEST, 250.0, 0.0)] if spawn_chest else []
    return questers.catalogue(
        [wild_hearts],
        giver_rows,
        source_spawns,
        [{"item": WORG_HEART, "entry": entry} for entry in WORG_ENTRIES],
        [{"quest": WILD_HEARTS, "kind": "creature", "entry": WILD_GIVER}],
        [ended(WILD_HEARTS, WILD_GIVER)],
        chest_rows=[{"item": WORG_HEART, "entry": WILD_CHEST}],
        object_rows=object_rows,
    )


def redemption_world():
    # The ticket supplies quest 489's item 3418 and gameobject loot Entry
    # 1673. The row shapes below mirror questers.QUESTS_SQL,
    # classquest.CHEST_SQL and OBJECT_SPAWNS_SQL through bridge._quester_catalogue;
    # the object entry and spawn are synthetic fixture inputs.
    redemption = quest(
        SEEK_REDEMPTION,
        188,
        7,
        min_level=4,
        prev=488,
        title="Seek Redemption!",
    )
    redemption.update(item1=FEL_CONE, item_count1=3)
    giver_rows = [
        giver(
            SEEK_REDEMPTION,
            "start",
            90010,
            90011,
            300.0,
            0.0,
            map_id=1,
            name="Quest giver",
        ),
        giver(
            SEEK_REDEMPTION,
            "end",
            90012,
            90011,
            300.0,
            0.0,
            map_id=1,
            name="Quest giver",
        ),
    ]
    return questers.catalogue(
        [redemption],
        giver_rows,
        [],
        [],
        [{"quest": SEEK_REDEMPTION, "kind": "creature", "entry": 90011}],
        [{"quest": SEEK_REDEMPTION, "kind": "creature", "entry": 90011}],
        chest_rows=[{"item": FEL_CONE, "entry": FEL_CONE_OBJECT}],
        object_rows=[chest_spawn(90013, FEL_CONE_OBJECT, 330.0, 0.0, map_id=1)],
    )


def redemption_member(**over):
    base = dict(
        level=7,
        zone_id=TELDRASSIL,
        map_id=1,
        x=300.0,
        y=0.0,
        quests_done=frozenset({488}),
    )
    base.update(over)
    return mirra(**base)


def arugals_folly_world():
    # The ticket supplies the quest, item, and loot entry. These rows use the
    # classquest.QUESTS_SQL, CHEST_SQL, and OBJECT_SPAWNS_SQL result shapes; map
    # 33 is Shadowfang Keep in classic.py and models an unreachable chest.
    row = {
        "id": ARUGAL_FOLLY,
        "title": "Arugal's Folly",
        "sort": SILVERPINE,
        "min_level": 9,
        "item1": REMEDY,
        "item_count1": 1,
    }
    book = classquest.build(
        [row],
        [giver(ARUGAL_FOLLY, "end", 4222, 1, 0.0, 0.0, name="Quest ender")],
        [],
        [],
        chest_rows=[{"item": REMEDY, "entry": ARUGAL_CHEST}],
        object_rows=[chest_spawn(4221, ARUGAL_CHEST, 0.0, 0.0, map_id=SHADOWFANG_KEEP)],
        every=True,
    )
    return questers.Catalogue(
        book,
        {
            ARUGAL_FOLLY: questers.Facts(
                zone=SILVERPINE, level=11, prev=421, ender_npcs=True
            )
        },
    )


def holder(**kw):
    base = dict(
        level=12,
        zone_id=WESTFALL,
        x=0.0,
        y=0.0,
        quest_log={64: questers.STATUS_INCOMPLETE},
        quests_done=frozenset({20, 21}),
        quest_progress={64: 0},
        quest_item_objectives={64: {WATCH: 0}},
    )
    base.update(kw)
    return mirra(**base)


class TheCatalogueReadsTheChest(unittest.TestCase):
    def test_seek_redemption_can_be_taken_worked_and_turned_in(self):
        cat = redemption_world()
        member = redemption_member()
        self.assertIn(
            SEEK_REDEMPTION,
            questers.in_reach(cat, member, TELDRASSIL),
        )

        take = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, SEEK_REDEMPTION)
        )

        holder = redemption_member(
            quest_log={SEEK_REDEMPTION: questers.STATUS_INCOMPLETE},
            quest_item_objectives={SEEK_REDEMPTION: {FEL_CONE: 0}},
        )
        work = questers.plan(cat, holder, questers.Clock(), 0.0)
        self.assertEqual(
            (work.move.kind, work.move.quest), (classquest.USE, SEEK_REDEMPTION)
        )
        self.assertEqual(work.move.spot.entry, FEL_CONE_OBJECT)
        step = questers.step_for(holder, work.move, 0, cat.quest(SEEK_REDEMPTION))
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % FEL_CONE_OBJECT)

        completed = redemption_member(
            quest_log={SEEK_REDEMPTION: questers.STATUS_COMPLETE},
            quest_progress={SEEK_REDEMPTION: 3},
            quest_item_objectives={SEEK_REDEMPTION: {FEL_CONE: 3}},
        )
        hand_in = questers.plan(cat, completed, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, SEEK_REDEMPTION),
        )
        reason = questers._broken_reason(
            cat.quest(SEEK_REDEMPTION),
            cat.facts[SEEK_REDEMPTION],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)

    def test_a_required_item_no_creature_drops_is_a_chest_use(self):
        quest64 = heirloom_world().quest(64)
        (use,) = quest64.uses
        self.assertEqual(
            (use.verb, use.item, use.targets),
            (classquest.USE_OBJECT, WATCH, (WARDROBE,)),
        )
        self.assertEqual([s.guid for s in use.spots], [2290])
        self.assertTrue(questers._chested(quest64))

    def test_with_no_chest_rows_the_quest_has_no_use(self):
        self.assertEqual(heirloom_world(chests=False).quest(64).uses, ())

    def test_unspawned_gameobject_loot_does_not_make_an_item_huntable(self):
        # The issue's rows name creature loot and a gameobject loot source for
        # item 3164. Those template rows do not say that any source is spawned.
        # The fixture uses bridge._quester_catalogue's result shapes from
        # questers.QUESTS_SQL, classquest.LOOT_SQL, classquest.SPAWNS_SQL,
        # classquest.CHEST_SQL and classquest.OBJECT_SPAWNS_SQL, with no spawn
        # row for any item source.
        cat = wild_hearts_world(spawn_droppers=False)
        wild_hearts = cat.quest(WILD_HEARTS)
        (use,) = wild_hearts.uses

        self.assertEqual(
            (use.verb, use.item, use.spots), (classquest.USE_OBJECT, WORG_HEART, ())
        )
        self.assertFalse(questers._chested(wild_hearts))
        member = mirra(level=11, zone_id=SILVERPINE)
        self.assertNotIn(WILD_HEARTS, questers.in_reach(cat, member, SILVERPINE))
        self.assertFalse(questers.open_to(cat, member, WILD_HEARTS))

    def test_wild_hearts_ledger_explains_template_rows_without_a_spawn(self):
        cat = wild_hearts_world(spawn_droppers=False)
        holder = mirra(
            level=11,
            zone_id=SILVERPINE,
            quest_log={WILD_HEARTS: questers.STATUS_INCOMPLETE},
            quest_progress={WILD_HEARTS: 0},
            quest_item_objectives={WILD_HEARTS: {WORG_HEART: 0}},
        )
        clock = questers.Clock()
        plan = questers.plan(cat, holder, clock, 0.0, last_quest=WILD_HEARTS)

        for minute in range(1, 13):
            plan = questers.plan(
                cat, holder, clock, 600.0 * minute, last_quest=WILD_HEARTS
            )

        self.assertEqual([b.quest for b in plan.broken], [WILD_HEARTS])
        self.assertEqual(plan.broken[0].reason, questers.STALLED_UNSOURCED)

    def test_wild_hearts_can_take_hunt_and_hand_in_with_spawned_item_sources(self):
        cat = wild_hearts_world(spawn_droppers=True)
        member = mirra(level=11, zone_id=SILVERPINE)

        take = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, WILD_HEARTS)
        )

        holder = mirra(
            level=11,
            zone_id=SILVERPINE,
            quest_log={WILD_HEARTS: questers.STATUS_INCOMPLETE},
            quest_progress={WILD_HEARTS: 0},
            quest_item_objectives={WILD_HEARTS: {WORG_HEART: 0}},
        )
        hunt = questers.plan(cat, holder, questers.Clock(), 0.0)
        self.assertEqual(
            (hunt.move.kind, hunt.move.quest), (classquest.HUNT, WILD_HEARTS)
        )
        self.assertIn(hunt.move.spot.entry, WORG_ENTRIES)
        step = questers.step_for(holder, hunt.move, 0, cat.quest(WILD_HEARTS))
        self.assertIn("item:%d" % WORG_HEART, step.rows[0].command)

        completed = mirra(
            level=11,
            zone_id=SILVERPINE,
            quest_log={WILD_HEARTS: questers.STATUS_INCOMPLETE},
            quest_progress={WILD_HEARTS: 6},
            quest_item_objectives={WILD_HEARTS: {WORG_HEART: 6}},
        )
        hand_in = questers.plan(cat, completed, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest), (classquest.TURN_IN, WILD_HEARTS)
        )

    def test_wild_hearts_can_open_a_spawned_gameobject_source(self):
        cat = wild_hearts_world(spawn_droppers=False, spawn_chest=True)
        member = mirra(level=11, zone_id=SILVERPINE)
        take = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, WILD_HEARTS)
        )

        holder = mirra(
            level=11,
            zone_id=SILVERPINE,
            quest_log={WILD_HEARTS: questers.STATUS_INCOMPLETE},
            quest_progress={WILD_HEARTS: 0},
            quest_item_objectives={WILD_HEARTS: {WORG_HEART: 0}},
        )
        use = questers.plan(cat, holder, questers.Clock(), 0.0)
        self.assertEqual((use.move.kind, use.move.quest), (classquest.USE, WILD_HEARTS))
        self.assertEqual(use.move.spot.guid, 9990)
        step = questers.step_for(holder, use.move, 0, cat.quest(WILD_HEARTS))
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % WILD_CHEST)

        completed = mirra(
            level=11,
            zone_id=SILVERPINE,
            quest_log={WILD_HEARTS: questers.STATUS_INCOMPLETE},
            quest_progress={WILD_HEARTS: 6},
            quest_item_objectives={WILD_HEARTS: {WORG_HEART: 6}},
        )
        hand_in = questers.plan(cat, completed, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest), (classquest.TURN_IN, WILD_HEARTS)
        )


class TheQuesterOpensTheChest(unittest.TestCase):
    def test_a_held_chest_quest_is_a_use_move_at_the_chest(self):
        p = questers.plan(heirloom_world(), holder(), questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.USE, 64))
        self.assertEqual(p.move.spot.guid, 2290)
        self.assertIsInstance(p.move.spot, questers.ObjectSpawn)
        self.assertIn("opens", p.move.said)

    def test_the_step_walks_to_the_chest_and_writes_the_use_row(self):
        cat = heirloom_world()
        member = holder()
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        step = questers.step_for(member, p.move, 0, cat.quest(64))
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows], [("quest", "use-gameobject 290")]
        )
        self.assertTrue(
            step.walk.command.startswith("walk-to-spawn gameobject:2290 near:4")
        )

    def test_beside_the_chest_the_step_writes_the_row_with_no_walk(self):
        cat = heirloom_world()
        member = holder(x=299.0)
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        step = questers.step_for(member, p.move, 0, cat.quest(64))
        self.assertIsNone(step.walk)
        self.assertEqual(step.rows[0].command, "use-gameobject 290")

    def test_an_item_already_counted_leaves_the_chest_alone(self):
        member = holder(quest_item_objectives={64: {WATCH: 1}})
        self.assertEqual(
            questers.chest_spots(member, 64, heirloom_world().quest(64)), ()
        )

    def test_a_chest_on_another_map_is_not_walked_to(self):
        cat = heirloom_world()
        far = holder(map_id=1)
        self.assertIsNone(questers._nearest_chest(far, 64, cat.quest(64)))

    def test_a_chest_the_walk_left_is_passed_over(self):
        cat = heirloom_world()
        self.assertIsNone(
            questers._nearest_chest(holder(), 64, cat.quest(64), frozenset({2290}))
        )


class AChestQuestIsWorkedNotUnsourced(unittest.TestCase):
    def stall(self, cat):
        member = holder()
        clock = questers.Clock()
        p = questers.plan(cat, member, clock, 0.0, last_quest=64)
        self.assertEqual(p.broken, ())
        for i in range(1, 14):
            p = questers.plan(cat, member, clock, 600.0 * i, last_quest=64)
        return p

    def test_a_chest_quest_that_never_moves_stalls_without_claiming_no_source(self):
        p = self.stall(heirloom_world())
        self.assertEqual([b.quest for b in p.broken], [64])
        self.assertEqual(p.broken[0].reason, questers.STALLED)

    def test_a_quest_with_no_chest_read_still_says_unsourced(self):
        p = self.stall(heirloom_world(chests=False))
        expected = questledger.format_reason(
            questledger.BrokenKind.STALLED_UNSOURCED_ITEM, WATCH
        )
        self.assertEqual(p.broken[0].reason, expected)

    def test_a_waiting_chest_quest_does_not_run_the_clock(self):
        # A quest with a chest to open waits its turn, as one with a creature
        # to hunt does; one with nothing to open has its clock run.
        working = questers._working(heirloom_world(), holder(), last_quest=0)
        self.assertNotIn(64, working)
        bare = questers._working(heirloom_world(chests=False), holder(), last_quest=0)
        self.assertIn(64, bare)

    def test_arugals_folly_explains_its_instance_only_item_source(self):
        self.assertIn(SHADOWFANG_KEEP, classic.CLASSIC_DUNGEON_MAPS)
        member = mirra(
            level=12,
            zone_id=SILVERPINE,
            quest_log={ARUGAL_FOLLY: questers.STATUS_INCOMPLETE},
            quest_progress={ARUGAL_FOLLY: 0},
            quest_item_objectives={ARUGAL_FOLLY: {REMEDY: 0}},
        )
        cat = arugals_folly_world()
        clock = questers.Clock()
        plan = questers.plan(cat, member, clock, 0.0, last_quest=ARUGAL_FOLLY)
        for i in range(1, 14):
            plan = questers.plan(cat, member, clock, 600.0 * i, last_quest=ARUGAL_FOLLY)

        self.assertEqual(
            [(broken.quest, broken.reason) for broken in plan.broken],
            [(ARUGAL_FOLLY, questers.STALLED_INSTANCE_CHEST)],
        )

    def test_the_stall_reopens_when_a_chest_can_now_be_opened(self):
        held = {64: questers.STALLED}
        self.assertEqual(
            questers.stalled_holds_with_actionable_objectives(
                heirloom_world(), holder(), held
            ),
            frozenset({64}),
        )
        self.assertEqual(
            questers.stalled_holds_with_actionable_objectives(
                heirloom_world(chests=False), holder(), held
            ),
            frozenset(),
        )

    def test_the_hard_coded_heirloom_reason_is_gone(self):
        self.assertFalse(hasattr(questers, "FORGOTTEN_HEIRLOOM"))


def used(age, status="unchanged"):
    """A `use-gameobject 290` row of the quester's own, `age` minutes old."""
    return questers.Attempt(
        "Mirra", "use-gameobject %d" % WARDROBE, status, age_minutes=age
    )


class AChestThatOpenedNothingIsLeftForAWhile(unittest.TestCase):
    """A use the module read back as `unchanged` (the chest opened and nothing
    reached the quest log) was written again every pass: eight rows in
    forty-five minutes for one quester on the dev realm, each one a walk back
    to the same chest. Three such rows inside CHEST_UNCHANGED_MINUTES leave
    the chest for that long."""

    def test_the_row_reads_which_chest_it_used(self):
        self.assertEqual(used(5).use_entry, WARDROBE)
        self.assertEqual(
            questers.Attempt(
                "Mirra", "walk-to-spawn gameobject:2290", "applied"
            ).use_entry,
            0,
        )

    def test_two_unchanged_uses_do_not_leave_the_chest(self):
        tried = (used(5), used(12))
        p = questers.plan(
            heirloom_world(), holder(), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual(p.move.kind, classquest.USE)

    def test_three_unchanged_uses_leave_the_chest(self):
        tried = (used(5), used(12), used(20))
        cat = heirloom_world()
        self.assertEqual(
            questers.unchanged_chest_spawns(cat, "Mirra", tried), frozenset({2290})
        )
        p = questers.plan(cat, holder(), questers.Clock(), 0.0, tried=tried)
        self.assertTrue(p.move is None or p.move.kind != classquest.USE)

    def test_the_chest_is_tried_again_once_the_hold_is_over(self):
        old = questers.CHEST_UNCHANGED_MINUTES + 1
        tried = (used(old), used(old + 5), used(old + 9))
        p = questers.plan(
            heirloom_world(), holder(), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual(p.move.kind, classquest.USE)

    def test_a_use_that_took_since_clears_the_count(self):
        tried = (used(2, "applied"), used(5), used(12), used(20))
        self.assertEqual(
            questers.unchanged_chest_spawns(heirloom_world(), "Mirra", tried),
            frozenset(),
        )

    def test_another_quester_rows_do_not_count(self):
        other = [
            questers.Attempt(
                "Velo", "use-gameobject %d" % WARDROBE, "unchanged", age_minutes=a
            )
            for a in (5, 12, 20)
        ]
        self.assertEqual(
            questers.unchanged_chest_spawns(heirloom_world(), "Mirra", other),
            frozenset(),
        )

    def test_a_refused_use_is_not_an_unchanged_one(self):
        # Moving, too far, held: the chest was never opened, so it says
        # nothing about the chest.
        tried = tuple(used(a, "error") for a in (5, 12, 20))
        self.assertEqual(
            questers.unchanged_chest_spawns(heirloom_world(), "Mirra", tried),
            frozenset(),
        )

    def test_the_stall_clock_does_not_treat_a_left_chest_as_work(self):
        tried = (used(5), used(12), used(20))
        left = questers.unchanged_chest_spawns(heirloom_world(), "Mirra", tried)
        working = questers._working(
            heirloom_world(), holder(), last_quest=0, object_left=left
        )
        self.assertIn(64, working)


def rescue_world():
    """Quest 498 (The Rescue): two gameobject objectives. The ticket gives the
    objective entries; the guids, coordinates and giver rows are test-only."""
    rescue = quest(RESCUE, HILLSBRAD, 22, min_level=17, title="The Rescue")
    rescue.update(npc1=-1721, npc_count1=1, npc2=-1722, npc_count2=1)
    return questers.catalogue(
        [rescue],
        [
            giver(RESCUE, "start", 9004, 9005, 0.0, 0.0, name="Quest giver"),
            giver(RESCUE, "end", 9004, 9005, 0.0, 0.0, name="Quest giver"),
        ],
        [],
        [],
        [{"quest": RESCUE, "kind": "creature", "entry": 9005}],
        [ended(RESCUE, 9005)],
        object_rows=[
            chest_spawn(9991, 1721, 100.0, 0.0),
            chest_spawn(9992, 1722, 200.0, 0.0),
        ],
    )


def rescue_holder(done=(0, 0)):
    return mirra(
        level=22,
        race=ORC,
        zone_id=HILLSBRAD,
        x=0.0,
        y=0.0,
        quest_log={RESCUE: questers.STATUS_INCOMPLETE},
        quest_progress={RESCUE: sum(done)},
        quest_objectives={RESCUE: {1721: done[0], 1722: done[1]}},
    )


class TheRescueWorksGameobjectObjectives(unittest.TestCase):
    def move(self, done):
        plan = questers.plan(rescue_world(), rescue_holder(done), questers.Clock(), 0.0)
        self.assertEqual(plan.broken, ())
        return plan.move

    def test_each_object_still_short_is_used(self):
        first = self.move((0, 0))
        self.assertEqual((first.kind, first.quest), (classquest.USE, RESCUE))
        self.assertEqual(first.spot.entry, 1721)
        second = self.move((1, 0))
        self.assertEqual((second.kind, second.spot.entry), (classquest.USE, 1722))

    def test_one_object_of_two_is_not_a_complete_quest(self):
        self.assertEqual(self.move((1, 0)).kind, classquest.USE)

    def test_both_objects_used_is_handed_in(self):
        hand_in = self.move((1, 1))
        self.assertEqual((hand_in.kind, hand_in.quest), (classquest.TURN_IN, RESCUE))


# Quest 815 Break a Few Eggs: Cook Torka (3191) is its starter and ender, and it
# needs three Taillasher Eggs (4890). CHEST_SQL resolves the egg to the
# Taillasher Eggs gameobject template 3240, whose Data1 names loot entry 2495
# (gameobject_loot_template 2495 -> item 4890). The spawn rows are fixtures.
BREAK_A_FEW_EGGS, COOK_TORKA = 815, 3191
TAILLASHER_EGG, TAILLASHER_EGGS = 4890, 3240
DUROTAR = 14
EGGS_WANTED = 3


def break_a_few_eggs_world():
    eggs = quest(
        BREAK_A_FEW_EGGS,
        DUROTAR,
        8,
        min_level=6,
        races=HORDE_MASK,
        count=0,
        title="Break a Few Eggs",
    )
    eggs.update(item1=TAILLASHER_EGG, item_count1=EGGS_WANTED)
    givers = [
        giver(
            BREAK_A_FEW_EGGS,
            "start",
            8151,
            COOK_TORKA,
            0.0,
            0.0,
            map_id=1,
            name="Cook Torka",
        ),
        giver(
            BREAK_A_FEW_EGGS,
            "end",
            8152,
            COOK_TORKA,
            0.0,
            0.0,
            map_id=1,
            name="Cook Torka",
        ),
    ]
    named = [{"quest": BREAK_A_FEW_EGGS, "kind": "creature", "entry": COOK_TORKA}]
    egg_object = {
        "guid": 8153240,
        "entry": TAILLASHER_EGGS,
        "map_id": 1,
        "x": 120.0,
        "y": 0.0,
        "name": "Taillasher Eggs",
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }
    return questers.catalogue(
        [eggs],
        givers,
        [],
        [],
        named,
        named,
        chest_rows=[{"item": TAILLASHER_EGG, "entry": TAILLASHER_EGGS}],
        object_rows=[egg_object],
    )


def egg_holder(**over):
    base = dict(
        level=8,
        race=ORC,
        zone_id=DUROTAR,
        map_id=1,
        x=120.0,
        y=0.0,
    )
    base.update(over)
    return mirra(**base)


class BreakAFewEggs(unittest.TestCase):
    def test_cook_torka_gives_and_ends_it(self):
        eggs = break_a_few_eggs_world().quest(BREAK_A_FEW_EGGS)
        self.assertEqual({s.entry for s in eggs.starters}, {COOK_TORKA})
        self.assertEqual({s.entry for s in eggs.enders}, {COOK_TORKA})

    def test_item_4890_is_the_taillasher_eggs_chest(self):
        eggs = break_a_few_eggs_world().quest(BREAK_A_FEW_EGGS)
        self.assertEqual(eggs.items, ((TAILLASHER_EGG, EGGS_WANTED),))
        self.assertEqual(eggs.drops, ())
        (use,) = [u for u in eggs.uses if u.item == TAILLASHER_EGG]
        self.assertEqual(
            (use.verb, use.item, use.count),
            (classquest.USE_OBJECT, TAILLASHER_EGG, EGGS_WANTED),
        )
        self.assertEqual(use.targets, (TAILLASHER_EGGS,))
        self.assertEqual({s.entry for s in use.spots}, {TAILLASHER_EGGS})

    def test_it_is_taken_three_eggs_opened_and_handed_in(self):
        cat = break_a_few_eggs_world()
        take = questers.plan(cat, egg_holder(), questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest),
            (classquest.TAKE, BREAK_A_FEW_EGGS),
        )
        self.assertEqual(take.move.spot.entry, COOK_TORKA)

        for have in range(EGGS_WANTED):
            holder = egg_holder(
                quest_log={BREAK_A_FEW_EGGS: questers.STATUS_INCOMPLETE},
                quest_progress={BREAK_A_FEW_EGGS: have},
                quest_item_objectives={BREAK_A_FEW_EGGS: {TAILLASHER_EGG: have}},
            )
            use = questers.plan(cat, holder, questers.Clock(), 0.0)
            self.assertEqual(
                (use.move.kind, use.move.quest),
                (classquest.USE, BREAK_A_FEW_EGGS),
            )
            self.assertEqual(use.move.spot.entry, TAILLASHER_EGGS)
            step = questers.step_for(holder, use.move, 0, cat.quest(BREAK_A_FEW_EGGS))
            self.assertEqual(
                step.rows[0].command, "use-gameobject %d" % TAILLASHER_EGGS
            )

        done = egg_holder(
            quest_log={BREAK_A_FEW_EGGS: questers.STATUS_COMPLETE},
            quest_progress={BREAK_A_FEW_EGGS: EGGS_WANTED},
            quest_item_objectives={BREAK_A_FEW_EGGS: {TAILLASHER_EGG: EGGS_WANTED}},
        )
        hand_in = questers.plan(cat, done, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, BREAK_A_FEW_EGGS),
        )
        self.assertEqual(hand_in.move.spot.entry, COOK_TORKA)

    def test_a_stall_on_the_eggs_is_not_reported_unsourced(self):
        cat = break_a_few_eggs_world()
        reason = questers._broken_reason(
            cat.quest(BREAK_A_FEW_EGGS),
            cat.facts[BREAK_A_FEW_EGGS],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)


FUNGAL, FUNGAL_ITEM, LADEN_MUSHROOM, HELBRIM = 848, 5012, 3640, 3390
BARRENS = 17


def fungal_spores_world(chests=True):
    # The ticket's world rows: quest 848 wants item 5012 x4; the item drops at
    # 100% from gameobject loot 2496, held by the Laden Mushroom (entry 3640,
    # type 3), which has 20 spawns on map 1. The giver is Apothecary Helbrim.
    fungal = quest(FUNGAL, BARRENS, 15, min_level=10, title="Fungal Spores")
    fungal.update(item1=FUNGAL_ITEM, item_count1=4)
    giver_rows = [
        giver(
            FUNGAL,
            "start",
            13982,
            HELBRIM,
            -424.542,
            -2589.88,
            map_id=1,
            name="Apothecary Helbrim",
        ),
        giver(
            FUNGAL,
            "end",
            13982,
            HELBRIM,
            -424.542,
            -2589.88,
            map_id=1,
            name="Apothecary Helbrim",
        ),
    ]
    return questers.catalogue(
        [fungal],
        giver_rows,
        [],
        [],
        [{"quest": FUNGAL, "kind": "creature", "entry": HELBRIM}],
        [{"quest": FUNGAL, "kind": "creature", "entry": HELBRIM}],
        chest_rows=[{"item": FUNGAL_ITEM, "entry": LADEN_MUSHROOM}] if chests else (),
        object_rows=[chest_spawn(13192, LADEN_MUSHROOM, -955.727, -2066.27, map_id=1)]
        if chests
        else (),
    )


class FungalSpores(unittest.TestCase):
    def test_quest_848_is_a_chest_use_not_an_unsourced_item(self):
        cat = fungal_spores_world()
        q = cat.quest(FUNGAL)
        (use,) = q.uses
        self.assertEqual(
            (use.verb, use.item, use.targets),
            (classquest.USE_OBJECT, FUNGAL_ITEM, (LADEN_MUSHROOM,)),
        )
        self.assertTrue(questers._chested(q))
        reason = questers._broken_reason(
            q,
            cat.facts[FUNGAL],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)

    def test_a_level_eligible_quester_plans_the_chest(self):
        cat = fungal_spores_world()
        member = mirra(
            level=15, race=ORC, map_id=1, zone_id=BARRENS, x=-424.542, y=-2589.88
        )
        self.assertIn(FUNGAL, questers.in_reach(cat, member, BARRENS))
        holder = mirra(
            level=15,
            race=ORC,
            map_id=1,
            zone_id=BARRENS,
            x=-955.0,
            y=-2066.0,
            quest_log={FUNGAL: questers.STATUS_INCOMPLETE},
            quest_item_objectives={FUNGAL: {FUNGAL_ITEM: 0}},
        )
        work = questers.plan(cat, holder, questers.Clock(), 0.0)
        self.assertEqual((work.move.kind, work.move.quest), (classquest.USE, FUNGAL))
        self.assertEqual(work.move.spot.entry, LADEN_MUSHROOM)

    def test_without_the_chest_rows_it_is_unsourced(self):
        # The obsolete ledger text ("no spawned creature drops") is gone; the
        # current stall names an unsourced item instead (#3149).
        cat = fungal_spores_world(chests=False)
        q = cat.quest(FUNGAL)
        self.assertEqual(q.uses, ())
        reason = questers._broken_reason(
            q,
            cat.facts[FUNGAL],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED_UNSOURCED)
        self.assertNotIn("no spawned creature", reason or "")


if __name__ == "__main__":
    unittest.main()
