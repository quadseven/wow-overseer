"""_held_here does not block a later cross-continent quest when an earlier
quest on this map is held off or has every remaining spawn refused for good
(#4431). Names here are invented."""

import unittest

import classquest
import guildjobs
from test_classquest import (
    EASTERN,
    KALIMDOR,
    qrow,
    who,
)

WARLOCK = 9
WARLOCK_SORT = -61
Q_HEARTS = 91476
Q_CABAL = 91803
SPELL_SUCCUBUS = 90712
SPELL_FELHUNTER = 90691


def _book(*, second_pack=False):
    giver_ek = {
        "guid": 1001,
        "entry": 51001,
        "map_id": EASTERN,
        "x": 100.0,
        "y": 100.0,
        "name": "EK Giver",
        "enemy_group": 0,
    }
    giver_kal = {
        "guid": 1002,
        "entry": 51002,
        "map_id": KALIMDOR,
        "x": 200.0,
        "y": 200.0,
        "name": "Kal Giver",
        "enemy_group": 0,
    }
    mob_ek_1 = {
        "guid": 19151,
        "entry": 61001,
        "map_id": EASTERN,
        "x": 500.0,
        "y": 500.0,
        "name": "Hostile Road Target",
        "enemy_group": 0,
    }
    mob_ek_2 = {
        "guid": 19152,
        "entry": 61001,
        "map_id": EASTERN,
        "x": 1500.0,
        "y": 1500.0,
        "name": "Other Road Target",
        "enemy_group": 0,
    }
    mob_kal = {
        "guid": 29151,
        "entry": 61002,
        "map_id": KALIMDOR,
        "x": 300.0,
        "y": 300.0,
        "name": "Kal Target",
        "enemy_group": 0,
    }
    quests = [
        qrow(
            Q_HEARTS,
            "Hearts of the Pure",
            sort=WARLOCK_SORT,
            min_level=20,
            reward=SPELL_SUCCUBUS,
            npc1=61001,
            npc_count1=1,
        ),
        qrow(
            Q_CABAL,
            "Tome of the Cabal",
            sort=WARLOCK_SORT,
            min_level=30,
            reward=SPELL_FELHUNTER,
            npc1=61002,
            npc_count1=1,
        ),
    ]
    givers = [
        {"quest": Q_HEARTS, "role": "start", **giver_ek},
        {"quest": Q_HEARTS, "role": "end", **giver_ek},
        {"quest": Q_CABAL, "role": "start", **giver_kal},
        {"quest": Q_CABAL, "role": "end", **giver_kal},
    ]
    spawns = [mob_ek_1, mob_kal]
    if second_pack:
        spawns.append(mob_ek_2)
    return classquest.build(
        quest_rows=quests,
        giver_rows=givers,
        loot_rows=[],
        spawn_rows=spawns,
    )


def _warlock(name="Zuglock", **kw):
    base = dict(
        class_id=WARLOCK,
        race=5,
        level=60,
        map_id=EASTERN,
        x=100.0,
        y=100.0,
        quest_log={
            Q_HEARTS: classquest.STATUS_INCOMPLETE,
            Q_CABAL: classquest.STATUS_INCOMPLETE,
        },
        free_slots=10,
    )
    base.update(kw)
    return who(name, **base)


def _walk_refusal(name, spawn, reason, age=10, *, permanent=True):
    return guildjobs.Recent(
        name=name,
        action=classquest.ACTION,
        age_minutes=age,
        status="error",
        refusal=reason if permanent else "",
        retryable=not permanent,
        reason=reason,
        spawn=spawn,
        command=f"walk-to-spawn creature:{spawn} max:20000",
    )


class HeldHerePermanentAndHeldOffTests(unittest.TestCase):
    def test_released_quest_does_not_block_later_cross_continent_quest(self):
        book = _book()
        m = _warlock()
        move, _blocked = classquest.next_move(
            book,
            m,
            avoid={Q_HEARTS: ((EASTERN, 500.0, 500.0),)},
            released=frozenset({Q_HEARTS}),
        )
        self.assertIsNotNone(move)
        self.assertEqual(move.kind, classquest.CROSS)
        self.assertEqual(move.quest, Q_CABAL)
        self.assertEqual(move.to_map, KALIMDOR)

    def test_permanent_spawn_refusal_does_not_block_later_cross_quest(self):
        book = _book()
        m = _warlock()
        recent = (
            _walk_refusal(
                m.name,
                19151,
                "the way to the spawn crosses the other side's ground",
                age=30,
            ),
        )
        avoid, off = guildjobs.class_avoid(m, book, recent)
        released = guildjobs.permanent_refused_quests(m, book, recent)
        self.assertIn(Q_HEARTS, released)
        move, _blocked = classquest.next_move(book, m, avoid, off, released=released)
        self.assertIsNotNone(move)
        self.assertEqual(move.kind, classquest.CROSS)
        self.assertEqual(move.quest, Q_CABAL)
        self.assertEqual(move.to_map, KALIMDOR)

    def test_short_spawn_refusal_still_holds_here(self):
        book = _book()
        m = _warlock()
        recent = (
            _walk_refusal(
                m.name,
                19151,
                "stopped getting nearer the spawn",
                age=10,
                permanent=False,
            ),
        )
        avoid, off = guildjobs.class_avoid(m, book, recent)
        released = guildjobs.permanent_refused_quests(m, book, recent)
        self.assertNotIn(Q_HEARTS, released)
        move, blocked = classquest.next_move(book, m, avoid, off, released=released)
        self.assertIsNone(move)
        self.assertTrue(any("does not cross" in b for b in blocked))

    def test_partial_permanent_refusal_still_hunts_untried_pack(self):
        book = _book(second_pack=True)
        m = _warlock()
        recent = (
            _walk_refusal(
                m.name,
                19151,
                "the way to the spawn crosses the other side's ground",
                age=30,
            ),
        )
        avoid, off = guildjobs.class_avoid(m, book, recent)
        released = guildjobs.permanent_refused_quests(m, book, recent)
        self.assertNotIn(Q_HEARTS, released)
        move, _blocked = classquest.next_move(book, m, avoid, off, released=released)
        self.assertIsNotNone(move)
        self.assertEqual(move.kind, classquest.HUNT)
        self.assertEqual(move.quest, Q_HEARTS)
        self.assertEqual(move.spot.guid, 19152)

    def test_group_quest_on_current_map_still_holds_here(self):
        book = _book()
        q1 = book.quests[Q_HEARTS]
        f0 = q1.fields[0]
        high_mob = type(f0)(**{**f0.__dict__, "level": 30, "rank": 1})
        q1_group = type(q1)(
            **{**q1.__dict__, "min_level": 25, "group": 3, "fields": (high_mob,)}
        )
        book = classquest.Book(
            quests={**book.quests, Q_HEARTS: q1_group},
            groups=book.groups,
        )
        m = _warlock(level=30)
        move, blocked = classquest.next_move(book, m)
        self.assertIsNone(move)
        self.assertTrue(any("does not cross" in b for b in blocked))


if __name__ == "__main__":
    unittest.main()
