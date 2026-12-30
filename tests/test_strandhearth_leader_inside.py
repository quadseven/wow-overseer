"""A leader left inside a finished run, and whoever is with it, go home by
their own stones (#4500).

Measured on the dev realm on 2026-12-23: every encounter was credited at
01:21:42, the walk out failed at 01:34:10, three of five came out, and the
leader and one more stayed inside. The pass for members left inside does nothing
while the leader is inside, and the walk-back rule refused the other one every
minute, because its stone does not land in the dungeon. These drive the rule and
the whole pass with the reads stubbed.
"""

import asyncio
import contextlib
import logging
import types
import unittest
from unittest import mock

import hearthcast_data
import modsource
import situation
import strandhearth as sh
from test_guildsocial_bridge import bridge
from test_holdclock import Store

RUN_MAP = 429
OTHER_DUNGEON = 230
CITY = 0
OTHER_CONTINENT = 1
# mod-overseer's SEALED_WALK_HEARTH_AFTER_SECONDS, half an hour.
SEALED_AFTER = 1800.0
# The wall clock at 0.0 of the pass clock.
WALL = 1_000_000.0
DUNGEONS = frozenset({RUN_MAP, OTHER_DUNGEON})
LEADER = "Jug"
FAMILY = ("Jork", "Jrog", "Oj", "Zork")
# The leader and Oj inside, three outside.
SPLIT = {LEADER: RUN_MAP, "Oj": RUN_MAP, "Jork": CITY, "Jrog": CITY, "Zork": CITY}


class LeftAfterRun(unittest.TestCase):
    def home(self, maps, done_map=RUN_MAP):
        return sh.left_after_run(LEADER, FAMILY, maps, DUNGEONS, done_map)

    def test_most_of_the_family_outside_a_finished_run(self):
        self.assertEqual(self.home(SPLIT), CITY)

    def test_a_run_that_is_not_finished_leaves_everybody_alone(self):
        self.assertIsNone(self.home(SPLIT, done_map=None))

    def test_half_or_less_outside_is_not_most(self):
        self.assertIsNone(self.home({**SPLIT, "Zork": RUN_MAP}))

    def test_a_member_that_was_not_read_is_not_outside(self):
        unread = {n: m for n, m in SPLIT.items() if n != "Zork"}
        self.assertIsNone(self.home(unread))

    def test_outside_on_two_maps_is_no_one_place(self):
        self.assertIsNone(self.home({**SPLIT, "Zork": 1}))

    def test_a_leader_outside_or_in_another_dungeon_or_unread(self):
        for leader_map in (CITY, OTHER_DUNGEON, None):
            self.assertIsNone(self.home({**SPLIT, LEADER: leader_map}), leader_map)


