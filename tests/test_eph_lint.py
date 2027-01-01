"""`eph lint`: decree schema v1 and the rules that keep a decree honest."""

import contextlib
import copy
import io
import pathlib
import sqlite3
import unittest

from ephemeral import anchors as anchors_mod
from ephemeral import dbschema, lint
from ephemeral.miniyaml import loads

ROOT = pathlib.Path(__file__).resolve().parent.parent
DECREES = sorted(
    p for p in (ROOT / "data" / "decrees").glob("*.yaml") if p.name != "anchors.yaml"
)

BASE = """
decree: v1
id: sample-decree
proves:
  - {repo: owner/repo, issue: 5, criterion: "the thing works"}
fix: {repo: owner/repo, commit: abcdef1}
world: {class: lean, image: follow-dev, bridge: off, random_bots: 0, config: {}}
runs: {control: 3, treatment: 3}
duration: 20m
cast:
  - who: Grug
    set: {alive: true, at: {creature: "Some Creature"}}
act:
  - at: 0s
    roster: {who: Grug, job: quest}
observe:
  - name: reached
    role: precondition
    when: end
    sql: "SELECT COUNT(*) FROM characters WHERE guid = @cast0"
    expect: {scalar: ">= 1"}
  - name: nobody-died
    role: check
    when: end
    sql: "SELECT character_name FROM overseer_death WHERE created_at >= @t0"
    expect: {rows: 0}
"""

ANCHORS = anchors_mod.Anchors(
    {
        "real-spot": {
            "map": 1,
            "zone": 2,
            "x": 1.5,
            "y": 2.5,
            "z": 3.5,
            "o": 0.0,
            "provenance": {
                "source": "overseer_death",
                "ref": "row 1",
                "observed": "2026-01-01",
            },
        },  # fmt: skip
        "later-spot": {"pending": True, "todo": "copy it"},
    }
)
SCHEMA = dbschema.Schema.load()


def doc():
    return copy.deepcopy(loads(BASE))


def run(d):
    return lint.lint_document(d, ANCHORS, SCHEMA)


def errors(d):
    return [f for f in run(d) if f.level == "error"]


def rules(d):
    return {f.rule for f in errors(d)}


def scattered_doc():
    d = doc()
    d["cast"][0]["who"] = "family:grug"
    d["cast"][0]["set"].pop("at")
    d["cast"][0]["set"]["at_each"] = [
        {"creature": "Some Creature"},
        {"areatrigger": 2},
    ]
    return d


class CleanTest(unittest.TestCase):
    def test_base_is_clean(self):
        self.assertEqual(run(doc()), [])

    def test_unknown_top_key(self):
        d = doc()
        d["surprise"] = 1
        self.assertIn("schema", rules(d))

    def test_bad_yaml_is_a_finding(self):
        out = lint.lint_text("a: 1\na: 2\n", ANCHORS, SCHEMA)
        self.assertEqual(out[0].rule, "yaml")


class CastOnlineLintTest(unittest.TestCase):
    def decree(self):
        d = doc()
        d["observe"][0] = {
            "name": "cast-online",
            "role": "precondition",
            "when": "start",
            "online": "cast",
        }
        return d

    def test_cast_online_is_a_valid_start_precondition(self):
        self.assertEqual(errors(self.decree()), [])

    def test_cast_online_must_be_a_start_precondition(self):
        d = self.decree()
        d["observe"][0]["when"] = "end"
        self.assertIn("online", rules(d))

    def test_cast_online_must_have_precondition_role(self):
        d = self.decree()
        d["observe"][0]["role"] = "check"
        self.assertIn("online", rules(d))

    def test_cast_online_cannot_also_declare_sql(self):
        d = self.decree()
        d["observe"][0]["sql"] = "SELECT guid FROM characters WHERE online = 1"
        self.assertIn("online", rules(d))


