"""#4462: a guild is not sent back to a door it has just lost twice."""

from fixproof import Probe, at_most

# A guild run a member's ask chose (guildsocial) that got inside in the window.
_ASKED_RUNS = (
    "SELECT r.id, r.proposer AS member, r.created_at AS at FROM overseer_guild_run r "
    "WHERE r.dungeon_by = 'ask' AND r.outcome IN "
    "('cleared', 'wiped', 'abandoned', 'timed out', 'stalled') "
    "AND r.created_at >= FROM_UNIXTIME({since}) "
    "AND r.created_at < FROM_UNIXTIME({until}) "
)
_COSTLY = (
    "%s.outcome IN ('wiped', 'abandoned', 'timed out', 'stalled') AND %s.deaths >= 5 "
)
# The same guild's costly losses at the same door, over when `r` was formed.
_LOST_BEFORE = (
    "FROM overseer_guild_run p WHERE p.guild = r.guild AND p.keyword = r.keyword AND "
    + _COSTLY % ("p", "p")
    + "AND p.ended_at <= r.created_at "
)
_LAST_CLEAR = (
    "COALESCE((SELECT MAX(c.ended_at) FROM overseer_guild_run c "
    "WHERE c.guild = r.guild AND c.keyword = r.keyword AND c.outcome = 'cleared' "
    "AND c.ended_at <= r.created_at), FROM_UNIXTIME(0))"
)
# The rule of guildrun.guild_doors, in SQL: two in a row since the last clear and
# within the week, the later one under 12 hours old.
_DOOR_SHOULD_REST = (
    "AND EXISTS (SELECT 1 "
    + _LOST_BEFORE
    + "AND p.ended_at > r.created_at - INTERVAL 12 HOUR) "
    + "AND (SELECT COUNT(*) "
    + _LOST_BEFORE
    + "AND p.ended_at > r.created_at - INTERVAL 168 HOUR AND p.ended_at > "
    + _LAST_CLEAR
    + ") >= 2"
)

PROBE = Probe(
    pr=4462,
    ticket=4457,
    what="guild runs lost at 5 deaths or more in a door that should rest",
    covers="the doors a guild's members may ask for (guildsocial._rests), by the "
    "runs that came of the asks; a guild with no other door still goes, and an "
    "ask open when the rest began still forms, so a few are expected. A changed "
    "dungeon module ends a rest that this SELECT still counts",
    chances=_ASKED_RUNS,
    effects=_ASKED_RUNS + "AND " + _COSTLY % ("r", "r") + _DOOR_SHOULD_REST,
    expect=at_most(6),
    hours=48,
    before_chances=158,
    before=27,
)
