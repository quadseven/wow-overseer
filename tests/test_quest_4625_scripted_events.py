"""The scripted-event quests of #4625: left alone, and a skip writes no hold.

The eight gathered quests, read from the dev realm's world rows on
2026-12-31: all eight set SpecialFlags 2 (the exploration-or-event flag), have
no area trigger row, and name no required creature, item or object, so each is
a scripted event no lone quester drives (`guildlevel.scripted_event_quest`).

Sorted by what completes them, from the world rows read the same day:
  escort (NPC walks its own script; no quester move): 1393, 1560, 2742, 2969,
    3367, 6132. Quest 1393's giver runs timed action list 539100 (waypoint
    path for creature 5391); 2969's runs 795600; 3367 and 6132 start a
    waypoint path (action 53). 1560 and 2742 are creature-script escorts.
  talk/listen (hear an NPC out): 3441 (Kalaran Windblade, creature 8479,
    gossip menu 1321) and 5742 (Tirion Fordring, creature 1855). The module's
    `talk` verb accepts only creature 11956 quests 5929/5930 and creature
    12144 quests 6001/6002, so a lone quester has no move for these either.

Decision: both kinds are left alone (no quester move). A take-time
scripted-event skip is not a durable broken hold (questers.left_alone_holds,
bridge._quester_ledger), while a copy the quester still holds is dropped at
once. An earlier lift was removed: the ledger row stays broken and the giver
check skips again, so there is nothing to free until the ticket's own decision
on its third box.
"""

import unittest

import classquest
import questers
import questledger
from test_questers_bridge import Pass
from test_questers_eligibility import ORC, catalogue, member, row

# (quest id, title, zone, level, min level), world rows read 2026-12-31.
QUESTS = (
    (1393, "Galen's Escape", 8, 38, 30),
    (1560, "Tooga's Quest", 440, 50, 40),
    (2742, "Rin'ji is Trapped!", 47, 47, 42),
    (2969, "Freedom for All Creatures", 357, 47, 38),
    (3367, "Suntara Stones", 51, 46, 40),
    (3441, "Divine Retribution", 51, 48, 40),
    (5742, "Redemption", 139, 56, 52),
    (6132, "Get Me Out of Here!", 405, 39, 34),
)
ESCORT_IDS = (1393, 1560, 2742, 2969, 3367, 6132)
TALK_IDS = (3441, 5742)


def quest_row(qid, title, zone, level, min_level, **extra):
    extra.setdefault("special", 2)
    extra.setdefault("area_trigger", 0)
    return row(qid, title, zone, level, min_level, races=0, **extra)


def world(qids=None):
    rows = [
        quest_row(qid, title, zone, level, min_level)
        for qid, title, zone, level, min_level in QUESTS
        if qids is None or qid in qids
    ]
    return catalogue(rows)


def quester_for(qid, log=None):
    for one, _title, zone, level, _min in QUESTS:
        if one == qid:
            return member("Tharn", ORC, level, zone, quest_log=log or {})
    raise KeyError(qid)


class ScriptedEventsLeftAlone(unittest.TestCase):
    def test_every_row_is_a_scripted_event_with_no_objective(self):
        cat = world()
        for qid, _title, _zone, _level, _min in QUESTS:
            facts = cat.facts[qid]
            self.assertTrue(facts.scripted_event, qid)
            quest = cat.quest(qid)
            self.assertEqual((quest.kills, quest.items), ((), ()), qid)
            self.assertFalse(classquest.unmet(quest), qid)

    def test_the_rows_sort_into_escort_and_talk(self):
        self.assertEqual(
            sorted(ESCORT_IDS + TALK_IDS),
            sorted(qid for qid, *_rest in QUESTS),
        )
        self.assertEqual(len(set(ESCORT_IDS) & set(TALK_IDS)), 0)

    def test_each_one_is_left_alone_and_the_skip_names_the_event(self):
        for qid in ESCORT_IDS + TALK_IDS:
            cat = world([qid])
            p = questers.plan(cat, quester_for(qid), questers.Clock(), 0.0)
            self.assertIsNone(p.move, qid)
            self.assertEqual(
                [(b.quest, b.reason, b.held) for b in p.broken],
                [(qid, questers.SCRIPTED_EVENT, False)],
                qid,
            )

    def test_only_a_scripted_event_skip_is_left_alone(self):
        qid = 3441
        self.assertEqual(questers.left_alone_holds(()), frozenset())
        self.assertEqual(
            questers.left_alone_holds(
                (
                    questers.Broken(
                        "Tharn", qid, "Divine Retribution", questers.SCRIPTED_EVENT
                    ),
                    questers.Broken(
                        "Tharn",
                        1560,
                        "Tooga's Quest",
                        questers.SCRIPTED_EVENT,
                        held=True,
                    ),
                    questers.Broken(
                        "Tharn", 1393, "Galen's Escape", questers.GIVER_MISSING
                    ),
                )
            ),
            {qid},
        )

    def test_a_take_time_skip_writes_no_new_broken_row(self):
        qid = 3441
        run = Pass(
            [quester_for(qid)], cat=world([qid]), ledger={}, ledger_reasons={}
        ).run()
        self.assertEqual(run.started, [])
        self.assertEqual(run.recorded, [])
        self.assertEqual(run.ledger, {})

    def test_a_held_scripted_event_copy_is_dropped_at_once(self):
        qid = 3441
        run = Pass(
            [quester_for(qid, log={qid: questers.STATUS_INCOMPLETE})],
            cat=world([qid]),
            ledger={("Tharn", qid): "broken"},
            ledger_reasons={("Tharn", qid): questers.SCRIPTED_EVENT},
        ).run()
        commands = [row.command for step in run.started for row in step.rows]
        self.assertIn("abandon quest:3441", commands)

    def test_the_verdict_classifies_as_scripted_event(self):
        cat = world()
        for qid in ESCORT_IDS + TALK_IDS:
            self.assertIs(cat.facts[qid].scripted_event, True, qid)
        self.assertIs(
            questledger.classify_reason(questers.SCRIPTED_EVENT),
            questledger.BrokenKind.SCRIPTED_EVENT,
        )


if __name__ == "__main__":
    unittest.main()
