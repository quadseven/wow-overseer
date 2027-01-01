"""The shared acore_world quest reads (#3768).

questworld owns the quest SQL, the frozen facts those reads return, and the
spawn-eligibility helpers. classquest, questers and questcatalogue bind the
SQL names they already published, so a caller of classquest.QUESTS_SQL still
holds this module's string.

load(read, scope) takes the item ids a quest asks for and returns LootFacts,
the rows of the two loot reads as the driver returned them. An empty scope
reads nothing. The rows are not reshaped here: questcatalogue still builds
its own evidence from them, as it did before the move.

load_class_book and load_quester_world run the class-quest and quester world
reads. They return frozen facts, or None when the realm has no quest rows.
Character logs stay with the module that owns the character.
"""

from __future__ import annotations

from dataclasses import dataclass

# `chance` is the percent a direct creature loot row gives the item, 0 where the
# world does not say it per item (a reference group, a creature_questitem row,
# a loot group row): 0 means unknown, never "never drops".
# WHAT A QUEST NEEDS AND NO COLUMN OF IT NAMES: quest -> item entries. Call of Fire
# (1526) is fought with a Fire Sapta drunk; only the repeatable quest that refills it
# (1464) has it, as its reward. A character may own one, so a banked sapta makes the
# refill refused for ever while the hunt waits for it (#1447).
UNNAMED_ITEMS = {1526: (6636,)}

DROP_SQL = (
    "SELECT l.Item AS item, c.entry AS entry, l.Chance AS chance "
    "FROM acore_world.creature_loot_template l "
    "JOIN acore_world.creature_template c ON c.lootid = l.Entry WHERE l.Item IN ({ids}) "
    "UNION SELECT r.Item, c.entry, 0 FROM acore_world.creature_loot_template l "
    "JOIN acore_world.reference_loot_template r ON r.Entry = l.Reference "
    "JOIN acore_world.creature_template c ON c.lootid = l.Entry "
    "WHERE l.Reference <> 0 AND r.Item IN ({ids}) "
    # A quest-only drop can be listed in creature_questitem without an
    # ordinary loot-template row (Ghoul Rib for Ghoulish Effigy, #1931;
    # the same class the quester loot read fixed for quest 167).
    "UNION SELECT qi.ItemId AS item, c.entry AS entry, 0 "
    "FROM acore_world.creature_questitem qi "
    "JOIN acore_world.creature_template c ON c.entry = qi.CreatureEntry "
    "WHERE qi.ItemId IN ({ids})"
)
# Chests that hold an item: a required item with one of these is not
# "without a source" (#2735, #2736).
OBJECT_LOOT_SQL = (
    "SELECT DISTINCT l.Item AS item, g.entry AS entry "
    "FROM acore_world.gameobject_loot_template l "
    "JOIN acore_world.gameobject_template g ON g.type = 3 AND g.Data1 = l.Entry "
    "WHERE l.Item IN ({ids})"
)


@dataclass(frozen=True)
class LootFacts:
    """The creature drops and the chests that hold each item in scope."""

    drops: tuple = ()
    object_loot: tuple = ()


def load(read, scope) -> LootFacts:
    """Read drops and chests for `scope`, a collection of item ids.

    `read(sql)` returns rows. The ids go into each query sorted, de-duplicated
    and without zero, the same text the catalogue sent before the move."""
    ids = sorted({int(i) for i in scope} - {0})
    if not ids:
        return LootFacts()
    listed = ", ".join(map(str, ids))
    return LootFacts(
        drops=tuple(read(DROP_SQL.format(ids=listed)) or ()),
        object_loot=tuple(read(OBJECT_LOOT_SQL.format(ids=listed)) or ()),
    )


def _ids(values) -> str:
    """Integer ids for an IN list. Nothing to ask is the id 0, which matches none."""
    return ",".join(str(int(v)) for v in values) or "0"


def all_spawns_elite(spawns, elite_rank: int) -> bool:
    """True when every spawn is present and at least `elite_rank` (elite and up)."""
    spawns = list(spawns)
    return bool(spawns) and all(s.rank >= elite_rank for s in spawns)


def spawns_within_level(spawns, member_level, overlevel_max) -> tuple:
    """Spawns whose level is under the member's level plus `overlevel_max`.

    A spawn whose level the world does not give (0) is kept. The comparison
    is the one classquest.within_level has always used.
    """
    gap = int(member_level) + int(overlevel_max)
    return tuple(s for s in spawns if int(s.level) < gap)


_NPC_COLUMNS = "".join(
    "q.RequiredNpcOrGo%d AS npc%d, q.RequiredNpcOrGoCount%d AS npc_count%d, "
    % (i, i, i, i)
    for i in range(1, 5)
)
_ITEM_COLUMNS = "".join(
    "q.RequiredItemId%d AS item%d, q.RequiredItemCount%d AS item_count%d, "
    % (i, i, i, i)
    for i in range(1, 7)
)
# The item a quest hands over when it is taken: StartItem, and nothing else
# (Player::AddQuest -> GiveQuestSourceItem). ItemDrop1-4 are its source items:
# the quest uses them and takes them back when it is abandoned, never gives them.
_PROVIDED_COLUMNS = "q.StartItem AS provided0, " + "".join(
    "q.ItemDrop%d AS source%d, " % (i, i) for i in range(1, 5)
)
# The items a quest hands over when it is rewarded (RewardItem1-4): an item that
# starts a later quest of the chain is found here (#2297). A required
# item of another quest one of them hands over has a source (Quest.rewarded_by,
# #3469).
_REWARD_ITEM_COLUMNS = "".join(
    "q.RewardItem%d AS ritem%d, " % (i, i) for i in range(1, 5)
)
# The items a quest lets the member choose one of when it is rewarded.
_REWARD_CHOICE_COLUMNS = "".join(
    "q.RewardChoiceItemID%d AS choice%d, " % (i, i) for i in range(1, 7)
)