class RosterActTest(unittest.TestCase):
    def test_roster_who_must_name_a_cast_member(self):
        d = doc()
        d["act"][0]["roster"]["who"] = "Ugga"
        found = [f for f in errors(d) if f.path == "decree.act[0].roster.who"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].rule, "schema")

    def test_a_hearth_says_a_word_the_module_takes(self):
        d = doc()
        who = d["cast"][0]["who"]
        for text, wrong in (("use", 0), ("recall", 1), ("hearth", 1), ("use now", 1)):
            order = {"who": who, "kind": "hearth", "text": text}
            d["act"] = [{"at": "0s", "command": order}]
            found = [f for f in errors(d) if f.path == "decree.act[0].command.text"]
            self.assertEqual(len(found), wrong, text)

    def test_an_act_may_not_name_a_family_the_cast_does_not_use(self):
        # The judge finds members by the selector the cast used, so a cast of
        # single names has nobody under `family:grug`.
        d = doc()
        d["cast"][0]["who"] = "Grug"
        for who in ("family:grug", "guild:Bonkers:officer"):
            for step in (
                {"roster": {"who": who, "job": "quest"}},
                {"command": {"who": who, "kind": "hearth", "text": "use"}},
            ):
                d["act"] = [{"at": "0s", **step}]
                [kind] = step
                paths = [f.path for f in errors(d)]
                self.assertIn(f"decree.act[0].{kind}.who", paths, who)
        d["cast"][0]["who"] = "family:grug"
        d["act"] = [{"at": "0s", "roster": {"who": "family:grug", "job": "quest"}}]
        self.assertEqual(errors(d), [])

    def test_roster_who_accepts_a_cast_family_head(self):
        d = doc()
        d["cast"][0]["who"] = "family:grug"
        d["act"][0]["roster"]["who"] = "Grug"
        self.assertEqual(errors(d), [])

    def test_unknown_roster_job_is_rejected(self):
        d = doc()
        d["act"][0]["roster"]["job"] = "qeust"
        found = [f for f in errors(d) if f.path == "decree.act[0].roster.job"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].rule, "schema")

    def test_prefixed_roster_jobs_are_accepted(self):
        for job in ("dungeon:blackrock-depths", "raid:moltencore", "farm:mining"):
            with self.subTest(job=job):
                d = doc()
                d["act"][0]["roster"]["job"] = job
                self.assertEqual(errors(d), [])

    def test_a_job_longer_than_the_column_is_rejected(self):
        def roster_findings(job):
            d = doc()
            d["act"][0]["roster"]["job"] = job
            return [f for f in errors(d) if f.path == "decree.act[0].roster.job"]

        self.assertEqual(lint._JOB_WIDTH, 32)
        fits = "dungeon:" + "a" * (lint._JOB_WIDTH - len("dungeon:"))
        self.assertEqual(len(fits), 32)
        self.assertEqual(roster_findings(fits), [])
        self.assertEqual(roster_findings("dungeon:blackrock-depths"), [])
        over = roster_findings(fits + "a")
        self.assertEqual(len(over), 1)
        self.assertEqual(over[0].rule, "schema")

    def test_job_modes_match_the_bridge_vocabulary(self):
        import jobs

        self.assertEqual(set(lint._JOB_MODES), set(jobs.MODES))


class GroupLeaderTest(unittest.TestCase):
    def test_group_leader_must_be_a_member(self):
        d = doc()
        d["arrange"] = [{"group": {"members": ["Grug"], "leader": "Zug"}}]
        found = [f for f in errors(d) if f.path == "decree.arrange[0].group.leader"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].rule, "schema")

    def test_group_leader_accepts_a_family_head(self):
        d = doc()
        d["cast"][0]["who"] = "family:grug"
        d["arrange"] = [{"group": {"members": ["family:grug"], "leader": "Grug"}}]
        self.assertEqual(errors(d), [])


