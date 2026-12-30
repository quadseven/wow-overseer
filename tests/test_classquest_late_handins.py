"""A complete class quest past the classic cap is handed in on the live path (#4400).

The hand-in of #4401 read the member's log against the class quest book, and
the book's own SQL leaves out every quest whose MinLevel is over
classquest.MAX_QUEST_LEVEL. Cenarion Aid (8254) opens at level 50, so the realm's
book never held it, its log row was never read, and no turn-in was planned. A test
that gives classquest.build() the quest row by hand cannot see that, so this one
runs the bridge's own reads, their real SQL, over a small world in SQLite, and
gives what they return to guildjobs.plan.

The quest, ender and spawn rows are acore_world's. The members are invented.
"""

import re
import sqlite3
import types
import unittest
from unittest import mock

import classquest
import guildjobs
import guildroute
from _stub_modules import PYMYSQL, fresh_import

KALIMDOR, EASTERN = 1, 0
WARRIOR, PALADIN, PRIEST, SHAMAN, MAGE = 1, 2, 5, 7, 8
COMPLETE, INCOMPLETE = 1, 3
# item_template.subclass of cloth, a trade good.
CLOTH = 5
CENARION_AID, MAGECRAFT, SACRIFICE, CALL_OF_AIR = 8254, 8250, 7637, 1531
CALL_OF_WATER = 96
OSSUARY = 7669
NORTHREND_QUEST = 13000

# id: (title, sort, min level, class mask, race mask, reward spell, required item)
QUESTS = {
    CENARION_AID: ("Cenarion Aid", -262, 50, 16, 0, 0, 0),
    MAGECRAFT: ("Magecraft", -161, 50, 128, 0, 12510, 0),
    SACRIFICE: ("Emphasis on Sacrifice", -141, 60, 2, 1029, 0, 0),
    CALL_OF_AIR: ("Call of Air", -82, 30, 64, 690, 8385, 0),
    CALL_OF_WATER: ("Call of Water", -82, 20, 64, 690, 5396, 0),
    OSSUARY: ("Again Into the Great Ossuary", -82, 58, 64, 0, 0, 0),
    NORTHREND_QUEST: ("A Later Errand", -262, 71, 16, 0, 0, 0),
}
# quest: (creature entry, spawn guid, map, x, y, name), who starts and ends it
GIVERS = {
    CENARION_AID: (8405, 36094, KALIMDOR, 3900.59, -5427.08, "Ogtinc"),
    MAGECRAFT: (8395, 35907, KALIMDOR, 3648.01, -4702.71, "Sanath Lim-yo"),
    SACRIFICE: (11406, 1777, EASTERN, -4612.27, -909.098, "High Priest Rohan"),
    CALL_OF_AIR: (5905, 21167, KALIMDOR, -5217.65, -2788.99, "Prate Cloudseer"),
    CALL_OF_WATER: (5901, 99002, KALIMDOR, -5100.0, -2700.0, "Islen Waterseer"),
    OSSUARY: (928, 5000, EASTERN, -8577.0, 881.698, "Lord Grayson Shadowbreaker"),
    NORTHREND_QUEST: (99001, 99001, KALIMDOR, 3900.0, -5400.0, "A Late Giver"),
}
BESIDE_OGTINC = (KALIMDOR, 3890.0, -5427.0)

COLUMNS = {
    "quest_template": "ID LogTitle QuestSortID MinLevel AllowableRaces RewardSpell "
    "RewardDisplaySpell SuggestedGroupNum StartItem "
    + " ".join("RequiredNpcOrGo%d RequiredNpcOrGoCount%d" % (i, i) for i in range(1, 5))
    + " "
    + " ".join("RequiredItemId%d RequiredItemCount%d" % (i, i) for i in range(1, 7))
    + " "
    + " ".join("ItemDrop%d RewardItem%d" % (i, i) for i in range(1, 5))
    + " "
    + " ".join("RewardChoiceItemID%d" % i for i in range(1, 7)),
    "quest_template_addon": "ID AllowableClasses PrevQuestID NextQuestID ExclusiveGroup",
    "creature": "guid id map position_x position_y position_z spawntimesecs",
    "creature_template": "entry name faction rank minlevel maxlevel",
    "factiontemplate_dbc": "ID FactionGroup EnemyGroup",
    "creature_queststarter": "id quest",
    "creature_questender": "id quest",
}
LOG_COLUMNS = (
    "guid quest status "
    + " ".join("mobcount%d" % i for i in range(1, 5))
    + " "
    + " ".join("itemcount%d" % i for i in range(1, 7))
)


