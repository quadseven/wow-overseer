"""Town errand aim replacement, position-measured arrival, and unable-member
exclusion (Refs #3616).

Replays the logged timeline with invented character names (Krag leader, Bram,
Dorn, Sera healer, Vex straggler):
  - 14:55:56Z: mail (individual) writes an old mailbox aim (at:0:-20.4,-929.4,55.5)
    onto Krag, Bram, Dorn and at:1:5103.5,-360.5,357.0 onto Sera.
  - 15:05:26Z: town errand starts for the home mailbox at:0:-6673.9,-2174.3,244.2
    and hearths the family; Krag, Bram and Dorn arrive at (-6442, -2221).
  - 15:05:27Z: Sera is refused hearth with 'character is in combat'.
  - 15:05:44Z, 15:15:33Z, 15:17:50Z: Vex's hearth cast never starts three times.
  - 15:18:12Z: Krag moves past (-6641, -2176) on the old aim (or stands 238y
    away with an empty column) and must NOT be declared standing at the mailbox.
"""

import ast
import asyncio
import dataclasses
import logging
import pathlib
import types
import unittest

import bag_pressure
import guildrun
import learnaim
import mailrun
import situation
import townerrand as te
import travel

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)
BRIDGE_TREE = ast.parse(BRIDGE)

HOME_HUB = {
    "map_id": 0,
    "x": -6673.9,
    "y": -2174.3,
    "z": 244.2,
    "bind": True,
    "place": "Krag's hearthstone point",
}
HOME_AIM = "at:0:-6673.9,-2174.3,244.2"
OLD_HILLSBRAD_AIM = "at:0:-20.4,-929.4,55.5"
OLD_KALIMDOR_AIM = "at:1:5103.5,-360.5,357.0"
NAMES = ["Bram", "Dorn", "Krag", "Sera", "Vex"]


def _at(x, y, map_id=0):
    return {"map_id": map_id, "pos_x": x, "pos_y": y}


def _functions(*names):
    want = set(names)
    found = {}
    for node in ast.walk(BRIDGE_TREE):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in want
        ):
            found[node.name] = node
    missing = want - set(found)
    if missing:
        raise AssertionError("missing from bridge.py: %s" % sorted(missing))
    return [found[name] for name in names]


