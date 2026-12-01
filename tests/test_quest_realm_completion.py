"""Quests 279, 354, 368, 374 and 385 (#2452, #3021, #3147, #3148, #3166): the
questers can finish them, and their tickets close on the realm's own completions.

What the dev realm's rows showed on 2026-12-01. Every broken ledger row of the
five is one quester's stall (questers.STALLED) or take refusal, written between
2026-10-16 and 2026-11-01, before the stall clocks of #1809 and #3441 and the
giver-in-reach rule of #3433. No quester has finished any of them since, yet
other characters of the realm have: 136, 32, 617, 157 and 5 characters hold
each in character_queststatus_rewarded. The world rows let each be finished: a
kill and an item of one creature (279), three items of one creature each
(354), one item of nine creatures (368), ten items of ten creatures (374) and
two items of seven creatures (385), every one a single-character quest
(SuggestedGroupNum 0).

The ticket pass counted only quester completions (ledger state completed), so
a stall left by an old clock held its ticket open for good. It now counts any
character's reward for a quest the catalogue says one character may do, and
closes the ticket with a comment saying so (questtickets.realm_completions).
The world rows below are shaped as questers.catalogue reads them; coordinates
and creature levels are the realm's.
"""

import unittest
from unittest import mock

import classquest
import questcatalogue
import questers
import questtickets as qt
from test_questers import giver, mirra, quest, spawn, started, ended

STALL = questers.STALLED
REFUSAL = "the quest giver would not give it: no giver of that quest in reach"
REWARDED = {279: 136, 354: 32, 368: 617, 374: 157, 385: 5}
TICKETS = {279: 2452, 354: 3021, 368: 3147, 374: 3148, 385: 3166}
ZONE = 11


def world(qid, rows, kills=(), items=(), drops=(), level=10):
    """One quest, its giver and its objective creatures as the catalogue reads."""
    row = quest(qid, ZONE, level, min_level=1, title="Quest %d" % qid)
    for i, (entry, count) in enumerate(kills, 1):
        row["npc%d" % i], row["npc_count%d" % i] = entry, count
    for i, (item, count) in enumerate(items, 1):
        row["item%d" % i], row["item_count%d" % i] = item, count
    spawns = [spawn(g, e, x, y, level=level) for g, e, x, y in rows]
    return questers.catalogue(
        [row],
        [
            giver(qid, "start", 9000 + qid, 8000 + qid, 0, 0),
            giver(qid, "end", 9000 + qid, 8000 + qid, 0, 0),
        ],
        spawns,
        [{"item": i, "entry": e} for i, e in drops],
        [started(qid, 8000 + qid)],
        [ended(qid, 8000 + qid)],
    )


def holding(qid, log=3, counts=None, items=None):
    return mirra(
        name="Sim",
        level=12,
        zone_id=ZONE,
        x=1.0,
        y=0.0,
        quest_log={qid: log},
        quests_done=frozenset(),
        quest_progress={
            qid: sum((counts or {}).values()) + sum((items or {}).values())
        },
        quest_objectives={qid: dict(counts or {})},
        quest_item_objectives={qid: dict(items or {})},
    )


def hunt_row(cat, member):
    move = questers.plan(cat, member, questers.Clock(), 0.0).move
    step = questers.step_for(member, move, 0, quest=cat.quest(move.quest))
    return move, [r.command for r in step.rows]


