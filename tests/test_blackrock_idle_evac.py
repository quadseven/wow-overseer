"""Tests for guildjobs Blackrock Mountain idle evacuation (#2571)."""

import unittest
from unittest import mock

import classquest
import guildjobs
import guildlevel
from test_guildsocial_bridge import bridge


FLAME_CREST_ENTRY = 13177
MORGANS_VIGIL_ENTRY = 2299


def _world(roster=()):
    return guildlevel.World(
        bands={},
        masters={
            "burning": guildlevel.HubMaster(
                spawn=FLAME_CREST_ENTRY,
                map_id=0,
                x=-7518.0,
                y=-2190.0,
                name="Vahgruk",
            ),
            "burning-a": guildlevel.HubMaster(
                spawn=MORGANS_VIGIL_ENTRY,
                map_id=0,
                x=-8365.0,
                y=-2737.0,
                name="Borgus Stoutarm",
            ),
        },
        roster=frozenset(roster),
    )


def _member(
    name="Crag",
    *,
    guild="Cave",
    role=guildjobs.RAIDER,
    race=2,  # Orc (Horde)
    online=True,
    alive=True,
    in_combat=False,
    map_id=0,
    x=-7620.0,
    y=-1080.0,
    home_map=0,
    home_x=-6559.0,
    home_y=-1169.0,
    attune=None,
):
    return guildjobs.Member(
        name=name,
        guild=guild,
        role=role,
        level=60,
        class_id=1,
        race=race,
        online=online,
        alive=alive,
        in_combat=in_combat,
        map_id=map_id,
        x=x,
        y=y,
        home_map=home_map,
        home_x=home_x,
        home_y=home_y,
        attune=attune,
    )


