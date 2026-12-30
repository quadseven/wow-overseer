"""The vault's vendor and give decisions are carried out (#2602).

`bankforecast` decided "give" and "vendor" for 37 of one vault's stacks and
22 of the other's and logged them as the plan only. Only a stack listed for
the house or a crafter's reagent ever left, so the vault only filled.
`plan_surplus_withdrawals` takes the vendor stacks (and a give by the member
it is for) with the same `bank withdraw-item` verb.
"""

import pathlib
import re
import sys
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bag_pressure  # noqa: E402
import bankforecast as bf  # noqa: E402
import itemplan  # noqa: E402
import jev_activity  # noqa: E402
from test_bank_withdraw import CAVE_RIGHTS, right  # noqa: E402
from test_family_economy_parity import FAKE_ASYNCIO, _load  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parents[1]


def stack(guid, count=5, entry=2589, tab=0):
    return bf.Stack(guid, entry, count, tab)


def vendor(guid, count=5, worth=500, item_class=7, quality=1, kind=bf.SURPLUS):
    return bf.Decision(
        stack(guid, count),
        "Junk",
        bf.VENDOR,
        kind,
        "past the target",
        worth=worth,
        item_class=item_class,
        quality=quality,
    )


def give(guid, taker, count=5):
    return bf.Decision(
        stack(guid, count), "Silk", bf.GIVE, bf.NOW, "a rung eats it", taker=taker
    )


def keep(guid, kind=bf.NOW):
    return bf.Decision(stack(guid), "Linen", bf.KEEP, kind, "needed")


def forecast(*decisions):
    line = bf.Line(
        entry=1,
        item="x",
        vault=0,
        stacks=len(decisions),
        held=0,
        target=0,
        kind=bf.SURPLUS,
        why="",
        decisions=tuple(decisions),
    )
    return bf.Forecast(lines=(line,))


def takers(free=None, rights=CAVE_RIGHTS):
    return bf.withdrawers(rights, free or {"Grug": 30, "Og": 30})


def guids(taken):
    return [w.stack.guid for w in taken]


class AVendorStackIsTaken(unittest.TestCase):
    def test_a_vendor_stack_is_planned_for_a_member_with_room_and_the_right(self):
        taken = bf.plan_surplus_withdrawals(forecast(vendor(1)), takers())
        self.assertEqual([1], guids(taken))
        self.assertEqual("Grug", taken[0].character)
        self.assertEqual(bf.WITHDRAW_SOURCE, taken[0].source)
        self.assertEqual("bank withdraw-item guid:1 tab:0", taken[0].command)
        self.assertIn("to sell to a vendor", taken[0].line)

    def test_the_biggest_pile_goes_first(self):
        taken = bf.plan_surplus_withdrawals(
            forecast(vendor(1, count=2), vendor(2, count=9), vendor(3, count=5)),
            takers(),
        )
        self.assertEqual([2, 3, 1], guids(taken))

    def test_a_member_without_room_takes_nothing(self):
        free = {"Grug": bf.WITHDRAW_KEEP_FREE, "Og": 30}
        self.assertEqual(
            (), bf.plan_surplus_withdrawals(forecast(vendor(1)), takers(free))
        )

    def test_a_visit_takes_at_most_the_visit_limit(self):
        many = forecast(*(vendor(i) for i in range(1, 20)))
        taken = bf.plan_surplus_withdrawals(many, takers())
        self.assertEqual(bf.WITHDRAW_VISIT_STACKS, len(taken))

    def test_a_rank_with_no_withdraw_right_takes_nothing(self):
        only_og = (right("Og", 1, 0, 3),)
        self.assertEqual(
            (),
            bf.plan_surplus_withdrawals(forecast(vendor(1)), takers(rights=only_og)),
        )

    def test_withdrawals_already_planned_count_against_the_visit(self):
        house = [
            bf.Withdrawal("Grug", stack(100 + i), "Linen", 700)
            for i in range(bf.WITHDRAW_VISIT_STACKS)
        ]
        taken = bf.plan_surplus_withdrawals(
            forecast(vendor(1)), takers(), planned=house
        )
        self.assertEqual((), taken)

    def test_a_stack_already_planned_is_not_named_twice(self):
        house = [bf.Withdrawal("Grug", stack(1), "Linen", 700)]
        taken = bf.plan_surplus_withdrawals(
            forecast(vendor(1), vendor(2)), takers(), planned=house
        )
        self.assertEqual([2], guids(taken))

    def test_an_entry_with_a_withdrawn_stack_still_waiting_is_not_taken_again(self):
        taken = bf.plan_surplus_withdrawals(
            forecast(vendor(1)), takers(), pending=frozenset({2589})
        )
        self.assertEqual((), taken)


