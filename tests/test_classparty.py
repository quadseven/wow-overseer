"""A filled class quest ask forms a party, walks it to the objective and ends it
(classparty.py, and the bridge's _run_class_party that follows the rows).

The rows are quadseven/mod-overseer#866's: `party-up` (kind guild), `party-walk`
(kind job) and `party-disband` (kind guild), their answers read as the module
words them.
"""

import asyncio
import datetime
import importlib.util
import json
import sys
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import classask
    import classhunt
    import classparty
    import classquest
    import guildroute
    import guildsocial as gs
    from test_classask import (
        CAVE,
        NEAR,
        friends,
        helps_of,
        mates,
        qask,
    )
    from test_classquest import LIZARD, givers, qrow
    from test_guildsocial import NOW, yes
    from test_guildsocial_bridge import bridge

SPOT = classquest.Spawn(9, 3130, 1, -240.0, -4100.0, "Lizard")


def answer(status, why="", phase="", detail=""):
    body = {}
    if phase:
        body["phase"] = phase
    if why:
        body["why"] = why
    return {"status": status, "detail": detail, "result": json.dumps(body)}


FORMED = answer("applied", phase="formed")


class TheUpAnswer(unittest.TestCase):
    def judge(self, status, why="", phase="", detail=""):
        row = answer(status, why, phase, detail)
        return classparty.judge_up(
            "Bigzug", row["status"], row["detail"], row["result"]
        )

    def test_a_formed_party(self):
        self.assertEqual(self.judge("applied", phase="formed").state, classparty.FORMED)

    def test_applied_without_a_formed_party_is_not_trusted(self):
        self.assertEqual(self.judge("applied").state, classparty.BAD)

    def test_a_row_not_yet_answered_is_waited_on(self):
        for status in ("pending", "claimed", "verifying", ""):
            self.assertEqual(self.judge(status).state, classparty.WAITING)

    def test_a_refusal_names_a_helper(self):
        got = self.judge("error", "'Chill': a helper is in combat", "refused")
        self.assertEqual((got.state, got.name), (classparty.HELPER, "Chill"))
        got = self.judge("error", "'Dread' could not join the party", "refused")
        self.assertEqual((got.state, got.name), (classparty.HELPER, "Dread"))

    def test_a_refusal_naming_the_leader_waits(self):
        for why in (
            "the leader is in combat",
            "the leader is already in a party",
            "the leader leads a family campaign",
            "the realm already has 4 quest parties (Overseer.PartyWalk.MaxParties)",
            "the core would not form a party under the leader",
        ):
            self.assertEqual(
                self.judge("error", why, "refused").state, classparty.LEADER, why
            )

    def test_only_a_leader_in_combat_is_a_busy_refusal(self):
        busy = self.judge("error", "the leader is in combat", "refused")
        self.assertTrue(classparty.leader_busy(busy))
        for why in (
            "the leader is already in a party",
            "the leader leads a family campaign",
            "the realm already has 4 quest parties (Overseer.PartyWalk.MaxParties)",
            "the core would not form a party under the leader",
            "'Chill': a helper is in combat",
        ):
            self.assertFalse(
                classparty.leader_busy(self.judge("error", why, "refused")), why
            )

    def test_a_malformed_row_is_neither_a_helper_nor_the_leader(self):
        why = "a name in the row is not a character name"
        self.assertEqual(self.judge("error", why, "refused").state, classparty.BAD)

    def test_a_worldserver_before_the_verbs_is_unsupported(self):
        detail = "malformed request: want take quest:<id> or turnin quest:<id>"
        self.assertEqual(
            self.judge("error", detail=detail).state, classparty.UNSUPPORTED
        )
        self.assertEqual(
            self.judge("error", "Overseer.PartyWalk.Enable is off", "refused").state,
            classparty.UNSUPPORTED,
        )

    def test_a_refusal_with_no_words_is_bad_not_a_crash(self):
        self.assertEqual(self.judge("error").state, classparty.BAD)
        self.assertEqual(
            classparty.judge_up("B", "error", "x", "not json").state, classparty.BAD
        )

    def test_the_walk_of_an_old_worldserver_is_told_from_any_other_ending(self):
        self.assertTrue(
            classparty.walk_unsupported("A cannot walk to x: malformed request: y")
        )
        self.assertTrue(classparty.walk_unsupported("unknown job mode"))
        self.assertFalse(
            classparty.walk_unsupported(
                "A cannot walk to x: the character leads no quest party"
            )
        )


class TheCommands(unittest.TestCase):
    def test_party_up_names_one_to_four_helpers(self):
        self.assertEqual(
            classparty.up_command(("Chill", "Dread")), "party-up Chill Dread"
        )

    def test_party_walk_names_the_spawn_and_the_far_cap_only_when_far(self):
        self.assertEqual(
            classparty.walk_command(SPOT, 20000.0), "party-walk creature:9 max:20000"
        )
        self.assertEqual(
            classparty.walk_command(SPOT, guildroute.TRAINER_WALK_YARDS),
            "party-walk creature:9",
        )

    def test_the_rows_are_the_modules_verbs(self):
        self.assertEqual(
            (classparty.UP, classparty.WALK, classparty.DISBAND),
            ("party-up", "party-walk", "party-disband"),
        )
        self.assertEqual(classparty.SOURCE, "classask")

    def test_the_quest_log_is_read_as_the_planner_reads_it(self):
        self.assertEqual(classparty.quest_state(1), classparty.COMPLETE)
        self.assertEqual(classparty.quest_state(3), classparty.INCOMPLETE)
        self.assertEqual(classparty.quest_state(None), classparty.GONE)
        self.assertTrue(classparty.objective_done(classparty.GONE))
        self.assertFalse(classparty.objective_done(classparty.INCOMPLETE))


class TheBoard(unittest.TestCase):
    def run_(self, ask_id=1, formed=True):
        run = classparty.PartyRun(ask_id, "Bigzug", ("Chill",), 2000, "Group Job", SPOT)
        if formed:
            run.form(100.0)
        return run

    def test_a_party_holds_until_it_ends(self):
        board, run = classparty.Board(), self.run_()
        board.begin(run)
        self.assertEqual(board.names(), {"Bigzug", "Chill"})
        self.assertEqual(board.partied_asks(), {1})
        board.end(run, 200.0, done=True)
        self.assertEqual(board.names(), set())
        self.assertEqual(board.cooling(200.0), set())

    def test_a_party_that_formed_and_did_not_finish_cools_its_leader(self):
        board, run = classparty.Board(), self.run_()
        board.begin(run)
        board.end(run, 200.0, done=False)
        self.assertEqual(board.cooling(200.0), {"Bigzug"})
        later = 200.0 + classparty.ENDED_COOLDOWN_MINUTES * 60 + 1
        self.assertEqual(board.cooling(later), set())

    def test_a_party_that_never_formed_cools_nobody(self):
        board, run = classparty.Board(), self.run_(formed=False)
        board.begin(run)
        board.end(run, 200.0, done=False)
        self.assertEqual(board.cooling(200.0), set())

    def test_the_failures_of_an_ask_run_out_at_the_limit(self):
        board = classparty.Board()
        for n in range(1, classparty.MAX_FAILURES + 1):
            self.assertFalse(board.exhausted(1))
            self.assertEqual(board.fail(1), n)
        self.assertTrue(board.exhausted(1))
        self.assertFalse(board.exhausted(2))

    def test_the_helpers_a_refusal_named_are_kept_per_ask(self):
        board = classparty.Board()
        board.refuse(1, "Chill")
        self.assertEqual(board.refused(), {1: frozenset({"Chill"})})

    def test_a_helpers_permanent_meeting_road_is_held_until_the_road_changes(self):
        run = self.run_(formed=False)
        run.level, run.map_id = 20, 1
        run.route_context = {"Chill": (19, 1)}
        run.walks["Chill"] = "the way to the spawn crosses the other side's ground"
        board = classparty.Board()
        board.refuse_road(run, ("Chill",))

        still_there = types.SimpleNamespace(
            name="Chill", member=types.SimpleNamespace(level=19, map_id=1)
        )
        self.assertEqual(
            board.road_refused_helpers([still_there]),
            {2000: frozenset({"Chill"})},
        )

        new_level = types.SimpleNamespace(
            name="Chill", member=types.SimpleNamespace(level=20, map_id=1)
        )
        self.assertEqual(board.road_refused_helpers([new_level]), {})

        other_board = classparty.Board()
        other_board.refuse_road(run, ("Chill",))
        new_map = types.SimpleNamespace(
            name="Chill", member=types.SimpleNamespace(level=19, map_id=2)
        )
        self.assertEqual(other_board.road_refused_helpers([new_map]), {})

    def test_what_is_kept_for_an_ask_that_is_over_is_forgotten(self):
        board = classparty.Board()
        board.refuse(1, "Chill")
        board.fail(1)
        board.refuse(2, "Dread")
        board.prune([2])
        self.assertEqual(board.refused(), {2: frozenset({"Dread"})})
        self.assertEqual(board.failures(1), 0)

    def test_an_ask_with_its_party_up_keeps_what_was_kept(self):
        board, run = classparty.Board(), self.run_()
        board.begin(run)
        board.fail(1)
        board.prune([])
        self.assertEqual(board.failures(1), 1)

    def test_an_old_worldserver_is_not_asked_again_for_the_window(self):
        board = classparty.Board()
        self.assertTrue(board.seats(0.0))
        board.mark_unsupported(10.0)
        self.assertFalse(board.seats(11.0))
        self.assertTrue(board.seats(10.0 + guildroute.WALK_UNSUPPORTED_SECONDS))

    def test_the_party_clock_leaves_its_time(self):
        run = self.run_()
        self.assertEqual(run.left(100.0), classparty.PARTY_SECONDS)
        self.assertLess(run.left(100.0 + classparty.PARTY_SECONDS), 1)
        self.assertLess(classparty.PARTY_SECONDS, 1800)

    def test_a_helper_is_found_whatever_the_case(self):
        self.assertEqual(self.run_().helper_named("CHILL"), "Chill")
        self.assertEqual(self.run_().helper_named("Nobody"), "")


