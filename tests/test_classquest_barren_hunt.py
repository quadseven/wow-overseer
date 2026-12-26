"""The class hunt's stall clock follows objective progress (#2188).

Kills show a pack can be reached. Quest counters and loot of the objective's
item keep the hunt there. The module's total includes unrelated loot.
"""

import types
import unittest
from dataclasses import replace
from unittest import mock

import classhunt
import classparty
import classquest
import guildjobs
import guildroute
import guildsocial as gs
from _stub_modules import PYMYSQL, fresh_import
from test_classask import friends, qask
from test_classparty import free_of
from test_classquest import book, qrow, who
from test_classquest_late_handins import (
    CALL_OF_AIR,
    CALL_OF_WATER,
    INCOMPLETE,
    KALIMDOR,
    QUESTS,
    SHAMAN,
    Cursor,
    insert,
    realm,
)
from test_classquest_tried_memory import HUNTER, PACK_A, PACK_B, hunt, recent, two_packs
from test_guildsocial import NOW, yes

STALL_SECONDS = classquest.HUNT_STALL_MINUTES * 60


TAR = (3267, 3268, 3269, 3271, 3458)
POUCH = 3199


def objective_book(qid=1525, items=(5026, 6652), drops=None, **extra):
    if drops is None:
        drops = [(5026, entry) for entry in TAR] + [(6652, POUCH)]
    title = "Call of Fire" if qid == 1525 else "Hearts of the Pure"
    quest = qrow(qid, title, reward=8121, **extra)
    for slot, item in enumerate(items, 1):
        quest["item%d" % slot] = item
        quest["item_count%d" % slot] = 1
    entries = list(dict.fromkeys([entry for _, entry in drops] + [quest["npc1"]]))
    return book(
        quest_rows=[quest],
        giver_rows=[dict(PACK_A, quest=qid, role=role) for role in ("start", "end")],
        spawn_rows=[
            dict(PACK_A, guid=entry, entry=entry, x=-280.0 + i * 200)
            for i, entry in enumerate(entries)
            if entry
        ],
        loot_rows=[dict(item=item, entry=entry) for item, entry in drops],
    )


def collecting(qid=1525, items=(0, 0), **over):
    return who(
        quest_log={qid: 3},
        quest_items={qid: items},
        quest_progress={qid: sum(items)},
        level=10,
        **over,
    )


