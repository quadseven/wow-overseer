"""Stand-still alchemy brewing for family alchemists (wow-overseer#2410 Slice 1).

WHY IT EXISTS. Family alchemists (Ugga in Cave, Uzza in Bonkers) spend almost
all of their time in dungeons, raids, questing, or town runs and rarely switch
the whole 5-character family to `job='craft'`. Every recipe on the 1-300
Alchemy ladder (`craft.RECIPES[171]`) needs no spell focus (no Alchemy Lab,
anvil, forge, or fire), and `mod-overseer` already runs `kind='cast'` wherever
a character stands still. Brewing a single potion takes seconds and needs
neither a job of its own nor a table.

FIVE INVARIANTS:
  1. Never starts while the character casts, trades, walks, waits at a counter,
     is called for a raid, is in combat, dead, offline, or inside a run.
  2. Never fills the bags with a new stack: only brews a potion whose partial
     stack the character already holds, or when creating a new stack leaves at
     least MIN_FREE_SLOTS (8) free bag slots.
  3. At most one open `alchbrew` cast row per character at a time, with a real
     cooldown after a cast (COOLDOWN_SECONDS) and a longer cooldown after any
     refusal (REFUSAL_COOLDOWN_SECONDS).
  4. Never spends raid herbs (Dreamfoil, Icecap, Golden Sansam, Mountain
     Silversage, Black Lotus) on skill brewing.
  5. Stops at the character's rank cap (e.g. 150/150 or 225/225) and at 300 so
     the learn errand (`learnaim` / `_ranks_due` + `profloop` TRAIN) walks the
     alchemist to the trainer for the next rank.

PURE MODULE: no MySQL, no clock, no Discord. The bridge reads facts, calls
`decide`, and writes one `kind='cast'` row per eligible alchemist.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import craft
import craft_rhythm
import guildjobs
import raidsupply

ALCHEMY = craft.SKILL_IDS["alchemy"]
SOURCE = "alchbrew"

CYCLE_SECONDS = 30.0
COOLDOWN_SECONDS = 15.0
REFUSAL_COOLDOWN_SECONDS = 300.0
OPEN_TTL_SECONDS = 120.0
MIN_FREE_SLOTS = 8
MAX_SKILL = 300
STILL_YARDS = 1.0

# Continental open-world maps where a character is not inside an instance.
CONTINENT_MAPS = frozenset({0, 1})

# Raid herbs never spent on skill brewing (Condition 4).
RAID_HERBS = frozenset(
    {
        raidsupply.DREAMFOIL,
        raidsupply.ICECAP,
        raidsupply.GOLDEN_SANSAM,
        raidsupply.MOUNTAIN_SILVERSAGE,
        raidsupply.BLACK_LOTUS,
    }
)

# Output item entry for every Alchemy ladder recipe in craft.RECIPES[171], plus
# Peacebloom-free trainer-taught fallbacks used when Peacebloom is absent.
RECIPE_OUTPUTS = {
    2330: 118,  # Minor Healing Potion
    2331: 2455,  # Minor Mana Potion (Peacebloom-free fallback, 30-84)
    2337: 858,  # Lesser Healing Potion
    3171: 3383,  # Elixir of Wisdom (Peacebloom-free fallback, 90-109)
    3447: 929,  # Healing Potion
    3173: 3385,  # Lesser Mana Potion
    7181: 1710,  # Greater Healing Potion
    3450: 3825,  # Elixir of Fortitude
    11449: 8949,  # Elixir of Agility
    11450: 8951,  # Elixir of Greater Defense
    11457: 3928,  # Superior Healing Potion
    11460: 9154,  # Elixir of Detect Undead
    11467: 9187,  # Elixir of Greater Agility
    17553: 13443,  # Superior Mana Potion
    17556: 13446,  # Major Healing Potion
}


@dataclass(frozen=True)
class FallbackRecipe:
    """Trainer-taught Peacebloom-free recipe used when the primary rung lacks herbs."""

    spell_id: int
    name: str
    min_skill: int
    max_skill: int
    reagents: tuple  # ((item_entry, count), ...)


# Verified against craftbook.json: neither uses Peacebloom or any raid herb.
PEACEBLOOM_FREE_FALLBACKS = (
    FallbackRecipe(
        3171,
        "Elixir of Wisdom",
        min_skill=90,
        max_skill=109,
        reagents=(
            (785, 1),
            (2450, 2),
            (3371, 1),
        ),  # Mageroyal, 2x Briarthorn, Empty Vial
    ),
    FallbackRecipe(
        2331,
        "Minor Mana Potion",
        min_skill=30,
        max_skill=84,
        reagents=((785, 1), (765, 1), (3371, 1)),  # Mageroyal, Silverleaf, Empty Vial
    ),
)

# Jobs where stand-still brewing must stand down (Condition 1).
# `"dungeon:"` is allowed on an open continent map (between runs); inside any
# dungeon instance `map_id not in CONTINENT_MAPS` already blocks brewing.
BUSY_JOBS = frozenset(
    {"town run", "train", "craft", "bank", "mail", "auction", "vendor"}
)
RUN_JOB_PREFIXES = ("raid:",)

# Recipes granted automatically with the Alchemy skill (not always stored as
# rows in `character_spell`).
AUTO_KNOWN_SPELLS = frozenset({2330})


@dataclass(frozen=True)
class Candidate:
    """Read-only facts for one family alchemist on a single cycle."""

    name: str
    family: str
    online: bool
    alive: bool
    in_combat: bool
    moving: bool
    casting: bool
    trading: bool
    at_counter: bool
    called_for_raid: bool
    map_id: int | None
    job: str
    travel_npc: str
    skill_value: int
    skill_max: int
    known_spells: frozenset
    bags: dict
    partial_stacks: frozenset
    free_slots: int | None
    open_alchbrew: bool
    last_applied_age: float | None
    last_refused_age: float | None


@dataclass(frozen=True)
class Decision:
    """Result of judging one Candidate: spell_id > 0 means brew once."""

    name: str
    spell_id: int = 0
    recipe_name: str = ""
    output_entry: int = 0
    skip_reason: str = ""


class StillnessTracker:
    """Tracks (map_id, x, y) across cycles so only confirmed-still characters
    brew. First sight of a character fails closed as moving."""

    def __init__(self, threshold_yards: float = STILL_YARDS) -> None:
        self._last: dict = {}
        self._threshold = float(threshold_yards)

    def is_moving(self, name: str, map_id, x, y) -> bool:
        if map_id is None or x is None or y is None:
            return True
        pos = (int(map_id), float(x), float(y))
        prev = self._last.get(name)
        self._last[name] = pos
        if prev is None or prev[0] != pos[0]:
            return True
        dist = math.hypot(pos[1] - prev[1], pos[2] - prev[2])
        return dist > self._threshold


def _busy_reason(c: Candidate) -> str:
    if not c.online:
        return "offline"
    if not c.alive:
        return "dead"
    if c.in_combat:
        return "in combat"
    if c.moving:
        return "moving"
    if c.casting:
        return "already casting"
    if c.trading:
        return "trading"
    if c.at_counter:
        return "waiting at a counter"
    if c.called_for_raid:
        return "called for a raid"
    if str(c.travel_npc or "").strip():
        return "walking to %s" % c.travel_npc
    job = str(c.job or "").strip().lower()
    if job in BUSY_JOBS or any(job.startswith(p) for p in RUN_JOB_PREFIXES):
        return "on job %r" % job
    if c.map_id not in CONTINENT_MAPS:
        return "in instance map %r" % (c.map_id,)
    return ""


def _cooldown_reason(c: Candidate) -> str:
    if c.open_alchbrew:
        return "alchbrew cast row already open"
    if (
        c.last_refused_age is not None
        and float(c.last_refused_age) < REFUSAL_COOLDOWN_SECONDS
    ):
        return "cooling after refusal (%.0fs < %.0fs)" % (
            float(c.last_refused_age),
            REFUSAL_COOLDOWN_SECONDS,
        )
    if c.last_applied_age is not None and float(c.last_applied_age) < COOLDOWN_SECONDS:
        return "cooling after cast (%.0fs < %.0fs)" % (
            float(c.last_applied_age),
            COOLDOWN_SECONDS,
        )
    return ""


def _recipe_by_spell(spell_id: int):
    for recipe in craft.RECIPES.get(ALCHEMY, ()):
        if recipe.spell_id == spell_id:
            return recipe
    return None


def _reagents_for(spell_id: int) -> tuple:
    gathered = [
        (int(r.entry), int(r.per_cast)) for r in craft_rhythm.GATHERED.get(spell_id, ())
    ]
    bought = [(int(e), int(n)) for e, n in guildjobs.bought_reagents(spell_id)]
    return tuple(gathered + bought)


def _uses_raid_herb(spell_id: int) -> bool:
    for r in craft_rhythm.GATHERED.get(spell_id, ()):
        if int(r.entry) in RAID_HERBS:
            return True
    return False


def _has_reagents(bags: dict, reagents: tuple) -> bool:
    if not reagents:
        return False
    return all(int(bags.get(entry, 0)) >= need for entry, need in reagents)


def _bag_room_ok(c: Candidate, output_entry: int) -> bool:
    if output_entry in c.partial_stacks:
        return True
    if c.free_slots is None:
        return False
    return int(c.free_slots) >= MIN_FREE_SLOTS + 1


def _pick_fallback(c: Candidate):
    """Pick a known Peacebloom-free trainer recipe if the primary rung is short."""
    for fb in PEACEBLOOM_FREE_FALLBACKS:
        if not (fb.min_skill <= c.skill_value <= fb.max_skill):
            continue
        if fb.spell_id not in c.known_spells:
            continue
        if any(entry in RAID_HERBS for entry, _n in fb.reagents):
            continue
        if _has_reagents(c.bags, fb.reagents):
            return fb
    return None


def _pick_recipe(c: Candidate) -> tuple:
    """Return (recipe, skip_reason) for this alchemist's current rung."""
    recipe = craft.recipe_for(ALCHEMY, c.skill_value)
    if recipe is None:
        return None, "no alchemy ladder recipe for skill %d" % c.skill_value

    # If this rung eats an earlier potion (e.g. Lesser Healing Potion 2337 eats
    # Minor Healing Potion 118 from 2330) and bags are short of that intermediate
    # potion, brew the feeder spell first.
    fed = craft_rhythm.BOLT_FED.get(recipe.spell_id)
    if fed is not None:
        weave_spell, bolt = fed
        if int(c.bags.get(int(bolt.entry), 0)) < int(bolt.per_cast):
            weave = _recipe_by_spell(int(weave_spell))
            if weave is None:
                return None, "missing feeder recipe %d" % weave_spell
            recipe = weave

    if _uses_raid_herb(recipe.spell_id):
        return None, "recipe %s uses a raid herb" % recipe.name
    if (
        recipe.spell_id not in c.known_spells
        and recipe.spell_id not in AUTO_KNOWN_SPELLS
    ):
        fb = _pick_fallback(c)
        if fb is not None:
            return fb, ""
        return None, "recipe %s (%d) not known" % (recipe.name, recipe.spell_id)

    reagents = _reagents_for(recipe.spell_id)
    if fed is not None and recipe.spell_id != fed[0]:
        reagents = reagents + ((int(fed[1].entry), int(fed[1].per_cast)),)
    if not _has_reagents(c.bags, reagents):
        fb = _pick_fallback(c)
        if fb is not None:
            return fb, ""
        return None, "missing reagents for %s" % recipe.name
    return recipe, ""


