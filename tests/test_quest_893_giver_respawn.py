"""A take refused at a slow-respawn giver waits for the respawn (#3906).

Quest 893 Weapons of Choice has one giver and taker: Tatternack Steelforge
(creature 3433), whose one spawn (guid 14350) waits `spawntimesecs` 275 to come
back. The module's take asks only a living creature of the giver's entry within
the walk's own arrival radius, so a take that arrives in that window is refused
"no giver of that quest in reach", and three refusals in a day marked the quest
broken. The questers never waited the respawn out: the giver read
(classquest.GIVERS_SQL) did not even select spawntimesecs. Now the read carries
it, the take is held from the first refusal until the newest one is older than
the respawn wait (`questers.take_held`), and such a refusal of a slow giver is
never counted toward the broken verdict (`questers._giver_failure`). A giver
the world brings back sooner, or one of many spawns, keeps the old path: its
refusals count, and three of them break the quest.

The rows here are the ticket's world rows, staged in Northshire: quest 893,
level 24, minimum level 17, items 5093 (dropped by 3456 and 3457), 5092 (3458)
and 5094 (3459), and giver 3433 with its one spawn."""

import unittest

import classquest
import questers
from test_questers import NORTHSHIRE, ended, giver, mirra, quest, spawn, started

BACKSTABBER, WAND, WAR_SHIELD = 5093, 5092, 5094
TATTERNACK, STEELFORGE = 3433, 14350
BACKSTABBER_DROPPER_1, BACKSTABBER_DROPPER_2 = 3456, 3457
WAND_DROPPER, SHIELD_DROPPER = 3458, 3459
NOT_ELIGIBLE = "not eligible (level, race, class, prerequisite or exclusive group)"


def item_quest(qid, **items):
    row = quest(qid, NORTHSHIRE, 24, min_level=17, title="Weapons of Choice")
    row.update(items)
    return row


def slow_giver(qid, role, guid, entry, x, respawn, name="Tatternack Steelforge"):
    row = giver(qid, role, guid, entry, x, 0, name=name)
    row["respawn"] = respawn
    return row


def giver_world():
    """Quest 893 (giver respawn 275, one spawn), a fast giver (respawn 60), a
    giver of three spawns (respawn 275 each), one whose respawn is unread and
    two with long respawns, with the ticket's item rows for 893."""
    quests = [
        item_quest(
            893,
            item1=BACKSTABBER,
            item_count1=1,
            item2=WAND,
            item_count2=1,
            item3=WAR_SHIELD,
            item_count3=1,
        ),
        quest(894, NORTHSHIRE, 24, kill=200, title="A Fast Giver"),
        quest(895, NORTHSHIRE, 24, kill=201, title="A Giver Of Many Spawns"),
        quest(896, NORTHSHIRE, 24, kill=202, title="An Unread Respawn"),
        quest(897, NORTHSHIRE, 24, kill=203, title="A Quarter-Hour Respawn"),
        quest(898, NORTHSHIRE, 24, kill=204, title="An Hour Respawn"),
    ]
    givers = [
        slow_giver(893, "start", STEELFORGE, TATTERNACK, 0, 275),
        slow_giver(893, "end", STEELFORGE, TATTERNACK, 0, 275),
        slow_giver(894, "start", 14400, 3434, 40, 60, name="A Fast Marshal"),
        slow_giver(894, "end", 14400, 3434, 40, 60, name="A Fast Marshal"),
        slow_giver(895, "start", 14500, 3435, 80, 275, name="A Third Marshal"),
        slow_giver(895, "start", 14501, 3435, 82, 275, name="A Third Marshal"),
        slow_giver(895, "start", 14502, 3435, 84, 275, name="A Third Marshal"),
        slow_giver(895, "end", 14500, 3435, 80, 275, name="A Third Marshal"),
        slow_giver(896, "start", 14600, 3436, 120, 0, name="A Fourth Marshal"),
        slow_giver(896, "end", 14600, 3436, 120, 0, name="A Fourth Marshal"),
        slow_giver(897, "start", 14700, 3437, 160, 900, name="A Fifth Marshal"),
        slow_giver(897, "end", 14700, 3437, 160, 900, name="A Fifth Marshal"),
        slow_giver(898, "start", 14800, 3438, 200, 3600, name="A Sixth Marshal"),
        slow_giver(898, "end", 14800, 3438, 200, 3600, name="A Sixth Marshal"),
    ]
    spawns = [
        spawn(STEELFORGE, TATTERNACK, 0, 0, level=30, name="Tatternack Steelforge"),
        spawn(3001, 200, 400, 0),
        spawn(3002, 201, 500, 0),
        spawn(3003, 202, 600, 0),
        spawn(3004, 203, 700, 0),
        spawn(3005, 204, 800, 0),
        spawn(3101, BACKSTABBER_DROPPER_1, 900, 0, name="Backstabber Dropper"),
        spawn(3102, BACKSTABBER_DROPPER_2, 920, 0, name="Backstabber Dropper"),
        spawn(3103, WAND_DROPPER, 940, 0, name="Wand Dropper"),
        spawn(3104, SHIELD_DROPPER, 960, 0, name="Shield Dropper"),
    ]
    loot = [
        {"item": BACKSTABBER, "entry": BACKSTABBER_DROPPER_1},
        {"item": BACKSTABBER, "entry": BACKSTABBER_DROPPER_2},
        {"item": WAND, "entry": WAND_DROPPER},
        {"item": WAR_SHIELD, "entry": SHIELD_DROPPER},
    ]
    starts = [
        started(893, TATTERNACK),
        started(894, 3434),
        started(895, 3435),
        started(896, 3436),
        started(897, 3437),
        started(898, 3438),
    ]
    ends = [
        ended(893, TATTERNACK),
        ended(894, 3434),
        ended(895, 3435),
        ended(896, 3436),
        ended(897, 3437),
        ended(898, 3438),
    ]
    return questers.catalogue(quests, givers, spawns, loot, starts, ends)