# Filled by bind_class_range from classquest's level and class constants.
CLASS_QUESTS_SQL = ""
LATE_CLASS_QUESTS_SQL = ""
ISLE_ORB_SQL = ""
# Filled by bind_quester_range from the questers' reach constants.
QUESTER_QUESTS_SQL = ""
TRIGGER_SPOTS_SQL = ""


def bind_class_range(
    *,
    sorts,
    masks,
    death_knight,
    max_death_knight_quest_level,
    max_quest_level,
    max_handin_level,
):
    """Build the class-quest selects. The integers are classquest's own constants.

    Returns (QUESTS_SQL, LATE_QUESTS_SQL), the same objects stored here.
    """
    global CLASS_QUESTS_SQL, LATE_CLASS_QUESTS_SQL
    # The columns and the class filter of every class quest read.
    # Built from the caller's integer constants only (S608 does not apply).
    class_quests = (
        "SELECT q.ID AS id, q.LogTitle AS title, q.QuestSortID AS sort, "  # noqa: S608  # caller integers only
        "q.MinLevel AS min_level, q.AllowableRaces AS races, "
        "COALESCE(a.AllowableClasses, 0) AS classes, "
        "COALESCE(a.PrevQuestID, 0) AS prev, "
        "COALESCE(a.NextQuestID, 0) AS next, "
        "COALESCE(a.ExclusiveGroup, 0) AS exclusive, q.RewardSpell AS reward, "
        "q.RewardDisplaySpell AS display, q.SuggestedGroupNum AS grp, "
        + _NPC_COLUMNS
        + _ITEM_COLUMNS
        + _PROVIDED_COLUMNS
        + _REWARD_ITEM_COLUMNS
        + _REWARD_CHOICE_COLUMNS
        + "0 AS pad FROM acore_world.quest_template q "
        "LEFT JOIN acore_world.quest_template_addon a ON a.ID = q.ID "
        "WHERE (a.AllowableClasses IN ("
        + masks
        + ") OR q.QuestSortID IN ("
        + sorts
        + ")) "
        "AND q.LogTitle NOT LIKE '<%%' "
        "AND q.LogTitle NOT LIKE 'NOT A QUEST%%' "
    )
    # Every class quest of the classic range, one row each.
    CLASS_QUESTS_SQL = (
        class_quests
        + "AND q.MinLevel <= CASE WHEN COALESCE(a.AllowableClasses, 0) = "
        + str(1 << (death_knight - 1))
        + " OR q.QuestSortID = -372 THEN "
        + str(max_death_knight_quest_level)
        + " ELSE "
        + str(max_quest_level)
        + " END"
    )
    # Every class quest past the classic range that a member at the level cap may
    # hold complete (Book.late). A death knight quest QUESTS_SQL already read is
    # left to it by `build`.
    LATE_CLASS_QUESTS_SQL = class_quests + "AND q.MinLevel BETWEEN %d AND %d" % (
        max_quest_level + 1,
        max_handin_level,
    )
    return CLASS_QUESTS_SQL, LATE_CLASS_QUESTS_SQL


def isle_orb_sql(entry: int) -> str:
    """The Undercity orb of this entry on the Eastern Kingdoms. Stored here too."""
    global ISLE_ORB_SQL
    # S608 is a false positive: `entry` is the fixed orb id, not outside text.
    ISLE_ORB_SQL = (
        "SELECT g.guid AS guid, g.id AS entry, g.map AS map_id, "  # noqa: S608  # fixed orb id
        "g.position_x AS x, g.position_y AS y, gt.name AS name, "
        "g.position_z AS z "
        "FROM acore_world.gameobject g "
        "JOIN acore_world.gameobject_template gt ON gt.entry = g.id "
        "WHERE g.id = %d AND g.map = 0" % entry
    )
    return ISLE_ORB_SQL


# The creatures that start and end each quest, with every spawn of them, and
# the creature's FactionGroup and EnemyGroup bits (factiontemplate_dbc, 0 when
# the template is not there): a giver of the other side, or one hostile to the
# member's side, offers it nothing (questers.hostile_givers, #1998). Each
# spawn's spawntimesecs is read too: a take refused at a giver that waits to
# respawn is held for the wait, not asked every pass through it
# (questers.take_held, #3906).
GIVERS_SQL = (
    "SELECT s.quest AS quest, 'start' AS role, c.guid AS guid, c.id AS entry, "
    "c.map AS map_id, c.position_x AS x, c.position_y AS y, ct.name AS name, "
    "c.position_z AS z, COALESCE(ft.FactionGroup, 0) AS faction_group, "
    "COALESCE(ft.EnemyGroup, 0) AS enemy_group, c.spawntimesecs AS respawn "
    "FROM acore_world.creature_queststarter s "
    "JOIN acore_world.creature c ON c.id = s.id "
    "JOIN acore_world.creature_template ct ON ct.entry = c.id "
    "LEFT JOIN acore_world.factiontemplate_dbc ft ON ft.ID = ct.faction "
    "WHERE s.quest IN ({quests}) "
    "UNION ALL "
    "SELECT e.quest, 'end', c.guid, c.id, c.map, c.position_x, c.position_y, ct.name, "
    "c.position_z, COALESCE(ft.FactionGroup, 0), COALESCE(ft.EnemyGroup, 0), "
    "c.spawntimesecs "
    "FROM acore_world.creature_questender e "
    "JOIN acore_world.creature c ON c.id = e.id "
    "JOIN acore_world.creature_template ct ON ct.entry = c.id "
    "LEFT JOIN acore_world.factiontemplate_dbc ft ON ft.ID = ct.faction "
    "WHERE e.quest IN ({quests})"
)

