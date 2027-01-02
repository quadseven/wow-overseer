"""The bridge side of a raid's gathering by the meeting stone (#3734): the order
waits for two at the stone, the summons follow each other, the pair goes free.
Names here are invented.
"""

import asyncio
import dataclasses
import time
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import guildjobs
    import raidrun
    import spirerun
    import stonegather

    from test_guildsocial_bridge import bridge

STONE = guildjobs.Spot("gameobject", 700, 0, 100.0, 200.0, "Meeting Stone")
FAMILY = ["Zed", "Yan"]
MC = raidrun.MOLTEN_CORE


def _row(name, east=0.0, **facts):
    row = dict(
        name=name,
        map_id=0,
        x=100.0 + east,
        y=200.0,
        health=90,
        in_combat=0,
        group_leader="",
    )
    return {**row, **facts}


class _Cursor:
    """Answers the snapshot read and the walk read of one pass."""

    def __init__(self, snapshot, walks=()):
        self.answers = {"overseer_snapshot": snapshot, "overseer_command": walks}
        self.asked = []

    def execute(self, sql, args=()):
        self.asked.append((sql, args))
        self.found = next(v for k, v in self.answers.items() if k in sql)

    def fetchall(self):
        return list(self.found)


class _World(unittest.TestCase):
    # The phase the run's own timeline names for the raid's leader.
    phase = "ASSEMBLE"

    def setUp(self):
        self.rows = []

        def insert(holder, row):
            self.rows.append((holder, row.kind, row.command, row.target_arg))
            return len(self.rows)

        for patch in (
            mock.patch.object(bridge, "_insert_corps_row", insert),
            mock.patch.object(bridge, "_raid_stone", lambda cur, keyword: STONE),
            mock.patch.object(bridge, "_errand_names", return_value=set()),
            mock.patch.object(bridge, "_raid_ferry_busy", return_value={"Ana", "Di"}),
            mock.patch.object(bridge, "_raid_stone_active_walks", return_value={}),
            mock.patch.object(
                bridge, "_raid_stone_hearthing", return_value=frozenset(), create=True
            ),
            mock.patch.object(
                bridge, "_active_raid_phase", side_effect=lambda head: self.phase
            ),
            mock.patch.object(
                bridge, "_fetch_module_stone_stander", return_value=False
            ),
            mock.patch.dict(bridge._RAID_STONE_BUSY, clear=True),
            mock.patch.dict(bridge._RAID_STONE_WAIT, clear=True),
            mock.patch.dict(bridge._RAID_STONE_HELD, clear=True),
            mock.patch.dict(getattr(bridge, "_RAID_STONE_CALLED", {}), clear=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)


class TheOrderWaits(_World):
    SEATS = [("Zed", MC, n, 0, "dps") for n in ("Zed", "Yan", "Ana", "Bo", "Cy")]

    def wait(self, cur, keyword=MC):
        return bridge._raid_stone_wait(cur, keyword, "Zed", FAMILY, self.SEATS)

    def test_it_sends_the_two_nearest_and_says_so(self):
        cur = _Cursor(
            [_row("Ana", 900), _row("Bo", 800), _row("Cy", 5000), _row("Yan", 700)]
        )
        why = self.wait(cur)
        self.assertIn("Bo, Ana", why)
        walk = "walk-to-spawn gameobject:700 max:20000 stay:2400"
        self.assertEqual(self.rows, [("Bo", "job", walk, ""), ("Ana", "job", walk, "")])
        self.assertEqual(bridge._RAID_STONE_HELD["Zed"], {"Ana", "Bo"})

    def test_a_walk_under_way_and_a_fresh_arrival_are_not_asked_again(self):
        walks = [
            dict(target_name="Bo", status="claimed", age=300, since=300),
            dict(target_name="Ana", status="applied", age=900, since=20),
        ]
        self.assertTrue(
            self.wait(
                _Cursor([_row("Ana", 900), _row("Bo", 800), _row("Cy", 850)], walks)
            )
        )
        self.assertEqual(self.rows, [])

    def test_it_starts_when_two_stand_there(self):
        cur = _Cursor([_row("Ana", 9), _row("Bo", 8), _row("Cy", 5000)])
        self.assertEqual(self.wait(cur), "")
        self.assertEqual(self.rows, [])
        self.assertEqual(bridge._RAID_STONE_HELD["Zed"], {"Ana", "Bo"})
        self.assertNotIn("Zed", bridge._RAID_STONE_WAIT)

    def test_who_is_on_another_errand_is_not_sent(self):
        bridge._RAID_STONE_BUSY["names"] = frozenset({"Bo"})
        self.wait(_Cursor([_row("Ana", 900), _row("Bo", 800), _row("Cy", 5000)]))
        self.assertEqual([row[0] for row in self.rows], ["Ana", "Cy"])

    def test_a_seat_with_full_bags_may_click(self):
        # The raid order walks only the family to a vendor, so nobody's bags are read.
        for keyword in (MC, raidrun.UPPER_SPIRE):
            with (
                self.subTest(keyword),
                mock.patch.object(bridge, "_fetch_free_slots") as bags,
            ):
                cur = _Cursor([_row("Ana", 9), _row("Bo", 8), _row("Cy", 5000)])
                self.assertEqual(self.wait(cur, keyword), "")
                self.assertEqual(self.rows, [])
                bags.assert_not_called()

    def test_it_does_not_wait_for_ever(self):
        now = time.monotonic()
        bridge._RAID_STONE_WAIT["Zed"] = (now - stonegather.PAIR_WAIT_SECONDS, now)
        self.assertEqual(self.wait(_Cursor([_row("Cy", 5000)])), "")

    def test_an_old_wait_of_a_gone_order_does_not_count(self):
        now = time.monotonic()
        bridge._RAID_STONE_WAIT["Zed"] = (now - 9000, now - 8000)
        self.assertTrue(self.wait(_Cursor([_row("Cy", 5000)])))

    def test_an_upper_spire_order_waits_for_its_pair_and_not_as_long(self):
        cur = _Cursor([_row("Ana", 900), _row("Bo", 800), _row("Zed", 3), _row("Yan")])
        self.assertIn("Bo, Ana", self.wait(cur, raidrun.UPPER_SPIRE))
        self.assertEqual([row[0] for row in self.rows], ["Bo", "Ana"])
        short = stonegather.pair_wait(raidrun.UPPER_SPIRE)
        self.assertLess(short, stonegather.pair_wait(MC))
        now = time.monotonic()
        bridge._RAID_STONE_WAIT["Zed"] = (now - short, now)
        self.assertEqual(self.wait(_Cursor([]), raidrun.UPPER_SPIRE), "")

    def test_a_dungeon_or_the_switch_never_waits(self):
        self.assertEqual(self.wait(None, "stratholme"), "")
        with mock.patch.dict("os.environ", {"RAID_STONE_GATHER": "0"}):
            self.assertEqual(self.wait(None), "")

    def test_a_failed_read_holds_no_raid_back(self):
        with self.assertLogs(bridge.log, "ERROR"):
            self.assertEqual(self.wait(None), "")


class TheGuildIsPickedByWhoCanCome(_World):
    """An Upper Spire order reads where its guild stands before it picks (#2571)."""

    GUILD = ({"name": "Ana", "level": 60}, {"name": "Bo", "level": 60})

    def reach(self, cur, keyword=raidrun.UPPER_SPIRE):
        members = bridge._with_raid_reach(cur, keyword, "Zed", list(self.GUILD))
        return {m["name"]: m.get("reach") for m in members}

    def test_each_member_is_marked_with_how_well_it_can_come(self):
        bridge._RAID_STONE_HELD["Zed"] = {"Bo"}
        cur = _Cursor([_row("Ana", 30.0, group_leader=4), _row("Bo", 40.0)])
        found = self.reach(cur)
        self.assertEqual(found["Ana"][0], spirerun.IN_A_RUN)
        self.assertEqual(found["Bo"], (spirerun.COMING, 40.0))
        self.assertEqual(cur.asked[0][1], ("Ana", "Bo"))

    def test_who_another_errand_holds_is_marked(self):
        bridge._RAID_STONE_BUSY["names"] = frozenset({"Ana"})
        found = self.reach(_Cursor([_row("Ana"), _row("Bo")]))
        self.assertEqual(found["Ana"][0], spirerun.BUSY_THERE)
        self.assertEqual(found["Bo"][0], spirerun.FREE_THERE)

    def test_another_raid_and_a_failed_read_pick_as_before(self):
        cur = _Cursor([_row("Ana")])
        self.assertEqual(self.reach(cur, MC), {"Ana": None, "Bo": None})
        self.assertEqual(cur.asked, [])
        with (
            mock.patch.object(cur, "execute", side_effect=RuntimeError("gone")),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            self.assertEqual(self.reach(cur), {"Ana": None, "Bo": None})

    def test_the_order_picks_after_the_read(self):
        """The seats are planned from the members the read marked."""
        seen = {}

        def plan(keyword, members, names):
            seen["members"] = members
            return {"groups": []}, ""

        cur = mock.Mock()
        cur.fetchall.return_value = [dict(row) for row in self.GUILD]
        marked = [dict(row, reach=(0, 1.0)) for row in self.GUILD]
        with (
            mock.patch.object(bridge, "_with_readiness", lambda cur, rows: rows),
            mock.patch.object(bridge, "_with_raid_reach", return_value=marked),
            mock.patch.object(bridge.raidrun, "lineup_for_order", plan),
        ):
            bridge._plan_raid_seats(cur, raidrun.UPPER_SPIRE, "Zed", ["Zed"], [])
        self.assertEqual(seen["members"], marked)


class _Bridge:
    _raid_stone_once = bridge.Bridge._raid_stone_once
    _raid_stone_step = bridge.Bridge._raid_stone_step
    _raid_stone_regather = bridge.Bridge._raid_stone_regather
    _raid_stone_summon = bridge.Bridge._raid_stone_summon
    _raid_stone_release = bridge.Bridge._raid_stone_release
    _raid_stone_hold = bridge.Bridge._raid_stone_hold
    _raid_stone_recall = getattr(bridge.Bridge, "_raid_stone_recall", None)
    _raid_stone_entry = getattr(bridge.Bridge, "_raid_stone_entry", None)
    _raid_ferry_hold = bridge.Bridge._raid_ferry_hold
    _raid_ferry_free = bridge.Bridge._raid_ferry_free

    detail = ""

    async def _await_corps_answer(self, row_id, seconds):
        return {"status": "applied", "detail": self.detail, "result": ""}


class TheRaidIsSummoned(_World):
    others = ()

    def setUp(self):
        super().setUp()
        self.others = []
        self.this = _Bridge()
        self.seats = {
            "Ana": stonegather.Seat("Ana", "dps", 0, 101.0, 200.0, group=9),
            "Bo": stonegather.Seat("Bo", "dps", 0, 103.0, 200.0, group=9),
            "Zed": stonegather.Seat("Zed", "tank", 1, head=True, group=9),
            "Lil": stonegather.Seat("Lil", "healer", 1, group=9),
        }
        # Enough others stand at the stone for the leader to come first.
        for n in range(stonegather.STANDING_FOR_HEAD - 2):
            name = "Spare%d" % n
            self.seats[name] = stonegather.Seat(
                name, "dps", 0, 110.0 + n, 200.0, group=9
            )
        bridge._RAID_STONE_HELD["Zed"] = {"Ana", "Bo"}

    def once(self, order=True):
        inside = raidrun.MOLTEN_CORE_MAP
        found = [("Zed", 7, tuple(self.seats.values()), STONE, inside)] if order else []
        return self.run_orders(found + self.others)

    def run_orders(self, orders):
        with mock.patch.object(bridge, "_raid_stone_orders", return_value=orders):
            return asyncio.run(self.this._raid_stone_once())

    def arrive(self, name):
        old = self.seats[name]
        self.seats[name] = stonegather.Seat(
            name, old.role, 0, 150.0, 200.0, head=old.head, group=9
        )

    def test_the_leader_first_and_the_pair_goes_free_at_the_end(self):
        self.assertTrue(self.once())
        self.arrive("Zed")
        self.assertTrue(self.once())
        self.assertEqual(
            self.rows,
            [("Ana", "summon", "use Zed", "Bo"), ("Ana", "summon", "use Lil", "Bo")],
        )
        self.assertEqual(self.this._raid_ferry_names, {"Ana", "Bo"})
        self.arrive("Lil")
        self.rows.clear()
        self.assertFalse(self.once())
        self.assertFalse(self.once())
        go = "walk-to-spawn gameobject:700"
        self.assertEqual(self.rows, [("Ana", "job", go, ""), ("Bo", "job", go, "")])
        self.assertEqual(self.this._raid_ferry_names, set())

    def moved(self, **walks):
        """A new process of the bridge: nobody is remembered, the rows are."""
        bridge._RAID_STONE_HELD.clear()
        rows = [
            dict(target_name=name, age=900, since=600, **row)
            for name, row in walks.items()
        ]
        found = bridge._raid_stone_walks(_Cursor([], rows))
        return mock.patch.object(bridge, "_raid_stone_active_walks", return_value=found)

    def gather(self):
        for name in ("Zed", "Lil"):
            self.arrive(name)

    STAY = dict(
        status="applied", command="walk-to-spawn gameobject:700 max:20000 stay:2400"
    )
    GO = ("job", "walk-to-spawn gameobject:700", "")

    def test_a_new_process_lets_the_pair_go_that_an_earlier_one_held(self):
        self.gather()
        with self.moved(Ana=self.STAY, Bo=self.STAY):
            self.once()
            self.once()
        self.assertEqual(self.rows, [("Ana", *self.GO), ("Bo", *self.GO)])

    def test_a_new_process_keeps_the_pair_off_errands_while_it_summons(self):
        with self.moved(Ana=self.STAY, Bo=self.STAY):
            self.assertTrue(self.once())
        self.assertEqual(self.this._raid_ferry_names, {"Ana", "Bo"})

    def test_it_lets_the_pair_go_when_the_raid_already_goes_in(self):
        self.phase = "ENTER"
        with self.moved(Ana=self.STAY, Bo=self.STAY):
            self.once()
        self.assertEqual(self.rows, [("Ana", *self.GO), ("Bo", *self.GO)])

    def test_it_lets_nobody_go_who_is_not_held_at_the_stone(self):
        self.gather()
        far = dataclasses.replace(self.seats["Bo"], x=300.0)
        self.seats["Bo"] = far
        let_go = dict(self.STAY, command="walk-to-spawn gameobject:700")
        with self.moved(
            Ana=let_go,
            Bo=self.STAY,
            Spare0=dict(self.STAY, status="error"),
            Else=self.STAY,
        ):
            self.once()
        self.assertEqual(self.rows, [])

    def test_a_stay_that_is_over_holds_nobody(self):
        self.gather()
        old = bridge._raid_stone_walks(
            _Cursor([], [dict(target_name="Ana", age=2900, since=2400, **self.STAY)])
        )
        with (
            self.moved(),
            mock.patch.object(bridge, "_raid_stone_active_walks", return_value=old),
        ):
            self.once()
        self.assertEqual(self.rows, [])

    def test_it_says_whom_the_stone_may_still_bring_before_it_asks(self):
        said = []

        async def answer(row_id, seconds):
            said.append(bridge._raid_stone_called("Zed"))
            return {"status": "applied", "detail": "", "result": ""}

        self.this._await_corps_answer = answer
        self.assertTrue(self.once())
        self.assertEqual(said, [{"Zed", "Lil"}])
        self.arrive("Zed")
        self.assertTrue(self.once())
        self.assertEqual(said[1:], [{"Lil"}])
        self.arrive("Lil")
        self.once()
        self.assertEqual(bridge._raid_stone_called("Zed"), frozenset())

    def test_it_calls_nobody_without_a_pair_or_once_the_raid_goes_in(self):
        self.once()
        self.assertTrue(bridge._raid_stone_called("Zed"))
        near = dict(self.seats)
        for name, old in near.items():
            if old.map_id == 0 and name != "Ana":
                self.seats[name] = dataclasses.replace(old, x=3000.0)
        self.once()
        self.assertEqual(bridge._raid_stone_called("Zed"), frozenset())
        self.seats = near
        self.once()
        self.assertTrue(bridge._raid_stone_called("Zed"))
        self.phase = "ENTER"
        self.once()
        self.assertEqual(bridge._raid_stone_called("Zed"), frozenset())

    def test_a_seat_about_to_hearth_is_summoned_once_that_is_over(self):
        leaving = mock.Mock(return_value={"Zed"})
        with mock.patch.object(bridge, "_raid_stone_hearthing", leaving, create=True):
            self.assertTrue(self.once())
            self.assertEqual(self.rows, [("Ana", "summon", "use Lil", "Bo")])
            # The pair waits for it: nobody at the stone is let go meanwhile.
            self.arrive("Lil")
            self.assertFalse(self.once())
            self.assertEqual(len(self.rows), 1)
            self.assertEqual(bridge._RAID_STONE_HELD["Zed"], {"Ana", "Bo"})
            leaving.return_value = frozenset()
            self.assertTrue(self.once())
        self.assertEqual(self.rows[1:], [("Ana", "summon", "use Zed", "Bo")])
        # Only those the stone may still bring are looked up.
        self.assertEqual(leaving.call_args_list[0].args, ({"Zed", "Lil"},))

    def test_who_has_spent_its_tries_is_called_no_more(self):
        spent = stonegather.Ask(stonegather.MAX_TRIES, 1.0)
        fresh = stonegather.Ask(stonegather.MAX_TRIES - 1, 1.0)
        for asked, called in (
            ({"Zed": spent}, {"Lil"}),
            ({"Zed": fresh}, {"Zed", "Lil"}),
        ):
            with self.subTest(asked):
                self.assertEqual(
                    stonegather.called(
                        tuple(self.seats.values()),
                        STONE,
                        raidrun.MOLTEN_CORE_MAP,
                        asked,
                    ),
                    called,
                )

    def test_nobody_is_summoned_before_the_raid_stands(self):
        for name, old in self.seats.items():
            self.seats[name] = dataclasses.replace(old, group=0)
        self.assertFalse(self.once())
        self.assertEqual(self.rows, [])
        self.assertEqual(self.this._raid_ferry_names, {"Ana", "Bo"})

    def test_a_seat_of_another_group_is_passed_over(self):
        self.seats["Zed"] = dataclasses.replace(self.seats["Zed"], group=4)
        self.assertTrue(self.once())
        self.assertEqual([row[2] for row in self.rows], ["use Lil"])

    def test_a_seat_is_not_asked_twice_in_a_minute(self):
        self.assertTrue(self.once())
        self.assertTrue(self.once())
        self.assertFalse(self.once())
        self.assertEqual(len(self.rows), 2)

    def test_a_seat_the_raid_has_not_taken_in_loses_no_try(self):
        self.this.detail = "the character to summon is not in the same party"
        self.once()
        self.this.detail = "the character to summon is dead"
        self.once()
        book = self.this._raid_stone_asked[7]["seats"]
        self.assertEqual((book["Zed"][:2], book["Lil"][:2]), ((0, 1), (1, 0)))

    def test_the_pair_goes_free_when_the_leader_is_inside(self):
        self.seats["Zed"] = stonegather.Seat(
            "Zed", "tank", raidrun.MOLTEN_CORE_MAP, head=True
        )
        self.assertFalse(self.once())
        self.assertEqual([row[1] for row in self.rows], ["job", "job"])

    def test_the_pair_is_not_busy_with_its_own_errand(self):
        self.once()
        self.assertEqual(bridge._RAID_STONE_BUSY["names"], {"Di"})

    def test_a_new_order_asks_everybody_again(self):
        self.once()
        self.this._raid_stone_asked[6] = self.this._raid_stone_asked.pop(7)
        self.once()
        self.assertEqual([row[2] for row in self.rows], ["use Zed", "use Zed"])

    def test_who_is_held_for_an_order_that_is_gone_goes_free(self):
        self.once()
        self.assertFalse(self.once(order=False))
        self.assertEqual(self.this._raid_ferry_names, set())
        self.assertEqual(self.rows[1:], [])

    def spire(self):
        """Another family's Upper Spire order, its pair at the stone."""
        return (
            "Uma",
            8,
            (
                stonegather.Seat("Kit", "dps", 0, 101.0, 200.0, group=5),
                stonegather.Seat("Lou", "dps", 0, 102.0, 200.0, group=5),
                stonegather.Seat("Uma", "tank", 1, head=True, family=True, group=5),
            ),
            STONE,
            raidrun.UPPER_SPIRE_MAP,
        )

    def test_two_raids_under_way_are_both_summoned(self):
        self.others = [self.spire()]
        self.assertTrue(self.once())
        self.assertEqual([row[2] for row in self.rows], ["use Zed", "use Uma"])
        self.assertTrue(self.once())
        self.assertEqual([row[2] for row in self.rows[2:]], ["use Lil"])

    def test_a_gone_order_lets_its_pair_go_while_another_runs(self):
        bridge._RAID_STONE_HELD["Uma"] = {"Kit", "Lou"}
        self.others = [self.spire()]
        self.once(order=False)
        self.assertEqual(set(bridge._RAID_STONE_HELD), {"Uma"})

    def test_an_upper_spire_leader_inside_ends_the_summons(self):
        family, queue_id, seats, stone, inside = self.spire()
        head = dataclasses.replace(seats[2], map_id=inside)
        self.others = [(family, queue_id, (*seats[:2], head), stone, inside)]
        self.assertFalse(self.once(order=False))
        self.assertEqual(self.rows, [])

    def test_who_walks_for_a_waiting_order_stays_held(self):
        now = time.monotonic()
        bridge._RAID_STONE_WAIT["Zed"] = (now, now)
        self.assertFalse(self.once(order=False))
        self.assertEqual(self.this._raid_ferry_names, {"Ana", "Bo"})

    def test_an_active_raid_with_four_far_and_one_at_stone_sends_nearest_second(self):
        # Ticket #2571: one at the stone, four far seats -> nearest second seat walks.
        self.seats = {
            "Bonk": stonegather.Seat("Bonk", "dps", 0, 105.0, 200.0, group=9),
            "Ana": stonegather.Seat("Ana", "dps", 0, 300.0, 200.0, group=9),
            "Bo": stonegather.Seat("Bo", "dps", 0, 800.0, 200.0, group=9),
            "Zed": stonegather.Seat("Zed", "tank", 1, head=True, family=True, group=9),
            "Far1": stonegather.Seat("Far1", "healer", 1, group=9),
            "Far2": stonegather.Seat("Far2", "dps", 1, group=9),
            "Far3": stonegather.Seat("Far3", "dps", 1, group=9),
        }
        bridge._RAID_STONE_HELD["Zed"] = {"Bonk"}
        self.assertFalse(self.once())
        walk = "walk-to-spawn gameobject:700 max:20000 stay:2400"
        self.assertEqual(self.rows, [("Ana", "job", walk, "")])
        self.assertEqual(bridge._RAID_STONE_HELD["Zed"], {"Bonk", "Ana"})
        self.assertEqual(self.this._raid_ferry_names, {"Bonk", "Ana"})

    def test_a_refused_walk_is_asked_again_and_loses_no_try(self):
        # Ticket #2571: refusal 'a walk is already under way for this character'
        # is no try, so after 300s the seat is asked again without losing a try.
        self.seats = {
            "Bonk": stonegather.Seat("Bonk", "dps", 0, 105.0, 200.0, group=9),
            "Ana": stonegather.Seat("Ana", "dps", 0, 800.0, 200.0, group=9),
            "Zed": stonegather.Seat("Zed", "tank", 1, head=True, family=True, group=9),
        }
        bridge._RAID_STONE_HELD["Zed"] = {"Bonk"}
        # Ask Ana 4 times with busy refusal each time: never hits the 3-walk cap.
        busy = {"Ana": stonegather.Walk(300.0, False, busy=True)}
        for _ in range(4):
            self.rows.clear()
            with mock.patch.object(
                bridge, "_raid_stone_active_walks", return_value=busy
            ):
                self.assertFalse(self.once())
            self.assertEqual([r[0] for r in self.rows], ["Ana"])
        self.assertEqual(self.this._raid_stone_asked[7]["walk_tries"].get("Ana", 0), 0)
        # Normal finished/refused walks DO count and stop at MAX_REGATHER_WALKS (3).
        done = {"Ana": stonegather.Walk(300.0, False, busy=False)}
        for _ in range(stonegather.MAX_REGATHER_WALKS):
            self.rows.clear()
            with mock.patch.object(
                bridge, "_raid_stone_active_walks", return_value=done
            ):
                self.assertFalse(self.once())
        self.rows.clear()
        with mock.patch.object(bridge, "_raid_stone_active_walks", return_value=done):
            self.assertFalse(self.once())
        self.assertEqual(self.rows, [])

    def test_a_raid_inside_sends_nobody(self):
        # Ticket #2571: when the head is inside the raid map, nobody is sent.
        self.seats = {
            "Ana": stonegather.Seat("Ana", "dps", 0, 800.0, 200.0, group=9),
            "Bo": stonegather.Seat("Bo", "dps", 0, 900.0, 200.0, group=9),
            "Zed": stonegather.Seat(
                "Zed", "tank", raidrun.MOLTEN_CORE_MAP, head=True, family=True, group=9
            ),
        }
        bridge._RAID_STONE_HELD.clear()
        self.assertFalse(self.once())
        self.assertEqual(self.rows, [])

    def test_head_family_and_other_groups_are_never_sent(self):
        self.seats = {
            "Bonk": stonegather.Seat("Bonk", "dps", 0, 105.0, 200.0, group=9),
            "Yan": stonegather.Seat(
                "Yan", "dps", 0, 150.0, 200.0, family=True, group=9
            ),
            "Ungrouped": stonegather.Seat("Ungrouped", "dps", 0, 160.0, 200.0, group=0),
            "Other": stonegather.Seat("Other", "dps", 0, 170.0, 200.0, group=4),
            "Zed": stonegather.Seat("Zed", "tank", 1, head=True, family=True, group=9),
        }
        bridge._RAID_STONE_HELD["Zed"] = {"Bonk"}
        self.assertFalse(self.once())
        self.assertEqual(self.rows, [])

    def test_a_released_order_does_not_regather(self):
        self.seats = {
            "Ana": stonegather.Seat("Ana", "dps", 0, 800.0, 200.0, group=9),
            "Zed": stonegather.Seat("Zed", "tank", 1, head=True, family=True, group=9),
        }
        self.this._raid_stone_asked = {7: {"seats": {}, "released": True}}
        bridge._RAID_STONE_HELD.clear()
        self.assertFalse(self.once())
        self.assertEqual(self.rows, [])

    def astray(self):
        """Nobody stands at the stone, and one raider is far from the door."""
        self.seats = {
            "Ana": stonegather.Seat("Ana", "dps", 0, 250.0, 200.0, group=9),
            "Bo": stonegather.Seat("Bo", "dps", 0, 260.0, 200.0, group=9),
            "Lil": stonegather.Seat("Lil", "healer", 1, group=9),
            "Zed": stonegather.Seat("Zed", "tank", 0, 255.0, 200.0, head=True, group=9),
        }
        bridge._RAID_STONE_HELD.clear()

    def test_an_entry_nobody_made_fetches_the_pair_back_to_the_stone(self):
        self.astray()
        self.this._raid_stone_asked = {
            7: {"seats": {}, "released": True, "walk_tries": {"Ana": 9, "Bo": 9}}
        }
        self.phase = "ENTER"
        self.once()
        self.assertEqual(self.rows, [])
        self.phase = "ASSEMBLE"
        self.once()
        go = stonegather.walk_command(STONE)
        self.assertEqual(self.rows, [("Ana", "job", go, ""), ("Bo", "job", go, "")])
        self.assertEqual(self.this._raid_ferry_names, {"Ana", "Bo"})
        self.rows.clear()
        self.seats["Ana"] = dataclasses.replace(self.seats["Ana"], x=101.0)
        self.seats["Bo"] = dataclasses.replace(self.seats["Bo"], x=103.0)
        self.assertTrue(self.once())
        self.assertEqual(self.rows, [("Ana", "summon", "use Lil", "Bo")])

    def test_the_entry_of_a_run_that_was_cut_off_leaves_the_next_forming_its_pair(self):
        self.astray()
        for self.phase in ("ENTER", "FORM"):
            self.once()
        self.assertEqual(
            [row[:2] for row in self.rows], [("Ana", "job"), ("Bo", "job")]
        )

    def test_it_stays_released_when_all_stand_at_the_door_again(self):
        self.astray()
        self.arrive("Lil")
        self.this._raid_stone_asked = {7: {"seats": {}, "released": True}}
        for self.phase in ("ENTER", "ASSEMBLE", "ASSEMBLE"):
            self.assertFalse(self.once())
        self.assertEqual(self.rows, [])
        self.assertTrue(self.this._raid_stone_asked[7]["released"])

    def test_who_spent_his_tries_keeps_nobody_from_the_door(self):
        self.astray()
        spent = (stonegather.MAX_TRIES, 0, time.monotonic())
        self.this._raid_stone_asked = {7: {"seats": {"Lil": spent}, "released": True}}
        for self.phase in ("ENTER", "ASSEMBLE"):
            self.assertFalse(self.once())
        self.assertEqual(self.rows, [])

    def test_a_raid_that_goes_in_lets_its_pair_go_and_summons_nobody(self):
        self.phase = "ENTER"
        self.assertFalse(self.once())
        self.assertFalse(self.once())
        go = "walk-to-spawn gameobject:700"
        self.assertEqual(self.rows, [("Ana", "job", go, ""), ("Bo", "job", go, "")])
        self.assertEqual(self.this._raid_ferry_names, set())

    def test_who_already_left_the_stone_is_not_sent_back_there_at_the_entry(self):
        self.seats["Ana"] = dataclasses.replace(self.seats["Ana"], x=250.0)
        self.seats["Bo"] = dataclasses.replace(self.seats["Bo"], x=260.0)
        self.phase = "ENTER"
        walk = stonegather.Walk(open=True, age=5.0)
        with mock.patch.object(
            bridge, "_raid_stone_active_walks", return_value={"Bo": walk}
        ):
            self.assertFalse(self.once())
        self.assertEqual([row[0] for row in self.rows], ["Bo"])
        self.assertEqual(self.this._raid_ferry_names, set())

    def test_a_phase_that_cannot_be_read_changes_nothing(self):
        self.astray()
        self.this._raid_stone_asked = {7: {"seats": {}, "released": True}}
        for self.phase in ("ENTER", "", ""):
            self.once()
        self.assertEqual(self.rows, [])

    def test_raid_stone_walks_reads_busy_detail_on_finished_statuses(self):
        # Live realm logs 'a walk is already under way for this character' under status='error'.
        cur = _Cursor(
            [],
            [
                dict(
                    target_name="Ana",
                    status="error",
                    detail="a walk is already under way for this character",
                    age=300,
                    since=300,
                ),
                dict(
                    target_name="Bo",
                    status="refused",
                    detail="a walk is already under way for this character",
                    age=300,
                    since=300,
                ),
                dict(
                    target_name="Cy",
                    status="unchanged",
                    detail="a walk is already under way for this character",
                    age=300,
                    since=300,
                ),
                dict(
                    target_name="Di",
                    status="error",
                    detail="no path to destination",
                    age=300,
                    since=300,
                ),
            ],
        )
        walks = bridge._raid_stone_walks(cur)
        self.assertTrue(walks["Ana"].busy)
        self.assertTrue(walks["Bo"].busy)
        self.assertTrue(walks["Cy"].busy)
        self.assertFalse(walks["Di"].busy)


class TheOrdersUnderWay(_World):
    def test_each_active_raid_order_with_its_own_map(self):
        def queued(family, number, keyword, status="active"):
            return dict(id=number, family=family, keyword=keyword, status=status)

        rows = {
            "Zed": [queued("Zed", 7, MC)],
            "Uma": [queued("Uma", 8, raidrun.UPPER_SPIRE)],
            "Pip": [queued("Pip", 9, raidrun.UPPER_SPIRE, "queued")],
            "Rob": [queued("Rob", 10, "stratholme")],
        }
        families = {n: {"leader": {"name": n}, "names": [n]} for n in rows}
        cur = mock.MagicMock()
        cur.fetchall.return_value = [dict(name="Ana", role="dps")]
        conn = mock.MagicMock()
        conn.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
        with (
            mock.patch.object(bridge, "_fetch_queue_rows"),
            mock.patch.object(bridge, "_fetch_queue_roster"),
            mock.patch.object(
                bridge.campaignqueue, "pending_by_family", lambda _: rows
            ),
            mock.patch.object(bridge.campaignqueue, "families", lambda _: families),
            mock.patch.object(bridge, "_connect", return_value=conn),
            mock.patch.object(bridge, "_raid_stone_seats", return_value=("seat",)),
        ):
            orders = bridge._raid_stone_orders()
        self.assertEqual(
            orders,
            [
                ("Zed", 7, ("seat",), STONE, raidrun.MOLTEN_CORE_MAP),
                ("Uma", 8, ("seat",), STONE, raidrun.UPPER_SPIRE_MAP),
            ],
        )
        asked = [call.args[1] for call in cur.execute.call_args_list]
        self.assertEqual(asked, [("Zed", MC), ("Uma", raidrun.UPPER_SPIRE)])


if __name__ == "__main__":
    unittest.main()
