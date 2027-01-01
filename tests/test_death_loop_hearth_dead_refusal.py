"""An escape hearth that met the member dead is asked again once it is alive.

WHY THIS EXISTS (#3844). The module serves a hearth row seconds after the
plan read the member alive, and a member that died in between answers
"character is dead". The module itself words that answer `Later`: what has to
change for the same row to succeed is a corpse run, and a corpse run ends on
its own. The stone spent nothing. But the refused row started the same hour of
cooldown as a hearth that landed, so while a death loop kills its member about
every quarter hour and a guild jobs pass comes about every twenty minutes, the
escape was asked once and then stood by for the rest of the hour: the member
died again before any pass could ask once more.

WHAT CHANGES. The dead answer joins the passing hearth answers (#2152): the
row holds the short retry, not the hour, so the next pass asks again -- and
the step asks again inside itself on the recall rhythm, so the ask that lands
is the first one after the member is alive. The asks are bounded: after
DEAD_HEARTH_RETRIES of them in an hour the row holds the hour again, and a
member that already left the loop's zone is never asked a second hearth (the
zone guard stood before this change and stands after it).
"""

import asyncio
import unittest
from unittest import mock

import deathloop
import guildjobs
import retrygate
from test_guildlevel_open_quests import (
    HILLSBRAD,
    member,
)

NAME = "Looper"
EASTERN_KINGDOMS = 0
GOLDSHIRE_INN = (-9459.0, 43.0)
ELWYNN = 12
DEAD = "character is dead"
# The stand-down's reason word at the designed bound of three asks an hour,
# written out so the suite runs against a tree that has none of this yet.
STAND_DOWN = "escape hearth met it dead 3 time(s) this hour"


def hearth_row(age, status="error", reason=DEAD, name=NAME):
    return {
        "id": 1,
        "target_name": name,
        "command": "use",
        "source": guildjobs.source_for("hearth", name),
        "status": status,
        "age": age,
        "result": '{"outcome":"refused","reason":"%s","retry":"later"}' % reason
        if reason
        else "",
    }


def applied_hearth_row(age, name=NAME):
    return {
        "id": 1,
        "target_name": name,
        "command": "use",
        "source": guildjobs.source_for("hearth", name),
        "status": "applied",
        "age": age,
        "result": "",
    }


def recent(*rows):
    return guildjobs.recent_from_rows(list(rows))


def looper(**over):
    base = dict(
        rewarded=frozenset(),
        home_map=EASTERN_KINGDOMS,
        home_x=GOLDSHIRE_INN[0],
        home_y=GOLDSHIRE_INN[1],
        home_zone=ELWYNN,
    )
    base.update(over)
    return member(NAME, **base)


def loop_of():
    return deathloop.Loop(
        name=NAME,
        zone=HILLSBRAD,
        map_id=EASTERN_KINGDOMS,
        deaths=7,
        killer="Hillsbrad Farmer",
        level=26,
        first_age=3000,
        last_age=120,
    )


# Rows of one ask stand seconds apart and one ask's rows share an age minute;
# two asks stand at least a guild jobs pass apart. Ages are hand-worked from
# the burst window: rows within guildjobs.RESUME_ASK_BURST_MINUTES of the ask
# they belong to count once.
ONE_ASK = (41, 40)
TWO_ASKS = ONE_ASK + (21, 20)
THREE_ASKS = (56, 55, 36, 35, 16, 15)


class TheDeadAnswerDoesNotStartTheHour(unittest.TestCase):
    """A hearth refused for a dead member spent no stone and teaches nothing
    about the destination; it waits the short retry like the answers a fight
    or a step stopped (#2152), not the hour a landed hearth holds."""

    def test_the_dead_answer_waits_the_short_retry(self):
        rows = recent(hearth_row(guildjobs.LEVEL_TRANSIENT_RETRY_MINUTES))
        self.assertFalse(guildjobs._cooling(looper(), "hearth", rows))

    def test_it_still_waits_inside_the_short_retry(self):
        rows = recent(hearth_row(guildjobs.LEVEL_TRANSIENT_RETRY_MINUTES - 1))
        self.assertTrue(guildjobs._cooling(looper(), "hearth", rows))

    def test_a_hearth_that_landed_still_cools_for_the_hour(self):
        rows = recent(applied_hearth_row(30))
        self.assertTrue(guildjobs._cooling(looper(), "hearth", rows))

    def test_an_answer_that_will_not_change_still_cools_for_the_hour(self):
        rows = recent(hearth_row(30, reason="hearthstone is on cooldown"))
        self.assertTrue(guildjobs._cooling(looper(), "hearth", rows))

    def test_the_dead_answer_is_named_as_the_module_words_it(self):
        # The module's own literal (overseer_decisions.h, the refusal table's
        # Dead), not this suite's shorthand.
        self.assertEqual(guildjobs.DEAD_HEARTH_REFUSAL, DEAD)
        self.assertIn(DEAD, guildjobs.PASSING_HEARTH_REASONS)


