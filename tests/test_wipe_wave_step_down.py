"""A guild run that wipes is ended by the realm, and a lost one bars its wing.

A pass of the bridge once wrote "ended, abandoned" for a live five-man run
after two wipes and told the realm nothing (#2422). The group stayed inside and
often cleared the dungeon, which stood as a failure, and the death step sent
the tank home by hearthstone because its run looked over. The book follows the
realm's own end; the 6-hour bar on the same wing is read off that end.
"""

import asyncio
import datetime
import json
import pathlib
import sys
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import, stub_modules

with stub_modules(pymysql=PYMYSQL):
    HERE = pathlib.Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(HERE))

    import guildrun
    import guildsocial

NOW = datetime.datetime(2026, 12, 30, 19, 0, 0)
DM_ZONE = 2557
DM_MAP = 429
RUN = 9422
MEMBERS = ("Alder", "Birch", "Cedar", "Elm", "Fern")
PARTY = ",".join(f"{n}:dps:mage:60" for n in MEMBERS)

_BRIDGE = None


def _bridge():
    global _BRIDGE
    if _BRIDGE is None:
        stub = types.ModuleType("discord")

        class Client:
            def __init__(self, *args, **kwargs):
                pass

        stub.Client = Client
        _BRIDGE = fresh_import("bridge", discord=stub, pymysql=PYMYSQL)
    return _BRIDGE


def _run_row(status, **result):
    """An open guild run with what the realm says of it."""
    return {
        "id": RUN,
        "guild": "Oak",
        "keyword": "dire-maul-north",
        "members": PARTY,
        "status": status,
        "detail": "",
        "result": json.dumps(dict({"map": DM_MAP, "seconds_inside": 3600}, **result)),
        "created_at": NOW,
        "created_age": 3660,
        "command_age": 10,
        "last_boss_age": None,
        "stale": 0,
        "stuck": 0,
        "bosses_done": 0,
        "bosses_total": 6,
    }


def _wipes(count):
    """`count` wipes of all five, ten minutes apart, the last a minute ago."""
    return [
        {
            "id": wave * 10 + i,
            "name": name,
            "zone": DM_ZONE,
            "map": DM_MAP,
            "level": 60,
            "killer": "Gordok Brute",
            "age": 60 + wave * 600 + i,
            "at": 1_800_000_000 - 60 - wave * 600 - i,
        }
        for wave in range(count)
        for i, name in enumerate(MEMBERS)
    ]


class _Realm:
    """Connection and cursor in one: answers by table, keeps the writes."""

    rowcount = 1

    def __init__(self, run, deaths=()):
        self.run, self.deaths, self.writes, self.rows = run, list(deaths), [], []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        self.rows = []
        if not sql.lstrip().upper().startswith("SELECT"):
            self.writes.append((sql, tuple(params)))
        elif "FROM overseer_death" in sql:
            self.rows = [dict(d) for d in self.deaths]
        elif "FROM overseer_guild_run r" in sql:
            self.rows = [dict(self.run)]

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class TheRealmEndsTheRun(unittest.TestCase):
    def cycle(self, run, deaths=()):
        """One cycle of the guild run loop over `run`; the writes to its row."""
        br = _bridge()
        realm = _Realm(run, deaths)
        ready = asyncio.Event()
        ready.set()
        closed = iter((False, True))

        async def done(*_args, **_kwargs):
            return None

        bot = types.SimpleNamespace(
            wait_until_ready=done,
            is_closed=lambda: next(closed),
            _guild_run_recovered=ready,
            _dark_iron_legacy_pass=done,
            _run_wipe_escape=done,
            _guild_run_names=set(),
        )
        quiet = {
            "_active_guild_run_names": lambda: list(MEMBERS),
            "_hearth_stranded_guild_members": lambda: 0,
            "_restore_set_swaps": lambda names: 0,
            "_log_guild_carry_xp": lambda cur, row: None,
        }
        with (
            mock.patch.object(br, "_connect", return_value=realm),
            mock.patch.multiple(br, **quiet),
            mock.patch.object(br.guildrun, "enabled", return_value=False),
            mock.patch.object(br.asyncio, "sleep", done),
            self.assertNoLogs(br.log, "ERROR"),
        ):
            asyncio.run(br.Bridge._guild_run_loop(bot))
        return [w for w in realm.writes if "UPDATE overseer_guild_run" in w[0]]

    def test_a_run_still_inside_after_three_wipes_stays_open(self):
        run = _run_row("verifying", phase="inside", deaths=15, bosses_done=3)
        writes = self.cycle(run, _wipes(3))
        self.assertEqual(len(writes), 1)
        self.assertIn("state = 'inside'", writes[0][0])
        self.assertNotIn("'ended'", writes[0][0])

    def test_a_run_cleared_after_three_wipes_counts_as_cleared(self):
        run = _run_row(
            "applied", phase="done", outcome="cleared", deaths=15, bosses_done=6
        )
        writes = self.cycle(run, _wipes(3))
        self.assertEqual(len(writes), 1)
        self.assertIn("state = 'ended'", writes[0][0])
        self.assertEqual(writes[0][1][0], "cleared")


