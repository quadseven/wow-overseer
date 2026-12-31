"""A raid seat sells once after a guild run before the next one seats it (#3731).

A run fills the bags an earlier sale emptied, and the next run took the seat
before it reached a vendor, though its plan already named what to sell. A due
seat (guildjobs.sale_due) fresh out of a run (guildrun.unsold_since_run) is held
out of the next one until it has sold, for a bounded time after the run's end.
A due seat that has been out for longer is held on a clock of its own.
"""

import asyncio
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

import guildjobs
import guildrun
from test_attune_before_guild_run import social_pass
from test_guild_seat_bags import SEAT, carried, seat
from test_guildsocial import ask, yes
from test_guildsocial_bridge import _Self, bridge, facts, row

END = datetime(2030, 1, 1, 12, 0, 0)


def run(members="Brug:tank:warrior:60,Zappy:dps:mage:60", ended=END, **over):
    base = dict(
        members=members,
        outcome="cleared",
        bosses_done=3,
        seconds_inside=2400,
        deaths=0,
        ended_at=ended,
    )
    base.update(over)
    return base


def sales(n):
    return tuple(carried(i, sell_price=40) for i in range(1, n + 1))


class WhoIsDueASale(unittest.TestCase):
    def test_a_seat_short_of_room_with_three_stacks_to_sell_is_due(self):
        m = seat(free_slots=7, plan_sales=sales(3))
        self.assertEqual(guildjobs.sale_due([m]), {SEAT})

    def test_a_seat_with_room_is_not_due(self):
        m = seat(free_slots=8, plan_sales=sales(9))
        self.assertEqual(guildjobs.sale_due([m]), frozenset())

    def test_a_full_seat_with_too_little_to_sell_is_not_due(self):
        """No vendor could help it, so no run waits for it."""
        m = seat(free_slots=0, plan_sales=sales(2))
        self.assertEqual(guildjobs.sale_due([m]), frozenset())

    def test_unread_bags_and_a_member_who_is_no_seat_are_not_due(self):
        unread = seat(free_slots=None, plan_sales=sales(5))
        other = seat(free_slots=0, plan_sales=sales(5), role="member")
        self.assertEqual(guildjobs.sale_due([unread, other]), frozenset())


class WhoCameOutOfARunUnsold(unittest.TestCase):
    def test_everyone_of_a_run_that_went_in(self):
        self.assertEqual(guildrun.unsold_since_run([run()], {}), {"Brug", "Zappy"})

    def test_one_sale_after_the_run_frees_the_seat(self):
        sold = {"Zappy": END + timedelta(minutes=5)}
        self.assertEqual(guildrun.unsold_since_run([run()], sold), {"Brug"})

    def test_a_sale_before_the_run_ended_does_not_count(self):
        sold = {"Zappy": END - timedelta(minutes=1)}
        self.assertIn("Zappy", guildrun.unsold_since_run([run()], sold))

    def test_the_last_run_decides_in_any_order_of_the_rows(self):
        later = run("Zappy:dps:mage:60", END + timedelta(minutes=20))
        sold = {"Zappy": END + timedelta(minutes=5)}
        for rows in ([run(), later], [later, run()]):
            self.assertIn("Zappy", guildrun.unsold_since_run(rows, sold))

    def test_a_run_that_never_went_in_filled_no_bag(self):
        rows = [
            run(outcome="refused"),
            run(outcome="abandoned", bosses_done=0, seconds_inside=20),
        ]
        self.assertEqual(guildrun.unsold_since_run(rows, {}), frozenset())


