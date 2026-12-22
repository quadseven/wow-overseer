"""Who has more gold than they need, and how much of it goes to the guild.

DEPOSIT ONLY (mod-overseer#437, infra#2831). Withdrawals need the guild's own
per-rank permission read (`guild_bank_right`) done on THIS side before an aim
is even written, so the module never asks the core to do something the
guild's own rank rules would refuse - that is a separate, harder feature and
is not attempted here. Deposit has no such rank gate: the core's own
`Guild::HandleMemberDepositMoney` performs no rank check at all, only a
bank-full ceiling, so any member may deposit and the only question this
module has to answer is how much of their own purse is actually spare.

THE RULE IS DELIBERATELY SIMPLE FOR A FIRST SLICE: leave every character a
fixed float, deposit whatever sits above it. No per-character judgement about
upcoming trainer costs, repair bills or auction listings - those are exactly
the kind of "surplus" question `disposition.py` answers for items, and a gold
version of that same judgement is future work, not this slice.

ITEM DEPOSIT (mod-overseer, infra#3647): MECHANISM HERE, POLICY IN bank.py.

UPDATE (#233): the policy the next paragraphs say was left for a follow-up
now exists. bank.py's keeper rule decides which carried stacks are stored,
sends the tradable ones here through `format_item_deposit`, and
`_guild_bank_once` queues them from the vault. The guild on the dev realm
has since bought tab 0 and its family ranks carry the deposit-item right,
so the blockers below are the ones `bank.storage_from` checks before it
offers the guild anything.

`format_item_deposit` below produces the exact `bank deposit-item
guid:<n>`/`entry:<n>` command text `GuildVerb::BankDepositItem` parses
(overseer_decisions.cpp) and `DoGuild` executes against the real,
verified-at-the-pinned-SHA `Guild::SwapItemsWithInventory` API
(mod_overseer.cpp). It is deliberately NOT wired into an automatic pass the
way `plan_deposits`/`_guild_bank_once` are for gold: deciding WHICH items a
character should give up - crafted potions above some held count, spare
ore, whatever the profession-supply-chain work landing this session
actually produces - needs real measured inventory data this session had no
way to read (no live pymysql connection, same constraint `guildbank.py`'s
own money-deposit design doc already ran into for the API itself). Inventing
a threshold with no data to check it against is exactly the failure mode
this project's own history warns about, so that policy is left for a
follow-up once real holdings can be read, not guessed here. This function
exists so that follow-up (or an operator, by hand) has a correct command to
enqueue through the same `_insert_guild` path `_guild_bank_once` already
uses for gold - it does not decide anything on its own.

WHY AN ITEM DEPOSIT STILL CANNOT LAND, AND WHAT THAT COSTS THIS MODULE
(infra#3713). An item deposit needs a purchased bank tab to land in;
`Guild::SwapItemsWithInventory` silently no-ops while `tabId >=
_GetPurchasedTabsSize()`. No guild on this realm has ever bought one (counted
live 2026-09-13: 21 guilds, 0 rows in `guild_bank_tab`, 0 in
`guild_bank_item`), so `format_item_deposit`'s perfectly correct command text
has nowhere to go yet.

THE ORDERING INFRA#3713 ASSUMED IS NOT THE REAL ONE, AND GETTING IT
BACKWARDS WOULD STRAND THE GUILD. #3713 reasoned that a tab is paid for out
of `guild.BankMoney`, which is 0, so gold had to be deposited first to fund
it. That is not what the pinned core does. `Guild::HandleBuyBankTab`
(Guild.cpp:1442 at AC_CORE_SHA 47960183) checks
`player->HasEnoughMoney(tabCost)` and then
`player->ModifyMoney(-int32(tabCost))`: the tab comes out of the BUYING
CHARACTER'S OWN PURSE and the guild's funds are never read or debited. So
depositing gold does not fund a tab - it is the one thing that can make the
tab UNBUYABLE, by moving the purchase price somewhere the purchase cannot
reach. That is why `TAB0_COST_COPPER` is held back below while the guild has
no tab, and it is why the reserve lives in this module rather than the pass.
"""

from __future__ import annotations

from dataclasses import dataclass

# The working float, in copper: what a character keeps for themselves no
# matter how much the guild would like it.
#
# TEN GOLD, AND THE NUMBER IS BORROWED RATHER THAN INVENTED. Two other
# modules in this package have already had to draw the same line, and both
# measured it against this family:
#
#   - `needs.py:102` `THIN_COPPER = 10 * wealth.COPPER_PER_GOLD`, whose own
#     comment says the floor "is what a character needs to get out of trouble
#     on their own: a full repair, and a bag to put the next thing in".
#   - `digest.py:116` `BROKE_COPPER = 1 * COPPER_PER_GOLD`, "under this and a
#     character cannot pay a trainer, which is how a character stops gaining
#     spells without anything looking wrong".
#
# This constant was ONE GOLD until infra#3713, which is exactly `digest.py`'s
# broke line - so the rule deposited every character down onto the precise
# threshold another module in this same package exists to report as a
# problem, and one repair bill or trainer visit then put them under it. Ten
# gold is `needs.py`'s floor, the one of the two chosen to mean "can still
# get out of trouble unaided", and that is the property a float wants.
#
# NOT IMPORTED FROM `needs.py` ON PURPOSE, though it must not drift from it:
# `needs` imports `wealth`, which imports `bonds`, `family`, `armory` and
# `panel`, and this module is deliberately dependency-free so the pass can
# import it without dragging the view layer in. `tests/test_guildbank.py`
# pins the two numbers equal instead, so a later change to either side fails
# a test rather than silently parting company.
FLOAT_COPPER = 100_000

