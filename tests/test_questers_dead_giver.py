"""A take refused at a dead giver is a wait, not a broken quest (#4627).

The walk that brings a quester to a giver counts it arrived inside the take's
reach, and the take asks only a living creature of the giver's entry there:
when its answer is "no giver of that quest in reach" and its own result says
it found no living giver at all (`"giver":0`), the giver's spawn in the world
is dead, and the world brings it back after spawntimesecs. Such an ask is a
dead window for every giver with a spawn in the world: the take waits the
respawn (`classquest.giver_dead_wait`, no wait floor and no cap on the spawn
count, unlike the slow-giver wait of #3906), the ask never counts toward
FAILS_BEFORE_BROKEN (`questers.giver_dead_asks`), and after
`questers.DEAD_GIVER_ASKS_PER_DAY` of them in the rows' day window the quest
rests for the rest of the day with a plain reason (`questers.giver_rests`),
never a broken verdict. A giver with no spawn in the world at all is a fact
about the quest (`GIVER_MISSING`), said ahead of any verdict a day's refusals
at its stand would write.

The worked example is the ticket's: Tatternack Steelforge (creature 3433), the
one giver and taker of quest 893 Weapons of Choice, whose one spawn (guid
14350) waits `spawntimesecs` 275 - a giver the slow-giver path of #3906
already waits for, but nothing bounded: six asks a day at five-minute respawn
windows never rested the quest and never would. Beside it stand a giver the
world brings back in 25 seconds (below the slow-giver wait floor), a giver of
three spawns, one whose respawn is unread, and one with no spawn in the world
at all, all staged in Northshire like the ticket's rows."""

import unittest

import classquest
import questers
from test_questers import NORTHSHIRE, ended, giver, mirra, quest, spawn, started

BACKSTABBER = 5093
BACKSTABBER_DROPPER_1, BACKSTABBER_DROPPER_2 = 3456, 3457
TATTERNACK, STEELFORGE = 3433, 14350
QUARTER_MINUTE, QUARTER_MINUTE_SPAWN = 3448, 14450
THIRD_MARSHAL = 3435
THIRD_MARSHAL_SPAWNS = (14500, 14501, 14502)
UNREAD_MARSHAL, UNREAD_MARSHAL_SPAWN = 3436, 14600
NO_SPAWN_MARSHAL = 3490
GIVER_SPAWN = {
    893: STEELFORGE,
    650: QUARTER_MINUTE_SPAWN,
    895: THIRD_MARSHAL_SPAWNS[0],
    896: UNREAD_MARSHAL_SPAWN,
}


def item_quest(qid, **items):
    row = quest(qid, NORTHSHIRE, 24, min_level=17, title="Weapons of Choice")
    row.update(items)
    return row


def giver_row(qid, guid, entry, x, respawn, name="Marshal", role="start"):
    row = giver(qid, role, guid, entry, x, 0, name=name)
    row["respawn"] = respawn
    return row


