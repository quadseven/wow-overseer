"""Each streamed character says what it is doing and what it is waiting for.

The operator watched two characters stand still on the Watch tab with nothing
on the card but "in Stormwind" and "inside an instance", and could not tell a
hold from a fault. These tests pin the sentence, the steps behind it, the
rule that a missing reason is spoken aloud, and the plumbing that carries it
from the bridge's log and the module's intent book to the tile.

The fixtures are the shapes seen on the dev realm: a leader whose dungeon walk
ends and starts again every few seconds, and a leader held for bag room.
"""

import logging
import os
import re
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import nowstatus
    import watchwall

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = 1_000_000


def read(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return fh.read()


def step(
    subject, doing, waiting="", scope="character", kind="x", times=1, first=60, last=10
):
    return {
        "subject": subject,
        "scope": scope,
        "kind": kind,
        "doing": doing,
        "waiting": waiting,
        "occurrences": times,
        "first_at": NOW - first,
        "last_at": NOW - last,
        "now_at": NOW,
    }


ROSTER = [
    {
        "name": "Zug",
        "family": "Zug",
        "enabled": 1,
        "job": "dungeon:shadowfang",
        "dungeon_runs_wanted": 10,
        "dungeon_runs_done": 3,
    },
    {"name": "Oz", "family": "Zug", "enabled": 1, "job": "quest"},
    {"name": "Grug", "family": "Grug", "enabled": 1, "job": "town run"},
    {"name": "Bork", "family": "Grug", "enabled": 1, "job": "quest"},
    {"name": "Idler", "family": "Idler", "enabled": 1, "job": "quest"},
    {"name": "Off", "family": "Off", "enabled": 0, "job": "quest"},
]
INTENTS = [
    {
        "leader_name": "Zug",
        "family": "Zug",
        "current_kind": "dungeon",
        "current_owner": "dungeon run",
        "current_target": "trigger:194",
        "current_for": 20,
        "members_state": "Oz|following|9\nZork|held too far to walk|another map",
    },
    {
        "leader_name": "Grug",
        "family": "Grug",
        "current_kind": "errand",
        "current_owner": "travel column",
        "current_target": "at:0:-8815.2,652.9,94.9",
        "current_for": 300,
        "members_state": "Bork|following|9",
    },
]
NAMES = ["Zug", "Oz", "Grug", "Bork", "Idler", "Off"]


def facts(steps=()):
    intents = [dict(row, module_age=0) for row in INTENTS]
    return nowstatus.build_facts(NAMES, ROSTER, intents, list(steps), NOW)


def line_of(name, steps=(), **member):
    m = {"name": name, "present": True, "condition": "ok"}
    m.update(member)
    return nowstatus.compose(m, facts(steps)[name])


class IntentFreshness(unittest.TestCase):
    def test_old_nonleader_intent_and_bank_slot_note_do_not_claim_a_hold(self):
        old_intent = {
            "leader_name": "Oz",
            "family": "Zug",
            "current_kind": "fetch",
            "current_owner": "travel column",
            "current_target": "Grug",
            "current_for": 39 * 3600,
            "module_age": 39 * 3600,
            "members_state": "Oz|held too far to walk|another map",
        }
        note = step("Oz", "Buying a bank bag slot", "a banker", kind="bank_wait")
        all_facts = nowstatus.build_facts(NAMES, ROSTER, [old_intent], [note], NOW)
        result = nowstatus.compose(
            {"name": "Oz", "present": True, "condition": "ok"},
            all_facts["Oz"],
            NOW,
        )
        self.assertNotIn("held far away", result["line"])
        self.assertNotIn("a banker", result["line"])

    def test_an_intent_row_with_a_bad_age_is_skipped_not_a_crash(self):
        for age in ("soon", "", None, [1]):
            row = dict(INTENTS[0], module_age=age)
            all_facts = nowstatus.build_facts(NAMES, ROSTER, [row], [], NOW)
            self.assertIsNone(all_facts[row["leader_name"]]["intent"])

    def test_a_bank_slot_note_alone_does_not_speak(self):
        note = step("Idler", "Buying a bank bag slot", "a banker", kind="bank_wait")
        solo = nowstatus.build_facts(["Idler"], ROSTER, [], [note], NOW)["Idler"]
        got = nowstatus.compose({"name": "Idler", "present": True}, solo)
        self.assertNotIn("a banker", got["line"])
        self.assertNotIn("bank bag slot", got["line"])


class TheLogTapReadsTheBridgesOwnReasons(unittest.TestCase):
    def test_a_class_quest_hold_is_a_visible_character_reason(self):
        s = self.one(
            "guild class quest: Idler held: the member is already on another guild walk"
        )
        self.assertEqual(
            (s.subject, s.scope, s.kind), ("Idler", "character", "class_quest_held")
        )
        self.assertIn("another guild walk", s.waiting)
        got = line_of(
            "Idler",
            [step(s.subject, s.doing, s.waiting, kind=s.kind, first=30, last=0)],
        )
        self.assertIn("another guild walk", got["line"])

    def test_vendor_bag_room_yield_is_a_visible_waiting_reason(self):
        got = nowstatus.classify(
            "economy: vendor aim yielded; bag room could not be freed within "
            "the bounded wait; leader=MemberA stall_seconds=1200 "
            "bag_wait_seconds=7200 free_slots=[] reason=yield"
        )
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].subject, "MemberA")
        self.assertIn("within two hours", got[0].waiting)

    def one(self, message):
        got = nowstatus.classify(message)
        self.assertEqual(len(got), 1, message)
        return got[0]

    def test_bag_room_wait_belongs_to_the_family(self):
        s = self.one(
            "dungeon quests: Grug's family waits for bag room; the vendor trip keeps the travel column"
        )
        self.assertEqual((s.subject, s.scope, s.kind), ("Grug", "family", "bag_room"))
        self.assertIn("the vendor trip keeps the travel column", s.waiting)

    def test_withheld_queue_keeps_the_reason_verbatim(self):
        s = self.one(
            "queue: Grug's family: withheld: bags are near full, and a run started now would be evacuated before it could progress"
        )
        self.assertEqual(s.kind, "queue_held")
        self.assertTrue(s.waiting.startswith("bags are near full"))

    def test_a_molten_core_hold_says_why_the_raid_waits(self):
        s = self.one(
            "moltencore: Grug's family: Molten Core waits: 27 of 40 at level 60; "
            "short by 3 seats at level 60; the order stays queued while the "
            "family prepares"
        )
        self.assertEqual((s.subject, s.scope, s.kind), ("Grug", "family", "raid_wait"))
        self.assertEqual("Preparing for Molten Core", s.doing)
        self.assertTrue(s.waiting.startswith("27 of 40 at level 60"))

    def test_standin_and_pace_and_town_lines(self):
        s = self.one(
            "standin: Grug's family: no guest at scarlet-library; the family runs four-handed"
        )
        self.assertIn("no guest at scarlet-library", s.doing)
        s = self.one(
            "pace: Grug's family: Scarlet Monastery (the Library) holds (no fought run yet)"
        )
        self.assertEqual(s.waiting, "no fought run yet")
        s = self.one(
            "activity: Grug's family waits in town for its campaign, so sell runs under job=town run rather than job=quest"
        )
        self.assertEqual(s.kind, "town_wait")
        s = self.one(
            "town slot: town errand takes the traveller Grug for 'at:0:-8815.2,652.9,94.9'; the column was free"
        )
        self.assertEqual((s.subject, s.scope), ("Grug", "character"))
        self.assertEqual(s.doing, "Walking to Stormwind City on a town errand")

    def test_character_lines(self):
        s = self.one(
            "equip: Grug still carries Imperial Leather Bracers after 3 equip command(s); held until the memory window passes"
        )
        self.assertEqual((s.subject, s.scope), ("Grug", "character"))
        self.assertIn("3 tries", s.waiting)
        s = self.one(
            "equip: Grog keeps Old Mail over Imperial Leather Bracers: "
            "bags are full; tries again at 21:15"
        )
        self.assertEqual(s.waiting, "the game to accept it (tries again at 21:15)")
        s = self.one(
            "economy: 2 carried candidate(s) for Bork but no vendor within reach - leader=Grug aim taken=False"
        )
        self.assertEqual((s.subject, s.waiting), ("Bork", "a vendor within reach"))

    def test_unrelated_lines_make_no_step(self):
        for text in (
            "protect: covering 5 (Bork, Grog, Grug, Og, Ugga), refreshed 0 this cycle",
            "the dungeon quests: Grug's family waits for bag room; x",
            "",
        ):
            self.assertEqual(nowstatus.classify(text), [], text)

    def test_the_handler_collects_without_io_and_drains_once(self):
        logger = logging.getLogger("now-status-test")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        tap = nowstatus.NowTap()
        logger.addHandler(tap)
        try:
            logger.info(
                "dungeon quests: %s's family waits for bag room; %s", "Zug", "x"
            )
            logger.info("something else entirely")
        finally:
            logger.removeHandler(tap)
        got = tap.drain()
        self.assertEqual([s.subject for s in got], ["Zug"])
        self.assertEqual(tap.drain(), [])


