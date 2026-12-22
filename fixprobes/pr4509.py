"""#4509: no member is walked to a banker of the other side."""

from fixproof import Probe, at_most
from fixprobes._sql import CREATURE_WALKS, TO_THE_OTHER_SIDE

# The walks of both passes that send a member to a banker.
_BANK_WALKS = CREATURE_WALKS + (
    " AND (o.source LIKE 'guildjobs:seat-bank-walk:%' "
    "OR o.source LIKE 'guildjobs:quester-sell-bank-walk:%')"
)

PROBE = Probe(
    pr=4509,
    ticket=4506,
    what="walks to a banker of the other side",
    covers="the banker a guild member or a quester short of room is sent to "
    "(seatbags.nearest_banker). The bag and reagent vendors of a family's errand "
    "are aims, not command rows, and are not read here",
    chances=_BANK_WALKS,
    effects=_BANK_WALKS + TO_THE_OTHER_SIDE,
    expect=at_most(0),
    hours=24,
    before_chances=234,
    before=59,
)
