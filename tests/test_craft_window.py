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
        module = ast.Module(body=[_bridge_function("_drive_dungeon")], type_ignores=[])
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


if __name__ == "__main__":
    unittest.main()
