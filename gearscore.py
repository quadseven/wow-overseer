"""Per-spec gear scoring and best-in-slot standing (#539).

Decision #532: "better gear" follows the sixtyupgrades approach. Per-spec stat
weights score every item at every level; at 60 a member aims first for its
pre-raid best-in-slot list, then the raid list. The lists are a curated
snapshot in `data/bis/` (research #537); nothing here reads the network.

THE LIST IS A SHOPPING LIST, NEVER THE SCORE. A guide ranks items by their
classic stats, and this server carries the 3.3.5 versions: percent stats are
ratings, +healing is spell power, one-school damage is all-school. So every
score comes from OUR item stats, and an item that is weaker here ranks lower
even when a list names it.

STATS IN. `score` takes a flat dict of normalized stat names (see
`stats_from_row` for an `item_template` row): primary stats, `*_rating`
stats, `spell_power`, `armor`, resistances and `weapon_dps`. Equip-spell stats
(a helm whose crit is an equip spell) are the caller's to fold in before
scoring; this module never sees spells.

WEIGHTS. The numbers are wowsims/classic's default EP weights (MIT, see
`data/bis/NOTICE.txt`). Percent weights (hit, crit, haste, dodge, parry,
block) apply per 1%, so a rating is converted with the level-60 table in
`data/bis/ratings-l60.json` first. Defense and expertise apply per skill
point (rating over the per-point rating). Not scored, on purpose:
  - caps (a 9% melee hit cap needs the whole set, not one item);
  - school powers (the server folds them into all-school spell power);
  - melee haste (the weight's unit is not stated by the source);
  - resilience, armor penetration, and anything no weight names.
Healer specs carry classic +healing weights, and this server's spell power
heals about 1.88 times as well per point (the patch 3.0 rescale), so a healer
weighs spell power at 1.88 times the weight.

LEVELS. Ratings convert at level 60 from the server's own tables. Below 60 the
documented 3.x curve scales the rating needed per percent by (level - 8) / 52
(floor of 2 / 52 under level 10), so the same rating is worth more percent to
a low level. Above 60 the level-60 values hold.

ENCHANTS AND RANDOM SUFFIXES (#561). A worn item's instance adds stats the
template does not have: its permanent enchant, gems, and the stats of "of the
Tiger". `armory.instance_stats` resolves them from the committed client
tables in `items.json`; `add_stats` folds them into the template stats before
`score`. Only a WORN item has an instance, so a list entry is scored bare.
Equip procs and the temporary enchant (poisons, oils) are not folded in.

DEATH KNIGHTS (#760). Classic has no death knight, so wowsims has no list for
one and the realm's death knights could never be scored. `DERIVED_SPECS`
builds three specs from the plate lists instead: Blood borrows the
protection warrior's weights and armor lists, Frost and Unholy the fury
warrior's. Every tree wields the retribution paladin's two-handers and has no
shield, one-hander or ranged list (a death knight carries a sigil there).
Ratings convert at the warrior's rates. Each says it is an approximation in
`approximation`; change the table to borrow other lists.

PURE MODULE: dicts in, numbers and dicts out. Callers read item_template.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass

from world_data import DATA_ROOT

DATA_DIR = DATA_ROOT / "data" / "bis"

PREFER_PHASES = ("preraid", "mc")  # aim order: pre-raid list first, then raid
PHASE_LABEL = {"preraid": "preraid", "mc": "raid"}

# One spell power point heals this many classic +healing points (patch 3.0).
HEALING_SPELL_POWER_SCALE = 1.88

# The ratings table's own names for each rating stat this module reads.
_RATING_KIND = {
    "defense_rating": "defense",
    "dodge_rating": "dodge",
    "parry_rating": "parry",
    "block_rating": "block",
    "hit_rating": "hit_melee",
    "hit_melee_rating": "hit_melee",
    "hit_ranged_rating": "hit_ranged",
    "hit_spell_rating": "hit_spell",
    "crit_rating": "crit_melee",
    "crit_melee_rating": "crit_melee",
    "crit_ranged_rating": "crit_ranged",
    "crit_spell_rating": "crit_spell",
    "haste_rating": "haste_spell",
    "expertise_rating": "expertise",
}

# item_template.stat_type -> normalized stat name.
STAT_TYPES = {
    1: "health",
    0: "mana",
    3: "agility",
    4: "strength",
    5: "intellect",
    6: "spirit",
    7: "stamina",
    12: "defense_rating",
    13: "dodge_rating",
    14: "parry_rating",
    15: "block_rating",
    16: "hit_melee_rating",
    17: "hit_ranged_rating",
    18: "hit_spell_rating",
    19: "crit_melee_rating",
    20: "crit_ranged_rating",
    21: "crit_spell_rating",
    28: "haste_rating",
    29: "haste_rating",
    30: "haste_rating",
    31: "hit_rating",
    32: "crit_rating",
    35: "resilience_rating",
    36: "haste_rating",
    37: "expertise_rating",
    38: "attack_power",
    39: "ranged_attack_power",
    40: "feral_attack_power",
    41: "spell_power",
    42: "spell_power",
    43: "mp5",
    45: "spell_power",
    48: "block_value",
}

# item_template resistance columns -> normalized stat name.
_RESISTANCES = {
    "fire_res": "fire_resistance",
    "frost_res": "frost_resistance",
    "nature_res": "nature_resistance",
    "shadow_res": "shadow_resistance",
    "arcane_res": "arcane_resistance",
}

# stat name -> the weight it takes per point, for stats that need no conversion.
_FLAT_WEIGHT = {
    "strength": "Strength",
    "agility": "Agility",
    "stamina": "Stamina",
    "intellect": "Intellect",
    "spirit": "Spirit",
    "health": "Health",
    "mana": "Mana",
    "mp5": "MP5",
    "attack_power": "AttackPower",
    "ranged_attack_power": "RangedAttackPower",
    "feral_attack_power": "FeralAttackPower",
    "armor": "Armor",
    "block_value": "BlockValue",
    "fire_resistance": "FireResistance",
    "frost_resistance": "FrostResistance",
    "nature_resistance": "NatureResistance",
    "shadow_resistance": "ShadowResistance",
    "arcane_resistance": "ArcaneResistance",
}

_DPS_WEIGHT = {
    "main_hand": "MainHandDps",
    "two_hand": "MainHandDps",
    "off_hand": "OffHandDps",
    "ranged": "RangedDps",
}


# --- data readers ----------------------------------------------------------


def _read(name: str) -> dict:
    with open(DATA_DIR / name, encoding="utf-8") as fh:
        return json.load(fh)


@functools.lru_cache(maxsize=None)
def load_ratings() -> dict:
    """The level-60 combat rating table (`ratings-l60.json`)."""
    return _read("ratings-l60.json")["ratings"]


# Spec id -> (class, base spec its weights and armor lists come from). The
# two-hand lists come from _DERIVED_WEAPONS; _DERIVED_DROPPED slots have none.
DERIVED_SPECS = {
    "deathknight-blood": ("death knight", "warrior-protection"),
    "deathknight-frost": ("death knight", "warrior-fury"),
    "deathknight-unholy": ("death knight", "warrior-fury"),
}
_DERIVED_WEAPONS = "paladin-retribution"
_DERIVED_DROPPED = ("main_hand", "off_hand", "ranged", "two_hand")


def class_prefix(class_name: str) -> str:
    """The spec id prefix of a class: "warrior-", "deathknight-"."""
    return str(class_name or "").lower().replace(" ", "") + "-"


def _derived(spec: str) -> dict:
    cls, base_id = DERIVED_SPECS[spec]
    base = load_spec(base_id)
    weapons = load_spec(_DERIVED_WEAPONS)["lists"]
    lists = {}
    for phase, lst in base["lists"].items():
        slots = {
            k: list(v) for k, v in lst["slots"].items() if k not in _DERIVED_DROPPED
        }
        two = weapons.get(phase, {}).get("slots", {}).get("two_hand")
        if two:
            slots["two_hand"] = list(two)
        lists[phase] = {**lst, "slots": slots}
    tree = spec.split("-", 1)[1]
    return {
        **base,
        "spec": spec,
        "class": cls,
        "rating_class": base["class"],
        "spec_name": tree,
        "lists": lists,
        "approximation": (
            "Classic has no death knight list, so this is an approximation: "
            f"{base_id} weights and armor, {_DERIVED_WEAPONS} two-handers, "
            "no shield or ranged slot."
        ),
    }


@functools.lru_cache(maxsize=None)
def load_spec(spec: str) -> dict:
    """One spec's weights and lists, e.g. `load_spec("mage-dps")`.

    Raises KeyError for a spec with no data file, so a typo is loud.
    """
    if spec in DERIVED_SPECS:
        return _derived(spec)
    path = DATA_DIR / f"{spec}.json"
    if not path.is_file() or spec in ("items", "situational", "ratings-l60"):
        raise KeyError(f"no gear data for spec {spec!r}")
    return _read(f"{spec}.json")


def spec_ids() -> list:
    """Every spec that has a data file, sorted.

    The directory is read once: the files ship in the image and do not change
    while it runs, and a glob on every call took a fifth of the bridge's core
    on the dev realm (#3992)."""
    return list(_spec_ids())


@functools.lru_cache(maxsize=1)
def _spec_ids() -> tuple:
    skip = {"items", "situational", "ratings-l60", "weights-wowsims"}
    files = {p.stem for p in DATA_DIR.glob("*.json") if p.stem not in skip}
    return tuple(sorted(files | set(DERIVED_SPECS)))


@functools.lru_cache(maxsize=None)
def load_situational() -> dict:
    """Fire resistance, PvP honor and battleground sets (`situational.json`)."""
    return _read("situational.json")


@functools.lru_cache(maxsize=None)
def load_item_book() -> dict:
    """item id (a string) -> name, fire resistance, required level, slot and
    sources (`items.json`)."""
    return _read("items.json").get("items", {})


def slot_list(spec: str, phase: str, slot: str) -> list:
    """The listed item ids for a slot, best first. Empty when the guide has none."""
    lists = load_spec(spec)["lists"]
    return list(lists.get(phase, {}).get("slots", {}).get(slot, []))


# --- rating conversion -----------------------------------------------------


def level_scale(level: int) -> float:
    """How much of a level-60 rating a percent costs at this level (1.0 at 60)."""
    lv = int(level)
    if lv >= 60:
        return 1.0
    return max(lv - 8, 2) / 52.0


def rating_per_pct(kind: str, class_name: str, level: int = 60) -> float:
    """Rating points that make 1% (or 1 skill point for defense and expertise)."""
    entry = load_ratings()[kind]["rating_per_pct_by_class"]
    return entry[class_name] * level_scale(level)


def rating_to_pct(stat: str, rating: float, class_name: str, level: int = 60) -> float:
    """What `rating` of a rating stat is worth, in percent (skill points for
    defense and expertise)."""
    return rating / rating_per_pct(_RATING_KIND[stat], class_name, level)


# --- memo ------------------------------------------------------------------
#
# THE SAME PIECE WAS SCORED OVER AND OVER (#3992). On the dev realm on
# 2026-12-10 the bridge's one core went to gear scoring (stats_from_row 34%,
# parse_enchantments 23%, spec_ids 19%, score 12% of the samples) while the
# campaign queue pass ran past 25 minutes. The planners judge each member's
# worn pieces again for every candidate they weigh, on every pass, and each
# answer is a pure function of the piece's columns. So the answers are kept,
# keyed by exactly the inputs they read.


class BoundedMemo:
    """Answers kept by key, all forgotten at once when `limit` is reached.

    A key that cannot be hashed (a column holding a list) is computed and not
    kept. Each read and write is one dict operation, safe across the bridge's
    worker threads.
    """

    _MISS = object()

    def __init__(self, limit: int):
        self.limit = limit
        self._store: dict = {}

    def get(self, key, compute):
        try:
            hit = self._store.get(key, self._MISS)
        except TypeError:
            return compute()
        if hit is self._MISS:
            hit = compute()
            if len(self._store) >= self.limit:
                self._store.clear()
            self._store[key] = hit
        return hit

    def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)


