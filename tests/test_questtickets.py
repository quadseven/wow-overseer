"""One GitHub issue per broken quest (#926), through the real filing path."""

import importlib
import json
import os
import pathlib
import re
import sys
import types
import unittest
from datetime import datetime, timedelta
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import questledger as ql
    import questtickets as qt


def row(quest, guid=7, name="Tharn", ticket=None, state=ql.BROKEN, updated_at=None):
    return {
        "quest": quest,
        "guid": guid,
        "character_name": name,
        "state": state,
        "reason": ql.FAILED_REASON,
        "ticket": ticket,
        "updated_at": updated_at,
    }


class Store:
    def __init__(
        self,
        rows,
        last_pass=None,
        now=None,
        holds=None,
        freed=None,
        lift_fails=False,
        now_fails=False,
    ):
        self.rows = rows
        self._last_pass = last_pass
        self.now_value = now
        self.now_fails = now_fails
        self.holds = dict(holds or {})
        self.freed = dict(freed or {})
        self.lift_fails = lift_fails
        # The free's order as the pass performed it: ("lift"|"record_freed"|"free", quest).
        self.calls = []

    def broken(self):
        return [dict(r) for r in self.rows if r.get("state", ql.BROKEN) == ql.BROKEN]

    def ticket(self, quest):
        for r in self.rows:
            if r["quest"] == quest and r.get("ticket") is not None:
                return r["ticket"]
        return None

    def last_pass(self):
        return self._last_pass

    def record_pass(self, when):
        self._last_pass = when

    def objectives(self, quest):
        return [{"guid": 7, "mobcount1": 3, "itemcount2": 1}]

    def now(self):
        if self.now_fails:
            raise ValueError("the clock cannot be read")
        return self.now_value

    def freed_quests(self):
        return dict(self.freed)

    def lift(self, quest):
        # The attempt is recorded before the raise: the night's budget counts
        # attempts, success or not.
        self.calls.append(("lift", quest))
        if self.lift_fails:
            raise ValueError("a quester hold does not parse")

    def record_freed(self, quest, since):
        # INSERT IGNORE: the statement always runs (the call is recorded);
        # completing a free keeps the first marker's since.
        self.calls.append(("record_freed", quest))
        if quest not in self.freed:
            self.freed[quest] = since

    def free(self, quest):
        self.calls.append(("free", quest))

    def take(self, quest, ticket):
        for r in self.rows:
            if r["quest"] == quest and r["ticket"] is None:
                r["ticket"] = ticket

    def filed(self, quest, ticket):
        for r in self.rows:
            if r["quest"] == quest and r["ticket"] == qt.FILING:
                r["ticket"] = ticket

    def release(self, quest):
        for r in self.rows:
            if r["quest"] == quest and r["ticket"] == qt.FILING:
                r["ticket"] = None


class FakeGitHub:
    def __init__(self, refuse=None, timeout=None):
        self.calls, self.refuse, self.timeout, self.next = [], refuse, timeout, 1000

    def call(self, method, path, body=None, ok=(200,)):
        self.calls.append((method, path, body))
        if self.refuse and self.refuse in path:
            raise RuntimeError("refused")
        if self.timeout and (self.timeout is True or self.timeout in path):
            raise TimeoutError("timed out")
        self.next += 1
        return types.SimpleNamespace(
            json=lambda n=self.next: {"id": n * 10, "number": n}
        )

    def issues(self):
        return [c for c in self.calls if c[1] == "/issues"]


class MatchClient:
    def __init__(self, match=77):
        self.match = match
        self.unlinked, self.comments, self.files = [], [], []

    def similar(self, heading):
        return types.SimpleNamespace(match=self.match, related=())

    def note_match(self, number, quest, heading):
        self.comments.append((number, quest))
        return number

    def file(self, heading, text):
        self.files.append((heading, text))
        return 900

    def retire(self, number, quest, count, newest, played=False):
        return True


class TheMaxPerPassSetting(unittest.TestCase):
    ENV = "QUEST_TICKET_MAX_PER_PASS"

    def setUp(self):
        self._saved = os.environ.pop(self.ENV, None)

    def tearDown(self):
        if self._saved is None:
            os.environ.pop(self.ENV, None)
        else:
            os.environ[self.ENV] = self._saved
        with stub_modules(pymysql=PYMYSQL):
            importlib.reload(qt)

    def reload_with(self, raw=None):
        if raw is None:
            os.environ.pop(self.ENV, None)
        else:
            os.environ[self.ENV] = raw
        with stub_modules(pymysql=PYMYSQL):
            return importlib.reload(qt)

    def test_unset_defaults_to_zero_without_a_line(self):
        with self.assertNoLogs("questtickets", level="WARNING"):
            fresh = self.reload_with()
        self.assertEqual(0, fresh.MAX_PER_PASS)

    def test_whole_numbers_from_zero_are_read(self):
        for raw, want in (("0", 0), ("5", 5), (" 12 ", 12)):
            with self.subTest(raw=raw):
                with self.assertNoLogs("questtickets", level="WARNING"):
                    fresh = self.reload_with(raw)
                self.assertEqual(want, fresh.MAX_PER_PASS)

    def test_an_invalid_value_counts_as_zero_and_logs_once(self):
        for raw in ("-1", "2.5", "abc", "", " "):
            with self.subTest(raw=raw):
                with self.assertLogs("questtickets", level="WARNING") as seen:
                    fresh = self.reload_with(raw)
                self.assertEqual(0, fresh.MAX_PER_PASS)
                self.assertEqual(1, len(seen.records))


class NothingFiledAtZero(unittest.TestCase):
    def setUp(self):
        cap = mock.patch.object(qt, "MAX_PER_PASS", 0)
        cap.start()
        self.addCleanup(cap.stop)

    def test_nothing_is_filed_and_no_similar_ticket_gets_a_comment_at_zero(self):
        client = MatchClient()
        done = qt.run(Store([row(1), row(2)]), client, (), "")
        self.assertEqual((done["filed"], done["matched"]), (0, 0))
        self.assertEqual(client.files, [])
        self.assertEqual(client.comments, [])

    def test_cold_quests_still_get_new_tries_at_zero(self):
        day = datetime(2027, 2, 3, 12, 0, 0)
        store = Store(
            [row(1, updated_at=day - timedelta(days=30))],
            now=day,
            holds=[("Bromli", json.dumps({"1": "requires item 8424"}))],
        )
        done = qt.run(store, qt.Client(FakeGitHub()), (), "")
        self.assertEqual((done["filed"], done["freed"]), (0, 1))
        self.assertEqual(store.calls, [("lift", 1), ("record_freed", 1), ("free", 1)])

    def test_new_rows_still_take_a_filed_quests_number_at_zero(self):
        store = Store([row(1, ticket=55), row(1, 8, "Mirra")])
        done = qt.run(store, MatchClient(), (), "")
        self.assertEqual((done["filed"], done["matched"], done["copied"]), (0, 0, 1))
        self.assertEqual(store.rows[1]["ticket"], 55)

    def test_finished_quests_are_still_closed_at_zero(self):
        store = Store(
            [
                dict(
                    row(101, ticket=2001),
                    reason="the quest giver would not give it",
                )
            ]
        )
        store.completed = lambda: [101]
        store.completion = lambda quest: (2, datetime(2026, 11, 19, 15, 29))
        github, log = mock.Mock(), mock.Mock()

        def call(method, path, body=None, ok=(200,)):
            if method == "GET":
                return types.SimpleNamespace(status=200, json=lambda: {"state": "open"})
            return None

        github.call.side_effect = call
        github.pages.return_value = []
        done = qt.run(store, qt.Client(github, log), ())
        self.assertEqual((done["filed"], done["retired"]), (0, 1))
        self.assertEqual(github.comment.call_count, 1)
        closes = [
            c
            for c in github.call.call_args_list
            if c.args[0] == "PATCH" and c.args[1] == "/issues/2001"
        ]
        self.assertEqual(
            closes[0].args[2], {"state": "closed", "state_reason": "not_planned"}
        )