def dead_giver_world():
    """Quest 893 (giver respawn 275, one spawn), a quarter-minute giver, a
    giver of three spawns, one whose respawn is unread and one whose giver has
    no spawn in the world at all, with 893's item rows."""
    quests = [
        item_quest(893, item1=BACKSTABBER, item_count1=1),
        quest(650, NORTHSHIRE, 24, kill=600, title="A Quarter-Minute Giver"),
        quest(895, NORTHSHIRE, 24, kill=601, title="A Giver Of Many Spawns"),
        quest(896, NORTHSHIRE, 24, kill=602, title="An Unread Respawn"),
        quest(990, NORTHSHIRE, 24, kill=603, title="A Giver With No Spawn"),
    ]
    givers = [
        giver_row(893, STEELFORGE, TATTERNACK, 0, 275, name="Tatternack Steelforge"),
        giver_row(
            893,
            STEELFORGE,
            TATTERNACK,
            0,
            275,
            name="Tatternack Steelforge",
            role="end",
        ),
        giver_row(
            650, QUARTER_MINUTE_SPAWN, QUARTER_MINUTE, 40, 25, name="A Quick Marshal"
        ),
        giver_row(
            650,
            QUARTER_MINUTE_SPAWN,
            QUARTER_MINUTE,
            40,
            25,
            name="A Quick Marshal",
            role="end",
        ),
        giver_row(895, 14500, THIRD_MARSHAL, 80, 275, name="A Third Marshal"),
        giver_row(895, 14501, THIRD_MARSHAL, 82, 275, name="A Third Marshal"),
        giver_row(895, 14502, THIRD_MARSHAL, 84, 275, name="A Third Marshal"),
        giver_row(
            895, 14500, THIRD_MARSHAL, 80, 275, name="A Third Marshal", role="end"
        ),
        giver_row(896, UNREAD_MARSHAL_SPAWN, UNREAD_MARSHAL, 120, 0),
        giver_row(896, UNREAD_MARSHAL_SPAWN, UNREAD_MARSHAL, 120, 0, role="end"),
    ]
    spawns = [
        spawn(STEELFORGE, TATTERNACK, 0, 0, level=30, name="Tatternack Steelforge"),
        spawn(QUARTER_MINUTE_SPAWN, QUARTER_MINUTE, 40, 0, name="A Quick Marshal"),
        spawn(14500, THIRD_MARSHAL, 80, 0, name="A Third Marshal"),
        spawn(14501, THIRD_MARSHAL, 82, 0, name="A Third Marshal"),
        spawn(14502, THIRD_MARSHAL, 84, 0, name="A Third Marshal"),
        spawn(UNREAD_MARSHAL_SPAWN, UNREAD_MARSHAL, 120, 0),
        spawn(3001, 600, 200, 0),
        spawn(3002, 601, 210, 0),
        spawn(3003, 602, 220, 0),
        spawn(3004, 603, 230, 0),
        spawn(3101, BACKSTABBER_DROPPER_1, 900, 0, name="Backstabber Dropper"),
        spawn(3102, BACKSTABBER_DROPPER_2, 920, 0, name="Backstabber Dropper"),
    ]
    loot = [
        {"item": BACKSTABBER, "entry": BACKSTABBER_DROPPER_1},
        {"item": BACKSTABBER, "entry": BACKSTABBER_DROPPER_2},
    ]
    starts = [
        started(893, TATTERNACK),
        started(650, QUARTER_MINUTE),
        started(895, THIRD_MARSHAL),
        started(896, UNREAD_MARSHAL),
        started(990, NO_SPAWN_MARSHAL),
    ]
    ends = [
        ended(893, TATTERNACK),
        ended(650, QUARTER_MINUTE),
        ended(895, THIRD_MARSHAL),
        ended(896, UNREAD_MARSHAL),
        ended(990, NO_SPAWN_MARSHAL),
    ]
    return questers.catalogue(quests, givers, spawns, loot, starts, ends)


def arrived_walk(guid=STEELFORGE, age=4, yards=9.8, name="Mirra"):
    """The quester's walk to its giver's spawn, arrived inside the take's
    reach (guildjobs.QUEST_ROW_REACH_YARDS is 20)."""
    return questers.Attempt(
        name,
        "walk-to-spawn creature:%d max:20000" % guid,
        "done",
        spawn=guid,
        arrived=True,
        walk_yards=yards,
        age_minutes=age,
    )


def dead_ask(qid=893, age=2, name="Mirra", giver=0, yards=9.8, walk=True):
    """A take the world refused with no living giver in reach while its result
    says it found none at all, and the walk that brought the quester there."""
    rows = [
        questers.Attempt(
            name,
            "take quest:%d" % qid,
            "error",
            reason=questers.GIVER_REACH_REFUSAL,
            giver=giver,
            age_minutes=age,
        )
    ]
    if walk:
        for guid in (
            (GIVER_SPAWN[qid],)
            if isinstance(GIVER_SPAWN.get(qid), int)
            else tuple(GIVER_SPAWN.get(qid, ()))
        ):
            rows.append(arrived_walk(guid=guid, age=age + 2, yards=yards, name=name))
    return rows


