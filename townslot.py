"""Whose turn it is at the family's one travel column, and for how long.

THE COLUMN IS ONE SLOT AND SEVEN PASSES WRITE IT (tracker-8cabd791).
`overseer_roster.travel_npc` is one string per character and it is the only
thing in this system that makes anybody walk to a counter. The sell pass wants
a vendor, the town trip wants a repairer, the bank pass wants a banker, the
guild bank pass wants the vault, the auction pass wants an auctioneer, the
forge pass wants a forge and craft_supply wants one named reagent vendor.
Every one of them writes that column through `bridge._write_trade_errand`,
whose economy guard retasks only an IDLE traveller - which is correct, it is
what stops an economy pass erasing a profession errand (tracker-19007087) -
and which means whichever pass writes first holds the column and every other
pass is refused until it clears.

AND IT IS ONE SLOT FOR THE WHOLE FAMILY, NOT ONE PER CHARACTER. mod-overseer
refuses to send anybody who is not carrying `new rpg`, and goals.py keeps that
strategy on the leader alone (a follower given both wanders off every tick -
measured at a 937-yard spread). So aiming a follower is an UPDATE that moves
nobody, and five rows of a column are in practice one seat. `SLOT_NOT_THE_LEADER`
below is that fact written down once, instead of each pass rediscovering it.

WHAT WENT WRONG WITHOUT THIS. Measured on wow-dev 2026-09-14, minutes apart:

    01:36:36 guild bank: queued 0/5 deposit(s), leader=Grug aimed at
             at:1:-7203.1,-3821.1,8.6
    01:38:37 auction: leader=Grug could not be aimed at an auctioneer - the
             column already holds 'at:1:-7203.1,-3821.1,8.6' and an economy
             errand may only retask an idle traveller, so this pass is starved
             until that one clears (tracker-8cabd791)

Nothing there is broken. Each pass did exactly what it should and one of them
lost, for the whole of its cycle, on the timing of who ran first. Over a day
that is not a fair coin: the guild bank pass has produced 68 `no guild bank in
reach` rows in 24 hours and has been starved behind other passes for its entire
life.

WHAT THIS MODULE DECIDES, AND WHAT IT REFUSES TO DECIDE. It answers one
question - "may this pass have the traveller now?" - out of facts the caller
supplies, and it returns a `Decision` the caller executes. It holds no
connection, imports nothing from this package, and knows nothing about vendors,
vaults or auction houses. Which errand is worth running is each pass's own
business and stays there.

THE THREE RULES, IN THE ORDER THEY MATTER.

  1. AN ERRAND THAT CANNOT FINISH MUST NOT HOLD THE SLOT FOR EVER. That is the
     actual defect. A holder keeps the column until it hands it back - the
     `_settle_*` steps in bridge.py already do that when their own queue drains
     - but if it never does, its LEASE runs out and a waiting pass may take it.
     Preemption needs a waiter: an errand nobody else wants is left alone
     however long it runs, because interrupting a working walk that is in
     nobody's way is pure harm.

  2. A RE-ASSERTION DOES NOT RENEW THE LEASE. The clock runs from when the
     errand was first taken, not from the last time its pass said the same
     thing again. Every one of these passes re-asserts its aim on its own
     cycle; a lease renewed by re-assertion would be a lease that never
     expires, which is the bug with an extra mechanism bolted on.

  3. FAIRNESS MUST NOT BECOME STARVATION IN THE OTHER DIRECTION. A cheap
     frequent pass must not permanently outrank a rare important one. So the
     order is longest-waiting-first, and a pass that has just been served
     yields a FREE column to a pass that has been waiting longer than it. The
     yield is bounded: a want that nobody renews goes stale (see
     `WANT_FRESH_SECONDS`) and the column is never held empty for a loop that
     has stopped asking.

     AND THE ORDER IS THE WAIT ITSELF, NOT THE FRESHNESS OF THE LAST ASK
     (tracker-4c60d7e5). Those are two different questions and the second one is
     only ever asked about the passes being yielded TO. `_ahead_of` asked it
     about the ASKER as well, so a pass whose cycle is longer than the
     freshness window was ranked behind every other waiter however long it
     had really been starved - and, measured on wow-dev 2026-09-19, that one
     pass took the whole column down: 3 grants in 3.3 hours against 25, with
     four of seven consumers never served at all. Rule 3 is only worth
     anything if the order it names is the real one.

WHY A LEASE AND NOT A QUEUE OF ERRANDS. A queue would need this process to own
the errands themselves - to hold them, re-issue them and know when each is done
- and every one of those things already exists once per pass, in the pass, with
the facts it needs (`bank.errand_step`, `towntrip.errand_step`,
`bag_pressure.vendor_errand_step`). Rebuilding that here would be the second
copy of a mechanism this package has been bitten by before. What did not exist
anywhere is arbitration BETWEEN them, and that is all this is.

STATE LIVES IN MEMORY, AND A RESTART COSTS ONE LEASE. There is nowhere to put
it: the overseer tables are mod-overseer's and ship in a db-import image, so a
new table would not reach the realm with this change. A restart therefore
forgets who holds what - and finds the column still set, because the world
keeps it. That case is `Holder.claimant == ""`, an ORPHAN, and it is given
`ORPHAN_LEASE_SECONDS` rather than `LEASE_SECONDS` so that an errand this
process cannot name is never preempted before the world's own backstop would
have given up on it anyway.
"""

from __future__ import annotations

import dataclasses


# HOW LONG ONE PASS MAY KEEP THE TRAVELLER WHILE ANOTHER WAITS.
#
# The number has to clear a real town errand and nothing more. mod-overseer's
# own travel backstop measures a walking bot at 112 yards a minute, and the two
# counters this contention was measured between - the vendor Grog was standing
# at and the Guild Vault the deposit pass wanted - are 121 yards apart in the
# same town. So a town errand's WALK is about a minute, and everything after it
# is the queue draining at the counter, which each pass already ends for itself.
#
# 121 yards at 112 yards a minute is 65 seconds, so 300 is four and a half of
# those walks - and it is also the shortest cycle any of these passes runs on
# (`VENDOR_CYCLE_SECONDS`, `TOWNTRIP_CYCLE_SECONDS` and
# `CRAFT_FORGE_CYCLE_SECONDS` are all 300): a holder therefore always gets at
# least one full cycle of its own to finish and hand back before anything else
# may take the column from it.
LEASE_SECONDS = 300.0

# THE SAME, FOR AN ERRAND THIS PROCESS CANNOT NAME AN OWNER FOR.
#
# After a restart the column can hold an aim with no ledger entry behind it,
# and the honest thing to say about it is "somebody wrote this and it was not
# anybody I remember". mod-overseer gives up on a target it cannot reach after
# TRAVEL_BACKSTOP_SECONDS, which is 20 * 60, so an orphan is left alone for
# exactly that long: past it, the world has stopped believing in the errand
# too, and taking the column is not a race with anything.
ORPHAN_LEASE_SECONDS = 1200.0

# THE GRACE FOR AN ORPHAN AIM. A restart finds the column still holding the old
# pod's aim and cannot name its writer, so it was given the full orphan lease:
# on wow-dev 2026-11-14 a family stood at one mining spawn for about 18
# minutes after a ship, and again behind an old `vendor` aim, because every
# new aim was refused behind it. Whichever pass still wants an aim re-asserts
# it within a cycle or two (and re-adopts it as its own), so a couple of
# minutes is enough; an aim nobody re-asserts is stale and is handed back.
ORPHAN_GROUND_GRACE_SECONDS = 120.0

# THE SAME, FOR A WALK THAT LEAVES TOWN (tracker-7b0cca2d).
#
# LEASE_SECONDS is dimensioned for a town errand and says so: "121 yards apart
# in the same town ... 300 is four and a half of those walks". A gathering trip
# is not that walk. The family's crafters out-levelled their professions, so
# the nearest node the weakest gatherer can open is in another zone, and the
# distance was measured twice against the leader's own live position:
#
#     2588 yards  (leader in zone 1377)
#     2344 yards  (leader in zone 490, four minutes later)
#
# mod-overseer logs its own effective rate - straight-line distance against
# wall-clock arrival, so pathing is already inside the number:
#
#     15:41:43  'Ugga' sent to 'at:0:-11208.5,1685.34,25.76' - creature 0 at 2391 yards
#     15:47:28  'Ugga' reached 'at:0:-11208.5,1685.34,25.76' - errand done, releasing
#
# 2391 yards in 345 seconds is 416 yards a minute, which puts those two trips
# at 373 and 338 seconds - both past a 300 second lease, neither near a
# different order of magnitude. So this is a mis-dimensioned constant rather
# than a missing subsystem, and the fix is a value dimensioned for the walk.
#
# 373 for the longest measured trip, plus one GOAL_INTERVAL (60) for the
# arrival to be SEEN, is 433; rounded up to the next half-minute, 450. It is
# derived rather than generous on purpose: this makes gathering the longest
# holder of the family's one column, and the guild bank pass has already been
# measured waiting over twenty minutes for it.
#
# IT IS A LEASE AND NOT AN EXEMPTION, which is the distinction tracker-8cabd791
# exists to keep. A gathering aim is a ground aim, so `_is_economy_aim` calls
# it releasable and it stays preemptible - at 450 seconds by a starved pass,
# and immediately by an urgent one, because `Slot.want` zeroes every lease
# when a full bag is blocking loot. The trainer-errand path above is the
# exemption shape, and this deliberately is not it: an errand that cannot
# finish still must not hold the column for ever.
GATHER_LEASE_SECONDS = 450.0

# THE SAME, FOR A REAGENT TRIP, AND THIS ONE IS FIRM (wow-overseer#16).
#
# craft_supply aims the leader at a named vendor that stocks a craft reagent.
# Measured on wow-dev 2026-10-19, it won the column once in 18 hours and lost
# it 228 seconds later, before the leader had taken a step:
#
#     17:49:24  craft_supply takes the traveller Grug for '4225'
#     17:49:25  leader intent 'Grug' stays quest; errand '4225' waits - 'quest'
#               is inside its minimum dwell
#     17:53:12  mail takes the traveller Grug from craft_supply: '4225' has
#               held the column for 228s, past its 0s lease
#
# "0s" is not a typo. `Slot.want` zeroes every lease for an urgent ask, and
# the mail pass is urgent whenever a take was refused for range. So any urgent
# pass could end the reagent trip at once, and one always came round first.
#
# THE LENGTH IS THE TRIP, MEASURED IN TWO PARTS. The leader is not free the
# moment the column is written: mod-overseer's leader intent hands it from
# the quest drive to the errand only once the quest has had its turn, and the
# errand that took the column from this trip got the leader 302 seconds into
# the quest. The walk to the vendor was measured at up to 523 yards, which at
# the 112 yards a minute mod-overseer's backstop measures for a walking bot is
# 280 seconds. 302 + 280 is 582, inside the 600 second cycle the craft_supply
# pass runs on (CRAFT_SUPPLY_CYCLE_SECONDS) - and that cycle is the natural
# ceiling, because the pass's next run is the one that queues the buy at the
# counter or re-aims.
#
# FIRM MEANS AN URGENT ASK DOES NOT ZERO IT, AND NOTHING MORE. It is still a
# lease and not an exemption: past it the trip is preempted like any other
# errand, urgent or not, which is this module's first rule. A short town stop is
# already protected from urgency the same way (TOWN_STOP_SECONDS).
REAGENT_TRIP_LEASE_SECONDS = 600.0

# HOW LONG A WANT COUNTS AS LIVE WITHOUT BEING RENEWED.
#
# A want is registered by a pass that ran and was refused, so a living loop
# renews its own want every cycle. The longest of these cycles is 600 seconds
# (bank, guild bank, auction, craft supply); 900 gives a pass one missed cycle
# of slack before the others stop yielding a free column to it. Without this a
# pass that asked once and then stopped needing the traveller could hold the
# whole family's town work still for ever, having walked nowhere, which is the
# bug this module exists to end rather than to re-create facing the other way.
WANT_FRESH_SECONDS = 900.0

# HOW LONG A PASS MAY WAIT BEFORE NOTHING ELSE MAY CUT IN FRONT OF IT (#1601).
#
# Rule 3 orders the queue by the wait, but four kinds of ask never consult the
# queue at all: a short town stop takes a free column ahead of it, an urgent
# ask zeroes the holder's lease and skips it, an earned priority turn
# (`priority_after`) skips it, and a pass never served itself takes a free
# column outright. Each is right on its own. Together, on the dev realm on
# 2026-10-27, they kept the auction pass off the column for about 9057
# seconds while guild bank, mail and the vendor pass took it in turn, and
# guild bank held it 784 seconds on a 300 second lease with auction the
# oldest waiter by 7764 seconds. #1235 bounds every pass at 6906 seconds.
#
# SO A WANT THIS OLD IS OWED THE NEXT TURN OUTRIGHT. While it is still being
# renewed (WANT_FRESH_SECONDS), every other pass waits behind it, stop, urgent
# and priority alike; the oldest such want goes first. For that oldest pass the
# bound is this hour, plus at most one more cycle of its own (600s), plus a
# holder's remaining lease or reservation (1200s at the longest, the orphan
# lease and RESERVE_SECONDS): 5400 seconds. A second starved pass waits one
# more turn behind it, and a sweep of the measured shape over many start
# offsets and hold lengths put the worst at 5700 seconds, inside 6906.
#
# An hour because it is the bound `NoPassGoesUnservedOverAWholeShift` already
# claims for the ordinary queue: on that simulation nobody reaches it, so the
# lane changes nothing there and only catches the passes the bypasses starve.
#
# A RESERVATION DOES NOT HOLD IT EITHER (#2299). The 1200s above assumes a
# reservation lapses, but the town errand takes a fresh one at every step, so
# a starved pass held at it waited for the whole errand while the errand
# waited for it. `Slot._gate` lets a starved pass past the reservation, as it
# lets an earned priority turn.
STARVED_SECONDS = 3600.0

# WHY THERE IS NO GRACE ON THE HANDOVER, WHICH WAS MEASURED RATHER THAN
# ASSUMED (tracker-4c60d7e5).
#
# When a lease lapses and somebody has been starved longer than the pass that
# is asking, the asker is refused and the column is kept for the pass whose
# turn it is. The obvious complaint is that nothing bounds that: the dead
# errand goes on holding the family's one column while the pass that is owed
# the turn waits for its own cycle to come round. Measured on wow-dev
# 2026-09-19 over 80 minutes, five holders and every one of them preempted
# rather than handed back, 1742 of 4560 seconds were an errand past its lease
# that nobody was allowed to take.
#
# SO A GRACE WAS BUILT AND IT MADE BOTH NUMBERS WORSE. Simulating the seven
# real pass cycles over six hours, "the asker takes it once the owed pass has
# had N seconds to turn up":
#
#     no grace    42 grants / 6h   worst wait  3300s   nobody starved
#     1200s       42 grants / 6h   worst wait  3300s   nobody starved
#      600s       40 grants / 6h   worst wait  4500s   nobody starved
#      300s       36 grants / 6h   worst wait 21600s   4 of 7 never served
#
# The grace is rule 3 being repealed by degrees: every turn it takes from a
# slow pass is handed to a fast one, so the slow pass waits another whole
# round, and at a short enough value it never wins at all. That is the failure
# `TheFreeColumnIsYieldedToWhoeverIsOwedIt` exists to prevent, arriving through
# a different door.
#
# WHAT ACTUALLY BOUNDED IT was `_ahead_of` ranking a pass by its own recorded
# wait instead of by the freshness of its last ask. The unbounded hold in that
# 80 minute window - 840 seconds and still running when the window closed -
# was not the honest deferral at all. It was two passes being told in turn to
# stand aside for each other, which needed one of them to be ranked behind a
# pass that started waiting later, and `_ahead_of` can no longer say that. The
# deferrals that remain are bounded by the owed pass's own cycle, which is the
# thing that ends them; the three in that window ran 330, 204 and 362 seconds.
# A safety valve for a state the ordering can no longer reach would be a
# mechanism with nothing behind it.

