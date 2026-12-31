"""A seat the raid ferry cannot fetch leaves the ground it dies on (#3844).

WHY THIS EXISTS. The worldserver holds a member still for minutes after a spirit
healer, and refuses every walk meanwhile. A seat on ground that kills it died
again before the ferry's next walk could start, all day long: the ferry held it,
so no other rule might touch it. A hearthstone is a cast, not a walk, and works
inside that hold.
"""

import json
import unittest
from unittest import mock

import guildroute
import raidferry
from test_guildsocial_bridge import bridge

WINTERSPRING, TANARIS = 618, 440
HELD = guildroute.HELD_WORDS
GADGETZAN = {"home_map": 1, "home_x": -7159.0, "home_y": -3842.0, "home_z": 9.0}


class TheRule(unittest.TestCase):
    def dies(self, zone=WINTERSPRING, home=TANARIS, deaths=None, hearths=()):
        deaths = {WINTERSPRING: 2} if deaths is None else deaths
        return raidferry.dies_waiting(zone, home, deaths, hearths)

    def test_the_second_death_within_the_hour_is_enough(self):
        self.assertTrue(self.dies())
        self.assertFalse(self.dies(deaths={WINTERSPRING: 1}))

    def test_deaths_elsewhere_do_not_count(self):
        self.assertFalse(self.dies(deaths={TANARIS: 5}))

    def test_a_stone_bound_in_that_zone_or_unread_is_no_way_off(self):
        self.assertFalse(self.dies(home=WINTERSPRING))
        self.assertFalse(self.dies(home=None))

    def test_a_spent_stone_waits_and_a_refused_one_ten_minutes(self):
        self.assertFalse(self.dies(hearths=((40, "applied"),)))
        self.assertFalse(self.dies(hearths=((9, "error"),)))
        self.assertFalse(self.dies(hearths=((12, "verifying"),)))
        self.assertTrue(self.dies(hearths=((10, "error"),)))

    def test_only_a_member_that_stands_alive_is_asked(self):
        full = guildroute.classquest.REALM_FULL_REASON
        for words in (HELD, full):
            self.assertTrue(raidferry.waits_alive(words))
        for words in ("character is dead", "character is in combat", "", None):
            self.assertFalse(raidferry.waits_alive(words))


class TheBridge(unittest.TestCase):
    def stone(self, reason=HELD, deaths=2, home=GADGETZAN):
        cur = mock.MagicMock()
        cur.fetchone.side_effect = [
            home,
            {"zone_id": WINTERSPRING, "home_zone": 976},
        ]
        cur.fetchall.side_effect = [[{"zone": WINTERSPRING, "n": deaths}], []]
        conn = mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.cursor.return_value.__enter__.return_value = cur
        answer = {"result": json.dumps({"outcome": "refused", "reason": reason})}
        with (
            mock.patch.object(bridge, "_connect", return_value=conn),
            mock.patch.object(bridge, "_command_answer", return_value=answer),
            mock.patch.object(bridge, "_insert_hearth", return_value=7) as sent,
        ):
            bridge._raid_ferry_stone("Pebble", 1)
        return sent.call_args_list

    def test_a_seat_that_keeps_dying_uses_its_stone(self):
        self.assertEqual([mock.call("Pebble", raidferry.SOURCE)], self.stone())

    def test_one_death_or_a_dead_seat_is_left_to_the_ferry(self):
        self.assertEqual([], self.stone(deaths=1))
        self.assertEqual([], self.stone(reason="character is dead"))

    def test_a_home_off_the_two_continents_is_no_help(self):
        self.assertEqual([], self.stone(home={**GADGETZAN, "home_map": 571}))


if __name__ == "__main__":
    unittest.main()
