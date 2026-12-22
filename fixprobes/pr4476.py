"""#4476: a crossing for a finished quest walks on to the hand-in when it lands."""

from fixproof import Probe, at_least
from fixprobes._sql import rows

PROBE = Probe(
    pr=4476,
    ticket=4400,
    what="walks to a class quest's ender written within a minute of the landing",
    covers="the walk a landed crossing for a finished class quest goes on to "
    "(guildjobs._landing_rows); a walk a later pass plans comes after the minute",
    chances=rows("classquest-cross", "AND o.status = 'applied'"),
    effects=rows(
        "classquest-walk",
        "AND EXISTS (SELECT 1 FROM overseer_command x WHERE x.source = "
        "CONCAT('guildjobs:classquest-cross:', o.target_name) "
        "AND x.status = 'applied' "
        "AND x.created_at >= o.created_at - INTERVAL 45 MINUTE "
        "AND x.created_at < o.created_at "
        "AND x.updated_at >= o.created_at - INTERVAL 1 MINUTE "
        "AND x.updated_at <= o.created_at)",
    ),
    expect=at_least(2),
    hours=24,
    before_chances=30,
    before=0,
)
