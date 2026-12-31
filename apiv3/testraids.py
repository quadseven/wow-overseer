"""GET /api/v3/test-raids: the rehearsal raids, newest first.

A rehearsal raid runs on a test server that is thrown away after the run. The
run leaves one record of its own (ephemeral/raidrecord.py), and the test
runner copies it as one key into the map below. So a new raid appears by
itself, and this read needs that one object and nothing else beside it.

NEVER THE LIVE REALM. No live table is read here, and no other module may read
these records: the Chronicle, the first kills and the achievements are the
realm's own history (tests/test_v3_test_raids.py holds that).

A fact a record does not hold is null and named in the envelope's unknowns. A
record that cannot be read is left out and makes the answer partial; records
that cannot be read at all are null, never an empty list.
"""

from __future__ import annotations

import json
import logging
import os
import time

from apiv2 import realm_status
from apiv2._context import shared_build

from . import _envelope

log = logging.getLogger(__name__)

MAP = "eph-raids"
TTL_SECONDS = 60.0
STALE_SECONDS = 600.0
# The facts a card shows, each null when the record lacks it.
FACTS = ("guild", "place", "started_at", "members", "bosses", "deaths", "end")


def _fetch() -> dict:
    ns = os.environ.get("TEST_RAIDS_NAMESPACE") or "wow-ephemeral"
    return realm_status._get("/api/v1/namespaces/%s/configmaps/%s" % (ns, MAP))


def _text(value):
    return value if isinstance(value, str) and value.strip() else None


def _count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _rows(value, shape):
    if not isinstance(value, list):
        return None
    return [
        {key: read(row.get(key)) for key, read in shape.items()}
        for row in value
        if isinstance(row, dict)
    ]


def _end(value):
    if not isinstance(value, dict):
        return None
    return {
        **{key: _text(value.get(key)) for key in ("kind", "at", "boss", "why")},
        "deaths": _count(value.get("deaths")),
    }


def _raid(text) -> dict:
    """One card's facts. Raises ValueError on a record that names no run."""
    row = json.loads(text)
    if not isinstance(row, dict) or not _text(row.get("run")):
        raise ValueError("a raid record without a run")
    return {
        "id": row["run"],
        "test_server": True,
        "guild": _text(row.get("guild")),
        "place": _text(row.get("place")),
        "started_at": _text(row.get("started_at")),
        "members": _rows(
            row.get("members"), {"name": _text, "class": _text, "duty": _text}
        ),
        "bosses": _rows(
            row.get("bosses"), {"name": _text, "at": _text, "deaths": _count}
        ),
        "deaths": _count(row.get("deaths")),
        "end": _end(row.get("end")),
    }


def _raids(records) -> tuple[list, int]:
    """(the cards newest first, how many records could not be read)."""
    raids, broken = [], 0
    for text in records:
        try:
            raids.append(_raid(text))
        except (TypeError, ValueError) as err:
            broken += 1
            log.warning("test raids: a record is unreadable: %s", err)
    raids.sort(key=lambda r: (r["started_at"] or "", r["id"]), reverse=True)
    return raids, broken


def build(_ctx) -> dict:
    now = int(time.time())
    try:
        raids, broken = _raids((_fetch().get("data") or {}).values())
    except Exception as err:  # noqa: BLE001 - an unread map is null, not a 500
        log.warning("test raids: the records cannot be read: %s", err)
        sources = {"records": _envelope.source(_envelope.FAILED, now)}
        return _envelope.envelope(now, sources, ["raids"], {"raids": None})
    state = _envelope.PARTIAL if broken else _envelope.OK
    unknowns = [
        "raids.%s.%s" % (raid["id"], fact)
        for raid in raids
        for fact in FACTS
        if raid[fact] is None
    ]
    return _envelope.envelope(
        now,
        {"records": _envelope.source(state, now, unreadable=broken)},
        unknowns,
        {"raids": raids},
    )


def test_raids(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/test-raids - the rehearsal raids, newest first."""
    return 200, shared_build(
        ctx, "v3/test-raids", build, ttl=TTL_SECONDS, stale=STALE_SECONDS
    )


ROUTES = {"/api/v3/test-raids": test_raids}
