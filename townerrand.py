"""The town errand: the whole family parks in its capital and does its shopping.

WHY ONE ERRAND AND NOT SIX PASSES. Every town pass in this package (mail,
equip, sell, gear, bank, hand-down) aimed the leader at its own counter and
queued rows for whoever the snapshot said was near it. Each was right on its
own and together they lost: measured on the dev realm on 2026-09-27, three
rounds of fixes to the mail and vendor passes moved slots worn by almost
nothing, because the family was always walking somewhere else when a row was
written, every take came back `mailbox not in range`, and the one traveller
was handed between passes before any walk landed.

A player does it the other way round: ride to the capital, stand at the
mailbox, empty it, put on what came, sell the junk, buy what is missing, bank
the rest, hand things down, then leave. That is this module.

THE STATES, with a clear entry and exit:

    IDLE    -> GO       `should_start` gives a reason (gear in the post, a
                        member short of gear, or a vendor-only food/drink gap).
                        Members further than a walk from a home hub hearth there.
    GO      -> GATHER   the leader is read standing at the hub mailbox.
    GATHER  -> STEPS    every member is read standing within GATHER_YARDS of
                        the hub, or the gather window runs out (the steps then
                        run for whoever is there, and say who is not).
    STEPS               STEP_ORDER (ROOM_STEP_ORDER for bag room), one at a
                        time; each ends when the bridge reports it done or
                        when its own window runs out.
    STEPS   -> DONE     after the last step.
    any     -> DONE     the whole errand's ceiling, a dungeon run, or a walk
                        that never landed (GO_SECONDS). A campaign hold past
                        HOLD_CEILING_SECONDS ends the errand unless bag
                        pressure still blocks that campaign.

Every transition returns a sentence, so the log reads as the errand's diary.

"STANDING" IS ALWAYS A SETTLED READING. The bridge judges every position with
`travel.settled`: two fresh snapshot reads one tick apart, within two yards of
each other. Nothing here reads a position itself.

PURE MODULE: no MySQL, no clock, no core. The caller passes `now`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace

import flightlearn
import places
import situation

IDLE = "idle"
GO = "go"
GATHER = "gather"
STEPS = "steps"
DONE = "done"

# The order a player does it in. `fund` is the richest member posting gold to
# the gear-short ones, first, so the mail step collects it before anybody
# shops. `tidy` is the bag tidy pass (#375), run once more while the family
# stands together.
FUND = "fund"
MAIL = "mail"
EQUIP = "equip"
VENDOR = "vendor"
BANK = "bank"
HANDDOWN = "handdown"
TIDY = "tidy"
REAGENTS = "reagents"
AUCTION = "auction"
# `reagents` is the walk to one seller of class reagents (#2622), a step with its
# own time: inside the vendor step the gear vendors spent the time it needed. It
# comes once the bank, or for bag room the tidy, has emptied slots to buy into.
STEP_ORDER = (FUND, MAIL, EQUIP, VENDOR, BANK, REAGENTS, HANDDOWN, TIDY)
# AN ERRAND FOR BAG ROOM MAKES ROOM FIRST (#986). In STEP_ORDER the counters
# that free a slot come after a mail step of up to fifteen minutes, so a
# family sent to town because a member sat at the bag floor reached its vendor
# about forty minutes in, and the hold at the floor had a forty-five minute
# window. Measured 2026-10-14: the errand ended walking to the vendor and the
# family was held 2.4 hours. Selling, banking and the tidy go first; the mail,
# which only adds to the bags, goes last.
ROOM_STEP_ORDER = (VENDOR, BANK, TIDY, REAGENTS, EQUIP, HANDDOWN, FUND, MAIL)
# A BAG-ROOM ERRAND WHOSE ROOM COMES FROM THE BANK BANKS FIRST. When no stack a
# vendor would buy is left and the item plan routes stacks to the bank, the
# vendor step has nothing to sell and its 480 seconds are spent before the bank
# step is reached. Same steps, bank ahead of the vendor.
BANK_ROOM_STEP_ORDER = (BANK, VENDOR, TIDY, REAGENTS, EQUIP, HANDDOWN, FUND, MAIL)
# A BAG-ROOM ERRAND WHOSE ROOM COMES FROM LISTING goes to an auctioneer (#1261):
# no stack a vendor would buy is left, the recipes nobody can learn are decided
# AUCTION, and a vendor aim drained nothing for hours. The auction step runs
# the economy pass at the counter, which lists what the plan prices.
AUCTION_ROOM_STEP_ORDER = (
    AUCTION,
    VENDOR,
    BANK,
    TIDY,
    REAGENTS,
    EQUIP,
    HANDDOWN,
    FUND,
    MAIL,
)
# The routes a bag-room errand can take to make room, besides the default one
# (a vendor): the personal bank, or the guild vault when no banker will do.
ROUTE_BANKER = "banker"
ROUTE_VAULT = "vault"
ROUTE_AUCTION = "auction"
# A vendor that would buy this many stacks or fewer cannot free a bag floor, and
# fewer listings than this are not worth a walk to a counter.
AUCTION_FIRST_SELLABLE_MAX = 2
AUCTION_FIRST_MIN = 3

# How long each step may take before the errand moves on without it. The mail
# step is the longest: eight takes per visit, a few seconds apart, and a
# family's post runs to dozens of letters.
STEP_SECONDS = {
    FUND: 120.0,
    MAIL: 900.0,
    EQUIP: 120.0,
    VENDOR: 480.0,
    BANK: 300.0,
    REAGENTS: 300.0,
    HANDDOWN: 120.0,
    TIDY: 180.0,
    AUCTION: 240.0,
}
# The walk to the capital. A family on the same continent flies or rides; one
# that has not arrived in twenty minutes is not arriving.
GO_SECONDS = 1200.0
# The measured pace is for one traveller. Reserve half the clock for the
# family to regroup and clear obstacles. The 4,874-yard walk recorded by
# DID_NOT_LAND timed out inside a solo traveller's nominal range.
BANK_WALK_YARDS = flightlearn.WALK_YARDS_PER_MINUTE * (GO_SECONDS / 60.0) / 2
# The wait for the rest of the family once the leader is at the mailbox.
GATHER_SECONDS = 300.0
# The whole errand, start to release. The sum of the windows above is longer on
# purpose: a slow errand is cut here rather than holding the campaign for ever.
TOTAL_SECONDS = 3600.0
# Two errands per family are at least this far apart, however the first ended.
COOLDOWN_SECONDS = 7200.0
# A released bag hold with stacks a vendor will now buy tries again sooner: the
# two-hour cooldown is as long as the hold's own bound, so one failed walk would
# leave the sale that ends the hold unreachable (#1678). So does a family still
# held for bag room when `sale_waits` says a trip would sell something (#4485).
FLOOR_SALE_COOLDOWN_SECONDS = 1800.0
# How long a campaign may have waited for its run before no errand holds it any
# longer. The same 45 minutes as bag_pressure.CAMPAIGN_RESUME_CEILING_SECONDS,
# which the gear gate and the town-first gate already use; kept as its own
# constant so this pure module imports nothing, and pinned equal by a test.
HOLD_CEILING_SECONDS = 45 * 60.0
# The bag floor a vendor trip has to lift a member past to free the family:
# the same 3 free slots as bag_pressure.TOWN_RUN_FREE_SLOTS, kept as its own
# constant so this pure module imports nothing, and pinned equal by a test.
FLOOR_FREE_SLOTS = 3
# The bags an errand noted when it reached its first counter. A walk that
# never arrives writes no note. A note this old no longer blocks another
# start on the same bags.
ERRAND_BAG_NOTE_SECONDS = 3 * 60 * 60
BAG_PRESSURE_WHY = "campaign held at the dungeon door for bag room"


# (name, raw value) of each environment read this module refused and replaced
# with its default. The module imports no logger, so the bridge says them.
ENV_REJECTED: list = []


def _env_seconds(name: str, default: float) -> float:
    """`name` from the environment as seconds; the default when unset or bad.

    A value that is not a number, or is negative, is refused and noted in
    ENV_REJECTED so the bridge can log it."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = -1.0
    if not value >= 0:
        ENV_REJECTED.append((name, raw))
        return default
    return value


# ONE ERRAND PER RUN ATTEMPT. Once a family's errand has ended, however it
# ended, the door claims that family again only after its queued run has
# opened or after this window. Inside it the queue's dungeon job stands: three
# schedulers write the family's job, and an errand that re-claimed it every
# time the queue put the dungeon job back meant no run ever completed.
RUN_WAIT_SECONDS = _env_seconds("TOWN_ERRAND_RUN_WAIT_SECONDS", 1800.0)
# The reason profloop.py hands an errand starts with this (#2419). Spelled here
# rather than imported, as TWO_HAND_SUBCLASSES is: this module imports nothing,
# and test_profloop pins the two spellings equal.
LOOP_WHY = "profession loop: "
# The reason a letter of bought gear gives; the holders' names follow it.
MAIL_WHY = "bought gear waits in the mailbox for "


def room_errand(why: str) -> bool:
    """Whether the errand goes to town to empty the bags: the campaign's
    bag-room errand and the profession loop's."""
    return why == BAG_PRESSURE_WHY or str(why or "").startswith(LOOP_WHY)


def steps_for(why: str, route: str = "") -> tuple:
    """The step order for an errand started for `why`: bag room first for the
    bag-pressure errand and for the profession loop's, which go to town to
    empty the bags. A bag-room errand on a bank or vault route banks first."""
    if route in (ROUTE_BANKER, ROUTE_VAULT) and room_errand(why):
        return BANK_ROOM_STEP_ORDER
    if route == ROUTE_AUCTION and room_errand(why):
        return AUCTION_ROOM_STEP_ORDER
    if room_errand(why):
        return ROOM_STEP_ORDER
    return STEP_ORDER


