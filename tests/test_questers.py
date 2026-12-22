"""The questers' play (questers.py, #924): every quest in reach, zone by zone,
and a quest that stops progressing is broken with its reason."""

import dataclasses
import inspect
import unittest
from unittest import mock

import classhunt
import classquest
import guildjobs
import questcatalogue
import questers
import questledger

ELWYNN, NORTHSHIRE, WESTFALL, REDRIDGE, DUSKWOOD = 12, 9, 40, 44, 10
BARRENS = 17
BADLANDS = 15
HUMAN, ORC = 1, 2
PRIEST, WARRIOR = 5, 1
ALLIANCE_MASK, HORDE_MASK = 1101, 690


def quest(
    qid,
    zone,
    level,
    *,
    min_level=1,
    races=0,
    classes=0,
    prev=0,
    kill=0,
    count=1,
    title="",
):
    return {
        "id": qid,
        "title": title or "Quest %d" % qid,
        "sort": zone,
        "zone": zone,
        "level": level,
        "info": 0,
        "min_level": min_level,
        "races": races,
        "classes": classes,
        "prev_signed": prev,
        "prev": prev,
        "exclusive": 0,
        "reward": 0,
        "display": 0,
        "grp": 0,
        "npc1": kill,
        "npc_count1": count,
    }


def giver(qid, role, guid, entry, x, y, map_id=0, name="Marshal"):
    return {
        "quest": qid,
        "role": role,
        "guid": guid,
        "entry": entry,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": name,
    }


def spawn(guid, entry, x, y, level=2, map_id=0, name="Wolf"):
    return {
        "guid": guid,
        "entry": entry,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": name,
        "rank": 0,
        "level": level,
    }


def started(qid, entry):
    return {"quest": qid, "kind": "creature", "entry": entry}


def ended(qid, entry, kind="creature"):
    return {"quest": qid, "kind": kind, "entry": entry}


def world(
    extra_quests=(),
    extra_givers=(),
    extra_starts=(),
    extra_ends=(),
    extra_spawns=(),
    extra_loot=(),
    drop=(),
    extra_objects=(),
    extra_chests=(),
    extra_focus=(),
):
    """Northshire (sorted under its area, 9), Goldshire in Elwynn (12), two
    zones further on, and quests a Human priest may not take."""
    quests = [
        quest(1, NORTHSHIRE, 2, kill=200, count=8, title="Wolves Across the Border"),
        quest(2, NORTHSHIRE, 3, kill=201, title="Kobold Camp Cleanup"),
        quest(3, ELWYNN, 4, title="Report to Goldshire"),
        quest(4, NORTHSHIRE, 2, races=HORDE_MASK, title="A Horde Errand"),
        quest(5, NORTHSHIRE, 2, classes=1 << (WARRIOR - 1), title="Simple Letter"),
        quest(6, NORTHSHIRE, 3, prev=1, title="After the Wolves"),
        quest(7, NORTHSHIRE, 12, min_level=10, title="Too High For Now"),
        quest(20, WESTFALL, 4, title="The Westfall Stew"),
        quest(21, WESTFALL, 12, title="The Defias Brotherhood"),
        quest(30, REDRIDGE, 6, title="Redridge Goulash"),
        quest(31, REDRIDGE, 18, title="Blackrock Menace"),
    ] + list(extra_quests)
    givers = [
        giver(1, "start", 1001, 100, 0, 0),
        giver(1, "end", 1001, 100, 0, 0),
        giver(2, "start", 1002, 101, 60, 0),
        giver(2, "end", 1002, 101, 60, 0),
        giver(3, "start", 1003, 102, 400, 0),
        giver(3, "end", 1003, 102, 400, 0),
        giver(4, "start", 1004, 103, 5, 0),
        giver(4, "end", 1004, 103, 5, 0),
        giver(5, "start", 1005, 104, 5, 0),
        giver(5, "end", 1005, 104, 5, 0),
        giver(6, "start", 1001, 100, 0, 0),
        giver(6, "end", 1001, 100, 0, 0),
        giver(7, "start", 1001, 100, 0, 0),
        giver(7, "end", 1001, 100, 0, 0),
        giver(20, "start", 1020, 120, 3000, 0),
        giver(20, "end", 1020, 120, 3000, 0),
        giver(21, "start", 1020, 120, 3000, 0),
        giver(21, "end", 1020, 120, 3000, 0),
        giver(30, "start", 1030, 130, 2000, 0),
        giver(30, "end", 1030, 130, 2000, 0),
        giver(31, "start", 1030, 130, 2000, 0),
        giver(31, "end", 1030, 130, 2000, 0),
    ] + list(extra_givers)
    spawns = [spawn(2001, 200, 150, 0), spawn(2002, 201, 250, 0, level=3)]
    spawns.extend(extra_spawns)
    # What is named to give and take each quest, spawned or not.
    named = {g["quest"]: g["entry"] for g in givers if g["role"] == "start"}
    starts = [started(q, e) for q, e in sorted(named.items())] + list(extra_starts)
    enders = {g["quest"]: g["entry"] for g in givers if g["role"] == "end"}
    ends = [ended(q, e) for q, e in sorted(enders.items())] + list(extra_ends)
    # The spawned givers and enders catalogue() reads: `drop` takes the spawn
    # out of these while `starts` and `ends` still name it.
    givers = [g for g in givers if g["guid"] not in drop]
    objects = [dict(o, creature=False) for o in extra_objects]
    focus = [dict(f) for f in extra_focus]
    return questers.catalogue(
        quests,
        givers,
        spawns,
        list(extra_loot),
        starts,
        ends,
        object_rows=objects,
        chest_rows=list(extra_chests),
        focus_rows=focus,
    )


def mirra(**kw):
    base = dict(
        name="Mirra",
        level=2,
        race=HUMAN,
        class_id=PRIEST,
        map_id=0,
        x=10.0,
        y=0.0,
        zone_id=ELWYNN,
        online=True,
    )
    base.update(kw)
    return questers.Member(**base)


def walk(member, cat, rounds=20, clock=None):
    """Play the quester forward: each take goes into the log at once, each
    hunt completes the quest, each hand-in rewards it. Returns the moves."""
    clock = clock or questers.Clock()
    moves = []
    for i in range(rounds):
        p = questers.plan(cat, member, clock, now=60.0 * i)
        if p.move is None:
            break
        moves.append((p.move.kind, p.move.quest))
        log, done = dict(member.quest_log), set(member.quests_done)
        if p.move.kind == classquest.TAKE:
            if p.move.quest in {20, 21, 30, 31}:
                break  # the walk to the next zone
            log[p.move.quest] = questers.STATUS_INCOMPLETE
            if not cat.quest(p.move.quest).kills:
                log[p.move.quest] = questers.STATUS_COMPLETE
        elif p.move.kind == classquest.HUNT:
            log[p.move.quest] = questers.STATUS_COMPLETE
        elif p.move.kind == classquest.TURN_IN:
            log.pop(p.move.quest)
            done.add(p.move.quest)
        member = questers.Member(
            **{**member.__dict__, "quest_log": log, "quests_done": frozenset(done)}
        )
    return moves, member


class EveryQuestInReach(unittest.TestCase):
    def test_a_starting_area_quest_is_of_the_zone_the_quester_stands_in(self):
        cat = world()
        self.assertEqual(cat.facts[1].zone, ELWYNN)
        self.assertEqual(questers.in_reach(cat, mirra(), ELWYNN), [1, 2, 3])

    def test_race_class_level_and_the_quest_before_it_are_held_to(self):
        cat = world()
        warrior = mirra(class_id=WARRIOR)
        self.assertIn(5, questers.in_reach(cat, warrior, ELWYNN))
        self.assertNotIn(4, questers.in_reach(cat, mirra(), ELWYNN))
        self.assertIn(4, questers.in_reach(cat, mirra(race=ORC), ELWYNN))
        self.assertNotIn(7, questers.in_reach(cat, mirra(), ELWYNN))
        self.assertNotIn(6, questers.in_reach(cat, mirra(), ELWYNN))
        done = mirra(quests_done=frozenset({1}))
        self.assertIn(6, questers.in_reach(cat, done, ELWYNN))

    def test_it_takes_the_nearest_quest_first(self):
        p = questers.plan(world(), mirra(x=55.0), questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 2))
        p = questers.plan(world(), mirra(x=0.0), questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 1))

    def test_it_takes_every_open_quest_in_its_zone_then_works_and_hands_them_in(self):
        moves, member = walk(mirra(), world())
        taken = [q for k, q in moves if k == classquest.TAKE]
        # Every quest open to it in Elwynn, the one the wolves open too, and only
        # then the walk on to the next zone.
        self.assertEqual(sorted(taken[:-1]), [1, 2, 3, 6])
        self.assertEqual(member.quests_done, frozenset({1, 2, 3, 6}))
        self.assertEqual(moves[-1], (classquest.TAKE, 20))

    def test_it_does_not_move_on_while_a_quest_in_reach_is_left(self):
        cat = world()
        member = mirra(quests_done=frozenset({1, 3, 6}))
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 2))
        held = mirra(quests_done=frozenset({1, 3, 6}), quest_log={2: 3})
        p = questers.plan(cat, held, questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.HUNT, 2))

    def test_the_next_zone_is_the_lowest_band_that_holds_a_quest_in_reach(self):
        cat = world()
        done = mirra(level=5, quests_done=frozenset({1, 2, 3, 6}))
        self.assertEqual(questers.next_zone(cat, done)[0], WESTFALL)
        # Westfall finished, Redridge is next.
        later = mirra(level=5, quests_done=frozenset({1, 2, 3, 6, 20}))
        zone, opens = questers.next_zone(cat, later)
        self.assertEqual((zone, opens), (REDRIDGE, [30]))
        p = questers.plan(cat, later, questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 30))
        self.assertIn("goes on to", p.move.said)

    def test_the_next_zone_skips_a_zone_a_death_loop_avoids(self):
        cat = world()
        done = mirra(level=5, quests_done=frozenset({1, 2, 3, 6}))
        self.assertEqual(questers.next_zone(cat, done)[0], WESTFALL)
        zone, _opens = questers.next_zone(cat, done, avoid={WESTFALL})
        self.assertEqual(zone, REDRIDGE)

    def test_plan_goes_elsewhere_when_the_next_zone_is_a_death_loop_zone(self):
        # A quester that hearthed out of a death loop keeps its Searing Gorge
        # quests, so without avoidance it plans a walk straight back (#3664).
        cat = world()
        done = mirra(level=5, quests_done=frozenset({1, 2, 3, 6}))
        p = questers.plan(cat, done, questers.Clock(), 0.0, avoid={WESTFALL})
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 30))
        self.assertIn("Redridge", p.move.said)

    def test_a_quest_with_no_objective_spawns_is_not_offered(self):
        # Quest 99 requires killing creature 999, but no spawns for 999 are provided.
        cat = world(
            extra_quests=[quest(99, ELWYNN, 2, kill=999, title="Unspawned Hunt")],
            extra_givers=[
                giver(99, "start", 1099, 199, 100, 0),
                giver(99, "end", 1099, 199, 100, 0),
            ],
        )
        # The quest has a giver but no objective spawns - it should not be in reach.
        self.assertNotIn(99, questers.in_reach(cat, mirra(), ELWYNN))
        # The quest should also not be open_to the member.
        self.assertFalse(questers.open_to(cat, mirra(), 99))

    def test_a_zone_on_the_other_continent_is_crossed_to(self):
        far = [quest(40, 148, 4, title="Darkshore Fish")]
        cat = world(
            extra_quests=far,
            extra_givers=[
                giver(40, "start", 1040, 140, 0, 0, map_id=1),
                giver(40, "end", 1040, 140, 0, 0, map_id=1),
            ],
        )
        member = mirra(level=5, quests_done=frozenset({1, 2, 3, 6, 20, 30}))
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.to_map), (classquest.CROSS, 1))

    def test_a_full_log_takes_nothing_and_works_what_it_holds(self):
        log = {100 + i: 3 for i in range(questers.LOG_SLOTS - 1)}
        log[1] = 3
        p = questers.plan(world(), mirra(quest_log=log), questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.HUNT, 1))

    def test_a_take_that_went_through_is_not_asked_again_before_the_log_saves(self):
        tried = [questers.Attempt("Mirra", "take quest:1", "applied", age_minutes=2)]
        p = questers.plan(world(), mirra(x=0.0), questers.Clock(), 0.0, tried=tried)
        self.assertNotEqual((p.move.kind, p.move.quest), (classquest.TAKE, 1))

    def test_northwatch_uses_the_live_log_status_from_a_refused_take(self):
        northwatch = quest(891, 17, 20, min_level=13, kill=3393)
        northwatch.update(
            npc2=3455, npc_count2=1, npc3=3454, npc_count3=1, item1=5078, item_count1=10
        )
        droppers = (3393, 3455, 3454, 3385, 3386)
        cat = world(
            extra_quests=[northwatch],
            # The brief has no giver or ender row. Use a fixture-only relation
            # separate from the objective creatures and synthetic distances.
            extra_givers=[
                giver(891, role, 1891, 2891, 0, 0, map_id=1)
                for role in ("start", "end")
            ],
            extra_spawns=[
                spawn(2891 + i, entry, 40 * i, 0, level=20, map_id=1)
                for i, entry in enumerate(droppers, 1)
            ],
            extra_loot=[{"item": 5078, "entry": entry} for entry in droppers],
        )
        member = mirra(level=20, race=ORC, zone_id=17, map_id=1)
        # DoQuest writes the status it read from the live log into its result.
        # The saved log used by the planner is still empty in this fixture.
        for reason, status, age, expected in (
            ("already in the quest log", 3, 1, classquest.HUNT),
            ("already in the quest log", 1, 1, classquest.TURN_IN),
            (
                "already in the quest log",
                3,
                classquest.TAKE_SETTLE_MINUTES,
                classquest.TAKE,
            ),
            ("no giver of that quest in reach", 0, 1, classquest.TAKE),
        ):
            with self.subTest(reason=reason, status=status, age=age):
                tried = questers.attempts(
                    [
                        {
                            "target_name": member.name,
                            "command": "take quest:891",
                            "source": guildjobs.source_for(
                                questers.ACTION, member.name
                            ),
                            "status": "error",
                            "age": age,
                            "result": (
                                '{"outcome":"refused","reason":"%s",'
                                '"who":"Mirra","quest_id":891,"giver":%d,"holder":"creature",'
                                '"status":%d,"retryable":true,"request":"take quest:891"}'
                                % (reason, 2891 if status else 0, status)
                            ),
                        }
                    ]
                )
                plan = questers.plan(cat, member, questers.Clock(), 0.0, tried=tried)
                self.assertEqual(plan.broken, ())
                self.assertEqual((plan.move.kind, plan.move.quest), (expected, 891))


class AQuestTheBotDropsAsBelowItIsNotTaken(unittest.TestCase):
    """The bot's own quest-log trim drops a quest it is more than
    questers.WORTH_BELOW levels over, so a quester never takes one.

    2026-11-24 to 2026-12-01 on the dev realm: 167 of the questers' 182 takes
    were of quests already grey to them (a level 49 quester took seven level 4
    to 12 quests of its home zone five to eight times each), every one was
    dropped again by the bot's trim, and 205 of the 302 quests the questers'
    logs lost without a reward were under that line."""

    def test_a_quest_more_than_the_line_under_the_quester_is_not_in_reach(self):
        cat = world()
        # Level 7: Wolves Across the Border (2) is 5 under, the line is 4.
        seven = mirra(level=7)
        self.assertEqual(questers.in_reach(cat, seven, ELWYNN), [2, 3])
        self.assertFalse(questers.open_to(cat, seven, 1))
        # At the line itself the quest is still worth doing.
        self.assertTrue(questers.open_to(cat, mirra(level=6), 1))

    def test_the_plan_takes_the_quest_in_line_not_the_nearer_one_under_it(self):
        # Wolves' giver stands where the quester stands; Kobold Camp's is 50
        # yards off.
        p = questers.plan(world(), mirra(level=7, x=0.0), questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 2))

    def test_a_zone_whose_quests_are_all_under_the_line_is_left(self):
        # A level 12 quester in Elwynn: every quest there is under the line,
        # so it goes on to the next zone with a quest it may keep (Too High For
        # Now, level 12, done).
        member = mirra(level=12, quests_done=frozenset({7}))
        p = questers.plan(world(), member, questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 21))
        self.assertIn("goes on to", p.move.said)

    def test_a_quest_whose_level_follows_the_quester_is_never_under_it(self):
        # QuestLevel -1: the world gives it the player's own level.
        cat = world(
            extra_quests=[quest(60, ELWYNN, -1, title="Follows Your Level")],
            extra_givers=[
                giver(60, "start", 1060, 160, 30, 0),
                giver(60, "end", 1060, 160, 30, 0),
            ],
        )
        self.assertTrue(questers.open_to(cat, mirra(level=40), 60))


# A zone whose band is lower than Westfall's (2026-10-19 on the dev realm:
# Durotar for questers of 14 to 22, who had done or broken every quest a
# creature there gives, and still held two that an item starts).
DUROTAR = 14


def item_started(qid, entry=4881):
    return {"quest": qid, "kind": "item", "entry": entry}