class WhatIsNeverTakenOut(unittest.TestCase):
    def test_a_kept_stack_is_never_withdrawn(self):
        kept = forecast(
            keep(1, bf.NOW),
            keep(2, bf.LATER),
            keep(3, bf.RAID),
            keep(4, bf.UNJUDGED),
        )
        self.assertEqual((), bf.plan_surplus_withdrawals(kept, takers()))

    def test_a_surplus_uncommon_recipe_under_confirm_value_is_withdrawn(self):
        recipe = forecast(vendor(1, item_class=bf.ITEM_CLASS_RECIPE, quality=2))
        self.assertEqual([1], guids(bf.plan_surplus_withdrawals(recipe, takers())))

    def test_a_rare_recipe_is_never_taken_out_to_be_sold(self):
        rare_recipe = forecast(vendor(1, item_class=bf.ITEM_CLASS_RECIPE, quality=3))
        self.assertEqual((), bf.plan_surplus_withdrawals(rare_recipe, takers()))

    def test_a_raid_reserve_marked_vendor_is_still_left_alone(self):
        raid = forecast(vendor(1, kind=bf.RAID))
        self.assertEqual((), bf.plan_surplus_withdrawals(raid, takers()))

    def test_a_dear_stack_waits_for_the_confirm_gate(self):
        dear = forecast(vendor(1, worth=itemplan.CONFIRM_VALUE))
        self.assertEqual((), bf.plan_surplus_withdrawals(dear, takers()))
        cheap = forecast(vendor(1, worth=itemplan.CONFIRM_VALUE - 1))
        self.assertEqual([1], guids(bf.plan_surplus_withdrawals(cheap, takers())))

    def test_a_rare_stack_waits_for_the_confirm_gate(self):
        rare = forecast(vendor(1, quality=3))
        self.assertEqual((), bf.plan_surplus_withdrawals(rare, takers()))

    def test_a_vendor_decision_with_no_facts_is_not_guessed_at(self):
        bare = bf.Decision(stack(1), "Junk", bf.VENDOR, bf.SURPLUS, "why")
        self.assertEqual((), bf.plan_surplus_withdrawals(forecast(bare), takers()))


class AGiveIsTakenByTheMemberItIsFor(unittest.TestCase):
    def test_the_taker_withdraws_it_under_its_own_source(self):
        rights = (right("Grug", 0, 4294967295, 255), right("Og", 1, 5, 1))
        taken = bf.plan_surplus_withdrawals(
            forecast(give(1, "Og")), takers(rights=rights)
        )
        self.assertEqual(["Og"], [w.character for w in taken])
        self.assertEqual(bf.GIVE_SOURCE, taken[0].source)
        self.assertIn("the forecast gives it to Og", taken[0].line)

    def test_a_taker_who_may_not_withdraw_gets_nothing_from_anybody_else(self):
        # Og's rank has no daily allowance: Grug does not take it in Og's stead.
        taken = bf.plan_surplus_withdrawals(forecast(give(1, "Og")), takers())
        self.assertEqual((), taken)

    def test_a_give_is_not_marked_for_sale(self):
        src = (HERE / "bankforecast.py").read_text(encoding="utf-8")
        sql = src[src.index("WITHDRAWN_SQL = (") : src.index("def read_withdrawers")]
        self.assertIn("'guildbank-give'", sql)
        self.assertTrue(re.search(r"source NOT IN \(.*guildbank-craft", sql))


class TheBridgeCarriesTheDecisionsOut(unittest.TestCase):
    def test_the_vault_pass_asks_for_vendor_and_give_decisions_too(self):
        src = (HERE / "bridge.py").read_text(encoding="utf-8")
        body = src[
            src.index("def _plan_guild_withdrawals(") : src.index(
                "def _clearance_sales("
            )
        ]
        self.assertIn("bankforecast.plan_surplus_withdrawals(", body)
        self.assertIn("planned=placed", body)
        self.assertIn("not selling and not crafting and not clearing", body)


