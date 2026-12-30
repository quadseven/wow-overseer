"""A raid seat at the level cap crosses to its raid's continent and stays there.

The module fetches no raid seat over the sea. A seat on the other continent came
to the crossing only when it had no class quest, bag trip or other errand left,
and one that landed was taken back by its hearthstone, still bound on the
continent it had left. The members here are invented.
"""

import unittest
from dataclasses import replace
from unittest import mock

import classquest
import deathloop
import guildjobs
import guildlevel
import raidlineup
import raidrun
import test_classquest_isle_creature_giver as isle
import weaponskill
from test_attunestep import LOTHOS_SPOT
from test_classquest import EASTERN, KALIMDOR, book, who
from test_crossing_slots import HAND_IN, UNDEAD, boats, crosser, plan, row
from test_flightpoint_instead import carried
from test_guild_seat_bags import SEAT
from test_guildsocial_bridge import bridge
from test_seat_attunement import FakeConn, ready_seat, world

DONE = frozenset({1505, 1498, 1818, 1819})
KALIMDOR_INN = dict(home_map=1, home_zone=14, home_x=340.0, home_y=-4686.0)


def seat(name="Brug", attune="take quest:7848", **over):
    """A capped raid seat on Kalimdor, done with its class quests, whose raid is
    on the Eastern Kingdoms."""
    base = dict(level=60, quests_done=DONE, **KALIMDOR_INN)
    m = who(name, **{**base, **over})
    moves = {name: attune} if attune else {}
    return guildjobs.with_attunement([m], moves, LOTHOS_SPOT, {name})[0]


def ashore(name="Brug", **over):
    """The same seat, landed on its raid's continent."""
    return seat(name, **{**dict(map_id=EASTERN, x=2300.0, y=400.0), **over})


def step_of(result, name="Brug"):
    return next((s for s in result.steps if s.holder == name), None)


class TheCrossingComesFirst(unittest.TestCase):
    def test_before_a_bag_step(self):
        full = seat(free_slots=2, plan_destroy=(carried(9),))
        step = step_of(plan([full], 1))
        self.assertEqual([r.command for r in step.rows], ["cross-to-map map:0"])

    def test_before_a_class_quest_it_has_not_taken(self):
        fresh = seat(quests_done=frozenset({1505}))
        (step,) = plan([replace(fresh, raid_map=None)], 1).steps
        self.assertEqual(step.action, classquest.ACTION)
        self.assertEqual(boats(plan([fresh], 1)), ["Brug"])

    def test_a_seat_with_no_walk_to_lothos_crosses_too(self):
        # It holds the attunement quest, or is attuned: the raid is still there.
        full = seat(attune="", free_slots=2, plan_destroy=(carried(9),))
        self.assertEqual(boats(plan([full], 1)), ["Brug"])

    def test_with_no_boat_free_the_errand_goes_on_and_the_seat_waits_for_one(self):
        full = seat(free_slots=2, plan_destroy=(carried(9),))
        result = plan([full], 0)
        self.assertEqual(step_of(result).action, guildjobs.SEAT_DESTROY_ACTION)
        self.assertEqual([w.name for w in result.boat_others], ["Brug"])

    def test_a_seat_that_lost_the_boat_to_another_does_its_errand(self):
        full = dict(free_slots=2, plan_destroy=(carried(9),))
        result = plan([seat("Aa", **full), seat("Bb", **full)], 1)
        self.assertEqual(boats(result), ["Aa"])
        self.assertEqual(step_of(result, "Bb").action, guildjobs.SEAT_DESTROY_ACTION)
        self.assertTrue(any("raid's boat waits" in n for n in result.class_instead))


class WhoIsLeftAlone(unittest.TestCase):
    def crosses(self, m, **kw):
        return bool(boats(plan([m], 1, **kw)))

    def test_a_class_quest_under_way_here(self):
        for status in (classquest.STATUS_COMPLETE, 3):
            busy = seat(quests_done=frozenset({1505}), quest_log={1498: status})
            result = plan([busy], 1)
            self.assertEqual(boats(result), [], status)
            self.assertEqual(step_of(result).action, classquest.ACTION, status)

    def test_a_member_in_a_fight_dead_in_an_instance_or_in_a_group(self):
        for over in (
            {"in_combat": True},
            {"alive": False},
            {"map_id": 230},
            {"grouped": True, "free_slots": 2, "plan_destroy": (carried(9),)},
        ):
            self.assertFalse(self.crosses(seat(**over)), over)

    def test_a_member_that_is_not_mustered_keeps_its_order(self):
        # Below the cap, or no approved seat: the bridge musters neither.
        full = seat(free_slots=2, plan_destroy=(carried(9),))
        self.assertFalse(self.crosses(replace(full, raid_map=None)))

    def test_a_death_loop_s_way_out_comes_first(self):
        loop = deathloop.Loop("Brug", 14, 1, 6, "a scorpid", 60, 3000, 60)
        full = seat(free_slots=2, plan_destroy=(carried(9),))
        self.assertFalse(self.crosses(full, loops={"Brug": loop}))


