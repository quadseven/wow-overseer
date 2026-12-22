"""A class hunt the planner moved to another pack is a new job (#4431).

The shared retry gate (retrygate.hold, read by bridge._retry_held before a
step's first row) read a member's newest rows of the step's source and nothing
else. A class quest's walks all share one source per member, so after the
module refused the walk to one pack for the pack's own sake (the way crosses
the other side's ground, the first step goes over a drop, the walk stopped
getting nearer), the planner moved the hunt to the next pack at once
(guildjobs.refused_marks, class_avoid) and the gate held the new pack for the
old pack's whole wait: up to six hours for a refusal for good, three after a
give-up. The member stood still meanwhile.

The rows below are shaped on the dev realm's recorded rows of 2026-12-21
(result heads as the module wrote them; the member names are invented): a
walk refused for good for the other side's ground, then the planner moving
between that pack and a second one also across the other side's ground; five
stalls in a row at one pack before a walk to another arrived; and a member in
combat, whose refusal says nothing about the pack.
"""

import json
import types
import unittest

import classquest
import guildjobs
import retrygate

NAME = "Mudfoot"
WALK_SOURCE = guildjobs.source_for(classquest.ACTION + "-walk", NAME)
PACK_A = "walk-to-spawn creature:9955 max:20000"
PACK_B = "walk-to-spawn creature:19151 max:20000"

OTHER_SIDE = "the way to the spawn crosses the other side's ground"
STALLED = "stopped getting nearer the spawn"
IN_COMBAT = "character is in combat"


def result(reason, **flags):
    out = {"outcome": "refused", "reason": reason}
    out.update(flags)
    out.update(goal="spawn", character=NAME)
    return json.dumps(out)


def other_side(command, age, row_id):
    return {
        "id": row_id,
        "command": command,
        "status": "error",
        "age": age,
        "result": result(OTHER_SIDE, retryable=False, transient=False),
    }


def stalled(command, age, row_id):
    return {
        "id": row_id,
        "command": command,
        "status": "unchanged",
        "age": age,
        "result": result(STALLED, retryable=True, transient=False),
    }


def in_combat(command, age, row_id):
    return {
        "id": row_id,
        "command": command,
        "status": "error",
        "age": age,
        "result": result(IN_COMBAT, retryable=True, transient=True),
    }


def delivered(command, age, row_id):
    return {
        "id": row_id,
        "command": command,
        "status": "applied",
        "age": age,
        "result": json.dumps({"outcome": "arrived", "reason": "", "goal": "spawn"}),
    }


def gate(rows, command, source=WALK_SOURCE):
    """The hold the bridge reads for a step whose first row is `command`."""
    return retrygate.hold(
        rows,
        passing=guildjobs.retry_passing(source),
        command=command,
        targeted=guildjobs.retry_targeted(source),
    )


class TheTargetIsPartOfTheJob(unittest.TestCase):
    def test_a_class_walk_source_names_the_spawn_refusals_as_the_target_s(self):
        self.assertEqual(
            guildjobs.retry_targeted(WALK_SOURCE), classquest.SPAWN_REFUSALS
        )
        hunt = guildjobs.source_for(classquest.ACTION, NAME)
        self.assertEqual(guildjobs.retry_targeted(hunt), classquest.SPAWN_REFUSALS)

    def test_other_sources_key_on_the_source_alone(self):
        for action in (classquest.CROSS_ACTION, "gear", "hearth", "train"):
            source = guildjobs.source_for(action, NAME)
            self.assertEqual(guildjobs.retry_targeted(source), frozenset(), action)

    def test_a_row_s_command_is_read(self):
        self.assertEqual(retrygate.tried(other_side(PACK_A, 3, 1)).command, PACK_A)


class AHuntMovedToAnotherPack(unittest.TestCase):
    def test_a_pack_refused_for_good_does_not_hold_the_next_pack(self):
        rows = [other_side(PACK_A, 20, 2205452)]
        self.assertEqual(gate(rows, PACK_A).kind, retrygate.PERMANENT)
        self.assertIsNone(gate(rows, PACK_B))

    def test_a_pack_given_up_after_five_stalls_does_not_hold_the_next_pack(self):
        rows = [stalled(PACK_A, 10 + 60 * i, 2223467 - i) for i in range(5)]
        self.assertEqual(gate(rows, PACK_A).kind, retrygate.GAVE_UP)
        self.assertIsNone(gate(rows, PACK_B))

    def test_the_same_pack_asked_again_still_waits(self):
        rows = [other_side(PACK_A, 300, 2205452)]
        hold = gate(rows, PACK_A)
        self.assertEqual(hold.kind, retrygate.PERMANENT)
        self.assertEqual(hold.minutes_left, retrygate.PERMANENT_MINUTES - 300)

    def test_a_refusal_about_the_member_holds_every_pack(self):
        rows = [in_combat(PACK_A, 1 + 2 * i, 2233643 - i) for i in range(5)]
        for command in (PACK_A, PACK_B):
            self.assertEqual(gate(rows, command).kind, retrygate.GAVE_UP, command)

    def test_a_refusal_about_the_member_at_the_new_pack_counts_with_the_old(self):
        # The run is the combat refusal and the old pack's own; its kind is
        # the newest refusal's, as the gate has always read a run.
        rows = [
            in_combat(PACK_B, 2, 3),
            other_side(PACK_A, 30, 2),
        ]
        for command in (PACK_A, PACK_B):
            hold = gate(rows, command)
            self.assertEqual(hold.kind, retrygate.BACKOFF, command)
            self.assertEqual(hold.failures, 2 if command == PACK_A else 1, command)

    def test_without_a_command_the_gate_keys_on_the_source_as_before(self):
        rows = [other_side(PACK_A, 20, 1)]
        self.assertEqual(retrygate.hold(rows).kind, retrygate.PERMANENT)
        self.assertEqual(retrygate.hold(rows, command=PACK_B).kind, retrygate.PERMANENT)


