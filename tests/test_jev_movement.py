"""How a family gets moving again, chosen by Jev (jev_movement.py).

The operator: "Please use Jev for movement decisions like a human." The dev
realm's Alliance family, as read on 2026-09-23, had one member standing still
at the bottom of Un'Goro Crater 1,400 yards from the leader in Tanaris. Every
test runs on fake rows and a fake Jev transport; none touches a database or
the API.
"""

import asyncio
import dataclasses
import pathlib
import types
import unittest

from test_campaign_queue import _load
from test_jev_items import FakeJev

import jev  # noqa: E402
import jev_family_intent  # noqa: E402
import jev_items  # noqa: E402
import jev_movement as jm  # noqa: E402
import jevview  # noqa: E402
import situation as sit  # noqa: E402
import townslot  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent.parent
BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")

NAMES = ("Grug", "Ugga", "Grog", "Bork", "Og")
TANARIS_INN = sit.Point(1, -7159.0, -3841.0, 8.7)
IRONFORGE_INN = sit.Point(0, -4840.0, -860.0, 502.0)


def snap(name, x, y, z, **kw):
    return dict(
        name=name,
        map_id=kw.get("map_id", 1),
        zone_id=kw.get("zone", 440),
        pos_x=x,
        pos_y=y,
        pos_z=z,
        health=kw.get("health", 100),
        max_health=100,
        in_combat=kw.get("in_combat", 0),
        age=2,
    )


def where(bork=(-8182.8, -2090.9, -114.3), moving=(), deaths=None, **kw):
    """The family in Tanaris with Bork where `bork` says; everybody still
    unless named in `moving`."""
    rows = [
        snap("Grug", -6911.6, -2873.7, 9.7),
        snap("Ugga", -6911.1, -2874.7, 9.6),
        snap("Grog", -6909.5, -2874.0, 9.8),
        snap("Bork", *bork, **kw),
        snap("Og", -6915.3, -2874.0, 9.5),
    ]
    tr = sit.Tracker()
    for i in range(8):
        for r in rows:
            dx = i * 20.0 if r["name"] in moving else 0.0
            tr.record(
                r["name"],
                sit.Point(r["map_id"], r["pos_x"] + dx, r["pos_y"], r["pos_z"]),
                i * 30.0,
            )
    return sit.build(
        NAMES,
        "Grug",
        rows,
        tr,
        210.0,
        leader_travel=kw.get("travel", ""),
        death_rows=deaths if deaths is not None else [],
    )


def facts(w=None, binds=None, hearthed=(), errand="", claimant=""):
    return jm.Facts(
        family="Grug",
        where=w or where(),
        binds=dict(binds if binds is not None else {n: TANARIS_INN for n in NAMES}),
        hearthed=frozenset(hearthed),
        errand=errand,
        claimant=claimant,
    )


ACT = {"JEV_MODE_MOVEMENT": "act"}


def ask(f, fake=None, environ=None):
    """Asked in act mode unless `environ` says otherwise: these tests pin what
    Jev's answer does when it may act (shadow is the default since #584)."""
    client = jev.Client("k", transport=fake or FakeJev())
    return asyncio.run(
        jm.ask(client, f, jm.policy(ACT if environ is None else environ))
    )


DYING = [
    dict(character_name="Og", killer_type="creature", killer_name="Sandfury", age=60),
    dict(character_name="Ugga", killer_type="creature", killer_name="Sandfury", age=90),
]


