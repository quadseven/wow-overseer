"""Class quests the book named as blockers no member could pass (2026-10-10).

Read on the dev realm on 2026-10-10 (quadseven/wow-overseer#781): `classquest.build`
over the live world named these reward chains blocked, and nobody was sent:

  paladin  The Tome of Divinity (1644, 1648) needs 10 Linen Cloth (2589), which
           10,501 creature spawns drop. 875 of them are elite or rare (Morgaine
           the Sly, 99, rank 4), and `any` elite named the quest GROUP.
  shaman   Call of Water: 1535, 1536 and 1534 hand over an Empty Waterskin
           (7766, 7768, 7767) whose spell (9586, 9583, 9584) fills it only at a
           water spell focus (224 Quilboar Watering Hole, 226 Spring Well, 223
           Ruins of Stardust Fountain). 220 and 96, and Call of Fire 1524 and
           1527, require back only the item the take hands over: a delivery,
           complete on the take. All six read SOURCE. The draenei Call of
           Water 9504 (read 2026-10-19) hands over an Empty Bota Bag (23749)
           that fills only at the Wrathscale Fountain (focus 223): SOURCE too.
  warrior  The Affray (1719) asks for Big Will (6238), whom Twiggy Flathead's
           script summons once a warrior holding the quest steps on the grate
           beside him (zone_the_barrens.cpp: x -1684 to -1674, y -4334 to
           -4324). No spawn row holds him: SOURCE. Spawn 13575, a Muck Frenzy,
           lies on the grate's center.
  warlock  The Binding (1795) for the felhunter: the Barrens Summoning Circle
           (gameobject 92388, focus 103) has no spawn row because Acolyte Magaz
           (6252) summons it at (-770.5, -3720.4) when the quest is taken from
           Strahad Farsan (smart_scripts 6251 and 625200; upstream
           2021_06_11_01.sql deleted the static spawn). Magaz's spawn 14370
           stands 4.7 yards from it, inside the circle's 10 yard focus.
"""

import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace

from test_classquest import class_plan, class_steps
from test_classquest_use import carried, giver, qrow, spawn
from test_guildsocial import mate

import classask
import classquest
import guildjobs

PALADIN, SHAMAN, WARRIOR, WARLOCK = 2, 7, 1, 9
HUMAN, ORC = 1, 2
EASTERN, KALIMDOR = 0, 1
LINEN = 2589


def member(**over):
    base = dict(
        name="Zug",
        guild="Bonkers",
        role=guildjobs.RAIDER,
        level=30,
        class_id=WARRIOR,
        race=ORC,
        online=True,
        map_id=KALIMDOR,
        x=-1600.0,
        y=-4300.0,
        zone_id=17,
        eligible=True,
    )
    base.update(over)
    return guildjobs.Member(**base)


# ------------------------------------------------------------------ paladin --

MURLOCS = [
    spawn(79619, 285, -9473.71, -431.412, "Murloc", EASTERN),
    spawn(79620, 285, -9479.72, -430.688, "Murloc", EASTERN),
]
MORGAINE = spawn(80001, 99, -9480.0, -425.0, "Morgaine the Sly", EASTERN, rank=4)
DUTHORIAN = dict(spawn(1000, 6171, -8573.0, 879.0, "Duthorian Rall", EASTERN))


def tome_book(spawns, loot):
    row = qrow(
        1644,
        "The Tome of Divinity",
        sort=-141,
        classes=2,
        races=1,
        min_level=12,
        reward=7328,
        item1=LINEN,
        item_count1=10,
    )
    return classquest.build(
        quest_rows=[row],
        giver_rows=[giver(1644, "start", DUTHORIAN), giver(1644, "end", DUTHORIAN)],
        spawn_rows=spawns,
        loot_rows=loot,
    )


def paladin(**over):
    args = dict(
        name="Hokk",
        class_id=PALADIN,
        race=HUMAN,
        level=12,
        map_id=EASTERN,
        x=-9470.0,
        y=-420.0,
        zone_id=12,
        quest_log={1644: 3},
    )
    args.update(over)
    return member(**args)