class MissingObjectives(unittest.TestCase):
    def hunt_command(self, member, world):
        move, _ = classquest.next_move(world, member)
        hunts = classquest.Hunts()
        hunts.slots = classhunt.Slots(1)
        step, _ = guildjobs._hunt_step(
            member, move, guildjobs._class_spot(move), world, 0, hunts, True
        )
        return step.rows[0].command

    def test_call_of_fire_skips_every_nearer_tar_pack(self):
        world = objective_book()
        for held in (dict(carried=(guildjobs.Carried(1, 5026),)), dict(items=(1, 0))):
            member = collecting(**held)
            move, _ = classquest.next_move(world, member)
            self.assertEqual(move.spot.entry, POUCH)
            self.assertIn(
                "creature:3199 item:6652 count:1", self.hunt_command(member, world)
            )

    def test_both_missing_or_only_tar_missing_still_picks_nearby_tar(self):
        for counts in ((0, 0), (0, 1)):
            move, _ = classquest.next_move(objective_book(), collecting(items=counts))
            self.assertEqual(move.spot.entry, 3267)

    def test_hearts_of_the_pure_leaves_the_held_heart(self):
        world = objective_book(1476, (6312, 6313), [(6313, 5683), (6312, 5682)])
        move, _ = classquest.next_move(world, collecting(1476, (0, 1)))
        self.assertEqual(move.spot.entry, 5682)

    def test_only_the_remaining_source_can_block_or_call_a_party(self):
        world = objective_book()
        quest = world.quests[1525]
        member = collecting(items=(1, 0))
        for changes, reason in (
            (dict(map_id=0), classquest.MAP),
            (dict(rank=1), classquest.GROUP),
        ):
            fields = tuple(
                replace(s, **changes) if s.entry == POUCH else s for s in quest.fields
            )
            changed = replace(quest, fields=fields)
            self.assertEqual(classquest.blocker_of(changed, member)[0], reason)
            if reason == classquest.GROUP:
                blocked = classquest.moves(
                    replace(world, quests={1525: changed}), member
                )[0]
                self.assertEqual(blocked.spot.entry, POUCH)

    def test_retry_and_party_help_cannot_reopen_the_nearer_tar(self):
        world = objective_book()
        member = collecting(items=(1, 0))
        quest = world.quests[1525]
        pouch = next(s for s in quest.fields if s.entry == POUCH)
        avoid = ((pouch.map_id, pouch.x, pouch.y),)
        self.assertTrue(classquest.all_tried(member, quest, avoid))
        move = classquest.moves(world, member, avoid={1525: avoid})[0]
        self.assertEqual(move.blocker, classquest.STALLED)
        self.assertEqual(classquest.objective_spot(world, move, member), pouch)

    def test_shared_dropper_names_only_the_unfinished_banked_objective(self):
        world = objective_book(drops=[(5026, 3267), (6652, 3267)])
        member = collecting(items=(1, 0))
        self.assertIn(
            "creature:3267 item:6652 count:1", self.hunt_command(member, world)
        )

    def test_four_done_rows_on_tar_never_plan_another_tar_hunt(self):
        world = objective_book()
        rows = []
        for rid in range(1, 5):
            row = hunt(rid, "Aa", "applied", 1, "done", "", 0, 0, entry=3267)
            row["command"] = "hunt-spawn creature:3267 item:5026 count:1 max:480"
            rows.append(row)
        member = collecting(items=(1, 0))
        move, _ = guildjobs._class_move(
            member, world, recent(*rows), classquest.Hunts(), 240.0
        )
        self.assertEqual(move.spot.entry, POUCH)

    def test_kill_only_and_mixed_objectives_keep_the_missing_kill(self):
        for items, drops in (((), []), ((5026,), [(5026, 3267)])):
            world = objective_book(items=items, drops=drops, npc1=3267, npc_count1=2)
            move, _ = classquest.next_move(world, collecting(items=(1, 0)))
            self.assertEqual(move.spot.entry, 3267)

    def test_finished_kill_leaves_the_missing_item_in_a_mixed_quest(self):
        world = objective_book(
            items=(6652,), drops=[(6652, POUCH)], npc1=3267, npc_count1=2
        )
        member = who(quest_log={1525: 3}, quest_kills={1525: (2, 0, 0, 0)}, x=-80)
        self.assertEqual(classquest.next_move(world, member)[0].spot.entry, POUCH)

    def test_a_finished_kill_on_the_same_dropper_gets_an_item_command(self):
        world = objective_book(
            items=(5026,), drops=[(5026, 3267)], npc2=3267, npc_count2=2
        )
        member = collecting(quest_kills={1525: (0, 2, 0, 0)})
        self.assertIn("item:5026 count:1", self.hunt_command(member, world))

    def test_partial_credit_keeps_the_original_absolute_requirement(self):
        world = objective_book()
        quest = replace(world.quests[1525], items=((5026, 3), (6652, 1)))
        world = replace(world, quests={1525: quest})
        member = collecting(items=(2, 1), carried=(guildjobs.Carried(1, 5026, 2),))
        self.assertIn("item:5026 count:3", self.hunt_command(member, world))

    def test_credit_on_one_quest_keeps_the_book_intact_for_the_next_member(self):
        world = objective_book()
        member = collecting(items=(1, 0))
        self.assertEqual(classquest.next_move(world, member)[0].spot.entry, POUCH)
        other = collecting(items=(0, 1))
        self.assertEqual(classquest.next_move(world, other)[0].spot.entry, TAR[0])
        self.assertEqual(len(world.quests[1525].fields), 6)

    def test_party_uses_the_leaders_credit_when_the_solo_hunt_stalls(self):
        world = objective_book()
        member = collecting(items=(1, 0))
        hunts = classquest.Hunts()
        hunts.give_up(member.name, 1525, 1.0)
        (need,) = guildjobs.class_helps(member, world, hunts, now=2.0)
        spot = classquest.objective_spot(
            world, need.move, who(), objective=need.objective
        )
        self.assertEqual(spot.entry, POUCH)

    def test_a_finished_call_goes_to_its_ender(self):
        member = who(
            quest_log={1525: 1},
            quest_items={1525: (1, 1)},
            carried=(guildjobs.Carried(1, 5026), guildjobs.Carried(2, 6652)),
        )
        move, _ = classquest.next_move(objective_book(), member)
        self.assertEqual(move.kind, classquest.TURN_IN)


