"""A weapon carried without its skill is learned at a weapon master (#399).

The dev realm, 2026-09-28: the level 35 mage carried a Silithid Ripper (a
one-handed sword) with no Swords skill and wore no main hand; the level 38
warrior carried a Ravenwood Bow with no Bows skill and an empty ranged slot.
"""

import ast
import asyncio
import datetime
import pathlib
import unittest
from unittest import mock

import classquest
import guildjobs
import weaponskill as ws
from test_guildsocial_bridge import bridge
from townslot import Cohort

ROOT = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = (ROOT / "bridge.py").read_text(encoding="utf-8")

FACTS = {
    "Og": {"class": "mage", "level": 35, "equipped": {"chest": 16, "offhand": 22},
           "skills": {"weapons": {10, 19, 20}}},
    "Grug": {"class": "warrior", "level": 38,
             "equipped": {"mainhand": 43, "offhand": 13},
             "skills": {"weapons": {0, 4, 7, 14}}},
    "Ugga": {"class": "priest", "level": 35, "equipped": {"chest": 33},
             "skills": {"weapons": {4, 10, 19, 20}}},
}  # fmt: skip


def bag(name, entry, label, sub, inv, ilvl, rl):
    return {"name": name, "entry": entry, "label": label, "subclass": sub,
            "InventoryType": inv, "ItemLevel": ilvl, "RequiredLevel": rl,
            "AllowableClass": -1}  # fmt: skip


BAGS = [
    bag("Og", 11, "Silithid Ripper", 7, 13, 36, 31),
    bag("Og", 12, "Battlefell Sabre", 7, 21, 62, 57),  # too high a level
    bag("Grug", 21, "Ravenwood Bow", 2, 15, 32, 27),
    bag("Grug", 22, "Warlord's Axe", 0, 13, 58, 53),  # too high, and held
    bag("Ugga", 31, "Gutwrencher", 15, 13, 47, 42),  # too high
    bag("Ugga", 32, "A Sword", 7, 13, 30, 25),  # a priest cannot learn swords
]

MASTERS = [
    {"entry": 11867, "name": "Woo Ping", "faction": 12, "map_id": 0, "x": 1.0,
     "y": 1.0, "yards": 900.0, "spell": 201},
    {"entry": 11870, "name": "Archibald", "faction": 68, "map_id": 0, "x": 5.0,
     "y": 5.0, "yards": 300.0, "spell": 201},
    {"entry": 11865, "name": "Buliwyf Stonehand", "faction": 55, "map_id": 0,
     "x": 9.0, "y": 9.0, "yards": 500.0, "spell": 266},
]  # fmt: skip


class Needs(unittest.TestCase):
    def test_class_weapon_training_rules(self):
        self.assertEqual(
            {
                1: {0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 13, 15, 16, 18},
                2: {0, 1, 4, 5, 6, 7, 8},
                3: {0, 1, 2, 3, 6, 7, 8, 10, 13, 15, 16, 18},
                4: {2, 3, 4, 7, 13, 15, 16, 18},
                5: {4, 10, 15},
                7: {0, 1, 4, 5, 10, 13, 15},
                8: {7, 10, 15},
                9: {7, 10, 15},
                11: {4, 5, 6, 10, 13, 15},
            },
            ws.CLASS_WEAPONS,
        )

    def test_the_mage_needs_swords_and_the_warrior_bows(self):
        got = {
            (n.name, n.skill, n.spell, n.entry, n.slot) for n in ws.needs(FACTS, BAGS)
        }
        self.assertEqual(
            {("Og", 43, 201, 11, "mainhand"), ("Grug", 45, 264, 21, "ranged")}, got
        )

    def test_a_worn_better_weapon_needs_nothing(self):
        facts = dict(FACTS, Og=dict(FACTS["Og"], equipped={"mainhand": 40}))
        self.assertNotIn("Og", {n.name for n in ws.needs(facts, BAGS)})

    def test_commands(self):
        need = ws.needs(FACTS, BAGS)[1]
        self.assertEqual("train-weapon skill:43", need.train_command)
        self.assertEqual("e Hitem:11:0", need.equip_command)


class TheMaster(unittest.TestCase):
    def test_own_side_on_the_map_only(self):
        got = ws.choose_master(MASTERS, {201}, "alliance", 0)
        self.assertEqual(11867, got["entry"])  # Archibald is the Horde's
        self.assertEqual({}, ws.choose_master(MASTERS, {201}, "alliance", 1))
        self.assertEqual(11870, ws.choose_master(MASTERS, {201}, "horde", 0)["entry"])

    def test_in_reach(self):
        master = {"map_id": 0, "x": 0.0, "y": 0.0}
        self.assertTrue(ws.in_reach(master, {"map_id": 0, "pos_x": 3, "pos_y": 0}))
        self.assertFalse(ws.in_reach(master, {"map_id": 0, "pos_x": 6, "pos_y": 0}))
        self.assertFalse(ws.in_reach(master, {"map_id": 1, "pos_x": 0, "pos_y": 0}))