LINEN_LOOT = [{"item": LINEN, "entry": 285}, {"item": LINEN, "entry": 99}]


def stalled_hunt(book, when, stalls=1):
    """Hokk's hunt of The Tome of Divinity, stalled `stalls` times at `when`:
    one stall leaves its only pack tried, MAX_REROLLS + 1 give it up."""
    spot = book.quests[1644].fields[0]
    hunts = classquest.Hunts()
    for _ in range(stalls):
        hunts.observe("Hokk", 1644, 0, spot, when, failed=True)
    return hunts


class TheLinen(unittest.TestCase):
    def test_an_elite_among_the_droppers_is_no_group(self):
        quest = tome_book(MURLOCS + [MORGAINE], LINEN_LOOT).quests[1644]
        self.assertEqual(classquest.blocker_of(quest, paladin()), ("", ""))

    def test_the_hunt_goes_to_the_droppers_it_can_kill_alone(self):
        book = tome_book(MURLOCS + [MORGAINE], LINEN_LOOT)
        move, blocked = classquest.next_move(book, paladin())
        self.assertEqual(blocked, [])
        self.assertEqual(move.kind, classquest.HUNT)
        self.assertEqual(move.spot.entry, 285)

    def test_linen_only_an_elite_drops_is_still_a_group(self):
        quest = tome_book([MORGAINE], [{"item": LINEN, "entry": 99}]).quests[1644]
        self.assertEqual(classquest.blocker_of(quest, paladin())[0], classquest.GROUP)

    def test_overleveled_paladin_solos_instead_of_waiting_for_help(self):
        # #1094: a member 10+ levels over the quest attempts it solo instead of
        # waiting for guild help. The quest is min_level 12, the paladin is 22.
        book = tome_book([MORGAINE], [{"item": LINEN, "entry": 99}])
        move, blocked = classquest.next_move(book, paladin(level=22))
        self.assertEqual(move.kind, classquest.HUNT)
        self.assertEqual(move.spot.entry, 99)

    def test_nine_over_still_asks_for_help(self):
        # The solo bypass needs 10+ levels over; 9 over keeps the GROUP block.
        book = tome_book([MORGAINE], [{"item": LINEN, "entry": 99}])
        move, blocked = classquest.next_move(book, paladin(level=21))
        self.assertIsNone(move)
        self.assertTrue(any("group" in b.lower() for b in blocked))

    def test_plan_sends_the_overleveled_member_to_hunt_solo(self):
        # #1097 Grug review, criterion 1, exercised through plan() rather than
        # only next_move: the paladin stands far enough from Morgaine the Sly
        # to need a walk, and gets a hunt step to its pack, solo.
        book = tome_book([MORGAINE], [{"item": LINEN, "entry": 99}])
        result = class_plan([paladin(level=22, x=-9000.0, y=-420.0)], b=book)
        steps = class_steps(result)
        self.assertEqual(len(steps), 1)
        self.assertTrue(
            steps[0].rows[0].command.startswith("walk-to-spawn creature:80001")
        )

    def test_plan_posts_no_help_for_the_overleveled_member(self):
        # #1097 Grug review, criterion 3: the solo attempt comes before any
        # ask, so nothing reaches the guild-chat ask pass.
        book = tome_book([MORGAINE], [{"item": LINEN, "entry": 99}])
        result = class_plan([paladin(level=22)], b=book)
        self.assertEqual(result.helps, ())
        out = classask.plan_pass(list(result.helps), [], {}, [], [], 0.0)
        self.assertEqual(out.posts, ())

    def test_a_stalled_solo_hunt_asks_for_help(self):
        # #1097 Grug review, criterion 2: the solo attempt has a timeout. With
        # the only pack tried and no progress, the STALLED blocker (in
        # HELPABLE) becomes a help ask posted to guild chat.
        book = tome_book([MORGAINE], [{"item": LINEN, "entry": 99}])
        m = paladin(level=22)
        spot = book.quests[1644].fields[0]
        hunts = classquest.Hunts()
        self.assertEqual(
            hunts.observe("Hokk", 1644, 0, spot, 0.0, failed=True),
            classquest.REROLL,
        )
        helps = guildjobs.class_helps(m, book, hunts=hunts, now=0.0, recent=())
        self.assertEqual(len(helps), 1)
        self.assertEqual(
            (helps[0].move.blocker, helps[0].move.want), (classquest.STALLED, 1)
        )
        friends = [
            mate("Hokk", 22, 2, guild="Bonkers"),
            mate("Cave", 28, 2, guild="Bonkers"),
        ]
        out = classask.plan_pass(list(helps), friends, {}, [], [], 0.0)
        self.assertEqual(len(out.posts), 1)
        self.assertEqual(out.posts[0].target, "quest:1644")

    def test_an_overleveled_member_waits_at_most_half_an_hour_for_help(self):
        # #1094 criterion 3: on 2026-10-19 a level 29 paladin, 17 over
        # Redemption, asked the guild for it for an hour and more after its
        # solo hunt stalled. Half an hour after the stall the quest yields to
        # levelling: no help is asked for and the member is not held for it.
        book = tome_book([MORGAINE], [{"item": LINEN, "entry": 99}])
        m = paladin(level=22)
        hunts = stalled_hunt(book, 0.0)
        wait = classquest.OVERLEVEL_HELP_WAIT_MINUTES * 60.0
        helps, yields = guildjobs.class_asking(m, book, hunts, wait - 60.0)
        self.assertEqual((len(helps), yields), (1, []))
        self.assertIsNotNone(guildjobs.class_owed(m, book, (), hunts, wait - 60.0))
        helps, yields = guildjobs.class_asking(m, book, hunts, wait)
        self.assertEqual(helps, [])
        self.assertEqual(len(yields), 1)
        self.assertIn("Hokk stops asking for The Tome of Divinity", yields[0][1])
        self.assertIn("then tries alone again", yields[0][1])
        self.assertIsNone(guildjobs.class_owed(m, book, (), hunts, wait))

    def test_the_plan_posts_no_help_after_the_overleveled_wait(self):
        book = tome_book([MORGAINE], [{"item": LINEN, "entry": 99}])
        hunts = stalled_hunt(book, 0.0)
        now = classquest.OVERLEVEL_HELP_WAIT_MINUTES * 60.0
        result = class_plan([paladin(level=22)], b=book, hunts=hunts, now=now)
        self.assertEqual(result.helps, ())
        self.assertEqual(len(result.ask_yields), 1)

    def test_a_given_up_hunt_levels_until_its_hold_off_then_solos_again(self):
        # The hunt gave up after its last pack (GIVE_UP_MINUTES hold-off): the
        # member levels for the rest of the hold-off, then hunts alone again.
        book = tome_book([MORGAINE], [{"item": LINEN, "entry": 99}])
        m = paladin(level=22)
        hunts = stalled_hunt(book, 0.0, stalls=classquest.MAX_REROLLS + 1)
        wait = classquest.OVERLEVEL_HELP_WAIT_MINUTES
        _helps, yields = guildjobs.class_asking(m, book, hunts, wait * 60.0)
        left = classquest.GIVE_UP_MINUTES - wait
        self.assertIn("it levels for %d minute(s)" % left, yields[0][1])
        hold_off = classquest.GIVE_UP_MINUTES * 60.0
        self.assertEqual(guildjobs.class_asking(m, book, hunts, hold_off), ([], []))
        move, _blocked = classquest.next_move(book, m, *hunts.state("Hokk", hold_off))
        self.assertEqual(move.kind, classquest.HUNT)

    def test_nine_over_keeps_asking_past_half_an_hour(self):
        # The bound is for a member OVERLEVEL_SOLO_GAP over the quest: one 9
        # over is still a group's quest and keeps its ask.
        book = tome_book([MORGAINE], [{"item": LINEN, "entry": 99}])
        m = paladin(level=21)
        hunts = stalled_hunt(book, 0.0)
        later = 2 * classquest.OVERLEVEL_HELP_WAIT_MINUTES * 60.0
        helps, yields = guildjobs.class_asking(m, book, hunts, later)
        self.assertEqual((len(helps), yields), (1, []))

    def test_an_elite_kill_is_still_a_group(self):
        row = qrow(9, "Kill the boss", npc1=99, npc_count1=1)
        book = classquest.build(
            quest_rows=[row], giver_rows=[], spawn_rows=[MORGAINE], loot_rows=[]
        )
        self.assertEqual(
            classquest.blocker_of(book.quests[9], paladin())[0], classquest.GROUP
        )