class TheIntentBookBecomesSteps(unittest.TestCase):
    def row(self, kind="dungeon", target="trigger:194", age=20):
        return {
            "leader_name": "Zug",
            "current_kind": kind,
            "current_owner": "dungeon run",
            "current_target": target,
            "current_for": age,
        }

    def test_first_sighting_records_what_holds_now(self):
        got = nowstatus.intent_steps(None, self.row())
        self.assertEqual(len(got), 1)
        self.assertIn(
            "the dungeon run took over: walking out of Shadowfang Keep", got[0].doing
        )

    def test_same_walk_later_is_nothing(self):
        self.assertEqual(nowstatus.intent_steps(self.row(age=20), self.row(age=30)), [])

    def test_same_walk_begun_again_is_an_end_and_a_start(self):
        got = nowstatus.intent_steps(self.row(age=38), self.row(age=4))
        self.assertEqual(len(got), 2)
        self.assertIn("ended", got[0].doing)
        self.assertIn("took over", got[1].doing)
        # No duration in the text, so the loop dedupes into a count.
        self.assertFalse(re.search(r"\d+ s", got[0].doing))

    def test_a_different_walk_ends_one_and_starts_the_other(self):
        got = nowstatus.intent_steps(
            self.row(), self.row(kind="economy", target="vendor")
        )
        self.assertEqual(len(got), 2)
        self.assertIn("the vendor", got[1].doing)

    def test_going_idle_records_only_the_end(self):
        got = nowstatus.intent_steps(self.row(), self.row(kind="none", target=""))
        self.assertEqual(len(got), 1)
        self.assertIn("ended", got[0].doing)


