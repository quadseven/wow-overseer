"""#4442: the walk to the attunement giver has its own allowance."""

from fixproof import Probe, at_least
from fixprobes._sql import members

PROBE = Probe(
    pr=4442,
    ticket=4092,
    what="seats sent to walk to the attunement giver",
    covers="the walk's own allowance (guildjobs.ATTUNE_STEPS_PER_GUILD); the "
    "boat to the giver's continent keeps the shared one and is left out",
    chances="SELECT c.guid AS id, c.name AS member, NOW() AS at FROM characters c "
    "WHERE c.name IN (SELECT s.name COLLATE utf8mb4_bin FROM overseer_raid_seat s) "
    "AND c.level >= 55 AND c.map = 0 "
    "AND NOT EXISTS (SELECT 1 FROM character_queststatus q "
    "WHERE q.guid = c.guid AND q.quest IN (7848, 7487)) "
    "AND NOT EXISTS (SELECT 1 FROM character_queststatus_rewarded r "
    "WHERE r.guid = c.guid AND r.quest IN (7848, 7487))",
    effects=members("attune-walk"),
    expect=at_least(13),
    hours=12,
    before_chances=25,
    before=9,
)
