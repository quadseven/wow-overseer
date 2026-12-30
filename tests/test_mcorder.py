"""The Molten Core first-kill order that writes itself (mcorder.py).

What these pin:

  1. QUORUM MET, ORDER. Eligible seats at the quorum write the order.
  2. SHORT NAMES THE ROLE. One tank short says tanks, with the count.
  3. WAITS NAME WHAT IS AHEAD. A running campaign, an open Molten Core order
     or an order that ended inside its time box all wait.
  4. THE BRIDGE SEAM. With the flag off nothing is written; with it on
     the pass writes one first-kill queue row and no seat or job.
  5. OFF SAYS SO (#3734). With the flag off the queue's own pass logs, once
     per change per family, that the switch is why no order is written and what
     mcorder.decide would answer with it on; it reads and never writes.
  6. ONLY SEATS THAT CAN WALK THERE. A seat on another continent than the door
     does not count when an order is written or started, and never puts a
     started one back.
  7. IT ENDS. A started self-order ends by the Upper Spire's rule, before the
     hold reads it; a person's order does not.
"""

import ast
import asyncio
import contextlib
import functools
import textwrap
import time
import types
import unittest

from test_raidfirstkill import _fourteen, _lineup, _rows
from test_raidrun import BRIDGE, _function

import test_attunestep

import attunestep
import campaignplan
import campaignqueue
import jobs
import mcorder
import nowstatus
import raidrun
import spirerun

NOW = 1_000_000.0
QUORUM = (14, 2, 3)
# raidrun as the bridge's passes read it, at this file's quorum, so a roster
# formed at QUORUM is gated at the same numbers.
AT_QUORUM = types.SimpleNamespace(
    first_kill_quorum=lambda: QUORUM, RUNS_PER_ORDER=raidrun.RUNS_PER_ORDER
)


def roster(drop_tank=False):
    lineup = _lineup()
    eligible = set(_fourteen(lineup))
    if drop_tank:
        tank = next(
            m["name"]
            for g in lineup["groups"]
            for m in g["members"]
            if m["role"] == "tank" and m["name"] in eligible
        )
        eligible.discard(tank)
    return raidrun.first_kill_roster(
        "moltencore", lineup, _rows(lineup, eligible), QUORUM
    )


def seat_names(lineup=None):
    lineup = lineup or _lineup()
    return [m["name"] for g in lineup["groups"] for m in g["members"]]


def ready(at_cap=None, maps=None):
    """The approved seats' levels: `at_cap` names at 60 (all when None), the
    rest at 59. `maps` is name -> the map the seat's row holds."""
    names = seat_names()
    capped = set(names if at_cap is None else at_cap)
    return mcorder.Readiness.read(
        [
            {"name": n, "level": 60 if n in capped else 59, "map": (maps or {}).get(n)}
            for n in names
        ]
    )


ALL = ready()


def row(id_, keyword, status, position, source="overseer:campaign"):
    return {
        "id": id_,
        "keyword": keyword,
        "status": status,
        "position": position,
        "source": source,
    }


