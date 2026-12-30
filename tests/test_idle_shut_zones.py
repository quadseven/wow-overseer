"""Level-60 idle open-world shut zones: per-member (2 deaths) and guild experience (>=10 members) (#4341).

Every expected value below is derived directly from the four guards and thresholds
in #4341's open-world death plan:
  - Per-member: >= 2 solo, jobless, no-travel open-world deaths at level 60 in 24h.
  - Guild experience: >= 10 distinct level-60 guild members dying alone and jobless
    in an open-world zone in 24h shuts it for every level-60 member before its first death.
  - Guard (1): deaths with job, travel_target, or grouped do not count; a shut zone
    never turns away a member's own class quest, attunement, raid, or errand.
  - Guard (2): never shut more than leaves 2 zones of its level open (oldest opens
    first for per-member; fewest deaths per member opens first for guild experience).
  - Guard (3): the zone the member's inn stands in is never shut.
  - Guard (4): a raid seat of an order under way is left alone; a member with a
    bag errand does not burn its hearthstone on an idle-shut escape.
"""

import unittest

import deathavoid
import deathloop
import guildjobs
import guildlevel
import guildroute
from test_guild_seat_bags import carried
from test_guildlevel_open_quests import (
    QUESTS,
    SILITHUS,
    fact_rows,
    level_steps,
    master_rows,
    member,
    spawn_of,
)

CAP = guildroute.FAR_WALK_YARDS
EASTERN_KINGDOMS = 0
KALIMDOR = 1
ELWYNN = 12
WPL = 28
BURNING_STEPPES = 46
HINTERLANDS = 47
EPL = 139
WINTERSPRING = 618
GOLDSHIRE_INN = (-9459.0, 43.0)
OFF_HUB = (3000.0, 3000.0)


def idle_death(
    name,
    zone,
    *,
    map_id=EASTERN_KINGDOMS,
    level=60,
    age=600,
    job="",
    travel_target="",
    grouped=0,
    killer="Scourge Siege Engineer",
):
    return {
        "name": name,
        "zone": zone,
        "map": map_id,
        "level": level,
        "killer": killer,
        "job": job,
        "travel_target": travel_target,
        "grouped": grouped,
        "age": age,
        "at": 1_700_000_000 - age,
    }


def leveling():
    return guildlevel.world(QUESTS, master_rows(), fact_rows=fact_rows())


def capped_member(name="Highlights", zone=SILITHUS, *, map_id=KALIMDOR, **over):
    base = dict(
        level=guildlevel.LEVEL_CAP,
        zone_id=zone,
        map_id=map_id,
        x=0.0,
        y=0.0,
        rewarded=frozenset(),
        home_map=EASTERN_KINGDOMS,
        home_x=GOLDSHIRE_INN[0],
        home_y=GOLDSHIRE_INN[1],
        home_zone=ELWYNN,
    )
    base.update(over)
    return member(name, **base)


class PerMemberTwoDeathsRule(unittest.TestCase):
    def test_two_idle_jobless_open_world_deaths_at_60_shut_the_zone(self):
        # Source: #4341 rule — 2 solo jobless open-world deaths at level 60 in 24h shut the zone.
        rows = [
            idle_death("Highlights", EPL, age=3600),
            idle_death("Highlights", EPL, age=600),
        ]
        got = deathloop.idle_shut_zones(rows, {"Highlights": 60})
        self.assertEqual(got, {"Highlights": {EPL}})

    def test_one_death_does_not_shut_the_zone(self):
        rows = [idle_death("Highlights", EPL, age=600)]
        self.assertEqual(deathloop.idle_shut_zones(rows, {"Highlights": 60}), {})

    def test_under_level_60_is_not_shut_by_two_deaths(self):
        rows = [
            idle_death("Pebble", EPL, level=59, age=3600),
            idle_death("Pebble", EPL, level=59, age=600),
        ]
        self.assertEqual(deathloop.idle_shut_zones(rows, {"Pebble": 59}), {})

    def test_instance_deaths_do_not_shut_a_zone(self):
        rows = [
            idle_death("Highlights", EPL, map_id=209, age=3600),
            idle_death("Highlights", EPL, map_id=209, age=600),
        ]
        self.assertEqual(deathloop.idle_shut_zones(rows, {"Highlights": 60}), {})

    def test_deaths_older_than_24_hours_do_not_shut_the_zone(self):
        rows = [
            idle_death("Highlights", EPL, age=deathloop.AVOID_SECONDS + 100),
            idle_death("Highlights", EPL, age=600),
        ]
        self.assertEqual(deathloop.idle_shut_zones(rows, {"Highlights": 60}), {})


class GuardOneNonIdleDeathsExcluded(unittest.TestCase):
    def test_errand_class_quest_raid_and_grouped_deaths_do_not_count(self):
        # Source: Guard (1) — deaths on an errand, class quest, raid walk, or grouped do not count.
        rows = [
            idle_death("Highlights", EPL, age=100, job="quest"),
            idle_death("Highlights", EPL, age=200, job="town run"),
            idle_death("Highlights", EPL, age=300, job="raid:mc"),
            idle_death("Highlights", EPL, age=400, travel_target="creature:123"),
            idle_death("Highlights", EPL, age=500, grouped=1),
            idle_death("Highlights", EPL, age=600),  # only 1 qualifying idle death
        ]
        self.assertEqual(deathloop.idle_shut_zones(rows, {"Highlights": 60}), {})