def free_of(mates_, held=()):
    return {m.name: m for m in mates_ if m.name not in held}


def old_ask(id_, **kw):
    return qask(id_, **kw)


class ThePartiesToForm(unittest.TestCase):
    def plan(self, asks, answers, board=None, mates_=None, helps=None, held=None, **kw):
        mates_ = mates_ or friends()
        helps = helps if helps is not None else helps_of("Bigzug")
        board = board or classparty.Board()
        held = held or {}
        quest_pass = classask.plan_pass(
            helps, mates_, held, asks, answers, NOW, partied=board.partied_asks()
        )
        return classparty.plan_starts(
            asks,
            answers,
            quest_pass,
            helps,
            free_of(mates_, held),
            board,
            NOW,
            0.0,
            **kw,
        )

    FULL = [yes(1, 1, "Chill", "dps", "help"), yes(2, 1, "Dread", "dps", "help")]

    def aged(self):
        return qask(1, created_at=NOW - datetime.timedelta(minutes=5))

    def test_a_full_ask_forms_a_party_of_its_answerers_under_the_asker(self):
        (run,) = self.plan([qask(1)], self.FULL)
        self.assertEqual((run.leader, run.helpers), ("Bigzug", ("Chill", "Dread")))
        self.assertEqual((run.ask_id, run.quest, run.title), (1, 2000, "Group Job"))
        self.assertEqual(run.answers, {"Chill": 1, "Dread": 2})
        self.assertEqual(run.spot.entry, 3130)
        self.assertIsNone(run.formed_at)

    def test_an_ask_with_some_yes_waits_for_the_rest_then_goes_without(self):
        one = [yes(1, 1, "Chill", "dps", "help")]
        young = qask(1, created_at=NOW - datetime.timedelta(minutes=1))
        self.assertEqual(self.plan([young], one), ())
        patient = qask(
            1,
            created_at=NOW
            - datetime.timedelta(minutes=classparty.PARTIAL_WAIT_MINUTES),
        )
        (run,) = self.plan([patient], one)
        self.assertEqual(run.helpers, ("Chill",))

    def test_an_ask_nobody_answered_forms_nothing(self):
        old = qask(1, created_at=NOW - datetime.timedelta(minutes=9))
        self.assertEqual(self.plan([old], []), ())

    def test_at_most_four_helpers(self):
        many = mates(
            ("Bigzug", 20, CAVE, NEAR, 1),
            *[("H%d" % i, 20, CAVE, (NEAR[0] + i, NEAR[1]), 1) for i in range(6)],
        )
        answers = [yes(i + 1, 1, "H%d" % i, "dps", "help") for i in range(6)]
        (run,) = self.plan(
            [qask(1, roles_needed="dps,dps,dps,dps,dps")], answers, mates_=many
        )
        self.assertEqual(len(run.helpers), classparty.MAX_HELPERS)

    def test_a_yes_taken_back_this_pass_is_not_seated(self):
        gone = {"Chill": "offline"}
        (run,) = self.plan([self.aged()], self.FULL, held=gone, mates_=friends())
        self.assertEqual(run.helpers, ("Dread",))

    def test_an_ask_that_ends_this_pass_forms_nothing(self):
        late = qask(1, expires_at=NOW - datetime.timedelta(minutes=1))
        self.assertEqual(self.plan([late], self.FULL), ())

    def test_an_asker_with_a_party_already_forms_no_second(self):
        board = classparty.Board()
        board.begin(
            classparty.PartyRun(1, "Bigzug", ("Chill", "Dread"), 2000, "x", SPOT)
        )
        self.assertEqual(self.plan([qask(1)], self.FULL, board=board), ())

    def test_a_member_in_another_party_is_not_seated_twice(self):
        board = classparty.Board()
        board.begin(classparty.PartyRun(9, "Ghoul", ("Chill",), 7, "x", SPOT))
        (run,) = self.plan([self.aged()], self.FULL, board=board)
        self.assertEqual(run.helpers, ("Dread",))

    def test_an_ask_given_up_forms_nothing(self):
        board = classparty.Board()
        for _ in range(classparty.MAX_FAILURES):
            board.fail(1)
        self.assertEqual(self.plan([qask(1)], self.FULL, board=board), ())

    def test_an_old_worldserver_forms_nothing_and_keeps_todays_behaviour(self):
        board = classparty.Board()
        board.mark_unsupported(0.0)
        self.assertEqual(self.plan([qask(1)], self.FULL, board=board), ())

    def test_a_quest_with_no_objective_spawn_forms_nothing(self):
        helps = helps_of("Bigzug")
        blind = [
            classquest.Help(
                h.member,
                h.guild,
                h.level,
                h.map_id,
                h.move.__class__(
                    h.move.kind,
                    h.move.quest,
                    h.move.klass,
                    None,
                    h.move.said,
                    h.move.blocker,
                    h.move.why,
                    h.move.want,
                    h.move.title,
                ),
            )
            for h in helps
        ]
        self.assertEqual(self.plan([qask(1)], self.FULL, helps=blind), ())

    def test_an_asker_that_is_not_free_forms_nothing(self):
        busy = {"Bigzug": "offline"}
        self.assertEqual(self.plan([qask(1)], self.FULL, held=busy), ())

    def test_an_asker_whose_quest_changed_forms_nothing(self):
        self.assertEqual(self.plan([qask(1, target="quest:77")], self.FULL), ())

    def test_a_dungeon_ask_forms_no_quest_party(self):
        self.assertEqual(self.plan([qask(1, kind="dungeon")], self.FULL), ())


class ThePlanCorners(unittest.TestCase):
    """The plan's less common paths (#1118). classparty.plan is called with an
    empty Pass, so no classask pass can end or fill an ask first."""

    FULL = ThePartiesToForm.FULL

    def plan(self, asks, answers, helps=None, board=None, quest_pass=None):
        helps = helps if helps is not None else helps_of("Bigzug")
        return classparty.plan(
            asks,
            answers,
            quest_pass or gs.Pass(),
            helps,
            free_of(friends()),
            board or classparty.Board(),
            NOW,
            0.0,
        )

    def test_a_result_already_read_as_a_dict_is_used_as_it_is(self):
        got = classparty.judge_up("Bigzug", "applied", "", {"phase": "formed"})
        self.assertEqual(got.state, classparty.FORMED)

    def test_an_ask_with_no_creation_time_does_not_wait_for_the_rest(self):
        one = [yes(1, 1, "Chill", "dps", "help")]
        young = qask(1, created_at=NOW - datetime.timedelta(minutes=1))
        self.assertEqual(self.plan([young], one), ((), ()))
        (run,), notes = self.plan([qask(1, created_at=None)], one)
        self.assertEqual((run.helpers, notes), (("Chill",), ()))

    def test_an_asker_leading_another_asks_party_forms_no_second(self):
        board = classparty.Board()
        board.begin(classparty.PartyRun(7, "Bigzug", ("Ghoul",), 7, "x", SPOT))
        self.assertEqual(self.plan([qask(1)], self.FULL, board=board), ((), ()))
        starts, (note,) = self.plan([qask(1, state=gs.FILLED)], self.FULL, board=board)
        self.assertEqual(starts, ())
        self.assertIn("Bigzug is in another class quest party", note)

    def test_an_open_ask_given_up_forms_nothing_and_leaves_no_note(self):
        board = classparty.Board()
        for _ in range(classparty.MAX_FAILURES):
            board.fail(1)
        self.assertEqual(self.plan([qask(1)], self.FULL, board=board), ((), ()))

    def test_an_asker_with_no_help_or_another_quest_forms_nothing(self):
        self.assertEqual(self.plan([qask(1)], self.FULL, helps=[]), ((), ()))
        self.assertEqual(self.plan([qask(1, target="quest:77")], self.FULL), ((), ()))

    def test_an_answer_that_is_not_a_yes_seats_nobody(self):
        answers = [
            yes(1, 1, "Chill", "dps", "help"),
            yes(2, 1, "Dread", "dps", "help", state=gs.DECLINED),
        ]
        aged = qask(1, created_at=NOW - datetime.timedelta(minutes=5))
        (run,), _notes = self.plan([aged], answers)
        self.assertEqual(run.helpers, ("Chill",))


