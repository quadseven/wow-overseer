"""One member's error costs that member its pass, and nobody else theirs (#4469).

The guild jobs plan asks its members one after the other, and each writes to the
books they share: the guild's step counts, the realm's free far walks, hunts and
crossings, the busy names and the hunt clock. The tests here let one member take
all it would and then raise, with every one of those counts so tight that
anything it kept is a step somebody else does not get. The expected plan is the
same members' plan with no such member in it.
"""

import asyncio
import contextlib
import dataclasses
import os
import types
import unittest
from unittest import mock

import classhunt
import classquest
import familyclass
import guildjobs
from test_classhunt import BESIDE, HUNTING
from test_classquest import book, class_plan, who
from test_classquest_far_walk import far_member
from test_crossing_slots import crosser
from test_guildjobs_death_loop import loop_of
from test_guildlevel_cross_allowance import islander
from test_guildlevel_outleveled import plan as level_plan
from test_guildsocial_bridge import bridge
from test_waiting_class_step_rungs import REFUSED_AGES, refused_rows, held, planned

# Planned before every other member here: it has the highest level.
BAD = "Aa"
NOW = 10_000.0


@contextlib.contextmanager
def raising(function, name=BAD, after=False):
    """guildjobs.<function> raises for the member `name`: at once, or `after`
    it has done its work."""
    real = getattr(guildjobs, function)

    def stand_in(member, *args, **kwargs):
        mine = getattr(member, "name", None) == name
        if mine and not after:
            raise KeyError("spot")
        result = real(member, *args, **kwargs)
        if mine:
            raise KeyError("spot")
        return result

    with mock.patch.object(guildjobs, function, stand_in):
        yield


def no_bag_steps():
    """A pass whose guild has used its bag steps (#2611), as `per_guild=0` is one
    that has used the shared ones: a held member's bag trip is left to the
    standing steps."""
    return mock.patch.object(guildjobs, "SEAT_BAG_STEPS_PER_GUILD", 0)


def moves(result):
    return [(s.holder, s.action, [r.command for r in s.rows]) for s in result.steps]