# HOW LONG AN URGENT PASS THAT ACHIEVED NOTHING WAITS BEFORE IT MAY PREEMPT
# AGAIN (tracker-658926c2).
#
# `Slot.want` zeroes every lease for an urgent caller and `_free_column` /
# `_held_column` let it skip the queue, because a full bag blocks loot and
# waiting 300 seconds to fix that throws drops away. Both are right. What was
# missing is the counterpart to tracker-8cabd791's rule: an errand that cannot
# finish must not hold the column for ever. #3703 bounds an ORDINARY holder
# with a lease; nothing bounded an urgent one, so a pass justified by a
# pressure it is structurally unable to relieve re-took the traveller every
# cycle, indefinitely.
#
# Measured on wow-dev over 20 minutes (tracker-658926c2): the vendor pass took the
# column urgently on three consecutive cycles, found no vendor within reach
# each time, sold nothing, and the family moved 21 yards. `gather` won the
# column once and lost it 28 seconds later.
#
# THE SHAPE IS THE ONE THE PACKAGE ALREADY USES for a repeated action that
# keeps not working: `SHARE_RETRY_MINUTES * 2**n` capped at
# `SHARE_BACKOFF_CAP_HOURS`, where "a delivered share resets the streak"
# (tracker-d55e6e1b, 167 identical attempts). Same three parts here - double on
# each fruitless grant, cap it, and let a grant that actually did something
# clear the streak.
#
# The base is one vendor cycle (VENDOR_CYCLE_SECONDS is 300), so the first
# suppression costs exactly one turn rather than a guess. The cap is
# ORPHAN_LEASE_SECONDS, reusing this file's existing ceiling on the same
# grounds it was chosen for: past 1200 seconds the world has stopped
# believing in the errand too.
#
# SUPPRESSED URGENCY IS NOT A REFUSAL. The pass still asks, still queues,
# still gets the ordinary lease and its ordinary place in line. It loses only
# the right to cut in front of everything else on the strength of a pressure
# it has repeatedly failed to relieve. That is the difference between a bound
# and a ban, and it is the same difference tracker-8cabd791 drew.
URGENT_BACKOFF_SECONDS = 300.0
URGENT_BACKOFF_CAP_SECONDS = ORPHAN_LEASE_SECONDS

# A WALK THE WORLD CANNOT FINISH IS GIVEN UP BY ITS OWNER (#227).
#
# Measured on wow-dev 2026-09-23: clearance aimed the Horde leader at the
# Crossroads mailbox, and mod-overseer said of it "made no progress in 18
# attempts - releasing the errand before upstream can teleport it". The world
# lets go of a walk like that and leaves the column alone, because the aim is
# not its to blank. Clearance asked again every cycle, got `hold`, and held the
# traveller for as long as it kept asking. A pass that says how far its leader
# is from its aim is measured against that here: no `PROGRESS_YARDS` of ground
# gained in `STALL_SECONDS`, while still further out than `ARRIVED_YARDS`, is a
# walk that cannot land. The owner hands it back and does not ask for that aim
# again for `SPENT_SECONDS`, so it can pick another target or drop the trip.
STALL_SECONDS = 240.0
PROGRESS_YARDS = 5.0
ARRIVED_YARDS = 15.0
SPENT_SECONDS = 1800.0

# A WALK GIVEN UP ON AGAIN AND AGAIN IS ASKED FOR LESS AND LESS OFTEN. A target
# the world keeps releasing as unreachable (a mailbox the walking bearings
# refuse from where the family stands) was refused for SPENT_SECONDS and then
# issued again, for ever, holding the traveller each time. Each give-up of the
# same (claimant, aim) that comes after the last refusal ran out doubles the
# refusal, up to SPENT_CEILING_SECONDS. A give-up long after that ceiling
# starts the count again, so a target that became reachable is not punished
# for ever.
SPENT_CEILING_SECONDS = 8 * SPENT_SECONDS

# A RAW POINT ERRAND IS NOT RE-ISSUED INSIDE ITS ARRIVAL CEILING.
#
# The module lets a character go at a ground point it reached or gave up on and
# will not walk the same standing aim again for fifteen minutes
# (TRAVEL_LANDED_CEILING_SECONDS). The passes that write ground points never
# clear them, so the next pass writes another point a minute later, the leader
# leaves its quest drive for it, ends it at the point, goes back to the quest
# drive and is taken off it again: seven walks in forty minutes. Keep this equal
# to the module's ceiling.
RAW_POINT_CEILING_SECONDS = 900.0

# THE TOWN STOP: A SHORT WALK TO A MAILBOX, A BANKER OR A VAULT.
#
# Measured on the dev realm on 2026-09-24. Grug held 22 letters with 2,609
# gold in them and Zug 6 letters with 1,042, the ten members had one item in
# their personal banks between them, and the Cave guild bank had not seen a
# deposit in eleven days. The mail pass took the column 11 times in 24 hours
# and the bank pass 11 times, and every grant was taken off them again within
# about 210 seconds by an urgent listing walk that never arrived either, so
# no walk to a mailbox or a banker ever landed. On the Horde side the
# family's campaign owned the traveller, and every town pass waited for it.
#
# A player does not queue for the post. Passing a mailbox, or standing in a
# town after the vendor, they walk the few yards and check it. These
# claimants are that errand, and they are ORDERED rather than competing:
#
#   * a stop is only a stop while its counter is within TOWN_STOP_YARDS of
#     the leader. Further out it is an ordinary trip with an ordinary turn;
#   * it never preempts anybody. It takes a FREE column ahead of the queue,
#     because it is short, and nothing else;
#   * once taken, nobody preempts it for TOWN_STOP_SECONDS, urgent or not,
#     because an urgent listing walk taking it at 81 seconds is what was
#     measured. After that the ordinary lease rules apply again;
#   * while the family's campaign owns the traveller, one stop per claimant
#     per CAMPAIGN_STOP_EVERY_SECONDS is allowed, again only into a free
#     column. The campaign's own aims are never touched: mod-overseer's
#     coordinator defers staging while an errand stands in the column
#     (tracker-d6857d6d orders a head's travel column, and the town stop sits
#     under the campaign's approach there too).
#
# THE VENDOR IS ONE TOO, and it was the one a campaign starved. Health on
# 2026-10-15: the first family's leader and two of the family read "waiting
# for a vendor within reach" from 20:30:17Z, the leader for 3.3 hours. The
# family was on its campaign, so the slot answered `economy` with a wait on
# every pass, including the trip the vendor pass takes after a 30 minute wait
# (#1057). Being a stop adds no preemption of its own: the vendor pass's
# urgency still preempts on a full bag exactly as it did before.
STOP_CLAIMANTS = frozenset({"mail", "bank", "guild bank", "economy"})
# A counter in the same town. The vendor and the vault the first lease was
# measured between are 121 yards apart; 150 covers that and a little more,
# and it is the family's own town rather than the next zone.
TOWN_STOP_YARDS = 150.0
# 150 yards at 112 yards a minute (the walking rate mod-overseer's backstop
# measures) is 80 seconds; the counter work after it is seconds. 240 is three
# of those walks and still under the ordinary lease.
TOWN_STOP_SECONDS = 240.0
# How often a campaign lets the same claimant stop. Half an hour: a run of a
# low dungeon is longer than that, so one stop per run between runs, and a
# stop that could not land is not retried every cycle at the campaign's cost.
CAMPAIGN_STOP_EVERY_SECONDS = 1800.0


# THE WALKS THAT LEAVE TOWN, which wait while the family's campaign waits in
# town for bag room (tracker-5b5839a4). The bridge's own claimant names:
# bridge.GATHER_CLAIMANT, FLIGHT_CLAIMANT, LEVEL_CLAIMANT and ATTUNE_CLAIMANT.
# A gathering field, a flight master to learn, a leveling hub and Lothos
# Riftwaker (attunestep.py) are each a walk out of town, and a family waiting
# on a vendor meets there instead of scattering; the vendor, bank, mail,
# auction and trainer passes keep their turns.
AWAY_CLAIMANTS = frozenset({"gather", "flight", "level", "attunement"})

# THE PASSES THAT YIELD THE COLUMN TO A BAG-ROOM TRIP (#170, #4185). A
# gathering walk hands the column to the vendor and bank trips while a member
# is at the bag floor, so taking it off a vendor walk that is still closing
# on its counter only hands it to a pass that defers to that walk: on the dev
# realm the vendor walk lost the column at 892s and no family sold anything.
# Against these a bag-room holder that gained ground inside STALL_SECONDS
# keeps the column past its lease; one that stopped closing still yields.
# The guild fund's own low-rung claimant (#2622): walks the master to an
# own-side vault or mailbox only when no campaign/raid owns the traveller and
# no higher-rung town pass holds or waits for the column. After
# LOW_RUNG_PROMOTE_SECONDS (six hours of waiting, long enough that every
# other town pass runs first while bounding starvation on a busy slot),
# it counts as an ordinary claimant (never against a campaign or raid, and
# an urgent bag-room errand still cuts it).
GUILD_FUND_CLAIMANT = "guild fund"
LOW_RUNG_CLAIMANTS = frozenset({GUILD_FUND_CLAIMANT})
LOW_RUNG_PROMOTE_SECONDS = 6 * 3600.0

YIELDS_TO_BAG_ROOM = frozenset({"gather", GUILD_FUND_CLAIMANT})

# THE WALK NOBODY CUTS SHORT WHILE IT CLOSES (#4714). The attunement's walk
# crosses a zone of lava, waits for its followers on the way, and is worth
# nothing until the family stands beside the quest giver. Cut 131 yards short
# for a vendor trip, it starts again from a capital. So while it gained ground
# inside STALL_SECONDS no pass takes its column, an urgent or a starved one
# included; once it stops closing the ordinary rules apply, and
# attunestep.HOLD_LIMIT_SECONDS bounds the whole of it.
KEEPS_WHILE_CLOSING = frozenset({"attunement"})
# ON A WINDING ROAD THE STRAIGHT LINE STOPS SHRINKING WHILE THE LEADER WALKS.
# The way to Lothos goes round his mountain, and a leader 117 yards short of
# him had the column taken after STALL_SECONDS, still under way. So while the
# module's intent book says that it drives the errand, the nearest reading may
# be this old. A walk that stands ends here all the same.
DRIVEN_STALL_SECONDS = 1200.0
# Carried off by this much, such a walk is measured again from where it is. Its
# ground gained was read against the nearest it had ever been, so a leader a
# town trip had flown back from 1,461 yards out was closing again from 9,300
# and read as standing still, and the next errand took the column.
SET_BACK_YARDS = 500.0


def is_town_stop(claimant: str, distance: float | None) -> bool:
    """Whether this ask is a short town stop rather than an ordinary trip."""
    if claimant not in STOP_CLAIMANTS or distance is None:
        return False
    try:
        yards = float(distance)
    except (TypeError, ValueError):
        return False
    return 0.0 <= yards <= TOWN_STOP_YARDS


def stop_yards(claimant: str, distance: float | None) -> float | None:
    """`distance` when it makes this ask a town stop, else None.

    For a pass whose far trips have their own give-up (the vendor pass's is
    vendor_stall): a distance handed to `Slot.want` also arms `_measure`, and
    a far walk is measured against the NEAREST counter, which need not be the
    one the module walks it to.
    """
    return distance if is_town_stop(claimant, distance) else None


# The verdicts. Strings rather than an enum for the reason every other decision
# vocabulary in this package uses strings (`bag_pressure.VENDOR_ERRAND_*`,
# `bank.BANK_ERRAND_*`): they appear in log lines and in test assertions, and a
# name that reads the same in both is worth more than type machinery here.
SLOT_TAKE = "take"
SLOT_HOLD = "hold"
SLOT_WAIT = "wait"
SLOT_PREEMPT = "preempt"
SLOT_CLEAR = "clear"
SLOT_NOT_THE_LEADER = "not the leader"
# The owner hands back an aim it cannot reach (#227). Not granted.
SLOT_GIVE_UP = "give up"

# The verdicts under which the caller ends up with the traveller. `SLOT_HOLD`
# is in here and writes nothing: the column already says what the caller wanted
# it to say, and re-writing it makes mod-overseer's aim book erase its own state
# and read a standing errand as a brand new one, releasing and re-taking the
# counter hold every time (tracker-8352ce91).
GRANTED = (SLOT_TAKE, SLOT_HOLD, SLOT_PREEMPT, SLOT_CLEAR)


@dataclasses.dataclass(frozen=True)
class Holder:
    """Who has the traveller, what they wrote, and since when.

    `claimant` is empty for an ORPHAN - an aim found in the column that this
    process did not put there, or does not remember putting there. `since` is
    a monotonic reading supplied by the caller, never a wall clock: this is a
    duration question and the wall clock moves.
    """

    claimant: str
    character: str
    aim: str
    since: float


@dataclasses.dataclass(frozen=True)
class Want:
    """A pass that asked for the traveller and did not get it.

    Two clocks, and they are different questions. `waiting_since` is how long
    this pass has been starved, which is what decides the order, and it
    survives every re-ask. `last_asked` is whether the pass is still asking at
    all, which is what decides whether anybody should still be yielding to it.
    """

    claimant: str
    waiting_since: float
    last_asked: float


@dataclasses.dataclass(frozen=True)
class Decision:
    """What the caller should do, and the sentence explaining it.

    `release` is the errand that must be handed back BEFORE the write, and it
    is only ever set on a preemption. The caller executes it as a
    compare-and-swap on the aim named here, so a column that changed hands
    between the read that produced this decision and the write that acts on it
    matches nothing and is left alone.
    """

    verdict: str
    reason: str
    claimant: str = ""
    aim: str = ""
    character: str = ""
    release: Holder | None = None
    inherit_since: float | None = None
    # Granted as a short town stop (see STOP_CLAIMANTS), which `settle`
    # records so the stop is not preempted or handed back while it walks.
    stop: bool = False

    @property
    def granted(self) -> bool:
        return self.verdict in GRANTED

    @property
    def writes(self) -> bool:
        """Whether acting on this decision writes the column at all."""
        return self.verdict in (SLOT_TAKE, SLOT_PREEMPT)


