"""A class walk refused for want of a way is not asked again from the same spot
(#4483), nor is one that found no ground (#4486).

The rule is the ticket's: an ask refused for this reason waits until the member
stands somewhere else, or for a stated time. The time is a day and "somewhere
else" is more than 50 yards off (classtrain.SPOT_MINUTES, SPOT_YARDS). Every
place here is invented.
"""

import asyncio
import json
import unittest
from dataclasses import replace
from unittest import mock

import classquest
import classtrain
import guildroute
from test_classtrain_crossing import bridge

START_MAP = 609
GROUND = (1000.0, -2000.0, 100.0)
DECK = (1000.0, -2000.0, 380.0)
NO_WAY = (
    "no trainer of this character's class with a class spell to teach it "
    "is reachable by a safe crossing"
)
# The module's sentence in both answers, from its walk_refusals.json fixture: no
# first step at all, and no further step on the way.
BAD_GROUND = "the ground toward the trainer does not hold"
# The four sentences the module gives a knight's gryphon step, as #4498 lists them,
# each with the module's word on whether it may be asked again.
NO_WAY_UP = "no way on foot leads from here to the gryphon up to Acherus"
TOO_LONG = "the way on foot to the gryphon up to Acherus is too long to judge from here"
NO_GRYPHON = "no gryphon up to Acherus stands on this map"
NOT_TAKEN = "the gryphon up to Acherus would not take this character"
MINUTES_A_DAY = 24 * 60


def row(name="Bony", age=60, at=GROUND, map_id=START_MAP, reason=NO_WAY, **columns):
    """One class walk in the log, refused where the member stood at `at`."""
    result = {"outcome": "refused", "reason": reason, "retryable": False}
    result.update({"map": map_id, "from": dict(zip("xyz", at, strict=True))})
    return {
        "id": 1000 - age,
        "target_name": name,
        "source": "guildtrain:" + name,
        "status": "error",
        "detail": reason,
        "age": age,
        "target_arg": "60",
        "result": json.dumps(result),
        **columns,
    }


def no_gryphon(reason, age=60, retryable=True, **place):
    walk = row(age=age, reason=reason, **place)
    result = dict(json.loads(walk["result"]), retryable=retryable)
    return dict(walk, result=json.dumps(result))


def rode(name="Bony", age=30):
    return row(name, age, status="applied", result='{"outcome":"aboard"}')


def no_ground(name="Bony", age=60, outcome="refused", trainer="Farseer", **place):
    walk = row(name, age, reason=BAD_GROUND, **place)
    result = dict(json.loads(walk["result"]), outcome=outcome, retryable=True)
    result["trainer"] = trainer and {"name": trainer, "x": 1, "y": 2}
    return dict(walk, result=json.dumps(result))


def walker(name="Bony", at=GROUND, map_id=START_MAP):
    return guildroute.Walker(name=name, map_id=map_id, by_row=True, at=at)


def trainee(name="Bony", class_id=classquest.DEATH_KNIGHT, due=None):
    return classtrain.Trainee(
        name, "Oaks", 60, 0, due or classtrain.Due(), True, class_id=class_id
    )


class WhoStandsWhereItWasRefused(unittest.TestCase):
    def here(self, *rows, at=GROUND, map_id=START_MAP, level=60):
        return classtrain.refused_here(
            rows, {"Bony": walker(at=at, map_id=map_id)}, levels={"Bony": level}
        )

    def test_the_same_spot_holds_for_a_day(self):
        self.assertEqual(self.here(row(age=5)), {"Bony": START_MAP})
        self.assertEqual(self.here(row(age=MINUTES_A_DAY)), {"Bony": START_MAP})
        self.assertEqual(self.here(row(age=MINUTES_A_DAY + 1)), {})

    def test_fifty_yards_off_is_another_spot(self):
        x, y, z = GROUND
        self.assertEqual(self.here(row(), at=(x + 30, y + 40, z)), {"Bony": START_MAP})
        self.assertEqual(self.here(row(), at=(x + 31, y + 40, z)), {})

    def test_the_ground_under_a_deck_is_another_spot(self):
        self.assertEqual(self.here(row(at=DECK)), {})

    def test_the_same_place_on_another_map_is_another_spot(self):
        self.assertEqual(self.here(row(map_id=0), map_id=1), {})

    def test_a_new_level_frees_it(self):
        self.assertEqual(self.here(row(), level=61), {})

    def test_a_later_walk_that_went_well_frees_it(self):
        self.assertEqual(self.here(row(age=60), rode(age=30)), {})
        self.assertEqual(self.here(rode(age=60), row(age=30)), {"Bony": START_MAP})

    def test_a_refusal_elsewhere_since_does_not_free_the_first_spot(self):
        """It crossed, was refused over there, and came back."""
        there = row(age=30, map_id=0, at=(5.0, 5.0, 5.0))
        self.assertEqual(self.here(row(age=60), there), {"Bony": START_MAP})
        self.assertEqual(classtrain.stranded([row(age=60), there]), {"Bony": 0})

    def test_a_knight_with_no_way_to_the_gryphon_is_held_on_the_spot(self):
        x, y, z = GROUND
        for reason in (NO_WAY_UP, TOO_LONG):
            with self.subTest(reason=reason):
                walk = no_gryphon(reason)
                self.assertEqual(self.here(walk), {"Bony": START_MAP})
                self.assertEqual(self.here(walk, at=(x + 51, y, z)), {})
                self.assertEqual(classtrain.stranded([walk]), {})

    def test_a_refusal_that_passes_holds_no_spot(self):
        self.assertEqual(self.here(row(reason="character is in combat")), {})

    def test_a_spot_that_is_not_known_holds_nobody(self):
        self.assertEqual(self.here(row(), at=None), {})
        for start in ({}, {"from": None}, {"from": {"x": 1, "y": None}}):
            result = {"outcome": "refused", "reason": NO_WAY, "retryable": False}
            result = json.dumps({**result, "map": START_MAP, **start})
            self.assertEqual(self.here(row(result=result)), {})