# THE WAY THERE (wow-dev 2026-09-27). The Alliance family is bound in Ratchet,
# which has a mailbox, armorers, a weaponsmith and two bankers beside the inn,
# and it was sent to Stormwind instead: 3,223 yards from a head fighting alone
# in the Burning Steppes, with three members 11,000 yards off in Tirisfal. A
# player shops at home and hearths there. So the hub is the mailbox by the
# head's hearthstone point when there is one, unless the head already stands in
# walking range of a capital; and every member further than a walk from the hub
# uses its hearthstone at the start, which is also what brings a scattered
# family back together.
#
# A walk further than this is a journey, not a walk to a counter (the module's
# own mailbox walk caps at the same 600 yards).
WALK_YARDS = 600.0
# How far the mailbox may stand from the hearthstone point and still be the
# town it is bound in.
BIND_MAILBOX_YARDS = 60.0
# How long after the hearth rows the leader is left alone: a walk written
# during the ten second cast moves him and interrupts it.
HEARTH_SECONDS = 45.0

# How close counts as arrived at the hub. The worldserver releases a ground-aim
# walk at 25 yards and restores the leader's previous movement. The bridge
# samples every 30 seconds, so 35 yards catches the completed walk before the
# leader wanders away. Mailbox operations keep their own in-range checks.
HUB_YARDS = 35.0
# THE ARRIVAL IS A FEW SECONDS WIDE. The module completes the walk at the aim
# and hands the leader back to its quest drive at once, so a leader read 30
# seconds apart is read at the hub almost never (wow-dev 2026-11-17: arrived
# 09:00:33, 2,000 yards away by 09:08, the errand still in GO and no sale
# written). Within this many yards the bridge watches the leader closely.
ARRIVAL_WATCH_YARDS = 300.0
ARRIVAL_POLL_SECONDS = 3.0
ARRIVAL_WATCH_SECONDS = 24.0


def watching_arrival(hub: dict, standing) -> bool:
    """Is the leader near enough the hub that its arrival could be missed?"""
    return in_range(hub, standing, ARRIVAL_WATCH_YARDS)


GATHER_YARDS = 12.0

# THE FAMILY MAGE'S PORTAL TO THE BANK (bankportal.py). The module asks a mage
# for a portal on a 15 second poll, up to three times, casts for ten seconds and
# sends the leader through first. The aim itself is written one pass later. A
# leader not at the landing after this long, or this far from home on foot, is on
# no portal, and the errand goes on at home.
PORTAL_SECONDS = 180.0
PORTAL_STRAY_YARDS = 300.0
# This near its banker the leader has landed; the rest is a walk in the city.
LANDED_YARDS = 900.0

# The entry test: gear in the post, or a member this short of slots (or with
# no main hand) with at least this much of its own gold, or a sibling with
# START_FAMILY_PURSE to fund it.
START_EMPTY_SLOTS = 3
START_PURSE = 20000
START_FAMILY_PURSE = 100000


@dataclass(frozen=True)
class State:
    """One family's errand. `step` indexes `steps` while in STEPS."""

    phase: str = IDLE
    started: float = 0.0
    phase_since: float = 0.0
    step: int = 0
    hub: dict = field(default_factory=dict)
    ended: float = 0.0
    why: str = ""
    hearth_until: float = 0.0
    # Spaces follower regroup hearths without blocking the leader's own aim
    # when the leader is not casting (#3616).
    regroup_until: float = 0.0
    # Members left out of this errand because they cannot come: refused
    # 'in combat' or hearth cast never started HEARTH_NO_CAST_LIMIT times (#3616).
    left_out: frozenset = field(default_factory=frozenset)
    # A dungeon run was seen after this errand ended (note_run): its bags are
    # new, so a bag-room errand is not held back by the cooldown (#2116).
    ran_since: bool = False
    # The errand was released because its walk never landed (#2116): the next
    # one may start after UNLANDED_RETRY_SECONDS, not the whole cooldown.
    unlanded: bool = False
    # The nearest the leader has stood to the hub on this walk, and when (the
    # GO stall bound). Negative `go_best` means no reading yet.
    go_best: float = -1.0
    go_best_at: float = 0.0
    # The errand has written the leader's aim at least once on this walk, and
    # how many times the aim was found cleared since the leader last gained
    # GO_PROGRESS_YARDS (#2151): a walk that restarts is not a walk.
    go_aimed: bool = False
    # When the aim last went into the leader's empty column: the walk it began
    # is judged only on what the module's book said after that (#4312).
    go_aimed_at: float = 0.0
    go_restarts: int = 0
    # How a bag-room errand makes room: '' is the vendor, else ROUTE_BANKER or
    # ROUTE_VAULT (`bank_route`). The hub is then that counter, not a mailbox.
    route: str = ""
    # The hub the family left, or is leaving, by its mage's portal (`cross`), and
    # whether the leader is still to land. Empty for every other errand.
    home: dict = field(default_factory=dict)
    crossing: bool = False
    # What the errand went to town for, once it ended: `end` writes the
    # release over `why`.
    went_for: str = ""

    @property
    def sought(self) -> str:
        """What the errand is or was for, whether it still runs or ended."""
        return self.went_for or self.why

    @property
    def active(self) -> bool:
        return self.phase in (GO, GATHER, STEPS)

    @property
    def steps(self) -> tuple:
        return steps_for(self.why, self.route)

    @property
    def current_step(self) -> str:
        if self.phase != STEPS or self.step >= len(self.steps):
            return ""
        return self.steps[self.step]


def solo_bank_due(since: dict, state: State, floor, now: float) -> tuple:
    """Wait a full errand cooldown at the floor after the family missed (#3731).

    One clock per member: a newly full bag cannot inherit a sibling's wait.
    A run or reaching a banker together gives the family first choice again.
    An errand for something else made no room and tried to make none, so it
    starts no wait and ends none.
    """
    if (
        not state.ended
        or state.ran_since
        or (state.route == ROUTE_BANKER and not state.unlanded)
    ):
        since.clear()
        return ()
    for name in since.keys() - set(floor):
        del since[name]
    if state.sought == BAG_PRESSURE_WHY:
        for name in floor:
            since.setdefault(name, now)
    return tuple(
        name for name in floor if now - since.get(name, now) >= COOLDOWN_SECONDS
    )


def note_run(state: State) -> State:
    """`state` once a dungeon run has been seen after its errand ended."""
    if state.active or not state.ended or state.ran_since:
        return state
    return replace(state, ran_since=True)


def run_wait_until(
    state: State,
    now: float,
    *,
    run_queued: bool,
    no_room: bool = False,
    ordered: float = 0.0,
    bag_withheld: bool = False,
) -> float:
    """When the door may claim this family again, or 0.0 when it may now.

    The door waits only while a run is queued for the family, its last errand
    has ended, and no run has opened since (`ran_since`). A member with no free
    bag slot at all (`no_room`) cannot loot, which is a real blocker, so after
    an errand that reached its counter it is not made to wait; being under the
    comfortable floor is not that.

    A WALK THAT NEVER LANDED WAS THE TRY (#4106). `no_room` skips the wait
    only after an errand that reached its counter. One released `unlanded`
    made no room, and starting it again UNLANDED_RETRY_SECONDS later only
    takes the traveller from the campaign and every other pass once more:
    wow-dev 2026-12-11, Tug's family, two members at 0 free slots, cycled a
    bag-room errand it could not land for 8.5 hours.

    EXCEPT WHEN THE QUEUED RUN ITSELF IS WITHHELD FOR BAG ROOM (#2571): if
    `bag_withheld` is true and the last errand never reached its town
    (`state.unlanded`), waiting for the run deadlocks both sides, so return 0.0.

    THE WAIT STARTS AGAIN WHEN THE QUEUE SENDS THE FAMILY IN (#4500). `ordered`
    is when it wrote the dungeon job whose run has not opened yet, 0.0 for none.
    Counted from the last errand alone, the wait could end minutes after that
    order, and the errand took the dungeon job off again. The queue asked every
    member's room before it wrote the job, so `no_room` does not cut this short.
    """
    if bag_withheld and state.unlanded:
        return 0.0
    if run_queued and not state.active and ordered:
        until = ordered + RUN_WAIT_SECONDS
        if now < until:
            return until
    if no_room and not state.unlanded:
        return 0.0
    if not run_queued or state.active or not state.ended:
        return 0.0
    if state.ran_since:
        return 0.0
    until = state.ended + RUN_WAIT_SECONDS
    return until if now < until else 0.0


def sale_waits(count: int, set_off, sold: bool) -> bool:
    """Would a trip for bag room now sell something the last one did not (#4485)?

    `count` is the stacks the family's vendor pass would sell now, `set_off`
    the same count when the family's last bag-room errand started (None when
    none is known), and `sold` whether a vendor bought anything from the family
    since. A trip that sold nothing is not repeated for the same stacks: the
    count must have grown, or the long cooldown stands.
    """
    if count <= 0:
        return False
    return set_off is None or sold or count > set_off


