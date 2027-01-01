"""One head a family makes its class quest trip between runs (#4431)."""

import dataclasses
import json
import unittest
from unittest import mock

import headtrip as ht

NOW = 1_800_000_000.0
MIN = 60.0


def head(name="Zug", family="Zug", **over):
    base = dict(
        level=60,
        free_slots=3,
        seated=True,
        tank=True,
        need=ht.SAIL,
        idle_minutes=30.0,
        map_id=0,
    )
    return ht.Head(name, family, **{**base, **over})


def trip(name="Zug", family="Zug", ago=10, **over):
    return ht.Trip(name, family, NOW - ago * MIN, **{"home": 0, **over})


class Start(unittest.TestCase):
    def why(self, h, trips=(), raid=False, person=False):
        return ht.refusal(h, list(trips), NOW, raid, person)

    def test_a_head_at_every_edge_may_start(self):
        self.assertEqual(self.why(head()), "")
        self.assertEqual(self.why(head(need=ht.STEP)), "")

    def test_each_rail_holds_alone(self):
        for over, word in (
            ({"name": "Grug"}, "first trip is read"),
            ({"level": 59}, "level 59"),
            ({"seated": False}, "no seat"),
            ({"need": ht.NONE}, "owes no"),
            ({"need": ht.UNREAD}, "owes no"),
            ({"map_id": None}, "owes no"),
            ({"free_slots": 2}, "sells first"),
            ({"free_slots": None}, "unread"),
            ({"idle_minutes": 29.0}, "29 minutes ago"),
            ({"idle_minutes": None}, "not read"),
            ({"follows": True}, "follows its leader"),
            ({"ground": "Zug keeps dying in The Barrens"}, "waits: Zug keeps dying"),
        ):
            with self.subTest(over):
                self.assertIn(word, self.why(head(**over)))
        self.assertIn("raid musters", self.why(head(), raid=True))
        self.assertIn("person's order", self.why(head(), person=True))

    def test_one_trip_that_landed_is_read_before_the_next(self):
        made = {"ended": NOW, "gained": frozenset({1719})}
        done = trip(ago=6 * 24 * 60, landed=NOW - 6 * 86400, **made)
        self.assertIn("read before", self.why(head(), [done]))
        old = trip(ago=7 * 24 * 60, landed=NOW - 7 * 86400, **made)
        self.assertEqual(self.why(head(), [old]), "")

    def test_a_landed_trip_that_handed_in_nothing_is_tried_twice_a_day(self):
        one, two = (trip(ago=m, ended=NOW, landed=NOW - 60) for m in (300, 600))
        self.assertEqual(self.why(head(), [one]), "")
        self.assertIn("the most a day", self.why(head(), [one, two]))

    def test_the_third_landed_trip_that_handed_in_nothing_is_the_last_of_the_week(self):
        def landed(days, **over):
            began = {"ago": days * 24 * 60, "landed": NOW - days * 86400 + 60}
            return trip(**{**began, "ended": NOW, **over})

        week = [landed(1), landed(3), landed(6)]
        self.assertIn("on 3 trips in 7 days", self.why(head(), week))
        self.assertIsNone(ht.due([head()], week, NOW, free=("Zug",)).get("Zug"))
        for name, other in (
            ("the first is seven days old", landed(7)),
            ("one never landed", landed(6, landed=0.0)),
            ("one was another head's", landed(6, name="Grug", family="Grug")),
        ):
            with self.subTest(name):
                self.assertEqual(self.why(head(), [*week[:2], other]), "")

    def test_a_trip_that_never_landed_is_tried_twice_a_day(self):
        two = [trip(ago=300, ended=NOW), trip(ago=600, ended=NOW)]
        self.assertIn("the most a day", self.why(head(), two))
        two[1] = trip(ago=24 * 60, ended=NOW)
        self.assertEqual(self.why(head(), two), "")

    def test_one_a_family_and_tanks_first(self):
        heads = [head("Amage", tank=False), head(), head("Other", "Other")]
        with mock.patch.object(ht, "WHO", ("Amage", "Zug", "Other")):
            begun, refused = ht.start(
                heads, [], NOW, {"Zug": {1718}}, persons=("Other",)
            )
        self.assertEqual([(t.name, t.home) for t in begun], [("Zug", 0)])
        self.assertEqual(begun[0].done, frozenset({1718}))
        self.assertIn("Zug of its family is on a trip", refused["Amage"])
        self.assertIn("person", refused["Other"])


