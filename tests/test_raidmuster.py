"""Molten Core pre-start muster gate tests (#4874).

Every expected value below is derived directly from the muster specification:
  - Early start: >= 34 seats, >= 3 tanks, >= 9 healers on door's continent outside an instance.
  - Fallback start at 90 min: >= 30 seats, >= 3 tanks, >= 8 healers (raidrun.FIRST_KILL_QUORUM).
  - Run exit grace: seats in a dungeon run finish undisturbed for 45 min. After that a seat
    held by a run but outside its instance leaves the group (never in combat); a seat inside
    is not asked, because the module refuses leave-group there, and its run ends by itself.
  - The family's own dungeon job ends with the muster: at once while it is outside, after
    45 min while it is inside, when the module walks it out through the door.
  - Off-continent travel: raidhearth for EK-bound seats, raidferry from map 1 and map 530.
  - Hold: all 40 planned seats counted as called from minute 0.
"""

from pathlib import Path
import unittest

import raidferry
import raidmuster
import raidrun

ROOT = Path(__file__).resolve().parent.parent
MC_DOOR = {"map": 0, "x": -7510.87, "y": -1035.87}


def seat(
    name,
    role="dps",
    *,
    online=True,
    alive=True,
    in_combat=False,
    map_id=0,
    x=-7500.0,
    y=-1000.0,
    home_map=0,
    home_x=-7500.0,
    home_y=-1000.0,
    in_run=False,
    grouped=False,
    has_stone=True,
    hearth_ready=True,
):
    return raidmuster.Seat(
        name=name,
        role=role,
        online=online,
        alive=alive,
        in_combat=in_combat,
        map_id=map_id,
        x=x,
        y=y,
        home_map=home_map,
        home_x=home_x,
        home_y=home_y,
        in_run=in_run,
        grouped=grouped,
        has_stone=has_stone,
        hearth_ready=hearth_ready,
    )


def roster(here_tanks=3, here_healers=9, here_dps=22, extra=()):
    out = []
    for i in range(here_tanks):
        out.append(seat(f"Tank{i}", "tank"))
    for i in range(here_healers):
        out.append(seat(f"Heal{i}", "healer"))
    for i in range(here_dps):
        out.append(seat(f"Dps{i}", "dps"))
    out.extend(extra)
    return out


class MusterQuorumAndTiming(unittest.TestCase):
    def test_starts_at_once_with_34_seats_3_tanks_9_healers_on_continent(self):
        # Source: #4874 requirement (4) — 34/3/9 starts immediately.
        seats = roster(3, 9, 22)  # 34 total
        dec = raidmuster.evaluate("Grug", raidrun.MOLTEN_CORE, seats, MC_DOOR, 0.0)
        self.assertTrue(dec.ready)
        self.assertEqual(dec.why, "")
        self.assertEqual(len(dec.held), 34)
        self.assertIn("raid muster:", dec.log_line)

    def test_waits_before_90_minutes_with_32_seats_and_holds_all_planned_seats(self):
        # Source: #4874 requirements (1), (4), (5) — 32/3/8 waits before 90m and holds all seats.
        extras = [
            seat("InDM", "healer", map_id=429, in_run=True, grouped=True),
            seat("OnKal", "dps", map_id=1, home_map=1),
            seat("Off", "dps", online=False),
        ]
        seats = roster(3, 8, 21, extra=extras)  # 32 here, 35 total
        dec = raidmuster.evaluate(
            "Grug", raidrun.MOLTEN_CORE, seats, MC_DOOR, 10 * 60.0
        )
        self.assertFalse(dec.ready)
        self.assertEqual(len(dec.held), 35)
        self.assertIn("InDM", dec.in_a_run)
        self.assertIn("OnKal", dec.waits_portal)
        self.assertIn("Off", [n for n, _ in dec.blocked])
        self.assertIn("InDM", dec.log_line)
        self.assertIn("OnKal", dec.log_line)
        self.assertIn("waits for a portal", dec.log_line)
        self.assertIn("Off", dec.log_line)

    def test_starts_at_90_minutes_with_fallback_quorum_30_3_8(self):
        # Source: #4874 requirement (4) — while a dungeon run is still active,
        # 30/3/8 waits until 90m, then starts on LATE_QUORUM.
        in_dm = seat("InDM", "dps", map_id=429, in_run=True, grouped=True)
        seats = roster(3, 8, 19, extra=[in_dm])  # 30 here, 1 in a run
        before = raidmuster.evaluate(
            "Grug", raidrun.MOLTEN_CORE, seats, MC_DOOR, 89 * 60.0
        )
        self.assertFalse(before.ready)
        at_90 = raidmuster.evaluate(
            "Grug", raidrun.MOLTEN_CORE, seats, MC_DOOR, 90 * 60.0
        )
        self.assertTrue(at_90.ready)

    def test_waits_past_90_minutes_when_below_30_3_8_quorum(self):
        # Source: #4874 requirement (4) — 29 seats or 7 healers still waits past 90m.
        short_seats = roster(3, 8, 18)  # 29 total
        self.assertFalse(
            raidmuster.evaluate(
                "Grug", raidrun.MOLTEN_CORE, short_seats, MC_DOOR, 120 * 60.0
            ).ready
        )
        short_healers = roster(3, 7, 22)  # 32 total but only 7 healers
        self.assertFalse(
            raidmuster.evaluate(
                "Grug", raidrun.MOLTEN_CORE, short_healers, MC_DOOR, 120 * 60.0
            ).ready
        )

    def test_upper_spire_passes_through_without_muster_hold(self):
        # Source: #4874 scope — Upper Spire gets muster later, not now.
        seats = roster(1, 2, 5)
        dec = raidmuster.evaluate("Grug", raidrun.UPPER_SPIRE, seats, MC_DOOR, 0.0)
        self.assertTrue(dec.ready)
        self.assertEqual(dec.held, ())


