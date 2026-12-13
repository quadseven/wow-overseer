"""The roster stops calling a seat Idle when it is not (#2178).

A member with no step, no intent and no guild job used to read "Idle: no errand
and no hold found", whatever it was doing. The roster now reads three truer
things off records the bridge already keeps: an active guild run, a level
gained lately, and a long stretch with no level below the raid tracker's next
level milestone. Run against the roster handler with a fake database.
"""

import json
import sys
import unittest

from _stub_modules import PYMYSQL, stub_modules
from test_members_v2 import NOW, ctx_for, server

with stub_modules(pymysql=PYMYSQL):
    from apiv2 import health, members

HOUR = 3600
NAMES = ("Moss", "Fern", "Reed", "Oak", "Pip", "Sedge")
LEVELS = {"Moss": 31, "Fern": 33, "Reed": 29, "Oak": 47, "Pip": 30, "Sedge": 35}


def rules(runs=(), levelled=(), jobs=(), notes=()):
    chars = [
        {
            "name": n,
            "race": 1,
            "gender": 0,
            "class_id": 1,
            "level": LEVELS[n],
            "zone": 12,
            "map": 0,
            "flags": 0,
        }
        for n in NAMES
    ]
    guild = [
        {
            "guildid": 1,
            "guild_name": "Hall",
            "name": n,
            "class_id": 1,
            "level": LEVELS[n],
            "race": 1,
        }
        for n in NAMES
    ]
    snaps = [
        {
            "name": n,
            "zone_id": 12,
            "map_id": 0,
            "health": 900,
            "max_health": 900,
            "in_combat": 0,
        }
        for n in NAMES
    ]
    return [
        (("lineup guild",), guild),
        (("FROM characters",), chars),
        (("FROM overseer_snapshot",), snaps),
        (("FROM overseer_guild_run",), [{"members": m} for m in runs]),
        (("FROM overseer_level",), [{"name": n, "at": at} for n, at in levelled]),
        (("FROM overseer_command",), list(jobs)),
        (("FROM overseer_bridge_memo",), list(notes)),
        (("UNIX_TIMESTAMP() AS now_at",), [{"now_at": NOW}]),
    ]


def roster(*, facts=None, **kw):
    ctx, _log = ctx_for(
        rules(**kw),
        server(guildmates=NAMES, fetch_now_facts=lambda _, rd=None: facts or {}),
    )
    _code, payload = members.roster({}, ctx)
    return {m["name"]: m for m in payload["members"]}, ctx


def class_hold(age):
    return {
        "Oak": {
            "steps": [
                {
                    "kind": "class_quest_held",
                    "doing": "Waiting for a class quest",
                    "waiting": "the member is in combat",
                    "first_at": NOW - age,
                    "last_at": NOW - age,
                },
            ],
        },
    }


