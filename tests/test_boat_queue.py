"""Finished class quests get the realm's free crossings first (#4400).

THE RECORDED MORNING. Members with a complete class quest over the water waited
for one of the realm's two crossings. Both stood empty for eleven minutes between
two guild job passes; a trainer trip then took one, seven minutes after a waiting
member was told there was none. A quester whose crossing the retry gate had given
up took a slot on each of its passes, wrote no row, and left it empty. The members
here are invented.
"""

import asyncio
import types
import unittest
from unittest import mock

import boatqueue
import classquest
import classtrain
import guildcorps
import guildjobs
import guildlevel
import retrygate
from test_crossing_slots import HAND_IN, crosser, plan, row
from test_crossing_slots_bridge import AT_ONCE, boat
from test_guildjobs_death_loop import loop_of
from test_guildsocial_bridge import bridge
from test_questers import giver, quest, world
from test_questers_bridge import Pass, quester

NOW = 1_000_000.0
EASTERN, KALIMDOR = 0, 1


def waiting(name, map_id=EASTERN, quest=1498):
    return boatqueue.Waiting(name, quest, map_id, boat(name))


def looping(name, zone=44):
    return boatqueue.Waiting(
        name, None, EASTERN, boat(name), reason="loop", zone_id=zone
    )


def fact(name, **over):
    base = dict(name=name, online=1, health=900, map_id=EASTERN, complete={1498})
    return {**base, **over}


class TheList(unittest.TestCase):
    def queue(self, **guilds):
        q = boatqueue.BoatQueue()
        for guild, names in guilds.items():
            q.replace(guild, [waiting(n) for n in names], NOW)
        return q

    def names(self, q, now=NOW):
        return [w.name for w in q.waiting(now)]

    def test_the_first_of_each_guild_goes_before_the_second_of_any(self):
        q = self.queue(Cave=["Aa", "Bb"], Oaks=["Cc", "Dd"])
        self.assertEqual(self.names(q), ["Aa", "Cc", "Bb", "Dd"])

    def test_a_new_pass_replaces_its_own_guilds_list_and_keeps_the_waits(self):
        q = self.queue(Cave=["Aa", "Bb"], Oaks=["Cc"])
        q.replace("Cave", [waiting("Bb")], NOW + 600)
        self.assertEqual(self.names(q, NOW + 600), ["Bb", "Cc"])
        self.assertIn(
            "Bb (10 min)", boatqueue.wait_line(q.waiting(NOW + 600), NOW + 600)
        )

    def test_a_member_no_pass_names_for_an_hour_is_let_go(self):
        q = self.queue(Cave=["Aa"])
        self.assertEqual(self.names(q, NOW + boatqueue.KEEP_SECONDS), [])

    def test_a_member_asked_now_is_not_asked_twice_and_keeps_its_place(self):
        q = self.queue(Cave=["Aa", "Bb"])
        q.give("Aa")
        self.assertEqual(self.names(q), ["Bb"])
        q.back("Aa")
        self.assertEqual(self.names(q), ["Aa", "Bb"])
        q.drop("Aa")
        self.assertEqual(self.names(q), ["Bb"])

    def test_only_a_member_that_can_still_go_is_ready(self):
        w = waiting("Aa")
        self.assertTrue(boatqueue.ready(w, fact("Aa")))
        for over in (
            {"online": 0},
            {"health": 0},
            {"map_id": KALIMDOR},
            {"complete": set()},
        ):
            with self.subTest(over=over):
                self.assertFalse(boatqueue.ready(w, fact("Aa", **over)))
        self.assertFalse(boatqueue.ready(w, None))


