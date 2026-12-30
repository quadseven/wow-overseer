"""A follower that cannot close on its held leader goes home by its own stone (#1261).

The module holds a leader still while a member walks back to it, for up to 1200s,
and that hold outranks the leader's errand. A member stuck in a lava pocket, or
refused every bearing 9,500 yards away, never arrives, so the family's errand
never starts. Pinned here: who counts as stranded, and when a stone is the exit.
The members and numbers are invented.
"""

import unittest

import hearthcast as hc
import situation
import strandhearth as sh

STATE = (
    "Oz|walking back to the leader|1180\nUzza|following|0\n"
    "Zrog|walking back to the leader|9521"
)
LEADER = {"map_id": 0, "pos_x": -7689.0, "pos_y": -1761.0}
BIND = situation.Point(0, -6651.0, -2150.0, 245.0)


class Parse(unittest.TestCase):
    def test_reads_member_state_and_yards(self):
        got = sh.parse_members_state(STATE)
        self.assertEqual(got["Oz"], ("walking back to the leader", 1180.0))
        self.assertEqual(got["Uzza"], ("following", 0.0))

    def test_a_row_without_a_number_has_no_yards(self):
        got = sh.parse_members_state("Uzza|following|another map\nbad")
        self.assertEqual(got["Uzza"], ("following", None))
        self.assertNotIn("bad", got)

    def test_empty(self):
        self.assertEqual(sh.parse_members_state(None), {})


class Observe(unittest.TestCase):
    def test_not_stranded_before_the_window(self):
        watch = {}
        states = sh.parse_members_state(STATE)
        self.assertEqual(sh.observe(watch, "Zug", states, 0.0), [])
        self.assertEqual(sh.observe(watch, "Zug", states, sh.STRAND_SECONDS - 1), [])

    def test_stranded_after_the_window_without_closing(self):
        watch = {}
        states = sh.parse_members_state(STATE)
        sh.observe(watch, "Zug", states, 0.0)
        self.assertEqual(
            sh.observe(watch, "Zug", states, sh.STRAND_SECONDS), ["Oz", "Zrog"]
        )

    def test_closing_five_yards_restarts_the_clock(self):
        watch = {}
        sh.observe(watch, "Zug", sh.parse_members_state(STATE), 0.0)
        nearer = STATE.replace("1180", "1170")
        sh.observe(watch, "Zug", sh.parse_members_state(nearer), 500.0)
        self.assertEqual(
            sh.observe(watch, "Zug", sh.parse_members_state(nearer), 700.0), ["Zrog"]
        )

    def test_a_few_yards_is_not_closing(self):
        watch = {}
        sh.observe(watch, "Zug", sh.parse_members_state(STATE), 0.0)
        jitter = STATE.replace("1180", "1177")
        got = sh.observe(
            watch, "Zug", sh.parse_members_state(jitter), sh.STRAND_SECONDS + 1
        )
        self.assertIn("Oz", got)

    def test_a_member_that_rejoined_is_forgotten(self):
        watch = {}
        sh.observe(watch, "Zug", sh.parse_members_state(STATE), 0.0)
        rejoined = STATE.replace("walking back to the leader|1180", "following|3")
        sh.observe(watch, "Zug", sh.parse_members_state(rejoined), 100.0)
        self.assertNotIn(("Zug", "Oz"), watch)

    def test_a_near_member_is_never_stranded(self):
        watch = {}
        near = "Oz|walking back to the leader|120"
        sh.observe(watch, "Zug", sh.parse_members_state(near), 0.0)
        self.assertEqual(
            sh.observe(watch, "Zug", sh.parse_members_state(near), 9999.0), []
        )


