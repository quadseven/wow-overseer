"""The realm's free crossings are counted before they are planned (#4454).

The realm lets a fixed number of crossings run at once (Overseer.Cross.AtOnce)
and refuses the rest. No planner counted them, so each asked anyway: in the 24
hours before 2026-12-22 03:00 UTC, 231 of 467 `cross-to-map` rows were refused
at that cap, and each class quest one had used one of its guild's six class
quest steps.

THE RECORDED PASS. Cave's guild job pass of 2026-12-22 02:37:19 UTC wrote six
class quest steps: five crossings (overseer_command 2240776 Sogg, 2240778 Yugg,
2240779 Tugga, 2240780 Sylvi, 2240781 Wukk) and one walk (2240792 Cronk). Sogg
boarded. Three were refused at the cap, and Wukk was in flight. Ten members were
held "waits: 6 guild job steps per guild per pass" in the same pass (WALKERS but
for Cronk). The members below are those, with one class quest book for all of
them: the crossers have their quest over the sea and the walkers on their own
map.
"""

import unittest

import classquest
import guildjobs
import guildlevel
from test_attunestep import LOTHOS_SPOT
from test_classquest import EASTERN, KALIMDOR, book, class_steps, who
from test_guildlevel_cross_allowance import islander
from test_guildlevel_outleveled import world

AT_ONCE = "the realm already has as many crossings as it allows (Overseer.Cross.AtOnce)"
CROSSERS = ("Sogg", "Yugg", "Tugga", "Sylvi", "Wukk")
WALKERS = (
    "Cronk",
    "Bluk",
    "Bunga",
    "Dakk",
    "Ezzo",
    "Haggo",
    "Krog",
    "Mukk",
    "Nubb",
    "Snarg",
    "Velo",
)
UNDEAD = 5
# The quest on Kalimdor a crosser already did its part of, and the one it has
# still to take.
HAND_IN = {"quest_log": {1498: classquest.STATUS_COMPLETE}}


def crosser(name, **over):
    """A Cave warrior on the Eastern Kingdoms whose class quest is on Kalimdor."""
    base = dict(
        guild="Cave",
        race=UNDEAD,
        map_id=EASTERN,
        x=2300.0,
        y=400.0,
        quests_done=frozenset({1505, 1818}),
        level=40,
    )
    return who(name, **{**base, **over})


def walker(name):
    """A Cave warrior on Kalimdor, its class quest giver on its own map."""
    return who(name, guild="Cave", quests_done=frozenset({1505}), level=40)


def attuner(name="Brug", said="take quest:7848"):
    """A Cave seat on Kalimdor, done with its class quests, that needs Lothos
    Riftwaker on the Eastern Kingdoms."""
    seat = who(name, guild="Cave", level=60, quests_done=frozenset({1505, 1498, 1819}))
    return guildjobs.with_attunement([seat], {name: said}, LOTHOS_SPOT)[0]


def row(name, age, refusal=AT_ONCE, action=classquest.CROSS_ACTION, **over):
    base = dict(
        status="error" if refusal else "applied",
        dest=KALIMDOR,
        refusal=refusal,
        retryable=bool(refusal),
    )
    return guildjobs.Recent(name, action, age, **{**base, **over})


def plan(members, slots=None, recent=(), **kw):
    kw.setdefault("masters", {"Cave": "Grug"})
    kw.setdefault("classes", book())
    kw.setdefault("cap", 20000.0)
    return guildjobs.plan(members, cross_slots=slots, recent=recent, **kw)


def boats(result):
    return [
        s.holder
        for s in result.steps
        if s.rows and classquest.is_cross_row(s.rows[0].command)
    ]


def recorded_pass(slots, **kw):
    """The pass, each crosser refused at the cap on its last ask, as they were."""
    members = [crosser(n) for n in CROSSERS] + [walker(n) for n in WALKERS]
    return plan(members, slots, tuple(row(n, 20) for n in CROSSERS), **kw)


class TheRecordedPass(unittest.TestCase):
    def test_with_both_slots_taken_the_class_steps_go_to_members_who_can_act(self):
        result = recorded_pass(0)
        self.assertEqual(boats(result), [])
        holders = [s.holder for s in class_steps(result)]
        self.assertEqual(len(holders), guildjobs.CLASSQUEST_STEPS_PER_GUILD)
        self.assertLessEqual(set(holders), set(WALKERS))

    def test_a_crossing_that_goes_takes_no_class_step_from_a_walker(self):
        result = recorded_pass(1)
        self.assertEqual(len(boats(result)), 1)
        walks = [s for s in class_steps(result) if s.holder in WALKERS]
        self.assertEqual(len(walks), guildjobs.CLASSQUEST_STEPS_PER_GUILD)

    def test_an_unread_count_holds_nothing_back(self):
        self.assertEqual(len(boats(recorded_pass(None))), len(CROSSERS))