class InTurns(unittest.TestCase):
    """One loop, then one finished quest. A loop refused at once is not a turn
    until the third such refusal. A quest refused at once keeps today's rule."""

    def names(self, q, now=NOW):
        return [w.name for w in q.waiting(now)]

    def queue(self):
        q = boatqueue.BoatQueue()
        q.replace("Cave", [looping("L1"), looping("L2")], NOW)
        q.replace("Oaks", [waiting("Q1"), waiting("Q2")], NOW)
        return q

    def test_both_kinds_alternate_and_a_loop_begins(self):
        self.assertEqual(self.names(self.queue()), ["L1", "Q1", "L2", "Q2"])

    def test_only_loops_take_every_place(self):
        q = boatqueue.BoatQueue()
        q.replace("Cave", [looping("L1"), looping("L2")], NOW)
        self.assertEqual(self.names(q), ["L1", "L2"])

    def test_only_quests_keep_their_order(self):
        q = boatqueue.BoatQueue()
        q.replace("Cave", [waiting("Aa"), waiting("Bb")], NOW)
        q.replace("Oaks", [waiting("Cc"), waiting("Dd")], NOW)
        self.assertEqual(self.names(q), ["Aa", "Cc", "Bb", "Dd"])

    def test_a_loop_that_set_out_yields_the_next_place_to_a_quest(self):
        q = self.queue()
        q.give("L1")
        q.back("L1")
        self.assertEqual(self.names(q), ["Q1", "L2", "Q2"])

    def test_one_refusal_at_once_leaves_the_loop_first(self):
        q = self.queue()
        q.give("L1")
        q.note_empty("L1")
        q.back("L1")
        self.assertEqual(self.names(q), ["L1", "Q1", "L2", "Q2"])

    def test_died_on_the_way_spends_the_turn_and_combat_does_not(self):
        """The same two endings, through the list kept in memory."""
        spent = self.queue()
        spent.give("L1")
        spent.note_empty("L1", "the character died on the way")
        spent.back("L1")
        self.assertEqual(self.names(spent), ["Q1", "L2", "Q2"])
        kept = self.queue()
        kept.give("L1")
        kept.note_empty("L1", "the character is in combat")
        kept.back("L1")
        self.assertEqual(self.names(kept), ["L1", "Q1", "L2", "Q2"])

    def test_the_third_refusal_at_once_spends_the_turn(self):
        q = self.queue()
        for n in range(1, 4):
            q.give("L1")
            q.note_empty("L1")
            q.back("L1")
            names = self.names(q)
            if n < 3:
                self.assertEqual(names[0], "L1")
                self.assertIn("L1", names)
        self.assertEqual(self.names(q), ["Q1", "L2", "Q2"])

    def test_a_quest_refused_at_once_keeps_its_place_and_asks_the_next(self):
        realm = Realm(self, open_rows=1)
        realm.answers["Aa"] = {
            "status": "error",
            "detail": "the character is in combat",
        }
        realm.wait("Aa", "Bb")
        asyncio.run(realm.serve())
        self.assertEqual(realm.rows, ["Aa", "Bb"])
        self.assertEqual(realm.left(), ["Aa"])


class ThePlanFillsIt(unittest.TestCase):
    def names(self, slots, recent=()):
        members = [
            crosser("Taker"),
            crosser("Older", **HAND_IN),
            crosser("Newer", **HAND_IN),
        ]
        result = plan(members, slots, recent)
        return [w.name for w in result.boat_queue]

    def test_the_finished_quests_wait_and_an_unfinished_one_does_not(self):
        for slots in (0, 1):
            with self.subTest(slots=slots):
                self.assertEqual(set(self.names(slots)), {"Older", "Newer"})

    def test_a_member_that_had_its_turn_goes_behind_the_others(self):
        tried = row("Older", 60, refusal="the character died on the way")
        self.assertEqual(self.names(0, (tried,)), ["Newer", "Older"])

    def test_an_entry_holds_what_the_bridge_asks_again(self):
        (w,) = plan([crosser("Older", **HAND_IN)], 0).boat_queue
        self.assertEqual((w.quest, w.map_id), (1498, EASTERN))
        self.assertTrue(classquest.is_cross_row(w.step.rows[0].command))


