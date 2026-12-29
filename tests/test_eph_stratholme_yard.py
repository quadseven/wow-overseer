"""The Stratholme exit yard decree judges the way out by the yard itself.

The module (mod-overseer InStratholmeExitYard) calls a member out as soon as it stands past
the yard's edge: the walk ends 20 yards behind the gate, and a hearth ends anywhere. The
decree's queries are run here on rows for each of those places.
"""

import pathlib
import sqlite3
import unittest

from ephemeral.miniyaml import loads

DECREES = pathlib.Path(__file__).resolve().parents[1] / "data" / "decrees"
RECOVERY = "stratholme-restart-yard-recovery"
CREDITED = "stratholme-exit-yard"
TICKET = ("quadseven/wow-overseer", 3750)
BUTTON = (45625, 3191.1, -4044.29)
LANDING = (0, 139, 3235.46, -4050.6)
AT_THE_BUTTON = (0, 139, 3191.1, -4044.29)
PAST_THE_GATE = (0, 139, 3165.5, -4044.3)
AT_AN_INN = (1, 17, -977.0, -3788.0)
INSIDE_STRATHOLME = (329, 2017, 3593.15, -3646.56)
# mod-overseer TownTripLimits.freeBagSlotsToGo: at or under it a family goes to town first.
BAG_FLOOR = 3


def decree(name):
    return loads((DECREES / f"{name}.yaml").read_text(encoding="utf-8"))


def count(sql, places, health=100):
    db = sqlite3.connect(":memory:")
    db.execute(
        "CREATE TABLE overseer_snapshot "
        "(guid, map_id, zone_id, pos_x REAL, pos_y REAL, health)"
    )
    db.execute("CREATE TABLE gameobject (guid, position_x REAL, position_y REAL)")
    db.execute("INSERT INTO gameobject VALUES (?, ?, ?)", BUTTON)
    for guid, place in enumerate(places, 1):
        db.execute(
            "INSERT INTO overseer_snapshot VALUES (?, ?, ?, ?, ?, ?)",
            (guid, *place, health),
        )
    cast = ", ".join(str(g) for g in range(1, len(places) + 1))
    query = sql.replace("@cast", cast).replace("acore_world.", "")
    return db.execute(query).fetchone()[0]


class YardDecree(unittest.TestCase):
    def setUp(self):
        self.decree = decree(RECOVERY)
        self.observe = {o["name"]: o for o in self.decree["observe"]}

    def test_a_party_past_the_gate_or_home_by_hearth_is_out(self):
        sql = self.observe["all-five-ended-outside-the-yard"]["sql"]
        self.assertEqual(count(sql, [PAST_THE_GATE] * 5), 5)
        self.assertEqual(count(sql, [PAST_THE_GATE] * 3 + [AT_AN_INN] * 2), 5)

    def test_a_member_left_in_the_yard_back_inside_or_dead_is_not_out(self):
        sql = self.observe["all-five-ended-outside-the-yard"]["sql"]
        for place in (LANDING, AT_THE_BUTTON, INSIDE_STRATHOLME):
            self.assertEqual(count(sql, [PAST_THE_GATE] * 4 + [place]), 4, place)
        self.assertEqual(count(sql, [PAST_THE_GATE] * 5, health=0), 0)

    def test_the_start_is_the_yard_and_not_only_its_zone(self):
        sql = self.observe["all-five-start-in-the-exit-yard"]["sql"]
        self.assertEqual(count(sql, [LANDING] * 5), 5)
        self.assertEqual(count(sql, [PAST_THE_GATE] * 5), 0)
        (cast,) = self.decree["cast"]
        self.assertEqual(
            cast["set"]["at"], {"captured": "stratholme-exit-yard-landing"}
        )
        self.assertGreater(cast["set"]["free_backpack_slots"], BAG_FLOOR)

    def test_the_way_out_is_read_from_the_log_that_every_way_writes(self):
        # Only the hearth way writes a timeline row; the walk and the button log alone.
        for o in self.decree["observe"]:
            self.assertNotIn("overseer_dungeon_run_event", o.get("sql", ""), o["name"])
        self.assertIn(
            "way out", self.observe["the-way-out-was-logged"]["log"]["pattern"]
        )

    def test_the_ticket_is_proved_by_the_decree_that_asks_for_no_boss(self):
        def proves(name):
            return [(p["repo"], p["issue"]) for p in decree(name)["proves"]]

        self.assertIn(TICKET, proves(RECOVERY))
        self.assertNotIn(TICKET, proves(CREDITED))
        self.assertNotIn(
            "instance", {k for step in self.decree["arrange"] for k in step}
        )


if __name__ == "__main__":
    unittest.main()
