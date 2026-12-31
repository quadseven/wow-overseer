"""One loot policy for the two family guilds: a guild handles loot like a guild.

WHY. Every path that sells an item to a vendor wrote its own rule, and each
rule was narrower than the guild's. The gate `bridge._epic_blocks` kept the
epics a member could wear and the bind-on-equip rares that were an upgrade,
and let everything else go to the vendor: a green or a blue nobody asked
about, an epic no class can wear, a soulbound piece the holder did not need.
Over a week the two guilds sold about 2,500 uncommon and 1,500 rare items
this way, and the same gate had let eight epics go before it existed.

THE POLICY, in priority order (the first rule that claims an item decides):

  1. An upgrade for anyone in the guild: equip it, or pass it to the
     guildmate it upgrades.                                        UPGRADE
     One carried copy per member it upgrades (#4485): a holder's further
     copies of the same piece fall to the rules below, as if they upgraded
     nobody (`_is_further_copy`).
     In the guild means the holder's own guild (#2215): gear routing carries
     nothing across a guild line, so a piece only another guild's member
     wants goes to the bank or the auction house, never to the vendor or a
     disenchant.
  2. Somebody could use it, or nobody could: the guild bank or the auction
     house, a listing the bot posts itself.                    BANK_OR_AUCTION
     A piece nobody can use that is soulbound cannot go to either, so it is
     disenchanted.                                                DISENCHANT
     TRULY TRASH is disenchanted too: an unbound uncommon-to-epic piece that
     upgrades nobody, whose expected auction value is under `TRASH_CEILING`
     copper, and that a guild enchanter's Enchanting skill can break down
     (`decide`'s `auction_value` and `enchanters` judges). A worthwhile piece
     keeps BANK_OR_AUCTION, and so does a piece no enchanter can break down:
     it is never vendored.
     One exit from the shelf: a common or uncommon recipe the item plan
     has listed `FAILED_LISTINGS_BEFORE_VENDOR` times, each returned
     unsold, goes to the vendor (the plan's R9 fallback). The policy asks
     the `failed_listings` judge for the count and shelves the recipe
     when the judge is absent or cannot answer, and a bound recipe never
     lists, so it never falls back.
     A second exit from the shelf (full-banks gear fallback, itemplan rule R8,
     #3731): when the holder is under `BAG_FLOOR` free carried slots and both
     its personal bank and the guild bank were read as full, an uncommon piece
     with a vendor price, or a soulbound rare piece with a vendor price, that
     upgrades neither its holder nor (when tradable) any guildmate in reach
     goes to the vendor. Never epics, never unbound rares, never a piece the
     holder wears or would wear, never fire resistance gear the raid asks for,
     never quest items, and never when any required fact was unread (HOLD
     stays HOLD).
     A third exit (gem/essence guild reserve and raid-seat lockboxes, #3731):
     gems (class 3) with a vendor price and classic mithril/thorium essences
     sell above a per-guild reserve (40 gems, 100 essences across bags and
     banks) unless named by an open guild craft, the fire gear plan, raid
     supplies, or a seat's quest; non-rogue raid-seat lockboxes with a vendor
     price sell under `BAG_FLOOR` (8 free slots) with no mail. Both refuse
     quality 3 and up, fire resistance, quest starters, and unread facts.
  3. Vendor only gray (quality 0) and junk.                           VENDOR

`decide` is the whole policy: pure, rows in, a `Verdict` out. No MySQL, no
clock. `bridge._loot_policy_blocks` reads the facts and asks it once per item,
before every writer of a `sell`, `destroy` or `disenchant` row writes one.

USABLE means some member's class, level and proficiency could equip it (the
rule the epic gate already used: `bag_pressure._could_be_worn` at the level
cap, with the armour and weapon training `gear` knows), or it is a recipe,
reagent, consumable, trade good, gem or container, which the guild's trades
and bags use.

FAIL CLOSED. A fact that is unread, or a judge that could not answer, gives
HOLD: the item stays in the bags. Nothing here ever sells on a guess.

WHAT THIS DOES NOT DO. It decides; it does not move anything. The item plan
(`itemplan`), the guild jobs and the gear routing carry the routes out, each
as they already do. It grants nothing and lists nothing on the auction house
by itself: a listing is only ever one the bot posts from its own bags.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import bag_pressure
import fireplan
import raidsupply

VENDOR = "VENDOR"
UPGRADE = "UPGRADE"
BANK_OR_AUCTION = "BANK_OR_AUCTION"
DISENCHANT = "DISENCHANT"
HOLD = "HOLD"
ROUTES = (VENDOR, UPGRADE, BANK_OR_AUCTION, DISENCHANT, HOLD)

# item_template.Quality.
POOR = 0
COMMON = 1
UNCOMMON = 2
RARE = 3
# Molten Core fire resistance gear entries: never vendored by full-banks exit.
_FIRE_GEAR_ENTRIES = frozenset(g.entry for g in raidsupply.FIRE_GEAR)
# Raid supplies and their crafting reagents: never counted as surplus.
_RAID_SUPPLY_ENTRIES = frozenset(
    {s.entry for s in raidsupply.SUPPLIES}
    | {entry for s in raidsupply.SUPPLIES if s.make for entry, _n in s.make.reagents}
)
# Fire gear plan items, plans, crafted pieces, reagents, and turn-ins (#3731).
FIRE_PLAN_ENTRIES = frozenset(
    set(fireplan.ITEM_NAMES)
    | {p.entry for p in fireplan.PLANS}
    | {p.piece for p in fireplan.PLANS}
    | {entry for p in fireplan.PLANS for entry, _n in p.reagents}
    | {
        entry
        for _q, needs in (
            fireplan.TURNINS + fireplan.NEUTRAL_TURNINS + (fireplan.FRIENDLY_TURNIN,)
        )
        for entry, _n in needs
    }
)
# Per-guild unit reserves (bags + personal banks + guild bank) for Slice D (#3731).
GEM_GUILD_RESERVE = 40
ESSENCE_GUILD_RESERVE = 100
# Mithril-age (40-50) and Thorium-age (50-60) elemental essences (#3731).
# Elemental Fire (7068) stays in raidsupply.SUPPLIES; enchanting essences have
# no vendor price and stay in craft_rhythm.
CLASSIC_ESSENCE_ENTRIES = frozenset(
    {
        7075,  # Core of Earth
        7076,  # Essence of Earth
        7077,  # Heart of Fire
        7078,  # Essence of Fire
        7079,  # Globe of Water
        7080,  # Essence of Water
        7081,  # Breath of Wind
        7082,  # Essence of Air
        7972,  # Ichor of Undeath
        10286,  # Heart of the Wild
        12803,  # Living Essence
        12808,  # Essence of Undeath
    }
)
# Raid combat mana runes (own cooldown, not junk; #3731).
DEMONIC_RUNE = 12662  # soulbound
DARK_RUNE = 20520  # tradable
MANA_RUNES = frozenset({DEMONIC_RUNE, DARK_RUNE})
# Classes with no mana bar (Warrior, Rogue, Death Knight): can never use a
# bound Demonic Rune.
ZERO_MANA_CLASSES = frozenset({1, 4, 6})
_GEM_CLASS = 3
_TRADE_CLASS = 7
_ROGUE_CLASS = 4
_QUEST_CLASS = 12
# item_template.class values the guild's trades and bags use: consumable,
# container, gem, reagent, trade goods, recipe, quiver.
_GUILD_USED_CLASSES = frozenset({0, 1, 3, 5, 7, 9, 11})
_EQUIPMENT = bag_pressure.EQUIPMENT_CLASSES
_JUNK_CLASS = 15  # miscellaneous
_JUNK_SUBCLASS = 0  # "Junk"
_RECIPE_CLASS = 9
# item_template.bonding: 1 is bind on pickup, 4 is quest-bound.
_BOUND_ON_PICKUP = frozenset({1, 4})
_SOULBOUND = 0x1  # item_instance.flags bit 1
# "Truly trash" ceiling: an unbound piece whose expected auction value is under
# this many copper (one gold) is disenchanted for enchanting materials rather
# than shelved. It is twice itemplan.AUCTION_MIN_GAIN, the least a listing must
# clear over the vendor for the item plan to list at all, so a piece the plan
# would not bother to list is not worth shelving either.
TRASH_CEILING = 10_000
# The item plan's recipe exit (itemplan rule R9, #3731): a recipe its holder
# listed this many times, each listing returned unsold, falls back to the
# vendor. Mirrors itemplan.FAILED_LISTINGS_BEFORE_VENDOR; the two constants
# are one rule stated in two modules and must move together.
FAILED_LISTINGS_BEFORE_VENDOR = 2
# Bounded time a carried guildmate-upgrade piece waits for gear routing before
# a member at or below the bag floor may vendor it (#3731). Zero free slots
# does not skip this wait.
GUILDMATE_UPGRADE_WAIT_SECONDS = 1800.0
# item_template.InventoryType values one member can wear two of: finger,
# trinket and one-hand weapon. A copy count allows each member two of these.
_WORN_IN_PAIRS = frozenset({11, 12, 13})
# Epic quality and above: floor relief never vendors epics.
EPIC = 4


@dataclass(frozen=True)
class Verdict:
    """Where an item goes, and why, in words the log can print."""

    route: str
    why: str
    wanted_by: tuple = ()
    # A HOLD that only says the piece is bound and stays with its holder: it
    # may go into the holder's own bank, but into nobody else's hands or the
    # guild's vault. Every other HOLD (an unread fact, a quest that names it)
    # moves nowhere.
    stays: bool = False
    # A VENDOR verdict for common trade stock (a herb, a reagent, a potion):
    # it may be sold, and it may also be deposited, so the item plan can bank
    # a stack the sale pass keeps for a trade (#4167). Gray and junk never are.
    bankable: bool = False
    # It would be an UPGRADE if a hand-over from its holder reached the members
    # in `wanted_by` (#2215). It goes to the bank or the auction house, never to
    # a disenchant, and nothing new sells it: `floor_relief_allows` treats it as
    # the upgrade.
    out_of_reach: bool = False


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def guild_reserve_for_entry(item_class: int | None, entry: int | None) -> int:
    """Per-guild unit reserve (bags + banks) for Slice D vendor surplus (#3731).
    Returns 0 for entries outside the gem / classic-essence reserve rule."""
    if item_class == _GEM_CLASS:
        return GEM_GUILD_RESERVE
    if item_class == _TRADE_CLASS and entry in CLASSIC_ESSENCE_ENTRIES:
        return ESSENCE_GUILD_RESERVE
    return 0


def is_junk(row: dict) -> bool:
    """A gray item, or an item the game itself files as junk."""
    quality = _int(row.get("quality"))
    if quality == POOR:
        return True
    return (
        quality == COMMON
        and _int(row.get("item_class")) == _JUNK_CLASS
        and _int(row.get("subclass")) == _JUNK_SUBCLASS
        and (_int(row.get("lock_id")) or 0) <= 0
    )


def is_bound(row: dict) -> bool:
    """Soulbound already, or bound the moment it was picked up."""
    flags = _int(row.get("instance_flags"))
    bonding = _int(row.get("bonding"))
    if flags is None or bonding is None:
        return True  # unread binding: treated as bound, the cautious answer
    return bool(flags & _SOULBOUND) or bonding in _BOUND_ON_PICKUP


def _is_equipment(row: dict) -> bool:
    return (
        _int(row.get("item_class")) in _EQUIPMENT
        and (_int(row.get("inventory_type")) or 0) != 0
    )


def _wearable(row: dict, guild_classes) -> bool:
    """Could some member's class equip it at the cap, with its training?"""
    classes = bag_pressure._epic_wearer_classes(row, guild_classes)
    if not classes:
        return False
    level = _int(row.get("required_level"))
    if level is None or level > bag_pressure.GUILD_LEVEL_CAP:
        return False
    return bag_pressure._could_be_worn(
        row,
        _int(row.get("quality")),
        _int(row.get("item_class")),
        _int(row.get("inventory_type")),
        classes,
    )


def _can_disenchant(row: dict) -> bool:
    """Would the core let any enchanter break it down (class, quality, table)?"""
    return (
        _int(row.get("item_class")) in bag_pressure.DISENCHANT_CLASSES
        and _int(row.get("quality")) in bag_pressure.DISENCHANT_QUALITIES
        and (_int(row.get("disenchant_id")) or 0) > 0
    )


def _is_class_book(row: dict) -> bool:
    """Whether `row` is an unbound class spell book with a vendor price."""
    return (
        _int(row.get("item_class")) == _RECIPE_CLASS
        and not is_bound(row)
        and (_int(row.get("sell_price")) or 0) > 0
        and _int(row.get("required_skill")) == 0
        and (_int(row.get("allowable_class")) or 0) > 0
        and (_int(row.get("spell_id")) or 0) > 0
    )


def _class_book_or_recipe_fallback(
    row: dict,
    failed_listings,
    surplus_class_book,
    house_closed: bool = False,
    recipe_learnable=None,
):
    """Vendor fallback for a confirmed surplus class book or repeatedly unsold recipe."""
    if _is_class_book(row):
        if surplus_class_book is not None and surplus_class_book(row):
            return Verdict(
                VENDOR,
                "surplus class book; every guild member of that class already knows it",
            )
        return None
    return _recipe_vendor_fallback(
        row,
        failed_listings,
        house_closed=house_closed,
        recipe_learnable=recipe_learnable,
    )


def decide(
    row: dict,
    guild_classes,
    upgrade=None,
    auction_value=None,
    enchanters=None,
    failed_listings=None,
    copies=None,
    reach=None,
    surplus_class_book=None,
    surplus_green_gear=None,
    grey_starter=None,
    house_closed: bool = False,
    recipe_learnable=None,
    full_banks_gear=None,
    guild_reserve_surplus=None,
    seat_lockbox_sell=None,
    mana_rune_sell=None,
    seat_card_sell=None,
    raiders=None,
) -> Verdict:
    """The policy's verdict for one carried item.

    `row` carries `quality`, `item_class`, `subclass`, `inventory_type`,
    `required_level`, `allowable_class`, `bonding`, `instance_flags`,
    `holder_class`, `quest_needed` and `disenchant_id`. `guild_classes` is every class among
    the guilds' members. `upgrade(row)` names the members whose own equip
    judge would put the piece on over what they wear now, or None when it
    could not be read; it is asked only for a piece some class could wear.
    `auction_value(row)` is the item's expected auction copper, None when it
    could not be read; `enchanters()` is {name: Enchanting skill} for the guild
    enchanters, None or empty when there are none. Both are asked only for an
    unbound, disenchantable piece, and without them it is shelved, never broken
    down: a missing judge never turns a piece into trash.
    `failed_listings(row)` is how many auction listings of this instance were
    applied and came back unsold, None when that could not be read; it is
    asked only for an unbound common or uncommon recipe with a vendor price,
    and without it the recipe is shelved: a missing judge never vendors a
    recipe either.
    `copies(row)` is every copy of this piece in the holder's own bags, this
    one included, each with `item_guid`, `instance_flags` and `bonding`, or
    None when they could not be read; it is asked only for a piece that
    upgrades somebody, and without it every copy counts as an upgrade.
    `reach(names)` is the part of `names` a hand-over from the holder can reach
    (`guildreach`): a piece is kept as an upgrade only for them, and one that
    upgrades only members out of reach is shelved, never sold or disenchanted
    for it. Without it every name counts.
    `raiders(names)` is the part of `names` that raids, given for a raid seat:
    while its bags and banks are full it keeps a piece only for them.
    """
    if "quest_needed" in row:
        # A quest in the holder's log names the item (the item is the quest's
        # source, drop or required item): it stays, whatever its class or
        # quality, because the quest cannot be finished without it. Unread is
        # held too.
        needed = row.get("quest_needed")
        if needed is None:
            return Verdict(HOLD, "its quest log could not be read")
        if needed:
            return Verdict(HOLD, "a quest in the holder's log names it")
    quality = _int(row.get("quality"))
    if quality is None:
        return Verdict(HOLD, "its quality could not be read")
    if _int(row.get("instance_flags")) is None or _int(row.get("bonding")) is None:
        # Fail closed before ANY verdict, a vendor one included: an item whose
        # binding was never read is kept (item plan rule R1).
        return Verdict(HOLD, "its binding could not be read")
    if is_junk(row):
        return Verdict(VENDOR, "gray or junk")
    if (
        quality <= UNCOMMON
        and (_int(row.get("sell_price")) or 0) == 0
        and grey_starter is not None
        and bool(grey_starter(row))
    ):
        return Verdict(VENDOR, "grey quest starter at level cap with no vendor price")
    equipment = _is_equipment(row)
    if (
        quality == COMMON
        and not equipment
        and _int(row.get("item_class")) != _RECIPE_CLASS
        and guild_reserve_for_entry(
            _int(row.get("item_class")),
            _int(row.get("entry") or row.get("item_entry")),
        )
        == 0
    ):
        return Verdict(VENDOR, "a common item no guild rule claims", bankable=True)
    if equipment and (
        _int(row.get("required_level")) is None
        or _int(row.get("inventory_type")) is None
    ):
        return Verdict(HOLD, "its gear facts could not be read")
    if equipment and not bag_pressure._epic_wearer_classes(row, guild_classes):
        # No class to judge it against: the guild's classes were not read (or
        # a soulbound piece has no known holder class). Unknown is not "nobody".
        return Verdict(HOLD, "the guild's classes could not be read")
    if equipment and _wearable(row, guild_classes):
        return _wearable_verdict(
            row,
            quality,
            upgrade,
            auction_value,
            enchanters,
            copies,
            reach,
            surplus_green_gear,
            full_banks_gear,
            raiders,
        )
    if quality == COMMON and equipment:
        return Verdict(VENDOR, "a common piece no guild class can wear")
    if equipment:
        green = _surplus_green_gear_verdict(
            row,
            quality,
            surplus_green_gear,
            "surplus uncommon gear no guild class can wear",
            auction_value=auction_value,
            enchanters=enchanters,
        )
        if green is not None:
            return green
        full_exit = _full_banks_gear_exit(
            row,
            quality,
            full_banks_gear,
            "surplus gear no guild class can wear",
            auction_value=auction_value,
            enchanters=enchanters,
        )
        if full_exit is not None:
            return full_exit
    if _int(row.get("item_class")) == _RECIPE_CLASS:
        fallback = _class_book_or_recipe_fallback(
            row,
            failed_listings,
            surplus_class_book,
            house_closed=house_closed,
            recipe_learnable=recipe_learnable,
        )
        if fallback is not None:
            return fallback
    slice_d = _slice_d_vendor_exit(
        row, quality, guild_reserve_surplus, seat_lockbox_sell, mana_rune_sell
    )
    if slice_d is not None:
        return slice_d
    if (
        seat_card_sell is not None
        and _seat_card_safe(row, quality)
        and bool(seat_card_sell(row))
    ):
        return Verdict(VENDOR, "a Darkmoon card the guild has to spare (#3731)")
    if _int(row.get("item_class")) in _GUILD_USED_CLASSES:
        return _shelve(row, "the guild's trades use it", usable=True)
    return _shelve(row, "no guild member can use it", False, auction_value, enchanters)


def _slice_d_common_guards(row: dict, quality: int) -> bool:
    """Common hard guards for Slice D vendor exits (#3731): quality <= 2,
    vendor price > 0, readable fire_res == 0, readable start_quest == 0."""
    if quality > UNCOMMON or (_int(row.get("sell_price")) or 0) <= 0:
        return False
    fire_res = _int(row.get("fire_res"))
    if fire_res is None or fire_res > 0:
        return False
    sq = _int(row.get("start_quest"))
    return sq == 0


def _guild_reserve_surplus_safe(row: dict, quality: int) -> bool:
    """Whether `row` is eligible for the gem/essence guild-reserve exit (#3731)."""
    if not _slice_d_common_guards(row, quality):
        return False
    entry = _int(row.get("entry") or row.get("item_entry")) or 0
    if guild_reserve_for_entry(_int(row.get("item_class")), entry) <= 0:
        return False
    return (
        entry not in _FIRE_GEAR_ENTRIES
        and entry not in FIRE_PLAN_ENTRIES
        and entry not in _RAID_SUPPLY_ENTRIES
        and entry not in MANA_RUNES
    )


def _mana_rune_sell_safe(row: dict, quality: int) -> bool:
    """Whether `row` is a mana rune eligible for a vendor exit (#3731):
    bound Demonic Rune on a zero-mana class (Warrior/Rogue/DK), or tradable
    Dark Rune when the judge confirms under-floor with no room anywhere."""
    if not _slice_d_common_guards(row, quality):
        return False
    entry = _int(row.get("entry") or row.get("item_entry")) or 0
    if entry not in MANA_RUNES:
        return False
    if entry == DEMONIC_RUNE:
        holder_class = _int(row.get("holder_class"))
        return holder_class in ZERO_MANA_CLASSES
    return not is_bound(row)


def _seat_lockbox_safe(row: dict, quality: int) -> bool:
    """Whether `row` is a non-rogue raid-seat lockbox eligible to vendor (#3731)."""
    if not _slice_d_common_guards(row, quality):
        return False
    if (
        _int(row.get("item_class")) != _JUNK_CLASS
        or (_int(row.get("lock_id")) or 0) <= 0
    ):
        return False
    holder_class = _int(row.get("holder_class"))
    return holder_class is not None and holder_class != _ROGUE_CLASS


def _seat_card_safe(row: dict, quality: int) -> bool:
    """Whether `row` is an unbound, priced Darkmoon card (#3731). Whether the
    guild can spare it is the caller's judge to say."""
    return (
        quality <= RARE
        and not is_bound(row)
        and (_int(row.get("sell_price")) or 0) > 0
        and _int(row.get("start_quest")) == 0
        and bag_pressure.darkmoon_card(str(row.get("name") or "")) is not None
    )


def _slice_d_vendor_exit(
    row: dict,
    quality: int,
    guild_reserve_surplus,
    seat_lockbox_sell,
    mana_rune_sell=None,
) -> Verdict | None:
    """Gem/essence guild-reserve, non-rogue lockbox, or mana-rune vendor exit (#3731)."""
    if (
        guild_reserve_surplus is not None
        and _guild_reserve_surplus_safe(row, quality)
        and bool(guild_reserve_surplus(row))
    ):
        return Verdict(VENDOR, "guild gem/essence stock above reserve (#3731)")
    if (
        seat_lockbox_sell is not None
        and _seat_lockbox_safe(row, quality)
        and bool(seat_lockbox_sell(row))
    ):
        return Verdict(VENDOR, "non-rogue raid seat lockbox under bag floor (#3731)")
    if (
        mana_rune_sell is not None
        and _mana_rune_sell_safe(row, quality)
        and bool(mana_rune_sell(row))
    ):
        return Verdict(VENDOR, "mana rune under bag floor with no use or room (#3731)")
    return None


def _surplus_green_gear_verdict(
    row: dict,
    quality: int,
    surplus_green_gear,
    why: str,
    auction_value=None,
    enchanters=None,
) -> Verdict | None:
    """DISENCHANT when a guild enchanter can break down truly-trash green gear,
    else VENDOR for confirmed unbound surplus uncommon gear (#2261)."""
    if (
        quality == UNCOMMON
        and not is_bound(row)
        and (_int(row.get("sell_price")) or 0) > 0
        and surplus_green_gear is not None
        and bool(surplus_green_gear(row))
    ):
        breaker = _truly_trash(row, auction_value, enchanters)
        if breaker:
            return Verdict(
                DISENCHANT,
                why
                + "; worth under %d copper, so %s disenchants it"
                % (TRASH_CEILING, breaker),
            )
        return Verdict(VENDOR, why)
    return None


def _full_banks_gear_safe(row: dict, quality: int) -> bool:
    """Whether `row` is eligible for the full-banks gear vendor exit (R8, #3731).

    Allows only non-equipped, non-quest, non-fire-resistance green gear with a
    price or soulbound blue gear with a price that the holder will not grow
    into. Fails closed on missing/unread `fire_res` or `start_quest`.
    """
    if not _is_equipment(row) or row.get("equipment_slot") is not None:
        return False
    if quality >= EPIC or (_int(row.get("sell_price")) or 0) <= 0:
        return False
    if not (quality == UNCOMMON or (quality == RARE and is_bound(row))):
        return False
    if _int(row.get("item_class")) == _QUEST_CLASS:
        return False
    if "start_quest" in row:
        sq = _int(row.get("start_quest"))
        if sq is None or sq > 0:
            return False
    entry = _int(row.get("entry") or row.get("item_entry")) or 0
    if entry in _FIRE_GEAR_ENTRIES:
        return False
    fire_res = _int(row.get("fire_res"))
    if fire_res is None or fire_res > 0:
        return False
    return not _holder_grows_into(row)


def _full_banks_gear_exit(
    row: dict,
    quality: int,
    full_banks_gear,
    why: str,
    auction_value=None,
    enchanters=None,
) -> Verdict | None:
    """Full-banks gear vendor exit when bags are under BAG_FLOOR and both
    personal and guild banks were read as full (#3731)."""
    if full_banks_gear is None or not _full_banks_gear_safe(row, quality):
        return None
    if not bool(full_banks_gear(row)):
        return None
    if not is_bound(row):
        breaker = _truly_trash(row, auction_value, enchanters)
        if breaker:
            return Verdict(
                DISENCHANT,
                why
                + "; worth under %d copper, so %s disenchants it"
                % (TRASH_CEILING, breaker),
            )
    return Verdict(
        VENDOR,
        why + "; bags under floor and personal and guild banks are full (R8)",
    )


def _wearable_verdict(
    row: dict,
    quality: int,
    upgrade,
    auction_value=None,
    enchanters=None,
    copies=None,
    reach=None,
    surplus_green_gear=None,
    full_banks_gear=None,
    raiders=None,
) -> Verdict:
    """A piece some guild class could wear: an upgrade for somebody, or kept."""
    wanted = upgrade(row) if upgrade is not None else None
    if wanted is None:
        return Verdict(HOLD, "the guild's upgrade judge could not answer")
    # A FULL RAID SEAT KEEPS A PIECE FOR RAIDERS ONLY (#3731). Pieces for members
    # who do not raid waited on a hand-over in seats that had no free place, and
    # the seat's sale trips left them where they were.
    if (
        wanted
        and raiders is not None
        and full_banks_gear is not None
        and _full_banks_gear_safe(row, quality)
        and full_banks_gear(row)
    ):
        wanted = tuple(raiders(wanted))
    judges = (auction_value, enchanters, copies, surplus_green_gear, full_banks_gear)
    verdict = _wanted_verdict(row, quality, wanted, *judges)
    near = tuple(wanted) if reach is None else tuple(reach(wanted))
    if verdict.route != UPGRADE or near == tuple(wanted):
        return verdict
    # KEPT ONLY FOR WHOM THE HAND-OVER REACHES (#2215). The piece was kept for
    # members no pass carries it to, so it is judged again without them. That
    # opens the bank and the auction house only, unless the full-banks gear
    # exit applies (holder under BAG_FLOOR, both banks read as full, not an
    # upgrade for holder or any guildmate in reach, #3731).
    verdict = _wanted_verdict(row, quality, near, *judges)
    if verdict.route == UPGRADE:
        return verdict
    if (
        not near
        and row.get("holder") not in wanted
        and verdict.route == VENDOR
        and "personal and guild banks are full (R8)" in verdict.why
    ):
        return verdict
    if verdict.route in (VENDOR, DISENCHANT):
        verdict = _shelve(row, "it upgrades only members out of reach", True)
    return replace(verdict, wanted_by=tuple(wanted), out_of_reach=True)


def _wanted_verdict(
    row: dict,
    quality: int,
    wanted,
    auction_value,
    enchanters,
    copies,
    surplus_green_gear=None,
    full_banks_gear=None,
) -> Verdict:
    """The verdict for a piece `wanted` would put on over what they wear."""
    if wanted and is_bound(row):
        # A bound copy cannot be handed on (gear routing skips it): it can
        # only upgrade the member who holds it, who equips it themselves.
        holder = row.get("holder")
        wanted = tuple(name for name in wanted if holder and name == holder)
    if wanted and _is_further_copy(row, wanted, copies):
        rest = _unwanted_verdict(
            row,
            quality,
            auction_value,
            enchanters,
            surplus_green_gear,
            full_banks_gear,
        )
        return replace(rest, why="a further copy of a piece already kept; " + rest.why)
    if wanted:
        return Verdict(UPGRADE, "an upgrade for %s" % ", ".join(wanted), tuple(wanted))
    return _unwanted_verdict(
        row, quality, auction_value, enchanters, surplus_green_gear, full_banks_gear
    )


def _is_further_copy(row: dict, wanted, copies) -> bool:
    """Do the holder's other copies already serve every member `row` upgrades?

    One copy is kept per member in `wanted`, two of a piece worn in pairs. A
    soulbound copy can serve only its holder, so it is kept for the holder
    first, and every other member is served by a copy that can still be handed
    on. Within each kind the lowest guid is kept, so every caller names the
    same copies. A list that could not be read, that leaves this copy out, or
    that holds a copy with an unread fact makes nothing a further copy.
    """
    found = copies(row) if copies is not None else None
    guid = _int(row.get("item_guid"))
    bound, free = [], []
    for copy in found or ():
        copy_guid = _int(copy.get("item_guid"))
        if copy_guid is None or None in (
            _int(copy.get("instance_flags")),
            _int(copy.get("bonding")),
        ):
            return False
        (bound if is_bound(copy) else free).append(copy_guid)
    if guid is None or guid not in bound + free:
        return False
    each = 2 if _int(row.get("inventory_type")) in _WORN_IN_PAIRS else 1
    own = each if row.get("holder") in wanted else 0
    others = each * sum(1 for name in wanted if name != row.get("holder"))
    if guid in bound:
        return guid in sorted(bound)[own:]
    return guid in sorted(free)[others + max(0, own - len(bound)) :]


def _unwanted_verdict(
    row: dict,
    quality: int,
    auction_value=None,
    enchanters=None,
    surplus_green_gear=None,
    full_banks_gear=None,
) -> Verdict:
    """A piece some guild class could wear that upgrades nobody now."""
    if quality == COMMON:
        return Verdict(VENDOR, "a common piece nobody would wear over their own")
    if is_bound(row) and not _holder_grows_into(row):
        # A BOUND PIECE IS ONLY EVER ITS HOLDER'S (#4204): "a guild member
        # could use it later" cannot come true for anybody else, and holding
        # it for them filled the family's bags for good.
        return _bound_disposal(
            row, "only its holder could ever use it, and it would not", enchanters
        )
    green = _surplus_green_gear_verdict(
        row,
        quality,
        surplus_green_gear,
        "surplus uncommon gear nobody in the guild wears as an upgrade",
        auction_value=auction_value,
        enchanters=enchanters,
    )
    if green is not None:
        return green
    full_exit = _full_banks_gear_exit(
        row,
        quality,
        full_banks_gear,
        "surplus gear nobody in reach wears as an upgrade",
        auction_value=auction_value,
        enchanters=enchanters,
    )
    if full_exit is not None:
        return full_exit
    return _shelve(
        row, "a guild member could use it later", True, auction_value, enchanters
    )


def _holder_grows_into(row: dict) -> bool:
    """Could the holder wear this piece at a level it has not reached yet?
    An unread holder level is answered yes: the piece is kept."""
    holder_level = _int(row.get("holder_level"))
    if holder_level is None:
        return True
    level = _int(row.get("required_level"))
    if level is None or level <= holder_level:
        return False
    holder_class = _int(row.get("holder_class")) or 0
    return holder_class > 0 and _wearable(row, frozenset({holder_class}))


def _bound_disposal(row: dict, why: str, enchanters) -> Verdict:
    """A bound piece its holder will never use (#4204): a holder whose own
    Enchanting reaches it breaks it down, and any other holder sells it,
    because a bound piece can be handed to no other enchanter (#1592). An
    unread enchanter list or skill disenchants rather than sells, and an epic
    is never sold."""
    if _can_disenchant(row):
        skills = enchanters() if enchanters is not None else None
        if skills is None or _int(row.get("disenchant_skill")) is None:
            return Verdict(DISENCHANT, why + "; it is bound, so it is disenchanted")
        holder = row.get("holder")
        own = (
            skills
            if holder is None
            else {n: v for n, v in skills.items() if n == holder}
        )
        breaker = _breakable_by(row, own)
        if breaker:
            return Verdict(
                DISENCHANT, why + "; it is bound, so %s disenchants it" % breaker
            )
    if (_int(row.get("quality")) or 0) >= EPIC:
        return Verdict(HOLD, why + "; it is bound and an epic is never sold")
    return Verdict(VENDOR, why + "; it is bound and its holder cannot break it down")


def _breakable_by(row: dict, enchanters):
    """The guild enchanter (highest skill, then name) whose Enchanting reaches
    the core's RequiredDisenchantSkill for this piece, or None."""
    need = _int(row.get("disenchant_skill"))
    if need is None or need < 0 or not enchanters:
        return None
    able = sorted(
        (name for name, skill in enchanters.items() if (_int(skill) or 0) >= need),
        key=lambda name: (-(_int(enchanters[name]) or 0), name),
    )
    return able[0] if able else None


def _truly_trash(row: dict, auction_value, enchanters):
    """The enchanter who should break this unbound piece down, or None when it
    is worth shelving or nobody can break it down. Unread means shelved."""
    if not (_is_equipment(row) and _can_disenchant(row)) or auction_value is None:
        return None
    value = auction_value(row)
    if value is None or value >= TRASH_CEILING:
        return None
    # The judge answers a read failure itself (an empty answer); a bug in it
    # is not caught here.
    skills = enchanters() if enchanters is not None else None
    return _breakable_by(row, skills)


def _recipe_vendor_fallback(
    row: dict,
    failed_listings,
    house_closed: bool = False,
    recipe_learnable=None,
):
    """The item plan's R9 exit, honored at the write gate (#3731, #2605).

    The plan routes a recipe nobody in the guild can reach to the auction
    house and, after FAILED_LISTINGS_BEFORE_VENDOR listings came back
    unsold (or immediately when the auction house is closed and no guildmate
    can learn it), to SELL_VENDOR. A bound recipe never lists, so it never
    falls back; a rare or better recipe, class book, libram or raid-drop
    recipe is never vendored here; a recipe with no vendor price gains
    nothing at the counter; when the house is closed, a learnable or unread
    guildmate check keeps the recipe (fail closed).
    """
    if is_bound(row):
        return None
    if (_int(row.get("quality")) or 0) > UNCOMMON:
        return None
    if (_int(row.get("sell_price")) or 0) <= 0:
        return None
    if _is_class_book(row) or str(row.get("name") or "").startswith("Libram of "):
        return None
    if (
        _int(row.get("entry") or row.get("item_entry")) or 0
    ) in raidsupply.DROP_RECIPES:
        return None
    if house_closed:
        if recipe_learnable is None:
            return None
        learnable = recipe_learnable(row)
        if learnable is None or learnable:
            return None
        return Verdict(
            VENDOR,
            "auction house is closed and no guildmate can learn it: recipe vendor fallback (R9)",
        )
    if failed_listings is None:
        return None
    failed = _int(failed_listings(row))
    if failed is None or failed < FAILED_LISTINGS_BEFORE_VENDOR:
        return None
    return Verdict(
        VENDOR,
        "unsold after %d auction listings: the item plan's vendor fallback (R9)"
        % failed,
    )


def _shelve(
    row: dict, why: str, usable: bool = False, auction_value=None, enchanters=None
) -> Verdict:
    """Bank or auction an item that can leave the bags. A bound piece nobody
    can use is disenchanted, or sold when its holder cannot break it down
    (#4204); a bound piece its holder could use stays with its holder. An unbound piece
    that is truly trash (worth little, upgrades nobody, an enchanter can break
    it down) is disenchanted too."""
    if not is_bound(row):
        breaker = _truly_trash(row, auction_value, enchanters)
        if breaker:
            return Verdict(
                DISENCHANT,
                why
                + "; worth under %d copper, so %s disenchants it"
                % (TRASH_CEILING, breaker),
            )
        return Verdict(BANK_OR_AUCTION, why + "; the guild bank or the auction house")
    if usable:
        return Verdict(
            HOLD, why + "; it is bound and stays with its holder", stays=True
        )
    return _bound_disposal(row, why, enchanters)


BANK_DEPOSIT = "bank deposit"
GUILD_DEPOSIT = "guild bank deposit"


def allowed(verdict: Verdict, kind: str) -> bool:
    """May a row of this kind be written for an item with this verdict?

    A `sell` or `destroy` is allowed only for VENDOR. A `disenchant` is
    allowed only for DISENCHANT, so an upgrade or something the guild bank
    could take is never broken down.

    A deposit moves nothing out of the guild's hands, so it is the one kind
    that is not about trash. The guild bank takes only what the policy files
    under BANK_OR_AUCTION (an upgrade goes to the guildmate it upgrades, a
    bound piece cannot be banked for the guild). The holder's own bank takes
    that too, and a bound piece that stays with its holder. Both banks also
    take common trade stock (a VENDOR verdict marked `bankable`): the sale pass
    keeps such a stack for a trade, and without the deposit it would stay in
    the bags for good (#4167). An unread fact, a quest in the log that names
    the item, an upgrade for a guildmate, gray and junk are never deposited.
    """
    stock = verdict.route == VENDOR and verdict.bankable
    if kind == GUILD_DEPOSIT:
        return verdict.route == BANK_OR_AUCTION or stock
    if kind == BANK_DEPOSIT:
        return (
            verdict.route == BANK_OR_AUCTION
            or stock
            or (verdict.route == HOLD and verdict.stays)
        )
    if kind == "disenchant":
        return verdict.route == DISENCHANT
    return verdict.route == VENDOR


def _floor_relief_row_safe(row: dict, free_slots: int | None, floor: int) -> bool:
    """Facts that must be sound before any floor policy exception applies."""
    if not isinstance(free_slots, int) or isinstance(free_slots, bool):
        return False
    if not 0 <= free_slots <= floor or row.get("equipment_slot") is not None:
        return False
    if "quest_needed" in row:
        needed = row.get("quest_needed")
        if needed is None or bool(needed):
            return False
    if "sell_price" in row and (_int(row.get("sell_price")) or 0) <= 0:
        return False
    quality = _int(row.get("quality"))
    return quality is not None and quality < EPIC


def floor_relief_allows(
    verdict: Verdict,
    row: dict,
    holder: str,
    *,
    free_slots: int | None,
    floor: int = bag_pressure.TOWN_RUN_FREE_SLOTS,
    waited_seconds: float = 0.0,
    recipe_useless: bool = False,
) -> bool:
    """May a member at or below the town-run floor vendor this item (#3731)?

    Normal policy rules stand whenever the member is above the floor. At or
    below `floor`, the policy yields only for:
      * carried non-epic gear that is not an upgrade for `holder` itself:
        declined / non-upgrade gear (BANK_OR_AUCTION, DISENCHANT, or bound
        HOLD with stays=True), or a piece that upgrades only other members (an
        UPGRADE, or one shelved because they are out of reach) and
        has waited at least `GUILDMATE_UPGRADE_WAIT_SECONDS`. Zero free slots
        alone does not open that sale;
      * recipes marked `recipe_useless` (already known by the holder or
        unlearnable by any family member).

    Never allows equipped gear, real upgrades for `holder` itself, quest items
    an open quest needs (or unread quest log), or unreadable facts (HOLD with
    stays=False).
    """
    if not _floor_relief_row_safe(row, free_slots, floor):
        return False
    if verdict.route == VENDOR:
        return True
    if verdict.route == HOLD and not verdict.stays:
        return False
    upgrade = verdict.route == UPGRADE or verdict.out_of_reach
    if upgrade and (not holder or holder in (verdict.wanted_by or ())):
        return False
    if _is_equipment(row):
        if upgrade:
            return float(waited_seconds or 0.0) >= GUILDMATE_UPGRADE_WAIT_SECONDS
        return verdict.route in (BANK_OR_AUCTION, DISENCHANT) or (
            verdict.route == HOLD and verdict.stays
        )
    if _int(row.get("item_class")) == _RECIPE_CLASS and recipe_useless:
        return verdict.route == BANK_OR_AUCTION or (
            verdict.route == HOLD and verdict.stays
        )
    return False


def kept_line(row: dict, holder: str, verdict: Verdict, kind: str = "sell") -> str:
    """The one log line a refused row writes, naming the route it takes."""
    where = {
        UPGRADE: "gear routing hands it to the guildmate it upgrades",
        BANK_OR_AUCTION: "the item plan banks it or the bot posts it",
        DISENCHANT: "a disenchant carries it out",
        HOLD: "it stays in the bags",
    }.get(verdict.route, "it stays in the bags")
    return "kept %s for %s, no %s: %s (%s); %s" % (
        row.get("name") or "item %s" % row.get("item_guid"),
        holder,
        "vendor sale" if kind != "disenchant" else "disenchant",
        verdict.why,
        verdict.route,
        where,
    )