class MusterRunExitGrace(unittest.TestCase):
    def test_dungeon_run_finishes_undisturbed_for_45_minutes_then_exits_out_of_combat(
        self,
    ):
        # Source: #4874 requirement (2) — 45m grace, then leave-group + hearth, never in combat.
        # At the dungeon's door, held by the run: the module lets a member leave there.
        at_door_calm = seat(
            "CalmSeat", "healer", map_id=1, in_run=True, grouped=True, in_combat=False
        )
        at_door_fight = seat(
            "FightSeat", "dps", map_id=1, in_run=True, grouped=True, in_combat=True
        )
        seats = roster(3, 7, 15, extra=[at_door_calm, at_door_fight])

        at_44 = raidmuster.evaluate(
            "Grug", raidrun.MOLTEN_CORE, seats, MC_DOOR, 44 * 60.0
        )
        self.assertEqual(at_44.leave_runs, ())

        at_45 = raidmuster.evaluate(
            "Grug", raidrun.MOLTEN_CORE, seats, MC_DOOR, 45 * 60.0
        )
        self.assertEqual(at_45.leave_runs, ("CalmSeat",))
        self.assertNotIn("FightSeat", at_45.leave_runs)

        backed = raidmuster.evaluate(
            "Grug",
            raidrun.MOLTEN_CORE,
            seats,
            MC_DOOR,
            45 * 60.0,
            backed_off_leave=("CalmSeat",),
        )
        self.assertEqual(backed.leave_runs, ())

    def test_nobody_is_asked_to_leave_a_group_inside_an_instance(self):
        # The module refuses leave-group inside an instance (LeaveGroupGate).
        inside = seat("Inside", "healer", map_id=429, in_run=True, grouped=True)
        seats = roster(3, 7, 15, extra=[inside])

        late = raidmuster.evaluate(
            "Grug", raidrun.MOLTEN_CORE, seats, MC_DOOR, 80 * 60.0
        )

        self.assertEqual(late.leave_runs, ())
        self.assertIn("Inside", late.in_a_run)


