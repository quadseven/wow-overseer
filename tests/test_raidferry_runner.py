"""The bridge runner of a raid ferry (#4748): it follows the walks, writes the
invites, casts and clicks raidferry asks for, and lets everybody go at the end.
Names here are invented.
"""

import asyncio
import dataclasses
import json
import logging
import os
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import claims
    import guildroute
    import raidferry

    from test_guildsocial_bridge import bridge


GUILD = "Redguild"


def _person(name, **kw):
    base = dict(
        guild=GUILD,
        faction="horde",
        race=2,
        class_id=1,
        level=60,
        map_id=1,
        raid_map=0,
        online=True,
        alive=True,
        in_combat=False,
        grouped=False,
        follows=False,
        on_roster=False,
        family_campaign=False,
        spells=(),
        portal_runes=0,
        teleport_runes=0,
        role="dps",
        yards_from_meeting=40.0,
        busy=False,
    )
    base.update(kw)
    return raidferry.Seat(name=name, **base)


def _mage(**kw):
    base = dict(
        class_id=8,
        level=40,
        raid_map=None,
        spells=(11418, 3563),
        portal_runes=1,
        teleport_runes=1,
        yards_from_meeting=15.0,
    )
    base.update(kw)
    return _person("Mageo", **base)


def _facts(seats, **kw):
    base = dict(
        guild=GUILD,
        faction="horde",
        now=10_000.0,
        meeting_guid=424242,
        walk_cap=20_000,
        running=False,
        failed_at=None,
        taken=(),
    )
    base.update(kw)
    return raidferry.Facts(seats=tuple(seats), **base)


def _plan(**mage):
    riders = [_person(name) for name in ("Pax", "Bev", "Cal")]
    return raidferry.plan(_facts([_mage(**mage), *riders]))


FORMED = {
    "status": "applied",
    "detail": "",
    "result": json.dumps({"phase": "formed"}),
}
MADE = {
    "status": "applied",
    "detail": "",
    "result": json.dumps({"outcome": "made"}),
}
MOVED = {
    "status": "applied",
    "detail": "",
    "result": json.dumps({"outcome": "moved"}),
}
APPLIED = {"status": "applied", "detail": "", "result": "{}"}
TOO_FAR = {
    "status": "error",
    "detail": "refused: see result",
    "result": json.dumps({"why": "'Cal': a helper is too far away"}),
}
NO_REAGENT = {
    "status": "error",
    "detail": "the character is missing a reagent for that spell",
    "result": "{}",
}


class _Logs(logging.Handler):
    def __init__(self):
        super().__init__()
        self.rows = []

    def emit(self, record):
        self.rows.append((record.levelname, record.getMessage()))

    def __enter__(self):
        self.old = bridge.log.level
        bridge.log.addHandler(self)
        bridge.log.setLevel(logging.INFO)
        return self

    def __exit__(self, *exc):
        bridge.log.removeHandler(self)
        bridge.log.setLevel(self.old)
        return False


class _Bridge:
    """Bridge ferry methods, with the rows, the walks and the realm stubbed."""

    def __init__(self, walks=None, answers=None):
        self.rows = []
        self.commands = {}
        self.walks = dict(walks or {})
        self.answers = {key: list(value) for key, value in (answers or {}).items()}
        self.turns = []
        self.held_during = set()
        self._claims = claims.Claims(None)
        self._raid_ferry_names = set()
        self._guild_run_names = set()

    def rows_of(self, holder):
        return [row for row in self.rows if row[0] == holder]

    async def _await_corps_answer(self, row_id, seconds):
        command = self.commands[row_id]
        verb = command.split(" ", 1)[0]
        if self.answers.get(verb):
            return self.answers[verb].pop(0)
        known = {"party-up": FORMED, "11418": MADE, "3567": MOVED}
        return dict(known.get(verb, APPLIED))

    async def _follow_guild_walk(self, label, holder, row_id, cap, insert, goal):
        self.held_during = set(self._raid_ferry_names)
        said = self.walks.get(holder) or []
        why = said.pop(0) if said else ""
        if why == "never":
            await asyncio.sleep(3600)
        state = guildroute.ENDED if why else guildroute.ARRIVED
        return guildroute.WalkAnswer(state, why or "arrived"), row_id

    async def _wait_far_turn(self, step, deadline):
        self.turns.append((step.holder, bridge._far_walk_kind(step)))
        return True