class LearnedSkillReopensEquipRetries(unittest.TestCase):
    def test_only_pre_learning_resolved_retries_for_carried_subclass_reopen(self):
        before = datetime.datetime(2026, 9, 28, 12, 0)
        learned_at = datetime.datetime(2026, 9, 28, 12, 5)
        after = datetime.datetime(2026, 9, 28, 12, 6)
        history = [
            dict(
                id=1,
                target_name="Bork",
                command="e Hitem:6681:0",
                status="error",
                created_at=before,
            ),
            dict(
                id=2,
                target_name="Bork",
                command="e Hitem:6681:0",
                status="delivered",
                created_at=after,
            ),
            dict(
                id=3,
                target_name="Bork",
                command="e Hitem:9999:0",
                status="error",
                created_at=before,
            ),
            dict(
                id=4,
                target_name="Bork",
                command="e Hitem:6681:0",
                status="pending",
                created_at=before,
            ),
        ]
        learned = [dict(name="Bork", skill=173, learned_at=learned_at)]
        carried = [dict(holder="Bork", entry=6681, item_class=2, item_subclass=15)]

        remaining, reopened = ws.reopen_equip_attempts(history, learned, carried)

        self.assertEqual([1], [row["id"] for row in reopened])
        self.assertEqual([2, 3, 4], [row["id"] for row in remaining])

    def test_training_a_different_weapon_skill_does_not_reopen_attempt(self):
        failed = dict(
            target_name="Bork",
            command="e Hitem:6681:0",
            status="error",
            created_at=datetime.datetime(2026, 9, 28, 12),
        )
        learned = [
            dict(name="Bork", skill=44, learned_at=datetime.datetime(2026, 9, 28, 13))
        ]
        carried = [dict(holder="Bork", entry=6681, item_class=2, item_subclass=15)]

        remaining, reopened = ws.reopen_equip_attempts([failed], learned, carried)

        self.assertEqual((failed,), remaining)
        self.assertEqual((), reopened)

    def test_armor_with_matching_subclass_does_not_reopen_weapon_attempt(self):
        failed = dict(
            target_name="Bork",
            command="e Hitem:6681:0",
            status="error",
            created_at=datetime.datetime(2026, 9, 28, 12),
        )
        learned = [
            dict(name="Bork", skill=173, learned_at=datetime.datetime(2026, 9, 28, 13))
        ]
        carried = [dict(holder="Bork", entry=6681, item_class=4, item_subclass=15)]

        remaining, reopened = ws.reopen_equip_attempts([failed], learned, carried)

        self.assertEqual((failed,), remaining)
        self.assertEqual((), reopened)


class WeaponSkillFamily:
    def __init__(self):
        self.actions = []
        self.lock = asyncio.Lock()
        self.in_run = False
        self.applied = []
        self.positions = {
            "Lead": {"map_id": 0, "pos_x": 100, "pos_y": 100},
            "Og": {"map_id": 0, "pos_x": 1, "pos_y": 1},
        }
        self.io = dict(
            family_of=lambda cohort: (
                (list(cohort.names), cohort.leader)
                if cohort
                else (["Lead", "Og"], "Lead")
            ),
            family_label=lambda cohort: f" for family {cohort.key}" if cohort else "",
            cohort_key=lambda cohort: cohort.key if cohort else None,
            gear_facts=lambda names: {"Og": FACTS["Og"]},
            bag_weapons=lambda names: [BAGS[0]],
            positions=lambda names: self.positions,
            teams=lambda names: {"Lead": "alliance"},
            masters=lambda at, spells, also_maps: MASTERS,
            crossings=lambda names: (),
            errand_state=lambda names: None,
            train_asked=lambda need: False,
            insert_train=self.train,
            trains_applied=lambda names: self.applied,
            insert_equip=self.equip,
            counter_yards=8,
        )

    def _weapon_skill_io(self):
        return ws.WeaponSkillIO(**self.io)

    def _town_errand_lock(self, names):
        return self.lock

    async def _mid_run(self, names):
        return self.in_run

    async def _claim_town_slot(self, claimant, leader, aim, *, urgent, cohort):
        self.actions.append(("walk", claimant, leader, aim, urgent, cohort))
        return True

    def train(self, need):
        self.actions.append(("train", need.name, need.train_command, need.entry))
        return 1

    def equip(self, row):
        self.actions.append(("equip", row["name"], row["entry"]))
        return 1


