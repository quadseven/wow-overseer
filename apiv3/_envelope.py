"""The one envelope every /api/v3 answer wears.

    {generated_at, version, partial, sources, unknowns, data}

`generated_at` is Unix seconds, stamped inside the shared build, so every
caller a build serves reads the same clock and the same bytes. `version` is
the sha256 of the canonical answer with every clock left out (generated_at,
and each source's checked_at): it moves when a fact or a verdict moves, and
not when a page polls again. `partial` says a source failed and a section
is null because of it. `sources` names each source's state and when it was
checked, never an exception's words: a failure's detail belongs in the log,
not on a page. `unknowns` names the paths that are null because nothing
measured them.

Null always means not measured. It is never zero, never false and never an
empty list a page could draw as "nothing is wrong".
"""

from __future__ import annotations

import hashlib
import json

OK = "ok"
FAILED = "failed"
# The source had nothing to answer for (a guild with no approved raid), which
# is a fact about the realm and not a failure.
NONE = "none"
# Part of the source answered and part failed.
PARTIAL = "partial"


def source(state: str, checked_at: int, **extra) -> dict:
    """One source's reading: its state, its clock, and any finer detail."""
    return {"state": state, "checked_at": int(checked_at), **extra}


def _without_clocks(value):
    """`value` with every checked_at dropped, at any depth."""
    if isinstance(value, dict):
        return {
            key: _without_clocks(item)
            for key, item in value.items()
            if key != "checked_at"
        }
    if isinstance(value, list):
        return [_without_clocks(item) for item in value]
    return value


def version_of(partial: bool, sources: dict, unknowns: list, data: dict) -> str:
    """The answer's version: its facts and verdicts, with no clock in it."""
    canonical = json.dumps(
        {
            "partial": partial,
            "sources": _without_clocks(sources),
            "unknowns": unknowns,
            "data": data,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def envelope(generated_at: int, sources: dict, unknowns: list, data: dict) -> dict:
    """The whole answer. Partial when any source failed or half answered."""
    partial = any(row.get("state") in (FAILED, PARTIAL) for row in sources.values())
    named = sorted(set(unknowns))
    return {
        "generated_at": int(generated_at),
        "version": version_of(partial, sources, named, data),
        "partial": partial,
        "sources": sources,
        "unknowns": named,
        "data": data,
    }
