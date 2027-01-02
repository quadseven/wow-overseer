"""Every class quest a guild member can do, and the next move toward it.

WHY THIS EXISTS. Measured on the dev realm on 2026-10-06: every Bonkers
warrior at level 14 or above (Bigzug, Chillmon, Dreadlox, Fleshless, Ghoulish,
Eyesocket) and three of Cave's (Durg, Hurk, Gronk) lacked Defensive Stance,
Taunt and Sunder Armor. Those spells are the reward of the warrior's level-10
class quest chain (reward spell 8121; the trainers of this realm do not teach
Defensive Stance: trainer_spell holds no row for spell 71). The members HELD
the quest (1498, 1819, 1678 at status 3 in character_queststatus) and never
finished it: nothing sent them to its objective, which is level 9-11 content,
and the leveling walk (guildlevel.py) took them past it to higher hubs. A
warrior that tanks the Deadmines in Battle Stance with no Taunt cannot hold
threat, and the party died in one pull, 0 of 46 clears at those doors.

WHAT A PLAYER DOES. Takes the class quest at its trainer as soon as the level
allows, does the objective, hands it in, and learns the spell. This is that
for one guild member, for every class: the next quest of the chain of every
class reward it lacks, as one move:

  take    walk to the quest giver, then `take quest:<id>`;
  hunt    walk to the creature spawn the objective names (the creature to kill,
          or the creature whose loot is the item), where the member's own grind
          and loot strategies work, as a skinner's field does;
  turnin  walk to the quest ender, then `turnin quest:<id>`.

WHAT IS READ, NOT WRITTEN HERE. The table is built from acore_world at run
time (QUESTS_SQL and its companions), never typed in: a quest is a class quest
when quest_template_addon.AllowableClasses names one class or its QuestSortID
is a class sort, and a reward quest when it grants a spell (RewardSpell or
RewardDisplaySpell). Its chain is the PrevQuestID links back to the first
quest, and a quest no PrevQuestID opens waits on any one of the quests whose
NextQuestID names it (THE CORE READS NextQuestID TOO). A member has a reward when it knows the spell or has been rewarded any
quest of the same class and reward.

A COMPLETE QUEST IS HANDED IN WHATEVER IT REWARDS (#4400). The chain above is
walked only for a reward the member lacks. A quest the log holds complete that
grants no spell, or whose spell the member already has (the second Call of Air
variant, Cenarion Aid, Magecraft), is on no such chain; `handins` gives each one
its own turn-in move, ahead of the chain's moves, so a level-60 raid seat does
not carry it, unrewarded, for ever. A quest that opens past the classic cap
(MAX_QUEST_LEVEL) up to MAX_HANDIN_LEVEL is in the book for that hand-in alone
(Book.late): it is never taken, hunted, or owed, and its spell is no reward group.

WHAT IT REFUSES, WITH A NAMED BLOCKER (a member never waits in silence):
  group    a quest that suggests a group or whose objective is an elite: left
           for the ask path (guildsocial), named so here;
  object   an objective that needs a gameobject used and no spawn of it is on
           record, or one this worldserver cannot use yet;
  source   an item with no creature that drops it, no chest that holds it and
           no quest that hands it over, or no spawn row;
  item     a quest item the member must use and no longer carries;
  map      every giver or objective spawn is on another map than the member's:
           walk-to-spawn refuses a spawn on another map. When the spawns are
           on the other classic continent the move is a CROSS (a
           `cross-to-map map:<id>` row) instead; the blocker stands only when
           the module has refused the crossing for good (Member.no_crossing:
           the verb is off, or no transport serves the faction), or when the
           spawns are on a map no boat or zeppelin reaches. Spawns that are
           all on map 530 are a CROSS too, from the continent the member's
           side's boat there sails from (cross_map, #2052); from anywhere
           else the blocker names the way back that is missing.
  level    every spawn of the objective is OVERLEVEL_MAX or more levels over
           the member: no pack is chosen that would kill it.

A HUNT LEAVES WHAT THE MODULE REFUSED. A spawn the module refused, or a walk to
which did not reach it (SPAWN_REFUSALS), is left for SPAWN_REFUSED_MINUTES and
the member goes to the next pack of the objective (guildjobs.class_avoid).

WHAT A PLAYER USES (quadseven/mod-overseer#865). Two verbs on kind='quest'
rows, written beside `take quest:` and `turnin quest:`:

  use-item-on creature:<entry> item:<entry>   a carried item used on a creature
  use-gameobject <entry>                      the nearest gameobject clicked

Both fire only when the member already stands beside the target, so a USE move
is a walk to the target's spawn and then the row, as a take is a walk and then
a row. They are read from the world, never typed in:

  item on a creature  an item the quest hands over (StartItem), uses (its
                      source items, ItemDrop1-4) or requires, whose on-use
                      spell (item_template.spellid_1, spelltrigger_1 = 0) is
                      bound by `conditions` (source type 17, condition 31,
                      object type 3) to named creatures: the hunter's Taming
                      Rod and Taming Totem, a druid's Curative Animal Salve;
  gameobject          a required item no creature drops that a chest holds
                      (gameobject_loot_template through a type 3
                      gameobject_template), a use's item that a chest holds
                      and the take does not hand over (Use.fetch), a
                      negative RequiredNpcOrGo, and the summoner of an
                      objective creature no spawn row holds (SUMMONERS_SQL).

THE TARGET IS SUMMONED (#781, 2026-10-19). A creature an objective kills, or
whose loot is a required item, may have no spawn row because using a
gameobject summons it. The world data says which: a goober (gameobject type 10)
whose event (Data2) has an event_scripts row that summons the creature
(command 10), or whose smart script summons it (action 12) when it is used
(event 70, loot state 2: activated), directly or through a timed action list
(action 80). The draenei Call of Fire (9467) asks for Hauteur's Ashes, which
Hauteur (17206) drops; the Wickerman Effigy (181672) runs event 10626, which
summons him. The draenei Call of Water (9508) asks for the Head of Tel'athion
(17359), whom the Barrel of Filth (181699) summons with event 10685. Ulag the
Cleaver (6390, quest 1819) comes from the Mausoleum Trigger's (104593) action
list 10459300. Such an objective is a `use-gameobject` at the summoner's
spawn, as a chest is, and the member's own fight and loot do the rest; it is a
group's only when the summoned creature is elite. A summoner no data names (a
core script, a spell, a gossip) leaves the objective SOURCE.

THE TAKE HANDS OVER StartItem AND NOTHING ELSE (2026-10-09). The core gives a
quest's StartItem on accept (Player::AddQuest -> GiveQuestSourceItem).
ItemDrop1-4 are source items the quest uses and takes back when it is
abandoned; they are never given. Brug was sent to use a Battle-worn Sword the
take of The Emblazoned Runeblade never gave him, and dropped and took the quest
again and again for it. An item a use needs that the take does not hand over is
fetched first from a chest that holds it; any other item the member must
already hold, and one it does not is a named blocker (the class step buys
nothing). A worldserver that predates the verbs answers `malformed
request: want take quest:...` (classuse.py); the bridge then plans from
Book.plain(), the same book with no uses, and every use quest is named as it
was before. What the verbs do NOT cover stays blocked and named: an item cast
at nothing in particular, at a spell focus (the warlock's Summoning Circle, a
water source) or on a corpse nearby, and a creature a script summons that
no gameobject's use names (THE TARGET IS SUMMONED).

THE CORE READS NextQuestID TOO (#781, 2026-10-20). A quest's NextQuestID adds
the quest to its next quest's previous quests (ObjectMgr::LoadQuests), and the
next quest is offered once any one of them is rewarded
(Player::SatisfyQuestPreviousQuest). The Tome of Divinity a dwarf paladin takes
from Tiza Battleforge (1647) has no PrevQuestID, yet 1646, 2997, 2999 and 3000
name it as their next quest, so the world refused every `take quest:1647`
("not eligible"), and every human's `take quest:1643` alike: no dwarf or human
paladin reached Redemption. A chain whose first quest such openers hold
(Quest.after) and the member has rewarded none of starts at the opener the
member can work, the one in its log first, then the nearest a creature gives.

WHAT A MEMBER OWES (OWED_*). The operator's rule of 2026-10-06 is that every
class quest is mandatory and comes before anything else, so a member with an
eligible unfinished class quest is held out of every dungeon formation (the
guild's asks, its runs, the pick-up groups, a family's stand-in guests), not
only while a hunt is under way: `owed` reads the book, not the plan line, so a
member waiting out a far walk wall, in combat, dead or in line for a far walk
slot is held too. The blockers no work of the module can lift today (PERMANENT)
do not hold anybody. The hold is bounded by an Owing clock (OWED_HOURS).

PURE MODULE: rows in, a Move out. No MySQL, no clock.
"""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass, field, replace

import questworld
import situation

# The class a class QuestSortID names, and the class bit AllowableClasses holds.
CLASS_OF_SORT = {
    -81: 1,  # warrior
    -141: 2,  # paladin
    -261: 3,  # hunter
    -372: 6,  # death knight
    -162: 4,  # rogue
    -262: 5,  # priest
    -82: 7,  # shaman
    -161: 8,  # mage
    -61: 9,  # warlock
    -263: 11,  # druid
}
CLASS_NAMES = {
    1: "warrior",
    2: "paladin",
    3: "hunter",
    6: "death knight",
    4: "rogue",
    5: "priest",
    7: "shaman",
    8: "mage",
    9: "warlock",
    11: "druid",
}
# AllowableClasses is a bit mask: bit (class id - 1).
SINGLE_CLASS_MASKS = tuple(1 << (c - 1) for c in sorted(CLASS_NAMES))

WARRIOR = 1

# The classic range: a class quest is built for a member that can take it by
# this level. Beyond it (Outland and Northrend class quests) is another job.
MAX_QUEST_LEVEL = 45

# A quest that opens past that cap is still handed in when the log holds it
# complete (#4400): Cenarion Aid and Magecraft open at 50, Emphasis on Sacrifice
# at 60. LATE_QUESTS_SQL reads those up to the realm's level cap, for the hand-in
# and nothing else (Book.late).
MAX_HANDIN_LEVEL = 60

# THE DEATH KNIGHT STARTS AT 55 (2026-10-08). Its starting chain (QuestSortID
# -372, 71 quests, all level 55) is the class's only class quest range this
# module reads, and a death knight is stranded in its starting zone until it is
# done. The class is read to its own level, not the classic cap.
DEATH_KNIGHT = 6
# The death knight's starting zone (map 609): a death knight that stands in it is
# stranded until its chain is done (2026-10-08).
DEATH_KNIGHT_START_MAP = 609
MAX_DEATH_KNIGHT_QUEST_LEVEL = 60

# The core's QuestStatus values a character_queststatus row carries.
STATUS_COMPLETE, STATUS_INCOMPLETE = 1, 3
# A FAILED QUEST STAYS IN THE LOG (#781). A timed quest whose clock
# ran out (The Affray, 1719, TimeAllowed 600) is held at status 5 until it is
# dropped, and the core refuses to take a quest the log holds. Read as never
# taken, a warrior that failed it was sent to take The Affray again pass
# after pass. A failed class quest is an ABANDON: the member
# drops it and takes it again, and the quest's clock starts anew.
STATUS_FAILED = 5

# The step's action word, in the command log's source (guildjobs.source_for).
ACTION = "classquest"

# A member's plan line carries this while it works a class quest.
MARK = "class quest"

# Move kinds. USE writes a use-item-on or use-gameobject row at a target.
# The state a quest-available condition names for "rewarded" (acore_world.conditions,
# ConditionTypeOrReference 47, a bit mask of QuestStatus-like states).
QUEST_STATE_REWARDED = 64
TAKE, HUNT, TURN_IN, USE, BLOCKED = "take", "hunt", "turnin", "use", "blocked"
ISLE_ORB = "isle_orb"
# A quest dropped to be taken again, so the core hands the member the StartItem
# it lost (a quest item cannot be bought). Only a StartItem comes back so: the
# take gives nothing else, so an item the take never handed over is no reason to
# drop a quest (2026-10-09: the Battle-worn Sword of The Emblazoned Runeblade is
# an ItemDrop, looted from a chest, and dropping the quest never brought it).
ABANDON = "abandon"
# Not asked of the same quest again for this long: if the item is lost again the
# fault is not the quest, and a loop of dropping and taking helps no one.
ABANDON_HOLD_MINUTES = 240
# A quest taken this recently is not judged by the saved bags: the database trails
# the live game, and the StartItem the take handed over may not be in it yet.
TAKE_SETTLE_MINUTES = 45
# A circle a script summons on the take is gone after about two minutes
# (SCRIPTED_FOCI). Past this the use is not asked for again: the quest is dropped
# and taken anew once the saved log can be trusted (TAKE_SETTLE_MINUTES).
FOCUS_STANDS_MINUTES = 3
# Such a quest is dropped again after this long, not ABANDON_HOLD_MINUTES: its
# item is not lost, the member came too late or stood too far from the circle.
FOCUS_DROP_HOLD_MINUTES = 60
# CROSS carries the member to the continent its quest is on (a `cross-to-map`
# row); it is the move in place of a MAP blocker while a crossing may be asked.
CROSS = "cross"
# Blockers.
GROUP, OBJECT, SOURCE, MAP, UNKNOWN = "group", "object", "source", "map", "unknown"
# A quest item the member must use and does not carry.
ITEM = "item"
# A hunt that made no progress through every field it was sent to.
STALLED = "stalled"
# Every spawn of the objective is too many levels over the member to hunt.
LEVEL = "level"
# A use the world refused for good, or that changed nothing through every
# target it was sent to.
USE_STALLED = "usestalled"
# The blockers a guildmate can help with: the rest are the module's to fix.
HELPABLE = frozenset({GROUP, STALLED, USE_STALLED})
# THE BLOCKERS NO WORK OF THE MODULE CAN LIFT TODAY: a creature no spawn row
# names and no summoner's use brings, a gameobject no verb uses, a quest item the
# member no longer carries. A member whose every way to a reward ends in one of
# these is not held from the dungeons: nothing it could do would clear them. The
# rest are not permanent: a group or a stalled hunt is asked for in guild chat, a
# far map needs the member to travel (CROSSING_VERB), a level gap closes as it
# levels, and a quest log that has not caught up catches up.
PERMANENT = frozenset({SOURCE, OBJECT, ITEM})

# The two verbs of kind='quest' (quadseven/mod-overseer#865).
USE_ITEM, USE_OBJECT = "use-item-on", "use-gameobject"
# A carried item used where the member stands, beside a spell-focus gameobject
# (mod-overseer `use-item-here`, 2026-10-08).
USE_HERE = "use-item-here"
# A known spell cast at a creature (mod-overseer `use-spell-on`, 2026-10-10): a
# hunter's Tame Beast at the beast it tames (hunterpet.py). No class quest step
# writes it.
USE_SPELL = "use-spell-on"
# The Eye of Acherus, flown over the quest's buildings (mod-overseer `fly-eye`,
# #3666): see EYE_FLIGHTS.
FLY_EYE = "fly-eye"
# The build fact of a module that carries the order (overseer_build.fly_eye).
FLY_EYE_FACT, FLY_EYE_CAPABILITY = "fly_eye", "quest"
# A spoken quest step (mod-overseer `talk`, #4431): the member opens the
# creature's own dialogue and picks each offered line. No objective row says so
# (SpecialFlags 2), so each is written down: quest -> (creature entry, the menu
# whose option credits the quest, that option). The druid's Great Bear Spirit
# (5929 Alliance, 5930 Horde) is heard out in Moonglade. The module walks the
# menus to the last. Body and Heart (6001, 6002): the dust the quest hands over
# brings Lunaclaw to the Moonkin Stone, and its spirit (12144), which has no spawn
# row, rises where it falls and stays two minutes. Each side has its own option.
TALK = "talk"
SPOKEN = {
    5929: (11956, 3884, 0),
    5930: (11956, 3884, 0),
    6001: (12144, 3862, 0),
    6002: (12144, 3862, 1),
}
# A known spell cast on the member's main-hand weapon beside a spell focus (the
# mod-overseer verb `cast-spell-on-mainhand spell:<id>`, the packet a client
# sends from the runeforging window).
CAST_MAINHAND = "cast-spell-on-mainhand"
# The quests a cast completes, no objective row says so (SpecialFlags 2):
# quest -> (spell, spell focus). 12842 Runeforging: Preparation For Battle
# completes on a rune cast on the weapon at a Runeforge (focus 1552): Rune of
# Razorice (53343) casts Runeforging Credit (54586); the knight knows it from
# its start. The Rune of Cinderglacier (53341) does the same.
MAINHAND_CASTS = {12842: (53343, 1552)}
# The items whose on-use spell works only near a spell-focus gameobject, and
# the focus. The world data does not say it (the spell is in the client DBC, not
# the database), so each is written down: 38607 Battle-worn Sword (spell 51769,
# the death knight's The Emblazoned Runeblade) works beside a Runeforge, spell
# focus 1552; the gameobjects are read from gameobject_template (type 8). The
# take does not hand the sword over (it is the quest's ItemDrop4, not its
# StartItem): it is looted from a Battle-worn Sword chest (gameobject 190584)
# on Acherus, so these items are read in the questworld chest read too.
#
# THE WARLOCK'S BINDINGS (2026-10-10). Each The Binding hands its item over on
# the take and asks for one Summoned Voidwalker (5676), Succubus (5677) or
# Felhunter (6268) killed. No creature row spawns them: the item's spell needs a
# summoning circle (Spell.dbc RequiresSpellFocus) and sends an event whose
# event_scripts row summons the demon beside it. Voidwalker: 6284 Runes of
# Summoning (Undercity, 43), 7464 Glyphs of Summoning (Orgrimmar, 203), 6928
# Bloodstone Choker (Stormwind, 83), 23732 Voidstone (the Rune of Summoning on
# map 530, 1375). Succubus: 6286 Pure Hearts (43), 6626 Dogran's Pendant (203),
# 6913 Heartswood Core (83). Felhunter: 6999 Tome of the Cabal (the Barrens
# circle, 103, which has no spawn row on the dev realm, so it stays named).
FOCUS_ITEMS = {
    38607: 1552,
    6284: 43,
    7464: 203,
    6928: 83,
    23732: 1375,
    6286: 43,
    6626: 203,
    6913: 83,
    6999: 103,
    # THE DRUID'S BODY AND HEART: Cenarion Moondust (Alliance) and Lunardust
    # (Horde) bring Lunaclaw to a Moonkin Stone (177525).
    15208: 943,
    15710: 943,
    # THE SHAMAN'S CALL OF WATER (2026-10-10). 1535, 1536 and 1534 hand over an
    # Empty Waterskin whose spell fills it only beside a water spell focus
    # (Spell.dbc RequiresSpellFocus): 7766 Brown (9586) at the Quilboar Watering
    # Hole (224), 7768 Red (9583) at the Spring Well (226), 7767 Blue (9584) at
    # the Ruins of Stardust Fountain or the Wrathscale Fountain (223).
    7766: 224,
    7768: 226,
    7767: 223,
    # THE DRAENEI CALL OF WATER (#781, 2026-10-19). 9504 hands over an Empty
    # Bota Bag (23749) and asks for the Filled Bota Bag (23750): its spell
    # (30226, "fill with pure water from the fountain at the Wrathscale Lair")
    # works beside the Wrathscale Fountain, gameobject 202275, a spell focus of
    # type 223 whose own row names quest 9504 (Data4). Read without it, the bag
    # had no use and 9504 read SOURCE for every draenei shaman.
    23749: 223,
    # QUEST 746 BROKEN TOOLS: Prospector's Pick (4702) works at the Forge, focus 3.
    4702: 3,
    # QUEST 3883 ALIEN ECOLOGY (#4538): the Unused Scraping Vial (11132) works
    # beside a Gorishi Hive Hatchery, spell focus 463 (gameobject 174793).
    11132: 463,
}
# ONE STONE EACH. Several objects can carry the focus an item works beside,
# while the script it starts brings the creature to one fixed place. The Moonkin
# Stone of Auberdine is the Alliance dust's, the one between Mulgore and the
# Barrens the Horde's (item -> gameobject spawn, #4431).
OWN_FOCUS = {15208: 48565, 15710: 13477}
# Trial of the Lake (28) gives its Shrine Bauble as an ItemDrop, which is
# recovered from a lake container and used at the shrine beside its ender.
# The item's spell completes the quest objective; unlike spell-focus items,
# its target is positional and is not named by a world database condition.
# Its quest fails half an hour after the take, so the fetch, the use and the
# hand-in are one step.
ENDPOINT_USE_ITEMS = {15877}
# USED BESIDE ITS CREATURE, NOT ON IT (#1447). The spell of some items finds its
# creature itself (questworld.USE_ITEMS_SQL, `seeks`), and the module refuses to use
# one on a creature: "that item has no spell that takes a creature target". The
# member walks up to the creature and uses it there (USE_HERE). Switched on for the
# Symbol of Life alone until its first credit is seen; the other items the world
# marks so are looked at one by one.
SEEKING_ITEMS = frozenset({6866})

