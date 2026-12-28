"""Which Molten Core seats are told to wear their fire resistance set (#4750).

The expected answers are the ticket's rules: a tank or healer seat of a raid
that gathers is asked once, a refusal that can pass is asked again after a
wait, and what was worn is left alone. The order's words and the refusals are
those mod-overseer reads and answers.
"""

import unittest

import equipscore
import fireoutfit

HEAD, SHOULDER, BACK, WRIST, RINGS, OFF_HAND = 0, 2, 14, 8, (10, 11), 16


def piece(guid, inventory_type, fire, holder="Testbear", **fields):
    return {
        "holder": holder,
        "item_guid": guid,
        "entry": guid,
        "item_class": 4,
        "item_subclass": 0,
        "inventory_type": inventory_type,
        "fire_res": fire,
        **fields,
    }


def seat_row(name="Testbear", role="tank", duty="off tank", **fields):
    return {
        "family": "Alpha",
        "name": name,
        "role": role,
        "duty": duty,
        "latest_phase": "ASSEMBLE",
        "phase_age_seconds": 60,
        **fields,
    }


def ask(status="error", detail="", age=3600, command="wear-outfit 0:1 for Alpha"):
    return {
        "name": "Testbear",
        "command": command,
        "status": status,
        "detail": detail,
        "age_seconds": age,
    }


BEAR = equipscore.Wearer("Testbear", 11, 60)
ORDERS = {"Alpha": 7200}


def judge(gear, *, asks=(), holds=None, banked=(), orders=None, seat=None, wearer=BEAR):
    seats = fireoutfit.seats([seat or seat_row()], ORDERS if orders is None else orders)
    return fireoutfit.plan(seats, {"Testbear": wearer}, gear, banked, holds or {}, asks)


class WhoIsAsked(unittest.TestCase):
    def names(self, *rows, orders=None):
        found = fireoutfit.seats(rows, ORDERS if orders is None else orders)
        return {s.name: s.role for s in found}

    def test_the_tanks_and_healers_of_the_order(self):
        rows = [
            seat_row("Mainy", "tank", "main tank"),
            seat_row("Offy", "tank", "off tank"),
            seat_row("Mendy", "healer", "healer"),
            seat_row("Zappy", "dps", "caster"),
        ]
        self.assertEqual(
            {"Mainy": "main tank", "Offy": "tank", "Mendy": "healer"},
            self.names(*rows),
        )

    def test_nobody_before_the_raid_gathers_or_after_it_ends(self):
        for phase in ("", None, "IDLE", "FORM", "RESTAGE"):
            with self.subTest(phase=phase):
                self.assertEqual({}, self.names(seat_row(latest_phase=phase)))
        for phase in ("ASSEMBLE", "HOLD", "ENTER", "CLEAR", "RECOVER"):
            with self.subTest(phase=phase):
                self.assertEqual(
                    {"Testbear": "tank"}, self.names(seat_row(latest_phase=phase))
                )

    def test_a_phase_older_than_one_evening_is_not_a_gathering(self):
        late = seat_row(phase_age_seconds=6 * 3600)
        self.assertEqual({}, self.names(late))
        self.assertEqual({}, self.names(seat_row(phase_age_seconds=None)))

    def test_nobody_without_a_standing_order(self):
        self.assertEqual({}, self.names(seat_row(), orders={}))
        self.assertEqual({}, self.names(seat_row(), orders={"Beta": 60}))


