"""Quest 4296 Tablet of the Seven: the stone hands over the transcript it asks for.

The ticket's world rows (#4539): a level 50 quest of Burning Steppes
(MinLevel 50) that asks for one Tablet Transcript (11470) and names no source
for it in the world rows: no creature drops it, no chest holds it, no quest
hands it over, and questers cannot buy items from vendors, so a quester that
took it stood still two hours and it was filed broken. The Tablet of the
Seven stone (gameobject 169294) gives the transcript when it is used, no loot
roll, and the chest read (questworld.OBJECT_LOOT_SQL) reads
gameobject_loot_template alone, so the pair is written into the book
(classquest.GIVING_OBJECTS): an item no chest row holds, handed over by a
gameobject whose use gives it.

So the quest has a use a quester can work: a fresh level 50 takes it, walks
to the stone and uses it while short, hands it in with the transcript, and
two idle hours give the plain STALLED reason, not STALLED_UNSOURCED.

The ticket names the quest, its zone and the required item, and no giver or
spawn rows, so the giver and the stone's spawn here are synthetic fixture
inputs; the stone is the hand-written pair's own, no loot row behind it.
"""

import contextlib
import pathlib
import unittest
from unittest import mock

import classquest
import questers
from ephemeral import lint
from ephemeral.miniyaml import loads
from test_guildsocial_bridge import bridge
from test_questers import ended, giver, mirra, quest, started

TABLET_OF_THE_SEVEN = 4296
DECREE = (
    pathlib.Path(__file__).resolve().parent.parent
    / "data"
    / "decrees"
    / "tablet-of-the-seven-quest-4296-reads-the-stone.yaml"
)
BOX = "Live: A quester can finish this quest, or the ticket says why no one can"
BURNING_STEPPES = 46
TRANSCRIPT = 11470
STONE = 169294
# Fixture-only entries: the ticket names no giver or spawn rows.
TABLET_GIVER, STONE_GUID = 9029, 94297


def stone_spawn(guid=STONE_GUID, x=330.0, y=0.0, map_id=0):
    return {
        "guid": guid,
        "entry": STONE,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": "Tablet of the Seven",
        "rank": 0,
        "level": 0,
        "z": 5.0,
    }


def tablet_world(stone=True):
    tablet = quest(
        TABLET_OF_THE_SEVEN,
        BURNING_STEPPES,
        50,
        min_level=50,
        title="Tablet of the Seven",
    )
    tablet.update(item1=TRANSCRIPT, item_count1=1)
    return questers.catalogue(
        [tablet],
        [
            giver(
                TABLET_OF_THE_SEVEN,
                "start",
                94296,
                TABLET_GIVER,
                0.0,
                0.0,
                name="Quest giver",
            ),
            giver(
                TABLET_OF_THE_SEVEN,
                "end",
                94296,
                TABLET_GIVER,
                0.0,
                0.0,
                name="Quest giver",
            ),
        ],
        [],
        [],
        [started(TABLET_OF_THE_SEVEN, TABLET_GIVER)],
        [ended(TABLET_OF_THE_SEVEN, TABLET_GIVER)],
        object_rows=[stone_spawn()] if stone else (),
    )


def tablet_member(**over):
    base = dict(
        level=50,
        zone_id=BURNING_STEPPES,
        x=300.0,
        y=0.0,
    )
    base.update(over)
    return mirra(**base)


class CanFinishTabletOfTheSeven(unittest.TestCase):
    def test_the_stone_is_the_transcripts_source(self):
        tablet = tablet_world().quest(TABLET_OF_THE_SEVEN)
        (use,) = tablet.uses
        self.assertEqual(
            (use.verb, use.item, use.count, use.targets),
            (classquest.USE_OBJECT, TRANSCRIPT, 1, (STONE,)),
        )
        self.assertEqual([s.guid for s in use.spots], [STONE_GUID])
        self.assertTrue(questers._chested(tablet))
        self.assertEqual(classquest.unsourced_items(tablet), ())

    def test_it_is_taken_worked_at_the_stone_and_turned_in(self):
        cat = tablet_world()
        member = tablet_member()
        self.assertIn(
            TABLET_OF_THE_SEVEN, questers.in_reach(cat, member, BURNING_STEPPES)
        )

        take = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, TABLET_OF_THE_SEVEN)
        )

        holder = tablet_member(
            quest_log={TABLET_OF_THE_SEVEN: questers.STATUS_INCOMPLETE},
            quest_item_objectives={TABLET_OF_THE_SEVEN: {TRANSCRIPT: 0}},
        )
        work = questers.plan(cat, holder, questers.Clock(), 0.0)
        self.assertEqual(
            (work.move.kind, work.move.quest), (classquest.USE, TABLET_OF_THE_SEVEN)
        )
        self.assertEqual(work.move.spot.entry, STONE)
        step = questers.step_for(holder, work.move, 0, cat.quest(TABLET_OF_THE_SEVEN))
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % STONE)

        completed = tablet_member(
            quest_log={TABLET_OF_THE_SEVEN: questers.STATUS_COMPLETE},
            quest_progress={TABLET_OF_THE_SEVEN: 1},
            quest_item_objectives={TABLET_OF_THE_SEVEN: {TRANSCRIPT: 1}},
        )
        hand_in = questers.plan(cat, completed, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, TABLET_OF_THE_SEVEN),
        )

    def test_a_stall_on_the_stone_is_not_reported_unsourced(self):
        cat = tablet_world()
        reason = questers._broken_reason(
            cat.quest(TABLET_OF_THE_SEVEN),
            cat.facts[TABLET_OF_THE_SEVEN],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)

    def test_a_stone_the_world_does_not_spawn_keeps_the_quest_unsourced(self):
        # The pair names the stone and no loot row does: without the stone's
        # spawn the use has no spot, so the quest is not open and a two hour
        # stall still names the item unsourced.
        cat = tablet_world(stone=False)
        tablet = cat.quest(TABLET_OF_THE_SEVEN)
        (use,) = tablet.uses
        self.assertEqual(
            (use.verb, use.item, use.spots), (classquest.USE_OBJECT, TRANSCRIPT, ())
        )
        self.assertFalse(questers._chested(tablet))
        member = tablet_member()
        self.assertNotIn(
            TABLET_OF_THE_SEVEN, questers.in_reach(cat, member, BURNING_STEPPES)
        )
        self.assertFalse(questers.open_to(cat, member, TABLET_OF_THE_SEVEN))
        reason = questers._broken_reason(
            tablet,
            cat.facts[TABLET_OF_THE_SEVEN],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED_UNSOURCED)