# GROUND A SCRIPT WATCHES. Two class quest objectives appear only
# when a member stands at one place, so no spawn row holds them and the book
# named both blocked for good:
#   The Affray (1719): Twiggy Flathead's script (npc_twiggy_flathead) starts
#     the fight when a warrior holding the quest comes within 10 yards of him
#     and steps on the grate (x -1684 to -1674, y -4334 to -4324), and summons
#     six challengers and then Big Will (6238). Spawn 13575, a Muck Frenzy
#     (8236), lies on the grate's center, 9.4 yards from Twiggy.
#   The Binding (1795): Acolyte Magaz (6252) summons the Barrens Summoning
#     Circle (gameobject 92388, spell focus 103) at (-770.5, -3720.4) when the
#     quest is taken from Strahad Farsan (smart_scripts 6251 and 625200), and it
#     lasts until the felhunter dies or Strahad walks on, about two minutes. The
#     static spawn was deleted upstream (2021_06_11_01.sql). Use the ground at
#     Fenrick's spawn (7.59 yards from the 10-yard focus): unlike Magaz, Fenrick
#     starts and ends no quests, so the walk releases its hold before the use.
# Each names (the creature entry whose spawn marks the ground, that spawn's
# guid); the spawn is read with the objective's (scripted_entries). Keep the
# marker-to-focus distance plus the walk's arrival radius within the focus.
SCRIPTED_KILLS = {6238: (8236, 13575)}
SCRIPTED_FOCI = {103: (6253, 14384)}
SCRIPTED_NEAR = 2
SCRIPTED_FOCUS_NEAR = 1


# A CREATURE A GAMEOBJECT FREES (2026-12-04, #3666). The death knight's The
# Endless Hunger (12848) asks for one Unworthy Initiate (29519) killed. Every
# initiate in the Hall of Command (29519, and 29520 and 29565 to 29567, whose
# KillCredit1 is 29519) kneels chained beside an Acherus Soul Prison, immune to
# players and passive, so a walk to its spawn never starts a fight (the live
# character walked at spawn 128558 and "stopped getting nearer the spawn"). The
# prison frees it: its gossip-hello smart script stores the user and sends
# action 20 to the Unworthy Initiate Anchor (29521) within 2 yards, which sends
# action 21 to its initiate, which stands, turns faction 14 and attacks the
# user. Its death credits 29519. Each names the objective creature and the
# gameobjects whose use frees one (one spawn each, in a ring at z 417).
#
# The Blood Elf paladin's The First Trial (9678) asks for Sangrias Stillblade
# (17716), who has no spawn row: the Gilded Brazier (181956) summons him from a
# core script (go_gilded_brazier in go_scripts.cpp), which no world table names,
# so SUMMONERS_SQL cannot find it. His death credits the quest.
RELEASED_KILLS = {
    29519: (191577, *range(191580, 191591)),
    17716: (181956,),
}


# AN OBJECTIVE SEEN THROUGH THE EYE OF ACHERUS (#3666). The death
# knight's Death Comes From On High (12641) counts four markers of New Avalon,
# level 70 triggers nobody can fight: the Eye the knight possesses siphons each.
# The hunt for them was given up as too strong. The module's `fly-eye` row does
# the whole flight from the control mechanism on the deck. quest -> (the
# mechanism's gameobject entries, the markers).
EYE_FLIGHTS = {12641: ((191609,), (28525, 28543, 28542, 28544))}


# A REWARD THAT TEACHES NOTHING IS NO CLASS REWARD. Relic of the Earthen Ring
# (14100 Horde, 14111 Alliance) asks a shaman for the four totems the Calls of
# Earth, Fire, Water and Air hand over and gives one relic that stands for them.
# Its RewardSpell is 0; the spell it displays (66747) only makes that item. It read
# as a reward every shaman owed: those that lacked a totem, or kept them in the
# bank, took it over and over, ahead of the Call they still owed, and could never
# hand it in. It is neither owed nor taken. The four Calls stay, and one a log
# holds complete is still handed in (handins).
NO_CLASS_REWARD = frozenset({14100, 14111})


def released_objects(objectives) -> frozenset:
    """The gameobject entries whose use frees one of the objective creature
    entries `objectives` (RELEASED_KILLS), or starts the flight that sees one
    (EYE_FLIGHTS), for the object spawn read."""
    freers = {g for c in objectives for g in RELEASED_KILLS.get(c, ())}
    for mechanisms, markers in EYE_FLIGHTS.values():
        if not set(markers).isdisjoint(objectives):
            freers.update(mechanisms)
    return frozenset(freers)


# A GAMEOBJECT THAT HANDS AN ITEM OVER (2026-12-23, #4539). Quest 4296 Tablet
# of the Seven (Burning Steppes, level 50, MinLevel 50) asks for one Tablet
# Transcript (11470) and no world row names a source for it: no creature drops
# it, no chest holds it, the take hands nothing over, and questers cannot buy
# items from vendors. The Tablet of the Seven stone (gameobject 169294) gives
# the transcript when it is used, no loot roll, so no gameobject_loot_template
# row holds it either and questworld's chest read never names it. Each names
# the required item and the gameobjects whose use hands it over.
GIVING_OBJECTS = {11470: (169294,)}


def giving_objects(items) -> frozenset:
    """The gameobject entries whose use hands over one of the required items
    `items` (GIVING_OBJECTS), for the object spawn read."""
    return frozenset(g for i in items for g in GIVING_OBJECTS.get(i, ()))


def scripted_entries() -> frozenset:
    """The creature entries whose spawns mark scripted ground, and those a quest
    has the member speak to (SPOKEN), for the spawn read (SPAWNS_SQL)."""
    scripted = (*SCRIPTED_KILLS.values(), *SCRIPTED_FOCI.values(), *SPOKEN.values())
    return frozenset(e for e, *_other in scripted)


# A member this near its target (yards) is already beside it: the use row is
# written with no walk. The module's creature reach is 8 yards.
USE_NEAR = 4.0

# A GROUP-BLOCKED QUEST ASKS FOR THIS MANY HELPERS when the world data names no
# group size (an elite objective): the asker and two make a party of three.
ELITE_HELPERS = 2
MAX_HELPERS = 4

# HOW LONG A MEMBER IS HELD FOR A CLASS QUEST IT MAKES NO PROGRESS ON. Six
# hours: a hunt takes three packs of HUNT_STALL_MINUTES (an hour and a half)
# and GIVE_UP_MINUTES (two hours) before it is asked for in guild chat, and the
# realm's far walk slots are few (nine tank warriors wait their turn at four a
# time, a walk taking up to half an hour), so a member that is making its way
# through the line has made progress inside six hours. One that has not
# (no quest taken, no kill or item counted, nothing handed in) is released
# from the hold, with its ask and its named blocker kept, so a quest nobody can
# finish never keeps a member out of the dungeons for ever.
OWED_HOURS = 6

# THE VERB A CROSS-CONTINENT CLASS QUEST USES. walk-to-spawn refuses a spawn on
# another map; the module's `cross-to-map map:<id>` row (kind='job', any bot,
# guild or roster) walks to the berth of the member's own faction's boat or
# zeppelin, waits for it to dock, boards, rides and walks off on the far
# continent. The module prices the route from its own transport catalogue and
# answers a refusal in the row's result: the bridge keeps no catalogue of its
# own. Overseer.Cross.Enable (default 0) and Overseer.Cross.AtOnce bound it.
CROSSING_VERB = "cross-to-map"
# The same-map ride (the Undercity to Grom'gol zeppelin never leaves map 0, so
# `cross-to-map` has nothing to name): `ride-to-stop map:<id> x:<x> y:<y>`, any
# point of the stop to reach. The module walks to the berth nearest the member,
# rides, and walks off at the stop nearest the point, as a crossing does, and
# answers in the same result.
RIDE_VERB = "ride-to-stop"
# The source action of a crossing row (guildjobs.source_for), apart from the
# class quest's walks so that none of their clocks read it.
CROSS_ACTION = ACTION + "-cross"
# A member is not asked to cross again for this long after its last crossing
# row: longer than the module's own 30 minute crossing backstop, so one
# crossing is in flight per member and a crossing back and forth never
# runs faster than one an hour.
CROSS_COOLDOWN_MINUTES = 35
# A refusal the module calls retryable (a fight, a dead character) is asked
# again sooner.
CROSS_RETRY_MINUTES = 10
# A cap refusal ("the realm already has as many crossings as it allows") is
# the realm being full rather than a fault of the seat, so refused seats
# spread over a shorter retry window instead of returning together (#2184).
CROSS_AT_ONCE_PREFIX = "the realm already has as many crossings as it allows"
CROSS_CAP_RETRY_MIN_MINUTES = 4
CROSS_CAP_RETRY_SPAN_MINUTES = 6


# THE REALM'S CROSSING CEILING (#4454), as the module's Overseer.Cross.AtOnce
# (its default is this 2). `cross-to-map` and `ride-to-stop` rows share it. The
# bridge reads CROSSINGS_AT_ONCE so the two are set together, and counts the
# rows still open before a planner asks for a crossing (cross_slots_free).
CROSSINGS_AT_ONCE = 2
# How long an open crossing row counts as under way: the module ends a crossing
# at 30 minutes, and a row left open past this is no longer one.
CROSS_OPEN_SECONDS = CROSS_COOLDOWN_MINUTES * 60


def cross_slots_free(open_rows, at_once=CROSSINGS_AT_ONCE):
    """The crossings the realm can still take, from the crossing rows still
    open (pending, claimed or verifying); None when the count could not be
    read."""
    if open_rows is None:
        return None
    return max(0, int(at_once) - int(open_rows))


def cross_wait_line(name) -> str:
    """The line of a member whose crossing waits for a free slot."""
    return "%s waits for a boat: every crossing the realm allows is taken" % name


def cross_slot_empty(status, detail) -> bool:
    """Whether a crossing row's answer leaves the slot it was given free: the
    module turned the member down (a fight, a flight) and not because the realm
    is full. A row still under way keeps its slot."""
    return str(status or "") == "error" and not is_cross_cap_refusal(detail)


def is_cross_cap_refusal(refusal) -> bool:
    """Whether `refusal` is the realm's concurrent-crossing cap refusal."""
    return str(refusal or "").startswith(CROSS_AT_ONCE_PREFIX)


def cross_cap_retry_minutes(name: str) -> int:
    """Deterministic spread in [4, 9] minutes for a crossing cap refusal."""
    offset = zlib.crc32(str(name or "").encode("utf-8")) % CROSS_CAP_RETRY_SPAN_MINUTES
    return CROSS_CAP_RETRY_MIN_MINUTES + offset


# A WALK TO THE BERTH THAT GIVES UP TWICE IS NOT ASKED EVERY TEN MINUTES
# (#870). The module calls its ground give-up retryable, and it is when a
# fight or a stuck step ended the walk; but when the road to the berth crosses
# ground far above the member's level, it gives up the same way every time.
# Three Alliance questers of level 15 were sent to the Menethil berth for
# Durotar every ten minutes for 44 hours (2026-10-18 to 2026-10-20), one of
# them 256 times, and each try took one of the realm's crossings at once. After
# this many such give-ups to one map, each inside CROSS_GROUND_HOLD_MINUTES of
# the last, the member is not asked to cross there again until that long after
# the last one: the module's own campaign crossing hands a dungeon back on the
# same count and for the same two hours (CrossingAttemptLimits).
CROSS_DIED_REFUSAL = "the character died on the way"
CROSS_DEATH_HOLD_MINUTES = 3 * 60
CROSS_GROUND_GAVE_UP = "the walk to the berth gave up on the ground"
# A crossing that held its place is a turn, not a refusal at once (#4062).
# cross_slot_empty used to say yes to every error, so a death or a ground
# give-up, minutes after setting out, left the place free and a loop could
# take it three times. The other error texts of the last 72 hours have a
# median under a minute and stay refusals at once. "N member(s) on neither
# map" keeps the rest of the module's sentence. The last two sentences are
# the module's words; those rows were absent from that window.
CROSS_TURN_TAKEN = frozenset(
    {
        CROSS_DIED_REFUSAL,
        CROSS_GROUND_GAVE_UP,
        "the last yards to the berth gave no step",
        "the character left the world on the way",
    }
)
_NEITHER_MAP = " member(s) on neither map"


def cross_turn_taken(detail) -> bool:
    """Whether this ending took the crossing's place. A refusal at once did not."""
    text = str(detail or "")
    if text in CROSS_TURN_TAKEN:
        return True
    head, mark, _rest = text.partition(_NEITHER_MAP)
    return bool(mark) and head.strip().isdigit()


CROSS_GROUND_ATTEMPTS = 2
CROSS_GROUND_HOLD_MINUTES = 2 * 60
# The module's refusals that say no crossing will come of asking, in its own
# words (overseer_decisions.h, CrossRefusal): the verb is switched off, or no
# transport serves the member's faction between the two maps. The destination
# stays a named MAP blocker for this long.
CROSS_WALLS = frozenset(
    {
        "crossing is off (Overseer.Cross.Enable)",
        "no transport the module knows sails from this map to that map for this faction",
        "the character is not a bot",
    }
)
HOSTILE_BERTH_WALL_PREFIX = "the berth on map "
HOSTILE_BERTH_WALL_INFIX = " stands in hostile ground, up to level "
CROSS_WALL_MINUTES = 6 * 60
# The module words NoRoute in a crossing row's detail, but its result carries a
# diagnostic in place of that literal: one clause per transport it tried
# (overseer_decisions.cpp, mod_overseer.cpp). Any of these says no transport
# serves the trip, so the map is walled like the literal (#678).
ROUTELESS_MARKERS = (
    "no berth at",
    "boarding and landing both select stop",
    "no transport's path names both maps",
    "no transport its faction may ride",
    "no transport is known that serves both",
    "no transport on this route calls there",
)


def is_cross_wall(refusal: str) -> bool:
    """Whether `refusal` is a module crossing refusal that holds the map for
    CROSS_WALL_MINUTES: one of CROSS_WALLS, or a berth standing in hostile
    ground the character cannot survive."""
    text = str(refusal or "")
    if text in CROSS_WALLS or any(m in text for m in ROUTELESS_MARKERS):
        return True
    return (
        text.startswith(HOSTILE_BERTH_WALL_PREFIX) and HOSTILE_BERTH_WALL_INFIX in text
    )


# THE HUNT'S CLOCK. A hunt that makes no progress (the quest's kill and item
# counts do not move) for HUNT_STALL_MINUTES is sent to another pack of the
# objective's spawns, at most MAX_REROLLS times; the last stall gives the quest
# up for GIVE_UP_MINUTES and the member asks guild chat for help instead
# (classask.py). The numbers come from the guild-step conventions in
# guildjobs.COOLDOWN_MINUTES: a farm or a door is asked of a member every 45
# minutes and a craft every 15, so a hunt is judged on 30 (a few respawn cycles
# of an ordinary creature, whose spawn time is 2 to 10 minutes, plus the walk,
# and under the 45 of a farm that would otherwise replace it). Three packs at
# 30 minutes is an hour and a half before the member gives the quest up, and
# 120 minutes is the cool-down the level walk and a sale use for a step that
# keeps failing, long enough that the member is not walked at the same quest
# every pass.
HUNT_STALL_MINUTES = 30
MAX_REROLLS = 2
GIVE_UP_MINUTES = 120
# Two walk rows in a row that ended in error or unchanged are a stall at once:
# the spawn cannot be reached.
FAILED_WALKS = 2

# NEVER A SPAWN WHOSE CREATURE IS THIS MANY LEVELS OR MORE OVER THE MEMBER. On
# the dev realm on 2026-10-06 members walked to spawns and were killed on the
# way or at them (8 of 163 class quest walks ended "died on the way to the
# spawn"). Three is the module's own lethal gap (LoneLegLimits::levelGap), and
# its hunt refuses a target that many levels or more over the character
# (OverseerDecisions::HuntGate, HUNT_LEVEL_GAP): a spawn exactly three over was
# walked to and its every hunt refused, so its objective never moved (#3319).
OVERLEVEL_MAX = 3

# A MEMBER THIS MANY LEVELS OVER A QUEST'S MIN LEVEL SOLOS IT INSTEAD OF
# ASKING FOR HELP (#1094). A level 28 paladin on Redemption (min level 12)
# waited 1h 22m for guild help that never came; at 16 over, the member should
# attempt the quest alone. The solo attempt still goes through the normal
# hunt: if it stalls, the STALLED blocker (in HELPABLE) asks for help.
OVERLEVEL_SOLO_GAP = 10
# AND WAITS FOR THAT HELP AT MOST THIS LONG (#1094). On 2026-10-19 the same
# paladin, level 29 and 17 over Redemption, asked the guild for it for an hour
# and more five times in a day after its solo hunt stalled: the stall's
# hold-off (GIVE_UP_MINUTES) and the run of asks (guildjobs.class_ask_streak)
# were the only bounds. From this long after the stall the quest yields to
# levelling until the member may hunt it alone again (guildjobs.outlevel_waits).
OVERLEVEL_HELP_WAIT_MINUTES = 30

# A SPAWN THE MODULE REFUSED, OR THAT A WALK DID NOT REACH, IS NOT ASKED OF THE
# SAME MEMBER AGAIN FOR THIS LONG: the member is sent to the next pack of the
# objective instead (guildjobs.class_avoid). These are the module's refusals
# that say the spawn or the way to it is the trouble, in its own words
# (SpawnWalkRefusal): the first step goes over a drop, the way crosses the
# other side's ground, the ground does not hold, the walk stopped getting
# nearer, ran out of time or ended in the member's death, and the spawn is not
# in the world, on this map or in season. The words that name the member's
# state (dead, in combat, held, in flight, a far walk wall) are not here: they
# say nothing about the spawn. The time is GIVE_UP_MINUTES, the hold a hunt
# gets when it stalled through every pack, so a refused spawn and a stalled
# pack are left alone for as long.
SPAWN_REFUSED_MINUTES = 120
# ONLY WORDS THAT SAY THE SPAWN OR THE WAY TO IT IS THE TROUBLE ARE HERE. A walk
# that ran out of time is not (it says the walk was slow, not that the spawn is
# out of reach), nor is anything that names the member's state.
#
# A ROAD THROUGH GROUND FAR ABOVE THE WALKER IS AS DEADLY ON THE NEXT PASS
# (mod-overseer's FarWalkRoadLimits, SpawnLethalRoad). It was in no list, so a
# quester was sent down the same road every pass: on 2026-10-20 one quester's
# walk to Deputy Willem was refused so five times in a row, and over two days
# the twenty questers' walks were refused 938 times in these words (#1295). It
# holds until the member has levelled, so it is a lasting refusal.
LETHAL_ROAD_REASON = "the road to the spawn crosses ground far above its level"
SPAWN_REFUSALS = frozenset(
    {
        "the first step toward the creature goes over a drop",
        "the way to the spawn crosses the other side's ground",
        "the ground toward the spawn does not hold",
        "stopped getting nearer the spawn",
        "died on the way to the spawn",
        "no such spawn in the world",
        "the spawn is on another map than the character",
        "the spawn belongs to a world event that is not running",
        LETHAL_ROAD_REASON,
    }
)
# A stall or a death on the way is a pack to leave for a short while, not two
# hours: the ground was passable on another try and a member that died comes
# back revived. The other words (a drop, ground that does not hold, the other
# side's ground, no such spawn) are lasting and keep SPAWN_REFUSED_MINUTES.
SPAWN_SHORT_REFUSALS = frozenset(
    {"stopped getting nearer the spawn", "died on the way to the spawn"}
)
SPAWN_SHORT_MINUTES = 30
# A WAY THAT KILLS THE MEMBER TWICE IS NOT A WAY (2026-10-08). The dwarf and the
# gnome warrior whose trainer stands in Stormwind died on the 15,000 yard land
# road three times in a morning, one thirty minute mark after another, because a
# death alone is a short mark and the trainer has one spawn. Two deaths on the
# way to the same spawn within DEATH_WINDOW_MINUTES hold the spawn for
# DEATH_BACKOFF_MINUTES, so the member levels where it is safe meanwhile.
DEATH_REASON = "died on the way to the spawn"
DEATHS_BEFORE_LONG_HOLD = 2
DEATH_WINDOW_MINUTES = 720
DEATH_BACKOFF_MINUTES = 360
# WHEN EVERY PACK IS LEFT, THE ONE LEFT LONGEST IS ASKED AGAIN once its mark is
# this old: a member is never reported stalled while a pack's mark is older.
SPAWN_RETRY_MINUTES = 30
# THE TRIED-STATE EPOCH. Rows of overseer_command with an id at or below this
# are not read as evidence that a pack is out of reach (refused_spawns,
# guildjobs.failed_class_walks): on 2026-10-06 they were filled by refusals the
# module has since fixed (a drop guard, held characters) and by hunts that ended
# because the bags were full. Row ids only grow, so the rows that were there at
# the deploy are ignored once, and the first row after it counts. Bump it past
# the newest row id when a fix makes the older rows untrustworthy again.
TRIED_EPOCH = 632500

