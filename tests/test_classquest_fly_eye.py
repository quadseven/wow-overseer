"""The death knight's Death Comes From On High (12641) is flown, not hunted.

The quest asks for four markers of New Avalon (28525, 28543, 28542, 28544), each
"analyzed" by the Eye of Acherus. They are level 70 triggers nobody can fight, so
the book's hunt for them was given up as too strong (#3666). The
module's `fly-eye quest:<id>` row does it: the knight stands at the control
mechanism on the deck, and the Eye it possesses siphons each building
(classquest.EYE_FLIGHTS).
"""

import pathlib
import unittest

from test_classquest_use import giver, qrow, spawn
from test_classquest_use_here import EBON_HOLD, knight

import classquest
import classtrain
import classuse
import commandwords
import guildjobs

QUEST, NEXT, REWARD = 12641, 12657, 99999
MARKERS = (28525, 28543, 28542, 28544)
MECHANISM = 191609
COMMAND = "fly-eye quest:12641"
LICH_KING = dict(spawn(130873, 25462, 2345.2, -5671.4, "The Lich King", EBON_HOLD))
# World rows: gameobject spawn 65961 on the deck, creature spawn 128615 below.
DECK = spawn(
    65961, MECHANISM, 2344.52, -5698.26, "Eye of Acherus Control Mechanism", EBON_HOLD
)
FORGE = spawn(128615, 28525, 1814.59, -5988.65, "New Avalon Forge", EBON_HOLD)


def errand(**over):
    names = {"npc%d" % (i + 1): entry for i, entry in enumerate(MARKERS)} | {
        "npc_count%d" % (i + 1): 1 for i in range(4)
    }
    common = dict(sort=-372, classes=32, races=0, min_level=55)
    args = dict(
        quest_rows=[
            qrow(QUEST, "Death Comes From On High", **common, **names),
            qrow(NEXT, "Next", prev=QUEST, reward=REWARD, display=REWARD, **common),
        ],
        giver_rows=[
            giver(q, end, LICH_KING) for q in (QUEST, NEXT) for end in ("start", "end")
        ],
        spawn_rows=[FORGE],
        loot_rows=[],
        object_rows=[DECK],
    )
    args.update(over)
    return classquest.build(**args)


def move_of(status, book=None):
    member = knight(quest_log={QUEST: status})
    return classquest.next_move(book or errand(), member)


class TheMove(unittest.TestCase):
    def test_the_object_read_asks_for_the_mechanism(self):
        self.assertEqual(classquest.released_objects({28525}), frozenset({MECHANISM}))

    def test_the_quest_is_one_flight(self):
        uses = errand().quests[QUEST].uses
        self.assertEqual([u.verb for u in uses], [classquest.FLY_EYE])
        self.assertEqual(uses[0].summons, MARKERS)

    def test_a_knight_with_the_quest_flies_the_eye_from_the_deck(self):
        move, blocked = move_of(classquest.STATUS_INCOMPLETE)
        self.assertEqual(blocked, [])
        self.assertEqual(move.kind, classquest.USE)
        self.assertEqual(move.spot.guid, DECK["guid"])
        self.assertEqual(classquest.use_command(move.use, move.spot), COMMAND)

    def test_the_walk_ends_within_reach_of_the_mechanism(self):
        move, _ = move_of(classquest.STATUS_INCOMPLETE)
        spot = guildjobs._class_spot(move)
        self.assertEqual((spot.kind, spot.spawn), ("gameobject", DECK["guid"]))
        self.assertEqual(spot.near, int(classquest.USE_NEAR))

    def test_a_row_that_asks_for_no_marker_is_no_flight(self):
        common = dict(sort=-372, classes=32, races=0, min_level=55)
        rows = [
            qrow(QUEST, "Another", npc1=-65931, npc_count1=1, **common),
            qrow(NEXT, "Next", prev=QUEST, reward=REWARD, display=REWARD, **common),
        ]
        uses = errand(quest_rows=rows).quests[QUEST].uses
        self.assertEqual([u.verb for u in uses], [classquest.USE_OBJECT])

    def test_a_worldserver_without_the_order_is_written_no_row(self):
        move, blocked = classquest.next_move(
            errand().without_eye(),
            knight(quest_log={QUEST: classquest.STATUS_INCOMPLETE}),
        )
        self.assertIsNone(move)
        self.assertIn(
            "needs the fly-eye order, which this worldserver does not carry yet",
            " ".join(map(str, blocked)),
        )

    def test_a_book_with_no_flight_is_the_same_book(self):
        book = classquest.Book()
        self.assertIs(book.without_eye(), book)

    def test_a_deck_with_no_spawn_row_is_named_not_hunted(self):
        move, blocked = move_of(classquest.STATUS_INCOMPLETE, errand(object_rows=[]))
        self.assertIsNone(move)
        self.assertIn("needs a gameobject used", " ".join(map(str, blocked)))


class TheAnswer(unittest.TestCase):
    def test_the_row_is_followed_as_a_use(self):
        self.assertTrue(classuse.is_use_row(COMMAND))

    def test_a_worldserver_without_the_order_blocks_this_quest_alone(self):
        # UNSUPPORTED holds every use quest of the guild for an hour
        # (bridge._class_use_row); the other verbs are carried for months.
        old = ("error", classuse.OLD_QUEST_PARSER + "<id>", "")
        self.assertEqual(
            classuse.judge("Ashrune", *old, command=COMMAND).state, classuse.NEVER
        )
        self.assertEqual(
            classuse.judge("Ashrune", *old, command="use-gameobject 1").state,
            classuse.UNSUPPORTED,
        )

    def test_a_flight_that_saw_all_is_progress(self):
        got = classuse.judge(
            "Ashrune", "applied", "", {"outcome": "progressed"}, command=COMMAND
        )
        self.assertEqual(got.state, classuse.PROGRESSED)

    def test_the_board_says_what_it_is(self):
        said = commandwords.say(
            {"kind": "quest", "command": COMMAND},
            {"quest": {QUEST: "Death Comes From On High"}},
        )
        self.assertIn("Eye of Acherus", said)
        self.assertIn("Death Comes From On High", said)


class TheRideUp(unittest.TestCase):
    """The knights stand on the ground under the deck. The gryphon click ends the
    class walk, and the module holds the knight five minutes where it lands."""

    def test_a_ride_is_read_from_the_walks_own_result(self):
        # The module writes the word to both `outcome` and `visit`.
        self.assertTrue(classtrain.rode_up('{"outcome":"aboard","visit":"aboard"}'))
        self.assertFalse(classtrain.rode_up('{"outcome":"refused"}'))
        self.assertFalse(classtrain.rode_up("no json"))
        self.assertFalse(classtrain.rode_up("[]"))
        self.assertFalse(classtrain.rode_up(None))

    def test_the_next_pass_is_asked_for_and_the_build_fact_is_read(self):
        # bridge.py is read as text, as for the other bridge-only seams.
        text = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
            encoding="utf-8"
        )
        follow = text.split("def _free_when_ended(", 1)[1].split("\n    async def ", 1)[
            0
        ]
        self.assertIn('if classtrain.rode_up(answer.get("result")):', follow)
        self.assertIn("self._note_follow_up()", follow)
        self.assertIn(
            "not _module_flies_the_eye():\n        book = book.without_eye()", text
        )


if __name__ == "__main__":
    unittest.main()