class AFullRealmIsNoFailure(unittest.TestCase):
    def held(self, reason, action=classquest.CROSS_ACTION):
        rows = [
            {
                "id": i,
                "status": "error",
                "age": 20 * i + 1,
                "command": classquest.cross_command(KALIMDOR),
                "result": '{"reason":"%s","retry":true}' % reason,
            }
            for i in range(5)
        ]
        source = guildjobs.source_for(action, "Aa")
        return retrygate.hold(rows, passing=guildjobs.retry_passing(source))

    def test_five_refusals_at_the_ceiling_hold_no_crossing(self):
        for action in sorted(guildjobs.CROSS_ACTIONS):
            with self.subTest(action=action):
                self.assertIsNone(self.held(AT_ONCE, action))

    def test_five_other_refusals_still_do(self):
        self.assertEqual(self.held("the character is dead").kind, retrygate.GAVE_UP)


class Realm:
    """A bridge with the crossing claim, over a realm that lets two cross."""

    def __init__(self, case, open_rows=0, held=()):
        self.open, self.held, self.rows = open_rows, set(held), []
        self.facts = {}
        self.answers = {}
        self.runner = r = bridge.Bridge.__new__(bridge.Bridge)
        r._job_steps, r._train_walks, r._mail_walk_tasks = {}, {}, set()
        r._claims = types.SimpleNamespace(guild_busy=lambda _o: set(r._job_steps))
        r._retry_held = self._gate
        r._await_corps_answer = self._answer
        for patched in (
            mock.patch.object(bridge, "_CROSSINGS_STARTING", set()),
            mock.patch.object(bridge, "_crossings_open", lambda: self.open),
            mock.patch.object(bridge, "_insert_corps_row", self._insert),
            mock.patch.object(bridge, "_insert_crafter_row", self._insert),
            mock.patch.object(bridge, "_errand_names", set),
            mock.patch.object(bridge, "_boat_facts", self._read),
        ):
            patched.start()
            case.addCleanup(patched.stop)

    async def _gate(self, _prefix, step):
        return step.holder in self.held

    async def _answer(self, row_id, _seconds):
        name = self.rows[row_id - 1]
        return self.answers.get(name, {"status": "verifying", "detail": ""})

    def _insert(self, name, *_args, **_kw):
        self.rows.append(name)
        if self.answers.get(name, {}).get("status") != "error":
            self.open += 1
        return len(self.rows)

    def _read(self, names):
        return {n: self.facts.get(n, fact(n)) for n in names}

    def wait(self, *names):
        now = bridge.time.time() - 1500
        self.runner._boats_waiting().replace("Cave", [waiting(n) for n in names], now)

    def left(self):
        return [
            w.name for w in self.runner._boats_waiting().waiting(bridge.time.time())
        ]

    async def serve(self):
        await self.runner._boats_first(300.0)
        while self.runner._mail_walk_tasks:
            await asyncio.gather(*self.runner._mail_walk_tasks)
            await asyncio.sleep(0)


