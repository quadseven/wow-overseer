"""#4444: more seats reach the giver and take the quest."""

from fixproof import Probe, at_least
from fixprobes._sql import members

PROBE = Probe(
    pr=4444,
    ticket=4092,
    what="seats that took or handed in the attunement quest at its giver",
    covers="the walk a seat starts when its own step is refused "
    "(guildjobs.attune_instead), by its outcome; the rows do not say which rung "
    "sent the seat, so #4442's walks count here too. Two other faults lower the "
    "count, and neither is the walk's: a bridge restart drops the ask at the end "
    "of a walk, so a seat arrives and is asked nothing (#4458), and a seat can "
    "lose the quest after taking it until the module's fix is on the realm",
    chances=members("attune-walk"),
    effects=members(
        "attune",
        'AND (o.result LIKE \'%"outcome":"taken"%\' '
        'OR o.result LIKE \'%"outcome":"handed in"%\')',
    ),
    expect=at_least(8),
    hours=24,
    before_chances=11,
    before=6,
)