def insert(db, table, **row):
    # Table and column names are this file's own literals; values are bound.
    db.execute(
        "INSERT INTO %s (%s) VALUES (%s)"  # noqa: S608
        % (table, ", ".join(row), ", ".join("?" * len(row))),
        tuple(row.values()),
    )


def realm(quests=None, rewards=None):
    """The world's tables the class quest book reads, as SQLite. `rewards` is
    quest id -> its reward columns."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("ATTACH ':memory:' AS acore_world")
    for table, names in COLUMNS.items():
        columns = ", ".join("%s DEFAULT 0" % n for n in names.split())
        db.execute("CREATE TABLE acore_world.%s (%s)" % (table, columns))
    columns = ", ".join("%s DEFAULT 0" % n for n in LOG_COLUMNS.split())
    db.execute("CREATE TABLE character_queststatus (%s)" % columns)
    db.execute("CREATE TABLE character_queststatus_rewarded (guid, quest)")
    for qid, row in (quests or QUESTS).items():
        title, sort, level, classes, races, spell, item = row
        insert(
            db,
            "acore_world.quest_template",
            ID=qid,
            LogTitle=title,
            QuestSortID=sort,
            MinLevel=level,
            AllowableRaces=races,
            RewardSpell=spell,
            RequiredItemId1=item,
            RequiredItemCount1=1 if item else 0,
            **(rewards or {}).get(qid, {}),
        )
        insert(db, "acore_world.quest_template_addon", ID=qid, AllowableClasses=classes)
        entry, guid, map_id, x, y, name = GIVERS[qid]
        insert(db, "acore_world.creature_template", entry=entry, name=name)
        insert(
            db,
            "acore_world.creature",
            guid=guid,
            id=entry,
            map=map_id,
            position_x=x,
            position_y=y,
        )
        insert(db, "acore_world.creature_queststarter", id=entry, quest=qid)
        insert(db, "acore_world.creature_questender", id=entry, quest=qid)
    return db


class Cursor:
    """The driver's cursor over the SQLite realm. A table the realm does not
    have is MySQL's error 1146, which the bridge reads as no rows."""

    def __init__(self, db):
        self.db, self.rows = db, []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        assert not params, "the class quest reads take no parameters"
        try:
            self.rows = [dict(r) for r in self.db.execute(sql.replace("%%", "%"))]
        except sqlite3.OperationalError as exc:
            if not re.match("no such table", str(exc)):
                raise
            raise PYMYSQL.err.ProgrammingError(1146, str(exc)) from exc

    def fetchall(self):
        return self.rows