class SixHourSameWingBar(unittest.TestCase):
    def barred(self, outcome, deaths, why=""):
        row = {
            "keyword": "dire-maul-north",
            "members": PARTY,
            "outcome": outcome,
            "why": why,
            "deaths": deaths,
        }
        return guildrun.wipe_step_down_doors([row])

    def test_a_run_lost_at_two_deaths_a_seat_bars_its_five_from_the_wing(self):
        five = frozenset((n, "dire-maul-north") for n in MEMBERS)
        for outcome in ("wiped", "abandoned", "timed out", "stalled"):
            with self.subTest(outcome):
                self.assertEqual(self.barred(outcome, 10), five)
                self.assertEqual(self.barred(outcome, 9), frozenset())

    def test_a_cleared_run_bars_nobody_however_many_died(self):
        self.assertEqual(self.barred("cleared", 35), frozenset())

    def test_a_run_that_never_went_in_bars_nobody(self):
        self.assertEqual(self.barred("refused", 12), frozenset())
        self.assertEqual(self.barred("lost", 12), frozenset())

    def test_the_planner_reads_the_deaths_the_bar_needs(self):
        source = (HERE / "bridge.py").read_text(encoding="utf-8")
        before = source[: source.index("guildrun.wipe_step_down_doors(recent_ended)")]
        read = before[before.rindex("SELECT keyword, members") :]
        self.assertIn("deaths", read[: read.index("FROM")])

    def _mate(self, name, class_id, tree, *, keys=()):
        member = guildrun.Member(
            name=name,
            guild="Oak",
            class_id=class_id,
            level=60,
            tree=tree,
            race=2,
            has_shield=(class_id == 1),
            keys=frozenset(keys),
        )
        return guildsocial.Mate(
            member=member,
            x=0.0,
            y=0.0,
        )

    def test_barred_member_cannot_ask_answer_or_form_same_wing_but_can_run_other_wing(
        self,
    ):
        doors = [
            d
            for d in guildrun.doors()
            if d.keyword in ("dire-maul-west-north", "dire-maul-north")
        ]
        # Crescent Key (18249) lets both wings open.
        mates = [
            self._mate("Alder", 1, "Protection", keys=(18249,)),
            self._mate("Birch", 5, "Holy"),
            self._mate("Cedar", 8, "Frost"),
            self._mate("Elm", 9, "Destruction"),
            self._mate("Fern", 8, "Frost"),
            self._mate("Gorse", 8, "Frost"),
        ]
        needs = {
            m.name: [
                guildsocial.Need(
                    m.name,
                    "dire-maul-west-north",
                    "Elder Magus Pendant",
                    18397,
                    gain=10.0,
                ),
                guildsocial.Need(
                    m.name,
                    "dire-maul-north",
                    "Tribute Cloak",
                    18510,
                    gain=8.0,
                ),
            ]
            for m in mates
        }
        barred = frozenset((n, "dire-maul-west-north") for n in MEMBERS)

        # 1. Asking: barred members skip dire-maul-west-north and ask dire-maul-north.
        out = guildsocial.plan_pass(
            mates[:5],
            {},
            [],
            [],
            needs,
            doors,
            {},
            NOW,
            room=2,
            can_form=True,
            wipe_barred_doors=barred,
        )
        self.assertTrue(out.posts)
        self.assertTrue(all(p.target == "dire-maul-north" for p in out.posts))

        # 2. Answering: an open dire-maul-west-north ask by unbarred Gorse is NOT
        # answered by any of the 5 barred members.
        west_ask = guildsocial.Ask(
            id=1,
            guild="Oak",
            asker="Gorse",
            kind=guildsocial.KIND_DUNGEON,
            target="dire-maul-west-north",
            target_label="Dire Maul West",
            roles_needed="tank,healer,dps,dps",
            reason="upgrade",
            said="DM West?",
            created_at=NOW - datetime.timedelta(minutes=1),
            expires_at=NOW + datetime.timedelta(minutes=9),
            state=guildsocial.OPEN,
        )
        out2 = guildsocial.plan_pass(
            mates,
            {},
            [west_ask],
            [],
            needs,
            doors,
            {},
            NOW,
            room=2,
            can_form=True,
            wipe_barred_doors=barred,
        )
        self.assertEqual(out2.replies, ())

        # 3. Forming: even if barred members already said YES before the step-down,
        # the dire-maul-west-north ask does NOT form with them.
        prior_yeses = [
            guildsocial.Answer(
                10, 1, "Alder", "tank", guildsocial.NEED, "in", guildsocial.YES
            ),
            guildsocial.Answer(
                11, 1, "Birch", "healer", guildsocial.NEED, "in", guildsocial.YES
            ),
            guildsocial.Answer(
                12, 1, "Cedar", "dps", guildsocial.NEED, "in", guildsocial.YES
            ),
            guildsocial.Answer(
                13, 1, "Elm", "dps", guildsocial.NEED, "in", guildsocial.YES
            ),
        ]
        out3 = guildsocial.plan_pass(
            mates,
            {},
            [west_ask],
            prior_yeses,
            needs,
            doors,
            {},
            NOW,
            room=2,
            can_form=True,
            wipe_barred_doors=barred,
        )
        self.assertIsNone(out3.form)


if __name__ == "__main__":
    unittest.main()