# Two kill objectives: the first pack stands nearer the seat than the second.
FIRST_PREY, NEXT_PREY, FIRST_NEEDED = 501, 502, 8
TWO_KILLS = {
    "RequiredNpcOrGo1": FIRST_PREY,
    "RequiredNpcOrGoCount1": FIRST_NEEDED,
    "RequiredNpcOrGo2": NEXT_PREY,
    "RequiredNpcOrGoCount2": 5,
}


class TheBridgePassesTheCredit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def hunted(self, killed):
        """The hunt rows planned for a seat whose log row has `killed` of the
        first creature, read by the bridge's own SQL."""
        quests = {q: QUESTS[q] for q in (CALL_OF_WATER, CALL_OF_AIR)}
        db = realm(quests, {CALL_OF_AIR: TWO_KILLS})
        self.addCleanup(db.close)
        insert(db, "character_queststatus_rewarded", guid=7, quest=CALL_OF_WATER)
        map_id, x, y = KALIMDOR, -5200.0, -2780.0
        for entry, at in ((FIRST_PREY, x), (NEXT_PREY, x + 300.0)):
            insert(db, "acore_world.creature_template", entry=entry, name="Prey")
            insert(
                db,
                "acore_world.creature",
                guid=entry,
                id=entry,
                map=map_id,
                position_x=at,
                position_y=y,
            )
        insert(
            db,
            "character_queststatus",
            guid=7,
            quest=CALL_OF_AIR,
            status=INCOMPLETE,
            mobcount1=killed,
        )
        cur = Cursor(db)
        with (
            mock.patch.object(self.bridge, "_CLASS_BOOK", None),
            mock.patch.object(self.bridge, "_connect", lambda: cur),
        ):
            world = self.bridge._class_book()
        state = self.bridge._class_quest_state(
            *self.bridge._class_member_reads(cur, world, "7")
        )
        row = dict(guid=7, name="Seatone", guild_name="Aguild", level=60)
        row.update(class_id=SHAMAN, race=2, online=1, health=100)
        row.update(map_id=map_id, pos_x=x, pos_y=y)
        members, _ = self.bridge._guild_members_and_crafters(
            [row],
            set(),
            {"Seatone": guildjobs.RAIDER},
            {},
            {},
            {},
            {"Seatone"},
            state,
        )
        hunts = classquest.Hunts()
        hunts.slots = classhunt.Slots(1)
        plan = guildjobs.plan(
            members,
            masters={},
            classes=world,
            cap=guildroute.FAR_WALK_YARDS,
            hunts=hunts,
        )
        return [
            r.command
            for s in plan.steps
            for r in s.rows
            if r.command.startswith("hunt-spawn")
        ]

    def test_kills_in_the_log_row_move_the_next_hunt_on(self):
        for killed, prey in ((0, FIRST_PREY), (FIRST_NEEDED, NEXT_PREY)):
            with self.subTest(killed=killed):
                (command,) = self.hunted(killed)
                self.assertIn("creature:%d " % prey, command)


class ThePartyHuntsForItsLeader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def test_the_party_row_names_the_item_the_leader_still_misses(self):
        # One creature drops both items. The book's quest names the first,
        # which the leader already holds.
        world = objective_book(drops=[(5026, 3267), (6652, 3267)])
        leader = collecting(items=(1, 0))
        hunts = classquest.Hunts()
        hunts.give_up(leader.name, 1525, 1.0)
        helps = guildjobs.class_helps(leader, world, hunts, now=2.0)
        yeses = [
            yes(1, 1, "Chill", "dps", "help"),
            yes(2, 1, "Dread", "dps", "help"),
        ]
        (run,), _notes = classparty.plan(
            [qask(1, target="quest:1525")],
            yeses,
            gs.Pass(),
            helps,
            free_of(friends()),
            classparty.Board(),
            NOW,
            0.0,
            book=world,
        )
        command = self.bridge.Bridge._class_party_hunt_command(
            types.SimpleNamespace(_class_book=world), run
        )
        self.assertIn("creature:3267 item:6652 count:1", command)


def barren(rid, age):
    return hunt(rid, "Aa", "applied", age, "timeout", "the clock ran out", 4, 0)


def looted(rid, age, *items):
    return hunt(
        rid,
        "Aa",
        "applied",
        age,
        "timeout",
        "the clock ran out",
        4,
        2,
        loot_items=items,
    )


