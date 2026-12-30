"""Pick-up groups: a guild group short a tank or healer recruits one (#591).

WHY THIS EXISTS. The guilds' raid plan stands (no respeccing): their planned
tanks and healers are not at every level band yet, so an ask in guild chat
(guildsocial, #568) can draw a full set of damage dealers and still have no
real tank or healer. A player in that spot asks the server. So does the
asker here: after LOOK_AFTER_MINUTES it says "LF healer for Deadmines, 4/5" in
the faction's public channel (mod-overseer's `lfg` chat channel:
LookingForGroup, else its zone's General), and a random bot of the same side
that plays the seat answers.

WHEN TO LOOK. An open dungeon ask whose asker is free and at least
LOOK_AFTER_MINUTES old, with a seat still open (guildsocial.seats_so_far: the
same seating `seat` does). The call names the open seats, a tank first, then a
healer, then damage, and never more than MAX_PUGS of them less the pugs
already holding a yes: the finder row takes two pugs at most (mod-overseer's
GUILD_FINDER_MAX_PUGS) and needs a guildmate to anchor it. Levelling first
(raid seats below 60): a band with few guildmates fills a damage seat from the
server too, and a pug that would make the dungeon's mobs gray to it is not
taken (guildrun.kills_gray), because the core halves everyone's experience
then. One call per ask (the call table's unique ask id).

WHO ANSWERS. A random bot (the bridge reads overseer_snapshot, is_bot = 1, in
no guild or another guild) that is:

  free     guildrun.why_not: online, out of an instance, alive, out of combat,
           not grouped, not a family member, not in a guild run;
  real     its spent talents play the seat, and it is dressed for it
           (guildsocial.can_take: Member.plays plus tank_ready or covered);
  carries  at or over the level of the dungeon's bosses (guildrun.carries);
  on side  the race of the guild's side (guildrun.faction_of);
  in band  the door fits its level (guildrun.fitting_doors) and it is within
           guildrun.BAND_SPREAD of the asker;
  worth    the run is worth more than what it is doing: guildsocial.XP_BAND
           less its activity, as the social layer weighs a guildmate. The
           walk is not charged and the continent does not matter: the run
           goes in by the dungeon finder, which carries the pug to the door
           with the guildmates (guildsocial.FINDER_TELEPORTS).

The best answers first: the most worth, then the shortest walk (a player
picks the pug nearest the door), then the level nearest the asker's, then the
name.

WHY THE WALK IS NOT A GATE (#784). Until 2026-10-10 a pug still paid the walk
and had to stand on the door's continent, as if it walked in. It does not: the
finder row takes it with the group. The walk took every point of its worth (2.0
for the band, less 1.0 for questing, less 2.5 to 4.0 for the walk), so on wow-dev
the 627 calls of the 24 hours to 14:39 New York time on 2026-10-10 drew 60
answers. Read against the random bots in the world at that minute, a pug
answered 5 of those calls' 1,009 tank and healer seats with the walk charged,
and 672 without it: a Horde tank of 20 to 24 in the Barrens for the Deadmines,
an Alliance priest of 22 in the Wetlands for Shadowfang Keep.

WHEN NOBODY ANSWERS (`silence`). On wow-dev on 2026-10-05 Bonkers called for
a healer for Ragefire Chasm and a tank and healer for Wailing Caverns ten
times from 06:14 to 08:04 UTC, and no pug ever answered. The bridge read no
random bot at all: of the realm's 2,069 random bot characters none stood
between level 8 and 49, online or not. The 880 made that day level from 1
(the realm's natural start) and had reached level 7 in at most five hours of
play; the rest are 50 to 60. The qualification itself works: on the same
pass's live read, 8 Horde random bots qualified to tank Blackrock Depths and
5 to heal it. Nothing said so, because a pass with no call and no join logs
nothing. So each called ask nobody answers carries a Silence: how many random
bots were read and the commonest reasons each could not answer, and the
bridge logs it whenever the reasons change. It answers at least ANSWER_AFTER_MINUTES after the call, by a
whisper to the asker ("I can heal Deadmines, inv"), one pug an ask a pass, and
nobody announces the join to the guild (#1636: the announcement was finder
bookkeeping wearing a chat costume; the formed group still gets the social
layer's one heading-in line). The
answer is an overseer_guild_answer row with stance `pug`, so the social layer
seats it, withdraws it when the pug is no longer free, and forms the run as
it forms any other: the tank leads, and the finder row names the pug
(`pug <name>`), which mod-overseer's finder-run takes outside the guild.

CLASS QUEST ASKS SHARE THE CALL (#871). A class quest ask nobody in the guild
answered classask.ESCALATE_AFTER_ASKS times is called through the same table, channel
and writer, and its random bot answers with the same pug yes
(classask.plan_escalation). Every read here is of dungeon asks only, so the
two never pick each other's asks.

Off (GUILD_PUGS off): nothing here runs and the social layer is unchanged, and
no class quest ask goes to the server either.

PURE: rows in, a PugPass out. The bridge reads, writes and says the lines.
"""

