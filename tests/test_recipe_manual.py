"""Buying the Smoked Bear Meat recipe manual, which no errand writes yet.

infra#1337. `Smoked Bear Meat` (spell 8607) is taught by a manual bought from
a vendor - Drac Roughcut 1465 (Alliance) and Andrew Hilbert 3556 (Horde) -
and nothing on the site writes the purchase errand. mod-overseer reads
`overseer_roster.buy_recipe_item` (`<item entry>:<vendor entry>`), walks the
character to that vendor, buys and uses the manual, and clears the column on
success or refusal. This module decides who buys what and writes the column.

Nothing here has been run against a live worldserver, and nothing in this file
claims it has. The bridge pass is pinned by source text, the same way
tests/test_learnaim.py pins `_reconcile_learn_aims`, and the 1054/1146 guards
are exercised against the errors themselves: 1054 is ER_BAD_FIELD_ERROR and
1146 is ER_NO_SUCH_TABLE in the MySQL server error-code reference, so the
expectation comes from the protocol, not from the code under test.
"""

import ast
import copy
import pathlib
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import recipemanual  # noqa: E402

BRIDGE = pathlib.Path(__file__).resolve().parents[1] / "bridge.py"


# Parse the bridge once; _module_node and _reconcile_ns select from this
# cached tree instead of re-parsing the full source for every lookup.
def _bridge_nodes(tree):
    nodes = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            nodes.setdefault(node.name, node)
        elif isinstance(node, ast.Assign):
            target = getattr(node.targets[0], "id", None)
            if target is not None:
                nodes.setdefault(target, node)
    return nodes


_BRIDGE_TREE = ast.parse(BRIDGE.read_text(encoding="utf-8"))
_BRIDGE_NODES = _bridge_nodes(_BRIDGE_TREE)


def row(character, **kw):
    return recipemanual.Row(character=character, **kw)


# --- the bridge side, exec'd from bridge.py against fakes -------------------


class _MySQLError(Exception):
    """Stands in for pymysql.err.MySQLError: (code, message) args. Another
    module in the same batch may have replaced pymysql in sys.modules, so
    the exec'd bridge code gets this stand-in rather than whatever it
    would import."""


_PYMYSQL = types.SimpleNamespace(err=types.SimpleNamespace(MySQLError=_MySQLError))


class _Log:
    def __init__(self):
        self.lines = []

    def warning(self, fmt, *args):
        self.lines.append(fmt % args if args else fmt)

    info = warning


class _Cursor:
    """Each execute consumes the next scripted outcome: an Exception raises
    it, anything else becomes that read's answer. An empty script answers
    every read with nothing."""

    def __init__(self, script=()):
        self.script = list(script)
        self.rows: tuple = ()
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, *a):
        outcome = self.script.pop(0) if self.script else None
        if isinstance(outcome, Exception):
            raise outcome
        self.rows = tuple(outcome or ())
        self.rowcount = 1

    def fetchall(self):
        return list(self.rows)


class _Conn(_Cursor):
    def __init__(self, cur):
        self.cur = cur

    def cursor(self):
        return self.cur


def _module_node(name):
    """The module-level def or assignment `name`, lifted out of bridge.py."""
    node = _BRIDGE_NODES.get(name)
    if node is None:
        raise AssertionError("bridge.py has no module-level def or assign " + name)
    # A fresh copy per caller, as a per-call parse gave, so no test shares a
    # mutable node with another.
    return copy.deepcopy(node)


