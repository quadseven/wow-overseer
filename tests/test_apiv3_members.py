"""GET /api/v3/members: one compact roster with server verdicts.

Synthetic current-shaped source payloads go in at the roster, guild gear
and guild series seams; the envelope a page would draw comes out. The old
browser verdicts are pinned as literals beside the v3 ones, including the
one deliberate honesty change: a life nothing measured is unknown, not a
plain offline row.
"""

import contextlib
import json
import logging
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    import guildgear
    import raidteams
    from apiv2._context import Context
    from apiv3 import members as members_api

NOW = 1_700_000_000


def setUpModule():
    logging.getLogger("apiv3.members").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.members").disabled = False


def member(name, guild="Alphaguild", family="", **over):
    row = {
        "name": name,
        "guild": guild,
        "family": family,
        "group": "",
        "lead": False,
        "level": 60,
        "class": "Mage",
        "race": "Human",
        "gender": "female",
        "zone": "Test Zone",
        "online": True,
        "life": "alive",
        "doing": "Questing",
        "waiting": "",
        "for_s": None,
        "line": "Questing in Test Zone.",
        "job": "",
        "job_answer": "",
        "job_at": None,
        "stalled_s": None,
        "stuck": False,
        "step": "Questing",
        "blocker": "",
        "since": None,
        "stuck_kind": "",
        "follows": "",
    }
    row.update(over)
    return row


def roster_payload(members=None, stalls=()):
    if members is None:
        members = [member("Alpha", family="Alpha", lead=True), member("Alphab")]
    return {
        "members": members,
        "families": {"Alpha": ["Alpha", "Alphab"]},
        "stalled_families": list(stalls),
        "checked_at": NOW - 5,
        "basis": "synthetic basis words the roster read already owns",
    }


def gear_row(name, guild="Alphaguild", slot=15, item_level=60, level=60):
    # One row per worn slot, the shape the map server's guild gear read
    # returns; slot 15 is the main hand in the equipment table.
    return {
        "guild_name": guild,
        "name": name,
        "level": level,
        "class_id": 8,
        "money": 12345,
        "talent_spells": "",
        "slot": slot,
        "item_level": item_level,
        "item_name": "Test item",
        "item_entry": 1000 + (slot or 0),
        "item_quality": 3,
        "online": True,
        "life": "alive",
    }


def full_gear(names, guild="Alphaguild"):
    # Every stat slot worn at item level 60, so no gear flag stands.
    return [
        gear_row(name, guild=guild, slot=slot)
        for name in names
        for slot in range(19)
        if slot not in (3, 18)
    ]


def series_payload(guild="Alphaguild", rates=None):
    return {
        "guild": guild,
        "members": 2,
        "measured": 1,
        "level": [[NOW - 3600 * i, 60] for i in range(28)],
        "xp_per_hour": [[NOW - 3600 * i, 1000] for i in range(24)],
        "by_member": rates
        if rates is not None
        else {"Alpha": {"xp_per_hour_24h": 1200, "xp_hours_measured": 20}},
        "xp_to_level_60_by_member": {"Alpha": 0},
        "level_60_total_xp": 100000,
        "level_60_projection": {"at": None},
        "basis": "synthetic series basis",
    }


class FakeFamilies:
    def __init__(self, guilds=("Alphaguild",), fail=False):
        self._guilds = [{"name": name, "family": ""} for name in guilds]
        self.fail = fail

    def guilds(self):
        if self.fail:
            raise OSError("synthetic guild list failure")
        return [dict(row) for row in self._guilds]


def context(gear=None, families=None):
    rows = full_gear(["Alpha", "Alphab"]) if gear is None else gear

    def reading():
        # The server's public seam answers the built reading, not its rows.
        if isinstance(rows, BaseException):
            raise rows
        return guildgear.build([dict(row) for row in rows])

    return Context(
        read=SimpleNamespace(),
        server=SimpleNamespace(guild_gear_reading=reading),
        families=families if families is not None else FakeFamilies(),
        shared=None,
    )


@contextlib.contextmanager
def sources(roster=None, series=None, groups=None):
    answers = series or {}

    def roster_read(_query, _ctx):
        if isinstance(roster, BaseException):
            raise roster
        return 200, roster if roster is not None else roster_payload()

    def series_read(query, _ctx):
        guild = query["guild"][0]
        got = answers.get(guild)
        if isinstance(got, BaseException):
            raise got
        if isinstance(got, int):
            return got, {"error": "no such guild"}
        return 200, got if got is not None else series_payload(guild)

    with (
        mock.patch.object(members_api.roster_read, "roster", roster_read),
        mock.patch.object(members_api.series_read, "series", series_read),
        mock.patch.object(
            members_api.raidteams, "GROUPS", {} if groups is None else groups
        ),
    ):
        yield


def build(ctx=None, **kw):
    with sources(**kw):
        return members_api.build_members(ctx if ctx is not None else context(), NOW)


def rows_by_name(answer):
    return {row["name"]: row for row in answer["data"]["members"]}


