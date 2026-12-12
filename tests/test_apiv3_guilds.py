"""GET /api/v3/guilds and its overview and raid reads.

Synthetic source payloads in at the route and composition seams, the
envelope a page would draw out. The fixtures and fakes are the Now tests':
these reads reuse the Now summaries and the shared run verdicts, so they are
judged over the same shapes.
"""

import gzip
import json
import logging
import unittest

from test_apiv3_now import (
    NOW,
    FakeReader,
    context,
    kill,
    member,
    readiness_payload,
    roster_payload,
    run_row,
    sources,
)

import apiv3
from apiv3 import guilds as guilds_api


def setUpModule():
    logging.getLogger("apiv3.now").disabled = True
    logging.getLogger("apiv3.guilds").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.now").disabled = False
    logging.getLogger("apiv3.guilds").disabled = False


def comparison(ctx=None, **kw):
    with sources(**kw):
        return guilds_api.build_guilds(ctx or context(), NOW)


def overview(name="Alphaguild", ctx=None, **kw):
    with sources(**kw):
        return guilds_api.build_overview(ctx or context(), name, NOW)


def raid(name="Alphaguild", ctx=None, **kw):
    with sources(**kw):
        return guilds_api.build_raid(ctx or context(), name, NOW)


def unmeasured_e(guild="Alphaguild"):
    payload = readiness_payload(guild)
    for row in payload["milestones"]:
        if row["key"] == "E":
            row.update(
                measured=False,
                have=0,
                percent=None,
                unread=40,
                seats_short=0,
                blockers=[],
                reason="the realm could not answer the read",
            )
    payload["total"] = {
        "percent": 61,
        "counted": list("ABCF"),
        "left_out": ["E"],
        "how": "E is left out.",
    }
    return payload


def passing_payload():
    payload = readiness_payload(open_seats=0)
    for row in payload["milestones"]:
        row.update(have=row["want"], percent=100, unread=0, seats_short=0, blockers=[])
    payload["blockers"] = []
    return payload


class Routes(unittest.TestCase):
    def test_the_three_routes_fit_the_single_id_router(self):
        for path in (
            "/api/v3/guilds",
            "/api/v3/guilds/{id}",
            "/api/v3/guild-raid/{id}",
        ):
            self.assertIn(path, apiv3.ROUTES)

    def test_an_unknown_guild_is_refused_before_any_source_read(self):
        # No sources() patch: a roster or readiness read would reach the
        # fake reader and fail loudly, so a clean 404 proves the order.
        for path in (
            "/api/v3/guilds/nope",
            "/api/v3/guild-raid/nope",
            "/api/v3/guilds/" + "x" * 80,
        ):
            code, payload = apiv3.handle(path, {}, context())
            self.assertEqual(code, 404, path)
            self.assertEqual(payload["error"], "no such guild")

    def test_a_guild_id_is_matched_without_case(self):
        with sources():
            code, payload = apiv3.handle("/api/v3/guild-raid/alphaguild", {}, context())
        self.assertEqual(code, 200)
        self.assertEqual(payload["data"]["guild"], "Alphaguild")


class Comparison(unittest.TestCase):
    def test_both_guilds_in_one_envelope_placed_never_ready(self):
        reader = FakeReader(active=[run_row(1)], kills=[kill(), kill(entry=643)])
        got = comparison(context(reader))
        self.assertEqual(got["generated_at"], NOW)
        self.assertFalse(got["partial"])
        self.assertEqual(
            [g["name"] for g in got["data"]["guilds"]], ["Alphaguild", "Betaguild"]
        )
        guild = got["data"]["guilds"][0]
        self.assertEqual(guild["size"], 5)
        self.assertEqual(guild["active_runs"], 1)
        self.assertEqual(guild["readiness"]["placed"], 38)
        self.assertNotIn("ready", guild["readiness"])
        self.assertNotIn("ready", guild["verdict"]["label"].lower())
        self.assertEqual(guild["verdict"]["tone"], "warn")

    def test_measured_zero_stays_zero_and_unmeasured_life_is_counted_apart(self):
        members = roster_payload()["members"]
        members[0] = dict(members[0], life=None)
        got = comparison(roster=roster_payload(members))
        guild = got["data"]["guilds"][0]
        self.assertEqual(guild["ghosts"], 0)
        self.assertEqual(guild["dead"], 0)
        self.assertEqual(guild["life_unmeasured"], 1)

    def test_one_guilds_readiness_failing_keeps_the_other(self):
        got = comparison(readiness={"Alphaguild": OSError("synthetic")})
        self.assertTrue(got["partial"])
        one, two = got["data"]["guilds"]
        self.assertIsNone(one["readiness"])
        self.assertEqual(one["verdict"]["tone"], "unknown")
        self.assertIsNotNone(two["readiness"])
        self.assertIn("guilds.Alphaguild.readiness", got["unknowns"])
        self.assertNotIn("synthetic", json.dumps(got))

    def test_no_approved_raid_is_a_fact_not_a_failure(self):
        got = comparison(approved=("Alphaguild",))
        beta = got["data"]["guilds"][1]
        self.assertIsNone(beta["readiness"])
        self.assertEqual(beta["readiness_state"], "none")
        self.assertEqual(beta["verdict"]["label"], "No approved raid")
        self.assertFalse(got["partial"])

    def test_a_failed_run_read_counts_no_runs(self):
        got = comparison(context(FakeReader(fail=True)))
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["guilds"][0]["active_runs"])
        self.assertIn("runs", got["unknowns"])