class TheEscapeAsksAgainOnceTheMemberIsAlive(unittest.TestCase):
    def test_the_escape_is_issued_at_the_next_pass(self):
        # One ask, refused dead a pass ago: the member is alive again, and the
        # escape asks once more.
        rows = recent(hearth_row(20))
        step = guildjobs.death_loop_hearth(looper(), loop_of(), rows)
        self.assertIsNotNone(step)
        self.assertEqual(step.rows[0].kind, "hearth")

    def test_the_escape_waits_inside_the_short_retry(self):
        rows = recent(hearth_row(2))
        self.assertIsNone(guildjobs.death_loop_hearth(looper(), loop_of(), rows))

    def test_the_escape_waits_the_hour_after_a_hearth_that_landed(self):
        rows = recent(applied_hearth_row(30))
        self.assertIsNone(guildjobs.death_loop_hearth(looper(), loop_of(), rows))

    def test_no_second_hearth_once_the_member_has_left_the_zone(self):
        # The member revived, walked out of the loop's zone on its own, and its
        # dead-refused ask still stands: the zone guard says no hearth, as
        # before this change.
        rows = recent(hearth_row(20))
        gone = looper(zone_id=ELWYNN)
        self.assertIsNone(guildjobs.death_loop_hearth(gone, loop_of(), rows))

    def test_two_dead_asks_still_ask(self):
        rows = recent(*[hearth_row(age) for age in TWO_ASKS])
        step = guildjobs.death_loop_hearth(looper(), loop_of(), rows)
        self.assertIsNotNone(step)

    def test_three_dead_asks_stand_the_escape_down_for_the_hour(self):
        rows = recent(*[hearth_row(age) for age in THREE_ASKS])
        self.assertIsNone(guildjobs.death_loop_hearth(looper(), loop_of(), rows))

    def test_the_reason_line_names_the_stand_down(self):
        rows = recent(*[hearth_row(age) for age in THREE_ASKS])
        self.assertEqual(
            guildjobs._death_loop_reason(looper(), loop_of(), None, rows),
            STAND_DOWN,
        )

    def test_the_stand_down_is_named_inside_the_short_retry_too(self):
        """The newest dead answer also holds the short retry, and "hearth
        cooling" would hide why the escape stands down for the hour."""
        rows = recent(*[hearth_row(age) for age in (45, 25, 1)])
        self.assertEqual(
            guildjobs._death_loop_reason(looper(), loop_of(), None, rows),
            STAND_DOWN,
        )

    def test_a_single_dead_ask_inside_the_short_retry_is_cooling(self):
        self.assertEqual(
            guildjobs._death_loop_reason(
                looper(), loop_of(), None, recent(hearth_row(1))
            ),
            "hearth cooling",
        )


class TheAskCount(unittest.TestCase):
    """The bound counts asks, not rows: the asks of one pass stand seconds
    apart and would otherwise spend the bound in a single pass."""

    def test_rows_of_one_ask_count_once(self):
        rows = recent(*[hearth_row(age) for age in ONE_ASK + (21,)])
        self.assertEqual(guildjobs.dead_hearth_asks(NAME, rows), 2)

    def test_each_pass_is_one_ask(self):
        rows = recent(*[hearth_row(age) for age in THREE_ASKS])
        self.assertEqual(guildjobs.dead_hearth_asks(NAME, rows), 3)

    def test_the_burst_window_splits_two_asks(self):
        # 10 and 6 sit inside the burst window of one ask; 4 is past it.
        rows = recent(*[hearth_row(age) for age in (10, 6, 4)])
        self.assertEqual(guildjobs.dead_hearth_asks(NAME, rows), 2)

    def test_the_count_reads_only_this_hour(self):
        rows = recent(hearth_row(61), hearth_row(20))
        self.assertEqual(guildjobs.dead_hearth_asks(NAME, rows), 1)

    def test_another_members_rows_count_for_nothing(self):
        rows = recent(*[hearth_row(age, name="Other") for age in THREE_ASKS])
        self.assertEqual(guildjobs.dead_hearth_asks(NAME, rows), 0)

    def test_a_landed_hearth_is_no_dead_ask(self):
        rows = recent(applied_hearth_row(10))
        self.assertEqual(guildjobs.dead_hearth_asks(NAME, rows), 0)