from __future__ import annotations

import os
import zlib
from dataclasses import dataclass

import armory
import guildrun
import guildsocial

ENV_SWITCH = "GUILD_PUGS"
SOURCE = "overseer:guildpug"
# mod-overseer's chat channel for the faction's public channel.
CHANNEL = "lfg"
# The finder locks a death knight by its starting quests (Alliance 13188, Horde
# 13189), not its class: reward one and it may go.
DK_FIRST_QUESTS = (13188, 13189)
DK_LOCKED = "the finder locks a death knight out until its starting quests are done"

# The most pugs a finder row takes (mod-overseer GUILD_FINDER_MAX_PUGS): the
# rest of the five are the guild's, and at least one of them anchors the row.
MAX_PUGS = 2
LOOK_AFTER_MINUTES = 5
ANSWER_AFTER_MINUTES = 1
PUGS_PER_ASK_PER_PASS = MAX_PUGS

TANK, HEALER, DPS = guildsocial.TANK, guildsocial.HEALER, guildsocial.DPS
# The seats a pug is called for, in the order they are filled. A levelling
# group (a raid seat below 60 levels in a full, level-matched five) fills a
# damage seat from the server as it fills a tank or healer seat.
PUG_SEATS = (TANK, HEALER, DPS)

CALL_TABLE_SQL = (
    "CREATE TABLE IF NOT EXISTS overseer_guild_pug_call ("
    " id INT NOT NULL AUTO_INCREMENT,"
    " ask_id INT NOT NULL,"
    " asker VARCHAR(12) NOT NULL,"
    " seats VARCHAR(32) NOT NULL DEFAULT '',"
    " channel VARCHAR(16) NOT NULL DEFAULT 'lfg',"
    " said VARCHAR(255) NOT NULL DEFAULT '',"
    " created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,"
    " PRIMARY KEY (id), UNIQUE KEY uq_ask (ask_id)"
    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"
)
# The answer table learns the pug stance; the run table, who was a pug.
ANSWER_STANCE_SQL = guildsocial.ANSWER_STANCE_SQL
RUN_PUGS_COLUMN_SQL = (
    "ALTER TABLE overseer_guild_run "
    "ADD COLUMN pugs VARCHAR(40) NOT NULL DEFAULT '' AFTER proposer"
)
RUN_PUGS_SQL = "UPDATE overseer_guild_run SET pugs = %s WHERE id = %s"
# The calls of the asks still in play.
CALLS_SQL = (
    "SELECT c.ask_id, c.asker, c.seats, c.said, c.created_at "
    "FROM overseer_guild_pug_call c "
    "JOIN overseer_guild_ask a ON a.id = c.ask_id "
    "WHERE a.state IN ('open', 'filled')"
)
# One call per ask: a second pass that read an older table writes nothing.
INSERT_CALL_SQL = (
    "INSERT IGNORE INTO overseer_guild_pug_call (ask_id, asker, seats, channel, "
    "said, created_at) VALUES (%s, %s, %s, %s, %s, NOW())"
)


