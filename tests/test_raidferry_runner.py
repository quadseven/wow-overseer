"""The bridge runner that walks, invites, casts and clicks a raid ferry (#4748).

A refused invite, a refused cast and a missed meeting each end the ferry:
the party is disbanded, every member is free again, and the reason is on
the one warning line. A mage with no rune writes nothing. The switch off
writes nothing. Names here are invented.
"""

import asyncio
import json
import logging
import os
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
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


def _party():
    return [
        _mage(),
        _person("Pax", role="healer", yards_from_meeting=30.0),
        _person("Bev", yards_from_meeting=50.0),
    ]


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
APPLIED = {"status": "applied", "detail": "", "result": "{}"}
DISBAND = {"status": "unchanged", "detail": "", "result": "{}"}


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
    """Bridge ferry methods, with the writes and the walk stubbed."""

    def __init__(self, mode="ok", party_rows=None):
        self.mode = mode
        self.rows = []
        self.commands = {}
        self.miss = set()
        self.held_during = set()
        self.refused = False
        self._raid_ferry_names = set()
        self._guild_run_names = set()
        self._raid_ferry_live = {}
        self._raid_ferry_failed = {}
        self.party_rows = list(party_rows) if party_rows is not None else None
        self._guild_walk_cap = lambda: 20_000.0

    async def _await_corps_answer(self, row_id, seconds):
        command = self.commands.get(row_id, "")
        if (
            self.mode == "invite"
            and command.startswith("party-up")
            and not self.refused
        ):
            self.refused = True
            return {
                "status": "error",
                "detail": "a helper is more than 100 yards from the leader",
                "result": "{}",
            }
        if self.mode == "cast" and command == "11418" and not self.refused:
            self.refused = True
            return {
                "status": "error",
                "detail": "the character is missing a reagent for that spell",
                "result": "{}",
            }
        if command.startswith("party-up"):
            return dict(FORMED)
        if command == "11418":
            return dict(MADE)
        if command == "use-portal":
            return dict(APPLIED)
        if command == "party-disband":
            return dict(DISBAND)
        return {"status": "error", "detail": "unscripted", "result": "{}"}

    async def _follow_guild_walk(self, label, holder, row_id, cap, insert, goal):
        self.held_during = set(self._raid_ferry_names)
        if self.mode == "miss" and holder == "Pax":
            return guildroute.WalkAnswer(guildroute.ENDED, "stood too far"), row_id
        return guildroute.WalkAnswer(guildroute.ARRIVED, "arrived"), row_id

    def _raid_ferry_party_rows(self, names):
        if self.party_rows is not None:
            return list(self.party_rows)
        if self.mode == "reform":
            return []
        rows = []
        for index, name in enumerate(names):
            rows.append(
                {
                    "name": name,
                    "guid": 1000 + index,
                    "map_id": 1,
                    "group_leader": 0 if index == 0 else 1000,
                }
            )
        return rows


for _name in (
    "_raid_ferry_loop",
    "_raid_ferry_once",
    "_raid_ferry_facts",
    "_run_raid_ferry",
    "_raid_ferry_step",
    "_raid_ferry_disband",
    "_raid_ferry_hold",
    "_raid_ferry_free",
    "_raid_ferry_remember",
    "_start_raid_ferry",
):
    setattr(_Bridge, _name, getattr(bridge.Bridge, _name))


def _patch(this):
    def insert(holder, row):
        row_id = 100 + len(this.rows)
        this.rows.append((holder, row.kind, row.command, row.source))
        this.commands[row_id] = row.command
        return row_id

    return mock.patch.object(bridge, "_insert_corps_row", insert)


def _drive(this, action):
    with _patch(this), _Logs() as logs:
        asyncio.run(this._run_raid_ferry(action))
    return logs


def _warnings(logs):
    return [text for level, text in logs.rows if level == "WARNING"]