class Filing(unittest.TestCase):
    def setUp(self):
        cap = mock.patch.object(qt, "MAX_PER_PASS", 5)
        cap.start()
        self.addCleanup(cap.stop)

    def run_pass(self, store, github=None, now=None):
        self.github = github or FakeGitHub()
        return qt.run(store, qt.Client(self.github), (), "", now=now)

    def test_two_questers_on_one_quest_are_one_issue_under_the_epic(self):
        store = Store([row(1), row(1, 8, "Mirra"), row(2)])
        done = self.run_pass(store)
        self.assertEqual(done["filed"], 2)
        self.assertEqual(len(self.github.issues()), 2)
        self.assertEqual({r["ticket"] for r in store.rows if r["quest"] == 1}, {1001})
        link = [c for c in self.github.calls if "sub_issues" in c[1]][0]
        self.assertEqual(link[1], "/issues/%d/sub_issues" % qt.EPIC)
        self.assertEqual(link[2], {"sub_issue_id": 10010})
        self.assertEqual(self.github.issues()[0][2]["labels"], list(qt.LABELS))

    def test_a_filed_quest_is_never_filed_again(self):
        store = Store([row(1)])
        self.run_pass(store)
        self.assertEqual(self.run_pass(store)["filed"], 0)
        self.assertEqual(self.github.issues(), [])

    def test_a_new_row_of_a_filed_quest_takes_its_number(self):
        store = Store([row(1, ticket=55), row(1, 8, "Mirra")])
        done = self.run_pass(store)
        self.assertEqual((done["filed"], done["copied"]), (0, 1))
        self.assertEqual(store.rows[1]["ticket"], 55)

    def test_a_refused_filing_frees_the_quest_and_stops_the_pass(self):
        store = Store([row(1), row(2)])
        with self.assertRaises(RuntimeError):
            self.run_pass(store, FakeGitHub(refuse="/issues"))
        self.assertIsNone(store.rows[0]["ticket"])

    def test_a_pass_that_fails_partway_still_records_its_pass_time(self):
        # Elder on #1726: a refused POST after earlier filings must not leave
        # the pass unrecorded, or a restart files five more inside the day.
        store = Store([row(1), row(2)])
        github = FakeGitHub()
        real_call = github.call

        def refuse_second_issue(method, path, body=None, ok=(200,)):
            if path == "/issues" and github.issues():
                github.calls.append((method, path, body))
                raise RuntimeError("refused")
            return real_call(method, path, body, ok)

        github.call = refuse_second_issue
        with self.assertRaises(RuntimeError):
            self.run_pass(store, github, now=5000.0)
        self.assertEqual(store.rows[0]["ticket"], 1001)
        self.assertEqual(store.last_pass(), 5000.0)

    def test_a_refused_link_keeps_the_issue_it_filed(self):
        store = Store([row(1)])
        done = self.run_pass(store, FakeGitHub(refuse="sub_issues"))
        self.assertEqual(store.rows[0]["ticket"], 1001)
        self.assertEqual(done["unlinked"], [1001])

    def test_a_linked_issue_is_not_reported_unlinked(self):
        self.assertEqual(self.run_pass(Store([row(1)]))["unlinked"], [])

    def test_a_filing_that_never_finished_is_reported_and_not_retried(self):
        done = self.run_pass(Store([row(1, ticket=qt.FILING)]))
        self.assertEqual((done["filed"], done["stuck"]), (0, [1]))
        self.assertEqual(self.github.issues(), [])

    def test_a_pass_is_bounded(self):
        store = Store([row(q) for q in range(1, qt.MAX_PER_PASS + 4)])
        self.assertEqual(self.run_pass(store)["filed"], qt.MAX_PER_PASS)

    def test_the_body_names_what_a_fixer_needs(self):
        info = types.SimpleNamespace(
            title="The Fargodeep Mine", zone_name="Elwynn", level=7
        )
        text = qt.body(
            62, info, [row(62)], [{"guid": 7, "mobcount1": 3}], "https://site.example/"
        )
        for want in (
            "The Fargodeep Mine",
            "Elwynn",
            "Level: 7",
            "Tharn",
            ql.FAILED_REASON,
            "mobcount1 3",
            "Cave:",
            "https://site.example/#/quests/62",
            "Part of #%d" % qt.EPIC,
        ):
            self.assertIn(want, text)

    def test_the_body_forbids_a_reason_keyed_on_the_quest_id(self):
        text = qt.body(62, None, [row(62)], [], "")
        out_of_scope = text.split("## Out of scope", 1)[1]
        self.assertIn("A reason string keyed on this quest's id", out_of_scope)

    def test_stolen_journal_ticket_explains_the_recorded_take_refusal(self):
        # bridge._record_quest_broken persists the reason from questers._giver_failure.
        reason = "the quest giver would not give it: no giver of that quest in reach"
        rows = [
            dict(row(218, guid=7, name="Fizzik"), reason=reason),
            dict(row(218, guid=8, name="Pindle"), reason=reason),
        ]
        text = qt.body(218, None, rows, [], "")
        self.assertEqual(text.count("Reason: " + reason), 2)
        self.assertEqual(text.count("Last objective counts: not in the log now"), 2)
        self.assertEqual(
            text.count(
                "At that take, the quest command found no live creature giver within "
                "its 20-yard arrival radius."
            ),
            1,
        )
        self.assertIn(
            "The stored rows explain the refusal but do not identify why the lookup "
            "found no giver.",
            text,
        )
        self.assertNotIn(
            "The take was refused because no living creature",
            qt.body(218, None, [row(218)], [], ""),
        )

    def test_already_in_log_take_refusal_is_explained_as_a_point_in_time_read(self):
        # This stored row shape is selected by questtickets.BROKEN_SQL. The
        # current questers.LOG_STATE_REFUSALS guard no longer counts this reason
        # as evidence of a broken take.
        reason = "the quest giver would not give it: already in the quest log"
        text = qt.body(
            222,
            None,
            [dict(row(222, name="Quester A"), reason=reason)],
            [],
            "",
        )

        self.assertIn("Reason: " + reason, text)
        self.assertIn(
            "The take refusal records that the quest was already in the character's "
            "quest log at the time. It is a log-state observation, not evidence that "
            "the quest's objectives cannot be completed.",
            text,
        )

    def test_tickets_default_to_the_open_quest_epic(self):
        with mock.patch.dict("os.environ", {}, clear=False) as env:
            env.pop("QUEST_TICKET_EPIC", None)
            with stub_modules(pymysql=PYMYSQL):
                fresh = importlib.reload(qt)
        self.assertEqual(3758, fresh.EPIC)

    def test_with_no_site_the_body_names_the_route_and_no_host(self):
        self.assertIn("Quests page: #/quests/62", qt.body(62, None, [row(62)], [], ""))

    def test_a_restart_does_not_start_a_second_pass_inside_a_day(self):
        now = 1_000_000.0
        cycle = 86400.0
        # Elapsed < cycle yields remainder cycle - elapsed
        self.assertEqual(
            qt.initial_delay(now - 7200.0, cycle, now),
            79200.0,
        )
        self.assertEqual(qt.initial_delay(None, cycle, now), 300.0)
        self.assertEqual(qt.initial_delay(now - 90000.0, cycle, now), 300.0)
        self.assertEqual(qt.initial_delay(now - 86300.0, cycle, now), 300.0)
        self.assertEqual(qt.initial_delay(now + 1000.0, cycle, now), cycle)

        # Drive a restart against a populated pass-time memo in the store
        store = Store([row(1)], last_pass=now - 7200.0)
        # On bridge restart inside a day (2 hours after previous pass), the delay
        # is the remainder of the 24-hour cycle (22 hours), preventing a duplicate pass
        restart_delay = qt.initial_delay(store.last_pass(), cycle, now)
        self.assertEqual(restart_delay, 79200.0)

        # When a day has passed since the recorded pass, restart only waits startup
        later = now - 7200.0 + cycle + 10.0
        self.assertEqual(qt.initial_delay(store.last_pass(), cycle, later), 300.0)

        # Running the pass updates the memo to now
        self.run_pass(store, now=later)
        self.assertEqual(store.last_pass(), later)
        self.assertEqual(
            qt.initial_delay(store.last_pass(), cycle, later + 3600.0),
            cycle - 3600.0,
        )

    def test_plan_with_earlier_row_in_non_broken_state_carrying_ticket(self):
        earlier_completed = row(1, guid=7, ticket=55, state=ql.COMPLETED)
        new_broken = row(1, guid=8, name="Mirra", ticket=None, state=ql.BROKEN)

        all_ledger = [earlier_completed, new_broken]

        def ticket_lookup(quest_id):
            for r in all_ledger:
                if r["quest"] == quest_id and r.get("ticket") is not None:
                    return r["ticket"]
            return None

        # Driving plan with broken rows only and ticket_for from non-broken row
        p = qt.plan([new_broken], ticket_for=ticket_lookup)
        self.assertEqual(p.new, ())
        self.assertEqual(p.copies, ((1, 55),))
        self.assertEqual(p.stuck, ())

        # If earlier row had FILING in flight, it is marked stuck
        p_stuck = qt.plan([new_broken], ticket_for=lambda q: qt.FILING)
        self.assertEqual(p_stuck.new, ())
        self.assertEqual(p_stuck.copies, ())
        self.assertEqual(p_stuck.stuck, (1,))

    def test_a_quest_filed_once_is_never_filed_again_after_its_row_leaves_broken(self):
        store = Store(
            [
                row(1, guid=7, ticket=55, state=ql.COMPLETED),
                row(1, guid=8, name="Mirra", ticket=None, state=ql.BROKEN),
            ]
        )
        done = self.run_pass(store)
        self.assertEqual((done["filed"], done["copied"]), (0, 1))
        self.assertEqual(self.github.issues(), [])
        self.assertEqual(store.rows[1]["ticket"], 55)

    def test_client_file_timeout_propagates_timeout_error(self):
        github = FakeGitHub(timeout="/issues")
        client = qt.Client(github)
        with self.assertRaises(TimeoutError):
            client.file("Quest 1", "Body")

    def test_a_timed_out_post_files_nothing_further(self):
        store = Store([row(1), row(2)])
        github = FakeGitHub(timeout="/issues")
        client = qt.Client(github)
        with self.assertRaises(TimeoutError):
            qt.run(store, client, (), "")
        self.assertEqual(store.rows[0]["ticket"], qt.FILING)
        self.assertIsNone(store.rows[1]["ticket"])

        github2 = FakeGitHub()
        client2 = qt.Client(github2)
        done = qt.run(store, client2, (), "")
        self.assertEqual(done["stuck"], [1])
        self.assertEqual(done["filed"], 1)
        self.assertEqual(len(github2.issues()), 1)
        self.assertIn("Quest 2", github2.issues()[0][2]["title"])
        self.assertEqual(store.rows[0]["ticket"], qt.FILING)

    def test_a_refused_post_releases_the_row(self):
        store = Store([row(1), row(2)])
        github = FakeGitHub(refuse="/issues")
        client = qt.Client(github)
        with self.assertRaises(RuntimeError):
            qt.run(store, client, (), "")
        self.assertIsNone(store.rows[0]["ticket"])

    def test_is_timeout_recognition(self):
        import urllib.error

        class CustomTimeout(Exception):
            pass

        self.assertTrue(qt._is_timeout(TimeoutError("request timed out")))
        self.assertTrue(
            qt._is_timeout(urllib.error.URLError(TimeoutError("connection timed out")))
        )
        self.assertTrue(qt._is_timeout(CustomTimeout("custom timeout")))
        self.assertTrue(
            qt._is_timeout(urllib.error.URLError(CustomTimeout("nested timeout")))
        )
        self.assertFalse(qt._is_timeout(RuntimeError("refused")))
        self.assertFalse(
            qt._is_timeout(urllib.error.URLError(RuntimeError("connection refused")))
        )
        self.assertFalse(qt._is_timeout(ValueError("bad format")))