class EveryPlannerSharesTheSlots(unittest.TestCase):
    """A class quest, a level crossing off the isle and an attunement crossing."""

    def members(self):
        return [crosser("Sogg"), islander("Brakk"), attuner()]

    def result(self, slots, recent=(), members=None):
        return plan(members or self.members(), slots, recent, leveling=world())

    def test_all_three_ask_when_nothing_is_counted(self):
        self.assertEqual(set(boats(self.result(None))), {"Sogg", "Brakk", "Brug"})

    def test_none_is_planned_with_no_slot_free(self):
        self.assertEqual(boats(self.result(0)), [])

    def test_one_slot_is_one_crossing_across_all_of_them(self):
        self.assertEqual(len(boats(self.result(1))), 1)
        self.assertEqual(len(boats(self.result(2))), 2)

    def test_every_member_held_for_a_boat_is_named_once(self):
        result = self.result(0)
        for name in ("Sogg", "Brakk", "Brug"):
            said = [line for line in result.boat_waits if line.startswith(name + " ")]
            self.assertEqual(len(said), 1, name)
            self.assertIn("boat", said[0])
            self.assertFalse(any(n.startswith(name + " waits") for n in result.notes))

    def test_a_held_class_quest_names_the_boat_as_its_hold(self):
        self.assertIn("boat", self.result(0).class_holds["Sogg"])

    def test_the_isle_names_the_boat_too(self):
        (line,) = [n for n in self.result(0).isle_lines if n.startswith("Brakk")]
        self.assertIn("boat", line)


class WhoGetsTheSlot(unittest.TestCase):
    def test_a_finished_quest_goes_before_one_not_started(self):
        members = [crosser("Aa"), crosser("Bb"), crosser("Zz", **HAND_IN)]
        self.assertEqual(boats(plan(members, 1)), ["Zz"])

    def test_a_finished_quest_goes_before_a_seat_refused_at_the_cap(self):
        members = [crosser("Aa"), crosser("Zz", **HAND_IN)]
        self.assertEqual(boats(plan(members, 1, (row("Aa", 20),))), ["Zz"])

    def test_the_seat_refused_at_the_cap_goes_before_one_that_crossed(self):
        members = [crosser("Aa"), crosser("Bb"), crosser("Zz")]
        recent = (row("Aa", 300, refusal=""), row("Zz", 20))
        self.assertEqual(boats(plan(members, 1, recent)), ["Zz"])
        self.assertEqual(boats(plan(members, 2, recent)), ["Zz", "Bb"])

    def test_the_attunement_hand_in_counts_as_a_finished_quest(self):
        members = [crosser("Aa"), attuner(said="turnin quest:7848")]
        self.assertEqual(boats(plan(members, 1)), ["Brug"])

    def test_a_finished_quest_that_had_its_turn_waits_behind_the_isle(self):
        members = [crosser("Aa", **HAND_IN), islander("Brakk")]
        recent = (row("Aa", 40, refusal="the character is in flight"),)
        result = plan(members, 1, recent, leveling=world())
        self.assertEqual(boats(result), ["Brakk"])

    def test_no_member_is_starved_by_finished_quests_that_keep_failing(self):
        """One slot a pass, a pass every 15 minutes, and every crossing fails
        for the member's own reason: each member still gets its turn."""
        done = ["Da", "Db", "Dc", "Dd"]
        members = [crosser(n, **HAND_IN) for n in done]
        members += [islander("Brakk"), crosser("Zz")]
        recent, went = (), []
        for _pass in range(12):
            (name,) = boats(plan(members, 1, recent, leveling=world()))
            went.append(name)
            action = (
                guildlevel.CROSS_ACTION if name == "Brakk" else classquest.CROSS_ACTION
            )
            recent = tuple(
                guildjobs.Recent(
                    r.name,
                    r.action,
                    r.age_minutes + 15,
                    r.status,
                    dest=r.dest,
                    refusal=r.refusal,
                    retryable=r.retryable,
                )
                for r in recent
            ) + (row(name, 15, "the character died on the way", action),)
        self.assertIn("Brakk", went[:5])
        self.assertIn("Zz", went)