# ------------------------------------------------------------------- shaman --

WATERING_HOLE = spawn(99864, 107046, -3573.24, -1864.45, "Quilboar Watering Hole")
SPRING_WELL = spawn(99863, 107045, -43.44, -923.2, "Spring Well", EASTERN)
STARDUST = spawn(99862, 107047, 2079.39, -234.62, "Ruins of Stardust Fountain")
ISLEN = dict(spawn(2000, 5901, -3500.0, -1800.0, "Islen Waterseer"))


def water_book(qid, empty, filled, focus, obj):
    row = qrow(
        qid,
        "Call of Water",
        sort=-82,
        classes=64,
        races=690,
        min_level=20,
        reward=5396,
        display=5394,
        item1=filled,
        item_count1=1,
        provided0=empty,
    )
    return classquest.build(
        quest_rows=[row],
        giver_rows=[giver(qid, "start", ISLEN), giver(qid, "end", ISLEN)],
        spawn_rows=[],
        loot_rows=[],
        object_rows=[obj],
        focus_rows=[{"focus": focus, "entry": obj["entry"]}],
    )


def shaman(**over):
    base = dict(
        name="Gorrk",
        class_id=SHAMAN,
        race=ORC,
        level=20,
        map_id=KALIMDOR,
        x=-3560.0,
        y=-1850.0,
        zone_id=17,
    )
    base.update(over)
    return member(**base)