class OneMemberRaises(unittest.TestCase):
    def planned(self, members, function="_plan_ordered_member", after=True, **kw):
        """The plan with BAD raising in `function`; its error is checked."""
        with (
            raising(function, after=after),
            self.assertLogs("guildjobs", level="ERROR") as said,
        ):
            result = class_plan(members, now=NOW, **kw)
        self.assertEqual(len(said.records), 1)
        self.assertIn(BAD, said.records[0].getMessage())
        self.assertIs(said.records[0].exc_info[0], KeyError)
        self.assertIn("Traceback", said.output[0])
        return result

    def same(self, result, expected):
        """Everybody else's plan is `expected`, and BAD is in it by its line."""
        self.assertEqual(moves(result), moves(expected))
        lines = dict(result.lines)
        self.assertIn("left out", lines.pop(BAD))
        self.assertEqual(lines, expected.lines)
        for part in ("notes", "helps", "class_holds", "owed", "boat_waits"):
            self.assertEqual(getattr(result, part), getattr(expected, part), part)

    def test_the_guild_keeps_every_step_the_failed_member_was_counted_for(self):
        cap = guildjobs.CLASSQUEST_STEPS_PER_GUILD
        rest = [
            who("Rest%d" % i, level=20, quests_done=frozenset({1505}))
            for i in range(cap)
        ]
        bad = who(BAD, level=40, quests_done=frozenset({1505}))
        expected = class_plan(rest)
        self.assertEqual(len(expected.steps), cap)
        self.same(self.planned([bad, *rest]), expected)

    def test_its_far_walk_slot_goes_to_the_next_member(self):
        rest = [far_member("Bb", 20)]
        expected = class_plan(rest, far_slots=1)
        self.assertEqual([s.holder for s in expected.steps], ["Bb"])
        self.same(self.planned([far_member(BAD, 40), *rest], far_slots=1), expected)

    def test_its_hunt_slot_and_its_hunt_clock_are_given_back(self):
        def clock():
            hunts = classquest.Hunts()
            hunts.slots = classhunt.Slots(1)
            # A hunt of BAD's that this pass would call stalled.
            spot = book().quests[1498].fields[0]
            hunts.observe(BAD, 1498, 0, spot, NOW - 3600)
            return hunts

        rest = [who("Bb", level=20, **HUNTING, **BESIDE)]
        bad = who(BAD, level=40, **HUNTING, **BESIDE)
        hunts, alone = clock(), clock()
        before = hunts.get(BAD)
        expected = class_plan(rest, hunts=alone, now=NOW)
        self.assertEqual([s.holder for s in expected.steps], ["Bb"])
        self.same(self.planned([bad, *rest], hunts=hunts), expected)
        self.assertEqual(hunts.get(BAD), before)
        self.assertEqual(hunts.get("Bb"), alone.get("Bb"))
        self.assertEqual(hunts.slots.holders, {"Bb"})
        self.assertEqual(hunts.slots.free, 0)

    def test_its_crossing_goes_to_the_next_member(self):
        rest = [crosser("Bb")]
        expected = class_plan(rest, cross_slots=1)
        self.assertEqual([s.holder for s in expected.steps], ["Bb"])
        # BAD would go first: it hands in a finished quest.
        ready = {"quest_log": {1498: classquest.STATUS_COMPLETE}}
        bad = crosser(BAD, level=60, **ready)
        both = class_plan([bad, *rest], cross_slots=1)
        self.assertEqual([s.holder for s in both.steps], [BAD])
        self.same(self.planned([bad, *rest], cross_slots=1), expected)
        # The same when it raises in its turn at the crossings.
        turn = self.planned([bad, *rest], "_cross_first", cross_slots=1)
        self.assertEqual(moves(turn), moves(expected))

    def test_a_member_that_raises_when_its_crossing_is_refused(self):
        lucky = crosser("Bb", quest_log={1498: classquest.STATUS_COMPLETE})
        expected = class_plan([lucky], cross_slots=1)
        bad = crosser(BAD, level=60)
        result = self.planned([bad, lucky], "_miss_crossing", cross_slots=1)
        self.same(result, expected)
        self.assertEqual(result.boat_standby, ())

    def test_the_standing_steps_go_to_the_members_that_do_not_raise(self):
        """BAD raises once its standing step is started, then once its step is
        only kept for that part: neither leaves a step, a count or a slot."""
        count = guildjobs.STANDING_STEPS_PER_GUILD
        rest = ["Stand%d" % i for i in range(count)]
        # BAD's newest row is the oldest, so its turn is the first.
        rows = [r for n in rest for r in refused_rows(n, (20, *REFUSED_AGES[1:]))]
        rows += refused_rows(BAD)

        def plan(names):
            members = [held(n) for n in names]
            with no_bag_steps():
                return planned(members, rows, per_guild=0, far_slots=count, now=NOW)

        expected = plan(rest)
        self.assertEqual({s.holder for s in expected.steps}, set(rest))
        both = {s.holder for s in plan([BAD, *rest]).steps}
        self.assertIn(BAD, both)
        self.assertEqual(len(both), count)
        for function in ("_start_standing_step", "_plan_ordered_member"):
            with (
                self.subTest(function=function),
                raising(function, after=True),
                self.assertLogs("guildjobs", level="ERROR") as said,
            ):
                result = plan([BAD, *rest])
                self.assertEqual(moves(result), moves(expected))
                self.assertEqual(result.class_instead, expected.class_instead)
                self.assertIn("left out", result.lines[BAD])
                self.assertEqual(len(said.records), 1)

    def test_a_member_whose_owed_quest_cannot_be_read(self):
        rest = [who("Bb", quests_done=frozenset({1505}))]
        bad = who(BAD, quests_done=frozenset({1505}))
        expected = class_plan(rest)
        self.same(
            self.planned([bad, *rest], "_planned_class_owed", after=False), expected
        )

    def test_an_error_after_its_step_was_given_leaves_the_step(self):
        """The hold and the log lines are read once every step is given out."""
        members = [who(n, quests_done=frozenset({1505})) for n in (BAD, "Bb")]
        expected = class_plan(members)
        self.assertEqual([s.holder for s in expected.steps], [BAD, "Bb"])
        result = self.planned(members, "progress_mark", after=False)
        self.assertEqual(moves(result), moves(expected))
        self.assertEqual(result.lines, expected.lines)
        self.assertEqual(set(result.owed), {"Bb"})

    def test_a_death_loops_line_names_the_member_an_error_left_out(self):
        members = [who(BAD), who("Bb")]
        loops = {BAD: loop_of(BAD), "Bb": loop_of("Bb")}
        for function in ("_plan_ordered_member", "_loop_line_reason"):
            with self.subTest(function=function):
                expected = class_plan([members[1]], loops={"Bb": loops["Bb"]})
                result = self.planned(members, function, after=False, loops=loops)
                others = [n for n in result.loop_lines if not n.startswith(BAD)]
                self.assertEqual(others, list(expected.loop_lines))
        result = self.planned(members, after=False, loops=loops)
        self.assertIn("an error left it out", result.loop_lines[0])

    def test_a_starting_land_line_that_raises_costs_only_that_line(self):
        fighting = [
            dataclasses.replace(islander(n, 28), in_combat=True) for n in (BAD, "Bb")
        ]
        self.assertEqual(len(level_plan(fighting).isle_lines), 2)
        with (
            raising("_isle_line_reason"),
            self.assertLogs("guildjobs", level="ERROR") as said,
        ):
            (line,) = level_plan(fighting).isle_lines
        self.assertTrue(line.startswith("Bb "), line)
        self.assertIn(BAD, said.records[0].getMessage())

    def test_every_error_is_logged_and_the_others_are_planned(self):
        members = [
            who(n, quests_done=frozenset({1505})) for n in (BAD, "Bb", "Cc", "Dd")
        ]
        with (
            raising("_plan_ordered_member", BAD),
            raising("_plan_ordered_member", "Cc"),
        ):
            for _pass in range(2):
                with self.assertLogs("guildjobs", level="ERROR") as said:
                    result = class_plan(members)
                self.assertEqual(len(said.records), 2)
                self.assertEqual([s.holder for s in result.steps], ["Bb", "Dd"])