class Plumbing(unittest.TestCase):
    def test_holes_refuses_an_empty_list(self):
        with self.assertRaises(ValueError):
            ql.holes(0)

    def test_no_credential_means_no_client(self):
        self.assertIsNone(qt.client_from_env(env={"QUEST_TICKET_APP_ID": "1"}))

    def test_the_token_asks_for_issues_only(self):
        env = {
            "QUEST_TICKET_APP_ID": "1",
            "QUEST_TICKET_INSTALLATION_ID": "2",
            "QUEST_TICKET_KEY_PATH": "/k",
        }
        self.assertEqual(
            qt.client_from_env(env=env).github.token.permissions, {"issues": "write"}
        )

    def test_the_column_is_added_once(self):
        for have, adds in ((0, 1), (1, 0)):
            cur = mock.Mock()
            cur.fetchone.return_value = {"n": have}
            qt.ensure_column(cur)
            done = [c.args[0] for c in cur.execute.call_args_list]
            self.assertEqual(done.count(qt.ADD_COLUMN_SQL), adds)

    def test_ticket_of_skips_a_filing_in_flight(self):
        self.assertIsNone(qt.ticket_of([row(1, ticket=qt.FILING)]))
        self.assertEqual(qt.ticket_of([row(1, ticket=9)])["number"], 9)

    def test_sql_store_ticket_reads_from_any_row(self):
        cur = mock.Mock()
        cur.fetchone.return_value = {"ticket": 42}
        store = qt.SqlStore(cur)
        self.assertEqual(store.ticket(10), 42)
        self.assertIn(qt.TICKET_SQL, [c.args[0] for c in cur.execute.call_args_list])

    def test_sql_store_pass_time_round_trips(self):
        cur = mock.Mock()
        cur.fetchone.return_value = {"since": 12345.0}
        store = qt.SqlStore(cur)
        self.assertEqual(store.last_pass(), 12345.0)
        store.record_pass(67890.0)
        self.assertIn(
            qt.RECORD_PASS_SQL, [c.args[0] for c in cur.execute.call_args_list]
        )

    def test_bridge_wires_delay_and_last_pass(self):
        bridge_src = (HERE / "bridge.py").read_text(encoding="utf-8")
        self.assertIn("initial_delay", bridge_src)
        self.assertIn("_read_last_quest_tickets_pass", bridge_src)
        self.assertIn("SqlStore(cur).last_pass()", bridge_src)