class TheWaterskins(unittest.TestCase):
    def test_each_skin_names_its_water(self):
        # Spell.dbc's RequiresSpellFocus of 9586, 9583 and 9584.
        self.assertEqual(
            {i: classquest.FOCUS_ITEMS.get(i) for i in (7766, 7768, 7767)},
            {7766: 224, 7768: 226, 7767: 223},
        )

    def test_the_brown_skin_is_filled_at_the_watering_hole(self):
        book = water_book(1535, 7766, 7769, 224, WATERING_HOLE)
        m = shaman(quest_log={1535: 3}, carried=carried((7766, 1)))
        move, blocked = classquest.next_move(book, m)
        self.assertEqual(blocked, [])
        self.assertEqual(
            (move.kind, move.use.verb), (classquest.USE, classquest.USE_HERE)
        )
        self.assertEqual(move.spot.guid, 99864)
        self.assertEqual(
            classquest.use_command(move.use, move.spot), "use-item-here item:7766"
        )

    def test_a_filled_skin_is_handed_in(self):
        book = water_book(1535, 7766, 7769, 224, WATERING_HOLE)
        m = shaman(quest_log={1535: 1}, carried=carried((7766, 1), (7769, 1)))
        move, _ = classquest.next_move(book, m)
        self.assertEqual(move.kind, classquest.TURN_IN)

    def test_the_red_skin_at_the_spring_well_crosses_to_it(self):
        book = water_book(1536, 7768, 7771, 226, SPRING_WELL)
        m = shaman(quest_log={1536: 3}, carried=carried((7768, 1)))
        move, _ = classquest.next_move(book, m)
        self.assertEqual((move.kind, move.to_map), (classquest.CROSS, EASTERN))


