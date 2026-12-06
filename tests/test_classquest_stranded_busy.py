"""A death knight stranded in its starting zone is not held busy (2026-10-08).

Cave's Brug had no row for two and a half hours although the planner, given the
same facts, gives him a step: the passes that mark a member busy (a gear
hand-over run, a crafter walk, a guild run) name a character that can reach
nobody and hold it for good. The bridge frees such a knight, keeping only the
step it is itself running, and logs the sets that held it. bridge.py is
read as text by the tests, as for the other bridge-only seams.
"""

import pathlib
import unittest

HERE = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")
CLAIMS = (HERE / "claims.py").read_text(encoding="utf-8")


class TheFreedKnight(unittest.TestCase):
    def test_the_pass_subtracts_the_freed_knights_from_busy(self):
        self.assertIn("busy -= self._stranded_knights_freed(members)", BRIDGE)

    def test_the_knight_rule_lives_in_claims(self):
        self.assertIn("DEATH_KNIGHT_START_MAP", CLAIMS)
        self.assertIn("def is_stranded_knight", CLAIMS)
        self.assertIn("def stranded_knights", CLAIMS)
        self.assertIn("self._claims.freed_knights(", BRIDGE)

    def test_only_a_knight_in_its_start_zone_not_on_its_own_step_is_freed(self):
        body = CLAIMS.split("def stranded_knights", 1)[1]
        self.assertIn("classquest.DEATH_KNIGHT", body)
        self.assertIn("classquest.DEATH_KNIGHT_START_MAP", body)
        self.assertIn("m.name not in self._job_steps", body)

    def test_the_sets_that_held_it_are_logged(self):
        import claims

        body = BRIDGE.split("def _stranded_knights_freed", 1)[1].split("\n    def ", 1)[
            0
        ]
        self.assertIn('self._claims.guild_held(self, exclude=("job step",))', body)
        labels = {label for label, _attr in claims.GUILD_WALK_SOURCES}
        for word in ("guild run", "hand-over run", "crafter walk", "post walk"):
            self.assertIn(word, labels)

    def test_a_class_trainer_walk_does_not_hold_the_knight(self):
        # 2026-12-04 (#3666): the hourly trainer walk the module refuses at
        # once held Brug for its 45 minute step window, so the class quest
        # pass met "is already on another guild walk" nearly every time.
        from types import SimpleNamespace

        import claims

        owner = SimpleNamespace(
            _train_walks={"Brug": 1.0},
            _gear_fetch_walks={"Brug": 1.0},
            _post_walks={"Brug": 1.0},
        )
        held = claims.Claims().guild_held(owner, exclude=("job step",))
        self.assertIn("Brug", held["class trainer walk"])
        self.assertIn("Brug", held["gear fetch walk"])
        self.assertIn("Brug", held["post walk"])

    def test_a_trainer_walk_alone_frees_the_stranded_knight(self):
        from types import SimpleNamespace

        import claims
        import classquest

        knight = SimpleNamespace(
            name="Brug",
            online=True,
            class_id=classquest.DEATH_KNIGHT,
            map_id=classquest.DEATH_KNIGHT_START_MAP,
        )
        held = {"class trainer walk": {"Brug": 1.0}, "crafter walk": {}}
        self.assertEqual(claims.stranded_knights([knight], {}, held), {"Brug"})
        self.assertEqual(claims.stranded_knights([knight], {"Brug": 1.0}, held), set())


class TheCampaignDoorRead(unittest.TestCase):
    def test_an_unread_campaign_door_does_not_fail_the_pass(self):
        body = BRIDGE.split("async def _plan_guild_jobs", 1)[1].split(
            "plan = guildjobs.plan(", 1
        )[0]
        guarded = body.split("_guild_campaign_door, cohort", 1)[0]
        self.assertIn("try:", guarded.rsplit("\n", 2)[-2])
        self.assertIn("except pymysql.err.MySQLError:", body)
        self.assertIn("no summoner goes on call this pass", body)


if __name__ == "__main__":
    unittest.main()