class TheBridgeServesIt(unittest.TestCase):
    def test_both_free_boats_go_to_the_list_in_order_and_are_named(self):
        realm = Realm(self)
        realm.wait("Aa", "Bb", "Cc")
        with self.assertLogs("wow-overseer", level="INFO") as said:
            asyncio.run(realm.serve())
        self.assertEqual(realm.rows, ["Aa", "Bb"])
        self.assertEqual(realm.left(), ["Cc"])
        text = "\n".join(said.output)
        self.assertIn("Aa gets a boat for finished quest 1498 after 25 minute(s)", text)
        self.assertEqual(realm.runner._job_steps, {})

    def test_with_no_boat_free_nobody_is_asked_or_read(self):
        realm = Realm(self, open_rows=2)
        realm.wait("Aa")
        with mock.patch.object(bridge, "_boat_facts", side_effect=AssertionError):
            asyncio.run(realm.serve())
        self.assertEqual((realm.rows, realm.left()), ([], ["Aa"]))

    def test_a_member_that_cannot_go_is_passed_over_and_keeps_its_place(self):
        realm = Realm(self, open_rows=1, held=("Bb",))
        realm.facts["Aa"] = fact("Aa", health=0)
        realm.runner._job_steps["Cc"] = 1.0
        realm.wait("Aa", "Bb", "Cc", "Dd")
        asyncio.run(realm.serve())
        self.assertEqual(realm.rows, ["Dd"])
        self.assertEqual(realm.left(), ["Aa", "Bb", "Cc"])

    def test_the_next_is_asked_when_the_first_is_turned_down(self):
        realm = Realm(self, open_rows=1)
        realm.answers["Aa"] = {
            "status": "error",
            "detail": "the character is in combat",
        }
        realm.wait("Aa", "Bb")
        asyncio.run(realm.serve())
        self.assertEqual(realm.rows, ["Aa", "Bb"])
        self.assertEqual(realm.left(), ["Aa"])

    def test_a_refresh_error_is_logged_and_the_pass_still_plans(self):
        from test_family_mount import CARRIED, FACTS, _bridge_stub, mount_seat, seat
        from test_familyclass import book as class_book

        guild_member = seat(
            name="Mace", role=guildjobs.RAIDER, skills={}, level=60, money=0
        )
        fam = mount_seat(carried=(CARRIED,))
        facts = dict(
            masters={"Cave": "Mace"},
            crafters={},
            stones=(),
            recent=(),
            pending=(),
            class_book=class_book(),
            family_members=[fam],
        )
        this = _bridge_stub(facts)
        this._boats_first = lambda cap, refresh=None: bridge.Bridge._boats_first(
            this, cap, refresh
        )
        this._boats_waiting = lambda: bridge.Bridge._boats_waiting(this)
        with (
            mock.patch.multiple(
                bridge,
                _kept_with_bank_policy=lambda *args: {},
                _with_purses_and_reserves=lambda members, *args: members,
                _guild_campaign_door=lambda *args: "",
                _family_class_state=lambda _facts: ([fam], {}),
                _family_danger=lambda *args: {},
                _fetch_mount_facts=lambda *args: {fam.name: FACTS},
                _crossings_open=lambda: None,
                _crossings_held=dict,
                _job_mail_commands=lambda *args: {},
                _fetch_spots=lambda *args: {},
                FLIGHT_READ_SECONDS=0,
                _job_leveling=lambda *args: None,
                _keep_class_plan=lambda *args: None,
            ),
            mock.patch.object(
                boatqueue.BoatQueue,
                "refresh_loops",
                side_effect=RuntimeError("bad loops"),
            ),
            self.assertLogs("wow-overseer", level="ERROR") as said,
        ):
            plan = asyncio.run(
                bridge.Bridge._plan_guild_jobs(
                    this, [guild_member], facts, set(), 100.0, False
                )
            )
        self.assertIn("the waiting list was not served", "\n".join(said.output))
        self.assertEqual([s.holder for s in plan.steps], ["Grugg"])

    def test_died_on_the_way_spends_the_turn_and_asks_a_finished_quest(self):
        realm = Realm(self, open_rows=1)
        now = bridge.time.time() - 1500
        realm.runner._boats_waiting().replace(
            "Cave", [looping("Looper", zone=loop_of().zone), waiting("Done")], now
        )
        realm.facts["Looper"] = fact("Looper", zone_id=loop_of().zone, complete=set())
        realm.answers["Looper"] = {
            "status": "error",
            "detail": "the character died on the way",
        }
        asyncio.run(realm.serve())
        self.assertEqual(realm.rows, ["Looper", "Done"])
        self.assertEqual(realm.left(), [])

    def test_a_failure_does_not_stop_the_calling_pass(self):
        realm = Realm(self)
        realm.wait("Aa")
        with (
            mock.patch.object(bridge, "_boat_facts", side_effect=OSError("lost")),
            self.assertLogs("wow-overseer", level="ERROR"),
        ):
            asyncio.run(realm.serve())
        self.assertEqual(realm.runner._job_steps, {})


