"""GET /api/v3/now: one read-only Now answer with server verdicts.

The sources are the eye, the shared v2 roster, guild runs and the cached
Ragnaros read. These tests stand at the route and at the composition seam:
synthetic source payloads in, the envelope a page would draw out. Run rows
go through guildrun's own reads over a fake reader, so the batched boss kill
read is judged by the statement it asks and the rows it matches.
"""

import contextlib
import datetime
import gzip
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
    import map_server
    import readcache
    from apiv2._context import Context
    from apiv3 import now as now_api

NOW = 1_700_000_000


def setUpModule():
    # A failed source logs its traceback on purpose; the tests that fail one
    # on purpose do not need it printed.
    logging.getLogger("apiv3.now").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.now").disabled = False


FAMILIES = {
    "Alpha": ["Alpha", "Alphab", "Alphac", "Alphad", "Alphae"],
    "Beta": ["Beta", "Betab", "Betac", "Betad", "Betae"],
}
GUILDS = [
    {"name": "Alphaguild", "family": "Alpha"},
    {"name": "Betaguild", "family": "Beta"},
]


def stamp(at):
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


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


def roster_payload(members=None, stalls=(), families=None):
    if members is None:
        members = []
        for key, names in FAMILIES.items():
            guild = "Alphaguild" if key == "Alpha" else "Betaguild"
            members += [
                member(n, guild=guild, family=key, lead=i == 0)
                for i, n in enumerate(names)
            ]
    return {
        "members": members,
        "families": FAMILIES if families is None else families,
        "stalled_families": list(stalls),
        "checked_at": NOW,
        "basis": "synthetic",
    }


def eye_payload(states=("ON", "ON", "ON", "ON", "ON")):
    names = ("CHARACTER", "FAMILY", "PARTY", "GUILD", "REALM")
    return {
        "generated_at": stamp(NOW),
        "tiers": [
            {
                "tier": name,
                "state": state,
                "hue": "green",
                "value": "1",
                "headline": "%s headline." % name.title(),
                "switch": "",
            }
            for name, state in zip(names, states, strict=True)
        ],
        "strip": [
            {"label": "CHARACTERS", "value": "20"},
            {"label": "IN WORLD", "value": "10"},
            {"label": "FAMILIES", "value": "2"},
            {"label": "GUILDS", "value": "2"},
            {"label": "TIERS ON", "value": "5/5"},
        ],
        "honest": "Every tier is real.",
    }


def readiness_payload(guild="Alphaguild", open_seats=2):
    milestones = []
    for key in "ABCDEFGH":
        milestones.append(
            {
                "key": key,
                "label": "Milestone %s" % key,
                "rule": "the rule",
                "unit": "seats" if key in "ABCEF" else "other",
                "have": 30,
                "want": 40,
                "unread": 1,
                "seats_short": 9,
                "percent": 77,
                "measured": True,
                "blockers": (
                    [
                        {
                            "key": "open-seat",
                            "text": "open seat",
                            "seats_short": open_seats,
                            "names": [],
                        }
                    ]
                    if key == "A" and open_seats
                    else []
                ),
            }
        )
    return {
        "guild": guild,
        "seats": 40,
        "total": {"percent": 61, "counted": list("ABCEF"), "left_out": []},
        "milestones": milestones,
        "blockers": [
            {
                "key": "level-60",
                "text": "below level 60",
                "seats_short": 12,
                "names": ["Alphab"],
                "milestone": "C",
            },
            {
                "key": "open-seat",
                "text": "open seat",
                "seats_short": open_seats,
                "names": [],
                "milestone": "A",
            },
        ],
        "attempts": {"measured": True, "entered": 0, "killed": False},
        "checked_at": NOW - 30,
    }


def run_row(run_id=1, state="inside", **over):
    row = {
        "id": run_id,
        "guild": "Alphaguild",
        "band": "55-60",
        "composition": "1-1-3",
        "keyword": "deadmines",
        "tank": "Alpha",
        "members": (
            "Alpha:tank:warrior:60,Alphab:healer:priest:60,"
            "Alphac:damage:mage:60,Alphad:damage:rogue:60,"
            "Alphae:damage:hunter:60"
        ),
        "state": state,
        "outcome": "cleared" if state == "ended" else "",
        "why": "",
        "deaths": 1,
        "seconds_inside": 3600,
        "bosses_done": 2,
        "bosses_total": 7,
        "loot_items": 3,
        "loot_notable": 0,
        "ilvl_gained": 0,
        "levels_gained": 0,
        "prior_runs": 0,
        "prior_rate": None,
        "created_at": stamp(NOW - 3600),
        "ended_at": stamp(NOW - 600) if state == "ended" else None,
        "created_unix": NOW - 3600,
        "ended_unix": NOW - 600 if state == "ended" else None,
    }
    row.update(over)
    return row


def kill(member_name="Alpha", entry=644, at=NOW - 300, map_id=36):
    return {
        "member": member_name,
        "entry": entry,
        "name": "Boss %d" % entry,
        "map": map_id,
        "at": stamp(at),
    }


class FakeReader:
    """guildrun's run reads and the boss kill read, by statement shape."""

    def __init__(
        self,
        active=(),
        recent=(),
        kills=(),
        fail=False,
        kills_gone=False,
        runs_gone=False,
    ):
        self.active = list(active)
        self.recent = list(recent)
        self.kills = list(kills)
        self.fail = fail
        self.kills_gone = kills_gone
        self.runs_gone = runs_gone
        self.asked = []
        self._unavailable = []

    def unavailable(self):
        return self._unavailable

    def rows(self, sql, params=None, fallback="", what=""):
        self.asked.append((sql, params))
        if self.fail:
            raise OSError("synthetic run failure")
        if "boss_kill" in sql:
            if self.kills_gone:
                self._unavailable.append(what)
                return []
            return [dict(r) for r in self.kills]
        if self.runs_gone:
            # The guarded reader on a realm whose schema predates the run
            # table: an empty read, named in its unavailable list.
            self._unavailable.append(what)
            return []
        if "state IN" in sql:
            return [dict(r) for r in self.active]
        return [dict(r) for r in self.recent]


class FakeFamilies:
    def __init__(self, families=None, guilds=None, fail=False):
        self._families = FAMILIES if families is None else families
        self._guilds = GUILDS if guilds is None else guilds
        self.fail = fail

    def families(self):
        if self.fail:
            raise OSError("synthetic shell failure")
        return {k: list(v) for k, v in self._families.items()}

    def guilds(self):
        if self.fail:
            raise OSError("synthetic shell failure")
        return [dict(g) for g in self._guilds]