OUTLAND = 530
DRAENEI = 11
# The realm's own rows (2026-10-19): Call of Water 9504 hands over the Empty
# Bota Bag (23749) and asks for the Filled Bota Bag (23750). The bag fills only
# beside the Wrathscale Fountain (gameobject 202275, spell focus 223, spawn
# 1160 on Bloodmyst Isle); the Ruins of Stardust Fountain (107047) shares the
# focus on Kalimdor.
WRATHSCALE = spawn(1160, 202275, -2186.31, -12341.8, "Wrathscale Fountain", OUTLAND)
EMPTY_BOTA, FILLED_BOTA = 23749, 23750
WATER_GIVER = dict(spawn(3000, 17519, -2000.0, -12000.0, "Water giver", OUTLAND))
WATER_FOCUS_ROWS = [
    {"focus": 223, "entry": 202275},
    {"focus": 223, "entry": 107047},
]


def bota_book(focus_rows=WATER_FOCUS_ROWS):
    row = qrow(
        9504,
        "Call of Water",
        sort=-82,
        classes=64,
        races=1024,
        min_level=20,
        # The chain's spell, as water_book carries it: one step stands alone.
        reward=5396,
        display=5394,
        item1=FILLED_BOTA,
        item_count1=1,
        provided0=EMPTY_BOTA,
    )
    return classquest.build(
        quest_rows=[row],
        giver_rows=[giver(9504, "start", WATER_GIVER), giver(9504, "end", WATER_GIVER)],
        spawn_rows=[],
        loot_rows=[],
        object_rows=[WRATHSCALE, STARDUST],
        focus_rows=focus_rows,
    )


def draenei(**over):
    base = dict(
        name="Snipp",
        race=DRAENEI,
        level=28,
        map_id=OUTLAND,
        x=-2150.0,
        y=-12300.0,
        zone_id=3525,
    )
    base.update(over)
    return shaman(**base)


class TheBotaBag(unittest.TestCase):
    def test_the_bota_bag_names_the_wrathscale_fountain(self):
        self.assertEqual(classquest.FOCUS_ITEMS.get(EMPTY_BOTA), 223)

    def test_the_bag_is_a_use_at_the_fountain_with_no_blocker(self):
        quest = bota_book().quests[9504]
        m = draenei(quest_log={9504: 3}, carried=carried((EMPTY_BOTA, 1)))
        self.assertEqual(classquest.blocker_of(quest, m), ("", ""))
        self.assertEqual(
            [(u.verb, u.item, u.provided) for u in quest.uses],
            [(classquest.USE_HERE, EMPTY_BOTA, True)],
        )

    def test_the_bag_is_filled_at_the_wrathscale_fountain(self):
        m = draenei(quest_log={9504: 3}, carried=carried((EMPTY_BOTA, 1)))
        move, blocked = classquest.next_move(bota_book(), m)
        self.assertEqual(blocked, [])
        self.assertEqual(
            (move.kind, move.use.verb), (classquest.USE, classquest.USE_HERE)
        )
        # The fountain on the member's own map, not Ashenvale's.
        self.assertEqual(move.spot.guid, 1160)
        self.assertEqual(
            classquest.use_command(move.use, move.spot), "use-item-here item:23749"
        )

    def test_a_filled_bag_is_handed_in(self):
        m = draenei(
            quest_log={9504: 1}, carried=carried((EMPTY_BOTA, 1), (FILLED_BOTA, 1))
        )
        move, _ = classquest.next_move(bota_book(), m)
        self.assertEqual(move.kind, classquest.TURN_IN)

    def test_without_the_fountain_read_the_bag_is_still_named(self):
        # No spell focus read: nothing makes the filled bag, so it stays SOURCE.
        quest = bota_book(focus_rows=[]).quests[9504]
        m = draenei(quest_log={9504: 3}, carried=carried((EMPTY_BOTA, 1)))
        self.assertEqual(classquest.blocker_of(quest, m)[0], classquest.SOURCE)


def delivery_book(qid, title, item, sort=-82):
    row = qrow(
        qid,
        title,
        sort=sort,
        classes=64,
        races=690,
        min_level=10,
        reward=2075,
        item1=item,
        item_count1=1,
        provided0=item,
    )
    return classquest.build(
        quest_rows=[row],
        giver_rows=[giver(qid, "start", ISLEN), giver(qid, "end", ISLEN)],
        spawn_rows=[],
        loot_rows=[],
    )


