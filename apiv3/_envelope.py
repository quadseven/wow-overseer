"""The one envelope every /api/v3 answer wears.

    {generated_at, version, partial, sources, unknowns, data}

`generated_at` is Unix seconds, stamped inside the shared build, so every
caller a build serves reads the same clock and the same bytes. `version` is
a content hash: the sha256 of the canonical answer with generated_at, every
checked_at and a run's seconds_inside snapshot left out. It moves when any
other fact or verdict moves, and a source line whose own words carry an
elapsed time is content, so it can move the hash as that line is rewritten.
`partial` says a source failed and a section is null because of it.
`sources` names each source's state and when it was checked, never an
exception's words: a failure's detail belongs in the log, not on a page. `unknowns` names the paths that are null because nothing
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


# The fields a poll rewrites without a fact moving: when a source was
# checked, and seconds_inside, the module's snapshot while a run is out
# (an ended run's duration goes with it, so it alone moves no hash).
_VOLATILE = ("checked_at", "seconds_inside")


def _without_volatile(value):
    """`value` with every volatile field dropped, at any depth."""
    if isinstance(value, dict):
        return {
            key: _without_volatile(item)
            for key, item in value.items()
            if key not in _VOLATILE
        }
    if isinstance(value, list):
        return [_without_volatile(item) for item in value]
    return value


def version_of(partial: bool, sources: dict, unknowns: list, data: dict) -> str:
    """The answer's content hash, volatile fields left out (above)."""
    canonical = json.dumps(
        {
            "partial": partial,
            "sources": _without_volatile(sources),
            "unknowns": unknowns,
            "data": _without_volatile(data),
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