class TheRaidsOneBoat(unittest.TestCase):
    def test_one_free_boat_is_the_seat_s_before_a_finished_quest(self):
        members = [crosser("Zz", **HAND_IN), seat()]
        self.assertEqual(boats(plan(members, 1)), ["Brug"])

    def test_a_second_seat_does_not_take_the_other(self):
        members = [crosser("Zz", **HAND_IN), seat("Aa"), seat("Bb")]
        self.assertEqual(set(boats(plan(members, 2))), {"Zz", "Aa"})

    def test_none_is_kept_while_a_seat_is_still_crossing(self):
        out = row(
            "Yim",
            2,
            refusal="",
            status="verifying",
            action=guildjobs.ATTUNE_CROSS_ACTION,
        )
        members = [crosser("Zz", **HAND_IN), seat()]
        self.assertEqual(boats(plan(members, 1, (out,))), ["Zz"])

    def turned_down(self, why, *ages):
        """Who gets the one boat after the seat was refused `why` at `ages`."""
        rows = tuple(
            row("Brug", age, refusal=why, action=guildjobs.ATTUNE_CROSS_ACTION)
            for age in ages
        )
        return boats(plan([crosser("Zz", **HAND_IN), seat()], 1, rows))

    def test_a_refusal_at_once_leaves_the_seat_its_turn(self):
        for why in (
            "the character is in flight",
            "the character is in combat",
            "the character is on a walk or held by another job",
        ):
            self.assertEqual(self.turned_down(why, 20), ["Brug"], why)
            self.assertEqual(self.turned_down(why, 20, 40), ["Brug"], why)

    def test_the_third_one_spends_it(self):
        self.assertEqual(
            self.turned_down("the character is in flight", 20, 40, 60), ["Zz"]
        )

    def test_so_does_a_crossing_that_took_its_place(self):
        for why in (
            "the character died on the way",
            classquest.CROSS_GROUND_GAVE_UP,
            "",
        ):
            self.assertEqual(self.turned_down(why, 40), ["Zz"], why)

    def test_a_seat_refused_a_moment_ago_is_not_asked_again_yet(self):
        self.assertEqual(self.turned_down("the character is in flight", 3), ["Zz"])