class TheDeliveries(unittest.TestCase):
    def test_a_quest_that_asks_back_only_its_own_start_item_is_taken(self):
        for qid, title, item in (
            (220, "Call of Water", 7810),
            (96, "Call of Water", 7813),
            (1524, "Call of Fire", 6653),
            (1527, "Call of Fire", 6654),
        ):
            book = delivery_book(qid, title, item)
            self.assertEqual(
                classquest.blocker_of(book.quests[qid], shaman()), ("", ""), qid
            )
            move, blocked = classquest.next_move(book, shaman())
            self.assertEqual((move.kind, blocked), (classquest.TAKE, []), qid)

    def test_the_ember_step_hunts_its_dropper_with_the_torch_in_hand(self):
        # The realm's 1526: the take hands the Torch of the Dormant Flame (6653)
        # back over, and the Glowing Ember (6655) drops from the Minor
        # Manifestation of Fire (5893), whose one spawn is 170. Neither is SOURCE.
        row = qrow(
            1526,
            "Call of Fire",
            sort=-82,
            classes=64,
            races=690,
            min_level=10,
            reward=2075,
            item1=6653,
            item_count1=1,
            item2=6655,
            item_count2=1,
            provided0=6653,
        )
        book = classquest.build(
            quest_rows=[row],
            giver_rows=[giver(1526, "start", ISLEN), giver(1526, "end", ISLEN)],
            spawn_rows=[spawn(170, 5893, -246.258, -4009.98, "Minor Manifestation")],
            loot_rows=[{"item": 6655, "entry": 5893}],
        )
        m = shaman(level=12, quest_log={1526: 3}, carried=carried((6653, 1)))
        self.assertEqual(classquest.blocker_of(book.quests[1526], m), ("", ""))
        move, blocked = classquest.next_move(book, m)
        self.assertEqual(
            (move.kind, move.spot.guid, blocked), (classquest.HUNT, 170, [])
        )

    def test_an_item_nothing_supplies_is_still_named(self):
        row = qrow(
            5, "Lost", sort=-82, classes=64, races=690, item1=1234, item_count1=1
        )
        book = classquest.build(
            quest_rows=[row],
            giver_rows=[giver(5, "start", ISLEN)],
            spawn_rows=[],
            loot_rows=[],
        )
        self.assertEqual(
            classquest.blocker_of(book.quests[5], shaman())[0], classquest.SOURCE
        )


# ------------------------------------------------------------------ warrior --

GRATE = spawn(13575, 8236, -1678.81, -4328.9, "Muck Frenzy")
KLANNOC = dict(spawn(14137, 6236, -1709.14, -4330.07, "Klannoc Macleod"))


def affray_book(spawns):
    row = qrow(
        1719,
        "The Affray",
        sort=-81,
        classes=1,
        races=0,
        min_level=30,
        reward=8616,
        display=0,
        npc1=6238,
        npc_count1=1,
    )
    return classquest.build(
        quest_rows=[row],
        giver_rows=[giver(1719, "start", KLANNOC), giver(1719, "end", KLANNOC)],
        spawn_rows=spawns,
        loot_rows=[],
    )


class TheAffray(unittest.TestCase):
    def test_big_will_is_summoned_on_the_grate(self):
        self.assertEqual(classquest.SCRIPTED_KILLS[6238], (8236, 13575))
        self.assertIn(8236, classquest.scripted_entries())

    def test_the_warrior_is_sent_onto_the_grate(self):
        book = affray_book([GRATE])
        move, blocked = classquest.next_move(book, member(quest_log={1719: 3}))
        self.assertEqual(blocked, [])
        self.assertEqual(move.kind, classquest.HUNT)
        self.assertEqual((move.spot.guid, move.spot.entry), (13575, 6238))
        spot = guildjobs._class_spot(move)
        self.assertEqual(
            spot.command,
            "walk-to-spawn creature:13575 near:%d" % classquest.SCRIPTED_NEAR,
        )

    def test_without_the_grate_read_it_is_named(self):
        quest = affray_book([]).quests[1719]
        self.assertEqual(classquest.blocker_of(quest, member())[0], classquest.SOURCE)


