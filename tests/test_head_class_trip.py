"""A family head on its class quest trip, through the bridge's own passes (#4431)."""

import asyncio
import contextlib
import dataclasses
import types
import unittest
from unittest import mock

import classquest
import familyclass
import guildjobs
import headtrip
import mcorder
import operatorhold
from test_classquest import who
from test_guildsocial_bridge import bridge

NOW = 1_800_000_000.0


def head(name="Zug", **over):
    base = dict(
        role=guildjobs.FAMILY,
        level=60,
        map_id=0,
        x=0.0,
        y=0.0,
        free_slots=5,
        quests_done=frozenset({1718}),
    )
    return who(name, **{**base, **over})


@contextlib.contextmanager
def realm(
    memos=None,
    need=headtrip.SAIL,
    muster=frozenset(),
    environ=None,
    jobs="quest",
    source="overseer:spire",
    seated=(),
    clocks=None,
    orders=(),
    raid=None,
    parked=(),
    judged=True,
    ground="",
):
    """The bridge with its reads replaced; yields what it wrote: the memo rows, the
    job orders and the hearthstone orders."""
    rows, clocks = dict(memos or {}), dict(clocks or {})
    kept = {headtrip.KIND: rows, headtrip.KIND_HELD: clocks}
    out = types.SimpleNamespace(rows=rows, clocks=clocks, jobs=[], stones=[])
    of = jobs if isinstance(jobs, dict) else dict.fromkeys(("Zug", "Zork"), jobs)
    roster = [{"name": n, "family": "Zug", "job": job} for n, job in of.items()]
    answers = {
        headtrip.LAST_RUN_SQL: [{"leader_name": "Zug", "idle": 60}],
        bridge._RAID_AT_WORK_SQL: [{"name": n} for n in seated],
    }
    queue = [{"id": 7, "family": "Zug", "source": source, **(raid or {})}]
    conn = mock.MagicMock()
    cur = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
    cur.fetchall.side_effect = lambda: answers.get(cur.execute.call_args.args[0], queue)

    def order(name):
        """The head's newest job orders as (source, minutes ago), newest first."""
        return [
            {"source": source, "age": ago * 60}
            for source, ago in (orders if name == "Zug" else ())
        ]

    def upsert(kind, subject, value, since, _expires):
        assert kind in (headtrip.KIND, headtrip.KIND_HELD)
        kept[kind][subject] = (value, since)

    with (
        mock.patch.object(bridge, "_HEAD_TRIPS", None),
        mock.patch.object(bridge, "_HEAD_TRIP_DUE", {}),
        mock.patch.object(bridge, "_HEAD_TRIP_HELD", None),
        mock.patch.object(bridge, "_SAID", {}),
        mock.patch.object(bridge, "_MC_PARKED", dict.fromkeys(parked, "Zug")),
        mock.patch.object(bridge, "_MC_HOLD_READ", [judged]),
        mock.patch.object(bridge, "_connect", return_value=conn),
        mock.patch.object(bridge, "_fetch_queue_roster", return_value=roster),
        mock.patch.object(bridge, "_memo_read", lambda kind, **_k: dict(kept[kind])),
        mock.patch.object(bridge, "_memo_upsert", upsert),
        mock.patch.object(bridge, "_insert_job", lambda *a: out.jobs.append(a)),
        mock.patch.object(bridge, "_insert_hearth", lambda *a: out.stones.append(a)),
        mock.patch.object(bridge, "_job_orders", order),
        mock.patch.object(bridge, "_mustering_raid_seats", return_value=muster),
        mock.patch.object(guildjobs, "class_move_need", return_value=need),
        mock.patch.object(guildjobs, "class_trip_hold", return_value=ground),
        mock.patch.object(bridge.time, "time", return_value=NOW),
        mock.patch.dict("os.environ", environ or {}),
    ):
        yield out


def run(idle, holds=None, every=None):
    facts = {"family_members": every or idle, "class_book": object(), "recent": ()}
    return {
        m.name: m.class_trip for m in bridge._head_class_trips(facts, idle, holds or {})
    }


def row(ago, **over):
    t = headtrip.Trip(
        "Zug", "Zug", NOW - ago * 60, frozenset({1718}), **{"home": 0, **over}
    )
    return {t.subject: (t.value(), t.began)}


def only(out):
    ((value, _since),) = out.rows.values()
    return value