class BlackrockIdleEvacTests(unittest.TestCase):
    def test_crater_box_covers_lava_strip_and_doors_not_camps(self):
        self.assertTrue(guildjobs.in_blackrock_crater(0, -7620.0, -1080.0))
        self.assertTrue(guildjobs.in_blackrock_crater(0, -7510.9, -1035.9))  # MC door
        self.assertTrue(guildjobs.in_blackrock_crater(0, -7176.6, -937.7))  # BRD door
        self.assertTrue(guildjobs.in_blackrock_crater(0, -7518.2, -1239.1))  # Spire
        self.assertFalse(
            guildjobs.in_blackrock_crater(0, -7518.0, -2190.0)
        )  # Flame Crest
        self.assertFalse(
            guildjobs.in_blackrock_crater(0, -8365.0, -2737.0)
        )  # Morgan's Vigil
        self.assertFalse(
            guildjobs.in_blackrock_crater(0, -6559.0, -1169.0)
        )  # Thorium Point
        self.assertFalse(guildjobs.in_blackrock_crater(1, -7620.0, -1080.0))  # Kalimdor

    def test_idle_five_minutes_in_box_hearths_when_ready_and_bound_outside(self):
        m = _member()
        step = guildjobs.blackrock_idle_step(m, idle_minutes=5.0, leveling=_world())
        self.assertIsNotNone(step)
        self.assertEqual([(r.kind, r.command) for r in step.rows], [("hearth", "use")])

    def test_hearth_on_cooldown_walks_horde_to_flame_crest_and_alliance_to_morgans_vigil(
        self,
    ):
        recent = (
            guildjobs.Recent(
                name="Crag", action="hearth", age_minutes=10, status="applied"
            ),
            guildjobs.Recent(
                name="Aldric", action="hearth", age_minutes=10, status="applied"
            ),
        )
        horde_step = guildjobs.blackrock_idle_step(
            _member("Crag", race=2), idle_minutes=6.0, recent=recent, leveling=_world()
        )
        self.assertIsNotNone(horde_step)
        self.assertEqual(horde_step.action, guildjobs.BLACKROCK_EVAC_ACTION)
        self.assertIn(f"creature:{FLAME_CREST_ENTRY}", horde_step.rows[0].command)

        ally_step = guildjobs.blackrock_idle_step(
            _member("Aldric", guild="Bonkers", race=1),
            idle_minutes=6.0,
            recent=recent,
            leveling=_world(),
        )
        self.assertIsNotNone(ally_step)
        self.assertIn(f"creature:{MORGANS_VIGIL_ENTRY}", ally_step.rows[0].command)

    def test_hearth_bound_inside_crater_or_on_other_continent_falls_back_to_camp_walk(
        self,
    ):
        inside = _member(home_map=0, home_x=-7500.0, home_y=-1050.0)
        step = guildjobs.blackrock_idle_step(
            inside, idle_minutes=6.0, leveling=_world()
        )
        self.assertIsNotNone(step)
        self.assertEqual(step.action, guildjobs.BLACKROCK_EVAC_ACTION)
        self.assertIn(f"creature:{FLAME_CREST_ENTRY}", step.rows[0].command)

        kalimdor = _member(home_map=1, home_x=1629.0, home_y=-4373.0)
        step_k = guildjobs.blackrock_idle_step(
            kalimdor, idle_minutes=6.0, leveling=_world()
        )
        self.assertIsNotNone(step_k)
        self.assertEqual(step_k.action, guildjobs.BLACKROCK_EVAC_ACTION)
        self.assertIn(f"creature:{FLAME_CREST_ENTRY}", step_k.rows[0].command)

    def test_guards_block_outside_under_five_min_grouped_run_raid_open_order_dead_combat_roster_attune(
        self,
    ):
        w = _world(roster=("Zug",))
        self.assertIsNone(
            guildjobs.blackrock_idle_step(
                _member(x=-6500.0, y=-1100.0), idle_minutes=10.0, leveling=w
            )
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(_member(), idle_minutes=4.9, leveling=w)
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(
                _member(), idle_minutes=10.0, leveling=w, grouped=True
            )
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(
                _member(), idle_minutes=10.0, leveling=w, in_run=True
            )
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(
                _member(), idle_minutes=10.0, leveling=w, raid_active=True
            )
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(
                _member(), idle_minutes=10.0, leveling=w, busy=("Crag",)
            )
        )
        open_order = (
            guildjobs.Recent(
                name="Crag", action="sell", age_minutes=1, status="pending"
            ),
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(
                _member(), idle_minutes=10.0, recent=open_order, leveling=w
            )
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(
                _member(alive=False), idle_minutes=10.0, leveling=w
            )
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(
                _member(in_combat=True), idle_minutes=10.0, leveling=w
            )
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(_member("Zug"), idle_minutes=10.0, leveling=w)
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(
                _member(role=guildjobs.FAMILY), idle_minutes=10.0, leveling=w
            )
        )
        self.assertIsNone(
            guildjobs.blackrock_idle_step(
                _member(attune=object()), idle_minutes=10.0, leveling=w
            )
        )

    def test_plan_caps_evacuations_at_six_and_skips_class_quest_and_raid_active_guild(
        self,
    ):
        members = [_member(f"Idler{i}") for i in range(9)]
        members.append(_member("Raider", guild="ActiveRaid"))
        idle = {m.name: 6.0 for m in members}
        res = guildjobs.plan(
            members,
            leveling=_world(),
            blackrock_idle=idle,
            raid_active_guilds=("ActiveRaid",),
        )
        evac_holders = [
            s.holder for s in res.steps if s.rows and s.rows[0].kind == "hearth"
        ]
        self.assertEqual(len(evac_holders), guildjobs.BLACKROCK_EVAC_LIMIT)
        self.assertNotIn("Raider", evac_holders)

    def test_a_family_that_owes_a_class_quest_does_not_stop_the_guilds_pass(self):
        # The family's candidates are members, not names, and a member cannot be
        # hashed: a set of them threw in the last step and lost the whole plan.
        head = _member("Head", role=guildjobs.FAMILY)
        for candidates in ([head], (), None):
            with self.subTest(candidates=candidates):
                res = guildjobs.plan(
                    [_member("Idler")],
                    leveling=_world(),
                    blackrock_idle={"Idler": 6.0, "Head": 6.0},
                    family_candidates=candidates,
                )
                self.assertEqual(["Idler"], [s.holder for s in res.steps])

    def test_track_blackrock_idle_starts_in_box_and_resets_on_order_or_exit(self):
        m_in = _member("Crag")
        m_out = _member("Crag", x=-6500.0, y=-1100.0)
        since = guildjobs.track_blackrock_idle({}, [m_in], 100.0)
        self.assertEqual(since, {"Crag": 100.0})
        since = guildjobs.track_blackrock_idle(since, [m_in], 400.0)
        self.assertEqual(guildjobs.blackrock_idle_minutes(since, 400.0)["Crag"], 5.0)
        # Open order resets the clock.
        open_row = (
            guildjobs.Recent(
                name="Crag", action="sell", age_minutes=0, status="pending"
            ),
        )
        since = guildjobs.track_blackrock_idle(since, [m_in], 420.0, recent=open_row)
        self.assertEqual(since, {})
        # Leaving the box clears the clock.
        since = guildjobs.track_blackrock_idle({"Crag": 100.0}, [m_out], 420.0)
        self.assertEqual(since, {})
        # Live raid guild clears the clock.
        since = guildjobs.track_blackrock_idle(
            {"Crag": 100.0}, [m_in], 420.0, raid_active_guilds=("Cave",)
        )
        self.assertEqual(since, {})

    def test_class_quest_in_mountain_is_not_evacuated(self):
        # Exercises real classquest.Quest with fields, source_fields, and Use.spots
        # so any attribute mismatch crashes immediately.
        spot_in = classquest.Spawn(
            guid=1,
            entry=5900,
            map_id=0,
            x=-7510.0,
            y=-1040.0,
            name="Lothos",
        )
        spot_out = classquest.Spawn(
            guid=2,
            entry=5901,
            map_id=0,
            x=-6500.0,
            y=-1100.0,
            name="FarNpc",
        )
        for label, status, extra in (
            ("fields", 3, {"fields": (spot_in,), "kills": ((5900, 1),)}),
            ("source_fields", 3, {"source_fields": (spot_in,), "items": ((6636, 1),)}),
            (
                "uses",
                3,
                {
                    "uses": (
                        classquest.Use(
                            verb="use-item",
                            item=6636,
                            count=1,
                            targets=(5900,),
                            spots=(spot_in,),
                        ),
                    ),
                    "items": ((6636, 1),),
                },
            ),
            ("enders", 1, {"enders": (spot_in,), "fields": (spot_out,)}),
        ):
            with self.subTest(source=label):
                q = classquest.Quest(
                    id=7623,
                    title="Lord Banehollow",
                    klass=9,
                    min_level=60,
                    races=0,
                    prev=0,
                    reward=0,
                    display="",
                    group=0,
                    **extra,
                )
                book = classquest.Book(
                    quests={7623: q},
                    groups={(9, (23161,)): (7623,)},
                    late=frozenset(),
                )
                warlock = guildjobs.Member(
                    name="WarlockOne",
                    guild="Cave",
                    role=guildjobs.RAIDER,
                    level=60,
                    class_id=9,
                    race=2,
                    online=True,
                    alive=True,
                    in_combat=False,
                    map_id=0,
                    x=-7620.0,
                    y=-1080.0,
                    home_map=0,
                    home_x=-6559.0,
                    home_y=-1169.0,
                    quest_log={7623: status},
                )
                self.assertTrue(guildjobs._class_quest_in_blackrock(warlock, book))
                res = guildjobs.plan(
                    [warlock],
                    classes=book,
                    leveling=_world(),
                    blackrock_idle={"WarlockOne": 10.0},
                )
                evac_steps = [
                    s
                    for s in res.steps
                    if s.holder == "WarlockOne"
                    and (
                        s.action == guildjobs.BLACKROCK_EVAC_ACTION
                        or (s.rows and s.rows[0].kind == "hearth")
                    )
                ]
                self.assertEqual(evac_steps, [])

    def test_fetch_blackrock_idle_context_joins_guild_via_characters_not_roster_guild(
        self,
    ):
        executed = []

        class _Cur:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=None):
                if "r.guild" in sql:
                    raise AssertionError("overseer_roster has no guild column")
                executed.append(sql)

            def fetchall(self):
                sql = executed[-1]
                if "group_member" in sql and "overseer_dungeon_queue" not in sql:
                    return [{"name": "GroupedOne"}]
                if "overseer_guild_run" in sql:
                    return []
                if "overseer_dungeon_queue" in sql:
                    return [{"keyword": "moltencore", "guild": "Cave"}]
                return []

        class _Conn:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def cursor(self):
                return _Cur()

        with mock.patch.object(bridge, "_connect", return_value=_Conn()):
            grouped, in_run, raid_guilds = bridge._fetch_blackrock_idle_context(
                [_member("Crag"), _member("GroupedOne")]
            )
        self.assertEqual(grouped, {"GroupedOne"})
        self.assertEqual(in_run, set())
        self.assertEqual(raid_guilds, {"Cave"})
        self.assertTrue(
            any("JOIN guild g ON g.guildid = gm.guildid" in s for s in executed)
        )


if __name__ == "__main__":
    unittest.main()
