"""The Molten Core attunement step (attunestep.py): when the family walks to
Lothos Riftwaker, which quest row each member gets there, and when the planner
waits for it."""

import ast
import logging
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import attunestep  # noqa: E402
import guildjobs  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
with open(os.path.join(ROOT, "bridge.py")) as f:
    BRIDGE = f.read()

# The dev realm's own rows (read-only, 2026-09-24): Lothos's spawn, and the two
# attunement rows with their MinLevel and AllowableRaces.
SPAWN = (0, -7508.63, -1039.84, 180.995)
QUESTS = (
    attunestep.QuestRow(7487, 55, 690),
    attunestep.QuestRow(7848, 55, 1101),
)
HUMAN, DWARF, ORC = 1, 3, 2
FAMILY = ("Grug", "Grog", "Bork", "Og", "Ugga")


def member(name, *, race=HUMAN, level=60, at=None, map_id=0, **kw):
    x, y, z = at if at is not None else (-8900.0, 560.0, 94.0)
    return attunestep.Member(name, level, race, map_id, x, y, z, **kw)


def at_lothos(name, **kw):
    return member(name, at=(SPAWN[1] + 3.0, SPAWN[2], SPAWN[3]), **kw)


def facts(members, **kw):
    base = dict(
        family="Grug",
        leader="Grug",
        members=tuple(members),
        quests=QUESTS,
        spawn=SPAWN,
        job="quest",
        due=True,
    )
    base.update(kw)
    return attunestep.Facts(**base)


class WhichRow(unittest.TestCase):
    def test_the_row_every_members_race_may_take(self):
        alliance = [member(n) for n in FAMILY]
        self.assertEqual(attunestep.quest_for(alliance, QUESTS).quest_id, 7848)
        horde = [member(n, race=ORC) for n in FAMILY]
        self.assertEqual(attunestep.quest_for(horde, QUESTS).quest_id, 7487)
        self.assertIsNone(
            attunestep.quest_for([member("A"), member("B", race=ORC)], QUESTS)
        )

    def test_the_commands(self):
        self.assertEqual(attunestep.command(attunestep.TAKE, 7848), "take quest:7848")
        self.assertEqual(
            attunestep.command(attunestep.TURN_IN, 7848), "turnin quest:7848"
        )


class WhenItWaits(unittest.TestCase):
    def test_every_member_attuned_is_done(self):
        s = attunestep.step(facts([member(n, rewarded=True) for n in FAMILY]))
        self.assertEqual(s.verdict, attunestep.DONE)
        self.assertFalse(s.hold_planner)

    def test_below_the_quests_minimum_waits(self):
        zug = [member(n, race=ORC, level=29) for n in ("Zug", "Zrog")]
        s = attunestep.step(facts(zug, leader="Zug"))
        self.assertEqual(s.verdict, attunestep.WAIT)
        self.assertIn("below level 55", s.line)
        self.assertFalse(s.hold_planner)

    def test_on_kalimdor_it_waits_for_the_crossing(self):
        """Measured 2026-09-24: the family stood in the Barrens, map 1."""
        s = attunestep.step(facts([member(n, map_id=1) for n in FAMILY]))
        self.assertEqual(s.verdict, attunestep.WAIT)
        self.assertIn("Eastern Kingdoms", s.line)
        self.assertFalse(s.hold_planner, "the planner may take the family across")
        self.assertFalse(s.aim)

    def test_an_unread_member_is_not_on_the_eastern_kingdoms(self):
        members = [member(n) for n in FAMILY[:4]] + [member("Ugga", map_id=None)]
        s = attunestep.step(facts(members))
        self.assertEqual(s.verdict, attunestep.WAIT)
        self.assertIn("Ugga unread", s.line)

    def test_queued_runs_come_first(self):
        s = attunestep.step(facts([member(n) for n in FAMILY], due=False))
        self.assertEqual(s.verdict, attunestep.WAIT)
        self.assertIn("after the family's queued runs", s.line)
        self.assertFalse(s.hold_planner)

    def test_another_job_holds_the_planner_and_moves_nobody(self):
        s = attunestep.step(facts([member(n) for n in FAMILY], job="town run"))
        self.assertEqual(s.verdict, attunestep.WAIT)
        self.assertTrue(s.hold_planner)
        self.assertFalse(s.aim or s.rows)
        mid = attunestep.step(facts([member(n) for n in FAMILY], mid_run=True))
        self.assertIn("mid-run", mid.line)

    def test_holding_the_quest_without_a_fragment_is_blackrock_depths(self):
        members = [member(n, status=attunestep.STATUS_INCOMPLETE) for n in FAMILY]
        s = attunestep.step(facts(members))
        self.assertEqual(s.verdict, attunestep.BLACKROCK)
        self.assertIn("Blackrock Depths is next", s.line)
        self.assertFalse(s.hold_planner)

    def test_no_spawn_or_no_row_is_said(self):
        self.assertIn(
            "no spawn", attunestep.step(facts([member("Grug")], spawn=None)).line
        )
        self.assertIn(
            "no row admits the race",
            attunestep.step(facts([member("Grug")], quests=())).line,
        )