class TheObjective(unittest.TestCase):
    def stalled_book(self):
        rows = [qrow(2000, "Hunt Job", reward=8121, npc1=3130, npc_count1=3)]
        return classquest.build(
            quest_rows=rows,
            giver_rows=givers(),
            spawn_rows=[LIZARD, dict(LIZARD, guid=9001, x=900.0, y=-4300.0)],
            loot_rows=[],
        )

    def move(self, blocker, spot=None):
        return classquest.Move(
            classquest.BLOCKED, 2000, 1, spot, "x", blocker, "", 1, "Hunt Job"
        )

    def at(self):
        return types.SimpleNamespace(map_id=1, x=720.0, y=-4100.0)

    def test_a_group_quest_goes_to_its_own_densest_pack(self):
        move = self.move(classquest.GROUP, SPOT)
        self.assertIs(classquest.objective_spot(None, move, self.at()), SPOT)

    def test_a_stalled_hunt_goes_back_to_the_objective_it_gave_up(self):
        b = self.stalled_book()
        got = classquest.objective_spot(b, self.move(classquest.STALLED), self.at())
        self.assertEqual(got.entry, 3130)
        self.assertEqual(got.map_id, 1)

    def test_a_use_that_changed_nothing_has_no_spot_to_walk_a_party_to(self):
        b = self.stalled_book()
        move = self.move(classquest.USE_STALLED)
        self.assertIsNone(classquest.objective_spot(b, move, self.at()))

    def test_a_stalled_hunt_with_no_book_has_none(self):
        self.assertIsNone(
            classquest.objective_spot(None, self.move(classquest.STALLED), self.at())
        )

    def test_a_stalled_party_start_takes_its_spot_from_the_book(self):
        b = self.stalled_book()
        stalled = classquest.Help("Bigzug", CAVE, 20, 1, self.move(classquest.STALLED))
        answers = [yes(1, 1, "Chill", "dps", "help")]
        mates_ = friends()
        one = qask(1, roles_needed="dps")
        quest_pass = classask.plan_pass([stalled], mates_, {}, [one], answers, NOW)
        (run,) = classparty.plan_starts(
            [one],
            answers,
            quest_pass,
            [stalled],
            free_of(mates_),
            classparty.Board(),
            NOW,
            0.0,
            b,
        )
        self.assertEqual(run.spot.entry, 3130)


class TheFreedomOfAPartyToItsAsk(unittest.TestCase):
    def test_a_party_member_the_core_reads_as_grouped_is_still_free_to_its_ask(self):
        board = classparty.Board()
        board.begin(classparty.PartyRun(1, "Bigzug", ("Chill",), 2000, "x", SPOT))
        held = {
            "Bigzug": "already in a group",
            "Chill": "in combat",
            "Dread": "already in a group",
            "Ghoul": "offline",
        }
        self.assertEqual(
            classparty.ask_held(held, board),
            {"Dread": "already in a group", "Ghoul": "offline"},
        )

    def test_a_party_member_who_is_dead_or_gone_still_ends_the_ask(self):
        board = classparty.Board()
        board.begin(classparty.PartyRun(1, "Bigzug", ("Chill",), 2000, "x", SPOT))
        held = classparty.ask_held(
            {"Chill": "dead", "Bigzug": "inside an instance"}, board
        )
        self.assertEqual(held, {"Chill": "dead", "Bigzug": "inside an instance"})

    def test_an_ask_with_its_party_up_does_not_run_out_by_its_own_clock(self):
        late = qask(1, expires_at=NOW - datetime.timedelta(minutes=1))
        answers = [yes(1, 1, "Chill", "dps", "help"), yes(2, 1, "Dread", "dps", "help")]
        out = classask.plan_pass(
            helps_of("Bigzug"), friends(), {}, [late], answers, NOW, partied={1}
        )
        self.assertEqual(out.expire, ())
        self.assertEqual(out.cancel, ())

    def test_the_same_ask_with_no_party_runs_out(self):
        late = qask(1, expires_at=NOW - datetime.timedelta(minutes=1))
        out = classask.plan_pass(helps_of("Bigzug"), friends(), {}, [late], [], NOW)
        self.assertEqual([e[0] for e in out.expire], [1])

    def test_a_party_member_that_went_missing_cancels_the_ask(self):
        board = classparty.Board()
        board.begin(classparty.PartyRun(1, "Bigzug", ("Chill",), 2000, "x", SPOT))
        held = classparty.ask_held({"Bigzug": "offline"}, board)
        out = classask.plan_pass(
            helps_of("Bigzug"), friends(), held, [qask(1)], [], NOW, partied={1}
        )
        self.assertEqual(out.cancel, (1,))


# --- the bridge follows the rows ------------------------------------------------------


class _Bridge:
    """The Bridge methods that follow a party, with the writes and reads stubbed."""

    def __init__(
        self, answers, walk=None, states=(), ask_live=True, meet=None, stands=None
    ):
        self._class_board = classparty.Board()
        self._guild_run_names = set()
        self.rows = []
        self.commands = {}
        self.stand_reads = []
        self.held_meeting = []
        self.held_up = []
        self.meet = dict(meet or {})
        self.stands = list(stands or ())
        self.settled = []
        self.withdrawn = []
        self.slept = []
        self.queue = list(answers)
        self.walk_answer = walk or guildroute.WalkAnswer(guildroute.ARRIVED, "arrived")
        self.states = list(states) or [classparty.COMPLETE]
        self.ask_live = ask_live

    def _guild_walk_cap(self):
        return 20000.0

    async def _await_corps_answer(self, row_id, seconds):
        if self.commands.get(row_id, "").startswith(classparty.UP):
            self.held_up.append(self._class_board.names())
        return self.queue.pop(0) if self.queue else None

    async def _follow_guild_walk(self, label, holder, row_id, cap, insert, goal):
        if not self.commands.get(row_id, "").startswith(classparty.MEET):
            return self.walk_answer, row_id
        self.held_meeting.append(self._class_board.names())
        got = self.meet.get(holder, guildroute.WalkAnswer(guildroute.ARRIVED, "here"))
        if got == HANG:
            await asyncio.Event().wait()
        return got, row_id


for _name in (
    "_run_class_party",
    "_class_party_meet_retry_log",
    "_class_party_meet",
    "_class_party_meet_walks",
    "_class_party_meet_walk",
    "_class_party_meet_seen",
    "_class_party_form",
    "_class_party_work",
    "_class_party_watch",
    "_class_party_watching",
    "_class_party_hunt_command",
    "_class_party_tend_hunt",
    "_class_party_hunt_read",
    "_class_party_hunt_marks",
    "_class_party_disband_row",
    "_class_party_close",
    "_begin_class_parties",
):
    setattr(_Bridge, _name, getattr(bridge.Bridge, _name))


HANG = "hang"
# Where the snapshot shows a member standing at the objective (SPOT's map).
THERE = (1, -240.0, -4100.0)