class FollowingFar(unittest.TestCase):
    """A member read "following" thousands of yards out is stranded too."""

    FAR = "Oz|following|3228\nUzza|following|2"

    def test_a_far_following_member_is_stranded_after_the_window(self):
        watch = {}
        states = sh.parse_members_state(self.FAR)
        sh.observe(watch, "Zug", states, 0.0)
        self.assertEqual(sh.observe(watch, "Zug", states, sh.STRAND_SECONDS), ["Oz"])

    def test_a_still_following_member_inside_the_foot_limit_is_stranded(self):
        """wow-overseer#3731, read live 2026-12-12 03:28 to 03:55 UTC: the module
        read Ot, Utta and Trog "following" at 341, 772 and 1050 yards, and
        none of them moved. Under the 1500 yard floor the watch dropped them
        every pass ("watching 1"), so none was ever stranded, hearthed or
        fetched, and the family sat at the bag floor with no vendor in reach.
        """
        watch = {}
        states = sh.parse_members_state(
            "Ot|following|341\nUtta|following|772\nTrog|following|1050"
        )
        sh.observe(watch, "Tug", states, 0.0)
        self.assertEqual(
            sh.observe(watch, "Tug", states, sh.STRAND_SECONDS), ["Ot", "Trog", "Utta"]
        )

    def test_a_following_member_inside_min_yards_is_never_stranded(self):
        watch = {}
        states = sh.parse_members_state("Oz|following|%d" % (sh.MIN_YARDS - 1))
        sh.observe(watch, "Zug", states, 0.0)
        self.assertEqual(sh.observe(watch, "Zug", states, 9999.0), [])
        self.assertEqual(watch, {})

    def test_a_far_following_member_that_closes_is_not_stranded(self):
        watch = {}
        sh.observe(watch, "Zug", sh.parse_members_state("Oz|following|3228"), 0.0)
        closing = sh.parse_members_state("Oz|following|2800")
        self.assertEqual(sh.observe(watch, "Zug", closing, sh.STRAND_SECONDS), [])

    def test_the_clock_survives_the_module_changing_its_word(self):
        watch = {}
        sh.observe(watch, "Zug", sh.parse_members_state("Oz|following|3228"), 0.0)
        held = sh.parse_members_state(
            "Oz|held where it stands, too far to walk back|3228"
        )
        sh.observe(watch, "Zug", held, 300.0)
        again = sh.parse_members_state("Oz|following|3228")
        self.assertEqual(sh.observe(watch, "Zug", again, sh.STRAND_SECONDS), ["Oz"])


def able(**over):
    facts = {"stone": True, "cooldown": 0.0, "alive": True}
    facts.update(over)
    return hc.Member(
        name="Oz",
        at={"map_id": 0, "pos_x": -7636.0, "pos_y": -759.0},
        bind=facts.pop("bind", BIND),
        **facts,
    )


class Exit(unittest.TestCase):
    def test_stone_lands_nearer_the_leader(self):
        self.assertEqual(sh.why_not(able(), LEADER, 1180.0), "")

    def test_no_stone_dead_cooldown_or_unread_hold(self):
        self.assertEqual(sh.why_not(able(stone=False), LEADER, 1180.0), hc.NO_STONE)
        self.assertEqual(sh.why_not(able(alive=False), LEADER, 1180.0), hc.DEAD)
        self.assertEqual(
            sh.why_not(able(cooldown=60.0), LEADER, 1180.0), hc.ON_COOLDOWN
        )
        self.assertEqual(sh.why_not(able(stone=None), LEADER, 1180.0), hc.STONE_UNREAD)

    def test_a_bind_on_another_map_is_no_exit(self):
        far = hc.Member(
            name="Oz",
            at={"map_id": 0, "pos_x": 0.0, "pos_y": 0.0},
            bind=situation.Point(1, 0.0, 0.0, 0.0),
            stone=True,
            cooldown=0.0,
            alive=True,
        )
        self.assertEqual(sh.why_not(far, LEADER, 1180.0), hc.BOUND_ELSEWHERE)

    def test_a_bind_much_farther_than_the_member_is_no_exit(self):
        self.assertEqual(sh.why_not(able(), LEADER, 700.0), sh.NO_NEARER)

    def test_no_bind_is_no_exit(self):
        m = hc.Member(
            name="Oz", at=None, bind=None, stone=True, cooldown=0.0, alive=True
        )
        self.assertEqual(sh.why_not(m, LEADER, 1180.0), hc.BOUND_ELSEWHERE)


