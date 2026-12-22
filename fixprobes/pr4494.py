"""#4494: no strategy command goes to a member under a hold."""

from fixproof import Probe, at_most
from fixprobes._sql import IN_WINDOW

# The commands on which the bot module saves the member's whole list. Both these
# and the rows that hold are found by (kind, status, updated_at) and then joined,
# because a look at each member's rows ran past the read limit. No row is updated
# before it is made.
_SENT = (
    "SELECT {distinct}o.id, o.target_name AS member, o.created_at AS at "
    "FROM overseer_command o {holds}WHERE o.kind = 'bot' "
    "AND o.status IN ('applied', 'unchanged', 'error') "
    "AND o.updated_at >= FROM_UNIXTIME({since}) "
    "AND (o.command LIKE 'nc %' OR o.command LIKE 'co %') "
    "AND o.source NOT LIKE 'discord:%' AND o.source NOT LIKE 'web:%' "
    "AND o.source <> 'overseer:guildgather' "
    "AND " + IN_WINDOW + " "
)
# strategyhold.py's rows, under way when the command was written or ended less than a
# minute before: an arrived walk keeps its hold for two.
_HOLDS = (
    "JOIN (SELECT DISTINCT id, target_name, created_at, updated_at FROM overseer_command "
    "WHERE kind IN ('buy', 'cast', 'conjure', 'hearth', 'job', 'mail', 'quest', 'summon') "
    "AND status IN ('verifying', 'applied', 'unchanged', 'error') "
    "AND updated_at >= FROM_UNIXTIME({since}) - INTERVAL 1 MINUTE "
    "AND (kind IN ('cast', 'conjure', 'hearth', 'quest', 'summon') "
    "OR command LIKE 'walk-to-%' OR command LIKE 'cross-to-map%' "
    "OR command LIKE 'ride-to-stop%' OR command LIKE 'hunt-spawn%')) x "
    "ON x.target_name = o.target_name AND x.id < o.id "
    "AND x.created_at < o.created_at AND x.updated_at > o.created_at - INTERVAL 1 MINUTE "
)

PROBE = Probe(
    pr=4494,
    ticket=4490,
    what="strategy commands sent within a minute of a row that holds the member",
    covers="Bridge's one writer of strategy commands (_insert_command). A person's "
    "order is left out, and so are the gathering pass's commands, which #4493 all but "
    "ended. Not read here: the holds no row places, after a death above all, and "
    "whether a saved list was lost",
    chances=_SENT.replace("{distinct}", "").replace("{holds}", ""),
    effects=_SENT.replace("{distinct}", "DISTINCT ").replace("{holds}", _HOLDS),
    expect=at_most(0),
    hours=24,
    before_chances=2638,
    before=12,
)