GAMEOBJECT_GIVERS_SQL = (
    "SELECT s.quest AS quest, 'start' AS role, g.guid AS guid, g.id AS entry, "
    "g.map AS map_id, g.position_x AS x, g.position_y AS y, gt.name AS name, "
    "g.position_z AS z, 0 AS faction_group, 0 AS enemy_group, 0 AS creature "
    "FROM acore_world.gameobject_queststarter s "
    "JOIN acore_world.gameobject g ON g.id = s.id "
    "JOIN acore_world.gameobject_template gt ON gt.entry = g.id "
    "WHERE s.quest IN ({quests})"
)

# The other end: a quest an object takes back (Call of Fire 1526 at the Brazier of
# the Dormant Flame, #4431). The class book reads both; the questers read their
# object enders with ENDERS_SQL.
GAMEOBJECT_ENDERS_SQL = GAMEOBJECT_GIVERS_SQL.replace(
    "'start' AS role", "'end' AS role"
).replace("gameobject_queststarter", "gameobject_questender")

# The other ways a quest starts: a gameobject offers it, or an item starts it
# when used. Neither has a verb, but the blocker names which one it is.
STARTERS_SQL = (
    "SELECT s.quest AS quest, 'gameobject' AS kind, s.id AS entry "
    "FROM acore_world.gameobject_queststarter s WHERE s.quest IN ({quests}) "
    "UNION ALL "
    "SELECT it.startquest, 'item', it.entry FROM acore_world.item_template it "
    "WHERE it.startquest IN ({quests})"
)

# What the world says a quest needs before it is offered: acore_world.conditions
# rows of SourceTypeOrReferenceId 19 (quest available), one ElseGroup per way in.
# The book models the rows that ask for a quest REWARDED (ConditionTypeOrReference
# 8, or 47 with state 64); see Quest.needs (#2297).
CONDITIONS_SQL = (
    "SELECT c.SourceEntry AS quest, c.ElseGroup AS grp, "
    "c.ConditionTypeOrReference AS kind, c.ConditionValue1 AS value1, "
    "c.ConditionValue2 AS value2, c.NegativeCondition AS negative "
    "FROM acore_world.conditions c "
    "WHERE c.SourceTypeOrReferenceId = 19 AND c.SourceEntry IN ({quests})"
)

# Reward spells a trainer teaches for coin: not a class quest's to give.
TRAINED_SQL = (
    "SELECT DISTINCT SpellId AS spell FROM acore_world.trainer_spell "
    "WHERE SpellId IN ({spells})"
)

# The items whose on-use spell is bound to named creatures, in either of the
# two ways a spell condition (source type 17) names them:
#   type 31 "object entry", value1 3 = a creature, on the spell's target
#     (value2 is the entry): the Taming Rods;
#   type 29 "near creature", on the caster, value3 0 = a living creature
#     (value1 is the entry): the Symbol of Life (6866, spell 8593), which may
#     be cast only within 40 yards of a Young Furbolg Shaman (17542), Henze
#     Faulk (6172) or Narm Faulk (6177), and whose spell hit is the credit
#     (smart_scripts 17542: "On Spellhit 'Symbol of Life' - Quest Credit").
# Read with type 31 only, the draenei Redemption (9600) had no use, and the
# member hunted the furbolg it should resurrect until the hunt stalled and it
# asked the guild for help (#781). A spell with no such row (a self cast, a
# spell focus, a corpse nearby) is not a use-item-on.
# `seeks`: the spell finds that creature itself, by an implicit target row (source
# type 13) over the same entry. It is used beside the creature and takes none.
# Some such spells have the implicit row alone (the blood elf paladin's two vessels),
# and the world has many more of them, so these are read for SEEKING_ITEMS only.
#
# USED BESIDE ITS CREATURE, NOT ON IT (#1447): the items let in. The module refuses
# to use one on a creature: "that item has no spell that takes a creature target".
# The others the world marks `seeks` are looked at one by one. The statement below
# names them as literals; a test holds the two equal.
#   6866   Symbol of Life, the paladin's Redemption of three races
#   24157  Shimmering Vessel, Claiming the Light (9684)
#   24184  Filled Shimmering Vessel, Redeeming the Dead (9685)
SEEKING_ITEMS = frozenset({6866, 24157, 24184})
USE_ITEMS_SQL = (
    "SELECT it.entry AS item, CASE c.ConditionTypeOrReference "
    "WHEN 31 THEN c.ConditionValue2 ELSE c.ConditionValue1 END AS target, "
    "EXISTS(SELECT 1 FROM acore_world.conditions s "
    "WHERE s.SourceTypeOrReferenceId = 13 AND s.SourceEntry = it.spellid_1 "
    "AND s.ConditionTypeOrReference = 31 AND s.ConditionValue1 = 3 "
    "AND s.NegativeCondition = 0 "
    "AND c.ConditionTypeOrReference = 29 "
    "AND s.ConditionValue2 = c.ConditionValue1) AS seeks "
    "FROM acore_world.item_template it "
    "JOIN acore_world.conditions c ON c.SourceTypeOrReferenceId = 17 "
    "AND c.SourceEntry = it.spellid_1 AND c.NegativeCondition = 0 "
    "AND ((c.ConditionTypeOrReference = 31 AND c.ConditionValue1 = 3 "
    "AND c.ConditionTarget = 1) OR (c.ConditionTypeOrReference = 29 "
    "AND c.ConditionTarget = 0 AND c.ConditionValue3 = 0)) "
    "WHERE it.spelltrigger_1 = 0 AND it.entry IN ({items}) "
    "UNION SELECT it.entry, s.ConditionValue2, 1 "
    "FROM acore_world.item_template it "
    "JOIN acore_world.conditions s ON s.SourceTypeOrReferenceId = 13 "
    "AND s.SourceEntry = it.spellid_1 AND s.NegativeCondition = 0 "
    "AND s.ConditionTypeOrReference = 31 AND s.ConditionValue1 = 3 "
    "WHERE it.spelltrigger_1 = 0 AND it.entry IN ({items}) "
    "AND it.entry IN (6866, 24157, 24184)"
)

