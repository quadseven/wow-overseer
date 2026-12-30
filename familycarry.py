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


def _unready(member, busy) -> str:
    """Why this member cannot join a carry now, or ''."""
    if not member.online:
        return "%s is offline" % member.name
    if not member.alive:
        return "%s is dead" % member.name
    if member.in_combat:
        return "%s is in combat" % member.name
    if member.map_id not in guildrun.OPEN_WORLD_MAPS:
        return "%s is not in the open world" % member.name
    if member.name in busy:
        return "%s is busy, resting or in another run" % member.name
    return ""


def _family_unready(head, family, taken) -> str:
    """The first reason this family cannot carry a guildmate now, or ''."""
    names = {m.name for m in family}
    if len(family) != 5 or len(names) != 5:
        return "%d of its five members were read" % len(names)
    if head not in names:
        return "its head %s was not read" % head
    guild = next(m.guild for m in family if m.name == head)
    if not guild:
        return "%s has no guild" % head
    for member in family:
        if member.level != campaignplan.LEVEL_CAP:
            return "%s is level %d" % (member.name, member.level)
        if member.guild != guild:
            return "%s is not in %s's guild" % (member.name, head)
        why = _unready(member, taken)
        if why:
            return why
    return ""


def _guest_ready(guest, family_names, guild, taken) -> bool:
    return (
        guest.name not in family_names
        and guest.guild == guild
        and 1 <= guest.level < 50
        and guest.deals_damage()
        and not guest.grouped
        and not _unready(guest, taken)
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


def _taken(busy, resting, benched, active_runs) -> set:
    return (
        set(busy or ())
        | set(resting or ())
        | set(benched or ())
        | set(active_runs or ())
    )


def passed_over(
    *,
    head,
    members,
    guildmates,
    busy=(),
    resting=(),
    benched=(),
    active_runs=(),
) -> str:
    """The first reason `choose` gave this idle family no carry, for the log.

    Asked only after `choose` answered None for the same facts, so a family and
    a guest that are both ready leave one reason: no seat or door fits them.
    """
    family = list(members or ())
    taken = _taken(busy, resting, benched, active_runs)
    why = _family_unready(head, family, taken)
    if why:
        return why
    names = {m.name for m in family}
    guests = [
        g for g in guildmates or () if _guest_ready(g, names, family[0].guild, taken)
    ]
    if not guests:
        return "no guildmate below level 50 who deals damage is free"
    return "no dungeon and seats fit any of its %d free guildmate(s)" % len(guests)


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
    taken = _taken(busy, resting, benched, active_runs)
    if _family_unready(head, family, taken):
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
