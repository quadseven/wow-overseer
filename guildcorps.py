"""The guild crafting corps (#256): who in each guild's maintenance crew holds which
trade, and what each tailor does next toward a bigger bag.

WHAT WAS ASKED FOR. Each family guild should CRAFT bigger bags instead of only
buying them (the auction house's largest are 12 slots), with the maintenance
members learning basic crafts split the way a guild officer would split them:
tailors for bags, gatherers feeding them, 14 to 16 slot bags as the target.

WHAT THE REALM SAID, which changed the plan. Read on dev (2026-09-23) from
`character_skills` and `character_spell`: the twenty maintenance members are
random bots, and the random-bot factory already gave each of them four to six
primary trades at 300. Eight of them are tailors at 300 who already know every
trainer bag up to Red Mageweave Bag and Bolt of Runecloth. Nobody needs a new
profession, and nobody has a free primary slot to take one. What they lack is
the recipes above 300 and the patterns, and the cloth and thread in the right
bags. So the corps ASSIGNS the trades they already hold, and the tailors' steps
below buy recipes at a trainer, buy patterns and thread at a vendor, gather
cloth by post, craft, and post the finished bag.

THE BAGS, MEASURED RATHER THAN REMEMBERED. Reagents come from the running
worldserver's Spell.dbc (md5 543b9fe61355b6a77a01714d52fea2e5), the grey
levels from its SkillLineAbility.dbc (md5 d8c11abfcfe70596cb9068c0e97a1d9a),
the learn ranks and costs from `acore_world.trainer_spell`, the patterns and
their vendor from `item_template` and `npc_vendor`, all read 2026-09-23:

    Runecloth Bag   14 slots  260  5 Bolt of Runecloth, 2 Rugged Leather,
                                   1 Rune Thread; Pattern 14468, sold only by
                                   Qia in Everlook (limited stock)
    Netherweave Bag 16 slots  315  4 Bolt of Netherweave, 1 Rune Thread;
                                   Outland and Northrend trainers only
    Mooncloth Bag   16 slots  300  Pattern 14499 is a 0.02% drop and no
                                   vendor sells it: reachable only if carried

THE CLASSIC RULESET (classic.py) CUTS THIS TABLE BACK. The worlds are held to a
classic level-60 feel, so the Netherweave Bag, its bolt and the Master rank
stay in the tables as measured but are never a target, and a tailor or a
guildmate standing in Outland or Northrend is left where it is with a note.

WHAT THE CORPS WORKS TOWARD, THEN, is the Runecloth Bag, whose pattern Qia
sells in Everlook: a far walk on Kalimdor since quadseven/mod-overseer#633,
mounted, by a flight path the bot knows, and along the travel survey.

WHAT KEPT IT FROM WORKING, measured on dev 2026-09-24. The pass planned only
this bridge's family's guild, so Bonkers had no corps at all. Both guilds'
tailors stood on the Eastern Kingdoms, where no vendor sells the pattern, and
waited for ever; a guildmate in Winterspring now buys it and posts it. And the
one Runecloth Bag a tailor did make was gone before its post walk arrived,
sold by its own bot AI; a bag is now crafted at a mailbox and posted in the
same stand, by entry, to the family member with the smallest bag.

PURE MODULE: rows in, a plan and sentences out. No MySQL, no clock; the bridge
reads the facts, passes them in, and writes the rows a step names.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import classic
import classreagents
import corpstickets
import craft
import craft_supply
import guildroute
import places

TAILORING = 197
SKINNING = 393
MINING = 186
HERBALISM = 182
ALCHEMY = 171
LEATHERWORKING = 165
COOKING = 185

SKILL_NAMES = {
    TAILORING: "Tailoring",
    SKINNING: "Skinning",
    MINING: "Mining",
    HERBALISM: "Herbalism",
    ALCHEMY: "Alchemy",
    LEATHERWORKING: "Leatherworking",
    COOKING: "Cooking",
}

# The command log's `source` for every row this pass writes, and the prefix the
# page and the cooldowns read back. Its own, so no other pass's window counts it.
SOURCE = "guildcorps"

# THE FAMILY ARE THE MASTER CRAFTERS (operator, 2026-10-05). A family member
# who holds a crafting trade takes that trade's post ahead of any maintenance
# member: on the natural realm the maintenance recruits start at 1 while Og
# and Oz already sew. A master never walks for the corps, because a roster
# character moves with its family: it crafts with the family's own craft
# rhythm, its guild posts the materials to it, and the corps posts the bags it
# made only while it stands at a mailbox. Gathering posts stay maintenance
# work; the family gathers as it quests.
MASTER_ROLES = frozenset({"tailor"})

# THE CORPS, IN THE ORDER A GUILD OFFICER FILLS IT. Tailors first, because bags
# are the point; then the skinners, whose Rugged Leather is in every Runecloth
# Bag; then miners and herbalists for the guild's other crafters. Two of each:
# one to work and one to cover when the first is offline or far away.
# ALCHEMISTS AND A COOK FOR THE RAID (#275): raidsupply.py gives them the
# potions and the food a Molten Core night eats. After the tailors, so bags keep
# the tailors they had; before the gatherers, who feed them.
ROLES = (
    ("tailor", TAILORING, 2),
    ("alchemist", ALCHEMY, 2),
    ("cook", COOKING, 1),
    ("skinner", SKINNING, 2),
    ("miner", MINING, 2),
    ("herbalist", HERBALISM, 2),
)


@dataclass(frozen=True)
class Recipe:
    """One tailoring craft on the road to a bag, as the realm measured it."""

    spell: int
    name: str
    makes: int
    learn_rank: int
    grey: int
    reagents: tuple
    source: str = "trainer"  # "trainer" or "pattern"
    pattern: int = 0
    slots: int = 0


BOLTS = (
    Recipe(2963, "Bolt of Linen Cloth", 2996, 1, 50, ((2589, 2),)),
    Recipe(2964, "Bolt of Woolen Cloth", 2997, 75, 105, ((2592, 3),)),
    Recipe(3839, "Bolt of Silk Cloth", 4305, 125, 145, ((4306, 4),)),
    Recipe(3865, "Bolt of Mageweave", 4339, 175, 185, ((4338, 4),)),
    Recipe(18401, "Bolt of Runecloth", 14048, 250, 260, ((14047, 4),)),
    Recipe(26745, "Bolt of Netherweave", 21840, 300, 325, ((21877, 5),)),
)

BAGS = (
    Recipe(3755, "Linen Bag", 4238, 45, 105, ((2996, 3), (2320, 3)), slots=6),
    Recipe(3757, "Woolen Bag", 4240, 80, 140, ((2997, 3), (2321, 1)), slots=8),
    Recipe(
        3813,
        "Small Silk Pack",
        4245,
        150,
        200,
        ((4305, 3), (4234, 2), (2321, 3)),
        slots=10,
    ),
    Recipe(12065, "Mageweave Bag", 10050, 225, 270, ((4339, 4), (4291, 2)), slots=12),
    Recipe(
        18405,
        "Runecloth Bag",
        14046,
        260,
        305,
        ((14048, 5), (8170, 2), (14341, 1)),
        "pattern",
        14468,
        14,
    ),
    Recipe(
        18445,
        "Mooncloth Bag",
        14155,
        300,
        345,
        ((14048, 4), (14342, 1), (14341, 1)),
        "pattern",
        14499,
        16,
    ),
    Recipe(
        26746, "Netherweave Bag", 21841, 315, 340, ((21840, 4), (14341, 1)), slots=16
    ),
)

# The ranks a trainer sells, spell -> the ceiling it gives, and the value it
# asks for (`trainer_spell`, 2026-09-23). The module buys the rank itself when
# the walk arrives; the planner only needs to know one is due.
RANKS = {
    3912: (150, 50),
    3913: (225, 125),
    12181: (300, 200),
    26791: (375, 275),
    51308: (450, 350),
}
# The skill spell each rank teaches (Journeyman 3909, Expert 3910, Artisan
# 12180). A tailor that already knows it holds the rank, whatever its ceiling
# reads, and no trainer will sell it again: measured on dev (2026-09-23), a
# random bot knew Master Tailoring's 26790 with a ceiling of 300, and its walk
# ended "no trainer on this map will teach this character that skill".
RANK_SKILL_SPELL = {3912: 3909, 3913: 3910, 12181: 12180, 26791: 26790, 51308: 51309}

# Threads, bought at a vendor (item_template.BuyPrice, copper each).
THREAD_PRICE = {2320: 10, 2321: 100, 4291: 500, 8343: 2000, 14341: 5000}
# The patterns a vendor sells, and what each costs (copper).
PATTERN_PRICE = {14468: 12000}

# THE MASTER'S GARMENT RUNGS (operator, 2026-10-05: the crew shops and farms for
# the guild's crafters, the family are the master crafters). craft.RECIPES'
# tailoring ladder casts a rung at a time, and each garment rung eats thread
# and sometimes a dye that only a vendor sells. craft_supply.REAGENTS already
# holds, verified against item_template and npc_vendor, which item, what price
# and how many a cast takes; this reads that table rather than a second copy.
# A rung is "next" while the master's skill is inside it or within LADDER_AHEAD
# points below it, so the crew buys a bracket ahead and not the whole ladder.
LADDER_AHEAD = 25


def _ladder_rows() -> dict:
    """{item entry: (name, copper price)} of every vendor reagent a tailoring
    rung eats, from craft_supply.REAGENTS."""
    out = {}
    for recipe in craft.RECIPES.get(TAILORING, ()):
        for entry, name, price, _per_cast in craft_supply.REAGENTS.get(
            recipe.spell_id, ()
        ):
            out[int(entry)] = (str(name), int(price))
    return out


LADDER_ROWS = _ladder_rows()
# Everything the crew buys for a master: the bags' thread, then the rungs'.
VENDOR_PRICE = {**{e: p for e, (_n, p) in LADDER_ROWS.items()}, **THREAD_PRICE}
# The rungs whose vendor reagents the crew supplies, so the family does not
# walk to a vendor for them (bridge._craft_supply_once skips these spells).
CREW_RUNGS = frozenset(
    recipe.spell_id
    for recipe in craft.RECIPES.get(TAILORING, ())
    if recipe.spell_id in craft_supply.REAGENTS
)
# What a buy row may pay above the list price, for the reputation discount's
# absence and nothing else: a price the planner did not expect is refused.
BUY_CEILING_NUM, BUY_CEILING_DEN = 5, 4

BOLT_OF = {r.makes: r for r in BOLTS}
BAG_ITEMS = {r.makes: r for r in BAGS}
# HOW MANY OF ONE CRAFTED LADDER BAG A TAILOR HOLDS FOR THE CORPS (#1967). The
# corps posts one bag per mailbox stand, and a master posts only from a mailbox
# it already stands at, so a stock past this is never posted in any time that
# matters: on the dev realm (2026-11-07) Oz had sewn 47 Woolen Bags, 23 of them
# in his own bags at 5 free slots, and his family's dungeon was held for bag
# room. Up to this many are kept (bag_pressure.corps_bags_kept) and the tailor
# sews no more while it holds them (craft_rhythm.guild_bag); the rest are
# ordinary spares. Four fills every bag position of a guildmate with none.
CORPS_BAG_STOCK = 4
PATH_SPELLS = (
    frozenset(r.spell for r in BOLTS + BAGS)
    | frozenset(RANKS)
    | frozenset(RANK_SKILL_SPELL.values())
)


def _classic(recipe: Recipe) -> bool:
    """Inside the classic ruleset (classic.py): learned at 300 or below, and
    neither the product nor a reagent comes only from Outland or Northrend.
    Bolt of Netherweave is learned at 300 and still fails, on its cloth."""
    return (
        classic.skill_ok(recipe.learn_rank)
        and classic.item_ok(recipe.makes)
        and all(classic.item_ok(entry) for entry, _ in recipe.reagents)
    )


# How much cloth to ask for at a time: one stack.
STACK = 20
# Crafts in one batch. A batch is one pass's work for one tailor.
CRAFT_BATCH = 10
# Walks and letters one guild starts in one pass.
SUPPLY_LETTERS_PER_GUILD = 2

# A FAMILY MAGE WITHOUT A RUNE OF PORTALS GETS ONE BY POST. Its family's bag-room
# errand goes on to a capital's bank by its portal (bankportal.py), and a family
# bound in a camp has no rune seller of its side near the camp, so it could never
# buy the first one. A guild mage that carries some posts them; one always keeps
# its own, for the raid's ferry.
RUNE_OF_PORTALS = classreagents.RUNE_OF_PORTALS
MAGE_CLASS = 8
PORTAL_LEVEL = 40

# How long one step waits before it is tried again for the same holder and
# the same thing, whatever the last one answered. Counted from the command log,
# so a restart forgets nothing.
COOLDOWN_MINUTES = {
    "train": 180,
    "buy": 120,
    "learn": 30,
    "craft": 5,
    "collect": 30,
    "post": 30,
    "supply": 120,
    "fetch": 180,
    "shop": 120,
}

# A COLLECT THE MODULE REFUSED FOR BAG ROOM WAITS LONGER THAN A COLLECT (#2633).
# The half hour above is right for a letter that was not there yet. A member
# whose bags are full stays full until something sells or is destroyed, and its
# collect was sent to the mailbox, refused and sent again about every hour:
# fourteen refusals in a day, every one the same take of the same letter. Four
# hours keeps a day under six asks and still tries again once a sale has had time
# to make room.
FULL_BAGS_COLLECT_MINUTES = 240
FULL_BAGS_COLLECT = "collect-full"

# A SHOP BUY REFUSED FOR BAG ROOM WAITS FOUR HOURS (#3188). A bag refusal does
# not make space by itself; the ordinary shop cooldown allowed the same failed
# buy to be asked again about every two hours, for more than ten refusals a day.
FULL_BAGS_SHOP_MINUTES = 240
FULL_BAGS_SHOP = "shop-full"

# A BAG IS CRAFTED AT A MAILBOX AND POSTED IN THE SAME STAND (2026-09-24).
# Measured on dev: Baldam crafted a Runecloth Bag at 08:09, its post walk ended
# in a fight and then off the map, and by 09:54 the bag was gone from the realm.
# A random bot wearing four 24-slot bags reads a 14-slot one as a vendor item
# (mod-playerbots ItemUsageValue: ITEM_USAGE_AH), and its own AI sells or
# destroys it. The character database learns a new item's guid only at the next
# save (PlayerSaveInterval, 15 minutes), so the letter names the bag by entry
# (quadseven/mod-overseer `send entry:`). The reagents a bag spends are saved
# late too, so a bag craft waits longer than a bolt before it is tried again.
BAG_CRAFT_MINUTES = 20
BAG_SPELLS = frozenset(r.spell for r in BAGS)

# A PATTERN NO VENDOR ON THE TAILOR'S MAP SELLS IS FETCHED BY A GUILDMATE who
# stands where one does (2026-09-24). Measured on dev: both guilds' tailors stood
# on the Eastern Kingdoms, the Runecloth Bag's pattern is sold only by Qia in
# Everlook on Kalimdor, and five Cave and seven Bonkers members stood in
# Winterspring. The guildmate buys it, walks to a mailbox and posts it by entry
# at once: to a guildmate without the trade the pattern is a vendor item too.
# One fetch per guild at a time, followed for as long as a far walk takes; a
# buyer whose fetch did not work is left alone for its own cooldown.
FETCH_GUILD_MINUTES = 45
# Everlook stands in Winterspring (levels 53 to 60): a lower buyer dies there.
FETCH_MIN_LEVEL = 55


@dataclass(frozen=True)
class Held:
    """One carried stack: its item_instance guid, entry and count."""

    guid: int
    entry: int
    count: int = 1


@dataclass(frozen=True)
class Letter:
    """One attachment waiting in a mailbox; `ready` once delivered."""

    mail_id: int
    guid: int
    entry: int
    count: int = 1
    ready: bool = True


@dataclass(frozen=True)
class Member:
    """One guild member as the bridge read it."""

    name: str
    guild: str
    class_id: int = 0
    level: int = 0
    online: bool = False
    map_id: int | None = None
    # characters.zone: the Blood Elf and Draenei starting lands share map 530
    # with Outland, so where a member stands is asked with the zone
    # (classic.stands_outside).
    zone_id: int | None = None
    maintenance: bool = False
    family: bool = False
    skills: dict = field(default_factory=dict)  # skill -> (value, max)
    known: frozenset = frozenset()
    carried: tuple = ()  # Held
    mail: tuple = ()  # Letter
    worn_bags: tuple = ()  # ContainerSlots of each worn bag, family only
    talent_spells: str = ""  # raidroles.TALENTS_COLUMN, for the lineup
    race: int = 0  # characters.race, so a vendor of the other side is not named
    money: int | None = None  # characters.money in copper; None when unread

    def skill(self, skill_id) -> tuple:
        value, cap = self.skills.get(int(skill_id), (0, 0))
        return int(value or 0), int(cap or 0)

    def knows_recipe(self, spell: int) -> bool:
        return spell in craft.AUTO_LEARNED or spell in self.known

    def count(self, entry) -> int:
        return sum(int(h.count) for h in self.carried if int(h.entry) == int(entry))

    def incoming(self, entry) -> int:
        return sum(int(x.count) for x in self.mail if int(x.entry) == int(entry))


# ---------------------------------------------------------------------------
# THE CORPS: who does what, from the trades they already hold.


@dataclass(frozen=True)
class Post:
    name: str
    role: str
    skill: int
    value: int
    cap: int
    master: bool = False

    @property
    def said(self) -> str:
        return "%s%s %s %d/%d" % (
            "master " if self.master else "",
            self.role,
            SKILL_NAMES.get(self.skill, "?"),
            self.value,
            self.cap,
        )


def _best_bag_known(member: Member) -> int:
    """The slots of the biggest classic bag this member already knows, 0 for none."""
    return max(
        (b.slots for b in BAGS if member.knows_recipe(b.spell) and _classic(b)),
        default=0,
    )


def _rank_for(member: Member, skill: int) -> tuple:
    """Higher is better: the ceiling first (room to grow), then the value.

    A TAILOR WHO KNOWS A BIGGER BAG COMES FIRST (2026-09-24): the post goes to
    the member who learned the Runecloth Bag, so a trip to Everlook is not
    bought twice when the lineup reshuffles the maintenance crew.
    """
    value, cap = member.skill(skill)
    known = _best_bag_known(member) if skill == TAILORING else 0
    return (known, cap, value, 1 if member.online else 0)


def _may_hold(member: Member, role: str) -> bool:
    """A maintenance member may hold any post; a family member a master's."""
    return member.maintenance or (member.family and role in MASTER_ROLES)