class ThePass(unittest.TestCase):
    """_hearth_stranded_followers over a clock of our own."""

    def run_passes(
        self,
        times,
        maps=SPLIT,
        done=RUN_MAP,
        bind_map=CITY,
        lent=(),
        family=FAMILY,
        restarts=(),
        store=None,
        yards=900,
    ):
        """The names hearthed, over one pass at each of `times`. `maps`, `done`
        and `yards` may be functions of the time. Before a pass at one of
        `restarts` the bridge starts again: a new client, its monotonic clock
        near zero, and only `store` left."""
        sent = []
        clock = {"now": 0.0, "booted": 0.0}
        store = store or Store()
        writer = types.SimpleNamespace(submit=lambda job, *args: job(*args))

        def at(value):
            return value(clock["now"]) if callable(value) else value

        def positions(names):
            here = at(maps)
            return {
                n: {"map_id": here[n], "pos_x": 0.0, "pos_y": 0.0, "pos_z": 0.0}
                for n in names
                if here.get(n) is not None
            }

        everybody = (LEADER, *FAMILY)
        reads = {
            "binds": {
                n: situation.Point(bind_map, 900.0, 900.0, 0.0) for n in everybody
            },
            "hearthed": frozenset(),
        }
        facts = hearthcast_data.Facts(
            stones=frozenset(everybody),
            cooldowns={},
            alive=dict.fromkeys(everybody, True),
        )

        # Oj is on the leader's map at a distance, as the walk-back rule sees it.
        def state():
            return "Oj|following|%d\n" % at(yards) + "\n".join(
                "%s|following|another map" % n for n in family if n != "Oj"
            )

        client = types.SimpleNamespace()
        with (
            mock.patch.multiple(
                bridge,
                _fetch_family_intents=lambda: {
                    LEADER: {"module_age": 1, "members_state": state()}
                },
                _roster_leads=lambda: {LEADER},
                _fetch_positions=positions,
                _guild_run_members_out=lambda: set(lent),
                _finished_run_map=lambda leader: at(done),
                _movement_reads=lambda names: reads,
                _hearth_backed_off_names=lambda *a: set(),
                _insert_hearth=lambda name, source: sent.append(name) or 1,
                _memo_read=store.read,
                _memo_upsert=store.upsert,
                _memo_delete=store.delete,
                _MEMO_WRITER=writer,
            ),
            mock.patch.object(
                bridge.hearthcast_data, "read_from", lambda *a, **k: facts
            ),
            mock.patch.object(
                bridge.time, "monotonic", lambda: clock["now"] - clock["booted"]
            ),
            mock.patch.object(bridge.time, "time", lambda: WALL + clock["now"]),
        ):
            for now in times:
                clock["now"] = now
                if now in restarts:
                    clock["booted"] = now
                    client = types.SimpleNamespace()
                asyncio.run(bridge.Bridge._hearth_stranded_followers(client))
        return sent

    def test_the_leader_and_the_one_with_it_are_sent_home(self):
        self.assertEqual(
            sorted(self.run_passes([0.0, sh.INSIDE_SECONDS])), [LEADER, "Oj"]
        )

    def test_not_before_the_window(self):
        self.assertEqual(self.run_passes([0.0, sh.INSIDE_SECONDS - 1]), [])

    def test_nobody_is_sent_out_in_the_middle_of_a_run(self):
        """Three walk out for a repair and the bosses still stand."""
        self.assertEqual(self.run_passes([0.0, 600.0, 6000.0], done=None), [])

    def test_the_leader_stays_while_only_half_of_the_family_is_outside(self):
        """2 of 5, and 2 of 4 with one member out of the leader's row."""
        two_of_five = {**SPLIT, "Zork": RUN_MAP}
        two_of_four = {n: m for n, m in SPLIT.items() if n != "Zork"}
        four = tuple(n for n in FAMILY if n != "Zork")
        times = [0.0, 600.0, 6000.0]
        self.assertEqual(self.run_passes(times, maps=two_of_five), [])
        self.assertEqual(self.run_passes(times, maps=two_of_four, family=four), [])

    def test_the_window_starts_when_the_run_is_over(self):
        def done(now):
            return RUN_MAP if now >= 900.0 else None

        self.assertEqual(self.run_passes([0.0, 900.0, 1499.0], done=done), [])
        self.assertEqual(
            sorted(self.run_passes([0.0, 900.0, 1500.0], done=done)), [LEADER, "Oj"]
        )

    def test_a_break_starts_the_window_again(self):
        def maps(now):
            return {**SPLIT, "Zork": RUN_MAP} if now == 300.0 else SPLIT

        self.assertEqual(self.run_passes([0.0, 300.0, 360.0, 900.0], maps=maps), [])

    def test_a_stone_that_lands_away_from_the_family_is_not_used(self):
        self.assertEqual(self.run_passes([0.0, sh.INSIDE_SECONDS], bind_map=1), [])

    def test_a_member_lent_to_a_guild_run_stays(self):
        self.assertEqual(
            self.run_passes([0.0, sh.INSIDE_SECONDS], lent={"Oj"}), [LEADER]
        )

    def test_a_member_in_another_dungeon_is_not_this_runs(self):
        maps = {**SPLIT, "Oj": OTHER_DUNGEON}
        self.assertEqual(self.run_passes([0.0, sh.INSIDE_SECONDS], maps=maps), [LEADER])

    # A STONE BOUND ON THE OTHER CONTINENT is kept back for the walk out, but
    # not for ever: the module lets it through once that walk has failed for
    # SEALED_WALK_HEARTH_AFTER_SECONDS, and so does this pass.

    def test_a_follower_sealed_inside_goes_home_across_the_ocean_at_last(self):
        maps = {**dict.fromkeys((LEADER, *FAMILY), CITY), "Zork": RUN_MAP}
        times = [0.0, 600.0, SEALED_AFTER - 1, SEALED_AFTER]
        self.assertEqual(
            self.run_passes(times[:3], maps=maps, bind_map=OTHER_CONTINENT), []
        )
        self.assertEqual(
            self.run_passes(times, maps=maps, bind_map=OTHER_CONTINENT), ["Zork"]
        )

    def test_a_follower_split_for_hours_goes_home_across_the_ocean_once(self):
        """Nobody is in a dungeon: Oj stands 900 yards off and never closes."""
        out = dict.fromkeys((LEADER, *FAMILY), CITY)
        times = [0.0, 600.0, 3600.0, 7199.0]
        self.assertEqual(self.run_passes(times, maps=out, bind_map=OTHER_CONTINENT), [])
        times += [7200.0, 7260.0, 14399.0]
        self.assertEqual(
            self.run_passes(times, maps=out, bind_map=OTHER_CONTINENT), ["Oj"]
        )

    def test_a_restart_every_hour_does_not_start_the_split_again(self):
        """The two hours are counted over three processes. The last one has seen
        Oj not closing for STRAND_SECONDS itself before it acts."""
        out = dict.fromkeys((LEADER, *FAMILY), CITY)
        times = [0.0, 600.0, 3500.0, 3600.0, 4200.0, 7100.0, 7200.0, 7799.0]
        asked = {
            "maps": out,
            "bind_map": OTHER_CONTINENT,
            "restarts": (3600.0, 7200.0),
        }
        self.assertEqual(self.run_passes(times, **asked), [])
        self.assertEqual(self.run_passes([*times, 7800.0], **asked), ["Oj"])

    def test_a_member_back_with_its_leader_leaves_no_clock_in_the_store(self):
        out = dict.fromkeys((LEADER, *FAMILY), CITY)
        store = Store()
        self.run_passes([0.0], maps=out, store=store)
        kept = store.read(bridge.holdclock.STRAND_SPLIT_KIND)
        self.assertEqual(list(kept), ["split|Jug|Oj"])
        self.assertEqual(kept["split|Jug|Oj"][0], WALL)
        self.run_passes(
            [0.0, 60.0],
            maps=out,
            store=store,
            yards=lambda now: 900 if now < 60.0 else 10,
        )
        self.assertEqual(store.read(bridge.holdclock.STRAND_SPLIT_KIND), {})

    def test_the_bound_is_the_modules_own(self):
        header = modsource.read(modsource.DECISIONS_H)
        self.assertIn(
            "constexpr std::int64_t SEALED_WALK_HEARTH_AFTER_SECONDS = 30 * 60;",
            header,
        )
        self.assertEqual(SEALED_AFTER, sh.SEALED_INSIDE_SECONDS)


