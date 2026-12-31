"""The mail walk budget counts mail walks and nothing else (#2136).

Measured on the dev realm: the grounded-walker hearthstone rows are written
with the source `guildwalk:ground`, and the day's walk count read every row
whose source starts `guildwalk:`. Fifty hearthstone rows a day spent the 30 and
the 6 mailbox walks a day many times over, so no gear route ever got a walk
and 330 of 336 routes sat at "the daily limit is spent" while the mailbox
walks themselves numbered none. These tests run the real counting function
against a fake command log.
"""

import asyncio
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import guildroute


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


bridge = _import_bridge()


class _Log:
    """A command log that answers the walk count the way the database would."""

    def __init__(self, rows):
        self.rows = rows  # (kind, source) pairs, all inside the last day
        self.sql = ""
        self.args = ()

    def connect(self):
        log = self

        class Cursor:
            def execute(self, sql, args=()):
                log.sql, log.args = sql, tuple(args)

            def fetchone(self):
                sql = log.sql
                prefix = log.args[0][:-1] if log.args else ""
                mail_only = "kind = 'mail'" in sql or "mail" in log.args[1:]
                n = sum(
                    1
                    for kind, source in log.rows
                    if source.startswith(prefix) and (not mail_only or kind == "mail")
                )
                return {"n": n}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def cursor(self):
                return Cursor()

        return Conn()


class TheWalkBudgetIsNotSpentByHearthstones(unittest.TestCase):
    def count(self, rows):
        log = _Log(rows)
        with mock.patch.object(bridge, "_connect", log.connect):
            return bridge._route_walks_today()

    def test_hearthstone_rows_are_not_mailbox_walks(self):
        hearths = [("hearth", guildroute.GROUND_HEARTH_SOURCE)] * 52
        self.assertEqual(0, self.count(hearths))

    def test_a_mailbox_walk_row_is_counted(self):
        rows = [("mail", "guildwalk:12")] * 3 + [("hearth", "guildwalk:ground")] * 40
        self.assertEqual(3, self.count(rows))

    def test_the_budget_is_not_spent_by_hearths(self):
        spent = guildroute.runs_today(
            [],
            0.0,
            posted=self.count([("hearth", guildroute.GROUND_HEARTH_SOURCE)] * 52),
        )
        plan_budget = max(0, 30 - spent)
        self.assertEqual(30, plan_budget)


class TheWalkBudgetIsNotSpentByLetters(unittest.TestCase):
    """A letter written by a holder that stood at a box on another errand is no
    walk. The guild's shared cloth and herbs go by post as well, and more of
    them in a day than either budget has walks."""

    # Two walks are on record; the letters are more than the 30 walks a day.
    LOG = (
        [("mail", "guildshare")] * 25
        + [("mail", "guildroute:12")] * 15
        + [("mail", "guildwalk:12")] * 2
    )

    def spent(self, rows, starts=()):
        """What `_walk_route_holders` tells the planner is spent."""
        log = _Log(rows)
        seen = []

        def plan(_routes, _walkers, _running, spent, **_kwargs):
            seen.append(spent)
            return guildroute.MailRunPlan()

        me = types.SimpleNamespace(
            _guild_mail_runs={},
            _guild_mail_run_starts=list(starts),
            _mail_walk_unsupported_until=0.0,
        )
        waiting = [types.SimpleNamespace(holder="Ugg")]
        with (
            mock.patch.object(bridge, "_connect", log.connect),
            mock.patch.object(bridge, "_route_walkers", lambda *a, **k: {}),
            mock.patch.object(bridge.guildroute, "plan_mail_runs", plan),
        ):
            asyncio.run(bridge.Bridge._walk_route_holders(me, waiting, [], per_day=30))
        return seen

    def test_letters_spend_no_walk(self):
        self.assertEqual([2], self.spent(self.LOG))

    def test_a_day_of_letters_and_no_walk_leaves_the_budget_whole(self):
        self.assertEqual([0], self.spent(self.LOG[:40]))

    def test_the_walks_on_record_still_spend_it(self):
        self.assertEqual([30], self.spent([("mail", "guildwalk:12")] * 30))

    def test_a_leaders_walk_leaves_no_row_and_is_counted_from_memory(self):
        now = bridge.time.monotonic()
        self.assertEqual([3], self.spent(self.LOG, starts=[now, now, now]))


if __name__ == "__main__":
    unittest.main()