class WhatIsStillWaiting(unittest.TestCase):
    """`clearance_candidates`: what a taker with room would still have to take.

    The vault pass's room note (#3634) counts it, and
    `plan_surplus_withdrawals` takes from it, so the note and the plan can
    never disagree about what was waiting.
    """

    def test_give_and_vendor_decisions_are_counted_nothing_else(self):
        got = bf.clearance_candidates(forecast(vendor(1), give(2, "Grug"), keep(3)))
        self.assertEqual([1, 2], [d.stack.guid for d in got])

    def test_a_stack_already_planned_this_pass_is_not_counted(self):
        taken = bf.plan_surplus_withdrawals(forecast(vendor(1)), takers())
        got = bf.clearance_candidates(forecast(vendor(1), vendor(2)), planned=taken)
        self.assertEqual([2], [d.stack.guid for d in got])

    def test_an_entry_already_out_for_the_house_is_not_counted(self):
        other = bf.Decision(
            stack(2, entry=777),
            "Junk",
            bf.VENDOR,
            bf.SURPLUS,
            "past the target",
            worth=500,
            item_class=7,
            quality=1,
        )
        got = bf.clearance_candidates(
            forecast(vendor(1), other), pending=frozenset({777})
        )
        self.assertEqual([1], [d.stack.guid for d in got])


def _Log():
    class L:
        def __init__(self):
            self.lines = []

        def info(self, msg, *a, **k):
            self.lines.append(msg % a if a else msg)

        warning = exception = debug = info

    return L()


def _Clock():
    class C:
        def __init__(self):
            self.now = 1000.0

        def monotonic(self):
            return self.now

    return C()


def _room_ns(log, clock):
    """The namespace `_vault_room_note` and `_vault_room_ask` run in, loaded
    out of bridge.py the way the pass tests do."""
    return _load(
        [
            "_unsaid",
            "_note_vault_room_ask",
            "_forget_vault_room_ask",
            "_vault_room_ask",
            "_vault_room_note",
        ],
        {
            "log": log,
            "time": clock,
            "bankforecast": bf,
            "_SAID": {},
            "LOG_RESAY_SECONDS": 6 * 3600.0,
            "_VAULT_ROOM_ASK": {},
            "_VAULT_ROOM_ASK_TTL_SECONDS": 900.0,
        },
    )


def _full_takers():
    """Cave's facts on the day of the stall: both members at 0 free slots."""
    return bf.withdrawers(CAVE_RIGHTS, {"Grug": 0, "Og": 0})


class TheRoomStallSaysItsName(unittest.TestCase):
    """A master-only taker with full bags plans nothing; the pass says so
    once per change and notes the ask the vendor pass reads (#3634)."""

    def setUp(self):
        self.log, self.clock = _Log(), _Clock()
        self.ns = _room_ns(self.log, self.clock)
        self.ask = self.ns["_VAULT_ROOM_ASK"]

    def note(self, taken=0, free=None, decisions=None):
        if decisions is None:
            decisions = (vendor(1), give(2, "Grug"))
        f = forecast(*decisions)
        self.ns["_vault_room_note"](
            ["Grug", "Og"],
            f,
            bf.withdrawers(CAVE_RIGHTS, free or {"Grug": 0, "Og": 0}),
            (),
            frozenset(),
            taken,
        )

    def test_a_full_taker_logs_the_line_once_and_not_again(self):
        self.note()
        self.assertEqual(1, len(self.log.lines), self.log.lines)
        self.assertIn("the vault holds 2 stack(s)", self.log.lines[0])
        self.assertIn("Grug keeps 0 free bag slot(s)", self.log.lines[0])
        self.note()
        self.assertEqual(1, len(self.log.lines), self.log.lines)

    def test_a_change_in_the_facts_logs_again(self):
        self.note()
        self.note(free={"Grug": 3, "Og": 0})
        self.assertEqual(2, len(self.log.lines), self.log.lines)
        self.assertIn("Grug keeps 3 free bag slot(s)", self.log.lines[1])

    def test_the_ask_names_the_master_and_the_wanted_count(self):
        self.note()
        self.assertEqual(2, self.ask["Grug"][0])

    def test_a_planned_withdrawal_clears_the_ask(self):
        self.note()
        self.note(taken=1)
        self.assertEqual({}, self.ask)

    def test_nothing_wanted_clears_the_ask(self):
        self.note(decisions=())
        self.assertEqual({}, self.ask)
        self.assertEqual([], self.log.lines)

    def test_a_taker_with_room_is_not_a_room_stall(self):
        # Og has room, so a refusal would be his rank's daily allowance,
        # which no sale lifts: no line, no ask.
        self.note(free={"Grug": 0, "Og": 30})
        self.assertEqual([], self.log.lines)
        self.assertEqual({}, self.ask)

    def test_the_line_resays_after_the_window(self):
        self.note()
        self.clock.now += self.ns["LOG_RESAY_SECONDS"]
        self.note()
        self.assertEqual(2, len(self.log.lines), self.log.lines)


