"""Druids teleport to Moonglade (18960) instead of walking or crossing (#4431).

Dendrite Starblaze (spawn 42334, entry 11802) stands in Moonglade (map 1,
8020, -2678.74). Every druid of both guilds knows Teleport: Moonglade (18960)
from level 10. Walking there from Silithus (Glob) crossed lethal ground, and
crossing from Eastern Kingdoms or Outland spent a boat slot. When a druid's
class-quest step ends in Moonglade, the druid is out of a run, out of combat,
knows 18960, and stands more than 500 yards away (on any continent), it casts
18960 first and then walks the ~200 yards to the target. A NOT_SHAPESHIFT
refusal is treated as passing by retrygate.hold.
"""

import json
import unittest

import classquest
import guildjobs
import retrygate
from test_classquest_use import giver, qrow, spawn

EASTERN, KALIMDOR, OUTLAND, DUNGEON = 0, 1, 530, 389
DRUID, TAUREN, NIGHT_ELF = 11, 6, 4
MOONGLADE_SPELL = 18960
DENDRITE = dict(spawn(42334, 11802, 8020.0, -2678.74, "Dendrite Starblaze", KALIMDOR))
QUEST_6127, NEXT_6128, REWARD_SPELL = 6127, 6128, 8946


def moonglade_book():
    return classquest.build(
        quest_rows=[
            qrow(
                QUEST_6127,
                "The Principal Source",
                sort=-263,
                classes=1 << (DRUID - 1),
                races=(1 << (TAUREN - 1)) | (1 << (NIGHT_ELF - 1)),
                min_level=14,
            ),
            qrow(
                NEXT_6128,
                "Gathering the Cure",
                sort=-263,
                classes=1 << (DRUID - 1),
                races=(1 << (TAUREN - 1)) | (1 << (NIGHT_ELF - 1)),
                min_level=14,
                prev=QUEST_6127,
                reward=REWARD_SPELL,
                display=REWARD_SPELL,
            ),
        ],
        giver_rows=[
            giver(q, role, DENDRITE)
            for q in (QUEST_6127, NEXT_6128)
            for role in ("start", "end")
        ],
        spawn_rows=[],
        loot_rows=[],
    )


def druid(**over):
    base = dict(
        name="Glob",
        guild="Cave",
        role=guildjobs.RAIDER,
        level=60,
        class_id=DRUID,
        race=NIGHT_ELF,
        online=True,
        map_id=KALIMDOR,
        x=-6468.1,
        y=703.959,
        zone_id=1377,
        eligible=True,
        known=frozenset({MOONGLADE_SPELL}),
        quest_log={},
    )
    base.update(over)
    return guildjobs.Member(**base)


