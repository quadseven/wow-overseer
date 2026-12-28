"""A guild pass gives a member free when its walk has ended (#4486).

Every guild pass leaves alone who stands in a register of claims.GUILD_WALK_SOURCES.
The class trainer pass wrote its register and never took anybody out: an entry stood
for 45 minutes, although most of its walks were over in a minute. The rule asked of
every register here is the one the others already kept: the walk's own ending
releases the member, on every way out.
"""

import ast
import asyncio
import pathlib
import unittest
from unittest import mock

import claims
import classquest
import classtrain
import guildroute
from test_classtrain_crossing import PYMYSQL, bridge

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)
HELPER = "_free_when_ended"
# The two registers that release in another way, and how.
OTHERWISE = {
    "_guild_run_names": "read anew from the realm's active guild runs on each pass",
    "_guild_mail_runs": "a holder whose walk failed stays until its run's time is up, "
    "so that the route is not walked in a loop (_follow_mail_walk)",
    "_raid_ferry_names": "the ferry's own `finally` lets all its members go at once "
    "(_raid_ferry_free; test_raidferry_runner cancels one)",
}


def is_register(node, attr) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == attr


def released_at_the_end(tree, attr) -> bool:
    """Whether a `finally` takes a member out of `self.<attr>`, or the shared helper
    is asked to."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Try):
            for inner in (n for stmt in node.finalbody for n in ast.walk(stmt)):
                if (
                    isinstance(inner, ast.Call)
                    and isinstance(inner.func, ast.Attribute)
                    and inner.func.attr == "pop"
                    and is_register(inner.func.value, attr)
                ):
                    return True
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "attr", "") == HELPER
            and node.args
            and getattr(node.args[0], "value", None) == attr
        ):
            return True
    return False


class EveryRegister(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tree = ast.parse(BRIDGE)

    def test_the_end_of_a_walk_gives_the_member_free(self):
        for label, attr in claims.GUILD_WALK_SOURCES:
            with self.subTest(label):
                self.assertNotEqual(
                    released_at_the_end(self.tree, attr),
                    attr in OTHERWISE,
                    "%s: release it in the walk's own `finally` or through %s, or "
                    "say in OTHERWISE how it is released" % (attr, HELPER),
                )

    def test_a_register_nobody_releases_is_found(self):
        forgets = "self._new[name] = now\nif not row:\n    self._new.pop(name, None)\n"
        self.assertFalse(released_at_the_end(ast.parse(forgets), "_new"))
        ends = "try:\n    walk()\nfinally:\n    self._new.pop(name, None)\n"
        self.assertTrue(released_at_the_end(ast.parse(ends), "_new"))
        self.assertFalse(released_at_the_end(ast.parse(ends), "_other"))
        shared = "self._free_when_ended('_new', name, row, 60.0)"
        self.assertTrue(released_at_the_end(ast.parse(shared), "_new"))


class TheTrainingPass(unittest.TestCase):
    WALK = classtrain.Walk("Uzza", "Oaks", 40, 1, 100, 500)
    CROSS = classtrain.Cross(
        name="Uzza",
        guild="Oaks",
        target_map=0,
        transport="boat",
        command=classquest.cross_command(0),
        source="guildjobs:train-cross:Uzza",
        said="Uzza crosses",
    )

    def setUp(self):
        self.bot = bot = bridge.Bridge.__new__(bridge.Bridge)
        bot._train_walks, bot._job_steps, bot._mail_walk_tasks = {}, {}, set()
        bot._claims = claims.Claims()
        self.busy = []

    def run_walk(self, answers, walk=None, meanwhile=None):
        """Start `walk` and let its row give `answers`, one a read; who was busy at
        each read, and who is once the row has ended."""
        answers = iter(answers)

        def answer(_row_id):
            self.busy.append(self.bot._claims.guild_busy(self.bot))
            if meanwhile:
                meanwhile()
            got = next(answers)
            if isinstance(got, Exception):
                raise got
            return got and {"status": got, "detail": "", "result": ""}

        async def go():
            boat = mock.AsyncMock(return_value=True)
            with (
                mock.patch.object(self.bot, "_claim_boat", boat),
                mock.patch.object(self.bot, "_boat_row_written", mock.AsyncMock()),
            ):
                started = await self.bot._start_train_walk(walk or self.WALK, 1.0)
            self.assertEqual(started, 1)
            await asyncio.gather(*self.bot._mail_walk_tasks, return_exceptions=True)

        with (
            mock.patch.object(bridge, "MAIL_WALK_POLL_SECONDS", 0),
            mock.patch.object(bridge, "_command_answer", answer),
            mock.patch.object(bridge, "_insert_crafter_row", return_value=7),
        ):
            asyncio.run(go())
        return self.bot._claims.guild_busy(self.bot)

    def test_busy_while_the_row_is_under_way_and_free_once_it_has_ended(self):
        for ending in ("error", "applied", "unchanged"):
            for walk in (self.WALK, self.CROSS):
                with self.subTest(ending=ending, walk=type(walk).__name__):
                    self.busy.clear()
                    free = self.run_walk(["pending", "verifying", ending], walk)
                    self.assertEqual(self.busy, [{"Uzza"}] * 3)
                    self.assertEqual(free, set())

    def test_a_row_that_cannot_be_read_gives_the_member_free(self):
        self.assertEqual(self.run_walk([None]), set())
        with self.assertLogs(bridge.log, "ERROR"):
            lost = PYMYSQL.err.MySQLError(2013, "lost")
            self.assertEqual(self.run_walk(["verifying", lost]), set())

    def test_a_later_walk_of_the_member_is_not_ended_with_the_first(self):
        def again():
            self.bot._train_walks["Uzza"] = 99.0

        self.assertEqual(self.run_walk(["error"], meanwhile=again), {"Uzza"})

    def test_a_register_made_anew_meanwhile_is_released_all_the_same(self):
        """Every pass replaces the register with its live entries (live_runs)."""

        def pruned():
            self.bot._train_walks = guildroute.live_runs(
                self.bot._train_walks, 2.0, guildroute.GUILD_STEP_SECONDS
            )

        self.assertEqual(self.run_walk(["error"], meanwhile=pruned), set())


if __name__ == "__main__":
    unittest.main()