class NextZoneHasAGiverToGoTo(unittest.TestCase):
    """A zone is gone to only for a quest whose giver the quester can walk to:
    one only an item starts, or one whose givers it leaves for now, made the
    quester pick that zone every pass and then say it 'has no way there'."""

    def done_with_elwynn(self, **kw):
        # Elwynn done, and Durotar's quest a creature gives (52) done too.
        return mirra(level=5, quests_done=frozenset({1, 2, 3, 6, 52}), **kw)

    def durotar(self, extra_quests=(), extra_givers=(), extra_starts=()):
        """The world with a Durotar whose one creature-given quest (52) is
        done, as the realm's quester had done or broken them all."""
        return world(
            extra_quests=[quest(52, DUROTAR, 2, title="Carry Your Weight")]
            + list(extra_quests),
            extra_givers=[
                giver(52, "start", 1052, 152, 500, 0),
                giver(52, "end", 1052, 152, 500, 0),
            ]
            + list(extra_givers),
            extra_starts=list(extra_starts),
        )

    def test_a_zone_whose_open_quests_an_item_starts_is_passed_over(self):
        cat = self.durotar(
            extra_quests=[quest(50, DUROTAR, 2, title="The Admiral's Orders")],
            extra_starts=[item_started(50)],
        )
        # The quest is in reach: race, level and chain allow it.
        self.assertEqual(questers.in_reach(cat, self.done_with_elwynn(), DUROTAR), [50])
        self.assertEqual(questers.next_zone(cat, self.done_with_elwynn())[0], WESTFALL)
        p = questers.plan(cat, self.done_with_elwynn(), questers.Clock(), 0.0)
        self.assertIsNotNone(p.move, p.line)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 20))
        self.assertNotIn("has no way there", p.line)

    def test_an_item_started_zone_on_the_other_continent_is_not_crossed_to(self):
        cat = self.durotar(
            extra_quests=[quest(50, DUROTAR, 2, title="The Admiral's Orders")],
            extra_starts=[item_started(50)],
        )
        member = self.done_with_elwynn(map_id=1)
        zone, _opens = questers.next_zone(cat, member)
        self.assertNotEqual(zone, DUROTAR)

    def test_a_zone_whose_only_giver_it_leaves_for_now_is_passed_over(self):
        cat = world(
            extra_quests=[quest(51, DUROTAR, 2, title="Vanquish the Betrayers")],
            extra_givers=[
                giver(51, "start", 1051, 151, 500, 0),
                giver(51, "end", 1051, 151, 500, 0),
            ],
        )
        member = self.done_with_elwynn()
        self.assertEqual(questers.next_zone(cat, member)[0], DUROTAR)
        other_side = "the way to the spawn crosses the other side's ground"
        self.assertIn(other_side, classquest.SPAWN_REFUSALS)
        tried = [
            questers.Attempt(
                "Mirra",
                "walk-to",
                "error",
                reason=other_side,
                spawn=1051,
                age_minutes=5,
            )
        ]
        p = questers.plan(cat, member, questers.Clock(), 0.0, tried=tried)
        self.assertIsNotNone(p.move, p.line)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 20))
        # Once the hold on that giver lapses, the zone is gone to again.
        later = [
            questers.Attempt(
                **{**tried[0].__dict__, "age_minutes": classquest.SPAWN_REFUSED_MINUTES}
            )
        ]
        p = questers.plan(cat, member, questers.Clock(), 0.0, tried=later)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 51))

    def test_a_zone_with_a_giver_to_go_to_is_still_chosen_first(self):
        cat = world(
            extra_quests=[
                quest(50, DUROTAR, 2, title="The Admiral's Orders"),
                quest(51, DUROTAR, 2, title="Vanquish the Betrayers"),
            ],
            extra_givers=[
                giver(51, "start", 1051, 151, 500, 0),
                giver(51, "end", 1051, 151, 500, 0),
            ],
            extra_starts=[item_started(50)],
        )
        zone, opens = questers.next_zone(cat, self.done_with_elwynn())
        self.assertEqual((zone, opens), (DUROTAR, [51]))


def walk_row(reason, age, spawn=1003, status="error", name="Mirra"):
    """One quester walk row of the command log, ended by the module with
    `reason` (a refusal when the status failed), `age` minutes ago."""
    outcome = "refused" if status == "error" else "arrived"
    return {
        "id": 9,
        "target_name": name,
        "command": "walk-to-spawn creature:%d map:0 x:400 y:0" % spawn,
        "source": guildjobs.source_for(questers.WALK_ACTION, name),
        "status": status,
        "result": '{"outcome":"%s","reason":"%s","retryable":true}' % (outcome, reason),
        "age": age,
    }


# The module's far walk walls, in its own words (FarWalkRefusal, and the hold
# another verb places on a character).
WALLS = (
    "this character has started as many far walks this hour as one may",
    "the realm has as many far walks under way as it allows",
    "character is held by another verb",
)
LETHAL_ROAD = "the road to the spawn crosses ground far above its level"


class FarWalkWallsWait(unittest.TestCase):
    """A quester whose walk the realm refused for a far walk wall waits the
    wall's own time (classquest.BACKOFF_MINUTES) before it walks again
    (2026-10-18 to 2026-10-20 on the dev realm: the twenty questers' walks
    were refused 2,276 times for the bot's far walk budget and 2,453 times as
    held by another verb, because the same walk was asked every pass, about
    every two minutes)."""

    def member(self, **kw):
        # Northshire done but for Report to Goldshire, its giver 390 yards off.
        return mirra(level=5, quests_done=frozenset({1, 2, 6}), **kw)

    def plan(self, *rows, member=None):
        tried = questers.attempts(rows)
        return questers.plan(
            world(), member or self.member(x=-700.0), questers.Clock(), 0.0, tried=tried
        )

    def test_with_no_refused_walk_it_walks(self):
        p = self.plan()
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 3))

    def test_a_walk_refused_for_a_wall_holds_the_quester_the_wall_s_time(self):
        for wall in WALLS:
            with self.subTest(wall=wall):
                self.assertIn(wall, classquest.BACKOFF_MINUTES)
                wait = classquest.BACKOFF_MINUTES[wall]
                p = self.plan(walk_row(wall, 5))
                self.assertIsNone(p.move, p.line)
                self.assertIn("waits", p.line)
                self.assertIn(wall, p.line)
                self.assertIn("%d more minute" % (wait - 5), p.line)
                due = self.plan(walk_row(wall, wait))
                self.assertIsNotNone(due.move, due.line)
                self.assertEqual((due.move.kind, due.move.quest), (classquest.TAKE, 3))

    def test_a_near_hand_in_is_not_held_by_a_far_walk_wall(self):
        member = self.member(quest_log={3: questers.STATUS_COMPLETE})
        p = self.plan(walk_row(WALLS[0], 5), member=member)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, 3))

    def test_a_far_hand_in_is_still_held_by_a_far_walk_wall(self):
        member = self.member(x=-700.0, quest_log={3: questers.STATUS_COMPLETE})
        p = self.plan(walk_row(WALLS[0], 5), member=member)
        self.assertIsNone(p.move, p.line)
        self.assertIn("waits", p.line)

    def test_a_near_walk_is_held_by_another_verb_s_hold(self):
        # 2026-10-27/28 on the dev realm: a quester's 170-yard hunt walk was
        # refused as held by another verb every pass, about every two minutes,
        # nine times in a row; the hold is on the character, not the road, so
        # a near walk waits it out as a far one does.
        held = classquest.HELD_REASON
        wait = classquest.BACKOFF_MINUTES[held]
        p = self.plan(walk_row(held, 2), member=self.member())
        self.assertIsNone(p.move, p.line)
        self.assertIn("waits %d more minutes to walk: %s" % (wait - 2, held), p.line)
        due = self.plan(walk_row(held, wait), member=self.member())
        self.assertEqual((due.move.kind, due.move.quest), (classquest.TAKE, 3))

    def test_a_near_walk_is_not_held_by_a_far_walk_budget(self):
        for wall in (classquest.BOT_BUDGET_REASON, classquest.REALM_FULL_REASON):
            with self.subTest(wall=wall):
                p = self.plan(walk_row(wall, 2), member=self.member())
                self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 3))

    def test_only_the_newest_row_decides(self):
        budget = WALLS[0]
        p = self.plan(walk_row(budget, 10), walk_row("", 3, status="done"))
        self.assertIsNotNone(p.move, p.line)
        p = self.plan(walk_row("", 10, status="done"), walk_row(budget, 3))
        self.assertIsNone(p.move, p.line)

    def test_another_quester_s_refusal_does_not_hold_it(self):
        p = self.plan(walk_row(WALLS[0], 5, name="Durga"))
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 3))

    def test_a_drop_needs_no_walk_and_is_not_held(self):
        member = self.member(quest_log={2: questers.STATUS_INCOMPLETE})
        tried = questers.attempts([walk_row(WALLS[0], 5)])
        p = questers.plan(
            world(), member, questers.Clock(), 0.0, frozenset({2}), tried=tried
        )
        self.assertIsNotNone(p.move, p.line)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.ABANDON, 2))


class ALethalRoadPassesTheGiverOver(unittest.TestCase):
    """A walk the module refused because the road to the spawn crosses ground
    far above the quester's level (SpawnWalkRefusal) leaves that spawn for
    classquest.SPAWN_REFUSED_MINUTES, as a drop on the way does: the road will
    be as deadly on the next pass (2026-10-20: Pindle's walk to Deputy Willem
    was refused so five times in a row, one pass after another)."""

    def test_the_lethal_road_is_a_lasting_spawn_refusal(self):
        self.assertIn(LETHAL_ROAD, classquest.SPAWN_REFUSALS)
        self.assertNotIn(LETHAL_ROAD, classquest.SPAWN_SHORT_REFUSALS)

    def test_the_zone_of_a_giver_behind_a_lethal_road_is_passed_over(self):
        cat = world(
            extra_quests=[quest(51, DUROTAR, 2, title="Vanquish the Betrayers")],
            extra_givers=[
                giver(51, "start", 1051, 151, 500, 0),
                giver(51, "end", 1051, 151, 500, 0),
            ],
        )
        member = mirra(level=5, quests_done=frozenset({1, 2, 3, 6, 52}))
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 51))
        tried = questers.attempts([walk_row(LETHAL_ROAD, 5, spawn=1051)])
        self.assertEqual(questers.left_spawns("Mirra", tried), frozenset({1051}))
        p = questers.plan(cat, member, questers.Clock(), 0.0, tried=tried)
        self.assertIsNotNone(p.move, p.line)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 20))
        self.assertNotIn("waits", p.line)
        later = questers.attempts(
            [walk_row(LETHAL_ROAD, classquest.SPAWN_REFUSED_MINUTES, spawn=1051)]
        )
        p = questers.plan(cat, member, questers.Clock(), 0.0, tried=later)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 51))


# The module's answer to a crossing row, as the command log holds it.
NO_TRANSPORT = (
    "no transport the module knows sails from this map to that map for this faction"
)
AT_ONCE = "the realm already has as many crossings as it allows (Overseer.Cross.AtOnce)"


def crossing_row(reason, retry, age, to_map=1, source="guildjobs:quester-cross:Mirra"):
    """One crossing row of the command log, refused by the module with
    `reason` (CrossResultJson's own shape), `age` minutes ago."""
    result = '{"outcome":"refused","reason":"%s","retry":%s,"map":%d,"steps":0}' % (
        reason,
        "true" if retry else "false",
        to_map,
    )
    return {
        "id": 7,
        "target_name": "Mirra",
        "command": "cross-to-map map:%d" % to_map,
        "source": source,
        "status": "error",
        "result": result,
        "age": age,
    }


class OneCrossingAtATime(unittest.TestCase):
    """A quester's crossing shares the guild's one crossing clock and walls
    (guildjobs.CROSS_ACTIONS): asked once, not every pass (2026-10-18)."""

    def setUp(self):
        far = [quest(40, 148, 4, title="Darkshore Fish")]
        self.cat = world(
            extra_quests=far,
            extra_givers=[
                giver(40, "start", 1040, 140, 0, 0, map_id=1),
                giver(40, "end", 1040, 140, 0, 0, map_id=1),
            ],
        )
        self.member = mirra(level=5, quests_done=frozenset({1, 2, 3, 6, 20, 30}))

    def plan(self, *rows):
        crossings = guildjobs.recent_from_rows(rows)
        return questers.plan(
            self.cat, self.member, questers.Clock(), 0.0, crossings=crossings
        )

    def test_the_crossing_row_has_its_own_source_on_the_shared_clock(self):
        p = self.plan()
        step = questers.step_for(self.member, p.move, 0)
        self.assertEqual([r.command for r in step.rows], ["cross-to-map map:1"])
        self.assertEqual(step.rows[0].source, "guildjobs:quester-cross:Mirra")
        self.assertIn(guildjobs.action_of(step.rows[0].source), guildjobs.CROSS_ACTIONS)
        self.assertEqual(questers.CROSS_ACTION, questers.ACTION + "-cross")

    def test_a_crossing_the_world_has_no_transport_for_is_not_asked_again(self):
        p = self.plan(crossing_row(NO_TRANSPORT, False, age=60))
        self.assertIsNone(p.move)
        self.assertIn(NO_TRANSPORT, p.line)

    def test_the_wall_lifts_after_cross_wall_minutes(self):
        p = self.plan(
            crossing_row(NO_TRANSPORT, False, age=classquest.CROSS_WALL_MINUTES)
        )
        self.assertEqual((p.move.kind, p.move.to_map), (classquest.CROSS, 1))

    def test_a_crossing_refused_at_the_cap_waits_the_retry_minutes(self):
        young = self.plan(crossing_row(AT_ONCE, True, age=2))
        self.assertIsNone(young.move)
        self.assertIn("waits on its last crossing", young.line)
        due = self.plan(crossing_row(AT_ONCE, True, age=classquest.CROSS_RETRY_MINUTES))
        self.assertEqual((due.move.kind, due.move.to_map), (classquest.CROSS, 1))

    def test_a_class_quest_crossing_holds_the_questers_too(self):
        row = crossing_row(
            AT_ONCE, True, age=2, source="guildjobs:classquest-cross:Mirra"
        )
        self.assertIsNone(self.plan(row).move)


class WallsOnMapZero(unittest.TestCase):
    def test_a_crossing_to_map_zero_refused_for_good_is_walled(self):
        rows = [crossing_row(NO_TRANSPORT, False, age=5, to_map=0)]
        walls = guildjobs.class_walls("Mirra", guildjobs.recent_from_rows(rows))
        self.assertEqual(walls, {0: NO_TRANSPORT})


# Dun Morogh and Loch Modan, and the module's answer when the walk to the
# berth fails (2026-10-19 on the dev realm: three Alliance questers of 15 and
# 16 in Dun Morogh, sent to Durotar for its one quest in reach every pass).
DUN_MOROGH, LOCH_MODAN = 1, 38
DWARF = 3
BERTH = "the walk to the berth gave up on the ground"


def under_way_row(age, to_map=1):
    """A crossing row the module took and has not answered yet."""
    return {
        "id": 8,
        "target_name": "Mirra",
        "command": "cross-to-map map:%d" % to_map,
        "source": "guildjobs:quester-cross:Mirra",
        "status": "delivered",
        "result": "",
        "age": age,
    }


