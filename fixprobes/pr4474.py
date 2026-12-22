"""#4474: a hand-in asks bag room only for the items the quest gives."""

from fixproof import Probe, at_least
from fixprobes._sql import rows

# A class quest whose reward holds no item, fixed or to choose. The world fills
# both lists from the first column on, so an empty first column is an empty list.
# Joined into the SQL below as this file's own literal (S608 does not apply).
NO_ITEM = "a.AllowableClasses <> 0 AND t.RewardItem1 = 0 AND t.RewardChoiceItemID1 = 0"

PROBE = Probe(
    pr=4474,
    ticket=4400,
    what="class quests with no item in the reward that a raid seat handed in",
    covers="a seat's hand-in of a class quest that gives no item "
    "(guildjobs.class_room_needed), at any level; a quest that gives an item, "
    "which still asks for a free slot, is left out",
    chances="SELECT q.quest AS id, c.name AS member, NOW() AS at "  # noqa: S608
    "FROM characters c JOIN character_queststatus q ON q.guid = c.guid "
    "JOIN acore_world.quest_template t ON t.ID = q.quest "
    "JOIN acore_world.quest_template_addon a ON a.ID = q.quest "
    "WHERE c.name IN (SELECT s.name COLLATE utf8mb4_bin FROM overseer_raid_seat s) "
    "AND q.status = 1 AND " + NO_ITEM,
    effects=rows(
        "classquest",
        'AND o.result LIKE \'%"outcome":"handed in"%\' '  # noqa: S608
        "AND o.target_name IN (SELECT s.name COLLATE utf8mb4_0900_ai_ci "
        "FROM overseer_raid_seat s) "
        "AND CAST(SUBSTRING_INDEX(o.command, 'turnin quest:', -1) AS UNSIGNED) "
        "IN (SELECT t.ID FROM acore_world.quest_template t "
        "JOIN acore_world.quest_template_addon a ON a.ID = t.ID "
        "WHERE " + NO_ITEM + ")",
    ),
    expect=at_least(1),
    hours=24,
    before_chances=9,
    before=0,
)