class ItStaysThere(unittest.TestCase):
    def test_no_class_quest_takes_it_back(self):
        back = dict(race=UNDEAD, quests_done=frozenset({1505, 1818}))
        for log in ({}, {1498: classquest.STATUS_COMPLETE}):
            self.assertEqual(boats(plan([ashore(quest_log=log, **back)], 1)), [], log)
            free = replace(ashore(quest_log=log, attune="", **back), raid_map=None)
            self.assertEqual(boats(plan([free], 1)), ["Brug"], log)

    def test_a_class_quest_on_its_raid_s_continent_goes_on(self):
        here = ashore(attune="", quests_done=frozenset({1505, 1498, 1818}))
        move, _ = guildjobs._class_move(here, book(), (), None, 0.0)
        self.assertNotEqual(getattr(move, "kind", None), classquest.CROSS)
        self.assertNotIn(EASTERN, guildjobs.raid_walls(here))

    def test_the_way_to_the_raid_is_never_walled(self):
        self.assertNotIn(EASTERN, guildjobs.raid_walls(seat()))
        self.assertIn(KALIMDOR, guildjobs.raid_walls(ashore()))

    def test_no_weapon_master_over_the_sea_takes_it_back(self):
        need = weaponskill.Need("Brug", 43, 201, 9, "a sword", "main hand", "better")
        far = dict(spawn=5, map_id=KALIMDOR, x=1.0, y=1.0, name="Hanashi")
        offer = weaponskill.offer(need, far)
        step, note = guildjobs.weapon_cross_step(ashore(), offer, ())
        self.assertIsNone(step)
        self.assertIn(guildjobs.RAID_KEEPS, note)
        free = replace(ashore(), raid_map=None)
        self.assertIsNotNone(guildjobs.weapon_cross_step(free, offer, ())[0])

    def test_no_orb_takes_it_to_the_isles(self):
        elf = isle.paladin(isle.BLOOD_ELF)
        move, _ = classquest.next_move(isle.book(), elf)
        self.assertEqual(move.kind, classquest.ISLE_ORB)
        move, _ = classquest.next_move(isle.book(), replace(elf, raid_map=EASTERN))
        self.assertNotEqual(getattr(move, "kind", None), classquest.ISLE_ORB)

    def test_no_hearth_takes_it_back(self):
        self.assertIsNone(guildjobs.hearth_step(ashore()))
        self.assertIsNotNone(guildjobs.hearth_step(seat(x=-282.0, y=-4164.0)))
        bound_here = ashore(home_map=0, home_x=-9000.0, home_y=0.0)
        self.assertIsNotNone(guildjobs.hearth_step(bound_here))
        self.assertIsNotNone(guildjobs.hearth_step(replace(ashore(), raid_map=None)))

    def test_it_binds_at_the_next_friendly_inn_there(self):
        team = guildlevel.side_of(ashore().race)
        hub = next(
            h
            for h in guildlevel.levelroute.HUBS
            if h.point
            and int(h.point[0]) == EASTERN
            and h in guildlevel.hubs_from(team, EASTERN, h.zone_id)
            and h.friendly
        )
        inn = guildlevel.HubMaster(
            spawn=77, map_id=0, x=hub.point[1], y=hub.point[2], name="Inn"
        )
        ground = mock.Mock(roster=(), bands={team: {}}, inns={hub.key: inn})
        m = ashore(zone_id=hub.zone_id, x=hub.point[1], y=hub.point[2])
        step = guildjobs.inn_step(m, ground, (), 20000.0)
        self.assertEqual([(r.kind, r.command) for r in step.rows], [("bind", "here")])
        self.assertIn("raid", step.said)
        self.assertNotIn("dying", step.said)
        m = replace(m, raid_map=None)
        self.assertIsNone(guildjobs.inn_step(m, ground, (), 20000.0))


