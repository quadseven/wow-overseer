"""Quest 1069 Deepmoss Spider Eggs: the giver's spawn has npcflag=0, overriding
the template's QUESTGIVER flag, so the giver offers no quest and the quest
cannot be taken. The world rows (ticket #4260, read 2026-12-16): creature 3446
(Mebok Mizzyrix) is spawned (guid 14408, map 1, pos -928.982/-3697.23) and
registered as quest starter (creature_queststarter id=3446 quest=1069), and
creature_template.npcflag=2 (QUESTGIVER). But the creature spawn row has
npcflag=0, so the giver offers nothing and the quest is not open.

The fixture transcribes those rows. Since the planner does not read the spawn's
npcflag, it models the giver as valid: a quester can take it. This is a false
positive the live realm contradicts. The proving-world decree names the DB fix:
update the creature spawn row (guid 14408) to set npcflag including 2 (QUESTGIVER).
"""

import unittest

import questers
from test_questers import giver, mirra, quest

DARKSHORE = 148
DEEPMOSS_SPIDER_EGGS = 1069
GIVER_ENTRY = 3446
GIVER_GUID = 14408
ITEM_EGG = 5570
EGG_COUNT = 15


def deepmoss_world(with_giver=True):
    row = quest(
        DEEPMOSS_SPIDER_EGGS,
        DARKSHORE,
        20,
        min_level=15,
        title="Deepmoss Spider Eggs",
    )
    row.update(npc_count1=EGG_COUNT)
    giver_rows = []
    if with_giver:
        giver_rows = [
            giver(
                DEEPMOSS_SPIDER_EGGS,
                "start",
                GIVER_GUID,
                GIVER_ENTRY,
                -928.982,
                -3697.23,
                1,
                "Mebok Mizzyrix",
            ),
            giver(
                DEEPMOSS_SPIDER_EGGS,
                "end",
                GIVER_GUID,
                GIVER_ENTRY,
                -928.982,
                -3697.23,
                1,
                "Mebok Mizzyrix",
            ),
        ]
    return questers.catalogue(
        [row],
        giver_rows,
        [],
        [],
        [{"quest": DEEPMOSS_SPIDER_EGGS, "kind": "creature", "entry": GIVER_ENTRY}],
        [{"quest": DEEPMOSS_SPIDER_EGGS, "kind": "creature", "entry": GIVER_ENTRY}],
    )


def member(**kw):
    base = dict(level=20, zone_id=DARKSHORE)
    base.update(kw)
    return mirra(**base)


class DeepmossSpiderEggsGiver(unittest.TestCase):
    def test_the_fixture_is_the_rows_the_ticket_records(self):
        q = deepmoss_world().quest(DEEPMOSS_SPIDER_EGGS)
        self.assertEqual(q.id, DEEPMOSS_SPIDER_EGGS)
        self.assertEqual(q.title, "Deepmoss Spider Eggs")
        self.assertEqual(q.min_level, 15)

    def test_the_model_says_the_quest_is_open_with_the_giver(self):
        # The planner does not read the spawn's npcflag, so with the giver row
        # present it reports the quest as open. This is a false positive: the
        # live realm has npcflag=0 on the spawn, which overrides the template's
        # QUESTGIVER flag, so the giver offers nothing.
        cat = deepmoss_world(with_giver=True)
        self.assertTrue(questers.open_to(cat, member(), DEEPMOSS_SPIDER_EGGS))

    def test_without_a_valid_giver_the_quest_is_not_open(self):
        # Simulating the npcflag=0 effect: no giver offers the quest, so it is
        # not open and a fresh quester cannot take it.
        cat = deepmoss_world(with_giver=False)
        self.assertFalse(questers.open_to(cat, member(), DEEPMOSS_SPIDER_EGGS))


if __name__ == "__main__":
    unittest.main()