# THE REALM'S FAR WALKS ARE FEW (mod-overseer's FarWalkBudgetGate: a handful
# under way at once on the whole realm, a couple of starts per bot per hour).
# A class quest walk the realm refuses for either wall is RETRYABLE: the wall
# moves, the member is not at fault and the spawn is not out of reach. The
# worldserver names the two walls in these words (FarWalkRefusal).
REALM_FULL_REASON = "the realm has as many far walks under way as it allows"
BOT_BUDGET_REASON = "this character has started as many far walks this hour as one may"
# A walk refused because another verb holds the character. The longest hold
# the module places is the one after a revival, 690 seconds; 32 of 163 class
# quest walks on 2026-10-06 were refused this way.
HELD_REASON = "character is held by another verb"
# HOW LONG A MEMBER IS LEFT ALONE AFTER EITHER REFUSAL. The realm wall: a far
# walk on the dev realm took 4 to 266 seconds to finish on 2026-10-06, so a slot
# frees within minutes; 15 minutes is three times the longest of those and more
# than the 10 minute cooldown any class row gets, so a refusal is asked again no
# sooner than a success would be. The member wall: a bot's starts leave the budget window one at a time
# over an hour, so asking sooner than half of it is another refusal; 30 minutes
# is also still inside the window of the oldest start, so no member waits more
# than the hour. Neither doubles: both are bounded by the wall's own clock.
REALM_FULL_BACKOFF_MINUTES = 15
BOT_BUDGET_BACKOFF_MINUTES = 30
# 690 seconds is 11.5 minutes: asked again at 12, the hold has lapsed.
HELD_BACKOFF_MINUTES = 12
# A hunt that killed its target and found no respawn due before its clock ran
# out (mod-overseer#871): a creature with one spawn comes back in many minutes
# (rare and single spawns take 10 to 120), so the member is left alone for
# 15, the same as a full realm, and asks again then; the second such answer in a
# row sends it to another pack (guildjobs.failed_class_walks).
NO_RESPAWN_REASON = "nothing respawns before the clock runs out"
NO_RESPAWN_BACKOFF_MINUTES = 15
# A hunt refused because no living creature of the entry stands in reach
# (mod-overseer answers it `later`). For a creature with SLOW_SPAWNS or fewer
# spawns in the world the one that was there is dead, and the next comes back
# after its `spawntimesecs`: the member waits that long (at least
# RESPAWN_MIN_MINUTES, at most RESPAWN_CAP_MINUTES) instead of asking every
# minute. The refusal is no failure: it never counts toward the hunt clock.
NO_LIVING_REASON = "no living creature of the entry within reach"
SLOW_SPAWNS = 2
RESPAWN_MIN_MINUTES = 5
RESPAWN_CAP_MINUTES = 30
# A SPAWN WALK ACROSS THE ISLAND'S SHORE (#2182). Teldrassil is an island on map
# 1; the module refuses a walk from it to a spawn on the mainland (or back) in
# these words (overseer_decisions.h, AcrossTheWater) and calls it retryable,
# because a ride row takes the boat. The bridge plans that ride (ISLAND_BOAT_STOP,
# guildjobs.class_boat_step); this refusal reaches it only for a member whose
# place it could not read, and asking again at once is the same answer, so it is
# left alone for ACROSS_WATER_BACKOFF_MINUTES, two hours like a refused spawn.
ACROSS_WATER_REASON = (
    "the destination is across the water from Teldrassil; the walk holds for the "
    "Rut'theran boat rather than swim"
)
ACROSS_WATER_BACKOFF_MINUTES = 120
# The Auberdine stop, as a point of it on map 1: the stop the module itself rides
# first for a member on the island (overseer_decisions.h, AUBERDINE_STOP_X/Y).
ISLAND_BOAT_STOP = (6341.38, 557.68)
BACKOFF_MINUTES = {
    ACROSS_WATER_REASON: ACROSS_WATER_BACKOFF_MINUTES,
    NO_RESPAWN_REASON: NO_RESPAWN_BACKOFF_MINUTES,
    REALM_FULL_REASON: REALM_FULL_BACKOFF_MINUTES,
    BOT_BUDGET_REASON: BOT_BUDGET_BACKOFF_MINUTES,
    HELD_REASON: HELD_BACKOFF_MINUTES,
}


class FarSlots:
    """The far walk slots the realm has free this pass, spent as a pass starts
    class quest walks so the bridge never writes more rows than the realm can
    take. `free` None means the count is unknown and nothing is held back."""

    def __init__(self, free=None):
        self.free = None if free is None else max(0, int(free))
        self.holders: set = set()

    def take(self, name) -> bool:
        """Spend one slot for `name`; False when none is left."""
        if name in self.holders:
            return True
        if self.free is not None:
            if self.free <= 0:
                return False
            self.free -= 1
        self.holders.add(name)
        return True

    def release(self, name) -> None:
        """Give back the slot `name` took, for a step the plan then refused."""
        if name in self.holders:
            self.holders.discard(name)
            if self.free is not None:
                self.free += 1


class CrossSlots(FarSlots):
    """The crossings the realm has room for this pass (cross_slots_free),
    spent as planners start them. `free` None means the count is unknown and
    nothing is held back. `waits` is the line of each member held for want of
    one: one sentence whatever the count, so it is logged once per wait. `held`
    is the line of each (name, command) that waits after it ran out of time
    (crosshold.holds)."""

    def __init__(self, free=None, held=None):
        super().__init__(free)
        self.waits: dict = {}
        self.held: dict = dict(held or {})

    def held_line(self, name, command) -> str:
        """Why `name` may not ask for this crossing now, "" when it may."""
        return self.held.get((name, command), "")

    def held_of(self, name) -> dict:
        """command -> why `name` may not ask for that crossing now."""
        return {c: line for (who, c), line in self.held.items() if who == name}

    def wait(self, name) -> str:
        """Record and return the line of a member held for want of a slot."""
        self.waits[name] = cross_wait_line(name)
        return self.waits[name]

    def rations(self, step) -> bool:
        """Whether `step` needs one of these slots: it rides a boat or
        zeppelin, and the count is known."""
        rows = getattr(step, "rows", ()) or ()
        return self.free is not None and bool(rows) and is_cross_row(rows[0].command)


# A member this near its hunting ground is hunting; this near a giver is there.
HUNT_REACH = 400.0
# Spawns this close are one pack, for choosing the densest part of a field.
PACK_YARDS = 120.0

# A DROPPER THIS POOR IS NOT HUNTED WHEN A BETTER ONE SPAWNS. The percent a
# creature's loot row gives a required item (DROP_SQL's `chance`): below this,
# one kill in a thousand, a hunt of it does not move the objective in two hours
# of play, so its spawns are no hunt target while another spawned creature
# drops the same item at this chance or more. Bronze Tube (item 4371) drops at
# 0.02 percent from the Bael'dun Excavators, the densest pack of its dropper
# spawns, and at 0.87 to 1.9 percent from a Venture Co. Machine Smith. An
# unknown chance (0) ranks nothing.
POOR_DROP_PERCENT = 0.1
# A creature of this rank or above (elite, rare elite, boss) is a group kill.
ELITE_RANK = 1

# Canonical acore_world text lives in questworld (#3768). These names are that text.
QUESTS_SQL, LATE_QUESTS_SQL = questworld.bind_class_range(
    sorts=", ".join(str(s) for s in sorted(CLASS_OF_SORT)),
    masks=", ".join(str(m) for m in SINGLE_CLASS_MASKS),
    death_knight=DEATH_KNIGHT,
    max_death_knight_quest_level=MAX_DEATH_KNIGHT_QUEST_LEVEL,
    max_quest_level=MAX_QUEST_LEVEL,
    max_handin_level=MAX_HANDIN_LEVEL,
)
GIVERS_SQL = questworld.GIVERS_SQL
GAMEOBJECT_GIVERS_SQL = questworld.GAMEOBJECT_GIVERS_SQL
STARTERS_SQL = questworld.STARTERS_SQL
CONDITIONS_SQL = questworld.CONDITIONS_SQL
TRAINED_SQL = questworld.TRAINED_SQL
USE_ITEMS_SQL = questworld.USE_ITEMS_SQL
FOCUS_OBJECTS_SQL = questworld.FOCUS_OBJECTS_SQL
SUMMONERS_SQL = questworld.SUMMONERS_SQL
HELD_SQL = questworld.HELD_SQL
OBJECT_SPAWNS_SQL = questworld.OBJECT_SPAWNS_SQL

# The Undercity Orb of Translocation that carries Blood Elves to map 530.
ISLE_ORB_ENTRY = 184503
ISLE_ORB_RACE = 10
# The walk ends this near the orb, inside the core's five yards for a use. The
# place radius of a spawn walk is 20: members "arrived" 9 to 19 yards off, one
# of them on the floor below, and every use was refused as too far.
ISLE_ORB_NEAR = 3
ISLE_ORB_SQL = questworld.isle_orb_sql(ISLE_ORB_ENTRY)

# Druid Teleport: Moonglade (18960), learned at level 10. Lands in Nighthaven
# (map 1, 7964 -2491), ~196 yards from Dendrite Starblaze (42334).
MOONGLADE_SPELL = 18960
MOONGLADE_MAP = 1
MOONGLADE_X = 7964.0
MOONGLADE_Y = -2491.0
MOONGLADE_RADIUS = 900.0
MOONGLADE_TELEPORT_MIN_YARDS = 500.0
MOONGLADE_ACTION = "moonglade"


def in_moonglade(map_id, x, y) -> bool:
    """Whether (map_id, x, y) lies in Moonglade (Nighthaven, Lake Elune'ara,
    Shrine of Remulos, Stormrage Barrow Dens)."""
    if map_id is None or x is None or y is None:
        return False
    if int(map_id) != MOONGLADE_MAP:
        return False
    return (
        math.hypot(float(x) - MOONGLADE_X, float(y) - MOONGLADE_Y) <= MOONGLADE_RADIUS
    )


def may_teleport_moonglade(member, spot) -> bool:
    """Whether `member` can cast Teleport: Moonglade (18960) to reach `spot`:
    online, alive, out of combat, knows 18960, `spot` is in Moonglade, and
    `member` stands on another map or further than MOONGLADE_TELEPORT_MIN_YARDS
    from `spot`."""
    if spot is None or not in_moonglade(spot.map_id, spot.x, spot.y):
        return False
    if not (getattr(member, "online", False) and getattr(member, "alive", False)):
        return False
    if getattr(member, "in_combat", False):
        return False
    if MOONGLADE_SPELL not in (getattr(member, "known", None) or ()):
        return False
    m_map = getattr(member, "map_id", None)
    if m_map is None or int(m_map) != MOONGLADE_MAP:
        return True
    mx, my = getattr(member, "x", None), getattr(member, "y", None)
    if mx is None or my is None:
        return False
    return (
        math.hypot(float(mx) - float(spot.x), float(my) - float(spot.y))
        > MOONGLADE_TELEPORT_MIN_YARDS
    )


def moonglade_spawns(book) -> frozenset:
    """Spawn guids in `book` whose coordinates lie in Moonglade."""
    out = set()
    for q in book.quests.values():
        for s in (*q.starters, *q.enders, *q.fields):
            if in_moonglade(s.map_id, s.x, s.y):
                out.add(int(s.guid))
        for u in q.uses:
            for s in u.spots:
                if in_moonglade(s.map_id, s.x, s.y):
                    out.add(int(s.guid))
    return frozenset(out)


SPAWNS_SQL = questworld.SPAWNS_SQL

# What one member holds: the quests in its log, the quests it has been
# rewarded, and the spells it knows (guildjobs reads the last already). A
# failed quest (STATUS_FAILED) is read too: it holds its log slot until dropped.
LOG_SQL = (
    "SELECT guid, quest, status, mobcount1, mobcount2, mobcount3, mobcount4, "
    "itemcount1, itemcount2, itemcount3, itemcount4, itemcount5, itemcount6, "
    "(mobcount1 + mobcount2 + mobcount3 + mobcount4 + itemcount1 + itemcount2 + "
    "itemcount3 + itemcount4 + itemcount5 + itemcount6) AS progress "
    "FROM character_queststatus "
    "WHERE guid IN ({guids}) AND quest IN ({quests}) AND status IN (1, 3, 5)"
)
REWARDED_SQL = (
    "SELECT guid, quest FROM character_queststatus_rewarded "
    "WHERE guid IN ({guids}) AND quest IN ({quests})"
)


@dataclass(frozen=True)
class Spawn:
    """A creature spawn row of the world, by its guid."""

    guid: int
    entry: int
    map_id: int
    x: float
    y: float
    name: str = ""
    rank: int = 0
    # The creature's top level; 0 when the row does not say.
    level: int = 0
    # The spawn's respawn time in seconds (`spawntimesecs`); 0 when not read.
    respawn: int = 0
    # The spawn's height; None when the row does not say (2026-10-09: a death
    # knight below Acherus is told from one standing on it by height alone).
    z: float | None = None
    # Scripted ground (SCRIPTED_KILLS, SCRIPTED_FOCI): the walk ends this near
    # the spawn (0: the place radius), and a focus's ground is a creature spawn.
    near: int = 0
    # True for a creature giver, or scripted creature ground; false for objects.
    creature: bool = False
    # A giver's FactionTemplate EnemyGroup (situation.deals_with), None when the
    # row does not say.
    enemy_group: int | None = None
    # Whether any quest uses this NPC as a starter or ender (None if unread).
    quest_holder: bool | None = None


@dataclass(frozen=True)
class Use:
    """One thing the quest has the member use, and where.

    `verb` is USE_HERE (item `item` used where the member stands, beside a
    gameobject of `targets`), USE_ITEM (item `item` used on a creature of `targets`) or
    USE_OBJECT (a gameobject of `targets` clicked: a chest that holds `count`
    of `item`, a stone that hands `count` of it over with no loot roll
    (GIVING_OBJECTS), or an objective gameobject when `item` is 0). `spots`
    are the
    spawns of the targets. `provided` is True for an item the quest hands over
    when it is taken (its StartItem, nothing else). `fetch` is the USE_OBJECT
    that gets `item` first, from the chests that hold it, for an item the take
    does not hand over; None when no chest holds it or the take hands it over.
    `summons` are the objective creatures the gameobjects of `targets` summon
    (THE TARGET IS SUMMONED), and `elite` is True when every one of them is
    elite (a group's fight). FLY_EYE is started at a gameobject of `targets`;
    its `summons` are the markers it sees and `quest` the quest its row names.
    TALK is a creature of `targets` heard out for `quest` (SPOKEN), and `ender`
    takes the quest in the same visit. USE_HERE with a `quest` brings the creature
    that is then heard out for it."""

    verb: str
    item: int = 0
    count: int = 1
    targets: tuple = ()
    spots: tuple = ()
    provided: bool = False
    fetch: Use | None = None
    summons: tuple = ()
    elite: bool = False
    # CAST_MAINHAND: the spell cast on the weapon.
    spell: int = 0
    # FLY_EYE: the quest whose buildings the Eye sees, and whether the running
    # module carries the order (Book.without_eye).
    quest: int = 0
    carried: bool = True
    # TALK: the spawn that takes the quest once it is heard. An item used where
    # the quest ends (ENDPOINT_USE_ITEMS), and its fetch: that place.
    ender: Spawn | None = None
    # USE_ITEM: used beside the creature, whose spell finds it (SEEKING_ITEMS).
    beside: bool = False


@dataclass(frozen=True)
class Quest:
    id: int
    title: str
    klass: int
    min_level: int
    races: int
    prev: int
    reward: int
    display: int
    group: int
    # (creature entry, count) to kill, and (item entry, count) to collect.
    kills: tuple = ()
    items: tuple = ()
    # A required gameobject objective (a negative RequiredNpcOrGo).
    objects: tuple = ()
    starters: tuple = ()
    enders: tuple = ()
    # Spawns of every creature that satisfies an objective.
    fields: tuple = ()
    # What the quest has the member use (use-item-on, use-gameobject), and the
    # item it hands over when taken (its StartItem).
    uses: tuple = ()
    provided: tuple = ()
    # Required items a creature with a spawn drops.
    droppable: frozenset = frozenset()
    # (required item, creature entry that drops it) for every dropper with a spawn.
    drops: tuple = ()
    # (item, creature entry) each USE_HERE source item the quest needs and
    # the creatures that drop it (a source field when a dropper spawns).
    source_drops: tuple = ()
    source_fields: tuple = ()
    # (kind, entry) of each non-creature start: a gameobject or an item.
    other_starts: tuple = ()
    # quest_template_addon.ExclusiveGroup: a positive group lets a player take
    # only one of its quests (taking or finishing one closes the rest).
    exclusive: int = 0
    # The quest's source items (ItemDrop1-4): what it uses and takes back when it
    # is abandoned. The take does NOT hand them over.
    sources: tuple = ()
    # The items the item the take hands over holds, opened (HELD_SQL): given too.
    held: tuple = ()
    # The quests whose NextQuestID names this one, sorted: with no PrevQuestID,
    # it is offered only once one of them is rewarded (THE CORE READS
    # NextQuestID TOO).
    after: tuple = ()
    # What the world's quest-available conditions need: a tuple of ways in, each
    # a tuple of quest ids that must all be rewarded; any one way opens it. The
    # quest 1647 needs 1646 rewarded, whatever other quests name it as their
    # NextQuestID. Empty when the world gives no rule the book can read (a quest
    # with any other kind of condition keeps the old reading).
    needs: tuple = ()
    # The items RewardItem1-4 hand over (the book's own reading of the reward).
    reward_items: tuple = ()
    # Whether the reward is also one item of a choice (RewardChoiceItemID1-6).
    reward_choice: bool = False
    # (item, quest id) for each item that starts this quest and is the reward of
    # a quest of the book: 1646 is started by item 6916, the reward of 1645.
    item_from: tuple = ()
    # (item, quest id) for each required item the reward of another quest of
    # the book hands over: 619 needs item 4457, the reward of 703 (#3469).
    rewarded_by: tuple = ()
    # ReqItemId1..6 in slot order (0 for an empty slot): character_queststatus
    # itemcountN counts toward slot N, so a credited item is matched by slot,
    # not by position in `items` (which compresses empty slots away).
    item_slots: tuple = ()
    # The four creature slots also include gaps and negative object credits.
    npc_slots: tuple = ()

    @property
    def spells(self) -> frozenset:
        return frozenset(s for s in (self.reward, self.display) if s)

    @property
    def rewards(self) -> bool:
        return bool(self.spells) and self.id not in NO_CLASS_REWARD

    def admits(self, race: int) -> bool:
        return not self.races or bool(int(self.races) & (1 << (int(race) - 1)))


