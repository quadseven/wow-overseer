"""The quest ledger (#923): taken, completed, broken and abandoned off the
questers' quest status, and the bridge pass that writes it."""

import datetime
import pathlib
import struct
import sys
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import, stub_modules
import source_utils

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import questledger as ql


def _real_pymysql_err():
    """The installed driver's own err module, loaded past any stub an earlier
    suite put in sys.modules, or None where PyMySQL is not installed."""
    current = sys.modules.get("pymysql")
    if hasattr(current, "connect"):
        return current.err
    ours = [n for n in sys.modules if n == "pymysql" or n.startswith("pymysql.")]
    stubs = {n: sys.modules.pop(n) for n in ours}
    try:
        import pymysql.err as real
    except ImportError:
        real = None
    finally:
        for n in [n for n in sys.modules if n == "pymysql" or n.startswith("pymysql.")]:
            del sys.modules[n]
        sys.modules.update(stubs)
    return real


REAL_ERR = _real_pymysql_err()
NO_PYMYSQL = "needs PyMySQL (pip install -r tests/requirements.txt); CI installs it"

NOW = datetime.datetime(2026, 10, 13, 12, 0, 0)
EARLIER = datetime.datetime(2026, 10, 13, 9, 0, 0)
CHARS = {7: "Tharn", 8: "Mirra"}


def ledger(quest, guid, state, first=EARLIER, finished=None, reason="", name=None):
    return {
        "quest": quest,
        "guid": guid,
        "character_name": name or CHARS[guid],
        "state": state,
        "first_taken": first,
        "finished": finished,
        "reason": reason,
    }


def log(quest, guid, status=3):
    return {"guid": guid, "quest": quest, "status": status}


def rewarded(quest, guid):
    return {"guid": guid, "quest": quest}


def moved(ledger_rows=(), log_rows=(), rewarded_rows=()):
    return {
        (e.quest, e.guid): e
        for e in ql.changes(CHARS, ledger_rows, log_rows, rewarded_rows, NOW)
    }


class TheLedgerMoves(unittest.TestCase):
    def test_a_quest_in_the_log_is_taken_from_now(self):
        e = moved(log_rows=[log(10, 7), log(11, 7, status=1)])
        self.assertEqual(e[(10, 7)].args(), (10, 7, "Tharn", "taken", NOW, None, ""))
        self.assertEqual(e[(11, 7)].state, "taken")

    def test_a_taken_quest_still_in_the_log_writes_nothing(self):
        self.assertEqual(moved([ledger(10, 7, "taken")], [log(10, 7)]), {})

    def test_a_rewarded_quest_the_ledger_watched_is_completed_now(self):
        e = moved([ledger(10, 7, "taken")], rewarded_rows=[rewarded(10, 7)])
        self.assertEqual(
            e[(10, 7)].args(), (10, 7, "Tharn", "completed", EARLIER, NOW, "")
        )

    def test_a_quest_rewarded_before_the_ledger_looked_has_no_times(self):
        e = moved(rewarded_rows=[rewarded(10, 8)])
        self.assertEqual(
            e[(10, 8)].args(), (10, 8, "Mirra", "completed", None, None, "")
        )
        self.assertEqual(
            moved([ledger(10, 8, "completed", None)], (), [rewarded(10, 8)]), {}
        )

    def test_a_failed_quest_is_broken_with_its_reason(self):
        e = moved([ledger(10, 7, "taken")], [log(10, 7, status=5)])
        self.assertEqual(
            e[(10, 7)].args(),
            (10, 7, "Tharn", "broken", EARLIER, NOW, ql.FAILED_REASON),
        )
        # Seen failed the first time it is seen at all.
        self.assertEqual(
            moved(log_rows=[log(11, 7, status=5)])[(11, 7)].first_taken, NOW
        )

    def test_a_broken_quest_dropped_from_the_log_stays_broken(self):
        old = ledger(10, 7, "broken", finished=EARLIER, reason=ql.FAILED_REASON)
        self.assertEqual(moved([old]), {})

    def test_a_stalled_quest_back_in_the_log_clears_its_ledger_reason(self):
        old = ledger(
            180,
            8,
            "broken",
            finished=EARLIER,
            reason="its objectives did not move for 2 hours of play",
        )
        entry = moved([old], [log(180, 8)])[(180, 8)]
        self.assertEqual((entry.state, entry.reason), ("taken", ""))

    def test_a_failed_quest_back_in_the_log_clears_its_ledger_reason(self):
        old = ledger(29, 7, "broken", finished=EARLIER, reason=ql.FAILED_REASON)
        entry = moved([old], [log(29, 7)])[(29, 7)]
        self.assertEqual((entry.state, entry.reason), ("taken", ""))

    def test_a_taken_quest_gone_from_the_log_unrewarded_is_abandoned(self):
        e = moved([ledger(10, 7, "taken")])
        self.assertEqual(
            e[(10, 7)].args(),
            (10, 7, "Tharn", "abandoned", EARLIER, NOW, ql.ABANDONED_REASON),
        )

    def test_an_abandoned_quest_taken_again_keeps_its_first_time(self):
        old = ledger(10, 7, "abandoned", finished=EARLIER)
        e = moved([old], [log(10, 7)])
        self.assertEqual(
            e[(10, 7)].args(), (10, 7, "Tharn", "taken", EARLIER, None, "")
        )

    def test_a_completed_quest_back_in_the_log_stays_completed(self):
        self.assertEqual(moved([ledger(10, 7, "completed")], [log(10, 7)]), {})

    def test_a_renamed_quester_keeps_its_rows_under_the_new_name(self):
        old = ledger(10, 7, "taken", name="Tharnn")
        self.assertEqual(moved([old], [log(10, 7)])[(10, 7)].character_name, "Tharn")

    def test_characters_that_are_not_questers_are_ignored(self):
        self.assertEqual(moved((), [log(10, 99)], [rewarded(11, 99)]), {})

    def test_a_ledger_row_for_a_character_gone_from_the_realm_is_left(self):
        # Its guid is not among the questers, so no name is looked up for it.
        self.assertEqual(moved([ledger(10, 7, "taken") | {"guid": 99}]), {})