TRAINING_STOP_PREFIX = "trainer:"
# How long an orphan training stop may stand unchanged before it is handed back
# (#2087): the orphan lease, the module's own 20 minute travel backstop.
STALE_STOP_SECONDS = ORPHAN_LEASE_SECONDS


def is_ground_point(aim) -> bool:
    """A raw `at:<map>:<x>,<y>,<z>` point, as `travel.ground_aim` writes it."""
    return isinstance(aim, str) and aim.startswith("at:")


def urgent_raw_exempt(urgent: bool) -> bool:
    """An urgent ask (a full bag blocking loot) is never held by the ceiling."""
    return bool(urgent)


def is_training_stop_aim(aim) -> bool:
    """Whether `aim` is a module training stop, `trainer:<creature entry>` (#2087).

    The module's leader intent writes it when a family's learns need a
    trainer. A bare decimal is a different aim (a vendor entry the craft
    supply pass writes), and the `profession trainer` keyword is a standing
    learn plan that carries `learn_skill`: neither is matched here.
    """
    text = str(aim or "")
    if not text.startswith(TRAINING_STOP_PREFIX):
        return False
    entry = text[len(TRAINING_STOP_PREFIX) :]
    return entry.isascii() and entry.isdecimal() and int(entry) > 0


def lease_for(
    holder: Holder | None,
    lease: float = LEASE_SECONDS,
    orphan_lease: float = ORPHAN_LEASE_SECONDS,
    long_leases=None,
) -> float:
    """How long this holder may keep the traveller while somebody waits.

    An orphan gets the longer one. See ORPHAN_LEASE_SECONDS: the shorter lease
    is a promise this process can only make about errands it issued itself.

    `long_leases` is {claimant: seconds} for the passes whose walk is longer
    than a town errand's, and it is keyed on the CLAIMANT rather than on the
    aim (tracker-7b0cca2d). The aim cannot carry it: a gathering aim and a forge aim
    are both `at:<map>:<x>,<y>,<z>` and nothing in the string says which walk
    it is. The claimant is the pass that asked, which is exactly the thing
    whose trip length is known.

    A claimant with no entry gets `lease`, so adding one pass's longer walk
    cannot quietly change anybody else's.
    """
    if holder is None:
        return 0.0
    if not holder.claimant:
        return min(orphan_lease, ORPHAN_GROUND_GRACE_SECONDS)
    if long_leases:
        try:
            return float(long_leases.get(holder.claimant, lease))
        except (TypeError, ValueError):
            return lease
    return lease


def leases_for_ask(long_leases, firm_leases, urgent: bool) -> dict:
    """The {claimant: seconds} map one ask is decided against (#16).

    An urgent ask zeroes every lease (`Slot.want`), so it sees only the FIRM
    ones: a holder named in `firm_leases` keeps its lease against it, and
    every other holder has none. An ordinary ask sees every long lease, with
    a firm entry winning where a claimant is named in both, so a firm lease is
    never shorter for a calm ask than for an urgent one.
    """
    firm = dict(firm_leases or {})
    if urgent:
        return firm
    merged = dict(long_leases or {})
    merged.update(firm)
    return merged


def fresh_wants(wants, now: float, want_fresh: float = WANT_FRESH_SECONDS) -> list:
    """The wants still being renewed, oldest wait first.

    Sorted by how long each has been starved, and then by name. The second key
    does nothing on a live realm - two monotonic readings are never equal - and
    exists so the order is the same every run for a test that supplies round
    numbers.

    THE FILTER IS THE HALF THAT MATTERS. A want is registered by a pass that
    ran and was refused, so a living loop renews its own every cycle; one that
    stops being renewed belongs to a pass that no longer wants the traveller,
    and yielding to it would hold the whole family's town work still on behalf
    of nobody.
    """
    live = [w for w in wants if (now - w.last_asked) <= want_fresh]
    return sorted(live, key=lambda w: (w.waiting_since, w.claimant))


def stranded_nonleader_aims(aims, leader: str, *, ground, releasable) -> tuple:
    """Return stale releasable ground aims held by somebody except ``leader``.

    Only the family leader can walk an economy errand. A prior leader change or
    an older writer can leave a positional aim on a follower; mod-overseer then
    refuses to move it, while the non-empty column still suppresses that
    follower's normal drive. The adapter supplies the two policy predicates so
    this function remains pure and does not know which aims are safe to hand
    back.
    """
    if not leader:
        return ()
    return tuple(
        sorted(
            name
            for name, aim in (aims or {}).items()
            if name != leader and str(aim or "") and ground(aim) and releasable(aim)
        )
    )


# HOW LONG A FOLLOWER'S GROUND AIM MUST STAND UNCHANGED BEFORE IT IS STALE
# (#4736). mod-overseer writes the same kind of aim on a member that fell far
# behind: the place where its leader stands. The column does not say who wrote
# it, and a sweep that took every such aim for a leftover ended the walk back a
# minute after it began. The module gives up a walk that gains no ground after
# twenty minutes (TRAVEL_BACKSTOP_SECONDS), so an aim older than this is nobody's.
STALE_AIM_SECONDS = 25 * 60.0


def aims_that_stood(seen: dict, aims: dict, names, now: float) -> tuple:
    """(what to remember, who may be swept) of the followers' aims in `names`.

    `seen` is what the last sweep of this family remembered, name -> (aim,
    since). An aim that changed starts anew, and a name not in `names` is
    forgotten, so the count never spans two errands."""
    kept = {}
    for name in names:
        aim = aims.get(name, "")
        before = seen.get(name)
        kept[name] = before if before and before[0] == aim else (aim, now)
    return kept, tuple(
        name for name in names if now - kept[name][1] >= STALE_AIM_SECONDS
    )


# HOW FAR FROM A DUNGEON DOOR A FOLLOWER'S ECONOMY AIM MUST BE BEFORE IT IS
# PLAINLY NOT THE RUN'S (wow-overseer#230). A run's staging point, corridor
# waypoints and door aims all sit near its door; the longest measured approach
# corridor, Wailing Caverns', descends about 465 yards. Eight hundred clears it.
RUN_DOOR_KEEP_YARDS = 800.0


def _ground_point(aim: str):
    """(map, x, y) of an `at:<map>:<x>,<y>,<z>` aim, or None when unreadable.

    Only for the distance test below. An aim this cannot read is answered
    None, and the caller keeps it: an unreadable aim is never released.
    """
    text = str(aim or "")
    if not text.startswith("at:"):
        return None
    try:
        map_part, rest = text[3:].split(":", 1)
        x, y = rest.split(",")[:2]
        return int(map_part), float(x), float(y)
    except (ValueError, IndexError):
        return None


def aim_near(aim, spot, yards: float) -> bool:
    """Whether a ground aim ends within `yards` of `spot` ({map, x, y}).

    False for an aim it cannot read and for no spot."""
    point = _ground_point(aim)
    if point is None or not spot or point[0] != int(spot["map"]):
        return False
    gap = (float(spot["x"]) - point[1]) ** 2 + (float(spot["y"]) - point[2]) ** 2
    return gap**0.5 <= yards


def stranded_aims_far_from_doors(
    aims,
    leader: str,
    *,
    ground,
    releasable,
    doors,
    keep_yards: float = RUN_DOOR_KEEP_YARDS,
) -> tuple:
    """`stranded_nonleader_aims`, narrowed for a family in a dungeon run.

    wow-overseer#230: four Horde followers carried a Barrens mailbox aim into a
    Ragefire run, and when ENTER lifted the stage holds one of them walked 1,863
    yards to it from twelve yards short of the door. The plain sweep is skipped
    during a run because a run's own escorts are ground aims too. This keeps
    every aim within `keep_yards` of one of the run's doors, `doors` being
    (map, x, y) triples, and every aim it cannot read, and releases the rest.
    With no door known it releases nothing.
    """
    if not doors:
        return ()
    released = []
    for name in stranded_nonleader_aims(
        aims, leader, ground=ground, releasable=releasable
    ):
        point = _ground_point((aims or {}).get(name, ""))
        if point is None:
            continue
        near = any(
            door_map == point[0]
            and ((door_x - point[1]) ** 2 + (door_y - point[2]) ** 2) ** 0.5
            <= keep_yards
            for door_map, door_x, door_y in (doors or ())
        )
        if not near:
            released.append(name)
    return tuple(released)


@dataclasses.dataclass(frozen=True)
class Cohort:
    """One family from `overseer_roster.family`, and who walks it (#150).

    `key` is the roster's own `family` value, `leader` the character carrying
    `lead = 1` in that family (the one mod-overseer walks), and `names` every
    enabled member. The bridge keeps one `Slot` per key, because each family
    has its own traveller and its own column.
    """

    key: str
    leader: str
    names: tuple = ()


def other_cohorts(rows, own_names, questers=()) -> tuple:
    """Every roster family this bridge does not already drive, with a leader.

    `rows` carry name, family and lead, one per enabled roster row. A family
    sharing any name with `own_names` is this bridge's own and is left out, so
    no character is passed twice. The leader is the `lead = 1` row; failing
    that, the member whose name is the family key (the column defaults to the
    head's name); failing both, the family is left out, because without a
    traveller a vendor errand has nobody to walk and every aim would be
    stranded.

    A QUESTER IS IN NO FAMILY (#3839). `questers` are the questers' names
    (raidteams.quester_names); their rows are skipped. Live, a quester is a
    random bot with no roster row, driven only by the questers' pass. A
    proving world logs a quester cast in through a roster row of its own
    (ephemeral/sqlgen.py roster_login), and read as a family it got town
    errands, guild jobs and a campaign queue, which held every questers' step
    ("held: the member is on a town errand") so no quest decree could pass.
    """
    own = {str(name) for name in own_names}
    skip = {str(name) for name in questers}
    grouped: dict = {}
    leads: dict = {}
    for row in rows:
        key = str(row.get("family") or "").strip()
        name = str(row.get("name") or "").strip()
        if not key or not name or name in skip:
            continue
        grouped.setdefault(key, set()).add(name)
        try:
            if int(row.get("lead") or 0) == 1:
                leads.setdefault(key, set()).add(name)
        except (TypeError, ValueError):
            continue
    out = []
    for key in sorted(grouped):
        names = grouped[key]
        if names & own:
            continue
        lead = sorted(leads.get(key, ()))
        leader = lead[0] if lead else (key if key in names else "")
        if not leader:
            continue
        out.append(Cohort(key=key, leader=leader, names=tuple(sorted(names))))
    return tuple(out)


def urgent_ground_release(
    *,
    aim: str,
    pressure: bool,
    in_run: bool,
    errand_active: bool = False,
    hold_released: bool = False,
    ground,
) -> bool:
    """Whether bag pressure may interrupt a stale positional town aim.

    An active town errand owns its mailbox or counter aim. Releasing that aim
    lets the vendor pass immediately take the same travel column, which makes
    the errand reacquire it on its next tick and can keep the leader circling.

    NOT ONCE THE BAG HOLD IS RELEASED (#872). `hold_released` is whether the
    family's hold at the bag floor has timed out (bag_pressure.bag_hold_stuck):
    no town pass made room in BAG_HOLD_STUCK_SECONDS, so the family was sent
    questing. The same bags are then no reason to tear down the walk it was
    sent on. Measured on the dev realm 2026-10-18: Grug's family was released
    to quest at 18:23Z, the level pass won the leader's walk to Nijel's Point
    six times in four hours, and five of those walks were released here under
    bag pressure within six minutes, for a vendor trip that sold nothing.
    """
    return bool(
        pressure
        and not in_run
        and not errand_active
        and not hold_released
        and str(aim or "")
        and ground(aim)
    )


def _queue_rung(claimant: str, wait_seconds: float = 0.0) -> int:
    """Single queue rung shared by all askers: 1 for a low-rung claimant
    before LOW_RUNG_PROMOTE_SECONDS, 0 once promoted or for any other pass."""
    if claimant in LOW_RUNG_CLAIMANTS and wait_seconds < LOW_RUNG_PROMOTE_SECONDS:
        return 1
    return 0


def _ahead_of(claimant: str, wants, now: float, want_fresh: float) -> list:
    """The live wants that outrank `claimant`'s own.

    RANKED BY THIS PASS'S OWN RECORDED WAIT, NOT BY WHETHER ITS LAST ASK IS
    STILL FRESH (tracker-4c60d7e5). Freshness answers "is this loop still asking?",
    which is the right filter for the passes being yielded TO. It is the wrong
    filter for the pass DOING the asking, because a pass that is asking right
    now is by definition still asking.

    WHAT THE OLD READING COST. The previous version walked `fresh_wants` and
    stopped at the claimant's own entry - so a claimant whose entry was not in
    that list, because its cycle is longer than `WANT_FRESH_SECONDS`, fell off
    the end of the loop and was handed the WHOLE live queue as "ahead of me",
    however long it had actually been starved. Measured on wow-dev 2026-09-19,
    three minutes apart, with a dead `auctioneer` aim on an expired 300s lease
    sitting between the two passes the whole time:

        14:36:49 guild bank waits: ... but flight has been waiting 1020s
                 longer and takes the slot first
        14:39:48 flight waits: ... but guild bank has been waiting -1020s
                 longer and takes the slot first

    THE TWO NUMBERS ARE THE SAME MAGNITUDE WITH OPPOSITE SIGNS, and that is the
    whole proof. `flight` began waiting at 13:39:48 and `guild bank` at
    13:56:48, so the gap between them really is 1020 seconds and `flight` really
    is the older. The first line reads that correctly. The second has the two
    roles the wrong way round, because `flight`'s own last ask had just gone
    stale and it was therefore ranked behind every live want - including one
    that started seventeen minutes after it. Each pass is told in turn to stand
    aside for the other, neither ever takes the column, and that dead errand
    went on being held for another eight minutes. In a seven-pass simulation of
    the same cycles one such pass drops the whole column from 25 grants in 3.3
    hours to 3, with four of the seven never served at all.

    A claimant with no want AT ALL is unchanged: `_own_wait` answers `now` for
    it, every live want sorts before that, and a first ask still queues behind
    everybody exactly as it did before.
    """
    own_since = _own_wait(claimant, wants, now)
    mine = (_queue_rung(claimant, now - own_since), own_since, claimant)
    return [
        want
        for want in fresh_wants(wants, now, want_fresh)
        if want.claimant != claimant
        and (
            _queue_rung(want.claimant, now - want.waiting_since),
            want.waiting_since,
            want.claimant,
        )
        < mine
    ]