class TheSentenceNamesTheWork(unittest.TestCase):
    def test_a_restarting_walk_says_so_with_a_count_and_a_clock(self):
        took = step(
            "Zug",
            "dungeon run took over: walking to trigger 194 for the dungeon run",
            kind="intent",
            times=6,
            first=240,
            last=20,
        )
        got = line_of("Zug", [took])
        self.assertEqual(
            got["line"],
            "Doing: Walking out of Shadowfang Keep for the dungeon run. Waiting for: a way "
            "there; the walk has ended and restarted 6 times (for 4 min).",
        )
        self.assertTrue(got["known"])

    def test_restarts_reported_between_restarts(self):
        took = step(
            "Zug",
            "dungeon run took over: walking to trigger 194 for the dungeon run",
            kind="intent",
            times=424,
            first=240,
            last=20,
        )
        intents = [dict(INTENTS[0], current_kind="none", current_target="")]
        fs = nowstatus.build_facts(["Zug"], ROSTER, intents, [took], NOW)
        got = nowstatus.compose({"name": "Zug", "present": True}, fs["Zug"])
        self.assertIn("restarted 424 times", got["waiting"])

    def test_different_walks_that_each_finished_are_not_one_walk_restarting(self):
        # A leader that runs several different walks in turn (an errand leg,
        # a vendor trip, a quest drive hand-over) finishes each one and begins
        # the next; none is the same walk failing. Summing them read as a walk
        # that "has ended and restarted" and flagged a healthy family as
        # stalled.
        legs = [
            step(
                "Grug",
                "the errand walk took over: walking to Stormwind City on a town errand",
                kind="intent",
                times=2,
                first=700,
                last=200,
            ),
            step(
                "Grug",
                "the town trip took over: walking to the vendor on a town errand",
                kind="intent",
                times=2,
                first=800,
                last=300,
            ),
            step(
                "Grug",
                "the quest drive took over: working its quests",
                kind="intent",
                times=2,
                first=600,
                last=100,
            ),
        ]
        got = line_of("Grug", legs)
        self.assertNotIn("restarted", got["line"])

    def test_the_quest_drive_resuming_after_each_hand_over_is_not_a_restart(self):
        # The quest drive is what the leader falls back to whenever a higher
        # walk ends, so it "takes over" once per hand-back. Nine of them
        # between a dungeon-door walk and town trips read as a stuck walk.
        legs = [
            step(
                "Zug",
                "the quest drive took over: working its quests",
                kind="intent",
                times=9,
                first=2300,
                last=100,
            ),
            step(
                "Zug",
                "the town trip took over: walking to the vendor on a town errand",
                kind="intent",
                times=1,
                first=500,
                last=100,
            ),
        ]
        self.assertEqual(nowstatus._walk_restarts(legs, NOW), 1)
        self.assertIsNone(nowstatus._first_restart(legs[:1], NOW))
        self.assertNotIn("restarted", line_of("Zug", legs)["line"])

    def test_one_walk_restarted_three_times_still_says_so(self):
        legs = [
            step(
                "Grug",
                "the errand walk took over: walking to Stormwind City on a town errand",
                kind="intent",
                times=3,
                first=700,
                last=200,
            ),
            step(
                "Grug",
                "the quest drive took over: working its quests",
                kind="intent",
                times=1,
                first=600,
                last=100,
            ),
        ]
        got = line_of("Grug", legs)
        self.assertIn("restarted 3 times", got["line"])

    def test_a_bag_room_wait_reaches_the_leader_and_the_follower(self):
        held = step(
            "Grug",
            "Clearing bag space before the dungeon quests",
            "bag room (the vendor trip keeps the travel column)",
            scope="family",
            kind="bag_room",
            times=9,
            first=240,
            last=30,
        )
        lead = line_of("Grug", [held])
        self.assertIn(
            "Waiting for: bag room (the vendor trip goes first and holds the leader's "
            "walk) (for 4 min).",
            lead["line"],
        )
        self.assertTrue(lead["line"].startswith("Doing: Walking to "))
        self.assertNotIn("a spot on the map", lead["line"])
        follower = line_of("Bork", [held])
        self.assertIn("Doing: Following Grug (9 yards behind).", follower["line"])
        self.assertIn("bag room", follower["line"])

    def test_a_follower_waits_for_its_leader(self):
        self.assertEqual(
            line_of("Oz")["line"],
            "Doing: Following Zug (9 yards behind). Waiting for: Zug to move on.",
        )

    def test_a_stale_step_no_longer_counts(self):
        old = step(
            "Grug",
            "Clearing bag space",
            "bag room",
            scope="family",
            first=5000,
            last=4000,
        )
        self.assertNotIn("bag room", line_of("Grug", [old])["line"])

    def test_the_job_speaks_when_nothing_else_does(self):
        solo = nowstatus.build_facts(["Zug"], ROSTER, [], [], NOW)["Zug"]
        got = nowstatus.compose({"name": "Zug", "present": True}, solo)
        self.assertIn("On the Shadowfang Keep campaign (run 4 of 10)", got["doing"])
        self.assertIn("Waiting for: nothing it reports.", got["line"])

    def test_urgent_states_come_first(self):
        self.assertTrue(
            line_of("Zug", condition="dead")["line"].startswith("Doing: Dead.")
        )
        self.assertTrue(
            line_of("Zug", combat=True)["line"].startswith("Doing: Fighting.")
        )


