"""The admission decision drops a stuck member no vendor trip can free (#3731).

Read live on the dev realm 2026-12-12, after the 12:10 ship of #4231: 16 lines
of "queue: Zug's family: withheld: Zork, Zrog at the bag floor and no town pass
has made room (Zork carries nothing a vendor will buy: 78 stack(s) kept ...;
Zrog carries nothing a vendor will buy: 68 stack(s) kept ...)" from 12:25:23 on.
#4231 taught `bridge._drive_dungeon` to let a stuck hold go past such a member;
`campaignqueue.decide_admission`, the pure decision the bridge shadows beside
it, still held. Pinned here: the stuck gate reads the members no vendor can
relieve from its Facts, drops them, and still holds for any other member.
"""

import ast
import pathlib
import unittest

import bag_pressure
import campaignqueue as cq

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)

NOW = 10000.0
# Zug's family at 12:25:23: Zork and Zrog at the floor, the rest with room.
ZUG = ("Zug", "Oz", "Uzza", "Zork", "Zrog")
ZUG_FREE = {"Zug": 12, "Oz": 12, "Uzza": 11, "Zork": 0, "Zrog": 2}


def stuck(*held):
    """A hold released for want of any gain, naming `held`."""
    return bag_pressure.BagHoldProgress(
        best=tuple(sorted(held)),
        since=NOW - bag_pressure.BAG_HOLD_STUCK_SECONDS - 1,
        seen=NOW - 1,
        released=True,
    )


def decide(free, hold, cannot=frozenset(), **kw):
    facts = cq.Facts(free_slots=free, hold=hold, cannot_relieve=cannot, **kw)
    return cq.decide_admission(ZUG, "sm", facts, NOW)


class StuckGate(unittest.TestCase):
    def test_zug_goes_in_past_zork_and_zrog_no_vendor_can_free(self):
        verdict = decide(
            ZUG_FREE, stuck(("Zork", 0), ("Zrog", 2)), frozenset({"Zork", "Zrog"})
        )
        self.assertEqual(verdict, cq.Admit())

    def test_zug_is_still_held_for_zrog_when_only_zork_is_unfreeable(self):
        verdict = decide(ZUG_FREE, stuck(("Zork", 0), ("Zrog", 2)), frozenset({"Zork"}))
        self.assertEqual(verdict.gate, cq.GATE_BAG_STUCK)
        self.assertIn("Zrog at the bag floor", verdict.reason)
        self.assertNotIn("Zork", verdict.reason)

    def test_an_unread_member_still_holds(self):
        # Neither member was read by the vendor pass (left behind with the
        # leader away): nothing says no vendor can free them, so they hold.
        verdict = decide(ZUG_FREE, stuck(("Zork", 0), ("Zrog", 2)))
        self.assertEqual(verdict.gate, cq.GATE_BAG_STUCK)
        self.assertIn("Zork, Zrog at the bag floor", verdict.reason)

    def test_a_hold_still_making_room_is_not_dropped(self):
        # Not yet stuck: the member a vendor cannot free is not dropped, and
        # the near-full gate still speaks for it, as in the bridge.
        making_room = bag_pressure.BagHoldProgress(
            best=(("Zork", 0),), since=NOW - 60, seen=NOW - 1, released=False
        )
        verdict = decide(ZUG_FREE, making_room, frozenset({"Zork"}))
        self.assertEqual(verdict.gate, cq.GATE_BAG_FULL)

    def test_cannot_relieve_defaults_to_nobody(self):
        self.assertEqual(cq.Facts().cannot_relieve, frozenset())


class TheBridgePassesTheSet(unittest.TestCase):
    def test_admission_facts_reads_vendor_cannot_relieve(self):
        node = next(
            n
            for n in ast.walk(ast.parse(BRIDGE))
            if isinstance(n, ast.FunctionDef) and n.name == "_admission_facts"
        )
        body = ast.get_source_segment(BRIDGE, node)
        self.assertIn('globals().get("_vendor_cannot_relieve")', body)
        self.assertIn("cannot_relieve=", body)


if __name__ == "__main__":
    unittest.main()