class TheAskIsWorthATripOnlyWhenItCanLiftTheTaker(unittest.TestCase):
    """A withdrawal keeps `WITHDRAW_KEEP_FREE` slots on its taker, so a trip
    that cannot carry it past that floor cannot unlock the vault (#3634)."""

    def setUp(self):
        self.log, self.clock = _Log(), _Clock()
        self.ns = _room_ns(self.log, self.clock)
        self.ask = self.ns["_VAULT_ROOM_ASK"]
        self.read = self.ns["_vault_room_ask"]

    def test_a_liftable_taker_is_named(self):
        self.ns["_note_vault_room_ask"](["Grug"], "Grug", 2)
        self.assertEqual(
            "Grug", self.read({"Grug": 0}, {"Grug": bf.WITHDRAW_KEEP_FREE + 1})
        )

    def test_a_taker_the_trip_cannot_lift_stays_unnamed(self):
        self.ns["_note_vault_room_ask"](["Grug"], "Grug", 2)
        self.assertIsNone(self.read({"Grug": 0}, {"Grug": 2}))

    def test_room_above_the_floor_alone_is_enough(self):
        self.ns["_note_vault_room_ask"](["Grug"], "Grug", 2)
        self.assertEqual("Grug", self.read({"Grug": 9}, {"Grug": 0}))

    def test_a_stale_ask_is_no_ask(self):
        self.ns["_note_vault_room_ask"](["Grug"], "Grug", 2)
        self.clock.now += self.ns["_VAULT_ROOM_ASK_TTL_SECONDS"] + 1
        self.assertIsNone(self.read({"Grug": 0}, {"Grug": 30}))

    def test_an_unknown_reading_fails_closed(self):
        self.ns["_note_vault_room_ask"](["Grug"], "Grug", 2)
        self.assertIsNone(self.read({}, {"Grug": 30}))
        self.assertIsNone(self.read({"Og": 0}, {"Og": 30}))


def _mode_ns(log, extra=None):
    return _load(
        ["_vendor_pass_mode"],
        {
            "log": log,
            "asyncio": FAKE_ASYNCIO,
            "bag_pressure": bag_pressure,
            "jev_activity": jev_activity,
            "_fetch_vendor_wait_seconds": lambda names: 0,
            "_town_first_hold": lambda names: False,
            "_campaign_waiting": lambda names: None,
            **(extra or {}),
        },
    )


class TheVendorPassAnswersTheAsk(unittest.TestCase):
    """The vault's need is invisible to the town trigger: a master between
    the trigger's floor of 3 and the withdrawal's floor of 8 is never "low"
    enough for a town run, yet the withdrawal keeps 8 free on its taker, so
    only a trip that lifts the taker past 8 drains the vault (#3634). The
    ask turns that liftable stall into a trip; an absent or unliftable ask
    changes nothing."""

    def setUp(self):
        self.log, self.clock = _Log(), _Clock()
        self.ask = {}
        self.ns = _mode_ns(
            self.log,
            {
                "_vault_room_ask": self._read,
            },
        )

    def _read(self, free_slots, sellable):
        """The ask reader as the bridge's own would answer from `self.ask`."""
        now = self.clock.monotonic()
        for taker in sorted(self.ask):
            wanted, when, _family = self.ask.get(taker, (0, now, None))
            if wanted <= 0 or now - when > 900.0:
                continue
            free = (free_slots or {}).get(taker)
            if not isinstance(free, int) or free < 0:
                continue
            if free + int((sellable or {}).get(taker) or 0) > 8:
                return taker
        return None

    def mode(self, free=None, sellable=None, in_run=False):
        me = types.SimpleNamespace()
        coro = self.ns["_vendor_pass_mode"](
            me,
            ["Grug", "Og"],
            free or {"Grug": 0, "Og": 30},
            sellable or {"Grug": 2, "Og": 4},
            in_run,
        )
        try:
            coro.send(None)
        except StopIteration as stop:
            return stop.value
        raise AssertionError("the mode coroutine never finished")

    def test_the_ask_turns_a_liftable_stall_into_a_trip(self):
        # Free 5 is past the town trigger's floor of 3, so the trigger never
        # counts the taker; selling 5 stacks lifts Grug past the withdrawal's
        # floor of 8, so the ask, not the trigger, is why the trip goes.
        self.ask["Grug"] = (2, self.clock.monotonic(), frozenset({"Grug"}))
        self.assertEqual(
            "trip",
            self.mode(free={"Grug": 5, "Og": 30}, sellable={"Grug": 5, "Og": 0}),
            self.log.lines,
        )
        self.assertTrue(
            any("waits on Grug's bag room" in line for line in self.log.lines),
            self.log.lines,
        )

    def test_without_the_ask_the_mode_is_unchanged(self):
        self.assertEqual("counter", self.mode(), self.log.lines)

    def test_an_ask_the_trip_cannot_answer_is_no_trip(self):
        self.ask["Grug"] = (2, self.clock.monotonic(), frozenset({"Grug"}))
        self.assertEqual(
            "counter", self.mode(sellable={"Grug": 2, "Og": 0}), self.log.lines
        )