MEMO_LIMIT = 16384


# --- item stats ------------------------------------------------------------


def stats_from_row(row: dict) -> dict:
    """Normalized stats from an item_template row (stat_type1..10 and friends).

    Reads `stat_typeN`/`stat_valueN`, `armor`, `block`, the five resistance
    columns and `dmg_min1`/`dmg_max1`/`delay` (as `weapon_dps`). Stats that
    come from equip spells are not in the row; add them to the result.
    """
    key = tuple(map(row.get, _ROW_STAT_COLUMNS))
    return dict(_ROW_STATS.get(key, lambda: _stats_from_row(row)))


def _stats_from_row(row: dict) -> dict:
    out: dict = {}

    def add(name, value):
        if value:
            out[name] = out.get(name, 0) + value

    for n in range(1, 11):
        name = STAT_TYPES.get(_int(row.get(f"stat_type{n}")))
        if name:
            add(name, _int(row.get(f"stat_value{n}")))
    add("armor", _int(row.get("armor")))
    add("block_value", _int(row.get("block")))
    for col, name in _RESISTANCES.items():
        add(name, _int(row.get(col)))
    delay = _int(row.get("delay"))
    if delay > 0:
        mid = (_flt(row.get("dmg_min1")) + _flt(row.get("dmg_max1"))) / 2.0
        if mid > 0:
            out["weapon_dps"] = mid / (delay / 1000.0)
    return out