class Overview(unittest.TestCase):
    def test_summary_families_and_runs_for_one_guild_only(self):
        reader = FakeReader(
            active=[run_row(1), run_row(2, guild="Betaguild", tank="Beta")],
            recent=[run_row(3, state="ended")],
            kills=[kill(), kill(entry=643)],
        )
        got = overview(ctx=context(reader))
        data = got["data"]
        self.assertEqual(data["guild"]["name"], "Alphaguild")
        self.assertEqual([f["key"] for f in data["families"]], ["Alpha"])
        self.assertEqual([r["id"] for r in data["runs"]["live"]], [1])
        self.assertEqual([r["id"] for r in data["runs"]["recent"]], [3])
        # The shared run verdict, not a second opinion.
        self.assertIn("verdict", data["runs"]["live"][0])
        self.assertEqual(data["classes"], [{"class": "Mage", "members": 5}])

    def test_a_failed_roster_nulls_the_roster_sections(self):
        got = overview(roster=OSError("synthetic"))
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["guild"])
        self.assertIsNone(got["data"]["families"])
        self.assertNotIn("synthetic", json.dumps(got))


class Raid(unittest.TestCase):
    def test_every_milestone_and_ranked_blockers(self):
        payload = readiness_payload()
        payload["blockers"] = list(reversed(payload["blockers"]))
        got = raid(readiness={"Alphaguild": payload})
        data = got["data"]["raid"]
        self.assertEqual([g["key"] for g in data["gates"]], list("ABCDEFGH"))
        self.assertEqual(
            [b["seats_short"] for b in data["blockers"]],
            sorted((b["seats_short"] for b in data["blockers"]), reverse=True),
        )
        self.assertEqual(data["placed"], 38)
        self.assertNotIn("ready", data)
        self.assertEqual(data["gates"][0]["state"], "short")
        self.assertEqual(data["attempts"]["entered"], 0)  # a measured zero

    def test_attunement_is_the_rewarded_quest_shortcut_not_an_entry_gate(self):
        data = raid()["data"]["raid"]
        attuned = data["attunement"]
        self.assertEqual(attuned["kind"], "shortcut")
        self.assertIn("Attunement to the Core", attuned["basis"])
        self.assertIn("rewarded", attuned["basis"])
        self.assertIn("not the Molten Core entry gate", attuned["note"])
        gate = next(g for g in data["gates"] if g["key"] == "E")
        self.assertEqual(gate["kind"], "shortcut")

    def test_an_unmeasured_milestone_is_null_never_zero_or_green(self):
        got = raid(readiness={"Alphaguild": unmeasured_e()})
        data = got["data"]["raid"]
        gate = next(g for g in data["gates"] if g["key"] == "E")
        self.assertEqual(gate["state"], "not_measured")
        self.assertIsNone(gate["have"])
        self.assertIsNone(gate["percent"])
        self.assertIsNone(gate["seats_short"])
        self.assertEqual(gate["unread"], 40)
        self.assertIsNone(data["attunement"]["have"])
        self.assertEqual(data["total"]["left_out"], ["E"])
        self.assertIn("raid.gates.E", got["unknowns"])

    def test_all_milestones_passing_says_so_without_a_ready_count(self):
        payload = readiness_payload(open_seats=0)
        for row in payload["milestones"]:
            row.update(
                have=row["want"], percent=100, unread=0, seats_short=0, blockers=[]
            )
        payload["milestones"][-1].update(have=0, want=1)  # H, the attempt
        payload["blockers"] = []
        data = raid(readiness={"Alphaguild": payload})["data"]["raid"]
        self.assertEqual(data["verdict"]["tone"], "ok")
        self.assertEqual(data["verdict"]["label"], "Every raid milestone passes")
        self.assertEqual(data["placed"], 40)

    def test_a_failed_readiness_read_is_a_partial_null(self):
        got = raid(readiness={"Alphaguild": OSError("synthetic")})
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["raid"])
        self.assertIn("raid", got["unknowns"])
        self.assertNotIn("synthetic", json.dumps(got))

    def test_no_approved_raid_is_none_not_partial(self):
        got = raid(approved=())
        self.assertFalse(got["partial"])
        self.assertIsNone(got["data"]["raid"])
        self.assertEqual(got["data"]["readiness_state"], "none")

    def test_an_unread_seat_with_no_measured_failure_is_not_short(self):
        payload = passing_payload()
        gate = next(r for r in payload["milestones"] if r["key"] == "C")
        gate.update(have=39, unread=1, seats_short=0, percent=100)
        got = raid(readiness={"Alphaguild": payload})
        row = next(g for g in got["data"]["raid"]["gates"] if g["key"] == "C")
        self.assertEqual(row["state"], "not_measured")
        self.assertEqual(got["data"]["raid"]["verdict"]["tone"], "unknown")
        self.assertIn("raid.gates.C", got["unknowns"])

    def test_the_attunement_shortcut_alone_is_no_short_milestone(self):
        payload = passing_payload()
        gate = next(r for r in payload["milestones"] if r["key"] == "E")
        gate.update(have=10, seats_short=30, percent=25)
        data = raid(readiness={"Alphaguild": payload})["data"]["raid"]
        self.assertEqual(data["verdict"]["tone"], "ok")
        self.assertEqual(data["attunement"]["state"], "short")

    def test_a_blocker_on_an_unmeasured_milestone_is_not_ranked(self):
        payload = unmeasured_e()
        payload["blockers"] = [
            {
                "key": "stale",
                "text": "unread",
                "seats_short": 99,
                "names": [],
                "milestone": "E",
            },
            {
                "key": "level-60",
                "text": "below",
                "seats_short": 2,
                "names": [],
                "milestone": "C",
            },
        ]
        data = raid(readiness={"Alphaguild": payload})["data"]["raid"]
        self.assertEqual([b["key"] for b in data["blockers"]], ["level-60"])
        got = comparison(readiness={"Alphaguild": payload})
        top = got["data"]["guilds"][0]["readiness"]["top_blocker"]
        self.assertEqual(top["key"], "level-60")

    def test_unmeasured_attempts_are_named_unknown(self):
        payload = readiness_payload()
        payload["attempts"] = {"measured": False, "reason": "no table"}
        got = comparison(readiness={"Alphaguild": payload})
        self.assertIn("guilds.Alphaguild.readiness.attempts", got["unknowns"])