class TheBridgeRead(unittest.TestCase):
    def test_the_read_is_bounded_and_a_destroy_is_no_sale(self):
        cur = mock.Mock()
        cur.fetchall.side_effect = [
            [run()],
            [{"name": "Zappy", "sold": END + timedelta(minutes=1)}],
        ]
        self.assertEqual(bridge._unsold_since_run(cur), {"Brug"})
        (runs, run_args), (sold, sold_args) = [
            c.args for c in cur.execute.call_args_list
        ]
        self.assertIn("ended_at > NOW() - INTERVAL %s SECOND", runs)
        self.assertEqual(run_args, (guildrun.SALE_HOLD_SECONDS,))
        self.assertIn("status = 'delivered'", sold)
        self.assertIn("NOT LIKE 'destroy%%'", sold)
        self.assertEqual(sold_args, (guildrun.SALE_HOLD_SECONDS,))
        self.assertEqual(guildrun.SALE_HOLD_SECONDS, 45 * 60)

    def test_no_run_ended_reads_no_sales(self):
        cur = mock.Mock()
        cur.fetchall.return_value = []
        self.assertEqual(bridge._unsold_since_run(cur), frozenset())
        self.assertEqual(cur.execute.call_count, 1)


def pass_with(due, fresh, rows=None, held_for=None, this=None):
    """One social pass; `held_for` is how many minutes ago Zappy's hold began."""
    this = this or _Self()
    this._sale_due_by = {("one",): frozenset(), ("two",): frozenset(due)}
    if held_for is not None:
        this._sale_hold_since = {"Zappy": time.monotonic() - held_for * 60}
    given = facts()
    given["unsold_since_run"] = frozenset(fresh)
    if rows is not None:
        given["rows"] = rows
    with (
        mock.patch(__name__ + ".facts", lambda: given),
        mock.patch("test_attune_before_guild_run.facts", lambda: given),
    ):
        return social_pass(this)


class TheNextRunWaitsForTheSale(unittest.TestCase):
    def setUp(self):
        approved = mock.patch.object(
            bridge.raidteams, "seat_names", lambda guild="": {"Zappy", "Due"}
        )
        approved.start()
        self.addCleanup(approved.stop)

    def test_a_guildie_outside_the_raid_s_forty_is_never_held(self):
        """It is who takes the place of a seat that sells."""
        with mock.patch.object(
            bridge.raidteams, "seat_names", lambda guild="": {"Due"}
        ):
            self.assertIsNotNone(pass_with({"Zappy"}, {"Zappy"}).form)

    def test_a_due_seat_fresh_from_a_run_is_not_seated(self):
        social = pass_with({"Zappy"}, {"Zappy"})
        self.assertIsNone(social.form)
        self.assertEqual(social.withdraw, (3,))

    def test_a_full_seat_long_out_of_its_last_run_is_not_seated(self):
        self.assertIsNone(pass_with({"Zappy"}, ()).form)
        self.assertIsNone(pass_with({"Zappy"}, (), held_for=44).form)

    def test_once_its_time_is_over_it_is_seated(self):
        self.assertIsNotNone(pass_with({"Zappy"}, (), held_for=46).form)
        self.assertIsNotNone(pass_with({"Zappy"}, (), held_for=179).form)

    def test_three_hours_after_its_hold_began_it_is_held_again(self):
        self.assertIsNone(pass_with({"Zappy"}, (), held_for=181).form)

    def test_out_of_a_run_unsold_it_is_held_though_its_clock_is_spent(self):
        self.assertIsNone(pass_with({"Zappy"}, {"Zappy"}, held_for=100).form)

    def test_a_seat_read_as_no_longer_due_loses_its_clock_and_only_then(self):
        this = _Self()
        pass_with((), (), held_for=30, this=this)
        self.assertIn("Zappy", this._sale_hold_since)
        this._sale_seen_by = {("two",): frozenset({"Zappy"})}
        pass_with((), (), this=this)
        self.assertEqual({}, this._sale_hold_since)

    def test_a_seat_with_nothing_to_sell_is_seated(self):
        self.assertIsNotNone(pass_with((), {"Zappy"}).form)

    def test_a_levelling_seat_never_holds_back_the_run(self):
        rows = [
            dict(r, target_tree="Fury") if r["name"] == "Zappy" else r
            for r in facts()["rows"]
        ]
        self.assertIsNotNone(pass_with({"Zappy"}, {"Zappy"}, rows).form)

    def test_held_it_is_free_to_the_guild_jobs_and_a_run_under_way_keeps_it(self):
        why = guildrun.SELLS_FIRST
        held, lent, needs = bridge._hold_bag_room(
            {"A": "on a guild job", "B": "in a guild run"},
            {"A"},
            {"A": 1},
            {"A", "B"},
            why,
        )
        self.assertEqual(held, {"A": why, "B": "in a guild run"})
        self.assertEqual((lent, needs), (set(), {}))

    def test_the_old_picker_skips_it_too(self):
        this = _Self()
        this._class_owed_by = {}
        this._class_board = None
        this._sale_due_by = {(): frozenset({"Due"})}
        seen = []
        given = facts()
        given.update(
            rows=[row("Due", 60, 1), row("Other", 60, 8)],
            bag_room={},
            unsold_since_run=frozenset({"Due", "Other"}),
        )

        def pools(members, doors):
            seen.extend(m.name for m in members)
            return []

        with (
            mock.patch.multiple(
                bridge,
                _guild_run_gate=lambda: {"uptime": 99999, "latest": []},
                _guild_runs_in_flight=lambda: 0,
                _fetch_guild_run_facts=lambda bounds: given,
            ),
            mock.patch.object(guildrun, "pools", pools),
        ):
            asyncio.run(bridge.Bridge._guild_run_once(this))
        self.assertEqual(seen, ["Other"])


