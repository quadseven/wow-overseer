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
        self.assertEqual((("Idle", {"zones": [51]}, 2800),), out.writes)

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
        self.assertIn('deathavoid.plan(facts.get("death_avoided")', bridge)
        self.assertIn(
            "_memo_upsert(deathavoid.KIND, name, value, now, expires)", bridge
        )
        self.assertIn("_memo_delete(deathavoid.KIND, name)", bridge)
        self.assertIn("asyncio.to_thread(_write_death_avoids, members, facts)", bridge)


if __name__ == "__main__":
    unittest.main()
