"""The approved raid teams: who raids in which group, who summons, who keeps
the guild running, and who leaves (operator, 2026-10-05).

WHY THIS EXISTS. raidlineup.build_lineup fills forty seats from whatever a
guild holds, as eight groups of five with the encounter table's tank and
healer totals (mcencounters.py, #1483). The operator approved a lineup
built for Ragnaros instead: per guild, 8 tanks (Garr's 8 adds), 11 healers and
21 damage, a fire resistance source (a paladin aura or a shaman totem, both
party-only in 3.3.5) in every group, group 1 the family, groups 2 to 8 named
from B to H. Missing roles are recruited at level 1 and the surplus leaves;
nobody respecs, with one exception (RESPEC_HEALERS below). The 21 warlock
summoners stay summoners.

NAMES. Every seat names the character as the operator named it and, until the
rename lands, the name it has now (`was`), so the lineup holds before and
after the renames. A seat with no `was` and no character of its name yet is a
recruit still to come: the lineup reports it as an open seat.

QUESTERS (#922). Ten more per guild, a questing group that sets out to prove
every quest can be done by playing it: every race of the faction and every
class (the second five from 2026-10-15, so each class quest has its class). They join like any recruit and start
over at level 1 in their race's starting zone. They hold no raid seat: they
are in none of GROUPS, SUMMONERS or MAINTENANCE, so the lineup, the 40 count,
the summoners and the guild jobs never place them.

PURE: data and lookups only.
"""

from __future__ import annotations

from typing import NamedTuple


class Seat(NamedTuple):
    name: str  # the approved name
    was: str  # the name it has until the rename, or "" (unchanged or a recruit)
    class_id: int
    tree: str  # the talent tree the seat plays
    seat: str  # raidroles.SEAT_TANK, SEAT_HEALER or SEAT_DAMAGE
    race: str
    fire_resistance: bool  # this group's fire resistance aura or totem


class Quester(NamedTuple):
    name: str
    class_id: int
    race: str
    role: str  # raidroles.SEAT_TANK, SEAT_HEALER or SEAT_DAMAGE, in the party
    zone: str  # the race's starting zone, where it starts and stays


class Banker(NamedTuple):
    name: str
    class_id: int
    race: str
    zone: str  # the race's starting zone, where it starts before its walk