class QuesterBoundRefusalTest(unittest.TestCase):
    """A quest another quester completed is not filed for one quester's refusal."""

    def setUp(self):
        cap = mock.patch.object(qt, "MAX_PER_PASS", 5)
        cap.start()
        self.addCleanup(cap.stop)

    def refused(self, quest, reason, guid=8):
        r = row(quest, guid=guid, name="Pindle")
        r["reason"] = reason
        return r

    def test_completed_quest_with_only_refusals_files_nothing(self):
        rows = [
            self.refused(328, "the turn-in NPC would not take it: no object in reach"),
            self.refused(328, "the quest giver would not give it: not eligible", 9),
        ]
        todo = qt.plan(rows, completed={328})
        self.assertEqual(todo.new, ())

    def test_same_rows_file_when_nobody_completed_it(self):
        rows = [self.refused(328, "the turn-in NPC would not take it: no object")]
        self.assertEqual([q for q, _ in qt.plan(rows).new], [328])

    def test_a_stall_on_a_completed_quest_files_nothing(self):
        # A stall is one quester's two hours (questers.STALLED, #1867): where
        # another quester completed the quest it says nothing about the quest.
        rows = [self.refused(348, "its objectives did not move for 2 hours of play")]
        self.assertEqual(qt.plan(rows, completed={348}).new, ())

    def test_an_unsourced_stall_on_a_completed_quest_files_nothing(self):
        rows = [
            self.refused(
                348,
                "its objectives did not move for 2 hours of play, no huntable "
                "source supplies what it asks for, and questers cannot buy "
                "items from vendors",
            )
        ]
        self.assertEqual(qt.plan(rows, completed={348}).new, ())

    def test_a_stall_still_files_when_nobody_completed_it(self):
        rows = [self.refused(348, "its objectives did not move for 2 hours of play")]
        self.assertEqual([q for q, _ in qt.plan(rows).new], [348])

    def test_a_stall_beside_a_world_fact_on_a_completed_quest_still_files(self):
        rows = [
            self.refused(348, "its objectives did not move for 2 hours of play"),
            self.refused(348, "the turn-in NPC is not in the world", 9),
        ]
        self.assertEqual([q for q, _ in qt.plan(rows, completed={348}).new], [348])

    def test_a_failure_on_a_completed_quest_still_files(self):
        rows = [self.refused(348, ql.FAILED_REASON)]
        self.assertEqual([q for q, _ in qt.plan(rows, completed={348}).new], [348])

    def test_a_timed_failure_on_a_completed_quest_files_nothing(self):
        # A Hunter's Boast (257) allows 900 seconds. The log holds a timed quest
        # as failed when its time runs out: one quester's clock, and two other
        # questers completed it (#2291).
        rows = [
            self.refused(257, ql.FAILED_REASON),
            self.refused(257, ql.FAILED_REASON, 9),
        ]
        self.assertEqual(qt.plan(rows, completed={257}, timed={257}).new, ())

    def test_a_timed_failure_still_files_when_nobody_completed_it(self):
        rows = [self.refused(258, ql.FAILED_REASON)]
        self.assertEqual([q for q, _ in qt.plan(rows, timed={258}).new], [258])

    def test_a_failure_with_a_world_note_on_a_timed_quest_still_files(self):
        # questers._failed_reason adds world facts to FAILED (an objective that
        # spawns only off the quest's map): that is not the timer alone.
        reason = (
            ql.FAILED_REASON + "; its objective creature 1194 has no spawn on "
            "the quest's map (6 on other maps)"
        )
        rows = [self.refused(257, reason)]
        self.assertEqual(
            [q for q, _ in qt.plan(rows, completed={257}, timed={257}).new], [257]
        )

    def test_run_reads_timed_quests_from_the_catalogue(self):
        store = Store([self.refused(257, ql.FAILED_REASON)])
        store.completed = lambda: [257]
        timed = types.SimpleNamespace(id=257, time_allowed=900)
        out = qt.run(store, qt.Client(FakeGitHub()), [timed])
        self.assertEqual(out["filed"], 0)
        store = Store([self.refused(257, ql.FAILED_REASON)])
        store.completed = lambda: [257]
        out = qt.run(store, qt.Client(FakeGitHub()), [])
        self.assertEqual(out["filed"], 1)

    def test_run_reads_completed_from_the_store(self):
        store = Store([self.refused(353, "the quest giver would not give it: x")])
        store.completed = lambda: [353]
        out = qt.run(store, qt.Client(FakeGitHub()), [])
        self.assertEqual(out["filed"], 0)