# The spell-focus gameobjects (type 8) of the foci the caller names.
FOCUS_OBJECTS_SQL = (
    "SELECT g.Data0 AS focus, g.entry AS entry FROM acore_world.gameobject_template g "
    "WHERE g.type = 8 AND g.Data0 IN ({focus})"
)

# The goobers (gameobject type 10) whose use summons an objective creature, with
# the creature's rank (THE TARGET IS SUMMONED): the goober's event (Data2) runs
# an event_scripts row that summons it (command 10, datalong the entry), or its
# smart script does when the goober is activated (source type 1, event 70 with
# loot state 2), by a summon (action 12) or a timed action list (action 80,
# source type 9) holding one. GameObject::Use runs both for a CMSG_GAMEOBJ_USE,
# the packet `use-gameobject` sends.
SUMMONERS_SQL = (
    "SELECT e.datalong AS creature, g.entry AS entry, ct.`rank` AS `rank` "
    "FROM acore_world.event_scripts e "
    "JOIN acore_world.gameobject_template g ON g.type = 10 AND g.Data2 = e.id "
    "JOIN acore_world.creature_template ct ON ct.entry = e.datalong "
    "WHERE e.command = 10 AND e.datalong IN ({entries}) "
    "UNION "
    "SELECT s.action_param1, g.entry, ct.`rank` FROM acore_world.smart_scripts s "
    "JOIN acore_world.gameobject_template g ON g.type = 10 AND g.entry = s.entryorguid "
    "JOIN acore_world.creature_template ct ON ct.entry = s.action_param1 "
    "WHERE s.source_type = 1 AND s.event_type = 70 AND s.event_param1 = 2 "
    "AND s.action_type = 12 AND s.action_param1 IN ({entries}) "
    "UNION "
    "SELECT a.action_param1, g.entry, ct.`rank` FROM acore_world.smart_scripts s "
    "JOIN acore_world.gameobject_template g ON g.type = 10 AND g.entry = s.entryorguid "
    "JOIN acore_world.smart_scripts a ON a.source_type = 9 "
    "AND a.entryorguid = s.action_param1 AND a.action_type = 12 "
    "JOIN acore_world.creature_template ct ON ct.entry = a.action_param1 "
    "WHERE s.source_type = 1 AND s.event_type = 70 AND s.event_param1 = 2 "
    "AND s.action_type = 80 AND a.action_param1 IN ({entries})"
)

# What an item the take hands over holds when the member opens it
# (item_loot_template): the draenei Call of Fire (9467) hands over a Fireproof
# Satchel (24336) that holds the Ritual Torch (23682) the quest asks back.
HELD_SQL = (
    "SELECT l.Entry AS container, l.Item AS item "
    "FROM acore_world.item_loot_template l WHERE l.Entry IN ({items})"
)

# Every spawn of the gameobjects a quest uses (a chest, an objective, a spell
# focus), with its height: a death knight on the ground below Acherus is told
# from one beside the sword chest or the Runeforge by height alone
# (guildjobs.below_its_giver).
OBJECT_SPAWNS_SQL = (
    "SELECT o.guid AS guid, o.id AS entry, o.map AS map_id, o.position_x AS x, "
    "o.position_y AS y, gt.name AS name, 0 AS `rank`, 0 AS level, "
    "o.position_z AS z "
    "FROM acore_world.gameobject o "
    "JOIN acore_world.gameobject_template gt ON gt.entry = o.id "
    "WHERE o.id IN ({entries})"
)

# Every spawn of the creatures an objective names.
SPAWNS_SQL = (
    "SELECT c.guid AS guid, c.id AS entry, c.map AS map_id, c.position_x AS x, "
    "c.position_y AS y, ct.name AS name, ct.`rank` AS `rank`, "
    "ct.maxlevel AS level, c.spawntimesecs AS respawn, c.position_z AS z, "
    "(EXISTS (SELECT 1 FROM acore_world.creature_queststarter qs WHERE qs.id = c.id) "
    "OR EXISTS (SELECT 1 FROM acore_world.creature_questender qe WHERE qe.id = c.id)) "
    "AS quest_holder "
    "FROM acore_world.creature c "
    "JOIN acore_world.creature_template ct ON ct.entry = c.id "
    "WHERE c.id IN ({entries})"
)

# A FOLLOW ESCORT (#3955). Some quests flagged as an exploration or event
# (SpecialFlags 2) with no area trigger are escorts a lone quester drives: the
# giver's smart script, on the take of the quest (event 19, SMART_EVENT_ACCEPTED_QUEST),
# follows the taker (action 29, SMART_ACTION_FOLLOW) until it stands by a
# creature of the end entry (action_param3), and then credits the quest as an
# event (action_param4 the quest, action_param5 1). Mist (creature 3568) gives
# Mist (quest 938) and follows the taker to Sentinel Arynia Cloudsbreak
# (creature 3519), who is the quest's ender, inside its 540 seconds. The
# quester walks to the ender and the follower comes along (`_escort`). One
# uncorrelated set of the quests whose giver's script does that and whose end
# entry is a creature that ends the quest; a constant string, no outside value.
FOLLOW_ESCORTS_SQL = (
    "SELECT s.event_param1 FROM acore_world.smart_scripts s "
    "JOIN acore_world.creature_queststarter g "
    "ON g.id = s.entryorguid AND g.quest = s.event_param1 "
    "JOIN acore_world.creature_questender e "
    "ON e.id = s.action_param3 AND e.quest = s.event_param1 "
    "WHERE s.source_type = 0 AND s.event_type = 19 AND s.action_type = 29 "
    "AND s.action_param4 = s.event_param1 AND s.action_param5 = 1"
)

# What starts each quest besides a spawned creature (STARTERS_SQL), and every
# creature named as a giver whether it is spawned or not, so a giver that is
# named and not in the world is told from a quest nothing gives. Two constant
# strings joined; `{quests}` is filled with integer ids only, so S608 does not
# apply.
QUESTER_STARTERS_SQL = (
    STARTERS_SQL + " UNION ALL "  # noqa: S608  # constant strings, integer ids only
    "SELECT s.quest, 'creature', s.id FROM acore_world.creature_queststarter s "
    "WHERE s.quest IN ({quests})"
)

