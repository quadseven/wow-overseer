"""The bounded Cave craft window (#2369): the pure planner in craft_rhythm,
the switch, the memo round-trip and page, and the bridge seams that honour an
open window - `_drive_dungeon` withheld before its town branch, the admission
shadow agreeing, and the queue handing its job back.

The planner tests are the acceptance box written first: one bounded window,
ending itself at the maximum length, with the cool-down after it. The seam
tests exec the real bridge functions the way the campaign and town-errand
suites do, because a pure decision no live control flow reaches is the
failure this repository has shipped before.
"""

import ast
import json
import pathlib
import sys
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bag_pressure  # noqa: E402
import campaignqueue as cq  # noqa: E402
import craft_rhythm as cr  # noqa: E402

FAMILY = "Grug"
CRAFTER = cr.CRAFT_WINDOW_SCHEDULE[FAMILY]
NOW = 1_000_000.0
HOME = cr.CraftWindowFacts(roster=frozenset({"Grug", "Og", "Ugga"}))

BRIDGE = pathlib.Path(__file__).resolve().parents[1] / "bridge.py"


def fresh():
    return cr.CraftWindow(FAMILY, CRAFTER)


def opened():
    return cr.plan_craft_window(fresh(), HOME, NOW).state


def _bridge_function(name):
    for node in ast.walk(ast.parse(BRIDGE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError("%s not found in bridge.py" % name)


class ThePlanner(unittest.TestCase):
    def test_a_family_never_run_opens_one_bounded_window(self):
        got = cr.plan_craft_window(fresh(), HOME, NOW)
        self.assertTrue(cr.craft_window_is_open(got.state, NOW))
        self.assertEqual(NOW + cr.CRAFT_WINDOW_MAX_SECONDS, got.state.ends)
        self.assertEqual(
            {
                "family": FAMILY,
                "phase": "craft",
                "start": NOW,
                "end": NOW + cr.CRAFT_WINDOW_MAX_SECONDS,
                "reason": cr.CRAFT_WINDOW_REASON_OPENED,
            },
            got.row,
        )

    def test_the_window_ends_itself_at_the_maximum_length(self):
        standing = opened()
        mid = cr.plan_craft_window(
            standing,
            HOME,
            NOW + cr.CRAFT_WINDOW_MAX_SECONDS - 1,
        )
        self.assertIsNone(mid.row)
        self.assertTrue(cr.craft_window_is_open(mid.state, NOW + 1))
        end = NOW + cr.CRAFT_WINDOW_MAX_SECONDS
        done = cr.plan_craft_window(standing, HOME, end + 500)
        # A late tick records the scheduled end, not the tick stretched past it.
        self.assertEqual(cr.CRAFT_WINDOW_REASON_LENGTH, done.row["reason"])
        self.assertEqual(end, done.row["end"])
        self.assertEqual(end, done.state.last_end)
        self.assertFalse(cr.craft_window_is_open(done.state, end + 500))

    def test_a_stale_state_is_closed_by_the_clock_alone(self):
        standing = opened()
        self.assertFalse(cr.craft_window_is_open(standing, standing.ends))
        self.assertFalse(cr.craft_window_is_open(standing, NOW - 1))

    def test_the_cooldown_holds_the_next_window(self):
        standing = opened()
        end = NOW + cr.CRAFT_WINDOW_MAX_SECONDS
        closed = cr.plan_craft_window(standing, HOME, end).state
        self.assertIsNone(
            cr.plan_craft_window(
                closed,
                HOME,
                end + cr.CRAFT_WINDOW_COOLDOWN_SECONDS - 1,
            ).row,
        )
        again = cr.plan_craft_window(
            closed,
            HOME,
            end + cr.CRAFT_WINDOW_COOLDOWN_SECONDS,
        )
        self.assertTrue(
            cr.craft_window_is_open(
                again.state,
                end + cr.CRAFT_WINDOW_COOLDOWN_SECONDS,
            )
        )

    def test_no_window_opens_while_a_run_armed_job_or_errand_is_under_way(self):
        for facts in (
            cr.CraftWindowFacts(roster=HOME.roster, in_run=True),
            cr.CraftWindowFacts(roster=HOME.roster, armed=True),
            cr.CraftWindowFacts(roster=HOME.roster, town_active=True),
        ):
            with self.subTest(facts=facts):
                self.assertIsNone(cr.plan_craft_window(fresh(), facts, NOW).row)

    def test_no_window_opens_for_a_crafter_off_the_roster(self):
        away = cr.CraftWindowFacts(roster=frozenset({"Og"}))
        self.assertIsNone(cr.plan_craft_window(fresh(), away, NOW).row)

    def test_no_window_moves_with_the_switch_off(self):
        self.assertIsNone(cr.plan_craft_window(fresh(), HOME, NOW, enabled=False).row)
        standing = opened()
        still = cr.plan_craft_window(
            standing,
            HOME,
            NOW + cr.CRAFT_WINDOW_MAX_SECONDS,
            enabled=False,
        )
        self.assertEqual(standing, still.state)
        self.assertIsNone(still.row)

    def test_a_crafter_who_leaves_the_roster_ends_the_window_early(self):
        standing = opened()
        got = cr.plan_craft_window(
            standing,
            cr.CraftWindowFacts(roster=frozenset({"Og"})),
            NOW + 60,
        )
        self.assertEqual(cr.CRAFT_WINDOW_REASON_GONE, got.row["reason"])
        self.assertEqual(NOW + 60, got.row["end"])
        self.assertFalse(cr.craft_window_is_open(got.state, NOW + 60))

    def test_gone_and_over_together_records_the_scheduled_expiry(self):
        # The crafter's absence first seen after the deadline cannot say when
        # it began, so the row records the expiry that was scheduled.
        standing = opened()
        end = NOW + cr.CRAFT_WINDOW_MAX_SECONDS
        got = cr.plan_craft_window(
            standing,
            cr.CraftWindowFacts(roster=frozenset()),
            end + 60,
        )
        self.assertEqual(cr.CRAFT_WINDOW_REASON_LENGTH, got.row["reason"])
        self.assertEqual(end, got.row["end"])

    def test_an_incomplete_window_closes_quietly_without_a_row(self):
        # A start with no end never stood as a window (is_open needs both),
        # so closing it invents neither an end time nor a reason.
        broken = cr.CraftWindow(FAMILY, CRAFTER, started=NOW, ends=None)
        self.assertFalse(cr.craft_window_is_open(broken, NOW))
        got = cr.plan_craft_window(broken, HOME, NOW + 60)
        self.assertIsNone(got.row)
        self.assertIsNone(got.state.started)
        self.assertIsNone(got.state.ends)
        self.assertEqual((), got.state.log)

    def test_the_log_is_bounded(self):
        state, now = fresh(), NOW
        for _ in range(cr.CRAFT_WINDOW_LOG_KEEP * 2):
            state = cr.plan_craft_window(state, HOME, now).state
            now += cr.CRAFT_WINDOW_MAX_SECONDS
            state = cr.plan_craft_window(state, HOME, now).state
            now += cr.CRAFT_WINDOW_COOLDOWN_SECONDS
        self.assertEqual(cr.CRAFT_WINDOW_LOG_KEEP, len(state.log))


BEFORE = {"mining": 43, "blacksmithing": 24}


def with_points(points):
    return cr.CraftWindowFacts(roster=HOME.roster, points=points)


class ThePointsProof(unittest.TestCase):
    """Box 4 of #2369: the log row of a window carries the crafter's Mining
    and Blacksmithing points before and after it, and names a window with no
    gain as a failure with its time range."""

    def _close(self, before, after, at=None):
        standing = cr.plan_craft_window(fresh(), with_points(before), NOW).state
        end = NOW + cr.CRAFT_WINDOW_MAX_SECONDS
        return cr.plan_craft_window(
            standing, with_points(after), end if at is None else at
        )

    def test_the_open_row_keeps_its_five_keys_and_the_state_keeps_the_baseline(self):
        got = cr.plan_craft_window(fresh(), with_points(BEFORE), NOW)
        self.assertEqual({"family", "phase", "start", "end", "reason"}, set(got.row))
        self.assertEqual(BEFORE, got.state.points_start)

    def test_a_window_that_gains_points_closes_with_a_gain_verdict(self):
        after = {"mining": 47, "blacksmithing": 25}
        row = self._close(BEFORE, after).row
        self.assertEqual(BEFORE, row["points_before"])
        self.assertEqual(after, row["points_after"])
        self.assertEqual(5, row["gain"])
        self.assertEqual(cr.CRAFT_WINDOW_VERDICT_GAIN, row["verdict"])
        self.assertEqual(NOW, row["start"])
        self.assertEqual(NOW + cr.CRAFT_WINDOW_MAX_SECONDS, row["end"])

    def test_a_window_with_no_gain_is_named_a_failure_with_its_time_range(self):
        row = self._close(BEFORE, dict(BEFORE)).row
        self.assertEqual(0, row["gain"])
        self.assertEqual(cr.CRAFT_WINDOW_VERDICT_NO_GAIN, row["verdict"])
        self.assertEqual(NOW, row["start"])
        self.assertEqual(NOW + cr.CRAFT_WINDOW_MAX_SECONDS, row["end"])

    def test_a_missing_read_on_either_side_is_unread_never_a_gain(self):
        for before, after in (
            (None, BEFORE),
            (BEFORE, None),
            (None, None),
            ({"mining": 43}, BEFORE),
            (BEFORE, {"mining": 50}),
        ):
            with self.subTest(before=before, after=after):
                row = self._close(before, after).row
                self.assertEqual(cr.CRAFT_WINDOW_VERDICT_UNREAD, row["verdict"])
                self.assertIsNone(row["gain"])

    def test_an_early_exit_and_a_late_tick_both_carry_the_points(self):
        after = {"mining": 44, "blacksmithing": 24}
        standing = cr.plan_craft_window(fresh(), with_points(BEFORE), NOW).state
        gone = cr.plan_craft_window(
            standing, cr.CraftWindowFacts(roster=frozenset(), points=after), NOW + 60
        ).row
        self.assertEqual(cr.CRAFT_WINDOW_REASON_GONE, gone["reason"])
        self.assertEqual(1, gone["gain"])
        late = self._close(BEFORE, after, NOW + cr.CRAFT_WINDOW_MAX_SECONDS + 500).row
        self.assertEqual(NOW + cr.CRAFT_WINDOW_MAX_SECONDS, late["end"])
        self.assertEqual(1, late["gain"])

    def test_a_skill_that_fell_is_not_a_gain(self):
        row = self._close(BEFORE, {"mining": 40, "blacksmithing": 24}).row
        self.assertEqual(cr.CRAFT_WINDOW_VERDICT_NO_GAIN, row["verdict"])
        self.assertEqual(-3, row["gain"])

    def test_the_baseline_round_trips_the_memo_and_the_page(self):
        planned = cr.plan_craft_window(fresh(), with_points(BEFORE), NOW)
        value = json.loads(json.dumps(cr.craft_window_encode(planned.state)))
        self.assertEqual(BEFORE, cr.craft_window_decode(FAMILY, value).points_start)
        page = cr.craft_window_page(
            [{"subject": FAMILY, "value": value, "since": NOW}], NOW + 10
        )
        self.assertEqual(BEFORE, page[0]["points_start"])

    def test_an_old_memo_without_points_still_decodes_and_closes_unread(self):
        old = {
            "crafter": CRAFTER,
            "started": NOW,
            "ends": NOW + 60,
            "last_end": None,
            "log": [],
        }
        state = cr.craft_window_decode(FAMILY, old)
        self.assertIsNone(state.points_start)
        row = cr.plan_craft_window(state, with_points(BEFORE), NOW + 61).row
        self.assertEqual(cr.CRAFT_WINDOW_VERDICT_UNREAD, row["verdict"])

    def test_junk_points_in_a_memo_decode_to_none(self):
        for junk in ("x", [1], {"mining": "a", "blacksmithing": 1}, {"mining": True}):
            with self.subTest(junk=junk):
                value = {"started": NOW, "ends": NOW + 60, "points_start": junk}
                self.assertIsNone(cr.craft_window_decode(FAMILY, value).points_start)


class TheSwitch(unittest.TestCase):
    def test_off_unless_explicitly_on(self):
        self.assertFalse(cr.craft_window_enabled({}))
        self.assertFalse(cr.craft_window_enabled({"CRAFT_PHASE": ""}))
        self.assertFalse(cr.craft_window_enabled({"CRAFT_PHASE": "off"}))
        self.assertFalse(cr.craft_window_enabled({"CRAFT_PHASE": "maybe"}))
        self.assertTrue(cr.craft_window_enabled({"CRAFT_PHASE": "on"}))
        self.assertTrue(cr.craft_window_enabled({"CRAFT_PHASE": "1"}))


class TheSkipPredicate(unittest.TestCase):
    def test_protected_names_only_inside_an_open_window(self):
        standing = opened()
        self.assertEqual({"Grug"}, cr.craft_window_protected([standing], NOW + 5))
        self.assertEqual(
            frozenset(),
            cr.craft_window_protected([standing], standing.ends),
        )
        self.assertEqual(frozenset(), cr.craft_window_protected([fresh()], NOW))

    def test_barred_when_the_family_holds_the_crafter(self):
        self.assertTrue(cr.craft_window_barred({"Grug"}, ["Og", "Grug"]))
        self.assertFalse(cr.craft_window_barred({"Grug"}, ["Og", "Zug"]))
        self.assertFalse(cr.craft_window_barred(set(), ["Grug"]))


class TheMemoAndThePage(unittest.TestCase):
    def test_the_memo_round_trips_and_pages_the_phase_and_log(self):
        planned = cr.plan_craft_window(fresh(), HOME, NOW)
        rows = [
            {
                "subject": FAMILY,
                "value": json.dumps(cr.craft_window_encode(planned.state)),
                "since": NOW,
            },
        ]
        got = cr.craft_window_page(rows, NOW + 10)
        self.assertEqual(1, len(got))
        self.assertEqual("craft", got[0]["phase"])
        self.assertEqual(NOW, got[0]["since"])
        self.assertEqual(planned.state.ends, got[0]["ends"])
        self.assertEqual(planned.row, got[0]["log"][-1])
        later = cr.craft_window_page(rows, planned.state.ends + 1)
        self.assertEqual("idle", later[0]["phase"])
        self.assertIsNone(later[0]["ends"])
        self.assertEqual(1, len(later[0]["log"]))

    def test_unreadable_and_other_family_rows_are_skipped(self):
        rows = [
            {"subject": FAMILY, "value": "{nope", "since": NOW},
            {"subject": "Zug", "value": "{}", "since": NOW},
        ]
        self.assertEqual([], cr.craft_window_page(rows, NOW))

    def test_unreadable_values_decode_to_an_idle_fresh_state(self):
        for value in (None, "x", 3, []):
            with self.subTest(value=value):
                state = cr.craft_window_decode(FAMILY, value)
                self.assertFalse(cr.craft_window_is_open(state, NOW))


class _Cursor:
    rowcount = 1

    def execute(self, *args):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Conn:
    def cursor(self):
        return _Cursor()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _withheld(reasons, reason):
    if reasons is not None:
        reasons.append(reason)
    return 0, 0


class TheDungeonSeam(unittest.TestCase):
    """`_drive_dungeon` exec'd the way the campaign suite loads it: the real
    function, with its gates looked up around it."""

    def drive(self, window_open):
        said = []
        seen = []

        def settle(gate):
            seen.append(gate)

        def withhold(names, keyword):
            if window_open:
                return "the family's crafter is in its craft window"
            return None

        def hand_to_town(*args):
            said.append("hand_to_town")

        ns = {
            "jobs": types.SimpleNamespace(dungeon_job=lambda k: "dungeon:rfc"),
            "log": types.SimpleNamespace(
                info=lambda *a, **k: None,
                warning=lambda *a, **k: None,
            ),
            "_withheld": _withheld,
            "_admission_shadow": lambda keyword, mode, names: settle,
            "_craft_window_withholds": withhold,
            "_hand_to_town": hand_to_town,
            "_keep_in_town": lambda names: said.append("keep_in_town"),
            "_fetch_free_slots": lambda names: {"Grug": 30, "Og": 30},
            "_insert_family_jobs": lambda names, mode, source: len(names),
            "_town_first": lambda mode, names, free: "",
            "_connect": _Conn,
            "bag_pressure": bag_pressure,
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=Exception),
            ),
        }
        module = ast.Module(
            body=[
                _bridge_function("_campaign_bags"),
                _bridge_function("_drive_dungeon"),
            ],
            type_ignores=[],
        )
        exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102
        withheld = []
        got = ns["_drive_dungeon"]("rfc", 1, ["Grug", "Og"], withheld=withheld)
        return got, withheld, seen, said

    def test_an_open_window_withholds_before_any_town_write(self):
        got, withheld, seen, said = self.drive(window_open=True)
        self.assertEqual((0, 0), got)
        self.assertIn("craft window", withheld[0])
        self.assertEqual(["craft-window"], seen)
        # No gear/town branch ran: neither handoff was written.
        self.assertEqual([], said)

    def test_a_closed_window_lets_the_drive_through(self):
        got, withheld, seen, said = self.drive(window_open=False)
        self.assertEqual((2, 2), got)
        self.assertEqual([], withheld)
        self.assertEqual([None], seen)


