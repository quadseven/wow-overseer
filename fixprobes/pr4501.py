"""#4501: a member whose training walk has ended is free for the other guild passes."""

from fixproof import Probe, at_least
from fixprobes._sql import IN_WINDOW

# The class trainer walks and crossings that were over in less than a minute, found
# by (kind, status, updated_at). The last 45 minutes are left out: what follows them
# has not had its time yet.
_SHORT = (
    "SELECT o.id, o.target_name AS member, o.created_at AS at "
    "FROM overseer_command o WHERE o.kind IN ('cast', 'job') "
    "AND o.status IN ('error', 'unchanged', 'applied') "
    "AND o.updated_at >= FROM_UNIXTIME({since}) AND " + IN_WINDOW + " "
    "AND o.created_at < FROM_UNIXTIME({until}) - INTERVAL 45 MINUTE "
    "AND (o.source LIKE 'guildtrain:%' OR o.source LIKE 'guildjobs:train-cross:%') "
    "AND UNIX_TIMESTAMP(o.updated_at) - UNIX_TIMESTAMP(o.created_at) < 60 "
)
# A walk another guild pass gave the member inside the 45 minutes its entry used to
# stand. The questers' own pass never read the register, so its walks say nothing.
# Read by member through (target_name, created_at).
_WALKED_AGAIN = (
    "AND EXISTS (SELECT 1 FROM overseer_command x "
    "WHERE x.target_name = o.target_name AND x.created_at > o.updated_at "
    "AND x.created_at < o.created_at + INTERVAL 45 MINUTE "
    "AND x.command LIKE 'walk-to-%' AND x.source LIKE 'guild%' "
    "AND x.source NOT LIKE 'guildtrain%' "
    "AND x.source NOT LIKE 'guildjobs:quester%')"
)

PROBE = Probe(
    pr=4501,
    ticket=4486,
    what="short training walks after which another guild pass walked the member",
    covers="Bridge._start_train_walk, which now ends its entry with its row. A "
    "chance is a class trainer walk or crossing over in less than a minute. Whether "
    "the member learns anything is not read here",
    chances=_SHORT,
    effects=_SHORT + _WALKED_AGAIN,
    expect=at_least(15),
    hours=24,
    before_chances=177,
    before=3,
)