class MusterEndsTheFamilysDungeonJob(unittest.TestCase):
    """The order cancels the family's dungeon row, but its job stayed, and the
    module opened the next run of it all through the muster."""

    JOBS = {"Mog": "dungeon:scholomance", "Tib": "dungeon", "Wek": "quest"}

    def test_a_family_outside_comes_off_its_dungeon_job_at_once(self):
        self.assertEqual(
            raidmuster.off_dungeon(self.JOBS, in_a_run=("Stranger",), elapsed=0.0),
            ("Mog", "Tib"),
        )

    def test_a_family_inside_finishes_its_run_for_45_minutes(self):
        for elapsed, want in ((0.0, ()), (44 * 60.0, ()), (45 * 60.0, ("Mog", "Tib"))):
            with self.subTest(elapsed=elapsed):
                self.assertEqual(
                    raidmuster.off_dungeon(
                        self.JOBS, in_a_run=("Wek",), elapsed=elapsed
                    ),
                    want,
                )

    def test_a_member_not_seen_counts_as_inside(self):
        # After a server restart a family still loading in its dungeon reads as
        # offline, not as in a run, and keeps its 45 minutes.
        gone = (("Tib", "offline"),)
        for elapsed, want in ((0.0, ()), (45 * 60.0, ("Mog", "Tib"))):
            with self.subTest(elapsed=elapsed):
                self.assertEqual(
                    raidmuster.off_dungeon(self.JOBS, (), elapsed, blocked=gone), want
                )
        dead = (("Tib", "dead"), ("Stranger", "offline"))
        self.assertEqual(
            raidmuster.off_dungeon(self.JOBS, (), 0.0, blocked=dead), ("Mog", "Tib")
        )

    def test_the_bridge_hands_over_who_is_not_seen(self):
        decision = raidmuster.Decision(
            ready=False, why="waits", blocked=(("Mog", "offline"),)
        )
        self.assertEqual(self._bridge_step(self.JOBS, decision, 0.0), [])

    def test_this_raids_job_and_a_town_job_stay(self):
        jobs_now = {"Mog": "raid:moltencore", "Tib": "town run", "Wek": ""}
        self.assertEqual(raidmuster.off_dungeon(jobs_now, (), 90 * 60.0), ())

    def test_another_raids_job_ends_while_the_family_is_outside(self):
        # Left on, the module carries that raid's phase and clock into this one.
        jobs_now = {"Mog": "raid:ubrs", "Tib": "raid:ubrs", "Wek": "quest"}
        self.assertEqual(raidmuster.off_dungeon(jobs_now, (), 0.0), ("Mog", "Tib"))

    def test_another_raid_goes_on_while_one_of_the_family_is_inside_or_not_seen(self):
        # Ended there, the module lets the raid go and walks nobody out.
        jobs_now = {"Mog": "raid:ubrs", "Tib": "raid:ubrs"}
        late = 80 * 60.0
        self.assertEqual(raidmuster.off_dungeon(jobs_now, ("Tib",), late), ())
        self.assertEqual(
            raidmuster.off_dungeon(jobs_now, (), late, blocked=(("Mog", "offline"),)),
            (),
        )

    def _bridge_step(self, jobs_now, decision, elapsed):
        import ast
        import logging

        import campaignqueue
        import jobs

        tree = ast.parse((ROOT / "bridge.py").read_text(encoding="utf-8"))
        cut = [
            n
            for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name == "_muster_ends_dungeon"
        ]
        written = []
        space = {
            "raidmuster": raidmuster,
            "campaignqueue": campaignqueue,
            "jobs": jobs,
            "log": logging.getLogger("test"),
            "_jobs_of": lambda names: {n: jobs_now[n] for n in names},
            "_insert_job": lambda name, job, source: written.append(
                (name, job, source)
            ),
        }
        exec(compile(ast.Module(cut, []), "bridge.py", "exec"), space)
        space["_muster_ends_dungeon"]("Mog", list(jobs_now), decision, elapsed)
        return written

    def test_the_bridge_writes_the_default_job_for_those_alone(self):
        import campaignqueue
        import jobs

        decision = raidmuster.Decision(ready=False, why="waits")
        self.assertEqual(
            self._bridge_step(self.JOBS, decision, 0.0),
            [
                ("Mog", jobs.DEFAULT, campaignqueue.SOURCE),
                ("Tib", jobs.DEFAULT, campaignqueue.SOURCE),
            ],
        )

    def test_the_waiting_muster_asks_for_it(self):
        bridge = (ROOT / "bridge.py").read_text(encoding="utf-8")
        start = bridge.index("def _raid_muster_wait(")
        body = bridge[start : bridge.index("\ndef ", start + 1)]
        ready = body.index("if decision.ready:")
        self.assertGreater(body.index("_muster_ends_dungeon("), ready)


class MusterOffContinentTravel(unittest.TestCase):
    def test_hearths_off_continent_seats_bound_on_ek_and_far_ek_seats(self):
        # Source: #4874 requirement (3) — raidhearth rule for off-continent and far-EK seats.
        kal_ek_home = seat("Uzza", "healer", map_id=1, home_map=0)
        outland_ek_home = seat("Clobba", "healer", map_id=530, home_map=0)
        kal_kal_home = seat("Cronk", "healer", map_id=1, home_map=1)
        far_ek = seat(
            "Cowpoke",
            "dps",
            map_id=0,
            x=3200.0,
            y=-4200.0,
            home_map=0,
            home_x=-7500.0,
            home_y=-1000.0,
        )
        seats = roster(
            3, 6, 15, extra=[kal_ek_home, outland_ek_home, kal_kal_home, far_ek]
        )
        dec = raidmuster.evaluate("Zug", raidrun.MOLTEN_CORE, seats, MC_DOOR, 60.0)
        self.assertIn("Uzza", dec.hearths)
        self.assertIn("Clobba", dec.hearths)
        self.assertIn("Cowpoke", dec.hearths)
        self.assertNotIn("Cronk", dec.hearths)


