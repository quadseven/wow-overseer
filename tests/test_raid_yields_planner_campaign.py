"""A planner campaign yields to a queued raid after the current run ends (#2571).

Invented family names only (Oak, Ash, Elm, Fir, Yew).
"""

import asyncio
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import campaignplan
    import campaignqueue
    import claims
    import raidrun
    from test_guildsocial_bridge import bridge


def _entry(
    entry_id: int,
    keyword: str,
    runs: int,
    status: str,
    position: int,
    source: str = campaignplan.SOURCE,
    goal_item: int = 0,
):
    return {
        "id": entry_id,
        "family": "Oak",
        "keyword": keyword,
        "runs_wanted": runs,
        "status": status,
        "position": position,
        "source": source,
        "goal_item": goal_item,
        "first_kill": 0,
    }


def _leader(job: str = "dungeon:dire-maul-west-north", done: int = 2):
    return {
        "name": "Oak",
        "job": job,
        "dungeon_runs_done": done,
        "dungeon_runs_wanted": 11,
    }


class PlannerCampaignYieldsToRaid(unittest.TestCase):
    def test_planner_campaign_with_raid_next_yields_when_no_run_is_open(self):
        # Ticket #2571 Piece Four: planner-chosen campaign yields after current run.
        for source in (campaignplan.SOURCE, campaignplan.SOURCE_JEV):
            for raid in (raidrun.UPPER_SPIRE, raidrun.MOLTEN_CORE):
                with self.subTest(source=source, raid=raid):
                    rows = [
                        _entry(10, "dire-maul-west-north", 11, "active", 0, source),
                        _entry(11, raid, 1, "queued", 1, "overseer:spire"),
                    ]
                    move = campaignqueue.step(rows, _leader(), in_run=False)
                    self.assertEqual(move.finish, 10)
                    self.assertEqual(move.start, 11)
                    self.assertEqual(move.keyword, raid)
                    self.assertEqual(move.wanted, 1)
                    self.assertTrue(move.reset)
                    self.assertTrue(move.yield_to_raid)
                    self.assertIn("yields", move.why)

    def test_persons_campaign_goal_item_and_stepdown_keep_their_turn(self):
        # Ticket #2571 Piece Four: person's order, goal_item, and step-down keep full turn.
        cases = (
            (
                "person",
                _entry(10, "dire-maul-west-north", 11, "active", 0, "discord:7"),
            ),
            (
                "goal_item",
                _entry(
                    10,
                    "dire-maul-west-north",
                    11,
                    "active",
                    0,
                    campaignplan.SOURCE,
                    goal_item=18520,
                ),
            ),
            (
                "stepdown",
                _entry(
                    10,
                    "dire-maul-west-north",
                    11,
                    "active",
                    0,
                    campaignplan.SOURCE_STEPDOWN,
                ),
            ),
        )
        for label, head in cases:
            with self.subTest(label=label):
                rows = [
                    head,
                    _entry(11, raidrun.UPPER_SPIRE, 1, "queued", 1, "overseer:spire"),
                ]
                move = campaignqueue.step(rows, _leader(), in_run=False)
                self.assertFalse(move.writes)
                self.assertEqual(move.finish, 0)
                self.assertEqual(move.start, 0)

    def test_open_run_never_yields_mid_run(self):
        # Ticket #2571 Piece Four: never break a run that is inside.
        rows = [
            _entry(10, "dire-maul-west-north", 11, "active", 0, campaignplan.SOURCE),
            _entry(11, raidrun.UPPER_SPIRE, 1, "queued", 1, "overseer:spire"),
        ]
        move = campaignqueue.step(rows, _leader(), in_run=True)
        self.assertFalse(move.writes)
        self.assertEqual(move.finish, 0)

    def test_unstartable_raid_hold_keeps_the_planner_campaign_active(self):
        # Ticket #2571 Piece Four (a): when the raid cannot start (no ten, bag
        # room, no door), the planner campaign stays active and keeps its job.
        rows = [
            _entry(10, "dire-maul-west-north", 11, "active", 0, campaignplan.SOURCE),
            _entry(11, raidrun.UPPER_SPIRE, 1, "queued", 1, "overseer:spire"),
        ]
        move = campaignqueue.step(rows, _leader(), in_run=False)
        marked = []
        inserted = []

        def fake_mark(sql, row_id):
            marked.append((sql, row_id))
            return True

        def withheld_no_ten(*args, **kwargs):
            kwargs["withheld"].append("only 7 seats are ready; needs 10")
            return 0

        names = ["Oak", "Ash", "Elm", "Fir", "Yew"]
        with (
            mock.patch.object(bridge, "_mark_queue", side_effect=fake_mark),
            mock.patch.object(bridge, "_raid_bag_wait", return_value=""),
            mock.patch.object(bridge, "_drive_raid", side_effect=withheld_no_ten),
            mock.patch.object(
                bridge, "_insert_job", side_effect=lambda *a: inserted.append(a)
            ),
            mock.patch.object(bridge, "_reset_campaign_done") as reset_done,
        ):
            said = bridge._apply_queue_move(move, names, "Oak")
        self.assertIn("withheld:", said)
        self.assertEqual(marked, [])
        self.assertEqual(inserted, [])
        reset_done.assert_not_called()

        # Once the raid starts, the planner campaign finishes and the raid starts.
        with (
            mock.patch.object(bridge, "_mark_queue", side_effect=fake_mark),
            mock.patch.object(bridge, "_raid_bag_wait", return_value=""),
            mock.patch.object(bridge, "_drive_raid", return_value=5),
            mock.patch.object(bridge, "_reset_campaign_done") as reset_done,
        ):
            said = bridge._apply_queue_move(move, names, "Oak")
        self.assertEqual(said, move.why)
        self.assertEqual(
            marked, [(campaignqueue.FINISH_SQL, 10), (campaignqueue.START_SQL, 11)]
        )
        reset_done.assert_called_once_with(names)

    def test_stone_only_hold_finishes_planner_campaign_and_releases_to_quest_across_five_minute_gap(
        self,
    ):
        # Ticket #2571 Piece Four (b): when only the meeting stone holds the
        # raid, finish the planner campaign now and return non-raid members to
        # quest so a 5-minute run gap cannot open another dungeon run while two
        # seats walk to the stone.
        rows = [
            _entry(10, "dire-maul-west-north", 11, "active", 0, campaignplan.SOURCE),
            _entry(11, raidrun.UPPER_SPIRE, 1, "queued", 1, "overseer:spire"),
        ]
        names = ["Oak", "Ash", "Elm", "Fir", "Yew"]
        current_jobs = {
            "Oak": "dungeon:dire-maul-west-north",
            "Ash": "dungeon:dire-maul-west-north",
            "Elm": "dungeon:dire-maul-west-north",
            "Fir": "dungeon:dire-maul-west-north",
            "Yew": "raid:upper-spire",
        }
        marked = []
        inserted = []

        def fake_mark(sql, row_id):
            marked.append((sql, row_id))
            return True

        def fake_insert(name, job, source):
            inserted.append((name, job, source))
            current_jobs[name] = job

        def stone_wait_only(*args, **kwargs):
            # Arbitrary sentence: distinguished by StoneWait type, not wording.
            kwargs["withheld"].append(campaignqueue.StoneWait("two walkers en route"))
            return 0

        # t = 0s: run just ended; stone holds the raid.
        move_t0 = campaignqueue.step(rows, _leader(), in_run=False)
        with (
            mock.patch.object(bridge, "_mark_queue", side_effect=fake_mark),
            mock.patch.object(bridge, "_raid_bag_wait", return_value=""),
            mock.patch.object(bridge, "_drive_raid", side_effect=stone_wait_only),
            mock.patch.object(
                bridge, "_jobs_of", side_effect=lambda _: dict(current_jobs)
            ),
            mock.patch.object(bridge, "_insert_job", side_effect=fake_insert),
            mock.patch.object(bridge, "_reset_campaign_done") as reset_done,
        ):
            said_t0 = bridge._apply_queue_move(move_t0, names, "Oak")

        self.assertIn("withheld:", said_t0)
        # Planner campaign finished; raid not started yet.
        self.assertEqual(marked, [(campaignqueue.FINISH_SQL, 10)])
        # Non-raid members returned to quest; raid-job member untouched.
        self.assertEqual(
            inserted,
            [
                ("Oak", "quest", campaignqueue.SOURCE),
                ("Ash", "quest", campaignqueue.SOURCE),
                ("Elm", "quest", campaignqueue.SOURCE),
                ("Fir", "quest", campaignqueue.SOURCE),
            ],
        )
        self.assertEqual(current_jobs["Yew"], "raid:upper-spire")
        reset_done.assert_not_called()

        # t = 300s (5-minute run gap): row 10 is gone; family is on quest so no
        # dungeon run opened; row 11 is now the head and starts once stone is ready.
        rows_after = [rows[1]]
        leader_after = _leader(job=current_jobs["Oak"], done=2)
        move_t300 = campaignqueue.step(rows_after, leader_after, in_run=False)
        self.assertEqual(move_t300.finish, 0)
        self.assertEqual(move_t300.start, 11)
        self.assertEqual(move_t300.keyword, raidrun.UPPER_SPIRE)
        self.assertFalse(move_t300.yield_to_raid)

        with (
            mock.patch.object(bridge, "_mark_queue", side_effect=fake_mark),
            mock.patch.object(bridge, "_raid_bag_wait", return_value=""),
            mock.patch.object(bridge, "_drive_raid", return_value=5),
            mock.patch.object(bridge, "_reset_campaign_done") as reset_done,
        ):
            said_t300 = bridge._apply_queue_move(move_t300, names, "Oak")
        self.assertEqual(said_t300, move_t300.why)
        self.assertEqual(
            marked, [(campaignqueue.FINISH_SQL, 10), (campaignqueue.START_SQL, 11)]
        )
        reset_done.assert_called_once_with(names)

    def test_raid_stone_wait_returns_stone_wait_value(self):
        # Prove _raid_stone_wait returns a campaignqueue.StoneWait instance.
        bridge._RAID_STONE_WAIT.pop("Oak", None)
        bridge._RAID_STONE_HELD.pop("Oak", None)
        stone = mock.MagicMock()
        step_waiting = mock.MagicMock(
            ready=False,
            walkers=("Ash",),
            names=("Ash", "Elm"),
            why="waiting for two at the stone",
        )
        with (
            mock.patch.object(bridge.stonegather, "enabled", return_value=True),
            mock.patch.object(bridge, "_raid_stone", return_value=stone),
            mock.patch.object(bridge, "_raid_stone_seats", return_value=[]),
            mock.patch.object(bridge, "_raid_stone_walks", return_value={}),
            mock.patch.object(bridge.stonegather, "pair", return_value=step_waiting),
            mock.patch.object(bridge.stonegather, "walk_command", return_value="walk"),
            mock.patch.object(bridge, "_insert_corps_row"),
        ):
            reason = bridge._raid_stone_wait(
                mock.MagicMock(),
                raidrun.UPPER_SPIRE,
                "Oak",
                ["Oak", "Ash", "Elm", "Fir", "Yew"],
                [(0, 0, "Oak", 1, "tank")],
            )
        self.assertIsInstance(reason, campaignqueue.StoneWait)
        self.assertEqual(reason, "waiting for two at the stone")

    def test_queue_pass_checks_mid_run_before_yielding(self):
        rows = [
            _entry(10, "dire-maul-west-north", 11, "active", 0, campaignplan.SOURCE),
            _entry(11, raidrun.UPPER_SPIRE, 1, "queued", 1, "overseer:spire"),
        ]
        fam = {"leader": _leader(), "names": ["Oak", "Ash", "Elm", "Fir", "Yew"]}
        owner = types.SimpleNamespace(
            _claims=claims.Claims(),
            _activity_holds=lambda key: "",
            _mid_run=mock.AsyncMock(return_value=True),
            _log_waiting_for_pass=lambda msg: None,
        )
        with (
            mock.patch.object(bridge, "_pass_completed", return_value=True),
            mock.patch.object(bridge, "_aim_family_quest", return_value=0),
            mock.patch.object(bridge, "_apply_queue_move") as apply_move,
        ):
            asyncio.run(
                bridge.Bridge._campaign_queue_family_once(
                    owner, "Oak", rows, {"Oak": fam}, set()
                )
            )
        owner._mid_run.assert_awaited_once_with(fam["names"])
        apply_move.assert_not_called()

    def test_queue_pass_yields_once_mid_run_is_false(self):
        rows = [
            _entry(10, "dire-maul-west-north", 11, "active", 0, campaignplan.SOURCE),
            _entry(11, raidrun.UPPER_SPIRE, 1, "queued", 1, "overseer:spire"),
        ]
        fam = {"leader": _leader(), "names": ["Oak", "Ash", "Elm", "Fir", "Yew"]}
        owner = types.SimpleNamespace(
            _claims=claims.Claims(),
            _activity_holds=lambda key: "",
            _mid_run=mock.AsyncMock(return_value=False),
            _log_waiting_for_pass=lambda msg: None,
        )
        with (
            mock.patch.object(bridge, "_pass_completed", return_value=True),
            mock.patch.object(bridge, "_aim_family_quest", return_value=0),
            mock.patch.object(
                bridge, "_apply_queue_move", return_value="yielded"
            ) as apply_move,
        ):
            asyncio.run(
                bridge.Bridge._campaign_queue_family_once(
                    owner, "Oak", rows, {"Oak": fam}, set()
                )
            )
        owner._mid_run.assert_awaited_once_with(fam["names"])
        apply_move.assert_called_once()
        move = apply_move.call_args.args[0]
        self.assertEqual(move.finish, 10)
        self.assertEqual(move.start, 11)
        self.assertTrue(move.yield_to_raid)


if __name__ == "__main__":
    unittest.main()