class Trips(unittest.TestCase):
    def test_the_leader_starts_and_no_other(self):
        with realm() as out:
            self.assertEqual(
                run([head(), head("Zork", follows=True)]), {"Zug": True, "Zork": False}
            )
            self.assertEqual(only(out)["home"], 0)
            self.assertEqual((out.jobs, out.stones), (HELD, []))

    def test_a_raid_at_work_and_a_persons_order_start_none(self):
        for over in (
            {"muster": frozenset({"Zork"})},
            {"seated": ("Zug",)},
            {"jobs": "raid:ubrs"},
            {"source": "web:overseer"},
        ):
            with self.subTest(over), realm(**over) as out:
                self.assertEqual(run([head()]), {"Zug": False})
                self.assertEqual(out.rows, {})

    def test_an_operator_hold_that_names_the_errand_starts_none(self):
        """A farm order lost its leader to a trip two minutes after the farm walk
        began, and the trip stood the farm pass down for as long as it lasted."""

        def hold(scope, family="Zug"):
            row = {"family": family, "reason": "by hand", "scope": scope, "live": 1}
            return mock.patch.object(bridge, "_fetch_operator_holds", lambda: [row])

        for scope, family in (("farm,errand", "Zug"), ("all", "Zug"), ("errand", "*")):
            with self.subTest(scope), realm() as out, hold(scope, family):
                self.assertEqual(run([head()]), {"Zug": False})
                self.assertEqual((out.rows, out.jobs), ({}, []))
                self.assertEqual(bridge._HEAD_TRIP_DUE, {})
        for scope, family in (("", "Zug"), ("farm", "Zug"), ("errand", "Stranger")):
            with self.subTest(scope), realm() as out, hold(scope, family):
                self.assertEqual(run([head()]), {"Zug": True})
        with realm(row(1)) as out, hold("errand"):
            self.assertEqual(run([head()]), {"Zug": True})
            self.assertEqual(out.rows, row(1))

    def test_the_raid_of_another_family_and_our_own_waiting_order_hold_nothing(self):
        with realm(muster=frozenset({"Stranger"})):
            self.assertEqual(run([head()]), {"Zug": True})

    def test_a_follower_on_its_class_walk_lets_the_head_wait(self):
        """The head's trip holds the whole family (classwindow.py)."""

        def walk(name):
            return bridge.classwindow.Trip(
                name, "Zug", "after a run", bridge.time.monotonic() + 600, NOW
            )

        for away, started in (
            ({"Zork": walk("Zork")}, False),
            ({"Stranger": walk("Stranger")}, True),
            ({}, True),
        ):
            with (
                self.subTest(sorted(away)),
                mock.patch.object(bridge, "_CLASS_TRIPS", away),
                mock.patch.object(bridge.classwindow, "over", return_value=False),
                realm() as out,
            ):
                self.assertEqual(run([head()]), {"Zug": started})
                self.assertEqual(bool(out.rows), started)

    def test_the_head_steps_only_when_its_family_is_on_quest(self):
        for job in ("town run", "dungeon:dire-maul-north"):
            with self.subTest(job), realm(jobs=job) as out:
                self.assertEqual(run([head()]), {"Zug": False})
                self.assertEqual(
                    out.jobs,
                    [("Zork", "quest", headtrip.KIND), ("Zug", "quest", headtrip.KIND)],
                )
                self.assertEqual(len(out.rows), 1)
        with realm(row(1)) as out:
            self.assertEqual(run([head()]), {"Zug": True})
            self.assertEqual(out.jobs, HELD)

    def test_a_trip_goes_on_after_a_restart(self):
        with realm(row(100, landed=NOW - 89 * 60)) as out:
            self.assertEqual(run([head()]), {"Zug": True})
            self.assertEqual(out.rows, row(100, landed=NOW - 89 * 60))

    def test_a_head_abroad_goes_home_by_stone_and_takes_no_more_steps(self):
        out_there = row(60, landed=NOW - 60 * 60, away=frozenset({"Zug"}))
        with realm(out_there, need=headtrip.NONE) as out:
            with self.assertLogs(bridge.log, "INFO") as said:
                self.assertEqual(run([head(map_id=1)]), {"Zug": False})
            self.assertEqual(out.stones, [("Zug", headtrip.KIND)])
            self.assertEqual((only(out)["back"], only(out)["ended"]), (NOW, 0.0))
            self.assertIn("turns for home", "\n".join(said.output))
            with self.assertLogs(bridge.log, "INFO") as said:
                run([head(quests_done=frozenset({1718, 1719}))])
            self.assertEqual(len(out.stones), 1)
            self.assertEqual((only(out)["ended"], only(out)["gained"]), (NOW, [1719]))
            self.assertIn("handed in: 1719", "\n".join(said.output))

    def test_a_kept_trip_that_cannot_be_written_sends_no_stone(self):
        out_there = row(60, landed=NOW - 60 * 60, away=frozenset({"Zug"}))
        broken = mock.Mock(side_effect=ValueError("no write"))
        with realm(out_there, need=headtrip.NONE) as out:
            with mock.patch.object(bridge, "_memo_upsert", broken):
                with self.assertRaises(ValueError):
                    run([head(map_id=1)])
            self.assertEqual(out.stones, [])

    def test_a_run_ends_the_trip_of_a_head_that_is_no_longer_idle(self):
        roster = [{"name": "Zug", "family": "Zug"}]
        holds = familyclass.not_idle_holds(roster, live_leaders={"Zug"})
        with realm(row(10)) as out:
            self.assertEqual(run([], holds, every=[head()]), {})
            self.assertEqual(only(out)["why"], "its family is in a run")

    def test_the_switch_ends_a_trip_and_starts_none(self):
        with realm(row(10), environ={headtrip.ENV_SWITCH: "off"}) as out:
            self.assertEqual(run([head()]), {"Zug": False})
            self.assertEqual(only(out)["why"], "the switch is off")

    def test_the_switch_sends_a_head_abroad_home_on_the_next_pass(self):
        out_there = row(30, landed=NOW - 60, away=frozenset({"Zug"}))
        with realm(out_there, environ={headtrip.ENV_SWITCH: "off"}) as out:
            self.assertEqual(run([head(map_id=1)]), {"Zug": False})
            self.assertEqual(out.stones, [("Zug", headtrip.KIND)])
            self.assertEqual(only(out)["why"], "the switch is off")

    def test_an_unread_store_starts_nothing(self):
        with realm() as out:
            broken = mock.Mock(side_effect=ValueError("no rows"))
            with (
                mock.patch.object(bridge, "_memo_read", broken),
                self.assertLogs(bridge.log, "ERROR"),
            ):
                self.assertEqual(run([head()]), {"Zug": False})
            self.assertEqual(out.rows, {})

    def test_ground_the_head_keeps_dying_on_starts_none_and_ends_none(self):
        for memos, steps in ((None, False), (row(10), True)):
            with realm(memos, ground="Zug keeps dying in The Barrens") as out:
                self.assertEqual(run([head()]), {"Zug": steps})
                self.assertEqual(out.rows, memos or {})
                self.assertIsNone(bridge._HEAD_TRIP_DUE.get("Zug"))

    def test_ground_that_cannot_be_judged_starts_none(self):
        broken = mock.Mock(side_effect=KeyError("spot"))
        with realm() as out, self.assertLogs(bridge.log, "WARNING"):
            with mock.patch.object(guildjobs, "class_trip_hold", broken):
                self.assertEqual(run([head()]), {"Zug": False})
            self.assertEqual(out.rows, {})

    def test_the_ground_is_asked_with_the_passs_own_judgement(self):
        loop, facts = object(), {"death_loops": {}, "death_avoided": {"Zug": {17}}}
        facts["death_loops"]["Zug"] = loop
        with mock.patch.object(guildjobs, "class_trip_hold", return_value="") as asked:
            bridge._class_trip_hold(head(), object(), (), facts)
        self.assertEqual(asked.call_args.args[3:], (loop, {17}))

    def test_a_head_that_cannot_be_judged_starts_none_and_ends_none(self):
        broken = mock.Mock(side_effect=KeyError("spot"))
        for memos, steps in ((None, False), (row(10), True)):
            with realm(memos) as out, self.assertLogs(bridge.log, "WARNING"):
                with mock.patch.object(guildjobs, "class_move_need", broken):
                    self.assertEqual(run([head()]), {"Zug": steps})
                self.assertEqual(out.rows, memos or {})


