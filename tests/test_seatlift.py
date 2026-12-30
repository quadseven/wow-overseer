"""Dungeon groups for the approved raid seats below 60 (seatlift)."""

import asyncio
import json
import unittest
from unittest import mock

import guildrun
import seatlift
from test_guildsocial import NOW
from test_guildsocial_bridge import _Conn, _Self, bridge, row
from test_guildsocial_bridge import facts as social_facts

BLACKROCK, FARRAK, TEMPLE = "blackrock-depths", "zulfarrak", "sunken-temple"
# Bosses' levels and elites' levels by dungeon map, of the size the realm has.
BOSSES = {209: 48, 109: 50, 230: 56, 329: 60}
MOBS = {209: 44.6, 109: 48.5, 230: 52.0}
DOORS = [
    d for d in guildrun.doors({}, BOSSES) if d.keyword in (BLACKROCK, FARRAK, TEMPLE)
]
WARRIOR, PRIEST, MAGE = 1, 5, 8
TREES = {
    "tank": {"class_id": WARRIOR, "tree": "Protection", "has_shield": True},
    "healer": {"class_id": PRIEST, "tree": "Holy"},
    "dps": {"class_id": MAGE, "tree": "Frost"},
}


def member(name, level, seat="dps", **kw):
    made = {
        "guild": "Cave",
        "race": 1,
        "worn_slots": 8,
        "has_weapon": True,
        **TREES[seat],
        **kw,
    }
    return guildrun.Member(name=name, level=level, **made)


def sixties(tanks=1, healers=1, dps=3):
    return [
        *(member("Shield%d" % i, 60, "tank") for i in range(tanks)),
        *(member("Mender%d" % i, 60, "healer") for i in range(healers)),
        *(member("Caster%d" % i, 60) for i in range(dps)),
    ]


def planned(
    seats, others, rows=(), doors=DOORS, door_runs=None, room=9, levelling=None
):
    everybody = [*seats, *others]
    return seatlift.plan(
        {m.name: m for m in everybody},
        {m.name for m in seats} if levelling is None else levelling,
        doors,
        MOBS,
        seatlift.record(rows),
        {"Cave": "Alliance", "Bonkers": "Horde"},
        door_runs or {},
        NOW,
        room,
    )


def ended(keyword, outcome, names, minutes=60, bosses=0, why=""):
    return {
        "keyword": keyword,
        "outcome": outcome,
        "members": ",".join("%s:dps:mage:55" % n for n in names),
        "why": why,
        "bosses_done": bosses,
        "ended_minutes": minutes,
    }


class TheSwitch(unittest.TestCase):
    def test_on_unless_turned_off(self):
        self.assertTrue(seatlift.enabled({}))
        self.assertTrue(seatlift.enabled({"GUILD_SEAT_LIFT": "on"}))
        for off in ("off", "0", "false", "no", "OFF"):
            self.assertFalse(seatlift.enabled({"GUILD_SEAT_LIFT": off}))


class TheExperience(unittest.TestCase):
    """The core's own arithmetic (Acore::XP::Gain, KillRewarder)."""

    def test_a_kill_alone(self):
        self.assertEqual(seatlift.kill_xp(50, 50), 295)
        self.assertEqual(seatlift.kill_xp(50, 54), seatlift.kill_xp(50, 58))
        self.assertAlmostEqual(seatlift.kill_xp(60, 52), 345 * 9 / 17)
        # Level 51 is gray to 60, level 52 is not.
        self.assertEqual(seatlift.kill_xp(60, 51), 0)

    def test_a_kill_gray_to_the_highest_member_is_halved_for_all(self):
        bright = seatlift.party_xp(50, [50] * 5, 45)
        self.assertAlmostEqual(bright, seatlift.kill_xp(50, 45) / 5)
        dimmed = seatlift.party_xp(50, [50, 50, 50, 50, 60], 45)
        self.assertAlmostEqual(dimmed, seatlift.kill_xp(50, 45) * 50 / 260 / 2)

    def test_a_member_the_kill_is_gray_to_gets_nothing(self):
        self.assertEqual(seatlift.party_xp(60, [50, 50, 50, 50, 60], 45), 0)
        self.assertEqual(seatlift.party_xp(60, [60] * 5, 45), 0)


