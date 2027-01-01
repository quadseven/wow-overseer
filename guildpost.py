"""A guild bot's own post: the letters with items or gold, taken out at a mailbox (#625).

WHY THIS EXISTS. Measured on wow-dev 2026-10-05: 293 letters carrying items,
sent from one guildmate to another, sat unopened (Bonkers 210 of them since
2026-09-30, Cave 100). The gear route posts upgrades, the corps posts bags and
cloth, the dues and supply passes post materials, and only two kinds of
receiver ever collected: a roster family (its own mail pass) and a designated
crafter with a recipe letter (crafters.py). Every other guildmate's post
stayed in the box, so a bag or an upgrade sent to it was never worn.

WHAT A PLAYER DOES. Walks to a mailbox now and then and takes out what was
sent. So a guild member off the roster with letters waiting is walked to the
nearest mailbox by the module's own `walk-to-mailbox` row
(quadseven/mod-overseer#570) and takes each attachment out with `take-item`,
the same two rows the crafter pickup writes. Never a give, never a GM command.
What it does with the item afterwards is its own AI's and the other passes'
business: a bag is worn by the bag hand-over, gear by the playerbot's equip.

AND THROWS THE EMPTY LETTERS AWAY (#4710). The game takes no letter past one
hundred in one mailbox and keeps a letter whose item was taken out, so the
visit also deletes the letters `mailrun.empty_deletes` names: delivered, no
item, no gold, no cash on delivery.

BOUNDED, like every guild pass: WALKS_PER_PASS receivers a pass, a raid seat
that would put a letter's piece on first and then the ones with the most letters
waiting, TAKES_PER_VISIT takes each, never more than the free bag slots, for a raid seat only those above eight unless it waits for
the piece (SEAT_KEEPS_FREE), never a letter still inside its delivery delay or one
carrying cash on delivery.

PURE MODULE: rows in, a plan and sentences out. No MySQL and no clock.
"""

from __future__ import annotations

from dataclasses import dataclass

import guildroute
import mailrun

LOG_PREFIX = "guild post:"
WALK_SOURCE = "guildpostwalk"
# THE HOLD IS REMEMBERED (#2764). The module refuses a walk "character is held
# by another verb" while another verb holds the character; the post pass
# forgot the refusal at once and asked again every pass (37 refusals of one
# member in a day, no walk served). The hold lapses in about 11.5 minutes
# (classquest.HELD_BACKOFF_MINUTES is 12), so a held receiver is left alone
# that long.
HELD_WORDS = "character is held by another verb"
HELD_BACKOFF_SECONDS = 12 * 60


def is_held(said) -> bool:
    """Whether the module's answer to a mailbox walk was the hold."""
    return HELD_WORDS in str(said or "")


# A DEATH ON THE ROAD IS REMEMBERED UNTIL THE MEMBER IS STRONGER (#2152). The
# module ends a mailbox walk "died on the way to the mailbox" when the member
# dies between where it stands and the box, and the pass forgot it and walked
# the same road again next cycle. A player who died on a road does not walk it
# again until something changed, so the receiver is left alone until its level
# differs from the level it died at, and at the longest for DIED_HOLD_SECONDS
# (a level-capped member gains no level, so the level alone would bar it for
# ever, as deathloop.AVOID_SECONDS says for a zone).
DIED_WORDS = "died on the way to the mailbox"
DIED_HOLD_SECONDS = 24 * 3600


def is_died(said) -> bool:
    """Whether the module's answer to a mailbox walk was a death on the road."""
    return DIED_WORDS in str(said or "")


def died_names(struck, levels, now) -> frozenset:
    """The receivers still held for a death on the road.

    `struck` maps a name to (its level when it died or None when unread, the
    time the hold ends); `levels` maps a name to its level now. A hold ends at
    its time, or when the member's level now differs from the level it died at:
    a member whose level is unread now keeps its hold until the time."""
    out = set()
    for name, (level, until) in (struck or {}).items():
        if until <= now:
            continue
        now_level = (levels or {}).get(name)
        if level is not None and now_level is not None and now_level != level:
            continue
        out.add(name)
    return frozenset(out)