def context(reader=None, eye=None, families=None, shared=None):
    return Context(
        read=reader if reader is not None else FakeReader(),
        server=SimpleNamespace(
            eye_reading=(
                eye if callable(eye) else (lambda rd=None: eye or eye_payload())
            )
        ),
        families=families if families is not None else FakeFamilies(),
        shared=shared,
    )


@contextlib.contextmanager
def sources(roster=None, readiness=None, approved=("Alphaguild", "Betaguild")):
    """The roster and Ragnaros reads, answered from synthetic payloads.

    `roster` may be an exception. `readiness` maps guild to a payload or an
    exception; a guild it does not name gets the default payload.
    """
    ready = readiness or {}

    def roster_read(_query, _ctx):
        if isinstance(roster, BaseException):
            raise roster
        return 200, roster if roster is not None else roster_payload()

    def ragnaros_read(query, _ctx):
        guild = query["guild"][0]
        got = ready.get(guild)
        if isinstance(got, BaseException):
            raise got
        if isinstance(got, int):
            return got, {"error": "no such guild"}
        return 200, got if got is not None else readiness_payload(guild)

    with (
        mock.patch.object(now_api.members, "roster", roster_read),
        mock.patch.object(now_api.ragnaros_read, "ragnaros", ragnaros_read),
        mock.patch.object(now_api.raidteams, "GROUPS", {name: () for name in approved}),
    ):
        yield


def build(ctx=None, at=NOW, **kw):
    with sources(**kw):
        return now_api.build_now(ctx or context(), at)


class TheRoute(unittest.TestCase):
    def test_the_route_is_served_and_an_unknown_v3_path_is_a_404(self):
        self.assertIn("/api/v3/now", apiv3.ROUTES)
        code, payload = apiv3.handle("/api/v3/nope", {}, context())
        self.assertEqual(code, 404)
        self.assertEqual(
            payload["endpoints"],
            [
                "/api/v3/attention",
                "/api/v3/chat",
                "/api/v3/clips",
                "/api/v3/council",
                "/api/v3/economy",
                "/api/v3/feed",
                "/api/v3/guildbank",
                "/api/v3/loot",
                "/api/v3/map",
                "/api/v3/now",
                "/api/v3/server",
                "/api/v3/test-raids",
            ],
        )

    def test_a_healthy_now_is_one_envelope_with_shell_facts(self):
        reader = FakeReader(
            active=[run_row(1)],
            recent=[run_row(1), run_row(2, state="ended")],
            kills=[kill(entry=644), kill(entry=643, at=NOW - 200)],
        )
        got = build(context(reader))
        self.assertEqual(
            set(got),
            {"generated_at", "version", "partial", "sources", "unknowns", "data"},
        )
        self.assertEqual(got["generated_at"], NOW)
        self.assertFalse(got["partial"])
        self.assertEqual(
            set(got["data"]),
            {
                "shell",
                "realm",
                "attention",
                "attention_total",
                "guilds",
                "runs",
                "families",
                "recent_runs",
            },
        )
        self.assertEqual(
            got["data"]["shell"]["families"][0],
            {"key": "Alpha", "names": FAMILIES["Alpha"]},
        )
        self.assertEqual(got["data"]["shell"]["guilds"], GUILDS)
        self.assertEqual(got["data"]["realm"]["verdict"]["tone"], "ok")
        self.assertEqual(
            [g["name"] for g in got["data"]["guilds"]], ["Alphaguild", "Betaguild"]
        )
        guild = got["data"]["guilds"][0]
        self.assertEqual(guild["size"], 5)
        self.assertEqual(guild["at_60"], 5)
        self.assertEqual(guild["active_runs"], 1)
        self.assertEqual(guild["readiness"]["placed"], 38)
        self.assertNotIn("ready", guild["readiness"])
        self.assertEqual(guild["readiness"]["top_blocker"]["key"], "level-60")
        self.assertEqual(len(guild["readiness"]["milestones"]), 8)
        self.assertEqual([r["id"] for r in got["data"]["runs"]], [1])
        self.assertEqual([r["id"] for r in got["data"]["recent_runs"]], [2])
        self.assertEqual(got["data"]["attention"], [])
        for source in got["sources"].values():
            self.assertIn("state", source)
            self.assertIn("checked_at", source)

    def test_an_empty_realm_answers_empty_sections_not_a_failure(self):
        ctx = context(
            FakeReader(),
            eye=eye_payload(("OFF", "OFF", "OFF", "OFF", "OFF")),
            families=FakeFamilies({}, []),
        )
        got = build(ctx, roster=roster_payload([], families={}), approved=())
        self.assertFalse(got["partial"])
        self.assertEqual(got["data"]["guilds"], [])
        self.assertEqual(got["data"]["families"], [])
        self.assertEqual(got["data"]["runs"], [])
        self.assertEqual(got["data"]["realm"]["verdict"]["tone"], "bad")

    def test_the_version_ignores_the_clock_and_moves_with_the_data(self):
        one = build(at=NOW)
        two = build(at=NOW + 120)
        self.assertNotEqual(one["generated_at"], two["generated_at"])
        self.assertEqual(one["version"], two["version"])
        members = roster_payload()["members"]
        members[0] = dict(members[0], level=59)
        moved = build(roster=roster_payload(members))
        self.assertNotEqual(one["version"], moved["version"])
        self.assertEqual(len(one["version"]), 64)

    def test_the_version_ignores_a_runs_seconds_inside_snapshot(self):
        def at(seconds):
            reader = FakeReader(
                active=[
                    run_row(
                        1,
                        bosses_done=1,
                        seconds_inside=seconds,
                        created_at=stamp(NOW - 600),
                    )
                ],
                kills=[kill(at=NOW - 300)],
            )
            return build(context(reader))

        one, two = at(500), at(560)
        self.assertNotEqual(
            one["data"]["runs"][0]["seconds_inside"],
            two["data"]["runs"][0]["seconds_inside"],
        )
        self.assertEqual(one["version"], two["version"])

    def test_the_realm_verdict_is_the_worst_tier(self):
        ctx = context(eye=eye_payload(("ON", "PARTIAL", "ON", "OFF", "PARTIAL")))
        realm = build(ctx)["data"]["realm"]
        self.assertEqual(realm["verdict"]["tone"], "bad")
        self.assertEqual(realm["worst_tier"]["tier"], "GUILD")
        ctx = context(eye=eye_payload(("ON", "PARTIAL", "ON", "ON", "ON")))
        self.assertEqual(build(ctx)["data"]["realm"]["verdict"]["tone"], "warn")


