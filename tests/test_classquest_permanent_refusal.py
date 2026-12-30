"""A spawn walk refused for good stays avoided for retrygate.PERMANENT_MINUTES (#4431).

Measured on the dev realm on 2026-12-30: Bonesy (warlock, map 0 Hillsbrad) held
both Hearts of the Pure (1476, single spawn Dalin Forgewright) and Tome of the
Cabal (1803). The walk to Dalin was refused for good ("the way to the spawn
crosses the other side's ground", retryable=false), so retrygate held it for
PERMANENT_MINUTES (360). Because refused_marks kept the spawn only for
SPAWN_REFUSED_MINUTES (120) and roll_oldest released a single-pack quest after
SPAWN_RETRY_MINUTES (30), the planner kept picking 1476 instead of moving on to
1803 while retrygate held 1476.
"""

import json
import unittest

import classquest
import guildjobs
import guildlevel
import retrygate
from test_classquest import (
    HIDE,
    LIZARD,
    book,
    class_plan,
    class_steps,
    qrow,
    who,
)

WARLOCK = 9
WARLOCK_SORT = -61
OTHER_SIDE = "the way to the spawn crosses the other side's ground"

# Warlock fixture modelling Bonesy on Eastern Kingdoms (map 0):
# - 1476 Hearts of the Pure (reward spell 712, single spawn Dalin Forgewright)
# - 1803 Tome of the Cabal (reward spell 691, single spawn Hillsbrad target)
DALIN = {
    "guid": 35680,
    "entry": 3568,
    "map_id": 0,
    "x": 540.0,
    "y": 1320.0,
    "name": "Dalin Forgewright",
    "rank": 0,
}
CABAL_MOB = {
    "guid": 35690,
    "entry": 2246,
    "map_id": 0,
    "x": -100.0,
    "y": -1100.0,
    "name": "Syndicate Magus",
    "rank": 0,
}
WARLOCK_GIVER = {
    "guid": 35699,
    "entry": 4563,
    "map_id": 0,
    "x": 1760.0,
    "y": 60.0,
    "name": "Kaal Soulreaper",
}


def warlock_book():
    quests = [
        qrow(
            1476,
            "Hearts of the Pure",
            sort=WARLOCK_SORT,
            min_level=20,
            reward=712,
            npc1=DALIN["entry"],
            npc_count1=1,
        ),
        qrow(
            1803,
            "Tome of the Cabal",
            sort=WARLOCK_SORT,
            min_level=30,
            reward=691,
            npc1=CABAL_MOB["entry"],
            npc_count1=1,
        ),
    ]
    giver_rows = [
        {"quest": 1476, "role": "start", **WARLOCK_GIVER},
        {"quest": 1476, "role": "end", **WARLOCK_GIVER},
        {"quest": 1803, "role": "start", **WARLOCK_GIVER},
        {"quest": 1803, "role": "end", **WARLOCK_GIVER},
    ]
    return classquest.build(
        quest_rows=quests,
        giver_rows=giver_rows,
        spawn_rows=[DALIN, CABAL_MOB],
        loot_rows=[],
    )


def bonesy():
    return who(
        "Bonesy",
        class_id=WARLOCK,
        level=60,
        map_id=0,
        x=-734.0,
        y=-1267.0,
        quest_log={1476: 3, 1803: 3},
        quests_done=frozenset(),
    )


def walked(
    name,
    guid,
    reason,
    age,
    retryable=False,
    row_id=2224207,
    action=classquest.ACTION,
):
    body = {"outcome": "refused", "reason": reason, "retryable": retryable}
    row = {
        "id": row_id,
        "target_name": name,
        "command": "walk-to-spawn creature:%d max:20000" % guid,
        "source": guildjobs.source_for(action, name),
        "status": "error",
        "age": age,
        "result": json.dumps(body, separators=(",", ":")),
    }
    return guildjobs.recent_from_rows([row])[0]


def hunted(name, entry, age, kills=1, row_id=2224299):
    body = {"outcome": "done", "kills": kills, "loot_count": 0}
    row = {
        "id": row_id,
        "target_name": name,
        "command": "hunt-spawn creature:%d" % entry,
        "source": guildjobs.source_for(classquest.ACTION, name),
        "status": "applied",
        "age": age,
        "result": json.dumps(body, separators=(",", ":")),
    }
    return guildjobs.recent_from_rows([row])[0]


def hunt_target(result):
    steps = class_steps(result)
    if not steps:
        return None
    return int(steps[0].rows[0].command.split("creature:")[1].split()[0])


