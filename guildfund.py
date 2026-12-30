"""The guild funds its members' training, and gives the dues back once.

THE OPERATOR'S DECISION (2026-10-10): "Members keep gold for training first,
guild funds the rest", and "give some gold back to people who went broke with
dues". Measured on the dev realm that day at about 12:50 ET: 65 of Cave's 71
members and 63 of Bonkers' held under a gold, 1,569 class spells waited at
their trainers, Cave's guild bank held 155 gold and Bonkers' held none.

WHAT A GUILD OFFICER DOES. The guild master walks to a guild vault, takes gold
out through the game's own guild bank withdraw (`bank withdraw <copper>`, the
module's kind='guild' verb, which the core judges by the master's rank), and
posts it from a mailbox to each member that needs it, through the game's own
mail. Every copper that moves was earned and banked by the guild; nothing is
granted. Two kinds of letter:

  Dues refund         once per member, ever: the guild dues a member posted
                      (the command log's delivered `guilddues:` letters),
                      given back up to what it is short of its reserve, while
                      the bank holds it. The refunded members are the
                      `guildfund:refund:<guid>` letters in the command log,
                      keyed by guid so neither a restart nor a rename repeats
                      anybody.
  For your training   a member whose purse does not cover the class spells
                      its trainer would sell it now gets the difference, up to
                      MEMBER_DAILY_COPPER a day, the way a guild rank's daily
                      withdraw limit bounds what one member may take. The
                      guild spends at most DAILY_SHARE of its bank a day on it.

WHY THE MASTER AND NOT EACH MEMBER AT THE VAULT. The guild's ranks below
Officer carry no withdraw right and every rank but the master's a daily limit
of 0 (guild_rank on the dev realm, 2026-10-10: rights 67, BankMoneyPerDay 0),
and a member off the roster has no walk to a vault. The master's withdraw
needs neither, and a letter reaches a member wherever it is; the guild post
pass walks it to a mailbox to take the gold out (guildpost.py).

THE RESERVE (`reserve`) is the cost of the class spells trainable now plus a
gear budget (`gear_budget`). The guild dues leave it in a member's purse
(guildwork.dues_for), and a refund fills a member up to it.

PURE MODULE: rows in, a plan and sentences out. No MySQL and no clock.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

LOG_PREFIX = "guild fund:"
SOURCE = "guildfund"
WITHDRAW_SOURCE = SOURCE + ":withdraw"
TAB_SOURCE = SOURCE + ":buy-tab"
REFUND = "refund"
TRAIN = "train"
REAGENT = "reagent"
SUBJECTS = {
    REFUND: "Dues refund",
    TRAIN: "For your training",
    REAGENT: "For your reagents",
}
# The dues letters' source in the command log (guildwork.SOURCE).
DUES_SOURCE = "guilddues"

COPPER_PER_GOLD = 10_000
# Guild bank floor: above this reserve, approved raid seats are funded first
# at RAID_SEAT_DAILY_COPPER from DAILY_SHARE of the surplus (#2622).
BANK_RESERVE_COPPER = 100 * COPPER_PER_GOLD
# Tab 2 ("Raid Supplies", 500g in guildbank.TABS) is funded first for a guild
# with an approved raid roster while the bank keeps BANK_RESERVE_COPPER (#2622).
RAID_SUPPLIES_TAB = 2
RAID_SUPPLIES_TAB_COST = 500 * COPPER_PER_GOLD
# What one approved raid seat may be given in a day for cast spells + reagents.
RAID_SEAT_DAILY_COPPER = 100 * COPPER_PER_GOLD
# What one non-raid member may be given for training in a day: ten gold, the
# size of a guild rank's daily money limit for a member. Every class spell a
# level 30 character waits on costs under a gold, so this covers a member's
# whole list.
MEMBER_DAILY_COPPER = 10 * COPPER_PER_GOLD
# The share of the bank the guild spends on training in a day.
DAILY_SHARE = (1, 2)
# The live acceptance band for member class spell costs (#771).
TRAINING_PRIORITY_LEVELS = (25, 29)
# Below this a letter is not worth its 30 copper of postage.
MIN_LETTER_COPPER = 50 * 100
# A withdrawal under a gold waits for more letters.
MIN_WITHDRAW_COPPER = COPPER_PER_GOLD
# Letters the master posts in one pass.
LETTERS_PER_PASS = 12
# THE GEAR BUDGET: level cubed in copper, mod-playerbots' own measure of what a
# bot keeps for gear (NeedMoneyFor::gear): 10 silver at level 10, a gold and a
# half at 25, 21 gold at 60.
GEAR_LEVEL_CAP = 60


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def gold(copper) -> str:
    copper = _int(copper)
    g, rest = divmod(copper, COPPER_PER_GOLD)
    s = rest // 100
    if g:
        return "%dg %02ds" % (g, s) if s else "%dg" % g
    return "%ds" % s if s else "%dc" % copper


def gear_budget(level) -> int:
    level = min(max(_int(level), 0), GEAR_LEVEL_CAP)
    return level * level * level


def reserve(training_copper, level) -> int:
    """Copper a member keeps: its waiting class spells and a gear budget."""
    return max(0, _int(training_copper)) + gear_budget(level)


@dataclass(frozen=True)
class Member:
    """One guild member, as the bridge read it."""

    name: str
    guild: str
    level: int
    money: int
    training: int = 0  # copper of the class spells trainable now
    # characters.guid: what the ledger keys a member by, because a name can
    # change (the approved lineup renamed most of the guild) and a guid cannot.
    guid: int = 0
    # Copper of class spells this member's AI casts (None -> falls back to training).
    cast_training: int | None = None
    # Copper of missing vendored class reagents for known spells (#2622).
    reagents: int = 0

    @property
    def key(self) -> str:
        return str(self.guid) if self.guid else self.name

    @property
    def cast_cost(self) -> int:
        return max(
            0,
            _int(self.training if self.cast_training is None else self.cast_training),
        )

    @property
    def reserve(self) -> int:
        return reserve(self.training, self.level)


@dataclass(frozen=True)
class Letter:
    """One letter of the guild's gold from the master to one member."""

    master: str
    member: str
    copper: int
    kind: str
    dues_paid: int = 0
    money: int = 0
    reserve: int = 0
    # The member's ledger key (Member.key): its guid when the bridge read one.
    key: str = ""

    @property
    def command(self) -> str:
        return "send money:%d subject:%s" % (int(self.copper), SUBJECTS[self.kind])

    @property
    def source(self) -> str:
        return "%s:%s:%s" % (SOURCE, self.kind, self.key or self.member)

    @property
    def said(self) -> str:
        if self.kind == REFUND:
            return (
                "%s Dues refund: %s posts %s to %s (dues paid %s; it holds %s "
                "against a %s reserve)"
                % (
                    LOG_PREFIX,
                    self.master,
                    gold(self.copper),
                    self.member,
                    gold(self.dues_paid),
                    gold(self.money),
                    gold(self.reserve),
                )
            )
        if self.kind == REAGENT:
            return (
                "%s For your reagents: %s posts %s to %s (it holds %s; its "
                "missing class reagents cost %s)"
                % (
                    LOG_PREFIX,
                    self.master,
                    gold(self.copper),
                    self.member,
                    gold(self.money),
                    gold(self.reserve),
                )
            )
        return (
            "%s For your training: %s posts %s to %s (it holds %s; its "
            "trainer's spells cost %s)"
            % (
                LOG_PREFIX,
                self.master,
                gold(self.copper),
                self.member,
                gold(self.money),
                gold(self.reserve),
            )
        )


