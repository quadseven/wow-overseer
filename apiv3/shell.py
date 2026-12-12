"""GET /api/v3/shell: the frame around every screen, in one read.

The realm's verdict, the families and guilds the navigation draws, the
navigation counts that are cheap and honest, and the search bounds. It
composes the reads that already exist, in process:

  the eye        map_server.eye_reading, judged by the same code Now judges
                 it with (apiv3.now), so the frame and the page cannot
                 disagree about the realm
  the lists      the map server's families: family keys with their names,
                 and the family guilds
  the roster     apiv2.members.roster, the shared build v2 already caches,
                 for its stuck members and stalled families only

Only those two counts ride here. The chronicle new-item badge depends on a
device's last visit, and a runs attention count would make every shell poll
pay the runs and boss-kill reads; neither is cheap and honest in a shell, so
neither is invented here. The broad roster itself never goes on the wire.

Data age is the envelope's: generated_at, and each source's checked_at (the
roster's own clock, since it is a shared build of its own). A source that
fails nulls its section and the answer is still a 200, with no exception
words anywhere; every source down is a realm this read cannot describe, so
it raises and the map server's shared 503 answers.

The whole build is shared for five seconds with a thirty second stale
window, generated_at stamped inside it, so callers inside the window read
identical bytes and the shared send's ETag can answer a 304.
"""

from __future__ import annotations

import logging
import time
from dataclasses import replace

from apiv2 import members, presence
from apiv2 import search as search_read
from apiv2._context import shared_build

from . import _envelope
from . import now as now_read

log = logging.getLogger(__name__)

TTL_SECONDS = 5.0
STALE_SECONDS = 30.0


def _read(label: str, fetch):
    """(the source's answer, None), or (None, the failure), logged here."""
    try:
        return fetch(), None
    except Exception as err:  # noqa: BLE001 - one source down is a null section
        log.exception("v3 shell: the %s read failed", label)
        return None, err


def _realm(eye: dict | None) -> dict | None:
    """Now's realm verdict, without the tiers and strip a frame never draws."""
    realm = now_read._realm(eye)
    if realm is None:
        return None
    return {
        "verdict": realm["verdict"],
        "worst_tier": realm["worst_tier"],
        "honest": realm["honest"],
    }


def _attention(roster: dict | None) -> dict | None:
    if roster is None:
        return None
    return {
        "stuck_members": sum(
            1 for row in roster.get("members") or () if row.get("stuck")
        ),
        "stalled_families": len(roster.get("stalled_families") or ()),
    }


def build_shell(ctx, now_at: int) -> dict:
    """The whole answer from its sources, at `now_at` Unix seconds."""
    # As in Now: a stale window refreshes this build after the request that
    # bound presence has closed its reader, so bind it to this build's own.
    ctx = replace(ctx, presence=lambda names: presence.of(ctx.read, names))
    eye, eye_err = _read("eye", lambda: ctx.server.eye_reading())
    lists, lists_err = _read("families", lambda: now_read._shell(ctx))
    roster, roster_err = _read("roster", lambda: members.roster({}, ctx)[1])
    if eye_err is not None and lists_err is not None and roster_err is not None:
        raise roster_err
    readings = {"eye": eye, "families": lists, "roster": roster}
    sources = {
        label: _envelope.source(
            _envelope.FAILED if readings[label] is None else _envelope.OK, now_at
        )
        for label in readings
    }
    if roster is not None and roster.get("checked_at"):
        sources["roster"]["checked_at"] = int(roster["checked_at"])
    unknowns = []
    if eye is None:
        unknowns.append("realm")
    if lists is None:
        unknowns += ["families", "guilds"]
    if roster is None:
        unknowns.append("attention")
    data = {
        "realm": _realm(eye),
        "families": None if lists is None else lists["families"],
        "guilds": None if lists is None else lists["guilds"],
        "attention": _attention(roster),
        "search": {
            "min_chars": search_read.MIN_CHARS,
            "max_chars": search_read.MAX_CHARS,
            "max_per_group": search_read.CAP,
        },
    }
    return _envelope.envelope(now_at, sources, unknowns, data)


def shell(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/shell - the realm's verdict, the family and guild lists, and the honest navigation counts."""
    if query:
        return 400, {"error": "no query parameters accepted"}
    return 200, shared_build(
        ctx,
        "/api/v3/shell",
        lambda shared_ctx: build_shell(shared_ctx, int(time.time())),
        ttl=TTL_SECONDS,
        stale=STALE_SECONDS,
    )


ROUTES = {"/api/v3/shell": shell}