class PerMember(unittest.TestCase):
    """One member under the level or of the other mask never holds the rest."""

    def test_an_under_level_member_does_not_hold_the_others(self):
        members = [at_lothos("Zug", race=ORC), at_lothos("Zrog", race=ORC)]
        members.append(at_lothos("Grug", race=ORC, level=52))
        s = attunestep.step(facts(members, leader="Zug"))
        self.assertEqual(s.verdict, attunestep.GO)
        self.assertEqual(
            list(s.rows), [("Zug", "take quest:7487"), ("Zrog", "take quest:7487")]
        )
        self.assertIn("not yet: Grug below level 55", s.line)

    def test_a_cross_mask_member_takes_their_own_row(self):
        members = [at_lothos("A"), at_lothos("B", race=ORC)]
        s = attunestep.step(facts(members, leader="A"))
        self.assertEqual(
            list(s.rows), [("A", "take quest:7848"), ("B", "take quest:7487")]
        )

    def test_a_race_no_row_admits_is_named_not_waited_on(self):
        members = [at_lothos("A"), at_lothos("B", race=ORC)]
        s = attunestep.step(facts(members, leader="A", quests=QUESTS[1:]))
        self.assertEqual(s.verdict, attunestep.GO)
        self.assertEqual([r[0] for r in s.rows], ["A"])
        self.assertIn("not yet: B no row admits the race", s.line)

    def test_nobody_able_waits_and_names_each_reason(self):
        members = [member("A", level=50), member("B", level=52)]
        s = attunestep.step(facts(members))
        self.assertEqual(s.verdict, attunestep.WAIT)
        self.assertIn("A, B below level 55", s.line)
        self.assertFalse(s.hold_planner)

    def test_a_low_member_holding_the_quest_blocks_nobody(self):
        members = [at_lothos("A"), member("B", level=20, status=3)]
        s = attunestep.step(facts(members, leader="A"))
        self.assertEqual(list(s.rows), [("A", "take quest:7848")])
        self.assertNotIn("not yet", s.line)

    def test_the_hold_is_unchanged_when_every_member_can_take_it(self):
        s = attunestep.step(facts([member(n) for n in FAMILY]))
        self.assertTrue(s.hold_planner)
        self.assertNotIn("not yet", s.line)


class PositionIsNamed(unittest.TestCase):
    def test_the_member_off_the_continent_is_the_one_named(self):
        members = [member("A"), member("B"), member("C", map_id=1)]
        s = attunestep.step(facts(members, leader="A"))
        self.assertEqual(s.verdict, attunestep.WAIT)
        self.assertIn("C is not there", s.line)
        self.assertNotIn("B is not there", s.line)