class TheGroups(unittest.TestCase):
    def test_one_seat_is_carried_by_the_guilds_sixties(self):
        (group,) = planned([member("Auren", 57)], sixties())
        self.assertEqual(group.door.keyword, BLACKROCK)
        self.assertEqual(group.seats, ("Auren",))
        self.assertEqual(group.composition.tank.name, "Shield0")
        self.assertEqual(len(set(group.composition.names)), 5)
        self.assertNotIn(group.carrier, group.seats)

    def test_a_wide_spread_of_levels_goes_together(self):
        seats = [member("Auren", 47, "tank"), member("Bexa", 54, "healer")]
        seats += [member("Corin", 49), member("Dovan", 54), member("Elsin", 52)]
        (group,) = planned(seats, sixties())
        self.assertEqual(set(group.composition.names), {m.name for m in seats})
        self.assertEqual(group.composition.tank.name, "Auren")
        self.assertEqual(group.door.keyword, FARRAK)

    def test_the_door_that_is_not_gray_to_the_sixties_is_taken_first(self):
        (group,) = planned([member("Auren", 54)], sixties())
        self.assertEqual(group.door.keyword, BLACKROCK)

    def test_a_low_seat_gets_a_gray_door_rather_than_none(self):
        (group,) = planned([member("Auren", 45)], sixties())
        self.assertEqual(group.door.keyword, FARRAK)

    def test_others_below_sixty_are_taken_where_sixties_would_halve_it(self):
        others = [*sixties(), member("Friend", 55), member("Fellow", 53)]
        (group,) = planned([member("Auren", 47)], others)
        self.assertLessEqual({"Friend", "Fellow"}, set(group.composition.names))

    def test_a_tank_or_healer_under_the_bosses_level_takes_no_such_seat(self):
        seat = member("Auren", 53, "healer")
        only_blackrock = [d for d in DOORS if d.keyword == BLACKROCK]
        (group,) = planned([seat], sixties(dps=2), doors=only_blackrock)
        self.assertEqual(group.composition.healer.name, "Mender0")
        self.assertIn(seat, group.composition.dps)

    def test_one_more_healer_takes_a_damage_seat_and_never_two(self):
        seats = [member(n, 57, "healer") for n in ("Auren", "Bexa", "Corin")]
        (group,) = planned(seats, sixties())
        self.assertEqual(group.seats, ("Auren", "Bexa"))
        self.assertEqual(sum(m.deals_damage() for m in group.composition.dps), 2)

    def test_two_tanks_make_two_groups_and_nobody_sits_in_both(self):
        seats = [member(n, 57, "healer") for n in ("Auren", "Bexa", "Corin")]
        groups = planned(seats, sixties(tanks=2, healers=0, dps=6))
        self.assertEqual(len(groups), 2)
        names = [n for g in groups for n in g.composition.names]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(sum(len(g.seats) for g in groups), 3)

    def test_the_cap_and_a_missing_seat_form_nothing(self):
        seat = [member("Auren", 57)]
        self.assertEqual(planned(seat, sixties(), room=0), [])
        self.assertEqual(planned(seat, sixties(tanks=0)), [])
        self.assertEqual(planned(seat, sixties(healers=0)), [])
        self.assertEqual(planned(seat, sixties(dps=1)), [])

    def test_a_group_is_one_guild_and_needs_a_levelling_seat(self):
        others = [member(m.name, 60, guild="Bonkers") for m in sixties()]
        self.assertEqual(planned([member("Auren", 57)], others), [])
        self.assertEqual(planned([], sixties()), [])

    def test_a_keyed_door_wants_a_member_with_the_key(self):
        keyed = [d for d in guildrun.doors({}, BOSSES) if d.key and d.floor >= 50]
        self.assertTrue(keyed)
        seat = [member("Auren", 58)]
        self.assertEqual(planned(seat, sixties(), doors=keyed), [])
        holder = member("Zed", 60, keys=frozenset({keyed[0].key}))
        (group,) = planned(seat, [*sixties(), holder], doors=keyed[:1])
        self.assertIn("Zed", group.composition.names)

    def test_a_door_the_guild_rests_is_left_alone(self):
        resting = guildrun.GuildDoor(losses=guildrun.REST_LOSSES, lost_at=NOW)
        (group,) = planned(
            [member("Auren", 57)], sixties(), door_runs={("Cave", BLACKROCK): resting}
        )
        self.assertNotEqual(group.door.keyword, BLACKROCK)