class ASuccessAtAnotherPack(unittest.TestCase):
    """A walk delivered at the moved pack says nothing of the refused pack.
    refused_marks keeps the planner off a refused pack for only
    classquest.SPAWN_REFUSED_MINUTES, shorter than a refusal for good holds,
    so the gate itself must keep the refused pack's run."""

    def test_the_plan_s_mark_is_shorter_than_a_refusal_for_good(self):
        self.assertLess(classquest.SPAWN_REFUSED_MINUTES, retrygate.PERMANENT_MINUTES)

    def test_a_pack_refused_for_good_stays_held_after_the_next_pack_arrives(self):
        rows = [delivered(PACK_B, 30, 3), other_side(PACK_A, 200, 2)]
        hold = gate(rows, PACK_A)
        self.assertEqual(hold.kind, retrygate.PERMANENT)
        self.assertEqual(hold.minutes_left, retrygate.PERMANENT_MINUTES - 200)
        self.assertIsNone(gate(rows, PACK_B))

    def test_a_pack_given_up_stays_given_up_after_the_next_pack_arrives(self):
        rows = [delivered(PACK_B, 5, 10)] + [
            stalled(PACK_A, 10 + 20 * i, 9 - i) for i in range(5)
        ]
        self.assertEqual(gate(rows, PACK_A).kind, retrygate.GAVE_UP)

    def test_a_success_at_the_same_pack_ends_its_run(self):
        rows = [delivered(PACK_A, 30, 3), other_side(PACK_A, 200, 2)]
        self.assertIsNone(gate(rows, PACK_A))

    def test_a_success_anywhere_ends_a_refusal_about_the_member(self):
        rows = [delivered(PACK_B, 30, 3), in_combat(PACK_A, 40, 2)]
        self.assertIsNone(gate(rows, PACK_A))

    def test_a_source_with_nothing_targeted_ends_the_run_at_any_success(self):
        source = guildjobs.source_for(classquest.CROSS_ACTION, NAME)
        rows = [delivered(PACK_B, 30, 3), other_side(PACK_A, 200, 2)]
        self.assertIsNone(gate(rows, PACK_A, source))

    def test_the_plan_holds_the_refused_pack_after_the_next_pack_arrives(self):
        m = types.SimpleNamespace(name=NAME)
        rows = [delivered(PACK_B, 30, 3), other_side(PACK_A, 200, 2)]
        recent = guildjobs.recent_from_rows(
            [dict(r, target_name=NAME, source=WALK_SOURCE) for r in rows]
        )
        step = types.SimpleNamespace(
            action=classquest.ACTION,
            walk=types.SimpleNamespace(source=WALK_SOURCE, command=PACK_A),
            rows=(),
        )
        self.assertIn(
            "stops asking " + WALK_SOURCE, guildjobs.retry_held(m, step, recent)
        )