def _fact_ns(scripts=()):
    """The manual helpers exec'd from bridge.py against scripted cursors.

    `scripts` is consumed one list per connection: the first connection's
    executes draw the first list's outcomes in order, the second connection
    the second list, and so on. `_MANUAL_FACT_READS` is exec'd too, so the
    whitelist the code enforces is the production one."""
    queue = [list(script) for script in scripts]
    ns = {
        "pymysql": _PYMYSQL,
        "log": _Log(),
        "recipemanual": recipemanual,
        "bonds": types.SimpleNamespace(head_of_family=lambda: "Head"),
        "_cohort_of": lambda name: None,
        "_connect": lambda: _Conn(_Cursor(script=queue.pop(0) if queue else ())),
    }
    exec(  # noqa: S102 - the subject under test is exactly this source
        compile(
            ast.Module(body=[_module_node("_MANUAL_FACT_READS")], type_ignores=[]),
            str(BRIDGE),
            "exec",
        ),
        ns,
    )
    exec(  # noqa: S102 - the subject under test is exactly this source
        compile(
            ast.Module(
                body=[
                    _module_node("_values_by_name"),
                    _module_node("_manual_world"),
                    _module_node("_manual_rows"),
                    _module_node("_recipe_manual_rows"),
                    _module_node("_run_recipe_manual_plan"),
                ],
                type_ignores=[],
            ),
            str(BRIDGE),
            "exec",
        ),
        ns,
    )
    return ns


# One roster row as the guarded read answers it, and the `characters` row and
# Cooking row that make the world answer "Grug can buy".
_ROSTER_ROWS = (
    {
        "name": "Grug",
        "lead": 1,
        "travel_npc": "",
        "learn_skill": 0,
        "unlearn_skill": 0,
        "craft_spell": 0,
        "buy_recipe_item": "",
    },
)
_CHAR_ROWS = ({"guid": 7, "name": "Grug", "money": 500, "race": 1},)
_SKILL_ROWS = ({"guid": 7, "value": 75},)


class TheConstantsAgree(unittest.TestCase):
    def test_the_manual_ids_are_the_whowhead_ones(self):
        self.assertEqual(recipemanual.MANUAL_ITEM, 6892)
        self.assertEqual(recipemanual.SPELL, 8607)
        self.assertEqual(recipemanual.MANUAL_RANK, 40)
        self.assertEqual(recipemanual.ROUTE_TOP, 119)
        self.assertEqual(recipemanual.COPPER, 250)

    def test_the_two_vendors_are_alliance_and_horde(self):
        self.assertEqual(
            recipemanual.VENDORS[recipemanual.ALLIANCE], ("Drac Roughcut", 1465)
        )
        self.assertEqual(
            recipemanual.VENDORS[recipemanual.HORDE], ("Andrew Hilbert", 3556)
        )

    def test_faction_splits_like_core(self):
        self.assertEqual(recipemanual.faction(1), recipemanual.ALLIANCE)
        self.assertEqual(recipemanual.faction(2), recipemanual.HORDE)
        self.assertEqual(recipemanual.faction(99), "")

    def test_vendor_entry_picks_the_factions_seller(self):
        self.assertEqual(recipemanual.vendor_entry(1), 1465)
        self.assertEqual(recipemanual.vendor_entry(2), 3556)
        self.assertEqual(recipemanual.vendor_entry(99), 0)


