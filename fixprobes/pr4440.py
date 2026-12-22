"""#4440: a stack refused for good is not asked again."""

from fixproof import Probe, at_most
from fixprobes._sql import COMMANDS, IN_WINDOW, rows

_REFUSED_FOR_GOOD = 'AND o.result LIKE \'%"retry":"never"%\''
# The planner reads a day of rows (bridge._JOB_RECENT_SQL), so a refusal older
# than that is asked again by design. Twenty hours keeps clear of the edge. The
# source names the member, so matching it keeps the read on its index.
_ASKED_AGAIN = (
    "AND EXISTS (SELECT 1 FROM overseer_command a "
    "WHERE a.source = o.source AND a.command = o.command AND a.id < o.id "
    "AND a.created_at > o.created_at - INTERVAL 20 HOUR "
    'AND a.result LIKE \'%"retry":"never"%\')'
)

PROBE = Probe(
    pr=4440,
    ticket=4431,
    what="seat destroys asked again after the world refused them for good",
    covers="the seat bag loop's destroy rung (guildjobs._seat_destroy_step)",
    chances="SELECT MAX(o.id) AS id, o.target_name AS member, "
    "MAX(o.created_at) AS at "
    + COMMANDS
    + "seat-destroy:%' AND "
    + IN_WINDOW
    + " "
    + _REFUSED_FOR_GOOD
    + " GROUP BY o.target_name, o.command",
    effects=rows("seat-destroy", _ASKED_AGAIN),
    expect=at_most(0),
    hours=12,
    before_chances=14,
    before=41,
)