class CoordinatesTest(unittest.TestCase):
    def test_family_at_each_anchor_forms_are_accepted(self):
        self.assertEqual(errors(scattered_doc()), [])

    def test_at_each_is_restricted_to_family_selectors(self):
        d = scattered_doc()
        d["cast"][0]["who"] = "Grug"
        self.assertIn("scatter", rules(d))

    def test_at_each_requires_at_least_two_points(self):
        d = scattered_doc()
        d["cast"][0]["set"]["at_each"] = [{"creature": "Some Creature"}]
        self.assertIn("scatter", rules(d))

    def test_at_each_rejects_repeated_point_references(self):
        d = scattered_doc()
        d["cast"][0]["set"]["at_each"] = [
            {"creature": "Some Creature"},
            {"creature": "Some Creature"},
        ]
        self.assertIn("scatter", rules(d))

    def test_at_and_at_each_are_mutually_exclusive(self):
        d = scattered_doc()
        d["cast"][0]["set"]["at"] = {"creature": "Some Creature"}
        self.assertIn("scatter", rules(d))

    def test_at_each_rejects_literal_coordinates(self):
        d = scattered_doc()
        d["cast"][0]["set"]["at_each"][0] = {"x": 1, "y": 2, "z": 3}
        self.assertIn("coordinates", rules(d))

    def test_at_each_rejects_non_spawn_and_non_point_anchors(self):
        d = scattered_doc()
        d["cast"][0]["set"]["at_each"][0] = {"captured": "real-spot"}
        self.assertIn("coordinates", rules(d))

    def test_with_anchor_on_an_at_each_family_is_refused_naming_the_entry(self):
        for key in ("at", "homebind"):
            d = scattered_doc()
            d["cast"].append(
                {"who": "Zork", "set": {"alive": True, "at": {"creature": "X"}}}
            )
            d["cast"][1]["set"][key] = {"with": "family:grug"}
            found = [f for f in errors(d) if f.rule == "scatter"]
            self.assertEqual(len(found), 1, key)
            self.assertIn(f"decree.cast[1].set.{key}", found[0].path)
            self.assertIn("decree.cast[0]", found[0].message)

    def test_with_anchor_on_a_plain_member_is_still_accepted(self):
        d = scattered_doc()
        d["cast"].append(
            {"who": "Zork", "set": {"alive": True, "at": {"with": "Grug"}}}
        )
        self.assertNotIn("scatter", rules(d))

    def test_literal_position_list_is_rejected(self):
        d = doc()
        d["cast"][0]["set"]["at"] = [1.0, 2.0, 3.0]
        self.assertIn("coordinates", rules(d))

    def test_xyz_keys_are_rejected(self):
        d = doc()
        d["cast"][0]["set"]["at"] = {"x": 1, "y": 2, "z": 3}
        self.assertIn("coordinates", rules(d))

    def test_coordinate_key_nested_anywhere_in_cast_is_rejected(self):
        d = doc()
        d["cast"][0]["set"]["corpse_at"] = {"captured": "real-spot", "z": 5}
        self.assertIn("coordinates", rules(d))

    def test_coordinate_literal_in_sql_is_rejected(self):
        d = doc()
        d["observe"][1]["sql"] = "SELECT guid FROM characters WHERE position_z < -100"
        self.assertIn("coordinates", rules(d))

    def test_an_entry_condition_on_dungeon_runs_names_its_family(self):
        d = doc()
        run = "SELECT COUNT(*) FROM overseer_dungeon_run WHERE {}map_id = 230 AND started_at >= @t0"
        d["observe"][0]["sql"] = run.format("")
        self.assertIn("family", rules(d))
        for named in ("family = 'Grug' AND ", "leader_name = 'Grug' AND "):
            d["observe"][0]["sql"] = run.format(named)
            self.assertNotIn("family", rules(d), named)

    def test_a_check_may_forbid_a_run_of_any_family(self):
        d = doc()
        d["observe"][1]["sql"] = (
            "SELECT id FROM overseer_dungeon_run WHERE map_id = 230 AND started_at >= @t0"
        )
        self.assertNotIn("family", rules(d))

    def test_anchor_forms_are_accepted(self):
        for anchor in (
            {"creature": "Some Creature"},
            {"gameobject": "Some Chest"},
            {"areatrigger": 2},
            {"graveyard": 4},
            {"with": "Grug"},
            {"captured": "real-spot"},
        ):
            d = doc()
            d["cast"][0]["set"]["at"] = anchor
            self.assertEqual(errors(d), [], anchor)

    def test_unknown_captured_key_is_rejected(self):
        d = doc()
        d["cast"][0]["set"]["at"] = {"captured": "never-captured"}
        self.assertIn("anchor", rules(d))

    def test_pending_captured_key_is_a_warning(self):
        d = doc()
        d["cast"][0]["set"]["at"] = {"captured": "later-spot"}
        self.assertEqual(errors(d), [])
        self.assertTrue(
            [f for f in run(d) if f.level == "warning" and f.rule == "anchor"]
        )

    def test_numeric_issue_and_box_are_accepted_for_batch_reporting(self):
        d = doc()
        d["proves"] = 42
        d["box"] = "The family leaves without a defeat"
        self.assertEqual(errors(d), [])

    def test_numeric_issue_requires_box_text(self):
        d = doc()
        d["proves"] = 42
        self.assertIn("schema", rules(d))

    def test_box_cannot_be_attached_to_legacy_issue_list(self):
        d = doc()
        d["box"] = "The family leaves without a defeat"
        self.assertIn("schema", rules(d))

    def test_numeric_issue_must_be_positive(self):
        d = doc()
        d["proves"] = 0
        d["box"] = "The family leaves without a defeat"
        self.assertIn("schema", rules(d))

    def test_two_anchor_keys_are_rejected(self):
        d = doc()
        d["cast"][0]["set"]["at"] = {"creature": "A", "captured": "real-spot"}
        self.assertIn("coordinates", rules(d))

    def test_nearest_graveyard_needs_a_corpse(self):
        d = doc()
        d["cast"][0]["set"]["at"] = {"graveyard": "nearest"}
        self.assertIn("schema", rules(d))


