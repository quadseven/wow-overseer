"""#4446: a party with a seeker reaches the Core Fragment."""

from fixproof import Probe, at_least

# Attunement to the Core is quest 7848 or 7487, one per faction.
#
# A guild run that got inside Blackrock Depths, once per raid seat in it that has
# the attunement quest or is done with it. `members` reads "Name:role:...,Name:".
_FRAGMENT_RUNS = (
    "SELECT r.id, c.name AS member, r.created_at AS at "
    "FROM overseer_guild_run r JOIN characters c "
    "ON CONCAT(',', r.members) LIKE CONCAT('%,', c.name, ':%') COLLATE utf8mb4_bin "
    "LEFT JOIN character_queststatus q "
    "ON q.guid = c.guid AND q.quest IN (7848, 7487) "
    "LEFT JOIN character_queststatus_rewarded w "
    "ON w.guid = c.guid AND w.quest IN (7848, 7487) "
    "WHERE r.keyword = 'blackrock-depths' AND r.seconds_inside > 0 "
    "AND r.created_at >= FROM_UNIXTIME({since}) "
    "AND r.created_at < FROM_UNIXTIME({until}) "
    "AND c.name IN (SELECT s.name COLLATE utf8mb4_bin FROM overseer_raid_seat s) "
)

PROBE = Probe(
    pr=4446,
    ticket=4101,
    what="runs whose attunement seeker now has the Core Fragment",
    covers="the door opener a Blackrock Depths party seats beside a seeker "
    "(guildsocial._with_opener), by its outcome; a run that never got inside is "
    "left out. That an opener was seated proves nothing: parties held a rogue "
    "who opens the gate before the fix too",
    chances=_FRAGMENT_RUNS + "AND (q.guid IS NOT NULL OR w.guid IS NOT NULL)",
    effects=_FRAGMENT_RUNS + "AND (q.status = 1 OR w.guid IS NOT NULL)",
    expect=at_least(1),
    hours=72,
    before_chances=3,
    before=0,
)