class Retirement(unittest.TestCase):
    def test_plan_retires_only_linked_completed_quests_with_refusals(self):
        refusal = "the quest giver would not give it: not eligible"
        rows = [
            dict(row(101, ticket=2001), reason=refusal),
            dict(row(101, guid=8), reason=refusal),
            dict(row(102, ticket=2002), reason=refusal),
            row(102, guid=8, ticket=2002),
            dict(row(103, ticket=2003), reason=refusal),
            dict(row(104), reason=refusal),
            dict(row(105, ticket=qt.FILING), reason=refusal),
            dict(row(106), reason=refusal),
        ]
        todo = qt.plan(
            rows, ticket_for={104: 2004}, completed={101, 102, 104, 105, 106}
        )
        self.assertEqual(todo.retire, ((101, 2001), (104, 2004)))
        self.assertEqual(todo.copies, ((101, 2001), (104, 2004)))
        self.assertEqual(todo.stuck, (105,))
        self.assertEqual(todo.new, ())

    def test_plan_retires_a_completed_quest_whose_rows_are_stalls_and_refusals(self):
        stall = "its objectives did not move for 2 hours of play"
        refusal = "the quest giver would not give it: no giver of that quest in reach"
        rows = [
            dict(row(255, ticket=2290), reason=stall),
            dict(row(246, ticket=2288), reason=stall),
            dict(row(246, guid=8, ticket=2288), reason=refusal),
            dict(row(25, ticket=1728), reason=stall),
            dict(row(348, ticket=3019), reason=stall),
            dict(
                row(348, guid=8, ticket=3019),
                reason="the quest giver is not in the world",
            ),
        ]
        todo = qt.plan(rows, completed={255, 246, 348})
        self.assertEqual(todo.retire, ((246, 2288), (255, 2290)))
        self.assertEqual(todo.new, ())

    def test_plan_retires_a_completed_timed_quest_whose_rows_are_failures(self):
        # Quest 257 (#2291): two questers completed it; its broken rows are two
        # timed-out failures and one reward refusal.
        rows = [
            dict(row(257, ticket=2291), reason=ql.FAILED_REASON),
            dict(row(257, guid=8, ticket=2291), reason=ql.FAILED_REASON),
            dict(
                row(257, guid=9, ticket=2291),
                reason="the turn-in NPC would not take it: the core will not "
                "reward it now",
            ),
            dict(row(212, ticket=2100), reason=ql.FAILED_REASON),
        ]
        todo = qt.plan(rows, completed={257, 212}, timed={257})
        self.assertEqual(todo.retire, ((257, 2291),))
        self.assertEqual(todo.new, ())

    def test_run_closes_at_most_ten_open_tickets_with_completion_evidence(self):
        store = Store(
            [
                dict(
                    row(q, ticket=2000 + q), reason="the turn-in NPC would not take it"
                )
                for q in range(1, 14)
            ]
        )
        store.completed = lambda: range(1, 14)
        store.completion = lambda quest: (2, datetime(2026, 11, 19, 15, 29))
        github, log = mock.Mock(), mock.Mock()

        def call(method, path, body=None, ok=(200,)):
            if method == "GET":
                if path == "/issues/2001":
                    return types.SimpleNamespace(status=404)
                state = "closed" if path == "/issues/2002" else "open"
                return types.SimpleNamespace(status=200, json=lambda: {"state": state})

        github.call.side_effect = call
        github.pages.return_value = []
        done = qt.run(store, qt.Client(github, log), ())

        retired = range(2003, 2013)
        self.assertEqual(done["retired"], 10)
        self.assertEqual(done["filed"], 0)
        self.assertEqual(
            [c for c in github.call.call_args_list if c.args[0] == "PATCH"],
            [
                mock.call(
                    "PATCH",
                    f"/issues/{n}",
                    {"state": "closed", "state_reason": "not_planned"},
                )
                for n in retired
            ],
        )
        self.assertEqual(
            [c.args[0] for c in github.comment.call_args_list], list(retired)
        )
        for number, comment in (c.args for c in github.comment.call_args_list):
            self.assertIn(f"Quest {number - 2000} ", comment)
            self.assertIn("2 questers", comment)
            self.assertIn("2026-11-19 15:29:00", comment)
        self.assertEqual(log.info.call_count, 10)
        for call in log.info.call_args_list:
            self.assertTrue(call.args[0].startswith("questtickets: retired"))
        self.assertEqual([r["ticket"] for r in store.rows], list(range(2001, 2014)))

    def test_retry_after_a_refused_close_does_not_repeat_the_comment(self):
        store = Store(
            [dict(row(101, ticket=2001), reason="the quest giver would not give it")]
        )
        store.completed = lambda: [101]
        store.completion = lambda quest: (1, None)
        github, log = mock.Mock(), mock.Mock()
        github.pages.return_value = []
        open_issue = types.SimpleNamespace(status=200, json=lambda: {"state": "open"})
        github.call.side_effect = [
            open_issue,
            RuntimeError("refused"),
            open_issue,
            None,
        ]
        client = qt.Client(github, log)

        with self.assertRaisesRegex(RuntimeError, "refused"):
            qt.run(store, client, (), now=5000)
        self.assertEqual(store.last_pass(), 5000)
        log.info.assert_not_called()
        self.assertEqual(github.comment.call_count, 1)
        comment = github.comment.call_args.args[1]
        self.assertIn("completed by 1 quester.", comment)
        self.assertIn("completion time is unknown", comment)

        github.pages.return_value = [{"id": 5001, "body": comment}]
        store.completion = lambda quest: (2, datetime(2026, 11, 19, 15, 29))
        github.call.side_effect = [open_issue, None, None]
        self.assertEqual(qt.run(store, client, (), now=91500)["retired"], 1)
        self.assertEqual(github.comment.call_count, 1)
        method, path, update = github.call.call_args_list[-2].args
        self.assertEqual((method, path), ("PATCH", "/issues/comments/5001"))
        self.assertIn("2 questers", update["body"])
        self.assertIn("2026-11-19 15:29:00", update["body"])
        log.info.assert_called_once()

    def test_a_finished_quest_with_an_unticked_box_gets_one_comment_and_stays_open(
        self,
    ):
        text = qt.body(101, None, [row(101)], [], "")
        self.assertIn("- [ ] ", text)
        issue = types.SimpleNamespace(
            status=200, json=lambda: {"state": "open", "body": text}
        )
        store = Store(
            [dict(row(101, ticket=2001), reason="the quest giver would not give it")]
        )
        store.completed = lambda: [101]
        store.completion = lambda quest: (2, None)
        github, log = mock.Mock(), mock.Mock()
        github.pages.return_value = []
        github.call.return_value = issue
        client = qt.Client(github, log)

        self.assertEqual(qt.run(store, client, (), now=5000)["retired"], 0)
        self.assertEqual(github.comment.call_count, 1)
        said = github.comment.call_args.args[1]
        self.assertIn("Quest 101 was completed by 2 questers.", said)

        github.pages.return_value = [{"id": 5001, "body": said}]
        store.completion = lambda quest: (3, None)
        self.assertEqual(qt.run(store, client, (), now=91500)["retired"], 0)
        self.assertEqual(github.comment.call_count, 1)
        self.assertEqual({c.args[0] for c in github.call.call_args_list}, {"GET"})

        # With every box ticked it is closed as before.
        text = text.replace("- [ ] ", "- [x] ")
        self.assertEqual(qt.run(store, client, (), now=181000)["retired"], 1)

    def test_the_comments_on_open_boxes_share_the_limit_of_a_pass(self):
        store = Store(
            [
                dict(
                    row(q, ticket=2000 + q), reason="the quest giver would not give it"
                )
                for q in range(1, 14)
            ]
        )
        store.completed = lambda: range(1, 14)
        store.completion = lambda quest: (1, None)
        github = mock.Mock()
        github.pages.return_value = []
        github.call.return_value = types.SimpleNamespace(
            status=200, json=lambda: {"state": "open", "body": "- [ ] one"}
        )
        self.assertEqual(qt.run(store, qt.Client(github), ())["retired"], 0)
        self.assertEqual(github.comment.call_count, qt.MAX_RETIRE_PER_PASS)

    def test_a_ticket_holding_a_pending_proof_is_not_retired(self):
        # Quest 712's shape: an open awaiting-live-check ticket whose body
        # carries a Proof: decree line and an unchecked Live criterion stays
        # open with no retirement comment or closure.
        issue = types.SimpleNamespace(
            status=200,
            json=lambda: {
                "state": "open",
                "labels": [
                    {"name": "awaiting-live-check"},
                    {"name": "area:questing"},
                ],
                "body": (
                    "## What\n"
                    "Proof: decree study-of-the-elements-rock-quest-712-aimed-hunt\n"
                    "\n"
                    "## Acceptance criteria\n"
                    "- [ ] Live: A quester can finish this quest\n"
                    "- [ ] Live: The ledger reason is gone or explained\n"
                ),
            },
        )
        store = Store(
            [dict(row(712, ticket=2001), reason="the turn-in NPC would not take it")]
        )
        store.completed = lambda: [712]
        store.completion = lambda quest: (1, None)
        github, log = mock.Mock(), mock.Mock()
        github.pages.return_value = []
        github.call.return_value = issue
        client = qt.Client(github, log)

        self.assertEqual(qt.run(store, client, (), now=5000)["retired"], 0)
        github.comment.assert_not_called()
        closed = [
            c
            for c in github.call.call_args_list
            if c.args[0] == "PATCH"
            and c.args[1] == "/issues/2001"
            and c.args[2] == {"state": "closed", "state_reason": "not_planned"}
        ]
        self.assertEqual(closed, [])
        self.assertEqual(log.info.call_count, 1)
        self.assertIn("pending proof", log.info.call_args.args[0])

    def test_bridge_parser_agrees_with_runner_grammar(self):
        # The bridge owns a copy of the due selector's proof grammar (the
        # image ships questtickets.py but not the ephemeral package). Keep
        # the two in agreement on every body shape so retirement and the due
        # selector never disagree on which tickets wait on a live check.
        from ephemeral.due import (
            LABEL_WAITING as RUNNER_LABEL,
            proof_decree as RUNNER_PROOF,
        )

        self.assertEqual(qt._LABEL_WAITING, RUNNER_LABEL)
        bodies = [
            ("Proof: decree study-of-the-elements-rock-quest-712-aimed-hunt", True),
            ("Proof: decree abc", True),
            ("Proof: decree  ", False),
            ("proof: decree abc", False),
            ("Proof: read a wowsql query", False),
            ("", False),
        ]
        for body, expect in bodies:
            with self.subTest(body=body):
                self.assertEqual(bool(qt._PROOF_DECREE_RE.search(body)), expect, body)
                self.assertEqual(bool(RUNNER_PROOF(body)), expect, body)

        # Full guard on the two classifiers, label and body, against an
        # awaiting-live-check ticket with a valid pending proof.
        issue = types.SimpleNamespace(
            status=200,
            json=lambda: {
                "state": "open",
                "labels": [{"name": "awaiting-live-check"}],
                "body": (
                    "## What\n"
                    "Proof: decree study-of-the-elements-rock-quest-712-aimed-hunt\n"
                    "\n"
                    "## Acceptance criteria\n"
                    "- [ ] Live: A quester can finish this quest\n"
                ),
            },
        )
        self.assertTrue(qt._holds_pending_proof(issue))


