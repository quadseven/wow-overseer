"""#4445: a complete class quest past the classic cap is handed in."""

from fixproof import Probe, at_least
from fixprobes._sql import rows

PROBE = Probe(
    pr=4445,
    ticket=4400,
    what="class quests past the classic level cap that a seat handed in",
    covers="the hand-in of a complete late class quest (classquest.handins over "
    "Book.late); a class quest inside the cap is left out",
    chances="SELECT q.quest AS id, c.name AS member, NOW() AS at "
    "FROM characters c JOIN character_queststatus q ON q.guid = c.guid "
    "JOIN acore_world.quest_template t ON t.ID = q.quest "
    "JOIN acore_world.quest_template_addon a ON a.ID = q.quest "
    "WHERE c.name IN (SELECT s.name COLLATE utf8mb4_bin FROM overseer_raid_seat s) "
    "AND q.status = 1 AND a.AllowableClasses <> 0 "
    "AND t.MinLevel BETWEEN 46 AND 60",
    effects=rows(
        "classquest",
        'AND o.result LIKE \'%"outcome":"handed in"%\' '
        "AND CAST(SUBSTRING_INDEX(o.command, 'turnin quest:', -1) AS UNSIGNED) "
        "IN (SELECT t.ID FROM acore_world.quest_template t "
        "JOIN acore_world.quest_template_addon a ON a.ID = t.ID "
        "WHERE a.AllowableClasses <> 0 AND t.MinLevel BETWEEN 46 AND 60)",
    ),
    expect=at_least(1),
    hours=24,
    before_chances=9,
    before=0,
)