class TheAdmissionShadow(unittest.TestCase):
    def facts(self, window_open):
        ns = {
            "campaignqueue": cq,
            "_fetch_gearup_facts": lambda names: {},
            "_town_errand_active": lambda names: False,
            "_mail_gear_holders": lambda names: {},
            "_GEAR_HOLD_SINCE": {},
            "_fetch_free_slots": lambda names: {},
            "_BAG_HOLD": {},
            "_jobs_of": lambda names: {},
            "_TOWN_FIRST_SINCE": {},
            "_queue_stall_floor": lambda names: 0.0,
            "_craft_window_open_for": lambda names: window_open,
        }
        module = ast.Module(
            body=[_bridge_function("_admission_facts")],
            type_ignores=[],
        )
        exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102
        return ns["_admission_facts"](["Grug", "Og"], "dungeon:rfc")

    def test_the_shadow_reads_the_same_window_the_drive_stops_at(self):
        self.assertTrue(self.facts(window_open=True).craft_window)
        self.assertFalse(self.facts(window_open=False).craft_window)


class TheQueueAndTravelRelease(unittest.TestCase):
    """Source contracts, as elsewhere in this suite: the release must sit
    where the pending row is read (queue) and where staging is claimed
    (travel), or the protected crafter still does nothing all window."""

    @classmethod
    def setUpClass(cls):
        cls.source = BRIDGE.read_text(encoding="utf-8", errors="replace")

    def segment(self, start, end):
        return self.source[self.source.index(start) : self.source.index(end)]

    def test_the_queue_hands_its_job_back_during_the_window(self):
        body = self.segment("def _queue_owns_job(", "def _pace_reads(")
        self.assertIn("_craft_window_family_open", body)
        self.assertLess(
            body.index("_craft_window_family_open"),
            body.index("pending_by_family"),
        )

    def test_staging_releases_its_claim_during_the_window(self):
        body = self.segment(
            "async def _staging_campaign(",
            "async def _hand_back_for_campaign(",
        )
        self.assertIn("_craft_window_open_for", body)

    def test_the_tick_is_the_loops_not_a_readers(self):
        loop = self.segment(
            "async def _craft_rhythm_loop(",
            "async def _family_rhythm_moves(",
        )
        self.assertIn("_craft_window_tick", loop)
        for reader in ("def _drive_dungeon(", "async def _town_errand_once("):
            with self.subTest(reader=reader):
                start = self.source.index(reader)
                body = self.source[start : start + 4000]
                self.assertNotIn("_craft_window_tick", body)


