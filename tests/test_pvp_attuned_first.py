"""A raid seat that owes the attunement stays out of the battleground queue
(#4689). A queued member is asked to no dungeon, so a queue that never starts
kept seats from the Blackrock Depths run the attunement needs."""

import asyncio
import unittest
from unittest import mock

import guildjobs
import pvpgear
from test_guildsocial_bridge import bridge
from test_pvp_cohort import filler, queuing, recent_row, rows, wanter


def gated(seekers, owing=(), recent=(), maps=None, minimum=5):
    aims = pvpgear.plan_aims(seekers)
    maps = maps or {}
    moves = {
        n: pvpgear.next_move(a, maps.get(n, 0), False, recent) for n, a in aims.items()
    }
    return pvpgear.gate(
        aims, moves, seekers, {"wsg": minimum}, recent, maps, frozenset(owing)
    )


class AttunedFirst(unittest.TestCase):
    def test_a_seat_that_owes_it_does_not_queue_and_is_not_counted(self):
        seekers = rows("W", 5)
        _aims, moves, _cohorts = gated(seekers)
        self.assertEqual(len(queuing(moves)), 5)
        aims, moves, cohorts = gated(seekers, owing=["W00"])
        self.assertNotIn("W00", aims)
        self.assertEqual(queuing(moves), [])
        self.assertEqual([c.count for c in cohorts], [4])

    def test_an_earlier_queue_holds_no_seat_that_owes_it(self):
        recent = (
            recent_row("Want", "bg-queue wsg", 5),
            recent_row("Fill", "bg-queue wsg", 5),
        )
        seekers = [wanter("Want"), filler("Fill")]
        _aims, moves, _cohorts = gated(seekers, recent=recent)
        self.assertTrue(moves["Want"].holds and moves["Fill"].holds)
        aims, moves, _cohorts = gated(seekers, owing=["Want", "Fill"], recent=recent)
        self.assertEqual((aims, moves), ({}, {}))

    def test_a_seat_that_owes_it_fills_no_cohort(self):
        seekers = [*rows("W", 4), filler("Fill")]
        self.assertEqual(gated(seekers)[2][0].fillers, ("Fill",))
        self.assertEqual(gated(seekers, owing=["Fill"])[2][0].fillers, ())

    def test_a_seat_inside_a_battleground_plays_it_out(self):
        maps = {"Want": pvpgear.WSG.map_id, "Fill": pvpgear.WSG.map_id}
        recent = (recent_row("Fill", "bg-queue wsg", 5),)
        _aims, moves, _cohorts = gated(
            [wanter("Want"), filler("Fill")], ["Want", "Fill"], recent, maps
        )
        self.assertEqual({m.kind for m in moves.values()}, {pvpgear.INSIDE})

    def test_a_seat_with_the_honor_still_buys_its_item(self):
        rich = pvpgear.replace(wanter("Rich"), honor=5000)
        _aims, moves, _cohorts = gated([rich], owing=["Rich"])
        self.assertIn(moves["Rich"].kind, (pvpgear.BUY, pvpgear.ACROSS))


def member(name):
    return guildjobs.Member(
        name=name, guild="Cave", role=guildjobs.RAIDER, level=60,
        online=True, map_id=0, x=0.0, y=0.0, eligible=True,
    )  # fmt: skip


class ThePass(unittest.TestCase):
    def test_the_pass_frees_an_unattuned_seat_and_asks_about_seats_alone(self):
        """The planner's own pass: the seat's earlier hold is dropped, and a
        member with no seat keeps its queue."""
        recent = tuple(recent_row(n, "bg-queue wsg", 5) for n in ("Seat", "Corps"))
        facts = {
            "seekers": [wanter("Seat"), wanter("Corps")],
            "minimums": {"wsg": 5}, "maps": {}, "carried": {}, "crossings": {},
        }  # fmt: skip
        asked = []

        def unattuned(names):
            asked.extend(names)
            return frozenset(names)

        loop = mock.Mock(_pvp_held={"Seat": True})
        with (
            mock.patch.object(pvpgear, "enabled", return_value=True),
            mock.patch.object(bridge, "_fetch_pvp_facts", return_value=facts),
            mock.patch.object(bridge, "_unattuned", side_effect=unattuned),
            mock.patch.object(
                bridge.seatbags, "is_seat", side_effect=lambda m: m.name == "Seat"
            ),
        ):
            asyncio.run(
                bridge.Bridge._job_pvp_moves(
                    loop, [member("Seat"), member("Corps")], recent
                )
            )
        self.assertEqual(asked, ["Seat"])
        self.assertEqual([n for n, h in loop._pvp_held.items() if h], ["Corps"])


class TheRead(unittest.TestCase):
    def read(self, names, done=(), on=True):
        conn = mock.MagicMock()
        cur = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [{"name": n, "quest": 7848} for n in done]
        with (
            mock.patch.object(bridge, "_connect", return_value=conn),
            mock.patch.object(bridge.attunestep, "enabled", return_value=on),
        ):
            return bridge._unattuned(names)

    def test_a_seat_with_the_reward_owes_nothing(self):
        self.assertEqual(self.read(["A", "B"], done=["A"]), {"B"})

    def test_nobody_owes_it_while_the_step_is_off_or_there_is_no_seat(self):
        self.assertEqual(self.read(["A"], on=False), frozenset())
        self.assertEqual(self.read([]), frozenset())


if __name__ == "__main__":
    unittest.main()