for _name in (
    "_raid_ferry_once",
    "_run_raid_ferry",
    "_raid_ferry_disband",
    "_raid_ferry_hold",
    "_raid_ferry_free",
    "_raid_ferry_remember",
    "_start_raid_ferry",
    "_raid_ferry_task_done",
):
    setattr(_Bridge, _name, getattr(bridge.Bridge, _name))


def _patch(this):
    def insert(holder, row):
        row_id = 100 + len(this.rows)
        this.rows.append((holder, row.kind, row.command, row.source))
        this.commands[row_id] = row.command
        return row_id

    return mock.patch.object(bridge, "_insert_corps_row", insert)


def _drive(this, action, busy=0):
    with (
        _patch(this),
        _Logs() as logs,
        mock.patch.object(raidferry, "RETRY_SECONDS", 0),
        mock.patch.object(raidferry, "BUSY_SECONDS", busy),
    ):
        asyncio.run(this._run_raid_ferry(action))
    return [text for level, text in logs.rows if level == "WARNING"]


def _verbs(this, holder=None):
    return [row[2].split(" ", 1)[0] for row in this.rows if holder in (None, row[0])]


class TheRunnerCarriesAFerry(unittest.TestCase):
    def _ended(self, this, action):
        self.assertEqual(this.rows[-1][2], "party-disband")
        self.assertTrue(all(row[3] == "raidferry" for row in this.rows))
        self.assertTrue(set(action.hold) <= this.held_during)
        self.assertEqual(this._raid_ferry_names, set())
        self.assertEqual(this._guild_run_names, set())

    def test_everybody_walks_then_crosses(self):
        this, action = _Bridge(), _plan()
        said = _drive(this, action)
        self._ended(this, action)
        self.assertEqual(_verbs(this)[:4], ["walk-to-spawn"] * 4)
        self.assertEqual(
            _verbs(this)[4:],
            ["party-up", "11418", *["use-portal"] * 3, "party-disband"],
        )
        self.assertIn("crossed Bev, Cal, Pax", said[-1])
        self.assertEqual(this._raid_ferry_failed, {})

    def test_who_misses_the_meeting_is_left_out(self):
        this, action = _Bridge(walks={"Pax": ["character is dead"]}), _plan()
        said = _drive(this, action)
        self._ended(this, action)
        self.assertIn(
            "crossed Bev, Cal; did not cross Pax (character is dead)", said[-1]
        )

    def _stalled(self, action, start=2442, now=2438, home=1, broken=False):
        """Drive one ferry whose Pax stalls; who was sent home, and the line."""
        stall = "stopped getting nearer the spawn"
        this = _Bridge(walks={"Pax": [stall]})
        result = {"outcome": "stalled", "start_yards": start, "yards_now": now}
        conn = mock.MagicMock()
        cur = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = {"home_map": home}
        sent = []
        answer = mock.Mock(return_value={"result": json.dumps(result)})
        if broken:
            answer.side_effect = RuntimeError("the read failed")
        with (
            mock.patch.object(bridge, "_command_answer", answer),
            mock.patch.object(bridge, "_connect", return_value=conn),
            mock.patch.object(
                bridge, "_insert_hearth", lambda *asked: sent.append(asked) or 7
            ),
        ):
            said = _drive(this, action)
        self._ended(this, action)
        self.assertIn("crossed Bev, Cal; did not cross Pax (%s)" % stall, said[-1])
        return sent

    def test_a_member_that_cannot_leave_its_spot_uses_its_own_stone(self):
        self.assertEqual(self._stalled(_plan()), [("Pax", "raidferry")])

    def _asked_to_fly(self, book=None, roster=(), broken=False):
        """Drive one ferry with Pax far away; the strategy orders it wrote."""
        riders = [_person("Pax", yards_from_meeting=8000.0)]
        riders += [_person(name) for name in ("Bev", "Cal")]
        action = raidferry.plan(_facts([_mage(), *riders]))
        action = dataclasses.replace(action, roster=roster)
        this, sent = _Bridge(), []

        def insert(cmd):
            if broken:
                raise RuntimeError("the write failed")
            self.assertEqual(this.rows_of("Pax"), [])
            sent.append((cmd.target_name, cmd.command, cmd.source))
            this.commands[7] = cmd.command
            return 7

        with (
            mock.patch.object(bridge, "_insert_command", insert),
            mock.patch.object(bridge, "_memo_read", return_value={}),
            mock.patch.object(bridge.strategybook, "book", return_value=book or {}),
        ):
            said = _drive(this, action)
        self._ended(this, action)
        self.assertIn("crossed Bev, Cal, Pax", said[-1])
        return sent

    def test_a_far_member_may_fly_before_its_walk_begins(self):
        self.assertEqual(self._asked_to_fly(), [("Pax", "nc +new rpg", "raidferry")])

    def test_a_member_told_to_stand_keeps_its_orders(self):
        page = {bridge.strategybook.canonical("Pax"): {"nc": {"new rpg": "-"}}}
        self.assertEqual(self._asked_to_fly(book=page), [])

    def test_a_family_member_s_strategies_are_not_touched(self):
        self.assertEqual(self._asked_to_fly(roster=("Pax",)), [])

    def test_a_failed_strategy_order_does_not_end_the_ferry(self):
        self.assertEqual(self._asked_to_fly(broken=True), [])

    def test_a_member_that_came_nearer_keeps_its_stone(self):
        self.assertEqual(self._stalled(_plan(), now=900), [])

    def test_a_home_on_another_continent_is_no_help(self):
        self.assertEqual(self._stalled(_plan(), home=571), [])

    def test_a_family_member_is_left_to_its_own_pass(self):
        action = dataclasses.replace(_plan(), roster=("Pax",))
        self.assertEqual(self._stalled(action), [])

    def test_a_failed_read_does_not_end_the_ferry(self):
        self.assertEqual(self._stalled(_plan(), broken=True), [])

    def test_a_member_still_walking_is_not_waited_for_past_the_gathering(self):
        this, action = _Bridge(walks={"Pax": ["never"]}), _plan()
        with (
            mock.patch.object(raidferry, "GATHER_SECONDS", 0),
            mock.patch.object(bridge, "MAIL_WALK_POLL_SECONDS", 0.05),
        ):
            said = _drive(this, action)
        self._ended(this, action)
        self.assertIn("Pax (still on the way)", said[-1])

    def test_a_walk_the_realm_has_no_room_for_waits_its_turn(self):
        full = bridge.classquest.REALM_FULL_REASON
        this = _Bridge(walks={"Pax": [full, full]})
        said = _drive(this, _plan())
        self.assertEqual(this.turns, [("Pax", 1), ("Pax", 1)])
        self.assertIn("crossed Bev, Cal, Pax", said[-1])

    def test_a_mage_on_a_flight_is_asked_again_and_the_ferry_goes(self):
        flying = "character is on a flight path"
        this, action = _Bridge(walks={"Mageo": [flying, flying]}), _plan()
        said = _drive(this, action)
        self._ended(this, action)
        self.assertEqual(_verbs(this, "Mageo"), [*["walk-to-spawn"] * 3, "11418"])
        self.assertIn("crossed Bev, Cal, Pax", said[-1])

    def test_a_passenger_whose_old_walk_still_runs_is_asked_again(self):
        walking = "a walk is already under way for this character"
        this, action = _Bridge(walks={"Pax": [walking]}), _plan()
        said = _drive(this, action)
        self.assertEqual(_verbs(this, "Pax")[:2], ["walk-to-spawn"] * 2)
        self.assertIn("crossed Bev, Cal, Pax", said[-1])

    def test_a_busy_mage_is_not_asked_past_the_gathering(self):
        flying = "character is on a flight path"
        this, action = _Bridge(walks={"Mageo": [flying] * 9}), _plan()
        with mock.patch.object(raidferry, "GATHER_SECONDS", 0):
            said = _drive(this, action)
        self.assertEqual(_verbs(this, "Mageo"), ["walk-to-spawn"])
        self.assertIn("(Mageo: %s)" % flying, said[-1])

    def test_a_far_mage_on_the_move_is_asked_for_its_teleport_again_soon(self):
        moving = {
            "status": "error",
            "detail": "character is moving",
            "result": "{}",
        }
        this = _Bridge(answers={"3567": [moving, moving]})
        spells = (11418, 3567)
        far = dict(spells=spells, teleport_runes=2, yards_from_meeting=9000.0)
        waits = []
        sleep = asyncio.sleep

        async def noted(seconds):
            waits.append(seconds)
            await sleep(0)

        with mock.patch.object(bridge.asyncio, "sleep", noted):
            _drive(this, _plan(**far), busy=30.0)
        self.assertEqual(
            _verbs(this, "Mageo"), ["3567", "3567", "3567", "walk-to-spawn", "11418"]
        )
        self.assertNotIn(30.0, waits)

    def test_the_line_names_the_mage_that_never_came(self):
        riders = {name: ["never"] for name in ("Pax", "Bev", "Cal")}
        this = _Bridge(walks={"Mageo": ["character is dead"], **riders})
        said = _drive(this, _plan())
        self.assertIn("Pax (still on the way)", said[-1])
        self.assertTrue(said[-1].endswith("(Mageo: character is dead)"), said[-1])

    def test_a_far_mage_in_a_fight_is_asked_for_its_teleport_again(self):
        fight = {
            "status": "error",
            "detail": "the character is in combat",
            "result": "{}",
        }
        this = _Bridge(answers={"3567": [fight]})
        spells = (11418, 3567)
        far = dict(spells=spells, teleport_runes=2, yards_from_meeting=9000.0)
        _drive(this, _plan(**far))
        self.assertEqual(
            _verbs(this, "Mageo"), ["3567", "3567", "walk-to-spawn", "11418"]
        )

    def test_a_far_mage_teleports_to_the_city_before_it_walks(self):
        this = _Bridge()
        spells = (11418, 3567)
        far = dict(spells=spells, teleport_runes=2, yards_from_meeting=9000.0)
        _drive(this, _plan(**far))
        self.assertEqual(_verbs(this, "Mageo"), ["3567", "walk-to-spawn", "11418"])

    def test_a_helper_the_invite_names_is_left_out(self):
        this, action = _Bridge(answers={"party-up": [TOO_FAR]}), _plan()
        said = _drive(this, action)
        self._ended(this, action)
        self.assertIn("crossed Bev, Pax", said[-1])
        self.assertIn("Cal", said[-1].split("did not cross")[1])

    def test_a_cast_refused_to_the_end_carries_nobody_and_waits(self):
        this = _Bridge(answers={"11418": [NO_REAGENT] * 9})
        action = _plan(portal_runes=5)
        said = _drive(this, action)
        self._ended(this, action)
        self.assertEqual(_verbs(this).count("11418"), raidferry.MAX_CASTS)
        self.assertIn("missing a reagent", said[-1])
        self.assertIn(GUILD, this._raid_ferry_failed)

    def test_a_ferry_that_is_cancelled_lets_everybody_go(self):
        this, action = _Bridge(walks={"Mageo": ["never"]}), _plan()

        async def cancel():
            task = asyncio.ensure_future(this._run_raid_ferry(action))
            await asyncio.sleep(0.1)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        with _patch(this):
            asyncio.run(cancel())
        self.assertEqual(this._raid_ferry_names, set())