class TheRecord(unittest.TestCase):
    def test_two_failures_set_the_door_aside_for_that_seat(self):
        bad = ended(BLACKROCK, "stalled", ["Auren"])
        self.assertEqual(seatlift.record([bad]).aside, frozenset())
        self.assertEqual(
            seatlift.record([bad, bad]).aside, frozenset({("Auren", BLACKROCK)})
        )
        (group,) = planned([member("Auren", 57)], sixties(), rows=[bad, bad])
        self.assertNotEqual(group.door.keyword, BLACKROCK)

    def test_a_clear_since_wipes_them_out(self):
        bad = ended(BLACKROCK, "stalled", ["Auren"])
        good = ended(BLACKROCK, "cleared", ["Auren"], minutes=10)
        self.assertEqual(seatlift.record([good, bad, bad]).aside, frozenset())

    def test_a_timed_out_run_that_killed_its_bosses_is_no_failure(self):
        paid = ended(BLACKROCK, "timed out", ["Auren"], bosses=guildrun.PROGRESS_BOSSES)
        self.assertEqual(seatlift.record([paid, paid]).aside, frozenset())

    def test_a_refusal_counts_against_the_member_it_names(self):
        both = ["Auren", "Bexa"]
        locked = ended(BLACKROCK, "refused", both, why="'Bexa' is locked out of it")
        self.assertEqual(
            seatlift.record([locked] * 2).aside, frozenset({("Bexa", BLACKROCK)})
        )
        fight = ended(BLACKROCK, "refused", both, why="'Bexa' is in combat")
        self.assertEqual(seatlift.record([fight] * 2).aside, frozenset())

    def test_the_seat_longest_without_a_run_goes_first(self):
        rows = [ended(BLACKROCK, "cleared", ["Auren"], minutes=20)]
        seats = [member("Auren", 57, "tank"), member("Bexa", 57, "tank")]
        (group,) = planned(seats, sixties(tanks=0), rows=rows)
        self.assertEqual(group.composition.tank.name, "Bexa")


class WhoIsFree(unittest.TestCase):
    def free(self, held, kept=(), minutes=None):
        rows = []
        if minutes is not None:
            rows = [ended(BLACKROCK, "cleared", ["Auren"], minutes=minutes)]
        return seatlift.free_members(
            [member("Auren", 57)], held, set(kept), seatlift.record(rows)
        )

    def test_the_long_rest_ends_after_a_short_one(self):
        resting = {"Auren": guildrun.RESTING}
        self.assertEqual(self.free(resting, minutes=seatlift.REST_MINUTES - 1), {})
        self.assertIn("Auren", self.free(resting, minutes=seatlift.REST_MINUTES))

    def test_every_other_hold_stands(self):
        self.assertIn("Auren", self.free({}))
        for why in ("in combat", "dead", guildrun.GROUPED, guildrun.IN_A_RUN):
            self.assertEqual(self.free({"Auren": why}, minutes=30), {})
        self.assertEqual(self.free({}, kept=["Auren"]), {})

    def test_each_seat_left_out_says_why(self):
        everybody = [member("Auren", 57), member("Bexa", 53), member("Corin", 60)]
        said = seatlift.waiting(
            everybody,
            {"Auren", "Bexa"},
            {"Bexa": "in combat"},
            set(),
            {"Auren": everybody[0]},
            [],
        )
        self.assertEqual(
            said,
            {
                "Cave": "Auren (57) free, and no full group was left for it; "
                "Bexa (53) in combat"
            },
        )


# An approved raid seat's row carries the tree its plan names.
SEAT = {"target_tree": "Frost"}


def lift_facts(**kw):
    rows = [
        row("Auren", 57, MAGE, **SEAT),
        row("Tanky", 60, WARRIOR, talent_spells="12301", has_shield=1),
        row("Healy", 60, PRIEST, talent_spells="14913"),
        row("Zappy", 60, MAGE),
        row("Locky", 60, 9),
        row("Idle", 60, MAGE),
    ]
    return {**social_facts(), "rows": rows, "asks": [], "answers": [], **kw}


