"""#4477: a crossing that ends goes at once to a finished class quest that waits."""

from fixproof import Probe, at_least
from fixprobes._sql import rows

# The boat was given: a crossing turned down ends within the minute.
_RAN = "AND {row}.updated_at > {row}.created_at + INTERVAL 1 MINUTE "

PROBE = Probe(
    pr=4477,
    ticket=4400,
    what="class quest crossings started within 3 minutes of another one's end",
    covers="the waiting list of finished class quests (boatqueue.py): the passes "
    "that serve it run every 2 minutes, a guild job pass up to an hour apart. The "
    "rows do not say whether a crossing's quest was finished, so one for an "
    "unfinished quest counts too",
    chances=rows("classquest-cross", _RAN.format(row="o")),
    effects=rows(
        "classquest-cross",
        _RAN.format(row="o")
        + "AND EXISTS (SELECT 1 FROM overseer_command x WHERE x.id <> o.id "
        "AND x.created_at >= o.created_at - INTERVAL 45 MINUTE "
        "AND x.created_at < o.created_at "
        "AND (x.command LIKE 'cross-to-map %' OR x.command LIKE 'ride-to-stop %') "
        + _RAN.format(row="x")
        + "AND x.updated_at >= o.created_at - INTERVAL 3 MINUTE "
        "AND x.updated_at <= o.created_at)",
    ),
    expect=at_least(30),
    hours=24,
    before_chances=58,
    before=19,
)
