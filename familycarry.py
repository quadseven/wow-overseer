"""Choose a natural guild finder carry for an otherwise idle capped family.

The bridge may write a run only for a complete choice. A choice is four of the
family's five, including its head, and one guildmate below level 50. The run
uses the finder and its normal XP, loot, death and cooldown accounting.
"""

from dataclasses import dataclass

import campaignplan
import guildrun

# Internal job with one driver: an active finder run recorded in
# overseer_guild_run. The bridge gives it back when that run ends.
JOB = "guild carry"
SOURCE = "overseer:family-carry"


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


def _ready(member, busy) -> bool:
    return (
        member.online
        and member.alive
        and not member.in_combat
        and member.map_id in guildrun.OPEN_WORLD_MAPS
        and member.name not in busy
    )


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
    if len(family) != 5 or len({m.name for m in family}) != 5:
        return None
    by_name = {m.name: m for m in family}
    if head not in by_name or any(m.level != campaignplan.LEVEL_CAP for m in family):
        return None
    guild = by_name[head].guild
    if not guild or any(m.guild != guild for m in family):
        return None
    taken = (
        set(busy or ())
        | set(resting or ())
        | set(benched or ())
        | set(active_runs or ())
    )
    if any(not _ready(m, taken) for m in family):
        return None
    tanks = [m for m in family if m.plays(guildrun.TANK)]
    healers = [m for m in family if m.plays(guildrun.HEALER)]
    damage = [m for m in family if m.deals_damage()]
    faction = guildrun.faction_of(family)
    for guest in sorted(guildmates or (), key=lambda m: (-m.level, m.name)):
        if (
            guest.name in by_name
            or guest.guild != guild
            or not 1 <= guest.level < 50
            or not guest.deals_damage()
            or guest.grouped
            or not _ready(guest, taken)
        ):
            continue
        for tank in tanks:
            for healer in healers:
                for first in damage:
                    for second in damage:
                        names = {head, tank.name, healer.name, first.name, second.name}
                        if len(names) != 4:
                            continue
                        comp = guildrun.Composition(
                            tank, healer, (first, second, guest)
                        )
                        eligible = [
                            d
                            for d in guildrun.fitting_doors(
                                comp.levels,
                                list(doors or ()),
                                faction,
                                members=comp.members,
                            )
                            if d.floor > guildrun.gray_cutoff(campaignplan.LEVEL_CAP)
                            and guest.level >= d.finder_floor
                        ]
                        if eligible:
                            return Carry(
                                head, guest.name, comp, eligible[0], second.name
                            )
    return None