class RaidSeatFixtureTest(unittest.TestCase):
    def test_raid_seats_need_one_bounded_and_distinct_cast_selection(self):
        seat = {"who": "Grug", "role": "tank"}
        fixture = {"family": "Grug", "keyword": "moltencore", "seats": [seat]}
        d = doc()
        d["arrange"] = [{"raid_seats": fixture}]
        self.assertEqual(errors(d), [])
        mutations = [
            {"family": ""}, {"keyword": "too-long-or-not-a-raid-keyword"}, {"seats": []},
            {"seats": [seat, seat]}, {"seats": [{**seat, "who": "Zug"}]},
            {"seats": [{**seat, "role": "other"}]},
        ]  # fmt: skip
        for patch in mutations:
            with self.subTest(patch=patch):
                d["arrange"] = [{"raid_seats": {**fixture, **patch}}]
                self.assertTrue(errors(d))
        d["arrange"] = [{"raid_seats": fixture}] * 2
        self.assertTrue(errors(d))

    def test_under_quorum_decree_requires_a_decision_and_counts_real_entry(self):
        d = loads((ROOT / "data/decrees/raid-under-quorum-at-door.yaml").read_text())
        check = next(
            o for o in d["observe"] if o["name"] == "no-enter-event-was-written"
        )
        self.assertEqual(check["expect"], {"scalar": "= 0"})
        decision = next(
            o
            for o in d["observe"]
            if o["name"] == "the-order-reached-a-decision-at-the-door"
        )
        self.assertEqual(decision["role"], "precondition")
        self.assertEqual(decision["expect"], {"scalar": ">= 1"})
        params = {"t0": 10}
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "CREATE TABLE overseer_dungeon_run_event (family, portal, kind, phase, created_at, detail)"
            )
            insert = "INSERT INTO overseer_dungeon_run_event VALUES (?, ?, ?, ?, ?, ?)"
            db.executemany(insert, [
                ("Grug", "moltencore", "phase", "ASSEMBLE", 20, ""),
                ("Grug", "moltencore", "phase", "IDLE", 21, "order canceled"),
                ("Grug", "moltencore", "phase", "ENTER", 5, ""),
                ("Zug", "moltencore", "phase", "ENTER", 20, ""),
                ("Grug", "blackwinglair", "phase", "ENTER", 20, ""),
            ])  # fmt: skip
            self.assertEqual(db.execute(decision["sql"], params).fetchone(), (0,))
            self.assertEqual(db.execute(check["sql"], params).fetchone(), (0,))
            db.execute(insert, ("Grug", "moltencore", "phase", "ENTER", 22, ""))
            self.assertEqual(db.execute(decision["sql"], params).fetchone(), (1,))
            self.assertEqual(db.execute(check["sql"], params).fetchone(), (1,))
            db.execute("DELETE FROM overseer_dungeon_run_event WHERE created_at = 22")
            db.execute(insert, (
                "Grug", "moltencore", "phase", "IDLE", 22,
                "the raid never reached a quorum at the door; the order ends",
            ))  # fmt: skip
            self.assertEqual(db.execute(decision["sql"], params).fetchone(), (1,))
            self.assertEqual(db.execute(check["sql"], params).fetchone(), (0,))


class GmAndAuctionTest(unittest.TestCase):
    def test_kind_gm_is_rejected(self):
        d = doc()
        d["act"] = [
            {"at": "0s", "command": {"who": "Grug", "kind": "gm", "text": ".additem 1"}}
        ]
        self.assertIn("gm", rules(d))

    def test_unknown_kind_is_rejected(self):
        d = doc()
        d["act"] = [
            {"at": "0s", "command": {"who": "Grug", "kind": "teleport", "text": "x"}}
        ]
        self.assertIn("schema", rules(d))

    def test_real_kind_is_accepted(self):
        d = doc()
        d["act"] = [
            {"at": "0s", "command": {"who": "Grug", "kind": "job", "text": "quest"}}
        ]
        self.assertEqual(errors(d), [])

    def test_auction_seed_outside_the_auction_family_is_rejected(self):
        d = doc()
        d["arrange"] = [{"auction": {"item": "Copper Bar", "count": 5}}]
        self.assertIn("auction", rules(d))

    def test_auction_seed_inside_the_auction_family_is_allowed(self):
        d = doc()
        d["family"] = "auction-house"
        d["arrange"] = [{"auction": {"item": "Copper Bar", "count": 5}}]
        self.assertNotIn("auction", rules(d))

    def test_auction_bot_config_is_rejected(self):
        d = doc()
        d["world"]["config"] = {"AuctionHouseBot.Seller.Enabled": 1}
        self.assertIn("auction", rules(d))

    def test_a_real_bots_auction_verb_is_not_seeding(self):
        d = doc()
        d["act"] = [
            {"at": "0s", "command": {"who": "Grug", "kind": "auction", "text": "sell"}}
        ]
        self.assertNotIn("auction", rules(d))