class PermanentRefusalFallsThroughToNextQuest(unittest.TestCase):
    """While 1476's only spawn is held by retrygate, Bonesy works 1803."""

    def test_single_spawn_refused_for_good_falls_through_for_whole_permanent_hold(self):
        # Expected: for every age in [0, retrygate.PERMANENT_MINUTES), Dalin
        # (35680) stays avoided and is not rolled back by roll_oldest after
        # SPAWN_RETRY_MINUTES (30) or forgotten after SPAWN_REFUSED_MINUTES
        # (120), so Bonesy works 1803 (CABAL_MOB 35690) instead.
        b = warlock_book()
        for age in (
            10,
            classquest.SPAWN_RETRY_MINUTES + 15,
            classquest.SPAWN_REFUSED_MINUTES,
            retrygate.PERMANENT_MINUTES - 1,
        ):
            with self.subTest(age=age):
                rows = [walked("Bonesy", DALIN["guid"], OTHER_SIDE, age, False)]
                result = class_plan([bonesy()], b=b, recent=rows)
                self.assertEqual(hunt_target(result), CABAL_MOB["guid"])
                self.assertNotIn("Bonesy", result.class_holds)

    def test_single_spawn_refused_for_good_is_asked_again_after_permanent_hold(self):
        # Expected: once retrygate.PERMANENT_MINUTES has elapsed, Dalin is
        # retried (retrygate hold has also expired).
        b = warlock_book()
        rows = [
            walked(
                "Bonesy",
                DALIN["guid"],
                OTHER_SIDE,
                retrygate.PERMANENT_MINUTES,
                False,
            )
        ]
        result = class_plan([bonesy()], b=b, recent=rows)
        self.assertEqual(hunt_target(result), DALIN["guid"])

    def test_retryable_single_spawn_still_rolls_after_spawn_retry_minutes(self):
        # Expected: a retryable refusal on a single-spawn quest keeps the
        # existing roll_oldest retry after SPAWN_RETRY_MINUTES (30).
        b = warlock_book()
        rows = [
            walked(
                "Bonesy",
                DALIN["guid"],
                OTHER_SIDE,
                classquest.SPAWN_RETRY_MINUTES,
                True,
            )
        ]
        result = class_plan([bonesy()], b=b, recent=rows)
        self.assertEqual(hunt_target(result), DALIN["guid"])


class PermanentRefusalOnMultiPackQuest(unittest.TestCase):
    """A pack refused for good stays avoided for retrygate.PERMANENT_MINUTES."""

    HUNTER = dict(quest_log={1498: 3}, quests_done=frozenset({1505}))

    def plan(self, recent):
        return class_plan([who("Aa", **self.HUNTER)], b=book(), recent=tuple(recent))

    def test_permanent_pack_stays_avoided_past_spawn_refused_minutes(self):
        # Expected: at SPAWN_REFUSED_MINUTES (120) and PERMANENT_MINUTES - 1
        # (359), pack 4788 stays avoided so Aa hunts pack 12197.
        for age in (
            classquest.SPAWN_REFUSED_MINUTES,
            retrygate.PERMANENT_MINUTES - 1,
        ):
            with self.subTest(age=age):
                rows = [walked("Aa", LIZARD["guid"], OTHER_SIDE, age, False)]
                self.assertEqual(hunt_target(self.plan(rows)), HIDE["guid"])

    def test_permanent_pack_is_retried_at_permanent_minutes(self):
        rows = [
            walked(
                "Aa",
                LIZARD["guid"],
                OTHER_SIDE,
                retrygate.PERMANENT_MINUTES,
                False,
            )
        ]
        self.assertEqual(hunt_target(self.plan(rows)), LIZARD["guid"])

    def test_mixed_permanent_and_retryable_packs_rolls_only_the_retryable_pack(self):
        # Expected: pack 4788 is permanently refused (200m ago) and pack 12197
        # is retryably refused (40m ago, past SPAWN_RETRY_MINUTES). roll_oldest
        # must roll 12197, never the permanently refused 4788.
        rows = [
            walked("Aa", LIZARD["guid"], OTHER_SIDE, 200, False, row_id=2224207),
            walked("Aa", HIDE["guid"], OTHER_SIDE, 40, True, row_id=2224208),
        ]
        self.assertEqual(hunt_target(self.plan(rows)), HIDE["guid"])

    def test_a_kill_newer_than_a_permanent_refusal_clears_it_past_120_minutes(self):
        # Expected: a kill 150m ago (newer than the 300m-old permanent refusal)
        # proves the creature is reachable and clears the avoided pack in
        # class_avoid.
        rows = [
            walked("Aa", LIZARD["guid"], OTHER_SIDE, 300, False, row_id=2224207),
            hunted("Aa", LIZARD["entry"], 150, kills=1, row_id=2224299),
        ]
        avoid, _off = guildjobs.class_avoid(who("Aa", **self.HUNTER), book(), rows)
        self.assertEqual(avoid.get(1498, ()), ())

    def test_other_actions_keep_spawn_refused_minutes_on_permanent_refusal(self):
        # Expected (per lead review): guildlevel.ACTION shelter hubs must not
        # close for 6 hours on a permanent refusal; age 180 is past
        # SPAWN_REFUSED_MINUTES (120) so it is not in refused_marks, while
        # age 119 still is.
        old = walked(
            "Aa",
            LIZARD["guid"],
            OTHER_SIDE,
            180,
            False,
            action=guildlevel.ACTION,
        )
        young = walked(
            "Aa",
            LIZARD["guid"],
            OTHER_SIDE,
            classquest.SPAWN_REFUSED_MINUTES - 1,
            False,
            action=guildlevel.ACTION,
        )
        self.assertEqual(
            guildjobs.refused_marks("Aa", [old], action=guildlevel.ACTION),
            {},
        )
        self.assertEqual(
            guildjobs.refused_marks("Aa", [young], action=guildlevel.ACTION),
            {LIZARD["guid"]: classquest.SPAWN_REFUSED_MINUTES - 1},
        )


if __name__ == "__main__":
    unittest.main()