def enabled(environ=None) -> bool:
    """On unless GUILD_PUGS says off."""
    env = os.environ if environ is None else environ
    raw = str(env.get(ENV_SWITCH, "") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


# --- the rows -----------------------------------------------------------------


@dataclass(frozen=True)
class Call:
    """An asker's call for a pug: written once, said in the public channel."""

    ask_id: int
    asker: str
    seats: tuple
    said: str
    created_at: object = None


@dataclass(frozen=True)
class Join:
    """A pug's yes: an answer row (stance pug) and the pug's whisper to the
    asker. `told_guild` is a line the asker says in guild chat about the
    join, or "" for none: this module's joins carry none (#1636 - "found a
    tank in LFG" is bookkeeping, not something a person announces), while
    another caller sharing this shape (the class quest escalation) carries
    its own. The join's record is the answer row itself."""

    ask_id: int
    member: str
    role: str
    said: str
    asker: str
    told_guild: str


@dataclass(frozen=True)
class Silence:
    """A called ask whose seat no random bot answered this pass, and why:
    how many random bots were read and every reason each could not, commonest first."""

    ask_id: int
    asker: str
    seat: str
    place: str
    read: int
    reasons: tuple = ()  # ((why, count), ...), commonest first

    @property
    def line(self) -> str:
        head = "nobody answers %s's call for a %s for %s (ask %d)" % (
            self.asker,
            self.seat,
            self.place,
            self.ask_id,
        )
        if not self.read:
            return head + ": no random bot is online in its level range"
        return "%s: %d random bot(s) read, %s" % (
            head,
            self.read,
            ", ".join("%d %s" % (n, why) for why, n in self.reasons),
        )


@dataclass(frozen=True)
class PugPass:
    calls: tuple = ()
    joins: tuple = ()
    silences: tuple = ()


def call_from_row(row: dict) -> Call:
    return Call(
        ask_id=int(row["ask_id"]),
        asker=str(row.get("asker") or ""),
        seats=guildsocial.roles_of(row.get("seats")),
        said=str(row.get("said") or ""),
        created_at=row.get("created_at"),
    )


def _minutes_since(when, now) -> float:
    if when is None or now is None:
        return -1.0
    return (now - when).total_seconds() / 60.0


# --- when to look --------------------------------------------------------------


def short_seats(ask, answers: list, free: dict, door=None) -> tuple:
    """The seats a pug may still be called for at `door`, tank first, then
    healer, then damage; () when the asker is not free or the five is full.

    At most MAX_PUGS less the pugs already holding a yes (a finder row takes two),
    so a call never asks for a seat the row could not name. A yes under the
    door's bosses' level leaves its seat empty (guildrun.carries)."""
    sofar = guildsocial.seats_so_far(ask, answers, free, door)
    if sofar is None:
        return ()
    seats, damage = sofar
    open_seats = [seat for seat in (TANK, HEALER) if seats[seat] is None]
    open_seats += [DPS] * max(0, 3 - len(damage))
    pugged = sum(
        1 for a in answers if a.stance == guildsocial.PUG and a.state == guildsocial.YES
    )
    return tuple(open_seats[: max(0, MAX_PUGS - pugged)])


def empty_seats(ask, answers: list, free: dict, door=None) -> int:
    """How many of the five seats are open now (for the call's `have/5`)."""
    sofar = guildsocial.seats_so_far(ask, answers, free, door)
    if sofar is None:
        return 0
    seats, damage = sofar
    return sum(1 for s in (TANK, HEALER) if seats[s] is None) + max(0, 3 - len(damage))


def _live(ask) -> bool:
    return ask.state == guildsocial.OPEN and ask.kind == guildsocial.KIND_DUNGEON


def watching(asks: list, calls: dict, answers: list, now) -> list:
    """The live asks a pug may be read for: open and old enough to call,
    already called, or holding a pug's yes (a filled ask too, so its pug is
    not withdrawn while the run waits for the realm's spacing). The bridge reads random bots only when
    this is not empty, in the level range of their doors."""
    pugged = {
        a.ask_id
        for a in answers
        if a.stance == guildsocial.PUG and a.state == guildsocial.YES
    }
    return [
        a
        for a in asks
        if a.state in guildsocial.LIVE_ASKS
        and a.kind == guildsocial.KIND_DUNGEON
        and (
            a.id in calls
            or a.id in pugged
            or (_live(a) and _minutes_since(a.created_at, now) >= LOOK_AFTER_MINUTES)
        )
    ]


def levels_to_read(asks: list, doors: dict) -> tuple | None:
    """(lowest, highest) level a pug for these asks could be, or None."""
    spans = [
        (min(d.finder_floor, d.floor), d.ceiling)
        for d in (doors.get(a.target) for a in asks)
        if d is not None
    ]
    if not spans:
        return None
    return min(s[0] for s in spans), max(s[1] for s in spans)


# --- who qualifies --------------------------------------------------------------


def why_not_pug(
    mate,
    seat: str,
    door,
    asker_level: int,
    faction: str,
    guild: str,
    entrances: dict,
    busy=frozenset(),
    family=frozenset(),
) -> str:
    """Why this random bot cannot answer for the seat, or ""."""
    member = mate.member
    why = guildrun.why_not(member, set(busy), set(), set(family))
    if why:
        return why
    if member.guild == guild:
        return "a guildmate, who answers in guild chat"
    if not faction or guildrun.faction_of([member]) != faction:
        return "the other side"
    if member.class_id == armory.DEATH_KNIGHT and not mate.first_quests_done:
        return DK_LOCKED
    if not guildsocial.can_take(member, seat):
        return "does not play the %s seat" % seat
    if not guildrun.carries(member, door):
        return "under the level of the dungeon's bosses"
    if not guildrun.fitting_doors([member.level], [door], faction):
        return "outside the door's band"
    if guildrun.kills_gray(member.level, door):
        return "would make the dungeon's mobs gray"
    if abs(int(member.level) - int(asker_level)) > guildrun.BAND_SPREAD:
        return "too far from the asker's level"
    if worth(mate, door, entrances) <= 0:
        return "busier than the run is worth"
    return ""


def worth(mate, door, entrances: dict) -> float:
    """What the run is worth to a pug: its level's experience, less what it
    is doing, and less the walk only if runs ever walk in again
    (guildsocial.worth: the finder carries the whole group, the pug too)."""
    return guildsocial.worth(mate, door, guildsocial.XP_BAND, entrances)


def silence(
    ask,
    seat: str,
    door,
    pugs: list,
    asker_level: int,
    faction: str,
    entrances: dict,
    busy=frozenset(),
    family=frozenset(),
) -> Silence:
    """Why no random bot of `pugs` answers this ask's seat: each one's
    why_not_pug, counted, every reason, the commonest first (the reasons are
    a short fixed set, so the line stays short)."""
    tally: dict = {}
    for m in pugs:
        why = why_not_pug(
            m, seat, door, asker_level, faction, ask.guild, entrances, busy, family
        )
        if why:
            tally[why] = tally.get(why, 0) + 1
    reasons = sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))
    return Silence(
        ask.id,
        ask.asker,
        seat,
        guildsocial.short_place(door.place),
        len(pugs),
        tuple(reasons),
    )


