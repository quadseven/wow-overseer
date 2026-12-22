"""#4480: a crossing that ran out of time twice in a row waits."""

from fixproof import Probe, at_most
from fixprobes._sql import IN_WINDOW

_TIMEOUTS = (
    "SELECT o.id, o.target_name AS member, o.created_at AS at "
    "FROM overseer_command o WHERE (o.command LIKE 'cross-to-map %' "
    "OR o.command LIKE 'ride-to-stop %') "
    "AND o.result LIKE '%the crossing took longer than it is allowed%' "
    "AND " + IN_WINDOW + " "
)
# Two or more timeouts of the same crossing in the day before it, the newest less
# than the shortest wait before it, and no landing among them: it began inside the
# wait. Read by member, a few hundred rows each.
_INSIDE_THE_WAIT = (
    "AND EXISTS (SELECT 1 FROM overseer_command x "
    "WHERE x.target_name = o.target_name AND x.id < o.id "
    "AND x.created_at >= o.created_at - INTERVAL 24 HOUR "
    "AND x.created_at < o.created_at "
    "AND (x.status = 'applied' AND (x.command LIKE 'cross-to-map %' "
    "OR x.command LIKE 'ride-to-stop %') "
    "OR x.command = o.command "
    "AND x.result LIKE '%the crossing took longer than it is allowed%') "
    "GROUP BY x.target_name "
    "HAVING SUM(x.status <> 'applied') >= 2 AND SUM(x.status = 'applied') = 0 "
    "AND MAX(x.updated_at) > o.created_at - INTERVAL 3 HOUR)"
)

PROBE = Probe(
    pr=4480,
    ticket=4400,
    what="crossings that ran out of time inside the wait two timeouts in a row start",
    covers="every planner that crosses (crosshold.holds, asked by "
    "Bridge._retry_held). A chance is a crossing that ran out of time",
    chances=_TIMEOUTS,
    effects=_TIMEOUTS + _INSIDE_THE_WAIT,
    expect=at_most(0),
    hours=24,
    before_chances=31,
    before=3,
)
