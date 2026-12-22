"""The /api/v3 endpoints: one composed read per page, verdicts included.

The same shape as apiv2, deliberately: every endpoint is a module in this
package with a ROUTES table, `{"/api/v3/<name>": handler}`, a handler is
`handler(query, ctx) -> (status, payload)` over the map server's context
(apiv2/_context.py), the modules are found by listing this package, and two
modules claiming one path is an error at import. A path may end in one
`{id}` segment, handed to the handler as `query["id"]`.

What v3 adds is the contract, not the plumbing: an answer is the envelope in
_envelope.py, the server decides every verdict the page draws, and null
always means not measured, never zero and never false.

Read-only, all of it: nothing under /api/v3 writes to the realm.
"""

from __future__ import annotations

import importlib
import pkgutil

PREFIX = "/api/v3/"


def _collect() -> dict:
    routes: dict = {}
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda i: i.name):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(__name__ + "." + info.name)
        for path, handler in getattr(module, "ROUTES", {}).items():
            if not path.startswith(PREFIX):
                raise ValueError(f"{info.name}: {path} is not under {PREFIX}")
            if path in routes:
                raise ValueError(f"{path} is claimed twice ({info.name})")
            routes[path] = handler
    return routes


ROUTES = _collect()

ID_SEGMENT = "/{id}"


def _templated(path: str):
    """(handler, id) for a path a `{id}` route answers, or (None, "")."""
    parent, _, tail = path.rpartition("/")
    if not tail:
        return None, ""
    handler = ROUTES.get(parent + ID_SEGMENT)
    return (handler, tail) if handler else (None, "")


def handle(path: str, query: dict, ctx) -> tuple[int, dict]:
    """(status, payload) for one GET under /api/v3/."""
    handler = ROUTES.get(path)
    if handler is None:
        handler, ident = _templated(path)
        if handler is None:
            return 404, {"error": "no such endpoint", "endpoints": sorted(ROUTES)}
        query = {**query, "id": [ident]}
    return handler(query, ctx)