class TheRunRead(unittest.TestCase):
    def read(self, row=None, fail=None):
        asked = []

        class Cursor:
            def execute(self, sql, params=()):
                asked.append((sql, params))
                if fail is not None:
                    raise fail

            def fetchone(self):
                return row

        @contextlib.contextmanager
        def connect():
            yield types.SimpleNamespace(cursor=lambda: contextlib.nullcontext(Cursor()))

        with mock.patch.object(bridge, "_connect", connect):
            return bridge._finished_run_map(LEADER), asked

    def test_the_map_only_once_the_run_is_complete(self):
        self.assertEqual(self.read({"map_id": RUN_MAP, "done": 1})[0], RUN_MAP)
        self.assertIsNone(self.read({"map_id": RUN_MAP, "done": 0})[0])
        self.assertIsNone(self.read(None)[0])

    def test_the_newest_active_run_that_has_the_leader_as_a_member(self):
        _, ((sql, params),) = self.read(None)
        self.assertEqual(params, (LEADER,))
        self.assertIn("r.state = 'active'", sql)
        self.assertIn("FIND_IN_SET(%s, r.members)", sql)
        self.assertIn("ORDER BY r.id DESC LIMIT 1", sql)

    def test_a_failed_read_is_said_and_sends_nobody(self):
        failed = bridge.pymysql.err.MySQLError(2013, "lost")
        with self.assertLogs(bridge.log, logging.WARNING):
            self.assertIsNone(self.read(fail=failed)[0])


if __name__ == "__main__":
    unittest.main()