class AMissingReasonIsSaidAloud(unittest.TestCase):
    def test_no_errand_and_no_hold_is_a_sentence_not_a_blank(self):
        got = line_of("Idler")
        self.assertEqual(got["line"], "Idle: no errand and no hold found.")
        self.assertFalse(got["known"])

    def test_a_character_the_feed_never_heard_of_is_idle_too(self):
        got = nowstatus.compose({"name": "Stranger", "present": True}, None)
        self.assertEqual(got["line"], "Idle: no errand and no hold found.")

    def test_logged_out_is_not_idle(self):
        got = line_of("Idler", present=False)
        self.assertEqual(got["line"], "Doing: Logged out. Waiting for: a login.")
        off = line_of("Off", present=False)
        self.assertIn("switched on in the roster", off["line"])

    def test_an_unreadable_feed_says_so(self):
        self.assertIn("did not answer", nowstatus.unavailable()["line"])


class TheSheetListsTheLastFiveSteps(unittest.TestCase):
    def test_five_newest_first_with_counts_and_ages(self):
        steps = [
            step(
                "Zug",
                "step %d" % i,
                last=10 * i + 1,
                first=10 * i + 2,
                times=1 + (i == 0),
            )
            for i in range(7)
        ]
        got = line_of("Zug", steps)["steps"]
        self.assertEqual(len(got), 5)
        self.assertEqual([g["text"] for g in got], ["step %d" % i for i in range(5)])
        self.assertEqual(got[0]["times"], 2)
        self.assertEqual(got[0]["ago_s"], 1)
        self.assertEqual(got[0]["at"], NOW - 1)

    def test_a_wait_reads_as_what_was_tried_and_what_it_waits_for(self):
        got = line_of(
            "Grug", [step("Grug", "Selling in town", "the family's dungeon campaign")]
        )
        self.assertEqual(
            got["steps"][0]["text"],
            "Selling in town: waiting for the family's dungeon campaign",
        )


