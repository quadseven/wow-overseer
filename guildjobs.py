"""Every guild member's job, earned in play: farm, gather, post, sell, level (#194).

WHAT THE OPERATOR ASKED FOR (2026-09-24). "NATURALLY EARNED ONLY! All guild
members can feel free to contribute! I expect the 10 guild maintenance members
to farm and contribute the most since they will never raid! And the warlocks
doing nothing but summoning can farm occasionally too near their summon areas."
Both guilds are 71 places (raidlineup.py): the family, forty raiders, ten on
maintenance and twenty-one warlocks kept for summoning. Every guild bot is
restarted at level 1 with nothing, and the random-bot factory no longer hands a
guild member anything, so whatever a member gives the guild it has gathered,
looted or been paid for in play.

WHAT EACH ROLE DOES, and the order a member's work is chosen in each pass. One
step per member per pass; a step is a walk and the rows that follow it, the
guild corps' own `Step` shape, run by the corps' own runner in the bridge.

  maintenance  1. train: learn the two gathering trades the guild gave it (see
                  TRADE SPLIT) at a real trainer, and each next rank as its
                  skill reaches the ceiling, level and purse allowing; the
                  module's `walk-to-trainer skill:` buys the rank through the
                  core's own Trainer::TeachSpell, so the trainer is paid.
               2. tool: buy the Mining Pick or Skinning Knife its trade needs
                  (`walk-to-vendor item:` then `buy`), because the core will
                  not let it mine or skin without one.
               3. post: mail the materials it carries to whoever in the guild
                  uses them (see WHERE MATERIALS GO).
               4. sell: walk to any vendor that buys (`walk-to-vendor any`)
                  and sell what it has no use for (vendorsale.py).
               5. farm: walk to a field of nodes its skill can open at a level
                  it can survive (gatheraim.choose, over the world's own node
                  spawns), with `walk-to-spawn gameobject:`; there the module
                  lets it go and its own gather and grind strategies work. A
                  skinner with no node trade is sent instead to the densest
                  pack of beasts it can kill and skin (`skinning_field`, over
                  the world's creature spawns), with `walk-to-spawn creature:`.
  summoner     post and sell like anybody. Below level 20 it levels, because
               Ritual of Summoning is learned at 20 and needs a Soul Shard.
               With the ritual it is given a door (see WHICH DOOR) and, while
               no summon is waiting on it, walks to that door's meeting stone
               with `walk-to-spawn` and farms there; the summon itself is
               quadseven/mod-overseer#702's.
  raider       post and sell, with a higher bar: its bags are for the raid.
               It levels on its own and raids when the guild does.

  every role   level: before its ordinary job, a member that has outgrown the
               zone it stands in (its level over the zone's quest band, a
               capital or a starting zone, or map 530) walks to the flight
               master of the lowest quest hub of its side whose band fits its
               level, with `walk-to-spawn creature:` (guildlevel.py). Never a
               roster family member, whom levelroute.py walks.

The gold each role posts is guildwork.py's, which gives maintenance the
largest share.

NATURALLY EARNED ONLY. A member acts here only once `eligible` says it has
restarted naturally (natural.py's gate, which the bridge asks). A
member that has not is listed with why and left alone: nothing it carries or
holds was earned. Nothing here ever grants, teaches, gives or teleports; every
row is a verb a player has, and every coordinate is a spawn row of the world's
own tables named by its id.

WHERE MATERIALS GO. Herbs, ore, stone, bars, leather, cloth, meat and elemental
materials a member carries go by post, one stack a letter, to the family member
of its guild who holds the craft that uses them (alchemy for herbs, and so on),
the highest skill first, and a maintenance member posts such a stack before
its PvP, mail and level steps (crafter_post_first, #2397); with nobody
holding it, to the guild master, whose guild-bank pass files them into the
Materials tab (bankpolicy.py). An item reserved on its holder (`overseer_keep`,
read through keep.py) is never posted or sold.

TRADE SPLIT. Each maintenance member takes two of the three gathering trades,
as a guild officer would split them: whatever it already holds first, then the
trade the crew has fewest of, herbalism before mining before skinning on a tie
(herbs feed the raid's potions, bankpolicy's Raid Supplies). Ten members give
seven, seven and six.

WHICH DOOR. A warlock with the ritual serves the dungeon door whose band fits
its level (campaignplan.RUNS, asked through council.door_refusal_kind as a
party of one, so the faction, level floor and crossing rules are the family's
own) and farms near that door's meeting stone, the stone nearest the door's
entrance (entrances.json) in the world's spawn table. The warlocks are spread
over the doors that fit, fewest first.

THE CLOTH TRADES (the operator, 2026-09-29: "those are valuable crafting
resources for someone"). Every maintenance member also learns First Aid, a
secondary trade that costs no primary slot, and one member in three takes
Tailoring in place of one gathering trade (`choose_tailors`). A member that
holds either casts what the cloth in its own bags allows (`_craft_step`):
Linen Bandage, then Bolt of Linen Cloth, each the recipe craft.py keeps for
its skill value. Any other crafting trade craft.py covers is cast the same
way from what the member carries (2026-10-05). One member in five, never a
tailor, takes Alchemy beside Herbalism (`choose_alchemists`): those are the
alchemists guildcorps posts for the raid's potions, and before them nobody
outside the family ever started the trade. It keeps one batch of the
materials its next casts eat (craft_keep, #2397) and posts the rest. The
trainer rows are `walk-to-trainer skill:` and the casts are `cast` rows:
what a player does, paid for at a trainer.

THE GUILD FOCUS (`GUILD_FOCUS`, 2026-10-05). A guild named with focus craft
gives every free member the maintenance work above, natural or not for its
own casts and fields; focus dungeon keeps today's jobs. See THE GUILD FOCUS
below.

PURE MODULE: rows in, steps and sentences out. No MySQL, no clock.
"""

from __future__ import annotations

import contextlib
import copy
import deathloop
import functools
import json
import logging
import math
import os
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any

import attunestep
import flightseat
import boatqueue
import boundgear
import campaignplan
import classask
import classic
import classhunt
import classquest
import classwindow
import familyclass
import council
import craft
import craft_rhythm
import craft_supply
import dungeonpath
import gearup
import corpstickets
import guildcorps
import guildlevel
import guildroute
import guildrun
import guildtrades
import guineapig
import headtrip
import hearthcast
import hunterpet
import keep
import levelroute
import lootpolicy
import mountbuy
import places
import purse
import pvpgear
import raidsupply
import questledger
import raidlineup
import raidroles
import raidrun
import raidteams
import recipebook
import restsupply
import retrygate
import auction
import bankerloop
import classreagents
import situation
import standstill
import vendorsale
import weaponskill

from world_data import DATA_ROOT

log = logging.getLogger(__name__)

HERBALISM = guildcorps.HERBALISM
MINING = guildcorps.MINING
SKINNING = guildcorps.SKINNING
GATHERING = (HERBALISM, MINING, SKINNING)
FIRST_AID = 129
COOKING = guildcorps.COOKING
TAILORING = guildcorps.TAILORING
SKILL_NAMES = {
    HERBALISM: "Herbalism",
    MINING: "Mining",
    SKINNING: "Skinning",
    FIRST_AID: "First Aid",
    TAILORING: "Tailoring",
    164: "Blacksmithing",
    165: "Leatherworking",
    171: "Alchemy",
    185: "Cooking",
    202: "Engineering",
}

# The primary trades, gathering and crafting, by skill line. Two may be held.
PRIMARY_SKILLS = frozenset({164, 165, 171, 182, 186, 197, 202, 333, 393, 755, 773})
MAX_PRIMARY = 2

# The roles, as raidlineup.build_lineup names them.
MAINTENANCE, SUMMONER, RAIDER, FAMILY = "maintenance", "summoner", "raider", "family"
UNASSIGNED = "unassigned"
# A guild banker (#2660): in none of the lineup's groups, and it stays in
# its vault city (bankerloop.py).
BANKER = bankerloop.BANKER


@dataclass(frozen=True)
class Rank:
    """One trainer rank of a gathering trade.

    `spell` is the trainer's spell, `cap` the ceiling it gives, `level` and
    `needs` the character level and skill value the trainer asks, `cost` its
    price in copper before any reputation discount.
    """

    spell: int
    cap: int
    level: int
    needs: int
    cost: int


# THE RANKS, MEASURED RATHER THAN REMEMBERED: acore_world.trainer_spell on the
# dev world, 2026-09-24 (the least MoneyCost per SpellId across the trainers
# that teach it). Expert and Artisan past 300 are Outland ranks, left out under
# the classic ruleset. The module's trainer walk asks the core, not this table,
# which rank a trainer sells; this table only keeps the pass from asking before
# the level or the purse allows it.
RANKS = {
    HERBALISM: (
        Rank(2372, 75, 5, 0, 10),
        Rank(2373, 150, 10, 50, 500),
        Rank(3571, 225, 10, 125, 5000),
        Rank(11994, 300, 25, 200, 50000),
    ),
    MINING: (
        Rank(2581, 75, 5, 0, 10),
        Rank(2582, 150, 10, 50, 500),
        Rank(3568, 225, 10, 125, 5000),
        Rank(10249, 300, 25, 200, 50000),
    ),
    SKINNING: (
        Rank(8615, 75, 0, 0, 10),
        Rank(8619, 150, 0, 50, 500),
        Rank(8620, 225, 10, 125, 5000),
        Rank(10769, 300, 25, 200, 50000),
    ),
}

# THE CLOTH TRADES (the operator, 2026-09-29: "those are valuable crafting
# resources for someone"). Every guild's maintenance crew learns First Aid, a
# secondary trade that costs no primary slot, and a third of it also takes
# Tailoring in place of one gathering trade, so cloth the crew loots has a
# consumer that is not a family member. Measured on the dev world
# (acore_world.trainer_spell, 2026-09-29): Apprentice First Aid is the
# wrapper 3279 (one silver, no level); Journeyman and Expert are 3280 and
# 54254. Tailoring's ranks are the corps' own 3911, 3912 and 3913.
#
# ARTISAN, THE RANK AT 200 (2026-10-05). `acore_world.trainer_spell` sells
# Artisan First Aid as 10847 (ReqSkillRank 200, ReqLevel 35, 25000c, trainers
# 81, 82 and 83: every First Aid trainer) and Artisan Tailoring as 12181
# (ReqSkillRank 200, ReqLevel 35, 50000c, trainers 72, 73 and 74: every
# Tailoring trainer). The realm's Spell.dbc (md5 543b9fe6...) says each is a
# wrapper whose SPELL_EFFECT_LEARN_SPELL teaches the rank spell, 10846 and
# 12180, and whose SPELL_EFFECT_SKILL_STEP is step 4 of skill 129 and 197:
# the 300 ceiling. Without these rows the crew and the family stopped at 225.
RANKS[FIRST_AID] = (
    Rank(3279, 75, 0, 0, 100),
    Rank(3280, 150, 0, 50, 500),
    Rank(54254, 225, 0, 125, 1000),
    Rank(10847, 300, 35, 200, 25000),
)
RANKS[TAILORING] = (
    Rank(3911, 75, 5, 0, 10),
    Rank(3912, 150, 10, 50, 500),
    Rank(3913, 225, 20, 125, 5000),
    Rank(12181, 300, 35, 200, 50000),
)

# LEATHERWORKING AND ALCHEMY, THE SAME FOUR RANKS (2026-10-05). Read from
# `trainer_spell` on the dev world (least MoneyCost across the trainers that
# teach each: 4 for Leatherworking, 3 for Alchemy) and from Spell.dbc (md5
# 543b9fe6...): each is a wrapper whose SPELL_EFFECT_LEARN_SPELL teaches the
# rank spell (Leatherworking 2108, 3104, 3811, 10662; Alchemy 2259, 3101,
# 3464, 11611) and whose SPELL_EFFECT_SKILL_STEP is step 1 to 4 of skill 165
# or 171: ceilings 75, 150, 225, 300. Expert asks level 20 and Artisan 35,
# like Tailoring's. `next_rank` and `ranks_due` need nothing else: the
# family's rank errand reads this table (bridge._RANK_FACTS_SQL), and the
# crew's `_train_step` reads it for a held crafting trade.
LEATHERWORKING, ALCHEMY = 165, 171
RANKS[LEATHERWORKING] = (
    Rank(2155, 75, 5, 0, 10),
    Rank(2154, 150, 10, 50, 500),
    Rank(3812, 225, 20, 125, 5000),
    Rank(10663, 300, 35, 200, 50000),
)
RANKS[ALCHEMY] = (
    Rank(2275, 75, 5, 0, 10),
    Rank(2280, 150, 10, 50, 500),
    Rank(3465, 225, 20, 125, 5000),
    Rank(11612, 300, 35, 200, 50000),
)
RANKS[COOKING] = (
    Rank(2550, 75, 5, 0, 10),
    Rank(3102, 150, 10, 50, 500),
    Rank(3413, 225, 20, 125, 5000),
    Rank(18260, 300, 35, 200, 25000),
)
# BLACKSMITHING, ENGINEERING AND ENCHANTING, THE SAME FOUR RANKS (#774,
# 2026-10-10). Without these rows `ranks_due` never wrote a rank errand for a
# family smith (Grug, Zug), engineer (Grog, Zrog) or enchanter (Og, Oz), and
# each stopped at 75. Read from `trainer_spell` on the dev world (least
# MoneyCost across trainers 58-60, 84-92 and 94-96) and from Spell.dbc (md5
# 543b9fe6...): each is a wrapper whose SPELL_EFFECT_LEARN_SPELL teaches the
# rank spell (Blacksmithing 2018, 3100, 3538, 9785; Engineering 4036, 4037,
# 4038, 12656; Enchanting 7411, 7412, 7413, 13920) and whose
# SPELL_EFFECT_SKILL_STEP (44) is step 1 to 4 of skill 164, 202 or 333:
# ceilings 75, 150, 225, 300. The Outland ranks past 300 are left out under
# the classic ruleset.
BLACKSMITHING, ENGINEERING, ENCHANTING = 164, 202, 333
RANKS[BLACKSMITHING] = (
    Rank(2020, 75, 5, 0, 10),
    Rank(2021, 150, 10, 50, 500),
    Rank(3539, 225, 20, 125, 5000),
    Rank(9786, 300, 35, 200, 50000),
)
RANKS[ENGINEERING] = (
    Rank(4039, 75, 5, 0, 10),
    Rank(4040, 150, 10, 50, 500),
    Rank(4041, 225, 20, 125, 5000),
    Rank(12657, 300, 35, 200, 50000),
)
RANKS[ENCHANTING] = (
    Rank(7414, 75, 5, 0, 10),
    Rank(7415, 150, 10, 50, 500),
    Rank(7416, 225, 20, 125, 5000),
    Rank(13921, 300, 35, 200, 50000),
)
SKILL_NAMES[ENCHANTING] = "Enchanting"

# The crafting trades whose rank a member buys once it holds them, beside the
# gathering trades `split_trades` hands out. A trade is never started here.
RANKED_CRAFTS = (LEATHERWORKING, ALCHEMY)

# One maintenance member in this many is a tailor: a crew of ten gives three.
TAILOR_EVERY = 3

# One maintenance member in this many is an alchemist: a crew of ten gives two,
# the two guildcorps.ROLES asks for the raid's potions (#275). plan_corps fills
# that post only from a member that already holds Alchemy, and nothing started
# the trade outside the family, so both guilds' posts stood empty (2026-10-10).
ALCHEMIST_EVERY = 5

# A RECIPE A TRAINER ADDS TO THE BOOK BY ITSELF: craft.AUTO_LEARNED, the one
# set the crew, the family and the stand-in read. Any other recipe is cast
# only once `character_spell` says the member knows it.
AUTO_LEARNED = craft.AUTO_LEARNED
# EVERY CRAFTING TRADE craft.RECIPES COVERS (2026-10-05). Cooking first, then
# First Aid, a secondary trade every member may hold, then Tailoring, then the
# rest by skill line. A trade with no recipe castable in place (Mining's smelts
# need a forge) simply never yields a cast.
#
# COOKING GOES FIRST (#761). One craft step is written per pass and the craft
# cooldown follows it, so the first trade with materials in the bags takes
# every turn. A cook carries a stack of Linen Cloth for weeks, and with First
# Aid first its meat was never reached: on 2026-10-27 the Bonkers cook stood at
# Cooking 1/75 and every craft step it took was a Linen Bandage. Meat arrives a
# few pieces at a time, so casting it when it is there costs First Aid little.
CRAFT_SKILLS = (COOKING, FIRST_AID, TAILORING) + tuple(
    sorted(s for s in craft.RECIPES if s not in (COOKING, FIRST_AID, TAILORING))
)
CRAFT_SPELLS = frozenset(
    r.spell_id for skill in CRAFT_SKILLS for r in craft.RECIPES.get(skill, ())
)
# Casts in one stand, so a stand stays short; the next pass casts more.
CRAFT_BATCH = 10

# A rank is bought once the skill is this close to its ceiling, as a player
# does: the last points of a rank come slowly and the next rank is the point.
RANK_UP_MARGIN = 5

# THE TOOLS. A bot does not mine without a pick or skin without a knife:
# mod-playerbots' LootObject::IsLootPossible lists the items that count, and
# these are its lists. The one bought is the vendor's: a Mining Pick or a
# Skinning Knife, item_template.BuyPrice 81 and 82 copper, 2026-09-24, sold by
# 218 and 113 vendor spawns on the dev world.
MINING_PICK, SKINNING_KNIFE = 2901, 7005
TOOLS = {
    MINING: (MINING_PICK, "Mining Pick", 81),
    SKINNING: (SKINNING_KNIFE, "Skinning Knife", 82),
}
TOOL_ENTRIES = {
    MINING: frozenset(
        {756, 778, 1819, 1893, 1959, 2901, 9465, 20723, 40772, 40892, 40893}
    ),
    SKINNING: frozenset({7005, 12709, 19901, 40772, 40893}),
}

# Warlocks. Ritual of Summoning is taught at level 20 and eats a Soul Shard.
RITUAL_OF_SUMMONING = 698
RITUAL_LEVEL = 20
SOUL_SHARD = 6265

# WHAT COUNTS AS A MATERIAL: item_template class 7 (Trade Goods) with these
# subclasses: 5 cloth, 6 leather, 7 metal and stone, 8 meat, 9 herb, 10
# elemental. Everything a gatherer, a skinner or a cloth-dropping mob gives.
TRADE_GOODS = 7
MATERIAL_SUBCLASSES = {
    5: "cloth",
    6: "leather",
    7: "metal and stone",
    8: "meat",
    9: "herb",
    10: "elemental",
}

# WHO USES WHICH MATERIAL: the crafts that consume it, first one held wins.
# Tailoring and first aid take cloth; leatherworking leather; blacksmithing,
# engineering and jewelcrafting metal and stone; cooking meat; alchemy herbs;
# the crafts that use elementals.
CONSUMERS = {
    5: (197, 129),
    6: (197, 165),
    7: (164, 202, 755),
    8: (185,),
    9: (171, 773),
    10: (171, 164, 165, 197, 202),
}

# Grey loot: quality 0 with a vendor price. Nobody in any guild needs it.
JUNK_QUALITY = 0

# OUTGROWN WHITE GEAR SELLS LIKE GREY. On wow-dev on 2026-10-04 the first
# guild mail collections were refused "no room in the bags" for 4 of 6
# members, whose bags held the starter weapons and armor they had replaced
# (Cudgel, Practice Sword, Simple Dagger, Scout's Boots) and no grey at all.
# A white weapon or armor piece carried in the bags, OUTGROWN_LEVELS or more
# item levels under its holder, is what a player sells. Never a profession
# tool (miscellaneous weapons: the mining pick and skinning knife; fishing
# poles) and never miscellaneous armor (shirts, rings, necks, trinkets).
# Armor subclasses 1 to 6: cloth, leather, mail, plate, buckler, shield.
WHITE_QUALITY = 1
OUTGROWN_LEVELS = 10
WEAPON, ARMOR = 2, 4
TOOL_WEAPON_SUBCLASSES = frozenset({14, 20})
WORN_ARMOR_SUBCLASSES = frozenset({1, 2, 3, 4, 5, 6})

# THE BAR FOR A POST, per role: a stack must hold at least this many before it
# is worth thirty copper of postage and a walk. A maintenance member posts any
# gathered yield so field materials reach the guild; a raider still needs a
# real haul. MAX_LETTERS per stand keeps one stop short.
POST_MIN = {MAINTENANCE: 1, SUMMONER: 10, RAIDER: 20}
MAX_LETTERS = 6
POSTAGE_COPPER = 30
# THE WORTH OF A LETTER (#1471): a maintenance member's low bar let it pay
# thirty copper to post a single herb. Each letter it sends carries a full
# stack, or stacks worth POST_VALUE_MULT times the postage at the vendor.
POST_FULL_STACK = 20
POST_VALUE_MULT = 4

# THE BAR FOR A SALE: this many stacks to sell, or this much worth, or bags
# short of room for loot (loot_room_short).
SELL_MIN_STACKS = {MAINTENANCE: 4, SUMMONER: 6, RAIDER: 8}
SELL_MIN_COPPER = 5000
MAX_SALES = 12
# What a raid seat's item plan sells on one trip (#3731). At MAX_SALES a full
# seat left the vendor with 12 free places at best, and one dungeon filled them.
SEAT_TRIP_SALES = 24
# A quarter of the bag slots free or fewer: mod-playerbots stops looting what
# does not stack past 80% full (loot_room_short).
LOOT_ROOM_SHARE = (1, 4)

# HOW OFTEN EACH KIND OF STEP MAY BE ASKED OF ONE MEMBER, in minutes, counted
# from the command log so a restart forgets nothing.
BAG_ACTION = "bag"
# A raid seat's bag loop (#2609): the plan's sale and its bank deposit, each on
# its own clock, shorter than the ordinary sale's two hours because a seat at
# the bag floor leaves loot on the corpse every kill until it is relieved.
SEAT_SELL_ACTION = "seat-sell"
SEAT_BANK_ACTION = "seat-bank"
# A walk to a banker ends this near its spawn. The module's own place radius is
# 20 yards, and a banker answers within about 8 (the interaction distance and
# the two bodies). Not nearer: members stand 6 yards from the bankers behind the
# counters of Ironforge and Orgrimmar, and none was read closer (#3745).
BANKER_NEAR = 6.0
SEAT_DESTROY_ACTION = "seat-destroy"
# Why the plan destroys a stack, said on the step and so in the log (#2607).
SEAT_DESTROY_WHY = (
    "no quest it is on or could take names it, no vendor price, common quality"
)
# A seat is relieved while its free carried slots are under this: the item
# plan's own trigger (itemplan.TRIGGER_FREE), written here because this module
# does not import the plan; tests/test_guild_seat_bags.py holds the two equal.
SEAT_LOOP_FREE = 10
# Free carried slots floor (matches itemplan.BAG_FLOOR) and minimum planned
# sale stacks for a seat to count as due for bag-step reservation (#1813).
SEAT_BAG_FLOOR = 8
SEAT_DUE_MIN_SALES = 3
# FULL BAGS BEFORE THE CLASS QUEST (#3731): a seat under this many free slots
# makes one sale trip ahead of its class quest (seat_sale_before_quest), then
# the quest is first again for this many minutes. Refusals that pass (a flight,
# a fight) are no trip, but hold the quest back for no longer than the last.
SEAT_SALE_FIRST_FREE = 3
SEAT_SALE_FIRST_EVERY = 120
SEAT_SALE_FIRST_REFUSED_FOR = 30
# THE BAG LOOP HAS ITS OWN ALLOWANCE PER GUILD PER PASS (#2611), for the reason
# gear and the rank walks have. It counted against STEPS_PER_GUILD, the 4 steps a
# guild's post, sales, fields and doors share, and members with a class quest are
# planned first. A refused seat writes no row, so nothing cools down and the same
# step is refused again. Read in the bridge log of 2026-12-21 21:27 to 2026-12-22
# 20:37: in the two guilds with raid seats the median pass held 12 and 14.5 seats on
# a bag step and started 2 or 3. Still a bound: a step writes at most MAX_SALES or
# SEAT_BANK_VISIT rows and one walk.
SEAT_BAG_ACTIONS = frozenset({SEAT_SELL_ACTION, SEAT_BANK_ACTION, SEAT_DESTROY_ACTION})
SEAT_BAG_STEPS_PER_GUILD = 6
# A SEAT'S SALE HAS TURNS OF ITS OWN (#3731): sharing the 6 above with deposits
# and destroys left seats with full bags and a planned sale without a turn.
SEAT_SELL_STEPS_PER_GUILD = 20
# Honor-bought raid combat potions (18839 / 18841, #2425): at most 6 buyers per
# guild per pass, on the continent of the faction's honor vendor.
HONOR_POTION_ACTION = "honor-potion"
HONOR_POTION_STEPS_PER_GUILD = 6
# A seat outside the vendor's city makes the walk only for this many potions.
HONOR_POTION_WALK_FOR = 5
# Free slots the buy leaves. Less than SEAT_BAG_FLOOR, which is room for the
# raid's loot: a seat with fewer potions than it needs has a use for the slot.
HONOR_POTION_FREE = 2
# The hearth that starts a potion leave (with_potion_leave): a source of its
# own, so the leave can be read back, and a hearth on every hearth's clock.
POTION_LEAVE_ACTION = "potion-leave"
# Deposits one banker visit carries (bank.VISIT_LIMIT's order of size).
SEAT_BANK_VISIT = 12
# Free slots a member keeps when it takes a gift out of its bank.
GIFT_FETCH_FREE = 2
# Free slots a mustering Molten Core seat keeps when taking its own fire gear
# out of its personal bank (#4750).
MUSTER_FIRE_FREE = 8
LEVEL_TRANSIENT_RETRY_MINUTES = 5
SALE_TRANSIENT_RETRY_MINUTES = 10
COOLDOWN_MINUTES = {
    BAG_ACTION: 20,
    "gear": 60,
    "collect": 60,
    "hearth": 60,
    classquest.MOONGLADE_ACTION: 5,
    "train": 60,
    "tool": 60,
    "post": 60,
    "sell": 120,
    SEAT_SELL_ACTION: 20,
    SEAT_BANK_ACTION: 30,
    SEAT_DESTROY_ACTION: 20,
    HONOR_POTION_ACTION: 30,
    # A walk to a riding trainer (riding_step): a rank is bought once.
    "riding": 180,
    # A walk to a mount vendor, its buy and the use (mount_step).
    mountbuy.ACTION: 180,
    # A walk to a weapon master and its `train-weapon` (weapon_step): learned,
    # the weapon is no longer a need; refused, the trip waits two hours.
    "weapon": 120,
    # Making room for a class quest (class_room_step): the sale cooldown above
    # is overridden for it, and this is its own, long enough for the walk to a
    # vendor and the sales to be written.
    "room": 20,
    "farm": 45,
    "door": 45,
    "craft": 15,
    # A walk to a vendor for a recipe's vendor half (reagent_buy_step).
    "reagent": 60,
    # A walk, a take or a hand-in toward a class quest (classquest.py).
    classquest.ACTION: 10,
    # A walk out of an outgrown zone to a quest hub (guildlevel.py).
    guildlevel.ACTION: guildlevel.COOLDOWN_MINUTES,
    # A Blood Elf's walk to the Orb of Translocation and its click.
    guildlevel.ORB_ACTION: guildlevel.ORB_COOLDOWN_MINUTES,
    # A walk to the inn of the zone a member levels in, and its bind.
    guildlevel.INN_ACTION: guildlevel.INN_COOLDOWN_MINUTES,
    # PvP for upgrades (#589): a queue row waits this long for its battle.
    "pvp": pvpgear.QUEUE_MINUTES,
    # Food and drink bought with its own gold (restsupply.py): bought, the bags
    # show it; refused, the trip waits an hour.
    restsupply.ACTION: 60,
    # Class reagents bought with its own gold (classreagents.py, #2622).
    classreagents.ACTION: classreagents.COOLDOWN_MINUTES,
    # A hunter's walk to a beast and its Tame Beast (hunterpet.py).
    hunterpet.ACTION: hunterpet.COOLDOWN_MINUTES,
    # Evacuating an idle guild member out of Blackrock Mountain (#2571).
    "blackrock-evac": 15,
}

# A TRAINER WALK THAT KEEPS FAILING IS ASKED LESS OFTEN (#766). Measured on the
# dev world, 2026-09-27: a level 1 hunter was sent to a skinning trainer every
# hour for a day and every walk ended `died on the way to the trainer` or `the
# ground toward the trainer does not hold`, and a level 10 member's walk ended
# on the same ground 20 times. Each failed walk in a row (status `error` or
# `unchanged` in the log, newest first, until one that did not fail) doubles
# the wait, up to this cap; a walk that teaches something resets it.
TRAIN_FAILED = frozenset({"error", "unchanged"})
TRAIN_BACKOFF_CAP_MINUTES = 12 * 60

# NO TRADE BEFORE THIS LEVEL (#766). A player picks up a trade after leaving
# the starting area, and a level 1 walked to a capital's trainer dies on the
# way. Herbalism and mining already ask level 5 of their first rank; skinning
# asks none, and this is what keeps a level 1 skinner at home.
TRAIN_MIN_LEVEL = 5

# A member is at its field or its door within these many yards. The field is
# where it gathers, so it is left there while it stays inside; the door is a
# stone it farms around.
# PUTTING ON A CARRIED BAG IS ONE ORDER AND NO WALK (#3731): it takes none of
# the STEPS_PER_GUILD that the guild's walks share. The cap bounds the rows.
WEAR_STEPS_PER_GUILD = 20
FIELD_REACH = 400.0
DOOR_REACH = 500.0
ON_CALL_REACH = 20.0

# A door's meeting stone is the one nearest its entrance within this many
# yards. Measured 2026-09-24: 25 yards at Ragefire Chasm, 846 at Dire Maul.
STONE_YARDS = 900.0

# New steps one guild starts in one pass.
STEPS_PER_GUILD = 4

# The command log's `source` for every row this pass writes.
SOURCE = "guildjobs"


def source_for(action, name) -> str:
    return "%s:%s:%s" % (SOURCE, action, name)


def action_of(source) -> str:
    """The action word of one of this pass's sources, "" for any other row."""
    parts = str(source or "").split(":")
    return parts[1] if len(parts) >= 3 and parts[0] == SOURCE else ""


# WHAT A WORLDSERVER OLDER THAN quadseven/mod-overseer#707 ANSWERS. It routes
# a spawn walk to the roster's job modes, and refuses `any` as a vendor walk.
UNKNOWN_JOB_MODE = "unknown job mode"
MALFORMED_VENDOR_WALK = "malformed walk-to-vendor command"


def unsupported_walk(kind, command, detail) -> str:
    """ "spawn" or "sale" when this answer says the worldserver does not carry
    that walk, "" otherwise."""
    command, detail = str(command or ""), str(detail or "")
    if (
        kind == "job"
        and command.startswith("walk-to-spawn")
        and UNKNOWN_JOB_MODE in detail
    ):
        return "spawn"
    if (
        kind == "buy"
        and command.startswith("walk-to-vendor any")
        and MALFORMED_VENDOR_WALK in detail
    ):
        return "sale"
    return ""


# ---------------------------------------------------------------------------
# THE FACTS.


@dataclass(frozen=True)
class Carried:
    """One stack a member carries (backpack and worn bags, never the bank)."""

    guid: int
    entry: int
    count: int = 1
    item_class: int = 0
    subclass: int = 0
    quality: int = 1
    sell_price: int = 0
    name: str = ""
    item_level: int = 0
    # For the vendor's verdict on a weapon or armor piece (vendorsale.py):
    # item_template.RequiredLevel, InventoryType and AllowableClass (-1 is
    # every class).
    required_level: int = 0
    inventory_type: int = 0
    allowable_class: int = -1
    # item_instance.flags & 1: soulbound, so no guildmate, mail or bank can
    # take it (vendorsale.py judges a bound rare piece as the member's own).
    bound: bool = False
    # A class-12 stack that an open quest still names, or that starts a quest
    # the holder has not been rewarded (bag_pressure.QUEST_NEEDED_SQL). A row
    # that does not say is kept: only an explicit False lets the stack go.
    quest_needed: bool = True
    # What a destroy row must say beside the stack, as bag_pressure.
    # destroy_command writes it: "allow:starter" for a grey quest starter,
    # "allow:bound" with it for a bound piece. '' for every other stack.
    destroy_flags: str = ""

    @property
    def material(self) -> str:
        if self.item_class != TRADE_GOODS:
            return ""
        return MATERIAL_SUBCLASSES.get(int(self.subclass), "")

    @property
    def junk(self) -> bool:
        return self.quality == JUNK_QUALITY and self.sell_price > 0

    def outgrown(self, level) -> bool:
        """A white weapon or armor piece this far under `level` (OUTGROWN_LEVELS)."""
        if self.quality != WHITE_QUALITY or self.sell_price <= 0:
            return False
        if self.item_class == WEAPON:
            fits = int(self.subclass) not in TOOL_WEAPON_SUBCLASSES
        elif self.item_class == ARMOR:
            fits = int(self.subclass) in WORN_ARMOR_SUBCLASSES
        else:
            return False
        return fits and 0 < int(self.item_level) <= int(level) - OUTGROWN_LEVELS

    def sellable(self, level) -> bool:
        """Grey, or outgrown white gear: what goes over the counter."""
        return self.junk or self.outgrown(level)


@dataclass(frozen=True)
class Member:
    """One guild member as the bridge read it."""

    name: str
    guild: str
    role: str
    level: int = 0
    class_id: int = 0
    race: int = 0
    online: bool = False
    in_combat: bool = False
    map_id: int | None = None
    x: float | None = None
    y: float | None = None
    # The snapshot's height, None when no fresh snapshot was read.
    z: float | None = None
    # The snapshot's zone, None when no fresh snapshot was read.
    zone_id: int | None = None
    money: int = 0
    honor: int = 0
    skills: dict = field(default_factory=dict)  # skill -> (value, max)
    # True when `skills` was read from the realm, so an empty one means "no
    # trade" and not "unread" (vendor_judge: a material no trade uses sells).
    skills_read: bool = False
    known: frozenset = frozenset()
    carried: tuple = ()  # Carried
    eligible: bool = False
    # The class quests in the log (quest id -> status 1 or 3) and the quest
    # ids it was rewarded (classquest.py).
    quest_log: dict = field(default_factory=dict)
    quests_done: frozenset = frozenset()
    # Kills and items counted toward each logged quest (quest id -> total).
    quest_progress: dict = field(default_factory=dict)
    # Per-item counts the world credits toward each logged quest
    # (quest id -> itemcount1..6 in slot order, classquest.py), including
    # items sitting in the bank, which the carried read never sees.
    quest_items: dict = field(default_factory=dict)
    # Per-creature credits in quest template slot order (mobcount1..4).
    quest_kills: dict = field(default_factory=dict)
    # The talent tree played ("Protection", "Holy"), "" when unread or a tie.
    tree: str = ""
    # False for a dead member or a ghost; a dead member is walked nowhere.
    alive: bool = True
    # The quest ids this member took lately (a `take quest:` row inside
    # classquest.TAKE_SETTLE_MINUTES). The bags are read from the database, which
    # trails the live game, so the StartItem such a take handed over may not be in
    # them yet; the planner trusts the take for it, and for nothing else
    # (classquest._missing_item_blocker).
    recently_taken: frozenset = frozenset()
    # quest id -> minutes since that take, for the same quests.
    take_minutes: dict = field(default_factory=dict)
    # The crafting trades this member is its guild's guinea pig for
    # (guineapig.py, #2398), set by `plan`: a new craft path staged CORPS
    # reaches only these.
    pig_skills: frozenset = frozenset()
    # Bag slots free in the backpack and the worn bags; None when unread, which
    # keeps no quest waiting on room (class_room_needed).
    free_slots: int | None = None
    # True when the last reading is away from where the pass before it read this
    # member (standstill.walking): its own AI is walking it, and the module
    # refuses a cast then, so no craft step is written (#2401).
    moving: bool = False
    # True when it moves at a flight's speed right before the plan
    # (standstill.flying): the module refuses it every walk and crossing (#3731).
    flying: bool = False
    # Maps the module has refused to cross this member to for good, with its
    # reason (class_walls): classquest then names a MAP blocker, not a CROSS.
    no_crossing: dict = field(default_factory=dict)
    # Units of food and of drink in its bags (restsupply.py), None when unread,
    # which buys nothing.
    food: int | None = None
    drink: int | None = None
    # Where its hearthstone is bound (character_homebind), None when unread.
    # `home_zone` is the row's zoneId, which the core writes as the inn's AREA
    # id (Brackenwall Village is 496, not Dustwallow Marsh's 15) once a member
    # binds at an inn; guildlevel.home_zone_of reads the zone from the position.
    home_map: int | None = None
    home_zone: int | None = None
    home_x: float | None = None
    home_y: float | None = None
    # Every quest id it was rewarded (character_queststatus_rewarded), None when
    # unread: the level step then judges a zone by its band alone
    # (guildlevel.open_quests).
    rewarded: frozenset | None = None
    # The taxi nodes it knows (flightlearn.known_nodes), None when unread.
    taxi_nodes: frozenset | None = None
    # Every slot of the backpack and the worn bags, None when unread
    # (`loot_room_short`).
    bag_slots: int | None = None
    # The worn gear (gear.CharacterState), None when unread: a weapon or armor
    # piece short of outgrown is then never sold (vendorsale.py).
    worn: object = None
    # The entries the guild's bank forecast keeps, None when the forecast is
    # unread: no trade good, gem or recipe is then sold (vendorsale.py).
    reserved: frozenset | None = None
    # The member's purchase order (purse.Order), None when unread: gear and
    # food then spend as they did before it existed.
    purse: object = None
    # The low rung this member is sent back to farm (lowrung.Feed), None when
    # its guild is short of none it can work.
    feed: object = None
    # Herb entries the guild's family alchemist is currently starved for
    # (lowrung.starved_herbs, #2410 Slice 3a).
    starved_herbs: frozenset = frozenset()
    # True when this member is seated on an active raid order (#2410 Slice 3a).
    raid_called: bool = False
    # Why its level step rides no boat this pass: its class quest has a move to
    # make (with_class_ashore, #4431). "" for a member free to cross.
    class_ashore: str = ""
    # The zones no hearthstone of its may stay bound in, beside those its loops
    # leave avoided: the zones shut to it, and its own inn's when that one keeps
    # killing it (with_stone_shut, #3844).
    stone_shut: frozenset = frozenset()
    # Somebody else leads the group it is in (the snapshot's group leader is
    # not its own guid): it stands where its leader stands, so its standing
    # still says nothing of it (stood_still_step).
    follows: bool = False
    # In a group at all, leading it or following (the snapshot's group leader
    # is any guid but its own): a grouped member is not alone against a
    # roaming elite (levelroute.lone_roamer's full group), so the unassigned
    # seat's roamer walk-out and its hold pass it by (#3500).
    grouped: bool = False
    # The guild vault spawn a banker stays beside (a Spot), set by bankerloop.
    vault: object = None
    # A raid seat's bag loop (#2609): what the item plan says to sell and to
    # bank from the stacks it carries, read by seatbags (the guild job read
    # holds only what a vendor buys, so the plan reads the whole bags), and the
    # banker nearest it. Empty for any member that is not a seat short of room.
    plan_sales: tuple = ()  # Carried
    # Guids of the pieces a set swap (setswap.py, #540) took off and left in the
    # bags to be put back or banked after the run: no sale rule lets them go.
    swapped_out: frozenset = frozenset()
    plan_bank: tuple = ()  # Carried
    # Guids the item plan's first choice does not keep (seatbags.lets_go, #1592).
    # Empty while the plan is unread, so no bound piece is offered on a guess.
    plan_lets_go: frozenset = frozenset()
    banker: object = None  # a Spot
    # Item guids in its own bank that a raid seat is to get (firegift.py, #4768).
    banked_gifts: tuple = ()
    # Item guids of starved herbs in this member's personal bank (#2410 Slice 3b);
    # taken out at a banker only when already in a capital so Slice 3a posts them.
    banked_herbs: tuple = ()
    # Item guids of its own class tools (disposition.CLASS_TOOLS) in its bank.
    banked_tools: tuple = ()
    # Item guids in its own bank that a mustering Molten Core seat takes out
    # for its own fire resistance set when a banker is on its way (#4750).
    muster_fire_banked: tuple = ()
    # What the item plan routes to the auction house (auction.Sale) and the
    # auctioneer the seat walks to for it (a Spot), set by seatbags (#2611).
    plan_auctions: tuple = ()
    auctioneer: object = None
    # Quest-class stacks the plan destroys as certainly useless (#2607).
    plan_destroy: tuple = ()  # Carried
    # Untaken quests a quest item it carries names, takable by it
    # (questuntaken.Untaken, set by seatquests, #2648).
    untaken: tuple = ()
    # The raid seat's Molten Core attunement at Lothos Riftwaker (Attune, set
    # by with_attunement from attunestep.seat_moves, #4091), None for nothing.
    attune: object = None
    # The continent an approved raid seat at the level cap keeps to until its
    # guild has cleared the raid (with_attunement), None for any other member.
    raid_map: int | None = None
    # Its turn to hearth to its honor vendor's continent (with_potion_leave).
    potion_leave: bool = False
    # Its walk to learn Thorium Point (FlightpointWalk, #765), None for nothing.
    flightpoint: object = None
    # Class reagent item entries used by known spells (classreagents.py, #2622),
    # kept out of vendor sales alongside SOUL_SHARD.
    reagent_entries: frozenset = frozenset()
    # The bridge read this family in individual mode between runs.
    individual_class_walk: bool = False
    # The family's open class window (classwindow.Window, #4431), or None.
    class_window: object = None
    # The running module takes a leave on a crossing row (classwindow, #4431).
    crossing_leave: bool = False
    # Its newest cast or hearth ended with the character where it was (#4431).
    cast_failed: bool = False
    # A family head on its class quest trip (headtrip.py): it makes the class step
    # of any raid seat, not only the one between two runs.
    class_trip: bool = False
    # Quest in the log -> personal bank stacks missing from the bags (#4400, #1447).
    quest_withdrawals: dict = field(default_factory=dict)
    quest_banker: classquest.Spawn | None = None
    # Friendly vendor Spots on the member's map, attached when a recent
    # `walk-to-vendor any` was refused for crossing the other side's ground (#4314).
    vendors: tuple = ()
    # Active aura spell ids read from character_aura (e.g. 23179 Taint of Shadow).
    auras: frozenset = frozenset()

    def skill(self, skill_id) -> tuple:
        value, cap = self.skills.get(int(skill_id), (0, 0))
        return int(value or 0), int(cap or 0)

    def holds(self, skill_id) -> bool:
        return self.skill(skill_id)[1] > 0

    def carries(self, entry) -> bool:
        return any(int(c.entry) == int(entry) for c in self.carried)

    def count(self, entry) -> int:
        return sum(int(c.count) for c in self.carried if int(c.entry) == int(entry))

    @property
    def primaries(self) -> tuple:
        return tuple(
            sorted(s for s in self.skills if s in PRIMARY_SKILLS and self.holds(s))
        )


@dataclass(frozen=True)
class Spot:
    """A place a member is sent to: a spawn row of the world, by id."""

    kind: str  # "gameobject" or "creature"
    spawn: int
    map_id: int
    x: float
    y: float
    name: str = ""
    why: str = ""
    # The walk ends this near the spawn (`near:`), 0 for the module's place
    # radius: scripted ground (classquest.SCRIPTED_NEAR).
    near: int = 0
    # The creature's FactionTemplate EnemyGroup (situation.deals_with), None
    # when the reader did not read it.
    enemy_group: int | None = None

    @property
    def command(self) -> str:
        word = " near:%d" % int(self.near) if self.near else ""
        return "walk-to-spawn %s:%d%s" % (self.kind, int(self.spawn), word)


@dataclass(frozen=True)
class Door:
    """A dungeon door a warlock serves, and its meeting stone."""

    keyword: str
    place: str
    floor: int
    ceiling: int
    stone: Spot | None = None
    on_call: bool = False


@dataclass(frozen=True)
class Recent:
    """One of this pass's recent rows: who, which action, how long ago."""

    name: str
    action: str
    age_minutes: int
    status: str = ""
    skill_id: int | None = None
    # Whether the row is the step's walk (its source ends "-walk").
    walk: bool = False
    # The quest id an `abandon quest:` row dropped, 0 for any other row.
    abandoned: int = 0
    # The quest id a `take quest:` row took, 0 for any other row.
    taken: int = 0
    # For a `take quest:<id>` refused with "already in the quest log", the live
    # quest status DoQuest reported (1=complete, 3=incomplete, 5=failed).
    live_quest_status: int = 0
    # Why the module refused the row, "" when it did not, and whether it said
    # the refusal would pass (the realm's far walk walls, a dead character).
    refusal: str = ""
    # Raw refusal text from the JSON result, for unrecognized "no trainer"
    # refusals that don't exactly match NO_TRAINER_ON_MAP_REFUSAL.
    raw_refusal: str = ""
    retryable: bool = False
    # The module's reason for ANY ending ("stopped getting nearer the spawn",
    # "died on the way to the spawn"), "" when the row gave none, and the spawn
    # id a `walk-to-spawn creature:` row named or a failed `walk-to-vendor any`
    # chose (0 for any other row).
    reason: str = ""
    spawn: int = 0
    # The overseer_command id (0 when not read), and for a `hunt-spawn` row the
    # creature entry it hunted, the kills it made and the items it looted.
    row_id: int = 0
    entry: int = 0
    kills: int = 0
    loot: int = 0
    # For a `cross-to-map map:<id>` or `ride-to-stop map:<id> ...` row, the map
    # id it asked for (0 otherwise).
    dest: int = 0
    # The map id the member was on when this trainer walk was attempted (0 when
    # not a trainer walk or not read). Used to detect "no trainer on this map"
    # refusals that persist while the member stays on the same map.
    map_id: int = 0
    # Original command text, needed to distinguish an accepted battleground
    # queue from other PvP work.
    command: str = ""
    result: str = ""
    # Map, start and destination of a completed far spawn walk, if reported.
    walk_route: tuple[int, tuple, tuple] | None = None
    end_age: int | None = None


@dataclass(frozen=True)
class JobsPlan:
    steps: tuple = ()
    lines: dict = field(default_factory=dict)  # name -> what it does now
    trades: dict = field(default_factory=dict)  # name -> (skill, skill)
    doors: dict = field(default_factory=dict)  # name -> Door
    notes: tuple = ()
    # One line per member that did not walk for gear this pass, and why.
    gear_holds: tuple = ()
    # (seat, source, retrygate.Hold) per bag step the retry gate holds
    # (seat_bag_holds); the bridge logs each once.
    bag_holds: tuple = ()
    # One line per guild that names the seats whose bag step got no turn this
    # pass (_bag_waits). Its own field for the same reason as loop_lines.
    bag_waits: tuple = ()
    # The sale trips of mustering raid seats (muster_sale_steps). Its own field:
    # `steps` leaves out every seat a raid has called.
    muster_sales: tuple = ()
    # name -> plain reason an owed class quest was not offered this pass.
    class_holds: dict = field(default_factory=dict)
    # name -> why the step chosen for it was refused this pass. A member given
    # another step in its place is here too.
    refused: dict = field(default_factory=dict)
    # guild -> {"focus", "members", "craft", "farm", "gathering"} (GUILD_FOCUS)
    focus: dict = field(default_factory=dict)
    # classquest.Help: class quests a guildmate could help with (classask.py).
    helps: tuple = ()
    # name -> classquest.Owed for every member held out of the dungeon
    # formations for a class quest it owes, and the members released from that
    # hold after classquest.OWED_HOURS with no progress.
    owed: dict = field(default_factory=dict)
    released: dict = field(default_factory=dict)
    # One line per member whose class step yields to levelling this pass
    # (class_yield), logged uncapped by the bridge.
    yields: tuple = ()
    # One line per member given the rung below a class step this pass held
    # (below_class_instead), naming that class step; logged uncapped.
    class_instead: tuple = ()
    # (key, line) per class quest a member does not ask guild chat for, as it
    # yields to levelling (class_asking); the bridge logs a line when its key
    # changes.
    ask_yields: tuple = ()
    # One line per member listed in a death loop that got no escape step this
    # pass, and why (#2152). Its own field: plan.notes is logged five lines a
    # pass, which hid every one of these.
    loop_lines: tuple = ()
    # One line per online member standing in the starting lands of map 530,
    # past where it stands, that got no level step this pass, and why (#2400).
    # Its own field for the same reason as loop_lines.
    isle_lines: tuple = ()
    # One line per member whose crossing waits for one of the realm's crossings
    # to end (#4454). Its own field for the same reason as loop_lines.
    boat_waits: tuple = ()
    # The crossings that missed this pass's last free slot, in their order, for
    # members the pass gave nothing else: asked in turn when the member given
    # the slot is turned down at once (bridge._run_boat_step).
    boat_standby: tuple = ()
    # The crossings that hand in a finished class quest, given a slot or not, in
    # the order the slots go to them (boatqueue.Waiting): the bridge offers each
    # crossing that comes free to them first (#4400).
    boat_queue: tuple = ()
    # Every other crossing of the pass, in the same order, for a crossing left
    # over between two passes (boatqueue.OTHER, #4431). Kept apart, so that no
    # reader of boat_queue takes one for a finished quest.
    boat_others: tuple = ()
    # guild -> {skill: name} of each trade's guinea pig (guineapig.pick).
    pigs: dict = field(default_factory=dict)
    # name -> the (skill, skill) each approved raid seat should hold
    # (guildtrades.py), whether or not it holds them yet.
    assigned: dict = field(default_factory=dict)


# The refusal of a member another pass has on a walk; the bridge says which.
ON_ANOTHER_WALK = "is already on another guild walk"


def held_reason(plan, name) -> str:
    """Why `name` got no step this pass: its class quest's hold or its plan line,
    then what refused the step that line names. plan.notes says the refusal too,
    but only its first few notes are logged."""
    said = (
        plan.class_holds.get(name)
        or plan.lines.get(name)
        or "no eligible guild job in this planner pass"
    )
    refusal = plan.refused.get(name)
    if not refusal or _class_hold_reason(name, refusal) in said:
        return said
    return "%s; not started: %s" % (said, refusal)


def _yards(ax, ay, bx, by) -> float:
    return math.hypot(float(ax) - float(bx), float(ay) - float(by))


def _near(member: Member, spot: Spot, reach: float) -> bool:
    if member.map_id is None or member.x is None or member.y is None:
        return False
    if int(member.map_id) != int(spot.map_id):
        return False
    return _yards(member.x, member.y, spot.x, spot.y) <= reach


def _cap_word(cap) -> str:
    return guildroute.errand_cap_word(cap)


def _cooling(member: Member, action: str, recent) -> bool:
    minutes = COOLDOWN_MINUTES.get(action, 60)
    if action == "train":
        minutes = train_cooldown(member.name, recent)
    elif action == "gear" and not last_gear_failed(member.name, recent):
        minutes = GEAR_SUCCESS_COOLDOWN_MINUTES
    elif action == restsupply.ACTION and supply_walk_passed(member.name, recent):
        minutes = min(minutes, LEVEL_TRANSIENT_RETRY_MINUTES)
    elif action in SALE_FALLBACK_ACTIONS and _walk_passed(
        member.name, recent, action, PASSING_SALE_REASONS
    ):
        minutes = min(minutes, SALE_TRANSIENT_RETRY_MINUTES)
    elif action == classreagents.ACTION and reagent_walk_passed(member.name, recent):
        minutes = min(minutes, LEVEL_TRANSIENT_RETRY_MINUTES)
    room_back = _room_refusals_end_wait(member, action, recent)
    return any(
        r.name == member.name
        and r.action == action
        and int(r.age_minutes) < _step_row_wait(r, minutes)
        and not (room_back and _buy_room_refusal(r))
        for r in recent or ()
    )


# THE TRAINER GATE'S PASSING WALLS (#1116), the module's own literals
# (MailWalkRefusal and ErrandWalkRefusal in mod-overseer's
# overseer_decisions.h) for a member that was busy when the row was served: in
# a fight, on a flight, logging out, out of the world, inside an instance or
# battleground, already walking, or held by another verb, and the mid-walk
# endings of a fight, a flight and leaving the world (#1389). Matched exactly. The
# module calls many more trainer refusals retryable (a trainer beyond the cap,
# ground that does not hold, Outland, a grouped follower, a dead character, the
# far walk budget); those say the same walk will be refused again for a while,
# and they keep the doubling backoff below.
PASSING_TRAIN_REASONS = frozenset(
    {
        "character is in combat",
        "entered combat on the way to the trainer",
        "character is on a flight path",
        "character is logging out",
        "character is not in the world",
        "character is inside an instance or battleground",
        "took a flight on the way to the trainer",
        "left the world on the way to the trainer",
        "a walk is already under way for this character",
        "character is held by another verb",
        # The realm's far-walk budget is full this moment: the road and the
        # trainer were never judged (classquest.REALM_FULL_REASON).
        classquest.REALM_FULL_REASON,
    }
)


def passing_train_row(r) -> bool:
    """Whether a failed trainer row ended for a reason the next moment changes
    (#1116): one of PASSING_TRAIN_REASONS, read exactly from the module's
    `reason`. Such a row learned nothing about the trainer or the road, so it
    does not double the wait (train_cooldown); it still waits the base
    COOLDOWN_MINUTES["train"] (_step_row_wait), so the same walk is not asked
    every pass. Counting a fight as a failed walk once sat a member at a tier
    cap out up to twelve hours behind a fight it had already won."""
    if r.status not in TRAIN_FAILED:
        return False
    return (r.refusal or r.reason) in PASSING_TRAIN_REASONS


def supply_walk_passed(name, recent) -> bool:
    """Whether this member's newest food trip (restsupply.ACTION) ended at
    its walk for a passing reason (PASSING_TRAIN_REASONS: held, fighting,
    flying) and nothing of it was served (test_supply_passing_refusal).

    Its sell and buy rows then fail "vendor not in range" because the walk
    never arrived, so the whole trip waits LEVEL_TRANSIENT_RETRY_MINUTES, not
    the hour: a member that just revived is held still for its Resurrection
    Sickness, and an hour's wait left it hungry, dying again."""
    return _walk_passed(name, recent, restsupply.ACTION, PASSING_TRAIN_REASONS)


# THE SALE WALK'S PASSING WALLS (#1592): the trainer's, plus the mid-walk
# endings of a fight, a flight and leaving the world as a vendor walk words
# them. A death on the road, a stall or the other side's ground say the same
# walk would end the same way, and keep the full sale cooldown.
PASSING_SALE_REASONS = PASSING_TRAIN_REASONS | frozenset(
    {
        "entered combat on the way to the vendor",
        "took a flight on the way to the vendor",
        "left the world on the way to the vendor",
    }
)


def sale_walk_passed(name, recent) -> bool:
    """Whether this member's newest sale walk (the `sell-walk` source, read as
    a `sell` walk row) ended for a passing reason (PASSING_SALE_REASONS) and
    no sale of it was served (test_sell_passing_refusal, #1592).

    The sale then waits LEVEL_TRANSIENT_RETRY_MINUTES, not COOLDOWN_MINUTES
    ["sell"]: about a third of the member sale walks in the 30 hours to
    2026-11-07 17:42Z were refused this way, most of them held by the
    Resurrection Sickness hold of a member that had just revived, and each
    left a member with full bags waiting two hours while its loot stayed on
    the corpse. The guild jobs walk wall (job_walk_backoff) still keeps a
    held member waiting until the hold has lapsed."""
    return _walk_passed(name, recent, "sell", PASSING_SALE_REASONS)


def reagent_walk_passed(name, recent) -> bool:
    """Whether this member's newest class reagent walk ended for a passing
    vendor-walk reason (PASSING_SALE_REASONS) and nothing of it was served
    (test_class_reagent_passing_refusal, #2622).

    The trip then waits LEVEL_TRANSIENT_RETRY_MINUTES, not the hour: the live
    rows read on 2026-12-03 had paladin and shaman walks refused while the
    character was on a flight path, which says nothing about the vendor or
    the road. A route through the other side's ground is not a passing
    reason and keeps the full cooldown.
    """
    return _walk_passed(name, recent, classreagents.ACTION, PASSING_SALE_REASONS)


def _walk_passed(name, recent, action, reasons) -> bool:
    """Whether the newest walk row of `action` for `name` failed for one of
    `reasons` and none of that step's rows was served."""
    rows = [r for r in recent or () if r.name == name and r.action == action]
    walks = [r for r in rows if _is_walk_row(r)]
    if not walks:
        return False
    newest = min(walks, key=lambda r: int(r.age_minutes))
    if newest.status != "error" or (newest.refusal or newest.reason) not in reasons:
        return False
    return not any(
        r.status != "error" and int(r.age_minutes) <= int(newest.age_minutes) + 1
        for r in rows
    )


# A HEARTH THAT A FIGHT OR A STEP STOPPED LEARNED NOTHING (#2152). The module's
# answers to a hearth the next moment changes, matched exactly as it words
# them. Read on the dev realm on 2026-11-17: of 55 hearth rows from 12:00, 19
# came back with one of these, and each started the same hour of cooldown as a
# hearth that landed, so the next pass named the member "hearth cooling" and
# sent it nowhere while it kept dying in the loop's zone.
#
# THE ANSWER THAT SAYS THE MEMBER WAS DEAD JOINS THEM (#3844). A member dies
# in the seconds between the read that planned the escape and the module's
# serve, and the row comes back "character is dead" — the module's own table
# words that answer Later: what has to change for the same row to succeed is a
# corpse run, which ends on its own. The stone spent nothing, so the refused
# row holds the short retry instead of the hour, and the ask that lands is the
# first one after the member is alive. The death loop's escape bounds those
# asks (death_loop_hearth, DEAD_HEARTH_RETRIES), so a member the reads keep
# catching dead is not asked at every pass for the rest of the hour.
DEAD_HEARTH_REFUSAL = "character is dead"
PASSING_HEARTH_REASONS = frozenset(
    {
        "character is in combat",
        "character is moving",
        "character is already casting",
        "the cast never started and the character never left",
        DEAD_HEARTH_REFUSAL,
    }
)


def passing_hearth_row(r) -> bool:
    """Whether a hearth row ended for a reason the next moment changes."""
    return (
        r.action == "hearth"
        and r.status in TRAIN_FAILED
        and (r.refusal or r.reason) in PASSING_HEARTH_REASONS
    )


def dead_hearth_row(r) -> bool:
    """Whether a hearth row ended because the member was dead when the module
    served it (DEAD_HEARTH_REFUSAL): the stone spent nothing, so the row holds
    no hour of cooldown (death_loop_hearth bounds the asks it earns)."""
    return (
        r.action == "hearth"
        and r.status in TRAIN_FAILED
        and (r.refusal or r.reason) == DEAD_HEARTH_REFUSAL
    )


# The module's refusal when the realm runs as many crossings as it allows.
FULL_REALM = frozenset({classquest.CROSS_AT_ONCE_PREFIX + " (Overseer.Cross.AtOnce)"})

# The module's refusal when the realm runs as many far walks as it allows
# (classquest.REALM_FULL_REASON). A far walk the realm refuses waits out the
# wall in its own step (Bridge._wait_far_turn) and on the planner's clock
# (job_walk_backoff) between passes, so the gate must not read five of them
# as a step to give up on for hours (#4431) — the crossings' own full-realm
# refusal is left out of the gate the same way (FULL_REALM, #4400).
WALK_WALL_PASSING = frozenset({classquest.REALM_FULL_REASON})


# Refusals of Teleport: Moonglade (18960) that end by themselves: animal form
# before mod-overseer#2031 rolls, combat, moving, casting, or flight (#4431).
PASSING_MOONGLADE_REASONS = frozenset(
    {
        "the cast did not start: the core answered SPELL_FAILED_NOT_SHAPESHIFT",
        "the cast did not start: the core answered NOT_SHAPESHIFT",
        "character is in combat",
        "character is moving",
        "character is already casting",
        "character is on a flight path",
        "the character is in flight",
    }
)


# A level walk refused because the member was busy or dead judged neither the road nor
# the hub: the planner asks again on the short clock (_step_row_wait), and the
# shared retry gate does not count it (retry_passing, #3844).
PASSING_LEVEL_REASONS = PASSING_TRAIN_REASONS | {DEAD_HEARTH_REFUSAL}


def retry_passing(source) -> frozenset:
    """The refusals the shared retry gate (retrygate.hold) leaves out for a
    step whose first row is `source`: this pass's hearth asks again on the
    short clock after a fight, a move or a cast in flight stopped it
    (PASSING_HEARTH_REASONS), so the gate must not give it up for hours
    (#2138). Empty for every other source."""
    if action_of(source) in ("hearth", POTION_LEAVE_ACTION):
        return PASSING_HEARTH_REASONS
    if action_of(source) == guildlevel.ACTION:
        return PASSING_LEVEL_REASONS
    if action_of(source) == classquest.MOONGLADE_ACTION:
        return PASSING_MOONGLADE_REASONS
    if action_of(source) in CROSS_ACTIONS:
        # A full realm (#4400), an in-flight character, or an arrival
        # ("the character is already on that map") (#4431) is no failure of
        # the member's crossing; the step clears and moves on.
        return FULL_REALM | frozenset(
            {
                guildroute.CROSS_IN_FLIGHT_REASON,
                guildroute.CROSS_ALREADY_THERE_REASON,
            }
        )
    if action_of(source) in (
        classquest.ACTION + "-walk",
        pvpgear.ACTION + "-walk",
        HONOR_POTION_ACTION + "-walk",
    ):
        # A class-quest walk refused in flight waits for landing inside the
        # step (#4431), so in-flight refusals do not trip the retry gate. A walk
        # to an honor vendor waits the same way (#2425).
        return frozenset({guildroute.WALK_IN_FLIGHT_REASON})
    if action_of(source) == classquest.ACTION:
        # A duplicate take refused "already in the quest log" feeds its live
        # status into the quest log (with_recent_takes), so the follow-up
        # HUNT/USE, TURN_IN, or ABANDON step must not be held by the gate (#4431).
        return frozenset({questledger.ALREADY_IN_LOG})
    if action_of(source) == hunterpet.ACTION + "-walk":
        # A tame walk refused for the hunter's own state asks again on the
        # short clock (_step_row_wait), so the gate must not give it up (#3499).
        return hunterpet.PASSING_WALK_REASONS
    if action_of(source) in SALE_WALK_ACTIONS:
        # A sale walk refused for combat, flight, realm-full cap, or a brief
        # hold asks again on the short clock (_cooling), so the retry gate must
        # not back it off for hours (#1813).
        return PASSING_SALE_REASONS
    return frozenset()


VENDOR_OTHER_SIDE_REFUSAL = (
    "the way to the nearest vendor crosses the other side's ground"
)
# A `walk-to-vendor any` that ended short of the vendor it chose: a cliff or a
# floor between them. The next one from there chose the same vendor and got to
# it 9 times in 96, so the next walk names another (#3731).
VENDOR_STALL_REASON = "stopped getting nearer the vendor"
VENDOR_SPAWN_REFUSALS = classquest.SPAWN_REFUSALS | frozenset(
    {"died on the way to the vendor"}
)
VENDOR_TARGET_REFUSALS = VENDOR_SPAWN_REFUSALS | frozenset({VENDOR_OTHER_SIDE_REFUSAL})
SALE_FALLBACK_ACTIONS = frozenset({"sell", SEAT_SELL_ACTION, "room"})
SALE_WALK_ACTIONS = frozenset({"sell-walk", SEAT_SELL_ACTION + "-walk", "room-walk"})

# The walk to a banker is here since #2611: the way to one banker crossed the
# other side's ground, and the gate kept the seat from every banker for six
# hours. Read on 2026-12-22: refused at 09:41, stopped at 10:48 on the way to
# another banker, with 293 minutes left. Sale walks join it (#4314) so a
# fallback walk to a named own-side vendor spawn is not held by the refused
# `walk-to-vendor any`.
#
# A quester's walks too (#2002): a hand-in to a creature of a world event that
# was not running held the quester from every quest for six hours, again and
# again. Its planner leaves the refused spawn itself (questers.left_spawns).
# questers.WALK_ACTION, named here because questers imports this module.
QUESTER_WALK_ACTION = "quester-walk"
TARGETED_ACTIONS = frozenset(
    {
        classquest.ACTION,
        classquest.ACTION + "-walk",
        QUESTER_WALK_ACTION,
        SEAT_BANK_ACTION + "-walk",
        guildlevel.ACTION,
    }
    | SALE_WALK_ACTIONS
)


def retry_targeted(source) -> frozenset:
    """The refusals that are about the step's target, not the member, for a
    step whose first row is `source`: the shared retry gate (retrygate.hold)
    keeps each of them with the command that drew it (#4431). A class quest's
    hunt and walk rows: the spawn refusals (classquest.SPAWN_REFUSALS) the
    planner itself moves to another pack on (refused_marks), so the moved
    hunt is asked at once. A raid seat's walk to a banker: the same words, so
    another banker is asked at once. A level walk's too: the way out of a death
    loop then goes to another hub (death_loop_onward). Sale walks include the
    other-side vendor refusal (#4314) and the walk that stopped short of its
    vendor (#3731), so a fallback walk to a named own-side vendor spawn is
    asked at once. Empty for every other source, which the gate
    keys on the source alone."""
    action = action_of(source)
    if action in SALE_WALK_ACTIONS:
        return VENDOR_TARGET_REFUSALS | {VENDOR_STALL_REASON}
    if action in TARGETED_ACTIONS:
        return classquest.SPAWN_REFUSALS
    return frozenset()


ISLE_CLICK = "%s %d" % (classquest.USE_OBJECT, classquest.ISLE_ORB_ENTRY)


def _about_the_place(status, reason) -> bool:
    """Whether a row was refused for the road from where the member stood
    (#4314). The spawn walks' sentence is not one: there the target itself lies
    behind the other side's ground, and from a new place such a walk is refused
    again nearly every time."""
    return status in retrygate.FAILED and reason == VENDOR_OTHER_SIDE_REFUSAL


def names_a_place(rows) -> bool:
    """Whether any command log row was refused for the place it was asked from,
    so the retry gate needs to know where the member stands."""
    return any(
        _about_the_place(r.get("status"), retrygate.tried(r).reason) for r in rows or ()
    )


def still_there(rows, place) -> list:
    """The command log rows without the refusals of a place the member, now at
    `place` (map, x, y), has left. Asked by the bridge and by the plan before
    `retry_hold`. A place not known, on either side, leaves the row in."""
    return [
        r
        for r in rows or ()
        if not (
            _about_the_place(r.get("status"), retrygate.tried(r).reason)
            and retrygate.left_place(r.get("result"), place)
        )
    ]


def _place_of(member):
    """(map, x, y) of a member, None when its position was not read."""
    spot = tuple(getattr(member, part, None) for part in ("map_id", "x", "y"))
    if None in spot:
        return None
    return int(spot[0]), float(spot[1]), float(spot[2])


# Two busy refusals of a crossing this close are asks of one step: the step asks
# again after bridge.IN_FLIGHT_WAIT_SECONDS, a new step not before
# classquest.CROSS_RETRY_MINUTES. Rows carry whole minutes.
BUSY_ASK_MINUTES = 2


def _one_busy_ask_a_step(rows) -> list:
    """`rows` with the busy refusals of one crossing step as one, its newest. A head
    on its trip asks up to ten times in a step (bridge._class_cross_row), and the
    gate, which gives up after five, would shut the crossing for hours."""
    out, newer = [], None
    for age, row in sorted(
        ((retrygate.tried(r).age_minutes, r) for r in rows), key=lambda pair: pair[0]
    ):
        busy = retrygate.tried(row).reason in guildroute.CROSS_BUSY_REASONS
        if not (busy and newer is not None and age - newer <= BUSY_ASK_MINUTES):
            out.append(row)
        newer = age if busy else None
    return out


def retry_hold(source, command, rows):
    """The shared retry gate's hold on a step whose first row is `source` and
    `command`, or None. The one rule for the bridge, which asks it before it
    writes the step (_retry_held), and for the plan (bridge_hold)."""
    # An unchanged orb can still have moved the member. The crossing
    # cooldown spaces clicks even if the member stayed behind.
    if action_of(source) == classquest.CROSS_ACTION:
        rows = [
            r
            for r in rows
            if not (r.get("command") == ISLE_CLICK and r.get("status") == "unchanged")
        ]
        rows = _one_busy_ask_a_step(rows)
    return retrygate.hold(
        rows,
        passing=retry_passing(source),
        command=command,
        targeted=retry_targeted(source),
        walk_passing=WALK_WALL_PASSING,
    )


def _refused_for_room(r) -> bool:
    """Whether the module refused this row for bag room."""
    said = "%s %s %s" % (r.result, r.reason, r.refusal)
    return any(w in said for w in corpstickets.BAG_REASONS)


def _buy_room_refusal(r) -> bool:
    """Whether this is a supply or gear buy refused for bag room (#4615, #4638)."""
    return (
        r.action in ("gear", restsupply.ACTION) and not r.walk and _refused_for_room(r)
    )


ROOM_REFUSALS_BEFORE_ORDINARY = 3


def _room_refusals_end_wait(member, action, recent) -> bool:
    """Whether gear or supply room refusals stop holding the walk (#4615, #4638).

    They stop holding only when a free slot is read and
    LEVEL_TRANSIENT_RETRY_MINUTES have passed since the newest room refusal.
    After three room refusals with a slot read as free, the ordinary cooldown
    of the action applies again.
    """
    if action not in ("gear", restsupply.ACTION):
        return False
    if member.free_slots is None or int(member.free_slots) < 1:
        return False
    rows = [
        r
        for r in recent or ()
        if r.name == member.name and r.action == action and _buy_room_refusal(r)
    ]
    if not rows or len(rows) >= ROOM_REFUSALS_BEFORE_ORDINARY:
        return False
    return min(int(r.age_minutes) for r in rows) >= LEVEL_TRANSIENT_RETRY_MINUTES


def _step_row_wait(r, minutes: int, passing_wait: int | None = None) -> int:
    """Keep long waits for completed walks and persistent failures.

    A temporary level-walk refusal learned nothing about the destination;
    retry after a short wait once the member becomes available again. So does
    a hearth that a fight, a move or a cast in flight stopped. A member dead when
    its row was served is one of them: it is the member in a death loop, and a
    two hour wait kept it on the ground that kills it (#3844).
    """
    if passing_hearth_row(r) or hunterpet.passing_walk(r):
        return min(minutes, LEVEL_TRANSIENT_RETRY_MINUTES)
    if (
        r.action == guildlevel.ACTION
        and r.status == "error"
        and r.retryable
        and (r.refusal or r.reason) in PASSING_LEVEL_REASONS
    ):
        return min(minutes, LEVEL_TRANSIENT_RETRY_MINUTES)
    if r.action == "collect" and not r.walk and _refused_for_room(r):
        # Bags do not empty by themselves: a collect the module refused for
        # bag room waits as long as a corps collect does (#2633).
        return max(minutes, guildcorps.FULL_BAGS_COLLECT_MINUTES)
    if r.action == "train" and passing_train_row(r):
        # A profession errand asks again on the next pass (passing_wait); any
        # other trainer walk waits the base hour.
        base = COOLDOWN_MINUTES["train"] if passing_wait is None else passing_wait
        return min(minutes, base)
    return minutes


def train_cooldown(name: str, recent, skill_id: int | None = None) -> int:
    """Minutes to wait after failed trainer rows for this skill.

    Rows without a skill id predate skill-scoped cooldowns and remain
    character-wide so older facts and callers preserve their prior behavior.
    A passing row (passing_train_row) neither doubles the wait nor ends the
    run of failures it sits in.
    """
    rows = sorted(
        (
            r
            for r in recent or ()
            if r.name == name
            and r.action == "train"
            and not passing_train_row(r)
            and (skill_id is None or r.skill_id is None or r.skill_id == skill_id)
        ),
        key=lambda r: int(r.age_minutes),
    )
    failed = 0
    for r in rows:
        if r.status not in TRAIN_FAILED:
            break
        failed += 1
    base = COOLDOWN_MINUTES["train"]
    return min(base * 2**failed, max(base, TRAIN_BACKOFF_CAP_MINUTES))


def _training_cooling(
    name: str, skill_id: int, recent, passing_wait: int | None = None
) -> bool:
    rows = tuple(
        r
        for r in recent or ()
        if r.name == name
        and r.action == "train"
        and (r.skill_id is None or r.skill_id == skill_id)
    )
    minutes = train_cooldown(name, rows, skill_id)
    return any(
        int(r.age_minutes) < _step_row_wait(r, minutes, passing_wait) for r in rows
    )


# ---------------------------------------------------------------------------
# A SKINNER'S FIELD.

# The core's own rule (Spell::CheckCast, SPELL_EFFECT_SKINNING): a creature of
# level L needs skinning (L - 10) * 10 below 100 skill and L * 5 from there.
# A skinner hunts beasts from SKIN_BELOW levels under itself to one over, and
# only as high as its skill can skin.
SKIN_BELOW = 6
SKIN_ABOVE = 1
# Spawns are grouped in cells this wide; the densest cell nearest the skinner
# wins, in thousand-yard steps, like gatheraim.near_fields.
SKIN_CELL = 250.0
# How far a skinner is sent for beasts, and how many make a field.
SKIN_YARDS = 3000.0
SKIN_MIN_SPAWNS = 4


def skinnable_level(value) -> int:
    """The highest creature level this skinning value can skin; 0 unlearned."""
    value = _int(value)
    if value <= 0:
        return 0
    return value // 10 + 10 if value < 100 else value // 5


def skin_band(level, value) -> tuple:
    """(lowest, highest) creature level a skinner of this level and skill
    hunts; highest below lowest means nothing fits."""
    level = _int(level)
    return max(1, level - SKIN_BELOW), min(level + SKIN_ABOVE, skinnable_level(value))


def _densest_field(mobs, origin, low, high, name, noun) -> Spot | None:
    """The spawn a farmer is sent to among `mobs`, or None.

    `mobs` are (Spot, level) for creature spawns on its map; `origin` its
    (x, y). The spawns in levels `low` to `high` are grouped into SKIN_CELL
    cells; of the cells with SKIN_MIN_SPAWNS or more within SKIN_YARDS, the
    nearest (in thousand-yard steps) and then the densest wins, and the spawn
    sent to is the real one nearest that cell's middle.
    """
    if high < low or origin is None:
        return None
    cells = {}
    for spot, mob_level in mobs or ():
        if not low <= _int(mob_level) <= high:
            continue
        if _yards(spot.x, spot.y, origin[0], origin[1]) > SKIN_YARDS:
            continue
        key = (int(spot.x // SKIN_CELL), int(spot.y // SKIN_CELL))
        cells.setdefault(key, []).append(spot)
    best = None
    for key, spots in cells.items():
        if len(spots) < SKIN_MIN_SPAWNS:
            continue
        cx = sum(s.x for s in spots) / len(spots)
        cy = sum(s.y for s in spots) / len(spots)
        central = min(spots, key=lambda s: ((s.x - cx) ** 2 + (s.y - cy) ** 2, s.spawn))
        rank = (int(_yards(cx, cy, origin[0], origin[1]) // 1000), -len(spots), key)
        if best is None or rank < best[0]:
            best = (rank, central, len(spots))
    if best is None:
        return None
    _rank, spot, count = best
    return Spot(
        kind="creature",
        spawn=spot.spawn,
        map_id=spot.map_id,
        x=spot.x,
        y=spot.y,
        name=spot.name or name,
        why="%d %s of levels %d to %d" % (count, noun, low, high),
    )


def skinning_field(beasts, origin, level, value, band=None) -> Spot | None:
    """The beast spawn a skinner is sent to, or None (see `_densest_field`).

    `band` (lowrung.py) replaces the level band with the one a starved
    material drops in, still capped at what the skill can skin."""
    if band is None:
        low, high = skin_band(level, value)
    else:
        low, high = _int(band[0]), min(_int(band[1]), skinnable_level(value))
    return _densest_field(
        beasts, origin, low, high, "a pack of beasts", "skinnable beasts"
    )


# THE CLOTH FIELD (2026-10-06). The guild's master tailor is the bag maker, and
# Linen Cloth is its bottleneck: the crew's farm jobs were mining, herbalism and
# skinning, and the humanoid mobs that drop cloth were nobody's. A crew tailor
# (or a member with no field of its own) is sent to the densest pack of
# humanoids that carry cloth in their loot table and that it can fight, with the
# same `walk-to-spawn creature:` the skinner's beast field uses; the module's
# own grind strategy kills and loots there. What it loots reaches the master by
# the corps' supply letters and by `post`, as before. The cloth entries are the
# bolts' reagents (guildcorps.BOLTS, read off the realm's Spell.dbc), never a
# second list. The band is a skinner's: SKIN_BELOW levels under the member to
# one over.
CLOTH_ENTRIES = tuple(
    int(bolt.reagents[0][0])
    for bolt in guildcorps.BOLTS
    if all(classic.item_ok(int(e)) for e, _n in bolt.reagents)
)


def cloth_band(level) -> tuple:
    """(lowest, highest) creature level a cloth farmer of this level hunts."""
    level = _int(level)
    return max(1, level - SKIN_BELOW), level + SKIN_ABOVE


def farms_cloth(member, has_field) -> bool:
    """Whether this member's field is the cloth field: a crew tailor, whose
    trade eats cloth and whose master wants it, or anyone with no other field."""
    return member.holds(TAILORING) or not has_field


def cloth_field(mobs, origin, level, band=None) -> Spot | None:
    """The humanoid spawn a cloth farmer is sent to, or None.

    `mobs` are (Spot, level) for the world's creature spawns whose loot holds
    cloth (`CLOTH_ENTRIES`), already limited to the farmer's map.
    """
    low, high = cloth_band(level) if band is None else band
    return _densest_field(
        mobs, origin, low, high, "a pack of humanoids", "cloth-dropping humanoids"
    )


# ---------------------------------------------------------------------------
# THE TRADE SPLIT.


def choose_tailors(members) -> frozenset:
    """The maintenance members that take Tailoring, per guild.

    One in TAILOR_EVERY of a crew, so a crew under three has none. A member
    that already holds Tailoring comes first, then the ones with a primary
    slot to spare, the fewest primaries first and by name.
    """
    crews = {}
    for m in members or ():
        if m.role == MAINTENANCE:
            crews.setdefault(m.guild, []).append(m)
    out = set()
    for _guild, crew in sorted(crews.items()):
        room = [m for m in crew if m.holds(TAILORING) or len(m.primaries) < MAX_PRIMARY]
        room.sort(key=lambda m: (not m.holds(TAILORING), len(m.primaries), m.name))
        out.update(m.name for m in room[: len(crew) // TAILOR_EVERY])
    return frozenset(out)


def choose_alchemists(members, tailors=frozenset(), recent=()) -> frozenset:
    """The maintenance members that take Alchemy, per guild.

    One in ALCHEMIST_EVERY of a crew, rounded down as choose_tailors rounds
    (a crew under five has none, a crew of ten has two), never a tailor. The
    crew counted is the whole maintenance crew, tailors included; only the
    choice skips them. A member that already
    holds Alchemy comes first, then a herbalist with a primary slot to spare
    (the herbs it gathers are what it brews), then the members with the
    fewest primaries, by name. A member with both primary slots taken by
    other trades is never asked to drop one.

    A pick stays picked until it learns the trade (#1139): a member with an
    Alchemy trainer walk among `recent` (Recent rows, the bridge's last day of
    them) comes straight after the holders, so a guildmate that learns
    Herbalism first, or a change in the pick's primaries, does not hand the
    post to someone else while the pick is on its way. A failed walk keeps it
    too, as the pick retries well inside that day (TRAIN_BACKOFF_CAP_MINUTES).
    The walk is the evidence, not a stored pick: before it nothing was spent,
    so a change of mind costs nothing. A pick that can no longer take the
    trade (a tailor now, both primary slots filled, out of the crew) is
    replaced as before, by the filter below.
    """
    picked = {
        r.name for r in recent or () if r.action == "train" and r.skill_id == ALCHEMY
    }
    crews = {}
    for m in members or ():
        if m.role == MAINTENANCE:
            crews.setdefault(m.guild, []).append(m)
    out = set()
    for _guild, crew in sorted(crews.items()):
        size = len(crew)
        room = [
            m
            for m in crew
            if m.name not in tailors
            and (m.holds(ALCHEMY) or len(m.primaries) < MAX_PRIMARY)
        ]
        room.sort(
            key=lambda m: (
                not m.holds(ALCHEMY),
                m.name not in picked,
                not m.holds(HERBALISM),
                len(m.primaries),
                m.name,
            )
        )
        out.update(m.name for m in room[: size // ALCHEMIST_EVERY])
    return frozenset(out)


def choose_cooks(
    members, recent=(), tailors=frozenset(), alchemists=frozenset()
) -> frozenset:
    """Choose one maintenance cook per guild, keeping a trainer walk stable.

    NEVER A TAILOR OR AN ALCHEMIST PICK (#761). guildcorps.plan_corps gives a
    member one post and fills the tailor and alchemist posts before the cook's,
    so a cook that is also one of those picks leaves the cook post empty the
    day its other trade outranks a guildmate's. And the two choices sort the
    same way (fewest primaries, then name), so without this the same member
    was both: on 2026-10-27 Cave's pick was its tailor pick, which had learned
    neither trade, and the corps line named no cook.
    """
    picked = {
        r.name for r in recent or () if r.action == "train" and r.skill_id == COOKING
    }
    others = frozenset(tailors or ()) | frozenset(alchemists or ())
    crews = {}
    for m in members or ():
        if m.role == MAINTENANCE and m.name not in others:
            crews.setdefault(m.guild, []).append(m)
    out = set()
    for crew in crews.values():
        crew.sort(
            key=lambda m: (
                not m.holds(COOKING),
                m.name not in picked,
                len(m.primaries),
                m.name,
            )
        )
        if crew:
            out.add(crew[0].name)
    return frozenset(out)


def split_trades(members, tailors=frozenset(), alchemists=frozenset()) -> dict:
    """name -> (skill, skill): the two gathering trades each maintenance
    member works, per guild. See TRADE SPLIT in the module docstring. A member
    in `tailors` or `alchemists` keeps one primary slot for that craft, so it
    gets one; an alchemist's is Herbalism."""
    out = {}
    crews = {}
    for m in members or ():
        if m.role == MAINTENANCE:
            crews.setdefault(m.guild, []).append(m)
    for _guild, crew in sorted(crews.items()):
        crew = sorted(crew, key=lambda m: m.name)
        # What the crew already holds is counted first, so a member who
        # learned a trade on its own keeps it and the split fills round it.
        counts = {s: sum(1 for m in crew if m.holds(s)) for s in GATHERING}
        for m in crew:
            out[m.name] = _fill_gathering(
                m, counts, m.name in tailors, m.name in alchemists
            )
    return out


def _fill_gathering(m, counts, tailor, alchemist=False) -> tuple:
    """The gathering trades one member works: what it holds, then the trade the
    crew has fewest of while a primary slot is left (a tailor or an alchemist
    keeps one back, and an alchemist's gathering trade is Herbalism)."""
    wanted = [s for s in GATHERING if m.holds(s)]
    others = [s for s in m.primaries if s not in GATHERING]
    craft = (TAILORING if tailor else ALCHEMY) if (tailor or alchemist) else None
    reserved = 1 if craft and not m.holds(craft) else 0
    room = max(0, MAX_PRIMARY - len(wanted) - len(others) - reserved)
    while room > 0:
        free = [s for s in GATHERING if s not in wanted]
        if not free:
            break
        if alchemist and HERBALISM in free:
            pick = HERBALISM
        else:
            pick = min(free, key=lambda s: (counts[s], GATHERING.index(s)))
        wanted.append(pick)
        counts[pick] += 1
        room -= 1
    return tuple(wanted)


def cloth_trades(trades, tailors, alchemists=frozenset(), cooks=frozenset()) -> dict:
    """`split_trades` with the crafting trades added: Tailoring for a tailor,
    Alchemy for an alchemist, and First Aid, which takes no primary slot, for
    every maintenance member."""
    return {
        name: tuple(gathering)
        + ((TAILORING,) if name in tailors else ())
        + ((ALCHEMY,) if name in alchemists else ())
        + ((COOKING,) if name in cooks else ())
        + (FIRST_AID,)
        for name, gathering in (trades or {}).items()
    }


def next_rank(skill: int, value: int, cap: int, level: int, early: bool = False):
    """The rank this member should buy next, or None.

    An unlearned trade (cap 0) wants its first rank. A learned one wants the
    rank above its ceiling once its value is within RANK_UP_MARGIN of the
    ceiling and its level and value meet the rank's asks. `early` drops the
    margin: the rank is wanted as soon as those asks hold (#2500).
    """
    ranks = RANKS.get(int(skill), ())
    if not ranks:
        return None
    if cap <= 0:
        first = ranks[0]
        return first if level >= first.level else None
    if not early and value < cap - RANK_UP_MARGIN:
        return None
    for rank in ranks:
        if rank.cap > cap:
            if level >= rank.level and value >= rank.needs:
                return rank
            return None
    return None


def ranks_due(level: int, money: int, skills, wanted=()) -> tuple:
    """The held trades whose next rank this character may buy now, cheapest first.

    The crew's own rule (`next_rank`, and the purse check `_train_step`
    makes), for a character a trainer walk is not written for: a roster
    family member, whose rank is bought on arrival at a trainer through
    `overseer_roster.learn_skill` (learnaim.py). `skills` is
    {skill id: (value, max)}. Only a HELD trade is asked about (max above 0),
    so this never starts a trade; a primary only when `wanted` (the roster's
    `professions` column, the permission TrainOnArrival reads) names it, and
    First Aid always, since it takes no primary slot.

    A FAMILY MEMBER BUYS AT THE RANK'S ASK, NOT AT THE CEILING'S MARGIN (#2500).
    The crew waits to be within RANK_UP_MARGIN of the ceiling, which a family
    trade rarely reached (Uzza held Herbalism 125 of 150, a rank Expert sells
    at 125, and no purchase was ever recorded). A rank is three small purchases
    per trade, so the family asks as soon as level, skill and purse allow.
    """
    due = []
    for skill, (value, ceiling) in sorted((skills or {}).items()):
        skill, value, ceiling = int(skill), int(value or 0), int(ceiling or 0)
        if ceiling <= 0:
            continue
        if skill != FIRST_AID and skill not in tuple(wanted or ()):
            continue
        rank = next_rank(skill, value, ceiling, int(level or 0), early=True)
        if rank is not None and int(money or 0) >= rank.cost:
            due.append((rank.cost, skill))
    return tuple(skill for _cost, skill in sorted(due))


# The purse a recipe purchase never spends below, in copper: mod-overseer's
# RECIPE_PURSE_FLOOR_COPPER, so an errand written here is one the trainer
# visit can complete. Canonical definition lives in purse.py to avoid import
# cycles with raidsupply.
RECIPE_PURSE_FLOOR = purse.RECIPE_PURSE_FLOOR

# THE REPAIR RESERVE, in copper per level squared: 40 silver at 20 and 3g 60s
# at 60. mod-overseer's RECIPE_REPAIR_RESERVE_PER_LEVEL_SQ, the same number.
RECIPE_REPAIR_RESERVE_PER_LEVEL_SQ = purse.RECIPE_REPAIR_RESERVE_PER_LEVEL_SQ

# A trainer visit for a trade that bought no due recipe is not repeated inside
# this window. mod-overseer records each visit ('trainer-visit', the trade's
# skill) and reads the recipes the member holds there with HasSpell
# ('recipe-known'), so a held recipe stops being due after one visit. What is
# left is a recipe the nearest trainer will not sell this member (a chain
# whose first link is missing, a level it lacks): one visit in this window,
# not one every bridge cycle.
RECIPE_VISIT_RETRY_HOURS = 6


recipe_purse_floor = purse.recipe_purse_floor


def _rungs_ahead(skill: int, value: int) -> tuple:
    """Every ladder rung a crafter at `value` has not yet outgrown, lowest
    first, and for a tailor the Linen Bag its bag errand sews
    (craft_rhythm.bag_errand).

    Not only the rung it casts now: a trainer often sells a rung below the
    bracket it is cast in (Crimson Silk Pantaloons is sold at 195 and cast
    from 205), and the visit that is made anyway buys it then rather than a
    second walk later. A rung the crafter is past (`max_skill` below `value`)
    is never asked, so nobody is sent back for one it has outgrown.

    An Enchanting rung brings the Runed Rod recipe of its tier (#2411):
    craft_rhythm makes the rod before the rung, so it is bought first. A rung
    with a supply cast brings that too (#2415): Smelt Tin is no rung, and a
    miner holding only Smelt Bronze still needs the bar it eats.
    """
    out = []
    for recipe in craft.RECIPES.get(skill, ()):
        if recipe.tool and recipe.tool not in craft.TOOL_WALKS:
            continue
        if recipe.max_skill >= value and recipe not in out:
            rod = craft.ROD_MADE_BY.get(recipe.tool)
            for made in craft.ROD_RECIPES.get(skill, ()):
                if made.spell_id == rod and made not in out:
                    out.append(made)
            for supply in craft.RUNG_SUPPLY.get(recipe.spell_id, ()):
                if supply not in out:
                    out.append(supply)
            out.append(recipe)
    for bag in craft.BAG_RECIPES.get(skill, ())[:1]:
        if value >= bag.min_skill:
            out.append(bag)
    return tuple(out)


# Secondary trades whose craft ladders qualify for trainer recipe visits
# regardless of the roster's `professions` column (#2264). Fishing has no
# crafting ladder and stays excluded.
SECONDARY_RECIPE_SKILLS = frozenset({FIRST_AID, COOKING})


def recipes_due(level: int, money: int, skills, known, wanted=(), visited=()) -> tuple:
    """The held trades whose next trainer recipe this character may buy now.

    The recipe sibling of `ranks_due`, for a roster family member, whose
    recipes are bought on arrival at its trade's trainer through the same
    learn errand (`overseer_roster.learn_skill`, learnaim.py): mod-overseer's
    TrainOnArrival buys the trade's recipes when no rank is on offer
    (mod-overseer#862). Without this the column was written only for a rank,
    and every family crafter stopped at its first bought rung (#769).

    A trade is due when a ladder rung it has not outgrown (`_rungs_ahead`) is
    a trainer recipe (craft.TRAINER_RECIPES) absent from `known`, the trainer
    teaches it at the trade's value, and the purse covers its price above
    `recipe_purse_floor(level)`. `known` is every recipe the bridge can show
    the member holds: character_spell, and the worldserver's own 'learn',
    'craft' and 'recipe-known' events. `skills` is {skill id: (value, max)};
    a held primary the roster names in `wanted` is asked, and First Aid and
    Cooking always (`SECONDARY_RECIPE_SKILLS`, #2264), since secondary trades
    take no primary slot. Fishing stays out. A trade in `visited` (a trainer
    visit for it inside RECIPE_VISIT_RETRY_HOURS) is not due again yet.
    Cheapest first.
    """
    known = frozenset(int(s) for s in known or ())
    wanted = tuple(int(s) for s in wanted or ())
    visited = frozenset(int(s) for s in visited or ())
    floor = recipe_purse_floor(level)
    due = []
    for skill, (value, ceiling) in sorted((skills or {}).items()):
        skill, value, ceiling = int(skill), int(value or 0), int(ceiling or 0)
        if ceiling <= 0 or skill in visited:
            continue
        if skill not in SECONDARY_RECIPE_SKILLS and skill not in wanted:
            continue
        cost = _recipe_cost_due(skill, value, int(money or 0), known, floor)
        if cost is not None:
            due.append((cost, skill))
    return tuple(skill for _cost, skill in sorted(due))


def _recipe_cost_due(
    skill: int, value: int, money: int, known, floor: int = RECIPE_PURSE_FLOOR
) -> int | None:
    """The price of the first unheld rung ahead that this visit can buy, or None."""
    for recipe in _rungs_ahead(skill, value):
        # craft.holds already answers True for a rung that is no trainer
        # purchase (auto-learned or plan-taught); the lookup below says so
        # itself rather than lean on that.
        bought = craft.TRAINER_RECIPES.get(recipe.spell_id)
        if bought is None or craft.holds(recipe.spell_id, known):
            continue
        rank, cost = bought
        if value >= rank and money >= cost + floor:
            return cost
    return None


# ---------------------------------------------------------------------------
# THE STEPS.


def _train_step(member, trades, cap, recent=(), held=None, passing_wait=None):
    """Buy the next rank of one of its trades, the cheapest first.

    `held` names the trades to ask about instead of the member's planned ones
    (`trades`) and its held RANKED_CRAFTS: the tier cap rung passes the trades
    standing at a ceiling (capped_trades).
    """
    if member.level < TRAIN_MIN_LEVEL and trades.get(member.name):
        return None, "%s learns a trade from level %d" % (member.name, TRAIN_MIN_LEVEL)
    wants, cooling, stranded = [], [], []
    if held is None:
        held = tuple(trades.get(member.name, ()))
        held += tuple(s for s in RANKED_CRAFTS if member.holds(s) and s not in held)
    for skill in held:
        value, ceiling = member.skill(skill)
        rank = next_rank(skill, value, ceiling, member.level)
        if rank is not None:
            if _stranded_by_no_trainer(member.name, skill, member.map_id, recent):
                stranded.append(skill)
            elif _training_cooling(member.name, skill, recent, passing_wait):
                cooling.append(skill)
            else:
                wants.append((rank.cost, skill, rank))
    if not wants:
        if stranded:
            return None, "%s waits on the map change before walking to a %s trainer" % (
                member.name,
                ", ".join(SKILL_NAMES[s] for s in stranded),
            )
        if cooling:
            return None, "%s waits to retry %s after a failed trainer walk" % (
                member.name,
                ", ".join(SKILL_NAMES[s] for s in cooling),
            )
        return None, ""
    cost, skill, rank = min(wants)
    if member.money < cost:
        return None, "%s saves for %s (%dc, it carries %dc)" % (
            member.name,
            SKILL_NAMES[skill],
            cost,
            member.money,
        )
    first = not member.holds(skill)
    step = guildcorps.Step(
        member.name,
        "train",
        skill,
        "%s walks to a trainer to %s %s (up to %d, %dc)"
        % (
            member.name,
            "learn" if first else "train",
            SKILL_NAMES[skill],
            rank.cap,
            cost,
        ),
        rows=(
            guildcorps.Row(
                "cast",
                "walk-to-trainer skill:%d%s" % (skill, _cap_word(cap)),
                str(member.map_id or 0),
                source_for("train", member.name),
            ),
        ),
    )
    return step, ""


def capped_trades(member) -> tuple:
    """The held trades standing AT a tier ceiling a trainer sells past (#1116).

    A trade at 75 of 75, 150 of 150 or 225 of 225 gains no point until its
    next rank is bought: every gather or craft past the ceiling is refused.
    Only a trade RANKS knows is asked about (Cooking and Fishing have no rows,
    so they are never named), and never one at its top rank.
    """
    out = []
    for skill in sorted(RANKS):
        value, ceiling = member.skill(skill)
        if ceiling <= 0 or value < ceiling:
            continue
        if any(rank.cap > ceiling for rank in RANKS[skill]):
            out.append(skill)
    return tuple(out)


def _pvp_inside(m, pvp) -> bool:
    """Whether this member plays inside a battleground this pass, read without
    building the PvP step. A member only waiting in a queue is not inside."""
    if not pvp or not m.eligible or not m.online:
        return False
    return pvp[1].kind == pvpgear.INSIDE


def _tier_cap_first(m, pvp, pending, recent, cap):
    """(the rank walk or None, a note): a member with a trade at its tier cap
    walks to that trade's trainer before PvP, the post and the level walk.

    MEASURED ON THE DEV REALM, 2026-10-18 (#1116): fifteen guild members stood
    at exactly 75 of 75 in a gathering trade, fourteen of them with the level
    and the purse for Journeyman. The rank walk was only ever the ordinary
    job's first step (_maintenance_step), which a raider of a guild with no
    craft focus never reaches and every other member reaches only after its
    PvP, post and level rungs ask nothing. A capped trade waits on nothing
    else, so its walk comes first. The trainer the module walks to is the
    trade's own (`walk-to-trainer skill:<id>`), and once the rank is bought
    the member's next pass resumes where it left off.

    Never for a member inside a battleground, never for a summoner a summon
    waits on (`pending`), never in a fight, never before its natural restart
    (what it buys would be thrown away with the restart), and a failed walk
    cools down per skill as the ordinary train step does (_training_cooling).

    A MEMBER WAITING IN A QUEUE WALKS (2026-10-20, #1116). Read on the dev
    realm 2026-10-19 12:00 to 2026-10-20 14:40: Flintt (Herbalism 75/75, in
    the Arathi Basin queue to fill a cohort) and Funkymon (Herbalism and
    Skinning 75/75, in the Warsong Gulch queue) were named in a queue that
    never popped on nearly every one of about 107 passes, and neither got a
    rank walk: each re-ask past pvpgear.WAITING_MINUTES holds the member
    again, so the queue hold kept the walk off them for good. The module does
    not refuse a walk for a queued member, and the class quest, food, riding
    and gear rungs above already walk one. A walk that fails because the
    queue popped cools down per skill like any failed walk.
    """
    if not m.eligible or not m.online or m.in_combat or _pvp_inside(m, pvp):
        return None, ""
    if m.name in (pending or ()):
        return None, ""
    capped = capped_trades(m)
    if not capped and m.level >= RAID_CEILING and _on_town_stop(m, recent):
        # A seat at the level cap has no levelling to protect: on a town stop
        # it buys a rank within the margin of its ceiling ahead of PvP too.
        capped = due_trades(m)
    if not capped:
        return None, ""
    return _train_step(m, {}, cap, recent, held=capped)


# ---------------------------------------------------------------------------
# THE PROFESSION ERRAND (slice 2 of the raid-seat profession plan).
#
# MEASURED ON THE DEV REALM, 2026-11-15: 33 of the 80 approved raid seats held
# no primary profession, 32 of them in Bonkers. A raider's ordinary job is the
# post and the sale, and a guild on GUILD_FOCUS dungeon keeps every member's
# ordinary job, so the train step (which only a maintenance member or a
# craft-focus guild's trades reach) was never asked of a Bonkers seat.
#
# THE EXCEPTION IS NARROW. Only an approved raid seat (guildtrades.assign)
# that holds fewer than two primaries and lacks one it was assigned gets it;
# one trainer walk per missing trade, never more than the guild's trainer
# allowance (TRAIN_STEPS_PER_GUILD) in a pass, each trade on its own failure
# cooldown (_training_cooling). It is never asked of a seat that is offline,
# dead, in a fight, in a group, inside an instance, a summon waits on, or that
# a guild run holds (`busy`, refused by _step_refusal). It writes only the
# module's own `walk-to-trainer skill:` row: no aim, no grant. The bridge asks
# the death discs before it walks (is_profession_errand).
#
# WHEN: at once for a seat at the cap; for a seat below it, on a stop it
# already made (a town action, a settled hearth home or a trainer walk that
# taught something, inside TOWN_STOP_MINUTES) or while it stands in a capital,
# else as the backstop, a short dedicated errand once it has made no stop for
# DEDICATED_AFTER_MINUTES and has no walk in flight. A refusal for a passing
# reason is asked again on the next pass (LEVEL_TRANSIENT_RETRY_MINUTES), and
# the errand has an allowance of its own (PROFESSION_STEPS_PER_GUILD).
# TOWN STOPS (slice 3). The same town stop carries a raid seat's rank-ups and
# its casts. The order, top to bottom, for a seat under level 60: class quest,
# room, bags, upkeep, the early post, the at-ceiling rank walk, the profession
# errand, PvP, the mail walk and the walk out of an outgrown zone, and only then
# (_town_trades_step) a rank within RANK_UP_MARGIN of the ceiling, a recipe, and
# a cast from what its bags hold, on a town stop it just made. Levelling is
# never displaced. A seat at level 60 has none to protect: it ranks within the
# margin ahead of PvP on a town stop, and crafts without one.
PROFESSION_GOAL = "a profession trainer"
TOWN_STOP_ACTIONS = frozenset(
    {
        "gear",
        "sell",
        "post",
        "collect",
        "tool",
        "reagent",
        "room",
        SEAT_SELL_ACTION,
        SEAT_BANK_ACTION,
        SEAT_DESTROY_ACTION,
        "riding",
        "weapon",
        restsupply.ACTION,
        classreagents.ACTION,
        mountbuy.ACTION,
        guildlevel.INN_ACTION,
    }
)
TOWN_STOP_MINUTES = 60
DEDICATED_AFTER_MINUTES = 6 * 60
# A hearth home and a trainer walk that taught something also put a seat in a
# town (measured 2026-11-15: seats hearthed about six times an hour while few
# made any other stop), so the errand rides them too. Only a settled row
# counts: a hearth or walk still in flight has not arrived.
ARRIVAL_ACTIONS = frozenset({"hearth", "train"})
ARRIVED_STATUSES = frozenset({"applied", "delivered"})
# The six classic capitals, each with a trainer for every trade: a seat standing
# in one needs no stop of its own to be there.
CAPITAL_ZONES = frozenset({1519, 1537, 1497, 1637, 1638, 1657})
# Dalaran is zone 4395 (the id tests/test_transform.py names). Ticket #2611
# lists in the classic capitals or there, and nowhere else.
AUCTION_DALARAN_ZONE = 4395
AUCTION_CITY_ZONES = CAPITAL_ZONES | frozenset({AUCTION_DALARAN_ZONE})
# How long a row still going keeps a seat from a dedicated errand, and the
# statuses that mean a walk has not ended.
WALK_IN_FLIGHT_MINUTES = 30
IN_FLIGHT_STATUSES = frozenset({"pending", "claimed", "verifying"})
# The profession errand's own allowance per guild per pass: the rank walks and
# the other trainer walks (TRAIN_STEPS_PER_GUILD) no longer take its slots.
PROFESSION_STEPS_PER_GUILD = 10
# CRAFTING HAS ITS OWN ALLOWANCE (#470). A craft cast and a vendor-reagent buy
# shared STEPS_PER_GUILD (4) with every post, sale and farm walk of a whole
# guild, so a pass could end with no craft step at all.
CRAFT_STEPS_PER_GUILD = 12


def is_profession_errand(step) -> bool:
    """Whether a step is a raid seat's walk to learn an assigned profession."""
    return (
        getattr(step, "action", "") == "train"
        and getattr(step, "goal", "") == PROFESSION_GOAL
    )


def _town_stop_ages(name, recent) -> list:
    """Minutes since each town action of this member that did not fail."""
    return [
        int(r.age_minutes)
        for r in recent or ()
        if r.name == name
        and r.status not in TRAIN_FAILED
        and r.status != ""
        and (
            r.action in TOWN_STOP_ACTIONS
            or (r.action in ARRIVAL_ACTIONS and r.status in ARRIVED_STATUSES)
        )
    ]


def _in_capital(m) -> bool:
    """Whether the member stands in one of the six classic capitals."""
    return m.zone_id in CAPITAL_ZONES


def _walk_in_flight(name, recent) -> bool:
    """Whether a row of this member is still going: such a seat is not cut
    across by a dedicated errand."""
    return any(
        r.name == name
        and r.status in IN_FLIGHT_STATUSES
        and int(r.age_minutes) < WALK_IN_FLIGHT_MINUTES
        for r in recent or ()
    )


# The roles the profession plan covers: the approved raid seats and the guild
# maintenance characters. A summoner and a quester are never in it.
PLANNED_ROLES = (RAIDER, MAINTENANCE)


def assigned_trades(members, crafters=None) -> dict:
    """name -> (skill, skill) for each raid seat in `members`, by
    guildtrades.assign over its guild's approved seats. `crafters` is the
    families' {guild: {skill: [(name, value)]}}, which says what the family
    seats of the guild already hold."""
    out: dict = {}
    guilds = {m.guild for m in members or () if m.role in PLANNED_ROLES}
    for guild in sorted(guilds):
        live = {}
        for m in members:
            if m.guild == guild and m.role in (RAIDER, SUMMONER, MAINTENANCE):
                live[m.name] = guildtrades.Seen(
                    m.level,
                    frozenset(m.primaries),
                    {sk: m.skill(sk)[0] for sk in m.primaries},
                )
        family: dict = {}
        for skill, rows in ((crafters or {}).get(guild) or {}).items():
            if int(skill) in PRIMARY_SKILLS:
                for name, _value in rows:
                    family.setdefault(name, set()).add(int(skill))
        for name, held in family.items():
            live.setdefault(name, guildtrades.Seen(RAID_CEILING, frozenset(held)))
        got = guildtrades.assign(guild, live)
        # A name is planned as the kind of character the lineup names it as: a
        # seat's name under any other role is not a seat.
        upkeep = {x.name: x.maintenance for x in guildtrades.members_of(guild, live)}
        for m in members:
            if m.guild != guild or m.role not in PLANNED_ROLES or m.name not in got:
                continue
            if upkeep.get(m.name) == (m.role == MAINTENANCE):
                out[m.name] = got[m.name]
    return out


def profession_lines(members, plan_result) -> list:
    """One sentence per guild with raid seats: how many hold their assigned
    pair, how many lack a trade, and how many were sent to a trainer this pass.
    This is the line to grep for the profession plan on the live realm."""
    out = []
    steps = {s.holder for s in plan_result.steps if is_profession_errand(s)}
    for guild in sorted({m.guild for m in members if m.name in plan_result.assigned}):
        for role, noun in ((RAIDER, "raid seat(s)"), (MAINTENANCE, "maintenance")):
            seats = [
                m
                for m in members
                if m.guild == guild
                and m.role == role
                and m.name in plan_result.assigned
            ]
            if not seats:
                continue
            whole = sum(
                1
                for m in seats
                if not guildtrades.missing(m.primaries, plan_result.assigned[m.name])
            )
            out.append(
                "%s: profession plan: %d %s, %d hold their assigned trades, "
                "%d lack one, %d sent to a trainer this pass"
                % (
                    guild,
                    len(seats),
                    noun,
                    whole,
                    len(seats) - whole,
                    sum(1 for m in seats if m.name in steps),
                )
            )
    return out


def _lay_assigned_trades(members, crafters, trades) -> dict:
    """The raid seats' assigned pairs (assigned_trades), laid first in each
    seat's planned `trades`; returns the pairs."""
    assigned = assigned_trades(members, crafters)
    held = {m.name: set(m.primaries) for m in members or ()}
    for name, pair in assigned.items():
        if not held.get(name, set()) <= set(pair):
            # A trade it would have to give up first: its planned trades stay
            # as they are until the drop is made.
            continue
        trades[name] = tuple(pair) + tuple(
            s for s in trades.get(name, ()) if s not in pair
        )
    return assigned


def _on_town_stop(m, recent) -> bool:
    """Whether this member made a town stop (a town action that did not fail)
    inside TOWN_STOP_MINUTES: it stands in a town now."""
    return any(age <= TOWN_STOP_MINUTES for age in _town_stop_ages(m.name, recent))


def due_trades(member) -> tuple:
    """The held trades whose next rank the member's level and skill allow now:
    at its ceiling or within RANK_UP_MARGIN of it (next_rank). Never starts a
    trade; the purse is `_train_step`'s to judge."""
    out = []
    for skill in sorted(RANKS):
        value, ceiling = member.skill(skill)
        if ceiling > 0 and next_rank(skill, value, ceiling, member.level) is not None:
            out.append(skill)
    return tuple(out)


def _town_trades_step(m, trades, kept, recent, cap, crafters, master):
    """(the step or None, a note): what a raid seat does with its trades once
    its levelling has nothing to say (see TOWN STOPS below). On a town stop it
    already made, or at level 60 with no levelling to protect: the next rank
    of a trade, a recipe from the trainer, then a cast from what its bags hold,
    each on its own cooldown."""
    if m.follows or not m.alive or m.map_id not in guildrun.OPEN_WORLD_MAPS:
        return None, ""
    if m.level < RAID_CEILING and not _on_town_stop(m, recent):
        return None, ""
    step, note = _train_step(m, trades, cap, recent, held=due_trades(m))
    if step is not None:
        return step, ""
    step = _seat_auction_step(m, cap, recent)
    if step is not None:
        return step, note
    step = _learn_step(m, cap, recent)
    if step is not None:
        return step, note
    step = _untaken_step(m, cap, recent)
    if step is not None:
        return step, note
    if not _cooling(m, "reagent", recent):
        # A raid seat buys the vendor half of its next recipe too (#470):
        # raid seats often hold the guild's crafting trades, so the buy must
        # come before the craft.
        step = _reagent_or_room(m, kept, recent, cap, crafters, master)
        if step is not None:
            return step, note
    if _cooling(m, "craft", recent):
        return None, note
    step, why = _craft_or_room(m, kept, recent, cap, crafters, master)
    return step, _join(note, why)


# TAKING THE QUESTS A SEAT'S QUEST ITEMS NAME (#2648). A seat carries items for
# quests it never took; on a town stop it walks to the giver and takes one,
# once per quest per UNTAKEN_COOLDOWN_MINUTES (a refusal counts: the row is
# remembered either way), and never again while a step of this kind is
# under way. The quest is then finished by the seat's own questing.
UNTAKEN_ACTION = "untaken"
UNTAKEN_COOLDOWN_MINUTES = 6 * 60
UNTAKEN_PAUSE_MINUTES = 15
UNTAKEN_REACH_YARDS = 1500.0
UNTAKEN_NEAR = 12.0


def _untaken_asked(m, quest, recent) -> bool:
    """Whether this seat was sent to take this quest inside the cooldown."""
    command = "take quest:%d" % int(quest)
    return any(
        r.name == m.name
        and r.action == UNTAKEN_ACTION
        and r.command == command
        and int(r.age_minutes) < UNTAKEN_COOLDOWN_MINUTES
        for r in recent or ()
    )


def _untaken_under_way(m, recent) -> bool:
    return any(
        r.name == m.name
        and r.action == UNTAKEN_ACTION
        and int(r.age_minutes) < UNTAKEN_PAUSE_MINUTES
        for r in recent or ()
    )


def _nearest_giver(m, givers):
    """The giver spawn on the member's map nearest it within reach, or None."""
    if m.map_id is None or m.x is None or m.y is None:
        return None
    best, best_yards = None, None
    for spot in givers or ():
        if int(spot.map_id) != int(m.map_id):
            continue
        yards = _yards(m.x, m.y, spot.x, spot.y)
        if yards <= UNTAKEN_REACH_YARDS and (best_yards is None or yards < best_yards):
            best, best_yards = spot, yards
    return best


def _untaken_step(m, cap, recent):
    """The walk to a giver and the take of one quest a carried item names, or
    None. One quest per step, the lowest id the seat may take now."""
    if not m.untaken or _untaken_under_way(m, recent):
        return None
    known = set(m.quest_log or ()) | set(m.quests_done or ()) | set(m.recently_taken)
    for u in sorted(m.untaken, key=lambda u: int(u.quest_id)):
        quest = int(u.quest_id)
        if quest in known or _untaken_asked(m, quest, recent):
            continue
        spot = _nearest_giver(m, u.givers)
        if spot is None and not u.by_item:
            continue
        take = guildcorps.Row(
            "quest",
            "take quest:%d" % quest,
            "",
            source_for(UNTAKEN_ACTION, m.name),
        )
        walk = None
        if spot is not None and not _near(m, spot, UNTAKEN_NEAR):
            walk = guildcorps.Row(
                "job",
                spot.command + _cap_word(cap),
                "",
                source_for(UNTAKEN_ACTION + "-walk", m.name),
            )
        return guildcorps.Step(
            m.name,
            UNTAKEN_ACTION,
            quest,
            "%s takes %s for the quest items it carries" % (m.name, u.title or quest),
            rows=(take,),
            walk=walk,
            goal=(spot.name if spot is not None else m.name),
        )
    return None


# THE MOLTEN CORE ATTUNEMENT FOR A RAID SEAT OUTSIDE THE FAMILIES (#4091).
# attunestep.seat_moves names the quest row a seat needs at Lothos Riftwaker
# (`take` or `turnin` of Attunement to the Core); this walks the seat to his
# spawn and writes that one kind='quest' row there, the way _untaken_step takes
# a quest at its giver. Only a seat in the world, alive, out of a fight and
# walking alone. A step another pass holds the
# seat for (a run, an order, another walk) is refused as every guild step is
# (_step_refusal). Once a step was written, the seat is not sent again for
# ATTUNE_RETRY_MINUTES, whatever the module answered.
#
# A SEAT ON THE OTHER CONTINENT CROSSES FIRST (#4101). Lothos stands on the
# Eastern Kingdoms, and a seat at the level cap has no level step to carry it
# across, so a seat on Kalimdor stood there for good. It gets one
# `cross-to-map map:<id>` row (ATTUNE_CROSS_ACTION), no walk, as the weapon
# step crosses (weapon_cross_step): held while its last crossing is young
# (crossing_cooling) and never asked to a map the module refused it for good
# (class_walls). Once it stands on Lothos's map, the next pass walks it to him.
#
# A SEAT STILL LEVELLING GOES FROM THE QUEST'S OWN MINIMUM (#4211). The quest
# takes a level 55 character and Blackrock Depths, where the fragment drops,
# suits 55 to 60, so a seat levelling first (levelling_first) is walked too:
# attunestep.seat_moves gives no row to a seat below the quest's MinLevel, and
# that seat never holds back one who can (#2106). The walk costs the seat one
# trip to take the quest and one to hand it in, each retried no sooner than
# ATTUNE_RETRY_MINUTES. The hold before a guild run (attune_due) stays at seats
# done levelling: a levelling seat levels in groups of five, and holding it out
# of a forming run costs that run, while its walk fits between runs unheld.
ATTUNE_ACTION = "attune"
ATTUNE_RETRY_MINUTES = 60
ATTUNE_CROSS_ACTION = ATTUNE_ACTION + "-cross"
# THE WALK TO LOTHOS HAS ITS OWN ALLOWANCE TOO (#4092). It counted against
# STEPS_PER_GUILD, the 4 steps a guild's post, sales, bank trips, fields and
# doors share, and ranks below most of them. Read on the dev realm on
# 2026-12-21: three of the four guild passes in an hour planned 13 of these
# steps and held 10, each pass with its 4 shared steps used ("Gakk waits: 4
# guild job steps per guild per pass"). Still a bound: a far walk also needs
# one of the realm's far walk slots. The crossing to his continent stays on
# STEPS_PER_GUILD: the realm takes 2 crossings at once (Overseer.Cross.AtOnce),
# and from 2026-12-15 to 2026-12-21 that limit refused 42 of 65 of them. With
# the free crossings counted it takes one of those instead (_Boats, #4454).
ATTUNE_STEPS_PER_GUILD = 4


@dataclass(frozen=True)
class Attune:
    command: str  # "take quest:7848" or "turnin quest:7848"
    quest: int
    spot: Spot  # Lothos Riftwaker's spawn


def _attune_of(said, spot):
    """The Attune for one `<verb> quest:<id>` row, None for any other text."""
    verb, _, quest = str(said or "").partition(" quest:")
    if verb not in (attunestep.TAKE, attunestep.TURN_IN) or not quest.isdigit():
        return None
    return Attune(str(said), int(quest), spot)


def with_attunement(members, moves, spot, mustered=()) -> list:
    """The members, each named in `moves` (name -> quest row) given its
    Attune toward `spot`, every other one given none, and each named in
    `mustered` kept to the continent of `spot` (raid_map). No spot, nobody."""
    moves = moves if spot is not None else {}
    mustered = mustered if spot is not None else ()
    return [
        replace(
            m,
            attune=_attune_of((moves or {}).get(m.name), spot),
            raid_map=int(spot.map_id) if m.name in mustered else None,
        )
        for m in members
    ]


# A RAID SEAT AT THE CAP STANDS ON ITS RAID'S CONTINENT. The module fetches no
# raid seat over the sea, so a seat on the other continent misses the raid. Most
# seats that landed did not stay: their hearthstone was still bound on the
# continent they left, and the next hearth out of a zone that killed them took
# them back. So such a seat (raid_map), until its guild has cleared the raid:
#   * crosses before any lower errand (_raid_boat), with the raid's one reserved
#     crossing (_raid_flight_due), not one more;
#   * is asked no crossing off that continent (raid_walls);
#   * uses no hearthstone that would take it off (hearth_leaves_raid), and binds
#     at the next friendly inn there (inn_step).
# A few seats at a time are let off all of it for a class quest (with_class_leave).
RAID_KEEPS = "it keeps to its raid's continent until its guild has cleared the raid"


def raid_walls(m) -> dict:
    """map id -> RAID_KEEPS, for each map a raid seat (raid_map) on one of the
    classic continents is not crossed to: any but its raid's and its own."""
    # A roster family's member (weaponskill.py) is no Member and holds no seat.
    raid_map = getattr(m, "raid_map", None)
    if raid_map is None or m.map_id is None:
        return {}
    if int(m.map_id) not in classquest.CONTINENTS:
        return {}
    keeps = (int(m.map_id), int(raid_map))
    return {there: RAID_KEEPS for there in classquest.MAP_WORDS if there not in keeps}


def hearth_leaves_raid(m) -> bool:
    """Whether a raid seat stands on its raid's continent with its hearthstone
    bound off it. An unread home is False."""
    if m.raid_map is None or m.map_id is None or m.home_map is None:
        return False
    return int(m.map_id) == int(m.raid_map) != int(m.home_map)


# A SEAT MAY LEAVE FOR ITS CLASS QUEST, A FEW OF A GUILD AT ONCE. A class quest
# is part of being ready for the raid, and with the hold above a seat whose quest
# lies over the sea could never finish it before the raid, nor could the raid be
# ready before it did. The raid does not lose a seat that is away: the meeting
# stone at its door summons a raid member from any map (stonegather). The bound
# is the exact slack above a first kill's quorum (raidlineup.RAIDERS minus
# raidrun.FIRST_KILL_QUORUM[0]), so the quorum always stays on the raid's
# continent.
RAID_CLASS_AWAY = raidlineup.RAIDERS - raidrun.FIRST_KILL_QUORUM[0]
# A seat away keeps its place this long after its outward crossing, and after
# that while its class quest makes progress (classquest.Owing). Then it loses
# its place and _raid_boat brings it home.
RAID_CLASS_AWAY_MINUTES = 120


def _newest_crossing(name, recent, exclude_map: int | None = None):
    """The member's newest crossing row, or None (CROSS_ACTIONS).

    When `exclude_map` is set, a crossing to that map (a return to the raid's
    continent) is skipped so a failed return does not reset a stalled seat's
    away clock."""
    skip = classquest.cross_command(exclude_map) if exclude_map is not None else ""
    rows = [
        r
        for r in recent or ()
        if r.name == name
        and r.action in CROSS_ACTIONS
        and not (skip and str(r.command or "").startswith(skip))
    ]
    return min(rows, key=lambda r: int(r.age_minutes), default=None)


def _class_place_lost(m, recent, owing, now) -> bool:
    """Whether an away raid seat has lost its class-quest leave place: its
    owing clock expired AND its newest outward crossing (ignoring returns to
    m.raid_map) is older than RAID_CLASS_AWAY_MINUTES (no outward crossing in
    the read counts as older)."""
    if owing is None or not owing.expired(
        m.name, progress_mark(m), now, RAID_CLASS_AWAY_MINUTES / 60
    ):
        return False
    skip = int(m.raid_map) if m.raid_map is not None else None
    outward = _newest_crossing(m.name, recent, exclude_map=skip)
    out_ago = int(outward.age_minutes) if outward is not None else float("inf")
    return out_ago > RAID_CLASS_AWAY_MINUTES


def class_quest_away(
    name: str,
    recent,
    *,
    raid_map: int | None = None,
    has_class_quest: bool = True,
) -> bool:
    """Whether `name` is within its class-quest leave window
    (RAID_CLASS_AWAY_MINUTES) on an outward class-quest crossing and still has
    class-quest work to do."""
    if not has_class_quest:
        return False
    skip = int(raid_map) if raid_map is not None else None
    applied = [
        r
        for r in recent or ()
        if r.action == classquest.CROSS_ACTION and r.status not in TRAIN_FAILED
    ]
    outward = _newest_crossing(name, applied, exclude_map=skip)
    if outward is None:
        return False
    return int(outward.age_minutes) < RAID_CLASS_AWAY_MINUTES


def _leaves_for_class(m, classes, recent, now, owing=None) -> tuple | None:
    """The turn of a raid seat that would leave its raid's continent for its
    class quest, the lowest first, or None for one that stays.

    First the seats away or on their way (RAID_CLASS_AWAY_MINUTES), then those
    with no class quest work on the raid's continent, then the others; among
    equals the one whose last crossing is longest ago, and the orb, which needs
    no boat, before a crossing. One with its attunement to do stays, and so does
    one whose last crossing was just refused."""
    if m.raid_map is None or m.map_id is None or m.attune is not None:
        return None
    probe = with_recent_takes(m, recent)
    move, _ = _class_move(replace(probe, raid_map=None), classes, recent, None, now)
    if move is None:
        return None
    last = _newest_crossing(m.name, recent)
    ago = int(last.age_minutes) if last is not None else float("inf")
    boat = move.kind == classquest.CROSS
    if int(m.map_id) != int(m.raid_map):
        outward = _newest_crossing(m.name, recent, exclude_map=int(m.raid_map))
        out_ago = int(outward.age_minutes) if outward is not None else float("inf")
        turn = 2 if _class_place_lost(m, recent, owing, now) else 0
        return turn, -out_ago, boat, m.name
    if move.kind not in (classquest.ISLE_ORB, classquest.CROSS):
        return None
    if crossing_cooling(m.name, recent):
        return None if last.refusal else (0, -ago, boat, m.name)
    here, _ = _class_move(probe, classes, recent, None, now)
    return 1 if here is None else 2, -ago, boat, m.name


def with_class_leave(members, classes, recent=(), now=0.0, owing=None) -> list:
    """The members, with at most RAID_CLASS_AWAY raid seats of each guild let
    off the raid's continent (raid_map None) for their class quest, in the order
    of _leaves_for_class."""
    if classes is None:
        return list(members)
    turns: dict = {}
    for m in members:
        turn = _leaves_for_class(m, classes, recent, now, owing)
        if turn is not None:
            turns.setdefault(m.guild, []).append(turn)
    away = {t[-1] for asked in turns.values() for t in sorted(asked)[:RAID_CLASS_AWAY]}
    return [replace(m, raid_map=None) if m.name in away else m for m in members]


# A LEVEL BOAT DOES NOT UNDO A CLASS CROSSING (#4431). A seat that had crossed for
# its class quest was shipped back by its level step. At the level cap that boat
# comes from the way out of death ground (death_loop_first), the only place the
# level step still moves such a member; below the cap it comes from the walk that
# goes ahead of a failing class step (stalled_level_first) as well. The class
# quest's own move leaves the death ground too, so it goes instead.
#
# BUT NOT FOR EVER. On death ground a class step that is never written, for its
# cooldown, a retry hold or a used-up allowance, would leave the seat dying there.
# So the boat goes once this long has passed since it was first held back and
# since the member's newest class quest order.
CLASS_ASHORE_MINUTES = 30


def _class_ashore_spent(name, recent, now, since) -> bool:
    """Whether the class quest had its CLASS_ASHORE_MINUTES to leave the death
    ground. `since` is name -> when the boat was first held back, kept by the
    caller between passes and started here."""
    waited = (float(now) - since.setdefault(name, float(now))) / 60
    orders = [
        int(r.age_minutes)
        for r in recent or ()
        if r.name == name and r.action in (classquest.ACTION, classquest.CROSS_ACTION)
    ]
    return min([waited, *orders]) >= CLASS_ASHORE_MINUTES


def _class_ashore_why(m, classes, recent, now, loop, avoided, shut) -> str:
    """Why `m` takes no boat for its level step, or "".

    At the level cap as long as its class quest has a move to make; below it only
    inside its class quest leave (class_quest_away), so a class quest that never
    moves does not end its levelling. A seat called to a raid, or with its
    attunement still to do, is free to cross. So is a member whose next class
    spot stands on ground it keeps dying on, and one at the cap whose class step
    keeps failing (class_yield): the boat is then its way out."""
    if not (m.online and m.alive) or m.raid_called or m.attune is not None:
        return ""
    if int(m.level or 0) >= guildlevel.LEVEL_CAP:
        ground = _avoid_ids(avoided) | _avoid_ids(shut)
        if not _on_death_ground(m, loop, ground) or class_yield(m, recent):
            return ""
    elif not class_quest_away(m.name, recent, raid_map=m.raid_map):
        return ""
    if not _class_readable(m, classes):
        return ""
    move, _ = _class_move(with_recent_takes(m, recent), classes, recent, None, now)
    if move is None or _death_ground_hold(m, move, loop, avoided):
        return ""
    return "%s takes no boat to level while its class quest has a move to make" % m.name


def with_class_ashore(m, inputs):
    """The member with why its level step rides no boat (class_ashore), at the
    level cap for CLASS_ASHORE_MINUTES at most without a class order. A roster
    family member is walked by the family route, not by the level step."""
    if m.role == FAMILY:
        return m
    why = _class_ashore_why(
        m,
        inputs.classes,
        inputs.recent,
        inputs.now,
        _offer_for(inputs.loops, m.name),
        _member_value(inputs.avoided, m.name, ()),
        _member_value(inputs.idle_shut, m.name, ()),
    )
    if not why:
        inputs.ashore_since.pop(m.name, None)
    elif int(m.level or 0) >= guildlevel.LEVEL_CAP and _class_ashore_spent(
        m.name, inputs.recent, inputs.now, inputs.ashore_since
    ):
        why = ""
    return replace(m, class_ashore=why) if why else m


def with_stone_shut(m, idle_shut, deadly_homes):
    """The member with the zones its hearthstone may not stay bound in
    (stone_shut): the zones shut to it (deathloop.idle_shut_zones) and the zone
    of its own inn when that keeps killing it (deathloop.deadly_homes)."""
    zones = _avoid_ids(_member_value(idle_shut, m.name, ())) | _avoid_ids(
        (_member_value(deadly_homes, m.name, 0),)
    )
    return replace(m, stone_shut=frozenset(zones)) if zones else m


# A CLASS QUEST COMES BEFORE A BATTLEGROUND. A queue holds a seat for up to
# hours, and a class step that waited one pass (its cooldown, a boat, the guild's
# allowance) was enough to put the seat in one.
def works_class_quest(m, classes, recent, now=0.0, hunts=None) -> bool:
    """Whether a member has a class quest step it can make now or as soon as a
    short hold ends. False for one that can only wait: no move, a step that
    keeps failing (class_yield), a walk the realm refused, a way that kills or
    just failed, a creature still to respawn, or a crossing just refused.

    Reads only: the hunt clock `hunts` is not advanced."""
    if classes is None or not _class_readable(m, classes) or not m.alive:
        return False
    if class_yield(m, recent) or class_walk_backoff(m.name, recent):
        return False
    m = with_walls(with_recent_takes(m, recent), recent)
    avoid, off = class_avoid(m, classes, recent, hunts, now)
    released = permanent_refused_quests(m, classes, recent)
    move, _blocked = classquest.next_move(classes, m, avoid, off, released=released)
    if move is None:
        return False
    if move.kind in (classquest.CROSS, classquest.ISLE_ORB):
        last = _newest_crossing(m.name, recent)
        refused = last is not None and last.status in TRAIN_FAILED
        return not (refused and class_crossing_cooling(m.name, recent))
    if deadly_way_note(m, move, recent):
        return False
    if move.spot is None:
        return True
    spot = _class_spot(move)
    resting = resting_entries(m.name, recent, classes)
    if _respawn_note(m, move, spot, resting, None, now):
        return False
    step = guildcorps.Step(m.name, classquest.ACTION, int(move.quest), move.said)
    return not _failed_road_note(m, step, (spot.command,), recent)


def working_class_quest_here(
    members,
    classes,
    recent=(),
    now=0.0,
    owing=None,
    hunts=None,
    *,
    raid_map: int = 0,
) -> frozenset:
    """Names of members standing off `raid_map` that are actively working a
    class quest there (`works_class_quest` with a move that is not a crossing
    back to `raid_map`), bounded by `classquest.OWED_HOURS` without progress.

    Reads only: `owing` is checked on a plain copy so no clock is started or
    persisted, and `hunts` is not advanced."""
    if classes is None:
        return frozenset()
    owing_ro = owing.copy() if owing is not None else None
    out = set()
    for m in members:
        if m.map_id is None or int(m.map_id) == int(raid_map):
            continue
        if owing_ro is not None and owing_ro.expired(
            m.name, progress_mark(m), now, classquest.OWED_HOURS
        ):
            continue
        probe = replace(m, raid_map=None)
        if not works_class_quest(probe, classes, recent, now, hunts):
            continue
        checked = with_walls(with_recent_takes(probe, recent), recent)
        avoid, off = class_avoid(checked, classes, recent, hunts, now)
        released = permanent_refused_quests(checked, classes, recent)
        move, _blocked = classquest.next_move(
            classes, checked, avoid, off, released=released
        )
        if move is None:
            continue
        if (
            move.kind in (classquest.CROSS, classquest.ISLE_ORB)
            and move.to_map is not None
            and int(move.to_map) == int(raid_map)
        ):
            continue
        out.add(m.name)
    return frozenset(out)


def _owes_class_quest(m, classes, recent=(), hunts=None, now=0.0) -> bool:
    """Whether `m` still owes a mandatory class quest or holds a complete one
    to hand in, ignoring raid-continent holds."""
    probe = replace(m, raid_map=None)
    return class_owed(probe, classes, recent, hunts, now) is not None or bool(
        classquest.handins(classes, probe)
    )


def class_quest_first(members, classes, recent=(), now=0.0, owing=None, hunts=None):
    """The names of the raid seats in `members` that queue for no battleground
    because they still owe a mandatory class quest (`class_owed`) or hold a
    complete one to hand in (`classquest.handins`), whether a class move is
    open this minute or not (#4431)."""
    if classes is None:
        return frozenset()
    return frozenset(
        m.name
        for m in members
        if m.alive and m.online and _owes_class_quest(m, classes, recent, hunts, now)
    )


def _attune_free(m) -> bool:
    """A seat with an attunement row, in the world and free to go alone. A
    seat still levelling goes too: its row means the quest admits it (#4211)."""
    return m.attune is not None and _free_alone(m)


def _free_alone(m) -> bool:
    return m.online and m.alive and not m.in_combat and not m.follows


def _attune_may_go(m, recent) -> bool:
    """A free seat (_attune_free) on Lothos's map, not sent lately."""
    a = m.attune
    if not _attune_free(m):
        return False
    if m.map_id is None or int(m.map_id) != int(a.spot.map_id):
        return False
    return not any(
        r.name == m.name
        and r.action == ATTUNE_ACTION
        and int(r.age_minutes) < ATTUNE_RETRY_MINUTES
        for r in recent or ()
    )


def _attune_walk(m, cap, far):
    """(go, the walk row or None): no walk beside Lothos; no go when the far
    walk slots are spent."""
    spot = m.attune.spot
    if _near(m, spot, attunestep.REACH_YARDS):
        return True, None
    if far is not None and _far_class_walk(m, spot, cap) and not far.take(m.name):
        return False, None
    command = spot.command + _cap_word(cap)
    return True, guildcorps.Row(
        "job", command, "", source_for(ATTUNE_ACTION + "-walk", m.name)
    )


def attune_due(members) -> frozenset:
    """The names of the seats with a walk to Lothos to make and done
    levelling (levelling_first): the seats the guild run passes hold out of a
    run that has not formed (guildrun.attune_holds, #4152). A seat still
    levelling walks to Lothos too (#4211) but is never held for it."""
    return frozenset(
        m.name for m in members or () if m.attune is not None and not levelling_first(m)
    )


def attune_cross_step(m, recent):
    """The crossing of a free seat (_attune_free) standing on the other
    classic continent from Lothos, or None: one `cross-to-map map:<id>` row,
    no walk. None while its last crossing is young, or once the module
    refused it that map for good."""
    if not _attune_free(m):
        return None
    why = "Attunement to the Core at Lothos Riftwaker"
    return _seat_crossing(m, int(m.attune.spot.map_id), m.attune.quest, why, recent)


def raid_cross_step(m, recent):
    """The crossing of a raid seat (raid_map) to its raid's continent, or None:
    the same row on the same clock as attune_cross_step's, for a seat with no
    walk to Lothos to make too. A seat in a group is left to it."""
    if m.raid_map is None or m.grouped or not _free_alone(m):
        return None
    return _seat_crossing(m, int(m.raid_map), 0, "its raid", recent)


def _seat_crossing(m, there, key, why, recent):
    """One `cross-to-map map:<there>` row of a seat that is free to go
    (attune_cross_step has the holds)."""
    if m.map_id is None:
        return None
    here = int(m.map_id)
    if here == there or here not in classquest.CONTINENTS:
        return None
    if there not in classquest.CONTINENTS or there in class_walls(m.name, recent):
        return None
    if crossing_cooling(m.name, recent):
        return None
    return guildcorps.Step(
        m.name,
        ATTUNE_ACTION,
        key,
        "%s crosses to %s by its faction's boat or zeppelin for %s"
        % (m.name, classquest.CONTINENTS[there], why),
        rows=(
            guildcorps.Row(
                "job",
                classquest.cross_command(there),
                "",
                source_for(ATTUNE_CROSS_ACTION, m.name),
            ),
        ),
        goal=classquest.CONTINENTS[there],
    )


# A RAID SEAT LEARNS THE FLIGHT POINT THORIUM POINT (#765): flightseat names the
# seats that may go now, this makes the one step each takes next. It stands
# before the walk to Lothos, which leads a seat without the flight point to the
# south side of the mountain. One step for each guild and pass, so two passes
# can never start more walks than flightseat has room for.
FLIGHTPOINT_ACTION = "flightpoint"
FLIGHTPOINT_CROSS_ACTION = FLIGHTPOINT_ACTION + "-cross"
FLIGHTPOINT_STEPS_PER_GUILD = 1


@dataclass(frozen=True)
class FlightpointWalk:
    kargath: Spot
    thorium: Spot


def with_flightpoint(members, names, walk) -> list:
    """The members, each named in `names` given `walk`."""
    return [replace(m, flightpoint=walk) if m.name in names else m for m in members]


def flightpoint_step(m, recent, cap, far=None):
    """The seat's next step toward Thorium Point's flight master, or None: the
    crossing, the walk to Kargath, or from beside Kargath the last walk."""
    w = m.flightpoint
    if w is None or m.map_id is None:
        return None
    if not (m.online and m.alive and not m.in_combat and not m.follows):
        return None
    here, there = int(m.map_id), int(w.kargath.map_id)
    if here != there:
        if here not in classquest.CONTINENTS or there in class_walls(m.name, recent):
            return None
        if crossing_cooling(m.name, recent):
            return None
        goal, source = classquest.CONTINENTS[there], FLIGHTPOINT_CROSS_ACTION
        command = classquest.cross_command(there)
    else:
        last = _near(m, w.kargath, flightseat.KARGATH_YARDS)
        spot = w.thorium if last else w.kargath
        if far is not None and _far_class_walk(m, spot, cap) and not far.take(m.name):
            return None
        goal, command = spot.name, spot.command + _cap_word(cap)
        source = FLIGHTPOINT_ACTION + ("-walk" if last else "-kargath-walk")
        if not last:
            command += " stay:%d" % flightseat.KARGATH_STAY_SECONDS
    return guildcorps.Step(
        m.name,
        FLIGHTPOINT_ACTION,
        flightseat.NODE,
        "%s goes to %s to learn the flight point Thorium Point" % (m.name, goal),
        rows=(guildcorps.Row("job", command, "", source_for(source, m.name)),),
        goal=goal,
    )


def _honor_potion_walk(m, cap) -> bool:
    """Whether a seat outside the vendor's city may walk to it: on its own, and
    with the cap the module asks for a walk that long."""
    if m.grouped or not _free_alone(m):
        return False
    return float(cap) > guildroute.TRAINER_WALK_YARDS


def honor_potion_step(m, recent, cap, far=None):
    """Buy Combat Healing (18839) and Combat Mana (18841) potions for honor from
    the faction's honor vendor, for a raid seat on that vendor's continent
    (#2425). They bind and a character holds ten of each, so every seat goes for
    itself and fills up at once.

    Never crosses a continent and never pulls a seat off a class quest,
    attunement, or raid. A walk from outside the vendor's city takes one of the
    realm's far walk slots (`far`), and each one that fails doubles the wait.
    """
    if m.role != RAIDER or not m.eligible or not m.online or not m.alive or m.in_combat:
        return None
    if classic.stands_outside(m) or m.free_slots is None:
        return None
    if _cooling(m, HONOR_POTION_ACTION, recent):
        return None
    vendor = raidsupply.HONOR_POTION_VENDORS.get(guildlevel.side_of(m.race))
    if not vendor or m.map_id != vendor["map_id"]:
        return None
    in_city = m.zone_id == vendor["zone_id"]
    if not in_city and not _honor_potion_walk(m, cap):
        return None
    if _walk_cooling(m.name, recent, HONOR_POTION_ACTION):
        return None
    have_heal = sum(m.count(e) for e in raidsupply.HEALING_POTIONS)
    need_heal = max(0, raidsupply.HONOR_POTION_TARGET - have_heal)
    need_mana = 0
    if raidsupply.needs_mana_potion(m.class_id, m.tree):
        have_mana = sum(m.count(e) for e in raidsupply.MANA_POTIONS)
        need_mana = max(0, raidsupply.HONOR_POTION_TARGET - have_mana)
    buys = []
    if need_heal > 0:
        buys.append((raidsupply.COMBAT_HEALING, need_heal))
    if need_mana > 0:
        buys.append((raidsupply.COMBAT_MANA, need_mana))
    if not buys:
        return None
    new_slots = sum(1 for entry, _ in buys if m.count(entry) == 0)
    if int(m.free_slots) - new_slots < HONOR_POTION_FREE:
        return None
    total_count = sum(n for _, n in buys)
    if not in_city and total_count < HONOR_POTION_WALK_FOR:
        return None
    need_honor = total_count * raidsupply.HONOR_POTION_PRICE_HONOR
    need_copper = total_count * raidsupply.HONOR_POTION_PRICE_COPPER
    if int(m.honor or 0) < need_honor or int(m.money or 0) < need_copper:
        return None
    if not in_city and far is not None and not far.take(m.name):
        return None
    rows = tuple(
        guildcorps.Row(
            "buy",
            "entry:%d count:%d max:%d honor:%d"
            % (
                entry,
                count,
                count * raidsupply.HONOR_POTION_PRICE_COPPER,
                count * raidsupply.HONOR_POTION_PRICE_HONOR,
            ),
            "",
            source_for(HONOR_POTION_ACTION, m.name),
        )
        for entry, count in buys
    )
    walk = guildcorps.Row(
        "buy",
        "walk-to-vendor item:%d%s" % (buys[0][0], _cap_word(cap)),
        "",
        source_for(HONOR_POTION_ACTION + "-walk", m.name),
    )
    parts = ", ".join(
        "%d %s"
        % (
            count,
            "Combat Healing Potion"
            if entry == raidsupply.COMBAT_HEALING
            else "Combat Mana Potion",
        )
        for entry, count in buys
    )
    return guildcorps.Step(
        m.name,
        HONOR_POTION_ACTION,
        buys[0][0],
        "%s buys %s from %s (%d honor)" % (m.name, parts, vendor["name"], need_honor),
        rows=rows,
        walk=walk,
        goal=vendor["name"],
    )


# A SEAT MAY LEAVE FOR ITS HONOR POTIONS, A FEW OF A GUILD AT ONCE (#2425). The
# potions bind, so every seat buys its own, and one faction's vendor stands on
# the other continent from the raid. A seat whose hearthstone is bound there
# uses it, walks to the vendor (honor_potion_step) and comes back by the raid's
# boat (_raid_boat). No boat is asked for the way out.
POTION_LEAVE_AWAY = 3
# A leave ends after this long, bought or not, and a seat has one only.
POTION_LEAVE_MINUTES = 180


def _tank_or_healer(m) -> bool:
    return any(
        raidroles.fits_seat(m.class_id, m.tree, seat)
        for seat in (raidroles.SEAT_TANK, raidroles.SEAT_HEALER)
    )


def _at_home(m):
    """The member as its hearthstone would set it down."""
    return replace(
        m,
        map_id=m.home_map,
        zone_id=m.home_zone,
        x=m.home_x,
        y=m.home_y,
        raid_map=None,
    )


def _may_take_potion_leave(m, classes, recent, cap, now) -> bool:
    """Whether a raid seat on its raid's continent is bound on its honor
    vendor's, would buy there, and has nothing that comes first."""
    if m.raid_map is None or m.map_id is None or m.home_map is None:
        return False
    if int(m.map_id) != int(m.raid_map) or int(m.home_map) == int(m.raid_map):
        return False
    if m.attune is not None or m.grouped or not _free_alone(m):
        return False
    if _cooling(m, "hearth", recent) or classes is None:
        return False
    probe = with_recent_takes(replace(m, raid_map=None), recent)
    if _class_move(probe, classes, recent, None, now)[0] is not None:
        return False
    return honor_potion_step(_at_home(m), recent, cap) is not None


def _on_potion_leave(m, leaves) -> bool:
    """Whether the seat's leave still runs: young, and over there or about to
    be. One that is back on its raid's continent has ended it, except in the
    first five minutes: until the hearth is cast and the snapshot shows it, the
    seat still reads as standing there, and no boat brings one back so soon."""
    age = leaves.get(m.name)
    if m.raid_map is None or age is None or int(age) >= POTION_LEAVE_MINUTES:
        return False
    return m.map_id is None or int(m.map_id) != int(m.raid_map) or int(age) < 5


def _potions_wanted(m) -> bool:
    """Whether the seat still lacks enough honor potions to walk for."""
    want = [raidsupply.HEALING_POTIONS]
    if raidsupply.needs_mana_potion(m.class_id, m.tree):
        want.append(raidsupply.MANA_POTIONS)
    lacks = (
        raidsupply.HONOR_POTION_TARGET - sum(m.count(e) for e in kinds)
        for kinds in want
    )
    return sum(max(0, n) for n in lacks) >= HONOR_POTION_WALK_FOR


def with_potion_leave(
    members, classes, recent, cap, now, leaves, *, stops=(False, ()), busy=()
) -> list:
    """The members, with the raid seats on potion leave let off the raid's
    continent (raid_map None) while they still want potions, and the seats whose
    turn it is marked to hearth (potion_leave).

    `leaves` is name -> minutes since the seat's leave hearth, over all time;
    None when unread, which starts none. `stops` is the raid orders' say: whether
    no leave starts at all, and the names that start none. At most
    POTION_LEAVE_AWAY of a guild are away, one tank or healer among them."""
    if leaves is None:
        return list(members)
    away = [m for m in members if _on_potion_leave(m, leaves)]
    count = Counter(m.guild for m in away)
    core = {m.guild for m in away if _tank_or_healer(m)}
    off = {m.name for m in away if _potions_wanted(m)}
    going = set()
    none_starts, called = stops
    for m in () if none_starts else sorted(members, key=lambda m: m.name):
        if m.name in leaves or m.name in busy or m.name in called:
            continue
        if count[m.guild] >= POTION_LEAVE_AWAY:
            continue
        if m.guild in core and _tank_or_healer(m):
            continue
        if not _may_take_potion_leave(m, classes, recent, cap, now):
            continue
        going.add(m.name)
        count[m.guild] += 1
        if _tank_or_healer(m):
            core.add(m.guild)
    return [
        replace(m, raid_map=None, potion_leave=m.name in going)
        if m.name in off or m.name in going
        else m
        for m in members
    ]


def potion_leave_step(m):
    """The hearth that starts a seat's potion leave, or None."""
    if not m.potion_leave:
        return None
    step = stone_step(m, "%s hearths home to buy its honor potions there" % m.name)
    if step is None:
        return None
    source = source_for(POTION_LEAVE_ACTION, m.name)
    return replace(step, rows=tuple(replace(r, source=source) for r in step.rows))


def raid_seat_step(m, recent, cap, far=None):
    """The flight point Thorium Point, Molten Core attunement, then honor combat
    potions (#2425)."""
    return (
        flightpoint_step(m, recent, cap, far)
        or attune_step(m, recent, cap, far)
        or potion_leave_step(m)
        or honor_potion_step(m, recent, cap, far)
    )


def attune_step(m, recent, cap, far=None):
    """The walk to Lothos and the quest row there, the crossing to his
    continent first (attune_cross_step), or None."""
    if not _attune_may_go(m, recent):
        return attune_cross_step(m, recent)
    go, walk = _attune_walk(m, cap, far)
    if not go:
        return None
    a = m.attune
    verb = "hands in" if a.command.startswith(attunestep.TURN_IN) else "takes"
    return guildcorps.Step(
        m.name,
        ATTUNE_ACTION,
        a.quest,
        "%s %s Attunement to the Core at Lothos Riftwaker" % (m.name, verb),
        rows=(
            guildcorps.Row("quest", a.command, "", source_for(ATTUNE_ACTION, m.name)),
        ),
        walk=walk,
        goal=a.spot.name or "Lothos Riftwaker",
    )


# LISTING A SEAT'S SURPLUS AT A CITY AUCTIONEER (#2611). The item plan routes
# some of a seat's stacks to the auction house; on a town stop the seat walks to
# the nearest auctioneer its team can shop at and lists them, a few per visit,
# at the plan's own price. The real economy only: nothing is created, and what
# the plan keeps, banks or sells is never listed.
SEAT_AUCTION_ACTION = "auction"
SEAT_AUCTION_COOLDOWN_MINUTES = 30
SEAT_AUCTION_BATCH = 5
AUCTION_NEAR = 4.0
# The 12 hour deposit, estimated as 15 percent of the vendor value of the
# stack. An estimate on the safe side: a seat that cannot cover it lists less.
AUCTION_DEPOSIT_PERCENT = 15


def auction_deposit(sale) -> int:
    """The estimated 12 hour deposit of one listing, in copper."""
    item = sale.candidate
    return max(
        1, int(item.sell_price) * int(item.count) * AUCTION_DEPOSIT_PERCENT // 100
    )


def _auction_cooling(m, recent) -> bool:
    """Whether the seat listed, or was refused, lately. A visit that found no
    auctioneer in reach is asked again after the transient wait."""
    for r in recent or ():
        if r.name != m.name or r.action != SEAT_AUCTION_ACTION or r.walk:
            continue
        wait = SEAT_AUCTION_COOLDOWN_MINUTES
        said = " ".join((r.reason, r.refusal, r.result))
        if auction.OUT_OF_REACH in said:
            wait = LEVEL_TRANSIENT_RETRY_MINUTES
        if int(r.age_minutes) < wait:
            return True
    return False


def _auction_ready(m, recent) -> bool:
    """Whether this seat may list now (#2611).

    Online, eligible, out of combat, on a town stop, in a capital or Dalaran,
    with listings and a counter, and not cooling.
    """
    if not m.plan_auctions or m.auctioneer is None or m.in_combat:
        return False
    if not m.online or not m.eligible:
        return False
    if m.zone_id not in AUCTION_CITY_ZONES or not _on_town_stop(m, recent):
        return False
    return not _auction_cooling(m, recent)


def _seat_auction_step(m, cap, recent):
    """The walk to the auctioneer and the list rows, or None."""
    if not _auction_ready(m, recent):
        return None
    spot = m.auctioneer
    rows, spent = [], 0
    for sale in m.plan_auctions:
        deposit = auction_deposit(sale)
        if spent + deposit > int(m.money):
            continue
        spent += deposit
        rows.append(
            guildcorps.Row(
                "auction",
                sale.command,
                "",
                source_for(SEAT_AUCTION_ACTION, m.name),
            )
        )
        if len(rows) >= SEAT_AUCTION_BATCH:
            break
    if not rows:
        return None
    walk = None
    if not _near(m, spot, AUCTION_NEAR):
        walk = guildcorps.Row(
            "job",
            spot.command + _cap_word(cap),
            "",
            source_for(SEAT_AUCTION_ACTION + "-walk", m.name),
        )
    return guildcorps.Step(
        m.name,
        SEAT_AUCTION_ACTION,
        int(spot.spawn),
        "%s lists %d surplus item(s) at %s"
        % (m.name, len(rows), spot.name or "an auctioneer"),
        rows=tuple(rows),
        walk=walk,
        goal=spot.name or m.name,
    )


def _profession_unfit(m, pvp, pending) -> bool:
    """Whether this seat is in no state to be walked to a trainer now."""
    if not m.eligible or not m.online or not m.alive:
        return True
    if m.in_combat or m.follows or m.name in (pending or ()):
        return True
    if m.map_id not in guildrun.OPEN_WORLD_MAPS or _pvp_inside(m, pvp):
        return True
    return m.level < TRAIN_MIN_LEVEL


def _profession_pace(m, lacks, recent) -> str:
    """The empty string when the errand may go now, else the note saying it
    waits.

    A seat at the cap has no levelling to protect and goes now. A seat below it
    goes on a stop it just made (a town action, a hearth, a trainer walk that
    taught something) or while it stands in a capital; failing those, only
    once it has made no stop for DEDICATED_AFTER_MINUTES and has no walk in
    flight (the backstop). Between the two it waits for its next stop."""
    if int(m.level) >= RAID_CEILING or _in_capital(m):
        return ""
    ages = _town_stop_ages(m.name, recent)
    if ages and min(ages) <= TOWN_STOP_MINUTES:
        return ""
    idle = not ages or min(ages) >= DEDICATED_AFTER_MINUTES
    if idle and not _walk_in_flight(m.name, recent):
        return ""
    return "%s waits for its next town stop to learn %s" % (
        m.name,
        " and ".join(SKILL_NAMES.get(s, str(s)) for s in lacks),
    )


def _profession_first(m, assigned, pvp, pending, recent, cap):
    """(the trainer walk or None, a note): a raid seat that lacks a trade it was
    assigned walks to its trainer. See THE PROFESSION ERRAND above."""
    want = (assigned or {}).get(m.name)
    if m.role not in PLANNED_ROLES or not want:
        return None, ""
    lacks = guildtrades.missing(m.primaries, want)
    if not lacks or len(m.primaries) >= MAX_PRIMARY:
        return None, ""
    if any(sk not in want for sk in m.primaries):
        # A trade must be given up before this one is learned, and nothing
        # that gives one up is built for a guild character yet: it waits.
        return None, ""
    if _profession_unfit(m, pvp, pending):
        return None, ""
    waits = _profession_pace(m, lacks, recent)
    if waits:
        return None, waits
    step, why = _train_step(
        m,
        {},
        cap,
        recent,
        held=lacks,
        passing_wait=LEVEL_TRANSIENT_RETRY_MINUTES,
    )
    if step is None:
        return None, why
    return replace(step, goal=PROFESSION_GOAL), ""


# The crafting trades whose rungs above the auto-learned first are trainer
# purchases a crew member walks to buy: First Aid's bandages, and (2026-10-05)
# the Leatherworking and Alchemy ladders, every rung of which the realm's
# trainers teach (craft.py's two ladder blocks). Tailoring is left to
# guildcorps, which buys its own recipes.
LEARNED_SKILLS = (FIRST_AID, LEATHERWORKING, ALCHEMY)


def recipe_to_learn(member, skill):
    """The rung of `skill` this member's value has reached and not bought, or None.

    Every rung above the first is a trainer purchase (craft.py's ladder
    comments), and `_open_recipe` casts only what `member.known` holds, so
    without this a crew member walked off its auto-learned rung and stopped.
    """
    if skill not in LEARNED_SKILLS:
        return None
    value, ceiling = member.skill(skill)
    if ceiling <= 0:
        return None
    recipe = craft.recipe_for(skill, value)
    if recipe is None or recipe.focus:
        return None
    if recipe.spell_id in AUTO_LEARNED or recipe.spell_id in member.known:
        return None
    return recipe


def bandage_to_learn(member):
    """The First Aid rung this member's skill has reached and not bought, or None."""
    return recipe_to_learn(member, FIRST_AID)


def _learn_step(member, cap, recent=()):
    """Walk to a trainer and buy the rung a held crafting trade has reached.

    The same `walk-to-trainer` row guildcorps sends a tailor with, carrying a
    `learn:` list: mod-overseer buys each listed spell through the core's own
    Trainer::TeachSpell, which takes the money and refuses a spell the skill
    is short of. Keyed on the skill so a failed walk cools down like a rank.
    """
    for skill in LEARNED_SKILLS:
        recipe = recipe_to_learn(member, skill)
        if recipe is None or _training_cooling(member.name, skill, recent):
            continue
        if _stranded_by_no_trainer(member.name, skill, member.map_id, recent):
            continue
        return guildcorps.Step(
            member.name,
            "train",
            skill,
            "%s walks to a trainer to learn %s for its %s"
            % (member.name, recipe.name, SKILL_NAMES[skill]),
            rows=(
                guildcorps.Row(
                    "cast",
                    "walk-to-trainer skill:%d learn:%d%s"
                    % (skill, recipe.spell_id, _cap_word(cap)),
                    str(member.map_id or 0),
                    source_for("train", member.name),
                ),
            ),
        )
    return None


def _open_recipe(member, skill):
    """The recipe this member would cast toward `skill`, materials in hand or not.

    It is the one craft.py keeps for the member's skill value (its colour
    band), with a gathered reagent craft_rhythm names: a recipe that needs a
    forge, an anvil or a loom is left to the passes that walk there, and one
    made of crafted intermediates only is left alone. None at the ceiling,
    where a rank comes first.
    """
    value, ceiling = member.skill(skill)
    if ceiling <= 0 or value >= ceiling:
        return None
    recipe = craft.recipe_for(skill, value)
    if recipe is None or (recipe.focus and skill != COOKING):
        return None
    if recipe.spell_id not in AUTO_LEARNED and recipe.spell_id not in member.known:
        return None
    return recipe if craft_rhythm.GATHERED.get(recipe.spell_id) else None


def bought_reagents(spell_id) -> tuple:
    """(entry, per cast) of the vendor reagents a recipe also eats.

    craft_rhythm.GATHERED is the gathered half of a recipe and craft_supply
    the bought half (a vial, a thread, a flux). A cast is asked only when the
    member carries both halves; buying the bought half is craft_supply's walk,
    not this one.
    """
    out = [
        (int(e), int(n))
        for e, _name, _price, n in craft_supply.REAGENTS.get(int(spell_id), ())
    ]
    single = craft_supply.REAGENT.get(int(spell_id))
    if single is not None and all(e != int(single[0]) for e, _n in out):
        out.append((int(single[0]), 1))
    return tuple(out)


def _weave_recipe(member, skill, spell):
    """(recipe, casts) of the earlier rung `spell` of `skill` when this member
    holds it and its materials, else (None, 0)."""
    recipe = next(
        (r for r in craft.RECIPES.get(skill, ()) if r.spell_id == spell), None
    )
    if recipe is None or recipe.focus:
        return None, 0
    if recipe.spell_id not in AUTO_LEARNED and recipe.spell_id not in member.known:
        return None, 0
    needs = [
        (int(r.entry), int(r.per_cast)) for r in craft_rhythm.GATHERED.get(spell, ())
    ] + list(bought_reagents(spell))
    if not needs:
        return None, 0
    casts = min(member.count(entry) // max(1, n) for entry, n in needs)
    return (recipe, min(casts, CRAFT_BATCH)) if casts > 0 else (None, 0)


# THE COOK COOKS THE MEAT IT CARRIES (#761). The ladder routes Charred Wolf
# Meat at 1-49 and Roasted Boar Meat at 50-74, one meat each, but the realm
# grants a point for either from 1 to 85 (SkillLineAbility: learn 1, yellow 45,
# grey 85, the MEASURED_BANDS rows in tests/test_craft.py) and a new cook knows
# both without a trainer. A cook levelling past 20 kills no wolves that drop
# Stringy Wolf Meat, so on 2026-10-27 the Bonkers cook held Cooking 1/75 and
# not one cooking cast was ever written. Each auto-learned rung is castable
# across its whole band, so whichever of the two meats the bags hold is
# cooked, and both are kept from the sale.
COOK_BANDS = {2538: (1, 85), 2540: (1, 85)}


def _open_recipes(member, skill) -> tuple:
    """Every recipe this member may cast toward `skill` now, materials aside.

    The route's own rung first (`_open_recipe`), then for Cooking every other
    known rung whose COOK_BANDS band holds the member's value.
    """
    first = _open_recipe(member, skill)
    out = [first] if first is not None else []
    if skill != COOKING:
        return tuple(out)
    value, ceiling = member.skill(skill)
    if ceiling <= 0 or value >= ceiling:
        return tuple(out)
    for recipe in craft.RECIPES.get(COOKING, ()):
        low, grey = COOK_BANDS.get(recipe.spell_id, (0, 0))
        if recipe in out or not low <= value < grey:
            continue
        if recipe.spell_id not in AUTO_LEARNED and recipe.spell_id not in member.known:
            continue
        if craft_rhythm.GATHERED.get(recipe.spell_id):
            out.append(recipe)
    return tuple(out)


def _craft_recipe(member, skill):
    """(recipe, casts) this member can cast now toward `skill`, or (None, 0)."""
    for recipe in _open_recipes(member, skill):
        made, casts = _recipe_casts(member, skill, recipe)
        if made is not None:
            return made, casts
    return None, 0


def _recipe_casts(member, skill, recipe):
    """(recipe, casts) of one open recipe, or of the earlier rung it eats."""
    fed = craft_rhythm.BOLT_FED.get(recipe.spell_id)
    if fed is not None and member.count(fed[1].entry) < fed[1].per_cast:
        # The rung eats its own earlier output (a Cured Heavy Hide, a Minor
        # Healing Potion): cast that first, as craft_rhythm.errand does.
        return _weave_recipe(member, skill, fed[0])
    needs = [
        (int(r.entry), int(r.per_cast)) for r in craft_rhythm.GATHERED[recipe.spell_id]
    ] + list(bought_reagents(recipe.spell_id))
    casts = min(member.count(entry) // max(1, n) for entry, n in needs)
    return (recipe, min(casts, CRAFT_BATCH)) if casts > 0 else (None, 0)


def craft_entries(member) -> frozenset:
    """The gathered items this member's next casts eat, which it keeps."""
    out = set()
    for skill in CRAFT_SKILLS:
        for recipe in _open_recipes(member, skill):
            out.update(int(r.entry) for r in craft_rhythm.GATHERED[recipe.spell_id])
            fed = craft_rhythm.BOLT_FED.get(recipe.spell_id)
            if fed is not None:
                # What the rung eats of its own earlier output, and what that
                # earlier cast eats, stay in the bags too.
                out.add(int(fed[1].entry))
                out.update(int(r.entry) for r in craft_rhythm.GATHERED.get(fed[0], ()))
    return frozenset(out)


def craft_keep(member) -> dict:
    """entry -> how many of it this member keeps for one batch of its own casts.

    One batch is CRAFT_BATCH casts of each open recipe (#2397): on the dev realm
    on 2026-11-13 a First Aid member kept 26 stacks of Linen Cloth for Linen
    Bandage while the family's crafters sat short of cloth. The rest posts.
    """
    out: dict = {}

    def keep(entry, per_cast):
        units = int(per_cast) * CRAFT_BATCH
        out[int(entry)] = max(out.get(int(entry), 0), units)

    for skill in CRAFT_SKILLS:
        for recipe in _open_recipes(member, skill):
            for r in craft_rhythm.GATHERED[recipe.spell_id]:
                keep(r.entry, r.per_cast)
            fed = craft_rhythm.BOLT_FED.get(recipe.spell_id)
            if fed is not None:
                keep(fed[1].entry, fed[1].per_cast)
                for r in craft_rhythm.GATHERED.get(fed[0], ()):
                    keep(r.entry, r.per_cast)
    return out


def _kept_for_casts(stacks, keep) -> frozenset:
    """The guids of the stacks kept back for one batch: for each entry in
    `keep`, the biggest stacks until they hold the batch."""
    held: dict = {}
    out = set()
    for c in sorted(stacks, key=lambda c: (-int(c.count), int(c.guid))):
        need = keep.get(int(c.entry), 0)
        have = held.get(int(c.entry), 0)
        if need and have < need:
            held[int(c.entry)] = have + int(c.count)
            out.add(int(c.guid))
    return frozenset(out)


def _vendor_offers(spell_id) -> tuple:
    """(entry, name, copper each, per cast) of the vendor half of a recipe."""
    out = [
        (int(e), str(name), int(price), int(n))
        for e, name, price, n in craft_supply.REAGENTS.get(int(spell_id), ())
    ]
    single = craft_supply.REAGENT.get(int(spell_id))
    if single is not None and all(e != int(single[0]) for e, *_rest in out):
        out.append((int(single[0]), str(single[1]), int(single[2]), 1))
    return tuple(out)


def reagent_buy_step(member, cap, stages=None):
    """Walk to a vendor that sells the vendor half of the member's next recipe
    and buy one batch of it, or None (#2398).

    Asked when the member carries the gathered half for a cast and not the
    vendor half: on the dev realm on 2026-11-13 every corps alchemist held
    100+ Peacebloom and Silverleaf at Alchemy 1 with no Empty Vial, and
    nothing bought one. A new craft path, so it reaches the trade's guinea pig
    first (guineapig.VENDOR_REAGENTS); `stages` overrides guineapig.FEATURES.
    """
    for skill in CRAFT_SKILLS:
        if not guineapig.allows(
            guineapig.VENDOR_REAGENTS, skill, member.pig_skills, stages
        ):
            continue
        for recipe in _open_recipes(member, skill):
            gathered = craft_rhythm.GATHERED.get(recipe.spell_id, ())
            if not gathered:
                continue
            casts = min(
                CRAFT_BATCH,
                *(
                    member.count(int(r.entry)) // max(1, int(r.per_cast))
                    for r in gathered
                ),
            )
            if casts <= 0:
                continue
            for entry, name, price, per in _vendor_offers(recipe.spell_id):
                if member.count(entry) >= per:
                    continue
                count = casts * per - member.count(entry)
                if price > 0:
                    count = min(count, int(member.money) // price)
                if count <= 0:
                    continue
                return guildcorps.Step(
                    member.name,
                    "reagent",
                    entry,
                    "%s walks to a vendor to buy %d %s for %s, its %s guinea "
                    "pig trial"
                    % (
                        member.name,
                        count,
                        name,
                        recipe.name,
                        SKILL_NAMES.get(skill, skill),
                    )
                    if skill in member.pig_skills
                    else "%s walks to a vendor to buy %d %s for %s"
                    % (member.name, count, name, recipe.name),
                    rows=(
                        guildcorps.Row(
                            "buy",
                            "entry:%d count:%d max:%d"
                            % (entry, count, guildcorps._ceiling(price * count)),
                            "",
                            source_for("reagent", member.name),
                        ),
                    ),
                    walk=guildcorps.Row(
                        "buy",
                        "walk-to-vendor item:%d%s" % (entry, _cap_word(cap)),
                        "",
                        source_for("reagent-walk", member.name),
                    ),
                )
    return None


def _craft_step(member):
    """Cast what its bags allow, to raise one of its crafting trades (#421).

    Every crafting trade craft.RECIPES covers, First Aid first: Linen Bandage
    takes a Linen Cloth, Bolt of Linen Cloth two, Light Leather three Ruined
    Leather Scraps, Rough Sharpening Stone a Rough Stone. Each grants skill to
    the cast and each is the member's own to make, where it stands. The rows
    are `cast` rows, the verb a player has, and the trade came from a trainer
    that was paid.
    """
    for skill in CRAFT_SKILLS:
        recipe, casts = _craft_recipe(member, skill)
        if recipe is None:
            continue
        return guildcorps.Step(
            member.name,
            "craft",
            recipe.spell_id,
            "%s crafts %d %s to raise its %s"
            % (member.name, casts, recipe.name, SKILL_NAMES.get(skill, skill)),
            rows=(
                *(
                    (
                        guildcorps.Row(
                            "cast",
                            "818",
                            "",
                            source_for("craft", member.name),
                        ),
                    )
                    if skill == COOKING
                    else ()
                ),
                guildcorps.Row(
                    "cast",
                    str(recipe.spell_id),
                    "",
                    source_for("craft", member.name),
                ),
            ),
            repeat=1 if skill == COOKING else casts,
        )
    return None


def _craft_or_room(m, kept, recent, cap, crafters, master):
    """(the craft step, or a make-room step, or None; a note or "") (#2401).

    The core refuses a create-item cast whose product it cannot store
    (Spell::CheckItems answers SPELL_FAILED_DONT_REPORT and tells only a
    client). Read on the dev realm 2026-11-13: every corps crafter whose casts
    came back `the cast did not start and every wall this row can read was
    clear` had no free bag slot, most of them full of the bandages they had
    made. So a member read with no free slot makes room first, through the
    ladder a class quest uses, and the craft comes the pass after. Bags not
    read (free_slots None) keep the old behaviour.
    """
    if m.moving:
        return None, ""
    step = _craft_step(m)
    if step is None or m.free_slots is None or int(m.free_slots) >= 1:
        return step, ""
    said = "%s makes room in its bags (0 free, 1 needed) to craft %s" % (
        m.name,
        _craft_name(step),
    )
    if _cooling(m, ROOM_ACTION, recent):
        return None, ""
    room = _room_ladder(m, said, 1, kept, None, cap, crafters, master)
    if room is None:
        return (
            None,
            "%s has no free bag slot for its %s and nothing it may sell, mail "
            "or destroy" % (m.name, _craft_name(step)),
        )
    return room, ""


def _reagent_or_room(m, kept, recent, cap, crafters, master):
    """The vendor-half buy (reagent_buy_step), or a make-room step first when
    the member has no free bag slot for it, or None (#470).

    A bought stack needs a slot as surely as a crafted one (#2401), and a buy
    with none is refused at the counter. Bags not read (free_slots None) buy
    as before.
    """
    if m.moving:
        return None
    step = reagent_buy_step(m, cap)
    if step is None or m.free_slots is None or int(m.free_slots) >= 1:
        return step
    if _cooling(m, ROOM_ACTION, recent):
        return None
    said = "%s makes room in its bags (0 free, 1 needed) to buy %s" % (
        m.name,
        _reagent_name(step),
    )
    return _room_ladder(m, said, 1, kept, None, cap, crafters, master)


def _reagent_name(step) -> str:
    """The vendor reagent a buy step buys, by name, for a sentence."""
    for offers in craft_supply.REAGENTS.values():
        for entry, name, _price, _n in offers:
            if int(entry) == int(step.key):
                return str(name)
    for entry, name, _price in craft_supply.REAGENT.values():
        if int(entry) == int(step.key):
            return str(name)
    return "item %d" % int(step.key)


def _craft_name(step) -> str:
    """The recipe a craft step casts, by name, for a sentence."""
    for skill in CRAFT_SKILLS:
        for recipe in craft.RECIPES.get(skill, ()):
            if int(recipe.spell_id) == int(step.key):
                return recipe.name
    return "spell %d" % int(step.key)


def _tool_step(member, cap):
    """Buy the tool a held trade cannot work without."""
    for skill in (MINING, SKINNING):
        if not member.holds(skill):
            continue
        entry, name, price = TOOLS[skill]
        if any(member.carries(tool) for tool in TOOL_ENTRIES[skill]):
            continue
        if member.money < price:
            return None, "%s saves for a %s (%dc)" % (member.name, name, price)
        step = guildcorps.Step(
            member.name,
            "tool",
            entry,
            "%s walks to a vendor to buy a %s for its %s"
            % (member.name, name, SKILL_NAMES[skill]),
            rows=(
                guildcorps.Row(
                    "buy",
                    "entry:%d count:1 max:%d" % (entry, price * 2),
                    "",
                    source_for("tool", member.name),
                ),
            ),
            walk=guildcorps.Row(
                "buy",
                "walk-to-vendor item:%d%s" % (entry, _cap_word(cap)),
                "",
                source_for("tool-walk", member.name),
            ),
        )
        return step, ""
    return None, ""


# A GEAR-SHORT MEMBER BUYS WHITES OFF A COUNTER WITH ITS OWN GOLD. On wow-dev
# on 2026-10-03, 113 of 142 guild members wore gear more than six item levels
# under their own level, most of them in five to eight of seventeen slots, so
# guildrun's gear gate kept every guild group out of the dungeons that would
# have geared them. Nothing walked a guild member to a vendor: the family's
# gear errand (gearup) is the family's. This is that errand for one member: the
# vendor gearup.vendor_trip picks from the stock in reach, then every piece
# gearup.plan_vendor_buys would buy there, up to GEAR_BUYS_PER_STEP. A piece
# lands in the bags and the bot's own equip upgrade puts it on.
GEAR_BUYS_PER_STEP = 6

# GEAR HAS ITS OWN ALLOWANCE PER GUILD PER PASS, beside STEPS_PER_GUILD. Measured
# on wow-dev 2026-10-04: the job pass started 4 steps per guild every 15
# minutes, gear steps among the posts, sales and training, and in 8 hours 24
# members got 31 pieces while 119 stayed under guildrun's gear gate. No guild
# group can run until the gate opens, so gear does not queue behind the rest.
GEAR_STEPS_PER_GUILD = 6
# A RANK WALK HAS ITS OWN ALLOWANCE TOO (#1116), for the reason gear has. Read
# on wow-dev 2026-10-18, 18:22Z to 22:15Z, after the tier cap rung (eff63a7)
# put the rank walk first among a member's own rungs: one rank walk in 15
# passes, while 15 trades stood at 75/75 or 150/150 with the rank trainable.
# A train step was counted against STEPS_PER_GUILD, so a guild of 66, planned
# highest level first, spent its 4 on the posts, sales, mail runs and fields
# of the members ahead, and the capped member's walk was refused "waits: 4
# guild job steps per guild per pass" (a note past the 5 a pass logs). A rank
# is bought once per tier, so a walk to buy it does not crowd the realm.
TRAIN_STEPS_PER_GUILD = 6
# A gear step that bought something may follow on the next pass; only a failed
# one waits the full COOLDOWN_MINUTES["gear"].
GEAR_SUCCESS_COOLDOWN_MINUTES = 15

# How far a guild member may be sent for gear. Wider than the family's
# VENDOR_TRIP_MAX_YARDS because a guild walk that cannot go straight goes by
# the travel survey (quadseven/mod-overseer#830).
GUILD_GEAR_VENDOR_YARDS = 1500.0


# The lowest level a guild group may enter any door at (Ragefire Chasm and
# the Deadmines' floors, guildrun.LEVEL_MARGIN 0). A member below it fits no
# door yet, so gear that lifts it over guildrun's gate seats nobody today.
GUILD_DOOR_FLOOR = 15


def shield_aware(member, character):
    """`character` with `shield_carried` set when the member holds a shield in
    its bags: the module's equip drive wears that one, so none is bought."""
    if not character or not character.get("shield_tank"):
        return character
    carried = any(
        int(c.item_class) == ARMOR and int(c.subclass) == 6
        for c in (member.carried or ())
    )
    return dict(character, shield_carried=carried)


def gear_reads(members, facts, offsets, limit):
    """(names to read this pass, next offsets) for the guild gear step.

    `members` are the candidates (natural, online, out of combat, placed, off
    the gear cooldown) and `facts` their gearup facts by name. A member is
    needy when it is short of gear or wears stale gear; the needy are read
    door-fitting first (tiered_reads).
    """
    needy = [
        m
        for m in members
        if facts.get(m.name) and _gear_wanted(shield_aware(m, facts[m.name]))
    ]
    doorable = [m.name for m in needy if m.level >= GUILD_DOOR_FLOOR]
    others = [m.name for m in needy if m.level < GUILD_DOOR_FLOOR]
    return tiered_reads(doorable, others, offsets, limit)


def _gear_wanted(character) -> bool:
    return (
        gearup.gear_short(character)
        or gearup.stale_gear(character)
        or gearup.shield_short(character)
    )


def tiered_reads(doorable, others, offsets, limit):
    """(names to read, next offsets): members who fit a door first.

    On wow-dev on 2026-10-04 the gate passed 12 members at levels 10 to 14,
    who fit no door, and 4 at 15 to 19, while 67 members at 15 to 19 waited
    their turn behind them. `doorable` rotate among themselves for every read
    they can fill; the reads left over rotate through `others`. `offsets` is
    (doorable offset, others offset).
    """
    first, next_first = rotate_reads(doorable, offsets[0], limit)
    rest_limit = max(0, limit - len(first))
    rest, next_rest = rotate_reads(others, offsets[1], rest_limit)
    return first + rest, (next_first, next_rest if rest else offsets[1])


def rotate_reads(names, offset, limit):
    """(the names to read this pass, the offset for the next pass).

    The vendor stock reads are bounded per pass. Taken from the front of the
    list every time, the same members held every slot: a member with no
    vendor in reach is never given a step, so it never cools down, and on
    wow-dev on 2026-10-03 the same three filled the pass while over a hundred
    stale members were never looked at. A rolling window reaches all of them.
    """
    names = list(names)
    if not names or limit <= 0:
        return [], 0
    if len(names) <= limit:
        return names, 0
    start = offset % len(names)
    chosen = (names[start:] + names[:start])[:limit]
    return chosen, (start + limit) % len(names)


def rotation_start(now, limit, cycle_seconds) -> int:
    """Where a read rotation starts when the process holds no place for it.

    The place lives in memory and the bridge restarts with every deploy, after
    a few passes. Started at the front each time, the rotation never reached
    the members at the end of the list (test_supply_rotation_start). The clock
    moves one window a cycle, so a restart goes on about where the last
    process was.
    """
    if cycle_seconds <= 0:
        return 0
    return int(now // cycle_seconds) * limit


def supply_healers(members) -> tuple:
    """(raid seats, others, raid seats that drink): the names of the healers
    among `members`, then of the approved seats a raid waits for just as long. A
    group waits for its healer's mana before every pull, so their food vendor
    reads go first (test_supply_healers_first)."""
    healers = [
        m
        for m in members
        if raidroles.fits_seat(m.class_id, m.tree, raidroles.SEAT_HEALER)
    ]
    return (
        tuple(m.name for m in healers if m.role == RAIDER),
        tuple(m.name for m in healers if m.role != RAIDER),
        tuple(m.name for m in members if restsupply.raid_drinker(m)),
    )


def supply_reads(names, looped, offset, limit, healers=()):
    """(the food vendor reads this pass, the offset for the next pass): the
    members in a death loop (`looped`) first, then rotate_reads over the rest
    for the reads left. More loopers than reads rotate among themselves.
    `healers` (supply_healers) come between the two, group by group, for at
    most half the reads; they take turns, since one with no vendor in reach
    would hold its read for good.

    A member in a death loop with no food dies again before the rotation (12
    reads a pass over about 120 hungry members) comes back to it, and a read
    only buys food while a vendor stands in reach, as it does in town just
    after the loop's hearth (test_death_loop_food_first)."""
    names = list(names)
    first = [n for n in names if n in looped]
    if len(first) >= limit:
        return rotate_reads(first, offset, limit)
    room = min(limit // 2, limit - len(first))
    for group in healers:
        waiting = [n for n in names if n in group and n not in first]
        chosen, _ = rotate_reads(waiting, offset, room)
        first += chosen
        room -= len(chosen)
    rest, offset = rotate_reads(
        [n for n in names if n not in first], offset, limit - len(first)
    )
    return first + rest, offset


def friendly_vendor_rows(member, vendor_rows) -> list:
    """The rows of vendors whose faction will deal with this member.

    The module walks only to a vendor whose faction lets it serve the
    character, and refuses the row otherwise ("no vendor on this map sells
    that item to this character"). On wow-dev on 2026-10-03 an Alliance
    member's first guild gear walk named Varia Hardhide, whose faction is
    hostile to the Alliance. A row whose faction template is unread
    (`enemy_group` None; the dbc table is partial) is kept for the module to
    judge.
    """
    return situation.friendly_rows(vendor_rows, member.race)


def vendor_judge(member, protected=frozenset()) -> vendorsale.Judge:
    """What this member's sales are judged against (vendorsale.py): its level,
    its worn gear, its guild's reserved materials, and what is never sold here:
    the trades' tools, a Soul Shard, what a maintenance member's own next casts
    eat, and `protected` (a class quest's items, from the make-room step)."""
    guard = {e for tools in TOOL_ENTRIES.values() for e in tools} | {SOUL_SHARD}
    if member.role == MAINTENANCE:
        guard |= craft_entries(member)
    if member.reagent_entries:
        guard |= frozenset(int(e) for e in member.reagent_entries)
    return vendorsale.Judge(
        level=int(member.level),
        worn=member.worn,
        reserved=member.reserved,
        protected=frozenset(guard) | frozenset(protected),
        trades=(
            frozenset(int(s) for s in member.skills if member.holds(s))
            if member.skills_read
            else None
        ),
        tight=member.free_slots is not None and int(member.free_slots) <= 1,
    )


# THE GUILD LOOT POLICY'S READ OF ONE PLAN PASS (#1592): holder name -> the
# guids of the carried stacks a `sell` row may be written for. The bridge reads
# it with the policy the row writer asks (bridge._guild_sale_policy) before the
# plan runs, and `sale_policy` holds it for the plan alone, because the plan is
# synchronous and reads no database. A member the read does not name is
# planned as before.
_SALE_POLICY: dict = {}


@contextlib.contextmanager
def sale_policy(allowed_by_holder):
    """Hold the loot policy's read of this pass for the plan inside the block."""
    global _SALE_POLICY
    held, _SALE_POLICY = _SALE_POLICY, dict(allowed_by_holder or {})
    try:
        yield
    finally:
        _SALE_POLICY = held


# A member whose bags stand at or under this many free slots is judged by the
# sale policy's read: the sales that matter to it are the ones for room.
SALE_POLICY_FREE_SLOTS = 8


def sale_candidates(member) -> tuple:
    """The stacks whose `sell` row the loot policy must be asked about before
    the plan lists them: priced gray and common stacks the member carries, and
    every stack its raid seat's item plan sells (lootpolicy.decide files each
    uncommon or better item under another route, so only the plan's own sales
    can name one), and the member's own bound green and blue gear its item plan
    does not keep: since #4204 the policy sells a bound piece its holder will
    never use, and boundgear.kept holds what the policy cannot judge. Empty
    for a member whose bags are not tight."""
    free = member.free_slots
    if free is None or not (
        loot_room_short(member) or int(free) <= SALE_POLICY_FREE_SLOTS
    ):
        return ()
    own = [
        c
        for c in (member.carried or ())
        if int(c.quality) <= lootpolicy.COMMON and int(c.sell_price) > 0
    ]
    own += [
        c
        for c in (member.carried or ())
        if bound_gear(c) and int(c.guid) in member.plan_lets_go
    ]
    have = {int(c.guid) for c in own}
    own += [
        c
        for c in (member.plan_sales or ())
        if int(c.sell_price) > 0 and int(c.guid) not in have
    ]
    return tuple(own)


def bound_gear(stack) -> bool:
    """A bound green or blue piece, sold only when the read names it (#1592)."""
    return boundgear.candidate(
        stack.bound, stack.item_class, stack.quality, stack.sell_price
    )


def policy_allows(member, stack) -> bool:
    """Whether the policy's read of this pass lets a sell row go for `stack`.
    For a member the read does not name, every stack but bound gear."""
    allowed = _SALE_POLICY.get(member.name)
    if allowed is None:
        return not bound_gear(stack)
    return int(stack.guid) in allowed


def vendor_stacks(
    member, kept, protected=frozenset(), allow=None, most=MAX_SALES
) -> list:
    """The stacks this member sells at the counter, priciest first, at most
    `most` (None: all): every one vendorsale lets go that overseer_keep does
    not hold.

    `allow(stack)`, when given, is asked before the MAX_SALES cut: a stack it
    refuses is left out, so the cut keeps the stacks a sell row can be written
    for (questers.sell_step passes the guild loot policy, #1813).

    PLANS ONLY WHAT THE LOOT POLICY LETS GO (#1592). Every sell row passes the
    guild loot policy (#2723) and the first row it refuses ends the step, so a
    pricier uncommon gem or green piece in front of the white goods meant a
    walk that arrived and sold nothing: in the 71 hours to 2026-12-01 15:40Z
    the guild members' make-room, sale and seat sale walks arrived 630 times
    and wrote 4 sell rows. When the pass holds the policy's read of this
    member (`sale_policy`), a stack it does not list is left out before the
    cut, for every caller that passes no `allow` of its own."""
    if allow is None:
        allow = functools.partial(policy_allows, member)
    judge = vendor_judge(member, protected)
    second_best = vendorsale.redundant_upgrades(member.carried, judge)
    second_best |= vendorsale.cloth_overflow(member.carried, judge)
    own = [
        c
        for c in (member.carried or ())
        if (vendorsale.sells(c, judge) or int(c.guid) in second_best)
        and not _kept(member.name, c, kept)
        and int(c.guid) not in member.swapped_out
    ]
    # A raid seat's item plan sales (#2609) go over the same counter, once.
    have = {int(c.guid) for c in own}
    own += [
        c
        for c in (member.plan_sales or ())
        if int(c.guid) not in have
        and int(c.entry) not in protected
        and not _kept(member.name, c, kept)
        and int(c.guid) not in member.swapped_out
    ]
    if allow is not None:
        own = [c for c in own if allow(c)]
    return sorted(
        own,
        key=lambda c: (-int(c.sell_price) * int(c.count), int(c.guid)),
    )[:most]


def _junk(member, kept) -> list:
    """The stacks junk_sales sells, priciest first (vendor_stacks)."""
    return vendor_stacks(member, kept)


def junk_value(member, kept) -> int:
    """Copper the junk junk_sales sells brings at the counter."""
    return sum(int(c.sell_price) * int(c.count) for c in _junk(member, kept))


def junk_sales(member, kept, action="gear") -> tuple:
    """The sell rows a gear step opens with: room first.

    The junk the member carries is sold at the same counter before the buys.
    On wow-dev on 2026-10-04 three of four guild members who reached their
    vendor were refused every piece with "bags cannot take the item". Never a
    stack reserved in overseer_keep, and at most MAX_SALES.
    """
    return tuple(
        guildcorps.Row(
            "sell", "guid:%d" % int(c.guid), "", source_for(action, member.name)
        )
        for c in _junk(member, kept)
    )


def sale_spares_step(step, row) -> bool:
    """Whether a sell row that was not served leaves the rest of `step` to run.

    A supply trip and a class reagent trip (#2622) sell junk first to make
    room, then buy. The guild loot policy refuses a sell row for any stack it
    files for a route other than the vendor, and a refused row is not written
    at all; if that ended the step, the walk to the vendor would arrive and
    nothing would be bought. The sale is only room-making: a buy that finds no
    room is refused by the world itself. Every other step keeps its rule that a
    row which fails ends it."""
    return step.action in _SALE_SPARED_ACTIONS and row.kind == "sell"


# The steps whose sell rows only make room for the buys behind them.
_SALE_SPARED_ACTIONS = frozenset({restsupply.ACTION, classreagents.ACTION})


def sale_notes(stacks) -> tuple:
    """One vendorsale.Sale per stack sold on a `guid:<n>` row, for the step's
    `sales`: what the bridge names when the world delivers each row (#1592)."""
    return tuple(vendorsale.sale_of("guid:%d" % int(c.guid), c) for c in stacks)


def junk_notes(member, kept) -> tuple:
    """The Sales of the rows junk_sales writes, in the same order."""
    return sale_notes(_junk(member, kept))


def spendable(member, kind, copper) -> int:
    """Copper of `copper` (the purse and what its sales bring) that `kind` may
    spend under the member's purchase order (purse.py): everything above what
    is kept for the wants ahead of it. No order read: all of it, as before."""
    order = member.purse
    if order is None:
        return max(0, int(copper))
    if kind == purse.FOOD and order.hungry:
        return max(0, int(copper))
    return max(0, int(copper) - order.held_before(kind))


RIDING_ACTION = "riding"

# The exact refusal text for "no trainer on this map will teach this
# character that skill" (from mod-overseer fixtures/walk_refusals.json).
# Non-retryable: the member must move to a different map before trying again.
NO_TRAINER_ON_MAP_REFUSAL = (
    "no trainer on this map will teach this character that skill"
)


def _no_trainer_refusal(name: str, skill_id: int, recent) -> bool:
    return any(
        r.name == name
        and r.action in ("train", RIDING_ACTION)
        and r.skill_id == skill_id
        and r.refusal == NO_TRAINER_ON_MAP_REFUSAL
        for r in recent or ()
    )


def _stranded_by_no_trainer(
    name: str, skill_id: int, current_map_id: int | None, recent
) -> bool:
    """Whether the member's refused trainer walk still has the same map."""
    if current_map_id is None or not current_map_id:
        return False
    return any(
        r.name == name
        and r.action in ("train", RIDING_ACTION)
        and r.skill_id == skill_id
        and r.refusal == NO_TRAINER_ON_MAP_REFUSAL
        and r.map_id == current_map_id
        for r in recent or ()
    )


# HOW FAR BACK A NO-TRAINER REFUSAL IS READ (#1453). The job's recent rows
# are one day deep, so a member stranded on a map with no trainer for its
# skill was walked again and refused again every 24 hours: Brug, on the death
# knight start map, was refused once a day for each of four skills from
# 2026-11-03 to 2026-11-07. The refusal is not retryable on that map, so it is
# read this far back and kept for as long as the member is still on it.
NO_TRAINER_READ_DAYS = 30


def still_stranded(rows, map_id_by_name: dict[str, int]) -> tuple:
    """The no-trainer refusals among `rows` (older than the recent read) whose
    member still stands on the map the walk was refused on, as Recent rows.

    A member that has left the map is not held by them, and neither is any
    other refusal, so the cooldowns and backoffs read from the recent rows
    are what they were."""
    return tuple(
        r
        for r in recent_from_rows(rows, map_id_by_name)
        if r.action in ("train", RIDING_ACTION)
        and r.refusal == NO_TRAINER_ON_MAP_REFUSAL
        and r.map_id
        and map_id_by_name.get(r.name) == r.map_id
    )


def riding_step(m, recent):
    """(step or None, a note): a member whose purchase order reaches riding
    and whose purse covers it after its class spells walks to a riding
    trainer, where the module buys the rank through the core's
    Trainer::TeachSpell with the member's own gold. The row is the trade
    walk's, `walk-to-trainer skill:762 learn:<rank>`: Riding is not a
    profession, so the module offers it as a named spell on the riding
    trainer's 762 line (its TrainerOffers), not as a profession rank. Never
    while offline, dead or fighting, and once per COOLDOWN_MINUTES["riding"]."""
    order = m.purse
    want = order.want(purse.RIDING) if order is not None else None
    if want is None or not m.eligible:
        return None, ""
    if not order.affords(purse.RIDING):
        return (
            None,
            "%s saves for %s (%s, after %s kept for its class spells; it holds %s)"
            % (
                m.name,
                want.what,
                purse.money(want.copper),
                purse.money(order.held_before(purse.RIDING)),
                purse.money(order.money),
            ),
        )
    if not m.online or not m.alive or m.in_combat:
        return None, ""
    if _stranded_by_no_trainer(m.name, purse.RIDING_SKILL, m.map_id, recent):
        return (
            None,
            "%s waits on the map change before walking to a riding trainer" % m.name,
        )
    if _cooling(m, RIDING_ACTION, recent) and not _no_trainer_refusal(
        m.name, purse.RIDING_SKILL, recent
    ):
        return None, ""
    said = "%s walks to a riding trainer to buy %s for %s of its own" % (
        m.name,
        want.what,
        purse.money(want.copper),
    )
    return (
        guildcorps.Step(
            m.name,
            RIDING_ACTION,
            purse.RIDING_SKILL,
            said,
            rows=(
                guildcorps.Row(
                    "cast",
                    "walk-to-trainer skill:%d learn:%d%s"
                    % (
                        purse.RIDING_SKILL,
                        want.spell,
                        _cap_word(guildroute.FAR_WALK_YARDS),
                    ),
                    str(m.map_id or 0),
                    source_for(RIDING_ACTION, m.name),
                ),
            ),
        ),
        "",
    )


# A FAMILY MEMBER KEEPS A FLOAT BEYOND THE FEE (ticket 2625). Read on the dev
# realm on 2026-11-15: 9 of the 10 level 60 family members held no Riding though
# each carried over 4 gold. A roster family member has no purchase order (purse.py
# is laid on guild members off the roster), so this step reads the rank from its
# level and Riding ceiling and the fee from purse.RIDING_RANKS (the trainer's own
# rows, checked against the dev world on that day), and leaves the member this
# much over the fee for repairs and food.
FAMILY_RIDING_FLOAT = 10000


# WHICH HOLD STOPS THE FAMILY RIDING ERRAND (ticket 3208). Nine of ten level 60
# family members still held no Riding and nobody could say which hold decided
# it. The names are a closed set; `family_riding_hold` returns exactly one and
# decides nothing: `riding_due_skill` and learnaim keep their own rules.
RIDING_HOLDS = (
    "not_family_or_ineligible",
    "riding_not_due",
    "saving_for_fee",
    "offline",
    "dead",
    "in_combat",
    "following",
    "unread_ground",
    "no_trainer_on_map",
    "cooldown",
    "learn_errand",
)

# Holds named by the planner, outside the riding due rule.
PLANNER_RIDING_HOLDS = ("family_switch_off", "class_step_first", "gap_hold", "refused")


def family_riding_hold(m, recent) -> str:
    """The one name in RIDING_HOLDS that decides the riding learn errand for m."""
    if m.role != FAMILY or not m.eligible:
        return "not_family_or_ineligible"
    rank = purse.riding_due(m.level, m.skill(purse.RIDING_SKILL)[1])
    if rank is None:
        return "riding_not_due"
    if int(m.money or 0) < rank.cost + FAMILY_RIDING_FLOAT:
        return "saving_for_fee"
    if not m.online:
        return "offline"
    if not m.alive:
        return "dead"
    if m.in_combat:
        return "in_combat"
    if getattr(m, "follows", False):
        return "following"
    if m.map_id is None or m.x is None or m.y is None:
        return "unread_ground"
    if _stranded_by_no_trainer(m.name, purse.RIDING_SKILL, m.map_id, recent):
        return "no_trainer_on_map"
    if _cooling(m, RIDING_ACTION, recent):
        return "cooldown"
    return "learn_errand"


_riding_hold_logged: dict = {}


def log_riding_hold(m, hold: str) -> None:
    """One log line when a level 60 family member with no Riding changes hold;
    silent while the hold stays the same pass after pass."""
    if m.role != FAMILY:
        return
    try:
        wants = m.level >= 60 and not m.skill(purse.RIDING_SKILL)[1]
    except Exception:
        return
    if not wants:
        _riding_hold_logged.pop(m.name, None)
        return
    if _riding_hold_logged.get(m.name) == hold:
        return
    _riding_hold_logged[m.name] = hold
    log.info(
        "family riding: %s level %s has no Riding; hold: %s", m.name, m.level, hold
    )


def riding_due_skill(level, money, skills):
    """(RIDING_SKILL,) when the next riding rank is due and the purse covers
    the family float over its fee, else () (#3727).

    A roster family member's rank is bought through the roster learn errand
    (overseer_roster.learn_skill, learnaim.py), never through a
    `walk-to-trainer` cast row: mod-overseer's MailWalkGate refuses that
    walk for any roster character. bridge._ranks_due appends this skill to
    the member's due ranks when it answers. `skills` is
    {skill id: (value, max)}; a member with no Riding row reads ceiling 0.
    """
    ceiling = (skills or {}).get(purse.RIDING_SKILL, (0, 0))[1]
    rank = purse.riding_due(level, ceiling)
    if rank is None or int(money or 0) < rank.cost + FAMILY_RIDING_FLOAT:
        return ()
    return (purse.RIDING_SKILL,)


def family_mount_step(m, facts, recent, kept=None, book=None, crafters=None, master=""):
    """Plan the mount of an idle roster member (#2642): one it carries is used,
    and one is bought where it stands beside a seller.

    The purchase decision keeps `FAMILY_RIDING_FLOAT` over the price. The module
    refuses every walk-to-vendor for a roster character ("aim it through
    travel_npc"), so a step that needs one, and the make-room step before it, is
    a note and never a row."""
    if m.role != FAMILY or not m.eligible:
        return None, ""
    if not m.online or not m.alive or m.in_combat:
        return None, ""
    if m.map_id is None or m.x is None or m.y is None:
        return None, ""
    if m.purse is None:
        order = purse.Order(
            m.name,
            m.level,
            int(m.money or 0),
            (purse.Want(purse.SPELLS, FAMILY_RIDING_FLOAT, "float"),),
        )
        m = replace(m, purse=order)
    step, note = mount_step(
        m,
        facts,
        recent,
        familyclass.WALK_YARDS,
        kept=kept,
        book=book,
        crafters=crafters,
        master=master,
    )
    if step is None or (step.action == mountbuy.ACTION and step.walk is None):
        return step, note
    if mount_decision(m, facts).beside:
        why = "it stands beside the seller and no bag slot is free"
    elif getattr(m, "follows", False):
        why = (
            "it follows its head, and the module walks no roster character to a vendor"
        )
    else:
        why = "the module walks no roster character to a vendor"
    return None, "%s waits to buy a mount: %s" % (m.name, why)


def _newest_buy(name, action, recent):
    """The member's newest buy row of `action` (not its walk), or None."""
    buys = [
        r
        for r in recent or ()
        if r.name == name
        and r.action == action
        and not r.walk
        and str(r.command or "").startswith("entry:")
    ]
    if not buys:
        return None
    return min(buys, key=lambda r: (int(r.age_minutes), -int(r.row_id)))


def buy_refused_for_bags(name, action, recent) -> bool:
    """Whether the member's newest buy of `action` (not its walk) came back
    mountbuy.BAGS_FULL_REASON."""
    newest = _newest_buy(name, action, recent)
    if newest is None:
        return False
    reason = mountbuy.BAGS_FULL_REASON
    return reason in (newest.refusal, newest.reason) or reason in str(
        newest.result or ""
    )


def buy_room_short(m, action, recent) -> bool:
    """Whether a vendor buy of `action` has no bag slot to land in: the bags
    read full, or the last such buy was refused for full bags and no free slot
    has been read since (#1593, #1455)."""
    if m.free_slots is not None and int(m.free_slots) >= 1:
        return False
    return m.free_slots is not None or buy_refused_for_bags(m.name, action, recent)


def _buy_room(m, action, item, recent, cap, kept, book, crafters, master):
    """(room step or None, a note) for a member whose vendor buy of `action`
    (mount_step, _pvp_room) has no bag slot for `item`: one make-room step
    (_room_ladder) before the vendor walk, or the walk held with the reason.

    The same per-state cap as equip_room_step (#1607): the bags' state is the
    one the newest buy was refused in, so ROOM_STEPS_PER_STATE make-room steps
    since that refusal with the walk still held mean they gained no slot, and
    no more are taken until a free slot is read or the refusal ages out. The
    note says so once, in place of another sale, post or destroy."""
    said = "%s makes room in its bags (%s free, 1 needed) for %s" % (
        m.name,
        "none" if m.free_slots is None else int(m.free_slots),
        item,
    )
    refused = (
        _newest_buy(m.name, action, recent)
        if buy_refused_for_bags(m.name, action, recent)
        else None
    )
    if (
        refused is not None
        and _room_steps_since(m, recent, refused.age_minutes) >= ROOM_STEPS_PER_STATE
    ):
        return None, (
            "%s made room %d time(s) for %s since its buy was refused for full "
            "bags and has read no free slot; no more until its bags change"
            % (m.name, ROOM_STEPS_PER_STATE, item)
        )
    if not _cooling(m, ROOM_ACTION, recent):
        step = _room_ladder(m, said, 1, kept, book, cap, crafters, master)
        if step is not None:
            return step, ""
        return None, (
            "%s holds its %s walk: its bags have no free slot for %s and "
            "nothing it may sell, mail or destroy" % (m.name, action, item)
        )
    return None, (
        "%s holds its %s walk until a bag slot is free for %s" % (m.name, action, item)
    )


def mount_decision(m, facts):
    """mountbuy.decide for this member, on its own facts."""
    order = m.purse
    return mountbuy.decide(
        m.name,
        m.level,
        m.class_id,
        m.race,
        m.skill(purse.RIDING_SKILL),
        m.money,
        order.held_before(purse.RIDING) if order is not None else 0,
        m.map_id,
        tuple((c.entry, c.item_class, c.subclass) for c in m.carried),
        facts,
        x=m.x,
        y=m.y,
    )


def mount_step(m, facts, recent, cap, kept=None, book=None, crafters=None, master=""):
    """(step or None, a note): a member with Apprentice Riding and no mount
    walks to a mount vendor of its side, unless it stands beside one, buys the
    best mount it can ride with its own gold above its class spell reserve, and
    uses the item to learn the mount (mountbuy.decide, #779). A member carrying
    an unused mount item only uses it. `facts` is a mountbuy.Facts, None for a
    member the bridge did not read. Never while offline, dead or fighting, and
    once per COOLDOWN_MINUTES[mountbuy.ACTION]. With no bag slot for the item
    (buy_room_short, #1593) it makes room first or holds the walk."""
    if facts is None:
        return None, ""
    decision = mount_decision(m, facts)
    if not decision.kind:
        return None, decision.why
    if not m.online or not m.alive or m.in_combat:
        return None, ""
    if _cooling(m, mountbuy.ACTION, recent):
        return None, ""
    offer = decision.offer
    use = guildcorps.Row(
        "cast",
        recipebook.use_command(entry=int(offer.entry)),
        "",
        source_for(mountbuy.ACTION, m.name),
    )
    if decision.kind == mountbuy.USE:
        said = "%s learns the mount it carries (item %d)" % (m.name, offer.entry)
        return guildcorps.Step(
            m.name, mountbuy.ACTION, int(offer.entry), said, rows=(use,)
        ), ""
    if buy_room_short(m, mountbuy.ACTION, recent):
        item = offer.name or "item %d" % offer.entry
        return _buy_room(
            m, mountbuy.ACTION, item, recent, cap, kept, book, crafters, master
        )
    own = offer.vendor == mountbuy.MOUNT_VENDORS.get(int(m.race or 0))
    vendor = "its race's mount vendor" if own else "a mount vendor of its side"
    if decision.beside:
        vendor += " beside it"
    said = "%s %s %s to buy %s for %s of its own" % (
        m.name,
        "turns to" if decision.beside else "walks to",
        vendor,
        offer.name or "item %d" % offer.entry,
        purse.money(offer.price),
    )
    return (
        guildcorps.Step(
            m.name,
            mountbuy.ACTION,
            int(offer.entry),
            said,
            rows=(
                guildcorps.Row(
                    "buy",
                    "entry:%d count:1 max:%d" % (offer.entry, offer.price),
                    "",
                    source_for(mountbuy.ACTION, m.name),
                ),
                use,
            ),
            walk=None
            if decision.beside
            else guildcorps.Row(
                "buy",
                "walk-to-vendor item:%d%s" % (offer.entry, _cap_word(cap)),
                "",
                source_for(mountbuy.ACTION + "-walk", m.name),
            ),
        ),
        "",
    )


WEAPON_ACTION = "weapon"
# The crossing to a weapon master across the water (weaponskill.choose_far_master):
# its row shares every crossing's clock and walls (CROSS_ACTIONS).
WEAPON_CROSS_ACTION = WEAPON_ACTION + "-cross"
# The walk ends this near the weapon master's spawn: the module's train-weapon
# looks for a trainer it can talk to from where the member stands.
WEAPON_MASTER_NEAR_YARDS = 3


def weapon_candidate(m, recent) -> bool:
    """Is this member worth a weapon skill read this pass: in the world, alive,
    out of combat, placed, off the weapon cooldown, and carrying a weapon its
    class could learn (weaponskill.may_need)."""
    if not (m.online and m.alive and not m.in_combat):
        return False
    if m.map_id is None or m.x is None or m.y is None:
        return False
    if _cooling(m, WEAPON_ACTION, recent):
        return False
    return weaponskill.may_need(m.class_id, m.level, m.carried)


def weapon_purse(m, need) -> int:
    """Copper this member may spend on a weapon skill: what its purchase order
    leaves for gear (purse.py), or its whole purse when the weapon fills an
    empty slot, as an empty main hand is the family's critical weapon errand
    (bridge._critical_weapon_intent_option): a member with nothing in the slot
    fights without the weapon it already owns."""
    if need.fills_empty:
        return max(0, int(m.money))
    return spendable(m, purse.GEAR, m.money)


def weapon_step(m, offer, recent, cap):
    """(step or None, a note): a guild member carrying a weapon it has no skill
    for walks to a weapon master of its own side and buys the skill with its
    own gold (`train-weapon`, quadseven/mod-overseer's DoTrainWeapon through
    the core's Trainer::TeachSpell). The guild equip pass puts the weapon on
    once the skill reads learned. `offer` is a weaponskill.Offer, None for a
    member the bridge did not read."""
    if offer is None or not m.online or not m.alive or m.in_combat:
        return None, ""
    if _cooling(m, WEAPON_ACTION, recent):
        return None, ""
    need = offer.need
    if not offer.spawn:
        return None, (
            "%s carries %s (%s) and has no skill %d for it; no weapon master of "
            "its side on this map or across the water teaches it"
            % (m.name, need.item, need.why, need.skill)
        )
    if weapon_purse(m, need) < int(offer.cost):
        return None, "%s saves for skill %d (%s) to wield %s; it may spend %s" % (
            m.name,
            need.skill,
            purse.money(offer.cost),
            need.item,
            purse.money(weapon_purse(m, need)),
        )
    if m.map_id is not None and int(offer.map_id) != int(m.map_id):
        return weapon_cross_step(m, offer, recent)
    if m.map_id is not None and weaponskill.ground_of(
        m.map_id, m.x, m.y
    ) != weaponskill.ground_of(offer.map_id, offer.x, offer.y):
        return weapon_island_step(m, offer, recent)
    said = "%s walks to %s to buy skill %d for %s of its own, to wield %s (%s)" % (
        m.name,
        offer.master or "a weapon master",
        need.skill,
        purse.money(offer.cost),
        need.item,
        need.why,
    )
    spot = Spot(
        "creature",
        offer.spawn,
        offer.map_id,
        offer.x,
        offer.y,
        offer.master,
        near=WEAPON_MASTER_NEAR_YARDS,
    )
    step = guildcorps.Step(
        m.name,
        WEAPON_ACTION,
        int(need.skill),
        said,
        rows=(
            guildcorps.Row(
                "cast",
                need.train_command,
                str(int(need.entry)),
                source_for(WEAPON_ACTION, m.name),
            ),
        ),
        walk=guildcorps.Row(
            "job",
            spot.command + _cap_word(cap),
            "",
            source_for(WEAPON_ACTION + "-walk", m.name),
        ),
        goal=offer.master or "the weapon master",
    )
    return step, ""


def _crossed_to(r, map_id) -> bool:
    """A crossing row that asked for `map_id` and was not refused. Map 0 is a
    map: a `cross-to-map map:0` row is a crossing by its verb (class_walls)."""
    if r.refusal or int(r.dest) != int(map_id):
        return False
    return bool(r.dest) or classquest.is_cross_row(r.command)


def weapon_cross_back(m, to_map, recent) -> str:
    """Why the weapon crossing to `to_map` waits, "" when it may go.

    THE LEVEL CROSSING COMES FIRST (#1585). The weapon step is asked ahead of
    the level step, and the two share one crossing clock (crossing_cooling)
    but not one destination. A member the weapon step crossed to a master it
    did not reach is on the weapon cooldown once the walk ends, so the level
    step may cross it back to its hub; once the shared clock runs out the
    weapon step would cross it over again, and so on each time the clock ran
    out. So, inside the recent rows' day, the weapon step does not cross a
    member away from a map the level step crossed it to, and does not cross
    a member to a map it already crossed to for a weapon master and came back
    from. Either way the member crosses for a weapon master at most once a
    day, and a level crossing is never undone by one."""
    here = m.map_id
    for r in recent or ():
        if r.name != m.name:
            continue
        if (
            r.action == guildlevel.CROSS_ACTION
            and here is not None
            and _crossed_to(r, here)
        ):
            return "its level crossing brought it here in the last day"
        if r.action == WEAPON_CROSS_ACTION and _crossed_to(r, to_map):
            return "it crossed there for a weapon master in the last day and is back"
    return ""


def weapon_cross_step(m, offer, recent):
    """(step or None, a note) for a far weapon master (#793): one
    `cross-to-map map:<id>` row, no walk, as the level step crosses
    (level_cross_step). Once the member stands on that map, the next pass finds
    the master there and walks to it. Held with no row while its last crossing
    is young (crossing_cooling); a crossing the module refused for good
    (class_walls) is named and not asked."""
    need, to_map = offer.need, int(offer.map_id)
    where = classquest.CONTINENTS.get(to_map, "map %d" % to_map)
    wall = crossing_walls(m, recent).get(to_map)
    if wall:
        return None, (
            "%s carries %s (%s) and has no skill %d for it; %s teaches it on %s, "
            "and the module will not cross it there (%s)"
            % (
                m.name,
                need.item,
                need.why,
                need.skill,
                offer.master or "a weapon master",
                where,
                wall,
            )
        )
    if crossing_cooling(m.name, recent):
        return None, ""
    back = weapon_cross_back(m, to_map, recent)
    if back:
        return None, (
            "%s carries %s (%s) and has no skill %d for it; %s teaches it on %s, "
            "and it does not cross there now: %s"
            % (
                m.name,
                need.item,
                need.why,
                need.skill,
                offer.master or "a weapon master",
                where,
                back,
            )
        )
    said = (
        "%s crosses to %s by its faction's boat or zeppelin to buy skill %d at %s "
        "for %s of its own, to wield %s (%s)"
        % (
            m.name,
            where,
            need.skill,
            offer.master or "a weapon master",
            purse.money(offer.cost),
            need.item,
            need.why,
        )
    )
    step = guildcorps.Step(
        m.name,
        WEAPON_ACTION,
        int(need.skill),
        said,
        rows=(
            guildcorps.Row(
                "job",
                classquest.cross_command(to_map),
                "",
                source_for(WEAPON_CROSS_ACTION, m.name),
            ),
        ),
        goal=where,
    )
    return step, ""


def weapon_island_step(m, offer, recent):
    """(step or a reason) to ride on the same map to an island weapon master.

    The module chooses and validates the boat and berth from the master's
    actual position. One ride row is written at a time, shares the crossing
    clock, and a hard route refusal becomes an actionable wall.
    """
    to_map = int(offer.map_id)
    target_ground = weaponskill.ground_of(to_map, offer.x, offer.y)
    if target_ground == weaponskill.MAINLAND:
        return None, ""
    wall = class_walls(m.name, recent).get(to_map)
    if wall:
        return None, (
            "%s carries %s (%s) and has no skill %d for it; %s teaches it on %s, "
            "and the module will not take it to %s (%s)"
            % (
                m.name,
                offer.need.item,
                offer.need.why,
                offer.need.skill,
                offer.master or "a weapon master",
                target_ground,
                target_ground,
                wall,
            )
        )
    if crossing_cooling(m.name, recent):
        return None, ""
    if not m.alive:
        return None, _held_note(m, 0)
    said = (
        "%s rides its faction's boat toward %s to buy skill %d for %s of its own, "
        "to wield %s (%s)"
        % (
            m.name,
            offer.master or target_ground,
            offer.need.skill,
            purse.money(offer.cost),
            offer.need.item,
            offer.need.why,
        )
    )
    step = guildcorps.Step(
        m.name,
        WEAPON_ACTION,
        int(offer.need.skill),
        said,
        rows=(
            guildcorps.Row(
                "job",
                classquest.ride_command(to_map, offer.x, offer.y),
                "",
                source_for(WEAPON_CROSS_ACTION, m.name),
            ),
        ),
        goal=offer.master or target_ground,
    )
    return step, ""


def gear_step(member, character, vendor_rows, cap, kept=None):
    """(step or None, why not) for one gear-short member.

    `character` is the member's gearup facts (class, level, purse, equipped,
    skills) and `vendor_rows` the vendor stock in reach of where it stands,
    the rows gearup.vendor_trip reads. The walk names the first piece's
    entry, and the module walks to the nearest friendly vendor that stocks it.
    """
    character = shield_aware(member, character)
    if not character or not _gear_wanted(character):
        return None, ""
    # THE JUNK PAYS FOR THE GEAR (2026-10-10). The sales are this step's first
    # rows, at the same counter, so what they bring is the member's to spend.
    # On the dev realm the guilds' median purse was 10 silver, every piece at a
    # fifth of it was out of reach ("sells it nothing it can wear and afford"),
    # and so no gear step was written and the junk that would have paid for it
    # was never sold either.
    character = dict(
        character,
        purse=spendable(
            member,
            purse.GEAR,
            int(character.get("purse") or 0) + junk_value(member, kept),
        ),
    )
    if member.map_id is None:
        return None, "%s is short of gear; where it stands is not read" % member.name
    vendor_rows = friendly_vendor_rows(member, vendor_rows)
    trip = gearup.vendor_trip(
        {member.name: character},
        vendor_rows,
        map_id=member.map_id,
        max_yards=GUILD_GEAR_VENDOR_YARDS,
        replace_stale=True,
    )
    if not trip.vendor:
        return None, "%s is short of gear: %s" % (member.name, trip.why_not)
    stock = gearup.stock_of(vendor_rows, trip.vendor)
    offers = [
        r
        for r in vendor_rows
        if int(r.get("vendor") or 0) == trip.vendor
        and int(r.get("entry") or 0) in stock
    ]
    buys = gearup.plan_vendor_buys(
        {member.name: character}, {member.name: offers}, replace_stale=True
    )
    buys = buys[:GEAR_BUYS_PER_STEP]
    if not buys:
        return (
            None,
            "%s is short of gear and %s sells it nothing it can wear and afford"
            % (member.name, trip.name),
        )
    said = "%s walks to %s to buy %d piece(s) for empty slots: %s" % (
        member.name,
        trip.name,
        len(buys),
        ", ".join(b.slot for b in buys),
    )
    sales = junk_sales(member, kept)
    step = guildcorps.Step(
        member.name,
        "gear",
        buys[0].entry,
        said,
        rows=sales
        + tuple(
            guildcorps.Row(
                "buy", gearup.vendor_command(b), "", source_for("gear", member.name)
            )
            for b in buys
        ),
        walk=guildcorps.Row(
            "buy",
            "walk-to-vendor item:%d%s" % (buys[0].entry, _cap_word(cap)),
            "",
            source_for("gear", member.name),
        ),
        sales=junk_notes(member, kept),
    )
    return step, ""


# ROOM FOR FOOD IS WORTH A SPARE STACK (#1675). Read on the dev realm on
# 2026-10-30: 170 of 215 supply buys were refused "bags cannot take the item",
# and only 5 sell rows ran, because a full member's slots hold what the sale
# verdict keeps. The 117 members with no free slot took 3,419 of 4,189 solo
# deaths in the day: no food, no rest, the next pull at half health. A player
# with full bags at the innkeeper sells something to buy a meal. In this order,
# lowest value first in each: trade goods, gems and recipes, spare consumables.
_SPARE_CONSUMABLES = frozenset({4, 8})  # scrolls and other consumables


def _spare_rank(c):
    """Which tier of the spare order a stack is in, or None for a stack that is
    never sold for room: unpriced, rare or better, or any other kind."""
    if int(c.sell_price) <= 0 or int(c.quality) >= vendorsale.RARE:
        return None
    item_class = int(c.item_class)
    if item_class == vendorsale.TRADE_GOODS:
        return 0
    if item_class in (vendorsale.GEM, vendorsale.RECIPE):
        return 1
    if item_class == vendorsale.CONSUMABLE:
        return 2 if int(c.subclass) in _SPARE_CONSUMABLES else None
    return None


def room_for_rations(member, kept, book, need) -> list:
    """The stacks a member short of `need` bag slots sells for food beyond its
    junk: lowest in the spare order first, never reserved, never a class
    quest's, never a tool, never what its own trade casts eat."""
    sold = {int(c.guid) for c in _junk(member, kept)}
    eaten = craft_entries(member) if member.role == MAINTENANCE else frozenset()
    stacks = [
        c
        for c in _room_rows(member, member.carried or (), kept, book)
        if int(c.guid) not in sold
        and int(c.entry) not in eaten
        and _spare_rank(c) is not None
    ]
    stacks.sort(
        key=lambda c: (_spare_rank(c), int(c.sell_price) * int(c.count), int(c.guid))
    )
    return stacks[: max(0, int(need))]


def supply_step(member, vendor_rows, cap, kept=None, book=None):
    """(step or None, why not): a member short of food or drink walks to a
    friendly vendor in reach, sells its junk there and buys some with its own
    gold (restsupply.py). Bags too full for the buys sell spare stacks too
    (room_for_rations); with no room to be had, no walk. `vendor_rows` are the
    food and drink sold in reach of where it stands
    (bridge._SUPPLY_VENDOR_SQL)."""
    if member.map_id is None:
        return None, ""
    rows = friendly_vendor_rows(member, vendor_rows)
    if vendor_rows and not rows:
        return None, "no vendor in reach will sell %s food or drink" % member.name
    junk = junk_value(member, kept)
    spare, room = [], None
    if member.free_slots is not None:
        room = int(member.free_slots) + len(_junk(member, kept))
        short = len(restsupply.wanted(member)) - room
        spare = room_for_rations(member, kept, book, short)
        room += len(spare)
        if room <= 0:
            return None, "%s has no room for food and nothing it may sell" % (
                member.name
            )
    left = spendable(
        member, purse.FOOD, int(member.money) + junk + vendorsale.worth(spare)
    )
    buys, why = restsupply.plan(replace(member, money=left), rows, 0, room)
    if not buys:
        return None, why
    # The walk names the item the chosen vendor is the nearest seller of, so
    # the module's nearest-stockist walk ends at that counter.
    nearest = {}
    for r in rows:
        entry = int(r.get("entry") or 0)
        yards = float(r.get("yards") or 0.0)
        if entry not in nearest or yards < nearest[entry][0]:
            nearest[entry] = (yards, int(r.get("vendor") or 0))
    lead = next(
        (b for b in buys if nearest.get(b.entry, (0, 0))[1] == b.vendor), buys[0]
    )
    return (
        guildcorps.Step(
            member.name,
            restsupply.ACTION,
            lead.entry,
            restsupply.said(member, buys),
            rows=junk_sales(member, kept, restsupply.ACTION)
            + tuple(
                guildcorps.Row(
                    "sell",
                    "guid:%d" % int(c.guid),
                    "",
                    source_for(restsupply.ACTION, member.name),
                )
                for c in spare
            )
            + tuple(
                guildcorps.Row(
                    "buy", b.command, "", source_for(restsupply.ACTION, member.name)
                )
                for b in buys
            ),
            walk=guildcorps.Row(
                "buy",
                "walk-to-vendor item:%d%s" % (lead.entry, _cap_word(cap)),
                "",
                source_for(restsupply.ACTION, member.name),
            ),
            sales=junk_notes(member, kept) + sale_notes(spare),
        ),
        "",
    )


def _pet_first(m, beasts, recent, cap, far=None):
    """A hunter that knows Tame Beast and has no pet tames one before any other
    job but the class quest (hunterpet.py): a hunter without a pet fights every
    mob alone and died three times as often as a mage on 2026-10-10. `beasts`
    is None for every member the bridge did not read as wanting a pet."""
    if beasts is None or not m.online or not m.alive or m.in_combat:
        return None, "", ""
    if _cooling(m, hunterpet.ACTION, recent):
        if pet_due(m, beasts, recent, cap, far):
            return (
                None,
                "",
                "%s waits out its tame cooldown with a beast in reach, and its "
                "first pet comes before PvP" % m.name,
            )
        return None, "", ""
    return pet_step(m, beasts, recent, cap, far)


# A PET BEFORE A BATTLEGROUND QUEUE (2026-10-19). The pet step is the rung ahead
# of PvP, but it has a cooldown (hunterpet.COOLDOWN_MINUTES, 20) longer than a
# guild jobs pass (about 15 minutes), so every other pass a hunter without a
# pet fell through to the PvP rung. Read on the dev realm: Cowpoke (20) took
# the pet step at 22:03 and 22:34 UTC ("60 tameable beast spawn(s) of level 16
# to 20 within 5000 yards"), and at 22:49, inside its tame cooldown, it
# "queues Warsong Gulch for honor toward Legionnaire's Sword (171 of 300)" and
# the bg-queue row was delivered. A pet is a core class tool; honor is
# optional. So while its tame cooldown runs and a beast is still in reach,
# with a far walk slot free this pass when the beast is a far walk, a hunter
# writes no PvP queue or honor buy (_pvp_first). With no beast in reach, or
# no far slot free, PvP goes on as before.
def pet_due(m, beasts, recent, cap, far=None) -> bool:
    """Whether a hunter that knows Tame Beast and has no pet (`beasts` read by
    the bridge, None otherwise) has a pet walk it could take: a beast in the
    pass's reach it has not tried lately, and a far walk slot left this pass
    when that beast is a far walk. Takes no slot."""
    if beasts is None or not m.online or not m.alive:
        return False
    yards = hunterpet.reach(cap)
    beast = hunterpet.choose(
        m, beasts, hunterpet.avoided(m.name, recent, beasts), yards
    )
    if beast is None:
        return False
    spot = Spot("creature", beast.guid, beast.map_id, beast.x, beast.y, beast.name)
    if far is None or far.free is None or not _far_class_walk(m, spot, cap):
        return True
    return far.free > 0 or m.name in far.holders


def pet_step(m, beasts, recent, cap, far=None):
    """(step or None, what it does, a note): the walk to the nearest beast the
    hunter may tame within the pass's reach (hunterpet.choose, hunterpet.reach)
    and the `use-spell-on` row that casts Tame Beast at it there. A beast walked
    to inside hunterpet.AVOID_MINUTES is left for another; with none left the
    reason is the note. A beast past the near cap is a far walk, and it waits
    for a realm far walk slot (`far`, classquest.FarSlots) as a class walk does."""
    yards = hunterpet.reach(cap)
    beast = hunterpet.choose(
        m, beasts, hunterpet.avoided(m.name, recent, beasts), yards
    )
    if beast is None:
        return (
            None,
            "",
            (
                "%s knows Tame Beast and has no pet, and no beast of level %d to %d it "
                "may tame stands within %d yards that it has not tried lately"
                % (
                    m.name,
                    hunterpet.lowest_level(m.level),
                    int(m.level),
                    int(yards),
                )
            ),
        )
    spot = Spot("creature", beast.guid, beast.map_id, beast.x, beast.y, beast.name)
    if far is not None and _far_class_walk(m, spot, cap) and not far.take(m.name):
        return (
            None,
            "",
            "%s waits for a far walk slot on the realm to tame a beast" % m.name,
        )
    said = "%s tames a %s (level %d) as its first pet" % (
        m.name,
        beast.name,
        beast.level,
    )
    step = guildcorps.Step(
        m.name,
        hunterpet.ACTION,
        int(beast.entry),
        said,
        rows=(
            guildcorps.Row(
                "quest",
                hunterpet.command(beast),
                "",
                source_for(hunterpet.ACTION, m.name),
            ),
        ),
        walk=guildcorps.Row(
            "job",
            spot.command + _cap_word(cap),
            "",
            source_for(hunterpet.ACTION + "-walk", m.name),
        ),
        goal=beast.name,
        spot=spot,
    )
    return step, said, ""


def _supply_first(
    m, offer, recent, cap, kept=None, book=None, crafters=None, master=""
):
    """A member with no food or drink buys some before any other job but the
    stood-still hearth, and once before its class quest (ration_before_quest):
    a member that cannot rest between fights dies in them (restsupply.py). With no bag room for the buy it makes
    room through the existing bag-room step or holds the walk with the reason
    (buy_room_short, #4615)."""
    if not offer or not m.online or not m.alive or m.in_combat:
        return None, "", ""
    if not restsupply.wanted(m):
        return None, "", ""
    if buy_room_short(m, restsupply.ACTION, recent):
        step, note = _buy_room(
            m,
            restsupply.ACTION,
            "food and drink",
            recent,
            cap,
            kept,
            book,
            crafters,
            master,
        )
        if step is not None:
            return step, step.said, ""
        return None, "", note
    if _cooling(m, restsupply.ACTION, recent):
        return None, "", ""
    step, why = supply_step(m, offer, cap, kept, book)
    if step is None:
        return None, "", why
    return step, step.said, ""


def _unpack_reagent_offer(offer):
    if isinstance(offer, classreagents.Offer):
        return offer.rows, offer.sold
    return offer or (), None


def _lead_reagent_buy(rows, buys):
    nearest = {}
    for r in rows:
        entry = int(r.get("entry") or 0)
        yards = float(r.get("yards") or 0.0)
        if entry not in nearest or yards < nearest[entry][0]:
            nearest[entry] = (yards, int(r.get("vendor") or 0))
    return next(
        (b for b in buys if nearest.get(b.entry, (0, 0))[1] == b.vendor), buys[0]
    )


def reagent_vendor_yards(member) -> float:
    """How far `member` looks for a vendor of its class reagents.

    Most are sold in the capitals and a few towns, so an approved raid seat at
    level 60 looks as far as a family's mage walks for its runes: it is seldom
    nearer, and the raid needs what it buys there. Anybody else looks as far as
    for gear."""
    if member.name in restsupply.RAID_SEATS and (
        int(member.level or 0) >= restsupply.RAID_LEVEL
    ):
        return classreagents.OWN_WALK_YARDS
    return GUILD_GEAR_VENDOR_YARDS


def class_reagents_step(member, offer, cap, kept=None, spell_reagents=None):
    """(step or None, note): a member short of class reagents for known
    spells walks to a friendly vendor in reach, sells its junk there and buys
    a small stock with its own gold above class spells, riding and food
    (classreagents.py, #2622)."""
    if member.map_id is None or not spell_reagents:
        return None, ""
    offer_rows, sold = _unpack_reagent_offer(offer)
    rows = friendly_vendor_rows(member, offer_rows)
    junk = junk_value(member, kept)
    room = (
        int(member.free_slots) + len(_junk(member, kept))
        if member.free_slots is not None
        else None
    )
    left = spendable(member, purse.REAGENTS, int(member.money) + junk)
    buys, why = classreagents.plan(
        replace(member, money=left),
        spell_reagents,
        rows,
        sold_entries=sold,
        room=room,
        craft=CRAFT_SPELLS,
    )
    if not buys:
        if offer_rows and not rows and not why:
            why = "no vendor in reach will sell %s class reagents" % member.name
        return None, why
    lead = _lead_reagent_buy(rows, buys)
    return (
        guildcorps.Step(
            member.name,
            classreagents.ACTION,
            lead.entry,
            classreagents.said(member, buys),
            rows=junk_sales(member, kept, classreagents.ACTION)
            + tuple(
                guildcorps.Row(
                    "buy", b.command, "", source_for(classreagents.ACTION, member.name)
                )
                for b in buys
            ),
            walk=guildcorps.Row(
                "buy",
                "walk-to-vendor item:%d%s" % (lead.entry, _cap_word(cap)),
                "",
                source_for(classreagents.ACTION, member.name),
            ),
            sales=junk_notes(member, kept),
        ),
        why,
    )


def _class_reagent_first(m, offer, recent, cap, kept=None, spell_reagents=None):
    """Class reagents bought after riding and food, ahead of vendor gear."""
    if not offer or not m.online or not m.alive or m.in_combat:
        return None, "", ""
    if not spell_reagents or _cooling(m, classreagents.ACTION, recent):
        return None, "", ""
    if not classreagents.wanted(m, spell_reagents, CRAFT_SPELLS):
        return None, "", ""
    step, why = class_reagents_step(m, offer, cap, kept, spell_reagents)
    if step is None:
        return None, "", why
    return step, step.said, why


# A CRAFTER IS POSTED ONLY WHAT IT CAN WORK NOW (#373). Holding a trade is not
# enough: on wow-dev on 2026-09-27 all ten family members held Cooking at 1,
# so "the best cook" was a name tiebreak, and Bork was posted 1,190 items of
# meat across 64 letters he never opened. A holder qualifies when its skill is
# at least CRAFTER_FLOOR and a recipe it can cast at that skill consumes the
# item (craft.RECIPES, reagents from craft_rhythm.GATHERED). Anything else goes
# to the guild bank's Materials tab.
CRAFTER_FLOOR = 5

# COOKING IS THE ONE TRADE THAT CAN BE CAST AT 1 (#534). The floor above was
# written when every Cooking recipe needed a Cooking Fire nobody could light,
# so a cook at 1 could not work meat and a post to it was a letter never used.
# The module now lights Basic Campfire before the recipe, and both meat
# recipes grant a point from skill 1 (COOK_BANDS). With the floor at 5 a cook
# at 1 was never posted meat, never carried any, so was never asked to cook,
# and could never leave 1: the cycle that kept Cooking at 1 on every cook.
# A cook at 1 now qualifies. The unopened-post and full-mailbox guards
# (without_unclaimed, MAILBOX_FULL_LETTERS) still bound what one cook is sent.
CRAFTER_FLOORS = {COOKING: 1}

# The subject every post carries, which is also how an unopened one is found.
POST_SUBJECT = "Guild materials"

# A mailbox this full refuses the next letter: the core caps an inbox at 100
# ("recipient mailbox is full"). On wow-dev on 2026-10-04, 46 of 47 material
# posts in a day bounced off Grug, who held 113 letters already emptied but
# never deleted, because only an unopened post counted as waiting. A holder
# this full is treated as one with a post waiting: nothing more is sent to it.
MAILBOX_FULL_LETTERS = 95


def _bag_inputs(skill: int, value: int) -> frozenset:
    """The non-bolt, non-vendor reagents of the trainer bags a master tailor is
    within reach of: Small Silk Pack's Heavy Leather. A bag is a recipe of
    craft.BAG_RECIPES, not craft.RECIPES, so `consumes_at` reads it here."""
    if int(skill) != TAILORING:
        return frozenset()
    reach = int(value) + guildcorps.LADDER_AHEAD
    return frozenset(
        int(entry)
        for bag in guildcorps.BAGS
        if bag.source == "trainer"
        and guildcorps._classic(bag)
        and bag.learn_rank <= reach
        for entry, _need in bag.reagents
        if not guildcorps._vendor_reagent(entry)
        and int(entry) not in guildcorps.BOLT_OF
    )


# Open-world continent maps where a member is not inside a dungeon/raid run.
_OPEN_WORLD_MAPS = frozenset({0, 1})

# Peacebloom-free trainer-taught Alchemy fallback herbs matching
# alchbrew.PEACEBLOOM_FREE_FALLBACKS: (min_skill, max_skill, (herb_entries...)).
_ALCH_FALLBACK_HERBS = (
    (90, 109, (785, 2450)),  # 3171 Elixir of Wisdom: Mageroyal, Briarthorn
    (30, 84, (785, 765)),  # 2331 Minor Mana Potion: Mageroyal, Silverleaf
)


def consumes_at(skill: int, value: int, entry: int) -> bool:
    """Whether a recipe of `skill` castable at `value` eats item `entry`.

    A master tailor is read one bracket ahead (guildcorps.LADDER_AHEAD): the
    cloth and the leather its next rung and bag eat reach it before the cast.
    """
    if int(value) < CRAFTER_FLOORS.get(int(skill), CRAFTER_FLOOR):
        return False
    ahead = guildcorps.LADDER_AHEAD if int(skill) == TAILORING else 0
    if int(entry) in _bag_inputs(skill, value):
        return True
    if int(skill) == ALCHEMY:
        for low, high, entries in _ALCH_FALLBACK_HERBS:
            if low <= int(value) <= high and int(entry) in entries:
                return True
    for recipe in craft.RECIPES.get(int(skill), ()):
        low = recipe.min_skill
        if int(skill) == COOKING and recipe.spell_id in COOK_BANDS:
            # Both meat rungs grant a point from 1 (COOK_BANDS), not only
            # from the ladder's own bracket edge.
            low = min(low, COOK_BANDS[recipe.spell_id][0])
        if low > int(value) + ahead:
            continue
        if any(
            r.entry == int(entry)
            for r in craft_rhythm.GATHERED.get(recipe.spell_id, ())
        ):
            return True
    return False


def without_unclaimed(crafters: dict, unclaimed) -> dict:
    """`crafters` less every holder with an unopened post waiting (#373).

    A crafter who has not collected earlier posts is sent nothing new until
    it does, so its pile cannot grow without limit; the material goes to the
    bank instead.
    """
    waiting = {str(n) for n in unclaimed or ()}
    if not waiting:
        return crafters
    return {
        guild: {
            skill: [p for p in holders if str(p[0]) not in waiting]
            for skill, holders in (skills or {}).items()
        }
        for guild, skills in (crafters or {}).items()
    }


def recipient_for(item: Carried, crafters: dict, master: str) -> tuple:
    """(who, why) a material goes to: the guild's crafter of the trade that
    uses it, when that crafter can work it now, else the guild master for the
    Materials tab.

    `crafters` maps a skill line to [(name, value)] of the family members of
    this guild who hold it.
    """
    for skill in CONSUMERS.get(int(item.subclass), ()):
        holders = sorted(
            (
                p
                for p in crafters.get(skill, ())
                if consumes_at(skill, p[1], item.entry)
            ),
            key=lambda p: (-int(p[1]), p[0]),
        )
        if holders:
            return holders[0][0], "its crafter"
    return master, "the guild bank's Materials tab"


def bank_masters(masters: dict, banks, unclaimed) -> dict:
    """guild -> the master a Materials-tab post may go to, or "" (#395).

    A POST FOR THE BANK NEEDS A BANK, AND A MASTER WHO EMPTIES HIS MAILBOX.
    On wow-dev 2026-09-28 Bonkers owned no bank tab (its first costs 100g and
    Zug held 0g), yet every Bonkers pass posted meat, eggs and linen to Zug
    "for the Materials tab": letters with nowhere to go. Cave's master Grug
    held 70 letters. So a guild with no tab posts nothing to its master, and
    a master with an unopened materials post waiting is sent no more until he
    collects it. The stack stays in its holder's bags, where the vendor pass
    sees it. `banks` None (unread) keeps the old answer.
    """
    waiting = {str(n) for n in unclaimed or ()}
    out = {}
    for guild, master in (masters or {}).items():
        master = str(master or "")
        if banks is not None and guild not in banks:
            master = ""
        if master in waiting:
            master = ""
        out[guild] = master
    return out


# Minimum combined starved herbs in a member's bags before a starved-herb
# early walk or postage-floor exemption triggers (#2410 Slice 3a).
STARVED_HERB_POST_MIN = 5


def _starved_herb_total(member: Member, herbs: frozenset) -> int:
    if not herbs:
        return 0
    return sum(
        int(c.count)
        for c in member.carried
        if c.material and not c.junk and int(c.entry) in herbs
    )


def postable(
    member: Member, kept, crafting=False, bar=None, starved_herbs=None
) -> list:
    """The material stacks this member would post, biggest first.

    `crafting` is a member of a guild whose focus is craft (GUILD_FOCUS),
    which keeps what its casts eat the way a maintenance member does.
    """
    if bar is None:
        bar = POST_MIN.get(member.role, POST_MIN[RAIDER])
    herbs = (
        frozenset(int(e) for e in starved_herbs)
        if starved_herbs is not None
        else member.starved_herbs
    )
    enough_starved = _starved_herb_total(member, herbs) >= STARVED_HERB_POST_MIN
    # Materials its own next casts eat stay in the bags, one batch of them
    # (craft_keep, #2397): a member that can still raise a crafting trade does
    # not post away what it would cast, and posts the rest.
    keeps = member.role in (MAINTENANCE, RAIDER) or crafting
    keep_for = craft_keep(member) if keeps else {}
    held = _kept_for_casts(
        [c for c in member.carried if c.material and not c.junk], keep_for
    )
    out = [
        c
        for c in member.carried
        if c.material
        and not c.junk
        and (
            int(c.count) >= bar
            or (enough_starved and int(c.entry) in herbs and int(c.count) >= 1)
        )
        and int(c.guid) not in held
        and not _kept(member.name, c, kept)
    ]
    out.sort(key=lambda c: (-int(c.count), int(c.entry), int(c.guid)))
    return out


def _kept(name, item, kept) -> bool:
    """Is this stack reserved on its holder? `kept` is keep.py's Reservations,
    asked the way every disposal row is asked: by the item's guid and entry."""
    if kept is None:
        return False
    return keep.reserved(
        kept, name, "guid:%d entry:%d" % (int(item.guid), int(item.entry))
    )


def worth_its_postage(item) -> bool:
    """A letter worth the walk: a full stack, or worth POST_VALUE_MULT times
    the postage at the vendor."""
    if int(item.count) >= POST_FULL_STACK:
        return True
    return vendorsale.worth((item,)) >= POST_VALUE_MULT * POSTAGE_COPPER


def _post_step(
    member,
    crafters,
    master,
    kept,
    cap,
    crafting=False,
    bar=None,
    crafter_first=False,
    starved_herbs=None,
):
    herbs = (
        frozenset(int(e) for e in starved_herbs)
        if starved_herbs is not None
        else member.starved_herbs
    )
    stacks = postable(member, kept, crafting, bar, starved_herbs=herbs)
    enough_starved = _starved_herb_total(member, herbs) >= STARVED_HERB_POST_MIN
    # Only the role's own bar asks a letter to be worth its postage; a
    # make-room post (bar given) clears the bags whatever the stack is worth.
    # Starved herbs are also exempt once the member carries at least
    # STARVED_HERB_POST_MIN together (#2410).
    if bar is None and member.role == MAINTENANCE and stacks:
        worth = [
            c
            for c in stacks
            if worth_its_postage(c) or (enough_starved and int(c.entry) in herbs)
        ]
        if not worth:
            return None, (
                "%s holds materials worth less than its postage; they wait "
                "for a full stack" % member.name
            )
        stacks = worth
    if crafter_first:
        # The early post (crafter_post_first): stacks a family crafter takes go
        # ahead of the letter and postage cuts, so bigger bank stacks cannot
        # crowd them out (review 5898374497 on #2409).
        mine = crafters.get(member.guild, {})
        stacks = sorted(stacks, key=lambda c: not recipient_for(c, mine, "")[0])
    stacks = stacks[:MAX_LETTERS]
    if not stacks:
        return None, ""
    if member.money < POSTAGE_COPPER:
        return None, "%s cannot pay the postage for its materials yet" % member.name
    stacks = stacks[: max(1, member.money // POSTAGE_COPPER)]
    rows, said = [], []
    for c in stacks:
        who, why = recipient_for(c, crafters.get(member.guild, {}), master)
        if not who or who == member.name:
            continue
        rows.append(
            guildcorps.Row(
                "mail",
                "send item:%d subject:%s" % (int(c.guid), POST_SUBJECT),
                who,
                source_for("post", member.name),
            )
        )
        said.append("%d %s to %s (%s)" % (int(c.count), c.name or c.entry, who, why))
    if not rows:
        return None, ""
    step = guildcorps.Step(
        member.name,
        "post",
        int(stacks[0].entry),
        "%s walks to a mailbox to post %s" % (member.name, ", ".join(said)),
        rows=tuple(rows),
        walk=guildcorps.Row(
            "mail",
            guildroute.mailbox_walk_command(cap),
            "",
            source_for("post-walk", member.name),
        ),
    )
    return step, ""


def crafter_post_first(
    m,
    crafters,
    master,
    kept,
    recent,
    cap,
    crafting=False,
    *,
    raid_called=None,
    starved_herbs=None,
):
    """The post of what a family crafter of its guild can use now, for a
    maintenance member, a craft-focus member, or an idle open-world raider not
    called to a raid (#2397, #2410), ahead of PvP, mail collection and the
    level walk, or None.

    On the dev realm on 2026-11-13 the family's crafters sat short of Linen,
    Wool and Silk Cloth while the corps carried 1,500 linen and 270 silk: the
    post was the last rung of a member's turn and was rarely reached. Stacks
    only the guild bank takes do not start the early post, but ride along in
    the same stand once it goes."""
    herbs = (
        frozenset(int(e) for e in starved_herbs)
        if starved_herbs is not None
        else m.starved_herbs
    )
    called = (
        m.name in raid_called
        if raid_called is not None
        else bool(getattr(m, "raid_called", False))
    )
    if m.role != MAINTENANCE and not crafting:
        if m.role != RAIDER:
            return None
        if called or m.map_id not in _OPEN_WORLD_MAPS or not herbs:
            return None
        if _starved_herb_total(m, herbs) < STARVED_HERB_POST_MIN:
            return None
    if not m.online or not m.alive or m.in_combat or not m.eligible:
        return None
    if _cooling(m, "post", recent):
        return None
    step, _why = _post_step(
        m,
        crafters,
        master,
        kept,
        cap,
        crafting,
        crafter_first=True,
        starved_herbs=starved_herbs,
    )
    # Decided on the letters the step writes: it goes early only when one of
    # them carries a crafter's stack, never on bank stacks alone or on a
    # crafter stack the postage bar dropped. By item, not by recipient, since
    # the guild master may hold a craft too.
    if step is None:
        return None
    mine = crafters.get(m.guild, {})
    wanted = {
        "send item:%d subject:%s" % (int(c.guid), POST_SUBJECT)
        for c in m.carried
        if c.material and recipient_for(c, mine, "")[0]
    }
    return step if any(r.command in wanted for r in step.rows) else None


def loot_room_short(member) -> bool:
    """Whether the member's bags are full enough that its own AI leaves loot on
    the corpse, or nearly so.

    mod-playerbots' StoreLootAction skips every item that does not stack once
    "bag space" (used slots over all slots) passes 80% for a bot with no real
    master. A quarter of the slots free or fewer is that line with a margin, so
    the sale comes before the loot stops. Unread bags are never short.
    """
    free, slots = member.free_slots, member.bag_slots
    if free is None or not slots:
        return False
    return int(free) * LOOT_ROOM_SHARE[1] <= int(slots) * LOOT_ROOM_SHARE[0]


def _vendor_other_side_refused(
    member: Member, action: str, recent, anywhere: bool = False
) -> bool:
    """Whether `member`'s newest sale walk for `action` was refused because the
    nearest vendor crossed the other side's ground, with no newer served sale
    or walk since (#4314). A refusal of a place it has left does not count,
    unless `anywhere`."""
    if action not in SALE_FALLBACK_ACTIONS:
        return False
    name, place = member.name, None if anywhere else _place_of(member)
    rows = sorted(
        (
            r
            for r in recent or ()
            if r.name == name
            and r.action == action
            and int(r.age_minutes) < retrygate.PERMANENT_MINUTES
        ),
        key=lambda r: (int(r.age_minutes), -int(r.row_id)),
    )
    for r in rows:
        if r.status not in retrygate.FAILED:
            return False
        if (
            _is_walk_row(r)
            and _about_the_place(r.status, r.refusal or r.reason)
            and not retrygate.left_place(r.result, place)
        ):
            return True
    return False


def _stalled_vendors(name: str, recent) -> frozenset:
    """The vendor spawns `name`'s `walk-to-vendor any` stopped short of within
    the retrygate permanent window, on any sale action, with no sale or walk
    served since (#3731)."""
    out = set()
    rows = (
        r
        for r in recent or ()
        if r.name == name
        and r.action in SALE_FALLBACK_ACTIONS
        and int(r.age_minutes) < retrygate.PERMANENT_MINUTES
    )
    for r in sorted(rows, key=lambda r: (int(r.age_minutes), -int(r.row_id))):
        if r.status not in retrygate.FAILED:
            break
        if _is_walk_row(r) and r.reason == VENDOR_STALL_REASON and r.spawn:
            out.add(int(r.spawn))
    return frozenset(out)


def _newest_sale_walk_reason(name: str, action: str, recent) -> str | None:
    """Refusal/reason of `name`'s newest failed walk row for `action` within
    the retrygate permanent window, or None if no failed walk row is newest
    (including when a newer non-failed row succeeded since) (#4314)."""
    if action not in SALE_FALLBACK_ACTIONS:
        return None
    rows = sorted(
        (
            r
            for r in recent or ()
            if r.name == name
            and r.action == action
            and int(r.age_minutes) < retrygate.PERMANENT_MINUTES
        ),
        key=lambda r: (int(r.age_minutes), -int(r.row_id)),
    )
    for r in rows:
        if r.status not in retrygate.FAILED:
            return None
        if _is_walk_row(r):
            return r.refusal or r.reason or ""
    return None


def _sale_cooling(member: Member, action: str, recent) -> bool:
    """Cooldown for a sale or make-room action: bypassed only when the newest
    walk row of `action` is the other-side refusal itself or a spawn refusal
    (so the fallback moves on to the next vendor or hearth), while any other
    failure (combat, realm full, held by another verb) keeps the ordinary
    cooldown (#4314). So does one refused at a place the member has left: it
    is asked again from the new place at once."""
    if _vendor_other_side_refused(member, action, recent, anywhere=True):
        newest = _newest_sale_walk_reason(member.name, action, recent)
        if newest in VENDOR_TARGET_REFUSALS:
            return False
    return _cooling(member, action, recent)


def _sale_fallback_eligible(member: Member) -> bool:
    """Never run a vendor-walk fallback while offline, dead, in combat, or
    inside an instance/run (#4314)."""
    return bool(
        member.online and member.alive and not member.in_combat and _in_the_open(member)
    )


def needs_vendor_fallback(member: Member, recent) -> bool:
    """Whether `member` needs continent vendor spots loaded for a recent
    other-side vendor walk refusal on any sale action (#4314), or for a vendor
    its walk stopped short of (#3731)."""
    if not _sale_fallback_eligible(member) or member.map_id is None:
        return False
    return bool(_stalled_vendors(member.name, recent)) or any(
        _vendor_other_side_refused(member, action, recent)
        for action in SALE_FALLBACK_ACTIONS
    )


def _refused_vendor_spawns(name: str, recent) -> frozenset:
    """Creature spawn ids already refused on any sale walk for `name` within
    the retrygate permanent window (#4314)."""
    out = set()
    for r in recent or ():
        if (
            r.name != name
            or r.action not in SALE_FALLBACK_ACTIONS
            or not _is_walk_row(r)
            or r.status not in retrygate.FAILED
            or int(r.age_minutes) >= retrygate.PERMANENT_MINUTES
        ):
            continue
        if (r.refusal or r.reason) not in VENDOR_SPAWN_REFUSALS:
            continue
        spawn = int(r.spawn or 0)
        if not spawn and r.command:
            parsed = _WALK_SPAWN.search(r.command)
            if parsed and parsed.group(1) == "creature":
                spawn = int(parsed.group(2))
        if spawn:
            out.add(spawn)
    return frozenset(out)


def _fallback_vendor_spot(member: Member, recent, cap) -> Spot | None:
    """Nearest unrefused vendor spawn of `member`'s own side (or neutral) on
    its current continent within `cap` yards, or None (#4314). A vendor whose
    road rests after a walk that failed from here (_failed_road) is passed over:
    the step would be held for hours, and another vendor never asked (#3731)."""
    if member.map_id is None or member.x is None or member.y is None:
        return None
    refused = _refused_vendor_spawns(member.name, recent) | _stalled_vendors(
        member.name, recent
    )
    open_to_it = []
    for spot in getattr(member, "vendors", ()) or ():
        if int(spot.map_id) != int(member.map_id):
            continue
        if int(spot.spawn) in refused:
            continue
        if not situation.deals_with(spot.enemy_group, member.race):
            continue
        yards = math.hypot(float(member.x) - spot.x, float(member.y) - spot.y)
        if yards <= float(cap):
            open_to_it.append((yards, spot))
    for _yards_off, spot in sorted(open_to_it, key=lambda pair: pair[0]):
        if not _failed_road(member, (spot.command + _cap_word(cap),), recent):
            return spot
    return None


def _to_vendor_spot(member: Member, action: str, step, spot: Spot, cap):
    """The sale step with its walk aimed at one named vendor spawn."""
    walk = guildcorps.Row(
        "job",
        spot.command + _cap_word(cap),
        "",
        source_for(action + "-walk", member.name),
    )
    return replace(step, walk=walk, goal=spot.name or "a vendor")


def _past_the_stalled_vendor(member: Member, action: str, step, recent, cap):
    """The step, aimed at the nearest other vendor when the last walks stopped
    short of the nearest one (#3731)."""
    if not _stalled_vendors(member.name, recent):
        return step
    spot = _fallback_vendor_spot(member, recent, cap)
    return step if spot is None else _to_vendor_spot(member, action, step, spot, cap)


def _sale_vendor_fallback(member: Member, action: str, step, recent, cap):
    """One fallback rule for all three sale steps (_sell_step, _seat_sell_step,
    _room_vendor_step) when `walk-to-vendor any` was refused for crossing the
    other side's ground (#4314):
      (a) walk to the nearest unrefused own-side vendor spawn on the same map;
      (b) else hearth home when ready and hearth_leaves_raid lets it;
      (c) for a raid seat bound off-continent, return None (logged once by
          vendor_fallback_hold_note).
    After a walk that stopped short of its vendor it is (a) alone, and without
    another vendor the step as it was (#3731).
    """
    if step is None:
        return step
    if not _vendor_other_side_refused(member, action, recent):
        return _past_the_stalled_vendor(member, action, step, recent, cap)
    if not _sale_fallback_eligible(member):
        return None
    spot = _fallback_vendor_spot(member, recent, cap)
    if spot is not None:
        return _to_vendor_spot(member, action, step, spot, cap)
    if not _cooling(member, "hearth", recent):
        hearth = stone_step(
            member,
            "%s hearths home: its vendor walk crossed the other side's ground"
            % member.name,
        )
        if hearth is not None:
            return hearth
    return None


def vendor_fallback_hold_note(member: Member, recent, cap) -> str:
    """One-line note for a raid seat held on its raid continent after its
    vendor walk crossed the other side's ground, no unrefused own-side vendor
    was in reach, and hearth_leaves_raid blocked its hearth (#4314)."""
    if not needs_vendor_fallback(member, recent):
        return ""
    if _fallback_vendor_spot(member, recent, cap) is not None:
        return ""
    if not hearth_leaves_raid(member):
        return ""
    return (
        "%s keeps to its raid continent: its vendor walk crossed the other "
        "side's ground, no unrefused vendor is in reach, and its hearthstone "
        "is bound off-continent" % member.name
    )


def _sell_step(member, kept, cap, recent=()):
    junk = vendor_stacks(member, kept)
    worth = vendorsale.worth(junk)
    bar = SELL_MIN_STACKS.get(member.role, SELL_MIN_STACKS[RAIDER])
    if not junk:
        return None
    if not loot_room_short(member) and len(junk) < bar and worth < SELL_MIN_COPPER:
        return None
    step = guildcorps.Step(
        member.name,
        "sell",
        len(junk),
        "%s walks to a vendor to sell %d stack(s) it has no use for, worth %dc%s"
        % (
            member.name,
            len(junk),
            worth,
            " (%d of %d bag slots free)" % (member.free_slots, member.bag_slots)
            if loot_room_short(member)
            else "",
        ),
        rows=tuple(
            guildcorps.Row(
                "sell", "guid:%d" % int(c.guid), "", source_for("sell", member.name)
            )
            for c in junk
        ),
        walk=guildcorps.Row(
            "buy",
            "walk-to-vendor any%s" % _cap_word(cap),
            "",
            source_for("sell-walk", member.name),
        ),
        sales=sale_notes(junk),
    )
    return _sale_vendor_fallback(member, "sell", step, recent, cap)


def _full_bags_first(m, kept, recent, cap):
    """The sale step for a member whose bags are full enough to leave loot on
    the corpse (loot_room_short), unless its last sale is cooling down: every
    kill until then drops its items on the ground. `_member_step` asks it
    early, which is where the order is set."""
    if not m.online or not m.alive or m.in_combat or not m.eligible:
        return None
    if not loot_room_short(m) or _sale_cooling(m, "sell", recent):
        return None
    return _sell_step(m, kept, cap, recent)


def _seat_ready(m) -> bool:
    """A seat that can be sent to town now and is short of room."""
    return _can_go_to_town(m) and 0 <= int(m.free_slots) < SEAT_LOOP_FREE


def _can_go_to_town(m) -> bool:
    """In the world, alive, out of a fight, natural, standing somewhere readable
    and with its bags read."""
    return bool(
        m.eligible
        and m.online
        and m.alive
        and not m.in_combat
        and m.map_id is not None
        and m.x is not None
        and m.y is not None
        and not classic.stands_outside(m)
        and m.free_slots is not None
    )


def _seat_sell_step(m, kept, cap, recent=()):
    """The plan's sale for a seat short of room: only when the item plan named
    a stack to sell (vendor_stacks also carries the ordinary junk, which the
    ordinary sale rungs ask on their own clock)."""
    planned = {int(c.guid) for c in m.plan_sales or ()}
    stacks = [c for c in vendor_stacks(m, kept, most=None) if int(c.guid) in planned]
    stacks = stacks[:SEAT_TRIP_SALES]
    if not stacks:
        return None
    rows = tuple(
        guildcorps.Row(
            "sell",
            "guid:%d" % int(c.guid),
            "",
            source_for(SEAT_SELL_ACTION, m.name),
        )
        for c in stacks
    )
    step = guildcorps.Step(
        m.name,
        SEAT_SELL_ACTION,
        len(stacks),
        "%s has %d free bag slot(s) and walks to a vendor to sell %d stack(s) "
        "the item plan sells, worth %dc"
        % (m.name, int(m.free_slots), len(stacks), vendorsale.worth(stacks)),
        rows=rows,
        walk=guildcorps.Row(
            "buy",
            "walk-to-vendor any%s" % _cap_word(cap),
            "",
            source_for(SEAT_SELL_ACTION + "-walk", m.name),
        ),
        sales=sale_notes(stacks),
    )
    return _sale_vendor_fallback(m, SEAT_SELL_ACTION, step, recent, cap)


def _sale_first_spent(name, recent) -> bool:
    """Whether the seat had its trip ahead of the class quest already: a sale
    or sale walk of the last SEAT_SALE_FIRST_EVERY minutes that was no passing
    refusal, or passing refusals for SEAT_SALE_FIRST_REFUSED_FOR minutes."""
    return any(
        r.name == name
        and r.action == SEAT_SELL_ACTION
        and int(r.age_minutes) < SEAT_SALE_FIRST_EVERY
        and (
            r.status != "error"
            or (r.refusal or r.reason) not in PASSING_SALE_REASONS
            or int(r.age_minutes) >= SEAT_SALE_FIRST_REFUSED_FOR
        )
        for r in recent or ()
    )


def seat_sale_before_quest(m, classes, kept, recent, cap):
    """The one sale trip a raid seat with full bags makes ahead of its class
    quest (#3731), or None.

    The class quest is the first rung, so a seat that owes one never reached
    its bag steps and stayed full. The trip needs SEAT_DUE_MIN_SALES stacks a
    vendor takes, is not asked of a seat called to its raid or with a walk or
    cast under way, and then leaves the quest first (_sale_first_spent)."""
    if m.role != RAIDER or m.raid_called or not _seat_ready(m):
        return None
    if int(m.free_slots) >= SEAT_SALE_FIRST_FREE:
        return None
    if _walk_in_flight(m.name, recent) or _sale_first_spent(m.name, recent):
        return None
    if _sale_cooling(m, SEAT_SELL_ACTION, recent):
        return None
    step = _seat_sell_step(m, kept, cap, recent)
    if step is None or step.action != SEAT_SELL_ACTION:
        return None
    if len(step.rows) < SEAT_DUE_MIN_SALES or bridge_hold(m, step, recent) is not None:
        return None
    return step if works_class_quest(m, classes, recent) else None


def ration_before_quest(m, supply, inputs):
    """The food or drink a member with none of it buys once before its next
    class quest step, or None (#2422).

    The class quest is the first rung and food stands below it, so a member on
    a class quest of several days went without for several days, and a member
    that cannot rest between fights dies in them. Only for a member that owes a
    class quest: any other reaches its food rung as before. A full bag, an
    empty purse, no vendor in reach or a raid that calls leaves the quest
    first, and after a try the supply cooldown gives it its turn (a walk refused
    in passing, for a fight or a flight, comes back sooner: supply_walk_passed)."""
    if m.raid_called or not restsupply.empty(m):
        return None
    if m.free_slots is None or int(m.free_slots) <= 0:
        return None
    if inputs.classes is None or not _owes_class_quest(
        m, inputs.classes, inputs.recent, inputs.hunts, inputs.now
    ):
        return None
    return _supply_first(
        m, supply, inputs.recent, inputs.cap, inputs.kept, inputs.classes
    )[0]


def _seat_bank_step(m, cap):
    """The plan's deposits for a seat short of room: a walk to the banker the
    seat read nearest it, then one `deposit guid:` row per stack."""
    raw = list(m.plan_bank or ())
    if (
        m.role != FAMILY
        and not getattr(m, "raid_called", False)
        and m.starved_herbs
        and _starved_herb_total(m, m.starved_herbs) >= STARVED_HERB_POST_MIN
    ):
        raw = [c for c in raw if int(c.entry) not in m.starved_herbs]
    stacks = raw[:SEAT_BANK_VISIT]
    spot = m.banker
    if not stacks or spot is None:
        return None
    return guildcorps.Step(
        m.name,
        SEAT_BANK_ACTION,
        int(spot.spawn),
        "%s has %d free bag slot(s) and walks to a banker to bank %d stack(s) "
        "the item plan keeps" % (m.name, int(m.free_slots), len(stacks)),
        rows=tuple(
            guildcorps.Row(
                "bank",
                "deposit guid:%d" % int(c.guid),
                "",
                source_for(SEAT_BANK_ACTION, m.name),
            )
            for c in stacks
        ),
        walk=guildcorps.Row(
            "job",
            spot.command + _cap_word(cap),
            "",
            source_for(SEAT_BANK_ACTION + "-walk", m.name),
        ),
        goal=spot.name or "a banker",
    )


HERB_FETCH_MAX = 4
HERB_FETCH_FREE = 4


def _herb_fetch_step(m, cap):
    """Bounded personal-bank withdrawal of starved herbs when already in a town
    with a bank (#2410 Slice 3b). Once in bags, Slice 3a posts them to the
    starved family alchemist."""
    if not m.banked_herbs or m.banker is None:
        return None
    if not _in_capital(m) or not m.online or not m.alive or m.in_combat:
        return None
    if getattr(m, "raid_called", False) or m.free_slots is None:
        return None
    take = min(HERB_FETCH_MAX, max(0, int(m.free_slots) - HERB_FETCH_FREE))
    guids = m.banked_herbs[:take]
    if not guids:
        return None
    return guildcorps.Step(
        m.name,
        SEAT_BANK_ACTION,
        int(m.banker.spawn),
        "%s walks to a banker in town to withdraw %d starved herb stack(s)"
        % (m.name, len(guids)),
        rows=tuple(
            guildcorps.Row(
                "bank",
                "withdraw guid:%d" % int(guid),
                "",
                source_for(SEAT_BANK_ACTION, m.name),
            )
            for guid in guids
        ),
        walk=guildcorps.Row(
            "job",
            m.banker.command + _cap_word(cap),
            "",
            source_for(SEAT_BANK_ACTION + "-walk", m.name),
        ),
        goal=m.banker.name or "a banker",
    )


def _gift_fetch_step(m, cap):
    """The pieces a raid seat is to get, out of their holder's bank (#4768). The
    gear routing pass hands over what is then in the bags."""
    guids = m.banked_gifts[: max(0, int(m.free_slots) - GIFT_FETCH_FREE)]
    if not guids or m.banker is None:
        return None
    return guildcorps.Step(
        m.name,
        SEAT_BANK_ACTION,
        int(m.banker.spawn),
        "%s walks to a banker to take out %d piece(s) for a raid seat"
        % (m.name, len(guids)),
        rows=tuple(
            guildcorps.Row(
                "bank",
                "withdraw guid:%d" % guid,
                "",
                source_for(SEAT_BANK_ACTION, m.name),
            )
            for guid in guids
        ),
        walk=guildcorps.Row(
            "job",
            m.banker.command + _cap_word(cap),
            "",
            source_for(SEAT_BANK_ACTION + "-walk", m.name),
        ),
        goal=m.banker.name or "a banker",
    )


def _tool_fetch_step(m, cap):
    """A seat's own class tools, out of its bank."""
    return tool_fetch_step(m, m.banked_tools, m.banker, cap, SEAT_BANK_ACTION)


def tool_fetch_step(m, banked, banker, cap, action):
    """A member's own class tools, out of its bank, as many as it has free slots
    for: without them its spells fail. None with no room or no banker."""
    guids = tuple(banked)[: max(0, int(m.free_slots or 0))]
    if not guids or banker is None:
        return None
    return guildcorps.Step(
        m.name,
        action,
        int(banker.spawn),
        "%s walks to a banker to take out %d tool(s) its class spells ask for"
        % (m.name, len(guids)),
        rows=tuple(
            guildcorps.Row(
                "bank",
                "withdraw guid:%d" % guid,
                "",
                source_for(action, m.name),
            )
            for guid in guids
        ),
        walk=guildcorps.Row(
            "job",
            banker.command + _cap_word(cap),
            "",
            source_for(action + "-walk", m.name),
        ),
        goal=banker.name or "a banker",
    )


def tools_before_quest(m, recent, cap):
    """The trip to a banker for a member's own class tools, ahead of its class
    quest: it cannot fight its way through one without them. None for a seat
    called to its raid, one on its way, and one whose bank step rests."""
    if not m.banked_tools or m.raid_called or not _can_go_to_town(m):
        return None
    if _walk_in_flight(m.name, recent) or _cooling(m, SEAT_BANK_ACTION, recent):
        return None
    step = _tool_fetch_step(m, cap)
    if step is None or bridge_hold(m, step, recent) is not None:
        return None
    return step


def muster_fire_steps(members, recent, busy, cap) -> list:
    """Personal-bank withdrawal steps for mustering Molten Core seats whose
    banker is on their way and who keep MUSTER_FIRE_FREE (8) bag slots free
    (#4750)."""
    steps = []
    for m in members:
        if not m.muster_fire_banked or m.name in busy or not _can_go_to_town(m):
            continue
        if _cooling(m, SEAT_BANK_ACTION, recent):
            continue
        guids = m.muster_fire_banked[: max(0, int(m.free_slots) - MUSTER_FIRE_FREE)]
        if not guids or m.banker is None:
            continue
        steps.append(
            guildcorps.Step(
                m.name,
                SEAT_BANK_ACTION,
                int(m.banker.spawn),
                "%s walks to a banker to take out %d fire resistance piece(s) for Molten Core"
                % (m.name, len(guids)),
                rows=tuple(
                    guildcorps.Row(
                        "bank",
                        "withdraw guid:%d" % guid,
                        "",
                        source_for(SEAT_BANK_ACTION, m.name),
                    )
                    for guid in guids
                ),
                walk=guildcorps.Row(
                    "job",
                    m.banker.command + _cap_word(cap),
                    "",
                    source_for(SEAT_BANK_ACTION + "-walk", m.name),
                ),
                goal=m.banker.name or "a banker",
            )
        )
    return steps


# A mustering seat's sale trip (muster_sale_steps): how far its vendor may stand,
# so that the raid's own call waits minutes for it at most, and by how much the
# vendor may lie farther from the raid's door than the seat does.
MUSTER_SALE_YARDS = 800.0
MUSTER_SALE_BACK_YARDS = 500.0
# A family's stand-in guest makes the same trip (#2117), with the family's head
# in the door's place and this many minutes between two trips.
GUEST_SALE_EVERY = 60.0
# A guest's walk that did not arrive says where the guest stood, and it moves on
# with its family: that trip counts for this many minutes only.
GUEST_SALE_RETRY = 15.0
# A member who follows a group is let through by the world to any vendor that
# buys, at this many free slots or fewer, and to no vendor by name
# (mod-overseer#1395). So its trip takes that walk, with the world's own near
# limit, which a cap of MUSTER_SALE_YARDS leaves in force.
FOLLOWER_SALE_FLOOR = 1


@dataclass(frozen=True)
class Muster:
    """One waiting Molten Core muster, for the sale trips of its seats, or one
    stand-in guest beside its family (bridge._standin_guest_sales)."""

    sellers: frozenset  # raidmuster.may_sell
    door: tuple  # (map, x, y)
    minutes: float  # since the muster began
    vendors: tuple = ()  # Spot per vendor on the door's continent
    below: int = SEAT_BAG_FLOOR  # the trip is for fewer free slots than this
    retry: float | None = None  # how long a walk that did not arrive counts


def _muster_vendor(m, muster, recent):
    """The nearest vendor of the seat's side within MUSTER_SALE_YARDS that does
    not lead it away from the door, or None."""
    here, x, y = muster.door
    if int(m.map_id) != int(here):
        return None
    reach = _yards(m.x, m.y, x, y) + MUSTER_SALE_BACK_YARDS
    near = tuple(v for v in muster.vendors if _yards(v.x, v.y, x, y) <= reach)
    return _fallback_vendor_spot(replace(m, vendors=near), recent, MUSTER_SALE_YARDS)


def _sold_in_muster(name, muster, recent) -> bool:
    """Whether the seat made its trip since the muster began. A walk refused at
    once for a passing reason was no trip, and one that did not arrive counts
    for `muster.retry` minutes where that is set."""
    failed = muster.minutes if muster.retry is None else muster.retry
    return any(
        r.name == name
        and r.action in SALE_FALLBACK_ACTIONS
        and _is_walk_row(r)
        and int(r.age_minutes)
        <= float(failed if r.status in ("error", "unchanged") else muster.minutes)
        and not (
            r.status == "error" and (r.refusal or r.reason) in PASSING_SALE_REASONS
        )
        for r in recent or ()
    )


def muster_sale_steps(members, musters, kept, recent, cap) -> tuple:
    """One sale trip for each full seat of a waiting Molten Core muster (#4874).

    The muster holds its seats as called, so no job step sold for them and a
    seat that came with full bags went to the door with full bags. The start of
    the raid does not wait for the trip."""
    steps = []
    for m in members:
        muster = next((q for q in musters or () if m.name in q.sellers), None)
        if muster is None or m.role != RAIDER or m.flying or not _can_go_to_town(m):
            continue
        if int(m.free_slots) >= muster.below or _walk_in_flight(m.name, recent):
            continue
        if _sold_in_muster(m.name, muster, recent):
            continue
        step = _seat_sell_step(m, kept, cap, ())
        if step is None or len(step.rows) < SEAT_DUE_MIN_SALES:
            continue
        spot = _muster_vendor(m, muster, recent)
        if spot is None:
            continue
        if not m.follows:
            steps.append(_to_vendor_spot(m, SEAT_SELL_ACTION, step, spot, cap))
        elif int(m.free_slots) <= FOLLOWER_SALE_FLOOR:
            near = _seat_sell_step(m, kept, min(float(cap), MUSTER_SALE_YARDS), ())
            steps.append(near)
    return tuple(steps)


# The world's word for a refusal it will not lift (SellRetryWord in the module).
RETRY_NEVER_MARK = '"retry":"never"'
_DESTROY_GUID_RE = re.compile(r"destroy guid:(\d+)\b")


def destroy_refused_guids(name, recent) -> frozenset:
    """The item guids a seat destroy of `name` was refused for good in this
    pass's recent rows: the module answered `"retry":"never"` ("item is a quest
    item" for a stack whose quest the holder can still take, "item is
    soulbound gear", "item not carried").

    THE WORLD'S CHECK IS RIGHT; THE PLAN NEVER READ IT (#4431). The module
    re-checks the holder's quest log before a destroy (#2607) and refuses an
    item that starts a quest the holder could still take. The item plan does
    not see that start (it is not a quest-class stack), so it planned the same
    destroy again on every clock. The destroy is the bag loop's top rung, so
    the sale and the bank walk under it waited while the member stood at the
    bag floor. A refusal the world may lift (no result, an expired claim, an
    offline holder) names nothing here."""
    out = set()
    for r in recent or ():
        if r.name != name or r.action != SEAT_DESTROY_ACTION:
            continue
        if not r.refusal or RETRY_NEVER_MARK not in r.result:
            continue
        found = _DESTROY_GUID_RE.match(r.command)
        if found:
            out.add(int(found.group(1)))
    return frozenset(out)


def _seat_destroy_step(m, kept, recent=()):
    """The stacks the plan destroys, through the world's destroy verb (a sell
    row, as the family's destroy pass writes it): no walk, no vendor. The world
    re-checks the holder's quest log before it destroys anything, and a stack
    it refused for good in the recent rows is left out
    (destroy_refused_guids). Each stack is named in the step with the
    reason."""
    refused = destroy_refused_guids(m.name, recent)
    stacks = [
        c
        for c in m.plan_destroy or ()
        if not _kept(m.name, c, kept) and int(c.guid) not in refused
    ]
    stacks = stacks[:MAX_SALES]
    if not stacks:
        return None
    return guildcorps.Step(
        m.name,
        SEAT_DESTROY_ACTION,
        len(stacks),
        "%s destroys %d stack(s) (%s): %s"
        % (
            m.name,
            len(stacks),
            SEAT_DESTROY_WHY,
            ", ".join(
                "%s x%d%s"
                % (
                    c.name or c.entry,
                    int(c.count),
                    " (starts a quest far below its level)" if c.destroy_flags else "",
                )
                for c in stacks
            ),
        ),
        rows=tuple(
            guildcorps.Row(
                "sell",
                (
                    "destroy guid:%d count:%d %s"
                    % (int(c.guid), int(c.count), c.destroy_flags)
                ).rstrip(),
                "",
                source_for(SEAT_DESTROY_ACTION, m.name),
            )
            for c in stacks
        ),
    )


def seat_loop_first(m, kept, recent, cap):
    """A raid seat's bag loop (#2609): at the item plan's trigger it sells what
    the plan sells, and when that is done or cooling it banks what the plan
    banks. The seat read nothing of this before: the guild job read held only
    stacks a vendor buys, the sale rung asked at a quarter of the bags free,
    and no pass planned a deposit for a seat at all. Never a give, never a
    grant: the loop only moves what the seat already carries.

    A rung the bridge would hold (bridge_hold) is passed over like one that
    is cooling (#2611). It was planned, took one of the guild's bag steps and
    wrote nothing, and the rungs below it were never reached."""
    for step in _seat_rungs(m, kept, recent, cap):
        if bridge_hold(m, step, recent) is None:
            return step
    return None


def _destroy_had_its_turn(name, recent) -> bool:
    """Whether the seat's newest destroy that went through is newer than its
    newest sale row.

    THE TWO TAKE TURNS (#3731). The destroy rests 20 minutes, about as long as
    one pass of the jobs takes, and a mage's conjured food or a warlock's shards
    are there to destroy on every pass. As the top rung it took each turn, and
    the seat stood with full bags and never walked to a vendor. A first destroy
    still comes first: it costs no walk and frees a slot at once."""
    age = {SEAT_DESTROY_ACTION: math.inf, SEAT_SELL_ACTION: math.inf}
    for r in recent or ():
        if r.name != name or r.action not in age:
            continue
        if r.action == SEAT_SELL_ACTION or r.status == "delivered":
            age[r.action] = min(age[r.action], int(r.age_minutes))
    return age[SEAT_DESTROY_ACTION] < age[SEAT_SELL_ACTION]


def _seat_rungs(m, kept, recent, cap):
    """The seat's bag steps that are due and not cooling, first rung first."""
    rungs = []
    if (m.plan_sales or m.plan_bank or m.plan_destroy) and _seat_ready(m):
        rungs = [
            (SEAT_DESTROY_ACTION, lambda: _seat_destroy_step(m, kept, recent)),
            (SEAT_SELL_ACTION, lambda: _seat_sell_step(m, kept, cap, recent)),
            (SEAT_BANK_ACTION, lambda: _seat_bank_step(m, cap)),
        ]
        if _destroy_had_its_turn(m.name, recent):
            rungs[0], rungs[1] = rungs[1], rungs[0]
    if m.banked_tools and _can_go_to_town(m):
        rungs.insert(0, (SEAT_BANK_ACTION, lambda: _tool_fetch_step(m, cap)))
    if m.banked_gifts and _can_go_to_town(m):
        rungs.append((SEAT_BANK_ACTION, lambda: _gift_fetch_step(m, cap)))
    if m.banked_herbs and _in_capital(m) and _can_go_to_town(m):
        rungs.append((SEAT_BANK_ACTION, lambda: _herb_fetch_step(m, cap)))
    for action, build in rungs:
        cool = (
            _sale_cooling(m, action, recent)
            if action == SEAT_SELL_ACTION
            else _cooling(m, action, recent)
        )
        step = None if cool else build()
        if step is not None:
            yield step


def seat_bag_holds(m, kept, recent, cap) -> list:
    """(seat, source, hold) for each due rung seat_loop_first passed over. The
    bridge is not asked for such a step, so it logs the hold from here."""
    held = []
    for step in _seat_rungs(m, kept, recent, cap):
        hold = bridge_hold(m, step, recent)
        if hold is not None:
            held.append((m.name, retrygate.first_source(step), hold))
    return held


def _spot_step(member, spot, action, cap, said):
    return guildcorps.Step(
        member.name,
        action,
        int(spot.spawn),
        said,
        rows=(
            guildcorps.Row(
                "job",
                spot.command + _cap_word(cap),
                "",
                source_for(action, member.name),
            ),
        ),
    )


# ---------------------------------------------------------------------------
# WHICH DOOR A WARLOCK SERVES.


@functools.lru_cache(maxsize=1)
def entrances() -> dict:
    """entrances.json, the committed dungeon doors: map id -> {map, x, y}."""
    with open(DATA_ROOT / "entrances.json", encoding="utf-8") as f:
        return json.load(f)


# The level a raid night's on-call summoner is held to as a ceiling: the cap.
RAID_CEILING = 60


def _door_map(keyword: str):
    """The map a door keyword opens: a portal's, or the raid door's."""
    if raidrun.is_raid(keyword):
        return raidrun.MAPS[keyword]
    return dungeonpath.PORTAL_MAPS.get(keyword)


def stone_for(keyword: str, entrances: dict, stones) -> Spot | None:
    """The meeting stone nearest the door's entrance, within STONE_YARDS.

    `entrances` is entrances.json (dungeon map id -> the entrance on its
    continent); `stones` are the world's meeting stone spawns as Spots.
    """
    map_id = _door_map(keyword)
    door = (entrances or {}).get(str(map_id)) if map_id is not None else None
    if not door:
        return None
    best = None
    for stone in stones or ():
        if int(stone.map_id) != int(door.get("map", -1)):
            continue
        yards = _yards(stone.x, stone.y, door["x"], door["y"])
        if yards <= STONE_YARDS and (best is None or yards < best[0]):
            best = (yards, stone)
    return best[1] if best else None


def doors_for(member: Member) -> list:
    """The door keywords whose band fits this warlock, as a party of one."""
    row = {
        "name": member.name,
        "level": member.level,
        "race": member.race,
        "map_id": member.map_id,
        "lead": True,
    }
    out = []
    for run in campaignplan.RUNS:
        if member.level > run.ceiling:
            continue
        kind, _why = council.door_refusal_kind(run.keyword, [row])
        if kind:
            continue
        out.append(run)
    return out


def assign_doors(members, entrances, stones, campaign_door: str = "") -> dict:
    """name -> Door for every warlock with the ritual, spread over the doors
    that fit: the stone with the fewest warlocks first (the Dire Maul wings
    and the Scarlet Monastery wings share one stone each), then the lower
    band, then the keyword."""
    casters = [
        m
        for m in members or ()
        if m.role == SUMMONER and RITUAL_OF_SUMMONING in m.known
    ]
    casters.sort(key=lambda m: (-int(m.level), m.name))
    on_call, load, out = _assign_campaign_door(
        casters, entrances, stones, campaign_door
    )
    for m in casters:
        if on_call is not None and m.name == on_call.name:
            continue
        door = _spread_door(m, entrances, stones, load)
        if door is not None:
            out[m.name] = door
    return out


def _spread_door(m, entrances, stones, load):
    """The fitting door whose stone has the fewest warlocks, counted into
    `load`; None when no door with a stone fits."""
    fits = []
    for run in doors_for(m):
        stone = stone_for(run.keyword, entrances, stones)
        if stone is None:
            continue
        fits.append((load.get(stone.spawn, 0), run.floor, run.keyword, run, stone))
    if not fits:
        return None
    _n, _floor, keyword, run, stone = min(fits, key=lambda f: f[:3])
    load[stone.spawn] = load.get(stone.spawn, 0) + 1
    return Door(keyword, run.place, run.floor, run.ceiling, stone)


def _campaign_door_of(member, campaign_door):
    """The Door `member` can hold for the family's campaign door, without a
    stone, or None. A raid night's door is held by any warlock at the raid's
    minimum level (a raid is not in campaignplan.RUNS)."""
    if raidrun.is_raid(campaign_door):
        floor = raidrun.MIN_LEVEL[campaign_door]
        if member.level < floor:
            return None
        return Door(campaign_door, raidrun.place(campaign_door), floor, RAID_CEILING)
    for candidate in doors_for(member):
        if candidate.keyword == campaign_door:
            return Door(
                campaign_door, candidate.place, candidate.floor, candidate.ceiling
            )
    return None


def _assign_campaign_door(casters, entrances, stones, campaign_door):
    """Reserve the family's campaign door for its highest-level eligible caster."""
    load, out = {}, {}
    if not campaign_door:
        return None, load, out
    stone = door = None
    for member in casters:
        door = _campaign_door_of(member, campaign_door)
        stone = stone_for(campaign_door, entrances, stones) if door else None
        if stone is not None:
            out[member.name] = replace(door, stone=stone, on_call=True)
            load[stone.spawn] = 1
            return member, load, out
    return None, load, out


# ---------------------------------------------------------------------------
# THE GUILD FOCUS (the operator, 2026-10-05): two fronts. One guild is the
# crafting and farming front, the other the dungeon front, and what one front
# proves is later shared with the other. `GUILD_FOCUS` names them, e.g.
# "Cave:craft,Bonkers:dungeon". Unset, or a guild it does not name, keeps
# every member's ordinary job.
#
#   craft    every free member of the guild (not in a guild run, not on
#            another walk, never the family) takes the trade work a
#            maintenance member has between runs: train, tool, craft, post,
#            sell, farm. Raiders and summoners are given gathering trades of
#            their own (`focus_trades`); a summoner with a door keeps it. It
#            still answers guild asks and still levels: gear, PvP, mail and
#            the walk out of an outgrown zone come first, as for anybody.
#            FARMING AND CRAFTING ITS OWN TRADES IS NOT A CONTRIBUTION, so a
#            member short of its natural restart still casts what it carries
#            and walks to its field (the same reasoning as #638 for the level
#            step); training, tools, posts and sales still wait for it.
#   dungeon  unchanged: the guild social pass asks and runs, and the job
#            pass keeps every member's ordinary job. Said in the log.

FOCUS_ENV = "GUILD_FOCUS"
CRAFT_FOCUS, DUNGEON_FOCUS = "craft", "dungeon"
FOCI = (CRAFT_FOCUS, DUNGEON_FOCUS)


def parse_focus(text) -> dict:
    """guild -> focus word from "Guild:focus,Guild:focus".

    A pair without a colon, with an empty guild or with a focus word not in
    FOCI is dropped; a guild named twice keeps the last.
    """
    out = {}
    for part in str(text or "").split(","):
        guild, sep, word = part.partition(":")
        guild, word = guild.strip(), word.strip().lower()
        if sep and guild and word in FOCI:
            out[guild] = word
    return out


def focus_from_env(environ=None) -> dict:
    """GUILD_FOCUS, parsed; {} when unset."""
    environ = os.environ if environ is None else environ
    return parse_focus(environ.get(FOCUS_ENV, ""))


def focus_of(guild, focus) -> str:
    """The focus word for this guild, "" when GUILD_FOCUS does not name it.
    Guild names are matched without regard to case."""
    wanted = str(guild or "").lower()
    for name, word in (focus or {}).items():
        if str(name).lower() == wanted:
            return word
    return ""


def crafting(member: Member, focus) -> bool:
    """Whether this member works its trades for a craft-focus guild."""
    return member.role in (MAINTENANCE, SUMMONER, RAIDER) and (
        focus_of(member.guild, focus) == CRAFT_FOCUS
    )


def wants_field(member: Member, focus=None) -> bool:
    """Whether the bridge should find this member a field to farm.

    A natural maintenance member, as before; and under a craft focus every
    member of the guild that is online, natural or not, because farming its
    own trades contributes nothing.
    """
    if member.map_id is None or member.x is None or member.y is None:
        return False
    if member.role == MAINTENANCE and member.eligible:
        return True
    return crafting(member, focus) and member.online


def focus_trades(members, focus) -> dict:
    """name -> trades for the raiders and summoners of a craft-focus guild.

    Each guild's non-maintenance members are split among themselves the way
    the maintenance crew is (`split_trades`: what it holds first, then the
    trade fewest of them hold), with First Aid beside, which costs no primary
    slot. None takes Tailoring here; the crew's tailors are choose_tailors'.
    """
    crews = {}
    for m in members or ():
        if m.role in (SUMMONER, RAIDER) and crafting(m, focus):
            crews.setdefault(m.guild, []).append(m)
    out = {}
    for _guild, crew in sorted(crews.items()):
        crew = sorted(crew, key=lambda m: m.name)
        counts = {s: sum(1 for m in crew if m.holds(s)) for s in GATHERING}
        for m in crew:
            out[m.name] = _fill_gathering(m, counts, False) + (FIRST_AID,)
    return out


def _focus_tally(members, focus) -> dict:
    """guild -> the tally a pass fills, for every guild GUILD_FOCUS names."""
    out = {}
    for m in members or ():
        word = focus_of(m.guild, focus)
        if not word or m.role not in (MAINTENANCE, SUMMONER, RAIDER):
            continue
        tally = out.setdefault(
            m.guild,
            {"focus": word, "members": 0, "craft": 0, "farm": 0, "gathering": 0},
        )
        tally["members"] += 1
    return out


def _count_focus(tally, m, step, fields):
    """Count a craft-focus member's craft or farm step, or its stand in its
    field, into the guild's tally."""
    t = tally.get(m.guild)
    if t is None or t["focus"] != CRAFT_FOCUS:
        return
    if step is not None and step.action in ("craft", "farm"):
        t[step.action] += 1
    elif step is None and fields.get(m.name) and _near(m, fields[m.name], FIELD_REACH):
        t["gathering"] += 1


def focus_lines(plan_result) -> list:
    """One sentence per named guild: its focus and what its members took."""
    out = []
    for guild, t in sorted((plan_result.focus or {}).items()):
        if t["focus"] == CRAFT_FOCUS:
            out.append(
                "%s: focus craft: %d member(s); %d took a craft step, %d a "
                "farm step, %d gather in their field"
                % (guild, t["members"], t["craft"], t["farm"], t["gathering"])
            )
        else:
            out.append(
                "%s: focus dungeon: %d member(s) keep their jobs; the guild "
                "social pass's dungeon asks and runs are unchanged"
                % (guild, t["members"])
            )
    return out


def _own_trade_step(m, spot, recent, cap):
    """A craft-focus member short of its natural restart: it casts what it
    carries, else walks to its field. Nothing it does is counted as given."""
    if not _cooling(m, "craft", recent):
        step, _note = _craft_or_room(m, None, recent, cap, {}, "")
        if step:
            return step, step.said, ""
    step, doing = _gathering_step(m, spot, recent, cap)
    if step:
        return step, step.said, ""
    return None, doing + " (craft focus; not natural yet, so it gives nothing)", ""


def _crafting_job(
    m, trades, fields, doors, pending, crafters, master, kept, recent, cap
):
    """A natural member of a craft-focus guild: a maintenance member's work.
    A summoner that knows the ritual and has a door keeps its door."""
    if m.role == SUMMONER and RITUAL_OF_SUMMONING in m.known and m.name in doors:
        return _summoner_step(m, doors, pending, crafters, master, kept, recent, cap)
    return _maintenance_step(
        m, trades, fields, crafters, master, kept, recent, cap, crafting=True
    )


# ---------------------------------------------------------------------------
# THE PLAN.


def _maintenance_step(
    m, trades, fields, crafters, master, kept, recent, cap, crafting=False
):
    """(step or None, what it does now, a note or "")."""
    notes = []
    step, why = _train_step(m, trades, cap, recent)
    if step:
        return step, step.said, ""
    if why:
        notes.append(why)
    step = _learn_step(m, cap, recent)
    if step:
        return step, step.said, ""
    if not _cooling(m, "tool", recent):
        step, why = _tool_step(m, cap)
        if step:
            return step, step.said, ""
        if why:
            notes.append(why)
    if not _cooling(m, "reagent", recent):
        step = _reagent_or_room(m, kept, recent, cap, crafters, master)
        if step:
            return step, step.said, ""
    if not _cooling(m, "craft", recent):
        step, why = _craft_or_room(m, kept, recent, cap, crafters, master)
        if step:
            return step, step.said, ""
        if why:
            notes.append(why)
    shared = _shared_step(m, crafters, master, kept, recent, cap, crafting)
    if shared[0]:
        return shared
    if shared[2]:
        notes.append(shared[2])
    step, doing = _gathering_step(m, fields.get(m.name), recent, cap)
    if step:
        return step, step.said, ""
    return None, doing, "; ".join(notes)


def _gathering_step(m, spot, recent, cap):
    """(step or None, what a maintenance member gathers now)."""
    gathering = [SKILL_NAMES[s] for s in GATHERING if m.holds(s)]
    if spot is not None and not _near(m, spot, FIELD_REACH):
        if not _cooling(m, "farm", recent):
            said = "%s walks to %s to gather (%s)" % (
                m.name,
                spot.name or "a field",
                spot.why,
            )
            return _spot_step(m, spot, "farm", cap, said), said
    if spot is not None:
        doing = "gathers %s at %s" % (
            " and ".join(gathering) or "what it can",
            spot.name,
        )
    elif gathering:
        doing = "gathers %s where it levels" % " and ".join(gathering)
    else:
        doing = "levels, and learns its trades once it can pay a trainer"
    return None, doing


def _shared_step(m, crafters, master, kept, recent, cap, crafting=False):
    """Post, then sell: what every role does with what it carries. A post
    that waits names why, and the sale still goes."""
    why = ""
    if not _cooling(m, "post", recent):
        step, why = _post_step(m, crafters, master, kept, cap, crafting)
        if step:
            return step, step.said, ""
    if not _sale_cooling(m, "sell", recent):
        step = _sell_step(m, kept, cap, recent)
        if step:
            return step, step.said, ""
    return None, "", why


def _summoner_step(m, doors, pending, crafters, master, kept, recent, cap):
    shared = _shared_step(m, crafters, master, kept, recent, cap)
    if shared[0]:
        return shared
    gap = _ritual_gap(m)
    if gap:
        return None, gap, shared[2]
    door = doors.get(m.name)
    if door is None:
        return None, "knows the ritual; no door fits its level yet", shared[2]
    shards = "" if m.carries(SOUL_SHARD) else "; carries no Soul Shard yet"
    if m.name in pending:
        return None, "answers a summon at %s" % door.place, ""
    if m.x is None or m.y is None:
        return None, "serves %s; where it stands is not read this pass" % door.place, ""
    if door.on_call:
        return _on_call_step(m, door, recent, cap, shards)
    return _farm_door_step(m, door, recent, cap, shards)


def _farm_door_step(m, door, recent, cap, shards):
    """Return the walk or farm step for a summoner spread over the doors."""
    if door.stone is not None and not _near(m, door.stone, DOOR_REACH):
        if not _cooling(m, "door", recent):
            said = (
                "%s walks to the meeting stone at %s to farm there between summons"
                % (
                    m.name,
                    door.place,
                )
            )
            return _spot_step(m, door.stone, "door", cap, said), said, ""
    return (
        None,
        "farms near the meeting stone at %s between summons%s" % (door.place, shards),
        "",
    )


def _ritual_gap(m) -> str:
    """What a summoner still lacks before it can cast the ritual; "" when ready."""
    if m.level < RITUAL_LEVEL:
        return "levels toward Ritual of Summoning at %d" % RITUAL_LEVEL
    if RITUAL_OF_SUMMONING not in m.known:
        return "has the level for Ritual of Summoning and has not learned it at a warlock trainer"
    return ""


def _on_call_step(m, door, recent, cap, shards):
    """Return the stand or wait step for the summoner assigned to campaign duty."""
    # assign_doors only puts a summoner on call at a door with a stone, but a
    # Door's stone is optional: without one there is no stone to name.
    if door.stone is None:
        return None, "waits on call for %s%s" % (door.place, shards), ""
    if not _near(m, door.stone, ON_CALL_REACH):
        if not _cooling(m, "door", recent):
            said = "%s waits on call at the meeting stone at %s" % (
                m.name,
                door.place,
            )
            return _spot_step(m, door.stone, "door", cap, said), said, ""
    return (
        None,
        "waits on call at the meeting stone at %s%s" % (door.place, shards),
        "",
    )


def plan(members, *, sale_ok=None, musters=(), **kwargs):
    """`_plan`, with the loot policy's read of this pass (`sale_policy`, #1592)
    held for it: `sale_ok` is bridge._guild_sale_policy's answer. The sale trips
    of the seats in `musters` (Muster) are planned under the same read."""
    with sale_policy(sale_ok):
        result = _plan(members, **kwargs)
        if not musters:
            return result
        trips = muster_sale_steps(
            members,
            musters,
            kwargs.get("kept", None),
            kwargs.get("recent", ()),
            kwargs.get("cap", guildroute.MAIL_RUN_YARDS),
        )
        return replace(result, muster_sales=trips)


def _plan(
    members,
    *,
    masters=None,
    crafters=None,
    fields=None,
    doors=None,
    pending=(),
    kept=None,
    recent=(),
    busy=(),
    cap=guildroute.MAIL_RUN_YARDS,
    per_guild=STEPS_PER_GUILD,
    unclaimed=(),
    banks=None,
    gear=None,
    mail=None,
    pvp=None,
    leveling=None,
    focus=None,
    classes=None,
    hunts=None,
    now=0.0,
    far_slots=None,
    cross_slots=None,
    cross_held=None,
    owing=None,
    ashore_since=None,
    still=None,
    supply=None,
    class_reagents=None,
    spell_reagents=None,
    pets=None,
    asks=(),
    weapons=None,
    equip_room=None,
    mounts=None,
    loops=None,
    risks=None,
    avoided=None,
    idle_shut=None,
    deadly_homes=None,
    bags=None,
    class_candidates=(),
    family_candidates=(),
    family_holds=None,
    campaign="",
    family_members=(),
    family_danger=None,
    blackrock_idle=None,
    grouped=(),
    in_run=(),
    raid_active_guilds=(),
    potion_leaves=None,
    leave_stops=(False, ()),
) -> JobsPlan:
    """Every member's job this pass, and the steps to start.

    `masters` guild -> guild master; `crafters` guild -> {skill: [(family
    name, value)]}; `fields` name -> Spot a maintenance member gathers at;
    `doors` name -> Door (assign_doors); `pending` names a summon waits on;
    `kept` keep.Reservations; `recent` Recent rows; `busy`
    names another pass has on a walk; `unclaimed` names family members with a
    materials post still unopened in their mailbox (`without_unclaimed`);
    `banks` the guilds that own a guild bank tab, None when unread; `gear`
    name -> (gearup facts, vendor rows in reach) for gear-short members;
    `bags` name -> a capacity-recovery step (guildbags), after class quests;
    `mail` name -> the mail commands (mailrun) waiting at its mailbox;
    `pvp` name -> (pvpgear.Aim, pvpgear.Move) for members playing PvP for an
    upgrade (#589); `leveling` the guildlevel.World a member who has outgrown
    its zone is walked to a quest hub from, None to take no level step;
    `focus` guild -> focus word (parse_focus), None or {} for every guild's
    ordinary job; `classes` the classquest.Book of every class quest, None to
    take no class quest step; `hunts` the classquest.Hunts clock (None keeps no
    clock, so no hunt ever stalls) and `now` its time in seconds; `far_slots`
    the far walks the realm can still take (None when not counted): class
    quest walks past it wait; `cross_slots` the crossings it can still take
    (None when not counted), shared by every step that rides a boat or
    zeppelin (_Boats). Among seats that owe a class quest, members
    without a recent class action come before those whose last class action is
    older; class_priority and level break ties. Settled seats keep their normal
    role, guild and name order. `owing` the classquest.Owing clock (None keeps
    none, so a hold never lapses within one
    call); `still` name -> minutes the member has stood on one spot
    (standstill.py), None to read no stand (stood_still_step); `supply` name
    -> the food and drink sold in reach of a member short of them
    (restsupply.py, supply_step); `pets` name -> the tameable beasts around a
    hunter that knows Tame Beast and has no pet (hunterpet.py, pet_step);
    `asks` the QuestAsk rows of the class quest asks lately (class_ask_streak);
    `weapons` name -> weaponskill.Offer for a member carrying a weapon it has
    no skill for (weapon_step);
    `mounts` name -> mountbuy.Facts for a member with riding and no mount
    (mount_step);
    `equip_room` name -> (free slots needed, what for) for members too full to
    put an upgrade on (gear.equip_room, equip_room_step);
    `loops` name -> deathloop.Loop for a member dying over and over in one zone
    (death_loop_first), None or {} for none; `risks` name -> deathloop.Risk
    for a member heading into a loop (death_risk_first, #2591), None or {}
    for none; `avoided` name -> the zones a formed loop leaves avoided for
    that member until a level gain or deathloop.AVOID_SECONDS (deathloop.avoided_zones), None or {} for
    none; `campaign` the family's
    campaign door (the bridge's _guild_campaign_door), "" for none, which
    keeps a roster member's death loop escape off the level walk (level_step);
    `family_members` the roster family members (role FAMILY) whose family is
    between runs, planned in the shared fair class-step order but kept to the
    bounded family path (familyclass.py, #2336).
    `class_candidates` members absent from the lineup: they receive only a
    class quest step, never an ordinary guild job. Their named holds are in
    `JobsPlan.class_holds` for the bridge's roster status log.
    `family_candidates` and `family_holds` report owed family class quests
    that their separate between-run planner deliberately leaves waiting.
    """
    masters = bank_masters(masters or {}, banks, unclaimed)
    crafters = without_unclaimed(crafters or {}, unclaimed)
    fields = fields or {}
    doors = doors or {}
    busy = {str(n) for n in busy or ()}
    pending = {str(n) for n in pending or ()}
    # THE GUINEA PIGS (#2398): one test crafter per trade and guild, marked on
    # the member so a new craft path staged CORPS reaches only them.
    pigs = guineapig.pick(members)
    members = [
        replace(
            m,
            pig_skills=guineapig.skills_of(pigs, m.guild, m.name),
            reagent_entries=(
                m.reagent_entries
                | classreagents.entries_for_known(m.known, spell_reagents, CRAFT_SPELLS)
                if spell_reagents
                else m.reagent_entries
            ),
        )
        for m in members
    ]
    members = with_potion_leave(
        members,
        classes,
        recent,
        cap,
        now,
        potion_leaves,
        stops=leave_stops,
        busy=busy,
    )
    members = with_class_leave(members, classes, recent, now, owing)
    inputs = _PlanInputs(
        members=members,
        pigs=pigs,
        class_candidates=tuple(class_candidates or ()),
        family_candidates=tuple(family_candidates or ()),
        family_members=tuple(family_members or ()),
        family_holds=family_holds,
        family_danger=family_danger,
        masters=masters,
        crafters=crafters,
        fields=fields,
        doors=doors,
        pending=pending,
        kept=kept,
        recent=recent,
        cap=cap,
        per_guild=per_guild,
        gear=gear,
        mail=mail,
        pvp=pvp,
        leveling=leveling,
        focus=focus,
        classes=classes,
        hunts=hunts,
        now=now,
        far_slots=far_slots,
        owing=owing,
        ashore_since={} if ashore_since is None else ashore_since,
        still=still,
        supply=supply,
        class_reagents=class_reagents,
        spell_reagents=spell_reagents,
        pets=pets,
        asks=asks,
        weapons=weapons,
        equip_room=equip_room,
        mounts=mounts,
        loops=loops,
        risks=risks,
        avoided=avoided,
        idle_shut=idle_shut,
        deadly_homes=deadly_homes,
        bags=bags,
        campaign=campaign,
        blackrock_idle=blackrock_idle or {},
        grouped=frozenset(str(n) for n in (grouped or ())),
        in_run=frozenset(str(n) for n in (in_run or ())),
        raid_active_guilds=frozenset(str(g) for g in (raid_active_guilds or ())),
    )
    state = _PlannerState(
        counters=_plan_counters(),
        far=classquest.FarSlots(far_slots) if far_slots is not None else None,
        boats=_Boats(
            classquest.CrossSlots(cross_slots, cross_held),
            loops,
            crossed_recently(recent, loops),
        ),
        busy=busy,
        preexisting_busy=set(busy),
        trades=_plan_trades(members, recent, focus),
        tally=_focus_tally(members, focus),
    )
    state.assigned = _lay_assigned_trades(members, crafters, state.trades)
    _plan_members(inputs, state)
    _grant_crossings(inputs, state)
    _start_standing_steps(inputs, state)
    _evacuate_blackrock_idlers(inputs, state)
    return _finish_plan(inputs, state)


@dataclass(frozen=True)
class _PlanInputs:
    members: Any
    pigs: Any
    class_candidates: Any
    family_candidates: Any
    family_members: Any
    family_holds: Any
    family_danger: Any
    masters: Any
    crafters: Any
    fields: Any
    doors: Any
    pending: Any
    kept: Any
    recent: Any
    cap: Any
    per_guild: Any
    gear: Any
    mail: Any
    pvp: Any
    leveling: Any
    focus: Any
    classes: Any
    hunts: Any
    now: Any
    far_slots: Any
    owing: Any
    ashore_since: Any
    still: Any
    supply: Any
    class_reagents: Any
    spell_reagents: Any
    pets: Any
    asks: Any
    weapons: Any
    equip_room: Any
    mounts: Any
    loops: Any
    risks: Any
    avoided: Any
    idle_shut: Any
    bags: Any
    campaign: Any
    deadly_homes: Any = None
    blackrock_idle: Any = None
    grouped: Any = frozenset()
    in_run: Any = frozenset()
    raid_active_guilds: Any = frozenset()


@dataclass
class _PlannerState:
    counters: dict
    far: Any
    boats: Any
    busy: set
    preexisting_busy: set
    trades: dict
    tally: dict
    assigned: dict = field(default_factory=dict)
    steps: list = field(default_factory=list)
    lines: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    helps: list = field(default_factory=list)
    ask_yields: list = field(default_factory=list)
    gear_holds: list = field(default_factory=list)
    class_holds: dict = field(default_factory=dict)
    refused: dict = field(default_factory=dict)
    class_instead: list = field(default_factory=list)
    standing: list = field(default_factory=list)  # (member, step, held class step)
    left_out: set = field(default_factory=set)  # names (_own_error_only)
    # (guild, _bag_turn) -> names
    due_full_bags: dict = field(default_factory=dict)
    # name -> guild of a seat whose bag step got no turn
    no_bag_turn: dict = field(default_factory=dict)


# ONE MEMBER'S ERROR IS ITS OWN (#4469). An AttributeError in one member's class
# move ended the pass of its whole family, and in a guild's pass it would have
# ended it for every member. A member's planning writes as it goes: it counts a
# step against its guild, takes a far walk, a hunt or a crossing, marks itself
# busy and moves its hunt clock. So each member is planned on books that are
# copied first and put back when it raises, and the members after it are planned
# as if it had never been asked. Planning the pass again without it was the
# other way: it doubles the time on the event loop for each such member, and the
# owing clock writes to the database as it is read.
def _copied(part):
    """A copy of a pass's books: every container and slot count in them is
    copied, the frozen steps, moves and strings they hold are shared."""
    if isinstance(part, dict):
        return {key: _copied(value) for key, value in part.items()}
    if isinstance(part, (list, set)):
        return type(part)(part)
    if isinstance(part, (_PlannerState, _Boats, classquest.FarSlots, classquest.Hunts)):
        twin = copy.copy(part)
        vars(twin).update({key: _copied(value) for key, value in vars(part).items()})
        return twin
    return part


@contextlib.contextmanager
def _own_error_only(name, inputs, state):
    """Keep what one member's planning raises to that member: put back what it
    took, name it in the pass's `left_out`, and log its traceback at ERROR,
    every pass it happens. A step it was given in an earlier part of the pass
    stands. Reads after the block go through `state`: its parts are replaced."""
    books = [(b, _copied(b)) for b in (state, inputs.hunts) if b is not None]
    try:
        yield
    except Exception as error:
        for book, before in books:
            vars(book).update(vars(before))
        said = "%s is left out of the rest of this pass: planning it raised %s" % (
            name,
            type(error).__name__,
        )
        state.left_out.add(name)
        if all(step.holder != name for step in state.steps):
            state.lines[name] = said
        log.exception("guild jobs: %s", said, extra={"member": name})


def _plan_counters():
    """Fresh allowance counters for one planner pass."""
    return {
        key: {}
        for key in (
            "jobs",
            "wear",
            "gear",
            "train",
            "profession",
            "craft",
            "pvp",
            "level",
            "cross",
            "classquest",
            "room",
            "supply",
            "classreagents",
            "inn",
            "pet",
            "escape",
            "attune",
            "flightpoint",
            "standing",
            "seatbag",
            "seatsell",
            "honorpotion",
        )
    }


def _plan_trades(members, recent, focus):
    """Choose gathering trades and apply the guild's focus assignments."""
    tailors = choose_tailors(members)
    alchemists = choose_alchemists(members, tailors, recent)
    cooks = choose_cooks(members, recent, tailors, alchemists)
    trades = cloth_trades(
        split_trades(members, tailors, alchemists), tailors, alchemists, cooks
    )
    trades.update(focus_trades(members, focus))
    return trades


def _all_plan_members(inputs):
    """Include roster members and candidates omitted from the lineup."""
    return list(inputs.members) + list(inputs.class_candidates)


def _seat_bag_due(m) -> bool:
    """Whether a raid seat counts as due for full-bag reservation: either 0
    free slots, or under SEAT_BAG_FLOOR (8) with at least SEAT_DUE_MIN_SALES
    (3) planned sale stacks (#1813)."""
    if m.role != RAIDER or m.free_slots is None:
        return False
    free = int(m.free_slots)
    if free == 0:
        return True
    return 0 < free < SEAT_BAG_FLOOR and len(m.plan_sales or ()) >= SEAT_DUE_MIN_SALES


def _bag_turn_due(m) -> bool:
    """Whether a raid seat's bag turn is kept for it: full bags, or its own class
    tools in the bank."""
    return _seat_bag_due(m) or (m.role == RAIDER and bool(m.banked_tools))


def sale_due(members) -> frozenset:
    """The raid seats under SEAT_BAG_FLOOR free slots whose plan sells at least
    SEAT_DUE_MIN_SALES stacks: one visit to a vendor would give them room, so a
    guild run waits for it (guildrun.unsold_since_run, #3731). A full seat with
    less to sell is not named: no vendor could help it."""
    return frozenset(
        m.name
        for m in members or ()
        if _seat_bag_due(m) and len(m.plan_sales or ()) >= SEAT_DUE_MIN_SALES
    )


def _plan_members(inputs, state):
    """Plan members in the shared fair order, preserving each member's rungs."""
    all_members = _all_plan_members(inputs)
    planning_members = [m for m in all_members if m.role != FAMILY] + list(
        inputs.family_members
    )
    class_eligible = set()
    for m in planning_members:
        with _own_error_only(m.name, inputs, state):
            if _class_eligible(m, inputs):
                class_eligible.add(m.name)
            if _bag_turn_due(m) and m.name not in state.busy:
                due = seat_loop_first(m, inputs.kept, inputs.recent, inputs.cap)
                if due is not None and not (m.flying and _leaves_the_spot(due)):
                    key = (m.guild, _bag_turn(due))
                    state.due_full_bags.setdefault(key, set()).add(m.name)
    ordered = _class_ordered(
        [m for m in planning_members if m.name not in state.left_out],
        inputs.classes,
        inputs.recent,
        class_eligible=class_eligible,
    )
    for member in ordered:
        with _own_error_only(member.name, inputs, state):
            _plan_ordered_member(member, inputs, state)
        _return_unused_far(member.name, state)


def _return_unused_far(name, state) -> None:
    """Give back the far walk slot `name` took for a step it did not start.

    A rung takes the slot while it reads its step, and the step can still fall
    away after that: the member asks for help or makes bag room instead, a later
    gate drops the walk, or planning it raised. Each lost slot was one fewer
    for the members read after it, so class quests waited for a slot while the
    realm had most of them free (#4431)."""
    if state.far is None or name not in state.far.holders:
        return
    if not any(
        step.holder == name and any(map(_far_walk_command, _step_walks(step)))
        for step in state.steps
    ):
        state.far.release(name)


def _class_eligible(m, inputs) -> bool:
    """Whether the member owes a class quest this pass may offer it."""
    if m.role == FAMILY and not familyclass.enabled():
        return False
    owed = _planned_class_owed(
        m, inputs.classes, inputs.recent, inputs.hunts, inputs.now, inputs.asks
    )
    return owed is not None


def _plan_ordered_member(member, inputs, state):
    """Dispatch one ordered seat to its class-only or full job planner."""
    if member.role == BANKER:
        _plan_banker_member(member, inputs, state)
        return
    member = with_class_ashore(member, inputs)
    member = with_stone_shut(member, inputs.idle_shut, inputs.deadly_homes)
    if member.role == UNASSIGNED and _plan_unassigned_escape(member, inputs, state):
        return
    if member.role == UNASSIGNED and _plan_roamer_out(member, inputs, state):
        return
    if member.role == UNASSIGNED and inputs.classes is not None:
        why = _plan_class_only_member(
            member,
            inputs.classes,
            inputs.recent,
            inputs.cap,
            inputs.hunts,
            inputs.now,
            state.far,
            inputs.kept,
            inputs.crafters,
            str(inputs.masters.get(member.guild) or ""),
            inputs.asks,
            state.counters,
            inputs.per_guild,
            state.busy,
            state.steps,
            state.lines,
            state.notes,
            state.helps,
            state.ask_yields,
            _offer_for(inputs.pets, member.name),
            loop=_offer_for(inputs.loops, member.name),
            avoid_zones=_member_value(inputs.avoided, member.name, ()),
            boats=state.boats,
            flights=_flights(inputs.leveling),
        )
        if why:
            state.class_holds[member.name] = why
        elif not any(s.holder == member.name for s in state.steps):
            _idle_shut_escape(member, inputs, state)
        return
    if member.role == UNASSIGNED:
        _idle_shut_escape(member, inputs, state)
        return
    if member.role == FAMILY:
        _plan_family_class_member(
            member,
            (
                inputs.classes,
                inputs.recent,
                inputs.cap,
                inputs.now,
                state.far,
                inputs.kept,
                inputs.crafters,
                inputs.masters,
            ),
            (state.counters, state.busy, inputs.per_guild),
            state.steps,
            state.lines,
            state.notes,
            state.class_holds,
            inputs.family_danger,
            mounts=inputs.mounts,
            loop=_offer_for(inputs.loops, member.name),
            avoid_zones=_member_value(inputs.avoided, member.name, ()),
            boats=state.boats,
            hunts=_trip_hunts(member, inputs),
        )
        return
    if member.role in (MAINTENANCE, SUMMONER, RAIDER):
        _plan_roster_member(member, inputs, state)


def _trip_hunts(member, inputs):
    """The hunts' clock for a head on its class quest trip (headtrip.py); between
    two runs no family member hunts, so any other has none."""
    return inputs.hunts if member.class_trip else None


def _plan_unassigned_escape(member, inputs, state) -> bool:
    """True when a member outside the lineup was issued its death-ground escape.

    A seat the lineup did not place was offered a class step only, so a looper
    among them never saw the escape (#2152). The same escape runs with no
    listed loop while the member stands in a zone its deaths already avoid.
    The hearth and the walk out are the only rungs it is offered here;
    anything else stays class-only."""
    loop = _offer_for(inputs.loops, member.name)
    avoided = _member_value(inputs.avoided, member.name, ())
    if loop is None and not _stands_in_avoided(member, avoided):
        return False
    found = death_loop_first(
        member,
        loop,
        inputs.leveling,
        inputs.recent,
        inputs.cap,
        inputs.campaign,
        _offer_for(inputs.supply, member.name),
        inputs.kept,
        inputs.classes,
        mates=inputs.members,
        looping=_member_map_keys(inputs.loops),
        avoided_zones=avoided,
    )
    if found is None or found[0] is None or found[0].action not in _ESCAPE_ACTIONS:
        return False
    step, doing, note, _extra = found
    if note:
        state.notes.append(note)
    state.lines[member.name] = doing
    _commit_roster_step(member, step, inputs, state)
    return True


def _plan_roamer_out(member, inputs, state) -> bool:
    """True when a solo seat outside the lineup was walked out of a zone whose
    roaming elites reach its level, or held with no class step while that walk
    waits (#3500).

    The unassigned seat's only rung out of a kill zone was its death loop's
    escape (#2152), and the loop needs MIN_DEATHS deaths in one hour
    (deathloop.py): a devilsaur patrol kills a lone bot two or three times an
    hour, so Drogg died twelve times over two days in Un'Goro and never
    formed one. The zone read itself is the proof of danger — the same
    guildlevel.roamer_why the level rung walks a roster member out by — and
    the walk is the same level_step, whose choose never picks a roamer hub.
    While the walk waits (its cooldown, a way that has killed the member, no
    hub in reach, or it already stands at the flight master) the seat holds:
    no class step goes out over it, the death loop's discipline without
    waiting for five deaths in an hour. A member of a group keeps working
    with it (the ticket's full group still may), and a member its death loop
    already owns is left to that path."""
    world = inputs.leveling
    if world is None or _offer_for(inputs.loops, member.name) is not None:
        return False
    if not member.online or not member.alive or member.in_combat:
        return False
    if member.grouped or int(member.level or 0) >= guildlevel.LEVEL_CAP:
        return False
    if not guildlevel.roamer_why(member.level, member.zone_id, _roamers(world, member)):
        return False
    step, doing, note, quiet = _level_decision(member, world, inputs.recent, inputs.cap)
    if step is None:
        held = "%s plans no class step while it leaves the roaming elite: %s" % (
            member.name,
            note or quiet or doing or "its walk out waits",
        )
        state.lines[member.name] = held
        state.notes.append(held)
        return True
    state.lines[member.name] = doing
    if note:
        state.notes.append(note)
    _commit_roster_step(member, step, inputs, state)
    return True


def _sale_first(member, inputs, state):
    """tools_before_quest's or seat_sale_before_quest's step while the guild has
    a turn for it this pass, else None: a seat without a turn goes on with its
    class quest."""
    step = tools_before_quest(
        member, inputs.recent, inputs.cap
    ) or seat_sale_before_quest(
        member, inputs.classes, inputs.kept, inputs.recent, inputs.cap
    )
    return _with_a_turn(member, step, inputs, state)


def _ration_first(member, inputs, state):
    """ration_before_quest's step while the guild has a turn for it this pass,
    else None: a member without a turn goes on with its class quest."""
    offer = _offer_for(inputs.supply, member.name)
    step = ration_before_quest(member, offer, inputs)
    return _with_a_turn(member, step, inputs, state)


def _trip_before_quest(member, inputs, state):
    """The one trip a member makes ahead of its class quest this pass, or None."""
    return _sale_first(member, inputs, state) or _ration_first(member, inputs, state)


def _with_a_turn(member, step, inputs, state):
    """`step` when its guild has a turn left for it this pass and nothing holds
    it, else None. Asked before a rung ahead of the class quest answers: the
    commit gives no second step to a member whose refused step was no class
    quest's (below_class_instead), so it would stand with neither."""
    if step is None:
        return None
    started, allowance = _allowance(
        step, state.counters, inputs.per_guild, inputs.loops
    )
    limit = _seat_bag_limit(member, step, allowance, state)
    loop = _offer_for(inputs.loops, member.name)
    held = (
        _step_refusal(member, state.busy, started, limit, step)
        or state.boats.slots.held_line(member.name, retrygate.first_command(step))
        or job_walk_held(member, step, inputs.recent, loop)
    )
    return None if held else step


def _roster_member_step(member, inputs, state, class_waits=False):
    """_member_step for one member of the pass, on what its guild still has.
    `class_waits` leaves out the class quest rung (below_class_instead)."""
    level_room = LevelRoom(
        walks=state.counters["level"].get(member.guild, 0) < guildlevel.STEPS_PER_GUILD,
        crossings=state.counters["cross"].get(member.guild, 0) < CROSS_STEPS_PER_GUILD,
    )
    return _member_step(
        member,
        _member_value(inputs.gear, member.name),
        _member_value(inputs.mail, member.name, ()),
        state.trades,
        inputs.fields,
        inputs.doors,
        inputs.pending,
        inputs.crafters,
        str(inputs.masters.get(member.guild) or ""),
        inputs.kept,
        inputs.recent,
        inputs.cap,
        _offer_for(inputs.pvp, member.name),
        inputs.leveling,
        crafting(member, inputs.focus),
        inputs.classes,
        inputs.hunts,
        inputs.now,
        state.far,
        level_room,
        int(_member_value(inputs.still, member.name, 0)),
        _offer_for(inputs.supply, member.name),
        _offer_for(inputs.pets, member.name),
        _offer_for(inputs.weapons, member.name),
        _member_room_offer(member, inputs, state),
        _offer_for(inputs.mounts, member.name),
        _offer_for(inputs.loops, member.name),
        _offer_for(inputs.bags, member.name),
        inputs.campaign,
        mates=inputs.members,
        looping=_member_map_keys(inputs.loops),
        assigned=state.assigned,
        risk=_offer_for(inputs.risks, member.name),
        avoided_zones=_member_value(inputs.avoided, member.name, ()),
        class_reagents=_offer_for(inputs.class_reagents, member.name),
        spell_reagents=inputs.spell_reagents,
        class_waits=class_waits,
        sale_first=None if class_waits else _trip_before_quest(member, inputs, state),
    )


def _bag_errand_waiting(member, inputs) -> bool:
    """Whether `member` has a bag errand due or cooling that could need its
    hearthstone (Guard 4 of #4341)."""
    return bool(
        member.plan_sales
        or member.plan_bank
        or member.plan_destroy
        or member.banked_gifts
        or member.banked_herbs
        or member.banked_tools
        or _offer_for(inputs.bags, member.name) is not None
        or _offer_for(inputs.equip_room, member.name) is not None
    )


def _idle_shut_escape(member, inputs, state) -> bool:
    """Leave an open-world zone shut for a level-60 member with no job (#4341).

    Called only after class quest, attunement, raid, and errand rungs returned
    no step (Guard 1), so an idle-shut zone never turns away real work. A raid
    seat of an order under way is already in `state.busy` (and excluded from
    `inputs.idle_shut`), and a member with a bag errand waiting walks out
    without burning its hearthstone (Guard 4)."""
    if int(member.level or 0) < guildlevel.LEVEL_CAP or member.grouped:
        return False
    if member.name in state.busy:
        return False
    shut = _member_value(inputs.idle_shut, member.name, ())
    if not (_in_the_open(member) and _stands_in_avoided(member, shut)):
        return False
    avoided = _avoid_ids(_member_value(inputs.avoided, member.name, ())) | _avoid_ids(
        shut
    )
    if _bag_errand_waiting(member, inputs):
        step, doing, note = level_step(
            member,
            inputs.leveling,
            inputs.recent,
            inputs.cap,
            None,
            inputs.campaign,
            avoid_zones=avoided,
        )
        if step is None:
            return False
        if note:
            state.notes.append(note)
        state.lines[member.name] = doing
        _commit_roster_step(member, step, inputs, state)
        return True
    found = death_loop_first(
        member,
        None,
        inputs.leveling,
        inputs.recent,
        inputs.cap,
        inputs.campaign,
        _offer_for(inputs.supply, member.name),
        inputs.kept,
        inputs.classes,
        mates=inputs.members,
        looping=_member_map_keys(inputs.loops),
        avoided_zones=avoided,
    )
    if found is None or found[0] is None or found[0].action not in _ESCAPE_ACTIONS:
        return False
    step, doing, note, _extra = found
    if note:
        state.notes.append(note)
    state.lines[member.name] = doing
    _commit_roster_step(member, step, inputs, state)
    return True


def _plan_roster_member(member, inputs, state):
    """Choose, report, and commit one member's ordinary job."""
    master = str(inputs.masters.get(member.guild) or "")
    step, doing, note, gear_why = _roster_member_step(member, inputs, state)
    if _raid_boat(member, step, inputs, state):
        return
    asked, yielded = class_asking(
        member, inputs.classes, inputs.hunts, inputs.now, inputs.recent, inputs.asks
    )
    room = class_help_room(
        member,
        asked,
        inputs.asks,
        inputs.classes,
        inputs.recent,
        inputs.cap,
        inputs.kept,
        inputs.crafters,
        master,
    )
    if room is not None:
        room_step, room_doing, room_note = room
        note = _join(note, room_note)
        if room_step is not None or room_doing:
            asked = []
            step, doing = room_step, room_doing
    state.helps.extend(asked)
    state.ask_yields.extend(yielded)
    if asked:
        step, doing = None, asking_line(member, asked)
    state.lines[member.name] = doing
    if note:
        state.notes.append(note)
    if gear_why:
        state.gear_holds.append(gear_why)
    if step is None:
        if not asked and _idle_shut_escape(member, inputs, state):
            return
        raid_vendor_hold = vendor_fallback_hold_note(member, inputs.recent, inputs.cap)
        if raid_vendor_hold:
            state.notes.append(raid_vendor_hold)
            if not doing:
                state.lines[member.name] = raid_vendor_hold
        _count_focus(state.tally, member, None, inputs.fields)
        return
    _commit_roster_step(member, step, inputs, state)


def _plan_banker_member(member, inputs, state):
    """A banker's one step (bankerloop.py): home, its post, its bags. Never a
    class quest, a level walk, a trade or a gear step."""
    step, doing = _banker_step(
        member,
        _member_value(inputs.mail, member.name, ()),
        inputs.kept,
        inputs.recent,
        inputs.cap,
    )
    state.lines[member.name] = doing
    if step is not None:
        _commit_roster_step(member, step, inputs, state)


def _banker_step(m, mail, kept, recent, cap):
    """(the banker's step or None, a line saying what it does)."""
    if not (m.eligible and m.online and m.alive and not m.in_combat):
        return None, "%s waits in the vault city" % m.name
    if not bankerloop.at_home(m):
        return _banker_home_step(m, recent, cap), "%s goes back to its vault" % m.name
    step = _collect_first(m, mail, recent, cap)
    if step is not None:
        return step, step.said
    # A banker sells true junk only and never destroys what it holds.
    junk = replace(m, plan_sales=bankerloop.junk_only(m.plan_sales), plan_destroy=())
    step = seat_loop_first(junk, kept, recent, cap)
    if step is not None:
        return step, step.said
    return None, "%s keeps the guild's stock in the vault city" % m.name


def _banker_home_step(m, recent, cap):
    """The walk back to the vault, or the hearth when the vault is not on its
    map or not known; once per HOME_COOLDOWN_MINUTES either way."""
    if any(
        r.name == m.name
        and r.action in (bankerloop.ACTION, "hearth")
        and int(r.age_minutes) < bankerloop.HOME_COOLDOWN_MINUTES
        for r in recent or ()
    ):
        return None
    vault = m.vault
    if (
        vault is not None
        and m.map_id is not None
        and int(vault.map_id) == int(m.map_id)
    ):
        return _spot_step(
            m,
            vault,
            bankerloop.ACTION,
            cap,
            "%s walks back to the guild vault" % m.name,
        )
    return hearth_step(m)


def _member_value(mapping, key, default=None):
    """Read one member's value from an optional planner map."""
    return (mapping or {}).get(key, default)


def _member_map_keys(mapping):
    """Return names in an optional member map without changing its order."""
    return tuple((mapping or {}).keys())


def _member_room_offer(member, inputs, state):
    """Leave the make-room offer unused after its per-guild allowance fills."""
    if state.counters["room"].get(member.guild, 0) >= ROOM_STEPS_PER_GUILD:
        return None
    return _member_value(inputs.equip_room, member.name)


def _bag_turn(step) -> str:
    """The counter a seat's bag step takes its turn from: a sale has its own."""
    return "seatsell" if step.action == SEAT_SELL_ACTION else "seatbag"


def _bag_waits(state) -> tuple:
    """One line per guild naming the seats left without a bag turn. A seat given
    another step in its place does not wait."""
    started = {step.holder for step in state.steps}
    waiting: dict[str, list] = {}
    for name, guild in sorted(state.no_bag_turn.items()):
        if name not in started:
            waiting.setdefault(guild, []).append(name)
    return tuple(
        "%s: %d seat(s) wait for a bag turn: %s" % (guild, len(names), ", ".join(names))
        for guild, names in sorted(waiting.items())
    )


def _seat_bag_limit(member, step, allowance, state):
    """Keep bag turns for unplanned raid seats whose bags have no free slot and
    whose step takes the same kind of turn (_bag_turn).

    _plan_members reads the due, retry-gate-eligible bag rungs without
    choosing a job or taking a travel slot. A seat with a plan line has already had its turn.
    A reserved seat can still choose an earlier rung in the regular planner;
    its reservation can leave a turn unused until the next pass. The actual
    bag counter and limit remain shared with the banker's own bag steps.
    """
    if step.action not in SEAT_BAG_ACTIONS:
        return allowance
    if _bag_turn_due(member):
        return allowance
    due = state.due_full_bags.get((member.guild, _bag_turn(step)), set())
    waiting = due.difference(state.lines, state.busy, state.left_out)
    return max(0, allowance - len(waiting))


def _commit_roster_step(member, step, inputs, state, no_boat=""):
    """Apply walk limits, choose a safe crossing fallback, and record a step.
    A crossing queues for one of the realm's (_Boats) and is recorded by
    _grant_crossings, which calls back with `no_boat` for one that got none."""
    started, allowance = _allowance(
        step, state.counters, inputs.per_guild, inputs.loops
    )
    admission_limit = _seat_bag_limit(member, step, allowance, state)
    if state.boats.slots.rations(step):
        started, admission_limit = {}, 1  # the realm's slot is its only allowance
        why = no_boat or _boat_refusal(
            member, step, inputs.recent, state.busy, state.boats
        )
        if not why:
            if state.boats.ask(member, step, state.busy, roster=True):
                return
            why = no_boat = state.boats.slots.waits[member.name]
    else:
        why = (
            _step_refusal(
                member, state.busy, started, admission_limit, step, note_limit=allowance
            )
            or state.boats.slots.held_line(member.name, retrygate.first_command(step))
            or job_walk_held(
                member, step, inputs.recent, _offer_for(inputs.loops, member.name)
            )
        )
    if why:
        if not no_boat:
            state.notes.append(why)
        state.refused[member.name] = why
        if step.action == classquest.ACTION:
            state.class_holds[member.name] = _class_hold_reason(member.name, why)
        _release_slots(member.name, state.far, inputs.hunts)
        spent = bool(no_boat) or started.get(member.guild, 0) >= int(admission_limit)
        if (
            spent
            and step.action in SEAT_BAG_ACTIONS
            and not _step_refusal(member, state.busy, {}, 1, step)
        ):
            state.no_bag_turn[member.name] = member.guild
        step = _step_instead(
            member, step, started, admission_limit, spent, inputs, state
        )
        if step is None:
            return
        state.lines[member.name] = step.said
        started, allowance = _allowance(
            step, state.counters, inputs.per_guild, inputs.loops
        )
    step = _spend_turn(member, step, started)
    state.busy.add(member.name)
    state.steps.append(step)
    _count_focus(state.tally, member, step, inputs.fields)


def _spend_turn(member, step, started):
    """The step as it starts, its turn counted in `started`. One that waits for
    a landing walks later: it takes no turn from a seat on the ground."""
    if member.flying and _waits_for_landing(step):
        return replace(step, lands_first=True)
    started[member.guild] = started.get(member.guild, 0) + 1
    return step


def _step_instead(member, refused, started, allowance, spent, inputs, state):
    """The step a member starts in place of one the commit refused, its note
    recorded, or None: its boat off the isle, an assigned trade, the raid
    seat's flight point walk (when the refusal was a seat-bag step), the walk
    to Lothos (when the refusal was a limit used up, `spent`) or the boat to
    his continent (_attune_boat), then the rung below a class quest. A boat
    that queues for one of the realm's crossings is None here too:
    _grant_crossings records it."""
    crossing = isle_crossing_instead(
        member,
        state.busy,
        started,
        allowance,
        state.counters,
        (
            inputs.leveling,
            inputs.recent,
            inputs.cap,
            _offer_for(inputs.loops, member.name),
            inputs.campaign,
        ),
    )
    if crossing is not None and state.boats.slots.rations(crossing):
        held = state.boats.slots.held_line(member.name, crossing.rows[0].command)
        if not held and state.boats.ask(member, crossing, state.busy, roster=True):
            state.lines[member.name] = crossing.said
            return None
        crossing = None
    if crossing is not None:
        state.notes.append(
            "%s takes its boat off the isle instead of waiting" % member.name
        )
        return crossing
    step = profession_instead(member, refused, inputs, state)
    if step is not None:
        state.notes.append(
            "%s walks to learn an assigned trade instead of waiting" % member.name
        )
        return step
    step = (
        flightpoint_instead(member, inputs, state)
        if refused.action in SEAT_BAG_ACTIONS
        else None
    )
    if step is not None:
        state.notes.append(
            "%s starts the flight point walk instead of waiting" % member.name
        )
        return step
    step = attune_instead(member, inputs, state) if spent else None
    if step is not None:
        state.notes.append(
            "%s walks to Lothos Riftwaker instead of waiting" % member.name
        )
        return step
    if spent and _attune_boat(member, refused, inputs, state):
        return None
    step = below_class_instead(member, refused, inputs, state)
    if step is not None:
        state.class_instead.append(_instead_line(member, step, refused))
    return step


def _finish_plan(inputs, state):
    """Attach owed-quest holds and return the complete immutable plan."""
    all_members = [m for m in _all_plan_members(inputs) if m.name not in state.left_out]
    owing = inputs.owing or classquest.Owing()
    owed, released, yields, bag_holds = {}, {}, [], []
    for m in all_members:
        with _own_error_only(m.name, inputs, state):
            held, let_go = owed_members(
                [m],
                inputs.classes,
                inputs.recent,
                inputs.hunts,
                inputs.now,
                owing,
                asks=inputs.asks,
            )
            yields += class_yields([m], inputs.classes, inputs.recent)
            owed.update(held)
            released.update(let_go)
            bag_holds += seat_bag_holds(m, inputs.kept, inputs.recent, inputs.cap)
    state.class_holds = _class_hold_reasons(
        all_members,
        [c for c in inputs.family_candidates if c.name not in state.left_out],
        inputs.family_holds,
        state.steps,
        state.lines,
        state.notes,
        owed,
        released,
        state.preexisting_busy,
        inputs.classes,
        inputs.recent,
        inputs.hunts,
        inputs.now,
        inputs.asks,
        state.class_holds,
    )
    state.notes += owed_notes(owed, released)
    # Read before the plan is built: a member that raises here replaces state's
    # parts (_own_error_only).
    loop_lines = _loop_lines(inputs, state, all_members)
    isle_lines = _isle_lines(inputs, state, all_members)
    return JobsPlan(
        steps=tuple(state.steps),
        lines=state.lines,
        trades=state.trades,
        doors=inputs.doors,
        notes=tuple(state.notes),
        gear_holds=tuple(state.gear_holds),
        bag_holds=tuple(bag_holds),
        bag_waits=_bag_waits(state),
        class_holds=state.class_holds,
        refused=dict(state.refused),
        focus=state.tally,
        helps=tuple(state.helps),
        owed=owed,
        released=released,
        yields=tuple(yields),
        ask_yields=tuple(state.ask_yields),
        class_instead=tuple(state.class_instead),
        loop_lines=loop_lines,
        isle_lines=isle_lines,
        boat_waits=tuple(state.boats.slots.waits.values()),
        boat_standby=tuple(state.boats.standby),
        boat_queue=tuple(
            w
            for _name, _first, w in cross_turns(
                [(w.name, True, w) for w in state.boats.waiting],
                inputs.recent,
                inputs.loops,
            )
        ),
        boat_others=tuple(
            w
            for _name, _first, w in cross_turns(
                [(w.name, True, w) for w in state.boats.others],
                inputs.recent,
                inputs.loops,
            )
        ),
        pigs=inputs.pigs,
        assigned=state.assigned,
    )


_ESCAPE_ACTIONS = ("hearth", guildlevel.ACTION)


def _loop_lines(inputs, state, all_members) -> tuple:
    """One line per member listed in a death loop that got no escape step.

    The box of #2152: every member the stuck list shows in a death loop has an
    escape step or a logged reason in the same pass. A member whose escape
    started is named by that step's own line; every other listed member is
    named here, with the branch that issued nothing: not placed, a roster
    family member, already out of the zone, a refusal of the step the pass
    made, or the escape's own reason (_death_loop_reason)."""
    escaped = {s.holder for s in state.steps if s.action in _ESCAPE_ACTIONS}
    seen = {m.name: m for m in all_members}
    seen.update({m.name: m for m in inputs.family_members or ()})
    out = []
    for name, loop in sorted((inputs.loops or {}).items()):
        if name in escaped:
            continue
        with _own_error_only(name, inputs, state):
            why = "an error left it out of this pass"
            if name not in state.left_out:
                why = _loop_line_reason(seen.get(name), loop, inputs, state)
            out.append(
                "%s gets no death-loop escape from %s: %s" % (name, loop.place, why)
            )
    return tuple(out)


def _loop_line_reason(m, loop, inputs, state) -> str:
    if m is None:
        return "not placed this pass"
    if m.role == FAMILY:
        return "roster member (the family route walks it)"
    if m.name in state.refused:
        return "the step was refused: %s" % state.refused[m.name]
    avoided = _member_value(inputs.avoided, m.name, ())
    if not _on_death_ground(m, loop, avoided):
        return "already out of the zone"
    return _death_loop_reason(
        m, loop, inputs.leveling, inputs.recent, inputs.campaign, avoided_zones=avoided
    )


# A MEMBER LEFT IN THE STARTING LANDS IS NAMED, WITH THE REASON (#2400). A
# member past its zone's quests on map 530 could be given no step pass after
# pass with nothing in the log saying why. The boat rung
# (isle_crossing_first) reads level_step and
# returns nothing for every branch that issues no crossing, and four of
# level_step's branches say nothing themselves: blocked (fighting, a roster
# member, the cap), already at the flight master, the walk's cooldown, and not
# outgrown. Each of those is quiet for good reason on a continent, where most
# members are in one of them every pass. In the starting lands a member past
# its zone has one way on, so there the reason is said: _level_decision names
# the quiet branch, and this is the line for it.
def _isle_lines(inputs, state, all_members) -> tuple:
    """One line per online member standing in the starting lands of map 530
    (classic.is_starting_land) that has outgrown where it stands
    (_level_outgrown) and got no level step this pass.

    A member whose level step started (its boat, its orb, or a walk to a hub
    still on map 530) is named by that step's own line. Every other one is
    named here with the branch that issued nothing (_isle_line_reason). An
    offline member is not listed: nothing is asked of it anywhere. Nothing is
    listed while the level world is unread, when no member can be judged."""
    world = inputs.leveling
    if world is None:
        return ()
    levelled = {s.holder for s in state.steps if s.action == guildlevel.ACTION}
    out = []
    for m in sorted(all_members, key=lambda m: m.name):
        if m.name in levelled or not m.online:
            continue
        with _own_error_only(m.name, inputs, state):
            if not classic.is_starting_land(m.map_id, m.zone_id):
                continue
            loop = _offer_for(inputs.loops, m.name)
            why = _level_outgrown(m, world, loop)[0]
            if not why:
                continue
            reason = _isle_line_reason(m, inputs, state)
            # A held crossing's own line already says why the zone is outgrown.
            where = "" if why in reason else ", where %s" % why
            out.append(
                "%s at level %d gets no level step off map %d%s: %s"
                % (m.name, int(m.level), int(m.map_id), where, reason)
            )
    return tuple(out)


def _isle_line_reason(m, inputs, state) -> str:
    """Why a member _isle_lines lists got no level step: its seat takes none
    in this pass, the level step's own reason (its note, its quiet branch, or
    the crossing or orb it is held on), or what the pass did with the step it
    planned (refused, behind another step, or not started)."""
    if m.role == BANKER:
        return "it is a banker and stays beside its vault"
    if m.role == FAMILY:
        return "roster member (the family route walks it)"
    if m.role == UNASSIGNED:
        return "it holds no seat in the lineup, which is offered a class step only"
    step, doing, note, quiet = _level_decision(
        m,
        inputs.leveling,
        inputs.recent,
        inputs.cap,
        _offer_for(inputs.loops, m.name),
        inputs.campaign,
        avoid_zones=_member_value(inputs.avoided, m.name, ()),
    )
    if step is None:
        return note or quiet or "it is held on the way it has started: %s" % doing
    if m.name in state.refused:
        return "the step was refused: %s" % state.refused[m.name]
    first = [s for s in state.steps if s.holder == m.name]
    if first:
        return "another step came first this pass: %s" % first[0].said
    return "its level step was planned and not started: %s" % (
        state.lines.get(m.name) or doing
    )


def _plan_family_class_member(
    m,
    reads,
    limits,
    steps,
    lines,
    notes,
    class_holds,
    danger=None,
    mounts=None,
    loop=None,
    avoid_zones=(),
    *,
    boats,
    hunts=None,
) -> None:
    """Plan an idle family member's class step in the shared fair order.

    Family members use the same per-guild class allowance as other seats, but
    retain the between-run, safe-ground and nearby-giver gates (#2336). The
    death-loop inputs ride on so the class step holds out of the ground the
    member keeps dying in, as every other rung already does.
    """
    classes, recent, cap, now, far, kept, crafters, masters = reads
    counters, busy, per_guild = limits
    if not familyclass.enabled() or m.role != FAMILY:
        log_riding_hold(m, "family_switch_off")
        return
    master = str(masters.get(m.guild) or "")
    mount = functools.partial(
        _plan_family_mount,
        m,
        recent,
        counters,
        busy,
        per_guild,
        steps,
        notes,
        mounts=mounts,
        kept=kept,
        book=classes,
        crafters=crafters,
        master=master,
    )
    step, doing, note = class_step(
        m,
        classes,
        recent,
        cap,
        hunts,
        now,
        far,
        kept,
        crafters,
        master,
        loop=loop,
        avoid_zones=avoid_zones,
    )
    if note:
        notes.append(note)
    if step is None:
        if doing:
            lines[m.name] = doing
            if classquest.MARK in doing:
                log_riding_hold(m, "class_step_first")
                return
        if class_owed(m, classes, recent, now=now) is not None and note:
            class_holds[m.name] = _class_hold_reason(m.name, note)
        log_riding_hold(m, family_riding_hold(m, recent))
        mount()
        return
    # A crossing was judged whole when it was planned (_family_cross_step), and a head
    # on its own trip is held by neither the gap nor the ground (headtrip.py).
    crosses = step.move.kind == classquest.CROSS
    gap_hold = (
        "" if crosses or m.class_trip else familyclass.holds(m, step.move, recent)
    )
    log_riding_hold(m, ("class_step_first", "gap_hold")[bool(gap_hold)])
    if gap_hold:
        class_holds[m.name] = _class_hold_reason(m.name, gap_hold)
        _release_slots(m.name, far, None)
        mount()
        return
    ground = replace(step.move, spot=step.spot) if crosses else step.move
    unsafe = (
        ""
        if m.class_trip
        else familyclass.danger_hold(m, ground, (danger or {}).get(m.name))
    )
    if boats.slots.rations(step):
        why = _queue_class_boat(m, step, recent, boats, busy, unsafe)
        if why:
            class_holds[m.name] = why
            mount()
        return
    started, allowance = _allowance(step, counters, per_guild)
    why = (
        _step_refusal(m, busy, started, allowance, step)
        or unsafe
        or job_walk_held(m, step, recent)
    )
    if why:
        notes.append(why)
        class_holds[m.name] = _class_hold_reason(m.name, why)
        _release_slots(m.name, far, None)
        mount()
        return
    started[m.guild] = started.get(m.guild, 0) + 1
    busy.add(m.name)
    steps.append(step)


def _commit_family_step(
    m, step, note, recent, counters, busy, per_guild, steps, notes
) -> bool:
    """Verify allowances and walk holds for one family idle step and commit it."""
    if note:
        notes.append(note)
    if step is None:
        return False
    started, allowance = _allowance(step, counters, per_guild)
    why = _step_refusal(m, busy, started, allowance, step) or job_walk_held(
        m, step, recent
    )
    if why:
        notes.append(why)
        return False
    started[m.guild] = started.get(m.guild, 0) + 1
    busy.add(m.name)
    steps.append(step)
    return True


def _plan_family_mount(
    m,
    recent,
    counters,
    busy,
    per_guild,
    steps,
    notes,
    mounts=None,
    kept=None,
    book=None,
    crafters=None,
    master="",
) -> None:
    """Plan the mount step of an idle family member whose class step has nothing
    for it or is held (#2642). The riding rank is not planned here: a roster
    member buys it through the learn errand (#3727), and a `walk-to-trainer`
    row written for one is refused by the world."""
    step, note = family_mount_step(
        m,
        _offer_for(mounts, m.name),
        recent,
        kept=kept,
        book=book,
        crafters=crafters,
        master=master,
    )
    _commit_family_step(m, step, note, recent, counters, busy, per_guild, steps, notes)


def _offer_for(offers, name):
    """One member's entry of a pass's `name -> offer` map, None when unread."""
    return (offers or {}).get(name)


def _class_hold_reason(name, reason):
    """The reason without the member prefix used by planner diagnostics."""
    text = str(reason or "").strip()
    if text.startswith(str(name)):
        text = text[len(str(name)) :].lstrip(": ")
    return text or "the planner withheld the class quest this pass"


def _plan_class_only_member(
    member,
    book,
    recent,
    cap,
    hunts,
    now,
    far,
    kept,
    crafters,
    master,
    asks,
    counters,
    per_guild,
    busy,
    steps,
    lines,
    notes,
    helps,
    ask_yields,
    pet=None,
    loop=None,
    avoid_zones=(),
    *,
    boats,
    flights=(),
):
    """Offer an unassigned seat its class step, then a hunter's first pet (a
    class tool, #3499), returning a hold reason. Nothing else is offered here.
    The death-loop inputs ride on so the seat's class step holds out of the
    ground it keeps dying in, as every other rung already does."""
    step, doing, note = class_step(
        member,
        book,
        recent,
        cap,
        hunts,
        now,
        far,
        kept,
        crafters,
        master,
        loop=loop,
        avoid_zones=avoid_zones,
        flights=flights,
    )
    asked, yielded = class_asking(member, book, hunts, now, recent, asks)
    room = class_help_room(
        member, asked, asks, book, recent, cap, kept, crafters, master
    )
    if room is not None:
        room_step, room_doing, room_note = room
        note = _join(note, room_note)
        if room_step is not None or room_doing:
            asked = []
            step, doing = room_step, room_doing
    helps.extend(asked)
    ask_yields.extend(yielded)
    if asked:
        step, doing = None, asking_line(member, asked)
    lines[member.name] = doing or "Idle"
    if note:
        notes.append(note)
    if step is None and not asked:
        step, said, pet_note = _pet_first(member, pet, recent, cap, far)
        if pet_note:
            notes.append(pet_note)
        if step is not None:
            lines[member.name] = said
    if step is None:
        return ""
    if boats.slots.rations(step):
        return _queue_class_boat(member, step, recent, boats, busy)
    started, allowance = _allowance(step, counters, per_guild)
    why = _step_refusal(member, busy, started, allowance, step) or job_walk_held(
        member, step, recent
    )
    if why:
        notes.append(why)
        _release_slots(member.name, far, hunts)
        return _class_hold_reason(member.name, why)
    started[member.guild] = started.get(member.guild, 0) + 1
    busy.add(member.name)
    steps.append(step)
    return ""


def _class_hold_reasons(
    members,
    family_candidates,
    family_holds,
    steps,
    lines,
    notes,
    owed,
    released,
    busy,
    book,
    recent,
    hunts,
    now,
    asks,
    existing=None,
):
    """Map each owed class quest without a step to its current named hold."""
    holds = dict(existing or {})
    class_steps = {
        step.holder
        for step in steps
        if step.action in (classquest.ACTION, classquest.CROSS_ACTION)
    }
    planned = {step.holder: step for step in steps}
    members_by_name = {member.name: member for member in members}
    _member_class_holds(
        holds,
        members_by_name,
        class_steps,
        planned,
        lines,
        notes,
        owed,
        released,
        busy,
        recent,
    )
    _family_class_holds(
        holds,
        family_candidates,
        family_holds,
        class_steps,
        lines,
        book,
        recent,
        hunts,
        now,
        asks,
    )
    return holds


def _member_class_holds(
    holds,
    members_by_name,
    class_steps,
    planned,
    lines,
    notes,
    owed,
    released,
    busy,
    recent,
):
    """Record reasons for guild seats whose owed class step did not run."""
    for name, row in {**released, **owed}.items():
        if name not in class_steps and name not in holds:
            member = members_by_name.get(name)
            if member is not None and classquest.MARK not in str(lines.get(name, "")):
                holds[name] = _class_hold_for_member(
                    member, row, name in busy, planned.get(name), notes, recent
                )


def _family_class_holds(
    holds, candidates, reasons, class_steps, lines, book, recent, hunts, now, asks
):
    """Add family holds only for members with an owed class quest."""
    reasons = reasons or {}
    for member in candidates or ():
        name = member.name
        if (
            name not in class_steps
            and classquest.MARK not in str(lines.get(name, ""))
            and _planned_class_owed(member, book, recent, hunts, now, asks) is not None
        ):
            unavailable = _class_member_unavailable(member)
            holds.setdefault(
                name,
                str(reasons.get(name) or "")
                or unavailable
                or "no safe between-run class step is available",
            )


def _planned_class_owed(member, book, recent, hunts, now, asks):
    """Owed class quest under the member role's planning policy."""
    if member.role == FAMILY:
        return class_owed(member, book, recent, None, now, ())
    return class_owed(member, book, recent, hunts, now, asks)


def _class_hold_for_member(member, owed, busy, planned, notes, recent):
    """The most specific reason its class quest did not get a step this pass."""
    unavailable = _class_member_unavailable(member)
    if unavailable:
        return unavailable
    if busy:
        return "the member " + ON_ANOTHER_WALK
    if owed.blocker:
        return owed.said or owed.blocker
    return _class_hold_context(member, planned, notes, recent)


def _class_member_unavailable(member):
    """The member readiness gate that prevents its class quest from starting."""
    if not member.online:
        return "the member is offline"
    if not member.alive:
        return "the member is dead"
    if member.in_combat:
        return "the member is in combat"
    if member.map_id is None or member.x is None or member.y is None:
        return "the member's position is unread"


def _class_hold_context(member, planned, notes, recent):
    """The planner hold after readiness, busy, and owing blockers were cleared."""
    yielded = class_yield(member, recent)
    if yielded:
        return _class_hold_reason(member.name, yielded)
    if planned is not None:
        return "the member is doing another job: %s" % planned.said
    note = next(
        (
            line
            for line in notes
            if line.startswith(member.name + " ") or line.startswith(member.name + ":")
        ),
        "",
    )
    if note:
        return note[len(member.name) :].lstrip(": ")
    if _cooling(member, classquest.ACTION, recent):
        return "the class-quest cooldown is still active"
    return "the planner found no safe class-quest step this pass"


def class_yields(members, classes, recent) -> tuple:
    """One line per member whose class step yields to levelling this pass
    (class_yield): the members a class step would be read for."""
    return tuple(
        line
        for line in (
            class_yield(m, recent) for m in members if _class_ready(m, classes)
        )
        if line
    )


def _release_slots(name, far, hunts) -> None:
    """Give back the far walk and hunt slots a step took that the plan then
    refused."""
    for slots in (far, getattr(hunts, "slots", None)):
        if slots is not None:
            slots.release(name)


# A LEVEL CROSSING IS NO LEVEL WALK (2026-11-08). The level step's
# `cross-to-map` and `ride-to-stop` rows (level_cross_step) counted against
# guildlevel.STEPS_PER_GUILD, the allowance kept for the realm's far walks. The
# walks of a guild's higher members, planned first (_class_ordered), used it up
# every pass, so Cave's Draenei at 27 to 32 stood on Azuremyst Isle and in the
# Exodar for three weeks with their crossing planned and refused "waits: 2 guild
# job steps per guild per pass": 128 level walks in a day, no crossing. The
# module paces crossings itself (Overseer.Cross.AtOnce, asked again on its
# retry flag) and the bridge holds each member on the shared crossing clock
# (crossing_cooling), so a level crossing has an allowance of its own. It is read
# only while the realm's free crossings are not counted (_Boats, #4454).
CROSS_STEPS_PER_GUILD = 2

# A DEATH LOOP'S ESCAPE HAS AN ALLOWANCE OF ITS OWN (#2152). A hearth counted
# against GEAR_STEPS_PER_GUILD (6) with every gear, weapon and stood-still
# hearth of the guild, and a level walk against guildlevel.STEPS_PER_GUILD, the
# allowance kept for far walks. Read on the dev realm on 2026-11-17: the 14:41
# and 14:48 passes refused four loopers (23 deaths since 13:24) with "waits: 6
# guild job steps per guild per pass". The hearth and the level walk of a
# member listed in a death loop count here instead, so they neither wait behind
# other members' errands nor use up their allowances. Still a bound: the module
# paces the walks itself, and a pass starts no more than this many per guild.
ESCAPE_STEPS_PER_GUILD = 8


def _rides_across(step) -> bool:
    """A step whose row rides a boat or zeppelin."""
    return bool(step.rows) and classquest.is_cross_row(step.rows[0].command)


def _level_crossing(step) -> bool:
    """A level step whose row rides a boat or zeppelin (level_cross_step)."""
    return step.action == guildlevel.ACTION and _rides_across(step)


# THE REALM'S CROSSINGS ARE COUNTED BEFORE THEY ARE PLANNED (#4454). The realm
# takes classquest.CROSSINGS_AT_ONCE at once and refuses the rest, and each
# planner learned of it from the refusal. Read on the dev realm for the 24 hours
# before 2026-12-22 03:00 UTC: 231 of 467 `cross-to-map` rows were refused at
# that cap, and each class quest one had taken one of its guild's six class
# quest steps from a member with work on its own map. So with the free crossings
# known (plan's `cross_slots`) a step that rides is not started where it is
# chosen: it queues, and once every member is planned the slots go to the queue
# in _cross_turns' order. The slot is then its only allowance; the per-guild ones
# are left to the steps that walk.
#
# WHO GOES FIRST: a loop escape, a finished quest to hand in or a member
# only a boat can take home (_cross_first), then #2184's order (_cross_order_key).
# That head start is spent by a crossing the member was not refused at the cap
# inside CROSS_TURN_MINUTES, however it ended: with no such end, a few finished
# quests whose crossings keep failing would hold every slot, and the isle and
# everybody else would never sail. A loop's refusal at once does not spend it
# until the third such refusal in that window (crossed_recently). The slot
# stayed empty, and the member is first in line again.
CROSS_TURN_MINUTES = 3 * 60
# The most members a pass keeps standing by for a slot whose member was turned
# down (_grant_crossings): a small bound on the asks one pass can add.
CROSS_STANDBY = 3


@dataclass
class _Boats:
    """The crossings asked for in one pass, and what became of them."""

    slots: Any  # classquest.CrossSlots
    loops: dict | None = None
    turned: set[str] = field(default_factory=set)
    asks: list = field(default_factory=list)  # (member, step, roster)
    standby: list = field(default_factory=list)
    waiting: list = field(default_factory=list)  # boatqueue.Waiting
    others: list = field(default_factory=list)  # boatqueue.Waiting, OTHER
    spare: set[str] = field(default_factory=set)  # asks served last (_attune_boat)

    def ask(self, member, step, busy, roster=False) -> bool:
        """Queue the crossing, holding its member; False, with the member's
        wait recorded, when the realm has no crossing free. Keep the hand-in
        or escape for the other passes even when this pass has no slot."""
        loop = _offer_for(self.loops, member.name)
        if all(w.name != member.name for w in self.waiting):
            if _hands_in(member, step):
                self.waiting.append(
                    boatqueue.Waiting(
                        member.name, int(step.key), int(member.map_id), step
                    )
                )
            elif member.name not in self.turned and _loop_escape(member, step, loop):
                self.waiting.append(
                    boatqueue.Waiting(
                        member.name,
                        None,
                        int(member.map_id),
                        step,
                        reason="loop",
                        zone_id=int(loop.zone),
                    )
                )
            else:
                self._keep_other(member, step)
        if not self.slots.free:
            self.slots.wait(member.name)
            return False
        self.asks.append((member, step, roster))
        busy.add(member.name)
        return True

    def _keep_other(self, member, step) -> None:
        """Keep any other crossing for one left over (boatqueue.OTHER), unless
        its member had a turn lately. A campaign family's member is not kept:
        its family can start an errand or a run between two passes (#2336)."""
        if member.role == FAMILY or member.name in self.turned:
            return
        if any(w.name == member.name for w in self.others):
            return
        self.others.append(
            boatqueue.Waiting(
                member.name, None, int(member.map_id), step, reason=boatqueue.OTHER
            )
        )


def _boat_refusal(m, step, recent, busy, boats) -> str:
    """Why a crossing may not queue for a slot, "" when it may: the member
    cannot start a step, this crossing ran out of time and waits (crosshold),
    or the retry gate the bridge asks before it writes the
    row holds this crossing (_gate_line), whichever planner's it is. A slot
    given to a crossing the gate then holds would stay empty."""
    return (
        _step_refusal(m, busy, {}, 1, step)
        or boats.slots.held_line(m.name, step.rows[0].command)
        or _gate_line(m, step, recent)
    )


def _queue_class_boat(m, step, recent, boats, busy, unsafe="") -> str:
    """Queue a class-only or family member's crossing; its hold reason, or ""."""
    why = _boat_refusal(m, step, recent, busy, boats) or unsafe
    if not why and not boats.ask(m, step, busy):
        why = boats.slots.waits[m.name]
    return _class_hold_reason(m.name, why) if why else ""


def _loop_escape(m, step, loop) -> bool:
    """Only a crossing out of the listed zone gets the loop's turn."""
    return (
        step.action in _ESCAPE_ACTIONS
        and _in_loop_zone(m, loop)
        and _rides_across(step)
    )


def _cross_first(m, step, loop=None) -> bool:
    """Whether a crossing escapes a loop, hands in a quest or starts off
    the classic continents' mainlands, where no walk leads anywhere else."""
    if _loop_escape(m, step, loop) or off_mainland(m.map_id, m.x, m.y):
        return True
    if step.action == ATTUNE_ACTION:
        return bool(m.attune) and m.attune.command.startswith(attunestep.TURN_IN)
    return _hands_in(m, step)


def _hands_in(m, step) -> bool:
    """Whether a class quest step is for a quest the member has finished."""
    if step.action != classquest.ACTION:
        return False
    return (m.quest_log or {}).get(int(step.key)) == classquest.STATUS_COMPLETE


def off_mainland(map_id, x, y) -> bool:
    """Whether a place is one only a boat leaves: a map other than the two
    classic continents, or an island of theirs (weaponskill.ground_of)."""
    if map_id is None:
        return False
    if int(map_id) not in classquest.CONTINENTS:
        return True
    return weaponskill.ground_of(map_id, x, y) != weaponskill.MAINLAND


def _loop_names(loops) -> set:
    """The names in a pass's death loops, or any collection of those names."""
    if not loops:
        return set()
    keys = loops.keys() if hasattr(loops, "keys") else loops
    return {str(name) for name in keys}


def crossed_recently(recent, loops=None) -> set:
    """An attempt spends a turn even on failure, unless the realm was full.

    A looped member's refusal at once does not, until the third such refusal
    inside CROSS_TURN_MINUTES (boatqueue.EMPTY_TURNS). An ending that took the
    place (classquest.cross_turn_taken) spends the turn the first time.
    `loops` is the pass's death loops or those names. The command rows are
    this count after a restart: the waiting list is empty, and the rows are
    still there. A crossing that set out still spends the turn. A caller may
    pass other names that get the same rule (_raid_flight_due its raid seats);
    one that passes none keeps the old rule for all.
    """
    names = _loop_names(loops)
    empties: dict[str, int] = {}
    for r in recent or ():
        if (
            r.name in names
            and r.action in CROSS_ACTIONS
            and int(r.age_minutes) < CROSS_TURN_MINUTES
            and classquest.cross_slot_empty(r.status, r.refusal)
            and not classquest.cross_turn_taken(r.refusal)
        ):
            empties[r.name] = empties.get(r.name, 0) + 1
    spent = {name for name, count in empties.items() if count >= boatqueue.EMPTY_TURNS}
    return {
        r.name
        for r in recent or ()
        if r.action in CROSS_ACTIONS
        and int(r.age_minutes) < CROSS_TURN_MINUTES
        and not classquest.is_cross_cap_refusal(r.refusal)
        and not (
            r.name in names
            and classquest.cross_slot_empty(r.status, r.refusal)
            and not classquest.cross_turn_taken(r.refusal)
            and r.name not in spent
        )
    }


def cross_turns(asks, recent, loops=None) -> list:
    """`asks`, (name, first, anything) triples, in the order the realm's free
    crossings go to them: `first` (_cross_first) ahead unless it had a turn
    lately (CROSS_TURN_MINUTES), then _cross_order_key, then as they came.
    A loop's refusal at once is not a turn until the third (crossed_recently)."""
    state = _cross_order_state(recent)
    turned = crossed_recently(recent, loops)
    return sorted(
        asks,
        key=lambda ask: (
            not ask[1] or ask[0] in turned,
            _cross_order_key(ask[0], state),
        ),
    )


def _raid_flight_under_way(recent) -> bool:
    """Whether a raid seat's crossing, for the flight point (#765) or to its
    raid's continent, still holds a slot.

    The free count is only a number, so it cannot say who holds the other
    slot. `recent` can: its action is the command source's action word, and a
    status in IN_FLIGHT_STATUSES is a row that has not ended. A finished row
    has given its slot back however small its age, so age alone is not the
    signal. An unfinished row the free count has dropped, past the same
    CROSS_OPEN_SECONDS window the count uses, holds no slot here either."""
    return any(
        r.action in (FLIGHTPOINT_CROSS_ACTION, ATTUNE_CROSS_ACTION)
        and r.status in IN_FLIGHT_STATUSES
        and int(r.age_minutes) * 60 < classquest.CROSS_OPEN_SECONDS
        for r in recent or ()
    )


def _raid_flight_due(ordered, recent):
    """The first raid seat in `ordered` that is crossing for Thorium Point or to
    its raid's continent (raid_map) and has not had a crossing turn inside
    CROSS_TURN_MINUTES, or None. A cap refusal is not a turn. One seat only
    (#765): the rest keep cross_turns' order, and the cap stays
    classquest.CROSSINGS_AT_ONCE. No seat is reserved while another raid
    crossing is still under way.

    A refusal at once (in flight, in a fight, on a walk) took no place, so it
    is no turn for a seat until the third in that window, as for a loop
    (crossed_recently). It was one from the first, and a seat that happened to
    be in the air when it was asked waited three hours for its next try. The
    ten minutes after a refusal (crossing_cooling) stay."""
    turned = crossed_recently(recent, {name for name, _first, _ask in ordered})
    for item in ordered:
        name, _first, ask = item
        member, step, _roster = ask
        if (
            name not in turned
            and (step.action == FLIGHTPOINT_ACTION or member.raid_map is not None)
            and _rides_across(step)
        ):
            return item
    return None


def _grant_crossings(inputs, state) -> None:
    """Give the realm's free crossings to the queue in order. A member that
    gets none is refused as any step is, so its fallbacks still run, and stands
    by for the slot when they give it nothing.

    When the free count is a positive number, and no raid crossing is still
    under way, the first such slot goes to a raid seat waiting to cross
    (_raid_flight_due) that has not had a turn lately (#765).
    The other slots stay in cross_turns' order. An unread count, a count of
    zero, and a raid crossing already out reserve nothing."""
    queue = []
    for ask in state.boats.asks:
        member, step, _roster = ask
        with _own_error_only(member.name, inputs, state):
            queue.append(
                (
                    member.name,
                    _cross_first(member, step, _offer_for(inputs.loops, member.name)),
                    ask,
                )
            )
    boats = state.boats
    ordered = cross_turns(queue, inputs.recent, inputs.loops)
    ordered.sort(key=lambda item: item[0] in boats.spare)
    free = boats.slots.free
    due = (
        _raid_flight_due(ordered, inputs.recent)
        if isinstance(free, int)
        and free > 0
        and not _raid_flight_under_way(inputs.recent)
        else None
    )
    picks = [due] + [item for item in ordered if item is not due] if due else ordered
    missed = []
    for name, _first, (member, step, roster) in picks:
        if not boats.slots.take(name):
            state.busy.discard(name)
            missed.append((member, step, roster))
            continue
        state.steps.append(step)
        if roster:
            _count_focus(state.tally, member, step, inputs.fields)
    for member, step, roster in missed:
        with _own_error_only(member.name, inputs, state):
            _miss_crossing(member, step, roster, inputs, state)


def _miss_crossing(member, step, roster, inputs, state) -> None:
    """Refuse a queued crossing that got no slot, and plan its member's
    fallback or let it stand by."""
    boats = state.boats
    why = boats.slots.wait(member.name)
    if roster:
        _commit_roster_step(member, step, inputs, state, no_boat=why)
    else:
        state.class_holds[member.name] = _class_hold_reason(member.name, why)
    if member.name not in state.busy and len(boats.standby) < CROSS_STANDBY:
        boats.standby.append(step)


def _allowance(step, counters, per_guild, looping=None):
    """(the counter, the cap) a step is started against: STEPS_PER_GUILD for
    every job, GEAR_STEPS_PER_GUILD for gear and hearth steps,
    TRAIN_STEPS_PER_GUILD for trainer walks, PVP_STEPS_PER_GUILD for PvP queues and honor buys,
    CROSS_STEPS_PER_GUILD for a level step's boat or zeppelin, and
    guildlevel.STEPS_PER_GUILD for walks out of an outgrown zone, and
    ATTUNE_STEPS_PER_GUILD for the walk to Lothos (not a crossing),
    FLIGHTPOINT_STEPS_PER_GUILD for the walks to Thorium Point, and
    SEAT_SELL_STEPS_PER_GUILD for a raid seat's sale, and
    SEAT_BAG_STEPS_PER_GUILD for the rest of its bag loop, and
    WEAR_STEPS_PER_GUILD for a carried bag that is put on. A hearth or
    a level walk (not a crossing) of a member in `looping` (the pass's death
    loops, name -> deathloop.Loop) is ESCAPE_STEPS_PER_GUILD's. A crossing
    given one of the realm's counted slots is started against none (_Boats)."""
    if (
        looping
        and step.holder in looping
        and step.action in ("hearth", guildlevel.ACTION)
        and not _level_crossing(step)
    ):
        return counters["escape"], ESCAPE_STEPS_PER_GUILD
    if step.action == ATTUNE_ACTION and not _rides_across(step):
        return counters["attune"], ATTUNE_STEPS_PER_GUILD
    if step.action == FLIGHTPOINT_ACTION and not _rides_across(step):
        return counters["flightpoint"], FLIGHTPOINT_STEPS_PER_GUILD
    if step.action == SEAT_SELL_ACTION:
        return counters[_bag_turn(step)], SEAT_SELL_STEPS_PER_GUILD
    if step.action in SEAT_BAG_ACTIONS:
        return counters[_bag_turn(step)], SEAT_BAG_STEPS_PER_GUILD
    if step.action == BAG_ACTION and not step.walk and step.rows[0].kind == "bot":
        return counters["wear"], WEAR_STEPS_PER_GUILD
    if step.action == HONOR_POTION_ACTION:
        return counters["honorpotion"], HONOR_POTION_STEPS_PER_GUILD
    if step.action == ROOM_ACTION:
        return counters["room"], ROOM_STEPS_PER_GUILD
    if step.action == restsupply.ACTION:
        return counters["supply"], restsupply.STEPS_PER_GUILD
    if step.action == classreagents.ACTION:
        return counters["classreagents"], classreagents.STEPS_PER_GUILD
    if step.action == hunterpet.ACTION:
        return counters["pet"], hunterpet.STEPS_PER_GUILD
    if step.action == guildlevel.INN_ACTION:
        return counters["inn"], guildlevel.INN_STEPS_PER_GUILD
    if step.action == classquest.ACTION:
        return counters["classquest"], CLASSQUEST_STEPS_PER_GUILD
    if step.action == pvpgear.ACTION:
        return counters["pvp"], PVP_STEPS_PER_GUILD
    if _level_crossing(step):
        return counters["cross"], CROSS_STEPS_PER_GUILD
    if step.action == guildlevel.ACTION:
        return counters["level"], guildlevel.STEPS_PER_GUILD
    if step.action in ("gear", "hearth", WEAPON_ACTION):
        return counters["gear"], GEAR_STEPS_PER_GUILD
    if step.action in ("craft", "reagent"):
        return counters["craft"], CRAFT_STEPS_PER_GUILD
    if is_profession_errand(step):
        return counters["profession"], PROFESSION_STEPS_PER_GUILD
    if step.action == "train":
        return counters["train"], TRAIN_STEPS_PER_GUILD
    return counters["jobs"], per_guild


@dataclass(frozen=True)
class LevelRoom:
    """What a guild still has this pass of the two level allowances: a level
    walk (guildlevel.STEPS_PER_GUILD) and a level crossing
    (CROSS_STEPS_PER_GUILD). True when either is left; _room_for says which
    one a step needs."""

    walks: bool = True
    crossings: bool = True

    def __bool__(self) -> bool:
        return self.walks or self.crossings


def _room_for(room, step) -> bool:
    """Whether `room` (a LevelRoom, or a plain bool for both) has the allowance
    `step` is started against."""
    if not isinstance(room, LevelRoom):
        return bool(room)
    return room.crossings if _level_crossing(step) else room.walks


# AN OUTGROWN MEMBER ON THE ISLE TAKES THE BOAT BEFORE ITS ERRANDS (#2047).
# After #2039 gave the level crossing an allowance of its own, outgrown Draenei
# were still held on the isle by steps planned ahead of the level step. A
# member at 0 free bag slots had its sale walk first every pass, refused on
# the guild job allowance, and a grouped follower's vendor walk is held by the
# bridge (followhold.py) while its crossing row is not. A member whose class
# step was refused on the class quest allowance took no step at all. Once the
# isle is outgrown its quests are spent and only the boat moves the member on;
# a sale or a food buy is as easily made on the far side. So, off the classic
# continents, a due level crossing comes ahead of the make-room, bag and
# upkeep rungs (isle_crossing_first), and a member whose chosen step waits on a
# used-up allowance takes its crossing instead when the crossing allowance has
# room (isle_crossing_instead). A class step still comes first while it can be
# started; one that keeps failing yields to the crossing through
# stalled_level_first, which now reads the crossing allowance for a crossing
# rather than the level walks'.
def isle_crossing_first(m, leveling, recent, cap, room=True, loop=None, campaign=""):
    """(step or None, what it does) of the level crossing of a member standing
    off the classic continents (classquest.CONTINENTS), or None when it has no
    crossing due, the guild has no crossing left this pass (`room`), or the
    member stands on a continent. A crossing that is still in flight
    (crossing_cooling) holds the member with no step, so no errand is written
    over it."""
    if leveling is None or m.map_id is None:
        return None
    if int(m.map_id) in classquest.CONTINENTS or not m.online:
        return None
    step, doing, _note = level_step(m, leveling, recent, cap, loop, campaign)
    if step is None:
        held = bool(doing) and crossing_cooling(m.name, recent)
        return (None, doing) if held else None
    if not _level_crossing(step) or not _room_for(room, step):
        return None
    return step, doing


def profession_instead(m, refused, inputs, state):
    """The profession errand a member starts in place of a step the commit
    refused, or None: refused for a fight, offline or already walking, the
    refused step was itself the errand, it lacks no assigned trade, or the
    errand's own allowance (PROFESSION_STEPS_PER_GUILD) is used up.

    A seat whose first rung (its bag trip, say) is refused on a used-up
    allowance writes no row, so no cooldown starts and the same rung is
    refused again next pass: without this the seat would never reach the
    profession errand below it, while the errand's own allowance stood
    unused. Learning a trade needs no bag room."""
    if is_profession_errand(refused):
        return None
    if m.name in state.busy or not m.online or m.in_combat:
        return None
    step, _note = _profession_first(
        m,
        state.assigned,
        _offer_for(inputs.pvp, m.name),
        inputs.pending,
        inputs.recent,
        inputs.cap,
    )
    if step is None:
        return None
    started, allowance = _allowance(step, state.counters, inputs.per_guild)
    if _step_refusal(m, state.busy, started, allowance, step):
        return None
    if job_walk_held(m, step, inputs.recent):
        return None
    return step


def flightpoint_instead(m, inputs, state):
    """The raid seat's flight point walk a seat starts in place of a bag step
    the commit refused (#765), or None: offline, fighting or already walking,
    no room the planner knows of (a seat with no free slot cannot do the raid's
    quest either, so it is not sent off for nothing), no walk due
    (flightpoint_step), its own allowance (FLIGHTPOINT_STEPS_PER_GUILD) used
    up, or the walk held by the retry gate or a far walk wall.

    The recorded hold (#765): the guild's six seat-bag steps are spent in
    roster order before a late seat's turn; its destroy is refused and the
    member ended the pass unassigned, so the raid's flight point walks never
    started. A bag step that really runs keeps its place: this fires only on
    a refusal, never in place of a running step. A far slot the walk takes
    here is given back when the walk cannot be taken, so a refused flight
    point step costs nobody else its place. A crossing is never started
    here: the realm's crossing limit refuses most of them."""
    if m.name in state.busy or not m.online or m.in_combat:
        return None
    if m.free_slots is None or int(m.free_slots) < 1:
        return None
    step = flightpoint_step(m, inputs.recent, inputs.cap, state.far)
    if step is None:
        return None
    started, allowance = _allowance(step, state.counters, inputs.per_guild)
    if (
        _rides_across(step)
        or _step_refusal(m, state.busy, started, allowance, step)
        or job_walk_held(m, step, inputs.recent)
    ):
        _release_slots(m.name, state.far, None)
        return None
    return step


def attune_instead(m, inputs, state):
    """The walk to Lothos a raid seat starts in place of a step refused on its
    used-up allowance, or None: offline, fighting or already walking, no walk
    due (attune_step), its own allowance (ATTUNE_STEPS_PER_GUILD) used up, or
    the walk held by the retry gate or a far walk wall.

    The trap profession_instead names, for the rung below it (#4092): on
    2026-12-21 a raid seat on Lothos's continent had its riding trip held in
    one guild pass and its bank trip in the next, and never reached the walk.
    Taking or handing in the quest needs no bag room. A crossing is never
    started here: _attune_boat queues for one."""
    if m.name in state.busy or not m.online or m.in_combat:
        return None
    step = attune_step(m, inputs.recent, inputs.cap, state.far)
    if step is None:
        return None
    started, allowance = _allowance(step, state.counters, inputs.per_guild)
    if (
        _rides_across(step)
        or _step_refusal(m, state.busy, started, allowance, step)
        or job_walk_held(m, step, inputs.recent)
    ):
        _release_slots(m.name, state.far, None)
        return None
    return step


def _attune_boat(m, refused, inputs, state) -> bool:
    """Queue a raid seat for the boat to Lothos's continent in place of a bag
    step refused on its used-up allowance; whether it did.

    A seat with full bags has a bag step due in nearly every pass, and only a
    few a guild get one, so on the other continent it stood still for hours
    and never came to the rung that crosses. It rides with full bags as well
    as with empty ones. Such an ask is served after every other crossing of
    the pass (_Boats.spare), so it takes only a boat that would sail empty."""
    if refused.action not in SEAT_BAG_ACTIONS:
        return False
    step = attune_cross_step(m, inputs.recent)
    boats = state.boats
    if step is None or not boats.slots.rations(step):
        return False
    if _boat_refusal(m, step, inputs.recent, state.busy, boats):
        return False
    boats.spare.add(m.name)
    if not boats.ask(m, step, state.busy, roster=True):
        return False
    state.lines[m.name] = step.said
    return True


def _raid_boat(m, step, inputs, state) -> bool:
    """Queue a raid seat for the boat to its raid's continent (raid_cross_step)
    ahead of `step`, the job this pass chose for it; whether it did.

    A crossing of its own, a hearth, a death loop's way out, a class quest
    under way here and a buy at its honor vendor come first. With no boat free it
    waits for one left over (_Boats.ask) and goes on with `step`."""
    boats = state.boats
    crossing = raid_cross_step(m, inputs.recent)
    if crossing is None or not boats.slots.rations(crossing):
        return False
    if step is not None and (
        step.action in ("hearth", HONOR_POTION_ACTION) or _rides_across(step)
    ):
        return False
    if any(_offer_for(found, m.name) for found in (inputs.loops, inputs.risks)):
        return False
    if _class_quest_under_way(m, step, inputs):
        return False
    if _boat_refusal(m, crossing, inputs.recent, state.busy, boats):
        return False
    if not boats.ask(m, crossing, state.busy, roster=True):
        return False
    state.lines[m.name] = crossing.said
    return True


def _class_quest_under_way(m, step, inputs) -> bool:
    """Whether the member's next class quest move is for a quest it has taken
    and needs no crossing. A walk to it that just failed and waits for hours
    (_failed_road_note), or a class quest that lost its away place
    (_class_place_lost), is not under way."""
    recent = inputs.recent
    if inputs.classes is None:
        return False
    if _class_place_lost(m, recent, inputs.owing, inputs.now):
        return False
    if step is not None and step.action == classquest.ACTION:
        if _failed_road_note(m, step, _step_walks(step), recent):
            return False
    taken = with_recent_takes(m, recent)
    move, _blocked = _class_move(taken, inputs.classes, recent, None, inputs.now)
    if move is None or move.kind in (classquest.CROSS, classquest.ISLE_ORB):
        return False
    return bool((m.quest_log or {}).get(int(move.quest)))


# A CLASS STEP THAT WAITS DOES NOT KEEP A MEMBER STANDING (#4431). The class
# quest is a member's first rung, so while it has a step to make no rung below
# it is asked. When the pass then held that step (the guild's class quest
# allowance used up, or the shared retry gate waiting out its refusals) no row
# was written, and the member got no step at all: neither the stood-still
# hearth, nor its bag trip, nor the walk out of a zone it has outgrown. Both
# holds are right and stay, but the retry gate's lasts hours and the allowance
# can pass a member over for many passes, and it stood on one spot meanwhile.
def below_class_instead(m, refused, inputs, state):
    """The step a member starts in place of a class quest step the commit
    refused: the first rung below the class quest, asked once, as if no class
    step were due. None when the refused step was not a class quest's, when the
    member is offline, dead, fighting or already walking, when no rung below
    has a step, or when that step must wait too.

    It is started against its own rung's allowance. With that used up, the step
    of a member that has stood still for standstill.STILL_MINUTES is kept for
    _start_standing_steps, and any other member waits. A crossing is never
    started here: the realm's crossing limit refuses many of them, and the
    class step may be held for that very refusal.

    A raid seat whose boat was given to another member (_raid_boat) goes on with
    the job it had, its class quest among them."""
    raid = refused.action == ATTUNE_ACTION and _rides_across(refused)
    if refused.action != classquest.ACTION and not raid:
        return None
    if m.name in state.busy or not (m.online and m.alive) or m.in_combat:
        return None
    step, _doing, _note, _gear = _roster_member_step(
        m, inputs, state, class_waits=not raid
    )
    if step is not None:
        started, allowance = _allowance(
            step, state.counters, inputs.per_guild, inputs.loops
        )
        admission_limit = _seat_bag_limit(m, step, allowance, state)
        loop = _offer_for(inputs.loops, m.name)
        if not (_rides_across(step) or job_walk_held(m, step, inputs.recent, loop)):
            if not _step_refusal(m, state.busy, started, admission_limit, step):
                return step
            if (
                int(_member_value(inputs.still, m.name, 0)) >= standstill.STILL_MINUTES
                and step.action != classquest.ACTION
            ):
                state.standing.append((m, step, refused))
    _release_slots(m.name, state.far, inputs.hunts)
    if raid and step is not None and step.action == classquest.ACTION:
        return below_class_instead(m, step, inputs, state)
    return None


def _instead_line(m, step, refused) -> str:
    """The log line for a member given `step` in place of its held class step
    or, for a raid seat, its boat."""
    held = "class quest step" if refused.action == classquest.ACTION else "raid's boat"
    return "%s takes its next job (%s) while its %s waits: %s" % (
        m.name,
        step.action,
        held,
        refused.said,
    )


# A MEMBER THAT STANDS STILL HAS A SMALL ALLOWANCE OF ITS OWN (#4431). The rung
# below a held class step is mostly a bag trip, counted then against
# STEPS_PER_GUILD (now SEAT_BAG_STEPS_PER_GUILD, #2611). In the replayed pass
# those 4 were used before three of its four held members were asked, so each
# stood on. A member that has stood standstill.STILL_MINUTES
# starts that step here once every other member has been planned. Still a bound:
# this many per guild and pass, never a crossing, and a far walk takes one of
# the realm's far walk slots left.
STANDING_STEPS_PER_GUILD = 4


def _start_standing_steps(inputs, state) -> None:
    """Start the steps below_class_instead kept for members standing still
    whose rung's allowance was used up, up to STANDING_STEPS_PER_GUILD.

    The member whose newest guild job row is oldest goes first, one with none
    before any, so a member just given a step goes behind the others. Runs
    after _grant_crossings, whose refusals reach here too, and a member given a
    step stands by for a crossing no more: it starts one step a pass."""
    newest: dict = {}
    for r in inputs.recent or ():
        age = int(r.age_minutes)
        newest[r.name] = min(age, newest.get(r.name, age))
    for member, step, refused in sorted(
        state.standing, key=lambda kept: -newest.get(kept[0].name, math.inf)
    ):
        with _own_error_only(member.name, inputs, state):
            _start_standing_step(member, step, refused, inputs, state)


def _start_standing_step(member, step, refused, inputs, state) -> None:
    """Start one kept step (_start_standing_steps) when its guild's standing
    allowance and, for a far walk, the realm's far walk slots have room."""
    started = state.counters["standing"]
    if _step_refusal(member, state.busy, started, STANDING_STEPS_PER_GUILD, step):
        return
    if (
        state.far is not None
        and any(map(_far_walk_command, _step_walks(step)))
        and not state.far.take(member.name)
    ):
        return
    started[member.guild] = started.get(member.guild, 0) + 1
    state.busy.add(member.name)
    state.steps.append(step)
    state.lines[member.name] = step.said
    state.class_instead.append(_instead_line(member, step, refused))
    state.boats.standby = [s for s in state.boats.standby if s.holder != member.name]
    _count_focus(state.tally, member, step, inputs.fields)


def isle_crossing_instead(m, busy, started, allowance, counters, level):
    """The level crossing a member off the classic continents starts in place
    of a step refused on its used-up allowance (`started` against
    `allowance`), or None: refused for another reason (offline, fighting,
    already walking), no crossing due, or no crossing allowance left.
    `level` is (leveling world, recent rows, cap, death loop, campaign)."""
    if m.name in busy or not m.online or m.in_combat:
        return None
    if started.get(m.guild, 0) < int(allowance):
        return None
    leveling, recent, cap, loop, campaign = level
    room = counters["cross"].get(m.guild, 0) < CROSS_STEPS_PER_GUILD
    found = isle_crossing_first(m, leveling, recent, cap, room, loop, campaign)
    if found is None or found[0] is None:
        return None
    return found[0]


def collect_step(m, commands, cap):
    """The member opens its post: a walk to a mailbox, then every take.

    GUILD MEMBERS NEVER OPENED THEIR MAIL. On wow-dev on 2026-10-04 the
    family's cloth and gear sat unopened in guild members' mailboxes for up to
    157 hours (Aalall 33 letters, Argam 25, Bezki and Cigtek 24 each), every
    one still carrying its items: bandage cloth for the First Aid crafters
    and pieces to wear, posted and never collected. `commands` are mailrun's,
    the same takes and empty-letter deletes the family's own pass writes.
    """
    if not commands:
        return None
    return guildcorps.Step(
        m.name,
        "collect",
        len(commands),
        "%s walks to a mailbox to open %d piece(s) of post" % (m.name, len(commands)),
        rows=tuple(
            guildcorps.Row("mail", command, "", source_for("collect", m.name))
            for command in commands
        ),
        walk=guildcorps.Row(
            "mail",
            guildroute.mailbox_walk_command(cap),
            "",
            source_for("collect-walk", m.name),
        ),
    )


def _collect_first(m, commands, recent, cap):
    if not commands or not m.eligible or not m.online or m.in_combat:
        return None
    if _cooling(m, "collect", recent):
        return None
    return collect_step(m, commands, cap)


def _cohort_note(note: str, pvp) -> str:
    """`note` with a cohort still short naming its count; the member goes about
    its job."""
    if pvp and pvp[1].kind in (pvpgear.GATHERING, pvpgear.COOLING):
        return "; ".join(n for n in (note, pvp[1].said) if n)
    return note


def _seat_class_can_yield(m, recent) -> bool:
    """An approved seat may use a wait, unless it has a class order in flight."""
    return levelling_first(m) and not any(
        r.name == m.name
        and r.action in (classquest.ACTION, classquest.CROSS_ACTION)
        and r.status in IN_FLIGHT_STATUSES
        for r in recent or ()
    )


def _waiting_class_level(m, leveling, recent, cap, loop, campaign, avoid, room, far):
    """A level walk that can use the class wait, with its own gates and slots."""
    step, doing, note = level_step(
        m, leveling, recent, cap, loop, campaign, avoid_zones=avoid
    )
    # A walk on this shore can use the wait; do not queue a second boat.
    if step is None or _rides_across(step) or not _room_for(room, step):
        return None
    if job_walk_held(m, step, recent, loop):
        return None
    if far is not None and any(map(_far_walk_command, _step_walks(step))):
        if not far.take(m.name):
            return None
    return step, doing, note


def _quest_first(
    m,
    classes,
    pet,
    leveling,
    recent,
    cap,
    hunts,
    now,
    far,
    kept,
    crafters,
    master,
    level_room,
    still_for,
    loop=None,
    avoid_zones=(),
    class_waits=False,
    campaign="",
    sale_first=None,
):
    """(the member's step as _member_step returns it, or None; the quest
    note): the rungs ahead of upkeep. A stalled class step's level walk, then
    the class quest, then a hunter's first pet, then a hearth out of a spot it
    has stood on too long (_member_step's docstring has the why). The pet's
    note joins the quest note only once the pet asks nothing. The death-loop
    inputs ride on so the class step holds out of the loop's ground the way
    the level walk beside it already does. A seat whose class work cannot
    start may level before the pet or hearth. `class_waits` leaves the class
    quest out (_member_step). A `sale_first` (_trip_before_quest) is
    returned ahead of them all."""
    if sale_first is not None:
        return (sale_first, sale_first.said, "", ""), ""
    first = stalled_level_first(m, leveling, recent, cap, level_room)
    if first is not None:
        return (*first, ""), ""
    quest_note = ""
    may_yield = _seat_class_can_yield(m, recent)
    if not class_waits:
        step, doing, quest_note = class_step(
            m,
            classes,
            recent,
            cap,
            hunts,
            now,
            far,
            kept,
            crafters,
            master,
            loop=loop,
            avoid_zones=avoid_zones,
            flights=_flights(leveling),
            yield_waits=may_yield,
        )
        if step is not None or doing:
            return (step, doing, quest_note, ""), quest_note
    if may_yield and (class_waits or quest_note):
        first = _waiting_class_level(
            m, leveling, recent, cap, loop, campaign, avoid_zones, level_room, far
        )
        if first is not None:
            step, doing, note = first
            return (step, doing, _join(quest_note, note), ""), quest_note
    step, doing, pet_note = _pet_first(m, pet, recent, cap, far)
    if step is not None:
        return (step, doing, quest_note, ""), quest_note
    quest_note = _join(quest_note, pet_note)
    step = stood_still_step(m, still_for, recent, leveling, classes)
    if step is not None:
        return (step, step.said, quest_note, ""), quest_note
    return None, _join(
        quest_note, stood_at_home_note(m, still_for, recent, leveling, classes)
    )


# A RAID SEAT BELOW THE CAP LEVELS FIRST (SEATS_LEVEL_FIRST, 2026-11-15). The
# target is every approved seat at the cap, and a full level-matched dungeon
# party is the fastest way there, so a seat below the cap is given no errand
# that does not block play: no food walk while it still carries food, no sale
# while its bags have room, no inn, riding, mount or weapon-master walk, no
# post, trainer, profession or mail-collection walk. What blocks play stays: the
# class quest (first, as ever), an empty ration bag, bags below the room floor,
# a death loop's way out, a bag for loot, an upgrade that waits on room, gear,
# and the level walk itself. With no level walk to make, the seat is left to its
# own AI and the guild's dungeon asks. Off: SEATS_LEVEL_FIRST=off.
SEATS_LEVEL_FIRST_ENV = "SEATS_LEVEL_FIRST"
SEAT_NAMES = frozenset(
    seat.name for guild in raidteams.GROUPS for seat in raidteams.seats(guild)
)


def levelling_first(m, environ=None) -> bool:
    """Whether this member is an approved raid seat still below the level cap,
    which levels before it runs any errand that does not block play."""
    env = os.environ if environ is None else environ
    raw = str(env.get(SEATS_LEVEL_FIRST_ENV, "") or "").strip().lower()
    if raw in ("off", "0", "false", "no"):
        return False
    return m.name in SEAT_NAMES and int(m.level) < guildlevel.LEVEL_CAP


def _bags_below_room_floor(m) -> bool:
    """Free bag slots under guildrun.BAG_ROOM_FREE_SLOTS: the sale that blocks
    a run, as the dungeon asks hold such a member for it. Unread bags are not."""
    return m.free_slots is not None and int(m.free_slots) < guildrun.BAG_ROOM_FREE_SLOTS


def _levelling_upkeep(
    m,
    offer,
    recent,
    cap,
    kept,
    quest_note,
    supply_note,
    book=None,
    crafters=None,
    master="",
):
    """_upkeep_first's answer for a seat levelling first: the bags sold when
    below the room floor, then gear; the riding, mount, weapon-master and
    food-in-the-purchase-order walks wait (levelling_first)."""
    step = None
    if _bags_below_room_floor(m) and m.online and m.alive and not m.in_combat:
        if m.eligible and not _sale_cooling(m, "sell", recent):
            step = _sell_step(m, kept, cap, recent)
    if step is not None:
        return (step, step.said, quest_note, ""), supply_note, ""
    step, doing, gear_note = _gear_first(
        m, offer, recent, cap, kept, book, crafters, master
    )
    if step is not None:
        return (step, doing, "", ""), supply_note, gear_note
    return None, supply_note, gear_note


def _on_a_town_stop(m, recent) -> bool:
    """A town action of this member inside TOWN_STOP_MINUTES: it is in town
    now, so a trainer visit costs it no walk of its own."""
    ages = _town_stop_ages(m.name, recent)
    return _in_capital(m) or (bool(ages) and min(ages) <= TOWN_STOP_MINUTES)


def _trade_errands(m, levelling, ctx, supply_note, gear_note):
    """(a found step as _member_step returns it, or None; the cap note): the
    post, the at-ceiling rank walk and the profession errand. A seat levelling
    first takes the rank walk and the profession errand only on a town stop it
    already made, and posts nothing."""
    pvp, pending, recent, cap, assigned, crafters, master, kept, crafting = ctx
    if not levelling:
        step = crafter_post_first(m, crafters, master, kept, recent, cap, crafting)
        if step is not None:
            return (step, step.said, supply_note, gear_note), ""
    cap_note = ""
    if not levelling or _on_a_town_stop(m, recent):
        step, cap_note = _tier_cap_first(m, pvp, pending, recent, cap)
        if step is not None:
            return (step, step.said, supply_note, gear_note), cap_note
    step, learn_note = _profession_first(m, assigned, pvp, pending, recent, cap)
    if step is not None:
        return (step, step.said, supply_note, gear_note), cap_note
    return None, _join(cap_note, learn_note)


def _upkeep_first(
    m,
    offer,
    supply,
    leveling,
    kept,
    recent,
    cap,
    quest_note,
    weapon=None,
    mount=None,
    book=None,
    crafters=None,
    master="",
    levelling=False,
    class_reagents=None,
    spell_reagents=None,
    loop=None,
    avoided_zones=(),
):
    """(the member's step as _member_step returns it, or None; the supply
    note; the gear note): food for a member with nothing to eat or drink, then
    a sale for full bags, then the inn, then riding, then a mount for a member
    with riding and none (mount_step, #779), then the weapon master for
    a carried weapon it has no skill for (weapon_step, #793), then food and gear
    in their purchase order (purse.py). A gear step carries no notes; the
    riding and weapon notes ride on the supply note."""
    # An empty ration bag gets food ahead of every errand. Otherwise the
    # purchase order puts class spells and riding first, then food, then gear.
    hungry = restsupply.empty(m)
    supply_note = ""
    if hungry:
        step, doing, supply_note = _supply_first(
            m, supply, recent, cap, kept, book, crafters, master
        )
        if step is not None:
            return (step, doing, quest_note, ""), supply_note, ""
    step = (
        _full_bags_first(m, kept, recent, cap)
        or _inn_first(m, leveling, recent, cap, loop, avoided_zones)[0]
    )
    if step is not None:
        return (step, step.said, quest_note, ""), supply_note, ""
    if levelling:
        return _levelling_upkeep(
            m, offer, recent, cap, kept, quest_note, supply_note, book, crafters, master
        )
    step, riding_note = riding_step(m, recent)
    if step is not None:
        return (step, step.said, quest_note, ""), supply_note, ""
    step, mount_note = mount_step(m, mount, recent, cap, kept, book, crafters, master)
    if step is not None:
        return (step, step.said, quest_note, ""), supply_note, ""
    riding_note = _join(riding_note, mount_note)
    step, weapon_note = weapon_step(m, weapon, recent, cap)
    if step is not None:
        return (step, step.said, quest_note, ""), supply_note, ""
    riding_note = _join(riding_note, weapon_note)
    if not hungry:
        step, doing, supply_note = _supply_first(
            m, supply, recent, cap, kept, book, crafters, master
        )
        if step is not None:
            return (step, doing, quest_note, ""), supply_note, ""
    step, doing, reagent_note = _class_reagent_first(
        m, class_reagents, recent, cap, kept, spell_reagents
    )
    if step is not None:
        return (
            (step, doing, _join(quest_note, reagent_note), ""),
            _join(supply_note, riding_note),
            "",
        )
    riding_note = _join(riding_note, reagent_note)
    step, doing, gear_note = _gear_first(
        m, offer, recent, cap, kept, book, crafters, master
    )
    if step is not None:
        return (step, doing, "", ""), supply_note, gear_note
    return None, _join(supply_note, riding_note), gear_note


def _room_first(
    m, room, leveling, recent, cap, level_room, still_for, book, kept, crafters, master
):
    """(the member's step as _member_step returns it, or None; the room note)
    for a member whose upgrade waits on room in its bags (`room`, from
    gear.equip_room, #1088), once the class quest asks nothing this pass.

    THE CLASS QUEST STILL COMES FIRST (the operator, 2026-10-06; wow-overseer
    docs/ROLLS.md section 4). #1342 put this step ahead of the class quest,
    because behind it Bonk and Cronk carried a two-hander they could not wear
    for 4.8 days; the pre-ship review of bridge ship c5be54f5 put it back
    behind. A room wait no longer holds anybody: with no slot freed in
    gear.ROOM_WAIT_MINUTES the upgrade is settled with a plain reason until the
    bags change. The room step is one sale, post or destroy, on its own
    cooldown and allowance (ROOM_ACTION). The two ways out of a spot the member
    cannot work from (a stalled class step's level walk, the stood-still
    hearth) still come before it, because a vendor walk from there never
    finishes either. A room step cooling down, used up for these bags
    (ROOM_STEPS_PER_STATE) or with nothing to part with takes no pass, and the
    note says why."""
    if not room:
        return None, ""
    first = stalled_level_first(m, leveling, recent, cap, level_room)
    if first is not None:
        return (*first, ""), ""
    step = stood_still_step(m, still_for, recent, leveling, book)
    if step is not None:
        return (step, step.said, "", ""), ""
    step, _doing, note = equip_room_step(
        m, room, book, recent, cap, kept, crafters, master
    ) or (None, "", "")
    if step is not None:
        return (step, step.said, "", ""), ""
    return None, _join(note, stood_at_home_note(m, still_for, recent, leveling, book))


def _bag_first(member, recovery, recent, far):
    """A due capacity step, reserving a far-walk slot only when one is needed."""
    if recovery is None or _cooling(member, BAG_ACTION, recent):
        return None
    if recovery.far and far is not None and not far.take(member.name):
        return None
    return recovery.step


def _drink_first(m, recent, cap, kept, supply, book, crafters, master):
    """The drink of a healer that carries none, or of a raid seat that is short
    of it (restsupply.low_drink, #2571), ahead of its bag loop, or None.

    The bag loop stands ahead of the food rung, so a healer that always had
    something to sell sold at every turn and went into its group dry, and a
    group waits for its healer's mana before every pull. With no slot free the
    bags still come first, and after a try the supply cooldown gives the bag
    loop its turn."""
    if m.free_slots is None or int(m.free_slots) <= 0 or m.drink is None:
        return None
    if restsupply.raid_drinker(m):
        short = int(m.drink) < restsupply.low_drink(m)
    else:
        healer = raidroles.fits_seat(m.class_id, m.tree, raidroles.SEAT_HEALER)
        short = healer and int(m.drink) <= 0
    if not short:
        return None
    return _supply_first(m, supply, recent, cap, kept, book, crafters, master)[0]


def _capacity_first(m, bag, kept, recent, cap, far, rations):
    """A due bag step, else the drink of a dry healer or a raid seat short of it (`rations`: what
    _drink_first reads), else a raid seat's bag loop (#2609)."""
    return (
        _bag_first(m, bag, recent, far)
        or _drink_first(m, recent, cap, kept, *rations)
        or seat_loop_first(m, kept, recent, cap)
    )


def _loop_first(
    m,
    loop,
    risk,
    leveling,
    recent,
    cap,
    campaign,
    supply,
    kept,
    classes,
    mates,
    looping,
    avoided_zones,
    bag=None,
):
    """A death loop's way out first (death_loop_first), then the prevention
    intervention for a member at risk of one (death_risk_first, #2591), or
    None when neither rung starts a step."""
    found = death_loop_first(
        m,
        loop,
        leveling,
        recent,
        cap,
        campaign,
        supply,
        kept,
        classes,
        mates=mates,
        looping=looping,
        avoided_zones=avoided_zones,
        bag=bag,
    )
    if found is not None:
        return found
    if risk is not None and _in_loop_zone(m, risk):
        return death_risk_first(
            m,
            risk,
            leveling,
            recent,
            cap,
            campaign,
            supply,
            kept,
            classes,
            mates=mates,
            looping=looping,
            avoided_zones=avoided_zones,
            bag=bag,
        )
    return None


def _isle_room_first(
    m,
    leveling,
    recent,
    cap,
    level_room,
    loop,
    campaign,
    equip_room,
    still_for,
    classes,
    kept,
    crafters,
    master,
    quest_note,
):
    """(a found step or None, the quest note carried on): the boat off the
    isle for a member that has outgrown it, then room in the bags for an
    upgrade the world cannot put on without it, keeping its note."""
    found = isle_crossing_first(m, leveling, recent, cap, level_room, loop, campaign)
    if found is not None:
        return (*found[:2], quest_note, ""), quest_note
    found, room_note = _room_first(
        m,
        equip_room,
        leveling,
        recent,
        cap,
        level_room,
        still_for,
        classes,
        kept,
        crafters,
        master,
    )
    if found is not None:
        return found, quest_note
    return None, _join(quest_note, room_note)


def _member_step(
    m,
    offer,
    mail,
    trades,
    fields,
    doors,
    pending,
    crafters,
    master,
    kept,
    recent,
    cap,
    pvp=None,
    leveling=None,
    crafting=False,
    classes=None,
    hunts=None,
    now=0.0,
    far=None,
    level_room=True,
    still_for=0,
    supply=None,
    pet=None,
    weapon=None,
    equip_room=None,
    mount=None,
    loop=None,
    bag=None,
    campaign="",
    mates=(),
    looping=(),
    assigned=None,
    risk=None,
    avoided_zones=(),
    class_reagents=None,
    spell_reagents=None,
    class_waits=False,
    sale_first=None,
):
    """A death loop's way out of its zone first (death_loop_first, #1464),
    then the one trip ahead of the class quest (`sale_first`): the sale of a
    raid seat with full bags (seat_sale_before_quest, #3731), or the food or
    drink of a member that has none (ration_before_quest, #2422), then a class quest, then a hunter's first pet, then a hearth out of a
    spot it cannot leave, then the boat off the isle for a member that has
    outgrown it (isle_crossing_first, #2047), then room in the bags for an upgrade the world
    cannot put on without it (_room_first, #1088), then an owned or paid bag
    for maintenance members short of space (guildbags), then food for a member
    with nothing to eat or drink,
    then a sale for bags that leave loot on the corpse (loot_room_short), then
    the inn, then riding, then a mount (`mount`, a mountbuy.Facts), then the
    weapon master for a carried weapon it has no
    skill for (`weapon`, a weaponskill.Offer), then gear and food in its
    purchase order (purse.py), then
    the trainer for a trade at its tier cap (_tier_cap_first, #1116), then
    PvP for an upgrade, then the post, then a walk out of an outgrown zone,
    then the member's ordinary job (a craft-focus guild's trade work when
    `crafting`), keeping the notes.

    THE CLASS QUEST COMES FIRST (the operator, 2026-10-06: the highest-priority
    job in the guild). It is the first rung here, ahead of the make-room step
    for an upgrade, gear, PvP, post, the level walk and every ordinary job, and it has its own allowance per guild
    (CLASSQUEST_STEPS_PER_GUILD), so no other kind of step can use up the
    passes it needs. A member held on a class quest is also kept out of the
    guild's dungeon asks (the bridge's mid_job set).

    Two exceptions. A member with nothing to eat or drink buys some once before
    its next class step (ration_before_quest). And a class step that keeps
    failing (class_stall_hold):
    while its hold lasts, the member's level walk out of an outgrown zone goes
    ahead of it, when the guild has a level walk left this pass (`level_room`)
    and the member has a walk to make. Otherwise the class step is first, as
    above.

    A member that has stood on one spot for standstill.STILL_MINUTES
    (`still_for`) with nothing asked of it hearths home before anything else
    is asked (stood_still_step).

    The death loop's rung buys food first while the loop is listed, in its
    zone or in town after the hearth (death_loop_first).

    A SEAT BELOW THE CAP LEVELS FIRST (levelling_first): of the rungs between
    the class quest and the level walk, only those that block play stay, and
    the walk to Lothos for the Core attunement once the quest admits the seat
    (attune_step, #4211).

    `class_waits` leaves the class quest rung out, for a member whose class
    step this pass already held (below_class_instead)."""
    levelling = levelling_first(m)
    found = _loop_first(
        m,
        loop,
        risk,
        leveling,
        recent,
        cap,
        campaign,
        supply,
        kept,
        classes,
        mates,
        looping,
        avoided_zones,
        bag=bag,
    )
    if found is not None:
        return found
    found, quest_note = _quest_first(
        m,
        classes,
        pet,
        leveling,
        recent,
        cap,
        hunts,
        now,
        far,
        kept,
        crafters,
        master,
        level_room,
        still_for,
        loop=loop,
        avoid_zones=avoided_zones,
        class_waits=class_waits,
        campaign=campaign,
        sale_first=sale_first,
    )
    if found is not None:
        return found
    found, quest_note = _isle_room_first(
        m,
        leveling,
        recent,
        cap,
        level_room,
        loop,
        campaign,
        equip_room,
        still_for,
        classes,
        kept,
        crafters,
        master,
        quest_note,
    )
    if found is not None:
        return found
    step = _capacity_first(
        m, bag, kept, recent, cap, far, (supply, classes, crafters, master)
    )
    if step is not None:
        return step, step.said, quest_note, ""
    found, supply_note, gear_note = _upkeep_first(
        m,
        offer,
        supply,
        leveling,
        kept,
        recent,
        cap,
        quest_note,
        weapon,
        mount,
        classes,
        crafters,
        master,
        levelling,
        class_reagents=class_reagents,
        spell_reagents=spell_reagents,
        loop=loop,
        avoided_zones=avoided_zones,
    )
    if found is not None:
        return found
    # THE RAID SEAT'S WALKS (#765, #4091): after what keeps the seat playing,
    # before its trades, PvP, post and ordinary job.
    step = raid_seat_step(m, recent, cap, far)
    if step is not None:
        return step, step.said, _join(quest_note, supply_note), gear_note
    found, cap_note = _trade_errands(
        m,
        levelling,
        (pvp, pending, recent, cap, assigned, crafters, master, kept, crafting),
        supply_note,
        gear_note,
    )
    if found is not None:
        return found
    step, doing, held = _pvp_first(
        m,
        pvp,
        recent,
        cap,
        kept,
        pet_due(m, pet, recent, cap, far),
        classes,
        crafters,
        master,
    )
    if step is not None or held:
        return step, doing, _join(supply_note, cap_note), gear_note
    supply_note = _join(supply_note, cap_note, doing)
    supply_note = _cohort_note(supply_note, pvp)
    if not levelling:
        step = _collect_first(m, mail, recent, cap)
        if step is not None:
            return step, step.said, supply_note, gear_note
    step, doing, level_note = level_step(
        m,
        leveling,
        recent,
        cap,
        loop,
        campaign,
        avoid_zones=avoided_zones,
        classes=classes,
    )
    if step is not None or doing:
        return step, doing, supply_note, gear_note
    if levelling:
        # No level walk to make: the seat is left to its own AI and the
        # guild's dungeon asks, not sent on an ordinary job's walk.
        return (
            None,
            "%s levels first, with its dungeon group" % m.name,
            _join_once(quest_note, supply_note, level_note),
            gear_note,
        )
    step, doing, note = _plan_member(
        m,
        trades,
        fields,
        doors,
        pending,
        crafters,
        master,
        kept,
        recent,
        cap,
        crafting,
    )
    return (
        step,
        doing,
        _join_once(quest_note, supply_note, level_note, note),
        gear_note,
    )


def _join_once(*parts) -> str:
    """`_join`, each clause once: a capped trade's purse note is said by the
    tier cap rung and again by the ordinary job's train step."""
    said = []
    for part in parts:
        for clause in str(part or "").split("; "):
            if clause and clause not in said:
                said.append(clause)
    return "; ".join(said)


def _level_blocked_why(m, world, campaign, loop, avoided_zones=()) -> str:
    """Why the level walk starts nowhere, or "": no world read, a member
    offline or fighting, a member at the level cap, or a roster family member
    whose family holds a campaign or who is not standing on death ground
    (levelroute walks roster members; the escape is the one exception,
    #1620, and a campaign holds it off, #1873). Death ground is the listed
    loop's zone or any zone already avoided."""
    # EVERY MEMBER, NATURAL OR NOT (2026-10-05). The natural reset gates what
    # a member contributes, not where it walks: on the dev realm 1 of Cave's
    # 60 and none of Bonkers' 56 held a reset, so a step gated on it walked
    # nobody, and Cave's level 14-15 priests stayed in their starting zones.
    if world is None:
        return "the level world is unread"
    if not m.online:
        return "it is offline"
    if m.in_combat:
        return "it is fighting"
    on_ground = _on_death_ground(m, loop, avoided_zones)
    if m.level >= guildlevel.LEVEL_CAP and not on_ground:
        return "it is at the level cap"
    if m.name in world.roster and (campaign or not on_ground):
        return "it is a roster family member, walked by the family route"
    return ""


def _level_avoid(loop, avoid_zones):
    """The hub zones the level walk never chooses: the death loop's zone,
    plus the zones a formed loop leaves avoided until a level gain (#2591)."""
    avoided = {loop.zone} if loop is not None else set()
    return avoided | {int(z) for z in avoid_zones or ()}


def level_step(
    m, world, recent, cap, loop=None, campaign="", avoid_zones=(), classes=None
):
    """(step or None, what it does, a note): a member that has outgrown
    where it stands (its quests there have run out, or its band) walks to the
    flight master of a quest hub where it has open quests (guildlevel.py).

    Never a roster family member (levelroute walks those), never at the level
    cap, never while offline, fighting or dead, never on a way that has killed
    it (deadly_hub_note), never to a hub zone whose roaming elites reach near
    its level, which it leaves when it stands in one (guildlevel.roamer_why),
    and at most once per COOLDOWN_MINUTES["level"]. The
    one exception to the roster refusal is a death loop's escape (#1620): a
    roster member standing in the zone it keeps dying in is walked out by
    this pass, because levelroute only puts that zone last, never out, and
    the loop's hearth rung may not be able to start. The
    walk is `walk-to-spawn creature:` naming the flight master's spawn, at the
    pass's cap. When the hub lies across the water, from map 530 or from a
    continent, the step is its side's boat or zeppelin (level_cross_step) or
    orb (level_orb_step) instead. From Teldrassil to a mainland spot on the
    same map, the step is the Rut'theran boat (island_boat_step), the ride
    class_boat_step already writes.

    With `loop` (a deathloop.Loop) the loop's zone is never the hub chosen,
    and a member standing in it has outgrown it on the deaths alone.

    NOT WHILE ITS FAMILY HOLDS A CAMPAIGN (#1873). With `campaign` (the
    family's campaign door, "" for none) the escape is off and the roster
    refusal stands: the queue coordinator stages the family at that dungeon's
    door, and a walk to a quest hub of another zone pulls the member away
    from it. levelroute keeps the member, as it keeps every roster member
    outside a death loop.
    """
    return _level_decision(
        m, world, recent, cap, loop, campaign, avoid_zones, classes=classes
    )[:3]


def _level_outgrown(m, world, loop, avoided_zones=()):
    """(why the member has outgrown where it stands or "", its side's bands,
    its open quests or None) as the level step reads them."""
    bands = world.bands.get(guildlevel.side_of(m.race), {})
    # A ZONE IS LEFT WHEN ITS QUESTS RUN OUT (2026-10-10): its open quests for
    # this member (guildlevel.open_quests), once its rewarded quests are read.
    # A member at the cap has no quests to count (its walk out of a death loop
    # is to any hub whose band reaches its level, #2152).
    at_cap = m.level >= guildlevel.LEVEL_CAP
    opens = (
        None if at_cap else guildlevel.member_opens(world, m.race, m.level, m.rewarded)
    )
    why = (
        guildlevel.outgrown(m.level, m.race, m.map_id, m.zone_id, bands, opens)
        or guildlevel.roamer_why(m.level, m.zone_id, _roamers(world, m))
        or _loop_why(m, loop, avoided_zones)
    )
    return why, bands, opens


def _roamers(world, m) -> dict:
    """zone id -> the level of the roaming elites around the hub of the
    member's side (guildlevel.World.roamers), {} while unread."""
    sides = getattr(world, "roamers", None) or {}
    return sides.get(guildlevel.side_of(m.race), {})


def _undergeared_for_escape(member, loop):
    """Use worn gear only when choosing a destination for a death escape."""
    worn = member.worn
    return (
        loop is not None
        and worn is not None
        and gearup.stale_gear({"level": member.level, "equipped": worn.equipped})
    )


def _level_decision(
    m, world, recent, cap, loop=None, campaign="", avoid_zones=(), classes=None
):
    """level_step's (step or None, what it does, a note), and fourth the
    reason of a branch that returns none of the three: blocked
    (_level_blocked_why), not outgrown, already at the flight master, or the
    walk's cooldown. level_step keeps those quiet, as most members are in one
    of them every pass; _isle_lines names them for a member that waits on its
    crossing off the starting lands (#2400)."""
    # The opening refusals (no world, offline or fighting, at the cap, and
    # the roster refusal with the death loop's escape ahead of it) are
    # _level_blocked_why's read.
    blocked = _level_blocked_why(m, world, campaign, loop, avoided_zones=avoid_zones)
    if blocked:
        return None, "", "", blocked
    why, bands, opens = _level_outgrown(m, world, loop, avoided_zones=avoid_zones)
    if not why:
        return None, "", "", "it has not outgrown where it stands"
    # A GHOST IS WALKED NOWHERE (2026-10-09). On the dev realm 45 of 207 level
    # walks in a day went to a dead member: each was refused "character is
    # dead" and started the walk's two hour cooldown, so the member stood in
    # its outgrown zone up to two hours longer once it was alive again.
    if not m.alive:
        return None, "", _held_note(m, 0), ""
    choice = guildlevel.choose(
        m.level,
        m.race,
        m.map_id,
        bands,
        world.masters,
        zone_id=m.zone_id,
        orbs=getattr(world, "orbs", None),
        opens=opens,
        nodes=m.taxi_nodes,
        avoid=_level_avoid(loop, avoid_zones),
        roamers=_roamers(world, m),
        easier=_undergeared_for_escape(m, loop),
    )
    if choice.refused:
        choice = _shelter(m, world, bands, loop, avoid_zones, recent) or choice
    if choice.refused:
        return None, "", guildlevel.refused_note(m.name, m.level, why, choice), ""
    if choice.orb is not None:
        return (*level_orb_step(m, choice, why, recent, cap), "")
    if choice.crosses:
        return (*level_cross_step(m, choice, why, recent), "")
    if (
        classes is not None
        and int(m.level or 0) >= guildlevel.LEVEL_CAP
        and m.role == RAIDER
        and not m.raid_called
        and works_class_quest(m, classes, recent)
    ):
        return None, "", "", "it owes a class quest"
    master = choice.master
    place = choice.place or master.name
    if guildlevel.there(m.map_id, m.x, m.y, master):
        return None, "", "", "it already stands at the flight master at %s" % place
    deadly = deadly_hub_note(m, master, choice, recent)
    if deadly:
        return None, "", deadly, ""
    # A shelter's way that was refused cost no step, and _shelter passes over
    # that hub, so the next one is asked now.
    walked = [r for r in recent or () if not (choice.shelter and _way_refused(r))]
    if _cooling(m, guildlevel.ACTION, walked):
        return None, "", "", "its last level walk to %s is still cooling down" % place
    said = guildlevel.said(m.name, m.level, why, choice)
    spot = Spot(
        kind="creature",
        spawn=master.spawn,
        map_id=master.map_id,
        x=master.x,
        y=master.y,
        name=master.name or choice.place,
        why=why,
    )
    # Teldrassil and the mainland hub are one map and one guildlevel ground
    # (no pocket), so choose() names this walk. The module refuses it
    # (classquest.ACROSS_WATER_REASON). The boat is the one class_boat_step
    # writes. A hearthstone bound on the island is not the way off
    # (hearth_cross stays false).
    if across_the_water(m, spot):
        step, doing, note = island_boat_step(
            m,
            classquest.Move(kind="walk", quest=int(master.spawn), said=said),
            spot,
            recent,
            guildlevel.ACTION,
            guildlevel.CROSS_ACTION,
            crossing_cooling,
            hearth_cross=False,
        )
        return step, doing, note, ""
    return _spot_step(m, spot, guildlevel.ACTION, cap, said), said, "", ""


def _shelter(m, world, bands, loop, avoided_zones, recent=()):
    """The last way off death ground (guildlevel.shelter), or None: for a
    member standing on it whose hearthstone is no way out, bound on such ground
    too or off its raid's continent (hearth_leaves_raid). A hub whose way
    killed it or was refused lately (refused_marks) is passed over."""
    if not _on_death_ground(m, loop, avoided_zones):
        return None
    if not (home_in_loop_zone(m, loop, avoided_zones) or hearth_leaves_raid(m)):
        return None
    closed = refused_marks(m.name, recent, guildlevel.ACTION)
    return guildlevel.shelter(
        m.level,
        m.race,
        m.map_id,
        m.zone_id,
        m.x,
        m.y,
        bands,
        {k: h for k, h in world.masters.items() if int(h.spawn) not in closed},
        avoid=_level_avoid(loop, avoided_zones),
        roamers=_roamers(world, m),
    )


def _loop_why(m, loop, avoided_zones=()) -> str:
    """Why a member on death ground leaves it, or "".

    In the listed loop's zone the deaths of that loop are the reason. In any
    other zone the judgement already avoids, the member is on the same ground
    after the listing has gone quiet or the deaths were spread over zones, so
    the zone it stands in is the reason."""
    if _in_loop_zone(m, loop):
        return "it died %d times in %s within an hour with no level gained" % (
            loop.deaths,
            loop.place,
        )
    if _in_the_open(m) and _stands_in_avoided(m, avoided_zones):
        return "it keeps dying in %s, a zone it already leaves avoided" % _stand_place(
            m
        )
    return ""


def _in_loop_zone(m, loop) -> bool:
    """The member stands in the zone of its death loop."""
    return (
        loop is not None and m.zone_id is not None and int(m.zone_id) == int(loop.zone)
    )


def _avoid_ids(zones) -> set:
    """Zone ids a death judgement holds out. An unread or zero id is not one."""
    found = set()
    for zone in zones or ():
        try:
            number = int(zone)
        except (TypeError, ValueError):
            continue
        if number > 0:
            found.add(number)
    return found


def _zone_number(zone) -> int:
    try:
        number = int(zone)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _stands_in_avoided(m, avoided_zones=()) -> bool:
    """The member's live zone is one its deaths already leave avoided."""
    return _zone_number(getattr(m, "zone_id", None)) in _avoid_ids(avoided_zones)


def _on_death_ground(m, loop, avoided_zones=()) -> bool:
    """Standing in the listed loop's zone, or in the open world in a zone
    already avoided.

    The listed loop is one zone and it leaves the quiet clock. The zones a
    formed loop or a rover's day named stay avoided until a level gain or
    deathloop.AVOID_SECONDS (#2591, #4341). Standing in one of them, on a
    continent, is the same ground the escape leaves. An avoided zone inside
    an instance is not: the listed loop still owns its own zone there, and a
    day of avoidance must not hold every rung of a run."""
    if _in_loop_zone(m, loop):
        return True
    return _in_the_open(m) and _stands_in_avoided(m, avoided_zones)


def _stand_place(m) -> str:
    zone = _zone_number(getattr(m, "zone_id", None))
    if not zone:
        return "the zone it stands in"
    return levelroute.zone_name(zone, getattr(m, "map_id", None))


def _ground_place(m, loop) -> str:
    """The place the escape names: the listed loop's, else where it stands."""
    if _in_loop_zone(m, loop):
        return loop.place
    if _zone_number(getattr(m, "zone_id", None)):
        return _stand_place(m)
    if loop is not None:
        return loop.place
    return _stand_place(m)


def _escape_reason(m, loop) -> str:
    """Why the member leaves the ground it stands on."""
    if _in_loop_zone(m, loop):
        return loop.reason()
    return "it keeps dying in %s, a zone it already leaves avoided" % _stand_place(m)


def _home_zone(m):
    """The zone the hearthstone is bound in, or None when the home is unread."""
    return guildlevel.home_zone_of(
        getattr(m, "home_map", None),
        getattr(m, "home_x", None),
        getattr(m, "home_y", None),
        getattr(m, "home_zone", None),
    )


def _home_place(m) -> str:
    home = _home_zone(m)
    if home is None:
        return "the zone its hearthstone is bound in"
    return levelroute.zone_name(int(home), getattr(m, "home_map", None))


# A MEMBER THAT DIES FIVE TIMES AN HOUR IN ONE ZONE LEAVES IT (#1464). Measured
# on the dev realm on 2026-10-25: a level 21 priest of Cave died 167 times in a
# day in Redridge Mountains and the Wetlands, mostly to creatures under its
# level, and gained no level. Every spirit healer and corpse run put it back
# where its own AI kept choosing to quest. A player in that loop stops, goes to
# town to repair, sell and train, and quests somewhere else.
# What marks a death loop's hearth step among the hearth steps; _step_refusal
# reads it so only this step, and no other hearth, is asked in a fight.
LOOP_HEARTH_ERRAND = " for a town errand"


def death_loop_hearth(m, loop, recent, world=None, cap=None, *, avoided_zones=()):
    """The hearth home of a member on death ground, or None.

    Death ground is the listed loop's zone or any zone already avoided
    (_on_death_ground). Only a member online and alive, in the open world,
    on that ground, with no hearth inside the hearth cooldown
    (_loop_hearth_cooled: a hearth that met the member dead waits the short
    retry until DEAD_HEARTH_RETRIES asks of the hour stand), and whose
    hearthstone is not bound on that ground (`home_in_loop_zone`) or
    where it stands (stone_step). A fight does not block the ask.

    With `world` (guildlevel.World) the step carries a second row, the walk on
    from the home to a hub of another zone (death_loop_onward, #2014)."""
    if not _on_death_ground(m, loop, avoided_zones):
        return None
    if home_in_loop_zone(m, loop, avoided_zones):
        return None
    # IN A FIGHT TOO (#2152). A looper is in combat at most passes: a member
    # left idle in a hostile camp dies again and again with the combat flag
    # set, and an escape that gave up on the flag never issued at all. The module refuses the cast for the fight
    # at no cost and the hearth is asked again (PASSING_HEARTH_REASONS), so the
    # ask that lands is the one in a gap, as the stranded knight's recall is.
    if not (m.online and m.alive) or not _in_the_open(m):
        return None
    if _loop_hearth_cooled(m, recent):
        return None
    said = "%s hearths home to town%s (repair, sell, train): %s" % (
        m.name,
        LOOP_HEARTH_ERRAND,
        _escape_reason(m, loop),
    )
    walks = ()
    onward = death_loop_onward(m, loop, world, recent, cap, avoided_zones=avoided_zones)
    if onward is not None:
        walk, place = onward
        walks = (walk,)
        said = "%s, then walks on to the flight master at %s" % (said, place)
    return stone_step(m, said, walks)


# THE WAY OUT WITHOUT WAITING FOR THE PASS (#3844, wayout.py). The bridge looks
# once a minute for a member that just died alone on ground shut to it and still
# stands there. One ask a member in this many minutes, whatever came of it.
WAY_OUT_GAP_MINUTES = 10


def _stone_takes_it_off(m, avoided, deaths, onward) -> bool:
    """Whether the hearthstone leads off the ground `m` keeps dying on.

    Bound on open ground it does. Bound in another shut zone it does when that
    zone killed the member less in the last day than this one. Bound in this very
    zone it does only with a walk on from the inn (`onward`): the inn is safe, the
    ground around it is what kills. stone_step refuses a member at its inn."""
    home = _zone_number(_home_zone(m))
    here = _zone_number(m.zone_id)
    if home not in _avoid_ids(avoided):
        return True
    if home == here:
        return onward is not None
    killed = deaths or {}
    return int(killed.get(home, 0)) < int(killed.get(here, 0))


def _bound_where_it_dies(m) -> bool:
    """Its hearthstone is bound in the zone it stands in."""
    return _zone_number(_home_zone(m)) == _zone_number(m.zone_id) != 0


def _beside_a_flight_master(m, world) -> bool:
    """Whether a flight master that deals with its side stands beside `m`."""
    race = int(getattr(m, "race", 0) or 0)
    return any(
        situation.deals_with(enemy, race)
        and guildlevel.there(m.map_id, m.x, m.y, master)
        for master, enemy in _flights(world)
    )


def _hub_off(m, avoided, recent, world):
    """The guildlevel.Choice `m` walks to off its own inn's zone, or None: a hub
    on its map outside the shut zones, not one whose way was refused or killed it
    (_capped_hub_choice). Beside a flight master a hub whose flight point it
    knows comes first: the module offers a far walk that flight. Where no hub
    fits the cap, the shelter of a member with no other way out (_shelter): the
    nearest hub it has outgrown."""
    if world is None or m.name in getattr(world, "roster", ()):
        return None
    bands = world.bands.get(guildlevel.side_of(m.race), {})
    return _capped_hub_choice(
        m,
        None,
        world,
        bands,
        guildlevel.member_opens(world, m.race, m.level, m.rewarded),
        _home_zone(m),
        avoided,
        recent,
        flies=_beside_a_flight_master(m, world),
    ) or _shelter(m, world, bands, None, avoided, recent)


def _level_walk_waits(m, recent) -> bool:
    """A level walk of `m` runs or cools. A hub that refused the way cost no
    step (death_loop_resume), and a walk refused because the member was busy or
    the realm full (passing_train_row) judged neither the road nor the hub: both
    hold the next ask WAY_OUT_GAP_MINUTES and no longer. The walk on after a
    hearth is asked inside the worldserver's hold after a death, so it is refused
    so nearly every time."""
    if any(
        r.name == m.name
        and r.action == guildlevel.ACTION
        and int(r.age_minutes) < WAY_OUT_GAP_MINUTES
        for r in recent or ()
    ):
        return True
    rows = [r for r in recent or () if not _way_refused(r) and not passing_train_row(r)]
    return _cooling(m, guildlevel.ACTION, rows)


def _walk_off(m, avoided, recent, world, cap):
    """The walk to a hub of another zone without the hearthstone, or None (#3844).

    For a member that died on ground its own stone is bound in, where the stone
    is spent or lands it where it stands. The first look hearthed such a member to
    its inn, the hub it was to walk on to refused the way, and nothing asked for
    the next one."""
    if not _bound_where_it_dies(m) or _level_walk_waits(m, recent):
        return None
    choice = _hub_off(m, avoided, recent, world)
    if choice is None:
        return None
    master = choice.master
    spot = Spot(
        kind="creature",
        spawn=master.spawn,
        map_id=master.map_id,
        x=master.x,
        y=master.y,
        name=master.name or choice.place,
    )
    place = choice.place or master.name
    return guildcorps.Step(
        m.name,
        guildlevel.ACTION,
        int(master.spawn),
        "%s walks off %s, where it just died and its hearthstone is bound, to the "
        "flight master at %s" % (m.name, _stand_place(m), place),
        rows=(
            guildcorps.Row(
                "job",
                spot.command + _cap_word(guildcorps.NEAR if cap is None else cap),
                "",
                source_for(guildlevel.ACTION, m.name),
            ),
        ),
        goal=place,
    )


def no_way_out(m, avoided, deaths, recent, world) -> str:
    """Why a member that keeps dying where its own stone is bound gets no step,
    or "": every hub is shut to it, refused its way or killed it on it."""
    here = _zone_number(m.zone_id)
    lone = int((deaths or {}).get(here, 0))
    if lone < deathloop.IDLE_CAP_MIN_DEATHS or world is None:
        return ""
    if not (m.online and m.alive and _in_the_open(m)) or m.grouped:
        return ""
    if m.name in getattr(world, "roster", ()) or not _bound_where_it_dies(m):
        return ""
    if _hub_off(m, _avoid_ids(avoided) | {here}, recent, world) is not None:
        return ""
    return (
        "%s keeps dying in %s, where its hearthstone is bound (%d lone deaths in a "
        "day), and no hub is left to walk to" % (m.name, _stand_place(m), lone)
    )


def way_out(m, avoided, deaths, recent, world, cap):
    """The hearth of a capped member off a zone shut to it, or None.

    `avoided` is the member's shut zones as the server holds them (deathavoid),
    `deaths` zone -> its lone deaths there in the last day. The bridge has already
    left out everybody on a walk, a run or a raid.

    THE ZONE OF ITS OWN INN IS NEVER ON THAT LIST (deathloop.idle_shut_zones,
    Guard 3), and members keep dying in such a zone too. So the ground it stands
    on also counts with the deaths that shut any other zone,
    IDLE_CAP_MIN_DEATHS of its own.

    WHERE THE STONE IS NO WAY OFF, THE WALK ALONE IS (_walk_off)."""
    if int(m.level or 0) < guildlevel.LEVEL_CAP or m.grouped or m.in_combat:
        return None
    if not (m.online and m.alive and _in_the_open(m)):
        return None
    here = _zone_number(m.zone_id)
    avoided = _avoid_ids(avoided)
    if int((deaths or {}).get(here, 0)) >= deathloop.IDLE_CAP_MIN_DEATHS:
        avoided.add(here)
    if not _stands_in_avoided(m, avoided):
        return None
    if any(
        r.name == m.name
        and r.action == "hearth"
        and int(r.age_minutes) < WAY_OUT_GAP_MINUTES
        for r in recent or ()
    ):
        return None
    onward = death_loop_onward(m, None, world, recent, cap, avoided_zones=avoided)
    if (
        _loop_hearth_cooled(m, recent)
        or hearth_lands_where_it_stands(m)
        or not _stone_takes_it_off(m, avoided, deaths, onward)
    ):
        return _walk_off(m, avoided, recent, world, cap)
    said = "%s hearths out of %s, where it just died: %d lone deaths there in a day" % (
        m.name,
        _stand_place(m),
        int((deaths or {}).get(here, 0)),
    )
    if onward is None:
        return stone_step(m, said)
    walk, place = onward
    return stone_step(
        m, "%s, then walks on to the flight master at %s" % (said, place), (walk,)
    )


# THE ASK THAT MET THE MEMBER DEAD IS BOUNDED (#3844). A corpse run ends on
# its own and the module answers the same row Later for it, so the escape asks
# again on the short retry. But a member the reads keep catching dead — one
# that dies again inside every read-to-serve window — is not asked at every
# pass for the rest of the hour: once this many asks of the hour have come
# back "character is dead", the next dead-refused row holds the hour again.
# The count reads only this hour, so the escape tries again when it has
# passed.
DEAD_HEARTH_RETRIES = 3


def dead_hearth_asks(name, recent) -> int:
    """How many asks for a hearth the module answered with the dead refusal
    stand in `recent` within the hearth's hour: the rows of one ask count
    once (RESUME_ASK_BURST_MINUTES), as `_held_since_hearth` counts — the
    asks of one pass stand seconds apart, two passes about twenty minutes."""
    ages = sorted(
        (
            int(r.age_minutes)
            for r in recent or ()
            if r.name == name
            and dead_hearth_row(r)
            and int(r.age_minutes) < COOLDOWN_MINUTES["hearth"]
        ),
        reverse=True,
    )
    asks = 0
    ask_age = None
    for age in ages:
        if ask_age is None or ask_age - age > RESUME_ASK_BURST_MINUTES:
            asks += 1
            ask_age = age
    return asks


def _loop_hearth_cooled(m, recent) -> bool:
    """Whether the death loop's escape hearth waits, as `_cooling` reads it,
    except that a row which met the member dead holds only the short retry
    (the stone spent nothing) until DEAD_HEARTH_RETRIES asks of the hour
    stand, when it holds the hour again."""
    spent = dead_hearth_asks(m.name, recent) >= DEAD_HEARTH_RETRIES
    minutes = COOLDOWN_MINUTES["hearth"]
    for r in recent or ():
        if r.name != m.name or r.action != "hearth":
            continue
        wait = _step_row_wait(r, minutes)
        if spent and dead_hearth_row(r):
            wait = minutes
        if int(r.age_minutes) < wait:
            return True
    return False


# THE HEARTH LETS GO ON ARRIVAL, SO THE WALK ON IS PART OF IT (#2014). The
# hearth row releases its hold once the member lands, and the member's own
# wandering then picks the nearest ground for its level, which is the zone it
# was dying in; the next guild jobs pass comes 15 to 20 minutes later. Read on
# the dev realm on 2026-11-08: of 184 guild-job hearths in a day, 58 were
# followed by another death in the zone just left within two hours (median
# about 22 minutes, 16 within 15), and Jawless hearthed out of The Hinterlands
# to Hammerfall at 01:38 and died in The Hinterlands again at 01:43. So the
# hearth step walks on, in the same step, to the flight master of a hub of
# another zone that fits the member's level, chosen from the home and never in
# the loop's zone; the walk holds the member until it gets there.
def death_loop_onward(m, loop, world, recent, cap, *, avoided_zones=()):
    """(walk row, place) from the member's hearth home to a hub flight master
    outside the current loop and earlier avoided zones, or None.

    None without a world read, for a roster family member (levelroute walks
    those), with the home unread, when the hub is reached only by a crossing or
    an orb, when the member's home is already at the hub, or when a level walk
    to that hub has killed it (deadly_hub_note) or was refused lately
    (refused_marks). A member at the level cap whose chooser refuses, or names
    such a hub, falls back to a capped hub choice (_capped_hub_choice).
    The row is written as a level walk (guildlevel.ACTION), so the level
    cooldown and the deadly-way read see it."""
    if world is None or (loop is None and not _avoid_ids(avoided_zones)):
        return None
    if cap is None:
        cap = guildcorps.NEAR
    if m.name in world.roster:
        return None
    home_map = getattr(m, "home_map", None)
    home_x = getattr(m, "home_x", None)
    home_y = getattr(m, "home_y", None)
    if home_map is None or home_x is None or home_y is None:
        return None
    home_zone = guildlevel.home_zone_of(
        home_map, home_x, home_y, getattr(m, "home_zone", None)
    )
    bands = world.bands.get(guildlevel.side_of(m.race), {})
    opens = guildlevel.member_opens(world, m.race, m.level, m.rewarded)
    choice = guildlevel.choose(
        m.level,
        m.race,
        home_map,
        bands,
        world.masters,
        zone_id=home_zone,
        orbs=getattr(world, "orbs", None),
        opens=opens,
        nodes=m.taxi_nodes,
        avoid=_level_avoid(loop, avoided_zones),
        roamers=_roamers(world, m),
        easier=_undergeared_for_escape(m, loop),
    )
    closed = refused_marks(m.name, recent, guildlevel.ACTION)
    if _no_walk_to(choice, closed):
        if int(m.level) >= guildlevel.LEVEL_CAP:
            choice = _capped_hub_choice(
                m, loop, world, bands, opens, home_zone, avoided_zones, recent
            )
        if choice is None or _no_walk_to(choice, closed):
            return None
    master = choice.master
    if master is None or guildlevel.there(home_map, home_x, home_y, master):
        return None
    if deadly_hub_note(m, master, choice, recent):
        return None
    spot = Spot(
        kind="creature",
        spawn=master.spawn,
        map_id=master.map_id,
        x=master.x,
        y=master.y,
        name=master.name or choice.place,
    )
    row = guildcorps.Row(
        "job",
        spot.command + _cap_word(cap),
        "",
        source_for(guildlevel.ACTION, m.name),
    )
    return row, choice.place or master.name


def _way_refused(r) -> bool:
    """Whether a level walk row was refused for its hub, before a step was
    taken: the lasting spawn refusals."""
    return (
        r.action == guildlevel.ACTION
        and r.status == "error"
        and r.reason in classquest.SPAWN_REFUSALS
        and r.reason not in classquest.SPAWN_SHORT_REFUSALS
    )


def _no_walk_to(choice, closed) -> bool:
    """Whether no walk goes to this hub: the choice is refused, needs an orb or
    a crossing, or its flight master is in `closed` (refused_marks)."""
    return bool(
        choice.refused
        or choice.orb is not None
        or choice.crosses
        or (choice.master is not None and int(choice.master.spawn) in closed)
    )


def _capped_hub_choice(
    m, loop, world, bands, opens, home_zone, avoided_zones, recent, flies=False
):
    """A capped member's side's fitting hubs on the map of its home, that
    ground first, outside the loop's zone and the avoided zones, not
    roamer-blocked and not one whose way has killed it (deadly_hub_note) or was
    refused (refused_marks), taxi node first; or None. An easier hub, with
    open quests when they are read, comes first, then any whose band fits the
    cap: the walk is a way out, not a quest errand. With `flies` a hub whose
    flight point it knows comes before every other of the same round.
    Both paths build the same walk row: this returns a Choice the existing tail
    below turns into a `walk-to-spawn` row, which reaches no other map."""
    team = guildlevel.side_of(m.race)
    home_map = getattr(m, "home_map", None)
    if home_map is None:
        return None
    ground = guildlevel.ground_of(team, home_map, home_zone)
    nodes = getattr(m, "taxi_nodes", None) or ()
    avoided = _level_avoid(loop, avoided_zones)
    roamers = _roamers(world, m)
    closed = refused_marks(m.name, recent, guildlevel.ACTION)
    for quests, easier in ((opens, True), (None, False)):
        fitting = guildlevel._fitting(
            team,
            guildlevel.LEVEL_CAP,
            home_map,
            home_zone,
            bands,
            world.masters,
            quests,
            nodes,
            easier=easier,
        )
        fitting = [
            f
            for f in fitting
            if f.master.map_id == int(home_map)
            and f.hub.zone_id not in avoided
            and not guildlevel.roamer_why(guildlevel.LEVEL_CAP, f.hub.zone_id, roamers)
        ]
        home = [f for f in fitting if guildlevel._ground(team, f.hub) == ground]
        ranked = home + [f for f in fitting if f not in home]
        if flies:
            ranked.sort(key=lambda f: f.hub.node not in nodes)
        for fit in ranked:
            choice = fit.choice()
            if _no_walk_to(choice, closed):
                continue
            if deadly_hub_note(m, choice.master, choice, recent):
                continue
            return choice
    return None


# THE WALK ON IS TRIED AGAIN ONCE THE HEARTH HAS LANDED (#1882, #2014). The walk
# row of death_loop_hearth is written in the same instant as the hearth row,
# and the hearth holds the member until it lands: read on the dev realm on
# 2026-11-08, of 39 level walks written within five minutes of a hearth row,
# 33 were refused "character is held by another verb" and 6 started. A refused
# walk starts no cooldown that matters (a passing refusal waits five minutes),
# but nothing asked again: the member stood at its home, out of the loop's zone,
# so the loop's rung returned None, no level step applied (nothing there is
# outgrown), and its own wandering took it back to the zone it had just left.
# Dustwallow Marsh that day: 87 deaths in the 8 hours after the 10:27 mark
# among members the loop reader listed. So a member that hearthed out of the
# loop lately, stands out of its zone, and has no walk on running, is walked to
# the hub of another zone now.
RESUME_MINUTES = 90
# The walk on is asked again at most this many times after a landed hearth
# while the module keeps answering that the member is held by another verb
# (#2014): a member whose hold never lifts is not walked at every pass for the
# whole of RESUME_MINUTES; the loop's other rungs take it from there.
RESUME_HELD_RETRIES = 3
# The rows of one ask count once. The bridge writes one overseer row per
# in-pass attempt of the onward walk (LOOP_HEARTH_WALK_RETRIES, 30 seconds
# between attempts), so a held ask can stand in `recent` as three rows a
# minute apart; read on the live realm on 2026-12-08, Krog's walk on after its
# 13:33 hearth stood as three held rows written within 72 seconds, all three
# counted, and the resume never asked again — the member stood walk-less at
# its home (its zone is not outgrown, so no other rung walks it on) until its
# own wandering took it back into the zone it had just escaped, where it died
# 19 more times before the next hearth. Two asks stand at least one guild
# jobs pass apart (900 seconds), so rows this close to the ask they retry are
# that ask.
RESUME_ASK_BURST_MINUTES = 5


def _held_since_hearth(m, hearths, recent) -> int:
    """How many level walks of `m` the module refused as held by another verb
    since its newest landed hearth (`hearths`, the applied hearth rows).

    The rows of one ask count once (RESUME_ASK_BURST_MINUTES): the in-pass
    attempts of a walk share the ask, so the retry bound stays a count of
    asks, not of the rows one ask wrote."""
    landed = min(int(r.age_minutes) for r in hearths)
    ages = sorted(
        (
            int(r.age_minutes)
            for r in recent or ()
            if r.name == m.name
            and r.action == guildlevel.ACTION
            and r.status == "error"
            and guildrun.HEARTH_HELD_WORDS in (r.refusal or r.reason or "")
            and int(r.age_minutes) <= landed
        ),
        reverse=True,
    )
    asks = 0
    ask_age = None
    for age in ages:
        if ask_age is None or ask_age - age > RESUME_ASK_BURST_MINUTES:
            asks += 1
            ask_age = age
    return asks


# A landed death-loop hearth can keep its verb hold for a short time. Retry its
# onward walk at most twice, with a bounded pause between asks.
LOOP_HEARTH_WALK_RETRIES = 2
LOOP_HEARTH_WALK_RETRY_SECONDS = 30
LOOP_HEARTH_WALK_HELD = "character is held by another verb"


# THE WORLDSERVER HOLDS A MEMBER LONG AFTER ITS DEATH (#3844), far past the retries
# above: of all walks asked in the twelve minutes after a death most were refused for
# it, and none later than this. The walk on is written seconds after the hearth, so it
# meets that hold, and nobody asked again.
HOLD_AFTER_DEATH_SECONDS = 960


def hold_after_death_left(ago) -> float:
    """Seconds until no hold of its last death, `ago` seconds back, is left."""
    return 0.0 if ago is None else max(0.0, HOLD_AFTER_DEATH_SECONDS - float(ago))


# A held member stands still, so one that has moved this far is held no more, or was
# refused with the same words for the ground under it: the walk is asked at once.
HOLD_MOVED_YARDS = 40.0


def refused_at(result):
    """(map, x, y) a walk was refused at, from its row's result, or None."""
    try:
        said = json.loads(result or "{}")
        return int(said["map"]), float(said["from"]["x"]), float(said["from"]["y"])
    except (KeyError, TypeError, ValueError):
        return None


def has_moved(was, now) -> bool:
    """Whether a member stands elsewhere than where its walk was refused. Either
    place unread is no."""
    if was is None or now is None:
        return False
    return was[0] != now[0] or math.dist(was[1:], now[1:]) > HOLD_MOVED_YARDS


def is_onward_walk(step, row) -> bool:
    """Whether row is the level walk on in a hearth step, a death loop's or the
    way out's."""
    return (
        getattr(step, "action", "") == "hearth"
        and str(getattr(row, "source", "")).startswith("guildjobs:level:")
        and str(getattr(row, "command", "")).startswith("walk-to-spawn ")
    )


def is_loop_hearth_walk(step, row) -> bool:
    """Whether row is the onward level walk in a death-loop hearth step."""
    return is_onward_walk(step, row) and LOOP_HEARTH_ERRAND in str(
        getattr(step, "said", "")
    )


def loop_hearth_walk_held(status, detail) -> bool:
    """Whether this walk was refused only because the hearth still holds it."""
    return str(status or "") == "error" and str(detail or "").startswith(
        LOOP_HEARTH_WALK_HELD
    )


def death_loop_resume(m, loop, recent, world, cap, *, avoided_zones=()):
    """The walk on to a hub of another zone, for a member that hearthed out of
    its death loop and was not walked on, or None.

    Only a member out of the loop's zone, online, alive and out of combat, in
    the open world, whose newest hearth row applied (it landed) within
    RESUME_MINUTES, with no level walk running or cooling (`_cooling` counts a
    passing refusal as five minutes, and one of the way to a hub is not
    counted, _way_refused). The walk is death_loop_onward's: from the
    home, never the loop's zone, written as a level walk."""
    if loop is None or world is None or _in_loop_zone(m, loop):
        return None
    if not (m.online and m.alive and not m.in_combat) or not _in_the_open(m):
        return None
    hearths = [
        r
        for r in recent or ()
        if r.name == m.name and r.action == "hearth" and r.status == "applied"
    ]
    if not hearths or min(int(r.age_minutes) for r in hearths) > RESUME_MINUTES:
        return None
    # A refusal of the way to one hub cost no step: the next hub is asked now.
    if _cooling(m, guildlevel.ACTION, [r for r in recent or () if not _way_refused(r)]):
        return None
    if _held_since_hearth(m, hearths, recent) >= RESUME_HELD_RETRIES:
        return None
    onward = death_loop_onward(m, loop, world, recent, cap, avoided_zones=avoided_zones)
    if onward is None:
        return None
    walk, place = onward
    said = (
        "%s hearthed out of %s and was not walked on, so it walks on to the "
        "flight master at %s" % (m.name, loop.place, place)
    )
    found = _WALK_SPAWN.search(walk.command)
    key = int(found.group(2)) if found else 0
    return guildcorps.Step(
        m.name, guildlevel.ACTION, key, said, rows=(walk,), goal=place
    )


# A HEARTH BOUND IN THE LOOP'S ZONE IS NO WAY OUT (#1882). inn_step binds a
# member's hearthstone at the inn of the zone it levels in, so the zone a member
# keeps dying in is often the zone its hearth is bound in. Measured on the dev
# realm on 2026-11-07: of 138 death-loop hearths, 52 were followed by three or
# more deaths in the same zone within three hours, and 10 of the 11 members
# bound at Brackenwall Village who hearthed out of a Dustwallow Marsh loop died
# there again; a member bound in another zone came back about one time in
# eight. Such a member skips the hearth and takes the level walk to a hub of
# another zone, the loop's second rung.
def home_in_loop_zone(m, loop, avoided_zones=()) -> bool:
    """The hearthstone is bound on death ground: the listed loop's zone, or
    any zone the member already leaves avoided. Either landing puts it back
    where it keeps dying, so the escape walks instead."""
    if loop is None and not _avoid_ids(avoided_zones):
        return False
    home = _home_zone(m)
    if home is None:
        return False
    if loop is not None and int(home) == int(loop.zone):
        return True
    return _zone_number(home) in _avoid_ids(avoided_zones)


def _on_start_map_knight(m) -> bool:
    """A death knight standing on the start map (Acherus and the ground below
    it), where the hearth and the level walk do not run: its way out is the
    class walk (classtrain, the module's gryphon click), which is asked again
    classtrain.KNIGHT_COOLDOWN_MINUTES after a ride, and after a refusal once it
    stands somewhere else or a day has passed."""
    return (
        int(m.class_id) == classquest.DEATH_KNIGHT
        and m.map_id == classquest.DEATH_KNIGHT_START_MAP
    )


def _death_loop_reason(
    m, loop, leveling, recent, campaign="", level_note="", *, avoided_zones=()
):
    """Why the death loop's escape issued no step for `m`, as one phrase.

    Every branch that can return nothing on the escape path is named, in
    the order a reader checks them: the member's own state first (in
    combat, offline, dead, out of the open world), then the holds that
    keep a roster or campaign member on the family route, then the
    hearth's own blocks (its cooldown, the hour's dead asks spent, a
    hearthstone bound in the loop's zone or where the member stands), then
    the level walk's cooldown, and last the hub choice itself: no
    reachable hub (#2152)."""
    if not m.online:
        return "not online"
    if not m.alive:
        return "dead"
    if _on_start_map_knight(m):
        return (
            "death knight on the start map: the class walk's gryphon click "
            "is its way out"
        )
    if not _in_the_open(m):
        return "not in the open world"
    if leveling is not None and m.name in leveling.roster:
        if campaign:
            return "campaign member"
        if not _on_death_ground(m, loop, avoided_zones):
            return "roster member"
    if "hub fits" in level_note or "cannot be read off" in level_note:
        return "no reachable hub"
    # The spent bound is named first: the newest dead answer also holds the
    # short retry, and "hearth cooling" would hide why the escape stands down.
    dead_asks = dead_hearth_asks(m.name, recent)
    if dead_asks >= DEAD_HEARTH_RETRIES:
        return "escape hearth met it dead %d time(s) this hour" % dead_asks
    if _cooling(m, "hearth", recent):
        return "hearth cooling"
    if home_in_loop_zone(m, loop):
        return "hearthstone bound in the loop zone" + (
            ", in combat" if m.in_combat else ""
        )
    if home_in_loop_zone(m, None, avoided_zones):
        return "hearthstone bound in a zone it keeps dying in" + (
            ", in combat" if m.in_combat else ""
        )
    if hearth_lands_where_it_stands(m):
        return "hearthstone bound where it stands"
    if hearth_leaves_raid(m):
        return "hearthstone bound off its raid's continent"
    if _cooling(m, guildlevel.ACTION, recent):
        return "level walk cooling"
    if m.in_combat:
        return "in combat"
    return "no reachable hub"


def _death_loop_no_escape_line(
    m, loop, leveling, recent, campaign="", level_note="", *, avoided_zones=()
):
    """The one line a pass logs when the escape issues nothing (#2152)."""
    return "%s gets no death-loop escape from %s: %s" % (
        m.name,
        _ground_place(m, loop),
        _death_loop_reason(
            m,
            loop,
            leveling,
            recent,
            campaign,
            level_note,
            avoided_zones=avoided_zones,
        ),
    )


def loop_mates(m, mates, looping=()) -> list:
    """The guildmates a death looper could group up with (#2277), best first.

    The mates read is the members the planning pass already holds: a
    guildjobs.Member carries guild, level, online, alive, map and position,
    so no new bridge read is needed. A mate counts when it is another member
    of the looper's guild, online, alive and out of combat, within
    classask.LEVEL_BAND levels of the looper (the band a class quest ask
    uses), and in reach in the same sense a class quest ask uses: on the
    looper's map, at a known position, within classask.HELPER_REACH_YARDS
    of the looper. A mate on another map, too far away, or at an unknown
    position is not in reach, however well it fits otherwise. A mate whose
    name is in `looping` (the pass's death-loop names) never counts: two
    members dying to the same content cannot be each other's way out. The
    band is two-sided on purpose: a mate a few levels below still helps,
    because the offer is a group-up (a second health bar, shared aggro and
    its damage), not a solo carry. Same zone
    first, then closest level, then name, so the offer the pass names is
    the mate most likely to reach the looper."""
    looping = {str(n) for n in looping or ()}
    out = []
    for mate in mates or ():
        if mate.name == m.name or mate.guild != m.guild:
            continue
        if mate.name in looping:
            continue
        if not (mate.online and mate.alive) or mate.in_combat:
            continue
        if abs(int(mate.level) - int(m.level)) > classask.LEVEL_BAND:
            continue
        # AI-REVIEW 2026-11-12 [gpt-6.1-sol/native correctness] R1 (PR #2296):
        # the reach check below is what keeps a helper on another map, beyond
        # reach, or at an unknown position (which the distance helper reads
        # as unbounded) from being named in reach; such a helper is rejected.
        if mate.map_id is None or m.map_id is None or int(mate.map_id) != int(m.map_id):
            continue
        if classask._distance(m, mate) > classask.HELPER_REACH_YARDS:
            continue
        out.append(mate)
    out.sort(
        key=lambda mate: (
            0 if mate.zone_id is not None and mate.zone_id == m.zone_id else 1,
            abs(int(mate.level) - int(m.level)),
            mate.name,
        )
    )
    return out


def _death_loop_help_line(m, loop, mates, looping=()) -> str:
    """The help offer beside the escape's logged reason (#2277): the group-up
    with the best mate in reach, or the one reason no mate is in reach."""
    place = _ground_place(m, loop)
    found = loop_mates(m, mates, looping)
    if not found:
        return "%s gets no death-loop help from %s: no guildmate in reach" % (
            m.name,
            place,
        )
    mate = found[0]
    return "%s is offered a group-up with %s for the way out of %s" % (
        m.name,
        mate.name,
        place,
    )


def death_risk_first(
    m,
    risk,
    leveling,
    recent,
    cap,
    campaign="",
    supply=None,
    kept=None,
    book=None,
    mates=(),
    looping=(),
    *,
    avoided_zones=(),
    bag=None,
):
    """(the member's step as _member_step returns it), or None: the
    prevention intervention for a member at risk of a death loop (#2591),
    ahead of every quest rung.

    The escape is the loop's own (death_loop_first, with the risk read in
    the loop's place: it carries the same zone, deaths, killer and reason):
    the hearth to town for its town errand (repair, sell, train), or the
    level walk out, and no quest of the risk zone while neither can start.
    The step's line names the intervention and its trigger, so the pass
    logs one line for it."""
    if risk is None or not _in_loop_zone(m, risk):
        return None
    found = death_loop_first(
        m,
        risk,
        leveling,
        recent,
        cap,
        campaign,
        supply,
        kept,
        book,
        mates=mates,
        looping=looping,
        avoided_zones=avoided_zones,
        bag=bag,
    )
    if found is None:
        return None
    step, doing, note, extra = found
    line = "death-loop prevention (%s): %s" % (risk.trigger, doing)
    if step is not None:
        return step, line, note, extra
    return None, line, _join(note, line), extra


def _goes_by_class_quest(m, note, recent) -> bool:
    """Whether the escape's boat was held back for the class quest (`note`,
    level_cross_step) and the class step may be asked now (class_yield)."""
    held = bool(m.class_ashore) and note == m.class_ashore
    return held and not class_yield(m, recent)


def _room_on_held_ground(m, bag, kept, recent, cap):
    """Bag room for a member held on death ground with no way out, or None: a
    bag it carries is put on, which asks no walk, else its bag loop.

    Held there it was offered food and the trip for its totems only. With full
    bags that trip has no slot to take them out into, so it kept dying without
    them while empty bags lay in its pack. A bag still to be bought is left to
    the ordinary rung, and a seat called to its raid is left alone."""
    if m.raid_called or _walk_in_flight(m.name, recent):
        return None
    step = bag.step if bag is not None else None
    if step is not None and not step.walk and step.rows[0].kind == "bot":
        worn = _bag_first(m, bag, recent, None)
        if worn is not None:
            return worn
    return seat_loop_first(m, kept, recent, cap)


def death_loop_first(
    m,
    loop,
    leveling,
    recent,
    cap,
    campaign="",
    supply=None,
    kept=None,
    book=None,
    mates=(),
    looping=(),
    *,
    avoided_zones=(),
    bag=None,
):
    """(the member's step as _member_step returns it), or None: the way out of
    the ground a member keeps dying in, ahead of every quest.

    On death ground (the listed loop's zone, or any zone already avoided,
    including after the listing has gone quiet): the escape first on every
    pass (#2152): the hearth to its town (death_loop_hearth), unless the
    hearthstone is bound on that ground (home_in_loop_zone, #1882), then the
    level walk to a hub of another zone (level_step), ahead of the food,
    quest, trade and gear rungs. While neither can start, no step at all
    from those rungs, so no quest or grind of that zone is planned for it,
    and the pass logs one line naming why the escape issued nothing
    (_death_loop_no_escape_line).
    A boat held back for the class quest (class_ashore, #4431) ends the rung
    with None: the class quest's next move leaves that ground too, so it goes.
    Off that ground, None: the pass plans as usual, and its level walk never
    chooses the loop's zone (level_step, with the loop as its avoid), so no
    rung sends the member back into that zone while the loop is listed,
    which is until its quiet window has passed (deathloop.loops). The loop
    clears by itself (deathloop.loops), and the planning with it.

    FOOD AFTER THE ESCAPE, ON DEATH GROUND; FOOD FIRST OFF IT (#2152, was
    food first everywhere, test_death_loop_food_first). A member short of
    food or drink with a vendor in reach (`supply`, the bridge's read) still
    buys some: on death ground only once the escape itself has issued nothing
    in that pass (the reason is logged on that step's note), and in town
    after the hearth before every other rung: a member with none never rests.

    A HELD FOOD WALK GIVES WAY (#1911). When the guild jobs walk wall
    (job_walk_held) would refuse the supply step, the rungs go on without it:
    on death ground the hearth comes next in the same pass, and off it the
    pass plans as usual."""
    on_ground = _on_death_ground(m, loop, avoided_zones)
    if loop is None and not on_ground:
        return None
    step, doing, _why = _supply_first(m, supply, recent, cap, kept, book)
    held = job_walk_held(m, step, recent, loop) if step is not None else ""
    food = (step, doing) if step is not None and not held else None
    if not on_ground:
        if food is not None:
            return food[0], food[1], "", ""
        # BAG ROOM BEFORE THE WALK ON. A seat with full bags loots nothing and
        # takes no upgrade, so it walks on to die in the next zone too: 90% of
        # the members dying 12 or more times a day on 2026-12-09 had no free
        # slot, and no seat among them banked anything in that day, because
        # this rung's walk on came first on every pass.
        step = seat_loop_first(m, kept, recent, cap)
        if step is not None:
            return step, step.said, held, ""
        # An owed class quest always comes before a level walk (#4431).
        if (
            book is not None
            and not m.raid_called
            and works_class_quest(m, book, recent)
        ):
            return None
        step = death_loop_resume(
            m, loop, recent, leveling, cap, avoided_zones=avoided_zones
        )
        if step is not None:
            return step, step.said, held, ""
        # A member that hearthed out within the resume window is mid-escape:
        # when the walk on issues nothing, this pass plans no other rung
        # for it (one could send it back into the loop's zone, #2152) and
        # logs the one reason line instead.
        hearthed = any(
            r.name == m.name
            and r.action == "hearth"
            and r.status == "applied"
            and int(r.age_minutes) <= RESUME_MINUTES
            for r in recent or ()
        )
        if hearthed:
            reason = _death_loop_reason(m, loop, leveling, recent, campaign)
            if reason in ("roster member", "campaign member"):
                line = _death_loop_no_escape_line(m, loop, leveling, recent, campaign)
                return None, line, line, ""
        return None
    step = death_loop_hearth(
        m, loop, recent, leveling, cap, avoided_zones=avoided_zones
    )
    if step is not None:
        return step, step.said, held, ""
    step, doing, note = level_step(
        m, leveling, recent, cap, loop, campaign, avoid_zones=avoided_zones
    )
    if step is None and _goes_by_class_quest(m, note, recent):
        return None
    # A same-map level walk never comes before an owed class quest (#4431);
    # boats keep their own class_ashore bound above.
    if (
        step is not None
        and not _rides_across(step)
        and book is not None
        and not m.raid_called
        and works_class_quest(m, book, recent)
    ):
        return None
    if home_in_loop_zone(m, loop, avoided_zones):
        where = loop.place if home_in_loop_zone(m, loop) else _home_place(m)
        note = _join(
            note,
            "%s does not hearth: its hearthstone is bound in %s, the zone it "
            "keeps dying in" % (m.name, where),
        )
    if step is not None:
        return step, doing, note, ""
    # NO WAY OUT, BUT ITS TOTEMS LIE IN ITS BANK (#3844): a shaman without them
    # casts nothing in any fight, so it dies here until it has them, and the walk
    # to a banker leads it to a town.
    # The trip needs a free slot, so room is made first (_room_on_held_ground). Only
    # a deposit waits for it: both go to the banker, and one visit rests the other.
    step = _room_on_held_ground(m, bag, kept, recent, cap)
    if step is None or step.action == SEAT_BANK_ACTION:
        step = tools_before_quest(m, recent, cap) or step
    if step is not None:
        return step, step.said, note, ""
    line = _death_loop_no_escape_line(
        m, loop, leveling, recent, campaign, note, avoided_zones=avoided_zones
    )
    if food is not None:
        return food[0], food[1], line, ""
    held = "%s plans no quest in %s: %s" % (
        m.name,
        _ground_place(m, loop),
        _escape_reason(m, loop),
    )
    help_line = _death_loop_help_line(m, loop, mates, looping)
    return None, held, _join(note, held, line, help_line), ""


def inn_step(m, world, recent, cap, loop=None, avoided_zones=()):
    """(step or None): a member that has reached a zone whose band fits its
    level, with its hearthstone bound somewhere it has outgrown, walks to that
    zone's innkeeper and sets its hearth there (guildlevel.bind_inn): the spawn
    walk ending within guildlevel.INN_NEAR_YARDS, then `kind='bind'` `here`.

    A HEARTH BOUND IN THE LOOP'S ZONE IS MOVED OUT OF IT (#2152). With `loop`
    (the member's deathloop.Loop), a member standing out of the loop's zone
    whose hearthstone is bound in it binds at the inn of the zone it stands
    in, at any level: the hearth skips such a home (death_loop_hearth), so
    leaving it bound there leaves the member's every later hearth, and the
    town errand that ends in one, a way back into the loop.

    SO IS A HEARTH IN ANY ZONE ITS DEATHS LEAVE AVOIDED (#4719). The zone that
    fits a member's level is often the zone that kills it, so the deaths come
    after the bind, and every escape then refuses to land it back there. Such
    a member binds at the next friendly hub it stands in, and never on other
    ground it keeps dying on.

    A ZONE SHUT TO IT COUNTS THE SAME, AND SO DOES ITS OWN INN'S (#3844,
    with_stone_shut), and such a member binds in its side's capital too, where
    no hub lies. A raid seat binds in no capital off its raid's continent, or
    the rule below would move the stone back.

    SO IS A RAID SEAT'S, ONTO ITS RAID'S CONTINENT (hearth_leaves_raid)."""
    if world is None or not (m.online and m.alive and not m.in_combat):
        return None
    avoided_zones = _avoid_ids(avoided_zones) | m.stone_shut
    if _on_death_ground(m, loop, avoided_zones):
        return None
    across = hearth_leaves_raid(m)
    leaves = across or home_in_loop_zone(m, loop, avoided_zones)
    if m.name in getattr(world, "roster", ()):
        return None
    if _cooling(m, guildlevel.INN_ACTION, recent):
        return None
    # THE HOME'S ZONE, NOT ITS AREA (#2006). Once a member binds at an inn the
    # row holds the inn's area id (Brackenwall Village 496), which no zone band
    # has, so every member bound at an inn read as bound where it had outgrown
    # and was walked back to rebind: 50 of 53 bind walks on 2026-11-07 named
    # the home "somewhere this page cannot place".
    home = guildlevel.home_zone_of(
        m.home_map,
        getattr(m, "home_x", None),
        getattr(m, "home_y", None),
        m.home_zone,
    )
    # THE CAP GUARD (#724, #3501). A member at the level cap does not level, so
    # the bind is for the walk that follows its level: it stays put, except
    # where its home is a levelling hub it has outgrown (the zone's quests top
    # out below its level, guildlevel.hub_home_outgrown), which it only hearths
    # back into, among elites of its own level (320 level 60 deaths in The
    # Hinterlands, #3501), or where its home is in its death loop's zone.
    if int(m.level) >= guildlevel.LEVEL_CAP and not leaves:
        sides = getattr(world, "bands", {}) or {}
        team = guildlevel.side_of(m.race)
        if not guildlevel.hub_home_outgrown(m.level, home, sides.get(team, {})):
            return None
    inn, hub = guildlevel.bind_inn(
        m.level,
        m.race,
        m.map_id,
        m.zone_id,
        m.x,
        m.y,
        m.home_map,
        home,
        world.bands,
        getattr(world, "inns", {}),
        leaves=leaves,
        cities=m.raid_map is None or _zone_number(m.map_id) == int(m.raid_map),
    )
    if inn is None:
        return None
    source = source_for(guildlevel.INN_ACTION, m.name)
    return guildcorps.Step(
        m.name,
        guildlevel.INN_ACTION,
        int(inn.spawn),
        guildlevel.bind_said(
            m.name, m.level, inn, hub, home, leaves=leaves, across=across
        ),
        rows=(guildcorps.Row("bind", "here", "", source),),
        walk=guildcorps.Row(
            "job",
            "walk-to-spawn creature:%d near:%d%s"
            % (int(inn.spawn), guildlevel.INN_NEAR_YARDS, _cap_word(cap)),
            "",
            source,
        ),
        goal=inn.name or "the innkeeper",
    )


def _inn_first(m, world, recent, cap, loop=None, avoided_zones=()):
    """The inn walk (inn_step) as a _member_step rung."""
    step = inn_step(m, world, recent, cap, loop, avoided_zones)
    if step is None:
        return None, "", ""
    return step, step.said, ""


def level_orb_step(m, choice, why, recent, cap):
    """(step or None, what it does, a note) for a Blood Elf whose level hub
    lies beyond the Orb of Translocation (guildlevel.Choice.orb): the walk to
    the orb's spawn (`walk-to-spawn gameobject:`, none when it stands beside
    it) and one kind='quest' `use-gameobject <entry>` row, the click a player
    makes. The orb's own spell carries it to the Undercity, and the level step
    walks it on from there on a later pass. While its last orb row is younger
    than guildlevel.ORB_COOLDOWN_MINUTES it is held with no row, saying where
    it goes, so no other job is written over the walk to the orb."""
    said = guildlevel.orb_said(m.name, m.level, why, choice)
    if _cooling(m, guildlevel.ORB_ACTION, recent):
        return None, said, ""
    orb = choice.orb
    spot = Spot(
        kind="gameobject",
        spawn=orb.spawn,
        map_id=orb.map_id,
        x=orb.x,
        y=orb.y,
        name=guildlevel.ORB_NAME,
        why=why,
    )
    walk = None
    if not _near(m, spot, classquest.USE_NEAR):
        walk = guildcorps.Row(
            "job",
            spot.command + _cap_word(cap),
            "",
            source_for(guildlevel.ORB_ACTION + "-walk", m.name),
        )
    step = guildcorps.Step(
        m.name,
        guildlevel.ACTION,
        int(orb.spawn),
        said,
        rows=(
            guildcorps.Row(
                "quest",
                "%s %d" % (classquest.USE_OBJECT, int(orb.entry)),
                "",
                source_for(guildlevel.ORB_ACTION, m.name),
            ),
        ),
        walk=walk,
        goal=spot.name,
    )
    return step, said, ""


def _hearthed_since(name, recent, minutes: int) -> bool:
    """Whether `name` landed a non-failed hearth row younger than `minutes`."""
    return any(
        r.name == name
        and r.action == "hearth"
        and r.status not in retrygate.FAILED
        and int(r.age_minutes) < int(minutes)
        for r in recent or ()
    )


def _crossing_died_row(
    name,
    recent,
    to_map=None,
    skip=frozenset(),
    action: str = guildlevel.CROSS_ACTION,
):
    """The newest crossing row of `action` for `name` when it ended in death on
    the way within CROSS_DEATH_HOLD_MINUTES and no hearth has landed since,
    else None (#3844)."""
    rows = [
        r
        for r in recent or ()
        if r.name == name and r.action == action and r.action not in skip
    ]
    if not rows:
        return None
    newest = min(rows, key=lambda r: (int(r.age_minutes), -int(r.row_id)))
    if (newest.refusal or newest.reason) != classquest.CROSS_DIED_REFUSAL:
        return None
    if int(newest.age_minutes) >= classquest.CROSS_DEATH_HOLD_MINUTES:
        return None
    if to_map is not None and int(newest.dest or 0) not in (0, int(to_map)):
        return None
    if _hearthed_since(name, recent, int(newest.age_minutes)):
        return None
    return newest


def level_cross_step(m, choice, why, recent):
    """(step or None, what it does, a note) for a member whose level hub lies
    across the water, from map 530 or from the other continent
    (guildlevel.Choice.cross_to): one `cross-to-map map:<id>` row, no walk
    (the module walks to the berth, rides the boat or zeppelin and walks off at
    the landing). A hub past the other side's ground on the member's own map
    (guildlevel.Choice.ride_to) is one `ride-to-stop` row instead, held and
    walled by its map the same way. While the member's last crossing
    is young (crossing_cooling) it is held with no row, saying where it goes,
    so no other job is written over the crossing; a crossing the module
    refused for good (class_walls) is named in the notes and not asked again
    until classquest.CROSS_WALL_MINUTES have passed.

    After a crossing that ended in the member's death on the way (#3844), its
    next step is its hearthstone alone when ready and bound outside the zone
    it stands in (so the next crossing starts from its inn); with no usable
    stone the crossing waits CROSS_DEATH_HOLD_MINUTES and returns no doing
    line so the member can do something where it stands.

    A member whose class quest has a move to make (class_ashore, #4431) rides
    no boat for its level: the note says so. Its hearthstone after a death on
    the way still comes first."""
    if choice.ride_to is not None:
        to_map = int(choice.ride_to[0])
        command = classquest.ride_command(*choice.ride_to)
        goal = choice.place
    else:
        to_map = int(choice.cross_to)
        command = classquest.cross_command(to_map)
        goal = classquest.CONTINENTS.get(to_map, "")
    wall = crossing_walls(m, recent).get(to_map)
    if wall:
        return None, "", guildlevel.walled_note(m.name, m.level, why, choice, wall)
    if _crossing_died_row(m.name, recent, to_map) is not None:
        home = _home_zone(m)
        outside = home is not None and (
            m.zone_id is None or int(home) != int(m.zone_id)
        )
        if (
            m.online
            and m.alive
            and not m.in_combat
            and outside
            and not _cooling(m, "hearth", recent)
        ):
            hearth = stone_step(
                m,
                "%s hearths home: its crossing to %s ended in death on the way"
                % (m.name, goal),
            )
            if hearth is not None:
                return hearth, hearth.said, ""
        return (
            None,
            "",
            m.class_ashore
            or "%s waits %d minutes before crossing to %s again: its last "
            "crossing died on the way and its hearthstone cannot move it"
            % (m.name, classquest.CROSS_DEATH_HOLD_MINUTES, goal),
        )
    if m.class_ashore:
        return None, "", m.class_ashore
    said = guildlevel.crossing_said(m.name, m.level, why, choice)
    if crossing_cooling(m.name, recent):
        return None, said, ""
    step = guildcorps.Step(
        m.name,
        guildlevel.ACTION,
        to_map,
        said,
        rows=(
            guildcorps.Row(
                "job",
                command,
                "",
                source_for(guildlevel.CROSS_ACTION, m.name),
            ),
        ),
        goal=goal,
    )
    return step, said, ""


# A WAY TO A HUB THAT KILLS IS NOT WALKED AGAIN FOR HOURS (2026-10-09). On the
# dev realm 54 of 207 level walks in a day ended "died on the way to the spawn",
# at least 30 of them nine Alliance members' walks to the flight master at
# Sentinel Hill in Westfall, one member dying on that way 6 times. The walk was
# asked again at every cooldown. It now keeps the class quest's death hold
# (deadly_ways): two deaths on the way to the same flight master inside
# classquest.DEATH_WINDOW_MINUTES hold that walk for
# classquest.DEATH_BACKOFF_MINUTES, named in the notes. The stalled class step's
# level walk (stalled_level_first) goes through level_step and keeps it too.
def deadly_hub_note(m, master, choice, recent) -> str:
    """The note for a member whose level walk to `master` has killed it
    (deadly_ways over guildlevel.ACTION rows), "" when it has not."""
    found = deadly_ways(m.name, recent, guildlevel.ACTION).get(int(master.spawn))
    if found is None:
        return ""
    deaths, newest = found
    return (
        "%s died %d times on the way to the flight master at %s: its way crosses "
        "ground above level %d that the walk cannot avoid, so no level walk there "
        "for %d more minute(s)"
        % (
            m.name,
            deaths,
            choice.place or master.name,
            int(m.level),
            classquest.DEATH_BACKOFF_MINUTES - newest,
        )
    )


# THE CLASS QUEST (classquest.py).
CLASSQUEST_STEPS_PER_GUILD = 6
# What the module says when a walk stops getting nearer its target.
STALLED_WALK_REASON = "stopped getting nearer the spawn"


def _class_spot(move) -> Spot:
    s = move.spot
    object_use = move.kind == classquest.USE and move.use.verb in (
        classquest.USE_OBJECT,
        classquest.USE_HERE,
        classquest.CAST_MAINHAND,
        classquest.FLY_EYE,
    )
    # Scripted ground is a creature spawn even for a use beside a focus
    # (classquest.SCRIPTED_FOCI), and its walk ends near it.
    creature = bool(getattr(s, "creature", False))
    near = int(getattr(s, "near", 0) or 0)
    # use-gameobject, fly-eye, talk and plain-focus use-item-here require standing
    # inside interaction reach (classquest.USE_NEAR); without `near:`,
    # walk-to-spawn stops at SPAWN_WALK_ARRIVE_YARDS (20 yards).
    if (
        not near
        and move.kind == classquest.USE
        and (
            move.use.beside
            or move.use.verb
            in (
                classquest.USE_OBJECT,
                classquest.USE_HERE,
                classquest.FLY_EYE,
                classquest.TALK,
            )
        )
    ):
        near = int(classquest.USE_NEAR)
    return Spot(
        kind=(
            "gameobject"
            if move.kind == classquest.ISLE_ORB
            or (move.kind in (classquest.TAKE, classquest.TURN_IN) and not creature)
            or (object_use and not creature)
            else "creature"
        ),
        spawn=int(s.guid),
        map_id=int(s.map_id),
        x=float(s.x),
        y=float(s.y),
        name=s.name,
        why=move.why,
        near=near,
    )


def progress_mark(m) -> tuple:
    """What a member's class quest progress looks like: the quests rewarded,
    the log with each status, the kills and items counted and the spells
    known. It changes when the member takes, works, hands in or learns."""
    return (
        len(m.quests_done),
        tuple(sorted((m.quest_log or {}).items())),
        tuple(sorted((m.quest_progress or {}).items())),
        len(m.known),
    )


def class_owed(m, book, recent=(), hunts=None, now=0.0, asks=()):
    """The classquest.Owed row of the class quest this member owes, or None.

    Read from the book, not from the plan line: a member in backoff after a far
    walk wall, in combat, dead, offline or waiting for a far walk slot owes its
    quest as much as one on its hunt. A member whose position is unread is read
    from an unknown map, which only makes its quest a map blocker (not
    permanent), never a permanent one. A quest that yields to levelling
    (class_asking) is not owed while it yields."""
    if book is None:
        return None
    probe = m
    if m.map_id is None or m.x is None or m.y is None:
        probe = replace(
            m,
            map_id=-1 if m.map_id is None else m.map_id,
            x=0.0 if m.x is None else m.x,
            y=0.0 if m.y is None else m.y,
        )
    probe = with_walls(probe, recent)
    avoid, off = class_avoid(m, book, recent, hunts, now)
    yielded = class_ask_held(m.name, asks) | outlevel_waits(m, book, hunts, now)
    return classquest.owed(book, probe, avoid, off, yielded)


def owed_members(
    members, book, recent, hunts, now, owing, hours=None, asks=()
) -> tuple:
    """(held, released): name -> classquest.Owed for every member with a class
    quest owed, split by the Owing clock. A member that has made no progress in
    `hours` (classquest.OWED_HOURS) is released: out of `held`, so the dungeon
    formations may pick it, while its ask and its named blocker stand."""
    hours = classquest.OWED_HOURS if hours is None else hours
    held, released = {}, {}
    for m in members:
        row = class_owed(m, book, recent, hunts, now, asks)
        if row is None:
            continue
        if owing.expired(m.name, progress_mark(m), now, hours):
            released[m.name] = row
        else:
            held[m.name] = row
    owing.forget_unowed([m.name for m in members], set(held) | set(released))
    return held, released


def owed_notes(held, released) -> list:
    """The plan's notes on the hold: each release with the blocker it keeps,
    each held member whose quest is blocked, so none waits in silence."""
    notes = [
        "%s has owed %s for %d hours with no progress and is released from the "
        "dungeon hold; the ask and the blocker stand%s"
        % (n, o.title, classquest.OWED_HOURS, _because(o))
        for n, o in sorted(released.items())
    ]
    notes += [
        "%s owes %s and is held out of the dungeons%s" % (n, o.title, _because(o))
        for n, o in sorted(held.items())
        if o.blocker
    ]
    return notes


def _because(owed) -> str:
    return ": %s (%s)" % (owed.said, owed.blocker) if owed.blocker else ""


def class_held(lines) -> set:
    """The names whose line says they are on a class quest, for the guild
    social pass, which does not ask them to a dungeon."""
    return {n for n, line in (lines or {}).items() if classquest.MARK in str(line)}


def _class_ready(m, book) -> bool:
    """Whether the member may be given a class quest move now: a book, online,
    out of combat and with a position read."""
    return _class_readable(m, book) and not m.in_combat


def _class_readable(m, book) -> bool:
    """Whether the member's class quests can be read now: a book, online and
    with a position read. A fight changes no quest, so it is no reason not to
    read one (class_asking)."""
    if book is None or not m.online:
        return False
    return not (m.map_id is None or m.x is None or m.y is None)


def _before_epoch(row) -> bool:
    """Whether the row was written at or before classquest.TRIED_EPOCH (an id of
    0, a row whose id was not read, is never before it)."""
    return 0 < int(row.row_id) <= classquest.TRIED_EPOCH


def failed_class_walks(name, recent) -> bool:
    """Whether the member's last FAILED_WALKS class quest rows, newest first,
    all ended in error or unchanged (the spawn cannot be reached). A hunt row is
    no walk: a hunt that found no creature yet, or killed and could not carry
    the loot, says nothing about the way to the spawn."""
    # A refusal the module calls retryable (a far walk wall, a dead character)
    # says nothing about the spawn, so it is no failed hunt.
    rows = sorted(
        (
            r
            for r in recent or ()
            if r.name == name
            and r.action == classquest.ACTION
            and not r.retryable
            and not r.entry
            and not _before_epoch(r)
        ),
        key=lambda r: r.age_minutes,
    )[: classquest.FAILED_WALKS]
    return len(rows) == classquest.FAILED_WALKS and all(
        r.status in TRAIN_FAILED for r in rows
    )


def resting_entries(name, recent, book) -> dict:
    """creature entry -> minutes left to wait for it to respawn, for each
    creature of few spawns (classquest.slow_respawns) whose newest hunt row of
    this member was refused for want of a living creature in reach
    (classquest.NO_LIVING_REASON). A later hunt row of the entry that did
    anything else ends the wait."""
    if book is None:
        return {}
    waits = classquest.slow_respawns(book)
    newest: dict = {}
    for r in recent or ():
        if r.name != name or r.action != classquest.ACTION or r.entry not in waits:
            continue
        if r.entry not in newest or int(r.age_minutes) < int(
            newest[r.entry].age_minutes
        ):
            newest[r.entry] = r
    return {
        e: waits[e] - int(r.age_minutes)
        for e, r in newest.items()
        if (r.refusal or r.reason) == classquest.NO_LIVING_REASON
        and int(r.age_minutes) < waits[e]
    }


def class_walk_backoff(name, recent) -> int:
    """Minutes the member is left alone after the realm refused its newest
    class quest walk for a far walk wall (classquest.BACKOFF_MINUTES), 0 when
    the newest class row was anything else, or the wall has had its time."""
    rows = sorted(
        (
            r
            for r in recent or ()
            if r.name == name
            and r.action in (classquest.ACTION, classquest.CROSS_ACTION)
        ),
        key=lambda r: int(r.age_minutes),
    )
    if not rows:
        return 0
    newest = rows[0]
    wait = classquest.BACKOFF_MINUTES.get(newest.refusal or newest.reason, 0)
    return max(0, wait - int(newest.age_minutes))


# EVERY GUILD JOBS WALK WAITS OUT THE REALM'S FAR WALK WALLS (#1295). The class
# quest walk waits them out (class_walk_backoff), but the other walks (the
# `walk-to-spawn` job rows of the farm, door and level steps, and the step walks
# to a vendor, a trainer, a mailbox or an inn) read only their own cooldown: a
# held level walk was asked again after five minutes and a walk of another kind
# at once. In the 24 hours to 2026-11-04 05Z, 866 of 888 walk refusals came
# from these walks, 723 of them "character is held by another verb". The hold
# is on the character, so any walk waits it out; the realm's ceiling and the
# bot's hourly budget count far walks only, so only a far walk waits them out.
JOB_WALK_WALLS = (
    classquest.REALM_FULL_REASON,
    classquest.BOT_BUDGET_REASON,
    classquest.HELD_REASON,
)
# A LOOPER'S HOLD IS TIMED FROM ITS DEATH, NOT FROM THE REFUSAL (#3844). The
# hold a member is under after a revival ends about this long after the death
# that led to it. The walk out of a death loop is asked while the member lies in
# that hold, and HELD_BACKOFF_MINUTES counted from the refusal ran on for up to
# that long after the member was free: it wandered back into the loop's ground
# and died there before it was asked again.
REVIVAL_HOLD_MINUTES = 13
_WALK_PREFIX = "walk-to-"
_WALK_CAP = re.compile(r"\bmax:(\d+)\b")
_WALK_SPAWN = re.compile(r"walk-to-spawn (creature|gameobject):(\d+)\b")


def _is_walk_row(r) -> bool:
    """Whether a Recent row was a walk: the step's walk (its source ends
    "-walk") or a `walk-to-*` command of any action."""
    return bool(r.walk) or str(r.command or "").startswith(_WALK_PREFIX)


def _revival_hold_left(refused_age, loop) -> int | None:
    """Minutes left of the revival hold that refused a looper's walk, or None
    when the refusal was not made in one: no loop, or its newest death is
    younger than the refusal or was over REVIVAL_HOLD_MINUTES old at it. A hold
    that outlasts the time is some other hold and keeps the plain wait."""
    if loop is None:
        return None
    died = int(loop.last_age) // 60
    if not 0 <= died - refused_age < REVIVAL_HOLD_MINUTES:
        return None
    return max(0, REVIVAL_HOLD_MINUTES - died)


def job_walk_backoff(name, recent, loop=None) -> tuple:
    """(the wall's words, minutes still to wait) when this member's newest
    guild jobs walk row, of any action, was refused for a far walk wall
    (JOB_WALK_WALLS) younger than its classquest.BACKOFF_MINUTES; ("", 0)
    otherwise. A walk row of the same minute that was not refused for a wall
    lifts it. A member in a death loop (`loop`) whose walk was refused in the
    hold after a revival waits only for the end of that hold."""
    walks = [r for r in recent or () if r.name == name and _is_walk_row(r)]
    if not walks:
        return "", 0
    age = min(int(r.age_minutes) for r in walks)
    newest = [r for r in walks if int(r.age_minutes) == age]
    words = {(r.refusal or r.reason) for r in newest}
    if len(words) != 1 or not words <= set(JOB_WALK_WALLS):
        return "", 0
    (wall,) = words
    wait = classquest.BACKOFF_MINUTES[wall] - age
    if wall == classquest.HELD_REASON:
        left = _revival_hold_left(age, loop)
        wait = wait if left is None else min(wait, left)
    return (wall, wait) if wait > 0 else ("", 0)


def _step_walks(step) -> tuple:
    """The walk commands a step writes: its walk and any `walk-to-*` row."""
    walk = getattr(step, "walk", None)
    out = [walk.command] if walk is not None else []
    out += [
        r.command
        for r in getattr(step, "rows", ()) or ()
        if str(r.command or "").startswith(_WALK_PREFIX)
    ]
    return tuple(out)


def _far_walk_command(command) -> bool:
    """Whether a walk command asks past the near cap (guildroute's
    TRAINER_WALK_YARDS), the walks the realm counts as far."""
    found = _WALK_CAP.search(str(command or ""))
    return bool(found) and int(found.group(1)) > guildroute.TRAINER_WALK_YARDS


def _walk_spawn_key(command, spawn=0):
    """(kind, spawn id) a `walk-to-spawn` command names, else None; a row read
    with only its creature spawn id gives ("creature", spawn)."""
    found = _WALK_SPAWN.match(str(command or ""))
    if found:
        return found.group(1), int(found.group(2))
    return ("creature", int(spawn)) if spawn else None


def job_refused_spawns(name, recent) -> dict:
    """(kind, spawn id) -> minutes still left for each spawn a guild jobs walk
    of this member, of any action but the class quest's (class_avoid leaves
    those packs itself), was refused with a lasting spawn refusal
    (classquest.SPAWN_REFUSALS that are not SPAWN_SHORT_REFUSALS, among them
    the road far above the walker's level) inside SPAWN_REFUSED_MINUTES."""
    lasting = classquest.SPAWN_REFUSALS - classquest.SPAWN_SHORT_REFUSALS
    out: dict = {}
    for r in recent or ():
        if (
            r.name != name
            or r.action == classquest.ACTION
            or not _is_walk_row(r)
            or (r.refusal or r.reason) not in lasting
            or _before_epoch(r)
        ):
            continue
        key = _walk_spawn_key(r.command, r.spawn)
        left = classquest.SPAWN_REFUSED_MINUTES - int(r.age_minutes)
        if key is not None and left > 0:
            out[key] = (max(left, out.get(key, (0, ""))[0]), r.refusal or r.reason)
    return out


def retry_held(m, step, recent) -> str:
    """The shared retry gate's line for a step the bridge will not write now,
    "" when it may start.

    THE GATE IS READ BEFORE A STEP TAKES ITS ALLOWANCE (#4431). The bridge asks
    retrygate.hold before it writes a step's first row (_run_job_step), and a
    step it holds writes nothing. The plan counted that step against its
    per-guild allowance all the same. Read on the dev realm on 2026-12-21:
    Cave's crossings refused five times at the realm crossing cap went first
    every pass (_cross_order_key), were given up for three hours by the gate,
    and took four of the six class quest steps a pass for hours, while Bluk,
    Gorrk, Thog and eight more were refused "waits: 6 guild job steps per
    guild per pass" and stood still. The same read here, from this pass's
    recent rows of the step's first source (newest retrygate.ROWS_READ, as
    bridge._retry_rows reads them), refuses the step before it is counted.

    Read for a class quest step only. The gate keys on the source and the
    step's first command (retry_targeted, #4431): a class hunt the planner
    moved to another pack after the module refused the old pack for the
    pack's own sake (refused_marks) is a new job and is not held, while a
    pack asked again waits out its own run, and a refusal about the member
    holds every pack. The rows are the source's newest retrygate.ROWS_READ
    merged with the command's own, as the bridge reads them. A source with
    nothing targeted (a crossing) is read only when the step asks again what
    the newest row asked, as before. Other planners' steps (their own short
    clocks, profession_pace) are not read here; a raid seat's bag loop asks
    the gate itself, rung by rung (seat_loop_first)."""
    if getattr(step, "action", "") != classquest.ACTION:
        return ""
    return _gate_line(m, step, recent)


def _gate_line(m, step, recent) -> str:
    """The retry gate's line for the step's first source, whoever planned it
    (retry_held), "" when the gate lets it go."""
    source, command = retrygate.first_source(step), retrygate.first_command(step)
    rows = still_there(_gate_rows(m.name, source, command, recent), _place_of(m))
    if not rows or (not retry_targeted(source) and rows[0]["command"] != command):
        return ""
    hold = retry_hold(source, command, rows)
    return hold.line(m.name, source) if hold is not None else ""


def bridge_hold(m, step, recent):
    """The hold the bridge will find on this step at its start, or None: its
    own rule (retry_hold) on the same rows, read from this pass's recent
    ones."""
    source, command = retrygate.first_source(step), retrygate.first_command(step)
    rows = still_there(_gate_rows(m.name, source, command, recent), _place_of(m))
    return retry_hold(source, command, rows)


def _gate_rows(name, source, command, recent) -> list:
    """The rows bridge._retry_held reads for a step, taken from the recent
    ones: the source's newest retrygate.ROWS_READ and, for a source with
    refusals about its target (retry_targeted), the command's own newest."""
    action = action_of(source)
    if not action or source != source_for(action, name):
        return []
    walk = action.endswith("-walk")
    kind = action.replace("-walk", "")
    mine = sorted(
        (
            r
            for r in recent or ()
            if r.name == name and r.action == kind and r.walk == walk
        ),
        key=lambda r: (int(r.age_minutes), -int(r.row_id)),
    )
    rows = mine[: retrygate.ROWS_READ]
    if command and retry_targeted(source):
        own = [r for r in mine if r.command == command][: retrygate.ROWS_READ]
        rows += [r for r in own if not any(r is h for h in rows)]
    return [_gate_row(r) for r in rows]


def _gate_row(r) -> dict:
    """A recent row as retrygate.tried reads a command log row."""
    return {
        "command": r.command,
        "status": r.status,
        "result": r.result,
        "age": r.age_minutes,
    }


_FAILED_ROAD_MINUTES = classquest.DEATH_BACKOFF_MINUTES
_FAILED_ROAD_REASONS = frozenset(
    {classquest.DEATH_REASON, STALLED_WALK_REASON, "did not reach the spawn in time"}
)


def _failed_road_note(m, step, walks, recent) -> str:
    """The plan note for a road that rests (_failed_road), "" when none does."""
    road = _failed_road(m, walks, recent)
    if road is None:
        return ""
    left, why = road
    return "%s leaves %s for %d more minute%s after a walk from nearby: %s" % (
        m.name,
        step.goal or "the spawn",
        left,
        "" if left == 1 else "s",
        why,
    )


def _failed_road(m, walks, recent) -> tuple | None:
    """(minutes left, reason): back off a long spawn walk from the same approach
    after a real failure; None when none of `walks` rests.

    An arrival clears the evidence for that spawn. Nearby work, a different
    starting area, and transient refusals do not inherit a failed road's wait.
    """
    targets = {_walk_spawn_key(c) for c in walks if _far_walk_command(c)} - {None}
    if not targets or m.map_id is None or None in (m.x, m.y, m.z):
        return None
    at = (m.x, m.y, m.z)
    near = guildroute.TRAINER_WALK_YARDS
    history = (
        (r, _walk_spawn_key(r.command)) for r in recent or () if r.name == m.name
    )
    matching = [(r, key) for r, key in history if key in targets]
    for r, key in sorted(matching, key=lambda pair: pair[0].row_id, reverse=True):
        if key not in targets:
            continue
        if r.status == "applied":
            targets.remove(key)
            continue
        if (
            r.reason not in _FAILED_ROAD_REASONS
            or r.walk_route is None
            or r.end_age is None
            or not 0 <= r.end_age < _FAILED_ROAD_MINUTES
        ):
            continue
        map_id, origin, goal = r.walk_route
        if map_id == m.map_id and math.dist(at, origin) <= near < math.dist(at, goal):
            return _FAILED_ROAD_MINUTES - r.end_age, r.reason
    return None


def job_walk_held(m, step, recent, loop=None) -> str:
    """The plan note for a member whose step must wait, "" when it may start:
    the shared retry gate holds it (retry_held), its newest walk was refused
    for a far walk wall (job_walk_backoff; the ceiling and the budget hold
    only a far walk), the same long road recently failed, or a non-class
    walk goes to a spawn recently refused for good (job_refused_spawns).
    `loop` is the member's death loop, None when it is in none."""
    held = retry_held(m, step, recent)
    if held:
        return held
    walks = _step_walks(step)
    if not walks:
        return ""
    wall, wait = job_walk_backoff(m.name, recent, loop)
    if wall and (wall == classquest.HELD_REASON or any(map(_far_walk_command, walks))):
        return "%s waits %d more minute%s to walk: %s" % (
            m.name,
            wait,
            "" if wait == 1 else "s",
            wall,
        )
    road = _failed_road_note(m, step, walks, recent)
    if road or getattr(step, "action", "") == classquest.ACTION:
        return road
    refused = job_refused_spawns(m.name, recent)
    for command in walks:
        key = _walk_spawn_key(command)
        if key in refused:
            left, why = refused[key]
            return "%s leaves %s for %d more minute%s: %s" % (
                m.name,
                getattr(step, "goal", "") or "the spawn %s:%d" % key,
                left,
                "" if left == 1 else "s",
                why,
            )
    return ""


def class_priority(m) -> int:
    """0 for a member whose class quest reward the party most needs and the
    realm's few far walk slots should go to first: a tank-spec warrior (the
    reward of the level-10 quest is Defensive Stance, Taunt and Sunder Armor,
    and a warrior without them cannot hold a dungeon) and a healer of any
    class (the heal ranks); 1 for everyone else."""
    cls = int(m.class_id)
    # A death knight still in its starting zone is stranded there, with its
    # guild's hand-me-down gear on it, until its chain is done (2026-10-08).
    if cls == classquest.DEATH_KNIGHT and m.map_id == classquest.DEATH_KNIGHT_START_MAP:
        return 0
    if cls == classquest.WARRIOR and raidroles.fits_seat(
        cls, m.tree, raidroles.SEAT_TANK
    ):
        return 0
    return 0 if raidroles.fits_seat(cls, m.tree, raidroles.SEAT_HEALER) else 1


def _cross_order_state(recent):
    """Per-member crossing outcome state from `recent`:
    name -> (cap_refused, streak, newest_age_minutes)."""
    by_name: dict[str, list] = {}
    for row in recent or ():
        if row.action not in CROSS_ACTIONS:
            continue
        by_name.setdefault(row.name, []).append(row)
    state = {}
    for name, rows in by_name.items():
        rows.sort(key=lambda r: max(0, int(r.age_minutes)))
        newest = rows[0]
        cap_refused = classquest.is_cross_cap_refusal(newest.refusal)
        streak = 0
        if cap_refused:
            for r in rows:
                if classquest.is_cross_cap_refusal(r.refusal):
                    streak += 1
                else:
                    break
        state[name] = (cap_refused, streak, max(0, int(newest.age_minutes)))
    return state


def _cross_order_key(name, cross_state):
    """Order cap-refused seats first (highest streak, oldest refusal), then
    never-crossed seats, then seats that crossed (oldest crossing first)."""
    if name not in cross_state:
        return (1, 0, 0)
    cap_refused, streak, newest_age = cross_state[name]
    if cap_refused:
        return (0, -streak, -newest_age)
    return (1, 1, -newest_age)


def _class_ordered(members, classes, recent=(), class_eligible=None):
    """Order class-eligible and crossing-refused seats fairly, preserving role/guild/name ties.

    Seats refused at the realm crossing cap go ahead of unrefused and recently
    crossed seats so cap-refused seats are not starved. Within class-eligible
    seats, unoffered or least recently offered class steps go first, with
    class_priority and level settling ties.
    """
    ordered = _ordered_members(members, recent)
    cross_state = _cross_order_state(recent)
    if classes is None:
        if not cross_state:
            return ordered
        return sorted(ordered, key=lambda m: _cross_order_key(m.name, cross_state))
    last_offer = _last_class_offer_ages(recent)
    eligible = (
        [m for m in ordered if m.name in class_eligible]
        if class_eligible is not None
        else ordered
    )
    fair = iter(
        sorted(
            eligible,
            key=lambda m: (
                _cross_order_key(m.name, cross_state),
                _class_offer_order(m.name, last_offer),
                class_priority(m),
                -int(m.level or 0),
            ),
        )
    )
    if class_eligible is None:
        return list(fair)
    other = (
        [m for m in ordered if m.name not in class_eligible]
        if not cross_state
        else sorted(
            [m for m in ordered if m.name not in class_eligible],
            key=lambda m: _cross_order_key(m.name, cross_state),
        )
    )
    other_iter = iter(other)
    return [
        next(fair) if m.name in class_eligible else next(other_iter) for m in ordered
    ]


def _last_class_offer_ages(recent):
    """The newest class action age per member from the bounded recent read."""
    last_offer = {}
    for row in recent or ():
        if row.action not in (classquest.ACTION, classquest.CROSS_ACTION):
            continue
        age = max(0, int(row.age_minutes))
        last_offer[row.name] = min(age, last_offer.get(row.name, age))
    return last_offer


def _class_offer_order(name, last_offer):
    """Never offered seats first, then the seat whose last offer is oldest."""
    if name not in last_offer:
        return (0, 0)
    return (1, -last_offer[name])


def _far_class_walk(m, spot, cap) -> bool:
    """Whether a walk from the member to the spot is a far walk, one the
    module counts against the realm: past the near cap, or on another map."""
    if float(cap) <= guildroute.TRAINER_WALK_YARDS:
        return False
    if m.map_id is None or m.x is None or m.y is None:
        return True
    if int(m.map_id) != int(spot.map_id):
        return True
    return _yards(m.x, m.y, spot.x, spot.y) > guildroute.TRAINER_WALK_YARDS


def _permanent_spawn_refusal(r) -> bool:
    """Whether a spawn walk refusal is held by retrygate for PERMANENT_MINUTES."""
    if r.result:
        return retrygate.permanent(retrygate.tried(_gate_row(r)))
    return bool(r.refusal) and not r.retryable


def _refused_spawn_marks(name, recent, action=classquest.ACTION) -> tuple[dict, set]:
    """(marks, permanent): spawn id -> minutes since the newest evidence that
    the spawn is out of reach of this member, plus the subset of class-quest
    spawns refused for good (held for retrygate.PERMANENT_MINUTES instead of
    classquest.SPAWN_REFUSED_MINUTES; other actions keep SPAWN_REFUSED_MINUTES)."""
    marks = {}
    permanent = set()
    for r in recent or ():
        if (
            r.name != name
            or r.action != action
            or not r.spawn
            or r.reason not in classquest.SPAWN_REFUSALS
            or _before_epoch(r)
        ):
            continue
        age = int(r.age_minutes)
        short = r.reason in classquest.SPAWN_SHORT_REFUSALS
        perm = action == classquest.ACTION and not short and _permanent_spawn_refusal(r)
        if short:
            hold = classquest.SPAWN_SHORT_MINUTES
        elif perm:
            hold = retrygate.PERMANENT_MINUTES
        else:
            hold = classquest.SPAWN_REFUSED_MINUTES
        if age < hold:
            marks[r.spawn] = min(age, marks.get(r.spawn, age))
            if perm:
                permanent.add(r.spawn)
    # A spawn the member has died on the way to more than once is left long.
    for spawn, (_deaths, newest) in deadly_ways(name, recent, action).items():
        marks[spawn] = min(newest, marks.get(spawn, newest))
    return marks, permanent


def refused_marks(name, recent, action=classquest.ACTION) -> dict:
    """spawn id -> minutes since the newest evidence that the spawn is out of
    reach of this member: a walk to it that the module refused or that ended
    short (classquest.SPAWN_REFUSALS), still inside its hold (a stall or a death
    SPAWN_SHORT_MINUTES, a class-quest refusal for good
    retrygate.PERMANENT_MINUTES, the rest SPAWN_REFUSED_MINUTES) and written
    after classquest.TRIED_EPOCH. Only the walk rows of `action` count, as in
    deadly_ways."""
    return _refused_spawn_marks(name, recent, action)[0]


def deadly_ways(name, recent, action=classquest.ACTION) -> dict:
    """spawn id -> (deaths, minutes since the newest) for each spawn this
    member died on the way to (classquest.DEATH_REASON) at least
    classquest.DEATHS_BEFORE_LONG_HOLD times inside DEATH_WINDOW_MINUTES, the
    newest inside DEATH_BACKOFF_MINUTES: a way that kills, held for hours. Only
    the walk rows of `action` (a class quest's, or guildlevel.ACTION for the
    level walk) written after classquest.TRIED_EPOCH count."""
    deaths: dict = {}
    for r in recent or ():
        if (
            r.name != name
            or r.action != action
            or not r.spawn
            or r.reason != classquest.DEATH_REASON
            or _before_epoch(r)
            or int(r.age_minutes) >= classquest.DEATH_WINDOW_MINUTES
        ):
            continue
        deaths.setdefault(r.spawn, []).append(int(r.age_minutes))
    return {
        spawn: (len(ages), min(ages))
        for spawn, ages in deaths.items()
        if len(ages) >= classquest.DEATHS_BEFORE_LONG_HOLD
        and min(ages) < classquest.DEATH_BACKOFF_MINUTES
    }


def refused_spawns(name, recent) -> frozenset:
    """The spawn ids the module refused this member, or a walk to which ended
    short of it (refused_marks)."""
    return frozenset(refused_marks(name, recent))


def reached_hunt_entries(name, recent, minutes) -> dict:
    """creature entry -> minutes since the member's newest hunt of it that made
    a kill, within `minutes`: a pack that gave kills is reachable."""
    out = {}
    for r in recent or ():
        if r.name == name and r.entry and r.kills > 0 and int(r.age_minutes) < minutes:
            out[r.entry] = min(int(r.age_minutes), out.get(r.entry, 10**6))
    return out


def _quest_loot_row(name, quest, entry, recent) -> int:
    """ID of the newest recent class hunt that looted an objective drop."""
    wanted = {item for item, creature in quest.drops if creature == entry}
    if not wanted:
        return 0

    newest = 0
    for row in recent or ():
        if (
            row.name != name
            or row.action != classquest.ACTION
            or row.entry != entry
            or row.status not in ("applied", "unchanged")
            or row.row_id <= newest
            or row.age_minutes >= classquest.HUNT_STALL_MINUTES
            or _before_epoch(row)
        ):
            continue
        # The read keeps only the head of result; read a complete loot array
        # even when the rest was cut. loot_count includes all loot (#2188).
        found = re.search(r'"loot_items":\[((?:\d+,)*\d+)\]', row.result)
        if found and any(int(item) in wanted for item in found[1].split(",")):
            newest = row.row_id
    return newest


def class_avoid(m, book, recent, hunts=None, now=0.0) -> tuple:
    """(avoid, held_off) for classquest.moves: the packs the member's hunt
    tried without progress (the hunt clock) and the packs of the spawns the
    module refused it (refused_marks), so a refused hunt goes to the next
    nearest pack at once, not after two failed walks and a half hour.

    A spawn of a creature the member hunted and killed since the mark is not
    left. When every pack is left, the oldest non-permanent pack is asked again
    once its mark is classquest.SPAWN_RETRY_MINUTES old; a spawn refused for
    good stays avoided for retrygate.PERMANENT_MINUTES."""
    avoid, off = hunts.state(m.name, now) if hunts else ({}, frozenset())
    marks, permanent = _refused_spawn_marks(m.name, recent)
    if marks and book is not None:
        killed = reached_hunt_entries(
            m.name,
            recent,
            max(classquest.SPAWN_REFUSED_MINUTES, retrygate.PERMANENT_MINUTES),
        )
        entries = classquest.spawn_entries(book)
        marks = {
            g: age
            for g, age in marks.items()
            if not (entries.get(g) in killed and killed[entries[g]] <= age)
        }
        # A druid outside Moonglade who may cast Teleport: Moonglade (18960) now
        # does not walk the overland road from Silithus or Felwood, so a prior
        # road refusal must not keep it from Moonglade spawns (#4431). While the
        # teleport is cooling, keep the marks so the planner does not fall back
        # to the refused overland road.
        if (
            marks
            and _in_the_open(m)
            and classquest.MOONGLADE_SPELL in (m.known or ())
            and not classquest.in_moonglade(m.map_id, m.x, m.y)
            and not _cooling(m, classquest.MOONGLADE_ACTION, recent)
        ):
            mg = classquest.moonglade_spawns(book)
            marks = {g: age for g, age in marks.items() if g not in mg}
    marked = classquest.marked_places(book, marks) if marks and book else {}
    rollable = (
        classquest.marked_places(
            book, {g: age for g, age in marks.items() if g not in permanent}
        )
        if marks and book
        else {}
    )
    merged = dict(avoid)
    _leave_resting(m, book, resting_entries(m.name, recent, book), merged)
    if not marked:
        return merged, off
    for quest, spots in marked.items():
        places = tuple(p[:3] for p in spots)
        left = tuple(dict.fromkeys(tuple(merged.get(quest, ())) + places))
        if quest in book.quests:
            left = classquest.roll_oldest(
                m, book.quests[quest], left, rollable.get(quest, ())
            )
        merged[quest] = left
    return merged, off


def permanent_refused_quests(m, book, recent) -> frozenset:
    """Quest ids whose every remaining objective spawn on `m`'s current map has
    a permanent spawn refusal (e.g. crossing the other side's ground), so
    `classquest._held_here` does not block a later cross-continent quest."""
    if book is None or not recent:
        return frozenset()
    marks, permanent = _refused_spawn_marks(m.name, recent)
    if not marks or not permanent:
        return frozenset()
    killed = reached_hunt_entries(
        m.name,
        recent,
        max(classquest.SPAWN_REFUSED_MINUTES, retrygate.PERMANENT_MINUTES),
    )
    entries = classquest.spawn_entries(book)
    perm_marks = {
        g: age
        for g, age in marks.items()
        if g in permanent
        and not (entries.get(g) in killed and killed[entries[g]] <= age)
    }
    if not perm_marks:
        return frozenset()
    perm_marked = classquest.marked_places(book, perm_marks)
    return frozenset(
        quest
        for quest, spots in perm_marked.items()
        if quest in book.quests
        and classquest.all_tried(m, book.quests[quest], tuple(p[:3] for p in spots))
    )


def _leave_resting(m, book, resting, merged) -> None:
    """Add to `merged` (quest -> places) the spawns of a creature still
    respawning, for a quest with another dropper to go to at once; a quest
    whose only droppers are resting keeps them, and the member waits."""
    if not resting:
        return
    for quest in book.quests.values() if book is not None else ():
        places = tuple(
            (int(s.map_id), float(s.x), float(s.y))
            for s in classquest.remaining(quest, m).fields
            if s.entry in resting
        )
        if not places:
            continue
        left = tuple(dict.fromkeys(tuple(merged.get(quest.id, ())) + places))
        if not classquest.all_tried(m, quest, left):
            merged[quest.id] = left


def class_helps(m, book, hunts=None, now=0.0, recent=(), asks=()) -> list:
    """The class quests this member cannot do alone and no other class move
    stands ahead of, as classquest.Help rows for classask: a group quest, or a
    hunt given up after it stalled. Nothing for a member with a class move,
    and nothing for a quest that yields to levelling (class_asking)."""
    return class_asking(m, book, hunts, now, recent, asks)[0]


def class_asking(m, book, hunts=None, now=0.0, recent=(), asks=()) -> tuple:
    """(helps, yields) for one member: the classquest.Help rows class_helps
    returns, and one (key, line) per helpable quest that is not asked for
    because it yields to levelling, `key` changing only when the reason does.

    A QUEST NO PARTY CAN HELP WITH IS NOT ASKED FOR (2026-10-12). A level 29
    warlock asked guild chat 140 times in five days for help with a use that
    changed nothing (USE_STALLED); twelve guildmates said yes 51 times and no
    party ever formed, since a party has no spawn to walk to for a use
    (classquest.objective_spot). Realm-wide 1,721 such asks ran nowhere. A
    helpable move with no spot (classquest.no_party_spot) is not asked for:
    the member levels until its hunt's hold-off ends, then tries alone again.
    A quest asked for CLASS_ASK_STREAK_MAX times in a row that did not get it
    done (no party, or a party that went and failed) is not asked for either
    while its hold lasts (class_ask_streak), nor one the member outlevels and
    has waited classquest.OVERLEVEL_HELP_WAIT_MINUTES for (outlevel_waits).

    A MEMBER IN COMBAT STILL NEEDS ITS HELP (#1001). Read in a fight, the help
    was dropped for the whole of this pass, and the social pass cancelled its
    live ask and every yes on it, under a party meeting or up as well: two
    guildmates said yes to a member's Call of Fire and no party formed. A
    fight changes no quest, so the help is read as it is out of one
    (_class_readable); only a move waits the fight out (_class_ready)."""
    if not _class_readable(m, book):
        return [], []
    avoid, off = class_avoid(m, book, recent, hunts, now)
    released = permanent_refused_quests(m, book, recent)
    m = with_walls(m, recent)
    move, _blocked = classquest.next_move(book, m, avoid, off, released=released)
    if move is not None:
        return [], []
    helps, yields = [], []
    waited = outlevel_waits(m, book, hunts, now)
    for h in classquest.helps(book, m, avoid, off):
        if classquest.no_party_spot(book, h, m):
            yields.append(_no_party_yield(m, h, hunts, now))
            continue
        if int(h.quest) in waited:
            yields.append(_outlevel_yield(m, h, book, hunts, now))
            continue
        left, count, yeses = class_ask_streak(m.name, h.quest, asks)
        if left:
            why = class_road_refusal(m.name, h.quest, asks)
            helpers_why = (
                "" if why else class_helpers_road_refusal(m.name, h.quest, asks)
            )
            if why:
                yields.append(_road_yield(m, h, left, why))
            elif helpers_why:
                yields.append(_helpers_road_yield(m, h, left, helpers_why))
            else:
                yields.append(_streak_yield(m, h, left, count, yeses))
            continue
        # The social pass has the leader's position but no quest counters.
        quest = book.quests.get(h.quest)
        objective = classquest.remaining(quest, m) if quest is not None else None
        helps.append(
            classquest.Help(
                m.name, m.guild, int(m.level), int(m.map_id), h, count, objective
            )
        )
    return helps, yields


# A MEMBER ASKING FOR HELP IS GIVEN NO OTHER STEP (#1072). On 2026-10-16 a
# warlock asked the guild for help with Surena Caledon 2 times in 2.6 hours
# and drew no yes. The pass that listed its help for the social pass to ask for
# also started an ordinary step for it (a mailbox walk, a sale, a farm), and the
# bridge holds a member with a step in hand "on a guild job" until the step
# ends, up to guildroute.GUILD_STEP_SECONDS: the social pass cancelled its live
# ask and posted none while the hold lasted (classask._ended). The asks came 45
# minutes or more apart, never reached classask.ESCALATE_AFTER_ASKS, so never
# went to the server, and the hunt's hold-off ran out first. While the member
# asks it does nothing else; the run of asks is bounded (class_ask_streak), and
# a quest that yields to levelling is no longer asked for, so the member's other
# steps come back with it.
def asking_line(m, asked) -> str:
    """What a member asking guild chat for help does this pass. It never names
    classquest.MARK: class_held would read it as on a class quest, and the
    social pass would hold it out of its own ask."""
    titles = ", ".join(h.move.title for h in asked)
    return "%s waits for help with %s" % (m.name, titles)


def _alone_again_minutes(m, move, hunts, now) -> int:
    """Minutes until the member tries `move`'s quest alone again: when its
    hunt's hold-off ends, else after classquest.SPAWN_RETRY_MINUTES (the
    rolling retry of a tried target)."""
    hunt = hunts.get(m.name) if hunts is not None else None
    if hunt is not None and hunt.quest == move.quest and hunt.until is not None:
        return max(1, math.ceil((hunt.until - now) / 60.0))
    return classquest.SPAWN_RETRY_MINUTES


def _no_party_yield(m, move, hunts, now) -> tuple:
    """(key, line) for a helpable quest no party can help with. The member
    tries alone again when its hunt's hold-off ends (_alone_again_minutes)."""
    left = _alone_again_minutes(m, move, hunts, now)
    line = (
        "class ask: %s does not ask for %s: %s; it levels for %d minute(s), then "
        "tries alone again" % (m.name, move.title, classquest.no_party_why(move), left)
    )
    return (m.name, move.quest, "nospot", move.blocker), line


# AN OVERLEVELLED MEMBER WAITS FOR HELP AT MOST HALF AN HOUR (#1094). A member
# classquest.OVERLEVEL_SOLO_GAP levels over a quest hunts it alone and asks for
# help only once that hunt stalls; from classquest.OVERLEVEL_HELP_WAIT_MINUTES
# after the stall the quest is not asked for and yields to levelling, as one no
# party can help with does, until the member tries it alone again
# (_alone_again_minutes). A party already up keeps its own clock
# (classask._ended). The wait is read from the hunt's clock (classquest.Hunts,
# which notes when a hunt last stalled or was given up, and which the bridge
# keeps over a restart, classkept.py).
def outlevel_waits(m, book, hunts, now) -> frozenset:
    """The quest ids this member outlevels (classquest.outlevels_for_solo) and
    has waited classquest.OVERLEVEL_HELP_WAIT_MINUTES for since its hunt of it
    stalled: at most the quest of its one hunt."""
    hunt = hunts.get(m.name) if hunts is not None else None
    if hunt is None or book is None:
        return frozenset()
    quest = book.quests.get(int(hunt.quest))
    if quest is None or not classquest.outlevels_for_solo(m, quest):
        return frozenset()
    if now - hunt.since < classquest.OVERLEVEL_HELP_WAIT_MINUTES * 60:
        return frozenset()
    return frozenset({quest.id})


def _outlevel_yield(m, move, book, hunts, now) -> tuple:
    """(key, line) for a quest the member outlevels and has waited for long
    enough (outlevel_waits): how far over it is, how long it waited since its
    hunt stalled, and when it tries alone again."""
    over = int(m.level) - int(book.quests[int(move.quest)].min_level)
    waited = int((now - hunts.get(m.name).since) // 60)
    line = (
        "class ask: %s stops asking for %s: it is %d levels over the quest and "
        "has waited %d minute(s) for help; it levels for %d minute(s), then "
        "tries alone again"
        % (
            m.name,
            move.title,
            over,
            waited,
            _alone_again_minutes(m, move, hunts, now),
        )
    )
    return (m.name, move.quest, "outlevel", move.blocker), line


def _road_yield(m, move, left, why) -> tuple:
    """(key, line) for a quest whose last party stopped because the member's
    own walk to the objective was refused for good (class_road_refusal)."""
    line = (
        "class ask: %s stops asking for %s: its own walk to the objective was "
        "refused (%s), which no helper can change; it levels for %d minute(s)"
        % (m.name, move.title, why, left)
    )
    return (m.name, move.quest, "road", why), line


def _helpers_road_yield(m, move, left, why) -> tuple:
    """(key, line) for a quest whose last parties stopped because no helper
    could reach the objective either (class_helpers_road_refusal)."""
    line = (
        "class ask: %s stops asking for %s: the helpers who came could not "
        "reach the objective either (%s), which no other helper in reach "
        "can change; it levels for %d minute(s)" % (m.name, move.title, why, left)
    )
    return (m.name, move.quest, "helpers-road", why), line


def _streak_yield(m, move, left, count, yeses) -> tuple:
    line = (
        "class ask: %s stops asking for %s after %d asks that did not get it done "
        "(%d yes); "
        "it levels for %d minute(s)" % (m.name, move.title, count, yeses, left)
    )
    return (m.name, move.quest, "streak", count), line


# A CLASS QUEST ASK THAT NEVER BECOMES A PARTY STOPS (2026-10-12). One member
# posted 48 asks in a day that nobody was placed to answer. After
# CLASS_ASK_STREAK_MAX asks in a row for one quest that ended with no party
# (no `ran` row), the member does not ask for it again for
# CLASS_STALL_HOLD_MINUTES counted from the newest of them, and the quest does
# not hold it out of the dungeon groups meanwhile (class_owed). The count is
# read from overseer_guild_ask, so a restart keeps it. A live ask is not counted
# (it may yet fill), and an ask that ran and got the quest done ends the run.
#
# A PARTY THAT WENT AND FAILED COUNTS (#1028). On 2026-10-16 an asker had asked
# the guild 22 times in 44 hours for Call of Fire, the last party not reaching
# the objective: every party that went ended the run, so it never reached the
# server's tries or the hold and the member asked again every quarter hour. An
# ask whose party failed (its reason starts classask.FAILED) is one more in
# the run, as one that never formed a party is. Asks older than
# CLASS_ASK_STREAK_WINDOW_MINUTES are not read, so a hold that ran out and an
# ask that failed once more yields again at once.
#
# THE LAST ASKS OF A RUN GO TO THE SERVER (#871). From
# classask.ESCALATE_AFTER_ASKS asks that did not get it done the ask is called
# in the faction's public channel too and a random bot of the side may answer it, so
# the run is one longer than it was (3) to leave the server two tries. Four
# asks a quarter of an hour apart end inside the first hour and a half. Three
# parties that time out in a row yield sooner, after the first server try:
# another identical party is not a useful next step while the member can level.
CLASS_ASK_STREAK_MAX = 4
CLASS_PARTY_TIMEOUT_STREAK_MAX = 3
# Asks in a row that stopped because no helper met the asker, the named
# helper's walk refused on a lasting refusal (helpers_road_refusal), before
# the member yields as it does for its own refused road (#1480). One such
# ask may draw another helper; by the second the call has gone to the
# server too (a stopped ask escalates at once), so both pools have been
# refused by the same road.
HELPERS_ROAD_STREAK = 2
CLASS_ASK_STREAK_WINDOW_MINUTES = 12 * 60
_ASK_RAN = "ran"
_ASK_LIVE = frozenset({"open", "filled"})


@dataclass(frozen=True)
class QuestAsk:
    """One class quest ask (overseer_guild_ask, kind 'quest'): who asked for
    which quest, where it stands, how long ago, and how many said yes."""

    asker: str
    quest: int
    state: str
    age_minutes: int
    yeses: int = 0
    failed: bool = False
    timed_out: bool = False
    # The module's lasting refusal of the asker's OWN meeting walk, when its
    # party stopped on one (asker_road_refusal), else "".
    road_why: str = ""
    # The module's lasting refusal of a HELPER's meeting walk, when the ask
    # stopped because no helper met the asker on one
    # (helpers_road_refusal), else "".
    helpers_road_why: str = ""


# AN ASKER WHOSE OWN WAY TO THE OBJECTIVE IS REFUSED FOR GOOD IS NOT ASKED FOR
# AGAIN AT ONCE (#1345). From 2026-10-10 to 2026-10-23 a level 20 warlock asked
# the guild 27 times for Surena Caledon, a level 9 creature: one party ever
# formed, and 11 asks stopped because the asker itself did not reach the
# meeting. Its meeting walks were refused 11 times in 39 on "the road to the
# spawn crosses ground far above its level", the module's refusal that holds
# until the member has levelled (classquest.LETHAL_ROAD_REASON, #1295). No
# guildmate can fix that road: the party meets at the objective, so each new
# ask pulled three more helpers across the map to wait for an asker that could
# not come. The solo walks read that refusal as lasting (refused_marks), but
# the meeting walks are the ask's rows, not this pass's, so the ask never did.
# An ask whose meeting failed on the asker's own lasting refusal
# (classquest.SPAWN_REFUSALS that are not SPAWN_SHORT_REFUSALS) starts the
# stall hold at once: the member levels, which is what opens the road.
def asker_road_refusal(reason, asker) -> str:
    """The lasting refusal of `asker`'s own meeting walk named in an ask's
    reason column ("stopped: the meeting failed: <asker> did not reach <spot>
    (<why>)"), else "". A helper's refusal, a short one (a stall, a death) or a
    passing one (a fight, a flight, a far walk wall) is not one."""
    head = classask.STOPPED + "the meeting failed: %s did not reach " % asker
    text = str(reason or "")
    if not asker or not text.startswith(head):
        return ""
    lasting = classquest.SPAWN_REFUSALS - classquest.SPAWN_SHORT_REFUSALS
    for why in sorted(lasting):
        if text.endswith("(%s)" % why):
            return why
    return ""


# A MEETING NO HELPER COULD REACH IS THE SAME ROAD, ONE REDRAW LATER (#1480).
# From 2026-10-26 to 2026-11-02 a rogue asked the guild 17 times for Klaven's
# Tower and its stuck finding was seen again 6 times. Two of the runs stopped
# with "no helper met": the helper who came (Flintt, then Lugg, four days
# apart) did not reach the spawn because "the road to the spawn crosses
# ground far above its level", the lasting refusal that holds until the
# member has levelled. The asker's own road starts the stall hold at once
# (#1345), but a helper's road never did: it counted only toward the
# four-ask streak, so a run of two or three such asks never yielded at all,
# and the member asked again into the same road. One such ask may still draw
# another helper, whose road may be open. By the second ask in a row the
# call has gone to the server too (a stopped ask escalates at once,
# classask), and both pools have been refused by the same road to the same
# objective: no helper in reach can change it, so the member levels, which
# is what opens the road, exactly as for its own refused road.
def helpers_road_refusal(reason, asker) -> str:
    """The lasting refusal of a helper's meeting walk named in an ask's
    reason column when no helper met the asker ("stopped: the meeting
    failed: no helper met <asker> at <spot>: <helper> did not reach <spot>
    (<why>)"), else "". The why is read through the column's truncation
    (_lasting_why_named): with a real spot name the stored words stop
    inside it. The asker's own refusal, a short one (a stall, a death) or
    a passing one (a fight, a flight, a far walk wall) is not one."""
    head = classask.STOPPED + "the meeting failed: no helper met %s at " % asker
    text = str(reason or "")
    if not asker or not text.startswith(head):
        return ""
    reach = text.find(" did not reach ", len(head))
    if reach < 0:
        return ""
    return _lasting_why_named(text[reach:])


def _lasting_why_named(text) -> str:
    """The lasting walk refusal (classquest.SPAWN_REFUSALS that are not
    SPAWN_SHORT_REFUSALS) named after the first " (" in `text`, else "".
    The reason column holds classask.REASON_CHARS characters, so the
    stored words may stop inside the refusal: what is left names it when
    it is a long-enough head of exactly one refusal's words and of no
    other refusal's, short or lasting."""
    _head, sep, tail = text.partition(" (")
    if not sep:
        return ""
    tail = tail.split(")", 1)[0]
    if len(tail) < 12:
        return ""
    named = [why for why in classquest.SPAWN_REFUSALS if why.startswith(tail)]
    if len(named) != 1:
        return ""
    why = named[0]
    lasting = classquest.SPAWN_REFUSALS - classquest.SPAWN_SHORT_REFUSALS
    return why if why in lasting else ""


def quest_asks_from_rows(rows) -> tuple:
    """QuestAsk rows from the job's ask read; a row whose target is not a
    quest's is left out. `failed` is an ask whose party went and failed."""
    out = []
    for row in rows or ():
        head, _, tail = str(row.get("target") or "").partition(":")
        if head != "quest" or not tail.isdigit():
            continue
        out.append(
            QuestAsk(
                asker=str(row.get("asker") or ""),
                quest=int(tail),
                state=str(row.get("state") or ""),
                age_minutes=_int(row.get("age"), 10**6),
                yeses=_int(row.get("yeses"), 0),
                failed=str(row.get("reason") or "").startswith(classask.FAILED),
                timed_out=str(row.get("reason") or "").startswith(
                    classask.FAILED + "party timed out"
                ),
                road_why=asker_road_refusal(row.get("reason"), row.get("asker")),
                helpers_road_why=helpers_road_refusal(
                    row.get("reason"), row.get("asker")
                ),
            )
        )
    return tuple(out)


def class_ask_streak(name, quest, asks) -> tuple:
    """(minutes left of the hold, asks in the run, yeses they drew) for one
    member's quest: the closed asks for it since the newest whose party got
    it done, newest first, inside CLASS_ASK_STREAK_WINDOW_MINUTES. The hold is 0 while the run
    is short of CLASS_ASK_STREAK_MAX without three consecutive party timeouts,
    its newest ask did not stop on the asker's own lasting walk refusal
    (asker_road_refusal) and its newest HELPERS_ROAD_STREAK asks did not all
    stop because no helper met the asker on a lasting walk refusal
    (helpers_road_refusal), or CLASS_STALL_HOLD_MINUTES have passed since
    its newest ask."""
    rows = sorted(
        (
            a
            for a in asks or ()
            if a.asker == name
            and a.quest == int(quest)
            and int(a.age_minutes) < CLASS_ASK_STREAK_WINDOW_MINUTES
        ),
        # age_minutes is minutes since the ask was posted, so ascending is
        # newest first: the walk stops at the newest ask that got it done, and run[0]
        # is the newest closed ask the hold is counted from.
        key=lambda a: int(a.age_minutes),
    )
    run = []
    for a in rows:
        if a.state == _ASK_RAN and not a.failed:
            break
        if a.state not in _ASK_LIVE:
            run.append(a)
    yeses = sum(int(a.yeses) for a in run)
    repeated_timeouts = len(run) >= CLASS_PARTY_TIMEOUT_STREAK_MAX and all(
        a.timed_out for a in run[:CLASS_PARTY_TIMEOUT_STREAK_MAX]
    )
    road_refused = bool(run) and bool(run[0].road_why)
    helpers_road_refused = len(run) >= HELPERS_ROAD_STREAK and all(
        a.helpers_road_why for a in run[:HELPERS_ROAD_STREAK]
    )
    if (
        len(run) < CLASS_ASK_STREAK_MAX
        and not repeated_timeouts
        and not road_refused
        and not helpers_road_refused
    ):
        return 0, len(run), yeses
    left = max(0, CLASS_STALL_HOLD_MINUTES - int(run[0].age_minutes))
    return left, len(run), yeses


def class_road_refusal(name, quest, asks) -> str:
    """The lasting refusal of the member's own meeting walk that stopped its
    newest closed ask for `quest` inside CLASS_ASK_STREAK_WINDOW_MINUTES
    (asker_road_refusal), else ""."""
    closed = sorted(
        (
            a
            for a in asks or ()
            if a.asker == name
            and a.quest == int(quest)
            and a.state not in _ASK_LIVE
            and int(a.age_minutes) < CLASS_ASK_STREAK_WINDOW_MINUTES
        ),
        key=lambda a: int(a.age_minutes),
    )
    if not closed or (closed[0].state == _ASK_RAN and not closed[0].failed):
        return ""
    return closed[0].road_why


def class_helpers_road_refusal(name, quest, asks) -> str:
    """The lasting refusal of a helper's meeting walk that stopped the
    member's newest closed asks for `quest` when no helper met it on
    HELPERS_ROAD_STREAK asks in a row inside
    CLASS_ASK_STREAK_WINDOW_MINUTES (helpers_road_refusal), else ""."""
    closed = sorted(
        (
            a
            for a in asks or ()
            if a.asker == name
            and a.quest == int(quest)
            and a.state not in _ASK_LIVE
            and int(a.age_minutes) < CLASS_ASK_STREAK_WINDOW_MINUTES
        ),
        key=lambda a: int(a.age_minutes),
    )
    if len(closed) < HELPERS_ROAD_STREAK:
        return ""
    if closed[0].state == _ASK_RAN and not closed[0].failed:
        return ""
    newest = closed[:HELPERS_ROAD_STREAK]
    if not all(a.helpers_road_why for a in newest):
        return ""
    return newest[0].helpers_road_why


def class_ask_held(name, asks) -> frozenset:
    """The quest ids this member has stopped asking for (class_ask_streak)."""
    quests = {a.quest for a in asks or () if a.asker == name}
    return frozenset(q for q in quests if class_ask_streak(name, q, asks)[0])


# A MEMBER MAKES ONE CROSSING AT A TIME, whichever step asked it: a class
# quest's (classquest.CROSS_ACTION) or the level step's off map 530
# (guildlevel.CROSS_ACTION). Their rows share one clock (crossing_cooling) and
# one set of walls (class_walls), since what the module says about carrying a
# member to a map is a fact about the member and the map, not about the step.
#
# The questers' crossing (questers.CROSS_ACTION) is the third. It is spelled
# here because questers imports this module; questers takes it from here.
# An honor buyer's crossing to its vendor (pvpgear.CROSS_ACTION, #603) is one
# more; a class quest's crossing does not wait on its clock
# (class_crossing_cooling, #1921).
QUESTER_CROSS_ACTION = "quester-cross"
TRAIN_CROSS_ACTION = "train-cross"
CROSS_ACTIONS = frozenset(
    {
        classquest.CROSS_ACTION,
        guildlevel.CROSS_ACTION,
        QUESTER_CROSS_ACTION,
        TRAIN_CROSS_ACTION,
        WEAPON_CROSS_ACTION,
        ATTUNE_CROSS_ACTION,
        FLIGHTPOINT_CROSS_ACTION,
        pvpgear.CROSS_ACTION,
    }
)


def class_walls(name, recent) -> dict:
    """map id -> the module's reason, for each map the module refused to cross
    this member to for good (classquest.CROSS_WALLS) in its newest crossing row
    to that map (CROSS_ACTIONS), inside classquest.CROSS_WALL_MINUTES. A later
    row to the map that was not refused that way lifts the wall. Map 0 is a
    map: a `cross-to-map map:0` row is a crossing by its verb, though its
    destination reads 0 like a row with none."""
    newest: dict = {}
    for r in recent or ():
        if r.name != name or r.action not in CROSS_ACTIONS:
            continue
        if not r.dest and not classquest.is_cross_row(r.command):
            continue
        if r.dest not in newest or int(r.age_minutes) < int(newest[r.dest].age_minutes):
            newest[r.dest] = r
    return {
        d: r.refusal
        for d, r in newest.items()
        if classquest.is_cross_wall(r.refusal)
        and int(r.age_minutes) < classquest.CROSS_WALL_MINUTES
    }


def crossing_walls(m, recent) -> dict:
    """map id -> why `m` is not crossed there: the module refused it for good
    (class_walls), or it is off a raid seat's continent (raid_walls)."""
    return {**raid_walls(m), **class_walls(m.name, recent)}


def with_walls(m, recent):
    """The member with the crossings it is not asked for (crossing_walls)."""
    walls = crossing_walls(m, recent)
    return replace(m, no_crossing=walls) if walls else m


def crossing_cooling(name, recent, skip=frozenset()) -> bool:
    """Whether the member's newest crossing row is too young to cross again: one
    crossing is in flight per member. Rows whose action is in `skip` are not
    read (class_crossing_cooling). A refusal the module calls retryable is
    asked again after classquest.CROSS_RETRY_MINUTES, any other row after
    classquest.CROSS_COOLDOWN_MINUTES (over the module's own 30 minute backstop,
    so a row still crossing is always inside it). A walk to the berth that
    gave up on the ground classquest.CROSS_GROUND_ATTEMPTS times to the same map,
    inside classquest.CROSS_GROUND_HOLD_MINUTES of the last, holds it that long
    after the last."""
    rows = [
        r
        for r in recent or ()
        if r.name == name and r.action in CROSS_ACTIONS and r.action not in skip
    ]
    if not rows:
        return False
    newest = min(rows, key=lambda r: int(r.age_minutes))
    if newest.refusal == guildroute.CROSS_ALREADY_THERE_REASON:
        return False
    if newest.refusal and newest.retryable:
        minutes = (
            classquest.cross_cap_retry_minutes(name)
            if classquest.is_cross_cap_refusal(newest.refusal)
            else classquest.CROSS_RETRY_MINUTES
        )
    else:
        minutes = classquest.CROSS_COOLDOWN_MINUTES
    if newest.refusal == classquest.CROSS_GROUND_GAVE_UP:
        gave_up = [
            r
            for r in rows
            if r.refusal == classquest.CROSS_GROUND_GAVE_UP
            and r.dest == newest.dest
            and int(r.age_minutes) - int(newest.age_minutes)
            < classquest.CROSS_GROUND_HOLD_MINUTES
        ]
        if len(gave_up) >= classquest.CROSS_GROUND_ATTEMPTS:
            minutes = classquest.CROSS_GROUND_HOLD_MINUTES
    if (
        newest.action == guildlevel.CROSS_ACTION
        and (newest.refusal or newest.reason) == classquest.CROSS_DIED_REFUSAL
    ):
        if _hearthed_since(name, recent, int(newest.age_minutes)):
            return False
        minutes = max(minutes, classquest.CROSS_DEATH_HOLD_MINUTES)
    return int(newest.age_minutes) < minutes


# CLASS QUESTS COME FIRST (#1921): a crossing row the PvP or the quester pass
# wrote for a member does not hold that member's class quest crossing back.
# Another member's rows never do (crossing_cooling reads one name). The member's
# own class crossing and every other action still cool it, and the PvP and
# quester passes still cool on every crossing row of the member.
CLASS_CROSS_SKIPS = frozenset({pvpgear.CROSS_ACTION, QUESTER_CROSS_ACTION})


def class_crossing_cooling(name, recent) -> bool:
    """crossing_cooling for a class quest's crossing: the rows of the PvP and
    quester passes (CLASS_CROSS_SKIPS) do not count."""
    return crossing_cooling(name, recent, CLASS_CROSS_SKIPS)


# THE WALK TO THE PIER RUNS INSIDE THE CROSSING CLOCK (Fleshless, 8417).
# mod_overseer.cpp CROSSING_BACKSTOP_SECONDS is 1800 and starts when the
# cross-to-map row is accepted. The walk to the berth is a far walk in that
# same job: 60 seconds plus the yards at 3.5 a second (FarWalkTimeoutSeconds),
# and that allowance's ceiling is the same 1800, so a long walk uses the clock
# and one of the two boat places until the crossing times out. Half the clock
# is left for the boat. The module calls that half hour many boat periods;
# there is no second C++ constant for the half. The place measured here is the
# port's flight point (weaponskill.LANDINGS), not the berth.
CROSSING_BACKSTOP_SECONDS = 1800
PIER_WALK_FLOOR_SECONDS = 60
PIER_WALK_PACE_YARDS_PER_SECOND = 3.5
PIER_WALK_BUDGET_SECONDS = CROSSING_BACKSTOP_SECONDS // 2


def _flights(leveling) -> tuple:
    """The flight masters of the levelling world, () while it is unread."""
    return tuple(getattr(leveling, "flights", ()) or ())


def pier_walk_seconds(yards) -> float:
    """Seconds a far walk of `yards` is allowed before the crossing's ceiling."""
    return PIER_WALK_FLOOR_SECONDS + float(yards) / PIER_WALK_PACE_YARDS_PER_SECOND


def pier_walk_fits(yards) -> bool:
    """Whether that walk is strictly inside the half of the crossing clock
    kept for the boat."""
    return pier_walk_seconds(yards) < PIER_WALK_BUDGET_SECONDS


def _nearest_landing(m):
    """(node, x, y, yards) of the nearest same-side landing flight point on
    the member's map, or None when this map has none for that side."""
    if m.map_id is None or m.x is None or m.y is None:
        return None
    side = guildlevel.side_of(getattr(m, "race", None))
    points = weaponskill.LANDINGS.get((side, int(m.map_id)), ())
    if not points:
        return None
    best = None
    for node, x, y in points:
        yards = math.hypot(float(m.x) - float(x), float(m.y) - float(y))
        if best is None or yards < best[3]:
            best = (int(node), float(x), float(y), yards)
    return best


def _landing_master(m, flights, landing):
    """The flight master of `landing` whose faction does not attack the
    member, within MASTER_YARDS of the flight point, the nearest such spawn.
    None when the read has none."""
    if landing is None:
        return None
    _node, x, y, _yards = landing
    side = guildlevel.side_of(getattr(m, "race", None))
    mask = situation.HORDE_MASK if side == levelroute.HORDE else situation.ALLIANCE_MASK
    best = None
    for item in flights or ():
        master, enemy = item if isinstance(item, tuple) else (item, None)
        if int(master.map_id) != int(m.map_id):
            continue
        if situation.hostile(enemy, mask) is True:
            continue
        yards = math.hypot(float(master.x) - x, float(master.y) - y)
        if yards > guildlevel.MASTER_YARDS:
            continue
        rank = (yards, int(master.spawn))
        if best is None or rank < best[0]:
            best = (rank, master)
    return None if best is None else best[1]


def _pier_before_boat(m, move, recent, cap, hunts, now, far, book, flights):
    """(step, doing, note) when the walk to the nearest same-side landing
    cannot fit in the crossing clock, else None and the crossing is written
    as before.

    The step walks to that landing's flight master. It is not a cross-to-map
    or a ride-to-stop, so it takes no boat place. Three members cross as
    before: one on a map with no landing for its side, one whose landing has no
    friendly master in the read, and one on Teldrassil, which the module takes
    to the mainland by the boat and never on foot (across_the_water).
    """
    landing = _nearest_landing(m)
    if landing is None or pier_walk_fits(landing[3]):
        return None
    node, _x, _y, yards = landing
    master = _landing_master(m, flights, landing)
    if master is None:
        return None
    why = move.why or ("its " + classquest.MARK)
    spot = Spot(
        kind="creature",
        spawn=int(master.spawn),
        map_id=int(master.map_id),
        x=float(master.x),
        y=float(master.y),
        name=master.name or ("flight point %d" % node),
        why=why,
    )
    if across_the_water(m, spot):
        return None
    said = (
        "%s walks to %s at flight point %d before crossing for %s: "
        "the landing is %.0f yards off and that walk cannot fit in the crossing"
        % (m.name, spot.name, node, why, yards)
    )
    held = _class_held(m, move, spot, cap, recent, hunts, now, far, book)
    if held is not None:
        return None, said, held
    step = guildcorps.Step(
        m.name,
        classquest.ACTION,
        int(move.quest),
        said,
        rows=(
            guildcorps.Row(
                "job",
                spot.command + _cap_word(cap),
                "",
                source_for(classquest.ACTION + "-walk", m.name),
            ),
        ),
        goal=spot.name,
        spot=spot,
    )
    return step, said, ""


def _cross_step(m, move, recent, book=None, cap=0.0):
    """(step or None, what it does, note) for a CROSS move: a
    `cross-to-map map:<id>` row, no walk before it (the module walks to the
    berth), and after it what the member does ashore (_landing_rows). The member
    is held where it is, with no row, while its last crossing is young or while
    it is dead.

    After a class quest crossing that ended in death on the way (#3844), the
    member hearths home first when its stone is ready and bound outside the
    zone it stands in (taking no boat slot and never holding the boat queue);
    with no usable stone, class_crossing_cooling and the boat queue run as
    usual."""
    if not m.alive:
        return None, move.said, _held_note(m, 0)
    goal = classquest.MAP_WORDS.get(int(move.to_map), "")
    if (
        _crossing_died_row(
            m.name, recent, int(move.to_map), action=classquest.CROSS_ACTION
        )
        is not None
    ):
        home = _home_zone(m)
        outside = home is not None and (
            m.zone_id is None or int(home) != int(m.zone_id)
        )
        if (
            m.online
            and not m.in_combat
            and outside
            and not _cooling(m, "hearth", recent)
        ):
            hearth = stone_step(
                m,
                "%s hearths home: its class quest crossing to %s ended in "
                "death on the way" % (m.name, goal),
            )
            if hearth is not None:
                return hearth, hearth.said, ""
    if class_crossing_cooling(m.name, recent):
        return None, move.said, ""
    step = guildcorps.Step(
        m.name,
        classquest.ACTION,
        int(move.quest),
        move.said,
        rows=(
            guildcorps.Row(
                "job",
                classquest.cross_command(move.to_map),
                "",
                source_for(classquest.CROSS_ACTION, m.name),
            ),
            *_landing_rows(m, move, book, recent, cap),
        ),
        goal=goal,
    )
    return step, move.said, ""


# ASHORE, A MEMBER WALKS ON AT ONCE (#4400). The module hands a member its own AI
# back the moment it lands, on the dock beside the ship. The next guild job pass
# comes up to an hour later. A member with a finished quest was let go so, was on
# the same ship again a minute later, and had crossed for nothing: of the members
# that landed for a class quest in one day, eight crossed to the same map twice or
# more. So the crossing for a finished quest carries the walk to its ender and the
# hand-in, and the bridge writes them when it lands (bridge._class_cross_row).
def leave_cast(command) -> bool:
    """Whether a row is a druid's own teleport with a leave (#4431)."""
    head = "%d leave:" % classquest.MOONGLADE_SPELL
    return str(command or "").startswith(head)


def _follow_up_take(m, quest, spot, book) -> tuple:
    """The take of the quest that `quest` opens, from the same creature that has
    just taken it in: () when there is none. It asks for no walk."""
    for q in book.quests.values():
        if (
            q.prev == quest.id
            and q.klass == quest.klass
            and not q.provided
            and any(int(s.guid) == int(spot.guid) for s in q.starters)
        ):
            return (
                guildcorps.Row(
                    "quest",
                    "take quest:%d" % q.id,
                    "",
                    source_for(classquest.ACTION, m.name),
                ),
            )
    return ()


def _glade_errand(m, move, recent, book, cap):
    """(rows, the spots they stand at, why it is held): what a druid that has
    teleported to Moonglade does there for its class quest."""
    quest = book.quest(move.quest)
    kind, spawns, use = classquest.next_work(quest, m)
    spots = spawns if use is not None else classquest.own_side(m, spawns)
    spot = next((s for s in spots if classquest.in_moonglade(s.map_id, s.x, s.y)), None)
    # A creature heard out, or an item used where the quest ends.
    spoken = use is not None and use.ender is not None
    if spot is None or not (spoken or kind in (classquest.TAKE, classquest.TURN_IN)):
        return (), (), familyclass.NOT_A_GAP_STEP
    here = replace(
        m,
        map_id=classquest.MOONGLADE_MAP,
        x=classquest.MOONGLADE_X,
        y=classquest.MOONGLADE_Y,
    )
    there = replace(move, kind=kind, spot=spot, use=use, to_map=-1)
    if m.quest_withdrawals.get(quest.id):
        return (), (), "%s has the quest's items in its bank" % m.name
    if m.free_slots is None or int(m.free_slots) < class_room_needed(m, there, book):
        return (), (), "%s has no bag room for it" % m.name
    if deadly_way_note(here, there, recent):
        return (), (), "%s has died on that way" % m.name
    if spoken:
        rows = _use_rows(here, there, cap)
    else:
        rows = _quest_rows(here, there, _class_spot(there), cap)
        if kind == classquest.TAKE:
            rows += _rows_after_take(here, there, book, cap, recent)
    stops = [spot]
    if kind == classquest.TAKE and len(rows) > 2:
        stops += [
            s
            for u in quest.uses
            for v in (u.fetch, u)
            if v is not None
            for s in v.spots[:1]
        ]
    ender = next(iter(classquest.own_side(m, quest.enders)), None)
    if ender is not None and rows[-1].command == "turnin quest:%d" % quest.id:
        stops.append(ender)
        rows += _follow_up_take(m, quest, ender, book)
    return rows, tuple(stops), ""


def _stone_home(m, recent):
    """The hearth row that ends a trip to the other continent, or None when the
    stone is not ready or not bound on the land the member leaves. It is used over
    there, so stone_step's rule for a member at its bind has no say in it."""
    if m.home_map is None or int(m.home_map) != int(m.map_id):
        return None
    if _cooling(m, "hearth", recent):
        return None
    return guildcorps.Row("hearth", "use", "", source_for("hearth", m.name))


def _way_back(m, last, recent):
    """(seconds, the hearth row or None): how a druid comes home from Moonglade.
    By its own stone when that is ready and bound on its leader's land; else the
    module fetches it by boat when its leave ends."""
    stone = _stone_home(m, recent)
    if stone is not None:
        return 0.0, stone
    side = guildlevel.side_of(getattr(m, "race", None))
    shores = weaponskill.LANDINGS.get((side, classquest.MOONGLADE_MAP), ())
    pier = min(
        (math.hypot(last.x - x, last.y - y) for _node, x, y in shores),
        default=float("inf"),
    )
    return classwindow.by_boat_seconds(pier), None


def _family_glade_step(m, move, recent, book, cap):
    """(step or None, why it is held): a family druid's own teleport to Moonglade
    with a leave, its class quest there, and the way home (#4431)."""
    if not (m.alive and m.online and m.follows and m.individual_class_walk):
        return None, "%s is no follower that may leave its family now" % m.name
    if m.cast_failed:
        return None, "%s's last cast did not start; no teleport is asked" % m.name
    if _cooling(m, classquest.MOONGLADE_ACTION, recent):
        return None, "%s waits to cast Teleport: Moonglade" % m.name
    rows, stops, held = _glade_errand(m, move, recent, book, cap)
    if held:
        return None, held
    yards, x, y = 0.0, classquest.MOONGLADE_X, classquest.MOONGLADE_Y
    for stop in stops:
        yards += math.hypot(stop.x - x, stop.y - y)
        x, y = stop.x, stop.y
    errand = classwindow.errand_seconds(yards)
    back, stone = _way_back(m, stops[-1], recent)
    long = classwindow.teleport_refusal(errand, back, m.class_window)
    if long:
        return None, "%s's %s" % (m.name, long)
    minutes = classwindow.errand_leave_minutes(errand)
    cast = replace(
        _moonglade_cast_row(m),
        command="%d leave:%d" % (classquest.MOONGLADE_SPELL, minutes),
    )
    way = "comes home by its stone" if stone else "is fetched by boat, its stone is not"
    said = "%s teleports to Moonglade for %s and %s%s" % (
        m.name,
        move.why,
        way,
        "" if stone else " ready",
    )
    return (
        guildcorps.Step(
            m.name,
            classquest.ACTION,
            int(move.quest),
            said,
            rows=(cast, *rows, *((stone,) if stone else ())),
            goal="Moonglade",
            spot=stops[0],
            move=move,
        ),
        "",
    )


def _to_moonglade(m, move, book) -> bool:
    """Whether a family druid's crossing is for a spot in Moonglade that its own
    teleport reaches."""
    if int(move.to_map) != classquest.MOONGLADE_MAP:
        return False
    if classquest.MOONGLADE_SPELL not in (m.known or ()):
        return False
    spawns = classquest.next_work(book.quest(move.quest), m)[1]
    return any(classquest.in_moonglade(s.map_id, s.x, s.y) for s in spawns)


def _family_away_step(m, move, recent, book, cap):
    """(step or None, why it is held) of a family follower whose class quest goes
    on across the sea: by its own teleport, else by boat."""
    if _to_moonglade(m, move, book):
        return _family_glade_step(m, move, recent, book, cap)
    return _family_cross_step(m, move, recent, book, cap)


def _family_cross_step(m, move, recent, book, cap):
    """(step or None, why it is held): a family follower's hand-in across the
    sea (#4431): the crossing with a leave, the walk to the ender, the hand-in
    and the hearthstone home. Every row after the crossing is written ashore."""
    quest = book.quest(move.quest)
    kind, spawns, use = classquest.next_work(quest, m)
    if kind != classquest.TURN_IN or use is not None:
        return None, familyclass.NOT_A_GAP_STEP
    if not (m.alive and m.online and m.follows and m.individual_class_walk):
        return None, "%s is no follower that may leave its family now" % m.name
    spot = next(
        (
            s
            for s in classquest.own_side(m, spawns)
            if int(s.map_id) == int(move.to_map)
        ),
        None,
    )
    if spot is None:
        return None, familyclass.CROSSING_HOLD % m.name
    shores = weaponskill.LANDINGS.get(
        (guildlevel.side_of(getattr(m, "race", None)), int(move.to_map)), ()
    )
    pier = _nearest_landing(m)
    if not shores or pier is None or not pier_walk_fits(pier[3]):
        return None, "%s stands too far from its boat" % m.name
    # Which landing the boat takes is the module's choice: the far one counts.
    ashore = max(math.hypot(spot.x - x, spot.y - y) for _node, x, y in shores)
    long = classwindow.crossing_refusal(ashore, m.class_window)
    if long:
        return None, "%s's %s" % (m.name, long)
    home = _stone_home(m, recent)
    if home is None:
        return None, "%s's hearthstone does not bring it home now" % m.name
    if class_crossing_cooling(m.name, recent):
        return None, "%s's last crossing is young" % m.name
    rows = _landing_rows(m, move, book, recent, cap)
    if len(rows) < 2:
        return None, "%s cannot hand in at once when it lands" % m.name
    cross = guildcorps.Row(
        "job",
        "%s leave:%d"
        % (
            classquest.cross_command(move.to_map),
            classwindow.leave_minutes(m.class_window),
        ),
        "",
        source_for(classquest.CROSS_ACTION, m.name),
    )
    said = "%s, hands it in and hearths home" % move.said
    return (
        guildcorps.Step(
            m.name,
            classquest.ACTION,
            int(move.quest),
            said,
            rows=(cross, *rows, home),
            goal=classquest.MAP_WORDS.get(int(move.to_map), ""),
            spot=spot,
            move=move,
        ),
        "",
    )


def family_ground_spot(m, book, recent, now=0.0):
    """The spot whose ground a family member's class step is judged on: where the
    walk goes, or the ender across the sea."""
    if m.crossing_leave and m.class_window is not None:
        move, _blocked = _class_move(
            with_recent_takes(m, recent), book, recent, None, now
        )
        if move is not None and move.kind == classquest.CROSS:
            step, _held = _family_away_step(m, move, recent, book, 0.0)
            return step.spot if step is not None else None
    return class_move_spot(m, book, recent, now)


def _landing_rows(m, move, book, recent, cap) -> tuple:
    """Walk to the orb quest's starter, or to the use it is left at, or to a
    finished quest's ender. Walk alone if the bags cannot hold the quest items.
    Skip a lethal way or a hand-in that still needs a bank withdrawal."""
    quest = book.quest(move.quest) if book is not None else None
    if quest is None:
        return ()
    kind, spawns, use = classquest.next_work(quest, m)
    onward = classquest.boat_on_landing(book, m, move)
    if onward >= 0:
        return _boat_rows(m, replace(move, kind=kind), book, onward)
    if kind == classquest.HUNT:
        return ()
    if kind != classquest.TURN_IN and move.kind != classquest.ISLE_ORB:
        return ()
    if kind == classquest.TURN_IN and m.quest_withdrawals.get(quest.id):
        return ()
    spots = spawns if use is not None else classquest.own_side(m, spawns)
    spot = next((s for s in spots if int(s.map_id) == int(move.to_map)), None)
    if spot is None:
        return ()
    ashore = replace(move, kind=kind, spot=spot, use=use)
    if deadly_way_note(m, ashore, recent):
        return ()
    if use is not None:
        return _use_rows(m, ashore, cap)
    walk, row = _quest_rows(m, ashore, _class_spot(ashore), cap)
    need = class_room_needed(m, ashore, book)
    room = m.free_slots is None or int(m.free_slots) >= need
    if not room:
        return (walk,)
    return (walk, row, *_rows_after_take(m, ashore, book, cap, recent))


def _boat_rows(m, move, book, onward: int) -> tuple:
    """The second crossing of a quest that lies on the isles, asked for once on
    the dock where the first one lands. Without it the member waited there for
    the next pass and was on the same ship back before that. None when its bags
    have no room for the work beyond the sea."""
    room = m.free_slots is None or int(m.free_slots) >= class_room_needed(m, move, book)
    if not room:
        return ()
    return (
        guildcorps.Row(
            "job",
            classquest.cross_command(onward),
            "",
            source_for(classquest.CROSS_ACTION, m.name),
        ),
    )


def _quest_rows(m, move, spot, cap) -> tuple:
    """(the walk to `spot`, the take or hand-in made there)."""
    verb = "turnin" if move.kind == classquest.TURN_IN else "take"
    return (
        guildcorps.Row(
            "job",
            spot.command + _cap_word(cap),
            "",
            source_for(classquest.ACTION + "-walk", m.name),
        ),
        guildcorps.Row(
            "quest",
            "%s quest:%d" % (verb, int(move.quest)),
            "",
            source_for(classquest.ACTION, m.name),
        ),
    )


def _rows_after_turnin(m, move) -> tuple:
    """Follow-up quest rows taken immediately after a hand-in in the same trip.
    Lord Banehollow (7623) takes 7624 while the 20-minute disguise lasts.
    Call of Fire (1526) takes 1527 at the Brazier of the Dormant Flame."""
    if move.kind != classquest.TURN_IN:
        return ()
    if int(move.quest) == classquest.BANEHOLLOW_QUEST:
        return (
            guildcorps.Row(
                "quest",
                "take quest:%d" % classquest.BANEHOLLOW_FOLLOWUP,
                "",
                source_for(classquest.ACTION, m.name),
            ),
        )
    if (
        int(move.quest) == classquest.CALL_OF_FIRE_QUEST
        and classquest.CALL_OF_FIRE_FOLLOWUP not in m.quests_done
        and classquest.CALL_OF_FIRE_FOLLOWUP not in (m.quest_log or {})
    ):
        return (
            guildcorps.Row(
                "quest",
                "take quest:%d" % classquest.CALL_OF_FIRE_FOLLOWUP,
                "",
                source_for(classquest.ACTION, m.name),
            ),
        )
    return ()


def _banehollow_counts(name, recent) -> tuple[int, int, bool]:
    """(bought_today, drunk_today, aura_fresh) for Shadowy Potion (18802)."""
    buy_prefix = "entry:%d " % classquest.SHADOWY_POTION_ITEM
    drink_cmd = "use-item-here item:%d" % classquest.SHADOWY_POTION_ITEM
    bought = 0
    drunk = 0
    fresh = False
    for r in recent or ():
        if r.name != name or r.status not in ("applied", "delivered"):
            continue
        age = int(r.age_minutes)
        if age >= 24 * 60:
            continue
        cmd = str(r.command or "")
        if cmd.startswith(buy_prefix):
            bought += 1
        elif cmd == drink_cmd:
            drunk += 1
            if age < classquest.TAINT_OF_SHADOW_MINUTES:
                fresh = True
    return bought, drunk, fresh


def _banehollow_cross_step(m, dest, recent, why):
    """Cross to `dest` for Lord Banehollow (7623) when crossing is allowed."""
    if class_crossing_cooling(m.name, recent):
        return None, "", ""
    if dest in class_walls(m.name, recent):
        return None, "", ""
    step = guildcorps.Step(
        m.name,
        classquest.ACTION,
        classquest.BANEHOLLOW_QUEST,
        why,
        rows=(
            guildcorps.Row(
                "job",
                classquest.cross_command(dest),
                "",
                source_for(classquest.CROSS_ACTION, m.name),
            ),
        ),
        goal=classquest.CONTINENTS[dest],
    )
    return step, why, ""


def _banehollow_buy_step(m, recent, cap, bought, drunk):
    """Buy 1 Shadowy Potion (18802) at Gorzeeki on map 0, or cross to map 0."""
    if (
        bought >= classquest.SHADOWY_POTION_DAILY_CAP
        or drunk >= classquest.SHADOWY_POTION_DAILY_CAP
    ):
        return (
            None,
            "",
            "%s reached daily cap of %d Shadowy Potions for Lord Banehollow"
            % (m.name, classquest.SHADOWY_POTION_DAILY_CAP),
        )
    if int(m.money) < classquest.SHADOWY_POTION_COPPER:
        return (
            None,
            "",
            "%s waits for 6 gold to buy Shadowy Potion for Lord Banehollow" % m.name,
        )
    if int(m.map_id) != 0:
        return _banehollow_cross_step(
            m,
            0,
            recent,
            "%s crosses to Eastern Kingdoms to buy Shadowy Potion for Lord Banehollow"
            % m.name,
        )
    if m.free_slots is not None and int(m.free_slots) < 1:
        return (
            None,
            "",
            "%s waits for 1 free bag slot to buy Shadowy Potion for Lord Banehollow"
            % m.name,
        )
    said = (
        "%s walks to Gorzeeki Wildeyes to buy 1 Shadowy Potion for Lord Banehollow"
        % (m.name)
    )
    step = guildcorps.Step(
        m.name,
        classquest.ACTION,
        classquest.BANEHOLLOW_QUEST,
        said,
        rows=(
            guildcorps.Row(
                "buy",
                "entry:%d count:1 max:%d"
                % (
                    classquest.SHADOWY_POTION_ITEM,
                    guildcorps._ceiling(classquest.SHADOWY_POTION_COPPER),
                ),
                "",
                source_for(classquest.ACTION, m.name),
            ),
        ),
        walk=guildcorps.Row(
            "buy",
            "walk-to-vendor item:%d%s"
            % (classquest.SHADOWY_POTION_ITEM, _cap_word(cap)),
            "",
            source_for(classquest.ACTION + "-walk", m.name),
        ),
        goal="Gorzeeki Wildeyes",
    )
    return step, said, ""


def _banehollow_trip_step(m, book, ender, recent, cap, drunk):
    """Cross to Kalimdor with Shadowy Potion, or drink at Shadow Hold and hand in."""
    if drunk >= classquest.SHADOWY_POTION_DAILY_CAP:
        return (
            None,
            "",
            "%s reached daily cap of %d Shadowy Potions for Lord Banehollow"
            % (m.name, classquest.SHADOWY_POTION_DAILY_CAP),
        )
    if int(m.map_id) != 1:
        return _banehollow_cross_step(
            m,
            1,
            recent,
            "%s crosses to Kalimdor with Shadowy Potion for Lord Banehollow" % m.name,
        )
    safe = book.banehollow_safe
    if safe is None:
        return None
    said = (
        "%s walks to Shadow Hold, drinks Shadowy Potion, hands in Lord Banehollow (7623), and takes 7624"
        % (m.name)
    )
    step = guildcorps.Step(
        m.name,
        classquest.ACTION,
        classquest.BANEHOLLOW_QUEST,
        said,
        rows=(
            guildcorps.Row(
                "quest",
                "%s item:%d" % (classquest.USE_HERE, classquest.SHADOWY_POTION_ITEM),
                "",
                source_for(classquest.ACTION, m.name),
            ),
            guildcorps.Row(
                "job",
                "walk-to-spawn creature:%d%s" % (int(ender.guid), _cap_word(cap)),
                "",
                source_for(classquest.ACTION + "-walk", m.name),
            ),
            guildcorps.Row(
                "quest",
                "turnin quest:%d" % classquest.BANEHOLLOW_QUEST,
                "",
                source_for(classquest.ACTION, m.name),
            ),
            guildcorps.Row(
                "quest",
                "take quest:%d" % classquest.BANEHOLLOW_FOLLOWUP,
                "",
                source_for(classquest.ACTION, m.name),
            ),
        ),
        walk=guildcorps.Row(
            "job",
            "walk-to-spawn creature:%d%s" % (int(safe.guid), _cap_word(cap)),
            "",
            source_for(classquest.ACTION + "-walk", m.name),
        ),
        goal=safe.name or "Shadow Hold",
    )
    return step, said, ""


BANEHOLLOW_FAST_WALK_ENV = "OVERSEER_FAST_WALK"


def banehollow_walk_fast() -> bool:
    """Whether the module's walk speed is fast enough to cross from Niby
    (14469) to Lord Banehollow (9516) inside the 20-minute Taint of Shadow
    aura. Off until the walk-speed roll lands so nobody spends 6 gold for
    nothing."""
    return os.environ.get(BANEHOLLOW_FAST_WALK_ENV, "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def _banehollow_step(m, book, recent, cap, *, walk_fast=None):
    """Buy one Shadowy Potion (18802) at Gorzeeki on map 0, cross to Felwood,
    drink at Niby the Almighty (14469) outside Shadow Hold, hand in 7623, and
    take 7624 in one trip. Returns (step, doing, note) or None when not
    applicable."""
    if book is None or m.map_id is None or not m.alive:
        return None
    if (
        int((m.quest_log or {}).get(classquest.BANEHOLLOW_QUEST, 0))
        != classquest.STATUS_COMPLETE
        or classquest.BANEHOLLOW_QUEST in m.quests_done
        or classquest.TAINT_OF_SHADOW_SPELL in m.auras
    ):
        return None
    quest = book.quest(classquest.BANEHOLLOW_QUEST)
    ender = next(
        (s for s in (quest.enders if quest is not None else ()) if int(s.map_id) == 1),
        None,
    )
    if ender is None:
        return None
    fast = banehollow_walk_fast() if walk_fast is None else bool(walk_fast)
    if not fast:
        return (
            None,
            "",
            "%s waits for faster module walk speed before spending 6 gold on Shadowy Potion"
            % m.name,
        )
    bought, drunk, fresh = _banehollow_counts(m.name, recent)
    if fresh:
        return None
    if m.count(classquest.SHADOWY_POTION_ITEM) == 0:
        return _banehollow_buy_step(m, recent, cap, bought, drunk)
    return _banehollow_trip_step(m, book, ender, recent, cap, drunk)


def _rows_after_take(m, move, book, cap, recent=()) -> tuple:
    """The walk and the use that follow a take in its own step, () for most
    quests: a circle a script summons on the take, gone about two minutes later
    (classquest.use_after_take), and else the use the quest asks for on the same
    map (classquest.work_after_take), judged for room and for a way that kills as
    the next pass would."""
    quest = book.quest(move.quest) if book is not None else None
    if move.kind != classquest.TAKE or quest is None:
        return ()
    use = classquest.use_after_take(quest)
    if use is not None:
        # Its walk is always written: the member stands at the giver by then.
        return _use_rows(
            m, replace(move, kind=classquest.USE, use=use, spot=use.spots[0]), cap
        )
    if move.spot is None:
        return ()
    work = classquest.work_after_take(quest, m, move)
    if work is None or deadly_way_note(m, work, recent):
        return ()
    # The slots the take itself fills are gone by then.
    need = class_room_needed(m, move, book) + class_room_needed(m, work, book)
    if m.free_slots is not None and int(m.free_slots) < need:
        return ()
    return _use_rows(m, work, cap)


def _use_rows(m, move, cap) -> tuple:
    """(the walk to a USE move's spot, the use made there)."""
    return (
        guildcorps.Row(
            "job",
            _class_spot(move).command + _cap_word(cap),
            "",
            source_for(classquest.ACTION + "-walk", m.name),
        ),
        guildcorps.Row(
            "quest",
            classquest.use_command(move.use, move.spot),
            "",
            source_for(classquest.ACTION, m.name),
        ),
        *_rows_after_talk(m, move, cap),
    )


def _rows_after_talk(m, move, cap) -> tuple:
    """The walk to the quest's ender and the hand-in there, in the same visit as
    the talk that completes it (#4431), or the talk with the spirit a use brings.
    An item that is used where the quest ends goes there from its chest first.
    () for every other use."""
    if move.use.verb == classquest.USE_HERE and move.use.quest:
        source = source_for(classquest.ACTION, m.name)
        spoken = classquest.talk_command(move.use.quest)
        return (guildcorps.Row("quest", spoken, "", source),)
    ender = move.use.ender
    if ender is None or int(ender.map_id) != int(move.spot.map_id):
        return ()
    if move.use.verb == classquest.USE_OBJECT:
        there = classquest.Use(
            classquest.USE_HERE, move.use.item, spots=(ender,), ender=ender
        )
        return _use_rows(m, replace(move, use=there, spot=ender), cap)
    back = replace(move, kind=classquest.TURN_IN, spot=ender, use=None)
    return _quest_rows(m, back, _class_spot(back), cap)


def landing_step(step, rows):
    """The step of a member that came ashore, or took its quest: `rows` are what
    its crossing's or its take's step left, the walk first."""
    if classquest.is_cross_row(rows[0].command) or rows[0].kind != "job":
        # A second boat (_boat_rows) is a crossing row and no walk, and a take or
        # a hearth that follows a hand-in is none either (#4431).
        return replace(step, walk=None, rows=tuple(rows), goal="")
    return replace(step, walk=rows[0], rows=tuple(rows[1:]), goal="")


def _no_walk_step(
    m,
    move,
    book,
    recent,
    cap,
    kept,
    crafters,
    master,
    hunts=None,
    now=0.0,
    far=None,
    flights=(),
):
    """(step or None, what it does, note) for a class move that is no walk to
    its spot: a crossing (_cross_step), a way that kills the member, named and
    not walked (deadly_way_note), or room made in the bags first
    (class_room_step); None when the move walks to its spot. A crossing whose
    walk to the landing cannot fit in the crossing clock is the walk to that
    landing's flight master instead (_pier_before_boat), and that walk takes
    no boat place."""
    if move.kind == classquest.CROSS:
        pier = _pier_before_boat(m, move, recent, cap, hunts, now, far, book, flights)
        if pier is not None:
            return pier
        return _cross_step(m, move, recent, book, cap)
    if not (move.spot is not None and _can_teleport_moonglade(m, move.spot, recent)):
        deadly = deadly_way_note(m, move, recent)
        if deadly:
            return None, "", deadly
    return class_room_step(m, move, book, recent, cap, kept, crafters, master)


def _bank_first(m, move, recent, cap) -> bool:
    """Whether the banker comes before this class move, whose quest needs an item
    that lies in the member's bank. A hand-in always waits for it. The work itself
    waits only for a banker the member can go to: within `cap` and on no way that has
    killed it. Dropping a quest whose item is banked and not lost waits for that way
    to open again."""
    if move.kind == classquest.TURN_IN:
        return True
    works = (classquest.HUNT, classquest.USE, classquest.ABANDON)
    if m.quest_banker is None or move.kind not in works:
        return False
    visit = _bank_visit(m, move)
    if not _near(m, visit.spot, cap):
        return False
    return move.kind == classquest.ABANDON or not deadly_way_note(m, visit, recent)


def _bank_visit(m, move):
    """The class move that goes to the banker first. A hunt or a use goes there as
    the hand-in does: one way to a banker."""
    said = "%s visits the bank for %s" % (m.name, move.why)
    return replace(
        move, kind=classquest.TURN_IN, spot=m.quest_banker, use=None, said=said
    )


def _class_move(m, book, recent, hunts, now, cap=guildroute.FAR_WALK_YARDS):
    """(move or None, blocked sentences): classquest.next_move, with a hunt
    that has stalled sent to another pack, or given up (HUNT_STALL_MINUTES).

    The quest's counters and verified drops advance the clock. Kills alone
    show the pack is reachable (class_avoid).

    A member whose place is not read this pass has no move: an old snapshot
    gives the saved map and no coordinates, and one such seat raised in the
    distance sum and ended its whole family's pass."""
    if m.map_id is None or m.x is None or m.y is None:
        return None, []
    m = with_walls(m, recent)
    avoid, off = class_avoid(m, book, recent, hunts, now)
    released = permanent_refused_quests(m, book, recent)
    move, blocked = classquest.next_move(book, m, avoid, off, released=released)
    # Choose the banker before the distance, danger and walk gates judge the route.
    banked = move and m.quest_withdrawals.get(move.quest)
    if banked and _bank_first(m, move, recent, cap):
        return _bank_visit(m, move), blocked
    if not hunts or move is None or move.kind not in (classquest.HUNT, classquest.USE):
        return move, blocked
    loot_row = (
        _quest_loot_row(m.name, book.quests[move.quest], move.spot.entry, recent)
        if move.kind == classquest.HUNT
        else 0
    )
    verdict = hunts.observe(
        m.name,
        move.quest,
        int(m.quest_progress.get(move.quest, 0)),
        move.spot,
        now,
        failed_class_walks(m.name, recent),
        loot_row=loot_row,
    )
    if verdict:
        avoid, off = class_avoid(m, book, recent, hunts, now)
        move, blocked = classquest.next_move(book, m, avoid, off)
    return move, blocked


# MAKING ROOM FOR A CLASS QUEST. Measured on the dev realm 2026-10-06: Bigzug,
# a level 20 warrior hunting Thunder Lizards for quest 1498 (5 Singed Scale, an
# 80% drop), opened 12 corpses with the quest item on them and kept none,
# because backpack 16 of 16 and four bags 6/6, 8/8, 6/6 and 6/6 were full and
# the core refuses every store without a word. The class quest is the first
# rung of _member_step, so the sale and the post below it never ran: a full
# member was held on a hunt that could not succeed. 47 of the 142 members of
# the two guilds had no free slot. A class move that needs a bag slot the
# member has not got is now a make-room step instead (class_room_step).
ROOM_ACTION = "room"
ROOM_STEPS_PER_GUILD = 6
# The most slots a quest's items ask for before the hunt starts: the rest
# stack as they drop, or are made room for as the bags empty.
ROOM_CAP = 3
BACKPACK_SLOTS = 16


def free_slots_of(backpack_used, bag_sizes, bag_used) -> int:
    """Free bag slots: the backpack's 16 and the worn bags' sizes, less the
    slots used in the backpack and in the bags (character_inventory rows)."""
    total = BACKPACK_SLOTS + sum(int(n or 0) for n in bag_sizes)
    return max(0, total - int(backpack_used) - int(bag_used))


def class_room_needed(m, move, book) -> int:
    """The free bag slots a class move needs before it is worth starting: 0 when
    none. A hunt or a use with item objectives asks for the items still missing,
    at most ROOM_CAP; a kill hunt asks for one, for a drop; a take asks for the
    items the quest hands over. A hand-in asks for the items the quest gives,
    and one more when it lets the member choose one: the core refuses a hand-in
    whose items do not fit, and asks no room for a quest that gives none
    (#4400). A bank trip first asks for a slot per missing stack. Room on a
    stack already in the bags is not counted."""
    quest = book.quest(move.quest) if book is not None else None
    if quest is None or move.kind not in (
        classquest.HUNT,
        classquest.USE,
        classquest.TURN_IN,
        classquest.TAKE,
    ):
        return 0
    verb = getattr(move.use, "verb", "")
    if verb == classquest.TALK or (verb == classquest.USE_HERE and move.use.quest):
        # Neither a talk nor what brings the creature to it leaves an item.
        return 0
    if move.kind == classquest.TAKE:
        return min(ROOM_CAP, len(quest.provided))
    if move.kind == classquest.TURN_IN:
        # Each bank withdrawal must fit before the core consumes the objectives.
        return len(m.quest_withdrawals.get(quest.id, ())) or (
            len(quest.reward_items) + int(quest.reward_choice)
        )
    missing = sum(max(0, int(n) - m.count(i)) for i, n in quest.items)
    return min(ROOM_CAP, max(1, missing))


def _protected_entries(book) -> frozenset:
    """The item entries a make-room step never sells, posts or destroys: every
    item a class quest needs, hands over or uses (its source items too), and
    the trades' tools."""
    out = {e for tools in TOOL_ENTRIES.values() for e in tools} | {SOUL_SHARD}
    if book is not None:
        out.update(book.watch_items())
        for q in book.quests.values():
            out.update(i for i, _n in q.items)
            out.update(q.provided)
            out.update(q.sources)
    return frozenset(out)


def _member_protected(m, book) -> frozenset:
    """_protected_entries, and what the member's own complete quests past the
    classic cap deliver at the hand-in (classquest.Book.late)."""
    guard = _protected_entries(book)
    return guard | book.delivers(m) if book is not None else guard


def _room_rows(m, stacks, kept, book):
    """The stacks a make-room step may let go of: never reserved, never a class
    quest's, never a tool. `stacks` is already narrowed to what the verb takes."""
    guard = _member_protected(m, book)
    return [
        c for c in stacks if int(c.entry) not in guard and not _kept(m.name, c, kept)
    ]


def _as_room(step, name):
    """The same step, counted and logged as the member's make-room step."""
    source = source_for(ROOM_ACTION, name)
    return replace(
        step,
        action=ROOM_ACTION,
        rows=tuple(replace(r, source=source) for r in step.rows),
        walk=replace(step.walk, source=source) if step.walk is not None else None,
    )


def class_room_step(m, move, book, recent, cap, kept=None, crafters=None, master=""):
    """None when the class move has the room it needs, else (step or None, what
    the member does, a note): the member makes room first.

    The order: sell the grey and outgrown stacks (the sale's own 120 minute
    cooldown and its bar of stacks do not apply: the member cannot work its
    quest), mail its materials to the guild, sell its lowest value priced
    materials at a vendor, as many stacks as the move needs, and destroy only a
    material no vendor buys, one stack a step (the destroy verb, Uncommon or
    below). The module refuses to destroy anything with a sell price ("item has
    a sell price", retry never): read live 2026-10-10, every one of the 347
    make-room destroys since 2026-10-07 was refused so. Four Bonkers members
    (three with no bag beyond the backpack, and a guild with no bank tab to
    post to) drew 295 of them and stood still on their class quests, asking
    again every 20 minutes. Never an item a class quest needs, a
    stack reserved in overseer_keep, a trade's tool, or a weapon or piece of
    armor that is not outgrown, which the member may still wear. The step is
    its own kind (ROOM_ACTION) with its own cooldown and allowance, so the
    class allowance and the dungeon hold never stand between a full member and
    the vendor. With nothing to part with, no step and no hold: the lower rungs
    (gear, post, sale) run as they would, and the note says why.
    """
    need = class_room_needed(m, move, book)
    if not need or m.free_slots is None or int(m.free_slots) >= need:
        return None
    if not m.alive:
        return None
    said = "%s makes room in its bags (%d free, %d needed) for %s" % (
        m.name,
        int(m.free_slots),
        need,
        move.said or "its " + classquest.MARK,
    )
    doing = "%s: %s" % (classquest.MARK, said)
    if _sale_cooling(m, ROOM_ACTION, recent):
        return None, doing, ""
    step = _room_ladder(m, said, need, kept, book, cap, crafters, master, recent)
    if step is None:
        return (
            None,
            "",
            "%s has no room for its class quest and nothing it may sell, mail or "
            "destroy" % m.name,
        )
    return step, doing, ""


def class_help_room(
    m, helps, asks, book, recent, cap, kept=None, crafters=None, master=""
):
    """Make room before posting help for a hunt that will need loot space.

    An already live ask keeps its helpers and meeting; a room errand may not
    cancel it. Once that ask ends, a full asker makes room before recruiting
    another party. A recent room step waits for the bags read to change.
    """
    for help_ in helps:
        quest = int(help_.move.quest)
        if any(
            a.asker == m.name and a.quest == quest and a.state in _ASK_LIVE
            for a in asks or ()
        ):
            continue
        move = classquest.Move(
            kind=classquest.HUNT,
            quest=quest,
            said="class quest %s" % help_.move.title,
        )
        room = class_room_step(m, move, book, recent, cap, kept, crafters, master)
        if room is not None:
            return room
    return None


def _room_plan_step(m, kept, book, cap, recent):
    """The item plan's own bag steps for a full member making room (#4431):
    sell, bank, then destroy (only what plan_destroy names). Never a protected
    class-quest item, trade tool or Soul Shard (_member_protected), never a
    destroy guid refused for good (destroy_refused_guids), and never a rung
    that is cooling or held by the retry gate (bridge_hold)."""
    if not (m.plan_sales or m.plan_bank or m.plan_destroy) or not _can_go_to_town(m):
        return None
    guard = _member_protected(m, book)
    safe = replace(
        m,
        plan_sales=tuple(c for c in m.plan_sales or () if int(c.entry) not in guard),
        plan_bank=tuple(c for c in m.plan_bank or () if int(c.entry) not in guard),
        plan_destroy=tuple(
            c for c in m.plan_destroy or () if int(c.entry) not in guard
        ),
    )
    rungs = (
        (SEAT_SELL_ACTION, lambda: _seat_sell_step(safe, kept, cap, recent)),
        (SEAT_BANK_ACTION, lambda: _seat_bank_step(safe, cap)),
        (SEAT_DESTROY_ACTION, lambda: _seat_destroy_step(safe, kept, recent)),
    )
    for action, build in rungs:
        cool = (
            _sale_cooling(m, action, recent)
            if action == SEAT_SELL_ACTION
            else _cooling(m, action, recent)
        )
        if cool:
            continue
        step = build()
        if step is not None and bridge_hold(m, step, recent) is None:
            return step
    return None


def _room_ladder(m, said, need, kept, book, cap, crafters, master, recent=()):
    """The first make-room step the member can take, or None: sell what it has
    no use for, mail its materials to the guild, sell its lowest value priced
    materials, destroy a material no vendor buys, then fall back to the seat
    bag plan (sell, bank, destroy; #4431). A rung held by the retry gate
    (bridge_hold) is passed over (class_room_step has the order's why)."""
    for build in (
        lambda: _room_sale(m, said, kept, book, cap, recent),
        lambda: _room_mail(m, said, kept, crafters, master, cap),
        lambda: _room_material_sale(m, said, kept, book, cap, need, recent),
        lambda: _room_destroy(m, said, kept, book),
    ):
        step = build()
        if step is not None and bridge_hold(m, step, recent) is None:
            return step
    return _room_plan_step(m, kept, book, cap, recent)


# The make-room steps one upgrade is given while its holder's bags stand at
# one count of free slots (#1088). A step that frees a slot starts the count
# again; three that free none mean the vendor walk cannot finish from where the
# member is, and the steps stop until the bags change.
ROOM_STEPS_PER_STATE = 3


def _room_steps_since(m, recent, minutes) -> int:
    """The make-room steps written for `m` in the last `minutes` (rows of one
    step share their age)."""
    return len(
        {
            int(r.age_minutes)
            for r in recent or ()
            if r.name == m.name
            and r.action == ROOM_ACTION
            and int(r.age_minutes) <= int(minutes)
        }
    )


def equip_room_step(m, room, book, recent, cap, kept=None, crafters=None, master=""):
    """None when the member has the room its upgrade needs, or none is asked,
    else (step or None, what the member does, a note): the member makes room
    for an upgrade the world cannot put on yet (#1088).

    `room` is (free slots needed, "to put on <piece> over <worn>", minutes the
    bags have stood at this count) from gear.equip_room: a two-hander over a
    worn off hand moves the off hand into a bag slot of its own, so with full
    bags the world refuses it. Three members with full bags were held a day
    each on that refusal. The make-room ladder is the class quest's
    (_room_ladder), with its cooldown and allowance; the equip pass asks again
    the pass the room is there, and settles the upgrade with a plain reason
    when no slot frees in gear.ROOM_WAIT_MINUTES, so a member with nothing to
    part with is never held. With nothing to part with, or ROOM_STEPS_PER_STATE
    steps already taken for these bags, no step: the note says so plainly.
    """
    if not room or m.free_slots is None or int(m.free_slots) >= int(room[0]):
        return None
    if not m.alive:
        return None
    need, words = int(room[0]), str(room[1])
    said = "%s makes room in its bags (%d free, %d needed) %s" % (
        m.name,
        int(m.free_slots),
        need,
        words,
    )
    if _sale_cooling(m, ROOM_ACTION, recent):
        return None, said, ""
    stood = int(room[2]) if len(room) > 2 else None
    if (
        stood is not None
        and _room_steps_since(m, recent, stood) >= ROOM_STEPS_PER_STATE
    ):
        return (
            None,
            "",
            "%s made room %d time(s) %s and its bags have not gained a slot; no "
            "more until they change" % (m.name, ROOM_STEPS_PER_STATE, words),
        )
    short = need - int(m.free_slots)
    step = _room_ladder(m, said, short, kept, book, cap, crafters, master, recent)
    if step is None:
        return (
            None,
            "",
            "%s has no room %s and nothing it may sell, mail or destroy; the "
            "upgrade stays in its bags" % (m.name, words),
        )
    return step, said, ""


def _room_sale(m, said, kept, book, cap, recent=()):
    """The sale step: what the member has no use for (vendor_stacks), best
    price first, never a class quest's item."""
    junk = vendor_stacks(m, kept, _member_protected(m, book))
    return _room_vendor_step(m, said, junk, cap, recent)


def _room_materials(m, kept, book):
    """The material stacks a make-room step may let go of: not reserved, not a
    class quest's, not what the member's own trade casts eat."""
    eaten = craft_entries(m) if m.role == MAINTENANCE else frozenset()
    return [
        c
        for c in _room_rows(m, [c for c in m.carried if c.material], kept, book)
        if int(c.entry) not in eaten
    ]


def _room_material_sale(m, said, kept, book, cap, need, recent=()):
    """The vendor step for materials nobody in the guild took: the lowest
    value stacks a vendor buys, as many as the move needs. A player out of
    room sells its meat at the next vendor; it does not throw it away."""
    priced = sorted(
        (
            c
            for c in _room_materials(m, kept, book)
            if int(c.sell_price) > 0 and policy_allows(m, c)
        ),
        key=lambda c: (int(c.sell_price) * int(c.count), int(c.guid)),
    )[: max(1, int(need))]
    return _room_vendor_step(m, said, priced, cap, recent)


def _room_vendor_step(m, said, stacks, cap, recent=()):
    if not stacks:
        return None
    step = guildcorps.Step(
        m.name,
        ROOM_ACTION,
        len(stacks),
        "%s walks to a vendor to sell %d stack(s)" % (said, len(stacks)),
        rows=tuple(
            guildcorps.Row(
                "sell", "guid:%d" % int(c.guid), "", source_for(ROOM_ACTION, m.name)
            )
            for c in stacks
        ),
        walk=guildcorps.Row(
            "buy",
            "walk-to-vendor any%s" % _cap_word(cap),
            "",
            source_for(ROOM_ACTION + "-walk", m.name),
        ),
        sales=sale_notes(stacks),
    )
    return _sale_vendor_fallback(m, ROOM_ACTION, step, recent, cap)


def _room_mail(m, said, kept, crafters, master, cap):
    """The post step with no bar of stack size, counted as a make-room step."""
    mail, _why = _post_step(m, crafters or {}, master, kept, cap, bar=1)
    if mail is None:
        return None
    mail = _as_room(mail, m.name)
    return replace(mail, said="%s: %s" % (said, mail.said))


def _room_destroy(m, said, kept, book):
    """The destroy step: one material stack no vendor buys. A priced stack
    goes to `_room_material_sale`; the module refuses to destroy it."""
    stacks = sorted(
        (c for c in _room_materials(m, kept, book) if int(c.sell_price) <= 0),
        key=lambda c: (int(c.count), int(c.guid)),
    )[:1]
    if not stacks:
        return None
    return guildcorps.Step(
        m.name,
        ROOM_ACTION,
        len(stacks),
        "%s: destroys its lowest value stack" % said,
        rows=tuple(
            guildcorps.Row(
                "sell",
                "destroy guid:%d count:%d" % (int(c.guid), int(c.count)),
                "",
                source_for(ROOM_ACTION, m.name),
            )
            for c in stacks
        ),
    )


def _death_ground_zones(loop, avoid_zones) -> set:
    """The zones one member's death ground holds: those its formed loop left
    avoided (deathloop.avoided_zones) plus the listed loop's own zone."""
    zones = {int(z) for z in avoid_zones or () if z}
    if loop is not None and loop.zone:
        zones.add(int(loop.zone))
    return zones


def _crossing_hold(m, move, loop) -> str:
    """The hold note for a CROSS move back into the listed loop's map while
    the member itself stands in the loop's zone, or "". A crossing away, or
    one with no listed loop, is never held: the escapes still work."""
    if loop is None or int(move.to_map or -1) != int(loop.map_id):
        return ""
    if getattr(m, "zone_id", None) is None or int(m.zone_id) != int(loop.zone):
        return ""
    return "%s keeps dying in %s: no crossing back into it now" % (
        m.name,
        loop.place,
    )


def _spot_hold(m, move, zones, loop) -> str:
    """The hold note for a move whose objective spawn stands on the member's
    death ground, or "". The spot's own zone decides; where the geometry
    holds no zone id (the knight start map has none), a spot on the member's
    own map counts while the member itself stands in an avoided zone,
    because the member's live zone read is then the spot's own. A move with
    no spot (an abandon, an item-started take) walks nowhere, so no death
    ground holds it (#4469)."""
    if move.spot is None:
        return ""
    spot = _class_spot(move)
    zone = places.zone_id_at(spot.map_id, spot.x, spot.y)
    on_ground = zone in zones or (
        not zone
        and m.map_id is not None
        and int(spot.map_id) == int(m.map_id)
        and getattr(m, "zone_id", None) is not None
        and int(m.zone_id) in zones
    )
    if not on_ground:
        return ""
    # The spot's own zone: the listed loop can be in another one.
    held = int(zone or m.zone_id)
    place = (
        loop.place
        if loop is not None and int(loop.zone) == held
        else levelroute.zone_name(held, spot.map_id)
    )
    return (
        "%s keeps dying in %s, where %s stands: no walk to it while the deaths are fresh"
        % (
            m.name,
            place,
            move.why or "its class quest",
        )
    )


def _death_ground_hold(m, move, loop, avoid_zones=()) -> str:
    """The hold note for a class move whose objective stands on the member's
    death loop's ground, or "" when it does not.

    A death loop's zone is avoided for deathloop.AVOID_SECONDS after its
    newest death (#2591), whether or not the loop is still listed: the level
    walk avoids it (level_step), the quester takes no quest of it
    (questers.next_move) and the loop's own rung plans no quest in it while
    it is live (death_loop_first). The class rung had no such gate, and it is
    the rung that stands closest to the killing ground: a member whose chain
    quest's objective stands in the zone it keeps dying in was walked into
    that ground pass after pass (measured on the dev realm on 2026-12-07: a
    level-60 knight on the start map died 51 times in a week, 30 to the
    stable master at the stables its stuck chain quest's objective shares,
    while its pass kept writing walk rows there, #3047). A CROSS move into
    the avoided ground's map is held like a spot on it (_crossing_hold); a
    crossing away never is. The hold lifts when the deaths age out
    (AVOID_SECONDS), so the chain is probed again after, and a chain that can
    still progress keeps progressing.
    """
    zones = _death_ground_zones(loop, avoid_zones)
    if not zones:
        return ""
    if move.kind == classquest.CROSS:
        return _crossing_hold(m, move, loop)
    return _spot_hold(m, move, zones, loop)


def class_step(
    m,
    book,
    recent,
    cap,
    hunts=None,
    now=0.0,
    far=None,
    kept=None,
    crafters=None,
    master="",
    loop=None,
    avoid_zones=(),
    flights=(),
    *,
    yield_waits=False,
):
    """(step or None, what it does, a note): the member's next move toward a
    class quest it may do now, from classquest.next_move.

    Never at a roster family member (levelroute walks those) unless the caller
    names it as one of `plan`'s `family_members`, idle between runs, and then
    only a bounded take or hand-in (familyclass.holds); never while offline or
    fighting, and at most once per COOLDOWN_MINUTES. A hunt holds
    the member where it hunts (`doing` is set with no step): the member's own
    grind and loot strategies work the field, and nothing else is asked of it
    until the quest is complete and handed in. A hunt with no progress for
    classquest.HUNT_STALL_MINUTES is walked to another pack, and after
    MAX_REROLLS of those is given up for GIVE_UP_MINUTES and asked for in guild
    chat (classask.py), so a hunt never holds a member for ever. A quest that
    cannot be done solo is named in the note, so a member never waits in
    silence. A quest that has the member use an item on a creature or click a
    gameobject (classquest.USE) is a walk to the target and one `kind='quest'`
    row there, which the bridge follows by its answer (classuse.py); the same
    clock moves it to another target and gives it up. A walk whose way has
    killed the member (deadly_way_note) is not written: the blocker is named
    and the member goes about the rest of its work. A move whose objective
    stands on the member's death loop's ground is not written either
    (_death_ground_hold): every other rung already honors the loop's zone
    avoidance, and this one was the way a member was walked back into the
    ground it keeps dying in.

    With `yield_waits`, a travel or quest retry wait goes into the note so the
    caller can offer levelling. A hunt at its pack or bag-room work keeps its
    hold.
    """
    early = _class_early(m, book, recent)
    if early is not None:
        return early
    m = with_recent_takes(m, recent)
    move, blocked = _class_move(m, book, recent, hunts, now, cap)
    note = "; ".join(blocked)
    if move is not None:
        held = _death_ground_hold(m, move, loop, avoid_zones)
        if held:
            return None, "", _join(note, held)
    if move is None:
        bh = _banehollow_step(m, book, recent, cap)
        if bh is not None:
            step, doing, why = bh
            return step, doing, _join(note, why)
        return None, "", note
    if m.role == FAMILY and not m.class_trip:
        # A roster family member takes only a class step it can make in the gap
        # between two runs (familyclass.py, #2336), or a hand-in across the sea
        # in the wait after a missed quorum (_family_cross_step).
        if move.kind == classquest.CROSS and m.crossing_leave:
            step, held = _family_away_step(m, move, recent, book, cap)
            return step, step.said if step else "", _join(note, held) if held else note
        held = familyclass.holds(m, move, recent)
        if not held and move.spot is not None:
            if across_the_water(m, _class_spot(move)):
                held = familyclass.CROSSING_HOLD % m.name
        if held:
            return None, "", _join(note, held)
    step, doing, note = _class_move_step(
        m,
        move,
        note,
        book,
        recent,
        cap,
        hunts,
        now,
        far,
        kept,
        crafters,
        master,
        flights,
        yield_waits=yield_waits,
    )
    if step is not None:
        # The move rides on the step so the bridge can set the step executor's
        # orders beside the rows (steps.py, shadow mode).
        step = replace(step, move=move)
    return step, doing, note


def class_move_need(m, book, recent, now=0.0) -> str:
    """What the next class quest move of `m` asks for (headtrip.py): NONE, a STEP on
    the ground it stands on, or to SAIL to another continent. A move behind an orb
    or a wall is no trip. UNREAD for a member whose place is not read: an unread
    pass ends no trip."""
    if book is None or m.map_id is None or m.x is None or m.y is None:
        return headtrip.UNREAD
    move, _blocked = _class_move(with_recent_takes(m, recent), book, recent, None, now)
    if move is None or move.kind in (classquest.ISLE_ORB, classquest.BLOCKED):
        return headtrip.NONE
    return headtrip.SAIL if move.kind == classquest.CROSS else headtrip.STEP


def class_trip_hold(m, book, recent, loop=None, avoid_zones=()) -> str:
    """The death ground note (_spot_hold) a trip of `m` for its next class move
    would meet, or "". A crossing carries no spot, so its quest's own spawns on the
    far shore are asked for (classquest.next_work): one on open ground is enough."""
    move, _blocked = _class_move(with_recent_takes(m, recent), book, recent, None, 0.0)
    zones = _death_ground_zones(loop, avoid_zones)
    if move is None or not zones:
        return ""
    spots = [move.spot] if move.spot is not None else []
    if move.kind == classquest.CROSS:
        _kind, spawns, _use = classquest.next_work(book.quests[move.quest], m)
        spots = [s for s in spawns if int(s.map_id) == int(move.to_map)]
    notes = [_spot_hold(m, replace(move, spot=s), zones, loop) for s in spots]
    return notes[0] if notes and all(notes) else ""


def class_move_spot(m, book, recent, now=0.0):
    """The Spot class_step would walk `m` to, or None: the move chosen with the
    walls and avoids the walk uses (_class_move), read-only (no hunts clock). A
    caller that judges the ground of a walk reads this, not the plain next
    move."""
    m = with_recent_takes(m, recent)
    move, _blocked = _class_move(m, book, recent, None, now)
    if move is None or move.spot is None:
        return None
    return _class_spot(move)


def _class_bank_step(m, move, spot, cap):
    """Only withdraw here. A fresh inventory decides the next hand-in."""
    rows = tuple(
        guildcorps.Row(
            "bank", "withdraw guid:%d" % guid, "", source_for(classquest.ACTION, m.name)
        )
        for guid in m.quest_withdrawals[move.quest]
    )
    walk = guildcorps.Row(
        "job",
        spot.command + _cap_word(cap),
        "",
        source_for(classquest.ACTION + "-walk", m.name),
    )
    return guildcorps.Step(
        m.name,
        classquest.ACTION,
        move.quest,
        move.said,
        rows=rows,
        walk=walk,
        goal=spot.name,
    )


def _can_teleport_moonglade(m, spot, recent) -> bool:
    """Whether `m` may cast Teleport: Moonglade (18960) to reach `spot`: in the
    open (out of a run), online, alive, out of combat, knows 18960, `spot` is
    in Moonglade, > 500 yards away (or on another map), and not cooling."""
    if not _in_the_open(m):
        return False
    if not classquest.may_teleport_moonglade(m, spot):
        return False
    return not _cooling(m, classquest.MOONGLADE_ACTION, recent)


def _moonglade_cast_row(m):
    return guildcorps.Row(
        "cast",
        str(classquest.MOONGLADE_SPELL),
        "",
        source_for(classquest.MOONGLADE_ACTION, m.name),
    )


def _moonglade_teleport_step(m, move, spot):
    """A 1-row Teleport: Moonglade (18960) step; on the next pass the druid
    stands in Nighthaven (< 500 yards) and walks to `spot` normally."""
    said = "%s teleports to Moonglade (%s)" % (m.name, move.said)
    return guildcorps.Step(
        m.name,
        classquest.ACTION,
        int(move.quest),
        said,
        rows=(_moonglade_cast_row(m),),
        goal=spot.name,
    )


def _moonglade_cross_step(m, move, book, recent, cap, kept, crafters, master):
    """(step, doing, why) when a druid's CROSS move to map 1 targets a spot in
    Moonglade and it can cast Teleport: Moonglade (18960) instead of crossing
    by boat/zeppelin; None otherwise."""
    if move.kind != classquest.CROSS or int(move.to_map) != classquest.MOONGLADE_MAP:
        return None
    quest = book.quest(move.quest) if book is not None else None
    if quest is None:
        return None
    kind, spawns, use = classquest.next_work(quest, m)
    spots = spawns if use is not None else classquest.own_side(m, spawns)
    spot = next(
        (s for s in spots if classquest.in_moonglade(s.map_id, s.x, s.y)),
        None,
    )
    if spot is None or not (
        _in_the_open(m) and classquest.may_teleport_moonglade(m, spot)
    ):
        return None
    if _cooling(m, classquest.MOONGLADE_ACTION, recent):
        return None, move.said, "%s waits to cast Teleport: Moonglade" % m.name
    ashore = replace(move, kind=kind, spot=spot, use=use)
    full = class_room_step(m, ashore, book, recent, cap, kept, crafters, master)
    if full is not None:
        return full
    step = _moonglade_teleport_step(m, move, spot)
    return step, step.said, ""


def _class_move_step(
    m,
    move,
    note,
    book,
    recent,
    cap,
    hunts,
    now,
    far,
    kept,
    crafters,
    master,
    flights=(),
    *,
    yield_waits=False,
):
    """(step or None, what it does, note) for the move class_step chose."""

    def waiting(step, doing, why):
        if yield_waits and step is None and doing:
            return None, "", why or "class quest waits this pass: " + doing
        return step, doing, why

    if move.kind == classquest.ISLE_ORB:
        if not m.alive:
            return None, move.said, _held_note(m, 0)
        if class_crossing_cooling(m.name, recent):
            return waiting(None, move.said, note)
        # What the giver over there hands over needs a free slot. A full member
        # went, could not take the quest, came home and went again.
        quest = book.quest(move.quest)
        full = class_room_step(
            m,
            replace(move, kind=classquest.next_work(quest, m)[0]),
            book,
            recent,
            cap,
            kept,
            crafters,
            master,
        )
        if full is not None:
            step, doing, why = full
            return waiting(step, doing, _join(note, why))
        spot = _class_spot(move)
        held = _class_held(m, move, spot, cap, recent, hunts, now, far, book)
        if held is not None:
            return waiting(None, move.said, _join(note, held))
        walk = None
        if not _stands_at(m, move, spot):
            walk = guildcorps.Row(
                "job",
                spot.command + _cap_word(cap),
                "",
                source_for(classquest.CROSS_ACTION + "-walk", m.name),
            )
        step = guildcorps.Step(
            m.name,
            classquest.ACTION,
            int(move.quest),
            move.said,
            rows=(
                guildcorps.Row(
                    "quest", ISLE_CLICK, "", source_for(classquest.CROSS_ACTION, m.name)
                ),
                *_landing_rows(m, move, book, recent, cap),
            ),
            walk=walk,
            goal=spot.name,
        )
        return step, move.said, note
    mg_cross = _moonglade_cross_step(m, move, book, recent, cap, kept, crafters, master)
    if mg_cross is not None:
        step, doing, why = mg_cross
        return waiting(step, doing, _join(note, why))
    first = _no_walk_step(
        m,
        move,
        book,
        recent,
        cap,
        kept,
        crafters,
        master,
        hunts,
        now,
        far,
        flights,
    )
    if first is not None:
        step, doing, why = first
        if move.kind == classquest.CROSS:
            return waiting(step, doing, _join(note, why))
        return step, doing, _join(note, why)
    if move.kind == classquest.ABANDON:
        return waiting(*_abandon_step(m, move, recent, note))
    if move.kind == classquest.TAKE and move.spot is None:
        # A take with no giver to walk to is held like every other take: a dead
        # member, the walk backoff and the class cooldown (#2325).
        held = _class_held(m, move, None, cap, recent, hunts, now, far, book)
        if held is not None:
            return waiting(None, move.said, _join(note, held))
        return _item_take_step(m, move, note)
    fetch = move.kind == classquest.TURN_IN and m.quest_withdrawals.get(move.quest)
    if fetch and (move.spot is None or not _near(m, move.spot, cap)):
        return (
            None,
            "",
            _join(note, "%s has no banker in reach for %s" % (m.name, move.why)),
        )
    spot = _class_spot(move)
    if _in_the_open(m) and classquest.may_teleport_moonglade(m, spot):
        if _cooling(m, classquest.MOONGLADE_ACTION, recent):
            return waiting(
                None,
                move.said,
                _join(note, "%s waits to cast Teleport: Moonglade" % m.name),
            )
        step = _moonglade_teleport_step(m, move, spot)
        return step, step.said, note
    boat = class_boat_step(m, move, spot, recent, hunts, now)
    if boat is not None:
        step, said, why = boat
        return waiting(step, said, _join(note, why))
    # A pack tried without progress is left, so a member is "at" the next one
    # only within a pack's width, not the whole field's.
    tried = class_avoid(m, book, recent, hunts, now)[0].get(move.quest)
    reach = classquest.PACK_YARDS if tried else classquest.HUNT_REACH
    slots = getattr(hunts, "slots", None)
    arrived = move.kind == classquest.HUNT and _near(m, spot, reach)
    if arrived and slots is None:
        return None, move.said, note
    held = _class_held(m, move, spot, cap, recent, hunts, now, far, book)
    if held is not None:
        return waiting(None, move.said, _join(note, held))
    if move.kind == classquest.HUNT:
        sapta = _fire_sapta_recover_step(m, move, book, cap)
        if sapta is not None:
            step, doing, why = sapta
            return step, doing, _join(note, why)
        step, wait = _hunt_step(m, move, spot, book, cap, hunts, arrived)
        if step is None:
            if hunts:
                hunts.pause(m.name, move.quest, now)
            # It is already at the pack and can hunt using its own AI.
            return None, move.said, _join(note, wait)
        return step, move.said, note
    if move.kind == classquest.USE:
        return _use_step(m, move, spot, cap), move.said, note
    if fetch:
        return _class_bank_step(m, move, spot, cap), move.said, note
    walk, row = _quest_rows(m, move, spot, cap)
    step = guildcorps.Step(
        m.name,
        classquest.ACTION,
        int(move.quest),
        move.said,
        rows=(
            row,
            *_rows_after_take(m, move, book, cap, recent),
            *_rows_after_turnin(m, move),
        ),
        walk=walk,
        goal=spot.name,
    )
    return step, move.said, note


# A SPAWN ACROSS THE ISLAND'S SHORE IS REACHED BY THE BOAT (#2182). Teldrassil
# and the mainland are one map, so a member on the island whose class quest
# spot is on the mainland was planned the walk the module refuses as across the
# water, and asked again each class cool-down. The module's own island leg is a
# same-map ride to the Auberdine stop (classquest.ISLAND_BOAT_STOP); the member
# is planned that ride, on the crossing clock and walls it shares with every
# other crossing. A boat the module refused for good holds the walk, named, for
# classquest.CROSS_WALL_MINUTES. A member on the mainland is walked as before.
ISLAND_MAP = 1


def across_the_water(m, spot) -> bool:
    """Whether the member stands on the island and the spot on the mainland of
    the same map (weaponskill.ground_of); False when a place cannot be read."""
    if m.map_id is None or int(m.map_id) != ISLAND_MAP:
        return False
    if int(spot.map_id) != ISLAND_MAP:
        return False
    here = weaponskill.ground_of(m.map_id, m.x, m.y)
    there = weaponskill.ground_of(spot.map_id, spot.x, spot.y)
    return here != weaponskill.MAINLAND and there == weaponskill.MAINLAND


def class_boat_step(m, move, spot, recent, hunts=None, now=0.0):
    """(step or None, what it does, note) for a class move whose spot is across
    the island's shore from the member, None when it is not."""
    return island_boat_step(
        m,
        move,
        spot,
        recent,
        classquest.ACTION,
        classquest.CROSS_ACTION,
        class_crossing_cooling,
        hunts,
        now,
        hearth_cross=True,
    )


def _home_off_island(m):
    """True when the member's hearthstone is bound off the island (another map,
    or the mainland of the island's map), False when it is bound on the island,
    None when the bind cannot be read."""
    home_map = getattr(m, "home_map", None)
    home_x = getattr(m, "home_x", None)
    home_y = getattr(m, "home_y", None)
    if home_map is None or int(home_map) < 0 or home_x is None or home_y is None:
        return None
    ground = weaponskill.ground_of(home_map, home_x, home_y)
    return ground == weaponskill.MAINLAND


def island_hearth_step(m, recent):
    """The hearth home of an islander whose boat the module refused (#3957),
    or None: online and alive, its hearthstone bound off the island
    (_home_off_island) and not used inside the hearth cooldown."""
    if not (m.online and m.alive):
        return None
    if not _home_off_island(m):
        return None
    if _cooling(m, "hearth", recent):
        return None
    said = (
        "%s hearths home to map %d: the module sails no boat off the island for it"
        % (m.name, int(m.home_map))
    )
    return stone_step(m, said)


def island_boat_step(
    m,
    move,
    spot,
    recent,
    action,
    cross_action,
    cooling,
    hunts=None,
    now=0.0,
    *,
    hearth_cross=False,
):
    """class_boat_step for any caller: the ride row is sourced as `cross_action`
    and held by that caller's crossing clock `cooling`. The class quest and the
    quester (#2194) share this one step and this one hold.

    A WALLED BOAT IS LEFT BY THE HEARTHSTONE (#3957). Read on 2026-12-09: nine
    of 13 guild members on Teldrassil had their hearthstones bound off the
    island, and each was held on the module's boat refusal for six hours and
    asked the same boat again, for days. With `hearth_cross` (a caller whose
    `recent` carries the hearth rows, so the hearth cooldown is read), a
    walled member bound off the island hearths there instead
    (island_hearth_step). One bound on the island is held, named."""
    if not across_the_water(m, spot):
        return None
    if not m.alive:
        return None, move.said, _held_note(m, 0)
    wall = class_walls(m.name, recent).get(ISLAND_MAP)
    if wall:
        refused = (
            "%s: across the water; no boat step available (the module refused it: %s)"
            % (m.name, wall)
        )
        if hearth_cross:
            hearth = island_hearth_step(m, recent)
            if hearth is not None:
                return hearth, hearth.said, refused
        if hunts:
            hunts.pause(m.name, move.quest, now)
        if hearth_cross and _home_off_island(m) is False:
            refused += "; its hearthstone is bound on the island too"
        return None, "", refused
    if cooling(m.name, recent):
        if hunts:
            hunts.pause(m.name, move.quest, now)
        return None, move.said, ""
    step = guildcorps.Step(
        m.name,
        action,
        int(move.quest),
        move.said,
        rows=(
            guildcorps.Row(
                "job",
                classquest.ride_command(ISLAND_MAP, *classquest.ISLAND_BOAT_STOP),
                "",
                source_for(cross_action, m.name),
            ),
        ),
        goal="the Rut'theran boat",
    )
    return step, move.said, ""


def _class_held(m, move, spot, cap, recent, hunts, now, far, book=None):
    """The note for a member a class quest walk is held back from, or None when
    the walk may start. Held back: a dead member (the module refuses "character
    is dead"), a member the realm refused for a far walk wall (its backoff), the
    class cooldown, and a far walk with no slot left. None of these is the
    hunt's fault, so the first, second and last restart its stall clock."""
    wait = class_walk_backoff(m.name, recent)
    if not m.alive or wait:
        if hunts:
            hunts.pause(m.name, move.quest, now)
        return _held_note(m, wait)
    rest = resting_entries(m.name, recent, book)
    note = _respawn_note(m, move, spot, rest, hunts, now)
    if note:
        return note
    # A refusal of a creature that is resting is no action taken: it does not
    # hold the member back from another dropper.
    acted = [r for r in recent or () if not (r.entry in rest and r.name == m.name)]
    if _cooling(m, classquest.ACTION, acted) and not follows_a_take(m, acted):
        return ""
    if spot is None:
        # No walk to make (an item-started take), so no far walk slot to hold.
        return None
    return _slot_note(m, move, spot, cap, hunts, now, far)


# A WAY THAT KILLS IS A BLOCKER, NOT A WALK (2026-10-09). The death hold of
# refused_marks reached the hunt's packs only (classquest.marked_places names
# objective spawns), and with every pack held the oldest is asked again after
# classquest.SPAWN_RETRY_MINUTES (classquest.roll_oldest), so a giver, an ender,
# a use target or a hunt's only spawn was walked to again however often the way
# killed the member. In a day on the dev realm 83 of the 97 class quest walks
# that ended "died on the way to the spawn" were walks to a giver or an ender, a
# level 13 druid dying 14 times between Teldrassil and Moonglade, and Cave's
# warlocks died on the way to Surena Caledon in Elwynn Forest, the one spawn of
# their hunt (a level 22 from Dun Morogh by Searing Gorge and Burning Steppes).
# The far walk follows the module's own path over the ground, which the bridge
# does not choose, so a way through ground far above the member cannot be
# steered around from here: it is held for as long as deadly_ways says and named
# in the plan's notes, and the member goes about the rest of its work.
DEADLY_WAY_MOVES = frozenset(
    {classquest.TAKE, classquest.TURN_IN, classquest.USE, classquest.HUNT}
)


def deadly_way_note(m, move, recent) -> str:
    """The blocker sentence for a class move whose walk to a giver, an ender, a
    creature it uses an item on or a pack it hunts has killed the member
    (deadly_ways), "" when it has not, when the spot is a gameobject (whose walk
    names no creature spawn) or when the member stands within
    classquest.HUNT_REACH of it, where no far walk is left to make."""
    if move.kind not in DEADLY_WAY_MOVES or move.spot is None:
        return ""
    spot = _class_spot(move)
    if spot.kind != "creature" or _near(m, spot, classquest.HUNT_REACH):
        return ""
    found = deadly_ways(m.name, recent).get(int(spot.spawn))
    if found is None:
        return ""
    deaths, newest = found
    return (
        "%s died %d times on the way to %s for %s: its way crosses ground above "
        "level %d that the walk cannot avoid, so no walk there for %d more "
        "minute(s)"
        % (
            m.name,
            deaths,
            spot.name or "its target",
            move.why or "its " + classquest.MARK,
            int(m.level),
            classquest.DEATH_BACKOFF_MINUTES - newest,
        )
    )


# A class step that follows a take is not held by the class cooldown, for this
# many minutes after the take (2026-10-09). The step after a take (a StartItem
# used, or the chest a use's item comes from) is made at once or the knight
# wanders off: Brug took The Emblazoned Runeblade at 10:06 and stood near the
# forge, then waited out the ten-minute cooldown and the fifteen-minute cycle
# and was fighting on the ground when the sword step came.
FOLLOW_UP_MINUTES = 30


# The pass after a take comes this soon, not a cycle (900 s) later.
FOLLOW_UP_SECONDS = 90.0


# Early passes between two full cycles, however many chain rows go through.
FOLLOW_UPS_PER_CYCLE = 3


def is_take_row(command) -> bool:
    """Whether a corps row is a `take quest:<id>`."""
    return re.match(r"take quest:\d+\b", str(command or "")) is not None


# A TAKE OR A HAND-IN IS WRITTEN ONLY WITH ITS GIVER IN REACH (#3150). The
# module takes or hands in a quest only with a creature or object of the
# quest's relations within SPAWN_WALK_ARRIVE_YARDS (20) of the member, and a
# refusal for no giver in reach counts toward questers.FAILS_BEFORE_BROKEN. A
# walk whose own result puts the member past that reach is not an arrival for
# a quest row (`quest_walk_short`). A giver on a path can walk out of reach
# between the walk's arrival and the row, so a quest row refused for a giver
# out of reach walks to it QUEST_ROW_REWALKS more time(s) and asks again (the
# walk follows the living creature).
QUEST_ROW_REACH_YARDS = 20.0
QUEST_ROW_REWALKS = 1
OUT_OF_REACH_REFUSALS = frozenset(
    {
        "no giver of that quest in reach",
        "no taker of that quest in reach",
        "no object that gives that quest in reach",
        "no object that takes that quest in reach",
    }
)


def is_reach_row(command) -> bool:
    """Whether a row is a `take quest:` or `turnin quest:`, which the module
    answers only with the quest's giver or taker in reach."""
    return re.match(r"(take|turnin) quest:\d+\b", str(command or "")) is not None


def waits_for_focus(command) -> bool:
    """Whether a row uses an item at a spell focus a script summons, which may
    come a moment later (classquest.waits_for_focus)."""
    found = re.match(r"use-item-here item:(\d+)\b", str(command or ""))
    return found is not None and classquest.waits_for_focus(int(found.group(1)))


def quest_walk_short(step, answer) -> bool:
    """Whether a step's walk arrived, by its own result, farther from its goal
    than a take or hand-in reaches, and the step's first row is one. An arrival
    that says no yards is trusted."""
    if not step.rows or not is_reach_row(step.rows[0].command):
        return False
    yards = getattr(answer, "yards", None)
    return (
        answer.state == guildroute.ARRIVED
        and yards is not None
        and float(yards) > QUEST_ROW_REACH_YARDS
    )


def out_of_reach_refusal(answer) -> bool:
    """Whether a quest row's answer is the module's refusal for no giver or
    taker in reach."""
    if not isinstance(answer, dict):
        return False
    try:
        body = json.loads(answer.get("result") or "{}")
    except (TypeError, ValueError):
        return False
    return isinstance(body, dict) and body.get("reason") in OUT_OF_REACH_REFUSALS


def is_chain_row(command) -> bool:
    """Whether a class quest row moves a chain on at once: a take (its item is
    used next) or an abandon (the quest is taken again next)."""
    return re.match(r"(take|abandon) quest:\d+\b", str(command or "")) is not None


def follows_a_take(m, recent) -> bool:
    """Whether the member's newest class row is a take or an abandon that went
    through, so the step after it (the use, the retake, the next walk) is not
    held by the class cooldown."""
    mine = [
        r
        for r in recent or ()
        if r.name == m.name and r.action == classquest.ACTION and not r.walk
    ]
    if not mine:
        return False
    newest = min(mine, key=lambda r: r.age_minutes)
    moved = newest.taken > 0 or (
        newest.abandoned > 0 and newest.status not in TRAIN_FAILED
    )
    return moved and int(newest.age_minutes) < FOLLOW_UP_MINUTES


def _respawn_note(m, move, spot, rest, hunts, now) -> str:
    """The note for a member that waits in place for a creature to respawn
    (resting_entries), "" when it does not: no hunt row and no walk, and the
    wait is not counted against the hunt clock."""
    if move.kind != classquest.HUNT or move.spot is None:
        return ""
    slow = rest.get(int(move.spot.entry), 0)
    if not slow:
        return ""
    if hunts:
        hunts.pause(m.name, move.quest, now)
    return "%s waits %d more minute(s) for %s to respawn" % (
        m.name,
        slow,
        spot.name or "its target",
    )


def _slot_note(m, move, spot, cap, hunts, now, far):
    """The note for a far walk with no slot left, None when the walk may start."""
    walks = move.kind != classquest.USE or not _use_in_reach(m, move, spot)
    if move.kind == classquest.HUNT and _near(m, spot, classhunt.HUNT_NEAR):
        walks = False
    if far is None or not walks or not _far_class_walk(m, spot, cap):
        return None
    if far.take(m.name):
        return None
    if hunts:
        hunts.pause(m.name, move.quest, now)
    return "%s waits for a far walk slot on the realm" % m.name


def _join(*parts) -> str:
    return "; ".join(p for p in parts if p)


def _held_note(m, wait) -> str:
    if not m.alive:
        return "%s is dead and is walked nowhere" % m.name
    return "%s waits %d more minute(s) after its last walk was refused" % (
        m.name,
        wait,
    )


def _fire_sapta_recover_step(m, move, book, cap):
    """Recover a replacement Fire Sapta (6636) from Telf Joolam (5900) via
    repeatable quest 1464 before hunting Minor Manifestation of Fire (5893).

    1464 is repeatable, so `1464 in m.quests_done` never blocks recovery.
    Returns (step, doing, note) when recovery is needed, or None otherwise.
    """
    if (
        int(move.quest) != classquest.CALL_OF_FIRE_QUEST
        or move.spot is None
        or int(move.spot.entry) != classquest.FIRE_MANIFESTATION_ENTRY
        or classquest.FIRE_SAPTA_SPELL in m.auras
        or m.count(classquest.FIRE_SAPTA_ITEM) > 0
    ):
        return None
    if m.free_slots is not None and int(m.free_slots) < 1:
        return (
            None,
            "",
            "%s waits for 1 free bag slot for Fire Sapta" % m.name,
        )
    quest = book.quest(classquest.CALL_OF_FIRE_QUEST) if book is not None else None
    starters = quest.starters if quest is not None else ()
    giver = next(
        (
            s
            for s in starters
            if int(s.map_id) == 1 and int(s.entry) == classquest.FIRE_SAPTA_GIVER_ENTRY
        ),
        next((s for s in starters if int(s.map_id) == 1), None),
    )
    if giver is None:
        return None
    walk = guildcorps.Row(
        "job",
        "walk-to-spawn creature:%d%s" % (int(giver.guid), _cap_word(cap)),
        "",
        source_for(classquest.ACTION + "-walk", m.name),
    )
    rows = []
    if int((m.quest_log or {}).get(classquest.FIRE_SAPTA_QUEST, 0)) == 0:
        rows.append(
            guildcorps.Row(
                "quest",
                "take quest:%d" % classquest.FIRE_SAPTA_QUEST,
                "",
                source_for(classquest.ACTION, m.name),
            )
        )
    rows.append(
        guildcorps.Row(
            "quest",
            "turnin quest:%d" % classquest.FIRE_SAPTA_QUEST,
            "",
            source_for(classquest.ACTION, m.name),
        )
    )
    said = "%s gets a Fire Sapta from %s (quest %d) for Call of Fire" % (
        m.name,
        giver.name or "Telf Joolam",
        classquest.FIRE_SAPTA_QUEST,
    )
    step = guildcorps.Step(
        m.name,
        classquest.ACTION,
        classquest.CALL_OF_FIRE_QUEST,
        said,
        rows=tuple(rows),
        walk=walk,
        goal=giver.name or "Telf Joolam",
    )
    return step, said, ""


def _hunt_step(m, move, spot, book, cap, hunts, arrived):
    """(step, note) for a member's hunt. With a hunt slot free, the step is the
    walk to the pack and then the `hunt-spawn` row for the creature there
    (classhunt.py), no walk for a member already at it; with none left, the walk
    alone (today's hunt) for a member not yet there, and no step with a note for
    one that is. With no hunt verb (`slots` None) the walk alone, as it was."""
    slots = getattr(hunts, "slots", None)
    walk_only = _spot_step(m, spot, classquest.ACTION, cap, move.said)
    if slots is None:
        return walk_only, ""
    quest = book.quests.get(int(move.quest)) if book is not None else None
    row = (
        classhunt.command(
            classquest.remaining(quest, m),
            move.spot.entry,
            m.count,
            getattr(hunts, "items", True),
        )
        if quest is not None
        else ""
    )
    if not row or not slots.take(m.name):
        if arrived:
            return None, "%s waits for a hunt slot on the realm" % m.name
        return walk_only, ""
    walk = None
    if not _near(m, spot, classhunt.HUNT_NEAR):
        walk = guildcorps.Row(
            "job",
            spot.command + _cap_word(cap),
            "",
            source_for(classquest.ACTION + "-walk", m.name),
        )
    rows = []
    if (
        int(move.quest) == classquest.CALL_OF_FIRE_QUEST
        and int(move.spot.entry) == classquest.FIRE_MANIFESTATION_ENTRY
        and classquest.FIRE_SAPTA_SPELL not in m.auras
    ):
        rows.append(
            guildcorps.Row(
                "quest",
                "%s item:%d" % (classquest.USE_HERE, classquest.FIRE_SAPTA_ITEM),
                "",
                source_for(classquest.ACTION, m.name),
            )
        )
    rows.append(guildcorps.Row("job", row, "", source_for(classquest.ACTION, m.name)))
    step = guildcorps.Step(
        m.name,
        classquest.ACTION,
        int(move.quest),
        move.said,
        rows=tuple(rows),
        walk=walk,
        goal=spot.name,
        spot=spot,
    )
    return step, ""


def _abandon_step(m, move, recent, note):
    """The one quest row that drops a quest to take it again, unless this
    member dropped that quest lately (classquest.drop_hold_minutes)."""
    for r in recent or ():
        if (
            r.name == m.name
            and r.abandoned == int(move.quest)
            and int(r.age_minutes) < classquest.drop_hold_minutes(move)
        ):
            return None, move.said, _join(note, "%s was dropped lately" % move.quest)
        # THE StartItem A TAKE HANDS OVER IS NOT IN THE SAVED BAGS FOR A WHILE
        # (2026-10-08). The bridge reads bags from the database, which trails the
        # live game, so a quest taken lately is not judged by the saved bags.
        # (The case that raised it, Brug's Battle-worn Sword for The Emblazoned
        # Runeblade, was no StartItem: the take never gave it, 2026-10-09, and
        # the planner now sends him to the chest that holds it instead.)
        if (
            r.name == m.name
            and r.taken == int(move.quest)
            and int(r.age_minutes) < classquest.TAKE_SETTLE_MINUTES
        ):
            return (
                None,
                move.said,
                _join(
                    note,
                    "%s was taken lately; its item may not be saved yet" % move.quest,
                ),
            )
    step = guildcorps.Step(
        m.name,
        classquest.ACTION,
        int(move.quest),
        move.said,
        rows=(
            guildcorps.Row(
                "quest",
                "abandon quest:%d" % int(move.quest),
                "",
                source_for(classquest.ACTION, m.name),
            ),
        ),
        goal=m.name,
    )
    return step, move.said, note


def _item_take_step(m, move, note):
    """The one quest row that takes a quest an item starts (wow-overseer#2297):
    the member carries the item, so there is no giver to walk to. The module
    takes it when the member carries the item whose StartQuest it is
    (mod-overseer take quest: for an item-started quest)."""
    step = guildcorps.Step(
        m.name,
        classquest.ACTION,
        int(move.quest),
        move.said,
        rows=(
            guildcorps.Row(
                "quest",
                "take quest:%d" % int(move.quest),
                "",
                source_for(classquest.ACTION, m.name),
            ),
        ),
        goal=m.name,
    )
    return step, move.said, note


def _use_in_reach(m, move, spot) -> bool:
    if move.use.verb == classquest.USE_HERE and spot.kind == "creature" and spot.near:
        # Use the walk's 3D radius at a scripted stand; the focus is offset
        # from the marker, so the ordinary four-yard skip could miss it.
        return _stands_at(m, move, spot)
    return _near(m, spot, classquest.USE_NEAR)


def _stands_at(m, move, spot) -> bool:
    """Whether the member already stands inside the walk's own radius of the
    spot, height counted: a member one floor below it does not."""
    z = move.spot.z
    return (
        m.z is not None
        and z is not None
        and _near(m, spot, spot.near)
        and math.dist((m.x, m.y, m.z), (spot.x, spot.y, z)) <= spot.near
    )


def _use_step(m, move, spot, cap):
    """The walk to the target and the quest row that uses the item or object
    there (classquest.USE_ITEM, USE_OBJECT). A member already beside the target
    writes the row with no walk, unless the use calls a spirit: the walk back is
    what holds the member there until it rises (Bridge._hear_the_spirit)."""
    row = guildcorps.Row(
        "quest",
        classquest.use_command(move.use, move.spot),
        "",
        source_for(classquest.ACTION, m.name),
    )
    walk = None
    calls = move.use.verb == classquest.USE_HERE and move.use.quest
    if calls or not _use_in_reach(m, move, spot):
        walk = guildcorps.Row(
            "job",
            spot.command + _cap_word(cap),
            "",
            source_for(classquest.ACTION + "-walk", m.name),
        )
    return guildcorps.Step(
        m.name,
        classquest.ACTION,
        int(move.quest),
        move.said,
        rows=(row, *_rows_after_talk(m, move, cap)),
        walk=walk,
        goal=spot.name,
    )


# PVP FOR UPGRADES (#589). A member whose next upgrade is PvP gear
# (pvpgear.plan_aims) queues its battleground, waits in the queue, plays, and
# walks to the vendor once its honor covers the price. Queue rows are cheap and
# a battleground wants a team, so PvP has its own allowance per guild per pass.
PVP_STEPS_PER_GUILD = 10


# A WALK TO A PVP VENDOR THAT FAILED IS NOT ASKED AGAIN AT ONCE. On wow-dev on
# 2026-10-05 Ahgeathou, a level 21 Alliance member in Mulgore with the honor
# for Protector's Sword, was sent to Illiyana Moonblaze 3,965 yards off across
# ground the other side guards: the walk died at 07:24, the next stopped
# getting nearer, and the one after was "refused by the budget: 2 per bot per
# 3600s (#633)", because the PvP cooldown asks again every QUEUE_MINUTES. Each
# failed walk in a row (newest first, until one that did not fail) doubles the
# wait from the module's far-walk budget window, up to the trainer walks' cap.
PVP_WALK_BACKOFF_MINUTES = 60
# Refusals that say nothing of the road to an honor vendor (#2425): the member
# was in the air, or the realm had no far walk free. The step asks up to eleven
# times until the landing, and each one had doubled the wait.
UNJUDGED_WALK_REASONS = frozenset(
    {guildroute.WALK_IN_FLIGHT_REASON, classquest.REALM_FULL_REASON}
)


def _honor_walks(name, recent, action) -> list:
    """This member's walk rows to an honor vendor for `action`, without the
    ones refused before the road was judged (UNJUDGED_WALK_REASONS)."""
    return [
        r
        for r in recent or ()
        if r.name == name
        and r.action == action
        and r.walk
        and not (
            r.status in TRAIN_FAILED
            and (r.refusal or r.reason) in UNJUDGED_WALK_REASONS
        )
    ]


def pvp_walk_cooldown(name, recent, action=pvpgear.ACTION) -> int:
    """Minutes to wait after this member's failed walks to an honor vendor for
    `action`, 0 when its newest such walk did not fail."""
    rows = sorted(_honor_walks(name, recent, action), key=lambda r: int(r.age_minutes))
    failed = 0
    for r in rows:
        if r.status not in TRAIN_FAILED:
            break
        failed += 1
    if not failed:
        return 0
    return min(PVP_WALK_BACKOFF_MINUTES * 2 ** (failed - 1), TRAIN_BACKOFF_CAP_MINUTES)


def _walk_cooling(name, recent, action=pvpgear.ACTION) -> bool:
    minutes = pvp_walk_cooldown(name, recent, action)
    return any(int(r.age_minutes) < minutes for r in _honor_walks(name, recent, action))


def _pvp_cross_step(m, aim, move, recent):
    """The step for a CROSS move (#603): one `cross-to-map map:<id>` row, no
    walk (the module walks to the berth and rides), or None while the
    member's last crossing is young (crossing_cooling) or it is dead."""
    if not m.alive or crossing_cooling(m.name, recent):
        return None
    return guildcorps.Step(
        m.name,
        pvpgear.ACTION,
        aim.entry,
        move.said,
        rows=(
            guildcorps.Row(
                "job",
                classquest.cross_command(move.to_map),
                "",
                source_for(pvpgear.CROSS_ACTION, m.name),
            ),
        ),
        goal=classquest.CONTINENTS.get(int(move.to_map), ""),
    )


def pvp_step(m, aim, move, cap, kept=None, recent=()):
    """The step for a PvP move: the queue row, the crossing to the vendor's
    continent, or the walk to the vendor that stocks the item and the honor
    buy, after selling junk for room."""
    if move.kind == pvpgear.CROSS:
        return _pvp_cross_step(m, aim, move, recent)
    if move.kind == pvpgear.QUEUE:
        return guildcorps.Step(
            m.name,
            pvpgear.ACTION,
            aim.entry,
            move.said,
            rows=(
                guildcorps.Row(
                    "guild", pvpgear.queue_command(aim), "", source_for("pvp", m.name)
                ),
            ),
        )
    if move.kind == pvpgear.BUY:
        return guildcorps.Step(
            m.name,
            pvpgear.ACTION,
            aim.entry,
            move.said,
            rows=junk_sales(m, kept)
            + (
                guildcorps.Row(
                    "buy", pvpgear.buy_command(aim), "", source_for("pvp", m.name)
                ),
            ),
            walk=guildcorps.Row(
                "buy",
                "walk-to-vendor item:%d%s" % (aim.entry, _cap_word(cap)),
                "",
                source_for("pvp-walk", m.name),
            ),
            goal=aim.vendor,
            sales=junk_notes(m, kept),
        )
    return None


def _pvp_room(m, aim, recent, cap, kept, book, crafters, master):
    """(step, doing, held) for an honor buy with no bag slot (#1455): the
    make-room step, or no step and the reason the walk waits as `doing`. The
    member is never held for it: full bags with nothing to part with have no
    timeout, so only the walk waits."""
    if not m.alive:
        return None, "", False
    step, note = _buy_room(
        m, pvpgear.ACTION, aim.item, recent, cap, kept, book, crafters, master
    )
    return step, (aim.line + ": " + step.said) if step else note, False


def queue_leave_row(name, aim):
    """The row that takes a member out of its battleground queue. It asks for
    no walk, so the PvP pass writes it beside whatever step the member is on."""
    return guildcorps.Row(
        "guild", pvpgear.leave_command(aim), "", source_for("pvp", name)
    )


def _pvp_first(
    m,
    pvp,
    recent,
    cap,
    kept=None,
    pet_wanted=False,
    book=None,
    crafters=None,
    master="",
):
    """(step, doing, held): a member playing PvP for an upgrade.

    A hunter with a pet walk due (`pet_wanted`, pet_due) queues for no
    battleground and buys nothing with honor: its first pet comes first. It
    is not held, so it goes about its other jobs until the pet step's next
    pass. Inside a battleground or a queue that has not lapsed it stays held.

    Inside a battleground or waiting in its queue the member is HELD: it does
    nothing else this pass. A queue accepted past WAITING_MINUTES is asked
    again and the member stays held (Move.holds). A cohort still short (GATHERING) or cooling after
    a leave queues nobody and the member goes about its ordinary job. A queue or a buy whose last row failed inside the
    PvP cooldown waits it out doing its ordinary job, and so does a buy whose
    walks to the vendor failed, for pvp_walk_cooldown. A bought item still in
    the bags is the equip drive's, and the member goes about its job. A buy with no bag slot for the item (buy_room_short) makes room first; with no
    room step it returns no step, not held, and `doing` the reason, which
    _member_step keeps as a note while the member goes about its job.
    """
    if not pvp or not m.eligible or not m.online:
        return None, "", False
    aim, move = pvp
    if move.kind in (pvpgear.INSIDE, pvpgear.WAITING):
        return None, aim.line + ": " + move.said, True
    if move.kind not in (pvpgear.QUEUE, pvpgear.BUY, pvpgear.CROSS) or m.in_combat:
        return None, "", False
    if pet_wanted:
        return None, "", False
    if _cooling(m, pvpgear.ACTION, recent):
        return None, "", False
    if move.kind == pvpgear.BUY and _walk_cooling(m.name, recent):
        return None, "", False
    if move.kind == pvpgear.BUY and buy_room_short(m, pvpgear.ACTION, recent):
        return _pvp_room(m, aim, recent, cap, kept, book, crafters, master)
    step = pvp_step(m, aim, move, cap, kept, recent)
    return step, (aim.line + ": " + move.said) if step else "", move.keeps


def last_gear_failed(name, recent) -> bool:
    """Whether this member's newest gear row (walk or buy) failed."""
    rows = [r for r in recent or () if r.name == name and r.action == "gear"]
    if not rows:
        return False
    newest = min(rows, key=lambda r: int(r.age_minutes))
    return newest.status in TRAIN_FAILED


# A death knight standing on the ground below Acherus cannot walk up to its giver
# (266 yards of height), and a hearthstone is a player's way home to the inn it
# is bound at, in Acherus (2026-10-08). After this many walks to a giver that
# stopped getting nearer within STRANDED_WALK_WINDOW_MINUTES, it asks for the
# hearth recall: the stone's own spell, for a knight that has lost the stone.
STRANDED_STALLED_WALKS = 2
STRANDED_WALK_WINDOW_MINUTES = 240


def _class_early(m, book, recent):
    """The result of class_step when it is settled before any move is read: a
    member that cannot be given a move now (nothing, no note), or a stranded
    death knight's hearth recall. None when the move is to be read."""
    # The recall is asked even in a fight (2026-10-08): a knight stranded on the
    # ground fights almost without a pause, the module refuses the cast for the
    # fight at no cost, and the ask that lands is the one in a gap.
    recall = stranded_recall_step(m, recent, book) if book is not None else None
    if recall is not None:
        return recall, recall.said, ""
    if not _class_ready(m, book):
        return None, "", ""
    # A class quest that keeps failing yields to levelling (class_yield).
    yielded = class_yield(m, recent)
    if yielded:
        return None, "", yielded
    return None


def _recalled_lately(m, recent) -> bool:
    """Whether a hearth of this member went through inside the hearth cooldown.
    A refused or failed one does not count: the stone's hour of cooldown is
    spent only by a cast, and a recall refused for a fight (2026-10-08) must be
    asked again at once."""
    minutes = COOLDOWN_MINUTES.get("hearth", 60)
    return any(
        r.name == m.name
        and r.action == "hearth"
        and (
            (r.status not in TRAIN_FAILED and int(r.age_minutes) < minutes)
            or _stoneless_recall_held(r)
        )
        for r in recent or ()
    )


# A RECALL WITHOUT A STONE IS NOT ASKED AGAIN FOR HOURS. The module refuses a
# `hearth recall` from a character that carries no hearthstone and says it is
# retryable, but only an innkeeper hands out a new stone, and nothing in the
# recall step goes to one. Asking again on every pass was the same refusal: three
# death knights were refused 99, 53 and 25 times in a day.
NO_STONE_WORDS = "without the stone"
NO_STONE_BACKOFF_MINUTES = 6 * 60


def _stoneless_recall_held(r) -> bool:
    """Whether this refused hearth row is a recall refused for the missing stone
    and still younger than NO_STONE_BACKOFF_MINUTES."""
    return (
        r.status in TRAIN_FAILED
        and NO_STONE_WORDS in (r.reason or r.refusal or "")
        and int(r.age_minutes) < NO_STONE_BACKOFF_MINUTES
    )


# How far below the spawn of its next class move a death knight stands before
# it is stranded. Acherus floats about 250 yards over the ground; its decks lie
# within 50 yards of each other.
ACHERUS_HEIGHT_GAP = 150.0


def below_its_giver(m, book) -> bool:
    """Whether a death knight stands far below the spawn of its next class move
    on the same map (2026-10-09). Brug fell off Acherus within 20 minutes of each
    recall and then fought on the ground without a pause, so no class walk was
    asked and no stalled walk was counted: the stall rule never fired again."""
    if book is None or m.z is None:
        return False
    move, _blocked = classquest.next_move(book, m)
    spot = getattr(move, "spot", None)
    z = getattr(spot, "z", None)
    if z is None or getattr(spot, "map_id", None) != m.map_id:
        return False
    return float(z) - float(m.z) > ACHERUS_HEIGHT_GAP


def stranded_recall_step(m, recent, book=None):
    """The hearth recall step for a death knight stranded in its starting zone,
    after repeated stalled walks or when it stands far below its next giver, or
    None. Held by the hearth cooldown."""
    if not (
        int(m.class_id) == classquest.DEATH_KNIGHT
        and m.map_id == classquest.DEATH_KNIGHT_START_MAP
        and m.online
        and m.alive
    ):
        return None
    stalled = [
        r
        for r in recent or ()
        if r.name == m.name
        and r.action == classquest.ACTION
        and r.walk
        and r.reason == STALLED_WALK_REASON
        and int(r.age_minutes) < STRANDED_WALK_WINDOW_MINUTES
    ]
    if _recalled_lately(m, recent):
        return None
    if len(stalled) < STRANDED_STALLED_WALKS and not below_its_giver(m, book):
        return None
    return guildcorps.Step(
        m.name,
        "hearth",
        0,
        "%s hearths home to Acherus: its walks to a giver there stopped getting nearer"
        % m.name,
        rows=(guildcorps.Row("hearth", "recall", "", source_for("hearth", m.name)),),
    )


# A CLASS STEP THAT KEEPS FAILING LETS THE LEVEL WALK GO FIRST (2026-10-09). On
# the dev realm 19 guild members stood for 36 minutes and more in starting
# zones below their level, 13 of them held on a class quest step that kept
# failing: in a day 451 class quest walks ended in error against 145 that
# arrived, and a level 23 member in Tirisfal Glades clicked the same gameobject
# 8 times in 6 hours to no effect. The class step is the first rung of
# _member_step, so the walk out of the outgrown zone (level_step) never ran for
# them. The operator's rule stands (every member does its class quests first),
# with this bound: after CLASS_STALL_ROWS class quest rows in a row that failed,
# inside CLASS_STALL_WINDOW_MINUTES (the stranded knight's window), the class
# step is held for CLASS_STALL_HOLD_MINUTES after the newest of them, and the
# member's level walk may go ahead of it meanwhile. The hold is as long as the
# level walk's own cooldown: while the class step keeps failing the member
# takes one level walk per cooldown and its class step is asked in between,
# and once a class row goes through or the hold runs out, the class step is
# first again.
#
# A FAILING CLASS QUEST YIELDS TO LEVELLING (2026-10-10, the operator's rule: a
# mandatory class quest that keeps failing must yield to levelling until it can
# move). The hold above only let a level walk out of an outgrown zone go first.
# Diggo, a level 14 Cave hunter in Teldrassil, had no such walk to make, so for
# 68 hours at his level his Taming the Beast step kept him ("the creature is
# dead", "no such target within reach on this map") and no other job was asked
# of him; in 24 hours 43 guild members had three or more class rows fail. While
# the hold lasts the class step now steps aside altogether (class_yield): the
# member's stood-still hearth, food, gear, post, level walk and ordinary job
# run, and its own AI levels. The hold is CLASS_STALL_HOLD_MINUTES after the
# newest failure, then the class step tries again. The window is long enough to
# keep the failed run in view across the hold, so a retry that fails once more
# yields again at once rather than after three more failures.
#
# WHAT COUNTS. A row that failed (TRAIN_FAILED) counts, a walk that ended in a
# death among them. A refusal the module calls retryable (a far walk wall, a
# fight, another verb's hold, a dead character) says nothing about the quest
# and is passed over, and so is a walk that arrived: reaching a giver is no
# progress until the take goes through. A row that went through (a take, a
# hand-in, a use the module spent), took a quest or made a kill ends the run.
CLASS_STALL_ROWS = 3
CLASS_STALL_WINDOW_MINUTES = 12 * 60
CLASS_STALL_HOLD_MINUTES = 3 * 60


def class_stall_hold(name, recent) -> tuple:
    """(minutes left of the hold, failed rows in the run) for a member whose
    newest class quest rows failed CLASS_STALL_ROWS times or more in a row
    inside CLASS_STALL_WINDOW_MINUTES; (0, failed) when they did not or the
    hold has run out."""
    failed = _failed_run(_telling_class_rows(name, recent))
    if len(failed) < CLASS_STALL_ROWS:
        return 0, len(failed)
    return max(0, CLASS_STALL_HOLD_MINUTES - int(failed[0].age_minutes)), len(failed)


def _telling_class_rows(name, recent) -> list:
    """The member's class quest rows inside CLASS_STALL_WINDOW_MINUTES that say
    something about the quest, newest first: no retryable refusal, nothing
    written before classquest.TRIED_EPOCH."""
    return sorted(
        (
            r
            for r in recent or ()
            if r.name == name
            and r.action == classquest.ACTION
            and int(r.age_minutes) < CLASS_STALL_WINDOW_MINUTES
            and not (r.refusal and r.retryable)
            and not _before_epoch(r)
        ),
        key=lambda r: int(r.age_minutes),
    )


def _failed_run(rows) -> list:
    """The failed rows at the head of `rows` (newest first), up to the first
    that made progress. A walk that arrived is passed over."""
    failed = []
    for r in rows:
        moved = bool(r.kills or r.taken)
        if r.status in TRAIN_FAILED and not moved:
            failed.append(r)
        elif moved or not r.walk:
            break
    return failed


def class_yield(m, recent) -> str:
    """The note for a member whose class step yields to levelling
    (class_stall_hold), or "" when it does not."""
    left, failed = class_stall_hold(m.name, recent)
    if not left:
        return ""
    return (
        "%s's class quest step failed %d times in a row without progress; it "
        "steps aside for %d more minute(s) of levelling, then tries again"
        % (m.name, failed, left)
    )


def stalled_level_first(m, leveling, recent, cap, room=True):
    """(step, what it does, note) of the level walk for a member whose class
    step is held for failing (class_stall_hold), or None: no hold, no level
    walk left to the guild this pass (`room`, a LevelRoom: a crossing is
    started against the crossing allowance, a walk against the walks'), or
    no walk to make (level_step). A member held on its level crossing (level_cross_step) stays
    held, with no class row written over the crossing."""
    if not room or leveling is None:
        return None
    if int(m.level or 0) >= guildlevel.LEVEL_CAP and m.role == RAIDER:
        return None
    left, failed = class_stall_hold(m.name, recent)
    if not left:
        return None
    step, doing, _note = level_step(m, leveling, recent, cap)
    if step is None and not doing:
        return None
    if step is not None and not _room_for(room, step):
        return None
    note = (
        "%s's class quest step failed %d times in a row without progress; its "
        "level walk goes first for %d more minute(s)" % (m.name, failed, left)
    )
    return step, doing, note


def hearth_step(m):
    """The member uses its hearthstone, a player's own way home.

    A GEAR WALK THAT CANNOT START IS A MEMBER STANDING SOMEWHERE NO STEP
    LEAVES. On wow-dev on 2026-10-03, after the walk legs learned to follow
    the navmesh, every guild vendor walk was still refused at its first leg:
    the members stood on a mountain top above Northshire (z 274 where the
    valley is 80), on the Darnassus terraces, on a Durotar ledge for hours,
    or on the Exodar's island where no far walk goes. Their inn is in a town
    with vendors and walkable streets, so the next gear walk starts there.
    None when it is bound where it stands (stone_step).
    """
    return stone_step(
        m, "%s hearths home: its last walk to a vendor could not start" % m.name
    )


# A MEMBER THAT CANNOT LEAVE A SPOT HEARTHS HOME (2026-10-10). Highlights, a
# level 7 Blood Elf of Bonkers, stood at one point in Eversong Woods for 10.8
# hours played at her level while her own AI gave up 119 walks "stuck when moving
# far" from that point; Diggo, Dug and Totta of Cave stood the same way. No step
# reached them: no job was left, no zone was outgrown and the pass read no
# position history (standstill.py). A player whose character will not move uses
# the hearthstone, and its own AI starts again at the inn.
def _still_minutes_for(m) -> int:
    """How long a member stands before its hearth. A seat levelling first is
    left to its dungeon asks with no step, so it stands waiting for a party by
    design: it waits longer, and a stuck one is still got moving."""
    if levelling_first(m):
        return standstill.SEAT_STILL_MINUTES
    return standstill.STILL_MINUTES


def _hearth_guards_pass(m, still_for, recent, leveling) -> bool:
    """All conditions that must hold before a stood-still member may hearth.

    A member hearths only when online, alive and out of combat, below the level
    cap or capped with a home its hearth may land in (_capped_home_fits), in
    the open (not an instance), not on a roster family, not following a
    leader, and with no recent non-hearth errand younger than its stand
    minutes that the module did not refuse.

    Bad or missing member data fails closed: no hearth, no crash.
    """
    try:
        minutes = int(still_for or 0)
        if not (m.online and m.alive and not m.in_combat):
            return False
        if int(m.level) >= guildlevel.LEVEL_CAP and not _capped_home_fits(m, leveling):
            return False
        if m.name in getattr(leveling, "roster", ()):
            return False
        if getattr(m, "follows", False):
            return False
        if not _in_the_open(m):
            return False
    except (TypeError, ValueError, AttributeError):
        return False
    return not _asked_while_still(m.name, minutes, recent)


def _asked_while_still(name, minutes, recent) -> bool:
    """Whether a guild job row younger than the stand asked something of the
    member, which holds its stood-still hearth.

    Its own hearth is held by the hearthstone's cooldown, not by the stand: a
    hearth refused for a cast or a fight is asked again an hour on. A row the
    module refused asked nothing of the member (#4431): Dakk's class walk was
    refused within a second every pass and held his hearth for 7 hours. A row
    that ran, or is not answered yet, still holds it."""
    return any(
        r.name == name
        and r.action != "hearth"
        and not r.refusal
        and int(r.age_minutes) < minutes
        for r in recent or ()
    )


# A CAPPED MEMBER HEARTHS WHERE ITS HOME FITS IT (#4431). The hearth refused
# every member at the cap, so 11 of the 25 members that stood still for hours
# on 2026-12-21 had no way off their spot (Thog, 60, in Dun Morogh for 7
# hours). The danger in a capped hearth is a home in a levelling hub the member
# has outgrown, among elites of its own level (#3501): inn_step rebinds such a
# member first, and the hearth waits for it. A home that cannot be judged (the
# level world or the home unread) keeps the old refusal.
def _capped_home_fits(m, world) -> bool:
    """Whether a member at the level cap may hearth: its home is read, the
    level world's bands for its side are read, and the home is no levelling
    hub it has outgrown (guildlevel.hub_home_outgrown)."""
    bands = (getattr(world, "bands", None) or {}).get(guildlevel.side_of(m.race))
    if not bands:
        return False
    home = guildlevel.home_zone_of(
        m.home_map,
        getattr(m, "home_x", None),
        getattr(m, "home_y", None),
        m.home_zone,
    )
    if home is None:
        return False
    return not guildlevel.hub_home_outgrown(m.level, home, bands)


def _stood_still_due(m, still_for, recent, leveling, classes):
    """(minutes stood, cause) when a stood-still member is due its hearth by
    the stand, the guards, the cooldown and the cause, or None."""
    minutes = int(still_for or 0)
    if minutes < _still_minutes_for(m):
        return None
    if not _hearth_guards_pass(m, still_for, recent, leveling):
        return None
    if _cooling(m, "hearth", recent):
        return None
    cause = standstill.classify(m, classes)
    if cause != "no job offered" and minutes < standstill.SEAT_STILL_MINUTES:
        return None
    return minutes, cause


# A HEARTH WHERE THE MEMBER IS BOUND MOVES IT NOWHERE (#4431). The module
# refuses the cast before the packet when the member stands within its
# HEARTH_ARRIVED_YARDS of its bind on the same map (HearthWouldMoveNobody,
# "home is where the character already stands"), so no hour of cooldown is
# spent to travel zero yards; its answer is to walk away or bind elsewhere.
# The stood-still hearth asked it anyway, once an hour, of members standing at
# their inns, and in each pass it was planned the no-op hearth took the
# member's step from the rungs below it (a class step, a bag room step). The
# planner reads the module's distance first and asks no such hearth. The
# module compares in three dimensions; the member's home height is not read
# here, so this compares the map plane, which is never longer: a member
# standing within 40 yards across the plane but far above or below its bind is
# asked no hearth the module would cast, which is the rarer and cheaper miss.
HEARTH_HOME_YARDS = hearthcast.HEARTH_ARRIVED_YARDS


def hearth_lands_where_it_stands(m) -> bool:
    """Whether the member stands within HEARTH_HOME_YARDS of its bind on the
    bind's map. An unread position or home is False: the module does not refuse
    on an unread reading either."""
    return hearthcast.lands_where_it_stands(
        (m.map_id, m.x, m.y, None),
        (
            getattr(m, "home_map", None),
            getattr(m, "home_x", None),
            getattr(m, "home_y", None),
            None,
        ),
    )


# EVERY RUNG THAT USES THE STONE BUILDS ITS STEP HERE (#4431). The test above
# stood on the stood-still hearth alone, so the death loop's hearth, the hearth
# after a failed vendor walk and the island's hearth still wrote the cast the
# module refuses, and each took the member's pass from the rung below it. With
# None each falls through to the answer it gives when its hearth is cooling.
def stone_step(m, said, onward=()):
    """The step in which a member uses its own hearthstone, then makes the
    `onward` walk rows, or None when it is bound where it stands
    (hearth_lands_where_it_stands) or off its raid's continent
    (hearth_leaves_raid)."""
    if hearth_lands_where_it_stands(m) or hearth_leaves_raid(m):
        return None
    row = guildcorps.Row("hearth", "use", "", source_for("hearth", m.name))
    return guildcorps.Step(m.name, "hearth", 0, said, rows=(row, *onward))


# NOBODY IDLES IN BLACKROCK MOUNTAIN (#2571). Measured from 254 magma deaths
# over seven days (x -7948.4..-7204.7, y -1324.3..-788.8) and the four
# Blackrock Mountain dungeon/raid doors in entrances.json (229/469, 230, 409),
# widened by ~50 yards while staying well clear of Flame Crest, Morgan's Vigil,
# and Thorium Point.
BLACKROCK_CRATER_MAP = 0
BLACKROCK_CRATER_X = (-8000.0, -7120.0)
BLACKROCK_CRATER_Y = (-1380.0, -740.0)
BLACKROCK_IDLE_MINUTES = 5
BLACKROCK_EVAC_LIMIT = 6
BLACKROCK_EVAC_ACTION = "blackrock-evac"
BLACKROCK_CAMP_HUB = {
    levelroute.HORDE: "burning",
    levelroute.ALLIANCE: "burning-a",
}


def in_blackrock_crater(map_id, x, y) -> bool:
    """True when (map_id, x, y) lies inside the open-world Blackrock Mountain
    crater box (including its dungeon/raid doors)."""
    if map_id is None or x is None or y is None:
        return False
    return (
        int(map_id) == BLACKROCK_CRATER_MAP
        and BLACKROCK_CRATER_X[0] <= float(x) <= BLACKROCK_CRATER_X[1]
        and BLACKROCK_CRATER_Y[0] <= float(y) <= BLACKROCK_CRATER_Y[1]
    )


def _has_open_order(name: str, recent) -> bool:
    """True when `name` has an in-flight overseer_command row in `recent`."""
    return any(
        r.name == name
        and r.status in IN_FLIGHT_STATUSES
        and int(r.age_minutes) < WALK_IN_FLIGHT_MINUTES
        for r in (recent or ())
    )


def track_blackrock_idle(
    since: dict,
    members,
    now: float,
    *,
    busy=(),
    recent=(),
    grouped=(),
    in_run=(),
    raid_active_guilds=(),
) -> dict:
    """Refresh the in-memory clock of when each idle guild character entered the
    Blackrock Mountain crater box without an order (#2571).

    The five-minute timer starts when a member is first seen inside the crater
    without an order, group, run, or live guild raid order; leaving the box or
    receiving any order clears its entry. Kept in memory so a deploy begins
    every timer anew.
    """
    prev = dict(since or {})
    busy_set = {str(n) for n in (busy or ())}
    grouped_set = {str(n) for n in (grouped or ())}
    run_set = {str(n) for n in (in_run or ())}
    raid_guilds = {str(g) for g in (raid_active_guilds or ())}
    out = {}
    for m in members or ():
        if (
            not m.online
            or not m.alive
            or m.in_combat
            or m.role == FAMILY
            or not in_blackrock_crater(m.map_id, m.x, m.y)
            or m.name in busy_set
            or m.name in grouped_set
            or m.name in run_set
            or (bool(m.guild) and m.guild in raid_guilds)
            or _has_open_order(m.name, recent)
        ):
            continue
        out[m.name] = prev.get(m.name, float(now))
    return out


def blackrock_idle_minutes(since: dict, now: float) -> dict:
    """name -> minutes spent idle inside Blackrock Mountain."""
    return {
        name: max(0.0, (float(now) - float(ts)) / 60.0)
        for name, ts in (since or {}).items()
    }


def _blackrock_camp_master(m, leveling):
    """Nearest side camp HubMaster (Flame Crest for Horde, Morgan's Vigil for
    Alliance) from `leveling.masters`, or None when unavailable."""
    if leveling is None:
        return None
    side = guildlevel.side_of(m.race)
    hub_key = BLACKROCK_CAMP_HUB.get(side)
    if not hub_key:
        return None
    return (getattr(leveling, "masters", None) or {}).get(hub_key)


def blackrock_idle_step(
    m,
    *,
    idle_minutes,
    recent=(),
    leveling=None,
    cap=guildroute.MAIL_RUN_YARDS,
    grouped=False,
    in_run=False,
    raid_active=False,
    busy=(),
):
    """Move an idle guild member out of Blackrock Mountain (#2571), or None.

    Prefers the member's own hearthstone when off cooldown and bound outside
    the crater; otherwise walks to the nearest camp of its side (Horde Flame
    Crest, Alliance Morgan's Vigil). Never touches roster family members,
    dead/fighting/offline members, members with an open order, grouped
    members, members in a run, or guilds with a live raid order.
    """
    if (
        not m.online
        or not m.alive
        or m.in_combat
        or m.role == FAMILY
        or m.attune is not None
        or grouped
        or in_run
        or raid_active
        or m.name in (busy or ())
        or (leveling is not None and m.name in (getattr(leveling, "roster", ()) or ()))
        or not in_blackrock_crater(m.map_id, m.x, m.y)
        or float(idle_minutes or 0.0) < BLACKROCK_IDLE_MINUTES
        or _has_open_order(m.name, recent)
        or _cooling(m, BLACKROCK_EVAC_ACTION, recent)
    ):
        return None

    home_outside = (
        m.home_map is not None
        and int(m.home_map) == BLACKROCK_CRATER_MAP
        and not in_blackrock_crater(m.home_map, m.home_x, m.home_y)
    )
    if home_outside and not _cooling(m, "hearth", recent):
        said = "%s: idle in Blackrock Mountain for %dm; hearthing out" % (
            m.name,
            int(idle_minutes),
        )
        hearth = stone_step(m, said)
        if hearth is not None:
            return hearth

    master = _blackrock_camp_master(m, leveling)
    if master is None:
        return None
    camp = (
        "Flame Crest"
        if guildlevel.side_of(m.race) == levelroute.HORDE
        else "Morgan's Vigil"
    )
    said = "%s: idle in Blackrock Mountain for %dm; walking to %s" % (
        m.name,
        int(idle_minutes),
        camp,
    )
    row = guildcorps.Row(
        "job",
        "walk-to-spawn creature:%d%s" % (int(master.spawn), _cap_word(cap)),
        "",
        source_for(BLACKROCK_EVAC_ACTION, m.name),
    )
    return guildcorps.Step(
        m.name, BLACKROCK_EVAC_ACTION, int(master.spawn), said, rows=(row,)
    )


def _class_quest_in_blackrock(m, book) -> bool:
    """True when `m` holds or owes a class quest whose objective spawns lie
    inside Blackrock Mountain."""
    if book is None:
        return False
    qids = {int(q) for q in (m.quest_log or ()) if int(q) in book.quests}
    owed = classquest.owed(book, m)
    if owed is not None and owed.quest in book.quests:
        qids.add(owed.quest)
    for qid in qids:
        quest = book.quests[qid]
        spawns = (
            *quest.starters,
            *quest.enders,
            *quest.fields,
            *quest.source_fields,
            *(s for u in quest.uses for s in u.spots),
        )
        if any(
            in_blackrock_crater(
                getattr(s, "map_id", None),
                getattr(s, "x", None),
                getattr(s, "y", None),
            )
            for s in spawns
        ):
            return True
    return False


def _evacuate_blackrock_idlers(inputs, state) -> None:
    """Evacuate up to BLACKROCK_EVAC_LIMIT idle guild members out of Blackrock
    Mountain after all active class-quest, attunement, raid-seat, and standing
    steps have been planned (#2571)."""
    idle_map = inputs.blackrock_idle or {}
    if not idle_map:
        return
    started = {step.holder for step in state.steps}
    family_names = (
        {m.name for m in inputs.family_candidates or ()}
        | {m.name for m in inputs.family_members}
        | (
            set(getattr(inputs.leveling, "roster", ()) or ())
            if inputs.leveling is not None
            else set()
        )
    )
    evacuated = 0
    for member in _all_plan_members(inputs):
        if evacuated >= BLACKROCK_EVAC_LIMIT:
            break
        if (
            member.name in started
            or member.name in family_names
            or member.name in state.class_holds
            or member.name in inputs.doors
            # Nobody can be said to stand in the mountain without a place read,
            # and the class quest look below sums distances from it.
            or member.x is None
            or member.y is None
            or _class_quest_in_blackrock(member, inputs.classes)
        ):
            continue
        minutes = idle_map.get(member.name)
        if not minutes:
            continue
        step = blackrock_idle_step(
            member,
            idle_minutes=minutes,
            recent=inputs.recent,
            leveling=inputs.leveling,
            cap=inputs.cap,
            grouped=member.name in inputs.grouped,
            in_run=member.name in inputs.in_run,
            raid_active=member.guild in inputs.raid_active_guilds,
            busy=state.busy,
        )
        if step is None:
            continue
        state.steps.append(step)
        state.busy.add(member.name)
        state.lines[member.name] = step.said
        started.add(member.name)
        evacuated += 1


# The longest reason the stuck list shows for one member.
STILL_REASON_CHARS = 200


def still_reasons(result, still) -> dict:
    """name -> why a member that has stood still for standstill.STILL_MINUTES
    got no step in the plan `result`: its class quest hold, else the plan's
    line for it. The stuck list said "no job offered" of them all (#4431). The
    member's own name is left out, so one cause reads the same for everybody
    it holds."""
    started = {step.holder for step in result.steps}
    out = {}
    for name, minutes in (still or {}).items():
        if int(minutes) < standstill.STILL_MINUTES or name in started:
            continue
        hold = str(result.class_holds.get(name) or "")
        said = "class quest: " + hold if hold else str(result.lines.get(name) or "")
        said = re.sub(r":%s\b" % re.escape(name), "", said)
        said = said.removeprefix(name).lstrip(": ")
        if said:
            out[name] = said[:STILL_REASON_CHARS]
    return out


def stood_at_home_note(m, still_for, recent, leveling=None, classes=None) -> str:
    """The note for a member the stood-still hearth would move, but that
    stands where its hearthstone is bound (hearth_lands_where_it_stands), or
    "" when that is not why it has no hearth."""
    due = _stood_still_due(m, still_for, recent, leveling, classes)
    if due is None or not hearth_lands_where_it_stands(m):
        return ""
    minutes, cause = due
    return (
        "%s gets no hearth: it has stood still for %d minutes (%s), but its "
        "hearthstone is bound where it stands, so a hearth would move it "
        "nowhere" % (m.name, minutes, cause)
    )


def stood_still_step(m, still_for, recent, leveling=None, classes=None):
    """The hearth of a member that has stood on one spot (standstill.track)
    for standstill.STILL_MINUTES with nothing asked of it, or None.

    Only a member online, alive and out of combat, below the level cap or
    capped with a home that fits it (_capped_home_fits), on a continent or in
    the starting lands (never inside an instance), that is no roster family
    member (levelroute walks those), with no guild job row the module did not
    refuse but its own hearth written for it while it stood, no hearth
    inside the hearth cooldown, and a bind it does not already stand at
    (hearth_lands_where_it_stands: the module refuses that hearth, and the
    rungs below run instead; stood_at_home_note names it).

    `classes` is the classquest.Book: classify uses it to tell a class-quest
    hold from an ordinary quest in the log.

    A member held by a cause other than "no job offered" keeps no hearth while
    its own rungs can still act, and this rung returns None so the rungs below
    run: a class-quest hold is a named hold, the bag floor's room step is a
    bounded escape, and fighting in place is already held by the in_combat
    guard. The stuck digest names the cause from the roster
    (apiv2.members.standstill_entry reads the same classifier). A member still
    on its spot after standstill.SEAT_STILL_MINUTES, the longest wait any pass
    gives a member by design, has had every rung's chance and hearths whatever
    its cause: the way out comes first and no pass is lost (_room_first's
    docstring has the why).
    """
    due = _stood_still_due(m, still_for, recent, leveling, classes)
    if due is None:
        return None
    minutes, cause = due
    return stone_step(
        m,
        "%s hearths home: it has stood within %d yards of one spot for %d minutes "
        "at level %d with nothing asked of it (%s)"
        % (m.name, int(standstill.STILL_YARDS), minutes, int(m.level), cause),
    )


def _in_the_open(m) -> bool:
    """On one of the two continents or in the starting lands of map 530."""
    if m.map_id is None:
        return False
    return int(m.map_id) in classic.CLASSIC_CONTINENTS or classic.is_starting_land(
        m.map_id, m.zone_id
    )


def gear_candidates(members, recent) -> list:
    """The members whose gear is read this pass: online, out of combat, placed,
    and off the gear cooldown.

    Natural or not. The natural reset gates what a member contributes, not
    where it shops (the same decision as level_step, #638). A member with no
    reset row that was gated here was never read, so it got no gear step and
    no line saying why.
    """
    return [
        m
        for m in members
        if m.online
        and not m.in_combat
        and m.map_id is not None
        and m.x is not None
        and m.y is not None
        and not _cooling(m, "gear", recent)
    ]


def _gear_first(m, offer, recent, cap, kept=None, book=None, crafters=None, master=""):
    """(step, doing, why not): a guild member short of gear walks to a vendor
    before any other job.

    Every early return says why, in one line, so a member that does not shop
    is never silent: offline, in combat, cooling down, not read this pass, or
    not short of anything it can buy. With no bag room for the buy it makes
    room through the existing bag-room step or holds the walk with the reason
    (buy_room_short, #4638).
    """
    if not m.online:
        return None, "", "%s waits for gear: it is offline" % m.name
    if m.in_combat:
        return None, "", "%s waits for gear: it is in combat" % m.name
    if _cooling(m, "gear", recent):
        if last_gear_failed(m.name, recent) and not _cooling(m, "hearth", recent):
            step = hearth_step(m)
            if step is not None:
                return step, step.said, ""
        return (
            None,
            "",
            "%s waits for gear: its last gear walk is cooling down" % m.name,
        )
    if not offer:
        return (
            None,
            "",
            (
                "%s waits for gear: its gear was not read this pass "
                "(not short, unplaced, or past the pass's reads)" % m.name
            ),
        )
    if m.alive and buy_room_short(m, "gear", recent):
        step, note = _buy_room(
            m, "gear", "gear", recent, cap, kept, book, crafters, master
        )
        if step is not None:
            return step, step.said, ""
        return None, "", note
    character, vendor_rows = offer
    step, why = gear_step(m, character, vendor_rows, cap, kept)
    if step is None:
        return None, "", why or "%s waits for gear: its gear is not short" % m.name
    return step, step.said, ""


def _plan_member(
    m,
    trades,
    fields,
    doors,
    pending,
    crafters,
    master,
    kept,
    recent,
    cap,
    crafting=False,
):
    if not m.eligible:
        if crafting:
            return _own_trade_step(m, fields.get(m.name), recent, cap)
        return None, "waits for its natural restart; nothing it holds is counted", ""
    if crafting:
        return _crafting_job(
            m, trades, fields, doors, pending, crafters, master, kept, recent, cap
        )
    return _member_job(
        m, trades, fields, doors, pending, crafters, master, kept, recent, cap
    )


def _last_arrived_sale_ages(recent) -> dict:
    """Newest ARRIVED sale row age (minutes) per member from `recent` (#1813).

    Refused/error/unchanged sale walks do not count as arrived, so a seat whose
    sale walk failed for combat, flight, or cap stays at the front of the queue.
    """
    last_sale = {}
    for row in recent or ():
        if row.action not in SALE_FALLBACK_ACTIONS:
            continue
        if row.status not in ARRIVED_STATUSES:
            continue
        age = max(0, int(row.age_minutes))
        last_sale[row.name] = min(age, last_sale.get(row.name, age))
    return last_sale


def _sale_turn_order(name: str, last_sale: dict) -> tuple:
    """Longest since the last ARRIVED sale trip first (never arrived first)."""
    if name not in last_sale:
        return (0, 0)
    return (1, -last_sale[name])


def _ordered_members(members, recent=()):
    order = {MAINTENANCE: 0, SUMMONER: 1, RAIDER: 2}
    last_sale = _last_arrived_sale_ages(recent)
    return sorted(
        members or (),
        key=lambda m: (
            order.get(m.role, 3),
            m.guild,
            _sale_turn_order(m.name, last_sale),
            m.name,
        ),
    )


def _member_job(m, trades, fields, doors, pending, crafters, master, kept, recent, cap):
    if m.role == MAINTENANCE:
        return _maintenance_step(m, trades, fields, crafters, master, kept, recent, cap)
    if m.role == SUMMONER:
        return _summoner_step(m, doors, pending, crafters, master, kept, recent, cap)
    trade, trade_note = _town_trades_step(
        m, trades, kept, recent, cap, crafters, master
    )
    if trade is not None:
        return trade, trade.said, ""
    step, doing, note = _shared_step(m, crafters, master, kept, recent, cap)
    return (
        step,
        doing or "levels toward the raid and raids when the guild does",
        _join(trade_note, note),
    )


# A RECALL IS ASKED AGAIN WITHIN ITS STEP (2026-10-08). A stranded knight fights
# almost without a pause and the Hearthstone cannot be cast in a fight: one ask
# per pass (a quarter hour apart) rarely met a gap. The step keeps asking every
# RECALL_ASK_SECONDS for up to RECALL_ATTEMPTS asks while the module's answer is
# one that the next moment may change.
RECALL_ATTEMPTS = 10
RECALL_ASK_SECONDS = 12.0
# "character is dead" asks again with the rest (#3844): the module answers the
# row Later for it — the corpse run ends on its own — and the ask that lands
# is the first one after the member is alive. The attempt cap bounds the
# asking; the death loop's escape bounds the asks across passes
# (DEAD_HEARTH_RETRIES).
RECALL_AGAIN_WORDS = (
    "in combat",
    "never started",
    "is moving",
    "already casting",
    "character is dead",
)


def hearth_asks_again(command) -> bool:
    """Whether a hearth row is asked again inside its step: the stranded
    knight's recall, and the hearth of a guild member (a death loop's way out
    among them), which a fight stops as often (#2152)."""
    return str(command or "").strip() in ("recall", "use")


# A MEMBER WHOSE FEET DO NOT STOP HAS NO GAP TO WAIT FOR (#3844): after this many
# "moving" in a row the asking ends, and the next pass asks again.
MOVING_IN_A_ROW = 3


# A HEARTH REFUSED AS MOVING IS ON ITS WAY (#3844). The worldserver holds the member
# for it, and the hold casts the stone itself some ten seconds later. No row says so:
# the next ask met "already casting", which was that cast, or a stone on cooldown
# reported as "moving", and the step let go of a member that was home, with the walk
# on still unwritten. So after such an answer the step waits this long, the hold, the
# cast and the landing, and reads where the member stands before it asks again. Such
# a member landed 27 to 30 seconds after its row; the snapshot follows a little later.
HOLD_CASTS_SECONDS = 40.0


def hold_casts(moving: int, detail) -> bool:
    """Whether the worldserver's hold is about to cast the refused hearth, or
    does: "moving", or "already casting" after a "moving" of the same step."""
    said = str(detail or "")
    return "is moving" in said or (moving > 0 and "already casting" in said)


def moving_run(count: int, detail) -> int:
    """`count` with this answer: one more "moving" in a row, or none."""
    return count + 1 if "is moving" in str(detail or "") else 0


def is_recall_row(command) -> bool:
    """Whether a corps row is the stranded knight's `hearth recall`."""
    return str(command or "").strip() == "recall"


def recall_again(status, detail) -> bool:
    """Whether the module's answer to a recall says to ask again at once: the
    knight was fighting or moving, the cast never started, or the member was
    dead and its corpse run ends on its own (#3844). A cast that went through
    ("applied"/"delivered") and every other refusal end the asking."""
    if str(status or "") in ("applied", "delivered"):
        return False
    text = str(detail or "")
    return any(word in text for word in RECALL_AGAIN_WORDS)


def _is_recall(step) -> bool:
    """Whether the step is a stranded knight's hearth recall."""
    rows = getattr(step, "rows", None) or ()
    return bool(rows) and rows[0].kind == "hearth" and rows[0].command == "recall"


def _is_loop_hearth(step) -> bool:
    """Whether the step is a death loop's hearth home (death_loop_hearth), asked
    in a fight because the module refuses it for the fight at no cost (#2152)."""
    rows = getattr(step, "rows", None) or ()
    return (
        getattr(step, "action", "") == "hearth"
        and LOOP_HEARTH_ERRAND in str(getattr(step, "said", ""))
        and bool(rows)
        and rows[0].kind == "hearth"
        and rows[0].command == "use"
    )


def _leaves_the_spot(step) -> bool:
    """Whether a step walks or crosses, which the module refuses in flight."""
    return step is not None and (bool(_step_walks(step)) or _rides_across(step))


def _waits_for_landing(step) -> bool:
    """Whether a member on a flight path starts this step and walks once it lands:
    a raid seat's planned sale (#3731).

    A member left to itself takes one long flight after another, and is on the
    ground for a few minutes between two. A pass that comes every few minutes
    found the same full seats in the air each time, and they sold nothing for
    hours."""
    return step.action == SEAT_SELL_ACTION and step.walk is not None


def _step_refusal(m, busy, started, per_guild, step=None, *, note_limit=None):
    if not m.online:
        return "%s is offline" % m.name
    # A recall is asked in a fight too (2026-10-08): the module refuses the cast
    # for the fight at no cost, and the ask that lands is the one in a gap. A
    # stranded knight fights almost without a pause.
    if m.in_combat and not (_is_recall(step) or _is_loop_hearth(step)):
        return "%s is in combat" % m.name
    if m.flying and _leaves_the_spot(step) and not _waits_for_landing(step):
        return "%s is on a flight path" % m.name
    if m.name in busy:
        return "%s %s" % (m.name, ON_ANOTHER_WALK)
    if started.get(m.guild, 0) >= int(per_guild):
        return "%s waits: %d guild job steps per guild per pass" % (
            m.name,
            int(per_guild if note_limit is None else note_limit),
        )
    return ""


# ---------------------------------------------------------------------------
# WHAT THE PAGE SAYS.

JOB_WORDS = {
    MAINTENANCE: "farms and gathers for the guild",
    SUMMONER: "summons at a door, and farms there between summons",
    RAIDER: "raids",
}


def _body(row) -> dict:
    result = row.get("result")
    try:
        body = json.loads(result) if isinstance(result, str) else (result or {})
    except (TypeError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def _sent_count(row) -> int:
    """Items a letter the world says it sent carried; 0 for anything else.

    DoMail's result names the attachment, `item.count` among it.
    """
    if str(row.get("status") or "") != "delivered":
        return 0
    body = _body(row)
    if body.get("outcome") != "sent":
        return 0
    item = body.get("item")
    try:
        return max(1, int((item or {}).get("count") or 1))
    except (TypeError, ValueError, AttributeError):
        return 1


def _sold_copper(row) -> int:
    """Copper a sale the world applied brought in; 0 for anything else.

    DoSell's result carries `gained`, the purse after less the purse before.
    """
    if str(row.get("status") or "") not in ("delivered", "applied"):
        return 0
    body = _body(row)
    try:
        gained = int(body.get("gained") or 0)
    except (TypeError, ValueError):
        gained = 0
    if gained > 0:
        return gained
    try:
        return max(0, int(body.get("money_after")) - int(body.get("money_before")))
    except (TypeError, ValueError):
        return 0


def contributions(rows) -> dict:
    """name -> {"letters", "items", "sold"} from this pass's post and sell rows.

    `rows` carry target_name, source, status and result. Only a letter the
    world says it sent counts, and only a sale it applied.
    """
    out = {}
    for row in rows or ():
        name = str(row.get("target_name") or "")
        action = action_of(row.get("source"))
        if not name or action not in ("post", "sell"):
            continue
        entry = out.setdefault(name, {"letters": 0, "items": 0, "sold": 0})
        if action == "post":
            count = _sent_count(row)
            if count:
                entry["letters"] += 1
                entry["items"] += count
        else:
            entry["sold"] += _sold_copper(row)
    return out


def page_doing(role, level, skills, known, eligible) -> str:
    """What a member does now, from what the page can read without a pass:
    its level, its gathering skills, whether it knows the ritual, and the
    natural gate. The bridge's pass says the same things in its log with the
    place named."""
    if not eligible:
        return "waits for its natural restart; nothing it holds is counted"
    level = _int(level)
    skills = skills or {}
    if role == MAINTENANCE:
        held = [
            "%s %d/%d" % (SKILL_NAMES[s], _int(skills[s][0]), _int(skills[s][1]))
            for s in GATHERING
            if s in skills and _int(skills[s][1]) > 0
        ]
        if held:
            return "gathers (%s)" % ", ".join(held)
        return "levels, and learns its gathering trades once it can pay a trainer"
    if role == SUMMONER:
        if level < RITUAL_LEVEL:
            return "levels toward Ritual of Summoning at %d (level %d)" % (
                RITUAL_LEVEL,
                level,
            )
        if RITUAL_OF_SUMMONING not in (known or ()):
            return "has the level for Ritual of Summoning and has not learned it at a warlock trainer"
        return "summons at its door, and farms near the meeting stone between summons"
    if role == RAIDER:
        return "levels toward the raid (level %d)" % level
    return ""


def job_line(role, doing, posted, dues) -> str:
    """One sentence for a member: its job, what it does now, what it gave."""
    head = JOB_WORDS.get(role, "")
    gave = []
    entry = dues or {}
    if int(entry.get("copper") or 0):
        gave.append("%s in dues" % _gold(entry["copper"]))
    posted = posted or {}
    if int(posted.get("letters") or 0):
        gave.append(
            "%d item(s) in %d letter(s)"
            % (int(posted["items"]), int(posted["letters"]))
        )
    if int(posted.get("sold") or 0):
        gave.append("sold %s of grey loot" % _gold(posted["sold"]))
    text = head
    if doing:
        text += (": " if text else "") + doing
    return text + "; gave " + (", ".join(gave) if gave else "nothing yet")


def _gold(copper) -> str:
    copper = int(copper or 0)
    if copper >= 10000:
        return "%dg" % (copper // 10000)
    if copper >= 100:
        return "%ds" % (copper // 100)
    return "%dc" % copper


ROLE_ORDER = (MAINTENANCE, SUMMONER, RAIDER)


def attach_jobs(lineup, doing, posted, dues, family=()) -> dict:
    """Every placed member outside the family gets `job` and `work`; the guild
    gets `given`, what each role gave in all.

    `doing` name -> what it does now (plan().lines, or `page_doing`);
    `posted` contributions(); `dues` guildwork.contributions(); `family` the
    roster names, whose own passes are not this job.
    """
    doing, posted, dues = doing or {}, posted or {}, dues or {}
    family = set(family or ())
    totals = {role: {"copper": 0, "items": 0, "sold": 0} for role in ROLE_ORDER}
    for member, role in _placed_jobs(lineup, family):
        _attach_job(member, role, doing, posted, dues, totals)
    lineup["given"] = {"by_role": totals, "said": _given_summary(totals)}
    return lineup


def _placed_jobs(lineup, family):
    for group in lineup.get("groups") or ():
        for member in group.get("members") or ():
            if member.get("name") not in family:
                yield member, RAIDER
    for member in lineup.get("maintenance") or ():
        yield member, MAINTENANCE
    for member in lineup.get("summoners") or ():
        yield member, SUMMONER


def _attach_job(member, role, doing, posted, dues, totals):
    name = member.get("name")
    member["job"] = role
    member["work"] = job_line(
        role, doing.get(name, ""), posted.get(name), dues.get(name)
    )
    total = totals[role]
    total["copper"] += int((dues.get(name) or {}).get("copper") or 0)
    total["items"] += int((posted.get(name) or {}).get("items") or 0)
    total["sold"] += int((posted.get(name) or {}).get("sold") or 0)


def _given_summary(totals):
    return "given: " + "; ".join(
        "%s %s in dues, %d item(s) posted, %s of grey loot sold"
        % (
            role,
            _gold(totals[role]["copper"]),
            totals[role]["items"],
            _gold(totals[role]["sold"]),
        )
        for role in ROLE_ORDER
    )


# ---------------------------------------------------------------------------
# ROWS INTO FACTS.


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def carried_from_rows(rows) -> dict:
    """guid of the owner -> tuple of Carried."""
    out = {}
    for row in rows or ():
        owner = _int(row.get("owner"))
        if not owner:
            continue
        out.setdefault(owner, []).append(
            Carried(
                guid=_int(row.get("item_guid")),
                entry=_int(row.get("entry")),
                count=_int(row.get("count"), 1),
                item_class=_int(row.get("class")),
                subclass=_int(row.get("subclass")),
                quality=_int(row.get("quality"), 1),
                sell_price=_int(row.get("sell_price")),
                name=str(row.get("item_name") or ""),
                item_level=_int(row.get("item_level")),
                required_level=_int(row.get("required_level")),
                inventory_type=_int(row.get("inventory_type")),
                allowable_class=_int(row.get("allowable_class"), -1),
                bound=bool(_int(row.get("bound"))),
                quest_needed=bool(_int(row.get("quest_needed"), 1)),
            )
        )
    return {k: tuple(v) for k, v in out.items()}


def recent_from_rows(rows, map_id_by_name: dict[str, int] | None = None) -> tuple:
    out = []
    for row in rows or ():
        action = action_of(row.get("source"))
        if not action:
            continue
        if action == POTION_LEAVE_ACTION:
            action = "hearth"
        name = str(row.get("target_name") or "")
        map_id = 0
        command = str(row.get("command") or "")
        trainer_walk = action in ("train", RIDING_ACTION) and command.startswith(
            "walk-to-trainer"
        )
        if trainer_walk:
            target_arg = row.get("target_arg")
            if target_arg is not None:
                try:
                    map_id = int(target_arg)
                except (ValueError, TypeError):
                    map_id = 0
        elif action in ("train", RIDING_ACTION) and map_id_by_name is not None:
            map_id = map_id_by_name.get(name, 0)
        refusal_info = _refusal_of(row)
        out.append(
            Recent(
                name=name,
                action=action.replace("-walk", ""),
                age_minutes=_int(row.get("age"), 10**6),
                status=str(row.get("status") or ""),
                command=command,
                result=str(row.get("result") or ""),
                skill_id=(_trainer_skill_id(command) if trainer_walk else None),
                walk=action.endswith("-walk"),
                reason=_reason_of(row),
                spawn=_spawn_of(command) or _int(row.get("vendor_spawn")),
                abandoned=_abandoned_of(command),
                taken=_taken_of(command, row.get("status")),
                live_quest_status=_live_quest_status_of(
                    command, refusal_info.get("refusal", ""), row.get("result")
                ),
                dest=_cross_dest_of(command),
                row_id=_int(row.get("id"), 0),
                map_id=map_id,
                walk_route=_walk_route(row.get("walk_route")),
                end_age=_int(row.get("end_age"), None),
                **_hunt_of(row),
                **refusal_info,
            )
        )
    return tuple(out)


def _walk_route(value) -> tuple[int, tuple, tuple] | None:
    """Read the module's far-walk map and two 3D points from the SQL projection."""
    if not value:
        return None
    try:
        map_id, origin, goal, far = json.loads(value)
        if type(map_id) is not int or far is not True:
            return None
        start, end = [tuple(float(point[a]) for a in "xyz") for point in (origin, goal)]
    except (TypeError, ValueError, KeyError):
        return None
    return (map_id, start, end) if all(map(math.isfinite, start + end)) else None


def with_recent_takes(m, recent):
    """The member with the quests it took inside TAKE_SETTLE_MINUTES, each one
    also in its quest log until the saved log has it.

    THE SAVED QUEST LOG TRAILS THE TAKE (2026-10-09). The realm saves a
    character every 15 minutes or so; Brug took The Emblazoned Runeblade at
    12:57 and the pass at 13:01 read a log without it and sent him to take it
    again, so the sword's use waited for a save while he wandered off. A quest
    dropped after its take is not put back."""
    mine = [r for r in recent or () if r.name == m.name]
    taken = frozenset(
        r.taken
        for r in mine
        if r.taken and int(r.age_minutes) < classquest.TAKE_SETTLE_MINUTES
    )
    live_rows = sorted(
        (
            r
            for r in mine
            if r.live_quest_status
            and int(r.age_minutes) < classquest.TAKE_SETTLE_MINUTES
        ),
        key=lambda r: (-int(r.age_minutes), int(r.row_id)),
    )
    if not taken and not live_rows:
        return m
    log = dict(m.quest_log or {})
    for quest in taken:
        if quest in log or quest in m.quests_done or _dropped_since_take(mine, quest):
            continue
        log[quest] = classquest.STATUS_INCOMPLETE
    for r in live_rows:
        quest = _take_quest_id(r.command)
        if (
            not quest
            or quest in m.quests_done
            or _dropped_since(mine, quest, int(r.age_minutes))
        ):
            continue
        log[quest] = int(r.live_quest_status)
    ages = {
        quest: min(int(r.age_minutes) for r in mine if r.taken == quest)
        for quest in taken
    }
    return replace(m, recently_taken=taken, take_minutes=ages, quest_log=log)


def _dropped_since(rows, quest, since_age: int) -> bool:
    """Whether a delivered abandon of `quest` is at least as new as `since_age`."""
    dropped = min(
        (
            int(r.age_minutes)
            for r in rows
            if r.abandoned == quest and r.status not in TRAIN_FAILED
        ),
        default=None,
    )
    return dropped is not None and dropped <= since_age


def _dropped_since_take(rows, quest) -> bool:
    """Whether the newest row that dropped `quest` is newer than its newest take."""
    took = min((int(r.age_minutes) for r in rows if r.taken == quest), default=None)
    return took is not None and _dropped_since(rows, quest, took)


def _take_quest_id(command) -> int:
    """The quest id of a `take quest:<id>` command, 0 for any other."""
    found = re.match(r"take quest:(\d+)\b", str(command or ""))
    return int(found.group(1)) if found else 0


def _taken_of(command, status) -> int:
    """The quest id of a `take quest:<id>` row that went through, 0 for any
    other row."""
    if str(status or "") in TRAIN_FAILED:
        return 0
    return _take_quest_id(command)


def _live_quest_status_of(command, refusal, result) -> int:
    """Live quest status reported by DoQuest on a duplicate-take refusal
    (questledger.ALREADY_IN_LOG): 1 (complete), 3 (incomplete), or 5 (failed).
    Falls back to STATUS_INCOMPLETE if the result JSON was truncated."""
    if refusal != questledger.ALREADY_IN_LOG or not _take_quest_id(command):
        return 0
    found = re.search(r'"status":(\d+)', str(result or ""))
    status = int(found.group(1)) if found else 0
    if status in (
        classquest.STATUS_COMPLETE,
        classquest.STATUS_INCOMPLETE,
        classquest.STATUS_FAILED,
    ):
        return status
    return classquest.STATUS_INCOMPLETE


def _abandoned_of(command) -> int:
    """The quest id of an `abandon quest:<id>` row, 0 for any other row."""
    found = re.match(r"abandon quest:(\d+)\b", str(command or ""))
    return int(found.group(1)) if found else 0


def _refusal_of(row) -> dict:
    """The module's refusal in a row's `result` ({"outcome":"refused","reason":
    "...","retryable":true,...}), read from the text so a result cut short in
    the read still gives its reason, which comes first. A crossing row says it
    as `"retry":true` (CrossResultJson), which is read the same way."""
    result = str(row.get("result") or "")
    if '"outcome":"refused"' not in result:
        return {}
    # The closing quote may be missing: the read keeps the head of `result`,
    # and a crossing's per-transport reason can run past it (#2994).
    found = re.search(r'"reason":"((?:[^"\\]|\\.)*)(?:"|$)', result)
    refusal = found.group(1) if found else ""
    raw_refusal = ""
    if "no trainer" in refusal.lower() and refusal != NO_TRAINER_ON_MAP_REFUSAL:
        log.warning(
            "trainer refusal text drift: %r (expected %r)",
            refusal,
            NO_TRAINER_ON_MAP_REFUSAL,
        )
        raw_refusal = refusal
    return {
        "refusal": refusal,
        "raw_refusal": raw_refusal,
        "retryable": '"retryable":true' in result or '"retry":true' in result,
    }


def _hunt_of(row) -> dict:
    """The entry, kills and loot of a `hunt-spawn creature:<entry>` row."""
    found = re.match(r"hunt-spawn creature:(\d+)\b", str(row.get("command") or ""))
    if not found:
        return {}
    result = str(row.get("result") or "")
    kills = re.search(r'"kills":(\d+)', result)
    loot = re.search(r'"loot_count":(\d+)', result)
    return {
        "entry": int(found.group(1)),
        "kills": int(kills.group(1)) if kills else 0,
        "loot": int(loot.group(1)) if loot else 0,
    }


def _reason_of(row) -> str:
    """The module's `reason` of a row's result, whatever the outcome."""
    found = re.search(r'"reason":"((?:[^"\\]|\\.)*)"', str(row.get("result") or ""))
    return found.group(1) if found else ""


def _spawn_of(command) -> int:
    """The spawn id of a `walk-to-spawn creature:<id>` command, else 0."""
    found = re.match(r"walk-to-spawn creature:(\d+)\b", str(command or ""))
    return int(found.group(1)) if found else 0


def _cross_dest_of(command) -> int:
    """The map id of a `cross-to-map map:<id>` or `ride-to-stop map:<id> ...`
    command, else 0."""
    found = re.match(
        r"(?:cross-to-map map:(\d+)(?: leave:\d+)?\s*$|ride-to-stop map:(\d+) )",
        str(command or ""),
    )
    return int(found.group(1) or found.group(2)) if found else 0


def _trainer_skill_id(command) -> int | None:
    """Read the skill line from a trainer walk, or None for legacy/malformed rows."""
    for token in str(command or "").split():
        if token.startswith("skill:"):
            value = token[len("skill:") :]
            return int(value) if value.isdecimal() else None
    return None


def spots_from_rows(rows, kind="gameobject") -> tuple:
    out = []
    for r in rows or ():
        try:
            out.append(
                Spot(
                    kind=kind,
                    spawn=int(r["guid"]),
                    map_id=int(r["map_id"]),
                    x=float(r["x"]),
                    y=float(r["y"]),
                    name=str(r.get("name") or ""),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return tuple(out)


# ALWAYS-ONLINE GUILD WATCH (#874). A member of an always-online guild holds a
# permanent lease, yet eight of them logged out between 14:18 and 14:25 on
# 2026-10-12 and nothing named why: the bridge only noticed afterwards, as "waits
# for gear: it is offline". The watch reads the characters table and logs one
# line per departure. The cause is a PROBABLE one: the bridge sees rows, not the
# worldserver's logout call, so the line names what the rows show.

# How far back a logout still counts as new: a few watch cycles.
LEAVE_LOOKBACK_SECONDS = 300


def new_departures(rows, seen, now):
    """(rows that left the world within LEAVE_LOOKBACK_SECONDS and are not in
    `seen`, the grown `seen`). A departure is keyed by guid and logout time, so
    a member that leaves twice is reported twice and a standing one once."""
    found = []
    grown = set(seen)
    for row in rows:
        key = (row["guid"], row["logout_time"])
        if row["online"] or key in grown:
            continue
        if now - int(row["logout_time"]) > LEAVE_LOOKBACK_SECONDS:
            continue
        grown.add(key)
        found.append(row)
    return found, grown


def leave_line(row, departed, online_on_account):
    """One log line naming the probable cause of `row`'s logout.

    `departed` is every departure of this pass; `online_on_account` maps an
    account to how many of its characters are online now.
    """
    who = "guild member %s (%s) left the world" % (row["name"], row["guild"])
    mates = [
        d["name"]
        for d in departed
        if d["name"] != row["name"] and d["logout_time"] == row["logout_time"]
    ]
    if mates:
        return (
            "%s: same second as %s, so a server-side pass logged them out together"
            % (
                who,
                ", ".join(mates),
            )
        )
    others = online_on_account.get(row["account"], 0)
    if others:
        return (
            "%s: %d other characters on its account are online, so a login or the "
            "bot rotation on that account may have replaced this session"
            % (who, others)
        )
    return (
        "%s: no other session on its account and no batch, so the cause is not in the rows"
        % who
    )