class TheSharedGateDoesNotGiveUpOnADeadMembersHearth(unittest.TestCase):
    """The step runner asks this gate first (bridge._run_job_step): the asks
    of one pass would burn the give-up run in a single pass if the dead
    answer counted toward it."""

    def gate(self, rows):
        source = guildjobs.source_for("hearth", NAME)
        return retrygate.hold(rows, passing=guildjobs.retry_passing(source))

    def test_a_run_of_dead_refusals_holds_nothing(self):
        rows = [hearth_row(1 + 3 * i) for i in range(retrygate.GIVE_UP_AFTER + 1)]
        self.assertIsNone(self.gate(rows))

    def test_a_landing_still_ends_the_run(self):
        rows = [hearth_row(16), hearth_row(12), hearth_row(8), applied_hearth_row(4)]
        self.assertIsNone(self.gate(rows))

    def test_a_lasting_hearth_refusal_still_gives_up(self):
        rows = [
            hearth_row(1 + 3 * i, reason="hearthstone is on cooldown")
            for i in range(retrygate.GIVE_UP_AFTER)
        ]
        self.assertEqual(self.gate(rows).kind, retrygate.GAVE_UP)


class TheStepAsksAgainWhileTheMemberIsDead(unittest.TestCase):
    """`Bridge._recall_row` driven with the row writes and answers stubbed:
    the ask that lands is the first one after the member is alive."""

    ROW = guildjobs.guildcorps.Row(
        "hearth", "use", "", guildjobs.source_for("hearth", NAME)
    )
    STEP = guildjobs.guildcorps.Step(
        NAME,
        "hearth",
        0,
        "%s hearths home to town%s" % (NAME, guildjobs.LOOP_HEARTH_ERRAND),
        rows=(ROW,),
    )

    def drive(self, answers):
        from test_guildsocial_bridge import bridge

        asked, slept = [], []
        queue = list(answers)

        def insert(holder, row):
            asked.append(row.command)
            return len(asked)

        async def answer(row_id, seconds):
            return queue.pop(0) if queue else {}

        async def nap(seconds):
            slept.append(seconds)

        this = type("B", (), {"_await_corps_answer": staticmethod(answer)})()
        with (
            mock.patch.object(bridge, "_insert_corps_row", insert),
            mock.patch.object(bridge.asyncio, "sleep", nap),
            mock.patch.object(bridge, "_own_walk_open", return_value={}),
            mock.patch.object(bridge, "_cannot_hearth_now", return_value=False),
        ):
            went = asyncio.run(bridge.Bridge._recall_row(this, self.STEP, self.ROW))
        return went, asked, slept

    def test_a_dead_answer_asks_again_and_lands_once_alive(self):
        dead = {"status": "error", "detail": DEAD}
        went, asked, slept = self.drive([dead] * 3 + [{"status": "applied"}])
        self.assertTrue(went)
        self.assertEqual(asked, ["use"] * 4)
        self.assertEqual(slept, [guildjobs.RECALL_ASK_SECONDS] * 3)

    def test_a_dead_member_is_asked_no_more_than_the_cap(self):
        dead = {"status": "error", "detail": DEAD}
        went, asked, _ = self.drive([dead] * 50)
        self.assertFalse(went)
        self.assertEqual(len(asked), guildjobs.RECALL_ATTEMPTS)

    def test_an_answer_that_will_not_change_stops_the_asking(self):
        went, asked, slept = self.drive(
            [
                {"status": "error", "detail": DEAD},
                {
                    "status": "error",
                    "detail": "home is where the character already stands",
                },
            ]
        )
        self.assertFalse(went)
        self.assertEqual(len(asked), 2)
        self.assertEqual(slept, [guildjobs.RECALL_ASK_SECONDS])

    def test_a_landed_hearth_stops_the_asking(self):
        went, asked, slept = self.drive([{"status": "applied"}])
        self.assertTrue(went)
        self.assertEqual(len(asked), 1)
        self.assertEqual(slept, [])


if __name__ == "__main__":
    unittest.main()
