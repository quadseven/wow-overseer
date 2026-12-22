"""#4461: no pass asks a hearth of a member standing at its bind."""

from fixproof import Probe, at_most
from fixprobes._sql import IN_WINDOW

# Every hearth asked in the window, whichever pass wrote it.
_HEARTHS = (
    "SELECT o.id, o.target_name AS member, o.created_at AS at "
    "FROM overseer_command o WHERE o.kind = 'hearth' AND " + IN_WINDOW
)

PROBE = Probe(
    pr=4461,
    ticket=4431,
    what="hearths of any pass refused because the member stands at its bind",
    covers="every writer of a hearth row (bridge._hearth_goes_nowhere) and every "
    "rung that plans one (guildjobs.stone_step); #4439's own rows count here "
    "too. One day of the week before the fix had none, so it reads two days",
    chances=_HEARTHS,
    effects=_HEARTHS
    + " AND o.result LIKE '%home is where the character already stands%'",
    expect=at_most(0),
    hours=48,
    before_chances=2320,
    before=33,
)
