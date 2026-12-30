"""A gathered family's mage opens the way to a capital's bank (bankportal.py)."""

import asyncio
import dataclasses
import types
import unittest
from unittest import mock

import bankportal as bp
import classreagents
import guildcorps as gc
import raidferry
import townerrand as te
from situation import HORDE_MASK
from test_guildsocial_bridge import bridge

HUB = {"map_id": 0, "x": 0.0, "y": 0.0, "z": 5.0, "bind": True, "place": "the camp"}
BANKER = {"map_id": 0, "x": 9100.0, "y": 0.0, "z": 5.0, "place": "the banker Mont"}
LANDING = {"map_id": 0, "x": 9000.0, "y": 0.0}
NAMES = ("Ash", "Elm", "Oak")


def at(x, map_id=0):
    return {"map_id": map_id, "pos_x": x, "pos_y": 0.0, "pos_z": 5.0}


def mage(name="Elm", runes=1, known=(11418,)):
    return classreagents.Buyer(
        name=name,
        race=8,
        money=10000,
        known=frozenset(known),
        carried={classreagents.RUNE_OF_PORTALS: runes} if runes else {},
    )


def facts(**over):
    base = dict(
        side=raidferry.HORDE,
        hub=HUB,
        names=NAMES,
        positions={n: at(3.0) for n in NAMES},
        mages=(mage(),),
        landings={3563: LANDING},
        bankers={11418: (BANKER,)},
        free_slots={"Ash": 1, "Elm": 2, "Oak": 9},
        deposits={"Ash": 8, "Oak": 5},
    )
    base.update(over)
    return bp.Facts(**base)


class TheDecision(unittest.TestCase):
    def refused(self, words, **over):
        answer = bp.decide(facts(**over))
        self.assertEqual({}, answer.spot)
        self.assertIn(words, answer.why)

    def test_a_mage_with_a_rune_takes_the_errand_to_the_banker(self):
        answer = bp.decide(facts())
        self.assertEqual(BANKER, answer.spot)
        self.assertEqual("Elm", answer.mage)

    def test_a_member_away_from_the_mailbox_keeps_the_errand_at_home(self):
        away = {"Ash": at(3.0), "Elm": at(3.0), "Oak": at(60.0)}
        self.refused("does not stand together", positions=away)
        self.refused("does not stand together", positions={"Ash": at(3.0)})

    def test_only_a_member_at_the_bag_floor_counts(self):
        self.refused("0 stack(s)", deposits={"Oak": 40})
        self.refused("2 stack(s)", deposits={"Ash": 2})
        self.assertTrue(bp.decide(facts(deposits={"Ash": bp.MIN_STACKS})).spot)

    def test_no_rune_is_said_with_the_mages_name(self):
        self.refused("Elm carries no Rune of Portals", mages=(mage(runes=0),))

    def test_an_unknown_portal_or_no_mage_is_no_way(self):
        self.refused("no mage", mages=(mage(known=(3563,)),))
        self.refused("no mage", mages=())

    def test_the_other_sides_portal_is_never_used(self):
        self.refused("no mage", side=raidferry.ALLIANCE)

    def test_a_landing_on_another_map_is_no_way(self):
        self.refused("no mage", landings={3563: dict(LANDING, map_id=1)})

    def test_a_banker_outside_the_modules_reach_of_the_landing_is_none(self):
        far = dict(BANKER, x=9000.0 + bp.LANDING_REACH_YARDS + 1)
        self.refused("no banker", bankers={11418: (far,)})

    def test_a_capital_within_a_walk_is_walked_to(self):
        # The module opens no portal for a walk this short.
        near = dict(LANDING, x=1000.0)
        spot = dict(BANKER, x=1010.0)
        self.refused("no banker", landings={3563: near}, bankers={11418: (spot,)})

    def test_a_home_with_a_banker_needs_no_portal(self):
        here = dict(BANKER, x=1200.0)
        self.refused("a banker stands within a walk", home_bankers=(here,))
        self.assertTrue(bp.decide(facts(home_bankers=(dict(here, x=8600.0),))).spot)

    def test_the_switch(self):
        self.assertTrue(bp.enabled({}))
        for off in ("0", "off", "False", " no "):
            self.assertFalse(bp.enabled({bp.ENV_SWITCH: off}))