def drive(this, run, **patches):
    ids = iter(range(100, 200))
    lock = __import__("threading").Lock()

    def insert(holder, row):
        with lock:
            this.rows.append((holder, row.kind, row.command, row.source))
            row_id = next(ids)
            this.commands[row_id] = row.command
            return row_id

    def stands(names):
        this.stand_reads.append(len(this.rows))
        if this.stands:
            return this.stands.pop(0) if len(this.stands) > 1 else this.stands[0]
        return {n: THERE for n in names}

    async def nap(seconds):
        this.slept.append(seconds)

    def state(name, quest):
        return this.states.pop(0) if len(this.states) > 1 else this.states[0]

    stubs = dict(
        _insert_corps_row=insert,
        _class_party_quest_state=state,
        _class_party_ask_live=lambda ask_id: this.ask_live,
        _class_party_withdraw=this.withdrawn.append,
        _class_party_settle=lambda r, formed, gave_up, done=False: this.settled.append(
            (r.ask_id, formed, gave_up)
        ),
        _class_party_stands=stands,
        CORPS_ROW_FOLLOW_SECONDS=1.0,
    )
    stubs.update(patches)
    this._class_board.begin(run)
    with (
        mock.patch.multiple(bridge, **stubs),
        mock.patch.object(bridge.asyncio, "sleep", nap),
    ):
        asyncio.run(this._run_class_party(run))


def a_run(meeting=False):
    """A run of Bigzug's ask 1 with Chill and Dread; by default one whose
    members have already met at the objective."""
    return classparty.PartyRun(
        1,
        "Bigzug",
        ("Chill", "Dread"),
        2000,
        "Group Job",
        SPOT,
        {"Chill": 11, "Dread": 12},
        meeting=meeting,
    )


class TheBridgeFollowsTheParty(unittest.TestCase):
    def test_a_formed_party_walks_waits_for_the_quest_and_is_disbanded(self):
        this = _Bridge(
            [FORMED, answer("applied", phase="ended")],
            states=[classparty.INCOMPLETE, classparty.INCOMPLETE, classparty.COMPLETE],
        )
        drive(this, a_run())
        self.assertEqual(
            this.rows,
            [
                ("Bigzug", "guild", "party-up Chill Dread", "classask"),
                ("Bigzug", "job", "party-walk creature:9 max:20000", "classask"),
                ("Bigzug", "guild", "party-disband", "classask"),
            ],
        )
        self.assertEqual(this.settled, [(1, True, False)])
        self.assertEqual(this._class_board.names(), set())
        self.assertEqual(this._class_board.cooling(0.0), set())
        self.assertEqual(this.slept, [classparty.WATCH_SECONDS] * 2)

    def test_the_members_are_held_only_while_the_party_row_is_live(self):
        this = _Bridge([FORMED, answer("applied", phase="ended")])
        seen = []
        original = this._class_board.end

        def end(run, now, done):
            seen.append(this._class_board.names())
            original(run, now, done)

        this._class_board.end = end
        drive(this, a_run())
        self.assertEqual(seen, [{"Bigzug", "Chill", "Dread"}])
        self.assertEqual(this._class_board.names(), set())

    def test_a_helper_refusal_takes_the_yes_back_and_asks_for_another_helper(self):
        refused = answer(
            "error", "'Chill': a helper is in combat", "refused", "refused: see result"
        )
        this = _Bridge([refused])
        drive(this, a_run())
        self.assertEqual(
            [r[1:3] for r in this.rows], [("guild", "party-up Chill Dread")]
        )
        self.assertEqual(this.withdrawn, [11])
        self.assertEqual(this._class_board.refused(), {1: frozenset({"Chill"})})
        self.assertEqual(this._class_board.failures(1), 1)
        self.assertEqual(this.settled, [(1, False, False)])
        self.assertEqual(this._class_board.names(), set())

    def test_the_refused_helper_is_not_picked_for_the_ask_again(self):
        this = _Bridge([answer("error", "'Chill': a helper is too far", "refused")])
        drive(this, a_run())
        out = classask.plan_pass(
            helps_of("Bigzug"),
            friends(),
            {},
            [qask(1)],
            [yes(2, 1, "Dread", "dps", "help")],
            NOW,
            refused=this._class_board.refused(),
        )
        self.assertEqual([r.member for r in out.replies], ["Ghoul"])
        wider = mates(
            ("Bigzug", 20, CAVE, NEAR, 1),
            ("Chill", 19, CAVE, (-250.0, -4150.0), 1),
            ("Dread", 21, CAVE, (-300.0, -4100.0), 1),
            ("Eld", 22, CAVE, (-290.0, -4120.0), 1),
        )
        again = classask.plan_pass(
            helps_of("Bigzug"),
            wider,
            {},
            [qask(1)],
            [yes(2, 1, "Dread", "dps", "help")],
            NOW,
            refused=this._class_board.refused(),
        )
        self.assertEqual([r.member for r in again.replies], ["Eld"])

    def test_a_leader_refusal_waits_and_writes_the_row_again(self):
        busy = answer(
            "error", "the leader is in combat", "refused", "refused: see result"
        )
        this = _Bridge([busy, FORMED, answer("applied", phase="ended")])
        drive(this, a_run())
        ups = [r for r in this.rows if r[2].startswith("party-up")]
        self.assertEqual(len(ups), 2)
        self.assertIn(classparty.LEADER_WAIT_SECONDS, this.slept)
        self.assertEqual(this.settled, [(1, True, False)])

    def test_a_leader_fighting_past_the_failure_limit_still_forms_its_party(self):
        # The leader stands at a hostile objective and its fight outlasts the
        # ask's whole failure budget (MAX_FAILURES refusals, about two minutes
        # of waits): a busy refusal is waited out inside the attempt, so the
        # party still forms once the fight ends and no failure is counted
        # (#1222).
        busy = answer(
            "error", "the leader is in combat", "refused", "refused: see result"
        )
        this = _Bridge(
            [busy] * classparty.MAX_FAILURES
            + [FORMED, answer("applied", phase="ended")]
        )
        drive(this, a_run())
        ups = [r for r in this.rows if r[2].startswith("party-up")]
        self.assertEqual(len(ups), classparty.MAX_FAILURES + 1)
        self.assertEqual(this._class_board.failures(1), 0)
        self.assertEqual(this.settled, [(1, True, False)])

    def test_a_leader_who_never_stops_fighting_costs_one_failure_not_the_ask(self):
        busy = answer(
            "error", "the leader is in combat", "refused", "refused: see result"
        )
        this = _Bridge([busy] * (classparty.LEADER_BUSY_RETRIES + 2))
        drive(this, a_run())
        ups = [r for r in this.rows if r[2].startswith("party-up")]
        self.assertEqual(len(ups), 1 + classparty.LEADER_BUSY_RETRIES)
        self.assertEqual(this._class_board.failures(1), 1)
        self.assertEqual(this.settled, [(1, False, False)])
        self.assertEqual(this._class_board.cooling(0.0), set())

    def test_failures_give_the_ask_up_and_cool_its_asker(self):
        busy = answer(
            "error",
            "the realm already has 4 quest parties (Overseer.PartyWalk.MaxParties)",
            "refused",
            "refused: see result",
        )
        this = _Bridge([busy] * 5)
        drive(this, a_run())
        ups = [r for r in this.rows if r[2].startswith("party-up")]
        self.assertEqual(len(ups), classparty.MAX_FAILURES)
        self.assertEqual(this.settled, [(1, False, True)])
        self.assertEqual(this._class_board.cooling(0.0), {"Bigzug"})
        self.assertEqual(this._class_board.names(), set())
        self.assertFalse([r for r in this.rows if r[2] == "party-disband"])

    def test_a_worldserver_before_the_verbs_keeps_todays_behaviour(self):
        old = answer("error", detail="malformed request: want take quest:<id>")
        this = _Bridge([old])
        drive(this, a_run())
        self.assertEqual([r[2] for r in this.rows], ["party-up Chill Dread"])
        self.assertFalse(this._class_board.seats(1.0))
        self.assertEqual(this._class_board.failures(1), 0)
        self.assertEqual(this.settled, [(1, False, False)])
        self.assertEqual(this._class_board.names(), set())

    def test_an_unanswered_row_is_followed_by_a_disband_so_no_party_is_orphaned(self):
        this = _Bridge([None, answer("unchanged", phase="none")])
        drive(this, a_run())
        self.assertEqual(
            [r[2] for r in this.rows], ["party-up Chill Dread", "party-disband"]
        )
        self.assertEqual(this._class_board.failures(1), 1)

    def test_a_walk_that_does_not_arrive_ends_and_disbands_the_party(self):
        lost = guildroute.WalkAnswer(guildroute.ENDED, "Bigzug cannot walk: no path")
        this = _Bridge([FORMED, answer("applied", phase="ended")], walk=lost)
        drive(this, a_run())
        self.assertEqual(
            [r[2] for r in this.rows],
            [
                "party-up Chill Dread",
                "party-walk creature:9 max:20000",
                "party-disband",
            ],
        )
        self.assertEqual(this.settled, [(1, True, False)])
        self.assertEqual(this._class_board.cooling(0.0), {"Bigzug"})

    def test_a_walk_the_old_worldserver_does_not_know_marks_it_unsupported(self):
        lost = guildroute.WalkAnswer(
            guildroute.ENDED, "Bigzug cannot walk to x: malformed request: y"
        )
        this = _Bridge([FORMED, answer("applied", phase="ended")], walk=lost)
        drive(this, a_run())
        self.assertFalse(this._class_board.seats(1.0))

    def test_an_ask_that_ran_out_disbands_the_party(self):
        this = _Bridge(
            [FORMED, answer("applied", phase="ended")],
            states=[classparty.INCOMPLETE],
            ask_live=False,
        )
        drive(this, a_run())
        self.assertEqual(this.rows[-1][2], "party-disband")
        self.assertEqual(this.settled, [(1, True, False)])
        self.assertEqual(this._class_board.cooling(0.0), {"Bigzug"})

    def test_a_party_that_is_out_of_time_is_disbanded(self):
        this = _Bridge(
            [FORMED, answer("applied", phase="ended")], states=[classparty.INCOMPLETE]
        )
        with mock.patch.object(classparty.PartyRun, "left", lambda self, now: -1.0):
            drive(this, a_run())
        self.assertEqual(this.rows[-1][2], "party-disband")

    def test_a_handed_in_quest_is_done(self):
        this = _Bridge(
            [FORMED, answer("applied", phase="ended")], states=[classparty.GONE]
        )
        drive(this, a_run())
        self.assertEqual(this._class_board.cooling(0.0), set())

    def test_a_failure_in_the_flow_still_frees_the_members(self):
        this = _Bridge([FORMED])

        def boom(name, quest):
            raise RuntimeError("database gone")

        drive(this, a_run(), _class_party_quest_state=boom)
        self.assertEqual(this._class_board.names(), set())
        self.assertEqual(this.rows[-1][2], "party-disband")

    def test_the_parties_are_begun_on_the_board_and_run_as_tasks(self):
        this = _Bridge([FORMED, answer("applied", phase="ended")])
        this._class_party_tasks = set()
        run = a_run()

        async def go():
            this._begin_class_parties([run])
            self.assertEqual(this._class_board.names(), {"Bigzug", "Chill", "Dread"})
            await asyncio.gather(*this._class_party_tasks)

        ids = iter(range(100, 200))
        stubs = dict(
            _insert_corps_row=lambda holder, row: next(ids),
            _class_party_quest_state=lambda n, q: classparty.COMPLETE,
            _class_party_ask_live=lambda i: True,
            _class_party_withdraw=lambda i: None,
            _class_party_settle=lambda r, f, g, done=False: None,
        )
        with mock.patch.multiple(bridge, **stubs):
            asyncio.run(go())
        self.assertEqual(this._class_board.names(), set())
        self.assertEqual(this._class_party_tasks, set())