class TheGatesDecideWhoBuys(unittest.TestCase):
    def eligible(self, character="Grug", **kw):
        base = dict(
            character=character,
            cooking=75,
            race=1,
            money=500,
            spell_8607=0,
            item_6892=0,
            buy_recipe_item="",
            travel_npc="",
            learn_skill=0,
            unlearn_skill=0,
            craft_spell=0,
        )
        base.update(kw)
        return row(**base)

    def test_a_character_below_the_manuals_rank_is_held_back(self):
        p = recipemanual.plan([self.eligible(cooking=39)])
        self.assertEqual((), p.purchases)

    def test_a_character_above_the_route_top_is_held_back(self):
        p = recipemanual.plan([self.eligible(cooking=120)])
        self.assertEqual((), p.purchases)

    def test_cooking_at_the_manuals_rank_is_eligible(self):
        p = recipemanual.plan([self.eligible(cooking=40)])
        self.assertEqual(("Grug",), tuple(p.character for p in p.purchases))

    def test_cooking_at_the_route_top_is_eligible(self):
        p = recipemanual.plan([self.eligible(cooking=119)])
        self.assertEqual(("Grug",), tuple(p.character for p in p.purchases))

    def test_an_alliance_character_buys_from_drac_roughcut(self):
        p = recipemanual.plan([self.eligible(race=1)])
        self.assertEqual(("6892:1465",), tuple(p.buy_recipe_item for p in p.purchases))

    def test_a_horde_character_buys_from_andrew_hilbert(self):
        p = recipemanual.plan([self.eligible(race=2)])
        self.assertEqual(("6892:3556",), tuple(p.buy_recipe_item for p in p.purchases))

    def test_an_unknown_race_is_held_back(self):
        p = recipemanual.plan([self.eligible(race=99)])
        self.assertEqual((), p.purchases)

    def test_the_spell_known_means_no_manual(self):
        p = recipemanual.plan([self.eligible(spell_8607=1)])
        self.assertEqual((), p.purchases)

    def test_the_manual_carried_means_no_manual(self):
        p = recipemanual.plan([self.eligible(item_6892=1)])
        self.assertEqual((), p.purchases)

    def test_short_of_the_price_is_held_back(self):
        p = recipemanual.plan([self.eligible(money=249)])
        self.assertEqual((), p.purchases)

    def test_the_price_covers_the_manual(self):
        p = recipemanual.plan([self.eligible(money=250)])
        self.assertEqual(("Grug",), tuple(p.character for p in p.purchases))

    def test_an_errand_in_flight_holds_back_each_column(self):
        for column, value in (
            ("buy_recipe_item", "6892:1465"),
            ("travel_npc", "vendor"),
            ("learn_skill", 129),
            ("unlearn_skill", 129),
            ("craft_spell", 8607),
        ):
            p = recipemanual.plan([self.eligible(**{column: value})])
            self.assertEqual((), p.purchases, column)

    def test_multiple_eligible_charistics_each_get_a_purchase(self):
        p = recipemanual.plan(
            [
                self.eligible(character="Grug", race=1),
                self.eligible(character="Grog", race=2),
            ]
        )
        self.assertEqual(("Grug", "Grog"), tuple(p.character for p in p.purchases))
        self.assertEqual(
            ("6892:1465", "6892:3556"),
            tuple(p.buy_recipe_item for p in p.purchases),
        )


class TheStatementsAreCompareAndSwaps(unittest.TestCase):
    def test_the_purchase_only_lands_on_an_idle_row(self):
        p = recipemanual.plan([row("Grug", cooking=75, race=1, money=500)])
        sql, params = recipemanual.statements(p)[0]
        self.assertIn("SET buy_recipe_item = %s", sql)
        self.assertIn("WHERE name = %s", sql)
        self.assertIn("AND buy_recipe_item = ''", sql)
        self.assertIn("AND travel_npc = ''", sql)
        self.assertIn("AND learn_skill = 0", sql)
        self.assertIn("AND unlearn_skill = 0", sql)
        self.assertIn("AND craft_spell = 0", sql)
        self.assertEqual(("6892:1465", "Grug"), params)

    def test_no_name_no_vendor_no_entry_is_interpolated(self):
        p = recipemanual.plan(
            [
                row("Grug", cooking=75, race=1, money=500),
                row("Grog", cooking=75, race=2, money=500),
            ]
        )
        for sql, _ in recipemanual.statements(p):
            for value in (
                "Grug",
                "Grog",
                "6892",
                "1465",
                "3556",
                recipemanual.ALLIANCE,
                recipemanual.HORDE,
            ):
                self.assertNotIn(value, sql)

    def test_nothing_to_do_is_no_statements_at_all(self):
        self.assertEqual([], recipemanual.statements(recipemanual.Plan()))

    def test_the_writes_are_bound(self):
        p = recipemanual.plan([row("Grug", cooking=75, race=1, money=500)])
        sql, params = recipemanual.statements(p)[0]
        self.assertEqual(sql.count("%s"), 2)
        self.assertEqual(len(params), 2)


