"""Natural armor acquisition must lead to a piece the gear drive will wear."""

import ast
import asyncio
import copy
import pathlib
import unittest
from types import SimpleNamespace

import equipscore
import gearup
import levelroute
import towntrip


BRIDGE = pathlib.Path(__file__).resolve().parents[1] / "bridge.py"


def chest(subclass, stat_type, stat_value, **extra):
    return {
        "entry": 81001 + subclass,
        "class": 4,
        "subclass": subclass,
        "InventoryType": 5,
        "item_class": 4,
        "item_subclass": subclass,
        "inventory_type": 5,
        "ItemLevel": 42,
        "item_level": 42,
        "RequiredLevel": 40,
        "AllowableClass": 0,
        "Quality": 2,
        "armor": 100,
        "stat_type1": stat_type,
        "stat_value1": stat_value,
        **extra,
    }


class ArmorTypeAcquire(unittest.TestCase):
    def setUp(self):
        self.worn = chest(1, 5, 8, equipment_slot=4)
        self.wearer = equipscore.Wearer(
            "Shaman",
            7,
            45,
            spec="shaman-elemental",
            role="caster",
            skills=frozenset({413}),
        )
        self.character = {
            "class": "shaman",
            "level": 45,
            "purse": 100000,
            "wearer": self.wearer,
            "equipped": {"chest": self.worn, "mainhand": 40},
        }

    def test_reachable_int_mail_chest_is_bought_then_worn_by_drive(self):
        offer = chest(3, 5, 12, buyout=1000, vendor=9001, vendor_name="Armorer")
        offer.update(map_id=1, yards=25)
        trip = gearup.vendor_trip({"Shaman": self.character}, [offer], map_id=1)
        self.assertEqual(9001, trip.vendor)
        buys = gearup.plan_vendor_buys({"Shaman": self.character}, {"Shaman": [offer]})
        self.assertEqual(1, len(buys))
        self.assertEqual("chest", buys[0].slot)
        self.assertEqual(offer["entry"], buys[0].entry)
        self.assertEqual("entry:81004 count:1 max:1000", gearup.vendor_command(buys[0]))
        verdict, _ = equipscore.drive_verdict(offer, self.wearer, [self.worn])
        self.assertEqual(equipscore.DRIVE_WEAR, verdict)

    def test_unusable_stats_produce_no_acquisition_step(self):
        offer = chest(3, 4, 20, buyout=1000, vendor=9001, vendor_name="Armorer")
        offer.update(map_id=1, yards=25)
        self.assertEqual(
            (), gearup.plan_vendor_buys({"Shaman": self.character}, {"Shaman": [offer]})
        )
        self.assertEqual(
            0, gearup.vendor_trip({"Shaman": self.character}, [offer], map_id=1).vendor
        )
        self.assertEqual(
            (), gearup.plan_buys({"Shaman": self.character}, [dict(offer, id=460)])
        )

    def test_affordable_auction_listing_is_selected_once(self):
        listing = chest(3, 5, 12, id=451, buyout=1200)
        buys = gearup.plan_buys({"Shaman": self.character}, [listing])
        self.assertEqual([(451, "chest")], [(b.listing_id, b.slot) for b in buys])
        listing["buyout"] = 30000
        self.assertEqual((), gearup.plan_buys({"Shaman": self.character}, [listing]))

    def test_intermediate_armor_does_not_replace_the_own_type_target(self):
        leather = chest(2, 5, 20, id=462, buyout=1000)
        self.assertEqual((), gearup.plan_buys({"Shaman": self.character}, [leather]))

    def test_vendor_on_another_map_is_not_a_trip(self):
        offer = chest(3, 5, 12, buyout=1000, vendor=9001, vendor_name="Armorer")
        offer.update(map_id=2, yards=25)
        self.assertEqual(
            0, gearup.vendor_trip({"Shaman": self.character}, [offer], map_id=1).vendor
        )

    def test_held_quest_with_fixed_mail_reward_is_aimed_normally(self):
        reward = chest(3, 5, 12, quest=2401)
        held = {"Shaman": frozenset({2401, 2402})}
        preferred = gearup.reward_quests({"Shaman": self.character}, [reward], held)
        self.assertEqual(frozenset({2401}), preferred)
        facts = levelroute.Facts(
            family="Test",
            members=({"name": "Shaman", "level": 45},),
            quests=(
                {"quest": 2401, "zone": 5, "level": 44},
                {"quest": 2402, "zone": 5, "level": 42},
            ),
            held=held,
        )
        self.assertEqual(
            (2401, ("Shaman",)), levelroute.zone_aim(facts, 5, preferred=preferred)
        )
        bad = chest(3, 4, 20, quest=2401)
        self.assertEqual(
            frozenset(), gearup.reward_quests({"Shaman": self.character}, [bad], held)
        )

    def test_vendor_drive_queues_a_normal_buy_and_marks_the_equip_slot(self):
        method = next(
            node
            for node in ast.walk(ast.parse(BRIDGE.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "_gearup_vendor_once"
        )
        offer = chest(3, 5, 12, buyout=1000)
        written = []
        namespace = {
            "asyncio": asyncio,
            "gearup": gearup,
            "towntrip": towntrip,
            "GIVE_RETRY_MINUTES": 30,
            "log": SimpleNamespace(info=lambda *args: None),
            "_fetch_town": lambda name: SimpleNamespace(
                vendor=9001, stocks={offer["entry"]}
            ),
            "_fetch_gear_offers": lambda entries: [offer],
            "_recent_town_keys": lambda minutes: set(),
            "_insert_town_errand": lambda errand: written.append(errand) or 1,
        }
        exec(
            compile(ast.Module(body=[method], type_ignores=[]), str(BRIDGE), "exec"),
            namespace,
        )
        facts = {"Shaman": copy.deepcopy(self.character)}
        rows = asyncio.run(namespace["_gearup_vendor_once"](object(), facts))
        self.assertEqual(
            [("Shaman", "chest", 1)], [(r.character, r.slot, r.row_id) for r in rows]
        )
        self.assertEqual(towntrip.BUY_KIND, written[0].kind)
        self.assertEqual("entry:81004 count:1 max:1000", written[0].command)
        self.assertEqual(42, facts["Shaman"]["equipped"]["chest"])

    def test_reward_query_surfaces_bad_columns_but_allows_missing_table(self):
        method = next(
            node
            for node in ast.walk(ast.parse(BRIDGE.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name == "_fetch_gear_reward_quests"
        )

        class QueryError(Exception):
            pass

        class Cursor:
            def __init__(self, error_code):
                self.error_code = error_code

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def cursor(self):
                return self

            def execute(self, *_args):
                raise QueryError(self.error_code, "query error")

        namespace = {
            "pymysql": SimpleNamespace(err=SimpleNamespace(MySQLError=QueryError)),
            "_GEAR_ACQUIRE_STATS": "it.stat_type1, it.stat_value1",
            "_connect": lambda: Cursor(1146),
        }
        exec(
            compile(ast.Module(body=[method], type_ignores=[]), str(BRIDGE), "exec"),
            namespace,
        )
        self.assertEqual([], namespace["_fetch_gear_reward_quests"]([2401]))
        namespace["_connect"] = lambda: Cursor(1054)
        with self.assertRaises(QueryError):
            namespace["_fetch_gear_reward_quests"]([2401])


if __name__ == "__main__":
    unittest.main()