# The party's quest: one Lizard (SPOT's entry 3130) to kill.
QUEST = classquest.Quest(2000, "Group Job", 1, 10, 0, 0, 0, 0, 3, kills=((3130, 1),))
HUNT = "hunt-spawn creature:3130 count:1 max:%d" % classhunt.MAX_SECONDS
VERIFYING = {"status": "verifying", "detail": "", "result": "{}"}


def hunt_answer(status, reason="", retry=""):
    body = {"outcome": "refused" if status == "error" else "done"}
    if reason:
        body["reason"] = reason
    if retry:
        body["retry"] = retry
    return {"status": status, "detail": reason, "result": json.dumps(body)}


class ThePartyHunt(unittest.TestCase):
    """A party at its objective hunts the creature there (#871): it stood held
    on the spawn until its time ran out, with no quest credit."""

    def test_the_leader_hunts_the_creature_at_the_spot(self):
        self.assertEqual(classparty.hunt_command(QUEST, SPOT), HUNT)

    def test_no_quest_or_no_creature_hunts_nothing(self):
        self.assertEqual(classparty.hunt_command(None, SPOT), "")
        self.assertEqual(classparty.hunt_command(QUEST, None), "")

    def ended(self, state, wait=0.0, command=HUNT):
        hunt = classparty.PartyHunt(command, row_id=7)
        hunt.ended(classhunt.Answer(state, "", wait), 100.0)
        return hunt

    def test_a_row_that_ran_is_followed_by_the_next_at_once(self):
        hunt = self.ended(classhunt.DONE)
        self.assertEqual((hunt.row_id, hunt.command), (0, HUNT))
        self.assertTrue(hunt.due(100.0))

    def test_three_done_answers_inside_one_save_go_on(self):
        # ended() runs only after the watch has seen the quest still open.
        # Three hunts fit inside one 15-minute save, so the same timestamp
        # is not yet a stall (#2188).
        hunt = classparty.PartyHunt(HUNT, row_id=7)
        answer = classhunt.Answer(classhunt.DONE, "the hunt ended")
        for _ in range(classparty.DONE_WHILE_OPEN):
            hunt.row_id = 7
            hunt.ended(answer, 100.0)
            self.assertTrue(hunt.due(100.0))
            self.assertEqual(hunt.command, HUNT)
            self.assertEqual(hunt.stop_why, "")

    def test_four_done_answers_that_each_collect_an_item_keep_hunting(self):
        # A done row is also a timeout with kills (classhunt.py). Each hunt
        # that brings one more item is progress, so the bound must not end it.
        hunt = classparty.PartyHunt(HUNT, row_id=7)
        answer = classhunt.Answer(classhunt.DONE, "the hunt ended")
        for items in range(4):
            hunt.row_id = 7
            hunt.ended(answer, 100.0, (0, items))
            self.assertTrue(hunt.due(100.0), items)
            self.assertEqual(hunt.command, HUNT, items)
            self.assertEqual(hunt.stop_why, "", items)

    def test_three_done_answers_with_the_same_mark_inside_one_save_go_on(self):
        hunt = classparty.PartyHunt(HUNT, row_id=7)
        answer = classhunt.Answer(classhunt.DONE, "the hunt ended")
        mark = (3, 1)
        for _ in range(classparty.DONE_WHILE_OPEN):
            hunt.row_id = 7
            hunt.ended(answer, 100.0, mark)
            self.assertTrue(hunt.due(100.0))
            self.assertEqual(hunt.stop_why, "")

    def test_movement_sets_the_stall_count_back_to_zero(self):
        hunt = classparty.PartyHunt(HUNT, row_id=7)
        answer = classhunt.Answer(classhunt.DONE, "the hunt ended")
        for _ in range(2):
            hunt.row_id = 7
            hunt.ended(answer, 100.0, (0, 1))
            self.assertEqual(hunt.stop_why, "")
        hunt.row_id = 7
        hunt.ended(answer, 100.0, (0, 2))
        self.assertTrue(hunt.due(100.0))
        self.assertEqual(hunt.stop_why, "")
        for _ in range(classparty.DONE_WHILE_OPEN):
            hunt.row_id = 7
            hunt.ended(answer, 100.0, (0, 2))
            self.assertTrue(hunt.due(100.0))
            self.assertEqual(hunt.stop_why, "")

    def test_five_done_answers_without_movement_in_ten_minutes_go_on(self):
        # One character save is 15 minutes. Five done answers inside 10 have
        # not had a save that could show the items they won.
        hunt = classparty.PartyHunt(HUNT, row_id=7)
        answer = classhunt.Answer(classhunt.DONE, "the hunt ended")
        mark = (3, 1)
        for step in range(5):
            at = step * 150.0
            hunt.row_id = 7
            hunt.ended(answer, at, mark)
            self.assertTrue(hunt.due(at), step)
            self.assertEqual(hunt.command, HUNT, step)
            self.assertEqual(hunt.stop_why, "", step)
        self.assertGreater(
            classparty.PARTY_SECONDS, classparty.STILL_SINCE_SAVE_SECONDS
        )

    def test_five_done_answers_without_movement_over_seventeen_minutes_stop(self):
        hunt = classparty.PartyHunt(HUNT, row_id=7)
        answer = classhunt.Answer(classhunt.DONE, "the hunt ended")
        mark = (3, 1)
        for at in (0, 255, 510, 765):
            hunt.row_id = 7
            hunt.ended(answer, at, mark)
            self.assertTrue(hunt.due(at), at)
            self.assertEqual(hunt.stop_why, "", at)
        hunt.row_id = 7
        hunt.ended(answer, 17 * 60, mark)
        self.assertFalse(hunt.due(10**6))
        self.assertIn(
            "the hunt answered done 5 times while the quest's "
            "kills and items did not move for 17 minutes",
            hunt.stop_why,
        )
        self.assertIn("the hunt ended", hunt.stop_why)

    def test_a_movement_sets_the_count_and_the_clock_back(self):
        hunt = classparty.PartyHunt(HUNT, row_id=7)
        answer = classhunt.Answer(classhunt.DONE, "the hunt ended")
        for at in (0, 200):
            hunt.row_id = 7
            hunt.ended(answer, at, (3, 1))
        hunt.row_id = 7
        hunt.ended(answer, 800, (3, 2))
        self.assertEqual(hunt.done_open, 0)
        self.assertEqual(hunt.still_since, 800)
        for step in range(5):
            at = 800 + step * 150.0
            hunt.row_id = 7
            hunt.ended(answer, at, (3, 2))
            self.assertTrue(hunt.due(at), step)
            self.assertEqual(hunt.stop_why, "", step)
        hunt.row_id = 7
        hunt.ended(answer, 800 + 17 * 60, (3, 2))
        self.assertFalse(hunt.due(10**6))

    def test_a_row_with_no_kill_or_refused_for_now_waits(self):
        for state, wait in (
            (classhunt.NOTHING, 0.0),
            (classhunt.RESPAWNING, 0.0),
            (classhunt.LATER, 60.0),
        ):
            hunt = self.ended(state, wait)
            self.assertFalse(hunt.due(100.0), state)
            self.assertTrue(hunt.due(100.0 + classparty.HUNT_WAIT_SECONDS), state)

    def test_a_refusal_for_good_stops_the_hunt_not_the_party(self):
        for state in classparty.HUNT_STOPS:
            self.assertFalse(self.ended(state).due(10**6), state)

    def test_an_old_worldserver_gets_the_plain_row(self):
        hunt = self.ended(
            classhunt.ITEMLESS, command="hunt-spawn creature:5 item:9 count:2 max:480"
        )
        self.assertEqual(hunt.command, "hunt-spawn creature:5 max:480")
        self.assertTrue(hunt.due(100.0))


