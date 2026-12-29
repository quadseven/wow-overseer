"""No writer lets go of a piece an outfit hold must find again (#4750).

Each writer of the bridge that sells, disenchants, mails, gives, trades,
auctions, destroys or banks a piece is called with the former helmet of a held
seat, and with a free piece beside it, so a writer that refuses everything
fails too.
"""

import types
import unittest
from unittest import mock

import bag_pressure
from test_fireoutfit_pass import OutfitCase
from test_guildsocial_bridge import bridge

HELD, FORMER, FREE = 11, 91, 77


def row(kind, command):
    return types.SimpleNamespace(kind=kind, command=command, source="t", target_arg="")


def handed(guid, command="guid:%d count:1", **fields):
    return types.SimpleNamespace(
        **{"verb": "give", **fields},
        holder="Testbear",
        giver="Testbear",
        character="Testbear",
        taker="Mendy",
        receiver="Mendy",
        to="Mendy",
        kind="give",
        gain=1,
        item="a helmet",
        name="a helmet",
        item_guid=guid,
        guid=guid,
        entry=guid,
        count=1,
        command=command % guid,
        post_command="send item:%d subject:gear" % guid,
    )


def candidate(guid):
    return mock.Mock(
        spec=bag_pressure.SellCandidate,
        holder="Testbear",
        item_guid=guid,
        entry=guid,
        count=1,
    )


WRITERS = {
    "sell": lambda g: bridge._insert_sell(candidate(g)),
    "destroy": lambda g: bridge._insert_destroy(candidate(g)),
    "give": lambda g: bridge._insert_give(handed(g)),
    "gift": lambda g: bridge._insert_guild_gift(handed(g)),
    "letter": lambda g: bridge._insert_guild_gift(handed(g), "mail"),
    "hand-off": lambda g: bridge._insert_gear_handoff(handed(g)),
    "bag": lambda g: bridge._insert_bag_give(handed(g), "guid:%d count:1" % g),
    "route": lambda g: bridge._insert_route(handed(g, verb="trade")),
    "auction": lambda g: bridge._insert_auction("Testbear", "list guid:%d" % g),
    "guild bank": lambda g: bridge._insert_guild(
        "Testbear", "bank deposit-item guid:%d tab:0" % g, "t"
    ),
    "own bank": lambda g: bridge._insert_bank(handed(g), "deposit guid:%d" % g),
    "lockbox": lambda g: bridge._insert_lockbox_row(
        "Testbear", "guid:%d count:1" % g, "give", "Mendy"
    ),
    **{
        "corps " + kind: lambda g, kind=kind, text=text: bridge._insert_corps_row(
            "Testbear", row(kind, text % g)
        )
        for kind, text in (
            ("sell", "guid:%d"),
            ("mail", "send item:%d subject:x"),
            ("bank", "deposit guid:%d"),
            ("disenchant", "guid:%d count:1"),
        )
    },
    **{
        "crafter " + kind: lambda g, kind=kind, text=text: bridge._insert_crafter_row(
            "Testbear", text % g, kind, "t"
        )
        for kind, text in (
            ("bank", "deposit guid:%d"),
            ("disenchant", "guid:%d count:1"),
        )
    },
}


class NoWriterLetsAHeldPieceGo(OutfitCase):
    def setUp(self):
        super().setUp()
        self.hold()
        self.patch(
            _epic_blocks=lambda *a, **k: False,
            _loot_policy_blocks=lambda *a, **k: (None, True),
            _quest_log_holds=lambda *a: False,
            _held_as_follower=lambda *a: False,
            _insert_give_once=self.give_once,
        )

    def give_once(self, *args, **kwargs):
        self.db.execute("INSERT INTO overseer_command (command) VALUES ('given')")
        return 1

    def written(self, writer, guid):
        self.db.execute("DELETE FROM overseer_command")
        writer(guid)
        return len(self.orders())

    def test_each_writer(self):
        for name, writer in WRITERS.items():
            with self.subTest(writer=name):
                self.assertEqual(0, self.written(writer, FORMER))
                self.assertEqual(0, self.written(writer, HELD))
                self.assertEqual(1, self.written(writer, FREE))

    def test_a_named_disenchant(self):
        self.patch(
            _disenchant_facts=lambda guid: {},
            _family_enchanters=lambda name: {name: 300},
        )
        with mock.patch.object(
            bridge.bag_pressure,
            "disenchant_route",
            lambda name, *a: (bag_pressure.DISENCHANT, name),
        ):
            for guid, rows in ((FORMER, 0), (FREE, 1)):
                with self.subTest(guid=guid):
                    self.assertEqual(
                        rows,
                        self.written(
                            lambda g: bridge._write_arrived_disenchant("Testbear", g),
                            guid,
                        ),
                    )
                    self.assertEqual(
                        rows,
                        self.written(
                            lambda g: bridge._carry_out_itemplan_disenchant(
                                [handed(g)]
                            ),
                            guid,
                        ),
                    )

    def test_an_operators_reservation_still_goes_to_its_own_bank(self):
        self.db.execute("INSERT INTO overseer_keep VALUES ('Testbear', 0, ?)", (FREE,))
        self.assertTrue(bridge._KEEP.blocks("Testbear", "guid:%d" % FREE))
        self.assertEqual(1, self.written(WRITERS["own bank"], FREE))


class FromTheOrderToTheHold(OutfitCase):
    def test_what_is_worn_is_kept_as_soon_as_the_order_is_written(self):
        # The list was read just before the order, and is a minute old at most.
        self.assertFalse(bridge._KEEP.blocks("Testbear", "guid:%d" % FORMER))
        self.assertFalse(bridge._OUTFIT_KEEP.blocks("Testbear", "guid:%d" % FORMER))
        bridge._fire_outfit_once()
        for guid in (HELD, FORMER):
            with self.subTest(guid=guid):
                self.assertTrue(bridge._KEEP.blocks("Testbear", "guid:%d" % guid))
                self.assertTrue(
                    bridge._OUTFIT_KEEP.blocks("Testbear", "guid:%d" % guid)
                )

    def test_a_refused_order_keeps_nothing(self):
        bridge._fire_outfit_once()
        self.answer("error", "the character is dead")
        self.assertFalse(bridge._KEEP.blocks("Testbear", "guid:%d" % FORMER))


class ASetSwapWaitsForTheHold(OutfitCase):
    def setUp(self):
        super().setUp()
        self.db.executescript(
            "CREATE TABLE overseer_set_swap (id INTEGER PRIMARY KEY, member, "
            "off_entry, off_guid, on_guid, state, restored_at);"
            "INSERT INTO overseer_set_swap (member, off_entry, off_guid, on_guid, state) "
            "VALUES ('Testbear', 500, 60, 91, 'swapped'), "
            "('Mendy', 501, 61, 62, 'swapped');"
        )

    def states(self):
        return dict(self.db.execute("SELECT member, state FROM overseer_set_swap"))

    def test_the_held_member_keeps_its_swap_and_the_other_is_restored(self):
        self.hold()
        bridge._restore_set_swaps(["Testbear", "Mendy"])
        self.assertEqual({"Testbear": "swapped", "Mendy": "restored"}, self.states())
        self.assertEqual({"Mendy"}, {order[0] for order in self.orders()})

    def test_without_a_hold_both_are_restored(self):
        bridge._restore_set_swaps(["Testbear", "Mendy"])
        self.assertEqual({"Testbear": "restored", "Mendy": "restored"}, self.states())


if __name__ == "__main__":
    unittest.main()