class First(unittest.TestCase):
    """The trip goes before the planner's next dungeon."""

    def due(self, h, trips=(), **over):
        over = {"free": ("Zug",), **over}
        return ht.due([h], list(trips), NOW, **over).get("Zug")

    def test_a_head_that_only_waits_out_a_town_errand_is_ready(self):
        self.assertEqual(self.due(head()), ht.Due("Zug", NOW, True))

    def test_what_passes_keeps_it_due_but_not_ready(self):
        for h, over in (
            (head(free_slots=0), {}),
            (head(free_slots=None), {}),
            (head(idle_minutes=2.0), {}),
            (head(), {"raids": ("Zug",)}),
            (head(), {"free": ()}),
        ):
            with self.subTest(h=h, over=over):
                self.assertEqual(self.due(h, **over), ht.Due("Zug", NOW, False))

    def test_who_makes_no_trip_holds_no_dungeon(self):
        for h in (
            head("Grug"),
            head(level=59),
            head(seated=False),
            head(need=ht.NONE),
            head(need=ht.UNREAD),
            head(follows=True),
            head(ground="Zug keeps dying in The Barrens"),
        ):
            with self.subTest(h=h):
                self.assertIsNone(self.due(h))
        self.assertIsNone(self.due(head(), persons=("Zug",)))

    def test_one_start_a_day_holds_the_queue_and_a_landed_trip_a_week(self):
        self.assertIsNone(self.due(head(), [trip(ago=1439, ended=NOW)]))
        self.assertIsNotNone(self.due(head(), [trip(ago=1440, ended=NOW)]))
        landed = {"ago": 1440, "ended": NOW, "landed": NOW - 86000}
        self.assertIsNotNone(self.due(head(), [trip(**landed)]))
        made = trip(**landed, gained=frozenset({1719}))
        self.assertIsNone(self.due(head(), [made]))

    def test_only_the_overseers_own_dungeons_wait(self):
        own = {"overseer:%s" % w for w in ("planner", "jev", "stepdown", "idle-quest")}
        self.assertEqual(ht.PLANNED, own)

    def test_the_wait_has_an_end(self):
        def waits(since, at=NOW):
            return ht.holds_back(ht.Due("Zug", at), since, NOW)

        self.assertFalse(ht.holds_back(None, None, NOW))
        self.assertTrue(waits(NOW - ht.RESERVE_MINUTES * MIN + 1))
        self.assertFalse(waits(NOW - ht.RESERVE_MINUTES * MIN))
        self.assertTrue(waits(None, NOW - ht.DUE_SECONDS + 1))
        self.assertFalse(waits(None, NOW - ht.DUE_SECONDS))


class Bound(unittest.TestCase):
    def test_the_hold_ends_by_itself_at_the_wall(self):
        self.assertIn("Zug", ht.live([trip(ago=149)], NOW))
        self.assertEqual(ht.live([trip(ago=150)], NOW), {})
        self.assertEqual(ht.live([trip(ended=NOW)], NOW), {})

    def test_the_minutes_count_from_the_landing(self):
        self.assertEqual(ht.over(trip(ago=129), NOW), "")
        self.assertEqual(ht.over(trip(ago=120, landed=NOW - 89 * MIN), NOW), "")
        late = trip(ago=120, landed=NOW - 90 * MIN)
        self.assertIn("90 minutes on the ground", ht.over(late, NOW))
        self.assertEqual(ht.over(late, NOW, minutes=100), "")
        self.assertIn("130 of its 150", ht.over(trip(ago=130), NOW))

    def test_what_ends_the_work(self):
        for kw, word in (
            ({"on": False}, "switch"),
            ({"raid": True}, "raid"),
            ({"need": ht.NONE}, "no class"),
            ({"person": True}, "person"),
        ):
            with self.subTest(kw):
                self.assertIn(word, ht.over(trip(), NOW, **kw))
        for need in (ht.SAIL, ht.STEP, ht.UNREAD):
            self.assertEqual(ht.over(trip(), NOW, need=need), "")

    def test_a_persons_order_ends_no_trip_that_has_sailed(self):
        for t in (trip(landed=NOW), trip(away=frozenset({"Zug"}))):
            self.assertEqual(ht.over(t, NOW, person=True), "")
        followers_only = trip(away=frozenset({"Oz"}))
        self.assertIn("person", ht.over(followers_only, NOW, person=True))

    def test_the_switch(self):
        self.assertTrue(ht.enabled({}))
        self.assertTrue(ht.enabled({"HEAD_CLASS_TRIPS": "120"}))
        self.assertFalse(ht.enabled({"HEAD_CLASS_TRIPS": "off"}))
        for raw, minutes in (
            ("", 90),
            ("120", 120),
            ("on", 90),
            ("1", 90),
            ("999", 150),
        ):
            with self.subTest(raw):
                self.assertEqual(ht.work_minutes({"HEAD_CLASS_TRIPS": raw}), minutes)