HOLD = headtrip.HOLD_SOURCE
HELD = [("Zug", "farm", HOLD)]
FREED = [("Zug", "quest", headtrip.KIND)]


class ARaidOrderGoesFirst(unittest.TestCase):
    """The queue pass leaves a family on a trip out, so its own raid never gathers."""

    MC = {"keyword": "moltencore", "status": "queued"}
    OURS = {**MC, "source": mcorder.SOURCE}

    def test_an_ordered_raid_starts_no_trip_whoever_ordered_it(self):
        for raid in (
            {**self.MC, "source": "overseer:planner"},
            {"keyword": "ubrs", "status": "queued", "source": "overseer:spire"},
            self.OURS,
        ):
            with self.subTest(raid), realm(raid=raid) as out:
                self.assertEqual(run([head()]), {"Zug": False})
                self.assertEqual(out.rows, {})

    def test_a_dungeon_and_the_raid_of_another_family_hold_nothing(self):
        for raid in (
            {"keyword": "scholomance", "status": "queued"},
            {**self.MC, "family": "Grug"},
        ):
            with self.subTest(raid), realm(raid=raid):
                self.assertEqual(run([head()]), {"Zug": True})

    def test_a_raid_that_cannot_enter_yet_lets_the_head_go(self):
        for over in ({"parked": (7,)}, {"judged": False}):
            with self.subTest(over), realm(raid=self.OURS, **over):
                self.assertEqual(run([head()]), {"Zug": True})

    def test_a_head_across_the_sea_is_called_back_by_its_stone(self):
        kept = row(40, landed=NOW - 600, away=frozenset({"Zug"}))
        raid = {**self.MC, "source": "overseer:planner"}
        with realm(kept, need=headtrip.STEP, raid=raid) as out:
            self.assertEqual(run([head(map_id=1)]), {"Zug": False})
            self.assertEqual(
                only(out)["why"], "a raid musters, is inside or is ordered"
            )
            self.assertEqual(out.stones, [("Zug", headtrip.KIND)])

    def test_our_own_waiting_raid_is_not_judged_on_a_trip_and_calls_nobody(self):
        with realm(row(40), raid=self.OURS):
            self.assertEqual(run([head()]), {"Zug": True})
        with realm(row(40), raid={**self.OURS, "status": "active"}) as out:
            self.assertEqual(run([head()]), {"Zug": False})
            self.assertTrue(only(out)["ended"])