def _starved_ahead(claimant: str, wants, now: float, want_fresh: float) -> list:
    """The live wants past STARVED_SECONDS that outrank `claimant` (#1601).

    Ranked exactly as `_ahead_of` ranks, by the recorded wait and then by
    name, so the oldest starved pass goes first and a starved asker is never
    held up by a pass that started waiting after it.

    THE ASKER'S OWN WAIT IS NEEDED HERE, AND IT IS ALWAYS A WAIT. `wants`
    carries the asker's own want whenever it has asked before, and then
    `_own_wait` is its `waiting_since`: two starved passes must not each be
    told to stand aside for the other. An asker with no want gets `now`, its
    first ask, which every starved want sorts before, so it waits behind them.
    """
    mine = (_own_wait(claimant, wants, now), claimant)
    return [
        want
        for want in fresh_wants(wants, now, want_fresh)
        if now - want.waiting_since
        >= (
            LOW_RUNG_PROMOTE_SECONDS
            if want.claimant in LOW_RUNG_CLAIMANTS
            else STARVED_SECONDS
        )
        and want.claimant != claimant
        and (want.waiting_since, want.claimant) < mine
    ]


def _owed_wait(
    claimant: str, character: str, aim: str, owed: Want, now: float, free: bool
) -> Decision:
    """The wait for a pass that is not the starved one owed the turn."""
    return Decision(
        verdict=SLOT_WAIT,
        reason="%s waits: %s has waited %ds for the traveller %s, past the "
        "%ds bound, and is owed the %s before any stop, urgent or priority ask"
        % (
            claimant,
            owed.claimant,
            int(now - owed.waiting_since),
            character,
            int(STARVED_SECONDS),
            "free column" if free else "next turn",
        ),
        claimant=claimant,
        aim=aim,
        character=character,
    )


def decide(
    *,
    claimant: str,
    character: str,
    aim: str,
    leader: str,
    column: str,
    retaskable,
    holder: Holder | None,
    wants,
    last_served,
    now: float,
    urgent: bool = False,
    priority: bool = False,
    lease: float = LEASE_SECONDS,
    orphan_lease: float = ORPHAN_LEASE_SECONDS,
    long_leases=None,
    want_fresh: float = WANT_FRESH_SECONDS,
    releasable=None,
    stop: bool = False,
) -> Decision:
    """May this pass have the traveller, and what has to happen first.

    Every fact comes in as an argument, including the two the caller has to
    read from the world (`leader` and `column`) and the guard that decides what
    an aim may legally be written over (`retaskable`, which is
    `bridge._retaskable_from(aim)`). Passing that in rather than re-deriving it
    is what keeps this module from becoming a second, quieter copy of the SQL
    guard: THIS NEVER GRANTS A WRITE THE UPDATE WOULD REFUSE, because it asks
    the same tuple the UPDATE's WHERE clause is built from.

    `releasable` answers "could this process hand that aim back?" - it is
    `bridge._is_economy_aim`, and a profession trainer errand answers False, so
    a trainer errand can never be preempted by anybody. Its default is the
    fail-closed one: with no predicate supplied nothing is releasable and
    nothing is ever preempted.

    A STALE `column` CANNOT BECOME A WRONG WRITE, which is the property that
    makes reading it here safe at all. Both effects a decision can carry are
    compare-and-swaps: the release names the exact aim it is handing back, and
    the write carries `_write_trade_errand`'s own `travel_npc IN (...)` guard.
    A column that changed hands in between therefore matches nothing, and the
    worst a stale read costs is one wasted cycle.
    """
    if releasable is None:

        def releasable(_aim):
            return False

    if not aim:
        # A pass with nothing to ask for is not a waiter, and `Slot.want`
        # registers no want for a decision carrying no aim. Answering anything
        # else would let an empty aim hold the column still for a journey
        # nobody wants taken.
        return Decision(
            verdict=SLOT_WAIT,
            reason="%s asked for the traveller without naming an aim, so "
            "nothing was decided" % claimant,
            claimant=claimant,
            character=character,
        )

    if character != leader:
        # THE ONE SEAT IS THE LEADER'S. mod-overseer refuses to send anybody
        # who is not carrying `new rpg` - "'Ugga' was sent to 'vendor' but does
        # not carry `new rpg` - nothing walks it anywhere" - and it is not
        # merely inert: an aim on a follower is never released, because the
        # arrival check that would release it sits below the refusal, and it
        # bills that character 15 seconds of economy errand budget on every
        # travel poll until it is refused for fifteen minutes.
        return Decision(
            verdict=SLOT_NOT_THE_LEADER,
            reason="%s asked to aim %s, who is not the leader (%s carries "
            "`new rpg`), so nothing was written - aiming a follower is "
            "an UPDATE that moves nobody" % (claimant, character, leader or "nobody"),
            claimant=claimant,
            aim=aim,
            character=character,
        )

    holder = _reconcile(holder, leader=leader, column=column, now=now)
    ours = holder is not None and holder.claimant == claimant

    if ours and holder.aim == aim:
        # ALREADY OURS AND ALREADY WRITTEN. Nothing is re-asserted: the column
        # says what this pass wanted it to say, and writing the same word again
        # makes the aim book read a standing errand as a new one. The lease is
        # NOT renewed here, which is rule 2 and the only thing that stops a
        # never-finishing errand living for ever by being asked for again.
        return Decision(
            verdict=SLOT_HOLD,
            reason="%s already holds the traveller %s with %r, taken %ds ago"
            % (claimant, character, aim, int(now - holder.since)),
            claimant=claimant,
            aim=aim,
            character=character,
            inherit_since=holder.since,
        )

    if holder is not None and holder.aim in tuple(retaskable or ()):
        # A REFINEMENT, AND THE UPDATE WOULD ALLOW IT. `_retaskable_from` lets
        # a named creature entry be written over a plain `vendor` because they
        # are the same errand at two resolutions (tracker-eec6bf18), and refusing
        # that here would leave that fix inert exactly as an idle-only guard
        # would have. The lease is INHERITED rather than restarted: two passes
        # refining each other's aims must not be able to launder a lease
        # between them and keep the column for ever.
        #
        # AN ORPHAN'S CLOCK IS NOT INHERITED (#225). Laundering takes two
        # owners, and an orphan has none. It also runs on the 1200s orphan
        # lease, so the old clock carried over to the ordinary 300s lease is
        # already spent. Measured on wow-dev: the bag trip refined an orphan
        # '3487' 730s after it was first seen, held a lease that was 430s
        # expired on arrival, and lost the leader to clearance 17 yards from
        # the bag vendor.
        return Decision(
            verdict=SLOT_TAKE,
            reason="%s refines %s's %r on %s into %r, which is the same errand "
            "at a sharper resolution"
            % (
                claimant,
                holder.claimant or "an unknown pass",
                holder.aim,
                character,
                aim,
            ),
            claimant=claimant,
            aim=aim,
            character=character,
            inherit_since=holder.since if holder.claimant else None,
        )

    if holder is None:
        return _free_column(
            claimant=claimant,
            character=character,
            aim=aim,
            wants=wants,
            last_served=last_served,
            now=now,
            want_fresh=want_fresh,
            urgent=urgent,
            priority=priority,
            stop=stop,
        )
    return _held_column(
        claimant=claimant,
        character=character,
        aim=aim,
        holder=holder,
        wants=wants,
        now=now,
        lease=lease,
        orphan_lease=orphan_lease,
        long_leases=long_leases,
        want_fresh=want_fresh,
        releasable=releasable,
        urgent=urgent,
        priority=priority,
    )


def decide_idle(
    *,
    claimant: str,
    character: str,
    leader: str,
    column: str,
    holder: Holder | None,
    wants,
    now: float,
    lease: float = LEASE_SECONDS,
    orphan_lease: float = ORPHAN_LEASE_SECONDS,
    long_leases=None,
    want_fresh: float = WANT_FRESH_SECONDS,
    releasable=None,
) -> Decision:
    """May this drive have an empty travel column?"""
    if releasable is None:

        def releasable(_aim):
            return False

    if character != leader:
        return Decision(
            verdict=SLOT_NOT_THE_LEADER,
            reason="%s asked to idle %s, who is not the leader" % (claimant, character),
            claimant=claimant,
            character=character,
        )
    holder = _reconcile(holder, leader=leader, column=column, now=now)
    if holder is None:
        return Decision(
            verdict=SLOT_CLEAR,
            reason="%s has the idle traveller; the column was already free" % claimant,
            claimant=claimant,
            character=character,
        )
    return _held_column(
        claimant=claimant,
        character=character,
        aim="",
        holder=holder,
        wants=wants,
        now=now,
        lease=lease,
        orphan_lease=orphan_lease,
        long_leases=long_leases,
        want_fresh=want_fresh,
        releasable=releasable,
        clearing=True,
    )


def _free_column(
    *,
    claimant: str,
    character: str,
    aim: str,
    wants,
    last_served,
    now: float,
    want_fresh: float,
    urgent: bool = False,
    priority: bool = False,
    stop: bool = False,
) -> Decision:
    """Nobody is holding the traveller. Is it this pass's turn to take it?

    SPLIT OUT OF `decide` RATHER THAN INLINE, so that the three questions -
    "may this pass be aimed at all", "is the column free", "whose turn is it" -
    are three things to read instead of one. `decide` keeps the guards, which
    are the ones a reader has to see first.
    """
    # A loot-blocking bag failure is not an ordinary fairness wait. If the
    # column is free, urgent maintenance takes it even when an older auction
    # or bank want is registered.
    #
    # A SHORT TOWN STOP DOES NOT QUEUE EITHER (see STOP_CLAIMANTS). It is a
    # walk of a few dozen yards in the town the family is already standing
    # in, and making it wait a whole round behind trips across the zone is
    # how a mailbox 40 yards away went unvisited for a day.
    #
    # EXCEPT AHEAD OF A STARVED PASS (#1601, STARVED_SECONDS): neither a stop
    # nor urgency may take the free column from a pass owed it.
    starved = _starved_ahead(claimant, wants, now, want_fresh)
    if starved:
        return _owed_wait(claimant, character, aim, starved[0], now, free=True)
    if stop:
        return Decision(
            verdict=SLOT_TAKE,
            reason="%s takes the traveller %s for a short town stop at %r; "
            "the column was free and a stop in the same town goes ahead of "
            "the queue" % (claimant, character, aim),
            claimant=claimant,
            aim=aim,
            character=character,
            stop=True,
        )
    ahead = [] if urgent or priority else _ahead_of(claimant, wants, now, want_fresh)
    mine_served = last_served.get(claimant)
    # WHO IS OWED THE NEXT TURN. Only a pass that has been waiting longer than
    # this one (that is what `ahead` means) AND has not had the traveller since
    # this one did. A pass that has never been served at all is owed it
    # outright; a pass that has never been served ITSELF owes nobody, because
    # it cannot have taken a turn from anybody.
    own_rung = _queue_rung(claimant, now - _own_wait(claimant, wants, now))
    higher = [
        want
        for want in ahead
        if _queue_rung(want.claimant, now - want.waiting_since) < own_rung
    ]
    yielded = higher or (
        []
        if mine_served is None
        else [
            want
            for want in ahead
            if last_served.get(want.claimant) is None
            or mine_served > last_served[want.claimant]
        ]
    )
    if yielded:
        # YIELDING A FREE COLUMN, WHICH IS THE HALF THAT MAKES THIS FAIR. This
        # pass could take it - nobody is holding it - but a pass that has been
        # waiting longer than this one, and that has not had the traveller
        # since this one did, is owed the next turn. Without this a 300-second
        # pass simply wins every race against a 600-second one for ever, which
        # is how the guild bank pass spent its whole life.
        first = yielded[0]
        return Decision(
            verdict=SLOT_WAIT,
            reason="%s stands aside: the column is free but %s has been "
            "waiting %ds for it and %s had the traveller more "
            "recently"
            % (claimant, first.claimant, int(now - first.waiting_since), claimant),
            claimant=claimant,
            aim=aim,
            character=character,
        )
    return Decision(
        verdict=SLOT_TAKE,
        reason="%s takes the traveller %s for %r; the column was free"
        % (claimant, character, aim),
        claimant=claimant,
        aim=aim,
        character=character,
    )


def _held_column(
    *,
    claimant: str,
    character: str,
    aim: str,
    holder: Holder,
    wants,
    now: float,
    lease: float,
    orphan_lease: float,
    want_fresh: float,
    releasable,
    clearing: bool = False,
    urgent: bool = False,
    priority: bool = False,
    long_leases=None,
) -> Decision:
    """Somebody else has the traveller. Wait, or take it off them?

    THE ONLY PLACE A PREEMPTION IS DECIDED, and it takes three things to agree:
    the aim must be one this process could hand back, the lease must have run
    out, and no other pass may have been starved longer unless its bounded
    priority turn has arrived. Any one of them missing is a wait.

    THE THIRD ONE RANKS ON THE WAIT AND NOT ON THE ASK (tracker-4c60d7e5). `ahead`
    comes from `_ahead_of`, which compares every live want against this
    claimant's own recorded `waiting_since`, so nothing in it can be a pass
    that started waiting later. When that was not true, two passes each got
    told in turn to stand aside for the other and a lapsed lease stayed held by
    nobody's errand for as long as both kept asking.
    """
    held_for = now - holder.since
    allowed = lease_for(holder, lease, orphan_lease, long_leases)
    owner = holder.claimant or "an unknown writer"

    # A STALE TRAINING STOP IS THE ONE UNTOUCHABLE AIM WITH AN END (#2087). The
    # module writes `trainer:<entry>` itself, and a stop it cannot walk (a
    # trainer 829 yards off behind ground it cannot prove) stood 17 hours with
    # nobody handing it back, so every pass waited "no lease applies to it".
    # Only an ORPHAN is eligible, and only on the orphan lease: legitimate
    # stops end by themselves in at most about 11 minutes (the dev realm's
    # 89 stops over two days: longest 674s), far inside 1200s. The bridge
    # hands it back through a compare-and-swap that still refuses a live
    # `learn_skill`, so the lease can only ever clear a stop, never a learn.
    # The bound is its own constant and is not the `orphan_lease` argument:
    # an urgent ask zeroes that one, and urgency must never take a stop.
    stale_stop = (
        not holder.claimant
        and is_training_stop_aim(holder.aim)
        and held_for >= STALE_STOP_SECONDS
    )

    if not releasable(holder.aim) and not stale_stop:
        # NOT OURS TO HAND BACK, SO NOT OURS TO TAKE. A profession trainer
        # errand is a standing plan that outlives a town run and carries
        # `learn_skill` with it; blanking one is tracker-19007087's bug, and
        # `_release_trade_errand` refuses it for the same reason one step
        # later. A pass waits here however long it takes.
        return Decision(
            verdict=SLOT_WAIT,
            reason="%s waits: %s carries %r, which is not an errand the "
            "economy may hand back, so no lease applies to it"
            % (claimant, character, holder.aim),
            claimant=claimant,
            aim=aim,
            character=character,
        )

    if held_for < allowed:
        return Decision(
            verdict=SLOT_WAIT,
            reason="%s waits for %s's %r on %s, held %ds of a %ds lease "
            "(%ds left)"
            % (
                claimant,
                owner,
                holder.aim,
                character,
                int(held_for),
                int(allowed),
                int(allowed - held_for),
            ),
            claimant=claimant,
            aim=aim,
            character=character,
        )

    # A STARVED PASS IS OWED IT FIRST (#1601), urgent or priority asker alike.
    starved = _starved_ahead(claimant, wants, now, want_fresh)
    if starved and not clearing:
        return _owed_wait(claimant, character, aim, starved[0], now, free=False)

    # Urgent bag pressure and an earned priority turn may preempt an expired
    # releasable errand even when a different pass has been waiting longer.
    ahead = [] if urgent or priority else _ahead_of(claimant, wants, now, want_fresh)
    if ahead:
        # THE LEASE HAS RUN OUT BUT IT IS NOT THIS PASS'S TURN. Somebody has
        # been starved longer, and handing the column to whoever happened to
        # run first at the moment the lease lapsed is the same coin toss this
        # module exists to replace.
        return Decision(
            verdict=SLOT_WAIT,
            reason="%s waits: %s's %r on %s is past its %ds lease, but %s has "
            "been waiting %ds longer and takes the slot first"
            % (
                claimant,
                owner,
                holder.aim,
                character,
                int(allowed),
                ahead[0].claimant,
                int(_own_wait(claimant, wants, now) - ahead[0].waiting_since),
            ),
            claimant=claimant,
            aim=aim,
            character=character,
        )

    issue = "tracker-2ecc0e42" if clearing else "tracker-8cabd791"
    return Decision(
        verdict=SLOT_CLEAR if clearing else SLOT_PREEMPT,
        reason="%s takes the traveller %s from %s: %r has held the family's "
        "one travel column for %ds, past its %ds lease, and an errand "
        "that cannot finish must not hold it for ever (%s)"
        % (claimant, character, owner, holder.aim, int(held_for), int(allowed), issue),
        claimant=claimant,
        aim=aim,
        character=character,
        release=holder,
    )