class PreconditionAndCeilingTest(unittest.TestCase):
    def test_a_travel_guard_act_accepts_one_named_member_and_a_boolean(self):
        d = doc()
        step = {"at": "1m", "travel_guard": {"who": "Grug", "enabled": True}}
        d["act"] = [step]
        self.assertEqual(errors(d), [])
        self.assertEqual(
            errors(
                {
                    **d,
                    "act": [
                        {"at": "1m", "travel_guard": {"who": "Grug", "enabled": False}}
                    ],
                }
            ),
            [],
        )
        for bad in ({"who": "Ugga"}, {"who": "family:grug"}, {"enabled": 1}):
            with self.subTest(bad=bad):
                d["act"] = [{**step, "travel_guard": {**step["travel_guard"], **bad}}]
                self.assertTrue(errors(d))
        d["act"] = [{**step, "roster": {"who": "Grug", "job": "quest"}}]
        self.assertTrue(errors(d))

    def test_a_group_can_include_two_individually_seeded_members(self):
        d = doc()
        d["cast"].append({"who": "Ugga", "set": {}})
        d["arrange"] = [{"group": {"leader": "Grug", "members": ["Grug", "Ugga"]}}]
        self.assertEqual(errors(d), [])
        for members in ([], ["Grug", "Grug"], ["Grug", "Zug"], ["Grug", []]):
            with self.subTest(members=members):
                d["arrange"][0]["group"]["members"] = members
                self.assertTrue(errors(d))

    def test_needs_a_precondition(self):
        d = doc()
        d["observe"] = [d["observe"][1]]
        self.assertIn("preconditions", rules(d))

    def test_needs_a_check(self):
        d = doc()
        d["observe"] = [d["observe"][0]]
        self.assertIn("preconditions", rules(d))

    def test_grant_needs_a_ceiling(self):
        d = doc()
        d["cast"][0]["set"]["money"] = 100
        self.assertIn("ceiling", rules(d))

    def test_grant_with_ceiling_is_fine(self):
        d = doc()
        d["cast"][0]["set"]["money"] = 100
        d["cast"][0]["ceiling"] = "the issue reports 100 copper"
        self.assertEqual(errors(d), [])

    def test_grant_above_a_nothing_granted_ceiling_is_rejected(self):
        d = doc()
        d["cast"][0]["set"]["items"] = [{"name": "Copper Bar", "count": 1}]
        d["cast"][0]["ceiling"] = "nothing granted but position"
        self.assertIn("ceiling", rules(d))

    def test_level_outside_the_stated_range_is_rejected(self):
        d = doc()
        d["cast"][0]["set"]["level"] = 70
        d["cast"][0]["ceiling"] = "levels 56 to 60, own gear"
        self.assertIn("ceiling", rules(d))

    def test_unknown_guild_role_is_rejected(self):
        d = doc()
        d["cast"][0]["who"] = "guild:Cave:wizard"
        self.assertIn("schema", rules(d))

    def test_dead_needs_a_corpse(self):
        d = doc()
        d["cast"][0]["set"]["alive"] = False
        self.assertIn("schema", rules(d))


class QuestAimActTest(unittest.TestCase):
    def test_quest_aim_accepts_one_named_actor_and_a_bounded_quest_id(self):
        d = doc()
        step = {"at": "0s", "quest_aim": {"who": "Grug", "quest": 4294967295}}
        d["act"] = [step]
        self.assertEqual(errors(d), [])
        for bad in (
            {"who": "family:grug"}, {"who": "grug"}, {"who": "Ugga"},
            {"quest": True}, {"quest": 0}, {"quest": 4294967296}, {"quest": "42"},
        ):  # fmt: skip
            with self.subTest(bad=bad):
                d["act"] = [{**step, "quest_aim": {**step["quest_aim"], **bad}}]
                self.assertTrue(errors(d))
        d["act"] = [{**step, "travel_guard": {"who": "Grug", "enabled": True}}]
        self.assertTrue(errors(d))

    def test_by_is_a_duration_on_conditional_acts(self):
        d = doc()
        aim = {"quest_aim": {"who": "Grug", "quest": 42}}
        d["act"] = [{"when": "nobody-died", "by": "5m", **aim}]
        self.assertEqual(errors(d), [])
        d["act"][0]["by"] = "later"
        self.assertTrue(errors(d))
        d["act"][0]["by"] = "999h"
        self.assertTrue(errors(d))
        d["act"] = [{"at": "0s", "by": "5m", **aim}]
        self.assertTrue(errors(d))


class BridgeAndActTest(unittest.TestCase):
    def test_wow_overseer_fix_needs_the_bridge(self):
        d = doc()
        d["fix"]["repo"] = "quadseven/wow-overseer"
        self.assertIn("bridge", rules(d))

    def test_roster_step_with_the_bridge_on_is_fine_because_it_is_a_job_command(self):
        d = doc()
        d["world"]["bridge"] = "on"
        self.assertEqual(errors(d), [])

    def test_command_with_the_bridge_on_is_fine(self):
        d = doc()
        d["world"]["bridge"] = "on"
        d["act"] = [
            {"at": "0s", "command": {"who": "cast[0]", "kind": "job", "text": "quest"}}
        ]
        self.assertEqual(errors(d), [])

    def test_when_must_name_an_observation(self):
        d = doc()
        d["act"].append(
            {"when": "no-such-thing", "roster": {"who": "Grug", "job": "rest"}}
        )
        self.assertIn("schema", rules(d))

    def test_when_names_an_observation(self):
        d = doc()
        d["act"].append({"when": "reached", "roster": {"who": "Grug", "job": "rest"}})
        self.assertEqual(errors(d), [])