class TheHeadIsNotWalkedAway(unittest.TestCase):
    """Between two steps of a trip the module's quest drive took the head to another
    zone. The job `farm` stops that drive and the roaming and leaves the crossing."""

    def test_the_head_alone_is_held_from_the_start_and_still_steps(self):
        with realm() as out:
            self.assertEqual(run([head(), head("Zork", follows=True)])["Zug"], True)
            self.assertEqual(out.jobs, HELD)
        with realm(row(5), jobs={"Zug": "farm", "Zork": "quest"}, orders=[(HOLD, 4)]):
            self.assertEqual(run([head()]), {"Zug": True})

    def test_the_order_is_written_once_a_trip(self):
        for orders, wanted in (
            ([(HOLD, 1)], []),
            # Another order came after ours: that one stands.
            ([("web:overseer", 1), (HOLD, 3)], []),
            # Ours of an earlier trip.
            ([(headtrip.KIND, 200), (HOLD, 300)], HELD),
        ):
            with self.subTest(orders), realm(row(5), orders=orders) as out:
                run([head()])
                self.assertEqual(out.jobs, wanted)

    def test_the_end_gives_the_job_back(self):
        past = row(headtrip.WALL_MINUTES + 1)
        farm = {"Zug": "farm", "Zork": "quest"}
        for name, over in (
            ("the clock ran out", {"memos": past, "need": headtrip.NONE}),
            ("the trip's memo is gone", {"memos": {}, "need": headtrip.NONE}),
            (
                "the switch is off",
                {"memos": {}, "environ": {headtrip.ENV_SWITCH: "off"}},
            ),
        ):
            with (
                self.subTest(name),
                realm(jobs=farm, orders=[(HOLD, 9)], **over) as out,
            ):
                run([head()])
                self.assertEqual(out.jobs, FREED)

    def test_it_is_given_back_though_nobody_is_idle_and_the_book_is_unread(self):
        with realm(jobs={"Zug": "farm"}, orders=[(HOLD, 9)]) as out:
            facts = {"family_members": [head()], "class_book": None, "recent": ()}
            bridge._head_class_trips(facts, [], {"Zug": "in a run"})
            self.assertEqual(out.jobs, FREED)

    def test_it_is_given_back_though_the_trips_cannot_be_judged(self):
        broken = mock.patch.object(
            bridge, "_head_trip_facts", side_effect=KeyError("x")
        )
        past = row(headtrip.WALL_MINUTES + 1)
        with realm(past, jobs={"Zug": "farm"}, orders=[(HOLD, 9)]) as out, broken:
            with self.assertRaises(KeyError):
                run([head()])
            self.assertEqual(out.jobs, FREED)

    def test_a_walk_or_a_crossing_is_no_order_that_sets_the_job(self):
        # They carry kind='job' as well, and a trip writes them after its hold.
        sql, names = bridge._JOB_ORDERS_SQL, bridge._JOB_ORDER_MODES.split(",")
        self.assertIn("FIND_IN_SET(SUBSTRING_INDEX(command, ':', 1), %s)", sql)
        # Read through the function: two parameters, both plain text.
        conn = mock.MagicMock()
        cur = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [{"source": HOLD, "age": 5}]
        with mock.patch.object(bridge, "_connect", return_value=conn):
            self.assertEqual(bridge._job_orders("Zug"), [{"source": HOLD, "age": 5}])
        asked, params = cur.execute.call_args.args
        self.assertEqual(asked.count("%s"), len(params))
        self.assertTrue(all(isinstance(p, str) for p in params))
        for command in ("quest", "farm", "farm:mining", "town run", "raid:ubrs"):
            self.assertIn(command.split(":")[0], names)
        for command in (
            classquest.cross_command(1),
            "walk-to-spawn creature:1 max:2",
            "hunt-spawn creature:1",
        ):
            self.assertNotIn(command.split(":")[0], names)

    def test_a_job_that_is_not_our_order_is_left_alone(self):
        for jobs, orders in (
            ({"Zug": "farm"}, [("web:overseer", 1), (HOLD, 9)]),
            ({"Zug": "farm"}, []),
            ({"Zug": "farm:mining"}, [(HOLD, 9)]),
            ({"Zug": "raid:ubrs"}, [("overseer:queue", 1), (HOLD, 9)]),
            # Given back a moment ago, not landed yet.
            ({"Zug": "farm"}, [(headtrip.KIND, 0), (HOLD, 9)]),
        ):
            with self.subTest(jobs=jobs, orders=orders):
                with realm(jobs=jobs, orders=orders, need=headtrip.NONE) as out:
                    run([head()])
                    self.assertEqual(out.jobs, [])

    def test_unread_trips_and_unread_orders_change_nothing(self):
        failed = bridge.pymysql.err.OperationalError()
        for name in ("_memo_read", "_job_orders"):
            with self.subTest(name), realm(jobs={"Zug": "farm"}) as out:
                with (
                    mock.patch.object(bridge, name, side_effect=failed),
                    mock.patch.object(bridge.log, "exception"),
                ):
                    run([head()])
                self.assertEqual(out.jobs, [])

    def test_no_pass_of_the_bridge_writes_over_the_hold(self):
        loop = types.SimpleNamespace(
            _farm_individual=mock.AsyncMock(), _farm_job_now=mock.AsyncMock()
        )
        solo = types.SimpleNamespace(key="Zug/Zork", family="Zug", solo=True)
        family = types.SimpleNamespace(key="Zug")
        for cohort in (family, solo, None):
            with (
                self.subTest(cohort),
                realm(row(5)),
                mock.patch.object(bridge.bonds, "head_of_family", return_value="Zug"),
                mock.patch.object(bridge, "_cohort_of", return_value="Zug"),
                mock.patch.object(bridge, "_jobs_of") as jobs_of,
            ):
                asyncio.run(bridge.Bridge._farm_once(loop, cohort))
                asyncio.run(bridge.Bridge._prof_loop_for(loop, "Zug", ["Zug"]))
                loop._farm_individual.assert_not_awaited()
                loop._farm_job_now.assert_not_awaited()
                jobs_of.assert_not_called()

    def test_other_families_and_a_family_without_a_trip_farm_on(self):
        for memos, key in ((row(5), "Grug"), ({}, "Zug")):
            with self.subTest(key), realm(memos):
                self.assertFalse(bridge._family_on_trip(types.SimpleNamespace(key=key)))


