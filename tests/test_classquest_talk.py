"""The druid's Great Bear Spirit (5929, 5930) is heard out, not hunted.

The quest asks for no kill and no item: SpecialFlags 2, and the credit is a smart
script on the last option of the spirit's dialogue. The book had no step for it,
so a druid took it, read "every pack of its objective was tried" and stopped
(#4431). The module's `talk` row (tests/test_quest_talk.cpp there) opens the
creature's dialogue and picks each offered line; it takes this creature, this
menu and these two quests only.
"""

import asyncio
import unittest
from unittest import mock

import classquest
import classuse
import commandwords
import guildjobs
from test_classquest_use import giver, qrow, spawn
from test_guildsocial_bridge import bridge

KALIMDOR = 1
DRUID, TAUREN = 11, 6
BEAR_QUEST, BACK, FORM = 5930, 5932, 19179
COMMAND = "talk creature:11956 menu:3884 option:0 quest:5930"
# World rows: creature spawns 42334 and 42356, both in Moonglade.
KEEPER = dict(spawn(42334, 11802, 8020.0, -2678.74, "Dendrite Starblaze", KALIMDOR))
BEAR = dict(spawn(42356, 11956, 8068.29, -2284.12, "Great Bear Spirit", KALIMDOR))


def book(**over):
    common = dict(
        sort=-263, classes=1 << (DRUID - 1), races=1 << (TAUREN - 1), min_level=10
    )
    args = dict(
        quest_rows=[
            qrow(BEAR_QUEST, "Great Bear Spirit", **common),
            qrow(
                BACK,
                "Back to Thunder Bluff",
                prev=BEAR_QUEST,
                reward=FORM,
                display=FORM,
                **common,
            ),
        ],
        giver_rows=[
            giver(q, end, KEEPER)
            for q in (BEAR_QUEST, BACK)
            for end in ("start", "end")
        ],
        spawn_rows=[BEAR],
        loot_rows=[],
    )
    args.update(over)
    return classquest.build(**args)


def druid(status=classquest.STATUS_INCOMPLETE, **over):
    base = dict(
        name="Mosshoof",
        guild="Cave",
        role=guildjobs.RAIDER,
        level=60,
        class_id=DRUID,
        race=TAUREN,
        online=True,
        map_id=KALIMDOR,
        x=7000.0,
        y=-3000.0,
        zone_id=493,
        eligible=True,
        free_slots=8,
        quest_log={BEAR_QUEST: status} if status else {},
    )
    base.update(over)
    return guildjobs.Member(**base)


