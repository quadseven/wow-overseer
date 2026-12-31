"""Which carried piece a member should wear, judged by its spec's gear score.

WHY ITEM LEVEL WAS THE WRONG JUDGE. The equip pass (`gear.equips`) put a piece
on when its item level beat the worn one. Measured on the dev realm on
2026-10-10: the pass held back 42 pieces across the two family guilds after
three `e` commands each, and 31 of them score LOWER than what the member wears
by the member's own spec weights (gearscore.py). Bork, a rogue, was asked to
wear a cloth Mistscape Sash (item level 42) over his leather belt (37); Grug,
a Protection warrior, a Warmonger's Cloak scoring 5 over a worn cloak scoring
39. Every one of those pieces is soulbound now, so each was put on and taken
off again: mod-playerbots' own equip action ("equip upgrades", on loot, trade
and a random non-combat tick) scores items by their stats and puts the better
one back. The bridge asked, the bot undid it, and after three asks the bridge
gave up for a day. Meanwhile the pass never looked at a ring, a neck or a
trinket (`gear._SLOT_BY_INVTYPE` has no bucket for them), refused every
one-hander while a two-hander was worn, and read only uncommon or better
pieces for a guild member.

THE RULE HERE. One opinion, the one the upgrade tracker and the guild's loot
board already use: `gearscore.score` for the member's spec (its played talent
tree, else the raid plan's, `gearupgrades.choose_spec`), with the item
instance's random suffix and enchant folded in, and the stats of its equip
spells: the pinned world writes most classic bonuses as an equip spell, not a
stat row (`preraid.spell_stats`), and mod-playerbots' own scorer counts them.
A caster's robe whose 7 spell power is a spell read as two white stats, so the
pass asked for a +12 stamina apron over it and the bot kept the robe. Where
the spec values nothing on either piece (a level 25 mage's spec weighs stamina
and spirit at 0, so a Runic Stave and a Walking Stick both score 0), the role
weights of statweights.py decide, the module's own scorer that the loot
council shows. A piece is worn when it beats the worn one by MIN_GAIN of its
score, the same ten percent the guild loot board asks
(guildsocial.MIN_GAIN_SHARE) and the margin mod-playerbots' own equip test
applies, so the two do not fight over a sidegrade.

WHAT IT JUDGES THAT THE OLD PASS DID NOT.
  * Necks, rings and trinkets. A pair (two rings, two trinkets) keeps its two
    best pieces; a unique-equipped piece is counted once.
  * The weapon hands as one set. A one-hander and an off-hand piece that
    together beat the two-hander worn are both put on, the main hand first
    (the core refuses an off-hand piece while a two-hander is worn). A shield
    tank's set always holds a shield when it owns one.
  * Usable means usable NOW, by the character's own rows: level, class and
    race masks, the proficiency skill the core checks
    (`recap.item_skill`, from character_skills), dual wield for an off-hand
    weapon, and the off-hand guards of gear.py (a caster's held piece is never
    a warrior's, a tank's off hand holds a shield). A weapon the member lacks
    the skill for is never asked for; `waiting_on_skill` names it, so the
    weapon-skill pass can be pointed at it.

PURE: rows in, `bag_pressure.Equip` rows out. The bridge reads the rows.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import armory
import bag_pressure
import fireplan
import gearscore
import gearupgrades
import guildrun
import preraid
import recap
import statweights
import weaponskill

# The share of the worn piece's score a carried piece must add to be put on.
MIN_GAIN = 0.1
# Bounded per-tier weight inside a score band so equal/near-score heavier class
# armor breaks ties upward without letting low-scored armor strip stronger wear.
TIER_BONUS = 0.05
# A score difference smaller than this is no difference.
EPSILON = 1e-6
# Below this gear score on both pieces the spec has no real opinion (a stray
# point of armour), and the role weights decide.
SCORE_FLOOR = 0.5

ITEM_CLASS_WEAPON, ITEM_CLASS_ARMOR = 2, 4
WEAPON_MISC, WEAPON_FISHING_POLE = 14, 20
DUAL_WIELD_SKILL = 118
# item_template.Flags: ITEM_FLAG_UNIQUE_EQUIPPABLE.
UNIQUE_EQUIPPABLE = 0x80000

# InventoryType -> the slot group a piece is judged in.
SINGLE = {
    1: "head",
    2: "neck",
    3: "shoulder",
    5: "chest",
    20: "chest",
    6: "waist",
    7: "legs",
    8: "feet",
    9: "wrist",
    10: "hands",
    16: "back",
    15: "ranged",
    25: "ranged",
    26: "ranged",
    28: "ranged",
}
PAIRS = {11: "finger", 12: "trinket"}
# character_inventory equipment slot (bag 0) -> the group worn there.
WORN_GROUP = {
    0: "head",
    1: "neck",
    2: "shoulder",
    4: "chest",
    5: "waist",
    6: "legs",
    7: "feet",
    8: "wrist",
    9: "hands",
    10: "finger",
    11: "finger",
    12: "trinket",
    13: "trinket",
    14: "back",
    17: "ranged",
}
MAIN_HAND_SLOT, OFF_HAND_SLOT = 15, 16
ONE_HAND, TWO_HAND, MAIN_HAND_ONLY = 13, 17, 21
SHIELD, OFF_HAND_WEAPON, HELD = 14, 22, 23
HAND_TYPES = frozenset(
    {ONE_HAND, TWO_HAND, MAIN_HAND_ONLY, SHIELD, OFF_HAND_WEAPON, HELD}
)
# The weapon DPS weight a hand reads (gearscore._DPS_WEIGHT's keys).
_KEY = {
    ONE_HAND: "main_hand",
    MAIN_HAND_ONLY: "main_hand",
    TWO_HAND: "two_hand",
    OFF_HAND_WEAPON: "off_hand",
    15: "ranged",
    25: "ranged",
    26: "ranged",
    28: "ranged",
}
# The tanks' specs: a member playing one holds a shield.
SHIELD_TANK_SPECS = frozenset({"warrior-protection", "paladin-protection"})

# gearscore's normalized stat names -> the names statweights prices.
_ROLE_STAT = {
    "agility": "agility",
    "strength": "strength",
    "intellect": "intellect",
    "spirit": "spirit",
    "stamina": "stamina",
    "defense_rating": "defense",
    "dodge_rating": "dodge",
    "parry_rating": "parry",
    "block_rating": "block",
    "block_value": "block_value",
    "hit_rating": "hit",
    "hit_melee_rating": "hit",
    "hit_ranged_rating": "hit",
    "hit_spell_rating": "spell_hit",
    "crit_rating": "crit",
    "crit_melee_rating": "crit",
    "crit_ranged_rating": "crit",
    "crit_spell_rating": "crit",
    "attack_power": "attack_power",
    "ranged_attack_power": "attack_power",
    "spell_power": "spell_power",
    "mp5": "mana_regeneration",
    "weapon_dps": "weapon_dps",
}


@dataclass(frozen=True)
class Wearer:
    """What the judge needs to know about one member."""

    name: str
    class_id: int
    level: int
    race: int = 0
    spec: str | None = None
    role: str = statweights.UNKNOWN
    # character_skills lines held at a value above 0.
    skills: frozenset = field(default_factory=frozenset)
    shield_tank: bool = False

    @property
    def dual_wields(self) -> bool:
        return DUAL_WIELD_SKILL in self.skills


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _skills(text) -> frozenset:
    out = set()
    for part in str(text or "").split(","):
        part = part.strip()
        if part.isdigit():
            out.add(int(part))
    return frozenset(out)


def wearer_from_row(row: dict, tanks=()) -> Wearer | None:
    """A Wearer from one member row (name, class_id, level, race,
    talent_spells, target_tree, skills: the held skill lines, comma
    separated), or None when the row cannot say who."""
    member = guildrun.member_from_row(row)
    if member is None or member.class_id <= 0:
        return None
    tree = member.played_tree or None
    spec, _note = gearupgrades.choose_spec(
        guildrun.raidroles_class_name(member.class_id), tree
    )
    role = statweights.role_for(member.class_id, tree or "")
    if role == statweights.UNKNOWN and spec:
        # No tree spent yet: the role of the spec choose_spec settled on
        # (gearscore's spec files name the same five roles statweights does).
        named = str(gearscore.load_spec(spec).get("role") or "")
        role = named if named in statweights.STAT_WEIGHTS else role
    return Wearer(
        name=member.name,
        class_id=member.class_id,
        level=member.level,
        race=member.race,
        spec=spec,
        role=role,
        skills=_skills(row.get("skills")),
        shield_tank=spec in SHIELD_TANK_SPECS or member.name in set(tanks or ()),
    )


# --- what a piece is worth ---------------------------------------------------


# preraid.spell_stats name -> the item_template stat type it would be on a stat
# row, so gearscore.add_stats folds an equip spell in like a stat. Armour
# penetration and the one-school powers are left out: gearscore scores neither.
_SPELL_STAT_TYPE = {
    "sp": 45,
    "ap": 38,
    "rap": 39,
    "crit": 32,
    "hit": 31,
    "haste": 36,
    "expertise": 37,
    "def": 12,
    "dodge": 13,
    "parry": 14,
    "block": 15,
    "block_value": 48,
    "mp5": 43,
}


def equip_spell_stats(row: dict, book=None) -> dict:
    """{item_template stat type: amount} from the piece's equip spells
    (spellid_1..5 with spelltrigger SPELL_ON_EQUIP), read off their text in
    the book's spells, else spells.json. A spell it cannot read adds nothing."""
    texts = getattr(book, "spells", None)
    out: dict = {}
    for n in range(1, 6):
        spell = _int(row.get(f"spellid_{n}"))
        if spell <= 0 or _int(row.get(f"spelltrigger_{n}")) != preraid.SPELL_ON_EQUIP:
            continue
        for name, amount in preraid.spell_stats(spell, texts).items():
            kind = _SPELL_STAT_TYPE.get(name)
            if kind:
                out[kind] = out.get(kind, 0) + amount
    return out