def open_on_map(book: "Book", quest_log: dict, map_id: int) -> bool:
    """Whether `quest_log` has an open class quest in `book` whose current step
    (hand-in for STATUS_COMPLETE, objective spots or ender for STATUS_INCOMPLETE)
    lies on `map_id`. Used as the ferry's cold-start fallback before the first
    job pass has run."""
    if book is None or not quest_log:
        return False
    want = int(map_id)
    for qid, status in quest_log.items():
        if status == STATUS_COMPLETE:
            q = book.quests.get(qid) or book.late.get(qid)
            if q is not None and any(int(s.map_id) == want for s in q.enders):
                return True
        elif status == STATUS_INCOMPLETE:
            q = book.quests.get(qid)
            if q is None:
                continue
            work = (
                *q.fields,
                *q.source_fields,
                *(s for u in q.uses for s in u.spots),
            )
            spots = work or q.enders
            if any(int(s.map_id) == want for s in spots):
                return True
    return False


# LORD BANEHOLLOW (7623) AND SHADOWY POTION (18802 / SPELL 23179) (#4431).
# Lord Banehollow (entry 9516, map 1 Felwood Shadow Hold) has faction 1434,
# hostile to both Alliance and Horde, so own_side rightly keeps handins shut
# for any undisguised member. Drinking Shadowy Potion (item 18802, 6 gold at
# Gorzeeki Wildeyes 14437 on map 0) grants Taint of Shadow (spell 23179, 20m),
# opening the hand-in of 7623 and immediate take of 7624 in one trip.
BANEHOLLOW_QUEST = 7623
BANEHOLLOW_FOLLOWUP = 7624
SHADOWY_POTION_ITEM = 18802
TAINT_OF_SHADOW_SPELL = 23179
TAINT_OF_SHADOW_MINUTES = 20
SHADOWY_POTION_COPPER = 6 * 100 * 100
SHADOWY_POTION_DAILY_CAP = 2
# Niby the Almighty (14469) at (5414, -738, 345) stands above ground outside
# Shadow Hold, beyond the Jaedenar spawns. Never search by distance: entry
# 11020 ("Remains of Trey Lightforge") is faction 35 and nearer, but lies deep
# inside the cave surrounded by hostile faction 1434 spawns.
SHADOW_HOLD_SAFE_ENTRY = 14469
SHADOW_HOLD_SAFE_SQL = (
    "SELECT c.guid, c.id AS entry, c.map AS map_id, "
    "c.position_x AS x, c.position_y AS y, c.position_z AS z, "
    "ct.name AS name, 0 AS enemy_group "
    "FROM acore_world.creature c "
    "JOIN acore_world.creature_template ct ON ct.entry = c.id "
    "WHERE c.id = 14469 AND c.map = 1 "
    "ORDER BY c.guid "
    "LIMIT 1"
)

# CALL OF FIRE (1526) AND FIRE SAPTA (6636 / SPELL 8898).
# Minor Manifestation of Fire (creature 5893, spawn 170 on map 1) is invisible
# until the shaman drinks Fire Sapta (item 6636, spell 8898). A shaman holding
# 1526 without a Fire Sapta recovers one from Telf Joolam (creature 5900,
# spawn 3381 on map 1) via repeatable quest 1464 ("Fire Sapta"), which must
# not be blocked when 1464 is already in character_queststatus_rewarded.
CALL_OF_FIRE_QUEST = 1526
CALL_OF_FIRE_FOLLOWUP = 1527
FIRE_SAPTA_QUEST = 1464
FIRE_SAPTA_ITEM = 6636
FIRE_SAPTA_SPELL = 8898
FIRE_SAPTA_GIVER_ENTRY = 5900
FIRE_MANIFESTATION_ENTRY = 5893


@dataclass(frozen=True)
class Book:
    """Every class quest, and the reward groups they make."""

    quests: dict = field(default_factory=dict)
    # (class, reward spells) -> reward quest ids
    groups: dict = field(default_factory=dict)
    # Reward spells a trainer teaches: those groups are the trainer's, not a quest's.
    trained: frozenset = frozenset()
    # Spawns of the Undercity orb used to reach class quests on map 530.
    isle_orbs: tuple = ()
    # Quests past the classic cap, for the hand-in of a complete one alone
    # (`handins`): no move takes, hunts or owes one.
    late: dict = field(default_factory=dict)
    # Nearest neutral spawn outside Shadow Hold on map 1 where a warlock drinks
    # Shadowy Potion (18802) before walking in to Lord Banehollow (7623).
    banehollow_safe: Spawn | None = None

    def quest_ids(self) -> list:
        return sorted({*self.quests, *self.late})

    def quest(self, quest_id):
        """The Quest of a move, one past the classic cap too, or None."""
        qid = int(quest_id)
        return self.quests.get(qid) or self.late.get(qid)

    def delivers(self, member) -> frozenset:
        """The items the member's complete quests past the classic cap ask for
        at the hand-in."""
        return frozenset(
            i
            for q in self.late.values()
            if _status(member, q.id) == STATUS_COMPLETE
            for i, _n in q.items
        )

    def spell_ids(self) -> list:
        return sorted({s for q in self.quests.values() for s in q.spells})

    def plain(self) -> "Book":
        """The same book with no uses: what the planner works from while the
        worldserver does not carry the use verbs (classuse.py)."""
        if not any(q.uses for q in self.quests.values()):
            return self
        # A quest that had a use keeps no StartItem either: a Taming Rod asked
        # back is no delivery while nothing can use it (blocker_of, _unmet).
        quests = {
            i: replace(q, uses=(), provided=()) if q.uses else q
            for i, q in self.quests.items()
        }
        return replace(self, quests=quests)

    def without_eye(self) -> "Book":
        """The same book for a worldserver that does not carry `fly-eye`: the
        flight is named as what the quest waits for, and no row is written."""
        flown = {
            i: replace(
                q,
                uses=tuple(
                    replace(u, carried=False) if u.verb == FLY_EYE else u
                    for u in q.uses
                ),
            )
            for i, q in self.quests.items()
            if any(u.verb == FLY_EYE for u in q.uses)
        }
        return replace(self, quests={**self.quests, **flown}) if flown else self

    def watch_items(self) -> list:
        """The item entries to read from a member's bags: every use item, the
        items a use quest hands over and the items it requires."""
        out = set()
        for q in self.quests.values():
            # The item that starts a quest is read too: a member carrying it
            # takes the quest with no giver (wow-overseer#2297).
            out.update(i for i, _from in q.item_from)
            # A dropped item is read too: the hunt asks for what is still missing.
            out.update(i for i, _n in q.items if i in q.droppable)
            if q.uses:
                out.update(q.provided)
                out.update(i for i, _n in q.items)
                out.update(u.item for u in q.uses if u.item)
        if self.quest(BANEHOLLOW_QUEST) is not None:
            out.add(SHADOWY_POTION_ITEM)
        if self.quest(CALL_OF_FIRE_QUEST) is not None:
            out.add(FIRE_SAPTA_ITEM)
        return sorted(out)

    def use_entries(self) -> tuple:
        """(creature entries, gameobject entries) the uses target, for the
        spawn reads."""
        creatures, objects = set(), set()
        for q in self.quests.values():
            for u in q.uses:
                (creatures if u.verb == USE_ITEM else objects).update(u.targets)
                if u.fetch is not None:
                    objects.update(u.fetch.targets)
        return sorted(creatures), sorted(objects)


@dataclass(frozen=True)
class Move:
    """One thing a member does toward a class quest, or why it cannot."""

    kind: str
    quest: int = 0
    klass: int = 0
    spot: Spawn | None = None
    said: str = ""
    blocker: str = ""
    why: str = ""
    # For a blocker a guildmate can help with: how many helpers, the quest's
    # title, and the objective's spawn the group would go to.
    want: int = 0
    title: str = ""
    # For a USE move: what is used at `spot`.
    use: Use | None = None
    # For a CROSS move: the map id of the continent to cross to.
    to_map: int = -1


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def klass_of(row) -> int:
    """The one class a quest row belongs to, 0 when it names none or several."""
    mask = _int(row.get("classes"))
    if mask in SINGLE_CLASS_MASKS:
        return mask.bit_length()
    return CLASS_OF_SORT.get(_int(row.get("sort")), 0)


def _pairs(row, key, count, span, positive=True) -> tuple:
    out = []
    for i in range(1, span + 1):
        entry = _int(row.get("%s%d" % (key, i)))
        need = _int(row.get("%s%d" % (count, i)))
        if entry and (entry > 0) == positive and need > 0:
            out.append((abs(entry), need))
    return tuple(out)


def _spawn(r) -> Spawn:
    return Spawn(
        _int(r.get("guid")),
        _int(r.get("entry")),
        _int(r.get("map_id")),
        float(r.get("x") or 0.0),
        float(r.get("y") or 0.0),
        str(r.get("name") or ""),
        _int(r.get("rank")),
        _int(r.get("level")),
        _int(r.get("respawn")),
        None if r.get("z") is None else float(r.get("z")),
        0,
        bool(_int(r.get("creature"))),
        quest_holder=None
        if r.get("quest_holder") is None
        else bool(_int(r["quest_holder"])),
    )


def _givers(giver_rows) -> tuple:
    """Quest start and end spawns from GIVERS_SQL, including object starts."""
    starts, ends = {}, {}
    for r in giver_rows or ():
        side = starts if r.get("role") == "start" else ends
        spawn = replace(
            _spawn(r),
            creature=bool(_int(r.get("creature"), 1)),
            enemy_group=r.get("enemy_group"),
        )
        side.setdefault(_int(r.get("quest")), []).append(spawn)
    return starts, ends


def _spawns_by_entry(spawn_rows) -> dict:
    out = {}
    for r in spawn_rows or ():
        out.setdefault(_int(r.get("entry")), []).append(_spawn(r))
    return out


def _ground(by_entry, mark):
    """The spawn a SCRIPTED_KILLS or SCRIPTED_FOCI entry names, None when the
    spawn read does not hold it."""
    entry, guid = mark
    return next((s for s in by_entry.get(entry, ()) if s.guid == guid), None)


def _with_scripted_kills(by_entry) -> dict:
    """`by_entry` with each script-summoned creature that has no spawn row at the
    ground its script watches (SCRIPTED_KILLS): a spawn of its own entry there."""
    out = dict(by_entry)
    for kill, mark in SCRIPTED_KILLS.items():
        ground = _ground(by_entry, mark)
        if ground is not None and not out.get(kill):
            out[kill] = [
                replace(
                    ground,
                    entry=kill,
                    rank=0,
                    level=0,
                    near=SCRIPTED_NEAR,
                    creature=True,
                )
            ]
    return out


def _droppers(loot_rows) -> dict:
    out = {}
    for r in loot_rows or ():
        out.setdefault(_int(r.get("item")), set()).add(_int(r.get("entry")))
    return out


def _poor_droppers(loot_rows, by_entry) -> dict:
    """item entry -> the creature entries that drop it too poorly to hunt.

    A dropper is poor when every loot row of it for the item states a chance
    under POOR_DROP_PERCENT (a 0 is an unknown chance and makes it not poor) and
    another dropper of the item that has a spawn (`by_entry`) states one at or
    over it. An item whose spawned droppers are all poor, or whose chances are
    unknown, has none: the hunt is then as it was."""
    chances: dict = {}
    for r in loot_rows or ():
        try:
            chance = float(r.get("chance") or 0)
        except (TypeError, ValueError):
            chance = 0.0
        seen = chances.setdefault(_int(r.get("item")), {})
        seen.setdefault(_int(r.get("entry")), []).append(chance)
    out: dict = {}
    for item, by_creature in chances.items():
        # `by_entry` holds only creatures with a spawn row: a better dropper
        # nobody can meet must not make another one poor.
        spawned = {e: cs for e, cs in by_creature.items() if by_entry.get(e)}
        if not any(c >= POOR_DROP_PERCENT for cs in spawned.values() for c in cs):
            continue
        poor = {
            e for e, cs in spawned.items() if all(0 < c < POOR_DROP_PERCENT for c in cs)
        }
        if poor:
            out[item] = frozenset(poor)
    return out


def _targets(rows, key="item", value="target") -> dict:
    """item entry -> the sorted entries a use read names for it."""
    out: dict = {}
    for r in rows or ():
        out.setdefault(_int(r.get(key)), set()).add(_int(r.get(value)))
    return {k: tuple(sorted(v - {0})) for k, v in out.items()}


def _spot_items(rows) -> frozenset:
    """The items used beside their creature: the world marks them (`seeks`) and
    SEEKING_ITEMS lets them."""
    marked = {_int(r.get("item")) for r in rows or () if _int(r.get("seeks"))}
    return frozenset(marked & SEEKING_ITEMS)


def _focus_targets(rows) -> dict:
    """item entry -> the spell-focus gameobject entries (FOCUS_OBJECTS_SQL rows
    carry the focus; FOCUS_ITEMS says which item works at which)."""
    by_focus: dict = {}
    for r in rows or ():
        by_focus.setdefault(_int(r.get("focus")), set()).add(_int(r.get("entry")))
    out = {
        item: tuple(sorted(by_focus.get(focus, set()) - {0}))
        for item, focus in FOCUS_ITEMS.items()
        if by_focus.get(focus)
    }
    # A cast quest is keyed (CAST_MAINHAND, quest): no item entry collides.
    for qid, (_spell, focus) in MAINHAND_CASTS.items():
        if by_focus.get(focus):
            out[(CAST_MAINHAND, qid)] = tuple(sorted(by_focus[focus] - {0}))
    return out


def _summoners(rows) -> dict:
    """creature entry -> (the sorted goober entries that summon it, its rank),
    from SUMMONERS_SQL's rows."""
    by_creature: dict = {}
    ranks: dict = {}
    for r in rows or ():
        creature, entry = _int(r.get("creature")), _int(r.get("entry"))
        if creature and entry:
            by_creature.setdefault(creature, set()).add(entry)
            ranks[creature] = _int(r.get("rank"))
    return {c: (tuple(sorted(g)), ranks[c]) for c, g in by_creature.items()}


def _held(rows) -> dict:
    """container item -> the sorted items it holds, from HELD_SQL's rows."""
    return _targets(rows, "container", "item")


def _summoned(creatures, aims):
    """The USE_OBJECT at the gameobjects that summon `creatures` (those with no
    spawn row), None when none of them has a summoner the data names."""
    _item_aims, _chests, creature_spawns, object_spawns = aims[:4]
    summoners = aims[5] if len(aims) > 5 else {}
    named = [c for c in creatures if c in summoners and not creature_spawns.get(c)]
    if not named:
        return None
    targets = tuple(sorted({g for c in named for g in summoners[c][0]}))
    spots = tuple(s for g in targets for s in object_spawns.get(g, ()))
    elite = all(summoners[c][1] >= ELITE_RANK for c in named)
    return Use(USE_OBJECT, 0, 1, targets, spots, summons=tuple(named), elite=elite)


def _provided(r) -> tuple:
    """The item the quest hands over when it is taken: its StartItem, or ()."""
    entry = _int(r.get("provided0"))
    return (entry,) if entry else ()


def _sources(r) -> tuple:
    """The quest's source items (ItemDrop1-4), which the take does not hand
    over: the quest uses them and takes them back when it is abandoned."""
    seen = []
    for i in range(1, 5):
        entry = _int(r.get("source%d" % i))
        if entry and entry not in seen:
            seen.append(entry)
    return tuple(seen)


def _endpoint_use(use, enders):
    """A use made where the quest ends, and the fetch before it: both know that
    place, so one visit goes on from the chest to the hand-in (#4431)."""
    ender = next(iter(enders), None)
    fetch = None if use.fetch is None else replace(use.fetch, ender=ender)
    return replace(use, spots=enders, ender=ender, fetch=fetch)


def _chest_fetch(item, aims):
    """The USE_OBJECT that gets `item` from the chests that hold it, None when
    no chest does."""
    _item_aims, chests, _creature_spawns, object_spawns = aims[:4]
    found = chests.get(item, ())
    if not found:
        return None
    spots = tuple(s for g in found for s in object_spawns.get(g, ()))
    return Use(USE_OBJECT, item, 1, found, spots)


def _item_use(item, provided, aims, counted=frozenset()):
    """The Use of one item the member uses: beside a spell-focus gameobject
    (USE_HERE), or on a creature (USE_ITEM); None when it has no target. An
    item the take does not hand over carries the chest it is fetched from.
    `counted` are the creatures the quest counts: an item used beside its creature
    goes to one of them when it serves several quests."""
    item_aims, _chests, creature_spawns, object_spawns = aims[:4]
    focus = aims[4] if len(aims) > 4 else {}
    handed = item in provided
    fetch = None if handed else _chest_fetch(item, aims)
    foci = focus.get(item, ())
    if foci:
        spots = tuple(s for g in foci for s in object_spawns.get(g, ()))
        if item in OWN_FOCUS:
            spots = tuple(s for s in spots if int(s.guid) == OWN_FOCUS[item])
        if not spots:
            spots = _scripted_focus(item, creature_spawns)
        return Use(USE_HERE, item, 1, foci, spots, handed, fetch)
    targets = item_aims.get(item, ())
    if targets:
        beside = len(aims) > 6 and item in aims[6]
        if beside:
            targets = tuple(t for t in targets if t in counted) or targets
        spots = tuple(s for t in targets for s in creature_spawns.get(t, ()))
        return Use(USE_ITEM, item, 1, targets, spots, handed, fetch, beside=beside)
    return None


def _scripted_focus(item, creature_spawns) -> tuple:
    """The ground beside which a script summons the spell focus `item` works at
    (SCRIPTED_FOCI), as a spawn the walk ends SCRIPTED_FOCUS_NEAR yards from.
    A quest starter or ender would linger on arrival and refuse the use."""
    mark = SCRIPTED_FOCI.get(FOCUS_ITEMS.get(item))
    ground = _ground(creature_spawns, mark) if mark else None
    if ground is None or ground.quest_holder is not False:
        return ()
    return (replace(ground, near=SCRIPTED_FOCUS_NEAR, creature=True),)


def _uses(r, items, provided, droppers, aims) -> tuple:
    """The Uses of one quest: items used beside a forge or on creatures (each
    fetched first from a chest when the take does not hand it over), chests
    that hold a required item no creature drops, stones that hand a required
    item over with no loot row (GIVING_OBJECTS), and gameobject objectives.

    `aims` is (item -> creature entries, item -> chest entries, spawns by
    creature entry, spawns by gameobject entry, item -> spell-focus
    gameobject entries, creature -> its summoners and rank, the items used beside
    their creature). `provided` holds what the take hands over and what that holds
    (HELD_SQL)."""
    _item_aims, chests, creature_spawns, object_spawns = aims[:4]
    out = []
    required = [i for i, _n in items]
    counted = frozenset(e for e, _n in _pairs(r, "npc", "npc_count", 4, True))
    for item in dict.fromkeys([*provided, *_sources(r), *required]):
        if item in ENDPOINT_USE_ITEMS:
            fetch = None if item in provided else _chest_fetch(item, aims)
            out.append(Use(USE_HERE, item, 1, (), (), item in provided, fetch))
            continue
        use = _item_use(item, provided, aims, counted)
        if use is not None:
            out.append(use)
    for item, count in items:
        if item in provided or any(
            creature_spawns.get(e) for e in droppers.get(item, ())
        ):
            continue
        found = chests.get(item, ())
        if found:
            spots = tuple(s for g in found for s in object_spawns.get(g, ()))
            out.append(Use(USE_OBJECT, item, count, found, spots))
            continue
        # An item no chest holds that a gameobject hands over when it is used
        # (GIVING_OBJECTS): no loot row names the source, so the pair is
        # written in the book and the use takes it at the stone.
        given = GIVING_OBJECTS.get(item, ())
        if given:
            spots = tuple(s for g in given for s in object_spawns.get(g, ()))
            out.append(Use(USE_OBJECT, item, count, given, spots))
            continue
        # A dropper no spawn row holds that a gameobject summons: the item is
        # counted carried once the summoned creature is looted.
        use = _summoned(sorted(droppers.get(item, ())), aims)
        if use is not None:
            out.append(replace(use, item=item, count=count))
    flight = _eye_flight(r, object_spawns)
    if flight is not None:
        out.append(flight)
    for entry, count in _pairs(r, "npc", "npc_count", 4, True):
        if flight is not None and entry in flight.summons:
            continue
        if entry in RELEASED_KILLS:
            # Used, not hunted: the freed creature comes to the member.
            freers = RELEASED_KILLS[entry]
            spots = tuple(s for g in freers for s in object_spawns.get(g, ()))
            out.append(Use(USE_OBJECT, 0, count, freers, spots, summons=(entry,)))
            continue
        use = _summoned((entry,), aims)
        if use is not None:
            out.append(replace(use, count=count))
    for entry, count in _pairs(r, "npc", "npc_count", 4, False):
        spots = tuple(object_spawns.get(entry, ()))
        out.append(Use(USE_OBJECT, 0, count, (entry,), spots))
    cast = _mainhand_cast(_int(r.get("id")), aims)
    if cast is not None:
        out.append(cast)
    qid = _int(r.get("id"))
    if qid in SPOKEN:
        called = next((i for i, u in enumerate(out) if u.verb == USE_HERE), None)
        if called is not None:
            # The use brings what is spoken to: the talk follows it (#4431).
            out[called] = replace(out[called], quest=qid)
            return tuple(out)
        creature = SPOKEN[qid][0]
        spots = tuple(creature_spawns.get(creature, ()))
        out.append(Use(TALK, targets=(creature,), spots=spots, quest=qid))
    return tuple(out)