class TheFamilyWaits(unittest.TestCase):
    def held(self, trips, rows=(), writer="queue", memos=lambda *a, **k: {}):
        owner = types.SimpleNamespace(
            _operator_holds={}, _operator_hold_notice=operatorhold.Notice()
        )
        with (
            mock.patch.object(bridge, "_HEAD_TRIPS", trips),
            mock.patch.object(bridge.time, "time", return_value=NOW),
            mock.patch.object(bridge, "_fetch_operator_holds", lambda: list(rows)),
            mock.patch.object(bridge, "_memo_read", memos),
        ):
            cls = next(
                c
                for c in vars(bridge).values()
                if isinstance(c, type) and "_operator_held" in vars(c)
            )
            return asyncio.run(cls._operator_held(owner, {"Zug", "Grug"}, writer))

    def test_every_drive_of_that_family_alone_stands_down(self):
        trip = headtrip.Trip("Zug", "Zug", NOW - 60)
        for writer in (*operatorhold.DEFAULT_SCOPE, "farm", "craft"):
            with self.subTest(writer):
                self.assertEqual(self.held((trip,), writer=writer), {"Zug"})
        over = headtrip.Trip("Zug", "Zug", NOW - 60, ended=NOW - 1)
        self.assertEqual(self.held((over,), writer="farm"), set())

    def test_the_hold_lapses_though_nobody_ended_the_trip(self):
        self.assertEqual(
            self.held((headtrip.Trip("Zug", "Zug", NOW - 150 * 60),)), set()
        )
        self.assertEqual(self.held(None), set())

    def test_the_trip_under_way_is_named_for_the_town_slot(self):
        trip = headtrip.Trip("Zug", "Zug", NOW - 60)
        for trips, heads in (
            ((trip,), {"Zug": "Zug"}),
            ((dataclasses.replace(trip, ended=NOW),), {}),
            (None, {}),
        ):
            with (
                mock.patch.object(bridge, "_HEAD_TRIPS", trips),
                mock.patch.object(bridge.time, "time", return_value=NOW),
            ):
                self.assertEqual(bridge._heads_on_trip(), heads)

    def test_a_restart_holds_the_family_from_the_first_ask(self):
        trip = headtrip.Trip("Zug", "Zug", NOW - 60)

        def memos(kind, strict=False):
            self.assertEqual((kind, strict), (headtrip.KIND, True))
            return {trip.subject: (trip.value(), trip.began)}

        for writer in operatorhold.DEFAULT_SCOPE:
            with self.subTest(writer):
                self.assertEqual(self.held(None, writer=writer, memos=memos), {"Zug"})

    def test_an_unread_store_holds_nobody_and_is_asked_again(self):
        asked = []

        def fails(*_args, **_kwargs):
            asked.append(1)
            raise bridge.pymysql.err.OperationalError(2013, "lost")

        with self.assertLogs(bridge.log, "ERROR"):
            self.assertEqual(self.held(None, memos=fails), set())
            self.assertEqual(self.held(None, memos=fails), set())
        self.assertEqual(len(asked), 2)

    def test_the_operators_own_row_wins_and_the_line_names_the_trip(self):
        trip = headtrip.Trip("Zug", "Zug", NOW - 60)
        with mock.patch.object(bridge, "_HEAD_TRIPS", (trip,)):
            hold = bridge._trip_operator_holds(NOW)["zug"]
        said = operatorhold.line("queue", "Zug's family", hold)
        self.assertIn("held: Zug is on its class quest trip", said)
        self.assertNotIn("operator", said)