GROUPS = {
    "Cave": (
        (  # group 1
            Seat("Grug", "", 1, "Protection", "tank", "Human", False),
            Seat("Ugga", "", 5, "Holy", "healer", "Human", False),
            Seat("Grog", "", 2, "Retribution", "dps", "Dwarf", True),
            Seat("Bork", "", 4, "Combat", "dps", "Gnome", False),
            Seat("Og", "", 8, "Frost", "dps", "Human", False),
        ),
        (  # group 2
            Seat("Brug", "Aalall", 6, "Blood", "tank", "Draenei", False),
            Seat("Bonk", "Goraraa", 2, "Holy", "healer", "Draenei", True),
            Seat("Bunga", "Barem", 5, "Holy", "healer", "Draenei", False),
            Seat("Brakk", "Auren", 7, "Enhancement", "dps", "Draenei", False),
            Seat("Bluk", "Aurehun", 7, "Restoration", "healer", "Draenei", False),
        ),
        (  # group 3
            Seat("Crag", "Annian", 1, "Protection", "tank", "Night Elf", False),
            Seat("Clobba", "Asvil", 2, "Holy", "healer", "Draenei", True),
            Seat("Clunk", "Asparano", 5, "Holy", "healer", "Human", False),
            Seat("Cronk", "Ganras", 7, "Restoration", "healer", "Draenei", False),
            Seat("Chukk", "Achevar", 3, "Survival", "dps", "Draenei", False),
        ),
        (  # group 4
            Seat("Durg", "Krebraco", 1, "Protection", "tank", "Gnome", False),
            Seat("Diggo", "Balressian", 3, "Marksmanship", "dps", "Night Elf", False),
            Seat("Dunga", "Bramitho", 5, "Holy", "healer", "Dwarf", False),
            Seat("Dakk", "Beerix", 7, "Enhancement", "dps", "Draenei", True),
            Seat("Dug", "Ariaad", 3, "Survival", "dps", "Draenei", False),
        ),
        (  # group 5
            Seat("Erg", "Eveline", 1, "Protection", "tank", "Human", False),
            Seat("Embo", "Ahgeathou", 2, "Holy", "healer", "Dwarf", True),
            Seat("Ekka", "Actehuurn", 5, "Holy", "healer", "Draenei", False),
            Seat("Ezzo", "", 7, "Restoration", "healer", "Draenei", False),
            Seat("Rubba", "Baldam", 8, "Fire", "dps", "Human", False),
        ),
        (  # group 6
            Seat("Flintt", "Selie", 1, "Protection", "tank", "Human", False),
            Seat("Frakk", "Anneve", 2, "Retribution", "dps", "Human", True),
            Seat("Fumma", "Aurerim", 5, "Holy", "healer", "Draenei", False),
            Seat("Tugga", "Auremir", 7, "Restoration", "healer", "Draenei", False),
            Seat("Fuggo", "", 9, "Affliction", "dps", "Gnome", False),
        ),
        (  # group 7
            Seat("Gronk", "Nangri", 1, "Protection", "tank", "Dwarf", False),
            Seat("Gakk", "Aeshontu", 2, "Holy", "healer", "Dwarf", True),
            Seat("Gugga", "Aylysae", 5, "Holy", "healer", "Night Elf", False),
            Seat("Glob", "", 11, "Restoration", "healer", "Night Elf", False),
            Seat("Gorrk", "", 9, "Affliction", "dps", "Human", False),
        ),
        (  # group 8
            Seat("Hurk", "Bytkiz", 1, "Protection", "tank", "Gnome", False),
            Seat("Hokk", "Baleron", 2, "Retribution", "dps", "Human", True),
            Seat("Hugga", "Bazeite", 5, "Holy", "healer", "Dwarf", False),
            Seat("Haggo", "", 9, "Destruction", "dps", "Gnome", False),
            Seat("Hrunt", "", 9, "Destruction", "dps", "Human", False),
        ),
    ),
    "Bonkers": (
        (  # group 1
            Seat("Zug", "", 1, "Protection", "tank", "Orc", False),
            Seat("Uzza", "", 5, "Holy", "healer", "Troll", False),
            Seat("Zrog", "", 7, "Enhancement", "dps", "Orc", True),
            Seat("Zork", "", 11, "Feral Combat", "dps", "Tauren", False),
            Seat("Oz", "", 8, "Fire", "dps", "Troll", False),
        ),
        (  # group 2
            Seat("Bigzug", "Dakturm", 1, "Protection", "tank", "Orc", False),
            Seat("Blingz", "Velalenn", 2, "Holy", "healer", "Blood Elf", True),
            Seat("Bigmon", "Bazmoth", 5, "Holy", "healer", "Troll", False),
            Seat("Bongo", "Xahtugu", 8, "Frost", "dps", "Troll", False),
            Seat("Bonesy", "", 9, "Affliction", "dps", "Undead", False),
        ),
        (  # group 3
            Seat("Chillmon", "Dazmah", 1, "Protection", "tank", "Troll", False),
            Seat("Coom", "", 7, "Enhancement", "dps", "Orc", True),
            Seat("Coiffure", "Belethos", 5, "Holy", "healer", "Blood Elf", False),
            Seat("Cooltusk", "Almun", 4, "Combat", "dps", "Troll", False),
            Seat("Cowpoke", "Dutlan", 3, "Survival", "dps", "Tauren", False),
        ),
        (  # group 4
            Seat("Dreadlox", "Eazoth", 1, "Protection", "tank", "Troll", False),
            Seat("Dairymoo", "", 7, "Restoration", "healer", "Tauren", True),
            Seat("Divalicious", "Ansalia", 5, "Holy", "healer", "Blood Elf", False),
            Seat("Deadbeat", "Elis", 4, "Combat", "dps", "Undead", False),
            Seat("Dazzlebow", "Alavie", 3, "Survival", "dps", "Blood Elf", False),
        ),
        (  # group 5
            Seat("Eyesocket", "Astitan", 1, "Protection", "tank", "Undead", False),
            Seat("Everymon", "", 7, "Enhancement", "dps", "Troll", True),
            Seat("Eyeliner", "Azaedine", 5, "Holy", "healer", "Blood Elf", False),
            Seat("Elbowbone", "Cario", 4, "Combat", "dps", "Undead", False),
            Seat("Elfabulous", "Aellen", 4, "Combat", "dps", "Blood Elf", False),
        ),
        (  # group 6
            Seat("Fleshless", "Aradak", 1, "Protection", "tank", "Undead", False),
            Seat("Fancyhair", "", 2, "Retribution", "dps", "Blood Elf", True),
            Seat("Femur", "Biannise", 5, "Holy", "healer", "Undead", False),
            Seat("Funkymon", "Viwece", 3, "Beast Mastery", "dps", "Troll", False),
            Seat("Frostymon", "Xohjaz", 8, "Frost", "dps", "Troll", False),
        ),
        (  # group 7
            Seat("Ghoulish", "Daidanden", 1, "Protection", "tank", "Undead", False),
            Seat("Grassfed", "", 7, "Restoration", "healer", "Tauren", True),
            Seat("Groovymon", "Ahehro", 5, "Holy", "healer", "Troll", False),
            Seat("Gnarlytusk", "Gonka", 8, "Frost", "dps", "Troll", False),
            Seat("Grumpzug", "", 9, "Demonology", "dps", "Orc", False),
        ),
        (  # group 8
            Seat("Hairspray", "Quelmin", 2, "Protection", "tank", "Blood Elf", True),
            Seat("Hoofhearted", "", 11, "Restoration", "healer", "Tauren", False),
            Seat("Halfdead", "Arianah", 8, "Frost", "dps", "Undead", False),
            Seat("Hungrygrunt", "", 9, "Destruction", "dps", "Orc", False),
            Seat("Highlights", "", 9, "Destruction", "dps", "Blood Elf", False),
        ),
    ),
}