class TheCatalogueReadsTheStonesSpawns(unittest.TestCase):
    def test_the_hand_written_pair_reaches_the_object_spawn_read(self):
        # No chest row names item 11470 (the stone hands the transcript over
        # with no loot roll, so no gameobject_loot_template row holds it), so
        # the stone's spawn read must come from the hand-written pair alone.
        # The row shapes mirror questers.QUESTS_SQL and
        # classquest.OBJECT_SPAWNS_SQL through bridge._quester_catalogue; the
        # giver and spawn rows are synthetic fixture inputs.
        row = {
            "id": TABLET_OF_THE_SEVEN,
            "title": "Tablet of the Seven",
            "sort": BURNING_STEPPES,
            "zone": BURNING_STEPPES,
            "level": 50,
            "info": 0,
            "min_level": 50,
            "races": 0,
            "classes": 0,
            "prev_signed": 0,
            "prev": 0,
            "exclusive": 0,
            "reward": 0,
            "display": 0,
            "grp": 0,
            "npc1": 0,
            "npc_count1": 0,
            "item1": TRANSCRIPT,
            "item_count1": 1,
        }
        object_rows = [stone_spawn(9991)]
        object_entries = []

        def class_rows(cur, what, sql, key, values):
            if sql != classquest.OBJECT_SPAWNS_SQL:
                return []
            object_entries.extend(values)
            return object_rows if values else []

        def job_read(cur, what, sql, params=()):
            if sql == questers.QUESTS_SQL:
                return [row]
            if what == "quester quest givers":
                return [
                    giver(TABLET_OF_THE_SEVEN, "start", 94296, TABLET_GIVER, 0.0, 0.0),
                    giver(TABLET_OF_THE_SEVEN, "end", 94296, TABLET_GIVER, 0.0, 0.0),
                ]
            if what == "quester quest starters":
                return [started(TABLET_OF_THE_SEVEN, TABLET_GIVER)]
            if what == "quester quest enders":
                return [ended(TABLET_OF_THE_SEVEN, TABLET_GIVER)]
            return []

        class Conn:
            def cursor(self):
                return contextlib.nullcontext(object())

        with (
            mock.patch.multiple(
                bridge,
                _QUESTER_CATALOGUE=None,
                _connect=lambda: contextlib.nullcontext(Conn()),
                _class_rows=class_rows,
            ),
            mock.patch.object(bridge, "_job_read", side_effect=job_read),
        ):
            cat = bridge._quester_catalogue()

        self.assertEqual(set(object_entries), {STONE})
        self.assertEqual(
            [s.guid for use in cat.quest(TABLET_OF_THE_SEVEN).uses for s in use.spots],
            [9991],
        )


class TheProvingWorld(unittest.TestCase):
    """The decree's start is one from which the planner writes the row it counts."""

    @classmethod
    def setUpClass(cls):
        cls.text = DECREE.read_text(encoding="utf-8")
        cls.doc = loads(cls.text)
        cls.seed = cls.doc["cast"][0]["set"]
        cls.sql = {o["name"]: o.get("sql", "") for o in cls.doc["observe"]}

    def test_it_lints_and_names_the_box(self):
        self.assertEqual(lint.lint_text(self.text), [])
        self.assertEqual(
            self.doc["proves"],
            [{"repo": "quadseven/wow-overseer", "issue": 4539, "criterion": BOX}],
        )

    def test_from_that_start_the_aim_uses_the_stone_it_counts(self):
        self.assertEqual(self.seed["at"], {"creature": "Maxwort Uberglint"})
        self.assertIn(
            {"at": "0s", "quest_aim": {"who": "Mortane", "quest": TABLET_OF_THE_SEVEN}},
            self.doc["act"],
        )
        cat = tablet_world()
        holder = tablet_member(
            x=0.0,
            level=self.seed["level"],
            free_slots=self.seed["free_backpack_slots"],
            quest_log={TABLET_OF_THE_SEVEN: questers.STATUS_INCOMPLETE},
            quest_item_objectives={TABLET_OF_THE_SEVEN: {TRANSCRIPT: 0}},
        )
        move = questers.plan(
            cat, holder, questers.Clock(), 0.0, aim=TABLET_OF_THE_SEVEN
        ).move
        step = questers.step_for(holder, move, 300, cat.quest(TABLET_OF_THE_SEVEN))
        (row,) = step.rows
        sql = self.sql["the-quester-used-the-stone"]
        self.assertIn("command = '%s'" % row.command, sql)
        self.assertIn("source = '%s'" % row.source.replace(holder.name, "Mortane"), sql)


if __name__ == "__main__":
    unittest.main()