KARGATH = guildjobs.Spot("creature", 6865, 0, -6632.0, -2178.0, "Kargath")
THORIUM = guildjobs.Spot("creature", 5596, 0, -6559.0, -1100.0, "Thorium Point")


def raider(name="Bigmon"):
    """An approved raid seat on the Kalimdor mainland, waiting to cross for
    Thorium Point. Not off the mainland, and not holding a finished quest, so
    the ordinary order puts every hand-in and every isle crossing ahead of it."""
    seat = who(
        name,
        guild="Cave",
        level=60,
        race=UNDEAD,
        map_id=KALIMDOR,
        x=-282.0,
        y=-4164.0,
        quests_done=frozenset({1505, 1498, 1819}),
    )
    walk = guildjobs.FlightpointWalk(KARGATH, THORIUM)
    return guildjobs.with_flightpoint([seat], {name}, walk)[0]


class TheRaidCrossing(unittest.TestCase):
    """One of the realm's two crossings is the raid's when a seat waits (#765).

    A finished class quest and an isle crossing are both ahead of the flight
    point in the ordinary order, so with two slots the raid seat never sails.
    On 2026-12-23 those two slots were taken 44 times in 57 minutes and no
    raid member got one. The cap stays two. The raid's crossing is granted
    first and the other slot stays with whoever that order already had first
    (here the isle; the finished quest was already behind it). A second raid
    seat does not take the other slot. A seat that crossed inside the turn
    window does not keep the reserved one. While a raid flight-point crossing
    is still open, the free slot stays with that ordinary order.
    """

    def members(self):
        return [crosser("Zz", **HAND_IN), islander("Brakk"), raider()]

    def result(self, slots, recent=()):
        return plan(self.members(), slots, recent, leveling=world())

    def test_one_of_the_two_slots_is_the_raid_seats(self):
        self.assertEqual(boats(self.result(2)), ["Bigmon", "Brakk"])
        self.assertEqual(classquest.CROSSINGS_AT_ONCE, 2)

    def test_a_second_raid_seat_does_not_take_the_other_slot(self):
        members = self.members() + [raider("Yim")]
        self.assertEqual(boats(plan(members, 2, leveling=world())), ["Bigmon", "Brakk"])

    def test_one_free_slot_stays_with_the_queue_while_a_raid_crossing_is_out(self):
        # The other slot is already a raid seat's flight-point crossing, still
        # open. The free one goes to the ordinary head of the queue.
        recent = (
            row(
                "Yim",
                2,
                refusal="",
                status="verifying",
                action=guildjobs.FLIGHTPOINT_CROSS_ACTION,
            ),
        )
        self.assertEqual(boats(self.result(1, recent)), ["Brakk"])

    def test_a_raid_crossing_row_past_the_open_window_no_longer_holds_the_reserve(self):
        # The other slot's row is 40 minutes old, past the CROSS_OPEN_SECONDS
        # window the free count already uses, so the count no longer holds a
        # slot for it. The reserve follows the count: the free slot is the
        # raid seat's again.
        recent = (
            row(
                "Yim",
                40,
                refusal="",
                status="verifying",
                action=guildjobs.FLIGHTPOINT_CROSS_ACTION,
            ),
        )
        self.assertEqual(boats(self.result(1, recent)), ["Bigmon"])

    def test_one_free_slot_is_the_raids_while_someone_else_is_crossing(self):
        recent = (
            row(
                "Sogg",
                2,
                refusal="",
                status="verifying",
                action=classquest.CROSS_ACTION,
            ),
        )
        self.assertEqual(boats(self.result(1, recent)), ["Bigmon"])

    def test_a_seat_that_just_crossed_does_not_keep_the_slot(self):
        recent = (
            row(
                "Bigmon",
                20,
                refusal="",
                action=guildjobs.FLIGHTPOINT_CROSS_ACTION,
            ),
        )
        self.assertEqual(set(boats(self.result(2, recent))), {"Zz", "Brakk"})

    def test_a_cap_refusal_is_not_a_turn(self):
        recent = (row("Bigmon", 20, action=guildjobs.FLIGHTPOINT_CROSS_ACTION),)
        self.assertIn("Bigmon", boats(self.result(2, recent)))

    def test_no_raid_seat_waiting_leaves_the_slots_to_the_queue(self):
        members = [crosser("Zz", **HAND_IN), islander("Brakk")]
        self.assertEqual(
            set(boats(plan(members, 2, leveling=world()))),
            {"Zz", "Brakk"},
        )