def should_start(
    state: State,
    *,
    now: float,
    in_run: bool,
    mail_gear: dict,
    facts: dict,
    supply_gaps: tuple = (),
    stalled: float = 0.0,
    bag_pressure_needed: bool = False,
    floor_sale: bool = False,
    loop_why: str = "",
) -> str:
    """Why this family should go to town now, or '' when it should not.

    `loop_why` is the profession loop's reason (profloop.py, #2419): a family
    an operator put in the loop goes when the loop says, cooldown or not. The
    loop's own phases bound how often that is; the cooldown was holding a
    family in its gathering phase with full bags for two hours.

    `mail_gear` is `mailrun.gear_waiting` (name -> letters of wearable gear in
    the post). `facts` is the gear facts per member (`equipped` slot names and
    `purse`). `supply_gaps` lists food/drink shortages the towntrip planner
    cannot cover by conjuring or handing over a stack. A family inside a
    dungeon run, on an errand already, or inside the cooldown since its last
    one does not go.

    `stalled` is how long the family's campaign has gone without a run
    (bridge._queue_stall_floor). `bag_pressure_needed` means the queued
    campaign is still held because the world would evacuate the family for
    lack of bag room. That hold cannot use the ordinary run ceiling: the same
    world-side bag check would evacuate the family as soon as it entered. It
    starts this bounded town errand instead, even when the queue has already
    waited past HOLD_CEILING_SECONDS.

    Other errand reasons remain behind the run ceiling (wow-dev 2026-09-29).
    The gear gate lets a campaign go once it has waited HOLD_CEILING_SECONDS;
    this errand must not take its job off `dungeon` after that release and hold
    it for up to another hour.

    `floor_sale` means a released hold has stacks to sell, or `sale_waits`,
    and shortens the cooldown to FLOOR_SALE_COOLDOWN_SECONDS.
    """
    if state.active or in_run:
        return ""
    if loop_why:
        # A WALK THAT NEVER LANDED IS NOT ASKED FOR AGAIN AT ONCE. The loop
        # re-asks on every cycle while a member sits under its bag target, and
        # this branch used to skip the unlanded backoff below, so the next
        # errand re-took the family's one travel column the cycle after the
        # last one gave it up, and the ordinary sale trip was refused it for
        # hours (wow-dev 2026-11-14, 1200s walks back to back).
        if (
            state.unlanded
            and state.ended
            and now - state.ended < LOOP_UNLANDED_RETRY_SECONDS
        ):
            return ""
        return loop_why
    cooldown = FLOOR_SALE_COOLDOWN_SECONDS if floor_sale else COOLDOWN_SECONDS
    if state.unlanded:
        # AN ERRAND THAT NEVER REACHED A COUNTER DID NOTHING TO REST ON (#2116).
        # wow-dev 2026-11-09: the walk to a vendor released at 04:57 after 20
        # minutes, and the family went back to questing with full bags for the
        # rest of a 30 minute to two hour cooldown. The aim that failed is not
        # chosen again (AIM_MEMORY_SECONDS), so the retry goes elsewhere.
        cooldown = min(cooldown, UNLANDED_RETRY_SECONDS)
    if state.ended and now - state.ended < cooldown:
        # A RUN SINCE THE LAST ERRAND ENDED MADE ITS BAGS NEW (#2116). The
        # cooldown keeps two errands from running back to back on one set of
        # bags; it was holding a family at the floor for the rest of two hours
        # after a run (wow-dev 2026-11-09: 24 minutes idle with a member at no
        # free slots, until a bridge restart forgot the cooldown and the errand
        # began at once). Only the bag-room errand skips it.
        if not (bag_pressure_needed and state.ran_since):
            return ""
    if bag_pressure_needed:
        return BAG_PRESSURE_WHY
    if stalled >= HOLD_CEILING_SECONDS:
        return ""
    waiting = sorted(n for n, count in (mail_gear or {}).items() if count > 0)
    if waiting:
        return MAIL_WHY + ", ".join(waiting)
    short = short_of_gear(facts)
    if short:
        return "%s short of gear with gold to spend" % ", ".join(short)
    if supply_gaps:
        return "family short of usable supplies: %s" % ", ".join(supply_gaps)
    return ""


# SLOTS THAT ARE NOT EMPTY GEAR (#1375). A two-hander fills the off hand too:
# the weapon subclasses that take both hands are gearup.TWO_HAND_SUBCLASSES
# (pinned equal by a test, since this module imports nothing). And the ranged
# slot of a paladin, shaman, druid or death knight holds a relic, which no
# vendor in the levelling range sells. A paladin wielding a two-handed axe
# read "4 empty" for its off hand, two trinkets and relic, so a gear errand
# started every cooldown for a shortfall no town counter could fill, and each
# one held the family in town for half an hour.
TWO_HAND_SUBCLASSES = frozenset({1, 5, 6, 8, 10, 20})
RELIC_CLASSES = frozenset({"paladin", "shaman", "druid", "death_knight"})


def _two_hander(worn) -> bool:
    return (
        isinstance(worn, dict)
        and int(worn.get("item_class") or 0) == 2
        and int(worn.get("item_subclass") or -1) in TWO_HAND_SUBCLASSES
    )


def _shortfall(fact: dict) -> str:
    """'no weapon', 'N empty', or '' for a member not short of gear."""
    equipped = fact.get("equipped", {})
    if "mainhand" not in equipped:
        return "no weapon"
    worn = [s for s in equipped if s not in ("shirt", "tabard")]
    if "offhand" not in equipped and _two_hander(equipped.get("mainhand")):
        worn.append("offhand")
    if "ranged" not in equipped and fact.get("class") in RELIC_CLASSES:
        worn.append("ranged")
    empty = 17 - len(worn)
    return "%d empty" % empty if empty >= START_EMPTY_SLOTS else ""


def short_of_gear(facts: dict) -> list:
    """'Name (why)' for each member short of gear with gold to shop with: its
    own START_PURSE, or a sibling with START_FAMILY_PURSE to fund it."""
    facts = facts or {}
    richest = max((int(f.get("purse") or 0) for f in facts.values()), default=0)
    funded = richest >= START_FAMILY_PURSE
    out = []
    for name, fact in sorted(facts.items()):
        why = _shortfall(fact)
        if why and (funded or int(fact.get("purse") or 0) >= START_PURSE):
            out.append("%s (%s)" % (name, why))
    return out


def start(now: float, hub: dict, why: str, hearthed: bool = False) -> State:
    """A new errand, walking to `hub` (a mailbox spawn row). `hearthed` is
    whether hearth rows were written for it this tick."""
    return State(
        phase=GO,
        started=now,
        phase_since=now,
        hub=dict(hub),
        why=why,
        hearth_until=now + HEARTH_SECONDS if hearthed else 0.0,
    )


def choose_hub(bind_hub: dict, capital_hub: dict, leader_at, why: str = "") -> dict:
    """The errand's hub: the head's home town, or a capital he is already in.

    `bind_hub` is the mailbox by the head's hearthstone point ({} when none is
    within BIND_MAILBOX_YARDS of it), `capital_hub` the mailbox by the nearest
    auctioneer of the family's own house on the head's map ({} when none),
    `leader_at` the head's snapshot row. A capital wins only when the head is
    already within a walk of it; otherwise home, which a hearthstone reaches
    from anywhere. With no home mailbox, the capital as before.

    A BAG-ROOM ERRAND STAYS ON THE HEAD'S CONTINENT (wow-dev 2026-10-24). The
    family's door was Razorfen Downs and its stones were bound in Stormwind, so
    every bag-room errand crossed the sea and crossed back. When `why` is the
    bag-room errand and the home mailbox is on another map than the head while
    a capital mailbox is on his own, the capital wins: the family shops where
    its campaign door is and goes straight back.
    """
    if (
        why == BAG_PRESSURE_WHY
        and bind_hub
        and capital_hub
        and not _same_map(bind_hub, leader_at)
        and _same_map(capital_hub, leader_at)
    ):
        return dict(capital_hub)
    if capital_hub and in_range(capital_hub, leader_at, WALK_YARDS):
        return dict(capital_hub)
    return dict(bind_hub or capital_hub or {})


# The four continent maps. A head on any other map with a door in
# entrances.json stands inside that dungeon.
CONTINENT_MAPS = frozenset({0, 1, 530, 571})


def errand_standing(leader_at, entrances):
    """Where the head stands for choosing the errand's capital and hub.

    His own snapshot row on a continent, and the dungeon's entrance on its
    continent ({map_id, pos_x, pos_y}) when he stands inside an instance that
    `entrances` (entrances.json: dungeon map id -> {map, x, y}) names. An
    instance with no known entrance, or no reading at all, is his row as read.

    THE CAPITAL OF A HEAD INSIDE AN INSTANCE IS ON ITS DOOR'S CONTINENT (wow-dev
    2026-10-24). The family worked Razorfen Downs (map 129) and was bound in
    Stormwind. The capital was looked up on map 129, which has no auctioneer,
    so the bag-room errand found no capital and crossed the sea to Stormwind
    again. From the door, the capital and the continent check in choose_hub
    both read Kalimdor.
    """
    if not leader_at:
        return leader_at
    try:
        map_id = int(leader_at.get("map_id"))
    except (TypeError, ValueError):
        return leader_at
    if map_id in CONTINENT_MAPS:
        return leader_at
    door = (entrances or {}).get(str(map_id))
    if not door:
        return leader_at
    try:
        return {
            "map_id": int(door["map"]),
            "pos_x": float(door["x"]),
            "pos_y": float(door["y"]),
        }
    except (KeyError, TypeError, ValueError):
        return leader_at