class WhatIsOffered(unittest.TestCase):
    def test_the_heuristic_input_is_in_the_question_facts(self):
        f = facts(errand="at:1:-7203.1,-3821.1,8.6", claimant="guild bank")
        jm.heuristic(f)
        judgment = ask(f, FakeJev())
        # The record holds the whole state the question was asked with,
        # options first (#3303), not a one-line summary of the situation.
        state, _q = jm.question(f, jm.options(f))
        self.assertEqual(judgment.facts, jev_items.facts_line(state, jm.options(f)))

    def test_a_member_stranded_in_the_crater_may_hearth(self):
        f = facts()
        self.assertEqual("Bork", jm.stranded(f))
        self.assertIn(jm.HEARTH_STRAGGLER, jm.options(f))
        self.assertIn("Bork", jm.options(f)[jm.HEARTH_STRAGGLER])

    def test_a_member_walking_back_is_not_stranded(self):
        self.assertEqual("", jm.stranded(facts(where(moving=("Bork",)))))

    def test_a_member_near_the_leader_is_not_stranded(self):
        self.assertEqual("", jm.stranded(facts(where(bork=(-6950.0, -2880.0, 9.0)))))

    def test_an_inn_farther_than_the_member_is_no_way_back(self):
        far_inn = {n: IRONFORGE_INN for n in NAMES}
        self.assertEqual("", jm.stranded(facts(binds=far_inn)))

    def test_a_hearth_used_this_hour_or_no_bind_read_is_not_offered(self):
        self.assertEqual("", jm.stranded(facts(hearthed=("Bork",))))
        self.assertEqual("", jm.stranded(facts(binds={"Grug": TANARIS_INN})))

    def test_a_dead_or_fighting_member_does_not_hearth(self):
        self.assertEqual("", jm.stranded(facts(where(health=0))))
        self.assertEqual("", jm.stranded(facts(where(in_combat=1))))

    def test_the_family_meets_at_the_inn_only_when_all_are_bound_there(self):
        self.assertTrue(jm.one_inn(facts()))
        split = {n: TANARIS_INN for n in NAMES}
        split["Og"] = IRONFORGE_INN
        self.assertFalse(jm.one_inn(facts(binds=split)))
        self.assertFalse(jm.one_inn(facts(where(moving=("Og",)))))

    def test_dropping_the_walk_needs_an_errand_this_process_wrote(self):
        self.assertNotIn(jm.DROP_ERRAND, jm.options(facts()))
        f = facts(errand="at:1:-7203.1,-3821.1,8.6", claimant="guild bank")
        self.assertIn(jm.DROP_ERRAND, jm.options(f))

    def test_carry_on_is_always_offered_and_is_the_heuristic(self):
        self.assertIn(jm.CARRY_ON, jm.options(facts()))
        self.assertEqual(jm.CARRY_ON, jm.heuristic(facts())[0])

    def test_a_stuck_leader_drops_its_owned_walk_even_when_jev_carries_on(self):
        aim = "at:1:-7700.0,-2873.7,9.7"
        f = facts(
            where(travel=aim),
            errand=aim,
            claimant="towntrip",
        )
        self.assertEqual(sit.STUCK, f.where.lead_progress.verdict)
        self.assertEqual(jm.DROP_ERRAND, jm.heuristic(f)[0])
        judgment = ask(f, FakeJev(picks={"movement": jm.CARRY_ON}, confidence=0.99))
        self.assertEqual(jev.HEURISTIC, judgment.acted)
        self.assertEqual(jm.DROP_ERRAND, judgment.carried_out)

    def test_a_circling_leader_drops_its_owned_walk(self):
        aim = "at:1:-7700.0,-2873.7,9.7"
        w = where(travel=aim)
        w = dataclasses.replace(
            w,
            lead_progress=dataclasses.replace(
                w.lead_progress,
                verdict=sit.CIRCLING,
            ),
        )
        f = facts(w, errand=aim, claimant="towntrip")
        self.assertEqual(sit.CIRCLING, f.where.lead_progress.verdict)
        self.assertEqual(jm.DROP_ERRAND, jm.heuristic(f)[0])

    def test_a_lost_leader_keeps_carrying_on_without_an_owned_errand_or_goal(self):
        aim = "at:1:-7700.0,-2873.7,9.7"
        lost = where(travel=aim)
        self.assertEqual(sit.STUCK, lost.lead_progress.verdict)
        self.assertEqual(jm.CARRY_ON, jm.heuristic(facts(lost))[0])
        no_goal = facts(where(), errand=aim, claimant="towntrip")
        self.assertIsNone(no_goal.where.goal)
        self.assertEqual(jm.CARRY_ON, jm.heuristic(no_goal)[0])

    def test_a_progressing_leader_keeps_its_owned_walk(self):
        aim = "at:1:-6400.0,-2873.7,9.7"
        f = facts(
            where(moving=("Grug",), travel=aim),
            errand=aim,
            claimant="towntrip",
        )
        self.assertEqual(sit.MOVING, f.where.lead_progress.verdict)
        self.assertEqual(jm.CARRY_ON, jm.heuristic(f)[0])

    def test_repeat_deaths_regroup_a_ready_family_at_its_shared_inn(self):
        f = facts(where(deaths=DYING))
        self.assertEqual(jm.HEARTH_FAMILY, jm.heuristic(f)[0])
        self.assertIn(jm.HEARTH_FAMILY, jm.options(f))

    def test_repeat_deaths_drop_an_errand_if_the_family_cannot_hearth_together(self):
        f = facts(
            where(moving=("Bork",), deaths=DYING),
            errand="at:0:-8815.2,652.9,94.9",
            claimant="towntrip",
        )
        self.assertFalse(jm.one_inn(f))
        self.assertEqual(jm.DROP_ERRAND, jm.heuristic(f)[0])

    def test_repeat_death_safety_overrides_confident_carry_on(self):
        f = facts(
            where(moving=("Bork",), deaths=DYING),
            errand="at:0:-8815.2,652.9,94.9",
            claimant="towntrip",
        )
        j = ask(f, FakeJev(picks={"movement": jm.CARRY_ON}, confidence=0.99))
        self.assertEqual(jev.HEURISTIC, j.acted)
        self.assertEqual(jm.DROP_ERRAND, j.carried_out)

    def test_repeat_death_hearths_the_shared_inn_even_if_jev_says_carry_on(self):
        f = facts(where(deaths=DYING))
        j = ask(f, FakeJev(picks={"movement": jm.CARRY_ON}, confidence=0.99))
        self.assertEqual(jev.HEURISTIC, j.acted)
        self.assertEqual(jm.HEARTH_FAMILY, j.carried_out)

    def test_repeat_death_safety_still_acts_in_shadow_mode(self):
        f = facts(
            where(moving=("Bork",), deaths=DYING),
            errand="at:0:-8815.2,652.9,94.9",
            claimant="towntrip",
        )
        j = ask(
            f,
            FakeJev(picks={"movement": jm.CARRY_ON}, confidence=0.99),
            {"JEV_MODE_MOVEMENT": "shadow"},
        )
        self.assertEqual(jm.DROP_ERRAND, j.heuristic)
        self.assertEqual(jm.DROP_ERRAND, j.carried_out)