class Attention(unittest.TestCase):
    def test_a_stalled_family_is_one_row_for_its_leader_and_followers(self):
        members = roster_payload()["members"]
        for row in members[:5]:
            row.update(stuck=True, blocker="held", since=NOW - 7200, stuck_kind="stall")
        stall = {
            "leader": "Alpha",
            "members": FAMILIES["Alpha"],
            "since": NOW - 7200,
            "blocker": "No quest, level or gear change for the family.",
        }
        got = build(roster=roster_payload(members, stalls=[stall]))
        self.assertEqual(got["data"]["attention_total"], 1)
        row = got["data"]["attention"][0]
        self.assertEqual(row["kind"], "stalled_family")
        self.assertEqual(row["subject"], "Alpha")
        self.assertEqual(row["zone"], "Test Zone")
        family = got["data"]["families"][0]
        self.assertTrue(family["stalled"])
        self.assertEqual(family["verdict"]["tone"], "bad")

    def test_a_ghost_needs_a_measured_life(self):
        members = roster_payload()["members"]
        members[5].update(life="ghost", zone="Dusk Hollow")
        members[6].update(life=None, online=False)
        got = build(roster=roster_payload(members))
        ghosts = [r for r in got["data"]["attention"] if r["kind"] == "ghost"]
        self.assertEqual([r["subject"] for r in ghosts], ["Beta"])
        self.assertEqual(ghosts[0]["zone"], "Dusk Hollow")
        self.assertEqual(got["data"]["guilds"][1]["ghosts"], 1)

    def test_attention_is_ranked_deduped_and_capped(self):
        members = [
            member(
                "Stuck%s" % chr(ord("a") + i),
                stuck=True,
                blocker="held",
                since=NOW - (i + 1) * 3600,
                stuck_kind="hold",
            )
            for i in range(20)
        ]
        members.append(dict(members[0]))  # one name twice is one problem
        got = build(roster=roster_payload(members, families={}))
        self.assertEqual(got["data"]["attention_total"], 20)
        self.assertEqual(len(got["data"]["attention"]), 12)
        sinces = [r["since"] for r in got["data"]["attention"]]
        self.assertEqual(sinces, sorted(sinces))

    def test_the_attention_read_answers_every_row_of_the_same_build(self):
        members = [
            member("Stuck%02d" % i, stuck=True, blocker="held", since=NOW - i)
            for i in range(20)
        ]
        members.append(member("Gone", life="ghost", level=41))
        with sources(roster=roster_payload(members, families={})):
            whole = now_api.build_all(context(), NOW)
        got = now_api.attention_page(whole)["data"]
        self.assertEqual(
            set(got),
            {"attention", "attention_total", "families", "runs", "recent_runs"},
        )
        self.assertEqual(len(got["attention"]), 21)
        self.assertEqual(got["attention_total"], 21)
        self.assertEqual(
            now_api.now_page(whole)["data"]["attention"], got["attention"][:12]
        )
        ghost = got["attention"][-1]
        self.assertEqual((ghost["class"], ghost["level"]), ("Mage", 41))

    def test_both_routes_share_one_build(self):
        with sources():
            code, now_got = apiv3.handle("/api/v3/now", {}, context())
            self.assertEqual(code, 200)
            code, got = apiv3.handle("/api/v3/attention", {}, context())
        self.assertEqual(code, 200)
        self.assertEqual(got["data"]["attention"], now_got["data"]["attention"])

    def test_an_unread_attention_stays_null_on_both_routes(self):
        whole = {
            "data": dict.fromkeys(
                ("attention", "attention_total", "families", "runs", "recent_runs")
            )
        }
        self.assertIsNone(now_api.now_page(whole)["data"]["attention"])
        self.assertIsNone(now_api.attention_page(whole)["data"]["attention"])

    def test_a_dead_member_warns_its_family_and_gets_a_row(self):
        members = roster_payload()["members"]
        members[1].update(life="dead", zone="Ashen Vale")
        got = build(roster=roster_payload(members))
        self.assertEqual(got["data"]["families"][0]["verdict"]["tone"], "warn")
        rows = [r for r in got["data"]["attention"] if r["subject"] == "Alphab"]
        self.assertEqual([r["kind"] for r in rows], ["dead"])
        self.assertEqual(rows[0]["zone"], "Ashen Vale")

    def test_a_family_missing_its_leader_is_not_moving(self):
        members = roster_payload()["members"][1:]
        got = build(roster=roster_payload(members))
        family = got["data"]["families"][0]
        self.assertEqual(family["leader"], "Alpha")
        self.assertEqual(family["verdict"]["tone"], "unknown")

    def test_a_family_with_an_unmeasured_life_is_not_moving(self):
        members = roster_payload()["members"]
        members[1].update(life=None, online=False)
        got = build(roster=roster_payload(members))
        self.assertEqual(got["data"]["families"][0]["verdict"]["tone"], "unknown")

    def test_a_ghost_or_corpse_in_a_stalled_family_is_the_familys_row(self):
        members = roster_payload()["members"]
        members[1].update(life="ghost")
        members[2].update(life="dead")
        stall = {
            "leader": "Alpha",
            "members": FAMILIES["Alpha"],
            "since": NOW - 7200,
            "blocker": "No quest, level or gear change for the family.",
        }
        got = build(roster=roster_payload(members, stalls=[stall]))
        self.assertEqual(got["data"]["attention_total"], 1)
        self.assertEqual(got["data"]["attention"][0]["kind"], "stalled_family")

    def test_a_dead_or_ghost_stuck_member_emits_stuck_with_life_context(self):
        members = roster_payload()["members"]
        members[1].update(
            life="dead",
            zone="Stranglethorn Vale",
            stuck=True,
            stuck_kind="death-loop",
            blocker="Died 6 times in 18m",
            step="Dying in Stranglethorn Vale",
            since=NOW - 5400,
        )
        members[5].update(
            life="ghost",
            zone="Scarlet Monastery",
            stuck=True,
            stuck_kind="run-wipe",
            blocker="4 wipes in 22m on Herod",
            step="Run wipe in Scarlet Monastery",
            since=NOW - 2520,
        )
        members[6].update(
            life="alive",
            zone="",
            stuck=True,
            stuck_kind="class quest",
            blocker="Trainer refused spell",
            step="Waiting on class quest",
            since=NOW - 1500,
        )
        got = build(roster=roster_payload(members))
        by_subject = {r["subject"]: r for r in got["data"]["attention"]}
        self.assertEqual(got["data"]["attention_total"], 3)

        dead_stuck = by_subject["Alphab"]
        self.assertEqual(dead_stuck["kind"], "stuck")
        self.assertEqual(dead_stuck["stuck_kind"], "death-loop")
        self.assertEqual(dead_stuck["zone"], "Stranglethorn Vale")
        self.assertEqual(dead_stuck["problem"], "Died 6 times in 18m")
        self.assertEqual(dead_stuck["since"], NOW - 5400)
        self.assertEqual(dead_stuck["life"], "dead")

        ghost_stuck = by_subject["Beta"]
        self.assertEqual(ghost_stuck["kind"], "stuck")
        self.assertEqual(ghost_stuck["stuck_kind"], "run-wipe")
        self.assertEqual(ghost_stuck["zone"], "Scarlet Monastery")
        self.assertEqual(ghost_stuck["problem"], "4 wipes in 22m on Herod")
        self.assertEqual(ghost_stuck["since"], NOW - 2520)
        self.assertEqual(ghost_stuck["life"], "ghost")

        alive_stuck = by_subject["Betab"]
        self.assertEqual(alive_stuck["kind"], "stuck")
        self.assertEqual(alive_stuck["stuck_kind"], "class quest")
        self.assertIsNone(alive_stuck["zone"])
        self.assertEqual(alive_stuck["problem"], "Trainer refused spell")
        self.assertNotIn("life", alive_stuck)

    def test_family_members_carry_sparse_stuck_metadata_only_when_stuck(self):
        members = roster_payload()["members"]
        members[0].update(
            stuck=True,
            stuck_kind="hold",
            blocker="Waiting for a vendor",
            since=NOW - 3600,
            follows="",
        )
        members[1].update(
            stuck=True,
            stuck_kind="hold",
            blocker="Waiting for Alpha",
            since=NOW - 3600,
            follows="Alpha",
        )
        got = build(roster=roster_payload(members))
        fam_members = {
            row["name"]: row for row in got["data"]["families"][0]["members"]
        }

        lead = fam_members["Alpha"]
        self.assertTrue(lead["stuck"])
        self.assertEqual(lead["stuck_kind"], "hold")
        self.assertEqual(lead["since"], NOW - 3600)
        self.assertNotIn("follows", lead)

        follower = fam_members["Alphab"]
        self.assertTrue(follower["stuck"])
        self.assertEqual(follower["stuck_kind"], "hold")
        self.assertEqual(follower["since"], NOW - 3600)
        self.assertEqual(follower["follows"], "Alpha")

        healthy = fam_members["Alphac"]
        for key in ("stuck", "stuck_kind", "since", "follows"):
            self.assertNotIn(key, healthy)

    def test_stuck_attention_ranks_ahead_of_ordinary_dead_or_ghost(self):
        members = roster_payload()["members"]
        members[1].update(life="dead")
        members[5].update(life="ghost")
        members[6].update(stuck=True, blocker="held", since=NOW - 1200)
        got = build(roster=roster_payload(members))
        kinds = [r["kind"] for r in got["data"]["attention"]]
        self.assertEqual(kinds[0], "stuck")
        self.assertEqual(set(kinds[1:]), {"dead", "ghost"})

    def test_family_verdict_prioritizes_stuck_over_dead_or_ghost(self):
        members = roster_payload()["members"]
        members[1].update(
            life="dead", stuck=True, blocker="Death loop", since=NOW - 1800
        )
        members[5].update(life="ghost")
        members[6].update(stuck=True, blocker="Held", since=NOW - 900)
        got = build(roster=roster_payload(members))
        self.assertEqual(
            got["data"]["families"][0]["verdict"],
            {"tone": "warn", "label": "A member is stuck"},
        )
        self.assertEqual(
            got["data"]["families"][1]["verdict"],
            {"tone": "warn", "label": "A member is stuck"},
        )

    def test_a_dead_and_stuck_member_in_a_stalled_family_is_still_subsumed(self):
        members = roster_payload()["members"]
        members[1].update(
            life="dead", stuck=True, blocker="Death loop", since=NOW - 1800
        )
        members[2].update(
            life="ghost", stuck=True, blocker="Run wipe", since=NOW - 1200
        )
        stall = {
            "leader": "Alpha",
            "members": FAMILIES["Alpha"],
            "since": NOW - 7200,
            "blocker": "No quest, level or gear change for the family.",
        }
        got = build(roster=roster_payload(members, stalls=[stall]))
        self.assertEqual(got["data"]["attention_total"], 1)
        self.assertEqual(got["data"]["attention"][0]["kind"], "stalled_family")

    def test_a_total_one_failed_source_could_grow_is_null(self):
        members = roster_payload()["members"]
        members[5].update(stuck=True, blocker="held", since=NOW - 3600)
        got = build(context(FakeReader(fail=True)), roster=roster_payload(members))
        self.assertEqual(len(got["data"]["attention"]), 1)
        self.assertIsNone(got["data"]["attention_total"])
        reader = FakeReader(active=[run_row(1, bosses_done=0)])
        got = build(context(reader), roster=OSError("synthetic roster failure"))
        self.assertEqual(got["data"]["attention"][0]["kind"], "run")
        self.assertIsNone(got["data"]["attention_total"])