class PureTownErrandRules(unittest.TestCase):
    def test_follower_only_hearth_does_not_block_leaders_aim(self):
        # 15:05:26Z start -> 15:06:11Z (45s later) leader landed, follower hearths
        t_start = 1000.0
        state = te.start(t_start, HOME_HUB, te.BAG_PRESSURE_WHY, hearthed=True)
        self.assertFalse(te.aim_now(state, t_start + 30.0))
        t_regroup = t_start + te.HEARTH_SECONDS
        self.assertTrue(te.aim_now(state, t_regroup))
        self.assertTrue(te.regroup_now(state, t_regroup))

        after_follower = te.hearthing(state, t_regroup, leader_cast=False)
        self.assertTrue(te.aim_now(after_follower, t_regroup))
        self.assertFalse(te.regroup_now(after_follower, t_regroup + 10.0))
        self.assertTrue(te.regroup_now(after_follower, t_regroup + te.HEARTH_SECONDS))

        # Default (leader_cast=True) keeps blocking the leader during its own cast.
        after_leader = te.hearthing(state, t_regroup)
        self.assertFalse(te.aim_now(after_leader, t_regroup + 10.0))

    def test_short_fight_in_combat_does_not_leave_member_out(self):
        # A brief 10-second fight at the start (1 refusal, or 2 refusals only
        # 10s apart) must NOT lock a member out of a 120-minute trip cycle.
        single = [
            {
                "name": "Bram",
                "status": "error",
                "detail": "character is in combat",
                "age": 10,
                "id": 10,
            }
        ]
        self.assertEqual({}, te.hearth_unable(single, combat_window=180.0))

        brief_pair = [
            {
                "name": "Bram",
                "status": "error",
                "detail": "character is in combat",
                "age": 20,
                "id": 10,
            },
            {
                "name": "Bram",
                "status": "error",
                "detail": "character is in combat",
                "age": 10,
                "id": 11,
            },
        ]
        self.assertEqual({}, te.hearth_unable(brief_pair, combat_window=180.0))

    def test_long_fight_and_three_no_cast_failures_leave_members_out(self):
        # Sera refused in combat at 15:05:26Z (age=114s) and 15:06:40Z (age=40s,
        # span=74s >= 60s, no applied hearth between) -> left out in minute 2.
        # Vex's cast never started at 15:05:44Z, 15:15:33Z, 15:17:50Z.
        rows = [
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 114,
                "id": 2401898,
            },
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 40,
                "id": 2401920,
            },
            {
                "name": "Vex",
                "status": "unchanged",
                "detail": "the cast never started and the character never left",
                "age": 726,
                "id": 2401897,
            },
            {
                "name": "Vex",
                "status": "unchanged",
                "detail": "the cast never started and the character never left",
                "age": 137,
                "id": 2402016,
            },
        ]
        # Two no-cast failures are not yet three; Sera in a long fight is left out.
        unable = te.hearth_unable(rows, combat_window=180.0)
        self.assertIn("Sera", unable)
        self.assertNotIn("Vex", unable)

        # Third no-cast failure at 15:17:50Z leaves Vex out too.
        rows.append(
            {
                "name": "Vex",
                "status": "unchanged",
                "detail": "the cast never started and the character never left",
                "age": 22,
                "id": 2402034,
            }
        )
        unable = te.hearth_unable(rows, combat_window=180.0)
        self.assertIn("Sera", unable)
        self.assertIn("Vex", unable)

        # An applied hearth between the two combat refusals resets the count.
        reset_rows = [
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 114,
                "id": 1,
            },
            {
                "name": "Sera",
                "status": "applied",
                "detail": "",
                "age": 70,
                "id": 2,
            },
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 40,
                "id": 3,
            },
        ]
        self.assertEqual({}, te.hearth_unable(reset_rows, combat_window=180.0))

    def test_hearth_unable_also_matches_cast_did_not_start_and_resets_on_applied(self):
        rows = [
            {
                "name": "Vex",
                "status": "error",
                "detail": "the cast did not start and every wall this row can read was clear",
                "age": 300,
                "id": 1,
            },
            {
                "name": "Vex",
                "status": "error",
                "detail": "the cast did not start",
                "age": 200,
                "id": 2,
            },
            {
                "name": "Vex",
                "status": "error",
                "detail": "the cast did not start",
                "age": 100,
                "id": 3,
            },
        ]
        self.assertIn("Vex", te.hearth_unable(rows))

        # A newer applied hearth clears the streak.
        rows.append(
            {
                "name": "Vex",
                "status": "applied",
                "detail": "",
                "age": 10,
                "id": 4,
            }
        )
        self.assertNotIn("Vex", te.hearth_unable(rows))

    def test_hearth_unable_ignores_stale_combat_refusal_outside_window(self):
        rows = [
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 600,
                "id": 1,
            }
        ]
        self.assertEqual({}, te.hearth_unable(rows, combat_window=300.0))

    def test_hearth_unable_clears_combat_when_newer_row_is_out_of_combat(self):
        rows = [
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 120,
                "id": 1,
            },
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 50,
                "id": 2,
            },
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is moving",
                "age": 20,
                "id": 3,
            },
        ]
        self.assertEqual({}, te.hearth_unable(rows, combat_window=300.0))

    def test_left_out_member_that_reaches_hub_rejoins_for_steps(self):
        state = te.leave_out(
            te.start(1000.0, HOME_HUB, te.BAG_PRESSURE_WHY), {"Sera", "Vex"}
        )
        # Still far away -> both stay left out.
        still_out = te.rejoined_at_hub(state, HOME_HUB, {"Sera": _at(-6442.0, -2221.0)})
        self.assertEqual(frozenset({"Sera", "Vex"}), still_out.left_out)
        # Sera arrives within GATHER_YARDS of Kargath mailbox -> rejoins!
        back = te.rejoined_at_hub(state, HOME_HUB, {"Sera": _at(-6670.0, -2175.0)})
        self.assertEqual(frozenset({"Vex"}), back.left_out)

    def test_leader_arrival_requires_position_and_not_another_aim_or_empty_column(self):
        # 238 yards away at (-6442, -2221) with an empty column: NOT at mailbox.
        self.assertFalse(
            te.leader_stands_at_hub(HOME_HUB, _at(-6442.0, -2221.0), "", HOME_AIM)
        )
        # Missing / unsettled position with an empty column: NOT at mailbox.
        self.assertFalse(te.leader_stands_at_hub(HOME_HUB, None, "", HOME_AIM))
        # Passing 32.9y from mailbox at (-6641, -2176) on old Hillsbrad aim: NOT at mailbox.
        self.assertFalse(
            te.leader_stands_at_hub(
                HOME_HUB, _at(-6641.0, -2176.0), OLD_HILLSBRAD_AIM, HOME_AIM
            )
        )
        # Before the errand has aimed the leader, arrival watch must NOT run.
        unaimed = te.start(1000.0, HOME_HUB, te.BAG_PRESSURE_WHY)
        self.assertFalse(te.can_watch_arrival(unaimed, "", HOME_AIM))
        self.assertFalse(te.can_watch_arrival(unaimed, OLD_HILLSBRAD_AIM, HOME_AIM))
        # Once aimed at HOME_AIM, arrival watch runs only if column is empty or HOME_AIM.
        aimed = te.aimed(unaimed, 1000.0)
        self.assertTrue(te.can_watch_arrival(aimed, HOME_AIM, HOME_AIM))
        self.assertTrue(te.can_watch_arrival(aimed, "", HOME_AIM))
        self.assertFalse(te.can_watch_arrival(aimed, OLD_HILLSBRAD_AIM, HOME_AIM))
        # Settled at the mailbox with empty or HOME_AIM column: AT mailbox.
        self.assertTrue(
            te.leader_stands_at_hub(HOME_HUB, _at(-6670.0, -2175.0), HOME_AIM, HOME_AIM)
        )
        self.assertTrue(
            te.leader_stands_at_hub(HOME_HUB, _at(-6670.0, -2175.0), "", HOME_AIM)
        )

    def test_active_members_excludes_left_out(self):
        self.assertEqual(
            ["Bram", "Dorn", "Krag"],
            te.active_members(NAMES, frozenset({"Sera", "Vex"})),
        )


