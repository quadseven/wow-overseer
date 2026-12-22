"""#4509: no member is walked to a banker of the other side."""

from fixproof import Probe, at_most
from fixprobes._sql import IN_WINDOW

# The walks of both passes that send a member to a banker, with the banker's
# faction template beside the member's race.
_BANK_WALKS = (
    "SELECT o.id, o.target_name AS member, o.created_at AS at "
    "FROM overseer_command o "
    "JOIN characters c ON c.name = o.target_name "
    "JOIN acore_world.creature cr ON cr.guid = CAST(SUBSTRING_INDEX("
    "o.command, 'walk-to-spawn creature:', -1) AS UNSIGNED) "
    "JOIN acore_world.creature_template ct ON ct.entry = cr.id "
    "JOIN acore_world.factiontemplate_dbc f ON f.ID = ct.faction "
    "WHERE (o.source LIKE 'guildjobs:seat-bank-walk:%' "
    "OR o.source LIKE 'guildjobs:quester-sell-bank-walk:%') AND " + IN_WINDOW
)

PROBE = Probe(
    pr=4509,
    ticket=4506,
    what="walks to a banker of the other side",
    covers="the banker a guild member or a quester short of room is sent to "
    "(seatbags.nearest_banker). The bag and reagent vendors of a family's errand "
    "are aims, not command rows, and are not read here",
    chances=_BANK_WALKS,
    effects=_BANK_WALKS + " AND (f.EnemyGroup & "
    "CASE WHEN c.race IN (1, 3, 4, 7, 11) THEN 2 ELSE 4 END) <> 0",
    expect=at_most(0),
    hours=24,
    before_chances=234,
    before=59,
)
