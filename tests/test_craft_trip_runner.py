"""The bridge runner that seats, forms and ends the gap pug (#3765).

WHY THIS EXISTS. The planners (flasktrip.py, craftpug.py) decided the trip
and the group and wrote no rows; #4002 left the runner as the declared next
slice, and Elder's dead-code finding on both modules names exactly it. This
is the runner at that seam: the pass reads a family in the finished-order
trade turn (the gap #3871 owns), asks flasktrip.decide what the master
crafter must hold next, asks craftpug.plan who groups, and seats a per-trip
task that walks the free helpers to the leader, forms the pug with the
party verbs, holds it while the plan holds it, and disbands it the pass an
order goes live or a member freezes onto a raid job. The cast is the trip's
one own write, guarded so no unanswered cast is written twice, and no line
anywhere claims a craft happened. The bridge's reads and writes are stubbed
here the way the death-party runner's tests stub them
(test_deathparty_runner.py); no recipe, rank, reagent or lab is granted
anywhere.
"""

import asyncio
import json
import logging
import time
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import craftpug
    import flasktrip
    import guildroute

    from test_guildsocial_bridge import bridge


FORMED = {
    "status": "applied",
    "detail": "",
    "result": json.dumps({"phase": "formed"}),
}
ENDED = {"status": "applied", "detail": "", "result": "{}"}
THERE = (0, 100.0, 200.0)
BESIDE = (0, 110.0, 200.0)
FAR = (0, 9000.0, 9000.0)
SPAWN = 4242
KEY = "Grug"
ARRIVED = guildroute.WalkAnswer(guildroute.ARRIVED, "arrived")


def queue_rows(status="queued", keyword="moltencore"):
    return [
        {
            "id": 1,
            "family": KEY,
            "keyword": keyword,
            "status": status,
            "runs_wanted": 1,
            "position": 1,
            "goal_item": 0,
        }
    ]


def fam():
    return {
        "leader": {"name": "Grug", "job": ""},
        "names": ["Grug", "Ugga", "Ogg", "Zog"],
    }


def jobs_now(job=""):
    return {"Grug": job, "Ugga": job, "Ogg": job, "Zog": job}


def skills(alchemy=91):
    out = {n: {"herbalism": 199} for n in ("Grug", "Ugga", "Ogg", "Zog")}
    out["Ugga"] = {"alchemy": alchemy, "herbalism": 199}
    return out


class _Bridge:
    """The Bridge craft-trip methods, with the writes and reads stubbed."""

    CRAFT_TRIP_WATCH_SECONDS = 60.0
    CRAFT_TRIP_CAST_RETRY_MINUTES = 20

    def __init__(
        self,
        rows=None,
        jobs=None,
        trades=None,
        known=(),
        bags=None,
        recent_cast=False,
        spawn=SPAWN,
    ):
        self.rows = []
        self.queue = [FORMED, ENDED]
        self.commands = {}
        self._CRAFT_TRIPS = {}
        self._CRAFT_TRIP_SAID = {}
        self.queue_reads = list(rows or [queue_rows()])
        self.families = {KEY: fam()}
        self.jobs_read = dict(jobs or jobs_now())
        self.skills_read = dict(trades or skills())
        self.known_read = frozenset(known)
        self.bags_read = dict(bags or {})
        self.recent_cast = bool(recent_cast)
        self.stands = {"Ugga": THERE, "Ogg": BESIDE, "Zog": BESIDE}
        self.spawn = spawn
        self.walk_answer = ARRIVED
        self.slept = []

    def _guild_walk_cap(self):
        return 20000.0

    async def _await_corps_answer(self, row_id, seconds):
        return self.queue.pop(0) if self.queue else None

    async def _follow_guild_walk(self, label, holder, row_id, cap, insert, goal):
        return self.walk_answer, row_id

    def _start_craft_trip(self, key):
        pass  # pass-level tests seat the book without a running task


for _name in (
    "_craft_trip_once",
    "_craft_trip_facts",
    "_craft_trip_step",
    "_craft_trip_known",
    "_craft_trip_bags",
    "_craft_trip_taken",
    "_craft_trip_form",
    "_craft_trip_end",
    "_craft_trip_quiet",
    "_run_craft_trip",
    "_craft_trip_still_valid",
    "_craft_trip_meet",
    "_craft_trip_meet_walk",
    "_craft_trip_party_up",
    "_craft_trip_watch",
    "_craft_trip_close",
    "_craft_trip_cast",
):
    setattr(_Bridge, _name, getattr(bridge.Bridge, _name))