class TheDecision(unittest.TestCase):
    def test_quorum_met_orders(self):
        got = mcorder.decide([], None, NOW, roster(), QUORUM, ALL)
        self.assertEqual(mcorder.ORDER, got.action)
        self.assertEqual(0, got.slot.position)

    def test_one_tank_short_is_short_and_names_the_role(self):
        got = mcorder.decide([], None, NOW, roster(drop_tank=True), QUORUM, ALL)
        self.assertEqual(mcorder.SHORT, got.action)
        self.assertIn("1 tanks", got.line)
        self.assertIn("1 seats", got.line)
        self.assertNotIn("healers", got.line)

    def test_a_running_campaign_waits_and_is_named(self):
        rows = [row(1, "uldaman", "active", 0)]
        got = mcorder.decide(rows, None, NOW, roster(), QUORUM, ALL)
        self.assertEqual(mcorder.WAIT, got.action)
        self.assertIn("uldaman", got.line)

    def test_an_open_order_waits(self):
        rows = [row(1, "moltencore", "queued", 0, mcorder.SOURCE)]
        got = mcorder.decide(rows, None, NOW, roster(), QUORUM, ALL)
        self.assertEqual(mcorder.WAIT, got.action)

    def test_an_order_that_ended_inside_the_time_box_waits(self):
        last = spirerun.Last(NOW - 3600, False)
        got = mcorder.decide([], last, NOW, roster(), QUORUM, ALL)
        self.assertEqual(mcorder.WAIT, got.action)
        self.assertIn("did not clear", got.line)
        later = spirerun.Last(NOW - spirerun.AFTER_FAILURE_SECONDS - 1, False)
        self.assertEqual(
            mcorder.ORDER, mcorder.decide([], later, NOW, roster(), QUORUM, ALL).action
        )

    def test_the_quorum_met_with_nobody_at_sixty_is_short_and_names_it(self):
        got = mcorder.decide([], None, NOW, roster(), QUORUM, ready(at_cap=[]))
        self.assertEqual(mcorder.SHORT, got.action)
        self.assertIsNone(got.slot)
        self.assertIn("Molten Core waits: 0 of 40 at level 60", got.line)
        self.assertIn("short by 14 seats, 2 tanks, 3 healers", got.line)

    def test_the_gate_counts_only_seats_at_sixty(self):
        lineup = _lineup()
        fourteen = sorted(_fourteen(lineup))
        self.assertEqual("", mcorder.gate(lineup, ready(at_cap=fourteen), QUORUM))
        under = mcorder.gate(lineup, ready(at_cap=fourteen[1:]), QUORUM)
        self.assertIn("13 of 40 at level 60", under)
        self.assertIn("short by 1 seats", under)

    def test_the_gate_never_counts_attunement(self):
        # acore_world.dungeon_access_template id 24 (map 409) asks only
        # min_level 50 and dungeon_access_requirements has no row for it: the
        # realm asks no attunement and no key for Molten Core.
        line = mcorder.gate(_lineup(), ready(at_cap=[]), QUORUM)
        self.assertNotIn("attun", line.lower())
        self.assertFalse(hasattr(mcorder, "ATTUNED_SQL"))

    def test_the_flag_is_off_unless_set(self):
        self.assertFalse(mcorder.enabled({}))
        self.assertFalse(mcorder.enabled({mcorder.ENV: "0"}))
        self.assertTrue(mcorder.enabled({mcorder.ENV: "1"}))

    def test_the_order_row_is_a_first_kill_row(self):
        self.assertIn("first_kill", mcorder.ORDER_SQL)
        self.assertIn("first_kill", campaignqueue.FIRST_KILL_INSERT_SQL)


def own(status, id_=263, position=0):
    return dict(
        row(id_, "moltencore", status, position, mcorder.SOURCE),
        runs_wanted=1,
        first_kill=1,
    )


GAP = "Molten Core waits: 0 of 40 at level 60; short by 14 seats at level 60"


def seen(rows, hold):
    """The family's queue as every reader sees it once the hold ran: a
    put-back order is queued, and the bridge's filter (mcorder.held) leaves
    a parked one out."""
    parked = {hold.row_id: "Grug"} if hold.parked else {}
    after = [
        dict(r, status="queued") if hold.put_back and r["id"] == hold.row_id else r
        for r in rows
    ]
    return [r for r in after if not mcorder.held(r, parked, True)]