def worked_world():
    """The worked example alone (quest 893) and the no-spawn quest 990, so
    the rest of 893 is the only reason a pass does nothing."""
    quests = [
        item_quest(893, item1=BACKSTABBER, item_count1=1),
        quest(990, NORTHSHIRE, 24, title="A Giver With No Spawn"),
    ]
    givers = [
        giver_row(893, STEELFORGE, TATTERNACK, 0, 275, name="Tatternack Steelforge"),
        giver_row(
            893,
            STEELFORGE,
            TATTERNACK,
            0,
            275,
            name="Tatternack Steelforge",
            role="end",
        ),
    ]
    spawns = [
        spawn(STEELFORGE, TATTERNACK, 0, 0, level=30, name="Tatternack Steelforge"),
        spawn(3001, 600, 200, 0),
        spawn(3004, 603, 230, 0),
        spawn(3101, BACKSTABBER_DROPPER_1, 900, 0, name="Backstabber Dropper"),
        spawn(3102, BACKSTABBER_DROPPER_2, 920, 0, name="Backstabber Dropper"),
    ]
    loot = [
        {"item": BACKSTABBER, "entry": BACKSTABBER_DROPPER_1},
        {"item": BACKSTABBER, "entry": BACKSTABBER_DROPPER_2},
    ]
    starts = [started(893, TATTERNACK), started(990, NO_SPAWN_MARSHAL)]
    ends = [ended(893, TATTERNACK), ended(990, NO_SPAWN_MARSHAL)]
    return questers.catalogue(quests, givers, spawns, loot, starts, ends)


def northshire_mirra(**kw):
    return mirra(level=24, zone_id=NORTHSHIRE, x=0.0, **kw)


class TheRespawnWait(unittest.TestCase):
    """classquest.giver_dead_wait, over the worked example and its neighbours."""

    def setUp(self):
        self.cat = dead_giver_world()

    def test_the_worked_example_waits_the_respawn_rounded_up(self):
        self.assertEqual(classquest.giver_dead_wait(self.cat.quest(893)), 5)

    def test_a_quarter_minute_giver_waits_one_minute(self):
        self.assertEqual(classquest.giver_dead_wait(self.cat.quest(650)), 1)

    def test_a_giver_of_many_spawns_waits_the_soonest_spawn(self):
        self.assertEqual(classquest.giver_dead_wait(self.cat.quest(895)), 5)

    def test_an_unread_respawn_waits_nothing(self):
        self.assertEqual(classquest.giver_dead_wait(self.cat.quest(896)), 0)

    def test_a_giver_with_no_spawn_waits_nothing(self):
        self.assertEqual(classquest.giver_dead_wait(self.cat.quest(990)), 0)


class TheRead(unittest.TestCase):
    """attempts reads a take's giver field and a walk's arrival."""

    def take_row(self, result):
        return {
            "id": 1,
            "target_name": "Mirra",
            "command": "take quest:893",
            "source": "guildjobs:quester:Mirra",
            "status": "error",
            "result": result,
            "age": 2,
        }

    def walk_row(self, result):
        return {
            "id": 2,
            "target_name": "Mirra",
            "command": "walk-to-spawn creature:14350 max:20000",
            "source": "guildjobs:quester-walk:Mirra",
            "status": "done",
            "result": result,
            "age": 4,
        }

    def test_a_refused_take_reads_the_giver_it_found(self):
        rows = [
            self.take_row(
                '{"outcome":"refused","reason":"no giver of that quest in reach",'
                '"giver":0,"taker":0}'
            )
        ]
        (attempt,) = questers.attempts(rows)
        self.assertEqual(attempt.giver, 0)
        self.assertFalse(attempt.arrived)

    def test_a_refused_take_without_the_field_reads_no_giver(self):
        rows = [
            self.take_row(
                '{"outcome":"refused","reason":"no giver of that quest in reach"}'
            )
        ]
        (attempt,) = questers.attempts(rows)
        self.assertEqual(attempt.giver, -1)

    def test_an_arrived_walk_reads_its_yards(self):
        rows = [self.walk_row('{"outcome":"arrived","yards_now":9.8,"best_yards":9.8}')]
        (attempt,) = questers.attempts(rows)
        self.assertTrue(attempt.arrived)
        self.assertEqual(attempt.walk_yards, 9.8)

    def test_an_arrived_walk_without_yards_is_trusted(self):
        rows = [self.walk_row('{"outcome":"arrived","spawn":{"spawn":14350}}')]
        (attempt,) = questers.attempts(rows)
        self.assertTrue(attempt.arrived)
        self.assertEqual(attempt.walk_yards, -1.0)