class ALeaderHeldByOrderIsNotStuck(unittest.TestCase):
    """The module holds a leader still for up to twenty minutes while a member
    walks back. Its trail then reads zero yards with a goal unreached, which is
    the shape of a stuck leader and is not one: the walk must stay his (#4714).
    """

    AIM = "at:1:-7700.0,-2873.7,9.7"
    NEAR = (-6912.0, -2874.0, 9.7)

    def held(self, verdict=sit.STUCK, **book):
        intent = {
            "current_kind": "regroup",
            "current_owner": "regroup",
            "current_target": "Og",
            "current_for": 197,
            "module_age": 3,
        }
        intent.update(book)
        w = where(bork=self.NEAR, travel=self.AIM)
        self.assertEqual(sit.STUCK, w.lead_progress.verdict)
        w = dataclasses.replace(
            w,
            intent=intent,
            progress=dict(w.progress, Grug=verdict),
            lead_progress=dataclasses.replace(w.lead_progress, verdict=verdict),
        )
        return facts(w, errand=self.AIM, claimant="attunement")

    def test_it_keeps_its_walk_and_nobody_is_asked(self):
        for verdict in (sit.STUCK, sit.CIRCLING):
            with self.subTest(verdict=verdict):
                f = self.held(verdict)
                self.assertEqual("", jm.trouble(f))
                self.assertEqual(jm.CARRY_ON, jm.heuristic(f)[0])

    def test_a_leader_that_should_be_walking_is_still_stuck(self):
        for kind in ("errand", "quest", "none", None):
            with self.subTest(kind=kind):
                f = self.held(current_kind=kind)
                self.assertIn("the leader is stuck", jm.trouble(f))
                self.assertEqual(jm.DROP_ERRAND, jm.heuristic(f)[0])

    def test_a_book_gone_quiet_proves_no_hold(self):
        for age in (jev_family_intent.FRESH_SECONDS + 1, None):
            with self.subTest(age=age):
                f = self.held(module_age=age)
                self.assertIn("the leader is stuck", jm.trouble(f))
                self.assertEqual(jm.DROP_ERRAND, jm.heuristic(f)[0])

    def test_repeat_deaths_end_the_walk_of_a_held_leader_too(self):
        f = self.held()
        w = dataclasses.replace(f.where, deaths={"count": jm.DYING_DEATHS})
        f = facts(w, binds={}, errand=self.AIM, claimant="attunement")
        self.assertEqual(jm.DROP_ERRAND, jm.heuristic(f)[0])