class TheHold(unittest.TestCase):
    """An order the raid cannot enter yields the family; it never ends."""

    def test_an_active_order_that_cannot_enter_goes_back_to_queued(self):
        got = mcorder.standing([own("active")], GAP)
        self.assertEqual((263, True, True), (got.row_id, got.put_back, got.parked))
        self.assertIn("0 of 40 at level 60", got.line)
        self.assertIn("status = 'queued'", mcorder.YIELD_SQL)
        self.assertNotIn("cancelled", mcorder.YIELD_SQL)
        self.assertIn("status = 'active'", mcorder.YIELD_SQL)

    def test_the_planner_then_offers_the_family_its_next_run(self):
        rows = [own("active")]
        leader = {"dungeon_runs_done": 0, "job": "raid:moltencore"}
        self.assertEqual("", campaignplan.due(rows, leader, []).reason)
        held = seen(rows, mcorder.standing(rows, GAP))
        self.assertEqual([], held)
        self.assertEqual(
            "the queue is empty", campaignplan.due(held, leader, []).reason
        )

    def test_the_planner_pass_then_walks_the_family_to_its_attunement(self):
        # _plan_campaigns runs the attunement step first. Before the hold it
        # waited on the order, standing active, and the raid job; after it,
        # with the queue free and the job back to quest, the step walks the
        # family to Lothos Riftwaker and holds the planner for that walk.
        family = [test_attunestep.member(n) for n in test_attunestep.FAMILY]
        rows = [own("active")]
        leader = {"dungeon_runs_done": 0}
        due = bool(campaignplan.due(rows, leader, []).reason)
        before = attunestep.step(
            test_attunestep.facts(family, due=due, job="raid:moltencore")
        )
        self.assertEqual(attunestep.WAIT, before.verdict)
        held = seen(rows, mcorder.standing(rows, GAP))
        due = bool(campaignplan.due(held, leader, []).reason)
        after = attunestep.step(test_attunestep.facts(family, due=due, job="quest"))
        self.assertEqual(attunestep.GO, after.verdict)
        self.assertTrue(after.hold_planner)
        self.assertIn("Lothos Riftwaker", after.line)

    def test_a_queued_order_behind_it_moves_up_while_the_raid_waits(self):
        rows = [
            own("queued"),
            row(295, "upperblackrockspire", "queued", 1, spirerun.SOURCE),
        ]
        got = mcorder.standing(rows, GAP)
        self.assertFalse(got.put_back)
        self.assertEqual([295], [r["id"] for r in seen(rows, got)])

    def test_it_returns_by_itself_once_the_raid_can_enter(self):
        got = mcorder.standing([own("queued")], "")
        self.assertFalse(got.parked)
        self.assertEqual(1, len(seen([own("queued")], got)))

    def test_once_it_can_enter_it_moves_behind_the_running_entry(self):
        spire = dict(
            row(295, "upperblackrockspire", "active", 1, spirerun.SOURCE), runs_wanted=1
        )
        rows = [own("queued"), spire]
        got = mcorder.standing(rows, "")
        self.assertFalse(got.parked)
        self.assertEqual(2, got.move_to)
        self.assertIn("upperblackrockspire", got.line)
        # Then the planner chains nothing after the running entry, and the
        # queue starts the order when that entry is done.
        moved = [rows[1], dict(rows[0], position=2)]
        leader = {"dungeon_runs_done": 1, "job": "dungeon:upperblackrockspire"}
        self.assertEqual("", campaignplan.due(moved, leader, []).reason)
        self.assertEqual(263, campaignqueue.step(moved, leader).start)
        self.assertIsNone(mcorder.standing(moved, "").move_to)

    def test_the_queue_line_says_a_held_order_waits_for_the_door(self):
        line = campaignqueue.progress_line([own("queued")], 0)
        self.assertEqual("Molten Core 1 (starts once the raid can enter)", line)
        self.assertNotIn("starting", line)

    def test_a_restart_holds_every_queued_order_until_the_hold_has_read(self):
        self.assertTrue(mcorder.held(own("queued"), {}, False))
        self.assertFalse(mcorder.held(own("queued"), {}, True))
        self.assertTrue(mcorder.held(own("queued"), {263: "Grug"}, True))
        self.assertFalse(mcorder.held(own("active"), {}, False))
        typed = dict(own("queued"), source=campaignqueue.SOURCE)
        self.assertFalse(mcorder.held(typed, {}, False))

    def test_a_started_order_is_not_put_back_for_a_raider_logging_off(self):
        # Fourteen seats at the quorum, one tank offline: the formed roster
        # is short, the approved lineup is not.
        args = (roster(drop_tank=True), _lineup(), ALL, QUORUM)
        self.assertEqual("", mcorder.hold_gate([own("active")], *args))
        self.assertIn("short by", mcorder.hold_gate([own("queued")], *args))

    def test_a_persons_order_is_never_touched(self):
        typed = dict(own("active"), source=campaignqueue.SOURCE)
        got = mcorder.standing([typed], GAP)
        self.assertEqual((0, False, False), (got.row_id, got.put_back, got.parked))


def of_role(role, names=None):
    """The approved seats of `role`, in lineup order, among `names`."""
    return [
        m["name"]
        for g in _lineup()["groups"]
        for m in g["members"]
        if m["role"] == role and (names is None or m["name"] in names)
    ]


