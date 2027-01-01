"""The food vendor reads take healers first: raid seats, then the others.

A healer without drink holds up every pull of its group. In turn with every
hungry member of both guilds it waited hours for the read that lets it buy.
Healers take at most half the reads a pass and take turns among themselves,
so the rotation over everybody else never stops.
"""

from __future__ import annotations

import unittest

import guildjobs

LIMIT = 12


def member(name, class_id=8, tree="Frost", role="melee"):
    return guildjobs.Member(
        name=name, guild="g", role=role, class_id=class_id, tree=tree, level=60
    )


def raid_healer(name):
    return member(name, 5, "Holy", guildjobs.RAIDER)


def healer(name):
    return member(name, 7, "Restoration")


OTHERS = [member("o%02d" % n) for n in range(40)]


def reads(members, looped=(), offset=0):
    return guildjobs.supply_reads(
        [m.name for m in members],
        set(looped),
        offset,
        LIMIT,
        healers=guildjobs.supply_healers(members),
    )


class HealersReadFirst(unittest.TestCase):
    def test_healers_are_named_raid_seats_first(self):
        raid_damage = member("dps", role=guildjobs.RAIDER)
        self.assertEqual(
            guildjobs.supply_healers(
                [healer("h"), raid_damage, raid_healer("r"), OTHERS[0]]
            ),
            (("r",), ("h",), ()),
        )

    def test_a_raid_healer_at_the_end_of_the_list_is_read_at_once(self):
        chosen, _ = reads(OTHERS + [healer("h"), raid_healer("r")])
        self.assertEqual(chosen[:2], ["r", "h"])
        self.assertEqual(len(chosen), LIMIT)

    def test_healers_take_at_most_half_and_raid_seats_go_before_others(self):
        many = [healer("h%d" % n) for n in range(9)]
        seats = [raid_healer("r%d" % n) for n in range(4)]
        chosen, _ = reads(OTHERS + many + seats)
        self.assertEqual(set(chosen[:4]), {m.name for m in seats})
        self.assertEqual(sum(n[0] in "rh" for n in chosen[: LIMIT // 2]), 6)
        self.assertGreaterEqual(sum(n[0] == "o" for n in chosen), LIMIT // 2)

    def test_everybody_is_read_in_the_end(self):
        members = (
            OTHERS
            + [raid_healer("r%d" % n) for n in range(9)]
            + [healer("h%d" % n) for n in range(9)]
        )
        seen, offset = set(), 0
        for _ in range(40):
            chosen, offset = reads(members, offset=offset)
            self.assertEqual(len(chosen), len(set(chosen)))
            seen |= set(chosen)
        self.assertEqual(seen, {m.name for m in members})

    def test_a_death_loop_still_goes_before_a_healer(self):
        chosen, _ = reads(OTHERS + [raid_healer("r")], looped=["o39"])
        self.assertEqual(chosen[:2], ["o39", "r"])

    def test_without_healers_the_reads_are_the_rotation(self):
        names = [m.name for m in OTHERS]
        self.assertEqual(
            guildjobs.supply_reads(names, set(), 5, LIMIT),
            guildjobs.rotate_reads(names, 5, LIMIT),
        )


if __name__ == "__main__":
    unittest.main()