class TheReportSaysWhatHappened(unittest.TestCase):
    def test_a_purchase_names_the_character_and_the_seller(self):
        p = recipemanual.plan(
            [
                row("Grug", cooking=75, race=1, money=500),
                row("Grog", cooking=75, race=2, money=500),
            ]
        )
        line = recipemanual.report(p)
        self.assertIn("Grug", line)
        self.assertIn("Grog", line)
        self.assertIn("Drac Roughcut", line)
        self.assertIn("Andrew Hilbert", line)

    def test_silence_is_the_empty_answer(self):
        self.assertEqual("", recipemanual.report(recipemanual.Plan()))


class TheBridgeReallyRunsIt(unittest.TestCase):
    """A pure module with no caller is the failure this one exists to fix,
    arrived at from the other side: the purchase was decided, correct and
    uncalled, until this pass wrote `buy_recipe_item`."""

    @classmethod
    def setUpClass(cls):
        cls.source = BRIDGE.read_text(encoding="utf-8", errors="replace")

    def test_the_bridge_imports_the_module(self):
        self.assertIn("import recipemanual", self.source)

    def test_the_pass_exists_and_is_called(self):
        self.assertIn("async def _reconcile_recipe_manuals(self)", self.source)
        self.assertIn("await self._reconcile_recipe_manuals()", self.source)

    def test_it_runs_on_the_protect_cycle(self):
        cycle = self.source[self.source.index("async def _protect_characters(self)") :]
        cycle = cycle[: cycle.index("async def _share_quests_loop")]
        self.assertIn("await self._reconcile_recipe_manuals()", cycle)

    def test_it_runs_after_the_learn_aims(self):
        cycle = self.source[self.source.index("async def _protect_characters(self)") :]
        cycle = cycle[: cycle.index("async def _share_quests_loop")]
        at = cycle.index("await self._reconcile_recipe_manuals()")
        self.assertLess(cycle.index("await self._reconcile_learn_aims()"), at)

    def test_it_holds_back_while_a_campaign_owns_the_traveller(self):
        method = self.source[
            self.source.index("async def _reconcile_recipe_manuals(self)") :
        ]
        method = method[: method.index("async def _conjure")]
        self.assertIn("_town_slot.learn_waits", method)

    def test_the_writes_are_the_pure_modules_own(self):
        self.assertIn("recipemanual.statements(plan)", self.source)
        self.assertIn("_run_recipe_manual_plan", self.source)

    def test_the_reads_name_their_tables_in_source(self):
        # The table is interpolated into the SQL (a fixed literal chosen by
        # the caller, never a value), so the source names the pattern, not
        # each table. The guards themselves are exercised against real
        # errors, not against this text, in
        # TheGuardsSurviveARealmWithoutThem below.
        helper = self.source[self.source.index("def _values_by_name(cur,") :]
        helper = helper[: helper.index("def _recipe_manual_rows()")]
        self.assertIn("FROM %s", helper)
        for table in (
            "characters",
            "character_skills",
            "character_spell",
            "character_inventory",
        ):
            self.assertIn(table, self.source, table)

    def test_the_reconcile_catches_by_class_not_by_everything(self):
        """`except Exception` made a TypeError in the pass read as the
        realm's missing schema. Which codes degrade and which rise is
        exercised in TheReconcileDegradesOnlyTheMissingSchema below."""
        method = self.source[
            self.source.index("async def _reconcile_recipe_manuals(self)") :
        ]
        method = method[: method.index("async def _conjure")]
        self.assertNotIn("except Exception", method)