def _eye_flight(r, object_spawns):
    """The FLY_EYE Use of a quest in EYE_FLIGHTS whose row asks for its markers,
    else None."""
    qid = _int(r.get("id"))
    mechanisms, markers = EYE_FLIGHTS.get(qid, ((), ()))
    asked = {entry for entry, _n in _pairs(r, "npc", "npc_count", 4, True)}
    if not asked.intersection(markers):
        return None
    spots = tuple(s for g in mechanisms for s in object_spawns.get(g, ()))
    return Use(FLY_EYE, 0, 1, mechanisms, spots, summons=markers, quest=qid)


def _mainhand_cast(qid, aims):
    """The CAST_MAINHAND Use of a quest in MAINHAND_CASTS, None when it is not
    one or the forge's gameobject rows were not read."""
    if qid not in MAINHAND_CASTS:
        return None
    focus = aims[4] if len(aims) > 4 else {}
    foci = focus.get((CAST_MAINHAND, qid), ())
    if not foci:
        return None
    object_spawns = aims[3]
    # The core requires a Runeforge within 10 yards. Finish at eight yards
    # to leave room for movement between arrival and the cast.
    spots = tuple(replace(s, near=8) for g in foci for s in object_spawns.get(g, ()))
    return Use(CAST_MAINHAND, 0, 1, foci, spots, spell=MAINHAND_CASTS[qid][0])


def _quest(
    r,
    klass,
    starts,
    ends,
    by_entry,
    droppers,
    aims,
    others=None,
    held=None,
    poor=None,
) -> Quest:
    kills = _pairs(r, "npc", "npc_count", 4, True)
    items = _pairs(r, "item", "item_count", 6)
    entries = {e for e, _n in kills}
    for item, _n in items:
        entries |= droppers.get(item, set()) - (poor or {}).get(item, frozenset())
    qid = _int(r.get("id"))
    provided = _provided(r)
    inside = tuple(i for p in provided for i in (held or {}).get(p, ()))
    enders = tuple(ends.get(qid, ()))
    uses = tuple(
        _endpoint_use(use, enders)
        if use.verb == USE_HERE and use.item in ENDPOINT_USE_ITEMS
        else replace(use, ender=next(iter(enders), None))
        if use.verb == TALK
        else use
        for use in _uses(r, items, provided + inside, droppers, aims)
    )
    source_drops = tuple(
        (use.item, e)
        for use in uses
        if use.verb == USE_HERE
        for e in sorted(droppers.get(use.item, ()))
        if by_entry.get(e)
    )
    source_fields = tuple(
        (use.item, sp)
        for use in uses
        if use.verb == USE_HERE
        for e in sorted(droppers.get(use.item, ()))
        if by_entry.get(e)
        for sp in by_entry.get(e, ())
    )
    return Quest(
        qid,
        str(r.get("title") or ""),
        klass,
        _int(r.get("min_level")),
        _int(r.get("races")),
        abs(_int(r.get("prev"))),
        _int(r.get("reward")),
        _int(r.get("display")),
        _int(r.get("grp")),
        kills,
        items,
        _pairs(r, "npc", "npc_count", 4, False),
        tuple(starts.get(qid, ())),
        enders,
        tuple(s for e in sorted(entries) for s in by_entry.get(e, ())),
        uses,
        provided,
        frozenset(
            i for i, _n in items if any(by_entry.get(e) for e in droppers.get(i, ()))
        ),
        tuple(
            (i, e)
            for i, _n in items
            for e in sorted(droppers.get(i, ()))
            if by_entry.get(e)
        ),
        source_drops,
        source_fields,
        tuple((others or {}).get(qid, ())),
        max(0, _int(r.get("exclusive"))),
        _sources(r),
        inside,
        reward_items=tuple(
            i for i in (_int(r.get("ritem%d" % n)) for n in range(1, 5)) if i > 0
        ),
        reward_choice=any(_int(r.get("choice%d" % n)) > 0 for n in range(1, 7)),
        item_slots=tuple(_int(r.get("item%d" % n)) for n in range(1, 7)),
        npc_slots=tuple(_int(r.get("npc%d" % n)) for n in range(1, 5)),
    )


def _orphan(quest: Quest) -> bool:
    """A quest nothing starts: no creature, gameobject or item, and no earlier
    quest in a chain to offer it. On the dev realm (2026-10-08) the level 10
    racial priest spell quests (Desperate Prayer, Hex of Weakness, Stars of
    Elune and the rest) are all of this kind: retired in 3.3.5, their spells
    taught by the class trainer, and each one blocked a priest of both guilds
    for good with 'has no giver creature in the world data'."""
    return not quest.starters and not quest.other_starts and not quest.prev


def _other_starts(rows) -> dict:
    """quest -> sorted (kind, entry) of the gameobjects and items that start it."""
    out: dict = {}
    for r in rows or ():
        out.setdefault(_int(r.get("quest")), set()).add(
            (str(r.get("kind") or ""), _int(r.get("entry")))
        )
    return {k: tuple(sorted(v)) for k, v in out.items()}


def build(
    quest_rows,
    giver_rows,
    spawn_rows,
    loot_rows,
    trained_rows=(),
    use_rows=(),
    chest_rows=(),
    object_rows=(),
    focus_rows=(),
    start_rows=None,
    every=False,
    summon_rows=(),
    held_rows=(),
    condition_rows=(),
    isle_orb_rows=(),
    late_rows=(),
    banehollow_safe=None,
) -> Book:
    """The Book from the world's rows.

    `giver_rows` are GIVERS_SQL's, `spawn_rows` SPAWNS_SQL's for every creature
    an objective names (a creature to kill, one that drops a required item, or
    one an item is used on) and `loot_rows` questworld.DROP_SQL's. `use_rows` are
    USE_ITEMS_SQL's, `chest_rows` questworld.OBJECT_LOOT_SQL's and `object_rows`
    OBJECT_SPAWNS_SQL's: with none of them no quest has a use, as on a world
    read before the verbs existed. `start_rows` are STARTERS_SQL's: the quests a
    gameobject or an item starts. `summon_rows` are SUMMONERS_SQL's over the
    objective creatures, and `held_rows` HELD_SQL's over the items the takes
    hand over. `condition_rows` are CONDITIONS_SQL's: what each quest needs
    rewarded before it is offered (Quest.needs).
    isle_orb_rows are spawns of the Undercity Orb that brings Blood Elves to
    map 530. `late_rows` are LATE_QUESTS_SQL's, whose enders are in `giver_rows`:
    they make Book.late.
    """
    starts, ends = _givers(giver_rows)
    others = _other_starts(start_rows)
    by_entry = _with_scripted_kills(_spawns_by_entry(spawn_rows))
    droppers = _droppers(loot_rows)
    poor = _poor_droppers(loot_rows, by_entry)
    aims = (
        _targets(use_rows),
        _targets(chest_rows, "item", "entry"),
        by_entry,
        _spawns_by_entry(object_rows),
        _focus_targets(focus_rows),
        _summoners(summon_rows),
        _spot_items(use_rows),
    )
    held = _held(held_rows)
    quests = {}
    for r in quest_rows or ():
        klass = klass_of(r)
        if klass or every:
            quest = _quest(
                r, klass, starts, ends, by_entry, droppers, aims, others, held, poor
            )
            # With the other starters read (start_rows given), a quest nothing
            # starts is not a class quest anyone can have.
            if start_rows is not None and _orphan(quest):
                continue
            quests[_int(r.get("id"))] = quest
    quests = _with_openers(quests, quest_rows)
    quests = _with_conditions(quests, condition_rows)
    groups = {}
    for q in quests.values():
        if q.rewards:
            groups.setdefault((q.klass, tuple(sorted(q.spells))), []).append(q.id)
    trained = frozenset(_int(r.get("spell")) for r in trained_rows or ())
    isle_orbs = tuple(
        _spawn(r)
        for r in isle_orb_rows or ()
        if _int(r.get("entry")) == ISLE_ORB_ENTRY and _int(r.get("map_id")) == 0
    )
    safe_spot = _banehollow_safe(banehollow_safe)
    return Book(
        quests,
        {k: sorted(v) for k, v in groups.items()},
        trained,
        isle_orbs,
        _late(late_rows, quests, ends),
        safe_spot,
    )


def _banehollow_safe(rows) -> Spawn | None:
    """Pick Niby the Almighty (SHADOW_HOLD_SAFE_ENTRY) on map 1, or None."""
    if rows is None:
        return None
    items = (rows,) if isinstance(rows, (dict, Spawn)) else rows
    for item in items:
        spot = _spawn(item) if isinstance(item, dict) else item
        if int(spot.entry) == SHADOW_HOLD_SAFE_ENTRY and int(spot.map_id) == 1:
            return spot
    return None


def _late(rows, quests, ends) -> dict:
    """quest id -> Quest of each LATE_QUESTS_SQL row the book does not hold: its
    enders and what it asks for, with no starter and no objective spawn."""
    aims = ({}, {}, {}, {}, {}, {})
    return {
        _int(r.get("id")): _quest(r, klass_of(r), {}, ends, {}, {}, aims)
        for r in rows or ()
        if klass_of(r) and _int(r.get("id")) not in quests
    }


def _with_openers(quests, quest_rows) -> dict:
    """`quests` with each one's Quest.after: the book's quests whose NextQuestID
    names it."""
    after: dict = {}
    for r in quest_rows or ():
        qid, nxt = _int(r.get("id")), _int(r.get("next"))
        if qid in quests and nxt in quests and nxt != qid:
            after.setdefault(nxt, set()).add(qid)
    return {
        i: replace(q, after=tuple(sorted(after[i]))) if i in after else q
        for i, q in quests.items()
    }


def _needs(rows) -> dict:
    """quest -> ways in, each a sorted tuple of quest ids that must be rewarded,
    from CONDITIONS_SQL's rows. A quest with any row the book cannot read (a
    quest that must NOT be taken, a negated rule, another kind of condition)
    gets no entry: it keeps the NextQuestID reading, never a guess."""
    by_quest: dict = {}
    for r in rows or ():
        by_quest.setdefault(_int(r.get("quest")), []).append(r)
    out: dict = {}
    for qid, quest_rows in by_quest.items():
        ways: dict = {}
        readable = True
        for r in quest_rows:
            kind, state = _int(r.get("kind")), _int(r.get("value2"))
            rewarded = kind == 8 or (kind == 47 and state == QUEST_STATE_REWARDED)
            if not rewarded or _int(r.get("negative")) or not _int(r.get("value1")):
                readable = False
                break
            ways.setdefault(_int(r.get("grp")), set()).add(_int(r.get("value1")))
        if readable and ways:
            out[qid] = tuple(tuple(sorted(w)) for _g, w in sorted(ways.items()))
    return out


def _with_conditions(quests, rows) -> dict:
    """`quests` with each one's Quest.needs, Quest.item_from: the items that
    start it which the reward of a quest of the book hands over, and
    Quest.rewarded_by: the required items such a reward hands over."""
    needs = _needs(rows)
    given: dict = {}
    for q in quests.values():
        for item in q.reward_items:
            given.setdefault(item, set()).add(q.id)
    out = {}
    for i, q in quests.items():
        fix = {}
        if i in needs:
            fix["needs"] = needs[i]
        starts = [item for kind, item in q.other_starts if kind == "item"]
        from_ = _rewarded(starts, given, i)
        if from_:
            fix["item_from"] = from_
        rewarded_by = _rewarded([item for item, _n in q.items], given, i)
        if rewarded_by:
            fix["rewarded_by"] = rewarded_by
        out[i] = replace(q, **fix) if fix else q
    return out


def _rewarded(items, given, quest_id) -> tuple:
    """(item, quest id), sorted, for each of `items` the reward of a quest
    other than `quest_id` hands over (`given`: item -> those quests)."""
    return tuple(
        sorted(
            (item, src)
            for item in items
            for src in given.get(item, ())
            if src != quest_id
        )
    )


def chain(book: Book, quest_id: int) -> list:
    """The quests from the first of the chain to `quest_id`, oldest first. A
    quest the book does not hold ends the walk back (a prerequisite of another
    class's or an unreadable one)."""
    out, seen, at = [], set(), int(quest_id)
    while at and at in book.quests and at not in seen:
        seen.add(at)
        out.append(at)
        at = book.quests[at].prev
    return out[::-1]


def has_reward(book: Book, member, key) -> bool:
    """True when the member knows the reward's spells, or has been rewarded
    any quest that grants them."""
    klass, spells = key
    if any(s in member.known for s in spells):
        return True
    done = member.quests_done
    return any(q in done for q in book.groups.get(key, ()))


def _yards(member, spawn) -> float:
    return math.hypot(float(member.x) - spawn.x, float(member.y) - spawn.y)


def _nearest(member, spawns):
    """The spawn nearest the member on its map, None when none is."""
    here = [s for s in spawns if int(s.map_id) == int(member.map_id)]
    return min(here, key=lambda s: (_yards(member, s), s.guid)) if here else None


def own_side(member, givers) -> list:
    """The givers of a quest that deal with the member's side (#4506). A quest
    both sides may do has a giver on each, and the nearest one alone sent
    Alliance shamans to the Horde's shaman trainers for Elemental Mastery."""
    return [s for s in givers if situation.deals_with(s.enemy_group, member.race)]


def _avoids(spawn, avoid) -> bool:
    return any(
        int(spawn.map_id) == int(m)
        and math.hypot(spawn.x - x, spawn.y - y) <= PACK_YARDS
        for m, x, y in avoid or ()
    )


def _densest(member, spawns, avoid=()):
    """The spawn on the member's map with the most others within PACK_YARDS,
    the nearest of those; None when none is on the map. A spawn within
    PACK_YARDS of a place in `avoid` ((map, x, y), a pack already tried) is
    left out."""
    here = [
        s
        for s in spawns
        if int(s.map_id) == int(member.map_id) and not _avoids(s, avoid)
    ]
    if not here:
        return None
    packs = _pack_sizes(here)
    best = min(
        range(len(here)),
        key=lambda i: (-packs[i], _yards(member, here[i]), here[i].guid),
    )
    return here[best]


def _pack_sizes(here) -> list:
    """For each spawn of `here`, how many spawns of `here` (itself included)
    stand within PACK_YARDS of it.

    Each spawn is measured only against the spawns of its own and the eight
    neighbouring grid cells, not against every other spawn (#833, 2026-10-18:
    after the first cut, the all-pairs count, run for each hunt move of each
    member twice a pass, was still 85% of a synthetic guild job plan of 200
    quests x 150 spawns x 142 members). A cell is a yard wider than
    PACK_YARDS, so two spawns within PACK_YARDS are always in neighbouring
    cells, float rounding at a cell edge included."""
    if not all(math.isfinite(s.x) and math.isfinite(s.y) for s in here):
        # No grid cell for a coordinate that is not a number: measure all pairs.
        return [
            sum(1 for o in here if math.hypot(o.x - s.x, o.y - s.y) <= PACK_YARDS)
            for s in here
        ]
    cell = PACK_YARDS + 1.0
    cells: dict = {}
    keys = []
    for i, s in enumerate(here):
        key = (math.floor(s.x / cell), math.floor(s.y / cell))
        keys.append(key)
        cells.setdefault(key, []).append(i)
    out = []
    for s, (cx, cy) in zip(here, keys, strict=True):
        n = 0
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in cells.get((cx + dx, cy + dy), ()):
                    o = here[j]
                    if math.hypot(o.x - s.x, o.y - s.y) <= PACK_YARDS:
                        n += 1
        out.append(n)
    return out


# The two classic continents, by map id, for the crossing sentence.
CONTINENTS = {0: "Eastern Kingdoms", 1: "Kalimdor"}


def far_map(member, spawns) -> int:
    """The classic continent a class quest's spawns are on when none is on the
    member's map and the member stands on the other one, else -1: the member
    must cross to get there (a boat, a zeppelin), as a player does."""
    here = member.map_id
    if here is None or int(here) not in CONTINENTS:
        return -1
    other = {int(s.map_id) for s in spawns if int(s.map_id) in CONTINENTS}
    other.discard(int(here))
    if not other or any(int(s.map_id) == int(here) for s in spawns):
        return -1
    return min(other)


# THE WAY BACK TO MAP 530 (#2052). A Draenei's class quests are set on the
# isles it started on, map 530, and since an outgrown islander takes its level
# crossing with one still open, a member can stand on Kalimdor with every
# spawn of its class quest behind it. far_map knows only the two classic
# continents, so that quest read as the plain MAP blocker and no row was ever
# asked. The boat that carried the member off sails both ways.
ISLE_MAP = 530
MAP_WORDS = {**CONTINENTS, ISLE_MAP: "the starting isles on map 530"}
# race id -> the classic continent its side's boat to map 530 sails from:
# Elune's Blessing, between Auberdine in Darkshore and Valaar's Berth on
# Azuremyst Isle, carries the Alliance (human, dwarf, night elf, gnome,
# draenei). No boat or zeppelin carries the Horde there: its way is an orb,
# which is a click and not a crossing row. This says only where a row is
# worth asking from; the module still prices the ride from its own transport
# catalogue, and its refusal is the wall (Member.no_crossing). guildlevel
# names the same boat from the isle's side (BOAT_EXITS), and a test holds the
# two together, since this module imports nothing of the bridge's.
ISLE_BOAT_FROM = {1: 1, 3: 1, 4: 1, 7: 1, 11: 1}


def _isle_boat(member):
    """The classic continent the member's own boat to map 530 sails from, or
    None when no boat carries its race there (or its race is unread)."""
    race = getattr(member, "race", None)
    return None if race is None else ISLE_BOAT_FROM.get(int(race))


def _isle_only(member, spawns) -> bool:
    """True when the member stands on a classic continent and the spawns are
    on map 530 with none on either classic continent."""
    here = member.map_id
    if here is None or int(here) not in CONTINENTS:
        return False
    maps = {int(s.map_id) for s in spawns}
    return ISLE_MAP in maps and not maps & set(CONTINENTS)


def cross_map(member, spawns) -> int:
    """The map a class quest's crossing reaches, else -1: far_map's classic
    continent, or map 530 for spawns that are all there when the member stands
    on the continent its side's boat to map 530 sails from. A member on map
    530 is never crossed by this: its spawns there are walked to, and its way
    off is the level crossing's (guildlevel)."""
    there = far_map(member, spawns)
    if there >= 0 or not _isle_only(member, spawns):
        return there
    return ISLE_MAP if _isle_boat(member) == int(member.map_id) else -1


def _no_way_back(member, spawns) -> str:
    """The sentence ending a MAP blocker for spawns on map 530 that no
    crossing row reaches from where the member stands, "" for any other
    spawns: it names the way back that is missing."""
    if not _isle_only(member, spawns):
        return ""
    boat = _isle_boat(member)
    if boat is None:
        return (
            "; it is on %s, and no boat or zeppelin of the member's side sails "
            "back there" % MAP_WORDS[ISLE_MAP]
        )
    return "; it is on %s, and the only boat back sails from %s, not from %s" % (
        MAP_WORDS[ISLE_MAP],
        CONTINENTS[boat],
        CONTINENTS[int(member.map_id)],
    )


