"""#4487: a class walk refused for want of a way is not asked again on the spot."""

from fixproof import Probe, at_most
from fixprobes._sql import IN_WINDOW


def _start(row: str, axis: str) -> str:
    """Where a refused walk began, NULL when the answer is not JSON."""
    answer = row + ".result"
    path = "'$.%s'" % axis
    return "CASE WHEN JSON_VALID(%s) THEN JSON_EXTRACT(%s, %s) END" % (
        answer,
        answer,
        path,
    )


def _near(axis: str) -> str:
    return "ABS(%s - %s) <= 25" % (
        _start("o", "from." + axis),
        _start("x", "from." + axis),
    )


# The module's two sentences for a class walk with no trainer it can reach. The
# rows are found by (kind, status, updated_at); none is updated before it is made.
_NO_TRAINER = "%s.result LIKE '%%no trainer of this character''s class %%'"
_REFUSED = (
    "SELECT o.id, o.target_name AS member, o.created_at AS at "
    "FROM overseer_command o WHERE o.source LIKE 'guildtrain:%' "
    "AND o.kind = 'cast' AND o.status = 'error' "
    "AND o.updated_at >= FROM_UNIXTIME({since}) AND "
    + _NO_TRAINER % "o"
    + " AND "
    + IN_WINDOW
    + " "
)
# The same refusal in the day before it, at the same level, from the same map and
# at most 25 yards off on each axis, with no walk that went well between the two.
# Read by member through (source, created_at).
_ON_THE_SPOT = (
    "AND EXISTS (SELECT 1 FROM overseer_command x WHERE x.source = o.source "  # noqa: S608 - this file's constants
    "AND x.created_at > o.created_at - INTERVAL 24 HOUR "
    "AND x.created_at <= o.created_at AND x.id < o.id "
    "AND x.status = 'error' AND x.target_arg = o.target_arg "
    "AND " + _NO_TRAINER % "x" + " "
    "AND " + _start("x", "map") + " = " + _start("o", "map") + " "
    "AND " + " AND ".join(map(_near, "xyz")) + " "
    "AND NOT EXISTS (SELECT 1 FROM overseer_command y WHERE y.source = o.source "
    "AND y.created_at >= x.created_at AND y.created_at <= o.created_at "
    "AND y.id > x.id AND y.id < o.id AND y.status = 'applied'))"
)

PROBE = Probe(
    pr=4487,
    ticket=4483,
    what="class walks refused again where the member was refused inside a day",
    covers="who the training pass asks (classtrain.refused_here). The bridge holds "
    "a spot of 50 yards and this reads 25, because a member can move between the "
    "plan and the answer. A chance is a class walk refused for having no trainer it "
    "can reach. The refusal for the water around Teldrassil is not read here, nor is "
    "whether anybody learns",
    chances=_REFUSED,
    effects=_REFUSED + _ON_THE_SPOT,
    expect=at_most(0),
    hours=24,
    before_chances=96,
    before=69,
)
