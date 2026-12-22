"""#4465: a pass starts more than the four steps every job shares."""

from fixproof import Probe, at_least

# The guild jobs passes (one guild, one minute) and the members each started on
# the jobs that share guildjobs.STEPS_PER_GUILD; a HAVING says how many.
_SHARED_JOBS_STARTED = (
    "SELECT MIN(o.id) AS id, MIN(o.target_name) AS member, "
    "MIN(o.created_at) AS at FROM overseer_command o "
    "JOIN characters c ON c.name = o.target_name "
    "JOIN guild_member g ON g.guid = c.guid "
    "WHERE (o.source LIKE 'guildjobs:seat-bank-walk:%' "
    "OR o.source LIKE 'guildjobs:seat-sell-walk:%' "
    "OR o.source LIKE 'guildjobs:seat-destroy:%' "
    "OR o.source LIKE 'guildjobs:sell-walk:%' "
    "OR o.source LIKE 'guildjobs:collect-walk:%' "
    "OR o.source LIKE 'guildjobs:post-walk:%' "
    "OR o.source LIKE 'guildjobs:bag-walk:%' "
    "OR o.source LIKE 'guildjobs:farm:%' "
    "OR o.source LIKE 'guildjobs:door:%' "
    "OR o.source LIKE 'guildjobs:riding:%' "
    "OR o.source LIKE 'guildjobs:attune-cross:%') "
    "AND o.created_at >= FROM_UNIXTIME({since}) "
    "AND o.created_at < FROM_UNIXTIME({until}) "
    "GROUP BY g.guildid, FLOOR(UNIX_TIMESTAMP(o.created_at) / 60) "
)

PROBE = Probe(
    pr=4465,
    ticket=4431,
    what="passes that started a fifth step or more on the shared jobs",
    covers="the allowance of members standing still behind a held class step "
    "(guildjobs.STANDING_STEPS_PER_GUILD): the shared jobs alone stop at four, "
    "so #4455 cannot make a fifth",
    chances=_SHARED_JOBS_STARTED + "HAVING COUNT(DISTINCT o.target_name) >= 4",
    effects=_SHARED_JOBS_STARTED + "HAVING COUNT(DISTINCT o.target_name) >= 5",
    expect=at_least(3),
    hours=24,
    before_chances=28,
    before=0,
)
