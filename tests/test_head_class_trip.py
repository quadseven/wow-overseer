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
):
    """The bridge with its reads replaced; yields what it wrote: the memo rows, the
    job orders and the hearthstone orders."""
    rows = dict(memos or {})
    out = types.SimpleNamespace(rows=rows, jobs=[], stones=[])
    roster = [{"name": n, "family": "Zug", "job": jobs} for n in ("Zug", "Zork")]
    answers = {
        headtrip.LAST_RUN_SQL: [{"leader_name": "Zug", "idle": 60}],
        bridge._RAID_AT_WORK_SQL: [{"name": n} for n in seated],
    }
    queue = [{"family": "Zug", "source": source}]
    conn = mock.MagicMock()
    cur = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
    cur.fetchall.side_effect = lambda: answers.get(cur.execute.call_args.args[0], queue)

    def upsert(kind, subject, value, since, _expires):
        assert kind == headtrip.KIND
        rows[subject] = (value, since)

    with (
        mock.patch.object(bridge, "_HEAD_TRIPS", None),
        mock.patch.object(bridge, "_connect", return_value=conn),
        mock.patch.object(bridge, "_fetch_queue_roster", return_value=roster),
        mock.patch.object(bridge, "_memo_read", lambda *_a, **_k: dict(rows)),
        mock.patch.object(bridge, "_memo_upsert", upsert),
        mock.patch.object(bridge, "_insert_job", lambda *a: out.jobs.append(a)),
        mock.patch.object(bridge, "_insert_hearth", lambda *a: out.stones.append(a)),
        mock.patch.object(bridge, "_mustering_raid_seats", return_value=muster),
        mock.patch.object(guildjobs, "class_move_need", return_value=need),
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
            self.assertEqual((out.jobs, out.stones), ([], []))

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
            self.assertEqual(out.jobs, [])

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
            self.assertEqual(only(out)["ended"], NOW)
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

    def test_a_head_that_cannot_be_judged_starts_none_and_ends_none(self):
        broken = mock.Mock(side_effect=KeyError("spot"))
        for memos, steps in ((None, False), (row(10), True)):
            with realm(memos) as out, self.assertLogs(bridge.log, "WARNING"):
                with mock.patch.object(guildjobs, "class_move_need", broken):
                    self.assertEqual(run([head()]), {"Zug": steps})
                self.assertEqual(out.rows, memos or {})


class TheFamilyWaits(unittest.TestCase):
    def held(self, trips, rows=(), writer="queue"):
        owner = types.SimpleNamespace(
            _operator_holds={}, _operator_hold_notice=operatorhold.Notice()
        )
        with (
            mock.patch.object(bridge, "_HEAD_TRIPS", trips),
            mock.patch.object(bridge.time, "time", return_value=NOW),
            mock.patch.object(bridge, "_fetch_operator_holds", lambda: list(rows)),
        ):
            cls = next(
                c
                for c in vars(bridge).values()
                if isinstance(c, type) and "_operator_held" in vars(c)
            )
            return asyncio.run(cls._operator_held(owner, {"Zug", "Grug"}, writer))

    def test_every_drive_of_that_family_alone_stands_down(self):
        trip = headtrip.Trip("Zug", "Zug", NOW - 60)
        for writer in operatorhold.DEFAULT_SCOPE:
            with self.subTest(writer):
                self.assertEqual(self.held((trip,), writer=writer), {"Zug"})
        self.assertEqual(self.held((trip,), writer="farm"), set())

    def test_the_hold_lapses_though_nobody_ended_the_trip(self):
        self.assertEqual(
            self.held((headtrip.Trip("Zug", "Zug", NOW - 150 * 60),)), set()
        )
        self.assertEqual(self.held(None), set())

    def test_the_operators_own_row_wins_and_the_line_names_the_trip(self):
        trip = headtrip.Trip("Zug", "Zug", NOW - 60)
        with mock.patch.object(bridge, "_HEAD_TRIPS", (trip,)):
            hold = bridge._trip_operator_holds(NOW)["zug"]
        said = operatorhold.line("queue", "Zug's family", hold)
        self.assertIn("held: Zug is on its class quest trip", said)
        self.assertNotIn("operator", said)


class TheErrandWaits(unittest.TestCase):
    def start(self, trips):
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