class TheBridgeHuntsWithTheParty(unittest.TestCase):
    def drive(self, states, hunts=(), **over):
        this = _Bridge([FORMED, answer("applied", phase="ended")], states=states)
        this._class_book = types.SimpleNamespace(quests={2000: QUEST})
        for key, value in over.items():
            setattr(this, key, value)
        queue = list(hunts)
        ended = []
        drive(
            this,
            a_run(),
            _command_answer=lambda row_id: queue.pop(0) if queue else VERIFYING,
            _end_hunt_row=lambda row_id, detail=None: ended.append(row_id),
        )
        return this, ended

    def commands(self, this):
        return [r[2] for r in this.rows]

    def test_the_party_hunts_its_creature_and_ends_the_hunt_on_credit(self):
        this, ended = self.drive(
            [classparty.INCOMPLETE, classparty.INCOMPLETE, classparty.COMPLETE]
        )
        self.assertEqual(
            this.rows[2:],
            [
                ("Bigzug", "job", HUNT, "classask"),
                ("Bigzug", "guild", "party-disband", "classask"),
            ],
        )
        self.assertEqual(ended, [102])
        self.assertEqual(this.settled, [(1, True, False)])

    def test_a_hunt_row_that_ran_out_is_written_again(self):
        this, ended = self.drive(
            [classparty.INCOMPLETE] * 3 + [classparty.COMPLETE],
            hunts=[hunt_answer("applied")],
        )
        self.assertEqual(self.commands(this).count(HUNT), 2)
        self.assertEqual(ended, [103])

    def test_a_worldserver_that_does_not_hunt_leaves_the_party_standing(self):
        this, ended = self.drive(
            [classparty.INCOMPLETE] * 3 + [classparty.COMPLETE],
            hunts=[hunt_answer("error", classhunt.DISABLED)],
        )
        self.assertEqual(self.commands(this).count(HUNT), 1)
        self.assertEqual(ended, [])
        self.assertGreater(this._class_hunt_unsupported_until, 0.0)

    def test_no_hunt_while_the_worldserver_is_known_not_to_hunt(self):
        this, _ended = self.drive(
            [classparty.INCOMPLETE, classparty.COMPLETE],
            _class_hunt_unsupported_until=float("inf"),
        )
        self.assertNotIn(HUNT, self.commands(this))

    def test_done_answers_that_collect_another_item_keep_the_party_hunting(self):
        def view(items, done=False):
            return classparty.QuestView(
                classparty.COMPLETE if done else classparty.INCOMPLETE,
                (0, 0, 0, 0, items, 0, 0, 0, 0, 0),
            )

        this, _ended = self.drive(
            [view(i) for i in range(5)] + [view(5, done=True)],
            hunts=[hunt_answer("applied")] * 5,
        )
        self.assertGreaterEqual(self.commands(this).count(HUNT), 4)
        self.assertEqual(this.settled, [(1, True, False)])

    def test_a_party_out_of_time_ends_its_hunt_row(self):
        # Time for the walk and the first watch, then none.
        left = iter([classparty.PARTY_SECONDS] * 2)
        with mock.patch.object(
            classparty.PartyRun, "left", lambda self, now: next(left, -1.0)
        ):
            this, ended = self.drive([classparty.INCOMPLETE])
        self.assertEqual(self.commands(this).count(HUNT), 1)
        self.assertEqual(ended, [102])


LOST = guildroute.WalkAnswer(guildroute.ENDED, "cannot walk to Lizard: no path")


def cut_off():
    """A meeting clock short enough to cut off a walk that never ends. Patched on
    the classparty the bridge reads: importing the bridge under a patched
    sys.modules can leave the tests holding another copy of the module."""
    return mock.patch.object(bridge.classparty, "MEET_SECONDS", 0.05)


def at(yards, map_id=1):
    """A snapshot position `yards` east of THERE."""
    return (map_id, THERE[1] + yards, THERE[2])


class TheMeeting(unittest.TestCase):
    """classparty.judge_meeting: who met the leader at the objective."""

    def test_a_walk_failure_keeps_the_module_reason_without_the_holder(self):
        self.assertEqual(
            classparty.walk_why(
                "Bigzug", "Bigzug cannot walk to creature:9: another verb holds it"
            ),
            "another verb holds it",
        )
        self.assertEqual(
            classparty.walk_why("Chill", "Chill is in combat"), "is in combat"
        )
        self.assertEqual(classparty.walk_why("Dread", ""), "")

    def test_far_meeting_walk_gets_the_far_walk_follow_window(self):
        self.assertEqual(
            classparty.MEET_SECONDS,
            guildroute.follow_seconds(guildroute.FAR_WALK_YARDS) + 10.0,
        )

    def test_the_meeting_clock_follows_a_changed_far_walk_window(self):
        # A fresh copy of classparty, loaded under its own name so the module
        # the bridge and the other tests hold is left alone, reads the far
        # walk window it is loaded under: a literal clock would not move.
        spec = importlib.util.spec_from_file_location(
            "_classparty_meet_clock", classparty.__file__
        )
        fresh = importlib.util.module_from_spec(spec)
        # dataclass reads its own module from sys.modules while it is built.
        sys.modules[spec.name] = fresh
        try:
            with mock.patch.object(guildroute, "FAR_WALK_FOLLOW_SECONDS", 900.0):
                spec.loader.exec_module(fresh)
        finally:
            sys.modules.pop(spec.name, None)
        self.assertEqual(fresh.MEET_SECONDS, 910.0)

    def judge(self, arrived, stands):
        return classparty.judge_meeting(a_run(meeting=True), arrived, stands)

    ALL = {"Bigzug", "Chill", "Dread"}

    def test_everyone_beside_the_leader_meets(self):
        got = self.judge(self.ALL, {"Bigzug": THERE, "Chill": at(40), "Dread": at(89)})
        self.assertEqual((got.met, got.lost, got.unseen), (True, (), ()))

    def test_a_helper_beyond_seating_range_or_on_another_map_is_lost(self):
        got = self.judge(
            self.ALL, {"Bigzug": THERE, "Chill": at(120), "Dread": at(0, map_id=0)}
        )
        self.assertFalse(got.met)
        self.assertEqual(got.lost, ("Chill", "Dread"))
        self.assertIn("no helper met Bigzug", got.why)

    def test_a_helper_whose_walk_did_not_arrive_is_lost_wherever_it_stands(self):
        got = self.judge({"Bigzug", "Dread"}, {n: THERE for n in self.ALL})
        self.assertEqual((got.met, got.lost, got.unseen), (True, ("Chill",), ()))

    def test_a_helper_the_snapshot_does_not_show_is_unseen(self):
        got = self.judge(self.ALL, {"Bigzug": THERE, "Dread": THERE})
        self.assertEqual(
            (got.met, got.lost, got.unseen), (True, ("Chill",), ("Chill",))
        )

    def test_a_leader_that_did_not_arrive_fails_the_meeting_and_bars_nobody_more(self):
        got = self.judge({"Chill", "Dread"}, {n: THERE for n in self.ALL})
        self.assertEqual((got.met, got.lost), (False, ()))
        self.assertIn("Bigzug did not reach Lizard", got.why)

    def test_a_leader_the_snapshot_does_not_show_fails_the_meeting(self):
        got = self.judge(self.ALL, {"Chill": THERE, "Dread": THERE})
        self.assertEqual((got.met, got.lost, got.unseen), (False, (), ("Bigzug",)))

    def test_the_walk_and_the_line(self):
        self.assertEqual(
            classparty.meet_command(SPOT, 20000.0),
            "walk-to-spawn creature:9 max:20000 stay:2170",
        )
        self.assertEqual(
            classparty.meet_command(SPOT, guildroute.TRAINER_WALK_YARDS),
            "walk-to-spawn creature:9 stay:2170",
        )

    def test_the_first_to_arrive_is_held_for_the_rest(self):
        # #888: the helper that arrived first was let go and walked off to a
        # vendor before the leader came. The meeting walk asks the module to
        # hold it there for the whole meeting, inside the module's ceiling.
        meet = classparty.meet_command(SPOT, 20000.0)
        stay = int(meet.rsplit("stay:", 1)[1])
        self.assertGreaterEqual(
            stay,
            classparty.MEET_SECONDS
            + classparty.MEET_READS * classparty.MEET_READ_SECONDS,
        )
        self.assertLessEqual(stay, 2400)
        self.assertEqual(
            classparty.meet_line(a_run()),
            "class party: Chill, Dread meet Bigzug at Lizard for Group Job",
        )

    def test_a_planned_party_starts_by_meeting(self):
        self.assertTrue(classparty.PartyRun(1, "B", ("C",), 2000, "x", SPOT).meeting)
        run = a_run(meeting=True)
        run.drop(("Chill",))
        run.met()
        self.assertEqual((run.helpers, run.answers), (("Dread",), {"Dread": 12}))
        self.assertFalse(run.meeting)