class TheGuardsSurviveARealmWithoutThem(unittest.TestCase):
    """1054 is ER_BAD_FIELD_ERROR and 1146 is ER_NO_SUCH_TABLE in the MySQL
    server error-code reference: what the server answers a read or write
    with when the db-import image predates the errand schema (infra#2757).
    The helpers are lifted out of bridge.py and run against scripted
    cursors, so a guard that exists only in prose fails here, and one that
    names the wrong codes fails too."""

    def test_the_reads_degrade_to_not_observed_on_1054_and_1146(self):
        for code in (1054, 1146):
            with self.subTest(code=code):
                error = _MySQLError(code, "x")
                ns = _fact_ns()
                self.assertEqual(
                    ns["_values_by_name"](
                        _Cursor(script=[error]),
                        {7: "Grug"},
                        "character_skills",
                        "value",
                        "skill",
                        recipemanual.COOKING,
                    ),
                    {},
                )
                self.assertEqual(
                    ns["_manual_world"](_Cursor(script=[error]), ["Grug"]),
                    ({}, {}, {}),
                )
                # A realm whose overseer_roster has not shipped the errand
                # columns: the roster read itself answers nothing.
                ns = _fact_ns(scripts=[[_MySQLError(code, "x")]])
                self.assertEqual(ns["_recipe_manual_rows"](), [])
                # A realm whose roster is fine but whose `characters` read
                # fails: no world, nothing decided, nobody guessed at.
                ns = _fact_ns(scripts=[[_ROSTER_ROWS, _MySQLError(code, "x")]])
                self.assertEqual(ns["_recipe_manual_rows"](), [])

    def test_a_healthy_realm_answers_the_facts_the_gates_read(self):
        """The rows are judged by what the plan does with them, and the
        boundaries come from the ticket, not from the fixture: the manual
        costs 250 copper, is learned at Cooking 40, and Drac Roughcut (1465)
        sells it to the Alliance while Andrew Hilbert (3556) sells it to the
        Horde. A read that dropped or misrouted money, Cooking or race moves
        one of these answers."""

        def bought(money=500, cooking=75, race=1):
            chars = ({"guid": 7, "name": "Grug", "money": money, "race": race},)
            skills = ({"guid": 7, "value": cooking},)
            ns = _fact_ns(scripts=[[_ROSTER_ROWS, chars, skills, (), ()]])
            rows = ns["_recipe_manual_rows"]()
            plan = recipemanual.plan(rows)
            return tuple((p.character, p.buy_recipe_item) for p in plan.purchases)

        self.assertEqual(bought(), (("Grug", "6892:1465"),))
        self.assertEqual(bought(race=2), (("Grug", "6892:3556"),))
        self.assertEqual(bought(money=250), (("Grug", "6892:1465"),))
        self.assertEqual(bought(money=249), ())
        self.assertEqual(bought(cooking=40), (("Grug", "6892:1465"),))
        self.assertEqual(bought(cooking=39), ())

    def test_the_helper_interpolates_only_the_known_facts(self):
        ns = _fact_ns()
        for triple in (
            ("information_schema.tables", "1", ""),
            ("overseer_roster", "1", "family"),
            ("character_skills", "value", ""),
        ):
            with self.subTest(triple=triple):
                with self.assertRaises(ValueError):
                    ns["_values_by_name"](_Cursor(), {7: "Grug"}, *triple, 1)
        # A listed triple still answers, and the whitelist does not gate the
        # degrade: the missing column is still "not observed".
        self.assertEqual(
            ns["_values_by_name"](
                _Cursor(script=[({"guid": 7, "value": 75},)]),
                {7: "Grug"},
                "character_skills",
                "value",
                "skill",
                recipemanual.COOKING,
            ),
            {"Grug": 75},
        )
        self.assertEqual(
            ns["_values_by_name"](
                _Cursor(script=[_MySQLError(1054, "x")]),
                {7: "Grug"},
                "character_spell",
                "1",
                "spell",
                recipemanual.SPELL,
            ),
            {},
        )

    def test_the_writes_degrade_to_what_landed_on_1054_and_1146(self):
        statements = recipemanual.statements(
            recipemanual.plan(
                [recipemanual.Row(character="Grug", cooking=75, race=1, money=500)]
            )
        )
        for code in (1054, 1146):
            with self.subTest(code=code):
                ns = _fact_ns(scripts=[[_MySQLError(code, "x")]])
                self.assertEqual(ns["_run_recipe_manual_plan"](statements), 0)

    def test_the_writes_report_what_they_changed_and_rise_otherwise(self):
        statements = recipemanual.statements(
            recipemanual.plan(
                [recipemanual.Row(character="Grug", cooking=75, race=1, money=500)]
            )
        )
        ns = _fact_ns(scripts=[[None, None]])
        self.assertEqual(ns["_run_recipe_manual_plan"](statements * 2), 2)
        ns = _fact_ns(scripts=[[_MySQLError(1213, "deadlock")]])
        with self.assertRaises(_MySQLError):
            ns["_run_recipe_manual_plan"](statements)


