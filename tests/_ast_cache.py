"""Shared read-only AST and symbol-index cache for source-shape tests.

Many tests lift functions or module constants out of large repository files
such as ``bridge.py`` instead of importing them directly. Parsing and walking
those files once per resolved path avoids repeating full-file ``ast.parse``
and ``ast.walk`` passes across tests and within shared worker batches.

Cached AST nodes and index mappings are strictly read-only: callers must not
mutate nodes in place and should wrap lifted nodes in fresh ``ast.Module`` or
``ast.Expression`` containers before calling ``compile()``.
"""

from __future__ import annotations

import ast
import functools
import pathlib
import types
from collections.abc import Iterable, Mapping

PathLike = str | pathlib.Path
FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


def _resolve(path: PathLike) -> pathlib.Path:
    return pathlib.Path(path).resolve()


@functools.lru_cache(maxsize=None)
def _read_text_cached(resolved: pathlib.Path) -> str:
    return resolved.read_text(encoding="utf-8")


@functools.lru_cache(maxsize=None)
def _parse_file_cached(resolved: pathlib.Path) -> ast.Module:
    return ast.parse(_read_text_cached(resolved), filename=str(resolved))


@functools.lru_cache(maxsize=None)
def _function_index_cached(
    resolved: pathlib.Path,
) -> Mapping[str, FunctionNode]:
    index: dict[str, FunctionNode] = {}
    for node in ast.walk(_parse_file_cached(resolved)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            index.setdefault(node.name, node)
    return types.MappingProxyType(index)


@functools.lru_cache(maxsize=None)
def _module_node_index_cached(
    resolved: pathlib.Path,
) -> Mapping[str, ast.stmt]:
    index: dict[str, ast.stmt] = {}
    for node in _parse_file_cached(resolved).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            index.setdefault(node.name, node)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    index.setdefault(target.id, node)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            index.setdefault(node.target.id, node)
    return types.MappingProxyType(index)


@functools.lru_cache(maxsize=None)
def _function_source_cached(resolved: pathlib.Path, name: str) -> str:
    node = get_function(resolved, name)
    segment = ast.get_source_segment(_read_text_cached(resolved), node)
    if segment is None:
        raise AssertionError(
            f"source segment unavailable for {name} in {resolved.name}"
        )
    return segment


def read_text(path: PathLike) -> str:
    """Return the cached UTF-8 source text of ``path``."""
    return _read_text_cached(_resolve(path))


def parse_file(path: PathLike) -> ast.Module:
    """Return the cached read-only ``ast.Module`` for ``path``."""
    return _parse_file_cached(_resolve(path))


def function_index(path: PathLike) -> Mapping[str, FunctionNode]:
    """Return a read-only ``name -> FunctionDef|AsyncFunctionDef`` index.

    Built in one ``ast.walk`` pass with ``setdefault``, preserving the exact
    first-match order of a linear ``ast.walk`` scan.
    """
    return _function_index_cached(_resolve(path))


def module_node_index(path: PathLike) -> Mapping[str, ast.stmt]:
    """Return a read-only index of top-level defs, classes, and assignments."""
    return _module_node_index_cached(_resolve(path))


def get_function(path: PathLike, name: str) -> FunctionNode:
    """Return the first ``def`` or ``async def`` named ``name`` in ``path``."""
    resolved = _resolve(path)
    node = _function_index_cached(resolved).get(name)
    if node is None:
        raise AssertionError(f"{name} not found in {resolved.name}")
    return node


def get_functions(path: PathLike, *names: str) -> list[FunctionNode]:
    """Return the requested function AST nodes in the order named."""
    resolved = _resolve(path)
    return [get_function(resolved, name) for name in names]


def function_source(path: PathLike, name: str) -> str:
    """Return the cached source segment for function ``name`` in ``path``."""
    return _function_source_cached(_resolve(path), name)


def load_functions(path: PathLike, names: Iterable[str], namespace: dict) -> dict:
    """Compile and execute the named functions from ``path`` into ``namespace``."""
    resolved = _resolve(path)
    nodes = get_functions(resolved, *names)
    module = ast.Module(body=nodes, type_ignores=[])
    code = compile(module, resolved.name, "exec")
    exec(code, namespace)  # noqa: S102 - executing repository source under test
    return namespace


def clear_cache() -> None:
    """Clear all cached file texts, AST trees, and symbol indices."""
    _function_source_cached.cache_clear()
    _module_node_index_cached.cache_clear()
    _function_index_cached.cache_clear()
    _parse_file_cached.cache_clear()
    _read_text_cached.cache_clear()