def meet_rows(this, names):
    """The meeting walks `this` wrote, by name (they are written at once)."""
    meet = classparty.meet_command(SPOT, 20000.0)
    got = sorted(r[:3] for r in this.rows if r[2].startswith(classparty.MEET))
    return got == sorted((n, "job", meet) for n in names)


class TheBridgeMeetsAtTheObjective(unittest.TestCase):
    def test_far_helpers_meet_at_the_objective_before_party_up(self):
        across = mates(
            ("Bigzug", 20, CAVE, NEAR, 1),
            ("Far", 20, CAVE, (NEAR[0] + 800.0, NEAR[1]), 1),
        )
        one = qask(1, roles_needed="dps")
        asked = classask.plan_pass(helps_of("Bigzug"), across, {}, [one], [], NOW)
        self.assertEqual([r.member for r in asked.replies], ["Far"])
        answers = [yes(5, 1, "Far", "dps", "help")]
        quest_pass = classask.plan_pass(
            helps_of("Bigzug"), across, {}, [one], answers, NOW
        )
        (run,) = classparty.plan_starts(
            [one],
            answers,
            quest_pass,
            helps_of("Bigzug"),
            free_of(across),
            classparty.Board(),
            NOW,
            0.0,
        )
        self.assertTrue(run.meeting)
        self.assertEqual(run.route_context, {"Bigzug": (20, 1), "Far": (20, 1)})
        walking = {"Bigzug": THERE, "Far": at(800)}
        beside = {"Bigzug": THERE, "Far": at(40)}
        this = _Bridge(
            [FORMED, answer("applied", phase="ended")], stands=[walking, beside]
        )
        drive(this, run)
        meet = classparty.meet_command(run.spot, 20000.0)
        self.assertEqual(
            sorted(r[:3] for r in this.rows[:2]),
            [("Bigzug", "job", meet), ("Far", "job", meet)],
        )
        self.assertEqual(
            [r[2] for r in this.rows[2:]],
            [
                "party-up Far",
                classparty.walk_command(run.spot, 20000.0),
                "party-disband",
            ],
        )
        # Two reads of the snapshot, both after the walks and before party-up.
        self.assertEqual(this.stand_reads, [2, 2])
        self.assertIn(classparty.MEET_READ_SECONDS, this.slept)
        self.assertEqual(this.withdrawn, [])
        self.assertEqual(this.settled, [(1, True, False)])

    def test_no_party_up_while_a_helper_never_stands_beside_the_leader(self):
        this = _Bridge(
            [FORMED], stands=[{"Bigzug": THERE, "Chill": at(800), "Dread": at(500)}]
        )
        drive(this, a_run(meeting=True))
        self.assertTrue(meet_rows(this, ("Bigzug", "Chill", "Dread")))
        self.assertFalse([r for r in this.rows if r[2].startswith("party-")])
        self.assertEqual(len(this.stand_reads), classparty.MEET_READS)
        self.assertEqual(sorted(this.withdrawn), [11, 12])
        self.assertEqual(this._class_board.failures(1), 1)
        self.assertEqual(this.settled, [(1, False, True)])

    def test_a_helper_whose_walk_fails_is_withdrawn_and_barred(self):
        this = _Bridge([FORMED, answer("applied", phase="ended")], meet={"Chill": LOST})
        run = a_run(meeting=True)
        drive(this, run)
        self.assertTrue(meet_rows(this, ("Bigzug", "Chill", "Dread")))
        self.assertEqual(
            [r[2] for r in this.rows[3:]],
            ["party-up Dread", "party-walk creature:9 max:20000", "party-disband"],
        )
        self.assertEqual(this.withdrawn, [11])
        self.assertEqual(this._class_board.refused(), {1: frozenset({"Chill"})})
        self.assertEqual((run.helpers, run.answers), (("Dread",), {"Dread": 12}))
        self.assertEqual(this._class_board.failures(1), 0)
        self.assertEqual(this.settled, [(1, True, False)])
        again = classask.plan_pass(
            helps_of("Bigzug"),
            friends(),
            {},
            [qask(1)],
            [yes(12, 1, "Dread", "dps", "help")],
            NOW,
            refused=this._class_board.refused(),
        )
        self.assertNotIn("Chill", [r.member for r in again.replies])

    def test_a_helpers_permanent_meeting_road_is_saved_for_later_asks(self):
        refusal = guildroute.WalkAnswer(
            guildroute.ENDED,
            "Chill cannot walk to the Lizard: the way to the spawn crosses the "
            "other side's ground",
        )
        this = _Bridge(
            [FORMED, answer("applied", phase="ended")], meet={"Chill": refusal}
        )
        run = a_run(meeting=True)
        run.route_context = {"Bigzug": (20, 1), "Chill": (19, 1), "Dread": (21, 1)}
        drive(this, run)

        self.assertIn("party-up Dread", [r[2] for r in this.rows])
        chill = mates(("Chill", 19, CAVE, NEAR, 1))
        self.assertEqual(
            this._class_board.road_refused_helpers(chill),
            {2000: frozenset({"Chill"})},
        )

    def test_a_helper_the_clock_cuts_off_is_withdrawn_like_one_whose_walk_failed(self):
        this = _Bridge([FORMED, answer("applied", phase="ended")], meet={"Dread": HANG})
        with cut_off():
            drive(this, a_run(meeting=True))
        self.assertEqual(this.withdrawn, [12])
        self.assertEqual(this._class_board.refused(), {1: frozenset({"Dread"})})
        self.assertIn("party-up Chill", [r[2] for r in this.rows])

    def test_a_leader_that_does_not_arrive_fails_the_meeting(self):
        for how in (LOST, HANG):
            with self.subTest(how=how):
                this = _Bridge([FORMED], meet={"Bigzug": how})
                with cut_off():
                    drive(this, a_run(meeting=True))
                self.assertTrue(meet_rows(this, ("Bigzug", "Chill", "Dread")))
                self.assertFalse([r for r in this.rows if r[2].startswith("party-")])
                self.assertEqual(this.stand_reads, [])
                self.assertEqual(this.withdrawn, [])
                self.assertEqual(this._class_board.refused(), {})
                self.assertEqual(this._class_board.failures(1), 1)
                self.assertEqual(this._class_board.cooling(0.0), set())
                self.assertEqual(this.settled, [(1, False, False)])

    def test_every_helper_lost_fails_the_meeting(self):
        this = _Bridge([FORMED], meet={"Chill": LOST, "Dread": LOST})
        drive(this, a_run(meeting=True))
        self.assertFalse([r for r in this.rows if r[2].startswith("party-")])
        self.assertEqual(sorted(this.withdrawn), [11, 12])
        self.assertEqual(this._class_board.failures(1), 1)

    def test_missed_only_helper_replans_with_another_before_the_ask_expires(self):
        this = _Bridge([FORMED], meet={"Chill": LOST})
        run = a_run(meeting=True)
        run.drop(("Dread",))
        drive(this, run)
        self.assertEqual(this.settled, [(1, False, True)])
        self.assertEqual(this._class_board.cooling(0.0), set())
        barred = this._class_board.road_refused_helpers(friends(), now=0.0)
        self.assertIn("Chill", barred[2000])
        retry = classask.plan_pass(
            helps_of("Bigzug"),
            friends(),
            {},
            [qask(2, roles_needed="dps")],
            [],
            NOW,
            road_refused_helpers=barred,
        )
        self.assertEqual([r.member for r in retry.replies], ["Dread"])
        self.assertNotIn(
            "Chill",
            this._class_board.road_refused_helpers(
                friends(), now=classparty.MEET_MISS_SECONDS + 1e9
            ).get(2000, ()),
        )

    def test_a_meeting_walk_that_raises_loses_only_its_member(self):
        this = _Bridge([FORMED, answer("applied", phase="ended")])
        ids = iter(range(100, 200))

        def insert(holder, row):
            if holder == "Chill":
                raise RuntimeError("database gone")
            row_id = next(ids)
            this.rows.append((holder, row.kind, row.command, row.source))
            this.commands[row_id] = row.command
            return row_id

        with self.assertLogs(bridge.log, "ERROR"):
            drive(this, a_run(meeting=True), _insert_corps_row=insert)
        self.assertEqual(this.withdrawn, [11])
        self.assertIn("party-up Dread", [r[2] for r in this.rows])

    def test_a_meeting_walk_the_old_worldserver_does_not_know_marks_it_unsupported(
        self,
    ):
        old = guildroute.WalkAnswer(guildroute.ENDED, "x: malformed request: y")
        this = _Bridge([FORMED], meet={"Bigzug": old})
        drive(this, a_run(meeting=True))
        self.assertFalse(this._class_board.seats(1.0))

    def test_answerers_are_held_only_while_travelling_or_in_the_party(self):
        this = _Bridge([FORMED, answer("applied", phase="ended")], meet={"Chill": LOST})
        drive(this, a_run(meeting=True))
        everyone = {"Bigzug", "Chill", "Dread"}
        self.assertEqual(this.held_meeting, [everyone] * 3)
        # Chill's meeting failed: it is free while the party goes on without it.
        self.assertEqual(this.held_up, [{"Bigzug", "Dread"}])
        self.assertEqual(bridge._class_party_names(this), set())

        failed = _Bridge([FORMED], meet={"Bigzug": LOST})
        drive(failed, a_run(meeting=True))
        self.assertEqual(failed.held_meeting, [everyone] * 3)
        self.assertEqual(failed.held_up, [])
        self.assertEqual(classask.held_names(failed._class_board.runs()), set())