def hunts_after_a_stall(*rows):
    """Run `_class_move` once to start the hunt clock, then again past the stall
    with these hunt rows, and return the hunts memory."""
    hunts = classquest.Hunts()
    member = who("Aa", **HUNTER)
    book = two_packs()
    guildjobs._class_move(member, book, recent(), hunts, 0.0)
    guildjobs._class_move(member, book, recent(*rows), hunts, float(STALL_SECONDS + 60))
    return hunts


@mock.patch.object(classquest, "TRIED_EPOCH", 0)
class BarrenHunt(unittest.TestCase):
    def test_staggered_kill_rows_cannot_postpone_the_original_deadline(self):
        hunts = classquest.Hunts()
        member = who("Aa", **HUNTER)
        book = two_packs()

        first, _ = guildjobs._class_move(member, book, recent(barren(1, 2)), hunts, 0.0)
        before_deadline, _ = guildjobs._class_move(
            member, book, recent(barren(1, 16)), hunts, 14 * 60.0
        )
        at_deadline, _ = guildjobs._class_move(
            member, book, recent(barren(1, 32), barren(2, 4)), hunts, STALL_SECONDS
        )

        self.assertEqual(first.spot.guid, PACK_A["guid"])
        self.assertEqual(before_deadline.spot, first.spot)
        self.assertEqual(at_deadline.spot.guid, PACK_B["guid"])
        self.assertEqual(len(hunts.get("Aa").tried), 1)

    def test_verified_quest_loot_refreshes_the_clock_only_once(self):
        hunts = classquest.Hunts()
        member = who("Aa", **HUNTER)
        book = two_packs()
        first, _ = guildjobs._class_move(member, book, recent(), hunts, 0.0)
        loot_seen = STALL_SECONDS - 60.0

        guildjobs._class_move(
            member, book, recent(looted(1, 1, 6486)), hunts, loot_seen
        )
        at_old_deadline, _ = guildjobs._class_move(
            member, book, recent(looted(1, 2, 6486)), hunts, STALL_SECONDS
        )

        self.assertEqual(at_old_deadline.spot, first.spot)
        self.assertEqual(hunts.get("Aa").since, loot_seen)
        at_new_deadline, _ = guildjobs._class_move(
            member, book, recent(looted(1, 31, 6486)), hunts, loot_seen + STALL_SECONDS
        )
        self.assertEqual(at_new_deadline.spot.guid, PACK_B["guid"])

    def test_a_run_of_barren_hunts_lets_the_stall_clock_run_out(self):
        hunts = hunts_after_a_stall(barren(1, 20), barren(2, 12), barren(3, 4))
        self.assertEqual(len(hunts.get("Aa").tried), 1)

    def test_two_barren_hunts_also_let_the_stall_clock_run_out(self):
        hunts = hunts_after_a_stall(barren(1, 12), barren(2, 4))
        self.assertEqual(len(hunts.get("Aa").tried), 1)

    def test_grey_loot_does_not_hide_the_run(self):
        # Each row looted something (a grey), the quest's counters never moved.
        hunts = hunts_after_a_stall(looted(1, 20, 2589), looted(2, 12, 64860))
        self.assertEqual(len(hunts.get("Aa").tried), 1)

    def test_a_delayed_kill_row_does_not_undo_a_pack_reroll(self):
        hunts = classquest.Hunts()
        member = who("Aa", **HUNTER)
        book = two_packs()
        first, _ = guildjobs._class_move(member, book, recent(), hunts, 0.0)
        rerolled, _ = guildjobs._class_move(
            member, book, recent(), hunts, float(STALL_SECONDS + 5)
        )
        self.assertNotEqual(first.spot, rerolled.spot)

        next_move, _ = guildjobs._class_move(
            member, book, recent(barren(1, 2)), hunts, float(STALL_SECONDS + 65)
        )
        self.assertEqual(next_move.spot, rerolled.spot)

        advanced = who("Aa", quest_progress={1498: 2}, **HUNTER)
        guildjobs._class_move(
            advanced, book, recent(barren(1, 2)), hunts, float(STALL_SECONDS + 70)
        )
        self.assertEqual(hunts.get("Aa").progress, 2)
        self.assertEqual(hunts.get("Aa").tried, ())

    def test_a_delayed_kill_row_does_not_reopen_a_given_up_quest(self):
        hunts = classquest.Hunts()
        hunts.give_up("Aa", 1498, float(STALL_SECONDS))
        now = float(STALL_SECONDS + 65)
        move, _ = guildjobs._class_move(
            who("Aa", **HUNTER), two_packs(), recent(barren(1, 2)), hunts, now
        )
        self.assertIsNone(move)
        self.assertEqual(hunts.state("Aa", now)[1], frozenset({1498}))

    def test_a_moved_quest_counter_restarts_the_clock_whatever_the_rows_say(self):
        # The criterion's progress half: Hunts.observe sees the counter move and
        # starts the clock over, so three kill rows at one pack are not a stall.
        hunts = classquest.Hunts()
        book = two_packs()
        rows = recent(barren(1, 20), barren(2, 12), barren(3, 4))
        guildjobs._class_move(who("Aa", **HUNTER), book, recent(), hunts, 0.0)
        moved = who("Aa", quest_progress={1498: 2}, **HUNTER)
        guildjobs._class_move(moved, book, rows, hunts, float(STALL_SECONDS + 60))
        self.assertEqual(hunts.get("Aa").tried, ())

    def test_a_loot_row_at_another_pack_does_not_restart_the_clock(self):
        other = hunt(
            5,
            "Aa",
            "applied",
            4,
            "timeout",
            "the clock ran out",
            4,
            1,
            entry=PACK_B["entry"],
            loot_items=(6486,),
        )
        hunts = hunts_after_a_stall(barren(1, 20), barren(2, 12), other)
        self.assertEqual(len(hunts.get("Aa").tried), 1)

    def test_a_newer_refusal_does_not_hide_verified_objective_loot(self):
        refused = hunt(9, "Aa", "error", 2, "refused", "no living creature", 0, 0)
        hunts = hunts_after_a_stall(barren(1, 20), looted(3, 4, 6486), refused)
        self.assertEqual(hunts.get("Aa").tried, ())
        self.assertEqual(hunts.get("Aa").since, STALL_SECONDS + 60)

    def test_a_timeout_without_a_kill_can_still_loot_the_quest_item(self):
        row = dict(looted(1, 4, 6486), status="unchanged")
        row["result"] = row["result"].replace('"kills":4', '"kills":0')
        hunts = hunts_after_a_stall(row)
        self.assertEqual(hunts.get("Aa").tried, ())
        self.assertEqual(hunts.get("Aa").since, STALL_SECONDS + 60)

    def test_the_loot_array_before_a_truncated_result_tail_is_enough(self):
        row = looted(1, 4, 6486)
        row["result"] = (row["result"][:-1] + ',"request":"' + "x" * 400)[:400]
        hunts = hunts_after_a_stall(row)
        self.assertEqual(hunts.get("Aa").tried, ())

    def test_a_quest_kill_credit_restarts_the_clock(self):
        quest = 2000
        kill_book = book(
            quest_rows=[
                qrow(quest, "Cull Lizards", reward=8121, npc1=3130, npc_count1=5)
            ],
            spawn_rows=[PACK_A, dict(PACK_B, entry=PACK_A["entry"])],
            loot_rows=[],
        )
        hunts = classquest.Hunts()
        member = who("Aa", quest_log={quest: 3})
        first, _ = guildjobs._class_move(member, kill_book, recent(), hunts, 0.0)
        credited = who("Aa", quest_log={quest: 3}, quest_progress={quest: 1})

        move, _ = guildjobs._class_move(
            credited, kill_book, recent(), hunts, STALL_SECONDS
        )

        self.assertEqual(move.spot, first.spot)
        self.assertEqual(hunts.get("Aa").progress, 1)
        self.assertEqual(hunts.get("Aa").since, STALL_SECONDS)

    def test_a_barren_run_tries_every_pack_and_then_has_no_move_left(self):
        # With two packs, two stalls try both; the member then has no hunt move
        # and the plan asks for help, as a stalled hunt does.
        hunts = classquest.Hunts()
        member = who("Aa", **HUNTER)
        book = two_packs()
        rows = recent(barren(1, 20), barren(2, 12), barren(3, 4))
        now = 0.0
        guildjobs._class_move(member, book, recent(), hunts, now)
        moves = []
        for _ in range(2):
            now += STALL_SECONDS + 60
            moves.append(guildjobs._class_move(member, book, rows, hunts, now)[0])
        self.assertEqual(len(hunts.get("Aa").tried), 2)
        self.assertIsNotNone(moves[0])
        self.assertIsNone(moves[1])


if __name__ == "__main__":
    unittest.main()