def _reconcile_ns(rows_fault):
    """`Bridge._reconcile_recipe_manuals` exec'd from bridge.py, with the row
    read replaced by one that raises `rows_fault`."""
    import asyncio

    bridge_cls = next(
        n
        for n in _BRIDGE_TREE.body
        if isinstance(n, ast.ClassDef) and n.name == "Bridge"
    )
    method = copy.deepcopy(
        next(
            n
            for n in bridge_cls.body
            if getattr(n, "name", "") == "_reconcile_recipe_manuals"
        )
    )

    def _rows():
        raise rows_fault

    ns = {
        "asyncio": asyncio,
        "pymysql": _PYMYSQL,
        "log": _Log(),
        "recipemanual": recipemanual,
        "_recipe_manual_rows": _rows,
        "_run_recipe_manual_plan": lambda statements: 0,
    }
    exec(  # noqa: S102 - the subject under test is exactly this source
        compile(ast.Module(body=[method], type_ignores=[]), str(BRIDGE), "exec"),
        ns,
    )
    return ns


class TheReconcileDegradesOnlyTheMissingSchema(unittest.TestCase):
    """1054 (ER_BAD_FIELD_ERROR) and 1146 (ER_NO_SUCH_TABLE) are the realm
    that has not shipped the errand schema: logged, named and left. 1213
    (ER_LOCK_DEADLOCK) is a real fault of a realm that has the schema, and
    a TypeError is a bug: both rise to the protect cycle's handler."""

    def run_pass(self, fault):
        import asyncio

        ns = _reconcile_ns(fault)
        me = types.SimpleNamespace(_town_slot=types.SimpleNamespace(learn_waits=None))
        result = asyncio.run(ns["_reconcile_recipe_manuals"](me))
        return result, ns["log"].lines

    def test_1054_and_1146_are_logged_with_the_error_and_left(self):
        for code, text in (
            (1054, "Unknown column 'buy_recipe_item' in 'field list'"),
            (1146, "Table 'overseer_roster' doesn't exist"),
        ):
            with self.subTest(code=code):
                result, lines = self.run_pass(_MySQLError(code, text))
                self.assertIsNone(result)
                self.assertEqual(len(lines), 1, lines)
                self.assertIn("recipe-manual", lines[0])
                self.assertIn(text, lines[0])

    def test_a_deadlock_rises(self):
        with self.assertRaises(_MySQLError) as caught:
            self.run_pass(_MySQLError(1213, "Deadlock found"))
        self.assertEqual(caught.exception.args[0], 1213)

    def test_a_bug_rises(self):
        with self.assertRaises(TypeError):
            self.run_pass(TypeError("bad"))


class TheBridgeIsParsedOnce(unittest.TestCase):
    """The bridge source is parsed once, not again for each module-level lookup."""

    def test_module_node_selects_without_reparsing_bridge(self):
        with mock.patch.object(
            ast, "parse", side_effect=AssertionError("bridge re-parsed")
        ):
            first = _module_node("_MANUAL_FACT_READS")
            second = _module_node("_MANUAL_FACT_READS")
        self.assertEqual("_MANUAL_FACT_READS", first.targets[0].id)
        self.assertIsNot(first, second)


if __name__ == "__main__":
    unittest.main()
