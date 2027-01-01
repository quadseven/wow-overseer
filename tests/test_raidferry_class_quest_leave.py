"""Raid ferry respects guildjobs class-quest leave (#4748).

A seat whose outward class-quest crossing is younger than
guildjobs.RAID_CLASS_AWAY_MINUTES and whose class quest is still open is
neither rider, leader, nor ferry mage, unless a raid order has called it
(claims.RAID_ORDER). Names here are invented.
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
QUEST_SHAMAN = 91526
QUEST_MAGE = 91947
SPELL_SHAMAN = 98898
SPELL_MAGE = 98899


def _book():
    """Minimal classquest.Book with one Horde shaman quest and one mage quest on map 1."""
    giver = classquest.Spawn(
        guid=90001, entry=95901, map_id=1, x=-240.0, y=-4000.0, name="Totem Giver"
    )
    shaman_q = classquest.Quest(
        id=QUEST_SHAMAN,
        title="Trial of Flame",
        klass=SHAMAN_CLASS,
        min_level=10,
        races=0,
        prev=0,
        reward=SPELL_SHAMAN,
        display=0,
        group=0,
        starters=(giver,),
        enders=(giver,),
    )
    mage_q = classquest.Quest(
        id=QUEST_MAGE,
        title="Trial of Frost",
        klass=MAGE_CLASS,
        min_level=30,
        races=0,
        prev=0,
        reward=SPELL_MAGE,
        display=0,
        group=0,
        starters=(giver,),
        enders=(giver,),
    )
    return classquest.Book(
        quests={QUEST_SHAMAN: shaman_q, QUEST_MAGE: mage_q},
        groups={
            (SHAMAN_CLASS, (SPELL_SHAMAN,)): (QUEST_SHAMAN,),
            (MAGE_CLASS, (SPELL_MAGE,)): (QUEST_MAGE,),
        },
    )


def _seat(name, **kw):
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
        class_quest_away=False,
    )
    base.update(kw)
    return raidferry.Seat(name=name, **base)


def _mage(name="Mageo", **kw):
    base = dict(
        class_id=MAGE_CLASS,
        level=45,
        raid_map=None,
        spells=(11418, 3563),
        portal_runes=1,
        teleport_runes=1,
        yards_from_meeting=15.0,
    )
    base.update(kw)
    return _seat(name, **base)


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
    def __init__(self, book=None, called=()):
        self._claims = claims.Claims(None)
        self._claims.walks.register(claims.RAID_ORDER, frozenset(called))
        self._class_book = book
        self._class_working_by = {GUILD: (time.monotonic(), frozenset())}
        self._raid_ferry_names = set()
        self._guild_run_names = set()

    def _guild_walk_cap(self):
        return 20_000.0


class _FakeCursor:
    """Stub cursor keyed by table name in SQL."""

    def __init__(
        self,
        crossings=(),
        queststatus=(),
        rewarded=(),
        spells=(),
        fail_on="",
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
            prefix = str(params[0]).rstrip("%")
            self._last = [r for r in self.crossings if r["source"].startswith(prefix)]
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


def _cross_row(name, age, *, command="cross-to-map map:1", status="applied"):
    return {
        "target_name": name,
        "command": command,
        "source": f"guildjobs:{classquest.CROSS_ACTION}:{name}",
        "status": status,
        "age": age,
    }


class PlannerRespectsClassQuestLeave(unittest.TestCase):
    def test_away_seat_is_neither_rider_nor_leader(self):
        seats = [
            _mage(),
            _seat("Pax", class_quest_away=True),
            _seat("Bev"),
            _seat("Cal"),
        ]
        action = raidferry.plan(_facts(seats))
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertNotIn("Pax", action.passengers)
        self.assertEqual(action.passengers, ("Bev", "Cal"))

    def test_away_only_non_roster_seat_cannot_lead(self):
        seats = [
            _mage(),
            _seat("Pax", on_roster=False, class_quest_away=True),
            _seat("Bev", on_roster=True),
            _seat("Cal", on_roster=True),
        ]
        action = raidferry.plan(_facts(seats))
        self.assertEqual(action.word, raidferry.NONE)

    def test_away_mage_is_not_taken_off_its_class_quest(self):
        seats = [
            _mage("Mageo", class_quest_away=True),
            _seat("Bev"),
            _seat("Cal"),
        ]
        action = raidferry.plan(_facts(seats))
        self.assertEqual(action.word, raidferry.NONE)

    def test_free_mage_is_picked_when_other_mage_is_away_on_class_quest(self):
        seats = [
            _mage("MageAway", class_quest_away=True, yards_from_meeting=5.0),
            _mage("MageFree", class_quest_away=False, yards_from_meeting=50.0),
            _seat("Bev"),
            _seat("Cal"),
        ]
        action = raidferry.plan(_facts(seats))
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertEqual(action.mage, "MageFree")

    def test_away_level60_mage_does_not_solo_teleport(self):
        seats = [
            _mage("Mageo", level=60, raid_map=0, class_quest_away=True),
        ]
        action = raidferry.plan(_facts(seats))
        self.assertEqual(action.word, raidferry.NONE)

    def test_free_mage_can_solo_teleport_when_only_other_seat_is_class_away(self):
        seats = [
            _mage("Mageo", level=60, raid_map=0, class_quest_away=False),
            _seat("Pax", class_quest_away=True),
        ]
        action = raidferry.plan(_facts(seats))
        self.assertEqual(action.word, raidferry.TELEPORT)
        self.assertEqual(action.mage, "Mageo")


class BridgeLoadsClassQuestLeave(unittest.TestCase):
    MEETINGS = {
        raidferry.HORDE: {"guid": 424242, "entry": 6929, "x": 100.0, "y": 0.0},
    }

    def _plan_with(self, members, cur, *, called=(), book=None):
        owner = _FakeOwner(book=book if book is not None else _book(), called=called)
        class_away = bridge._raid_ferry_class_away(owner, cur, members)
        spells = {1: {11418, 3563}}
        bags = {
            1: {raidferry.RUNE_PORTALS: 2, raidferry.RUNE_TELEPORT: 2},
        }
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

    def _members(self):
        return [
            _row(1, "Mageo", class_id=MAGE_CLASS, level=45),
            _row(2, "ShamanSeat", class_id=SHAMAN_CLASS, level=60),
            _row(3, "Bev", class_id=1, level=60),
            _row(4, "Cal", class_id=1, level=60),
        ]

    def test_away_class_quest_seat_stays(self):
        cur = _FakeCursor(
            crossings=[
                _cross_row("ShamanSeat", 30),
                _cross_row("ShamanSeat", 5, status="error"),
            ],
            queststatus=[{"guid": 2, "quest": QUEST_SHAMAN, "status": 3}],
        )
        facts, action = self._plan_with(self._members(), cur)
        by_name = {s.name: s for s in facts.seats}
        self.assertTrue(by_name["ShamanSeat"].class_quest_away)
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertNotIn("ShamanSeat", action.passengers)

    def test_seat_crossed_to_pick_up_owed_class_quest_stays(self):
        cur = _FakeCursor(
            crossings=[_cross_row("ShamanSeat", 15)],
        )
        facts, action = self._plan_with(self._members(), cur)
        by_name = {s.name: s for s in facts.seats}
        self.assertTrue(by_name["ShamanSeat"].class_quest_away)
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertNotIn("ShamanSeat", action.passengers)

    def test_raid_called_seat_rides(self):
        cur = _FakeCursor(
            crossings=[_cross_row("ShamanSeat", 30)],
            queststatus=[{"guid": 2, "quest": QUEST_SHAMAN, "status": 3}],
        )
        facts, action = self._plan_with(self._members(), cur, called=("ShamanSeat",))
        by_name = {s.name: s for s in facts.seats}
        self.assertFalse(by_name["ShamanSeat"].class_quest_away)
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertIn("ShamanSeat", action.passengers)

    def test_seat_whose_class_quest_is_done_rides(self):
        cur = _FakeCursor(
            crossings=[_cross_row("ShamanSeat", 30)],
            rewarded=[{"guid": 2, "quest": QUEST_SHAMAN}],
        )
        facts, action = self._plan_with(self._members(), cur)
        by_name = {s.name: s for s in facts.seats}
        self.assertFalse(by_name["ShamanSeat"].class_quest_away)
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertIn("ShamanSeat", action.passengers)

    def test_seat_away_longer_than_120_minutes_rides(self):
        cur = _FakeCursor(
            crossings=[_cross_row("ShamanSeat", guildjobs.RAID_CLASS_AWAY_MINUTES + 1)],
            queststatus=[{"guid": 2, "quest": QUEST_SHAMAN, "status": 3}],
        )
        facts, action = self._plan_with(self._members(), cur)
        by_name = {s.name: s for s in facts.seats}
        self.assertFalse(by_name["ShamanSeat"].class_quest_away)
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertIn("ShamanSeat", action.passengers)

    def test_unreadable_command_table_leaves_ferry_as_today(self):
        cur = _FakeCursor(fail_on="overseer_command")
        with mock.patch.object(bridge.log, "exception"):
            facts, action = self._plan_with(self._members(), cur)
        self.assertFalse(any(s.class_quest_away for s in facts.seats))
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertIn("ShamanSeat", action.passengers)

    def test_unreadable_queststatus_table_leaves_ferry_as_today(self):
        cur = _FakeCursor(
            crossings=[_cross_row("ShamanSeat", 30)],
            fail_on="character_queststatus",
        )
        with mock.patch.object(bridge.log, "exception"):
            facts, action = self._plan_with(self._members(), cur)
        self.assertFalse(any(s.class_quest_away for s in facts.seats))
        self.assertEqual(action.word, raidferry.FERRY)
        self.assertIn("ShamanSeat", action.passengers)

    def test_mage_away_on_own_class_quest_is_not_taken(self):
        cur = _FakeCursor(
            crossings=[_cross_row("Mageo", 25)],
            queststatus=[{"guid": 1, "quest": QUEST_MAGE, "status": 3}],
        )
        facts, action = self._plan_with(self._members(), cur)
        by_name = {s.name: s for s in facts.seats}
        self.assertTrue(by_name["Mageo"].class_quest_away)
        self.assertEqual(action.word, raidferry.NONE)


if __name__ == "__main__":
    unittest.main()