class LongStrand(unittest.TestCase):
    """A bind that lands farther than the member stands is never the exit.

    Read live on 2026-12-12 09:48: a member 1,073 yards from its held leader,
    not closing for 2,797 seconds (past LONG_STRAND_SECONDS), was hearthed
    anyway because its bind sat 7,000+ yards from the leader. The stone moved
    it 7,400 yards the wrong way and the module's own catch-up refused to walk
    it back ("past the 1500 yard line ... no flight carries it"), undoing a
    walk-back that was still closing and a fetch that had started seconds
    before."""

    def test_refused_before_the_long_strand(self):
        self.assertEqual(
            sh.why_not(able(), LEADER, 700.0, sh.LONG_STRAND_SECONDS - 1.0),
            sh.NO_NEARER,
        )

    def test_sent_after_the_long_strand(self):
        """Reversed by #3731: the same member 700 yards out at
        LONG_STRAND_SECONDS, once sent on its farther bind, is now refused,
        and no long-strand override is left to fire the stone. Live proof
        (2026-12-12 09:48): Ujja was hearthed from 1,073 to 8,541 yards from
        its leader, and the catch-up refused the walk back past 1,500."""
        self.assertEqual(
            sh.why_not(able(), LEADER, 700.0, sh.LONG_STRAND_SECONDS),
            sh.NO_NEARER,
        )
        self.assertFalse(hasattr(sh, "long_strand"))

    def test_the_live_read_refuses_at_1073_yards_and_2797_seconds(self):
        # The member stands 1,073 yards from its held leader; its bind sits on
        # the far side of the continent, 8,000 yards from the leader.
        far = able(bind=situation.Point(0, -138.0, -4351.0, 67.4))
        self.assertEqual(sh.why_not(far, LEADER, 1073.0, 2797.0), sh.NO_NEARER)

    def test_a_nearer_bind_is_not_called_a_long_strand(self):
        """The same member 1,180 yards out at LONG_STRAND_SECONDS still
        hearths on its nearer bind. The long_strand() helper this test once
        checked was removed by #3731 (live proof: Ujja hearthed from 1,073 to
        8,541 yards, and the catch-up refused the walk back past 1,500)."""
        self.assertEqual(sh.why_not(able(), LEADER, 1180.0, sh.LONG_STRAND_SECONDS), "")
        self.assertFalse(hasattr(sh, "long_strand"))

    def test_every_other_refusal_still_refuses_after_it(self):
        long = sh.LONG_STRAND_SECONDS * 10
        self.assertEqual(
            sh.why_not(able(stone=False), LEADER, 700.0, long), hc.NO_STONE
        )
        self.assertEqual(sh.why_not(able(alive=False), LEADER, 700.0, long), hc.DEAD)
        self.assertEqual(
            sh.why_not(able(cooldown=60.0), LEADER, 700.0, long), hc.ON_COOLDOWN
        )
        m = hc.Member(
            name="Oz", at=None, bind=None, stone=True, cooldown=0.0, alive=True
        )
        self.assertEqual(sh.why_not(m, LEADER, 700.0, long), hc.BOUND_ELSEWHERE)

    def test_the_watch_clock_is_the_stranded_time(self):
        watch = {}
        held = sh.parse_members_state(
            "Oz|held where it stands, too far to walk back|3228"
        )
        sh.observe(watch, "Zug", held, 100.0)
        sh.observe(watch, "Zug", held, 2000.0)
        self.assertEqual(sh.stranded_seconds(watch, "Zug", "Oz", 2000.0), 1900.0)
        self.assertEqual(sh.stranded_seconds(watch, "Zug", "Ug", 2000.0), 0.0)

    def test_the_bridge_passes_the_stranded_time(self):
        import pathlib

        here = pathlib.Path(__file__).resolve().parents[1]
        bridge = (here / "bridge.py").read_text(encoding="utf-8")
        self.assertIn("strandhearth.apart_seconds(", bridge)
        self.assertIn("member, positions.get(leader), yards, stranded, still)", bridge)
        self.assertNotIn("strandhearth.long_strand(", bridge)