class BridgeTownErrandReplay(unittest.TestCase):
    def _build_harness(self):
        self.now = 1000.0
        self.columns = {
            "Krag": OLD_HILLSBRAD_AIM,
            "Bram": OLD_HILLSBRAD_AIM,
            "Dorn": OLD_HILLSBRAD_AIM,
            "Sera": OLD_KALIMDOR_AIM,
            "Vex": "at:0:-6441.7,-2220.7,328.5",
        }
        self.alone_aims = {
            "Krag": OLD_HILLSBRAD_AIM,
            "Bram": OLD_HILLSBRAD_AIM,
            "Dorn": OLD_HILLSBRAD_AIM,
            "Sera": OLD_KALIMDOR_AIM,
        }
        self.positions = {
            "Krag": _at(-20.0, -920.0, 0),
            "Bram": _at(-22.0, -920.0, 0),
            "Dorn": _at(-24.0, -920.0, 0),
            "Sera": _at(5100.0, -360.0, 1),
            "Vex": _at(1421.4, -2464.3, 0),
        }
        self.binds = {n: situation.Point(0, -6673.9, -2174.3, 244.2) for n in NAMES}
        self.hearthed = frozenset()
        self.hearths = []
        self.unable_rows = []
        self.backed_off = set()
        self.aims_claimed = []
        self.step_calls = []
        self.watch_called = 0
        self.watch_result = False
        self.logs = []
        self.released_aims = []

        def release_trade(name, aim):
            if self.columns.get(name) == aim:
                self.columns[name] = ""
                self.released_aims.append((name, aim))
                return True
            return False

        def is_econ(aim):
            return bool(aim) and aim != learnaim.TRAINER_ROLE

        ns = {
            "asyncio": asyncio,
            "dataclasses": dataclasses,
            "guildrun": guildrun,
            "learnaim": learnaim,
            "mailrun": mailrun,
            "travel": travel,
            "bag_pressure": bag_pressure,
            "townerrand": te,
            "_pass_completed": lambda name: True,
            "log": types.SimpleNamespace(
                info=lambda fmt, *a: self.logs.append(fmt % a if a else fmt),
                warning=lambda fmt, *a: self.logs.append(fmt % a if a else fmt),
            ),
            "time": types.SimpleNamespace(monotonic=lambda: self.now),
            "TOWN_ERRAND_CLAIMANT": "town errand",
            "TOWN_ERRAND_SOURCE": "overseer:town-errand",
            "_TOWN_ERRANDS": {},
            "_TOWN_ERRAND_MARKS": {},
            "_TOWN_ERRAND_FUNDED": {},
            "_TOWN_ERRAND_BOUGHT": {},
            "_TOWN_ERRAND_HEAD_AWAY": set(),
            "_BAG_HOLD": {},
            "_BAG_HOLD_STUCK": {},
            "_ALONE_AIMS": self.alone_aims,
            "_family_of": lambda cohort: (list(NAMES), "Krag"),
            "_cohort_key": lambda cohort: None,
            "_family_label": lambda cohort: " for family Krag",
            "_fetch_gearup_facts": lambda names: {},
            "_mail_gear_holders": lambda names: {},
            "_fetch_teams": lambda names: {"Krag": "horde"},
            "_fetch_capital_hub": lambda leader, team, standing=None: {},
            "_fetch_bind_hub": lambda leader: dict(HOME_HUB),
            "guildjobs": types.SimpleNamespace(entrances=lambda: {}),
            "_fetch_positions": lambda names: {
                n: self.positions[n] for n in names if n in self.positions
            },
            "_movement_reads": lambda names: {
                "binds": self.binds,
                "hearthed": self.hearthed,
            },
            "_current_travel_npc": lambda name: self.columns.get(name, ""),
            "_is_economy_aim": is_econ,
            "_release_trade_errand": release_trade,
            "_release_learn_aim": lambda name: False,
            "_queue_stall_floor": lambda names: 0.0,
            "_campaign_waiting": lambda names: True,
            "_bag_errand_needed": lambda names, free, waiting, claims: True,
            "_fetch_free_slots": lambda names: {
                "Bram": 2,
                "Dorn": 8,
                "Krag": 8,
                "Sera": 6,
                "Vex": 3,
            },
            "_insert_hearth": lambda name, source: self.hearths.append(name) or 1,
            "_hearth_backed_off_names": lambda names, source, moving=0: (
                set(names) & self.backed_off
            ),
            "_hearth_unable_names": lambda names, combat_window=None: te.hearth_unable(
                [r for r in self.unable_rows if r["name"] in names],
                combat_window=(
                    combat_window
                    if combat_window is not None
                    else te.HEARTH_UNABLE_WINDOW_SECONDS
                ),
            ),
            "_town_errand_jobs": lambda names: len(names),
            "_hub_aim": lambda hub: (
                "at:%d:%.1f,%.1f,%.1f" % (hub["map_id"], hub["x"], hub["y"], hub["z"])
                if hub
                else ""
            ),
        }
        mod = ast.Module(
            body=_functions(
                "_clear_older_errand_aims",
                "_town_errand_once",
                "_town_errand_start",
                "_town_errand_regroup",
                "_town_errand_release_trainer",
            ),
            type_ignores=[],
        )
        exec(compile(mod, "bridge.py", "exec"), ns)  # noqa: S102
        self.ns = ns

        class Slot:
            def reserve(self, *a):
                return True

            def unreserve(self, *a):
                pass

        class Fam:
            def __init__(inner):
                inner._claims = None
                inner.slot = Slot()

            def _cohort_town_slot(inner, _cohort):
                return inner.slot

            async def _mid_run(inner, names):
                return False

            async def _settled_positions(inner, names):
                return {n: self.positions[n] for n in names if n in self.positions}

            async def _aim_stranded_bag_pressure_members(inner, *a):
                return 0

            async def _town_errand_aim(inner, leader, aim, cohort, by_portal=False):
                self.aims_claimed.append((leader, aim))
                self.columns[leader] = aim
                return True

            async def _town_errand_watch_arrival(inner, hub, leader):
                self.watch_called += 1
                return self.watch_result

            async def _town_errand_step(inner, state, *a):
                self.step_calls.append(state.current_step)
                return False

            async def _town_errand_release(inner, *a):
                pass

        fam = Fam()
        fam._town_errand_start = lambda *a: ns["_town_errand_start"](fam, *a)
        fam._town_errand_regroup = lambda *a: ns["_town_errand_regroup"](fam, *a)
        fam._town_errand_release_trainer = lambda *a: ns[
            "_town_errand_release_trainer"
        ](fam, *a)
        self.fam = fam

    def _tick(self, delta=0.0):
        self.now += delta
        asyncio.run(self.ns["_town_errand_once"](self.fam))
        return self.ns["_TOWN_ERRANDS"][tuple(sorted(NAMES))]

    def test_start_clears_older_aims_and_unable_members_never_block_others(self):
        self._build_harness()
        # 15:05:26Z: town errand starts for Kargath mailbox; older mail aims stand.
        state = self._tick(0.0)
        self.assertEqual(te.GO, state.phase)
        self.assertEqual(sorted(NAMES), sorted(self.hearths))
        # Every older economy aim (Hillsbrad + Kalimdor) was cleared before hearthing.
        for name in NAMES:
            self.assertEqual("", self.columns[name], name)
        self.assertEqual({}, self.alone_aims)

        # 15:05:44Z: Krag, Bram, Dorn land at Kargath (-6442, -2221), 238y from hub.
        # Sera refused in combat twice 74s apart (15:05:26Z, 15:06:40Z); Vex failed
        # to start cast 3 times (15:05:44Z, 15:15:33Z, 15:17:50Z).
        self.positions["Krag"] = _at(-6442.0, -2221.0, 0)
        self.positions["Bram"] = _at(-6440.0, -2221.0, 0)
        self.positions["Dorn"] = _at(-6444.0, -2221.0, 0)
        self.hearthed = frozenset({"Krag", "Bram", "Dorn"})
        self.unable_rows = [
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 114,
                "id": 101,
            },
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 40,
                "id": 104,
            },
            {
                "name": "Vex",
                "status": "unchanged",
                "detail": "the cast never started and the character never left",
                "age": 726,
                "id": 100,
            },
            {
                "name": "Vex",
                "status": "unchanged",
                "detail": "the cast never started and the character never left",
                "age": 137,
                "id": 102,
            },
            {
                "name": "Vex",
                "status": "unchanged",
                "detail": "the cast never started and the character never left",
                "age": 22,
                "id": 103,
            },
        ]
        self.hearths.clear()

        # 15:06:40Z+: Sera and Vex are left out, zero new hearths
        # are sent, and Krag is IMMEDIATELY aimed at Kargath mailbox!
        state = self._tick(te.HEARTH_SECONDS)
        self.assertEqual(frozenset({"Sera", "Vex"}), state.left_out)
        self.assertEqual([], self.hearths)
        self.assertEqual([("Krag", HOME_AIM)], self.aims_claimed)
        self.assertEqual(HOME_AIM, self.columns["Krag"])
        self.assertTrue(state.go_aimed)
        # Still 238y away, NOT at the mailbox.
        self.assertEqual(te.GO, state.phase)

        # Even if Krag's column clears while still at (-6442, -2221), an empty
        # column NEVER declares Krag standing at the mailbox.
        self.columns["Krag"] = ""
        state = self._tick(30.0)
        self.assertEqual(te.GO, state.phase)

        # Krag, Bram, Dorn walk to Kargath mailbox (-6673.9, -2174.3): GO -> GATHER -> STEPS
        # immediately without waiting GATHER_SECONDS for Sera or Vex!
        self.positions["Krag"] = _at(-6673.0, -2174.0, 0)
        self.positions["Bram"] = _at(-6672.0, -2174.0, 0)
        self.positions["Dorn"] = _at(-6674.0, -2174.0, 0)
        state = self._tick(30.0)
        self.assertEqual(te.GATHER, state.phase)
        state = self._tick(30.0)
        self.assertEqual(te.STEPS, state.phase)
        self.assertEqual(te.VENDOR, state.current_step)

        # If Sera later frees herself and reaches Kargath mailbox, she rejoins!
        self.positions["Sera"] = _at(-6673.0, -2174.0, 0)
        state = self._tick(30.0)
        self.assertEqual(frozenset({"Vex"}), state.left_out)

    def test_follower_still_hearthing_does_not_starve_leaders_hub_aim(self):
        self._build_harness()
        self._tick(0.0)
        # Krag, Bram, Dorn arrive at Kargath; Vex has only 1 no-cast failure so far,
        # not backed off, and regroup hearths Vex alone (leader Krag NOT in far).
        self.positions["Krag"] = _at(-6442.0, -2221.0, 0)
        self.positions["Bram"] = _at(-6440.0, -2221.0, 0)
        self.positions["Dorn"] = _at(-6444.0, -2221.0, 0)
        self.hearthed = frozenset({"Krag", "Bram", "Dorn"})
        self.unable_rows = [
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 114,
                "id": 201,
            },
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 40,
                "id": 203,
            },
            {
                "name": "Vex",
                "status": "unchanged",
                "detail": "the cast never started and the character never left",
                "age": 800,
                "id": 202,
            },
        ]
        self.hearths.clear()

        state = self._tick(te.HEARTH_SECONDS)
        # Vex hearthed (Sera left out), AND Krag STILL got aimed at HOME_AIM on
        # this very same pass!
        self.assertEqual(["Vex"], self.hearths)
        self.assertEqual(frozenset({"Sera"}), state.left_out)
        self.assertEqual([("Krag", HOME_AIM)], self.aims_claimed)
        self.assertTrue(state.go_aimed)

    def test_1518_flyby_on_old_aim_never_triggers_stands_at_the_mailbox(self):
        self._build_harness()
        # Simulate the exact 15:18:12Z state: errand in GO, not yet aimed at hub,
        # leader carrying the old Hillsbrad aim while passing (-6641, -2176)
        # (32.9y from Kargath mailbox) with arrival watch ready to return True.
        key = tuple(sorted(NAMES))
        self.ns["_TOWN_ERRANDS"][key] = te.State(
            phase=te.GO,
            started=self.now - 760.0,
            phase_since=self.now - 760.0,
            hub=dict(HOME_HUB),
            why=te.BAG_PRESSURE_WHY,
            hearth_until=self.now + 30.0,  # mid-cast so aim_now is False
            go_aimed=False,
        )
        self.columns["Krag"] = OLD_HILLSBRAD_AIM
        self.positions["Krag"] = _at(-6641.0, -2176.0, 0)
        self.watch_result = True

        state = self._tick(0.0)
        self.assertEqual(te.GO, state.phase)
        self.assertEqual(0, self.watch_called)
        self.assertFalse(
            any("the leader stands at the mailbox" in line for line in self.logs)
        )

    def test_trainer_aim_is_never_cleared_as_an_older_economy_aim(self):
        self._build_harness()
        self.columns["Bram"] = learnaim.TRAINER_ROLE
        cleared = self.ns["_clear_older_errand_aims"](NAMES, HOME_AIM)
        self.assertEqual(learnaim.TRAINER_ROLE, self.columns["Bram"])
        self.assertNotIn(("Bram", learnaim.TRAINER_ROLE), cleared)
        self.assertEqual("", self.columns["Krag"])