class _SkillErr(Exception):
    pass


class _TickCursor:
    """Answers the tick's reads by SQL text: the skills read, the live-run
    leaders, and nothing else."""

    def __init__(self, db):
        self.db = db
        self.rows = []

    def execute(self, sql, args=None):
        if "character_skills" in sql:
            if self.db["skills_fail"]:
                raise _SkillErr("skills read failed")
            self.rows = [
                {"skill": skill, "value": value}
                for skill, value in self.db["skills"].items()
            ]
        else:
            self.rows = []

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _TickConn:
    def __init__(self, db):
        self.db = db

    def cursor(self):
        return _TickCursor(self.db)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TheTickSeam(unittest.TestCase):
    """The real `_craft_window_points` and `_craft_window_tick`, exec'd with a
    fake store: one tick opens the window and keeps the baseline in the memo,
    a later tick closes it with the gain, and a failed skill read moves
    nothing but the verdict."""

    def setUp(self):
        self.db = {
            "skills": {186: 43, 164: 24},
            "skills_fail": False,
            "memo": None,
            "writes": [],
        }
        db = self.db

        def memo_upsert(kind, subject, value, since, expires):
            db["memo"] = value
            db["writes"].append((kind, subject, value))

        ns = {
            "craft_rhythm": cr,
            "log": types.SimpleNamespace(
                info=lambda *a, **k: None,
                warning=lambda *a, **k: None,
                exception=lambda *a, **k: None,
            ),
            "_connect": lambda: _TickConn(db),
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=_SkillErr),
            ),
            "_craft_window_memos": lambda: {FAMILY: db["memo"]} if db["memo"] else {},
            "_fetch_queue_roster": lambda: [
                {"name": n, "family": FAMILY} for n in ("Grug", "Og", "Ugga")
            ],
            "_LIVE_RUN_LEADERS_SQL": "SELECT leader_name FROM runs",
            "_guild_run_members_out": lambda: set(),
            "_jobs_of": lambda names: {},
            "_town_errand_active": lambda names: False,
            "_memo_upsert": memo_upsert,
            "CRAFT_WINDOW_MEMO_KIND": cr.CRAFT_WINDOW_MEMO_KIND,
        }
        for name in ("_craft_window_points", "_craft_window_tick"):
            module = ast.Module(body=[_bridge_function(name)], type_ignores=[])
            exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102
        self.ns = ns
        self._env = dict(cr.os.environ)
        cr.os.environ[cr.CRAFT_WINDOW_ENV] = "on"
        self.addCleanup(self._restore)

    def _restore(self):
        cr.os.environ.clear()
        cr.os.environ.update(self._env)

    def test_the_points_read_names_both_skills_and_the_crafter(self):
        self.assertEqual(
            {"mining": 43, "blacksmithing": 24},
            self.ns["_craft_window_points"]("Grug"),
        )
        self.db["skills"].pop(164)
        self.assertIsNone(self.ns["_craft_window_points"]("Grug"))
        self.db["skills_fail"] = True
        self.assertIsNone(self.ns["_craft_window_points"]("Grug"))

    def test_open_then_close_logs_the_gain_from_the_two_reads(self):
        tick = self.ns["_craft_window_tick"]
        tick(NOW)
        self.assertEqual(
            {"mining": 43, "blacksmithing": 24}, self.db["memo"]["points_start"]
        )
        self.db["skills"] = {186: 46, 164: 25}
        end = NOW + cr.CRAFT_WINDOW_MAX_SECONDS
        tick(end + 30)
        row = self.db["memo"]["log"][-1]
        self.assertEqual(4, row["gain"])
        self.assertEqual("gain", row["verdict"])
        self.assertEqual((NOW, end), (row["start"], row["end"]))
        self.assertEqual(2, len(self.db["writes"]))

    def test_a_window_with_no_gain_is_logged_as_the_failure(self):
        tick = self.ns["_craft_window_tick"]
        tick(NOW)
        tick(NOW + cr.CRAFT_WINDOW_MAX_SECONDS)
        row = self.db["memo"]["log"][-1]
        self.assertEqual("no gain", row["verdict"])

    def test_a_failed_skill_read_still_moves_the_window_and_says_unread(self):
        tick = self.ns["_craft_window_tick"]
        self.db["skills_fail"] = True
        tick(NOW)
        self.assertIsNone(self.db["memo"]["points_start"])
        self.assertEqual(1, len(self.db["writes"]))
        self.db["skills_fail"] = False
        tick(NOW + cr.CRAFT_WINDOW_MAX_SECONDS)
        row = self.db["memo"]["log"][-1]
        self.assertEqual("unread", row["verdict"])
        self.assertIsNone(row["gain"])

    def test_the_switch_off_reads_and_writes_nothing(self):
        cr.os.environ[cr.CRAFT_WINDOW_ENV] = "off"
        self.assertEqual([], self.ns["_craft_window_tick"](NOW))
        self.assertEqual([], self.db["writes"])


if __name__ == "__main__":
    unittest.main()
