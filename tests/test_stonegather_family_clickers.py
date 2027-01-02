"""Non-head family seats may walk to the meeting stone and click once stone_stander is live (#2571).

Invented family and seat names only (Oak, Ash, Elm, Fir, Yew, Birch, Cedar).
"""

import asyncio
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import stonegather
    from test_guildsocial_bridge import bridge

STONE = types.SimpleNamespace(
    map_id=0,
    x=-7625.0,
    y=-1226.0,
    command="walk object:179586 cap:3000",
)


def _seat(
    name: str,
    dist: float,
    *,
    role: str = "dps",
    group: int = 100,
    head: bool = False,
    family: bool = False,
    map_id: int = 0,
):
    return stonegather.Seat(
        name=name,
        role=role,
        map_id=map_id,
        x=STONE.x + dist,
        y=STONE.y,
        alive=True,
        in_combat=False,
        busy=False,
        head=head,
        family=family,
        group=group,
    )


class FamilySeatsClickMeetingStoneWithBuildFact(unittest.TestCase):
    def test_capability_fact_parses_stone_and_fails_closed_otherwise(self):
        self.assertEqual(stonegather.STONE_STANDER_FACT, "stone_stander")
        self.assertEqual(stonegather.STONE_STANDER_CAPABILITY, "stone")
        self.assertTrue(stonegather.family_clickers_supported("stone"))
        self.assertTrue(stonegather.family_clickers_supported(" STONE "))
        self.assertFalse(stonegather.family_clickers_supported(""))
        self.assertFalse(stonegather.family_clickers_supported(None))
        self.assertFalse(stonegather.family_clickers_supported("other"))

    def test_without_build_fact_family_seats_are_excluded_as_today(self):
        seats = [
            _seat("Oak", 10.0, role="tank", head=True, family=True),
            _seat("Ash", 10.0, family=True),
            _seat("Elm", 15.0, family=True),
            _seat("Birch", 600.0),
        ]
        # Without allow_family, neither clickers nor regather uses family seats.
        self.assertEqual(stonegather.clickers(seats, STONE, allow_family=False), ())
        step = stonegather.regather(seats, STONE, {}, allow_family=False)
        self.assertEqual(step.walkers, ("Birch",))
        self.assertIsNone(stonegather.summon(seats, STONE, 229, {}, allow_family=False))

    def test_with_build_fact_both_non_head_family_seats_walk_and_click_head_never(self):
        # Head (Oak) + two nearby family seats (Ash, Elm at 100y, like Zrog/Oz at the door)
        # + far guild seats (Birch 600y, Cedar 750y) + far family seat (Yew 300y > 200y).
        seats = [
            _seat("Oak", 5.0, role="tank", head=True, family=True),
            _seat("Ash", 100.0, family=True),
            _seat("Elm", 110.0, family=True),
            _seat("Yew", 300.0, family=True),
            _seat("Birch", 600.0),
            _seat("Cedar", 750.0),
        ]
        # Regather picks nearest eligible non-head seats: Ash and Elm (NOT Oak, NOT Yew > 200y).
        step = stonegather.regather(seats, STONE, {}, allow_family=True)
        self.assertEqual(step.walkers, ("Ash", "Elm"))
        self.assertNotIn("Oak", step.walkers)
        self.assertNotIn("Yew", step.walkers)

        # Once Ash and Elm stand at the stone (<= 35y), they click and summon Birch (far).
        at_stone = [
            _seat("Oak", 5.0, role="tank", head=True, family=True),
            _seat("Ash", 10.0, family=True),
            _seat("Elm", 15.0, family=True),
            _seat("Birch", 600.0),
        ]
        clickers = stonegather.clickers(at_stone, STONE, allow_family=True)
        self.assertEqual(clickers, ("Ash", "Elm"))
        self.assertNotIn("Oak", clickers)
        # Pair is NOT let go while far seat Birch remains un-summoned.
        self.assertFalse(stonegather.gathered(at_stone, STONE, 229, {}))
        call = stonegather.summon(at_stone, STONE, 229, {}, allow_family=True)
        self.assertIsNotNone(call)
        self.assertEqual(call.who, "Birch")
        self.assertEqual((call.clicker, call.helper), ("Ash", "Elm"))

    def test_bridge_reads_stone_stander_build_fact_and_gates_regather_and_summon(self):
        self.assertIn("overseer_build", bridge._MODULE_STONE_STANDER_SQL)
        self.assertIn(stonegather.STONE_STANDER_FACT, bridge._MODULE_STONE_STANDER_SQL)

        seats = [
            _seat("Oak", 5.0, role="tank", head=True, family=True),
            _seat("Ash", 100.0, family=True),
            _seat("Elm", 110.0, family=True),
            _seat("Birch", 600.0),
        ]
        owner = types.SimpleNamespace(
            _raid_stone_hold=lambda: None,
            _raid_stone_recall=mock.Mock(),
            _raid_stone_entry=mock.AsyncMock(return_value=False),
            _raid_stone_release=mock.AsyncMock(),
            _raid_stone_summon=mock.AsyncMock(return_value={"status": "applied"}),
        )
        book = {"seats": {}, "released": False}
        inserted = []

        def fake_insert(name, row):
            inserted.append(name)
            return len(inserted)

        owner._raid_stone_regather = types.MethodType(
            bridge.Bridge._raid_stone_regather, owner
        )
        with (
            mock.patch.object(bridge, "_fetch_module_stone_stander", return_value=True),
            mock.patch.object(bridge, "_raid_stone_active_walks", return_value={}),
            mock.patch.object(bridge, "_insert_corps_row", side_effect=fake_insert),
        ):
            asyncio.run(
                bridge.Bridge._raid_stone_step(
                    owner, ("Oak", 1, seats, STONE, 229), book
                )
            )
        self.assertEqual(inserted, ["Ash", "Elm"])

        # When build fact is absent (False), _raid_stone_step keeps family excluded.
        inserted.clear()
        book_off = {"seats": {}, "released": False}
        with (
            mock.patch.object(
                bridge, "_fetch_module_stone_stander", return_value=False
            ),
            mock.patch.object(bridge, "_raid_stone_active_walks", return_value={}),
            mock.patch.object(bridge, "_insert_corps_row", side_effect=fake_insert),
        ):
            asyncio.run(
                bridge.Bridge._raid_stone_step(
                    owner, ("Oak", 1, seats, STONE, 229), book_off
                )
            )
        self.assertEqual(inserted, ["Birch"])

    def test_fetch_module_stone_stander_logs_and_returns_false_on_db_error(self):
        class _BoomError(bridge.pymysql.err.MySQLError):
            pass

        with (
            mock.patch.object(
                bridge, "_connect", side_effect=_BoomError(2006, "gone away")
            ),
            self.assertLogs(bridge.log, level="WARNING") as logs,
        ):
            self.assertFalse(bridge._fetch_module_stone_stander())
        self.assertTrue(any("stone_stander" in line for line in logs.output))


if __name__ == "__main__":
    unittest.main()
