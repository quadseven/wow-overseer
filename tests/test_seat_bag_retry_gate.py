"""A raid seat's bag loop and the shared retry gate (#2611).

On 2026-12-22 at 09:41 a raid seat's walk to a banker was refused for good, "the
way to the spawn crosses the other side's ground". At 10:48 the plan sent it to
another banker, and the bridge's gate stopped that walk with 293 minutes left:
the gate keyed on the source, not on the banker. The step had been counted
against the guild's bag steps and wrote nothing, and no rung below it was
planned. The rows here are that refusal and its like, with an invented holder.
"""

import asyncio
import json
import unittest
from dataclasses import replace
from unittest import mock

import classquest
import guildcorps
import guildjobs
import retrygate
from test_guild_seat_bags import SEAT, carried, seat
from test_guildjobs import only_step, plan
from test_guildsocial_bridge import bridge

OTHER_SIDE = "the way to the spawn crosses the other side's ground"
FLYING = "character is on a flight path"
NO_VENDOR = "did not reach the vendor in time"
NEAR = guildjobs.Spot("creature", 777, 0, -9010.0, 110.0, name="Near Banker")
AWAY = guildjobs.Spot("creature", 888, 0, -9100.0, 150.0, name="Other Banker")
BANK_WALK = guildjobs.SEAT_BANK_ACTION + "-walk"
SELL_WALK = guildjobs.SEAT_SELL_ACTION + "-walk"


def refused(action, command, ages, reason, lasting=False):
    """A seat's refused rows, as both the plan and the bridge read them."""
    return [
        {
            "id": 90000 - 10 * age,
            "target_name": SEAT,
            "source": guildjobs.source_for(action, SEAT),
            "command": command,
            "status": "error",
            "age": age,
            "result": json.dumps(
                {"reason": reason, "retryable": not lasting, "ground": "x" * 500},
                separators=(",", ":"),
            ),
        }
        for age in ages
    ]


def walk_to(banker):
    (step,) = plan([banks(banker)]).steps
    return step.walk.command


def banks(banker=NEAR, **over):
    return seat(plan_bank=(carried(5, item_class=12),), banker=banker, **over)


def sells(**over):
    return seat(plan_sales=(carried(1, sell_price=40),), **over)


def recent(rows):
    """The rows as the plan reads them: the head of each result only."""
    return guildjobs.recent_from_rows(
        [{**r, "result": r["result"][:400]} for r in rows]
    )


def planned(member, rows, **kw):
    return plan([member], recent=recent(rows), **kw)


def action_of(result, name=SEAT):
    return getattr(only_step(result, name), "action", "")


def bridge_holds(step, rows):
    """The bridge's own answer for `step`, with `rows` as its command log."""

    def read(holder, source, command=None):
        found = [
            r
            for r in rows
            if (r["target_name"], r["source"]) == (holder, source)
            and command in (None, r["command"])
        ]
        return sorted(found, key=lambda r: -r["id"])[: retrygate.ROWS_READ]

    runner = bridge.Bridge.__new__(bridge.Bridge)
    with (
        mock.patch.object(bridge, "_retry_rows", read),
        mock.patch.object(bridge, "_retry_rows_of", read),
        mock.patch.object(bridge, "_crossings_held", dict),
    ):
        return asyncio.run(runner._retry_held("guild jobs", step))


# Five sales walks in a row that ended on the way: the gate gives up for hours.
NO_SALE = refused(SELL_WALK, "walk-to-vendor any", range(25, 150, 25), NO_VENDOR)


