"""#4464: a guild job's walk gets its next row when a restart cuts it."""

from fixproof import Probe, at_most
from fixprobes._sql import IN_WINDOW

# Walks that arrived and have a row to be written after them, of the kinds whose
# next row all but always follows when no restart cuts the walk (#4458). A walk
# that arrived under five minutes before the end of the window is not judged yet.
# The database keeps no list of restarts, so a walk no restart cut counts here too.
#
# LEAD reads the window once: asked per walk, the next row took over the pass's
# time limit.
_ARRIVED = (
    "FROM (SELECT o.id, o.target_name AS member, o.created_at AS at, "
    "o.updated_at AS ended, "
    "(o.command LIKE 'walk-to-%' AND o.status = 'applied' "
    'AND o.result LIKE \'%"outcome":"arrived"%\') AS arrived, '
    "LEAD(o.created_at) OVER job AS next_at, "
    "LEAD(o.command) OVER job AS next_command "
    "FROM overseer_command o WHERE "
    + IN_WINDOW
    + " AND (o.source LIKE 'guildjobs:attune%' "
    "OR o.source LIKE 'guildjobs:classquest%' "
    "OR o.source LIKE 'guildjobs:seat-bank%' "
    "OR o.source LIKE 'guildjobs:collect%' "
    "OR o.source LIKE 'guildjobs:supply:%') "
    "WINDOW job AS (PARTITION BY REPLACE(o.source, '-walk:', ':') ORDER BY o.id)"
    ") w WHERE w.arrived = 1 "
    "AND w.ended < FROM_UNIXTIME({until}) - INTERVAL 5 MINUTE "
)
_ARRIVED_WALKS = "SELECT w.id, w.member, w.at " + _ARRIVED
_NO_NEXT_ROW = (
    "AND (w.next_at IS NULL OR w.next_command LIKE 'walk-to-%' "
    "OR w.next_at > w.ended + INTERVAL 5 MINUTE)"
)

PROBE = Probe(
    pr=4464,
    ticket=4458,
    what="guild job walks that arrived and got no next row",
    covers="the walks a restart cut (jobwalks.py, bridge._resume_job_walks); the "
    "few a step gives up on with no restart in the way count here too, so the "
    "fault falls and does not vanish. Few deploys in the window also lower it: "
    "read it with the query by deploy in the pull request",
    chances=_ARRIVED_WALKS,
    effects=_ARRIVED_WALKS + _NO_NEXT_ROW,
    expect=at_most(5),
    hours=72,
    before_chances=420,
    before=19,
)