def giver_refused(qid=893, age=2, name="Mirra"):
    return questers.Attempt(
        name,
        "take quest:%d" % qid,
        "error",
        reason=questers.GIVER_REACH_REFUSAL,
        age_minutes=age,
    )


def not_eligible(qid=893, age=2, name="Mirra"):
    return questers.Attempt(
        name,
        "take quest:%d" % qid,
        "error",
        reason=NOT_ELIGIBLE,
        age_minutes=age,
    )


def barrens_mirra(**kw):
    return mirra(level=24, zone_id=NORTHSHIRE, x=0.0, **kw)


class TheModulesWords(unittest.TestCase):
    def test_the_constant_is_the_modules_words(self):
        self.assertEqual(
            questers.GIVER_REACH_REFUSAL, "no giver of that quest in reach"
        )

    def test_the_giver_read_carries_the_respawn_on_both_halves(self):
        self.assertEqual(classquest.GIVERS_SQL.count("spawntimesecs"), 2)
        self.assertEqual(classquest.GIVERS_SQL.count("AS respawn"), 1)


class TheRespawnWait(unittest.TestCase):
    """classquest.giver_wait, over the ticket's giver and its neighbours."""

    def setUp(self):
        self.cat = giver_world()

    def test_the_ticket_s_giver_waits_the_respawn_rounded_up(self):
        self.assertEqual(classquest.giver_wait(self.cat.quest(893)), 5)

    def test_the_wait_is_the_soonest_spawn_rounded_up_and_clamped(self):
        self.assertEqual(classquest.giver_wait(self.cat.quest(897)), 15)
        self.assertEqual(classquest.giver_wait(self.cat.quest(898)), 30)

    def test_a_fast_giver_waits_nothing(self):
        self.assertEqual(classquest.giver_wait(self.cat.quest(894)), 0)

    def test_a_giver_of_many_spawns_waits_nothing(self):
        self.assertEqual(classquest.giver_wait(self.cat.quest(895)), 0)

    def test_an_unread_respawn_waits_nothing(self):
        self.assertEqual(classquest.giver_wait(self.cat.quest(896)), 0)