# The quest relations the world builds at load (ObjectMgr::LoadQuests) that a
# quest's own row does not carry, over every quest and not only the ones a
# quester may take: a quest whose NextQuestID names X is a quest before X, a
# quest whose RewardNextQuest names X is X's previous quest in the chain, a
# breadcrumb names its target, and a negative exclusive group is every-of-all
# (#1732). One constant string, no outside value.
LINKS_SQL = (
    "SELECT a.ID AS id, a.NextQuestID AS next, a.BreadcrumbForQuestId AS crumb_for, "
    "a.ExclusiveGroup AS exclusive, 0 AS chain_next "
    "FROM acore_world.quest_template_addon a "
    "WHERE a.NextQuestID <> 0 OR a.BreadcrumbForQuestId <> 0 OR a.ExclusiveGroup < 0 "
    "UNION ALL "
    "SELECT q.ID, 0, 0, 0, q.RewardNextQuest FROM acore_world.quest_template q "
    "WHERE q.RewardNextQuest <> 0"
)

# A negative spawntimesecs is loaded by the core as "not spawned by default"
# (GameObject::LoadFromDB, m_spawnedByDefault = false): the object is in the
# world only after a script respawns it. Bitter Rivals (310) is handed in at
# such a barrel, which Jarven Thunderbrew's script respawns after quest 308 is
# finished, so a walk to its spawn arrives at nothing. `spawn_time` carries it.
#
# Everything named to hand each quest in to: a creature or a gameobject. A
# gameobject comes with each of its spawns (guid 0 when it has none), since
# GIVERS_SQL reads creature spawns only: a quest whose only ender is a
# gameobject had nowhere to walk to and sat complete in the log (#1594).
ENDERS_SQL = (
    "SELECT e.quest AS quest, 'creature' AS kind, e.id AS entry, 0 AS guid, "
    "0 AS map_id, 0 AS x, 0 AS y, '' AS name, 0 AS spawn_time "
    "FROM acore_world.creature_questender e WHERE e.quest IN ({quests}) "
    "UNION ALL "
    "SELECT e.quest, 'gameobject', e.id, COALESCE(o.guid, 0), COALESCE(o.map, 0), "
    "COALESCE(o.position_x, 0), COALESCE(o.position_y, 0), COALESCE(gt.name, ''), "
    "COALESCE(o.spawntimesecs, 0) "
    "FROM acore_world.gameobject_questender e "
    "LEFT JOIN acore_world.gameobject o ON o.id = e.id "
    "LEFT JOIN acore_world.gameobject_template gt ON gt.entry = e.id "
    "WHERE e.quest IN ({quests})"
)

# A QUEST NPC A GAMEOBJECT SUMMONS (#3611). Some givers and enders have no
# creature spawn by design: using a placed gameobject summons them. Sha'ni
# Proudtusk (9136) takes 3821 and gives 3822, and only appears when Sha'ni
# Proudtusk's Remains (gameobject 160445, spawn 4523) is used: its smart script
# summons her on gossip hello (event 64, action 12) for 60 seconds. Each row is
# one spawn of a gameobject whose gossip hello summons one of the creature
# entries `{entries}` (integer ids only, filled by the bridge).
SUMMONED_NPCS_SQL = (
    "SELECT s.action_param1 AS creature, o.guid AS guid, o.id AS entry, "  # noqa: S608  # integer creature ids only
    "o.map AS map_id, o.position_x AS x, o.position_y AS y, gt.name AS name, "
    "o.spawntimesecs AS spawn_time "
    "FROM acore_world.smart_scripts s "
    "JOIN acore_world.gameobject o ON o.id = s.entryorguid "
    "JOIN acore_world.gameobject_template gt ON gt.entry = o.id "
    "WHERE s.source_type = 1 AND s.event_type = 64 AND s.action_type = 12 "
    "AND s.action_param1 IN ({entries})"
)