def fighter(name, class_id, talents, **kw):
    return row(name, 60, class_id, talent_spells=talents, has_shield=1, **kw)


def tank(name, **kw):
    return fighter(name, 1, "12301", **kw)


def priest(name, **kw):
    return fighter(name, 5, "14913", **kw)


class TheLastTankAndHealerAreLetGo(unittest.TestCase):
    """A guild whose every free healer sells first would form no group."""

    def test_the_one_with_the_most_room_goes_and_the_others_sell(self):
        rows = [tank("Fullone"), tank("Roomier"), row("Fighty", 60, 4)]
        held = guildrun.enough_go(
            {"Fullone", "Roomier", "Fighty"}, rows, room={"Fullone": 0, "Roomier": 5}
        )
        self.assertEqual({"Fullone", "Fighty"}, held)

    def test_while_another_is_free_all_of_them_sell(self):
        spare = [priest(n) for n in ("Sparea", "Spareb", "Sparec")]
        rows = [tank("Shieldy"), tank("Freely"), priest("Healy"), *spare]
        held = {"Shieldy", "Healy"}
        self.assertEqual(held, guildrun.enough_go(held, rows))

    def test_one_who_could_not_go_anyway_is_no_other(self):
        rows = [tank("Shieldy"), tank("Busy"), tank("Inside", map_id=429)]
        self.assertEqual(
            frozenset(), guildrun.enough_go({"Shieldy"}, rows, taken={"Busy"})
        )

    def test_a_shaman_heals_no_group_and_counts_for_none(self):
        rows = [priest("Healy"), fighter("Totemy", 7, "16182")]
        self.assertEqual({"Totemy"}, guildrun.enough_go({"Healy", "Totemy"}, rows))

    def test_each_guild_keeps_its_own(self):
        rows = [priest("Healy"), priest("Farly", guild_name="Bonkers")]
        self.assertEqual(frozenset(), guildrun.enough_go({"Healy"}, rows))

    def test_the_bridge_holds_no_guild_s_only_tank(self):
        with mock.patch.object(
            bridge.raidteams, "seat_names", lambda guild="": {"Tanky"}
        ):
            this = mock.Mock(
                _sale_hold_since={},
                _sale_due_by={(): frozenset({"Tanky"})},
                _sale_seen_by={},
            )
            given = {
                "rows": [tank("Tanky"), priest("Healy")],
                "bag_room": {"Tanky": 0},
            }
            wanted = bridge._sale_wanted(this, given)
        self.assertEqual({"Tanky"}, wanted[0])
        self.assertEqual(frozenset(), bridge._sale_held(given, wanted))