# ------------------------------------------------------------------ warlock --

CIRCLE_MARKER = dict(
    spawn(14384, 6253, -763.69, -3723.68, "Circle marker"), z=42.367, quest_holder=0
)
STRAHAD = dict(spawn(14366, 6251, -785.912, -3723.26, "Strahad Farsan"))
TOME, FELHUNTER = 6999, 6268


def felhunter_book(spawns):
    row = qrow(
        1795,
        "The Binding",
        sort=-61,
        classes=256,
        races=0,
        min_level=30,
        reward=1373,
        display=691,
        npc1=FELHUNTER,
        npc_count1=1,
        item1=TOME,
        item_count1=1,
        provided0=TOME,
    )
    return classquest.build(
        quest_rows=[row],
        giver_rows=[giver(1795, "start", STRAHAD), giver(1795, "end", STRAHAD)],
        spawn_rows=spawns,
        loot_rows=[],
        object_rows=[],
        focus_rows=[{"focus": 103, "entry": 92388}],
    )


def warlock(**over):
    base = dict(
        name="Mok",
        class_id=WARLOCK,
        race=ORC,
        level=30,
        map_id=KALIMDOR,
        x=-786.0,
        y=-3722.0,
        zone_id=17,
        quest_log={1795: 3},
        carried=carried((TOME, 1)),
        recently_taken=frozenset({1795}),
    )
    base.update(over)
    return member(**base)