class ShadowByDefault(unittest.TestCase):
    """#584: over 907 judgments movement agreed 37% to 46% in every confidence
    bucket (#583); its confidence carries no signal, so it does not act."""

    def test_the_default_is_shadow(self):
        self.assertEqual(jm.policy({}).mode, jev.SHADOW)

    def test_a_confident_disagreement_is_recorded_and_not_carried_out(self):
        j = ask(
            facts(),
            FakeJev(picks={"movement": jm.HEARTH_STRAGGLER}, confidence=0.99),
            {},
        )
        self.assertEqual(jm.HEARTH_STRAGGLER, j.jev)
        self.assertEqual(jev.HEURISTIC, j.acted)
        self.assertEqual("", j.carried_out)

    def test_off_still_carries_out_nothing(self):
        j = jm.Judgment(
            subject="Grug",
            heuristic=jm.HEARTH_FAMILY,
            heuristic_why="",
            mode=jev.OFF,
            status="",
        )
        self.assertEqual("", j.carried_out)


class WhenItIsAsked(unittest.TestCase):
    def test_a_quiet_family_is_not_asked(self):
        fake = FakeJev()
        f = facts(where(bork=(-6912.0, -2874.0, 9.7)))
        self.assertEqual("", jm.trouble(f))
        self.assertIsNone(ask(f, fake))
        self.assertEqual([], fake.requests)

    def test_trouble_names_the_straggler_the_lost_leader_and_the_deaths(self):
        self.assertIn("far from the leader", jm.trouble(facts()))
        dying = facts(where(bork=(-6912.0, -2874.0, 9.7), deaths=DYING))
        self.assertIn("2 deaths", jm.trouble(dying))
        stuck = facts(
            where(bork=(-6912.0, -2874.0, 9.7), travel="at:1:-7700.0,-2873.7,9.7")
        )
        self.assertIn("the leader is stuck", jm.trouble(stuck))

    def test_off_asks_nothing(self):
        fake = FakeJev()
        self.assertIsNone(ask(facts(), fake, {"JEV_MODE_MOVEMENT": "off"}))
        self.assertEqual([], fake.requests)


class JevActs(unittest.TestCase):
    def test_a_confident_hearth_is_carried_out(self):
        fake = FakeJev(picks={"movement": jm.HEARTH_STRAGGLER}, confidence=0.8)
        j = ask(facts(), fake)
        self.assertEqual(jev.JEV, j.acted)
        self.assertEqual(jm.HEARTH_STRAGGLER, j.carried_out)
        self.assertEqual("Bork", j.straggler)
        state = fake.requests[0]["state"]
        self.assertIn("situation", state)
        self.assertIn("far from the leader", state["why_now"])

    def test_below_the_threshold_nothing_changes(self):
        fake = FakeJev(picks={"movement": jm.HEARTH_STRAGGLER}, confidence=0.7)
        j = ask(facts(), fake)
        self.assertEqual(jev.HEURISTIC, j.acted)
        self.assertEqual("", j.carried_out)

    def test_carry_on_carries_out_nothing_even_when_confident(self):
        j = ask(facts(), FakeJev(picks={"movement": jm.CARRY_ON}, confidence=0.95))
        self.assertEqual("", j.carried_out)

    def test_the_threshold_is_the_operators_to_move(self):
        fake = FakeJev(picks={"movement": jm.HEARTH_STRAGGLER}, confidence=0.7)
        j = ask(facts(), fake, dict(ACT, JEV_THRESHOLD_MOVEMENT="0.6"))
        self.assertEqual(jm.HEARTH_STRAGGLER, j.carried_out)

    def test_the_record_line_and_view_name_the_kind(self):
        j = ask(facts(), FakeJev(picks={"movement": jm.HEARTH_STRAGGLER}))
        self.assertTrue(j.line().startswith("movement: family=Grug"))
        self.assertEqual("How a family gets moving again", jevview.KINDS[jm.KIND])