class GuildExperienceRule(unittest.TestCase):
    def test_ten_distinct_level_60_members_shut_zone_for_member_before_first_death(
        self,
    ):
        # Source: #4341 guild experience rule — >=10 distinct level-60 solo jobless members in 24h.
        rows = [
            idle_death(f"Mate{i}", SILITHUS, map_id=KALIMDOR, age=600 + i * 60)
            for i in range(10)
        ]
        levels = {f"Mate{i}": 60 for i in range(10)}
        levels["Fresh"] = 60
        got = deathloop.idle_shut_zones(rows, levels)
        self.assertIn(SILITHUS, got.get("Fresh", set()))

    def test_nine_distinct_members_do_not_trigger_guild_experience(self):
        rows = [
            idle_death(f"Mate{i}", SILITHUS, map_id=KALIMDOR, age=600 + i * 60)
            for i in range(9)
        ]
        levels = {f"Mate{i}": 60 for i in range(9)}
        levels["Fresh"] = 60
        got = deathloop.idle_shut_zones(rows, levels)
        self.assertNotIn("Fresh", got)

    def test_guild_zones_aggregate_rows_shut_zone_for_level_60_only(self):
        guild_zones = [
            {"zone": SILITHUS, "deaths": 40, "who": 12, "newest_age": 120},
            {"zone": HINTERLANDS, "deaths": 15, "who": 9, "newest_age": 120},
        ]
        got = deathloop.idle_shut_zones(
            [],
            {"Fresh": 60, "Lowbie": 55},
            guild_zones=guild_zones,
        )
        self.assertEqual(got, {"Fresh": {SILITHUS}})


class GuardTwoTwoOpenZonesFloor(unittest.TestCase):
    def test_per_member_never_shuts_more_than_leaves_two_open_oldest_opens_first(self):
        # Source: Guard (2) — 4 level-60 zones exist, 3 have 2+ deaths -> oldest opens first, 2 remain open.
        pool = {EPL, SILITHUS, WPL, WINTERSPRING}
        rows = [
            # WPL is oldest (newest death 5000s ago) -> must open first
            idle_death("Highlights", WPL, age=7000),
            idle_death("Highlights", WPL, age=5000),
            # EPL is middle (newest death 2000s ago) -> stays shut
            idle_death("Highlights", EPL, age=4000),
            idle_death("Highlights", EPL, age=2000),
            # SILITHUS is newest (newest death 300s ago) -> stays shut
            idle_death("Highlights", SILITHUS, map_id=KALIMDOR, age=900),
            idle_death("Highlights", SILITHUS, map_id=KALIMDOR, age=300),
        ]
        got = deathloop.idle_shut_zones(
            rows,
            {"Highlights": 60},
            level_zones={"Highlights": pool},
        )
        self.assertEqual(got, {"Highlights": {SILITHUS, EPL}})

    def test_guild_experience_opens_fewest_deaths_per_member_first(self):
        # Source: Guard (2) with guild experience — 4 level-60 zones, 3 qualify -> fewest deaths/member opens first.
        pool = {EPL, SILITHUS, WPL, WINTERSPRING}
        guild_zones = [
            {
                "zone": SILITHUS,
                "deaths": 40,
                "who": 10,
                "newest_age": 300,
            },  # 4.0 d/m -> stays shut
            {
                "zone": EPL,
                "deaths": 30,
                "who": 10,
                "newest_age": 400,
            },  # 3.0 d/m -> stays shut
            {
                "zone": WPL,
                "deaths": 15,
                "who": 10,
                "newest_age": 100,
            },  # 1.5 d/m -> opens first despite newer!
        ]
        got = deathloop.idle_shut_zones(
            [],
            {"Fresh": 60},
            level_zones={"Fresh": pool},
            guild_zones=guild_zones,
        )
        self.assertEqual(got, {"Fresh": {SILITHUS, EPL}})


class GuardThreeInnZoneNeverShut(unittest.TestCase):
    def test_inn_zone_is_never_shut_by_personal_or_guild_deaths(self):
        # Source: Guard (3) — the zone its inn stands in is not shut.
        rows = [
            idle_death("Highlights", EPL, age=300),
            idle_death("Highlights", EPL, age=600),
        ]
        guild_zones = [
            {"zone": EPL, "deaths": 200, "who": 60, "newest_age": 60},
            {"zone": SILITHUS, "deaths": 200, "who": 50, "newest_age": 60},
        ]
        got = deathloop.idle_shut_zones(
            rows,
            {"Highlights": 60},
            home_zones={"Highlights": EPL},
            guild_zones=guild_zones,
        )
        self.assertEqual(got, {"Highlights": {SILITHUS}})