class WhenItWalks(unittest.TestCase):
    def test_far_from_lothos_the_leader_walks_and_the_planner_waits(self):
        s = attunestep.step(facts([member(n) for n in FAMILY]))
        self.assertEqual(s.verdict, attunestep.GO)
        self.assertTrue(s.hold_planner and s.aim)
        self.assertFalse(s.rows or s.release)
        self.assertIn("Grug walks the family to Lothos Riftwaker", s.line)
        self.assertIn("yards", s.line)

    def test_the_walk_in_is_aimed_at_the_corridor_point_beside_him(self):
        """A bare entry finds only creatures with a town service, and Lothos
        has none. A walk of its own making crosses the lava."""
        s = attunestep.step(facts([member(n) for n in FAMILY]))
        self.assertEqual(s.point, "at:0:-7509.3,-1050.7,182.7")

    def test_from_the_corridor_the_leader_hops_to_lothos_himself(self):
        s = attunestep.step(facts([member(n, at=attunestep.WAY[1:]) for n in FAMILY]))
        self.assertTrue(s.aim and not s.release)
        self.assertEqual(s.point, "at:0:-7508.6,-1039.8,181.0")
        self.assertEqual(len(s.rows), len(FAMILY), "in reach already: rows are written")

    def test_beside_him_the_hop_is_handed_back(self):
        there = attunestep.step(facts([at_lothos(n) for n in FAMILY]))
        self.assertTrue(there.release and not there.aim)
        self.assertEqual(there.point, "at:0:-7508.6,-1039.8,181.0")

    def test_only_his_own_ledge_is_a_hop(self):
        self.assertTrue(attunestep.hop("at:0:-7508.6,-1039.8,181.0"))
        self.assertFalse(attunestep.hop(attunestep.WAY_AIM))
        self.assertFalse(attunestep.hop("at:1:-7508.6,-1039.8,181.0"))
        self.assertFalse(attunestep.hop("at:0:-7215.0,-1249.0,250.0"))
        self.assertFalse(attunestep.hop("vendor"))

    def test_at_lothos_each_member_in_reach_takes_the_quest(self):
        members = [at_lothos(n) for n in FAMILY[:4]] + [member("Ugga")]
        s = attunestep.step(facts(members))
        self.assertEqual(s.verdict, attunestep.GO)
        self.assertEqual(
            [r for r in s.rows],
            [(n, "take quest:7848") for n in FAMILY[:4]],
        )
        self.assertTrue(s.release, "the leader is there: the walk is handed back")
        self.assertFalse(s.aim)

    def test_a_row_is_not_written_twice_inside_the_retry(self):
        members = [at_lothos(n) for n in FAMILY]
        recent = frozenset({("Grug", "take quest:7848"), ("Grog", "take quest:7848")})
        s = attunestep.step(facts(members, recent=recent))
        self.assertEqual([r[0] for r in s.rows], ["Bork", "Og", "Ugga"])

    def test_a_complete_quest_is_handed_in_and_the_attuned_are_left_alone(self):
        members = [
            at_lothos("Grug", status=attunestep.STATUS_COMPLETE),
            at_lothos("Grog", rewarded=True),
            at_lothos("Bork", status=attunestep.STATUS_INCOMPLETE),
        ]
        s = attunestep.step(facts(members))
        self.assertEqual(s.rows, (("Grug", "turnin quest:7848"),))

    def test_the_horde_row_for_the_horde(self):
        members = [at_lothos(n, race=ORC) for n in ("Zug", "Zrog")]
        s = attunestep.step(facts(members, leader="Zug", family="Zug"))
        self.assertEqual(s.rows[0], ("Zug", "take quest:7487"))


