"""Two-wipe-wave guild run step-down and 6-hour same-wing bar (#2422).

A live five-man guild run that suffers two separate wipe waves (each with at
least three distinct members dying inside the run's map within 120 seconds)
is stepped down as abandoned, counted solely from DB death timestamps and
run id so a bridge restart between waves does not forget the first. After
the step-down, those members do not get the same wing again for 6 hours.
Raids and head-family campaign runs are outside this rule.
"""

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

    import deathloop
    import guildrun
    import guildsocial

NOW = datetime.datetime(2026, 12, 30, 19, 0, 0)
DM_ZONE = 2557
DM_MAP = 429
RUN = 9422
MEMBERS = ("Alder", "Birch", "Cedar", "Elm", "Fern")


def _death(name, *, at=None, age=None, zone=DM_ZONE, map_id=DM_MAP, level=60):
    row = {
        "name": name,
        "zone": zone,
        "map": map_id,
        "level": level,
        "killer": "Mana Remnant",
    }
    if at is not None:
        row["at"] = at
    if age is not None:
        row["age"] = age
    return row


def _wave(names, base_at, step=10, **kwargs):
    return [
        _death(name, at=base_at + i * step, **kwargs) for i, name in enumerate(names)
    ]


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


class _FakeCursor:
    def __init__(self, reads):
        self._reads = list(reads)
        self.writes = []
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=()):
        if sql.lstrip().upper().startswith("SELECT"):
            self._current = self._reads.pop(0) if self._reads else []
            self.rowcount = len(self._current)
        else:
            self.writes.append((sql, params))
            self.rowcount = 1

    def fetchall(self):
        return list(self._current)


class _FakeConn:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return self._cursor


class WipeWaveDetection(unittest.TestCase):
    def setUp(self):
        self.run_of = {name: RUN for name in MEMBERS}

    def test_two_separate_five_member_waves_step_run_down(self):
        rows = _wave(MEMBERS, 1_800_000_000) + _wave(MEMBERS, 1_800_000_420)
        out = deathloop.run_wipe_wave_step_downs(rows, self.run_of)
        self.assertEqual(list(out), [RUN])
        sd = out[RUN]
        self.assertEqual(sd.waves, 2)
        self.assertEqual(sd.deaths, 10)
        self.assertEqual(sd.members, MEMBERS)
        self.assertEqual(sd.zone, DM_ZONE)
        self.assertTrue(sd.reason().startswith("run wipe (run 9422): 2 wipe waves"))

    def test_single_five_member_wipe_does_not_step_down(self):
        rows = _wave(MEMBERS, 1_800_000_000)
        self.assertEqual(deathloop.run_wipe_wave_step_downs(rows, self.run_of), {})

    def test_single_wave_plus_isolated_deaths_does_not_step_down(self):
        rows = [
            _death("Alder", at=1_800_000_000),
            _death("Alder", at=1_800_000_200),
            *_wave(MEMBERS, 1_800_000_500),
            _death("Alder", at=1_800_000_900),
            _death("Birch", at=1_800_000_920),
        ]
        self.assertEqual(deathloop.run_wipe_wave_step_downs(rows, self.run_of), {})

    def test_same_member_dying_three_times_is_not_a_wave(self):
        rows = [
            _death("Alder", at=1_800_000_000),
            _death("Alder", at=1_800_000_030),
            _death("Alder", at=1_800_000_060),
            _death("Alder", at=1_800_000_300),
            _death("Alder", at=1_800_000_330),
            _death("Alder", at=1_800_000_360),
        ]
        self.assertEqual(deathloop.run_wipe_wave_step_downs(rows, self.run_of), {})

    def test_exact_120s_window_and_disjoint_second_wave(self):
        rows = [
            _death("Alder", at=1000),
            _death("Birch", at=1060),
            _death("Cedar", at=1120),
            _death("Elm", at=1241),
            _death("Fern", at=1250),
            _death("Alder", at=1260),
        ]
        out = deathloop.run_wipe_wave_step_downs(rows, self.run_of)
        self.assertEqual(list(out), [RUN])
        self.assertEqual(out[RUN].waves, 2)

    def test_deaths_from_different_runs_never_combine(self):
        run_of = {"Alder": RUN, "Birch": RUN, "Cedar": RUN + 1, "Elm": RUN + 1}
        rows = _wave(("Alder", "Birch", "Cedar", "Elm"), 1000) + _wave(
            ("Alder", "Birch", "Cedar", "Elm"), 1400
        )
        self.assertEqual(deathloop.run_wipe_wave_step_downs(rows, run_of), {})

    def test_falls_back_to_age_when_at_is_absent(self):
        rows = [
            _death("Alder", age=600),
            _death("Birch", age=590),
            _death("Cedar", age=580),
            _death("Alder", age=200),
            _death("Birch", age=190),
            _death("Cedar", age=180),
        ]
        out = deathloop.run_wipe_wave_step_downs(rows, self.run_of)
        self.assertEqual(list(out), [RUN])
        self.assertEqual(out[RUN].waves, 2)