class HearthUnableReader(unittest.TestCase):
    def _load(self, rows, raise_on_connect=None):
        calls = []

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params=()):
                calls.append((sql, params))

            def fetchall(self):
                return rows

        class Conn:
            def __enter__(self):
                if raise_on_connect is not None:
                    raise raise_on_connect
                return self

            def __exit__(self, *a):
                return False

            def cursor(self):
                return Cursor()

        ns = {
            "townerrand": te,
            "_connect": Conn,
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=RuntimeError)
            ),
            "log": logging.getLogger("t"),
        }
        mod = ast.Module(body=_functions("_hearth_unable_names"), type_ignores=[])
        exec(compile(mod, "bridge.py", "exec"), ns)  # noqa: S102
        return ns["_hearth_unable_names"], calls

    def test_db_and_os_errors_fail_open_to_empty(self):
        for exc in (RuntimeError(2003), OSError("conn reset")):
            ask, _ = self._load([], raise_on_connect=exc)
            self.assertEqual({}, ask(["Sera", "Vex"], 120.0))

    def test_reads_recent_hearth_rows_across_sources(self):
        rows = [
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 114,
                "id": 8,
            },
            {
                "name": "Sera",
                "status": "error",
                "detail": "character is in combat",
                "age": 40,
                "id": 9,
            },
        ]
        ask, calls = self._load(rows)
        self.assertEqual({"Sera": "refused in combat"}, ask(["Sera", "Vex"], 180.0))
        self.assertEqual(1, len(calls))
        self.assertIn("kind = 'hearth'", calls[0][0])


