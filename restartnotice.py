"""The planned restart announcement: one window, said once (#2366, box 3).

A planned site-affecting restart is announced in the overseer channel before
it begins, with its expected window. The page a visitor sees while the app
is down is the deployment repository's own half; this module is the site
half, and who calls the entry is the roll automation's business:

- the site's POST /api/restart-notice takes {reason, from, until}, validates
  it (`parse`) and stores ONE memo row per window (`INSERT_SQL`, INSERT
  IGNORE: the same window sent twice keeps its posted flag);
- the bridge's pass reads the rows (`actions`), says each unposted window
  once (`line`) and marks it posted (`posted`). A bridge restart in between
  reads the posted flag and says nothing again; a window already over is
  marked without a word.

The announcement's words are built from the reason, from and until only:
the caller picks a reason from REASONS and never writes the text. Times are
ISO 8601 with a zone; the window starts no more than MAX_AHEAD_SECONDS
ahead and lasts no more than MAX_WINDOW_SECONDS.

Pure: dicts and strings in, strings out. No database, no clock, no Discord.
"""

from __future__ import annotations

from datetime import datetime, timezone

# Where the window lives in the bridge's memo store (overseer_bridge_memo).
KIND = "restart_notice"
# The short list of reasons the entry takes; the text is built from these.
REASONS = ("bridge ship", "worldserver roll", "maintenance")
# A planned window starts no more than this many seconds ahead.
MAX_AHEAD_SECONDS = 6 * 3600
# A planned window lasts no more than this many seconds.
MAX_WINDOW_SECONDS = 6 * 3600
# The row stays this long past the window, so a late bridge read still sees
# the posted flag and an over window is marked rather than said.
KEEP_AFTER_SECONDS = 3600
# The bridge pass's clock: short, so the word is out before the window.
CYCLE_SECONDS = 30

# One row per window. IGNORE keeps the posted flag when the same window
# arrives twice; a new window is a new subject and starts unposted.
INSERT_SQL = (
    "INSERT IGNORE INTO overseer_bridge_memo (kind, subject, value, since, expires) "
    "VALUES (%s, %s, %s, %s, %s)"
)


def _ts(value):
    """Unix seconds for an ISO 8601 string WITH a zone, else None.

    A naive time is refused: the caller and the site may sit in different
    zones, and a window without one is ambiguous.
    """
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.timestamp()


def parse(body, now) -> tuple:
    """(notice, "") for a window the entry may store, else (None, why).

    The notice is {reason, from, until} in whole unix seconds. Every refusal
    carries a reason the caller can act on; nothing is stored on a refusal.
    """
    if not isinstance(body, dict):
        return None, "send a JSON object with reason, from and until"
    reason = body.get("reason")
    if reason not in REASONS:
        return None, "reason must be one of: " + ", ".join(REASONS)
    start = _ts(body.get("from"))
    if start is None:
        return (
            None,
            "from must be an ISO 8601 time with a zone, e.g. 2026-12-31T14:20:00Z",
        )
    end = _ts(body.get("until"))
    if end is None:
        return (
            None,
            "until must be an ISO 8601 time with a zone, e.g. 2026-12-31T14:35:00Z",
        )
    if end <= start:
        return None, "until must be after from"
    if end <= now:
        return None, "the window is already over"
    if start < now:
        return None, "the window has already started"
    if start > now + MAX_AHEAD_SECONDS:
        return None, "from is more than %d hours ahead" % (MAX_AHEAD_SECONDS // 3600)
    if end - start > MAX_WINDOW_SECONDS:
        return None, "the window is longer than %d hours" % (MAX_WINDOW_SECONDS // 3600)
    return {"reason": reason, "from": int(start), "until": int(end)}, ""


def subject(notice) -> str:
    """The window's identity in the memo store: one row per window."""
    return "%s|%d|%d" % (notice["reason"], notice["from"], notice["until"])


def value(notice) -> dict:
    """The memo row's value for a new, unposted window."""
    return {
        "reason": notice["reason"],
        "from": notice["from"],
        "until": notice["until"],
        "posted": False,
    }


def posted(value) -> dict:
    """The same row after the bridge has said it (or skipped it)."""
    return dict(value, posted=True)


def expires(notice) -> float:
    """When the row may go: an hour past the window's end."""
    return notice["until"] + KEEP_AFTER_SECONDS


def line(notice) -> str:
    """The announcement, built from the reason and the two times only."""
    start = datetime.fromtimestamp(notice["from"], timezone.utc)
    end = datetime.fromtimestamp(notice["until"], timezone.utc)
    minutes = max(1, round((notice["until"] - notice["from"]) / 60))
    if start.date() == end.date():
        window = "from %s to %s UTC on %s" % (
            start.strftime("%H:%M"),
            end.strftime("%H:%M"),
            start.strftime("%Y-%m-%d"),
        )
    else:
        window = "from %s to %s UTC" % (
            start.strftime("%Y-%m-%d %H:%M"),
            end.strftime("%Y-%m-%d %H:%M"),
        )
    return (
        "Planned restart (%s): the site may be unreachable %s (%d minutes). "
        "It comes back on its own." % (notice["reason"], window, minutes)
    )


def _from_value(value):
    """The notice a stored value carries, or None for a row this module
    never wrote (a malformed row is marked posted, not said)."""
    reason = value.get("reason")
    start, end = value.get("from"), value.get("until")
    if reason not in REASONS:
        return None
    if isinstance(start, bool) or isinstance(end, bool):
        return None
    if not isinstance(start, int) or not isinstance(end, int) or end <= start:
        return None
    return {"reason": reason, "from": start, "until": end}


def actions(memo, now) -> list:
    """(subject, notice, say) for each unposted row, in subject order.

    notice is None for a malformed row; say is False when the window is
    already over or the row is malformed. The bridge marks every returned
    row posted and says the line only where say is True. Posted rows are
    absent: a window is said once, across repeat sends and bridge restarts.
    """
    out = []
    for subject_key in sorted(memo):
        value = memo[subject_key][0]
        if not isinstance(value, dict) or value.get("posted"):
            continue
        notice = _from_value(value)
        if notice is None:
            out.append((subject_key, None, False))
        else:
            out.append((subject_key, notice, notice["until"] > now))
    return out