def escape_plan(slots=0, recent=(), *, looping=True, outside=False, hand_in=False):
    """Offer the guild pass a real crossing row as the death loop's escape."""
    loop = loop_of("Looper")
    member = crosser("Looper", zone_id=loop.zone + int(outside))
    step = guildcorps.Step(
        member.name,
        guildlevel.ACTION,
        KALIMDOR,
        "leave the loop",
        boat(member.name).rows,
    )
    members = [member]
    if hand_in:
        members.append(crosser("Done", **HAND_IN))

    def escape(m, active, *_args, **_kw):
        if m.name == member.name and active and m.zone_id == active.zone:
            return step, step.said, "", ""
        return None

    with mock.patch.object(guildjobs, "death_loop_first", side_effect=escape):
        return plan(
            members, slots, recent, loops={member.name: loop} if looping else {}
        )


class LoopCrossings(unittest.TestCase):
    def test_escape_beats_a_finished_quest_that_had_its_turn(self):
        # The quest had a non-cap turn inside the three-hour window.
        result = escape_plan(1, (row("Done", 90, refusal=""),), hand_in=True)
        self.assertEqual([step.holder for step in result.steps], ["Looper"])
        self.assertEqual([w.name for w in result.boat_queue], ["Looper", "Done"])

    def test_died_on_the_way_once_spends_the_turn_and_combat_once_does_not(self):
        loops = {"Looper": loop_of()}
        died = row(
            "Looper",
            10,
            refusal="the character died on the way",
            action=guildlevel.CROSS_ACTION,
        )
        fight = row(
            "Looper",
            10,
            refusal="the character is in combat",
            action=guildlevel.CROSS_ACTION,
        )
        self.assertIn("Looper", guildjobs.crossed_recently((died,), loops))
        self.assertNotIn("Looper", guildjobs.crossed_recently((fight,), loops))

    def test_one_refusal_at_once_keeps_the_loop_on_the_list(self):
        # The command row is still there after a restart. One immediate
        # refusal does not spend the three hours, so the loop stays offered.
        tried = row("Looper", 10, refusal="in combat", action=guildlevel.CROSS_ACTION)
        loops = {"Looper": loop_of()}
        self.assertNotIn("Looper", guildjobs.crossed_recently((tried,), loops))
        result = escape_plan(1, (tried,), hand_in=True)
        self.assertIn("Looper", [w.name for w in result.boat_queue])
        self.assertIn("Done", [w.name for w in result.boat_queue])

    def test_the_third_refusal_at_once_spends_the_turn_from_the_rows(self):
        tried = tuple(
            row("Looper", age, refusal="in combat", action=guildlevel.CROSS_ACTION)
            for age in (10, 20, 30)
        )
        loops = {"Looper": loop_of()}
        self.assertIn("Looper", guildjobs.crossed_recently(tried, loops))
        result = escape_plan(1, tried, hand_in=True)
        self.assertEqual([step.holder for step in result.steps], ["Done"])
        self.assertEqual([w.name for w in result.boat_queue], ["Done"])

    def test_a_crossing_that_set_out_still_spends_the_turn(self):
        tried = row("Looper", 10, refusal="", action=guildlevel.CROSS_ACTION)
        result = escape_plan(1, (tried,), hand_in=True)
        self.assertEqual([step.holder for step in result.steps], ["Done"])
        self.assertEqual([w.name for w in result.boat_queue], ["Done"])

    def test_a_finished_quest_waits_even_if_it_was_listed_before_the_loop(self):
        queue = boatqueue.BoatQueue()
        queue.replace("Oaks", [waiting("Done")], NOW)
        queue.replace("Cave", escape_plan().boat_queue, NOW + 60)
        self.assertEqual([w.name for w in queue.waiting(NOW + 60)], ["Looper", "Done"])

    def test_the_turn_expires_at_three_hours(self):
        tried = row("Looper", 180, refusal="", action=guildlevel.CROSS_ACTION)
        self.assertEqual(
            [w.name for w in escape_plan(0, (tried,)).boat_queue], ["Looper"]
        )

    def test_unread_count_does_not_ration_crossings(self):
        result = escape_plan(None, hand_in=True)
        self.assertEqual({step.holder for step in result.steps}, {"Looper", "Done"})
        self.assertFalse(result.boat_queue)

    def test_the_next_pass_clears_a_finished_loop_or_departed_member(self):
        for change in (dict(looping=False), dict(outside=True)):
            with self.subTest(change=change):
                queue = boatqueue.BoatQueue()
                queue.replace("Cave", escape_plan().boat_queue, NOW)
                self.assertEqual([w.name for w in queue.waiting(NOW)], ["Looper"])
                queue.replace("Cave", escape_plan(**change).boat_queue, NOW + 1)
                self.assertEqual(queue.waiting(NOW + 1), [])

    def test_new_facts_cancel_the_old_loop_before_the_next_plan(self):
        # A guild pass serves the previous plan's entries before replacing them.
        for current, turned in (({}, set()), ({"Looper": loop_of()}, {"Looper"})):
            with self.subTest(current=current, turned=turned):
                queue = boatqueue.BoatQueue()
                queue.replace("Cave", [*escape_plan().boat_queue, waiting("Done")], NOW)
                queue.refresh_loops("Cave", current, turned)
                self.assertEqual([w.name for w in queue.waiting(NOW)], ["Done"])

    def test_without_renewal_the_loop_expires_at_one_hour(self):
        queue = boatqueue.BoatQueue()
        queue.replace("Cave", escape_plan().boat_queue, NOW)
        self.assertEqual(len(queue.waiting(NOW + 3599)), 1)
        self.assertEqual(queue.waiting(NOW + 3600), [])

    def test_each_live_condition_is_required_but_a_quest_is_not(self):
        (entry,) = escape_plan().boat_queue
        self.assertEqual(entry.reason, "loop")
        here = fact("Looper", complete=set(), zone_id=loop_of().zone)
        self.assertTrue(boatqueue.ready(entry, here))
        for change in (
            dict(online=0),
            dict(health=0),
            dict(map_id=KALIMDOR),
            dict(zone_id=0),
        ):
            with self.subTest(change=change):
                self.assertFalse(boatqueue.ready(entry, {**here, **change}))