class TheVaultWaitsForBagRoomAndThenDrains(unittest.TestCase):
    """The ticket's own story (#3634), end to end on the pieces the passes run.

    With the master the only taker and its bags full, the vault pass plans
    nothing and asks for room; the vendor pass is then sent on a trip the
    town trigger alone would never take; and once a sale has freed room above
    the withdrawal's floor, the same planner takes the stack.
    """

    def setUp(self):
        self.log, self.clock = _Log(), _Clock()
        self.ns = _room_ns(self.log, self.clock)
        self.ask = self.ns["_VAULT_ROOM_ASK"]

    def test_full_bags_plan_nothing_and_ask_for_room(self):
        f = forecast(vendor(1), vendor(2))
        taken = bf.plan_surplus_withdrawals(f, _full_takers())
        self.assertEqual((), taken)
        self.ns["_vault_room_note"](
            ["Grug", "Og"], f, _full_takers(), (), frozenset(), len(taken)
        )
        self.assertEqual(1, len(self.log.lines), self.log.lines)
        self.assertIn("nothing comes out", self.log.lines[0])
        self.assertEqual(2, self.ask["Grug"][0])

    def test_the_asked_trip_goes_where_the_trigger_alone_would_not(self):
        self.ask["Grug"] = (2, self.clock.monotonic(), frozenset({"Grug"}))
        mode_ns = _mode_ns(self.log, {"_vault_room_ask": self.ns["_vault_room_ask"]})
        me = types.SimpleNamespace()
        coro = mode_ns["_vendor_pass_mode"](
            me, ["Grug", "Og"], {"Grug": 0, "Og": 30}, {"Grug": 9, "Og": 0}, False
        )
        try:
            coro.send(None)
        except StopIteration as stop:
            self.assertEqual("trip", stop.value, self.log.lines)
        else:
            raise AssertionError("the mode coroutine never finished")

    def test_room_above_the_floor_the_planner_takes_the_stack(self):
        taken = bf.plan_surplus_withdrawals(
            forecast(vendor(1)), bf.withdrawers(CAVE_RIGHTS, {"Grug": 10, "Og": 0})
        )
        self.assertEqual(1, len(taken))
        self.assertEqual("Grug", taken[0].character)
        self.assertEqual("bank withdraw-item guid:1 tab:0", taken[0].command)


class TheVaultPassNotesItsRoom(unittest.TestCase):
    def test_the_pass_notes_the_room_after_planning(self):
        body = _plan_body()
        self.assertIn("_vault_room_note(", body)
        self.assertLess(
            body.index("bankforecast.plan_surplus_withdrawals("),
            body.index("_vault_room_note("),
        )

    def test_the_nothing_wanted_return_forgets_the_ask(self):
        body = _plan_body()
        self.assertLess(
            body.index("not selling and not crafting and not clearing"),
            body.index("_forget_vault_room_ask(names)"),
        )


def _plan_body():
    src = (HERE / "bridge.py").read_text(encoding="utf-8")
    return src[
        src.index("def _plan_guild_withdrawals(") : src.index("def _clearance_sales(")
    ]


if __name__ == "__main__":
    unittest.main()
