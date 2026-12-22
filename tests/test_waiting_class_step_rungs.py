"""A class step that waits does not keep a member standing (#4431).

The class quest is a member's first rung, so while it has a step to make no
rung below it is asked. When the pass then held that step, because the guild's
class quest allowance was used up or because the shared retry gate was waiting
out its refusals, no row was written and the member got no step at all. In the
recorded pass seven of the thirteen members the stuck list called "no job
offered" stood that way: four refused "waits: 6 guild job steps per guild per
pass", three held after four or five refusals at the realm's crossing cap. Six
had fewer than two free bag slots, and the item plan had stacks to sell, bank or
destroy for each.

The refusal rows below are one recorded member's own crossing rows, aged as
that pass read them; the bag counts are its own too. The names are invented.
"""

import asyncio
import types
import unittest
from unittest import mock

import classquest
import guildjobs
import retrygate
import standstill
from test_capped_home_outgrown import world
from test_classquest import book, class_plan, class_steps, who
from test_classquest_crossing import eastern
from test_guildsocial_bridge import bridge

AT_ONCE_RESULT = (
    '{"outcome":"refused","reason":"the realm already has as many crossings as '
    'it allows (Overseer.Cross.AtOnce)","retry":true,"map":1,"steps":0}'
)
# The member's newest refusals at the realm's crossing cap, in minutes before
# the recorded pass.
REFUSED_AGES = (55, 370, 574, 798, 850)
STOOD = 64  # minutes on one spot, as the pass counted them
NAME = "Waitwell"
ALLOWED = guildjobs.CLASSQUEST_STEPS_PER_GUILD


def cap_rows(name=NAME, ages=REFUSED_AGES):
    return [
        {
            "id": 9000 - i,
            "target_name": name,
            "command": "cross-to-map map:1",
            "source": guildjobs.source_for(classquest.CROSS_ACTION, name),
            "status": "error",
            "age": age,
            "result": AT_ONCE_RESULT,
        }
        for i, age in enumerate(ages)
    ]


def full_bags(**over):
    """One free slot, twelve stacks the item plan banks, a banker in reach."""
    base = dict(
        guild="Cave",
        level=50,
        free_slots=1,
        bag_slots=66,
        plan_bank=tuple(
            guildjobs.Carried(guid=700 + i, entry=2589, name="Linen Cloth", count=20)
            for i in range(12)
        ),
        banker=guildjobs.Spot(
            kind="creature",
            spawn=38406,
            map_id=0,
            x=1600.0,
            y=240.0,
            name="a banker",
        ),
    )
    base.update(over)
    return base


def held(name=NAME, **over):
    """A member whose class quest starts across the water."""
    return eastern(name, **full_bags(**over))


def planned(members, rows=(), still=STOOD, **kw):
    stood = still if isinstance(still, dict) else {m.name: still for m in members}
    return class_plan(
        members,
        b=book(),
        recent=guildjobs.recent_from_rows(list(rows)),
        still=stood,
        **kw,
    )


def actions(result, name=NAME):
    return [s.action for s in result.steps if s.holder == name]


class HeldByTheRetryGate(unittest.TestCase):
    def test_the_recorded_refusals_hold_the_crossing(self):
        self.assertEqual(retrygate.hold(cap_rows()).kind, retrygate.GAVE_UP)

    def test_the_member_takes_its_bag_trip_in_the_same_pass(self):
        result = planned([held()], cap_rows())
        self.assertEqual(actions(result), [guildjobs.SEAT_BANK_ACTION])

    def test_the_class_hold_still_names_the_gate(self):
        result = planned([held()], cap_rows())
        self.assertIn(
            "gives up on guildjobs:classquest-cross", result.class_holds[NAME]
        )

    def test_the_log_line_names_the_class_step_it_replaces(self):
        (line,) = planned([held()], cap_rows()).class_instead
        self.assertIn("Waitwell takes its next job (seat-bank)", line)
        self.assertIn("crosses to Kalimdor", line)

    def test_with_room_in_its_bags_it_hearths_off_its_spot(self):
        m = held(free_slots=30, plan_bank=(), home_map=0, home_x=-9000.0, home_y=0.0)
        self.assertEqual(actions(planned([m], cap_rows())), ["hearth"])
        fresh = planned([m], cap_rows(), still=standstill.STILL_MINUTES - 1)
        self.assertEqual(actions(fresh), [])

    def test_no_crossing_is_started_in_its_place(self):
        # It stands at its bind in a zone it has outgrown, so no hearth moves
        # it, and the level hub that fits it is over the water: without the
        # class quest the plan crosses, in place of a held class step it stays.
        m = held(
            free_slots=30,
            plan_bank=(),
            zone_id=267,
            x=-863.8,
            y=-569.4,
            home_map=0,
            home_zone=271,
            home_x=-857.1,
            home_y=-570.8,
        )
        settled = planned([m], leveling=world(), classes=None)
        self.assertEqual(actions(settled), ["level"])
        self.assertTrue(classquest.is_cross_row(settled.steps[0].rows[0].command))
        result = planned([m], cap_rows(), leveling=world())
        self.assertEqual(result.steps, ())

    def test_a_member_in_a_fight_is_asked_nothing(self):
        result = planned([held(in_combat=True)], cap_rows())
        self.assertEqual(result.steps, ())