# How long one pass may keep the traveller reserved (#225). The orphan lease,
# the ceiling this file already puts on an errand nobody can hand back.
RESERVE_SECONDS = ORPHAN_LEASE_SECONDS

# WHO OWNS THE LEADER'S WALK WHEN TWO PASSES BOTH RESERVE IT (#1375).
#
# Two passes reserve the traveller: the family's town errand (the bag-room
# errand that walks the family to the vendor, the banker and the tidy) and the
# bag vendor trip. Each reservation used to REPLACE the other, so each pass in
# turn owned the leader, asked urgently, zeroed the other's lease and took the
# column off it, and a third urgent pass could take it off the errand once the
# bag trip had replaced the errand's reservation. The errand's walk and its
# vendor and bank steps ran out of time while the leader changed hands.
#
# ONE OWNER AND A FIXED ORDER. A live reservation is replaced only by a pass
# ranked ahead of its holder; anybody else is refused and waits behind it, and
# the reservation's own ceiling (RESERVE_SECONDS) still bounds the wait. The
# order is the operator's: class quests first, which are walked by the world's
# quest drive and never reserve this column; then the bag-room errand, whose
# town errand comes before the bag vendor trip because the errand runs the
# vendor and bank steps the trip would interrupt; then the queued dungeon,
# which owns the traveller only through `campaign` and stands down while the
# family is held for bag room. A claimant not named here ranks last.
RESERVE_ORDER = ("town errand", "bags")


# WHO AN URGENT ASK MAY CUT IN FRONT OF (#1375).
#
# Urgency zeroes every lease (`Slot.want`), and seven passes ask urgently: the
# town errand, the vendor pass, the bag trip, the bank exit, the gear vendor,
# the weapon master and the auction pass under bag pressure. With nothing
# ranking them, two urgent passes take the column off each other on alternate
# cycles and neither walk lands. So urgency now preempts only a holder ranked
# BEHIND the asker: the bag-room passes (BAG_ROOM_CLAIMANTS, every pass whose
# urgency is bag pressure: selling, listing, banking, the bag trip and the
# errand that walks to them) ahead of every
# other named pass, and every named pass ahead of an orphan (a holder this
# process cannot name). A pass holding the live reservation is the one owner
# and keeps its urgency against anybody. An urgent ask that does not outrank
# the holder is decided as an ordinary one, so the holder keeps its lease and
# the asker its place in the queue.
BAG_ROOM_CLAIMANTS = frozenset(
    {"town errand", "bags", "economy", "bank", "auction", "bag pressure"}
)


def walk_rank(claimant: str) -> int:
    """0 for a bag-room pass, 1 for any other named pass, 2 for an orphan."""
    if not claimant:
        return 2
    return 0 if claimant in BAG_ROOM_CLAIMANTS else 1


# THE AIMS A BAG-ROOM PASS WRITES, WHOEVER THE LEDGER BELIEVES WROTE THEM (#1261).
#
# `walk_rank` ranks a holder by its claimant, and an orphan has none, so a
# sale trip the ledger did not record (a bridge restart, a write that went
# round the door) ranked behind every named pass. Measured on wow-dev
# 2026-11-16: the leader stood at a vendor carrying `vendor`, the ledger read
# it as an orphan first seen that instant, and `mail` and then `town errand`
# each took it at "0s, past its 0s lease" - an urgent ask zeroes the orphan
# lease - so the sale trip never sold and the family sat at the bag floor.
# The aim says whose errand it is when the claimant cannot, so an orphan
# carrying one ranks as the bag-room pass it is. It is a RANK and not an
# exemption: it still runs the ordinary orphan lease,
# so an unrecorded trip that cannot finish is released within the orphan grace (ORPHAN_GROUND_GRACE_SECONDS).
BAG_ROOM_AIMS = frozenset({"vendor", "banker", "auctioneer"})


def holder_rank(holder) -> int:
    """`walk_rank` of a holder, reading an orphan's rank from its aim."""
    if not holder.claimant and holder.aim in BAG_ROOM_AIMS:
        return 0
    return walk_rank(holder.claimant)


def urgency_cuts(claimant: str, holder, reserved: bool) -> bool:
    """Whether an urgent ask by `claimant` may preempt `holder` (#1375)."""
    if holder is None or holder.claimant == claimant:
        return True
    if reserved and not (not holder.claimant and holder.aim in BAG_ROOM_AIMS):
        # A RESERVATION KEEPS ITS URGENCY AGAINST ANYBODY EXCEPT AN UNRECORDED
        # SALE TRIP (#1261): wow-dev 2026-11-16 22:44, the town errand held the
        # reservation and cut an orphan `vendor` aim at 0s, past the grace #2771
        # gave it, because this returned True before the rank was read.
        return True
    if holder.claimant in LOW_RUNG_CLAIMANTS and claimant not in LOW_RUNG_CLAIMANTS:
        return True
    return walk_rank(claimant) < holder_rank(holder)


def reserve_rank(claimant: str) -> int:
    """Where `claimant` stands in RESERVE_ORDER; lower is ahead."""
    try:
        return RESERVE_ORDER.index(claimant)
    except ValueError:
        return len(RESERVE_ORDER)


@dataclasses.dataclass(frozen=True)
class Reservation:
    """One pass owns the traveller for a stated reason, from `since`."""

    claimant: str
    since: float
    why: str

    def live(self, now: float, limit: float = RESERVE_SECONDS) -> bool:
        return now - self.since < limit


def reserved_wait(
    claimant: str, character: str, aim: str, reservation, now: float
) -> Decision | None:
    """A wait for any other pass while a live reservation stands, else None.

    THE ONE OWNER OF THE AIM (#225). A campaign withheld for bag space is
    cured only by a vendor stop. Fairness handed the traveller to clearance
    17 yards short of the bag vendor, so the campaign stayed withheld and
    the family walked off to post letters. While the reservation is live,
    every other pass waits. The reserving pass gets no new rights: it still
    asks the slot like any other pass.
    """
    if reservation is None or not reservation.live(now):
        return None
    if claimant == reservation.claimant:
        return None
    return Decision(
        verdict=SLOT_WAIT,
        reason="%s waits: %s owns the traveller %s while %s (%ds of %ds)"
        % (
            claimant,
            reservation.claimant,
            character,
            reservation.why,
            int(now - reservation.since),
            int(RESERVE_SECONDS),
        ),
        claimant=claimant,
        aim=aim,
        character=character,
    )


def _own_wait(claimant: str, wants, now: float) -> float:
    """When this pass started waiting, or now if it has not been waiting."""
    for want in wants:
        if want.claimant == claimant:
            return want.waiting_since
    return now


def _reconcile(
    holder: Holder | None, *, leader: str, column: str, now: float
) -> Holder | None:
    """What the ledger's holder becomes once the column has been read.

    THE WORLD IS THE AUTHORITY AND THIS MEMORY IS NOT. mod-overseer clears
    `travel_npc` itself when a walk arrives, when its own backstop gives up on
    an unreachable target, and when an errand has killed a character often
    enough to be called off. None of that comes back to this process except as
    an emptied column, so the ledger has to learn it by looking.

      * An empty column means the errand ended, whoever ended it.
      * A column holding something else means somebody wrote it that this
        process did not record - another writer, or this process before a
        restart. It becomes an ORPHAN: a real holder, with no owner, on the
        long lease.
      * A holder recorded against a character who is no longer the leader is
        forgotten. The aim on that row is not this slot's business any more,
        and it moves nobody: only the leader travels.

    IDEMPOTENT, AND CALLED TWICE ON PURPOSE. `Slot.want` runs it to update its
    own memory and `decide` runs it again on the value it is handed, so the
    pure function is correct for a caller that has no ledger at all. The second
    run sees a holder that already matches the column and returns it unchanged,
    clock included.
    """
    if not column:
        return None
    if holder is not None and holder.character == leader and holder.aim == column:
        return holder
    return Holder(claimant="", character=leader, aim=column, since=now)


# The coordinator phases mod-overseer's staging clock runs over (RESETTING,
# GATHERING and BARRIER), as its run timeline names them: the stretch in which
# the module walks the leader to the door on an aim of its own.
#
# RAID_DOOR_PHASES are the raid run's own (#3734): ASSEMBLE and ENTER, in which
# mod-overseer's RaidRunOwnsTheParty says no town trip may open or go on, and
# RESTAGE, the rest between two walks to the same door, where a family sent home
# starts the next walk from town. Read live on Upper Spire order 343
# (2026-12-21), the raid head was hearthed home in ASSEMBLE, died on the way
# with his bind in Stormwind as his aim, and missed the staging deadline three
# times. The reader's window (bridge.STAGING_PHASE_FRESH_SECONDS) bounds a phase
# that never changes.
RAID_DOOR_PHASES = frozenset({"ASSEMBLE", "RESTAGE", "ENTER"})
# Every phase in which a family's own raid order is live and no family town
# errand may start or keep running (#2571).
RAID_ACTIVE_PHASES = frozenset(
    {"FORM", "ASSEMBLE", "ENTER", "HOLD", "CLEAR", "RECOVER", "RESTAGE"}
)
STAGING_PHASES = frozenset({"RESET", "GATHERING", "BARRIER"}) | RAID_DOOR_PHASES


def campaign_owns_traveller(
    active_job: str, leader_job: str, withheld: bool, staging: bool = False
) -> bool:
    """Whether a family's campaign wants its leader for staging right now (#227).

    `active_job` is the dungeon job of the family's active queue entry ("" when
    none is active), `leader_job` is the job on the leader's roster row, and
    `withheld` is `jev_activity.withheld` for the family. The queue writes the
    job when it starts or re-asserts an entry and a withhold or a Jev
    interlude takes it off again, so a leader carrying the head's job is a
    leader the coordinator is about to stage. Town errands resume the moment
    any of the three says otherwise.

    EXCEPT A BAG WITHHOLD WHILE THE RUN IS ALREADY STAGING (#1104). `staging`
    is the coordinator in one of STAGING_PHASES. The withhold keeps a run from
    opening; it does not stop one, because nothing takes the job off a staging
    leader, so handing his column to the town passes left two owners writing
    it. Measured on the dev realm 2026-10-16: Grug's family's Scarlet
    Monastery runs closed staging_failed four times running, the leader 10857
    yards out with his staging errand "ended and taken back 2 times". The town
    errands come back when the attempt ends.
    """
    job = str(active_job or "").strip().lower()
    on_job = bool(job) and str(leader_job or "").strip().lower() == job
    return on_job and (staging or not withheld)


def stalled(best: float, best_at: float, distance: float, now: float) -> bool:
    """Whether a walk that is `distance` yards out has stopped closing (#227).

    `best` is the nearest the leader has been to this aim and `best_at` when
    that was. A leader inside `ARRIVED_YARDS` has arrived and is not stalled.
    """
    if distance <= ARRIVED_YARDS:
        return False
    return now - best_at >= STALL_SECONDS and distance > best - PROGRESS_YARDS


def _weapon_training_releasable(base_releasable):
    """Extend the normal release predicate to verified numeric trainer aims."""

    def can_release(aim):
        if base_releasable is not None and base_releasable(aim):
            return True
        route = str(aim)
        if route.startswith("trainer:"):
            route = route.removeprefix("trainer:")
        return route.isascii() and route.isdecimal() and int(route) > 0

    return can_release


# How long a stored pause is of use: its longest window and the span after it
# in which a repeat still grows (`Slot._give_up`).
PAUSE_KEEP_SECONDS = 2 * SPENT_CEILING_SECONDS
# A stored wait is written again this often while its pass keeps asking, and
# ends when the pass has not asked for the second of these.
WAIT_RENEW_SECONDS = 1800.0
WAIT_KEEP_SECONDS = 2 * 3600.0


def pause_memo(pause, offset: float) -> list:
    """A pause as the memo store keeps it, `offset` being wall minus monotonic
    time."""
    at, strikes = pause
    return [at + offset, strikes]


def pause_from_memo(value, offset: float) -> tuple:
    at, strikes = value
    return float(at) - offset, int(strikes)


def pause_began(pause) -> float:
    return pause[0]


def wait_memo(since: float, offset: float) -> float:
    return since + offset


def wait_from_memo(value, offset: float) -> float:
    return float(value) - offset


class Book:
    """The parts of one family's ledger that a restart must not start over.

    A pause after a give-up lasts up to SPENT_CEILING_SECONDS and a low rung
    moves up after LOW_RUNG_PROMOTE_SECONDS. A ledger that starts empty with
    every deploy forgets both before they are over.

    `pauses` and `waits` are dicts shared by all families, their subjects led
    by the family's `key`; the bridge gives stored ones. Without them the book
    keeps nothing.
    """

    def __init__(self, key: str = "", pauses=None, waits=None) -> None:
        self.key, self._pauses, self._waits = key, pauses, waits

    def _mine(self, shared) -> dict:
        lead = self.key + "|"
        return {
            subject[len(lead) :]: value
            for subject, value in (shared or {}).items()
            if subject.startswith(lead)
        }

    def pauses(self) -> dict:
        """{(claimant, aim): (when given up, strikes)}."""
        return {tuple(s.split("|", 1)): v for s, v in self._mine(self._pauses).items()}

    def waits(self) -> dict:
        """{claimant: waiting since}."""
        return self._mine(self._waits)

    def keep_pause(self, claimant: str, aim: str, at: float, strikes: int) -> None:
        if self._pauses is not None:
            self._pauses[f"{self.key}|{claimant}|{aim}"] = (at, strikes)

    def keep_wait(self, claimant: str, since: float) -> None:
        if self._waits is not None and claimant in LOW_RUNG_CLAIMANTS:
            self._waits[f"{self.key}|{claimant}"] = since

    def end_wait(self, claimant: str) -> None:
        if self._waits is not None:
            self._waits.pop(f"{self.key}|{claimant}", None)