class WhyAKnightWaits(unittest.TestCase):
    def notes(self, at, map_id=START_MAP, walk=None):
        rows = [walk or row(at=at, map_id=map_id)]
        return classtrain.held_knight_notes(
            rows, {"Bony": walker(at=at, map_id=map_id)}, levels={"Bony": 60}
        )

    def test_a_module_that_names_the_gryphon_is_quoted(self):
        for reason in (NO_WAY_UP, TOO_LONG):
            (line,) = self.notes(GROUND, walk=no_gryphon(reason))
            self.assertTrue(line.endswith(": " + reason), line)

    def test_the_line_names_the_gryphon_and_no_trainer(self):
        (line,) = self.notes(GROUND)
        self.assertIn("Bony", line)
        self.assertIn("too far for one path to the gryphon", line)
        self.assertNotIn("trainer", line)

    def test_on_a_deck_of_acherus_the_distance_is_not_the_reason(self):
        (line,) = self.notes(DECK)
        self.assertIn("no path from the deck to the gryphon", line)

    def test_a_member_held_on_another_map_gets_no_knight_line(self):
        self.assertEqual(self.notes(GROUND, map_id=1), [])


class WhoStandsWhereTheGroundDidNotHold(unittest.TestCase):
    def here(self, *rows, at=GROUND, level=60):
        return classtrain.bad_ground_here(
            rows, {"Bony": walker(at=at)}, levels={"Bony": level}
        )

    def test_both_answers_hold_the_spot_the_walk_began_on(self):
        for outcome in ("refused", "ground_refused"):
            with self.subTest(outcome=outcome):
                self.assertEqual(
                    self.here(no_ground(outcome=outcome)), {"Bony": "Farseer"}
                )

    def test_a_day_a_move_a_level_and_a_good_walk_free_it(self):
        x, y, z = GROUND
        self.assertEqual(self.here(no_ground(age=MINUTES_A_DAY + 1)), {})
        self.assertEqual(self.here(no_ground(), at=(x + 51, y, z)), {})
        self.assertEqual(self.here(no_ground(), level=61), {})
        self.assertEqual(self.here(no_ground(age=60), rode(age=30)), {})

    def test_the_two_reasons_are_told_apart(self):
        walkers, levels = {"Bony": walker()}, {"Bony": 60}
        self.assertEqual(self.here(row()), {})
        self.assertEqual(
            classtrain.refused_here([no_ground()], walkers, levels=levels), {}
        )

    def test_an_answer_that_names_no_trainer_still_holds(self):
        for trainer in (None, "", "a word"):
            walk = no_ground(trainer=None)
            result = dict(json.loads(walk["result"]), trainer=trainer)
            with self.subTest(trainer=trainer):
                self.assertEqual(
                    self.here(dict(walk, result=json.dumps(result))),
                    {"Bony": "its trainer"},
                )

    def test_the_line_names_the_trainer_and_the_ground(self):
        self.assertEqual(
            classtrain.bad_ground_notes({"Bony": "Farseer"}),
            [
                "Bony waits where its class walk began: "
                "the ground toward Farseer does not hold"
            ],
        )


class TheSnapshotSaysWhereItStands(unittest.TestCase):
    def test_the_walker_carries_its_place(self):
        state = {"map_id": 609, "pos_x": "1.5", "pos_y": 2, "pos_z": 3}
        read = guildroute.walker_from("Bony", state, {}, set(), None)
        self.assertEqual(read.at, (1.5, 2.0, 3.0))
        read = guildroute.walker_from("Bony", {"map_id": 609}, {}, set(), None)
        self.assertIsNone(read.at)


