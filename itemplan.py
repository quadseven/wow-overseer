"""One plan for every stack a guild member carries or banks (#1967).

WHY. Six passes each hold a piece of the answer and none sees the whole bag.
`bag_pressure.sellable` refuses any reagent, any stack a family trade uses,
anything above common and anything with no vendor price. `jev_keep` asks Jev
about the protected stacks one at a time, in shadow. `bankpolicy` files gear
for later and raid supplies. `clearance` routes gems and recipes. `disposition`
judges gear. `guildshare` feeds guildmates. Each says "not mine" to the rest,
so a stack nobody owns stays. Measured 2026-11-07 on the Zug family (level 54):
two members carried 67 and 60 items in 72 and 68 slots, held 28 of 28 bank
slots, and shared a guild bank tab that was 98 of 98 full. The sale pass saw 2
and 10 candidates of about 90 stacks. The dungeon run waits for 8 free slots.

THE QUESTION. For every stack, for every member: where should it be, and why.
One of KEEP_CARRY, BANK_PERSONAL, GUILD_BANK (a tab), GIVE (a family member),
AUCTION, SELL_VENDOR, DISENCHANT or DESTROY, each with a reason string, the
goal it serves and the rule that decided it.

MEASURED. `tools/itemplan_simulate.py` runs this over the 2026-11-07 dump of
both families (10 members, 1,299 rows). `docs/ITEM_PLAN.md` holds the table.

PURE. Rows in, a Plan out. No MySQL, no HTTP, no clock, no randomness. The
only imports are this repo's own tables (craft ladders, supplies, guild bank
tabs) so a recipe or tab change reaches this plan without a second copy.
`itemplan_shadow` runs it beside the economy pass (#1972).

THE ORDERED RULES. The first rule that claims a stack decides its options; the
allocation step then picks the first option that has room. Goals are ranked by
TIER, and inside a tier by vendor copper per slot, so "lowest value per slot
leaves first" is one fixed order, not a mood.

  R1  fail closed. A row with a binding or quality this module cannot read is
      kept. (`disposition`: every unknown resolves to KEEP.)
  R2  worn bags, keys and the hearthstone stay. Extends `bag_upgrade`. A
      carried bag bigger than a worn one stays to be swapped in; one no bigger
      than every worn bag is a spare. With no worn bag known (`Context.
      worn_bags` unread and none among the stacks) the bag is kept (#2274).
  R3  quest items. An open quest names the item: KEEP_CARRY. A quest log that
      was not read keeps every quest-class stack and never sells or destroys
      one. Darkmoon cards keep only an Ace or a card that meets the family's
      same-deck threshold; the rest list and fall back to vendor after two
      failures. Extends `bag_pressure.QUEST_NEEDED_SQL`.
  R4  the holder's equipped or about-to-wear gear (gear pass verdict).
  R5  a trade tool for a member who works the trade (`disposition.TOOL_TRADES`).
      A fishing pole is one in a family that fishes (`_rule_fishing_pole`).
  R6  Molten Core: raid supplies, their reagents, fire resistance gear go to
      the Raid Supplies tab, or stay banked with the member who crafts them.
      Extends `bankpolicy` rule 3 and `raidsupply.SUPPLIES`.
  R7  trade stock. A member's trade at its CURRENT skill range keeps the
      reagents of recipes still giving skill points, carried. The NEXT range
      keeps a smaller stock, banked. The family member who works the trade
      gets the surplus from the others (GIVE). Replaces
      `disposition.profession_keeps` and `material_keeps` for this plan.
  R8  gear for anybody in the family, by binding: soulbound gear belongs to its
      holder only; bind-on-equip gear goes to the sibling who will wear it.
      Rare and better for a later level goes to the Gear for Later tab.
      Extends `bankpolicy` rule 4 and `disposition.decide`.
  R9  recipes: reachable by a family member or guild crafter within the next
      skill range, kept or given; unreachable items list by their holder and
      fall back to vendor after two failures. Raid recipes stay in the guild.
      Extends `clearance`.
  R10 surplus materials: guild Materials tab, then vendor. Extends
      `clearance` and `guildshare.FEEDS`.
  R11 everything else with a vendor price: AUCTION when a price beats the
      vendor by `AUCTION_BEATS_VENDOR_BY`, else SELL_VENDOR.
  R12 no price, no use: DESTROY, and only then, after bank and give.
      An unread auction history leaves every other route as it is and
      refuses that destroy.

THE SAFE LINE (requirement 5). DESTROY needs a vendor price of 0, no market
price, quality 2 or less, no binding that someone could use and no claimant.
An unread history, or a price read that failed outright, refuses destroy
for a stack that has no price. A stack that does have a price is unchanged.
Every SELL_VENDOR, DISENCHANT and DESTROY row is `irreversible` and
`refusable`: the executor may skip it and the next pass asks again. A stack
worth `CONFIRM_VALUE` copper or more, or of quality 3 or better, is marked
`confirm`: shadow shows it, a person or a later rollout step releases it.

CAPACITY. A member has `BAG_FLOOR` free slots to protect (the town-first guard
and dungeon admission need 8) plus `BAG_MARGIN`. Eviction starts when free
carried slots fall under `TRIGGER_FREE` and stops at `TARGET_FREE`. That gap
is the hysteresis: a stack evicted at 9 free is not pulled back at 10.

NO FLIP-FLOP. Decisions depend only on the stack, the member and the world
facts, never on random order. `Context.previous` carries last pass's routes:
a stack planned for a bank or the vendor is not pulled back to the bag by a
discretionary goal, a planned irreversible route changes only when a real need
appears, and an auction listing holds down to `AUCTION_HOLD_FACTOR` where it
needed `AUCTION_BEATS_VENDOR_BY` to start.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable, Mapping

import bag_pressure
import craft
import craft_rhythm
import craft_supply
import disposition
import guildbank
import guildshare
import lootpolicy
import raidsupply
import raidteams
import restsupply

log = logging.getLogger("wow-overseer.itemplan")

# ---------------------------------------------------------------------------
# Routes, goals, tiers.

KEEP_CARRY = "KEEP_CARRY"
BANK_PERSONAL = "BANK_PERSONAL"
GUILD_BANK = "GUILD_BANK"
GIVE = "GIVE"
BANKER = "BANKER"
AUCTION = "AUCTION"
SELL_VENDOR = "SELL_VENDOR"
DISENCHANT = "DISENCHANT"
DESTROY = "DESTROY"
ROUTES = (
    KEEP_CARRY,
    BANK_PERSONAL,
    GUILD_BANK,
    GIVE,
    BANKER,
    AUCTION,
    SELL_VENDOR,
    DISENCHANT,
    DESTROY,
)
IRREVERSIBLE = frozenset({SELL_VENDOR, DISENCHANT, DESTROY})
# The reason prefix of a stack that no destination had room for (#1973). The
# stack stays where it is; a reader of the log searches for this word.
NO_ROOM = "NO_ROOM"

# Goal -> tier. Higher is more protected. A stack's priority is (tier, vendor
# copper per slot); the lowest priority leaves a full bag first.
QUEST, EQUIPMENT, ATTUNEMENT, FAMILY_UPGRADE, TOOLS = (
    "quest",
    "equipment",
    "attunement",
    "family upgrade",
    "trade tools",
)
TRADE_NOW, RAID_NIGHT, CONSUMABLE, TRADE_NEXT, GEAR_LATER = (
    "trade skill-up now",
    "raid night",
    "run consumables",
    "trade skill-up next range",
    "gear for later",
)
BAG_ROOM, RECIPE, SURPLUS, ROOM = (
    "bag room",
    "recipe",
    "surplus to a better place",
    "bag room (no use)",
)
TIER = {
    QUEST: 100,
    EQUIPMENT: 90,
    ATTUNEMENT: 85,
    FAMILY_UPGRADE: 80,
    TOOLS: 75,
    TRADE_NOW: 70,
    RAID_NIGHT: 65,
    CONSUMABLE: 60,
    TRADE_NEXT: 50,
    GEAR_LATER: 40,
    BAG_ROOM: 38,
    RECIPE: 35,
    SURPLUS: 20,
    ROOM: 0,
}
# A discretionary carry (a tier under this) never pulls a banked stack back.
MANDATORY_TIER = TIER[TRADE_NOW]

# Item locations in the dump.
BACKPACK, CARRIED_BAG, BANK, BANK_BAG, WORN = (
    "backpack",
    "carried_bag",
    "bank",
    "bank_bag",
    "equipped_or_other",
)
CARRIED = frozenset({BACKPACK, CARRIED_BAG})
BANKED = frozenset({BANK, BANK_BAG})
_LOC_ORDER = {BACKPACK: 0, CARRIED_BAG: 1, BANK: 2, BANK_BAG: 3, WORN: 4}

# item_template.Bonding.
BIND_NONE, BIND_PICKUP, BIND_EQUIP, BIND_USE, BIND_QUEST = 0, 1, 2, 3, 4
_KNOWN_BINDS = frozenset({BIND_NONE, BIND_PICKUP, BIND_EQUIP, BIND_USE, BIND_QUEST})

# item_template.class.
C_CONSUMABLE, C_CONTAINER, C_WEAPON, C_GEM, C_ARMOR = 0, 1, 2, 3, 4
C_REAGENT, C_TRADE, C_RECIPE, C_QUEST, C_KEY, C_MISC = 5, 7, 9, 12, 13, 15
MISC_REAGENT = 1  # the subclass of C_MISC that holds most class reagents
HEARTHSTONE = 6948

# ---------------------------------------------------------------------------
# Conventions. Each is a judgment, named so a reader can move it.

BAG_FLOOR = 8  # free carried slots the town-first guard and dungeon admission need
BAG_MARGIN = 2
TRIGGER_FREE = BAG_FLOOR + BAG_MARGIN  # evict when free carried slots fall under this
TARGET_FREE = TRIGGER_FREE + 2  # ...and stop here (the hysteresis gap)
# The most extra free slots a crafter's incoming reagents can ask for (#2502);
# the same figure as reagentplan.INBOUND_CAP, kept here so this module stays pure.
INBOUND_CAP = 6
BANK_RESERVE = 2  # personal bank slots kept free for the next deposit
BANK_JUNK_FLOOR = 6  # junk with no price banks only while this many slots stay free
GIVE_FLOOR = 3  # a recipient keeps this many free carried slots after a gift
# Only the best few unjudged soulbound pieces are a second set, not a hoard
# (`bankpolicy` rule 2: "a set is a set and not a hoard").
SPARE_SET_MAX = 6
UPGRADE_WINDOW = 5  # a piece up to this many levels above a member is for later
OUTGROWN_MARGIN = 10  # `disposition.outgrown`'s margin
NOW_CASTS = craft_rhythm.STOCK_CASTS  # casts stocked for a recipe in the current range
NEXT_CASTS = craft_rhythm.SHORT_CASTS  # casts stocked for a recipe in the next range
NEED_CAP = disposition.MATERIAL_KEEP  # units one member keeps of one material
BAND_KEEP = disposition.REAGENT_KEEP  # units kept by the band rule (no recipe data)
RANGE = 75  # a skill range: 1-75, 75-150, 150-225, 225-300
AUCTION_BEATS_VENDOR_BY = disposition.AUCTION_BEATS_VENDOR_BY
AUCTION_HOLD_FACTOR = 3  # a listing holds down to this multiple of the vendor price
AUCTION_CUT_PERCENT = 5
AUCTION_MIN_GAIN = 5_000  # copper a listing must clear over the vendor, net of the cut
CONFIRM_VALUE = 10_000  # copper (1 gold): a sale this large waits for a release
# A recipe nobody can learn yet (#2605). The trades the raid seats' profession
# plan hands out that carry recipes (guildtrades.PRIMARIES less the three
# gathering trades; tests/test_itemplan_recipe_exit.py holds the two equal): a
# recipe for one is kept for the seat assigned it only while a family or guild
# crafter can reach it within the next skill range.
SEAT_TRADES = frozenset(
    {
        "alchemy",
        "blacksmithing",
        "enchanting",
        "engineering",
        "leatherworking",
        "tailoring",
    }
)
SEAT_RECIPE_CEILING = 12  # stacks of seat recipes one family's vault is asked to hold
SEAT_RANK_BASE = 10_000_000  # allocation order inside that ceiling: nearest skill first
LIST_AT_VENDOR_QUOTE = "vendor quote"  # an AUCTION decision's `target` with no market
FAILED_LISTINGS_BEFORE_VENDOR = 2  # listings that came back unsold before a vendor
DE_VENDOR_CEILING = 50_000  # copper: dearer gear than this is sold, not broken down
FOOD_STACKS_KEPT = 3  # carried food and drink stacks kept per member
DRINK_UNITS_HELD = restsupply.STACK  # drink a mana user keeps whatever its bags lack
GUILD_TAB_MATERIALS = guildbank.TABS[0].tab_id
GUILD_TAB_GEAR = guildbank.TABS[1].tab_id
GUILD_TAB_RAID = guildbank.TABS[2].tab_id
TAB_SLOTS = 98
BANK_WORTH = 5_000  # copper per slot: a stack worth more banks before it is sold
PERSONAL_BANK_SLOTS = 28
BACKPACK_SLOTS = 16
CARRIED_BAGS = 4

# Per-guild reserves and protected sets shared with lootpolicy (#3731).
GEM_GUILD_RESERVE = lootpolicy.GEM_GUILD_RESERVE
ESSENCE_GUILD_RESERVE = lootpolicy.ESSENCE_GUILD_RESERVE
CLASSIC_ESSENCE_ENTRIES = lootpolicy.CLASSIC_ESSENCE_ENTRIES
FIRE_PLAN_ENTRIES = lootpolicy.FIRE_PLAN_ENTRIES
DEMONIC_RUNE = lootpolicy.DEMONIC_RUNE
DARK_RUNE = lootpolicy.DARK_RUNE
MANA_RUNES = lootpolicy.MANA_RUNES
ZERO_MANA_CLASSES = lootpolicy.ZERO_MANA_CLASSES
guild_reserve_for_entry = lootpolicy.guild_reserve_for_entry

TRADE_OF_SKILL = {v: k for k, v in guildshare.SKILL_LINES.items()}
FISHING = 356
# item_template: a fishing pole is a weapon (class 2) of subclass 20. It is not
# in `disposition.TOOL_TRADES`, which names tools by entry (#2274).
FISHING_POLE_SUBCLASS = 20
# The reasons of the two keeps #2274 added, so the shadow can count them
# (`kept_for_use`): a carried bag that beats a worn one, and a fishing pole in
# a family that fishes.
BIGGER_BAG_REASON = "bigger than a worn bag: bag_upgrade swaps it in"
NO_WORN_BAG_REASON = "no bag is worn: bag_upgrade equips it"
UNREAD_BAGS_REASON = "worn bags were not read; keep the bag"
FISHING_POLE_PREFIX = "fishing pole: "

# Recipe item subclass -> trade (class 9).
RECIPE_TRADE = {
    1: "leatherworking",
    2: "tailoring",
    3: "engineering",
    4: "blacksmithing",
    5: "cooking",
    6: "alchemy",
    7: "first aid",
    8: "enchanting",
    9: "fishing",
    10: "jewelcrafting",
}


# Disenchant skill by item level (classic): 5 * (ilvl - 21) from ilvl 26, 1 up
# to it. A convention until the data ticket reads the core's own table; the
# plan only breaks down what an enchanter at that skill can break down.
def disenchant_skill(item_level: int) -> int:
    return max(1, 5 * (int(item_level) - 21)) if item_level > 25 else 1


def disenchant_need(s) -> int | None:
    """The Enchanting skill the core asks to break `s` down, None for never.

    The core's own RequiredDisenchantSkill when it was read, no breakdown at
    all when the item has no DisenchantID or the skill reads -1; the
    convention above only when the core was not read.
    """
    if s.disenchant_id is not None and s.disenchant_id <= 0:
        return None
    if s.disenchant_skill is not None:
        return s.disenchant_skill if s.disenchant_skill >= 0 else None
    return disenchant_skill(s.item_level)


# Armor each class wears, by item level of the member (classic proficiencies).
CLOTH, LEATHER, MAIL, PLATE, SHIELD = 1, 2, 3, 4, 6
(
    WARRIOR,
    PALADIN,
    HUNTER,
    ROGUE,
    PRIEST,
    DEATH_KNIGHT,
    SHAMAN,
    MAGE,
    WARLOCK,
    DRUID,
) = (1, 2, 3, 4, 5, 6, 7, 8, 9, 11)


def preferred_armor(class_id: int, level: int) -> int:
    """The armor type a class actually wants at a level (0 for unknown class)."""
    if class_id in (PRIEST, MAGE, WARLOCK):
        return CLOTH
    if class_id in (ROGUE, DRUID):
        return LEATHER
    if class_id in (HUNTER, SHAMAN):
        return MAIL if level >= 40 else LEATHER
    if class_id == DEATH_KNIGHT:
        return PLATE
    if class_id in (WARRIOR, PALADIN):
        return PLATE if level >= 40 else MAIL
    return 0


_SHIELD_CLASSES = frozenset({WARRIOR, PALADIN, SHAMAN})
# Weapon subclass -> proficient classes (classic + Death Knight).
_WEAPON_CLASSES = {
    0: {WARRIOR, PALADIN, HUNTER, DEATH_KNIGHT, SHAMAN},
    1: {WARRIOR, PALADIN, HUNTER, DEATH_KNIGHT, SHAMAN},
    2: {WARRIOR, HUNTER, ROGUE},
    3: {WARRIOR, HUNTER, ROGUE},
    4: {WARRIOR, PALADIN, ROGUE, PRIEST, DEATH_KNIGHT, SHAMAN, DRUID},
    5: {WARRIOR, PALADIN, DEATH_KNIGHT, SHAMAN, DRUID},
    6: {WARRIOR, PALADIN, HUNTER, DEATH_KNIGHT, DRUID},
    7: {WARRIOR, PALADIN, HUNTER, ROGUE, DEATH_KNIGHT, MAGE, WARLOCK},
    8: {WARRIOR, PALADIN, HUNTER, DEATH_KNIGHT},
    10: {WARRIOR, HUNTER, PRIEST, SHAMAN, MAGE, WARLOCK, DRUID},
    13: {WARRIOR, HUNTER, ROGUE, SHAMAN, DRUID},
    15: {WARRIOR, HUNTER, ROGUE, PRIEST, SHAMAN, MAGE, WARLOCK, DRUID},
    16: {WARRIOR, HUNTER, ROGUE},
    18: {WARRIOR, HUNTER, ROGUE},
    19: {PRIEST, MAGE, WARLOCK},
}


# ---------------------------------------------------------------------------
# Inputs.


@dataclass(frozen=True)
class Stack:
    """One occupied slot, as the dump or the item query reports it."""

    holder: str
    loc: str
    entry: int
    name: str
    item_class: int
    subclass: int
    quality: int
    count: int
    sell: int  # vendor copper per unit
    bind: int | None
    req_level: int = 0
    item_level: int = 0
    stackable: int = 1
    index: int = 0  # row order within the holder, the last tie-break
    required_skill_rank: int | None = None
    container_slots: int | None = None
    fire_res: int | None = None
    soulbound: bool | None = None
    required_skill: int = 0
    allowable_class: int = -1
    spell_id: int = 0
    # The core's own breakdown facts (#1978): item_template.DisenchantID and
    # RequiredDisenchantSkill (-1 means never). None is unread.
    disenchant_id: int | None = None
    disenchant_skill: int | None = None
    # Whether a quest the holder is on or could still take names the stack
    # (`bag_pressure.QUEST_NEEDED_SQL`, the row's `quest_item`); None is unread.
    quest_needed: bool | None = None
    # item_template.startquest and item_template.lockid; None is unread (#3731).
    start_quest: int | None = None
    lock_id: int | None = None
    # item_template.spellcategory_1: what is eaten or drunk; None is unread.
    spell_category: int | None = None
    # item_instance.guid, so the guild loot policy can be asked about this very
    # copy (0 when the row carried none).
    guid: int = 0
    # item_template.Flags and duration. 0 when the read did not carry them (#2611).
    item_flags: int = 0
    duration: int = 0

    @property
    def key(self) -> tuple:
        return (self.holder, _LOC_ORDER.get(self.loc, 9), self.entry, self.index)

    @property
    def value(self) -> int:
        return max(0, self.sell) * max(1, self.count)

    @property
    def carried(self) -> bool:
        return self.loc in CARRIED

    @property
    def banked(self) -> bool:
        return self.loc in BANKED

    @property
    def gear(self) -> bool:
        return self.item_class in (C_WEAPON, C_ARMOR)

    @property
    def tradable(self) -> bool:
        """Soulbound and quest-bound stacks cannot be given or listed."""
        return self.soulbound is False and self.bind in (
            BIND_NONE,
            BIND_EQUIP,
            BIND_USE,
        )

    @property
    def auction_blocked(self) -> bool:
        """Conjured (Flags bit 1) or timed stacks are not listed (#2611)."""
        return (int(self.item_flags) & 2) != 0 or int(self.duration) != 0


@dataclass(frozen=True)
class Member:
    name: str
    family: str
    level: int
    class_id: int
    skills: tuple = ()  # ((skill id, value, max), ...)
    carried_slots: int = BACKPACK_SLOTS + CARRIED_BAGS * 12
    bank_slots: int = PERSONAL_BANK_SLOTS
    empty_bank_positions: int = 0

    def skill(self, trade: str) -> int:
        line = guildshare.SKILL_LINES.get(trade, -1)
        return max((v for s, v, _m in self.skills if s == line), default=0)

    def trades(self) -> tuple:
        return tuple(
            sorted(
                {
                    TRADE_OF_SKILL[s]
                    for s, v, _m in self.skills
                    if s in TRADE_OF_SKILL and s != FISHING and v > 0
                }
            )
        )


@dataclass(frozen=True)
class Context:
    """World facts the plan reads. Every field has a conservative default."""

    # None means the quest log was not read: every quest-class stack is kept.
    open_quest_items: Mapping[str, frozenset] | None = None
    # (holder, entry) -> "wear" | "not better": the gear passes' own verdict.
    gear_verdict: Mapping[tuple, str] = field(default_factory=dict)
    # Exact winning Stack.keys when per-slot/per-copy verdicts were chosen;
    # None preserves the legacy (holder, entry) lookup for direct callers.
    gear_verdict_keys: frozenset | None = None
    # entry -> (copper per unit, live listings). Absent means no price data.
    market: Mapping[int, tuple] = field(default_factory=dict)
    # True when auction history failed, or the whole price read did. The
    # market above is still the live listings. Destroy is the only route
    # this closes.
    history_unread: bool = False
    # Stack keys destroy refused only because history_unread is set. This
    # plan fills the set while it builds options and logs each key once,
    # after the route is chosen. One line per stack, not per allocate pass.
    history_holds: set = field(default_factory=set)
    # (family, tab id) -> free slots. Absent means unknown, treated as full.
    guild_free: Mapping[tuple, int] = field(default_factory=dict)
    # guildmates outside the family who work a trade: ((name, trade, skill), ...)
    guild_crafters: tuple = ()
    # guildmates outside the family: ((name, class_id, level, online), ...);
    # None means the guild roster was not read.
    guild_class_members: tuple | None = None
    # member name -> frozenset of learned spell_ids; None means unread.
    known_spells: Mapping[str, frozenset] | None = None
    # member name -> {entry: units} its class spells need (classreagents.targets,
    # #2622); None means unread: every reagent it carries is kept.
    class_reagents: Mapping[str, Mapping[int, int]] | None = None
    # None means per-item fire resistance was not read.
    fire_gear: frozenset | None = None
    # holder -> the slot counts of the bags it wears (#2274). The carried and
    # banked rows the plan is built from hold no worn bag, so the seam that
    # builds the plan reads them. None, or a holder it does not name, means
    # unread: with no worn bag among the stacks either, a carried bag is kept.
    worn_bags: Mapping[str, tuple] | None = None
    # Family members with the Fishing skill, besides what `Member.skills`
    # says (the seam's skills leave fishing out, as a trade with no recipes
    # to plan for). None means unread.
    fishers: frozenset | None = None
    # entries an attunement or a key quest needs besides the open quests
    attunement_items: frozenset = frozenset()
    # The trades a raid seat is assigned (#2605): a recipe for one is kept for it.
    assigned_trades: frozenset = SEAT_TRADES
    # (holder, entry) -> listings of that stack that expired and came back (#2605).
    failed_listings: Mapping[tuple, int] = field(default_factory=dict)
    # holder -> bag slots to leave free for reagents its own craft will fetch
    # from the mailbox, the bank or the guild bank (#2502). The carry budget
    # asks for that many more free slots before the fetch lands, so the
    # lowest-priority stacks leave first and the reagents have somewhere to go.
    inbound: Mapping[str, int] = field(default_factory=dict)
    # (holder, entry) -> route chosen on the previous pass
    previous: Mapping[tuple, str] = field(default_factory=dict)
    raid_night: bool = False
    # family -> stacks the guild's bankers can take by mail (guildledger). Absent
    # or zero means no banker route is offered.
    banker_free: Mapping[str, int] = field(default_factory=dict)
    # The guild loot policy's route for one carried copy, `(holder, guid) ->
    # lootpolicy route` (None when it could not be judged). When set, a stack
    # is broken down only if the policy says DISENCHANT: the plan asks the one
    # policy instead of judging "nobody wants it" on its own. None means the
    # policy is not wired in (a pure test), and the plan judges alone.
    loot_route: Callable | None = None
    # True when auction.house_state judged the realm's house closed (#2605):
    # no AUCTION route is emitted, and eligible uncommon/common recipes skip
    # the two-failure auction loop and go straight to SELL_VENDOR.
    house_closed: bool = False
    # True when personal bank free slots were actually read (not default 28).
    bank_read: bool = False
    # True when guild bank setup was read and all non-raid tabs are full;
    # False when room exists; None when unread (fail closed).
    guild_bank_full: bool | None = None
    # True when worn gear / upgrade verdicts were actually read.
    worn_read: bool = False
    # Holders whose free carried slot count was actually read; None allows
    # direct pure tests that construct Member.carried_slots directly.
    free_slots_read: frozenset | None = None
    # Slice D (#3731): member name -> guild_id, (guild_id, entry) -> total
    # units across bags + personal banks + guild bank, and entries named by any
    # open guild craft. Any None fails closed (sells nothing under reserve).
    member_guilds: Mapping[str, int] | None = None
    guild_entry_totals: Mapping[tuple, int] | None = None
    guild_craft_entries: frozenset | None = None
    # True for raid-seat planning (seatbags.plan_for): lockboxes are opened by
    # rogues themselves or sold under BAG_FLOOR by non-rogues, never mailed.
    seat_mode: bool = False


@dataclass(frozen=True)
class Decision:
    holder: str
    entry: int
    name: str
    count: int
    from_loc: str
    route: str
    goal: str
    reason: str
    rule: str
    target: str = ""  # tab name, recipient, or ""
    tab: int = -1
    value: int = 0
    irreversible: bool = False
    refusable: bool = False
    confirm: bool = False
    stuck: bool = False
    key: tuple = ()
    options: tuple = ()  # the routes considered, best first
    # Why each option ahead of the chosen one failed, "ROUTE: why", in order.
    skipped: tuple = ()


@dataclass(frozen=True)
class Option:
    route: str
    goal: str
    reason: str
    rule: str
    target: str = ""
    tab: int = -1
    cap_group: tuple = ()  # (group id, max members) shares a limited place
    cap_rank: tuple = ()  # lower sorts first inside the group
    carry_forced: bool = False
    cap_units: bool = False  # the group's size counts units, not stacks
    cap_strict: bool = False  # never let a stack push total units over size


@dataclass(frozen=True)
class Plan:
    decisions: tuple
    members: tuple
    notes: tuple = ()

    def by_holder(self, holder: str) -> tuple:
        return tuple(d for d in self.decisions if d.holder == holder)

    def routes(self) -> dict:
        return {(d.holder, d.entry): d.route for d in self.decisions}

    def count(self, holder: str, route: str) -> int:
        return sum(1 for d in self.by_holder(holder) if d.route == route)


# ---------------------------------------------------------------------------
# Capacity.


def capacities(
    worn_bags: Iterable[Stack], bank_positions: int
) -> tuple[int, int, int, tuple]:
    """(carried slots, bank slots, empty bank positions, spare positions' bags).

    The dump does not say which worn bag sits where. The four largest are the
    carried bags (a player wears the biggest) and the rest are bank bags.
    """
    bags = sorted(
        (b for b in worn_bags if b.item_class == C_CONTAINER),
        key=lambda b: (-(b.container_slots or 0), b.entry, b.index),
    )
    sizes = [max(0, int(b.container_slots or 0)) for b in bags]
    carried = sizes[:CARRIED_BAGS]
    bank = sizes[CARRIED_BAGS:]
    empty = max(0, int(bank_positions) - len(bank))
    return (
        BACKPACK_SLOTS + sum(carried),
        PERSONAL_BANK_SLOTS + sum(bank),
        empty,
        tuple(bank),
    )


# ---------------------------------------------------------------------------
# What a trade needs.


def _recipe_inputs(spell: int) -> list:
    """(entry, label, per cast) for everything one cast of `spell` consumes."""
    out = []
    for r in craft_rhythm.GATHERED.get(spell, ()):
        out.append((r.entry, r.label, r.per_cast))
    for r in craft_rhythm.DISENCHANT_FED.get(spell, ()):
        out.append((r.entry, r.label, r.per_cast))
    for row in craft_supply.REAGENTS.get(spell, ()):
        out.append((row[0], row[1], row[3]))
    single = craft_supply.REAGENT.get(spell)
    if single:
        out.append((single[0], single[1], 1))
    fed = craft_rhythm.BOLT_FED.get(spell)
    if fed:
        bolt_spell, bolt = fed
        out.append((bolt.entry, bolt.label, bolt.per_cast))
        # The bolt itself is cut from raw cloth: its inputs per bolt.
        for r in craft_rhythm.GATHERED.get(bolt_spell, ()):
            out.append((r.entry, r.label, r.per_cast * bolt.per_cast))
    return out


def range_top(skill: int) -> int:
    return RANGE * (int(skill) // RANGE + 1)


def trade_needs(member: Member) -> dict:
    """entry -> {"now": units, "next": units, "trades": [..]} for one member.

    A recipe whose grey value is under the member's skill gives no skill-up and
    asks for nothing. A recipe overlapping [skill, top of this range] is NOW;
    one overlapping the next range is NEXT. One recipe is cast at a time, so a
    trade's need for a material is the largest recipe's, and trades add up.
    """
    needs: dict = {}
    for skill_id, value, _max in member.skills:
        trade = TRADE_OF_SKILL.get(skill_id)
        if not trade or skill_id == FISHING or value <= 0:
            continue
        top = range_top(value)
        per_trade: dict = {}
        for r in craft.RECIPES.get(skill_id, ()):
            if r.max_skill < value:
                continue
            if r.min_skill <= top:
                window, casts = "now", NOW_CASTS
            elif r.min_skill <= top + RANGE:
                window, casts = "next", NEXT_CASTS
            else:
                continue
            for entry, _label, per_cast in _recipe_inputs(r.spell_id):
                cell = per_trade.setdefault(entry, {"now": 0, "next": 0})
                cell[window] = max(cell[window], per_cast * casts)
        for entry, cell in per_trade.items():
            slot = needs.setdefault(entry, {"now": 0, "next": 0, "trades": []})
            slot["now"] = min(NEED_CAP, slot["now"] + cell["now"])
            slot["next"] = min(NEED_CAP, slot["next"] + cell["next"])
            slot["trades"].append(trade)
    return needs


def guild_open_craft_entries(
    members: Iterable[Member],
    guild_roster,
    family_skills: Mapping[str, tuple] | None = None,
) -> frozenset | None:
    """Every item entry named by an open craft of any member or guild crafter.

    Returns None when `guild_roster` is None (unread -> fail closed).
    Includes `family_skills` so head-family crafters outside `members` (e.g.
    when planning raid seats alone) still protect their open craft reagents.
    """
    if guild_roster is None:
        return None
    entries: set = set()
    for m in members or ():
        entries.update(trade_needs(m))
    for name, skills in (family_skills or {}).items():
        if skills:
            probe = Member(
                name=str(name), family="", level=60, class_id=0, skills=tuple(skills)
            )
            entries.update(trade_needs(probe))
    for row in guild_roster:
        if len(row) < 3:
            continue
        name, trade, skill = row[0], row[1], row[2]
        line = guildshare.SKILL_LINES.get(str(trade))
        if not line or int(skill or 0) <= 0:
            continue
        probe = Member(
            name=str(name),
            family="",
            level=60,
            class_id=0,
            skills=((line, int(skill), int(skill)),),
        )
        entries.update(trade_needs(probe))
    return frozenset(entries)


def _covered_trades() -> frozenset:
    return frozenset(TRADE_OF_SKILL[s] for s in craft.RECIPES if s in TRADE_OF_SKILL)


def tier_skill(item_level: int) -> int:
    """The skill a raw material's tier asks, from its item level (band rule)."""
    return max(1, (int(item_level) - 5) * 5)


def band_need(member: Member, stack: Stack) -> str | None:
    """The band rule, for a trade the craft tables do not cover.

    A material that FEEDS a trade the member works is in range when its tier is
    within the current range and the next one. Returns the trade, else None.
    """
    covered = _covered_trades()
    for trade in guildshare.FEEDS.get(stack.subclass, ()):
        if trade in covered:
            continue
        value = member.skill(trade)
        if value > 0 and tier_skill(stack.item_level) <= range_top(value) + RANGE:
            return trade
    return None


# ---------------------------------------------------------------------------
# Who wears what.


def wearable(stack: Stack, member: Member, *, inventory_type: int = 0) -> bool:
    if member.class_id <= 0:
        return False
    if stack.allowable_class > 0 and not _matches_class(
        member.class_id, stack.allowable_class
    ):
        return False
    if stack.item_class == C_WEAPON:
        return member.class_id in _WEAPON_CLASSES.get(stack.subclass, ())
    if stack.item_class != C_ARMOR:
        return False
    if stack.subclass == 0:  # rings, necklaces, trinkets, off-hand frills
        return True
    if inventory_type == 16:  # cloaks: any class
        return True
    if stack.subclass == SHIELD or inventory_type == 14:
        return member.class_id in _SHIELD_CLASSES
    pref = preferred_armor(member.class_id, member.level)
    return pref > 0 and stack.subclass == pref


def wanted_by(stack: Stack, member: Member) -> str | None:
    """ "now", "later" or None: would `member` wear this piece."""
    if not wearable(stack, member):
        return None
    if stack.req_level + OUTGROWN_MARGIN <= member.level:
        return None
    if stack.req_level > member.level + UPGRADE_WINDOW:
        return None
    return "now" if stack.req_level <= member.level else "later"


# ---------------------------------------------------------------------------
# Rules. Each returns a list of Options (best first) or None.


def _opt(route, goal, reason, rule, **kw) -> Option:
    return Option(route, goal, reason, rule, **kw)


# The best quality the vendor route may take (item_template.Quality 1: common).
VENDOR_MAX_QUALITY = 1
# The least quality whose spare gear goes to the guild bank tab before any sale.
GEAR_BANK_MIN_QUALITY = 2


def _vendor_options(stack: Stack, rule: str, why: str, goal=ROOM) -> list:
    out = []
    # THE GUILD LOOT POLICY (lootpolicy.py): the vendor takes gray and common
    # goods only. Uncommon and better is banked, listed, given or broken down.
    if stack.sell > 0 and stack.quality <= VENDOR_MAX_QUALITY:
        out.append(_opt(SELL_VENDOR, goal, why, rule))
    return out


def _destroy_allowed(stack: Stack, ctx: Context) -> bool:
    allowed = (
        stack.sell <= 0
        and stack.quality <= 2
        and stack.entry not in ctx.market
        and stack.bind in (BIND_NONE, BIND_EQUIP, BIND_USE, BIND_PICKUP)
        and stack.item_class
        not in (C_QUEST, C_KEY, C_CONTAINER, C_RECIPE, C_GEM, C_TRADE, C_REAGENT)
        and stack.entry not in MANA_RUNES
        and not stack.name.startswith("Libram of ")
    )
    # The flag is asked only here. A price, a vendor value, or any other
    # refusal is the same answer as on main, and it is not logged.
    if allowed and ctx.history_unread:
        ctx.history_holds.add(stack.key)
        return False
    return allowed


class _World:
    """Facts shared by every rule for one run."""

    def __init__(self, stacks, members, ctx):
        self.ctx = ctx
        self.members = {m.name: m for m in members}
        self.by_family: dict = {}
        for m in sorted(members, key=lambda m: m.name):
            self.by_family.setdefault(m.family, []).append(m)
        self.needs = {m.name: trade_needs(m) for m in members}
        self.stacks = stacks
        held: dict = {}
        darkmoon_counts: dict = {}
        darkmoon_aces: set = set()
        for s in stacks:
            held[(s.holder, s.entry)] = held.get((s.holder, s.entry), 0) + s.count
            card = bag_pressure.darkmoon_card(s.name)
            # An emptied stack holds no card, so it counts for nothing.
            if card and s.count > 0:
                rank, suit = card
                key = (s.holder, suit)
                darkmoon_counts.setdefault(key, set()).add(rank)
                if rank == "Ace":
                    darkmoon_aces.add(key)
        self.held = held
        self.darkmoon_counts = darkmoon_counts
        self.darkmoon_aces = darkmoon_aces
        carried_counts: dict = {}
        for s in stacks:
            if s.carried:
                carried_counts[s.holder] = carried_counts.get(s.holder, 0) + 1
        self.free_now = {
            name: m.carried_slots - carried_counts.get(name, 0)
            for name, m in self.members.items()
        }
        self.enchanters = self._enchanters()
        self._loot_routes: dict = {}

    def loot_route(self, holder: str, guid: int):
        """Cached policy route per (holder, guid) so one plan asks at most once."""
        if self.ctx.loot_route is None:
            return None
        key = (holder, guid)
        if key not in self._loot_routes:
            self._loot_routes[key] = self.ctx.loot_route(holder, guid)
        return self._loot_routes[key]

    def siblings(self, holder: str) -> list:
        me = self.members[holder]
        return [m for m in self.by_family.get(me.family, []) if m.name != holder]

    def _enchanters(self) -> list:
        out = [
            (m.name, m.skill("enchanting"), m.family)
            for m in self.members.values()
            if m.skill("enchanting") > 0
        ]
        out += [
            (n, sk, "") for n, tr, sk in self.ctx.guild_crafters if tr == "enchanting"
        ]
        return sorted(out)

    def worker_of(self, holder: str, stack: Stack):
        """The family member (not the holder) who needs this material most."""
        best = None
        for m in self.siblings(holder):
            need = self.needs[m.name].get(stack.entry)
            if need:
                want = need["now"] + need["next"]
                short = want - self.held.get((m.name, stack.entry), 0)
                if short > 0 and (best is None or short > best[0]):
                    best = (short, m.name)
        return best[1] if best else None

    def guild_worker(self, stack: Stack):
        trades = guildshare.FEEDS.get(stack.subclass, ())
        for name, trade, _skill in sorted(self.ctx.guild_crafters):
            if trade in trades:
                return name
        return None

    def holds_darkmoon_ace(self, stack: Stack) -> bool:
        """Whether a member of the holder's family holds an ace of the suit."""
        _rank, suit = bag_pressure.darkmoon_card(stack.name)
        family = self.by_family.get(self.members[stack.holder].family, ())
        return any((m.name, suit) in self.darkmoon_aces for m in family)

    def keeps_darkmoon_card(self, stack: Stack) -> bool:
        card = bag_pressure.darkmoon_card(stack.name)
        if card is None:
            return False
        rank, suit = card
        if rank == "Ace":
            return True
        family = self.members[stack.holder].family
        # The decision is per family: union the distinct ranks over every
        # member, so cards split across members still add up.
        ranks: set = set()
        for member in self.by_family.get(family, ()):
            key = (member.name, suit)
            if key in self.darkmoon_aces:
                return True
            ranks |= self.darkmoon_counts.get(key, set())
        # Distinct ranks only: a copy of the card itself, or a second stack of
        # it, is not another card of the deck.
        return len(ranks - {rank}) >= 4


def _certainly_useless(s: Stack) -> bool:
    """A quest-class stack the quest test read as needed by no quest the holder
    is on or could take, with no price and common quality (#2607). Never read,
    never a priced or better stack: those keep their route and its release."""
    return s.quest_needed is False and s.sell <= 0 and s.quality <= 1


def _listing_options(w: _World, s: Stack, rule: str, why: str, goal: str) -> list:
    """List a real carried item, then use its vendor after two failures (or
    immediately when the auction house is closed, for priced common/uncommon
    non-Darkmoon items; #2605)."""
    if not s.tradable or s.auction_blocked:
        return []
    if w.ctx.house_closed:
        if (
            s.sell > 0
            and s.quality <= 2
            and not bag_pressure.is_darkmoon(s.name)
            and not s.name.startswith("Libram of ")
        ):
            return [
                _opt(
                    SELL_VENDOR,
                    goal,
                    "auction house is closed: vendor fallback without failed listings",
                    rule,
                )
            ]
        return []
    failed = w.ctx.failed_listings.get((s.holder, s.entry), 0)
    if failed >= FAILED_LISTINGS_BEFORE_VENDOR:
        if s.sell > 0:
            return [
                _opt(
                    SELL_VENDOR,
                    goal,
                    "unsold after %d auction listings: vendor fallback" % failed,
                    rule,
                )
            ]
        return []
    out = []
    quote = w.ctx.market.get(s.entry)
    if quote and int(quote[0]) > 0 and s.sell <= 0:
        out.append(_opt(AUCTION, goal, why, rule))
    elif s.sell > 0:
        out += _market_options(w, s, rule)
        out.append(_opt(AUCTION, goal, why, rule, target=LIST_AT_VENDOR_QUOTE))
    return out


def _seat_card_vendor_allowed(w: _World, s: Stack, me: Member) -> bool:
    """Whether a raider under BAG_FLOOR sells this Darkmoon card (#3731).

    The loot policy is the judge (`cardsale.spare` behind it) and names the
    raiders: with no policy wired in, or none that says vendor, the card keeps
    its place. A family that holds an ace keeps every card of the suit, because
    its members can hand each other what the deck still lacks."""
    if not (s.carried and s.sell > 0):
        return False
    if not w.ctx.seat_mode and w.holds_darkmoon_ace(s):
        return False
    if s.name.startswith("Ace of "):
        return False
    open_quests = w.ctx.open_quest_items
    if open_quests is None or s.entry in open_quests.get(me.name, frozenset()):
        return False
    if w.free_now.get(me.name, BAG_FLOOR) >= BAG_FLOOR:
        return False
    return (
        w.ctx.loot_route is not None
        and w.loot_route(s.holder, s.guid) == lootpolicy.VENDOR
    )


def _rule_quest(w: _World, s: Stack, me: Member):
    card = bag_pressure.darkmoon_card(s.name)
    if card:
        if _seat_card_vendor_allowed(w, s, me):
            return [
                _opt(
                    SELL_VENDOR,
                    ROOM,
                    "Darkmoon card the guild has to spare, raid seat under bag floor",
                    "R3",
                )
            ]
        if w.keeps_darkmoon_card(s):
            return [
                _opt(
                    BANK_PERSONAL,
                    QUEST,
                    "Darkmoon card retained for its deck set",
                    "R3",
                ),
                _opt(
                    KEEP_CARRY, QUEST, "Darkmoon card retained for its deck set", "R3"
                ),
            ]
        return _listing_options(
            w,
            s,
            "R3",
            "Darkmoon card outside the set threshold: listed by its holder",
            SURPLUS,
        ) or [
            _opt(BANK_PERSONAL, QUEST, "untradable Darkmoon card kept safely", "R3"),
            _opt(KEEP_CARRY, QUEST, "untradable Darkmoon card kept safely", "R3"),
        ]
    if bag_pressure.is_darkmoon(s.name):
        return [
            _opt(BANK_PERSONAL, QUEST, "Darkmoon deck or trinket kept", "R3"),
            _opt(KEEP_CARRY, QUEST, "Darkmoon deck or trinket kept", "R3"),
        ]
    if s.entry in w.ctx.attunement_items:
        return [
            _opt(KEEP_CARRY, ATTUNEMENT, "attunement item", "R3", carry_forced=True)
        ]
    known = w.ctx.open_quest_items
    if known is not None and s.entry in known.get(s.holder, frozenset()):
        return [
            _opt(KEEP_CARRY, QUEST, "an open quest needs it", "R3", carry_forced=True)
        ]
    if s.item_class != C_QUEST:
        return None
    if known is None:
        return [
            _opt(
                KEEP_CARRY,
                QUEST,
                "quest item and the quest log was not read: never sold or destroyed",
                "R3",
                carry_forced=True,
            ),
            _opt(BANK_PERSONAL, QUEST, "quest item banked, quest log not read", "R3"),
        ]
    if s.quest_needed is not False:
        # A QUEST THE HOLDER COULD STILL TAKE NAMES IT (#2607), or the test was
        # not read: go and finish it. It may go to the bank, and when the bank
        # is full it stays carried; it is never a sale, a listing or a
        # destroy, which the pressure release would otherwise reach first
        # because such a stack is cheap.
        return [
            _opt(
                BANK_PERSONAL,
                QUEST,
                "a quest the holder could still take names it",
                "R3",
            ),
            _opt(
                KEEP_CARRY,
                QUEST,
                "a quest the holder could still take names it, no room to bank it",
                "R3",
            ),
        ]
    # The log was read and no quest names it: it is only a leftover.
    out = []
    if _certainly_useless(s):
        out.append(
            _opt(
                DESTROY,
                ROOM,
                "no quest the holder is on or could take names it, no vendor "
                "price, common quality: certainly useless",
                "R3",
            )
        )
    out.append(
        _opt(BANK_PERSONAL, ROOM, "quest-class leftover, no open quest names it", "R3")
    )
    if s.sell > 0 and s.bind in (BIND_NONE, BIND_USE):
        out.append(_opt(SELL_VENDOR, ROOM, "quest-class leftover with a price", "R3"))
    return out


def _rule_basics(w: _World, s: Stack, me: Member):
    if s.bind not in _KNOWN_BINDS or s.soulbound is None:
        return [
            _opt(
                KEEP_CARRY,
                EQUIPMENT,
                "binding or soulbound flag unreadable: failing closed",
                "R1",
                carry_forced=True,
            )
        ]
    if s.loc == WORN:
        return [
            _opt(
                KEEP_CARRY,
                EQUIPMENT,
                "worn bag or key ring item",
                "R2",
                carry_forced=True,
            )
        ]
    if s.entry == HEARTHSTONE:
        return [_opt(KEEP_CARRY, EQUIPMENT, "hearthstone", "R2", carry_forced=True)]
    if s.item_class == C_KEY:
        return [_opt(KEEP_CARRY, EQUIPMENT, "key", "R2", carry_forced=True)]
    return None


def _carried_bag_sizes(w: _World, holder: str) -> list | None:
    """The slot counts of the bags `holder` carries its things in, at most
    CARRIED_BAGS of them (the four largest, as `capacities` reads a dump), or
    None when nothing says what it wears (#2274): no worn bag among the
    stacks, and `Context.worn_bags` unread or silent about the holder."""
    worn = [
        max(0, int(b.container_slots or 0))
        for b in w.stacks
        if b.holder == holder and b.loc == WORN and b.item_class == C_CONTAINER
    ]
    read = (w.ctx.worn_bags or {}).get(holder)
    if read is None and not worn:
        return None
    worn += [max(0, int(n or 0)) for n in read or ()]
    return sorted(worn, reverse=True)[:CARRIED_BAGS]


def _bag_worth_wearing(w: _World, s: Stack, slots: int) -> Option | None:
    """The keep for a carried bag the holder should wear, or None for a spare.

    Unread worn bags keep the bag: "no bigger than a worn bag" would hold for
    every carried bag, and `bag_pressure.bag_candidates` keeps a holder it has
    no sizes for the same way. A bag that beats the smallest carried one is
    an upgrade, and so is any bag for a holder that wears none."""
    sizes = _carried_bag_sizes(w, s.holder)
    if sizes is None:
        reason = UNREAD_BAGS_REASON
    elif not sizes:
        reason = NO_WORN_BAG_REASON
    elif slots > min(sizes):
        reason = BIGGER_BAG_REASON
    else:
        return None
    return _opt(KEEP_CARRY, BAG_ROOM, reason, "R2", carry_forced=True)


def _rule_bag(w: _World, s: Stack, me: Member):
    if s.item_class != C_CONTAINER:
        return None
    slots = max(0, int(s.container_slots or 0))
    if slots == 0:
        return [
            _opt(
                KEEP_CARRY,
                BAG_ROOM,
                "bag capacity was not read; keep the bag",
                "R2",
                carry_forced=True,
            )
        ]
    kept = _bag_worth_wearing(w, s, slots)
    if kept is not None and kept.reason == UNREAD_BAGS_REASON:
        return [kept]
    out = [kept] if kept is not None else []
    if me.empty_bank_positions > 0:
        out.append(
            _opt(
                BANK_PERSONAL,
                BAG_ROOM,
                "fits an empty bank bag position: +%d bank slots" % slots,
                "R2",
                cap_group=("bankbag", s.holder, me.empty_bank_positions),
                cap_rank=(-slots, s.entry, s.index),
            )
        )
    for sib in w.siblings(s.holder):
        if sib.empty_bank_positions > 0:
            out.append(
                _opt(
                    GIVE,
                    BAG_ROOM,
                    "%s has an empty bank bag position" % sib.name,
                    "R2",
                    target=sib.name,
                )
            )
            break
    out += _vendor_options(s, "R2", "spare bag no bigger than a worn one")
    if not out:
        out.append(_opt(BANK_PERSONAL, ROOM, "spare bag", "R2"))
    return out


def _rule_gear_now(w: _World, s: Stack, me: Member):
    if not s.gear:
        return None
    if w.ctx.gear_verdict_keys is not None:
        if s.key not in w.ctx.gear_verdict_keys:
            return None
        verdict = "wear"
    else:
        verdict = w.ctx.gear_verdict.get((s.holder, s.entry))
    if verdict == "wear":
        return [
            _opt(
                KEEP_CARRY,
                EQUIPMENT,
                "the gear pass says wear it",
                "R4",
                carry_forced=True,
            )
        ]
    return None


def fishing_pole(s: Stack) -> bool:
    """True for a fishing pole, by item class and subclass, never by name."""
    return s.item_class == C_WEAPON and s.subclass == FISHING_POLE_SUBCLASS


def _fishes(w: _World, m: Member) -> bool:
    return m.skill("fishing") > 0 or m.name in (w.ctx.fishers or ())


def _rule_fishing_pole(w: _World, s: Stack, me: Member):
    """A fishing pole in a family that fishes is a tool, never gear to sell
    (#2274). It is not in `disposition.TOOL_TRADES`, so `_rule_tool` never saw
    it and the gear rule sold it as a weapon nobody will wear. In a family
    where nobody fishes it is still that weapon, and the gear rule has it."""
    if not fishing_pole(s):
        return None
    if _fishes(w, me):
        return [
            _opt(
                KEEP_CARRY,
                TOOLS,
                FISHING_POLE_PREFIX + "tool for fishing",
                "R5",
                carry_forced=True,
            )
        ]
    fisher = next((sib for sib in w.siblings(s.holder) if _fishes(w, sib)), None)
    if fisher is None:
        return None
    bank = _opt(
        BANK_PERSONAL, TOOLS, FISHING_POLE_PREFIX + "%s fishes" % fisher.name, "R5"
    )
    if not s.tradable:
        return [bank]
    return [
        _opt(
            GIVE,
            TOOLS,
            FISHING_POLE_PREFIX + "%s fishes" % fisher.name,
            "R5",
            target=fisher.name,
        ),
        bank,
    ]


def kept_for_use(plan_: "Plan") -> tuple:
    """(carried bags kept as bigger than a worn one, fishing poles kept for a
    fisher) among the plan's decisions (#2274): what the two rules held back
    from the vendor, for the shadow's tick line."""
    bags = sum(
        1
        for d in plan_.decisions
        if d.route == KEEP_CARRY and d.reason in (BIGGER_BAG_REASON, NO_WORN_BAG_REASON)
    )
    poles = sum(
        1
        for d in plan_.decisions
        if d.route != SELL_VENDOR and d.reason.startswith(FISHING_POLE_PREFIX)
    )
    return bags, poles


def _rule_tool(w: _World, s: Stack, me: Member):
    if s.entry in disposition.CLASS_TOOLS:
        why = "its class spells ask for it in the bags"
        return [_opt(KEEP_CARRY, TOOLS, why, "R5", carry_forced=True)]
    trades = disposition.TOOL_TRADES.get(s.entry)
    if not trades:
        return _rule_fishing_pole(w, s, me)
    if any(me.skill(t) > 0 for t in trades):
        return [
            _opt(
                KEEP_CARRY,
                TOOLS,
                "tool for %s" % "/".join(trades),
                "R5",
                carry_forced=True,
            )
        ]
    for sib in w.siblings(s.holder):
        if any(sib.skill(t) > 0 for t in trades) and s.tradable:
            return [
                _opt(
                    GIVE,
                    TOOLS,
                    "%s works %s" % (sib.name, "/".join(trades)),
                    "R5",
                    target=sib.name,
                ),
                _opt(BANK_PERSONAL, TOOLS, "tool nobody here uses yet", "R5"),
            ]
    return [_opt(BANK_PERSONAL, TOOLS, "tool for a trade nobody here works", "R5")]


_RAID_ENTRIES: dict = {}


def raid_entries() -> dict:
    """entry -> (kind, trade or "") for every Molten Core supply and reagent."""
    if _RAID_ENTRIES:
        return _RAID_ENTRIES
    for sup in raidsupply.SUPPLIES:
        _RAID_ENTRIES.setdefault(sup.entry, ("supply", ""))
        if sup.make:
            trade = {
                raidsupply.ALCHEMY: "alchemy",
                raidsupply.TAILORING: "tailoring",
                raidsupply.COOKING: "cooking",
            }.get(sup.make.skill, "")
            for entry, _n in sup.make.reagents:
                _RAID_ENTRIES.setdefault(entry, ("reagent", trade))
    for gear in raidsupply.FIRE_GEAR:
        _RAID_ENTRIES.setdefault(gear.entry, ("fire gear", ""))
    return _RAID_ENTRIES


def _raid_fire(w: _World, s: Stack) -> tuple[bool, bool]:
    if s.fire_res is not None:
        return s.fire_res > 0, True
    if w.ctx.fire_gear is not None:
        return s.entry in w.ctx.fire_gear, True
    return False, False


def _rule_class_reagent(w: _World, s: Stack, me: Member):
    """What the holder's own class spells use up, as many units as the buyer
    wants (#2622). Forced, because a keep that waits for room becomes a sale in
    full bags. A stack above that number goes the way it went before."""
    if not s.carried:
        return None
    if w.ctx.class_reagents is None:
        if s.item_class == C_REAGENT or (
            s.item_class == C_MISC and s.subclass == MISC_REAGENT
        ):
            return [
                _opt(
                    KEEP_CARRY,
                    CONSUMABLE,
                    "class spells were not read; keep the reagent",
                    "R7",
                    carry_forced=True,
                )
            ]
        return None
    units = w.ctx.class_reagents.get(s.holder, {}).get(s.entry, 0)
    if units <= 0:
        return None
    rest = next(
        (got for rule in (_rule_raid, _rule_material) if (got := rule(w, s, me))), []
    )
    return [
        _opt(
            KEEP_CARRY,
            CONSUMABLE,
            "class spell reagent",
            "R7",
            cap_group=("classreagent", s.holder, s.entry, units),
            cap_units=True,
            carry_forced=True,
        ),
        *rest,
    ]


# Classes with a mana bar (carry one stack of each mana rune for raid night; #3731).
_MANA_USER_CLASSES = frozenset({PALADIN, HUNTER, PRIEST, SHAMAN, MAGE, WARLOCK, DRUID})


def _mana_rune_vendor_safe(w: _World, s: Stack, me: Member) -> bool:
    """Fail-closed vendor safety gate for mana runes under BAG_FLOOR (#3731)."""
    if not (s.carried and s.sell > 0 and s.quality <= 2):
        return False
    if s.start_quest != 0 or s.quest_needed is True:
        return False
    fire, fire_known = _raid_fire(w, s)
    if not fire_known or fire:
        return False
    open_quests = w.ctx.open_quest_items
    if open_quests is None or s.entry in open_quests.get(me.name, frozenset()):
        return False
    if w.ctx.free_slots_read is not None and me.name not in w.ctx.free_slots_read:
        return False
    if w.free_now.get(me.name, BAG_FLOOR) >= BAG_FLOOR:
        return False
    return (
        w.ctx.loot_route is None or w.loot_route(s.holder, s.guid) == lootpolicy.VENDOR
    )


def _dark_rune_overflow_options(w: _World, s: Stack, me: Member) -> list:
    """Tradable Dark Rune routes: family mana user, Raid Supplies tab, personal
    bank, and vendor only when under BAG_FLOOR with no room anywhere (#3731)."""
    out = []
    if not w.ctx.seat_mode:
        takers = [
            sib for sib in w.siblings(s.holder) if sib.class_id in _MANA_USER_CLASSES
        ]
        if takers:
            taker = max(takers, key=lambda m: (w.free_now.get(m.name, 0), m.name))
            out.append(
                _opt(
                    GIVE,
                    RAID_NIGHT,
                    "raid mana rune for family mana user %s" % taker.name,
                    "R6",
                    target=taker.name,
                )
            )
    out.append(
        _opt(
            GUILD_BANK,
            RAID_NIGHT,
            "raid mana rune for the Raid Supplies tab",
            "R6",
            target="Raid Supplies",
            tab=GUILD_TAB_RAID,
        )
    )
    out.append(
        _opt(
            BANK_PERSONAL,
            RAID_NIGHT,
            "raid mana rune, tab full",
            "R6",
        )
    )
    if _mana_rune_vendor_safe(w, s, me) and _holder_under_floor_with_full_banks(w, me):
        out.append(
            _opt(
                SELL_VENDOR,
                ROOM,
                "raid mana rune: under bag floor with no room anywhere",
                "R6",
            )
        )
    return out


def _rule_mana_rune(w: _World, s: Stack, me: Member):
    """Dark Rune and Demonic Rune routing (#3731): mana users carry one stack
    of each; Warriors/Rogues/DKs may sell bound Demonic Rune under BAG_FLOOR;
    tradable Dark Rune goes to a caster/Raid Supplies/bank and sells under
    BAG_FLOOR only when no room exists anywhere."""
    if s.entry not in MANA_RUNES:
        return None
    out = []
    if me.class_id in _MANA_USER_CLASSES:
        out.append(
            _opt(
                KEEP_CARRY,
                RAID_NIGHT,
                "raid mana rune for healer or mana user",
                "R6",
                cap_group=("manarune", s.holder, s.entry, 1),
                carry_forced=True,
            )
        )
    if s.entry == DARK_RUNE and s.tradable:
        return out + _dark_rune_overflow_options(w, s, me)
    if (
        s.entry == DEMONIC_RUNE
        and me.class_id in ZERO_MANA_CLASSES
        and _mana_rune_vendor_safe(w, s, me)
    ):
        return [
            _opt(
                SELL_VENDOR,
                ROOM,
                "bound Demonic Rune on zero-mana class under bag floor",
                "R6",
            )
        ]
    out.append(
        _opt(
            BANK_PERSONAL,
            RAID_NIGHT,
            "soulbound raid mana rune: banked",
            "R6",
        )
    )
    return out


def _rule_raid(w: _World, s: Stack, me: Member):
    mana_rune = _rule_mana_rune(w, s, me)
    if mana_rune is not None:
        return mana_rune
    kind = raid_entries().get(s.entry)
    fire, fire_known = _raid_fire(w, s)
    if not fire_known and s.gear:
        return [
            _opt(
                KEEP_CARRY,
                EQUIPMENT,
                "fire resistance was not read; keep the gear",
                "R6",
                carry_forced=True,
            )
        ]
    if not kind and not fire:
        return None
    if not s.tradable:
        return [
            _opt(
                BANK_PERSONAL,
                RAID_NIGHT,
                "soulbound raid item: banked for the night",
                "R6",
            )
        ]
    name, trade = kind if kind else ("fire gear", "")
    # Reagents a member's own trade window uses are the trade's, not the raid's.
    if kind and kind[0] == "reagent" and s.entry in w.needs[s.holder]:
        return None
    out = []
    if w.ctx.raid_night:
        out.append(
            _opt(
                KEEP_CARRY,
                RAID_NIGHT,
                "Molten Core night: %s" % name,
                "R6",
                carry_forced=True,
            )
        )
    if trade and me.skill(trade) > 0:
        out.append(
            _opt(
                BANK_PERSONAL,
                RAID_NIGHT,
                "raid %s stock held by its crafter" % name,
                "R6",
            )
        )
    out.append(
        _opt(
            GUILD_BANK,
            RAID_NIGHT,
            "raid %s for the Raid Supplies tab" % name,
            "R6",
            target="Raid Supplies",
            tab=GUILD_TAB_RAID,
        )
    )
    out.append(_opt(BANK_PERSONAL, RAID_NIGHT, "raid %s, tab full" % name, "R6"))
    return out


def _food(s: Stack) -> bool:
    return s.item_class == C_CONSUMABLE and s.subclass == 5


# What a class makes with its own spells, by name: one of each is worth its
# slot. A stone may have one word before it, its rank ("Major Healthstone"),
# which leaves out "Glyph of Healthstone". Each mana gem is its own kind.
SPELL_MADE = {
    WARLOCK: ("Healthstone", "Soulstone", "Spellstone", "Firestone"),
    MAGE: ("Mana Agate", "Mana Jade", "Mana Citrine", "Mana Ruby"),
}


def _spell_made_kind(s: Stack, class_id: int) -> str:
    """The kind in SPELL_MADE this stack is for a member of the class, or ""."""
    kinds = SPELL_MADE.get(class_id, ())
    rankless = s.name.split(" ", 1)[-1]
    return next((k for k in kinds if k in (s.name, rankless)), "")


def _rule_spell_made(w: _World, s: Stack, me: Member):
    """A warlock's stones and a mage's mana gems stay with their maker, one of
    each kind, the best; a spare goes the way it went before. Destroyed for
    room they are made again within minutes, so the slot is never gained, and
    each round spends one of the guild's bag steps. Forced for that reason."""
    kind = _spell_made_kind(s, me.class_id)
    if not kind or not s.carried:
        return None
    best = max(
        (
            o
            for o in w.stacks
            if o.holder == s.holder
            and o.carried
            and _spell_made_kind(o, me.class_id) == kind
        ),
        key=lambda o: (o.req_level, o.entry, -o.index),
    )
    if s.key != best.key:
        return None
    why = "its own class spell makes it again"
    return [_opt(KEEP_CARRY, CONSUMABLE, why, "R7", carry_forced=True)]


def _held_drink(w: _World, s: Stack, me: Member) -> bool:
    """Whether this is one of the stacks that make up the DRINK_UNITS_HELD a
    mana user keeps to rest between pulls: the best drink its level may use
    first, then the biggest stack."""

    def drink(o: Stack) -> bool:
        return (
            o.holder == s.holder
            and o.carried
            and _food(o)
            and o.spell_category == restsupply.DRINK_CATEGORY
            and o.req_level <= me.level
        )

    if me.class_id not in restsupply.MANA_CLASS_IDS or not drink(s):
        return False

    def rank(o: Stack) -> tuple:
        return (-o.req_level, -o.count, o.entry, o.index)

    ahead = sum(o.count for o in w.stacks if drink(o) and rank(o) < rank(s))
    return ahead < DRINK_UNITS_HELD


def _rule_consumable(w: _World, s: Stack, me: Member):
    if s.item_class != C_CONSUMABLE:
        return None
    if s.entry in raidsupply.HONOR_POTIONS and s.carried:
        return [
            _opt(
                KEEP_CARRY,
                RAID_NIGHT,
                "raid combat potion: kept in bags for the raid",
                "R6",
                carry_forced=True,
            )
        ]
    if _held_drink(w, s, me):
        why = "drink for the rest between pulls"
        return [_opt(KEEP_CARRY, CONSUMABLE, why, "R7", carry_forced=True)]
    if _food(s):
        out = [
            _opt(
                KEEP_CARRY,
                CONSUMABLE,
                "food or drink for the run",
                "R7",
                cap_group=("food", s.holder, FOOD_STACKS_KEPT),
                cap_rank=(-s.count, s.entry, s.index),
            )
        ]
        out += _vendor_options(s, "R11", "surplus food with a price")
        if _destroy_allowed(s, w.ctx):
            out.append(
                _opt(DESTROY, ROOM, "surplus food: no price, replaced at will", "R12")
            )
        return out
    return None


def _rule_material(w: _World, s: Stack, me: Member):
    """Trade stock, then surplus. Trade goods, gems and plain reagents."""
    if s.item_class not in (C_TRADE, C_GEM, C_REAGENT, C_CONSUMABLE, C_MISC):
        return None
    if s.item_class == C_CONSUMABLE and s.subclass in (5,):
        return None
    if _is_lockbox(s):
        return None
    need = w.needs[s.holder].get(s.entry)
    trade = None
    now_units = next_units = 0
    if need:
        now_units, next_units = need["now"], need["next"]
        trade = "/".join(sorted(set(need["trades"])))
    else:
        band = band_need(me, s)
        if band:
            now_units, trade = 0, band
            next_units = BAND_KEEP
    if now_units or next_units:
        opts = []
        if now_units:
            opts.append(
                _opt(
                    KEEP_CARRY,
                    TRADE_NOW,
                    "%s skill-up stock" % trade,
                    "R7",
                    cap_group=("now", s.holder, s.entry, now_units),
                    cap_rank=(-s.count, s.index),
                    cap_units=True,
                )
            )
            opts.append(
                _opt(
                    BANK_PERSONAL,
                    TRADE_NOW,
                    "%s skill-up stock, banked while the bags are full" % trade,
                    "R7",
                    cap_group=("now", s.holder, s.entry, now_units),
                    cap_rank=(-s.count, s.index),
                    cap_units=True,
                )
            )
        if next_units:
            opts.append(
                _opt(
                    BANK_PERSONAL,
                    TRADE_NEXT,
                    "%s stock for the next range" % trade,
                    "R7",
                    cap_group=("next", s.holder, s.entry, next_units),
                    cap_rank=(-s.count, s.index),
                    cap_units=True,
                )
            )
        return opts + _surplus_material(w, s, me)
    return _surplus_material(w, s, me)


def _bank_if_worth(s: Stack, rule: str, goal=SURPLUS) -> list:
    if s.value >= BANK_WORTH or (s.item_class == C_GEM and s.quality >= 2):
        return [
            _opt(
                BANK_PERSONAL,
                goal,
                "worth more than a vendor sale; a taker may appear",
                rule,
            )
        ]
    return []


def _crafter_can_use(w: _World, s: Stack) -> bool:
    """Could a crafter in the family or the guild ever use this material?

    The vault is for stock a crafter will eat. A trade good or gem that no
    member's recipes use and that feeds no trade anyone works only fills a
    tab (measured on the dev realm: both vaults at 98 of 98, about three
    quarters of it stock no crafter could use), so it goes on to the market,
    the bank when it is worth one, and the vendor. Other kinds of item are
    not judged here and keep the old route.
    """
    if s.item_class == C_GEM:
        trades: tuple = ("jewelcrafting",)
    elif s.item_class == C_TRADE:
        trades = guildshare.FEEDS.get(s.subclass, ())
    else:
        return True
    if any(s.entry in w.needs[m.name] for m in w.members.values()):
        return True
    if any(m.skill(t) > 0 for m in w.members.values() for t in trades):
        return True
    return any(trade in trades for _name, trade, _skill in w.ctx.guild_crafters)


def _guild_reserve_safe(w: _World, s: Stack, me: Member) -> int:
    """Return the per-guild unit reserve if `s` passes every Slice D guard, else 0."""
    reserve = guild_reserve_for_entry(s.item_class, s.entry)
    if reserve <= 0 or not (s.carried and s.sell > 0 and s.quality <= 2):
        return 0
    if s.start_quest != 0 or s.quest_needed is True:
        return 0
    fire, fire_known = _raid_fire(w, s)
    if not fire_known or fire:
        return 0
    if s.entry in raid_entries() or s.entry in FIRE_PLAN_ENTRIES:
        return 0
    open_quests = w.ctx.open_quest_items
    if open_quests is None or s.entry in open_quests.get(me.name, frozenset()):
        return 0
    crafts = w.ctx.guild_craft_entries
    if crafts is None or s.entry in crafts:
        return 0
    return reserve


def _guild_reserve_vendor_option(w: _World, s: Stack, me: Member):
    """SELL_VENDOR option strictly capped to excess above the per-guild reserve (#3731)."""
    reserve = _guild_reserve_safe(w, s, me)
    if reserve <= 0:
        return None
    if w.ctx.member_guilds is None or w.ctx.guild_entry_totals is None:
        return None
    guild_id = w.ctx.member_guilds.get(me.name)
    if guild_id is None:
        return None
    total = w.ctx.guild_entry_totals.get((guild_id, s.entry))
    if total is None or int(total) <= reserve:
        return None
    if (
        w.ctx.loot_route is not None
        and w.loot_route(s.holder, s.guid) != lootpolicy.VENDOR
    ):
        return None
    excess = int(total) - reserve
    return _opt(
        SELL_VENDOR,
        SURPLUS,
        "guild holds %d, above %d reserve" % (int(total), reserve),
        "R10",
        cap_group=("guildreserve", guild_id, s.entry, excess),
        cap_units=True,
        cap_strict=True,
    )


def _surplus_material(w: _World, s: Stack, me: Member) -> list:
    out = []
    reserve_sale = _guild_reserve_vendor_option(w, s, me)
    if reserve_sale is not None:
        if s.tradable:
            out += _market_options(w, s, "R11")
        out.append(reserve_sale)
    if s.tradable and w.worker_of(s.holder, s):
        who = w.worker_of(s.holder, s)
        out.append(
            _opt(
                GIVE, SURPLUS, "%s works the trade that uses it" % who, "R7", target=who
            )
        )
    guild_who = w.guild_worker(s) if s.tradable else None
    if guild_who:
        out.append(
            _opt(
                GIVE,
                SURPLUS,
                "guildmate %s works a trade that uses it" % guild_who,
                "R10",
                target=guild_who,
            )
        )
    if s.tradable:
        if _crafter_can_use(w, s):
            out.append(
                _opt(
                    GUILD_BANK,
                    SURPLUS,
                    "surplus material for the Materials tab",
                    "R10",
                    target="Materials",
                    tab=GUILD_TAB_MATERIALS,
                )
            )
        if reserve_sale is None:
            out += _market_options(w, s, "R11")
    out += _bank_if_worth(s, "R10")
    if guild_reserve_for_entry(s.item_class, s.entry) == 0:
        out += _vendor_options(s, "R10", "surplus past every trade's need")
    if not out:
        out.append(_opt(BANK_PERSONAL, SURPLUS, "no buyer and no price", "R10"))
        if _destroy_allowed(s, w.ctx):
            out.append(_opt(DESTROY, ROOM, "no vendor price and nobody's use", "R12"))
    return out


def _market_options(w: _World, s: Stack, rule: str) -> list:
    if w.ctx.house_closed or s.auction_blocked:
        return []
    quote = w.ctx.market.get(s.entry)
    if not quote or s.sell <= 0 or not s.tradable:
        return []
    price = int(quote[0])
    net = price * (100 - AUCTION_CUT_PERCENT) // 100
    factor = AUCTION_BEATS_VENDOR_BY
    if w.ctx.previous.get((s.holder, s.entry)) == AUCTION:
        factor = AUCTION_HOLD_FACTOR
    gain = (net - s.sell) * max(1, s.count)
    if net >= factor * s.sell and gain >= AUCTION_MIN_GAIN:
        return [
            _opt(
                AUCTION,
                SURPLUS,
                "market %d beats vendor %d by %dx or more" % (price, s.sell, factor),
                rule,
            )
        ]
    return []


def _full_banks_gear_stack_eligible(s: Stack) -> bool:
    """Green gear with a price, or soulbound blue gear with a price; never epics or unread."""
    if not (s.carried and s.gear and s.loc != WORN and s.sell > 0):
        return False
    if s.quality >= 4 or s.bind not in _KNOWN_BINDS or s.soulbound is None:
        return False
    return s.quality == 2 or (s.quality == 3 and not s.tradable)


def _full_banks_gear_safe_from_quest_and_raid(w: _World, s: Stack, me: Member) -> bool:
    """Fail closed if a quest or raid fire-resistance rule claims or leaves `s` unread."""
    if s.item_class == C_QUEST or s.quest_needed is True:
        return False
    open_quests = w.ctx.open_quest_items
    if open_quests is None or s.entry in open_quests.get(me.name, frozenset()):
        return False
    fire, fire_known = _raid_fire(w, s)
    return fire_known and not fire and s.entry not in raid_entries()


def _holder_under_floor_with_full_banks(w: _World, me: Member) -> bool:
    """True only when free slots (< BAG_FLOOR), personal bank, and guild bank are all read full."""
    if w.ctx.free_slots_read is not None and me.name not in w.ctx.free_slots_read:
        return False
    if w.free_now.get(me.name, BAG_FLOOR) >= BAG_FLOOR:
        return False
    return (
        w.ctx.bank_read
        and me.bank_slots <= BANK_RESERVE
        and w.ctx.guild_bank_full is True
    )


def _full_banks_gear_vendor_allowed(
    w: _World, s: Stack, me: Member, *, has_sib_upgrade: bool = False
) -> bool:
    """Last-option SELL_VENDOR for surplus gear when both banks are read full (#3731)."""
    if not _full_banks_gear_stack_eligible(s):
        return False
    if not _full_banks_gear_safe_from_quest_and_raid(w, s, me):
        return False
    if s.req_level > me.level and wearable(s, me):
        return False
    if not w.ctx.worn_read or (s.tradable and has_sib_upgrade):
        return False
    if not _holder_under_floor_with_full_banks(w, me):
        return False
    return (
        w.ctx.loot_route is None or w.loot_route(s.holder, s.guid) == lootpolicy.VENDOR
    )


def _gear_surplus(
    w: _World, s: Stack, me: Member, why: str, *, has_sib_upgrade: bool = False
) -> list:
    """Gear nobody in the family will wear. Never lose a rare or epic."""
    out = []
    de = _disenchant_option(w, s, me)
    if de:
        out.append(de)
    if s.tradable and s.quality >= GEAR_BANK_MIN_QUALITY:
        out += _market_options(w, s, "R8")
        out.append(
            _opt(
                GUILD_BANK,
                GEAR_LATER,
                "%s: uncommon or better gear for the Gear for Later tab" % why,
                "R8",
                target="Gear for Later",
                tab=GUILD_TAB_GEAR,
            )
        )
    elif s.tradable:
        out += _market_options(w, s, "R8")
    if s.quality >= 4:
        out.append(_opt(BANK_PERSONAL, GEAR_LATER, "epic gear is never sold", "R8"))
        return out
    out += _vendor_options(s, "R8", why)
    if _full_banks_gear_vendor_allowed(w, s, me, has_sib_upgrade=has_sib_upgrade):
        if not any(o.route == BANK_PERSONAL for o in out):
            out.append(
                _opt(BANK_PERSONAL, ROOM, "%s: personal bank before sale" % why, "R8")
            )
        out.append(
            _opt(
                SELL_VENDOR,
                ROOM,
                "%s: bags under floor and personal and guild banks are full" % why,
                "R8",
            )
        )
    if not out:
        out.append(_opt(BANK_PERSONAL, ROOM, "no price and no wearer", "R8"))
        if _destroy_allowed(s, w.ctx):
            out.append(
                _opt(
                    DESTROY,
                    ROOM,
                    "no vendor price, no wearer, not bound for anyone",
                    "R12",
                )
            )
    return out


def expected_auction_copper(quote, sell: int) -> int:
    """What one unit is worth, the ONE price the loot policy judges "trash" by
    and the plan defers to: the market quote `(copper per unit, live
    listings)` net of the house cut, never below the vendor price (a quote
    under what a vendor pays says the market is thin, not that the piece is
    cheap); with no quote, the least the plan wants before it lists at all
    (the vendor price times AUCTION_BEATS_VENDOR_BY)."""
    vendor = max(0, int(sell or 0))
    if quote:
        return max(vendor, int(quote[0]) * (100 - AUCTION_CUT_PERCENT) // 100)
    return vendor * AUCTION_BEATS_VENDOR_BY


def _disenchant_option(w: _World, s: Stack, me: Member):
    if s.quality < 2 or s.quality > 4 or not s.gear:
        return None
    if w.ctx.loot_route is not None and w.loot_route(s.holder, s.guid) != DISENCHANT:
        # The guild loot policy decides what is trash: an upgrade for a
        # guildmate, or a piece worth shelving, is not broken down here.
        return None
    need = disenchant_need(s)
    if need is None:
        return None
    if w.ctx.loot_route is None and s.value >= DE_VENDOR_CEILING:
        # Only a plan with no policy wired in judges worth itself. With the
        # policy, its expected value and its one ceiling (lootpolicy.
        # TRASH_CEILING) already decided, so the two cannot disagree.
        return None
    if me.skill("enchanting") >= need:
        return _opt(
            DISENCHANT,
            SURPLUS,
            "enchanting %d breaks down ilvl %d"
            % (me.skill("enchanting"), s.item_level),
            "R8",
        )
    return _give_to_enchanter(w, s, need)


def _give_to_enchanter(w: _World, s: Stack, need: int):
    """The policy named this copy trash but its holder cannot break it down:
    hand it to the enchanter (highest skill, then name) whose Enchanting
    reaches `need`, as the sale path's give does. Only a piece that can leave
    the holder, and only an enchanter the plan knows."""
    if not s.tradable or w.ctx.loot_route is None:
        return None
    able = sorted(
        (-skill, name)
        for name, skill, _family in w.enchanters
        if name != s.holder and skill >= need
    )
    if not able:
        return None
    who = able[0][1]
    return _opt(
        GIVE,
        SURPLUS,
        "%s's Enchanting %d breaks down ilvl %d" % (who, -able[0][0], s.item_level),
        "R8",
        target=who,
    )


def _rule_gear(w: _World, s: Stack, me: Member):
    if not s.gear:
        return None
    if (
        s.quality == 2
        and s.tradable
        and s.sell > 0
        and w.loot_route(s.holder, s.guid) == lootpolicy.VENDOR
    ):
        return [
            _opt(
                SELL_VENDOR,
                ROOM,
                "uncommon gear nobody in the guild wears as an upgrade",
                "R8",
            )
        ]
    own = wanted_by(s, me)
    sibs = []
    if s.tradable:
        for m in w.siblings(s.holder):
            when = wanted_by(s, m)
            if when:
                sibs.append((0 if when == "now" else 1, m.level, m.name, m))
        sibs.sort()
    out = []
    if own:
        rank = (0 if own == "later" else 1, -s.item_level, -s.quality, s.index)
        out.append(
            _opt(
                BANK_PERSONAL,
                EQUIPMENT if own == "now" else GEAR_LATER,
                "wearable by its holder (%s), gear pass has not judged it: second set"
                % own,
                "R4",
                cap_group=("spare", s.holder, SPARE_SET_MAX),
                cap_rank=rank,
            )
        )
    if sibs:
        when, _lvl, _name, sib = sibs[0]
        if when == 0:
            out.append(
                _opt(
                    GIVE,
                    FAMILY_UPGRADE,
                    "%s can wear it now" % sib.name,
                    "R8",
                    target=sib.name,
                )
            )
        else:
            out.append(
                _opt(
                    GUILD_BANK,
                    GEAR_LATER,
                    "for %s at level %d" % (sib.name, s.req_level),
                    "R8",
                    target="Gear for Later",
                    tab=GUILD_TAB_GEAR,
                )
            )
            out.append(
                _opt(
                    GIVE,
                    FAMILY_UPGRADE,
                    "%s will wear it at level %d" % (sib.name, s.req_level),
                    "R8",
                    target=sib.name,
                )
            )
    if s.bind == BIND_PICKUP and not own:
        why = "soulbound and outgrown or unwearable by its holder"
    else:
        why = "nobody in the family will wear it"
    out += _gear_surplus(w, s, me, why, has_sib_upgrade=bool(sibs))
    return out


def _member_knows(w: _World, name: str, s: Stack) -> bool:
    """True when `known_spells` was read and confirms `name` already knows `s.spell_id`."""
    if s.spell_id <= 0 or w.ctx.known_spells is None:
        return False
    spells = w.ctx.known_spells.get(name)
    return spells is not None and s.spell_id in spells


def within_next_skill_range(skill: int, rank: int) -> bool:
    """True when a crafter at `skill` can reach `rank` now or in the next skill tier."""
    return skill > 0 and rank <= range_top(skill) + RANGE


_within_next_skill_range = within_next_skill_range


def _matches_class(class_id: int, allowable_class: int) -> bool:
    return class_id > 0 and (allowable_class & (1 << (class_id - 1))) != 0


def _recipe_member_option(
    w: _World, s: Stack, me: Member, trade: str | None, rank: int
):
    if not trade or _member_knows(w, me.name, s):
        return None
    skill = me.skill(trade)
    if not _within_next_skill_range(skill, rank):
        return None
    goal = TRADE_NOW if rank <= skill else TRADE_NEXT
    return _opt(
        KEEP_CARRY if goal == TRADE_NOW else BANK_PERSONAL,
        goal,
        "%s recipe for holder skill %d (needs %d)" % (trade, skill, rank),
        "R9",
    )


def _recipe_sibling_option(w: _World, s: Stack, trade: str | None, rank: int):
    if not trade or not s.tradable:
        return None
    for sib in w.siblings(s.holder):
        if _within_next_skill_range(sib.skill(trade), rank) and not _member_knows(
            w, sib.name, s
        ):
            return _opt(
                GIVE,
                RECIPE,
                "%s works %s and can reach it within the next skill range"
                % (sib.name, trade),
                "R9",
                target=sib.name,
            )
    return None


def _recipe_guild_option(w: _World, s: Stack, trade: str | None, rank: int):
    """A guildmate who can learn it now or within the next skill range."""
    if not trade or not s.tradable:
        return None
    reachable = sorted(
        (-skill, name)
        for name, gtrade, skill in w.ctx.guild_crafters
        if gtrade == trade
        and _within_next_skill_range(skill, rank)
        and not _member_knows(w, name, s)
    )
    if not reachable:
        return None
    skill, name = -reachable[0][0], reachable[0][1]
    if skill < rank and trade in w.ctx.assigned_trades:
        return None
    when = (
        "can learn it now"
        if skill >= rank
        else "can reach it within the next skill range"
    )
    return _opt(
        GIVE,
        RECIPE,
        "guildmate %s works %s at %d and %s (needs %d)"
        % (name, trade, skill, when, rank),
        "R9",
        target=name,
    )


def _skill_gap(w: _World, trade: str, rank: int) -> int:
    """Points the best worker of the trade is short of this rank."""
    best = _best_trade_skill(w, trade)
    return max(0, rank - best)


def _best_trade_skill(w: _World, trade: str) -> int:
    return max(
        [sk for _n, t, sk in w.ctx.guild_crafters if t == trade]
        + [m.skill(trade) for m in w.members.values()],
        default=0,
    )


def _recipe_seat_option(w: _World, s: Stack, trade: str | None, rank: int):
    """Keep a reachable assigned-trade recipe in the vault, nearest first."""
    if not trade or trade not in w.ctx.assigned_trades or not s.tradable:
        return None
    family = w.members[s.holder].family
    if not _within_next_skill_range(_best_trade_skill(w, trade), rank):
        return None
    gap = _skill_gap(w, trade, rank)
    return _opt(
        GUILD_BANK,
        RECIPE,
        "%s is an assigned seat trade, %d skill points short: kept for it"
        % (trade, gap),
        "R9",
        target="Materials",
        tab=GUILD_TAB_MATERIALS,
        cap_group=("seatrecipes", family, SEAT_RECIPE_CEILING),
        cap_rank=(gap, s.entry, s.index),
    )


def _recipe_exit_options(w: _World, s: Stack, rule: str = "R9") -> list:
    """List a recipe no family or guild crafter can reach within its next
    skill range; after two failures the holder's item may go to a vendor. A
    rare or better recipe stays out of the house and the vendor (#2605)."""
    if s.quality > 2:
        return []
    return _listing_options(
        w,
        s,
        rule,
        "no family member or guild crafter can reach it: listed by its holder",
        RECIPE,
    )


def _recipe_raid_options():
    return [
        _opt(
            GUILD_BANK,
            RAID_NIGHT,
            "raid recipe: never sold",
            "R9",
            target="Raid Supplies",
            tab=GUILD_TAB_RAID,
        ),
        _opt(BANK_PERSONAL, RAID_NIGHT, "raid recipe: never sold", "R9"),
    ]


def _outside_class_book_route(w: _World, s: Stack, future_taker: bool):
    """Route a class book via outside guildmates, banking when roster or spells are unread."""
    if w.ctx.guild_class_members is None:
        return [_opt(BANK_PERSONAL, RECIPE, "class book, guild roster unread", "R9")]
    guild = raidteams.guild_of(w.members) or raidteams.guild_of(
        m[0] for m in w.ctx.guild_class_members
    )
    raid_seats = (
        frozenset(seat.name for seat in raidteams.seats(guild))
        if guild
        else frozenset()
    )
    for name, cls_id, level, _online in sorted(
        w.ctx.guild_class_members,
        key=lambda m: (m[0] not in raid_seats, not m[3], m[0]),
    ):
        if not _matches_class(cls_id, s.allowable_class) or _member_knows(w, name, s):
            continue
        if level >= s.req_level:
            return [
                _opt(
                    GIVE,
                    RECIPE,
                    "class book for guildmate %s" % name,
                    "R9",
                    target=name,
                )
            ]
        future_taker = True
    if w.ctx.known_spells is None or future_taker:
        return [_opt(BANK_PERSONAL, RECIPE, "class book, no matching member", "R9")]
    out = _recipe_exit_options(w, s)
    out.append(_opt(BANK_PERSONAL, RECIPE, "class book, already known by guild", "R9"))
    return out


def _class_book_options(w: _World, s: Stack, me: Member):
    """Plan personal learning, sibling/guildmate gifting, or safe exit for a class book."""
    if _matches_class(me.class_id, s.allowable_class) and not _member_knows(
        w, me.name, s
    ):
        if me.level >= s.req_level:
            return [_opt(KEEP_CARRY, RECIPE, "class book for %s" % me.name, "R9")]
        return [
            _opt(
                BANK_PERSONAL,
                RECIPE,
                "class book for %s at level %d" % (me.name, s.req_level),
                "R9",
            )
        ]
    if not s.tradable:
        return [_opt(BANK_PERSONAL, RECIPE, "class book, bound", "R9")]
    future_taker = False
    for sib in w.siblings(s.holder):
        if not _matches_class(sib.class_id, s.allowable_class) or _member_knows(
            w, sib.name, s
        ):
            continue
        if sib.level >= s.req_level:
            return [
                _opt(
                    GIVE,
                    RECIPE,
                    "class book for %s" % sib.name,
                    "R9",
                    target=sib.name,
                )
            ]
        future_taker = True
    return _outside_class_book_route(w, s, future_taker)


def _rule_recipe(w: _World, s: Stack, me: Member):
    if s.item_class != C_RECIPE:
        return None
    if s.required_skill_rank is None:
        return [
            _opt(
                KEEP_CARRY,
                RECIPE,
                "recipe skill rank was not read; keep the recipe",
                "R9",
                carry_forced=True,
            )
        ]
    rank = s.required_skill_rank
    # Group 3: class books and Dire Maul librams (RequiredSkill == 0, subclass 0).
    if s.required_skill == 0 and rank == 0 and s.subclass == 0:
        if s.name.startswith("Libram of "):
            return _recipe_raid_options()
        if s.allowable_class > 0:
            return _class_book_options(w, s, me)
    trade = RECIPE_TRADE.get(s.subclass)
    drop = s.entry in raidsupply.DROP_RECIPES
    # Group 1: the holder's trade keeps recipes within its next skill range.
    member_option = _recipe_member_option(w, s, me, trade, rank)
    if member_option:
        return [member_option]
    # Group 2: reachable crafter, else auction, then vendor after two failures.
    out = []
    sibling_option = _recipe_sibling_option(w, s, trade, rank)
    if sibling_option:
        out.append(sibling_option)
    if drop:
        return out + _recipe_raid_options()
    guild_option = _recipe_guild_option(w, s, trade, rank)
    if guild_option:
        out.append(guild_option)
    seat_option = _recipe_seat_option(w, s, trade, rank)
    if seat_option:
        out.append(seat_option)
    out += _recipe_exit_options(w, s)
    out += _bank_if_worth(s, "R9", RECIPE)
    if not out:
        out.append(_opt(BANK_PERSONAL, RECIPE, "recipe, no taker and no price", "R9"))
    return out


def _is_lockbox(s: Stack) -> bool:
    """Whether `s` is a carried or banked lockbox (`item_class == C_MISC`)."""
    if s.item_class != C_MISC:
        return False
    if s.lock_id is not None:
        return s.lock_id > 0
    return s.subclass == 0 and s.name.endswith("Lockbox")


def _seat_lockbox_vendor_allowed(w: _World, s: Stack, me: Member) -> bool:
    """Whether a non-rogue raid seat under BAG_FLOOR may vendor a lockbox (#3731)."""
    if not (s.carried and s.sell > 0 and s.quality <= 2):
        return False
    if s.lock_id is None or s.lock_id <= 0 or s.start_quest != 0:
        return False
    fire, fire_known = _raid_fire(w, s)
    if not fire_known or fire or s.quest_needed is True:
        return False
    open_quests = w.ctx.open_quest_items
    if open_quests is None or s.entry in open_quests.get(me.name, frozenset()):
        return False
    if w.ctx.free_slots_read is not None and me.name not in w.ctx.free_slots_read:
        return False
    if w.free_now.get(me.name, BAG_FLOOR) >= BAG_FLOOR:
        return False
    return (
        w.ctx.loot_route is None or w.loot_route(s.holder, s.guid) == lootpolicy.VENDOR
    )


def _seat_lockbox_options(w: _World, s: Stack, me: Member) -> list:
    """Raid-seat lockbox rule (#3731): rogues keep and open their own;
    non-rogues sell under BAG_FLOOR and keep otherwise. Never mailed or given."""
    if me.class_id == ROGUE:
        return [
            _opt(
                KEEP_CARRY,
                SURPLUS,
                "rogue raid seat opens its own lockbox",
                "R11",
                carry_forced=True,
            )
        ]
    if _seat_lockbox_vendor_allowed(w, s, me):
        return [
            _opt(
                SELL_VENDOR,
                ROOM,
                "non-rogue raid seat lockbox under bag floor",
                "R11",
            )
        ]
    return [
        _opt(
            KEEP_CARRY,
            SURPLUS,
            "raid seat lockbox kept (no mail; bags at or above floor or guard held)",
            "R11",
            carry_forced=True,
        )
    ]


def _family_lockbox_options(w: _World, s: Stack, me: Member) -> list:
    """Head-family lockbox routing: rogue keeps own, sibling rogue gets GIVE,
    or a family with no rogue sells under BAG_FLOOR (#3731)."""
    if me.class_id == ROGUE:
        return [
            _opt(
                KEEP_CARRY,
                SURPLUS,
                "family rogue opens its own lockbox",
                "R7",
                carry_forced=True,
            )
        ]
    for m in w.members.values():
        if m.class_id == ROGUE and m.family == me.family and m.name != s.holder:
            return [
                _opt(
                    GIVE,
                    SURPLUS,
                    "%s is the family rogue" % m.name,
                    "R7",
                    target=m.name,
                )
            ]
    if _seat_lockbox_vendor_allowed(w, s, me):
        return [
            _opt(
                SELL_VENDOR,
                ROOM,
                "no rogue in family; lockbox under bag floor",
                "R11",
            )
        ]
    return []


def _rule_misc(w: _World, s: Stack, me: Member):
    if w.ctx.seat_mode and _is_lockbox(s):
        return _seat_lockbox_options(w, s, me)
    out = []
    if _is_lockbox(s):
        out += _family_lockbox_options(w, s, me)
    out += _market_options(w, s, "R11")
    out += _vendor_options(s, "R11", "vendor goods, nobody needs it")
    if not out:
        out.append(_opt(BANK_PERSONAL, ROOM, "no price", "R12"))
        if _destroy_allowed(s, w.ctx):
            out.append(_opt(DESTROY, ROOM, "no vendor price and no use", "R12"))
    return out


_RULES = (
    _rule_basics,
    _rule_quest,
    _rule_spell_made,
    _rule_bag,
    _rule_gear_now,
    _rule_tool,
    _rule_class_reagent,
    _rule_raid,
    _rule_consumable,
    _rule_material,
    _rule_gear,
    _rule_recipe,
    _rule_misc,
)


def options_for(w: _World, s: Stack) -> list:
    me = w.members[s.holder]
    for rule in _RULES:
        got = rule(w, s, me)
        if got:
            options = _with_banker(w, s, _terminal(w, s, got))
            return _stick(w, s, _banked_stays(s, options))
    return [
        _opt(KEEP_CARRY, EQUIPMENT, "no rule claimed it: kept", "R1", carry_forced=True)
    ]


# A stack worth less than this (copper) is junk the vendor takes, not a banker.
BANKER_MIN_COPPER = 1_000


def _banker_worthy(s: Stack) -> bool:
    """A tradable, carried stack worth a banker's slot: not true junk."""
    if not s.carried or not s.tradable or s.quality < 1:
        return False
    return (
        s.value >= BANKER_MIN_COPPER
        or s.quality >= 2
        or s.item_class in (C_RECIPE, C_GEM, C_TRADE)
    )


def _with_banker(w: "_World", s: Stack, options: list) -> list:
    """Offer the guild's bankers before any irreversible route.

    After keep, bank, vault, give and listing, and ahead of a vendor sale,
    a disenchant or a destroy, a stack worth keeping goes to a banker when the
    family's bankers have room. Without a banker nothing changes.
    """
    family = w.members[s.holder].family
    if w.ctx.banker_free.get(family, 0) <= 0 or not _banker_worthy(s):
        return options
    offer = _opt(
        BANKER,
        ROOM,
        "no room here and worth keeping: mailed to a banker of the guild",
        "R13",
        target="banker",
    )
    at = next((i for i, o in enumerate(options) if o.route in IRREVERSIBLE), None)
    if at is None:
        return [*options, offer]
    return [*options[:at], offer, *options[at:]]


_TERMINAL = frozenset({KEEP_CARRY, BANK_PERSONAL, SELL_VENDOR, DISENCHANT, DESTROY})


def _terminal(w: _World, s: Stack, options: list) -> list:
    """Every chain ends somewhere that has room: bank, then destroy if safe.

    A guild tab, a gift or a listing can all be full or refused; without this a
    stack whose only options were those would sit where it is, unexplained.
    """
    if any(o.route in _TERMINAL for o in options):
        return options
    options = list(options) + [
        _opt(BANK_PERSONAL, ROOM, "no taker and no price: banked", "R12")
    ]
    if _destroy_allowed(s, w.ctx):
        options.append(_opt(DESTROY, ROOM, "no vendor price and no use", "R12"))
    return options


def _banked_stays(s: Stack, options: list) -> list:
    """No route fetches a stack out of the bank, so a banked stack that would be
    carried stays banked (a data and executor gap, see docs/ITEM_PLAN.md)."""
    if not s.banked:
        return options
    out = []
    for o in options:
        if o.route == KEEP_CARRY:
            o = replace(
                o,
                route=BANK_PERSONAL,
                carry_forced=False,
                reason=o.reason + "; stays banked",
            )
        out.append(o)
    return out


def _stick(w: _World, s: Stack, options: list) -> list:
    """Hysteresis against last pass's route (see the module docstring)."""
    prev = w.ctx.previous.get((s.holder, s.entry))
    if not prev or prev == options[0].route:
        return options
    first = options[0]
    tier = TIER[first.goal]
    if prev in (BANK_PERSONAL, GUILD_BANK) and first.route == KEEP_CARRY:
        if not first.carry_forced:
            return _front(options, prev)
    if prev in IRREVERSIBLE and tier < MANDATORY_TIER and not first.carry_forced:
        return _front(options, prev)
    return options


def _front(options: list, route: str) -> list:
    pick = [o for o in options if o.route == route]
    if not pick:
        return options
    rest = [o for o in options if o is not pick[0]]
    return [pick[0]] + rest


# ---------------------------------------------------------------------------
# Allocation.


def _priority(s: Stack, opt: Option) -> tuple:
    per_slot = s.value
    if opt.cap_group and opt.cap_group[0] == "seatrecipes":
        # The vault's seat recipes go in nearest-learnable first (#2605).
        per_slot = SEAT_RANK_BASE - opt.cap_rank[0]
    return (TIER[opt.goal], per_slot)


def plan(
    stacks: Iterable[Stack], members: Iterable[Member], ctx: Context | None = None
) -> Plan:
    """The plan for every stack of every member. Deterministic."""
    ctx = replace(ctx, history_holds=set()) if ctx is not None else Context()
    stacks = sorted(stacks, key=lambda s: s.key)
    members = sorted(members, key=lambda m: m.name)
    w = _World(stacks, members, ctx)
    todo = [s for s in stacks if s.holder in w.members]
    opts = {s.key: options_for(w, s) for s in todo}
    pinned: set = set()
    result: dict = {}
    for _ in range(4):
        result, stuck = _allocate(w, todo, opts, pinned)
        newly = {k for k in stuck if k not in pinned}
        if not newly:
            break
        pinned |= newly
    out = tuple(_to_decision(s, result[s.key], opts[s.key], ctx) for s in todo)
    _log_history_holds(out, {s.key: s for s in todo}, ctx)
    return Plan(out, tuple(members))


def _log_history_holds(decisions, stacks_by_key, ctx: Context) -> None:
    """One line per stack destroy refused because history was unread.

    The route is the one this plan chose. bank_full is 1 when that route
    did not take a bank slot here. The allocate loop may have run more than
    once; the set already holds each stack once.
    """
    if not ctx.history_holds:
        return
    chosen = {d.key: d for d in decisions}
    for key in sorted(ctx.history_holds):
        decision = chosen.get(key)
        stack = stacks_by_key.get(key)
        if decision is None or stack is None:
            continue
        bank_full = 0 if decision.route in (BANK_PERSONAL, GUILD_BANK) else 1
        log.info(
            "item plan: history unread holder=%s guid=%d sell=%d bank_full=%d route=%s",
            stack.holder,
            stack.guid,
            stack.sell,
            bank_full,
            decision.route,
        )


def _allocate(w: _World, todo: list, opts: dict, pinned: set):
    members = w.members
    carried_now = {m: 0 for m in members}
    for s in todo:
        if s.carried:
            carried_now[s.holder] += 1
    free_now = {m: members[m].carried_slots - carried_now[m] for m in members}
    forced = {m: 0 for m in members}
    for s in todo:
        o = opts[s.key][0]
        if s.carried and (o.route == KEEP_CARRY and (o.carry_forced or s.loc == WORN)):
            forced[s.holder] += 1
    reserve = {
        m: max(0, min(INBOUND_CAP, int(w.ctx.inbound.get(m, 0) or 0))) for m in members
    }
    limit = {
        m: members[m].carried_slots
        - reserve[m]
        - (TARGET_FREE if free_now[m] < TRIGGER_FREE + reserve[m] else TRIGGER_FREE)
        for m in members
    }
    carry_used = {m: 0 for m in members}
    bank_cap = {m: members[m].bank_slots - BANK_RESERVE for m in members}
    bank_used = {m: 0 for m in members}
    tab_used: dict = {}
    incoming = {m: 0 for m in members}
    groups: dict = {}
    spare_bag_gain = {m: 0 for m in members}
    result: dict = {}
    stuck: set = set()
    order = sorted(
        todo,
        key=lambda s: (
            0 if s.key in pinned else 1,
            -_priority(s, opts[s.key][0])[0],
            -_priority(s, opts[s.key][0])[1],
            s.key,
        ),
    )
    for s in order:
        chosen = None
        skipped: list = []
        options = opts[s.key]
        if s.key in pinned:
            place = KEEP_CARRY if s.carried else BANK_PERSONAL
            fixed = [
                replace(
                    o,
                    reason="%s: no destination had room, stays (%s)"
                    % (NO_ROOM, o.reason),
                    rule="R0",
                )
                for o in options
                if o.route == place
            ] or [_opt(place, ROOM, NO_ROOM + ": no destination had room: stays", "R0")]
            options = fixed
        for o in options:
            args = (
                groups,
                carry_used,
                forced,
                limit,
                bank_used,
                bank_cap,
                tab_used,
                incoming,
                free_now,
                spare_bag_gain,
            )
            ok, why = _feasible(w, s, o, *args)
            if not ok and o.route == GUILD_BANK:
                o, ok = _overflow_tab(w, s, o, args)
            if ok:
                chosen = o
                break
            skipped.append("%s: %s" % (o.route, why))
        if chosen is None:
            place = KEEP_CARRY if s.carried else BANK_PERSONAL
            chosen = _opt(
                place,
                ROOM,
                "%s: no destination had room (%s): stays put"
                % (NO_ROOM, "; ".join(skipped)),
                "R0",
            )
            stuck.add(s.key)
            if s.carried:
                carry_used[s.holder] += 1
            else:
                bank_used[s.holder] += 1
        else:
            _commit(
                w,
                s,
                chosen,
                groups,
                carry_used,
                bank_used,
                tab_used,
                incoming,
                spare_bag_gain,
                bank_cap,
            )
        result[s.key] = (chosen, tuple(skipped))
    return result, stuck


def _feasible(
    w,
    s,
    o,
    groups,
    carry_used,
    forced,
    limit,
    bank_used,
    bank_cap,
    tab_used,
    incoming,
    free_now,
    spare_bag_gain,
):
    m = s.holder
    if o.cap_group:
        gid, size = o.cap_group[:-1], o.cap_group[-1]
        used = groups.get(gid, [])
        if not _in_cap(used, o, size, s.count):
            return False, "its share of %s is full" % (gid[0],)
    if o.route == KEEP_CARRY:
        if o.carry_forced or s.loc == WORN:
            return True, ""
        if forced[m] + carry_used[m] >= limit[m]:
            return False, "carried bags are at their budget"
        return True, ""
    if o.route == BANK_PERSONAL:
        cap = bank_cap[m] + spare_bag_gain[m]
        if o.cap_group and o.cap_group[0] == "bankbag":
            return True, ""
        if bank_used[m] >= cap:
            return False, "personal bank is full"
        if s.item_class not in (C_QUEST, C_RECIPE) and s.sell <= 0 and o.goal == ROOM:
            if cap - bank_used[m] <= BANK_JUNK_FLOOR:
                return False, "junk does not take the last bank slots"
        return True, ""
    if o.route == GUILD_BANK:
        return _guild_tab_check(w, w.members[m].family, o.tab, tab_used)
    if o.route == BANKER:
        key = ("banker", w.members[m].family)
        if tab_used.get(key, 0) >= w.ctx.banker_free.get(key[1], 0):
            return False, "the bankers have no room"
        return True, ""
    if o.route == GIVE:
        r = w.members.get(o.target)
        if r is None:
            return True, ""  # a guildmate: mail
        room = free_now[r.name] - incoming[r.name]
        if room <= GIVE_FLOOR:
            return False, "%s has no room" % r.name
        return True, ""
    return True, ""


def _overflow_tab(w, s, o, args) -> tuple:
    """`(option, True)` for another bought tab with room when `o`'s tab is full.

    THE PLAN HAD ONE TAB PER OPTION (wow-dev, 2026-11-15): both guilds stood at
    98 of 98 in Materials with a second tab bought and empty, and every
    recipe and keeper logged "guild bank tab is full". The bank pass already
    overflowed (#2657); this does the same for the plan. Never into or out of
    the raid tab, which holds the raid's supplies and nothing else, and only
    a tab the guild bought (a tab absent from the setup read has no room).
    """
    if o.tab == GUILD_TAB_RAID:
        return o, False
    family = w.members[s.holder].family
    bought = sorted(t for f, t in w.ctx.guild_free if f == family)
    for tab in bought:
        if tab in (o.tab, GUILD_TAB_RAID):
            continue
        alt = replace(
            o,
            tab=tab,
            reason="%s (tab %d was full, tab %d has room)" % (o.reason, o.tab, tab),
        )
        if _feasible(w, s, alt, *args)[0]:
            return alt, True
    return o, False


def _guild_tab_check(w, family: str, tab: int, tab_used: dict) -> tuple:
    """Whether the family's guild bank tab can take one more stack.

    A TAB THE GUILD NEVER BOUGHT IS NOT A FULL ONE: the setup read names every
    bought tab, so a family with tabs read and this one absent has simply not
    bought it (wow-dev: the third tab, 2026-11-15).
    """
    key = (family, tab)
    if key not in w.ctx.guild_free and any(k[0] == family for k in w.ctx.guild_free):
        return False, "guild bank tab %d is not bought" % tab
    if tab_used.get(key, 0) >= w.ctx.guild_free.get(key, 0):
        return False, "guild bank tab is full"
    return True, ""


def _in_cap(used: list, o: Option, size: int, count: int = 1) -> bool:
    """Is there room in the group. Whole stacks: one may cross the line unless
    `o.cap_strict` asks never to exceed `size`."""
    if o.cap_units:
        total = sum(u for _k, u in used)
        return (total + count <= size) if o.cap_strict else (total < size)
    return len(used) < size


def _commit(
    w, s, o, groups, carry_used, bank_used, tab_used, incoming, spare_bag_gain, bank_cap
):
    m = s.holder
    if o.cap_group:
        gid = o.cap_group[:-1]
        groups.setdefault(gid, []).append((s.key, s.count))
    if o.route == KEEP_CARRY:
        if not (o.carry_forced or s.loc == WORN):
            carry_used[m] += 1
    elif o.route == BANK_PERSONAL:
        if o.cap_group and o.cap_group[0] == "bankbag":
            spare_bag_gain[m] += max(0, int(s.container_slots or 0))
        else:
            bank_used[m] += 1
    elif o.route == GUILD_BANK:
        key = (w.members[m].family, o.tab)
        tab_used[key] = tab_used.get(key, 0) + 1
    elif o.route == BANKER:
        key = ("banker", w.members[m].family)
        tab_used[key] = tab_used.get(key, 0) + 1
    elif o.route == GIVE and o.target in w.members:
        incoming[o.target] += 1


def _to_decision(s: Stack, chosen_and_skipped, options: list, ctx: Context) -> Decision:
    o, skipped = chosen_and_skipped
    irreversible = o.route in IRREVERSIBLE
    confirm = irreversible and (s.value >= CONFIRM_VALUE or s.quality >= 3)
    reason = o.reason
    if skipped:
        reason += " (first choice failed: %s)" % "; ".join(skipped)
    return Decision(
        holder=s.holder,
        entry=s.entry,
        name=s.name,
        count=s.count,
        from_loc=s.loc,
        route=o.route,
        goal=o.goal,
        reason=reason,
        rule=o.rule,
        target=o.target,
        tab=o.tab,
        value=s.value,
        irreversible=irreversible,
        refusable=irreversible,
        confirm=confirm,
        stuck=o.rule == "R0",
        key=s.key,
        options=tuple(x.route for x in options),
        skipped=tuple(skipped),
    )


# ---------------------------------------------------------------------------
# Measures.


def free_after(
    plan_: Plan, member: Member, stacks: Iterable[Stack], sales: bool = True
) -> int:
    """Free carried slots once the plan has run.

    A stuck stack stays. With `sales` False, every irreversible route is
    treated as not run (the vendor is out of reach, wow-overseer#1592), so the
    figure is what bank, guild bank and give alone free.
    """
    staying = 0
    for d in plan_.by_holder(member.name):
        if d.from_loc not in CARRIED:
            continue
        if d.route == KEEP_CARRY or (not sales and d.route in IRREVERSIBLE):
            staying += 1
        elif d.route == AUCTION and not sales:
            staying += 1
    return member.carried_slots - staying


def free_now(member: Member, stacks: Iterable[Stack]) -> int:
    return member.carried_slots - sum(
        1 for s in stacks if s.holder == member.name and s.carried
    )


def tab_slot_cost(position: int = 1) -> tuple:
    """(gold copper, copper per slot) of guild bank tab number `position`."""
    cost = guildbank.tab_cost(position)
    return cost, cost // TAB_SLOTS