class TheStatusOfAQuest(unittest.TestCase):
    def test_the_best_news_wins(self):
        self.assertEqual(ql.quest_status([]), "not_reached")
        self.assertEqual(ql.quest_status(["abandoned"]), "abandoned")
        self.assertEqual(ql.quest_status(["abandoned", "taken"]), "taken")
        self.assertEqual(ql.quest_status(["taken", "broken"]), "broken")
        self.assertEqual(ql.quest_status(["broken", "completed"]), "completed")


class TheVerdictProtocol(unittest.TestCase):
    """#3767: every stored reason classifies into one BrokenKind, and every
    kind formats back into the prose it classifies from."""

    # One detail per kind, empty where the kind takes none: every kind has a
    # round-trip case.
    DETAILS = {
        ql.BrokenKind.STALLED: "",
        ql.BrokenKind.STALLED_UNSOURCED: "",
        ql.BrokenKind.STALLED_UNSOURCED_ITEM: 841,
        ql.BrokenKind.STALLED_INSTANCE_CHEST: "",
        ql.BrokenKind.STALLED_GROUP_ONLY: "",
        ql.BrokenKind.STALLED_BLOCKED_ROUTE: "no transport",
        ql.BrokenKind.FAILED: "",
        ql.BrokenKind.FAILED_EXPLAINED: "its objective creature 435 has no spawn",
        ql.BrokenKind.NO_OBJECTIVES: "",
        ql.BrokenKind.SCRIPTED_EVENT: "",
        ql.BrokenKind.AREA_TRIGGER: "",
        ql.BrokenKind.REP_GATE: "",
        ql.BrokenKind.GIVER_MISSING: "",
        ql.BrokenKind.ENDER_MISSING: "",
        ql.BrokenKind.OBJECT_ENDER_MISSING: "",
        ql.BrokenKind.NO_TURN_IN_NAMED: "",
        ql.BrokenKind.SOURCE_MISSING: "",
        ql.BrokenKind.UNSOURCED_ITEM: 4457,
        ql.BrokenKind.UNSUPPORTED: "questers cannot fish",
        ql.BrokenKind.REFUSED_TAKE: "not eligible",
        ql.BrokenKind.REFUSED_TAKE_NO_GIVER: "",
        ql.BrokenKind.REFUSED_TAKE_IN_LOG: "",
        ql.BrokenKind.REFUSED_TURN_IN: "quest is not complete",
        ql.BrokenKind.REFUSED_TURN_IN_REWARD: "",
        ql.BrokenKind.CANNOT_TURN_IN: "no taker of that quest",
        ql.BrokenKind.CANNOT_TURN_IN_REWARD: "",
        ql.BrokenKind.ABANDONED: "",
    }

    # The prose rows written before the protocol, copied by hand from the
    # modules that wrote them: a row already in the ledger holds exactly these
    # strings, and each must keep classifying.
    LEGACY = {
        ql.BrokenKind.STALLED: "its objectives did not move for 2 hours of play",
        ql.BrokenKind.STALLED_UNSOURCED: (
            "its objectives did not move for 2 hours of play, no huntable "
            "source supplies what it asks for, and questers cannot buy items "
            "from vendors"
        ),
        ql.BrokenKind.STALLED_UNSOURCED_ITEM: (
            "its objectives did not move for 2 hours of play, requires item 841, "
            "which no creature drops, no chest holds and no quest hands over; "
            "questers cannot buy items from vendors"
        ),
        ql.BrokenKind.STALLED_INSTANCE_CHEST: (
            "its objectives did not move for 2 hours of play; its required-item "
            "chests are only in instance maps outside questers' routes"
        ),
        ql.BrokenKind.STALLED_GROUP_ONLY: (
            "its objectives did not move for 2 hours of play; an objective "
            "creature is elite or rare at every spawn, so it is a group's quest "
            "and a lone quester cannot finish it"
        ),
        ql.BrokenKind.STALLED_BLOCKED_ROUTE: (
            "its objectives did not move for 2 hours of play; objective route "
            "is blocked: no transport"
        ),
        ql.BrokenKind.FAILED: "the quest failed in the log",
        ql.BrokenKind.FAILED_EXPLAINED: (
            "the quest failed in the log; the world rows define no required "
            "creature, item, or object objective a quester can work"
        ),
        ql.BrokenKind.NO_OBJECTIVES: (
            "the world rows define no required creature, item, or object "
            "objective a quester can work"
        ),
        ql.BrokenKind.SCRIPTED_EVENT: (
            "the quest completes only by a scripted event no lone quester drives"
        ),
        ql.BrokenKind.AREA_TRIGGER: (
            "requires area-trigger credit that the lone-quester planner cannot earn"
        ),
        ql.BrokenKind.REP_GATE: (
            "a completion faction gate the quester does not meet; "
            "the quest is not objective-free, it is reputation-gated"
        ),
        ql.BrokenKind.GIVER_MISSING: "the quest giver is not in the world",
        ql.BrokenKind.ENDER_MISSING: "the turn-in NPC is not in the world",
        ql.BrokenKind.OBJECT_ENDER_MISSING: "the turn-in object is not in the world",
        ql.BrokenKind.NO_TURN_IN_NAMED: (
            "the quest names no creature or object to take it in"
        ),
        ql.BrokenKind.SOURCE_MISSING: (
            "an objective's creature or item is never found in the world"
        ),
        ql.BrokenKind.UNSOURCED_ITEM: (
            "requires item 4457, which no creature drops, no chest holds and no "
            "quest hands over; questers cannot buy items from vendors"
        ),
        ql.BrokenKind.UNSUPPORTED: (
            "Selling Fish (quest 127) requires fishing; questers cannot fish"
        ),
        ql.BrokenKind.REFUSED_TAKE: "the quest giver would not give it: not eligible",
        ql.BrokenKind.REFUSED_TAKE_NO_GIVER: (
            "the quest giver would not give it: no giver of that quest in reach"
        ),
        ql.BrokenKind.REFUSED_TAKE_IN_LOG: (
            "the quest giver would not give it: already in the quest log"
        ),
        ql.BrokenKind.REFUSED_TURN_IN: (
            "the turn-in NPC would not take it: quest is not complete"
        ),
        ql.BrokenKind.REFUSED_TURN_IN_REWARD: (
            "the turn-in NPC would not take it: the core will not reward it now"
        ),
        ql.BrokenKind.CANNOT_TURN_IN: (
            "the world says no hand-in of it can go through: no taker of that quest"
        ),
        ql.BrokenKind.CANNOT_TURN_IN_REWARD: (
            "the world says no hand-in of it can go through: the core will not "
            "reward it now"
        ),
        ql.BrokenKind.ABANDONED: (
            "it left the quest log without a reward, and no quester recorded it broken"
        ),
    }

    def test_every_kind_has_a_case(self):
        self.assertEqual(set(self.DETAILS), set(ql.BrokenKind))
        self.assertEqual(set(self.LEGACY), set(ql.BrokenKind))

    def test_each_kind_formats_and_classifies_back(self):
        for kind, detail in self.DETAILS.items():
            with self.subTest(kind=kind):
                reason = ql.format_reason(kind, detail)
                self.assertIs(ql.classify_reason(reason), kind)

    def test_legacy_prose_classifies(self):
        for kind, reason in self.LEGACY.items():
            with self.subTest(reason=reason):
                self.assertIs(ql.classify_reason(reason), kind)

    def test_a_kind_that_needs_a_detail_refuses_without_one(self):
        with self.assertRaises(ValueError):
            ql.format_reason(ql.BrokenKind.STALLED_UNSOURCED_ITEM)