# Map ids from Map.dbc: 1 is Kalimdor and 0 the Eastern Kingdoms, where the door
# stands. Blackrock Depths (230) and Scholomance (289) open on 0, Dire Maul
# (429) on 1.
KALIMDOR = 1


def one_tank_and_one_healer_overseas():
    """The fourteen eligible seats are the quorum; two of them are away."""
    fourteen = _fourteen(_lineup())
    away = [of_role("tank", fourteen)[0], of_role("healer", fourteen)[0]]
    return ready(maps={n: KALIMDOR for n in away})


class TheDoorsContinent(unittest.TestCase):
    def test_seats_overseas_leave_the_raid_short_and_are_counted_by_role(self):
        got = mcorder.decide(
            [], None, NOW, roster(), QUORUM, one_tank_and_one_healer_overseas()
        )
        self.assertEqual(mcorder.SHORT, got.action)
        self.assertIn("short by 2 seats, 1 tanks, 1 healers at level 60", got.line)
        self.assertIn(
            "on another continent than the door: 2 seats, 1 tanks, 1 healers", got.line
        )

    def test_a_role_is_named_when_as_many_as_it_needs_are_overseas(self):
        # The case that starves a raid most plainly: every tank is away, and
        # they alone would meet the quorum's tanks.
        tanks = of_role("tank")
        line = mcorder.gate(
            _lineup(),
            ready(maps=dict.fromkeys(tanks, KALIMDOR)),
            (1, len(tanks), 1),
        )
        self.assertIn("short by %d tanks" % len(tanks), line)
        self.assertTrue(
            line.endswith("%d seats, %d tanks" % (len(tanks), len(tanks))), line
        )

    def test_only_a_short_role_is_named_overseas(self):
        # Every tank but one is away, and one healer: tanks are short, healers
        # and seats are not.
        tanks, healers = of_role("tank")[1:], of_role("healer")[:1]
        line = mcorder.gate(
            _lineup(), ready(maps=dict.fromkeys(tanks + healers, KALIMDOR)), QUORUM
        )
        self.assertIn("short by 1 tanks at level 60", line)
        self.assertTrue(
            line.endswith(
                "than the door: %d seats, %d tanks" % (len(tanks) + 1, len(tanks))
            ),
            line,
        )

    def test_a_seat_in_a_dungeon_is_where_its_entrance_is(self):
        seat = sorted(_fourteen(_lineup()))[0]
        for map_id, counts in (
            (0, True),
            (230, True),
            (289, True),
            (409, True),
            (429, False),
            (KALIMDOR, False),
            # Not read, or no known continent: counted as before.
            (None, True),
            (9999, True),
        ):
            with self.subTest(map_id=map_id):
                line = mcorder.gate(roster().lineup, ready(maps={seat: map_id}), QUORUM)
                self.assertEqual(counts, line == "", line)

    def test_a_seat_that_wanders_off_never_puts_a_started_order_back(self):
        args = (roster(), roster().lineup, one_tank_and_one_healer_overseas(), QUORUM)
        self.assertIn("another continent", mcorder.hold_gate([own("queued")], *args))
        self.assertEqual("", mcorder.hold_gate([own("active")], *args))

    def test_the_bridge_parks_a_queued_order_and_leaves_a_started_one(self):
        read = (roster(), roster().lineup, one_tank_and_one_healer_overseas())
        for status, held_ids in (("queued", {263: "Grug"}), ("active", {})):
            with self.subTest(status=status):
                run, parked, sql, moves = load_hold(read)
                run("Grug", {"names": ["Grug"]}, [own(status)])
                self.assertEqual(([], [], held_ids), (sql, moves, parked))

    def test_the_bridge_writes_no_order_while_the_quorum_is_overseas(self):
        run, sql = load_pass(True, roster(), one_tank_and_one_healer_overseas())
        self.assertFalse(run("Grug", {"names": ["Grug"]}, []))
        self.assertEqual([], [t for t, _ in sql if t.startswith("INSERT")])


# The Upper Spire's rule as docs/OPERATIONS.md states it: a clear, two failed
# door walks, or four hours.
FOUR_HOURS = 4 * 3600
OVER = {
    "cleared": {"cleared": 1, "age": 60, "restages": 0},
    "door walk 2 times": {"cleared": 0, "age": 60, "restages": 2},
    "ceiling": {"cleared": 0, "age": FOUR_HOURS, "restages": 0},
}
UNDER_WAY = {"cleared": 0, "age": FOUR_HOURS - 1, "restages": 1}