class ARefusedBanker(unittest.TestCase):
    def test_another_banker_is_asked_at_once(self):
        rows = refused(BANK_WALK, walk_to(NEAR), [67], OTHER_SIDE, lasting=True)
        step = only_step(planned(banks(AWAY), rows), SEAT)
        self.assertEqual(step.action, guildjobs.SEAT_BANK_ACTION)
        self.assertFalse(bridge_holds(step, rows))

    def test_the_same_banker_waits_as_long_as_before(self):
        step = only_step(plan([banks()]), SEAT)
        for age, waits in ((180, True), (359, True), (361, False)):
            with self.subTest(age=age):
                rows = refused(
                    BANK_WALK, step.walk.command, [age], OTHER_SIDE, lasting=True
                )
                self.assertEqual(bridge_holds(step, rows), waits)
                self.assertEqual(
                    action_of(planned(banks(), rows)) == guildjobs.SEAT_BANK_ACTION,
                    not waits,
                )

    def test_the_same_banker_with_another_distance_cap_waits_too(self):
        step = only_step(plan([banks()]), SEAT)
        near = step.walk.command.split(" max:")[0]
        rows = refused(BANK_WALK, near + " max:123", [180], OTHER_SIDE, lasting=True)
        self.assertNotEqual(rows[0]["command"], step.walk.command)
        self.assertTrue(bridge_holds(step, rows))
        asked = action_of(planned(banks(), rows))
        self.assertNotEqual(asked, guildjobs.SEAT_BANK_ACTION)

    def test_a_refusal_about_the_seat_holds_every_banker(self):
        rows = refused(BANK_WALK, walk_to(NEAR), range(35, 185, 30), FLYING)
        for banker in (NEAR, AWAY):
            with self.subTest(banker=banker.name):
                step = only_step(plan([banks(banker)]), SEAT)
                self.assertTrue(bridge_holds(step, rows))
                self.assertNotEqual(
                    action_of(planned(banks(banker), rows)),
                    guildjobs.SEAT_BANK_ACTION,
                )


class AHeldRung(unittest.TestCase):
    def test_a_held_sale_lets_the_seat_bank(self):
        both = banks(plan_sales=(carried(1, sell_price=40),))
        self.assertEqual(action_of(plan([both])), guildjobs.SEAT_SELL_ACTION)
        step = only_step(planned(both, NO_SALE), SEAT)
        self.assertEqual(step.action, guildjobs.SEAT_BANK_ACTION)
        self.assertFalse(bridge_holds(step, NO_SALE))

    def test_a_held_destroy_lets_the_seat_sell(self):
        rows = refused(
            guildjobs.SEAT_DESTROY_ACTION,
            "destroy guid:3 count:1",
            range(25, 150, 25),
            "item is a quest item",
        )
        both = sells(plan_destroy=(carried(4),))
        self.assertEqual(action_of(plan([both])), guildjobs.SEAT_DESTROY_ACTION)
        # Another stack than the refused one: the bridge holds that step too.
        self.assertTrue(bridge_holds(only_step(plan([both]), SEAT), rows))
        self.assertEqual(action_of(planned(both, rows)), guildjobs.SEAT_SELL_ACTION)

    def test_another_stacks_destroy_waits_no_longer_than_at_the_bridge(self):
        """One stack refused for its own sake: once past the loop's own clock
        of 20 minutes, the plan asks for another stack in the same minute as
        the bridge lets it go. After one refusal that is at once, after five
        in a row it is three hours."""
        other = seat(plan_destroy=(carried(4),))
        step = only_step(plan([other]), SEAT)
        self.assertEqual(step.action, guildjobs.SEAT_DESTROY_ACTION)
        for count, newest, waits in (
            (1, 21, False),
            (4, 39, True),
            (4, 40, False),
            (5, 179, True),
            (5, 180, False),
        ):
            with self.subTest(refusals=count, newest=newest):
                rows = refused(
                    guildjobs.SEAT_DESTROY_ACTION,
                    "destroy guid:3 count:1",
                    range(newest, newest + 25 * count, 25),
                    "item is a quest item",
                )
                self.assertEqual(bridge_holds(step, rows), waits)
                asked = action_of(planned(other, rows))
                self.assertEqual(asked != guildjobs.SEAT_DESTROY_ACTION, waits)

    def test_the_hold_is_said_once_with_seat_and_reason(self):
        runner = bridge.Bridge.__new__(bridge.Bridge)
        for minutes in (0, 5):
            rows = [{**r, "age": r["age"] + minutes} for r in NO_SALE]
            result = planned(sells(), rows)
            ((holder, source, hold),) = result.bag_holds
            self.assertEqual(holder, SEAT)
            self.assertNotEqual(action_of(result), guildjobs.SEAT_SELL_ACTION)
            with self.assertLogs(bridge.log, level="DEBUG") as said:
                bridge._say_retry_hold(runner, "guild jobs", holder, source, hold)
            (record,) = said.records
            self.assertEqual(record.levelname, "DEBUG" if minutes else "INFO")
            self.assertIn(
                "%s gives up on guildjobs:seat-sell-walk" % SEAT, said.output[0]
            )
            self.assertIn(NO_VENDOR, said.output[0])
        self.assertEqual(plan([sells()]).bag_holds, ())

    def test_it_takes_none_of_the_guilds_bag_steps(self):
        # The held seat is planned first; the guild has one sale turn.
        other = replace(sells(), name="Zzog", level=59)
        with mock.patch.object(guildjobs, "SEAT_SELL_STEPS_PER_GUILD", 1):
            free = plan([sells(), other])
            held = plan([sells(), other], recent=recent(NO_SALE))
        self.assertEqual(action_of(free), guildjobs.SEAT_SELL_ACTION)
        self.assertNotEqual(action_of(free, "Zzog"), guildjobs.SEAT_SELL_ACTION)
        self.assertNotEqual(action_of(held), guildjobs.SEAT_SELL_ACTION)
        self.assertEqual(action_of(held, "Zzog"), guildjobs.SEAT_SELL_ACTION)


