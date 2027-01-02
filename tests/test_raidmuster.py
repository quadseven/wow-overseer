"""Molten Core pre-start muster gate tests (#4874).

Every expected value below is derived directly from the muster specification:
  - Early start: >= 34 seats, >= 3 tanks, >= 9 healers on door's continent outside an instance.
  - Fallback start at 90 min: >= 30 seats, >= 3 tanks, >= 8 healers (raidrun.FIRST_KILL_QUORUM).
  - Run exit grace: seats in a dungeon run finish undisturbed for 45 min. After that a seat
    held by a run but outside its instance leaves the group (never in combat); a seat inside
    is not asked, because the module refuses leave-group there, and its run ends by itself.
  - The family's own dungeon job ends with the muster: at once while it is outside, after
    45 min while it is inside, when the module walks it out through the door.
  - Left inside: a guest in an instance that no run holds, a guild's or a family's, uses its
    own hearthstone at once; when the runs cannot be read, nobody inside does.
  - Off-continent travel: raidhearth for EK-bound seats, raidferry from map 1 and map 530.
  - Hold: all 40 planned seats counted as called from minute 0.
"""

import dataclasses
from pathlib import Path
import re
import unittest
from unittest import mock

import campaignqueue
import raidferry
import raidmuster
import raidrun
from test_guildsocial_bridge import bridge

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
    in_family_run=False,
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
        in_family_run=in_family_run,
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


class Realm:
    """The realm's answers by statement. A snapshot row holds only the columns
    its statement names, so a fact that is not asked for is missing here too."""

    def __init__(self, seats, stones=None, cooldowns=None, hearthed=()):
        self.seats = seats
        self.stones = set(seats) if stones is None else stones
        self.cooldowns = cooldowns or {}
        self.hearthed = hearthed
        self.fails = ()
        self.rows = []
        self.lastrowid = 1
        self.runs = ""
        self.family_runs = ""
        self.phase = "FORM"
        self.memos = {}
        self.sent = []

    def __call__(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, args=None):
        for table in self.fails:
            if table in sql:
                raise bridge.pymysql.err.OperationalError(2013, "gone")
        self.rows = self._answer(sql, args)

    def _answer(self, sql, args):
        for words, answer in self.ANSWERS:
            if words in sql:
                return answer(self, sql, args)
        return []

    def _keep_memo(self, _sql, args):
        kind, subject, value, since, _expires = args
        self.memos[kind, subject] = (value, since)
        return []

    def _read_memos(self, _sql, args):
        return [
            {"subject": subject, "value": value, "since": since}
            for (kind, subject), (value, since) in self.memos.items()
            if kind == args[0]
        ]

    def _send(self, _sql, args):
        self.sent.append((args[0], args[1]))
        return []

    def _runs(self, _sql, _args):
        return [{"members": self.runs}]

    def _family_runs(self, _sql, _args):
        return [{"members": self.family_runs}]

    def _phase(self, _sql, _args):
        return [{"phase": self.phase}]

    def _head_group(self, _sql, args):
        leads = {n: at["group_leader"] for n, at in self.seats.items()}
        mine = leads.get(args[0])
        return [{"name": n} for n, lead in leads.items() if mine and lead == mine]

    def _hearth_ends(self, _sql, args):
        ends = {"pos_z": 1.0, "home_map": 0, "home_x": -7500.0}
        return [{**self.seats[args[0]], **ends, "home_y": -1000.0, "home_z": 1.0}]

    def _carried(self, _sql, _args):
        return [{"name": n, "stones": 1} for n in self.stones]

    def _cooling(self, _sql, _args):
        return [
            {"name": n, "ends_at": 100 + left, "read_at": 100}
            for n, left in self.cooldowns.items()
        ]

    def _homes(self, _sql, _args):
        home = {"map_id": 0, "zone_id": 1, "x": -7500.0, "y": -1000.0, "z": 1.0}
        return [{"name": n, **home} for n in self.seats]

    def _pulse(self, _sql, _args):
        return [
            {"name": n, "health": at["health"], "has_corpse": at.get("corpse", 0)}
            for n, at in self.seats.items()
        ]

    def _snapshots(self, sql, args):
        columns = re.match(r"SELECT (.*?) FROM", sql).group(1).split(", ")
        seen = {n: {"name": n, **at} for n, at in self.seats.items() if n in args}
        if "in_combat <> 0" in sql:
            seen = {n: at for n, at in seen.items() if at["in_combat"]}
        return [{c: at[c] for c in columns} for at in seen.values()]

    def _used_stones(self, _sql, _args):
        return [{"target_name": n} for n in self.hearthed]

    def _family(self, _sql, _args):
        return [{"name": "Mog", "lead": 1}, {"name": "Tib", "lead": 0}]

    # The first words found in a statement answer it.
    ANSWERS = (
        ("INSERT INTO overseer_bridge_memo", _keep_memo),
        ("INSERT INTO overseer_command", _send),
        ("FROM overseer_bridge_memo WHERE kind", _read_memos),
        ("FROM overseer_guild_run", _runs),
        ("FROM overseer_dungeon_run_event", _phase),
        ("FROM overseer_dungeon_run ", _family_runs),
        ("FROM overseer_snapshot h JOIN", _head_group),
        ("AS home_map", _hearth_ends),
        # No seat here is a shaman (test_muster_counts_no_totemless_healer.py).
        ("c.class = 7", lambda *_: []),
        ("character_inventory", _carried),
        ("character_spell_cooldown", _cooling),
        ("character_homebind", _homes),
        ("FROM overseer_snapshot s", _pulse),
        ("FROM overseer_snapshot", _snapshots),
        (
            "DISTINCT target_name FROM overseer_command WHERE kind = 'hearth'",
            _used_stones,
        ),
        ("`lead` FROM overseer_roster", _family),
    )

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