class TheFelhunter(unittest.TestCase):
    def test_the_tome_walks_to_the_neutral_marker_then_uses_in_place(self):
        m = warlock()
        move, blocked = classquest.next_move(felhunter_book([CIRCLE_MARKER]), m)
        self.assertEqual(blocked, [])
        self.assertEqual(
            (move.kind, move.use.verb), (classquest.USE, classquest.USE_HERE)
        )
        self.assertIn(6253, classquest.scripted_entries())
        spot = guildjobs._class_spot(move)
        step = guildjobs._use_step(m, move, spot, 20000)
        self.assertEqual(
            step.walk.command, "walk-to-spawn creature:14384 near:1 max:20000"
        )
        self.assertEqual(step.rows[0].command, "use-item-here item:6999")

    def test_the_walk_is_skipped_only_inside_the_scripted_stand_in_three_dimensions(
        self,
    ):
        book = felhunter_book([CIRCLE_MARKER])
        for dx, dz, needs_walk in ((0, 0, False), (3, 0, True), (0, 3, True)):
            with self.subTest(dx=dx, dz=dz):
                m = warlock(
                    x=CIRCLE_MARKER["x"] + dx, y=CIRCLE_MARKER["y"], z=42.367 + dz
                )
                move, _ = classquest.next_move(book, m)
                step = guildjobs._use_step(m, move, guildjobs._class_spot(move), 20000)
                self.assertEqual(step.walk is not None, needs_walk)

    def test_a_quest_taken_long_ago_is_dropped_because_its_circle_is_gone(self):
        book = felhunter_book([CIRCLE_MARKER])
        m = warlock(recently_taken=frozenset())
        # Also once the use was given up: the hold-off is for the old circle.
        for held in (frozenset(), frozenset({1795})):
            with self.subTest(held=held):
                move, blocked = classquest.next_move(book, m, held_off=held)
                self.assertEqual(blocked, [])
                self.assertEqual((move.kind, move.quest), (classquest.ABANDON, 1795))

    def test_after_a_new_take_the_quest_is_kept_and_old_uses_do_not_count(self):
        spot = (KALIMDOR, CIRCLE_MARKER["x"], CIRCLE_MARKER["y"])
        move, blocked = classquest.next_move(
            felhunter_book([CIRCLE_MARKER]),
            warlock(),
            {1795: (spot,)},
            frozenset({1795}),
        )
        self.assertEqual(blocked, [])
        self.assertEqual(move.kind, classquest.USE)

    def test_a_circle_gone_by_now_is_not_walked_to(self):
        book = felhunter_book([CIRCLE_MARKER])
        for age, kind in ((1, classquest.USE), (10, None)):
            with self.subTest(age=age):
                rows = guildjobs.recent_from_rows(
                    [
                        {
                            "target_name": "Mok",
                            "source": "guildjobs:classquest:Mok",
                            "command": "take quest:1795",
                            "status": "delivered",
                            "age": age,
                        }
                    ]
                )
                m = guildjobs.with_recent_takes(
                    warlock(recently_taken=frozenset()), rows
                )
                move, blocked = classquest.next_move(book, m)
                self.assertEqual(getattr(move, "kind", None), kind)
                self.assertEqual("its circle is gone" in " ".join(blocked), age == 10)

    def test_a_quest_with_a_circle_is_dropped_again_sooner(self):
        book = felhunter_book([CIRCLE_MARKER])
        gone = warlock(recently_taken=frozenset())
        move, _blocked = classquest.next_move(book, gone)
        self.assertEqual(
            classquest.drop_hold_minutes(move), classquest.FOCUS_DROP_HOLD_MINUTES
        )
        self.assertEqual(
            classquest.drop_hold_minutes(replace(move, use=None)),
            classquest.ABANDON_HOLD_MINUTES,
        )

    def test_the_take_walks_to_the_circle_and_uses_the_tome_in_one_step(self):
        book = felhunter_book([CIRCLE_MARKER])
        m = warlock(quest_log={}, carried=(), recently_taken=frozenset())
        (step,) = class_steps(class_plan([m], b=book))
        self.assertIn("creature:14366", step.walk.command)
        self.assertEqual(
            [r.command.split(" max:")[0] for r in step.rows],
            [
                "take quest:1795",
                "walk-to-spawn creature:14384 near:1",
                "use-item-here item:6999",
            ],
        )

    def test_without_ground_for_the_use_the_take_stands_alone(self):
        m = warlock(quest_log={}, carried=(), recently_taken=frozenset())
        (step,) = class_steps(class_plan([m], b=felhunter_book([])))
        self.assertEqual([r.command for r in step.rows], ["take quest:1795"])

    def test_an_item_whose_focus_always_stands_is_not_dropped_for_a_failed_use(self):
        circle = spawn(1, 92015, -8973.0, 1043.7, "Summoning Circle")
        use = classquest.Use(
            classquest.USE_HERE, 6913, 1, (92015,), (circle,), provided=True
        )
        self.assertFalse(classquest._summoned_focus(use))
        self.assertTrue(classquest._summoned_focus(replace(use, item=TOME)))

    def test_a_marker_that_starts_or_ends_any_quest_is_not_a_cast_stand(self):
        sql = classquest.SPAWNS_SQL.format(entries="6253").replace("acore_world.", "")
        fixture = """WITH
            creature(guid,id,map,position_x,position_y,position_z,spawntimesecs)
                AS (VALUES (14384,6253,1,-763.69,-3723.68,42.367,30)),
            creature_template(entry,name,rank,maxlevel) AS (VALUES (6253,'Marker',0,30)),
            creature_queststarter(id) AS (VALUES (?)),
            creature_questender(id) AS (VALUES (?))
        """
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            for starter, ender, usable in (
                (-1, -1, True),
                (6253, -1, False),
                (-1, 6253, False),
            ):
                with self.subTest(starter=starter, ender=ender):
                    marker = dict(
                        db.execute(fixture + sql, (starter, ender)).fetchone()
                    )
                    move, blocked = classquest.next_move(
                        felhunter_book([marker]), warlock()
                    )
                    self.assertEqual(move is not None, usable)
                    if not usable:
                        self.assertIn("92388", blocked[0])

    def test_without_the_marker_read_the_circle_is_still_named(self):
        move, blocked = classquest.next_move(felhunter_book([]), warlock())
        self.assertIsNone(move)
        self.assertIn("92388", blocked[0])

    def test_the_bridge_reads_the_scripted_ground(self):
        import pathlib

        source = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text()
        self.assertTrue("classquest.scripted_entries()" in source)


if __name__ == "__main__":
    unittest.main()
