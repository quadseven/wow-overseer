"""After a run, undo its set swap: put the original piece back on and bank
the situational piece the run wore (#3834).

The fetch half (#2276, #3144) withdrew a banked situational upgrade for a real
tank or healer but recorded nothing, so after the run the original stayed in
the bags and the situational piece stayed on. `setswap.swap_plan` now records
the worn piece each fetched piece displaces, and `setswap.after_run` names the
commands that restore the outfit.
"""

import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import
from test_equip_score import member, piece


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


bridge = _import_bridge()
import setswap  # noqa: E402  bridge already loaded it under the stubs


def healer():
    return member("Mender", 2, 60, talents="20473", skills="415")


class TheSwapPlanRecordsWhatItDisplaces(unittest.TestCase):
    def setUp(self):
        self.worn = piece(
            "Worn Robe",
            20,
            holder="Mender",
            slot=4,
            guid=11,
            entry=111,
            stats=((45, 5),),
        )
        self.banked = piece(
            "Healing Robe",
            20,
            holder="Mender",
            guid=22,
            entry=222,
            stats=((45, 60), (5, 20)),
        )

    def test_a_fetched_chest_records_the_worn_chest_it_displaces(self):
        plan = setswap.swap_plan([healer()], [self.worn], [self.banked], ["Mender"])
        self.assertEqual({22: "Mender"}, plan.routes)
        self.assertEqual(
            [setswap.Swap("Mender", off_entry=111, off_guid=11, on_guid=22)],
            list(plan.swaps),
        )

    def test_an_empty_slot_takes_the_piece_without_a_swap_fact(self):
        plan = setswap.swap_plan([healer()], [], [self.banked], ["Mender"])
        self.assertEqual({22: "Mender"}, plan.routes)
        self.assertEqual((), plan.swaps)

    def test_bank_routes_is_still_the_route_map(self):
        self.assertEqual(
            {22: "Mender"},
            setswap.bank_routes([healer()], [self.worn], [self.banked], ["Mender"]),
        )


class TheRestoreCommands(unittest.TestCase):
    def test_re_equips_the_original_then_banks_the_situational(self):
        swaps = [setswap.Swap("Mender", off_entry=111, off_guid=11, on_guid=22)]
        self.assertEqual(
            [
                ("Mender", "e Hitem:111:0"),
                ("Mender", "deposit guid:22"),
            ],
            list(setswap.after_run(swaps)),
        )

    def test_no_recorded_swap_restores_nothing(self):
        self.assertEqual((), setswap.after_run([]))

    def test_two_worn_pieces_replaced_by_one_situational_bank_it_once(self):
        swaps = [
            setswap.Swap("Mender", off_entry=111, off_guid=11, on_guid=22),
            setswap.Swap("Mender", off_entry=112, off_guid=12, on_guid=22),
        ]
        self.assertEqual(
            [
                ("Mender", "e Hitem:111:0"),
                ("Mender", "deposit guid:22"),
                ("Mender", "e Hitem:112:0"),
            ],
            list(setswap.after_run(swaps)),
        )


class _Cursor:
    def __init__(self, owner):
        self.owner = owner
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.owner.statements.append((sql, tuple(params)))
        if sql.lstrip().startswith("SELECT"):
            self._rows = list(self.owner.select_rows)
        else:
            self._rows = []

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _Conn:
    def __init__(self, owner):
        self.owner = owner

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return _Cursor(self.owner)


class TheBridgeRestoresAtRunEnd(unittest.TestCase):
    def setUp(self):
        self.statements = []
        self.select_rows = []
        patcher = mock.patch.object(bridge, "_connect", side_effect=lambda: _Conn(self))
        self.addCleanup(patcher.stop)
        patcher.start()

    def test_restore_writes_both_rows_and_marks_the_swap_restored(self):
        self.select_rows = [
            dict(id=7, member="Mender", off_entry=111, off_guid=11, on_guid=22)
        ]
        written = bridge._restore_set_swaps(["Mender"])
        self.assertEqual(2, written)
        inserts = [
            params
            for sql, params in self.statements
            if sql.lstrip().startswith("INSERT INTO overseer_command")
        ]
        self.assertEqual(
            [
                ("Mender", "e Hitem:111:0", "bot", "overseer:setswap"),
                ("Mender", "deposit guid:22", "bank", "overseer:setswap"),
            ],
            inserts,
        )
        updates = [
            (sql, params)
            for sql, params in self.statements
            if "UPDATE overseer_set_swap" in sql
        ]
        self.assertEqual(1, len(updates))
        self.assertEqual((7,), updates[0][1])

    def test_no_swapped_rows_writes_nothing(self):
        self.assertEqual(0, bridge._restore_set_swaps(["Mender"]))
        self.assertFalse(
            [
                sql
                for sql, _params in self.statements
                if sql.lstrip().startswith("INSERT")
            ]
        )


class TheSaleGuardSeesTheRecordedSwap(unittest.TestCase):
    def setUp(self):
        self.statements = []
        self.select_rows = [dict(member="Mender", off_guid=11)]
        patcher = mock.patch.object(bridge, "_connect", side_effect=lambda: _Conn(self))
        self.addCleanup(patcher.stop)
        patcher.start()

    def test_the_worn_piece_is_named_for_the_existing_sale_guard(self):
        self.assertEqual(
            {"Mender": frozenset({11})}, bridge._fetch_swapped_out(["Mender"])
        )


if __name__ == "__main__":
    unittest.main()
