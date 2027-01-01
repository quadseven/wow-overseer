"""The planned restart announcement: one window, said once (#2366, box 3).

A planned site-affecting restart is announced in the overseer channel before
it begins, with its expected window. The page a visitor sees while the app
is down is the deployment repository's own half; this module is the site
half, and who calls the entry is the roll automation's business:

- the site's POST /api/restart-notice takes {reason, from, until}, validates
  it (`parse`), holds a new window back under a rate limit (`limit_refusal`)
  and stores ONE memo row per window (`INSERT_SQL`, INSERT IGNORE: the same
  window sent twice keeps its posted flag and is a quiet yes);
- the bridge's pass reads the rows (`actions`), says each unposted window
  once in the REAL overseer channel (`line`) and marks it posted (`posted`),
  keeping the row's own storing time. A bridge restart in between reads the
  posted flag and says nothing again; a window already over is marked
  without a word. With no real channel the row waits unsaid; a window said
  in this process is never said twice even if the mark write keeps failing.

The announcement's words are built from the reason, from and until only:
the caller picks a reason from REASONS and never writes the text. Times are
ISO 8601 with a zone; the window starts no more than MAX_AHEAD_SECONDS
ahead and lasts no more than MAX_WINDOW_SECONDS. A row lives at least
DAY_SECONDS from its storing (`expires`), so the rate limit can be read
from the rows themselves even after the windows are over.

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
# The row stays at least this long past the window's end...
KEEP_AFTER_SECONDS = 3600
# ...and at least this long from its storing, so the rate limit below can
# be read from the rows themselves even once the windows are over.
DAY_SECONDS = 24 * 3600
# A new window waits this long after the last one was stored.
MIN_GAP_SECONDS = 10 * 60
# At most this many windows are stored in DAY_SECONDS.
MAX_PER_DAY = 6
# The bridge pass's clock: short, so the word is out before the window.
CYCLE_SECONDS = 30

# One row per window. IGNORE keeps the posted flag when the same window
# arrives twice; a new window is a new subject and starts unposted.
INSERT_SQL = (
    "INSERT IGNORE INTO overseer_bridge_memo (kind, subject, value, since, expires) "
    "VALUES (%s, %s, %s, %s, %s)"
)
# The unexpired rows of the kind, for the rate limit: subject and storing
# time only, so a malformed value cannot break the count.
READ_SQL = (
    "SELECT subject, since FROM overseer_bridge_memo WHERE kind = %s AND expires > %s"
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
    # Judge the whole seconds that are stored, not the raw floats: a window sent
    # with fractional seconds inside one second (14:20:00.4 -> .7) passes a raw
    # end > start check but truncates to equal seconds, and the bridge would call
    # that row malformed and mark it posted without a word. Truncating first
    # refuses it at the door with a reason the caller can act on.
    start, end = int(start), int(end)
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
    return {"reason": reason, "from": start, "until": end}, ""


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


def expires(notice, stored) -> float:
    """When the row may go: the later of an hour past the window's end and
    DAY_SECONDS from its storing. The storing time is the row's own `since`,
    kept unchanged when the bridge marks it posted, so the rate limit can
    still be read from the rows once the windows are over."""
    return max(notice["until"] + KEEP_AFTER_SECONDS, stored + DAY_SECONDS)


def limit_refusal(stored, subject, now) -> str:
    """Why a NEW window may not be stored now, or "" to store it.

    `stored` is {subject: since} of the kind's unexpired rows. A window
    already stored (the same subject) is a quiet yes even at the limit:
    INSERT IGNORE keeps its posted flag. A new window waits MIN_GAP_SECONDS
    after the last storing and at most MAX_PER_DAY are stored in DAY_SECONDS;
    both are read from the rows, which live DAY_SECONDS from their storing.
    """
    if subject in stored:
        return ""
    recent = [since for since in stored.values() if since > now - DAY_SECONDS]
    if len(recent) >= MAX_PER_DAY:
        return "at most %d restart windows in 24 hours; try later" % MAX_PER_DAY
    if recent and now - max(recent) < MIN_GAP_SECONDS:
        return "a restart window was stored less than %d minutes ago; try later" % (
            MIN_GAP_SECONDS // 60
        )
    return ""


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