class TheRunnerEndsAFerryThatFails(unittest.TestCase):
    def _action(self):
        action = raidferry.plan(_facts(_party()))
        self.assertEqual(action.word, raidferry.FERRY)
        return action

    def _free(self, this, action):
        self.assertFalse(set(action.hold) & set(this._raid_ferry_names))
        self.assertFalse(set(action.hold) & set(this._guild_run_names))

    def test_a_refused_invite_disbands_and_frees_and_says_why(self):
        this = _Bridge(mode="invite")
        action = self._action()
        logs = _drive(this, action)
        self.assertTrue(any(row[2] == "party-disband" for row in this.rows))
        self.assertTrue(all(row[3] == "raidferry" for row in this.rows))
        self.assertTrue(set(action.hold) <= this.held_during)
        self._free(this, action)
        warning = _warnings(logs)
        self.assertTrue(warning)
        self.assertTrue(any("more than 100 yards" in line for line in warning))
        self.assertTrue(any(line.startswith("raid ferry:") for line in warning))
        self.assertIn(GUILD, this._raid_ferry_failed)

    def test_a_refused_cast_disbands_and_frees_and_says_why(self):
        this = _Bridge(mode="cast")
        action = self._action()
        logs = _drive(this, action)
        self.assertTrue(any(row[2] == "party-disband" for row in this.rows))
        self._free(this, action)
        self.assertTrue(any("missing a reagent" in line for line in _warnings(logs)))
        self.assertIn(GUILD, this._raid_ferry_failed)

    def test_a_missed_meeting_disbands_and_frees_and_says_why(self):
        this = _Bridge(mode="miss")
        action = self._action()
        logs = _drive(this, action)
        self.assertTrue(any(row[2] == "party-disband" for row in this.rows))
        self.assertTrue(set(action.hold) <= this.held_during)
        self._free(this, action)
        self.assertTrue(any("stood too far" in line for line in _warnings(logs)))
        self.assertIn(GUILD, this._raid_ferry_failed)

    def test_a_party_that_stays_up_clicks_in_order_and_does_not_wait(self):
        this = _Bridge(mode="ok")
        action = self._action()
        logs = _drive(this, action)
        clicks = [row[0] for row in this.rows if row[2] == "use-portal"]
        self.assertEqual(clicks, ["Pax", "Bev"])
        self.assertEqual(
            sum(1 for row in this.rows if str(row[2]).startswith("party-up")), 1
        )
        self.assertTrue(any(row[2] == "party-disband" for row in this.rows))
        self.assertFalse(
            any(row[2].split()[0] in ("cross-to-map", "ride") for row in this.rows)
        )
        self._free(this, action)
        self.assertNotIn(GUILD, this._raid_ferry_failed)
        self.assertTrue(any("crossed Pax, Bev" in line for line in _warnings(logs)))

    def test_a_party_that_ends_when_the_leader_crosses_is_reformed_once(self):
        this = _Bridge(mode="reform")
        action = self._action()
        logs = _drive(this, action)
        ups = [row for row in this.rows if str(row[2]).startswith("party-up")]
        self.assertEqual(len(ups), 2)
        self.assertEqual(ups[1][0], "Bev")
        self.assertTrue(str(ups[1][2]).endswith("Mageo"))
        clicks = [row[0] for row in this.rows if row[2] == "use-portal"]
        self.assertEqual(clicks, ["Pax", "Bev"])
        self._free(this, action)
        self.assertNotIn(GUILD, this._raid_ferry_failed)
        self.assertTrue(any(line.startswith("raid ferry:") for line in _warnings(logs)))


class TheRunnerStandsDownWhenItShouldNotStart(unittest.TestCase):
    def test_the_switch_off_reads_nothing_and_writes_nothing(self):
        this = _Bridge()
        this.facts_reads = 0

        def facts():
            this.facts_reads += 1
            return ()

        this._raid_ferry_facts = facts
        with mock.patch.dict(os.environ, {"RAID_PORTAL_FERRY": "0"}), _patch(this):
            asyncio.run(this._raid_ferry_once())
        self.assertEqual(this.facts_reads, 0)
        self.assertEqual(this.rows, [])

    def test_a_mage_without_a_rune_writes_no_rows(self):
        this = _Bridge()
        found = _facts(
            [
                _mage(portal_runes=0, teleport_runes=0),
                _person("Pax"),
            ]
        )
        this._raid_ferry_facts = lambda: (found,)
        with mock.patch.dict(os.environ, {"RAID_PORTAL_FERRY": "1"}), _patch(this):
            asyncio.run(this._raid_ferry_once())
        self.assertEqual(this.rows, [])

    def test_the_guild_run_rebuild_keeps_ferry_names(self):
        text = open("bridge.py", encoding="utf-8").read()
        self.assertGreaterEqual(text.count("_raid_ferry_names(self)"), 3)


if __name__ == "__main__":
    unittest.main()
