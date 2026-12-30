"""A raid seat with a class quest it can work on stays out of the battleground
queue. A class step that waited one pass was enough to put the seat in a queue
or a battleground, and the quest stood still meanwhile. The members here are
invented."""

import asyncio
import unittest
from dataclasses import replace
from unittest import mock

import classquest
import guildjobs
import pvpgear
from test_classquest import book
from test_crossing_slots import AT_ONCE, HAND_IN, row
from test_guildsocial_bridge import bridge
from test_pvp_attuned_first import answered
from test_pvp_cohort import filler, queuing, rows, wanter
from test_raid_seat_musters import ashore, seat

OWES = frozenset({1505})


def over_the_sea(name="Zug", **kw):
    """A seat on its raid's continent whose one open class quest is complete and
    handed in on the other."""
    done = frozenset({1818, 1819})
    return ashore(name, attune="", quests_done=done, **HAND_IN, **kw)


def first(member, recent=(), classes=None):
    return guildjobs.class_quest_first([member], classes or book(), recent)


def class_row(age, **over):
    return row("Zug", age, refusal="", action=classquest.ACTION, **over)


class WhoStaysOut(unittest.TestCase):
    def test_a_seat_with_a_quest_to_work_on(self):
        for why, member in (
            ("a hand-in", seat("Zug", attune="", quests_done=OWES, **HAND_IN)),
            ("a take", seat("Zug", attune="", quests_done=OWES)),
        ):
            with self.subTest(why=why):
                self.assertEqual(first(member), {"Zug"})

    def test_a_step_made_a_moment_ago_does_not_free_it(self):
        # The class cooldown is minutes; a battleground queue lasts far longer.
        member = seat("Zug", attune="", quests_done=OWES)
        self.assertEqual(first(member, (class_row(1),)), {"Zug"})

    def test_a_seat_that_is_owed_a_boat(self):
        member = over_the_sea()
        self.assertEqual(first(member), {"Zug"})
        # Under way, or landed: the crossing went through.
        self.assertEqual(first(member, (row("Zug", 2, refusal=""),)), {"Zug"})


class WhoMayGo(unittest.TestCase):
    def test_a_seat_done_with_its_class_quests(self):
        self.assertEqual(first(seat("Zug", attune="")), frozenset())

    def test_a_dead_or_offline_seat_and_a_pass_with_no_book(self):
        owes = dict(attune="", quests_done=OWES)
        self.assertEqual(first(seat("Zug", alive=False, **owes)), frozenset())
        self.assertEqual(first(seat("Zug", online=False, **owes)), frozenset())
        got = guildjobs.class_quest_first([seat("Zug", **owes)], None)
        self.assertEqual(got, frozenset())

    def test_a_seat_whose_crossing_was_just_refused_still_stays_out(self):
        refused = row("Zug", 2, refusal=AT_ONCE)
        for why, member in (
            ("kept to its raid's continent", over_the_sea()),
            ("its guild has cleared the raid", replace(over_the_sea(), raid_map=None)),
        ):
            with self.subTest(why=why):
                self.assertEqual(first(member, (refused,)), {"Zug"})

    def test_a_seat_whose_step_waits_still_stays_out(self):
        member = seat("Zug", attune="", quests_done=OWES)
        for name, held in (
            ("class_yield", "it steps aside"),
            ("class_walk_backoff", 9),
            ("deadly_way_note", "its way kills"),
            ("_failed_road_note", "its road failed"),
            ("_respawn_note", "it waits for a respawn"),
        ):
            with (
                self.subTest(hold=name),
                mock.patch.object(guildjobs, name, return_value=held),
            ):
                self.assertEqual(first(member), {"Zug"})

    def test_a_seat_behind_raid_class_away_cap_still_stays_out(self):
        members = [
            over_the_sea(name=f"Seat{i:02d}")
            for i in range(guildjobs.RAID_CLASS_AWAY + 3)
        ]
        got = guildjobs.class_quest_first(members, book(), ())
        self.assertEqual(got, {m.name for m in members})