def plan_corps(members) -> dict:
    """guild -> tuple of Post, from each guild's maintenance and family members.

    Each member takes at most one post; a role is filled by the family's
    master crafters first (MASTER_ROLES), then by whoever holds the trade
    highest, and a member who holds none of them keeps the dues job.
    """
    guilds = {}
    for member in members or ():
        if member.maintenance or member.family:
            guilds.setdefault(member.guild, []).append(member)
    out = {}
    for guild, crew in sorted(guilds.items()):
        taken, posts = set(), []
        for role, skill, want in ROLES:
            holders = [
                m
                for m in crew
                if m.name not in taken and _may_hold(m, role) and m.skill(skill)[0] > 0
            ]
            holders.sort(
                key=lambda m: (m.family, _rank_for(m, skill), m.name), reverse=True
            )
            for m in holders[:want]:
                value, cap = m.skill(skill)
                posts.append(Post(m.name, role, skill, value, cap, m.family))
                taken.add(m.name)
        out[guild] = tuple(posts)
    return out


# ---------------------------------------------------------------------------
# A TAILOR'S NEXT STEP.


# THE kind='guild' VERBS MOD-OVERSEER HANDLES (#967): the first word of every
# guild row the bridge may write. Only a `bg-leave` the module accepted counts
# toward the leave cooldown.
# Read from quadseven/mod-overseer's src/overseer_decisions.cpp (BG_QUEUE_VERB,
# IsBattlegroundLeaveRow) and the *_VERB constants beside it in src/overseer_decisions.h (PARTY_UP_VERB,
# PARTY_DISBAND_VERB, GUILD_FINDER_VERB), which mod_overseer.cpp routes before
# DoGuild, and DoGuild's own words in ParseGuildRequest (overseer_decisions.cpp).
# A builder that writes a new verb lands here once the module handles it;
# tests/test_guild_verbs.py fails on any guild row built from a verb not listed.
MODULE_GUILD_VERBS = frozenset(
    {
        "bg-queue",
        "bg-leave",
        "party-up",
        "party-disband",
        # A guild bot leaves a group a stranger's bot led it into
        # (strayfollow.py; mod-overseer's DoLeaveGroup).
        "leave-group",
        "finder-run",
        "view",
        "invite",
        "remove",
        "raid",
        "form",
        "shortlist",
        "tabard",
        "bank",
        "promote",
        "motd",
    }
)