@dataclass(frozen=True)
class Ledger:
    """What the command log says the fund has done, for one master."""

    withdrawn: int = 0  # applied `bank withdraw` rows, all time
    posted: int = 0  # fund letters not refused, all time
    refunded: frozenset = frozenset()  # members with a refund letter
    given_today: dict = None  # member -> copper of training letters, 24 hours
    spent_today: int = 0  # all training letters, 24 hours

    @property
    def carried(self) -> int:
        """The fund's gold the master has withdrawn and not posted yet."""
        return max(0, self.withdrawn - self.posted)


def _letter_copper(command) -> int:
    words = str(command or "").split()
    if len(words) >= 2 and words[0] == "send" and words[1].startswith("money:"):
        return _int(words[1].split(":", 1)[1])
    return 0


def _withdrawn(row) -> int:
    """Copper an applied `bank withdraw` row of the fund took out; else 0."""
    words = str(row.get("command") or "").split()
    if str(row.get("status")) != "applied" or len(words) != 3:
        return 0
    return _int(words[2]) if words[:2] == ["bank", "withdraw"] else 0


def _tab_spent(row) -> int:
    """Copper an applied `bank buy-tab` row of the fund spent; else 0."""
    if str(row.get("status")) != "applied":
        return 0
    words = str(row.get("command") or "").split()
    if (
        len(words) == 3
        and words[:2] == ["bank", "buy-tab"]
        and words[2].startswith("tab:")
    ):
        if _int(words[2].split(":", 1)[1], -1) == RAID_SUPPLIES_TAB:
            return RAID_SUPPLIES_TAB_COST
    return 0