# THE ONE RESPEC (owner decision on the Molten Core plan, 2026-11-16). Cave had
# two healers at level 50 or more against a first-kill quorum of eight, and all
# six of its level 60 paladins were seated Retribution. These three off-roster
# paladins take Holy healer seats and change trees by the natural path only: a
# walk to a class trainer, the reset paid from their own purse (healerrespec.py;
# the module's `walk-to-trainer talents:` row does the errand). They were picked
# from the five off-roster level 60 paladins on the continent with a trainer:
# the weakest worn gear and Strength, so the least Retribution damage is lost.
# Every other seat keeps the rule above. The owner can overrule on the plan issue.
#
# THE SECOND TRANCHE (2026-11-17). The three paladins above read Holy on the
# realm, which left Cave at five healers at level 50 or more. Three more seats
# change trees the same way: Bluk and Cronk, level 52 and 50 Enhancement
# shamans, take Restoration, and Gakk, the level 60 paladin with the weakest
# worn gear of the three paladins still seated Retribution, takes Holy. Each is
# the least damage lost: the two shamans are the lowest level and the lowest
# worn gear on the damage seats, and no seated Retribution paladin is lighter
# than Gakk. With Ugga (priest) and Glob (druid) that is eight.
RESPEC_HEALERS = {"Cave": ("Bonk", "Clobba", "Embo", "Gakk", "Bluk", "Cronk")}


def respec_to_heal(name: str) -> bool:
    """Is this approved name one of the six seats changing tree to heal."""
    return any(name in names for names in RESPEC_HEALERS.values())


# SEATS PROMOTED FROM THE GUILD'S UPKEEP (first-kill lineup, 2026-11): they keep
# the name the operator already gave them, so the letter-per-group naming rule
# does not apply to them. Rubba (a level 60 mage) and Diggo (a level 59 hunter)
# take the seats of two looping damage characters; Tugga (a level 37 resto
# shaman, the healer nearest to 50 outside the lineup) takes the healer's.
# The three displaced characters take the three maintenance places this freed.
# Crag keeps the tank seat: no unseated level 60 tank-capable character exists
# (every level 60 warrior and paladin is seated, and Corvane, the only other
# death knight, is the questers' only one), so nobody is nearer to 60 for it.
PROMOTED = {"Cave": ("Diggo", "Rubba", "Tugga")}