class Runs(unittest.TestCase):
    def one(self, row=None, kills=(), at=NOW, **reader_kw):
        reader = FakeReader(active=[row or run_row(1)], kills=list(kills), **reader_kw)
        return build(context(reader), at=at), reader

    def test_named_kills_are_matched_by_member_map_and_window(self):
        kills = [
            kill(entry=644, at=NOW - 900),
            kill(entry=644, at=NOW - 800),  # the same boss named twice
            kill(entry=643, at=NOW - 300),
            kill(entry=646, at=NOW - 200, map_id=43),  # another map
            kill("Outsider", entry=647, at=NOW - 100),  # not in the party
            kill(entry=639, at=NOW - 7200),  # before the run
        ]
        got, reader = self.one(kills=kills)
        run = got["data"]["runs"][0]
        self.assertEqual(run["named_bosses"], 2)
        self.assertEqual(run["last_boss_at"], NOW - 300)
        self.assertFalse(run["unverified"])
        asked = [sql for sql, _ in reader.asked if "boss_kill" in sql]
        self.assertEqual(len(asked), 1, "one batched boss kill read")

    def test_a_count_no_named_kill_accounts_for_is_unverified(self):
        got, _ = self.one(row=run_row(1, bosses_done=3), kills=[kill()])
        run = got["data"]["runs"][0]
        self.assertTrue(run["unverified"])
        self.assertEqual(run["verdict"]["tone"], "warn")
        self.assertEqual(got["data"]["attention"][0]["kind"], "run")

    def test_no_boss_total_is_null_never_zero(self):
        got, _ = self.one(row=run_row(1, bosses_done=0, bosses_total=0))
        run = got["data"]["runs"][0]
        self.assertIsNone(run["bosses_total"])
        self.assertIn("runs.1.bosses_total", got["unknowns"])

    def test_the_stale_boss_thresholds(self):
        for age, tone in ((1500, "ok"), (1501, "warn"), (2400, "warn"), (2401, "bad")):
            with self.subTest(age=age):
                got, _ = self.one(
                    row=run_row(1, bosses_done=1, created_at=stamp(NOW - 7200)),
                    kills=[kill(at=NOW - age)],
                )
                self.assertEqual(got["data"]["runs"][0]["verdict"]["tone"], tone)

    def test_an_unreadable_kill_table_is_unknown_not_no_kills(self):
        got, _ = self.one(kills_gone=True)
        run = got["data"]["runs"][0]
        self.assertIsNone(run["named_bosses"])
        self.assertIsNone(run["last_boss_at"])
        self.assertIsNone(run["unverified"])
        self.assertEqual(run["verdict"]["tone"], "unknown")

    def test_a_door_with_no_known_map_names_no_bosses(self):
        got, _ = self.one(row=run_row(1, keyword="nowhere"), kills=[kill()])
        self.assertIsNone(got["data"]["runs"][0]["named_bosses"])

    def test_more_named_kills_than_the_count_is_unverified_too(self):
        got, _ = self.one(
            row=run_row(1, bosses_done=1),
            kills=[kill(entry=644), kill(entry=643, at=NOW - 200)],
        )
        run = got["data"]["runs"][0]
        self.assertEqual(run["named_bosses"], 2)
        self.assertTrue(run["unverified"])
        self.assertEqual(run["verdict"]["tone"], "warn")

    def test_a_kill_row_naming_no_creature_names_no_boss_and_no_time(self):
        got, _ = self.one(
            row=run_row(1, bosses_done=0, created_at=stamp(NOW - 600)),
            kills=[kill(entry=0, at=NOW - 60)],
        )
        run = got["data"]["runs"][0]
        self.assertEqual(run["named_bosses"], 0)
        self.assertIsNone(run["last_boss_at"])
        self.assertEqual(run["verdict"]["tone"], "unknown")

    def test_a_cleared_run_is_green_only_when_its_kills_verify(self):
        cases = {
            # The count and the named kills agree.
            "ok": ([kill(entry=644, at=NOW - 900), kill(entry=643, at=NOW - 700)], {}),
            # A count no named kill accounts for.
            "warn": ([], {}),
            # No kill table to measure against at all.
            "unknown": ([], {"kills_gone": True}),
        }
        for tone, (kills, reader_kw) in cases.items():
            with self.subTest(tone=tone):
                reader = FakeReader(
                    recent=[run_row(2, state="ended")], kills=kills, **reader_kw
                )
                run = build(context(reader))["data"]["recent_runs"][0]
                self.assertEqual(run["verdict"]["tone"], tone)

    def test_a_cleared_run_with_no_count_and_no_kill_is_unverified(self):
        # A cleared run's last boss is down whatever its count says (the v2
        # run page's rule), so zero and zero do not verify each other.
        reader = FakeReader(recent=[run_row(2, state="ended", bosses_done=0)])
        run = build(context(reader))["data"]["recent_runs"][0]
        self.assertTrue(run["unverified"])
        self.assertEqual(run["verdict"]["tone"], "warn")

    def test_no_named_boss_yet_ages_from_when_the_run_was_formed(self):
        for age, tone in ((1500, "unknown"), (1501, "warn"), (2401, "bad")):
            with self.subTest(age=age):
                got, _ = self.one(
                    row=run_row(1, bosses_done=0, created_at=stamp(NOW - age))
                )
                run = got["data"]["runs"][0]
                self.assertEqual(run["verdict"]["tone"], tone)
                if tone != "unknown":
                    self.assertEqual(got["data"]["attention"][0]["kind"], "run")

    def test_a_run_inside_past_the_lost_bound_needs_attention_unmeasured(self):
        # guildrun ends a run still inside 300 minutes after it was formed;
        # one still drawn past that bound is not merely unmeasured.
        got, _ = self.one(
            row=run_row(1, created_at=stamp(NOW - 301 * 60)), kills_gone=True
        )
        self.assertEqual(got["data"]["runs"][0]["verdict"]["tone"], "bad")
        self.assertEqual(got["data"]["attention"][0]["kind"], "run")

    def test_a_run_queued_past_the_lost_bound_needs_attention(self):
        got, _ = self.one(row=run_row(1, state="queued", created_at=stamp(NOW - 600)))
        self.assertEqual(got["data"]["runs"][0]["verdict"]["tone"], "neutral")
        got, _ = self.one(
            row=run_row(1, state="queued", created_at=stamp(NOW - 181 * 60))
        )
        self.assertEqual(got["data"]["runs"][0]["verdict"]["tone"], "bad")
        self.assertEqual(got["data"]["attention"][0]["kind"], "run")

    def test_a_run_table_this_realm_lacks_fails_the_runs_section(self):
        got = build(context(FakeReader(runs_gone=True)))
        self.assertTrue(got["partial"])
        self.assertEqual(got["sources"]["runs"]["state"], "failed")
        self.assertIsNone(got["data"]["runs"])
        self.assertIsNone(got["data"]["recent_runs"])
        self.assertIsNone(got["data"]["guilds"][0]["active_runs"])

    def test_counts_never_recorded_are_null_and_unverified_is_null(self):
        got, _ = self.one(
            row=run_row(
                1,
                bosses_done=0,
                bosses_total=0,
                deaths=0,
                seconds_inside=0,
                created_at=stamp(NOW - 600),
            )
        )
        run = got["data"]["runs"][0]
        for field in ("bosses_done", "bosses_total", "deaths", "seconds_inside"):
            self.assertIsNone(run[field], field)
            self.assertIn("runs.1.%s" % field, got["unknowns"])
        self.assertIsNone(run["unverified"])

    def test_a_queued_run_with_no_start_is_unknown_not_neutral(self):
        got, _ = self.one(row=run_row(1, state="queued", created_at=""))
        self.assertEqual(got["data"]["runs"][0]["verdict"]["tone"], "unknown")

    def test_a_non_numeric_kill_row_names_no_boss_and_never_raises(self):
        bad = kill()
        bad.update(entry="x", map="y")
        got, _ = self.one(
            row=run_row(1, bosses_done=0, created_at=stamp(NOW - 600)), kills=[bad]
        )
        self.assertEqual(got["data"]["runs"][0]["named_bosses"], 0)

    def test_a_cut_kill_read_names_its_window_unknown(self):
        got, _ = self.one(kills=[kill(entry=1000 + n) for n in range(5000)])
        self.assertIsNone(got["data"]["runs"][0]["named_bosses"])
        self.assertIn("runs.boss_kills_window", got["unknowns"])
        self.assertIn("runs.1.last_boss_at", got["unknowns"])

    def test_a_full_recent_window_that_cannot_fill_recent_is_named(self):
        reader = FakeReader(recent=[run_row(n + 1) for n in range(60)])
        got = build(context(reader))
        self.assertEqual(got["data"]["recent_runs"], [])
        self.assertIn("recent_runs.window", got["unknowns"])

    def test_null_attention_guild_and_level_paths_are_named(self):
        got = build(context(FakeReader(fail=True)))
        self.assertIn("attention_total", got["unknowns"])
        self.assertIn("guilds.Alphaguild.active_runs", got["unknowns"])
        got = build(context(FakeReader(fail=True)), roster=OSError("down"))
        self.assertIn("attention", got["unknowns"])
        self.assertIn("attention_total", got["unknowns"])
        members = roster_payload()["members"]
        for row in members:
            row["level"] = 0
        got = build(roster=roster_payload(members))
        self.assertIn("guilds.Alphaguild.levels", got["unknowns"])
        self.assertIn("families.Alpha.levels", got["unknowns"])

    def test_an_unmeasured_placed_count_is_named(self):
        payload = readiness_payload()
        payload["milestones"][0]["measured"] = False
        got = build(readiness={"Alphaguild": payload})
        self.assertIsNone(got["data"]["guilds"][0]["readiness"]["placed"])
        self.assertIn("guilds.Alphaguild.readiness.placed", got["unknowns"])
        payload = readiness_payload()
        del payload["milestones"][0]["blockers"][0]["seats_short"]
        got = build(readiness={"Alphaguild": payload})
        self.assertIsNone(got["data"]["guilds"][0]["readiness"]["placed"])