class TheWiring(unittest.TestCase):
    def test_the_rows_are_written_as_the_modules_kinds(self):
        source = (
            __import__("pathlib").Path(__file__).resolve().parents[1] / "bridge.py"
        ).read_text(encoding="utf-8")
        self.assertIn('guildcorps.Row("guild", classparty.up_command', source)
        self.assertIn('guildcorps.Row("job", classparty.walk_command', source)
        self.assertIn('guildcorps.Row("guild", classparty.DISBAND', source)
        self.assertIn('guildcorps.Row("job", classparty.meet_command', source)
        self.assertIn("asyncio.to_thread(_class_party_stands", source)

    def test_the_old_twenty_minute_hold_is_gone(self):
        self.assertFalse(hasattr(bridge, "_quest_ask_holders"))
        self.assertEqual(gs.ASK_MINUTES + gs.FILLED_GRACE_MINUTES, 20)


if __name__ == "__main__":
    unittest.main()


class TheHeldMeeting(unittest.TestCase):
    def run_(self):
        return classparty.PartyRun(1, "Bigzug", ("Chill", "Dread"), 2000, "x", SPOT)

    def test_a_held_refusal_is_named(self):
        self.assertTrue(classparty.held_refusal("character is held by another verb"))
        self.assertTrue(
            classparty.held_refusal(
                "Bigzug cannot walk to the Lizard: character is held by another verb"
            )
        )

    def test_full_bags_stop_the_party_hunt_with_the_reason(self):
        hunt = classparty.PartyHunt("hunt-spawn creature:1 item:2 count:1")
        hunt.row_id = 7
        said = "Whakk's hunt is refused: the character has no free bag slot"
        hunt.ended(classhunt.Answer(classhunt.BAGS_FULL, said), 100.0)
        self.assertEqual(hunt.command, "")
        self.assertEqual(hunt.stop_why, said)
        self.assertFalse(hunt.due(1000.0))

    def test_a_final_hunt_refusal_stops_the_party_with_the_reason(self):
        # #871: the module refusing the hunt for good (never) or for this pack
        # (elsewhere) left the party standing idle until its 28 minute clock
        # ran out, and the ask then read "timed out before quest credit".
        for state, said in (
            (classhunt.NEVER, "Whakk cannot hunt: the quest creature is not huntable"),
            (classhunt.ELSEWHERE, "Whakk cannot hunt here: no pack of it in reach"),
        ):
            hunt = classparty.PartyHunt("hunt-spawn creature:1 count:1")
            hunt.row_id = 7
            hunt.ended(classhunt.Answer(state, said), 100.0)
            self.assertEqual(hunt.command, "", state)
            self.assertEqual(hunt.stop_why, said, state)

    def test_a_worldserver_that_does_not_hunt_leaves_the_party_standing(self):
        hunt = classparty.PartyHunt("hunt-spawn creature:1 count:1")
        hunt.row_id = 7
        hunt.ended(classhunt.Answer(classhunt.UNSUPPORTED, "old worldserver"), 100.0)
        self.assertEqual(hunt.command, "")
        self.assertEqual(hunt.stop_why, "")

    def test_an_ordinary_refusal_waits_and_hunts_again(self):
        hunt = classparty.PartyHunt("hunt-spawn creature:1 item:2 count:1")
        hunt.row_id = 7
        hunt.ended(classhunt.Answer(classhunt.LATER, "busy", 60.0), 100.0)
        self.assertEqual(hunt.stop_why, "")
        self.assertTrue(hunt.due(161.0))

    def test_the_watch_ends_on_a_stopped_hunt(self):
        source = classparty_bridge_source()
        self.assertIn('if getattr(hunt, "stop_why", ""):', source)

    def test_a_busy_walker_is_held_too(self):
        # #1375: Whakk's Klaven's Tower meeting failed on these two.
        for said in (
            "Whakk cannot walk to Malformed Defias Drone: character is in combat",
            "Whakk cannot walk to Malformed Defias Drone: character is on a "
            "flight path",
            "character is logging out",
            "character is not in the world",
            "a walk is already under way for this character",
        ):
            self.assertTrue(classparty.held_refusal(said), said)

    def test_a_dead_or_unreachable_walker_is_not_held(self):
        self.assertFalse(classparty.held_refusal("character is dead"))
        self.assertFalse(classparty.held_refusal("no path to the target"))

    def test_other_endings_are_not_held(self):
        self.assertFalse(classparty.held_refusal("cut off after 2110 seconds"))
        self.assertFalse(classparty.held_refusal(""))
        self.assertFalse(classparty.held_refusal(None))

    def test_the_meeting_names_its_held_members_in_order(self):
        run = self.run_()
        run.walks["Dread"] = "character is held by another verb"
        run.walks["Bigzug"] = (
            "Bigzug cannot walk to the Lizard: character is held by another verb"
        )
        run.walks["Chill"] = "cut off after 2110 seconds"
        self.assertEqual(classparty.meeting_held(run), ("Bigzug", "Dread"))

    def test_a_meeting_with_no_held_walk_names_nobody(self):
        run = self.run_()
        run.walks["Bigzug"] = "cut off after 2110 seconds"
        self.assertEqual(classparty.meeting_held(run), ())
        self.assertEqual(classparty.meeting_held(self.run_()), ())

    def test_the_held_retry_is_bounded(self):
        self.assertTrue(classparty.MEET_HELD_RETRIES >= 1)
        self.assertTrue(classparty.MEET_HELD_WAIT_SECONDS > 0)


def classparty_bridge_source():
    import pathlib

    return (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
        encoding="utf-8"
    )
