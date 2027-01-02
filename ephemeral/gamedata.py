"""Small fixed game facts the decree format names by word.

Map names live in the client's Map.dbc, skill names in SkillLine.dbc, and the
boss slots come from the server's instance scripts. List them here once for
lint, the seed compiler, and the judge.
"""

# Instance map names a decree may use in `arrange: instance:`, to map ids.
INSTANCE_MAPS = {
    "Ragefire Chasm": 389,
    "Wailing Caverns": 43,
    "The Deadmines": 36,
    "Shadowfang Keep": 33,
    "Blackfathom Deeps": 48,
    "The Stockade": 34,
    "Gnomeregan": 90,
    "Razorfen Kraul": 47,
    "Scarlet Monastery": 189,
    "Razorfen Downs": 129,
    "Uldaman": 70,
    "Zul'Farrak": 209,
    "Maraudon": 349,
    "The Temple of Atal'Hakkar": 109,
    "Blackrock Depths": 230,
    "Blackrock Spire": 229,
    "Dire Maul": 429,
    "Stratholme": 329,
    "Scholomance": 289,
    "Onyxia's Lair": 249,
    "Molten Core": 409,
    "Zul'Gurub": 309,
    "Blackwing Lair": 469,
    "Ruins of Ahn'Qiraj": 509,
    "Temple of Ahn'Qiraj": 531,
    "Naxxramas": 533,
}

# The instance maps above that the core opens to a raid group only.
RAID_MAPS = frozenset(
    INSTANCE_MAPS[name]
    for name in (
        "Onyxia's Lair",
        "Molten Core",
        "Zul'Gurub",
        "Blackwing Lair",
        "Ruins of Ahn'Qiraj",
        "Temple of Ahn'Qiraj",
        "Naxxramas",
    )
)

# Typed encounter selectors use the boss slots written by the pinned core.
INSTANCE_ENCOUNTERS = {
    "Magmus": ("Blackrock Depths", (5,)),
    "Majordomo Executus": ("Molten Core", (8,)),
    "Ragnaros": ("Molten Core", (9,)),
    "Any Molten Core boss": ("Molten Core", tuple(range(10))),
    "Any Blackfathom Deeps boss": ("Blackfathom Deeps", ()),
    "Any Blackrock Depths boss": ("Blackrock Depths", ()),
    "Any Blackrock Spire boss": ("Blackrock Spire", ()),
    "Any Deadmines boss": ("The Deadmines", ()),
    "Any Maraudon boss": ("Maraudon", ()),
    "Any Razorfen Downs boss": ("Razorfen Downs", ()),
    "Any Scarlet Monastery boss": ("Scarlet Monastery", ()),
    "Any Stratholme boss": ("Stratholme", ()),
    "Any Uldaman boss": ("Uldaman", ()),
}

# A selector with no slots reads `instance.completedEncounters` and not `data`:
# the core sets a bit of that mask for each DungeonEncounter.dbc credit, in every
# dungeon, whether its script keeps boss states or not. Which bit is which boss
# lives only in that client file, so such a selector accepts any bit.
ENCOUNTER_MASK_BOSSES = frozenset(
    boss for boss, (_, slots) in INSTANCE_ENCOUNTERS.items() if not slots
)

# Profession and secondary skill lines a decree may set, to skill ids.
SKILLS = {
    "Alchemy": 171,
    "Blacksmithing": 164,
    "Enchanting": 333,
    "Engineering": 202,
    "Herbalism": 182,
    "Inscription": 773,
    "Jewelcrafting": 755,
    "Leatherworking": 165,
    "Mining": 186,
    "Skinning": 393,
    "Tailoring": 197,
    "Cooking": 185,
    "First Aid": 129,
    "Fishing": 356,
}

# `guild:<Guild>:<role>` roles a decree may name, to the skill that defines them.
ROLE_SKILLS = {
    "alchemist": "Alchemy",
    "blacksmith": "Blacksmithing",
    "enchanter": "Enchanting",
    "engineer": "Engineering",
    "herbalist": "Herbalism",
    "scribe": "Inscription",
    "jeweler": "Jewelcrafting",
    "leatherworker": "Leatherworking",
    "miner": "Mining",
    "skinner": "Skinning",
    "tailor": "Tailoring",
    "cook": "Cooking",
    "fisher": "Fishing",
}

# overseer_command.kind values (the live ENUM). `gm` is listed so lint can name
# it in its refusal: bot sessions are SEC_PLAYER, so a gm command does nothing.
COMMAND_KINDS = (
    "bot chat gm probe give share trade job sell bank auction mail repair buy "
    "bind hearth summon conjure cast guild quest naturalize disenchant"
).split()

# The only word of a hearth order that moves anybody (ParseHearthRequest). The module also reads
# `recall`, but refuses every one; any other word is refused as malformed.
HEARTH_VERBS = ("use",)

# Config keys the world baseline owns; a decree must not set them.
BASELINE_CONFIG_KEYS = {
    "Overseer.RequireClient",
    "Overseer.Raid.RequireHeadClient",
    "Playerbots.MinRandomBots",
    "Playerbots.MaxRandomBots",
    "RealmID",
}
# The one value of a baseline key that a decree may set: the live realm's own rule, under which the
# module steers only whom Overseer.HeadlessRoster names. The baseline's 0 steers every bot in the world.
LIVE_RULE_CONFIG = {"Overseer.RequireClient": 1}

QUEST_STATES = {"incomplete": 3, "complete": 1}  # character_queststatus.status
