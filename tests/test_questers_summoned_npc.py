"""A quest NPC that a gameobject summons is taken from and handed in to (#3611).

Quest 3821 is handed in to Sha'ni Proudtusk (9136), who has no creature spawn
by design: using Sha'ni Proudtusk's Remains (gameobject 160445, spawn 4523)
summons her for 60 seconds (its smart script, gossip hello, action 12). She
also gives the follow-up, 3822. The quester read "the turn-in NPC is not in
the world" and recorded the quest broken. Now the catalogue reads the
gameobjects whose use summons a named giver or ender (SUMMONED_NPCS_SQL), and
the take or hand-in walks to that object, uses it, then takes or hands in.
"""

import pathlib
import unittest
from unittest import mock

import classquest
import questers
from test_questers import ELWYNN, giver, mirra, quest, started, ended, world

HERE = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")

SHANI, REMAINS, REMAINS_GUID = 9136, 160445, 4523
HAND_IN, FOLLOW_UP = 41, 42
REMAINS_ROW = {
    "creature": SHANI,
    "guid": REMAINS_GUID,
    "entry": REMAINS,
    "map_id": 0,
    "x": 300.0,
    "y": 0.0,
    "name": "Sha'ni Proudtusk's Remains",
    "spawn_time": 300,
}


def shani_world(summoners=(REMAINS_ROW,)):
    """world() with 41, handed in to Sha'ni, and 42, which she gives."""
    real = questers.catalogue
    with mock.patch.object(
        questers,
        "catalogue",
        lambda *a, **kw: real(*a, summoner_rows=list(summoners), **kw),
    ):
        return world(
            extra_quests=[
                quest(HAND_IN, ELWYNN, 4, title="Sha'ni Proudtusk's Remains"),
                quest(FOLLOW_UP, ELWYNN, 4, title="Rise, Obsidion!"),
            ],
            extra_givers=[
                giver(HAND_IN, "start", 1003, 102, 400, 0),
                giver(FOLLOW_UP, "end", 1003, 102, 400, 0),
            ],
            extra_starts=[started(FOLLOW_UP, SHANI)],
            extra_ends=[ended(HAND_IN, SHANI)],
        )


class TheRead(unittest.TestCase):
    def test_the_sql_reads_gossip_hello_summons(self):
        sql = questers.SUMMONED_NPCS_SQL
        self.assertIn("s.event_type = 64", sql)
        self.assertIn("s.action_type = 12", sql)
        self.assertIn("{entries}", sql)

    def test_the_entries_are_every_named_creature(self):
        entries = questers.creature_npc_entries(
            [started(FOLLOW_UP, SHANI), {"quest": 9, "kind": "item", "entry": 5}],
            [ended(HAND_IN, SHANI), ended(1, 100)],
        )
        self.assertEqual(entries, {SHANI, 100})

    def test_the_bridge_reads_the_summoners_into_the_catalogue(self):
        self.assertIn("questers.SUMMONED_NPCS_SQL", BRIDGE)
        self.assertIn("summoner_rows=summoners", BRIDGE)

    def test_the_facts_carry_the_summoner_spawn(self):
        cat = shani_world()
        (spot,) = cat.facts[HAND_IN].summoned_enders
        self.assertEqual(
            (spot.guid, spot.entry, spot.summons), (REMAINS_GUID, REMAINS, SHANI)
        )
        (spot,) = cat.facts[FOLLOW_UP].summoned_starters
        self.assertEqual(spot.guid, REMAINS_GUID)


class TheHandIn(unittest.TestCase):
    def test_without_the_summoner_the_ender_is_missing(self):
        p = questers.plan(
            shani_world(()), mirra(quest_log={HAND_IN: 1}), questers.Clock(), 0.0
        )
        self.assertIn(
            (HAND_IN, questers.ENDER_MISSING), [(b.quest, b.reason) for b in p.broken]
        )

    def test_a_complete_quest_is_handed_in_at_the_remains(self):
        # Fails on main: the ender read as not in the world.
        p = questers.plan(
            shani_world(), mirra(quest_log={HAND_IN: 1}), questers.Clock(), 0.0
        )
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, HAND_IN))
        self.assertEqual(p.move.spot.guid, REMAINS_GUID)

    def test_the_step_walks_to_the_remains_uses_them_then_hands_in(self):
        cat = shani_world()
        member = mirra(quest_log={HAND_IN: 1})
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        step = questers.step_for(member, p.move, 0, cat.quest(HAND_IN))
        self.assertTrue(
            step.walk.command.startswith("walk-to-spawn gameobject:%d" % REMAINS_GUID)
        )
        self.assertEqual(
            [r.command for r in step.rows],
            ["use-gameobject %d" % REMAINS, "turnin quest:%d" % HAND_IN],
        )
        self.assertTrue(questers.summons_npc(step))


class TheTake(unittest.TestCase):
    def test_the_follow_up_is_taken_at_the_remains(self):
        cat = shani_world()
        member = mirra(x=300.0, quests_done=frozenset({HAND_IN}))
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertNotIn(FOLLOW_UP, [b.quest for b in p.broken])
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, FOLLOW_UP))
        step = questers.step_for(member, p.move, 0, cat.quest(FOLLOW_UP))
        self.assertEqual(
            [r.command for r in step.rows],
            ["use-gameobject %d" % REMAINS, "take quest:%d" % FOLLOW_UP],
        )


class TheUseAnswer(unittest.TestCase):
    def test_an_ordinary_step_is_not_a_summon(self):
        cat = shani_world()
        member = mirra(quest_log={1: 1})
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertFalse(questers.summons_npc(questers.step_for(member, p.move, 0)))

    def test_the_bridge_lets_a_summon_that_changed_nothing_go_on(self):
        body = BRIDGE.split("async def _class_use_row", 1)[1].split(
            "\n    async def ", 1
        )[0]
        self.assertIn(
            "if verdict.state == classuse.NOTHING and questers.summons_npc(step):", body
        )


if __name__ == "__main__":
    unittest.main()