def to_hearth(
    hub: dict, positions: dict, names, hearthed=frozenset(), binds=None
) -> list:
    """The members who use their hearthstone to reach `hub`, sorted.

    A member read on another map or further than WALK_YARDS from it. Only for
    a hub by the hearthstone point (`hub["bind"]`); a member with no fresh
    reading (offline) and one that hearthed inside the stone's cooldown
    (`hearthed`) are left to the walk.

    A HEARTHSTONE LANDS AT THE CASTER'S OWN BIND, NOT AT THE HUB (wow-dev
    2026-09-29). The hub is the mailbox by the HEAD's bind, and four members
    bound in Ratchet were sent to a Stormwind hub by "hearth there first": they
    landed in the Barrens, the head stayed in Stormwind, and the family was
    split across two continents where nothing in the module can rejoin it.
    `binds` (name -> situation.Point, from bridge._movement_reads) says where
    each stone lands, and only a member whose stone lands within WALK_YARDS of
    the hub casts. A member whose bind is unknown or elsewhere stays where it
    is, with the rest of the family. No `binds` at all reads as every bind
    unknown, so nobody casts: a state it cannot read is never a landing.
    """
    if not hub or not hub.get("bind"):
        return []
    out = []
    stranded = []
    for name in sorted(names):
        at = (positions or {}).get(name)
        if not at or name in hearthed:
            continue
        if not _bound_at(hub, (binds or {}).get(name)):
            # Its stone would land somewhere else. On the hub's own map it
            # walks with the family; on another it is cut off from the hub.
            if not _same_map(hub, at):
                stranded.append(name)
            continue
        if not in_range(hub, at, WALK_YARDS):
            out.append(name)
    # NOBODY CASTS IF CASTING WOULD SPLIT THE FAMILY. A member bound at the hub
    # who lands there while another, on a different map and bound elsewhere,
    # cannot follow leaves the two on separate continents.
    if out and stranded:
        return []
    return out


def hub_reachable(hub: dict, positions: dict, leader: str, casting) -> bool:
    """Can the head get to `hub`: he casts, or he is on its map to walk."""
    if leader in casting:
        return True
    return _same_map(hub, (positions or {}).get(leader))


def _same_map(spot: dict, standing) -> bool:
    if not spot or not standing:
        return False
    try:
        return int(spot.get("map_id")) == int(standing.get("map_id"))
    except (TypeError, ValueError):
        return False


def _bound_at(hub: dict, bind) -> bool:
    """Does a hearthstone bound at `bind` (a point with map, x, y) land within
    a walk of `hub`?"""
    if bind is None:
        return False
    try:
        if int(hub.get("map_id")) != int(bind.map):
            return False
        dx = float(hub.get("x")) - float(bind.x)
        dy = float(hub.get("y")) - float(bind.y)
    except (TypeError, ValueError, AttributeError):
        return False
    return dx * dx + dy * dy <= WALK_YARDS**2


# THE WALK THAT NEVER LANDS IS NOT TRIED AGAIN (wow-overseer#2065). A family
# held for bag room stood in the south of the Eastern Kingdoms with its capital
# 4,874 yards away. The walk was released at GO_SECONDS before any counter,
# and the same capital was chosen again each cooldown, so the sale that ends
# the hold was never reached for seven hours. A bag-room errand now aims at the
# nearest vendor on the head's map when its default hub is a long walk off, and
# a hub released as "did not land" is skipped for AIM_MEMORY_SECONDS.
DID_NOT_LAND = "did not land"
# How soon an errand whose walk never landed may be tried again, at another aim.
UNLANDED_RETRY_SECONDS = 300.0
# The profession loop's errand, after a walk that never landed, waits this
# long: several cycles of the ordinary sale pass (300s each), which then has
# the traveller to itself.
LOOP_UNLANDED_RETRY_SECONDS = 1800.0
# A walk whose leader gained less than GO_PROGRESS_YARDS toward the hub in
# GO_STALL_SECONDS is not walking: the module is holding him still (a regroup
# for a straggler, a hold of its own) and waiting out the whole GO_SECONDS
# keeps the column from every other pass. The module's own regroup hold yields
# to an errand after 300s, so this is longer than that.
GO_STALL_SECONDS = 600.0
GO_PROGRESS_YARDS = 20.0
# The aim written for the leader found cleared, and written again, this many
# times without the leader gaining GO_PROGRESS_YARDS: the world is refusing the
# walk, and a fifth identical try is not a plan (#2151).
GO_RESTART_BOUND = 4
# The same for a walk the module itself ended, by giving it up or on arrival
# (#4106). Its second try is a real walk (HANDBACK_GAP_SECONDS), so the second
# end is an answer: 7 errands given up on the way were written four times each
# and none landed.
GO_ENDED_BOUND = 2
# HOW LONG A HANDED-BACK AIM STAYS OUT OF THE COLUMN (#4106). The module does not
# begin an aim it has put down until one poll of its travel drive, every 5
# seconds, finds the column without it, or 15 minutes pass. Written back in the
# same instant the aim was never seen gone, and nobody walked.
HANDBACK_GAP_SECONDS = 8.0
AIM_MEMORY_SECONDS = 4 * 3600.0
# Two aims this close on one map are the same aim (a town square's counters).
AIM_SAME_YARDS = 120.0
# A default hub nearer than this stays the aim; a vendor is preferred only
# when the hub is a journey (the module's own WALK_YARDS).
VENDOR_FIRST_YARDS = WALK_YARDS
# Vendor spawns within this of each other are one stop, not a list of choices.
VENDOR_STOP_YARDS = 120.0


def unlanded_aim(old: State, new: State) -> dict:
    """The hub of an errand that `advance` just released for a walk that never
    landed ({} for every other transition)."""
    if old.phase == GO and new.phase == DONE and DID_NOT_LAND in new.why:
        return dict(old.hub)
    return {}


def remember_released(released, hub: dict, now: float) -> list:
    """`released` ([(hub, when)]) with `hub` added at `now`, and every entry
    older than AIM_MEMORY_SECONDS dropped."""
    kept = [(h, at) for h, at in released or () if now - at < AIM_MEMORY_SECONDS]
    if hub:
        kept.append((dict(hub), now))
    return kept


def released_key(names) -> str:
    """The subject one family's released hubs are kept under."""
    return "|".join(sorted(names))


def released_memo(released, offset: float) -> list:
    """`released` for the memo store, each time as wall time (`offset` is wall
    time minus monotonic time), so a restart does not forget it (#4106)."""
    return [[dict(hub), at + offset] for hub, at in released]


def released_from_memo(value, offset: float) -> list:
    return [(dict(hub), float(at) - offset) for hub, at in value]


def released_clock(released) -> float:
    """When the last hub was released."""
    return max(at for _hub, at in released)


def _planar(spot, other) -> float:
    """Yards between two {map_id, x, y} spots; inf on another map or unread."""
    try:
        if int(spot.get("map_id")) != int(other.get("map_id")):
            return float("inf")
        dx = float(spot.get("x")) - float(other.get("x"))
        dy = float(spot.get("y")) - float(other.get("y"))
    except (TypeError, ValueError, AttributeError):
        return float("inf")
    return (dx * dx + dy * dy) ** 0.5


def _was_released(spot: dict, released, now: float) -> bool:
    return any(
        now - at < AIM_MEMORY_SECONDS and _planar(spot, h) <= AIM_SAME_YARDS
        for h, at in released or ()
    )


def unreachable_hub(why: str, hub: dict, released, now: float) -> bool:
    """Whether an errand for `why` must not start because its `hub` is one a
    walk was released from as "did not land" in the last AIM_MEMORY_SECONDS.

    A NEED THE TOWN CANNOT MEET IS NOT A TRIP (#1261). Only a bag-room errand
    moves off a released hub (`choose_aim`); a gear, mail or supply errand has
    no other aim, so the same capital mailbox was walked to again every
    UNLANDED_RETRY_SECONDS. wow-dev: a family whose bought gear waited in the
    post started the errand, stood still some 800 yards out until the stall
    bound released it, and started it again five minutes later, for hours.
    The memory expires on its own clock, and the next try may land.
    """
    if not hub or room_errand(why):
        return False
    return _was_released(hub, released, now)


def vendor_stops(rows, side: int = 0, kind: str = "vendor") -> list:
    """Vendor spots from creature rows ({map_id, x, y, name, enemy_group}),
    nearest first as given, one per VENDOR_STOP_YARDS, none of the side that
    attacks the family (`side` is situation.side_mask; 0 when unread). The
    same read serves bankers: pass kind="banker" for the label."""
    out = []
    for row in rows or ():
        try:
            if situation.hostile(row.get("enemy_group"), side) is True:
                continue
            spot = {
                "map_id": int(row["map_id"]),
                "x": float(row["x"]),
                "y": float(row["y"]),
                "z": float(row.get("z") or 0.0),
            }
        except (KeyError, TypeError, ValueError):
            continue
        if any(_planar(spot, kept) <= VENDOR_STOP_YARDS for kept in out):
            continue
        spot["place"] = "the %s %s" % (kind, row.get("name") or "nearby")
        out.append(spot)
    return out


# GROUND THE FAMILY DIED ON IS NOT A WALK (wow-overseer#2271). The nearest vendor
# was chosen by straight-line yards alone, and the walk to it crossed ground
# where the family had died that day; the leader died on it again and the
# module ended the errand. A stop with this many of the family's recent deaths
# within DEATH_CORRIDOR_YARDS of the line from the head to it is passed over.
DEATHS_MAKE_A_STOP_LETHAL = 2
DEATH_CORRIDOR_YARDS = 300.0