class AFailedCrossingPassesTheZoneOver(unittest.TestCase):
    """While its last crossing failed and the crossing clock holds it, a
    quester goes to the best zone on its own continent instead of choosing the
    zone across the sea and standing still until the clock lapses."""

    def setUp(self):
        # Durotar's quest is level 11, within GREEN_BELOW of the quester's 15
        # and inside questers.WORTH_BELOW: a grey one would be passed over for
        # Loch Modan (#1998), and one under the bot's worth line is not taken.
        self.cat = world(
            extra_quests=[
                quest(834, DUROTAR, 11, min_level=7, title="Winds in the Desert"),
                quest(60, LOCH_MODAN, 14, min_level=10, title="Stormpike's Order"),
            ],
            extra_givers=[
                giver(834, "start", 3293, 3293, 300, -4700, map_id=1, name="Rezlak"),
                giver(834, "end", 3293, 3293, 300, -4700, map_id=1, name="Rezlak"),
                giver(60, "start", 1060, 160, -5300, -2900, name="Mountaineer"),
                giver(60, "end", 1060, 160, -5300, -2900, name="Mountaineer"),
            ],
        )
        self.member = mirra(
            level=15,
            race=DWARF,
            zone_id=DUN_MOROGH,
            x=-5600.0,
            y=-500.0,
            quests_done=frozenset({1, 2, 3, 6, 7, 20, 21, 30, 31}),
        )

    def plan(self, *rows):
        crossings = guildjobs.recent_from_rows(rows)
        return questers.plan(
            self.cat, self.member, questers.Clock(), 0.0, crossings=crossings
        )

    def test_with_no_failed_crossing_it_still_crosses_for_the_lowest_band(self):
        self.assertEqual(questers.next_zone(self.cat, self.member)[0], DUROTAR)
        p = self.plan()
        self.assertEqual((p.move.kind, p.move.to_map), (classquest.CROSS, 1))

    def test_after_the_berth_walk_fails_it_goes_to_a_zone_on_its_own_map(self):
        p = self.plan(crossing_row(BERTH, True, age=2))
        self.assertIsNotNone(p.move, p.line)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 60))
        self.assertNotIn("waits on its last crossing", p.line)
        self.assertEqual(
            questers.next_zone(self.cat, self.member, unsailed=frozenset({1})),
            (LOCH_MODAN, [60]),
        )

    def test_with_no_crossing_free_on_the_realm_it_goes_on_foot(self):
        """The realm's crossings are all under way (#4454): no row was refused,
        so no clock holds the crossing, and the quester still has work."""
        p = questers.plan(self.cat, self.member, questers.Clock(), 0.0, no_boat=True)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 60))
        self.assertIsNone(p.boat)

    def test_once_the_crossing_clock_lapses_the_zone_is_chosen_again(self):
        young = self.plan(crossing_row(BERTH, True, age=2))
        self.assertEqual((young.move.kind, young.move.quest), (classquest.TAKE, 60))
        due = self.plan(crossing_row(BERTH, True, age=classquest.CROSS_RETRY_MINUTES))
        self.assertEqual((due.move.kind, due.move.to_map), (classquest.CROSS, 1))

    def test_a_second_berth_walk_that_gives_up_holds_the_crossing_for_hours(self):
        # 2026-10-18 to 2026-10-20 on the dev realm: three Alliance questers
        # of 15 were sent to the Menethil berth for Durotar every ten minutes
        # for 44 hours, one of them 256 times, and every walk gave up on the
        # ground, because the road there crosses ground far above its level.
        twice = (
            crossing_row(BERTH, True, age=classquest.CROSS_RETRY_MINUTES),
            crossing_row(BERTH, True, age=2 * classquest.CROSS_RETRY_MINUTES + 1),
        )
        crossings = guildjobs.recent_from_rows(twice)
        self.assertTrue(guildjobs.crossing_cooling("Mirra", crossings))
        p = self.plan(*twice)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 60))
        late = (
            crossing_row(BERTH, True, age=classquest.CROSS_GROUND_HOLD_MINUTES - 1),
            crossing_row(BERTH, True, age=classquest.CROSS_GROUND_HOLD_MINUTES + 9),
        )
        self.assertTrue(
            guildjobs.crossing_cooling("Mirra", guildjobs.recent_from_rows(late))
        )

    def test_the_berth_hold_lapses_and_counts_only_that_map(self):
        lapsed = (
            crossing_row(BERTH, True, age=classquest.CROSS_GROUND_HOLD_MINUTES),
            crossing_row(BERTH, True, age=classquest.CROSS_GROUND_HOLD_MINUTES + 10),
        )
        due = self.plan(*lapsed)
        self.assertEqual((due.move.kind, due.move.to_map), (classquest.CROSS, 1))
        other_map = (
            crossing_row(BERTH, True, age=classquest.CROSS_RETRY_MINUTES),
            crossing_row(BERTH, True, age=30, to_map=0),
        )
        self.assertFalse(
            guildjobs.crossing_cooling("Mirra", guildjobs.recent_from_rows(other_map))
        )

    def test_a_crossing_still_under_way_is_waited_on(self):
        p = self.plan(under_way_row(age=5))
        self.assertIsNone(p.move)
        self.assertIn("waits on its last crossing", p.line)
        self.assertEqual(
            questers.failed_crossings(
                "Mirra", guildjobs.recent_from_rows([under_way_row(age=5)])
            ),
            frozenset(),
        )

    def test_a_crossing_refused_for_good_passes_the_zone_over_too(self):
        p = self.plan(crossing_row(NO_TRANSPORT, False, age=60))
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 60))


class Steps(unittest.TestCase):
    def test_a_take_is_a_walk_to_the_giver_and_the_take(self):
        p = questers.plan(world(), mirra(x=0.0), questers.Clock(), 0.0)
        step = questers.step_for(mirra(x=0.0), p.move, 0)
        self.assertTrue(step.walk.command.startswith("walk-to-spawn creature:1001"))
        self.assertEqual([r.command for r in step.rows], ["take quest:1"])
        self.assertEqual(step.rows[0].source, "guildjobs:quester:Mirra")

    def test_a_drop_is_the_abandon_row_alone(self):
        clock = questers.Clock()
        member = mirra(quest_log={1: 3}, quests_done=frozenset({2, 3}))
        last = 0
        for minute in range(0, 125, 5):
            p = questers.plan(world(), member, clock, minute * 60.0, last_quest=last)
            last = p.move.quest
        step = questers.step_for(member, p.move, 0)
        self.assertIsNone(step.walk)
        self.assertEqual([r.command for r in step.rows], ["abandon quest:1"])

    def test_a_hunt_is_the_walk_and_the_hunt_spawn_row_for_its_creature(self):
        member = mirra(x=-400.0, quest_log={1: 3}, quests_done=frozenset({2, 3}))
        cat = world()
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        step = questers.step_for(member, p.move, 0, cat.quest(1))
        self.assertTrue(step.walk.command.startswith("walk-to-spawn creature:2001"))
        self.assertEqual(
            [r.command for r in step.rows], ["hunt-spawn creature:200 count:8 max:480"]
        )

    def test_with_no_hunt_verb_a_far_hunt_is_the_walk_to_the_spawn_alone(self):
        member = mirra(x=-400.0, quest_log={1: 3}, quests_done=frozenset({2, 3}))
        cat = world()
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        step = questers.step_for(member, p.move, 0, cat.quest(1), hunt=False)
        self.assertTrue(step.walk.command.startswith("walk-to-spawn creature:2001"))
        self.assertEqual(step.walk.source, "guildjobs:quester-walk:Mirra")
        self.assertEqual(step.rows, ())
        self.assertEqual(
            (step.action, step.key, step.spot), (questers.ACTION, 1, p.move.spot)
        )

    def test_a_walk_only_hunt_the_quester_stands_at_writes_nothing(self):
        member = mirra(x=150.0, quest_log={1: 3}, quests_done=frozenset({2, 3}))
        cat = world()
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(p.move.kind, classquest.HUNT)
        self.assertIsNone(
            questers.step_for(member, p.move, 0, cat.quest(1), hunt=False)
        )

    def test_zalazane_hunts_only_outstanding_objectives_before_hand_in(self):
        qid = 826
        zalazane = quest(qid, 14, 10, races=HORDE_MASK, kill=3206, count=8)
        zalazane.update(npc2=3207, npc_count2=8, item1=4866, item_count1=1)
        cat = world(
            extra_quests=[zalazane],
            extra_givers=[
                giver(qid, role, 8260, 3188, 0, 0, map_id=1)
                for role in ("start", "end")
            ],
            extra_spawns=[
                spawn(8261, 3205, 10, 0, level=10, map_id=1),
                spawn(8262, 3206, 20, 0, level=9, map_id=1),
                spawn(8263, 3207, 30, 0, level=9, map_id=1),
            ],
            extra_loot=[{"item": 4866, "entry": 3205}],
        )
        member = mirra(race=ORC, level=10, map_id=1, zone_id=14)
        take = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual(
            (take.kind, take.quest, take.spot.entry), (classquest.TAKE, qid, 3188)
        )

        for item, voodoo, hexed, expected in (
            (0, 7, 5, "creature:3205 item:4866 count:1"),
            (1, 7, 5, "creature:3206 count:1"),
            (1, 8, 5, "creature:3207 count:3"),
        ):
            with self.subTest(objectives=(item, voodoo, hexed)):
                member = mirra(
                    race=ORC,
                    level=10,
                    map_id=1,
                    zone_id=14,
                    quest_log={qid: questers.STATUS_INCOMPLETE},
                    quest_progress={qid: item + voodoo + hexed},
                    quest_objectives={qid: {3206: voodoo, 3207: hexed}},
                    quest_item_objectives={qid: {4866: item}},
                )
                move = questers.plan(cat, member, questers.Clock(), 0.0).move
                step = questers.step_for(member, move, 0, cat.quest(qid))
                self.assertEqual(
                    [row.command for row in step.rows],
                    [f"hunt-spawn {expected} max:480"],
                )

        member.quest_progress[qid] = 17
        member.quest_objectives[qid][3207] = 8
        turn_in = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual(
            (turn_in.kind, turn_in.quest, turn_in.spot.entry),
            (classquest.TURN_IN, qid, 3188),
        )


