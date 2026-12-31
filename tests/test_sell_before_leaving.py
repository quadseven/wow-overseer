"""A leader with full bags at a counter sells before it gives the errand up (#4485).

The sale pass comes round every few minutes. A leader that had just reached the
vendor was told to drop the errand for deaths some minutes old, and was led off
seconds before that pass, so the bags stayed full and every dungeon withheld.
"""

import ast
import asyncio
import pathlib
import types
import unittest

import bag_pressure
import campaignqueue
import jev_movement as jm
import jobs
import raidrun
import situation as sit
import townslot

BRIDGE = pathlib.Path(__file__).resolve().parent.parent / "bridge.py"
TREE = ast.parse(BRIDGE.read_text())
LEADER, OTHER = "Grug", "Bork"
START = 5000.0


def _load(names, ns):
    found = [
        n
        for n in ast.walk(TREE)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names
    ]
    for name in ("_SOLD_BEFORE_LEAVING", "SOLD_BEFORE_LEAVING_SECONDS"):
        found += [
            n
            for n in TREE.body
            if isinstance(n, (ast.Assign, ast.AnnAssign))
            and name in ast.unparse(getattr(n, "target", None) or n.targets[0])
        ]
    exec(compile(ast.Module(found, []), "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source
    return ns


class SellBeforeLeaving(unittest.TestCase):
    def setUp(self):
        self.now = START
        self.did, self.log, self.cohorts = [], [], []
        self.free = {LEADER: 0, OTHER: 20}
        self.at_counter = True
        self.health, self.in_combat = 100, False
        self.claimant, self.aim = "economy", "vendor"
        self.chosen = jm.DROP_ERRAND
        self.job, self.picked = "town run", {}
        self.sale_fails = self.read_fails = False
        self.own_key = "own"
        self.ns = _load(
            ["_movement_for", "_movement_due", "_sells_before_leaving", "_at_floor"],
            {
                "asyncio": asyncio,
                "time": types.SimpleNamespace(monotonic=lambda: self.now),
                "bag_pressure": bag_pressure,
                "campaignqueue": campaignqueue,
                "jev_movement": types.SimpleNamespace(
                    **{**vars(jm), "ask": self.ask, "note_cast": lambda *a: None}
                ),
                "jobs": jobs,
                "raidrun": raidrun,
                "townslot": townslot,
                "_raid_picked": lambda: self.picked,
                "_leader_stand_facts": self.stand,
                "_fetch_free_slots": self.slots,
                "_fetch_town": lambda name: types.SimpleNamespace(vendor=True),
                "_leader_at_sell_counter": lambda name, town: self.at_counter,
                "log": types.SimpleNamespace(
                    info=lambda msg, *a: self.log.append(msg % a),
                    exception=lambda msg, *a: self.log.append(msg % a),
                ),
            },
        )
        self.bridge = types.SimpleNamespace(
            _movement_seen={},
            _mid_run=self.nobody,
            _movement_facts=self.facts,
            _movement_record=self.nobody,
            _carry_out_movement=self.carry_out,
            _travel_slot_of=lambda key: None,
            _vendor_once=self.sell,
            _activity_own_key=self.own_key,
            _jev=None,
        )
        for name in ("_movement_for", "_movement_due", "_sells_before_leaving"):
            if name in self.ns:
                setattr(self.bridge, name, types.MethodType(self.ns[name], self.bridge))

    async def nobody(self, *a):
        return False

    async def stand(self, stands, facts, job, now):
        return facts

    async def ask(self, client, facts, rule):
        return types.SimpleNamespace(carried_out=self.chosen)

    async def carry_out(self, key, facts, judgment, slot):
        self.did.append(judgment.carried_out)

    async def sell(self, cohort=None):
        self.did.append("sale")
        self.cohorts.append(cohort)
        if self.sale_fails:
            raise RuntimeError("the sale pass broke")

    def slots(self, names):
        if self.read_fails:
            raise RuntimeError("the bags could not be read")
        return {n: self.free[n] for n in names}

    async def facts(self, key, names, leader):
        body = sit.Body(
            name=LEADER,
            at=sit.Point(0, 1.0, 2.0, 3.0),
            health=self.health,
            max_health=100,
            in_combat=self.in_combat,
            age=1,
        )
        return jm.Facts(
            family=LEADER,
            where=types.SimpleNamespace(leader=LEADER, lead_body=body),
            errand=self.aim,
            claimant=self.claimant,
        )

    def movement(self, key="k", after=0.0):
        self.now += after
        fam = {"names": [LEADER, OTHER], "leader": {"name": LEADER, "job": self.job}}
        asyncio.run(self.bridge._movement_for(key, fam, None))
        return self.did

    def test_the_sale_comes_at_once_and_the_errand_stands(self):
        self.assertEqual(["sale"], self.movement())
        self.assertIn("Grug", " ".join(self.log))

    def test_the_next_ask_may_drop_it_within_ten_minutes(self):
        self.movement()
        self.assertEqual(["sale"], self.movement(after=60.0))
        self.assertEqual(
            ["sale", jm.DROP_ERRAND], self.movement(after=jm.ASK_SECONDS - 60.0)
        )
        self.assertLess(jm.ASK_SECONDS, 600.0)

    def test_two_passes_at_once_sell_once_and_keep_the_errand(self):
        async def both():
            facts = await self.facts("k", [LEADER, OTHER], LEADER)
            ask = self.bridge._sells_before_leaving
            return await asyncio.gather(
                *(ask("k", facts, [LEADER, OTHER], self.now) for _ in range(2))
            )

        self.assertEqual([True, True], asyncio.run(both()))
        self.assertEqual(["sale"], self.did)

    def test_a_later_visit_sells_again(self):
        self.movement()
        self.movement(after=jm.ASK_SECONDS)
        self.movement(after=jm.ACT_COOLDOWN_SECONDS)
        self.assertEqual(["sale", jm.DROP_ERRAND, "sale"], self.did)

    def test_another_family_sells_as_its_own_cohort(self):
        self.movement("k")
        self.assertEqual([townslot.Cohort("k", LEADER, (LEADER, OTHER))], self.cohorts)

    def test_the_bridges_own_family_sells_without_a_cohort(self):
        self.movement(self.own_key)
        self.assertEqual([None], self.cohorts)

    def test_a_fight_or_a_death_ends_it_at_once(self):
        for change in ({"in_combat": True}, {"health": 0}):
            with self.subTest(change):
                self.setUp()
                vars(self).update(change)
                self.assertEqual([jm.DROP_ERRAND], self.movement())

    def test_a_raid_order_is_never_held(self):
        self.job = "raid:moltencore"
        self.assertEqual([], self.movement())

    def test_nothing_is_kept_away_from_a_counter_or_with_room(self):
        for change in (
            {"at_counter": False},
            {"free": {LEADER: 20, OTHER: 0}},
            {"free": {LEADER: None, OTHER: 0}},
            {"claimant": "gather", "aim": "at:0:1,2,3"},
            {"claimant": "economy", "aim": "at:0:1,2,3"},
        ):
            with self.subTest(change):
                self.setUp()
                vars(self).update(change)
                self.assertEqual([jm.DROP_ERRAND], self.movement())

    def test_a_hearthstone_is_not_held_back(self):
        self.chosen = jm.HEARTH_LEADER
        self.assertEqual([jm.HEARTH_LEADER], self.movement())

    def test_a_failed_read_or_sale_leaves_todays_rule(self):
        self.read_fails = True
        self.assertEqual([jm.DROP_ERRAND], self.movement())
        self.setUp()
        self.sale_fails = True
        self.assertEqual(["sale", jm.DROP_ERRAND], self.movement())


if __name__ == "__main__":
    unittest.main()
