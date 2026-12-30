"""The head of a family uses its own stone first when the others cannot leave a
finished dungeon.

The four stood under the last boss, where no walk leads to the door. The way out
of that wing is the hearthstone, and the server withholds it from a member whose
stone would land far from its leader. The leader had died, stood up outside and
walked its town errands on the other continent, so no stone was allowed for more
than half an hour, although all five are bound at one inn.
"""

import asyncio
import types
import unittest
from unittest import mock

import hearthcast_data
import situation
import strandhearth as sh
from test_guildsocial_bridge import bridge
from test_holdclock import Store

RUN_MAP, OTHER_DUNGEON = 429, 230
HOME, AWAY = 0, 1
DUNGEONS = frozenset({RUN_MAP, OTHER_DUNGEON})
LEADER, FOUR = "Zug", ("Oz", "Uzza", "Zork", "Zrog")
FAMILY = (LEADER, *FOUR)
JAM = {LEADER: AWAY, **dict.fromkeys(FOUR, RUN_MAP)}


def inn(map_id=HOME, x=-6651.0, y=-2150.0):
    return situation.Point(map_id, x, y, 0.0)


ONE_INN = {n: inn(x=-6651.0 + i) for i, n in enumerate(FAMILY)}


class HeadFirst(unittest.TestCase):
    def place(self, stranded=FOUR, maps=JAM, binds=ONE_INN, done=RUN_MAP):
        return sh.head_first(LEADER, FOUR, stranded, maps, binds, DUNGEONS, done)

    def test_the_head_goes_to_the_inn_they_share(self):
        self.assertEqual(self.place(), {"map_id": HOME})

    def test_not_in_the_middle_of_a_run_nor_for_another_dungeon(self):
        self.assertIsNone(self.place(done=None))
        self.assertIsNone(self.place(done=OTHER_DUNGEON))

    def test_not_while_most_of_the_family_is_with_the_head(self):
        self.assertIsNone(self.place(stranded=FOUR[:2]))
        self.assertIsNotNone(self.place(stranded=FOUR[:3]))

    def test_a_head_inside_or_unread_or_on_their_inns_map_stays(self):
        for at in (RUN_MAP, None, HOME):
            with self.subTest(at=at):
                self.assertIsNone(self.place(maps={**JAM, LEADER: at}))

    def test_stones_that_land_apart_move_nobody(self):
        for why, other in (
            ("another map", inn(AWAY)),
            ("another town", inn(x=-6651.0 + sh.MIN_YARDS + 9)),
            ("not read", None),
        ):
            for name in (LEADER, "Oz"):
                with self.subTest(why=why, name=name):
                    self.assertIsNone(self.place(binds={**ONE_INN, name: other}))


class ThePass(unittest.TestCase):
    def run_passes(self, times, maps=JAM, done=RUN_MAP, binds=ONE_INN, **over):
        """(the names hearthed, the aims released, the heads kept off errands)."""
        sent, released, clock = [], [], {"now": 0.0}
        store = Store()
        at = {n: m(clock) if callable(m) else m for n, m in maps.items()}
        reads = {"binds": binds, "hearthed": frozenset(over.get("hearthed", ()))}
        facts = hearthcast_data.Facts(
            stones=frozenset(FAMILY),
            cooldowns=over.get("cooldowns", {}),
            alive={**dict.fromkeys(FAMILY, True), **over.get("alive", {})},
        )
        aim = over.get("aim", "at:1:-6840.3,734.9,42.2")
        state = "\n".join("%s|following|another map" % n for n in FOUR)
        client = types.SimpleNamespace()

        def hearth(name, _source):
            sent.append(name)
            at[name] = binds[name].map
            return 1

        with (
            mock.patch.multiple(
                bridge,
                _fetch_family_intents=lambda: {
                    LEADER: {"module_age": 1, "members_state": state}
                },
                _roster_leads=lambda: {LEADER},
                _fetch_positions=lambda names: {
                    n: {"map_id": at[n], "pos_x": 0.0, "pos_y": 0.0, "pos_z": 0.0}
                    for n in names
                },
                _guild_run_members_out=set,
                _finished_run_map=lambda leader: done,
                _movement_reads=lambda names: reads,
                _hearth_backed_off_names=lambda *a: set(over.get("held", ())),
                _insert_hearth=hearth,
                _current_travel_npc=lambda name: aim,
                _release_trade_errand=lambda name, a: released.append((name, a)) or 1,
                _memo_read=store.read,
                _memo_upsert=store.upsert,
                _memo_delete=store.delete,
                _MEMO_WRITER=types.SimpleNamespace(submit=lambda job, *a: job(*a)),
            ),
            mock.patch.object(
                bridge.hearthcast_data, "read_from", lambda *a, **k: facts
            ),
            mock.patch.object(bridge.time, "monotonic", lambda: clock["now"]),
        ):
            for clock["now"] in times:
                asyncio.run(bridge.Bridge._hearth_stranded_followers(client))
        return sent, released, client._heads_home

    def test_the_head_goes_first_and_the_four_follow_in_the_next_pass(self):
        first = sh.INSIDE_SECONDS
        sent, released, waiting = self.run_passes([0.0, first])
        self.assertEqual(sent, [LEADER])
        self.assertEqual(released, [(LEADER, "at:1:-6840.3,734.9,42.2")])
        self.assertEqual(waiting, {LEADER})
        sent, _released, waiting = self.run_passes([0.0, first, first + 60])
        self.assertEqual(sent, [LEADER, *FOUR])
        self.assertEqual(waiting, set())

    def test_an_aim_the_economy_did_not_write_is_left(self):
        _sent, released, _w = self.run_passes([0.0, sh.INSIDE_SECONDS], aim="trainer")
        self.assertEqual(released, [])

    def test_a_head_that_cannot_use_its_stone_waits_and_the_line_says_why(self):
        for why, over in (
            ("stone_on_cooldown", {"cooldowns": {LEADER: 900.0}}),
            ("dead", {"alive": {LEADER: False}}),
            ("backing off", {"held": (LEADER,)}),
            ("within the last hour", {"hearthed": (LEADER,)}),
        ):
            with self.subTest(why=why), self.assertLogs(bridge.log, "INFO") as logs:
                sent, _r, waiting = self.run_passes([0.0, sh.INSIDE_SECONDS], **over)
                self.assertEqual((sent, waiting), ([], {LEADER}))
                self.assertIn(why, "\n".join(logs.output))

    def test_if_the_head_never_can_the_old_way_goes_on(self):
        times = [0.0, sh.INSIDE_SECONDS, sh.SEALED_INSIDE_SECONDS]
        sent, _r, _w = self.run_passes(times, cooldowns={LEADER: 3600.0})
        self.assertEqual(sent, list(FOUR))

    def test_a_family_bound_at_two_inns_does_nothing_new(self):
        apart = {**ONE_INN, LEADER: inn(AWAY)}
        with self.assertLogs(bridge.log, "INFO") as logs:
            sent, _r, waiting = self.run_passes([0.0, sh.INSIDE_SECONDS], binds=apart)
        self.assertEqual((sent, waiting), ([], set()))
        self.assertIn("bound_elsewhere", "\n".join(logs.output))

    def test_a_run_that_is_not_over_leaves_the_head_alone(self):
        sent, _r, waiting = self.run_passes([0.0, sh.INSIDE_SECONDS], done=None)
        self.assertEqual((sent, waiting), ([], set()))


if __name__ == "__main__":
    unittest.main()