class TheTileCarriesIt(unittest.TestCase):
    def members(self):
        base = {"present": True, "condition": "ok", "broadcast_url": "http://x/y"}
        return [("", {"members": [dict(base, name="Idler"), dict(base, name="Zug")]})]

    def test_each_tile_has_a_now_when_facts_are_given(self):
        wall = watchwall.build_heads(self.members(), facts=facts())["wall"]
        self.assertEqual(
            {t["name"]: t["now"]["known"] for t in wall["tiles"]},
            {"Idler": False, "Zug": True},
        )

    def test_an_unreadable_feed_marks_every_tile(self):
        wall = watchwall.build_heads(self.members(), facts=False)["wall"]
        for t in wall["tiles"]:
            self.assertIn("did not answer", t["now"]["line"])

    def test_callers_without_facts_get_no_now_key(self):
        wall = watchwall.build_heads(self.members())["wall"]
        for t in wall["tiles"]:
            self.assertNotIn("now", t)


class ThePlumbingIsConnected(unittest.TestCase):
    def test_the_bridge_runs_the_loop_in_both_loop_lists(self):
        src = read("bridge.py")
        self.assertEqual(src.count('\n    _Pass("_now_loop"),\n'), 1)
        self.assertIn("log.addHandler(NOW_TAP)", src)
        self.assertIn("nowstatus.CREATE_SQL", src)

    def test_the_site_reads_the_feed_for_the_wall(self):
        src = read("map_server.py")
        self.assertIn("facts=facts)", src)
        self.assertIn("nowstatus.READ_SQL", src)

    def test_the_store_bumps_an_identical_step_instead_of_inserting(self):
        bridge = _import_bridge()

        class Cur:
            def __init__(self):
                self.sql = []
                self.lastrowid = 7

            def fetchone(self):
                return None

            def execute(self, sql, args=()):
                self.sql.append(sql.split(" ")[0] + " " + sql.split(" ")[1])

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        cur = Cur()

        class Conn:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

            def cursor(self_):
                return cur

        one = nowstatus.Step("Zug", "family", "bag_room", "a", "b")
        seen = {}
        with mock.patch.object(bridge, "_connect", return_value=Conn()):
            bridge._store_now_steps([one], seen, 100.0)
            bridge._store_now_steps([one], seen, 160.0)
            bridge._store_now_steps(
                [one], seen, 160.0 + nowstatus.SAME_STEP_SECONDS + 1
            )
        inserts = [s for s in cur.sql if s.startswith("INSERT")]
        bumps = [s for s in cur.sql if s.startswith("UPDATE")]
        self.assertEqual((len(inserts), len(bumps)), (2, 1))