# The Horde family on 2026-09-24 at 04:05 UTC (#297): the leader at its
# hearthstone point in Durotar, three members bound there walking back from
# thousands of yards away, and Zork, bound in Mulgore, held still in the Barrens.
HORDE = ("Zug", "Oz", "Uzza", "Zork", "Zrog")
VALLEY = sit.Point(1, -619.0, -4252.0, 38.0)
MULGORE = sit.Point(1, -2918.0, -258.0, 60.0)
HORDE_BINDS = {
    "Zug": VALLEY,
    "Oz": VALLEY,
    "Uzza": VALLEY,
    "Zrog": VALLEY,
    "Zork": MULGORE,
}


def horde(moving=("Oz", "Uzza", "Zrog"), **kw):
    rows = [
        snap("Zug", -611.0, -4320.0, 40.0, zone=14),
        snap("Oz", 3473.0, 800.0, 30.0, zone=331),
        snap("Uzza", 2036.0, -3675.0, 90.0, zone=16),
        snap("Zork", -2046.0, -2664.0, 92.0, zone=17),
        snap(
            "Zrog",
            2272.0,
            -2200.0,
            100.0,
            zone=331,
            in_combat=kw.get("zrog_fighting", 0),
        ),
    ]
    tr = sit.Tracker()
    for i in range(8):
        for r in rows:
            dx = i * 20.0 if r["name"] in moving else 0.0
            tr.record(
                r["name"],
                sit.Point(1, r["pos_x"] + dx, r["pos_y"], r["pos_z"]),
                i * 30.0,
            )
    return sit.build(HORDE, "Zug", rows, tr, 210.0, death_rows=[])


def horde_facts(w=None, hearthed=()):
    return jm.Facts(
        family="Zug",
        where=w or horde(),
        binds=dict(HORDE_BINDS),
        hearthed=frozenset(hearthed),
    )


class TheFamilyHearthsToItsLeader(unittest.TestCase):
    """#297: members bound where the leader stands hearth, walking or not."""

    def test_the_members_bound_at_the_leaders_hearth_point_are_offered(self):
        f = horde_facts()
        self.assertEqual(("Oz", "Uzza", "Zrog"), jm.homeward(f))
        self.assertIn(jm.HEARTH_TO_LEADER, jm.options(f))
        # Neither older hearth fits this family, which is why nothing was asked.
        self.assertEqual("", jm.stranded(f))
        self.assertFalse(jm.one_inn(f))

    def test_the_family_is_asked_without_a_death_or_a_still_member(self):
        f = horde_facts(horde(moving=("Oz", "Uzza", "Zrog", "Zork")))
        self.assertIn("hearthstone point", jm.trouble(f))
        fake = FakeJev(picks={"movement": jm.HEARTH_TO_LEADER}, confidence=0.9)
        j = ask(f, fake)
        self.assertEqual(jm.HEARTH_TO_LEADER, j.carried_out)
        self.assertEqual(("Oz", "Uzza", "Zrog"), j.homeward)

    def test_a_fighting_member_or_a_used_hearthstone_is_left_walking(self):
        self.assertEqual(
            ("Oz", "Uzza"), jm.homeward(horde_facts(horde(zrog_fighting=1)))
        )
        self.assertEqual(("Uzza", "Zrog"), jm.homeward(horde_facts(hearthed=("Oz",))))

    def test_a_leader_passing_by_is_not_a_leader_standing_there(self):
        f = horde_facts(horde(moving=("Zug", "Oz", "Uzza", "Zrog")))
        self.assertEqual((), jm.homeward(f))
        self.assertNotIn(jm.HEARTH_TO_LEADER, jm.options(f))

    def test_a_member_already_near_the_leader_does_not_hearth(self):
        rows_near = horde_facts()
        near = dict(HORDE_BINDS)
        near["Oz"] = sit.Point(1, -1500.0, -4000.0, 40.0)
        f = jm.Facts(family="Zug", where=rows_near.where, binds=near)
        self.assertNotIn("Oz", jm.homeward(f))

    def test_the_bridge_writes_one_hearth_per_member_named(self):
        written = []
        ns = _load(
            ["_carry_out_movement"],
            {
                "asyncio": asyncio,
                "time": __import__("time"),
                "jev_movement": jm,
                "campaignqueue": __import__("campaignqueue"),
                "log": types.SimpleNamespace(info=lambda *a: None),
                "_insert_hearth": written.append,
                "_release_trade_errand": lambda c, a: True,
            },
        )
        f = horde_facts()
        j = ask(f, FakeJev(picks={"movement": jm.HEARTH_TO_LEADER}, confidence=0.9))
        asyncio.run(
            ns["_carry_out_movement"](types.SimpleNamespace(), "Zug", f, j, None)
        )
        self.assertEqual(["Oz", "Uzza", "Zrog"], written)