class LoomClassification(unittest.TestCase):
    """The ticket body is read by Loom's criteria gate (quadseven/loom
    bus/criteria_gate.py `kind`, bus/tickets.py `has_proof_request`). Both
    rules are restated minimally here, not imported: a criterion starting with
    `Live:` is live, anything else is read as code, and a live-only ticket is
    briefed when What carries a standalone `Proof:` line."""

    LIVE_RE = re.compile(r"^\s*live\b", re.I)
    PROOF_RE = re.compile(r"^Proof:[ \t]+\S", re.M)

    def kind(self, text):
        return "live" if self.LIVE_RE.match(" ".join(text.split())) else "code"

    def sections(self, text):
        found = {}
        for m in re.finditer(r"^## (\w[\w ]*)\n(.*?)(?=^## |\Z)", text, re.M | re.S):
            found[m.group(1)] = m.group(2)
        return found

    def generated(self):
        return qt.body(42, None, [row(42)], [], "")

    def criteria(self, text):
        return [
            line[len("- [ ] ") :]
            for line in self.sections(text)["Acceptance criteria"].splitlines()
            if line.startswith("- [ ] ")
        ]

    def test_the_old_unmarked_criteria_read_as_code(self):
        for old in (
            "A quester can finish this quest, or the ticket says why no one can",
            "The ledger reason is gone or explained",
        ):
            self.assertEqual(self.kind(old), "code")

    def test_each_live_only_criterion_is_marked_live(self):
        kinds = {c: self.kind(c) for c in self.criteria(self.generated())}
        self.assertEqual(
            kinds,
            {
                "Live: A quester can finish this quest, or the ticket says why no one can": "live",
                "A test or a ledger row shows it": "code",
                "Live: The ledger reason is gone or explained": "live",
            },
        )

    def test_what_carries_a_proof_line_naming_a_read_only_ledger_check(self):
        what = self.sections(self.generated())["What"]
        lines = [x for x in what.splitlines() if self.PROOF_RE.match(x)]
        self.assertEqual(len(lines), 1)
        self.assertIn("SELECT", lines[0])
        self.assertIn("overseer_quest_ledger WHERE quest = 42", lines[0])
        self.assertNotIn(
            "Proof:", "".join(self.sections(self.generated())["Acceptance criteria"])
        )

    def test_a_stall_only_ticket_is_marked_the_same_way(self):
        stalled = [dict(row(42), reason="stalled: no progress")]
        text = qt.body(42, None, stalled, [], "")
        self.assertEqual(
            [self.kind(c) for c in self.criteria(text)], ["live", "code", "live"]
        )
        self.assertTrue(self.PROOF_RE.search(self.sections(text)["What"]))