class TheRetryGate(unittest.TestCase):
    def test_a_member_the_gate_holds_takes_no_slot(self):
        rows = [
            {
                "id": 100 - i,
                "target_name": "Aa",
                "command": "cross-to-map map:1",
                "source": guildjobs.source_for(classquest.CROSS_ACTION, "Aa"),
                "status": "error",
                "age": 20 + 20 * i,
                "result": '{"outcome":"refused","reason":"the member is not standing '
                'at the berth","retry":true,"map":1}',
            }
            for i in range(5)
        ]
        recent = guildjobs.recent_from_rows(rows)
        result = plan([crosser("Aa", **HAND_IN), crosser("Bb")], 1, recent)
        self.assertEqual(boats(result), ["Bb"])
        self.assertIn("gives up on", result.class_holds["Aa"])

    def test_a_wait_for_a_boat_writes_no_row_for_the_gate_to_count(self):
        result = plan([crosser("Aa")], 0)
        self.assertEqual(result.steps, ())
        self.assertEqual(len(result.boat_waits), 1)
        # The next pass asks at once: the wait started no clock.
        self.assertEqual(boats(plan([crosser("Aa")], 1)), ["Aa"])


class TheStandby(unittest.TestCase):
    """Who is asked next when the member given the slot is turned down at once
    (Wukk was in flight in the recorded pass)."""

    def test_the_members_who_missed_the_slot_stand_by_in_order(self):
        members = [crosser("Aa"), crosser("Bb"), crosser("Zz", **HAND_IN)]
        result = plan(members, 1)
        self.assertEqual(boats(result), ["Zz"])
        self.assertEqual([s.holder for s in result.boat_standby], ["Aa", "Bb"])

    def test_nobody_stands_by_with_no_slot_free(self):
        self.assertEqual(recorded_pass(0).boat_standby, ())

    def test_a_member_given_another_job_does_not_stand_by(self):
        members = [crosser("Aa", **HAND_IN), crosser("Zz")]
        result = plan(members, 1, busy=("Zz",))
        self.assertEqual(result.boat_standby, ())


class OneAskAMember(unittest.TestCase):
    def test_a_member_read_twice_asks_once(self):
        """With no guild allowance on a crossing, a member in the lineup and
        among the class candidates too still asks once in a pass."""
        result = plan([crosser("Aa")], 2, class_candidates=[crosser("Aa")])
        self.assertEqual(boats(result), ["Aa"])
        self.assertEqual(result.boat_standby, ())

    def test_the_standby_is_a_small_bound(self):
        result = recorded_pass(1, class_candidates=[crosser("C" + i) for i in "123"])
        self.assertEqual(len(boats(result)), 1)
        self.assertLessEqual(len(result.boat_standby), guildjobs.CROSS_STANDBY)
        asked = boats(result) + [s.holder for s in result.boat_standby]
        self.assertEqual(len(asked), len(set(asked)))


class TheWalkToTheGiverKeepsItsAllowance(unittest.TestCase):
    def test_a_seat_on_his_continent_still_walks_with_no_slot_free(self):
        seat = who(
            "Brug",
            guild="Cave",
            level=60,
            map_id=int(LOTHOS_SPOT.map_id),
            x=float(LOTHOS_SPOT.x) + 900.0,
            y=float(LOTHOS_SPOT.y),
            quests_done=frozenset({1505, 1498, 1818, 1819}),
        )
        (seat,) = guildjobs.with_attunement(
            [seat], {"Brug": "take quest:7848"}, LOTHOS_SPOT
        )
        (step,) = plan([seat], 0).steps
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)
        self.assertIsNotNone(step.walk)


class TheCount(unittest.TestCase):
    def test_free_is_the_ceiling_less_the_rows_still_open(self):
        self.assertEqual(classquest.cross_slots_free(0), classquest.CROSSINGS_AT_ONCE)
        self.assertEqual(classquest.cross_slots_free(1, 2), 1)
        self.assertEqual(classquest.cross_slots_free(5, 2), 0)

    def test_an_unread_count_is_unknown_and_not_zero(self):
        self.assertIsNone(classquest.cross_slots_free(None))


if __name__ == "__main__":
    unittest.main()
