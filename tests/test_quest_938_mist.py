"""Quest 938 Mist: a follow escort a lone quester drives, read from its world rows.

The world rows (acore_world, as the dev realm has them): QuestLevel 12, MinLevel
7, Teldrassil (QuestSortID 141), no required item or creature/object rows, no
previous quest, SpecialFlags 2 (the exploration-or-event flag), no area trigger,
TimeAllowed 540. Mist (creature 3568, spawn 49625 at 10758.4, 2208.9 on map 1)
gives it; Sentinel Arynia Cloudsbreak (creature 3519, spawn 46907 at 10665.1,
1863.57) ends it. Mist's smart script, on the take of quest 938 (event 19),
follows the taker (action 29) until it stands by creature 3519 (action_param3)
and then credits quest 938 as an event (action_param4 938, action_param5 1).

So the quest is not a scripted event no lone quester drives: the quester takes
it from Mist, walks to Arynia with Mist following, and hands it in. Before
#3955 the questers read SpecialFlags 2 with no area trigger as a scripted event,
never took it, and stored that verdict (the Sylvi ledger row); the Tharn row
is a failed attempt, which the questers drop and retry.
"""

import unittest
from dataclasses import replace

import classquest
import guildlevel
import questers
from test_questers import ended, giver, started
from test_questers_eligibility import NIGHT_ELF, member, row

MIST = 938
TELDRASSIL = 141
KALIMDOR = 1
MIST_SPAWN = (49625, 3568, 10758.4, 2208.9)
ARYNIA_SPAWN = (46907, 3519, 10665.1, 1863.57)
OTHER = 9938


def mist(follow_escort=1, other=False):
    rows = [
        row(
            MIST,
            "Mist",
            TELDRASSIL,
            12,
            7,
            special=2,
            area_trigger=0,
            follow_escort=follow_escort,
        )
    ]
    guid, entry, x, y = MIST_SPAWN
    givers = [giver(MIST, "start", guid, entry, x, y, map_id=KALIMDOR, name="Mist")]
    guid, entry, x, y = ARYNIA_SPAWN
    givers.append(
        giver(
            MIST,
            "end",
            guid,
            entry,
            x,
            y,
            map_id=KALIMDOR,
            name="Sentinel Arynia Cloudsbreak",
        )
    )
    starts, ends = [started(MIST, 3568)], [ended(MIST, 3519)]
    if other:
        # Another quest of the zone whose giver stands beside the quester.
        rows.append(row(OTHER, "Other", TELDRASSIL, 12, 7, npc1=1, npc_count1=1))
        for role in ("start", "end"):
            givers.append(
                giver(OTHER, role, 59938, 9938, 10758.0, 2209.0, map_id=KALIMDOR)
            )
        starts.append(started(OTHER, 9938))
        ends.append(ended(OTHER, 9938))
    return questers.catalogue(rows, givers, [], [], starts, ends)


def quester(status=None, at=MIST_SPAWN, name="Tharn"):
    log = {} if status is None else {MIST: status}
    m = member(name, NIGHT_ELF, 12, TELDRASSIL, quest_log=log)
    return replace(m, x=at[2], y=at[3])


def plan(cat, m, known=frozenset()):
    return questers.plan(cat, m, questers.Clock(), 0.0, known)


class Mist(unittest.TestCase):
    def test_the_event_flag_alone_is_still_a_scripted_event(self):
        self.assertTrue(
            guildlevel.scripted_event_quest({"special": 2, "area_trigger": 0})
        )
        facts = mist(follow_escort=0).facts[MIST]
        self.assertEqual((facts.scripted_event, facts.follow_escort), (True, False))

    def test_a_follow_escort_is_not_a_scripted_event(self):
        facts = mist().facts[MIST]
        self.assertEqual((facts.scripted_event, facts.follow_escort), (False, True))

    def test_the_quest_read_names_the_follow_script(self):
        self.assertIn(") AS follow_escort, ", questers.QUESTS_SQL)
        for part in (
            "s.event_type = 19",
            "s.action_type = 29",
            "s.action_param4 = s.event_param1",
            "s.action_param5 = 1",
            "e.id = s.action_param3",
            "g.id = s.entryorguid",
        ):
            self.assertIn(part, questers.FOLLOW_ESCORTS_SQL)

    def test_it_is_taken_from_mist(self):
        p = plan(mist(), quester())
        self.assertEqual(list(p.broken), [])
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, MIST))
        self.assertEqual(p.move.spot.guid, MIST_SPAWN[0])

    def test_held_it_is_walked_to_arynia_before_any_take(self):
        cat = mist(other=True)
        m = quester(questers.STATUS_INCOMPLETE)
        p = plan(cat, m)
        self.assertEqual(list(p.broken), [])
        self.assertEqual((p.move.kind, p.move.quest), (questers.ESCORT, MIST))
        self.assertEqual(p.move.spot.guid, ARYNIA_SPAWN[0])
        step = questers.step_for(m, p.move, 0, cat.quest(MIST))
        self.assertEqual(step.rows, ())
        self.assertIn("walk-to-spawn creature:%d" % ARYNIA_SPAWN[0], step.walk.command)

    def test_by_arynia_the_walk_writes_nothing_more(self):
        cat = mist()
        m = quester(questers.STATUS_INCOMPLETE, at=ARYNIA_SPAWN)
        p = plan(cat, m)
        self.assertEqual(p.move.kind, questers.ESCORT)
        self.assertIsNone(questers.step_for(m, p.move, 0, cat.quest(MIST)))

    def test_complete_it_is_handed_in_to_arynia(self):
        p = plan(mist(), quester(questers.STATUS_COMPLETE, at=ARYNIA_SPAWN))
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, MIST))
        self.assertEqual(p.move.spot.guid, ARYNIA_SPAWN[0])

    def test_a_failed_one_is_dropped_and_recorded(self):
        p = plan(mist(), quester(questers.STATUS_FAILED))
        self.assertEqual((p.move.kind, p.move.quest), (classquest.ABANDON, MIST))
        self.assertEqual([b.quest for b in p.broken], [MIST])

    def test_the_stored_scripted_event_verdict_is_lifted(self):
        reasons = {
            ("Sylvi", MIST): questers.SCRIPTED_EVENT,
            ("Tharn", MIST): questers.FAILED,
        }
        self.assertEqual(
            questers.lifted_scripted_events(mist(), "Sylvi", reasons), {MIST}
        )
        self.assertEqual(
            questers.lifted_scripted_events(mist(), "Tharn", reasons), frozenset()
        )
        self.assertEqual(
            questers.lifted_scripted_events(mist(follow_escort=0), "Sylvi", reasons),
            frozenset(),
        )

    def test_without_the_follow_script_it_is_never_taken(self):
        p = plan(mist(follow_escort=0), quester())
        self.assertIsNone(p.move)
        self.assertEqual(
            [(b.quest, b.reason, b.held) for b in p.broken],
            [(MIST, questers.SCRIPTED_EVENT, False)],
        )


if __name__ == "__main__":
    unittest.main()
