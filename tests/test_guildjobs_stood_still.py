"""A guild member that stands on one spot with nothing moving it hearths home.

Measured on the dev realm on 2026-10-10 (UTC 04:30): Highlights, a level 7
Blood Elf warlock of Bonkers, had stood at one point in Eversong Woods for
10.8 hours played at her level, the bridge writing her nothing since a gear buy
at 15:56 the day before. Her own AI picked a grind spot or an innkeeper every
few minutes and gave each up, "stuck when moving far", 119 times in 3.2 hours,
every time from the same point. Diggo (Cave, 14, Teldrassil, 67.9 hours at his
level), Dug (Cave, 15, Bloodmyst Isle, 54 hours) and Totta (Cave, 23, Elwynn
Forest) stood the same way, and nothing noticed: the pass reads no position
history, and a member with no job and no outgrown zone gets no step.

A player whose character will not move from a spot uses the hearthstone. So a
member that has stood within STILL_YARDS of one point for STILL_MINUTES, alive,
out of combat, below the level cap (or capped with a home that fits it), with
no level gained and no guild job row the module did not refuse written for it in
that time, hearths home to its inn (kind='hearth' `use`, the
gear walk's hearth), where its own AI starts again.
"""

import pathlib
import unittest
from unittest import mock

import classquest
import guildjobs
import guildlevel
import guildroute
import legacy_ladder
import standstill
from test_guildsocial_bridge import bridge

OUTLAND, EASTERN_KINGDOMS, KALIMDOR = 530, 0, 1
BLOOD_ELF, WARLOCK = 10, 9
EVERSONG, WAILING_CAVERNS = 3430, 718
MINUTE = 60.0


def setUpModule():
    # These pin the one-hour hearth of a member named after a seat; a seat's
    # longer wait is in test_seats_stand_still.py.
    legacy_ladder.switch_off()


def member(name="Highlights", **over):
    base = dict(
        name=name,
        guild="Bonkers",
        role=guildjobs.RAIDER,
        level=7,
        class_id=WARLOCK,
        race=BLOOD_ELF,
        online=True,
        map_id=OUTLAND,
        x=9436.78,
        y=-6316.45,
        zone_id=EVERSONG,
        money=0,
        eligible=True,
    )
    base.update(over)
    return guildjobs.Member(**base)


def plan(members, **kw):
    kw.setdefault("masters", {"Cave": "Grug", "Bonkers": "Zug"})
    kw.setdefault("cap", guildroute.FAR_WALK_YARDS)
    return guildjobs.plan(members, **kw)


def hearths(result):
    return [s for s in result.steps if s.action == "hearth"]


def row(name, action, age, status="applied"):
    return guildjobs.Recent(name, action, age, status)


class TheClock(unittest.TestCase):
    def test_a_member_on_one_spot_counts_up(self):
        anchors = standstill.track({}, [member()], 0.0)
        anchors = standstill.track(anchors, [member(x=9440.0)], 30 * MINUTE)
        anchors = standstill.track(anchors, [member(y=-6312.0)], 70 * MINUTE)
        self.assertEqual(standstill.minutes(anchors, "Highlights", 70 * MINUTE), 70)

    def test_a_step_away_starts_it_again(self):
        anchors = standstill.track({}, [member()], 0.0)
        anchors = standstill.track(anchors, [member(x=9436.78 + 20.0)], 50 * MINUTE)
        self.assertEqual(standstill.minutes(anchors, "Highlights", 70 * MINUTE), 20)

    def test_another_map_or_a_level_gained_starts_it_again(self):
        start = standstill.track({}, [member()], 0.0)
        moved = standstill.track(start, [member(map_id=EASTERN_KINGDOMS)], 50 * MINUTE)
        self.assertEqual(standstill.minutes(moved, "Highlights", 70 * MINUTE), 20)
        levelled = standstill.track(start, [member(level=8)], 50 * MINUTE)
        self.assertEqual(standstill.minutes(levelled, "Highlights", 70 * MINUTE), 20)

    def test_offline_dead_or_unread_is_not_standing(self):
        start = standstill.track({}, [member()], 0.0)
        for gone in (member(online=False), member(alive=False), member(x=None)):
            later = standstill.track(start, [gone], 70 * MINUTE)
            self.assertEqual(standstill.minutes(later, "Highlights", 70 * MINUTE), 0)

    def test_another_guilds_pass_keeps_this_ones_clock(self):
        start = standstill.track({}, [member()], 0.0)
        other = standstill.track(start, [member("Diggo", guild="Cave")], 30 * MINUTE)
        self.assertEqual(standstill.minutes(other, "Highlights", 70 * MINUTE), 70)

    def test_a_member_unseen_for_long_is_forgotten(self):
        start = standstill.track({}, [member()], 0.0)
        later = standstill.track(
            start, [member("Diggo")], standstill.FORGET_SECONDS + 1.0
        )
        self.assertNotIn("Highlights", later)