def _walled(member, there) -> str:
    """The module's reason it will not cross the member to map `there`, "" when
    no refusal stands (Member.no_crossing, map id -> reason)."""
    return str((getattr(member, "no_crossing", None) or {}).get(int(there), ""))


def _across(member, spawns) -> str:
    """The sentence ending a MAP blocker: where the quest is and why the member
    does not cross, or "" when the spawns are not a crossing away (map 530
    with no boat back from here names that instead, _no_way_back)."""
    there = cross_map(member, spawns)
    if there < 0:
        return _no_way_back(member, spawns)
    wall = _walled(member, there)
    return (
        "; it is on %s, a boat or zeppelin away, and the module will not cross "
        "the member (%s)"
        % (
            MAP_WORDS[there],
            wall or "no crossing asked yet",
        )
    )


def is_cross_row(command) -> bool:
    return str(command or "").split(" ", 1)[0] in (CROSSING_VERB, RIDE_VERB)


def cross_command(map_id) -> str:
    return "%s map:%d" % (CROSSING_VERB, int(map_id))


def ride_command(map_id, x, y) -> str:
    """The `ride-to-stop` row to the stop nearest (x, y) on `map_id`. The module
    takes a plain decimal of at most nine characters (no exponent, no trailing
    dot), so each coordinate is written to a tenth of a yard."""
    return "%s map:%d x:%s y:%s" % (RIDE_VERB, int(map_id), _tenth(x), _tenth(y))


def _tenth(value) -> str:
    # + 0.0 turns a rounded -0.0 into 0.0.
    return "%.1f" % (round(float(value), 1) + 0.0)


def _block_spawns(quest: Quest, member) -> list:
    """The spawns whose map made blocker_of say MAP."""
    if quest.uses:
        use = _pending_use(quest, member)
        if use is not None and use.spots:
            return list(use.spots)
    return list(quest.fields)


def _crossing(member, quest: Quest, why: str, blocked: Move, spawns=None) -> Move:
    """A CROSS move in place of `blocked` when it is a MAP blocker whose spawns
    (`spawns`, else the hunt's own: _block_spawns) are all a crossing away
    (cross_map) and the module has not refused the crossing; else `blocked`."""
    if blocked.blocker != MAP:
        return blocked
    if spawns is None:
        spawns = _block_spawns(quest, member)
    there = cross_map(member, spawns)
    if there < 0 or _walled(member, there):
        return blocked
    said = "%s crosses to %s by its faction's boat or zeppelin for %s" % (
        member.name,
        MAP_WORDS[there],
        why,
    )
    return Move(
        CROSS, quest.id, quest.klass, None, said, "", why, 0, quest.title, None, there
    )


def _source_blocker(quest: Quest) -> tuple:
    return SOURCE, (
        "%s needs %s no creature spawn or drop supplies (an item used on a "
        "creature, or a summoned spawn): the module has no verb for it"
        % (quest.title, "an objective" if quest.kills else "an item")
    )


def bank_items(quest: Quest, log) -> dict:
    """item entry -> how many the member must carry for this quest in its `log`: what
    the hand-in asks for and, while the quest is open, what its uses spend and what
    no column names (questworld.UNNAMED_ITEMS). The refill of a sapta wants the one
    the member owns already, since it may not own two, while the quest that drinks it
    is in the log: after that the sapta would be fetched and banked in turn."""
    out = dict(quest.items)
    if quest.id == FIRE_SAPTA_QUEST and CALL_OF_FIRE_QUEST in log:
        out[FIRE_SAPTA_ITEM] = 1
    if int(log.get(quest.id, 0)) == STATUS_INCOMPLETE:
        for item in questworld.UNNAMED_ITEMS.get(quest.id, ()):
            out.setdefault(item, 1)
        for use in quest.uses:
            if use.item and use.verb in (USE_ITEM, USE_HERE):
                out.setdefault(use.item, 1)
    return out


def unsourced_items(quest: Quest) -> tuple:
    """The (item, count) pairs of the quest's required items with no source at
    all: no creature drops it, no chest holds it, the take does not hand it
    over, and no use makes it. An item made by using another beside a forge is
    no unmet source."""
    chested = {u.item for u in quest.uses if u.verb == USE_OBJECT and u.item}
    given = set(quest.provided) | set(quest.held)
    made = any(u.verb == USE_HERE for u in quest.uses)
    return tuple(
        (i, n)
        for i, n in quest.items
        if i not in chested and i not in given and i not in quest.droppable and not made
    )


def unmet(quest: Quest) -> bool:
    """`_unmet` by its public name: the questers free a quest the ledger holds
    broken for no source when the world rows now supply everything it asks
    for (#4624)."""
    return _unmet(quest)


def _unmet(quest: Quest) -> bool:
    """True when something the quest requires has no source at all: an item
    unsourced_items names, or a kill with no spawn that no item use credits. A
    summoned creature (a gameobject's use) is spawned."""
    spawned = {s.entry for s in quest.fields}
    spawned.update(e for u in quest.uses for e in u.summons)
    # A kill is credited by an item used on a creature, or by the creature an
    # item used beside a spell focus summons there (a warlock's Binding).
    fed = any(u.verb in (USE_ITEM, USE_HERE) for u in quest.uses)
    if any(e not in spawned and not fed for e, _n in quest.kills):
        return True
    return bool(unsourced_items(quest))


def _hunting(quest: Quest, member) -> bool:
    """True while the quest has creatures to hunt: a kill with a spawn, or a
    dropped item the member does not yet carry in full. A creature credited
    by using a quest item is a use target, not a kill target."""
    # _pending_use runs only after hunting ends. Keep item-use objectives out
    # of this set so a spawn does not make the item use unreachable.
    used = {
        entry for use in quest.uses if use.verb == USE_ITEM for entry in use.targets
    }
    # A creature a gameobject frees (RELEASED_KILLS) cannot be fought at its
    # spawn: the use brings the fight.
    used |= {
        entry
        for use in quest.uses
        if use.verb == USE_OBJECT
        for entry in use.summons
        if entry in RELEASED_KILLS
    }
    # A marker the Eye sees is no creature to fight (EYE_FLIGHTS).
    used |= {e for use in quest.uses if use.verb == FLY_EYE for e in use.summons}
    kills = {e for e, _n in quest.kills if e not in used}
    if any(s.entry in kills for s in quest.fields):
        return True
    return any(
        _credited(quest, member, i) < n for i, n in quest.items if i in quest.droppable
    )


def _credited(quest: Quest, member, entry) -> int:
    """How much of `entry` the member is credited with toward this quest:
    what it carries in the bags the carried read sees, or what the quest
    status counts in its slot, whichever is greater. An item sitting in
    the bank is invisible to the carried read but fully credited by the
    world; trusting the bags alone hunts its dropper forever (#871)."""
    credited = member.count(entry) if hasattr(member, "count") else 0
    slots = getattr(member, "quest_items", {}).get(quest.id) or ()
    for slot, held_entry in enumerate(quest.item_slots or ()):
        if held_entry == entry and slot < len(slots):
            credited = max(credited, int(slots[slot] or 0))
    return credited


def remaining(quest: Quest, member) -> Quest:
    """The member's unfinished hunt objectives, without changing the shared book.

    A kill and a drop can share a creature. Keep that creature while either
    needs it, but only name the outstanding objective in the hunt command.
    """
    counts = getattr(member, "quest_kills", {}).get(quest.id, ())
    done = dict(zip(quest.npc_slots, counts, strict=False))
    kills = tuple((e, n) for e, n in quest.kills if done.get(e, 0) < n)
    full = {i for i, n in quest.items if _credited(quest, member, i) >= n}
    if not full and kills == quest.kills:
        return quest
    drops = tuple((i, e) for i, e in quest.drops if i not in full)
    needed = {e for e, _ in kills} | {e for _, e in drops}
    return replace(
        quest,
        kills=kills,
        drops=drops,
        fields=tuple(s for s in quest.fields if s.entry in needed),
    )


def _pending_use(quest: Quest, member):
    """The Use the member has next, None when it has none or must hunt first.
    A use whose item the member lacks and the take did not hand over is its
    chest first (Use.fetch)."""
    if not quest.uses or _hunting(quest, member):
        return None
    for use in quest.uses:
        if use.verb == USE_OBJECT and use.item and member.count(use.item) >= use.count:
            continue
        if use.verb == USE_HERE and _made_here(quest, use, member):
            continue
        if use.fetch is not None and not member.carries(use.item):
            return use.fetch
        return use
    return None


def _made_here(quest: Quest, use: Use, member) -> bool:
    """True when a USE_HERE has done its work: the member carries every item it
    makes, the quest's required items other than the one it uses. A use whose
    item is the quest's only required item makes nothing to carry (a Binding's
    choker summons a demon to kill), so it is never done while the quest is
    incomplete."""
    made = [(i, n) for i, n in quest.items if i != use.item]
    return bool(made) and all(member.count(i) >= n for i, n in made)


def _missing_item_blocker(quest: Quest, member, use: Use) -> tuple:
    """(ITEM, sentence) when the item a use needs is not carried, else ("", "").
    A quest TAKEN lately handed its StartItem over, whatever the saved bags say
    yet; an item the take does not hand over is never assumed carried so."""
    handed = use.provided and quest.id in getattr(member, "recently_taken", ())
    if use.verb not in (USE_ITEM, USE_HERE) or member.carries(use.item) or handed:
        return "", ""
    how = (
        "the take handed it over and it is lost"
        if use.provided
        else "the take does not hand it over and no chest holds it"
    )
    return ITEM, (
        "%s needs item %d used and the member does not carry it (%s; the class "
        "step buys nothing)" % (quest.title, use.item, how)
    )


def _use_blocker(quest: Quest, member) -> tuple:
    """(kind, sentence) when a quest with uses cannot be done now, else
    ("", "")."""
    if elite_only(quest):
        return GROUP, "%s's objective is an elite" % quest.title
    if _unmet(quest):
        return _source_blocker(quest)
    use = _pending_use(quest, member)
    if use is None:
        if quest.fields and _nearest(member, quest.fields) is None:
            return MAP, "%s's objective is on another map than the member%s" % (
                quest.title,
                _across(member, quest.fields),
            )
        return "", ""
    if not use.carried:
        return OBJECT, (
            "%s needs the %s order, which this worldserver does not carry yet"
            % (quest.title, use.verb)
        )
    if not use.spots:
        what = (
            "gameobject"
            if use.verb in (USE_OBJECT, USE_HERE, CAST_MAINHAND, FLY_EYE)
            else "creature"
        )
        return (
            OBJECT,
            "%s needs a %s used (entry %s has no spawn row in the world data)"
            % (
                quest.title,
                what,
                "/".join(str(t) for t in use.targets),
            ),
        )
    if _nearest(member, use.spots) is None:
        return MAP, "%s's use target is on another map than the member%s" % (
            quest.title,
            _across(member, use.spots),
        )
    return _missing_item_blocker(quest, member, use)


def _all_elite(spawns) -> bool:
    return questworld.all_spawns_elite(spawns, ELITE_RANK)


def elite_only(quest: Quest) -> bool:
    """True when some objective can be met only at an elite: every spawn of a
    creature it kills, of every creature that drops an item it needs, or of
    every creature an item is used on is elite (or rare), or every creature a
    gameobject's use summons for it is (Use.elite).

    ONE ELITE AMONG THE DROPPERS IS NO GROUP (2026-10-10). The Tome of Divinity
    (1644, 1648) needs 10 Linen Cloth, which 10,501 spawns drop; 875 of them are
    elite or rare, and naming the quest GROUP for `any` of them kept every
    paladin from Redemption. The solo hunt goes to the others (solo_fields)."""
    for entry, _n in quest.kills:
        if _all_elite(s for s in quest.fields if s.entry == entry):
            return True
    for item, _n in quest.items:
        droppers = {e for i, e in quest.drops if i == item}
        if droppers and _all_elite(s for s in quest.fields if s.entry in droppers):
            return True
    if any(u.elite for u in quest.uses):
        return True
    return any(u.verb == USE_ITEM and _all_elite(u.spots) for u in quest.uses)


def solo_fields(quest: Quest) -> tuple:
    """The objective spawns a member hunts alone: every one but the elites,
    unless an objective is met only at elites (a group's hunt, elite_only)."""
    if elite_only(quest):
        return quest.fields
    return tuple(s for s in quest.fields if s.rank < ELITE_RANK)


def blocker_of(quest: Quest, member) -> tuple:
    """(kind, sentence) when this quest cannot be hunted solo, else ("", "")."""
    return _blocker(remaining(quest, member), member)


def _blocker(quest: Quest, member) -> tuple:
    if quest.group >= 2:
        return GROUP, "%s suggests a group of %d" % (quest.title, quest.group)
    if quest.uses:
        return _use_blocker(quest, member)
    if quest.objects:
        return OBJECT, "%s needs a gameobject used, which no verb does" % quest.title
    if elite_only(quest):
        return GROUP, "%s's objective is an elite" % quest.title
    if (quest.kills or quest.items) and not quest.fields and _unmet(quest):
        return _source_blocker(quest)
    if quest.fields and _nearest(member, quest.fields) is None:
        return MAP, "%s's objective is on another map than the member%s" % (
            quest.title,
            _across(member, quest.fields),
        )
    return "", ""


def _status(member, quest_id) -> int:
    return int(member.quest_log.get(int(quest_id), 0))


def _closed_by_sibling(book: Book, member, path) -> bool:
    """True when a quest of the path shares a positive ExclusiveGroup with a
    quest the member has rewarded or holds: the game offers only one of them.
    A dwarf who finished Muren Stormpike (1679) can no longer take A Warrior's
    Training (1638), though both lead to the same spell."""
    for qid in path:
        group = book.quests[qid].exclusive
        if not group:
            continue
        for other in book.quests.values():
            if other.exclusive == group and other.id != qid and other.id not in path:
                if other.id in member.quests_done or _status(member, other.id):
                    return True
    return False


def _variant_move(book: Book, member, reward_id: int, seen=frozenset()):
    """The next move along one reward quest's chain, or None when it is not
    open to this member (race, level). A first quest no opener of the member's
    has opened yet is reached through one (_opener_move)."""
    path = chain(book, reward_id)
    done = member.quests_done
    todo = [q for q in path if q not in done]
    if not todo:
        return None
    quest = book.quests[todo[0]]
    if quest.prev and quest.prev not in book.quests and quest.prev not in done:
        return None
    if not all(
        book.quests[q].admits(member.race) for q in path[: path.index(todo[0]) + 1]
    ):
        return None
    if int(member.level) < quest.min_level:
        return None
    if _closed_by_sibling(book, member, path):
        return None
    status = _status(member, quest.id)
    if not status and _unopened(quest, done):
        return _opener_move(book, member, quest, reward_id, seen)
    if status == STATUS_COMPLETE:
        return (
            TURN_IN,
            quest,
            _nearest(member, own_side(member, quest.enders)),
            reward_id,
        )
    if status == STATUS_INCOMPLETE:
        return HUNT, quest, None, reward_id
    if status == STATUS_FAILED:
        return ABANDON, quest, None, reward_id
    if not quest.starters and _item_start(quest):
        return _item_take(book, member, quest, reward_id, seen)
    return TAKE, quest, _nearest(member, own_side(member, quest.starters)), reward_id


def _item_start(quest: Quest) -> tuple:
    """The items that start `quest` when used, which no creature gives."""
    return tuple(e for k, e in quest.other_starts if k == "item")


def _start_item_carried(quest: Quest, member) -> int:
    """The entry of an item that starts `quest` the member carries, else 0."""
    return next((e for e in _item_start(quest) if member.carries(e)), 0)


def _item_take(book: Book, member, quest: Quest, reward_id: int, seen):
    """The move toward a quest an item starts (wow-overseer#2297): taking it
    with the item in the bags (no giver to walk to), else the move of the quest
    whose reward hands the item over. With neither it is the plain TAKE with no
    spot, which _move_of names as a blocker."""
    if _start_item_carried(quest, member) or quest.id in seen:
        return TAKE, quest, None, reward_id
    seen = seen | {quest.id}
    options = [
        o
        for o in (
            _variant_move(book, member, src, seen) for _item, src in quest.item_from
        )
        if o
    ]
    if not options:
        return TAKE, quest, None, reward_id
    kind, source, spot, _reward = min(
        options,
        key=lambda o: (
            _status(member, o[1].id) == 0,
            o[2] is None,
            _yards(member, o[2]) if o[2] else 1e12,
            o[1].id,
        ),
    )
    return kind, source, spot, reward_id


def _unopened(quest: Quest, done) -> bool:
    """True when the core does not offer `quest` yet. With the world's own
    conditions read (Quest.needs) it is those: no way in has all its quests
    rewarded. Otherwise it has no PrevQuestID, other quests' NextQuestID open it
    (Quest.after), and the member has rewarded none of them. The conditions win:
    2997 names 1647 as its next quest and a member who rewarded it still cannot
    take 1647 until 1646 is rewarded (wow-overseer#2297)."""
    if quest.needs:
        return not any(all(n in done for n in way) for way in quest.needs)
    return not quest.prev and bool(quest.after) and not done.intersection(quest.after)


def _opener_move(book: Book, member, quest: Quest, reward_id: int, seen):
    """The next move toward one of the quests that open `quest`, as
    _variant_move returns it for the reward `reward_id`, or None when no opener
    is open to the member. The opener in the log first, then one a creature on
    the member's map gives (the nearest), then one a creature gives anywhere (a
    crossing), then the rest (an item start, which no verb takes)."""
    if quest.id in seen:
        return None
    seen = seen | {quest.id}
    openers = (
        sorted({n for way in quest.needs for n in way}) if quest.needs else quest.after
    )
    options = [o for o in (_variant_move(book, member, q, seen) for q in openers) if o]
    if not options:
        return None
    kind, opener, spot, _reward = min(
        options,
        key=lambda o: (
            _status(member, o[1].id) == 0,
            o[2] is None,
            not o[1].starters,
            _yards(member, o[2]) if o[2] else 1e12,
            o[1].id,
        ),
    )
    return kind, opener, spot, reward_id


def helpers_for(quest: Quest) -> int:
    """How many guildmates a group-blocked quest asks for: the suggested group
    less the member itself, or ELITE_HELPERS for an elite objective with no
    group size, at most MAX_HELPERS."""
    wanted = quest.group - 1 if quest.group >= 2 else ELITE_HELPERS
    return max(1, min(MAX_HELPERS, wanted))


def _groups(book: Book, member, avoid=None, held_off=frozenset()) -> list:
    """(reward key, [Move of each variant open to the member]) for every class
    reward the member lacks, the lowest quest level first."""
    out = []
    for key, rewards in sorted(
        book.groups.items(), key=lambda kv: (book.quests[kv[1][0]].min_level, kv[0])
    ):
        klass, _spells = key
        if klass != int(member.class_id) or has_reward(book, member, key):
            continue
        if book.trained.intersection(key[1]):
            continue
        options = [m for m in (_variant_move(book, member, q) for q in rewards) if m]
        if not options:
            continue
        # A variant already in the log first, then the nearest giver.
        options.sort(
            key=lambda o: (
                _status(member, o[1].id) == 0,
                _yards(member, o[2]) if o[2] else 1e12,
                o[1].id,
            )
        )
        out.append(
            (key, [_move_of(member, o, key, avoid or {}, held_off) for o in options])
        )
    return out


# A variant in the log that is held for a reason of its own (a group, a stalled
# hunt or use, ground over the member's level) is not left for a crossing to
# the other variant's chain: it is asked for in guild chat or waited on.
HOLDING = frozenset({GROUP, STALLED, USE_STALLED, LEVEL})


def _live(made, member):
    """The first Move of a reward group's variants that can be made now, None
    when there is none. A CROSS does not pass over a variant in the member's
    log that is HOLDING."""
    for i, move in enumerate(made):
        if move.kind == BLOCKED:
            continue
        if move.kind == CROSS and any(
            b.kind == BLOCKED and b.blocker in HOLDING and _status(member, b.quest)
            for b in made[:i]
        ):
            return None
        return move
    return None