class AFewLeaveForTheirClassQuest(unittest.TestCase):
    """Each seat stands on its raid's continent, attuned, its class quest's
    hand-in on Kalimdor."""

    def owing(self, name="Brug", **over):
        base = dict(
            race=UNDEAD,
            attune="",
            quests_done=frozenset({1505, 1818}),
            quest_log={1498: classquest.STATUS_COMPLETE},
        )
        return ashore(name, **{**base, **over})

    def away(self, members, recent=()):
        left = guildjobs.with_class_leave(members, book(), recent, 0.0)
        return [m.name for m in left if m.raid_map is None]

    def test_its_crossing_is_asked(self):
        self.assertEqual(boats(plan([self.owing()], 1)), ["Brug"])

    def test_no_more_than_the_bound_of_one_guild(self):
        names = ["S%02d" % i for i in range(guildjobs.RAID_CLASS_AWAY + 2)]
        crew = [self.owing(n) for n in names]
        self.assertEqual(self.away(crew), names[: guildjobs.RAID_CLASS_AWAY])
        others = [replace(m, name=m.name + "b", guild="Oaks") for m in crew]
        self.assertEqual(len(self.away(crew + others)), 2 * guildjobs.RAID_CLASS_AWAY)

    def test_a_full_bound_leaves_the_quorum_of_a_first_kill(self):
        ashore_still = raidlineup.RAIDERS - guildjobs.RAID_CLASS_AWAY
        self.assertGreaterEqual(ashore_still, raidrun.FIRST_KILL_QUORUM[0])

    def test_four_busy_over_there_leave_room_for_the_ones_that_wait(self):
        busy = [
            self.owing("K%d" % i, map_id=KALIMDOR, x=-600.0, y=-4200.0)
            for i in range(4)
        ]
        waiting = [self.owing("W0"), self.owing("W1")]
        away = self.away([*busy, *waiting])
        self.assertEqual(away, ["K0", "K1", "K2", "K3", "W0", "W1"])

    def test_a_seat_already_over_there_keeps_its_place(self):
        names = ["S%d" % i for i in range(guildjobs.RAID_CLASS_AWAY)]
        there = self.owing("Zz", map_id=KALIMDOR, x=-600.0, y=-4200.0)
        away = self.away([*(self.owing(n) for n in names), there])
        self.assertIn("Zz", away)
        self.assertEqual(len(away), guildjobs.RAID_CLASS_AWAY)
        self.assertEqual(boats(plan([there], 1)), [])

    def test_a_seat_done_over_there_is_brought_back(self):
        done = self.owing(
            map_id=KALIMDOR, x=-600.0, y=-4200.0, quests_done=DONE, quest_log={}
        )
        self.assertEqual(self.away([done]), [])
        self.assertEqual(boats(plan([done], 1)), ["Brug"])

    def test_the_attunement_comes_first(self):
        self.assertEqual(self.away([self.owing(attune="take quest:7848")]), [])

    def test_a_crossing_just_turned_down_gives_the_place_to_another(self):
        refused = row("Brug", 3, refusal="the character is in flight")
        self.assertEqual(self.away([self.owing()], (refused,)), [])

    def test_a_quest_on_its_raid_s_continent_is_no_reason(self):
        here = self.owing(quests_done=DONE, quest_log={})
        self.assertEqual(self.away([here]), [])

    def test_the_orb_is_a_reason(self):
        elf = replace(isle.paladin(isle.BLOOD_ELF), raid_map=EASTERN)
        left = guildjobs.with_class_leave([elf], isle.book())
        self.assertIsNone(left[0].raid_map)

    def crossing(self, name, age, **over):
        return row(name, age, **{**dict(refusal="", status="applied"), **over})

    def test_one_on_its_way_to_the_boat_counts(self):
        names = ["S%d" % i for i in range(guildjobs.RAID_CLASS_AWAY + 1)]
        crew = [self.owing(n) for n in names]
        out = tuple(self.crossing(n, 3, status="verifying") for n in names[1:])
        self.assertEqual(self.away(crew, out), names[1:])

    def test_the_one_that_went_longest_ago_goes_first(self):
        names = ["S%d" % i for i in range(guildjobs.RAID_CLASS_AWAY + 1)]
        went = (self.crossing("S0", 300),)
        self.assertEqual(self.away([self.owing(n) for n in names], went), names[1:])

    def test_a_place_is_lost_when_the_quest_makes_no_progress_for_hours(self):
        there = self.owing("Zz", map_id=KALIMDOR, x=-600.0, y=-4200.0)
        names = ["S%d" % i for i in range(guildjobs.RAID_CLASS_AWAY)]
        crew = [*(self.owing(n) for n in names), there]
        late = guildjobs.RAID_CLASS_AWAY_MINUTES * 60.0 + 1
        for landed, stalled, stays in (
            (400, True, False),
            (30, True, True),
            (400, False, True),
        ):
            clock = classquest.Owing()
            clock.idle(
                "Zz", guildjobs.progress_mark(there), 0.0 if stalled else late - 60
            )
            left = guildjobs.with_class_leave(
                crew, book(), (self.crossing("Zz", landed),), late, clock
            )
            kept = next(m for m in left if m.name == "Zz").raid_map is None
            self.assertEqual(kept, stays, (landed, stalled))

    def test_the_bound_is_raiders_minus_first_kill_quorum_and_two_hours(self):
        # Expected (wow-overseer#4431, lead 2026-12-30): RAID_CLASS_AWAY is the
        # exact difference raidlineup.RAIDERS - raidrun.FIRST_KILL_QUORUM[0]
        # (10) and RAID_CLASS_AWAY_MINUTES is 120 (2 hours without progress).
        self.assertEqual(
            guildjobs.RAID_CLASS_AWAY,
            raidlineup.RAIDERS - raidrun.FIRST_KILL_QUORUM[0],
        )
        self.assertEqual(guildjobs.RAID_CLASS_AWAY_MINUTES, 120)

    def test_a_return_crossing_to_raid_map_does_not_keep_a_stalled_place(self):
        # Expected (live Cave Bluk/Cronk 2026-12-30): a recent failed return
        # crossing (`level-cross` to raid_map 0) does not reset the away timer
        # of a stalled seat on Kalimdor; it drops to turn 2 and loses its place.
        there = self.owing("Zz", map_id=KALIMDOR, x=-600.0, y=-4200.0)
        names = ["S%d" % i for i in range(guildjobs.RAID_CLASS_AWAY)]
        crew = [*(self.owing(n) for n in names), there]
        late = guildjobs.RAID_CLASS_AWAY_MINUTES * 60.0 + 1
        clock = classquest.Owing()
        clock.idle("Zz", guildjobs.progress_mark(there), 0.0)
        return_home = guildjobs.Recent(
            name="Zz",
            action=guildlevel.CROSS_ACTION,
            age_minutes=30,
            status="error",
            refusal="the character died on the way",
            dest=EASTERN,
            command=classquest.cross_command(EASTERN),
        )
        left = guildjobs.with_class_leave(crew, book(), (return_home,), late, clock)
        self.assertEqual(
            next(m for m in left if m.name == "Zz").raid_map,
            EASTERN,
        )

    def test_a_stalled_seat_that_loses_its_place_is_brought_home(self):
        # Expected (wow-overseer#4431): a seat on Kalimdor with a taken class
        # quest whose chain has made no progress past RAID_CLASS_AWAY_MINUTES
        # loses its place in with_class_leave and is put on the boat back to
        # its raid's continent by _raid_boat instead of _class_quest_under_way
        # holding it over the sea.
        there = self.owing("Zz", map_id=KALIMDOR, x=-600.0, y=-4200.0)
        names = ["S%02d" % i for i in range(guildjobs.RAID_CLASS_AWAY)]
        crew = [
            *(self.owing(n, map_id=KALIMDOR, x=-600.0, y=-4200.0) for n in names),
            there,
        ]
        late = guildjobs.RAID_CLASS_AWAY_MINUTES * 60.0 + 1
        clock = classquest.Owing()
        clock.idle("Zz", guildjobs.progress_mark(there), 0.0)
        went = (self.crossing("Zz", guildjobs.RAID_CLASS_AWAY_MINUTES + 10),)
        result = plan(crew, 1, went, now=late, owing=clock)
        self.assertEqual(boats(result), ["Zz"])
        step = step_of(result, "Zz")
        self.assertEqual(
            [r.command for r in step.rows],
            [classquest.cross_command(EASTERN)],
        )

    def test_a_seat_that_just_landed_with_an_old_owing_clock_is_not_shuttled_home(self):
        # Expected (lead review 2026-12-30): a seat whose owing clock is 200m
        # old (from waiting at home for a boat) but whose outward crossing is
        # only 45m old (past crossing_cooling, inside RAID_CLASS_AWAY_MINUTES)
        # is NOT queued home by _raid_boat; once the outward crossing is 130m
        # old with no progress, it IS queued home.
        there = seat(
            "Zz",
            attune="take quest:7848",
            map_id=KALIMDOR,
            x=-600.0,
            y=-4200.0,
            quests_done=frozenset({1505}),
            quest_log={1498: 3},
        )
        now = 200 * 60.0
        clock = classquest.Owing()
        clock.idle("Zz", guildjobs.progress_mark(there), 0.0)
        just_landed = (self.crossing("Zz", 45),)
        self.assertEqual(boats(plan([there], 1, just_landed, now=now, owing=clock)), [])
        stalled_away = (self.crossing("Zz", 130),)
        self.assertEqual(
            boats(plan([there], 1, stalled_away, now=now, owing=clock)),
            ["Zz"],
        )