class TheCrossing(unittest.TestCase):
    def setUp(self):
        self.gather = te.State(
            phase=te.GATHER,
            started=100.0,
            phase_since=500.0,
            hub=dict(HUB),
            why=te.BAG_PRESSURE_WHY,
            go_aimed=True,
            go_restarts=2,
        )
        self.state, self.line = te.cross(self.gather, 600.0, BANKER)

    def test_the_same_errand_sets_off_for_the_banker(self):
        self.assertEqual(te.GO, self.state.phase)
        self.assertEqual(BANKER, self.state.hub)
        self.assertEqual(HUB, self.state.home)
        self.assertEqual(100.0, self.state.started)
        self.assertEqual(0, self.state.go_restarts)
        self.assertFalse(self.state.go_aimed)
        self.assertIn("the banker Mont", self.line)
        self.assertEqual(te.BANK, self.state.steps[0])

    def test_nothing_changes_while_the_portal_is_waited_for(self):
        new, line = te.advance(self.state, 700.0, hub_yards=9100.0, home_yards=20.0)
        self.assertEqual((self.state, ""), (new, line))

    def test_a_landed_leader_walks_on_with_the_ordinary_bounds(self):
        new, line = te.advance(self.state, 700.0, hub_yards=100.0, home_yards=9000.0)
        self.assertFalse(new.crossing)
        self.assertEqual(te.GO, new.phase)
        self.assertEqual(700.0, new.phase_since)
        self.assertIn("through the portal", line)
        new, _line = te.advance(new, 730.0, leader_at_hub=True)
        self.assertEqual(te.GATHER, new.phase)

    def test_no_portal_in_time_goes_on_at_home(self):
        late = 600.0 + te.PORTAL_SECONDS
        new, line = te.advance(self.state, late, hub_yards=9100.0, home_yards=20.0)
        self.assertEqual((te.STEPS, 0, HUB, "", {}), self.at_home(new))
        self.assertFalse(new.crossing)
        self.assertEqual(te.VENDOR, new.steps[0])
        self.assertIn("not landed in 180s", line)

    def test_a_leader_that_walks_off_goes_on_at_home_at_once(self):
        new, line = te.advance(self.state, 640.0, hub_yards=8790.0, home_yards=310.0)
        self.assertEqual((te.STEPS, 0, HUB, "", {}), self.at_home(new))
        self.assertIn("on foot", line)

    def test_the_errands_own_ceiling_still_ends_it(self):
        new, _line = te.advance(self.state, 100.0 + te.TOTAL_SECONDS, hub_yards=9100.0)
        self.assertEqual(te.DONE, new.phase)

    def test_the_wait_is_over_when_all_are_there_or_time_is_up(self):
        self.assertFalse(te.gather_over(self.gather, 600.0, False))
        self.assertTrue(te.gather_over(self.gather, 600.0, True))
        self.assertTrue(te.gather_over(self.gather, 500.0 + te.GATHER_SECONDS, False))
        self.assertFalse(te.gather_over(self.state, 9000.0, True))

    @staticmethod
    def at_home(state):
        return state.phase, state.step, state.hub, state.route, state.home