# Every column `_stats_from_row` reads: its memo key.
_ROW_STAT_COLUMNS = (
    *(f"stat_type{n}" for n in range(1, 11)),
    *(f"stat_value{n}" for n in range(1, 11)),
    "armor",
    "block",
    *_RESISTANCES,
    "delay",
    "dmg_min1",
    "dmg_max1",
)
_ROW_STATS = BoundedMemo(MEMO_LIMIT)


def add_stats(base: dict, extra: dict) -> dict:
    """`base` plus `extra` ({item_template stat type: amount}, as
    `armory.instance_stats` returns), as a new dict of normalized stats.
    A stat type this module has no name for is dropped, never scored as 0."""
    out = dict(base)
    for kind, amount in extra.items():
        name = STAT_TYPES.get(_int(kind))
        if name and amount:
            out[name] = out.get(name, 0) + amount
    return out


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _flt(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


# --- scoring ---------------------------------------------------------------


def score(item_stats: dict, spec: str, level: int = 60, slot: str = "") -> float:
    """What an item is worth to a spec at a level, from its stats alone.

    `slot` picks the weapon DPS weight (main hand and two hand, off hand,
    ranged); it matters only for an item with `weapon_dps`.
    """
    try:
        key = (tuple(sorted(item_stats.items())), spec, level, slot)
    except TypeError:
        return _score(item_stats, spec, level, slot)
    return _SCORES.get(key, lambda: _score(item_stats, spec, level, slot))


_SCORES = BoundedMemo(MEMO_LIMIT)


def _score(item_stats: dict, spec: str, level: int, slot: str) -> float:
    data = load_spec(spec)
    w = data["weights"]["values"]
    cls = data.get("rating_class") or data["class"]
    total = 0.0

    for stat, weight_name in _FLAT_WEIGHT.items():
        value = item_stats.get(stat)
        if value:
            total += value * float(w.get(weight_name) or 0.0)

    sp = item_stats.get("spell_power")
    if sp:
        weight = float(w.get("SpellPower") or w.get("SpellDamage") or 0.0)
        if data.get("role") == "healer":
            weight *= HEALING_SPELL_POWER_SCALE
        total += sp * weight

    dps = item_stats.get("weapon_dps")
    if dps:
        total += dps * float(w.get(_DPS_WEIGHT.get(slot, "MainHandDps")) or 0.0)

    for stat, kind in _RATING_KIND.items():
        rating = item_stats.get(stat)
        if rating:
            total += _rating_value(stat, kind, rating, w, cls, level)
    return total


# Generic hit and crit ratings serve melee and spell together: each side is
# converted at its own rating-per-percent and weighed at its own weight.
_BOTH_SIDES = {
    "hit_rating": (("hit_melee", "MeleeHit"), ("hit_spell", "SpellHit")),
    "crit_rating": (("crit_melee", "MeleeCrit"), ("crit_spell", "SpellCrit")),
}

_RATING_WEIGHT = {
    "defense_rating": "Defense",
    "dodge_rating": "Dodge",
    "parry_rating": "Parry",
    "block_rating": "Block",
    "hit_melee_rating": "MeleeHit",
    "hit_ranged_rating": "MeleeHit",
    "hit_spell_rating": "SpellHit",
    "crit_melee_rating": "MeleeCrit",
    "crit_ranged_rating": "MeleeCrit",
    "crit_spell_rating": "SpellCrit",
    "haste_rating": "SpellHaste",
    "expertise_rating": "Expertise",
}


def _rating_value(
    stat: str, kind: str, rating: float, w: dict, cls: str, level: int
) -> float:
    sides = _BOTH_SIDES.get(stat)
    if sides:
        return sum(
            rating / rating_per_pct(k, cls, level) * float(w.get(name) or 0.0)
            for k, name in sides
        )
    weight = float(w.get(_RATING_WEIGHT.get(stat, "")) or 0.0)
    return rating / rating_per_pct(kind, cls, level) * weight


# --- best-in-slot standing -------------------------------------------------


@dataclass(frozen=True)
class Standing:
    """Where one item sits against a spec's lists for a slot.

    `phase` is "preraid" or "raid" for the first list that names the item, or
    "" when neither does. `rank` is 1 for the best-scoring entry of that list
    (the list the item is in; for an unlisted item, the pre-raid list), counted
    by OUR score, not the guide's order. `size` counts the list entries that
    have known stats. `pct_of_best` is score over the list's best score.
    """

    item_id: int
    phase: str
    rank: int
    size: int
    score: float
    best_id: int
    best_score: float
    pct_of_best: float


def _phase_scores(spec, phase, slot, stats_by_id, level):
    """[(item_id, score)] for the slot's list, best score first; ties keep the
    guide's order. An entry with no known stats is skipped, never scored as 0."""
    rows = []
    for item_id in slot_list(spec, phase, slot):
        stats = stats_by_id.get(item_id)
        if stats is not None:
            rows.append((item_id, score(stats, spec, level, slot)))
    return sorted(rows, key=lambda r: -r[1])


def standing(
    spec: str, slot: str, item_id: int, stats_by_id: dict, level: int = 60
) -> Standing:
    """Where `item_id` ranks among the spec's pre-raid, then raid, entries.

    `stats_by_id` maps item id to stats for the item and every list entry (the
    caller reads them from item_template). An item named by the pre-raid list
    ranks there; else one named by the raid list ranks there; an unlisted item
    ranks against the pre-raid list by score, so "does this beat my target"
    has an answer for any item.
    """
    own = stats_by_id.get(item_id)
    own_score = score(own, spec, level, slot) if own is not None else 0.0
    for phase in PREFER_PHASES:
        if item_id in slot_list(spec, phase, slot):
            break
    else:
        phase = ""
    rank_phase = phase or PREFER_PHASES[0]
    rows = _phase_scores(spec, rank_phase, slot, stats_by_id, level)
    rows = [r for r in rows if r[0] != item_id]
    rank = 1 + sum(1 for _, s in rows if s > own_score)
    best_id, best_score = (item_id, own_score)
    if rows and rows[0][1] > own_score:
        best_id, best_score = rows[0]
    pct = (own_score / best_score) if best_score > 0 else 0.0
    return Standing(
        item_id=item_id,
        phase=PHASE_LABEL.get(phase, ""),
        rank=rank,
        size=len(rows) + 1,
        score=own_score,
        best_id=best_id,
        best_score=best_score,
        pct_of_best=pct,
    )


def is_upgrade(
    spec: str,
    candidate: dict,
    worn: dict | None,
    level: int = 60,
    slot: str = "",
    min_gain: float = 0.0,
) -> bool:
    """True when the candidate scores more than what is worn (or an empty slot)."""
    new = score(candidate, spec, level, slot)
    old = score(worn, spec, level, slot) if worn else 0.0
    return new > old + min_gain


RESISTANCE_STATS = frozenset(_RESISTANCES.values()) | {"holy_resistance"}


def _has_unread_or_random(
    row: dict,
    stats: dict | None,
    *,
    unread_spell: bool,
    unresolved_random: bool,
) -> bool:
    """True when `row` carries an unread spell or unresolved random property."""
    if unread_spell or unresolved_random:
        return True
    if "spellid_1" not in row and _int(row.get("has_effect")):
        return True
    if stats is not None:
        return False
    if any(_int(row.get(f"spellid_{n}")) > 0 for n in range(1, 6)):
        return True
    return bool(
        _int(row.get("random_property_id"))
        or _int(row.get("RandomProperty"))
        or _int(row.get("RandomSuffix"))
    )


def _resolved_resistance_stats(row: dict, stats: dict | None) -> tuple[bool, dict]:
    """Return `(precomputed_only, stats_dict)` for `is_resistance_only`."""
    if stats is not None:
        return False, stats
    stat_cols = (
        "armor",
        "block",
        "fire_res",
        "frost_res",
        "nature_res",
        "shadow_res",
        "arcane_res",
        "holy_res",
        "stat_type1",
    )
    if "resistance_only" in row and not any(k in row for k in stat_cols):
        return True, {}
    return False, stats_from_row(row)


def _allowed_nonstat_key(key: str, val: float, base_block: int) -> bool:
    """True for base armor, resistances, or unmodified shield block value."""
    if key == "armor" or key in RESISTANCE_STATS:
        return True
    return (
        key == "block_value" and base_block > 0 and abs(float(val) - base_block) < 1e-9
    )


def _has_other_item_bonus(row: dict, resolved: dict) -> bool:
    """True when `row` or `resolved` grants weapon damage or non-res stats."""
    if _flt(row.get("dmg_max1")) > 0 or _flt(resolved.get("weapon_dps")) > 0:
        return True
    if any(
        _int(row.get(f"stat_type{n}")) > 0 and _int(row.get(f"stat_value{n}")) != 0
        for n in range(1, 11)
    ):
        return True
    base_block = _int(row.get("block"))
    return any(
        _flt(val) != 0.0 and not _allowed_nonstat_key(key, val, base_block)
        for key, val in resolved.items()
    )


def is_resistance_only(
    row: dict,
    stats: dict | None = None,
    *,
    unread_spell: bool = False,
    unresolved_random: bool = False,
) -> bool:
    """True when `row` grants only resistance(s) (plus base armor or shield
    block) with no primary/combat stats, weapon damage, spells, or random
    properties."""
    if not row or _has_unread_or_random(
        row, stats, unread_spell=unread_spell, unresolved_random=unresolved_random
    ):
        return False
    precomputed, resolved = _resolved_resistance_stats(row, stats)
    if precomputed:
        return bool(_int(row["resistance_only"]))
    has_res = (
        any(_flt(resolved.get(k)) > 0 for k in RESISTANCE_STATS)
        or _int(row.get("holy_res")) > 0
    )
    return has_res and not _has_other_item_bonus(row, resolved)


def _ahead_in_guide(spec, phase, slot, worn_id, rows):
    """The first row of `rows` that scores 0.0 and that the guide puts ahead
    of the worn piece in this phase's list, or None.

    Ahead means earlier in the list when the list names the worn piece, and
    anywhere in it when no list from this phase on names it. A piece only a
    later list names (a raid piece) has nothing ahead of it here, and a piece
    an earlier list puts behind the worn one is never ahead of it later."""
    at = PREFER_PHASES.index(phase)
    listed = slot_list(spec, phase, slot)
    if worn_id in listed:
        ahead = set(listed[: listed.index(worn_id)])
    else:
        later = PREFER_PHASES[at + 1 :]
        if any(worn_id in slot_list(spec, p, slot) for p in later):
            return None
        ahead = set(listed)
    for earlier in PREFER_PHASES[:at]:
        before = slot_list(spec, earlier, slot)
        if worn_id in before:
            ahead.difference_update(before[before.index(worn_id) + 1 :])
    for row in rows:
        if row[1] == 0.0 and row[0] in ahead:
            return row
    return None


def next_target(
    spec: str,
    slot: str,
    worn: dict | None,
    stats_by_id: dict,
    level: int = 60,
    worn_id: int | None = None,
) -> tuple | None:
    """The list item to aim for: `(phase, item_id, score)`, or None.

    Pre-raid list first, the raid list once nothing pre-raid beats what is
    worn. Within a list the highest score wins, by OUR stats. Entries with
    unknown stats are skipped.

    An empty slot (`worn` is None) is beaten by any known list piece, a piece
    that scores 0.0 included (#2208): a trinket's worth is often a proc or a
    "Use:" effect, which no stat carries, so such a piece scores 0.0 and
    `0 > 0` left an empty trinket slot with no target at all. The tie is the
    guide's own order (`_phase_scores`).

    A worn piece that scores 0.0 is the same blind spot from the other side
    (#2208): the score reads nothing in it and nothing in the listed pieces
    that also score 0.0, so it cannot rank them. When the caller says which
    piece is worn (`worn_id`), the guide's order breaks that tie and no
    other: the target is the first 0.0 piece the guide puts ahead of the worn
    one (`_ahead_in_guide`). A piece that scores above zero is still taken or
    refused on its score alone, so the list stays a shopping list. Without
    `worn_id` a worn piece that scores nothing has no target, as before.
    """
    empty = worn is None
    old = score(worn, spec, level, slot) if worn else 0.0
    blind = worn_id is not None and not empty and old == 0.0
    for phase in PREFER_PHASES:
        rows = _phase_scores(spec, phase, slot, stats_by_id, level)
        if rows and (empty or rows[0][1] > old):
            return (PHASE_LABEL[phase], rows[0][0], rows[0][1])
        ahead = _ahead_in_guide(spec, phase, slot, worn_id, rows) if blind else None
        if ahead is not None:
            return (PHASE_LABEL[phase], ahead[0], ahead[1])
    return None