def bind_quester_range(max_level, out_of_reach_info, explore_margin):
    """Build the quester quest select and the exploration-trigger select.

    `max_level`, `out_of_reach_info` and `explore_margin` are the questers'
    own constants. Returns (QUESTS_SQL, TRIGGER_SPOTS_SQL).
    """
    global QUESTER_QUESTS_SQL, TRIGGER_SPOTS_SQL
    # The area triggers of exploration quests and the creature spawns inside them
    # (#4388). One row per trigger and spawn: a sphere trigger that is no teleport,
    # and a creature spawn on its map at least the caller's margin yards inside its
    # radius. `{quests}` is the quest ids, integers only, filled by the bridge.
    # S608 is a false alarm: only that margin, an int, and those ids are formatted
    # in; no text reaches it.
    TRIGGER_SPOTS_SQL = (
        "SELECT r.quest AS quest, a.entry AS `trigger`, a.x AS tx, a.y AS ty, "  # noqa: S608  # margin int, integer quest ids
        "a.z AS tz, a.radius AS radius, c.guid AS guid, c.id AS entry, "
        "c.map AS map_id, c.position_x AS x, c.position_y AS y, ct.name AS name "
        "FROM acore_world.areatrigger_involvedrelation r "
        "JOIN acore_world.areatrigger a ON a.entry = r.id "
        "JOIN acore_world.creature c ON c.map = a.map "
        "JOIN acore_world.creature_template ct ON ct.entry = c.id "
        "WHERE r.quest IN ({quests}) AND a.radius > 0 "
        "AND r.id NOT IN (SELECT id FROM acore_world.areatrigger_teleport) "
        "AND SQRT(POW(c.position_x - a.x, 2) + POW(c.position_y - a.y, 2)) "
        "<= a.radius - %d" % explore_margin
    )
    # Every quest with a zone, of the classic level range, that a five may reach.
    # The world's quests, the same columns the class read uses and the quest's
    # own level, zone and type. Built from the caller's integer constants only,
    # no outside value (S608 does not apply; ruff reports it on the first string,
    # so the noqa sits there).
    QUESTER_QUESTS_SQL = (
        "SELECT q.ID AS id, q.LogTitle AS title, q.QuestSortID AS sort, "  # noqa: S608  # caller integers only
        "q.QuestSortID AS zone, q.QuestLevel AS level, q.QuestInfoID AS info, "
        "q.MinLevel AS min_level, COALESCE(a.MaxLevel, 0) AS max_level, "
        "COALESCE(a.SpecialFlags, 0) AS special, "
        "q.ID IN (SELECT quest FROM acore_world.areatrigger_involvedrelation) AS area_trigger, "
        "q.ID IN (" + FOLLOW_ESCORTS_SQL + ") AS follow_escort, "
        "q.AllowableRaces AS races, "
        "COALESCE(a.AllowableClasses, 0) AS classes, "
        "COALESCE(a.PrevQuestID, 0) AS prev_signed, "
        "COALESCE(a.PrevQuestID, 0) AS prev, "
        "COALESCE(a.ExclusiveGroup, 0) AS exclusive, q.RewardSpell AS reward, "
        "q.RewardDisplaySpell AS display, q.SuggestedGroupNum AS grp, "
        "q.RewardNextQuest AS chain_next, "
        "COALESCE(a.BreadcrumbForQuestId, 0) AS crumb_for, "
        "COALESCE(a.RequiredMinRepFaction, 0) AS min_rep_faction, "
        "COALESCE(a.RequiredMinRepValue, 0) AS min_rep_value, "
        "COALESCE(a.RequiredMaxRepFaction, 0) AS max_rep_faction, "
        "COALESCE(a.RequiredMaxRepValue, 0) AS max_rep_value, "
        "q.RequiredFactionId1 AS completion_faction_id1, "
        "q.RequiredFactionValue1 AS completion_faction_value1, "
        "q.RequiredFactionId2 AS completion_faction_id2, "
        "q.RequiredFactionValue2 AS completion_faction_value2, "
        "COALESCE(a.RequiredSkillID, 0) AS required_skill, "
        "COALESCE(a.RequiredSkillPoints, 0) AS required_skill_points, "
        + _NPC_COLUMNS
        + _ITEM_COLUMNS
        + _PROVIDED_COLUMNS
        + _REWARD_ITEM_COLUMNS
        + "0 AS pad FROM acore_world.quest_template q "
        "LEFT JOIN acore_world.quest_template_addon a ON a.ID = q.ID "
        "WHERE q.QuestSortID > 0 AND q.MinLevel <= "
        + str(max_level)
        + " AND q.QuestLevel <= "
        + str(max_level)
        + " AND q.QuestInfoID NOT IN ("
        + ", ".join(str(i) for i in sorted(out_of_reach_info))
        + ") AND q.LogTitle NOT LIKE '<%%' AND q.LogTitle NOT LIKE 'NOT A QUEST%%'"
    )
    return QUESTER_QUESTS_SQL, TRIGGER_SPOTS_SQL


# The catalogue's own quest and giver reads (maps, not spawns). A quest level
# of -1 scales to the player (holiday and repeatable quests): not over the cap,
# so the map test alone decides.
CATALOGUE_QUESTS_SQL = (
    "SELECT t.ID AS quest, t.LogTitle AS title, t.QuestLevel AS level, "
    "t.MinLevel AS min_level, t.QuestSortID AS sort, t.AllowableRaces AS races, "
    "t.StartItem AS provided_item, t.TimeAllowed AS time_allowed, "
    "t.SuggestedGroupNum AS grp, "
    + "".join(
        "t.RequiredItemId%d AS item%d, t.RequiredItemCount%d AS item_count%d, "
        % (i, i, i, i)
        for i in range(1, 7)
    )
    + "".join(
        "t.RequiredNpcOrGo%d AS objective%d, t.RequiredNpcOrGoCount%d AS objective_count%d, "
        % (i, i, i, i)
        for i in range(1, 5)
    )
    + ""
    "COALESCE(a.AllowableClasses, 0) AS classes, "
    "COALESCE(a.PrevQuestID, 0) AS follows "
    "FROM acore_world.quest_template t "
    "LEFT JOIN acore_world.quest_template_addon a ON a.ID = t.ID "
    "WHERE t.LogTitle NOT LIKE '<%%' AND t.LogTitle NOT LIKE 'NOT A QUEST%%'"
)
ITEM_NAMES_SQL = (
    "SELECT entry, name FROM acore_world.item_template WHERE entry IN ({ids})"
)
CREATURE_NAMES_SQL = (
    "SELECT entry, name FROM acore_world.creature_template WHERE entry IN ({ids})"
)
OBJECT_NAMES_SQL = (
    "SELECT entry, name FROM acore_world.gameobject_template WHERE entry IN ({ids})"
)
REWARD_SQL = (
    "SELECT ID AS quest, RewardItem1 AS item FROM acore_world.quest_template "
    "WHERE RewardItem1 IN ({ids}) UNION ALL "
    "SELECT ID, RewardItem2 FROM acore_world.quest_template WHERE RewardItem2 IN ({ids}) "
    "UNION ALL SELECT ID, RewardItem3 FROM acore_world.quest_template "
    "WHERE RewardItem3 IN ({ids}) UNION ALL "
    "SELECT ID, RewardItem4 FROM acore_world.quest_template WHERE RewardItem4 IN ({ids})"
)
VENDOR_SQL = (
    "SELECT DISTINCT item, entry FROM acore_world.npc_vendor WHERE item IN ({ids})"
)
# Counted by map, never by zoneId: creature.zoneId is unset on almost every row,
# so a zone filter reads 0 for creatures that stand on the right map.
SPAWN_COUNTS_SQL = (
    "SELECT id AS entry, map, COUNT(*) AS n FROM acore_world.creature "
    "WHERE id IN ({ids}) GROUP BY id, map"
)
OBJECT_COUNTS_SQL = (
    "SELECT id AS entry, map, COUNT(*) AS n FROM acore_world.gameobject "
    "WHERE id IN ({ids}) GROUP BY id, map"
)
# Every map a quest's starters and enders stand on. creature.id, not id1.
CATALOGUE_GIVERS_SQL = (
    "SELECT DISTINCT s.quest AS quest, 'start' AS role, c.map AS map_id "
    "FROM acore_world.creature_queststarter s "
    "JOIN acore_world.creature c ON c.id = s.id "
    "UNION SELECT DISTINCT s.quest, 'start', g.map "
    "FROM acore_world.gameobject_queststarter s "
    "JOIN acore_world.gameobject g ON g.id = s.id "
    "UNION SELECT DISTINCT e.quest, 'end', c.map "
    "FROM acore_world.creature_questender e "
    "JOIN acore_world.creature c ON c.id = e.id "
    "UNION SELECT DISTINCT e.quest, 'end', g.map "
    "FROM acore_world.gameobject_questender e "
    "JOIN acore_world.gameobject g ON g.id = e.id"
)