class ObserveSqlTest(unittest.TestCase):
    def test_unknown_column_is_rejected(self):
        d = doc()
        d["observe"][1]["sql"] = (
            "SELECT t.name FROM acore_world.creature c JOIN acore_world.creature_template t ON t.entry = c.id1"
        )
        self.assertIn("sql", rules(d))

    def test_unknown_table_is_rejected(self):
        d = doc()
        d["observe"][1]["sql"] = "SELECT COUNT(*) FROM overseer_dungeon_event"
        self.assertIn("sql", rules(d))

    def test_write_is_rejected(self):
        d = doc()
        d["observe"][1]["sql"] = "DELETE FROM characters"
        self.assertIn("sql", rules(d))

    def test_stacked_statement_is_rejected(self):
        d = doc()
        d["observe"][1]["sql"] = "SELECT 1; DELETE FROM characters"
        self.assertIn("sql", rules(d))

    def test_constant_only_observations_are_a_lint_error(self):
        d = doc()
        d["observe"][0]["sql"] = "SELECT 1"
        d["observe"][1]["sql"] = "SELECT 1"
        found = [f for f in errors(d) if f.rule == "sql"]
        self.assertEqual(len(found), 2)

    def test_unknown_variable_is_rejected(self):
        d = doc()
        d["observe"][1]["sql"] = "SELECT guid FROM characters WHERE guid = @nobody"
        self.assertIn("sql", rules(d))

    def test_bad_expectation_is_rejected(self):
        d = doc()
        d["observe"][1]["expect"] = {"scalar": "about three"}
        self.assertIn("schema", rules(d))

    def test_log_precondition_requires_explicit_end_and_positive_evidence(self):
        d = doc()
        observation = {
            "name": "log-rule",
            "role": "precondition",
            "log": {"pattern": "x", "expect": {"at_least": 1}},
        }
        d["observe"].append(observation)
        self.assertIn("schema", rules(d))
        for when in ("start", "continuous"):
            observation["when"] = when
            self.assertIn("schema", rules(d), when)
        observation["when"] = "end"
        self.assertEqual(errors(d), [])
        for expect in ({"at_most": 1}, {"count": 0}, {"exactly": 0}):
            observation["log"]["expect"] = expect
            self.assertIn("schema", rules(d), expect)

    def test_log_precondition_rejects_vacuous_patterns(self):
        d = doc()
        observation = {
            "name": "log-rule",
            "role": "precondition",
            "when": "end",
            "log": {"pattern": "entered hall", "expect": {"at_least": 1}},
        }
        d["observe"].append(observation)
        self.assertEqual(errors(d), [])
        for pattern in ("", " ", ".*", "^"):
            observation["log"]["pattern"] = pattern
            self.assertIn("schema", rules(d), pattern)


class LogBoundTest(unittest.TestCase):
    """#2767: a log check takes a bound, so it can require a line too."""

    def with_expect(self, expect):
        d = doc()
        d["observe"].append(
            {
                "name": "log-rule",
                "role": "check",
                "log": {"pattern": "x", "expect": expect},
            }
        )
        return d

    def test_each_bound_is_accepted(self):
        for expect in (
            {"count": 0},
            {"exactly": 0},
            {"exactly": 3},
            {"at_least": 1},
            {"at_most": 0},
            {"at_least": 1, "at_most": 4},
            {"at_least": 2, "at_most": 2},
        ):
            self.assertEqual(errors(self.with_expect(expect)), [], expect)

    def test_a_negative_bound_is_rejected(self):
        for key in ("count", "exactly", "at_least", "at_most"):
            self.assertIn("schema", rules(self.with_expect({key: -1})), key)

    def test_a_missing_bound_is_rejected(self):
        for expect in ({}, None, {"at_least": None}, {"exactly": None}, 3, "1"):
            self.assertIn("schema", rules(self.with_expect(expect)), expect)

    def test_a_conflicting_top_level_log_expectation_is_rejected(self):
        d = self.with_expect({"at_least": 1})
        d["observe"][-1]["expect"] = {"count": 0}
        self.assertIn("schema", rules(d))
        d["observe"][-1].update(role="precondition", when="end")
        self.assertIn("schema", rules(d))

    def test_a_bound_that_is_not_a_whole_number_is_rejected(self):
        for value in ("1", 1.5, True, [1]):
            self.assertIn("schema", rules(self.with_expect({"at_least": value})), value)

    def test_an_unknown_bound_is_rejected(self):
        self.assertIn("schema", rules(self.with_expect({"about": 1})))
        self.assertIn("schema", rules(self.with_expect({"at_least": 1, "about": 1})))

    def test_an_exact_bound_stands_alone(self):
        for expect in (
            {"count": 1, "exactly": 1},
            {"count": 1, "at_least": 1},
            {"exactly": 1, "at_most": 2},
        ):
            self.assertIn("schema", rules(self.with_expect(expect)), expect)

    def test_a_range_that_can_never_hold_is_rejected(self):
        self.assertIn("schema", rules(self.with_expect({"at_least": 3, "at_most": 2})))

    def test_at_least_zero_is_rejected_because_it_always_holds(self):
        self.assertIn("schema", rules(self.with_expect({"at_least": 0})))