class WhatIsAsked(unittest.TestCase):
    def test_the_set_is_named_by_slot_and_item(self):
        gear = [piece(11, 1, 10), piece(12, 16, 7), piece(13, 9, 5), piece(14, 3, 0)]
        (one,) = judge(gear)
        self.assertEqual(fireoutfit.ASK, one.state)
        self.assertEqual("wear-outfit 0:11 8:13 14:12 for Alpha", one.command)

    def test_a_worn_fire_piece_is_held_with_the_set(self):
        gear = [piece(11, 1, 10), piece(12, 16, 7, equipment_slot=BACK)]
        (one,) = judge(gear)
        self.assertEqual("wear-outfit 0:11 14:12 for Alpha", one.command)

    def test_a_new_ring_takes_the_slot_of_the_weaker_one(self):
        gear = [
            piece(21, 11, 9, equipment_slot=RINGS[0]),
            piece(22, 11, 0, equipment_slot=RINGS[1]),
            piece(23, 11, 12),
        ]
        (one,) = judge(gear)
        self.assertEqual("wear-outfit 10:21 11:23 for Alpha", one.command)

    def test_two_new_rings_take_both_slots(self):
        (one,) = judge([piece(21, 11, 9), piece(23, 11, 12)])
        self.assertEqual("wear-outfit 10:23 11:21 for Alpha", one.command)

    def test_an_off_hand_goes_to_the_off_hand(self):
        main = piece(
            31, 13, 0, item_class=2, item_subclass=4, equipment_slot=15, dmg_max1=9
        )
        (one,) = judge([main, piece(32, 23, 8)])
        self.assertEqual("wear-outfit 16:32 for Alpha", one.command)

    def test_nothing_when_the_set_is_worn_or_there_is_none(self):
        (worn,) = judge([piece(12, 16, 7, equipment_slot=BACK)])
        self.assertEqual((fireoutfit.WEARS, ""), (worn.state, worn.command))
        (none,) = judge([piece(12, 16, 0)])
        self.assertEqual((fireoutfit.NONE, ""), (none.state, none.command))

    def test_a_banked_piece_is_counted_and_not_asked_for(self):
        gear = [piece(11, 1, 10), piece(12, 16, 7)]
        banked = [piece(41, 1, 20), piece(42, 16, 3)]
        (one,) = judge(gear, banked=banked)
        self.assertEqual("wear-outfit 0:11 14:12 for Alpha", one.command)
        self.assertEqual(1, one.banked)

    def test_a_tank_keeps_to_its_own_armour_type(self):
        cloth, leather, mail, plate, shield = 1, 2, 3, 4, 6
        gear = [
            piece(51, 1, 20, item_subclass=cloth),
            piece(52, 7, 20, item_subclass=mail),
            piece(53, 8, 5, item_subclass=plate),
            piece(54, 16, 5, item_subclass=cloth),  # a cloak
            piece(55, 14, 5, item_subclass=shield),
            piece(56, 9, 5, item_subclass=leather, equipment_slot=WRIST),
        ]
        skills = frozenset({415, 414, 413, 293, 433})  # cloth to plate, shield
        warrior = equipscore.Wearer("Testbear", 1, 60, skills=skills)
        for row, wanted in (
            (seat_row(), "wear-outfit 7:53 8:56 14:54 16:55 for Alpha"),
            (
                seat_row(role="healer"),
                "wear-outfit 0:51 6:52 7:53 8:56 14:54 16:55 for Alpha",
            ),
        ):
            with self.subTest(role=row["role"]):
                seats = fireoutfit.seats([row], ORDERS)
                (one,) = fireoutfit.plan(
                    seats, {"Testbear": warrior}, gear, [gear[0]], {}, []
                )
                self.assertEqual(wanted, one.command)

    def test_a_weapon_is_not_traded_for_fire_resistance(self):
        mace = dict(item_class=2, item_subclass=4)
        staff = dict(item_class=2, item_subclass=10)
        gear = [
            piece(61, 13, 0, equipment_slot=15, **mace),
            piece(62, 13, 10, **mace),
            piece(63, 17, 20, **staff),
            piece(64, 23, 5),  # held in the off hand
        ]
        maces, staves = 54, 136
        druid = equipscore.Wearer("Testbear", 11, 60, skills=frozenset({maces, staves}))
        # The planner alone would take them: the test's pieces can be worn.
        self.assertTrue(
            {62, 63}
            & {
                row["item_guid"]
                for _slot, row in equipscore.mc_fire_set("healer", druid, gear)
            }
        )
        for role in ("healer", "tank"):
            with self.subTest(role=role):
                (one,) = judge(gear, seat=seat_row(role=role), wearer=druid)
                self.assertEqual("wear-outfit 16:64 for Alpha", one.command)

    def test_a_long_set_keeps_the_pieces_that_change(self):
        base = 4000000000
        types = (1, 2, 3, 5, 6, 7, 8, 9, 10, 16)
        slots = (0, 1, 2, 4, 5, 6, 7, 8, 9, 14)
        gear = [
            piece(base + n, kind, 5, equipment_slot=slot)
            for n, (kind, slot) in enumerate(zip(types, slots, strict=True))
        ]
        gear += [piece(base + 50 + n, 11, 5) for n in range(2)]
        gear += [piece(base + 60 + n, 12, 5) for n in range(2)]
        row = seat_row(family="A" * 120)
        (one,) = judge(gear, seat=row, orders={"A" * 120: 60})
        self.assertLessEqual(len(one.command), 255)
        for guid in (base + 50, base + 51, base + 60, base + 61):
            self.assertIn(":%d " % guid, one.command)