class OneClaimForEveryPass(unittest.TestCase):
    def train(self, realm, name):
        walk = classtrain.Cross(
            name,
            "Oaks",
            KALIMDOR,
            "",
            classquest.cross_command(KALIMDOR),
            guildjobs.source_for(guildjobs.TRAIN_CROSS_ACTION, name),
        )
        return realm.runner._start_train_walk(walk, 1.0)

    def loop_waits(self, realm):
        realm.runner._boats_waiting().replace(
            "Cave", escape_plan().boat_queue, bridge.time.time()
        )
        realm.facts["Looper"] = fact("Looper", zone_id=loop_of().zone, complete=set())

    def test_trainer_waits_for_a_loop_escape(self):
        realm = Realm(self, open_rows=1)
        self.loop_waits(realm)
        asyncio.run(realm.serve())
        self.assertEqual(asyncio.run(self.train(realm, "Trainer")), 0)
        self.assertEqual(realm.rows, ["Looper"])

    def test_trainer_can_cross_before_the_first_guild_pass(self):
        realm = Realm(self, open_rows=1)
        asyncio.run(realm.serve())
        self.assertEqual(asyncio.run(self.train(realm, "Trainer")), 1)
        self.assertEqual(realm.rows, ["Trainer"])

    def test_the_trainer_goes_when_the_member_has_left_the_zone(self):
        realm = Realm(self, open_rows=1)
        self.loop_waits(realm)
        realm.facts["Looper"]["zone_id"] = 0
        asyncio.run(realm.serve())
        self.assertEqual(realm.left(), [])
        self.assertEqual(asyncio.run(self.train(realm, "Trainer")), 1)
        self.assertEqual(realm.rows, ["Trainer"])

    def test_a_dead_loop_member_keeps_its_place_and_goes_when_alive(self):
        realm = Realm(self, open_rows=1)
        self.loop_waits(realm)
        realm.facts["Looper"]["health"] = 0
        asyncio.run(realm.serve())
        self.assertEqual((realm.rows, realm.left()), ([], ["Looper"]))
        realm.facts["Looper"]["health"] = 900
        asyncio.run(realm.serve())
        self.assertEqual((realm.rows, realm.left()), (["Looper"], []))

    def test_a_loop_member_read_in_another_zone_is_dropped(self):
        realm = Realm(self, open_rows=1)
        self.loop_waits(realm)
        realm.facts["Looper"]["zone_id"] = loop_of().zone + 1
        asyncio.run(realm.serve())
        self.assertEqual(realm.left(), [])

    def test_a_refusal_at_once_offers_the_loop_again(self):
        realm = Realm(self, open_rows=1)
        self.loop_waits(realm)
        realm.answers["Looper"] = {"status": "error", "detail": "in combat"}
        asyncio.run(realm.serve())
        self.assertEqual(realm.rows, ["Looper"])
        self.assertEqual(realm.left(), ["Looper"])
        realm.answers["Looper"] = {"status": "verifying", "detail": ""}
        asyncio.run(realm.serve())
        self.assertEqual(realm.rows, ["Looper", "Looper"])
        self.assertEqual(asyncio.run(self.train(realm, "Trainer")), 0)
        self.assertNotIn("Trainer", realm.rows)

    def test_the_third_refusal_at_once_lets_the_trainer_go(self):
        realm = Realm(self, open_rows=1)
        self.loop_waits(realm)
        realm.answers["Looper"] = {"status": "error", "detail": "in combat"}
        for n in range(1, 4):
            asyncio.run(realm.serve())
            self.assertEqual(realm.rows, ["Looper"] * n)
            if n < 3:
                self.assertEqual(realm.left(), ["Looper"])
        self.assertEqual(realm.left(), [])
        self.assertEqual(asyncio.run(self.train(realm, "Trainer")), 1)
        self.assertEqual(realm.rows, ["Looper", "Looper", "Looper", "Trainer"])

    def test_two_passes_that_counted_the_same_boat_use_it_once(self):
        realm = Realm(self, open_rows=1)

        async def both():
            await asyncio.gather(
                realm.runner._run_job_step(boat("Aa"), 300.0), self.train(realm, "Bb")
            )

        asyncio.run(both())
        self.assertEqual(len(realm.rows), 1)

    def test_a_crossing_whose_row_is_written_during_a_count_is_counted(self):
        realm = Realm(self, open_rows=1)
        reading = asyncio.Event()

        async def slow_count():
            before = realm.open
            reading.set()
            for _ in range(20):
                await asyncio.sleep(0)
            starting = len(bridge._CROSSINGS_STARTING)
            return classquest.CrossSlots(max(0, 2 - before - starting))

        async def race():
            bridge._CROSSINGS_STARTING.add("Aa")
            with mock.patch.object(bridge, "_cross_slots_now", slow_count):
                claim = asyncio.create_task(realm.runner._claim_boat("Bb"))
                await reading.wait()
                realm.open += 1  # Aa's row reaches the realm after the read
                await realm.runner._boat_row_written("Aa")
                return await claim

        self.assertFalse(asyncio.run(race()))

    def test_a_step_stopped_while_its_row_is_written_keeps_its_mark_for_the_count(self):
        """The count under way read the realm before the row was in it."""
        realm = Realm(self, open_rows=1)
        stops = asyncio.Event()

        async def slow_count():
            before = realm.open
            stops.set()
            for _ in range(20):
                await asyncio.sleep(0)
            starting = len(bridge._CROSSINGS_STARTING)
            return classquest.CrossSlots(max(0, 2 - before - starting))

        async def race():
            writes = asyncio.Event()

            async def writing(_step, _row, _cap):
                writes.set()
                await asyncio.Event().wait()

            realm.runner._run_step_row = writing
            step = asyncio.create_task(realm.runner._run_job_step(boat("Aa"), 300.0))
            await writes.wait()
            with mock.patch.object(bridge, "_cross_slots_now", slow_count):
                claim = asyncio.create_task(realm.runner._claim_boat("Bb"))
                await stops.wait()
                realm.open += 1  # Aa's row lands, and its step is stopped
                step.cancel()
                return await claim

        self.assertFalse(asyncio.run(race()))
        self.assertEqual(bridge._CROSSINGS_STARTING, set())

    def test_a_trainer_trip_gets_no_boat_the_list_took(self):
        realm = Realm(self, open_rows=1)
        realm.wait("Aa")

        async def trainers():
            await realm.runner._boats_first(300.0)
            return await self.train(realm, "Bb")

        self.assertEqual(asyncio.run(trainers()), 0)
        self.assertNotIn("Bb", realm.rows)
        self.assertEqual(realm.runner._train_walks, {})

    def test_a_claim_that_raises_or_is_cancelled_lets_the_lock_go(self):
        realm = Realm(self)

        async def broken():
            raise RuntimeError("the count failed")

        async def stuck():
            await asyncio.Event().wait()

        async def check():
            with mock.patch.object(bridge, "_cross_slots_now", broken):
                with self.assertRaises(RuntimeError):
                    await realm.runner._claim_boat("Aa")
            with mock.patch.object(bridge, "_cross_slots_now", stuck):
                task = asyncio.create_task(realm.runner._claim_boat("Bb"))
                await asyncio.sleep(0)
                self.assertTrue(realm.runner._boat_lock().locked())
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            self.assertFalse(realm.runner._boat_lock().locked())
            self.assertEqual(bridge._CROSSINGS_STARTING, set())
            return await asyncio.wait_for(realm.runner._claim_boat("Cc"), 1)

        self.assertTrue(asyncio.run(check()))

    def test_the_claim_reads_nothing_but_the_count(self):
        realm = Realm(self)
        with mock.patch.object(bridge, "_crossings_held") as held:
            self.assertTrue(asyncio.run(realm.runner._claim_boat("Aa")))
        held.assert_not_called()

    def test_the_lock_is_free_while_the_module_answers(self):
        realm = Realm(self)
        seen = []

        async def answer(_row, _seconds):
            seen.append(realm.runner._boat_lock().locked())
            return {"status": "verifying", "detail": ""}

        realm.runner._await_corps_answer = answer
        asyncio.run(realm.runner._run_job_step(boat("Aa"), 300.0))
        self.assertEqual(seen, [False])
        self.assertEqual(bridge._CROSSINGS_STARTING, set())


class TheQuestersGate(unittest.TestCase):
    def test_a_quester_the_gate_holds_takes_no_boat_from_the_next(self):
        cat = world(
            extra_quests=[quest(40, 148, 4, title="Darkshore Fish")],
            extra_givers=[
                giver(40, "start", 1040, 140, 0, 0, map_id=1),
                giver(40, "end", 1040, 140, 0, 0, map_id=1),
            ],
        )
        done = frozenset({1, 2, 3, 6, 20, 30})
        run = Pass(
            [quester(n, level=5, quests_done=done) for n in ("Aa", "Bb")], cat=cat
        )
        run.open_crossings = 1
        asked = []

        async def gate(_prefix, step):
            asked.append(step.holder)
            return step.holder == asked[0]

        run.self._retry_held = gate
        run.run()
        crossed = [
            s.holder for s in run.started if classquest.is_cross_row(s.rows[0].command)
        ]
        self.assertEqual(crossed, [n for n in ("Aa", "Bb") if n != asked[0]])


if __name__ == "__main__":
    unittest.main()