class Partial(unittest.TestCase):
    def test_one_failed_source_nulls_its_section_and_says_no_more(self):
        def down(rd=None):
            raise OSError("synthetic secret detail")

        got = build(context(eye=down))
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["realm"])
        self.assertIsNotNone(got["data"]["guilds"])
        self.assertEqual(got["sources"]["eye"]["state"], "failed")
        self.assertNotIn("synthetic secret detail", json.dumps(got))

    def test_a_failed_run_read_nulls_runs_and_the_guild_run_count(self):
        got = build(context(FakeReader(fail=True)))
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["runs"])
        self.assertIsNone(got["data"]["recent_runs"])
        self.assertIsNone(got["data"]["guilds"][0]["active_runs"])

    def test_no_approved_raid_is_null_and_not_a_failure(self):
        got = build(approved=("Alphaguild",))
        self.assertIsNone(got["data"]["guilds"][1]["readiness"])
        self.assertEqual(
            got["sources"]["readiness"]["guilds"]["Betaguild"]["state"], "none"
        )
        self.assertFalse(got["partial"])
        # No approved raid is a fact about the realm, not an unmeasured path.
        self.assertNotIn("guilds.Betaguild.readiness", got["unknowns"])

    def test_a_failed_readiness_and_an_unmeasured_run_are_unknowns(self):
        reader = FakeReader(active=[run_row(1, created_at="")])
        got = build(
            context(reader), readiness={"Betaguild": OSError("synthetic detail")}
        )
        self.assertIn("guilds.Betaguild.readiness", got["unknowns"])
        for field in ("named_bosses", "unverified", "started_at"):
            self.assertIn("runs.1.%s" % field, got["unknowns"])

    def test_one_guilds_readiness_failure_keeps_the_other(self):
        got = build(readiness={"Betaguild": OSError("synthetic detail")})
        self.assertTrue(got["partial"])
        self.assertIsNotNone(got["data"]["guilds"][0]["readiness"])
        self.assertIsNone(got["data"]["guilds"][1]["readiness"])
        self.assertEqual(
            got["sources"]["readiness"]["guilds"]["Betaguild"]["state"], "failed"
        )
        self.assertNotIn("synthetic detail", json.dumps(got))

    def test_a_readiness_refusal_is_a_failure_not_a_payload(self):
        got = build(readiness={"Betaguild": 404})
        self.assertIsNone(got["data"]["guilds"][1]["readiness"])
        self.assertEqual(
            got["sources"]["readiness"]["guilds"]["Betaguild"]["state"], "failed"
        )

    def test_a_family_with_nobody_online_is_not_moving(self):
        members = roster_payload()["members"]
        for row in members[:5]:
            row.update(online=False, life=None, zone="")
        got = build(roster=roster_payload(members))
        family = got["data"]["families"][0]
        self.assertEqual(family["verdict"]["tone"], "unknown")
        self.assertIsNone(family["members"][0]["zone"])

    def test_the_eye_and_the_roster_down_together_raise_for_the_shared_503(self):
        def down(rd=None):
            raise OSError("down")

        with self.assertRaises(OSError):
            build(context(eye=down), roster=OSError("down too"))