class RosterTest(unittest.TestCase):
    def test_one_read_carries_the_row_a_roster_screen_draws(self):
        seat = raidteams.Seat("Alpha", "", 8, "Frost", "dps", "Human", False)
        answer = build(groups={"Alphaguild": ((seat,),)})
        self.assertEqual(answer["generated_at"], NOW)
        self.assertFalse(answer["partial"])
        self.assertEqual(answer["sources"]["roster"]["checked_at"], NOW - 5)
        alpha = rows_by_name(answer)["Alpha"]
        self.assertEqual(alpha["level"], 60)
        self.assertEqual(alpha["class"], "Mage")
        self.assertEqual(alpha["family"], "Alpha")
        self.assertEqual(alpha["activity"]["doing"], "Questing")
        self.assertEqual(alpha["item_level"], 60.0)
        self.assertEqual(alpha["xp_per_hour_24h"], 1200)
        self.assertEqual(alpha["xp_hours_measured"], 20)
        self.assertEqual(
            alpha["raid_seat"],
            {"group": 1, "seat": "dps", "tree": "Frost", "approved": "Alpha"},
        )
        self.assertIsNone(alpha["top_problem"])
        self.assertTrue(alpha["top_problem_measured"])
        # A member the series read holds no rate for is null, never zero.
        other = rows_by_name(answer)["Alphab"]
        self.assertIsNone(other["xp_per_hour_24h"])
        self.assertIsNone(other["raid_seat"])
        self.assertIn("members.xp_per_hour_24h", answer["unknowns"])

    def test_old_and_v3_verdicts_agree_except_unmeasured_life(self):
        # (row facts, the old browser stateOf word, the v3 state key)
        cases = [
            ({"life": "ghost"}, "ghost", "ghost"),
            ({"life": "dead"}, "ghost", "dead"),
            (
                {"stuck": True, "blocker": "Waiting", "since": NOW - 60},
                "stuck",
                "stuck",
            ),
            ({}, "online", "online"),
            ({"online": False}, "offline", "offline"),
            ({"online": False, "life": None}, "offline", "unknown"),
        ]
        names = ["Casea", "Caseb", "Casec", "Cased", "Casee", "Casef"]
        members = [
            member(name, **facts)
            for name, (facts, _o, _v) in zip(names, cases, strict=True)
        ]
        answer = build(context(gear=full_gear(names)), roster=roster_payload(members))
        got = rows_by_name(answer)
        for name, (_facts, old, v3) in zip(names, cases, strict=True):
            self.assertEqual(got[name]["state"]["key"], v3, (name, old))
        self.assertEqual(got["Casef"]["state"]["tone"], "unknown")
        self.assertIn("members.life", answer["unknowns"])

    def test_problems_are_server_ranked(self):
        members = [
            member("Ghosty", life="ghost", stuck=True, blocker="Held"),
            member("Held", stuck=True, blocker="No bag room", since=NOW - 900),
            member("Bare"),
            member("Clean"),
        ]
        gear = full_gear(["Ghosty", "Held", "Clean"]) + [
            gear_row("Bare", slot=None, item_level=None)
        ]
        answer = build(context(gear=gear), roster=roster_payload(members))
        got = rows_by_name(answer)
        self.assertEqual(got["Ghosty"]["top_problem"]["kind"], "ghost")
        self.assertEqual(got["Held"]["top_problem"]["kind"], "stuck")
        self.assertEqual(got["Held"]["top_problem"]["label"], "No bag room")
        self.assertEqual(got["Held"]["top_problem"]["since"], NOW - 900)
        self.assertEqual(got["Bare"]["top_problem"]["kind"], "gear")
        self.assertIn("no weapon", got["Bare"]["top_problem"]["label"])
        # Nothing worn is no item level, never 0.0.
        self.assertIsNone(got["Bare"]["item_level"])
        self.assertIsNone(got["Clean"]["top_problem"])

    def test_a_shared_family_blocker_is_stated_once(self):
        blocker = "No quest, level or gear change for the family for 3 hours."
        members = [
            member(
                "Alpha",
                family="Alpha",
                lead=True,
                stuck=True,
                blocker=blocker,
                since=NOW - 3600,
            ),
            member(
                "Alphab", family="Alpha", stuck=True, blocker=blocker, since=NOW - 3600
            ),
            member("Other"),
        ]
        stall = {
            "leader": "Alpha",
            "members": ["Alpha", "Alphab"],
            "since": NOW - 3600,
            "blocker": blocker,
        }
        answer = build(
            context(gear=full_gear(["Alpha", "Alphab", "Other"])),
            roster=roster_payload(members, stalls=[stall]),
        )
        shared = answer["data"]["shared_blockers"]
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0]["label"], blocker)
        self.assertEqual(shared[0]["members"], ["Alpha", "Alphab"])
        self.assertEqual(json.dumps(answer).count(blocker), 1)
        for name in ("Alpha", "Alphab"):
            problem = rows_by_name(answer)[name]["top_problem"]
            self.assertEqual(problem["kind"], "stalled_family")
            self.assertEqual(problem["shared_id"], shared[0]["id"])

    def test_unmeasured_facts_are_null_not_zero(self):
        members = [
            member("Alpha", level=0, **{"class": ""}, zone="", life=None, online=False)
        ]
        answer = build(context(gear=[]), roster=roster_payload(members))
        alpha = rows_by_name(answer)["Alpha"]
        self.assertIsNone(alpha["level"])
        self.assertIsNone(alpha["class"])
        self.assertIsNone(alpha["zone"])
        self.assertIsNone(alpha["gear"])
        self.assertFalse(alpha["top_problem_measured"])

    def test_failed_gear_keeps_rows_and_names_the_unknown(self):
        answer = build(context(gear=OSError("synthetic gear failure")))
        self.assertTrue(answer["partial"])
        self.assertEqual(answer["sources"]["gear"]["state"], "failed")
        self.assertEqual(len(answer["data"]["members"]), 2)
        self.assertIsNone(rows_by_name(answer)["Alpha"]["item_level"])
        self.assertFalse(rows_by_name(answer)["Alpha"]["top_problem_measured"])
        self.assertIn("members.gear", answer["unknowns"])
        self.assertNotIn("synthetic gear failure", json.dumps(answer))

    def test_one_failed_series_guild_keeps_the_other(self):
        members = [member("Alpha"), member("Beta", guild="Betaguild")]
        gear = full_gear(["Alpha"]) + full_gear(["Beta"], guild="Betaguild")
        ctx = context(gear=gear, families=FakeFamilies(("Alphaguild", "Betaguild")))
        answer = build(
            ctx,
            roster=roster_payload(members),
            series={"Betaguild": OSError("synthetic series failure")},
        )
        self.assertTrue(answer["partial"])
        self.assertEqual(answer["sources"]["series"]["state"], "partial")
        self.assertEqual(rows_by_name(answer)["Alpha"]["xp_per_hour_24h"], 1200)
        self.assertIsNone(rows_by_name(answer)["Beta"]["xp_per_hour_24h"])

    def test_a_failed_roster_invents_nobody(self):
        with self.assertRaises(OSError):
            build(roster=OSError("synthetic roster failure"))

    def test_approved_name_wins_over_the_name_before_a_rename(self):
        seat = raidteams.Seat("Alpha", "Oldname", 8, "Frost", "dps", "Human", False)
        members = [member("Alpha"), member("Oldname")]
        answer = build(
            context(gear=full_gear(["Alpha", "Oldname"])),
            roster=roster_payload(members),
            groups={"Alphaguild": ((seat,),)},
        )
        self.assertIsNotNone(rows_by_name(answer)["Alpha"]["raid_seat"])
        self.assertIsNone(rows_by_name(answer)["Oldname"]["raid_seat"])


