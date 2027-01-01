"""A capped family offers a real finder seat to a levelling guildmate."""

import unittest
import asyncio
import json
import re
import time
import types
from pathlib import Path
from unittest import mock

import familycarry
import guildrun
import campaignqueue
import campaignplan
import jobs
import profloop
import raidrun
from test_campaign_queue import _load
from test_guildrun import (
    HOLY_TALENT,
    PROTECTION_TALENT,
    MAGE,
    PRIEST,
    ROGUE,
    WARRIOR,
    member,
)

ROOT = Path(__file__).resolve().parent.parent


def family():
    return [
        member("Grug", 60, WARRIOR, talent_spells=PROTECTION_TALENT),
        member("Ugga", 60, PRIEST, talent_spells=HOLY_TALENT),
        member("Og", 60, ROGUE),
        member("Grog", 60, MAGE),
        member("Jev", 60, ROGUE),
    ]


class FamilyCarryContract(unittest.TestCase):
    def setUp(self):
        # The finder accepts level 45 into BRD, whose floor is above gray for 60.
        self.doors = guildrun.doors({230: 40, 229: 45, 289: 45})
        self.guest = member("Learner", 47, ROGUE)

    def choose(self, guests=None, **changes):
        facts = dict(
            head="Grug",
            members=family(),
            guildmates=[self.guest] if guests is None else guests,
            doors=self.doors,
            held_order=True,
            empty_quest=True,
            runnable_dungeon=False,
            useful_gathering=False,
            busy=set(),
            resting=set(),
            benched=set(),
            active_runs=set(),
        )
        facts.update(changes)
        return familycarry.choose(**facts)

    def test_four_family_seats_and_one_under_fifty_guildmate(self):
        carry = self.choose()
        self.assertIsNotNone(carry)
        self.assertEqual(5, len(carry.composition.names))
        self.assertIn("Grug", carry.composition.names)
        self.assertIn("Learner", carry.composition.names)
        self.assertEqual(
            4, len(set(carry.composition.names) & {m.name for m in family()})
        )
        self.assertGreater(carry.door.floor, guildrun.gray_cutoff(60))
        self.assertLessEqual(carry.door.finder_floor, self.guest.level)
        self.assertTrue(
            carry.composition.command(carry.door.keyword).startswith("finder-run ")
        )

    def test_no_eligible_guildmate_means_no_carry(self):
        for guests in (
            [],
            [member("Fifty", 50, ROGUE)],
            [member("Offline", 47, ROGUE, online=0)],
            [member("OtherGuild", 47, ROGUE, guild_name="Elsewhere")],
        ):
            with self.subTest(guests=guests):
                self.assertIsNone(self.choose(guests))

    def test_real_family_work_wins_and_missing_seat_refuses(self):
        for changes in (
            dict(empty_quest=False),
            dict(runnable_dungeon=True),
            dict(useful_gathering=True),
            dict(members=family()[:4]),
            dict(active_runs={"Grug"}),
            dict(doors=[]),
        ):
            with self.subTest(changes=changes):
                self.assertIsNone(self.choose(**changes))

    def test_no_gray_or_unenterable_door(self):
        self.assertIsNone(self.choose(doors=guildrun.doors({230: 52, 229: 55})))

    def test_the_first_reason_a_family_was_passed_over_is_named(self):
        def why(**changes):
            facts = dict(head="Grug", members=family(), guildmates=[self.guest])
            facts.update(changes)
            return familycarry.passed_over(**facts)

        away = family()
        away[2] = member("Og", 60, ROGUE, online=0)
        self.assertEqual("Og is offline", why(members=away))
        self.assertEqual("4 of its five members were read", why(members=away[:4]))
        self.assertEqual(
            "Ugga is busy, resting or in another run", why(resting={"Ugga"})
        )
        self.assertIn("no guildmate below level 50", why(guildmates=[]))
        self.assertEqual(
            "no dungeon and seats fit any of its 1 free guildmate(s)", why()
        )

    def test_empty_gathering_hands_the_held_family_to_the_real_carry_driver(self):
        called = []
        ns = _load(
            ["_idle_quest_for"],
            {
                "asyncio": asyncio,
                "campaignplan": campaignplan,
                "campaignqueue": campaignqueue,
                "guildrun": guildrun,
                "jobs": jobs,
                "profloop": profloop,
                "_queue_level_rows": lambda fam: [{"level": 60}] * 5,
                "_fetch_trade_skills": lambda names: {},
                "_fetch_standing_crafts": lambda names: {},
                "_RHYTHM_SPELLS": {},
                "log": types.SimpleNamespace(info=lambda *args: None),
            },
        )

        async def carry(key, fam, held):
            called.append((key, held))

        me = types.SimpleNamespace(_idle_family_carry=carry)
        fam = {"leader": {"name": "Grug"}, "names": [m.name for m in family()]}
        with mock.patch.dict("os.environ", {"GUILD_RUNS": "on"}):
            result = asyncio.run(
                ns["_idle_quest_for"](
                    me,
                    "Grug",
                    fam,
                    "quest",
                    {"current_kind": "quest", "current_target": ""},
                    held_order=True,
                )
            )
            self.assertFalse(result)
            self.assertEqual([("Grug", True)], called)
            asyncio.run(
                ns["_idle_quest_for"](
                    me,
                    "Grug",
                    fam,
                    "quest",
                    {"current_kind": "quest", "current_target": ""},
                    held_order=True,
                    raid_waits=True,
                )
            )
        self.assertEqual(1, len(called), "a family with a raid order takes no carry")

    def test_a_raid_order_anywhere_in_the_queue_keeps_the_family_ready(self):
        dungeon = {"keyword": "scholomance", "status": "queued"}
        raid = {"keyword": "ubrs", "status": "queued"}
        self.assertFalse(familycarry.raid_waits(None))
        self.assertFalse(familycarry.raid_waits([dungeon]))
        self.assertTrue(familycarry.raid_waits([raid]))
        self.assertTrue(familycarry.raid_waits([dungeon, raid]))

    def test_the_idle_pass_says_which_family_has_a_raid_order(self):
        asked = {}

        async def quest_for(key, fam, job, intent, held_order, raid_waits):
            asked[key] = (held_order, raid_waits)
            return False

        async def held(key, fam, leader, pending):
            return key in pending

        ns = _load(
            ["_idle_quest_pass"],
            {
                "asyncio": asyncio,
                "campaignplan": campaignplan,
                "campaignqueue": campaignqueue,
                "familycarry": familycarry,
                "jobs": jobs,
                "_fetch_family_intents": lambda: {
                    n: {"current_kind": "quest", "current_target": ""}
                    for n in ("Grug", "Zug", "Tug")
                },
                "log": types.SimpleNamespace(exception=self.fail),
            },
        )
        me = types.SimpleNamespace(_idle_quest_for=quest_for, _idle_held_state=held)
        fams = {
            k: {"names": [k], "leader": {"name": k, "job": "quest"}}
            for k in ("Grug", "Zug", "Tug")
        }
        pending = {
            "Grug": [{"keyword": "scholomance"}, {"keyword": raidrun.MOLTEN_CORE}],
            "Zug": [{"keyword": "scholomance"}],
        }
        asyncio.run(ns["_idle_quest_pass"](me, pending, fams))
        self.assertEqual(
            {"Grug": (True, True), "Zug": (True, False), "Tug": (False, False)}, asked
        )

    def test_bridge_forms_only_a_real_roster_choice(self):
        writes, said = [], []
        rows = [
            dict(
                name=m.name,
                level=m.level,
                class_id=m.class_id,
                guild_name=m.guild,
                map_id=m.map_id,
                race=m.race,
                health=300,
                online=1,
                talent_spells=PROTECTION_TALENT
                if m.name == "Grug"
                else HOLY_TALENT
                if m.name == "Ugga"
                else None,
            )
            for m in family() + [self.guest]
        ]
        facts = dict(
            rows=rows,
            family={m.name for m in family()},
            busy=set(),
            resting=set(),
            benched=set(),
            in_runs=set(),
            finder_floors={230: 40, 229: 45, 289: 45},
            boss_levels={},
        )
        ns = _load(
            ["_idle_family_carry", "_log_capped", "_unsaid", "_log_changed"],
            {
                "asyncio": asyncio,
                "time": time,
                "_SAID": {},
                "LOG_RESAY_SECONDS": 3600.0,
                "GUILD_ROUTE_NOTE_LINES": 5,
                "guildrun": guildrun,
                "familycarry": familycarry,
                "campaignqueue": campaignqueue,
                "_guild_run_gate": lambda: {"uptime": 99999},
                "_guild_runs_in_flight": lambda: 0,
                "_fetch_guild_run_facts": lambda bounds: facts,
                "_start_family_carry": lambda carry, names: (
                    writes.append((carry, names)) or 7
                ),
                "log": types.SimpleNamespace(
                    info=lambda text, *args: said.append(text % args),
                    debug=lambda *args: None,
                ),
            },
        )
        me = types.SimpleNamespace()
        fam = {"leader": {"name": "Grug"}, "names": [m.name for m in family()]}
        asyncio.run(ns["_idle_family_carry"](me, "Grug", fam, True))
        self.assertEqual(1, len(writes))
        self.assertEqual("Learner", writes[0][0].guest)
        said.clear()
        facts["busy"] = {"Learner"}
        asyncio.run(ns["_idle_family_carry"](me, "Grug", fam, True))
        self.assertEqual(1, len(writes))
        asyncio.run(ns["_idle_family_carry"](me, "Grug", fam, True))
        reasons = [line for line in said if "carries no guildmate" in line]
        self.assertEqual(1, len(reasons), "two passes, one reason, one line")
        self.assertIn("no guildmate below level 50", reasons[0])
        ns["_guild_runs_in_flight"] = lambda: 99
        asyncio.run(ns["_idle_family_carry"](me, "Grug", fam, True))
        self.assertTrue(any("guild runs are under way" in line for line in said))
        ns["_guild_runs_in_flight"] = lambda: 0
        facts["busy"] = set()
        facts["rows"] = rows[:-1]
        asyncio.run(ns["_idle_family_carry"](me, "Grug", fam, True))
        self.assertEqual(1, len(writes), "no guest must write no run or carry job")
        asyncio.run(ns["_idle_family_carry"](me, "Grug", {"names": fam["names"]}, True))
        self.assertEqual(1, len(writes), "a missing family head must not write")

    def test_writer_records_finder_and_jobs_without_touching_the_order(self):
        carry = self.choose()
        self.assertIsNotNone(carry)
        statements = []

        class Cursor:
            lastrowid = 0

            def begin(self):
                statements.append(("BEGIN", ()))

            def commit(self):
                statements.append(("COMMIT", ()))

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def cursor(self):
                return self

            def execute(self, sql, args=()):
                statements.append((sql, args))
                if sql.startswith("INSERT"):
                    self.lastrowid += 1

            def fetchall(self):
                return [
                    {"name": name, "level": 60 if name != "Learner" else 47, "xp": 10}
                    for name in carry.composition.names
                ]

        db = Cursor()
        ns = _load(
            ["_start_family_carry"],
            {
                "_connect": lambda: db,
                "json": json,
                "guildrun": guildrun,
                "familycarry": familycarry,
            },
        )
        ns["_start_family_carry"](carry, [m.name for m in family()])
        kinds = [
            args[1] for sql, args in statements if "INSERT INTO overseer_command" in sql
        ]
        self.assertEqual([familycarry.JOB] * 5 + [carry.command], kinds)
        self.assertFalse(any("overseer_dungeon_queue" in sql for sql, _ in statements))
        self.assertTrue(any("overseer_guild_run" in sql for sql, _ in statements))
        self.assertEqual("BEGIN", statements[0][0])
        self.assertEqual("COMMIT", statements[-1][0])

        sql, args = next(s for s in statements if "INTO overseer_guild_run" in s[0])
        self.assert_the_run_row_fits(sql, args)

    def assert_the_run_row_fits(self, sql, args):
        """Every word of the run row fits its column: the realm's strict mode
        refuses a longer one, and the carry would never start."""
        source = (ROOT / "bridge.py").read_text(encoding="utf-8")
        table = source.split("CREATE TABLE IF NOT EXISTS overseer_guild_run (", 1)[1]
        table = table.split("ENGINE=", 1)[0]
        widths = {
            name: int(size)
            for name, size in re.findall(r'" (\w+) VARCHAR\((\d+)\)', table)
        }
        widths["proposer"] = int(
            re.search(r"ADD COLUMN proposer VARCHAR\((\d+)\)", source).group(1)
        )
        names, values = re.fullmatch(
            r"INSERT INTO overseer_guild_run \((.*)\) VALUES \((.*)\)", sql
        ).groups()
        left = iter(args)
        row = {
            name: next(left) if value == "%s" else value.strip("'")
            for name, value in zip(names.split(", "), values.split(", "), strict=True)
        }
        self.assertEqual([], list(left))
        self.assertEqual(familycarry.CHOSEN_BY, row["dungeon_by"])
        checked = [name for name in row if name in widths]
        self.assertEqual(9, len(checked), checked)
        for name in checked:
            self.assertLessEqual(len(row[name]), widths[name], name)

    def test_finished_run_releases_carry_job_without_rewriting_order(self):
        names = [m.name for m in family()]
        pending = {"Grug": [{"id": 3829, "status": "queued"}]}
        active = {"Learner", "Grug"}
        jobs_written = []

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def cursor(self):
                return self

            def execute(self, sql, args):
                self.sql = sql
                self.args = args

            def fetchone(self):
                return {"n": 0}

        ns = _load(
            ["_finish_family_carry"],
            {
                "_guild_run_members_out": lambda: active,
                "_connect": Cursor,
                "_insert_job": lambda name, job, source: jobs_written.append(
                    (name, job, source)
                ),
                "familycarry": familycarry,
                "jobs": jobs,
            },
        )
        self.assertFalse(ns["_finish_family_carry"](names))
        self.assertEqual([], jobs_written)
        active.clear()
        self.assertTrue(ns["_finish_family_carry"](names))
        self.assertEqual(
            [(name, jobs.DEFAULT, familycarry.SOURCE) for name in names],
            jobs_written,
        )
        self.assertEqual(pending["Grug"], [{"id": 3829, "status": "queued"}])

        # The real queue step waits while a member is lent, then retries the
        # same row after the run ends and its carry job is released.
        row = pending["Grug"][0]
        row.update(keyword="blackrock-depths", runs_wanted=1)
        family_row = {
            "names": names,
            "leader": {"name": "Grug", "job": familycarry.JOB},
        }
        moved = []
        queue_ns = _load(
            ["_campaign_queue_family_once"],
            {
                "asyncio": asyncio,
                "campaignqueue": campaignqueue,
                "_pass_completed": lambda name: True,
                "_PACE_QUESTING": {"Grug": "held order"},
                "_apply_queue_move": lambda move, roster, key, claims: moved.append(
                    (move, roster, key)
                ),
                "log": types.SimpleNamespace(info=lambda *args: None),
            },
        )
        me = types.SimpleNamespace()
        me._claims = types.SimpleNamespace(member_released=lambda names: False)
        me._activity_holds = lambda key: ""

        async def lent_hold(key, fam):
            return bool(active & set(fam["names"]))

        async def no_hold(key, rows, fam):
            return False

        me._family_lent_hold = lent_hold
        me._queue_holds = no_hold
        active.add("Grug")
        asyncio.run(
            queue_ns["_campaign_queue_family_once"](
                me, "Grug", pending["Grug"], {"Grug": family_row}, set()
            )
        )
        self.assertEqual([], moved)
        active.clear()
        asyncio.run(
            queue_ns["_campaign_queue_family_once"](
                me, "Grug", pending["Grug"], {"Grug": family_row}, set()
            )
        )
        self.assertEqual(1, len(moved))
        self.assertEqual(3829, moved[0][0].start)
        self.assertEqual("blackrock-depths", moved[0][0].keyword)
        self.assertIs(pending["Grug"][0], row)

    def test_a_failed_release_does_not_stop_the_pass(self):
        # One family's database error leaves its job for the next cycle, and
        # the families after it are still looked at.
        looked = []

        def finish(names):
            looked.append(names[0])
            if names[0] == "Grug":
                raise RuntimeError("no database")

        logged = []
        ns = _load(
            ["_idle_quest_pass"],
            {
                "asyncio": asyncio,
                "campaignqueue": campaignqueue,
                "familycarry": familycarry,
                "jobs": jobs,
                "_finish_family_carry": finish,
                "log": types.SimpleNamespace(
                    exception=lambda text, *args: logged.append(text % args)
                ),
            },
        )
        fams = {
            key: {"names": [key], "leader": {"name": key, "job": familycarry.JOB}}
            for key in ("Grug", "Jug")
        }
        self.assertFalse(
            asyncio.run(ns["_idle_quest_pass"](types.SimpleNamespace(), {}, fams))
        )
        self.assertEqual(["Grug", "Jug"], looked)
        self.assertEqual(1, len(logged))
        self.assertIn("could not end the guild carry", logged[0])


if __name__ == "__main__":
    unittest.main()