def best_pug(
    pugs: list,
    seat: str,
    door,
    asker_level: int,
    faction: str,
    guild: str,
    entrances: dict,
    busy=frozenset(),
    family=frozenset(),
):
    """The random bot that answers for the seat, or None: the most worth,
    then the shortest walk to the door, then the level nearest the asker's,
    then the name."""
    ranked = sorted(
        (
            (
                -worth(m, door, entrances),
                guildsocial.travel_cost(m, door, entrances),
                abs(int(m.member.level) - int(asker_level)),
                m.name,
                m,
            )
            for m in pugs
            if not why_not_pug(
                m, seat, door, asker_level, faction, guild, entrances, busy, family
            )
        ),
        key=lambda r: r[:4],
    )
    return ranked[0][4] if ranked else None


# --- the words ------------------------------------------------------------------


def _pick(options: tuple, *keys) -> str:
    seed = zlib.crc32("|".join(str(k) for k in keys).encode("utf-8"))
    return options[seed % len(options)]


def seats_words(seats) -> str:
    """("tank", "healer") -> "tank and healer"; ("healer", "dps", "dps") ->
    "healer and 2 dps"."""
    words = []
    for seat in dict.fromkeys(seats):
        n = sum(1 for s in seats if s == seat)
        words.append(seat if n == 1 else "%d %s" % (n, seat))
    return " and ".join(words)


_CALL = (
    "LF {seats} for {place}, {have}/5",
    "LF{n}M {place}, need {seats}. {have}/5",
    "{place}: LF {seats}, {have}/5 and ready to go",
    "Need {seats} for {place}, {have}/5, pst",
)
_ANSWER = {
    TANK: (
        "I can tank {place}, inv",
        "Tank here, inv me for {place}",
        "Saw your LF, I'll tank. Inv?",
    ),
    HEALER: (
        "I can heal {place}, inv",
        "Healer here, inv me for {place}",
        "Saw your LF, I'll heal. Inv?",
    ),
    DPS: (
        "I can dps {place}, inv",
        "Dps here, inv me for {place}",
        "Saw your LF, I'll dps. Inv?",
    ),
}


def call_line(asker: str, door, seats: tuple, empty: int | None = None) -> str:
    have = 5 - (len(seats) if empty is None else empty)
    template = _pick(_CALL, asker, door.keyword, ",".join(seats))
    return guildsocial._fit(
        template.format(
            seats=seats_words(seats),
            place=guildsocial.short_place(door.place),
            have=have,
            n=len(seats),
        ),
        255,
    )


def answer_line(pug: str, seat: str, door) -> str:
    template = _pick(_ANSWER[seat], pug, door.keyword)
    return guildsocial._fit(
        template.format(place=guildsocial.short_place(door.place)), 255
    )


# --- one pass ---------------------------------------------------------------------


def _answers_now(answers: list, social) -> list:
    """The answers as they stand after the social pass: its withdrawals out,
    its new yeses in (ids below zero, never written)."""
    gone = set(social.withdraw)
    out = [a for a in answers if a.id not in gone]
    for n, reply in enumerate(social.replies, start=1):
        out.append(
            guildsocial.Answer(
                id=-n,
                ask_id=reply.ask_id,
                member=reply.member,
                role=reply.role,
                stance=reply.stance,
                said=reply.said,
                state=guildsocial.YES,
            )
        )
    return out


