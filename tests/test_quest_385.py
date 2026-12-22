"""Crocolisk Hunting (#3166) must have room for both drops and prove a fresh hand-in."""

import sqlite3
import unittest
from pathlib import Path

import questers
from ephemeral.miniyaml import loads
from test_questers import mirra

DECREE = (
    Path(__file__).resolve().parents[1] / "data/decrees/quest-385-at-quest-level.yaml"
)


class CrocoliskHunting(unittest.TestCase):
    def setUp(self):
        decree = loads(DECREE.read_text())
        self.cast = decree["cast"][0]
        self.checks = [o["sql"] for o in decree["observe"] if o["role"] == "check"]

    def test_two_objective_stacks_leave_the_quester_above_the_sale_floor(self):
        slots = self.cast["set"]["free_backpack_slots"]
        for stacks in (1, 2):
            with self.subTest(stacks=stacks):
                self.assertFalse(questers.needs_sale(mirra(free_slots=slots - stacks)))

    def test_only_a_fresh_hand_in_with_a_clear_ledger_passes(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            ATTACH DATABASE ':memory:' AS acore_characters;
            CREATE TABLE acore_characters.overseer_quest_ledger
                (guid, quest, state, finished, reason);
            CREATE TABLE character_queststatus_rewarded (guid, quest);
            CREATE TABLE character_queststatus (guid, quest, itemcount1, itemcount2);
            INSERT INTO overseer_quest_ledger VALUES (7, 385, 'completed', 9, '');
            INSERT INTO character_queststatus VALUES (7, 385, 5, 5);
        """)
        params = {self.cast["who"]: 7, "t0": 10}

        def results():
            return [db.execute(sql, params).fetchone()[0] for sql in self.checks]

        self.assertEqual(results(), [1, 0, 0, 0])
        db.execute("UPDATE character_queststatus SET itemcount2 = 6")
        self.assertEqual(results(), [1, 1, 0, 0])
        db.execute("DELETE FROM character_queststatus")
        db.execute("INSERT INTO character_queststatus_rewarded VALUES (7, 385)")
        self.assertEqual(results(), [1, 1, 1, 0])
        db.execute("UPDATE overseer_quest_ledger SET finished = 11, reason = 'stalled'")
        self.assertEqual(results(), [1, 1, 1, 0])
        db.execute("UPDATE overseer_quest_ledger SET reason = ''")
        self.assertEqual(results(), [1, 1, 1, 1])