class Broken(unittest.TestCase):
    def _play(self, member, minutes, clock=None, step=5, progress=None, cat=None):
        """Plan every `step` minutes, each pass told the quest its last move
        was for, as the bridge tells it (`_quester_last`)."""
        clock = clock or questers.Clock()
        cat = cat or world()
        p, last, found = None, 0, []
        for minute in range(0, minutes + 1, step):
            if progress:
                member = questers.Member(
                    **{**member.__dict__, "quest_progress": progress(minute)}
                )
            p = questers.plan(cat, member, clock, minute * 60.0, last_quest=last)
            found += [(b.quest, b.reason) for b in p.broken]
            if p.move is not None:
                last = p.move.quest
        self.found = found
        return p, clock

    def test_objectives_still_for_two_hours_of_play_break_the_quest(self):
        # Nothing else in reach to take, so the quester hunts quest 1.
        hunting = mirra(quest_log={1: 3}, quests_done=frozenset({2, 3}))
        p, _ = self._play(hunting, 115)
        self.assertEqual(p.broken, ())
        p, _ = self._play(hunting, 120)
        self.assertEqual(
            [(b.quest, b.reason, b.held) for b in p.broken],
            [(1, questers.STALLED, True)],
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.ABANDON, 1))
        self.assertIn(questers.STALLED, p.move.said)

    def test_a_quest_with_no_required_objectives_explains_why_it_stalls(self):
        row = quest(273, ELWYNN, 15, prev=302, title="Resupplying the Excavation")
        row["npc_count1"] = 0
        cat = world(extra_quests=[row])
        world_quest = cat.quest(273)
        with mock.patch.object(questers, "_ender_missing", return_value=""):
            reason = questers._broken_reason(
                world_quest,
                cat.facts[273],
                questers.STATUS_INCOMPLETE,
                questers.STALL_SECONDS,
                frozenset(),
                {},
            )
        self.assertEqual(reason, questers.NO_OBJECTIVES)

    def test_a_quest_of_required_gameobjects_is_not_called_objective_free(self):
        row = quest(274, ELWYNN, 15, prev=302, title="Witherbark Cages")
        row["npc1"], row["npc_count1"] = -144066, 1
        cat = world(extra_quests=[row])
        world_quest = cat.quest(274)
        self.assertTrue(world_quest.objects)
        # The gameobject's counter is part of what completion asks (#3267).
        self.assertEqual(classhunt.wanted(world_quest), 1)
        with mock.patch.object(questers, "_ender_missing", return_value=""):
            reason = questers._broken_reason(
                world_quest,
                cat.facts[274],
                questers.STATUS_INCOMPLETE,
                questers.STALL_SECONDS,
                frozenset(),
                {},
            )
        self.assertNotEqual(reason, questers.NO_OBJECTIVES)
        self.assertNotIn(
            questers.NO_OBJECTIVES, questers._failed_reason(world_quest, cat.facts[274])
        )

    def test_stone_of_the_tides_empty_world_rows_are_explained_after_a_stall(self):
        quest_id, zone = 578, 33
        # The quest fields mirror the ticket's rows; the giver records below
        # are synthetic so this test isolates the missing objective rows.
        row = quest(
            quest_id,
            zone,
            37,
            min_level=32,
            prev=616,
            title="The Stone of the Tides",
        )
        row["npc_count1"] = 0
        cat = world(
            extra_quests=[row],
            extra_givers=[
                giver(quest_id, "start", 5780, 578, 0, 0),
                giver(quest_id, "end", 5780, 578, 0, 0),
            ],
        )
        member = mirra(
            name="Quester A",
            level=37,
            zone_id=zone,
            quests_done=frozenset({616}),
            quest_log={quest_id: questers.STATUS_INCOMPLETE},
        )

        world_quest = cat.quest(quest_id)
        self.assertEqual((world_quest.kills, world_quest.items), ((), ()))
        p, _clock = self._play(member, 120, cat=cat)

        self.assertEqual(
            [(broken.quest, broken.reason) for broken in p.broken],
            [(quest_id, questers.NO_OBJECTIVES)],
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.ABANDON, quest_id))

    def quest870_world(self, other_quest=None):
        """Quest 870's rows: no objective columns, SpecialFlags 2 and an
        areatrigger_involvedrelation row (trigger 216); creature 3448 both
        gives and takes it, spawned."""
        row = quest(870, BARRENS, 13, min_level=10, title="The Forgotten Pools")
        row.update(special=2, area_trigger=1, npc_count1=0)
        rows = [row] if other_quest is None else [row, other_quest]
        givers = [
            giver(r["id"], role, 3448, 3448, 5, 0, map_id=1, name="Tonga Runetotem")
            for r in rows
            for role in ("start", "end")
        ]
        return questers.catalogue(
            rows,
            givers,
            [spawn(2001, 200, 150, 0, level=13, map_id=1)],
            [],
            [started(r["id"], 3448) for r in rows],
            [ended(r["id"], 3448) for r in rows],
        )

    def test_an_area_trigger_quest_is_skipped_in_favor_of_a_workable_quest(self):
        other = quest(9870, BARRENS, 13, kill=200)
        other.update(special=2, area_trigger=1)
        cat = self.quest870_world(other)
        member = mirra(level=13, race=ORC, zone_id=BARRENS, map_id=1)
        p, _ = self._play(member, 0, cat=cat)

        self.assertEqual([(b.quest, b.held) for b in p.broken], [(870, False)])
        self.assertIn("requires area-trigger credit", p.broken[0].reason)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 9870))

    def test_an_area_trigger_quest_does_not_draw_the_quester_to_its_zone(self):
        member = mirra(level=13, race=ORC, zone_id=14, map_id=1)
        self.assertEqual(questers.next_zone(self.quest870_world(), member), (0, []))

    def test_a_held_area_trigger_quest_breaks_with_the_trigger_reason(self):
        cat = self.quest870_world()
        member = mirra(
            level=13,
            race=ORC,
            zone_id=BARRENS,
            map_id=1,
            quest_log={870: questers.STATUS_INCOMPLETE},
        )
        p, _ = self._play(member, 115, cat=cat)
        self.assertEqual(p.broken, ())
        p, _ = self._play(member, 120, cat=cat)

        self.assertEqual([(b.quest, b.held) for b in p.broken], [(870, True)])
        self.assertIn("requires area-trigger credit", p.broken[0].reason)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.ABANDON, 870))

    def test_a_completed_area_trigger_quest_is_still_turned_in(self):
        member = mirra(
            level=13,
            race=ORC,
            zone_id=BARRENS,
            map_id=1,
            quest_log={870: questers.STATUS_COMPLETE},
        )
        p, _ = self._play(member, 0, cat=self.quest870_world())
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, 870))

    def test_failed_trial_of_the_lake_explains_its_missing_objectives(self):
        # Fixture values are the ticket's world rows; quest() defaults all
        # required objective columns to empty.
        cat = world(
            extra_quests=[
                quest(
                    29,
                    NORTHSHIRE,
                    -1,
                    min_level=16,
                    prev=26,
                    title="Trial of the Lake",
                )
            ],
            extra_givers=[
                giver(29, "start", 1029, 129, 0, 0),
                giver(29, "end", 1029, 129, 0, 0),
            ],
        )
        member = mirra(
            level=16,
            quests_done=frozenset({26}),
            quest_log={29: questers.STATUS_FAILED},
        )

        p = questers.plan(cat, member, questers.Clock(), 0.0)

        self.assertEqual((p.move.kind, p.move.quest), (classquest.ABANDON, 29))
        self.assertEqual(
            [(b.quest, b.reason) for b in p.broken],
            [(29, questers.FAILED + "; " + questers.NO_OBJECTIVES)],
        )
        self.assertEqual(
            questers.LEDGER_STALLED,
            questers.ledger_state("broken", p.broken[0].reason),
        )

    def test_a_stalled_remote_quest_names_its_refused_objective_crossing(self):
        cat = world()
        member = mirra(map_id=1, quest_log={1: 3})
        crossing = crossing_row(NO_TRANSPORT, False, age=5, to_map=0)
        crossings = guildjobs.recent_from_rows([crossing])
        clock = questers.Clock()
        for minute in range(0, 121, 5):
            p = questers.plan(
                cat, member, clock, minute * 60, last_quest=1, crossings=crossings
            )

        self.assertEqual(
            p.broken[0].reason,
            "%s; objective route is blocked: %s" % (questers.STALLED, NO_TRANSPORT),
        )

    def test_dusky_crab_cakes_ledger_explains_the_unsupported_cooking_step(self):
        # The world rows name six Dusky Crab Cakes as a required item. The
        # quester can hunt drops, but has no cooking step to make this item.
        quest = classquest.Quest(
            93,
            "Dusky Crab Cakes",
            0,
            1,
            0,
            0,
            0,
            0,
            0,
            items=((2683, 6),),
        )
        facts = questers.Facts(zone=10, level=20, ender_npcs=True)

        reason = questers._broken_reason(
            quest,
            facts,
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )

        self.assertEqual(
            reason,
            "requires crafted Crab Cakes (item 2683); questers cannot cook",
        )

    def test_seasoned_wolf_kabobs_ledger_explains_the_unsupported_cooking_step(self):
        quest = classquest.Quest(
            90,
            "Seasoned Wolf Kabobs",
            0,
            1,
            0,
            0,
            0,
            0,
            0,
            items=((1017, 10),),
        )
        facts = questers.Facts(zone=DUSKWOOD, level=25, ender_npcs=True)

        reason = questers._broken_reason(
            quest,
            facts,
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )

        self.assertEqual(
            reason,
            "requires crafted Seasoned Wolf Kabobs (item 1017); questers cannot cook",
        )

    def _failed_reason(self, cat, qid):
        return questers._broken_reason(
            cat.quest(qid),
            cat.facts[qid],
            questers.STATUS_FAILED,
            0,
            frozenset(),
            {},
        )

    def test_a_failed_quest_names_its_objective_off_the_quests_map(self):
        # The quest is given on map 0; its boars stand on map 1 only.
        cat = world(
            extra_quests=[quest(258, ELWYNN, 17, min_level=11, kill=1192, count=5)],
            extra_givers=[giver(258, "start", 1258, 140, 0, 0)],
            extra_spawns=[spawn(3001, 1192, 0, 0, map_id=1, name="Boar")],
        )
        self.assertEqual(cat.facts[258].home_map, 0)
        self.assertEqual(
            self._failed_reason(cat, 258),
            questers.FAILED
            + "; its objective creature 1192 has no spawn on the quest's map "
            "(1 on other maps)",
        )

    def test_a_failed_quest_with_its_objective_on_its_map_keeps_the_plain_reason(
        self,
    ):
        cat = world(
            extra_quests=[quest(258, ELWYNN, 17, min_level=11, kill=1192, count=5)],
            extra_givers=[giver(258, "start", 1258, 140, 0, 0)],
            extra_spawns=[spawn(3001, 1192, 0, 0, map_id=0, name="Boar")],
        )
        self.assertEqual(self._failed_reason(cat, 258), questers.FAILED)

    def test_quest_101_carries_no_hard_coded_reason(self):
        """The Totem of Infliction is a plain three-item collect quest in the
        world rows (items 1129, 1130, 2378, no item use), so it is judged like
        any other quest (#1779): a reason claiming an item use it does not
        have told readers a false cause."""

        def totem(quest_id):
            return classquest.Quest(
                quest_id,
                "The Totem of Infliction",
                0,
                1,
                0,
                0,
                0,
                0,
                0,
                uses=(classquest.Use("use-item-on", item=1),),
            )

        facts = questers.Facts(zone=10, level=25, ender_npcs=True)
        for played in (0, questers.STALL_SECONDS):
            reasons = [
                questers._broken_reason(
                    totem(quest_id),
                    facts,
                    questers.STATUS_INCOMPLETE,
                    played,
                    frozenset(),
                    {},
                )
                for quest_id in (101, 90101)
            ]
            self.assertEqual(reasons[0], reasons[1], played)
            self.assertNotIn("item use", reasons[0])

    def test_fargodeep_mine_ledger_explains_unsupported_exploration_credit(self):
        quest = classquest.Quest(62, "The Fargodeep Mine", 0, 1, 0, 0, 0, 0, 0)
        facts = questers.Facts(zone=12, level=7, ender_npcs=True)

        reason = questers._broken_reason(
            quest,
            facts,
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )

        self.assertEqual(
            reason,
            "requires exploring Fargodeep Mine; questers cannot earn exploration credit",
        )

    def test_selling_fish_ledger_explains_unsupported_fishing_step(self):
        # The world rows name ten Spotted Sunfish (item 1467) as a required
        # item. The quester can hunt drops, but has no fishing step to
        # gather this item (fishing pools and fishing loot are not hunt
        # fields).
        quest = classquest.Quest(
            127,
            "Selling Fish",
            0,
            16,
            0,
            0,
            0,
            0,
            0,
            items=((1467, 10),),
            enders=(classquest.Spawn(1127, 315, 0, 0.0, 0.0, name="Dockmaster Baren"),),
        )
        facts = questers.Facts(zone=REDRIDGE, level=21, ender_npcs=True)

        early = questers._broken_reason(
            quest,
            facts,
            questers.STATUS_INCOMPLETE,
            0,
            frozenset(),
            {},
        )
        self.assertEqual(early, "")

        reason = questers._broken_reason(
            quest,
            facts,
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )

        self.assertEqual(
            reason,
            "Selling Fish (quest 127) requires fishing; questers cannot fish",
        )

    def test_quest_127_selling_fish_has_specific_stall_reason(self):
        # Quest 127 "Selling Fish" in Redridge Mountains (level 21) requires
        # collecting 10 Spotted Sunfish (item 1467). With no huntable field
        # for fishing, the quest stalls; the stall carries a specific reason.
        fish = quest(127, REDRIDGE, 21, title="Selling Fish")
        fish["item1"] = 1467
        fish["item_count1"] = 10
        cat = world(
            extra_quests=[fish],
            extra_givers=[
                giver(127, "start", 1127, 315, 0, 0),
                giver(127, "end", 1127, 315, 0, 0),
            ],
        )
        member = mirra(
            level=21,
            zone_id=REDRIDGE,
            quest_log={127: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({30, 31}),
            quest_progress={127: 0},
            quest_objectives={127: {}},
        )
        clock = questers.Clock()
        p = questers.plan(cat, member, clock, 0.0)
        self.assertEqual(p.broken, ())
        for i in range(1, 13):
            p = questers.plan(cat, member, clock, 600.0 * i)
        self.assertEqual(len(p.broken), 1)
        self.assertEqual(p.broken[0].quest, 127)
        self.assertNotEqual(p.broken[0].reason, questers.STALLED_UNSOURCED)
        self.assertIn("Selling Fish", p.broken[0].reason)

    def test_objectives_that_move_never_stall(self):
        p, _ = self._play(
            mirra(quest_log={1: 3}), 240, progress=lambda minute: {1: minute // 60}
        )
        self.assertEqual(p.broken, ())

    def test_counters_at_the_required_total_are_handed_in_even_if_status_lags(self):
        # LOG_SQL sums the objective counters. The core can leave status at
        # incomplete after those counters reach the quest's required total.
        cat = world(
            extra_quests=[
                quest(20, REDRIDGE, 18, kill=200, count=8, title="Blackrock Menace")
            ]
        )
        member = mirra(
            name="Quester",
            level=21,
            zone_id=REDRIDGE,
            x=150.0,
            quest_log={20: questers.STATUS_INCOMPLETE},
            quest_progress={20: 8},
        )
        clock = questers.Clock()
        questers.plan(cat, member, clock, 0.0)
        p = questers.plan(cat, member, clock, 2 * 60 * 60)
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, 20))

    def test_time_offline_is_not_play(self):
        clock = questers.Clock()
        self._play(mirra(quest_log={1: 3}), 60, clock)
        p = questers.plan(
            world(), mirra(quest_log={1: 3}, online=False), clock, 5 * 3600.0
        )
        self.assertEqual(p.broken, ())
        self.assertLess(clock.played("Mirra", 1), questers.STALL_SECONDS)

    def test_a_quest_waiting_its_turn_does_not_stall(self):
        # Mirra holds two quests of Northshire and hunts the nearer one
        # (quest 1, wolves at 150 yards). Quest 2 waits its turn: two hours
        # of hunting quest 1 are not two hours of quest 2 standing still, so
        # quest 2 is never found broken and never filed (2026-11-02: a dozen
        # quests a quester had not yet gone after were filed as stalled).
        self._play(mirra(quest_log={1: 3, 2: 3}, quests_done=frozenset({3})), 130)
        self.assertIn((1, questers.STALLED), self.found)
        self.assertNotIn(2, [q for q, _reason in self.found])

    def test_a_quest_it_cannot_hunt_still_stalls_while_it_hunts_another(self):
        # Quest 8 asks for a creature no spawn is of: nothing works it, so its
        # clock runs while the quester hunts quest 1, and it is still broken.
        cat = world(
            extra_quests=[quest(8, NORTHSHIRE, 2, kill=299, title="Nobody")],
            extra_givers=[
                giver(8, "start", 1001, 100, 0, 0),
                giver(8, "end", 1001, 100, 0, 0),
            ],
        )
        member = mirra(quest_log={1: 3, 8: 3}, quests_done=frozenset({2, 3}))
        self._play(member, 125, cat=cat)
        self.assertIn((8, questers.STALLED_UNSOURCED), self.found)

    def test_item_objective_without_huntable_source_explains_vendor_limit(self):
        item_quest = quest(8, NORTHSHIRE, 2, title="An Item Errand")
        item_quest.update(item1=1262, item_count1=1)
        cat = world(
            extra_quests=[item_quest],
            extra_givers=[
                giver(8, "start", 1008, 108, 0, 0),
                giver(8, "end", 1008, 108, 0, 0),
            ],
        )

        self._play(mirra(quest_log={8: questers.STATUS_INCOMPLETE}), 125, cat=cat)

        reason = next(reason for qid, reason in self.found if qid == 8)
        self.assertIn("questers cannot buy items from vendors", reason)

    def test_coolant_heads_prevail_stall_names_its_unsourced_item(self):
        # Ticket 3561's stored quest fields: Badlands, QuestLevel 37,
        # MinLevel 35 and RequiredItemId1 3829 x1. The helper-built fixture
        # has no drop, chest, provided-item or use rows for item 3829. The
        # synthetic giver rows only put this quest in the catalogue.
        coolant_heads = quest(
            713,
            BADLANDS,
            37,
            min_level=35,
            title="Coolant Heads Prevail",
        )
        coolant_heads.update(item1=3829, item_count1=1)
        cat = world(
            extra_quests=[coolant_heads],
            extra_givers=[
                giver(713, "start", 1713, 1713, 0, 0),
                giver(713, "end", 1713, 1713, 0, 0),
            ],
        )
        holder = mirra(
            level=37,
            zone_id=BADLANDS,
            quest_log={713: questers.STATUS_INCOMPLETE},
            quest_item_objectives={713: {3829: 0}},
            quests_done=frozenset({1, 2, 3, 4, 5, 6, 7, 20, 21, 30, 31}),
        )

        self.assertEqual(cat.quest(713).items, ((3829, 1),))
        self.assertEqual(classquest.unsourced_items(cat.quest(713)), ((3829, 1),))
        self._play(holder, 120, cat=cat)

        reason = next(reason for qid, reason in self.found if qid == 713)
        self.assertEqual(
            reason,
            "its objectives did not move for 2 hours of play, requires item 3829, "
            "which no creature drops, no chest holds and no quest hands over; "
            "questers cannot buy items from vendors",
        )

    def test_defias_brotherhood_names_the_missing_wileys_note_source(self):
        defias = quest(
            132,
            WESTFALL,
            18,
            min_level=14,
            prev=65,
            title="The Defias Brotherhood",
        )
        defias.update(item1=1327, item_count1=1)
        cat = world(
            extra_quests=[defias],
            extra_givers=[
                giver(132, "start", 1132, 132, 0, 0),
                giver(132, "end", 1132, 132, 0, 0),
            ],
        )
        member = mirra(
            level=18,
            zone_id=WESTFALL,
            quest_log={132: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({20, 21, 65}),
            quest_progress={132: 0},
            quest_objectives={132: {1327: 0}},
        )

        p, _ = self._play(member, 120, cat=cat)

        self.assertEqual(len(p.broken), 1)
        self.assertEqual(p.broken[0].quest, 132)
        self.assertIn("Wiley's Note", p.broken[0].reason)
        self.assertIn("no spawned creature drops", p.broken[0].reason)

    def test_ghost_hair_thread_names_the_missing_spectral_comb_source(self):
        thread = quest(
            149,
            DUSKWOOD,
            24,
            min_level=20,
            prev=148,
            title="Ghost Hair Thread",
        )
        thread.update(item1=1453, item_count1=1)
        cat = world(
            extra_quests=[thread],
            extra_givers=[
                giver(149, "start", 1149, 149, 0, 0),
                giver(149, "end", 1149, 149, 0, 0),
            ],
        )
        member = mirra(
            level=24,
            zone_id=DUSKWOOD,
            quest_log={149: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({20, 21, 148}),
            quest_progress={149: 0},
            quest_objectives={149: {1453: 0}},
        )

        p, _ = self._play(member, 120, cat=cat)

        self.assertEqual(len(p.broken), 1)
        self.assertEqual(p.broken[0].quest, 149)
        self.assertIn("Spectral Comb", p.broken[0].reason)
        self.assertIn("no spawned creature drops", p.broken[0].reason)

    def test_ghost_hair_thread_ledger_explains_missing_spectral_comb_source(self):
        thread = classquest.Quest(
            149,
            "Ghost Hair Thread",
            0,
            24,
            0,
            0,
            0,
            0,
            0,
            items=((1453, 1),),
            enders=(classquest.Spawn(1149, 264, 0, 0.0, 0.0, name="Madame Eva"),),
        )
        facts = questers.Facts(zone=DUSKWOOD, level=24, ender_npcs=True)

        early = questers._broken_reason(
            thread,
            facts,
            questers.STATUS_INCOMPLETE,
            0,
            frozenset(),
            {},
        )
        self.assertEqual(early, "")

        reason = questers._broken_reason(
            thread,
            facts,
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )

        self.assertEqual(
            reason,
            "Ghost Hair Thread (quest 149) requires Spectral Comb (item 1453), "
            "which no spawned creature drops",
        )

    def test_heart_of_mokk_ledger_names_the_summoned_source(self):
        fever = classquest.Quest(
            348,
            "Stranglethorn Fever",
            0,
            45,
            0,
            0,
            0,
            0,
            0,
            items=((2797, 1),),
            enders=(classquest.Spawn(1449, 33, 0, 0.0, 0.0, name="Unbagwa"),),
        )
        facts = questers.Facts(zone=33, level=45, ender_npcs=True)

        early = questers._broken_reason(
            fever, facts, questers.STATUS_INCOMPLETE, 0, frozenset(), {}
        )
        self.assertEqual(early, "")

        reason = questers._broken_reason(
            fever,
            facts,
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )

        self.assertIn("Heart of Mokk (item 2797)", reason)
        self.assertIn("quest 349 is turned in", reason)

    def test_green_hills_ledger_names_the_chapter_quests(self):
        hills = classquest.Quest(
            338,
            "The Green Hills of Stranglethorn",
            0,
            40,
            0,
            0,
            0,
            0,
            0,
            items=((2756, 1), (2757, 1), (2758, 1), (2759, 1)),
            enders=(classquest.Spawn(1449, 33, 0, 0.0, 0.0, name="Unbagwa"),),
        )
        facts = questers.Facts(zone=33, level=40, ender_npcs=True)

        early = questers._broken_reason(
            hills, facts, questers.STATUS_INCOMPLETE, 0, frozenset(), {}
        )
        self.assertEqual(early, "")

        reason = questers._broken_reason(
            hills,
            facts,
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )

        self.assertIn("quests 339 to 342", reason)
        self.assertNotEqual(reason, questers.STALLED_UNSOURCED)

    def test_flagon_of_mead_ledger_names_the_vendor_source(self):
        fleet = classquest.Quest(
            288,
            "The Third Fleet",
            0,
            27,
            0,
            0,
            0,
            0,
            0,
            items=((2594, 1),),
            enders=(classquest.Spawn(2000, 11, 0, 0.0, 0.0, name="Ender"),),
        )
        facts = questers.Facts(zone=11, level=27, ender_npcs=True)

        early = questers._broken_reason(
            fleet, facts, questers.STATUS_INCOMPLETE, 0, frozenset(), {}
        )
        self.assertEqual(early, "")

        reason = questers._broken_reason(
            fleet,
            facts,
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )

        self.assertIn("Flagon of Mead (item 2594)", reason)
        self.assertIn("Malgin Barleybrew", reason)
        self.assertIn("cannot buy", reason)

    def test_an_unsourced_item_quest_names_no_invented_cause(self):
        # Quest 64 once carried a hard-coded reason that no creature drops its
        # item. The world rows say a wardrobe holds it (test_questers_chests),
        # so with no source read at all the catalogue supports only the
        # item's unsourced reason, which names no quest.
        heirloom = quest(64, WESTFALL, 12, title="The Forgotten Heirloom")
        heirloom.update(item1=841, item_count1=1)
        cat = world(
            extra_quests=[heirloom],
            extra_givers=[
                giver(64, "start", 1064, 164, 0, 0),
                giver(64, "end", 1064, 164, 0, 0),
            ],
        )
        member = mirra(
            level=12,
            zone_id=WESTFALL,
            quest_log={64: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({20, 21}),
            quest_progress={64: 0},
        )
        clock = questers.Clock()
        p = questers.plan(cat, member, clock, 0.0)
        self.assertEqual(p.broken, ())
        for i in range(1, 13):
            p = questers.plan(cat, member, clock, 600.0 * i)
        self.assertEqual([b.quest for b in p.broken], [64])
        expected = questledger.format_reason(
            questledger.BrokenKind.STALLED_UNSOURCED_ITEM, 841
        )
        self.assertEqual(p.broken[0].reason, expected)

    def test_quest_91_solomons_law_stall_names_no_invented_cause(self):
        # Quest 91 (Solomon's Law) once carried a hard-coded reason that the
        # world database contradicts: it needs item 1075, which creatures 433,
        # 434, 568 and 947 drop, all spawned in the world. With no field for its
        # objective in this fixture, the generic unsourced stall is the only
        # reason the catalogue supports.
        solomons = quest(91, REDRIDGE, 23, kill=444, count=10, title="Solomon's Law")
        cat = world(
            extra_quests=[solomons],
            extra_givers=[
                giver(91, "start", 1091, 191, 0, 0),
                giver(91, "end", 1091, 191, 0, 0),
            ],
            # No spawns of creature 444 -> no fields for this quest
        )
        member = mirra(
            level=23,
            zone_id=REDRIDGE,
            quest_log={91: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({30, 31}),
            quest_progress={91: 0},
            quest_objectives={91: {444: 0}},
        )
        clock = questers.Clock()
        # First pass - quest is not yet stalled
        p = questers.plan(cat, member, clock, 0.0)
        self.assertEqual(p.broken, ())
        # Advance clock in PLAY_GAP_SECONDS increments until stall
        # Each call advances at most PLAY_GAP_SECONDS (10 min = 600 sec)
        # Need STALL_SECONDS (2 hours = 7200 sec) / 600 = 12 calls
        for i in range(1, 13):
            p = questers.plan(cat, member, clock, 600.0 * i)
        # After 2 hours of play the quest stalls
        self.assertEqual(len(p.broken), 1)
        self.assertEqual(p.broken[0].quest, 91)
        # The reason is the one the catalogue proves, never a per-quest claim.
        self.assertEqual(questers.STALLED_UNSOURCED, p.broken[0].reason)

    def test_quest_124_a_baying_of_gnolls_stall_names_no_invented_cause(self):
        # Quest 124 (A Baying of Gnolls) once carried a hard-coded reason that
        # the world database contradicts: it needs creatures 426 and 430, which
        # have 16 and 28 spawns. With no field for its objective in this
        # fixture, the generic unsourced stall is the only reason the catalogue
        # supports.
        baying = quest(
            124, REDRIDGE, 20, kill=444, count=15, title="A Baying of Gnolls"
        )
        baying["npc2"] = 445
        baying["npc_count2"] = 15
        cat = world(
            extra_quests=[baying],
            extra_givers=[
                giver(124, "start", 1124, 191, 0, 0),
                giver(124, "end", 1124, 191, 0, 0),
            ],
            # No spawns of creatures 444, 445 -> no fields for this quest
        )
        member = mirra(
            level=20,
            zone_id=REDRIDGE,
            quest_log={124: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({30, 31}),
            quest_progress={124: 0},
            quest_objectives={124: {444: 0, 445: 0}},
        )
        clock = questers.Clock()
        # First pass - quest is not yet stalled
        p = questers.plan(cat, member, clock, 0.0)
        self.assertEqual(p.broken, ())
        # Advance clock in PLAY_GAP_SECONDS increments until stall
        # Each call advances at most PLAY_GAP_SECONDS (10 min = 600 sec)
        # Need STALL_SECONDS (2 hours = 7200 sec) / 600 = 12 calls
        for i in range(1, 13):
            p = questers.plan(cat, member, clock, 600.0 * i)
        # After 2 hours of play the quest stalls
        self.assertEqual(len(p.broken), 1)
        self.assertEqual(p.broken[0].quest, 124)
        # The reason is the one the catalogue proves, never a per-quest claim.
        self.assertEqual(questers.STALLED_UNSOURCED, p.broken[0].reason)

    def test_quest_125_the_lost_tools_stall_names_no_invented_cause(self):
        # Quest 125 (The Lost Tools) once carried a hard-coded reason that the
        # world database contradicts: it needs item 1309, which only gameobject
        # loot 1683 holds, not a creature. With no field for its objective in
        # this fixture, the generic unsourced stall is the only reason the
        # catalogue supports.
        lost_tools = quest(
            125, REDRIDGE, 16, kill=99999, count=6, title="The Lost Tools"
        )
        cat = world(
            extra_quests=[lost_tools],
            extra_givers=[
                giver(125, "start", 1125, 1125, 0, 0),
                giver(125, "end", 1125, 1125, 0, 0),
            ],
            # No spawns of creature 99999 -> no fields for this quest
        )
        member = mirra(
            level=16,
            zone_id=REDRIDGE,
            quest_log={125: questers.STATUS_INCOMPLETE},
            quests_done=frozenset(),
            quest_progress={125: 0},
            quest_objectives={125: {99999: 0}},
        )
        clock = questers.Clock()
        # First pass - quest is not yet stalled
        p = questers.plan(cat, member, clock, 0.0)
        self.assertEqual(p.broken, ())
        # Advance clock in PLAY_GAP_SECONDS increments until stall
        # Each call advances at most PLAY_GAP_SECONDS (10 min = 600 sec)
        # Need STALL_SECONDS (2 hours = 7200 sec) / 600 = 12 calls
        for i in range(1, 13):
            p = questers.plan(cat, member, clock, 600.0 * i)
        # After 2 hours of play the quest stalls
        self.assertEqual(len(p.broken), 1)
        self.assertEqual(p.broken[0].quest, 125)
        # The reason is the one the catalogue proves, never a per-quest claim.
        self.assertEqual(questers.STALLED_UNSOURCED, p.broken[0].reason)

    def test_quest_128_blackrock_bounty_stall_names_no_invented_cause(self):
        # Quest 128 (Blackrock Bounty) once carried a hard-coded reason that
        # the world database contradicts: it needs 15 kills of creature 435
        # (Blackrock Champion), which has 24 spawns in Redridge Mountains. With
        # no field for its objective in this fixture, the generic unsourced
        # stall is the only reason the catalogue supports.
        blackrock = quest(
            128, REDRIDGE, 25, kill=500, count=8, title="Blackrock Bounty"
        )
        cat = world(
            extra_quests=[blackrock],
            extra_givers=[
                giver(128, "start", 1128, 128, 0, 0),
                giver(128, "end", 1128, 128, 0, 0),
            ],
            # No spawns of creature 500 -> no fields for this quest
        )
        member = mirra(
            level=25,
            zone_id=REDRIDGE,
            quest_log={128: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({30, 31}),
            quest_progress={128: 0},
            quest_objectives={128: {500: 0}},
        )
        clock = questers.Clock()
        # First pass - quest is not yet stalled
        p = questers.plan(cat, member, clock, 0.0)
        self.assertEqual(p.broken, ())
        # Advance clock in PLAY_GAP_SECONDS increments until stall
        # Each call advances at most PLAY_GAP_SECONDS (10 min = 600 sec)
        # Need STALL_SECONDS (2 hours = 7200 sec) / 600 = 12 calls
        for i in range(1, 13):
            p = questers.plan(cat, member, clock, 600.0 * i)
        # After 2 hours of play the quest stalls
        self.assertEqual(len(p.broken), 1)
        self.assertEqual(p.broken[0].quest, 128)
        # The reason is the one the catalogue proves, never a per-quest claim.
        self.assertEqual(questers.STALLED_UNSOURCED, p.broken[0].reason)

    def test_quest_122_underbelly_scales_has_specific_stall_reason(self):
        # Quest 122 "Underbelly Scales" in Redridge Mountains (level 18) requires
        # collecting 5 Underbelly Scales (item 1283) from Black Dragonspawn (414).
        # If there are no spawns of creature 414 in Redridge, the quest has items
        # but no fields -> STALLED_UNSOURCED. We add a specific reason explaining why.
        underbelly = quest(
            122, REDRIDGE, 18, kill=414, count=5, title="Underbelly Scales"
        )
        underbelly["item1"] = 1283
        underbelly["item_count1"] = 5
        cat = world(
            extra_quests=[underbelly],
            extra_givers=[
                giver(122, "start", 1122, 415, 0, 0),  # Wiley the Black
                giver(122, "end", 1122, 415, 0, 0),
            ],
            # No spawns of creature 414 -> no fields for this quest
        )
        member = mirra(
            level=18,
            zone_id=REDRIDGE,
            quest_log={122: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({30, 31}),
            quest_progress={122: 0},
            quest_objectives={122: {414: 0}},
        )
        clock = questers.Clock()
        # First pass - quest is not yet stalled
        p = questers.plan(cat, member, clock, 0.0)
        self.assertEqual(p.broken, ())
        # Advance clock in PLAY_GAP_SECONDS increments until stall
        # Each call advances at most PLAY_GAP_SECONDS (10 min = 600 sec)
        # Need STALL_SECONDS (2 hours = 7200 sec) / 600 = 12 calls
        for i in range(1, 13):
            p = questers.plan(cat, member, clock, 600.0 * i)
        # After 2 hours of play - quest should be stalled with specific reason
        self.assertEqual(len(p.broken), 1)
        self.assertEqual(p.broken[0].quest, 122)
        # Should have a specific reason, not just STALLED_UNSOURCED
        self.assertNotEqual(p.broken[0].reason, questers.STALLED_UNSOURCED)
        self.assertIn("Underbelly Scales", p.broken[0].reason)

    def test_a_quest_of_another_zone_it_is_not_working_does_not_stall(self):
        p, _ = self._play(mirra(quest_log={20: 3}), 240)
        self.assertEqual(p.broken, ())

    def test_the_clock_survives_a_restart(self):
        clock = questers.Clock()
        self._play(mirra(quest_log={1: 3}), 60, clock)
        again = questers.Clock()
        again.load(clock.dump())
        self.assertEqual(again.played("Mirra", 1), clock.played("Mirra", 1))

    def test_a_turn_in_npc_not_in_the_world_breaks_the_quest_at_once(self):
        cat = world(drop={1003})  # Goldshire's marshal is not spawned
        p = questers.plan(cat, mirra(quest_log={3: 3}), questers.Clock(), 0.0)
        self.assertEqual(
            [(b.quest, b.reason) for b in p.broken], [(3, questers.ENDER_MISSING)]
        )
        self.assertEqual(p.move.kind, classquest.ABANDON)

    def test_a_complete_quest_with_no_turn_in_npc_is_recorded_not_abandoned(self):
        # The module refuses to abandon a complete quest ("it is complete;
        # hand it in"), so the bridge never asks (#1085): the quest is
        # recorded broken with its reason and the quester moves on.
        cat = world(drop={1003})
        p = questers.plan(cat, mirra(quest_log={3: 1}), questers.Clock(), 0.0)
        self.assertEqual(
            [(b.quest, b.reason) for b in p.broken], [(3, questers.ENDER_MISSING)]
        )
        self.assertNotEqual(p.move.kind, classquest.ABANDON)

    def test_a_quest_giver_not_in_the_world_is_recorded_and_not_taken(self):
        cat = world(drop={1002})
        p = questers.plan(cat, mirra(x=60.0), questers.Clock(), 0.0)
        self.assertIn(
            (2, questers.GIVER_MISSING, False),
            [(b.quest, b.reason, b.held) for b in p.broken],
        )
        self.assertNotEqual(p.move.quest, 2)

    def test_further_concerns_is_recorded_as_an_unsupported_speak_objective(self):
        q = quest(35, ELWYNN, 10, title="Further Concerns")
        q["npc1"] = 261
        q["npc_count1"] = 1
        cat = world(
            extra_quests=[q],
            extra_givers=[
                giver(35, "start", 1035, 240, 100.0, 0.0),
                giver(35, "end", 1035, 240, 100.0, 0.0),
            ],
            extra_spawns=[spawn(2035, 261, 200.0, 0.0, level=20)],
        )
        held = questers.plan(
            cat, mirra(level=10, quest_log={35: 3}), questers.Clock(), 0.0
        )
        self.assertEqual(
            [(b.quest, b.reason) for b in held.broken],
            [(35, questers.UNSUPPORTED_OBJECTIVE)],
        )
        available = questers.plan(cat, mirra(level=10), questers.Clock(), 0.0)
        self.assertNotEqual(available.move.quest, 35)
        self.assertIn(
            (35, questers.UNSUPPORTED_OBJECTIVE, False),
            [(b.quest, b.reason, b.held) for b in available.broken],
        )

    def test_report_to_gryans_stoutmantle_is_recorded_as_unsupported(self):
        q = quest(109, ELWYNN, 10, title="Report to Gryan Stoutmantle")
        q["npc1"] = 234
        q["npc_count1"] = 1
        cat = world(
            extra_quests=[q],
            extra_givers=[
                giver(109, "start", 1109, 197, 100.0, 0.0),
                giver(109, "end", 1109, 234, 200.0, 0.0),
            ],
            extra_spawns=[spawn(2109, 234, 200.0, 0.0, name="Gryan")],
        )
        held = questers.plan(
            cat, mirra(level=10, quest_log={109: 3}), questers.Clock(), 0.0
        )
        self.assertEqual(
            [(b.quest, b.reason) for b in held.broken],
            [(109, questers.UNSUPPORTED_OBJECTIVE)],
        )
        available = questers.plan(cat, mirra(level=10, x=5000.0), questers.Clock(), 0.0)
        self.assertIn(
            (109, questers.UNSUPPORTED_OBJECTIVE, False),
            [(b.quest, b.reason, b.held) for b in available.broken],
        )

    def test_a_quest_an_item_also_starts_is_not_missing_its_giver(self):
        cat = world(
            drop={1002}, extra_starts=[{"quest": 2, "kind": "item", "entry": 9}]
        )
        p = questers.plan(cat, mirra(x=60.0), questers.Clock(), 0.0)
        self.assertEqual(p.broken, ())

    def test_every_objective_spawn_gone_names_the_creature_never_found(self):
        tried = [
            questers.Attempt(
                "Mirra",
                "walk-to-spawn creature:2001",
                "error",
                reason=questers.GONE,
                spawn=2001,
            )
        ]
        p = questers.plan(
            world(), mirra(quest_log={1: 3}), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual(
            [(b.quest, b.reason) for b in p.broken], [(1, questers.SOURCE_MISSING)]
        )

    def test_unwelcome_guest_carries_no_hard_coded_reason(self):
        """Quest 34 asks for item 3631, which Bellygrub (one spawn) drops, so
        a hard-coded "no objective spawn to hunt" was false (#1731); a stall
        is judged like any other quest's."""
        q = quest(34, REDRIDGE, 24, kill=345, title="An Unwelcome Guest")
        cat = world(
            extra_quests=[q],
            extra_givers=[
                giver(34, "start", 1034, 345, 0.0, 0.0),
                giver(34, "end", 1034, 999, 0.0, 0.0),
            ],
            extra_spawns=[spawn(2034, 999, 0.0, 0.0)],
        )
        broken = questers._broken_reason(
            cat.quest(34),
            cat.facts[34],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )

        self.assertEqual(broken, questers.STALLED_UNSOURCED)

    def test_a_way_the_world_refused_is_left_for_now_and_breaks_nothing(self):
        tried = [
            questers.Attempt(
                "Mirra",
                "walk-to-spawn creature:1001",
                "error",
                reason="the first step toward the creature goes over a drop",
                spawn=1001,
                age_minutes=10,
            )
        ]
        p = questers.plan(world(), mirra(x=0.0), questers.Clock(), 0.0, tried=tried)
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 2))
        later = [questers.Attempt(**{**tried[0].__dict__, "age_minutes": 200})]
        p = questers.plan(world(), mirra(x=0.0), questers.Clock(), 0.0, tried=later)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 1))

    def test_already_in_the_quest_log_is_not_a_broken_take(self):
        tried = [
            questers.Attempt(
                "Mirra",
                "take quest:1",
                "error",
                reason="already in the quest log",
            )
            for _ in range(3)
        ]
        p = questers.plan(world(), mirra(x=0.0), questers.Clock(), 0.0, tried=tried)
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 1))

    def test_live_status_from_duplicate_take_overrides_saved_quest_log(self):
        member = mirra(quest_log={1: questers.STATUS_INCOMPLETE})
        tried = [
            questers.Attempt(
                "Mirra",
                "take quest:1",
                "error",
                reason=questledger.ALREADY_IN_LOG,
                age_minutes=1,
                live_quest_status=questers.STATUS_COMPLETE,
            )
        ]

        settled = questers.settled(member, tried)

        self.assertEqual(settled.quest_log[1], questers.STATUS_COMPLETE)

    def test_a_hand_in_refused_three_times_is_broken_with_the_worlds_words(self):
        tried = [
            questers.Attempt(
                "Mirra",
                "turnin quest:1",
                "error",
                reason="quest is not complete",
                age_minutes=m,
            )
            for m in (30, 20, 10)
        ]
        p = questers.plan(
            world(), mirra(quest_log={1: 1}), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual(
            [b.reason for b in p.broken],
            [questers.REFUSED_TURN_IN + ": quest is not complete"],
        )

    def test_a_complete_quest_is_handed_in_not_stalled(self):
        # A complete quest's objectives cannot move; stillness is not a stall
        # (#1085): it is due a turn-in, never an abandon.
        p, _ = self._play(mirra(quest_log={1: 1}), 240)
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, 1))

    def test_owned_unique_reward_holds_turn_in_without_marking_quest_broken(self):
        # Quest 5401's fixed reward is item 12846, which the world limits to
        # one copy. A previously refused hand-in must not become a bad quest.
        cat = questers.catalogue(
            [quest(5401, ELWYNN, 57, title="Argent Dawn Commission")],
            [
                giver(5401, "start", 1001, 100, 0, 0),
                giver(5401, "end", 1001, 100, 0, 0),
            ],
            [],
            [],
            [started(5401, 100)],
            [ended(5401, 100)],
        )
        member = mirra(
            level=57,
            quest_log={5401: questers.STATUS_COMPLETE},
            owned_unique_rewards={5401: 12846},
        )
        refused = [
            questers.Attempt(
                "Mirra",
                "turnin quest:5401",
                "error",
                reason=questers.REWARD_REFUSAL,
                age_minutes=minute,
            )
            for minute in (30, 20, 10)
        ]
        held = questers.plan(cat, member, questers.Clock(), 0.0, tried=refused)
        self.assertEqual(held.broken, ())
        self.assertIsNone(held.move)
        self.assertIn("quest 5401 (item 12846)", held.line)
        self.assertIn("unique reward already owned", held.line)

        freed = mirra(level=57, quest_log={5401: questers.STATUS_COMPLETE})
        due = questers.plan(cat, freed, questers.Clock(), 0.0)
        self.assertEqual((due.move.kind, due.move.quest), (classquest.TURN_IN, 5401))

    def test_owned_unique_reward_hides_refusal_for_no_objective_active_quest(self):
        cat = questers.catalogue(
            [quest(5401, ELWYNN, 57, title="Argent Dawn Commission")],
            [
                giver(5401, "start", 1001, 100, 0, 0),
                giver(5401, "end", 1001, 100, 0, 0),
            ],
            [],
            [],
            [started(5401, 100)],
            [ended(5401, 100)],
        )
        member = mirra(
            level=57,
            quest_log={5401: questers.STATUS_INCOMPLETE},
            owned_unique_rewards={5401: 12846},
        )
        refused = [
            questers.Attempt(
                "Mirra",
                "turnin quest:5401",
                "error",
                reason=questers.REWARD_REFUSAL,
                age_minutes=minute,
            )
            for minute in (30, 20, 10)
        ]
        held = questers.plan(cat, member, questers.Clock(), 0.0, tried=refused)
        self.assertEqual(held.broken, ())
        self.assertIsNone(held.move)
        self.assertIn("quest 5401 (item 12846)", held.line)

    def test_an_abandon_the_world_refused_as_complete_hands_the_quest_in(self):
        # The module refused the drop with its complete words (#1085): the
        # quest goes to turn-in at once, even while its log row still says
        # incomplete, and is never abandoned again.
        tried = [
            questers.Attempt(
                "Mirra",
                "abandon quest:1",
                "error",
                reason="it is complete; hand it in",
                age_minutes=5,
            )
        ]
        p = questers.plan(
            world(),
            mirra(quest_log={1: questers.STATUS_INCOMPLETE}),
            questers.Clock(),
            0.0,
            tried=tried,
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, 1))

    def test_a_complete_quest_the_ledger_holds_broken_is_handed_in_not_dropped(self):
        # Live, 2026-10-19 23:29Z: Bromli's Bitter Rivals (310) was in the
        # ledger as broken from before #1085, complete in the log, and the
        # day-old abandon refusal had aged out of the rows the pass reads, so
        # the bridge sent `abandon quest:310` again and the module refused it
        # as complete. A complete quest is never dropped: it is handed in.
        p = questers.plan(
            world(),
            mirra(quest_log={1: questers.STATUS_COMPLETE}),
            questers.Clock(),
            0.0,
            broken=frozenset({1}),
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, 1))

    def test_a_complete_quest_whose_hand_in_keeps_failing_is_not_abandoned(self):
        # Live, 2026-10-19 23:22Z: Kellan's The Killing Fields (9) was complete,
        # its hand-in refused three times ("no taker of that quest in reach"),
        # and the bridge sent `abandon quest:9`, which the module refused as
        # complete. The quest is recorded broken with the world's words, it is
        # not dropped, and the quester gets on with the rest of its zone.
        tried = [
            questers.Attempt(
                "Mirra",
                "turnin quest:1",
                "error",
                reason="no taker of that quest in reach",
                age_minutes=m,
            )
            for m in (30, 20, 10)
        ]
        p = questers.plan(
            world(),
            mirra(quest_log={1: questers.STATUS_COMPLETE}),
            questers.Clock(),
            0.0,
            tried=tried,
        )
        self.assertEqual(
            [b.reason for b in p.broken],
            [questers.REFUSED_TURN_IN + ": no taker of that quest in reach"],
        )
        self.assertIsNotNone(p.move)
        self.assertNotEqual(p.move.kind, classquest.ABANDON)
        self.assertNotEqual(p.move.quest, 1)

    @staticmethod
    def _refused_hand_ins(ages, words="no taker of that quest in reach"):
        """Refused `turnin quest:1` rows at these ages, and the abandon the
        module refused as complete five minutes after the first three."""
        rows = [
            questers.Attempt(
                "Mirra", "turnin quest:1", "error", reason=words, age_minutes=m
            )
            for m in ages
        ]
        rows.append(
            questers.Attempt(
                "Mirra",
                "abandon quest:1",
                "error",
                reason=questers.COMPLETE_HAND_IN,
                age_minutes=max(ages[2] - 5, 0),
            )
        )
        return rows

    def _move_with(self, tried):
        p = questers.plan(
            world(),
            mirra(quest_log={1: questers.STATUS_COMPLETE}),
            questers.Clock(),
            0.0,
            tried=tried,
        )
        return (p.move.kind, p.move.quest) if p.move is not None else None

    def test_a_refused_hand_in_the_module_calls_complete_is_held_not_looped(self):
        # Live, 2026-10-18 to 2026-10-20: Kellan's The Killing Fields (9) had
        # its hand-in refused three times ("no taker of that quest in reach"),
        # its abandon refused as complete, and then the quester walked to the
        # ender and handed it in again every two minutes for 42 hours (216
        # refusals; Pindle's Return to Bellowfiz 511). The hand-in the world
        # keeps refusing is held for TURN_IN_RETRY_MINUTES after the last
        # refusal; the quester gets on with the rest of its zone meanwhile.
        hold = questers.TURN_IN_RETRY_MINUTES
        for shift in (0, 60, hold - 11):
            move = self._move_with(
                self._refused_hand_ins((30 + shift, 20 + shift, 10 + shift))
            )
            self.assertIsNotNone(move, shift)
            self.assertIn(
                move[0], (classquest.TAKE, classquest.HUNT, classquest.CROSS), shift
            )
            self.assertNotEqual(move[1], 1, shift)
        # Past the hold it is handed in once more ...
        late = self._refused_hand_ins((hold + 30, hold + 20, hold + 10))
        self.assertEqual(self._move_with(late), (classquest.TURN_IN, 1))
        # ... and that hand-in refused again holds it once more.
        again = late + [
            questers.Attempt(
                "Mirra",
                "turnin quest:1",
                "error",
                reason="no taker of that quest in reach",
                age_minutes=1,
            )
        ]
        self.assertNotEqual(self._move_with(again), (classquest.TURN_IN, 1))
        self.assertNotEqual(self._move_with(again)[0], classquest.ABANDON)

    def test_each_further_refused_hand_in_doubles_the_hold(self):
        hold = questers.TURN_IN_RETRY_MINUTES
        four = (1000, 990, 980)
        held = self._refused_hand_ins(four + (hold + 30,))
        self.assertNotEqual(self._move_with(held), (classquest.TURN_IN, 1))
        due = self._refused_hand_ins(four + (2 * hold + 1,))
        self.assertEqual(self._move_with(due), (classquest.TURN_IN, 1))

    def test_a_hand_in_refused_less_than_three_times_is_tried_again_at_once(self):
        tried = self._refused_hand_ins((30, 20, 10))[1:]
        self.assertEqual(self._move_with(tried), (classquest.TURN_IN, 1))

    # mod-overseer#19: quest 45, Discover Rolf's Fate, has no
    # creature ender; a world that names nothing to hand it in to refuses the
    # hand-in with "retryable":false. That is "could not", not "did not yet".
    NO_HOLDER = "the world names no creature and no object that takes that quest in"

    def test_quest_45_without_a_named_turn_in_is_explained_in_its_ledger_reason(self):
        cat = world(
            extra_quests=[
                quest(45, ELWYNN, 10, title="Discover Rolf's Fate"),
            ],
            extra_givers=[giver(45, "start", 1045, 145, 10, 0)],
            extra_starts=[started(45, 145)],
        )
        p = questers.plan(
            cat,
            mirra(quest_log={45: questers.STATUS_COMPLETE}),
            questers.Clock(),
            0.0,
        )

        self.assertEqual(
            [(b.quest, b.reason) for b in p.broken],
            [(45, questers.NO_TURN_IN_NAMED)],
        )

    @staticmethod
    def _turn_in_row(reason, retryable, age=10, name="Mirra"):
        result = '{"outcome":"refused","reason":"%s","holder":"none"' % reason
        if retryable is not None:
            result += ',"retryable":%s' % ("true" if retryable else "false")
        return {
            "id": 1,
            "target_name": name,
            "command": "turnin quest:1",
            "source": guildjobs.source_for(questers.ACTION, name),
            "status": "error",
            "result": result + "}",
            "age": age,
        }

    def _plan_rows(self, *rows):
        return questers.plan(
            world(),
            mirra(quest_log={1: questers.STATUS_COMPLETE}),
            questers.Clock(),
            0.0,
            tried=questers.attempts(rows),
        )

    def test_a_never_retryable_hand_in_is_could_not_on_the_first_refusal(self):
        p = self._plan_rows(self._turn_in_row(self.NO_HOLDER, False))
        self.assertEqual(
            [(b.quest, b.reason) for b in p.broken],
            [(1, questers.CANNOT_TURN_IN + ": " + self.NO_HOLDER)],
        )
        self.assertNotEqual(questers.CANNOT_TURN_IN, questers.REFUSED_TURN_IN)

    def test_a_never_retryable_hand_in_is_not_asked_again(self):
        p = self._plan_rows(self._turn_in_row(self.NO_HOLDER, False))
        self.assertIsNotNone(p.move)
        self.assertNotEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, 1))
        self.assertNotEqual(p.move.kind, classquest.ABANDON)

    def test_a_retryable_or_unmarked_refusal_keeps_the_three_strike_rule(self):
        # A world image older than mod-overseer#19 writes no "retryable" on a
        # quest row: absent is not false.
        for retryable in (True, None):
            p = self._plan_rows(self._turn_in_row(self.NO_HOLDER, retryable))
            self.assertEqual(p.broken, (), retryable)
            self.assertEqual(
                (p.move.kind, p.move.quest), (classquest.TURN_IN, 1), retryable
            )

    def test_a_never_retryable_refusal_about_the_log_is_not_could_not(self):
        p = self._plan_rows(self._turn_in_row("already turned in", False))
        self.assertEqual(p.broken, ())

    def test_another_quester_s_never_retryable_refusal_does_not_count(self):
        p = self._plan_rows(self._turn_in_row(self.NO_HOLDER, False, name="Pindle"))
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, 1))

    def test_no_pass_ever_sends_an_abandon_for_a_complete_quest(self):
        # Every way a held quest can be broken, with the quest complete in the
        # log, over four hours of passes: none of them is a drop (#1085).
        refused = tuple(
            questers.Attempt(
                "Mirra", "turnin quest:1", "error", reason="nope", age_minutes=m
            )
            for m in (30, 20, 10)
        )
        cases = [
            (world(drop={1003}), {3: 1}, frozenset(), ()),
            (world(), {1: 1}, frozenset({1}), ()),
            (world(), {1: 1}, frozenset(), refused),
            (world(), {1: 1, 2: 1}, frozenset({1, 2}), refused),
        ]
        for cat, log, broken, tried in cases:
            clock = questers.Clock()
            for minute in range(0, 241, 5):
                p = questers.plan(
                    cat,
                    mirra(quest_log=log),
                    clock,
                    minute * 60.0,
                    broken=broken,
                    tried=tried,
                )
                kind = p.move.kind if p.move is not None else None
                self.assertNotEqual(kind, classquest.ABANDON, (log, broken, minute))

    def test_a_quest_already_broken_is_dropped_and_never_taken_again(self):
        p = questers.plan(
            world(),
            mirra(quest_log={1: 3}),
            questers.Clock(),
            0.0,
            broken=frozenset({1}),
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.ABANDON, 1))
        p = questers.plan(
            world(), mirra(x=0.0), questers.Clock(), 0.0, broken=frozenset({1})
        )
        self.assertNotEqual(p.move.quest, 1)