class TheWeaponSkillPass(unittest.IsolatedAsyncioTestCase):
    async def test_equips_what_was_trained_even_when_the_family_is_in_a_run(self):
        family = WeaponSkillFamily()
        family.applied = [dict(name="Og", skill="43", entry="11")]
        family.in_run = True

        await ws.WeaponSkillPass(family).run_once()

        self.assertEqual([("equip", "Og", "11")], family.actions)

    async def test_trains_the_member_already_in_reach_of_the_weapon_master(self):
        family = WeaponSkillFamily()

        await ws.WeaponSkillPass(family).run_once()

        self.assertEqual([("train", "Og", "train-weapon skill:43", 11)], family.actions)

    async def test_walks_the_cohort_leader_when_the_member_is_out_of_reach(self):
        family = WeaponSkillFamily()
        family.positions["Og"] = {"map_id": 0, "pos_x": 100, "pos_y": 100}
        cohort = Cohort("Other", "Lead", ("Lead", "Og"))

        await ws.WeaponSkillPass(family).run_once(cohort)

        self.assertEqual(
            [("walk", "weapon master", "Lead", "11867", True, "Other")], family.actions
        )


class CrossingFamily(WeaponSkillFamily):
    """A family whose only weapon master is over the sea. Its crossing runs in the
    bridge's own `_class_cross_row`, with the realm's row and answer faked."""

    CAP = 4321.0
    _class_cross_row = bridge.Bridge._class_cross_row
    _boats_used = bridge.Bridge._boats_used
    _boats_waiting = bridge.Bridge._boats_waiting

    def __init__(self):
        super().__init__()
        self.positions = {
            name: {"map_id": 1, "pos_x": 100, "pos_y": 100} for name in ("Lead", "Og")
        }
        self.io["masters"] = lambda at, spells, also_maps: [dict(MASTERS[0], spawn=77)]

    def _guild_walk_cap(self):
        return self.CAP

    async def _boat_row_written(self, name):
        self.actions.append(("written", name))

    async def _await_corps_answer(self, row_id, seconds):
        return {"status": "applied", "detail": "arrived"}

    def insert(self, step, row, rest, cap):
        self.actions.append(("cross", step.holder, row.command, row.source, rest, cap))
        return 5


class TheFamilyCrossesToAFarMaster(unittest.IsolatedAsyncioTestCase):
    async def test_the_pass_writes_the_crossing_row_through_the_bridge(self):
        # #4476 gave _class_cross_row a third argument and this caller kept two.
        family = CrossingFamily()

        with mock.patch.object(bridge, "_insert_job_walk", family.insert):
            await ws.WeaponSkillPass(family).run_once()

        source = guildjobs.source_for(guildjobs.WEAPON_CROSS_ACTION, "Lead")
        command = classquest.cross_command(0)
        self.assertEqual(
            [
                ("cross", "Lead", command, source, (), CrossingFamily.CAP),
                ("written", "Lead"),
            ],
            family.actions,
        )


class TheBridge(unittest.TestCase):
    def test_the_loop_runs_and_defines_its_helpers(self):
        self.assertEqual(1, BRIDGE.count('_Pass("_weapon_skill_loop"),'))
        self.assertTrue(callable(ws.WeaponSkillPass.run_once))
        names = {
            n.name
            for n in ast.walk(ast.parse(BRIDGE))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for fn in ("_weapon_skill_once", "_weapon_skill_equip", "_weapon_skill_train"):
            self.assertNotIn(fn, names)
        for fn in (
            "_weapon_skill_changes",
            "_fetch_bag_weapons",
            "_fetch_weapon_masters",
            "_insert_weapon_train",
            "_weapon_trains_applied",
            "_insert_weapon_equip",
        ):
            self.assertIn(fn, names)

    def test_equip_retry_history_reopens_after_applied_skill_training(self):
        self.assertIn("weaponskill.reopen_equip_attempts", BRIDGE)
        body = BRIDGE[BRIDGE.index("def _weapon_skill_changes(") :]
        body = body[: body.index("_BAG_WEAPONS_SQL =")]
        self.assertIn("status = 'applied'", body)
        self.assertIn("updated_at AS learned_at", body)
        self.assertIn("weaponskill.TRAIN_SOURCE", body)

    def test_the_row_is_the_verb_the_module_reads(self):
        self.assertIn("VALUES (%s, %s, 'cast', %s, %s)", BRIDGE)


if __name__ == "__main__":
    unittest.main()
