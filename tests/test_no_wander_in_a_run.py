"""A follower gets no travel strategy during a dungeon run (#4500).

Three followers kept an aim of their own from a town errand. The life pass read
the aim, not the run, and gave them `new rpg` inside the dungeon. One walked
off alone, died, and the run ended with four of five. The names are invented;
the shape is the ticket's: two followers with an aim at a point, one with
`banker`, one with none.
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

import dungeonpath
import goals
from _stub_modules import PYMYSQL, fresh_import

LEAD = "Morwick"
AIMED = ("Gorrk", "Mirra", "Tolly")
IDLE = "Wenna"
FAMILY = [LEAD, *AIMED, IDLE]
RUN = "dungeon:blackrock-depths"
DUNGEON_MAP = 230  # Blackrock Depths, Map.dbc
WORLD_MAP = 0  # Eastern Kingdoms
WANDER = "nc +new rpg"
NO_WANDER = "nc -new rpg"


class TheRule(unittest.TestCase):
    def test_a_follower_loses_the_wander_whatever_else_is_true_of_it(self):
        for aimed in (False, True):
            for travelling in (False, True):
                for in_town in (False, True):
                    for campaign in (False, True):
                        with self.subTest(
                            aimed=aimed,
                            travelling=travelling,
                            in_town=in_town,
                            campaign=campaign,
                        ):
                            got = goals.life_strategies(
                                leads=False,
                                dungeon_run=True,
                                aimed=aimed,
                                travelling=travelling,
                                in_town=in_town,
                                campaign=campaign,
                            )
                            self.assertNotIn(WANDER, got)
                            self.assertEqual(got[:2], [NO_WANDER, "nc +follow"])
                            self.assertIn(goals.RETREAT_STRATEGY, got)

    def test_the_leaders_set_is_what_it_was(self):
        for travelling in (False, True):
            for campaign in (False, True):
                with self.subTest(travelling=travelling, campaign=campaign):
                    kw = dict(leads=True, travelling=travelling, campaign=campaign)
                    self.assertEqual(
                        goals.life_strategies(dungeon_run=True, **kw),
                        goals.life_strategies(**kw),
                    )

    def test_outside_a_run_an_aimed_follower_still_travels(self):
        self.assertIn(WANDER, goals.life_strategies(leads=False, aimed=True))


class TheLifePass(unittest.TestCase):
    """The real pass with its reads stubbed, and the rows it wrote."""

    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def run_pass(self, jobs, maps):
        written = {name: [] for name in FAMILY}
        with mock.patch.multiple(
            self.bridge,
            _bot_held_names=list,
            _head_now=lambda: LEAD,
            _aimed_names=lambda: set(AIMED),
            _travelling_names=lambda: set(AIMED),
            _standing_jobs=lambda: dict(jobs),
            _roster_leads=lambda: {LEAD},
            _death_avoid_memos=dict,
            _member_zones=lambda names: {},
            _fetch_live_maps=lambda names: maps,
            _insert_command=lambda row: written[row.target_name].append(row.command),
        ):
            self.bridge._give_them_a_life(FAMILY)
        return written

    def everybody_on(self, value):
        return dict.fromkeys(FAMILY, value)

    def test_the_map_is_a_dungeon_the_bridge_knows(self):
        self.assertIn(DUNGEON_MAP, dungeonpath.PORTAL_MAPS.values())

    def test_inside_a_run_no_follower_is_sent_travelling(self):
        got = self.run_pass(self.everybody_on(RUN), self.everybody_on(DUNGEON_MAP))
        for name in (*AIMED, IDLE):
            with self.subTest(name):
                self.assertNotIn(WANDER, got[name])
                self.assertIn(NO_WANDER, got[name])

    def test_the_job_alone_is_enough_before_the_door(self):
        for maps in (self.everybody_on(WORLD_MAP), {}, None):
            with self.subTest(maps=maps):
                got = self.run_pass(self.everybody_on(RUN), maps)
                for name in AIMED:
                    self.assertNotIn(WANDER, got[name])

    def test_the_leaders_job_speaks_for_a_member_whose_own_row_lags(self):
        jobs = dict(self.everybody_on("town run"), **{LEAD: RUN})
        got = self.run_pass(jobs, self.everybody_on(WORLD_MAP))
        for name in AIMED:
            self.assertNotIn(WANDER, got[name])

    def test_the_map_alone_is_enough_when_the_job_reads_something_else(self):
        maps = dict(self.everybody_on(WORLD_MAP), Gorrk=DUNGEON_MAP)
        got = self.run_pass(self.everybody_on("town run"), maps)
        self.assertNotIn(WANDER, got["Gorrk"])
        # The two on open ground keep the strategy their aim needs.
        self.assertIn(WANDER, got["Mirra"])
        self.assertIn(WANDER, got["Tolly"])

    def test_between_runs_an_aimed_follower_travels_as_before(self):
        got = self.run_pass(self.everybody_on("quest"), self.everybody_on(WORLD_MAP))
        for name in AIMED:
            self.assertIn(WANDER, got[name])
        self.assertNotIn(WANDER, got[IDLE])


if __name__ == "__main__":
    unittest.main()