class TheIdleLineIsEarned(unittest.TestCase):
    def test_a_recent_class_hold_names_the_reason_between_planner_passes(self):
        by, _ = roster(facts=class_hold(13 * 60))
        self.assertEqual(
            by["Oak"]["step"], "Last class quest hold: the member is in combat."
        )
        self.assertFalse(by["Oak"]["stuck"])

    def test_a_class_hold_from_the_last_pass_still_names_its_reason(self):
        # The family pass writes its holds about every 30 minutes (live reads,
        # 2026-12-09): a reason 35 minutes old is the last one written, not an idle seat.
        by, _ = roster(facts=class_hold(35 * 60))
        self.assertEqual(
            by["Oak"]["step"], "Last class quest hold: the member is in combat."
        )

    def test_a_class_hold_expires_after_two_planner_cycles_and_grace(self):
        by, _ = roster(facts=class_hold(2 * 900 + 600 + 1))
        self.assertEqual(by["Oak"]["line"], "Idle: no errand and no hold found.")

    def test_a_newer_job_or_completion_precedes_the_last_class_hold(self):
        job = {
            "name": "Oak",
            "source": "guildjobs:classquest:Oak",
            "command": "turnin quest:1",
            "at": NOW - 11 * 60,
        }
        for status in ("claimed", "delivered"):
            with self.subTest(status=status):
                by, _ = roster(
                    facts=class_hold(13 * 60), jobs=[dict(job, status=status)]
                )
                self.assertEqual(by["Oak"]["step"], "Guild job: class quest")
                self.assertNotIn("Last class quest hold", by["Oak"]["line"])

    def test_an_active_guild_run_precedes_the_last_class_hold(self):
        by, _ = roster(facts=class_hold(13 * 60), runs=["Oak:tank:warrior:47"])
        self.assertEqual(by["Oak"]["step"], "In a guild run")

    def test_a_member_inside_an_active_guild_run_reads_as_in_that_run(self):
        by, _ = roster(runs=["Moss:tank:warrior:31,Pip:dps:mage:30"])
        self.assertEqual(by["Moss"]["doing"], "In a guild run")
        self.assertNotIn("Idle", by["Moss"]["line"])
        self.assertEqual(by["Pip"]["doing"], "In a guild run")

    def test_a_member_who_levelled_lately_reads_as_playing_on_its_own(self):
        by, _ = roster(levelled=[("Fern", NOW - 2 * HOUR)])
        self.assertEqual(by["Fern"]["doing"], "Playing on its own")
        self.assertIn("last level 2 h 0 min ago", by["Fern"]["line"])
        self.assertEqual(by["Fern"]["for_s"], 2 * HOUR)

    def test_a_member_below_the_milestone_with_no_level_for_a_day_is_stalled(self):
        by, _ = roster(levelled=[("Reed", NOW - 30 * HOUR), ("Fern", NOW - HOUR)])
        self.assertEqual(by["Reed"]["doing"], "Stalled")
        self.assertEqual(by["Reed"]["stalled_s"], 30 * HOUR)
        self.assertIn("30 h 0 min", by["Reed"]["line"])
        self.assertIsNone(by["Fern"]["stalled_s"])

    def test_a_member_with_no_level_on_record_is_stalled_for_at_least_a_day(self):
        by, _ = roster()
        self.assertEqual(by["Reed"]["stalled_s"], 24 * HOUR)

    def test_a_member_that_fits_none_keeps_the_idle_line(self):
        by, _ = roster()
        self.assertEqual(by["Oak"]["doing"], "Idle")
        self.assertEqual(by["Oak"]["line"], "Idle: no errand and no hold found.")
        self.assertIsNone(by["Oak"]["stalled_s"])

    def test_a_member_holding_a_guild_job_is_not_re_read(self):
        job = {
            "name": "Sedge",
            "source": "guildjobs:pvp:Sedge",
            "command": "x",
            "status": "delivered",
            "detail": "",
            "at": NOW - 60,
        }
        by, _ = roster(jobs=[job])
        self.assertEqual(by["Sedge"]["doing"], "Idle")
        self.assertIsNone(by["Sedge"]["stalled_s"])

    def test_a_stall_is_not_a_stuck_record_and_files_no_health_finding(self):
        by, ctx = roster(levelled=[("Reed", NOW - 30 * HOUR)])
        self.assertFalse(by["Reed"]["stuck"])
        self.assertEqual(by["Reed"]["stuck_kind"], "")
        _code, payload = members.stuck({}, ctx)
        self.assertEqual(payload["members"], [])
        self.assertEqual(health.stuck_findings(payload, NOW), [])


def _fails(_params):
    raise RuntimeError("the side read failed")


class ASideReadThatFailsDegradesOneField(unittest.TestCase):
    """The idle re-read adds two reads; neither may take the roster down (#2192)."""

    def _roster_with(self, *words):
        ruleset = [r for r in rules() if r[0] != words]
        ctx, _log = ctx_for([(words, _fails)] + ruleset, server(guildmates=NAMES))
        return members.roster({}, ctx)

    def test_a_failed_run_read_leaves_the_roster_served(self):
        code, payload = self._roster_with("FROM overseer_guild_run")
        self.assertEqual(code, 200)
        by = {m["name"]: m for m in payload["members"]}
        self.assertEqual(len(by), len(NAMES))
        self.assertNotEqual(by["Moss"]["doing"], "In a guild run")

    def test_a_failed_level_read_leaves_the_roster_served(self):
        code, payload = self._roster_with("FROM overseer_level")
        self.assertEqual(code, 200)
        by = {m["name"]: m for m in payload["members"]}
        self.assertEqual(len(by), len(NAMES))
        self.assertEqual(by["Fern"]["doing"], "Stalled")


