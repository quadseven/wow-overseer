"""The quester pass runs the item plan's disenchant and auction steps (#3650).

Questers belong to no family, so the family economy pass never carried out
the plan's DISENCHANT or AUCTION rows for their uncommon and rare stacks:
18 questers sat at 0 free bag slots (#1813, #1962) while the loot policy
forbade vendoring those stacks. The quester pass now calls the same
executors the family pass calls, with the questers as one pseudo-family
(the first full-bagged quester leads), and every switch still gates inside
the executors themselves.
"""

from __future__ import annotations

import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import guildjobs  # noqa: E402
import itemplan  # noqa: E402
import itemplan_shadow as shadow  # noqa: E402
from test_itemplan_shadow import import_bridge  # noqa: E402

ENCHANTING = 333


def bracers():
    """An unbound uncommon plate stack no open quest names."""
    return guildjobs.Carried(
        guid=22,
        entry=500,
        count=1,
        item_class=4,
        subclass=4,
        quality=2,
        sell_price=100,
        name="Plate Bracers",
        item_level=30,
        required_level=30,
        bound=False,
        quest_needed=False,
    )


def quest_widget():
    """A quest-class stack an open quest still needs: the plan must keep it."""
    return guildjobs.Carried(
        guid=23,
        entry=501,
        count=1,
        item_class=12,
        subclass=0,
        quality=2,
        sell_price=100,
        name="Quest Widget",
        item_level=30,
        required_level=30,
        bound=False,
        quest_needed=True,
    )


def mirra(**kw):
    base = dict(name="Mirra", class_id=2, level=60, free_slots=0)
    base.update(kw)
    return SimpleNamespace(**base)


def templates():
    plate = dict(
        item_class=4,
        subclass=4,
        bonding=0,
        inventory_type=9,
        item_level=30,
        req_level=30,
        required_skill_rank=0,
        container_slots=0,
        fire_res=0,
        stats={},
        disenchant_id=7,
        disenchant_skill=25,
    )
    quest = dict(plate, item_class=12, subclass=0)
    return {500: dict(plate), 501: quest}


def extras():
    return shadow.Extras(
        open_quest_items={"Mirra": frozenset({501})},
        templates=templates(),
        instance_soulbound={22: False, 23: False},
        family_skills={"Mirra": ((ENCHANTING, 300, 300),)},
        fire_gear=frozenset(),
    )


class TheQuesterItemplanFacts(unittest.TestCase):
    def test_carried_stacks_become_plan_rows_in_the_family_shape(self):
        bridge = import_bridge()
        rows, gear_rows = bridge._quester_itemplan_rows(
            ["Mirra"], {"Mirra": (bracers(), quest_widget())}
        )
        self.assertEqual([22, 23], [r["item_guid"] for r in rows])
        self.assertEqual("Mirra", rows[0]["holder"])
        self.assertEqual(500, rows[0]["entry"])
        self.assertFalse(rows[0]["quest_item"])
        self.assertTrue(rows[1]["quest_item"])
        self.assertEqual([22, 23], [g["item_guid"] for g in gear_rows])
        self.assertEqual(0, gear_rows[0]["bonding"])

    def test_the_plan_breaks_down_the_uncommon_and_keeps_the_quest_stack(self):
        bridge = import_bridge()
        rows, gear_rows = bridge._quester_itemplan_rows(
            ["Mirra"], {"Mirra": (bracers(), quest_widget())}
        )
        report = shadow.shadow(
            ["Mirra"],
            "Mirra",
            rows,
            {"Mirra": 0},
            gear_rows=gear_rows,
            worn_rows=[{"name": "Mirra", "class_id": 2, "level": 60}],
            extras=extras(),
        )
        # A decision's key names its entry third (holder, loc, entry, index).
        routes = {d.key[2]: d.route for d in report.plan.decisions}
        self.assertEqual(itemplan.DISENCHANT, routes[500], routes)
        self.assertEqual(itemplan.KEEP_CARRY, routes[501], routes)


class TheQuesterPassCallsTheItemplan(unittest.IsolatedAsyncioTestCase):
    async def test_the_pass_calls_disenchant_auction_and_give_for_full_questers(self):
        bridge = import_bridge()
        fake = SimpleNamespace(
            _itemplan_give=mock.AsyncMock(),
            _itemplan_disenchant=mock.AsyncMock(),
            _itemplan_auction=mock.AsyncMock(),
        )
        fake._quester_itemplan = lambda *a: bridge.Bridge._quester_itemplan(fake, *a)
        carried = {"Mirra": (bracers(), quest_widget())}
        await fake._quester_itemplan(["Mirra"], carried, [mirra()])
        for executor in (
            fake._itemplan_disenchant,
            fake._itemplan_auction,
            fake._itemplan_give,
        ):
            executor.assert_awaited_once()
            args = executor.await_args.args
            self.assertEqual(["Mirra"], args[0])
            # The pseudo-family's leader is the first full-bagged quester,
            # the way the family pass calls the steps with names, leader.
            self.assertEqual("Mirra", args[1])
            self.assertEqual([22, 23], [r["item_guid"] for r in args[2]])
            self.assertEqual({"Mirra": 0}, args[3])

    async def test_switches_off_write_nothing_and_read_nothing(self):
        bridge = import_bridge()
        fake = SimpleNamespace()
        fake._itemplan_disenchant = lambda *a: bridge.Bridge._itemplan_disenchant(
            fake, *a
        )
        carried = {"Mirra": (bracers(),)}
        with (
            mock.patch.object(
                bridge.itemplan_disenchant, "enabled", return_value=False
            ),
            mock.patch.object(
                bridge,
                "_itemplan_reads",
                side_effect=AssertionError("read while the switch is off"),
            ),
        ):
            await bridge.Bridge._quester_itemplan(fake, ["Mirra"], carried, [mirra()])


class ThePassItselfReachesTheItemplan(unittest.TestCase):
    def test_a_full_bagged_quester_reaches_the_itemplan_from_the_pass(self):
        """The gate in `_quester_once` itself (#3650 review): a pass over a
        quester with no free bag slots calls `_quester_itemplan` with that
        quester, so removing the call or the full-bags selection fails here
        even though the helper's own tests stay green."""
        from test_questers_bridge import Pass, bridge, quester

        run = Pass([quester(free_slots=0)])
        run.self._quester_itemplan = mock.AsyncMock()
        carried = {"Mirra": (bracers(),)}
        with (
            mock.patch.object(
                bridge,
                "_fetch_quester_bags",
                return_value=(carried, {}, ()),
            ),
            mock.patch.object(bridge, "_KEEP", SimpleNamespace(now=lambda: set())),
        ):
            run.run(now=100.0)
        run.self._quester_itemplan.assert_awaited_once()
        args = run.self._quester_itemplan.await_args.args
        self.assertEqual(["Mirra"], args[0])
        self.assertEqual(carried, args[1])


if __name__ == "__main__":
    unittest.main()