class TheSlotRemembersAWalkGivenUp(unittest.TestCase):
    def test_an_abandoned_aim_is_refused_to_its_claimant(self):
        aim = "at:1:-7203.1,-3821.1,8.6"
        slot = townslot.Slot()
        slot.holder = townslot.Holder("guild bank", "Grug", aim, 0.0)
        slot.abandon("guild bank", aim, True, 100.0)
        self.assertIsNone(slot.holder)
        self.assertTrue(slot.spent("guild bank", aim, 200.0))
        again = slot.want(
            claimant="guild bank",
            character="Grug",
            aim=aim,
            leader="Grug",
            column="",
            retaskable=(),
            now=200.0,
        )
        self.assertEqual(townslot.SLOT_WAIT, again.verdict)
        self.assertFalse(slot.spent("guild bank", aim, 100.0 + townslot.SPENT_SECONDS))


class TheLeaderBeneathTheGround(unittest.TestCase):
    """The Zug family, 2026-11-09: the leader stood 63 yards below the ground
    its four followers stood on, in Tirisfal, with no navmesh under it. Every
    town errand failed after two seconds for hours and the dungeon campaign
    never started. Nothing the family does walks a character up from below
    the ground, so the leader uses the hearthstone."""

    def under(self, leader_z=-25.3, others_z=37.6, moving=(), **kw):
        rows = [snap("Grug", -6911.6, -2873.7, leader_z, **kw)]
        for i, n in enumerate(NAMES[1:]):
            rows.append(snap(n, -6911.0 + i, -2874.0, others_z))
        tr = sit.Tracker()
        for i in range(8):
            for r in rows:
                dx = i * 20.0 if r["name"] in moving else 0.0
                tr.record(
                    r["name"],
                    sit.Point(r["map_id"], r["pos_x"] + dx, r["pos_y"], r["pos_z"]),
                    i * 30.0,
                )
        return sit.build(
            NAMES, "Grug", rows, tr, 210.0, leader_travel="", death_rows=[]
        )

    def waiting_at_lothos(self):
        """The leader has arrived and waits; the four are on the road to him,
        38 yards away on the map, 75 yards higher and 500 yards behind."""
        rows = [snap("Grug", -7509.0, -1040.0, 181.0)]
        rows += [snap(n, -7547.0 + i, -1029.0, 256.0) for i, n in enumerate(NAMES[1:])]
        tr = sit.Tracker()
        for i in range(8):
            for r in rows:
                at = sit.Point(r["map_id"], r["pos_x"], r["pos_y"], r["pos_z"])
                tr.record(r["name"], at, i * 30.0)
        return sit.build(
            NAMES, "Grug", rows, tr, 210.0, leader_travel="", death_rows=[]
        )

    def test_a_leader_far_below_the_members_beside_it_may_hearth(self):
        f = facts(self.under())
        self.assertEqual("Grug", jm.beneath(f))
        self.assertIn(jm.HEARTH_LEADER, jm.options(f))
        self.assertIn("below", jm.trouble(f))

    def test_the_rule_hearths_without_a_model_answer_even_in_shadow(self):
        f = facts(self.under())
        self.assertEqual(jm.HEARTH_LEADER, jm.heuristic(f)[0])
        j = ask(
            f,
            FakeJev(picks={"movement": jm.CARRY_ON}, confidence=0.99),
            {"JEV_MODE_MOVEMENT": "shadow"},
        )
        self.assertEqual(jm.HEARTH_LEADER, j.carried_out)

    def test_a_leader_on_the_same_floor_is_not_beneath_anything(self):
        self.assertEqual("", jm.beneath(facts(self.under(leader_z=30.0))))

    def test_a_leader_a_little_lower_on_a_slope_is_left_alone(self):
        self.assertEqual("", jm.beneath(facts(self.under(leader_z=10.0))))

    def test_a_walking_leader_is_left_alone(self):
        self.assertEqual("", jm.beneath(facts(self.under(moving=("Grug",)))))

    def test_a_used_hearthstone_or_a_fight_leaves_it_to_the_rest(self):
        self.assertEqual("", jm.beneath(facts(self.under(), hearthed=("Grug",))))
        self.assertEqual("", jm.beneath(facts(self.under(in_combat=1))))

    def test_nobody_beside_the_leader_says_nothing_about_the_ground(self):
        w = where(bork=(-8182.8, -2090.9, -114.3))
        self.assertEqual("", jm.beneath(facts(w)))

    def test_the_bridge_hearths_the_leader(self):
        written = []
        ns = _load(
            ["_carry_out_movement"],
            {
                "asyncio": asyncio,
                "time": __import__("time"),
                "jev_movement": jm,
                "campaignqueue": __import__("campaignqueue"),
                "log": types.SimpleNamespace(info=lambda *a: None),
                "_insert_hearth": written.append,
                "_release_trade_errand": lambda c, a: True,
            },
        )
        f = facts(self.under())
        j = ask(f, FakeJev(picks={"movement": jm.CARRY_ON}, confidence=0.99))
        asyncio.run(
            ns["_carry_out_movement"](types.SimpleNamespace(), "Grug", f, j, None)
        )
        self.assertEqual(["Grug"], written)