class TheDeadAsks(unittest.TestCase):
    """giver_dead_asks: which refusals are dead windows."""

    def setUp(self):
        self.cat = dead_giver_world()

    def test_an_ask_behind_an_arrived_walk_is_a_dead_ask(self):
        tried = dead_ask(893, age=2)
        self.assertEqual(
            questers.giver_dead_asks("Mirra", tried, self.cat), {893: (1, 2)}
        )

    def test_an_ask_with_a_living_giver_out_of_reach_is_not(self):
        tried = dead_ask(893, age=2, giver=25)
        self.assertEqual(questers.giver_dead_asks("Mirra", tried, self.cat), {})

    def test_an_ask_without_a_walk_is_not(self):
        tried = dead_ask(893, age=2, walk=False)
        self.assertEqual(questers.giver_dead_asks("Mirra", tried, self.cat), {})

    def test_an_ask_behind_a_walk_that_stopped_out_of_reach_is_not(self):
        tried = dead_ask(893, age=2, yards=25.0)
        self.assertEqual(questers.giver_dead_asks("Mirra", tried, self.cat), {})

    def test_an_ask_of_another_quester_is_not(self):
        tried = dead_ask(893, age=2, name="Kellan")
        self.assertEqual(questers.giver_dead_asks("Mirra", tried, self.cat), {})

    def test_an_ask_of_a_giver_with_no_spawn_is_not(self):
        tried = dead_ask(990, age=2)
        self.assertEqual(questers.giver_dead_asks("Mirra", tried, self.cat), {})


class TheHold(unittest.TestCase):
    """take_held waits the respawn of a dead giver of any pace."""

    def setUp(self):
        self.cat = dead_giver_world()

    def test_the_worked_example_s_take_is_held(self):
        tried = dead_ask(893, age=2)
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset({893}))

    def test_a_quarter_minute_giver_s_take_is_held_for_its_minute(self):
        tried = dead_ask(650, age=0)
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset({650}))

    def test_a_giver_of_many_spawns_s_take_is_held(self):
        tried = dead_ask(895, age=2)
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset({895}))

    def test_an_unread_respawn_holds_nothing(self):
        tried = dead_ask(896, age=0)
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset())

    def test_a_refusal_with_a_living_giver_holds_nothing_fast(self):
        tried = dead_ask(650, age=0, giver=25)
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset())

    def test_the_hold_ends_when_the_ask_is_old_enough(self):
        tried = dead_ask(650, age=classquest.RESPAWN_CAP_MINUTES)
        self.assertEqual(questers.take_held("Mirra", tried, self.cat), frozenset())


class TheRest(unittest.TestCase):
    """giver_rests bounds the day: after DEAD_GIVER_ASKS_PER_DAY asks the quest
    rests, and it never rests before."""

    def setUp(self):
        self.cat = dead_giver_world()

    def asks(self, n, qid=893, name="Mirra"):
        return [a for m in range(n) for a in dead_ask(qid, age=5 * (m + 1), name=name)]

    def test_the_worked_example_rests_after_six_asks(self):
        self.assertEqual(
            questers.giver_rests("Mirra", self.asks(6), self.cat), frozenset({893})
        )

    def test_five_asks_rest_nothing(self):
        self.assertEqual(
            questers.giver_rests("Mirra", self.asks(5), self.cat), frozenset()
        )

    def test_asks_of_a_giver_with_no_spawn_never_rest_it(self):
        self.assertEqual(
            questers.giver_rests("Mirra", self.asks(9, qid=990), self.cat), frozenset()
        )

    def test_a_second_quest_rests_after_six_asks(self):
        self.assertEqual(
            questers.giver_rests("Mirra", self.asks(6, qid=650), self.cat),
            frozenset({650}),
        )

    def test_asks_of_another_quester_never_rest_it(self):
        """Kellan's dead-giver asks beside Mirra's own walks to the same spawn
        never rest Mirra's quest: the asks count for one quester alone."""
        rows = []
        for m in range(6):
            age = 5 * (m + 1)
            rows.append(dead_ask(893, age=age, name="Kellan", walk=False)[0])
            rows.append(arrived_walk(age=age + 2))
        self.assertEqual(questers.giver_rests("Mirra", rows, self.cat), frozenset())


