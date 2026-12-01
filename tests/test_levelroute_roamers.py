"""A roaming elite is not left to a lone member (#3500).

Over the 14 days to 2026-12-01 the elite devilsaurs of Un'Goro Crater
(Devilsaur, Ironhide Devilsaur and Tyrant Devilsaur, levels 54 to 56) killed 44
members 418 times, one of them 36 times in ten hours at level 53, nearly all
with no job and no quest aim: the member had been walked to Marshal's Refuge
by its level band, and nothing that chose the hub weighed the devilsaurs that
walk the crater. These tests hold that a lone member of 53 is neither sent to
Un'Goro nor left there, and that a full group still may go.

The spawn rows are DANGER_SQL's columns as levelroute.cells reads them.
"""

import unittest

import guildjobs
import guildlevel
import guildroute
import levelroute

KALIMDOR = 1
ORC, PRIEST = 2, 5
UNGORO, FELWOOD = 490, 361
ORGRIMMAR = (KALIMDOR, 1637, 1677.6, -4315.7)
REFUGE = levelroute.BY_KEY["ungoro"].point


def quests_in(zone, low, high, start):
    return [
        {
            "quest": start + i,
            "zone": zone,
            "level": level,
            "min_level": max(level - 4, 1),
            "races": 0,
            "classes": 0,
        }
        for i, level in enumerate(range(low, high + 1))
    ]


# Un'Goro's band starts under Felwood's, so it is the hub chosen when nothing
# weighs the devilsaurs.
QUESTS = tuple(quests_in(UNGORO, 48, 56, 1000) + quests_in(FELWOOD, 50, 56, 2000))


def danger_row(level, roams, elite=1, dx=600.0):
    """One DANGER_SQL row: a hostile monster cell near Marshal's Refuge."""
    return {
        "map_id": KALIMDOR,
        "cx": round((REFUGE[1] + dx) / levelroute.CELL),
        "cy": round(REFUGE[2] / levelroute.CELL),
        "level": level,
        "elite": elite,
        "side": levelroute.SIDE_MONSTER,
        "n": 3,
        "roams": roams,
    }


DEVILSAURS = levelroute.cells(
    [danger_row(54, 1), danger_row(55, 1, dx=1200.0), danger_row(52, 0, elite=0)]
)
# The same elites standing in a camp: nothing roams.
CAMP = levelroute.cells([danger_row(54, 0), danger_row(55, 0, dx=1200.0)])

FIVE = ("Haggo", "Grunt", "Liner", "Tusk", "Mog")


def family(names, level=53):
    return tuple(
        {"name": n, "race": ORC, "class": PRIEST, "level": level, "map_id": KALIMDOR}
        for n in names
    )


def facts(names, spawns=DEVILSAURS, level=53):
    return levelroute.Facts(
        family=names[0],
        members=family(names, level),
        here=ORGRIMMAR,
        zones={},
        quests=QUESTS,
        rewarded={},
        held={},
        spawns=spawns,
        deaths={},
    )


class TheRead(unittest.TestCase):
    def test_the_spawn_read_says_whether_a_spawn_roams(self):
        sql = levelroute.DANGER_SQL
        self.assertIn("c.MovementType = 2", sql)
        self.assertIn("c.wander_distance >= %d" % levelroute.ROAM_YARDS, sql)
        self.assertIn("AS roams", sql)
        self.assertTrue(DEVILSAURS[0].roams)
        self.assertFalse(CAMP[0].roams)

    def test_the_roaming_elites_top_level_round_the_refuge(self):
        # Only Un'Goro's hub: Freewind Post, Camp Mojache and Cenarion Hold
        # stand within DANGER_YARDS of these cells too, but farther off.
        self.assertEqual(levelroute.roamers(DEVILSAURS, levelroute.HORDE), {UNGORO: 55})
        self.assertEqual(levelroute.roamers(CAMP, levelroute.HORDE), {})


class TheFamilyRoute(unittest.TestCase):
    def test_a_lone_member_of_53_is_not_sent_to_ungoro(self):
        refused = levelroute.refusals(facts(FIVE[:1]))
        self.assertIn("roaming elite of level 55", refused["ungoro"])
        pick = levelroute.heuristic(levelroute.options(facts(FIVE[:1])))
        self.assertEqual(pick.key, "felwood")

    def test_a_full_group_still_may_go(self):
        self.assertNotIn("ungoro", levelroute.refusals(facts(FIVE)))
        pick = levelroute.heuristic(levelroute.options(facts(FIVE)))
        self.assertEqual(pick.key, "ungoro")

    def test_a_camp_of_elites_or_a_member_well_above_them_is_not_refused(self):
        self.assertNotIn("ungoro", levelroute.refusals(facts(FIVE[:1], spawns=CAMP)))
        self.assertTrue(levelroute.lone_roamer(57, 55))
        self.assertFalse(levelroute.lone_roamer(58, 55))
        self.assertFalse(levelroute.lone_roamer(53, 55, levelroute.FULL_GROUP))


def masters():
    rows = []
    for i, hub in enumerate(levelroute.HUBS):
        point = hub.point
        rows.append(
            {
                "guid": 90000 + i,
                "map_id": point[0],
                "x": point[1] + 5.0,
                "y": point[2],
                "name": "%s flight master" % hub.name,
                "enemy_group": 0,
            }
        )
    return rows


def world(spawns=DEVILSAURS):
    return guildlevel.world(QUESTS, masters(), spawns=spawns)


def member(**over):
    base = dict(
        name="Haggo",
        guild="Cave",
        role=guildjobs.RAIDER,
        level=53,
        class_id=PRIEST,
        race=ORC,
        online=True,
        map_id=KALIMDOR,
        x=REFUGE[1] + 900.0,
        y=REFUGE[2],
        zone_id=UNGORO,
        money=0,
        eligible=True,
    )
    base.update(over)
    return guildjobs.Member(**base)


def level_steps(members, leveling):
    result = guildjobs.plan(
        members,
        masters={"Cave": "Grug"},
        leveling=leveling,
        cap=guildroute.FAR_WALK_YARDS,
    )
    return [s for s in result.steps if s.action == guildlevel.ACTION]


class TheLoneLevelWalk(unittest.TestCase):
    def choose(self, spawns):
        w = world(spawns)
        return guildlevel.choose(
            53,
            ORC,
            KALIMDOR,
            w.bands[levelroute.HORDE],
            w.masters,
            roamers=w.roamers[levelroute.HORDE],
        )

    def test_a_lone_member_of_53_is_walked_past_ungoro(self):
        self.assertEqual(self.choose(DEVILSAURS).hub.key, "felwood")
        self.assertEqual(self.choose(CAMP).hub.key, "ungoro")

    def test_a_lone_member_standing_in_ungoro_leaves_it(self):
        roamers = {UNGORO: 55}
        self.assertIn("roaming elite", guildlevel.roamer_why(53, UNGORO, roamers))
        self.assertEqual(guildlevel.roamer_why(58, UNGORO, roamers), "")
        steps = level_steps([member()], world())
        self.assertEqual(len(steps), 1)
        self.assertIn("Felwood", steps[0].said)
        self.assertEqual(level_steps([member()], world(CAMP)), [])


if __name__ == "__main__":
    unittest.main()