def died_memo(entry, offset) -> list:
    """A hold after a death as the memo store keeps it, its end as wall time.

    `offset` is wall time minus monotonic time now: the hold is a day long and
    the monotonic clock starts over with every bridge process."""
    level, until = entry
    return [level, float(until) + offset]


def died_from_memo(value, offset) -> tuple:
    """The hold `died_memo` stored, back in monotonic time."""
    level, until = value
    return (None if level is None else int(level), float(until) - offset)


def died_since(entry) -> float:
    """When the hold began."""
    return float(entry[1]) - DIED_HOLD_SECONDS


# A TAKE REFUSED FOR ROOM IS REMEMBERED TOO (#2971). A member whose bags are
# full is refused "no room in the bags" by every take row; the pass broke out
# of the visit and, with no backoff, walked the same member again next pass
# (15 refusals of one member in a day). Bags do not empty on their own in a
# few minutes, so the receiver is left alone for this long, and the bag pass
# is the one that makes the room.
NO_ROOM_WORDS = "no room in the bags"
NO_ROOM_BACKOFF_SECONDS = 30 * 60


def take_backoff(detail) -> float:
    """Seconds to leave a receiver alone after a refused take, 0 for none."""
    if NO_ROOM_WORDS in str(detail or ""):
        return NO_ROOM_BACKOFF_SECONDS
    return 0.0


TAKE_SOURCE = "guildposttake"
CLEAR_SOURCE = "guildpostclear"

WALKS_PER_PASS = 3
TAKES_PER_VISIT = 6

# A seat of the forty keeps this many places free for the raid's loot (#3731):
# it takes a parcel only into a place above them. What it waits for (`needed`),
# a letter in its last three days and gold are taken as by everybody else, and
# so is all of a box near the hundred letters the game stops at.
SEAT_KEEPS_FREE = 8
LAST_DAYS_SECONDS = 3 * 86400
FULL_BOX = 80


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Letter:
    """One attachment in one letter to one guild member."""

    receiver: str
    mail_id: int
    item_guid: int
    name: str
    ready: bool = True
    # Copper on a letter of gold (item_guid 0), taken with `take-money`.
    money: int = 0
    # Until the game returns or deletes the letter; None when unread.
    seconds_left: int | None = None

    @property
    def runs_out(self) -> bool:
        return self.seconds_left is not None and self.seconds_left <= LAST_DAYS_SECONDS


def letter_from_row(row) -> Letter | None:
    """A Letter from one mail row, or None for a row that cannot be read.

    `ready` is False for a letter still inside its delivery delay or carrying
    cash on delivery; neither is ever taken from.
    """
    try:
        receiver = str(row["receiver"]).strip()
        mail_id = int(row["mail_id"])
        item_guid = int(row["item_guid"])
    except (KeyError, TypeError, ValueError):
        return None
    money = _int(row.get("money"))
    # A LETTER OF GOLD (2026-10-10): a row with no attachment and money on it
    # is the gold itself, taken out with `take-money` (the guild fund's
    # training letters and dues refunds, guildfund.py).
    if not receiver or mail_id <= 0 or item_guid < 0 or (item_guid == 0 and money <= 0):
        return None
    ready = bool(_int(row.get("delivered"), 1)) and _int(row.get("cod")) == 0
    if item_guid == 0:
        return Letter(receiver, mail_id, 0, "%d copper" % money, ready, money)
    name = str(row.get("name") or "item %d" % item_guid)
    left = row.get("seconds_left")
    left = None if left is None else _int(left)
    return Letter(receiver, mail_id, item_guid, name, ready, seconds_left=left)


@dataclass(frozen=True)
class Take:
    """One attachment to take out of one letter."""

    receiver: str
    mail_id: int
    item_guid: int
    name: str

    @property
    def command(self) -> str:
        if not self.item_guid:
            return "%s mail:%d" % (mailrun.TAKE_MONEY, self.mail_id)
        return "%s mail:%d item:%d" % (mailrun.TAKE_ITEM, self.mail_id, self.item_guid)


