"""Reserve the six ordinary bag turns for raid seats with no room (#765)."""

import unittest
from dataclasses import replace

import guildjobs
from test_guildjobs import member


def seat(name, free=2, guild="Cave"):
    return member(
        name,
        role=guildjobs.RAIDER,
        guild=guild,
        level=60,
        alive=True,
        free_slots=free,
        plan_destroy=(guildjobs.Carried(guid=1, entry=1001, name="item"),),
    )


def spenders(guild="Cave"):
    return [seat(f"Seat{i}", guild=guild) for i in range(6)]


def bag_holders(members, **kwargs):
    result = guildjobs.plan(members, **kwargs)
    return [s.holder for s in result.steps if s.action in guildjobs.SEAT_BAG_ACTIONS]


class SeatBagReservations(unittest.TestCase):
    def test_zero_room_last_gets_one_of_six(self):
        # #765: five roomier seats and the late full seat receive six turns.
        full = replace(
            seat("Zed", 0),
            plan_destroy=(),
            plan_bank=(guildjobs.Carried(guid=2, entry=1002, name="item"),),
            banker=guildjobs.Spot("creature", 1234, 0, -9000.0, 100.0),
        )
        result = guildjobs.plan(spenders() + [full])
        self.assertEqual(
            [s.holder for s in result.steps if s.action in guildjobs.SEAT_BAG_ACTIONS],
            [f"Seat{i}" for i in range(5)] + ["Zed"],
        )
        self.assertEqual(result.steps[-1].action, guildjobs.SEAT_BANK_ACTION)
        self.assertIn("Seat5 waits: 6 guild job steps per guild per pass", result.notes)

    def test_no_zero_room_keeps_name_order(self):
        # Existing six-turn cap and stable roster order.
        crew = spenders() + [seat("Zed")]
        self.assertEqual(bag_holders(crew), [m.name for m in crew[:6]])

    def test_two_full_seats_keep_two_places(self):
        # Two reservations leave four ordinary places under the six-turn cap.
        self.assertEqual(
            bag_holders(spenders() + [seat("Yarn", 0), seat("Zed", 0)]),
            [f"Seat{i}" for i in range(4)] + ["Yarn", "Zed"],
        )

    def test_cooling_full_seat_keeps_no_place(self):
        # A destroy row one minute old is inside the 20-minute cooldown.
        recent = [guildjobs.Recent("Zed", guildjobs.SEAT_DESTROY_ACTION, 1)]
        self.assertEqual(
            bag_holders(spenders() + [seat("Zed", 0)], recent=recent),
            [f"Seat{i}" for i in range(6)],
        )

    def test_other_guild_keeps_its_six_places(self):
        # The allowance is per guild, and the reservation is also per guild.
        other = [seat(f"Other{i}", guild="Bonkers") for i in range(6)]
        self.assertEqual(
            bag_holders(spenders() + [seat("Zed", 0)] + other),
            [m.name for m in other] + [f"Seat{i}" for i in range(5)] + ["Zed"],
        )

    def test_busy_full_seat_keeps_no_place(self):
        # The existing busy guard prevents this seat from starting a step.
        self.assertEqual(
            bag_holders(spenders() + [seat("Zed", 0)], busy={"Zed"}),
            [f"Seat{i}" for i in range(6)],
        )

    def test_more_than_six_full_seats_still_start_only_six(self):
        # The ordinary allowance is six even for full seats.
        full = [seat(f"Zero{i}", 0) for i in range(8)]
        self.assertEqual(bag_holders(spenders() + full), [m.name for m in full[:6]])

    def test_full_seat_without_a_due_rung_keeps_no_place(self):
        full = replace(seat("Zed", 0), plan_destroy=())
        # A full bag alone does not reserve a turn without a due bag action.
        self.assertEqual(
            bag_holders(spenders() + [full]), [f"Seat{i}" for i in range(6)]
        )

    def test_held_class_step_respects_the_reservation(self):
        # Existing held-class fixture exercises below_class_instead. The
        # ordinary six-turn allowance still leaves one for the full late seat.
        from test_waiting_class_step_rungs import held, planned, refused_rows

        names = [f"Seat{i}" for i in range(6)]
        crew = [held(name) for name in names] + [seat("Zed", 0)]
        rows = [row for name in names for row in refused_rows(name)]
        result = planned(crew, rows, still=0)
        self.assertEqual(
            [s.holder for s in result.steps if s.action in guildjobs.SEAT_BAG_ACTIONS],
            names[:5] + ["Zed"],
        )
        self.assertEqual(len(result.class_instead), 5)

    def test_bridge_held_full_seat_keeps_no_place(self):
        # The retry-gate fixture's same-banker lasting refusal holds for 360
        # minutes, beyond the seat-bank cooldown of 30 minutes.
        from test_seat_bag_retry_gate import (
            BANK_WALK,
            NEAR,
            OTHER_SIDE,
            recent,
            refused,
            walk_to,
        )

        full = replace(
            seat("Zed", 0),
            plan_destroy=(),
            plan_bank=(guildjobs.Carried(guid=2, entry=1002, name="item"),),
            banker=NEAR,
        )
        rows = refused(BANK_WALK, walk_to(NEAR), [180], OTHER_SIDE, lasting=True)
        rows = [
            {
                **row,
                "target_name": full.name,
                "source": guildjobs.source_for(BANK_WALK, full.name),
            }
            for row in rows
        ]
        result = guildjobs.plan(spenders() + [full], recent=recent(rows))
        self.assertEqual(
            [s.holder for s in result.steps if s.action in guildjobs.SEAT_BAG_ACTIONS],
            [f"Seat{i}" for i in range(6)],
        )
        self.assertEqual([holder for holder, _, _ in result.bag_holds], [full.name])
