"""Unit tests for the sale/room vendor-walk other-side fallback (#4314).

When `walk-to-vendor any` is refused with "the way to the nearest vendor
crosses the other side's ground", all three sale steps (_sell_step,
_seat_sell_step, _room_vendor_step) follow one rule:
  (a) walk to the nearest unrefused vendor spawn of the member's own side
      (or neutral) on the same continent;
  (b) else hearth home when ready and hearth_leaves_raid lets it;
  (c) for a raid seat bound on the other continent, take nothing that leaves
      its raid continent and log one plain line naming who is left.

The six-hour retrygate hold of the refused `walk-to-vendor any` must not hold
(a) or (b), and the fallback must never fire while in combat, in a run, or
called for a raid.
"""

from __future__ import annotations

import dataclasses
import json
import unittest

import guildjobs
import situation

OTHER_SIDE = guildjobs.VENDOR_OTHER_SIDE_REFUSAL
SPAWN_OTHER_SIDE = "the way to the spawn crosses the other side's ground"
STALL = "stopped getting nearer the vendor"
LETS_GO = {"Jawless": frozenset({101, 102}), "Flintt": frozenset({201, 202})}

# FactionTemplate EnemyGroup masks from situation.py:
# Alliance side mask is 2, Horde side mask is 4.
ENEMY_HORDE = 4  # Alliance vendor (hostile to Horde)
ENEMY_ALLIANCE = 2  # Horde vendor (hostile to Alliance)
ENEMY_NEUTRAL = 0  # Neutral vendor (friendly to both)


def _carried(guid: int, entry: int = 2592, price: int = 500) -> guildjobs.Carried:
    return guildjobs.Carried(
        guid=guid,
        entry=entry,
        count=10,
        item_class=0,
        quality=0,
        sell_price=price,
        name="Grey Junk",
    )


def _member(
    name: str = "Jawless",
    *,
    race: int = 5,  # Undead (Horde)
    guild: str = "Bonkers",
    map_id: int = 0,
    x: float = 0.0,
    y: float = 0.0,
    home_map: int = 0,
    home_x: float = 2000.0,
    home_y: float = 2000.0,
    raid_map: int | None = None,
    in_combat: bool = False,
    vendors: tuple = (),
    plan_sales: tuple = (),
    free_slots: int = 0,
) -> guildjobs.Member:
    item = _carried(101 if name == "Jawless" else 201)
    return guildjobs.Member(
        name=name,
        guild=guild,
        role=guildjobs.RAIDER,
        level=60,
        online=True,
        alive=True,
        in_combat=in_combat,
        eligible=True,
        race=race,
        map_id=map_id,
        x=x,
        y=y,
        home_map=home_map,
        home_x=home_x,
        home_y=home_y,
        raid_map=raid_map,
        free_slots=free_slots,
        bag_slots=60,
        carried=(item,),
        plan_sales=plan_sales,
        vendors=vendors,
    )


def _refused_any(
    name: str, action: str, age: int = 10, row_id: int = 10
) -> guildjobs.Recent:
    return guildjobs.Recent(
        name=name,
        action=action,
        age_minutes=age,
        status="error",
        walk=True,
        refusal=OTHER_SIDE,
        reason=OTHER_SIDE,
        retryable=False,
        row_id=row_id,
        command="walk-to-vendor any max:20000",
        result=json.dumps(
            {"outcome": "refused", "reason": OTHER_SIDE, "retryable": False}
        ),
    )


def _refused_spawn(
    name: str, action: str, spawn: int, age: int = 5, row_id: int = 20
) -> guildjobs.Recent:
    cmd = "walk-to-spawn creature:%d near:6 max:20000" % spawn
    return guildjobs.Recent(
        name=name,
        action=action,
        age_minutes=age,
        status="error",
        walk=True,
        refusal=SPAWN_OTHER_SIDE,
        reason=SPAWN_OTHER_SIDE,
        retryable=False,
        spawn=spawn,
        row_id=row_id,
        command=cmd,
        result=json.dumps(
            {"outcome": "refused", "reason": SPAWN_OTHER_SIDE, "retryable": False}
        ),
    )