def _gold_left(row, copper) -> bool:
    """Whether a refused letter's own result shows `copper` leaving the purse.

    THE GOLD LEFT, SO THE LETTER IS IN THE POST. The module reads an offline
    receiver's new letter back with a synchronous SELECT, while the core
    commits the letter in an asynchronous transaction, so the row can say
    "the mail did not read back" after the money has gone. Measured on the dev
    realm: 14 of 1,809 `send` rows, 2 of them letters of gold (Becalin's 250
    gold of dues to Grug, 2026-09-23: purse 19411739 -> 16911709). A letter
    like that counts as posted, or the next pass posts it again.
    """
    result = row.get("result")
    if isinstance(result, (bytes, str)):
        try:
            result = json.loads(result)
        except ValueError:
            return False
    if not isinstance(result, dict) or _int(copper) <= 0:
        return False
    before = _int(result.get("money_before"), -1)
    after = _int(result.get("money_after"), -1)
    return before >= 0 and after >= 0 and before - after >= _int(copper)


def _letter_kind(row) -> tuple:
    """(kind, member) of a fund letter the world did not refuse, or whose gold
    left the purse anyway (`_gold_left`); else None."""
    parts = str(row.get("source") or "").split(":", 2)
    if len(parts) != 3 or parts[0] != SOURCE:
        return None
    if str(row.get("status")) == "error" and not _gold_left(
        row, _letter_copper(row.get("command"))
    ):
        return None
    return parts[1], parts[2]


def ledger(rows, master) -> Ledger:
    """The fund's ledger for this master over the command log's rows.

    `rows` carry target_name, target_arg, command, source, status and age
    (minutes). A withdrawal counts once applied; a letter counts unless the
    world refused it ('error').
    """
    withdrawn = posted = spent = 0
    refunded, given = set(), {}
    mine = [r for r in rows or () if str(r.get("target_name") or "") == master]
    for row in mine:
        if str(row.get("source") or "") == WITHDRAW_SOURCE:
            withdrawn += _withdrawn(row)
            continue
        if str(row.get("source") or "") == TAB_SOURCE:
            posted += _tab_spent(row)
            continue
        letter = _letter_kind(row)
        if letter is None:
            continue
        kind, member = letter
        copper = _letter_copper(row.get("command"))
        posted += copper
        if kind == REFUND:
            refunded.add(member)
        elif kind in (TRAIN, REAGENT) and _int(row.get("age"), 99999) < 24 * 60:
            given[member] = given.get(member, 0) + copper
            spent += copper
    return Ledger(withdrawn, posted, frozenset(refunded), given, spent)


def dues_paid(rows, renames=None) -> dict:
    """member -> copper of guild dues it posted, under the name it has now.

    `rows` are the command log's dues letters (target_name, source, status,
    result); a delivered letter counts, and so does a refused one whose gold
    left the purse (`_gold_left`). `renames` maps a name a letter was posted
    under to the character's name now (the approved lineup renamed most of the
    guild after the dues were taken).
    """
    renames = renames or {}
    out = {}
    for row in rows or ():
        source = str(row.get("source") or "")
        if not source.startswith(DUES_SOURCE + ":"):
            continue
        copper = _int(source.rsplit(":", 1)[1])
        status = str(row.get("status"))
        if status != "delivered" and not (
            status == "error" and _gold_left(row, copper)
        ):
            continue
        name = str(row.get("target_name") or "")
        name = renames.get(name, name)
        if name and copper > 0:
            out[name] = out.get(name, 0) + copper
    return out


@dataclass(frozen=True)
class Plan:
    """One guild's fund this pass: the letters, and what to withdraw for them."""

    letters: tuple = ()
    withdraw: int = 0
    notes: tuple = ()
    shortfall: int = 0
    buy_tab: int | None = None
    tab_copper: int = 0

    @property
    def total(self) -> int:
        return sum(x.copper for x in self.letters) + self.tab_copper


def daily_budget(bank) -> int:
    num, den = DAILY_SHARE
    return max(0, _int(bank)) * num // den


