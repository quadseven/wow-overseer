"""A post visit deletes the letters it finds empty (#4710).

The game takes no letter past one hundred in one mailbox, and a letter whose
item was taken out stays in it. The guild post pass took items out and left
the empty letters, so a much written-to member's box filled up with them and
every later letter was refused.
"""

import asyncio
import pathlib
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import guildpost  # noqa: E402
import guildroute  # noqa: E402
import mailrun  # noqa: E402
from test_bank_plan_fetch import import_bridge  # noqa: E402

NAME = "Halvek"


def letter(mail_id, **over):
    row = dict(
        holder=NAME,
        mail_id=mail_id,
        money=0,
        cod=0,
        delivered=1,
        expire_time=1000 + mail_id,
        item_guid=None,
    )
    row.update(over)
    return row


class AVisitClearsTheEmptyLetters(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = import_bridge()

    def visit(self, box, *, arrived=True, answers=None):
        """One followed visit that takes one item; the commands it wrote."""
        b, written = self.bridge, []

        def insert(holder, command, kind, source):
            written.append((holder, command, kind, source))
            return len(written)

        async def walk(*_args):
            state = guildroute.ARRIVED if arrived else "timed_out"
            return types.SimpleNamespace(state=state, said="")

        async def answer(row_id):
            command = written[row_id - 1][1].split()[0]
            return (answers or {}).get(command, ("delivered", ""))

        me = types.SimpleNamespace(
            _await_mail_walk=walk,
            _crafter_row_answer=answer,
            _post_walks={NAME: 1.0},
            _post_held_until={},
            _post_died={},
        )
        me._delete_empty_letters = types.MethodType(b.Bridge._delete_empty_letters, me)
        take = guildpost.Take(NAME, 1, 77, "Odd Trinket")
        with (
            mock.patch.object(b, "_insert_crafter_row", side_effect=insert),
            mock.patch.object(b, "_fetch_mail", return_value=box) as read,
        ):
            asyncio.run(
                b.Bridge._follow_post_visit(
                    me, guildpost.Visit(NAME, (take,), 1), 5, 600
                )
            )
        self.assertEqual({}, me._post_walks)
        return [w[1] for w in written], written, read

    def test_only_a_letter_with_nothing_on_it_goes(self):
        box = [
            letter(1, item_guid=77),
            letter(2),
            letter(3, money=5),
            letter(4, cod=9),
            letter(5, delivered=0),
            letter(6),
        ]
        commands, written, _read = self.visit(box)
        self.assertEqual(
            ["take-item mail:1 item:77", "delete mail:2", "delete mail:6"], commands
        )
        self.assertEqual({"mail"}, {w[2] for w in written})
        self.assertEqual("guildpostclear:" + NAME, written[-1][3])

    def test_full_bags_do_not_keep_the_empty_letters(self):
        refused = {"take-item": ("error", "no room in the bags")}
        commands, _written, _read = self.visit([letter(2)], answers=refused)
        self.assertEqual("delete mail:2", commands[-1])

    def test_a_walk_that_did_not_arrive_deletes_nothing(self):
        commands, _written, read = self.visit([letter(2)], arrived=False)
        self.assertEqual([], commands)
        read.assert_not_called()

    def test_one_visit_is_bounded(self):
        commands, _written, _read = self.visit([letter(n) for n in range(2, 90)])
        self.assertEqual(1 + mailrun.DELETES_PER_VISIT, len(commands))


if __name__ == "__main__":
    unittest.main()
