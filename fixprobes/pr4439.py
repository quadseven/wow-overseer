"""#4439: no hearth is asked of a member standing at its bind."""

from fixproof import Probe, at_most
from fixprobes._sql import rows

# A member that died in the two hours before is on the death loop's path
# (guildjobs.death_loop_hearth), whose hearth is #4461's to prove.
_NO_DEATH = (
    "AND NOT EXISTS (SELECT 1 FROM overseer_death d "
    "WHERE d.character_name = o.target_name COLLATE utf8mb4_unicode_ci "
    "AND d.created_at >= FROM_UNIXTIME({since}) - INTERVAL 2 HOUR "
    "AND d.created_at BETWEEN o.created_at - INTERVAL 2 HOUR AND o.created_at)"
)

PROBE = Probe(
    pr=4439,
    ticket=4431,
    what="hearths refused because the member already stands at its bind",
    covers="the stood-still hearth (guildjobs.stood_still_step); a member that "
    "died in the two hours before is on the death loop's path and is left out",
    chances=rows("hearth", _NO_DEATH),
    effects=rows(
        "hearth",
        "AND o.result LIKE '%home is where the character already stands%' " + _NO_DEATH,
    ),
    expect=at_most(0),
    hours=12,
    before_chances=27,
    before=8,
)