def _refunds(master, pool, book, paid, purse) -> tuple:
    """(letters, notes, purse left, shortfall): once each, up to the dues paid
    and what the member is short of its reserve, while the purse holds it."""
    letters, notes = [], []
    shortfall = 0
    for m in sorted(pool, key=lambda m: (m.money - m.reserve, m.name)):
        dues = _int(paid.get(m.name))
        if dues <= 0 or m.key in book.refunded or m.name in book.refunded:
            continue
        needed = min(dues, m.reserve - m.money)
        if m.reserve <= m.money:
            notes.append(
                "%s paid %s of dues and holds its %s reserve; no refund"
                % (m.name, gold(dues), gold(m.reserve))
            )
        elif needed < MIN_LETTER_COPPER:
            notes.append(
                "%s is %s short of its reserve, under the %s a letter is worth"
                % (m.name, gold(m.reserve - m.money), gold(MIN_LETTER_COPPER))
            )
        elif purse < MIN_LETTER_COPPER:
            shortfall += needed
        else:
            copper = min(needed, purse)
            purse -= copper
            letters.append(
                Letter(master, m.name, copper, REFUND, dues, m.money, m.reserve, m.key)
            )
            if copper < needed:
                shortfall += needed - copper
    return letters, notes, purse, shortfall


def _used_today(m: Member, given: dict) -> int:
    # The ledger may hold a member under its guid, its name, or both
    # (a letter posted before the guid was read): count each once.
    used = given.get(m.key, 0)
    if m.name != m.key:
        used += given.get(m.name, 0)
    return used


def _raid_training(master, seats, given, skip, budget) -> tuple:
    """Approved raid seats' castable class spells, up to RAID_SEAT_DAILY_COPPER."""
    letters, notes = [], []
    shortfall = 0
    planned_money: dict[str, int] = {}
    for m in sorted(
        seats,
        key=lambda m: (m.cast_cost - m.money, -m.level, m.name),
    ):
        short = m.cast_cost - m.money
        if m.name in skip or short <= 0:
            continue
        room = RAID_SEAT_DAILY_COPPER - _used_today(m, given)
        if room < MIN_LETTER_COPPER:
            notes.append(
                "%s has had today's %s for raid training"
                % (m.name, gold(RAID_SEAT_DAILY_COPPER))
            )
            continue
        needed = min(short, room)
        if needed < MIN_LETTER_COPPER:
            continue
        if budget < MIN_LETTER_COPPER:
            shortfall += needed
        else:
            copper = min(needed, budget)
            budget -= copper
            given[m.key] = given.get(m.key, 0) + copper
            planned_money[m.name] = planned_money.get(m.name, 0) + copper
            letters.append(
                Letter(master, m.name, copper, TRAIN, 0, m.money, m.cast_cost, m.key)
            )
            if copper < needed:
                shortfall += needed - copper
    return letters, notes, budget, shortfall, planned_money


def _raid_reagents(master, seats, given, planned_money, skip, budget) -> tuple:
    """Approved raid seats' missing vendored class reagents, after cast spells."""
    letters, notes = [], []
    shortfall = 0
    candidates = []
    for m in seats:
        if m.name in skip or _int(m.reagents) <= 0:
            continue
        effective_money = m.money + planned_money.get(m.name, 0)
        reagent_purse = max(0, effective_money - m.cast_cost)
        short = _int(m.reagents) - reagent_purse
        if short > 0:
            candidates.append((short, -m.level, m.name, m))
    for short, _neg_lvl, _name, m in sorted(candidates):
        room = RAID_SEAT_DAILY_COPPER - _used_today(m, given)
        if room < MIN_LETTER_COPPER:
            continue
        needed = min(short, room)
        if needed < MIN_LETTER_COPPER:
            continue
        if budget < MIN_LETTER_COPPER:
            shortfall += needed
        else:
            copper = min(needed, budget)
            budget -= copper
            given[m.key] = given.get(m.key, 0) + copper
            letters.append(
                Letter(
                    master, m.name, copper, REAGENT, 0, m.money, _int(m.reagents), m.key
                )
            )
            if copper < needed:
                shortfall += needed - copper
    return letters, notes, budget, shortfall