def patch_reads(this):
    def insert(holder, row):
        row_id = 100 + len(this.rows)
        this.rows.append((holder, row.kind, row.command, row.source))
        this.commands[row_id] = row.command
        return row_id

    def rows_read():
        if len(this.queue_reads) > 1:
            return this.queue_reads.pop(0)
        return this.queue_reads[0]

    def stock(pairs):
        return {
            (name, entry): (this.bags_read.get(entry, 0), 0, 0)
            for name, entry in (pairs or [])
        }

    async def nap(seconds):
        this.slept.append(seconds)

    return mock.patch.multiple(
        bridge,
        _insert_corps_row=insert,
        _class_party_stands=lambda names: dict(this.stands),
        _death_party_meet_spawn=lambda leader: this.spawn,
        _campaign_family_for=lambda key: this.families.get(key),
        _fetch_queue_rows=rows_read,
        _jobs_of=lambda names: {n: this.jobs_read.get(n, "") for n in names},
        _fetch_trade_skills=lambda names: {
            n: this.skills_read.get(n, {}) for n in names
        },
        _fetch_cast_history=lambda names, spells: [
            {"name": n, "spell": s} for n in names for s in sorted(this.known_read)
        ],
        _fetch_trip_learn_proofs=lambda name, items: [],
        _fetch_reagent_stock=stock,
        _recent_trip_casts=lambda name, spell, minutes: this.recent_cast,
    ), nap


class _Logs(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())

    def __enter__(self):
        self.old = bridge.log.level
        bridge.log.addHandler(self)
        bridge.log.setLevel(logging.INFO)
        return self

    def __exit__(self, *exc):
        bridge.log.removeHandler(self)
        bridge.log.setLevel(self.old)
        return False


def drive_pass(this):
    """One `_craft_trip_once` pass over the stubbed reads, with the logs."""
    patched, nap = patch_reads(this)
    with patched, mock.patch.object(bridge.asyncio, "sleep", nap):
        with _Logs() as logs:
            bridge._TRADE_TURN.clear()
            bridge._TRADE_TURN.add(KEY)
            asyncio.run(this._craft_trip_once())
            bridge._TRADE_TURN.clear()
    return logs


def drive_pass_families(this, keys):
    """One pass over several gap families, with the logs."""
    patched, nap = patch_reads(this)
    with patched, mock.patch.object(bridge.asyncio, "sleep", nap):
        with _Logs() as logs:
            bridge._TRADE_TURN.clear()
            bridge._TRADE_TURN.update(keys)
            asyncio.run(this._craft_trip_once())
            bridge._TRADE_TURN.clear()
    return logs


def drive_trip(this):
    """One `_run_craft_trip` over the seated trip, with the logs. The trip
    runs inside the gap it was born in."""
    patched, nap = patch_reads(this)
    with patched, mock.patch.object(bridge.asyncio, "sleep", nap):
        with _Logs() as logs:
            bridge._TRADE_TURN.add(KEY)
            try:
                asyncio.run(this._run_craft_trip(KEY))
            finally:
                bridge._TRADE_TURN.discard(KEY)
    return logs


def seat(this, leader="Ugga", helpers=("Ogg", "Zog"), kind="buy", trip=None):
    this._CRAFT_TRIPS[KEY] = {
        "state": craftpug.TripState(
            leader=leader, helpers=tuple(helpers), formed=int(time.monotonic())
        ),
        "trip": trip or flasktrip.FIRE_PROTECTION_POTION,
        "kind": kind,
        "aim": "",
        "task": None,
    }