class MailIndividualYieldsToActiveTownErrand(unittest.TestCase):
    def test_mail_member_walks_skips_members_on_an_active_town_errand(self):
        aimed = []
        passing = []
        ns = {
            "asyncio": asyncio,
            "mailrun": mailrun,
            "travel": travel,
            "TOWN_COUNTER_YARDS": 8,
            "log": types.SimpleNamespace(info=lambda *a, **k: None),
            "_family_label": lambda cohort: "",
            "_fetch_positions": lambda names: {
                "Krag": _at(-20.0, -920.0, 0),
                "Bram": _at(-20.0, -920.0, 0),
            },
            "_nearest_mailbox": lambda name: {
                "map_id": 0,
                "x": -20.4,
                "y": -929.4,
                "z": 55.5,
            },
            "_aim_members_alone": lambda names, aim: aimed.append((names, aim)) or 1,
            "_TOWN_ERRANDS": {
                tuple(sorted(NAMES)): te.start(1000.0, HOME_HUB, te.BAG_PRESSURE_WHY)
            },
        }
        mod = ast.Module(
            body=_functions("_on_town_errand", "_mail_member_walks"),
            type_ignores=[],
        )
        exec(compile(mod, "bridge.py", "exec"), ns)  # noqa: S102

        class Fam:
            async def _aimable_alone(self, claimant, names, aim):
                return list(names)

            async def _mail_in_passing(self, takes, seen, cohort):
                passing.append(len(takes))

        takes = [
            mailrun.Take(
                character="Krag",
                verb=mailrun.TAKE_MONEY,
                mail_id=1,
                item_guid=0,
                why="gold",
            )
        ]
        asyncio.run(ns["_mail_member_walks"](Fam(), takes, set(), None))
        self.assertEqual([], aimed)


if __name__ == "__main__":
    unittest.main()