class Slot:
    """The ledger: who holds the traveller, who is waiting, who was served.

    A plain object with no I/O, held by the bridge for the life of the process.
    `want` decides and records the wait; `settle` records what actually
    happened when the caller acted on the decision. They are separate because
    the write can fail on a race the decision could not see, and a ledger that
    recorded intentions rather than outcomes would be a second source of truth
    that quietly disagrees with the column.
    """

    def __init__(
        self,
        lease: float = LEASE_SECONDS,
        orphan_lease: float = ORPHAN_LEASE_SECONDS,
        want_fresh: float = WANT_FRESH_SECONDS,
        releasable=None,
        long_leases=None,
        firm_leases=None,
        book: Book | None = None,
    ) -> None:
        self.lease = float(lease)
        self.orphan_lease = float(orphan_lease)
        self.want_fresh = float(want_fresh)
        self.releasable = releasable
        # {claimant: seconds} for passes whose walk leaves town (tracker-7b0cca2d).
        # Empty by default, so a caller that names none behaves exactly as it
        # did before this existed.
        self.long_leases = dict(long_leases or {})
        # {claimant: seconds} for a trip an urgent ask may not cut short
        # (#16, REAGENT_TRIP_LEASE_SECONDS). Empty by default for the same
        # reason as `long_leases`.
        self.firm_leases = dict(firm_leases or {})
        self.holder: Holder | None = None
        self._wants: dict = {}
        self._served: dict = {}
        # {claimant: (consecutive fruitless urgent grants, suppressed until)}
        # for tracker-658926c2. Empty for every pass that never claims urgency, and
        # cleared the moment one of them achieves something.
        self._fruitless: dict = {}
        # The pass that owns the traveller for a stated reason (#225), or None.
        self.reservation: Reservation | None = None
        # Why the last `reserve` was refused (#1375), for the caller's log.
        self.refused = ""
        # The (claimant, since) of reservations already reported as lapsed.
        self._lapse_said: set = set()
        # Why the family's campaign owns the traveller (#227), or "" when it
        # does not. Set and cleared by the bridge's queue pass every cycle.
        self.campaign = ""
        # Why the family's campaign waits in town for bag room (#297), or "".
        # Set and cleared by the bridge's queue pass every cycle, like
        # `campaign`. The town passes keep the traveller; the learn trips wait,
        # so the vendor trip the hold asks for can take the column, and so do
        # the walks out of town (AWAY_CLAIMANTS), so the family stays there.
        self.town_first = ""
        # Orphan ground aims already handed back for the campaign (#227).
        self._yielded: set = set()
        # {(claimant, aim): (best distance, when)} for walks with a distance.
        self._progress: dict = {}
        # {(claimant, aim): (best yards, when)} from `closing_yards` (#4185),
        # which says a walk is closing and never arms a give-up.
        self._closing: dict = {}
        # {(claimant, aim): when the module last said that it drives it} for a
        # KEEPS_WHILE_CLOSING walk (DRIVEN_STALL_SECONDS).
        self._driven: dict = {}
        # {(claimant, aim): when given up} for walks that could not land.
        self._spent: dict = {}
        # {(claimant, aim): give-ups in a row}, which grow the refusal.
        self._strikes: dict = {}
        # {character: (aim, when the errand was taken)} for the last raw point errand taken
        # on each character, read by `_gate` (RAW_POINT_CEILING_SECONDS).
        self._ground: dict = {}
        # {(character, aim): when taken} for short town stops, which nobody
        # preempts or hands back for TOWN_STOP_SECONDS (see STOP_CLAIMANTS).
        self._stops: dict = {}
        # Where the give-ups and the low rungs' waits outlive this process.
        self._book = book or Book()
        self.recall()
        # {claimant: when} for the last stop made while a campaign owned the
        # traveller, so a campaign gives each claimant one stop per window.
        self._campaign_stops: dict = {}

    def reserve(self, claimant: str, now: float, why: str) -> bool:
        """Give `claimant` the traveller until it unreserves or the hold ends.

        NOT RENEWED BY ASKING AGAIN, for rule 2's reason: a hold renewed on
        every cycle never ends. A new claimant replaces the old one only when
        the old one's hold has lapsed or the new one is ranked ahead of it
        (RESERVE_ORDER); otherwise this returns False and `refused` says why.
        """
        if not claimant:
            return False
        current = self.reservation
        if current is not None and current.claimant == claimant:
            return True
        if (
            current is not None
            and current.live(now)
            and reserve_rank(claimant) >= reserve_rank(current.claimant)
        ):
            # ONE OWNER (#1375): a pass not ranked ahead of the holder waits
            # behind it rather than taking the hold off it.
            self.refused = (
                "%s may not reserve the traveller for %s: %s owns it "
                "while %s (%ds of %ds), and %s is not ranked ahead of it"
                % (
                    claimant,
                    why,
                    current.claimant,
                    current.why,
                    int(now - current.since),
                    int(RESERVE_SECONDS),
                    claimant,
                )
            )
            return False
        self.reservation = Reservation(claimant=claimant, since=now, why=why)
        return True

    def reserved_by(self, claimant: str, now: float) -> bool:
        """Whether `claimant` holds a live reservation right now."""
        r = self.reservation
        return r is not None and r.claimant == claimant and r.live(now)

    def take_lapse(self, now: float) -> str:
        """The sentence for a reservation that ran out unreleased, once, or "".

        A HELD PASS TIMES OUT INTO A RECORDED REASON (#1375). A reservation
        whose owner never hands it back stops holding anybody at
        RESERVE_SECONDS; this is the line that says so, the first time it is
        asked after the hold ran out, so the end of a hold is a logged event
        rather than a silence in which the waiting passes start winning again.
        """
        r = self.reservation
        if r is None or r.live(now) or (r.claimant, r.since) in self._lapse_said:
            return ""
        self._lapse_said.add((r.claimant, r.since))
        return (
            "%s's hold on the traveller lapsed after %ds without being handed "
            "back (it was held while %s); the column goes back to the queue"
            % (r.claimant, int(now - r.since), r.why)
        )

    def unreserve(self, claimant: str) -> None:
        """End `claimant`'s reservation; another pass's is left alone."""
        if self.reservation is not None and self.reservation.claimant == claimant:
            self.reservation = None

    def yield_to_campaign(self, why: str) -> None:
        """The family's campaign owns the traveller until `campaign_over` (#227)."""
        self.campaign = str(why or "")

    def campaign_over(self) -> None:
        """Town errands may ask for the traveller again (#227)."""
        self.campaign = ""

    def hold_for_town(self, why: str) -> None:
        """The campaign waits in town for bag room until `town_over` (#297)."""
        self.town_first = str(why or "")

    def town_over(self) -> None:
        """The campaign no longer waits in town for bag room (#297)."""
        self.town_first = ""

    @property
    def learn_waits(self) -> str:
        """Why a trainer walk may not take the leader now, or "".

        A STAGING CAMPAIGN (#227) AND A CAMPAIGN HELD IN TOWN FOR BAG ROOM
        (#297). The first owns the leader outright. The second needs the town
        trip that lets it back in, and a trainer walk is the one errand no
        town pass may take back: on wow-dev 2026-09-24 the Horde leader
        carried one through the whole hold, every town pass waited behind it,
        and nothing sold. The learn waits for the campaign either way.
        """
        return self.campaign or self.town_first

    def campaign_release(
        self, *, leader: str, column: str, now: float, ground
    ) -> Holder | None:
        """The aim on the leader the bridge must hand back for the campaign.

        ONLY WHAT A BRIDGE PASS WROTE (#227). The coordinator's own staging,
        corridor and berth aims are `at:` aims too, so the column alone cannot
        say whose an `at:` aim is. Three answers, in order:

          * an aim this ledger records for a named pass is that pass's, and
            the bridge is its owner;
          * an ORPHAN keyword or creature-entry aim is left to its writer
            (#265). It used to be handed back at once, on the premise that
            only a bridge pass writes one. mod-overseer's town trip writes the
            `vendor` and `repair` roles too, and the coordinator holds its run
            for that trip: handing it back every minute on wow-dev 2026-09-23
            restarted the Horde head's trip each time and the run waited on
            every restart. Left alone for ever, it deadlocked instead (#1452),
            so one that has stood unchanged for the orphan lease is handed
            back once for that stand (`_stale_orphan`);
          * an ORPHAN ground aim (one this process does not remember writing,
            which is every aim after a restart) is handed back only after it
            has stood unchanged for `LEASE_SECONDS`, and only once per aim.
            If it was the coordinator's after all, the coordinator re-arms it
            on its next poll and says so at WARN; once per aim string bounds
            that to one re-arm per point per process.

        A `profession trainer` keyword aim is not `releasable` and is not
        answered here: the bridge hands that one back through its own
        compare-and-swap. A module training stop (`trainer:<entry>`) that
        stood unchanged for the orphan lease is answered here (#2087).
        """
        self.holder = _reconcile(self.holder, leader=leader, column=column, now=now)
        holder = self.holder
        if holder is None or not self.releasable:
            return None
        if not holder.claimant and is_training_stop_aim(holder.aim):
            # A CAMPAIGN NEVER WRITES A TRAINING STOP (its own aims are
            # `at:`, `repair` and `trigger:` ones), so a stop that has stood
            # unchanged for the orphan lease is the module's, dead (#2087).
            return self._stale_orphan(holder, now)
        if not self.releasable(holder.aim):
            return None
        if self.stop_live(now) is not None:
            # A SHORT TOWN STOP THE CAMPAIGN ITSELF ALLOWED is not handed back
            # while it walks; the coordinator defers staging for it.
            return None
        if holder.claimant:
            return holder
        if not ground(holder.aim):
            return self._stale_orphan(holder, now)
        stand = (holder.aim, holder.since)
        if stand in self._yielded:
            return None
        # THE FIRST HAND-BACK OF AN AIM STRING WAITS `LEASE_SECONDS`; A LATER
        # STAND OF THE SAME STRING WAITS THE ORPHAN LEASE (#2087). Once per
        # aim string for ever meant a point the module re-armed after the
        # hand-back (an `at:` aim on the dev realm, 03:53Z to past 05:48Z) was
        # never handed back again. A new stand needs a fresh clock that has
        # run the full orphan lease, which is the module's own travel
        # backstop, so a coordinator's staging walk that re-arms is not
        # restarted every few minutes; an aim that changes starts a new clock.
        if holder.aim in self._yielded:
            if now - holder.since < self.orphan_lease:
                return None
        elif now - holder.since < self.lease:
            return None
        self._yielded.add(holder.aim)
        self._yielded.add(stand)
        return holder

    def _stale_orphan(self, holder: Holder, now: float) -> Holder | None:
        """A keyword or training-stop orphan past the orphan lease, once per stand.

        The training stop (`trainer:<entry>`, #2087) rides the same bound as
        the keyword: both are aims the module writes and gives up on without
        clearing the column.

        THE LEFT-TO-ITS-WRITER RULE (#265) HAD NO END, AND BOTH SIDES WAITED
        (#1452). A bridge restart forgets which pass wrote a `vendor` aim, so
        it becomes an orphan, and the rule leaves an orphan keyword to its
        writer. mod-overseer gives up on a walk it cannot finish but leaves
        the column alone, because its book did not claim that aim ("the pass
        that wrote it has not cleared it"). Measured on the dev realm
        2026-11-07: the Horde leader carried `vendor` from 11:50Z to past
        18:00Z, the module failed the walk every 15 minutes (no route to a
        vendor 134 yards off), and every town pass, the guild bank included,
        waited behind the campaign and that dead aim, 360 lines of "not a
        bridge errand this pass may hand back yet" in one day.

        So the rule keeps its reason and gains a bound. A keyword aim that
        stood unchanged for the orphan lease (20 minutes, far past the
        module's own 60-second stuck window and a town-service walk of at
        most 1500 yards) is dead whoever wrote it, and it is handed back once
        for that stand. A writer that re-arms it starts a new stand with a new
        clock, so the hand-back #265 measured every minute is at most once per
        orphan lease here.
        """
        if now - holder.since < self.orphan_lease:
            return None
        stand = (holder.aim, holder.since)
        if stand in self._yielded:
            return None
        self._yielded.add(stand)
        return holder

    def released_for_campaign(self, holder: Holder, released: bool) -> None:
        """Record that `campaign_release`'s answer was acted on."""
        if released and self.holder is not None and self.holder.aim == holder.aim:
            self.holder = None

    def blocker(self, now: float) -> str:
        """Who is holding the column up, in words, or "none" (#1635).

        The holder alone said "none" whenever the wait was a reservation or
        the campaign, because neither is a value in the column. A pass logging
        why it could not be aimed names whichever of them is in its way.
        """
        holder = self.holder
        if holder is not None and not holder.claimant and self.campaign:
            # AN ORPHAN AIM ON A LEADER THE CAMPAIGN OWNS IS THE CAMPAIGN'S
            # (#2087). The coordinator's staging aims are `at:` points and its
            # town trip writes `vendor`; neither is in this ledger, so naming
            # it "unknown" counted a campaign hold as somebody else's.
            return "the campaign (%s) carrying %r" % (self.campaign, holder.aim)
        if holder is not None:
            return "%s carrying %r" % (holder.claimant or "unknown", holder.aim)
        r = self.reservation
        if r is not None and r.live(now):
            return "%s reserving the traveller (%s)" % (
                r.claimant or "an unknown pass",
                r.why or "no reason given",
            )
        if self.campaign:
            return "the campaign (%s)" % self.campaign
        if self.town_first:
            return "the campaign held in town (%s)" % self.town_first
        return "none"

    def stop_live(self, now: float) -> Holder | None:
        """The holder when it is a short town stop still inside its window."""
        holder = self.holder
        if holder is None or holder.claimant not in STOP_CLAIMANTS:
            return None
        since = self._stops.get((holder.character, holder.aim))
        if since is None or now - since >= TOWN_STOP_SECONDS:
            return None
        return holder

    def _stop_wait(self, claimant: str, character: str, aim: str, now: float):
        """A wait while another claimant's town stop walks, else None."""
        live = self.stop_live(now)
        if live is None or live.claimant == claimant:
            return None
        since = self._stops[(live.character, live.aim)]
        return Decision(
            verdict=SLOT_WAIT,
            reason="%s waits: %s is making a short town stop at %r on %s, "
            "%ds of %ds, and a town stop is not preempted"
            % (
                claimant,
                live.claimant,
                live.aim,
                live.character,
                int(now - since),
                int(TOWN_STOP_SECONDS),
            ),
            claimant=claimant,
            aim=aim,
            character=character,
        )

    def _campaign_stop(
        self,
        *,
        claimant: str,
        character: str,
        aim: str,
        leader: str,
        now: float,
        distance: float,
    ) -> Decision:
        """A short town stop while the family's campaign owns the traveller.

        Only into a FREE column, only for the leader, and only once per
        claimant per CAMPAIGN_STOP_EVERY_SECONDS. Anything in the column is
        the campaign's or somebody's errand, and it is never taken.
        """
        holder = self.holder
        why = "the family's campaign owns the traveller %s (%s)" % (
            character,
            self.campaign,
        )
        if holder is not None and holder.claimant == claimant and holder.aim == aim:
            return Decision(
                verdict=SLOT_HOLD,
                reason="%s keeps its short town stop at %r on %s while %s"
                % (claimant, aim, character, why),
                claimant=claimant,
                aim=aim,
                character=character,
                inherit_since=holder.since,
                stop=True,
            )
        refusal = ""
        last = self._campaign_stops.get(claimant)
        if character != leader:
            refusal = "%s is not the leader" % character
        elif holder is not None:
            refusal = "the column holds %r" % holder.aim
        elif last is not None and now - last < CAMPAIGN_STOP_EVERY_SECONDS:
            refusal = "it stopped %ds ago and a campaign allows one stop per %ds" % (
                int(now - last),
                int(CAMPAIGN_STOP_EVERY_SECONDS),
            )
        if refusal:
            return Decision(
                verdict=SLOT_WAIT,
                reason="%s waits: %s, and a short town stop %d yards off cannot "
                "go because %s" % (claimant, why, int(distance), refusal),
                claimant=claimant,
                aim=aim,
                character=character,
            )
        return Decision(
            verdict=SLOT_TAKE,
            reason="%s makes a short town stop %d yards off at %r while %s; the "
            "column was free and the approach waits for the stop"
            % (claimant, int(distance), aim, why),
            claimant=claimant,
            aim=aim,
            character=character,
            stop=True,
        )

    def spent(self, claimant: str, aim: str, now: float) -> bool:
        """Whether `claimant` gave `aim` up as unreachable within SPENT_SECONDS."""
        at = self._spent.get((claimant, aim))
        return at is not None and now - at < self.spent_window(claimant, aim)

    def spent_window(self, claimant: str, aim: str) -> float:
        """How long a give-up of `aim` by `claimant` is refused for."""
        strikes = max(1, self._strikes.get((claimant, aim), 1))
        return min(SPENT_SECONDS * 2 ** (strikes - 1), SPENT_CEILING_SECONDS)

    def resting(self, claimant: str, now: float) -> frozenset:
        """The aims `claimant` gave up and may not ask for yet."""
        return frozenset(
            aim
            for who, aim in self._spent
            if who == claimant and self.spent(who, aim, now)
        )

    def handed_back(self, aim: str) -> None:
        """A pass took its own ground point off the leader.

        RAW_POINT_CEILING_SECONDS is for a point whose writer leaves it
        standing. A point that is gone from the column holds no other walk.
        """
        for character in [c for c, (at, _) in self._ground.items() if at == aim]:
            del self._ground[character]

    def _give_up(self, claimant: str, aim: str, now: float, began: bool = True) -> None:
        """Write the give-up ledger, growing the refusal on a repeat.

        A walk that never `began` says nothing about its aim: it is refused
        for SPENT_SECONDS and grows nothing.
        """
        key = (claimant, aim)
        at = self._spent.get(key)
        window = self.spent_window(claimant, aim)
        if at is None or now - at >= window + SPENT_CEILING_SECONDS:
            self._strikes[key] = 1
        elif now - at >= window and began:
            # Capped: the window is at its ceiling long before this.
            self._strikes[key] = min(self._strikes.get(key, 1) + 1, 16)
        self._pause(key, now, began)

    def _pause(self, key: tuple, now: float, began: bool) -> None:
        """Refuse `key` from now: for its whole window, or for SPENT_SECONDS
        when the walk never began."""
        at = now if began else now - (self.spent_window(*key) - SPENT_SECONDS)
        self._spent[key] = at
        self._book.keep_pause(*key, at, self._strikes.get(key, 1))

    def recall(self) -> None:
        """Take back what the book holds and this process has not seen.

        A recalled wait is not a fresh one: it queues again when its pass asks.
        """
        for key, (at, strikes) in self._book.pauses().items():
            if key not in self._spent:
                self._spent[key], self._strikes[key] = at, strikes
        for claimant, since in self._book.waits().items():
            if claimant not in self._wants:
                self._wants[claimant] = Want(claimant, since, since)

    def _drop_want(self, claimant: str) -> None:
        self._wants.pop(claimant, None)
        self._book.end_wait(claimant)

    def gave_up(
        self, decision: Decision, released: bool, now: float, *, began: bool = True
    ) -> None:
        """Record that a SLOT_GIVE_UP was acted on (#227).

        `_measure` wrote the give-up as one of a walk that began, which it
        cannot know. The strike is taken back here when it did not.
        """
        key = (decision.claimant, decision.aim)
        if not began and key in self._spent:
            self._strikes[key] = max(1, self._strikes.get(key, 1) - 1)
            self._pause(key, now, began)
        self._progress.pop(key, None)
        if released:
            self.handed_back(decision.aim)
        if released and self.holder is not None and self.holder.aim == decision.aim:
            self.holder = None
            self._served[decision.claimant] = now

    def abandon(
        self,
        claimant: str,
        aim: str,
        released: bool,
        now: float,
        *,
        began: bool = True,
    ) -> None:
        """Record a walk given up by a choice rather than by a stall.

        jev_movement's `drop_errand`: the same ledger a stall give-up writes,
        so the gate refuses `claimant` that aim for SPENT_SECONDS exactly as
        it does after `_measure`, and a pass re-asserting on its own cycle
        cannot put the walk straight back.
        """
        self._give_up(claimant, aim, now, began)
        self._progress.pop((claimant, aim), None)
        if released:
            self.handed_back(aim)
        if released and self.holder is not None and self.holder.aim == aim:
            self.holder = None
            self._served[claimant] = now

    def let_go(
        self,
        holder: Holder | None,
        released: bool,
        now: float,
        *,
        began: bool = True,
    ) -> None:
        """Record an aim handed back because its lease ran out.

        THE WRITER OF AN AIM THAT OUTLIVED ITS LEASE DOES NOT WRITE IT AGAIN
        STRAIGHT AWAY. The module lets go of a counter aim it cannot walk (no
        reachable counter from that zone) and leaves the column alone, so the
        aim stood until another pass took the column from it, and the pass
        that wrote it asked for the same aim on its next cycle. The same
        ledger a stall give-up writes now refuses it that aim for
        SPENT_SECONDS. An orphan has no writer to refuse, so it records
        nothing.
        """
        if released and holder is not None:
            self.handed_back(holder.aim)
        if holder is None or not holder.claimant or not holder.aim:
            return
        # An urgent ask zeroes every lease, so a walk taken off the leader
        # young was not one that outlived anything.
        if now - holder.since < self.lease:
            return
        self._give_up(holder.claimant, holder.aim, now, began)
        self._progress.pop((holder.claimant, holder.aim), None)

    def urgency_suppressed_until(self, claimant: str) -> float:
        """When this claimant may preempt on urgency again (0.0 = now).

        Read by the caller for its log line, so "this pass is in backoff" is a
        state somebody can see rather than an absence of one.
        """
        return self._fruitless.get(claimant, (0, 0.0))[1]

    def fruitless(self, claimant: str, now: float) -> float:
        """Record that an urgent grant to `claimant` achieved nothing.

        Returns the moment its urgency comes back. The caller decides what
        "nothing" means - this module cannot see whether a sale was written -
        and the streak doubles for as long as the answer keeps being nothing.
        """
        if not claimant:
            return 0.0
        streak = self._fruitless.get(claimant, (0, 0.0))[0] + 1
        wait = min(
            URGENT_BACKOFF_SECONDS * (2 ** (streak - 1)), URGENT_BACKOFF_CAP_SECONDS
        )
        until = now + wait
        self._fruitless[claimant] = (streak, until)
        return until

    def productive(self, claimant: str) -> None:
        """Record that an urgent grant to `claimant` did something.

        Clears the streak outright rather than decrementing it: the pass has
        demonstrated it can finish, so the next failure starts from one turn
        again and not from wherever the last bad run left off.
        """
        self._fruitless.pop(claimant, None)

    @property
    def wants(self) -> list:
        """Every registered want, in no particular order. Read for tests and
        for the log line that says how many passes are queued."""
        return list(self._wants.values())

    def own_wait_said(self, decision: Decision, now: float) -> Decision:
        """A wait whose reason also says how long its own pass has waited (#1601).

        The other wait lines give only a difference between two passes ("has
        been waiting 7764s longer"), so a starved pass's real wait had to be
        pieced together from log spans. This appends the asker's own recorded
        wait, in seconds, to every wait that carries a registered want.
        """
        if decision.verdict != SLOT_WAIT:
            return decision
        own = self._wants.get(decision.claimant)
        if own is None:
            return decision
        return dataclasses.replace(
            decision,
            reason="%s; %s's own wait is %ds"
            % (decision.reason, decision.claimant, int(now - own.waiting_since)),
        )

    def want(self, *, now: float, **ask) -> Decision:
        """`_want`, with the asker's own wait on the reason of a wait (#1601)."""
        return self.own_wait_said(self._want(now=now, **ask), now)

    def _want(
        self,
        *,
        claimant: str,
        character: str,
        aim: str,
        leader: str,
        column: str,
        retaskable,
        now: float,
        urgent: bool = False,
        priority_after: float | None = None,
        distance: float | None = None,
        trainer_route: bool = False,
        closing_yards: float | None = None,
        walk_held: bool = False,
        walk_driven: bool = False,
    ) -> Decision:
        """Decide, and register the wait if the answer is no.

        `priority_after` lets a caller earn a turn after a continuous wait.
        It bypasses queue order only; holder and orphan leases still apply.

        `distance` is how many yards the leader stands from a ground aim, for
        a pass that can say. It is what lets an owner give up a walk the world
        cannot finish (#227); a pass that passes None is never given up on.

        `closing_yards` is how far the leader stands from the counter a far
        walk heads for (#4185). It only says whether the walk is closing, for
        `_closing_holds`; it never gives the walk up.
        """
        self.holder = _reconcile(self.holder, leader=leader, column=column, now=now)
        # A pass may refine a generic errand into this precise aim. The give-up
        # belongs to the aim, even when another claimant wrote the generic
        # column, so do not let refinement put the abandoned walk straight back.
        if (
            self.holder is not None
            and self.holder.aim != aim
            and self.holder.aim in tuple(retaskable or ())
            and any(
                spent_aim == aim
                and now - at < self.spent_window(spent_claimant, spent_aim)
                for (spent_claimant, spent_aim), at in self._spent.items()
            )
        ):
            self._note_wait(claimant, now)
            return Decision(
                verdict=SLOT_WAIT,
                reason="%s waits: refinement to %r is within the give-up hold, "
                "so the abandoned walk is not asked for again yet" % (claimant, aim),
                claimant=claimant,
                aim=aim,
                character=character,
            )
        stop = is_town_stop(claimant, distance)
        gate = self._gate(
            claimant=claimant,
            character=character,
            aim=aim,
            leader=leader,
            now=now,
            distance=distance,
            stop=stop,
            earned=self._earned(claimant, priority_after, now),
            urgent=urgent,
        )
        if gate is not None:
            return gate
        # AN URGENT PASS THAT KEEPS ACHIEVING NOTHING STOPS BEING URGENT, for
        # as long as its backoff runs (tracker-658926c2). This is deliberately the
        # first thing that happens to `urgent`, so everything below - the
        # zeroed leases, the skipped queue - reads the bounded answer rather
        # than the claimed one. A pass in backoff is not refused; it falls
        # back to the ordinary lease and its ordinary turn.
        if urgent and now < self.urgency_suppressed_until(claimant):
            urgent = False
        # URGENCY DOES NOT CUT IN FRONT OF AN EQUAL (#1375, `urgency_cuts`).
        if urgent and not urgency_cuts(
            claimant, self.holder, self.reserved_by(claimant, now)
        ):
            urgent = False
        # A full bag is a loot-blocking failure, not an ordinary queue wait.
        # An orphaned economy aim can otherwise hold the traveller for the
        # world's 20-minute backstop after this process restarts. Urgent callers
        # may shorten only the lease used by the pure decision; the
        # `releasable` predicate still refuses profession or operator aims.
        lease = 0.0 if urgent else self.lease
        orphan_lease = 0.0 if urgent else self.orphan_lease
        # ZEROED WITH THE OTHER TWO, and that is the whole reason a long lease
        # is safe to grant (tracker-7b0cca2d). A gathering walk is the longest hold
        # on this column, so the one thing that must still cut through it is a
        # full bag blocking loot. Leaving it out here would make the longer
        # lease an exemption rather than a lease.
        #
        # EXCEPT A FIRM ONE (#16). A reagent trip spends most of its lease
        # waiting for the leader to be handed over and then walking, so an
        # urgent ask that zeroed it ended every trip before it began.
        long_leases = leases_for_ask(self.long_leases, self.firm_leases, urgent)
        releasable = self.releasable
        if claimant == "weapon master" and trainer_route:
            # An empty main hand with a learnable weapon is the one gear gap
            # allowed to interrupt routine spell training. Keep this narrow:
            # other claimants must never clear a native trainer route.
            releasable = _weapon_training_releasable(releasable)
        decision = decide(
            claimant=claimant,
            character=character,
            aim=aim,
            leader=leader,
            column=column,
            retaskable=retaskable,
            holder=self.holder,
            wants=self._queue_for(claimant, now),
            last_served=self._served,
            now=now,
            urgent=urgent,
            priority=self._earned(claimant, priority_after, now),
            lease=lease,
            orphan_lease=orphan_lease,
            long_leases=long_leases,
            want_fresh=self.want_fresh,
            releasable=releasable,
            stop=stop,
        )
        if decision.verdict == SLOT_PREEMPT and self._closing_holds(claimant, now):
            decision = Decision(
                verdict=SLOT_WAIT,
                reason="%s waits: %s's %r on %s may be past its lease but is "
                "still closing on its aim, and %s lets that walk finish (#4185)"
                % (
                    claimant,
                    self.holder.claimant,
                    self.holder.aim,
                    character,
                    claimant,
                ),
                claimant=claimant,
                aim=aim,
                character=character,
            )
        if decision.granted and closing_yards is not None:
            self._note_closing(decision, float(closing_yards), now, walk_held)
            self._note_driven(decision, now, walk_driven)
        if decision.verdict == SLOT_WAIT and decision.aim:
            self._note_wait(claimant, now)
        if decision.verdict == SLOT_HOLD and distance is not None:
            return self._measure(decision, float(distance), now)
        return decision

    def _note_closing(
        self, decision: Decision, yards: float, now: float, held: bool = False
    ) -> None:
        """Keep the nearest reading of a granted walk and when it was (#4185).

        `held`: the module has the leader stand still for a member who is
        walking back. He can gain no ground then, so a walk nobody cuts short
        is measured from where he stands when he is let go (#4714)."""
        key = (decision.claimant, decision.aim)
        best = self._closing.get(key)
        waits = held and decision.claimant in KEEPS_WHILE_CLOSING
        if (
            decision.writes
            or best is None
            or waits
            or yards <= best[0] - PROGRESS_YARDS
        ):
            self._closing[key] = (yards, now)
        elif (
            decision.claimant in KEEPS_WHILE_CLOSING
            and yards >= best[0] + SET_BACK_YARDS
        ):
            # The mark moves, its clock does not: going away gains no ground.
            self._closing[key] = (yards, best[1])

    def _note_driven(self, decision: Decision, now: float, driven: bool) -> None:
        """Keep when the module last drove a walk nobody cuts short. An errand
        it drives while this one is only being written is another one."""
        key = (decision.claimant, decision.aim)
        if driven and not decision.writes and key[0] in KEEPS_WHILE_CLOSING:
            self._driven[key] = now
        else:
            self._driven.pop(key, None)

    def _stall_seconds(self, key: tuple, now: float) -> float:
        """How old the nearest reading of the walk `key` may be."""
        said = self._driven.get(key)
        if said is not None and now - said < STALL_SECONDS:
            return DRIVEN_STALL_SECONDS
        return STALL_SECONDS

    def _closing_holds(self, claimant: str, now: float) -> bool:
        """Whether the holder's walk still keeps the column from `claimant`:
        it gained ground inside `_stall_seconds`, and either nobody cuts that
        walk short (KEEPS_WHILE_CLOSING) or it is a bag-room trip that
        `claimant` yields to (#4185)."""
        holder = self.holder
        if holder is None:
            return False
        if holder.claimant not in KEEPS_WHILE_CLOSING and (
            claimant not in YIELDS_TO_BAG_ROOM or holder_rank(holder) != 0
        ):
            return False
        key = (holder.claimant, holder.aim)
        best = self._closing.get(key)
        return best is not None and now - best[1] < self._stall_seconds(key, now)

    def walk_kept(self, aim: str, now: float) -> bool:
        """Whether `aim` is a KEEPS_WHILE_CLOSING walk that bag pressure may
        not hand back: inside its lease, or past it and still closing."""
        holder = self.holder
        if holder is None or holder.aim != aim:
            return False
        if holder.claimant not in KEEPS_WHILE_CLOSING:
            return False
        lease = lease_for(holder, self.lease, self.orphan_lease, self.long_leases)
        return now - holder.since < lease or self._closing_holds("", now)

    def _earned(self, claimant: str, priority_after: float | None, now: float) -> bool:
        """Whether `claimant` has waited its `priority_after` bound (#1452)."""
        if priority_after is None:
            return False
        return now - _own_wait(claimant, self.wants, now) >= priority_after

    def _queue_for(self, claimant: str, now: float) -> list:
        """The wants `claimant` is ranked against (#4106).

        THE OWNER OF THE RESERVATION DOES NOT QUEUE BEHIND A PASS IT HOLDS BACK.
        `_gate` refuses every other pass while the reservation stands, so a pass
        that has waited longer cannot take the column, and an owner that stood
        aside for it left the leader with nobody until the errand gave up. A
        pass past STARVED_SECONDS is let through `_gate`, so it stays in the
        queue and is still served before the owner. An earned priority turn is
        let through too, and needs no place here: `decide` does not queue it.
        """
        if not self.reserved_by(claimant, now):
            return self.wants
        return [
            want
            for want in self.wants
            if want.claimant == claimant or self._starved(want.claimant, now)
        ]

    def _starved(self, claimant: str, now: float) -> bool:
        """Whether `claimant` has waited STARVED_SECONDS for the traveller."""
        return now - _own_wait(claimant, self.wants, now) >= STARVED_SECONDS

    def _gate(
        self,
        *,
        claimant: str,
        character: str,
        aim: str,
        leader: str,
        now: float,
        distance,
        stop: bool,
        earned: bool = False,
        urgent: bool = False,
    ) -> Decision | None:
        """What answers before the queue is asked, or None to ask it.

        An `earned` priority turn (#1635) is not held at a reservation: bags
        and the town errand hand the reservation to each other with no gap,
        so a pass that waited its bound behind it never got in. The holder
        and orphan leases still apply to it in `decide`.

        Nor is a pass past STARVED_SECONDS (#2299). The town errand takes a
        fresh reservation at every step, so its hold never lapses while it
        runs, and `decide` tells the errand the free column is owed to the
        starved pass: held here as well, neither took the column. Past the
        reservation, `decide` serves it or names the one gate still closed.

        In order: the campaign (which lets only a short town stop through),
        a walk this claimant gave up on, a reservation, and another
        claimant's short town stop inside its window.
        """
        if self.campaign and stop:
            # THE ONE ASK A CAMPAIGN LETS THROUGH (see STOP_CLAIMANTS).
            decision = self._campaign_stop(
                claimant=claimant,
                character=character,
                aim=aim,
                leader=leader,
                now=now,
                distance=float(distance),
            )
            if decision.verdict == SLOT_HOLD:
                return self._measure(decision, float(distance), now)
            return decision
        if self.campaign:
            # THE CAMPAIGN FIRST, AHEAD OF EVERY RESERVATION AND LEASE (#227).
            # Not registered as a wait: the order is rebuilt when town errands
            # resume, rather than handing the first free column to whichever
            # pass happened to ask most often during a run.
            return Decision(
                verdict=SLOT_WAIT,
                reason="%s waits: the family's campaign owns the traveller %s "
                "(%s), and town errands resume when it is withheld or done"
                % (claimant, character, self.campaign),
                claimant=claimant,
                aim=aim,
                character=character,
            )
        if self.town_first and claimant in AWAY_CLAIMANTS:
            # Not registered as a wait, like the campaign's: the walk is not
            # queued behind the town trip, it is off until the wait ends.
            return Decision(
                verdict=SLOT_WAIT,
                reason="%s waits: the family's campaign waits in town (%s), "
                "and nobody walks out of town until it goes in"
                % (claimant, self.town_first),
                claimant=claimant,
                aim=aim,
                character=character,
            )
        if self.spent(claimant, aim, now):
            return Decision(
                verdict=SLOT_WAIT,
                reason="%s gave up %r on %s as a walk that cannot land, and "
                "does not ask for it again for %ds"
                % (claimant, aim, character, int(self.spent_window(claimant, aim))),
                claimant=claimant,
                aim=aim,
                character=character,
            )
        age = (
            None
            if stop or urgent_raw_exempt(urgent)
            else self.raw_point_age(character, aim, now)
        )
        if age is not None:
            return Decision(
                verdict=SLOT_WAIT,
                reason="%s waits: %s was sent to a ground point %ds ago and "
                "the pass that wrote it has not cleared it, so %r is not "
                "written until %ds have passed"
                % (
                    claimant,
                    character,
                    int(age),
                    aim,
                    int(RAW_POINT_CEILING_SECONDS),
                ),
                claimant=claimant,
                aim=aim,
                character=character,
            )
        held = (
            None
            if earned or self._starved(claimant, now)
            else reserved_wait(claimant, character, aim, self.reservation, now)
        )
        if held is not None:
            self._note_wait(claimant, now)
            return held
        held = self._stop_wait(claimant, character, aim, now)
        if held is not None:
            self._note_wait(claimant, now)
            return held
        return None

    def raw_point_age(self, character: str, aim: str, now: float):
        """Seconds since the last raw point errand was taken on `character`
        when `aim` is a raw point asked inside RAW_POINT_CEILING_SECONDS of it,
        else None.

        The errand still standing on the column is not a re-issue (`decide`
        answers it as a hold or a refinement), so it passes."""
        if not is_ground_point(aim):
            return None
        prior = self._ground.get(character)
        if prior is None or now - prior[1] >= RAW_POINT_CEILING_SECONDS:
            return None
        holder = self.holder
        if (
            holder is not None
            and holder.character == character
            and holder.aim
            in (
                aim,
                prior[0],
            )
        ):
            return None
        return now - prior[1]

    def _measure(self, decision: Decision, distance: float, now: float) -> Decision:
        """A held walk that has stopped closing becomes a give-up (#227)."""
        key = (decision.claimant, decision.aim)
        best, best_at = self._progress.get(key, (distance, now))
        if stalled(best, best_at, distance, now):
            self._give_up(key[0], key[1], now)
            return Decision(
                verdict=SLOT_GIVE_UP,
                reason="%s gives up %r on %s: %d yards out and no %d yards "
                "gained in %ds, so it is a walk the world cannot finish and "
                "is not asked for again for %ds"
                % (
                    decision.claimant,
                    decision.aim,
                    decision.character,
                    int(distance),
                    int(PROGRESS_YARDS),
                    int(now - best_at),
                    int(self.spent_window(decision.claimant, decision.aim)),
                ),
                claimant=decision.claimant,
                aim=decision.aim,
                character=decision.character,
                release=self.holder,
            )
        if key not in self._progress or distance <= best - PROGRESS_YARDS:
            self._progress[key] = (distance, now)
        return decision

    def want_idle(self, *, now: float, **ask) -> Decision:
        """`_want_idle`, with the asker's own wait on a wait's reason (#1601)."""
        return self.own_wait_said(self._want_idle(now=now, **ask), now)

    def _want_idle(
        self, *, claimant: str, character: str, leader: str, column: str, now: float
    ) -> Decision:
        """Ask for the travel column to become empty, without a successor."""
        self.holder = _reconcile(self.holder, leader=leader, column=column, now=now)
        held = reserved_wait(claimant, character, "", self.reservation, now)
        if held is None:
            held = self._stop_wait(claimant, character, "", now)
        if held is not None:
            self._note_wait(claimant, now)
            return held
        decision = decide_idle(
            claimant=claimant,
            character=character,
            leader=leader,
            column=column,
            holder=self.holder,
            wants=self.wants,
            now=now,
            lease=self.lease,
            orphan_lease=self.orphan_lease,
            long_leases=leases_for_ask(self.long_leases, self.firm_leases, False),
            want_fresh=self.want_fresh,
            releasable=self.releasable,
        )
        if decision.verdict == SLOT_CLEAR and self._closing_holds("", now):
            decision = Decision(
                verdict=SLOT_WAIT,
                reason="%s waits: %s's %r on %s is still closing on its aim"
                % (claimant, self.holder.claimant, self.holder.aim, character),
                claimant=claimant,
                aim=decision.aim,
                character=character,
            )
        if decision.verdict == SLOT_WAIT:
            self._note_wait(claimant, now)
        return decision

    def settle(self, decision: Decision, taken: bool, now: float) -> None:
        """Record what the world did with the decision.

        `taken` is whether the leader now carries this pass's aim. A refused
        write is not a failure to report here - the guard in
        `_write_trade_errand` can legitimately lose a race - it is a wait like
        any other, and it is registered as one so the pass keeps its place in
        the order rather than starting again from the back.
        """
        if not decision.granted:
            return
        if not taken:
            # THE COLUMN IS NOT OURS, SO THE LEDGER MUST NOT SAY IT IS. A
            # ledger that recorded the intention would hand this pass a lease
            # it is not using, and would tell the next pass to wait for an
            # errand nobody is on.
            self.holder = None
            self._note_wait(decision.claimant, now)
            return
        if decision.verdict == SLOT_CLEAR:
            self.holder = None
            self._drop_want(decision.claimant)
            self._served[decision.claimant] = now
            return
        name = decision.claimant
        if decision.writes and is_ground_point(decision.aim):
            self._ground[decision.character] = (decision.aim, now)
        if decision.writes:
            # A new walk is measured from where it starts (#227).
            self._progress.pop((name, decision.aim), None)
        if decision.stop and decision.writes:
            self._stops = {
                key: since
                for key, since in self._stops.items()
                if now - since < TOWN_STOP_SECONDS
            }
            self._stops[(decision.character, decision.aim)] = now
            if self.campaign:
                self._campaign_stops[name] = now
        since = decision.inherit_since if decision.inherit_since is not None else now
        self.holder = Holder(
            claimant=name, character=decision.character, aim=decision.aim, since=since
        )
        self._drop_want(name)
        self._served[name] = now

    def adopt(self, *, claimant: str, character: str, aim: str, now: float) -> None:
        """Record a write this ledger did not arbitrate (tracker-56c3254c).

        NOT A CLAIM, AND DELIBERATELY NOT ONE. `want` decides whose turn it is;
        this says only "that value in the column is mine" about a write that
        has already happened. Three passes write `travel_npc` without asking
        for a turn - `_aim_for_plea`, `_send_trade_errand` and
        `_goal_drive_quest` - because none of them is a town errand queueing
        for the traveller. Making them queue would be a different change with a
        different argument; this one only stops the ledger mistaking their
        writes for a stranger's.

        WHAT IT COSTS TO LEAVE THEM UNRECORDED, measured on wow-dev. `_reconcile`
        rebuilds the holder from the column on every `want()`, and any value it
        does not recognise becomes `Holder(claimant="", since=now)` - an ORPHAN
        on the 1200s lease, with the clock starting again. So an unledgered
        write does not merely go unnoticed: it evicts the pass that legitimately
        held the column and re-arms a twenty-minute lease against nobody. Three
        passes doing that on their ordinary cycle is why the stall had no upper
        bound rather than costing one lease per restart.

        A RELEASE NEEDS NO EQUIVALENT. An unledgered release empties the column,
        and `_reconcile`'s first branch already turns an empty column into
        `None` - the honest answer, and the same one the world's own clearing
        produces. Only writes manufacture orphans, which is why this takes an
        aim and there is no `disown`.

        THE LEASE IS THE ORDINARY ONE. An adopted holder is a real holder with a
        real owner, so it expires like any other and `long_leases` applies if the
        claimant has one. That is the point: the column stops being held by a
        stranger nobody can out-wait.
        """
        if not claimant or not character or not aim:
            return
        self.holder = Holder(claimant=claimant, character=character, aim=aim, since=now)

    def forget(self, claimant: str) -> None:
        """Drop a pass's want without serving it.

        For a pass that has decided it no longer needs the traveller at all.
        `WANT_FRESH_SECONDS` is the slow way to reach the same state and a
        pass that KNOWS is allowed to say so: the flight pass does, when bag
        pressure makes its discovery walk wait (`bag_market.discovery_waits`).
        """
        self._drop_want(claimant)

    def _note_wait(self, claimant: str, now: float) -> None:
        if not claimant:
            return
        existing = self._wants.get(claimant)
        waiting_since = existing.waiting_since if existing else now
        self._wants[claimant] = Want(
            claimant=claimant, waiting_since=waiting_since, last_asked=now
        )
        self._book.keep_wait(claimant, waiting_since)


def report(decision: Decision) -> str:
    """The one sentence every pass logs about the traveller.

    ONE WORDING FOR SEVEN PASSES, on purpose. Before this each pass wrote its
    own version of "could not be aimed", three of them said only "already on
    somebody else's errand", and none of them said for how long or what would
    end it - so a starved pass and a broken one read identically in the log,
    which is what made tracker-8cabd791 take a night of measuring to see at all.
    """
    return "town slot: %s" % decision.reason