@dataclass(frozen=True)
class Row:
    """One overseer_command row: kind, command, target_arg and source."""

    kind: str
    command: str
    target_arg: str = ""
    source: str = ""


@dataclass(frozen=True)
class Step:
    """What one holder does this pass.

    `walk` is written first; `rows` are written once the walk arrives (or at
    once when there is no walk). `repeat` asks the bridge to write `rows[0]`
    that many times in a row, one at a time, for a craft batch. `goal` names
    where the walk goes for the log ("Kelm Hargunth"); empty, the walk's verb
    names it (guildroute.walk_goal).
    """

    holder: str
    action: str
    key: int
    said: str
    rows: tuple = ()
    walk: Row | None = None
    repeat: int = 1
    goal: str = ""
    # The spawn the walk goes to (a guildjobs.Spot), for a step the bridge may
    # have to leave for another pack (a class quest hunt, classhunt.py).
    spot: object = None
    # One vendorsale.Sale per sell row, so the bridge can name the item and the
    # price of each sale the world delivers (#1592). Empty: no sale is named.
    sales: tuple = ()
    # The classquest.Move a class quest step carries out, for the shadow
    # comparison of the step executor (steps.py). Not part of the step's
    # identity: two steps that write the same rows are the same step.
    move: object = field(default=None, compare=False, repr=False)
    # The holder was on a flight path when the step was planned: the bridge asks
    # for the walk once it has landed (Bridge._wait_landing).
    lands_first: bool = False


def source_for(action, key) -> str:
    return "%s:%s:%d" % (SOURCE, action, int(key))


# THE CAP A WALK ROW ASKS FOR (quadseven/mod-overseer#633) is passed down as
# `cap` to every builder that writes one: the far cap while the worldserver walks
# that far (`guildroute.walk_cap`), and the near one otherwise, which is also the
# default so a caller that says nothing writes the rows it always wrote.
NEAR = guildroute.MAIL_RUN_YARDS


def _walk_to_mailbox(action, key, cap=NEAR) -> Row:
    return Row(
        "mail",
        guildroute.mailbox_walk_command(cap),
        "",
        source_for(action + "-walk", key),
    )


def _ceiling(copper) -> int:
    return int(copper) * BUY_CEILING_NUM // BUY_CEILING_DEN


def _cloth_for(recipe: Recipe) -> tuple:
    """(cloth entry, per bolt) for a bolt recipe."""
    entry, count = recipe.reagents[0]
    return int(entry), int(count)


def _vendor_reagent(entry) -> bool:
    return int(entry) in THREAD_PRICE


def _reach(
    bag: Recipe,
    tailor: Member,
    trainable: frozenset,
    vendors: frozenset,
    by_post: frozenset = frozenset(),
) -> str:
    """How this tailor could come to know this bag: "" when it cannot.

    `by_post` holds the patterns the guild can put in its mailbox: one already
    in a letter to it, one a guildmate carries, or one a guildmate standing on
    another map's vendor can buy (`patterns_by_post`).
    """
    if tailor.knows_recipe(bag.spell):
        return "known"
    if bag.source == "trainer":
        return "trainer" if bag.spell in trainable else ""
    if tailor.count(bag.pattern):
        return "pattern"
    if bag.pattern in vendors:
        return "vendor"
    return "post" if bag.pattern in by_post else ""


def _bolt_usable(bolt: Recipe, tailor: Member, trainable: frozenset) -> bool:
    value, _ = tailor.skill(TAILORING)
    return value >= bolt.learn_rank and (
        tailor.knows_recipe(bolt.spell) or bolt.spell in trainable
    )


def _guild_total(entry, members) -> int:
    """What the guild can put in a tailor's hands: the family is not counted,
    because a roster character cannot be walked to a mailbox by a row."""
    return sum(m.count(entry) + m.incoming(entry) for m in members if not m.family)


def _materials_exist(bag, tailor, members, trainable, vendors) -> bool:
    """Can the guild, between its members, make this bag at all?"""
    for entry, need in bag.reagents:
        if _vendor_reagent(entry):
            # A family master's thread is the crew's to buy and post
            # (`shop_steps`), so no vendor on the master's own map is asked of
            # it; without this a master standing away from a thread vendor read
            # "no bag can be supplied" and the guild never posted it cloth.
            held = tailor.count(entry) + tailor.incoming(entry)
            if not tailor.family and entry not in vendors and held < need:
                return False
            continue
        bolt = BOLT_OF.get(int(entry))
        have = _guild_total(entry, members)
        if bolt is not None and have < need:
            if not _bolt_usable(bolt, tailor, trainable):
                return False
            cloth, per = _cloth_for(bolt)
            if have + _guild_total(cloth, members) // per < need:
                return False
        elif bolt is None and have < need:
            return False
    return True


def target_bag(tailor, members, trainable, vendors, by_post=frozenset()):
    """(bag, reach) the tailor works toward now, or (None, why)."""
    value, _ = tailor.skill(TAILORING)
    for bag in sorted(BAGS, key=lambda r: (r.slots, r.learn_rank), reverse=True):
        if value < bag.learn_rank or not _classic(bag):
            continue
        reach = _reach(bag, tailor, trainable, vendors, by_post)
        if reach and _materials_exist(bag, tailor, members, trainable, vendors):
            return bag, reach
    return None, "no bag its skill allows can be learned and supplied on its map"