# Coarse Thread (item 2320) is sold by vendors only; no creature drops it, no
# chest holds it and no take hands it over. The objective's creature is hunted
# all the same, so the quest was never judged unsourced (#3149).
COARSE_THREAD = 2320


def thread_world(extra_quests=(), extra_givers=(), extra_loot=()):
    thread = quest(9, NORTHSHIRE, 2, kill=200, title="The Chill of Thread")
    thread.update(item1=COARSE_THREAD, item_count1=1)
    return world(
        extra_quests=[thread, *extra_quests],
        extra_givers=[
            giver(9, "start", 1009, 109, 0, 0),
            giver(9, "end", 1009, 109, 0, 0),
            *extra_givers,
        ],
        extra_loot=extra_loot,
    )


class VendorOnlyItemQuest(unittest.TestCase):
    def test_a_quest_with_a_vendor_only_item_is_not_taken(self):
        cat = thread_world()
        p = questers.plan(cat, mirra(), questers.Clock(), 0.0)
        self.assertNotEqual((p.move.kind, p.move.quest), (classquest.TAKE, 9))
        reason = next(b.reason for b in p.broken if b.quest == 9)
        expected = questledger.format_reason(
            questledger.BrokenKind.UNSOURCED_ITEM, COARSE_THREAD
        )
        self.assertEqual(reason, expected)
        self.assertIn("questers cannot buy items from vendors", reason)

    def test_a_quester_already_carrying_the_item_may_take_it(self):
        cat = thread_world()
        carrying = mirra(quest_item_objectives={9: {COARSE_THREAD: 1}})
        self.assertEqual(questers._vendor_item(cat.quest(9), {COARSE_THREAD: 1}), 0)
        p = questers.plan(cat, carrying, questers.Clock(), 0.0)
        self.assertFalse([b for b in p.broken if b.quest == 9])

    def test_a_drop_of_the_item_makes_it_sourced(self):
        cat = thread_world(extra_loot=[{"item": COARSE_THREAD, "entry": 200}])
        self.assertEqual(questers._vendor_item(cat.quest(9), {}), 0)

    def test_a_held_quest_with_a_huntable_objective_is_explained_on_stall(self):
        reason = questers._broken_reason(
            thread_world().quest(9),
            thread_world().facts[9],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
            vendor_item=COARSE_THREAD,
        )
        expected = questledger.format_reason(
            questledger.BrokenKind.STALLED_UNSOURCED_ITEM, COARSE_THREAD
        )
        self.assertEqual(reason, expected)

    def test_a_stall_with_a_huntable_objective_and_no_vendor_item_stays_stalled(self):
        cat = thread_world()
        reason = questers._broken_reason(
            cat.quest(9),
            cat.facts[9],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)


