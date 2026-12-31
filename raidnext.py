"""A raid that is next in its family's queue keeps its people (#2571).

A family lent its tank or healer to a guild run whenever no queue row was
started, and the seats of a raid read as released once the last raid's rows were
old. So a raid order whose turn had come could wait an hour for its own healer
to come back from a guild run that began after it.

While a raid is next, no member of its family is lent and its seats are in no
new guild run: those its waiting order picked last, else those of the last raid
of that name. A run under way ends as it is.

THE HOLD HAS AN END. It stands for HOLD_SECONDS, then rests as long, and so on
until the order starts: a raid that cannot start must not keep the guild out of
its dungeons all day. It is read off the queue rows alone, from the moment the
raid became the next one, so a restart of the bridge neither ends nor renews it.
"""

import campaignqueue
import raidrun

HOLD_SECONDS = 90 * 60

ORDERS_SQL = (
    "SELECT q.id, q.family, q.position, q.keyword, q.status, q.source, "
    "TIMESTAMPDIFF(SECOND, q.created_at, NOW()) AS made_age, "
    "(SELECT TIMESTAMPDIFF(SECOND, MAX(d.finished_at), NOW()) "
    "FROM overseer_dungeon_queue d WHERE d.family = q.family) AS ended_age "
    "FROM overseer_dungeon_queue q WHERE q.status IN ('queued', 'active')"
)


def next_for(row: dict) -> int | None:
    """Seconds since this first row became the family's next one: since it was
    ordered or since the family's last order ended, whichever is later."""
    ages = [row.get("made_age"), row.get("ended_age")]
    known = [int(age) for age in ages if age is not None]
    return max(0, min(known)) if known else None


def holding(rows) -> dict:
    """family -> the raid keyword that holds its people now, off ORDERS_SQL."""
    out = {}
    for family, pending in campaignqueue.pending_by_family(list(rows or ())).items():
        if any(row.get("status") == campaignqueue.ACTIVE for row in pending):
            continue
        keyword = str(pending[0].get("keyword") or "")
        age = next_for(pending[0])
        if not raidrun.is_raid(keyword) or age is None:
            continue
        if (age // HOLD_SECONDS) % 2 == 0:
            out[family] = keyword
    return out


def seats(held: dict, seat_rows, picked: dict | None = None) -> frozenset:
    """Who the raids that hold keep. `picked` is family -> (keyword, names), the
    seats a waiting order chose on its last pass: they stand for the old ones.
    Without them it is the last raid of that name (guildrun.SEATED_SQL)."""
    out = set()
    for family, keyword in held.items():
        chosen_for, names = (picked or {}).get(family, ("", ()))
        out |= (
            set(names)
            if chosen_for == keyword and names
            else {
                str(row["name"])
                for row in seat_rows or ()
                if row.get("name")
                and str(row.get("family") or "") == family
                and str(row.get("keyword") or "") == keyword
            }
        )
    return frozenset(out)


def lines(held: dict, seat_rows, picked: dict | None = None) -> list:
    """One line per holding raid, with who is kept."""
    return [
        "%s's %s is next: its family is lent to no guild run, and in no new one are %s"
        % (
            family,
            raidrun.PLACES.get(keyword, keyword),
            ", ".join(sorted(seats({family: keyword}, seat_rows, picked)))
            or "no seats yet",
        )
        for family, keyword in sorted(held.items())
    ]