class TheClock(unittest.TestCase):
    def test_a_copy_reads_the_clock_and_starts_none(self):
        clock = classquest.Owing()
        clock.idle("Zug", "mark", 0.0)
        copied = clock.copy()
        self.assertTrue(copied.expired("Zug", "mark", 7200.0, 1))
        self.assertEqual(copied.idle("Zug", "new mark", 7200.0), 0.0)
        self.assertTrue(clock.expired("Zug", "mark", 7200.0, 1))

    def test_the_bridges_saving_clock_copies_to_one_that_saves_nothing(self):
        copied = bridge._PersistentOwing().copy()
        with mock.patch.object(bridge, "_memo_upsert") as save:
            copied.idle("Zug", "mark", 0.0)
        save.assert_not_called()


class TheGate(unittest.TestCase):
    def gated(self, seekers, questing, recent=(), maps=None):
        aims = pvpgear.plan_aims(seekers)
        maps = maps or {}
        moves = {
            n: pvpgear.next_move(a, maps.get(n, 0), False, recent)
            for n, a in aims.items()
        }
        return pvpgear.gate(
            aims, moves, seekers, {"wsg": 5}, recent, maps, questing=questing
        )

    def test_it_neither_queues_nor_fills_a_cohort(self):
        _aims, moves, cohorts = self.gated(rows("W", 5), ["W00"])
        self.assertEqual((queuing(moves), cohorts[0].count), ([], 4))
        _aims, _moves, cohorts = self.gated([*rows("W", 4), filler("Zug")], ["Zug"])
        self.assertEqual(cohorts[0].fillers, ())

    def test_it_leaves_its_queue_and_the_line_says_why(self):
        queued = answered("Zug", "bg-queue av", 60, "queued")
        _aims, moves, _cohorts = self.gated([filler("Zug")], ["Zug"], (queued,))
        self.assertEqual(moves["Zug"].kind, pvpgear.LEAVE)
        self.assertEqual(
            moves["Zug"].said,
            "Zug leaves the Alterac Valley queue: its class quest comes first",
        )

    def test_it_plays_out_the_battleground_it_is_in(self):
        maps = {"Zug": pvpgear.WSG.map_id}
        _aims, moves, _cohorts = self.gated([wanter("Zug")], ["Zug"], (), maps)
        self.assertEqual(moves["Zug"].kind, pvpgear.INSIDE)


class ThePass(unittest.TestCase):
    def test_only_a_raid_seat_is_kept_out(self):
        """The bridge's own pass, the seat and a member with no seat both with
        the same open class quest."""
        members = [seat(n, attune="", quests_done=OWES) for n in ("Zug", "Grug")]
        recent = tuple(
            answered(n, "bg-queue wsg", 5, "queued") for n in ("Zug", "Grug")
        )
        facts = {
            "seekers": [wanter("Zug"), wanter("Grug")],
            "minimums": {"wsg": 5}, "maps": {}, "carried": {}, "crossings": {},
        }  # fmt: skip
        loop = mock.Mock(_pvp_held={}, _class_owing=None, _class_hunts=None)
        with (
            mock.patch.object(pvpgear, "enabled", return_value=True),
            mock.patch.object(bridge, "_fetch_pvp_facts", return_value=facts),
            mock.patch.object(bridge, "_unattuned", return_value=frozenset()),
            mock.patch.object(bridge, "_insert_corps_row", return_value=1) as insert,
            mock.patch.object(
                bridge.seatbags, "is_seat", side_effect=lambda m: m.name == "Zug"
            ),
        ):
            planned = asyncio.run(
                bridge.Bridge._job_pvp_moves(loop, members, recent, (), book())
            )
        ((name, leave),) = [c.args for c in insert.call_args_list]
        self.assertEqual((name, leave.command), ("Zug", "bg-leave wsg"))
        self.assertEqual(list(planned), ["Grug"])


if __name__ == "__main__":
    unittest.main()
