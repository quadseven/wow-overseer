"""A vendor road refused from a place the member has left does not hold it (#4314).

The module's "the way to the nearest vendor crosses the other side's ground" is
about the road from where the member stood, and its row says where that was
(`map` and `from`). The shared retry gate held the walk six hours all the same,
also when the member had long been somewhere else.

The spawn sentence is left as it was: there the target itself lies behind the
other side's ground, so such a walk is refused from a new place too.

The result heads below are the shape the module writes; the names are invented.
"""

import asyncio
import json
import types
import unittest
from unittest import mock

import guildjobs
import retrygate
from test_guildsocial_bridge import bridge

NAME = "Mudfoot"
ANY = "walk-to-vendor any max:20000"
VENDOR_ROAD = "the way to the nearest vendor crosses the other side's ground"
SPAWN_ROAD = "the way to the spawn crosses the other side's ground"
SPAWN = "walk-to-spawn creature:9955 max:20000"
HERE = (0, 2295.18, -5336.04)
SALE = guildjobs.source_for("sell-walk", NAME)
GEAR = guildjobs.source_for("gear", NAME)


def head(reason, asked_from=HERE, **extra):
    out = {"outcome": "refused", "reason": reason, "retryable": False}
    out.update(transient=False, goal="vendor", character=NAME)
    if asked_from is not None:
        spot, x, y = asked_from
        out.update({"map": spot, "from": {"x": x, "y": y, "z": 91.2}})
    out.update(extra)
    return json.dumps(out, separators=(",", ":"))


def row(reason=VENDOR_ROAD, asked_from=HERE, age=20, command=ANY, row_id=1, **extra):
    return {
        "id": row_id,
        "command": command,
        "status": "error",
        "age": age,
        "result": head(reason, asked_from, **extra),
    }


def east(yards, spot=0):
    return (spot, HERE[1] + yards, HERE[2])


def gate(rows, place, source=SALE, command=ANY):
    return guildjobs.retry_hold(source, command, guildjobs.still_there(rows, place))


def recent(place=HERE, action="sell", reason=VENDOR_ROAD, command=ANY, age=20):
    return guildjobs.Recent(
        name=NAME,
        action=action,
        age_minutes=age,
        status="error",
        walk=True,
        refusal=reason,
        reason=reason,
        row_id=age,
        command=command,
        result=head(reason, place),
    )


def member(place):
    spot, x, y = place if place else (0, None, None)
    return guildjobs.Member(
        name=NAME,
        guild="Bonkers",
        role=guildjobs.RAIDER,
        level=60,
        online=True,
        alive=True,
        eligible=True,
        race=5,
        map_id=spot,
        x=x,
        y=y,
        free_slots=0,
        bag_slots=60,
    )


class TheGate(unittest.TestCase):
    def test_a_member_that_left_the_place_is_asked_again(self):
        self.assertIsNone(gate([row()], east(301)))

    def test_another_map_is_another_place(self):
        self.assertIsNone(gate([row()], east(0, spot=1)))

    def test_within_three_hundred_yards_it_holds_as_before(self):
        for yards in (0, 299, 300):
            hold = gate([row()], east(yards))
            self.assertEqual(hold.kind, retrygate.PERMANENT, yards)
            self.assertEqual(hold.minutes_left, retrygate.PERMANENT_MINUTES - 20)

    def test_without_a_place_on_either_side_it_holds_as_before(self):
        self.assertIsNotNone(gate([row()], None))
        self.assertIsNotNone(gate([row(asked_from=None)], east(5000)))

    def test_it_holds_for_every_source_not_only_sales(self):
        self.assertIsNotNone(gate([row()], east(10), GEAR))
        self.assertIsNone(gate([row()], east(900), GEAR))

    def test_a_refusal_about_the_member_holds_wherever_it_stands(self):
        rows = [row("character is dead")]
        self.assertIsNotNone(gate(rows, east(5000), GEAR))

    def test_the_spawn_sentence_holds_wherever_the_member_stands(self):
        rows = [row(SPAWN_ROAD, command=SPAWN)]
        self.assertIsNotNone(gate(rows, east(5000), GEAR, SPAWN))

    def test_an_older_refusal_from_here_still_holds(self):
        rows = [row(age=5, row_id=2), row(asked_from=east(900), age=60)]
        self.assertEqual(gate(rows, east(900)).minutes_left, 300)

    def test_the_place_is_read_from_a_result_cut_at_400(self):
        cut = row(vendor={"name": "x" * 400})
        cut["result"] = cut["result"][:400]
        with self.assertRaises(ValueError):
            json.loads(cut["result"])
        self.assertIsNone(gate([cut], east(900)))
        self.assertIsNotNone(gate([cut], east(9)))