class BridgeWipeWavePassAndScope(unittest.TestCase):
    def _run_row(self, keyword="dire-maul-west-north", map_id=DM_MAP, run_id=RUN):
        members = ",".join(f"{n}:dps:mage:60" for n in MEMBERS)
        return {
            "id": run_id,
            "keyword": keyword,
            "members": members,
            "status": "applied",
            "detail": "",
            "result": json.dumps(
                {"phase": "inside", "map": map_id, "seconds_inside": 1800}
            ),
            "created_age": 1860,
            "command_age": 10,
        }

    def test_restart_safe_pass_ends_run_on_two_waves_from_db_timestamps(self):
        br = _bridge()
        deaths = [
            {
                "id": i + 1,
                "name": name,
                "zone": DM_ZONE,
                "map": DM_MAP,
                "level": 60,
                "killer": "Mana Remnant",
                "age": age,
                "at": 1_800_000_000 - age,
            }
            for i, (name, age) in enumerate(
                [
                    ("Alder", 700),
                    ("Birch", 690),
                    ("Cedar", 680),
                    ("Alder", 200),
                    ("Birch", 190),
                    ("Cedar", 180),
                ]
            )
        ]
        cur = _FakeCursor([[self._run_row()], deaths])
        with mock.patch.object(br, "_connect", return_value=_FakeConn(cur)):
            changed, ended = br._run_wipe_pass()
        self.assertEqual(changed, 1)
        self.assertEqual(ended, list(MEMBERS))
        self.assertEqual(len(cur.writes), 1)
        sql, params = cur.writes[0]
        self.assertIn("outcome = 'abandoned'", sql)
        self.assertTrue(params[0].startswith("run wipe (run 9422): 2 wipe waves"))
        self.assertEqual(params[1], 6)
        self.assertEqual(params[3], RUN)

    def test_raids_are_excluded_from_run_wipe_context(self):
        br = _bridge()
        raid_row = self._run_row(
            keyword="upper-blackrock-spire", map_id=229, run_id=9500
        )
        ctx = br._run_wipe_context([raid_row])
        self.assertEqual(ctx["run_of"], {})
        self.assertEqual(ctx["all_names"], [])


class SixHourSameWingBar(unittest.TestCase):
    def test_wipe_step_down_doors_reads_only_run_wipe_abandons(self):
        members_str = ",".join(f"{n}:dps:mage:60" for n in MEMBERS)
        rows = [
            {
                "keyword": "dire-maul-west-north",
                "members": members_str,
                "outcome": "abandoned",
                "why": "run wipe (run 9422): 2 wipe waves (5 members, 10 deaths); stepping the run down once",
            },
            {
                "keyword": "dire-maul-north",
                "members": members_str,
                "outcome": "cleared",
                "why": "the finder says the dungeon is finished",
            },
            {
                "keyword": "dire-maul-east-east",
                "members": members_str,
                "outcome": "abandoned",
                "why": "tank and healer were not both alive inside",
            },
        ]
        barred = guildrun.wipe_step_down_doors(rows)
        self.assertEqual(
            barred, frozenset((n, "dire-maul-west-north") for n in MEMBERS)
        )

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


