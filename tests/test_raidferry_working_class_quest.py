"""Raid ferry respects seats actively working a class quest off the raid's
continent (#4748 / #4431).

With no raid order calling the seat (claims.RAID_ORDER), the ferry leaves a
seat alone while it stands off the raid's continent and its class quest has a
move to make there (`guildjobs.works_class_quest`, bounded by
`classquest.OWED_HOURS` without progress). When the job pass snapshot is older
than 30 minutes or not yet read after a deploy, an open class quest on that map
counts as working (still bounded by `classquest.OWED_HOURS`). Names here are
invented.
"""

import time
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import claims
    import classquest
    import guildjobs
    import raidferry

    from test_guildsocial_bridge import bridge


GUILD = "Redguild"
SHAMAN_CLASS = 7
MAGE_CLASS = 8
QUEST_KAL = 91526
QUEST_EK = 91529
SPELL_KAL = 98898
SPELL_EK = 98899


def _book():
    giver_kal = classquest.Spawn(
        guid=90001, entry=95901, map_id=1, x=-240.0, y=-4000.0, name="Kal Giver"
    )
    mob_kal = classquest.Spawn(
        guid=90002, entry=95893, map_id=1, x=-246.0, y=-4010.0, name="Kal Mob"
    )
    giver_ek = classquest.Spawn(
        guid=90003, entry=95902, map_id=0, x=100.0, y=100.0, name="EK Giver"
    )
    mob_ek = classquest.Spawn(
        guid=90004, entry=95894, map_id=0, x=120.0, y=120.0, name="EK Mob"
    )
    q_kal = classquest.Quest(
        id=QUEST_KAL,
        title="Trial of Flame",
        klass=SHAMAN_CLASS,
        min_level=10,
        races=0,
        prev=0,
        reward=SPELL_KAL,
        display=0,
        group=0,
        kills=((95893, 1),),
        starters=(giver_kal,),
        enders=(giver_kal,),
        fields=(mob_kal,),
    )
    q_ek = classquest.Quest(
        id=QUEST_EK,
        title="Trial of East",
        klass=SHAMAN_CLASS,
        min_level=10,
        races=0,
        prev=0,
        reward=SPELL_EK,
        display=0,
        group=0,
        kills=((95894, 1),),
        starters=(giver_ek,),
        enders=(giver_ek,),
        fields=(mob_ek,),
    )
    return classquest.Book(
        quests={QUEST_KAL: q_kal, QUEST_EK: q_ek},
        groups={
            (SHAMAN_CLASS, (SPELL_KAL,)): (QUEST_KAL,),
            (SHAMAN_CLASS, (SPELL_EK,)): (QUEST_EK,),
        },
    )


def _row(guid, name, **kw):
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
    base.update(kw)
    return base


class _FakeOwner:
    def __init__(self, book=None, called=(), working_by=None, owing=None):
        self._claims = claims.Claims(None)
        self._claims.walks.register(claims.RAID_ORDER, frozenset(called))
        self._class_book = book
        self._class_working_by = dict(working_by or {})
        self._class_owing = owing
        self._raid_ferry_names = set()
        self._guild_run_names = set()

    def _guild_walk_cap(self):
        return 20_000.0


class _FakeCursor:
    def __init__(
        self, crossings=(), queststatus=(), rewarded=(), spells=(), fail_on=""
    ):
        self.crossings = list(crossings)
        self.queststatus = list(queststatus)
        self.rewarded = list(rewarded)
        self.spells = list(spells)
        self.fail_on = fail_on
        self._last = []

    def execute(self, sql, params=()):
        if self.fail_on and self.fail_on in sql:
            raise PYMYSQL.err.MySQLError(1146, "table unreadable")
        if "overseer_command" in sql:
            self._last = list(self.crossings)
        elif "character_queststatus_rewarded" in sql:
            self._last = list(self.rewarded)
        elif "character_queststatus" in sql:
            self._last = list(self.queststatus)
        elif "character_spell" in sql:
            self._last = list(self.spells)
        else:
            self._last = []

    def fetchall(self):
        return list(self._last)


class WorkingClassQuestHereTests(unittest.TestCase):
    def _member(self, name="ShamanSeat", **kw):
        base = dict(
            name=name,
            guild=GUILD,
            role=guildjobs.RAIDER,
            class_id=SHAMAN_CLASS,
            race=2,
            level=60,
            map_id=1,
            x=-240.0,
            y=-4000.0,
            online=True,
            alive=True,
            raid_map=0,
            quest_log={QUEST_KAL: classquest.STATUS_INCOMPLETE},
            quests_done=frozenset({QUEST_EK}),
        )
        base.update(kw)
        return guildjobs.Member(**base)

    def test_seat_working_on_map1_is_reported(self):
        m = self._member()
        got = guildjobs.working_class_quest_here([m], _book(), (), now=1000.0)
        self.assertEqual(got, {"ShamanSeat"})

    def test_seat_whose_move_is_cross_back_to_map0_is_not_held(self):
        m = self._member(
            quest_log={QUEST_EK: classquest.STATUS_INCOMPLETE},
            quests_done=frozenset({QUEST_KAL}),
        )
        got = guildjobs.working_class_quest_here([m], _book(), (), now=1000.0)
        self.assertEqual(got, frozenset())

    def test_seat_past_owed_hours_without_progress_is_released(self):
        m = self._member()
        owing = classquest.Owing()
        mark = guildjobs.progress_mark(m)
        owing.idle(m.name, mark, 1000.0)
        after = 1000.0 + classquest.OWED_HOURS * 3600 + 60.0
        got = guildjobs.working_class_quest_here(
            [m], _book(), (), now=after, owing=owing
        )
        self.assertEqual(got, frozenset())