def standing(map_id=0, **facts):
    at = {
        "class": 5,
        "map_id": map_id,
        "pos_x": -7500.0,
        "pos_y": -1000.0,
        "health": 3000,
    }
    return {**at, "in_combat": 0, "group_leader": 0, **facts}


class MusterReadsItsSeats(unittest.TestCase):
    """The reader asked its reads for things they do not have, so the muster
    read no seat at all and only its 90 minutes let an order start."""

    def _seat(self, at=None, **answers):
        realm = Realm({"Guest": at or standing(229, group_leader=7)}, **answers)
        with mock.patch.object(bridge, "_connect", realm):
            (one,) = bridge._raid_muster_seats([(0, 0, "Guest", 0, "healer")], [])
        return one

    def test_a_seat_in_the_world_is_read(self):
        one = self._seat()
        self.assertEqual(
            (one.name, one.role, one.online, one.alive, one.in_combat, one.grouped),
            ("Guest", "healer", True, True, False, True),
        )
        self.assertEqual((one.map_id, one.home_map), (229, 0))
        self.assertTrue(one.has_stone and one.hearth_ready)

    def test_fight_death_and_a_ghost_are_read(self):
        self.assertTrue(self._seat(standing(in_combat=1)).in_combat)
        self.assertFalse(self._seat(standing(health=0)).alive)
        self.assertFalse(self._seat(standing(health=1, corpse=1)).alive)

    def test_a_stone_on_cooldown_or_just_used_is_not_ready(self):
        self.assertFalse(self._seat(cooldowns={"Guest": 90}).hearth_ready)
        self.assertFalse(self._seat(hearthed=("Guest",)).hearth_ready)

    def test_a_seat_without_a_stone_has_none(self):
        self.assertFalse(self._seat(stones=set()).has_stone)

    def test_what_was_not_read_is_no_stone_to_use(self):
        realm = Realm({"Guest": standing(229)})
        for table, fact in (
            ("character_inventory", "has_stone"),
            ("character_spell_cooldown", "hearth_ready"),
        ):
            realm.fails = (table,)
            with (
                self.subTest(table),
                mock.patch.object(bridge, "_connect", realm),
            ):
                (one,) = bridge._raid_muster_seats([(0, 0, "Guest", 0, "dps")], [])
                self.assertFalse(getattr(one, fact))

    def _pass(self, realm, minute=0, **order):
        """One whole muster pass, `minute` minutes after the order: every read
        and every row goes through the realm's statements."""
        picked = [("Mog", "moltencore", n, 0, r) for n, r in self._roles(realm.seats)]
        realm.sent = []
        with (
            mock.patch.object(bridge, "_connect", realm),
            mock.patch.object(bridge.time, "time", return_value=1e9 + 60 * minute),
            mock.patch.object(bridge.log, "exception") as failed,
            mock.patch.dict(bridge._RAID_MUSTER_HELD, clear=True),
            mock.patch.dict(bridge._RAID_MUSTER_SALES, clear=True),
            mock.patch.dict(bridge._RAID_MUSTER_WAIT, clear=True),
        ):
            why = bridge._raid_muster_wait(
                realm,
                raidrun.MOLTEN_CORE,
                "Mog",
                ["Mog", "Tib"],
                picked,
                queue_id=7,
                **order,
            )
            failed.assert_not_called()
            self.assertEqual(bridge._RAID_MUSTER_HELD["Mog"], set(realm.seats))
        return why, realm.sent

    @staticmethod
    def _roles(seats):
        for n in seats:
            role = {"T": "tank", "H": "healer"}.get(n[0], "dps")
            yield n, role

    def _forty(self, healers=9, **others):
        names = ["Mog", "Tib", "T1", "T2", "T3"]
        names += [f"H{i}" for i in range(healers)] + [f"D{i}" for i in range(20)]
        return {n: standing() for n in names} | others

    def test_a_whole_pass_counts_the_seats_and_lets_a_full_raid_start(self):
        self.assertEqual(self._pass(Realm(self._forty())), ("", []))

    def test_a_whole_pass_sends_the_guest_left_inside_home(self):
        # In a finder group whose head is outside, and no run is open.
        realm = Realm(self._forty(healers=8, Guest=standing(229, group_leader=7)))
        why, sent = self._pass(realm)
        self.assertIn("33/34 ready", why)
        self.assertEqual(sent, [("Guest", "use")])

    def test_the_clock_goes_on_from_pass_to_pass(self):
        # Runner stands at its dungeon's door, held by the run that goes on.
        seats = self._forty(healers=8, Runner=standing(1, group_leader=7))
        realm = Realm(seats, stones=set())
        realm.runs = "Runner:healer:priest:60"
        self.assertEqual(self._pass(realm, minute=0)[1], [])
        why, sent = self._pass(realm, minute=50)
        self.assertIn("33/34 ready", why)
        self.assertEqual(sent, [("Runner", "leave-group")])
        # 33 seats, 3 tanks and 8 healers are enough after 90 minutes.
        self.assertEqual(self._pass(realm, minute=91), ("", []))

    def test_a_persons_order_calls_a_run_out_in_its_first_pass(self):
        seats = self._forty(healers=7, Runner=standing(289, group_leader=7))
        realm = Realm(seats)
        realm.runs = "Runner:healer:priest:60"
        self.assertEqual(self._pass(realm)[1], [])
        why, sent = self._pass(realm, hurry=True)
        self.assertIn("32/30 ready", why)
        self.assertEqual(sent, [("Runner", "use")])

    def test_a_clock_that_was_not_read_is_not_started_anew(self):
        realm = Realm(self._forty(healers=8))
        self._pass(realm)
        kept = dict(realm.memos)
        realm.fails = ("SELECT subject, value, since",)
        with (
            mock.patch.object(bridge, "_connect", realm),
            self.assertRaises(bridge.pymysql.err.MySQLError),
        ):
            bridge._muster_elapsed("Mog", 7)
        self.assertEqual(realm.memos, kept)