# MEMBERS KEEP THE GOLD THEY EARN (the operator, 2026-09-28: "make it
# natural"). The float above drained every family member's purse to exactly
# ten gold into the guild vault: measured on wow-dev, the mage, the rogue and
# the paladin each read 100000 copper ten minutes after a sibling's gift, which
# looked like a purse cap and was this pass (rows 293336-293338). A player in a
# guild keeps what it earns and pays dues; the guild's gold comes from the dues
# pass (guildwork.py). So the passes no longer plan member gold deposits;
# `plan_deposits` stays for its tests and for a guild that asks for it again.
# The guild master still banks the guild's gold (`plan_master_deposit`, #775).
MEMBER_GOLD_DEPOSITS = False

# THE GUILD MASTER BANKS THE GUILD'S GOLD (#775). Switching member deposits
# off took the master's deposit with it, and the dues stopped in its purse:
# read on the dev realm 2026-10-10, Cave's vault held exactly 155.0g every day
# from 2026-09-28 while Grug carried 45.7g, and Bonkers' held nothing while Zug
# carried 96.3g. The dues are the guild's gold already, and a guild master
# banks them at a vault through the game's own deposit, so the master alone
# deposits what sits above its float. Under a gold is not worth a row; under
# ten gold is not worth a walk to a capital, so it waits for a vault the master
# passes (the passing pass) or for a trip made for a tab or a stack.
MASTER_DEPOSIT_MIN_COPPER = 10_000
MASTER_DEPOSIT_WALK_COPPER = 100_000

# What the guild's FIRST bank tab costs, in copper. One hundred gold.
#
# READ FROM THE REALM, NOT FROM A WIKI AND NOT FROM MEMORY. The price is not a
# constant in the core at all - `_GetGuildBankTabPrice` (Guild.cpp:94 at the
# pinned AC_CORE_SHA 47960183) returns
# `sWorld->getIntConfig(CONFIG_GUILD_BANK_TAB_COST_0)`, a CONFIG value, so the
# only honest source is the config the realm is actually running. Confirmed on
# 2026-09-13 by reading `Guild.BankTabCost0 = 1000000` out of the deployed
# worldserver.conf inside the running wow-dev worldserver pod. It agrees with
# the core's own `worldserver.conf.dist` default at the pinned SHA, and nothing
# in this repo overrides it. `Guild.BankInitialTabs = 0` there too, so no guild
# is given a free tab at creation, which is why the realm has none.
#
# WHY A PYTHON MODULE HOLDS A COPY OF A SERVER CONFIG VALUE. It is duplicated
# here for the same reason `overseer_decisions.h` duplicates the core's money
# ceiling: this module cannot read worldserver.conf, and the number's only job
# here is to decide how much NOT to deposit. Being wrong high is safe (the
# family keeps more than it needed); being wrong low is the exact failure this
# constant exists to prevent. If the realm's config ever changes, the symptom
# is a tab that cannot be afforded, not a corrupted deposit.
TAB0_COST_COPPER = 1_000_000

# WHAT EVERY TAB COSTS, tab 0 first, in copper. Read from the same deployed
# worldserver.conf on 2026-09-24 (`Guild.BankTabCost0` to `Guild.BankTabCost5`),
# which agrees with the core's own defaults: 100g, 250g, 500g, 1000g, 2500g and
# 5000g. The core sells the tabs in this order and no other (#496).
TAB_COSTS_COPPER = (1_000_000, 2_500_000, 5_000_000, 10_000_000, 25_000_000, 50_000_000)


@dataclass(frozen=True)
class Tab:
    """One guild bank tab the guild keeps, and what goes in it."""

    tab_id: int
    name: str  # at most 16 characters, the width of `guild_bank_tab.TabName`
    icon: str  # a texture name, one word
    holds: str


# THE TABS A CLASSIC RAID GUILD KEEPS, IN THE ORDER IT BUYS THEM (#319).
#
# Tab 0 is Materials because that is what it already holds: every stack the
# keeper rule has ever deposited is a gem, a cloth, a hide or a lockbox, and a
# layout that called tab 0 anything else would start by being wrong about the
# bank it describes. Gear kept for a guildmate comes next, then the raid's
# supplies. Three tabs cost 850 gold; the other three would cost 8,500 more
# and would hold nothing this policy files.
TABS = (
    Tab(
        0,
        "Materials",
        "INV_Fabric_Linen_01",
        "crafting materials for the corps: cloth, leather, ore, gems, "
        "lockboxes and recipes nobody can learn yet",
    ),
    Tab(
        1,
        "Gear for Later",
        "INV_Chest_Chain_05",
        "rare and epic gear nobody can use now that a raider or a family "
        "member will use later",
    ),
    Tab(
        2,
        "Raid Supplies",
        "INV_Potion_24",
        "raid consumables, their reagents, and fire resistance gear for Molten Core",
    ),
)
TAB_BY_ID = {t.tab_id: t for t in TABS}


def tab_cost(tab_id) -> int:
    """What tab `tab_id` costs, in copper; 0 for a tab the realm does not sell."""
    try:
        tab = int(tab_id)
    except (TypeError, ValueError):
        return 0
    return TAB_COSTS_COPPER[tab] if 0 <= tab < len(TAB_COSTS_COPPER) else 0