class TheVerdictPredicates(unittest.TestCase):
    def test_every_stall_form_is_quester_bound_and_retryable(self):
        for kind in sorted(ql.STALL_KINDS):
            reason = ql.format_reason(kind, 841)
            with self.subTest(kind=kind):
                self.assertTrue(ql.is_quester_bound(reason))
                self.assertTrue(ql.is_retryable_in_pass(reason))

    def test_a_take_refusal_is_retryable_and_a_hand_in_cannot_is_not(self):
        take = ql.format_reason(ql.BrokenKind.REFUSED_TAKE, "not eligible")
        cannot = ql.format_reason(ql.BrokenKind.CANNOT_TURN_IN, "no taker")
        self.assertTrue(ql.is_take_refusal(take))
        self.assertTrue(ql.is_retryable_in_pass(take))
        self.assertFalse(ql.is_take_refusal(cannot))
        self.assertFalse(ql.is_retryable_in_pass(cannot))

    def test_a_failure_retries_but_a_missing_giver_is_durable(self):
        failed = ql.format_reason(ql.BrokenKind.FAILED)
        giver = ql.format_reason(ql.BrokenKind.GIVER_MISSING)
        self.assertTrue(ql.is_failed(failed))
        self.assertTrue(ql.is_retryable_in_pass(failed))
        self.assertFalse(ql.is_quester_bound(giver))
        self.assertFalse(ql.is_retryable_in_pass(giver))