if __name__ == "__main__":
    sys.exit(unittest.main())


class AStallForWeeksIsNamedAndFiled(unittest.TestCase):
    """A member idle with no level for a week or more is a stuck record (#2248)."""

    def test_a_week_long_stall_with_no_blocker_is_filed_as_unknown(self):
        by, ctx = roster(levelled=[("Reed", NOW - 8 * 24 * HOUR)])
        self.assertTrue(by["Reed"]["stuck"])
        self.assertEqual(by["Reed"]["stuck_kind"], "stall")
        self.assertEqual(by["Reed"]["since"], NOW - 8 * 24 * HOUR)
        self.assertIn("unknown", by["Reed"]["blocker"])
        _code, payload = members.stuck({}, ctx)
        self.assertEqual([m["name"] for m in payload["members"]], ["Reed"])

    def test_a_recorded_refusal_names_a_real_solo_stall_across_reads(self):
        since = NOW - 8 * 24 * HOUR
        for refusal, blocker in (
            ("no known transport", "no known transport"),
            (None, "unknown"),
        ):
            with self.subTest(refusal=refusal):
                notes = (
                    [
                        {
                            "name": "Reed",
                            "value": json.dumps(
                                {
                                    "since": since,
                                    "kind": "stall",
                                    "last_refusal": refusal,
                                }
                            ),
                        }
                    ]
                    if refusal
                    else []
                )
                by, ctx = roster(levelled=[("Reed", since)], notes=notes)
                member = by["Reed"]
                self.assertEqual(member["doing"], "Stalled")
                self.assertEqual(member["job"], "")
                self.assertTrue(member["stuck"])
                self.assertEqual(member["since"], since)
                self.assertIn(blocker, member["blocker"])

                _code, payload = members.stuck({}, ctx)
                (stuck,) = payload["members"]
                self.assertEqual(stuck["since"], since)
                self.assertIn(blocker, stuck["blocker"])
                (finding,) = health.stuck_findings(payload, NOW)
                self.assertIn(blocker, finding["evidence"])
                self.assertEqual(finding["since"], health.iso(since))

    def test_an_old_or_default_note_does_not_replace_unknown(self):
        since = NOW - 8 * 24 * HOUR
        for note in (
            {"since": since - HOUR, "kind": "stall", "last_refusal": "old refusal"},
            {"since": since, "kind": "stall", "last_refusal": members.STALL_NO_RESCUE},
        ):
            with self.subTest(note=note):
                by, _ = roster(
                    levelled=[("Reed", since)],
                    notes=[{"name": "Reed", "value": json.dumps(note)}],
                )
                self.assertEqual(by["Reed"]["since"], since)
                self.assertIn("unknown", by["Reed"]["blocker"])

    def test_a_stall_under_the_bound_stays_unfiled(self):
        by, _ = roster(levelled=[("Reed", NOW - 6 * 24 * HOUR)])
        self.assertFalse(by["Reed"]["stuck"])

    def test_a_member_with_no_level_on_record_is_not_filed(self):
        by, _ = roster()
        self.assertFalse(by["Reed"]["stuck"])

    def test_a_member_in_a_guild_run_is_not_filed(self):
        by, _ = roster(
            runs=["Reed:tank:warrior:29"], levelled=[("Reed", NOW - 8 * 24 * HOUR)]
        )
        self.assertFalse(by["Reed"]["stuck"])


class APlannersHoldIsRecorded(unittest.TestCase):
    def test_quester_reason_reaches_the_roster_and_preserves_the_stall(self):
        import nowstatus

        reason = "no known transport to the next eligible quest zone"
        for source in ("questers", "guild jobs"):
            with self.subTest(source=source):
                steps = nowstatus.classify(f"{source}: Reed held: {reason}")
                self.assertEqual(len(steps), 1)
                hold = vars(steps[0]) | {"first_at": NOW - 45, "last_at": NOW - 5}
                by, _ = roster(
                    facts={"Reed": {"steps": [hold]}},
                    levelled=[("Reed", NOW - 8 * 24 * HOUR)],
                )
                self.assertTrue(by["Reed"]["stuck"])
                self.assertIn(reason, by["Reed"]["blocker"])
                self.assertIn(reason, by["Reed"]["line"])
