"""Crossing arrival ("already on that map") and level-walk guard for level-60
raiders and owed class quests (#4431).

(1) `the character is already on that map` on a crossing row is an arrival,
not a permanent refusal: it must neither trip the retry gate nor hold
`crossing_cooling`, so the next step of the quest is asked at once.
(2) A level walk never holds a level-60 raider and never comes before an
actionable owed class quest.
"""

import unittest
from unittest import mock

import classquest
import deathloop
import guildjobs
import guildlevel
import guildroute
import retrygate
from test_guildlevel_bind import hub, inn_rows
from test_guildlevel_open_quests import (
    KALIMDOR,
    QUESTS,
    SILITHUS,
    fact_rows,
    master_rows,
    member,
)


def _world():
    return guildlevel.world(
        QUESTS, master_rows(), fact_rows=fact_rows(), inn_rows=inn_rows()
    )


class CrossingAlreadyOnMapIsArrival(unittest.TestCase):
    def test_retry_passing_and_retrygate_do_not_hold_already_on_map(self):
        source = f"guildjobs:{classquest.CROSS_ACTION}:Alder"
        passing = guildjobs.retry_passing(source)
        self.assertIn(guildroute.CROSS_ALREADY_THERE_REASON, passing)
        rows = [
            {
                "source": source,
                "command": "cross-to-map map:0",
                "status": "error",
                "detail": guildroute.CROSS_ALREADY_THERE_REASON,
                "result": '{"retry":"never","reason":"the character is already on that map"}',
                "age": 120,
            }
        ]
        hold = retrygate.hold(
            rows,
            passing=passing,
            command="cross-to-map map:0",
            targeted=guildjobs.retry_targeted(source),
        )
        self.assertIsNone(hold)

    def test_crossing_cooling_clears_immediately_on_already_on_map(self):
        row = guildjobs.Recent(
            name="Alder",
            action=classquest.CROSS_ACTION,
            age_minutes=1,
            status="error",
            command="cross-to-map map:0",
            refusal=guildroute.CROSS_ALREADY_THERE_REASON,
            retryable=False,
            dest=0,
        )
        self.assertFalse(guildjobs.crossing_cooling("Alder", [row]))
        self.assertFalse(guildjobs.class_crossing_cooling("Alder", [row]))
        self.assertEqual(guildjobs.class_walls("Alder", [row]), {})


class LevelWalkYieldsToOwedClassQuestAndLevel60Raider(unittest.TestCase):
    def _raider_in_silithus(self):
        h = hub("silithus")
        return member(
            "Birch",
            guild="Oak",
            role=guildjobs.RAIDER,
            level=guildlevel.LEVEL_CAP,
            map_id=KALIMDOR,
            x=h.point[1] + 5.0,
            y=h.point[2],
            zone_id=SILITHUS,
            rewarded=frozenset(),
            home_map=KALIMDOR,
            home_x=h.point[1] + 40.0,
            home_y=h.point[2],
            home_zone=SILITHUS,
        )

    def test_death_loop_first_yields_level_walk_when_member_owes_class_quest(self):
        m = self._raider_in_silithus()
        loop = deathloop.Loop(
            name="Birch",
            zone=SILITHUS,
            map_id=KALIMDOR,
            deaths=7,
            killer="Hive'Ashi Drone",
            level=guildlevel.LEVEL_CAP,
            first_age=3000,
            last_age=120,
        )
        with mock.patch.object(guildjobs, "works_class_quest", return_value=True):
            found = guildjobs.death_loop_first(
                m,
                loop,
                _world(),
                (),
                guildroute.FAR_WALK_YARDS,
                book=object(),
                avoided_zones=(SILITHUS,),
            )
        self.assertIsNone(found)

    def test_death_loop_resume_yields_when_member_owes_class_quest(self):
        m = member(
            "Birch",
            guild="Oak",
            role=guildjobs.RAIDER,
            level=guildlevel.LEVEL_CAP,
            map_id=KALIMDOR,
            x=0.0,
            y=0.0,
            zone_id=1637,
            rewarded=frozenset(),
        )
        loop = deathloop.Loop(
            name="Birch",
            zone=SILITHUS,
            map_id=KALIMDOR,
            deaths=7,
            killer="Hive'Ashi Drone",
            level=guildlevel.LEVEL_CAP,
            first_age=3000,
            last_age=120,
        )
        hearth = guildjobs.Recent(
            name="Birch",
            action="hearth",
            age_minutes=2,
            status="applied",
            command="hearth",
        )
        with mock.patch.object(guildjobs, "works_class_quest", return_value=True):
            found = guildjobs.death_loop_first(
                m,
                loop,
                _world(),
                (hearth,),
                guildroute.FAR_WALK_YARDS,
                book=object(),
                avoided_zones=(SILITHUS,),
            )
        self.assertIsNone(found)

    def test_stalled_level_first_never_holds_level_60_raider(self):
        m = self._raider_in_silithus()
        stalled = [
            guildjobs.Recent(
                name="Birch",
                action=classquest.ACTION,
                age_minutes=i + 1,
                status="error",
                command="walk-to-spawn creature:4661",
            )
            for i in range(6)
        ]
        self.assertIsNone(
            guildjobs.stalled_level_first(
                m, _world(), stalled, guildroute.FAR_WALK_YARDS, room=True
            )
        )

    def test_level_step_skips_level_60_raider_with_owed_class_quest(self):
        m = self._raider_in_silithus()
        with mock.patch.object(guildjobs, "works_class_quest", return_value=True):
            step, doing, note = guildjobs.level_step(
                m,
                _world(),
                (),
                guildroute.FAR_WALK_YARDS,
                None,
                "",
                (SILITHUS,),
                classes=object(),
            )
        self.assertEqual((step, doing, note), (None, "", ""))


if __name__ == "__main__":
    unittest.main()