class FerryUsesJobPassAndColdFallbackTests(unittest.TestCase):
    MEETINGS = {
        raidferry.HORDE: {"guid": 424242, "entry": 6929, "x": 100.0, "y": 0.0},
    }

    def _members(self):
        return [
            _row(1, "Mageo", class_id=MAGE_CLASS, level=45),
            _row(2, "ShamanSeat", class_id=SHAMAN_CLASS, level=60, map_id=1),
            _row(3, "Bev", class_id=1, level=60, map_id=1),
            _row(4, "Cal", class_id=1, level=60, map_id=1),
        ]

    def _plan_with(self, cur, *, called=(), working_by=None, owing=None):
        owner = _FakeOwner(
            book=_book(), called=called, working_by=working_by, owing=owing
        )
        members = self._members()
        class_away = bridge._raid_ferry_class_away(owner, cur, members)
        spells = {1: {11418, 3563}}
        bags = {1: {raidferry.RUNE_PORTALS: 2, raidferry.RUNE_TELEPORT: 2}}
        live_names = {m["name"] for m in members if m["level"] >= 60}
        (facts,) = bridge._raid_ferry_assemble(
            owner,
            set(),
            self.MEETINGS,
            members,
            spells,
            bags,
            [],
            live_names,
            dict.fromkeys(live_names, "dps"),
            class_away=class_away,
        )
        return facts, raidferry.plan(facts)

    def test_fresh_job_pass_holds_seat_even_without_recent_crossing(self):
        cur = _FakeCursor()
        facts, action = self._plan_with(
            cur,
            working_by={GUILD: (time.monotonic(), frozenset({"ShamanSeat"}))},
        )
        by_name = {s.name: s for s in facts.seats}
        self.assertTrue(by_name["ShamanSeat"].class_quest_away)
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertNotIn("ShamanSeat", action.passengers)

    def test_cold_start_holds_seat_with_open_class_quest_on_that_map(self):
        cur = _FakeCursor(
            queststatus=[{"guid": 2, "quest": QUEST_KAL, "status": 3}],
        )
        facts, action = self._plan_with(cur, working_by={})
        by_name = {s.name: s for s in facts.seats}
        self.assertTrue(by_name["ShamanSeat"].class_quest_away)
        self.assertNotIn("ShamanSeat", action.passengers)

    def test_stale_job_pass_falls_back_to_open_class_quest_on_that_map(self):
        stale_ts = time.monotonic() - (bridge.RAID_FERRY_CLASS_WORK_STALE_SECONDS + 60)
        cur = _FakeCursor(
            queststatus=[{"guid": 2, "quest": QUEST_KAL, "status": 3}],
        )
        facts, action = self._plan_with(
            cur,
            working_by={GUILD: (stale_ts, frozenset())},
        )
        by_name = {s.name: s for s in facts.seats}
        self.assertTrue(by_name["ShamanSeat"].class_quest_away)
        self.assertNotIn("ShamanSeat", action.passengers)

    def test_cold_start_rides_when_open_class_quest_is_on_map0_not_map1(self):
        cur = _FakeCursor(
            queststatus=[{"guid": 2, "quest": QUEST_EK, "status": 3}],
        )
        facts, action = self._plan_with(cur, working_by={})
        by_name = {s.name: s for s in facts.seats}
        self.assertFalse(by_name["ShamanSeat"].class_quest_away)
        self.assertIn("ShamanSeat", action.passengers)

    def test_cold_start_rides_when_owing_expired_past_owed_hours(self):
        owing = classquest.Owing()
        owing.idle(
            "ShamanSeat",
            ("mark",),
            time.time() - (classquest.OWED_HOURS * 3600 + 60.0),
        )
        cur = _FakeCursor(
            queststatus=[{"guid": 2, "quest": QUEST_KAL, "status": 3}],
        )
        facts, action = self._plan_with(cur, working_by={}, owing=owing)
        by_name = {s.name: s for s in facts.seats}
        self.assertFalse(by_name["ShamanSeat"].class_quest_away)
        self.assertIn("ShamanSeat", action.passengers)

    def test_raid_called_seat_still_rides_over_working_and_cold_fallback(self):
        cur = _FakeCursor(
            queststatus=[{"guid": 2, "quest": QUEST_KAL, "status": 3}],
        )
        facts, action = self._plan_with(
            cur,
            called=("ShamanSeat",),
            working_by={GUILD: (time.monotonic(), frozenset({"ShamanSeat"}))},
        )
        by_name = {s.name: s for s in facts.seats}
        self.assertFalse(by_name["ShamanSeat"].class_quest_away)
        self.assertIn("ShamanSeat", action.passengers)

    def test_fresh_other_guild_does_not_suppress_cold_fallback_for_this_guild(self):
        cur = _FakeCursor(
            queststatus=[{"guid": 2, "quest": QUEST_KAL, "status": 3}],
        )
        facts, action = self._plan_with(
            cur,
            working_by={"Otherguild": (time.monotonic(), frozenset())},
        )
        by_name = {s.name: s for s in facts.seats}
        self.assertTrue(by_name["ShamanSeat"].class_quest_away)
        self.assertNotIn("ShamanSeat", action.passengers)

    def test_cold_start_unreadable_queststatus_leaves_ferry_as_today(self):
        cur = _FakeCursor(fail_on="character_queststatus")
        with mock.patch.object(bridge.log, "exception"):
            facts, action = self._plan_with(cur, working_by={})
        self.assertFalse(any(s.class_quest_away for s in facts.seats))
        self.assertIn("ShamanSeat", action.passengers)


if __name__ == "__main__":
    unittest.main()
