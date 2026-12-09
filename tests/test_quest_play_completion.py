"""A broken quest ticket closes when the realm proves the quest by play (#3418).

#3418 is the worked case. Its ledger rows are two take refusals ("the quest
giver would not give it: no giver of that quest in reach") and one stall,
written 2026-11-06 to 2026-11-12, before the giver-in-reach rules (#3433,
#3665). Read-only on 2026-12-08, six characters held a naturalize `reset` row
and a character_queststatus_rewarded row for quest 547: Selfie, Divalicious,
Halfdead, Coiffure, Femur and Fancyhair. A reset starts the character at level
1 with nothing and deletes every rewarded quest (mod-overseer
NaturalizeReset), so each reward that is there afterwards was earned by play.

The earlier rule counted every rewarded row (#3527) and was reverted because
the random-bot factory grants rewards at creation (#3529). This rule keeps the
same retirement but counts only a reward that follows a naturalize reset. The
ticket pass still retires only a quest whose broken rows are all one quester's
stall or refusal and whose catalogue row is a one-character quest.
"""

import pathlib
import sys
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import questcatalogue  # noqa: E402
import questledger  # noqa: E402
import questtickets as qt  # noqa: E402

QUEST = 547
TICKET = 3418
STALL = questledger.STALLED
REFUSAL = questledger.format_reason(questledger.BrokenKind.REFUSED_TAKE_NO_GIVER)


class FakeStore:
    """A ledger with one quester's stall or refusal for the quest, and the
    played rewards (reset-backed) that the realm's read answered."""

    def __init__(self, reason=STALL, played=None, completed=()):
        self.rows = [
            {
                "quest": QUEST,
                "guid": 7,
                "character_name": "Quester",
                "state": questledger.BROKEN,
                "reason": reason,
                "ticket": TICKET,
            }
        ]
        self._played = played or {}
        self._completed = list(completed)
        self.asked = []

    def broken(self):
        return self.rows

    def completed(self):
        return self._completed

    def completion(self, quest):
        return (1 if quest in self._completed else 0), None

    def rewarded(self, quests):
        self.asked.append(sorted(quests))
        return {q: n for q, n in self._played.items() if q in quests}

    def ticket(self, quest):
        return TICKET

    def objectives(self, quest):
        return []

    def take(self, quest, ticket):
        pass

    def last_pass(self):
        return None

    def record_pass(self, when):
        pass


def catalogue(group=0):
    return [
        questcatalogue.Quest(
            id=QUEST,
            title="Humbert's Sword",
            level=30,
            min_level=26,
            zone=267,
            zone_name="Hillsbrad Foothills",
            faction="HORDE",
            races=690,
            classes=0,
            follows=0,
            group=group,
        )
    ]


def open_issue(retired):
    github = mock.Mock()
    github.pages.return_value = []
    github.call.return_value = mock.Mock(status=200, json=lambda: {"state": "open"})
    github.comment.side_effect = lambda n, text: retired.append((n, text))
    return github


class PlayedCompletionsRetireTheTicket(unittest.TestCase):
    def run_pass(self, store, cat=None):
        retired = []
        out = qt.run(store, qt.Client(open_issue(retired)), cat or catalogue())
        return out, retired

    def test_a_reset_backed_reward_closes_the_stall_ticket(self):
        out, retired = self.run_pass(FakeStore(played={QUEST: 6}))
        self.assertEqual(out["retired"], 1)
        self.assertEqual([n for n, _t in retired], [TICKET])
        text = retired[0][1]
        self.assertIn("Quest %d was completed by 6 characters." % QUEST, text)
        self.assertIn("reset to level 1", text)
        self.assertIn("earned by play", text)
        self.assertIn("<!-- questtickets: retired quest=%d -->" % QUEST, text)

    def test_a_take_refusal_is_one_quester_attempt_too(self):
        out, retired = self.run_pass(FakeStore(reason=REFUSAL, played={QUEST: 6}))
        self.assertEqual((out["retired"], len(retired)), (1, 1))

    def test_a_reward_with_no_reset_row_does_not_close_it(self):
        out, retired = self.run_pass(FakeStore(played={}))
        self.assertEqual((out["retired"], retired), (0, []))

    def test_a_group_quest_keeps_its_ticket(self):
        out, retired = self.run_pass(FakeStore(played={QUEST: 6}), catalogue(group=5))
        self.assertEqual((out["retired"], retired), (0, []))

    def test_a_world_fact_row_keeps_its_ticket(self):
        out, retired = self.run_pass(
            FakeStore(
                reason=questledger.format_reason(questledger.BrokenKind.SOURCE_MISSING),
                played={QUEST: 6},
            )
        )
        self.assertEqual((out["retired"], retired), (0, []))

    def test_a_quester_completion_skips_the_played_read(self):
        store = FakeStore(played={QUEST: 6}, completed=(QUEST,))
        out, retired = self.run_pass(store)
        self.assertEqual(out["retired"], 1)
        self.assertEqual(store.asked, [])
        self.assertIn("completed by 1 quester", retired[0][1])

    def test_the_sql_reads_only_rewards_after_a_naturalize_reset(self):
        cur = mock.Mock()
        cur.fetchall.return_value = [{"quest": QUEST, "n": 6}]
        found = qt.SqlStore(cur).rewarded({QUEST})
        self.assertEqual(found, {QUEST: 6})
        sql, args = cur.execute.call_args.args
        self.assertIn("character_queststatus_rewarded", sql)
        self.assertIn("overseer_naturalized", sql)
        self.assertIn("n.part = 'reset'", sql)
        self.assertEqual(args, [QUEST])
        self.assertEqual(qt.SqlStore(cur).rewarded(()), {})

    def test_a_missing_naturalize_ledger_reads_as_no_completions(self):
        cur = mock.Mock()
        cur.execute.side_effect = Exception(1146, "table is missing")
        with self.assertLogs("questtickets", "WARNING"):
            self.assertEqual(qt.SqlStore(cur).rewarded({QUEST}), {})

    def test_any_other_read_fault_is_raised_not_read_as_none(self):
        cur = mock.Mock()
        for exc in (Exception(2013, "lost connection"), Exception(1142, "denied")):
            with self.subTest(exc=exc):
                cur.execute.side_effect = exc
                with self.assertRaises(Exception) as caught:
                    qt.SqlStore(cur).rewarded({QUEST})
                self.assertIs(caught.exception, exc)

    def test_the_catalogue_reads_the_suggested_group(self):
        self.assertIn("SuggestedGroupNum", questcatalogue.QUESTS_SQL)
        row = {
            "quest": QUEST,
            "title": "Humbert's Sword",
            "level": 30,
            "min_level": 26,
            "sort": 267,
            "races": 690,
            "classes": 0,
            "follows": 0,
            "time_allowed": 0,
            "grp": 3,
        }
        givers = [
            {"quest": QUEST, "role": "start", "map_id": 0},
            {"quest": QUEST, "role": "end", "map_id": 0},
        ]
        self.assertEqual(questcatalogue.build([row], givers)[0].group, 3)


if __name__ == "__main__":
    unittest.main()