def stats_of(row: dict, book=None) -> dict:
    """The piece's normalized stats: its template and its equip spells
    (equip_spell_stats), plus its instance's random suffix and enchants when
    an item book is given (armory.instance_stats)."""
    stats = gearscore.add_stats(
        gearscore.stats_from_row(row), equip_spell_stats(row, book)
    )
    if book is not None and (row.get("random_property_id") or row.get("enchantments")):
        try:
            extra, _names = armory.instance_stats(row, book)
        except (KeyError, TypeError, ValueError):
            extra = {}
        stats = gearscore.add_stats(stats, extra)
    return stats


def role_score(stats: dict, role: str) -> float:
    """What the stats are worth to a role by statweights, armour per ten
    points, the way bankpolicy.role_scores prices a piece."""
    weights = statweights.stat_weights(role)
    total = 0.0
    for name, value in stats.items():
        if name == "armor":
            total += weights.get("armor", 0.0) * float(value) / 10.0
            continue
        total += weights.get(_ROLE_STAT.get(name, ""), 0.0) * float(value)
    return total


def armor_tier(row: dict | None, wearer: Wearer) -> int:
    """Material tier (1..4) for body armor slots, else 0 (cloaks, jewelry, weapons)."""
    if row is None:
        return 0
    return bag_pressure.armor_material_tier(
        _int(row.get("item_class")),
        _int(row.get("item_subclass")),
        _int(row.get("inventory_type")),
        wearer.class_id,
        wearer.level,
    )


def resistance_only(row: dict, book=None) -> bool:
    """True when `row` gives only resistance(s) (and base armor/shield block)
    so it belongs in a situational set rather than everyday wear."""
    if row is None:
        return False
    stats = stats_of(row, book)
    _spells, unread = _drive_spells(row, book)
    # A known trinket effect is read by the drive, and is still something
    # beyond a resistance: the piece is not a resistance-only one.
    unread = unread or _has_known_effect(row)
    _rolled, unresolved = _drive_property(row, book)
    if (
        not unresolved
        and "random_property_id" not in row
        and (_int(row.get("RandomProperty")) or _int(row.get("RandomSuffix")))
    ):
        unresolved = True
    return gearscore.is_resistance_only(
        row, stats, unread_spell=unread, unresolved_random=unresolved
    )


# Slots that carry no armor by design: neck, finger, trinket and held items.
# Armor on one is an accident of the piece, not a defence.
NO_ARMOR_SLOTS = frozenset({2, 11, 12, 23})


def armor_counts(row: dict, wearer: Wearer, stats: dict) -> bool:
    """Does the piece's armor value count toward its price for this wearer
    (wow-overseer#2132)? Not on a neck, finger, trinket or held item, which
    carry none by design. Not on a body piece of another material than the
    wearer's own when every stat it carries but stamina is dead for the role:
    a mail caster robe's high armor must not outbid a plate tank's piece. A
    piece with no stat at all still counts, so an armor-only piece fills an
    empty slot."""
    if _int(row.get("inventory_type")) in NO_ARMOR_SLOTS:
        return False
    tier = armor_tier(row, wearer)
    own = bag_pressure.preferred_armor_subclass(wearer.class_id, wearer.level)
    if tier <= 0 or tier == own:
        return True
    weights = statweights.stat_weights(wearer.role)
    # Stamina is every role's stat, so it does not make a piece fit.
    named = [k for k, v in stats.items() if k != "armor" and v]
    return not named or any(
        weights.get(_ROLE_STAT.get(k, ""), 0.0) > 0 for k in named if k != "stamina"
    )


