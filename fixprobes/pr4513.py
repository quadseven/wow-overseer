"""#4513: no member is walked to a class quest giver of the other side."""

from fixproof import Probe, at_most
from fixprobes._sql import CREATURE_WALKS, TO_THE_OTHER_SIDE

# The class quest walks to a creature that starts or ends a quest. A hunt walks
# to its target's spawn under the same source, and a target may be hostile.
_GIVER_WALKS = CREATURE_WALKS + (  # noqa: S608 - the probes' own constants
    " AND o.source LIKE 'guildjobs:classquest-walk:%' "
    "AND (EXISTS (SELECT 1 FROM acore_world.creature_queststarter s "
    "WHERE s.id = cr.id) OR EXISTS (SELECT 1 "
    "FROM acore_world.creature_questender e WHERE e.id = cr.id))"
)

PROBE = Probe(
    pr=4513,
    ticket=4506,
    what="class quest walks to a giver of the other side",
    covers="the giver or ender a guild member's class quest walks to "
    "(classquest.own_side). A quest target that itself starts or ends some quest "
    "counts as a giver here",
    chances=_GIVER_WALKS,
    effects=_GIVER_WALKS + TO_THE_OTHER_SIDE,
    expect=at_most(0),
    hours=24,
    before_chances=138,
    before=12,
)