class GuardFourRaidSeatExcluded(unittest.TestCase):
    def test_raid_seat_of_order_under_way_is_left_alone(self):
        # Source: Guard (4) — a raid seat of an order under way is left alone.
        rows = [
            idle_death("Raider", EPL, age=300),
            idle_death("Raider", EPL, age=600),
        ]
        guild_zones = [{"zone": SILITHUS, "deaths": 200, "who": 50, "newest_age": 60}]
        got = deathloop.idle_shut_zones(
            rows,
            {"Raider": 60, "Idle": 60},
            guild_zones=guild_zones,
            excluded={"Raider"},
        )
        self.assertNotIn("Raider", got)
        self.assertEqual(got, {"Idle": {SILITHUS}})


class GuildJobsIdleShutBehavior(unittest.TestCase):
    def test_idle_level_60_standing_in_shut_zone_leaves_by_existing_escape(self):
        m = capped_member("Highlights", SILITHUS, map_id=KALIMDOR)
        result = guildjobs.plan(
            [m],
            masters={"Cave": "Grug", "Bonkers": "Zug"},
            leveling=leveling(),
            cap=CAP,
            idle_shut={"Highlights": {SILITHUS}},
        )
        self.assertEqual([s.action for s in result.steps], ["hearth"])
        self.assertIn("Silithus", result.steps[0].said)

    def test_unassigned_idle_level_60_in_shut_zone_leaves_when_no_class_quest(self):
        m = capped_member(
            "Highlights", SILITHUS, map_id=KALIMDOR, role=guildjobs.UNASSIGNED
        )
        result = guildjobs.plan(
            [m],
            masters={"Cave": "Grug", "Bonkers": "Zug"},
            leveling=leveling(),
            cap=CAP,
            idle_shut={"Highlights": {SILITHUS}},
        )
        self.assertEqual([s.action for s in result.steps], ["hearth"])

    def test_shut_zone_does_not_turn_away_bag_errand(self):
        # Source: Guard (1) — a zone is never shut against the member's own errand.
        m = capped_member(
            "Highlights",
            SILITHUS,
            map_id=KALIMDOR,
            plan_sales=(carried(1, sell_price=40),),
            free_slots=0,
            bag_slots=50,
        )
        result = guildjobs.plan(
            [m],
            masters={"Cave": "Grug", "Bonkers": "Zug"},
            leveling=leveling(),
            cap=CAP,
            idle_shut={"Highlights": {SILITHUS}},
        )
        self.assertEqual([s.action for s in result.steps], [guildjobs.SEAT_SELL_ACTION])

    def test_shut_zone_leaves_busy_raid_seat_alone(self):
        # Source: Guard (4) — a raid seat of an order under way (in busy) is left alone.
        m = capped_member("Raider", SILITHUS, map_id=KALIMDOR)
        result = guildjobs.plan(
            [m],
            masters={"Cave": "Grug", "Bonkers": "Zug"},
            leveling=leveling(),
            cap=CAP,
            busy={"Raider"},
            idle_shut={"Raider": {SILITHUS}},
        )
        self.assertEqual(result.steps, ())

    def test_bag_errand_waiting_does_not_burn_hearthstone_on_idle_shut(self):
        # Source: Guard (4) — nobody uses its hearthstone for idle_shut while a bag errand needs it.
        m = capped_member(
            "Highlights",
            SILITHUS,
            map_id=KALIMDOR,
            plan_sales=(carried(1, sell_price=40),),
            free_slots=0,
            bag_slots=50,
        )
        # Even when both seat-sell and ordinary sell are cooling so every bag
        # rung returns None, idle_shut must NOT hearth and burn the stone; it
        # may only walk out via level_step.
        recent = (
            guildjobs.Recent("Highlights", guildjobs.SEAT_SELL_ACTION, 5, "applied"),
            guildjobs.Recent("Highlights", "sell", 5, "applied"),
        )
        result = guildjobs.plan(
            [m],
            masters={"Cave": "Grug", "Bonkers": "Zug"},
            leveling=leveling(),
            cap=CAP,
            recent=recent,
            idle_shut={"Highlights": {SILITHUS}},
        )
        self.assertEqual([s.action for s in result.steps if s.action == "hearth"], [])
        steps = level_steps(result)
        self.assertEqual(len(steps), 1)
        self.assertNotIn(steps[0].key, (spawn_of("silithus"), spawn_of("silithus-a")))

    def test_sql_reads_job_travel_target_and_grouped(self):
        for col in ("job", "travel_target", "grouped"):
            self.assertIn(col, deathloop.SQL)
        self.assertIn("GUILD_EXPERIENCE_SQL", vars(deathloop))
        self.assertIn("GROUP BY d.zone", deathloop.GUILD_EXPERIENCE_SQL)

    def test_deathavoid_plan_merges_idle_shut_zones(self):
        out = deathavoid.plan(
            {"Highlights": {EPL, SILITHUS}},
            ["Highlights"],
            {},
            1000.0,
        )
        self.assertEqual(len(out.writes), 1)
        self.assertEqual(out.writes[0][1], {"zones": [EPL, SILITHUS]})


if __name__ == "__main__":
    unittest.main()