class APlannerThatFlips(unittest.TestCase):
    """A planner that moves between two packs every pass asks neither pack
    faster than the gate lets one pack be asked."""

    PASS_MINUTES = 2
    HOURS = 6

    def run_passes(self, refusal, commands):
        """Every pass the planner asks the next of `commands`; each ask the
        gate lets through is written and refused with `refusal`. The bridge's
        two reads are emulated: the source's newest ROWS_READ rows, merged with
        the command's own newest ROWS_READ rows. Returns command -> asks."""
        written = []
        asks = {c: 0 for c in commands}
        for n in range(self.HOURS * 60 // self.PASS_MINUTES):
            now = n * self.PASS_MINUTES
            command = commands[n % len(commands)]
            rows = [
                refusal(c, now - at, row_id) for row_id, (c, at) in enumerate(written)
            ]
            newest = sorted(rows, key=lambda r: -r["id"])
            source_rows = newest[: retrygate.ROWS_READ]
            own = [r for r in newest if r["command"] == command][: retrygate.ROWS_READ]
            if gate(retrygate.merged(source_rows, own), command) is None:
                written.append((command, now))
                asks[command] += 1
        return asks

    def test_two_packs_refused_for_good_are_each_asked_once_in_six_hours(self):
        asks = self.run_passes(other_side, [PACK_A, PACK_B])
        self.assertEqual(asks, {PACK_A: 1, PACK_B: 1})

    def test_two_stalling_packs_are_each_asked_no_more_than_one_pack_alone(self):
        alone = self.run_passes(stalled, [PACK_A])[PACK_A]
        flip = self.run_passes(stalled, [PACK_A, PACK_B])
        passes = self.HOURS * 60 // self.PASS_MINUTES
        self.assertLessEqual(alone, retrygate.GIVE_UP_AFTER + 1)
        for command, count in flip.items():
            self.assertLessEqual(count, alone, command)
        self.assertLess(sum(flip.values()), passes // 10)

    def test_three_packs_do_not_dilute_a_pack_s_own_run(self):
        packs = [PACK_A, PACK_B, "walk-to-spawn creature:20418 max:20000"]
        alone = self.run_passes(stalled, [PACK_A])[PACK_A]
        flip = self.run_passes(stalled, packs)
        for command, count in flip.items():
            self.assertLessEqual(count, alone, command)

    def test_a_member_in_combat_is_asked_no_more_for_flipping(self):
        alone = self.run_passes(in_combat, [PACK_A])[PACK_A]
        flip = self.run_passes(in_combat, [PACK_A, PACK_B])
        self.assertEqual(sum(flip.values()), alone)


class TheMerge(unittest.TestCase):
    def test_a_row_read_twice_counts_once(self):
        a = other_side(PACK_A, 5, 7)
        b = stalled(PACK_B, 3, 8)
        self.assertEqual(sorted(r["id"] for r in retrygate.merged([b, a], [a])), [7, 8])


class ThePlanReadsTheSameGate(unittest.TestCase):
    """guildjobs.retry_held, read before a class step takes its allowance,
    agrees with the bridge."""

    def step(self, command):
        walk = types.SimpleNamespace(source=WALK_SOURCE, command=command)
        return types.SimpleNamespace(action=classquest.ACTION, walk=walk, rows=())

    def recent(self, rows):
        return guildjobs.recent_from_rows(
            [dict(r, target_name=NAME, source=WALK_SOURCE) for r in rows]
        )

    def test_the_moved_pack_is_not_held_and_the_refused_one_is(self):
        m = types.SimpleNamespace(name=NAME)
        recent = self.recent([other_side(PACK_A, 20, 2205452)])
        self.assertEqual(guildjobs.retry_held(m, self.step(PACK_B), recent), "")
        self.assertIn(
            "stops asking " + WALK_SOURCE,
            guildjobs.retry_held(m, self.step(PACK_A), recent),
        )

    def test_a_pack_asked_again_after_another_pack_is_held_by_its_own_refusal(self):
        m = types.SimpleNamespace(name=NAME)
        recent = self.recent(
            [other_side(PACK_B, 10, 2211885), other_side(PACK_A, 30, 2205452)]
        )
        self.assertIn(
            "stops asking " + WALK_SOURCE,
            guildjobs.retry_held(m, self.step(PACK_A), recent),
        )


class TheBridgeReadsTheTarget(unittest.TestCase):
    def body(self, text, name):
        start = text.index("def %s(" % name)
        ends = [
            e
            for e in (
                text.find("\n    async def ", start + 1),
                text.find("\n    def ", start + 1),
                text.find("\ndef ", start + 1),
            )
            if e > 0
        ]
        return text[start : min(ends)]

    def test_the_gate_is_read_with_the_step_s_command_and_its_own_rows(self):
        import pathlib

        bridge = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
            encoding="utf-8"
        )
        helper = self.body(bridge, "_retry_held")
        self.assertIn("retrygate.first_command(step)", helper)
        self.assertIn("guildjobs.retry_targeted(source)", helper)
        self.assertIn("_retry_rows_of", helper)
        self.assertIn("retrygate.merged(", helper)
        self.assertIn("command=command", helper)
        self.assertIn("targeted=targeted", helper)
        read = self.body(bridge, "_retry_rows_of")
        self.assertIn("_RETRY_COMMAND_ROWS_SQL", read)
        start = bridge.index("_RETRY_COMMAND_ROWS_SQL = (")
        sql = bridge[start : bridge.index("\n)", start)]
        self.assertIn("AND command = %s", sql)
        self.assertIn("ORDER BY id DESC LIMIT %s", sql)
        start = bridge.index("_RETRY_ROWS_SQL = (")
        sql = bridge[start : bridge.index("\n)", start)]
        self.assertIn("SELECT id, command, status", sql)


if __name__ == "__main__":
    unittest.main()
