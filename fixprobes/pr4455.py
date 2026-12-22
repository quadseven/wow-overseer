"""#4455: a member whose class crossing is given up gets the rung below."""

from fixproof import Probe, at_least

# A class crossing the retry gate gave up on: the member's fifth error in a row,
# at the realm's crossing cap. The three days before the window hold the four
# rows ahead of its first ones.
_GIVEN_UP = (
    "SELECT h.id, h.member, h.at FROM ("
    "SELECT o.id, o.target_name AS member, o.created_at AS at, o.result, "
    "SUM(o.status = 'error') OVER (PARTITION BY o.target_name ORDER BY o.id "
    "ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS errors "
    "FROM overseer_command o "
    "WHERE o.source LIKE 'guildjobs:classquest-cross:%' "
    "AND o.created_at >= FROM_UNIXTIME({since}) - INTERVAL 72 HOUR "
    "AND o.created_at < FROM_UNIXTIME({until})) h "
    "WHERE h.errors = 5 AND h.at >= FROM_UNIXTIME({since}) "
    "AND h.result LIKE '%as many crossings as it allows%'"
)
_JOB_WITHIN_THREE_HOURS = (
    " AND EXISTS (SELECT 1 FROM overseer_command j "
    "WHERE j.target_name = h.member AND j.created_at > h.at "
    "AND j.created_at < h.at + INTERVAL 3 HOUR "
    "AND (j.source LIKE 'guildjobs:hearth:%' "
    "OR j.source LIKE 'guildjobs:seat-bank-walk:%' "
    "OR j.source LIKE 'guildjobs:seat-sell-walk:%' "
    "OR j.source LIKE 'guildjobs:seat-destroy:%' "
    "OR j.source LIKE 'guildjobs:sell-walk:%' "
    "OR j.source LIKE 'guildjobs:collect-walk:%' "
    "OR j.source LIKE 'guildjobs:post-walk:%'))"
)

PROBE = Probe(
    pr=4455,
    ticket=4431,
    what="held class crossings whose member got a hearth, bag, sale or post job "
    "in the next three hours",
    covers="the rung below a held class step (guildjobs.below_class_instead). "
    "Other rungs hearth a held member too, which is the 9 from before; #4465's "
    "steps count here as well. #4459 ends most of these refusals, so once it is "
    "live this can run out of chances",
    chances=_GIVEN_UP,
    effects=_GIVEN_UP + _JOB_WITHIN_THREE_HOURS,
    expect=at_least(15),
    hours=24,
    before_chances=56,
    before=9,
)