if __name__ == "__main__":
    unittest.main()


def object_ended(qid, entry, guid=0, x=0.0, y=0.0, map_id=0, name="Wanted Poster"):
    """An ENDERS_SQL gameobject row: the object named to take the quest, with
    one of its spawns (guid 0: the object has no spawn in the world)."""
    return {
        "quest": qid,
        "kind": "gameobject",
        "entry": entry,
        "guid": guid,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": name if guid else "",
    }


def object_world(*ends):
    """world() with quest 40, of Elwynn, whose only ender is gameobject 270."""
    return world(
        extra_quests=[quest(40, ELWYNN, 4, title="Bitter Rivals")],
        extra_givers=[giver(40, "start", 1003, 102, 400, 0)],
        extra_starts=[started(40, 102)],
        extra_ends=list(ends),
    )


class AGameobjectEnder(unittest.TestCase):
    """A complete quest whose only ender is a gameobject (#1594)."""

    def test_a_complete_quest_is_handed_in_at_the_object_spawn(self):
        cat = object_world(object_ended(40, 270, guid=5001, x=300.0))
        member = mirra(quest_log={40: 1})
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(p.broken, ())
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, 40))
        self.assertEqual(p.move.spot.guid, 5001)
        self.assertIn("Wanted Poster", p.move.said)
        step = questers.step_for(member, p.move, 0, cat.quest(40))
        self.assertTrue(step.walk.command.startswith("walk-to-spawn gameobject:5001"))
        self.assertEqual([r.command for r in step.rows], ["turnin quest:40"])

    def test_the_nearest_object_spawn_is_walked_to(self):
        cat = object_world(
            object_ended(40, 270, guid=5001, x=900.0),
            object_ended(40, 270, guid=5002, x=200.0),
        )
        p = questers.plan(cat, mirra(quest_log={40: 1}), questers.Clock(), 0.0)
        self.assertEqual(p.move.spot.guid, 5002)

    def test_a_creature_ender_walk_is_still_a_creature_walk(self):
        member = mirra(quest_log={3: 1})
        p = questers.plan(world(), member, questers.Clock(), 0.0)
        self.assertEqual(p.move.kind, classquest.TURN_IN)
        step = questers.step_for(member, p.move, 0, world().quest(3))
        self.assertTrue(step.walk.command.startswith("walk-to-spawn creature:1003"))

    def test_an_object_with_no_spawn_breaks_the_quest_with_its_reason(self):
        cat = object_world(object_ended(40, 270))
        p = questers.plan(cat, mirra(quest_log={40: 1}), questers.Clock(), 0.0)
        self.assertEqual(
            [(b.quest, b.reason) for b in p.broken],
            [(40, questers.OBJECT_ENDER_MISSING)],
        )
        self.assertNotEqual(p.move.kind, classquest.ABANDON)
        self.assertNotEqual(p.move.quest, 40)

    def _object_walk_rows(self, member, reason=questers.GONE):
        """The command log rows the realm writes for the hand-in walk this
        plan sends, ended by the module with `reason`, read as the bridge reads
        them (questers.attempts)."""
        cat = object_world(object_ended(40, 270, guid=5001, x=300.0))
        p = questers.plan(cat, member, questers.Clock(), 0.0)
        step = questers.step_for(member, p.move, 0, cat.quest(40))
        row = {
            "id": 9,
            "target_name": member.name,
            "command": step.walk.command,
            "source": step.walk.source,
            "status": "error",
            "result": '{"outcome":"refused","reason":"%s","retryable":true}' % reason,
            "age": 5,
        }
        return cat, questers.attempts([row])

    def test_every_object_spawn_gone_breaks_the_quest_with_its_reason(self):
        member = mirra(quest_log={40: 1})
        cat, tried = self._object_walk_rows(member)
        self.assertEqual(
            [(a.spawn, a.spawn_kind) for a in tried], [(5001, questers.OBJECT_KIND)]
        )
        p = questers.plan(cat, member, questers.Clock(), 0.0, tried=tried)
        self.assertEqual(
            [(b.quest, b.reason) for b in p.broken],
            [(40, questers.OBJECT_ENDER_MISSING)],
        )
        self.assertNotEqual(p.move.kind, classquest.ABANDON)

    def test_a_gone_object_spawn_never_stands_for_a_creature_spawn(self):
        member = mirra(quest_log={40: 1})
        _cat, tried = self._object_walk_rows(member)
        self.assertEqual(questers.gone_spawns("Mirra", tried), frozenset())
        self.assertEqual(
            questers.gone_spawns("Mirra", tried, questers.OBJECT_KIND),
            frozenset({5001}),
        )

    def test_a_gone_creature_spawn_never_hides_an_object_spawn(self):
        cat = object_world(object_ended(40, 270, guid=1003, x=300.0))
        tried = questers.attempts([walk_row(questers.GONE, 5, spawn=1003)])
        p = questers.plan(
            cat, mirra(quest_log={40: 1}), questers.Clock(), 0.0, tried=tried
        )
        self.assertNotIn(40, [b.quest for b in p.broken])
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TURN_IN, 40))

    def test_a_hand_in_the_world_keeps_refusing_is_broken_and_never_dropped(self):
        cat = object_world(object_ended(40, 270, guid=5001, x=300.0))
        tried = [
            questers.Attempt(
                "Mirra",
                "turnin quest:40",
                "error",
                reason="no quest ender in reach",
                age_minutes=10 * i,
            )
            for i in range(questers.FAILS_BEFORE_BROKEN)
        ]
        p = questers.plan(
            cat, mirra(quest_log={40: 1}), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual([b.quest for b in p.broken], [40])
        self.assertTrue(p.broken[0].reason.startswith(questers.REFUSED_TURN_IN))
        p = questers.plan(
            cat,
            mirra(quest_log={40: 1}),
            questers.Clock(),
            0.0,
            tried=tried,
            broken=frozenset({40}),
        )
        self.assertNotEqual(p.move.kind, classquest.ABANDON)

    def test_a_quest_held_broken_by_the_ledger_is_never_dropped(self):
        cat = object_world(object_ended(40, 270))
        p = questers.plan(
            cat,
            mirra(quest_log={40: 1}),
            questers.Clock(),
            0.0,
            broken=frozenset({40}),
        )
        self.assertNotEqual(p.move.kind, classquest.ABANDON)


class ASummonedObjectEnder(unittest.TestCase):
    """An incomplete quest one of whose enders is a gameobject with no static
    spawn: a script or an event summons it, so the quest is not judged on its
    ender and is never dropped for it (#1606)."""

    def test_an_incomplete_quest_is_not_broken_or_dropped(self):
        cat = object_world(object_ended(40, 270))
        p = questers.plan(cat, mirra(quest_log={40: 3}), questers.Clock(), 0.0)
        self.assertNotIn(40, [b.quest for b in p.broken])
        self.assertFalse(
            p.move is not None
            and (p.move.kind, p.move.quest) == (classquest.ABANDON, 40)
        )

    def test_a_named_creature_not_spawned_does_not_judge_it_either(self):
        cat = object_world(object_ended(40, 270), ended(40, 999))
        p = questers.plan(cat, mirra(quest_log={40: 3}), questers.Clock(), 0.0)
        self.assertNotIn(40, [b.quest for b in p.broken])

    def test_it_still_stalls_after_two_hours_of_play(self):
        cat = object_world(object_ended(40, 270))
        clock = questers.Clock()
        reasons = []
        for minute in range(0, 2 * 60 + 10, 5):
            p = questers.plan(
                cat, mirra(quest_log={40: 3}), clock, minute * 60.0, last_quest=40
            )
            reasons += [b.reason for b in p.broken if b.quest == 40]
        self.assertEqual(reasons[-1], questers.NO_OBJECTIVES)

    def test_log_rows_keep_each_creature_objective_counter(self):
        self.assertIn("q.RequiredNpcOrGo1 AS npc1", questers.LOG_SQL)
        self.assertIn("s.mobcount1", questers.LOG_SQL)
        logs, progress, objectives, _items, _done = questers._logs_by_guid(
            [
                {
                    "guid": 1,
                    "quest": 104,
                    "status": questers.STATUS_INCOMPLETE,
                    "progress": 10,
                    "npc1": 127,
                    "npc2": 171,
                    "npc3": 456,
                    "npc4": 0,
                    "mobcount1": 10,
                    "mobcount2": 0,
                    "mobcount3": 0,
                    "mobcount4": 0,
                }
            ],
            [],
        )
        self.assertEqual(logs[1][104], questers.STATUS_INCOMPLETE)
        self.assertEqual(progress[1][104], 10)
        self.assertEqual(objectives[1][104], {127: 10, 171: 0, 456: 0})

    def test_log_rows_keep_each_item_objective_counter(self):
        self.assertIn("q.RequiredItemId1 AS item1", questers.LOG_SQL)
        self.assertIn("s.itemcount1", questers.LOG_SQL)
        log_row = {
            "guid": 1,
            "quest": 92,
            "status": questers.STATUS_INCOMPLETE,
            "progress": 9,
            "item1": 731,
            "item2": 1080,
            "item3": 1081,
            "item4": 0,
            "item5": 0,
            "item6": 0,
            "itemcount1": 5,
            "itemcount2": 4,
            "itemcount3": 0,
            "itemcount4": 0,
            "itemcount5": 0,
            "itemcount6": 0,
        }
        logs, progress, creatures, items, _done = questers._logs_by_guid([log_row], [])
        self.assertEqual(logs[1][92], questers.STATUS_INCOMPLETE)
        self.assertEqual(progress[1][92], 9)
        self.assertEqual(creatures.get(1, {}).get(92), {})
        self.assertEqual(items[1][92], {731: 5, 1080: 4, 1081: 0})
        member = questers.members_from_rows(
            [
                {
                    "guid": 1,
                    "name": "Mirra",
                    "level": 18,
                    "race": HUMAN,
                    "class_id": PRIEST,
                    "online": 1,
                    "map_id": 0,
                    "pos_x": 0.0,
                    "pos_y": 0.0,
                    "zone_id": REDRIDGE,
                }
            ],
            [log_row],
            [],
        )[0]
        self.assertEqual(member.quest_item_objectives[92], {731: 5, 1080: 4, 1081: 0})

    def test_redridge_goulash_skips_item_sources_whose_objective_is_complete(self):
        goulash = quest(92, REDRIDGE, 18, title="Redridge Goulash")
        goulash.update(
            item1=731,
            item_count1=5,
            item2=1080,
            item_count2=5,
            item3=1081,
            item_count3=5,
        )
        cat = world(
            extra_quests=[goulash],
            extra_givers=[
                giver(92, "start", 5092, 1051, 0, 0),
                giver(92, "end", 5092, 1051, 400, 0),
            ],
            extra_spawns=[
                spawn(2092, 1001, 1, 0, level=18),
                spawn(2093, 1002, 90, 0, level=18),
                spawn(2094, 1003, 180, 0, level=18),
            ],
            extra_loot=[
                {"item": 731, "entry": 1001},
                {"item": 1080, "entry": 1002},
                {"item": 1081, "entry": 1003},
            ],
        )
        member = mirra(
            level=18,
            zone_id=REDRIDGE,
            quest_log={92: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({30, 31}),
            quest_progress={92: 5},
            quest_objectives={92: {}},
            quest_item_objectives={92: {731: 5, 1080: 4}},
        )

        plan = questers.plan(cat, member, questers.Clock(), 0.0)

        self.assertEqual(plan.move.kind, classquest.HUNT)
        self.assertEqual(plan.move.spot.entry, 1002)
        step = questers.step_for(member, plan.move, 0, cat.quest(92))
        self.assertEqual(
            [row.command for row in step.rows],
            [
                "hunt-spawn creature:1002 item:1080 count:5 max:%d"
                % classhunt.MAX_SECONDS
            ],
        )

    def test_coastal_menace_hunts_only_objectives_with_remaining_kills(self):
        coastal = quest(
            104, WESTFALL, 17, kill=127, count=10, title="The Coastal Menace"
        )
        coastal.update(npc2=171, npc_count2=8, npc3=456, npc_count3=5)
        cat = world(
            extra_quests=[coastal],
            extra_givers=[
                giver(104, "start", 5104, 5593, 0, 0),
                giver(104, "end", 5104, 5593, 0, 0),
            ],
            extra_spawns=[
                spawn(5127, 127, 10, 0, level=16),
                spawn(5171, 171, 20, 0, level=16),
                spawn(5456, 456, 30, 0, level=16),
            ],
        )
        member = mirra(
            level=20,
            zone_id=WESTFALL,
            quest_log={104: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({20, 21}),
            quest_progress={104: 0},
            quest_objectives={104: {127: 0, 171: 0, 456: 0}},
        )

        hunted = []
        for entry, count, total in ((127, 10, 10), (171, 8, 18), (456, 5, 23)):
            move = questers.plan(cat, member, questers.Clock(), 0.0).move
            hunted.append(move.spot.entry)
            objectives = dict(member.quest_objectives[104])
            objectives[entry] = count
            member = questers.Member(
                **{
                    **member.__dict__,
                    "quest_progress": {104: total},
                    "quest_objectives": {104: objectives},
                }
            )

        hand_in = questers.plan(cat, member, questers.Clock(), 0.0).move

        self.assertEqual(hunted, [127, 171, 456])
        self.assertEqual((hand_in.kind, hand_in.quest), (classquest.TURN_IN, 104))

    def test_pie_for_billy_hunts_the_boars_that_drop_its_meat(self):
        # The world rows of Pie for Billy (quest 86), in the shapes the
        # reads write them: QUESTS_SQL names no creature to kill, only
        # four of item 769 to collect (craft.py names 769 as Chunk of Boar
        # Meat), LOOT_SQL names the boar entry that drops it, and
        # SPAWNS_SQL holds that boar's spawns. LOG_SQL's per-creature
        # counters name no creature for an item quest, so the hunt must
        # still be at the dropper's spawn, not nowhere.
        pie = quest(86, ELWYNN, 6, title="Pie for Billy")
        pie.update(item1=769, item_count1=4)
        cat = world(
            extra_quests=[pie],
            extra_givers=[
                giver(86, "start", 5086, 186, 0, 0),
                giver(86, "end", 5087, 187, 400, 0),
            ],
            extra_spawns=[spawn(5113, 113, 30, 0, level=5, name="Stonetusk Boar")],
            extra_loot=[{"item": 769, "entry": 113}],
        )
        member = mirra(
            level=6,
            quest_log={86: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({1, 2, 3, 6}),
            quest_progress={86: 0},
            quest_objectives={86: {}},
        )

        move = questers.plan(cat, member, questers.Clock(), 0.0).move

        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.HUNT, 86, 113),
        )

    def test_oh_brother_hunts_the_rare_that_drops_its_badge(self):
        # Oh Brother (167) has no kill counter: its required item 1875 comes
        # from Foreman Thistlenettle (626), a rare spawn. The world read must
        # pass the creature_questitem row through LOOT_SQL for this hunt.
        oh_brother = quest(167, NORTHSHIRE, 20, title="Oh Brother. . .")
        oh_brother.update(item1=1875, item_count1=1)
        cat = world(
            extra_quests=[oh_brother],
            extra_givers=[
                giver(167, "start", 5167, 186, 0, 0),
                giver(167, "end", 5168, 187, 400, 0),
            ],
            extra_spawns=[
                {**spawn(5169, 626, 30, 0, level=20), "rank": 4},
            ],
            extra_loot=[{"item": 1875, "entry": 626}],
        )
        member = mirra(
            level=20,
            zone_id=999,
            quest_log={167: questers.STATUS_INCOMPLETE},
            quest_progress={167: 0},
            quest_objectives={167: {}},
        )

        move = questers.plan(cat, member, questers.Clock(), 0.0).move

        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.HUNT, 167, 626),
        )

    def test_ghoulish_effigy_hunts_a_ghoul_that_drops_its_rib(self):
        # Ghoulish Effigy (133) has no kill counter: its required item
        # 884 (Ghoul Rib, x7) is a quest-only drop from the ghouls the
        # ticket lists (entries 3, 210, 570, 604, 948). The world read
        # must pass the creature_questitem rows through LOOT_SQL for
        # this hunt, as it does for Oh Brother (167).
        ghoulish = quest(133, DUSKWOOD, 27, min_level=20, title="Ghoulish Effigy")
        ghoulish.update(item1=884, item_count1=7)
        cat = world(
            extra_quests=[ghoulish],
            extra_givers=[
                giver(133, "start", 6133, 186, 0, 0),
                giver(133, "end", 6134, 187, 400, 0),
            ],
            extra_spawns=[
                spawn(6135, 604, 30, 0, level=25),
            ],
            extra_loot=[
                {"item": 884, "entry": entry} for entry in (3, 210, 570, 604, 948)
            ],
        )
        member = mirra(
            level=27,
            zone_id=999,
            quest_log={133: questers.STATUS_INCOMPLETE},
            quest_progress={133: 0},
            quest_objectives={133: {}},
        )

        move = questers.plan(cat, member, questers.Clock(), 0.0).move

        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.HUNT, 133, 604),
        )

    def test_ghoulish_effigy_ledger_stall_does_not_hold_it_broken(self):
        # The ticket's ledger reason for quest 133 is the stall clock's
        # STALLED, written by BROKEN_SQL as state 'broken' (questers.py
        # `_broken_reason`): one quester's two hours, not a world fact. It
        # reads LEDGER_STALLED, so a quester without the memo's stall takes
        # and hunts quest 133 again (the test above). The quests page must
        # name the ghouls too: Ghoul Rib (884) has its sources only in
        # creature_questitem, so a drop read without that table listed the
        # rib with no source and the quest read as unfinishable.
        state = questers.ledger_state("broken", questers.STALLED)
        ledger = {("Durga", 133): state}

        self.assertEqual(questers.LEDGER_STALLED, state)
        self.assertEqual(frozenset(), questers.known_broken("Durga", {}, ledger))
        ghoul_entries = [3, 210, 570, 604, 948]
        self.assertEqual(ghoul_entries, self.catalogue_droppers(ghoul_entries))

    def catalogue_droppers(self, ghoul_entries):
        # The world rows the ticket lists: quest 133 needs item 884 x7, and
        # creature_questitem names its five ghouls; no loot-template row
        # holds it, so only a read that joins creature_questitem sees them.
        quest_row = {"quest": 133, "title": "Ghoulish Effigy", "level": 27}
        quest_row.update(min_level=20, sort=DUSKWOOD, item1=884, item_count1=7)
        givers = [
            {"quest": 133, "role": role, "map_id": 0} for role in ("start", "end")
        ]

        def read(sql):
            if sql == questcatalogue.QUESTS_SQL:
                return [quest_row]
            if sql == questcatalogue.GIVERS_SQL:
                return givers
            if "creature_questitem" in sql and "884" in sql:
                return [{"item": 884, "entry": e} for e in ghoul_entries]
            return []

        questcatalogue.forget()
        self.addCleanup(questcatalogue.forget)
        (effigy,) = questcatalogue.load(read)
        return effigy.items[0]["droppers"]

    def test_digging_through_the_ooze_hunts_the_bag_drop_and_turns_in(self):
        ooze = quest(470, 11, 24, min_level=19, title="Digging Through the Ooze")
        ooze.update(
            npc1=1031,
            npc_count1=0,
            npc2=1032,
            npc_count2=0,
            npc3=1033,
            npc_count3=0,
            item1=3349,
            item_count1=1,
        )
        cat = world(
            extra_quests=[ooze],
            extra_givers=[
                giver(470, "start", 5470, 1347, 400, 0),
                giver(470, "end", 5470, 1347, 400, 0),
            ],
            extra_spawns=[
                spawn(5471, 1031, 10, 0, level=24),
                spawn(5472, 1032, 20, 0, level=24),
                spawn(5473, 1033, 30, 0, level=24),
            ],
            extra_loot=[
                {"item": 3349, "entry": 1031},
                {"item": 3349, "entry": 1032},
                {"item": 3349, "entry": 1033},
            ],
        )
        member = mirra(
            level=24,
            zone_id=11,
            quest_log={470: questers.STATUS_INCOMPLETE},
            quest_progress={470: 0},
            quest_objectives={470: {1031: 0, 1032: 0, 1033: 0}},
            quest_item_objectives={470: {3349: 0}},
        )

        plan = questers.plan(cat, member, questers.Clock(), 0.0)

        self.assertEqual(cat.quest(470).kills, ())
        self.assertEqual(cat.quest(470).items, ((3349, 1),))
        self.assertEqual(
            cat.quest(470).drops,
            ((3349, 1031), (3349, 1032), (3349, 1033)),
        )
        self.assertEqual(
            (plan.move.kind, plan.move.quest, plan.move.spot.entry),
            (classquest.HUNT, 470, 1031),
        )
        step = questers.step_for(member, plan.move, 0, cat.quest(470))
        self.assertEqual(
            [row.command for row in step.rows],
            ["hunt-spawn creature:1031 item:3349 count:1 max:480"],
        )
        member = mirra(
            level=24,
            zone_id=11,
            quest_log={470: questers.STATUS_INCOMPLETE},
            quest_progress={470: 1},
            quest_item_objectives={470: {3349: 1}},
        )

        plan = questers.plan(cat, member, questers.Clock(), 0.0)

        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.TURN_IN, 470))

    def test_cave_mushrooms_chest_source_is_not_unsourced(self):
        # Quest 947, Cave Mushrooms: requires 5x Scaber Stalk (5271) and
        # 1x Death Cap (5270), both held by gameobject chests 11714 and
        # 11713 in Darkshore. No creature drops them; the quester clicks
        # the mushroom chests instead.
        mushrooms = quest(947, 148, 17, min_level=12, title="Cave Mushrooms")
        mushrooms.update(item1=5271, item_count1=5, item2=5270, item_count2=1)
        cat = world(
            extra_quests=[mushrooms],
            extra_givers=[
                giver(
                    947,
                    "start",
                    39064,
                    3583,
                    6427,
                    497,
                    map_id=1,
                    name="Barithras Moonshade",
                ),
                giver(
                    947,
                    "end",
                    39064,
                    3583,
                    6427,
                    497,
                    map_id=1,
                    name="Barithras Moonshade",
                ),
            ],
            extra_objects=[
                {
                    "guid": 48672,
                    "entry": 11714,
                    "map_id": 1,
                    "x": 6823,
                    "y": -669,
                    "name": "Scaber Stalk",
                    "creature": False,
                },
                {
                    "guid": 48682,
                    "entry": 11713,
                    "map_id": 1,
                    "x": 6809,
                    "y": -745,
                    "name": "Death Cap",
                    "creature": False,
                },
            ],
            extra_chests=[
                {"item": 5271, "entry": 11714},
                {"item": 5270, "entry": 11713},
            ],
        )
        q = cat.quest(947)
        self.assertEqual(q.items, ((5271, 5), (5270, 1)))
        self.assertTrue(questers._chested(q))
        self.assertEqual(classquest.unsourced_items(q), ())

        member = mirra(
            level=17,
            map_id=1,
            zone_id=148,
            quest_log={947: questers.STATUS_INCOMPLETE},
            quest_progress={947: 0},
            quest_item_objectives={947: {}},
        )

        # Not broken before the stall: chests are a valid source.
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(plan.broken, ())

        # After 2 hours of play the quest still stalls only as STALLED, never
        # as STALLED_UNSOURCED_ITEM: the chest source is valid, so the quest
        # is not unsourced and not broken.
        clock = questers.Clock()
        for i in range(1, 13):
            plan = questers.plan(cat, member, clock, 600.0 * i)
        self.assertEqual(plan.broken, ())

    def test_an_incomplete_quest_whose_object_spawns_are_gone_is_still_broken(self):
        member = mirra(quest_log={40: 3})
        cat = object_world(object_ended(40, 270, guid=5001, x=300.0))
        tried = questers.attempts(
            [
                {
                    "id": 9,
                    "target_name": "Mirra",
                    "command": "walk-to-spawn gameobject:5001",
                    "source": "guildjobs:quester-walk:Mirra",
                    "status": "error",
                    "result": '{"outcome":"refused","reason":"%s","retryable":true}'
                    % questers.GONE,
                    "age": 5,
                }
            ]
        )
        p = questers.plan(cat, member, questers.Clock(), 0.0, tried=tried)
        self.assertEqual(
            [(b.quest, b.reason) for b in p.broken],
            [(40, questers.OBJECT_ENDER_MISSING)],
        )

    def test_a_complete_one_is_still_recorded_and_never_dropped(self):
        cat = object_world(object_ended(40, 270))
        p = questers.plan(cat, mirra(quest_log={40: 1}), questers.Clock(), 0.0)
        self.assertEqual([b.quest for b in p.broken], [40])
        self.assertNotEqual(p.move.kind, classquest.ABANDON)