class AMemberOnAGuildRunDoesNotSuspendTheLeadersRescue(unittest.TestCase):
    """#2144: Uzza was inside Razorfen Downs on a guild run while the Zug leader
    stood under the Tirisfal ground; the movement pass skipped the family."""

    def run_pass(
        self, w, family_mid_run, leader_mid_run=False, job="quest", picked=None
    ):
        written = []
        recorded = []

        async def mid_run(names):
            return leader_mid_run if list(names) == ["Grug"] else family_mid_run

        async def facts_of(key, names, leader):
            return facts(w)

        async def record(key, judgment):
            recorded.append(judgment.heuristic)

        async def carry_out(key, f, judgment, slot):
            written.append(judgment.carried_out)

        ns = _load(
            ["_movement_due", "_movement_for", "_leader_stand_facts"],
            {
                "asyncio": asyncio,
                "time": __import__("time"),
                "jev_movement": jm,
                "campaignqueue": __import__("campaignqueue"),
                "jobs": __import__("jobs"),
                "raidrun": __import__("raidrun"),
                "_raid_picked": lambda: picked or {},
                "_staging_phase": lambda leader: "",
                "_leader_walk_ends": lambda leader: [],
            },
        )
        me = types.SimpleNamespace(
            _movement_seen={},
            _mid_run=mid_run,
            _movement_facts=facts_of,
            _movement_record=record,
            _carry_out_movement=carry_out,
            _travel_slot_of=lambda key: None,
            _jev=jev.Client("k", transport=FakeJev()),
        )
        fam = {"names": list(NAMES), "leader": {"name": "Grug", "job": job}}
        me._movement_due = types.MethodType(ns["_movement_due"], me)
        asyncio.run(ns["_movement_for"](me, "k", fam, jm.policy(ACT)))
        return written, recorded

    def test_the_fallen_leader_hearths_while_a_member_is_on_a_guild_run(self):
        w = TheLeaderBeneathTheGround().under()
        written, _ = self.run_pass(w, family_mid_run=True)
        self.assertEqual([jm.HEARTH_LEADER], written)

    def test_nothing_else_is_done_for_a_family_with_a_member_on_a_guild_run(self):
        written, recorded = self.run_pass(where(), family_mid_run=True)
        self.assertEqual(([], []), (written, recorded))

    def test_a_leader_inside_a_run_is_never_hearthed(self):
        w = TheLeaderBeneathTheGround().under()
        written, recorded = self.run_pass(w, family_mid_run=True, leader_mid_run=True)
        self.assertEqual(([], []), (written, recorded))

    def test_two_deaths_do_not_send_a_raids_family_home_from_the_door(self):
        w = where(bork=(-6912.0, -2874.0, 9.7), deaths=DYING)
        written, _ = self.run_pass(w, family_mid_run=False)
        self.assertEqual([jm.HEARTH_FAMILY], written, "a questing family goes home")
        for job in ("raid:moltencore", "raid:ubrs"):
            with self.subTest(job=job):
                written, recorded = self.run_pass(w, family_mid_run=False, job=job)
                self.assertEqual(([], []), (written, recorded))

    def test_a_leader_waiting_in_his_own_familys_muster_stays(self):
        w = TheLeaderBeneathTheGround().waiting_at_lothos()
        names = frozenset(NAMES)
        passed = self.run_pass(
            w, family_mid_run=False, job="farm", picked={"k": ("moltencore", names)}
        )
        self.assertEqual(([], []), passed)
        for picked in ({"other": ("moltencore", names)}, {"k": ("ubrs", names)}):
            with self.subTest(picked=picked):
                written, _ = self.run_pass(
                    w, family_mid_run=False, job="farm", picked=picked
                )
                self.assertEqual([jm.HEARTH_LEADER], written)

    def test_a_raids_leader_below_the_road_his_family_is_on_stays(self):
        w = TheLeaderBeneathTheGround().waiting_at_lothos()
        written, _ = self.run_pass(w, family_mid_run=False)
        self.assertEqual([jm.HEARTH_LEADER], written, "a questing leader is rescued")
        for job in ("raid:moltencore", "raid:ubrs"):
            with self.subTest(job=job):
                written, recorded = self.run_pass(w, family_mid_run=False, job=job)
                self.assertEqual(([], []), (written, recorded))