def _tab_parts(guild, bought: int) -> tuple:
    """(one phrase per bought tab, the tabs at capacity)."""
    items = dict(guild.get("tab_items") or {})
    given = dict(guild.get("tab_names") or {})
    parts, full = [], []
    for tab in range(bought):
        used = int(items.get(tab, TAB_SLOTS) or 0)
        name = given.get(tab) or (TAB_BY_ID[tab].name if tab in TAB_BY_ID else "")
        parts.append(
            "tab %d %s %d of %d used, %d free"
            % (tab, name, used, TAB_SLOTS, max(0, TAB_SLOTS - used))
        )
        if used >= TAB_SLOTS:
            full.append(tab)
    return parts, full


def _blocked_depositors(guild, names) -> list:
    """Members named in the setup whose rank cannot deposit on every tab."""
    rights = {int(r) for r in guild.get("deposit_rank_ids", ())}
    ranks = dict(guild.get("member_ranks") or {})
    return sorted(str(n) for n in names if n in ranks and int(ranks[n]) not in rights)


def tab_report(guild, names=()) -> list:
    """Read-only sentences about a guild's bank tabs: used, free, not bought.

    ONE LINE A READER CAN ACT ON. The item plan said "guild bank tab is full"
    for a full vault and for a tab nobody had bought alike (wow-dev,
    2026-11-15: two tabs bought, tab 0 at 98 of 98, tab 1 empty, the third
    never bought). This names each tab's numbers, the next tab and its price,
    the members whose rank cannot deposit on every tab, and what would free
    room. `guild` is the persisted setup read (`purchased_tabs`,
    `deposit_rank_ids`, `member_ranks`, `tab_items`, `tab_names`); `names`
    are the members to judge. Nothing is written, bought or moved.
    """
    try:
        bought = int((guild or {}).get("purchased_tabs") or 0)
    except (TypeError, ValueError):
        return []
    if bought <= 0:
        return []
    parts, full = _tab_parts(guild, bought)
    lines = ["guild bank: " + "; ".join(parts)]
    want = next_tab(bought)
    if want is not None and want in TAB_BY_ID:
        lines.append(
            "tab %d %s is not bought (%d gold)"
            % (want, TAB_BY_ID[want].name, tab_cost(want) // 10_000)
        )
    blocked = _blocked_depositors(guild, names)
    if blocked:
        lines.append("cannot deposit on every tab: " + ", ".join(blocked))
    if full:
        lines.append(
            "to free room in tab %s, withdraw or list stacks the plan no "
            "longer keeps there" % ", ".join(str(t) for t in full)
        )
    return lines


def next_tab(purchased_tabs, wanted_tabs: int = len(TABS)):
    """The tab the guild buys next, or None when it has every tab it keeps."""
    try:
        have = int(purchased_tabs)
    except (TypeError, ValueError):
        return None
    if have < 0 or have >= wanted_tabs or have >= len(TAB_COSTS_COPPER):
        return None
    return have


def next_gear_tab(purchased_tabs):
    """The next tab when gear may go into it, else None: the raid tab holds the
    raid's supplies and nothing else, so it makes no room for gear (#4485)."""
    tab = next_tab(purchased_tabs)
    return None if tab == TABS[2].tab_id else tab


def buyer_reserve(purchased_tabs, wanted_tabs: int = len(TABS)) -> int:
    """Copper the buyer holds back for the next tab: its price, or 0."""
    tab = next_tab(purchased_tabs, wanted_tabs)
    return tab_cost(tab) if tab is not None else 0


# WHAT THE GUILD'S FIRST TAB ASKS OF ITS MEMBERS (the operator, 2026-09-29).
# Tab 0 is bought from the guild master's own purse (see the module
# docstring), and on the dev realm a family guild's master held under a gold
# against the hundred it costs, with no member posting dues: a member's float
# (guildwork.float_for) is a hundred gold at the cap and six at level 15, a
# purse a young member never reaches. While a guild has no tab, then, the float
# is a quarter of that curve, never under two gold: enough for the next trainer
# and repair, and the rest above it is what the dues and the family's gifts
# carry to the master. Once the tab exists the ordinary float applies again.
TAB_FUND_FLOOR_COPPER = 20_000
TAB_FUND_CAP_COPPER = 250_000
TAB_FUND_LEVEL = 60


def tab_fund_float(level=TAB_FUND_LEVEL) -> int:
    """Copper a member keeps while its guild saves for its first tab.

    A quarter of guildwork's level curve (25 gold at level 60, growing with
    the square of the level), never under TAB_FUND_FLOOR_COPPER. An unreadable
    level keeps the cap, so a bad read never lowers what a member keeps.
    """
    try:
        level = int(level)
    except (TypeError, ValueError):
        return TAB_FUND_CAP_COPPER
    if level <= 0:
        return TAB_FUND_CAP_COPPER
    level = min(level, TAB_FUND_LEVEL)
    scaled = TAB_FUND_CAP_COPPER * level * level // (TAB_FUND_LEVEL * TAB_FUND_LEVEL)
    return max(TAB_FUND_FLOOR_COPPER, scaled)


# A sibling gives half of what sits above its float, and never a letter of
# under a gold or over two hundred and fifty: the purse as the database reads
# it lags the world by up to fifteen minutes, so a share, not the whole spare.
TAB_GIFT_MIN_COPPER = 10_000
TAB_GIFT_CAP_COPPER = 250_000
TAB_GIFT_SUBJECT = "For the guild bank"


@dataclass(frozen=True)
class TabGift:
    """One letter of gold from a family member to the guild master, toward the
    guild's first tab."""

    donor: str
    taker: str
    copper: int
    why: str

    @property
    def command(self) -> str:
        """The `kind='mail'` send row DoMail reads: gold only, from the donor."""
        return "send money:%d subject:%s" % (int(self.copper), TAB_GIFT_SUBJECT)


def plan_tab_gifts(
    characters: dict,
    *,
    master: str,
    purchased_tabs: int,
    master_purse: int = 0,
    master_mailed: int = 0,
    eligible=None,
    tabs_full: bool = False,
    tab_wanted: bool = False,
) -> tuple:
    """The family's gold letters to the guild master while the guild has no tab.

    AND WHILE EVERY TAB IT BOUGHT IS FULL (#1967). The dues alone fill the
    master's purse too slowly for a later tab: on the dev realm (2026-11-07)
    Bonkers' one tab held 98 of 98 items, its master carried 14 gold of the
    250 the second tab costs, and the family's siblings carried about 900
    gold with their own banks full, so every deposit had nowhere to land.
    `tabs_full` (see `tabs_full`) asks the family for the next tab the guild
    keeps (`next_tab`), on the same terms as the first.

    OR WHILE THE ITEM PLAN WANTS MORE SLOTS THAN ARE FREE (#4485): `tab_wanted`
    is `TabWant.wanted`, on the same terms again.

    `characters` maps a name to {"level", "purse"} for the members standing at
    the mailbox. Only a guild with no tab at all is helped (the first tab is
    the one nothing else can buy), only siblings of the master give, only from
    what sits above `tab_fund_float`, and only while the master's purse and the
    letters already waiting in its mailbox are short of the tab's price.
    `eligible` names the members whose gold was earned (natural.py); None asks
    nobody, a set restricts. Pure: returns the gifts, richest donor first.
    """
    if not master or master not in (characters or {}):
        return ()
    if purchased_tabs == 0:
        tab, why = 0, "the guild has no bank tab and %s pays for it" % master
    elif tabs_full and next_tab(purchased_tabs) is not None:
        tab = next_tab(purchased_tabs)
        why = "the guild's bank tabs are full and %s pays for the next" % master
    elif tab_wanted and next_gear_tab(purchased_tabs) is not None:
        tab = next_gear_tab(purchased_tabs)
        why = (
            "the item plan has more gear for the guild bank than it has free "
            "slots and %s pays for the next tab" % master
        )
    else:
        return ()
    try:
        need = (
            tab_cost(tab)
            - max(0, int(master_purse or 0))
            - max(0, int(master_mailed or 0))
        )
    except (TypeError, ValueError):
        return ()
    gifts = []
    donors = sorted(
        (n for n in characters if n != master),
        key=lambda n: (-_purse(characters[n]), n),
    )
    for name in donors:
        if need <= 0:
            break
        if eligible is not None and name not in eligible:
            continue
        spare = _purse(characters[name]) - tab_fund_float(_level(characters[name]))
        # The last sliver of the price is given whole: a letter is never under
        # the gold minimum, so a need under it is rounded up to it.
        share = min(spare // 2, TAB_GIFT_CAP_COPPER, max(need, TAB_GIFT_MIN_COPPER))
        if share < TAB_GIFT_MIN_COPPER:
            continue
        gifts.append(
            TabGift(
                name,
                master,
                share,
                why,
            )
        )
        need -= share
    return tuple(gifts)


# Slots in one 3.3.5 guild bank tab (bank.GUILD_TAB_SLOTS; not imported, this
# module stays dependency-free).
TAB_SLOTS = 98


def tabs_full(tab_items, purchased_tabs) -> bool:
    """Whether every purchased tab holds TAB_SLOTS items (#1967).

    `tab_items` maps tab id to its item count, as the bridge reads it. A tab
    with no count, no tab at all, or an unreadable count is not full: a bad
    read never asks the family for gold.
    """
    try:
        have = int(purchased_tabs)
        if have <= 0 or not tab_items:
            return False
        return all(int(tab_items.get(tab, 0)) >= TAB_SLOTS for tab in range(have))
    except (TypeError, ValueError, AttributeError):
        return False


# A plan counts toward the next tab only this long after the one before, so two
# passes over the same bags are one reading; one older than the second is stale.
TAB_WANT_SPACING_SECONDS = 10 * 60.0
TAB_WANT_STALE_SECONDS = 6 * 3600.0
TAB_WANT_PLANS = 2


class TabWant:
    """Whether the item plan wants more guild bank slots than are free (#4485).

    `tabs_full` waits for 98 of 98. A family can want far more than the free
    slots long before that: one tab with 64 free, and the plan gave all 64 to
    three members and left the other two with nowhere to put their gear. Two
    plans in a row must agree, either way: one odd reading neither asks the
    family for gold nor lets go of gold already given. Counted per member and
    tab, so a tab just bought starts no wish for the one after it. Process
    memory; no clock of its own.
    """

    def __init__(self):
        self._seen: dict = {}  # (member, tab) -> (plans in a row, signed, clock)

    def due(self, name, tab: int, now: float) -> bool:
        """Is it time to count another plan for this member's family?"""
        seen = self._seen.get((name, tab))
        return seen is None or now - seen[1] >= TAB_WANT_SPACING_SECONDS

    def note(self, names, tab: int, short: bool, now: float) -> bool:
        """Count one plan for every member it covered. True when it is the one
        that makes the tab wanted for any of them."""
        became = False
        for name in names:
            before = self.wanted(name, tab, now)
            plans, at = self._seen.get((name, tab), (0, now))
            if now - at > TAB_WANT_STALE_SECONDS:
                plans = 0
            step = 1 if short else -1
            plans = step if plans * step <= 0 else plans + step
            plans = max(-TAB_WANT_PLANS, min(TAB_WANT_PLANS, plans))
            self._seen[(name, tab)] = (plans, now)
            became = became or (before is not True and plans == TAB_WANT_PLANS)
        return became

    def wanted(self, name, tab: int, now: float):
        """True or False once two plans agree, None while they do not, or when
        no recent plan was counted."""
        plans, at = self._seen.get((name, tab), (0, now))
        if abs(plans) < TAB_WANT_PLANS or now - at > TAB_WANT_STALE_SECONDS:
            return None
        return plans > 0


def _purse(character) -> int:
    try:
        return max(0, int((character or {}).get("purse") or 0))
    except (TypeError, ValueError):
        return 0


def _level(character):
    return (character or {}).get("level")


@dataclass(frozen=True)
class Deposit:
    name: str
    copper: int


@dataclass(frozen=True)
class SetupAction:
    """One guild-bank setup command for the already surveyed leader."""

    target: str
    command: str


def plan_setup(
    *,
    leader: str,
    purchased_tabs: int,
    rank_ids: tuple[int, ...] = (),
    deposit_rank_ids: tuple[int, ...] = (),
    purse: int | None = None,
    tab_names: dict | None = None,
    wanted_tabs: int = len(TABS),
) -> tuple[SetupAction, ...]:
    """Plan the tab purchases, deposit rights and tab names, without doing I/O.

    Every tab is bought by the guild master from that character's purse, in
    order, and named as `TABS` names it. Each purchased tab is opened to every
    non-master rank that lacks the deposit right on it. The commands are
    idempotent when the caller reads the persisted state before planning, and
    malformed state fails closed.

    THE PURCHASE NAMES ITS TAB (#496). `bank buy-tab tab:<n>` is refused by
    the module unless tab n is the next one, so a count read before the
    core's last purchase committed can never buy the next, dearer tab.

    `purse` is the buyer's `characters.money` when the caller read it. A buyer
    holding less than the next tab's price is not asked (#246): the core
    refuses the purchase, and the row would cost a walk to the vault for
    nothing. Tab 0 needs only its price; a later tab needs its price on top
    of the buyer's float, because a master emptied by a tab cannot pay a
    repair bill. None keeps the old answer, so a caller that has not read the
    purse still asks.

    `deposit_rank_ids` are the ranks that can deposit into EVERY purchased
    tab, so a tab bought after the grants reopens the grant for each rank.
    `tab_names` maps a purchased tab to its current name; None means unread,
    and no rename is asked for.
    """
    if not isinstance(leader, str) or not leader.strip():
        return ()
    if not isinstance(purchased_tabs, int) or purchased_tabs < 0:
        return ()
    actions = list(_purchase(leader, purchased_tabs, purse, wanted_tabs))
    if purchased_tabs == 0:
        return tuple(actions)
    grants = _grants(leader, rank_ids, deposit_rank_ids)
    if grants is None:
        return tuple(actions)
    actions.extend(grants)
    actions.extend(_names(leader, purchased_tabs, tab_names))
    return tuple(actions)


def split_remote(actions) -> tuple:
    """`(needs no vault, needs the vault)` for a setup plan.

    THE GRANT NEEDS NO WALK. The module's `bank grant-deposit` checks that the
    caller is the guild master with a session, and nothing about where it
    stands; `buy-tab` and `name-tab` both refuse with "no guild bank in reach".
    The pass queued all three only on an arrival, so a guild whose leader could
    not be aimed at a vault (the town slot held by another errand, the vault a
    continent away) had its second tab stand closed to every rank for days
    (wow-dev, 2026-11-15).
    """
    anywhere = tuple(a for a in actions if a.command.startswith("bank grant-deposit"))
    return anywhere, tuple(a for a in actions if a not in anywhere)


def setup_for_arrival(actions, seen) -> tuple:
    """The setup commands to queue on one arrival at the vault.

    A purchase rides alone: the core grants and names only the tabs that exist,
    and a tab bought on this arrival starts closed, so the rights are asked for
    on the next one. Every other command (the deposit grants and the names for
    tabs already bought) is independent of the rest and rides together. They
    used to go one per arrival, and on the dev realm the arrivals were days
    apart: a second tab stood bought and closed to every rank for two days.
    `seen` is the set of (target, command) pairs asked inside the retry window.
    """
    fresh = [a for a in actions if (a.target, a.command) not in seen]
    for action in fresh:
        if action.command.startswith("bank buy-tab"):
            return (action,)
    return tuple(fresh)


def _purchase(leader, purchased_tabs, purse, wanted_tabs) -> tuple:
    """The next tab's purchase, when the buyer's purse pays or was not read."""
    tab = next_tab(purchased_tabs, wanted_tabs)
    if tab is None or (purse is not None and not can_buy_tab(purse, tab)):
        return ()
    return (SetupAction(leader, f"bank buy-tab tab:{tab}"),)


def _grants(leader, rank_ids, deposit_rank_ids):
    """The deposit grants still missing, or None when the ranks are unreadable."""
    try:
        ranks = sorted({int(r) for r in rank_ids if int(r) > 0})
        granted = {int(r) for r in deposit_rank_ids if int(r) > 0}
    except (TypeError, ValueError):
        return None
    return [
        SetupAction(leader, f"bank grant-deposit rank:{rid}")
        for rid in ranks
        if rid not in granted
    ]


def _names(leader, purchased_tabs, tab_names) -> list:
    """A rename for each purchased tab not yet called what TABS calls it;
    nothing when the names were not read."""
    if not isinstance(tab_names, dict):
        return []
    return [
        SetupAction(
            leader, f"bank name-tab tab:{kept.tab_id} icon:{kept.icon} {kept.name}"
        )
        for kept in TABS
        if kept.tab_id < purchased_tabs
        and str(tab_names.get(kept.tab_id) or "") != kept.name
    ]


def can_buy_tab(purse, tab_id: int = 0) -> bool:
    """Whether a purse, in copper, pays for tab `tab_id`; unreadable reads as no.

    Tab 0 needs its price alone, the rule #246 set. A later tab also leaves the
    buyer its float (see plan_setup).
    """
    price = tab_cost(tab_id)
    if price <= 0:
        return False
    try:
        held = int(purse)
    except (TypeError, ValueError):
        return False
    return held >= price + (FLOAT_COPPER if int(tab_id) > 0 else 0)


def dues_fund_tab(
    purchased_tabs, purse, mailed_copper, wanted_tabs: int = len(TABS)
) -> bool:
    """Whether money waiting in the buyer's mailbox is what stands between
    the guild and its next tab (#319).

    The guild's dues are posted to the guild master by mail
    (guildwork.plan_dues). Until the master collects them the purse the tab
    is bought from stays short, and measured on the dev realm the Horde master
    held 5 silver with 2,400 gold of dues unopened in its mailbox while the
    mail pass lost the travel column cycle after cycle. True means the purse
    alone cannot pay for the next tab and the purse with the letters can, so
    the mail run is worth making urgently.
    """
    tab = next_tab(purchased_tabs, wanted_tabs)
    if tab is None:
        return False
    try:
        held = max(0, int(purse or 0))
        waiting = max(0, int(mailed_copper or 0))
    except (TypeError, ValueError):
        return False
    return not can_buy_tab(held, tab) and can_buy_tab(held + waiting, tab)


def tab_waits_line(buyer: str, purse, tab_id: int = 0, mailed_copper: int = 0) -> str:
    """The pass's sentence for a tab its buyer cannot pay for yet (#246)."""
    try:
        held = max(0, int(purse or 0))
    except (TypeError, ValueError):
        held = 0
    try:
        waiting = max(0, int(mailed_copper or 0))
    except (TypeError, ValueError):
        waiting = 0
    line = (
        "guild bank setup: tab %d waits - %s holds %dg of the %dg it costs, "
        "and the guild's dues are what fill that purse"
        % (int(tab_id), buyer or "nobody", held // 10_000, tab_cost(tab_id) // 10_000)
    )
    if waiting:
        line += "; %dg of dues wait unopened in %s's mailbox" % (
            waiting // 10_000,
            buyer or "nobody",
        )
    return line


def plan_deposits(
    members: list[dict],
    *,
    guild_has_tab: bool = False,
    buyer: str = "",
    reserve_for_buyer: int = 0,
) -> list[Deposit]:
    """One Deposit per character holding more than the reserve, or none.

    `members` is a list of {"name": str, "money": int, "in_guild": bool}. A
    character not in a guild is skipped rather than raising - the guild-bank
    errand is meaningless for them and the caller should not have to filter
    first. `money` missing or non-positive is treated as nothing to deposit,
    not an error: a stale or absent read should never manufacture a deposit
    order, only ever suppress one.

    `guild_has_tab` says whether the guild has already bought its first bank
    tab. It DEFAULTS TO FALSE, the cautious answer, on purpose: a caller that
    has not been taught to read `guild_bank_tab` yet gets the reserve that
    keeps the tab affordable rather than the one that spends it, so wiring
    that read in later can only ever release gold, never strand it. While it
    is False every member holds back `TAB0_COST_COPPER` on top of the float,
    so whichever character is eventually asked to buy the tab can still pay
    for it out of their own purse - see this module's docstring for why the
    purchase cannot be paid for out of the guild's funds.

    HOLDING THE PRICE BACK FROM EVERY MEMBER, NOT JUST THE LIKELY BUYER, IS
    DELIBERATE. Nothing on the Python side can name the buyer yet: no verb for
    buying a tab exists in the pinned `GuildVerb` at all (infra#3713's
    finding, filed against mod-overseer), so there is no character this module
    could point at and no way to check afterwards that it was that one who
    paid. Reserving from everybody costs the guild some pooled gold for as
    long as it has no tab and guarantees the price is present in SOMEBODY's
    purse; reserving from a guessed buyer would be cheaper and could be wrong,
    and being wrong here is unrecoverable without an operator moving gold by
    hand.

    `money` is read from `characters.money`, which LAGS for ordinary play: at
    the pinned core, only the guild-bank withdraw and mail-money handlers call
    `SaveGoldToDB` immediately. Quest rewards, vendor sales, loot, and trainer
    costs are written by `Player::SaveToDB` on `PlayerSaveInterval` (900s), so
    a reading can remain stale until that periodic save. That is the other
    reason the reserve is generous rather than exact: a purse that
    reads high because of a stale trainer visit must still clear the tab price.
    """
    reserve = FLOAT_COPPER if guild_has_tab else FLOAT_COPPER + TAB0_COST_COPPER
    deposits: list[Deposit] = []
    for member in members:
        if not member.get("in_guild"):
            continue
        name = member.get("name")
        if not name:
            continue
        money = member.get("money") or 0
        # THE BUYER KEEPS THE NEXT TAB'S PRICE (#319). Once tab 0 exists the
        # every-member reserve above is gone, and the next tab is bought from
        # the guild master's purse alone, so that purse is the one that must
        # still hold its price after a deposit.
        held_back = reserve
        if buyer and name == buyer and guild_has_tab:
            held_back += max(0, int(reserve_for_buyer or 0))
        if not isinstance(money, int) or money <= held_back:
            continue
        deposits.append(Deposit(name=name, copper=money - held_back))
    return deposits


def master_reserve(purse, purchased_tabs, saving: bool = False) -> int:
    """Copper the guild master keeps when it banks the guild's gold (#775).

    Its float, and the next tab's price when the purse already pays for it
    (`can_buy_tab`), so a tab the setup plan is about to buy is never banked
    away first. A tab the purse cannot pay for holds nothing back: on the dev
    realm Grug's purse read 41g to 48g from 2026-10-05 to 2026-10-10 against
    tab 1's 250g, and Zug's purse read 96.3g against tab 0's 100g, and holding
    it back left the guild's gold where no member's training could reach it.

    SAVING FOR A TAB THE GUILD NEEDS HOLDS IT BACK ANYWAY (#1967). While every
    purchased tab is full, or the item plan wants more slots than are free
    (`tabs_full` and `TabWant`, passed as `saving`), the family posts
    the master gold for the next tab (`plan_tab_gifts`); banking it away
    would move the family's gold into a vault the core never buys a tab from.
    """
    tab = next_tab(purchased_tabs)
    keep = FLOAT_COPPER
    if tab is not None and (saving or can_buy_tab(purse, tab)):
        keep += tab_cost(tab)
    return keep


def plan_master_deposit(
    members: list[dict], *, master: str, purchased_tabs: int, saving: bool = False
) -> list[Deposit]:
    """The guild master's deposit of the guild's gold, or none (#775).

    `members` are `plan_deposits`' rows; only the row named `master`, in a
    guild, counts. It banks what sits above `master_reserve`, and nothing
    under MASTER_DEPOSIT_MIN_COPPER. An unreadable purse banks nothing.
    """
    if not master:
        return []
    row = next((m for m in members or () if m.get("name") == master), None)
    if row is None or not row.get("in_guild"):
        return []
    money = row.get("money")
    if isinstance(money, bool) or not isinstance(money, int):
        return []
    try:
        tabs = int(purchased_tabs)
    except (TypeError, ValueError):
        return []
    copper = money - master_reserve(money, tabs, saving)
    if copper < MASTER_DEPOSIT_MIN_COPPER:
        return []
    return [Deposit(name=master, copper=copper)]


def gold_deposits(
    members: list[dict],
    *,
    master: str,
    purchased_tabs: int,
    buyer: str = "",
    saving: bool = False,
) -> list[Deposit]:
    """The gold deposits both guild bank passes plan: every member's while
    MEMBER_GOLD_DEPOSITS is on, the guild master's alone otherwise."""
    if MEMBER_GOLD_DEPOSITS:
        return plan_deposits(
            members,
            guild_has_tab=purchased_tabs > 0,
            buyer=buyer,
            reserve_for_buyer=buyer_reserve(purchased_tabs),
        )
    return plan_master_deposit(
        members, master=master, purchased_tabs=purchased_tabs, saving=saving
    )


def worth_a_walk(deposits) -> bool:
    """Whether the gold alone is worth the walk to a vault."""
    return sum(int(d.copper) for d in deposits or ()) >= MASTER_DEPOSIT_WALK_COPPER


def gold(copper) -> str:
    g, rest = divmod(max(0, int(copper)), 10_000)
    s = rest // 100
    if g:
        return "%dg %02ds" % (g, s) if s else "%dg" % g
    return "%ds" % s if s else "%dc" % rest


def master_deposit_line(
    deposit: Deposit, purse, purchased_tabs, saving: bool = False
) -> str:
    """The pass's sentence for the guild master's deposit."""
    keep = master_reserve(purse, purchased_tabs, saving)
    tab = next_tab(purchased_tabs)
    why = ""
    if keep > FLOAT_COPPER and tab is not None:
        why = ", its float and tab %d's price" % tab
    return "guild bank: %s banks %s of the guild's gold and keeps %s%s" % (
        deposit.name,
        gold(deposit.copper),
        gold(keep),
        why,
    )


def format_item_deposit(
    *, item_guid: int | None = None, entry: int | None = None, tab: int = 0
) -> str:
    """The `bank deposit-item guid:<n>` / `entry:<n>` command text
    `GuildVerb::BankDepositItem` parses (overseer_decisions.cpp) and `DoGuild`
    executes against `Guild::SwapItemsWithInventory` (mod_overseer.cpp).

    Exactly one of `item_guid` (the specific `item_instance.guid` to move) or
    `entry` (an item type - whichever matching item the character happens to
    be carrying) must be given, the same guid-preferred/entry-fallback
    convention DoGive's own item spec already uses. This is a pure command
    formatter, not a decision: it does not choose which item to deposit, only
    renders the request once something else - an operator, or a future
    policy module reading real holdings - has already chosen. See this
    module's own top-of-file docstring for why no such policy is written
    here yet.

    IT STILL CANNOT LAND TODAY, AND NOT FOR A REASON THIS FUNCTION CAN FIX:
    the guild has no purchased tab, and beyond that a freshly bought tab
    grants deposit rights to the GUILD MASTER ALONE. Both blockers, and the
    order they have to be cleared in, are spelled out by
    `tab_deposit_blockers` below and recorded in infra#3713.
    """
    if (item_guid is None) == (entry is None):
        raise ValueError("give exactly one of item_guid or entry")
    # TAB 0 IS SAID BY SAYING NOTHING (#320), which is the v1 text every
    # module revision parses; a later tab is `tab:<n>` (mod-overseer#684).
    if not isinstance(tab, int) or not 0 <= tab < len(TAB_COSTS_COPPER):
        raise ValueError("tab must be 0 to 5")
    suffix = f" tab:{tab}" if tab else ""
    if item_guid is not None:
        if not isinstance(item_guid, int) or item_guid <= 0:
            raise ValueError("item_guid must be a positive integer")
        return f"bank deposit-item guid:{item_guid}{suffix}"
    if not isinstance(entry, int) or entry <= 0:
        raise ValueError("entry must be a positive integer")
    return f"bank deposit-item entry:{entry}{suffix}"


def format_item_withdraw(*, item_guid: int, tab: int) -> str:
    """The `bank withdraw-item guid:<n> tab:<t>` text `GuildVerb::BankWithdrawItem`
    parses (mod-overseer, overseer_decisions.cpp) and `DoGuild` executes
    against `Guild::SwapItemsWithInventory` with toChar=true.

    One named stack in one named tab, by guid only: the same entry can fill a
    dozen slots of a tab and the caller chose one. The tab is always written,
    so a row read later says where the stack was taken from. A pure
    formatter: `bankforecast.plan_withdrawals` decides which stacks.
    """
    if not isinstance(item_guid, int) or isinstance(item_guid, bool) or item_guid <= 0:
        raise ValueError("item_guid must be a positive integer")
    if (
        not isinstance(tab, int)
        or isinstance(tab, bool)
        or not 0 <= tab < len(TAB_COSTS_COPPER)
    ):
        raise ValueError("tab must be 0 to 5")
    return f"bank withdraw-item guid:{item_guid} tab:{tab}"


def tab_deposit_blockers(*, purchased_tabs: int, ranks_with_deposit: int) -> list[str]:
    """Why an item deposit would not land, in the order it has to be fixed.

    Returns one human-readable line per blocker, and an empty list when there
    is none. `purchased_tabs` is the guild's `guild_bank_tab` row count;
    `ranks_with_deposit` is how many of its ranks actually carry
    `GUILD_BANK_RIGHT_DEPOSIT_ITEM` on tab 0, counted from `guild_bank_right`.

    THIS EXISTS BECAUSE BOTH FAILURES ARE SILENT. The core refuses an item
    deposit by doing nothing at all: `Guild::SwapItemsWithInventory` no-ops
    while `tabId >= _GetPurchasedTabsSize()`, and `BankMoveItemData::
    HasStoreRights` (Guild.cpp:835) refuses a member whose rank lacks the
    right, also by doing nothing. An operator watching the family stand at a
    vault and post correct commands cannot tell those two apart, or tell
    either of them from a walk that never arrived. Naming them is the point.

    THE SECOND BLOCKER IS THE SURPRISING ONE, AND IT OUTLIVES THE PURCHASE.
    Buying a tab does NOT open it to the guild. `Guild::_CreateNewBankTab`
    calls `RankInfo::CreateMissingTabsIfNeeded`, which sets
    `GUILD_BANK_RIGHT_FULL` only `if (m_rankId == GR_GUILDMASTER)`; every
    other rank gets a default-constructed `GuildBankRightsAndSlots`, which is
    `rights(0), slots(0)` (Guild.h:267). On this realm guild 23 "Cave" is one
    Guild Master and four Officers, so the moment the tab is bought exactly
    ONE of the five characters can put anything into it and the other four
    fail silently - the precise opposite of the pooling the tab was bought
    for. Clearing it needs `Guild::HandleSetRankInfo`, which has no verb
    either.
    """
    blockers: list[str] = []
    if purchased_tabs <= 0:
        blockers.append(
            "the guild has no purchased bank tab, so an item deposit has "
            f"nowhere to land (tab 0 costs {TAB0_COST_COPPER // 10_000} gold, "
            "paid from the buying character's own purse)"
        )
    if ranks_with_deposit <= 0:
        blockers.append(
            "no guild rank carries GUILD_BANK_RIGHT_DEPOSIT_ITEM on tab 0, so "
            "every member's item deposit is refused silently"
        )
    elif ranks_with_deposit == 1:
        blockers.append(
            "only one guild rank carries GUILD_BANK_RIGHT_DEPOSIT_ITEM on "
            "tab 0 - a freshly bought tab opens to the Guild Master alone, so "
            "every other rank still fails silently"
        )
    return blockers