class TheColdQuestsAreFreed(unittest.TestCase):
    """A waiting quest whose every row's verdict is older than COLD_DAYS days
    is not filed: its rows are freed for the questers to try again (#4540).
    dir-wow's rule of 2026-12-23 02:57Z: a reason older than 14 days is not
    filed, and only a fresh failure of the same kind makes a ticket."""

    DAY0 = datetime(2027, 2, 3, 12, 0, 0)
    UNSOURCED = "requires item 8424, which no creature drops"

    def setUp(self):
        cap = mock.patch.object(qt, "MAX_PER_PASS", 5)
        cap.start()
        self.addCleanup(cap.stop)

    def cold(self, quest, guid=7, name="Tharn", age_days=30):
        return row(quest, guid, name, updated_at=self.DAY0 - timedelta(days=age_days))

    def hold(self, quest):
        return json.dumps({str(quest): self.UNSOURCED, "_stall_clock": 3441})

    def store(self, rows, holds=(), freed=None, lift_fails=False, now_fails=False):
        self.github = FakeGitHub()
        return Store(
            rows,
            now=self.DAY0,
            holds=holds,
            freed=freed,
            lift_fails=lift_fails,
            now_fails=now_fails,
        )

    def run_pass(self, store):
        return qt.run(store, qt.Client(self.github), (), "")

    def test_a_cold_quest_is_freed_and_not_filed(self):
        store = self.store([self.cold(1)], holds=[("Bromli", self.hold(1))])
        done = self.run_pass(store)
        self.assertEqual(done["filed"], 0)
        self.assertEqual(done["freed"], 1)
        self.assertEqual(self.github.issues(), [])
        # The free's order: every lift, then the marker, then the rows, so a
        # break never leaves rows gone while a hold or the memory copy stands.
        self.assertEqual(store.calls, [("lift", 1), ("record_freed", 1), ("free", 1)])
        self.assertEqual(store.freed[1], self.DAY0)

    def test_one_fresh_row_blocks_the_free_and_the_quest_files(self):
        store = self.store(
            [
                self.cold(1, 7, "Bromli"),
                row(1, 8, "Mirra", updated_at=self.DAY0 - timedelta(days=1)),
            ],
            holds=[("Bromli", self.hold(1))],
        )
        done = self.run_pass(store)
        self.assertEqual(done["filed"], 1)
        self.assertEqual(store.calls, [])

    def test_a_row_with_no_read_age_counts_fresh(self):
        # The gate frees only on readable evidence: a fixture row (or a row
        # the realm cannot date) is never cold, so nothing old is filed
        # differently and nothing is freed on a guess.
        store = self.store([row(1)], holds=[("Bromli", self.hold(1))])
        done = self.run_pass(store)
        self.assertEqual(done["filed"], 1)
        self.assertEqual(store.calls, [])

    def test_a_freed_quest_that_fails_again_files_even_when_cold(self):
        # The marker's promise: the failure that comes back after a free
        # files ahead of the age gate, whenever it is newer than the free.
        since = self.DAY0 - timedelta(days=20)
        store = self.store(
            [self.cold(1, age_days=19)],
            freed={1: since},
        )
        done = self.run_pass(store)
        self.assertEqual(done["filed"], 1)
        self.assertEqual(store.calls, [])

    def test_a_failure_in_the_markers_own_second_files(self):
        # The equal second falls on the filing side: a verdict written in the
        # marker's own second cannot be ordered against it, and filing is
        # the side that never turns a persistent break into a silent monthly
        # re-free.
        store = self.store([row(1, updated_at=self.DAY0)], freed={1: self.DAY0})
        done = self.run_pass(store)
        self.assertEqual(done["filed"], 1)
        self.assertEqual(store.calls, [])

    def test_a_free_that_never_finished_is_completed(self):
        # A break between the marker and the DELETE leaves the cold rows
        # standing under a live marker. The next pass finishes the free and
        # keeps the first marker's since (INSERT IGNORE).
        since = self.DAY0 - timedelta(days=5)
        store = self.store(
            [self.cold(1)], holds=[("Bromli", self.hold(1))], freed={1: since}
        )
        done = self.run_pass(store)
        self.assertEqual(done["filed"], 0)
        self.assertEqual(store.calls, [("lift", 1), ("record_freed", 1), ("free", 1)])
        self.assertEqual(store.freed[1], since)

    def test_the_two_budgets_are_separate(self):
        rows = [self.cold(q, 7, "Bromli") for q in range(1, 7)]
        rows += [row(q) for q in range(7, 13)]
        store = self.store(rows, holds=[("Bromli", self.hold(1))])
        done = self.run_pass(store)
        self.assertEqual(done["filed"], qt.MAX_PER_PASS)
        self.assertEqual(done["freed"], qt.MAX_FREE_PER_PASS)
        self.assertEqual(len(self.github.issues()), qt.MAX_PER_PASS)
        self.assertEqual([q for op, q in store.calls if op == "lift"], [1, 2, 3, 4, 5])
        self.assertNotIn(("free", 6), store.calls)
        self.assertIsNone(store.rows[5]["ticket"])
        self.assertIsNone(store.rows[11]["ticket"])

    def test_a_lift_that_fails_skips_the_quest_and_files_the_fresh_ones(self):
        store = self.store(
            [self.cold(1), row(2)],
            holds=[("Bromli", self.hold(1))],
            lift_fails=True,
        )
        with self.assertLogs("questtickets", level="INFO") as seen:
            done = self.run_pass(store)
        self.assertEqual(done["filed"], 1)
        # The lift was attempted and spent the quest's place; nothing was
        # freed after it (no marker, no rows gone) and the fresh quest filed.
        self.assertEqual(store.calls, [("lift", 1)])
        self.assertIsNone(store.rows[0]["ticket"])
        self.assertEqual(
            len([r for r in seen.records if "quest 1" in r.getMessage()]), 1
        )

    def test_a_clock_read_failure_files_and_frees_nothing(self):
        # A failed read: nothing filed and nothing freed this night, one log
        # line, from the loop's except.
        store = self.store(
            [self.cold(1), row(2)],
            holds=[("Bromli", self.hold(1))],
            now_fails=True,
        )
        with self.assertRaises(ValueError):
            self.run_pass(store)
        self.assertEqual(self.github.issues(), [])
        self.assertEqual(store.calls, [])

    def test_five_fresh_quests_do_not_starve_the_frees(self):
        # The walk's old shape spent the night on the lowest quest numbers:
        # five fresh quests ahead of the cold ones filed, the loop broke, and
        # no quest was ever freed. The night frees first, then files.
        rows = [row(q) for q in range(1, 6)]
        rows += [self.cold(q, 7, "Bromli") for q in range(11, 17)]
        store = self.store(rows, holds=[("Bromli", self.hold(11))])
        done = self.run_pass(store)
        self.assertEqual(done["filed"], qt.MAX_PER_PASS)
        self.assertEqual(done["freed"], qt.MAX_FREE_PER_PASS)
        self.assertEqual(len(self.github.issues()), qt.MAX_PER_PASS)
        self.assertEqual(
            [q for op, q in store.calls if op == "lift"], [11, 12, 13, 14, 15]
        )

    def test_a_filing_that_raises_leaves_the_frees_done(self):
        # A refused filing raises and the pass stops, but the night's frees
        # ran first and stand: the rows are gone and the marker is written.
        github = FakeGitHub(refuse="/issues")
        store = Store(
            [row(1), self.cold(2, 7, "Bromli")],
            now=self.DAY0,
            holds=[("Bromli", self.hold(2))],
        )
        with self.assertRaises(RuntimeError):
            qt.run(store, qt.Client(github), (), "")
        self.assertEqual(store.calls, [("lift", 2), ("record_freed", 2), ("free", 2)])
        self.assertEqual(store.freed[2], self.DAY0)

    def test_one_bad_hold_caps_the_nights_attempts(self):
        # The night's budget counts ATTEMPTS, success or not: one unparsable
        # hold raises in every lift, and the cap stops the attempts at five
        # instead of reading the holds apart once per cold quest.
        store = self.store(
            [self.cold(q, 7, "Bromli") for q in range(1, 11)],
            holds=[("Bromli", self.hold(1))],
            lift_fails=True,
        )
        with self.assertLogs("questtickets", level="INFO") as seen:
            done = self.run_pass(store)
        self.assertEqual(done["filed"], 0)
        self.assertEqual(done["freed"], 0)
        self.assertEqual(
            len([q for op, q in store.calls if op == "lift"]), qt.MAX_FREE_PER_PASS
        )
        self.assertEqual(
            len([r for r in seen.records if "could not be freed" in r.getMessage()]),
            qt.MAX_FREE_PER_PASS,
        )

    def test_the_coldest_go_first(self):
        # The attempts are spent on the quests that waited longest: the
        # oldest newest verdict leads, ties by quest number.
        rows = [
            self.cold(3, 7, "Bromli", age_days=40),
            self.cold(1, 8, "Mirra", age_days=30),
            self.cold(2, 9, "Fizzik", age_days=35),
            self.cold(5, 10, "Pindle", age_days=30),
            self.cold(4, 11, "Hoofa", age_days=30),
        ]
        store = self.store(rows, holds=[("Bromli", self.hold(1))])
        done = self.run_pass(store)
        self.assertEqual(done["freed"], 5)
        self.assertEqual([q for op, q in store.calls if op == "lift"], [3, 2, 1, 4, 5])

    def test_freed_quests_read_what_the_store_answers(self):
        cur = mock.Mock()
        cur.fetchall.return_value = [
            {"subject": "freed_4463", "since": 5.0, "since_at": self.DAY0},
            {"subject": "last_pass", "since": 1.0, "since_at": self.DAY0},
        ]
        store = qt.SqlStore(cur)
        freed = store.freed_quests()
        self.assertEqual(freed, {4463: self.DAY0})
        self.assertIn(qt.FREED_SQL, [c.args[0] for c in cur.execute.call_args_list])
        self.assertEqual(
            cur.execute.call_args_list[-1].args[1],
            (qt.MEMO_KIND, "freed_%"),
        )