class TheBridgeMusters(unittest.TestCase):
    def mustered(self, level=60, rows=None, connect=None):
        found = world(**(rows or {}))
        with (
            mock.patch.object(
                bridge, "_connect", connect or (lambda: FakeConn([], found))
            ),
            mock.patch.object(bridge, "_SEAT_ATTUNE_SAID", {}),
        ):
            (m,), _ = bridge._seat_attunement([ready_seat(level=level)])
        return m

    def test_an_approved_seat_at_the_cap_keeps_to_lothos_s_continent(self):
        self.assertEqual(self.mustered().raid_map, 0)

    def test_so_does_one_that_is_attuned_and_has_not_raided(self):
        done = {
            "character_queststatus_rewarded": [{"name": SEAT, "quest": 7848}],
        }
        m = self.mustered(rows=done)
        self.assertEqual((m.attune, m.raid_map), (None, 0))

    def test_a_seat_below_the_cap_is_left_to_its_levels(self):
        self.assertIsNone(self.mustered(level=59).raid_map)

    def test_a_guild_that_cleared_the_raid_lets_its_seats_go(self):
        key = "overseer_raid_first_clear_evidence"
        self.assertIsNone(self.mustered(rows={key: [{"guild_name": "Cave"}]}).raid_map)
        self.assertEqual(
            self.mustered(rows={key: [{"guild_name": "Oaks"}]}).raid_map, 0
        )

    def test_a_realm_without_the_table_has_cleared_nothing(self):
        def missing():
            raise bridge.pymysql.err.ProgrammingError(1146, "no such table")

        with mock.patch.object(bridge, "_connect", missing):
            self.assertEqual(bridge._guilds_cleared("moltencore"), frozenset())

        def broken():
            raise bridge.pymysql.err.ProgrammingError(1064, "syntax")

        with mock.patch.object(bridge, "_connect", broken):
            with self.assertRaises(bridge.pymysql.err.ProgrammingError):
                bridge._guilds_cleared("moltencore")


if __name__ == "__main__":
    unittest.main()