def _training(master, pool, book, skip, budget) -> tuple:
    """(letters, notes, shortfall): the difference to the trainer's price,
    a day's limit a member, the budget in all.

    The 25-29 band leads while the fund is limited: its class spell median is
    the live target in #771. Within each band, smaller gaps go first so the
    allowance can clear more members before it runs out.
    """
    letters, notes = [], []
    shortfall = 0
    given = dict(book.given_today or {})
    first, last = TRAINING_PRIORITY_LEVELS
    for m in sorted(
        pool,
        key=lambda m: (
            not first <= m.level <= last,
            m.training - m.money,
            -m.level,
            m.name,
        ),
    ):
        short = m.training - m.money
        if m.name in skip or short <= 0:
            continue
        used = _used_today(m, given)
        room = MEMBER_DAILY_COPPER - used
        if room < MIN_LETTER_COPPER:
            notes.append(
                "%s has had today's %s for training"
                % (m.name, gold(MEMBER_DAILY_COPPER))
            )
            continue
        needed = min(short, room)
        if needed < MIN_LETTER_COPPER:
            continue
        if budget < MIN_LETTER_COPPER:
            shortfall += needed
        else:
            copper = min(needed, budget)
            budget -= copper
            letters.append(
                Letter(master, m.name, copper, TRAIN, 0, m.money, m.training, m.key)
            )
            if copper < needed:
                shortfall += needed - copper
    return letters, notes, shortfall


def plan(
    master,
    members,
    bank,
    book,
    paid,
    roster=frozenset(),
    raid_seats=frozenset(),
    purchased_tabs: int | None = None,
) -> Plan:
    """Raid Supplies tab 2 first (for raid guilds above reserve), then refunds,
    then approved raid seats (cast spells, then reagents) above
    BANK_RESERVE_COPPER, then other members' training, inside the bank.

    `members` are Member rows of the master's guild; `bank` the guild bank's
    money; `book` the master's Ledger; `paid` dues_paid's map. `roster` names
    the family, whose own passes fund it. `raid_seats` names the guild's
    approved raid seats (raidteams.seat_names). `purchased_tabs` is the guild's
    current purchased tab count; when it equals RAID_SUPPLIES_TAB (2) for a
    guild with a raid roster and bank + carried keeps BANK_RESERVE_COPPER after
    paying RAID_SUPPLIES_TAB_COST, the tab is funded before any letter.
    """
    roster = {str(n) for n in roster or ()}
    raid_set = {str(n) for n in raid_seats or ()}
    bank_copper = max(0, _int(bank))
    available = bank_copper + book.carried
    buy_tab: int | None = None
    tab_copper = 0
    if (
        raid_set
        and purchased_tabs == RAID_SUPPLIES_TAB
        and available >= RAID_SUPPLIES_TAB_COST + BANK_RESERVE_COPPER
    ):
        buy_tab = RAID_SUPPLIES_TAB
        tab_copper = RAID_SUPPLIES_TAB_COST
        available -= tab_copper
    pool = [m for m in members or () if m.name != master and m.name not in roster]
    refunds, notes, purse, refund_shortfall = _refunds(
        master, pool, book, paid, available
    )
    refunded_names = {x.member for x in refunds}
    raid_train, raid_reagent = [], []
    raid_notes = []
    raid_shortfall = 0
    seat_spent = 0
    use_raid_tier = bool(raid_set) and purse > BANK_RESERVE_COPPER
    if use_raid_tier:
        above_reserve = max(0, purse - BANK_RESERVE_COPPER)
        seat_budget = max(
            0, min(above_reserve, daily_budget(above_reserve) - book.spent_today)
        )
        seats = [m for m in pool if m.name in raid_set]
        given = dict(book.given_today or {})
        raid_train, rn1, seat_budget, rs1, planned_money = _raid_training(
            master, seats, given, refunded_names, seat_budget
        )
        raid_reagent, rn2, seat_budget, rs2 = _raid_reagents(
            master, seats, given, planned_money, refunded_names, seat_budget
        )
        raid_notes = rn1 + rn2
        raid_shortfall = rs1 + rs2
        seat_spent = sum(x.copper for x in raid_train) + sum(
            x.copper for x in raid_reagent
        )
    other_pool = [m for m in pool if m.name not in raid_set] if use_raid_tier else pool
    purse_left = max(0, purse - seat_spent)
    budget = max(
        0, min(purse_left, daily_budget(purse) - book.spent_today - seat_spent)
    )
    training, more, train_shortfall = _training(
        master, other_pool, book, refunded_names, budget
    )
    letters = refunds + raid_train + raid_reagent + training
    total = tab_copper + sum(x.copper for x in letters)
    withdraw = min(max(0, total - book.carried), bank_copper)
    if withdraw < MIN_WITHDRAW_COPPER:
        withdraw = 0
    shortfall = refund_shortfall + raid_shortfall + train_shortfall
    return Plan(
        tuple(letters),
        withdraw,
        tuple(notes + raid_notes + more),
        shortfall,
        buy_tab=buy_tab,
        tab_copper=tab_copper,
    )