class AcrossTheOcean(unittest.TestCase):
    """A member that nothing has brought back for hours takes a stone bound on
    the other continent: the module's catch-up sails a member back to a leader
    on another continent, and it cannot walk one that stands where no walk starts."""

    KALIMDOR_BIND = situation.Point(1, -2918.0, -258.0, 53.0)

    def why(self, apart, bind=KALIMDOR_BIND, leader=LEADER, **over):
        return sh.why_not(able(bind=bind, **over), leader, 7000.0, apart)

    def test_not_before_the_split_has_lasted_two_hours(self):
        self.assertEqual(self.why(2 * 3600.0 - 1), hc.BOUND_ELSEWHERE)

    def test_from_two_hours_it_is_the_way_back(self):
        self.assertEqual(self.why(2 * 3600.0), "")

    def test_the_other_continent_is_either_one(self):
        kalimdor = {"map_id": 1, "pos_x": -1200.0, "pos_y": 100.0}
        self.assertEqual(self.why(7200.0, bind=BIND, leader=kalimdor), "")

    def test_the_familys_fetch_has_had_its_turn_first(self):
        self.assertGreaterEqual(sh.ACROSS_SECONDS, sh.FETCH_FIRST_SECONDS)

    def test_no_boat_joins_it_to_another_map(self):
        """An outland inn, or a leader inside an instance, stays refused."""
        outland = situation.Point(530, 0.0, 0.0, 0.0)
        inside = {"map_id": 429, "pos_x": 0.0, "pos_y": 0.0}
        self.assertEqual(self.why(72000.0, bind=outland), hc.BOUND_ELSEWHERE)
        self.assertEqual(self.why(72000.0, leader=inside), hc.BOUND_ELSEWHERE)
        self.assertEqual(self.why(72000.0, leader={}), hc.BOUND_ELSEWHERE)
        self.assertEqual(self.why(72000.0, bind=None), hc.BOUND_ELSEWHERE)

    def test_every_other_refusal_still_refuses(self):
        self.assertEqual(self.why(72000.0, stone=False), hc.NO_STONE)
        self.assertEqual(self.why(72000.0, alive=False), hc.DEAD)
        self.assertEqual(self.why(72000.0, cooldown=60.0), hc.ON_COOLDOWN)


class StandsStill(unittest.TestCase):
    """A member told to walk back that never leaves its spot cannot walk, so its
    stone across the sea does not wait for the hours of a split (#4431)."""

    KALIMDOR_BIND = situation.Point(1, -2918.0, -258.0, 53.0)
    BACK = {"Oz": (sh.WALKING_BACK, 4600.0)}

    def row(self, x=100.0, y=200.0, at_map=0):
        return {"Oz": {"map_id": at_map, "pos_x": x, "pos_y": y, "pos_z": 90.0}}

    def seen(self, *steps):
        """Run (now, states, places) steps; how long Oz has stood at the last one."""
        watch = {}
        for now, states, places in steps:
            sh.observe_still(watch, "Zug", states, places, now)
        return sh.still_seconds(watch, "Zug", "Oz", steps[-1][0])

    def why(self, still, **over):
        member = able(bind=self.KALIMDOR_BIND, **over)
        return sh.why_not(member, LEADER, 4600.0, still, still)

    def test_a_member_that_never_moved_takes_the_far_stone(self):
        still = self.seen((0.0, self.BACK, self.row()), (1800.0, self.BACK, self.row()))
        self.assertLess(still, sh.ACROSS_SECONDS)
        self.assertEqual(self.why(still), "")

    def test_not_a_moment_earlier(self):
        still = self.seen((0.0, self.BACK, self.row()), (1799.0, self.BACK, self.row()))
        self.assertEqual(self.why(still), hc.BOUND_ELSEWHERE)

    def test_a_member_that_walks_starts_over(self):
        still = self.seen(
            (0.0, self.BACK, self.row()),
            (1700.0, self.BACK, self.row(x=106.0)),
            (1800.0, self.BACK, self.row(x=106.0)),
        )
        self.assertEqual(still, 100.0)

    def test_shuffling_on_one_spot_is_not_walking(self):
        still = self.seen(
            (0.0, self.BACK, self.row()), (1800.0, self.BACK, self.row(x=104.0))
        )
        self.assertEqual(still, 1800.0)

    def test_the_same_spot_on_another_map_is_another_place(self):
        still = self.seen(
            (0.0, self.BACK, self.row()), (1800.0, self.BACK, self.row(at_map=1))
        )
        self.assertEqual(still, 0.0)

    def test_a_member_told_to_stand_is_not_one_that_cannot_walk(self):
        for state in (sh.HELD_TOO_FAR, sh.FOLLOWING, "held still"):
            held = {"Oz": (state, 4600.0)}
            still = self.seen((0.0, held, self.row()), (9999.0, held, self.row()))
            self.assertEqual(still, 0.0, state)

    def test_a_hold_between_two_walks_keeps_the_clock(self):
        held = {"Oz": (sh.HELD_TOO_FAR, 4600.0)}
        still = self.seen(
            (0.0, self.BACK, self.row()),
            (900.0, held, self.row()),
            (1800.0, self.BACK, self.row()),
        )
        self.assertEqual(still, 1800.0)

    def test_a_pass_that_could_not_read_the_member_keeps_the_clock(self):
        still = self.seen(
            (0.0, self.BACK, self.row()),
            (900.0, self.BACK, {}),
            (1800.0, self.BACK, self.row()),
        )
        self.assertEqual(still, 1800.0)

    def test_it_is_forgotten_with_the_family_and_with_the_stone(self):
        watch = {}
        sh.observe_still(watch, "Zug", self.BACK, self.row(), 0.0)
        sh.forget(watch, "Zug", "Oz")
        self.assertEqual(watch, {})
        sh.observe_still(watch, "Zug", self.BACK, self.row(), 0.0)
        sh.observe_still(watch, "Zug", {}, {}, 60.0)
        self.assertEqual(watch, {})

    def test_every_other_refusal_still_refuses(self):
        self.assertEqual(self.why(9999.0, stone=False), hc.NO_STONE)
        self.assertEqual(self.why(9999.0, alive=False), hc.DEAD)
        self.assertEqual(self.why(9999.0, cooldown=60.0), hc.ON_COOLDOWN)

    def test_a_near_stone_that_lands_farther_away_is_still_refused(self):
        far = situation.Point(0, 9000.0, 9000.0, 0.0)
        member = able(bind=far)
        self.assertEqual(sh.why_not(member, LEADER, 400.0, 0.0, 9999.0), sh.NO_NEARER)

    def test_it_waits_longer_than_one_walk_back_may_last(self):
        self.assertGreater(sh.STILL_SECONDS, 1200.0)