class TheQuestersCanFinishThem(unittest.TestCase):
    def test_279_kills_the_murlocs_then_hunts_the_one_that_drops_the_head(self):
        cat = world(
            279,
            [(1, 1024, 5.0, 0.0), (2, 1024, 8.0, 0.0), (3, 1259, 20.0, 0.0)],
            kills=[(1024, 12)],
            items=[(3618, 1)],
            drops=[(3618, 1259)],
        )
        move, rows = hunt_row(cat, holding(279))
        self.assertEqual((move.kind, move.spot.entry), (classquest.HUNT, 1024))
        self.assertEqual(rows, ["hunt-spawn creature:1024 count:12 max:480"])
        move, rows = hunt_row(cat, holding(279, counts={1024: 12}, items={3618: 0}))
        self.assertEqual(move.spot.entry, 1259)
        self.assertEqual(rows, ["hunt-spawn creature:1259 item:3618 count:1 max:480"])

    def test_354_takes_its_three_remains_one_creature_at_a_time(self):
        cat = world(
            354,
            [(1, 1654, 5.0, 0.0), (2, 1655, 9.0, 0.0), (3, 1656, 13.0, 0.0)],
            items=[(2829, 1), (2828, 1), (2830, 1)],
            drops=[(2829, 1654), (2828, 1655), (2830, 1656)],
        )
        seen = []
        held = {2829: 0, 2828: 0, 2830: 0}
        drops = {e: i for i, e in cat.quest(354).drops}
        for _round in range(3):
            move, rows = hunt_row(cat, holding(354, items=dict(held)))
            entry = move.spot.entry
            seen.append(entry)
            self.assertEqual(
                rows,
                [
                    "hunt-spawn creature:%d item:%d count:1 max:480"
                    % (entry, drops[entry])
                ],
            )
            self.assertEqual(held[drops[entry]], 0)
            held[drops[entry]] = 1
        self.assertEqual(sorted(seen), [1654, 1655, 1656])
        done = holding(354, log=questers.STATUS_COMPLETE, items=held)
        self.assertEqual(
            questers.plan(cat, done, questers.Clock(), 0.0).move.kind,
            classquest.TURN_IN,
        )

    def test_368_asks_for_five_scales_from_any_of_its_nine_creatures(self):
        entries = (1543, 1544, 1545, 1767, 1768, 1908, 1909, 1957, 1958)
        cat = world(
            368,
            [(i + 1, e, 5.0 + i, 0.0) for i, e in enumerate(entries)],
            items=[(2859, 5)],
            drops=[(2859, e) for e in entries],
            level=9,
        )
        move, rows = hunt_row(cat, holding(368, items={2859: 4}))
        self.assertIn(move.spot.entry, entries)
        self.assertEqual(
            rows, ["hunt-spawn creature:%d item:2859 count:5 max:480" % move.spot.entry]
        )

    def test_374_asks_for_ten_rings(self):
        entries = (1535, 1537, 1660, 1662, 1664, 1665)
        cat = world(
            374,
            [(i + 1, e, 5.0 + i, 0.0) for i, e in enumerate(entries)],
            items=[(2875, 10)],
            drops=[(2875, e) for e in entries],
            level=7,
        )
        move, rows = hunt_row(cat, holding(374, items={2875: 3}))
        self.assertEqual(
            rows,
            ["hunt-spawn creature:%d item:2875 count:10 max:480" % move.spot.entry],
        )

    def test_385_collects_the_meat_then_the_skins_from_the_same_crocolisks(self):
        entries = (1693, 2089)
        cat = world(
            385,
            [(1, 1693, 5.0, 0.0), (2, 2089, 40.0, 0.0)],
            items=[(2924, 5), (2925, 6)],
            drops=[(i, e) for i in (2924, 2925) for e in entries],
            level=15,
        )
        _m, rows = hunt_row(cat, holding(385, items={2924: 0, 2925: 0}))
        self.assertEqual(rows, ["hunt-spawn creature:1693 item:2924 count:5 max:480"])
        _m, rows = hunt_row(cat, holding(385, items={2924: 5, 2925: 0}))
        self.assertEqual(rows, ["hunt-spawn creature:1693 item:2925 count:6 max:480"])