class TheTripSeatsInsideTheGap(unittest.TestCase):
    def test_a_gap_family_with_a_master_crafter_and_free_mates_seats_one_trip(self):
        this = _Bridge()
        drive_pass(this)
        record = this._CRAFT_TRIPS.get(KEY)
        self.assertIsNotNone(record)
        self.assertEqual(record["state"].leader, "Ugga")
        self.assertEqual(record["state"].helpers, ("Ogg", "Zog"))
        self.assertEqual(record["kind"], "buy")
        self.assertEqual(this.rows, [])

    def test_the_head_is_never_named_and_the_trip_says_why(self):
        this = _Bridge()
        logs = drive_pass(this)
        record = this._CRAFT_TRIPS[KEY]
        self.assertNotIn("Grug", record["state"].names())
        self.assertEqual(len(logs.lines), 1)
        self.assertIn("Ugga leads", logs.lines[0])
        self.assertIn("next order queued behind it", logs.lines[0])

    def test_the_trip_serves_the_first_recipe_the_facts_advance(self):
        # The entry fire potion's reagent counts were never measured, so its
        # row stands the trip down once the recipe is held; the trip serves
        # the next recipe rather than inventing a count.
        this = _Bridge(known={7257}, trades=skills(alchemy=200))
        drive_pass(this)
        self.assertEqual(this._CRAFT_TRIPS[KEY]["kind"], "hunt")

    def test_a_family_with_no_free_mate_walks_solo(self):
        this = _Bridge(jobs=jobs_now(job="quest"))
        drive_pass(this)
        record = this._CRAFT_TRIPS.get(KEY)
        self.assertIsNotNone(record)
        self.assertEqual(record["state"].helpers, ())

    def test_no_body_is_named_on_two_trips_in_one_pass(self):
        this = _Bridge()
        this.families["Zug"] = {
            "leader": {"name": "Zug", "job": ""},
            "names": ["Zug", "Uzza", "Zib"],
        }
        this.skills_read.update({"Zug": {}, "Uzza": {"alchemy": 69}, "Zib": {}})
        this.jobs_read.update({"Zug": "", "Uzza": "", "Zib": ""})
        drive_pass_families(this, {KEY, "Zug"})
        first = this._CRAFT_TRIPS[KEY]["state"].names()
        second = this._CRAFT_TRIPS["Zug"]["state"].names()
        self.assertEqual(first, ("Ugga", "Ogg", "Zog"))
        self.assertEqual(second, ("Uzza", "Zib"))
        self.assertFalse(set(first) & set(second))

    def test_a_live_order_forms_nothing(self):
        this = _Bridge(rows=[queue_rows(status="active")])
        logs = drive_pass(this)
        self.assertEqual(this._CRAFT_TRIPS, {})
        self.assertTrue(
            any("no trip forms while an order stands" in line for line in logs.lines)
        )


class TheOrderAlwaysWins(unittest.TestCase):
    def test_an_order_that_stands_mid_trip_disbands_before_any_act(self):
        this = _Bridge()
        seat(this)
        this.queue_reads = [queue_rows(status="active")]
        logs = drive_pass(this)
        self.assertEqual(this._CRAFT_TRIPS, {})
        self.assertEqual(this.rows, [])
        self.assertTrue(any("a raid order stands" in line for line in logs.lines))

    def test_a_member_frozen_onto_a_raid_job_ends_the_trip(self):
        this = _Bridge()
        seat(this)
        this.jobs_read = jobs_now(job="raid:moltencore")
        logs = drive_pass(this)
        self.assertEqual(this._CRAFT_TRIPS, {})
        self.assertEqual(this.rows, [])
        self.assertTrue(
            any("Ugga" in line and "raid job" in line for line in logs.lines)
        )

    def test_a_family_that_left_the_roster_ends_its_trip(self):
        this = _Bridge()
        seat(this)
        this.families = {}
        logs = drive_pass(this)
        self.assertEqual(this._CRAFT_TRIPS, {})
        self.assertTrue(any("left the roster" in line for line in logs.lines))


