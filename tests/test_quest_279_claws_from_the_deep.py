"""Claws from the Deep (quest 279, Wetlands, level 22): a quester can finish it
given the world rows (#2452).

The ticket's world rows: QuestLevel 22, MinLevel 20; kill 12 Bluegill Murloc
(creature 1024), "0 spawn(s) in zone, 25 total"; and one Gobbler's Head (item
3618), dropped by creature 1259 (Gobbler).

The "0 in zone" count is not a fact about the quest. The filer counted spawns
by creature.zoneId then, a column set on few world rows, so it read 0 for
creatures standing on the right map; it now counts spawns on the quest's maps
(questcatalogue, Refs #2287). The quester's own reads never use that column:
classquest.SPAWNS_SQL reads each spawn's map and position, and the hunt walks to
the nearest one on the quester's map. So the 25 murloc spawns are its kill
fields.

Nothing in those rows stops a quester: it takes the quest, hunts the murlocs
and Gobbler, and hands it in. Had Gobbler no spawn, the head would be an item
no creature drops: the take would be refused as UNSOURCED_ITEM, and a quester
already holding it would stall with STALLED_UNSOURCED, not the plain stall the
ledger rows carry. The two ledger rows say only
"its objectives did not move for 2 hours of play", which the ledger reads as
one quester's play (questers.ledger_state, LEDGER_STALLED), not a fact about
the quest: it holds no other quester off the quest (questers.known_broken).

The ledger reason is explained where it is shown, by code already on the base
branch: a ticket filed from these rows now reads "Quest 279 stalled", says the
stall does not establish the quest cannot be finished (questtickets.title,
STALL_SUMMARY, STALL_REASON_NOTE), and the Quests page words each row the same
way (apiv2.quests._attempt). Once any quester completes the quest, a ticket
held only by such stall rows is put up for retirement (questtickets.plan).
The ledger rows are shaped as questledger stores them (BROKEN_SQL's columns).

The quest, giver and loot rows are shaped as questers.catalogue reads them
(QUESTS_SQL, GIVERS_SQL, classquest.LOOT_SQL and SPAWNS_SQL) through the
helpers of test_questers. Coordinates, creature levels and the giver entry are
invented: the lane could not read the world, and the fixture fixes them to
show the rule.
"""

import unittest
from types import SimpleNamespace

import classquest
import questers
from _stub_modules import PYMYSQL, stub_modules
from test_questers import ended, giver, mirra, quest, spawn

with stub_modules(pymysql=PYMYSQL):
    import questledger
    import questtickets
    from apiv2 import quests as v2quests

CLAWS_FROM_THE_DEEP = 279
WETLANDS = 11
BLUEGILL_MURLOC = 1024
MURLOCS_WANTED = 12
MURLOC_SPAWNS = 25
GOBBLERS_HEAD = 3618
GOBBLER = 1259
GIVER_ENTRY = 9279  # invented: the ticket lists no giver rows


def claws_world(gobbler_spawned=True):
    row = quest(
        CLAWS_FROM_THE_DEEP,
        WETLANDS,
        22,
        min_level=20,
        kill=BLUEGILL_MURLOC,
        count=MURLOCS_WANTED,
        title="Claws from the Deep",
    )
    row.update(item1=GOBBLERS_HEAD, item_count1=1)
    spawns = [
        spawn(10240 + i, BLUEGILL_MURLOC, 300.0 + 10 * i, 0.0, level=21, name="Murloc")
        for i in range(MURLOC_SPAWNS)
    ]
    if gobbler_spawned:
        spawns.append(spawn(12590, GOBBLER, 600.0, 0.0, level=23, name="Gobbler"))
    return questers.catalogue(
        [row],
        [
            giver(CLAWS_FROM_THE_DEEP, "start", 5279, GIVER_ENTRY, 0, 0),
            giver(CLAWS_FROM_THE_DEEP, "end", 5279, GIVER_ENTRY, 0, 0),
        ],
        spawns,
        [{"item": GOBBLERS_HEAD, "entry": GOBBLER}],
        [{"quest": CLAWS_FROM_THE_DEEP, "kind": "creature", "entry": GIVER_ENTRY}],
        [ended(CLAWS_FROM_THE_DEEP, GIVER_ENTRY)],
    )


def kellan(**kw):
    base = dict(name="Kellan", level=22, zone_id=WETLANDS, x=10.0, y=0.0)
    base.update(kw)
    return mirra(**base)


def holding(status=questers.STATUS_INCOMPLETE, murlocs=0, heads=0, x=10.0):
    return kellan(
        x=x,
        quest_log={CLAWS_FROM_THE_DEEP: status},
        quest_progress={CLAWS_FROM_THE_DEEP: murlocs + heads},
        quest_objectives={CLAWS_FROM_THE_DEEP: {BLUEGILL_MURLOC: murlocs}},
        quest_item_objectives={CLAWS_FROM_THE_DEEP: {GOBBLERS_HEAD: heads}},
    )


