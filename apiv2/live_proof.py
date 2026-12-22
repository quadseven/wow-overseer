"""GET /api/v2/live-proof: did each merged fix change the live realm?

One entry per fix probe (fixprobes.py), from what the bridge's last pass stored:
the verdict and the numbers behind it, when the fix went live, when it was last
read and by which build, the count from before the fix, and for a NO EFFECT the
newest rows that show it. fixproof.py says what each verdict means. The probes
run in the bridge, never here. Read-only; a time is Unix seconds.
"""

from __future__ import annotations

from collections import Counter

import fixpass
import fixprobes

CLOCK_SQL = "SELECT UNIX_TIMESTAMP() AS now_at"


def live_proof(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v2/live-proof: each merged fix's verdict on the live realm, and when it went live."""
    now = int(ctx.read.must(CLOCK_SQL)[0]["now_at"])
    rows = ctx.read.rows(fixpass.ROWS_SQL, (fixpass.KIND,), what="overseer_bridge_memo")
    fixes = fixpass.report(fixprobes.PROBES, rows, now)
    return 200, {
        "checked_at": now,
        "verdicts": dict(sorted(Counter(f["verdict"] for f in fixes).items())),
        "fixes": fixes,
    }


ROUTES = {"/api/v2/live-proof": live_proof}