class PassedOverByTheAllowance(unittest.TestCase):
    def names(self, count):
        return ["Seat%s" % chr(ord("a") + i) for i in range(count)]

    def seats(self, count):
        bags = full_bags()
        bags["banker"] = guildjobs.replace(bags["banker"], map_id=1)
        return [
            who(n, quests_done=frozenset({1505}), **bags) for n in self.names(count)
        ]

    def test_the_one_past_the_allowance_takes_its_bag_trip(self):
        result = planned(self.seats(ALLOWED + 1))
        self.assertEqual(len(class_steps(result)), ALLOWED)
        others = [s.action for s in result.steps if s not in class_steps(result)]
        self.assertEqual(others, [guildjobs.SEAT_BANK_ACTION])
        self.assertEqual(len({s.holder for s in result.steps}), ALLOWED + 1)

    def test_the_steps_every_job_shares_stay_the_same_number(self):
        names = self.names(guildjobs.STEPS_PER_GUILD + 2)
        rows = [r for n in names for r in cap_rows(n)]
        result = planned([held(n) for n in names], rows)
        self.assertEqual(len(result.steps), guildjobs.STEPS_PER_GUILD)
        self.assertEqual(
            len({s.holder for s in result.steps}), guildjobs.STEPS_PER_GUILD
        )
        self.assertEqual(planned([held()], cap_rows(), per_guild=0).steps, ())


class WhyItStands(unittest.TestCase):
    def result(self, **over):
        base = dict(
            steps=(),
            class_holds={NAME: "gives up on guildjobs:classquest-cross:%s" % NAME},
            lines={NAME: "a walk", "Queued": "Queued waits in the queue"},
        )
        base.update(over)
        return guildjobs.JobsPlan(**base)

    def test_the_class_hold_or_the_plan_line_without_the_members_name(self):
        self.assertEqual(
            guildjobs.still_reasons(self.result(), {NAME: STOOD, "Queued": STOOD}),
            {
                NAME: "class quest: gives up on guildjobs:classquest-cross",
                "Queued": "waits in the queue",
            },
        )

    def test_a_member_given_a_step_or_not_standing_has_none(self):
        step = types.SimpleNamespace(holder=NAME)
        still = {NAME: STOOD, "Queued": standstill.STILL_MINUTES - 1}
        self.assertEqual(guildjobs.still_reasons(self.result(steps=(step,)), still), {})

    def test_the_bridge_keeps_it_beside_the_standstill_anchor(self):
        m = held()
        now = 10_000.0
        anchors = standstill.track({}, [m], now - STOOD * 60)
        owner = types.SimpleNamespace(_guild_still=standstill.track(anchors, [m], now))
        written = {}
        with (
            mock.patch.object(bridge.time, "monotonic", return_value=now),
            mock.patch.object(
                bridge,
                "_memo_upsert",
                side_effect=lambda kind, name, value, *_: written.update({name: value}),
            ),
        ):
            asyncio.run(bridge._keep_still_reasons(owner, [m], self.result()))
        why = "class quest: gives up on guildjobs:classquest-cross"
        self.assertEqual(written[NAME]["why"], why)
        self.assertEqual(owner._guild_still_why, {NAME: why})


if __name__ == "__main__":
    unittest.main()