class OverviewTest(unittest.TestCase):
    def test_overview_reuses_the_roster_row_without_tab_payloads(self):
        with sources():
            code, answer = members_api.member_overview({"id": ["alpha"]}, context())
        self.assertEqual(code, 200)
        self.assertEqual(answer["data"]["member"]["name"], "Alpha")
        self.assertNotIn("quests", json.dumps(answer["data"]))
        self.assertNotIn("bags", json.dumps(answer["data"]))

    def test_overview_validates_the_name_and_the_roster(self):
        with sources():
            self.assertEqual(
                members_api.member_overview({"id": ["a/b"]}, context())[0], 400
            )
            self.assertEqual(
                members_api.member_overview({"id": ["Nobody"]}, context())[0], 404
            )

    def test_routes_are_discovered(self):
        self.assertIn("/api/v3/members", apiv3.ROUTES)
        self.assertIn("/api/v3/members/{id}", apiv3.ROUTES)


class MeasurementTest(unittest.TestCase):
    def test_v3_is_one_read_and_smaller_than_the_current_shapes(self):
        names = ["Member" + chr(97 + i // 26) + chr(97 + i % 26) for i in range(172)]
        members = [
            member(name, guild="Alphaguild" if i < 86 else "Betaguild")
            for i, name in enumerate(names)
        ]
        roster = roster_payload(members)
        gear_rows = full_gear(names[:86]) + full_gear(names[86:], guild="Betaguild")
        rates = {
            name: {"xp_per_hour_24h": 1000, "xp_hours_measured": 20} for name in names
        }
        series = {
            guild: series_payload(guild, rates=rates)
            for guild in ("Alphaguild", "Betaguild")
        }
        current = {
            "roster": roster,
            "guildgear": guildgear.build([dict(r) for r in gear_rows]),
            "series": series,
            "spectate": {"members": []},
            "operator": {"enabled": False},
        }
        ctx = context(
            gear=gear_rows, families=FakeFamilies(("Alphaguild", "Betaguild"))
        )
        answer = build(ctx, roster=roster, series=series)
        old_bytes = len(json.dumps(current, separators=(",", ":")).encode())
        new_bytes = len(json.dumps(answer, separators=(",", ":")).encode())
        # The current screen asks roster, guildgear, spectate, operator and
        # one series per guild: six reads for two guilds. v3 asks one.
        self.assertLess(new_bytes, old_bytes)
        self.assertEqual(len(answer["data"]["members"]), 172)


if __name__ == "__main__":
    unittest.main()