# (name now, approved name) for the 21 warlock summoners.
SUMMONERS = {
    "Cave": (
        ("Nyflyllen", "Ooga"),
        ("Fineklees", "Booga"),
        ("Ceneelkarn", "Mok"),
        ("Fincizz", "Rokk"),
        ("Bitlubro", "Thog"),
        ("Fugotik", "Krog"),
        ("Oswalt", "Snarg"),
        ("Fuxek", "Wukk"),
        ("Hellengi", "Yugg"),
        ("Alindy", "Nubb"),
        ("Flanu", "Pogg"),
        ("Avenah", "Tukk"),
        ("Fitozz", "Lugg"),
        ("Oden", "Mukk"),
        ("Hebus", "Sogg"),
        ("Helindy", "Vugg"),
        ("Gleenkick", "Jubb"),
        ("Danderollo", "Yobb"),
        ("Amilyn", "Kekk"),
        ("Caelianon", "Oot"),
        ("Cesca", "Zotz"),
    ),
    "Bonkers": (
        ("Grerarm", "Swoleblood"),
        ("Mutuk", "Zugzugz"),
        ("Casonik", "Grumbles"),
        ("Atkermi", "Tusktusk"),
        ("Dumdith", "Workwork"),
        ("Blandorion", "Rotney"),
        ("Ginny", "Skelly"),
        ("Amony", "Bonejangles"),
        ("Carancan", "Deadpan"),
        ("Eduin", "Ribcage"),
        ("Belaney", "Stinkfoot"),
        ("Emeranka", "Ghoulia"),
        ("Lengie", "Jawless"),
        ("Doriana", "Morbidly"),
        ("Nomarrin", "Sparklez"),
        ("Bacden", "Glitterz"),
        ("Astalnath", "Shinyhair"),
        ("Azarise", "Prettyboi"),
        ("Feyda", "Fabulosa"),
        ("Loeron", "Manicure"),
        ("Allenn", "Selfie"),
    ),
}

# (name now, approved name) for the 10 maintenance members.
MAINTENANCE = {
    "Cave": (
        ("Baall", "Chopp"),
        ("Derred", "Eggrok"),
        ("Arran", "Pokka"),
        ("Aurevil", "Drogg"),
        ("Aehuurn", "Skinna"),
        ("Behodiir", "Stakk"),
        ("Bakurn", "Totta"),
        ("Atherene", "Whakk"),
        ("Alemid", "Snipp"),
        ("Fizzog", "Fizzog"),
    ),
    "Bonkers": (
        ("Argam", "Grunty"),
        ("Cigtek", "Lokkie"),
        ("Cokderl", "Snotgob"),
        ("Alestheon", "Twinkletoes"),
        ("Inhen", "Glamhands"),
        ("Glolana", "Lipgloss"),
        ("Bezki", "Mellowmon"),
        ("Zora", "Yamon"),
        ("Deladoris", "Gutsy"),
        ("Dianore", "Nobody"),
    ),
}

# The questing group per guild, as #922 chose it: a tank, a healer and three
# damage each, and every starting zone between the two.
QUESTERS = {
    "Cave": (
        Quester("Tharn", 11, "Night Elf", "tank", "Shadowglen"),
        Quester("Mirra", 5, "Human", "healer", "Northshire Valley"),
        Quester("Velo", 7, "Draenei", "dps", "Ammen Vale"),
        Quester("Durga", 3, "Dwarf", "dps", "Coldridge Valley"),
        Quester("Fizzik", 9, "Gnome", "dps", "Coldridge Valley"),
        # Every class (operator, 2026-10-15): the classes the first five left
        # out, so each class's quests are played by one of its own.
        Quester("Kellan", 1, "Human", "tank", "Northshire Valley"),
        Quester("Bromli", 2, "Dwarf", "healer", "Coldridge Valley"),
        Quester("Sylvi", 4, "Night Elf", "dps", "Shadowglen"),
        Quester("Pindle", 8, "Gnome", "dps", "Coldridge Valley"),
        Quester("Corvane", 6, "Human", "tank", "Acherus"),
    ),
    "Bonkers": (
        Quester("Saelis", 2, "Blood Elf", "tank", "Sunstrider Isle"),
        Quester("Morwick", 5, "Undead", "healer", "Deathknell"),
        Quester("Hoofa", 3, "Tauren", "dps", "Camp Narache"),
        Quester("Grakk", 9, "Orc", "dps", "Valley of Trials"),
        Quester("Zinja", 4, "Troll", "dps", "Valley of Trials"),
        Quester("Gorvash", 1, "Orc", "tank", "Valley of Trials"),
        Quester("Tahomi", 7, "Tauren", "healer", "Camp Narache"),
        Quester("Mortane", 8, "Undead", "dps", "Deathknell"),
        Quester("Hulani", 11, "Tauren", "dps", "Camp Narache"),
        Quester("Saevor", 6, "Blood Elf", "tank", "Acherus"),
    ),
}

