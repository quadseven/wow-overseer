"""#4459: no planner asks for a crossing the realm has no room for."""

from fixproof import Probe, at_most
from fixprobes._sql import IN_WINDOW

# A boat or zeppelin asked for, by any planner: both verbs share the realm's cap.
_CROSSINGS = (
    "FROM overseer_command o WHERE (o.command LIKE 'cross-to-map %' "
    "OR o.command LIKE 'ride-to-stop %') AND " + IN_WINDOW + " "
)

PROBE = Probe(
    pr=4459,
    ticket=4454,
    what="crossings refused because the realm already runs all it allows",
    covers="every planner that asks for a boat (classquest.CrossSlots). A chance "
    "is a member that asked, not an ask: the fix makes fewer asks. Whether as "
    "many still land is not read here",
    chances="SELECT MAX(o.id) AS id, o.target_name AS member, "
    "MAX(o.created_at) AS at " + _CROSSINGS + "GROUP BY o.target_name",
    effects="SELECT o.id, o.target_name AS member, o.created_at AS at "
    + _CROSSINGS
    + "AND o.result LIKE '%as many crossings as it allows%'",
    expect=at_most(24),
    hours=24,
    before_chances=91,
    before=250,
)