@dataclass(frozen=True)
class Visit:
    """One guild member walked to a mailbox to take out its post."""

    receiver: str
    takes: tuple
    waiting: int = 0
    empty: int = 0

    def walk_command(self, cap=guildroute.MAIL_RUN_YARDS) -> str:
        return guildroute.mailbox_walk_command(cap)

    @property
    def said(self) -> str:
        if not self.takes:
            return "%s %s walks to a mailbox to throw %d empty letter(s) away" % (
                LOG_PREFIX,
                self.receiver,
                self.empty,
            )
        return "%s %s walks to a mailbox to take out %s (%d letter(s) waiting)" % (
            LOG_PREFIX,
            self.receiver,
            ", ".join(t.name for t in self.takes),
            self.waiting,
        )


def _waiting_by_receiver(letters, roster) -> dict:
    """receiver -> its ready letters, a roster member's left to its family.

    `roster` is the family names whose own mail pass collects; a member sitting
    out to craft is taken out of it by `visits` (see there).
    """
    out: dict = {}
    for letter in letters or ():
        if letter.receiver not in roster and letter.ready:
            out.setdefault(letter.receiver, []).append(letter)
    return out


def _seat_items(items, room, needed) -> list:
    """The parcels a raid seat takes with `room` free places, in order: what it
    waits for, what runs out, then others while SEAT_KEEPS_FREE stay free (all
    of them out of a full box)."""
    waits = [x for x in items if x.item_guid in needed]
    ends = [x for x in items if x.item_guid not in needed and x.runs_out]
    others = [x for x in items if x.item_guid not in needed and not x.runs_out]
    first = waits + ends
    if room < 0 or len(items) >= FULL_BOX:
        return first + others
    return first + others[: max(0, room - SEAT_KEEPS_FREE - len(first))]


def _visit_for(receiver, waiting, online, busy, free_slots, seats, needed, empty=0):
    """(Visit or None, note) for one receiver with letters waiting."""
    if receiver not in online:
        return None, ""
    if receiver in busy:
        return None, "%s is already on a walk" % receiver
    room = _int(free_slots.get(receiver), -1)
    limit = TAKES_PER_VISIT if room < 0 else min(TAKES_PER_VISIT, room)
    # GOLD FIRST, AND IT NEEDS NO BAG SLOT (mailrun's own order): a member
    # with full bags still takes the gold the guild posted it.
    gold = sorted((x for x in waiting if not x.item_guid), key=lambda x: x.mail_id)
    items = sorted(
        (x for x in waiting if x.item_guid), key=lambda x: (x.mail_id, x.item_guid)
    )
    if receiver in seats:
        items = _seat_items(items, room, needed)
    chosen = (
        gold[:TAKES_PER_VISIT]
        + items[: max(0, min(limit, TAKES_PER_VISIT - len(gold)))]
    )
    # A NEARLY FULL BOX IS EMPTIED WITHOUT A FREE PLACE (#4710): the empty
    # letters count toward the hundred too, and throwing them away, which every
    # visit does (bridge._delete_empty_letters), needs no room in the bags.
    if not chosen and empty and len(waiting) + empty >= FULL_BOX:
        return Visit(receiver, (), len(waiting), empty), ""
    if not chosen and room > 0:
        return None, "%s leaves %d letter(s) and keeps its bag slots" % (
            receiver,
            len(waiting),
        )
    if not chosen:
        return None, "%s has %d letter(s) and no free bag slot" % (
            receiver,
            len(waiting),
        )
    takes = tuple(Take(x.receiver, x.mail_id, x.item_guid, x.name) for x in chosen)
    return Visit(receiver, takes, len(waiting), empty), ""