class ThePlan(unittest.TestCase):
    def step(self):
        walk = types.SimpleNamespace(source=SALE, command=ANY)
        return types.SimpleNamespace(action="sell", walk=walk, rows=())

    def test_the_plan_foresees_the_same_answer_as_the_bridge(self):
        for yards, held in ((10, True), (900, False)):
            hold = guildjobs.bridge_hold(member(east(yards)), self.step(), [recent()])
            self.assertEqual(hold is not None, held, yards)

    def test_the_plan_goes_back_to_the_nearest_vendor(self):
        for action in sorted(guildjobs.SALE_FALLBACK_ACTIONS):
            rows = [recent(action=action)]
            step = self.step()
            self.assertIs(
                guildjobs._sale_vendor_fallback(
                    member(east(900)), action, step, rows, 20000
                ),
                step,
                action,
            )
            self.assertFalse(
                guildjobs.needs_vendor_fallback(member(east(900)), rows), action
            )
            self.assertTrue(
                guildjobs.needs_vendor_fallback(member(east(10)), rows), action
            )

    def test_a_member_that_left_does_not_wait_out_the_sale_cooldown(self):
        self.assertFalse(
            guildjobs._sale_cooling(member(east(900)), "sell", [recent(age=5)])
        )

    def test_a_member_whose_place_is_unread_keeps_the_fallback(self):
        self.assertTrue(
            guildjobs._vendor_other_side_refused(member(None), "sell", [recent()])
        )


class TheBridge(unittest.TestCase):
    def held(self, rows, positions):
        walk = types.SimpleNamespace(source=SALE, command=ANY)
        step = types.SimpleNamespace(holder=NAME, walk=walk, rows=())
        runner = types.SimpleNamespace()
        with (
            mock.patch.object(bridge, "_retry_rows", return_value=rows),
            mock.patch.object(bridge, "_retry_rows_of", return_value=[]),
            mock.patch.object(bridge, "_fetch_positions", **positions) as read,
        ):
            answer = asyncio.run(bridge.Bridge._retry_held(runner, "guild jobs", step))
        return answer, read.call_count

    @staticmethod
    def at(place):
        spot, x, y = place
        return {"return_value": {NAME: {"map_id": spot, "pos_x": x, "pos_y": y}}}

    def test_it_reads_where_the_member_stands(self):
        self.assertEqual(self.held([row()], self.at(east(900))), (False, 1))
        self.assertEqual(self.held([row()], self.at(east(10))), (True, 1))

    def test_a_member_not_in_the_world_is_held_as_before(self):
        self.assertEqual(self.held([row()], {"return_value": {}}), (True, 1))

    def test_a_failed_position_read_holds_as_before(self):
        failed = {"side_effect": bridge.pymysql.err.OperationalError(2013, "lost")}
        with self.assertLogs("wow-overseer", "WARNING"):
            self.assertEqual(self.held([row()], failed), (True, 1))

    def test_no_position_is_read_when_no_refusal_is_about_the_place(self):
        rows = [row("character is dead")]
        self.assertEqual(self.held(rows, self.at(HERE)), (True, 0))


if __name__ == "__main__":
    unittest.main()
