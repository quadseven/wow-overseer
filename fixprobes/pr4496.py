"""#4496: a member whose saved strategies a hold broke gets the right ones back."""

from fixproof import Probe, at_most

# The saved lists of the members outside the families, one row each. A list is a
# state and keeps no time of its own, so the window only frames the read.
_LISTS = (
    "SELECT p.guid AS id, c.name AS member, NOW() AS at "
    "FROM acore_playerbots.playerbots_db_store p JOIN characters c ON c.guid = p.guid "
    "WHERE p.`key` = 'nc' AND NOT EXISTS (SELECT 1 FROM overseer_roster r "
    "WHERE r.name = c.name) "
)
_BROKEN = (
    "AND (CONCAT(',', p.value, ',') NOT LIKE '%,+new rpg,%' "
    "OR CONCAT(',', p.value, ',') LIKE '%,+stay,%') "
    "AND FROM_UNIXTIME({since}) < FROM_UNIXTIME({until})"
)

PROBE = Probe(
    pr=4496,
    ticket=4490,
    what="saved strategy lists without new rpg, or with a stay, outside the families",
    covers="Bridge's mending pass (strategymend), and with it whether the gathering "
    "pass (#4493) and the guard on strategy commands still let a hold into a list. A "
    "member a person ordered to stand still counts here too; there was none. The "
    "families' lists are left out",
    chances=_LISTS,
    effects=_LISTS + _BROKEN,
    expect=at_most(2),
    hours=24,
    before_chances=19,
    before=15,
)