class HeldTooFar(unittest.TestCase):
    """A member the module has given up walking back is the most stranded of all.

    Measured on the dev realm: a family's fifth member stood 4,600 yards from its
    leader for hours, and the family intent row read `held where it stands, too
    far to walk back`. The strand hearth watched only `walking back to the
    leader`, so the member the module had stopped trying to recover was never
    counted.
    """

    STATE = "Jork|held where it stands, too far to walk back|4605\nOj|following|0"

    def test_the_held_state_is_watched(self):
        watch = {}
        states = sh.parse_members_state(self.STATE)
        self.assertEqual(sh.observe(watch, "Jug", states, 0.0), [])
        self.assertIn(("Jug", "Jork"), watch)

    def test_and_hearthed_after_the_window(self):
        watch = {}
        states = sh.parse_members_state(self.STATE)
        sh.observe(watch, "Jug", states, 0.0)
        self.assertEqual(sh.observe(watch, "Jug", states, sh.STRAND_SECONDS), ["Jork"])

    def test_a_near_held_member_is_not_stranded(self):
        watch = {}
        states = sh.parse_members_state(
            "Jork|held where it stands, too far to walk back|120"
        )
        sh.observe(watch, "Jug", states, 0.0)
        self.assertEqual(sh.observe(watch, "Jug", states, 9999.0), [])


if __name__ == "__main__":
    unittest.main()


class Leaders(unittest.TestCase):
    def test_only_a_roster_lead_with_a_fresh_row_counts(self):
        leads = {"Zug", "Grug"}
        self.assertTrue(sh.fresh_leader_row("Zug", {"module_age": 30}, leads))
        self.assertFalse(sh.fresh_leader_row("Zrog", {"module_age": 30}, leads))
        self.assertFalse(sh.fresh_leader_row("Zug", {"module_age": 99999}, leads))
        self.assertFalse(sh.fresh_leader_row("Zug", {}, leads))
        self.assertFalse(sh.fresh_leader_row("Zug", {"module_age": 1}, None))


class UnderTheWorld(unittest.TestCase):
    def test_a_member_that_fell_through_the_map_can_still_cast(self):
        """No navmesh or floor reading is asked of the member: only its stone."""
        fallen = hc.Member(
            name="Zrog",
            at={"map_id": 0, "pos_x": 1306.7, "pos_y": 25.3, "pos_z": -59.8},
            bind=BIND,
            stone=True,
            cooldown=0.0,
            alive=True,
        )
        self.assertEqual(sh.why_not(fallen, LEADER, 9521.0), "")


class Wiring(unittest.TestCase):
    """The bridge calls the pass from the every-family economy cycle."""

    def test_pass_is_called(self):
        import pathlib

        here = pathlib.Path(__file__).resolve().parents[1]
        bridge = (here / "bridge.py").read_text(encoding="utf-8")
        self.assertIn("await self._hearth_stranded_followers()", bridge)
        self.assertIn("strandhearth.observe(watch, leader, states, now)", bridge)
        self.assertIn(
            "strandhearth.observe_still(watch, leader, states, where, now)", bridge
        )
        self.assertIn("strandhearth.fresh_leader_row(leader, row, leads)", bridge)
        self.assertIn("if name not in leads:", bridge)