class LateHandIns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def plan(self, seat, log, quests=None, done=(), rewards=None, **over):
        """(plan, book, member) of one level 60 seat, from the realm's rows."""
        class_id, race, (map_id, x, y) = seat
        db = realm(quests, rewards)
        self.addCleanup(db.close)
        for quest, status in log.items():
            insert(db, "character_queststatus", guid=7, quest=quest, status=status)
        for quest in done:
            insert(db, "character_queststatus_rewarded", guid=7, quest=quest)
        cur = Cursor(db)
        with (
            mock.patch.object(self.bridge, "_CLASS_BOOK", None),
            mock.patch.object(self.bridge, "_connect", lambda: cur),
        ):
            book = self.bridge._class_book()
        state = self.bridge._class_quest_state(
            *self.bridge._class_member_reads(cur, book, "7")
        )
        row = dict(
            guid=7, name="Seatone", guild_name="Aguild", level=60, class_id=class_id
        )
        row.update(race=race, online=1, health=100, map_id=map_id, pos_x=x, pos_y=y)
        members, _crafters = self.bridge._guild_members_and_crafters(
            [row],
            set(),
            {"Seatone": guildjobs.RAIDER},
            {},
            {},
            over.pop("carried", {}),
            {"Seatone"},
            state,
            over.pop("free_slots", None),
        )
        if "inventory" in over:
            facts = {"members": members}
            with (
                mock.patch.object(
                    self.bridge, "_fetch_bank_items", return_value=over.pop("inventory")
                ),
                mock.patch.object(
                    self.bridge,
                    "_fetch_banker_spots",
                    return_value=over.pop("spots", ()),
                ),
            ):
                self.bridge._class_bank_visits(facts, book)
            members = facts["members"]
        plan = guildjobs.plan(
            members, masters={}, classes=book, cap=guildroute.FAR_WALK_YARDS, **over
        )
        return plan, book, members[0]

    def commands(self, plan):
        return [r.command for s in plan.steps for r in s.rows]

    def test_a_level_50_class_quest_is_handed_in_at_its_ender(self):
        plan, _book, _m = self.plan(
            (PRIEST, 8, BESIDE_OGTINC), {CENARION_AID: COMPLETE}
        )
        self.assertEqual(self.commands(plan), ["turnin quest:8254"])
        self.assertIn("walk-to-spawn creature:36094", plan.steps[0].walk.command)

    def test_a_level_60_class_quest_is_handed_in_at_its_ender(self):
        plan, _book, _m = self.plan(
            (PALADIN, 1, (EASTERN, -4700.0, -950.0)), {SACRIFICE: COMPLETE}
        )
        self.assertEqual(self.commands(plan), ["turnin quest:7637"])

    def test_an_ender_across_the_sea_is_a_crossing(self):
        # Near Grom'gol, a Horde landing on this map, so the walk to the port
        # fits the crossing clock. Farther out the crossing is not started.
        plan, _book, _m = self.plan(
            (PRIEST, 8, (EASTERN, -11414.0, 146.0)), {CENARION_AID: COMPLETE}
        )
        # The crossing, and what it goes on to when it lands (#4400).
        self.assertEqual(
            self.commands(plan),
            [
                "cross-to-map map:1",
                "walk-to-spawn creature:36094 max:20000",
                "turnin quest:8254",
            ],
        )

    def test_a_rewarded_one_is_not_handed_in_again(self):
        plan, _book, _m = self.plan(
            (PRIEST, 8, BESIDE_OGTINC), {CENARION_AID: COMPLETE}, done=(CENARION_AID,)
        )
        self.assertEqual(self.commands(plan), [])

    def test_an_unfinished_or_untaken_one_is_left_alone(self):
        for log in ({CENARION_AID: INCOMPLETE}, {}):
            with self.subTest(log=log):
                plan, _book, member = self.plan((PRIEST, 8, BESIDE_OGTINC), log)
                self.assertEqual(self.commands(plan), [])
                self.assertEqual(member.quest_log, {})

    def test_its_reward_spell_adds_no_quest_to_chase_and_no_dungeon_hold(self):
        # Magecraft grants a spell: as a reward group, every mage without it
        # would be walked to its giver and held out of the dungeons.
        plan, book, _m = self.plan((MAGE, 8, (KALIMDOR, 3600.0, -4700.0)), {})
        self.assertEqual(self.commands(plan), [])
        self.assertEqual(plan.owed, {})
        self.assertEqual(sorted(book.groups), [(SHAMAN, (5396,)), (SHAMAN, (8385,))])

    def test_a_quest_past_the_level_cap_is_not_read(self):
        _plan, book, _m = self.plan(
            (PRIEST, 8, BESIDE_OGTINC), {NORTHREND_QUEST: COMPLETE}
        )
        self.assertNotIn(NORTHREND_QUEST, book.quest_ids())

    def test_a_quest_inside_the_classic_cap_is_handed_in_as_before(self):
        plan, _book, _m = self.plan(
            (SHAMAN, 2, (KALIMDOR, -5200.0, -2780.0)),
            {CALL_OF_AIR: COMPLETE},
            done=(CALL_OF_WATER,),
        )
        self.assertEqual(self.commands(plan), ["turnin quest:1531"])

    def test_a_complete_quest_goes_before_the_take_of_an_earlier_reward(self):
        # Call of Air is a move of its own reward's chain too, and that chain
        # comes after Call of Water's: the seat was sent to take Call of Water
        # every pass while the complete quest waited behind it.
        plan, _book, _m = self.plan(
            (SHAMAN, 2, (KALIMDOR, -5200.0, -2780.0)), {CALL_OF_AIR: COMPLETE}
        )
        self.assertEqual(self.commands(plan), ["turnin quest:1531"])

    def test_a_hand_in_on_its_own_map_goes_before_a_crossing_for_another(self):
        # By quest id alone the seat beside the second quest's ender crossed the
        # water for the first and left the second undone.
        held = {CALL_OF_AIR: COMPLETE, OSSUARY: COMPLETE}
        for place, quest in (
            ((EASTERN, -8570.0, 880.0), OSSUARY),
            ((KALIMDOR, -5200.0, -2780.0), CALL_OF_AIR),
        ):
            with self.subTest(quest=quest):
                plan, _book, _m = self.plan((SHAMAN, 2, place), held)
                self.assertEqual(self.commands(plan), ["turnin quest:%d" % quest])

    def test_a_hand_in_out_of_reach_is_named_once(self):
        _plan, book, member = self.plan(
            (SHAMAN, 2, (KALIMDOR, -5200.0, -2780.0)), {CALL_OF_AIR: COMPLETE}
        )
        away = classquest.replace(
            member, map_id=EASTERN, no_crossing={KALIMDOR: "no transport"}
        )
        move, blocked = classquest.next_move(book, away)
        self.assertIsNone(move)
        self.assertEqual(sum("Call of Air" in line for line in blocked), 1)

    def test_a_book_with_no_uses_still_hands_it_in(self):
        _plan, book, member = self.plan(
            (PRIEST, 8, BESIDE_OGTINC), {CENARION_AID: COMPLETE}
        )
        used = classquest.Use(classquest.USE_OBJECT)
        quests = {
            i: classquest.replace(q, uses=(used,)) for i, q in book.quests.items()
        }
        plain = classquest.replace(book, quests=quests).plain()
        self.assertEqual(
            [m.quest for m in classquest.handins(plain, member)], [CENARION_AID]
        )

    def test_a_full_seat_makes_room_and_keeps_what_the_hand_in_asks_for(self):
        # The core refuses a reward it cannot store, so a full seat sells first
        # for a quest that gives an item, and never the item the hand-in delivers.
        wanted, spare = 12843, 2589
        quests = dict(QUESTS)
        quests[CENARION_AID] = QUESTS[CENARION_AID][:-1] + (wanted,)
        stacks = tuple(
            guildjobs.Carried(
                guid=guid,
                entry=entry,
                item_class=guildjobs.TRADE_GOODS,
                subclass=CLOTH,
                sell_price=5,
                name=name,
            )
            for entry, name, guid in ((wanted, "Wanted", 51), (spare, "Spare", 52))
        )
        plan, book, member = self.plan(
            (PRIEST, 8, BESIDE_OGTINC),
            {CENARION_AID: COMPLETE},
            quests=quests,
            rewards={CENARION_AID: {"RewardItem1": 5178}},
            carried={7: stacks},
            free_slots={"Seatone": 0},
        )
        self.assertEqual([s.action for s in plan.steps], [guildjobs.ROOM_ACTION])
        self.assertEqual(
            [c.guid for c in guildjobs._room_rows(member, stacks, None, book)], [52]
        )
        self.assertNotIn("51", " ".join(self.commands(plan)))

    def delivery(
        self,
        slots,
        free=3,
        place=BESIDE_OGTINC,
        banker=True,
        entries=None,
        objectives=None,
        **over,
    ):
        # The fixture names the objective count and the bag and bank stacks.
        entries = entries or {}
        objectives = objectives or {"RequiredItemId2": 123, "RequiredItemCount2": 2}
        rows = [
            dict(
                holder="Seatone",
                item_guid=i,
                name="Token",
                entry=entries.get(i, 123),
                slot=slot,
                bag=0,
                count=count,
            )
            for i, (slot, count) in enumerate(slots, 1)
        ]
        spot = guildjobs.Spot(
            "creature", 222, place[0], place[1], place[2], name="Clerk", near=6
        )
        return self.plan(
            (PRIEST, 8, place),
            {CENARION_AID: COMPLETE},
            rewards={CENARION_AID: objectives},
            inventory=rows,
            spots=[spot] if banker else [],
            free_slots={"Seatone": free},
            **over,
        )[0]

    def test_bank_credit_requires_a_withdrawal_before_the_hand_in(self):
        # Player.h puts slot 38 in the backpack and 39 onward in the bank.
        plan = self.delivery([(38, 1), (39, 1), (40, 1)])
        self.assertEqual(self.commands(plan), ["withdraw guid:2"])
        self.assertEqual(plan.steps[0].rows[0].kind, "bank")
        self.assertIn("walk-to-spawn creature:222 near:6", plan.steps[0].walk.command)
        # One stack of two suffices, so skip the smaller bank stack.
        self.assertEqual(
            self.commands(self.delivery([(39, 1), (40, 2)])), ["withdraw guid:2"]
        )
        # A fresh bag read covers both tokens even with another in the bank.
        self.assertEqual(
            self.commands(self.delivery([(38, 2), (39, 1)])), ["turnin quest:8254"]
        )

    def test_one_visit_recovers_each_missing_objective_once(self):
        # Four distinct one-item objectives in slots 2..5 of the quest template.
        entries = {i: 120 + i for i in range(1, 5)}
        objectives = {}
        for slot, entry in enumerate(entries.values(), 2):
            objectives["RequiredItemId%d" % slot] = entry
            objectives["RequiredItemCount%d" % slot] = 1
        plan = self.delivery(
            [(39, 1), (40, 1), (41, 1), (42, 1)],
            free=4,
            entries=entries,
            objectives=objectives,
        )
        self.assertEqual(self.commands(plan), ["withdraw guid:%d" % i for i in entries])

    def test_the_bank_trip_waits_for_a_banker_and_room(self):
        self.assertEqual(self.commands(self.delivery([(39, 2)], banker=False)), [])
        spare = guildjobs.Carried(
            guid=50, entry=456, quality=0, sell_price=5, name="Rag"
        )
        plan = self.delivery([(39, 1), (40, 1)], free=0, carried={7: (spare,)})
        self.assertEqual([s.action for s in plan.steps], [guildjobs.ROOM_ACTION])
        self.assertIn("2 needed", plan.steps[0].said)

    def test_a_landing_waits_for_the_banked_objective(self):
        plan = self.delivery([(39, 2)], place=(EASTERN, -8168.0, -1268.0))
        self.assertEqual(self.commands(plan), ["cross-to-map map:1"])

    def full_seat(self, free=0, rewards=None):
        """The commands of a seat beside its ender with nothing it may sell."""
        plan, _book, _m = self.plan(
            (PRIEST, 8, BESIDE_OGTINC),
            {CENARION_AID: COMPLETE},
            rewards={CENARION_AID: rewards or {}},
            free_slots={"Seatone": free},
        )
        return self.commands(plan), plan.notes

    def test_a_full_seat_hands_in_a_quest_that_gives_no_item(self):
        # Recorded: a seat with no free slot landed for a quest like this one,
        # was held for bag room it did not need, and went home with it.
        commands, notes = self.full_seat()
        self.assertEqual(commands, ["turnin quest:8254"])
        self.assertFalse([n for n in notes if "has no room" in n])

    def test_a_full_seat_is_held_for_an_item_the_quest_gives(self):
        for rewards in ({"RewardItem1": 5178}, {"RewardChoiceItemID6": 5178}):
            with self.subTest(rewards=rewards):
                commands, notes = self.full_seat(rewards=rewards)
                self.assertEqual(commands, [])
                self.assertTrue([n for n in notes if "has no room" in n])
                commands, _notes = self.full_seat(free=1, rewards=rewards)
                self.assertEqual(commands, ["turnin quest:8254"])


if __name__ == "__main__":
    unittest.main()