def moves(book: Book, member, avoid=None, held_off=frozenset()) -> list:
    """Every class reward the member lacks and may work toward now, as Moves,
    the lowest quest level first; a blocked one is a BLOCKED Move naming why.

    `avoid` is quest id -> ((map, x, y), ...), the packs a hunt already tried
    without progress; `held_off` the quest ids whose hunt was given up for now."""
    # The first move that can be made; else the first blocker, named.
    return [
        _live(made, member) or made[0]
        for _key, made in _groups(book, member, avoid, held_off)
    ]


@dataclass(frozen=True)
class Owed:
    """A class quest a member owes: eligible, unfinished, and not proven
    impossible. `blocker` is "" when a move can be made now, else the kind of
    the blocker that stands in the way (never one of PERMANENT), `said` names
    it, and `to_map` is the continent a crossing would reach (-1 when none)."""

    quest: int
    title: str
    klass: int
    blocker: str = ""
    said: str = ""
    to_map: int = -1


def owed(book: Book, member, avoid=None, held_off=frozenset(), yielded=frozenset()):
    """The Owed row of the first class reward the member owes, or None.

    A reward group is owed when any of its variants can be worked now or is
    blocked for a reason that is not PERMANENT (a variant whose creature no spawn
    names does not clear a group whose other variant is across the sea). A
    member of a level or race no quest of its class admits owes nothing, and
    nor does one whose every open variant is permanently blocked.

    A quest that yields to levelling is not owed while it yields: one in
    `yielded` (quest ids whose asks found no party, guildjobs.class_ask_streak),
    or a helpable blocker no party can help with (no_party_spot)."""
    for _key, made in _groups(book, member, avoid, held_off):
        live = _live(made, member)
        if live is None:
            live = next((m for m in made if m.blocker not in PERMANENT), None)
        if live is None:
            continue
        if live.kind == BLOCKED and (
            int(live.quest) in yielded or no_party_spot(book, live, member)
        ):
            continue
        if live.kind == BLOCKED:
            # The way next_move takes: without it a member on its way to the orb
            # is named as one no boat takes there.
            live = _isle_route(book, member, live)
        quest = book.quests.get(int(live.quest))
        title = live.title or (quest.title if quest else "")
        there = live.to_map if live.kind in (CROSS, ISLE_ORB) else -1
        if live.blocker == MAP and quest is not None:
            there = cross_map(
                member,
                own_side(member, (*quest.starters, *quest.enders))
                + list(remaining(quest, member).fields),
            )
        return Owed(live.quest, title, live.klass, live.blocker, live.said, there)
    return None


def _no_creature(quest: Quest, word: str) -> str:
    """The sentence for a quest no creature starts or ends. A take names what
    starts it instead, or says nothing in the world data does (a retired quest
    whose spell the class trainer now teaches)."""
    said = "%s has no %s creature in the world data" % (quest.title, word)
    if word != "giver":
        return said
    if quest.other_starts:
        return said + "; it is started by %s, which no verb does" % ", ".join(
            "%s %d" % (k, e) for k, e in quest.other_starts
        )
    return said + ", and no gameobject or item starts it either: it cannot be taken"


def _move_of(member, option, key, avoid=None, held_off=frozenset()) -> Move:
    kind, quest, spot, reward_id = option
    reward = key[1]
    why = "%s (%s quest %d)" % (quest.title, MARK, quest.id)
    if reward:
        why += " for spell %s" % "/".join(str(s) for s in reward)
    if kind == HUNT:
        return _hunt_move(member, quest, why, (avoid or {}).get(quest.id, ()), held_off)
    if kind == ABANDON:
        said = "%s drops %s, which it failed, to take it again" % (
            member.name,
            quest.title,
        )
        return Move(ABANDON, quest.id, quest.klass, None, said, "", why)
    if spot is None and kind == TAKE and _start_item_carried(quest, member):
        said = "%s takes %s by using the item that starts it, %s" % (
            member.name,
            quest.title,
            why,
        )
        return Move(TAKE, quest.id, quest.klass, None, said, "", why)
    if spot is None and kind == TAKE and _item_start(quest) and not quest.starters:
        items = ", ".join(str(e) for e in _item_start(quest))
        return Move(
            BLOCKED,
            quest.id,
            quest.klass,
            None,
            "%s is started by item %s, which the member does not carry (%s)"
            % (quest.title, items, why),
            ITEM,
            why,
        )
    if spot is None:
        every = quest.enders if kind == TURN_IN else quest.starters
        ends = own_side(member, every)
        word = "ender" if kind == TURN_IN else "giver"
        if ends:
            block = MAP
            said = "%s has no %s on the member's map%s" % (
                quest.title,
                word,
                _across(member, ends),
            )
        elif every:
            block = SOURCE
            said = "every %s of %s serves the other side" % (word, quest.title)
        else:
            block, said = SOURCE, _no_creature(quest, word)
        blocked = Move(BLOCKED, quest.id, quest.klass, None, said, block, why)
        return _crossing(member, quest, why, blocked, ends)
    verb = "hands in" if kind == TURN_IN else "takes"
    return Move(
        kind,
        quest.id,
        quest.klass,
        spot,
        "%s walks to %s and %s %s" % (member.name, spot.name or "its giver", verb, why),
        "",
        why,
    )


def _nearest_untried(member, spawns, avoid=()):
    """The spawn on the member's map nearest it that is not within PACK_YARDS
    of a place in `avoid` (a target already used without result)."""
    here = [
        s
        for s in spawns
        if int(s.map_id) == int(member.map_id) and not _avoids(s, avoid)
    ]
    return min(here, key=lambda s: (_yards(member, s), s.guid)) if here else None


def within_level(member, spawns) -> tuple:
    """The spawns whose creature is fewer than OVERLEVEL_MAX levels over the
    member, the ones the module's hunt does not refuse; a spawn whose level
    the world data does not give (0) is kept."""
    return questworld.spawns_within_level(spawns, member.level, OVERLEVEL_MAX)


def outlevels_for_solo(member, quest) -> bool:
    """True when the member is at least OVERLEVEL_SOLO_GAP levels over the
    quest's minimum level (#1094): the member hunts the quest solo instead of
    waiting for guild help."""
    return int(member.level) - int(quest.min_level) >= OVERLEVEL_SOLO_GAP


def _level_said(member, quest: Quest) -> str:
    lowest = min(int(s.level) for s in quest.fields)
    return (
        "%s: every spawn of its objective is %d or more levels over the "
        "member (the lowest is level %d, the member %d)"
        % (quest.title, OVERLEVEL_MAX, lowest, int(member.level))
    )


def refused_places(book: Book, refused) -> dict:
    """quest id -> ((map, x, y), ...) of every objective spawn whose guid is in
    `refused` (the spawns the module refused this member lately): the places a
    hunt leaves, as it leaves a pack that made no progress."""
    if not refused:
        return {}
    out = {}
    for quest in book.quests.values():
        places = tuple(
            (int(s.map_id), float(s.x), float(s.y))
            for s in quest.fields
            if s.guid in refused
        )
        if places:
            out[quest.id] = places
    return out


_BOOK_MEMO: dict = {}


def _per_book(name: str, book: Book, build):
    """`build(book)`, kept for the newest book only: the plan asks the same
    question of the same book once per member (142 times a pass), and the
    answer depends on the book alone. Callers must not mutate the result."""
    held = _BOOK_MEMO.get(name)
    if held is not None and held[0] is book:
        return held[1]
    value = build(book)
    _BOOK_MEMO[name] = (book, value)
    return value


def slow_respawns(book: Book) -> dict:
    """See _slow_respawns; computed once per book, not once per member."""
    return _per_book("slow_respawns", book, _slow_respawns)