class FormWaitsForWhoIsLeftInside(unittest.TestCase):
    """A guest of the head's old finder group stood in a dungeon. It was no seat
    of the raid that was ordered, and that raid could not form for as long as it
    stood there."""

    def _go(self, lineup=("Mog", "Tib", "Seat"), family_runs="", phase="FORM", **seats):
        everybody = {
            "Mog": standing(group_leader=7),
            "Tib": standing(group_leader=7),
            "Guest": standing(229, group_leader=7),
            "Seat": standing(),
            **seats,
        }
        self.realm = Realm(everybody)
        self.realm.phase = phase
        self.realm.family_runs = family_runs
        with mock.patch.object(bridge, "_connect", self.realm):
            return bridge._left_inside_of_forming_raid("Mog", "ubrs", lineup)

    def test_a_guest_of_the_heads_group_goes_seated_or_not(self):
        self.assertEqual(self._go(), ("Guest",))

    def test_a_lineup_seat_goes_out_of_another_dungeon_only(self):
        out = standing()
        self.assertEqual(self._go(Guest=out, Seat=standing(429)), ("Seat",))
        self.assertEqual(self._go(Guest=out, Seat=standing(229)), ())

    def test_a_stranger_and_the_family_stay(self):
        inside = standing(429, group_leader=7)
        stranger = standing(229, group_leader=9)
        self.assertEqual(self._go(Tib=inside, Other=stranger), ("Guest",))

    def test_who_an_open_run_holds_stays(self):
        self.assertEqual(self._go(family_runs="Pim,Guest"), ())

    def test_only_while_the_raid_forms(self):
        for phase in ("ASSEMBLE", "CLEAR", "IDLE", ""):
            self.assertEqual(self._go(phase=phase), (), phase)

    def test_a_fight_and_death_wait(self):
        for facts in ({"in_combat": 1}, {"health": 0}):
            guest = standing(229, group_leader=7, **facts)
            self.assertEqual(self._go(Guest=guest), ())

    def test_what_cannot_be_read_sends_nobody(self):
        realm = Realm({"Mog": standing(group_leader=7)})
        realm.fails = ("overseer_snapshot h JOIN",)
        with (
            mock.patch.object(bridge, "_connect", realm),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            self.assertEqual(
                bridge._left_inside_of_forming_raid("Mog", "ubrs", ["Mog"]), ()
            )


class MusterKeepsItsFamily(unittest.TestCase):
    """A leader set out for a bank eight thousand yards away while the raid
    gathered: the muster counted it as here, and the raid would have waited for
    it at the door."""

    FAR = "at:0:-14416.0,522.1,5.0"

    def setUp(self):
        self.aims = {"Mog": self.FAR, "Tib": ""}
        for name, held in (
            ("_RAID_MUSTER_ENDED", {}),
            ("_RAID_MUSTER_HELD", {}),
            ("_ERRAND_HOLD_SAID", {}),
        ):
            self._patch(name, held)
        self._patch("_ATTUNE_WALKS", set())
        self._patch("_current_travel_npc", self.aims.get)
        self._patch("_release_trade_errand", self._release)

    def _patch(self, name, value):
        patcher = mock.patch.object(bridge, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _release(self, name, aim):
        self.assertEqual(self.aims[name], aim)
        self.aims[name] = ""
        return True

    def test_a_walk_under_way_is_handed_back(self):
        bridge._muster_ends_walks("Mog", ["Mog", "Tib"])
        self.assertEqual(self.aims, {"Mog": "", "Tib": ""})

    def test_an_aim_written_again_is_left_alone(self):
        bridge._muster_ends_walks("Mog", ["Mog"])
        self.aims["Mog"] = self.FAR
        bridge._muster_ends_walks("Mog", ["Mog"])
        self.assertEqual(self.aims["Mog"], self.FAR)

    def test_a_trainer_and_the_walk_to_the_attunement_stay(self):
        self.aims["Mog"] = bridge.learnaim.TRAINER_ROLE
        bridge._muster_ends_walks("Mog", ["Mog"])
        self.assertEqual(self.aims["Mog"], bridge.learnaim.TRAINER_ROLE)
        self.aims["Mog"] = self.FAR
        bridge._ATTUNE_WALKS.add("Mog")
        bridge._muster_ends_walks("Mog", ["Mog"])
        self.assertEqual(self.aims["Mog"], self.FAR)

    def test_no_economy_walk_starts_until_the_muster_is_over(self):
        def held():
            return bool(bridge._economy_aim_hold("guild fund", "Mog", inside=False))

        self.assertFalse(held())
        bridge._RAID_MUSTER_HELD["Mog"] = {"Mog", "Tib"}
        self.assertTrue(held())
        bridge._RAID_MUSTER_HELD.clear()
        self.assertFalse(held())

    def test_the_waiting_muster_asks_for_it(self):
        realm = Realm({"Mog": standing(), "Tib": standing()})
        with (
            mock.patch.object(bridge, "_connect", realm),
            mock.patch.object(bridge, "_muster_ends_walks") as ends,
        ):
            bridge._raid_muster_wait(
                realm,
                raidrun.MOLTEN_CORE,
                "Mog",
                ["Mog", "Tib"],
                [("Mog", "moltencore", "Mog", 0, "tank")],
            )
        ends.assert_called_once_with("Mog", ["Mog", "Tib"])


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


class APersonsOrderWaitsForNoDungeon(unittest.TestCase):
    """A raid a person orders calls its people out of their dungeons at once and
    starts with the late quorum from its first minute (#4874)."""

    def _inside(self, name="Inside", **facts):
        return seat(
            name, "healer", **{"map_id": 289, "in_run": True, "grouped": True, **facts}
        )

    def _judge(self, seats, hurry=True, **more):
        return raidmuster.evaluate(
            "Oak", raidrun.MOLTEN_CORE, seats, MC_DOOR, 0.0, hurry=hurry, **more
        )

    def test_thirty_start_in_the_first_minute_while_others_are_inside(self):
        seats = roster(3, 8, 19, extra=[self._inside()])
        self.assertTrue(self._judge(seats).ready)
        self.assertFalse(self._judge(seats, hurry=False).ready)

    def test_fewer_than_the_late_quorum_still_wait(self):
        for count in ((3, 7, 22), (2, 8, 22), (3, 8, 18)):
            with self.subTest(count):
                seats = roster(*count, extra=[self._inside()])
                self.assertFalse(self._judge(seats).ready)

    def test_who_is_inside_with_its_run_uses_its_own_stone_at_once(self):
        seats = roster(3, 7, 15, extra=[self._inside()])
        self.assertEqual(self._judge(seats).hearths, ("Inside",))
        self.assertEqual(self._judge(seats, hurry=False).hearths, ())

    def test_an_inn_on_another_continent_is_a_way_out_too(self):
        seats = roster(3, 7, 15, extra=[self._inside(home_map=1)])
        self.assertEqual(self._judge(seats).hearths, ("Inside",))

    def test_nobody_is_sent_who_cannot_go(self):
        for facts in (
            {"in_combat": True},
            {"alive": False},
            {"has_stone": False},
            {"hearth_ready": False},
            {"home_map": None},
            {"in_family_run": True},
        ):
            with self.subTest(facts):
                seats = roster(3, 7, 15, extra=[self._inside(**facts)])
                self.assertEqual(self._judge(seats).hearths, ())
        seats = roster(3, 7, 15, extra=[self._inside()])
        self.assertEqual(self._judge(seats, backed_off_hearth=("Inside",)).hearths, ())

    def test_the_family_is_walked_out_by_the_module(self):
        seats = roster(3, 7, 15, extra=[self._inside("Mog"), self._inside("Tib")])
        judged = self._judge(seats, head="Mog", family_members=("Tib",))
        self.assertEqual(judged.hearths, ())

    def test_who_stands_outside_leaves_its_group_at_once_and_does_not_count(self):
        # The raid takes nobody whose finder group still has people inside.
        outside = self._inside("Outside", map_id=0)
        judged = self._judge(roster(3, 7, 22, extra=[outside]))
        self.assertFalse(judged.ready)
        self.assertEqual(judged.leave_runs, ("Outside",))

    def test_the_familys_own_dungeon_job_ends_at_once(self):
        jobs_now = {"Mog": "dungeon:scholomance", "Tib": "dungeon"}
        self.assertEqual(
            raidmuster.off_dungeon(jobs_now, ("Tib",), 0.0, hurry=True), ("Mog", "Tib")
        )
        self.assertEqual(raidmuster.off_dungeon(jobs_now, ("Tib",), 0.0), ())

    def test_a_person_orders_and_the_overseer_does_not(self):
        for source, person in (
            ("web:overseer", True),
            ("discord:someone", True),
            ("overseer:mc-first-kill", False),
            ("overseer:spire", False),
            ("", False),
        ):
            with self.subTest(source):
                self.assertIs(campaignqueue.ordered_by_person(source), person)

    def test_the_bridge_hands_the_orders_source_to_the_muster(self):
        move = campaignqueue.Move(
            why="starts",
            keyword=raidrun.MOLTEN_CORE,
            start=7,
            order_source="web:overseer",
        )
        for source, hurry in (("web:overseer", True), ("overseer:spire", False)):
            with (
                self.subTest(source),
                mock.patch.object(bridge, "_raid_bag_wait", return_value=""),
                mock.patch.object(bridge, "_class_trip_withholds", return_value=""),
                mock.patch.object(bridge, "_drive_raid", return_value=0) as drive,
            ):
                bridge._apply_queue_move(
                    dataclasses.replace(move, order_source=source), ["Mog"], "Mog"
                )
                self.assertIs(drive.call_args.kwargs["hurry"], hurry)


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


class MusterFetchesWhoWasLeftInside(unittest.TestCase):
    """A guest left at the exit of a finished run stood in no run row and on no
    open map, so nothing sent it home, and the group it was still in could not
    become the raid's."""

    FAMILY = {"head": "Mog", "family_members": {"Tib"}}

    def _hearths(self, guest, *family, elapsed=0.0, **more):
        seats = roster(3, 6, 15, extra=[guest, *(family or (seat("Mog"), seat("Tib")))])
        return raidmuster.evaluate(
            "Mog",
            raidrun.MOLTEN_CORE,
            seats,
            MC_DOOR,
            elapsed,
            **{**self.FAMILY, **more},
        ).hearths

    def _guest(self, **facts):
        return seat("Guest", "healer", **{"map_id": 229, "grouped": True, **facts})

    def test_a_seat_inside_that_no_run_holds_uses_its_stone_at_once(self):
        self.assertEqual(self._hearths(self._guest()), ("Guest",))

    def test_a_seat_whose_run_goes_on_is_left_in_it(self):
        for elapsed in (0.0, 80 * 60.0):
            with self.subTest(elapsed=elapsed):
                self.assertEqual(
                    self._hearths(self._guest(in_run=True), elapsed=elapsed), ()
                )

    def test_a_guest_in_a_familys_open_run_is_left_in_it(self):
        # Any family's: its run has no guild run row.
        for elapsed in (0.0, 80 * 60.0):
            with self.subTest(elapsed=elapsed):
                self.assertEqual(
                    self._hearths(self._guest(in_family_run=True), elapsed=elapsed),
                    (),
                )

    def test_a_familys_open_run_does_not_cost_a_seat_outside_its_place(self):
        out = seat("Guest", "healer", in_family_run=True)
        waits = raidmuster.evaluate(
            "Mog", raidrun.MOLTEN_CORE, roster(3, 6, 15, extra=[out]), MC_DOOR, 0.0
        )
        self.assertIn("Guest", waits.here)

    def test_the_bridge_reads_everybody_in_a_run_that_is_not_over(self):
        realm = Realm({})
        realm._answer = lambda sql, _args: (
            [{"members": "Mog,Tib, Guest"}, {"members": None}]
            if "overseer_dungeon_run WHERE state <> 'ended'" in sql
            else []
        )
        with mock.patch.object(bridge, "_connect", realm):
            self.assertEqual(bridge._open_family_run_names(), {"Mog", "Tib", "Guest"})

    def test_nobody_inside_is_sent_home_when_the_runs_are_not_read(self):
        realm = Realm({"Guest": standing(229)})
        for fails, held in (((), False), (("overseer_dungeon_run",), True)):
            realm.fails = fails
            with (
                self.subTest(fails=fails),
                mock.patch.object(bridge, "_connect", realm),
            ):
                (one,) = bridge._raid_muster_seats([(0, 0, "Guest", 0, "dps")], [])
                self.assertEqual(one.in_family_run, held)

    def test_the_family_itself_is_never_called_out_of_its_dungeon(self):
        inside = (seat("Mog", map_id=229), seat("Tib", map_id=229))
        self.assertEqual(self._hearths(seat("Other"), *inside), ())

    def test_the_stones_own_rules_hold_inside_too(self):
        for facts in (
            {"in_combat": True},
            {"alive": False},
            {"has_stone": False},
            {"hearth_ready": False},
            {"home_map": 1},
        ):
            with self.subTest(facts):
                self.assertEqual(self._hearths(self._guest(**facts)), ())
        self.assertEqual(self._hearths(self._guest(), backed_off_hearth=("Guest",)), ())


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