def _spot(
    spawn: int,
    x: float,
    y: float,
    *,
    map_id: int = 0,
    enemy_group: int = ENEMY_ALLIANCE,
) -> guildjobs.Spot:
    return guildjobs.Spot(
        kind="creature",
        spawn=spawn,
        map_id=map_id,
        x=x,
        y=y,
        name="Vendor %d" % spawn,
        near=int(guildjobs.BANKER_NEAR),
        enemy_group=enemy_group,
    )


class SaleVendorFallback(unittest.TestCase):
    def test_all_three_sale_steps_pick_nearest_unrefused_own_side_vendor(self):
        # Enemy vendor is closest (100y), refused Horde vendor is 200y,
        # unrefused Horde vendor is 500y, other-continent vendor is 10y.
        vendors = (
            _spot(111, 100.0, 0.0, map_id=0, enemy_group=ENEMY_HORDE),
            _spot(222, 200.0, 0.0, map_id=0, enemy_group=ENEMY_ALLIANCE),
            _spot(333, 500.0, 0.0, map_id=0, enemy_group=ENEMY_ALLIANCE),
            _spot(444, 10.0, 0.0, map_id=1, enemy_group=ENEMY_ALLIANCE),
        )
        m = _member(vendors=vendors, plan_sales=(_carried(101),))
        self.assertTrue(situation.deals_with(ENEMY_ALLIANCE, m.race))
        self.assertFalse(situation.deals_with(ENEMY_HORDE, m.race))

        with guildjobs.sale_policy(LETS_GO):
            # 1. _sell_step
            rec_sell = (
                _refused_any("Jawless", "sell", age=15, row_id=1),
                _refused_spawn("Jawless", "sell", 222, age=5, row_id=2),
            )
            step = guildjobs._sell_step(m, None, 20000.0, rec_sell)
            self.assertIsNotNone(step)
            self.assertEqual(step.action, "sell")
            self.assertEqual(step.walk.kind, "job")
            self.assertIn("walk-to-spawn creature:333", step.walk.command)
            self.assertIsNone(guildjobs.bridge_hold(m, step, rec_sell))

            # 2. _seat_sell_step
            rec_seat = (
                _refused_any("Jawless", guildjobs.SEAT_SELL_ACTION, age=15, row_id=3),
                _refused_spawn(
                    "Jawless", guildjobs.SEAT_SELL_ACTION, 222, age=5, row_id=4
                ),
            )
            seat_step = guildjobs._seat_sell_step(m, None, 20000.0, rec_seat)
            self.assertIsNotNone(seat_step)
            self.assertEqual(seat_step.action, guildjobs.SEAT_SELL_ACTION)
            self.assertEqual(seat_step.walk.kind, "job")
            self.assertIn("walk-to-spawn creature:333", seat_step.walk.command)
            self.assertIsNone(guildjobs.bridge_hold(m, seat_step, rec_seat))

            # 3. _room_vendor_step
            rec_room = (
                _refused_any("Jawless", guildjobs.ROOM_ACTION, age=15, row_id=5),
                _refused_spawn("Jawless", guildjobs.ROOM_ACTION, 222, age=5, row_id=6),
            )
            room_step = guildjobs._room_vendor_step(
                m, "Jawless makes room", (_carried(101),), 20000.0, rec_room
            )
            self.assertIsNotNone(room_step)
            self.assertEqual(room_step.action, guildjobs.ROOM_ACTION)
            self.assertEqual(room_step.walk.kind, "job")
            self.assertIn("walk-to-spawn creature:333", room_step.walk.command)
            self.assertIsNone(guildjobs.bridge_hold(m, room_step, rec_room))

    def test_falls_back_to_hearth_when_no_friendly_vendor_left_and_not_held_by_retrygate(
        self,
    ):
        vendors = (_spot(222, 200.0, 0.0, map_id=0, enemy_group=ENEMY_ALLIANCE),)
        m = _member(vendors=vendors, home_map=0, home_x=3000.0, home_y=3000.0)
        recent = (
            _refused_any("Jawless", "sell", age=15, row_id=1),
            _refused_spawn("Jawless", "sell", 222, age=5, row_id=2),
        )
        with guildjobs.sale_policy(LETS_GO):
            step = guildjobs._full_bags_first(m, None, recent, 20000.0)
        self.assertIsNotNone(step)
        self.assertEqual(step.action, "hearth")
        self.assertEqual(step.rows[0].kind, "hearth")
        self.assertIsNone(guildjobs.bridge_hold(m, step, recent))

    def test_raid_seat_bound_off_continent_stays_and_logs_one_line(self):
        # Jawless on Eastern Kingdoms (map 0 = raid_map) with hearth on Kalimdor (map 1).
        m = _member(
            map_id=0,
            home_map=1,
            home_x=1500.0,
            home_y=-4400.0,
            raid_map=0,
            vendors=(_spot(111, 100.0, 0.0, map_id=0, enemy_group=ENEMY_HORDE),),
        )
        recent = (_refused_any("Jawless", "sell", age=15, row_id=1),)
        result = guildjobs.plan([m], sale_ok=LETS_GO, recent=recent, cap=20000.0)
        self.assertEqual(result.steps, ())
        self.assertTrue(
            any(
                "keeps to its raid continent" in note and "Jawless" in note
                for note in result.notes
            ),
            result.notes,
        )

    def test_never_fires_in_combat_in_instance_or_when_busy_for_raid(self):
        vendors = (_spot(333, 500.0, 0.0, map_id=0, enemy_group=ENEMY_ALLIANCE),)
        recent = (_refused_any("Jawless", "sell", age=15, row_id=1),)

        # In combat: no fallback step.
        combat_m = _member(in_combat=True, vendors=vendors)
        with guildjobs.sale_policy(LETS_GO):
            self.assertIsNone(guildjobs._sell_step(combat_m, None, 20000.0, recent))

        # Inside a dungeon run (map_id=34 Stockades, not in the open): no fallback step.
        run_m = _member(map_id=34, vendors=vendors)
        with guildjobs.sale_policy(LETS_GO):
            self.assertIsNone(guildjobs._sell_step(run_m, None, 20000.0, recent))

        # Called for a raid (busy set): guildjobs.plan plans nothing for Jawless.
        ready_m = _member(vendors=vendors)
        result = guildjobs.plan(
            [ready_m], sale_ok=LETS_GO, recent=recent, busy={"Jawless"}, cap=20000.0
        )
        self.assertEqual(result.steps, ())

    def test_plan_emits_fallback_vendor_and_hearth_despite_six_hour_hold(self):
        vendors = (_spot(333, 500.0, 0.0, map_id=0, enemy_group=ENEMY_ALLIANCE),)
        m = _member(vendors=vendors, home_map=0, home_x=3000.0, home_y=3000.0)
        refused_any = (_refused_any("Jawless", "sell", age=10, row_id=1),)
        self.assertTrue(guildjobs.needs_vendor_fallback(m, refused_any))
        self.assertFalse(guildjobs.needs_vendor_fallback(m, ()))

        res_a = guildjobs.plan([m], sale_ok=LETS_GO, recent=refused_any, cap=20000.0)
        self.assertEqual(len(res_a.steps), 1)
        self.assertEqual(res_a.steps[0].action, "sell")
        self.assertIn("walk-to-spawn creature:333", res_a.steps[0].walk.command)

        refused_both = refused_any + (
            _refused_spawn("Jawless", "sell", 333, age=5, row_id=2),
        )
        res_b = guildjobs.plan([m], sale_ok=LETS_GO, recent=refused_both, cap=20000.0)
        self.assertEqual(len(res_b.steps), 1)
        self.assertEqual(res_b.steps[0].action, "hearth")

    def test_died_on_the_way_marks_spawn_refused_and_moves_to_next_vendor(self):
        vendors = (
            _spot(222, 200.0, 0.0, map_id=0, enemy_group=ENEMY_ALLIANCE),
            _spot(333, 500.0, 0.0, map_id=0, enemy_group=ENEMY_ALLIANCE),
        )
        m = _member(vendors=vendors)
        for death_reason in (
            "died on the way to the spawn",
            "died on the way to the vendor",
        ):
            died_row = guildjobs.Recent(
                name="Jawless",
                action="sell",
                age_minutes=5,
                status="error",
                walk=True,
                refusal=death_reason,
                reason=death_reason,
                retryable=False,
                spawn=222,
                row_id=20,
                command="walk-to-spawn creature:222 near:6 max:20000",
                result=json.dumps({"outcome": "refused", "reason": death_reason}),
            )
            recent = (_refused_any("Jawless", "sell", age=15, row_id=10), died_row)
            self.assertIn(222, guildjobs._refused_vendor_spawns("Jawless", recent))
            self.assertFalse(guildjobs._sale_cooling(m, "sell", recent))
            with guildjobs.sale_policy(LETS_GO):
                step = guildjobs._full_bags_first(m, None, recent, 20000.0)
            self.assertIsNotNone(step, death_reason)
            self.assertIn("walk-to-spawn creature:333", step.walk.command)

    def test_realm_full_or_other_failure_keeps_ordinary_cooldown(self):
        vendors = (
            _spot(222, 200.0, 0.0, map_id=0, enemy_group=ENEMY_ALLIANCE),
            _spot(333, 500.0, 0.0, map_id=0, enemy_group=ENEMY_ALLIANCE),
        )
        m = _member(vendors=vendors)
        realm_full = "the realm has as many far walks under way as it allows"
        for other_reason in (realm_full, "character is in combat"):
            other_row = guildjobs.Recent(
                name="Jawless",
                action="sell",
                age_minutes=2,
                status="error",
                walk=True,
                refusal=other_reason,
                reason=other_reason,
                retryable=True,
                spawn=222,
                row_id=20,
                command="walk-to-spawn creature:222 near:6 max:20000",
                result=json.dumps(
                    {"outcome": "refused", "reason": other_reason, "retryable": True}
                ),
            )
            recent = (_refused_any("Jawless", "sell", age=15, row_id=10), other_row)
            self.assertTrue(guildjobs._sale_cooling(m, "sell", recent), other_reason)
            self.assertNotIn(222, guildjobs._refused_vendor_spawns("Jawless", recent))
            with guildjobs.sale_policy(LETS_GO):
                self.assertIsNone(guildjobs._full_bags_first(m, None, recent, 20000.0))

    def test_normal_path_unchanged_without_refusal_or_after_served_sale(self):
        vendors = (_spot(333, 500.0, 0.0, map_id=0, enemy_group=ENEMY_ALLIANCE),)
        m = _member(vendors=vendors)
        served_after = (
            guildjobs.Recent(
                name="Jawless",
                action="sell",
                age_minutes=2,
                status="applied",
                walk=False,
                row_id=99,
            ),
            _refused_any("Jawless", "sell", age=15, row_id=1),
        )
        with guildjobs.sale_policy(LETS_GO):
            step = guildjobs._sell_step(m, None, 20000.0, ())
            self.assertEqual(step.walk.kind, "buy")
            self.assertIn("walk-to-vendor any", step.walk.command)

            step2 = guildjobs._sell_step(m, None, 20000.0, served_after)
            self.assertEqual(step2.walk.kind, "buy")
            self.assertIn("walk-to-vendor any", step2.walk.command)


