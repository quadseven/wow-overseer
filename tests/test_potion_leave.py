"""A raid seat hearths to its honor vendor's continent for its potions (#2425).

The potions bind, so every seat buys its own, and one faction's vendor stands on
the other continent from the raid. The members here are invented.
"""

import unittest
from types import SimpleNamespace
from unittest import mock

import classquest
import guildjobs
import raidrun
import raidsupply
from test_classquest import book
from test_classquest_stranded_busy import BRIDGE
from test_crossing_slots import boats, plan, row
from test_guildjobs import stack
from test_guildsocial_bridge import bridge
from test_raid_seat_musters import UNDEAD, ashore, seat, step_of
from test_seat_attunement import FakeConn

READY = dict(attune="", honor=100, money=50000, free_slots=12)
LEAVE = "guildjobs:potion-leave:%s"
OWES = dict(
    race=UNDEAD,
    quests_done=frozenset({1505, 1818}),
    quest_log={1498: classquest.STATUS_COMPLETE},
)


def bound(name="Brug", **over):
    """A seat on its raid's continent, bound on its vendor's, ready to buy."""
    return ashore(name, **{**READY, **over})


def there(name="Brug", **over):
    """The same seat, landed on its vendor's continent."""
    return seat(name, **{**READY, **over})


def potions(count):
    return (stack(1, raidsupply.COMBAT_HEALING, count, 1, 0),)


def going(members, leaves=None, recent=(), **kw):
    left = guildjobs.with_potion_leave(
        members, kw.pop("classes", book()), recent, 20000.0, 0.0, leaves or {}, **kw
    )
    return [m.name for m in left if m.potion_leave]


class WhoGoes(unittest.TestCase):
    def test_a_seat_bound_over_there_uses_its_hearthstone(self):
        step = step_of(plan([bound()], 1, potion_leaves={}))
        self.assertEqual(
            [("hearth", "use", LEAVE % "Brug")],
            [(r.kind, r.command, r.source) for r in step.rows],
        )

    def test_never_by_boat(self):
        self.assertEqual([], going([bound(home_map=0)]))
        self.assertEqual([], going([bound(home_map=None)]))

    def test_only_one_that_would_buy_there(self):
        self.assertEqual(["Brug"], going([bound(free_slots=3)]))
        self.assertEqual([], going([bound(free_slots=2)]))
        self.assertEqual([], going([bound(honor=9)]))
        self.assertEqual([], going([bound(money=9999)]))
        self.assertEqual([], going([bound(carried=potions(6))]))

    def test_what_comes_first(self):
        self.assertEqual([], going([bound(attune="take quest:7848")]))
        self.assertEqual([], going([bound(**OWES)]))
        self.assertEqual([], going([bound()], classes=None))
        self.assertEqual([], going([bound(grouped=True)]))
        self.assertEqual([], going([bound(in_combat=True)]))
        self.assertEqual([], going([bound()], busy={"Brug"}))
        young = guildjobs.Recent("Brug", "hearth", 30, "applied")
        self.assertEqual([], going([bound()], recent=(young,)))

    def test_a_raid_order_stops_every_seat_or_the_ones_it_names(self):
        crew = [bound("Brug"), bound("Ugg")]
        self.assertEqual([], going(crew, stops=(True, ())))
        self.assertEqual(["Ugg"], going(crew, stops=(False, {"Brug"})))
        result = plan([bound()], 1, potion_leaves={}, leave_stops=(True, ()))
        self.assertNotIn("hearth", [s.action for s in result.steps])

    def test_none_when_the_leaves_are_unread(self):
        self.assertEqual("hearth", step_of(plan([bound()], 1, potion_leaves={})).action)
        for step in plan([bound()], 1, potion_leaves=None).steps:
            self.assertNotEqual("hearth", step.action)

    def test_three_of_a_guild_at_once(self):
        crew = [bound("S%d" % i) for i in range(5)]
        self.assertEqual(["S0", "S1", "S2"], going(crew))
        away = there("S0")
        self.assertEqual(["S1", "S2"], going([away, *crew[1:]], {"S0": 60}))

    def test_a_leave_counts_before_its_hearth_shows(self):
        crew = [bound("S%d" % i) for i in range(5)]
        for age, goes in ((4, []), (5, ["S3", "S4"])):
            asked = {"S0": age, "S1": age, "S2": age}
            self.assertEqual(goes, going(crew, asked), age)

    def test_one_tank_or_healer_at_once(self):
        tank = dict(class_id=1, tree="Protection")
        crew = [bound("Tarn", **tank), bound("Tusk", **tank), bound("Ugg")]
        self.assertEqual(["Tarn", "Ugg"], going(crew))
        away = there("Tarn", **tank)
        self.assertEqual(["Ugg"], going([away, *crew[1:]], {"Tarn": 60}))

    def test_a_seat_has_one_leave(self):
        self.assertEqual([], going([bound()], {"Brug": 5000}))


class OverThere(unittest.TestCase):
    def test_it_walks_to_the_vendor_and_takes_no_boat_back_yet(self):
        result = plan([there()], 1, potion_leaves={"Brug": 20})
        self.assertEqual([], boats(result))
        self.assertEqual(guildjobs.HONOR_POTION_ACTION, step_of(result).action)

    def test_with_its_potions_it_takes_the_boat(self):
        m = there(carried=potions(10))
        self.assertEqual(["Brug"], boats(plan([m], 1, potion_leaves={"Brug": 40})))

    def test_after_three_hours_it_takes_the_boat_bought_or_not(self):
        failed = row(
            "Brug", 20, "stopped getting nearer", guildjobs.HONOR_POTION_ACTION,
            walk=True,
        )  # fmt: skip
        for age, sails in ((179, []), (180, ["Brug"])):
            result = plan([there()], 1, (failed,), potion_leaves={"Brug": age})
            self.assertEqual(sails, boats(result), age)

    def test_a_seat_there_without_a_leave_buys_before_the_boat(self):
        result = plan([there()], 1, potion_leaves={})
        self.assertEqual(guildjobs.HONOR_POTION_ACTION, step_of(result).action)
        self.assertEqual([], boats(result))