class MoongladeTeleportTests(unittest.TestCase):
    def test_glob_in_silithus_teleports_to_moonglade_then_walks_and_takes(self):
        step, _doing, _note = guildjobs.class_step(druid(), moonglade_book(), [], 20000)
        self.assertIsNotNone(step)
        self.assertIsNone(step.walk)
        self.assertEqual(
            [r.kind for r in step.rows],
            ["cast", "job", "quest"],
        )
        self.assertEqual(
            [r.command for r in step.rows],
            [
                str(MOONGLADE_SPELL),
                "walk-to-spawn creature:42334 max:20000",
                "take quest:%d" % QUEST_6127,
            ],
        )

    def test_druid_on_eastern_kingdoms_teleports_instead_of_crossing(self):
        ek = druid(name="Hoofhearted", race=TAUREN, map_id=EASTERN, x=-8900.0, y=-150.0)
        step, _doing, _note = guildjobs.class_step(ek, moonglade_book(), [], 20000)
        self.assertIsNotNone(step)
        self.assertIsNone(step.walk)
        self.assertEqual(step.rows[0].kind, "cast")
        self.assertEqual(step.rows[0].command, str(MOONGLADE_SPELL))
        self.assertEqual(step.rows[1].command, "walk-to-spawn creature:42334 max:20000")
        self.assertEqual(step.rows[2].command, "take quest:%d" % QUEST_6127)

    def test_druid_already_within_500_yards_walks_without_teleporting(self):
        near = druid(map_id=KALIMDOR, x=7964.0, y=-2491.0, zone_id=493)
        step, _doing, _note = guildjobs.class_step(near, moonglade_book(), [], 20000)
        self.assertIsNotNone(step)
        self.assertIsNotNone(step.walk)
        self.assertEqual(step.walk.command, "walk-to-spawn creature:42334 max:20000")
        self.assertEqual([r.command for r in step.rows], ["take quest:%d" % QUEST_6127])

    def test_druid_without_spell_or_in_dungeon_does_not_teleport(self):
        no_spell = druid(known=frozenset())
        step, _doing, _note = guildjobs.class_step(
            no_spell, moonglade_book(), [], 20000
        )
        self.assertIsNotNone(step)
        self.assertIsNotNone(step.walk)
        self.assertNotEqual(step.rows[0].command, str(MOONGLADE_SPELL))

        in_run = druid(map_id=DUNGEON, x=0.0, y=0.0)
        self.assertFalse(
            guildjobs._can_teleport_moonglade(
                in_run,
                classquest.Spawn(42334, 11802, KALIMDOR, 8020.0, -2678.74, "D"),
                [],
            )
        )

    def test_prior_lethal_road_refusal_from_silithus_does_not_block_moonglade_teleport(
        self,
    ):
        refused = guildjobs.Recent(
            name="Glob",
            action=classquest.ACTION,
            status="error",
            age_minutes=10,
            command="walk-to-spawn creature:42334 max:20000",
            reason="the road to the spawn crosses ground far above its level",
            spawn=42334,
            row_id=classquest.TRIED_EPOCH + 100,
            walk=True,
        )
        step, _doing, _note = guildjobs.class_step(
            druid(), moonglade_book(), [refused], 20000
        )
        self.assertIsNotNone(step)
        self.assertEqual(step.rows[0].kind, "cast")
        self.assertEqual(step.rows[0].command, str(MOONGLADE_SPELL))

    def test_prior_overland_deaths_do_not_block_moonglade_teleport(self):
        deaths = [
            guildjobs.Recent(
                name="Glob",
                action=classquest.ACTION,
                status="error",
                age_minutes=5 + i,
                command="walk-to-spawn creature:42334 max:20000",
                reason=classquest.DEATH_REASON,
                spawn=42334,
                row_id=classquest.TRIED_EPOCH + 200 + i,
                walk=True,
            )
            for i in range(classquest.DEATHS_BEFORE_LONG_HOLD)
        ]
        step, _doing, _note = guildjobs.class_step(
            druid(), moonglade_book(), deaths, 20000
        )
        self.assertIsNotNone(step)
        self.assertEqual(step.rows[0].kind, "cast")
        self.assertEqual(step.rows[0].command, str(MOONGLADE_SPELL))

    def test_cooling_moonglade_teleport_keeps_road_refusal_mark(self):
        refused_road = guildjobs.Recent(
            name="Glob",
            action=classquest.ACTION,
            status="error",
            age_minutes=10,
            command="walk-to-spawn creature:42334 max:20000",
            reason="the road to the spawn crosses ground far above its level",
            spawn=42334,
            row_id=classquest.TRIED_EPOCH + 100,
            walk=True,
        )
        cooling_cast = guildjobs.Recent(
            name="Glob",
            action=classquest.MOONGLADE_ACTION,
            status="unchanged",
            age_minutes=2,
            command=str(MOONGLADE_SPELL),
            reason="the cast did not start: the core answered SPELL_FAILED_NOT_SHAPESHIFT",
        )
        step, _doing, _note = guildjobs.class_step(
            druid(), moonglade_book(), [refused_road, cooling_cast], 20000
        )
        self.assertIsNone(step)

    def test_not_shapeshift_cast_refusal_is_passing_in_retry_gate(self):
        source = guildjobs.source_for(classquest.MOONGLADE_ACTION, "Glob")
        reason = "the cast did not start: the core answered SPELL_FAILED_NOT_SHAPESHIFT"
        rows = [
            {
                "id": 500 + i,
                "target_name": "Glob",
                "source": source,
                "command": str(MOONGLADE_SPELL),
                "status": "unchanged",
                "age": i + 1,
                "result": json.dumps(
                    {"outcome": "nothing", "reason": reason, "retry": "retryable"},
                    separators=(",", ":"),
                ),
            }
            for i in range(retrygate.GIVE_UP_AFTER + 2)
        ]
        self.assertIsNone(guildjobs.retry_hold(source, str(MOONGLADE_SPELL), rows))


if __name__ == "__main__":
    unittest.main()