# WHAT A PIECE IS WORTH IS KEPT (#3992). `choose` judges every worn piece
# again for each candidate, and `wanted_by` and the routing passes call it
# per candidate and per member, so the same piece was valued thousands of
# times a pass and gear scoring held the bridge's one core. The answer reads
# only the row, the wearer, the hand and the item book, so it is kept by all
# of the row's columns and values, the wearer, the hand and the book. The
# book is held in the kept answer, so its id cannot be reused while kept.
_VALUES = gearscore.BoundedMemo(gearscore.MEMO_LIMIT // 2)
_DRIVE_SCORES = gearscore.BoundedMemo(gearscore.MEMO_LIMIT // 2)


def _row_key(row: dict) -> tuple:
    return (tuple(row), tuple(row.values()))


def value(row: dict, wearer: Wearer, key: str = "", book=None) -> tuple:
    """(gear score, role score, armor tier) of one piece for this member, in hand `key`."""
    if row is None:
        return (0.0, 0.0, 0)
    memo_key = (_row_key(row), wearer, key, id(book))
    return _VALUES.get(memo_key, lambda: (book, _value(row, wearer, key, book)))[1]


def _value(row: dict, wearer: Wearer, key: str, book) -> tuple:
    if resistance_only(row, book):
        return (0.0, 0.0, 0)
    stats = stats_of(row, book)
    if "armor" in stats and not armor_counts(row, wearer, stats):
        stats = {k: v for k, v in stats.items() if k != "armor"}
    gs = gearscore.score(stats, wearer.spec, wearer.level, key) if wearer.spec else 0.0
    return (gs, role_score(stats, wearer.role), armor_tier(row, wearer))


def _add(a: tuple, b: tuple) -> tuple:
    return (a[0] + b[0], a[1] + b[1], 0)


def _tier(v: tuple) -> int:
    return int(v[2]) if len(v) > 2 else 0


def _bonused(score: float, tier: int) -> float:
    return score * (1.0 + TIER_BONUS * tier)


def beats(new: tuple, old: tuple) -> bool:
    """Does `new` beat `old` by MIN_GAIN, with armor tier breaking ties and
    narrowing gains inside a bounded score band."""
    idx = 0 if _spec_decides(new, old) else 1
    s_new, s_old = new[idx], old[idx]
    new_tier, old_tier = _tier(new), _tier(old)
    if new_tier > 0 and old_tier > 0 and new_tier != old_tier:
        b_new, b_old = _bonused(s_new, new_tier), _bonused(s_old, old_tier)
        if new_tier > old_tier:
            if s_old <= EPSILON and s_new <= EPSILON:
                return True
            return b_new - b_old > EPSILON
        return b_new - b_old > EPSILON and b_new > b_old * (1.0 + MIN_GAIN)
    return s_new - s_old > EPSILON and s_new > s_old * (1.0 + MIN_GAIN)


def _spec_decides(new: tuple, old: tuple) -> bool:
    return max(new[0], old[0]) >= SCORE_FLOOR


def _rank(v: tuple, row: dict | None) -> tuple:
    tier = _tier(v)
    return (
        round(_bonused(v[0], tier), 6),
        round(_bonused(v[1], tier), 6),
        tier,
        _int((row or {}).get("item_level")),
    )


# --- can it be put on now ----------------------------------------------------


def skill_needed(row: dict) -> int:
    """The proficiency line the core checks for this piece, 0 for none."""
    return recap.item_skill(
        {
            "class": _int(row.get("item_class")),
            "subclass": _int(row.get("item_subclass")),
            "inventory_type": _int(row.get("inventory_type")),
        }
    )


def _template_refusal(row: dict) -> str:
    """Is the piece gear this pass judges at all."""
    item_class = _int(row.get("item_class"))
    inv = _int(row.get("inventory_type"))
    if item_class not in (ITEM_CLASS_WEAPON, ITEM_CLASS_ARMOR):
        return "not gear"
    if inv not in SINGLE and inv not in PAIRS and inv not in HAND_TYPES:
        return "inventory type %d is not judged" % inv
    tools = (WEAPON_MISC, WEAPON_FISHING_POLE)
    if item_class == ITEM_CLASS_WEAPON and _int(row.get("item_subclass")) in tools:
        return "a tool, not a weapon"
    return ""


HUNTER = weaponskill.HUNTER
# Weapon inventory types worn in a hand. A hunter's ranged weapon (bow, gun,
# crossbow) is 15 or 26, and those are never refused here. The one rule lives
# in weaponskill.bot_wont_wear, which the trip planner and gear.py ask too.
MELEE_TYPES = weaponskill.MELEE_INVENTORY_TYPES


def _bot_refusal(row: dict, wearer: Wearer) -> str:
    """What mod-playerbots' own equip will not do, whatever the numbers say.

    Measured on the dev realm over two days: `e` put on 0 of 11 melee weapons
    asked of hunters, though each held the skill line and the piece was a
    clear upgrade; their bots keep the weapon they were made with. Asking
    three times and holding the piece back cost the guild the same hour each
    time, so the piece is not asked for at all.
    """
    if weaponskill.bot_wont_wear(
        wearer.class_id, _int(row.get("item_class")), _int(row.get("inventory_type"))
    ):
        return "a hunter's bot does not wear a melee weapon"
    return ""


def _mask_refuses(mask: int, bit_of: int) -> bool:
    return bit_of > 0 and mask not in (0, -1) and not mask & (1 << (bit_of - 1))


def _wearer_refusal(row: dict, wearer: Wearer) -> str:
    """Level, class and race: the template's own limits on who wears it."""
    if _int(row.get("required_level")) > wearer.level:
        return "requires level %d" % _int(row.get("required_level"))
    if _mask_refuses(_int(row.get("allowable_class"), -1), wearer.class_id):
        return "not for this class"
    if _mask_refuses(_int(row.get("allowable_race"), -1), wearer.race):
        return "not for this race"
    return ""


def _skill_refusal(row: dict, wearer: Wearer) -> str:
    """The proficiency the core checks, and the asks this pass cannot read."""
    need = skill_needed(row)
    if need and need not in wearer.skills:
        return "lacks the %s skill" % recap.SKILL_NAMES.get(need, str(need))
    if _int(row.get("required_skill")):
        # A profession's own gear (an engineer's goggles) asks a skill RANK,
        # which this pass does not read; the profession passes own it.
        return "asks a profession skill rank"
    if _int(row.get("required_spell")) or _int(row.get("required_reputation")):
        return "asks a spell or a reputation this pass cannot read"
    return ""


def _off_hand_role(wearer: Wearer) -> str:
    if wearer.role == statweights.MELEE and wearer.class_id == 2:
        return bag_pressure.ROLE_DAMAGE
    return bag_pressure.ROLE_TANK if wearer.shield_tank else bag_pressure.ROLE_UNKNOWN


def _hand_refusal(row: dict, wearer: Wearer, off_hand: bool) -> str:
    """Dual wield for an off-hand weapon, and gear.py's off-hand guards."""
    inv = _int(row.get("inventory_type"))
    if off_hand and inv in (ONE_HAND, OFF_HAND_WEAPON) and not wearer.dual_wields:
        return "cannot dual wield"
    if not off_hand and inv not in (SHIELD, OFF_HAND_WEAPON, HELD):
        return ""
    return bag_pressure.off_hand_refusal(
        row, wearer.class_id, wearer.level, _off_hand_role(wearer)
    )


def refusal(row: dict, wearer: Wearer, off_hand: bool = False) -> str:
    """Why this member cannot put the piece on now, or "" when it can."""
    return (
        _template_refusal(row)
        or _bot_refusal(row, wearer)
        or _wearer_refusal(row, wearer)
        or _skill_refusal(row, wearer)
        or _hand_refusal(row, wearer, off_hand)
    )


def waits_on_skill(row: dict, wearer: Wearer) -> bool:
    """Is a weapon skill its class can learn at a weapon master the only
    thing between member and piece (weaponskill's own tables)."""
    if _int(row.get("item_class")) != ITEM_CLASS_WEAPON:
        return False
    subclass = _int(row.get("item_subclass"), -1)
    if subclass not in weaponskill.WEAPON_SKILLS:
        return False
    if subclass not in weaponskill.CLASS_WEAPONS.get(wearer.class_id, set()):
        return False
    if not refusal(row, wearer).startswith("lacks the ") or not skill_needed(row):
        return False
    held = Wearer(**{**wearer.__dict__, "skills": wearer.skills | {skill_needed(row)}})
    return refusal(row, held) == ""


def _unique(row: dict) -> bool:
    return _int(row.get("max_count")) == 1 or bool(
        _int(row.get("item_flags")) & UNIQUE_EQUIPPABLE
    )


# --- the choice ----------------------------------------------------------------


def _piece(row) -> tuple:
    """(entry, item_instance guid) for a worn row, or () for an empty slot."""
    if not row:
        return ()
    return ((_int(row.get("entry")), _int(row.get("item_guid"))),)


def _equip(
    row: dict, wearer: Wearer, slot: str, worn_level: int, reason: str, replaced=()
):
    return bag_pressure.Equip(
        holder=wearer.name,
        guid=_int(row.get("item_guid")),
        entry=_int(row.get("entry")),
        name=str(row.get("name") or ""),
        slot=slot,
        item_level=_int(row.get("item_level")),
        worn_level=int(worn_level),
        reason=reason,
        replaced=tuple(replaced),
    )


def _said(new: tuple, old: tuple, wearer: Wearer) -> str:
    new_tier, old_tier = _tier(new), _tier(old)
    if new_tier > old_tier > 0:
        return "armor tier %d over %d for %s" % (
            new_tier,
            old_tier,
            wearer.spec or "unknown",
        )
    if _spec_decides(new, old):
        return "gear score %.1f over %.1f for %s" % (new[0], old[0], wearer.spec)
    return "%s role score %.1f over %.1f (the %s spec scores neither)" % (
        wearer.role,
        new[1],
        old[1],
        wearer.spec or "unknown",
    )


def _by_group(rows, column: str, groups: dict) -> dict:
    """group -> the rows whose `column` names it, each in `rows` order: one
    walk over the rows, not one per group (#3992)."""
    out: dict = {}
    for row in rows:
        group = groups.get(_int(row.get(column)))
        if group is not None:
            out.setdefault(group, []).append(row)
    return out


def _singles(wearer, worn, carried, book) -> list:
    out = []
    worn_in = _by_group(worn, "equipment_slot", WORN_GROUP)
    carried_in = _by_group(carried, "inventory_type", SINGLE)
    for group in sorted(set(SINGLE.values())):
        on = worn_in.get(group, [])
        old_row = on[0] if on else None
        best = None
        for row in carried_in.get(group, ()):
            if refusal(row, wearer):
                continue
            v = value(row, wearer, _KEY.get(_int(row.get("inventory_type")), ""), book)
            if best is None or _rank(v, row) > _rank(best[0], best[1]):
                best = (v, row)
        if best is None:
            continue
        key = _KEY.get(_int((old_row or {}).get("inventory_type")), "")
        old = value(old_row, wearer, key, book)
        if beats(best[0], old):
            out.append(
                _equip(
                    best[1],
                    wearer,
                    group,
                    _int((old_row or {}).get("item_level")),
                    _said(best[0], old, wearer),
                    replaced=_piece(old_row),
                )
            )
    return out


def _total(values) -> tuple:
    out = (0.0, 0.0)
    for v in values:
        out = _add(out, v)
    return out


def _pair_pool(group, wearer, on, carried, book) -> list:
    """(value, row, worn) for the pieces worn in `group` and those that could
    be, best first; empty when nothing carried could be."""
    pool = [
        (value(row, wearer, "", book), row, False)
        for row in carried
        if PAIRS.get(_int(row.get("inventory_type"))) == group
        and not refusal(row, wearer)
    ]
    if not pool:
        return []
    pool = [(value(r, wearer, "", book), r, True) for r in on] + pool
    pool.sort(key=lambda t: _rank(t[0], t[1]), reverse=True)
    return pool


def _best_two(pool) -> list:
    """The two best of `pool`. A unique piece is worn once, and `e Hitem:<entry>`
    cannot name a second copy of what is already worn."""
    chosen, entries = [], set()
    for v, row, is_worn in pool:
        entry = _int(row.get("entry"))
        if entry in entries and (_unique(row) or not is_worn):
            continue
        entries.add(entry)
        chosen.append((v, row, is_worn))
        if len(chosen) == 2:
            break
    return chosen


def _pairs(wearer, worn, carried, book) -> list:
    out = []
    for group in sorted(set(PAIRS.values())):
        on = [r for r in worn if WORN_GROUP.get(_int(r.get("equipment_slot"))) == group]
        pool = _pair_pool(group, wearer, on, carried, book)
        if not pool:
            continue
        chosen = _best_two(pool)
        old = _total(value(r, wearer, "", book) for r in on)
        new = _total(v for v, _row, _worn in chosen)
        if not beats(new, old):
            continue
        floor = min(_int(r.get("item_level")) for r in on) if len(on) == 2 else 0
        said = _said(new, old, wearer)
        chosen_guids = {_int(row.get("item_guid")) for _v, row, _worn in chosen}
        dropped = [
            _piece(r) for r in on if _int(r.get("item_guid")) not in chosen_guids
        ]
        for _v, row, is_worn in chosen:
            if is_worn:
                continue
            out.append(
                _equip(
                    row,
                    wearer,
                    group,
                    floor,
                    said,
                    replaced=dropped.pop(0) if dropped else (),
                )
            )
    return out


def _worn_in(worn, slot: int):
    return next((r for r in worn if _int(r.get("equipment_slot")) == slot), None)


def _inv(row) -> int:
    return _int((row or {}).get("inventory_type"))


def _main_value(row, wearer, book) -> tuple:
    key = "two_hand" if _inv(row) == TWO_HAND else "main_hand"
    return value(row, wearer, key, book)


def _off_value(row, wearer, book) -> tuple:
    key = "off_hand" if _int(row.get("item_class")) == ITEM_CLASS_WEAPON else ""
    return value(row, wearer, key, book)


def _set_value(m, o, wearer, book) -> tuple:
    """A main-hand piece and an off-hand piece, either of them None."""
    parts = []
    if m is not None:
        parts.append(_main_value(m, wearer, book))
    if o is not None:
        parts.append(_off_value(o, wearer, book))
    return _total(parts)


@dataclass
class _HandPool:
    """The pieces each hand could hold: the carried ones the member may put
    there now, and what it wears."""

    twos: list
    mains: list
    offs: list
    two_worn: bool
    # Whether a carried piece is among them.
    offered: bool


def _hand_pool(wearer, main, off, carried) -> _HandPool:
    two_worn = _inv(main) == TWO_HAND and main is not None
    twos = [r for r in carried if _inv(r) == TWO_HAND and not refusal(r, wearer)]
    mains = [
        r
        for r in carried
        if _inv(r) in (ONE_HAND, MAIN_HAND_ONLY) and not refusal(r, wearer)
    ]
    offs = [
        r
        for r in carried
        if _inv(r) in (SHIELD, OFF_HAND_WEAPON, HELD, ONE_HAND)
        and not refusal(r, wearer, off_hand=True)
    ]
    offered = bool(twos or mains or offs)
    if main is not None:
        (twos if two_worn else mains).append(main)
    if off is not None:
        offs.append(off)
    return _HandPool(
        twos=twos, mains=mains, offs=offs, two_worn=two_worn, offered=offered
    )


def _same_piece(m, o) -> bool:
    if m is None or o is None:
        return False
    return m is o or _int(m.get("item_guid")) == _int(o.get("item_guid"))


def _set_allowed(m, o, pool: _HandPool, need_shield: bool) -> bool:
    """May (m, o) be one set: not empty, not one piece in both hands, never an
    off-hand piece alone beside a worn two-hander (the core refuses it, and
    nothing here takes the two-hander off on its own), and a shield tank's
    off hand holds a shield."""
    if m is None and (o is None or pool.two_worn):
        return False
    if _same_piece(m, o):
        return False
    return not need_shield or _inv(o) == SHIELD


def _hand_sets(wearer, pool: _HandPool, book) -> list:
    """((main, off), value) for every set the member could hold."""
    need_shield = wearer.shield_tank and any(_inv(r) == SHIELD for r in pool.offs)
    sets = []
    if not need_shield:
        sets += [((row, None), _main_value(row, wearer, book)) for row in pool.twos]
    # Each hand's piece is valued once, not once per set it is in: the sets
    # are every main beside every off-hand piece (#3992).
    mains = [(m, _main_value(m, wearer, book)) for m in pool.mains] + [(None, None)]
    offs = [(o, _off_value(o, wearer, book)) for o in pool.offs] + [(None, None)]
    for m, m_value in mains:
        for o, o_value in offs:
            if _set_allowed(m, o, pool, need_shield):
                parts = [v for v in (m_value, o_value) if v is not None]
                sets.append(((m, o), _total(parts)))
    return sets


def _set_rank(entry) -> tuple:
    (m, o), v = entry
    level = _int((m or {}).get("item_level")) + _int((o or {}).get("item_level"))
    return (round(v[0], 6), round(v[1], 6), level)


def _hands(wearer, worn, carried, book) -> list:
    main = _worn_in(worn, MAIN_HAND_SLOT)
    off = _worn_in(worn, OFF_HAND_SLOT)
    pool = _hand_pool(wearer, main, off, [r for r in carried if _inv(r) in HAND_TYPES])
    if not pool.offered:
        return []
    old = _set_value(main, off, wearer, book)
    sets = _hand_sets(wearer, pool, book)
    if not sets:
        return []
    (m, o), new = max(sets, key=_set_rank)
    if not beats(new, old):
        return []
    said = _said(new, old, wearer)
    out = []
    if m is not None and m is not main and m is not off:
        slot = "two_hand" if _inv(m) == TWO_HAND else "main_hand"
        replaced = _piece(main)
        if _inv(m) == TWO_HAND:
            replaced += _piece(off)
        out.append(
            _equip(
                m,
                wearer,
                slot,
                _int((main or {}).get("item_level")),
                said,
                replaced=replaced,
            )
        )
    if o is not None and o is not main and o is not off:
        out.append(
            _equip(
                o,
                wearer,
                "off_hand",
                _int((off or {}).get("item_level")),
                said,
                replaced=_piece(off),
            )
        )
    return out


def choose(wearer: Wearer, worn, carried, book=None) -> tuple:
    """The carried pieces this member should put on now, best per slot.

    `worn` rows carry `equipment_slot` (bag 0, slot 0..18); `carried` rows are
    the member's own bags. Both carry the item_template columns
    `gearscore.stats_from_row` reads and the usability columns `refusal`
    reads. Weapon rows come first within a member (the main hand before the
    off hand), so the core is asked in an order it can carry out.

    Only a carried piece is ever picked, so a slot no usable carried piece
    fits is left before anything worn there is valued. `wanted_by` asks this
    for one piece and every guild member, and used to value each member's
    whole outfit for it.
    """
    worn = list(worn or ())
    carried = [r for r in carried or () if _int(r.get("inventory_type"))]
    out = _hands(wearer, worn, carried, book)
    out += _singles(wearer, worn, carried, book)
    out += _pairs(wearer, worn, carried, book)
    return tuple(out)


def bot_wears(row: dict, wearer: Wearer, worn, book=None) -> bool:
    """Would the member's own bot put `row` on over what it wears now?

    The bot has the last word at the dressing: a piece it does not settle on
    stays in the bags, whatever `choose` says (#3731)."""
    return drive_verdict(row, wearer, worn, book)[0] == DRIVE_WEAR


def choose_settled(
    wearer: Wearer, worn, carried, book=None, said: dict | None = None
) -> tuple:
    """`choose` among the pieces the member's bot would really put on.

    A pick the bot declines makes way for the next best piece of its slot, so
    it never stands in front of one the bot would wear. `said` keeps the bot's
    word by item guid, for one member and what it wears in one pass."""
    said = {} if said is None else said
    rows = {
        guid: r
        for r in carried or ()
        if said.get(guid := _int(r.get("item_guid"))) is not False
    }
    while True:
        picks = choose(wearer, worn, list(rows.values()), book)
        for guid in {_int(p.guid) for p in picks} - set(said):
            said[guid] = bot_wears(rows[guid], wearer, worn, book)
        declined = [p.guid for p in picks if not said[_int(p.guid)]]
        if not declined:
            return picks
        for guid in declined:
            del rows[_int(guid)]


def _fire(row, book=None) -> int:
    return armory.fire_resistance(row, book)


def _fire_rank(row, book=None) -> tuple:
    return (
        _fire(row, book),
        _is_worn(row),
        _int(row.get("item_level")),
        -int(row["item_guid"]),
    )


def _unique_conflict(left, right) -> bool:
    return (
        left is not None
        and right is not None
        and left["entry"] == right["entry"]
        and (_unique(left) or _unique(right))
    )


def _fire_slots(wearer, worn, unworn, book=None) -> list:
    slots = _by_group(worn, "equipment_slot", WORN_GROUP)
    for row in unworn:
        group = (SINGLE | PAIRS).get(_inv(row))
        if group and _fire(row, book) > 0 and not refusal(row, wearer):
            slots.setdefault(group, []).append(row)
    paired = set(PAIRS.values())
    out = []
    for group, rows in sorted(slots.items()):
        best, *rest = sorted(rows, key=lambda r: _fire_rank(r, book), reverse=True)
        second = None
        if group in paired:
            second = next((r for r in rest if not _unique_conflict(best, r)), None)
        chosen = [r for r in (best, second) if r is not None]
        kept = {_int(r.get("equipment_slot")) for r in chosen if _is_worn(r)}
        free = [s for s, g in WORN_GROUP.items() if g == group and s not in kept]
        for row in chosen:
            slot = _int(row["equipment_slot"]) if _is_worn(row) else free.pop(0)
            if _fire(row, book) > 0:
                out.append((slot, row))
    return out


def _fire_hand_rank(hands, book=None) -> tuple:
    rows = [row for row in hands if row is not None]
    worn = sum(_is_worn(row) for row in rows)
    return (
        sum(_fire(r, book) for r in rows),
        worn,
        worn - len(rows),  # Avoid an extra equip for no fire gain.
        tuple(_fire_rank(r, book) for r in rows),
    )


def _fire_hands(wearer, worn, unworn, book=None) -> tuple:
    main = _worn_in(worn, MAIN_HAND_SLOT)
    off = _worn_in(worn, OFF_HAND_SLOT)
    pool = _hand_pool(wearer, main, off, unworn)
    need_shield = wearer.shield_tank and any(_inv(r) == SHIELD for r in pool.offs)
    pairs = [
        (m, o)
        for m in [*pool.mains, None]
        for o in [*pool.offs, None]
        if _set_allowed(m, o, pool, need_shield) and not _unique_conflict(m, o)
    ]
    if not need_shield:
        pairs.extend((row, None) for row in pool.twos)
    best = max(pairs, key=lambda h: _fire_hand_rank(h, book), default=(None, None))
    if sum(_fire(r, book) for r in best) <= _fire(main, book) + _fire(off, book):
        best = (main, off)
    return tuple(
        (slot, row)
        for slot, row in zip((MAIN_HAND_SLOT, OFF_HAND_SLOT), best, strict=True)
        if row is not None and (_fire(row, book) > 0 or not _is_worn(row))
    )


def mc_fire_loadout(seat: str, wearer: Wearer, owned, book=None) -> tuple:
    """Unworn pieces to put on for a fire-targeted Molten Core seat.

    Pass one character's scored gear rows, one per instance, including worn,
    bags and personal bank. `equipment_slot` is set only for worn rows.
    Maximize template fire resistance, keeping worn pieces on ties. Hands
    come first, main before off; a non-fire main hand can enable a fire offhand.
    Uses the everyday scorer's equip restrictions but not its stat weights.
    The caller owns bank visits, timed equip orders and run-end restoration.
    """
    return tuple(
        row
        for _slot, row in mc_fire_set(seat, wearer, owned, book=book)
        if not _is_worn(row)
    )


def mc_fire_set(seat: str, wearer: Wearer, owned, book=None) -> tuple:
    """The whole set of `mc_fire_loadout`, as (equipment slot, row) pairs.

    Worn pieces the plan keeps for their fire resistance are in it, so an order
    that holds the set holds them too.
    """
    if seat not in fireplan.FIRE_TARGET:
        return ()
    worn, unworn = [], []
    for row in owned:
        (worn if _is_worn(row) else unworn).append(row)
    hands = _fire_hands(
        wearer, worn, [r for r in unworn if _inv(r) in HAND_TYPES], book=book
    )
    return hands + tuple(_fire_slots(wearer, worn, unworn, book=book))


def waiting_on_skill(wearer: Wearer, worn, carried, book=None) -> tuple:
    """Carried weapons that would be worn but for a proficiency not yet
    learned: (row, skill line) for each, best first. What the weapon-skill pass
    could take to a weapon master."""
    skilled = []
    for row in carried or ():
        if _int(row.get("item_class")) != ITEM_CLASS_WEAPON or not waits_on_skill(
            row, wearer
        ):
            continue
        skilled.append(row)
    if not skilled:
        return ()
    taught = Wearer(
        **{
            **wearer.__dict__,
            "skills": wearer.skills | {skill_needed(r) for r in skilled},
        }
    )
    picks = {e.guid for e in choose(taught, worn, list(carried or ()), book)}
    return tuple(
        (row, skill_needed(row))
        for row in skilled
        if _int(row.get("item_guid")) in picks
    )


# --- the pass ------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    """What one equip pass asks for.

    `equips` are the rows to write, members in name order and each member's
    weapon rows first. `waiting` is (member, item name, skill line) for each
    carried weapon held back only by a weapon skill. `scored` names the
    members judged here; the rest kept the item-level judge's picks.
    """

    equips: tuple = ()
    waiting: tuple = ()
    scored: frozenset = frozenset()


def _is_worn(row: dict) -> bool:
    slot = row.get("equipment_slot")
    return slot is not None and 0 <= _int(slot, -1) < 19


def _wearers(wearer_rows, names, tanks) -> dict:
    """name -> Wearer for each named member whose class has gear lists."""
    wanted = {str(n) for n in names or ()}
    out = {}
    for row in wearer_rows or ():
        if str(row.get("name") or "") not in wanted:
            continue
        wearer = wearer_from_row(row, tanks)
        if wearer is not None and wearer.spec:
            out[wearer.name] = wearer
    return out


def _split_gear(gear_rows, wearers, keep_names) -> tuple:
    """(worn, carried), each holder -> rows. A carried piece the owner marked
    never-dispose stays out of `carried`."""
    worn: dict = {}
    carried: dict = {}
    for row in gear_rows or ():
        holder = str(row.get("holder") or "")
        if holder not in wearers:
            continue
        if _is_worn(row):
            worn.setdefault(holder, []).append(row)
        elif not bag_pressure.owner_keeps(str(row.get("name") or ""), keep_names):
            carried.setdefault(holder, []).append(row)
    return worn, carried


class Kept:
    """What `wanted_by` found out over ONE read of the members and what they
    wear. Its owner makes a new one with each read, so a change of gear is
    seen as soon as the read shows it, and never answers over another read."""

    def __init__(self):
        self.members: tuple | None = None
        self.answers = gearscore.BoundedMemo(gearscore.MEMO_LIMIT)


def _members(wearer_rows, worn_rows) -> tuple:
    """({name: Wearer}, {name: worn rows}) of one read."""
    wearers = _wearers(
        wearer_rows, [str(r.get("name") or "") for r in wearer_rows or ()], ()
    )
    worn: dict = {}
    for gear_row in worn_rows or ():
        if _is_worn(gear_row):
            worn.setdefault(str(gear_row.get("holder") or ""), []).append(gear_row)
    return wearers, worn


def wanted_by(
    row: dict,
    wearer_rows,
    worn_rows,
    book=None,
    kept: Kept | None = None,
    settled: bool = False,
) -> tuple:
    """The members whose own judge (`choose`) would put `row` on over what
    they wear now, in name order (#2389).

    `wearer_rows` are member rows for `wearer_from_row`; `worn_rows` are the
    members' gear rows (`holder`, `equipment_slot`), of which only the worn
    ones count. `row` is judged as the only piece each member carries, so the
    answer is "an upgrade over what is worn", not "the best piece anywhere".
    With `settled` a member other than the piece's holder is left out when its
    own bot has settled not to put the piece on (#3731): it would only lie in
    that member's bags. An undecided bot still counts here, where a no may sell
    the piece. The holder's bot is the caller's question.

    `kept` belongs to exactly these member and worn rows and this book: the
    same piece asked again over the same read is answered from it.
    """
    if kept is None:
        return _wanted_by(row, _members(wearer_rows, worn_rows), book, settled)
    if kept.members is None:
        kept.members = _members(wearer_rows, worn_rows)
    return kept.answers.get(
        (_row_key(row), settled), lambda: _wanted_by(row, kept.members, book, settled)
    )


def _wanted_by(row: dict, members: tuple, book, settled: bool) -> tuple:
    wearers, worn = members
    guid = _int(row.get("item_guid"))
    out = []
    for name in sorted(wearers):
        picks = choose(wearers[name], worn.get(name, ()), [row], book)
        if not any(e.guid == guid for e in picks):
            continue
        if settled and name != str(row.get("holder") or ""):
            said, _why = drive_verdict(row, wearers[name], worn.get(name, ()), book)
            if said in (DRIVE_KEEP, DRIVE_REFUSED):
                continue
        out.append(name)
    return tuple(out)


def plan(
    legacy, wearer_rows, gear_rows, names, keep_names=(), tanks=(), book=None
) -> Plan:
    """The scored picks for every member this can judge, the item-level
    judge's `legacy` picks for the rest.

    `wearer_rows` are member rows for `wearer_from_row`; `gear_rows` are worn
    (`equipment_slot` 0..18) and carried rows for `choose`, each naming its
    `holder`. A member is judged here when its row names a class with gear
    lists (`gearupgrades.choose_spec`); a carried piece the owner marked
    never-dispose (`bag_pressure.owner_keeps`) is left in the bags.
    """
    wearers = _wearers(wearer_rows, names, tanks)
    worn, carried = _split_gear(gear_rows, wearers, keep_names)
    out = [e for e in legacy or () if e.holder not in wearers]
    waiting = []
    for name in sorted(wearers):
        on, bags = worn.get(name, ()), carried.get(name, ())
        out.extend(choose(wearers[name], on, bags, book))
        waiting += [
            (name, str(row.get("name") or ""), skill)
            for row, skill in waiting_on_skill(wearers[name], on, bags, book)
        ]
    # Members in name order; the sort is stable, so each member keeps the
    # order `choose` gave its rows (weapons first, main hand before off hand).
    out.sort(key=lambda e: e.holder)
    return Plan(equips=tuple(out), waiting=tuple(waiting), scored=frozenset(wearers))


# --- the module's gear drive, mirrored (#2381) --------------------------------
#
# TWO JUDGES DISAGREED AND NOTHING RECONCILED THEM. Read on the dev realm on
# 2026-11-13: Grug, a Protection warrior, carries Emperor's Seal of the Whale
# (item level 61, +20 Stamina, +11 Spirit) and wears Archaedic Stone of
# Strength (item level 47, 50 armour, +13 Strength) and Naglering. The item
# plan's gear verdict (itemplan_data.upgrade_verdicts, item level alone) said
# wear the Seal, so it was carried for ever (KEEP_CARRY, R4); the bridge leaves
# a roster member's equips to mod-overseer's gear drive (SweepGear), and the
# drive keeps the Stone. For a roster member the drive is the one that acts,
# so its rule is the authority, and this is that rule:
#
#   score    GearScore: armour times the role's armour weight (a shield's at
#            the caster rate unless a tank holds it), every stat times the
#            role's weight, weapon DPS times the role's DPS weight, plus half a
#            point per item level; never below zero. The weights are
#            statweights.py, which mirrors the module's tables.
#   stats    the template's stat rows, the equip spells it can read as stats
#            (GearReadItemSpells), and the random property's rolled stats
#            (GearRandomPropertyOf), which reads the property slots only.
#   floor    a spell that is not a readable on-equip stat (a proc, a "Use:", a
#            damage shield like Naglering's thorns), or a random property that
#            cannot be read, leaves the score a FLOOR rather than exact.
#   effect   a known trinket effect (GearKnownEffect, DRIVE_KNOWN_EFFECTS
#            below) is read whatever its trigger: the standing stat it
#            averages out to, at the role's own weight, for the roles it fits
#            and nothing for any other.
#   slot     the slot the core would fill: a ring or trinket against the worse
#            of the two worn, a two-hander against both hands, an off-hand
#            piece not while a two-hander is held.
#   compare  GearCompare: better only when the candidate clears the worn score
#            by 1% plus half a point. A worn floor is credited with half
#            again for what is unread, and a candidate that clears that and
#            the margin is better, else undecided; a candidate floor that
#            clears is better, one that does not is undecided.
#
# Here Archaedic Stone scores 93 exactly, Naglering 123.5 as a floor, and the
# Seal 70.5, so the drive keeps the Stone, and so does this.
DRIVE_LEVEL_TIEBREAK = 0.5
DRIVE_MARGIN_FRACTION = 0.01
DRIVE_MARGIN_FLOOR = 0.5
# What the module credits a worn piece whose score is only a floor, for the
# part of it left unread (FLOOR_INCUMBENT_HEADROOM, mod-overseer#221).
DRIVE_FLOOR_HEADROOM = 0.5
DRIVE_WEAR, DRIVE_KEEP, DRIVE_UNDECIDED, DRIVE_REFUSED = (
    "wear",
    "keep",
    "undecided",
    "refused",
)
ITEM_CLASS_ARMOR_SHIELD = 6
EQUIP_SLOT_FINGER, EQUIP_SLOT_TRINKET, RANGED_SLOT = 10, 12, 17
# InventoryType -> the bag 0 equipment slot the core fills first, for the
# slots a single piece occupies (character_inventory numbering).
_DRIVE_SLOT = {
    1: 0,
    2: 1,
    3: 2,
    5: 4,
    20: 4,
    6: 5,
    7: 6,
    8: 7,
    9: 8,
    10: 9,
    16: 14,
    15: RANGED_SLOT,
    25: RANGED_SLOT,
    26: RANGED_SLOT,
    28: RANGED_SLOT,
    11: EQUIP_SLOT_FINGER,
    12: EQUIP_SLOT_TRINKET,
    13: MAIN_HAND_SLOT,
    21: MAIN_HAND_SLOT,
    17: MAIN_HAND_SLOT,
    14: OFF_HAND_SLOT,
    22: OFF_HAND_SLOT,
    23: OFF_HAND_SLOT,
}


# THE KNOWN TRINKET EFFECTS (#2358), the module's GEAR_KNOWN_EFFECTS row for
# row: spell id -> (the roles it fits, the item_template stat type it averages
# out to, how much). A trinket's worth is mostly a proc or a "Use:" a stat sum
# cannot price, so such a piece scored its item level and whatever flat stat
# it carried, a floor that never cleared a flat trinket with more countable
# stats. The price is the standing stat the effect averages out to, weighed
# by the role's own weight, and only for the roles the row names: a hunter
# prices attack power as a rogue does and never lands the melee hit a melee
# proc needs.
#
#   15600  "Chance on melee hit to gain 1 extra attack." 2% of swings struck
#          twice is about 2 damage per second on a level 60 swing, 28 attack
#          power at 14 a point. Tank and melee.
#   25891  "Use: Increases your melee and ranged attack power by 280. Effect
#          lasts for 20 sec.", on a 2 min cooldown: 280 * 20 / 120 = 46. Tank,
#          melee and ranged.
#
# A hand table keyed by spell id because that is the one fact both scorers
# hold exactly: the module has no duration, cooldown or proc chance and this
# file has only the spell's text. A change to the module's rows is a change
# to these; a spell with no row keeps the floor it always had.
ATTACK_POWER_STAT = 38
_SWINGS = (statweights.TANK, statweights.MELEE)
DRIVE_KNOWN_EFFECTS = {
    15600: (frozenset(_SWINGS), ATTACK_POWER_STAT, 28),
    25891: (frozenset(_SWINGS + (statweights.RANGED,)), ATTACK_POWER_STAT, 46),
}


def _has_known_effect(row: dict) -> bool:
    return any(
        _int(row.get(f"spellid_{n}")) in DRIVE_KNOWN_EFFECTS for n in range(1, 6)
    )


def _drive_spells(row: dict, book=None, role: str = "") -> tuple:
    """({stat type: amount} the piece's spells give `role`, any spell left
    unread). An equip spell that reads as a stat is that stat for every role;
    a known trinket effect (DRIVE_KNOWN_EFFECTS) is read whatever its trigger
    and gives its stat to the roles it fits only."""
    texts = getattr(book, "spells", None)
    stats: dict = {}
    unread = False
    for n in range(1, 6):
        spell = _int(row.get(f"spellid_{n}"))
        if spell <= 0:
            continue
        known = DRIVE_KNOWN_EFFECTS.get(spell)
        if known is not None:
            roles, kind, amount = known
            if role in roles:
                stats[kind] = stats.get(kind, 0) + amount
            continue
        if _int(row.get(f"spelltrigger_{n}")) != preraid.SPELL_ON_EQUIP:
            unread = True
            continue
        read = preraid.spell_stats(spell, texts)
        kinds = [(_SPELL_STAT_TYPE.get(name), amount) for name, amount in read.items()]
        if not read or any(kind is None for kind, _amount in kinds):
            unread = True
            continue
        for kind, amount in kinds:
            stats[kind] = stats.get(kind, 0) + amount
    return stats, unread


def _drive_property(row: dict, book=None) -> tuple:
    """({stat type: amount} the random property rolled, unresolved)."""
    if not _int(row.get("random_property_id")):
        return {}, False
    if book is None:
        return {}, True
    try:
        _suffix, pct = armory._random_property(row, book)
        ids = armory.parse_enchantments(row.get("enchantments"))
        stats: dict = {}
        for slot in armory.PROPERTY_ENCHANT_SLOTS:
            enchant = ids[slot]
            if not enchant:
                continue
            if enchant not in book.enchants:
                return stats, True
            _lines, added = armory._enchant_lines(enchant, row, book, pct.get(enchant))
            for kind, amount in added.items():
                stats[kind] = stats.get(kind, 0) + amount
        return stats, False
    except (KeyError, TypeError, ValueError, IndexError):
        return {}, True


def drive_score(row: dict, role: str, book=None) -> tuple:
    """(score, floor): what the module's GearScore gives this piece for this
    role, and whether that number is only a floor. An unknown role scores
    (0.0, True): no opinion the comparison may act on. Kept like `value`."""
    if row is None:
        return 0.0, False
    memo_key = (_row_key(row), role, id(book))
    return _DRIVE_SCORES.get(memo_key, lambda: (book, _drive_score(row, role, book)))[1]


def _drive_score(row: dict, role: str, book) -> tuple:
    if resistance_only(row, book):
        return 0.0, False
    weights = statweights.stat_weights(role)
    if not weights:
        return 0.0, True
    spells, unread = _drive_spells(row, book, role)
    rolled, unresolved = _drive_property(row, book)
    stats: dict = {}
    for n in range(1, 11):
        name = gearscore.STAT_TYPES.get(_int(row.get(f"stat_type{n}")))
        value = _int(row.get(f"stat_value{n}"))
        if name and value:
            stats[name] = stats.get(name, 0) + value
    stats = gearscore.add_stats(gearscore.add_stats(stats, spells), rolled)
    shield = (
        _int(row.get("item_class")) == ITEM_CLASS_ARMOR
        and _int(row.get("item_subclass")) == ITEM_CLASS_ARMOR_SHIELD
    )
    armor_weight = (
        statweights.stat_weights(statweights.CASTER)["armor"]
        if shield and role != statweights.TANK
        else weights.get("armor", 0.0)
    )
    score = armor_weight * _int(row.get("armor"))
    for name, value in stats.items():
        score += weights.get(_ROLE_STAT.get(name, ""), 0.0) * float(value)
    score += weights.get("weapon_dps", 0.0) * gearscore.stats_from_row(row).get(
        "weapon_dps", 0.0
    )
    score += DRIVE_LEVEL_TIEBREAK * _int(row.get("item_level"))
    return max(score, 0.0), unread or unresolved


def _drive_refusal(row: dict, wearer: Wearer, off_hand: bool) -> str:
    """GearUsable's gates: what the piece is, level, class and race, the
    proficiency, and the off-hand guards. mod-playerbots' own refusals
    (`_bot_refusal`) are not the drive's."""
    return (
        _template_refusal(row)
        or _wearer_refusal(row, wearer)
        or _skill_refusal(row, wearer)
        or _hand_refusal(row, wearer, off_hand)
    )


def _drive_compare(new: tuple, old: tuple) -> str:
    if old[1]:
        # A worn floor is credited with half again for what is unread; a
        # candidate that clears that plus the margin is worn, else undecided.
        credited = old[0] * (1.0 + DRIVE_FLOOR_HEADROOM)
        beats = new[0] > credited * (1.0 + DRIVE_MARGIN_FRACTION) + DRIVE_MARGIN_FLOOR
        return DRIVE_WEAR if beats else DRIVE_UNDECIDED
    clears = new[0] > old[0] * (1.0 + DRIVE_MARGIN_FRACTION) + DRIVE_MARGIN_FLOOR
    if not new[1]:
        return DRIVE_WEAR if clears else DRIVE_KEEP
    return DRIVE_WEAR if clears else DRIVE_UNDECIDED


def _drive_slot_refusal(row: dict, by_slot: dict, off_hand: bool) -> str:
    """The refusals that turn on what is already worn: an off-hand under a
    two-hander, and a unique-equipped piece worn already."""
    main = by_slot.get(MAIN_HAND_SLOT)
    if off_hand and main is not None and _inv(main) == TWO_HAND:
        return "a two-hander is held in both hands"
    if _unique(row) and any(
        _int(r.get("entry")) == _int(row.get("entry")) for r in by_slot.values()
    ):
        return "unique-equipped and already worn"
    # A TRINKET IS WORN ONCE (mod-overseer, wow-overseer#2358): two copies of
    # one effect share a cooldown, so a second copy is refused. A pair of the
    # same ring is two real rings and stays allowed.
    if _int(row.get("inventory_type")) == 12 and any(
        _int(r.get("entry")) == _int(row.get("entry"))
        for slot, r in by_slot.items()
        if slot in (EQUIP_SLOT_TRINKET, EQUIP_SLOT_TRINKET + 1)
    ):
        return "a trinket is worn once and this one is worn already"
    return ""


def _drive_incumbent(inv: int, slot: int, by_slot: dict, scored) -> tuple:
    """The score the piece must beat: the slot's wearer, plus the off-hand for
    a two-hander, or the worse of the pair for a ring or trinket."""
    old = scored(by_slot.get(slot))
    if inv == TWO_HAND:
        off = scored(by_slot.get(OFF_HAND_SLOT))
        return (old[0] + off[0], old[1] or off[1])
    if slot in (EQUIP_SLOT_FINGER, EQUIP_SLOT_TRINKET):
        other = scored(by_slot.get(slot + 1))
        if other[0] < old[0]:
            return other
    return old


def _drive_why(row: dict, new: tuple, old: tuple) -> str:
    return "%s %.1f%s against %.1f%s" % (
        row.get("name") or "it",
        new[0],
        " (a floor)" if new[1] else "",
        old[0],
        " (a floor)" if old[1] else "",
    )


def drive_slot(inventory_type) -> int | None:
    """The bag 0 equipment slot a piece of this InventoryType goes in first,
    or None for a piece no equipment slot takes."""
    return _DRIVE_SLOT.get(_int(inventory_type))


def drive_verdict(row: dict, wearer: Wearer, worn, book=None) -> tuple:
    """(verdict, why) for one carried piece by the module's gear drive rule:
    DRIVE_WEAR, DRIVE_KEEP, DRIVE_UNDECIDED (the numbers cannot settle it) or
    DRIVE_REFUSED (the drive will not put it on). `worn` are the member's rows
    with `equipment_slot`."""
    by_slot = {_int(r.get("equipment_slot"), -1): r for r in worn or ()}
    inv = _int(row.get("inventory_type"))
    slot = _DRIVE_SLOT.get(inv)
    off_hand = slot == OFF_HAND_SLOT
    refused = _drive_refusal(row, wearer, off_hand)
    if refused or slot is None:
        return DRIVE_REFUSED, refused or "no slot it can go in"
    if resistance_only(row, book):
        return DRIVE_REFUSED, "resistance-only piece for a situational set"
    refused = _drive_slot_refusal(row, by_slot, off_hand)
    if refused:
        return DRIVE_REFUSED, refused

    def scored(r):
        return drive_score(r, wearer.role, book) if r is not None else (0.0, False)

    old = _drive_incumbent(inv, slot, by_slot, scored)
    new = drive_score(row, wearer.role, book)
    return _drive_compare(new, old), _drive_why(row, new, old)


def holder_drive_verdict(row: dict, wearer_rows, gear_rows, book=None) -> str:
    """The gear drive's verdict for `row` with its own holder, '' when the
    holder cannot be judged.

    `gear_rows` are the holder's rows; only the worn ones count beside `row`.
    DRIVE_KEEP and DRIVE_WEAR are settled comparisons; an undecided score and
    a refused piece settle nothing."""
    holder, guid = str(row.get("holder") or ""), _int(row.get("item_guid"))
    rows = [r for r in gear_rows or () if _is_worn(r)] + [row]
    found = drive_verdicts(wearer_rows, rows, [holder], book, by_guid=True)
    return found.get(holder, {}).get(guid, "")


def drive_verdicts(wearer_rows, gear_rows, names, book=None, *, by_guid=False) -> dict:
    """{member: {entry or item guid: verdict}} for each carried piece.

    The default entry keys serve item plans. Equip passes use instance keys:
    two copies of one entry can have different enchants and random properties.
    A member missing here was not judged (no class row, or no role).
    """
    wearers = {
        name: w
        for name, w in _wearers(wearer_rows, names, ()).items()
        if w.role != statweights.UNKNOWN
    }
    worn: dict = {}
    carried: dict = {}
    for row in gear_rows or ():
        holder = str(row.get("holder") or "")
        if holder not in wearers:
            continue
        (worn if _is_worn(row) else carried).setdefault(holder, []).append(row)
    out: dict = {}
    for name, wearer in wearers.items():
        verdicts: dict = {}
        for row in carried.get(name, ()):
            entry = _int(row.get("item_guid" if by_guid else "entry"))
            if not entry:
                continue
            verdict, _why = drive_verdict(row, wearer, worn.get(name, ()), book)
            if by_guid or verdicts.get(entry) != DRIVE_WEAR:
                verdicts[entry] = verdict
        out[name] = verdicts
    return out


def _member_plan_verdicts(wearer: Wearer, on, bags, book) -> dict:
    """{item_guid: verdict} for one judged member, matching `_scored_equips`
    plus `waiting_on_skill`."""
    chosen_guids = {e.guid for e in choose(wearer, on, bags, book)}
    waiting_guids = {
        _int(row.get("item_guid"))
        for row, _skill in waiting_on_skill(wearer, on, bags, book)
    }
    verdicts: dict = {}
    for row in bags:
        guid = _int(row.get("item_guid"))
        if not guid:
            continue
        if guid in waiting_guids:
            verdicts[guid] = DRIVE_WEAR
            continue
        verdict, _why = drive_verdict(row, wearer, on, book)
        if guid in chosen_guids and verdict == DRIVE_WEAR:
            verdicts[guid] = DRIVE_WEAR
        elif verdict == DRIVE_WEAR:
            verdicts[guid] = DRIVE_KEEP
        else:
            verdicts[guid] = verdict
    return verdicts


def plan_verdicts(
    wearer_rows,
    gear_rows,
    names,
    *,
    keep_names=(),
    tanks=(),
    book=None,
) -> dict:
    """{member: {item_guid: verdict}} matching the equip pass (`_scored_equips`)
    for every member equipscore can judge (#3731).

    Returns {} when `wearer_rows` or `gear_rows` is empty, and omits any member
    whose class/role cannot be judged or whose scored gear rows were not read,
    so the item plan falls back to item level only for unjudgeable members.
    A carried piece gets DRIVE_WEAR only when `_scored_equips` would order it
    (chosen as best per slot AND DRIVE_WEAR) or when `waiting_on_skill` holds
    it for a weapon master.
    """
    if not wearer_rows or not gear_rows:
        return {}
    wearers = {
        name: w
        for name, w in _wearers(wearer_rows, names, tanks).items()
        if w.role != statweights.UNKNOWN
    }
    if not wearers:
        return {}
    worn, carried = _split_gear(gear_rows, wearers, keep_names)
    out: dict = {}
    for name, wearer in wearers.items():
        on = worn.get(name, ())
        bags = carried.get(name, ())
        if not on and not bags:
            continue
        out[name] = _member_plan_verdicts(wearer, on, bags, book)
    return out