class TheRows(unittest.TestCase):
    def test_facts_from_the_statements_rows(self):
        f = attunestep.facts_from_rows(
            "Grug",
            "Grug",
            ["Grug", "Ugga"],
            [
                {"name": "Grug", "level": 60, "race": 1},
                {"name": "Ugga", "level": 60, "race": 3},
            ],
            [
                {
                    "name": "Grug",
                    "map_id": 0,
                    "pos_x": -7505.0,
                    "pos_y": -1040.0,
                    "pos_z": 181.0,
                }
            ],
            [{"name": "Ugga", "quest": 7848}],
            [{"name": "Grug", "quest": 7848, "status": 1}],
            [
                {"ID": 7487, "MinLevel": 55, "AllowableRaces": 690},
                {"ID": 7848, "MinLevel": 55, "AllowableRaces": 1101},
            ],
            [
                {
                    "map": 0,
                    "position_x": -7508.63,
                    "position_y": -1039.84,
                    "position_z": 180.995,
                }
            ],
            [{"target_name": "Grug", "command": "turnin quest:7848"}],
            job="quest",
            due=True,
        )
        grug, ugga = f.members
        self.assertEqual((grug.map_id, grug.status, grug.rewarded), (0, 1, False))
        self.assertTrue(attunestep.in_reach(grug, f.spawn))
        self.assertIsNone(ugga.map_id, "no fresh snapshot is unread, not map 0")
        self.assertTrue(ugga.rewarded)
        self.assertEqual(f.quests[1], attunestep.QuestRow(7848, 55, 1101))
        self.assertIn(("Grug", "turnin quest:7848"), f.recent)

    def test_the_snapshot_age_is_the_constant(self):
        self.assertIn(
            "INTERVAL %d SECOND" % attunestep.SNAPSHOT_MAX_AGE_SECONDS,
            attunestep.SNAPSHOT_SQL,
        )

    def test_the_switch(self):
        self.assertTrue(attunestep.enabled({}))
        self.assertFalse(attunestep.enabled({"ATTUNEMENT_STEP": "off"}))


class TheBridgeCarriesItOut(unittest.TestCase):
    def test_the_step_runs_before_the_planner_and_holds_it(self):
        body = BRIDGE[BRIDGE.index("    async def _plan_campaigns(") :]
        body = body[: body.index("    async def _plan_campaign(")]
        attune = body.index("held = await self._attunement_pass(pending, fams)")
        self.assertLess(attune, body.index("for key, fam in sorted(fams.items()):"))
        self.assertIn("            if key in held:\n                continue", body)

    def test_a_family_in_the_profession_loop_is_not_stood_down(self):
        start = BRIDGE.index("    async def _attunement_for(")
        body = BRIDGE[start : BRIDGE.index("    def _attune_hold_spent(", start)]
        self.assertNotIn("_prof_loop_family", body)
        self.assertNotIn("_prof_loop_quiet", body)
        self.assertIn("attunestep.step(facts)", body)

    def test_a_looped_family_on_a_busy_job_still_waits_in_the_step(self):
        f = facts([at_lothos("Grug")], job="craft", due=True)
        self.assertEqual(attunestep.step(f).verdict, attunestep.WAIT)
        f = facts([at_lothos("Grug")], job="quest", due=True)
        self.assertEqual(attunestep.step(f).verdict, attunestep.GO)

    def test_the_walk_goes_through_the_town_slot_with_a_long_lease(self):
        self.assertIn(
            "claimed = await self._claim_town_slot(\n"
            "                ATTUNE_CLAIMANT, leader, step.point,",
            BRIDGE,
        )
        self.assertIn(
            "holds = step.hold_planner and (claimed or not pending.get(key))", BRIDGE
        )
        self.assertIn('ATTUNE_CLAIMANT = "%s"' % attunestep.CLAIMANT, BRIDGE)
        self.assertEqual(
            BRIDGE.count("ATTUNE_CLAIMANT: TOWN_SLOT_FLIGHT_LEASE_SECONDS"), 1
        )

    def test_a_realm_without_the_quest_kind_is_said_not_crashed(self):
        self.assertIn("overseer_command.kind has no 'quest' value", BRIDGE)
        self.assertIn("if exc.args and exc.args[0] == 1265:", BRIDGE)

    def test_the_hold_has_a_limit(self):
        self.assertIn("if now - since <= attunestep.HOLD_LIMIT_SECONDS:", BRIDGE)