def skillup_bolt(tailor, members, trainable):
    """The bolt that still teaches this tailor something, if the guild has the cloth."""
    value, cap = tailor.skill(TAILORING)
    if value >= cap:
        return None  # at its ceiling nothing teaches it anything: a rank first
    for bolt in sorted(BOLTS, key=lambda r: r.learn_rank, reverse=True):
        if not (bolt.learn_rank <= value < bolt.grey) or not _classic(bolt):
            continue
        if not _bolt_usable(bolt, tailor, trainable):
            continue
        cloth, per = _cloth_for(bolt)
        if _guild_total(cloth, members) >= per:
            return bolt
    return None


def _due_rank(tailor, trainable) -> int:
    """The rank spell a trainer on the map would sell now, 0 when none.

    Never past the classic ruleset's skill, and never a rank whose skill
    spell the tailor already knows: a trainer does not sell a rank twice.
    """
    value, cap = tailor.skill(TAILORING)
    for spell, (gives, needs) in sorted(RANKS.items(), key=lambda kv: kv[1][0]):
        if not classic.skill_ok(gives):
            continue  # Master and Grand Master: outside the classic ruleset
        if RANK_SKILL_SPELL.get(spell) in tailor.known:
            continue  # it holds the rank already; a trainer will not sell it twice
        if gives > cap and value >= needs and spell in trainable:
            return spell
    return 0


# The four bag positions a character wears bags in.
BAG_POSITIONS = 4


def _bags_on_the_way(member) -> list:
    """Slots of each crafted-ladder bag this member carries loose or has in a
    letter: it will be worn soon, so it counts as worn already."""
    out = []
    for entry, recipe in BAG_ITEMS.items():
        out.extend([recipe.slots] * (member.count(entry) + member.incoming(entry)))
    return out


def _smallest_soon(member) -> int:
    """The member's smallest bag once the bags on their way are worn.

    Each bag on its way replaces the smallest worn one it beats, so a second
    bag is not posted to a member whose first is still in the mailbox.
    """
    worn = list(member.worn_bags) + [0] * max(0, BAG_POSITIONS - len(member.worn_bags))
    for slots in sorted(_bags_on_the_way(member), reverse=True):
        low = min(worn)
        if slots > low:
            worn[worn.index(low)] = slots
    return min(worn) if worn else 0


def _takers(tailor, members):
    """Who a tailor's bag may be posted to: the whole guild (operator,
    2026-10-05), never the tailor itself, and only members whose worn bags
    were read. A master's own family is left to the family's bag hand-over,
    which trades a bag across the camp fire instead of posting it.

    A MEMBER WITH A LADDER BAG STILL IN THE MAIL TAKES NO OTHER (#1591). A
    letter used to count as a worn bag, so a member with empty bag positions
    was posted one bag per position before opening the first: on the dev realm
    20 corps bags sat in 9 mailboxes, 3 each to five members. The next bag
    goes to a guildmate who will wear it; this member is a taker again once
    its letter is collected."""
    return [
        m
        for m in members or ()
        if m.name != tailor.name
        and (m.worn_bags or m.family)
        and not (tailor.family and m.family)
        and not _bag_in_mail(m)
    ]


def _bag_in_mail(member) -> bool:
    """Whether a crafted-ladder bag waits in this member's mail, delivered or not."""
    return any(int(x.entry) in BAG_ITEMS for x in member.mail)


def _mail_waits(tailor, members) -> list:
    """One line per member this tailor's bag passes over because a ladder bag
    already waits in their mail (#1591), naming the member and the bag, so the
    skip can be read from the log (#1605)."""
    out = []
    for m in members or ():
        if (
            m.name == tailor.name
            or not (m.worn_bags or m.family)
            or (tailor.family and m.family)
        ):
            continue
        waiting = [
            BAG_ITEMS[int(x.entry)].name for x in m.mail if int(x.entry) in BAG_ITEMS
        ]
        if waiting:
            out.append(
                "%s is passed over for a bag: a %s waits in its mail"
                % (m.name, ", a ".join(sorted(set(waiting))))
            )
    return out


def _recipient(bag, takers):
    """The guild member whose smallest bag, counting the bags already on
    their way, this bag improves most."""
    best = None
    for member in takers or ():
        smallest = _smallest_soon(member)
        if smallest >= bag.slots:
            continue
        key = (smallest, member.name)
        if best is None or key < best[0]:
            best = (key, member)
    return best[1] if best else None


def _post_step(tailor, takers, cap=NEAR, walk=True):
    """Post one carried ladder bag to the guildmate it helps most.

    `walk` False is a master's: it is already standing at a mailbox, and a
    roster character is never walked to one by a row.
    """
    for held in tailor.carried:
        bag = BAG_ITEMS.get(int(held.entry))
        if bag is None:
            continue
        taker = _recipient(bag, takers)
        if taker is None:
            continue
        return Step(
            tailor.name,
            "post",
            bag.makes,
            "%s posts the %s it made to %s, whose smallest bag is %d slots"
            % (tailor.name, bag.name, taker.name, _smallest_soon(taker)),
            rows=(
                Row(
                    "mail",
                    "send item:%d subject:%s" % (int(held.guid), bag.name),
                    taker.name,
                    source_for("post", bag.makes),
                ),
            ),
            walk=_walk_to_mailbox("post", bag.makes, cap) if walk else None,
        )
    return None


def _path_entries() -> frozenset:
    entries = set(PATTERN_PRICE) | set(VENDOR_PRICE)
    for recipe in BOLTS + BAGS:
        entries.add(recipe.makes)
        entries.update(int(e) for e, _ in recipe.reagents)
    return frozenset(entries)


PATH_ENTRIES = _path_entries()


def _collect_step(tailor, cap=NEAR):
    ready = [x for x in tailor.mail if x.ready and int(x.entry) in PATH_ENTRIES]
    if not ready:
        return None
    rows = tuple(
        Row(
            "mail",
            "take-item mail:%d item:%d" % (int(x.mail_id), int(x.guid)),
            "",
            source_for("collect", x.entry),
        )
        for x in ready[:6]
    )
    return Step(
        tailor.name,
        "collect",
        int(ready[0].entry),
        "%s walks to a mailbox to collect %d letter(s) of materials"
        % (tailor.name, len(rows)),
        rows=rows,
        walk=_walk_to_mailbox("collect", ready[0].entry, cap),
    )


def _craft(tailor, recipe, count, why) -> Step:
    return Step(
        tailor.name,
        "craft",
        recipe.spell,
        "%s crafts %d %s (%s)" % (tailor.name, count, recipe.name, why),
        rows=(Row("cast", str(recipe.spell), "", source_for("craft", recipe.spell)),),
        repeat=max(1, int(count)),
    )


def _buy(tailor, entry, count, price, name, cap=NEAR) -> Step:
    return Step(
        tailor.name,
        "buy",
        entry,
        "%s walks to a vendor to buy %d %s" % (tailor.name, count, name),
        rows=(
            Row(
                "buy",
                "entry:%d count:%d max:%d" % (entry, count, _ceiling(price * count)),
                "",
                source_for("buy", entry),
            ),
        ),
        walk=Row(
            "buy",
            "walk-to-vendor item:%d%s" % (entry, guildroute.errand_cap_word(cap)),
            "",
            source_for("buy-walk", entry),
        ),
    )