def decide(c: Candidate) -> Decision:
    """Judge whether family alchemist `c` should cast one potion right now."""
    busy = _busy_reason(c)
    if busy:
        return Decision(c.name, skip_reason=busy)

    if c.skill_value <= 0 or c.skill_max <= 0:
        return Decision(c.name, skip_reason="alchemy not held")
    if c.skill_value >= MAX_SKILL:
        return Decision(c.name, skip_reason="alchemy at %d" % c.skill_value)
    if c.skill_value >= c.skill_max:
        return Decision(
            c.name,
            skip_reason="at rank cap %d/%d (waiting for trainer)"
            % (c.skill_value, c.skill_max),
        )

    cool = _cooldown_reason(c)
    if cool:
        return Decision(c.name, skip_reason=cool)

    recipe, why = _pick_recipe(c)
    if recipe is None:
        return Decision(c.name, skip_reason=why)

    output_entry = RECIPE_OUTPUTS.get(recipe.spell_id, 0)
    if output_entry <= 0:
        return Decision(
            c.name,
            skip_reason="unknown output for recipe %d" % recipe.spell_id,
        )
    if not _bag_room_ok(c, output_entry):
        return Decision(
            c.name,
            skip_reason="bag room too tight (%r free, need %d left for new stack)"
            % (c.free_slots, MIN_FREE_SLOTS),
        )

    return Decision(
        c.name,
        spell_id=recipe.spell_id,
        recipe_name=recipe.name,
        output_entry=output_entry,
    )