def _slow_respawns(book: Book) -> dict:
    """creature entry -> minutes to wait for it to respawn, for every objective
    creature with SLOW_SPAWNS or fewer spawns in the world: the soonest of its
    spawns' respawn times, rounded up, within RESPAWN_MIN_MINUTES and
    RESPAWN_CAP_MINUTES."""
    seen: dict = {}
    for quest in book.quests.values():
        for s in quest.fields:
            seen.setdefault(s.entry, {})[s.guid] = int(s.respawn)
    return {
        entry: min(
            RESPAWN_CAP_MINUTES,
            max(RESPAWN_MIN_MINUTES, -(-min(times.values()) // 60)),
        )
        for entry, times in seen.items()
        if len(times) <= SLOW_SPAWNS
    }


def giver_wait(quest) -> int:
    """Minutes to wait before a refused take of `quest` is asked again: its
    givers' soonest starter respawn, rounded up, within RESPAWN_MIN_MINUTES and
    RESPAWN_CAP_MINUTES (_slow_respawns, over the givers). 0 unless every start
    is one of SLOW_SPAWNS or fewer creature spawns whose own respawn time is
    read and rounds up to the wait floor: a giver the world brings back sooner,
    or one of many spawns, is asked again at once, and a refusal at one is a
    fact about the quest as it always was (questers.take_held, #3906)."""
    if not quest.starters or len(quest.starters) > SLOW_SPAWNS:
        return 0
    if any(kind != "creature" for kind, _entry in quest.other_starts):
        return 0
    times = [int(s.respawn) for s in quest.starters]
    if not times or min(times) <= 0:
        return 0
    soonest = -(-min(times) // 60)
    if soonest < RESPAWN_MIN_MINUTES:
        return 0
    return min(RESPAWN_CAP_MINUTES, soonest)


def giver_dead_wait(quest) -> int:
    """Minutes to wait before a take refused at a dead giver is asked again:
    its givers' soonest starter respawn, rounded up, at most RESPAWN_CAP_MINUTES
    (questers.take_held, #4627). Unlike giver_wait it has no wait floor and no
    cap on the spawn count: the ask found every spawn of the giver dead, and a
    world that brings any of them back spawntimesecs after it died is worth
    waiting for however soon that is - a pass is longer than most respawns
    anyway. 0 when the quest has no creature starter spawn with a respawn time
    read: there is nothing to wait out, so the ask is retried next pass and
    questers.DEAD_GIVER_ASKS_PER_DAY bounds the day."""
    if not quest.starters:
        return 0
    times = [int(s.respawn) for s in quest.starters]
    if not times or min(times) <= 0:
        return 0
    return min(RESPAWN_CAP_MINUTES, -(-min(times) // 60))


def spawn_entries(book: Book) -> dict:
    """See _spawn_entries; computed once per book, not once per member."""
    return _per_book("spawn_entries", book, _spawn_entries)


def _spawn_entries(book: Book) -> dict:
    """spawn guid -> creature entry, for every objective spawn of the book."""
    return {s.guid: s.entry for q in book.quests.values() for s in q.fields}


def marked_places(book: Book, marks) -> dict:
    """quest id -> ((map, x, y, age), ...): like refused_places, for `marks`
    (spawn guid -> minutes since the evidence), keeping each place's age."""
    out = {}
    for quest in book.quests.values():
        places = tuple(
            (int(s.map_id), float(s.x), float(s.y), int(marks[s.guid]))
            for s in quest.fields
            if s.guid in marks
        )
        if places:
            out[quest.id] = places
    return out


def all_tried(member, quest: Quest, avoid) -> bool:
    """Whether every pack of the quest the member could hunt is in `avoid`."""
    fields = within_level(member, solo_fields(remaining(quest, member)))
    if not fields:
        return False
    # _densest(...) is None exactly when no spawn on the member's map is left
    # outside `avoid`. Asking that directly skips the pack count, which is
    # quadratic in the spawns of a creature (2026-10-11: the guild job plan
    # held the event loop for 40 seconds).
    here = int(member.map_id)
    if not avoid:
        return not any(int(s.map_id) == here for s in fields)
    exact = {(int(m), float(x), float(y)) for m, x, y in avoid}
    return not any(
        int(s.map_id) == here
        and (int(s.map_id), float(s.x), float(s.y)) not in exact
        and not _avoids(s, avoid)
        for s in fields
    )


def roll_oldest(member, quest: Quest, avoid, marked) -> tuple:
    """`avoid` with the oldest marked pack taken out, when every pack is in it
    and that pack's mark is SPAWN_RETRY_MINUTES old: the rolling, oldest first
    retry. `marked` is ((map, x, y, age), ...). Otherwise `avoid` as it was."""
    avoid = tuple(avoid)
    if not marked:
        return avoid
    old = max(marked, key=lambda p: p[3])
    # The age test is cheap and all_tried scans the quest's spawns, so the age
    # goes first: most marks are young, and the plan calls this per quest per
    # member (2026-10-11: 40 seconds on the event loop).
    if old[3] < SPAWN_RETRY_MINUTES or not all_tried(member, quest, avoid):
        return avoid
    return tuple(
        p
        for p in avoid
        if not (
            int(p[0]) == old[0]
            and math.hypot(p[1] - old[1], p[2] - old[2]) <= PACK_YARDS
        )
    )


def _lost_item_move(member, quest: Quest, using, block: str, why: str):
    """The ABANDON move for a quest whose StartItem, a use item, the member no
    longer carries (the quest gives it out again when it is taken anew), else
    None. An item the take never handed over (a source item, ItemDrop1-4) is
    no reason to drop the quest: taking it again does not bring it."""
    if (
        block == ITEM
        and using is not None
        and using.verb in (USE_HERE, USE_ITEM)
        and using.provided
        and _status(member, quest.id) == STATUS_INCOMPLETE
    ):
        said = "%s drops %s to take it again and be handed what it lost" % (
            member.name,
            quest.title,
        )
        return Move(ABANDON, quest.id, quest.klass, None, said, "", why)
    return None


def _items_gone(member, quest: Quest) -> tuple:
    """The required items of `quest` the member does not carry enough of."""
    return tuple(i for i, n in quest.items if member.count(i) < n)


def _handed_over(member, quest: Quest, gone) -> bool:
    """Whether taking `quest` anew brings every item of `gone`: the take hands it
    over, or a container it hands over holds it and the member has none of those
    left to open. (A torch out of its satchel was lost, no use made a new one, and
    the quest waited for its log for ever.)"""
    given = set(quest.provided) | set(quest.held)
    return set(gone) <= given and not any(map(member.carries, quest.provided))


def _summoned_focus(using) -> bool:
    """Whether a use's spell focus stands only after its quest is taken
    (SCRIPTED_FOCI): a script summons it on the take and it is gone later."""
    return (
        using is not None
        and using.verb == USE_HERE
        and using.provided
        and waits_for_focus(using.item)
    )


def waits_for_focus(item) -> bool:
    """Whether item `item` works at a spell focus a script summons."""
    return FOCUS_ITEMS.get(item) in SCRIPTED_FOCI


def use_after_take(quest: Quest):
    """The Use a member makes at once after taking `quest`, None for none: its
    spell focus is gone again about two minutes after the take."""
    return next((u for u in quest.uses if _summoned_focus(u) and u.spots), None)


def work_after_take(quest: Quest, member, move):
    """The USE move a member can make on the giver's map once `move` has taken
    `quest`, None for none. The next pass comes minutes later, and a sale or a
    battleground came first. A hunt is left to it, and so is a use of an item
    that is still in a container the take hands over."""
    giver = move.spot
    there = replace(
        member,
        map_id=giver.map_id,
        x=giver.x,
        y=giver.y,
        quest_log={**(member.quest_log or {}), quest.id: STATUS_INCOMPLETE},
        recently_taken=frozenset({*member.recently_taken, quest.id}),
    )
    work = _hunt_move(there, quest, move.why, (), frozenset())
    if work.kind != USE or int(work.spot.map_id) != int(giver.map_id):
        return None
    inside = work.use.item in quest.held and not member.carries(work.use.item)
    return None if inside else work


def _gone_focus_move(member, quest: Quest, using, why: str):
    """The ABANDON move for a quest whose spell focus is gone, else None.

    THE CIRCLE STANDS FOR ABOUT TWO MINUTES AFTER THE TAKE. The Binding (1795)
    has its circle summoned when the quest is taken, and the giver takes it away
    when he walks on. A member that came later used its tome on bare ground again
    and again. Taken anew from the giver beside the circle, it brings the circle
    and the tome back, and the take's own step uses the tome (use_after_take)."""
    if (
        _summoned_focus(using)
        and using.spots
        and quest.id not in getattr(member, "recently_taken", ())
        and _status(member, quest.id) == STATUS_INCOMPLETE
    ):
        said = "%s drops %s to take it again: its circle stands only after the take" % (
            member.name,
            quest.title,
        )
        return Move(ABANDON, quest.id, quest.klass, None, said, "", why, use=using)
    return None


def drop_hold_minutes(move) -> int:
    """How long after a drop of the same quest an ABANDON move waits."""
    if _summoned_focus(move.use):
        return FOCUS_DROP_HOLD_MINUTES
    return ABANDON_HOLD_MINUTES


def _circle_gone(member, quest: Quest, using) -> bool:
    """Whether the circle the member's own take summoned is gone by now."""
    age = getattr(member, "take_minutes", {}).get(quest.id)
    return _summoned_focus(using) and age is not None and age > FOCUS_STANDS_MINUTES


def _hunt_move(member, quest: Quest, why: str, tried, held_off) -> Move:
    """The member's work on an incomplete quest (a hunt, or a use), or why it
    is blocked."""
    quest = remaining(quest, member)
    using = _pending_use(quest, member)
    gone = _gone_focus_move(member, quest, using, why)
    if gone is not None:
        return gone
    if _circle_gone(member, quest, using):
        said = "%s: its circle is gone; the quest log has not caught up" % quest.title
        return Move(
            BLOCKED, quest.id, quest.klass, None, said, UNKNOWN, why, 0, quest.title
        )
    if _summoned_focus(using) and quest.id in getattr(member, "recently_taken", ()):
        # The take summoned the focus anew, so the uses before it do not count.
        tried, held_off = (), frozenset()
    if quest.id in held_off:
        if using is not None:
            said = "%s: using it changed nothing through %d target(s)" % (
                quest.title,
                len(tried) + 1,
            )
            return Move(
                BLOCKED,
                quest.id,
                quest.klass,
                None,
                said,
                USE_STALLED,
                why,
                1,
                quest.title,
            )
        said = "%s: no progress through %d pack(s) of its objective" % (
            quest.title,
            len(tried) + 1,
        )
        return Move(
            BLOCKED, quest.id, quest.klass, None, said, STALLED, why, 1, quest.title
        )
    block, said = _blocker(quest, member)
    lost = _lost_item_move(member, quest, using, block, why)
    if lost is not None:
        return lost
    if block == GROUP and outlevels_for_solo(member, quest):
        # #1094: the member so far outlevels the quest that the group blocker
        # is ignored and the quest is hunted solo. If the solo hunt stalls,
        # the STALLED blocker below (in HELPABLE) asks for help.
        block, said = "", ""
    if block:
        want = helpers_for(quest) if block == GROUP else 0
        spot = _densest(member, quest.fields) if block == GROUP else None
        blocked = Move(
            BLOCKED, quest.id, quest.klass, spot, said, block, why, want, quest.title
        )
        return _crossing(member, quest, why, blocked)
    if using is not None:
        return _use_move(member, quest, using, why, tried)
    if quest.uses and not quest.fields:
        gone = _items_gone(member, quest)
        if gone and _handed_over(member, quest, gone):
            said = "%s drops %s to take it again and be handed what it lost (item %d)"
            said %= (member.name, quest.title, gone[0])
            return Move(ABANDON, quest.id, quest.klass, None, said, "", why)
        if gone:
            said = "%s: the member does not carry item %d, which the quest asks for" % (
                quest.title,
                gone[0],
            )
            return Move(
                BLOCKED, quest.id, quest.klass, None, said, ITEM, why, 0, quest.title
            )
        # Everything the quest asks for is carried; its log has not caught up.
        said = (
            "%s: the member carries what its uses need; the quest log has not caught up"
            % quest.title
        )
        return Move(
            BLOCKED, quest.id, quest.klass, None, said, UNKNOWN, why, 0, quest.title
        )
    fields = within_level(member, solo_fields(quest))
    if quest.fields and not fields:
        return Move(
            BLOCKED,
            quest.id,
            quest.klass,
            None,
            _level_said(member, quest),
            LEVEL,
            why,
            0,
            quest.title,
        )
    spot = _densest(member, fields, tried)
    if spot is None:
        said = "%s: every pack of its objective was tried" % quest.title
        return Move(
            BLOCKED, quest.id, quest.klass, None, said, STALLED, why, 1, quest.title
        )
    return Move(
        HUNT,
        quest.id,
        quest.klass,
        spot,
        "%s hunts %s for %s" % (member.name, spot.name or "its objective", why),
        "",
        why,
    )


def _use_move(member, quest: Quest, use: Use, why: str, tried) -> Move:
    """The member walks to a target of the use and writes its row there."""
    spot = _nearest_untried(member, use.spots, tried)
    if spot is None:
        said = "%s: every target of its use was tried" % quest.title
        return Move(
            BLOCKED, quest.id, quest.klass, None, said, USE_STALLED, why, 1, quest.title
        )
    if use.verb == USE_HERE:
        what = "uses item %d beside" % use.item
    elif use.verb == CAST_MAINHAND:
        what = "casts spell %d on its weapon beside" % use.spell
    elif use.verb == FLY_EYE:
        what = "flies the Eye of Acherus from"
    elif use.verb == TALK:
        what = "speaks with"
    else:
        where = "beside" if use.beside else "on"
        what = "uses item %d %s" % (use.item, where) if use.verb == USE_ITEM else "uses"
    said = "%s %s %s for %s" % (member.name, what, spot.name or "its target", why)
    return Move(USE, quest.id, quest.klass, spot, said, "", why, use=use)


def talk_command(quest) -> str:
    """The row that hears out the creature `quest` has the member speak to."""
    creature, menu, option = SPOKEN[int(quest)]
    words = (TALK, creature, menu, option, int(quest))
    return "%s creature:%d menu:%d option:%d quest:%d" % words


def use_command(use: Use, spot: Spawn) -> str:
    """The kind='quest' command row that does this use at `spot`."""
    if use.verb == USE_HERE or use.beside:
        return "%s item:%d" % (USE_HERE, int(use.item))
    if use.verb == CAST_MAINHAND:
        return "%s spell:%d" % (CAST_MAINHAND, int(use.spell))
    if use.verb == FLY_EYE:
        return "%s quest:%d" % (FLY_EYE, int(use.quest))
    if use.verb == TALK:
        return talk_command(use.quest)
    if use.verb == USE_ITEM:
        return "%s creature:%d item:%d" % (USE_ITEM, int(spot.entry), int(use.item))
    return "%s %d" % (USE_OBJECT, int(spot.entry))


def blocked_sentence(member, move: Move) -> str:
    return "%s cannot do its %s class quest: %s (%s)" % (
        member.name,
        CLASS_NAMES.get(move.klass, "class"),
        move.blocker,
        move.said,
    )


def helps(book: Book, member, avoid=None, held_off=frozenset()) -> list:
    """The BLOCKED Moves a guildmate can help with (a group quest, a hunt that
    stalled) that the member has no other class move ahead of: the member asks
    for these in guild chat (classask.py)."""
    return [
        m
        for m in moves(book, member, avoid, held_off)
        if m.kind == BLOCKED and m.blocker in HELPABLE and m.want
    ]


def objective_spot(book, move: Move, member, *, objective=None):
    """The creature spawn a party walks to for a helpable move, None when it
    has none: the group quest's own densest pack (Move.spot), or, for a hunt
    given up after it stalled, the densest pack of the quest's objective with
    no pack left out (a party can face the pack a lone member could not).

    A use that changed nothing (USE_STALLED) has no spot: a party walk only
    gets the party there, and the use is the leader's own row."""
    if move.spot is not None:
        return move.spot
    if move.blocker != STALLED:
        return None
    if objective is None:
        quest = book.quests.get(int(move.quest)) if book is not None else None
        if quest is None:
            return None
        objective = remaining(quest, member)
    return _densest(member, objective.fields)


def no_party_spot(book, move: Move, member) -> bool:
    """Whether `move` is a helpable blocker (HELPABLE, with helpers wanted)
    that no party could help with: objective_spot finds it no spawn to walk
    to. Such a quest is not asked for in guild chat and yields to levelling
    until the member may try it alone again (guildjobs.class_helps)."""
    return (
        move.kind == BLOCKED
        and move.blocker in HELPABLE
        and bool(move.want)
        and objective_spot(book, move, member) is None
    )


def no_party_why(move: Move) -> str:
    """Why no party can help with a no_party_spot move, for the log."""
    if move.blocker == USE_STALLED:
        return "a party walk only gets the party there, and the use is the member's own"
    return "no spawn of its objective is on the member's map for a party to walk to"


def handins(book: Book, member) -> list:
    """The hand-in Move of every class quest of the member's class that its log
    holds complete, those with an ender on the member's map first, then the
    lowest quest id (wow-overseer#4400).

    `moves` walks only the chain of a reward spell the member lacks. A complete
    quest that grants no spell (Cenarion Aid, Magecraft), or whose spell the
    member already knows or was rewarded through a sibling variant (the second
    Call of Air), is on no such chain and was never handed in: ten level-60
    raid seats held fifteen of them at status 1 on 2026-12-19. A held, complete
    quest is owed a hand-in whatever it rewards; the module walks the member to
    the nearest ender and turns it in, as it does a chain's last quest. An ender
    on another map is a CROSS or a named blocker, as for a chain."""
    out = []
    for qid in book.quest_ids():
        quest = book.quest(qid)
        if quest.klass != int(member.class_id) or qid in member.quests_done:
            continue
        if _status(member, qid) != STATUS_COMPLETE:
            continue
        if qid == FIRE_SAPTA_QUEST and member.count(FIRE_SAPTA_ITEM):
            # The core refuses a second one: the sapta it has is drunk first.
            continue
        if qid == BANEHOLLOW_QUEST and TAINT_OF_SHADOW_SPELL in getattr(
            member, "auras", ()
        ):
            enders = list(quest.enders)
        else:
            enders = own_side(member, quest.enders)
        option = (TURN_IN, quest, _nearest(member, enders), qid)
        out.append(_move_of(member, option, (quest.klass, ())))
    return sorted(out, key=lambda m: m.kind != TURN_IN)


def next_move(
    book: Book,
    member,
    avoid=None,
    held_off=frozenset(),
    *,
    released=frozenset(),
):
    """(the move to make or None, [blocker sentences]) for one member.

    The first move that is not blocked wins; every blocked one is named, so a
    member that does nothing says why. A complete quest is handed in before
    anything else is worked (`handins`), across the water too: that crossing
    ends with the hand-in. A later reward's CROSS does not pass over an earlier
    reward held here (_held_here, NO BOAT BACK)."""
    blocked = []
    held = None
    ready = handins(book, member)
    # A chain's own hand-in is named once, as the hand-in: left in the chain's
    # place it waits behind the take of every earlier reward (#4400).
    complete = {m.quest for m in ready}
    chain = moves(book, member, avoid, held_off)
    for move in ready + [m for m in chain if m.quest not in complete]:
        if move.kind == BLOCKED:
            move = _isle_route(book, member, move)
        if move.kind == BLOCKED:
            blocked.append(blocked_sentence(member, move))
            if held is None and _held_here(book, member, move, released):
                held = move
            continue
        if move.kind in (CROSS, ISLE_ORB) and held is not None:
            blocked.append(_waits_sentence(member, move, held))
            continue
        return move, blocked
    return None, blocked


def _isle_route(book: Book, member, blocked: Move) -> Move:
    """The first leg to a class quest that lies on map 530 only, for a member
    whose next leg is not that map's own boat: the Horde's orb
    (_isle_orb_route) or the Alliance's crossing to the boat (_isle_boat_leg)."""
    return _isle_boat_leg(book, member, _isle_orb_route(book, member, blocked))


def _isle_boat_leg(book: Book, member, blocked: Move) -> Move:
    """Cross to the continent the member's boat to map 530 sails from.

    The boat of the Alliance sails from Kalimdor. A member on the Eastern
    Kingdoms was told so and stayed for good; from Kalimdor cross_map asks the
    second crossing. A quest in the log is judged by where it is handed in, one
    not yet taken by where it starts."""
    if blocked.kind != BLOCKED or blocked.blocker != MAP:
        return blocked
    quest = book.quests.get(int(blocked.quest))
    boat = _isle_boat(member)
    if quest is None or boat is None or member.map_id is None:
        return blocked
    ends = quest.enders if _status(member, quest.id) else quest.starters
    if not _isle_only(member, ends) or int(member.map_id) == boat:
        return blocked
    if _walled(member, boat):
        return blocked
    said = "%s crosses to %s for the boat to map 530, for %s" % (
        member.name,
        MAP_WORDS[boat],
        blocked.title or quest.title,
    )
    return Move(
        CROSS,
        quest.id,
        quest.klass,
        None,
        said,
        "",
        blocked.why,
        0,
        quest.title,
        None,
        boat,
    )


def boat_on_landing(book: Book, member, move) -> int:
    """The map of the second crossing after `move`, the leg _isle_boat_leg made,
    or -1. cross_map answers it from the dock, as it will for the next pass."""
    quest = book.quests.get(int(move.quest)) if book is not None else None
    if quest is None or move.kind != CROSS or int(move.to_map) != _isle_boat(member):
        return -1
    ends = quest.enders if _status(member, quest.id) else quest.starters
    return cross_map(replace(member, map_id=int(move.to_map)), ends)


def next_work(quest: Quest, member) -> tuple:
    """(kind, spawns, use): the step the quest wants of the member now and where
    it is: the take at its givers, the hand-in at its enders, the use at its
    targets or the hunt at its creatures."""
    status = _status(member, quest.id)
    if not status:
        return TAKE, quest.starters, None
    if status == STATUS_COMPLETE:
        return TURN_IN, quest.enders, None
    use = _pending_use(quest, member)
    return (HUNT, quest.fields, None) if use is None else (USE, use.spots, use)


def _isle_orb_route(book: Book, member, blocked: Move) -> Move:
    """Reach a map 530 class quest through the Horde orb.

    The giver may be a creature or a gameobject. The Horde has no boat to the
    isles, and the orb is the walk a Blood Elf already uses when the only
    giver is a gameobject there. A creature giver that stands only there is
    the same walk, and so is the rest of a quest a member took there and left
    with: its work or its ender (next_work).
    """
    if blocked.blocker != MAP or int(getattr(member, "race", 0) or 0) != ISLE_ORB_RACE:
        return blocked
    quest = book.quests.get(int(blocked.quest))
    if quest is None or not book.isle_orbs:
        return blocked
    if not _isle_only(member, next_work(quest, member)[1]):
        return blocked
    here = int(member.map_id)
    if here == getattr(member, "raid_map", None):
        return blocked  # a raid seat keeps to its raid's continent
    if here == 0:
        orb = _nearest(
            member,
            tuple(s for s in book.isle_orbs if int(s.map_id) == 0),
        )
        if orb is None:
            return blocked
        said = "%s walks to %s and uses it to reach map 530 for %s" % (
            member.name,
            orb.name or "the Orb of Translocation",
            blocked.title or quest.title,
        )
        return Move(
            ISLE_ORB,
            quest.id,
            quest.klass,
            replace(orb, near=ISLE_ORB_NEAR),
            said,
            "",
            blocked.why,
            0,
            quest.title,
            None,
            ISLE_MAP,
        )
    if here == 1 and not _walled(member, 0):
        said = (
            "%s crosses to Eastern Kingdoms to reach the Orb of Translocation for %s"
            % (member.name, blocked.title or quest.title)
        )
        return Move(
            CROSS,
            quest.id,
            quest.klass,
            None,
            said,
            "",
            blocked.why,
            0,
            quest.title,
            None,
            0,
        )
    return blocked


# NO BOAT BACK (wow-overseer#2032, 2026-11-07). An Alliance warlock's Voidwalker
# chain is in Elwynn and Stormwind and its Succubus chain (Heartswood) in
# Ashenvale. Each reward group was judged on its own, so a member that crossed
# to the Eastern Kingdoms for Surena Caledon and found its hunt held for a while
# (the one spawn refused or tried) took the next reward's first move, a boat back
# to Kalimdor, and on Kalimdor the Voidwalker hold had lapsed, so it sailed
# again: Nubb, Sogg and Lugg crossed three to four times a day and 11 of the 14
# Alliance warlocks without Summon Voidwalker held its quest unfinished. A quest of an
# earlier reward that is in the member's log, held for a reason of its own
# (HOLDING), with its work on the member's own map, keeps the member on that
# continent: the hold is waited out where it stands, as _live does within one
# reward. Moves on the same continent still go.


def _held_here(book: Book, member, move: Move, released=frozenset()) -> bool:
    """True when a BLOCKED move is a HOLDING one, its quest is in the member's
    log, it is not permanently refused on this map (`released`), and its work
    (the objective, or a use's targets) lies on the member's map."""
    if (
        move.blocker not in HOLDING
        or not _status(member, move.quest)
        or int(move.quest) in (released or ())
    ):
        return False
    quest = book.quests.get(int(move.quest))
    if quest is None or member.map_id is None:
        return False
    here = int(member.map_id)
    spots = list(remaining(quest, member).fields) + [
        s for u in quest.uses for s in u.spots
    ]
    return any(int(s.map_id) == here for s in spots)


def _waits_sentence(member, move: Move, held: Move) -> str:
    return "%s does not cross to %s for %s: %s waits here first (%s)" % (
        member.name,
        MAP_WORDS.get(int(move.to_map), "map %d" % int(move.to_map)),
        move.title or move.why,
        held.title or held.why,
        held.blocker,
    )


# --- the hunt's clock and the asks ----------------------------------------------

REROLL, GIVE_UP = "reroll", "giveup"


@dataclass(frozen=True)
class Hunt:
    """One member's current hunt: the quest, its progress when last seen, when
    that last changed, the packs tried without progress, and (when set) the
    moment the quest is given up until. A verified loot row can refresh the
    clock once while the saved quest counters catch up."""

    quest: int
    progress: int
    since: float
    tried: tuple = ()
    until: float | None = None
    loot_row: int = 0


def _hunt_over(hunt: Hunt, now) -> bool:
    """Whether what is known of this hunt no longer counts: its hold-off has
    passed, or nobody worked it for GIVE_UP_MINUTES.

    A worked hunt moves its clock at least every HUNT_STALL_MINUTES. One whose
    only target was tried is not worked, and without this it was never asked
    again, for the tried mark went only with progress on the quest. A member
    that was away as long starts a clock of its own when it comes back."""
    if hunt.until is not None:
        return hunt.until <= now
    return now - hunt.since >= GIVE_UP_MINUTES * 60


class Hunts:
    """What each member's hunt has done lately. In memory here; the bridge's
    subclass keeps it across a restart (classkept.py), because a hunt needs longer
    to come to its end than the bridge often runs.

    Times are seconds from one clock for the life of the object, any epoch
    (time.time() or time.monotonic(), which may start near 0): no time is a
    sentinel, an unset hold-off is None."""

    def __init__(self):
        self._by: dict = {}
        # The realm's free hunt slots (classhunt.Slots) for the pass being
        # planned, set by the bridge before it plans; None keeps the walk-only
        # hunt (a worldserver with no hunt verb, or one not yet read).
        self.slots = None
        # Whether the hunt row may name the item it wants (`item:`, mod-overseer
        # #871); False while the worldserver is known to reject the token.
        self.items = True

    def get(self, name):
        return self._by.get(name)

    def state(self, name, now) -> tuple:
        """(avoid, held_off) for moves(): the packs tried for the member's
        hunt, and the quest given up while its hold-off lasts."""
        hunt = self._by.get(name)
        if hunt is None or _hunt_over(hunt, now):
            return {}, frozenset()
        off = frozenset({hunt.quest}) if hunt.until is not None else frozenset()
        return {hunt.quest: hunt.tried}, off

    def observe(
        self, name, quest, progress, spot, now, failed=False, *, loot_row=0
    ) -> str:
        """Record one pass of a hunt toward `spot`; REROLL when it has stalled
        and another pack is to be tried, GIVE_UP when it stalled through every
        retry, else "". Verified quest loot refreshes the clock once per row
        and keeps the tried packs until the quest counters change."""
        hunt = self._by.get(name)
        fresh = hunt is None or hunt.quest != quest or _hunt_over(hunt, now)
        if not fresh and hunt.until is not None:
            return ""
        if fresh:
            hunt = Hunt(quest, progress, now, loot_row=loot_row)
        elif progress != hunt.progress:
            hunt = Hunt(quest, progress, now, loot_row=max(hunt.loot_row, loot_row))
        elif loot_row > hunt.loot_row:
            hunt = replace(hunt, since=now, loot_row=loot_row)
        idle = now - hunt.since >= HUNT_STALL_MINUTES * 60
        if not (idle or failed):
            self._by[name] = hunt
            return ""
        tried = hunt.tried + ((int(spot.map_id), float(spot.x), float(spot.y)),)
        if len(tried) > MAX_REROLLS:
            self._by[name] = replace(
                hunt, since=now, tried=tried, until=now + GIVE_UP_MINUTES * 60
            )
            return GIVE_UP
        self._by[name] = replace(hunt, since=now, tried=tried)
        return REROLL

    def give_up(self, name, quest, now) -> None:
        """Give a quest up for GIVE_UP_MINUTES at once: the world refused its
        use for good (classuse.NEVER), so no other target is worth a try."""
        hunt = self._by.get(name)
        tried = hunt.tried if hunt is not None and hunt.quest == quest else ()
        self._by[name] = Hunt(int(quest), 0, now, tried, now + GIVE_UP_MINUTES * 60)

    def pause(self, name, quest, now) -> None:
        """Restart the stall clock of a hunt that is waiting on the realm, not
        on the member: a far walk refused for a wall that moves (BACKOFF_MINUTES)
        or held back for want of a slot. The 30 minutes count a member hunting
        with no progress, and a member standing in a queue has not hunted."""
        hunt = self._by.get(name)
        if hunt is None or hunt.quest != quest or hunt.until is not None:
            return
        self._by[name] = replace(hunt, since=now)

    def used(self, name, quest, now) -> None:
        """Restart the stall clock of a hunt whose use the module answered as
        done (classuse.DONE). A Binding's Runes of Summoning summon the demon at
        the circle, but the quest counter moves only when the demon dies, so
        the walk, the use and the fight would otherwise count as one stall and
        a quest with one circle be called tried although the use worked. The
        packs tried stay tried and a hold-off stays: only this target worked."""
        self.pause(name, quest, now)

    def forget(self, name) -> None:
        self._by.pop(name, None)


class Owing:
    """How long each member has owed a class quest with no progress. In memory
    here; the bridge's subclass keeps it across a restart (bridge.py).

    A member's progress is a mark (guildjobs.progress_mark): when it changes the
    clock starts over. Times are seconds from one clock for the life of the
    object, any epoch."""

    def __init__(self):
        self._by: dict = {}

    def idle(self, name, mark, now) -> float:
        """Seconds since the member's mark last changed (0.0 the first time it
        is seen)."""
        seen = self._by.get(name)
        if seen is None or seen[0] != mark:
            self._by[name] = (mark, now)
            return 0.0
        return max(0.0, now - seen[1])

    def expired(self, name, mark, now, hours=OWED_HOURS) -> bool:
        """Whether the member has made no progress for `hours`."""
        return self.idle(name, mark, now) >= hours * 3600

    def stalled_for(self, name, now, hours=OWED_HOURS) -> bool:
        """Read-only check: whether `name` already has a recorded mark unchanged
        for at least `hours`. Starts no clock and mutates nothing."""
        seen = self._by.get(name)
        return seen is not None and max(0.0, now - seen[1]) >= hours * 3600

    def copy(self) -> "Owing":
        """A plain copy to judge by in another thread: what is asked of it
        starts no clock here and saves none."""
        plain = Owing()
        plain._by = dict(self._by)
        return plain

    def forget_unowed(self, seen, owing) -> None:
        """Forget every member of `seen` (the members one pass read) that is not
        in `owing`: one that owes nothing starts a fresh clock the day it owes
        again. A member the pass did not read is left alone, so two guilds'
        passes keep each other's clocks."""
        owing = set(owing)
        for name in [n for n in seen if n not in owing]:
            self._by.pop(name, None)


@dataclass(frozen=True)
class Help:
    """A member's class quest that a guildmate could help with. `tries` is how
    many asks for it in a row came to no party (guildjobs.class_ask_streak):
    from classask.ESCALATE_AFTER_ASKS the ask goes to the server too."""

    member: str
    guild: str
    level: int
    map_id: int
    move: Move
    tries: int = 0
    objective: Quest | None = None