class TheBridge(unittest.TestCase):
    """Bridge._guild_social_once with its reads and the run's writer stubbed."""

    def run_once(
        self, found=None, start=lambda group: 77, runs=(), stone=(), **patches
    ):
        started, asked = [], []

        def started_with(group):
            started.append(group)
            return start(group)

        real = bridge.guildsocial.plan_pass

        def plan_pass(mates, held, *args, **kwargs):
            asked.append((dict(held), kwargs))
            return real(mates, held, *args, **kwargs)

        stubs = {
            "_guild_run_gate": lambda: {"uptime": 99999, "latest": []},
            "_guild_runs_in_flight": lambda: 0,
            "_fetch_guild_social_facts": lambda bounds: found or lift_facts(),
            "_fetch_lift_facts": lambda maps: (list(runs), {}),
            "_start_lift_run": started_with,
            "_write_guild_social": lambda social: 0,
            "_guild_social_names": lambda: set(),
            **patches,
        }
        this = _Self()
        this._raid_stone_names = set(stone)
        with (
            mock.patch.multiple(bridge, **stubs),
            mock.patch.object(bridge.guildsocial, "plan_pass", plan_pass),
            self.assertLogs(bridge.log, "INFO") as logs,
        ):
            asyncio.run(bridge.Bridge._guild_social_once(this))
        return this, started, asked, "\n".join(logs.output)

    def test_the_group_is_started_and_kept_from_the_asks(self):
        this, started, asked, said = self.run_once()
        self.assertEqual(len(started), 1)
        names = set(started[0].composition.names)
        self.assertLessEqual({"Auren", "Tanky", "Healy"}, names)
        self.assertLessEqual(names, this._guild_run_names)
        held, kwargs = asked[0]
        self.assertEqual({held.get(n) for n in names}, {guildrun.IN_A_RUN})
        self.assertEqual(kwargs["room"], guildrun.limits().max_groups - 1)
        self.assertIn("seat lift: run 77: Cave sends Tanky:tank:warrior:60", said)

    def test_a_group_that_did_not_start_holds_nobody(self):
        this, _started, asked, said = self.run_once(start=lambda group: 0)
        self.assertEqual(asked[0][0], {})
        self.assertEqual(this._guild_run_names, set())
        self.assertIn("seat lift: Cave waiting: Auren (57) free", said)

    def test_a_failed_read_or_write_costs_the_guild_no_ask(self):
        def broken(*_args):
            raise bridge.pymysql.err.OperationalError(2013, "lost")

        for patches in ({"_fetch_lift_facts": broken}, {"start": broken}):
            this, _started, asked, _said = self.run_once(**patches)
            self.assertEqual(len(asked), 1)
            self.assertEqual(asked[0][0], {})
            self.assertEqual(this._guild_run_names, set())

    def test_the_switch_and_the_cap_leave_the_pass_as_it_was(self):
        with mock.patch.dict("os.environ", {"GUILD_SEAT_LIFT": "off"}):
            self.assertEqual(self.run_once()[1], [])
        full = guildrun.limits().max_groups
        self.assertEqual(self.run_once(_guild_runs_in_flight=lambda: full)[1], [])

    def test_a_family_and_a_raid_order_keep_their_members(self):
        for key in ("family", "raid_ordered"):
            _this, started, _asked, _said = self.run_once(
                lift_facts(**{key: {"Auren"}})
            )
            self.assertEqual(started, [], key)

    def test_the_two_at_the_raids_stone_stay_there(self):
        self.assertEqual(self.run_once(stone={"Auren"})[1], [])

    def test_no_approved_seat_below_sixty_reads_nothing(self):
        def unread(maps):
            raise AssertionError("read for nobody")

        found = social_facts()
        self.assertEqual(self.run_once(found, _fetch_lift_facts=unread)[1], [])

    def test_the_run_and_the_finder_row(self):
        log = []
        _this, (group,), _asked, _said = self.run_once()
        with (
            mock.patch.object(bridge, "_connect", lambda: _Conn(log)),
            mock.patch.object(bridge, "_wait_out_of_combat", lambda n, wait: []),
        ):
            self.assertTrue(bridge._start_lift_run(group))
        run, finder = (
            next(args for sql, args in log if sql.startswith("INSERT INTO " + table))
            for table in ("overseer_guild_run", "overseer_command")
        )
        self.assertEqual(run[5], guildrun.members_text(group.composition))
        self.assertEqual(run[6:8], (guildrun.LIFTED, guildrun.LIFTED))
        self.assertEqual(finder[0], "Tanky")
        self.assertEqual(finder[1], group.composition.command(group.door.keyword))
        self.assertTrue(any("SET command_id" in sql for sql, _args in log))

    def test_a_fight_starts_nothing(self):
        _this, (group,), _asked, _said = self.run_once()
        with (
            mock.patch.object(bridge, "_connect", side_effect=AssertionError),
            mock.patch.object(bridge, "_wait_out_of_combat", lambda n, wait: ["Auren"]),
        ):
            self.assertEqual(bridge._start_lift_run(group), 0)

    def test_the_snapshot_the_experience_line_is_read_from(self):
        cur = mock.Mock()
        cur.fetchall.return_value = [
            {"name": "Auren", "level": 57, "xp": 5},
            {"name": "Zappy", "level": 60, "xp": 0},
        ]
        said = json.loads(bridge._carry_snapshot(cur, "Zappy", ("Auren", "Zappy")))
        self.assertEqual(said["carrier"], "Zappy")
        self.assertEqual(said["members"]["Auren"], [57, 5])
        self.assertIsNone(
            bridge._carry_snapshot(cur, "Zappy", ("Auren", "Zappy", "Gone"))
        )


class ThePage(unittest.TestCase):
    def test_the_run_says_who_chose_it(self):
        view = {
            "dungeon": {"by": guildrun.LIFTED, "jev": "", "confidence": None},
            "composition": "spec-tank/spec-healer",
            "prior_runs": 0,
        }
        with mock.patch.object(guildrun, "_outcome_lines", return_value=[]):
            lines = guildrun._run_lines(view)
        self.assertEqual(
            lines[0], "dungeon: the most experience for its raid seats below level 60"
        )


if __name__ == "__main__":
    unittest.main()