def changeable(part, path, found):
    """path -> every object in a pass's books that a member's planning could
    change in place. What is neither a container, an object with fields of its
    own nor frozen fails, so a new kind of book cannot be missed."""
    if isinstance(part, (dict, list, set)):
        found[path] = part
        held = part.items() if isinstance(part, dict) else enumerate(part)
    elif isinstance(part, (str, int, float, tuple, frozenset, type(None))):
        return found
    elif dataclasses.is_dataclass(part) and part.__dataclass_params__.frozen:
        return found
    else:
        found[path] = part
        held = vars(part).items()
    for key, value in held:
        changeable(value, "%s.%s" % (path, key), found)
    return found


class TheCopiedBooks(unittest.TestCase):
    def test_a_copy_shares_nothing_a_members_planning_can_change(self):
        """The books of a pass that filled them: slots taken, a crossing
        queued, a hunt on the clock, steps started and one kept for later."""
        hunts = classquest.Hunts()
        hunts.slots = classhunt.Slots(1)
        members = [
            who("Hunter", **HUNTING, **BESIDE),
            far_member("Walker", 20),
            crosser("Sailor", quest_log={1498: classquest.STATUS_COMPLETE}),
            held("Stander"),
        ]
        seen = []
        real = guildjobs._finish_plan

        def finish(inputs, state):
            seen.append(state)
            return real(inputs, state)

        with no_bag_steps(), mock.patch.object(guildjobs, "_finish_plan", finish):
            planned(
                members,
                refused_rows("Stander"),
                hunts=hunts,
                now=NOW,
                per_guild=0,
                far_slots=2,
                cross_slots=1,
            )
        (state,) = seen
        self.assertEqual(hunts.slots.holders, {"Hunter"})
        self.assertIsNotNone(hunts.get("Hunter"))
        self.assertIn("Walker", state.far.holders)
        self.assertEqual(state.boats.slots.holders, {"Sailor"})
        self.assertTrue(state.boats.asks and state.standing)
        for name, book_of in (("state", state), ("hunts", hunts)):
            old = changeable(book_of, name, {})
            new = changeable(guildjobs._copied(book_of), name, {})
            self.assertEqual(old.keys(), new.keys())
            self.assertEqual([p for p in old if old[p] is new[p]], [])