class TheMove(unittest.TestCase):
    def test_the_spawn_read_asks_for_the_spirit(self):
        self.assertIn(11956, classquest.scripted_entries())

    def test_the_druid_walks_to_the_spirit_and_hears_it_out(self):
        move, blocked = classquest.next_move(book(), druid())
        self.assertEqual(blocked, [])
        self.assertEqual((move.kind, move.spot.guid), (classquest.USE, 42356))
        self.assertEqual(classquest.use_command(move.use, move.spot), COMMAND)
        self.assertIn("speaks with Great Bear Spirit", move.said)

    def test_the_walk_ends_within_reach_of_the_spirit(self):
        move, _ = classquest.next_move(book(), druid())
        spot = guildjobs._class_spot(move)
        self.assertEqual((spot.kind, spot.spawn), ("creature", 42356))
        self.assertEqual(spot.near, 4)

    def commands(self, member, the_book=None):
        step, _doing, _note = guildjobs.class_step(
            member, the_book or book(), (), 20000.0
        )
        rows = ((step.walk,) if step.walk else ()) + tuple(step.rows)
        return [r.command.split(" max:")[0] for r in rows]

    def test_the_visit_is_the_walk_the_talk_and_the_hand_in(self):
        self.assertEqual(
            self.commands(druid()),
            [
                "walk-to-spawn creature:42356 near:4",
                COMMAND,
                "walk-to-spawn creature:42334",
                "turnin quest:5930",
            ],
        )

    def test_a_druid_beside_the_spirit_speaks_with_no_walk_first(self):
        beside = druid(x=8068.0, y=-2284.0)
        self.assertEqual(self.commands(beside)[0], COMMAND)

    def test_the_take_goes_on_to_the_talk_and_the_hand_in(self):
        self.assertEqual(
            self.commands(druid(0)),
            [
                "walk-to-spawn creature:42334",
                "take quest:5930",
                "walk-to-spawn creature:42356 near:4",
                COMMAND,
                "walk-to-spawn creature:42334",
                "turnin quest:5930",
            ],
        )

    def test_both_sides_quests_are_spoken(self):
        # The menu that credits each, as the module's QuestTalkRefusal takes it.
        for quest in (5929, 5930):
            use = classquest.Use(classquest.TALK, quest=quest)
            self.assertEqual(
                classquest.use_command(use, None),
                "talk creature:11956 menu:3884 option:0 quest:%d" % quest,
            )
        rows = [
            qrow(q, "Great Bear Spirit", sort=-263, classes=1024) for q in (5929, 5930)
        ]
        spoken = classquest.build(rows, [], [BEAR], [])
        for quest in (5929, 5930):
            uses = spoken.quests[quest].uses
            self.assertEqual([(u.verb, u.quest) for u in uses], [("talk", quest)])

    def test_a_talk_needs_no_bag_room(self):
        self.assertIn(COMMAND, self.commands(druid(free_slots=0)))

    def test_an_ender_on_another_map_is_left_to_the_next_step(self):
        away = dict(KEEPER, guid=1, map_id=0)
        givers = [giver(BEAR_QUEST, "start", KEEPER), giver(BEAR_QUEST, "end", away)]
        givers += [giver(BACK, end, KEEPER) for end in ("start", "end")]
        self.assertEqual(self.commands(druid(), book(giver_rows=givers))[1:], [COMMAND])

    def test_a_heard_spirit_is_a_hand_in(self):
        move, _ = classquest.next_move(book(), druid(classquest.STATUS_COMPLETE))
        self.assertEqual((move.kind, move.spot.guid), (classquest.TURN_IN, 42334))

    def test_a_spirit_with_no_spawn_row_is_named(self):
        move, blocked = classquest.next_move(book(spawn_rows=[]), druid())
        self.assertIsNone(move)
        self.assertIn("needs a creature used (entry 11956", " ".join(map(str, blocked)))

    def test_no_other_quest_is_spoken(self):
        self.assertEqual(book().quests[BACK].uses, ())


class TheAnswer(unittest.TestCase):
    def test_the_row_is_followed_as_a_use(self):
        self.assertTrue(classuse.is_use_row(COMMAND))

    def test_a_completed_dialogue_is_progress(self):
        # The module's own result: the quest's status, and no outcome word.
        result = '{"quest_id":5930,"before":3,"status":1}'
        got = classuse.judge("Mosshoof", "applied", "", result, command=COMMAND)
        self.assertEqual(got.state, classuse.PROGRESSED)
        other = classuse.judge("Mosshoof", "applied", "", result, "use-gameobject 1")
        self.assertEqual(other.state, classuse.UNREADABLE)

    def test_a_row_the_module_cannot_know_is_given_up(self):
        for reason in (
            "expected talk creature:<entry> menu:<id> option:<index> quest:<id>",
            "no known dialogue for this quest and option",
        ):
            got = classuse.judge("Mosshoof", "error", reason, "", command=COMMAND)
            self.assertEqual(got.state, classuse.NEVER)

    def test_an_older_worldserver_blocks_this_quest_alone(self):
        old = ("error", classuse.OLD_QUEST_PARSER + "<id>", "")
        got = classuse.judge("Mosshoof", *old, command=COMMAND)
        self.assertEqual(got.state, classuse.NEVER)

    def test_the_board_says_what_it_is(self):
        said = commandwords.say(
            {"kind": "quest", "command": COMMAND},
            {"quest": {BEAR_QUEST: "Great Bear Spirit"}},
        )
        self.assertEqual(said, "Hear out the creature of Great Bear Spirit")