class ARestartKeepsTheClock(unittest.TestCase):
    """The bridge restarts at every ship and empties its in-memory map. A
    no_vendor wait read from first_seen must not start again from the ship
    (infra: Zug's family sat on 'waiting for a vendor within reach' across
    ships with the 30-minute bound never firing)."""

    def run_store(self, kind="no_vendor", row_age=None):
        """One call after a restart (empty map). `row_age` is how many seconds
        ago the database last saw the same step (None: never); the fake answers
        the lookup the way the SQL window would."""
        bridge = _import_bridge()
        log = []

        class Cur:
            lastrowid = 99
            answer = None

            def execute(self_, sql, args=()):
                log.append((sql.split(" ")[0], sql, args))
                if sql == nowstatus.FIND_SQL:
                    inside = row_age is not None and row_age <= args[-1]
                    self_.answer = {"id": 41} if inside else None

            def fetchone(self_):
                return self_.answer

            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

        class Conn:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

            def cursor(self_):
                return Cur()

        step = nowstatus.Step("Zug", "character", kind, "a", "b")
        seen = {}
        with mock.patch.object(bridge, "_connect", return_value=Conn()):
            bridge._store_now_steps([step], seen, 5.0)
        return log, seen

    def test_a_stored_row_inside_the_window_is_continued_not_replaced(self):
        log, seen = self.run_store(row_age=60)
        verbs = [v for v, _, _ in log]
        self.assertNotIn("INSERT", verbs)
        bump = [a for v, _, a in log if v == "UPDATE"]
        self.assertEqual(bump, [(41,)])
        self.assertEqual(list(seen.values())[0][0], 41)

    def test_every_step_kind_takes_the_same_lookup_and_bump_path(self):
        for kind in (
            "no_vendor",
            "bag_room",
            "equip_held",
            "bank_wait",
            "town_errand",
            "intent",
        ):
            with self.subTest(kind=kind):
                log, _ = self.run_store(kind=kind, row_age=60)
                finds = [a for v, sql, a in log if sql == nowstatus.FIND_SQL]
                self.assertEqual(len(finds), 1)
                self.assertEqual(finds[0][2], kind)
                self.assertNotIn("INSERT", [v for v, _, _ in log])

    def test_the_lookup_is_bounded_by_the_same_step_window(self):
        log, _ = self.run_store(kind="town_errand", row_age=60)
        find = [a for v, sql, a in log if sql == nowstatus.FIND_SQL][0]
        self.assertEqual(find[-1], nowstatus.SAME_STEP_SECONDS)
        self.assertEqual(find[:5], ("Zug", "character", "town_errand", "a", "b"))

    def test_the_lookup_of_a_vendor_wait_is_bounded_by_the_wait_window(self):
        log, _ = self.run_store(kind="no_vendor", row_age=60)
        find = [a for v, sql, a in log if sql == nowstatus.FIND_SQL][0]
        self.assertEqual(find[-1], nowstatus.VENDOR_WAIT_CONTINUITY_SECONDS)
        self.assertEqual(find[:5], ("Zug", "character", "no_vendor", "a", "b"))

    def test_a_stored_row_older_than_the_window_starts_a_new_clock(self):
        log, seen = self.run_store(
            kind="town_errand", row_age=nowstatus.SAME_STEP_SECONDS + 1
        )
        self.assertEqual([v for v, _, _ in log].count("INSERT"), 1)
        self.assertNotIn("UPDATE", [v for v, _, _ in log])
        self.assertEqual(list(seen.values())[0][0], 99)

    def test_a_no_vendor_row_seen_inside_the_wait_window_continues(self):
        # The say-once line is repeated at most every 600 s on a 300 s vendor
        # cycle, so one wait's sightings can sit 1000 s apart and still be one
        # wait; the 900 s window restarted its clock every time.
        log, seen = self.run_store(kind="no_vendor", row_age=1000)
        self.assertNotIn("INSERT", [v for v, _, _ in log])
        self.assertEqual([a for v, _, a in log if v == "UPDATE"], [(41,)])
        self.assertEqual(list(seen.values())[0][0], 41)

    def test_a_no_vendor_row_older_than_the_wait_window_starts_a_new_clock(self):
        log, seen = self.run_store(kind="no_vendor", row_age=1801)
        self.assertEqual([v for v, _, _ in log].count("INSERT"), 1)
        self.assertNotIn("UPDATE", [v for v, _, _ in log])
        self.assertEqual(list(seen.values())[0][0], 99)

    def test_the_vendor_wait_read_counts_rows_inside_the_wait_window(self):
        # The read drops a row once its last sighting is older than the
        # window; a 10 minute read lost a wait between its own sightings.
        bridge = _import_bridge()
        sqls = []

        class Cur:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

        class Conn:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

            def cursor(self_):
                return Cur()

        def capture(cur, label, sql, args):
            sqls.append(sql)
            return [{"seconds": 0}]

        with (
            mock.patch.object(bridge, "_connect", return_value=Conn()),
            mock.patch.object(bridge, "_situation_try", capture),
        ):
            bridge._fetch_vendor_wait_seconds(["Zug", "Zrog"])
        self.assertEqual(len(sqls), 1)
        self.assertIn("INTERVAL 1800 SECOND", sqls[0])
        self.assertNotIn("INTERVAL 10 MINUTE", sqls[0])

    def test_no_stored_row_starts_a_new_clock(self):
        log, seen = self.run_store(row_age=None)
        self.assertEqual([v for v, _, _ in log].count("INSERT"), 1)
        self.assertEqual(list(seen.values())[0][0], 99)


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    bridge = fresh_import("bridge", discord=stub, pymysql=PYMYSQL)
    return bridge