class TheFamilyPass(unittest.TestCase):
    """The pass the ticket's error ended, from the bridge's read to its log."""

    def run_pass(self, members):
        facts = dict(
            members=[],
            masters={},
            crafters={},
            stones=(),
            recent=(),
            pending=(),
            class_book=book(),
            family_members=members,
        )
        connection = mock.MagicMock()
        cursor = connection.__enter__.return_value.cursor.return_value
        cursor.__enter__.return_value.fetchall.return_value = []

        async def go():
            runner = bridge.Bridge(frozenset())
            with mock.patch.object(
                runner, "_run_job_step", new_callable=mock.AsyncMock
            ) as run:
                await runner._guild_jobs_once(
                    types.SimpleNamespace(key="Fam", leader="Bb")
                )
                await asyncio.gather(*runner._mail_walk_tasks)
            return [call.args[0].holder for call in run.await_args_list]

        with (
            mock.patch.multiple(
                bridge.discord,
                Intents=mock.Mock(),
                AllowedMentions=mock.Mock(),
                create=True,
            ),
            mock.patch.dict(os.environ, {familyclass.ENV_SWITCH: "on"}),
            mock.patch.multiple(
                bridge,
                _names_of=mock.Mock(return_value=tuple(m.name for m in members)),
                _fetch_job_facts=mock.Mock(return_value=facts),
                _connect=mock.Mock(return_value=connection),
                _fetch_queue_roster=mock.Mock(
                    return_value=[{"name": m.name, "family": "Fam"} for m in members]
                ),
                _kept_with_bank_policy=lambda *_: {},
                _guild_campaign_door=lambda *_: "",
                _job_leveling=lambda _: None,
                _TOWN_ERRANDS={},
            ),
            self.assertLogs(level="INFO") as said,
        ):
            started = asyncio.run(go())
        return started, said

    def test_the_others_start_and_the_pass_says_how_many(self):
        members = [
            who(
                n,
                role=guildjobs.FAMILY,
                quests_done=frozenset({1505}),
                x=186.0,
                y=-3597.0,
            )
            for n in (BAD, "Bb")
        ]
        self.assertEqual(self.run_pass(members)[0], [BAD, "Bb"])
        # The class move itself raises: in the giver's ground read, then in the
        # plan. Neither ends the pass.
        with raising("_class_move"):
            started, said = self.run_pass(members)
        self.assertEqual(started, ["Bb"])
        self.assertTrue(
            [n for n in said.output if "started 1 step(s) for family Fam" in n]
        )
        errors = [r for r in said.records if r.levelname == "ERROR"]
        self.assertEqual([r.name for r in errors], ["wow-overseer", "guildjobs"])
        for record in errors:
            self.assertIn(BAD, record.getMessage())
            self.assertIn("KeyError", record.getMessage())
            self.assertIs(record.exc_info[0], KeyError)


if __name__ == "__main__":
    unittest.main()
