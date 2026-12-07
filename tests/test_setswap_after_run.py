"""After a run, a set swap is undone: the taken-off piece goes back on and
the situational piece goes back to the member's bank route.

wow-overseer#3834: a set swap leaves the swapped-out original piece in the
bags and keeps the situational piece on, adding bag pressure for families
already at zero free bag slots. `after_run` names the commands that put the
run's swaps back the way they were.
"""

import unittest

import setswap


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


if __name__ == "__main__":
    unittest.main()