# The guild bankers, two per guild: logistics for what the vault cannot hold.
# They join like any recruit, start over at level 1 with nothing, walk to their
# faction's vault city and stand there. They never raid, level, quest, gather
# or join a group, so, like the questers, they are in none of GROUPS,
# SUMMONERS or MAINTENANCE and the lineup lists them apart.
#
# EACH PAIR SHARES ONE START, the shortest safe walk to a vault: Coldridge
# Valley to Ironforge for the Alliance, Camp Narache to Thunder Bluff for the
# Horde (a vault stands in each; the blood elf capital has none, and an orc
# walks Durotar's road to Orgrimmar). The classes are the ones a rotating bot
# of that race exists in on the realm, never a hunter (a pet walks too).
# Names follow each guild's own style: short and grunted for Cave, a joke
# about the race for Bonkers.
# To add more: append a Banker to the guild's tuple, raise
# teamsync.GUILD_SIZE and the realm's Overseer.Recruit.TargetSize together.
BANKERS = {
    "Cave": (
        Banker("Hoarg", 5, "Dwarf", "Coldridge Valley"),
        Banker("Stowk", 8, "Gnome", "Coldridge Valley"),
    ),
    "Bonkers": (
        Banker("Hoardhoof", 11, "Tauren", "Camp Narache"),
        Banker("Stashmoo", 7, "Tauren", "Camp Narache"),
    ),
}

# Members who leave the guild to make room for the recruits.
LEAVING = {
    "Cave": (
        "Annestia",
        "Aristina",
        "Astamara",
        "Becalin",
        "Alylienne",
        "Ameth",
        "Arehr",
    ),
    "Bonkers": (
        "Whiona",
        "Farrin",
        "Agalan",
        "Adalok",
        "Dalene",
        "Zanron",
        "Wylstus",
        "Tynneda",
        "Aennian",
        "Duir",
    ),
}


def seats(guild: str) -> list:
    return [s for group in GROUPS.get(guild, ()) for s in group]


def seat_names(guild: str = "") -> set:
    """Approved raid seat names in `guild` (or every guild), including `was`."""
    guilds = (guild,) if guild else tuple(GROUPS)
    out = set()
    for g in guilds:
        for s in seats(g):
            out.add(s.name)
            if s.was:
                out.add(s.was)
    return out


def names_of(guild: str) -> set:
    """Every name, old and approved, the guild's teams know a member by."""
    out = set()
    for s in seats(guild):
        out.add(s.name)
        if s.was:
            out.add(s.was)
    for pairs in (SUMMONERS.get(guild, ()), MAINTENANCE.get(guild, ())):
        for old, new in pairs:
            out.update((old, new))
    out.update(LEAVING.get(guild, ()))
    out.update(quester_names(guild))
    out.update(banker_names(guild))
    return out


def quester_names(guild: str = "") -> set:
    """The questers' names in `guild`, or in every guild when none is named."""
    guilds = (guild,) if guild else tuple(QUESTERS)
    return {q.name for g in guilds for q in QUESTERS.get(g, ())}


def banker_names(guild: str = "") -> set:
    """The bankers' names in `guild`, or in every guild when none is named."""
    guilds = (guild,) if guild else tuple(BANKERS)
    return {b.name for g in guilds for b in BANKERS.get(g, ())}


def renames(guild: str) -> list:
    """(name now, approved name) for every member the operator renamed."""
    out = [(s.was, s.name) for s in seats(guild) if s.was]
    out += list(SUMMONERS.get(guild, ())) + list(MAINTENANCE.get(guild, ()))
    return [(old, new) for old, new in out if old and old != new]


def guild_of(member_names) -> str:
    """The approved guild whose teams hold at least half these names, or "".
    How raidlineup tells a guild with an approved lineup from any other read
    without every caller passing the guild."""
    names = {str(n) for n in member_names if n}
    if not names:
        return ""
    best, hits = "", 0
    for guild in GROUPS:
        found = len(names & names_of(guild))
        if found > hits:
            best, hits = guild, found
    return best if hits * 2 >= len(names) else ""