class TheRunnerStandsDownWhenItShouldNotStart(unittest.TestCase):
    def _once(self, this, found, switch="1"):
        this._raid_ferry_facts = lambda: found
        with mock.patch.dict(os.environ, {"RAID_PORTAL_FERRY": switch}), _patch(this):
            asyncio.run(this._raid_ferry_once())

    def _found(self, **mage):
        return (_facts([_mage(**mage), _person("Pax"), _person("Bev")]),)

    def test_the_switch_off_reads_nothing(self):
        this = _Bridge()
        self._once(this, None, "0")
        self.assertEqual(this.rows, [])
        self.assertFalse(hasattr(this, "_raid_ferry_live"))

    def test_a_mage_without_a_rune_writes_no_rows(self):
        this = _Bridge()
        self._once(this, self._found(portal_runes=0, teleport_runes=0))
        self.assertEqual(this._raid_ferry_live, {})

    def test_a_planned_ferry_holds_its_members_at_once(self):
        this = _Bridge()
        started = []
        this._start_raid_ferry = started.append
        self._once(this, self._found())
        self.assertEqual(len(started), 1)
        self.assertEqual(this._raid_ferry_names, {"Mageo", "Pax", "Bev"})
        self.assertLessEqual({"Mageo", "Pax", "Bev"}, this._claims.guild_busy(this))

    def test_a_started_ferry_is_kept_until_it_is_over(self):
        this = _Bridge()
        seen = []

        async def run():
            this._raid_ferry_facts = lambda: self._found()
            await this._raid_ferry_once()
            task = this._raid_ferry_live[GUILD]
            await this._raid_ferry_once()
            seen.append(this._raid_ferry_live[GUILD] is task)
            await task
            await asyncio.sleep(0)

        with mock.patch.dict(os.environ, {"RAID_PORTAL_FERRY": "1"}), _patch(this):
            asyncio.run(run())
        self.assertEqual(seen, [True])
        self.assertEqual(this._raid_ferry_live, {})
        self.assertEqual(_verbs(this).count("party-up"), 1)

    def test_a_ferry_cancelled_before_it_began_lets_everybody_go(self):
        this = _Bridge()

        async def run():
            this._raid_ferry_facts = lambda: self._found()
            await this._raid_ferry_once()
            task = this._raid_ferry_live[GUILD]
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await asyncio.sleep(0)

        with mock.patch.dict(os.environ, {"RAID_PORTAL_FERRY": "1"}), _patch(this):
            asyncio.run(run())
        self.assertEqual(this.rows, [])
        self.assertEqual(this._raid_ferry_names, set())
        self.assertEqual(this._raid_ferry_live, {})

    def test_a_member_another_pass_took_since_the_read_stops_it(self):
        this = _Bridge()
        this._job_steps = {"Pax": object()}
        self._once(this, self._found())
        self.assertEqual(this._raid_ferry_names, set())
        self.assertEqual(this._raid_ferry_live, {})