class AQuestOnlyAChestHolds(unittest.TestCase):
    """A required item no creature drops that a spawned chest holds: the
    no-creature diagnostic does not call the quest unsourceable, the nearest
    reachable chest is the move, and a stall of it is plain STALLED
    (quest 808 Minshina's Skull, #3679; quest 947 Cave Mushrooms above)."""

    def test_minshinas_skull_chest_source_is_not_unsourced(self):
        # Quest 808, Minshina's Skull (#3679): requires 1x Minshina's Skull
        # (4864), which no creature drops. The catalogue reads it as a chest
        # row: gameobject loot entry 2424 holds the item in the Imprisoned
        # Darkspear (gameobject 3237), three spawns on map 1 in Durotar. The
        # stale rows that read the loot entry as a creature and broke the
        # quest as unsourceable predate the chest pass; with the object
        # spawned the pass selects the reachable chest instead.
        skull = quest(808, DUROTAR, 9, min_level=4, title="Minshina's Skull")
        skull.update(npc_count1=0, item1=4864, item_count1=1)
        cat = world(
            extra_quests=[skull],
            extra_givers=[
                giver(808, role, 8080, 880, 0, 0, map_id=1, name="Minshina")
                for role in ("start", "end")
            ],
            extra_objects=[
                {
                    "guid": 8081 + i,
                    "entry": 3237,
                    "map_id": 1,
                    "x": 100.0 + 10.0 * i,
                    "y": 0.0,
                    "name": "Imprisoned Darkspear",
                    "creature": False,
                }
                for i in range(3)
            ],
            extra_chests=[{"item": 4864, "entry": 3237}],
        )
        q = cat.quest(808)
        # The ticket's own premise: the skull is a required item and no
        # creature drops it.
        self.assertEqual(q.items, ((4864, 1),))
        self.assertEqual(q.drops, ())
        # The no-creature diagnostic: the chest holds the skull, so nothing
        # of the quest is unsourced and the quest has a chest to open.
        self.assertEqual(classquest.unsourced_items(q), ())
        self.assertTrue(questers._chested(q))
        self.assertEqual(
            {(u.verb, u.item, u.targets) for u in q.uses},
            {(classquest.USE_OBJECT, 4864, (3237,))},
        )

        member = mirra(
            level=9,
            race=ORC,
            map_id=1,
            zone_id=DUROTAR,
            x=110.0,
            quest_log={808: questers.STATUS_INCOMPLETE},
            quest_progress={808: 0},
            quest_item_objectives={808: {4864: 0}},
        )

        # All three spawns are openable chest spots, and the quest is
        # workable: no stall clock runs for it on its own.
        self.assertEqual(
            sorted(spot.guid for _use, spot in questers.chest_spots(member, 808, q)),
            [8081, 8082, 8083],
        )
        self.assertFalse(questers._unhuntable(cat, member, 808))
        # The reachable chest is selected: of the three spawns, the one
        # nearest the quester standing at x=110 (guid 8082).
        chest = questers._nearest_chest(member, 808, q)
        self.assertIsNotNone(chest)
        use, spot = chest
        self.assertEqual(
            (use.verb, use.item, use.targets),
            (classquest.USE_OBJECT, 4864, (3237,)),
        )
        self.assertEqual((spot.guid, spot.map_id, spot.entry), (8082, 1, 3237))
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(plan.broken, ())
        self.assertEqual(
            (plan.move.kind, plan.move.quest, plan.move.spot.guid),
            (classquest.USE, 808, 8082),
        )
        step = questers.step_for(member, plan.move, 0, q)
        self.assertEqual([row.command for row in step.rows], ["use-gameobject 3237"])

        # Two hours of play without progress break the held quest as plain
        # STALLED, never as STALLED_UNSOURCED: a chest source is a source.
        clock = questers.Clock()
        found = []
        for minute in range(0, 135, 5):
            plan = questers.plan(cat, member, clock, minute * 60.0, last_quest=808)
            found += [b.reason for b in plan.broken if b.quest == 808]
        self.assertEqual(found[:1], [questers.STALLED])
        self.assertNotIn(questers.STALLED_UNSOURCED, found)