class TodoTest(unittest.TestCase):
    def test_todo_placeholders_warn_and_do_not_fail(self):
        d = doc()
        d["proves"][0]["issue"] = "TODO"
        d["fix"]["commit"] = "TODO"
        self.assertEqual(errors(d), [])
        self.assertEqual({f.rule for f in run(d)}, {"todo"})


class ShippedDecreesTest(unittest.TestCase):
    def test_smith_decree_restores_the_hammer_purchase_scenario(self):
        d = loads(
            (ROOT / "data/decrees/smith-without-a-hammer-buys-one.yaml").read_text()
        )
        self.assertEqual(lint.lint_document(d), [])
        self.assertEqual(
            d["proves"],
            [
                {
                    "repo": "quadseven/wow-overseer",
                    "issue": 1590,
                    "criterion": (
                        "Live: on the dev realm a job craft smith with no hammer gets exactly "
                        "one kind buy row for item 5956 in the town errand table, and no second "
                        "one while it is held."
                    ),
                }
            ],
        )
        self.assertEqual(d["duration"], "45m")
        self.assertEqual([c["who"] for c in d["cast"]], ["Zug", "family:zug"])
        for member in d["cast"]:
            self.assertEqual(
                member["set"], {"alive": True, "at": {"creature": "Krinkle Goodsteel"}}
            )
        self.assertEqual(
            d["act"],
            [
                {"at": "0s", "roster": {"who": "Zug", "job": "craft"}},
                {"at": "0s", "roster": {"who": "family:zug", "job": "craft"}},
            ],
        )
        expected = [
            (
                "precondition",
                "start",
                "SELECT COUNT(*) FROM overseer_snapshot WHERE guid IN (@cast)",
                "= 5",
            ),
            (
                "precondition",
                "start",
                "SELECT COUNT(*) FROM item_instance WHERE owner_guid = @cast0 AND itemEntry = 5956",
                "= 0",
            ),
            (
                "check",
                "end",
                "SELECT COUNT(*) FROM overseer_command WHERE kind = 'buy' AND target_name = 'Zug' AND command LIKE 'entry:5956 %' AND created_at >= @t0",
                "= 1",
            ),
            (
                "check",
                "end",
                "SELECT COUNT(*) FROM overseer_command WHERE kind = 'buy' AND target_name = 'Zug' AND command LIKE 'entry:5956 %' AND created_at >= @t0 AND status = 'delivered'",
                "= 1",
            ),
            (
                "check",
                "end",
                "SELECT COUNT(*) FROM item_instance WHERE owner_guid = @cast0 AND itemEntry = 5956",
                "= 1",
            ),
        ]
        self.assertEqual(len(d["observe"]), len(expected))
        for observation, (role, when, sql, scalar) in zip(d["observe"], expected):
            with self.subTest(observation=observation["name"]):
                self.assertEqual(observation["role"], role)
                self.assertEqual(observation["when"], when)
                self.assertEqual(" ".join(observation["sql"].split()), sql)
                self.assertEqual(observation["expect"], {"scalar": scalar})

    def test_there_are_three_examples(self):
        self.assertGreaterEqual(len(DECREES), 3)

    def test_every_shipped_decree_lints_without_errors(self):
        anchors = anchors_mod.Anchors.load()
        for path in DECREES:
            findings = lint.lint_path(path, anchors, SCHEMA)
            self.assertEqual([f for f in findings if f.level == "error"], [], path.name)

    def test_anchors_file_is_valid(self):
        text = (ROOT / "data" / "decrees" / "anchors.yaml").read_text(encoding="utf-8")
        self.assertEqual(anchors_mod.validate(loads(text)), [])

    def test_guzzler_kills_plugger_in_act_not_in_arrange(self):
        text = (
            ROOT / "data" / "decrees" / "brd-guzzler-exit-zero-patron-deaths.yaml"
        ).read_text(encoding="utf-8")
        d = loads(text)
        self.assertNotIn("creature", [k for e in d.get("arrange", []) for k in e])
        self.assertEqual(d["act"][1]["when"], "plugger-was-dead")

    def test_guzzler_uses_the_real_column_names(self):
        text = (
            ROOT / "data" / "decrees" / "brd-guzzler-exit-zero-patron-deaths.yaml"
        ).read_text(encoding="utf-8")
        self.assertIn("t.entry = c.id\n", text)
        self.assertNotIn("id1", text)
        self.assertNotIn("overseer_dungeon_event", text)

    def test_no_literal_coordinates_in_any_decree(self):
        for path in DECREES:
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?m)^\s*(x|y|z):")

    def test_no_em_dash_in_decrees_or_package(self):
        for path in [*DECREES, *(ROOT / "ephemeral").glob("*.py")]:
            self.assertNotIn(chr(0x2014), path.read_text(encoding="utf-8"), path.name)