def _hold_spent_owner(clock):
    """An object carrying bridge.py's own _attune_hold_spent, on a fake clock."""
    node = next(
        n
        for n in ast.walk(ast.parse(BRIDGE))
        if isinstance(n, ast.FunctionDef) and n.name == "_attune_hold_spent"
    )
    space = {
        "attunestep": attunestep,
        "time": types.SimpleNamespace(monotonic=lambda: clock[0]),
        "log": logging.getLogger("test-attunestep"),
    }
    module = ast.Module(body=[node], type_ignores=[])
    exec(compile(module, "bridge.py", "exec"), space)  # noqa: S102 - bridge.py's own method
    owner = types.SimpleNamespace(_attune_said={}, _attune_since={})
    owner.spent = types.MethodType(space["_attune_hold_spent"], owner)
    return owner


class TheHoldLimit(unittest.TestCase):
    """The limit on holding the planner (#2424). Live on 2026-12-08 a family
    waited past it for the profession loop's farm job; when the job ended the
    step said 'Tug walks the family to Lothos Riftwaker' for 13 minutes, and
    the spent hold kept that walk from ever being claimed."""

    LIMIT = attunestep.HOLD_LIMIT_SECONDS

    def setUp(self):
        self.clock = [1000.0]
        self.owner = _hold_spent_owner(self.clock)
        family = [member(n) for n in FAMILY]
        self.wait = attunestep.step(facts(family, job="farm:herbalism"))
        self.go = attunestep.step(facts(family))
        self.free = attunestep.step(facts(family, due=False))
        self.assertEqual(
            (self.wait.verdict, self.wait.hold_planner), (attunestep.WAIT, True)
        )
        self.assertEqual((self.go.verdict, self.go.hold_planner), (attunestep.GO, True))
        self.assertFalse(self.free.hold_planner)

    def spent(self, step, at):
        self.clock[0] = 1000.0 + at
        return self.owner.spent("Grug", "Grug's family", step)

    def test_a_wait_for_another_job_is_given_back_past_the_limit(self):
        self.assertFalse(self.spent(self.wait, 0))
        self.assertFalse(self.spent(self.wait, self.LIMIT))
        self.assertTrue(self.spent(self.wait, self.LIMIT + 60))

    def test_a_spent_wait_does_not_spend_the_walk(self):
        self.spent(self.wait, 0)
        self.assertTrue(self.spent(self.wait, self.LIMIT + 60))
        self.assertFalse(self.spent(self.go, self.LIMIT + 120))
        self.assertFalse(self.spent(self.go, 2 * self.LIMIT))

    def test_the_walk_has_its_own_limit(self):
        self.spent(self.wait, 0)
        self.spent(self.go, 600)
        self.assertFalse(self.spent(self.go, 600 + self.LIMIT))
        self.assertTrue(self.spent(self.go, 660 + self.LIMIT))

    def test_going_back_to_the_wait_does_not_restart_its_clock(self):
        self.spent(self.wait, 0)
        self.spent(self.go, 600)
        self.assertTrue(self.spent(self.wait, self.LIMIT + 60))

    def test_the_stretch_ends_when_the_step_stops_holding(self):
        self.spent(self.wait, 0)
        self.assertTrue(self.spent(self.wait, self.LIMIT + 60))
        self.assertFalse(self.spent(self.free, self.LIMIT + 120))
        self.assertFalse(self.spent(self.wait, self.LIMIT + 180))

    def test_the_give_back_is_said_once_not_every_pass(self):
        self.spent(self.wait, 0)
        with self.assertLogs("test-attunestep", "WARNING") as said:
            self.spent(self.wait, self.LIMIT + 60)
            self.spent(self.wait, self.LIMIT + 180)
            self.spent(self.wait, self.LIMIT + 300)
        self.assertEqual(len(said.records), 1)


# --- the raid seats outside the campaign families (#4091) ---------------------

LOTHOS_SPAWN = 51234  # the spawn row's guid, which a guild walk names
LOTHOS_SPOT = guildjobs.Spot(
    kind="creature",
    spawn=LOTHOS_SPAWN,
    map_id=SPAWN[0],
    x=SPAWN[1],
    y=SPAWN[2],
    name="Lothos Riftwaker",
    near=int(attunestep.REACH_YARDS),
)