class TheHearth(unittest.TestCase):
    def test_a_member_stood_still_an_hour_with_nothing_asked_hearths_home(self):
        result = plan([member()], still={"Highlights": 70})
        steps = hearths(result)
        self.assertEqual(len(steps), 1)
        step = steps[0]
        self.assertEqual([(r.kind, r.command) for r in step.rows], [("hearth", "use")])
        self.assertEqual(step.rows[0].source, "guildjobs:hearth:Highlights")
        self.assertIn("stood", step.said)
        self.assertIn("70 minutes", step.said)
        self.assertIn("no job offered", step.said)
        self.assertEqual(result.lines["Highlights"], step.said)

    def test_a_member_at_the_bag_floor_is_not_hearthed(self):
        # Bags below the free-slot floor: a bounded escape, not a hearth.
        self.assertEqual(
            hearths(plan([member(free_slots=3)], still={"Highlights": 70})), []
        )

    def test_a_member_held_by_a_class_quest_is_not_hearthed(self):
        # Class quests in the log: a named hold, not a hearth.
        book = classquest.Book(
            quests={
                123: classquest.Quest(
                    id=123,
                    title="Test",
                    klass=1,
                    min_level=1,
                    races=0,
                    prev=0,
                    reward=0,
                    display=0,
                    group=0,
                )
            }
        )
        self.assertEqual(
            hearths(
                plan(
                    [member(quest_log={123: 1})],
                    still={"Highlights": 70},
                    classes=book,
                )
            ),
            [],
        )

    def test_a_member_with_an_ordinary_quest_in_its_log_is_still_hearthed(self):
        # A quest in the log that is not a class quest does not hold the member:
        # it hearths home as "no job offered".
        self.assertEqual(
            len(
                hearths(
                    plan(
                        [member(quest_log={999: 1})],
                        still={"Highlights": 70},
                    )
                )
            ),
            1,
        )

    def test_a_member_fighting_in_place_is_not_hearthed(self):
        # In combat: bounded escape, the in_combat guard already says no.
        self.assertEqual(
            hearths(plan([member(in_combat=True)], still={"Highlights": 120})), []
        )

    def test_not_before_the_hour(self):
        self.assertEqual(hearths(plan([member()], still={"Highlights": 50})), [])

    def test_not_with_no_clock(self):
        self.assertEqual(hearths(plan([member()])), [])

    def test_not_while_a_guild_job_row_was_written_for_it_in_that_time(self):
        recent = (row("Highlights", "gear", 20),)
        self.assertEqual(
            hearths(plan([member()], still={"Highlights": 70}, recent=recent)), []
        )

    def test_a_row_older_than_the_stand_does_not_hold_it(self):
        recent = (row("Highlights", "gear", 80),)
        got = hearths(plan([member()], still={"Highlights": 70}, recent=recent))
        self.assertEqual(len(got), 1)

    def test_not_within_the_hearthstones_hour(self):
        recent = (row("Highlights", "hearth", 65),)
        # A hearth that went through 65 minutes ago is older than the stand of
        # 70 minutes but inside no cooldown: it may go again.
        self.assertEqual(
            len(hearths(plan([member()], still={"Highlights": 70}, recent=recent))), 1
        )
        recent = (row("Highlights", "hearth", 30),)
        self.assertEqual(
            hearths(plan([member()], still={"Highlights": 90}, recent=recent)), []
        )

    def test_not_a_grouped_follower_that_stands_where_its_leader_stands(self):
        # Eggrok crossed to Kalimdor, followed a bot outside the guild, stood
        # 71 minutes and was hearthed back to the isle, five times in a day.
        self.assertEqual(
            hearths(plan([member(follows=True)], still={"Highlights": 71})), []
        )

    def test_the_bridge_reads_a_member_as_following_only_when_another_leads(self):
        def read(group_leader):
            rows = [
                {
                    "name": "Highlights",
                    "guid": 1184,
                    "guild_name": "Bonkers",
                    "level": 7,
                    "class_id": WARLOCK,
                    "race": BLOOD_ELF,
                    "online": 1,
                    "group_leader": group_leader,
                }
            ]
            members, _ = bridge._guild_members_and_crafters(
                rows, set(), {"Highlights": guildjobs.RAIDER}, {}, {}, {}, set()
            )
            return members[0].follows

        self.assertTrue(read(999))
        self.assertFalse(read(1184))
        self.assertFalse(read(0))
        self.assertFalse(read(None))

    def test_not_fighting_dead_offline_or_at_the_cap(self):
        # At the cap with the level world unread, its home cannot be judged;
        # a capped member with a home that fits it is in
        # test_hearth_guards_capped_and_refused.py.
        for m in (
            member(in_combat=True),
            member(alive=False),
            member(online=False),
            member(level=guildlevel.LEVEL_CAP),
        ):
            self.assertEqual(hearths(plan([m], still={"Highlights": 120})), [], m)

    def test_not_inside_a_dungeon(self):
        inside = member(map_id=43, zone_id=WAILING_CAVERNS, x=0.0, y=0.0)
        self.assertEqual(hearths(plan([inside], still={"Highlights": 120})), [])

    def test_not_a_roster_family_member(self):
        world = guildlevel.World(bands={}, masters={}, roster=frozenset({"Highlights"}))
        self.assertEqual(
            hearths(plan([member()], still={"Highlights": 120}, leveling=world)), []
        )


