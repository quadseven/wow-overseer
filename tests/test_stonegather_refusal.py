"""Retryable walk refusals that never began rest briefly and spend no try (#2571).

Invented family and seat names only (Oak, Ash, Elm, Fir, Yew, Birch, Cedar, Maple).
"""

import asyncio
import json
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import stonegather
    from test_guildsocial_bridge import bridge

STONE = types.SimpleNamespace(
    map_id=0,
    x=-7500.0,
    y=-1200.0,
    command="walk object:179586 cap:3000",
)


def _seat(name: str, dist: float, *, group: int = 0, family: bool = False):
    return stonegather.Seat(
        name=name,
        role="dps",
        map_id=0,
        x=STONE.x + dist,
        y=STONE.y,
        alive=True,
        in_combat=False,
        busy=False,
        head=False,
        family=family,
        group=group,
    )


def _refused_json(reason: str, retryable: bool = True) -> str:
    return json.dumps(
        {
            "outcome": "refused",
            "reason": reason,
            "retryable": retryable,
        }
    )


def _ended_json(outcome: str, reason: str, retryable: bool = True) -> str:
    return json.dumps(
        {
            "outcome": outcome,
            "reason": reason,
            "retryable": retryable,
        }
    )


class StoneWalkRetryableRefusal(unittest.TestCase):
    def test_walk_refused_retryable_reads_result_json_not_one_sentence(self):
        # All four live refusal shapes from 14:51-15:32Z have outcome=refused + retryable=true.
        for reason in (
            "character is on a flight path",
            "the realm has as many far walks under way as it allows",
            "held by another verb",
            "a walk is already under way for this character",
            "some future retryable refusal wording",
        ):
            with self.subTest(reason=reason):
                self.assertTrue(
                    stonegather.walk_refused_retryable(
                        "error", _refused_json(reason, retryable=True)
                    )
                )

        # Permanent refusal (retryable=false) is NOT a short-rest retryable refusal.
        self.assertFalse(
            stonegather.walk_refused_retryable(
                "error", _refused_json("wrong continent", retryable=False)
            )
        )
        # A walk that BEGAN and ended short (outcome != refused) keeps full rest.
        for outcome in ("entered_combat", "timed_out", "stalled", "dead"):
            with self.subTest(outcome=outcome):
                self.assertFalse(
                    stonegather.walk_refused_retryable(
                        "error", _ended_json(outcome, "walk ended", retryable=True)
                    )
                )
        # Applied walk is never a refusal.
        self.assertFalse(
            stonegather.walk_refused_retryable(
                "applied", '{"outcome":"arrived","retryable":false}'
            )
        )

    def test_pair_rests_retryable_refusal_120s_never_same_minute_and_keeps_1800s_for_ended_walk(
        self,
    ):
        self.assertEqual(stonegather.WALK_REFUSAL_REST_SECONDS, 120.0)
        seats = [_seat("Ash", 10.0), _seat("Elm", 500.0), _seat("Fir", 2500.0)]

        # At age=59s (same minute): Elm is resting, Fir is picked instead.
        step_same_min = stonegather.pair(
            seats,
            STONE,
            {"Elm": stonegather.Walk(59.0, open=False, retryable_refusal=True)},
            waited=60.0,
        )
        self.assertEqual(step_same_min.walkers, ("Fir",))

        # At age=120s: Elm is rested and picked again (nearest).
        step_after_rest = stonegather.pair(
            seats,
            STONE,
            {"Elm": stonegather.Walk(120.0, open=False, retryable_refusal=True)},
            waited=120.0,
        )
        self.assertEqual(step_after_rest.walkers, ("Elm",))

        # A walk that began and ended short (retryable_refusal=False) still rests 1800s.
        step_ended = stonegather.pair(
            seats,
            STONE,
            {"Elm": stonegather.Walk(900.0, open=False, retryable_refusal=False)},
            waited=900.0,
        )
        self.assertEqual(step_ended.walkers, ("Fir",))

    def test_pair_asks_two_walkers_when_nearest_was_just_refused_so_no_pass_is_lost(
        self,
    ):
        seats = [_seat("Elm", 500.0), _seat("Fir", 700.0), _seat("Yew", 900.0)]
        step = stonegather.pair(
            seats,
            STONE,
            {"Elm": stonegather.Walk(20.0, open=False, retryable_refusal=True)},
            waited=20.0,
        )
        self.assertEqual(step.walkers, ("Fir", "Yew"))

    def test_regather_spends_no_try_on_retryable_refusal_and_rests_120s(self):
        seats = [
            stonegather.Seat("Oak", "tank", 0, -7000, -1200, head=True, group=100),
            _seat("Ash", 10.0, group=100),
            _seat("Elm", 500.0, group=100),
            _seat("Fir", 2500.0, group=100),
        ]
        # Elm refused 120s ago -> eligible again for regather (shorter than 300s).
        step = stonegather.regather(
            seats,
            STONE,
            {"Elm": stonegather.Walk(120.0, open=False, retryable_refusal=True)},
            tries={"Elm": 0},
        )
        self.assertEqual(step.walkers, ("Elm",))

        # In bridge._raid_stone_regather, a retryable refusal spends NO try of MAX_REGATHER_WALKS.
        book = {"walk_pending": {"Elm"}, "walk_tries": {}}
        walks = {"Elm": stonegather.Walk(30.0, open=False, retryable_refusal=True)}
        owner = types.SimpleNamespace(_raid_stone_hold=lambda: None)
        with (
            mock.patch.object(bridge, "_raid_stone_active_walks", return_value=walks),
            mock.patch.object(bridge, "_insert_corps_row", return_value=99),
        ):
            asyncio.run(
                bridge.Bridge._raid_stone_regather(owner, "Oak", seats, STONE, book)
            )
        self.assertEqual(book["walk_tries"].get("Elm", 0), 0)

        # An ended walk (retryable_refusal=False, busy=False) DOES spend a try.
        book2 = {"walk_pending": {"Elm"}, "walk_tries": {}}
        walks2 = {"Elm": stonegather.Walk(30.0, open=False, retryable_refusal=False)}
        with (
            mock.patch.object(bridge, "_raid_stone_active_walks", return_value=walks2),
            mock.patch.object(bridge, "_insert_corps_row", return_value=99),
        ):
            asyncio.run(
                bridge.Bridge._raid_stone_regather(owner, "Oak", seats, STONE, book2)
            )
        self.assertEqual(book2["walk_tries"].get("Elm", 0), 1)

    def test_bridge_raid_stone_walks_selects_result_and_sets_retryable_refusal(self):
        self.assertIn("result", bridge._RAID_STONE_WALKS_SQL)
        cur = mock.MagicMock()
        cur.fetchall.return_value = [
            {
                "target_name": "Elm",
                "status": "error",
                "detail": "character is on a flight path",
                "result": _refused_json("character is on a flight path", True),
                "age": 45.0,
                "since": 44.0,
            },
            {
                "target_name": "Fir",
                "status": "error",
                "detail": "entered combat on the way",
                "result": _ended_json("entered_combat", "entered combat", True),
                "age": 200.0,
                "since": 180.0,
            },
        ]
        walks = bridge._raid_stone_walks(cur)
        self.assertTrue(walks["Elm"].retryable_refusal)
        self.assertTrue(walks["Elm"].no_try)
        self.assertFalse(walks["Fir"].retryable_refusal)
        self.assertFalse(walks["Fir"].no_try)

    def test_replay_21_refusals_recovers_nearest_seat_within_two_minutes_of_landing(
        self,
    ):
        # Replay the 14:51-15:32Z pattern: Ash is at the stone; 21 seats stand at
        # increasing distances (500..2500y). Passes run every 70s.
        # Seat-0 (nearest, 500y) is on a flight path until t=140s; seats 1..14 are
        # on flight paths, 15..18 hit far-walk cap, 19 held by another verb, 20 busy.
        seats = [_seat("Ash", 10.0)] + [
            _seat("Seat%02d" % i, 500.0 + i * 100.0) for i in range(21)
        ]
        walks: dict = {}
        started_at = None
        picked_seat = None
        for step_idx in range(10):
            now = step_idx * 70.0
            aged = {
                name: stonegather.Walk(
                    now - t0,
                    open=w.open,
                    busy=w.busy,
                    retryable_refusal=w.retryable_refusal,
                )
                for name, (t0, w) in walks.items()
            }
            decision = stonegather.pair(seats, STONE, aged, waited=now)
            # One is missing; after a refusal SPARE_WALKERS more are asked with it.
            spare = stonegather.SPARE_WALKERS if walks else 0
            self.assertEqual(len(decision.walkers), 1 + spare)
            # Seat00 lands from its flight path at t=140s; every other seat stays refused.
            if "Seat00" in decision.walkers and now >= 140.0:
                started_at = now
                picked_seat = "Seat00"
                break
            for who in decision.walkers:
                walks[who] = (
                    now,
                    stonegather.Walk(0.0, open=False, retryable_refusal=True),
                )
        self.assertEqual(picked_seat, "Seat00")
        # Asked at t=0 (refused), rests 120s, re-picked at t=140s (2m20s) instead of 1800s!
        self.assertEqual(started_at, 140.0)


if __name__ == "__main__":
    unittest.main()
