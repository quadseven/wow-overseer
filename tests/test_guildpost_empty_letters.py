"""A post visit deletes the letters it finds empty (#4710).

The game takes no letter past one hundred in one mailbox, and a letter whose
item was taken out stays in it. The guild post pass took items out and left
the empty letters, so a much written-to member's box filled up with them and
every later letter was refused.
"""

import asyncio
import pathlib
import sqlite3
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import guildpost  # noqa: E402
import guildroute  # noqa: E402
import mailrun  # noqa: E402
from test_bank_plan_fetch import import_bridge  # noqa: E402
from test_guildpost import letters, row  # noqa: E402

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

    def visit(self, box, *, arrived=True, answers=None, takes=None):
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
        if takes is None:
            takes = (guildpost.Take(NAME, 1, 77, "Odd Trinket"),)
        with (
            mock.patch.object(b, "_insert_crafter_row", side_effect=insert),
            mock.patch.object(b, "_fetch_mail", return_value=box) as read,
        ):
            asyncio.run(
                b.Bridge._follow_post_visit(me, guildpost.Visit(NAME, takes, 1), 5, 600)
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

    def test_a_visit_that_takes_nothing_still_clears_them(self):
        commands, _written, _read = self.visit(
            [letter(2), letter(3, money=5)], takes=()
        )
        self.assertEqual(["delete mail:2"], commands)


class ANearlyFullBoxIsEmptied(unittest.TestCase):
    """Empty letters count toward the hundred, and need no room to go."""

    def visits(self, waiting, empties, free, **over):
        rows = letters(*(row(NAME, n, 100 + n) for n in range(1, waiting + 1)))
        over.setdefault("roster", set())
        return guildpost.visits(
            rows, {NAME}, free_slots={NAME: free}, empties={NAME: empties}, **over
        )

    def test_full_bags_do_not_keep_the_member_from_the_mailbox(self):
        (visit,), notes = self.visits(75, 32, free=0)
        self.assertEqual(((), 32), (visit.takes, visit.empty))
        self.assertIn("throw 32 empty letter(s) away", visit.said)
        self.assertEqual([], notes)

    def test_below_the_limit_full_bags_wait_as_before(self):
        for waiting, empties in ((75, 4), (40, 32)):
            with self.subTest(waiting=waiting, empties=empties):
                plan, notes = self.visits(waiting, empties, free=0)
                self.assertEqual([], plan)
                self.assertIn("no free bag slot", notes[0])

    def test_a_full_box_with_nothing_empty_in_it_costs_no_walk(self):
        plan, _notes = self.visits(90, 0, free=0)
        self.assertEqual([], plan)

    def test_a_box_full_of_empty_letters_alone_is_visited(self):
        (visit,), _notes = self.visits(0, 90, free=5)
        self.assertEqual((), visit.takes)
        plan, _notes = self.visits(0, 90, free=5, roster={NAME})
        self.assertEqual([], plan)

    def test_with_room_in_the_bags_the_visit_takes_as_before(self):
        (visit,), _notes = self.visits(75, 32, free=3)
        self.assertEqual([1, 2, 3], [t.mail_id for t in visit.takes])

    def test_the_empty_letters_count_for_who_goes_first(self):
        rows = [row(NAME, n, 100 + n) for n in range(1, 61)]
        rows += [row("Brannoc", n, 100 + n) for n in range(201, 271)]
        with mock.patch.object(guildpost, "WALKS_PER_PASS", 1):
            (first,), _notes = guildpost.visits(
                letters(*rows),
                {NAME, "Brannoc"},
                free_slots={NAME: 3, "Brannoc": 3},
                empties={NAME: 25},
            )
        self.assertEqual(NAME, first.receiver)


class TheBridgeCountsThem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = import_bridge()

    def test_only_a_letter_with_nothing_in_it_is_counted(self):
        b = self.bridge
        join = b.v2_presence.snapshot_join("r", "presence")
        self.assertIn(join, b._GUILD_EMPTY_POST_SQL)
        sql = b._GUILD_EMPTY_POST_SQL.replace(
            join, "LEFT JOIN overseer_snapshot presence ON presence.name = r.name "
        ).format(names="?")
        db = sqlite3.connect(":memory:")
        db.create_function("UNIX_TIMESTAMP", 0, lambda: 1000)
        db.executescript("""
            CREATE TABLE characters (guid INT, name TEXT);
            CREATE TABLE guild_member (guid INT, guildid INT);
            CREATE TABLE overseer_snapshot (name TEXT);
            CREATE TABLE mail (id INT, receiver INT, money INT, cod INT,
                               deliver_time INT);
            CREATE TABLE mail_items (mail_id INT, item_guid INT);
            INSERT INTO characters VALUES (1,'Halvek'),(2,'Brannoc'),(3,'Odrun');
            INSERT INTO guild_member VALUES (1,7),(2,7),(3,8);
            INSERT INTO overseer_snapshot VALUES ('Halvek');
            INSERT INTO mail VALUES (1,1,0,0,10),(2,1,0,0,10),(3,1,5,0,10),
                (4,1,0,9,10),(5,1,0,0,2000),(6,1,0,0,10),(7,3,0,0,10);
            INSERT INTO mail_items VALUES (6,77),(6,78);
        """)
        self.assertEqual([("Halvek", 1, 2)], db.execute(sql, ["Brannoc"]).fetchall())

    def test_the_pass_walks_a_member_whose_box_is_full_of_them(self):
        b = self.bridge
        this = mock.Mock(_post_held_until={}, _post_died={})
        this._claims.guild_busy.return_value = set()
        this._start_post_walks = mock.AsyncMock(return_value=[])
        bare = [{"receiver": NAME, "online": 1, "empty_letters": 90}]
        fly = mock.AsyncMock(return_value=set())
        with (
            mock.patch.multiple(
                b,
                _fetch_guild_post=lambda names: [],
                _fetch_guild_empty_post=lambda names: bare,
                _fetch_free_slots=lambda names: {NAME: 0},
                _sitting_out_to_walk=lambda names: set(),
                _names_flying=fly,
            ),
            self.assertLogs(b.log, "INFO"),
        ):
            asyncio.run(b.Bridge._guild_post_for(this, ["Zed"], {"Zed"}, 0.0))
        fly.assert_awaited_once_with([NAME])
        (visit,) = this._start_post_walks.await_args.args[0]
        self.assertEqual((NAME, (), 90), (visit.receiver, visit.takes, visit.empty))


if __name__ == "__main__":
    unittest.main()