class TheReadBecomesSeats(unittest.TestCase):
    MEETINGS = {
        raidferry.HORDE: {"guid": 424242, "entry": 6929, "x": 100.0, "y": 0.0},
        raidferry.ALLIANCE: {"guid": 515151, "entry": 7733, "x": 160.0, "y": 0.0},
    }

    def _facts(self, members, live_names, cleared=(), roster=()):
        this = _Bridge()
        this._guild_walk_cap = lambda: 20_000.0
        spells = {1: {11418}, 5: {10059}}
        bags = {1: {raidferry.RUNE_PORTALS: 3}, 5: {raidferry.RUNE_PORTALS: 3}}
        return bridge._raid_ferry_assemble(
            this,
            set(cleared),
            self.MEETINGS,
            members,
            spells,
            bags,
            roster,
            live_names,
            dict.fromkeys(live_names, "dps"),
        )

    def _row(self, guid, name, **kw):
        base = dict(
            guid=guid,
            name=name,
            guild=GUILD,
            race=2,
            class_id=1,
            level=60,
            map_id=1,
            x=130.0,
            y=40.0,
            in_combat=0,
            health=100,
            group_leader=0,
        )
        return dict(base, **kw)

    def _members(self):
        return [
            self._row(1, "Mageo", class_id=8),
            self._row(2, "Pax"),
            self._row(3, "Bev"),
            self._row(4, "Ned", level=58),
        ]

    def test_a_read_guild_plans_a_ferry(self):
        (found,) = self._facts(self._members(), {"Pax", "Bev", "Ned"})
        action = raidferry.plan(found)
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertEqual((action.mage, action.passengers), ("Mageo", ("Bev", "Pax")))
        self.assertEqual(action.runes, 3)
        self.assertEqual({s.yards_from_meeting for s in found.seats}, {50.0})

    def test_an_alliance_guild_meets_at_the_neutral_inn(self):
        members = [
            self._row(5, "Lumo", class_id=8, race=1, guild="Blueguild"),
            self._row(6, "Tib", race=3, guild="Blueguild"),
            self._row(7, "Wen", race=4, guild="Blueguild"),
        ]
        (found,) = self._facts(members, {"Tib", "Wen"})
        self.assertEqual(found.faction, raidferry.ALLIANCE)
        self.assertEqual(found.meeting_guid, 515151)
        action = raidferry.plan(found)
        self.assertEqual((action.mage, action.passengers), ("Lumo", ("Tib", "Wen")))
        self.assertEqual(action.route.portal, 10059)

    def test_a_guild_that_cleared_the_raid_needs_no_ferry(self):
        (found,) = self._facts(self._members(), {"Pax", "Bev"}, cleared=[GUILD])
        self.assertEqual(raidferry.plan(found).word, raidferry.NONE)

    def test_a_family_on_a_dungeon_job_is_not_taken(self):
        roster = [
            {"name": "Pax", "family": "Red", "job": "dungeon"},
            {"name": "Bev", "family": "Red", "job": "farm"},
        ]
        (found,) = self._facts(self._members(), {"Pax", "Bev"}, roster=roster)
        self.assertEqual(
            {s.name for s in found.seats if s.family_campaign}, {"Pax", "Bev"}
        )


if __name__ == "__main__":
    unittest.main()