def _name(prefix, i):
    letters = ""
    i += 1
    while i:
        i, rest = divmod(i - 1, 26)
        letters = chr(ord("a") + rest) + letters
    return prefix + letters


class ThePayload(unittest.TestCase):
    def test_a_realistic_now_fits_its_budget(self):
        # Two guilds of 86 beside their families, eight groups out and twelve
        # back, problems enough to fill attention, and words that differ row
        # by row so the gzip number is not one line repeated.
        zones = [
            "Ashen Vale",
            "Briar Coast",
            "Cinder Flats",
            "Dusk Hollow",
            "Ember Reach",
            "Fenwick Moor",
            "Glimmer Pass",
            "Harrow Deep",
        ]
        members = []
        for guild, prefix in (("Alphaguild", "Alpha"), ("Betaguild", "Beta")):
            for i in range(86):
                members.append(
                    member(
                        _name(prefix, i),
                        guild=guild,
                        level=60 if i % 3 else 52 + i % 8,
                        zone=zones[i % len(zones)],
                        stuck=i % 7 == 0,
                        blocker=(
                            "Waiting for bag room at a vendor in %s, step %d of %d."
                            % (zones[i % len(zones)], i % 5 + 1, i % 9 + 5)
                            if i % 7 == 0
                            else ""
                        ),
                        since=NOW - 3600 * (i % 9 + 1) - i * 37 if i % 7 == 0 else None,
                        stuck_kind="hold" if i % 7 == 0 else "",
                        line="Questing in %s, on errand %d."
                        % (zones[i % len(zones)], i),
                    )
                )
        # Every roster member sits in a drawn family, as on the realm:
        # the old fixture drew ten family members beside 172 roster rows.
        families = {}
        for prefix in ("Alpha", "Beta"):
            names = [_name(prefix, i) for i in range(86)]
            for start in range(0, len(names), 5):
                group = names[start : start + 5]
                families[group[0]] = group
                for row in members:
                    if row["name"] in group:
                        row["family"] = group[0]
        doors = [
            "deadmines",
            "wailing",
            "blackfathom",
            "gnomeregan",
            "uldaman",
            "zulfarrak",
            "scholomance",
            "ragefire",
        ]

        def party(i):
            seats = [
                "tank:warrior",
                "healer:priest",
                "damage:mage",
                "damage:rogue",
                "damage:hunter",
            ]
            return ",".join(
                "%s:%s:%d" % (_name("Runner", i * 5 + j), seat, 55 + (i + j) % 6)
                for j, seat in enumerate(seats)
            )

        active = [
            run_row(
                i + 1,
                keyword=doors[i],
                members=party(i),
                guild="Alphaguild" if i % 2 else "Betaguild",
                bosses_done=i % 5,
                deaths=i,
                seconds_inside=900 + i * 731,
                created_at=stamp(NOW - 1800 - i * 613),
            )
            for i in range(8)
        ]
        recent = [
            run_row(
                i + 20,
                state="ended",
                keyword=doors[i % len(doors)],
                members=party(i + 8),
                bosses_done=3 + i % 5,
                deaths=i % 6,
                seconds_inside=2400 + i * 417,
                created_at=stamp(NOW - 20000 - i * 1800),
                ended_at=stamp(NOW - 16000 - i * 1700),
            )
            for i in range(12)
        ]
        got = build(
            context(
                FakeReader(active=active, recent=recent, kills=[]),
                families=FakeFamilies(families=families),
            ),
            roster=roster_payload(members, families=families),
        )
        self.assertEqual(
            sum(len(row["members"]) for row in got["data"]["families"]), 172
        )
        body = json.dumps(got).encode()
        packed = gzip.compress(body, 5)
        print(
            "v3 now realistic payload: %d json bytes, %d gzip bytes"
            % (len(body), len(packed))
        )
        # Budget reset plainly: the old 48000 byte line was measured on
        # ten drawn family members. Drawing all 172 measures about 72000
        # json bytes and about 6500 gzip bytes, so json is now 80000 and
        # the gzip line is unchanged.
        self.assertLess(len(body), 80_000)
        self.assertLess(len(packed), 12_000)

    def test_callers_inside_the_window_share_one_build_and_its_bytes(self):
        calls = []

        def eye(rd=None):
            calls.append(1)
            return eye_payload()

        reader = FakeReader()
        shared = readcache.ReadCache(
            5.0, open_reader=lambda: contextlib.nullcontext(reader)
        )
        ctx = context(reader, eye=eye, shared=shared)
        with sources():
            one = now_api.now({}, ctx)
            two = now_api.now({}, ctx)
        self.assertEqual(len(calls), 1)
        self.assertEqual(json.dumps(one[1]).encode(), json.dumps(two[1]).encode())


