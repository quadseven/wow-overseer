"""GET /api/v2/passes: when did each pass of the bridge last finish?

One entry per loop of the bridge and per family it runs for, the one that has
gone longest without finishing first: its last finish, its failures in a row, its
last error, and the parts a run went on without, a member left out among them.
passrecord.py keeps the entries and says what each field means. Read-only; a time
is Unix seconds, null for never.
"""

from __future__ import annotations

import passrecord

CLOCK_SQL = "SELECT UNIX_TIMESTAMP() AS now_at"


def passes(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v2/passes: each bridge pass's last finish, failures in a row and last error, by family."""
    now = int(ctx.read.must(CLOCK_SQL)[0]["now_at"])
    rows = ctx.read.rows(
        passrecord.ROWS_SQL, (passrecord.KIND,), what="overseer_bridge_memo"
    )
    entries = passrecord.report(rows)
    return 200, {
        "checked_at": now,
        "failing": sum(1 for e in entries if e["failures_in_a_row"]),
        "passes": entries,
    }


ROUTES = {"/api/v2/passes": passes}