class RaidFerryMap530Support(unittest.TestCase):
    def test_horde_portal_ferry_works_from_map_530(self):
        # Source: #4874 requirement (3) — portal ferry from map 530 as well as Kalimdor.
        mage = raidferry.Seat(
            name="Mage530",
            guild="Bonkers",
            faction=raidferry.HORDE,
            class_id=raidferry.MAGE_CLASS,
            level=60,
            online=True,
            alive=True,
            map_id=raidferry.OUTLAND_MAP,
            spells=frozenset({11418, 32272}),
            portal_runes=5,
            teleport_runes=5,
            yards_from_meeting=50.0,
        )
        r1 = raidferry.Seat(
            name="Hairspray",
            guild="Bonkers",
            faction=raidferry.HORDE,
            class_id=1,
            level=60,
            online=True,
            alive=True,
            map_id=raidferry.OUTLAND_MAP,
            raid_map=raidferry.DEST_MAP,
            role="tank",
            yards_from_meeting=200.0,
        )
        r2 = raidferry.Seat(
            name="Tugga",
            guild="Bonkers",
            faction=raidferry.HORDE,
            class_id=5,
            level=60,
            online=True,
            alive=True,
            map_id=raidferry.OUTLAND_MAP,
            raid_map=raidferry.DEST_MAP,
            role="healer",
            yards_from_meeting=250.0,
        )
        facts = raidferry.Facts(
            guild="Bonkers",
            faction=raidferry.HORDE,
            now=1000.0,
            seats=(mage, r1, r2),
            meeting_guid=99999,
            walk_cap=8000.0,
            meeting_map=raidferry.OUTLAND_MAP,
        )
        action = raidferry.plan(facts)
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertEqual(action.mage, "Mage530")
        self.assertEqual(set(action.passengers), {"Hairspray", "Tugga"})
        self.assertEqual(action.route.portal, 11418)


class BridgeMusterWiring(unittest.TestCase):
    def test_drive_raid_runs_muster_before_stone_wait_and_persist(self):
        bridge = (ROOT / "bridge.py").read_text()
        gather_start = bridge.index("def _raid_gather_wait(")
        gather_end = bridge.index("\ndef ", gather_start + 1)
        gather_body = bridge[gather_start:gather_end]
        muster = gather_body.index("_raid_muster_wait(")
        stone = gather_body.index("_raid_stone_wait(")
        self.assertLess(muster, stone)
        drive_start = bridge.index("def _drive_raid(")
        drive_end = bridge.index("\n# --- the campaign queue", drive_start)
        drive_body = bridge[drive_start:drive_end]
        wait_call = drive_body.index("_raid_gather_wait(")
        persist = drive_body.index("_persist_raid_lineup(")
        self.assertLess(wait_call, persist)

    def test_called_raid_seats_includes_mustering_seats(self):
        bridge = (ROOT / "bridge.py").read_text()
        start = bridge.index("def _fetch_called_raid_seats(")
        end = bridge.index("\ndef ", start + 1)
        self.assertIn("_mustering_raid_seats()", bridge[start:end])

    def test_fresh_process_reads_persisted_muster_clock_age(self):
        # Source: #4874 — muster clock survives bridge deploy via DB memo.
        now = 1_700_003_000.0
        started, elapsed, write = raidmuster.elapsed_since(None, now - 3000.0)
        self.assertTrue(write)
        self.assertEqual(elapsed, 0.0)
        # Fresh process reads stored dict 50 minutes later:
        stored = {"started_at": started, "family": "Grug", "queue_id": 412}
        started2, elapsed2, write2 = raidmuster.elapsed_since(stored, now)
        self.assertFalse(write2)
        self.assertEqual(started2, started)
        self.assertEqual(elapsed2, 3000.0)

    def test_failed_read_holds_before_90_minutes_and_passes_after(self):
        # Source: #4874 — transient DB read failure holds until 90m.
        self.assertNotEqual(
            raidmuster.read_failure_why(raidrun.MOLTEN_CORE, 2 * 60.0), ""
        )
        self.assertEqual(
            raidmuster.read_failure_why(raidrun.MOLTEN_CORE, 90 * 60.0), ""
        )

    def test_muster_clock_is_cleared_only_after_persist_and_stale_is_five_minutes(
        self,
    ):
        self.assertEqual(raidmuster.STALE_SECONDS, 5 * 60)
        bridge = (ROOT / "bridge.py").read_text()
        clear_start = bridge.index("def _raid_muster_clear(")
        clear_end = bridge.index("\ndef ", clear_start + 1)
        self.assertIn(
            "_memo_delete(raidmuster.MEMO_KIND", bridge[clear_start:clear_end]
        )
        start = bridge.index("def _drive_raid(")
        end = bridge.index("\n# --- the campaign queue", start)
        body = bridge[start:end]
        persist = body.index("_persist_raid_lineup(")
        clear = body.index("_raid_muster_clear(")
        self.assertGreater(clear, persist)