@dataclass(frozen=True)
class ClassBookFacts:
    """One class-quest world read. Rows stay in the driver's shape."""

    quests: tuple = ()
    givers: tuple = ()
    spawns: tuple = ()
    drops: tuple = ()
    trained: tuple = ()
    uses: tuple = ()
    chests: tuple = ()
    objects: tuple = ()
    foci: tuple = ()
    starters: tuple = ()
    summoners: tuple = ()
    held: tuple = ()
    conditions: tuple = ()
    isle_orbs: tuple = ()
    late: tuple = ()

    def as_rows(self) -> tuple:
        """The tuple bridge._class_book_reads has always returned."""
        return (
            self.quests,
            self.givers,
            self.spawns,
            self.drops,
            self.trained,
            self.uses,
            self.chests,
            self.objects,
            self.foci,
            self.starters,
            self.summoners,
            self.held,
            self.conditions,
            self.isle_orbs,
            self.late,
        )


@dataclass(frozen=True)
class QuesterWorldFacts:
    """One quester world read: givers, enders, sources, summons, links, conditions."""

    quests: tuple = ()
    givers: tuple = ()
    spawns: tuple = ()
    drops: tuple = ()
    starters: tuple = ()
    enders: tuple = ()
    links: tuple = ()
    chests: tuple = ()
    objects: tuple = ()
    conditions: tuple = ()
    summoners: tuple = ()
    triggers: tuple = ()


def _read_list(read, *args):
    """One world read as a list. An empty or missing answer is an empty list."""
    return list(read(*args) or ())


def _row_ids(rows, extra=()):
    return _ids(r["id"] for r in [*rows, *extra])


def _item_ids(rows):
    """Required item ids on these quest rows. A missing column is skipped."""
    return {int(r[f"item{i}"]) for r in rows for i in range(1, 7) if r.get(f"item{i}")}


def _creature_entries(rows):
    """Positive RequiredNpcOrGo values: creature entries, not gameobjects."""
    return {
        int(r[f"npc{i}"])
        for r in rows
        for i in range(1, 5)
        if (r.get(f"npc{i}") or 0) > 0
    }


def _object_entries(rows):
    """Negative RequiredNpcOrGo values, as the positive gameobject ids."""
    return {
        -int(r[f"npc{i}"])
        for r in rows
        for i in range(1, 5)
        if (r.get(f"npc{i}") or 0) < 0
    }


def _reward_spells(rows):
    return {int(r[k]) for r in rows for k in ("reward", "display") if r.get(k)}


def _row_entries(rows):
    return {int(r["entry"]) for r in rows}


def _use_targets(rows):
    return {int(r["target"]) for r in rows}


def load_class_uses(
    class_rows,
    quests,
    items,
    objectives,
    *,
    use_items_sql,
    object_loot_sql,
    focus_objects_sql,
    summoners_sql,
    held_sql,
    object_spawns_sql,
    focus_items,
    mainhand_casts,
    released_objects,
):
    """Use, chest, focus, summoner, held-item and object-spawn rows.

    `class_rows(what, sql, key, values)` is the bridge's empty-safe read.
    The take hands over StartItem only. ItemDrop columns are source items.
    """
    provided = {int(r["provided0"]) for r in quests if r.get("provided0")}
    sources = {
        int(r[f"source{i}"]) for r in quests for i in range(1, 5) if r.get(f"source{i}")
    }
    used = items | provided | sources
    use_rows = class_rows("class quest use items", use_items_sql, "items", used)
    chest_rows = class_rows(
        "class quest chests",
        object_loot_sql,
        "ids",
        items | sources | set(focus_items),
    )
    foci = {focus for item, focus in focus_items.items() if item in used}
    foci |= {
        focus
        for qid, (_spell, focus) in mainhand_casts.items()
        if any(int(r["id"]) == qid for r in quests)
    }
    focus_rows = class_rows(
        "class quest focus objects", focus_objects_sql, "focus", foci
    )
    summon_rows = class_rows(
        "class quest summoners", summoners_sql, "entries", objectives
    )
    held_rows = class_rows("class quest held items", held_sql, "items", provided)
    objects = (
        {int(r["entry"]) for r in chest_rows}
        | {int(r["entry"]) for r in focus_rows}
        | {int(r["entry"]) for r in summon_rows}
        | {
            -int(r[f"npc{i}"])
            for r in quests
            for i in range(1, 5)
            if (r.get(f"npc{i}") or 0) < 0
        }
        | released_objects(objectives)
    )
    object_rows = class_rows(
        "class quest object spawns", object_spawns_sql, "entries", objects
    )
    return use_rows, chest_rows, object_rows, focus_rows, summon_rows, held_rows