class TheBridge(unittest.TestCase):
    """_movement_due and _carry_out_movement, run on fakes."""

    def load(self):
        written = {"hearth": [], "release": []}
        ns = _load(
            ["_movement_due", "_carry_out_movement"],
            {
                "asyncio": asyncio,
                "time": __import__("time"),
                "jobs": __import__("jobs"),
                "jev_movement": jm,
                "campaignqueue": __import__("campaignqueue"),
                "log": types.SimpleNamespace(info=lambda *a: None),
                "_insert_hearth": written["hearth"].append,
                "_release_trade_errand": lambda c, a: (
                    written["release"].append((c, a)) or True
                ),
            },
        )
        me = types.SimpleNamespace(_movement_seen={})
        return ns, me, written

    def test_not_during_a_dungeon_job_or_inside_its_clocks(self):
        ns, me, _ = self.load()
        due = ns["_movement_due"]
        self.assertTrue(due(me, "Grug", "quest", 1000.0))
        self.assertFalse(due(me, "Grug", "dungeon:ragefire", 1000.0))
        me._movement_seen["Grug"] = {"asked": 900.0}
        self.assertFalse(due(me, "Grug", "quest", 1000.0))
        me._movement_seen["Grug"] = {"asked": 0.0, "acted": 900.0}
        self.assertFalse(due(me, "Grug", "quest", 1000.0))

    def test_a_hearth_is_one_row_per_member(self):
        ns, me, written = self.load()
        f = facts()
        j = ask(f, FakeJev(picks={"movement": jm.HEARTH_STRAGGLER}, confidence=0.9))
        asyncio.run(ns["_carry_out_movement"](me, "Grug", f, j, None))
        self.assertEqual(["Bork"], written["hearth"])
        j = ask(f, FakeJev(picks={"movement": jm.HEARTH_FAMILY}, confidence=0.9))
        written["hearth"].clear()
        asyncio.run(ns["_carry_out_movement"](me, "Grug", f, j, None))
        self.assertEqual(list(NAMES), written["hearth"])

    def test_dropping_the_walk_releases_the_aim_and_spends_it(self):
        ns, me, written = self.load()
        aim = "at:1:-7203.1,-3821.1,8.6"
        f = facts(errand=aim, claimant="guild bank")
        slot = townslot.Slot()
        slot.holder = townslot.Holder("guild bank", "Grug", aim, 0.0)
        j = ask(f, FakeJev(picks={"movement": jm.DROP_ERRAND}, confidence=0.9))
        asyncio.run(ns["_carry_out_movement"](me, "Grug", f, j, slot))
        self.assertEqual([("Grug", aim)], written["release"])
        self.assertIsNone(slot.holder)

    def test_the_loop_runs_in_both_lists(self):
        self.assertEqual(1, BRIDGE.count('_Pass("_movement_loop"),'))
        # A hearth that did not happen (error, or a cast that never started)
        # starts no cooldown.
        self.assertIn("AND status NOT IN ('error', 'unchanged') AND created_at", BRIDGE)


if __name__ == "__main__":
    unittest.main()