class FreeSlotsLintTest(unittest.TestCase):
    def test_free_slots_is_accepted_with_a_ceiling(self):
        d = doc()
        d["cast"][0]["set"]["free_slots"] = 0
        d["cast"][0]["ceiling"] = "grey vendor-junk filler in the throwaway copy"
        self.assertEqual(errors(d), [])

    def test_free_slots_needs_a_ceiling_because_the_filler_is_a_grant(self):
        d = doc()
        d["cast"][0]["set"]["free_slots"] = 0
        self.assertIn("ceiling", rules(d))

    def test_free_slots_must_be_a_whole_count_of_zero_or_more(self):
        for bad in (-1, "0", True, 1.5):
            with self.subTest(bad=bad):
                d = doc()
                d["cast"][0]["set"]["free_slots"] = bad
                d["cast"][0]["ceiling"] = "grey vendor-junk filler"
                found = [
                    f for f in errors(d) if f.path == "decree.cast[0].set.free_slots"
                ]
                self.assertEqual(len(found), 1)


class OffRosterTest(unittest.TestCase):
    """`off_roster: true` on a cast entry: a quester as the live realm has it."""

    def decree(self, who="Kellan", value=True, act=None):
        d = doc()
        d["cast"].append({"who": who, "off_roster": value, "set": {"alive": True}})
        d["observe"].append(
            {"name": "on", "role": "precondition", "when": "start", "online": "cast"}
        )
        d["act"] += act or []
        return d

    def paths(self, d):
        return [f.path for f in errors(d)]

    def test_a_named_character_may_stand_off_the_roster(self):
        self.assertEqual(self.paths(self.decree()), [])

    def test_it_is_true_or_absent(self):
        for value in (False, "yes", 1):
            with self.subTest(value=value):
                self.assertIn(
                    "decree.cast[1].off_roster", self.paths(self.decree(value=value))
                )

    def test_a_family_or_guild_cannot(self):
        self.assertIn(
            "decree.cast[1].off_roster", self.paths(self.decree(who="family:zug"))
        )

    def test_it_needs_the_cast_online_at_the_start(self):
        d = self.decree()
        d["observe"].pop()
        self.assertIn("decree.cast[1].off_roster", self.paths(d))

    def test_no_act_that_needs_a_roster_row_may_name_it(self):
        for act in (
            {"at": "0s", "quest_aim": {"who": "Kellan", "quest": 5}},
            {"at": "0s", "roster": {"who": "Kellan", "job": "quest"}},
            {"at": "0s", "roster": {"who": "cast[1]", "job": "quest"}},
            {"at": "0s", "travel_guard": {"who": "Kellan", "enabled": True}},
            {"at": "0s", "command": {"who": "Kellan", "kind": "job", "text": "quest"}},
        ):
            with self.subTest(act=act):
                self.assertIn("decree.act[1]", self.paths(self.decree(act=[act])))

    def test_the_client_rule_of_the_live_realm_may_be_set(self):
        d = self.decree()
        d["world"]["config"] = {"Overseer.RequireClient": 1}
        self.assertEqual(self.paths(d), [])

    def test_no_other_baseline_key_or_value_may_be_set(self):
        for key, value in (
            ("Overseer.RequireClient", 0),
            ("Overseer.RequireClient", True),
            ("Overseer.RequireClient", "1"),
            ("Overseer.RequireClient", 2),
            ("Overseer.Raid.RequireHeadClient", 1),
            ("Playerbots.MinRandomBots", 1),
        ):
            d = self.decree()
            d["world"]["config"] = {key: value}
            with self.subTest(key=key, value=value):
                self.assertIn(f"decree.world.config.{key}", self.paths(d))

    def test_it_may_be_renamed(self):
        d = self.decree(
            act=[
                {"at": "0s", "command": {"who": "Kellan", "kind": "job", "text": text}}
                for text in ("rename-to Stoneone", "rename-to Brix")
            ]
        )
        self.assertEqual(self.paths(d), [])

    def test_only_one_whole_rename_is_let_through(self):
        for text in (
            "rename-to",
            "rename-to stoneone",
            "rename-to Stone1",
            "rename-to Stoneone Brix",
            "rename-toStoneone",
            "xrename-to Stoneone",
            "raid:moltencore rename-to Stoneone",
        ):
            act = {
                "at": "0s",
                "command": {"who": "Kellan", "kind": "job", "text": text},
            }
            with self.subTest(text=text):
                self.assertIn("decree.act[1]", self.paths(self.decree(act=[act])))

    def test_the_same_acts_may_name_a_roster_member(self):
        d = self.decree(act=[{"at": "1m", "roster": {"who": "Grug", "job": "quest"}}])
        self.assertEqual(self.paths(d), [])


class CliTest(unittest.TestCase):
    def test_exit_codes(self):
        from ephemeral.__main__ import main

        good = str(
            ROOT / "data" / "decrees" / "brd-guzzler-exit-zero-patron-deaths.yaml"
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["lint", good]), 0)
            self.assertEqual(
                main(["lint", "--strict", good]), 1
            )  # TODO warnings fail strictly


if __name__ == "__main__":
    unittest.main()