def load_hold_pass(rows, standing, read):
    """bridge._mc_hold over the real _mc_end_family and _mc_hold_family;
    `standing` is the STANDING_SQL row. Returns what it ran."""
    sql, moves, released = [], [], []

    class Cursor:
        rowcount = 1

        def execute(self, text, args=()):
            sql.append((text, args))

        def fetchone(self):
            return standing

    class Conn:
        def cursor(self):
            return contextlib.nullcontext(Cursor())

    class Log:
        def info(self, *a, **k):
            pass

        warning = exception = info

    namespace = {
        "asyncio": asyncio,
        "pymysql": types.SimpleNamespace(
            err=types.SimpleNamespace(MySQLError=RuntimeError)
        ),
        "mcorder": mcorder,
        "raidrun": AT_QUORUM,
        "campaignqueue": campaignqueue,
        "jobs": jobs,
        "time": time,
        "log": Log(),
        "_MC_HOLD_SAID": {},
        "_MC_HOLD_READ": [False],
        "_MC_PARKED": {},
        "_connect": lambda: contextlib.nullcontext(Conn()),
        "_fetch_queue_rows": lambda parked=False: [
            dict(r, family="Grug") for r in rows
        ],
        "_mc_roster": lambda family, names: read,
        "_apply_queue_move": lambda move, names, family: moves.append(move) or move.why,
        "_prof_loop_release_after_mc": released.append,
    }
    source = _bridge_source(
        "_mc_hold_say", "_mc_end_family", "_mc_hold_family", "_mc_hold"
    )
    exec(compile(source, "bridge.py", "exec"), namespace)  # noqa: S102 - bridge.py's own source
    asyncio.run(namespace["_mc_hold"](None, {"Grug": {"names": ["Grug"]}}, set()))
    return sql, moves, released


class TheOrderEnds(unittest.TestCase):
    def test_it_ends_by_the_upper_spires_rule_and_names_molten_core(self):
        for said, standing in OVER.items():
            with self.subTest(said=said):
                move = mcorder.ending([own("active")], standing)
                self.assertEqual((263, True), (move.finish, move.quest))
                self.assertEqual("raid:moltencore", move.released_raid_job)
                self.assertIn("the Molten Core run is over", move.why)
                self.assertIn(said, move.why)
        self.assertIsNone(mcorder.ending([own("active")], UNDER_WAY))

    def test_only_its_own_started_order_ends(self):
        typed = dict(own("active"), source=campaignqueue.SOURCE)
        for standing in OVER.values():
            self.assertIsNone(mcorder.ending([typed], standing))
            self.assertIsNone(mcorder.ending([own("queued")], standing))
            self.assertIsNotNone(mcorder.ending([own("active")], standing))

    def test_the_bridge_ends_it_before_the_hold_can_put_it_back(self):
        # Nobody is at 60, so the hold alone would put the order back, which
        # clears started_at and with it the ceiling.
        nobody = (roster(), _lineup(), ready(at_cap=[]))
        for said, standing in OVER.items():
            with self.subTest(said=said):
                sql, moves, released = load_hold_pass([own("active")], standing, nobody)
                self.assertEqual([(mcorder.STANDING_SQL, (263,))], sql)
                self.assertEqual([263], [m.finish for m in moves])
                self.assertEqual(["Grug"], released)

    def test_the_bridge_holds_an_order_still_under_way(self):
        nobody = (roster(), _lineup(), ready(at_cap=[]))
        sql, moves, released = load_hold_pass([own("active")], UNDER_WAY, nobody)
        self.assertEqual([mcorder.STANDING_SQL, mcorder.YIELD_SQL], [t for t, _ in sql])
        self.assertEqual(([0], []), ([m.finish for m in moves], released))

    def test_the_bridge_ends_the_self_order_and_never_a_typed_one(self):
        ready_raid = (roster(), _lineup(), ALL)
        typed = dict(own("active"), source=campaignqueue.SOURCE)
        self.assertEqual(
            ([], [], []), load_hold_pass([typed], OVER["ceiling"], ready_raid)
        )
        _, moves, _ = load_hold_pass([own("active")], OVER["ceiling"], ready_raid)
        self.assertEqual([263], [m.finish for m in moves])