class TheErrandWaits(unittest.TestCase):
    def start(self, trips, memos=lambda *a, **k: {}):
        cls = next(
            c
            for c in vars(bridge).values()
            if isinstance(c, type) and "_town_errand_start" in vars(c)
        )
        read = mock.Mock(side_effect=LookupError("the errand went on"))
        with (
            mock.patch.object(bridge, "_HEAD_TRIPS", trips),
            mock.patch.object(bridge.time, "time", return_value=NOW),
            mock.patch.object(bridge, "_fetch_gearup_facts", read),
            mock.patch.object(bridge, "_memo_read", memos),
        ):
            return asyncio.run(
                cls._town_errand_start(
                    None, "state", ["Zork", "Zug"], "Zug", False, 1.0, ""
                )
            )

    def test_no_town_run_starts_under_a_trip_and_one_does_without(self):
        trip = headtrip.Trip("Zug", "Zug", NOW - 60)
        self.assertEqual(self.start((trip,)), "state")
        for trips in (None, (dataclasses.replace(trip, ended=NOW),)):
            with self.assertRaises(LookupError):
                self.start(trips)

    def test_a_fresh_process_reads_the_trip_before_an_errand_starts(self):
        trip = headtrip.Trip("Zug", "Zug", NOW - 60)
        kept = {trip.subject: (trip.value(), trip.began)}
        self.assertEqual(self.start(None, lambda *a, **k: kept), "state")

        def fails(*_args, **_kwargs):
            raise bridge.pymysql.err.OperationalError(2013, "lost")

        with self.assertLogs(bridge.log, "ERROR"):
            self.assertEqual(self.start(None, fails), "state")


def queue_pass(move):
    """One family's queue step whose decision is `move`; the moves it applied."""
    cls = next(
        c
        for c in vars(bridge).values()
        if isinstance(c, type) and "_campaign_queue_family_once" in vars(c)
    )
    owner = types.SimpleNamespace(
        _claims=mock.Mock(),
        _activity_holds=lambda _key: "",
        _log_waiting_for_pass=mock.Mock(),
    )
    fams = {"Zug": {"leader": {}, "names": ["Zork", "Zug"]}}
    applied = mock.Mock(return_value="done")
    with (
        mock.patch.object(bridge.campaignqueue, "step", return_value=move),
        mock.patch.object(bridge, "_pass_completed", return_value=False),
        mock.patch.object(bridge, "_apply_queue_move", applied),
    ):
        rows = [{"family": "Zug", "keyword": "dire-maul-north", "status": "queued"}]
        asyncio.run(cls._campaign_queue_family_once(owner, "Zug", rows, fams, set()))
    return [c.args[0] for c in applied.call_args_list]