class TheRows(unittest.TestCase):
    def test_the_leave_s_hearth_is_on_every_hearth_s_clock(self):
        source = LEAVE % "Brug"
        rows = [dict(target_name="Brug", source=source, command="use", age=5)]
        (found,) = guildjobs.recent_from_rows(rows)
        self.assertEqual("hearth", found.action)
        self.assertEqual(
            guildjobs.PASSING_HEARTH_REASONS, guildjobs.retry_passing(source)
        )

    def test_the_bridge_reads_every_leave_that_did_not_fail(self):
        cur = mock.Mock()
        cur.fetchall.return_value = [{"target_name": "Brug", "age": 12}]
        self.assertEqual({"Brug": 12}, bridge._potion_leaves(cur))
        sql, params = cur.execute.call_args.args
        self.assertEqual((LEAVE % "%",), params)
        self.assertIn("NOT IN ('error', 'unchanged')", sql)

    def test_an_unread_table_is_none(self):
        cur = mock.Mock()
        cur.execute.side_effect = bridge.pymysql.err.MySQLError(1146, "no table")
        with mock.patch.object(bridge, "log"):
            self.assertIsNone(bridge._potion_leaves(cur))

    def test_the_ferry_leaves_a_seat_on_leave_alone(self):
        with (
            mock.patch.object(
                bridge, "_potion_leaves", return_value={"Brug": 179, "Tarn": 180}
            ),
            mock.patch.object(bridge, "_raid_ferry_class_crossings", return_value=()),
        ):
            away = bridge._raid_ferry_class_away(SimpleNamespace(), mock.Mock(), [])
        self.assertEqual({"Brug"}, away)


class TheRaidOrders(unittest.TestCase):
    RUN = ("active", "stratholme")

    def stops(self, *rows, muster=None, picked=None, held=None):
        queue = [
            dict(family="Red", id=i, position=i, status=status, keyword=keyword)
            for i, (status, keyword) in enumerate(rows)
        ]
        cohort = SimpleNamespace(leader="Ogg", key="Red")
        self.asked = []
        ten = {"overseer_raid_seat": [{"name": "Brug"}]}
        with (
            mock.patch.object(bridge, "_fetch_queue_rows", return_value=queue),
            mock.patch.object(bridge, "_connect", lambda: FakeConn(self.asked, ten)),
            mock.patch.dict(bridge._RAID_MUSTER_HELD, muster or {}, clear=True),
            mock.patch.object(bridge, "_raid_picked", return_value=picked or {}),
            mock.patch.dict(bridge._RAID_STONE_HELD, held or {}, clear=True),
        ):
            return bridge._potion_leave_stops(cohort)

    def test_molten_core_running_next_or_mustering_stops_everybody(self):
        core = raidrun.MOLTEN_CORE
        for orders in ([("active", core)], [self.RUN, ("queued", core)]):
            self.assertEqual((True, frozenset()), self.stops(*orders))
        self.assertEqual((True, frozenset()), self.stops(muster={"Red": {"Ogg"}}))
        self.assertEqual((False, frozenset()), self.stops(muster={"Blue": {"Ogg"}}))

    def test_the_upper_spire_running_or_next_stops_its_ten(self):
        spire = raidrun.UPPER_SPIRE
        for orders in ([("active", spire)], [self.RUN, ("queued", spire)]):
            self.assertEqual((False, frozenset({"Brug"})), self.stops(*orders))

    def test_a_waiting_upper_spire_stops_the_ten_it_picked_too(self):
        spire = raidrun.UPPER_SPIRE
        waits = [("queued", spire)]
        for picked, held, more in (
            ({"Red": (spire, frozenset({"Tarn"}))}, None, {"Tarn"}),
            (None, {"Red": {"Vex"}}, {"Vex"}),
            ({"Red": (raidrun.MOLTEN_CORE, frozenset({"Tarn"}))}, None, set()),
            ({"Blue": (spire, frozenset({"Tarn"}))}, {"Blue": {"Vex"}}, set()),
        ):
            with self.subTest(picked=picked, held=held):
                self.assertEqual(
                    (False, frozenset({"Brug"} | more)),
                    self.stops(*waits, picked=picked, held=held),
                )

    def test_no_raid_or_one_further_back_stops_nobody(self):
        later = (
            self.RUN,
            ("queued", "scholomance"),
            ("queued", raidrun.MOLTEN_CORE),
            ("queued", raidrun.UPPER_SPIRE),
        )
        for orders in ((), (self.RUN,), later):
            self.assertEqual((False, frozenset()), self.stops(*orders))
            self.assertEqual([], self.asked)

    def test_the_pass_starts_none_before_the_orders_are_read(self):
        body = BRIDGE.split("async def _plan_guild_jobs", 1)[1]
        start = body.index("leave_stops = (True, frozenset())")
        self.assertLess(start, body.index("_potion_leave_stops, cohort"))


if __name__ == "__main__":
    unittest.main()