class Measurement(unittest.TestCase):
    def test_one_v3_read_against_the_current_shaped_reads(self):
        members = [
            member("Member%03d" % i, guild="Alphaguild" if i < 86 else "Betaguild")
            for i in range(172)
        ]
        roster = roster_payload(members, families={})
        old = [
            roster,
            readiness_payload("Alphaguild"),
            readiness_payload("Betaguild"),
            {"active": [run_row(1)], "recent": [run_row(2, state="ended")]},
        ]
        got = comparison(roster=roster)
        old_bodies = [json.dumps(p).encode() for p in old]
        new_body = json.dumps(got).encode()
        old_bytes = sum(len(b) for b in old_bodies)
        old_gzip = sum(len(gzip.compress(b, 5)) for b in old_bodies)
        # The PR's measurement comes from this line, in the format the Now
        # realistic-payload test prints, so the numbers can be re-read from
        # any test log rather than taken on trust.
        print(
            "v3 guilds fixture: %d requests %d json bytes (%d gzip), "
            "v3 1 request %d json bytes (%d gzip)"
            % (
                len(old_bodies),
                old_bytes,
                old_gzip,
                len(new_body),
                len(gzip.compress(new_body, 5)),
            )
        )
        # Four browser reads become one, and the answer is the smaller.
        self.assertEqual(len(old_bodies), 4)
        self.assertLess(len(new_body), old_bytes)
        self.assertEqual(got["data"]["guilds"][0]["size"], 86)


if __name__ == "__main__":
    unittest.main()