class TheHold(unittest.TestCase):
    def setUp(self):
        self.cat = giver_world()

    def test_a_just_refused_take_is_held(self):
        tried = [giver_refused(age=2)]
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset({893}))

    def test_the_hold_ends_when_the_newest_refusal_is_old_enough(self):
        tried = [giver_refused(age=classquest.RESPAWN_MIN_MINUTES)]
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset())

    def test_a_fast_giver_s_take_is_not_held(self):
        tried = [giver_refused(qid=894, age=2)]
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset())

    def test_a_giver_of_many_spawns_is_not_held(self):
        tried = [giver_refused(qid=895, age=2)]
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset())

    def test_another_quester_s_refusal_holds_nothing(self):
        tried = [giver_refused(name="Kellan", age=2)]
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset())

    def test_a_take_refused_for_another_reason_holds_nothing(self):
        tried = [not_eligible(age=2)]
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset())
        self.assertEqual(questers.giver_refusals("Mirra", tried), {})

    def test_only_this_quester_s_take_rows_count(self):
        tried = [
            giver_refused(age=4),
            giver_refused(age=3, name="Kellan"),
            not_eligible(qid=894, age=2),
            questers.Attempt(
                "Mirra",
                "turnin quest:893",
                "error",
                reason=questers.GIVER_REACH_REFUSAL,
                age_minutes=2,
            ),
        ]
        self.assertEqual(questers.giver_refusals("Mirra", tried), {893: (1, 4)})


class ThePass(unittest.TestCase):
    """Through `plan`: the hold keeps the take away, the respawn wait brings it
    back, and a slow giver's refusals never make the quest broken."""

    def setUp(self):
        self.cat = giver_world()

    def test_three_refusals_inside_the_wait_do_not_break_the_quest(self):
        tried = [giver_refused(age=m) for m in (4, 3, 2)]
        p = questers.plan(self.cat, barrens_mirra(), questers.Clock(), 0.0, tried=tried)
        self.assertEqual([b.quest for b in p.broken if b.quest == 893], [])
        self.assertNotEqual(
            (p.move.kind if p.move else None, p.move and p.move.quest),
            (classquest.TAKE, 893),
        )

    def test_the_take_is_asked_again_after_the_wait(self):
        tried = [giver_refused(age=classquest.RESPAWN_MIN_MINUTES)]
        p = questers.plan(self.cat, barrens_mirra(), questers.Clock(), 0.0, tried=tried)
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 893))

    def test_three_refusals_across_three_waits_still_do_not_break_it(self):
        tried = [giver_refused(age=m) for m in (30, 20, 10)]
        p = questers.plan(self.cat, barrens_mirra(), questers.Clock(), 0.0, tried=tried)
        self.assertEqual([b.quest for b in p.broken if b.quest == 893], [])
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 893))

    def test_a_fast_giver_still_breaks_after_three_refusals(self):
        tried = [giver_refused(qid=894, age=m) for m in (4, 3, 2)]
        p = questers.plan(self.cat, barrens_mirra(), questers.Clock(), 0.0, tried=tried)
        self.assertEqual([b.quest for b in p.broken], [894])
        self.assertTrue(p.broken[0].reason.startswith(questers.REFUSED_TAKE))

    def test_a_giver_of_many_spawns_still_breaks_after_three_refusals(self):
        tried = [giver_refused(qid=895, age=m) for m in (4, 3, 2)]
        p = questers.plan(self.cat, barrens_mirra(), questers.Clock(), 0.0, tried=tried)
        self.assertEqual([b.quest for b in p.broken], [895])

    def test_a_refusal_of_another_kind_at_the_slow_giver_still_counts(self):
        tried = [giver_refused(age=m) for m in (40, 30, 20)] + [
            not_eligible(age=m) for m in (3, 2, 1)
        ]
        p = questers.plan(self.cat, barrens_mirra(), questers.Clock(), 0.0, tried=tried)
        self.assertEqual([b.quest for b in p.broken], [893])
        self.assertTrue(p.broken[0].reason.startswith(questers.REFUSED_TAKE))
        self.assertIn(NOT_ELIGIBLE, p.broken[0].reason)


if __name__ == "__main__":
    unittest.main()