class FakeStore:
    """A ledger holding one quester's stall or refusal for each quest."""

    def __init__(self, reasons, rewarded):
        self.rows = [
            {
                "quest": q,
                "guid": 7,
                "character_name": "Quester",
                "state": "broken",
                "reason": r,
                "ticket": TICKETS[q],
            }
            for q, r in reasons.items()
        ]
        self._rewarded = rewarded
        self.asked = []

    def broken(self):
        return self.rows

    def completed(self):
        return []

    def completion(self, quest):
        return 0, None

    def rewarded(self, quests):
        self.asked.append(sorted(quests))
        return {q: n for q, n in self._rewarded.items() if q in quests}

    def ticket(self, quest):
        return TICKETS.get(quest)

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
            id=q,
            title="Quest %d" % q,
            level=10,
            min_level=5,
            zone=1,
            zone_name="Z",
            faction="BOTH",
            races=0,
            classes=0,
            follows=0,
            group=group,
        )
        for q in TICKETS
    ]


def open_issue(retired):
    github = mock.Mock()
    github.pages.return_value = []
    github.call.return_value = mock.Mock(status=200, json=lambda: {"state": "open"})
    github.comment.side_effect = lambda n, text: retired.append((n, text))
    return github


class RealmCompletionsRetireTheTickets(unittest.TestCase):
    reasons = {279: STALL, 354: STALL, 368: STALL, 374: REFUSAL, 385: STALL}

    def run_pass(self, store, cat):
        retired = []
        out = qt.run(store, qt.Client(open_issue(retired)), cat)
        return out, retired

    def test_each_of_the_five_tickets_is_closed_with_its_count(self):
        out, retired = self.run_pass(FakeStore(self.reasons, REWARDED), catalogue())
        self.assertEqual(out["retired"], 5)
        self.assertEqual(out["filed"], 0)
        by_ticket = dict(retired)
        for qid, number in TICKETS.items():
            text = by_ticket[number]
            self.assertIn(
                "Quest %d was completed by %d characters." % (qid, REWARDED[qid]), text
            )
            self.assertIn("None of them is a quester", text)

    def test_a_quest_nobody_finished_keeps_its_ticket(self):
        out, retired = self.run_pass(FakeStore(self.reasons, {279: 136}), catalogue())
        self.assertEqual([n for n, _t in retired], [2452])
        self.assertEqual(out["retired"], 1)

    def test_a_group_quest_keeps_its_ticket(self):
        out, retired = self.run_pass(
            FakeStore(self.reasons, REWARDED), catalogue(group=5)
        )
        self.assertEqual((out["retired"], retired), (0, []))

    def test_a_row_that_is_a_fact_about_the_world_keeps_its_ticket(self):
        reasons = {**self.reasons, 354: questers.SOURCE_MISSING}
        out, retired = self.run_pass(FakeStore(reasons, REWARDED), catalogue())
        self.assertNotIn(3021, [n for n, _t in retired])
        self.assertEqual(out["retired"], 4)

    def test_a_quester_completion_is_not_asked_of_the_realm(self):
        store = FakeStore({279: STALL}, REWARDED)
        store.completed = lambda: [279]
        store.completion = lambda quest: (1, None)
        self.run_pass(store, catalogue())
        self.assertEqual(store.asked, [])

    def test_the_sql_store_counts_rewards_by_quest(self):
        cur = mock.Mock()
        cur.fetchall.return_value = [{"quest": 279, "n": 136}, {"quest": 385, "n": 5}]
        found = qt.SqlStore(cur).rewarded({385, 279})
        self.assertEqual(found, {279: 136, 385: 5})
        sql, args = cur.execute.call_args.args
        self.assertIn("character_queststatus_rewarded", sql)
        self.assertEqual(sql.count("%s"), 2)
        self.assertEqual(args, [279, 385])
        self.assertEqual(qt.SqlStore(cur).rewarded(()), {})

    def test_the_catalogue_reads_the_suggested_group(self):
        self.assertIn("SuggestedGroupNum", questcatalogue.QUESTS_SQL)
        self.assertEqual(catalogue(group=3)[0].group, 3)


if __name__ == "__main__":
    unittest.main()