class TheFreeQueries(unittest.TestCase):
    """The free's SQL and the hold-value shape, pinned."""

    def test_the_free_reads_and_writes_the_memo_by_exact_subjects(self):
        # The kind's older readers bear the subject "last_pass"; the marker's
        # reader is the repair's own, the one LIKE on the kind.
        self.assertIn("WHERE kind = %s AND subject = %s", qt.LAST_PASS_SQL)
        self.assertIn("INSERT IGNORE INTO overseer_bridge_memo", qt.RECORD_FREED_SQL)
        self.assertIn("subject LIKE %s", qt.FREED_SQL)
        # The marker's expiry is the database's own clock, as its since is:
        # the pod's clock never decides what the store keeps.
        self.assertIn("expires > UNIX_TIMESTAMP()", qt.FREED_SQL)
        self.assertIn("FROM_UNIXTIME(since)", qt.FREED_SQL)
        self.assertEqual(qt.FREED_PREFIX, "freed_")
        self.assertEqual(qt.QUESTER_MEMO_KIND, "quester_broken")
        self.assertEqual(qt.QUESTER_CLOCK_KEY, "_stall_clock")
        self.assertIn(
            "DELETE FROM overseer_quest_ledger WHERE quest = %s AND state = %s",
            qt.FREE_SQL,
        )
        # The delete is state-scoped: a quest's completed rows survive a free.
        self.assertIn("AND state = %s", qt.FREE_SQL)

    def test_the_lifted_value_keeps_the_clock_key_or_empties_the_row(self):
        two = {"4463": "requires item 8424", "4464": "also held", "_stall_clock": 3441}
        self.assertEqual(
            qt.lifted_value(4463, two), {"4464": "also held", "_stall_clock": 3441}
        )
        # A memo left holding only the bridge's clock key holds no quest and
        # loses its row; an empty value loses it the same.
        self.assertIsNone(qt.lifted_value(1, {"1": "x", "_stall_clock": 3441}))
        self.assertIsNone(qt.lifted_value(1, {"1": "x"}))
        self.assertIsNone(qt.lifted_value(1, {}))
        # A quest the memo does not hold leaves the value as it is.
        untouched = {"4463": "requires item 8424", "_stall_clock": 3441}
        self.assertEqual(qt.lifted_value(1, untouched), untouched)
        with self.assertRaises(ValueError):
            qt.lifted_value(1, "not a memo value")

    def test_the_lift_parses_every_hold_and_skips_the_unheld(self):
        cur = mock.Mock()
        cur.fetchall.return_value = [
            {
                "subject": "Bromli",
                "value": json.dumps({"1": "x", "_stall_clock": 3441}),
            },
            {
                "subject": "Fizzik",
                "value": json.dumps({"2": "y", "_stall_clock": 3441}),
            },
        ]
        store = qt.SqlStore(cur)
        self.assertEqual(store.lift(1), 1)
        writes = [
            c for c in cur.execute.call_args_list if c.args[0].startswith("UPDATE")
        ]
        deletes = [
            c for c in cur.execute.call_args_list if c.args[0].startswith("DELETE")
        ]
        self.assertEqual(len(writes), 0)
        self.assertEqual(len(deletes), 1)

    def test_the_lift_raises_on_an_unparsable_hold(self):
        cur = mock.Mock()
        cur.fetchall.return_value = [
            {"subject": "Bromli", "value": "not json"},
            {"subject": "Fizzik", "value": json.dumps({"1": "x"})},
        ]
        store = qt.SqlStore(cur)
        with self.assertRaises(ValueError):
            store.lift(1)
        # Every hold is parsed before the first write, so a bad value frees
        # nothing that night.
        self.assertEqual(
            [
                c
                for c in cur.execute.call_args_list
                if not c.args[0].startswith("SELECT")
            ],
            [],
        )


if __name__ == "__main__":
    unittest.main()