def _near_line(spot: dict, a: dict, b: dict) -> float:
    """Yards from `spot` to the segment a-b on one map; inf on another map."""
    try:
        if int(spot.get("map_id")) != int(a.get("map_id")):
            return float("inf")
        px, py = float(spot["x"]), float(spot["y"])
        ax, ay = float(a["x"]), float(a["y"])
        bx, by = float(b["x"]), float(b["y"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return float("inf")
    dx, dy = bx - ax, by - ay
    span = dx * dx + dy * dy
    t = 0.0 if span == 0 else ((px - ax) * dx + (py - ay) * dy) / span
    t = max(0.0, min(1.0, t))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def _deaths_along(stop: dict, here: dict, deaths) -> int:
    return sum(
        1 for d in deaths or () if _near_line(d, here, stop) <= DEATH_CORRIDOR_YARDS
    )


def lethal_stop(stop: dict, here: dict, deaths) -> bool:
    """Whether the family's recent deaths ({map_id, x, y}) lie along the line
    from `here` to `stop`. Straight-line, as the rest of the aim choice is: it
    knows deaths, not routes. The line starts where the head stands, so deaths
    within the corridor of the head count against every stop on the map and the
    family hearths instead, which is intended."""
    return _deaths_along(stop, here, deaths) >= DEATHS_MAKE_A_STOP_LETHAL


def lethal_stops(stops, here: dict, deaths) -> list:
    """[(stop, deaths along the walk)] for every stop `lethal_stop` passes
    over, so the bridge can say each one. Pure."""
    out = []
    for stop in stops or ():
        count = _deaths_along(stop, here, deaths)
        if count >= DEATHS_MAKE_A_STOP_LETHAL:
            out.append((stop, count))
    return out


def with_leader(names, positions: dict, leader: str, everyone: bool = False) -> list:
    """The members an errand's counter can serve: those standing within
    WALK_YARDS of the leader on its map, the leader included.

    A member thousands of yards off cannot reach a counter the leader walks to
    alone (the walk is not gathered, and the module's catch-up takes tens of
    minutes), so its stacks must not choose the counter: a vendor aim justified
    by stacks nobody present holds sells nothing and the errand repeats. With
    `everyone` (the head's stone brings the family to the hub) all are served.
    A member with no reading is not here.
    """
    if everyone:
        return sorted(names)
    at = (positions or {}).get(leader)
    if not at:
        return sorted(names)
    here = {
        "map_id": at.get("map_id"),
        "x": at.get("pos_x"),
        "y": at.get("pos_y"),
    }
    return sorted(
        n
        for n in names
        if n == leader or in_range(here, (positions or {}).get(n), WALK_YARDS)
    )


def out_of_reach(names, positions: dict, leader: str, brought=()) -> list:
    """Those of `names` an errand's counter could not serve, sorted.

    A member `with_leader` finds near the leader is in reach, and so is one
    whose stone lands at the counter (`brought`). A leader or a member with no
    reading holds nothing back, so it is never named.
    """
    if not (positions or {}).get(leader):
        return []
    reach = {*with_leader(names, positions, leader), *brought}
    return sorted(n for n in names if n not in reach and positions.get(n))


# Past this a member is not walked back to its leader: the module's catch-up
# goes on foot no farther (CATCH_UP_FOOT_LIMIT_YARDS).
SCATTERED_YARDS = 1500.0


def gathers_at_home(why: str, home: dict, names, positions: dict, leader: str) -> tuple:
    """The members a bag-room errand can only reach by going home, sorted.

    A FAMILY SPREAD OVER TWO CONTINENTS HAS ONE PLACE IN COMMON (#2117). A
    bag-room errand stays on the leader's continent (`choose_hub`), which is
    right for a family that stands together. With members across the sea no
    counter near the leader serves them, so the errand was refused each time it
    was asked and the bags stayed full until the family had walked and sailed
    together again. The inn they share is one cast away for each of them.

    Empty unless this is the bag-room errand, `home` is the leader's own
    hearthstone point, and somebody stands on another map than the leader or
    past SCATTERED_YARDS of it. The caller still asks whether every stone casts.
    """
    at = (positions or {}).get(leader)
    if why != BAG_PRESSURE_WHY or not at or not (home or {}).get("bind"):
        return ()
    here = {
        "map_id": at.get("map_id"),
        "x": at.get("pos_x"),
        "y": at.get("pos_y"),
    }
    return tuple(
        sorted(
            n
            for n in names
            if n != leader
            and positions.get(n)
            and not in_range(here, positions[n], SCATTERED_YARDS)
        )
    )


def floor_out_of_reach(
    why: str, floor, positions: dict, leader: str, brought=()
) -> list:
    """The members at the bag floor, when an errand could serve none of them.

    THE START ASKS WHAT THE COUNTER ASKS (#4106). The counter is chosen by the
    members `with_leader`, but the errand started on the whole family's bags,
    so one full member a continent away sent the leader to town for nothing,
    again after every cooldown. One full member in reach, or one whose stone
    lands at the counter (`brought`), is reason enough to go. A leader or a
    member with no reading holds nothing back: [] then, and the errand starts.
    An errand for any other reason is never judged here; letters of bought gear
    are judged before they become a reason (bridge._letters_the_errand_serves).
    """
    if why != BAG_PRESSURE_WHY:
        return []
    away = out_of_reach(floor, positions, leader, brought)
    return away if len(away) == len(floor) else []


def bank_first(
    why: str,
    sellable,
    bank_routed: int,
    free_slots=None,
    deposits=None,
    *,
    deposit_start=False,
) -> bool:
    """Whether a bag-room errand should make its room at the bank, not a vendor.

    True for the bag-room errand when every member's sellable count is read and
    their sum is zero (a vendor would buy nothing) while the item plan routes
    at least one stack to the bank. An unread member keeps the vendor, as an
    unread count always has. `sellable` is {member: count or None}.

    With `free_slots` read too ({member: free slots}), the bank also goes
    first when a vendor cannot free the floor: no member at or under
    FLOOR_FREE_SLOTS would be lifted past it by selling everything a vendor
    would take (free + sellable stays at or under the floor). One sellable
    stack anywhere used to veto the bank for ever, even the leader's own
    stacks when he had room to spare, while the plan routed the family's
    room to the bank: the errands walked to a vendor, sold a few of his
    stacks, and the bank step ran at a hub with no banker (#3805). On this
    judgement a member carrying a stack a vendor would buy, with no
    free-slot reading, keeps the vendor, as an unread count always has; a
    member with nothing to sell cannot be lifted whatever his free count,
    so his reading is not needed. A member a vendor CAN lift past the
    floor keeps the vendor when no deposit is read for a member at the
    floor whom that sale cannot lift. `deposits` is {member: count} of the
    plan's bank moves, beside the family total. A mixed family (one member
    liftable, one not) banks first only for a deposit of a member at the
    floor a sale cannot lift, and the vendor is the second step. Counts
    that were not read (`deposits` left out) keep the vendor for that mixed
    case. A floor deposit can exist even when the item plan has no bank
    moves. A campaign hold reopened by that deposit remembers its reason
    (`deposit_start`) even if the cached plan expires on the way to this
    choice. The lift test is
    bag_pressure's own (family_sale_slots): only a reading inside
    0..FLOOR_FREE_SLOTS can be lifted past it.
    """
    if deposit_start and why == BAG_PRESSURE_WHY:
        return True
    if not room_errand(why):
        return False
    counts = list((sellable or {}).values())
    if not counts or any(c is None for c in counts):
        return False
    if int(bank_routed or 0) <= 0:
        return _deposit_for_a_member_the_sale_cannot_lift(
            sellable, free_slots, deposits
        )
    if sum(int(c) for c in counts) == 0:
        return True
    if free_slots is None:
        return False
    if _vendor_cannot_free_the_floor(sellable, free_slots):
        return True
    return _deposit_for_a_member_the_sale_cannot_lift(sellable, free_slots, deposits)


def _vendor_cannot_free_the_floor(sellable, free_slots) -> bool:
    """Whether no member's vendor sale lifts them past the bag floor.

    A member carrying nothing a vendor would buy cannot be lifted, so his
    free-slot reading is not needed. A member carrying a stack with no
    free-slot reading keeps the vendor. The lift test is
    bag_pressure.family_sale_slots' own: only a reading inside
    0..FLOOR_FREE_SLOTS can be lifted past the floor, so a reading outside
    that range is not a member the vendor frees.
    """
    for name, count in (sellable or {}).items():
        if int(count) == 0:
            continue
        free = free_slots.get(name)
        if not isinstance(free, int):
            return False
        if 0 <= free <= FLOOR_FREE_SLOTS and free + int(count) > FLOOR_FREE_SLOTS:
            return False
    return True


def deposit_only_at_floor(sellable, free_slots) -> bool:
    """Whether any member at the floor can only be helped by a deposit.

    A reading inside 0..FLOOR_FREE_SLOTS whose sale cannot lift it past the
    floor (free + sellable stays at or under it, including nothing to sell).
    An unread sellable count is not that member. A free count outside the
    floor is not at the floor.
    """
    for name, count in (sellable or {}).items():
        if count is None:
            continue
        try:
            count = int(count)
        except (TypeError, ValueError):
            continue
        free = (free_slots or {}).get(name)
        if (
            isinstance(free, int)
            and 0 <= free <= FLOOR_FREE_SLOTS
            and free + count <= FLOOR_FREE_SLOTS
        ):
            return True
    return False


def bag_reading(names, free_slots, sellable=None) -> tuple:
    """A comparable reading of these bags: name, free slots, sellable count.

    Unread counts stay None, so a later read is a different reading.
    """
    sellable = sellable or {}
    free_slots = free_slots or {}
    return tuple(
        sorted((str(name), free_slots.get(name), sellable.get(name)) for name in names)
    )


def errand_note_holds(noted_at, now) -> bool:
    """Whether a bag note taken at `noted_at` still blocks a start at `now`.

    A note is taken when the errand reaches its first counter. It holds for
    ERRAND_BAG_NOTE_SECONDS and then the same bags may start again.
    """
    if noted_at is None:
        return False
    try:
        age = float(now) - float(noted_at)
    except (TypeError, ValueError):
        return False
    return 0 <= age < ERRAND_BAG_NOTE_SECONDS


def stuck_hold_may_start(prior, reading, *, deposit: bool, sale: bool) -> bool:
    """Whether a stuck hold may start an errand on this bag reading.

    One start when a member at the floor can only be helped by a deposit,
    or when a sale would make room. The reading the last errand noted, once
    it had reached its first counter, does not start another. A changed
    free slot or sellable count may start again. `prior` is that earlier
    reading, or None when no note holds. A sale that reopens does not ask
    this: the start path leaves that sale alone.
    """
    if prior is not None and prior == reading:
        return False
    return bool(deposit or sale)


def _deposit_for_a_member_the_sale_cannot_lift(sellable, free_slots, deposits) -> bool:
    """Whether a stuck floor member has a deposit of their own.

    Counts that were not read (`deposits` not a dict)
    keep the vendor. A seller with no free-slot reading keeps the vendor.
    A deposit counts only for a member at the floor whose sale cannot lift
    them past it.
    """
    if not isinstance(deposits, dict):
        return False
    slots = free_slots or {}
    for name, count in (sellable or {}).items():
        if int(count) > 0 and not isinstance(slots.get(name), int):
            return False
    for name, count in (sellable or {}).items():
        free = slots.get(name)
        if not (isinstance(free, int) and 0 <= free <= FLOOR_FREE_SLOTS):
            continue
        if free + int(count) > FLOOR_FREE_SLOTS:
            continue
        owned = deposits.get(name, deposits.get(str(name), 0))
        try:
            owned = int(owned or 0)
        except (TypeError, ValueError):
            continue
        if owned > 0:
            return True
    return False


def auction_first(why: str, sellable, auction_routed: int) -> bool:
    """Whether a bag-room errand should make its room at an auctioneer.

    True for the bag-room errand when every member's sellable count is read and
    their sum is at most AUCTION_FIRST_SELLABLE_MAX (a vendor cannot free the
    floor) while the item plan holds at least AUCTION_FIRST_MIN listings it
    would make. An unread member keeps the vendor. `sellable` is
    {member: count or None}.
    """
    if not room_errand(why) or int(auction_routed or 0) < AUCTION_FIRST_MIN:
        return False
    counts = list((sellable or {}).values())
    if not counts or any(c is None for c in counts):
        return False
    return sum(int(c) for c in counts) <= AUCTION_FIRST_SELLABLE_MAX


def auction_route(
    why: str,
    sellable,
    auction_routed: int,
    auctioneers,
    leader_at,
    released=(),
    now: float = 0.0,
    deaths=(),
    walled=None,
) -> tuple:
    """(route, spot, line): the auctioneer a bag-room errand aims at, or ('', {}, why).

    `auctioneers` are `vendor_stops(..., kind="auctioneer")` spots, already
    without the side that attacks the family. The same guards as the vendor and
    banker aims: a stop on another map, released unlanded lately, along ground
    the family died on, or one the town slot would refuse is passed over.
    """
    if not auction_first(why, sellable, auction_routed):
        return "", {}, ""
    if not leader_at:
        return "", {}, "the leader's position is unread, so the vendor stands"
    here = {
        "map_id": leader_at.get("map_id"),
        "x": leader_at.get("pos_x"),
        "y": leader_at.get("pos_y"),
    }
    walled = walled or (lambda _spot: False)

    def usable(spot) -> bool:
        return (
            _same_map(spot, leader_at)
            and not _was_released(spot, released, now)
            and not lethal_stop(spot, here, deaths)
            and not walled(spot)
        )

    near = [
        (_planar(s, here), i, s) for i, s in enumerate(auctioneers or ()) if usable(s)
    ]
    if not near:
        return "", {}, "no auctioneer is reachable; the vendor stands"
    _d, _i, spot = min(near, key=lambda t: (t[0], t[1]))
    return ROUTE_AUCTION, dict(spot), "the nearest reachable auctioneer"


# How near a banker must stand to a hub to be that hub's banker: the counters of
# a town stand together, and the bank step needs one within 8 yards of the
# members once they are gathered at the mailbox.
BANKER_AT_HUB_YARDS = 120.0


# The module limits counter keywords to this range. An errand walks to a
# banker's ground aim first and asks for the keyword only after arrival.
TOWN_SERVICE_YARDS = 1500.0


def banker_at_hub(hub: dict, bankers) -> bool:
    """Whether a banker spot (`vendor_stops(..., kind="banker")`) stands within
    BANKER_AT_HUB_YARDS of `hub` on its map."""
    if not hub:
        return False
    return any(
        _same_map(b, {"map_id": hub.get("map_id")})
        and _planar(b, hub) <= BANKER_AT_HUB_YARDS
        for b in (bankers or ())
    )


def _bank_detour_fits(here, spot, waypoint: str) -> bool:
    """Both legs of the surveyed ground aim share the same GO clock."""
    point = places.parse_ground_aim(waypoint)
    if not point:
        return False
    via = {"map_id": point[0], "x": point[1], "y": point[2]}
    return _planar(here, via) + _planar(via, spot) <= BANK_WALK_YARDS


def bank_route(
    why: str,
    sellable,
    bank_routed: int,
    hub: dict,
    bankers,
    vault,
    leader_at,
    released=(),
    now: float = 0.0,
    deaths=(),
    hearth_reaches: bool = False,
    walled=None,
    hub_has_banker: bool = True,
    free_slots=None,
    deposits=None,
    deposit_start=False,
    detour=None,
) -> tuple:
    """(route, spot, line): where a bag-room errand aims to make room at the bank.

    route is ROUTE_BANKER, ROUTE_VAULT, or '' for the existing vendor
    behaviour (then spot is {}). `bankers` are `vendor_stops(..., kind="banker")`
    spots, `vault` the nearest guild vault spawn row or None. The same guards
    that keep the vendor aim off ground the family died on apply to both: a
    stop is passed over when it was released unlanded lately, lies along ground
    the family died on (`lethal_stop`), or the town slot would refuse the walk
    (`walled`). The nearest otherwise usable banker can also serve when
    `detour` returns a surveyed ground aim and both legs together fit the
    same walk budget as a direct banker trip. With the head's stone
    reaching a bind hub the family casts there in one go, and that town's
    banker serves (#2329), when one stands there: `hub_has_banker` is False
    for a bind town that has none (a camp with
    a mailbox and vendors), and the stone then keeps no hub, so the nearest
    banker, then the vault, is the aim. Measured 2026-11-17: a family hearthed to
    such a camp and spent 48 minutes at counters that took nothing.
    """
    if not bank_first(
        why, sellable, bank_routed, free_slots, deposits, deposit_start=deposit_start
    ):
        return "", {}, ""
    if not leader_at:
        return "", {}, "the leader's position is unread, so the vendor stands"
    here = {
        "map_id": leader_at.get("map_id"),
        "x": leader_at.get("pos_x"),
        "y": leader_at.get("pos_y"),
    }
    walled = walled or (lambda _spot: False)
    if (
        hub
        and hub.get("bind")
        and hearth_reaches
        and hub_has_banker
        and not walled(hub)
    ):
        return ROUTE_BANKER, dict(hub), "the head's stone reaches its bind town"

    def usable(spot, limit) -> bool:
        return (
            _same_map(spot, leader_at)
            and _planar(spot, here) <= limit
            and not _was_released(spot, released, now)
            and not lethal_stop(spot, here, deaths)
        )

    near = sorted(
        (s for s in bankers or () if usable(s, BANK_WALK_YARDS)),
        key=lambda s: _planar(s, here),
    )
    for index, spot in enumerate(near):
        if not walled(spot):
            return ROUTE_BANKER, dict(spot), "the nearest reachable banker"
        # Each survey reads the world. Try it once for the nearest banker
        # before sending the family on a longer direct walk.
        if index == 0 and detour and _bank_detour_fits(here, spot, detour(spot)):
            return ROUTE_BANKER, dict(spot), "a surveyed detour to the banker"
    refused = "no safe banker route within the walk budget"
    if vault:
        spot = {
            "map_id": vault.get("map_id"),
            "x": vault.get("x"),
            "y": vault.get("y"),
            "z": float(vault.get("z") or 0.0),
            "place": "the guild vault",
        }
        if usable(spot, TOWN_SERVICE_YARDS) and not walled(spot):
            return ROUTE_VAULT, spot, refused + "; the guild vault serves"
    return "", {}, refused + " and no guild vault serves; the vendor stands"


def choose_aim(
    hub: dict,
    stops,
    leader_at,
    why: str,
    released=(),
    now: float = 0.0,
    deaths=(),
    hearth_reaches: bool = False,
    walled=None,
) -> dict:
    """The errand's aim: `hub` (choose_hub), or a nearer vendor stop.

    Only a bag-room errand moves off its hub, because it only needs a counter
    that buys: a hub on the head's map further than VENDOR_FIRST_YARDS, or one
    released in the last AIM_MEMORY_SECONDS for not landing, gives way to the
    nearest vendor stop on his map (`stops`, vendor_stops) that was not itself
    released. A hub on another map stays (a hearthstone reaches it) unless
    it was released. With nothing fresh left the hub stands, as before.

    A HUB THE HEAD'S OWN STONE REACHES IS NOT A WALK (wow-overseer#2329).
    `hearth_reaches` is True when the head will cast its hearthstone to a hub
    by its bind (`to_hearth` returned it). The family then arrives in one cast,
    members and head together, so a hub far away on the head's map is no
    journey: on 2026-11-12 the head stood 9,000 yards from the bind hub, the
    nearest vendor was chosen, and four members walked across the continent
    to it for an hour while the family's run waited.

    A SPOT THE WALK TO IS REFUSED IS NOT A COUNTER (wow-overseer#2619).
    `walled(spot)` says the town slot would refuse the walk to `spot` (it lies
    in, or across, ground the family died on twice). A walled hub is treated
    like a released one and gives way to the nearest vendor that is not
    walled. Without this the errand took the family's one travel column,
    asked for a walled hub on every pass for 1200 seconds, never moved, and
    starved the sale trip behind it.
    """
    hub = dict(hub or {})
    if why != BAG_PRESSURE_WHY or not leader_at:
        return hub
    here = {
        "map_id": leader_at.get("map_id"),
        "x": leader_at.get("pos_x"),
        "y": leader_at.get("pos_y"),
    }
    walled = walled or (lambda _spot: False)
    hub_used = bool(hub) and (_was_released(hub, released, now) or bool(walled(hub)))
    hub_far = (
        bool(hub)
        and not (hearth_reaches and hub.get("bind"))
        and _same_map(hub, leader_at)
        and _planar(hub, here) > VENDOR_FIRST_YARDS
    )
    if hub and not hub_used and not hub_far:
        return hub
    near = [
        (_planar(s, here), i, s)
        for i, s in enumerate(stops or ())
        if _same_map(s, leader_at)
        and not _was_released(s, released, now)
        and not lethal_stop(s, here, deaths)
        and not walled(s)
    ]
    if not near:
        return hub
    d, _i, stop = min(near, key=lambda t: (t[0], t[1]))
    if hub and not hub_used and _planar(hub, here) <= d:
        return hub
    return dict(stop)


def aimed(state: State, now: float, again: bool = False) -> State:
    """The errand once its aim for the leader was written: from now on a
    cleared column is a walk that ended, not one that never began. `again` is
    a write into a column found empty after the first one: a new walk, timed
    from `now` like the first."""
    if state.go_aimed and not again:
        return state
    return replace(state, go_aimed=True, go_aimed_at=now)


# A member that cannot come must not hold the rest of the family off its
# mailbox, vendor and repair (#3616). Two 'in combat' refusals at least 60s
# apart with no applied hearth between leave a stuck fighter out without
# excluding a member in a brief fight; a hearth cast that never starts leaves
# it out at three tries.
HEARTH_IN_COMBAT_WORDS = "in combat"
HEARTH_IN_COMBAT_LIMIT = 2
HEARTH_IN_COMBAT_SPAN_SECONDS = 60.0
HEARTH_NO_CAST_WORDS = ("the cast never started", "the cast did not start")
HEARTH_NO_CAST_LIMIT = 3
HEARTH_UNABLE_WINDOW_SECONDS = TOTAL_SECONDS


def hearthing(state: State, now: float, *, leader_cast: bool = True) -> State:
    """The errand after hearth rows were written at `now`.

    When `leader_cast` is True the leader itself is casting and is left alone
    for HEARTH_SECONDS so no walk interrupts the cast. When only followers
    cast (`leader_cast=False`), `regroup_until` spaces the next regroup hearth
    without blocking `aim_now` for the leader (#3616)."""
    until = now + HEARTH_SECONDS
    if leader_cast:
        return replace(state, hearth_until=until, regroup_until=until)
    return replace(state, regroup_until=until)


def regroup_now(state: State, now: float) -> bool:
    """Whether the regroup hearth pass may ask again: outside both the
    leader's cast window and the follower regroup spacing."""
    return now >= max(state.hearth_until, state.regroup_until)


def leave_out(state: State, unable) -> State:
    """Record members that cannot come to this errand (`state.left_out`)."""
    added = frozenset(unable or ())
    if not added or added <= state.left_out:
        return state
    return replace(state, left_out=state.left_out | added)


def rejoined_at_hub(state: State, hub: dict, positions: dict) -> State:
    """Return any left-out member now standing within GATHER_YARDS of `hub` so
    it takes part in the steps after all (#3616)."""
    if not state.left_out:
        return state
    back = frozenset(
        n
        for n in state.left_out
        if in_range(hub, (positions or {}).get(n), GATHER_YARDS)
    )
    if not back:
        return state
    return replace(state, left_out=state.left_out - back)


def active_members(names, left_out) -> list:
    """Members of `names` still taking part in this errand."""
    skip = frozenset(left_out or ())
    return [n for n in names if n not in skip]


def _is_in_combat_row(
    status: str, detail: str, age: float, combat_window: float
) -> bool:
    return (
        status == "error" and HEARTH_IN_COMBAT_WORDS in detail and age <= combat_window
    )


def _combat_span_exceeded(ages: list) -> bool:
    return (
        len(ages) >= HEARTH_IN_COMBAT_LIMIT
        and (max(ages) - min(ages)) >= HEARTH_IN_COMBAT_SPAN_SECONDS
    )


def _is_no_cast_row(status: str, detail: str) -> bool:
    return status in ("unchanged", "error") and any(
        words in detail for words in HEARTH_NO_CAST_WORDS
    )


def _member_hearth_unable(member_rows, combat_window: float, limit: int) -> str:
    """Why one member cannot hearth to this errand, or '' when it still may."""
    ordered = sorted(
        member_rows,
        key=lambda r: (
            max(0.0, float(r.get("age") or 0.0)),
            -int(r.get("id") or 0),
        ),
    )
    no_cast = 0
    combat_ages = []
    newest_is_combat = None
    for row in ordered:
        age = max(0.0, float(row.get("age") or 0.0))
        if age > HEARTH_UNABLE_WINDOW_SECONDS:
            break
        status = str(row.get("status") or "").lower()
        detail = str(row.get("detail") or "").lower()
        if status in ("pending", "verifying"):
            continue
        if status == "applied":
            break
        is_combat = _is_in_combat_row(status, detail, age, combat_window)
        if newest_is_combat is None:
            newest_is_combat = is_combat
        if newest_is_combat and is_combat:
            combat_ages.append(age)
            if _combat_span_exceeded(combat_ages):
                return "refused in combat"
        if _is_no_cast_row(status, detail):
            no_cast += 1
            if no_cast >= limit:
                return "hearth cast never started %d times" % no_cast
    return ""


def hearth_unable(
    rows,
    *,
    combat_window: float = HEARTH_UNABLE_WINDOW_SECONDS,
    no_cast_limit: int = HEARTH_NO_CAST_LIMIT,
) -> dict:
    """Members that cannot hearth to this errand, mapped to the reason (#3616).

    `rows` are recent `kind = 'hearth'` rows ({name, status, detail, age},
    with optional `id` for tie-breaking). A newer `applied` hearth clears
    earlier failures. Two refusals containing HEARTH_IN_COMBAT_WORDS at least
    HEARTH_IN_COMBAT_SPAN_SECONDS apart inside `combat_window` (with none
    applied between) leave the member out; HEARTH_NO_CAST_LIMIT rows whose
    cast never started inside HEARTH_UNABLE_WINDOW_SECONDS leave it out.
    """
    by_name: dict = {}
    for row in rows or ():
        name = str(row.get("name") or "")
        if name:
            by_name.setdefault(name, []).append(row)
    limit = max(1, int(no_cast_limit))
    out = {}
    for name, member_rows in sorted(by_name.items()):
        reason = _member_hearth_unable(member_rows, float(combat_window), limit)
        if reason:
            out[name] = reason
    return out


def leader_stands_at_hub(hub: dict, standing, column: str, hub_aim: str) -> bool:
    """Whether the leader genuinely stands at `hub` by settled position (#3616).

    Measured from a settled position inside HUB_YARDS, never from an empty
    column or a missing reading, and refused when the leader's travel column
    carries another writer's destination."""
    if not in_range(hub, standing, HUB_YARDS):
        return False
    if column and hub_aim and column != hub_aim:
        return False
    return True


def can_watch_arrival(state: State, column: str, hub_aim: str) -> bool:
    """Whether `_town_errand_watch_arrival` may poll for the leader arriving
    (#3616). Only once this errand has aimed the leader (`go_aimed`), and never
    while the leader's travel column points to another writer's destination."""
    if state.phase != GO or not state.go_aimed:
        return False
    return not column or not hub_aim or column == hub_aim


def gather_over(state: State, now: float, gathered: bool) -> bool:
    """Whether this pass ends the wait at the hub, whoever is there."""
    return state.phase == GATHER and (
        gathered or now - state.phase_since >= GATHER_SECONDS
    )


def cross(state: State, now: float, spot: dict) -> tuple:
    """A family gathered at home goes on to `spot`, a capital's banker, by its
    mage's portal. The errand's own start and ceiling stand."""
    return (
        replace(
            state,
            phase=GO,
            phase_since=now,
            hub=dict(spot),
            route=ROUTE_BANKER,
            home=dict(state.hub),
            crossing=True,
            go_best=-1.0,
            go_best_at=0.0,
            go_aimed=False,
            go_restarts=0,
        ),
        "the family stands together; its mage opens the way to %s"
        % spot.get("place", "the bank"),
    )


def _crossing(state: State, now: float, hub_yards, home_yards) -> tuple:
    """A leader on its way through the portal: landed, not yet, or given up."""
    if hub_yards is not None and hub_yards <= LANDED_YARDS:
        return (
            replace(state, crossing=False, phase_since=now),
            "the leader is through the portal and walks to the banker",
        )
    strayed = home_yards is not None and home_yards > PORTAL_STRAY_YARDS
    if not strayed and now - state.phase_since < PORTAL_SECONDS:
        return state, ""
    return (
        replace(
            state,
            phase=STEPS,
            phase_since=now,
            step=0,
            hub=dict(state.home),
            route="",
            home={},
            crossing=False,
        ),
        "no portal took the leader (%s); the errands go on at home"
        % (
            "it set off on foot"
            if strayed
            else "not landed in %ds" % int(PORTAL_SECONDS)
        ),
    )


def aim_now(state: State, now: float) -> bool:
    """Whether the leader may be aimed: not inside a hearth's cast window."""
    return now >= state.hearth_until


# The intent book's name for the errand walk it is driving: the kind it
# reports while the leader is in the module's hand on this errand's aim.
WALKING_KIND = "errand"


# The module's travel drive reads the column every 5 seconds, so a book row
# written this long after the aim has had two chances to name it.
WALK_TAKE_SECONDS = 10.0


def walk_ended(
    standing: str,
    aim: str,
    intent_kind: str,
    intent_fresh: bool,
    table: tuple = (),
    age: float = 0.0,
    *,
    aimed_for: float = float("inf"),
) -> bool:
    """Whether this errand's walk is over while its own aim still stands
    (#3616). The module ends a failed walk but deliberately leaves the
    bridge's aim in the travel column - its book "did not claim the aim it
    would have erased" - and that stale aim fences every later aim, so the
    errand spends its whole GO ceiling re-writing a refused aim. The column
    must hold exactly this errand's aim, the module's intent row must be
    fresh (a stale book proves nothing), and the book must no longer say the
    errand walk is the one being driven: a walk in the module's hand
    (`errand`) is never declared over by the writer of the aim it walks.

    A WALK THAT WAITS ITS TURN HAS NOT ENDED (#4312). The book drives one
    intent at a time, so while the leader regroups or fetches a member the
    errand is only deferred, and `table`, the book's open requests, still
    lists the aim. Handing it back there restarted the walk mid-route, once a
    pass. Nor does a row written before the module could read the aim say
    anything: `age` is the row's, `aimed_for` how long the aim has stood."""
    if not (standing and standing == aim and intent_fresh):
        return False
    if intent_kind == WALKING_KIND or aimed_for - age < WALK_TAKE_SECONDS:
        return False
    return not any(ask.target == aim for ask in table)


def unlanded_cause(leader: str, intent_kind: str, intent_fresh: bool) -> str:
    """What held the leader off the errand's walk, for the release line of a
    walk that never landed (#4106), from the module's intent book
    (`bridge._walk_intent_signal`)."""
    kind = str(intent_kind or "")
    if not intent_fresh or kind in ("", "none"):
        return "the module's intent book had no fresh walk for %s" % leader
    if kind == WALKING_KIND:
        return "the module still drove %s on the errand walk" % leader
    return "the module drove %s on '%s' instead of the errand walk" % (leader, kind)


def end(state: State, now: float, why: str) -> tuple:
    """Release the family, with the reason."""
    return (
        replace(
            state,
            phase=DONE,
            ended=now,
            why=why,
            went_for=state.why,
            ran_since=False,
            unlanded=state.phase == GO and DID_NOT_LAND in why,
        ),
        "released: %s" % why,
    )


def advance(
    state: State,
    now: float,
    *,
    in_run: bool = False,
    leader_at_hub: bool = False,
    gathered: bool = False,
    step_done: bool = False,
    stalled: float = 0.0,
    bag_pressure_needed: bool = False,
    bag_room_made: bool = False,
    hub_yards: float | None = None,
    home_yards: float | None = None,
    aim_lost: bool = False,
    walk_over: bool = False,
) -> tuple:
    """The next state and one sentence about what changed ('' when nothing).

    The bridge measures; this decides. `leader_at_hub` and `gathered` are
    settled readings; `step_done` is the bridge's read-back for the current
    step. `bag_pressure_needed` is a fresh reading that the campaign still
    waits and the family still needs the counter; it lets that errand continue
    past the campaign ceiling until the bags can support a run.
    `aim_lost` is the leader's aim found gone, `walk_over` that the module had
    ended its walk and this pass handed the aim back.
    `bag_room_made` is the opposite fresh reading: the campaign waits and the
    admission gate would let it in (no member at or below the town-run floor,
    none below the resume floor).

    A BAG-ROOM ERRAND ENDS WHEN ITS ROOM IS MADE (#2116). It was started so the
    campaign could go in, and it used to run every remaining step first: on
    wow-dev 2026-11-08 the vendor step was done at 14:04, the bank, tidy,
    equip, hand-down, fund and mail steps ran 23 more minutes, and the family's
    next Blackrock Depths run started at 14:34 instead of about 14:11. Those
    steps wait for a stretch when no campaign is waiting.
    """
    if not state.active:
        return state, ""
    if in_run:
        return end(state, now, "a dungeon or raid run started")
    if bag_room_made and state.why == BAG_PRESSURE_WHY:
        return end(
            state, now, "bag room is made, so the campaign takes the family back"
        )
    # THE PROFESSION LOOP'S ERRAND IS NOT HELD BY THE CAMPAIGN CEILING. should_start
    # lets it through that ceiling (its whole point is bags that hold the
    # campaign back), so ending it on the same ceiling released it on its first
    # pass, before anybody left (wow-dev 2026-11-17: a family 1017 minutes into
    # its wait was released within seconds, four times, and never reached the
    # vendor). TOTAL_SECONDS and the walk bounds still end it.
    loop_errand = state.why.startswith(LOOP_WHY)
    if stalled >= HOLD_CEILING_SECONDS and not (bag_pressure_needed or loop_errand):
        return end(
            state,
            now,
            "the campaign has waited %d minutes for its run" % int(stalled // 60),
        )
    if now - state.started >= TOTAL_SECONDS:
        return end(state, now, "the errand's %ds ceiling" % int(TOTAL_SECONDS))
    held = now - state.phase_since
    if state.phase == GO:
        if state.crossing and not leader_at_hub:
            return _crossing(state, now, hub_yards, home_yards)
        if leader_at_hub:
            return (
                replace(state, phase=GATHER, phase_since=now, crossing=False),
                "the leader stands at the mailbox; the family gathers",
            )
        if held >= GO_SECONDS:
            return end(
                state,
                now,
                "the walk to the capital %s in %ds" % (DID_NOT_LAND, int(GO_SECONDS)),
            )
        if hub_yards is not None and now >= state.hearth_until:
            if state.go_best < 0 or hub_yards <= state.go_best - GO_PROGRESS_YARDS:
                state = replace(
                    state,
                    go_best=hub_yards,
                    go_best_at=now,
                    go_restarts=0 if state.go_best >= 0 else state.go_restarts,
                )
            elif now - state.go_best_at >= GO_STALL_SECONDS:
                return end(
                    state,
                    now,
                    "the walk to the capital %s: the leader, %d yards out, "
                    "gained no %d yards in %ds"
                    % (
                        DID_NOT_LAND,
                        int(hub_yards),
                        int(GO_PROGRESS_YARDS),
                        int(now - state.go_best_at),
                    ),
                )
        if aim_lost:
            state = replace(state, go_restarts=state.go_restarts + 1)
            if state.go_restarts >= (GO_ENDED_BOUND if walk_over else GO_RESTART_BOUND):
                return end(
                    state,
                    now,
                    "the walk to the capital %s: it restarted %d times with "
                    "the leader gaining no %d yards; the aim is dropped and "
                    "the family released"
                    % (
                        DID_NOT_LAND,
                        state.go_restarts,
                        int(GO_PROGRESS_YARDS),
                    ),
                )
        return state, ""
    if state.phase == GATHER:
        if gathered:
            return (
                replace(state, phase=STEPS, phase_since=now, step=0),
                "the whole family stands at the mailbox; the errands begin",
            )
        if held >= GATHER_SECONDS:
            return (
                replace(state, phase=STEPS, phase_since=now, step=0),
                "not everybody arrived in %ds; the errands begin for whoever "
                "is here" % int(GATHER_SECONDS),
            )
        return state, ""
    step = state.current_step
    timed_out = held >= STEP_SECONDS.get(step, 0.0)
    if not (step_done or timed_out):
        return state, ""
    said = "%s %s" % (step, "done" if step_done else "ran out of time")
    nxt = state.step + 1
    if nxt >= len(state.steps):
        new, line = end(state, now, "every step ran")
        return new, "%s; %s" % (said, line)
    return (
        replace(state, step=nxt, phase_since=now),
        "%s; next: %s" % (said, state.steps[nxt]),
    )


def in_range(spot, standing, yards: float) -> bool:
    """Is a settled reading on the spot's map within `yards` of it, planar."""
    if not spot or not standing:
        return False
    try:
        if int(spot.get("map_id")) != int(standing.get("map_id")):
            return False
        dx = float(spot.get("x")) - float(standing.get("pos_x"))
        dy = float(spot.get("y")) - float(standing.get("pos_y"))
    except (TypeError, ValueError):
        return False
    return dx * dx + dy * dy <= float(yards) ** 2


def yards_to(spot, standing):
    """Planar yards from a settled reading to the spot, or None on another map
    or an unreadable position."""
    if not spot or not standing:
        return None
    try:
        if int(spot.get("map_id")) != int(standing.get("map_id")):
            return None
        dx = float(spot.get("x")) - float(standing.get("pos_x"))
        dy = float(spot.get("y")) - float(standing.get("pos_y"))
    except (TypeError, ValueError):
        return None
    return (dx * dx + dy * dy) ** 0.5
