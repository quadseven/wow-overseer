"""Unit tests for the shared AST cache helper in tests/_ast_cache.py."""

import ast
import pathlib
import tempfile
import unittest
from unittest import mock

import _ast_cache

HERE = pathlib.Path(__file__).resolve().parents[1]
BRIDGE_PATH = HERE / "bridge.py"


class AstCacheTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = pathlib.Path(self._tmp.name)

    def _write(self, name: str, text: str) -> pathlib.Path:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_parse_file_and_indices_cache_per_resolved_path(self):
        sample = self._write(
            "sample.py",
            "ANSWER = 42\n\ndef greet(who):\n    return f'hi {who}'\n",
        )
        alias = sample.parent / "." / sample.name
        _ast_cache.clear_cache()

        with mock.patch("ast.parse", wraps=ast.parse) as parse_spy:
            first_tree = _ast_cache.parse_file(sample)
            second_tree = _ast_cache.parse_file(str(alias))
            first_fns = _ast_cache.function_index(sample)
            second_fns = _ast_cache.function_index(alias)
            first_mod = _ast_cache.module_node_index(sample)
            second_mod = _ast_cache.module_node_index(str(sample))

        self.assertEqual(parse_spy.call_count, 1)
        self.assertIs(first_tree, second_tree)
        self.assertIs(first_fns, second_fns)
        self.assertIs(first_mod, second_mod)
        self.assertIs(_ast_cache.get_function(sample, "greet"), first_fns["greet"])

    def test_function_index_preserves_first_match_order_for_duplicates(self):
        sample = self._write(
            "dupes.py",
            (
                "def outer():\n"
                "    def helper():\n"
                "        return 'nested-first'\n"
                "    return helper()\n\n"
                "def helper():\n"
                "    return 'top-level-second'\n\n"
                "class Box:\n"
                "    async def worker(self):\n"
                "        return 'method-first'\n\n"
                "def worker():\n"
                "    return 'top-level-second'\n"
            ),
        )
        tree = _ast_cache.parse_file(sample)
        expected = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                expected.setdefault(node.name, node)

        got = _ast_cache.function_index(sample)
        self.assertEqual(set(got.keys()), set(expected.keys()))
        for name, expected_node in expected.items():
            self.assertIs(got[name], expected_node, name)
            self.assertIs(_ast_cache.get_function(sample, name), expected_node, name)

    def test_bridge_duplicate_functions_match_linear_walk_order(self):
        tree = _ast_cache.parse_file(BRIDGE_PATH)
        seen = {}
        duplicates = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in seen:
                    duplicates.add(node.name)
                else:
                    seen[node.name] = node

        self.assertTrue(duplicates, "expected duplicate function names in bridge.py")
        idx = _ast_cache.function_index(BRIDGE_PATH)
        for name in duplicates:
            self.assertIs(idx[name], seen[name], name)
            self.assertIs(_ast_cache.get_function(BRIDGE_PATH, name), seen[name], name)

    def test_module_node_index_covers_defs_classes_and_assignments(self):
        sample = self._write(
            "mod.py",
            (
                "CONST = 1\n"
                "TYPED: int = 2\n"
                "A = B = 3\n"
                "CONST = 99\n\n"
                "class Thing:\n"
                "    pass\n\n"
                "def sync_fn():\n"
                "    return CONST\n\n"
                "async def async_fn():\n"
                "    return TYPED\n"
            ),
        )
        idx = _ast_cache.module_node_index(sample)
        self.assertEqual(idx["CONST"].lineno, 1)
        self.assertIsInstance(idx["TYPED"], ast.AnnAssign)
        self.assertIs(idx["A"], idx["B"])
        self.assertIsInstance(idx["Thing"], ast.ClassDef)
        self.assertIsInstance(idx["sync_fn"], ast.FunctionDef)
        self.assertIsInstance(idx["async_fn"], ast.AsyncFunctionDef)

    def test_read_only_indices_and_reusable_load_functions(self):
        sample = self._write(
            "reuse.py",
            (
                "def scale(x):\n"
                "    return x * FACTOR\n\n"
                "def double(x):\n"
                "    return scale(x) + scale(x)\n"
            ),
        )
        fns = _ast_cache.function_index(sample)
        mods = _ast_cache.module_node_index(sample)
        with self.assertRaises(TypeError):
            fns["scale"] = None  # type: ignore[index]
        with self.assertRaises(TypeError):
            mods["scale"] = None  # type: ignore[index]

        before_dump = ast.dump(fns["scale"])
        ns_one = _ast_cache.load_functions(sample, ["scale", "double"], {"FACTOR": 3})
        ns_two = _ast_cache.load_functions(sample, ["scale", "double"], {"FACTOR": 10})

        self.assertEqual(ns_one["double"](2), 12)
        self.assertEqual(ns_two["double"](2), 40)
        self.assertEqual(
            ast.dump(_ast_cache.get_function(sample, "scale")), before_dump
        )

        nodes = _ast_cache.get_functions(sample, "double", "scale")
        self.assertEqual([n.name for n in nodes], ["double", "scale"])
        self.assertEqual(
            _ast_cache.function_source(sample, "scale"),
            "def scale(x):\n    return x * FACTOR",
        )

    def test_missing_symbols_raise_assertion_error(self):
        sample = self._write("empty.py", "def present():\n    return 1\n")
        with self.assertRaises(AssertionError):
            _ast_cache.get_function(sample, "missing")
        with self.assertRaises(AssertionError):
            _ast_cache.get_functions(sample, "present", "missing")
        with self.assertRaises(AssertionError):
            _ast_cache.function_source(sample, "missing")
        with self.assertRaises(AssertionError):
            _ast_cache.load_functions(sample, ["missing"], {})


if __name__ == "__main__":
    unittest.main()