def load_hold(read, parked=None):
    """bridge._mc_hold_family over a fake cursor; `read` is what _mc_roster
    answers."""
    source = "\n\n".join(
        ast.get_source_segment(BRIDGE, _function(name))
        for name in ("_mc_hold_say", "_mc_hold_family")
    )
    sql, moves = [], []

    class Cursor:
        rowcount = 1

        def execute(self, text, args=()):
            sql.append((text, args))

    class Conn:
        def cursor(self):
            return contextlib.nullcontext(Cursor())

    class Log:
        def info(self, *a, **k):
            pass

        warning = info

    namespace = {
        "mcorder": mcorder,
        "raidrun": AT_QUORUM,
        "campaignqueue": campaignqueue,
        "jobs": jobs,
        "time": time,
        "log": Log(),
        "_MC_HOLD_SAID": {},
        "_MC_PARKED": {} if parked is None else parked,
        "_connect": lambda: contextlib.nullcontext(Conn()),
        "_mc_roster": lambda family, names: read,
        "_apply_queue_move": lambda move, names, family: moves.append(move) or "",
    }
    exec(compile(source, "bridge.py", "exec"), namespace)  # noqa: S102 - bridge.py's own source
    return namespace["_mc_hold_family"], namespace["_MC_PARKED"], sql, moves


class TheHoldInTheBridge(unittest.TestCase):
    def test_an_active_order_nobody_can_enter_is_put_back_and_parked(self):
        read = (roster(), _lineup(), ready(at_cap=[]))
        run, parked, sql, moves = load_hold(read)
        run("Grug", {"names": ["Grug"]}, [own("active")])
        self.assertEqual([(mcorder.YIELD_SQL, (263, mcorder.SOURCE))], sql)
        self.assertFalse(any("cancelled" in t for t, _ in sql))
        self.assertEqual([True], [m.quest for m in moves])
        # The order no longer stands, so the job it wrote goes with it.
        self.assertEqual(["raid:moltencore"], [m.released_raid_job for m in moves])
        self.assertEqual({263: "Grug"}, parked)

    def test_an_order_that_can_enter_is_unparked_and_untouched(self):
        run, parked, sql, moves = load_hold((roster(), _lineup(), ALL), {263: "Grug"})
        run("Grug", {"names": ["Grug"]}, [own("queued")])
        self.assertEqual(([], [], {}), (sql, moves, parked))

    def test_an_order_that_can_enter_moves_behind_the_running_entry(self):
        run, parked, sql, _ = load_hold((roster(), _lineup(), ALL), {263: "Grug"})
        spire = row(295, "upperblackrockspire", "active", 1, spirerun.SOURCE)
        run("Grug", {"names": ["Grug"]}, [own("queued"), spire])
        self.assertEqual([(mcorder.MOVE_SQL, (2, 263, mcorder.SOURCE))], sql)
        self.assertEqual({}, parked)

    def test_a_family_with_no_order_left_drops_its_parked_row(self):
        run, parked, sql, _ = load_hold(None, {263: "Grug", 264: "Zug"})
        run("Grug", {"names": ["Grug"]}, [])
        self.assertEqual(({264: "Zug"}, []), (parked, sql))


def load_pass(enabled, rows_of_roster, ready_of=ALL):
    source = "\n\n".join(
        ast.get_source_segment(BRIDGE, _function(name))
        for name in ("_mc_say", "_mc_decide", "_mc_family")
    )
    sql = []

    class Cursor:
        rowcount = 1

        def execute(self, text, args=()):
            sql.append((text, args))

        def fetchone(self):
            return None

    class Conn:
        def cursor(self):
            return contextlib.nullcontext(Cursor())

    class Log:
        def info(self, *a, **k):
            pass

        warning = info

    on = types.SimpleNamespace(
        enabled=lambda: enabled,
        waiting=mcorder.waiting,
        decide=mcorder.decide,
        off_line=mcorder.off_line,
        Decision=mcorder.Decision,
        SHORT=mcorder.SHORT,
        WAIT=mcorder.WAIT,
        LAST_SQL=mcorder.LAST_SQL,
        ORDER_SQL=mcorder.ORDER_SQL,
        KEYWORD=mcorder.KEYWORD,
        SOURCE=mcorder.SOURCE,
        ORDER=mcorder.ORDER,
    )
    namespace = {
        "mcorder": on,
        "spirerun": spirerun,
        "raidrun": AT_QUORUM,
        "campaignqueue": campaignqueue,
        "time": time,
        "log": Log(),
        "_MC_SAID": {},
        "_connect": lambda: contextlib.nullcontext(Conn()),
        "_mc_roster": lambda family, names: (rows_of_roster, _lineup(), ready_of),
    }
    exec(compile(source, "bridge.py", "exec"), namespace)  # noqa: S102 - bridge.py's own source
    return namespace["_mc_family"], sql


