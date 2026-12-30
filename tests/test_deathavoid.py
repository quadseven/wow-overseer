"""Native idle movement receives every zone held by the death judgement."""

import pathlib
import sys
import unittest

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    ROOT = pathlib.Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(ROOT))
    import deathavoid
    import deathloop


class AvoidedZonePlan(unittest.TestCase):
    def test_slow_loop_writes_zone_for_idle_and_leader(self):
        rows = [
            {
                "name": "Idle",
                "zone": 51,
                "map": 0,
                "level": 47,
                "killer": "Golem",
                "age": 60 + 2 * 3600 * i,
            }
            for i in range(12)
        ]
        zones = deathloop.avoided_zones(rows, {"Idle": 47})
        self.assertEqual({"Idle": {51}}, zones)
        out = deathavoid.plan(zones, ["Idle", "Leader"], {}, 1000)
        self.assertEqual(
            (("Idle", {"zones": [51]}, 1000 + deathavoid.KEEP_SECONDS),), out.writes
        )

    def test_a_rover_across_zones_writes_the_whole_set(self):
        """#4341: the memo carries every zone a day of same-level deaths took,
        and a level gained drops it."""
        rows = [
            {
                "name": "Rover",
                "zone": (51, 28, 25)[i % 3],
                "map": 0,
                "level": 53,
                "killer": "Grind",
                "age": 60 + i * 6000,
            }
            for i in range(12)
        ]
        zones = deathloop.avoided_zones(rows, {"Rover": 53})
        self.assertEqual({"Rover": {25, 28, 51}}, zones)
        out = deathavoid.plan(zones, ["Rover"], {}, 1000)
        self.assertEqual(
            (("Rover", {"zones": [25, 28, 51]}, 1000 + deathavoid.KEEP_SECONDS),),
            out.writes,
        )
        held = {"Rover": out.writes[0][1:]}
        cleared = deathloop.avoided_zones(rows, {"Rover": 54})
        after = deathavoid.plan(cleared, ["Rover"], held, 1001)
        self.assertEqual((), after.writes)
        self.assertEqual(("Rover",), after.drops)

    def test_a_contract_stands_through_a_restart_and_a_late_family_pass(self):
        """#3664: the memo written before a restart must still cover the gap.

        On 2026-12-09 the bridge restarted at 03:10 and Krog's family pass did
        not run until 03:37, 43 minutes after the previous memo batch expired.
        A memo written now must still be unexpired at a pass 45 minutes later.
        """
        out = deathavoid.plan({"Idle": {51}}, ["Idle"], {}, 1000)
        self.assertEqual(1, len(out.writes))
        _name, _value, expires = out.writes[0]
        self.assertGreater(expires, 1000 + 45 * 60)
        # And the read at that late pass still sees it, so no lapse and no
        # drop: the module keeps the same avoided zone across the gap.
        late = {name: (value, expires) for name, value, expires in out.writes}
        self.assertEqual(
            deathavoid.Plan(),
            deathavoid.plan({"Idle": {51}}, ["Idle"], late, 1000 + 45 * 60),
        )

    def test_zone_clears_with_level_gain(self):
        old = {"Idle": ({"zones": [51]}, 1400)}
        self.assertEqual(("Idle",), deathavoid.plan({}, ["Idle"], old, 1000).drops)

    def test_other_cohorts_are_left_alone(self):
        old = {"Other": ({"zones": [51]}, 1400)}
        self.assertEqual(deathavoid.Plan(), deathavoid.plan({}, ["Idle"], old, 1000))

    def test_unchanged_row_is_not_rewritten_until_renewal(self):
        old = {"Idle": ({"zones": [51]}, 1800)}
        self.assertEqual(
            deathavoid.Plan(), deathavoid.plan({"Idle": {51}}, ["Idle"], old, 1000)
        )
        self.assertEqual(
            1, len(deathavoid.plan({"Idle": {51}}, ["Idle"], old, 1300).writes)
        )

    def test_bridge_writes_the_same_avoidance_for_leaders_and_idle_members(self):
        bridge = (ROOT / "bridge.py").read_text()
        self.assertIn("deathavoid.plan(_merged_death_avoided(facts)", bridge)
        self.assertIn('facts.get("death_avoided")', bridge)
        self.assertIn('facts.get("death_idle_shut")', bridge)
        self.assertIn(
            "_memo_upsert(deathavoid.KIND, name, value, now, expires)", bridge
        )
        self.assertIn("_memo_delete(deathavoid.KIND, name)", bridge)
        self.assertIn("asyncio.to_thread(_write_death_avoids, members, facts)", bridge)

    def test_the_contract_is_published_before_the_slow_plan(self):
        """#3664: a slow or failed plan must not starve the module's contract."""
        bridge = (ROOT / "bridge.py").read_text()
        start = bridge.index("async def _start_guild_job_pass")
        published = bridge.index(
            "asyncio.to_thread(_write_death_avoids, members, facts)", start
        )
        planned = bridge.index("plan = await self._plan_guild_jobs(", start)
        self.assertLess(published, planned)


if __name__ == "__main__":
    unittest.main()