class SpellFocusUseItem(unittest.TestCase):
    """A USE_HERE use makes a required item beside a spell-focus gameobject:
    the quester hunts the source item when it does not carry it, and uses the
    carried item at the focus when it does (quest 746 Broken Tools)."""

    def broken_tools_world(self):
        q = quest(746, BARRENS, 4, title="Broken Tools")
        q["item1"] = 4703
        q["item_count1"] = 1
        q["source1"] = 4702
        return world(
            extra_quests=[q],
            extra_givers=[
                giver(746, "start", 1746, 140, 0, 0, map_id=1),
                giver(746, "end", 1746, 140, 0, 0, map_id=1),
            ],
            # Bael'dun Diggers (2989, 41%) and Appraisers (2990, 34%) drop
            # Prospector's Pick (4702), QuestRequired.  Rows read from
            # acore_world.creature_loot_template where entry IN (2989, 2990)
            # and item=4702; spawn coordinates from acore_world.creature;
            # the forge from acore_world.gameobject joined to
            # acore_world.gameobject_template where name='Forge' on map 1.
            extra_loot=[
                {"item": 4702, "entry": 2989},
                {"item": 4702, "entry": 2990},
            ],
            # Real Bael'dun Keep spawns on map 1 (The Barrens).
            extra_spawns=[
                spawn(
                    26584,
                    2989,
                    -1894.65,
                    404.89,
                    map_id=1,
                    name="Bael'Dun Digger",
                ),
                spawn(
                    26585,
                    2990,
                    -1904.52,
                    435.403,
                    map_id=1,
                    name="Bael'Dun Appraiser",
                ),
            ],
            # Bael'dun Keep forge (gameobject 147285, guid 13360) is a spell
            # focus of focus id 3 at (-1996.56, -3608.46) on map 1.
            extra_objects=[
                {
                    "guid": 13360,
                    "entry": 147285,
                    "map_id": 1,
                    "x": -1996.56,
                    "y": -3608.46,
                    "name": "Forge",
                }
            ],
            extra_focus=[{"focus": 3, "entry": 147285}],
        )

    def held_member(self, carried=frozenset()):
        return mirra(
            zone_id=BARRENS,
            x=-1800.0,
            y=500.0,
            map_id=1,
            quest_log={746: questers.STATUS_INCOMPLETE},
            quests_done=frozenset({1, 2, 3, 6}),
            carried=carried,
        )

    def test_hunts_the_source_item_when_not_carried(self):
        cat = self.broken_tools_world()
        p = questers.plan(cat, self.held_member(), questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.HUNT, 746))
        self.assertIn(p.move.spot.entry, (2989, 2990))

    def test_uses_the_carried_item_at_the_focus(self):
        cat = self.broken_tools_world()
        p = questers.plan(
            cat, self.held_member(carried=frozenset({4702})), questers.Clock(), 0.0
        )
        self.assertEqual((p.move.kind, p.move.quest), (classquest.USE, 746))
        self.assertEqual(p.move.use.item, 4702)
        self.assertEqual(p.move.use.verb, classquest.USE_HERE)
        self.assertEqual(p.move.spot.entry, 147285)
        step = questers.step_for(
            self.held_member(carried=frozenset({4702})), p.move, 0, cat.quest(746)
        )
        self.assertEqual([r.command for r in step.rows], ["use-item-here item:4702"])

    def test_no_longer_reports_4703_unsourced(self):
        cat = self.broken_tools_world()
        p = questers.plan(cat, self.held_member(), questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.HUNT, 746))
        self.assertIn(p.move.spot.entry, (2989, 2990))
        reasons = [b.reason for b in p.broken if b.quest == 746]
        self.assertNotIn(questers.STALLED_UNSOURCED, reasons)


class AReputationCompletionGate(unittest.TestCase):
    """A quest whose only gate is a completion faction requirement
    (RequiredFactionId1/Value1) is not judged NO_OBJECTIVES (#4378)."""

    def _faction_quest(self, qid=1368, faction=92, value=3000):
        row = quest(qid, ELWYNN, 4, title="Gelkis Alliance")
        row["completion_faction_id1"] = faction
        row["completion_faction_value1"] = value
        row["npc_count1"] = 0
        return row

    def _faction_world(self, faction=92, value=3000):
        row = self._faction_quest(faction=faction, value=value)
        return world(
            extra_quests=[row],
            extra_givers=[
                giver(1368, "start", 2001, 100, 0, 0),
                giver(1368, "end", 2001, 100, 0, 0),
            ],
            extra_starts=[started(1368, 100)],
            extra_ends=[ended(1368, 100)],
        )

    def test_not_no_objectives_when_faction_not_met(self):
        cat = self._faction_world()
        world_quest = cat.quest(1368)
        self.assertEqual(cat.facts[1368].completion_rep1, (92, 3000))
        mirra_unmet = mirra(reputation={92: 0})
        with mock.patch.object(questers, "_ender_missing", return_value=""):
            reason = questers._broken_reason(
                world_quest,
                cat.facts[1368],
                questers.STATUS_INCOMPLETE,
                questers.STALL_SECONDS,
                frozenset(),
                {},
                member=mirra_unmet,
            )
        self.assertEqual(reason, questers.REP_GATE)
        self.assertNotEqual(reason, questers.NO_OBJECTIVES)

    def test_not_no_objectives_when_faction_met(self):
        cat = self._faction_world()
        world_quest = cat.quest(1368)
        mirra_met = mirra(reputation={92: 3000})
        with mock.patch.object(questers, "_ender_missing", return_value=""):
            reason = questers._broken_reason(
                world_quest,
                cat.facts[1368],
                questers.STATUS_INCOMPLETE,
                questers.STALL_SECONDS,
                frozenset(),
                {},
                member=mirra_met,
            )
        # The world rows name a reputation objective, so the quest is not
        # objective-free; the quester meets it, so the gate is not the
        # blocker either. What is left is this quester's own stall.
        self.assertNotEqual(reason, questers.NO_OBJECTIVES)
        self.assertNotEqual(reason, questers.REP_GATE)
        self.assertEqual(reason, questers.STALLED)

    def test_met_faction_gate_before_the_stall_is_not_broken(self):
        cat = self._faction_world()
        with mock.patch.object(questers, "_ender_missing", return_value=""):
            reason = questers._broken_reason(
                cat.quest(1368),
                cat.facts[1368],
                questers.STATUS_INCOMPLETE,
                questers.STALL_SECONDS - 1,
                frozenset(),
                {},
                member=mirra(reputation={92: 3000}),
            )
        self.assertEqual(reason, "")

    def test_no_objectives_when_no_faction_gate(self):
        cat = self._faction_world(faction=0, value=0)
        world_quest = cat.quest(1368)
        self.assertIsNone(cat.facts[1368].completion_rep1)
        with mock.patch.object(questers, "_ender_missing", return_value=""):
            reason = questers._broken_reason(
                world_quest,
                cat.facts[1368],
                questers.STATUS_INCOMPLETE,
                questers.STALL_SECONDS,
                frozenset(),
                {},
            )
        self.assertEqual(reason, questers.NO_OBJECTIVES)

    def test_unknown_reputation_falls_through(self):
        cat = self._faction_world()
        world_quest = cat.quest(1368)
        mirra_unknown = mirra()  # reputation is None
        with mock.patch.object(questers, "_ender_missing", return_value=""):
            reason = questers._broken_reason(
                world_quest,
                cat.facts[1368],
                questers.STATUS_INCOMPLETE,
                questers.STALL_SECONDS,
                frozenset(),
                {},
                member=mirra_unknown,
            )
        # Standing is unknown: not treated as met, falls through to NO_OBJECTIVES.
        self.assertEqual(reason, questers.NO_OBJECTIVES)

    def test_scripted_event_wins_over_an_unmet_faction_gate(self):
        cat = self._faction_world()
        world_quest = cat.quest(1368)
        facts = dataclasses.replace(cat.facts[1368], scripted_event=True)
        with mock.patch.object(questers, "_ender_missing", return_value=""):
            reason = questers._broken_reason(
                world_quest,
                facts,
                questers.STATUS_INCOMPLETE,
                questers.STALL_SECONDS,
                frozenset(),
                {},
                member=mirra(reputation={92: 0}),
            )
        # A scripted event is the blocker before any reputation gate.
        self.assertEqual(reason, questers.SCRIPTED_EVENT)

    def test_the_scripted_event_gate_is_carved_once(self):
        # The stall branch once carried the scripted-event gate twice; the
        # second copy could never fire (#4379 review).
        source = inspect.getsource(questers._broken_reason)
        self.assertEqual(source.count("if facts.scripted_event:"), 1)