class TheWay(unittest.TestCase):
    def test_what_is_seen_is_said_once(self):
        t, lines = ht.seen(trip(), NOW, {"Zug": 1, "Oz": 0, "Uzza": None}, ht.STEP)
        self.assertEqual((t.away, t.landed), (frozenset({"Zug"}), NOW))
        self.assertIn("Zug is on map 1 after 10 minutes", lines[0])
        self.assertIn("on the ground of its quest", lines[1])
        self.assertEqual(ht.seen(t, NOW, {"Zug": 1, "Oz": 0}, ht.STEP), (t, []))
        t, lines = ht.seen(t, NOW, {"Zug": 0}, ht.STEP)
        self.assertEqual(t.away, frozenset())
        self.assertIn("Zug is back on map 0", lines[0])

    def test_a_head_still_to_sail_has_not_landed(self):
        t, _lines = ht.seen(trip(), NOW, {"Zug": 0}, ht.SAIL)
        self.assertEqual(t.landed, 0.0)

    def test_a_head_away_turns_home_by_its_stone_and_ends_when_all_are_back(self):
        out = trip(away=frozenset({"Zug", "Oz"}), landed=NOW - MIN)
        t, stone = ht.judge(out, NOW, need=ht.NONE)
        self.assertEqual((t.back, t.ended, stone), (NOW, 0.0, True))
        again, stone = ht.judge(t, NOW + 239, need=ht.STEP)
        self.assertEqual((again, stone), (t, False))
        self.assertTrue(ht.judge(t, NOW + 240, need=ht.STEP)[1])
        head_home = dataclasses.replace(t, away=frozenset({"Oz"}))
        self.assertEqual(ht.judge(head_home, NOW + 600), (head_home, False))
        all_home = dataclasses.replace(t, away=frozenset())
        end, stone = ht.judge(all_home, NOW + 900)
        self.assertEqual((end.ended, stone), (NOW + 900, False))
        self.assertIn("no class quest step", end.why)

    def test_a_trip_that_never_left_ends_at_once(self):
        t, stone = ht.judge(trip(), NOW, on=False)
        self.assertEqual((t.ended, stone), (NOW, False))

    def test_a_run_and_the_wall_end_a_trip_wherever_it_is(self):
        out = trip(ago=150, away=frozenset({"Zug"}))
        for kw in ({}, {"in_run": True}):
            t, stone = ht.judge(out, NOW, **kw)
            self.assertEqual((t.ended, stone), (NOW, False))
        self.assertIn("not back: Zug", ht.end_line(ht.closed(t, ())))


class Kept(unittest.TestCase):
    def test_a_trip_comes_back_from_its_memo_row(self):
        for t in (
            trip(done=frozenset({1718}), home=None),
            trip(
                home=0,
                landed=NOW,
                back=NOW,
                stone=NOW,
                away=frozenset({"Oz"}),
                ended=NOW,
                why="x",
                gained=frozenset({1719}),
            ),
        ):
            row = {t.subject: (json.loads(json.dumps(t.value())), t.began)}
            self.assertEqual(ht.from_memos(row), [t])

    def test_the_end_line_names_what_was_handed_in(self):
        t = trip(ago=50, done=frozenset({1718}), ended=NOW, why="done")
        self.assertIn("50 minutes", ht.end_line(ht.closed(t, {1718, 1719})))
        self.assertIn("handed in: 1719;", ht.end_line(ht.closed(t, {1718, 1719})))
        self.assertIn("handed in: none;", ht.end_line(ht.closed(t, {1718})))
        self.assertIn("at most 150 minutes", ht.start_line(t))


if __name__ == "__main__":
    unittest.main()
