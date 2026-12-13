"""Whether a streamed character's game client is in the world, as its host says.

WHY THIS EXISTS. A streamed head can be `present` on every card while its
client is gone. After a worldserver roll the world holds the character
headless, so `present` stays true and the stream keeps encoding: the Now page
showed LIVE for two heads whose clients sat at the login screen for 4 days 18
hours (infra#10400). Nothing on this side can tell a held character from one
with a client: the snapshot's `is_bot` reads the same for both. The client
host can: its watchdog sees the client's own world socket every minute. So the
watchdog posts what it sees here, and every card for a streamed character
carries it as `client`.

WHAT IS KEPT. One record per character: the state, when that state began
(`since`, as the watchdog measured it, so a site restart does not reset it),
and when it was last reported (`at`). A report older than STALE_SECONDS says
nothing about now, so it reads as unknown: a watchdog that stopped posting must
not keep a tile saying "disconnected" for ever, nor "connected".

TRUSTED NETWORK, NOT VERIFIED SOURCE, exactly as frames.py says for frames:
the route has no auth, like the other capture-agent route, and nothing should
act on this beyond telling a viewer.
"""

from __future__ import annotations

CONNECTED = "connected"
DISCONNECTED = "disconnected"
STATES = (CONNECTED, DISCONNECTED)

# The watchdog reports every 60 s. Five missed reports and the state is no
# longer known.
STALE_SECONDS = 300

# How far back a reported `since` may reach. Older than this is a clock or a
# caller error, and is clamped rather than shown as a month-long outage.
MAX_SINCE_AGE = 30 * 24 * 3600


def refusal(state: str) -> str:
    """Why a report cannot be stored, or "" when it can."""
    if state not in STATES:
        return "state must be one of: " + ", ".join(STATES)
    return ""


def parse_since(raw, now: float):
    """The reported start of this state in unix seconds, or None.

    A value in the future is now; one older than MAX_SINCE_AGE is clamped to
    that age. Anything that is not a number is None, and the server's own
    clock decides.
    """
    try:
        since = float(raw)
    except (TypeError, ValueError):
        return None
    if since != since:  # NaN
        return None
    return max(now - MAX_SINCE_AGE, min(since, now))


def accept(current, state: str, since, now: float) -> dict:
    """The stored record after a report. `now` is passed in for testing.

    A reported `since` wins. Without one, the state keeps the start it had when
    it has not changed, and starts now when it has.
    """
    prior = current or {}
    if since is None:
        since = prior.get("since") if prior.get("state") == state else now
    return {"state": state, "since": since if since is not None else now, "at": now}


def describe(record, now: float):
    """What a card says about its client: None when unknown or stale, else
    {"connected": bool, "since": unix seconds, "age_seconds": seconds since}.
    """
    if not record or now - float(record.get("at") or 0) > STALE_SECONDS:
        return None
    since = int(record.get("since") or now)
    return {
        "connected": record.get("state") == CONNECTED,
        "since": since,
        "age_seconds": max(0, int(now - since)),
    }


def annotate(cards, records: dict, now: float) -> None:
    """Give every streamed card (one with a broadcast_url) its `client`.

    Cards without a broadcast URL have no client by design and are left as
    they are. Changes the cards in place.
    """
    for card in cards or []:
        if isinstance(card, dict) and card.get("broadcast_url"):
            card["client"] = describe(records.get(card.get("name")), now)