def load_class_book(
    job_read,
    class_rows,
    *,
    quests_sql,
    late_sql,
    givers_sql,
    gameobject_givers_sql,
    drop_sql,
    trained_sql,
    spawns_sql,
    starters_sql,
    conditions_sql,
    isle_orb_sql,
    use_items_sql,
    object_loot_sql,
    focus_objects_sql,
    summoners_sql,
    held_sql,
    object_spawns_sql,
    focus_items,
    mainhand_casts,
    scripted_entries,
    released_objects,
):
    """The class-quest world rows, or None when the realm has no class quests.

    `job_read(what, sql)` and `class_rows(what, sql, key, values)` are the
    bridge's readers. The SQL arguments are this module's strings.
    """
    quests = _read_list(job_read, "class quests", quests_sql)
    if not quests:
        return None
    late = _read_list(job_read, "late class quests", late_sql)
    givers = _read_list(
        job_read,
        "class quest givers",
        givers_sql.format(quests=_row_ids(quests, late)),
    )
    givers.extend(
        _read_list(
            job_read,
            "class quest gameobject givers",
            gameobject_givers_sql.format(quests=_row_ids(quests)),
        )
    )
    items = _item_ids(quests)
    loot = _read_list(class_rows, "class quest loot", drop_sql, "ids", items)
    entries = _creature_entries(quests) | _row_entries(loot)
    trained = _read_list(
        class_rows,
        "class quest spells trained",
        trained_sql,
        "spells",
        _reward_spells(quests),
    )
    use_rows, chest_rows, object_rows, focus_rows, summon_rows, held_rows = (
        load_class_uses(
            class_rows,
            quests,
            items,
            entries,
            use_items_sql=use_items_sql,
            object_loot_sql=object_loot_sql,
            focus_objects_sql=focus_objects_sql,
            summoners_sql=summoners_sql,
            held_sql=held_sql,
            object_spawns_sql=object_spawns_sql,
            focus_items=focus_items,
            mainhand_casts=mainhand_casts,
            released_objects=released_objects,
        )
    )
    entries |= _use_targets(use_rows)
    # The spawns that mark ground a script watches (The Affray's grate, the
    # felhunter's summoning circle): classquest.SCRIPTED_KILLS, SCRIPTED_FOCI.
    entries |= set(scripted_entries())
    spawns = _read_list(
        class_rows, "class quest spawns", spawns_sql, "entries", entries
    )
    started = _read_list(
        job_read,
        "class quest other starters",
        starters_sql.format(quests=_row_ids(quests)),
    )
    conditions = _read_list(
        job_read,
        "class quest conditions",
        conditions_sql.format(quests=_row_ids(quests)),
    )
    isle_orbs = _read_list(job_read, "class quest Undercity orb", isle_orb_sql)
    return ClassBookFacts(
        quests=tuple(quests),
        givers=tuple(givers),
        spawns=tuple(spawns),
        drops=tuple(loot),
        trained=tuple(trained),
        uses=tuple(use_rows),
        chests=tuple(chest_rows),
        objects=tuple(object_rows),
        foci=tuple(focus_rows),
        starters=tuple(started),
        summoners=tuple(summon_rows),
        held=tuple(held_rows),
        conditions=tuple(conditions),
        isle_orbs=tuple(isle_orbs),
        late=tuple(late),
    )


def load_quester_world(
    job_read,
    class_rows,
    *,
    quests_sql,
    givers_sql,
    gameobject_givers_sql,
    drop_sql,
    spawns_sql,
    starters_sql,
    enders_sql,
    summoned_sql,
    triggers_sql,
    links_sql,
    conditions_sql,
    object_loot_sql,
    object_spawns_sql,
    creature_npc_entries,
    giving_objects,
):
    """The quester world rows, or None when the realm has no quest rows."""
    quests = _read_list(job_read, "quester quests", quests_sql)
    if not quests:
        return None
    qids = _row_ids(quests)
    givers = _read_list(
        job_read, "quester quest givers", givers_sql.format(quests=qids)
    )
    givers.extend(
        _read_list(
            job_read,
            "quester quest gameobject givers",
            gameobject_givers_sql.format(quests=qids),
        )
    )
    items = _item_ids(quests)
    loot = _read_list(class_rows, "quester quest loot", drop_sql, "ids", items)
    entries = _creature_entries(quests) | _row_entries(loot)
    spawns = _read_list(
        class_rows, "quester quest spawns", spawns_sql, "entries", entries
    )
    starts = _read_list(
        job_read, "quester quest starters", starters_sql.format(quests=qids)
    )
    ends = _read_list(job_read, "quester quest enders", enders_sql.format(quests=qids))
    summoners = _read_list(
        class_rows,
        "quester summoned npcs",
        summoned_sql,
        "entries",
        creature_npc_entries(starts, ends),
    )
    triggers = _read_list(
        job_read, "quester quest triggers", triggers_sql.format(quests=qids)
    )
    links = _read_list(job_read, "quester quest links", links_sql)
    conditions = _read_list(
        job_read, "quester quest conditions", conditions_sql.format(quests=qids)
    )
    chests = _read_list(
        class_rows, "quester quest chests", object_loot_sql, "ids", items
    )
    objects = (
        _row_entries(chests) | _object_entries(quests) | set(giving_objects(items))
    )
    object_rows = _read_list(
        class_rows, "quester quest object spawns", object_spawns_sql, "entries", objects
    )
    return QuesterWorldFacts(
        quests=tuple(quests),
        givers=tuple(givers),
        spawns=tuple(spawns),
        drops=tuple(loot),
        starters=tuple(starts),
        enders=tuple(ends),
        links=tuple(links),
        chests=tuple(chests),
        objects=tuple(object_rows),
        conditions=tuple(conditions),
        summoners=tuple(summoners),
        triggers=tuple(triggers),
    )