class ThePageShowsItOnAPhone(unittest.TestCase):
    def test_the_new_files_are_ascii(self):
        for name in ("nowstatus.py", "tests/test_now_status.py"):
            read(name).encode("ascii")


if __name__ == "__main__":
    unittest.main()


class AHeldEquipIsNotWhatTheMemberIsDoing(unittest.TestCase):
    """Ten members read 'Trying to wear Gladius: waiting for the game to accept
    it (3 tries)' for over an hour while they walked, fought and ran dungeons.
    The equip hold is a note on the side; it speaks only when nothing else does."""

    def held(self):
        return step(
            "Zug",
            "Trying to wear Gladius",
            "the game to accept it (3 tries)",
            kind="equip_held",
            first=4560,
            last=30,
        )

    def test_the_members_own_work_wins(self):
        got = line_of("Zug", [self.held()])
        self.assertNotIn("Trying to wear", got["line"])
        self.assertIn("Walking", got["line"])

    def test_a_follower_is_still_following(self):
        got = line_of(
            "Oz",
            [
                step(
                    "Oz",
                    "Trying to wear Gladius",
                    "the game to accept it (3 tries)",
                    kind="equip_held",
                )
            ],
        )
        self.assertIn("Following Zug", got["line"])
        self.assertNotIn("the game to accept it", got["line"])

    def test_the_job_wins_over_the_hold(self):
        solo = nowstatus.build_facts(["Zug"], ROSTER, [], [self.held()], NOW)["Zug"]
        got = nowstatus.compose({"name": "Zug", "present": True}, solo)
        self.assertIn("campaign", got["doing"])
        self.assertNotIn("the game to accept it", got["line"])

    def test_alone_the_hold_still_speaks(self):
        solo = nowstatus.build_facts(
            ["Idler"], ROSTER, [], [self.held() | {"subject": "Idler"}], NOW
        )["Idler"]
        got = nowstatus.compose({"name": "Idler", "present": True}, solo)
        self.assertIn("Trying to wear Gladius", got["line"])


class GhostRecovery(unittest.TestCase):
    """A released ghost is out of play, not idle. #1093"""

    def test_a_ghost_is_not_idle(self):
        m = {"name": "Grumbles", "present": True, "condition": "dead", "life": "ghost"}
        got = nowstatus.compose(m, None)
        self.assertEqual("Ghost", got["doing"])
        self.assertNotEqual("Idle", got["doing"])

    def test_a_corpse_is_not_idle(self):
        m = {"name": "Vugg", "present": True, "condition": "dead", "life": "dead"}
        got = nowstatus.compose(m, None)
        self.assertEqual("Dead", got["doing"])
        self.assertNotEqual("Idle", got["doing"])


class TookOverCreatureAim(unittest.TestCase):
    """A took-over step aimed at a creature entry reads as a sentence. #1784

    The intent book holds the aim as `creature:<entry>`. Said through the
    walk words, an entry nothing names is an unnamed creature with its
    number and an entry the creatures dict names is that name; the raw
    `creature:<entry>` form never reaches a card.
    """

    ROW: dict = {
        "leader_name": "Grug",
        "family": "Grug",
        "current_kind": "errand",
        "current_owner": "travel column",
        "current_target": "creature:3369",
        "current_for": 30,
    }

    def test_the_intent_step_says_the_unnamed_creature(self):
        got = nowstatus.intent_steps(None, dict(self.ROW))
        self.assertEqual(len(got), 1)
        self.assertEqual(
            got[0].doing,
            "the errand walk took over: walking to an unnamed creature "
            "(3369) on a town errand",
        )

    def test_the_intent_step_says_a_named_creature(self):
        got = nowstatus.intent_steps(None, dict(self.ROW), {3369: "a murloc"})
        self.assertEqual(
            got[0].doing,
            "the errand walk took over: walking to a murloc on a town errand",
        )

    def test_an_errand_wait_names_its_destination(self):
        intent = dict(self.ROW, current_target="Gadgetzan")
        _, waiting, _ = nowstatus._from_intent(intent, [], NOW)
        self.assertEqual("the walk to the Gadgetzan", waiting)

    def test_the_card_sentence_says_the_unnamed_creature(self):
        # No fresh intent row and no restarts: the stored step is the only
        # speaker, and compose's doing comes from it alone.
        took = step(
            "Grug",
            "the errand walk took over: walking to an unnamed creature "
            "(3369) on a town errand",
            kind="intent",
            times=1,
        )
        facts = nowstatus.build_facts(["Grug", "Bork"], ROSTER, [], [took], NOW)
        got = nowstatus.compose(
            {"name": "Grug", "present": True, "condition": "ok"}, facts["Grug"], NOW
        )
        self.assertEqual(
            got["doing"], "Walking to an unnamed creature (3369) on a town errand"
        )
        self.assertNotIn("creature:", got["line"])


