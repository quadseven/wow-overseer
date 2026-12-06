"""The bridge uses the claims facade for each kind of hold (#1950)."""

import ast
import pathlib
import types
import unittest

import claims


ROOT = pathlib.Path(__file__).resolve().parent.parent
BRIDGE = (ROOT / "bridge.py").read_text(encoding="utf-8")
TREE = ast.parse(BRIDGE)

BUSY_METHODS = (
    "_gear_routing_walks",
    "_guild_dues_once",
    "_crafter_mail_for",
    "_guild_post_for",
    "_guild_walkers_busy",
    "_guild_corps_once",
    "_start_guild_job_pass",
    "_guild_social_once",
)


def _method_nodes() -> dict[str, ast.AST]:
    return {
        node.name: node
        for node in ast.walk(TREE)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _busy_expr(fn_node: ast.AST) -> ast.expr:
    for node in ast.walk(fn_node):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id in ("busy", "mid_job")
            for t in node.targets
        ):
            return node.value
        if isinstance(node, ast.Return) and node.value is not None:
            return node.value
    raise AssertionError(f"no busy expression found in {fn_node.name}")


def _path(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _path(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return ""


class ClaimsFacadeWiring(unittest.TestCase):
    def test_bridge_routes_claims_through_one_facade(self):
        calls = [
            _path(node.func) for node in ast.walk(TREE) if isinstance(node, ast.Call)
        ]

        self.assertEqual(1, calls.count("claims.Claims"))
        for method in (
            "slot_for",
            "member_observe",
            "member_released",
            "release_ground",
        ):
            self.assertTrue(
                any(path.endswith(f".{method}") for path in calls),
                f"bridge.py does not call Claims.{method}",
            )

        self.assertNotIn("claims.new_column_slot", calls)
        self.assertNotIn("claims.may_release_ground", calls)
        self.assertNotIn("townslot.Slot", calls)

    def test_hold_and_ground_release_reasons_are_logged(self):
        why_values = []
        for call in ast.walk(TREE):
            if not isinstance(call, ast.Call) or not _path(call.func).startswith(
                "log."
            ):
                continue
            for arg in call.args:
                why_values.extend(
                    _path(node)
                    for node in ast.walk(arg)
                    if isinstance(node, ast.Attribute) and node.attr == "why"
                )

        self.assertIn("hold.why", why_values)
        self.assertIn("release.why", why_values)

    def test_every_guild_pass_reads_busy_through_claims_guild_busy(self):
        calls = [
            _path(node.func) for node in ast.walk(TREE) if isinstance(node, ast.Call)
        ]
        self.assertNotIn("self._claims.busy", calls)
        methods = _method_nodes()
        owner = types.SimpleNamespace(
            _claims=claims.Claims(),
            _guild_run_names={"RunBot"},
            _job_steps={"JobBot": 1.0},
            _corps_steps={"CorpsBot": 1.0},
            _dues_walks={"DuesBot": 1.0},
            _guild_mail_runs={"MailBot": 1.0},
            _crafter_walks={"CraftBot": 1.0},
            _post_walks={"PostBot": 1.0},
            _train_walks={"TrainBot": 1.0},
            _gear_fetch_walks={"FetchBot": 1.0},
            _pvp_held={"PvpBot": True},
            _classquest_held={"QuestBot"},
        )
        for name in BUSY_METHODS:
            with self.subTest(pass_name=name):
                expr = _busy_expr(methods[name])
                sub_calls = [
                    _path(n.func) for n in ast.walk(expr) if isinstance(n, ast.Call)
                ]
                self.assertIn("self._claims.guild_busy", sub_calls)
                result = eval(  # noqa: S307 -- expression comes from checked-in bridge.py
                    compile(ast.Expression(expr), name, "eval"),
                    {"self": owner, "claims": claims},
                )
                for bot in (
                    "JobBot",
                    "CorpsBot",
                    "DuesBot",
                    "CraftBot",
                    "PostBot",
                    "TrainBot",
                    "FetchBot",
                ):
                    self.assertIn(bot, result)
                if name == "_guild_social_once":
                    self.assertNotIn("RunBot", result)
                    self.assertIn("MailBot", result)
                elif name == "_gear_routing_walks":
                    self.assertNotIn("MailBot", result)
                    self.assertIn("RunBot", result)
                else:
                    self.assertIn("RunBot", result)
                    self.assertIn("MailBot", result)

    def test_stranded_knights_freed_uses_claims_freed_knights_for(self):
        methods = _method_nodes()
        fn = methods["_stranded_knights_freed"]
        sub_calls = [_path(n.func) for n in ast.walk(fn) if isinstance(n, ast.Call)]
        self.assertIn("self._claims.freed_knights_for", sub_calls)
        self.assertNotIn(
            "self._job_steps",
            BRIDGE.split("def _stranded_knights_freed", 1)[1]
            .split("\n    async def ", 1)[0]
            .split("\n    def ", 1)[0],
        )

    def test_bridge_has_no_duplicate_cohort_town_slots_dict(self):
        self.assertFalse(
            "_cohort_town_slots" in BRIDGE,
            "bridge.py still defines or reads _cohort_town_slots",
        )
        calls = [
            _path(node.func) for node in ast.walk(TREE) if isinstance(node, ast.Call)
        ]
        self.assertIn("self._claims.get_slot", calls)
        self.assertIn("self._claims.all_slots", calls)


if __name__ == "__main__":
    unittest.main()