class TheBridgeKeepsTheClock(unittest.TestCase):
    def test_each_pass_reads_the_stands_and_hands_them_to_the_plan(self):
        bridge = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "self._guild_still = standstill.track(self._guild_still, members, now)",
            bridge,
        )
        self.assertIn(
            "still=standstill.all_minutes(self._guild_still, time.monotonic())", bridge
        )

    def test_persist_guild_standstill_writes_unix_timestamps_and_prunes_cleared(self):
        mono_start = 1000.0
        mono_now = mono_start + 70 * MINUTE
        wall_now = 1_800_000_000.0
        still_member = member("StillBot")
        offline_member = member("GoneBot", online=False)
        anchors = standstill.track({}, [still_member, member("GoneBot")], mono_start)
        previous_names = set(anchors)
        anchors = standstill.track(anchors, [still_member, offline_member], mono_now)

        entries = standstill.memo_entries(
            anchors, mono_now, wall_now, zones={"StillBot": EVERSONG}
        )
        self.assertEqual(entries["StillBot"]["since"], int(wall_now - 70 * MINUTE))
        self.assertEqual(entries["StillBot"]["seen"], int(wall_now))
        self.assertEqual(entries["StillBot"]["zone_id"], EVERSONG)
        self.assertEqual(
            standstill.memo_drops(
                previous_names, anchors.keys(), {"StillBot", "GoneBot"}
            ),
            ["GoneBot"],
        )

        upserts = []
        deletes = []
        with (
            mock.patch.object(
                bridge, "_memo_upsert", side_effect=lambda *args: upserts.append(args)
            ),
            mock.patch.object(
                bridge, "_memo_delete", side_effect=lambda *args: deletes.append(args)
            ),
        ):
            bridge._persist_guild_standstill(
                anchors,
                [still_member, offline_member],
                previous_names,
                mono_now,
                wall_now,
            )

        self.assertEqual(len(upserts), 1)
        self.assertEqual(upserts[0][0:2], (standstill.MEMO_KIND, "StillBot"))
        self.assertEqual(upserts[0][2]["since"], int(wall_now - 70 * MINUTE))
        self.assertEqual(deletes, [(standstill.MEMO_KIND, "GoneBot")])

    def test_restore_memos_preserves_since_across_monotonic_reset_and_skips_bad_rows(
        self,
    ):
        mono_before = 5000.0
        wall_before = 1_800_000_000.0
        still_member = member("StillBot")
        anchors = standstill.track({}, [still_member], mono_before - 70 * MINUTE)
        anchors = standstill.track(anchors, [still_member], mono_before)
        entries = standstill.memo_entries(anchors, mono_before, wall_before)

        # Bridge restarts 5 minutes later with a fresh, smaller monotonic clock.
        mono_after = 120.0
        wall_after = wall_before + 5 * MINUTE
        raw_memos = {
            "StillBot": (entries["StillBot"], float(entries["StillBot"]["since"])),
            "StaleBot": (
                {
                    "map_id": OUTLAND,
                    "x": 1.0,
                    "y": 2.0,
                    "level": 7,
                    "since": int(wall_after - standstill.FORGET_SECONDS - 600),
                    "seen": int(wall_after - standstill.FORGET_SECONDS - 10),
                },
                float(wall_after - standstill.FORGET_SECONDS - 600),
            ),
            "BadBot": ({"map_id": "not-an-int", "x": 1.0, "y": 2.0}, 100.0),
            "MissingBot": ("not-a-dict", 100.0),
        }

        restored = standstill.restore_memos(raw_memos, mono_after, wall_after)
        self.assertEqual(set(restored), {"StillBot"})
        tracked = standstill.track(restored, [still_member], mono_after)
        self.assertEqual(standstill.minutes(tracked, "StillBot", mono_after), 75)
        repersisted = standstill.memo_entries(tracked, mono_after, wall_after)
        self.assertEqual(repersisted["StillBot"]["since"], entries["StillBot"]["since"])
        self.assertEqual(repersisted["StillBot"]["seen"], int(wall_after))

    def test_start_guild_job_pass_restores_persisted_standstill_after_restart(self):
        import asyncio
        import types

        wall_before = 1_800_000_000.0
        wall_after = wall_before + 10 * MINUTE
        mono_after = 200.0
        still_member = member("StillBot")
        persisted_since = int(wall_before - 70 * MINUTE)
        stored = {
            "StillBot": (
                {
                    "map_id": OUTLAND,
                    "x": round(still_member.x, 2),
                    "y": round(still_member.y, 2),
                    "level": still_member.level,
                    "since": persisted_since,
                    "seen": int(wall_before),
                },
                float(persisted_since),
            )
        }
        reads = []

        def fake_read(kind):
            reads.append(kind)
            return dict(stored) if kind == standstill.MEMO_KIND else {}

        def fake_upsert(kind, subject, value, since, expires):
            if kind == standstill.MEMO_KIND:
                stored[subject] = (dict(value), float(since))

        def fake_delete(kind, subject):
            if kind == standstill.MEMO_KIND:
                stored.pop(subject, None)

        class _StopAfterPersist(Exception):
            pass

        restarted = types.SimpleNamespace(
            _guild_still={},
            _guild_still_restored=False,
            _job_steps={},
            _claims=types.SimpleNamespace(guild_busy=lambda _self: set()),
            _stranded_knights_freed=lambda _members: set(),
            _guild_walk_cap=lambda: guildroute.FAR_WALK_YARDS,
            _job_walks_unsupported={},
            _class_hunts=types.SimpleNamespace(slots=None, items=True),
            _class_hunt_unsupported_until=0.0,
            _class_hunt_itemless_until=0.0,
        )

        with (
            mock.patch.object(bridge, "_memo_read", side_effect=fake_read),
            mock.patch.object(bridge, "_memo_upsert", side_effect=fake_upsert),
            mock.patch.object(bridge, "_memo_delete", side_effect=fake_delete),
            mock.patch.object(
                bridge, "_banker_vaults", side_effect=_StopAfterPersist()
            ),
            mock.patch.object(bridge.time, "monotonic", return_value=mono_after),
            mock.patch.object(bridge.time, "time", return_value=wall_after),
        ):
            with self.assertRaises(_StopAfterPersist):
                asyncio.run(
                    bridge.Bridge._start_guild_job_pass(
                        restarted, None, {}, [still_member]
                    )
                )

            self.assertTrue(restarted._guild_still_restored)
            self.assertEqual(reads, [standstill.MEMO_KIND])
            self.assertEqual(
                standstill.minutes(restarted._guild_still, "StillBot", mono_after), 80
            )
            self.assertEqual(stored["StillBot"][0]["since"], persisted_since)
            self.assertEqual(stored["StillBot"][0]["seen"], int(wall_after))

            # Subsequent pass does not re-read memos once restored.
            with self.assertRaises(_StopAfterPersist):
                asyncio.run(
                    bridge.Bridge._start_guild_job_pass(
                        restarted, None, {}, [still_member]
                    )
                )
            self.assertEqual(reads, [standstill.MEMO_KIND])


if __name__ == "__main__":
    unittest.main()