def visits(
    letters,
    online,
    busy=frozenset(),
    free_slots=None,
    roster=frozenset(),
    sitting_out=frozenset(),
    held=frozenset(),
    died=frozenset(),
    seats=frozenset(),
    needed=frozenset(),
    flying=frozenset(),
    empties=None,
):
    """(visits, notes): which guild members walk to take out their post.

    `online` holds the names standing in the world now; `busy` the names
    another guild pass has on a walk; `roster` the family members, whose own
    mail pass collects. `free_slots` maps a name to its free bag slots, -1 or
    absent when unread (then TAKES_PER_VISIT stands).

    `sitting_out` holds the family members the caller found free to walk: out
    of their family's campaign to craft (standin.py), so the family's own mail
    pass, which collects only when the family stands at a mailbox, never
    reaches them. They are walked like any guildmate. A name here that is not
    on the roster changes nothing.

    `held` holds the names whose last walk was refused as held by another
    verb, lately enough that the hold has not lapsed (is_held); they wait.

    `died` holds the names whose last walk ended in a death on the road and who
    are no stronger since (died_names); they wait too, and are not walked the
    same road again (#2152).

    `seats` holds the raid seats, which keep SEAT_KEEPS_FREE places free, and
    `needed` the item guids a seat waits for (bridge._post_needed).

    `flying` holds the names on a flight path, whom the module refuses every
    walk: they wait and take none of the pass's walks.

    `empties` maps a name to the letters in its box that carry nothing. They
    count toward a nearly full box, and a box nearly full of them alone is
    visited as well (#4710).
    """
    free_slots = free_slots or {}
    empties = empties or {}
    online, busy = set(online or ()), set(busy or ())
    by_receiver = _waiting_by_receiver(
        letters, set(roster or ()) - set(sitting_out or ())
    )
    for name, count in empties.items():
        if count >= FULL_BOX and name not in set(roster or ()) - set(sitting_out or ()):
            by_receiver.setdefault(name, [])
    # A MEMBER SITTING OUT TO CRAFT GOES FIRST. WALKS_PER_PASS is 3 and the
    # order was most letters first, so the master tailor with one letter of
    # cloth from the crew stood behind 23 guildmates (93 letters on wow-dev,
    # 2026-10-06) and his 20 Linen Cloth sat unclaimed for hours.
    crafters = set(sitting_out or ())
    # THEN A SEAT THAT WOULD PUT A PIECE ON (#3731). A drop won with full bags
    # comes by letter, and in the order above the upgrades of seats with a few
    # letters lay behind the full boxes of others. Only a box near the game's
    # limit goes before them: past a hundred letters nothing more arrives.
    waits_for = {
        n
        for n in set(seats) & set(by_receiver)
        if _int(free_slots.get(n), -1) > 0
        and any(x.item_guid in needed for x in by_receiver[n])
    }
    order = sorted(
        by_receiver,
        key=lambda n: (
            n not in crafters,
            len(by_receiver[n]) + empties.get(n, 0) < FULL_BOX,
            n not in waits_for,
            -len(by_receiver[n]),
            n,
        ),
    )
    out, notes = [], []
    for receiver in order:
        if len(out) >= WALKS_PER_PASS:
            notes.append("%s waits: %d walks this pass" % (receiver, WALKS_PER_PASS))
            continue
        if receiver in died and receiver in online:
            notes.append("%s waits: died on the way to the mailbox" % receiver)
            continue
        if receiver in held and receiver in online:
            notes.append("%s waits: held by another verb" % receiver)
            continue
        if receiver in flying and receiver in online:
            notes.append("%s waits: on a flight path" % receiver)
            continue
        visit, note = _visit_for(
            receiver,
            by_receiver[receiver],
            online,
            busy,
            free_slots,
            seats,
            needed,
            empties.get(receiver, 0),
        )
        if visit is not None:
            out.append(visit)
        elif note:
            notes.append(note)
    return out, notes


def walk_refusal(name: str, walker, cap=guildroute.MAIL_RUN_YARDS) -> str:
    """Why this member is not walked to a mailbox now, "" when it can be.

    The gear route's own refusals (`guildroute.cannot_walk`) at the cap this
    pass walks (`guildroute.walk_cap`), and only a bot the module's walk row
    can move.
    """
    why = guildroute.cannot_walk(walker, name, cap)
    if not why and walker is not None and not walker.by_row:
        why = "%s cannot be walked by the mailbox walk row" % name
    return "%s waits: %s" % (name, why) if why else ""
