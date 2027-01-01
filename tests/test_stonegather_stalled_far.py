"""A raid seat stuck >60y from the door for 3 minutes with no open walk counts as far (#2571).

Invented family and seat names only (Oak, Ash, Elm, Fir, Yew, Birch).
"""

import asyncio
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import stonegather
    from test_guildsocial_bridge import bridge

# Blackrock-like geometry: stone 107y west of the door.
DOOR = types.SimpleNamespace(map_id=0, x=-7518.0, y=-1239.0)
STONE = types.SimpleNamespace(
    map_id=0,
    x=-7625.0,
    y=-1226.0,
    command="walk object:179586 cap:3000",
)


def _seat(
    name: str,
    x: float,
    y: float,
    *,
    role: str = "dps",
    group: int = 100,
    head: bool = False,
    map_id: int = 0,
):
    return stonegather.Seat(
        name=name,
        role=role,
        map_id=map_id,
        x=x,
        y=y,
        alive=True,
        in_combat=False,
        busy=False,
        head=head,
        family=False,
        group=group,
    )


class StalledSeatNearDoorCountsAsFar(unittest.TestCase):
    def test_stalled_seats_requires_three_minutes_unmoved_and_no_open_walk(self):
        # Fir stands 191y from the door, Yew stands 231y from the door.
        fir = _seat("Fir", DOOR.x - 191.0, DOOR.y)
        yew = _seat("Yew", DOOR.x - 231.0, DOOR.y)
        seen = {}

        # First read records position: never stalled on first read.
        self.assertEqual(
            stonegather.stalled_seats([fir, yew], seen, now=1000.0, walks={}),
            frozenset(),
        )
        # Under 3 minutes (179s): not stalled yet.
        self.assertEqual(
            stonegather.stalled_seats([fir, yew], seen, now=1179.0, walks={}),
            frozenset(),
        )
        # At 3 minutes (180s): Fir has no open walk -> stalled; Yew has an open walk -> not stalled.
        walks = {"Yew": stonegather.Walk(age=30.0, open=True)}
        self.assertEqual(
            stonegather.stalled_seats([fir, yew], seen, now=1180.0, walks=walks),
            frozenset({"Fir"}),
        )
        # Moving Fir more than STALLED_MOVE_YARDS resets Fir's stall clock.
        fir_moved = _seat("Fir", DOOR.x - 170.0, DOOR.y)
        self.assertEqual(
            stonegather.stalled_seats([fir_moved, yew], seen, now=1200.0, walks={}),
            frozenset({"Yew"}),
        )

    def test_summon_and_gathered_include_stalled_seat_over_60y_from_door(self):
        # Two clickers at the stone, one seat at the door (25y), one stuck 191y from door.
        seats = [
            _seat("Ash", STONE.x + 5.0, STONE.y),
            _seat("Elm", STONE.x + 8.0, STONE.y),
            _seat("Oak", DOOR.x - 25.0, DOOR.y, role="tank", head=True),
            _seat("Fir", DOOR.x - 191.0, DOOR.y),
        ]
        # Without stalled, Fir (191y from door, <400y from stone) is NOT far -> gathered=True, summon=None.
        self.assertTrue(stonegather.gathered(seats, STONE, 229, {}, door=DOOR))
        self.assertIsNone(stonegather.summon(seats, STONE, 229, {}, door=DOOR))

        # With stalled={"Ash", "Elm", "Oak", "Fir"}:
        # - Ash and Elm are at the stone (<=35y) -> NOT far (clickers are never summoned).
        # - Oak is 25y from the door (<=60y) -> NOT far.
        # - Fir is 191y from the door (>60y) and not at the stone -> FAR!
        stalled = frozenset({"Ash", "Elm", "Oak", "Fir"})
        self.assertFalse(
            stonegather.gathered(seats, STONE, 229, {}, door=DOOR, stalled=stalled)
        )
        call = stonegather.summon(seats, STONE, 229, {}, door=DOOR, stalled=stalled)
        self.assertIsNotNone(call)
        self.assertEqual(call.who, "Fir")
        self.assertEqual((call.clicker, call.helper), ("Ash", "Elm"))

        # When door is unknown (None), stalled seats are NOT counted as far
        # (so seats waiting at a door >60y from its stone are never pulled back).
        self.assertTrue(
            stonegather.gathered(seats, STONE, 229, {}, door=None, stalled=stalled)
        )
        self.assertIsNone(
            stonegather.summon(seats, STONE, 229, {}, door=None, stalled=stalled)
        )

        # Once Fir is spent or enters map 229, gathered becomes True even though Ash/Elm stay stalled at stone.
        asked_spent = {"Fir": stonegather.Ask(tries=stonegather.MAX_TRIES, age=90.0)}
        self.assertTrue(
            stonegather.gathered(
                seats, STONE, 229, asked_spent, door=DOOR, stalled=stalled
            )
        )

    def test_bridge_step_tracks_positions_and_summons_stalled_seat(self):
        seats = [
            _seat("Ash", STONE.x + 5.0, STONE.y),
            _seat("Elm", STONE.x + 8.0, STONE.y),
            _seat("Oak", DOOR.x - 25.0, DOOR.y, role="tank", head=True),
            _seat("Fir", DOOR.x - 191.0, DOOR.y),
        ]
        summoned = []

        async def fake_summon(step):
            summoned.append(step.who)
            return {"status": "applied", "detail": ""}

        owner = types.SimpleNamespace(
            _raid_stone_hold=lambda: None,
            _raid_stone_recall=mock.Mock(),
            _raid_stone_entry=mock.AsyncMock(return_value=False),
            _raid_stone_release=mock.AsyncMock(),
            _raid_stone_regather=mock.AsyncMock(),
            _raid_stone_summon=fake_summon,
        )
        book = {"seats": {}, "released": False}
        order = ("Oak", 1, seats, STONE, 229)

        clock = [1000.0]
        with (
            mock.patch.object(
                bridge, "_fetch_module_stone_stander", return_value=False
            ),
            mock.patch.object(
                bridge, "_raid_stone_hearthing", return_value=frozenset()
            ),
            mock.patch.object(bridge, "_raid_stone_active_walks", return_value={}),
            mock.patch.object(bridge, "_raid_door", return_value=DOOR),
            mock.patch.object(bridge.time, "monotonic", side_effect=lambda: clock[0]),
        ):
            # Pass 1 at t=1000s: records positions, Fir not yet stalled -> no summon.
            book["released"] = True
            asyncio.run(bridge.Bridge._raid_stone_step(owner, order, book))
            self.assertEqual(summoned, [])
            self.assertIn("Fir", book.get("pos", {}))
            # Pass 2 at t=1185s (>=180s later, same position, no open walk): summons Fir!
            clock[0] = 1185.0
            asyncio.run(bridge.Bridge._raid_stone_step(owner, order, book))
        self.assertEqual(summoned, ["Fir"])


if __name__ == "__main__":
    unittest.main()