def postable(plan_, carried, limit=LETTERS_PER_PASS) -> tuple:
    """The letters the master can post now from the fund gold it carries
    above any reserved tab price, refunds first, in the plan's order."""
    tab_reserve = _int(getattr(plan_, "tab_copper", 0))
    out, left = [], max(0, _int(carried) - tab_reserve)
    for letter in plan_.letters:
        if len(out) >= limit:
            break
        if letter.copper <= left:
            out.append(letter)
            left -= letter.copper
    return tuple(out)


def pass_line(guild, bank, carried, plan_, refunded) -> str:
    """The fund pass's one line for the log."""
    kinds = [x.kind for x in plan_.letters]
    short = (
        "; shortfall %s" % gold(plan_.shortfall)
        if getattr(plan_, "shortfall", 0) > 0
        else ""
    )
    reagents = kinds.count(REAGENT)
    reagent_part = ", %d reagent letter(s)" % reagents if reagents else ""
    tab_part = (
        "; tab %d (%s) first" % (plan_.buy_tab, gold(plan_.tab_copper))
        if getattr(plan_, "buy_tab", None) is not None
        else ""
    )
    return (
        "%s %s: the bank holds %s, the master carries %s of it; %d refund(s) and "
        "%d training letter(s)%s planned for %s, %s to withdraw; %d member(s) "
        "refunded so far%s%s"
        % (
            LOG_PREFIX,
            guild or "?",
            gold(bank),
            gold(carried),
            kinds.count(REFUND),
            kinds.count(TRAIN),
            reagent_part,
            gold(plan_.total),
            gold(plan_.withdraw),
            len(refunded),
            tab_part,
            short,
        )
    )


def members_from_rows(rows, guild, dues, cast_dues=None, reagent_costs=None) -> list:
    """Member rows out of the bridge's guild rows and classtrain.due's map
    (name -> a Due, whose `copper` is the training due). `cast_dues` carries
    the castable class spells (`casts_only=True`) and `reagent_costs` the
    missing vendored class reagent copper per member."""
    out = []
    for r in rows or ():
        name = str(r.get("name") or "")
        if name:
            due = (dues or {}).get(name)
            cast_due = (cast_dues or {}).get(name) if cast_dues is not None else None
            cast_copper = (
                _int(getattr(cast_due, "copper", 0))
                if cast_dues is not None and name in cast_dues
                else None
            )
            out.append(
                Member(
                    name,
                    guild,
                    _int(r.get("level")),
                    _int(r.get("money")),
                    _int(getattr(due, "copper", 0)),
                    _int(r.get("guid")),
                    cast_copper,
                    _int((reagent_costs or {}).get(name, 0)),
                )
            )
    return out


def withdraw_open(rows) -> bool:
    """Whether a fund withdrawal is still waiting for the world's answer."""
    return any(
        str(r.get("source")) == WITHDRAW_SOURCE
        and str(r.get("status")) in ("pending", "claimed", "verifying")
        for r in rows or ()
    )


def tab_open(rows) -> bool:
    """Whether a fund tab purchase is still waiting for the world's answer."""
    return any(
        str(r.get("source")) == TAB_SOURCE
        and str(r.get("status")) in ("pending", "claimed", "verifying")
        for r in rows or ()
    )


def withdraw_command(copper) -> str:
    """The master's guild bank withdrawal, the module's kind='guild' verb."""
    return "bank withdraw %d" % int(copper)


def buy_tab_command(tab_id: int) -> str:
    """The master's guild bank tab purchase, the module's kind='guild' verb."""
    return "bank buy-tab tab:%d" % int(tab_id)


def hold_back(rows, carried_by_master) -> list:
    """The guild bank pass's money rows with the fund's carried gold taken out
    of each master's purse, so it is not deposited back before it is posted."""
    out = []
    for row in rows or ():
        row = dict(row)
        held = _int((carried_by_master or {}).get(str(row.get("name") or "")))
        if held:
            row["money"] = max(0, _int(row.get("money")) - held)
        out.append(row)
    return out