def _can_make(tailor, recipe) -> int:
    """How many of this recipe the tailor's own bags can make now."""
    if not tailor.knows_recipe(recipe.spell):
        return 0
    return min(tailor.count(e) // int(n) for e, n in recipe.reagents)


def _learnable(recipe, tailor, trainable) -> bool:
    """A trainer on the tailor's map teaches this recipe, and its skill allows it."""
    value, _ = tailor.skill(TAILORING)
    return (
        recipe.source == "trainer"
        and recipe.spell in trainable
        and not tailor.knows_recipe(recipe.spell)
        and value >= recipe.learn_rank
    )


def _recipes_to_train(tailor, bag, bolt, trainable) -> list:
    """The path recipes this tailor should buy at a trainer now, in order."""
    path = [bag, bolt]
    if bag is not None:
        path.extend(BOLT_OF.get(int(e)) for e, _ in bag.reagents)
    wanted = []
    for recipe in path:
        if recipe is not None and recipe.spell not in wanted:
            if _learnable(recipe, tailor, trainable):
                wanted.append(recipe.spell)
    return wanted


def _train_step(tailor, bag, bolt, trainable, cap=NEAR):
    wanted = _recipes_to_train(tailor, bag, bolt, trainable)
    rank = _due_rank(tailor, trainable)
    if not wanted and not rank:
        return None
    command = "walk-to-trainer skill:%d" % TAILORING
    if wanted:
        command += " learn:%s" % ",".join(str(s) for s in wanted)
    command += guildroute.errand_cap_word(cap)
    key = wanted[0] if wanted else rank
    return Step(
        tailor.name,
        "train",
        key,
        "%s walks to a tailoring trainer to learn %s"
        % (tailor.name, ", ".join(str(s) for s in wanted) or "the next rank"),
        rows=(Row("cast", command, "", source_for("train", key)),),
    )


def _pattern_step(tailor, bag, reach, vendors, cap=NEAR):
    """Learn the carried pattern, or buy it; None when neither applies."""
    held = next((h for h in tailor.carried if int(h.entry) == bag.pattern), None)
    if reach == "pattern" and held is None:
        reach = "vendor" if bag.pattern in vendors else ""
    if reach == "pattern":
        command = "use guid:%d" % int(held.guid)
        return Step(
            tailor.name,
            "learn",
            bag.pattern,
            "%s learns %s from the pattern it carries" % (tailor.name, bag.name),
            rows=(Row("cast", command, "", source_for("learn", bag.pattern)),),
        )
    if reach == "vendor":
        price = PATTERN_PRICE.get(bag.pattern, 0)
        return _buy(tailor, bag.pattern, 1, price, "pattern", cap)
    return None


def _bolt_step(tailor, bag):
    """Craft the bolts the bag still lacks from cloth in the bags."""
    for entry, need in bag.reagents:
        bolt = BOLT_OF.get(int(entry))
        short = int(need) - tailor.count(entry)
        if bolt is None or short <= 0 or not tailor.knows_recipe(bolt.spell):
            continue
        cloth, per = _cloth_for(bolt)
        n = min(short, tailor.count(cloth) // per)
        if n > 0:
            return _craft(tailor, bolt, n, "for the %s" % bag.name)
    return None


def _thread_step(tailor, bag, vendors, cap=NEAR):
    """Buy the vendor's thread, once everything else for the bag is in hand."""
    if not _only_thread_missing(tailor, bag):
        return None
    for entry, need in bag.reagents:
        if _vendor_reagent(entry) and tailor.count(entry) < need and entry in vendors:
            return _buy(tailor, entry, int(need), THREAD_PRICE[entry], "thread", cap)
    return None


def send_by_entry(entry, subject, to, action, key) -> Row:
    """A letter naming its attachment by entry (quadseven/mod-overseer
    `send entry:`), for an item made or bought this step, whose guid the
    character database does not hold yet."""
    return Row(
        "mail",
        "send entry:%d subject:%s" % (int(entry), subject),
        to,
        source_for(action, key),
    )


def _craft_and_post(tailor, bag, taker, cap=NEAR) -> Step:
    """Walk to a mailbox, craft the bag there and post it in the same stand."""
    return Step(
        tailor.name,
        "craft",
        bag.spell,
        "%s crafts a %s at a mailbox and posts it to %s, whose smallest bag is %d "
        "slots" % (tailor.name, bag.name, taker.name, _smallest_soon(taker)),
        rows=(
            Row("cast", str(bag.spell), "", source_for("craft", bag.spell)),
            send_by_entry(bag.makes, bag.name, taker.name, "post", bag.makes),
        ),
        walk=_walk_to_mailbox("craft", bag.spell, cap),
    )


def _bag_steps(tailor, bag, reach, trainable, vendors, cap=NEAR, takers=()):
    """The steps toward crafting `bag`, in order; the first that applies wins.

    The bag itself is crafted only for a guild member it improves, and only
    at a mailbox, posted at once (BAG_CRAFT_MINUTES says why). A pattern on its
    way by post leaves the tailor making the bolts meanwhile.
    """
    if reach in ("pattern", "vendor"):
        return _pattern_step(tailor, bag, reach, vendors, cap)
    if reach != "post" and _can_make(tailor, bag):
        taker = _recipient(bag, takers)
        return _craft_and_post(tailor, bag, taker, cap) if taker else None
    step = _bolt_step(tailor, bag)
    if step or reach == "post":
        return step
    return _thread_step(tailor, bag, vendors, cap)


def _only_thread_missing(tailor, bag) -> bool:
    """Every reagent but the vendor's is in the bags, or is cloth for a bolt."""
    for entry, need in bag.reagents:
        if _vendor_reagent(entry):
            continue
        have = tailor.count(entry)
        bolt = BOLT_OF.get(int(entry))
        if bolt is not None:
            cloth, per = _cloth_for(bolt)
            have += tailor.count(cloth) // per
        if have < need:
            return False
    return True


def _shortfall(tailor, bag, bolt) -> list:
    """(entry, count) the tailor still needs by post, most needed first.

    A pattern it neither knows, carries nor has in a letter comes first: a
    guildmate who carries one posts it (`patterns_by_post`).
    """
    need = []
    if (
        bag is not None
        and bag.source == "pattern"
        and not tailor.knows_recipe(bag.spell)
        and not tailor.count(bag.pattern) + tailor.incoming(bag.pattern)
    ):
        need.append((int(bag.pattern), 1))
    if bag is not None:
        for entry, count in bag.reagents:
            if _vendor_reagent(entry):
                continue
            have = tailor.count(entry) + tailor.incoming(entry)
            recipe = BOLT_OF.get(int(entry))
            if recipe is not None:
                cloth, per = _cloth_for(recipe)
                have += (tailor.count(cloth) + tailor.incoming(cloth)) // per
                if have < count:
                    # At least a stack, so two guildmates may each post one
                    # and the master is not back at no cloth after one bag.
                    need.append((cloth, max((count - have) * per, STACK)))
            elif have < count:
                need.append((int(entry), count - have))
    if bolt is not None:
        cloth, per = _cloth_for(bolt)
        if tailor.count(cloth) + tailor.incoming(cloth) < STACK:
            need.append((cloth, STACK))
    return need


def _near_key(member, entry, mailbox_yards):
    """How a sender is preferred: nearest a mailbox first (#633), then the
    bigger stack, then the name. A distance nobody read goes last."""
    yards = (mailbox_yards or {}).get(member.name)
    return (yards is None, float(yards or 0.0), -member.count(entry), member.name)


def supply_steps(
    tailor,
    bag,
    bolt,
    members,
    busy,
    per_guild=SUPPLY_LETTERS_PER_GUILD,
    recent=None,
    mailbox_yards=None,
    cap=NEAR,
):
    """Letters from guild members who carry what the tailor lacks.

    Nothing is asked for twice inside the supply cooldown: `recent` holds
    ("to:<tailor>", "supply", entry) for every letter already written to this
    tailor, because a letter in flight is not in its mailbox yet.

    `mailbox_yards` maps a member to how far its nearest mailbox is. The nearest
    sender is asked first, so the guild's letters go to the shortest walks.
    """
    steps = []
    for entry, count in _shortfall(tailor, bag, bolt):
        asked = (recent or {}).get(("to:" + tailor.name, "supply", int(entry)))
        if asked is not None and asked < COOLDOWN_MINUTES["supply"]:
            continue
        left = int(count)
        senders = [
            m
            for m in members
            if m.name != tailor.name
            and not m.family
            and m.online
            and m.name not in busy
            and not classic.stands_outside(m)
            and m.count(entry) > 0
        ]
        senders.sort(key=lambda m: _near_key(m, entry, mailbox_yards))
        for sender in senders:
            if left <= 0 or len(steps) >= per_guild:
                break
            stack = max(
                (h for h in sender.carried if int(h.entry) == entry),
                key=lambda h: (int(h.count), -int(h.guid)),
            )
            steps.append(
                Step(
                    sender.name,
                    "supply",
                    entry,
                    "%s posts %d of item %d to %s for the corps"
                    % (sender.name, int(stack.count), entry, tailor.name),
                    rows=(
                        Row(
                            "mail",
                            "send item:%d subject:For the guild tailor"
                            % int(stack.guid),
                            tailor.name,
                            source_for("supply", entry),
                        ),
                    ),
                    walk=_walk_to_mailbox("supply", entry, cap),
                )
            )
            busy.add(sender.name)
            left -= int(stack.count)
    return steps


def rune_steps(crew, busy, recent, mailbox_yards=None, cap=NEAR) -> list:
    """At most one letter a pass: a guild mage's runes for a family mage that
    carries none and has none on the way. Marks the sender busy."""
    entry = RUNE_OF_PORTALS
    holders = [m for m in crew if not m.family and m.count(entry) > 0]
    senders = [
        m
        for m in holders
        if m.online and m.name not in busy and not classic.stands_outside(m)
    ]
    if len(holders) < 2 or not senders:
        return []
    for mage in sorted(crew, key=lambda m: m.name):
        asked = (recent or {}).get(("to:" + mage.name, "supply", entry))
        if (
            not mage.family
            or not mage.online
            or mage.class_id != MAGE_CLASS
            or mage.level < PORTAL_LEVEL
            or mage.count(entry)
            or mage.incoming(entry)
            or (asked is not None and asked < COOLDOWN_MINUTES["supply"])
        ):
            continue
        sender = min(senders, key=lambda m: _near_key(m, entry, mailbox_yards))
        stack = min(
            (h for h in sender.carried if int(h.entry) == entry),
            key=lambda h: (int(h.count), int(h.guid)),
        )
        busy.add(sender.name)
        return [
            Step(
                sender.name,
                "supply",
                entry,
                "%s posts %d Rune of Portals to %s, whose family has no way to "
                "a bank without one" % (sender.name, int(stack.count), mage.name),
                rows=(
                    Row(
                        "mail",
                        "send item:%d subject:Rune of Portals" % int(stack.guid),
                        mage.name,
                        source_for("supply", entry),
                    ),
                ),
                walk=_walk_to_mailbox("supply", entry, cap),
            )
        ]
    return []


# THE CREW SHOPS FOR THE MASTERS (operator, 2026-10-05: "getting thread and
# stuff for crafting is for the maintenance guild members, coordinating
# shopping and farming"). A family master never walks to a vendor for the
# corps; the cloth reaches it in the crew's material letters (guildjobs), and
# the thread its next bags take is bought by a maintenance member standing on
# a map whose vendor sells it, and posted. SHOP_BAGS bags' worth at a time.
SHOP_BAGS = 5


def master_bag(tailor):
    """The biggest classic trainer bag this master's skill has reached."""
    value, _ = tailor.skill(TAILORING)
    reached = [
        b
        for b in BAGS
        if b.source == "trainer" and b.learn_rank <= value and _classic(b)
    ]
    return max(reached, key=lambda b: b.slots, default=None)


def _shoppers(crew, entry, vendors_by_map, busy):
    """Available maintenance shoppers on a classic vendor map, in name order."""
    return sorted(
        (
            m
            for m in crew
            if m.maintenance
            and not m.family
            and m.online
            and m.name not in busy
            and not classic.stands_outside(m)
            and int(entry) in (vendors_by_map or {}).get(m.map_id, ())
        ),
        key=lambda m: m.name,
    )


def _shop_kind(entry) -> str:
    """ "Thread" or "Dye": the word on the letter and in the sentence."""
    name = LADDER_ROWS.get(int(entry), ("thread",))[0]
    return name.split()[-1]


def _shop_step(shopper, master, why, entry, count, cap) -> Step:
    kind = _shop_kind(entry)
    return Step(
        shopper.name,
        "shop",
        int(entry),
        "%s buys %d %s (item %d) for %s's %s and posts it"
        % (shopper.name, count, kind.lower(), int(entry), master.name, why),
        rows=(
            Row(
                "buy",
                "entry:%d count:%d max:%d"
                % (int(entry), count, _ceiling(VENDOR_PRICE[int(entry)] * count)),
                "",
                source_for("shop", entry),
            ),
            _walk_to_mailbox("shop", entry, cap),
            send_by_entry(
                entry, "%s for the guild tailor" % kind, master.name, "shop", entry
            ),
        ),
        walk=Row(
            "buy",
            "walk-to-vendor item:%d%s" % (int(entry), guildroute.errand_cap_word(cap)),
            "",
            source_for("shop-walk", entry),
        ),
    )


def ladder_targets(master) -> dict:
    """{entry: (count, rung name)} the master's next garment rungs eat.

    A rung is next while the master's skill is inside its bracket or within
    LADDER_AHEAD points below it; each is stocked CASTS_PER_TRIP casts deep.
    """
    value, _ = master.skill(TAILORING)
    out = {}
    for recipe in craft.RECIPES.get(TAILORING, ()):
        if recipe.spell_id not in CREW_RUNGS:
            continue
        if recipe.max_skill < value or recipe.min_skill > value + LADDER_AHEAD:
            continue
        for entry, _name, _price, per_cast in craft_supply.REAGENTS[recipe.spell_id]:
            more = craft_supply.CASTS_PER_TRIP * int(per_cast)
            count, rungs = out.get(int(entry), (0, ()))
            out[int(entry)] = (count + more, rungs + (recipe.name,))
    return out


def _shop_wants(master) -> dict:
    """{entry: (stocked at, buy, what for)}: the bag's thread, then the rungs'.

    The bag's thread keeps its rule: SHOP_BAGS bags' worth once a bag's worth
    is gone. A rung's reagent tops the stock up to CASTS_PER_TRIP casts.
    """
    wants = {}
    bag = master_bag(master)
    if bag is not None:
        for entry, need in bag.reagents:
            if _vendor_reagent(entry):
                wants[int(entry)] = (int(need), int(need) * SHOP_BAGS, bag.name)
    for entry, (target, rungs) in ladder_targets(master).items():
        stocked, buy, why = wants.get(entry, (0, 0, ""))
        topup = 0 if buy else -(master.count(entry) + master.incoming(entry))
        wants[entry] = (
            stocked + target,
            buy + target + topup,
            " and ".join(filter(None, (why, ", ".join(rungs)))),
        )
    return wants


def shop_steps(
    master, crew, vendors_by_map, busy, recent=None, cap=NEAR, notes=None
) -> list:
    """The crew's shopping for one family master: thread and dye, bought and
    posted, for the bag it sews and the garment rungs it climbs.

    Nothing is bought twice inside the shop cooldown: `recent` holds
    ("to:<master>", "shop", entry) for every purchase already made for it.
    A bag-room refusal cools its shopper, adds a reason to `notes`, and lets
    the next eligible shopper take the errand.
    """
    steps = []
    noted_full = set()
    for entry, (stocked, buy, why) in sorted(_shop_wants(master).items()):
        if master.count(entry) + master.incoming(entry) >= stocked:
            continue
        asked = (recent or {}).get(("to:" + master.name, "shop", int(entry)))
        if asked is not None and asked < COOLDOWN_MINUTES["shop"]:
            continue
        for shopper in _shoppers(crew, entry, vendors_by_map, busy):
            full = (recent or {}).get((shopper.name, FULL_BAGS_SHOP, 0))
            if full is None or full >= FULL_BAGS_SHOP_MINUTES:
                steps.append(_shop_step(shopper, master, why, entry, buy, cap))
                busy.add(shopper.name)
                break
            if notes is not None and shopper.name not in noted_full:
                notes.append(
                    "%s waits out the %d-minute shop backoff after the bags "
                    "refused a shop item"
                    % (
                        shopper.name,
                        FULL_BAGS_SHOP_MINUTES,
                    )
                )
                noted_full.add(shopper.name)
    return steps


def master_step(tailor, members, at_mailbox=frozenset()):
    """(Step or None, note): a family master's one corps step.

    A master crafts with its family's own craft rhythm and collects its post
    with the family's mail pass, so the corps only posts the bags it made,
    and only while it already stands at a mailbox.
    """
    if not tailor.online:
        return None, "%s is offline" % tailor.name
    if tailor.name not in at_mailbox:
        return None, (
            "%s sews with its family; its bags go out from the next mailbox "
            "it stands at" % tailor.name
        )
    step = _post_step(tailor, _takers(tailor, members), walk=False)
    if step:
        return step, ""
    return None, "%s stands at a mailbox with no bag a guildmate needs" % tailor.name


def tailor_step(
    tailor,
    members,
    family,
    trainable,
    vendors,
    cap=NEAR,
    by_post=frozenset(),
    at_mailbox=frozenset(),
    recent=None,
):
    """(Step or None, note): this tailor's one step this pass, and why."""
    if tailor.family:
        return master_step(tailor, members, at_mailbox)
    if not tailor.online:
        return None, "%s is offline" % tailor.name
    step = _post_step(tailor, _takers(tailor, members), cap)
    if step:
        return step, ""
    step = _collect_step(tailor, cap)
    if step and not _cooling(step, recent):
        return step, ""
    bag, reach = target_bag(tailor, members, trainable, vendors, by_post)
    bolt = skillup_bolt(tailor, members, trainable)
    step = _train_step(tailor, bag, bolt, trainable, cap)
    if step:
        return step, ""
    if bag is not None:
        step = _bag_steps(
            tailor, bag, reach, trainable, vendors, cap, _takers(tailor, members)
        )
        if step:
            return step, ""
        if reach == "post":
            return None, "%s waits for the %s pattern by post" % (tailor.name, bag.name)
        if _can_make(tailor, bag):
            return None, "%s can make a %s and nobody in the guild would wear it" % (
                tailor.name,
                bag.name,
            )
    if bolt is not None and tailor.knows_recipe(bolt.spell):
        cloth, per = _cloth_for(bolt)
        n = min(CRAFT_BATCH, tailor.count(cloth) // per)
        if n > 0:
            return _craft(tailor, bolt, n, "a skill-up"), ""
    what = bag.name if bag is not None else reach
    return None, "%s waits for materials (%s)" % (tailor.name, what)


def _cooling(step, recent) -> bool:
    minutes = COOLDOWN_MINUTES.get(step.action, 30)
    if step.action == "craft" and int(step.key) in BAG_SPELLS:
        minutes = BAG_CRAFT_MINUTES
    age = (recent or {}).get((step.holder, step.action, int(step.key)))
    if age is not None and age < minutes:
        return True
    if step.action == "collect":
        full = (recent or {}).get((step.holder, FULL_BAGS_COLLECT, int(step.key)))
        return full is not None and full < FULL_BAGS_COLLECT_MINUTES
    return False


def _may_fetch(member, pattern, vendors_by_map) -> bool:
    """Could this guildmate buy `pattern` where it stands, for the guild?"""
    return (
        not member.family
        and member.online
        and int(member.level or 0) >= FETCH_MIN_LEVEL
        and member.map_id is not None
        and not classic.stands_outside(member)
        and int(pattern) in (vendors_by_map or {}).get(member.map_id, ())
    )


def patterns_by_post(tailor, crew, vendors_by_map) -> frozenset:
    """The patterns the guild can put in this tailor's mailbox.

    One already in a letter to it, one a guildmate outside the family carries,
    or one sold on the map where a guildmate who could buy it stands.
    """
    out = set()
    for bag in BAGS:
        if bag.source != "pattern" or not _classic(bag):
            continue
        pattern = int(bag.pattern)
        carried = any(
            m.count(pattern)
            for m in crew
            if m.name != tailor.name and not m.family and not classic.stands_outside(m)
        )
        buyable = pattern in PATTERN_PRICE and any(
            _may_fetch(m, pattern, vendors_by_map)
            for m in crew
            if m.name != tailor.name
        )
        if tailor.incoming(pattern) or carried or buyable:
            out.add(pattern)
    return frozenset(out)


def _fetching(crew, pattern, recent) -> bool:
    """Is a guildmate already on its way to buy this pattern?"""
    names = {m.name for m in crew}
    return any(
        action == "fetch"
        and int(key) == int(pattern)
        and holder in names
        and age < FETCH_GUILD_MINUTES
        for (holder, action, key), age in (recent or {}).items()
    )


def fetch_step(tailor, bag, crew, vendors_by_map, busy, recent, cap=NEAR):
    """A guildmate buys the tailor's pattern where it is sold and posts it at
    once, by entry; None when nobody should go now.

    Nobody goes while the pattern is already carried in the guild, in a letter
    to the tailor, or on another guildmate's way (FETCH_GUILD_MINUTES). The
    buyer is the highest-level guildmate who stands on the vendor's map and is
    free, and one whose fetch did not work waits out its own cooldown.
    """
    pattern = int(bag.pattern)
    if tailor.incoming(pattern) or tailor.count(pattern):
        return None
    if any(m.count(pattern) for m in crew if not m.family and m.name != tailor.name):
        return None
    if _fetching(crew, pattern, recent):
        return None
    buyers = [
        m
        for m in crew
        if m.name != tailor.name
        and m.name not in busy
        and _may_fetch(m, pattern, vendors_by_map)
        and (recent or {}).get((m.name, "fetch", pattern), COOLDOWN_MINUTES["fetch"])
        >= COOLDOWN_MINUTES["fetch"]
    ]
    if not buyers:
        return None
    buyer = sorted(buyers, key=lambda m: (-int(m.level or 0), m.name))[0]
    price = PATTERN_PRICE.get(pattern, 0)
    return Step(
        buyer.name,
        "fetch",
        pattern,
        "%s walks to a vendor for the %s pattern and posts it to %s"
        % (buyer.name, bag.name, tailor.name),
        rows=(
            Row(
                "buy",
                "entry:%d count:1 max:%d" % (pattern, _ceiling(price)),
                "",
                source_for("fetch", pattern),
            ),
            _walk_to_mailbox("fetch", pattern, cap),
            send_by_entry(
                pattern, "For the guild tailor", tailor.name, "supply", pattern
            ),
        ),
        walk=Row(
            "buy",
            "walk-to-vendor item:%d%s" % (pattern, guildroute.errand_cap_word(cap)),
            "",
            source_for("fetch-walk", pattern),
        ),
    )


@dataclass(frozen=True)
class CorpsPlan:
    corps: dict
    steps: tuple = ()
    notes: tuple = ()
    # Members a bag passed over because one waits in their mail (#1605).
    mail_waits: tuple = ()


def _supply_for(tailor, crew, facts, busy, room, recent, travel) -> list:
    """Letters the guild posts to a tailor that has no step of its own, and
    the guildmate who fetches its pattern when nobody carries one.

    `facts` is (trainable, vendors, by_post, vendors_by_map) for the tailor;
    `travel` is (cap, mailbox_yards) for the walks the letters take.
    """
    trainable, vendors, by_post, vendors_by_map = facts
    cap, near = travel
    bag, reach = target_bag(tailor, crew, trainable, vendors, by_post)
    bolt = skillup_bolt(tailor, crew, trainable)
    out = []
    # The pattern gates the bag, so its fetch goes before the cloth letters.
    if reach == "post" and room > 0:
        fetch = fetch_step(tailor, bag, crew, vendors_by_map, busy, recent, cap)
        if fetch is not None:
            busy.add(fetch.holder)
            out.append(fetch)
    left = room - len(out)
    if left > 0:
        letters = supply_steps(tailor, bag, bolt, crew, busy, left, recent, near, cap)
        out.extend(s for s in letters if not _cooling(s, recent))
    return out


def _working_tailor(post, named, busy, notes):
    """The tailor a post names, or None with the note saying why it sits out."""
    if post.role != "tailor":
        return None
    tailor = named.get(post.name)
    if tailor is None:
        notes.append("%s holds a post and is missing from the crew" % post.name)
    elif tailor.name in busy:
        notes.append("%s is already on a corps errand" % tailor.name)
    elif classic.stands_outside(tailor):
        notes.append(classic.outside_note_for(tailor.name, tailor))
    else:
        return tailor
    return None


def _guild_steps(
    guild_facts,
    posts,
    recent,
    busy,
    steps,
    notes,
    travel=(NEAR, None),
    at_mailbox=frozenset(),
    waits=None,
) -> None:
    """One guild's tailors: a step each, or letters from their guildmates.

    `waits`, when given, collects `_mail_waits` for every working tailor."""
    crew, family, trainable_by_map, vendors_by_map = guild_facts
    named = {m.name: m for m in crew}
    letters = 0
    for post in posts:
        tailor = _working_tailor(post, named, busy, notes)
        if tailor is None:
            continue
        if waits is not None:
            waits.extend(_mail_waits(tailor, crew))
        trainable = frozenset((trainable_by_map or {}).get(tailor.map_id, ()))
        vendors = frozenset((vendors_by_map or {}).get(tailor.map_id, ()))
        by_post = patterns_by_post(tailor, crew, vendors_by_map)
        if tailor.family and tailor.online:
            steps.extend(
                shop_steps(
                    tailor, crew, vendors_by_map, busy, recent, travel[0], notes=notes
                )
            )
        step, why = tailor_step(
            tailor,
            crew,
            family,
            trainable,
            vendors,
            travel[0],
            by_post,
            at_mailbox,
            recent,
        )
        if step is not None and not _cooling(step, recent):
            steps.append(step)
            busy.add(tailor.name)
            continue
        notes.append(
            "%s: %s waits out its cooldown" % (tailor.name, step.action)
            if step
            else why
        )
        if tailor.online and letters < SUPPLY_LETTERS_PER_GUILD:
            room = SUPPLY_LETTERS_PER_GUILD - letters
            facts = (trainable, vendors, by_post, vendors_by_map)
            sent = _supply_for(tailor, crew, facts, busy, room, recent, travel)
            steps.extend(sent)
            letters += len(sent)


def plan(
    members,
    family_by_guild,
    trainable_by_map,
    vendors_by_map,
    recent,
    busy,
    walk_yards=guildroute.MAIL_RUN_YARDS,
    mailbox_yards=None,
    at_mailbox=frozenset(),
) -> CorpsPlan:
    """Every guild's corps, and each tailor's step this pass.

    `members` are every member of every family guild (Member). `family_by_guild`
    maps a guild to its family Members. `trainable_by_map` and `vendors_by_map`
    map a map id to the tailoring spells a trainer there teaches and the items a
    vendor there sells. `recent` maps
    (holder, action, key) to the minutes since the last row of that step; `busy`
    holds names already on a walk. `walk_yards` is the cap the walk rows ask for
    (`guildroute.walk_cap`), and `mailbox_yards` maps a member to its nearest
    mailbox's distance, so the nearest sender is asked first. `at_mailbox`
    names the family masters standing at a mailbox now (`master_step`).
    """
    corps = plan_corps(members)
    by_guild = {}
    for m in members or ():
        by_guild.setdefault(m.guild, []).append(m)
    busy = set(busy or ())
    steps, notes, waits = [], [], []
    travel = (float(walk_yards), mailbox_yards)
    for guild, posts in sorted(corps.items()):
        facts = (
            by_guild.get(guild, []),
            (family_by_guild or {}).get(guild, ()),
            trainable_by_map,
            vendors_by_map,
        )
        _guild_steps(
            facts,
            posts,
            recent,
            busy,
            steps,
            notes,
            travel,
            frozenset(at_mailbox or ()),
            waits,
        )
    # After every tailor, so a letter of runes never takes a bag's courier.
    for _guild, crew in sorted(by_guild.items()):
        steps += rune_steps(crew, busy, recent, mailbox_yards, travel[0])
    return CorpsPlan(
        corps=corps,
        steps=tuple(steps),
        notes=tuple(n for n in notes if n),
        mail_waits=tuple(dict.fromkeys(waits)),
    )


# ---------------------------------------------------------------------------
# WHAT THE PAGE SAYS.


def _made(row) -> bool:
    """A craft row the world says completed: applied, and not a refusal."""
    if str(row.get("status") or "") != "applied":
        return False
    result = row.get("result")
    try:
        body = json.loads(result) if isinstance(result, str) else (result or {})
    except (TypeError, ValueError):
        return True
    return not isinstance(body, dict) or body.get("outcome") != "refused"


def bags_made(rows) -> dict:
    """name -> {bag name: count} from the corps' craft rows."""
    names = {r.spell: r.name for r in BAGS}
    out = {}
    for row in rows or ():
        source = str(row.get("source") or "")
        parts = source.split(":")
        if len(parts) != 3 or parts[0] != SOURCE or parts[1] != "craft":
            continue
        try:
            spell = int(parts[2])
        except ValueError:
            continue
        if spell not in names or not _made(row):
            continue
        who = str(row.get("target_name") or "")
        out.setdefault(who, {})
        out[who][names[spell]] = out[who].get(names[spell], 0) + 1
    return out


def corps_line(post, made) -> str:
    """One sentence for a member's corps post and what it has made."""
    line = "corps: %s" % post.said
    bags = (made or {}).get(post.name) or {}
    if bags:
        line += "; made " + ", ".join(
            "%d %s" % (n, name) for name, n in sorted(bags.items())
        )
    return line


def attach_corps(lineup, posts, made) -> dict:
    """The lineup with a `corps` line on each posted maintenance member.

    `lineup` is one guild's `raidlineup.build_lineup` result, changed in place
    and returned; `posts` are that guild's `plan_corps` posts.
    """
    by_name = {p.name: p for p in posts or ()}
    total = 0
    for member in lineup.get("maintenance") or ():
        post = by_name.get(member.get("name"))
        if post is None:
            continue
        member["corps"] = corps_line(post, made)
        member["profession"] = {
            "role": post.role,
            "skill": SKILL_NAMES.get(post.skill, ""),
            "value": post.value,
            "max": post.cap,
        }
        total += sum(((made or {}).get(post.name) or {}).values())
    lineup["corps"] = {
        "bags_made": total,
        "said": "crafting corps: %d bag%s made" % (total, "" if total == 1 else "s"),
    }
    return lineup


# ---------------------------------------------------------------------------
# FROM THE BRIDGE'S ROWS.


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _grouped(rows, key, make) -> dict:
    """`make(row)` for each row, grouped by the int in `key`."""
    out = {}
    for row in rows or ():
        out.setdefault(_int(row.get(key)), []).append(make(row))
    return out


def _held_from(row) -> Held:
    return Held(
        _int(row.get("item_guid")), _int(row.get("entry")), _int(row.get("count"), 1)
    )


def _letter_from(row) -> Letter:
    return Letter(
        _int(row.get("mail_id")),
        _int(row.get("item_guid")),
        _int(row.get("entry")),
        _int(row.get("count"), 1),
        bool(_int(row.get("ready"))),
    )


def _skill_pair(row) -> tuple:
    return _int(row.get("skill")), (_int(row.get("value")), _int(row.get("max")))


def members_from_rows(
    member_rows,
    skill_rows,
    spell_rows,
    item_rows,
    mail_rows,
    bag_rows,
    maintenance,
    family,
):
    """Member facts out of the rows the bridge read; no judgement here.

    `member_rows` carry guild_name, guid, name, class_id, level, online and
    map_id, one per member of every family guild. The other rows are keyed by
    `guid` (skills, spells), `owner` (carried stacks, worn bag slots) or
    `receiver` (mail). `maintenance` and `family` are sets of names.
    """
    maintenance = {str(n) for n in maintenance or ()}
    family = {str(n) for n in family or ()}
    skills = _grouped(skill_rows, "guid", _skill_pair)
    known = _grouped(spell_rows, "guid", lambda r: _int(r.get("spell")))
    carried = _grouped(item_rows, "owner", _held_from)
    mail = _grouped(mail_rows, "receiver", _letter_from)
    bags = _grouped(bag_rows, "owner", lambda r: _int(r.get("slots")))
    out = []
    for row in member_rows or ():
        name, guid = str(row.get("name") or ""), _int(row.get("guid"))
        if not name or not guid:
            continue
        map_id = row.get("map_id")
        out.append(
            Member(
                name=name,
                guild=str(row.get("guild_name") or ""),
                class_id=_int(row.get("class_id")),
                level=_int(row.get("level")),
                online=bool(_int(row.get("online"))),
                map_id=None if map_id is None else _int(map_id),
                zone_id=None
                if row.get("zone_id") is None
                else _int(row.get("zone_id")),
                maintenance=name in maintenance,
                family=name in family,
                skills=dict(skills.get(guid, ())),
                known=frozenset(known.get(guid, ())),
                carried=tuple(carried.get(guid, ())),
                mail=tuple(mail.get(guid, ())),
                worn_bags=tuple(sorted(bags.get(guid, ()))),
                talent_spells=str(row.get("talent_spells") or ""),
                race=_int(row.get("race")),
                money=None if row.get("money") is None else _int(row.get("money")),
            )
        )
    return out


def _row_zone_id(row, map_id, zone_lookup):
    """Resolve map 530 spawn zone from coordinates when creature.zoneId is 0."""
    zone_id = row.get("zone_id")
    if zone_id is not None and _int(zone_id) != 0:
        return _int(zone_id)
    if map_id is None or _int(map_id) != classic.OUTLAND_MAP:
        return zone_id
    x, y = row.get("x"), row.get("y")
    if x is None or y is None:
        return None
    return zone_lookup(classic.OUTLAND_MAP, float(x), float(y))


def places_from_rows(rows, column, *, zone_lookup=places.zone_id_at) -> dict:
    """map id -> frozenset of `column` values, from (map_id, column) rows.

    Outland and Northrend rows are dropped: no trainer or vendor there is on
    the classic ruleset's map. Map 530 rows whose world spawn has `zone_id` 0
    or absent resolve their zone from `(x, y)` via `places.zone_id_at` so the
    Blood Elf and Draenei starting lands are kept while Outland proper drops.
    """
    out = {}
    for row in rows or ():
        map_id = row.get("map_id")
        zone_id = _row_zone_id(row, map_id, zone_lookup)
        if classic.outside_at(map_id, zone_id):
            continue
        out.setdefault(_int(map_id), set()).add(_int(row.get(column)))
    return {k: frozenset(v) for k, v in out.items()}


def recent_from_rows(rows, prefix=SOURCE) -> dict:
    """(holder, action, key) -> minutes since the newest corps row of that step.

    A walk row counts for the step it opens. A supply letter also counts under
    ("to:<tailor>", "supply", entry), so a tailor is not asked for twice.
    `prefix` is the pass's own source: the corps', or raidsupply's (#275).
    """
    out = {}

    def note(key, age):
        if key not in out or age < out[key]:
            out[key] = age

    for row in rows or ():
        parts = str(row.get("source") or "").split(":")
        if len(parts) != 3 or parts[0] != prefix:
            continue
        action = parts[1][: -len("-walk")] if parts[1].endswith("-walk") else parts[1]
        key, age = _int(parts[2], -1), _int(row.get("age"), 0)
        note((str(row.get("target_name") or ""), action, key), age)
        if (
            action == "collect"
            and parts[1] == "collect"
            and any(r in str(row.get("result") or "") for r in corpstickets.BAG_REASONS)
        ):
            note((str(row.get("target_name") or ""), FULL_BAGS_COLLECT, key), age)
        if (
            action == "shop"
            and parts[1] == "shop"
            and any(r in str(row.get("result") or "") for r in corpstickets.BAG_REASONS)
        ):
            note((str(row.get("target_name") or ""), FULL_BAGS_SHOP, 0), age)
        if action in ("supply", "shop") and row.get("target_arg"):
            note(("to:" + str(row["target_arg"]), action, key), age)
    return out


def posts_for_lineup(lineup, guild, skill_rows) -> tuple:
    """The corps posts for one guild's lineup, from name-keyed skill rows.

    The page's own read: `skill_rows` carry name, skill, value and max.
    """
    by_name = {}
    for row in skill_rows or ():
        by_name.setdefault(str(row.get("name") or ""), {})[_int(row.get("skill"))] = (
            _int(row.get("value")),
            _int(row.get("max")),
        )
    crew = [
        Member(
            name=str(m.get("name")),
            guild=guild,
            maintenance=True,
            skills=by_name.get(str(m.get("name")), {}),
        )
        for m in lineup.get("maintenance") or ()
    ]
    return plan_corps(crew).get(guild, ())