def seats_facts(members, **kw):
    base = dict(
        family="Cave", leader="", members=tuple(members), quests=QUESTS, spawn=SPAWN
    )
    base.update(kw)
    return attunestep.Facts(**base)


class TheRaidSeats(unittest.TestCase):
    """attunestep.seat_moves: each raid seat outside the campaign families on
    its own, never waiting for a guildmate."""

    def test_a_level_60_seat_in_no_family_and_unattuned_gets_the_walk(self):
        got = attunestep.seat_moves(seats_facts([member("Brug")]))
        self.assertEqual(got.moves, {"Brug": "take quest:7848"})
        self.assertIn("Brug goes to Lothos Riftwaker", got.line)

    def test_a_seat_that_cannot_take_it_never_holds_back_one_that_can(self):
        got = attunestep.seat_moves(
            seats_facts([member("Brug"), member("Crag", level=36)])
        )
        self.assertEqual(got.moves, {"Brug": "take quest:7848"})
        self.assertIn("not yet: Crag below level 55", got.line)

    def test_each_seat_gets_the_row_its_own_race_may_take(self):
        got = attunestep.seat_moves(
            seats_facts([member("Brug"), member("Gorrok", race=ORC)])
        )
        self.assertEqual(
            got.moves, {"Brug": "take quest:7848", "Gorrok": "take quest:7487"}
        )

    def test_a_fragment_carrier_hands_it_in_and_a_holder_needs_no_walk(self):
        got = attunestep.seat_moves(
            seats_facts(
                [
                    member("Brug", status=attunestep.STATUS_COMPLETE),
                    member("Durg", status=attunestep.STATUS_INCOMPLETE),
                    member("Diggo", rewarded=True),
                ]
            )
        )
        self.assertEqual(got.moves, {"Brug": "turnin quest:7848"})
        self.assertIn("1 of 3 attuned", got.line)
        self.assertIn("Durg holds it for Blackrock Depths", got.line)

    def test_a_seat_levelling_from_55_is_said_to_go(self):
        # #4211: a level 57 seat may take the quest, and the guild job rung
        # walks it as it walks a 60, so the line counts it among those that go.
        got = attunestep.seat_moves(
            seats_facts([member("Brug"), member("Crag", level=57)])
        )
        self.assertIn("Brug, Crag go to Lothos Riftwaker", got.line)
        self.assertNotIn("first", got.line)
        self.assertEqual(
            got.moves, {"Brug": "take quest:7848", "Crag": "take quest:7848"}
        )

    def test_with_every_ready_seat_levelling_all_are_said_to_go(self):
        # #4211 turns this case around: two seats at 57 and 56 both go, and the
        # "level to 60 first" clause is gone (bridge half in test_attune_from_55).
        got = attunestep.seat_moves(
            seats_facts([member("Crag", level=57), member("Dug", level=56)])
        )
        self.assertIn("Crag, Dug go to Lothos Riftwaker", got.line)
        self.assertNotIn("first", got.line)
        self.assertEqual(
            got.moves, {"Crag": "take quest:7848", "Dug": "take quest:7848"}
        )

    def test_no_spawn_sends_nobody(self):
        got = attunestep.seat_moves(seats_facts([member("Brug")], spawn=None))
        self.assertEqual(got.moves, {})
        self.assertIn("no spawn", got.line)

    def test_position_is_not_judged_here(self):
        # The guild job rung judges where the seat stands; an unread seat is
        # still named as needing Lothos.
        got = attunestep.seat_moves(seats_facts([member("Brug", map_id=None)]))
        self.assertEqual(got.moves, {"Brug": "take quest:7848"})


def raid_seat(name="Brug", **over):
    base = dict(
        name=name,
        guild="Cave",
        role=guildjobs.RAIDER,
        level=60,
        class_id=1,
        race=HUMAN,
        online=True,
        map_id=0,
        x=-8900.0,
        y=560.0,
        z=94.0,
        money=5000,
        eligible=False,
        free_slots=30,
        rewarded=frozenset(),
        skills={guildjobs.FIRST_AID: (300, 300), guildjobs.COOKING: (300, 300)},
    )
    base.update(over)
    return guildjobs.Member(**base)


