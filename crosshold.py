"""A crossing that ran out of time waits, longer each time (#4400).

The realm runs two crossings at once, and the module ends one that has not landed
after 30 minutes. The member is where it was, and that crossing took half an hour of
one of the two. The row ends `unchanged`, which no clock counted as a failure: the
same members asked for the same ride again and again, whichever planner had them.

The hold is per member and command, so per destination. Every planner reads it with
the count of free crossings (classquest.CrossSlots), and the bridge asks it again
before it writes any crossing (bridge._retry_held).
"""

from __future__ import annotations

import time

# The module's words for a crossing it ended at its time limit.
TIMED_OUT = "the crossing took longer than it is allowed"
# This many with no landing between them are held; each one after doubles the wait,
# up to the ceiling. A crossing turned down in between (the realm was full, the
# member in a fight) or cut short by a death does not start the count again: it says
# nothing for the ride, and in the recorded day such rows lie between most timeouts.
HELD_AFTER = 2
FIRST_HOURS = 3
MOST_HOURS = 24
# How far back the rows are read: past the last HELD_AFTER + 3 tries of a member
# held at the ceiling, so its count does not fall back.
READ_DAYS = 5


def hours(tries) -> int:
    """How long a crossing waits after `tries` timeouts with no landing
    between them; 0 for none."""
    if int(tries) < HELD_AFTER:
        return 0
    return min(MOST_HOURS, FIRST_HOURS * 2 ** (int(tries) - HELD_AFTER))


def holds(rows, now) -> dict:
    """(name, command) -> the log line of each crossing held at `now`, from the
    landed and the timed-out crossing rows (`status`, `detail`, `ended` in epoch
    seconds). A landing clears every count of its member: it stands elsewhere."""
    tries: dict = {}
    for r in sorted(rows or (), key=lambda r: (float(r["ended"]), int(r["id"]))):
        name = str(r["target_name"])
        if r["status"] == "applied":
            for key in [k for k in tries if k[0] == name]:
                del tries[key]
        elif str(r["detail"] or "") == TIMED_OUT:
            count, _ended = tries.get((name, r["command"]), (0, 0))
            tries[name, r["command"]] = (count + 1, float(r["ended"]))
    return {
        key: _line(*key, count, ended)
        for key, (count, ended) in tries.items()
        if now < ended + hours(count) * 3600
    }


def _line(name, command, count, ended) -> str:
    """One sentence whatever the minute, so it is logged once per hold."""
    until = time.gmtime(ended + hours(count) * 3600)
    return (
        "%s's crossing (%s) ran out of time %d times with no landing between; it "
        "waits %d hours, until %s UTC"
        % (name, command, count, hours(count), time.strftime("%d %H:%M", until))
    )