class TheAsk(unittest.TestCase):
    """`Bridge._run_step_row` driven with the row writes and answers stubbed."""

    OUT = {
        "status": "error",
        "detail": "quest creature out of interaction range or unavailable",
    }
    SILENT = {"status": "unchanged", "detail": "dialogue did not complete the quest"}
    HEARD = {"status": "applied", "result": '{"quest_id":5930,"before":3,"status":1}'}

    def setUp(self):
        self.step = guildjobs.class_step(druid(), book(), (), 20000.0)[0]
        self.asked, self.rest, self.answers = [], [], []
        loop = self.loop = object.__new__(bridge.Bridge)
        loop._class_hunts = classquest.Hunts()
        loop._class_use_streaks = classuse.RefusalStreaks()

        async def answer(row_id, seconds):
            return self.answers.pop(0)

        async def rest(step, rows, cap, why="is ashore"):
            self.rest += [r.command.split(" max:")[0] for r in rows]

        loop._await_corps_answer = answer
        loop._run_rest = rest

    def ask(self, answer):
        self.answers = [answer]

        def insert(holder, row):
            self.asked.append(row.command)
            return len(self.asked)

        with mock.patch.object(bridge, "_insert_corps_row", insert):
            return asyncio.run(
                self.loop._run_step_row(self.step, self.step.rows[0], 20000.0)
            )

    def given_up(self):
        hunt = self.loop._class_hunts.get("Mosshoof")
        return hunt is not None and hunt.until is not None

    def test_a_heard_spirit_goes_on_to_the_hand_in(self):
        self.assertFalse(self.ask(self.HEARD))
        self.assertEqual(
            self.rest, ["walk-to-spawn creature:42334", "turnin quest:5930"]
        )

    def test_a_failed_talk_is_asked_once_a_step_and_hands_nothing_in(self):
        for answer in (self.OUT, self.SILENT, {}):
            with self.subTest(answer=answer):
                self.asked.clear()
                self.assertFalse(self.ask(answer))
                self.assertEqual((self.asked, self.rest), ([COMMAND], []))

    def test_three_failures_stop_it_and_the_log_says_why(self):
        self.ask(self.OUT)
        self.ask(self.SILENT)
        self.assertFalse(self.given_up())
        with self.assertLogs("wow-overseer", "WARNING") as logs:
            self.ask(self.OUT)
        self.assertTrue(self.given_up())
        self.assertIn("3 in a row failed", logs.output[0])
        self.assertIn("out of interaction range", logs.output[0])

    def test_a_talk_that_worked_starts_the_count_again(self):
        for answer in (self.OUT, self.OUT, self.HEARD, self.OUT, self.OUT):
            self.ask(answer)
        self.assertFalse(self.given_up())

    def test_a_walk_up_to_the_spirit_is_asked_again_and_counts_as_no_failure(self):
        near = {"status": "error", "detail": classuse.WALKS_UP}

        async def sleep(_seconds):
            return None

        def insert(holder, row):
            self.asked.append(row.command)
            return len(self.asked)

        with (
            mock.patch.object(bridge.asyncio, "sleep", sleep),
            mock.patch.object(bridge, "_insert_corps_row", insert),
        ):
            for answers, asks in (([near, self.HEARD], 2), ([near] * 3, 3)):
                self.asked.clear()
                self.answers = list(answers)
                row = self.step.rows[0]
                asyncio.run(self.loop._run_step_row(self.step, row, 20000.0))
                self.assertEqual(self.asked, [COMMAND] * asks)
        self.assertEqual(self.loop._class_use_streaks._by, {})
        self.assertEqual(len(self.rest), 2)

    def test_a_row_the_module_cannot_know_stops_it_at_once(self):
        with self.assertLogs("wow-overseer", "WARNING"):
            self.ask({"status": "error", "detail": classuse.OLD_QUEST_PARSER})
        self.assertTrue(self.given_up())

    def test_the_next_ask_waits_ten_minutes(self):
        self.assertEqual(guildjobs.COOLDOWN_MINUTES[classquest.ACTION], 10)


if __name__ == "__main__":
    unittest.main()