class TheTripWalksFormsWithoutJobs(unittest.TestCase):
    def test_a_seated_trip_is_walked_formed_and_disbanded(self):
        this = _Bridge(rows=[queue_rows(), queue_rows(), queue_rows(status="active")])
        seat(this)
        logs = drive_trip(this)
        self.assertEqual(
            this.rows,
            [
                ("Ogg", "job", this.rows[0][2], "craftpug"),
                ("Zog", "job", this.rows[0][2], "craftpug"),
                ("Ugga", "guild", "party-up Ogg Zog", "classask"),
                ("Ugga", "guild", "party-disband", "classask"),
            ],
        )
        self.assertTrue(
            any("formed: Ugga leads, Ogg, Zog along" in line for line in logs.lines)
        )
        self.assertFalse(any(row[0] == "Grug" for row in this.rows))

    def test_the_meet_walk_names_the_spawn_and_the_cap(self):
        this = _Bridge()
        walked = []

        def insert(holder, row):
            this.rows.append((holder, row.kind, row.command, row.source))
            return 100 + len(this.rows)

        async def follow(label, holder, row_id, cap, insert, goal):
            walked.append((holder, row_id, cap, goal))
            return this.walk_answer, row_id

        seat(this, helpers=("Ogg",))
        patched, nap = patch_reads(this)
        with patched, mock.patch.object(bridge.asyncio, "sleep", nap):
            with mock.patch.object(bridge, "_insert_corps_row", insert):
                this._follow_guild_walk = follow
                self.assertTrue(asyncio.run(this._craft_trip_meet(KEY)))
        self.assertEqual(walked, [("Ogg", 101, 20000.0, "Ugga")])
        self.assertEqual(this.rows[0][3], "craftpug")

    def test_a_helper_that_never_stands_beside_the_leader_forms_no_party(self):
        this = _Bridge()
        seat(this, helpers=("Ogg",))
        this.stands = {"Ugga": THERE, "Ogg": FAR}
        logs = drive_trip(this)
        self.assertEqual(this._CRAFT_TRIPS, {})
        # One meeting walk row, and no invite row: the meet never completed.
        self.assertEqual([row[:2] for row in this.rows], [("Ogg", "job")])
        self.assertTrue(any("the meeting failed" in line for line in logs.lines))

    def test_a_solo_trip_holds_the_watch_without_a_party(self):
        this = _Bridge(rows=[queue_rows(), queue_rows(), queue_rows(status="active")])
        seat(this, helpers=())
        logs = drive_trip(this)
        self.assertEqual(this.rows, [])
        self.assertTrue(any("walks alone" in line for line in logs.lines))

    def test_a_stale_trip_is_not_acted_on(self):
        this = _Bridge()
        # Formed past the trip cap, in the machine's own seconds: stale
        # whichever way the runner's monotonic clock reads (a fresh runner's
        # uptime can sit under the cap, and a formed=0 seat would then hold).
        this._CRAFT_TRIPS[KEY] = {
            "state": craftpug.TripState(
                leader="Ugga",
                helpers=("Ogg",),
                formed=int(time.monotonic()) - craftpug.PARTY_SECONDS - 1,
            ),
            "trip": flasktrip.FIRE_PROTECTION_POTION,
            "kind": "buy",
            "aim": "",
            "task": None,
        }
        logs = drive_trip(this)
        self.assertEqual(this._CRAFT_TRIPS, {})
        self.assertEqual(this.rows, [])
        self.assertTrue(any("no longer holds the trip" in line for line in logs.lines))


class TheCastIsTheTripsOneOwnWrite(unittest.TestCase):
    def trip_ready_to_cast(self):
        return _Bridge(
            known={7257, 17574},
            trades=skills(alchemy=290),
            bags={7068: 1, 13463: 1, 8925: 1},
        )

    def test_the_cast_step_writes_one_cast_row(self):
        this = self.trip_ready_to_cast()
        logs = drive_pass(this)
        record = this._CRAFT_TRIPS[KEY]
        self.assertEqual(record["kind"], "cast")
        self.assertEqual(record["trip"].spell, 17574)
        self.assertEqual(this.rows, [("Ugga", "cast", "17574", "flasktrip")])
        self.assertEqual(len([line for line in logs.lines if "cast row" in line]), 1)
        # The row now stands in the read the guard reads back.
        this.recent_cast = True
        drive_pass(this)
        self.assertEqual(this.rows, [("Ugga", "cast", "17574", "flasktrip")])

    def test_an_unanswered_cast_is_never_written_twice(self):
        this = self.trip_ready_to_cast()
        this.recent_cast = True
        drive_pass(this)
        drive_pass(this)
        self.assertEqual(this.rows, [])

    def test_no_line_claims_a_craft_happened(self):
        this = self.trip_ready_to_cast()
        first = drive_pass(this)
        this.recent_cast = True
        second = drive_pass(this)
        named = [line for line in first.lines + second.lines if "17574" in line]
        self.assertEqual(len(named), 1)
        self.assertIn("cast row", named[0])
        self.assertNotIn("crafted", named[0])

    def test_the_stand_down_gates_write_no_cast(self):
        # The entry fire potion's reagent counts were never measured: its row
        # stands the trip down, and the trip's kind is never the cast.
        this = _Bridge(known={7257}, trades=skills(alchemy=200))
        drive_pass(this)
        record = this._CRAFT_TRIPS[KEY]
        self.assertEqual(record["kind"], "hunt")
        self.assertNotEqual(record["kind"], "cast")
        self.assertEqual(this.rows, [])