class LoneMemberWipeStepDown(unittest.TestCase):
    def setUp(self):
        self.run_of = {name: RUN for name in MEMBERS}

    def test_four_deaths_by_one_member_with_no_boss_steps_run_down(self):
        rows = [
            _death("Fern", age=1800, at=1_800_000_000 - 1800),
            _death("Fern", age=1300, at=1_800_000_000 - 1300),
            _death("Fern", age=800, at=1_800_000_000 - 800),
            _death("Fern", age=300, at=1_800_000_000 - 300),
        ]
        out = deathloop.run_lone_member_step_downs(rows, self.run_of)
        self.assertEqual(list(out), [RUN])
        sd = out[RUN]
        self.assertEqual(sd.lone_member, "Fern")
        self.assertEqual(sd.deaths, 4)
        self.assertEqual(sd.members, ("Fern",))
        self.assertEqual(sd.zone, DM_ZONE)
        self.assertEqual(
            sd.reason(),
            "run wipe (run 9422): Fern died 4 times with no boss down since; "
            "stepping the run down once",
        )

    def test_three_deaths_by_one_member_does_not_step_down(self):
        rows = [
            _death("Fern", age=1200),
            _death("Fern", age=700),
            _death("Fern", age=200),
        ]
        self.assertEqual(deathloop.run_lone_member_step_downs(rows, self.run_of), {})

    def test_boss_kill_resets_lone_member_death_window(self):
        # Two deaths before the last boss (age 1000, 900) and three after
        # (age 500, 300, 100) with last_boss_age=600 -> only 3 since last boss.
        rows = [
            _death("Fern", age=1000),
            _death("Fern", age=900),
            _death("Fern", age=500),
            _death("Fern", age=300),
            _death("Fern", age=100),
        ]
        self.assertEqual(
            deathloop.run_lone_member_step_downs(
                rows, self.run_of, since_age={RUN: 600}
            ),
            {},
        )
        # Adding a fourth death after the boss (age 50) crosses the threshold.
        rows.append(_death("Fern", age=50))
        out = deathloop.run_lone_member_step_downs(
            rows, self.run_of, since_age={RUN: 600}
        )
        self.assertEqual(list(out), [RUN])
        self.assertEqual(out[RUN].deaths, 4)

    def test_bridge_pass_steps_down_lone_member_and_bars_all_five_for_six_hours(self):
        br = _bridge()
        run_row = {
            "id": RUN,
            "keyword": "dire-maul-east-east",
            "members": ",".join(f"{n}:dps:mage:60" for n in MEMBERS),
            "status": "applied",
            "detail": "",
            "result": json.dumps(
                {"phase": "inside", "map": DM_MAP, "seconds_inside": 3600}
            ),
            "created_age": 3660,
            "command_age": 10,
            "last_boss_age": None,
        }
        deaths = [
            {
                "id": i + 1,
                "name": "Fern",
                "zone": DM_ZONE,
                "map": DM_MAP,
                "level": 60,
                "killer": "Phase Lasher",
                "age": age,
                "at": 1_800_000_000 - age,
            }
            for i, age in enumerate((2400, 1800, 1200, 600))
        ]
        cur = _FakeCursor([[run_row], deaths])
        with mock.patch.object(br, "_connect", return_value=_FakeConn(cur)):
            changed, ended = br._run_wipe_pass()
        self.assertEqual(changed, 1)
        self.assertEqual(ended, list(MEMBERS))
        self.assertEqual(len(cur.writes), 1)
        sql, params = cur.writes[0]
        self.assertIn("outcome = 'abandoned'", sql)
        self.assertTrue(
            params[0].startswith(
                "run wipe (run 9422): Fern died 4 times with no boss down since"
            )
        )
        # Same reason prefix feeds the 6-hour same-wing bar for all five members.
        barred = guildrun.wipe_step_down_doors(
            [
                {
                    "keyword": "dire-maul-east-east",
                    "members": run_row["members"],
                    "outcome": "abandoned",
                    "why": params[0],
                }
            ]
        )
        self.assertEqual(barred, frozenset((n, "dire-maul-east-east") for n in MEMBERS))


if __name__ == "__main__":
    unittest.main()