class TheGuildJobRung(unittest.TestCase):
    """guildjobs walks a raid seat to Lothos and writes its kind='quest' row."""

    def plan(self, members, **kw):
        kw.setdefault("masters", {"Cave": "Grug"})
        return guildjobs.plan(members, **kw)

    def step(self, m, **kw):
        steps = [s for s in self.plan([m], **kw).steps if s.holder == m.name]
        return steps[0] if steps else None

    def sent(self, **over):
        return guildjobs.with_attunement(
            [raid_seat(**over)], {"Brug": "take quest:7848"}, LOTHOS_SPOT
        )[0]

    def test_a_level_60_raid_seat_walks_to_lothos_then_takes_the_quest(self):
        step = self.step(self.sent(), cap=20000.0)
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)
        self.assertEqual(step.key, 7848)
        self.assertIn("walk-to-spawn creature:%d" % LOTHOS_SPAWN, step.walk.command)
        self.assertIn("max:20000", step.walk.command)
        self.assertEqual(step.walk.kind, "job")
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows], [("quest", "take quest:7848")]
        )

    def test_a_seat_at_lothos_writes_the_row_without_a_walk(self):
        step = self.step(self.sent(x=SPAWN[1] + 3.0, y=SPAWN[2]))
        self.assertIsNone(step.walk)
        self.assertEqual([r.command for r in step.rows], ["take quest:7848"])

    def test_not_offline_dead_or_following(self):
        for over in (
            {"online": False},
            {"follows": True},
            {"alive": False},
        ):
            step = self.step(self.sent(**over))
            self.assertNotEqual(
                getattr(step, "action", ""), guildjobs.ATTUNE_ACTION, over
            )

    def test_a_seat_still_levelling_is_walked_once_the_quest_admits_it(self):
        # #4211: the quest's MinLevel is 55, so a 57 still levelling goes.
        step = self.step(self.sent(level=57))
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)

    def test_a_seat_sent_lately_waits_out_the_retry(self):
        def sent_ago(minutes):
            return guildjobs.Recent(
                name="Brug",
                action=guildjobs.ATTUNE_ACTION,
                age_minutes=minutes,
                status="failed",
                command="take quest:7848",
            )

        step = self.step(
            self.sent(), recent=(sent_ago(guildjobs.ATTUNE_RETRY_MINUTES - 1),)
        )
        self.assertNotEqual(getattr(step, "action", ""), guildjobs.ATTUNE_ACTION)
        step = self.step(
            self.sent(), recent=(sent_ago(guildjobs.ATTUNE_RETRY_MINUTES + 1),)
        )
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)

    def test_a_seat_on_another_walk_is_not_taken_from_it(self):
        plan = self.plan([self.sent()], busy={"Brug"})
        self.assertFalse([s for s in plan.steps if s.holder == "Brug"])

    def test_with_attunement_clears_a_seat_with_nothing_to_do(self):
        (out,) = guildjobs.with_attunement([self.sent()], {}, LOTHOS_SPOT)
        self.assertIsNone(out.attune)

    def test_only_a_take_or_turnin_quest_row_is_put_on_a_seat(self):
        for said in ("take quest:", "take quest:abc", "walk quest:7848", "7848"):
            (out,) = guildjobs.with_attunement(
                [raid_seat()], {"Brug": said}, LOTHOS_SPOT
            )
            self.assertIsNone(out.attune, said)
        (out,) = guildjobs.with_attunement(
            [raid_seat()], {"Brug": "turnin quest:7487"}, LOTHOS_SPOT
        )
        self.assertEqual(
            (out.attune.quest, out.attune.command), (7487, "turnin quest:7487")
        )


def crossing(minutes, refusal="", dest=0):
    return guildjobs.Recent(
        name="Brug",
        action=guildjobs.ATTUNE_CROSS_ACTION,
        age_minutes=minutes,
        status="failed" if refusal else "done",
        command="cross-to-map map:0",
        refusal=refusal,
        dest=dest,
    )


