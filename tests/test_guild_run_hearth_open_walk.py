"""The guild run's hearth leaves alone whom a walk of ours has (#3844).

WHY THIS EXISTS. The run hearths a member that stands on the other side's ground. A
member on a far walk of ours crosses such ground, and the worldserver holds it for
that walk: the hearth is refused as moving, hour after hour, and brings nobody home.
"""

import unittest
from unittest import mock

import guildrun
from test_guildsocial_bridge import bridge

WALK = {"id": 7, "command": "walk-to-spawn creature:5 max:20000"}


def hearthed(due, walks):
    """Who the pass hearths when `due` are stranded and `walks` have a walk."""
    conn = mock.MagicMock()
    conn.__enter__.return_value = conn
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value = []
    sent = mock.Mock(return_value=1)
    with (
        mock.patch.object(bridge, "_connect", return_value=conn),
        mock.patch.object(bridge, "_guild_run_state_names", return_value=()),
        mock.patch.object(bridge, "_standin_guest_names", return_value=set()),
        mock.patch.object(guildrun, "stranded_names", return_value=list(due)),
        mock.patch.object(bridge, "_own_walk_open", lambda name: walks.get(name, {})),
        mock.patch.object(bridge, "_insert_hearth", sent),
    ):
        count = bridge._hearth_stranded_guild_members()
    names = [c.args[0] for c in sent.call_args_list]
    assert count == len(names)
    return names


class TheRunLeavesAWalkerAlone(unittest.TestCase):
    def test_a_member_on_a_walk_of_ours_is_not_asked(self):
        self.assertEqual(["Flint"], hearthed(["Pebble", "Flint"], {"Pebble": WALK}))

    def test_without_an_open_walk_all_are_asked_as_before(self):
        self.assertEqual(["Pebble", "Flint"], hearthed(["Pebble", "Flint"], {}))


if __name__ == "__main__":
    unittest.main()