def _closing(social) -> set:
    """Asks the social pass ends, fills or forms this pass."""
    out = {ask_id for ask_id, _a, _l in social.expire}
    out |= set(social.cancel) | set(social.filled)
    if social.form is not None:
        out.add(social.form.ask.id)
    return out


def _spoken(answers: list) -> set:
    return {
        a.member
        for a in answers
        if a.stance == guildsocial.PUG and a.state == guildsocial.YES
    }


def plan(
    social,
    asks: list,
    answers: list,
    calls: dict,
    free: dict,
    pugs: list,
    doors: dict,
    factions: dict,
    entrances: dict,
    now,
    busy=frozenset(),
    family=frozenset(),
) -> PugPass:
    """One pass, after the social layer's (`social`, a guildsocial.Pass).

    asks      Ask rows (the live ones); calls: ask id -> Call
    answers   Answer rows for them, the pugs' included
    free      name -> guildrun.Member for every member free now, the pug
              answerers included (the social pass's `free`)
    pugs      Mates for the random bots read this pass
    factions  guild -> its side
    """
    closing = _closing(social)
    current = _answers_now(answers, social)
    spoken = _spoken(current)
    by_ask: dict = {}
    for answer in current:
        by_ask.setdefault(answer.ask_id, []).append(answer)
    new_calls, joins, silences = [], [], []
    for ask in sorted(asks, key=lambda a: a.id):
        if not _live(ask) or ask.id in closing:
            continue
        door = doors.get(ask.target)
        asker = free.get(ask.asker)
        if door is None or asker is None:
            continue
        short = short_seats(ask, by_ask.get(ask.id, []), free, door)
        if not short:
            continue
        call = calls.get(ask.id)
        if call is None:
            if _minutes_since(ask.created_at, now) >= LOOK_AFTER_MINUTES:
                empty = empty_seats(ask, by_ask.get(ask.id, []), free, door)
                new_calls.append(
                    Call(
                        ask.id,
                        ask.asker,
                        short,
                        call_line(ask.asker, door, short, empty),
                    )
                )
            continue
        if _minutes_since(call.created_at, now) < ANSWER_AFTER_MINUTES:
            continue
        for seat in short[:PUGS_PER_ASK_PER_PASS]:
            open_pugs = [m for m in pugs if m.name not in spoken]
            faction = factions.get(ask.guild, "")
            pug = best_pug(
                open_pugs,
                seat,
                door,
                asker.level,
                faction,
                ask.guild,
                entrances,
                busy,
                family,
            )
            if pug is None:
                silences.append(
                    silence(
                        ask,
                        seat,
                        door,
                        open_pugs,
                        asker.level,
                        faction,
                        entrances,
                        busy,
                        family,
                    )
                )
                continue
            spoken.add(pug.name)
            joins.append(
                Join(
                    ask_id=ask.id,
                    member=pug.name,
                    role=seat,
                    said=answer_line(pug.name, seat, door),
                    asker=ask.asker,
                    told_guild="",
                )
            )
    return PugPass(calls=tuple(new_calls), joins=tuple(joins), silences=tuple(silences))


def pug_tail(pugs) -> str:
    """What the finder row adds for a run's pugs (mod-overseer's
    `finder-run ... pug <name>`): nothing when it has none."""
    return "".join(" pug %s" % name for name in pugs)


def factions(mates: list, guilds) -> dict:
    """guild -> its side, from its own members only (a pug's guild, if any,
    is not one of these)."""
    return {
        g: guildrun.faction_of([m.member for m in mates if m.member.guild == g])
        for g in guilds
    }


def pug_mates(rows: list, answers: list, busy, family) -> tuple:
    """(every random bot read as a Mate, the free ones holding a pug's yes,
    held name -> why for the others holding one). A pug in combat is waited
    out as a guildmate is (guildsocial.PASSING)."""
    holding = {
        a.member
        for a in answers
        if a.stance == guildsocial.PUG and a.state == guildsocial.YES
    }
    everyone, answered, held = [], [], {}
    for row in rows:
        mate = guildsocial.mate_from_row(row)
        if mate is None:
            continue
        everyone.append(mate)
        if mate.name not in holding:
            continue
        answered.append(mate)
        why = guildrun.why_not(mate.member, set(busy), set(), set(family))
        if why:
            held[mate.name] = why
    return everyone, answered, held