def _stalled(action: str, spawn: int, age: int = 30, row_id: int = 10, **facts):
    """A `walk-to-vendor any` that stopped on its way to vendor `spawn`."""
    row = {
        "id": row_id,
        "target_name": "Jawless",
        "command": "walk-to-vendor any max:20000",
        "source": guildjobs.source_for(action + "-walk", "Jawless"),
        "status": "unchanged",
        "age": age,
        "vendor_spawn": spawn,
        "result": '{"outcome":"stalled","reason":"%s"}' % STALL,
    }
    return guildjobs.recent_from_rows([dict(row, **facts)])[0]


def _road(spawn: int, x: float):
    """A walk to vendor `spawn` at (x, 0) that did not arrive in its time."""
    return guildjobs.Recent(
        name="Jawless",
        action=guildjobs.SEAT_SELL_ACTION,
        age_minutes=30,
        status="unchanged",
        walk=True,
        reason="did not reach the spawn in time",
        spawn=spawn,
        row_id=20,
        command="walk-to-spawn creature:%d near:6 max:20000" % spawn,
        walk_route=(0, (0.0, 0.0, 0.0), (x, 0.0, 0.0)),
        end_age=25,
    )


class AnotherVendorAfterAStall(unittest.TestCase):
    """A walk that stopped short of a vendor (a cliff, a floor above) goes to
    another one next, not to the same one again (#3731)."""

    VENDORS = (
        _spot(222, 20.0, 0.0),
        _spot(333, 500.0, 0.0),
        _spot(111, 100.0, 0.0, enemy_group=ENEMY_HORDE),
    )
    SEAT = guildjobs.SEAT_SELL_ACTION

    def walk(self, *recent, vendors=VENDORS):
        m = _member(vendors=vendors, plan_sales=(_carried(101),))
        with guildjobs.sale_policy(LETS_GO):
            step = guildjobs._seat_sell_step(m, None, 20000.0, recent)
        return m, step

    def test_the_next_walk_names_the_nearest_other_vendor(self):
        for action in (self.SEAT, "sell", guildjobs.ROOM_ACTION):
            with self.subTest(stalled_in=action):
                _, step = self.walk(_stalled(action, 222))
                self.assertIn("walk-to-spawn creature:333", step.walk.command)

    def test_its_vendors_are_read(self):
        m = _member()
        self.assertTrue(guildjobs.needs_vendor_fallback(m, (_stalled(self.SEAT, 222),)))
        self.assertFalse(guildjobs.needs_vendor_fallback(m, ()))

    def test_a_row_of_stalls_does_not_hold_the_other_vendor(self):
        rows = [_stalled(self.SEAT, 222, 30 + 40 * n, 50 - n) for n in range(5)]
        m, step = self.walk(*rows)
        self.assertIsNone(guildjobs.bridge_hold(m, step, rows))

    def test_the_pause_after_a_stall_stays(self):
        recent = (_stalled(self.SEAT, 222, age=2),)
        self.assertTrue(guildjobs._sale_cooling(_member(), self.SEAT, recent))

    def test_with_no_other_vendor_it_asks_as_before_and_burns_no_hearth(self):
        _, step = self.walk(_stalled(self.SEAT, 222), vendors=self.VENDORS[:1])
        self.assertEqual(step.walk.command, "walk-to-vendor any max:20000")

    def test_a_vendor_whose_road_rests_is_passed_over(self):
        """Stopped short of 222, then of 333 as well: the walk to 333 rests for
        hours from where the seat stands, so the next one is asked."""
        vendors = (_spot(222, 20.0, 0.0), _spot(333, 5000.0, 0.0))
        failed = _road(333, 5000.0)
        near = _member(vendors=(*vendors, _spot(444, 7000.0, 0.0)))
        near = dataclasses.replace(near, z=0.0)
        recent = (failed, _stalled(self.SEAT, 222, age=60))
        self.assertEqual(
            guildjobs._fallback_vendor_spot(near, recent, 20000.0).spawn, 444
        )
        moved = dataclasses.replace(near, x=-4000.0)
        self.assertEqual(
            guildjobs._fallback_vendor_spot(moved, recent, 20000.0).spawn, 333
        )

    def test_after_a_sale_or_six_hours_any_vendor_will_do(self):
        sold = guildjobs.Recent("Jawless", self.SEAT, 5, status="applied", row_id=99)
        old = _stalled(self.SEAT, 222, age=361)
        for recent in ((sold, _stalled(self.SEAT, 222)), (old,)):
            with self.subTest(recent=recent):
                _, step = self.walk(*recent)
                self.assertIn("walk-to-vendor any", step.walk.command)

    def test_another_ending_or_an_unread_vendor_changes_nothing(self):
        fight = {"result": '{"reason":"entered combat on the way to the vendor"}'}
        for row in (
            _stalled(self.SEAT, 222, **fight),
            _stalled(self.SEAT, 222, vendor_spawn=None),
        ):
            with self.subTest(row=row):
                _, step = self.walk(row)
                self.assertIn("walk-to-vendor any", step.walk.command)


if __name__ == "__main__":
    unittest.main()
