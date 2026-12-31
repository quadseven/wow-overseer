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
        _aims, moves, _cohorts = gated(seekers, owing=["Want", "Fill"], recent=recent)
        self.assertFalse(moves["Want"].holds or moves["Fill"].holds)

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


def answered(name, command, age, outcome, status="delivered"):
    return recent_row(name, command, age, status, '{"outcome":"%s"}' % outcome)


class LeavesTheQueue(unittest.TestCase):
    """The module refuses a whole run over one member still in a queue."""

    def move(self, *recent, owing=("Seat",), maps=None):
        _aims, moves, _cohorts = gated([filler("Seat")], owing, recent, maps)
        return moves.get("Seat")

    def test_a_seat_in_a_queue_leaves_the_one_it_is_in(self):
        for age in (5, 600):
            with self.subTest(age=age):
                row = answered("Seat", "bg-queue av", age, "already")
                aims, moves, _cohorts = gated([filler("Seat")], ["Seat"], (row,))
                self.assertIn("leaves the Alterac Valley queue", moves["Seat"].said)
                with mock.patch.object(bridge, "_insert_corps_row") as insert:
                    insert.return_value = 1
                    self.assertEqual(bridge._leave_queues(aims, moves), ({}, {}))
                ((name, leave),) = [c.args for c in insert.call_args_list]
                self.assertEqual(
                    (name, leave.kind, leave.command), ("Seat", "guild", "bg-leave av")
                )
                self.assertEqual(guildjobs.action_of(leave.source), pvpgear.ACTION)

    def test_no_leave_is_asked(self):
        queue = answered("Seat", "bg-queue av", 60, "queued")
        for why, recent, kw in (
            ("never queued", (), {}),
            (
                "the queue was refused",
                (answered("Seat", "bg-queue av", 60, "refused", "error"),),
                {},
            ),
            ("it left", (answered("Seat", "bg-leave av", 30, "left"), queue), {}),
            (
                "asked just now",
                (answered("Seat", "bg-leave av", 3, "refused", "error"), queue),
                {},
            ),
            ("it owes nothing", (queue,), {"owing": ()}),
        ):
            with self.subTest(why=why):
                move = self.move(*recent, **kw)
                self.assertNotEqual(getattr(move, "kind", ""), pvpgear.LEAVE)

    def test_a_refused_leave_is_asked_again_later(self):
        queue = answered("Seat", "bg-queue av", 60, "queued")
        refused = answered(
            "Seat", "bg-leave av", pvpgear.LEAVE_RETRY_MINUTES, "refused", "error"
        )
        self.assertEqual(self.move(refused, queue).kind, pvpgear.LEAVE)
        pending = answered(
            "Seat", "bg-leave av", pvpgear.LEAVE_RETRY_MINUTES, "", "pending"
        )
        self.assertNotEqual(
            getattr(self.move(pending, queue), "kind", ""), pvpgear.LEAVE
        )

    def test_a_seat_inside_a_battleground_does_not_leave(self):
        queue = answered("Seat", "bg-queue wsg", 5, "queued")
        move = self.move(queue, maps={"Seat": pvpgear.WSG.map_id})
        self.assertEqual(move.kind, pvpgear.INSIDE)


def member(name):
    return guildjobs.Member(
        name=name, guild="Cave", role=guildjobs.RAIDER, level=60,
        online=True, map_id=0, x=0.0, y=0.0, eligible=True,
    )  # fmt: skip


class ThePass(unittest.TestCase):
    def test_the_pass_frees_an_unattuned_seat_and_asks_about_seats_alone(self):
        """The planner's own pass: the seat's earlier hold is dropped and its
        leave is written there, whatever its next job step would be. A member
        with no seat keeps its queue."""
        recent = tuple(
            answered(n, "bg-queue wsg", 5, "queued") for n in ("Seat", "Corps")
        )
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
            mock.patch.object(bridge, "_insert_corps_row", return_value=1) as insert,
            mock.patch.object(
                bridge.seatbags, "is_seat", side_effect=lambda m: m.name == "Seat"
            ),
        ):
            planned = asyncio.run(
                bridge.Bridge._job_pvp_moves(
                    loop, [member("Seat"), member("Corps")], recent
                )
            )
        self.assertEqual(asked, ["Seat"])
        ((name, leave),) = [c.args for c in insert.call_args_list]
        self.assertEqual((name, leave.command), ("Seat", "bg-leave wsg"))
        self.assertEqual(list(planned), ["Corps"])
        self.assertEqual([n for n, h in loop._pvp_held.items() if h], ["Corps"])

    def test_the_pass_takes_out_the_healer_an_ask_lacks(self):
        """The need the guild social pass left on the bridge is read here, and
        the leave is written for one healer of the two in the queue."""
        recent = tuple(
            answered(n, "bg-queue wsg", age, "queued")
            for n, age in (("Early", 9), ("Late", 5))
        )
        seekers = [wanter("Early"), wanter("Late")]
        facts = {
            "seekers": seekers,
            "minimums": {"wsg": 5}, "maps": {}, "carried": {}, "crossings": {},
        }  # fmt: skip
        loop = mock.Mock(
            _pvp_held={},
            _healers_short={seekers[0].guild: (1, frozenset({"Early", "Late"}))},
        )
        with (
            mock.patch.object(pvpgear, "enabled", return_value=True),
            mock.patch.object(bridge, "_fetch_pvp_facts", return_value=facts),
            mock.patch.object(bridge, "_unattuned", return_value=frozenset()),
            mock.patch.object(bridge, "_insert_corps_row", return_value=1) as insert,
            mock.patch.object(bridge.seatbags, "is_seat", return_value=False),
        ):
            asyncio.run(
                bridge.Bridge._job_pvp_moves(
                    loop, [member("Early"), member("Late")], recent
                )
            )
        ((name, leave),) = [c.args for c in insert.call_args_list]
        self.assertEqual((name, leave.command), ("Early", "bg-leave wsg"))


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