class AQuesterCanFinishIt(unittest.TestCase):
    def test_the_quest_is_open_and_taken(self):
        cat = claws_world()
        self.assertTrue(questers.open_to(cat, kellan(), CLAWS_FROM_THE_DEEP))
        take = questers.plan(cat, kellan(), questers.Clock(), 0.0)
        self.assertEqual(take.broken, ())
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, CLAWS_FROM_THE_DEEP)
        )

    def test_the_murlocs_are_hunted_first_where_they_are_nearest(self):
        hunt = questers.plan(claws_world(), holding(), questers.Clock(), 0.0).move
        self.assertEqual(
            (hunt.kind, hunt.quest, hunt.spot.entry),
            (classquest.HUNT, CLAWS_FROM_THE_DEEP, BLUEGILL_MURLOC),
        )

    def test_gobbler_is_hunted_once_the_twelve_murlocs_are_made(self):
        hunt = questers.plan(
            claws_world(), holding(murlocs=MURLOCS_WANTED), questers.Clock(), 0.0
        ).move
        self.assertEqual(
            (hunt.kind, hunt.quest, hunt.spot.entry),
            (classquest.HUNT, CLAWS_FROM_THE_DEEP, GOBBLER),
        )

    def test_the_quest_is_handed_in_once_complete(self):
        turn_in = questers.plan(
            claws_world(),
            holding(questers.STATUS_COMPLETE, murlocs=MURLOCS_WANTED, heads=1),
            questers.Clock(),
            0.0,
        ).move
        self.assertEqual(
            (turn_in.kind, turn_in.quest), (classquest.TURN_IN, CLAWS_FROM_THE_DEEP)
        )

    def test_a_quester_hunting_gobbler_runs_no_stall_clock(self):
        cat = claws_world()
        clock = questers.Clock()
        member = holding(murlocs=MURLOCS_WANTED)
        plan = questers.plan(cat, member, clock, 0.0)
        for step in range(1, 14):
            plan = questers.plan(cat, member, clock, 600.0 * step)
        self.assertEqual(plan.broken, ())


class AnUnspawnedGobblerIsNamed(unittest.TestCase):
    def test_the_take_is_refused_with_the_unsourced_head(self):
        plan = questers.plan(
            claws_world(gobbler_spawned=False), kellan(), questers.Clock(), 0.0
        )
        self.assertTrue(plan.move is None or plan.move.quest != CLAWS_FROM_THE_DEEP)
        self.assertEqual(
            [b.reason for b in plan.broken if b.quest == CLAWS_FROM_THE_DEEP],
            [questers.UNSOURCED_ITEM % GOBBLERS_HEAD],
        )

    def test_a_held_quest_stalls_with_the_unsourced_reason(self):
        cat = claws_world(gobbler_spawned=False)
        member = holding(murlocs=MURLOCS_WANTED)
        clock = questers.Clock()
        for step in range(14):
            plan = questers.plan(
                cat, member, clock, 600.0 * step, last_quest=CLAWS_FROM_THE_DEEP
            )
        self.assertEqual(
            [b.reason for b in plan.broken if b.quest == CLAWS_FROM_THE_DEEP],
            [questers.STALLED_UNSOURCED],
        )


class TheLedgerStallIsOneQuestersPlay(unittest.TestCase):
    ledger = {
        ("Kellan", CLAWS_FROM_THE_DEEP): questers.ledger_state(
            questers.LEDGER_BROKEN, questers.STALLED
        ),
        ("Velo", CLAWS_FROM_THE_DEEP): questers.ledger_state(
            questers.LEDGER_BROKEN, questers.STALLED
        ),
    }

    def test_the_stall_reads_as_a_stall_not_a_broken_quest(self):
        self.assertEqual(
            self.ledger[("Kellan", CLAWS_FROM_THE_DEEP)], questers.LEDGER_STALLED
        )

    def test_another_quester_of_the_cave_still_takes_it(self):
        known = questers.known_broken("Tharn", {}, self.ledger)
        self.assertNotIn(CLAWS_FROM_THE_DEEP, known)
        take = questers.plan(
            claws_world(), kellan(name="Tharn"), questers.Clock(), 0.0, known
        ).move
        self.assertEqual(
            (take.kind, take.quest), (classquest.TAKE, CLAWS_FROM_THE_DEEP)
        )

    def test_the_ledger_alone_holds_no_stalled_quester_off_it(self):
        self.assertNotIn(
            CLAWS_FROM_THE_DEEP, questers.known_broken("Kellan", {}, self.ledger)
        )


def ledger_rows(ticket=None):
    return [
        {
            "quest": CLAWS_FROM_THE_DEEP,
            "guid": guid,
            "character_name": name,
            "state": questledger.BROKEN,
            "reason": questers.STALLED,
            "ticket": ticket,
        }
        for guid, name in ((1, "Kellan"), (2, "Velo"))
    ]


CLAWS_INFO = SimpleNamespace(
    title="Claws from the Deep",
    zone_name="Wetlands",
    level=22,
    min_level=20,
    follows=0,
    items=(),
    objectives=(),
)


class TheLedgerReasonIsExplained(unittest.TestCase):
    def test_a_ticket_from_these_rows_reads_stalled_not_broken(self):
        self.assertEqual(
            questtickets.title(CLAWS_FROM_THE_DEEP, CLAWS_INFO, ledger_rows()),
            "Quest 279 stalled: Claws from the Deep",
        )

    def test_the_ticket_body_says_a_stall_is_no_proof_it_cannot_be_finished(self):
        text = questtickets.body(CLAWS_FROM_THE_DEEP, CLAWS_INFO, ledger_rows(), [], "")
        self.assertIn(questtickets.STALL_SUMMARY, text)
        self.assertIn(questtickets.STALL_REASON_NOTE, text)

    def test_the_quests_page_words_each_row_as_one_questers_attempt(self):
        for row in ledger_rows():
            self.assertEqual(
                v2quests._attempt(row)["reason"], v2quests.STALL_REASON_EXPLAINED
            )

    def test_a_completion_puts_the_ticket_up_for_retirement(self):
        plan = questtickets.plan(
            ledger_rows(ticket=2452), completed={CLAWS_FROM_THE_DEEP}
        )
        self.assertEqual(plan.retire, ((CLAWS_FROM_THE_DEEP, 2452),))
        self.assertEqual(plan.new, ())


if __name__ == "__main__":
    unittest.main()
