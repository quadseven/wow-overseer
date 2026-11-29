"""A random bot that stands still in the starting lands goes home by its own stone (#2614).

Read on the dev realm on 2026-11-15: 91 of the 207 bots on map 530 did not move
in 5 minutes, and 36 low-level blood elves stood at one spot in The North Sea
(zone 3455) for weeks. The realm limits playerbots' teleports to maps 0 and 1,
so a bot on map 530 has no teleport destination, and no overseer pass looked at
a bot outside the managed guilds. The guild jobs pass hearths a guild member
that has stood still (guildjobs.stood_still_step); this is the same answer for
everyone else on map 530, kept inside the classic rules: the stone is used only
when it lands in a starting land or on a classic continent, never in Outland.
"""

import pathlib
import unittest

import situation
import standstill as st

HERE = pathlib.Path(__file__).resolve().parent.parent

EVERSONG = 3430
NORTH_SEA = 3455
HELLFIRE = 3483
SUNSTRIDER_INN = situation.Point(530, 10353.0, -6371.0, 36.0)


def row(name="Elfa", **kw):
    base = dict(
        name=name,
        level=7,
        map_id=530,
        zone_id=NORTH_SEA,
        pos_x=9000.0,
        pos_y=-7000.0,
        health=100,
        in_combat=0,
        guild_name=None,
    )
    base.update(kw)
    return base


def bot(**kw):
    (b,) = st.start_land_bots([row(**kw)], ())
    return b


class WhoIsRead(unittest.TestCase):
    def test_a_bot_at_sea_or_in_a_starting_land_is_read(self):
        got = st.start_land_bots([row("Sea"), row("Wood", zone_id=EVERSONG)], ())
        self.assertEqual([b.name for b in got], ["Sea", "Wood"])

    def test_outland_proper_is_not_read(self):
        self.assertEqual(st.start_land_bots([row(zone_id=HELLFIRE)], ()), [])

    def test_another_map_is_not_read(self):
        self.assertEqual(st.start_land_bots([row(map_id=0, zone_id=EVERSONG)], ()), [])

    def test_a_managed_guild_member_is_left_to_the_guild_jobs_pass(self):
        rows = [row("Kin", guild_name="Cave"), row("Other", guild_name="Elsewhere")]
        got = st.start_land_bots(rows, {"Cave"})
        self.assertEqual([b.name for b in got], ["Other"])

    def test_a_dead_or_unplaced_row_reads_as_not_standing(self):
        self.assertFalse(bot(health=0).alive)
        self.assertEqual(st.start_land_bots([row(pos_x=None)], ()), [])


class WhoIsDue(unittest.TestCase):
    def stand(self, b, minutes):
        anchors = st.track({}, [b], 0.0)
        return st.start_land_due(anchors, [b], minutes * 60.0)

    def test_due_after_the_still_minutes(self):
        b = bot()
        self.assertEqual(self.stand(b, st.START_LAND_STILL_MINUTES), [b])
        self.assertEqual(self.stand(b, st.START_LAND_STILL_MINUTES - 1), [])

    def test_a_bot_in_a_fight_is_not_due(self):
        self.assertEqual(self.stand(bot(in_combat=1), 600), [])


class TheStoneMustStayClassic(unittest.TestCase):
    def why(self, b, bind, zone=EVERSONG, hearthed=(), held=()):
        return st.start_land_why_not(b, bind, zone, set(hearthed), set(held))

    def test_a_stone_bound_at_a_starting_inn_is_used(self):
        self.assertEqual(self.why(bot(), SUNSTRIDER_INN), "")

    def test_a_stone_bound_on_a_classic_continent_is_used(self):
        self.assertEqual(self.why(bot(), situation.Point(1, 1.0, 2.0, 3.0), 14), "")

    def test_a_stone_bound_in_outland_proper_is_never_used(self):
        far = situation.Point(530, -1800.0, 5400.0, -12.0)
        self.assertIn("outside the classic world", self.why(bot(), far, 3703))

    def test_an_unread_bind_is_not_used(self):
        self.assertIn("no hearthstone point", self.why(bot(), None))

    def test_a_stone_that_lands_where_it_stands_is_not_used(self):
        here = bot(zone_id=EVERSONG, pos_x=SUNSTRIDER_INN.x, pos_y=SUNSTRIDER_INN.y)
        self.assertIn("where it stands", self.why(here, SUNSTRIDER_INN))

    def test_the_hour_and_the_back_off_hold(self):
        self.assertIn("last hour", self.why(bot(), SUNSTRIDER_INN, hearthed={"Elfa"}))
        self.assertIn("backing off", self.why(bot(), SUNSTRIDER_INN, held={"Elfa"}))


class TheChoice(unittest.TestCase):
    def test_sends_at_most_the_cap_and_says_why_for_the_rest(self):
        due = [bot(name="B%03d" % i) for i in range(st.START_LAND_HEARTHS_PER_PASS + 3)]
        binds = {b.name: SUNSTRIDER_INN for b in due}
        zones = {b.name: EVERSONG for b in due}
        sent, skipped = st.start_land_choose(due, binds, zones, set(), set())
        self.assertEqual(len(sent), st.START_LAND_HEARTHS_PER_PASS)
        self.assertEqual(len(skipped), 3)
        self.assertIn("cap", skipped[0][1])

    def test_the_summary_is_one_line(self):
        line = st.start_land_summary(207, 40, ["A"], [("B", "why")])
        self.assertIn("read 207", line)
        self.assertIn("hearthed 1 (A)", line)
        self.assertIn("B (why)", line)
        self.assertNotIn("\n", line)


class Wiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = (HERE / "bridge.py").read_text(encoding="utf-8")

    def body(self, name):
        a = self.text.index("    async def %s(" % name)
        return self.text[a : self.text.index("    async def ", a + 10)]

    def test_it_is_a_declared_pass_with_its_own_guarded_loop(self):
        self.assertIn('_Pass("_start_land_hearth_loop")', self.text)
        body = self.body("_start_land_hearth_loop")
        self.assertIn("standstill.START_LAND_CYCLE_SECONDS", body)
        self.assertIn("_hearth_start_land_bots()", body)
        self.assertIn("log.exception(", body)

    def test_the_pass_reads_binds_and_writes_the_bots_own_hearth(self):
        body = self.body("_hearth_start_land_bots")
        self.assertIn("_movement_reads", body)
        self.assertIn("standstill.start_land_choose(", body)
        self.assertIn("_insert_hearth, name, standstill.START_LAND_SOURCE", body)
        self.assertIn("standstill.start_land_summary(", body)

    def test_the_read_is_map_530_bots_off_the_roster(self):
        sql = self.text.split("_START_LAND_BOTS_SQL = (", 1)[1][:700]
        self.assertIn("s.is_bot = 1", sql)
        self.assertIn("s.map_id = 530", sql)
        self.assertIn("overseer_roster", sql)


if __name__ == "__main__":
    unittest.main()
