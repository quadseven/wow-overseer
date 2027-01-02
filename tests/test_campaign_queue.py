"""A per-family dungeon campaign queue: run A N times, then B M times (#209).

The operator's order this exists for: "Horde family (Zug's): Ragefire Chasm 50
times, then Wailing Caverns 50 times". Every test here runs on fake rows; none
touches a database.
"""

import ast
import asyncio
import dataclasses
import os
import pathlib
import types
import unittest
from unittest import mock

from test_decree_order import FakeConn, FakeCursor

import campaignqueue  # noqa: E402
import claims  # noqa: E402
import core  # noqa: E402
import council  # noqa: E402
import crossing  # noqa: E402
import decree  # noqa: E402
import jobs  # noqa: E402
import map_server  # noqa: E402
import mcorder  # noqa: E402
import orderrecord  # noqa: E402
import passwatch  # noqa: E402
import profloop  # noqa: E402
import raidrun  # noqa: E402
import spirerun  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent.parent
BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")
_BRIDGE_FUNCTIONS = {}
for _node in ast.walk(ast.parse(BRIDGE)):
    if isinstance(_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        _BRIDGE_FUNCTIONS.setdefault(_node.name, _node)
SERVER = (HERE / "map_server.py").read_text(encoding="utf-8")

ORDER = "Ragefire Chasm 50 times, then Wailing Caverns 50 times"

# The Horde five as wow-dev's roster had them on 2026-09-22: levels 16 to 20,
# on Kalimdor (map 1), Zug leading. Races: 2 orc, 6 tauren, 8 troll.
HORDE = (
    ("Zug", 20, 2),
    ("Oz", 19, 8),
    ("Uzza", 17, 8),
    ("Zork", 16, 6),
    ("Zrog", 17, 2),
)
ALLIANCE = (
    ("Grug", 60, 1),
    ("Ugga", 60, 1),
    ("Og", 60, 1),
    ("Bork", 60, 7),
    ("Grog", 60, 3),
)

# A second Horde five on Kalimdor, levels 16 to 19, Thrak leading.
THRAK = (
    ("Thrak", 18, 2),
    ("Drog", 17, 8),
    ("Korg", 16, 6),
    ("Mug", 19, 2),
    ("Rok", 17, 8),
)


def level_rows(family=HORDE, map_id=1):
    return [
        {"name": n, "level": lvl, "race": race, "map_id": map_id, "lead": int(i == 0)}
        for i, (n, lvl, race) in enumerate(family)
    ]


def thrak_level_rows():
    return level_rows(THRAK, 1)


def roster_rows():
    """Both families, enabled, questing, with the columns the Decree reads."""
    rows = []
    for fam, members, map_id in (("Grug", ALLIANCE, 0), ("Zug", HORDE, 1)):
        for i, (name, lvl, race) in enumerate(members):
            rows.append(
                {
                    "name": name,
                    "enabled": 1,
                    "lead": int(i == 0),
                    "family": fam,
                    "job": "quest",
                    "drive_quest": 0,
                    "travel_npc": "",
                    "learn_skill": 0,
                    "dungeon_runs_wanted": 25,
                    "dungeon_runs_done": 0,
                    "level": lvl,
                    "race": race,
                    "map_id": map_id,
                }
            )
    return rows


# --- reading the operator's order ---------------------------------------------


class TheOperatorsOrderIsRead(unittest.TestCase):
    def test_the_horde_order_becomes_two_entries(self):
        entries, refusal = campaignqueue.parse_entries(ORDER)
        self.assertEqual("", refusal)
        self.assertEqual(
            (
                campaignqueue.Entry("ragefire", 50),
                campaignqueue.Entry("wailing", 50),
            ),
            entries,
        )

    def test_the_short_form_reads_the_same(self):
        entries, _ = campaignqueue.parse_entries("ragefire 50, wailing x50")
        self.assertEqual(["ragefire", "wailing"], [e.keyword for e in entries])

    def test_a_part_with_no_number_is_refused(self):
        entries, refusal = campaignqueue.parse_entries("ragefire, then wailing 50")
        self.assertEqual((), entries)
        self.assertIn("exactly one number", refusal)

    def test_an_unknown_dungeon_is_refused_naming_the_doors(self):
        entries, refusal = campaignqueue.parse_entries("onyxia 5")
        self.assertEqual((), entries)
        self.assertIn("not a dungeon the overseer has a door for", refusal)
        self.assertIn("ragefire", refusal)

    def test_a_long_run_of_digits_is_read_in_linear_time(self):
        """CodeQL flagged the first reader as polynomial on repeated digits."""
        _, refusal = campaignqueue.parse_entries("ragefire " + "9" * 390)
        self.assertIn("exactly one number", refusal)
        _, refusal = campaignqueue.parse_entries("9" * 5000)
        self.assertIn("at most 400", refusal)

    def test_a_count_past_the_column_is_refused(self):
        _, refusal = campaignqueue.parse_entries("ragefire 70000")
        self.assertIn("65535", refusal)

    def test_the_discord_form_is_a_queue_directive(self):
        said = core.parse_directive("queue Zug: " + ORDER, "7", {"7"}, dedicated=True)
        self.assertEqual(
            [core.QueueDirective(family="Zug", text=ORDER, source="discord:7")], said
        )

    def test_a_combined_order_names_two_families(self):
        for text in (
            "queue Zug and Thrak: ragefire 5",
            "queue Zug + Thrak: ragefire 5",
        ):
            order = campaignqueue.parse_order(text)
            self.assertEqual(
                ("Zug", "Thrak", "ragefire 5"),
                (order.family, order.partner, order.text),
                text,
            )
        self.assertEqual("", campaignqueue.parse_order("queue Zug: ragefire 5").partner)

    def test_the_discord_form_carries_the_partner_family(self):
        said = core.parse_directive(
            "queue Zug and Thrak: ragefire 5", "7", {"7"}, dedicated=True
        )
        self.assertEqual(
            [
                core.QueueDirective(
                    family="Zug", text="ragefire 5", source="discord:7", partner="Thrak"
                )
            ],
            said,
        )

    def test_clear_is_read_as_clear(self):
        self.assertTrue(campaignqueue.parse_order("queue Zug: clear").clear)
        self.assertFalse(campaignqueue.parse_order("queue Zug: ragefire 5").clear)

    def test_a_sentence_that_mentions_a_dungeon_is_not_an_order(self):
        self.assertIsNone(campaignqueue.parse_order("they loved ragefire 50 times"))


# --- which doors a family may be queued through -------------------------------


class EveryEntryIsCheckedBeforeAnythingIsWritten(unittest.TestCase):
    def refused(self, text, family=HORDE, map_id=1):
        entries, refusal = campaignqueue.parse_entries(text)
        self.assertEqual("", refusal)
        plan = campaignqueue.plan("Zug", entries, level_rows(family, map_id))
        self.assertEqual((), plan.entries, "a refused queue carried entries")
        return plan.refusal

    def test_the_horde_order_is_accepted(self):
        entries, _ = campaignqueue.parse_entries(ORDER)
        plan = campaignqueue.plan("Zug", entries, level_rows())
        self.assertEqual("", plan.refusal)
        self.assertEqual(entries, plan.entries)
        self.assertIn("Ragefire Chasm 50, then Wailing Caverns 50", plan.says)

    def test_an_unknown_keyword_is_refused(self):
        plan = campaignqueue.plan(
            "Zug", (campaignqueue.Entry("maraudon", 5),), level_rows()
        )
        self.assertIn("no dungeon portal answers", plan.refusal)
        self.assertEqual((), plan.entries)

    def test_the_other_factions_capital_is_refused(self):
        self.assertIn("other faction's capital", self.refused("stockades 5"))

    def test_ragefire_is_refused_to_the_alliance(self):
        self.assertIn(
            "other faction's capital", self.refused("ragefire 5", ALLIANCE, 1)
        )

    def test_another_continent_is_refused(self):
        self.assertIn("Eastern Kingdoms", self.refused("deadmines 5"))

    def test_a_withheld_door_is_refused(self):
        self.assertIn("withheld", self.refused("stratholme live 5"))

    def test_a_door_above_the_weakest_member_is_refused(self):
        self.assertIn("Zork is level 16", self.refused("scholomance 5"))

    def test_one_bad_entry_refuses_the_whole_queue(self):
        self.assertIn("The Stockade", self.refused("ragefire 50, stockades 5"))


class TheBoxDoorsAreKnown(unittest.TestCase):
    """quadseven/mod-overseer#577 added ten box-trigger doors, Ragefire first."""

    def test_every_new_keyword_is_a_portal_and_has_a_map(self):
        import dungeonpath

        for keyword, map_id in (
            ("ragefire", 389),
            ("maraudon-orange", 349),
            ("maraudon-purple", 349),
            ("scholomance", 289),
            ("dire-maul-east-east", 429),
            ("dire-maul-north", 429),
        ):
            self.assertIn(keyword, jobs.PORTAL_KEYWORDS)
            self.assertEqual(map_id, dungeonpath.PORTAL_MAPS[keyword])
            self.assertEqual(map_id, council.DUNGEON_KEYWORDS[keyword][0])

    def test_the_dungeon_job_fits_the_column(self):
        # overseer_roster.job is VARCHAR(32) on the live schema.
        for keyword in jobs.PORTAL_KEYWORDS:
            self.assertLessEqual(len(jobs.dungeon_job(keyword)), 32, keyword)


# --- combined runs: two families on the same dungeon step ---------------------


class TheCombinedRun(unittest.TestCase):
    """A combined-run entry holds two families on the same dungeon step
    (acceptance criterion 1). Two 5-man parties on one keyword become a
    single 10-man group; the raid conversion, leader election and the
    `group_size=10` log line live in mod-overseer (quadseven/mod-overseer),
    not in this module."""

    def combined(self, family_a, family_b, entries, rows_a, rows_b):
        return campaignqueue.combined_plan(family_a, family_b, entries, rows_a, rows_b)

    def test_a_combined_entry_holds_both_families_on_the_same_step(self):
        entries, refusal = campaignqueue.parse_entries("ragefire 50")
        self.assertEqual("", refusal)
        plan = self.combined("Zug", "Thrak", entries, level_rows(), thrak_level_rows())
        self.assertEqual("", plan.refusal, plan.refusal)
        self.assertEqual(1, len(plan.entries))
        entry = plan.entries[0]
        self.assertEqual(("Zug", "Thrak"), entry.families)
        self.assertEqual("ragefire", entry.keyword)
        self.assertEqual(50, entry.runs)
        self.assertIn("Zug's family and Thrak's family", plan.says)

    def test_a_combined_run_refused_when_one_family_cannot_use_the_door(self):
        entries, _ = campaignqueue.parse_entries("ragefire 50")
        # Grug's family is Alliance on the Eastern Kingdoms; Ragefire Chasm is
        # inside Orgrimmar on Kalimdor, so it refuses that family.
        plan = self.combined(
            "Zug", "Grug", entries, level_rows(), level_rows(ALLIANCE, 0)
        )
        self.assertNotEqual("", plan.refusal)
        self.assertEqual((), plan.entries)
        self.assertIn("Grug's family", plan.refusal)

    def test_a_combined_run_with_no_entries_is_refused(self):
        plan = self.combined("Zug", "Thrak", (), level_rows(), thrak_level_rows())
        self.assertEqual((), plan.entries)
        self.assertIn("names no dungeon", plan.refusal)

    def test_a_combined_run_is_one_step_not_a_list(self):
        """Both families are stamped on one step only: a two-dungeon order is
        refused, not stamped on a second step neither family asked to share."""
        entries, refusal = campaignqueue.parse_entries("ragefire 5, wailing 5")
        self.assertEqual("", refusal)
        plan = self.combined("Zug", "Thrak", entries, level_rows(), thrak_level_rows())
        self.assertEqual((), plan.entries)
        self.assertIn("names one dungeon step, not 2", plan.refusal)

    def test_a_single_family_entry_stays_single(self):
        """parse_entries still builds single-family entries; only the combined
        planner fills in two families."""
        entries, refusal = campaignqueue.parse_entries("ragefire 50, wailing 50")
        self.assertEqual("", refusal)
        self.assertEqual((), entries[0].families)
        self.assertEqual((), entries[1].families)


# --- advancing ------------------------------------------------------------------


def _q(qid, keyword, runs, status, position):
    return {
        "id": qid,
        "family": "Zug",
        "position": position,
        "keyword": keyword,
        "runs_wanted": runs,
        "status": status,
    }


class OnePassDecides(unittest.TestCase):
    def test_live_molten_core_order_keeps_its_raid_job(self):
        move = campaignqueue.step(
            [_q(1, "moltencore", 2, "active", 0), _q(2, "moltencore", 2, "queued", 1)],
            {"job": "raid:moltencore", "dungeon_runs_done": 1},
        )
        self.assertFalse(move.writes)

    def test_finished_molten_core_order_releases_job_before_next_order(self):
        move = campaignqueue.step(
            [_q(1, "moltencore", 2, "active", 0), _q(2, "moltencore", 2, "queued", 1)],
            {"job": "raid:moltencore", "dungeon_runs_done": 2},
        )
        self.assertEqual(1, move.finish)
        self.assertTrue(move.quest)
        self.assertEqual(0, move.start)
        self.assertEqual("", move.keyword)

    def test_a_queued_head_is_started_with_a_fresh_count(self):
        move = campaignqueue.step(
            [_q(1, "ragefire", 50, "queued", 0)],
            {"job": "quest", "dungeon_runs_done": 9},
        )
        self.assertEqual(
            (1, "ragefire", 50, True),
            (move.start, move.keyword, move.wanted, move.reset),
        )

    def test_an_active_head_short_of_its_count_holds(self):
        move = campaignqueue.step(
            [_q(1, "ragefire", 50, "active", 0)],
            {"job": "dungeon:ragefire", "dungeon_runs_done": 12},
        )
        self.assertFalse(move.writes)

    def test_an_unreadable_count_writes_nothing(self):
        move = campaignqueue.step([_q(1, "ragefire", 50, "active", 0)], None)
        self.assertFalse(move.writes)


def _function(name):
    if name in _BRIDGE_FUNCTIONS:
        return _BRIDGE_FUNCTIONS[name]
    raise AssertionError("%s not found in bridge.py" % name)


def _load(names, namespace):
    module = ast.Module(body=[_function(n) for n in names], type_ignores=[])
    exec(compile(module, "bridge.py", "exec"), namespace)  # noqa: S102 - bridge.py's own source
    return namespace


class FakeWorld:
    """The queue table and the roster, as the bridge's adapters see them."""

    def __init__(self, queue):
        self.queue = [dict(r) for r in queue]
        self.roster = [
            {
                "name": r["name"],
                "enabled": 1,
                "lead": r["lead"],
                "family": r["family"],
                "job": "quest",
                "drive_quest": 0,
                "dungeon_runs_done": 0,
                "dungeon_runs_wanted": 25,
            }
            for r in roster_rows()
        ]
        self.withhold = False
        self.jobs = []

    def row(self, name):
        return next(r for r in self.roster if r["name"] == name)

    def family(self, key):
        return [r for r in self.roster if r["family"] == key]

    # the adapters
    def fetch_queue(self):
        return [dict(r) for r in self.queue if r["status"] in campaignqueue.PENDING]

    def fetch_roster(self):
        return [dict(r) for r in self.roster]

    def mark(self, sql, qid):
        for r in self.queue:
            if r["id"] == qid:
                if "'active'" in sql.split("WHERE")[0] and r["status"] == "queued":
                    r["status"] = "active"
                elif "'done'" in sql.split("WHERE")[0] and r["status"] == "active":
                    r["status"] = "done"
        return 1

    def drive(
        self, keyword, wanted, names=None, source="", withheld=None, claim_store=None
    ):
        if self.withhold:
            if withheld is not None:
                withheld.append("bags are near full")
            return 0, 0
        for name in names:
            self.row(name).update(
                job=jobs.dungeon_job(keyword), dungeon_runs_wanted=wanted
            )
            self.jobs.append((name, jobs.dungeon_job(keyword), source))
        return len(names), len(names)

    def drive_raid(
        self,
        keyword,
        family,
        names,
        source="",
        withheld=None,
        first_kill=False,
        gather=False,
        queue_id=0,
        hurry=False,
    ):
        self.raid_orders = getattr(self, "raid_orders", []) + [(keyword, family)]
        for name in names:
            self.row(name).update(job=jobs.raid_job(keyword))
            self.jobs.append((name, jobs.raid_job(keyword), source))
        return len(names)

    def insert_job(self, name, mode, source):
        self.row(name)["job"] = mode
        self.jobs.append((name, mode, source))

    def reset(self, names):
        for name in names:
            self.row(name)["dungeon_runs_done"] = 0
        return len(names)

    def clear_family_quest(self, family, quest_id, holders):
        changed = 0
        for row in self.family(family):
            if row["drive_quest"]:
                row["drive_quest"] = 0
                changed += 1
        return changed


class _Log:
    def __init__(self):
        self.lines = []

    def info(self, msg, *a, **k):
        self.lines.append(msg % a if a else msg)

    warning = exception = info


def _queue_pass(world, holds=None, stuck=None, extra=None, queue_hold=None, **hooks):
    """One queue pass against `world`; the lines it logged. `holds` maps a
    family key to the Jev interlude holding its job (#216); `hooks` are more
    of the bridge's optional hooks (`_family_lent_hold`, #784); `extra` adds
    module-level names the pass looks up (`_bag_hold_read`, #872)."""
    holds = holds or {}
    log = _Log()
    ns = _load(
        [
            "_campaign_queue_family_once",
            "_campaign_queue_once",
            "_mc_requeue",
            "_apply_queue_move",
            "_prune_bag_hold_stuck",
        ],
        {
            "asyncio": asyncio,
            "campaignqueue": campaignqueue,
            "jobs": jobs,
            "log": log,
            "_fetch_queue_rows": world.fetch_queue,
            "_fetch_queue_roster": world.fetch_roster,
            # No build report: the module refuses every crossing, as before
            # mod-overseer#671, and the pass says nothing about it.
            "_fetch_module_crossing": lambda: "",
            "crossing": crossing,
            "passwatch": passwatch,
            "_mark_queue": world.mark,
            "_drive_dungeon": world.drive,
            "_drive_raid": world.drive_raid,
            "raidrun": raidrun,
            "_insert_job": world.insert_job,
            "_jobs_of": lambda names: {
                r["name"]: str(r["job"] or "")
                for r in world.roster
                if r["name"] in names
            },
            "_reset_campaign_done": world.reset,
            "_aim_family_quest": world.clear_family_quest,
            "_PACE_QUESTING": {},
            "_BAG_HOLD_STUCK": stuck if stuck is not None else {},
            # This fixture exercises queue advancement after dungeon pace has
            # already produced its first snapshot.
            "_pass_completed": lambda name: name.startswith("dungeon_pace:"),
            **(extra or {}),
        },
    )

    async def owns_travel(pending, fams):
        return None

    async def no_plan(pending, fams):
        return False

    async def no_town(fams):
        return None

    async def no_queue_hold(key, rows, fam):
        return False

    me = types.SimpleNamespace(
        _claims=claims.Claims(),
        _activity_holds=lambda key=None: holds.get(key, ""),
        _campaign_owns_travel=owns_travel,
        _queue_holds=queue_hold or no_queue_hold,
        _leave_town_when_done=no_town,
        _plan_campaigns=no_plan,
        **hooks,
    )
    if stuck:
        for family in {row["family"] for row in world.roster}:
            names = tuple(
                sorted(row["name"] for row in world.roster if row["family"] == family)
            )
            members = tuple((name, 0) for name in names if stuck.get(name))
            if members:
                key = claims.MemberClaims.key(names)
                me._claims.members._holds[key] = claims.MemberHold(
                    names=key, best=members, released=True
                )

    async def family_once(key, rows, fams, held):
        await ns["_campaign_queue_family_once"](me, key, rows, fams, held)

    me._campaign_queue_family_once = family_once
    asyncio.run(ns["_campaign_queue_once"](me))
    return log.lines


class BagHoldStuckRoster(unittest.TestCase):
    def test_departed_member_is_pruned_without_clearing_other_family(self):
        world = FakeWorld([])
        world.roster = [row for row in world.roster if row["name"] != "Og"]
        stuck = {"Grog": ("Grog",), "Og": ("Grog",), "Zug": ("Zug",)}

        _queue_pass(world, stuck=stuck)

        self.assertEqual({"Grog": ("Grog",), "Zug": ("Zug",)}, stuck)


class TheFinishedRaidReleasesItsQueuedSlice(unittest.TestCase):
    """The bridge hands the finished Molten Core order's yielded slice back
    to the profession loop, including when that order was the last row."""

    def run_pass(self, queue, runs_done):
        world = FakeWorld(queue)
        for row in world.family("Zug"):
            row["job"] = "raid:moltencore"
        world.row("Zug")["dungeon_runs_done"] = runs_done
        released = []
        _queue_pass(world, extra={"_prof_loop_release_after_mc": released.append})
        return world, released

    def test_a_finished_last_row_releases_the_slice(self):
        world, released = self.run_pass(
            [_q(1, "moltencore", 2, "active", 0)], runs_done=2
        )
        self.assertEqual("done", world.queue[0]["status"])
        self.assertEqual(["Zug"], released)

    def test_a_finished_order_with_a_successor_releases_the_slice(self):
        world, released = self.run_pass(
            [_q(1, "moltencore", 2, "active", 0), _q(2, "moltencore", 2, "queued", 1)],
            runs_done=2,
        )
        self.assertEqual(["done", "queued"], [r["status"] for r in world.queue])
        self.assertEqual(["Zug"], released)

    def test_a_live_order_keeps_its_slice(self):
        world, released = self.run_pass(
            [_q(1, "moltencore", 2, "active", 0), _q(2, "moltencore", 2, "queued", 1)],
            runs_done=1,
        )
        self.assertEqual(["active", "queued"], [r["status"] for r in world.queue])
        self.assertEqual([], released)


class TheFinishedOrderGivesItsJobBack(unittest.TestCase):
    """A finished raid order's own job goes back to quest, so the profession
    loop has its gap (#3765); a live raid order is never overwritten (#3743)."""

    def zug_job(self, queue, runs_done, job="raid:moltencore"):
        world = FakeWorld(queue)
        for row in world.family("Zug"):
            row["job"] = job
        world.row("Zug")["dungeon_runs_done"] = runs_done
        _queue_pass(world, extra={"_prof_loop_release_after_mc": lambda key: None})
        return world

    def test_the_step_names_the_job_the_finished_order_owned(self):
        for queue in (
            [_q(1, "moltencore", 2, "active", 0)],
            [_q(1, "moltencore", 2, "active", 0), _q(2, "moltencore", 2, "queued", 1)],
        ):
            move = campaignqueue.step(
                queue, {"job": "raid:moltencore", "dungeon_runs_done": 2}
            )
            self.assertTrue(move.quest)
            self.assertEqual("raid:moltencore", move.released_raid_job)

    def test_a_dungeon_finish_names_no_raid_job(self):
        move = campaignqueue.step(
            [_q(1, "ragefire", 2, "active", 0)],
            {"job": "dungeon:ragefire", "dungeon_runs_done": 2},
        )
        self.assertIsNone(move.released_raid_job)

    def test_a_finished_last_row_returns_the_family_to_quest(self):
        world = self.zug_job([_q(1, "moltencore", 2, "active", 0)], runs_done=2)
        self.assertEqual("quest", world.row("Zug")["job"])

    def test_a_finished_upper_spire_row_returns_the_family_to_quest(self):
        world = self.zug_job(
            [_q(1, "ubrs", 1, "active", 0)], runs_done=1, job="raid:ubrs"
        )
        self.assertEqual("done", world.queue[0]["status"])
        self.assertEqual({"quest"}, {r["job"] for r in world.family("Zug")})

    def test_an_ended_molten_core_self_order_returns_the_family_to_quest(self):
        world = FakeWorld([_q(1, "moltencore", 1, "active", 1)])
        world.queue[0]["source"] = campaignqueue.MC_FIRST_KILL_SOURCE
        for row in world.family("Zug"):
            row["job"] = "raid:moltencore"
        ns = _load(
            ["_apply_queue_move"],
            {
                "campaignqueue": campaignqueue,
                "jobs": jobs,
                "_mark_queue": world.mark,
                "_jobs_of": lambda names: {n: world.row(n)["job"] for n in names},
                "_insert_job": world.insert_job,
            },
        )
        names = [r["name"] for r in world.family("Zug")]
        move = mcorder.ending(world.queue, {"cleared": 1, "age": 60, "restages": 0})
        ns["_apply_queue_move"](move, names, "Zug")
        self.assertEqual("done", world.queue[0]["status"])
        self.assertEqual({"quest"}, {world.row(n)["job"] for n in names})

    def test_an_ended_upper_spire_run_returns_the_family_to_quest(self):
        # 2026-12-22: order 346 was done at 20:59:24 and the five members kept
        # raid:ubrs until 22:12:49, with the raid still forming (#3743).
        world = FakeWorld([_q(346, "ubrs", 1, "active", 1)])
        world.queue[0]["source"] = spirerun.SOURCE
        for row in world.family("Zug"):
            row["job"] = "raid:ubrs"
        ns = _load(
            ["_apply_queue_move"],
            {
                "campaignqueue": campaignqueue,
                "jobs": jobs,
                "_mark_queue": world.mark,
                "_jobs_of": lambda names: {n: world.row(n)["job"] for n in names},
                "_insert_job": world.insert_job,
            },
        )
        names = [r["name"] for r in world.family("Zug")]
        for ends in (
            dict(cleared=True, age_seconds=60),
            dict(cleared=False, age_seconds=60, restages=spirerun.RESTAGES_TO_END),
            dict(cleared=False, age_seconds=spirerun.CEILING_SECONDS),
        ):
            with self.subTest(ends=ends):
                world.queue[0]["status"] = "active"
                for name in names:
                    world.row(name)["job"] = "raid:ubrs"
                move = spirerun.ending(world.queue, **ends)
                ns["_apply_queue_move"](move, names, "Zug")
                self.assertEqual("done", world.queue[0]["status"])
                self.assertEqual({"quest"}, {world.row(n)["job"] for n in names})

    def test_a_finished_order_gives_a_successor_its_craft_turn(self):
        world = self.zug_job(
            [_q(1, "moltencore", 2, "active", 0), _q(2, "moltencore", 2, "queued", 1)],
            runs_done=2,
        )
        self.assertEqual("quest", world.row("Zug")["job"])
        self.assertEqual(["done", "queued"], [r["status"] for r in world.queue])

    def test_a_live_order_keeps_its_raid_job(self):
        world = self.zug_job(
            [_q(1, "moltencore", 2, "active", 0), _q(2, "moltencore", 2, "queued", 1)],
            runs_done=1,
        )
        self.assertEqual("raid:moltencore", world.row("Zug")["job"])

    def test_a_quest_move_without_an_ended_job_leaves_a_raid_job_alone(self):
        # The restart case of #3743: an empty queue, a person's raid order.
        world = FakeWorld([])
        for row in world.family("Zug"):
            row["job"] = "raid:moltencore"
        move = campaignqueue.Move(quest=True, why="the queue ran out")
        ns = _load(
            ["_apply_queue_move"],
            {
                "campaignqueue": campaignqueue,
                "jobs": jobs,
                "_mark_queue": world.mark,
                "_jobs_of": lambda names: {
                    r["name"]: str(r["job"] or "")
                    for r in world.roster
                    if r["name"] in names
                },
                "_insert_job": world.insert_job,
            },
        )
        ns["_apply_queue_move"](move, ["Zug"], "Zug")
        self.assertEqual("raid:moltencore", world.row("Zug")["job"])

    def test_another_raid_job_is_not_the_finished_orders(self):
        world = FakeWorld([])
        for row in world.family("Zug"):
            row["job"] = "raid:onyxia"
        move = campaignqueue.Move(
            quest=True, released_raid_job="raid:moltencore", why="x"
        )
        ns = _load(
            ["_apply_queue_move"],
            {
                "campaignqueue": campaignqueue,
                "jobs": jobs,
                "_mark_queue": world.mark,
                "_jobs_of": lambda names: {
                    r["name"]: str(r["job"] or "")
                    for r in world.roster
                    if r["name"] in names
                },
                "_insert_job": world.insert_job,
            },
        )
        ns["_apply_queue_move"](move, ["Zug"], "Zug")
        self.assertEqual("raid:onyxia", world.row("Zug")["job"])


class TheQueueAdvancesByItself(unittest.TestCase):
    """The acceptance criterion: two entries advance when the first cap is
    reached, and the family returns to questing when the list is empty."""

    def setUp(self):
        self.world = FakeWorld(
            [_q(1, "ragefire", 50, "queued", 0), _q(2, "wailing", 50, "queued", 1)]
        )

    def zug(self):
        return self.world.row("Zug")

    def test_a_held_head_retries_its_original_order_after_release(self):
        world = FakeWorld([_q(3829, "lower-blackrock-spire", 3, "queued", 0)])
        resting = True

        async def queue_hold(key, rows, fam):
            return key == "Zug" and resting

        _queue_pass(world, queue_hold=queue_hold)
        self.assertEqual(world.queue[0]["status"], "queued")
        self.assertEqual(world.queue[0]["id"], 3829)
        self.assertEqual(world.jobs, [])

        resting = False
        _queue_pass(world, queue_hold=queue_hold)
        self.assertEqual(world.queue[0]["status"], "active")
        self.assertEqual(world.queue[0]["id"], 3829)
        self.assertEqual(world.row("Zug")["job"], "dungeon:lower-blackrock-spire")

    def test_the_whole_campaign(self):
        w = self.world
        _queue_pass(w)
        self.assertEqual("dungeon:ragefire", self.zug()["job"])
        self.assertEqual({"dungeon:ragefire"}, {r["job"] for r in w.family("Zug")})
        self.assertEqual(50, self.zug()["dungeon_runs_wanted"])
        self.assertEqual("active", w.queue[0]["status"])

        # Twelve runs in: nothing to do.
        self.zug()["dungeon_runs_done"] = 12
        before = len(w.jobs)
        _queue_pass(w)
        self.assertEqual(before, len(w.jobs))

        # The vendor pass evacuates a full-bagged party with job=quest. The
        # queue owns the job and puts it back, without resetting the count.
        for r in w.family("Zug"):
            r["job"] = "quest"
        _queue_pass(w)
        self.assertEqual("dungeon:ragefire", self.zug()["job"])
        self.assertEqual(12, self.zug()["dungeon_runs_done"])

        # Fifty: on to Wailing Caverns, the count back to 0.
        self.zug()["dungeon_runs_done"] = 50
        _queue_pass(w)
        self.assertEqual(["done", "active"], [r["status"] for r in w.queue])
        self.assertEqual({"dungeon:wailing"}, {r["job"] for r in w.family("Zug")})
        self.assertEqual(0, self.zug()["dungeon_runs_done"])

        # Fifty again: the queue is empty and the family goes back to quest.
        self.zug()["dungeon_runs_done"] = 50
        _queue_pass(w)
        self.assertEqual(["done", "done"], [r["status"] for r in w.queue])
        self.assertEqual({"quest"}, {r["job"] for r in w.family("Zug")})

        # And nothing after that.
        before = len(w.jobs)
        _queue_pass(w)
        self.assertEqual(before, len(w.jobs))

    def test_the_other_family_is_never_written(self):
        w = self.world
        _queue_pass(w)
        self.zug()["dungeon_runs_done"] = 50
        _queue_pass(w)
        self.assertFalse([j for j in w.jobs if j[0] in {n for n, _, _ in ALLIANCE}])

    def test_every_job_row_names_the_queue(self):
        _queue_pass(self.world)
        self.assertEqual({campaignqueue.SOURCE}, {s for _, _, s in self.world.jobs})

    def test_a_start_withheld_on_full_bags_stays_queued(self):
        self.world.withhold = True
        self.world.row("Zug")["dungeon_runs_done"] = 9
        _queue_pass(self.world)
        self.assertEqual("queued", self.world.queue[0]["status"])
        self.assertEqual(9, self.zug()["dungeon_runs_done"], "the count was reset")

    def test_a_withheld_start_logs_the_withhold_and_its_reason(self):
        """#217: the pass said "starting Ragefire Chasm, 50 runs" every
        minute while the bag check held the start back."""
        self.world.withhold = True
        lines = _queue_pass(self.world)
        self.assertIn("queue: Zug's family: withheld: bags are near full", lines)
        self.assertFalse([ln for ln in lines if "starting" in ln], lines)

    def test_a_start_that_landed_still_says_starting(self):
        lines = _queue_pass(self.world)
        self.assertEqual(
            ["queue: Zug's family: starting Ragefire Chasm, 50 runs"],
            [ln for ln in lines if ln.startswith("queue: Zug")],
        )

    def test_pending_campaign_clears_only_its_family_old_quest_aim(self):
        """The campaign owns movement too; a stale quest must not split it."""
        self.world.row("Zug")["drive_quest"] = 11169
        self.world.row("Oz")["drive_quest"] = 11169
        self.world.row("Grug")["drive_quest"] = 12345

        _queue_pass(self.world)

        self.assertEqual(0, self.world.row("Zug")["drive_quest"])
        self.assertEqual(0, self.world.row("Oz")["drive_quest"])
        self.assertEqual(12345, self.world.row("Grug")["drive_quest"])

    def test_a_released_bag_hold_keeps_the_family_quest_aim(self):
        """#872: a family the bag hold sent questing keeps its quest aim.
        A released bag hold sends a family questing 'until there is room';
        the queue pass must not clear that aim back to the level route
        every cycle, or nobody quests."""
        self.world.withhold = True
        self.world.row("Zug")["drive_quest"] = 4821
        self.world.row("Uzza")["drive_quest"] = 4821
        self.world.row("Grug")["drive_quest"] = 12345

        lines = _queue_pass(self.world, stuck={"Zug": ("Uzza",), "Uzza": ("Uzza",)})

        self.assertEqual(4821, self.world.row("Zug")["drive_quest"])
        self.assertEqual(4821, self.world.row("Uzza")["drive_quest"])
        self.assertFalse([ln for ln in lines if "stale quest aim" in ln], lines)

    def test_persistent_quest_goal_cannot_restore_campaigns_old_aim(self):
        cleared, quest_writes = [], []
        ns = _load(
            ["_goal_drive_quest"],
            {
                "asyncio": asyncio,
                "campaignqueue": campaignqueue,
                "_cohort_of": lambda name: "Zug" if name == "Uzza" else None,
                "_queue_owns_job": lambda family, dungeon: family == "Zug",
                "_aim_family_quest": lambda family, quest_id, holders: (
                    cleared.append((family, quest_id, holders)) or 2
                ),
                "_aim_traveller": lambda quest_id: quest_writes.append(quest_id) or 1,
                "log": _Log(),
            },
        )

        asyncio.run(
            ns["_goal_drive_quest"](
                types.SimpleNamespace(),
                {"id": 1},
                types.SimpleNamespace(quest_id=11169, beneficiary="Uzza"),
            )
        )

        self.assertEqual([("Zug", 0, ())], cleared)
        self.assertEqual([], quest_writes)

    def test_persistent_quest_goal_cannot_restore_aim_in_a_profession_loop(self):
        """A family in the profession loop is walked by its own farm aim.

        An old quest goal renewing drive_quest sends the leader toward the
        quest instead of the node, so the farm walk waits for ever.
        """
        cleared, quest_writes = [], []
        ns = _load(
            ["_goal_drive_quest"],
            {
                "asyncio": asyncio,
                "campaignqueue": campaignqueue,
                "profloop": profloop,
                "_cohort_of": lambda name: "Grug",
                "_queue_owns_job": lambda family, dungeon: False,
                "_aim_family_quest": lambda family, quest_id, holders: (
                    cleared.append((family, quest_id, holders)) or 2
                ),
                "_aim_traveller": lambda quest_id: quest_writes.append(quest_id) or 1,
                "log": _Log(),
            },
        )

        with mock.patch.dict(os.environ, {profloop.ENV_SWITCH: "Grug"}):
            asyncio.run(
                ns["_goal_drive_quest"](
                    types.SimpleNamespace(),
                    {"id": 1},
                    types.SimpleNamespace(quest_id=9128, beneficiary="Grog"),
                )
            )

        self.assertEqual([("Grug", 0, ())], cleared)
        self.assertEqual([], quest_writes)


def _drive_with_full_bags(withheld):
    """bridge._drive_dungeon, run for real with every bag near full."""
    ns = _load(
        ["_withheld", "_campaign_bags", "_drive_dungeon"],
        {
            "jobs": jobs,
            "log": _Log(),
            "_fetch_free_slots": lambda names: {n: 0 for n in names},
            "bag_pressure": types.SimpleNamespace(
                family_town_run_needed=lambda slots: True
            ),
            "_insert_job": lambda *a: (_ for _ in ()).throw(
                AssertionError("a job was written past full bags")
            ),
            "_hand_to_town": lambda keyword, mode, names: 0,
            "_keep_in_town": lambda names: 0,
        },
    )
    return ns["_drive_dungeon"]("ragefire", 50, ["Zug"], "s", withheld=withheld)


class TheDriveSaysWhyItWithheld(unittest.TestCase):
    def test_full_bags_are_the_reason_given(self):
        withheld = []
        self.assertEqual((0, 0), _drive_with_full_bags(withheld))
        self.assertEqual(1, len(withheld), withheld)
        self.assertIn("bags are near full", withheld[0])

    def test_an_unknown_keyword_is_the_reason_given(self):
        withheld = []
        ns = _load(["_withheld", "_drive_dungeon"], {"jobs": jobs, "log": _Log()})
        self.assertEqual(
            (0, 0), ns["_drive_dungeon"]("maraudon", 5, ["Zug"], withheld=withheld)
        )
        self.assertEqual(["no dungeon portal answers to maraudon"], withheld)


class NothingElseStompsTheQueue(unittest.TestCase):
    """The goal loop's dungeon lease and the automatic job passes re-assert on
    their own clocks; while a queue has entries they stand down."""

    def test_the_council_goal_lease_asks_first(self):
        body = ast.get_source_segment(BRIDGE, _function("_goal_drive_dungeon"))
        self.assertLess(body.index("_queue_owns_job"), body.index("_drive_dungeon,"))

    def test_an_automatic_job_order_asks_first(self):
        body = ast.get_source_segment(BRIDGE, _function("_set_job"))
        self.assertLess(
            body.index("await self._queue_holds_job(d)"),
            body.index("names = await asyncio.to_thread(_fetch_enabled_names)"),
        )

    def test_only_an_automatic_source_stands_down(self):
        owns = []
        ns = _load(
            ["_queue_holds_job"],
            {
                # The annotation on `d` is evaluated at def time before 3.14.
                "core": core,
                "asyncio": asyncio,
                "log": _Log(),
                "_queue_owns_job": lambda: owns.append(1) or True,
            },
        )

        def ask(source):
            d = core.JobDirective(mode="quest", source=source)
            me = types.SimpleNamespace(_activity_holds=lambda key=None: "")
            return asyncio.run(ns["_queue_holds_job"](me, d))

        self.assertTrue(ask("overseer:craft_rhythm"))
        self.assertFalse(ask("discord:7"))
        self.assertEqual(1, len(owns), "a person's order asked the queue at all")

    def test_the_queue_owns_the_job_only_for_its_own_family(self):
        rows = [_q(1, "ragefire", 50, "active", 0)]
        ns = _load(
            ["_queue_owns_job"],
            {
                "campaignqueue": campaignqueue,
                "log": _Log(),
                "bonds": types.SimpleNamespace(head_of_family=lambda: "Grug"),
                "_fetch_queue_rows": lambda: rows,
                "_PACE_QUESTING": {},
                "_BAG_HOLD_STUCK": {},
            },
        )
        ns["_cohort_of"] = lambda name: "Grug"
        self.assertFalse(ns["_queue_owns_job"]())
        ns["_cohort_of"] = lambda name: "Zug"
        self.assertTrue(ns["_queue_owns_job"]())

    def test_released_bag_hold_gives_the_family_its_time_back(self):
        rows = [_q(1, "ragefire", 50, "active", 0)]
        stuck = ["Uzza"]
        ns = _load(
            ["_queue_owns_job"],
            {
                "campaignqueue": campaignqueue,
                "log": _Log(),
                "bonds": types.SimpleNamespace(head_of_family=lambda: "Zug"),
                "_cohort_of": lambda name: "Zug",
                "_fetch_queue_rows": lambda: rows,
                "_PACE_QUESTING": {},
                "_BAG_HOLD_STUCK": {"Zug": tuple(stuck)},
            },
        )

        self.assertFalse(ns["_queue_owns_job"]("Zug"))
        self.assertTrue(ns["_queue_owns_job"]("Zug", dungeon=True))
        stuck.clear()
        ns["_BAG_HOLD_STUCK"]["Zug"] = tuple(stuck)
        self.assertTrue(ns["_queue_owns_job"]("Zug"))

    def test_queue_ownership_without_a_dungeon_pace_snapshot(self):
        rows = [_q(1, "ragefire", 50, "active", 0)]
        ns = _load(
            ["_queue_owns_job"],
            {
                "campaignqueue": campaignqueue,
                "log": _Log(),
                "_fetch_queue_rows": lambda: rows,
                "_BAG_HOLD_STUCK": {},
            },
        )

        self.assertTrue(ns["_queue_owns_job"]("Zug"))

    def test_the_loop_runs_and_the_store_is_created_in_both_starts(self):
        self.assertEqual(1, BRIDGE.count('_Pass("_campaign_queue_loop"),'))
        self.assertEqual(1, BRIDGE.count("            _ensure_queue_store,\n"))


class TheDiscordOrder(unittest.TestCase):
    """bridge._set_queue: validated whole, written only when every entry passes."""

    def run_order(self, family, text, partner=""):
        world = FakeWorld([])
        world.roster += [
            dict(world.row("Zug"), name=name, family="Thrak", lead=int(i == 0))
            for i, (name, _, _) in enumerate(THRAK)
        ]
        levels = roster_rows() + [
            {"name": name, "level": lvl, "race": race, "map_id": 1}
            for name, lvl, race in THRAK
        ]
        written, sent, passes = [], [], []
        self.noted = []

        class Channel:
            async def send(self, line):
                sent.append(line)

        async def queue_once():
            passes.append(1)

        async def note_order(*a):
            self.noted.append(a)

        def write_queue(plan, source, new_ids=None):
            written.append((plan, source))
            if new_ids is not None:
                new_ids.extend(
                    100 + len(written) * 10 + i for i in range(len(plan.entries))
                )
            return 2

        ns = _load(
            ["_set_queue", "_set_combined_queue"],
            {
                "asyncio": asyncio,
                "campaignqueue": campaignqueue,
                "core": core,
                "dataclasses": dataclasses,
                "log": _Log(),
                "_fetch_queue_roster": world.fetch_roster,
                "_fetch_queue_rows": world.fetch_queue,
                "_queue_level_rows": lambda fam: [
                    dict(r, lead=int(r["name"] == fam["leader"]["name"]))
                    for r in levels
                    if r["name"] in fam["names"]
                ],
                "_write_queue": write_queue,
                "_note_order": note_order,
                "orderrecord": orderrecord,
            },
        )
        me = types.SimpleNamespace(_campaign_queue_once=queue_once)
        me._set_combined_queue = types.MethodType(ns["_set_combined_queue"], me)
        asyncio.run(
            ns["_set_queue"](
                me, core.QueueDirective(family, text, "discord:7", partner), Channel()
            )
        )
        return written, sent, passes

    def test_a_combined_order_writes_the_step_for_both_families(self):
        written, sent, passes = self.run_order("Zug", "ragefire 5", partner="Thrak")
        self.assertEqual(["Zug", "Thrak"], [plan.family for plan, _ in written])
        for plan, source in written:
            self.assertEqual("discord:7", source)
            self.assertEqual(["ragefire"], [e.keyword for e in plan.entries])
            self.assertEqual(("Zug", "Thrak"), plan.entries[0].families)
        self.assertIn("Combined run for Zug's family and Thrak's family", sent[0])
        self.assertEqual([1], passes)

    def test_a_combined_order_is_recorded_once_with_both_families_rows(self):
        """One combined order is one order record row, as a single queue is (#1509)."""
        written, _, _ = self.run_order("Zug", "ragefire 5", partner="Thrak")
        self.assertEqual(2, len(written))
        self.assertEqual(1, len(self.noted))
        kind, source, _, rows = self.noted[0]
        self.assertEqual(orderrecord.QUEUE, kind)
        self.assertEqual("discord:7", source)
        self.assertEqual(orderrecord.ids(campaignqueue.TABLE, [110, 120]), tuple(rows))

    def test_a_combined_order_reply_does_not_promise_grouping(self):
        """The module cannot group the two parties yet, so the reply says so (#1509)."""
        _, sent, _ = self.run_order("Zug", "ragefire 5", partner="Thrak")
        self.assertIn("as its own 5-man for now", sent[0])
        self.assertIn("waits on the module half", sent[0])

    def test_a_refused_combined_order_is_not_recorded(self):
        self.run_order("Zug", "ragefire 5", partner="Grug")
        self.assertEqual([], self.noted)

    def test_a_combined_order_of_two_dungeons_writes_nothing(self):
        written, sent, passes = self.run_order(
            "Zug", "ragefire 5, wailing 5", partner="Thrak"
        )
        self.assertEqual([], written)
        self.assertIn("names one dungeon step", sent[0])
        self.assertEqual([], passes)

    def test_a_combined_run_whose_rows_cannot_be_read_says_so(self):
        """A failure checking the run is logged and told, not lost in silence."""
        sent, log = [], _Log()

        class Channel:
            async def send(self, line):
                sent.append(line)

        def broken(fam):
            raise KeyError("level")

        ns = _load(
            ["_set_combined_queue"],
            {
                "asyncio": asyncio,
                "campaignqueue": campaignqueue,
                "_queue_level_rows": broken,
                "log": log,
            },
        )
        order = campaignqueue.Order(family="Zug", text="ragefire 5", partner="Thrak")
        fams = {
            "Zug": {"names": ["Zug"], "leader": {"name": "Zug"}},
            "Thrak": {"names": ["Thrak"], "leader": {"name": "Thrak"}},
        }
        asyncio.run(
            ns["_set_combined_queue"](
                types.SimpleNamespace(), order, "Zug", fams, "discord:7", Channel()
            )
        )
        self.assertEqual(1, len(sent))
        self.assertIn("could not be checked (KeyError)", sent[0])
        self.assertIn("Nothing was written", sent[0])
        self.assertTrue(any("could not be checked" in line for line in log.lines))

    def test_a_combined_order_one_family_cannot_take_writes_nothing(self):
        written, sent, passes = self.run_order("Zug", "ragefire 5", partner="Grug")
        self.assertEqual([], written)
        self.assertIn("Grug's family", sent[0])
        self.assertEqual([], passes)

    def test_a_combined_order_with_an_unknown_partner_reads_no_rows(self):
        """The partner is picked from the roster's own keys before any lookup."""
        written, sent, passes = self.run_order("Zug", "ragefire 5", partner="Nobody")
        self.assertEqual([], written)
        self.assertIn("Nobody is not a family on the roster", sent[0])
        self.assertEqual([], passes)

    def test_a_combined_run_for_a_family_off_the_roster_reads_no_rows(self):
        """The combined run refuses a key its roster lacks before any lookup."""
        sent, looked_up = [], []

        class Channel:
            async def send(self, line):
                sent.append(line)

        ns = _load(
            ["_set_combined_queue"],
            {
                "asyncio": asyncio,
                "campaignqueue": campaignqueue,
                "_queue_level_rows": looked_up.append,
            },
        )
        order = campaignqueue.Order(family="Gone", text="ragefire 5", partner="Zug")
        fams = {"Zug": {"names": ["Zug"], "leader": {"name": "Zug"}}}
        asyncio.run(
            ns["_set_combined_queue"](
                types.SimpleNamespace(), order, "Gone", fams, "discord:7", Channel()
            )
        )
        self.assertEqual([], looked_up)
        self.assertIn("Gone is not a family on the roster", sent[0])

    def test_a_combined_run_looks_rows_up_by_the_roster_spelling_of_its_key(self):
        """A key matched with another case is read under the roster's own key."""
        looked_up = []

        class Channel:
            async def send(self, line):
                pass

        ns = _load(
            ["_set_combined_queue"],
            {
                "asyncio": asyncio,
                "campaignqueue": campaignqueue,
                "_queue_level_rows": lambda fam: looked_up.append(fam["names"]) or [],
                "log": _Log(),
            },
        )
        order = campaignqueue.Order(family="zug", text="ragefire 5", partner="Thrak")
        fams = {
            "Zug": {"names": ["Zug"], "leader": {"name": "Zug"}},
            "Thrak": {"names": ["Thrak"], "leader": {"name": "Thrak"}},
        }
        asyncio.run(
            ns["_set_combined_queue"](
                types.SimpleNamespace(), order, "zug", fams, "discord:7", Channel()
            )
        )
        self.assertEqual([["Zug"], ["Thrak"]], looked_up)

    def test_a_combined_order_needs_two_different_families(self):
        written, sent, _ = self.run_order("Zug", "ragefire 5", partner="zug")
        self.assertEqual([], written)
        self.assertIn("two different families", sent[0])

    def test_a_combined_order_needs_a_dungeon(self):
        written, sent, _ = self.run_order("Zug", "clear", partner="Thrak")
        self.assertEqual([], written)
        self.assertIn("names the dungeon", sent[0])

    def test_the_horde_order_is_written_and_started(self):
        written, sent, passes = self.run_order("Zug", ORDER)
        self.assertEqual(1, len(written))
        self.assertEqual("Zug", written[0][0].family)
        self.assertEqual("discord:7", written[0][1])
        self.assertIn("Ragefire Chasm 50, then Wailing Caverns 50", sent[0])
        self.assertEqual([1], passes)

    def test_a_refused_entry_writes_nothing(self):
        written, sent, passes = self.run_order("Zug", "ragefire 50, stockades 5")
        self.assertEqual([], written)
        self.assertIn("other faction's capital", sent[0])
        self.assertEqual([], passes)

    def test_an_unnamed_family_is_asked_for(self):
        written, sent, _ = self.run_order("", ORDER)
        self.assertEqual([], written)
        self.assertIn("Name the family", sent[0])


# --- the Decree control -------------------------------------------------------


class TheDecreeQueueCard(unittest.TestCase):
    def test_the_horde_order_is_planned(self):
        order = decree.plan_order(
            {"section": decree.QUEUE, "family": "Zug", "entries": ORDER}, roster_rows()
        )
        self.assertEqual("", order.refusal)
        self.assertEqual("Zug", order.queue.family)
        self.assertEqual(
            ["ragefire", "wailing"], [e.keyword for e in order.queue.entries]
        )
        self.assertEqual(2, order.asked)
        self.assertEqual((), order.rows)
        self.assertEqual((), order.updates)

    def test_a_refused_entry_plans_no_write(self):
        order = decree.plan_order(
            {"section": decree.QUEUE, "family": "Zug", "entries": "stockades 5"},
            roster_rows(),
        )
        self.assertIn("other faction's capital", order.refusal)
        self.assertIsNone(order.queue)

    def test_two_families_need_one_named(self):
        order = decree.plan_order(
            {"section": decree.QUEUE, "entries": ORDER}, roster_rows()
        )
        self.assertEqual(decree.ORDER_REFUSALS["family"], order.refusal)

    def test_clear_is_one_write(self):
        order = decree.plan_order(
            {"section": decree.QUEUE, "family": "Zug", "clear": True}, roster_rows()
        )
        self.assertTrue(order.queue.clear)
        self.assertEqual(1, order.asked)

    def test_the_write_replaces_the_familys_queue(self):
        order = decree.plan_order(
            {"section": decree.QUEUE, "family": "Zug", "entries": ORDER}, roster_rows()
        )
        cursor = FakeCursor()
        from unittest import mock

        with mock.patch.object(map_server, "_connect", return_value=FakeConn(cursor)):
            changed = map_server._apply_order(order)
        self.assertEqual(3, changed)
        self.assertIn(
            "UPDATE overseer_dungeon_queue SET status = 'cancelled'", cursor.calls[0][0]
        )
        self.assertEqual(("Zug",), cursor.calls[0][1])
        self.assertEqual(
            [
                ("Zug", 0, "ragefire", 50, map_server.WEB_SOURCE),
                ("Zug", 1, "wailing", 50, map_server.WEB_SOURCE),
            ],
            [params for _, params in cursor.calls[1:-1]],
        )

    def test_the_operators_order_ends_the_familys_trade_turn(self):
        # #3805: a turn started a minute before the order held it for an hour.
        order = decree.plan_order(
            {"section": decree.QUEUE, "family": "Zug", "entries": ORDER}, roster_rows()
        )
        cursor = FakeCursor()
        from unittest import mock

        with mock.patch.object(map_server, "_connect", return_value=FakeConn(cursor)):
            map_server._apply_order(order)
        self.assertEqual((campaignqueue.TURN_END_SQL, ("Zug",)), cursor.calls[-1])
        self.assertIn("finished = 1", campaignqueue.TURN_END_SQL)
        self.assertIn("finished_at = UNIX_TIMESTAMP()", campaignqueue.TURN_END_SQL)
        self.assertNotIn("DELETE", campaignqueue.TURN_END_SQL)

    def test_a_clear_leaves_the_trade_turn_alone(self):
        order = decree.plan_order(
            {"section": decree.QUEUE, "family": "Zug", "clear": True}, roster_rows()
        )
        cursor = FakeCursor()
        from unittest import mock

        with mock.patch.object(map_server, "_connect", return_value=FakeConn(cursor)):
            map_server._apply_order(order)
        self.assertNotIn(campaignqueue.TURN_END_SQL, [sql for sql, _ in cursor.calls])

    def test_only_a_persons_order_ends_a_trade_turn(self):
        self.assertTrue(campaignqueue.ends_trade_turn("web:overseer"))
        self.assertTrue(campaignqueue.ends_trade_turn("discord:7"))
        for own in ("overseer:planner", "overseer:farm", "overseer:spire", ""):
            self.assertFalse(campaignqueue.ends_trade_turn(own), own)

    @staticmethod
    def _bridge_write_calls(source: str) -> list:
        calls = []

        class Cursor:
            rowcount = 1
            lastrowid = 9

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def execute(self, sql, params):
                calls.append((sql, params))

            def cursor(self):
                return self

        ns = _load(
            ["_write_queue"], {"_connect": Cursor, "campaignqueue": campaignqueue}
        )
        plan = campaignqueue.Plan(
            "Zug", "", (campaignqueue.Entry("ragefire", 5),), False, ""
        )
        ns["_write_queue"](plan, source)
        return calls

    def test_the_bridge_write_ends_the_turn_for_a_person_only(self):
        for source, ends in (("discord:7", True), ("overseer:farm", False)):
            calls = self._bridge_write_calls(source)
            self.assertEqual(
                ends, (campaignqueue.TURN_END_SQL, ("Zug",)) in calls, source
            )

    def test_the_console_shows_each_familys_queue(self):
        queue = [_q(1, "ragefire", 50, "active", 0), _q(2, "wailing", 50, "queued", 1)]
        rows = roster_rows()
        next(r for r in rows if r["name"] == "Zug")["dungeon_runs_done"] = 12
        console = decree.build_console(rows, [], queue_rows=queue)
        lines = {f["key"]: f["queue"]["line"] for f in console["families"]}
        self.assertEqual(
            "Zug's family: Queue: Ragefire Chasm 12 of 50 done, then Wailing Caverns 50.",
            lines["Zug"],
        )
        self.assertEqual("Grug's family: nothing is queued.", lines["Grug"])
        self.assertEqual(decree.QUEUE, console["queue"]["section"])


# --- the site -----------------------------------------------------------------


class TheSiteShowsTheQueue(unittest.TestCase):
    def test_progress_reads_as_the_issue_asks(self):
        rows = [_q(1, "ragefire", 50, "active", 0), _q(2, "wailing", 50, "queued", 1)]
        self.assertEqual(
            "Ragefire Chasm 12 of 50 done, then Wailing Caverns 50",
            campaignqueue.progress_line(rows, 12),
        )

    def test_views_read_each_family_off_its_own_leader(self):
        rows = roster_rows()
        next(r for r in rows if r["name"] == "Zug")["dungeon_runs_done"] = 7
        views = campaignqueue.views([_q(1, "ragefire", 50, "active", 0)], rows)
        self.assertEqual("Queue: Ragefire Chasm 7 of 50 done.", views["Zug"]["line"])
        self.assertEqual("", views["Grug"]["line"])


if __name__ == "__main__":
    unittest.main()
