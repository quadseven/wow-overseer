"""After a run, a set swap is undone: the taken-off piece goes back on and
the situational piece goes back to the member's bank route.

wow-overseer#3834: a set swap leaves the swapped-out original piece in the
bags and keeps the situational piece on, adding bag pressure for families
already at zero free bag slots. `after_run` names the commands that put the
run's swaps back the way they were.

`bridge._post_run_setswap` matches each swapped-out piece to its worn
situational replacement by item entry, then queues the re-equip and bank
deposit.
"""

import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


bridge = _import_bridge()
import guildjobs  # noqa: E402  bridge already loaded it under the stubs
import setswap  # noqa: E402  bridge already loaded it under the stubs


class SetSwapUndoneAfterRun(unittest.TestCase):
    def test_re_equips_the_taken_off_piece_and_banks_the_situational_one(self):
        swaps = [setswap.Swap(member="Mender", off=11, on=22)]
        self.assertEqual(
            [
                ("Mender", "e Hitem:11:0"),
                ("Mender", "deposit guid:22"),
            ],
            list(setswap.after_run(swaps)),
        )

    def test_keeps_each_member_swaps_together_in_member_order(self):
        swaps = [
            setswap.Swap(member="Mender", off=11, on=22),
            setswap.Swap(member="Tank", off=33, on=44),
        ]
        self.assertEqual(
            [
                ("Mender", "e Hitem:11:0"),
                ("Mender", "deposit guid:22"),
                ("Tank", "e Hitem:33:0"),
                ("Tank", "deposit guid:44"),
            ],
            list(setswap.after_run(swaps)),
        )

    def test_no_swaps_is_no_moves(self):
        self.assertEqual((), setswap.after_run([]))


class BridgePostRunSetSwap(unittest.TestCase):
    """bridge._post_run_setswap: match each swapped-out piece to its worn
    situational replacement by entry, then re-equip and bank."""

    def setUp(self):
        self.cursor_rows = []
        self.connect_patcher = mock.patch.object(bridge, "_connect")
        self.mock_connect = self.connect_patcher.start()
        self.equipped_patcher = mock.patch.object(bridge, "_setswap_equipped")
        self.mock_equipped = self.equipped_patcher.start()
        self.addCleanup(self.connect_patcher.stop)
        self.addCleanup(self.equipped_patcher.stop)

    def _install_conn(self):
        rows = self.cursor_rows

        class _Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=()):
                rows.append((sql, params))

        class _Conn:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def cursor(self):
                return _Cursor()

        self.mock_connect.side_effect = lambda: _Conn()

    def _member(self, name, carried=None, swapped_out=None):
        return guildjobs.Member(
            name=name,
            guild="The Guild",
            role="Member",
            carried=carried or (),
            swapped_out=frozenset(swapped_out or ()),
        )

    def _insert_params(self):
        return [
            params
            for sql, params in self.cursor_rows
            if sql.startswith("INSERT INTO overseer_command")
        ]

    def test_re_equips_original_and_banks_situational(self):
        # Criterion 1: a run swapped off a chest (guid 10, entry 50) and put
        # on a situational chest (guid 20, entry 50 - same entry, different
        # instance). After the run the bridge re-equips the original and banks
        # the situational one.
        self._install_conn()
        member = self._member(
            "Mender",
            carried=(
                guildjobs.Carried(
                    guid=10,
                    entry=50,
                    name="Old Chest",
                    item_class=4,
                    subclass=3,
                    quality=1,
                    sell_price=0,
                    item_level=10,
                    required_level=5,
                    inventory_type=5,
                ),
            ),
            swapped_out={10},
        )
        # Equipped: situational chest, same entry 50, guid 20
        self.mock_equipped.return_value = {"Mender": [(20, 50, 3)]}
        bridge._post_run_setswap([member])
        self.assertEqual(
            [
                ("Mender", "e Hitem:50:0", "bot", "overseer:setswap"),
                ("Mender", "deposit guid:20", "bank", "overseer:setswap"),
            ],
            self._insert_params(),
        )

    def test_banks_the_situational_piece_not_a_random_equipped_item(self):
        # The member has a chest (entry 40) and ring (entry 30) equipped.
        # Only the ring was swapped out. Entry-based matching banks the ring
        # (guid 2), not the chest (guid 1), which the old position-based code
        # would have wrongly sent to the bank.
        self._install_conn()
        member = self._member(
            "Mender",
            carried=(
                guildjobs.Carried(
                    guid=10,
                    entry=30,
                    name="Old Ring",
                    item_class=4,
                    subclass=3,
                    quality=1,
                    sell_price=0,
                    item_level=10,
                    required_level=5,
                    inventory_type=11,
                ),
            ),
            swapped_out={10},
        )
        # Equipped: chest (guid 1, entry 40) sorts before ring (guid 2, entry 30)
        self.mock_equipped.return_value = {"Mender": [(1, 40, 3), (2, 30, 11)]}
        bridge._post_run_setswap([member])
        self.assertEqual(
            [
                ("Mender", "e Hitem:30:0", "bot", "overseer:setswap"),
                ("Mender", "deposit guid:2", "bank", "overseer:setswap"),
            ],
            self._insert_params(),
        )

    def test_no_swapped_out_nothing_restored(self):
        # Criterion 2: with no recorded swap, nothing is restored.
        self._install_conn()
        member = self._member("Mender", swapped_out=set())
        self.mock_equipped.return_value = {"Mender": [(20, 55, 3)]}
        bridge._post_run_setswap([member])
        self.assertEqual([], self._insert_params())

    def test_swapped_out_not_in_carried_nothing_restored(self):
        # A swapped-out guid not in the carried bags has no entry to match,
        # so nothing is restored for it.
        self._install_conn()
        member = self._member("Mender", swapped_out={99})
        self.mock_equipped.return_value = {"Mender": [(20, 55, 3)]}
        bridge._post_run_setswap([member])
        self.assertEqual([], self._insert_params())


if __name__ == "__main__":
    unittest.main()