class TheBridgeSeam(unittest.TestCase):
    def test_flag_off_writes_nothing_even_when_the_raid_is_ready(self):
        run, sql = load_pass(False, roster())
        self.assertFalse(run("Grug", {"names": ["Grug"]}, []))
        self.assertEqual([mcorder.LAST_SQL], [text for text, _ in sql])

    def test_flag_on_writes_one_first_kill_row_and_no_seat_or_job(self):
        run, sql = load_pass(True, roster())
        self.assertTrue(run("Grug", {"names": ["Grug"]}, []))
        writes = [(t, a) for t, a in sql if t.startswith("INSERT")]
        self.assertEqual(1, len(writes))
        text, args = writes[0]
        self.assertIn("overseer_dungeon_queue", text)
        self.assertIn("first_kill", text)
        self.assertEqual("moltencore", args[2])
        self.assertFalse(any("overseer_raid_seat" in t for t, _ in sql))

    def test_flag_on_but_short_writes_nothing(self):
        run, sql = load_pass(True, roster(drop_tank=True))
        self.assertFalse(run("Grug", {"names": ["Grug"]}, []))
        self.assertEqual([], [t for t, _ in sql if t.startswith("INSERT")])

    def test_flag_on_quorum_met_but_nobody_at_sixty_writes_nothing(self):
        run, sql = load_pass(True, roster(), ready(at_cap=[]))
        self.assertFalse(run("Grug", {"names": ["Grug"]}, []))
        self.assertEqual([], [t for t, _ in sql if t.startswith("INSERT")])


# The two guilds' pending queue as the dev realm held it on 2026-12-21 at
# 22:27 UTC (#3734), with the self-order off since 2026-12-06.
RECORDED = {
    "Grug": [row(344, "blackrock-depths", "active", 0, "overseer:planner")],
    "Zug": [
        row(333, "dire-maul-west-north", "active", 0, "overseer:planner"),
        row(342, "ubrs", "queued", 1, spirerun.SOURCE),
    ],
}
FAMS = {"Grug": {"names": ["Grug"]}, "Zug": {"names": ["Zug"]}}


OFF = "the self-order is off (RAID_MC_SELF_ORDER), so no order is written; if on: "


@functools.cache
def _bridge_source(*names):
    """The named bridge functions' source, dedented; bridge.py parsed once."""
    found = {
        node.name: ast.get_source_segment(BRIDGE, node, padded=True)
        for node in ast.walk(ast.parse(BRIDGE))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in names
    }
    return "\n\n".join(textwrap.dedent(text) for text in found.values())


def load_queue_pass(enabled, last=None, seats=None, levels=ALL, parked=None):
    """bridge._mc_pass, the queue's entry point for the self-order, over the
    real _mc_family, _mc_say and mcorder.decide. `last` is the LAST_SQL row."""
    said, sql = [], []

    class Cursor:
        rowcount = 1

        def execute(self, text, args=()):
            sql.append(text)

        def fetchone(self):
            return last

    class Conn:
        def cursor(self):
            return contextlib.nullcontext(Cursor())

    class Log:
        def info(self, text, *args):
            said.append(text % args)

        warning = exception = info

    switched = types.SimpleNamespace(**vars(mcorder))
    switched.enabled = lambda: enabled
    namespace = {
        "asyncio": asyncio,
        "pymysql": types.SimpleNamespace(
            err=types.SimpleNamespace(MySQLError=RuntimeError)
        ),
        "mcorder": switched,
        "spirerun": spirerun,
        "raidrun": AT_QUORUM,
        "campaignqueue": campaignqueue,
        "time": time,
        "log": Log(),
        "_MC_SAID": {},
        "_MC_PARKED": dict(parked or {}),
        "_connect": lambda: contextlib.nullcontext(Conn()),
        "_mc_roster": lambda family, names: (seats or roster(), _lineup(), levels),
    }
    source = _bridge_source("_mc_say", "_mc_decide", "_mc_family", "_mc_pass")
    exec(compile(source, "bridge.py", "exec"), namespace)  # noqa: S102 - bridge.py's own source

    def run(pending, fams=FAMS):
        return asyncio.run(namespace["_mc_pass"](None, pending, fams))

    return run, said, sql