class FollowerOwnIntent(unittest.TestCase):
    """A follower with an intent step of its own names its leader's job first.
    #1784

    Bork follows Grug, whose roster job is a town run. A fresh took-over step
    for Bork alone read as the whole card, so the card said only the walk and
    never what the family was out doing.
    """

    TOOK = "the errand walk took over: walking to town on a town errand"

    def got(self, roster=ROSTER):
        took = step("Bork", self.TOOK, "to get there", kind="intent", first=30)
        intents = [dict(row, module_age=0) for row in INTENTS]
        fs = nowstatus.build_facts(["Bork"], roster, intents, [took], NOW)
        return nowstatus.compose(
            {"name": "Bork", "present": True, "condition": "ok"}, fs["Bork"], NOW
        )

    def test_a_follower_names_its_leaders_job_before_its_own_intent_step(self):
        line = self.got()["line"]
        self.assertTrue(line.startswith("Doing: On a town run with Grug"), line)
        self.assertIn("walking to town on a town errand", line)
        self.assertLess(
            line.index("On a town run"), line.index("walking to town"), line
        )

    def test_a_leader_with_no_job_leaves_the_follower_step_alone(self):
        roster = [dict(r, job="quest") if r["name"] == "Grug" else r for r in ROSTER]
        got = self.got(roster)
        self.assertEqual(got["doing"], "Walking to town on a town errand")


class TheRestartFoldIsReadableOutside(unittest.TestCase):
    """#2151: the stall breaker judges a door by the same restart fold the
    Watch tab prints, so the count it acts on is the count the operator saw."""

    TOOK = "dungeon run took over: walking to trigger 194 for the dungeon run"

    def test_restart_count_is_the_watch_fold(self):
        took = step("Zug", self.TOOK, kind="intent", times=38, first=800, last=20)
        self.assertEqual(38, nowstatus.restart_count([took], NOW))

    def test_restart_count_ages_out_of_the_window(self):
        took = step("Zug", self.TOOK, kind="intent", times=38, first=2000, last=1000)
        self.assertEqual(0, nowstatus.restart_count([took], NOW))

    def test_restart_count_takes_a_wider_window(self):
        took = step("Zug", self.TOOK, kind="intent", times=4, first=3000, last=1500)
        self.assertEqual(0, nowstatus.restart_count([took], NOW))
        self.assertEqual(4, nowstatus.restart_count([took], NOW, window=3600))

    def test_restart_count_ignores_other_steps(self):
        other = step(
            "Zug",
            "Clearing bag space before the dungeon quests",
            kind="bag_room",
            times=9,
        )
        self.assertEqual(0, nowstatus.restart_count([other], NOW))

    def test_restart_count_ignores_a_walk_the_dungeon_run_does_not_own(self):
        errand = step(
            "Zug",
            "the errand walk took over: walking to a murloc on a town errand",
            kind="intent",
            times=38,
            first=800,
            last=20,
        )
        self.assertEqual(0, nowstatus.restart_count([errand], NOW))

    def test_restart_count_ignores_a_walk_begun_before_the_run(self):
        took = step("Zug", self.TOOK, kind="intent", times=38, first=800, last=20)
        self.assertEqual(0, nowstatus.restart_count([took], NOW, NOW - 500))
        self.assertEqual(38, nowstatus.restart_count([took], NOW, NOW - 900))