class _Capture:
    def _start(self, path, headers=None):
        self.path = path
        self.command = "GET"
        self.headers = headers or {}
        self.codes = []
        self.sent_headers = {}
        self.chunks = []
        self.wfile = self

    def send_response(self, code, message=None):
        self.codes.append(code)

    def send_header(self, key, value):
        self.sent_headers[key] = value

    def end_headers(self):
        pass

    def write(self, body):
        self.chunks.append(body)


class FakeHandler(_Capture, map_server.Handler):
    def __init__(self, path, headers=None):
        self._start(path, headers)


class FakeReadOnly(_Capture, map_server.ReadOnlyHandler):
    def __init__(self, path, headers=None):
        self._start(path, headers)


class Dispatch(unittest.TestCase):
    def test_the_server_dispatches_v3_and_the_read_only_port_serves_it(self):
        for cls in (FakeHandler, FakeReadOnly):
            with self.subTest(cls=cls.__name__):
                handler = cls("/api/v3/now")
                with mock.patch.object(
                    map_server.apiv3, "handle", return_value=(200, {"ok": True})
                ) as handle:
                    handler.do_GET()
                self.assertEqual(handler.codes, [200])
                self.assertEqual(handle.call_args.args[0], "/api/v3/now")

    def test_an_unknown_v3_path_is_the_packages_404(self):
        handler = FakeHandler("/api/v3/nope")
        handler.do_GET()
        self.assertEqual(handler.codes, [404])
        self.assertEqual(
            json.loads(b"".join(handler.chunks))["endpoints"],
            [
                "/api/v3/attention",
                "/api/v3/chat",
                "/api/v3/clips",
                "/api/v3/council",
                "/api/v3/economy",
                "/api/v3/feed",
                "/api/v3/guildbank",
                "/api/v3/loot",
                "/api/v3/map",
                "/api/v3/now",
                "/api/v3/server",
                "/api/v3/test-raids",
            ],
        )

    def test_the_shared_send_gives_an_etag_and_then_a_304(self):
        body = json.dumps(build()).encode()
        first = FakeHandler("/api/v3/now")
        first._send(200, "application/json", body)
        tag = first.sent_headers["ETag"]
        second = FakeHandler("/api/v3/now", {"If-None-Match": tag})
        second._send(200, "application/json", body)
        self.assertEqual(second.codes, [304])
        self.assertEqual(second.chunks, [])