class ThePass(unittest.TestCase):
    """Through `plan`: the ask never breaks the quest, the rest keeps it back
    with a plain reason, and the facts that stay facts still say themselves."""

    def setUp(self):
        self.cat = dead_giver_world()

    def test_the_worked_example_rests_for_the_day_and_never_breaks(self):
        tried = [a for m in range(6) for a in dead_ask(893, age=5 * (m + 1))]
        p = questers.plan(
            worked_world(), northshire_mirra(), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual([b.quest for b in p.broken if b.quest == 893], [])
        self.assertNotEqual(
            (p.move.kind if p.move else None, p.move and p.move.quest),
            (classquest.TAKE, 893),
        )
        self.assertIn("rest for the day", p.line)

    def test_five_asks_of_the_worked_example_still_ask_again(self):
        tried = [a for m in range(5) for a in dead_ask(893, age=5 * (m + 1))]
        p = questers.plan(
            self.cat, northshire_mirra(), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual([b.quest for b in p.broken if b.quest == 893], [])
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, 893))

    def test_three_dead_asks_of_a_quarter_minute_giver_do_not_break_it(self):
        tried = [a for m in range(3) for a in dead_ask(650, age=5 * (m + 1))]
        p = questers.plan(
            self.cat, northshire_mirra(), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual([b.quest for b in p.broken if b.quest == 650], [])

    def test_three_dead_asks_of_a_giver_of_many_spawns_do_not_break_it(self):
        tried = [a for m in range(3) for a in dead_ask(895, age=5 * (m + 1))]
        p = questers.plan(
            self.cat, northshire_mirra(), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual([b.quest for b in p.broken if b.quest == 895], [])

    def test_three_asks_that_found_the_giver_alive_but_far_still_break_it(self):
        tried = [a for m in range(3) for a in dead_ask(650, age=5 * (m + 1), giver=25)]
        p = questers.plan(
            self.cat, northshire_mirra(), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual([b.quest for b in p.broken if b.quest == 650], [650])
        self.assertTrue(
            [b for b in p.broken if b.quest == 650][0].reason.startswith(
                questers.REFUSED_TAKE
            )
        )

    def test_three_asks_without_a_walk_behind_them_still_break_it(self):
        tried = [
            a for m in range(3) for a in dead_ask(650, age=5 * (m + 1), walk=False)
        ]
        p = questers.plan(
            self.cat, northshire_mirra(), questers.Clock(), 0.0, tried=tried
        )
        self.assertEqual([b.quest for b in p.broken if b.quest == 650], [650])
        self.assertTrue(
            [b for b in p.broken if b.quest == 650][0].reason.startswith(
                questers.REFUSED_TAKE
            )
        )

    def test_a_giver_with_no_spawn_says_its_own_fact(self):
        tried = [a for m in range(3) for a in dead_ask(893, age=5 * (m + 1))]
        p = questers.plan(
            self.cat, northshire_mirra(), questers.Clock(), 0.0, tried=tried
        )
        self.assertIn(990, [b.quest for b in p.broken])
        (found,) = [b for b in p.broken if b.quest == 990]
        self.assertEqual(found.reason, "the quest giver is not in the world")


if __name__ == "__main__":
    unittest.main()