GRUG = {"Grug": FAMS["Grug"]}


class TheSwitchIsOff(unittest.TestCase):
    def test_the_recorded_queues_name_the_switch_and_the_campaign_ahead(self):
        run, said, _ = load_queue_pass(False)
        self.assertFalse(run(RECORDED))
        self.assertEqual(
            [
                "moltencore: Grug's family: "
                + OFF
                + "waits behind blackrock-depths (active)",
                "moltencore: Zug's family: "
                + OFF
                + "waits behind dire-maul-west-north (active), ubrs (queued)",
            ],
            said,
        )

    def test_an_empty_queue_names_the_quorum_gap(self):
        run, said, _ = load_queue_pass(False, levels=ready(at_cap=[]))
        self.assertFalse(run({}, GRUG))
        self.assertEqual(1, len(said))
        self.assertIn(OFF + "Molten Core waits: 0 of 40 at level 60; short by", said[0])

    def test_a_ready_raid_is_never_ordered_while_it_is_off(self):
        # The same ready raid is ordered with the switch on, so it is the
        # switch alone that holds it here.
        run, said, sql = load_queue_pass(False)
        self.assertFalse(run({}, GRUG))
        self.assertEqual(
            ["moltencore: Grug's family: " + OFF + "the raid is ordered now"], said
        )
        self.assertTrue(sql)
        self.assertTrue(all(text.startswith("SELECT") for text in sql), sql)
        on, _, sql_on = load_queue_pass(True)
        self.assertTrue(on({}, GRUG))
        self.assertIn(mcorder.ORDER_SQL, sql_on)

    def test_the_reason_is_said_once_per_change(self):
        run, said, _ = load_queue_pass(False)
        run(RECORDED)
        run(RECORDED)
        self.assertEqual(2, len(said))
        run({"Zug": RECORDED["Zug"]})
        self.assertEqual(3, len(said))
        self.assertIn("Grug's family", said[2])

    def test_a_parked_order_keeps_the_holds_own_line(self):
        run, said, sql = load_queue_pass(False, parked={264: "Grug"})
        run({}, GRUG)
        self.assertEqual([], said)
        self.assertEqual([], sql)

    def test_the_family_tile_does_not_show_it_as_a_raid_being_prepared(self):
        run, said, _ = load_queue_pass(False, levels=ready(at_cap=[]))
        run({}, GRUG)
        self.assertEqual([], nowstatus.classify(said[0]))


class AReplacedOrder(unittest.TestCase):
    """Rows 263 and 264 were cancelled on 2026-12-06 by a person's new queue
    (`replaced` read 1), which is a replace and not a stop (spirerun.Last)."""

    def order_ended(self, replaced):
        two_days_ago = time.time() - 2 * 86400
        return {
            "id": 264,
            "status": "cancelled",
            "finished_at": two_days_ago,
            "cleared": 0,
            "replaced": replaced,
        }

    def test_a_replaced_order_waits_a_day_and_not_a_week(self):
        run, _, sql = load_queue_pass(True, last=self.order_ended(1))
        self.assertTrue(run({}, GRUG))
        self.assertIn(mcorder.ORDER_SQL, sql)

    def test_a_persons_stop_still_holds_for_a_week(self):
        run, said, sql = load_queue_pass(True, last=self.order_ended(0))
        self.assertFalse(run({}, GRUG))
        self.assertNotIn(mcorder.ORDER_SQL, sql)
        self.assertIn("cancelled by a person", said[0])


if __name__ == "__main__":
    unittest.main()