class ThePlanAndTheBridge(unittest.TestCase):
    def test_they_answer_alike_for_every_history(self):
        """Mixed histories of two bankers, past what one read of the source
        returns, so the command's own rows count."""
        near, away = walk_to(NEAR), walk_to(AWAY)
        histories = (
            [],
            refused(BANK_WALK, near, [40], OTHER_SIDE, lasting=True),
            refused(BANK_WALK, away, [40], OTHER_SIDE, lasting=True),
            refused(BANK_WALK, near, range(200, 320, 30), FLYING)
            + refused(BANK_WALK, away, [40], FLYING),
            refused(BANK_WALK, near, [350], OTHER_SIDE, lasting=True)
            + refused(BANK_WALK, away, range(35, 280, 35), OTHER_SIDE, lasting=True),
            refused(BANK_WALK, near, [350], FLYING)
            + [
                {**r, "status": "applied", "result": "{}"}
                for r in refused(BANK_WALK, away, [40], "")
            ],
        )
        seen = set()
        for banker in (NEAR, AWAY):
            step = only_step(plan([banks(banker)]), SEAT)
            for rows in histories:
                with self.subTest(banker=banker.name, rows=len(rows)):
                    hold = guildjobs.bridge_hold(banks(banker), step, recent(rows))
                    held = hold is not None
                    self.assertEqual(held, bridge_holds(step, rows))
                    seen.add(held)
        self.assertEqual(seen, {True, False})

    def test_the_later_of_two_rows_of_one_minute_decides(self):
        step = only_step(plan([banks()]), SEAT)
        (error,) = refused(BANK_WALK, step.walk.command, [40], OTHER_SIDE, lasting=True)
        landed = {**error, "status": "applied", "result": "{}"}
        for later, held in ((error, True), (landed, False)):
            earlier = landed if later is error else error
            rows = [{**earlier, "id": 1}, {**later, "id": 2}]
            with self.subTest(later=later["status"]):
                hold = guildjobs.bridge_hold(banks(), step, recent(rows))
                self.assertEqual(hold is not None, held)
                self.assertEqual(bridge_holds(step, rows), held)

    def test_a_crossing_counts_the_refusals_the_bridge_counts(self):
        """A class quest's crossing has no refusals about its target. The plan
        also counted older refusals of the same crossing, past the six rows
        the bridge reads, and held it for hours when the bridge let it go."""
        ride, other = "cross-to-map map:1", "cross-to-map map:0"
        (full,) = guildjobs.FULL_REALM
        action = classquest.CROSS_ACTION
        rows = (
            refused(action, ride, [21], NO_VENDOR)
            + refused(action, other, range(30, 55, 5), full)
            + refused(action, ride, range(60, 100, 10), NO_VENDOR)
        )
        row = guildcorps.Row("quest", ride, "", guildjobs.source_for(action, SEAT))
        step = guildcorps.Step(SEAT, classquest.ACTION, 1, "crosses", rows=(row,))
        self.assertFalse(bridge_holds(step, rows))
        self.assertEqual(guildjobs.retry_held(seat(), step, recent(rows)), "")
        # The bridge's own six rows still hold it.
        five = refused(action, ride, range(21, 71, 10), NO_VENDOR)
        self.assertTrue(bridge_holds(step, five))
        self.assertIn("gives up", guildjobs.retry_held(seat(), step, recent(five)))


if __name__ == "__main__":
    unittest.main()
