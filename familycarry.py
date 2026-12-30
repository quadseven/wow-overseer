"""Choose a natural guild finder carry for an otherwise idle capped family.

The bridge may write a run only for a complete choice. A choice is four of the
family's five, including its head, and one guildmate below level 50. The run
uses the finder and its normal XP, loot, death and cooldown accounting.
"""

from dataclasses import dataclass

import campaignplan
import guildrun
import jobs
import raidrun

# Internal job with one driver: an active finder run recorded in
# overseer_guild_run. The bridge gives it back when that run ends.
JOB = jobs.GUILD_CARRY
SOURCE = "overseer:family-carry"
# overseer_guild_run.dungeon_by of a carry. The column holds ten characters
# and the realm refuses a longer word.
CHOSEN_BY = "carry"


@dataclass(frozen=True)
class Carry:
    family: str
    guest: str
    composition: guildrun.Composition
    door: guildrun.Door
    passive_carrier: str

    @property
    def command(self) -> str:
        return (
            self.composition.command(self.door.keyword)
            + " carry "
            + self.passive_carrier
        )


def raid_waits(rows) -> bool:
    """Whether a raid order stands anywhere in a family's pending queue rows.

    A held raid may start at any minute. A carry would then have four of the
    five inside a low dungeon, so the family waits for its raid instead.
    """
    return any(raidrun.is_raid(str(r.get("keyword") or "")) for r in rows or ())


def _ready(member, busy) -> bool:
    return (
        member.online
        and member.alive
        and not member.in_combat
        and member.map_id in guildrun.OPEN_WORLD_MAPS
        and member.name not in busy
    )


def _family_ready(head, family, taken) -> bool:
    if len(family) != 5 or len({m.name for m in family}) != 5:
        return False
    by_name = {m.name: m for m in family}
    if head not in by_name or any(m.level != campaignplan.LEVEL_CAP for m in family):
        return False
    guild = by_name[head].guild
    return bool(guild) and all(m.guild == guild and _ready(m, taken) for m in family)


def _guest_ready(guest, family_names, guild, taken) -> bool:
    return (
        guest.name not in family_names
        and guest.guild == guild
        and 1 <= guest.level < 50
        and guest.deals_damage()
        and not guest.grouped
        and _ready(guest, taken)
    )


def _rosters(head, family, guest):
    tanks = [m for m in family if m.plays(guildrun.TANK)]
    healers = [m for m in family if m.plays(guildrun.HEALER)]
    damage = [m for m in family if m.deals_damage()]
    for tank in tanks:
        for healer in healers:
            for first in damage:
                for second in damage:
                    if (
                        len({head, tank.name, healer.name, first.name, second.name})
                        == 4
                    ):
                        yield (
                            guildrun.Composition(tank, healer, (first, second, guest)),
                            second.name,
                        )


def _carry_door(comp, doors, faction, guest_level):
    for door in guildrun.fitting_doors(
        comp.levels, doors, faction, members=comp.members
    ):
        if (
            door.floor > guildrun.gray_cutoff(campaignplan.LEVEL_CAP)
            and guest_level >= door.finder_floor
        ):
            return door
    return None


def choose(
    *,
    head,
    members,
    guildmates,
    doors,
    held_order,
    empty_quest,
    runnable_dungeon,
    useful_gathering,
    busy=(),
    resting=(),
    benched=(),
    active_runs=(),
) -> Carry | None:
    """Choose only a five-seat finder run that can give its guest natural XP.

    `held_order` permits this work during a timed/regroup hold; it does not
    remove or rewrite that queue entry. An ordinary empty queue is eligible
    too. A real dungeon or gathering step always takes precedence.
    """
    del held_order  # The caller retains the queue row; no carry decision mutates it.
    if not empty_quest or runnable_dungeon or useful_gathering:
        return None
    family = list(members or ())
    taken = (
        set(busy or ())
        | set(resting or ())
        | set(benched or ())
        | set(active_runs or ())
    )
    if not _family_ready(head, family, taken):
        return None
    family_names = {m.name for m in family}
    guild = family[0].guild
    faction = guildrun.faction_of(family)
    for guest in sorted(guildmates or (), key=lambda m: (-m.level, m.name)):
        if not _guest_ready(guest, family_names, guild, taken):
            continue
        for comp, carrier in _rosters(head, family, guest):
            door = _carry_door(comp, list(doors or ()), faction, guest.level)
            if door:
                return Carry(head, guest.name, comp, door, carrier)
    return None