class BackgroundRefreshConnections(unittest.TestCase):
    """A stale /api/v3/now refresh scopes FAMILIES and shares realmread sessions."""

    def _fixture(self, guild_count=2):
        fams = {}
        guild_rows = []
        roster_rows = []
        char_rows = []
        approved = {}
        for i in range(guild_count):
            fam = "Fam%s" % chr(ord("A") + i)
            gname = "Guild%s" % chr(ord("A") + i)
            member_name = fam
            fams[fam] = [member_name]
            approved[gname] = ()
            roster_rows.append(
                {
                    "name": member_name,
                    "family": fam,
                    "lead": 1,
                    "enabled": 1,
                    "job": "",
                    "travel_npc": "",
                    "learn_skill": "",
                    "dungeon_runs_wanted": 0,
                    "dungeon_runs_done": 0,
                }
            )
            guild_rows.append({"guildid": i + 1, "name": gname, "member": member_name})
            char_rows.append(
                {
                    "guid": i + 1,
                    "name": member_name,
                    "level": 60,
                    "class": 8,
                    "race": 1,
                    "gender": 0,
                    "zone": 12,
                    "map": 0,
                    "online": 1,
                    "health": 100,
                    "extra_flags": 0,
                }
            )
        db_now = datetime.datetime(2026, 1, 1, 12, 0, 0)
        rules = [
            (
                ("SELECT name, family, `lead` FROM overseer_roster",),
                roster_rows,
            ),
            (("FROM overseer_roster",), roster_rows),
            (("FROM guild g", "guild_member"), guild_rows),
            (("COUNT(*) AS guilds FROM guild",), [{"guilds": guild_count}]),
            (
                ("COUNT(*) AS characters FROM characters",),
                [{"characters": guild_count}],
            ),
            (("FROM characters",), char_rows),
            (("FROM overseer_snapshot",), []),
            (("FROM overseer_family_intent",), []),
            (("overseer_steps",), []),
            (("FROM overseer_guild_run",), []),
            (("FROM overseer_level",), []),
            (("FROM overseer_command",), []),
            (("FROM overseer_bridge_memo",), []),
            (("FROM overseer_death",), []),
            (("SELECT NOW() AS db_now",), [{"db_now": db_now}]),
            (("UNIX_TIMESTAMP() AS now_at",), [{"now_at": NOW}]),
        ]
        return approved, rules

    def _run_refresh(
        self, guild_count=2, warm_roster=True, warm_ragnaros=True, scoped=True
    ):
        import families as families_mod
        import raidteams
        import realmread
        import threading
        from apiv2 import ragnaros as ragnaros_mod
        from test_members_v2 import FakeConn

        approved, rules = self._fixture(guild_count=guild_count)
        clock = [100.0]
        connects = []
        sql_log = []

        def connect():
            connects.append(1)
            return FakeConn(rules, sql_log)

        fams = families_mod.Families(
            families_mod.SqlStore(connect), fallback=lambda: []
        )
        shared = readcache.ReadCache(
            map_server.SHARED_READ_SECONDS,
            clock=lambda: clock[0],
            open_reader=lambda: realmread.Session(connect),
            build_context=fams.request if scoped else None,
        )
        self.addCleanup(shared.close)

        def fake_ragnaros_build(ctx, guild):
            # Exercise _scope.guild (as goal_read.goal does) and ctx.read.
            from apiv2 import _scope

            _scope.guild(ctx, guild)
            ctx.read.must("SELECT UNIX_TIMESTAMP() AS now_at")
            return readiness_payload(guild)

        ragnaros_cache = readcache.ReadCache(60.0, clock=lambda: clock[0])

        with (
            mock.patch.object(map_server, "_connect", connect),
            mock.patch.object(map_server, "FAMILIES", fams),
            mock.patch.object(raidteams, "GROUPS", approved),
            mock.patch.object(ragnaros_mod, "build", fake_ragnaros_build),
            mock.patch.object(ragnaros_mod, "_CACHE", ragnaros_cache),
            mock.patch.object(now_api.time, "time", lambda: NOW),
        ):
            # Seed the initial /api/v3/now entry (foreground).
            with fams.request():
                with realmread.Session(connect) as rd:
                    ctx = Context(
                        read=rd, server=map_server, families=fams, shared=shared
                    )
                    code, first = now_api.now({}, ctx)
            self.assertEqual(code, 200)

            if warm_roster:
                # Re-warm /api/v2/roster shortly before /api/v3/now goes stale.
                clock[0] += 4.0
                shared.discard("/api/v2/roster")
                with fams.request():
                    with realmread.Session(connect) as rd:
                        ctx = Context(
                            read=rd,
                            server=map_server,
                            families=fams,
                            presence=lambda names, reader=rd: map_server.v2_presence.of(
                                reader, names
                            ),
                            shared=shared,
                        )
                        from apiv2 import members as members_mod

                        members_mod.roster({}, ctx)
                clock[0] += 2.0
            else:
                shared.discard("/api/v2/roster")
                clock[0] += 6.0
            if not warm_ragnaros:
                ragnaros_cache.clear()

            # Now /api/v3/now is inside its stale window; trigger one background refresh.
            connects.clear()
            sql_log.clear()
            with realmread.Session(connect) as rd:
                ctx = Context(read=rd, server=map_server, families=fams, shared=shared)
                code, stale_resp = now_api.now({}, ctx)
            self.assertEqual(code, 200)
            self.assertEqual(stale_resp, first)

            flight = shared._flights.get("/api/v3/now")
            if flight is not None:
                self.assertTrue(flight.done.wait(5))
            for _ in range(500):
                if "/api/v3/now" not in shared._flights:
                    break
                threading.Event().wait(0.01)

            refreshed = shared.peek("/api/v3/now")
            self.assertIsNotNone(refreshed)
            return len(connects), list(sql_log), refreshed

    def test_stale_refresh_scopes_families_and_bounds_connections(self):
        warm_count, warm_sql, warm_payload = self._run_refresh(
            guild_count=2, warm_roster=True, warm_ragnaros=True, scoped=True
        )
        cold_count, cold_sql, cold_payload = self._run_refresh(
            guild_count=2, warm_roster=False, warm_ragnaros=False, scoped=True
        )
        # FAMILIES queries run at most once each per refresh.
        self.assertLessEqual(
            sum(
                "SELECT name, family, `lead` FROM overseer_roster" in s
                for s, _ in warm_sql
            ),
            1,
        )
        self.assertLessEqual(
            sum(
                "SELECT g.guildid, g.name, c.name AS member FROM guild g" in s
                for s, _ in warm_sql
            ),
            1,
        )
        self.assertLessEqual(
            sum(
                "SELECT name, family, `lead` FROM overseer_roster" in s
                for s, _ in cold_sql
            ),
            1,
        )
        self.assertLessEqual(
            sum(
                "SELECT g.guildid, g.name, c.name AS member FROM guild g" in s
                for s, _ in cold_sql
            ),
            1,
        )
        # Bounded connections: <= 3 when roster is warm, <= 4 when cold.
        self.assertLessEqual(warm_count, 3)
        self.assertLessEqual(cold_count, 4)

        # Scaling to G = 4 approved raid guilds keeps connection count flat.
        four_warm, _, _ = self._run_refresh(
            guild_count=4, warm_roster=True, warm_ragnaros=True, scoped=True
        )
        four_cold, _, _ = self._run_refresh(
            guild_count=4, warm_roster=False, warm_ragnaros=False, scoped=True
        )
        self.assertLessEqual(four_warm, 3)
        self.assertLessEqual(four_cold, 4)

        # Unscoped baseline opens strictly more connections, and returns identical JSON.
        unscoped_count, _, unscoped_payload = self._run_refresh(
            guild_count=2, warm_roster=True, warm_ragnaros=True, scoped=False
        )
        self.assertGreater(unscoped_count, warm_count)
        self.assertEqual(
            json.dumps(warm_payload, sort_keys=True),
            json.dumps(unscoped_payload, sort_keys=True),
        )
        self.assertEqual(
            json.dumps(warm_payload, sort_keys=True),
            json.dumps(cold_payload, sort_keys=True),
        )


if __name__ == "__main__":
    unittest.main()