class TheTripGoesFirst(unittest.TestCase):
    ERRAND = {n: familyclass.ON_ERRAND for n in ("Zork", "Zug")}

    def move(self, source="overseer:planner", start=434):
        return bridge.campaignqueue.Move(
            start=start, keyword="dire-maul-north", wanted=4, order_source=source
        )

    def test_the_next_dungeon_waits_and_the_errand_is_the_last(self):
        with realm(source="overseer:planner") as out:
            # Zork's full bags are no matter: the head's own alone are asked.
            every = [head(), head("Zork", follows=True, free_slots=0)]
            with self.assertLogs(bridge.log, "INFO") as said:
                run([], self.ERRAND, every=every)
            self.assertIn("no trip: Zug waits: the member is on", said.output[-1])
            self.assertEqual(out.rows, {})
            self.assertTrue(bridge._on_head_trip(["Zork", "Zug"]))
            self.assertFalse(bridge._on_head_trip(["Grug"]))
            with self.assertLogs(bridge.log, "INFO") as said:
                self.assertEqual(queue_pass(self.move()), [])
            self.assertIn("until Zug has made its class quest trip", said.output[-1])
            # The errand is over: the trip starts, and nothing is due any more.
            self.assertTrue(run(every, every=every)["Zug"])

    def test_a_raid_a_person_and_a_run_under_way_do_not_wait(self):
        with realm(source="overseer:planner"):
            run([], self.ERRAND, every=[head()])
            for move in (
                self.move("overseer:spire"),
                self.move("web:talk"),
                self.move(start=0),
            ):
                with self.subTest(move):
                    self.assertEqual(queue_pass(move), [move])

    def test_the_family_runs_again_when_the_minutes_are_over(self):
        move, minutes = self.move(), headtrip.RESERVE_MINUTES * 60
        with realm(source="overseer:planner"):
            for after, applied in (
                (0, []),
                (minutes - 1, []),
                (minutes, [move]),
                (headtrip.DAY_SECONDS - 1, [move]),
                (headtrip.DAY_SECONDS, []),
            ):
                with (
                    self.subTest(after),
                    mock.patch.object(bridge.time, "time", return_value=NOW + after),
                ):
                    run([], self.ERRAND, every=[head()])
                    self.assertEqual(queue_pass(move), applied)

    def at(self, minutes, holds=None):
        """A new process's first pass, `minutes` after the first thing held."""
        now = NOW + minutes * 60
        with (
            mock.patch.object(bridge.time, "time", return_value=now),
            mock.patch.object(bridge, "_HEAD_TRIP_HELD", None),
            mock.patch.object(bridge, "_HEAD_TRIP_DUE", {}),
        ):
            run([], holds or self.ERRAND, every=[head()])
            errand = bridge._on_head_trip(["Zug"])
            return errand, queue_pass(self.move()) == []

    def test_a_restart_begins_no_new_clock_and_one_clock_holds_both(self):
        with realm(source="overseer:planner") as out:
            self.assertEqual(self.at(0), (True, True))
            self.assertEqual(out.clocks, {"Zug": ({}, NOW)})
            self.assertEqual(self.at(80), (True, True))
            self.assertEqual(self.at(95), (False, False))
            self.assertEqual(self.at(24 * 60 - 1), (False, False))
            self.assertEqual(out.clocks, {"Zug": ({}, NOW)})

    def test_asking_for_a_window_begins_no_clock(self):
        """A follower's window (classwindow.py) stays shut for a ready head, inside
        its minutes and no longer."""
        with realm(source="overseer:planner") as out:
            run([], self.ERRAND, every=[head()])
            self.assertTrue(bridge._head_goes_first(["Zug"]))
            self.assertEqual((out.clocks, bridge._HEAD_TRIP_HELD), ({}, {}))
            self.assertTrue(bridge._on_head_trip(["Zug"]))
            with mock.patch.object(bridge.time, "time", return_value=NOW + 91 * 60):
                run([], self.ERRAND, every=[head()])
                self.assertFalse(bridge._head_goes_first(["Zug"]))

    def test_a_follower_on_its_class_walk_lets_the_errand_start(self):
        """The head is due and not ready, so its minutes are not used up."""
        walk = bridge.classwindow.Trip(
            "Zork", "Zug", "after a run", bridge.time.monotonic() + 600, NOW
        )
        with (
            mock.patch.object(bridge, "_CLASS_TRIPS", {"Zork": walk}),
            mock.patch.object(bridge.classwindow, "over", return_value=False),
            realm(source="overseer:planner") as out,
        ):
            run([], self.ERRAND, every=[head()])
            self.assertFalse(bridge._on_head_trip(["Zug"]))
            self.assertEqual(out.clocks, {})
            self.assertEqual(bridge._HEAD_TRIP_DUE["Zug"].name, "Zug")

    def test_the_errand_alone_begins_the_clock_and_ends_with_it(self):
        with realm(source="overseer:planner") as out:
            run([], self.ERRAND, every=[head()])
            self.assertEqual(out.clocks, {})
            self.assertTrue(bridge._on_head_trip(["Zug"]))
            self.assertEqual(out.clocks, {"Zug": ({}, NOW)})
            with mock.patch.object(bridge.time, "time", return_value=NOW + 91 * 60):
                run([], self.ERRAND, every=[head()])
                self.assertFalse(bridge._on_head_trip(["Zug"]))

    def test_a_head_kept_by_more_than_an_errand_lets_the_errand_start(self):
        with realm(source="overseer:planner") as out:
            for holds in ({"Zug": "live dungeon status could not be read"}, {}):
                with self.subTest(holds):
                    run([], holds, every=[head()])
                    self.assertFalse(bridge._on_head_trip(["Zug"]))
            self.assertEqual(out.clocks, {})

    def test_unread_clocks_hold_nothing(self):
        with realm(source="overseer:planner"):
            run([], self.ERRAND, every=[head()])
            broken = mock.Mock(side_effect=ValueError("no rows"))
            with (
                mock.patch.object(bridge, "_HEAD_TRIP_HELD", None),
                mock.patch.object(bridge, "_memo_read", broken),
                self.assertLogs(bridge.log, "ERROR"),
            ):
                run([], self.ERRAND, every=[head()])
                self.assertFalse(bridge._on_head_trip(["Zug"]))
                self.assertEqual(len(queue_pass(self.move())), 1)

    def test_the_switch_holds_nothing(self):
        with realm(environ={headtrip.ENV_SWITCH: "off"}):
            run([], self.ERRAND, every=[head()])
            self.assertFalse(bridge._on_head_trip(["Zug"]))
            self.assertEqual(len(queue_pass(self.move())), 1)

    def test_a_head_that_is_not_ready_lets_its_family_go_to_town(self):
        with realm(source="overseer:planner"):
            run([], self.ERRAND, every=[head(free_slots=0)])
            self.assertFalse(bridge._on_head_trip(["Zug"]))
            self.assertEqual(queue_pass(self.move()), [])