class TheRead(unittest.TestCase):
    """bridge._bank_portal_answer and the errand's question, on stubbed reads."""

    def setUp(self):
        self.mages = [mage()]
        self.asked = []
        self.at_home = []
        self.fail = None

        def bankers(leader, standing):
            self.asked.append((leader, standing["pos_x"]))
            if standing["pos_x"] == HUB["x"]:
                return self.at_home
            return [
                dict(map_id=0, x=9050.0, y=0, z=5, name="Foe", enemy_group=HORDE_MASK),
                dict(map_id=0, x=9100.0, y=0, z=5, name="Mont", enemy_group=0),
            ]

        def buyers(names):
            if self.fail:
                raise self.fail
            return self.mages, {}

        stubs = mock.patch.multiple(
            bridge,
            _fetch_family_reagent_buyers=buyers,
            _fetch_teams=lambda names: {names[0]: raidferry.HORDE},
            _fetch_portal_landings=lambda spells: {3563: LANDING},
            _fetch_errand_banker_stops=bankers,
            _bank_first_reads=lambda names: ({}, 8, {"Ash": 1}, {"Ash": 8}),
        )
        stubs.start()
        self.addCleanup(stubs.stop)
        self.state = te.State(
            phase=te.GATHER, hub=dict(HUB), why=te.BAG_PRESSURE_WHY, started=1.0
        )

    def ask(self, **over):
        state = dataclasses.replace(self.state, **over)
        return asyncio.run(
            bridge.Bridge._town_errand_portal(
                types.SimpleNamespace(),
                state,
                list(NAMES),
                "Ash",
                {n: at(3.0) for n in NAMES},
                "",
            )
        )

    def test_the_banker_is_looked_for_at_the_landing(self):
        with self.assertLogs(bridge.log, "INFO") as said:
            spot = self.ask()
        self.assertEqual(9100.0, spot["x"])
        self.assertEqual([("Ash", 9000.0), ("Ash", 0.0)], self.asked)
        self.assertEqual(1, len(said.output))
        self.assertIn("Elm can open the way", said.output[0])

    def test_the_bankers_at_home_are_read_too(self):
        self.at_home = [dict(map_id=0, x=90, y=0, z=5, name="Lu", enemy_group=0)]
        with self.assertLogs(bridge.log, "INFO") as said:
            self.assertEqual({}, self.ask())
        self.assertIn("a banker stands within a walk", said.output[0])

    def test_a_missing_rune_is_one_line_and_no_portal(self):
        self.mages = [mage(runes=0)]
        with self.assertLogs(bridge.log, "INFO") as said:
            self.assertEqual({}, self.ask())
        self.assertEqual(1, len(said.output))
        self.assertIn("Elm carries no Rune of Portals", said.output[0])

    def test_other_errands_are_never_asked(self):
        with self.assertNoLogs(bridge.log, "INFO"):
            self.assertEqual({}, self.ask(why="gear in the post"))
            self.assertEqual({}, self.ask(route=te.ROUTE_BANKER))
            self.assertEqual({}, self.ask(home=dict(HUB)))
            with mock.patch.dict("os.environ", {bp.ENV_SWITCH: "0"}):
                self.assertEqual({}, self.ask())
        self.assertEqual([], self.asked)

    def test_a_failed_read_costs_only_the_portal(self):
        self.fail = RuntimeError("no answer")
        with self.assertLogs(bridge.log, "ERROR"):
            self.assertEqual({}, self.ask())


class TheRuneLetter(unittest.TestCase):
    RUNE = classreagents.RUNE_OF_PORTALS

    def member(self, name, runes=0, **over):
        held = (gc.Held(len(name) * 100 + runes, self.RUNE, runes),) if runes else ()
        base = dict(
            name=name,
            guild="Cave",
            class_id=8,
            level=60,
            online=True,
            map_id=1,
            maintenance=True,
            carried=held,
        )
        base.update(over)
        return gc.Member(**base)

    def setUp(self):
        self.elm = self.member("Elm", family=True, maintenance=False)
        self.givers = [self.member("Birch", 3), self.member("Rowan", 5)]

    def steps(self, *crew, recent=None, busy=(), near=None):
        return gc.rune_steps(list(crew), set(busy), recent or {}, near)

    def test_the_nearest_guild_mage_posts_its_stack(self):
        near = {"Birch": 400.0, "Rowan": 30.0}
        (step,) = self.steps(self.elm, *self.givers, near=near)
        self.assertEqual("Rowan", step.holder)
        (row,) = step.rows
        self.assertEqual(("mail", "Elm"), (row.kind, row.target_arg))
        self.assertEqual("send item:505 subject:Rune of Portals", row.command)
        self.assertIsNotNone(step.walk)

    def test_the_last_holder_keeps_its_runes(self):
        self.assertEqual([], self.steps(self.elm, self.givers[0]))

    def test_no_letter_to_a_mage_that_has_or_awaits_one(self):
        has = self.member("Elm", 1, family=True)
        self.assertEqual([], self.steps(has, *self.givers))
        waits = dataclasses.replace(self.elm, mail=(gc.Letter(1, 2, self.RUNE, 3),))
        self.assertEqual([], self.steps(waits, *self.givers))
        recent = {("to:Elm", "supply", self.RUNE): 10}
        self.assertEqual([], self.steps(self.elm, *self.givers, recent=recent))

    def test_only_a_family_mage_of_portal_level_is_sent_one(self):
        for over in ({"class_id": 1}, {"level": 39}, {"online": False}):
            with self.subTest(over):
                other = dataclasses.replace(self.elm, **over)
                self.assertEqual([], self.steps(other, *self.givers))

    def test_a_busy_or_absent_giver_is_passed_over(self):
        (step,) = self.steps(self.elm, *self.givers, busy=("Rowan",))
        self.assertEqual("Birch", step.holder)
        away = [dataclasses.replace(m, online=False) for m in self.givers]
        self.assertEqual([], self.steps(self.elm, *away))

    def test_the_corps_plan_carries_the_letter(self):
        plan = gc.plan([self.elm, *self.givers], {}, {}, {}, {}, set())
        self.assertEqual([self.RUNE], [s.key for s in plan.steps])


if __name__ == "__main__":
    unittest.main()