HEALERS = ("Heala", "Healb", "Healc", "Heald", "Heale")


class ThreeHealersStayFree(unittest.TestCase):
    """A guild asks for several doors at a time and healers are what it lacks."""

    def held(self, held, rows=None, **kw):
        rows = rows or [priest(n) for n in HEALERS]
        return guildrun.enough_go(held, rows, **kw)

    def test_the_hold_lets_go_until_three_are_free(self):
        room = {"Heala": 0, "Healb": 4, "Healc": 2, "Heald": 1}
        held = self.held({"Heala", "Healb", "Healc", "Heald"}, room=room)
        self.assertEqual({"Heala", "Heald"}, held)

    def test_one_any_other_hold_keeps_is_not_free(self):
        held = {"Heala", "Healb"}
        self.assertEqual(held, self.held(held))
        self.assertEqual({"Healb"}, self.held(held, taken={"Heale"}))

    def test_one_inside_a_dungeon_is_not_free(self):
        rows = [priest(n) for n in HEALERS[:4]] + [priest("Heale", map_id=429)]
        self.assertEqual({"Healb"}, self.held({"Heala", "Healb"}, rows))

    def test_one_fresh_out_of_a_run_sells_first_though_fewer_are_free(self):
        rows = [priest(n) for n in HEALERS[:3]]
        fresh = {"Heala", "Healb"}
        self.assertEqual(fresh, self.held(fresh, rows, fresh=fresh))

    def test_the_last_one_goes_though_fresh_out_of_a_run(self):
        rows = [priest(n) for n in HEALERS[:2]]
        fresh = {"Heala", "Healb"}
        self.assertEqual({"Healb"}, self.held(fresh, rows, fresh=fresh))

    def test_a_healer_who_gave_its_word_keeps_it_when_another_comes_free(self):
        held = {"Heala", "Healb"}
        self.assertEqual({"Healb"}, self.held(held, promised={"Heala"}))
        self.assertEqual(held, self.held(held, promised={"Heala"}, fresh={"Heala"}))

    def test_the_word_of_an_ask_that_is_over_holds_nobody_free(self):
        rows = [priest(n) for n in HEALERS]
        wanted = ({"Heala", "Healb"}, frozenset())
        for state, held in (("open", {"Healb"}), ("expired", {"Heala", "Healb"})):
            given = {
                "rows": rows,
                "asks": [ask(7, "Nobody", state=state)],
                "answers": [yes(1, 7, "Heala", "healer")],
            }
            self.assertEqual(held, bridge._sale_held(given, wanted))

    def test_the_social_pass_counts_a_healer_another_hold_keeps_as_not_free(self):
        """Three others stand free, one of them on its way to Lothos."""
        names = {"Heala", "Heale"}
        for due, sells in ((frozenset(), True), (frozenset({"Heale"}), False)):
            this = _Self()
            this._sale_due_by = {(): frozenset({"Heala"})}
            seen = {}
            census = bridge.guildsocial.census

            def spy(mates, held, seen=seen, census=census):
                seen.update(held)
                return census(mates, held)

            with (
                mock.patch.object(
                    bridge.raidteams, "seat_names", lambda guild="", n=names: n
                ),
                mock.patch.object(bridge.guildsocial, "census", spy),
            ):
                rows = [priest(n) for n in HEALERS if n not in ("Healb",)]
                social_pass(this, rows=rows, asks=[], due=due)
            self.assertEqual(sells, seen.get("Heala") == guildrun.SELLS_FIRST)


class TheJobsPassNamesTheDueSeats(unittest.TestCase):
    def test_each_cohort_keeps_its_own_list(self):
        """The pass runs once per cohort; one must not wipe the other's."""
        text = open(bridge.__file__, encoding="utf-8").read()
        self.assertIn(
            "self._sale_due_by[_cohort_key(cohort)] = guildjobs.sale_due(members)", text
        )


if __name__ == "__main__":
    unittest.main()