class AskedOnce(unittest.TestCase):
    GEAR = (piece(11, 1, 10),)

    def state(self, *asks, holds=None, orders=None):
        (one,) = judge(self.GEAR, asks=asks, holds=holds, orders=orders)
        return one.state, one.command

    def test_an_order_on_its_way_is_the_answer(self):
        for status in ("pending", "claimed"):
            with self.subTest(status=status):
                self.assertEqual((fireoutfit.WAITS, ""), self.state(ask(status)))

    def test_a_set_that_was_worn_is_left_alone(self):
        worn = ask("delivered", "", age=60)
        self.assertEqual(
            (fireoutfit.WEARS, ""), self.state(worn, holds={"Testbear": False})
        )
        # The hold has ended: the raid is over for this seat.
        self.assertEqual((fireoutfit.DONE, ""), self.state(worn))

    def test_a_set_held_by_somebody_elses_order_is_left_alone(self):
        self.assertEqual((fireoutfit.WEARS, ""), self.state(holds={"Testbear": False}))

    def test_a_set_on_its_way_back_is_waited_for(self):
        self.assertEqual((fireoutfit.WAITS, ""), self.state(holds={"Testbear": True}))

    def test_a_refusal_that_can_pass_is_asked_again_after_the_wait(self):
        for detail in (
            "the character is in combat",
            "the character is dead",
            "the character is not in the world",
            "target not online",
            "the former set is still on its way back",
        ):
            with self.subTest(detail=detail):
                state, command = self.state(ask(detail=detail, age=60))
                self.assertEqual((fireoutfit.REFUSED, ""), (state, command))
                state, command = self.state(ask(detail=detail, age=600))
                self.assertEqual(fireoutfit.ASK, state)
                self.assertEqual("wear-outfit 0:11 for Alpha", command)

    def test_a_set_partly_on_is_asked_for_in_the_same_words(self):
        # The module takes no other set while one is held.
        partly = ask(
            detail="the server refused at least one piece; see the slots, and send "
            "the same order again",
            command="wear-outfit 0:11 14:12 for Alpha",
        )
        self.assertEqual(
            (fireoutfit.ASK, "wear-outfit 0:11 14:12 for Alpha"),
            self.state(partly, holds={"Testbear": False}),
        )

    def test_any_other_refusal_is_not_repeated(self):
        for detail in (
            "a person is playing this character",
            "piece 11 for slot 0 is not carried",
            "another set is held; send outfit-back first",
            "",
        ):
            with self.subTest(detail=detail):
                self.assertEqual(
                    (fireoutfit.REFUSED, ""), self.state(ask(detail=detail))
                )

    def test_the_asking_ends(self):
        again = [
            ask(detail="the character is dead", age=600 * (n + 1))
            for n in range(fireoutfit.MAX_ASKS)
        ]
        self.assertEqual(fireoutfit.ASK, self.state(*again[:-1])[0])
        self.assertEqual(fireoutfit.REFUSED, self.state(*again)[0])

    def test_an_answer_from_before_this_order_or_evening_does_not_count(self):
        worn = ask("delivered", "", age=5000)
        self.assertEqual(fireoutfit.ASK, self.state(worn, orders={"Alpha": 4000})[0])
        old = ask("delivered", "", age=6 * 3600)
        self.assertEqual(fireoutfit.ASK, self.state(old, orders={"Alpha": 90000})[0])


class TheLine(unittest.TestCase):
    def test_it_counts_the_seats_and_names_the_refused_and_the_banked(self):
        def one(name, state, why="", banked=0):
            return fireoutfit.Verdict("Alpha", name, state, "", why, banked)

        said = fireoutfit.lines(
            [
                one("Mainy", fireoutfit.WEARS),
                one("Offy", fireoutfit.ASK, banked=2),
                one("Mendy", fireoutfit.REFUSED, "the character is dead"),
                one("Salvy", fireoutfit.NONE, banked=1),
            ]
        )
        self.assertEqual(
            [
                "Alpha: 4 seats have a fire target, 1 wear their set, 1 asked now, "
                "0 wait, 0 are done, 1 carry no fire piece; refused: Mendy (the "
                "character is dead); better pieces in the bank: Offy 2, Salvy 1"
            ],
            said,
        )

    def test_nothing_to_say_without_seats(self):
        self.assertEqual([], fireoutfit.lines([]))


class WhatIsNotGoods(unittest.TestCase):
    def test_the_held_and_the_former_pieces_of_a_hold(self):
        hold = {"name": "Testbear", "pieces": "0:11 14:12", "former": "0:91 14:0"}
        rows = fireoutfit.keep_rows([hold], [], [])
        self.assertEqual({11, 12, 91}, {r["item_guid"] for r in rows})
        self.assertEqual({"Testbear"}, {r["character_name"] for r in rows})

    def test_an_order_on_its_way_covers_its_pieces_and_what_is_worn_now(self):
        order = {"name": "Testbear", "command": "wear-outfit 0:11 for Alpha 5"}
        worn = [
            {"name": "Testbear", "item_guid": 91},
            {"name": "Mendy", "item_guid": 92},
        ]
        rows = fireoutfit.keep_rows([], [order], worn)
        self.assertEqual({11, 91}, {r["item_guid"] for r in rows})


if __name__ == "__main__":
    unittest.main()
