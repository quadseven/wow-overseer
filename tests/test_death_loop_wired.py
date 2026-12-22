"""The merged pre-loop intervention runs, and its avoidance expires (#2591, #2663).

WHY THIS EXISTS. guildjobs.plan takes risks= and avoided=, and the bridge
passed neither, so the intervention at risk and the avoided zones had no
caller. The bridge now passes both from one judgement (deathloop.judge). The
avoidance is bounded: a level gain clears it, and so does a day without a
death in the zone, because a level-60 member never gains a level.
"""

import pathlib
import sys
import unittest

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    HERE = pathlib.Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(HERE))

    import deathloop
    from test_deathloop import death, deaths, member, plan, steps_of

BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")
HOUR = 60


class TheBridgePassesWhatTheModuleJudges(unittest.TestCase):
    def test_the_plan_call_takes_risks_and_avoided(self):
        call = BRIDGE[BRIDGE.index("plan = guildjobs.plan(") :]
        call = call[: call.index("plan_started") if "plan_started" in call else 4000]
        call = call[: call.index("log.info(")]
        for word in (
            'risks=facts.get("death_risks")',
            'avoided=facts.get("death_avoided")',
        ):
            self.assertIn(word, call)

    def test_the_facts_come_from_the_one_judgement(self):
        self.assertIn("deathloop.judge(death_rows, levels)", BRIDGE)


class TheJudgement(unittest.TestCase):
    def test_it_returns_loops_risks_and_avoided_together(self):
        rows = deaths(2, level=17) + deaths(6, start=150, level=21, zone=11)
        loops, risks, avoided = deathloop.judge(rows, {"Clunk": 17})
        self.assertIn("Clunk", risks)
        self.assertEqual({}, loops)
        self.assertEqual({}, avoided)  # the level 21 deaths are not at level 17

    def test_a_risk_is_judged_from_the_newest_hour_only(self):
        old = [death(200, killer="Boar"), death(205, killer="Boar")]
        self.assertEqual({}, deathloop.judge(old, {"Clunk": 21})[1])
        new = [death(20, killer="Boar"), death(25, killer="Boar")]
        self.assertIn("Clunk", deathloop.judge(new, {"Clunk": 21})[1])

    def test_a_rover_is_judged_avoided_without_a_loop(self):
        # Twelve same-level deaths across three zones inside a day: the memo
        # must carry every zone while the stuck listing names no loop (#4341).
        rows = [
            death(2 + i * 100, zone=(44, 11, 12)[i % 3], level=21) for i in range(12)
        ]
        loops, _risks, avoided = deathloop.judge(rows, {"Clunk": 21})
        self.assertEqual({}, loops)
        self.assertEqual({"Clunk": {44, 11, 12}}, avoided)

    def test_the_planner_runs_the_intervention_on_the_judged_risk(self):
        _loops, risks, avoided = deathloop.judge(deaths(2, level=17), {"Clunk": 17})
        result = plan([member()], risks=risks, avoided=avoided)
        self.assertEqual("hearth", steps_of(result)[0].action)


class CrossZoneLoopAndRisk(unittest.TestCase):
    """A member with a death loop in one zone and a risk in another, standing
    in the risk zone: the prevention intervention issues for the risk zone
    even though a loop exists elsewhere (#3662)."""

    FELWOOD, FERALAS = 361, 357

    def feralas_loop_rows(self):
        """5 Feralas deaths within an hour at level 49: a death loop."""
        return deaths(5, every=8, start=2, zone=self.FERALAS, level=49)

    def felwood_risk_rows(self):
        """4 Felwood deaths within an hour at level 49: a pre-loop risk."""
        return deaths(4, every=10, start=2, zone=self.FELWOOD, level=49)

    def test_risk_intervention_issues_when_member_in_risk_zone_with_loop_elsewhere(
        self,
    ):
        """Risk escape fires when a loop exists in another zone."""
        rows = self.felwood_risk_rows() + self.feralas_loop_rows()
        loops, risks, avoided = deathloop.judge(rows, {"Clunk": 49})
        self.assertIn("Clunk", loops)
        self.assertIn("Clunk", risks)
        # The loop zone (Feralas) is avoided so the member never selects it again.
        self.assertEqual({"Clunk": {self.FERALAS}}, avoided)
        # Member stands in the Felwood risk zone, not the Feralas loop zone.
        here = member(level=49, zone_id=self.FELWOOD)
        result = plan([here], loops=loops, risks=risks, avoided=avoided)
        steps = steps_of(result)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].action, "hearth")
        self.assertIn("prevention", result.lines["Clunk"])

    def test_member_leaves_loop_zone_when_loop_qualifies(self):
        """Member in the loop zone leaves it when the loop qualifies (#3662)."""
        rows = self.felwood_risk_rows() + self.feralas_loop_rows()
        loops, risks, avoided = deathloop.judge(rows, {"Clunk": 49})
        self.assertIn("Clunk", loops)
        # Member stands in the Feralas loop zone (the repeated-death zone).
        here = member(level=49, zone_id=self.FERALAS)
        result = plan([here], loops=loops, risks=risks, avoided=avoided)
        steps = steps_of(result)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].action, "hearth")
        self.assertIn("Feralas", result.lines["Clunk"])


class TheAvoidanceExpires(unittest.TestCase):
    def test_it_holds_inside_the_bound(self):
        rows = deaths(6, start=150, level=21)
        self.assertEqual({"Clunk": {44}}, deathloop.judge(rows, {"Clunk": 21})[2])

    def test_it_ends_a_day_after_the_newest_death_in_the_zone(self):
        day = deathloop.AVOID_SECONDS // 60
        edge = deaths(6, start=day, level=21)
        self.assertEqual({"Clunk": {44}}, deathloop.avoided_zones(edge, {"Clunk": 21}))
        gone = deaths(6, start=day + 1, level=21)
        self.assertEqual({}, deathloop.avoided_zones(gone, {"Clunk": 21}))

    def test_a_level_gain_still_clears_it(self):
        rows = deaths(6, start=150, level=21)
        self.assertEqual({}, deathloop.avoided_zones(rows, {"Clunk": 22}))

    def test_the_read_covers_the_bound(self):
        self.assertLessEqual(deathloop.AVOID_SECONDS, deathloop.SLOW_READ_SECONDS)


if __name__ == "__main__":
    unittest.main()
