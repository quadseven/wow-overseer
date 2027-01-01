"""A gathering or active raid is never pulled home by a family town errand (#2571).

Invented family and seat names only (Oak, Ash, Elm).
"""

import asyncio
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import bag_pressure
    import campaignqueue
    import spirerun
    import townerrand
    import townslot
    from test_guildsocial_bridge import bridge


class RaidTownErrandRules(unittest.TestCase):
    def test_rule1_active_raid_phases_block_errand_start_and_end_running_errand(self):
        expected = frozenset(
            {"FORM", "ASSEMBLE", "ENTER", "HOLD", "CLEAR", "RECOVER", "RESTAGE"}
        )
        self.assertEqual(townslot.RAID_ACTIVE_PHASES, expected)
        self.assertGreaterEqual(bridge.RAID_ACTIVE_PHASE_FRESH_SECONDS, 3 * 3600)

        names = ["Oak", "Ash", "Elm"]
        key = tuple(sorted(names))
        slot = types.SimpleNamespace(
            reserve=lambda *a, **kw: True, unreserve=lambda *a, **kw: None, refused=""
        )
        released = []

        async def fake_release(self_obj, _names, _leader, _slot, _label):
            released.append(_leader)

        owner = types.SimpleNamespace(
            _claims=None,
            _mid_run=mock.AsyncMock(return_value=False),
            _cohort_town_slot=lambda _k: slot,
            _town_errand_start=mock.AsyncMock(
                side_effect=AssertionError("should not start errand while raid active")
            ),
            _town_errand_release_trainer=mock.AsyncMock(),
            _settled_positions=mock.AsyncMock(return_value={}),
            _town_errand_regroup=mock.AsyncMock(side_effect=lambda s, *a: s),
            _town_errand_release=types.MethodType(fake_release, object()),
        )

        # Every active raid phase blocks starting a new errand (in_run=True passed to should_start).
        seen_in_run = []

        async def record_start(state, _names, _leader, in_run, now, label):
            seen_in_run.append(in_run)
            self.assertEqual(
                townerrand.should_start(
                    state,
                    now=now,
                    in_run=in_run,
                    mail_gear={"Oak": ["helm"]},
                    facts={},
                    bag_pressure_needed=True,
                    floor_sale=True,
                    loop_why="profession loop",
                ),
                "",
            )
            return state

        owner._town_errand_start = record_start
        for phase in sorted(expected):
            seen_in_run.clear()
            with (
                mock.patch.object(bridge, "_pass_completed", return_value=True),
                mock.patch.object(bridge, "_family_of", return_value=(names, "Oak")),
                mock.patch.object(bridge, "_active_raid_phase", return_value=phase),
                mock.patch.object(bridge, "_staging_phase", return_value=""),
                mock.patch.object(bridge, "_errand_waits_for_walk", return_value=False),
                mock.patch.object(bridge, "_craft_window_open_for", return_value=False),
                mock.patch.object(
                    bridge, "_town_errand_release_orphans", return_value=None
                ),
                mock.patch.dict(
                    bridge._TOWN_ERRANDS, {key: townerrand.State()}, clear=True
                ),
            ):
                asyncio.run(bridge.Bridge._town_errand_once(owner, _locked=True))
            self.assertEqual(seen_in_run, [True], phase)

        # A running errand is ended and released when a raid order starts (e.g. FORM).
        running = townerrand.State(
            phase=townerrand.GO,
            hub={"name": "Orgrimmar", "map_id": 1, "x": 1600.0, "y": -4400.0},
            started=100.0,
            why=townerrand.BAG_PRESSURE_WHY,
        )
        released.clear()
        with (
            mock.patch.object(bridge, "_pass_completed", return_value=True),
            mock.patch.object(bridge, "_family_of", return_value=(names, "Oak")),
            mock.patch.object(bridge, "_active_raid_phase", return_value="FORM"),
            mock.patch.object(bridge, "_staging_phase", return_value=""),
            mock.patch.object(bridge, "_current_travel_npc", return_value=""),
            mock.patch.object(bridge, "_fetch_free_slots", return_value={}),
            mock.patch.object(bridge, "_campaign_waiting", return_value=False),
            mock.patch.object(bridge, "_bag_errand_needed", return_value=False),
            mock.patch.object(bridge, "_note_town_pass", return_value=None),
            mock.patch.object(bridge, "_solo_bank_wait", return_value=()),
            mock.patch.dict(bridge._TOWN_ERRANDS, {key: running}, clear=True),
        ):
            asyncio.run(bridge.Bridge._town_errand_once(owner, _locked=True))
            self.assertFalse(bridge._TOWN_ERRANDS[key].active)
        self.assertEqual(released, ["Oak"])

    def test_rule2_staging_campaign_keeps_raid_job_through_bag_withhold_while_dungeon_yields(
        self,
    ):
        fam = {
            "names": ["Oak", "Ash", "Elm"],
            "leader": {"name": "Oak", "job": "raid:ubrs"},
        }
        raid_rows = [{"keyword": "ubrs", "status": campaignqueue.ACTIVE}]
        owner = types.SimpleNamespace()

        # Raid job: bag withhold (0 free slots) + no staging phase still keeps leader on raid:ubrs.
        with (
            mock.patch.object(
                bridge, "_fetch_free_slots", return_value={"Oak": 0, "Ash": 1, "Elm": 2}
            ),
            mock.patch.object(bridge, "_staging_phase", return_value=""),
            mock.patch.object(bridge, "_craft_window_open_for", return_value=False),
        ):
            who, active = asyncio.run(
                bridge.Bridge._staging_campaign(owner, raid_rows, fam)
            )
        self.assertEqual((who, active), ("Oak", "raid:ubrs"))

        # Dungeon job: behaves as today (bag withhold with no staging phase yields ("", "")).
        dungeon_fam = {
            "names": ["Oak", "Ash", "Elm"],
            "leader": {"name": "Oak", "job": "dungeon:sm"},
        }
        dungeon_rows = [{"keyword": "sm", "status": campaignqueue.ACTIVE}]
        with (
            mock.patch.object(
                bridge, "_fetch_free_slots", return_value={"Oak": 0, "Ash": 1, "Elm": 2}
            ),
            mock.patch.object(
                bridge,
                "_campaign_bags",
                return_value=({"Oak": 0, "Ash": 1, "Elm": 2}, ()),
            ),
            mock.patch.object(bridge, "_staging_phase", return_value=""),
            mock.patch.object(bridge, "_craft_window_open_for", return_value=False),
        ):
            who_d, active_d = asyncio.run(
                bridge.Bridge._staging_campaign(owner, dungeon_rows, dungeon_fam)
            )
        self.assertEqual((who_d, active_d), ("", ""))

    def test_rule3_spire_order_waits_for_bags_up_to_45m_while_person_order_starts_at_once(
        self,
    ):
        names = ["Oak", "Ash", "Elm"]
        clock = [1000.0]

        # Move carries order_source from queue row.
        row = {
            "id": 99,
            "keyword": "ubrs",
            "runs_wanted": 1,
            "status": campaignqueue.QUEUED,
            "source": spirerun.SOURCE,
            "first_kill": 0,
        }
        move = campaignqueue.step([row], {"name": "Oak", "job": "quest"})
        self.assertEqual(move.order_source, spirerun.SOURCE)

        # Bridge-owned overseer:spire order is withheld while a freeable member is below floor.
        with (
            mock.patch.object(bridge, "_MEMO_WRITER"),
            mock.patch.dict(bridge._RAID_BAG_WAIT_SINCE, clear=True),
            mock.patch.object(
                bridge,
                "_fetch_free_slots",
                return_value={"Oak": 1, "Ash": 10, "Elm": 10},
            ),
            mock.patch.object(
                bridge,
                "_campaign_bags",
                return_value=({"Oak": 1, "Ash": 10, "Elm": 10}, ()),
            ),
            mock.patch.object(bridge.time, "monotonic", side_effect=lambda: clock[0]),
        ):
            why1 = bridge._raid_bag_wait(names, "raid:ubrs", spirerun.SOURCE)
            self.assertTrue(why1)
            # Still withheld at 44m.
            clock[0] = 1000.0 + bag_pressure.CAMPAIGN_RESUME_CEILING_SECONDS - 60.0
            self.assertTrue(bridge._raid_bag_wait(names, "raid:ubrs", spirerun.SOURCE))
            # Released at 45m ceiling.
            clock[0] = 1000.0 + bag_pressure.CAMPAIGN_RESUME_CEILING_SECONDS
            self.assertEqual(
                bridge._raid_bag_wait(names, "raid:ubrs", spirerun.SOURCE), ""
            )

        # A person's order (any source != overseer:spire) starts at once, always.
        with (
            mock.patch.object(bridge, "_MEMO_WRITER"),
            mock.patch.dict(bridge._RAID_BAG_WAIT_SINCE, clear=True),
            mock.patch.object(
                bridge, "_fetch_free_slots", return_value={"Oak": 0, "Ash": 0, "Elm": 0}
            ),
        ):
            self.assertEqual(
                bridge._raid_bag_wait(names, "raid:ubrs", "discord:operator"), ""
            )
            self.assertEqual(bridge._raid_bag_wait(names, "raid:ubrs", ""), "")


if __name__ == "__main__":
    unittest.main()