class ASeatOnKalimdorCrossesFirst(unittest.TestCase):
    """#4101: Lothos stands on the Eastern Kingdoms, and a seat at the level
    cap has no level step to carry it across, so a seat on Kalimdor is given
    its faction's crossing before the walk."""

    def plan(self, members, **kw):
        kw.setdefault("masters", {"Cave": "Grug"})
        return guildjobs.plan(members, **kw)

    def step(self, m, **kw):
        steps = [s for s in self.plan([m], **kw).steps if s.holder == m.name]
        return steps[0] if steps else None

    def on_kalimdor(self, **over):
        over.setdefault("map_id", 1)
        over.setdefault("x", 1600.0)
        over.setdefault("y", -4400.0)
        return guildjobs.with_attunement(
            [raid_seat(**over)], {"Brug": "take quest:7848"}, LOTHOS_SPOT
        )[0]

    def test_a_level_60_seat_on_kalimdor_is_given_the_crossing(self):
        step = self.step(self.on_kalimdor())
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)
        self.assertIsNone(step.walk)
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows],
            [("job", "cross-to-map map:0")],
        )
        self.assertEqual(
            step.rows[0].source,
            guildjobs.source_for(guildjobs.ATTUNE_CROSS_ACTION, "Brug"),
        )
        self.assertIn("Eastern Kingdoms", step.said)

    def test_the_crossing_shares_every_crossings_clock(self):
        self.assertIn(guildjobs.ATTUNE_CROSS_ACTION, guildjobs.CROSS_ACTIONS)
        step = self.step(self.on_kalimdor(), recent=(crossing(5),))
        self.assertIsNone(step)
        step = self.step(
            self.on_kalimdor(),
            recent=(crossing(guildjobs.classquest.CROSS_COOLDOWN_MINUTES + 1),),
        )
        self.assertEqual([r.command for r in step.rows], ["cross-to-map map:0"])

    def test_a_crossing_the_module_refused_for_good_is_not_asked(self):
        wall = sorted(guildjobs.classquest.CROSS_WALLS)[0]
        refused = crossing(guildjobs.classquest.CROSS_COOLDOWN_MINUTES + 1, wall)
        self.assertEqual(guildjobs.class_walls("Brug", (refused,)), {0: wall})
        self.assertIsNone(self.step(self.on_kalimdor(), recent=(refused,)))

    def test_not_offline_dead_or_following(self):
        for over in (
            {"online": False},
            {"follows": True},
            {"alive": False},
        ):
            step = self.step(self.on_kalimdor(**over))
            self.assertFalse(
                step is not None
                and any(r.command.startswith("cross-to-map") for r in step.rows),
                over,
            )

    def test_only_from_the_other_classic_continent(self):
        for map_id in (530, 36, None):
            (seat,) = guildjobs.with_attunement(
                [raid_seat(map_id=map_id)], {"Brug": "take quest:7848"}, LOTHOS_SPOT
            )
            self.assertIsNone(guildjobs.attune_cross_step(seat, ()), map_id)

    def test_a_seat_with_no_attunement_row_does_not_cross(self):
        (seat,) = guildjobs.with_attunement([raid_seat(map_id=1)], {}, LOTHOS_SPOT)
        self.assertIsNone(guildjobs.attune_cross_step(seat, ()))


class TheGuildJobPassCarriesItOut(unittest.TestCase):
    def test_the_guild_job_pass_reads_the_seats_before_the_plan(self):
        start = BRIDGE.index("    async def _start_guild_job_pass(")
        body = BRIDGE[start : BRIDGE.index("plan = await self._plan_guild_jobs", start)]
        self.assertIn("_seat_attunement", body)

    def test_the_seat_walk_names_the_spawn_guid(self):
        self.assertIn("SELECT guid, map, position_x", attunestep.SEAT_SPAWN_SQL)


if __name__ == "__main__":
    unittest.main()