class TheQuesters(unittest.TestCase):
    def test_the_ledger_follows_the_approved_questers(self):
        # Twenty, ten per guild, read from raidteams so the second ten are
        # tracked like the first.
        names = ql.quester_names()
        self.assertEqual(len(names), 20)
        self.assertEqual(len(set(names)), 20)
        self.assertEqual({len(v) for v in ql.QUESTERS.values()}, {10})
        self.assertEqual(ql.guild_of("Saevor"), "Bonkers")
        self.assertEqual(ql.guild_of("Kellan"), "Cave")
        self.assertEqual(ql.guild_of("Tharn"), "Cave")
        self.assertEqual(ql.guild_of("Zinja"), "Bonkers")
        self.assertEqual(ql.guild_of("Grug"), "")


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    bridge = fresh_import("bridge", discord=stub, pymysql=PYMYSQL)
    return bridge


class _Cursor:
    """Answers the ledger pass's reads in order and records every write."""

    def __init__(self, answers, written):
        self.answers = answers
        self.written = written
        self.last = None

    def execute(self, sql, args=()):
        self.last = sql

    def fetchall(self):
        for key, rows in self.answers.items():
            if self.last.startswith(key):
                return rows
        raise AssertionError("no answer for " + self.last)

    def fetchone(self):
        return self.fetchall()[0]

    def executemany(self, sql, rows):
        self.written.append((sql, list(rows)))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Conn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TheBridgePass(unittest.TestCase):
    def setUp(self):
        self.bridge = _import_bridge()

    def run_pass(self, answers):
        written = []
        answers.setdefault("SELECT COUNT(*) AS n", [{"n": 1}])
        cursor = _Cursor(answers, written)
        with mock.patch.object(self.bridge, "_connect", lambda: _Conn(cursor)):
            count = self.bridge._record_quests()
        return count, written

    def test_writes_taken_completed_and_broken_off_the_questers_status(self):
        answers = {
            "SELECT guid, name": [{"guid": 7, "name": "Tharn"}],
            "SELECT quest, guid, character_name": [ledger(12, 7, "taken")],
            "SELECT guid, quest, status": [log(10, 7), log(11, 7, status=5)],
            "SELECT guid, quest FROM character_queststatus_rewarded": [rewarded(12, 7)],
            "SELECT NOW()": [{"now": NOW}],
        }
        count, written = self.run_pass(answers)
        self.assertEqual(count, 3)
        ((sql, rows),) = written
        self.assertEqual(sql, ql.WRITE_SQL)
        self.assertEqual(
            rows,
            [
                (10, 7, "Tharn", "taken", NOW, None, ""),
                (11, 7, "Tharn", "broken", NOW, NOW, ql.FAILED_REASON),
                (12, 7, "Tharn", "completed", EARLIER, NOW, ""),
            ],
        )

    def test_no_quester_on_the_realm_writes_nothing(self):
        count, written = self.run_pass({"SELECT guid, name": []})
        self.assertEqual((count, written), (0, []))

    @unittest.skipUnless(REAL_ERR, NO_PYMYSQL)
    def test_a_table_missing_at_start_up_is_created_by_the_next_pass(self):
        # The driver's own exceptions, not a hierarchy built here to agree
        # with the handler (#957): a missing table raised through PyMySQL's
        # errno map, and the connect failure its socket path raises.
        err = REAL_ERR
        missing = b"\xff" + struct.pack("<H", 1146) + b"#42S02Table missing"
        with self.assertRaises(err.MySQLError) as raised:
            err.raise_mysql_exception(missing)
        failures = (raised.exception, err.OperationalError(2003, "Can't connect"))
        self.assertIs(type(failures[0]), err.ProgrammingError)
        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                self.bridge._quest_ledger_ready = False

                def broken(failure=failure):
                    raise failure

                with (
                    mock.patch.object(self.bridge, "_connect", broken),
                    mock.patch.object(self.bridge.pymysql, "err", err, create=True),
                    self.assertLogs(self.bridge.log, "ERROR"),
                ):
                    self.bridge._ensure_quest_ledger_store()
                self.assertFalse(self.bridge._quest_ledger_ready)
                executed = []
                cursor = _Cursor(
                    {"SELECT guid, name": [], "SELECT COUNT(*) AS n": [{"n": 1}]}, []
                )
                cursor.execute = lambda sql, args=(), cursor=cursor, executed=executed: (
                    executed.append(sql),
                    setattr(cursor, "last", sql),
                )
                with mock.patch.object(
                    self.bridge, "_connect", lambda cursor=cursor: _Conn(cursor)
                ):
                    self.bridge._record_quests()
                self.assertEqual(executed[0], ql.TABLE_SQL)
                self.assertTrue(self.bridge._quest_ledger_ready)

    def test_a_pass_that_cannot_create_the_table_fails_loudly(self):
        class Refuses(_Cursor):
            def execute(self, sql, args=()):
                raise RuntimeError("no table")

        cursor = Refuses({}, [])
        with mock.patch.object(self.bridge, "_connect", lambda: _Conn(cursor)):
            with self.assertRaises(RuntimeError):
                self.bridge._record_quests()

    def test_the_table_is_ensured_and_the_pass_runs(self):
        src = source_utils.function_source(self.bridge.Bridge._ensure_stores)
        self.assertIn("_ensure_quest_ledger_store", src)
        self.assertIn("_quest_ledger_loop", [p.name for p in self.bridge.PASSES])


if __name__ == "__main__":
    unittest.main()