class ThePass(unittest.TestCase):
    """The bridge's own training pass, with its reads stubbed."""

    def run_pass(self, member, rows, stands, passes=1):
        bot = bridge.Bridge.__new__(bridge.Bridge)
        bot._train_walks, bot._mail_walk_tasks = {}, set()
        bot._job_steps = {}
        bot._mail_walk_unsupported_until = 0.0
        with (
            mock.patch.dict(bridge._SAID, clear=True),
            mock.patch.object(bridge, "_names_of", return_value=[member.name]),
            mock.patch.object(bridge, "_fetch_trainees", return_value=[member]),
            mock.patch.object(bridge, "_guild_train_rows", return_value=rows),
            mock.patch.object(
                bridge, "_route_walkers", return_value={member.name: stands}
            ),
            mock.patch.object(bridge, "_class_trainer_spawns", return_value=None),
            mock.patch.object(bridge, "_guild_cross_rows", return_value=[]),
            mock.patch.object(bridge, "_crossings_open", return_value=0),
            mock.patch.object(bridge, "_crossings_held", dict),
            mock.patch.object(bridge, "_insert_crafter_row", return_value=7) as insert,
            mock.patch.object(bot, "_guild_walkers_busy", return_value=frozenset()),
            mock.patch.object(bot, "_guild_walk_cap", return_value=5000.0),
            self.assertLogs(bridge.log, "INFO") as logged,
        ):
            for _ in range(passes):
                asyncio.run(bot._guild_train_once())
        return insert.call_count, [
            line
            for line in logged.output
            if "to the gryphon" in line or "does not hold" in line
        ]

    def test_a_knight_is_not_asked_again_from_the_same_spot(self):
        asked, said = self.run_pass(trainee(), [row()], walker(), passes=2)
        self.assertEqual(asked, 0)
        self.assertEqual(len(said), 1, said)

    def test_a_knight_without_a_way_to_the_gryphon_is_asked_from_elsewhere(self):
        x, y, z = GROUND
        for reason in (NO_WAY_UP, TOO_LONG):
            with self.subTest(reason=reason):
                rows = [no_gryphon(reason)]
                asked, said = self.run_pass(trainee(), rows, walker(), passes=2)
                self.assertEqual((asked, len(said)), (0, 1), said)
                moved = walker(at=(x + 60, y, z))
                self.assertEqual(self.run_pass(trainee(), rows, moved)[0], 1)

    def test_a_refusal_for_good_holds_the_knight_on_the_whole_map(self):
        x, y, z = GROUND
        for reason in (NO_GRYPHON, NOT_TAKEN):
            with self.subTest(reason=reason):
                rows = [no_gryphon(reason, retryable=False)]
                moved = walker(at=(x + 900, y, z))
                self.assertEqual(self.run_pass(trainee(), rows, moved)[0], 0)

    def test_a_knight_that_moved_waits_the_knights_pause_first(self):
        """Its spot is new at every pass while it fights its way about."""
        x, y, z = GROUND
        moved = walker(at=(x + 60, y, z))
        pause = classtrain.KNIGHT_COOLDOWN_MINUTES
        for age, asked in ((pause, 0), (pause + 1, 1)):
            self.assertEqual(
                self.run_pass(trainee(), [row(age=age)], moved)[0], asked, age
            )

    def test_a_knight_that_moved_is_asked(self):
        x, y, z = GROUND
        asked, said = self.run_pass(trainee(), [row()], walker(at=(x + 60, y, z)))
        self.assertEqual((asked, said), (1, []))

    def test_another_member_back_at_the_first_spot_is_not_walked(self):
        payer = trainee(class_id=8, due=classtrain.Due(copper=0, count=1))
        rows = [
            row(age=300, map_id=1),
            row(age=200, map_id=0, at=(5.0, 5.0, 5.0)),
        ]
        self.assertEqual(self.run_pass(payer, rows, walker(map_id=1))[0], 0)
        far = walker(map_id=1, at=(9000.0, 0.0, 0.0))
        self.assertEqual(self.run_pass(payer, rows, far)[0], 1)

    def test_a_payer_is_not_walked_again_where_the_ground_did_not_hold(self):
        """The three hours a walk always waits have passed."""
        payer = trainee(class_id=7, due=classtrain.Due(copper=0, count=1))
        rows = [no_ground(age=200, map_id=1)]
        asked, said = self.run_pass(payer, rows, walker(map_id=1), passes=2)
        self.assertEqual((asked, len(said)), (0, 1), said)
        x, y, z = GROUND
        moved = walker(map_id=1, at=(x + 60, y, z))
        self.assertEqual(self.run_pass(payer, rows, moved), (1, []))

    def test_a_knight_is_not_asked_again_where_the_ground_did_not_hold(self):
        asked, said = self.run_pass(trainee(), [no_ground(age=30)], walker())
        self.assertEqual((asked, len(said)), (0, 1), said)

    def test_a_stranded_member_still_crosses_from_bad_ground(self):
        payer = trainee(class_id=7, due=classtrain.Due(copper=0, count=1))
        spawns = [{"map": 0, "class_id": 7, "enemy_group": 0}]
        walks, _notes = classtrain.plan(
            [replace(payer, race_id=1)],
            {"Bony": replace(walker(map_id=1), zone_id=148)},
            set(),
            set(),
            stranded={"Bony": 1},
            trainer_spawns=spawns,
            bad_ground={"Bony": "Farseer"},
        )
        self.assertEqual([type(walk) for walk in walks], [classtrain.Cross])


if __name__ == "__main__":
    unittest.main()