class MusterStoneAndNoRunQuorum(unittest.TestCase):
    """Invented guild Oak: stone_stander off-continent reachability + no-run late quorum."""

    def test_stone_stander_counts_open_world_off_continent_seats_only_when_supported(
        self,
    ):
        # 26 alive on EK (T5, H7, D14) + 4 alive healers on Kalimdor (bind_map=1),
        # 0 in a run -> 30/5/11 total.
        kal_healers = [
            seat(f"OakKal{i}", "healer", map_id=1, home_map=1) for i in range(4)
        ]
        seats = roster(5, 7, 14, extra=kal_healers)

        # Without stone_stander: stays at 26/5/7 on EK -> blocked, 0 by stone.
        no_stone = raidmuster.evaluate(
            "Oak", raidrun.MOLTEN_CORE, seats, MC_DOOR, 45 * 60.0, stone_stander=False
        )
        self.assertFalse(no_stone.ready)
        self.assertEqual(no_stone.by_stone, ())
        self.assertIn("0 by stone", no_stone.why)

        # With stone_stander=True (and >=2 alive seats on EK for clickers):
        # counts the 4 Kalimdor healers by stone -> 30/5/11 with nobody in a run -> ready!
        with_stone = raidmuster.evaluate(
            "Oak", raidrun.MOLTEN_CORE, seats, MC_DOOR, 45 * 60.0, stone_stander=True
        )
        self.assertTrue(with_stone.ready)
        self.assertEqual(
            with_stone.by_stone, ("OakKal0", "OakKal1", "OakKal2", "OakKal3")
        )
        self.assertIn("by stone (4)", with_stone.log_line)

    def test_stone_stander_hold_line_names_by_stone_count_and_requires_two_clickers(
        self,
    ):
        # 24 on EK + 4 on Kalimdor (28 ready < 30) + 2 in Dire Maul -> still waits,
        # hold line names "4 by stone".
        kal = [seat(f"OakKal{i}", "healer", map_id=1, home_map=1) for i in range(4)]
        dm = [
            seat(f"OakDM{i}", "dps", map_id=429, in_run=True, grouped=True)
            for i in range(2)
        ]
        seats = roster(4, 5, 15, extra=kal + dm)
        held = raidmuster.evaluate(
            "Oak", raidrun.MOLTEN_CORE, seats, MC_DOOR, 10 * 60.0, stone_stander=True
        )
        self.assertFalse(held.ready)
        self.assertEqual(len(held.by_stone), 4)
        self.assertIn("4 by stone", held.why)

        # Fewer than 2 alive seats on door_map -> cannot click stone -> 0 by stone.
        kal_many = [seat(f"OakKal{i}", "dps", map_id=1, home_map=1) for i in range(29)]
        only_one_ek = roster(1, 0, 0, extra=kal_many)
        no_clickers = raidmuster.evaluate(
            "Oak",
            raidrun.MOLTEN_CORE,
            only_one_ek,
            MC_DOOR,
            45 * 60.0,
            stone_stander=True,
        )
        self.assertFalse(no_clickers.ready)
        self.assertEqual(no_clickers.by_stone, ())
        self.assertIn("0 by stone", no_clickers.why)

    def test_late_quorum_passes_at_once_when_nobody_is_in_a_run(self):
        # 30/3/8 on EK with no dungeon runs active -> starts at t=0 even without stone_stander.
        seats = roster(3, 8, 19)
        dec = raidmuster.evaluate(
            "Oak", raidrun.MOLTEN_CORE, seats, MC_DOOR, 0.0, stone_stander=False
        )
        self.assertTrue(dec.ready)
        self.assertEqual(dec.why, "")

    def test_bridge_raid_muster_wait_wires_stone_stander(self):
        bridge = (ROOT / "bridge.py").read_text()
        start = bridge.index("def _raid_muster_wait(")
        end = bridge.index("\ndef ", start + 1)
        body = bridge[start:end]
        self.assertIn("_fetch_module_stone_stander", body)
        self.assertIn("stone_stander=", body)


if __name__ == "__main__":
    unittest.main()