class TheSpireSaysWho(unittest.TestCase):
    def test_the_line_names_what_holds_the_family(self):
        cls = next(
            c
            for c in vars(bridge).values()
            if isinstance(c, type) and "_say_spire_held" in vars(c)
        )
        trip = headtrip.Trip("Zug", "Zug", NOW - 60)
        own = operatorhold.Hold("Zug", "drives by hand")
        for holds, words in (
            ({}, "held by a class quest trip, .*Zug is on its class quest trip"),
            ({"zug": own}, "held by the operator, .*drives by hand"),
        ):
            said = mock.Mock()
            with (
                mock.patch.object(bridge, "_HEAD_TRIPS", (trip,)),
                mock.patch.object(bridge.time, "time", return_value=NOW),
                mock.patch.object(bridge, "_spire_say", said),
            ):
                owner = types.SimpleNamespace(_operator_holds=holds)
                cls._say_spire_held(owner, {"Zug"})
            self.assertRegex(said.call_args.args[1], words)


class Need(unittest.TestCase):
    def need(self, kind, **over):
        move = kind and classquest.Move(kind, 1719, 1, None, "goes for The Affray")
        with mock.patch.object(guildjobs, "_class_move", return_value=(move, [])):
            return guildjobs.class_move_need(head(**over), object(), ())

    def test_what_the_next_move_asks_for(self):
        for kind, need in (
            (classquest.CROSS, headtrip.SAIL),
            (classquest.TAKE, headtrip.STEP),
            (classquest.HUNT, headtrip.STEP),
            (classquest.USE, headtrip.STEP),
            (classquest.TURN_IN, headtrip.STEP),
            (classquest.ISLE_ORB, headtrip.NONE),
            (classquest.BLOCKED, headtrip.NONE),
            (None, headtrip.NONE),
        ):
            with self.subTest(kind):
                self.assertEqual(self.need(kind), need)

    def test_an_unread_place_ends_no_trip(self):
        self.assertEqual(self.need(None, map_id=None), headtrip.UNREAD)


class TheStep(unittest.TestCase):
    def test_a_head_on_its_trip_may_hunt_and_cross_and_another_may_not(self):
        for kind in (classquest.HUNT, classquest.CROSS):
            move = classquest.Move(kind, 1719, 1, None, "goes for The Affray", to_map=1)
            for trip in (False, True):
                made = []
                with (
                    mock.patch.object(guildjobs, "_class_early", return_value=None),
                    mock.patch.object(
                        guildjobs, "_class_move", return_value=(move, [])
                    ),
                    mock.patch.object(
                        guildjobs,
                        "_class_move_step",
                        lambda *_a, made=made, **_k: (made.append(1), (None, "", ""))[
                            1
                        ],
                    ),
                ):
                    m = dataclasses.replace(head(), class_trip=trip)
                    _s, _d, note = guildjobs.class_step(m, object(), (), 0)
                with self.subTest(kind=kind, trip=trip):
                    self.assertEqual(bool(made), trip)
                    self.assertEqual(familyclass.NOT_A_GAP_STEP in note, not trip)


if __name__ == "__main__":
    unittest.main()
