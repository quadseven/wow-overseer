"""The questers' play (#924): every quest in reach, and a quest that stops is broken.

# spark-nemotron-2: re-trigger grug review on new head for #4379
WHY THIS EXISTS. The questers (#922, raidteams.QUESTERS) are there to prove
that every quest works. A guild member follows the levelling route
(levelroute.py, guildlevel.py) and the class chains (classquest.py), so most
quests are never tried, and a quest that cannot be finished blocks a member
until somebody notices. A quester does the other thing: it takes every quest
open to it where it stands, works them, hands them in, and moves on only when
nothing in reach is left. A quest that cannot be finished is written down as
broken with the reason, dropped, and left behind.

IN REACH (`open_to`, `in_reach`). A quest of the catalogue (`catalogue`) is in
reach of a quester when:

  * its zone is the quester's zone (a starting area counts as the zone it lies
    in, `START_AREAS`: Northshire Valley is Elwynn Forest);
  * its race and class masks hold the quester's, its minimum level is met, its
    maximum level (MaxLevel, 0 for none) is not passed, and its own level is
    at most levelroute.ABOVE over the quester's and at most WORTH_BELOW under
    it (a quest whose level follows the player's is never under it), and any
    RequiredSkillID is held at RequiredSkillPoints;
  * the quest before it is rewarded (or held, for a negative PrevQuestID),
    including the world's quest-available conditions, and
    no quest of its exclusive group is rewarded or held. "The quest before it"
    is the world's list, not the row's: its own PrevQuestID or any quest whose
    NextQuestID names it, a quest of a negative exclusive group standing for
    its whole group (#1732);
  * the quest its RewardNextQuest names is not held or rewarded, no quest
    whose RewardNextQuest names it is held, a breadcrumb's target is not held
    or rewarded and a target's breadcrumb is not held;
  * the quester's stored reputation meets the quest's reputation gate;
  * a quest that hands over an item (StartItem) has a free bag slot for it:
    the world refuses the take as "not eligible" otherwise (CanAddQuest), and
    a quester with full bags walked to Westfall Stew and A Rogue's Deal and
    filed them broken (#1732, #1716);
  * the quester has not finished it, does not hold it, and has not found it
    broken.

What the catalogue leaves out is what a five cannot reach: dungeon, raid and
PvP quests (`OUT_OF_REACH_INFO`), quests over the classic level cap, and
quests outside the classic world and the Blood Elf and Draenei starting lands.

WHAT A QUESTER DOES NEXT (`next_move`), one move a pass, in this order:

  1. drop a quest it holds that is broken (`classquest.ABANDON`);
  2. hand in a complete quest, the nearest turn-in NPC first;
  2b. walk an incomplete follow escort it holds to its ender, before any take:
     the escort's giver follows the quester there and the arrival completes
     it, inside the quest's timer (`_escort`, FOLLOW_ESCORTS_SQL, #3955); a
     scripted-event verdict the ledger holds for such a quest is lifted
     (`lifted_scripted_events`); a take-time scripted-event skip is left
     alone and written as no new broken hold (`left_alone_holds`, #4625);
  3. take a quest in reach while the log has a free slot (questlog.LOG_SLOTS),
     the nearest quest giver first; a no-objectives verdict the ledger holds
     for a quest whose rows now name a creature, item, or object is lifted
     (`lifted_no_objectives`, #4626); a giver-not-in-reach verdict whose
     giver spawns in the world today (`lifted_giver_reach`, #4627);
  4. work a quest it holds: open the nearest chest that holds an item it still
     lacks (`chest_spots`, the module's `use-gameobject` row), or walk to the
     nearest objective spawn fewer than
     classquest.OVERLEVEL_MAX levels over it and hunt its creature there with
     the module's `hunt-spawn` row, as a class hunt does (`step_for`);
  4b. walk an exploration quest it holds into its area trigger, to a creature
     spawn standing inside it, where the module credits a roster character
     (`_explore`, TRIGGER_SPOTS_SQL, #4388);
  5. with nothing left in reach, go to the next zone (`next_zone`): the zone
     whose band (levelroute.bands, the catalogue's own levels) is lowest of the
     zones holding a quest in reach for it whose giver it can go to (a quest
     only an item or a gameobject starts takes no one anywhere, and a giver
     of the other side or hostile to its own gives it nothing,
     `hostile_givers`), a zone with a quest near its level before a zone of
     grey leftovers, the most quests first on a tie. A quest more than
     WORTH_BELOW under the quester is in no zone's count (`under_worth`).
     The move is the take of that zone's nearest quest; a zone on the other
     continent is a `cross-to-map` row (classquest.CROSSING_VERB) first. While
     its last crossing to a continent failed and the crossing clock holds it
     (`failed_crossings`), a zone only across it is passed over for the best
     zone it can reach without crossing, when there is one.

The party works together through questshare (the bridge shares among the five
as it does for the family), and every take, hand-in and drop is the module's
own verb (`take quest:`, `turnin quest:`, `abandon quest:`). Nothing is ever
granted: a quest is never completed, skipped or rewarded by a command.

BROKEN (`Broken`, `failures`). A quest is broken when:

  * FAILED: the log holds it as failed (an escort died, a timer ran out), and
    the world rows' fact that an objective creature has spawns only off the
    quest's map is added to the reason when it does (`_failed_reason`). The
    hold is released once the quest is out of the log and its drop is a day
    old, so the quester tries it again (`retry_failed_attempts`);
  * STALLED: its objectives (status and counters) have not moved for
    STALL_SECONDS of play while the quester was working it (`Clock`). Play is
    time online and alive between two looks, at most PLAY_GAP_SECONDS each, so
    a bridge restart or a night offline is not play. A quest is being worked
    while it is the quest the quester's last move was for, or while it is in
    its log, of the zone it stands in, and has no objective spawn the quester
    could hunt (`_working`): nothing works that one, so its clock is the
    world's, not the quester's. A quest whose objective spawns are on its map
    but all over its level is waiting for its levels, and its clock waits too;
    so does one whose walks were refused before they set out (a road through
    ground far above the quester, the other side's ground, a far walk wall):
    the way is refused for now, and the quest is not worked (`walk_refused`);
  * GIVER_MISSING: a creature is named as its giver, none is spawned, and
    no gameobject or item starts it either;
  * ENDER_MISSING: nothing is named to hand it in to, or the creature named is
    not spawned, or the world refused every spawn of it as gone;
  * OBJECT_ENDER_MISSING: only a gameobject is named to hand it in to, and it
    has no spawn in the world, or the world refused every spawn of it as gone
    (#1594). An incomplete quest one of whose enders is an object with no
    static spawn is not judged on its ender at all: a script or an event
    summons that object, so it is worked and only a stall breaks it (#1606);
  * UNSOURCED_ITEM: a required item no creature drops, no chest holds and no
    quest hands over, and the quester does not carry, is sold by vendors only
    (a quester buys only for a quest that another source also feeds, `_buy`).
    The take is not made, and a held quest
    is broken as STALLED_UNSOURCED at once, even when its creature objective
    can be hunted (#3149). An item another quest's reward hands over
    (RewardItem1-4) is not such an item: the take waits until the quester has
    been rewarded one of those quests (#3469);
  * SOURCE_MISSING: the world refused every spawn of its objective as gone.
    A quest whose objective no spawned creature is or drops is not judged on
    that alone (a script may summon it, a chest or a vendor may hold the
    item): it stalls, and its stall says so (STALLED_UNSOURCED);
  * STALLED_INSTANCE_CHEST: every unfinished required item has chest spawns,
    and all of those spawns are on classic instance maps outside questers' routes;
  * NO_OBJECTIVES: two hours of play pass while the quest is incomplete and
    the world rows define no required creature, item, or object objective a
    quester can work;
  * AREA_TRIGGER: an exploration quest with an area trigger and no other
    workable objective is skipped at take time when no creature spawn stands
    inside a sphere trigger of it on its map (a quester walks to such a spawn
    and the module credits it, `_explore`, #4388). A held one breaks after the
    stall clock because the lone-quester planner cannot earn trigger credit;
  * REFUSED_TAKE / REFUSED_TURN_IN: the world refused the take or the hand-in
    FAILS_BEFORE_BROKEN times in a day, with its own words appended;
  * CANNOT_TURN_IN: the world refused the hand-in once and said no retry
    can help (`"retryable":false`, mod-overseer#19), with its own
    words appended. That is "could not", not "did not yet": the quest is
    reported at once and its hand-in is not asked again while the refusal is
    in the rows the pass reads (`turn_in_held`).

A broken quest the quester holds is dropped (the move in 1 above); one it
never held (a giver that is not there) is only recorded, and so is a complete
one: the module refuses to abandon a complete quest ("it is complete; hand it
in"), so it is handed in when it can be and otherwise left in the log (#1085). The bridge writes
each into the quest ledger (questledger.py, #923) with its reason.

A HAND-IN THE WORLD KEEPS REFUSING IS HELD (`turn_in_held`). A complete quest
whose hand-in was refused FAILS_BEFORE_BROKEN times is not handed in again
until TURN_IN_RETRY_MINUTES have passed since the last refusal, the hold
doubling with each refusal past those; then it is tried once more.
A hand-in refused as never retryable (CANNOT_TURN_IN) is held from its
first refusal while that row is in the rows the pass reads.

A QUESTER WITH FULL BAGS SELLS FIRST (`sell_step`, #1813). A quest that hands
over an item waits on a free bag slot (above), and the questers never sold,
so every quester of #1732 and #1716 stood with none and took no such quest.
A quester at SELL_FLOOR free general bag slots or fewer walks to any vendor
that buys (`walk-to-vendor any`) and sells what it has no use for, the guild
members' own sale (guildjobs.vendor_stacks, vendorsale.py): grey, junk,
outgrown gear and gear that is no upgrade over what it wears, and trade goods
no quest of its own asks for (a quester has no guild bank to keep them for).
Kept: every item a quest in its log, or one it may still take, needs, hands
over or uses (`_sale_quest_entries`), quest items, an upgrade, a piece judged while its worn gear is unread, and a stack
reserved in overseer_keep (keep.py; unread reservations sell nothing). The
sale is asked at most once in SELL_COOLDOWN_MINUTES, and before the move.

A TAKE REFUSED FOR BAG ROOM IS A WAIT, NOT A BROKEN QUEST (#1992). The module
refuses a take whose start item will not fit in the bags with its own words
(BAG_ROOM_REFUSAL, retryable, mod-overseer#1393). Bags can read as having room
and still be full to the core (a free slot only in a profession bag), so that
refusal is never counted toward FAILS_BEFORE_BROKEN: the quester sells first,
whatever its bags read (`needs_sale`), and the take of that quest is left for
SELL_COOLDOWN_MINUTES (`bag_room_refused`), then asked again.

A TAKE REFUSED AT A SLOW-RESPAWN GIVER WAITS FOR THE RESPAWN (`take_held`,
#3906, #4260). A walk can reach the spawn coordinates while the take finds
no living giver in reach. The refusal leaves the cause unknown. For a slow
giver, both local takes and travel wait until the newest such refusal is at
least classquest.giver_wait minutes old. These refusals do not count toward
FAILS_BEFORE_BROKEN. Other givers keep the usual refusal count.

A TAKE REFUSED AT A DEAD GIVER IS A WAIT, NOT A BROKEN QUEST (#4627). When
the take's own result says it found no living giver at all (its `giver` field
is 0) and the walk that brought the quester to the giver had arrived inside
the take's reach, the giver's spawn in the world is dead, and the world
brings it back after spawntimesecs. That ask is a dead window for every
giver with a spawn in the world, however soon it comes back or how many
spawns it has: the take waits that respawn (`classquest.giver_dead_wait`),
the ask never counts toward FAILS_BEFORE_BROKEN, and after
DEAD_GIVER_ASKS_PER_DAY of such asks in the rows' day window the quest rests
for the rest of the day with a plain reason (`giver_rests`) instead of being
asked again every pass. A refusal whose result says the giver was alive but
out of reach, a refusal without an arrived walk behind it, and a refusal of
any other kind still count. A giver with no spawn in the world at all is not
a dead window but a fact (`_giver_failure` says so, GIVER_MISSING).

PURE MODULE: rows in, moves and verdicts out. No MySQL; the clock is passed in.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from dataclasses import fields as dataclass_fields

import classhunt
import classic
import bag_pressure
import classquest
import questworld
import restsupply
import retrygate
import guildcorps
import guildjobs
import guildlevel
import guildroute
import levelroute
import lootpolicy
import questledger
import questlog
import towntrip
import vendorsale
import weaponskill

# The step's action word, in the command log's source (guildjobs.source_for).
ACTION = "quester"
WALK_ACTION = ACTION + "-walk"
# The sale of a quester with full bags (`sell_step`, #1813): its own action
# word, under ACTION's source prefix so the pass's recent read holds its rows,
# and not one `attempts` reads as a quest's take, hand-in or walk.
SELL_ACTION = ACTION + "-sell"
SELL_WALK_ACTION = SELL_ACTION + "-walk"
# The destroy of a quester with full bags (`destroy_step`, #1813): quest
# leftovers have no price, so no sale reaches them. Under SELL_ACTION's prefix
# so the pass's recent read holds its rows.
QUEST_CLASS = 12
DESTROY_ACTION = SELL_ACTION + "-destroy"
DESTROY_WHY = (
    "no quest it is on or could still take names it, no vendor price, common quality"
)
# The bank visit of a quester the sale leaves short of room (`bank_step`,
# #3995): under SELL_ACTION's prefix so the pass's recent read holds its
# rows, and on the seat bank's own clock (guildjobs.COOLDOWN_MINUTES for
# SEAT_BANK_ACTION), long enough for the walk and the deposits.
BANK_ACTION = SELL_ACTION + "-bank"
BANK_COOLDOWN_MINUTES = 30
# Free general bag slots at or under which a quester sells: one for the item a
# quest hands over and one for the loot of the next kill.
SELL_FLOOR = 1
# The world's Quests.LowLevelHideDiff (its default, which the dev realm keeps):
# mod-playerbots' IsQuestWorthDoing calls a quest the bot is more than this many
# levels over not worth doing, and its quest-log trim drops it (`under_worth`).
WORTH_BELOW = 4
# A sale is asked again only this long after the last, sold or refused: the
# walk and the rows run inside it, and a vendor out of reach is not asked
# every pass.
SELL_COOLDOWN_MINUTES = 20
# A hunt refused for a full bag gets a longer retry window than a sale. The
# sale step runs first; if it cannot make room, a four-hour window keeps the
# same refusal from recurring every pass while still retrying in bounded time.
# Four hours keeps a day under ten asks (24*60/240 = 6), matching the corps
# collect and shop backoffs (guildcorps.FULL_BAGS_COLLECT_MINUTES).
BAG_HUNT_RETRY_MINUTES = 4 * 60
# A quester's crossing row has its own source action (quest takes, hand-ins
# and hunts are ACTION), so it shares the one crossing clock and the walls of
# the class quest's and the level step's crossings (guildjobs.CROSS_ACTIONS).
#
# ONE CROSSING ROW EVERY PASS (2026-10-18). Written under ACTION, a quester's
# `cross-to-map` row was outside that clock, and the quester pass asks every
# two minutes: of 4,252 crossing rows the dev realm took in a day, 3,717 were
# seven questers', refused 1,286 times as having no transport (two death
# knights in Acherus, map 609, and a Blood Elf on map 530 asking for Kalimdor),
# 491 times as held by another job (the revived sickness hold after a death)
# and 413 times at the realm's crossing cap. The module said each of these
# once; the rest is the same question asked again.
CROSS_ACTION = guildjobs.QUESTER_CROSS_ACTION

# Two hours of play with no objective moving is a broken quest (#924).
STALL_SECONDS = 2 * 60 * 60
# The longest gap between two looks counted as play. Twice the bridge's pass
# at its default, so one slow pass is still play and a restart or an outage of
# the bridge is not.
PLAY_GAP_SECONDS = 10 * 60

# A QUEST WAITED ITS TURN AND WAS DROPPED UNWORKED (#3850). The questers take
# every quest in reach first and then hunt them one at a time, the nearest
# spawn first (`next_move`), and a hunt is asked only when the log has no room
# for a take. A quest whose objectives stand a zone-corner away from the strip
# the quester works therefore waits every hunt out: measured on the live realm
# 2026-10-17 to 2026-10-27, quest 891 was taken at its giver by three questers
# and shared into three more logs, and not one of them ever hunted it — the
# command history holds no hunt aimed at any of its five objective creatures.
# After two hours of play the stall clock judged it (the last move's quest
# runs its clock even while it is only waiting its turn) or the bot's own
# grey-quest trim dropped it, and a share put it straight back: one quester
# dropped and re-acquired it seven times in four days. Realm-wide 350
# characters hold the quest, none has ever been rewarded. So a held incomplete
# quest whose objectives have been still for half the stall horizon gets its
# turn: it is hunted before more takes are queued and before another quest's
# nearer field wins. The hunt moves the objectives, the clock resets on
# progress, and the two-hour drop stays as the safety net for a quest that
# genuinely cannot be hunted.
TURN_WAIT_SECONDS = STALL_SECONDS // 2

# The quest log's hard cap (MAX_QUEST_LOG_SIZE): a full log refuses every take.
LOG_SLOTS = questlog.LOG_SLOTS

# QuestInfoID of the quests a party of five does not reach: PvP (41), raid
# (62), dungeon (81), heroic (85), 10 and 25 player raid (88, 89).
OUT_OF_REACH_INFO = frozenset({41, 62, 81, 85, 88, 89})

# A starting area's quests carry the area as their QuestSortID; the character
# stands in the zone around it (its `zone` column is the zone). Both are read as
# the zone. AreaTable: the nine starting areas of #922 and their zones.
START_AREAS = {
    9: 12,  # Northshire Valley, Elwynn Forest
    132: 1,  # Coldridge Valley, Dun Morogh
    188: 141,  # Shadowglen, Teldrassil
    3526: 3524,  # Ammen Vale, Azuremyst Isle
    363: 14,  # Valley of Trials, Durotar
    154: 85,  # Deathknell, Tirisfal Glades
    220: 215,  # Camp Narache, Mulgore
    3431: 3430,  # Sunstrider Isle, Eversong Woods
}

STATUS_COMPLETE = classquest.STATUS_COMPLETE
STATUS_INCOMPLETE = classquest.STATUS_INCOMPLETE
# A failed quest (an escort that died, a timer that ran out) holds its log slot
# until it is dropped (questlog.FAILED).
STATUS_FAILED = questlog.FAILED


def _quest_complete(quest, status, progress=0) -> bool:
    """True when the quest in the log is complete: the core's complete
    status, or objectives (their sum, as LOG_SQL reads them) that reach what
    the quest requires."""
    try:
        if int(status) == STATUS_COMPLETE:
            return True
        if quest is None:
            return False
        target = classhunt.wanted(quest)
        return 0 < target <= int(progress or 0)
    except (TypeError, ValueError):
        return False


# The reasons a quest is broken, as the ledger records them. The prose of each
# protocol verdict lives in questledger (BrokenKind, #3767); these names are
# the quester pass's own.
FAILED = questledger.format_reason(questledger.BrokenKind.FAILED)
# The world rows' fact added to FAILED for an objective creature with spawns
# only on other maps (`_failed_reason`): entry, then the spawn count.
OFF_HOME_MAP = (
    "its objective creature %d has no spawn on the quest's map (%d on other maps)"
)
STALLED = questledger.STALLED
NO_OBJECTIVES = questledger.format_reason(questledger.BrokenKind.NO_OBJECTIVES)
SCRIPTED_EVENT = questledger.format_reason(questledger.BrokenKind.SCRIPTED_EVENT)
AREA_TRIGGER = questledger.format_reason(questledger.BrokenKind.AREA_TRIGGER)
REP_GATE = questledger.format_reason(questledger.BrokenKind.REP_GATE)
GIVER_MISSING = questledger.format_reason(questledger.BrokenKind.GIVER_MISSING)
# Further Concerns and Report to Gryan Stoutmantle require speaking to an NPC
# for objective credit. Questers can hunt and use quest verbs, but cannot speak
# to satisfy these objectives.
UNSUPPORTED_OBJECTIVE = "it requires speaking to an NPC, which questers cannot do"
CRAFTED_CRAB_CAKES = "requires crafted Crab Cakes (item 2683); questers cannot cook"
SEASONED_WOLF_KABOBS = (
    "requires crafted Seasoned Wolf Kabobs (item 1017); questers cannot cook"
)
FARGODEEP_EXPLORATION = (
    "requires exploring Fargodeep Mine; questers cannot earn exploration credit"
)
SELLING_FISH = "Selling Fish (quest 127) requires fishing; questers cannot fish"
UNDERBELLY_SCALES = "Underbelly Scales (quest 122) requires Black Dragonspawn with no spawns in Redridge Mountains"
DEFIAS_BROTHERHOOD = (
    "The Defias Brotherhood (quest 132) requires Wiley's Note (item 1327), "
    "which no spawned creature drops"
)
GHOST_HAIR_THREAD = (
    "Ghost Hair Thread (quest 149) requires Spectral Comb (item 1453), "
    "which no spawned creature drops"
)
HEART_OF_MOKK = (
    "Stranglethorn Fever (quest 348) requires Heart of Mokk (item 2797), "
    "which only Mokk the Savage drops; he has no spawn and a script summons "
    "him when quest 349 is turned in"
)
GREEN_HILLS_CHAPTERS = (
    "The Green Hills of Stranglethorn (quest 338) requires four chapter items "
    "(items 2756 to 2759), which no creature drops and no vendor sells; each "
    "is the reward of its own quest (quests 339 to 342), so the chapters come "
    "from finishing those four quests first"
)
FLAGON_OF_MEAD = (
    "The Third Fleet (quest 288) requires Flagon of Mead (item 2594), which "
    "only Malgin Barleybrew drops: one vendor spawn on another continent than "
    "the quest's zone, and questers cannot buy the item from a vendor"
)
ENDER_MISSING = questledger.format_reason(questledger.BrokenKind.ENDER_MISSING)
OBJECT_ENDER_MISSING = questledger.format_reason(
    questledger.BrokenKind.OBJECT_ENDER_MISSING
)
NO_TURN_IN_NAMED = questledger.format_reason(questledger.BrokenKind.NO_TURN_IN_NAMED)
# The kind of spawn a gameobject ender's walk names (`walk-to-spawn gameobject:`).
OBJECT_KIND = "gameobject"
SOURCE_MISSING = questledger.format_reason(questledger.BrokenKind.SOURCE_MISSING)
STALLED_UNSOURCED = questledger.format_reason(questledger.BrokenKind.STALLED_UNSOURCED)
STALLED_INSTANCE_CHEST = questledger.format_reason(
    questledger.BrokenKind.STALLED_INSTANCE_CHEST
)
# A held quest whose objective creature is elite or rare at every spawn: a lone
# quester cannot kill it, so the stall says so (_group_only keeps it from being
# taken now, but a quester that took it earlier still holds it).
STALLED_GROUP_ONLY = questledger.format_reason(
    questledger.BrokenKind.STALLED_GROUP_ONLY
)
REFUSED_TAKE = questledger.format_reason(questledger.BrokenKind.REFUSED_TAKE)
REFUSED_TURN_IN = questledger.format_reason(questledger.BrokenKind.REFUSED_TURN_IN)
# The module refused the hand-in and marked it never retryable (#19 in
# quadseven/mod-overseer): the world names nothing that takes the quest in,
# or no such quest. Distinct from REFUSED_TURN_IN so the ledger never reads a
# quest nobody can hand in as one that was merely slow to go through.
CANNOT_TURN_IN = questledger.format_reason(questledger.BrokenKind.CANNOT_TURN_IN)
# The module's non-retryable refusals that are about the quest log's state at
# that moment, not about the quest: a later read of the log settles them, so
# they never make a held quest a could-not.
LOG_STATE_REFUSALS = frozenset(questledger.LOG_STATE_WORDS)
# The module's words for a take refused only because the giver's start item
# will not fit in the bags (mod-overseer#1393, retryable). A wall that moves:
# never counted toward a broken quest, and the quester sells before the take
# is asked again (#1992).
BAG_ROOM_REFUSAL = "no bag room for the item the giver hands over"
# The module's words for a take refused because no living creature of the
# giver's entry stood within the walk's own arrival radius (mod-overseer
# QUEST_NO_GIVER_IN_REACH). A slow giver may still be respawning (#3906).
GIVER_REACH_REFUSAL = "no giver of that quest in reach"
# The module's words for a hand-in CanRewardQuest refuses (mod-overseer
# QUEST_CORE_WILL_NOT_REWARD, retryable). Among its causes is a reward the bags
# cannot hold: a quest with a reward choice is refused for a quester whose
# bags are full (#2788, #2790). questledger owns them as the reward-refusal
# verdicts.
REWARD_REFUSAL = questledger.REWARD_REFUSAL

# The world's own words for a spawn that is not there (classquest.SPAWN_REFUSALS).
GONE = "no such spawn in the world"
# The world's own words when an abandon is refused for a quest that is
# complete: hand it in instead of dropping it (#1085).
COMPLETE_HAND_IN = "it is complete; hand it in"
# A take or a hand-in the world refused this many times in a day is broken.
FAILS_BEFORE_BROKEN = 3
# A take refused at a dead giver is asked again after the spawn's respawn
# (classquest.giver_dead_wait, #4627) and its asks never break the quest; this
# many such asks in the rows' day window rest the quest for the rest of the
# day all the same. Chosen from the ticket's rows: the fullest honest day on
# the dev realm was 4 asks (one quester's giver kept dying under it), so 6
# leaves every observed window open while a spawn that never comes back stops
# costing an ask a pass after about an hour of them.
DEAD_GIVER_ASKS_PER_DAY = 6
# A dead-giver ask is one the quester made from inside the take's reach, so
# the walk that brought it there must have arrived this many minutes before
# the ask: the pass walks, then asks (a cycle is 900 s, so the pair is minutes
# apart). A walk older than the window is not the walk the ask followed.
GIVER_ASK_WALK_MINUTES = 30
# A HUNT THAT NEVER KILLS IS LEFT (#2188). The spawn a quester hunts is the
# nearest one it has not left, so a creature that cannot be killed (144 pulls
# and no kill; no living one within reach) stayed the nearest and the same
# `hunt-spawn` row was written again and again: 34 rows in 16 hours for one
# quester on the dev realm. FRUITLESS_HUNTS such rows inside FRUITLESS_MINUTES
# leave that creature entry for that long, after which it is tried once more;
# a quest with no other creature to hunt then runs its stall clock, so a quest
# nobody can work is given up as a stalled one is.
FRUITLESS_HUNT = "fruitless"
KILLING_HUNT = "killing"
NO_CREATURE_IN_REACH = "no living creature of the entry within reach"
FRUITLESS_HUNTS = 3
FRUITLESS_MINUTES = 120
# A chest use the module read back as `unchanged` (the cast went off and
# nothing reached the quest log) was written again every pass: eight rows in
# forty-five minutes for one quester at one chest, each a walk back to it.
# CHEST_UNCHANGED_USES such rows inside CHEST_UNCHANGED_MINUTES, with no use
# that took since, leave that chest for that long, after which it is tried
# once more. A quest with no other way to its item then runs its stall clock,
# as a quest nobody can work does.
CHEST_UNCHANGED_USES = 3
CHEST_UNCHANGED_MINUTES = 90
_USE_ROW = re.compile(r"^use-gameobject (\d+)\s*$")
# A hand-in the world refused FAILS_BEFORE_BROKEN times is held this long after
# its last refusal before it is tried once more, the hold doubling with each
# refusal past those (`turn_in_held`).
TURN_IN_RETRY_MINUTES = 6 * 60
# The quest ledger's reason column.
REASON_WIDTH = 255
# A QUESTER BUYS A HELD QUEST'S ITEM (#2002). Look To The Stars asks for one Bronze
# Tube, which its best droppers give in under 2 percent of kills and a vendor near
# its giver sells for 8 silver. The move is the two rows the guild members buy
# with: the walk to a vendor that sells the item, then the buy.
BUY = "buy"
# What one buy may cost: at most this, and at most this share of the purse.
BUY_MAX_COPPER = 10000
BUY_PURSE_SHARE = 10
# An item every dropper gives in fewer kills than this in a hundred is bought even
# with a dropper nearer than the shop.
RARE_DROP_PERCENT = 5.0
# The wait after a buy or its walk, whatever its end: the log's counter is saved
# some minutes after the item lands.
BUY_RETRY_MINUTES = 60
# The module's refusals with a wait of their own. npc_vendor's restock is at most
# 10800 seconds; a refusal nothing mends holds for the day the rows are read.
BUY_WAITS = {
    "vendor is out of stock": 180,
    "price exceeds the cap the row set": 24 * 60,
    "item is for the other faction": 24 * 60,
    "item is not bought with gold": 24 * 60,
}
# Quest errands find a live NPC within 20 yards, while spawn walks end at the
# stored spawn position. Stop near the creature spawn so movement leaves as
# much of that search radius as possible. Keep object approaches wider to avoid
# ending inside a large object's collision area.
QUESTER_NPC_NEAR = 1
QUESTER_OBJECT_NEAR = 12
QUESTER_HUNT_NEAR = 12
# THE ESCORT WALK (#3955). The move kind of a follow escort's walk to its ender
# (`_escort`): a walk alone, no quest row. The follower checks each second for
# a creature of its end entry within the core's interaction distance (5.5
# yards) and follows a yard behind, so a quester within ESCORT_NEAR yards of
# the ender has walked it there and writes nothing more.
ESCORT = "escort"
ESCORT_NEAR = 4.0

# THE EXPLORATION WALK (#4388). The move kind of a walk into an exploration
# quest's area trigger (`_explore`): a walk alone, no quest row. The module
# credits a roster character that stands inside the trigger (wow-overseer#3205),
# and it has no verb that walks to a coordinate, so the walk goes to a creature
# spawn standing inside the trigger. The walk ends EXPLORE_NEAR yards from the
# spawn, and a quester that near it has arrived and writes nothing more.
EXPLORE = "explore"
EXPLORE_NEAR = 3
# The spawns of a trigger stand at least this far inside its radius, so a walk
# that ends EXPLORE_NEAR yards short of one is still inside the trigger.
EXPLORE_MARGIN = 2 * EXPLORE_NEAR
# The spawns nearest a trigger's centre that a quest keeps (`trigger_spots`).
TRIGGER_SPOTS_KEPT = 5

_FAILED = ("error", "failed", "refused", "expired")
UNCHANGED = "unchanged"
_WENT = ("applied", "delivered")
_CHAIN_ROW = re.compile(r"^(take|turnin|abandon) quest:(\d+)")

_ITEM_OBJECTIVES = "".join(
    "q.RequiredItemId%d AS item%d, s.itemcount%d, " % (i, i, i) for i in range(1, 7)
)

# Canonical acore_world text lives in questworld (#3768). These names are that text.
FOLLOW_ESCORTS_SQL = questworld.FOLLOW_ESCORTS_SQL
QUESTS_SQL, TRIGGER_SPOTS_SQL = questworld.bind_quester_range(
    classic.MAX_LEVEL, OUT_OF_REACH_INFO, EXPLORE_MARGIN
)
LINKS_SQL = questworld.LINKS_SQL

# Each quester's standing with each faction it has met, for a quest's
# reputation gate (#1732).
REPUTATION_SQL = (
    "SELECT guid, faction, standing FROM character_reputation WHERE guid IN ({guids})"
)

# The skill gates the world enforces when accepting a quest.
SKILLS_SQL = "SELECT guid, skill, value FROM character_skills WHERE guid IN ({guids})"

STARTERS_SQL = questworld.QUESTER_STARTERS_SQL
ENDERS_SQL = questworld.ENDERS_SQL
SUMMONED_NPCS_SQL = questworld.SUMMONED_NPCS_SQL

# THE SHOPS THAT SELL A REQUIRED ITEM (#2002): gold lines of vendors that always
# stand on a classic continent, one row per (item, spawn). A limited line counts:
# the module answers "vendor is out of stock" and the buy waits (BUY_WAITS).
SHOP_SQL = (
    "SELECT nv.item AS item, cr.guid AS guid, cr.id AS entry, ct.name AS name, "
    "cr.map AS map_id, cr.position_x AS x, cr.position_y AS y, cr.position_z AS z, "
    "it.BuyPrice AS price, it.BuyCount AS buy_count, "
    "COALESCE(ft.FactionGroup, 0) AS faction_group, "
    "COALESCE(ft.EnemyGroup, 0) AS enemy_group "
    "FROM acore_world.npc_vendor nv "
    "JOIN acore_world.creature cr ON cr.id = nv.entry "
    "JOIN acore_world.creature_template ct ON ct.entry = cr.id "
    "JOIN acore_world.item_template it ON it.entry = nv.item "
    "LEFT JOIN acore_world.factiontemplate_dbc ft ON ft.ID = ct.faction "
    "WHERE nv.item IN ({items}) AND nv.ExtendedCost = 0 AND it.BuyPrice > 0 "
    "AND cr.map IN (0, 1) AND (ct.npcflag & "
    + str(towntrip.NPC_FLAG_VENDOR)
    + ") <> 0 AND "
    + towntrip.REAL_SPAWN_SQL
)
# The questers: where each stands (the snapshot, fresh within two minutes),
# its quest log with each quest's counters summed, and what it was rewarded.
MEMBERS_SQL = (
    "SELECT c.guid, c.name, c.class AS class_id, c.race, c.level, c.online, c.money, "
    # The snapshot's map while it is fresh, as its position is: characters.map is
    # saved late, so a quester back from a dungeon still read as inside it and was
    # sent to a creature in there (#2002).
    "COALESCE(s.map_id, c.map) AS map_id, "
    "c.zone AS saved_zone, c.taximask, s.pos_x, s.pos_y, "
    "s.zone_id, s.health, s.in_combat, "
    "hb.mapId AS home_map, hb.zoneId AS home_zone, hb.posX AS home_x, hb.posY AS home_y, "
    "EXISTS (SELECT 1 FROM corpse k WHERE k.guid = c.guid) AS has_corpse "
    "FROM characters c "
    "LEFT JOIN overseer_snapshot s ON s.name = c.name "
    "AND s.updated_at > NOW() - INTERVAL 120 SECOND "
    "LEFT JOIN character_homebind hb ON hb.guid = c.guid "
    "WHERE c.name IN ({names})"
)
LOG_SQL = (
    "SELECT s.guid, s.quest, s.status, "
    "(mobcount1 + mobcount2 + mobcount3 + mobcount4 + itemcount1 + itemcount2 + "
    "itemcount3 + itemcount4 + itemcount5 + itemcount6) AS progress, "
    "q.RequiredNpcOrGo1 AS npc1, q.RequiredNpcOrGo2 AS npc2, "
    "q.RequiredNpcOrGo3 AS npc3, q.RequiredNpcOrGo4 AS npc4, "
    + _ITEM_OBJECTIVES
    + "s.mobcount1, s.mobcount2, s.mobcount3, s.mobcount4 "
    "FROM character_queststatus s JOIN acore_world.quest_template q ON q.ID = s.quest "
    "WHERE s.guid IN ({guids}) AND s.status IN (1, 3, 5)"
)
REWARDED_SQL = (
    "SELECT guid, quest FROM character_queststatus_rewarded WHERE guid IN ({guids})"
)
OWNED_UNIQUE_REWARDS_SQL = (
    "SELECT s.guid, s.quest, ii.itemEntry AS item, it.maxcount "
    "FROM character_queststatus s "
    "JOIN acore_world.quest_template q ON q.ID = s.quest "
    "JOIN character_inventory ci ON ci.guid = s.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE s.guid IN ({guids}) AND s.status = 1 AND it.maxcount > 0 "
    "AND ii.itemEntry IN (q.RewardItem1, q.RewardItem2, q.RewardItem3, q.RewardItem4) "
    "GROUP BY s.guid, s.quest, ii.itemEntry, it.maxcount "
    "HAVING SUM(ii.count) >= it.maxcount"
)
# The quest ledger (questledger.py, #923): what is recorded of each quester's
# quests, and a broken quest written into it. A quest already in the ledger
# keeps the time it was first taken.
LEDGER_SQL = (
    "SELECT l.quest, c.name, l.state, l.reason FROM overseer_quest_ledger l "
    "JOIN characters c ON c.guid = l.guid WHERE c.name IN ({names})"
)
# A LEDGER STALL IS NOT A FACT ABOUT THE QUEST (#1867). "Its objectives did not
# move for 2 hours of play" says how one quester's play went, judged by the
# stall clock; the bridge's broken memo holds the stalls that clock judged and
# drops those the clock before #1809 judged (QUESTER_STALL_CLOCK_KEY, #1957).
# The ledger row stays broken after that, so reading every broken ledger row
# as broken put the old stalls straight back: on the dev realm Blackrock Bounty
# (quest 128) was shared to the Cave questers 69 times between 2026-10-20 and
# 2026-11-07 and dropped 104 times, each drop within minutes of its share or
# of the quest coming back, and no quester ever wrote one walk or hunt row for
# its Blackrock Champions (creature 435, 24 spawns in Redridge). A broken
# ledger row whose reason is a stall reads LEDGER_STALLED: still broken for the
# ledger's own writes, but the quest is held broken only while the memo holds
# that stall.
LEDGER_BROKEN = "broken"
LEDGER_STALLED = "stalled"


def ledger_state(state, reason) -> str:
    """The quester pass's reading of one ledger row: LEDGER_STALLED for a
    broken row whose reason is retryable, else the row's own state."""
    state = str(state or "")
    # A stall and a refused take are each one quester's hour, not a fact about
    # the quest: a full bag or a level too low refuses a take that a later pass
    # may win, so neither holds the quest broken for good
    # (quest 298, refused "not eligible" while its start item had no
    # bag room, stayed broken for weeks). A quest the log held as failed is a
    # failed attempt too: dropping and retaking it can finish it.
    if state == LEDGER_BROKEN and questledger.is_retryable_in_pass(reason):
        return LEDGER_STALLED
    return state


def ledger_says_broken(state) -> bool:
    """True when the ledger row already records the quest as broken."""
    return state in (LEDGER_BROKEN, LEDGER_STALLED)


def known_broken(name, held, ledger) -> frozenset:
    """The quests the quester holds broken: every quest of its memo (`held`)
    and each quest the ledger records broken for a fact about the world, never
    one the ledger records broken only for a stall the memo no longer holds."""
    return frozenset(int(q) for q in held) | frozenset(
        q
        for (who, q), state in ledger.items()
        if who == name and state == LEDGER_BROKEN
    )


def lifted_scripted_events(cat: Catalogue, name, reasons) -> frozenset:
    """The quests the ledger holds broken for this quester as a scripted event
    no lone quester drives (questledger.BrokenKind.SCRIPTED_EVENT) that the
    catalogue's world rows no longer call one: a follow escort (#3955). The
    verdict was a reading of the world rows, so the quest is taken again;
    `reasons` is the ledger reason map keyed by (name, quest)."""
    return frozenset(
        int(q)
        for (who, q), reason in (reasons or {}).items()
        if who == name
        and int(q) in cat.facts
        and not cat.facts[int(q)].scripted_event
        and questledger.classify_reason(reason) == questledger.BrokenKind.SCRIPTED_EVENT
    )


def left_alone_holds(broken) -> frozenset:
    """The quest ids in a plan's broken entries that are a take-time skip for
    a scripted event the quester leaves alone, never a held quest: the bridge
    records no durable broken hold for them (#4625). A failed or two-hour
    stalled copy (`held=True`) and every other verdict are not included."""
    return frozenset(
        b.quest
        for b in (broken or ())
        if not b.held and str(b.reason) == SCRIPTED_EVENT
    )


# The unsourced verdicts a ledger row holds a quest broken for: today's kinds
# (questledger.BrokenKind, #3767).
UNSOURCED_HOLD_KINDS = frozenset(
    {
        questledger.BrokenKind.STALLED_UNSOURCED,
        questledger.BrokenKind.STALLED_UNSOURCED_ITEM,
        questledger.BrokenKind.UNSOURCED_ITEM,
    }
)
# The verdict's older sentence, which named no spawned creature where today's
# names no huntable source; the ledger still holds rows of that wording.
UNSOURCED_STALL_OLD = (
    questledger.STALLED + ", and no spawned creature is or drops what it asks for"
)


def _unsourced_hold(reason) -> bool:
    """True for a ledger reason that holds a quest broken because the world
    rows supplied nothing it asks for: an unsourced verdict, or the verdict's
    older sentence (#4624)."""
    return (
        questledger.classify_reason(reason) in UNSOURCED_HOLD_KINDS
        or str(reason) == UNSOURCED_STALL_OLD
    )


def lifted_unsourced(cat: Catalogue, name, reasons) -> frozenset:
    """The quests the ledger holds broken for this quester because no source
    in the world rows supplied what they ask for that the catalogue's world
    rows now supply: a chest that stands, a creature that spawns, the take's
    own hand (#4624), or another quest's reward (#3469). The verdict was a
    reading of the world rows, so the quest is taken again; `reasons` is the
    ledger reason map keyed by (name, quest)."""
    return frozenset(
        int(q)
        for (who, q), reason in (reasons or {}).items()
        if who == name
        and int(q) in cat.facts
        and _unsourced_hold(reason)
        and _sourced_now(cat.quest(int(q)))
    )


def _reward_covers(quest) -> bool:
    """True when every item with no drop, chest or hand-over is one another
    quest's reward hands over (Quest.rewarded_by), and every kill has a field
    spawn or is summoned by a use (a use covers only the creature entries it
    summons). The unsourced verdict then names a world the rows do not."""
    rewarded = {item for item, _src in quest.rewarded_by}
    gaps = classquest.unsourced_items(quest)
    if not gaps or any(item not in rewarded for item, _count in gaps):
        return False
    spawned = {s.entry for s in quest.fields}
    spawned.update(e for u in quest.uses for e in u.summons)
    return all(entry in spawned for entry, _count in quest.kills)


def _sourced_now(quest) -> bool:
    """True when nothing the quest requires lacks a source a quester can work:
    the book finds nothing unmet (classquest.unmet), except an item another
    quest's reward hands over (`_reward_covers`), and the take's own gate
    (`open_to`) no longer refuses it for want of a creature or item-producing use."""
    unmet = classquest.unmet(quest) and not _reward_covers(quest)
    return not unmet and not (
        (quest.kills or quest.items) and not quest.fields and not _spawned_use(quest)
    )


# The no-objectives verdict's older sentence. Today's wording is NO_OBJECTIVES.
# The ledger still holds rows of the older one (#4626).
NO_OBJECTIVES_OLD = "the world defines no required objectives to complete"


def _no_objectives_hold(reason) -> bool:
    """True for a ledger reason that holds a quest broken because the world
    rows named no required creature, item, or object: today's verdict, or the
    verdict's older sentence (#4626)."""
    return (
        questledger.classify_reason(reason) == questledger.BrokenKind.NO_OBJECTIVES
        or str(reason) == NO_OBJECTIVES_OLD
    )


def _objective_now(quest) -> bool:
    """True when the catalogue's quest names a required creature, item, or
    object a quester can work."""
    return bool(quest and (quest.kills or quest.items or quest.objects))


def lifted_no_objectives(cat: Catalogue, name, reasons) -> frozenset:
    """The quests the ledger holds broken for this quester as having no
    required objective (questledger.BrokenKind.NO_OBJECTIVES, or that
    verdict's older sentence) whose catalogue rows now name a creature, item,
    or object (#4626). The verdict was a reading of the world rows, so the
    quest is taken again. A scripted event that still names none of those
    stays held. `reasons` is the ledger reason map keyed by (name, quest)."""
    return frozenset(
        int(q)
        for (who, q), reason in (reasons or {}).items()
        if who == name
        and int(q) in cat.facts
        and not cat.facts[int(q)].scripted_event
        and _no_objectives_hold(reason)
        and _objective_now(cat.quest(int(q)))
    )


def lifted_giver_reach(cat: Catalogue, name, reasons) -> frozenset:
    """The quests the ledger holds broken for this quester because no giver
    was in reach (`questledger.BrokenKind.REFUSED_TAKE_NO_GIVER`) whose giver
    has a spawn in the world today (#4627). Since #4731 a dead giver waits its
    respawn instead of breaking the quest, so those stored rows are dead
    windows and the quest is taken again. Quests whose giver has no spawn in
    the world (`GIVER_MISSING` or empty `quest.starters`) and every other
    refused-take or turn-in verdict stay held. `reasons` is the ledger reason
    map keyed by (name, quest)."""
    return frozenset(
        int(q)
        for (who, q), reason in (reasons or {}).items()
        if who == name
        and int(q) in cat.facts
        and questledger.classify_reason(reason)
        == questledger.BrokenKind.REFUSED_TAKE_NO_GIVER
        and bool(cat.quest(int(q)) and cat.quest(int(q)).starters)
    )


BROKEN_SQL = (
    "INSERT INTO overseer_quest_ledger "
    "(quest, guid, character_name, state, first_taken, finished, reason) "
    "SELECT %s, c.guid, c.name, 'broken', IF(%s, NOW(), NULL), NOW(), %s "
    "FROM characters c WHERE c.name = %s "
    "ON DUPLICATE KEY UPDATE state = 'broken', finished = NOW(), reason = VALUES(reason)"
)


def members_from_rows(
    rows, log_rows, rewarded_rows, reputation_rows=None, skill_rows=None
) -> list:
    """Member rows from MEMBERS_SQL's, LOG_SQL's and REWARDED_SQL's rows. The
    position and zone come from a fresh snapshot only, so a walk is never judged
    from an old one; with none the quester is offline or unplaced.

    `reputation_rows` are REPUTATION_SQL's; None (not read) leaves each
    member's reputation unknown, and a reputation gate is then not judged.
    `skill_rows` are SKILLS_SQL's; None (not read) leaves each member's skills
    unknown, and a required-skill gate is then not judged."""
    log_by, progress_by, objectives_by, item_objectives_by, done_by = _logs_by_guid(
        log_rows, rewarded_rows
    )
    rep_by = None
    if reputation_rows is not None:
        rep_by = {}
        for r in reputation_rows:
            rep_by.setdefault(_int(r.get("guid")), {})[_int(r.get("faction"))] = _int(
                r.get("standing")
            )
    skills_by = None
    if skill_rows is not None:
        skills_by = {}
        for r in skill_rows:
            skills_by.setdefault(_int(r.get("guid")), {})[_int(r.get("skill"))] = _int(
                r.get("value")
            )
    out = []
    for r in rows or ():
        guid = _int(r.get("guid"))
        member = _member_from_row(
            r,
            log_by.get(guid, {}),
            frozenset(done_by.get(guid, ())),
            progress_by.get(guid, {}),
            objectives_by.get(guid, {}),
            item_objectives_by.get(guid, {}),
        )
        if rep_by is not None:
            member = replace(member, reputation=rep_by.get(guid, {}))
        if skills_by is not None:
            member = replace(member, skills=skills_by.get(guid, {}))
        out.append(member)
    return out


def _logs_by_guid(log_rows, rewarded_rows) -> tuple:
    """Status, total, creature/object and item progress, and rewards by guid."""
    log_by, progress_by, objectives_by, item_objectives_by, done_by = {}, {}, {}, {}, {}
    for r in log_rows or ():
        guid, qid = _int(r.get("guid")), _int(r.get("quest"))
        log_by.setdefault(guid, {})[qid] = _int(r.get("status"))
        progress_by.setdefault(guid, {})[qid] = _int(r.get("progress"))
        objectives = {
            abs(_int(r.get("npc%d" % i))): _int(r.get("mobcount%d" % i))
            for i in range(1, 5)
            if _int(r.get("npc%d" % i)) != 0
        }
        objectives_by.setdefault(guid, {})[qid] = objectives
        item_objectives = {
            _int(r.get("item%d" % i)): _int(r.get("itemcount%d" % i))
            for i in range(1, 7)
            if _int(r.get("item%d" % i)) > 0
        }
        item_objectives_by.setdefault(guid, {})[qid] = item_objectives
    for r in rewarded_rows or ():
        done_by.setdefault(_int(r.get("guid")), set()).add(_int(r.get("quest")))
    return log_by, progress_by, objectives_by, item_objectives_by, done_by


def _alive(row) -> bool:
    """Alive with no health read, above 1, or at 1 with no corpse (a ghost has one)."""
    health = row.get("health")
    if health is None:
        return True
    return _int(health) > 1 or (_int(health) == 1 and not row.get("has_corpse"))


def _member_from_row(
    r,
    quest_log,
    quests_done,
    quest_progress,
    quest_objectives,
    quest_item_objectives,
):
    fresh = r.get("pos_x") is not None and r.get("pos_y") is not None
    map_id = r.get("map_id")
    return Member(
        name=str(r.get("name") or ""),
        level=_int(r.get("level")),
        race=_int(r.get("race")),
        class_id=_int(r.get("class_id")),
        map_id=_int(map_id) if map_id is not None else None,
        x=float(r["pos_x"]) if fresh else None,
        y=float(r["pos_y"]) if fresh else None,
        zone_id=_int(r.get("zone_id") if fresh else r.get("saved_zone")),
        online=bool(_int(r.get("online"))) and fresh,
        alive=_alive(r),
        in_combat=bool(_int(r.get("in_combat"))),
        home_map=_int(r.get("home_map")),
        home_zone=_int(r.get("home_zone")),
        home_x=float(r["home_x"]) if r.get("home_x") is not None else None,
        home_y=float(r["home_y"]) if r.get("home_y") is not None else None,
        taxi_mask=r.get("taximask"),
        money=_int(r["money"]) if r.get("money") is not None else None,
        quest_log=quest_log,
        quests_done=quests_done,
        quest_progress=quest_progress,
        quest_objectives=quest_objectives,
        quest_item_objectives=quest_item_objectives,
    )


def zone_of(zone_id) -> int:
    """The zone a quest's sort or a character's zone column stands for."""
    z = int(zone_id or 0)
    return START_AREAS.get(z, z)


def side_of(race) -> str:
    return (
        levelroute.HORDE if int(race) in levelroute.HORDE_RACES else levelroute.ALLIANCE
    )


@dataclass(frozen=True)
class Facts:
    """What the catalogue knows of a quest beyond classquest.Quest."""

    zone: int
    level: int
    # The map of the creature or object that gives the quest (its start row),
    # -1 when no start row names one.
    home_map: int = -1
    classes: int = 0
    # quest_template_addon.MaxLevel: a quester over it is refused the take
    # (SatisfyQuestLevel). 0: no cap.
    max_level: int = 0
    # quest_template_addon.PrevQuestID as stored: positive, rewarded first;
    # negative, held first.
    prev: int = 0
    # A creature is named as its giver (spawned or not).
    giver_named: bool = False
    # What is named to hand it in to: creatures, gameobjects.
    ender_npcs: bool = False
    ender_objects: bool = False
    # The spawns of the gameobjects named to take it (ObjectSpawn), #1594.
    object_enders: tuple = ()
    # A gameobject named to take it has no static spawn: a script or an event
    # summons it, so its absence says nothing of the quest (#1606).
    object_unspawned: bool = False
    # The gameobjects whose use summons a creature named to take it or give it
    # (SummonerSpawn, #3611): an NPC with no spawn of its own.
    summoned_enders: tuple = ()
    summoned_starters: tuple = ()
    # The ways the quests before it can be met (SatisfyQuestPreviousQuest):
    # each a tuple of signed quest ids that must all hold, a positive id
    # rewarded, a negative one held. Its own PrevQuestID and every quest whose
    # NextQuestID names it; a quest before it of a negative exclusive group
    # stands for its whole group. Empty: nothing before it (#1732).
    before: tuple = ()
    # The item the world hands over on the take (StartItem): the take needs a
    # free bag slot for it (CanAddQuest).
    provided_item: int = 0
    # RewardNextQuest, and the quests whose RewardNextQuest names this one
    # (SatisfyQuestNextChain, SatisfyQuestPrevChain).
    chain_next: int = 0
    chain_before: tuple = ()
    # BreadcrumbForQuestId, and the breadcrumbs that name this one
    # (SatisfyQuestBreadcrumb).
    breadcrumb_for: int = 0
    breadcrumbs: tuple = ()
    # (faction, value) of RequiredMinRepFaction / RequiredMaxRepFaction, or
    # None (SatisfyQuestReputation).
    min_rep: tuple | None = None
    max_rep: tuple | None = None
    # (faction, value) of RequiredFactionId1/Value1 and RequiredFactionId2/Value2,
    # the completion-gate reputation a held quest needs (SatisfyQuestReputation).
    completion_rep1: tuple | None = None
    completion_rep2: tuple | None = None
    # quest_template_addon.RequiredSkillID and RequiredSkillPoints; zero means no gate.
    required_skill: int = 0
    required_skill_points: int = 0
    scripted_event: bool = False
    # A follow escort (FOLLOW_ESCORTS_SQL): its giver follows the taker to its
    # ender and the arrival completes it, so it is not a scripted event no
    # lone quester drives, and a held one is walked to its ender (`_escort`).
    follow_escort: bool = False
    # SpecialFlags 2 with an areatrigger_involvedrelation row.
    exploration: bool = False
    # The creature spawns inside the quest's sphere area trigger, nearest its
    # centre first, on the map the quest is given on (TRIGGER_SPOTS_SQL): where
    # a quester walks to be credited with the exploration (`_explore`).
    trigger_spots: tuple = ()
    # QuestLevel -1: the world gives the quest the player's own level, so it is
    # never under the quester (`under_worth`).
    scales: bool = False


@dataclass(frozen=True)
class ObjectSpawn(classquest.Spawn):
    """A gameobject's spawn a quest is handed in at: its walk is a walk to a
    gameobject spawn, not a creature's (#1594)."""


@dataclass(frozen=True)
class SummonerSpawn(ObjectSpawn):
    """The spawn of a gameobject whose use summons a quest's giver or ender
    (SUMMONED_NPCS_SQL, #3611): the walk ends at the object, which is used,
    and then the take or hand-in goes to the creature it brought. `summons` is
    that creature's entry."""

    summons: int = 0


def summons_npc(step) -> bool:
    """True for a take or hand-in step whose use row summons its NPC: that use
    changes no counter (classuse.NOTHING), and the take or hand-in after it
    must still run, inside the summon's 60 seconds."""
    move = getattr(step, "move", None)
    return isinstance(getattr(move, "spot", None), SummonerSpawn)


@dataclass(frozen=True)
class Catalogue:
    """Every quest a quester may take, as a classquest.Book, with each quest's
    zone and level, and each side's zone bands."""

    book: classquest.Book
    facts: dict = field(default_factory=dict)
    # side -> zone -> (floor, ceiling, count), levelroute.bands of these quests
    bands: dict = field(default_factory=dict)
    # side -> the guids of quest givers hostile to that side (`hostile_givers`)
    hostile: dict = field(default_factory=dict)
    # item entry -> the Shops that sell it for gold (`shops_by_item`)
    shops: dict = field(default_factory=dict)
    # the item entries no creature drops often (`rare_items`)
    rare: frozenset = frozenset()

    def quest(self, quest_id):
        return self.book.quests.get(int(quest_id))


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def catalogue(
    quest_rows,
    giver_rows,
    spawn_rows,
    loot_rows,
    start_rows,
    ender_rows,
    link_rows=(),
    chest_rows=(),
    object_rows=(),
    condition_rows=(),
    summoner_rows=(),
    focus_rows=(),
    trigger_rows=(),
    shop_rows=(),
):
    """The Catalogue from the world's rows: QUESTS_SQL's, classquest's
    GIVERS_SQL, SPAWNS_SQL and questworld.DROP_SQL rows for these quests, STARTERS_SQL's,
    ENDERS_SQL's, LINKS_SQL's and `classquest.CONDITIONS_SQL` rows for the
    quest-available conditions.

    Only the classic world: a quest is kept when its zone holds a quest whose
    giver is spawned on a classic continent, or is one of the starting lands.

    `chest_rows` (questworld.OBJECT_LOOT_SQL's) and `object_rows` (OBJECT_SPAWNS_SQL's)
    name the chests that hold a required item no creature drops and where they
    stand: each such quest carries a USE_OBJECT use (`chest_spots`).

    `trigger_rows` (TRIGGER_SPOTS_SQL's) name the spawns inside each
    exploration quest's area trigger (`_trigger_spots`).

    `shop_rows` (SHOP_SQL's) name the vendors that sell a required item
    (`shops_by_item`).
    """
    rows = list(quest_rows or ())
    book = classquest.build(
        rows,
        giver_rows,
        spawn_rows,
        loot_rows,
        chest_rows=chest_rows,
        object_rows=object_rows,
        focus_rows=focus_rows,
        start_rows=start_rows,
        every=True,
        condition_rows=condition_rows,
    )
    named, npc_enders, object_enders = _named(start_rows, ender_rows)
    object_spots = _object_ender_spots(ender_rows)
    summoned = _unspawned_object_enders(ender_rows)
    summoners = _summoners(summoner_rows)
    npc_ender_entries = _creature_entries(ender_rows)
    npc_starter_entries = _creature_entries(start_rows)
    zones = {_int(r.get("id")): zone_of(r.get("zone")) for r in rows}
    classic_zones = _classic_zones(book, zones)
    links = _links(rows, link_rows)
    homes = _home_maps(giver_rows)
    trigger_spots = _trigger_spots(trigger_rows)
    facts = {}
    kept = {}
    band_rows = []
    for r in rows:
        qid = _int(r.get("id"))
        quest = book.quests.get(qid)
        if quest is None or zones.get(qid, 0) not in classic_zones:
            continue
        facts[qid] = Facts(
            zone=zones[qid],
            level=max(_int(r.get("level")), quest.min_level, 1),
            home_map=homes.get(qid, -1),
            classes=_int(r.get("classes")),
            max_level=_int(r.get("max_level")),
            prev=_int(r.get("prev_signed")),
            giver_named=qid in named,
            ender_npcs=qid in npc_enders,
            ender_objects=qid in object_enders,
            object_enders=object_spots.get(qid, ()),
            object_unspawned=qid in summoned,
            summoned_enders=_summoned_for(qid, npc_ender_entries, summoners),
            summoned_starters=_summoned_for(qid, npc_starter_entries, summoners),
            before=links.before(qid, _int(r.get("prev_signed"))),
            provided_item=_int(r.get("provided0")),
            chain_next=_int(r.get("chain_next")),
            chain_before=tuple(sorted(links.chain_before.get(qid, ()))),
            breadcrumb_for=_int(r.get("crumb_for")),
            breadcrumbs=tuple(sorted(links.breadcrumbs.get(qid, ()))),
            min_rep=_rep(r, "min"),
            max_rep=_rep(r, "max"),
            completion_rep1=_completion_rep(r, 1),
            completion_rep2=_completion_rep(r, 2),
            required_skill=_int(r.get("required_skill")),
            required_skill_points=_int(r.get("required_skill_points")),
            scripted_event=guildlevel.scripted_event_quest(r)
            and not _int(r.get("follow_escort")),
            follow_escort=bool(_int(r.get("follow_escort"))),
            exploration=guildlevel.exploration_quest(r),
            trigger_spots=tuple(
                s
                for s in trigger_spots.get(qid, ())
                if homes.get(qid, -1) < 0 or int(s.map_id) == homes[qid]
            )[:TRIGGER_SPOTS_KEPT],
            scales=_int(r.get("level")) < 0,
        )
        kept[qid] = quest
        band_rows.append(
            {
                "zone": zones[qid],
                "level": facts[qid].level,
                "races": quest.races,
                "classes": facts[qid].classes,
            }
        )
    bands = {side: levelroute.bands(band_rows, side) for side in levelroute.RACE_MASK}
    return Catalogue(
        classquest.Book(kept),
        facts,
        bands,
        hostile_givers(giver_rows),
        shops_by_item(shop_rows),
        rare_items(loot_rows),
    )


@dataclass(frozen=True)
class Shop:
    """One vendor spawn that sells an item for gold: `price` copper for each
    purchase of `buy_count` pieces, and the sides it does not deal with."""

    spot: classquest.Spawn
    price: int
    buy_count: int
    closed_to: frozenset = frozenset()


@dataclass(frozen=True)
class BuyMove(classquest.Move):
    """The move to a shop and the buy made there."""

    item: int = 0
    purchases: int = 0
    max_copper: int = 0


def shops_by_item(shop_rows) -> dict:
    """item entry -> its Shops, from SHOP_SQL's rows. A row without a gold price
    or a spot is no shop."""
    out: dict = {}
    for r in shop_rows or ():
        price = _int(r.get("price"))
        if price <= 0 or r.get("x") is None or r.get("y") is None:
            continue
        spot = classquest.Spawn(
            guid=_int(r.get("guid")),
            entry=_int(r.get("entry")),
            map_id=_int(r.get("map_id")),
            x=float(r["x"]),
            y=float(r["y"]),
            name=str(r.get("name") or ""),
        )
        group, enemy = _int(r.get("faction_group")), _int(r.get("enemy_group"))
        closed = frozenset(
            side
            for side in levelroute.RACE_MASK
            if enemy & levelroute.GROUP_BIT[side]
            or group & levelroute.GROUP_BIT[levelroute.OTHER[side]]
        )
        out.setdefault(_int(r.get("item")), []).append(
            Shop(spot, price, max(1, _int(r.get("buy_count"))), closed)
        )
    return {item: tuple(shops) for item, shops in out.items()}


def rare_items(loot_rows) -> frozenset:
    """The items whose every loot row states a chance under RARE_DROP_PERCENT.
    A row with no chance (0) is an unknown one, and its item is not rare."""
    best: dict = {}
    for r in loot_rows or ():
        item, chance = _int(r.get("item")), float(r.get("chance") or 0)
        known = chance if chance > 0 else 100.0
        best[item] = max(best.get(item, 0.0), known)
    return frozenset(item for item, c in best.items() if c < RARE_DROP_PERCENT)


def _trigger_spots(rows) -> dict:
    """quest id -> the creature spawns inside its area triggers, nearest the
    trigger's centre first, from TRIGGER_SPOTS_SQL's rows."""
    out: dict = {}
    for r in rows or ():
        yards = math.hypot(
            float(r.get("x")) - float(r.get("tx")),
            float(r.get("y")) - float(r.get("ty")),
        )
        spot = classquest.Spawn(
            guid=_int(r.get("guid")),
            entry=_int(r.get("entry")),
            map_id=_int(r.get("map_id")),
            x=float(r.get("x")),
            y=float(r.get("y")),
            name=str(r.get("name") or ""),
            creature=True,
        )
        out.setdefault(_int(r.get("quest")), []).append((yards, spot.guid, spot))
    return {qid: tuple(s for _y, _g, s in sorted(spots)) for qid, spots in out.items()}


def _home_maps(giver_rows) -> dict:
    """quest id -> the map of its first start row (-1 when a row gives none)."""
    out = {}
    for r in giver_rows or ():
        if r.get("role") == "start":
            out.setdefault(_int(r.get("quest")), _int(r.get("map_id"), -1))
    return out


def hostile_givers(giver_rows) -> dict:
    """side -> frozenset of the guids of quest givers that side cannot take a
    quest from: a member of the other side (FactionGroup) or a creature
    hostile to this side (EnemyGroup), off GIVERS_SQL's start rows.

    A HORDE QUEST SENT AN ALLIANCE QUESTER TO DUROTAR (#1998, 2026-11-07).
    The New Horde (787) carries AllowableRaces 0, so the race mask let every
    quester take it, and its band in Durotar was 1, the lowest of any zone.
    Velo, a level 31 Draenei, and Tharn, a level 19 Night Elf, were sent to
    Eitrigg in Orgrimmar (FactionGroup Horde, EnemyGroup Alliance) on every
    pass for hours, and a Tauren was sent to Denalan in Teldrassil the same
    way. A quest is taken only from a giver its side can speak to."""
    out = {side: set() for side in levelroute.RACE_MASK}
    for r in giver_rows or ():
        if r.get("role") != "start":
            continue
        group, enemy = _int(r.get("faction_group")), _int(r.get("enemy_group"))
        for side in out:
            mine = levelroute.GROUP_BIT[side]
            theirs = levelroute.GROUP_BIT[levelroute.OTHER[side]]
            if enemy & mine or group & theirs:
                out[side].add(_int(r.get("guid")))
    return {side: frozenset(guids) for side, guids in out.items()}


# THE OTHER SIDE'S HOME GROUND (#1912). Teldrassil, with Darnassus on it, is
# the Alliance's island (weaponskill.ISLANDS): its guards killed a Horde
# quester 1045 times in six days, because a quest it held names a creature that
# also spawns there and the hunt took the nearest spawn. A Horde quester is
# never given a spawn on the island, as a giver or as an objective. The
# Alliance has no island of the Horde's in the world data, so nothing is
# skipped for it yet.
OTHER_SIDES_ISLANDS = {levelroute.HORDE: frozenset({"Teldrassil"})}


def on_other_sides_ground(member, spot) -> bool:
    """Whether `spot` lies on ground whose guards are hostile to the quester's
    side (OTHER_SIDES_ISLANDS)."""
    islands = OTHER_SIDES_ISLANDS.get(side_of(member.race), frozenset())
    return bool(islands) and (
        weaponskill.ground_of(spot.map_id, spot.x, spot.y) in islands
    )


def friendly_starters(cat: Catalogue, member, quest) -> tuple:
    """The creature spawns that give the quest which the quester's side can
    take it from (`hostile_givers`), and not on the other side's home ground."""
    hostile = cat.hostile.get(side_of(member.race), frozenset())
    facts = cat.facts.get(quest.id)
    # A giver a gameobject summons (#3611) is taken from at that object.
    summoned = (
        facts.summoned_starters if facts is not None and not quest.starters else ()
    )
    return tuple(
        s
        for s in (*quest.starters, *summoned)
        if s.guid not in hostile and not on_other_sides_ground(member, s)
    )


def _rep(row, end):
    faction = _int(row.get(end + "_rep_faction"))
    return (faction, _int(row.get(end + "_rep_value"))) if faction else None


def _completion_rep(row, n):
    faction = _int(row.get("completion_faction_id%d" % n))
    return (
        (faction, _int(row.get("completion_faction_value%d" % n))) if faction else None
    )


@dataclass(frozen=True)
class _Links:
    """The relations ObjectMgr::LoadQuests builds across quests (LINKS_SQL)."""

    # quest -> the quests whose NextQuestID names it
    named_next: dict
    # negative exclusive group -> its quests
    groups: dict
    # quest -> its exclusive group
    group_of: dict
    chain_before: dict
    breadcrumbs: dict

    def before(self, qid, prev) -> tuple:
        """Facts.before of a quest: its PrevQuestID (`prev`, signed) and every
        quest whose NextQuestID names it, each as the ids that must all hold."""
        signed = ([prev] if prev else []) + sorted(self.named_next.get(qid, ()))
        out = []
        for p in signed:
            group = self.group_of.get(abs(p), 0)
            way = tuple(sorted(self.groups[group])) if p > 0 and group < 0 else (p,)
            if way not in out:
                out.append(way)
        return tuple(out)


def _links(quest_rows, link_rows) -> _Links:
    named_next, groups, group_of, chain_before, breadcrumbs = {}, {}, {}, {}, {}
    for r in list(quest_rows) + list(link_rows or ()):
        qid = _int(r.get("id"))
        group = _int(r.get("exclusive"))
        if group < 0:
            groups.setdefault(group, set()).add(qid)
            group_of[qid] = group
        if _int(r.get("next")):
            named_next.setdefault(_int(r.get("next")), set()).add(qid)
        if _int(r.get("crumb_for")):
            breadcrumbs.setdefault(_int(r.get("crumb_for")), set()).add(qid)
        if _int(r.get("chain_next")):
            chain_before.setdefault(_int(r.get("chain_next")), set()).add(qid)
    return _Links(named_next, groups, group_of, chain_before, breadcrumbs)


def _named(start_rows, ender_rows) -> tuple:
    """(quests a creature is named to give, quests a creature is named to take,
    quests a gameobject is named to take) from STARTERS_SQL's and ENDERS_SQL's
    rows."""
    named = {
        _int(r.get("quest"))
        for r in start_rows or ()
        if str(r.get("kind") or "") == "creature"
    }
    npc_enders, object_enders = set(), set()
    for r in ender_rows or ():
        kind = str(r.get("kind") or "")
        (npc_enders if kind == "creature" else object_enders).add(_int(r.get("quest")))
    return named, npc_enders, object_enders


def _object_ender_spots(ender_rows) -> dict:
    """quest -> the ObjectSpawn of each spawn of a gameobject named to take it,
    from ENDERS_SQL's rows (a row with guid 0 is an object with no spawn)."""
    out: dict = {}
    for r in ender_rows or ():
        guid = _int(r.get("guid"))
        if str(r.get("kind") or "") != "gameobject" or not guid:
            continue
        if _scripted_spawn(r):
            continue
        spot = ObjectSpawn(
            guid,
            _int(r.get("entry")),
            _int(r.get("map_id")),
            float(r.get("x") or 0.0),
            float(r.get("y") or 0.0),
            str(r.get("name") or ""),
        )
        spots = out.setdefault(_int(r.get("quest")), [])
        if spot not in spots:
            spots.append(spot)
    return {qid: tuple(spots) for qid, spots in out.items()}


def _summoners(rows) -> dict:
    """creature entry -> the SummonerSpawn of each gameobject spawn whose use
    summons it, from SUMMONED_NPCS_SQL's rows."""
    out: dict = {}
    for r in rows or ():
        creature, guid = _int(r.get("creature")), _int(r.get("guid"))
        if not creature or not guid or _scripted_spawn(r):
            continue
        spot = SummonerSpawn(
            guid,
            _int(r.get("entry")),
            _int(r.get("map_id")),
            float(r.get("x") or 0.0),
            float(r.get("y") or 0.0),
            str(r.get("name") or ""),
            summons=creature,
        )
        spots = out.setdefault(creature, [])
        if spot not in spots:
            spots.append(spot)
    return {c: tuple(spots) for c, spots in out.items()}


def _creature_entries(rows) -> dict:
    """quest -> the creature entries named to give or take it, from
    STARTERS_SQL's or ENDERS_SQL's rows (`entry`, or STARTERS_SQL's third
    column)."""
    out: dict = {}
    for r in rows or ():
        if str(r.get("kind") or "") != "creature":
            continue
        entry = _int(r.get("entry") or r.get("id"))
        if entry:
            out.setdefault(_int(r.get("quest")), set()).add(entry)
    return out


def _summoned_for(qid, entries, summoners) -> tuple:
    """The SummonerSpawns that bring a creature named for quest `qid`."""
    return tuple(s for e in sorted(entries.get(qid, ())) for s in summoners.get(e, ()))


def creature_npc_entries(start_rows, ender_rows) -> set:
    """Every creature entry named to give or take a quest, for the summoner
    read (SUMMONED_NPCS_SQL)."""
    out = set()
    for entries in (_creature_entries(start_rows), _creature_entries(ender_rows)):
        for named in entries.values():
            out |= named
    return out


def _scripted_spawn(row) -> bool:
    """A gameobject spawn the core does not spawn by default: a negative
    spawntimesecs, in the world only once a script respawns it."""
    return _int(row.get("spawn_time")) < 0


def _unspawned_object_enders(ender_rows) -> set:
    """The quests a gameobject with no spawn in the world is named to take
    (ENDERS_SQL's guid 0 rows), or only a spawn the core does not spawn by
    default: one a script or an event summons (#1606, #2737)."""
    return {
        _int(r.get("quest"))
        for r in ender_rows or ()
        if str(r.get("kind") or "") == "gameobject"
        and (not _int(r.get("guid")) or _scripted_spawn(r))
    }


def _classic_zones(book, zones) -> set:
    """The starting lands, and every zone holding a quest whose giver is
    spawned on a classic continent."""
    out = set(classic.STARTING_LAND_ZONES)
    for qid, quest in book.quests.items():
        if any(int(s.map_id) in classic.CLASSIC_CONTINENTS for s in quest.starters):
            out.add(zones.get(qid, 0))
    return out


@dataclass(frozen=True)
class Member:
    """One quester as the pass reads it."""

    name: str
    level: int
    race: int
    class_id: int
    map_id: int | None = None
    x: float | None = None
    y: float | None = None
    zone_id: int = 0
    online: bool = False
    alive: bool = True
    in_combat: bool = False
    home_map: int | None = None
    home_zone: int | None = None
    home_x: float | None = None
    home_y: float | None = None
    taxi_mask: str | None = None
    # quest id -> status (1 complete, 3 incomplete), the quests in its log
    quest_log: dict = field(default_factory=dict)
    quests_done: frozenset = frozenset()
    # quest id -> the sum of its objective counters
    quest_progress: dict = field(default_factory=dict)
    # quest id -> RequiredNpcOrGo entry -> its objective counter; gameobject
    # entries are positive here even though the world row stores them negative.
    quest_objectives: dict = field(default_factory=dict)
    # Free general bag slots (bag_pressure.general_bag_room); None when not
    # read, and a provided item's slot is then not judged (#1732).
    free_slots: int | None = None
    # faction id -> stored standing (REPUTATION_SQL); None when not read.
    reputation: dict | None = None
    # skill id -> stored value (SKILLS_SQL); None when not read.
    skills: dict | None = None
    # quest id -> required item id -> its objective counter
    quest_item_objectives: dict = field(default_factory=dict)
    # Complete quest id -> fixed unique reward item already at its ownership limit.
    owned_unique_rewards: dict = field(default_factory=dict)
    # item entries the member carries in its bags (a use-item-here source, e.g.
    # Prospector's Pick 4702 for Broken Tools 4703).
    carried: frozenset = frozenset()
    # The purse in copper; None when not read, and nothing is then bought.
    money: int | None = None

    @property
    def zone(self) -> int:
        return zone_of(self.zone_id)

    @property
    def placed(self) -> bool:
        return self.map_id is not None and self.x is not None and self.y is not None

    def carries(self, entry: int) -> bool:
        return int(entry) in self.carried


@dataclass(frozen=True)
class Broken:
    """A quest found broken: `held` when the quester holds it and drops it."""

    name: str
    quest: int
    title: str
    reason: str
    held: bool = False

    @property
    def ledger_reason(self) -> str:
        return self.reason[:REASON_WIDTH]


@dataclass(frozen=True)
class Attempt:
    """One of a quester's recent rows: what it asked and how it ended."""

    name: str
    command: str
    status: str
    reason: str = ""
    spawn: int = 0
    age_minutes: int = 0
    # What `spawn` is a spawn of: a creature's or a gameobject's. The two
    # number their spawns apart, so a gone object spawn never stands for a
    # creature spawn of the same id (#1594).
    spawn_kind: str = "creature"
    # False only when the module said so (`"retryable":false` in the row's
    # result). A refusal without the field, from a world image older than
    # mod-overseer#19, is retryable, so it keeps the three-strike
    # rule instead of being reported as could-not.
    retryable: bool = True
    # The creature entry of a `hunt-spawn` row, 0 for any other row, and how
    # the hunt ended (FRUITLESS_HUNT / KILLING_HUNT, "" for any other end).
    hunt_entry: int = 0
    hunt_end: str = ""
    live_quest_status: int = 0
    row_id: int = 0
    # The living giver a refused take's own result named ("giver":N, the
    # nearest creature of the giver's entry, 0 when it found none at all),
    # -1 when the row's result says nothing about a giver (another verb, or
    # the read's head cut the field off). The ask a dead-giver hold is read
    # from (#4627).
    giver: int = -1
    # Whether a walk row's own result says it arrived ("outcome":"arrived"),
    # and the yards from its goal it ended at ("yards_now"), -1.0 when the
    # result names no yards: an arrival without yards is trusted, as a quest
    # row's walk is (guildjobs.quest_walk_short).
    arrived: bool = False
    walk_yards: float = -1.0

    @property
    def use_entry(self) -> int:
        """The gameobject entry of a `use-gameobject` row, 0 for any other."""
        return _use_entry(self.command)

    @property
    def failed(self) -> bool:
        return self.status in _FAILED

    @property
    def final(self) -> bool:
        """The module refused this row and said no retry can help."""
        return self.failed and not self.retryable


def attempts(rows) -> tuple:
    """Attempt rows from the command log's rows of this pass's source (id,
    target_name, command, source, status, result, age), with the module's
    reason and the spawn a walk named read as guildjobs reads them, and a
    take's `giver` field and a walk's arrival read from the result's head."""
    out = []
    for row in rows or ():
        if guildjobs.action_of(row.get("source")) not in (ACTION, WALK_ACTION):
            continue
        read = guildjobs.recent_from_rows([row])
        recent = read[0] if read else None
        spawn, kind = _spawn_named(row.get("command"), recent)
        reason = (recent.reason or recent.refusal) if recent else ""
        status = str(row.get("status") or "")
        result = str(row.get("result") or "")
        out.append(
            Attempt(
                name=str(row.get("target_name") or ""),
                command=str(row.get("command") or ""),
                status=status,
                reason=reason,
                spawn=spawn,
                spawn_kind=kind,
                age_minutes=_int(row.get("age"), 10**6),
                retryable='"retryable":false' not in result,
                hunt_entry=classhunt.entry_of(row.get("command")),
                hunt_end=_hunt_end(row),
                live_quest_status=_live_take_status(row, status, reason),
                row_id=_int(row.get("id")),
                **_take_giver(result),
                **_walk_arrival(result),
            )
        )
    return tuple(out)


def _take_giver(result) -> dict:
    """The `giver` field of a refused take's result ({"outcome":"refused",
    "reason":"...","giver":N,...}), read from the text so a read cut short
    before the field's end still gives it, as a refusal's reason is. A result
    that is not a refused take, or one whose head ends before the field,
    reads -1: no ask, and nothing about a giver, is known."""
    if '"outcome":"refused"' not in result:
        return {}
    found = re.search(r'"giver":(-?\d+)(?=[,}])', result)
    if not found:
        return {}
    return {"giver": int(found.group(1))}


def _walk_arrival(result) -> dict:
    """A walk row's own end from its result's head: whether it says the walk
    arrived ("outcome":"arrived") and, when it names yards from its goal
    ("yards_now"), how many. An arrival without yards is trusted, as a quest
    row's walk is (guildjobs.quest_walk_short)."""
    if '"outcome":"arrived"' not in result:
        return {}
    found = re.search(r'"yards_now":(-?[\d.]+)', result)
    if not found:
        return {"arrived": True}
    try:
        return {"arrived": True, "walk_yards": float(found.group(1))}
    except ValueError:
        return {"arrived": True}


def _live_take_status(row, status, reason) -> int:
    """Read the live quest log status echoed by a duplicate take refusal."""
    if status not in _FAILED or reason != questledger.ALREADY_IN_LOG:
        return 0
    found = re.search(r'"status":(\d+)(?=[,}])', str(row.get("result") or ""))
    value = int(found.group(1)) if found else 0
    return value if value in (STATUS_INCOMPLETE, STATUS_COMPLETE) else 0


def _use_entry(command) -> int:
    """The gameobject entry a `use-gameobject <entry>` row names, else 0."""
    found = _USE_ROW.match(str(command or ""))
    return int(found.group(1)) if found else 0


def _hunt_end(row) -> str:
    """How a `hunt-spawn` row ended: FRUITLESS_HUNT when the module's clock ran
    out with no kill or no creature of the entry stood within reach, KILLING_HUNT
    when it killed, "" for any other row or end (a full bag, a held character, a
    refused verb: none says the creature is the trouble)."""
    if not classhunt.is_hunt_row(row.get("command")):
        return ""
    result = str(row.get("result") or "")
    status = str(row.get("status") or "")
    kills = re.search(r'"kills":(\d+)', result)
    if kills and int(kills.group(1)) > 0:
        return KILLING_HUNT
    if status == "unchanged" and kills:
        return FRUITLESS_HUNT
    if status in _FAILED and NO_CREATURE_IN_REACH in result:
        return FRUITLESS_HUNT
    return ""


def _spawn_named(command, recent) -> tuple:
    """(spawn id, kind) a walk row named: guildjobs reads a creature walk's
    spawn only (`_spawn_of`), so a walk to a gameobject ender's spawn
    (`walk-to-spawn gameobject:<id>`, #1594) is read here, else the world's
    "no such spawn" for it never reached the quest's broken check."""
    if recent is not None and recent.spawn:
        return int(recent.spawn), "creature"
    found = re.match(r"walk-to-spawn gameobject:(\d+)\b", str(command or ""))
    return (int(found.group(1)), OBJECT_KIND) if found else (0, "creature")


def fruitless_entries(name, tried) -> frozenset:
    """The creature entries this quester leaves for now: FRUITLESS_HUNTS hunt
    rows of the entry ended without a kill inside FRUITLESS_MINUTES, with no
    killing hunt of the entry since (#2188)."""
    newest_kill = {}
    for a in tried or ():
        if a.name == name and a.hunt_entry and a.hunt_end == KILLING_HUNT:
            newest_kill[a.hunt_entry] = min(
                a.age_minutes, newest_kill.get(a.hunt_entry, a.age_minutes)
            )
    empty = {}
    for a in tried or ():
        if a.name != name or not a.hunt_entry or a.hunt_end != FRUITLESS_HUNT:
            continue
        if a.age_minutes < FRUITLESS_MINUTES and a.age_minutes < newest_kill.get(
            a.hunt_entry, 10**9
        ):
            empty[a.hunt_entry] = empty.get(a.hunt_entry, 0) + 1
    return frozenset(e for e, n in empty.items() if n >= FRUITLESS_HUNTS)


def unchanged_chest_spawns(cat: Catalogue, name, tried) -> frozenset:
    """The gameobject spawn ids of the chests this quester leaves for now:
    CHEST_UNCHANGED_USES of its `use-gameobject` rows at one entry ended
    `unchanged` inside CHEST_UNCHANGED_MINUTES, with no use of the entry that
    went through since. A use refused before the cast (moving, too far, held)
    says nothing about the chest and does not count."""
    newest_taken = {}
    for a in tried or ():
        if a.name == name and a.use_entry and a.status in _WENT:
            newest_taken[a.use_entry] = min(
                a.age_minutes, newest_taken.get(a.use_entry, a.age_minutes)
            )
    empty = {}
    for a in tried or ():
        if a.name != name or not a.use_entry or a.status != UNCHANGED:
            continue
        if a.age_minutes < CHEST_UNCHANGED_MINUTES and a.age_minutes < newest_taken.get(
            a.use_entry, 10**9
        ):
            empty[a.use_entry] = empty.get(a.use_entry, 0) + 1
    entries = {e for e, n in empty.items() if n >= CHEST_UNCHANGED_USES}
    if not entries:
        return frozenset()
    return frozenset(
        spot.guid
        for quest in cat.book.quests.values()
        for use in quest.uses
        if use.verb == classquest.USE_OBJECT and use.item
        for spot in use.spots
        if int(spot.entry) in entries
    )


def object_spawns_left(cat: Catalogue, name, tried) -> frozenset:
    """The gameobject spawn ids this quester leaves for now: the ones
    `left_spawns` names, and the chests that opened nothing
    (`unchanged_chest_spawns`)."""
    return left_spawns(name, tried, OBJECT_KIND) | unchanged_chest_spawns(
        cat, name, tried
    )


def gone_spawns(name, tried, kind="creature") -> frozenset:
    """The spawn ids of `kind` the world told this quester are not in the
    world."""
    return frozenset(
        a.spawn
        for a in tried or ()
        if a.name == name and a.spawn and a.reason == GONE and a.spawn_kind == kind
    )


def left_spawns(name, tried, kind="creature") -> frozenset:
    """The spawn ids this quester leaves for now: the gone ones, and those a
    walk was refused for a lasting reason (classquest.SPAWN_REFUSALS: a drop on
    the way, the other side's ground, a road through ground far above its
    level) inside classquest.SPAWN_REFUSED_MINUTES, or inside
    retrygate.PERMANENT_MINUTES when the module said no retry can help, which
    is as long as the shared retry gate holds a walk there,
    or for a short one (stopped getting nearer, died on the way) inside
    classquest.SPAWN_SHORT_MINUTES. Only the gone ones say the quest is broken:
    the rest say the way there is, for now."""
    out = set(gone_spawns(name, tried, kind))
    for a in tried or ():
        if a.name != name or not a.spawn or a.reason not in classquest.SPAWN_REFUSALS:
            continue
        if a.spawn_kind != kind:
            continue
        short = a.reason in classquest.SPAWN_SHORT_REFUSALS
        if short:
            hold = classquest.SPAWN_SHORT_MINUTES
        elif a.final:
            hold = retrygate.PERMANENT_MINUTES
        else:
            hold = classquest.SPAWN_REFUSED_MINUTES
        if a.age_minutes < hold:
            out.add(a.spawn)
    return frozenset(out)


# THE FAR WALK WALLS A QUESTER WAITS OUT (#1295). The module refuses a far walk
# while the realm has as many under way as it allows, once the bot has started
# as many this hour as one may, and while another verb holds the character
# (classquest.REALM_FULL_REASON, BOT_BUDGET_REASON, HELD_REASON). None of these
# says the giver or the way to it is the trouble, and each lifts on its own
# clock, so the quester waits the class quest's time for it
# (classquest.BACKOFF_MINUTES) instead of asking the same walk every pass:
# from 2026-10-18 to 2026-10-20 the twenty questers' walks were refused 2,276
# times for the budget and 2,453 times as held, about every two minutes.
#
# A walk refused as across the water (classquest.ACROSS_WATER_REASON, #2194) is
# a wall too, at any distance: asking it again unchanged gets the same answer.
WALK_WALLS = (
    classquest.REALM_FULL_REASON,
    classquest.BOT_BUDGET_REASON,
    classquest.HELD_REASON,
    classquest.ACROSS_WATER_REASON,
)
# The walls that hold a near walk as well as a far one.
NEAR_WALLS = (classquest.HELD_REASON, classquest.ACROSS_WATER_REASON)

# A WALK REFUSED BEFORE IT SET OUT IS NO WORK ON THE QUEST. The lasting spawn
# refusals (classquest.SPAWN_REFUSALS less the short ones: a road through
# ground far above the walker, the other side's ground, a drop, ground that
# does not hold, a spawn off the map or out of season) say the way to the
# objective is refused for now, and the far walk walls say the walk was never
# started. Either way the quester never reached the objective, so its counters
# could not move, and the stall clock does not count the pass (`walk_refused`).
# A spawn gone from the world is not here: that is SOURCE_MISSING's fact. A
# walk that stopped getting nearer or ended in a death went on its way and
# still counts. Quests dropped as stalled by questers whose every walk to the
# objective was refused this way were filed broken while other questers
# completed them.
ROUTE_REFUSALS = (
    frozenset(classquest.SPAWN_REFUSALS) - classquest.SPAWN_SHORT_REFUSALS - {GONE}
)


def walk_refused(name, tried) -> bool:
    """True when this quester's newest row is a spawn walk refused before it
    set out (ROUTE_REFUSALS or a far walk wall, WALK_WALLS)."""
    mine = [a for a in tried or () if a.name == name]
    if not mine:
        return False
    age = min(a.age_minutes for a in mine)
    newest = [a for a in mine if a.age_minutes == age]
    return all(
        a.failed and a.spawn and a.reason in ROUTE_REFUSALS | set(WALK_WALLS)
        for a in newest
    )


def walk_wall(name, tried) -> tuple:
    """(the wall's words, minutes still to wait) when this quester's newest row
    was refused for a far walk wall (WALK_WALLS) younger than its
    classquest.BACKOFF_MINUTES; ("", 0) otherwise. A row of the same minute
    that was not refused for a wall lifts it."""
    mine = [a for a in tried or () if a.name == name]
    if not mine:
        return "", 0
    age = min(a.age_minutes for a in mine)
    newest = [a for a in mine if a.age_minutes == age]
    if not all(a.failed and a.reason in WALK_WALLS for a in newest):
        return "", 0
    reason = newest[0].reason
    wait = classquest.BACKOFF_MINUTES[reason] - age
    return (reason, wait) if wait > 0 else ("", 0)


def _reward_room_refusal(a, free_slots) -> bool:
    """Whether this hand-in refusal is the core's reward refusal for a quester
    whose bags read full: the reward has nowhere to go, so the refusal says
    nothing about the quest (#2788, #2790). A refusal for a quester whose bags
    are unread or have room is left to count, since it names some other rule."""
    if a.reason != REWARD_REFUSAL or free_slots is None or int(free_slots) > 0:
        return False
    found = _CHAIN_ROW.match(a.command)
    return bool(found and found.group(1) == "turnin")


def reward_room_refused(name, tried, free_slots) -> frozenset:
    """The quest ids whose hand-in the core refused for this quester, whose
    bags read full, inside SELL_COOLDOWN_MINUTES: the hand-in waits for the
    sale and is asked again after it (the take's wait, `bag_room_refused`)."""
    return frozenset(
        int(_CHAIN_ROW.match(a.command).group(2))
        for a in tried or ()
        if a.name == name
        and a.failed
        and a.age_minutes < SELL_COOLDOWN_MINUTES
        and _reward_room_refusal(a, free_slots)
    )


def refusals(name, tried, free_slots=None) -> dict:
    """(verb, quest id) -> (times refused, the last words) for this quester's
    takes and hand-ins the world refused. A hand-in the core refused to reward
    while the quester's bags read full (`free_slots`) is not counted."""
    out: dict = {}
    for a in sorted(tried or (), key=lambda a: -a.age_minutes):
        if a.name != name or not a.failed or a.reason in LOG_STATE_REFUSALS:
            continue
        if a.reason == BAG_ROOM_REFUSAL or _reward_room_refusal(a, free_slots):
            continue
        found = _CHAIN_ROW.match(a.command)
        if not found:
            continue
        key = (found.group(1), int(found.group(2)))
        count, _words = out.get(key, (0, ""))
        out[key] = (count + 1, a.reason)
    return out


def owned_reward_holds(member: Member, held: dict) -> frozenset[int]:
    """Identify held rows an owned unique reward explains.

    The core cannot award a second copy of a unique item, so a quest whose
    fixed reward is already owned is held for its turn-in, never judged
    broken: the hand-in refusal and the no-objective stall it leaves behind
    are both the one hold. Whatever an earlier pass wrote in the memo is
    dropped here; the plan re-derives any world fact that still stands.
    """
    return frozenset(
        qid
        for qid in member.owned_unique_rewards
        if qid in member.quest_log and qid in held
    )


def retry_take_refusals(name, held, tried) -> frozenset:
    """The held quests whose take the world refused, with no refusal left in the
    rows this pass reads: the quester asks again (a refusal is judged from the
    last day's rows, `refusals`)."""
    now = refusals(name, tried)
    return frozenset(
        int(qid)
        for qid, reason in held.items()
        if questledger.is_take_refusal(reason)
        and now.get(("take", int(qid)), (0, ""))[0] < FAILS_BEFORE_BROKEN
    )


def retry_failed_attempts(name, held, quest_log, tried) -> frozenset:
    """The held quests the log held as failed, now out of the log, whose drop
    has left the rows this pass reads (a day of them): the quester takes the
    quest again (#2100). A failed attempt is one quester's try, not a fact
    about the quest (`ledger_state`), so it is retried at most once a day."""
    dropped = {
        int(found.group(2))
        for a in tried or ()
        if a.name == name
        for found in [_CHAIN_ROW.match(a.command)]
        if found and found.group(1) == "abandon"
    }
    return frozenset(
        int(qid)
        for qid, reason in held.items()
        if questledger.is_failed(reason)
        and int(qid) not in quest_log
        and int(qid) not in dropped
    )


def bag_room_refused(name, tried) -> frozenset:
    """The quest ids whose take this quester's world refused for bag room
    (BAG_ROOM_REFUSAL) inside SELL_COOLDOWN_MINUTES: the sale goes first, and
    the take is asked again after it (#1992)."""
    out = set()
    for a in tried or ():
        if a.name != name or not a.failed or a.reason != BAG_ROOM_REFUSAL:
            continue
        if a.age_minutes >= SELL_COOLDOWN_MINUTES:
            continue
        found = _CHAIN_ROW.match(a.command)
        if found and found.group(1) == "take":
            out.add(int(found.group(2)))
    return frozenset(out)


def giver_refusals(name, tried) -> dict:
    """quest id -> (times refused with GIVER_REACH_REFUSAL, the newest such
    refusal's age in minutes), for this quester's takes. The same rows
    `refusals` counts, so a take refused only for the log's state, for bag
    room or for the reward's room is not one."""
    out: dict = {}
    for a in sorted(tried or (), key=lambda a: -a.age_minutes):
        if a.name != name or not a.failed or a.reason in LOG_STATE_REFUSALS:
            continue
        if a.reason == BAG_ROOM_REFUSAL or _reward_room_refusal(a, None):
            continue
        found = _CHAIN_ROW.match(a.command)
        if not found or found.group(1) != "take":
            continue
        if a.reason != GIVER_REACH_REFUSAL:
            continue
        qid = int(found.group(2))
        count, newest = out.get(qid, (0, None))
        age = a.age_minutes
        out[qid] = (count + 1, age if newest is None else min(newest, age))
    return out


def _dead_walk_ages(name, tried) -> dict:
    """spawn guid -> the ages in minutes of this quester's arrived walks to a
    creature spawn that stood inside the take's reach
    (guildjobs.QUEST_ROW_REACH_YARDS): the walks a dead-giver ask may pair
    with (giver_dead_asks). An arrival that says no yards is trusted."""
    walks: dict = {}
    for a in tried or ():
        if a.name != name or not a.arrived or not a.spawn:
            continue
        if not a.command.startswith("walk-to-spawn creature:"):
            continue
        if a.walk_yards >= 0 and a.walk_yards > guildjobs.QUEST_ROW_REACH_YARDS:
            continue
        walks.setdefault(a.spawn, []).append(a.age_minutes)
    return walks


def _starter_guids(starts: dict, qid: int, quest) -> frozenset:
    """The quest's starter spawn guids, looked up once per quest and kept in
    `starts` (giver_dead_asks)."""
    guids = starts.get(qid)
    if guids is None:
        guids = starts[qid] = frozenset(s.guid for s in quest.starters)
    return guids


def giver_dead_asks(name, tried, cat: Catalogue) -> dict:
    """quest id -> (dead-giver asks, the newest ask's age in minutes), for this
    quester's takes the world refused with GIVER_REACH_REFUSAL while the take's
    own result found no living giver of the entry at all (its `giver` field is
    0) and the walk that brought the quester to the giver had arrived inside
    the take's reach (guildjobs.QUEST_ROW_REACH_YARDS, an arrival that says no
    yards trusted) within GIVER_ASK_WALK_MINUTES of the ask, for a quest whose
    giver has a spawn in the world (its starters).

    Such an ask is the giver's spawn being dead: the world brings it back after
    spawntimesecs (classquest.giver_dead_wait), so the ask is a wait, never a
    fact about the quest (#4627). The walk pairing keeps an ask made from
    somewhere else out of the count: standing too far from a living giver is
    still a fact about the ask, and its refusals count. A quest whose giver
    has no spawn in the world at all is the other fact (GIVER_MISSING) and no
    ask of it is a dead window."""
    out: dict = {}
    starts: dict = {}
    walks = _dead_walk_ages(name, tried)
    for a in tried or ():
        if a.name != name or not a.failed or a.reason != GIVER_REACH_REFUSAL:
            continue
        found = _CHAIN_ROW.match(a.command)
        if not found or found.group(1) != "take":
            continue
        if a.giver != 0:
            continue
        qid = int(found.group(2))
        quest = cat.quest(qid)
        if quest is None:
            continue
        guids = _starter_guids(starts, qid, quest)
        if not guids:
            continue
        age = a.age_minutes
        if not any(
            age <= walk_age <= age + GIVER_ASK_WALK_MINUTES
            for guid in guids
            for walk_age in walks.get(guid, ())
        ):
            continue
        count, newest = out.get(qid, (0, None))
        out[qid] = (count + 1, age if newest is None else min(newest, age))
    return out


def giver_rests(name, tried, cat: Catalogue) -> frozenset:
    """The quests whose dead-giver asks (giver_dead_asks) reached
    DEAD_GIVER_ASKS_PER_DAY inside the rows' day window: the quest rests for
    the rest of the day with a plain reason instead of being asked again
    every pass (#4627). A rest is never a broken verdict - the ask it bounds
    is the giver's spawn being dead, not a fact about the quest - and it
    lifts by itself when the asks roll out of the day window."""
    return frozenset(
        qid
        for qid, (asks, _newest) in giver_dead_asks(name, tried, cat).items()
        if asks >= DEAD_GIVER_ASKS_PER_DAY
    )


def take_held(name, tried, cat: Catalogue) -> frozenset:
    """The quest ids whose take this quester leaves for now, so the world can
    bring the giver back: a take refused with GIVER_REACH_REFUSAL holds the
    take until its newest refusal is at least the giver's respawn wait old.

    The walk that brings a quester to a giver counts it arrived within
    the module's arrival radius, and the take asks only a living creature of
    the giver's entry there: a giver whose spawn waits spawntimesecs to come
    back refused every pass through that window. Tatternack Steelforge, the one
    giver and taker of quest 893 Weapons of Choice, waits 275 seconds, and
    three refusals inside one window marked the quest broken ("the quest giver
    would not give it: no giver of that quest in reach"). For a slow giver the
    wait is classquest.giver_wait (#3906) and its reach refusals are no longer
    counted toward the broken verdict (`_giver_failure`). For any other giver
    with a spawn in the world the ask the take's own result found nothing
    alive at (its `giver` field 0, behind an arrived walk) waits the same way
    (classquest.giver_dead_wait, #4627), and that ask is no longer counted
    either (`giver_dead_asks`). A take the result refused while a living giver
    stood out of reach still counts, and so does a refusal of another kind."""
    givers = giver_refusals(name, tried)
    dead = giver_dead_asks(name, tried, cat)
    if not givers and not dead:
        return frozenset()
    out = set()
    for qid in set(givers) | set(dead):
        quest = cat.quest(qid)
        if quest is None:
            continue
        slow = classquest.giver_wait(quest)
        if slow:
            newest = givers.get(qid, (0, None))[1]
            if newest is not None and newest < slow:
                out.add(qid)
            continue
        newest = dead.get(qid, (0, None))[1]
        wait = classquest.giver_dead_wait(quest)
        if wait and newest is not None and newest < wait:
            out.add(qid)
    return frozenset(out)


def bags_full_hunt(name, tried, free_slots=None) -> bool:
    """Whether a full-bag hunt refusal still holds this quester.

    The free-slot read cannot release this hold: the core has already refused
    the hunt for bag room, which can disagree with the bridge's slot count.
    The sale step gets a chance to make room, then the bounded retry prevents
    the same refusal from recurring every pass.
    """
    refusals_seen = 0
    for a in tried or ():
        if a.name != name or not a.failed or a.age_minutes >= BAG_HUNT_RETRY_MINUTES:
            continue
        if classhunt.is_hunt_row(a.command) and classhunt.BAGS_FULL_REASON in a.reason:
            refusals_seen += 1
    if not refusals_seen:
        return False
    return True


def cannot_turn_in(name, tried) -> dict:
    """quest id -> the module's words, for each hand-in of this quester the
    module refused as never retryable (CANNOT_TURN_IN), newest words kept.
    A refusal about the log's state (LOG_STATE_REFUSALS) is left out."""
    out: dict = {}
    for a in sorted(tried or (), key=lambda a: -a.age_minutes):
        if a.name != name or not a.final or a.reason in LOG_STATE_REFUSALS:
            continue
        found = _CHAIN_ROW.match(a.command)
        if found and found.group(1) == "turnin":
            out[int(found.group(2))] = a.reason
    return out


def _module_complete(name, tried) -> frozenset:
    """The quest ids the module told this quester are complete, by refusing
    their abandon with its complete words: they are due a turn-in, never a
    drop (#1085)."""
    return frozenset(
        qid
        for (verb, qid), (_count, words) in refusals(name, tried).items()
        if verb == "abandon" and COMPLETE_HAND_IN in (words or "")
    )


def turn_in_held(name, tried, free_slots=None) -> frozenset:
    """The quest ids whose hand-in this quester leaves for now: the world
    refused it FAILS_BEFORE_BROKEN times or more, and its last refusal is
    newer than TURN_IN_RETRY_MINUTES, doubled for each refusal past those.

    A REFUSED HAND-IN WAS ASKED EVERY PASS FOREVER (2026-10-20). A complete
    quest whose hand-in was refused three times was found broken and its
    abandon was refused as complete (#1085); the module-complete quest then
    came back as the nearest hand-in every pass, past the broken skip. Kellan
    walked to Farmer Saldean and handed in The Killing Fields 216 times in
    42 hours, Pindle Return to Bellowfiz 511 times, each refused for the same
    lasting reason ("no taker of that quest in reach"). Asked again only after
    the hold, the quester gets on with the rest of its zone meanwhile.

    A hand-in the module refused as never retryable (`cannot_turn_in`) is held
    from the first refusal for as long as that row is in the rows the pass
    reads: asking again cannot change the answer.

    A hand-in the core refused to reward while the quester's bags read full
    (`free_slots`) is neither counted nor held for the long hold: the quester
    sells first and asks again after SELL_COOLDOWN_MINUTES (`reward_room_refused`).
    Pindle's Return to Bellowfiz was refused 959 times in six days and Fizzik's
    The Perfect Stout hand-in sat refused for nine, each with every bag slot
    full, and both were filed as broken quests."""
    count: dict = {}
    newest: dict = {}
    for a in tried or ():
        if a.name != name or not a.failed or _reward_room_refusal(a, free_slots):
            continue
        found = _CHAIN_ROW.match(a.command)
        if not found or found.group(1) != "turnin":
            continue
        qid = int(found.group(2))
        count[qid] = count.get(qid, 0) + 1
        newest[qid] = min(newest.get(qid, a.age_minutes), a.age_minutes)
    return (
        frozenset(
            qid
            for qid, times in count.items()
            if times >= FAILS_BEFORE_BROKEN
            and newest[qid] < TURN_IN_RETRY_MINUTES * 2 ** (times - FAILS_BEFORE_BROKEN)
        )
        | frozenset(cannot_turn_in(name, tried))
        | reward_room_refused(name, tried, free_slots)
    )


class Clock:
    """Play time with no objective moving, per quester and quest.

    `observe` is told each pass what the quest's objectives read (its status and
    counters) and whether the quester was working it; it answers the seconds of
    play since they last moved. `pause` says the pass holds a named boat, so the
    time until the next look is not play. The time before it stays counted: the
    pass before was free. Its state is plain data (`dump`, `load`), so the bridge
    keeps it across restarts. The data does not say whether the last pass was
    held, so a hold on the first look after `load` takes back what that look
    added."""

    def __init__(self):
        # (name, quest) -> [value, seconds played without a move, last look]
        self._by: dict = {}
        self._paused: set = set()
        # Loaded and not yet looked at, and what the first look after added.
        self._loaded: set = set()
        self._first_look: dict = {}

    def observe(self, name, quest, value, now, playing) -> float:
        key = (str(name), int(quest))
        value = list(value)
        held = self._by.get(key)
        loaded = key in self._loaded
        self._loaded.discard(key)
        self._first_look.pop(key, None)
        if held is None or held[0] != value:
            self._by[key] = [value, 0.0, float(now)]
            self._paused.discard(key)
            return 0.0
        gap = float(now) - float(held[2])
        was_paused = key in self._paused
        self._paused.discard(key)
        added = (
            min(gap, PLAY_GAP_SECONDS)
            if playing and not was_paused and gap > 0
            else 0.0
        )
        held[1] += added
        held[2] = float(now)
        if loaded:
            self._first_look[key] = added
        return held[1]

    def pause(self, name, quest, now) -> None:
        """Exclude the time from this look to the next from the stall clock."""
        key = (str(name), int(quest))
        held = self._by.get(key)
        if held is None:
            return
        held[1] = max(0.0, held[1] - self._first_look.pop(key, 0.0))
        held[2] = float(now)
        self._paused.add(key)

    def played(self, name, quest) -> float:
        held = self._by.get((str(name), int(quest)))
        return held[1] if held else 0.0

    def forget(self, name, keep) -> None:
        """Drop every quest of `name` not in `keep` (no longer in its log)."""
        keep = {int(q) for q in keep}
        for key in [k for k in self._by if k[0] == name and k[1] not in keep]:
            del self._by[key]
            self._paused.discard(key)
            self._loaded.discard(key)
            self._first_look.pop(key, None)

    def reset(self, name, quest) -> None:
        """Start a fresh no-progress interval for one quest."""
        key = (str(name), int(quest))
        self._by.pop(key, None)
        self._paused.discard(key)
        self._loaded.discard(key)
        self._first_look.pop(key, None)

    def dump(self) -> dict:
        return {"%s:%d" % k: v for k, v in self._by.items()}

    def load(self, data) -> None:
        self._paused.clear()
        self._loaded.clear()
        self._first_look.clear()
        for key, held in (data or {}).items():
            name, _, quest = str(key).rpartition(":")
            try:
                value, played, last = held
                self._by[(name, int(quest))] = [list(value), float(played), float(last)]
                self._loaded.add((name, int(quest)))
            except (TypeError, ValueError):
                continue


def _yards(member, spawn) -> float:
    return math.hypot(float(member.x) - spawn.x, float(member.y) - spawn.y)


def _here(member, spawns, gone=frozenset()) -> list:
    if not member.placed:
        return []
    return [
        s for s in spawns if int(s.map_id) == int(member.map_id) and s.guid not in gone
    ]


def _nearest(member, spawns, gone=frozenset()):
    here = _here(member, spawns, gone)
    return min(here, key=lambda s: (_yards(member, s), s.guid)) if here else None


def _class_ok(facts: Facts, class_id) -> bool:
    return not facts.classes or bool(facts.classes & (1 << (int(class_id) - 1)))


def _exclusive_closed(cat: Catalogue, member, quest) -> bool:
    if not quest.exclusive:
        return False
    return any(
        other.exclusive == quest.exclusive
        and other.id != quest.id
        and (other.id in member.quests_done or other.id in member.quest_log)
        for other in cat.book.quests.values()
    )


def open_to(
    cat: Catalogue,
    member,
    quest_id,
    broken=frozenset(),
    *,
    ignore_reward=False,
    ignore_worth=False,
) -> bool:
    """Whether the quester may take this quest now: race, class, level, the
    quest before it, its exclusive group, required skill, the reward a required
    item comes from (`_reward_unearned`), and not done, held or broken.

    `ignore_reward` skips only the reward wait, so a caller can see that the
    wait is the one gate still shut. `ignore_worth` skips only the grey-quest
    line, for a quest whose reward is the item that wait needs."""
    qid = int(quest_id)
    quest, facts = cat.quest(qid), cat.facts.get(qid)
    if quest is None or facts is None:
        return False
    if qid in member.quests_done or qid in member.quest_log or qid in broken:
        return False
    if not quest.admits(member.race) or not _class_ok(facts, member.class_id):
        return False
    if quest.starters and not friendly_starters(cat, member, quest):
        return False
    if int(member.level) < quest.min_level:
        return False
    if facts.max_level and int(member.level) > facts.max_level:
        return False
    if facts.level > int(member.level) + levelroute.ABOVE:
        return False
    if (
        not ignore_worth
        and under_worth(member, facts)
        and not classquest.elite_only(quest)
    ):
        return False
    if quest.needs:
        if not any(all(p in member.quests_done for p in way) for way in quest.needs):
            return False
    elif facts.before and not any(
        all(_before_met(member, p) for p in way) for way in facts.before
    ):
        return False
    if _chain_closed(member, facts) or _breadcrumb_closed(member, facts):
        return False
    if not _reputation_ok(member, facts):
        return False
    if (
        facts.required_skill
        and facts.required_skill_points
        and member.skills is not None
        and member.skills.get(facts.required_skill, 0) < facts.required_skill_points
    ):
        return False
    if facts.provided_item and member.free_slots is not None and member.free_slots < 1:
        return False
    if (quest.kills or quest.items) and not quest.fields and not _spawned_use(quest):
        return False
    if _group_only(member, quest):
        return False
    if not ignore_reward and _reward_unearned(member, quest):
        return False
    return not _exclusive_closed(cat, member, quest)


def under_worth(member, facts: Facts) -> bool:
    """True when the bot's own quest-log trim drops this quest as not worth
    doing: the quester is more than WORTH_BELOW levels over it.

    A QUEST THE BOT DROPS IS NOT TAKEN (2026-12-01). mod-playerbots'
    OrganizeQuestLog runs once fewer than two log slots are free and first
    drops every quest IsQuestWorthDoing refuses: one the bot is more than the
    world's Quests.LowLevelHideDiff levels over. The questers take until the
    log is full, so the trim runs, and a take under that line was dropped and
    taken again. From 2026-11-24 to 2026-12-01 on the dev realm, 167 of the
    questers' 182 takes were of quests already grey to them (a level 49
    quester took seven level 4 to 12 quests of its home zone five to eight
    times each), and 205 of the 302 quests their logs lost without a reward
    were under the line. A quest held and never finished that way reads as
    broken.

    A quest met only at elites is left to `_group_only`: a quester that
    outlevels it by the solo gap takes it as before (#1094)."""
    return not facts.scales and int(member.level) > facts.level + WORTH_BELOW


def _group_only(member, quest) -> bool:
    """True when the quest can be met only at elites and the quester does not
    outlevel it enough to kill one alone.

    A QUEST WHOSE EVERY SOURCE IS ELITE IS A GROUP'S, NOT A LONE QUESTER'S
    (2026-12-01). The hunt walks one quester to the elite and no group ever
    follows it (classquest.solo_fields keeps the elites of such a quest as its
    only fields). On the dev realm 66 of the 2830 quests the questers may take
    are met only at elites; one of them has ever been rewarded, to a single
    character. Mor'Ladim (quest 228, Duskwood, elite 30) was rewarded to nobody
    while 619 characters finished the quest before it, and four questers each
    abandoned it. A quester that outlevels the quest by the solo gap
    (classquest.outlevels_for_solo, #1094) takes it as before."""
    return classquest.elite_only(quest) and not classquest.outlevels_for_solo(
        member, quest
    )


def _before_met(member, signed) -> bool:
    """A quest before this one is met: rewarded (positive), or held or
    rewarded (negative: GetQuestStatus is not NONE)."""
    if signed > 0:
        return signed in member.quests_done
    return -signed in member.quest_log or -signed in member.quests_done


def _chain_closed(member, facts: Facts) -> bool:
    """The quest its RewardNextQuest names is held or rewarded, or a quest
    whose RewardNextQuest names it is held."""
    nxt = facts.chain_next
    if nxt and (nxt in member.quest_log or nxt in member.quests_done):
        return True
    return any(q in member.quest_log for q in facts.chain_before)


def _breadcrumb_closed(member, facts: Facts) -> bool:
    """A breadcrumb whose target is held or rewarded, or a target while one of
    its breadcrumbs is held."""
    target = facts.breadcrumb_for
    if target and (target in member.quest_log or target in member.quests_done):
        return True
    return any(q in member.quest_log for q in facts.breadcrumbs)


def _reputation_ok(member, facts: Facts) -> bool:
    """The stored standing meets RequiredMinRepValue and is under
    RequiredMaxRepValue. Unread reputation is not judged. The stored standing
    leaves out the faction's base reputation (ReputationMgr adds it): 0 for
    most factions these gates name (Warsong Outriders, Silverwing Sentinels,
    Argent Dawn), and below 0 for a few, where this check is looser than the
    world's and the take is refused as before."""
    if member.reputation is None:
        return True
    if facts.min_rep and member.reputation.get(facts.min_rep[0], 0) < facts.min_rep[1]:
        return False
    return not (
        facts.max_rep and member.reputation.get(facts.max_rep[0], 0) >= facts.max_rep[1]
    )


def _completion_rep_blocked(member, facts: Facts) -> bool:
    """True when a completion-gate faction requirement stands unmet:
    RequiredFactionId1/Value1 or RequiredFactionId2/Value2 from quest_template.
    member.reputation holds raw standing (not rank), the same scale as
    RequiredFactionValue1/2."""
    return any(
        member.reputation.get(f, 0) < v
        for f, v in filter(None, (facts.completion_rep1, facts.completion_rep2))
    )


def in_reach(cat: Catalogue, member, zone, broken=frozenset()) -> list:
    """The quest ids of `zone` the quester may take now, in id order."""
    return [
        qid
        for qid, facts in sorted(cat.facts.items())
        if facts.zone == int(zone) and open_to(cat, member, qid, broken)
    ]


def _working(
    cat: Catalogue,
    member,
    last_quest=0,
    left=frozenset(),
    object_left=frozenset(),
    idle=frozenset(),
    gone=None,
    last_refused=False,
) -> set:
    """The quests whose stall clock runs now: the quest the quester's last move
    was for, and each quest of its log of the zone it stands in that it has
    no objective spawn to hunt (`_unhuntable`).

    A QUEST WAITING ITS TURN WAS DROPPED AS STALLED (2026-11-02). A quester
    takes every quest in reach first and then hunts them one at a time, the
    nearest spawn first (`next_move`). The clock ran for every quest of the
    zone, so while it hunted one, each of the others reached two hours of play
    with nothing moved, was dropped and was filed as broken: Westfall Stew,
    Bounty on Murlocs, Red Linen Goods, The Night Watch, Kobold Candles and
    a dozen more in one day, each one a quest no quester had yet gone after.
    A quest it could hunt waits its turn; one it cannot hunt has nothing to
    wait for, so its clock still runs and a quest nobody can work still
    stalls (STALLED_UNSOURCED). The last move's quest runs its clock too,
    unless it is only waiting for the quester's levels (`_awaiting_levels`).

    A REFUSED ROAD IS A WAIT, NOT A STALL. A spawn whose walk was refused for
    the way to it (`left_spawns`) still stands in the world, so only the
    `gone` spawns are taken from the zone's quests when the clock asks whether
    anyone could hunt them; the last move's quest runs no clock while
    `last_refused` (`walk_refused`): its walk never set out. `gone` None
    reads `left` as before."""
    absent = left if gone is None else gone
    out = {
        qid
        for qid in member.quest_log
        if (
            cat.facts.get(qid) is not None
            and cat.facts[qid].zone == member.zone
            and _unhuntable(cat, member, qid, absent, object_left, idle)
        )
    }
    if (
        last_quest
        and not last_refused
        and int(last_quest) in member.quest_log
        and not _awaiting_levels(cat, member, int(last_quest), left, object_left, idle)
    ):
        out.add(int(last_quest))
    return out


def _unhuntable(
    cat: Catalogue,
    member,
    qid,
    left=frozenset(),
    object_left=frozenset(),
    idle=frozenset(),
) -> bool:
    """True when the quester has no objective spawn of this quest to hunt
    (`_hunt`'s own choice: a solo field within its level, on its map, not one
    it leaves for now, or on a map `_hunt` crosses to: the other classic
    continent, or the starting isles its side's boat reaches, which
    classquest.cross_map knows and far_map does not), chest to open, or
    required gameobject objective to use.

    A quest whose objective spawns stand on the quester's map but every one
    over its level is not unhuntable: it waits for the quester's levels, so
    its clock waits too. A quester may take a quest levelroute.ABOVE levels
    over itself, and quest 25 (Stonetalon Standstill), taken three levels
    under it, was dropped as stalled by five questers (#1728). Only the spawns
    of the objectives still short count (`_short_entries`): the droppers of an
    ingredient already gathered are never hunted, so they do not hold the clock."""
    quest = cat.quest(qid)
    if quest is None:
        return True
    if _nearest_chest(member, qid, quest, object_left) is not None:
        return False
    if _nearest_gameobject_use(member, qid, quest, object_left) is not None:
        return False
    # An exploration quest with a trigger to walk into has somewhere to go: it
    # waits its turn like a hunt, and its clock runs while it is walked (#4388).
    if _explore_spot(member, quest, cat.facts[qid], left) is not None:
        return False
    solo = _solo_targets(member, qid, quest, idle)
    fields = classquest.within_level(member, solo)
    if _nearest(member, fields, left) is not None:
        return False
    if _nearest(member, _over_level(solo, fields), left) is not None:
        return False
    if member.placed:
        routable = tuple(s for s in fields if s.guid not in left)
        routable += _unused_use_spots(member, qid, quest, object_left)
        return classquest.cross_map(member, routable) < 0
    return True


def _solo_targets(member, qid: int, quest: classquest.Quest, idle) -> tuple:
    """The solo objective spawns that serve a short objective of the quest and
    whose entry is not left idle, before the quester's level is applied."""
    targets = _short_entries(member, qid, quest)
    return tuple(
        s
        for s in classquest.solo_fields(quest)
        if s.entry in targets and s.entry not in idle
    )


def _awaiting_levels(cat, member, qid, left, object_left, idle) -> bool:
    """True when the quest has no short objective the quester may hunt at its
    level, but one that stands on its map just over it: the quest waits for
    the quester's levels, so no clock runs for it (`_unhuntable`)."""
    quest = cat.quest(qid)
    if quest is None or _nearest_chest(member, qid, quest, object_left) is not None:
        return False
    solo = _solo_targets(member, qid, quest, idle)
    fields = classquest.within_level(member, solo)
    if _nearest(member, fields, left) is not None:
        return False
    return _nearest(member, _over_level(solo, fields), left) is not None


def _over_level(spawns, within) -> tuple:
    """The spawns of `spawns` that classquest.within_level left out of
    `within`: the ones too far over the quester's level to hunt yet."""
    kept = {s.guid for s in within}
    return tuple(s for s in spawns if s.guid not in kept)


def _chested(quest) -> bool:
    """True when a spawned chest holds an item the quest asks for."""
    return any(
        u.verb == classquest.USE_OBJECT and u.item and u.spots for u in quest.uses
    )


def _spawned_use(quest) -> bool:
    """True when a spawned use makes or supplies an item a quester can work."""
    return any(
        use.spots
        and (
            use.verb == classquest.USE_HERE
            or (use.verb == classquest.USE_OBJECT and use.item)
        )
        for use in quest.uses
    )


def _unfinished_item_objectives(member, qid: int, quest) -> tuple:
    """The required items the quester still lacks for `qid`."""
    progress = member.quest_item_objectives.get(qid, {})
    return tuple(
        item for item, count in quest.items if int(progress.get(item, 0)) < count
    )


def _has_non_chest_item_source(quest, item) -> bool:
    """Whether a required item can drop, is supplied, or has another use."""
    return (
        item in quest.droppable
        or item in quest.provided
        or item in quest.held
        or any(
            use.item == item and use.verb != classquest.USE_OBJECT for use in quest.uses
        )
    )


def _item_chests_are_off_route_instances(member, quest, item) -> bool:
    """Whether every chest for `item` is on an instance map outside this route."""
    spots = tuple(
        spot
        for use in quest.uses
        if use.verb == classquest.USE_OBJECT and use.item == item
        for spot in use.spots
    )
    return bool(spots) and all(
        int(spot.map_id) in classic.CLASSIC_INSTANCE_MAPS
        and (member.map_id is None or int(spot.map_id) != int(member.map_id))
        for spot in spots
    )


def _only_instance_chest_source(member, qid: int, quest) -> bool:
    """Whether each unfinished item objective has chest spawns only in classic
    instance maps outside the quester's routes."""
    if quest.kills or quest.objects or quest.fields or not quest.items:
        return False
    missing = _unfinished_item_objectives(member, qid, quest)
    return bool(missing) and all(
        not _has_non_chest_item_source(quest, item)
        and _item_chests_are_off_route_instances(member, quest, item)
        for item in missing
    )


def explain_instance_stalls(cat, member, held) -> dict:
    """Replace held generic stall reasons when the catalogue proves their only
    unfinished item sources are chests inside classic instances."""
    out = dict(held or {})
    for qid, reason in out.items():
        quest = cat.quest(qid)
        if (
            quest
            and questledger.is_stall(reason)
            and _only_instance_chest_source(member, qid, quest)
        ):
            out[qid] = STALLED_INSTANCE_CHEST
    return out


def chest_spots(member, qid: int, quest: classquest.Quest) -> tuple:
    """(Use, gameobject spawn) of every chest that holds an item of the quest the
    quester has not yet got in full: its own counter for that item is short.

    AN ITEM ONLY A CHEST HOLDS WAS NEVER WORKED (2026-11-15). Furlbrow's Pocket
    Watch (quest 64) is looted from a wardrobe, the Hinterlands Honey Ripple (77)
    from a supply crate and each Fragment of Uncovering the Past (299) from a
    buried relic: no creature drops any of them, so the quest had no objective
    spawn to hunt and every quester that took one stood still for two hours and
    filed it broken. The class quests already click a chest for such an item
    (`use-gameobject`, classquest.USE_OBJECT); the questers now do the same."""
    progress = member.quest_item_objectives.get(qid, {})
    wanted = dict(quest.items)
    out = []
    for use in quest.uses:
        if use.verb != classquest.USE_OBJECT or not use.item:
            continue
        if int(progress.get(use.item, 0)) >= wanted.get(use.item, use.count):
            continue
        out.extend((use, _object_spawn(s)) for s in use.spots)
    return tuple(out)


def _object_spawn(spot) -> ObjectSpawn:
    return (
        spot
        if isinstance(spot, ObjectSpawn)
        else ObjectSpawn(
            **{f.name: getattr(spot, f.name) for f in dataclass_fields(spot)}
        )
    )


def _nearest_chest(member, qid, quest, object_left=frozenset()):
    """(Use, spawn) of the nearest chest the quester can walk to, or None."""
    here = [
        (use, spot)
        for use, spot in chest_spots(member, qid, quest)
        if spot.guid not in object_left
        and member.placed
        and int(spot.map_id) == int(member.map_id)
        and not on_other_sides_ground(member, spot)
    ]
    if not here:
        return None
    return min(here, key=lambda o: (_yards(member, o[1]), o[1].guid))


def _nearest_gameobject_use(member, qid, quest, object_left=frozenset()):
    """(Use, spawn) of the nearest gameobject objective the quester can use,
    or None. A gameobject objective (USE_OBJECT with item 0, such as the
    Cache of Explosives) is worked by walking to its spawn and using it, not
    by hunting a creature or opening a chest."""
    progress = member.quest_objectives.get(qid, {})
    here = []
    for use in quest.uses:
        if use.verb != classquest.USE_OBJECT or use.item != 0 or use.summons:
            continue
        if all(int(progress.get(entry, 0)) >= use.count for entry in use.targets):
            continue
        for spot in use.spots:
            if (
                spot.guid not in object_left
                and member.placed
                and int(spot.map_id) == int(member.map_id)
                and not on_other_sides_ground(member, spot)
            ):
                here.append((use, _object_spawn(spot)))
    if not here:
        return None
    return min(here, key=lambda o: (_yards(member, o[1]), o[1].guid))


def _unused_use_spots(member, qid, quest, object_left=frozenset()) -> tuple:
    """The spawns of the gameobject objectives the quester still has to use, on
    any map, that a crossing to them is priced on (`_hunt`, `_unhuntable`). An
    objective it has counted enough of, and a spawn it leaves for now, are not
    among them. A quest whose only objectives are gameobjects on the other
    continent was never crossed to (quest 900, #3952).

    A CHEST THAT HOLDS AN ITEM IS CROSSED TO TOO (#2553). `chest_spots` is
    the chests on the quester's own map; a quest whose only source is a chest
    on the other continent (quest 77's supply crates, in The Hinterlands) was
    never crossed to, so Gorvash held it in Winterspring for good. The chests
    of an item the quester is still short of count here as well."""
    progress = member.quest_objectives.get(qid, {})
    spots = [
        spot
        for _use, spot in chest_spots(member, qid, quest)
        if spot.guid not in object_left
    ]
    for use in quest.uses:
        if use.verb != classquest.USE_OBJECT or use.item != 0 or use.summons:
            continue
        if all(int(progress.get(entry, 0)) >= use.count for entry in use.targets):
            continue
        spots.extend(spot for spot in use.spots if spot.guid not in object_left)
    return tuple(spots)


def _fields_gone(quest, gone) -> bool:
    """Every spawn of the objective was refused as not in the world."""
    return bool(quest.fields) and all(s.guid in gone for s in quest.fields)


def _ender_missing(quest, facts: Facts, gone, object_gone=frozenset()) -> str:
    """Why there is nothing to hand the quest in to, "" when there is: no
    named creature is spawned and no named gameobject is either (or every
    spawn of them was refused as gone). A quest only a gameobject takes is
    missing its object, not its NPC (#1594)."""
    if _ender_spots(quest, facts, gone, object_gone):
        return ""
    if not facts.ender_npcs and not facts.ender_objects:
        return NO_TURN_IN_NAMED
    if facts.ender_objects and not facts.ender_npcs:
        return OBJECT_ENDER_MISSING
    return ENDER_MISSING


def _ender_spots(quest, facts, gone=frozenset(), object_gone=frozenset()) -> tuple:
    """Every spawn the quest is handed in at: its creature enders' not in
    `gone` and, after them, its gameobject enders' (ObjectSpawn) not in
    `object_gone`. Each kind is weighed against its own spawn ids."""
    objects = facts.object_enders if facts is not None else ()
    enders = tuple(s for s in quest.enders if s.guid not in gone)
    # An ender with no spawn that a gameobject summons (#3611) is handed in at
    # that object, once no spawned ender is left.
    summoned = facts.summoned_enders if facts is not None and not quest.enders else ()
    return (
        enders
        + tuple(s for s in objects if s.guid not in object_gone)
        + tuple(s for s in summoned if s.guid not in object_gone)
    )


def failures(
    cat: Catalogue, member, clock, now, tried=(), last_quest=0, crossings=()
) -> list:
    """Broken rows for the quests the quester holds that cannot be finished:
    a stall of STALL_SECONDS of play, a turn-in NPC or an objective the world
    does not hold, or a take or a hand-in the world keeps refusing. The clock
    is told every quest in the log, so it must be asked once a pass.
    `crossings` names a refused route when its map holds the remaining
    objective fields."""
    gone = gone_spawns(member.name, tried)
    object_gone = gone_spawns(member.name, tried, OBJECT_KIND)
    refused = refusals(member.name, tried, member.free_slots)
    final = cannot_turn_in(member.name, tried)
    working = _working(
        cat,
        member,
        last_quest,
        left_spawns(member.name, tried),
        object_spawns_left(cat, member.name, tried),
        fruitless_entries(member.name, tried),
        gone=gone,
        last_refused=walk_refused(member.name, tried),
    )
    # A quester whose hunts are refused for bag room is not working a quest:
    # its clock waits for the sale (`needs_sale`).
    playing = bool(member.online and member.alive) and not bags_full_hunt(
        member.name, tried, member.free_slots
    )
    out = []
    for qid in sorted(member.quest_log):
        status = int(member.quest_log[qid])
        prog = int(member.quest_progress.get(qid, 0))
        value = (status, prog)
        played = clock.observe(member.name, qid, value, now, playing and qid in working)
        quest, facts = cat.quest(qid), cat.facts.get(qid)
        if quest is None or facts is None:
            continue
        # The core cannot award a second unique item. This is an inventory
        # hold, not evidence that the quest or its ender is broken.
        if qid in member.owned_unique_rewards and (
            _quest_complete(quest, status, prog)
            or (classhunt.wanted(quest) == 0 and not quest.objects and not quest.uses)
        ):
            continue
        reason = _broken_reason(
            quest,
            facts,
            status,
            played,
            gone,
            refused,
            final,
            object_gone,
            prog,
            _vendor_item(quest, member.quest_item_objectives.get(qid, {})),
            member,
        )
        if questledger.is_stall(reason) and _only_instance_chest_source(
            member, qid, quest
        ):
            reason = STALLED_INSTANCE_CHEST
        if questledger.is_stall(reason):
            fields = _held_objective_fields(member, qid, quest)
            destination = classquest.cross_map(member, fields)
            wall = guildjobs.class_walls(member.name, crossings).get(destination)
            if wall:
                reason = questledger.add_detail(
                    reason, questledger.BrokenKind.STALLED_BLOCKED_ROUTE, wall
                )
        if reason:
            out.append(Broken(member.name, qid, quest.title, reason, held=True))
    clock.forget(member.name, member.quest_log)
    return out


def _off_home(quest, facts: Facts) -> list:
    """(creature entry, spawn count) of each objective creature with spawns,
    none of them on the map the quest is given on (Facts.home_map)."""
    if facts.home_map < 0:
        return []
    out = []
    for entry, _n in quest.kills:
        spawns = [s for s in quest.fields if s.entry == entry]
        if spawns and not any(int(s.map_id) == facts.home_map for s in spawns):
            out.append((entry, len(spawns)))
    return out


def _failed_reason(quest, facts: Facts) -> str:
    """Keep the game's FAILED status and add facts the world rows support.

    Name objective creatures that only spawn off-map, or explain when the rows
    provide no required objective or supported use for a quester to work.
    """
    notes = [OFF_HOME_MAP % (entry, n) for entry, n in _off_home(quest, facts)]
    if classhunt.wanted(quest) == 0 and not quest.uses and not quest.objects:
        notes.append(AREA_TRIGGER if facts.exploration else NO_OBJECTIVES)
    if not notes:
        return questledger.format_reason(questledger.BrokenKind.FAILED)
    return questledger.format_reason(
        questledger.BrokenKind.FAILED_EXPLAINED, "; ".join(notes)
    )


def _broken_reason(
    quest,
    facts: Facts,
    status,
    played,
    gone,
    refused,
    final=None,
    object_gone=frozenset(),
    progress=0,
    vendor_item=0,
    member=None,
) -> str:
    """Why a quest the quester holds is broken, "" when it is not (yet). A
    complete quest's objectives cannot move, so stillness never stalls it:
    it is due a turn-in, not a drop (#1085)."""
    if status == STATUS_FAILED:
        return _failed_reason(quest, facts)
    if quest.id in (35, 109):
        return UNSUPPORTED_OBJECTIVE
    if quest.id == 93 and status == STATUS_INCOMPLETE and (2683, 6) in quest.items:
        return CRAFTED_CRAB_CAKES
    if quest.id == 90 and status == STATUS_INCOMPLETE and (1017, 10) in quest.items:
        return SEASONED_WOLF_KABOBS
    if quest.id == 62 and status == STATUS_INCOMPLETE and played >= STALL_SECONDS:
        return FARGODEEP_EXPLORATION
    if quest.id == 127 and status == STATUS_INCOMPLETE and played >= STALL_SECONDS:
        return SELLING_FISH
    if quest.id == 122 and status == STATUS_INCOMPLETE and played >= STALL_SECONDS:
        return UNDERBELLY_SCALES
    if (
        quest.id == 132
        and status == STATUS_INCOMPLETE
        and (1327, 1) in quest.items
        and played >= STALL_SECONDS
    ):
        return DEFIAS_BROTHERHOOD
    if (
        quest.id == 149
        and status == STATUS_INCOMPLETE
        and (1453, 1) in quest.items
        and played >= STALL_SECONDS
    ):
        return GHOST_HAIR_THREAD
    if (
        quest.id == 348
        and status == STATUS_INCOMPLETE
        and (2797, 1) in quest.items
        and played >= STALL_SECONDS
    ):
        return HEART_OF_MOKK
    if (
        quest.id == 338
        and status == STATUS_INCOMPLETE
        and (2756, 1) in quest.items
        and played >= STALL_SECONDS
    ):
        return GREEN_HILLS_CHAPTERS
    if (
        quest.id == 288
        and status == STATUS_INCOMPLETE
        and (2594, 1) in quest.items
        and played >= STALL_SECONDS
    ):
        return FLAGON_OF_MEAD
    if (
        quest.id == 718
        and status == STATUS_INCOMPLETE
        and (4629, 1) in quest.items
        and played >= STALL_SECONDS
    ):
        return (
            "Mirages (quest 718) requires Supply Crate (item 4629), which only "
            "gameobject 2867 holds; that chest has no spawns in the world"
        )
    missing = _ender_missing(quest, facts, gone, object_gone)
    # An incomplete quest one of whose enders is an object with no static
    # spawn is not judged on its ender: a script or an event summons that
    # object, so the quest is worked, and only a stall breaks it (#1606).
    complete = _quest_complete(quest, status, progress)
    if missing and not (not complete and facts.object_unspawned):
        return missing
    if not complete and _fields_gone(quest, gone):
        return SOURCE_MISSING
    if quest.id in (final or {}):
        return questledger.format_reason(
            questledger.BrokenKind.CANNOT_TURN_IN, final[quest.id]
        )
    count, words = refused.get(("turnin", quest.id), (0, ""))
    if count >= FAILS_BEFORE_BROKEN:
        return questledger.format_reason(questledger.BrokenKind.REFUSED_TURN_IN, words)
    if (
        status == STATUS_INCOMPLETE
        and played >= STALL_SECONDS
        and classhunt.wanted(quest) == 0
        and not quest.objects
    ):
        if facts.scripted_event:
            return SCRIPTED_EVENT
        # A quest whose only gate is a completion faction requirement is not
        # objective-free: its world rows name a reputation objective (#4378).
        # member.reputation holds raw standing (not rank), the same scale as
        # RequiredFactionValue1/2. Unmet standing is REP_GATE; met standing
        # leaves only this quester's own stall. Unknown standing is not
        # judged and falls through to the normal verdict.
        if (
            member is not None
            and member.reputation is not None
            and (facts.completion_rep1 or facts.completion_rep2)
        ):
            return REP_GATE if _completion_rep_blocked(member, facts) else STALLED
        return AREA_TRIGGER if _trigger_quest(quest, facts) else NO_OBJECTIVES
    if played < STALL_SECONDS or complete:
        return ""
    # A creature or item-producing use is a source: its quest is worked, not unsourced.
    # A vendor-only item is unsourced whatever the quest's other objectives are.
    unsourced = bool(vendor_item) or (
        (quest.kills or quest.items) and not quest.fields and not _spawned_use(quest)
    )
    if vendor_item:
        return questledger.format_reason(
            questledger.BrokenKind.STALLED_UNSOURCED_ITEM, vendor_item
        )
    if not unsourced and classquest.elite_only(quest):
        return STALLED_GROUP_ONLY
    return STALLED_UNSOURCED if unsourced else STALLED


def _vendor_item(quest, item_progress) -> int:
    """The first required item no source supplies that the quester's counters
    show it lacks, 0 when none. An item use may credit the objective, so a
    quest that uses an item on a creature is not judged here (`_unmet`)."""
    if any(u.verb == classquest.USE_ITEM for u in quest.uses):
        return 0
    rewarded = {item for item, _src in quest.rewarded_by}
    for item, count in classquest.unsourced_items(quest):
        if item not in rewarded and item_progress.get(item, 0) < count:
            return item
    return 0


def _reward_unearned(member, quest) -> bool:
    """True when a required item only another quest's reward hands over
    (Quest.rewarded_by) comes from a quest the quester has not been rewarded:
    the take waits for that reward (#3469)."""
    sources: dict = {}
    for item, src in quest.rewarded_by:
        sources.setdefault(item, set()).add(src)
    return any(
        item in sources and not sources[item] & member.quests_done
        for item, _n in classquest.unsourced_items(quest)
    )


def _trigger_quest(quest, facts) -> bool:
    """Whether the quest has a trigger and no counters or supported uses."""
    return facts.exploration and classhunt.wanted(quest) == 0 and not quest.uses


def _explore_spot(member, quest, facts, left=frozenset()):
    """The spawn inside the quest's trigger nearest the quester on its map, or
    None when the quest is no exploration a quester can walk or it is not here."""
    if not _explorable(quest, facts):
        return None
    return _nearest(member, facts.trigger_spots, left)


def _explorable(quest, facts) -> bool:
    """Whether the quest is only an area trigger and a quester can walk into it:
    a spawn stands inside the trigger on the quest's map, and the module credits
    a roster character that stands there (#4388, wow-overseer#3205)."""
    return _trigger_quest(quest, facts) and bool(facts.trigger_spots)


def _trigger_only(quest, facts) -> bool:
    """Whether the quest has a trigger and no counters or supported uses, and
    no way for a quester to walk into the trigger: it is skipped at take time."""
    return _trigger_quest(quest, facts) and not facts.trigger_spots


def _giver_failure(
    cat: Catalogue, member, qid, gone, refused, giver_refused=None, dead=None
):
    """A ledger reason for skipping a quest in reach, or "" to leave it unrecorded.

    A giver on another map or a quest started by an object or item may be
    out of reach for the current take verb without warranting a ledger entry.
    """
    quest, facts = cat.quest(qid), cat.facts[qid]
    if facts.scripted_event:
        return SCRIPTED_EVENT
    if _trigger_only(quest, facts):
        return AREA_TRIGGER
    if int(qid) in (35, 109):
        return UNSUPPORTED_OBJECTIVE
    vendor = _vendor_item(quest, member.quest_item_objectives.get(qid, {}))
    if vendor:
        return questledger.format_reason(questledger.BrokenKind.UNSOURCED_ITEM, vendor)
    count, words = refused.get(("take", qid), (0, ""))
    slow = classquest.giver_wait(quest)
    if slow:
        # Only the reach refusal waits for a possible respawn (#3906).
        # Other refusals at the same quest still count.
        count = max(0, count - giver_refused.get(qid, (0, None))[0])
    elif dead:
        # A reach refusal the take's own result answered with no living giver
        # at all, behind an arrived walk, waits for the respawn too (#4627):
        # the ask found the spawn dead, and the world brings it back. Other
        # refusals at the same quest still count.
        count = max(0, count - dead.get(qid, (0, None))[0])
    if (
        not any(kind != "creature" for kind, _entry in quest.other_starts)
        and facts.giver_named
        and not [s for s in quest.starters if s.guid not in gone]
        and not facts.summoned_starters
    ):
        # A giver with no spawn in the world is a fact about the quest, said
        # plainly, ahead of any verdict a day's refusals at its stand would
        # write (#4627). A quest an object or item also starts is left to the
        # paths below: its starts are not the creature's spawns alone.
        return GIVER_MISSING
    if count >= FAILS_BEFORE_BROKEN:
        return questledger.format_reason(questledger.BrokenKind.REFUSED_TAKE, words)
    if any(kind != "creature" for kind, _entry in quest.other_starts):
        return ""
    return ""


@dataclass(frozen=True)
class Plan:
    """One quester's pass: its move (None for none), the quests it found broken,
    and a line saying what it does or why it waits."""

    name: str
    move: classquest.Move | None = None
    broken: tuple = ()
    line: str = ""
    # The island boat step that takes the place of the move's walk when its
    # spot is across the island's shore (guildjobs.island_boat_step, #2194).
    boat: object = None


def _move(kind, member, quest, spot, said, to_map=-1) -> classquest.Move:
    return classquest.Move(
        kind,
        quest.id,
        quest.klass,
        spot,
        said,
        "",
        "quester",
        title=quest.title,
        to_map=to_map,
    )


def _giver_to_go_to(
    cat: Catalogue, member, quest_id, gone=frozenset(), unsailed=frozenset()
) -> bool:
    """Whether a creature that gives the quest stands where the quester can go
    and take it: on the quester's own map or on a classic continent it can
    cross to and has not just failed to cross to (`unsailed`), and not one it
    leaves for now (`left_spawns`). A quest only an item or a gameobject starts
    has none: no verb takes it, so it is no reason to go to its zone."""
    here = int(member.map_id) if member.placed else None
    return any(
        s.guid not in gone
        and (
            int(s.map_id) == here
            or (
                int(s.map_id) in classquest.CONTINENTS and int(s.map_id) not in unsailed
            )
        )
        for s in friendly_starters(cat, member, cat.quest(quest_id))
    )


def failed_crossings(name, crossings, no_boat=False, waits=None) -> frozenset:
    """The maps the quester is not sent across to for now: each map the module
    refused for good (guildjobs.class_walls, classquest.CROSS_WALL_MINUTES),
    and the map of its newest crossing row when the module refused that row
    and the crossing clock still holds it (guildjobs.crossing_cooling,
    classquest.CROSS_RETRY_MINUTES or CROSS_COOLDOWN_MINUTES). A crossing
    still under way refused nothing and is not one of these.

    A FAILED CROSSING CHOSE THE SAME ZONE AGAIN (2026-10-19). Alliance
    questers of 15 and 16 in Dun Morogh had one quest left in reach in
    Durotar, and its band was the lowest, so `next_zone` chose Durotar every
    pass. The module's walk to the berth gave up on the ground, the crossing
    clock held the quester where it stood ("waits on its last crossing"), and
    when the clock lapsed it chose Durotar and failed again, for hours. While
    the crossing is held, the quester goes on to the best zone it can reach
    without it, and only with none is it held as before. With no crossing free
    on the realm (`no_boat`) that is every map but the quester's own. `waits` is
    the line of each crossing of its own that waits after it ran out of time, by
    command (crosshold.py): the map of each is left too."""
    if no_boat:
        return frozenset({*classquest.CONTINENTS, classquest.ISLE_MAP})
    out = set(guildjobs.class_walls(name, crossings))
    out |= {
        to_map
        for to_map in (*classquest.CONTINENTS, classquest.ISLE_MAP)
        if classquest.cross_command(to_map) in (waits or ())
    }
    rows = [
        r
        for r in crossings or ()
        if r.name == name and r.action in guildjobs.CROSS_ACTIONS
    ]
    if rows and guildjobs.crossing_cooling(name, crossings):
        newest = min(rows, key=lambda r: int(r.age_minutes))
        if newest.refusal and (newest.dest or classquest.is_cross_row(newest.command)):
            out.add(int(newest.dest))
    return frozenset(out)


def next_zone(
    cat: Catalogue,
    member,
    broken=frozenset(),
    gone=frozenset(),
    unsailed=frozenset(),
    avoid=frozenset(),
):
    """(zone, its open quest ids) of the zone the quester goes to next, or
    (0, []) when no zone holds a quest in reach for it: the lowest band of
    its side among those zones, the most quests first on a tie. A quest counts
    when it has no scripted-event or trigger-only gate and the quester can go
    to its giver:
    a zone whose open quests an item or a gameobject starts, or whose givers
    are all gone or left, is passed over, not chosen and then found to have no
    way there, pass after pass. A giver on a continent in `unsailed` (the maps
    its last crossings failed to reach for now, `failed_crossings`) counts only
    when it stands on the quester's own map.

    A zone holding a quest near the quester's level (no more than
    levelroute.GREEN_BELOW under it) comes before a zone of grey leftovers,
    whatever their bands (#1998: Velo at 31 was sent to a level 1 quest in
    Durotar, and Morwick at 29 to a level 18 one in Redridge, because the
    lowest band always came first). A quest more than WORTH_BELOW under the
    quester is in no zone's count (`under_worth`), so the grey leftovers left
    are the elite-only quests it outlevels by the solo gap."""
    bands = cat.bands.get(side_of(member.race), {})
    floor = int(member.level) - levelroute.GREEN_BELOW
    best = None
    avoided = {int(z) for z in avoid or ()}
    for zone in sorted({f.zone for f in cat.facts.values()} - {member.zone} - avoided):
        opens = [
            qid
            for qid in in_reach(cat, member, zone, broken)
            if not cat.facts[qid].scripted_event
            and not _trigger_only(cat.quest(qid), cat.facts[qid])
            and _giver_to_go_to(cat, member, qid, gone, unsailed)
        ]
        if not opens:
            continue
        band = bands.get(zone, (0, 0, 0))
        grey = all(cat.facts[qid].level < floor for qid in opens)
        key = (grey, int(band[0]), -len(opens), zone)
        if best is None or key < best[0]:
            best = (key, zone, opens)
    return (best[1], best[2]) if best else (0, [])


def _travel(
    cat: Catalogue, member, broken, gone, unsailed=frozenset(), avoid=frozenset()
):
    """The move that takes the quester to the next zone: the take of that
    zone's nearest quest on its map, or a crossing to the continent the zone's
    quests are on; (None, why) when there is no zone to go to. A zone across
    a crossing that just failed (`unsailed`) is passed over while another zone
    is left; with none, the zone is chosen as before and its crossing waits
    on the crossing clock (`crossing_held`). A zone in `avoid` (a death loop's
    zone, deathloop.avoided_zones) is never the next zone."""
    zone, opens = next_zone(cat, member, broken, gone, unsailed, avoid)
    if not zone and unsailed:
        zone, opens = next_zone(cat, member, broken, gone, avoid=avoid)
    if not zone:
        return None, "%s has no quest in reach in any zone" % member.name
    name = levelroute.zone_name(zone)
    options = []
    for qid in opens:
        quest = cat.quest(qid)
        spot = _nearest(member, friendly_starters(cat, member, quest), gone)
        if spot is not None:
            options.append((_yards(member, spot), qid, quest, spot))
    if options:
        _d, _q, quest, spot = min(options, key=lambda o: (o[0], o[1]))
        said = (
            "%s has nothing left in reach here and goes on to %s: walks to %s and takes %s"
            % (member.name, name, spot.name or "its giver", quest.title)
        )
        return _move(classquest.TAKE, member, quest, spot, said), ""
    maps = sorted(
        {
            int(s.map_id)
            for qid in opens
            for s in friendly_starters(cat, member, cat.quest(qid))
            if int(s.map_id) in classquest.CONTINENTS and s.guid not in gone
        }
    )
    if maps and member.placed and int(member.map_id) not in maps:
        quest = cat.quest(opens[0])
        said = "%s crosses to %s for %s" % (
            member.name,
            classquest.CONTINENTS[maps[0]],
            name,
        )
        return _move(classquest.CROSS, member, quest, None, said, to_map=maps[0]), ""
    return None, "%s would go on to %s and has no way there from where it stands" % (
        member.name,
        name,
    )


def next_move(
    cat: Catalogue,
    member,
    broken=frozenset(),
    found=(),
    tried=(),
    crossings=(),
    avoid=frozenset(),
    clock=None,
    aim=0,
    no_boat=False,
    waits=None,
):
    """(move or None, why there is none, quests found broken that it never
    held): the quester's next move toward every quest in reach.

    `broken` is the quest ids already found broken for this quester, `found`
    this pass's Broken rows for the quests it holds (`failures`), `crossings`
    the realm's recent crossing rows (`failed_crossings`), and `avoid` the
    zones a death loop leaves alone (deathloop.avoided_zones): no quest of an
    avoided zone is taken or hunted, and the zone is not the next one.
    `clock` is the stall clock: a held quest still at half the stall horizon
    (`TURN_WAIT_SECONDS`) gets its turn before more takes are queued. `aim`
    is the roster's drive_quest for this quester: an aim on a held incomplete
    quest is worked before nearer work (#3560), and an aim on anything else
    is left to the ordinary order."""
    aim = int(aim or 0)
    avoid = {int(z) for z in avoid or ()}
    left = left_spawns(member.name, tried)
    idle = fruitless_entries(member.name, tried)
    # Quests the module told this quester are complete: due a turn-in, never
    # a drop, even when their log row still says otherwise (#1085).
    complete = _module_complete(member.name, tried)
    # The quests its log holds complete. The module refuses to abandon any of
    # them ("it is complete; hand it in"), so none is ever dropped, whatever
    # broke it: a stall the ledger kept from before #1085, a turn-in NPC that
    # is not there, a hand-in the world keeps refusing (#1085).
    logged_complete = {
        qid
        for qid, status in member.quest_log.items()
        if _quest_complete(cat.quest(qid), status, member.quest_progress.get(qid, 0))
    }
    # 1. A broken quest it holds is dropped, but never one it only waits to
    # hand in: an owned unique reward is a hold on the turn-in, not a fault.
    keep = complete | logged_complete | set(member.owned_unique_rewards)
    move = _drop(cat, member, broken, found, keep)
    if move is not None:
        return move, "", []
    skip = set(broken) | {b.quest for b in found}
    if avoid:
        skip |= {
            qid
            for qid in member.quest_log
            if qid in cat.facts and int(cat.facts[qid].zone) in avoid
        }
    # A take just refused for bag room waits on the sale (#1992). A take
    # refused at a slow-respawn giver waits for the respawn (#3906); one
    # refused at a dead giver waits it too (#4627), and a quest whose dead
    # asks filled the day rests until they roll out of the window.
    giver_waits = take_held(member.name, tried, cat)
    rests = giver_rests(member.name, tried, cat)
    take_skip = skip | bag_room_refused(member.name, tried) | giver_waits | rests
    # 2. A complete quest, the nearest turn-in NPC first. One only the ledger
    # holds broken is still handed in; one whose turn-in NPC this pass found
    # missing is left, and so is one whose hand-in the world keeps refusing,
    # until its hold is over (`turn_in_held`), the module-complete ones too.
    hand_skip = (
        turn_in_held(member.name, tried, member.free_slots)
        | set(member.owned_unique_rewards)
        | {b.quest for b in found if b.reason in (ENDER_MISSING, OBJECT_ENDER_MISSING)}
    )
    object_left = object_spawns_left(cat, member.name, tried)
    move = _hand_in(cat, member, hand_skip, left, complete, object_left)
    if move is not None:
        return move, "", []
    # 2b. A follow escort it holds, before any take: its timer runs from the
    # take, and the follower completes it only by the ender (#3955).
    move = _escort(cat, member, skip, left, object_left)
    if move is not None:
        return move, "", []
    # The held quest that has waited its turn the longest, or 0 when none has
    # (`TURN_WAIT_SECONDS`): it is hunted before more takes are queued.
    due = _due_turn(cat, member, clock, skip, left, object_left, idle)
    # 2.5. The roster's aim on a held quest is worked before any nearer work
    # (#3560): the decree or the family aimed this quester at one quest, and
    # a nearer take or hunt of another must not starve it - the shape the
    # November stall of quest 712 took, its dropper 680 yards off while
    # nearer takes won every pass for a day. The holds still bind: a hunt
    # just refused for a full bag waits for room, a spawn the module left
    # stays left, a held crossing waits, and an aim with no actionable move
    # falls through to the ordinary order, so the pass never pins itself.
    if aim and aim not in skip and aim in member.quest_log:
        move = _buy(cat, member, skip, left, object_left, idle, tried, only=aim)
        if move is not None:
            return move, "", []
        if not bags_full_hunt(member.name, tried, member.free_slots):
            move = _hunt(cat, member, skip, left, object_left, idle, only=aim)
            if move is not None and move.kind == classquest.CROSS:
                if crossing_held(member.name, move, crossings, no_boat, waits):
                    move = None
            if move is not None:
                return move, "", []
    # 3. A quest in reach in its zone, the nearest giver first, while the log
    # has room. A quester standing in an avoided zone takes nothing there.
    if avoid and int(member.zone) in avoid:
        takes, never_held = [], []
    else:
        takes, never_held = _takes(cat, member, take_skip, left, tried)
    skip |= {b.quest for b in never_held}
    # A due hunt, a full log, or an avoided zone is not a take. Leaving the
    # source rows off `takes` keeps the later "log is full" line for a real
    # take that had to wait.
    if (
        due == 0
        and len(member.quest_log) < LOG_SLOTS
        and not (avoid and int(member.zone) in avoid)
    ):
        takes = list(takes) + _reward_source_takes(
            cat, member, skip, {qid for _yards, qid, _quest, _spot in takes}
        )
    if takes and len(member.quest_log) < LOG_SLOTS and due == 0:
        _d, _q, quest, spot = min(takes, key=_by_yards)
        said = "%s walks to %s and takes %s" % (
            member.name,
            spot.name or "its giver",
            quest.title,
        )
        return _move(classquest.TAKE, member, quest, spot, said), "", never_held
    # A hunt just refused for a full bag waits for room or its bounded retry.
    if bags_full_hunt(member.name, tried, member.free_slots):
        return (
            None,
            "%s's last hunt was refused for a full bag and waits for room or its %d-minute retry"
            % (member.name, BAG_HUNT_RETRY_MINUTES),
            never_held,
        )
    # 4a. An item a held quest still needs, bought when that is the shorter way
    # (#2002), the quest due its turn first.
    move = _buy(cat, member, skip, left, object_left, idle, tried, only=due)
    if move is not None:
        return move, "", never_held
    # 4. A quest it holds: the nearest objective spawn within its level, the
    # quest due its turn first (`due`).
    move = _hunt(cat, member, skip, left, object_left, idle, first=due)
    crossing_wait = ""
    if move is not None and move.kind == classquest.CROSS:
        crossing_wait = crossing_held(member.name, move, crossings, no_boat, waits)
        if crossing_wait:
            move = None
    if move is not None:
        return move, "", never_held
    # 4b. An exploration quest it holds: walk into its trigger (#4388).
    move = _explore(cat, member, skip, left)
    if move is not None:
        return move, "", never_held
    if takes:
        return (
            None,
            "%s's quest log is full (%d of %d)"
            % (member.name, len(member.quest_log), LOG_SLOTS),
            never_held,
        )
    # Travel can issue a take directly, so it must respect the giver wait
    # even when the quester has left the giver's zone (#4260), and a quest
    # resting its dead-giver asks the same (#4627).
    unsailed = failed_crossings(member.name, crossings, no_boat, waits)
    move, why = _travel(cat, member, skip | giver_waits | rests, left, unsailed, avoid)
    if move is None and crossing_wait:
        why = crossing_wait
    elif move is None and giver_waits:
        for qid in sorted(giver_waits):
            if open_to(cat, member, qid, skip) and cat.facts[qid].zone not in avoid:
                why = (
                    f"{member.name} waits to retry quest {qid} ({GIVER_REACH_REFUSAL})"
                )
                break
    elif move is None and rests:
        for qid in sorted(rests):
            if open_to(cat, member, qid, skip) and cat.facts[qid].zone not in avoid:
                why = (
                    f"{member.name} leaves quest {qid} to rest for the day: "
                    f"its giver was dead at its last {DEAD_GIVER_ASKS_PER_DAY} asks"
                )
                break
    return move, why, never_held


def _by_yards(option):
    """The sort key of a (yards, quest id, quest, spot) option: nearest first,
    then the lowest quest id."""
    return option[0], option[1]


def _drop(cat: Catalogue, member, broken, found, complete=frozenset()):
    """The drop of the first broken quest the quester holds, or None. A quest
    in `complete` (the module called it complete, or the log holds it
    complete) is never dropped: the module refuses that abandon (#1085)."""
    held_broken = [b for b in found if b.held and b.quest not in complete] + [
        Broken(member.name, q, cat.quest(q).title if cat.quest(q) else "", "", True)
        for q in sorted(member.quest_log)
        if q in broken and q not in complete
    ]
    if not held_broken:
        return None
    b = held_broken[0]
    quest = cat.quest(b.quest) or classquest.Quest(
        b.quest, b.title, 0, 0, 0, 0, 0, 0, 0
    )
    said = "%s drops %s: %s" % (
        member.name,
        b.title or b.quest,
        b.reason or "it is broken",
    )
    return _move(classquest.ABANDON, member, quest, None, said)


def _held(cat: Catalogue, member, status, skip):
    """(quest id, quest) of each quest in the log at `status`, not in `skip`."""
    for qid, held in member.quest_log.items():
        quest = cat.quest(qid)
        if quest is not None and int(held) == status and qid not in skip:
            yield qid, quest


def _hand_in(
    cat: Catalogue, member, skip, left, complete=frozenset(), object_left=frozenset()
):
    """The hand-in of the complete quest whose turn-in NPC or object is
    nearest, or None. A quest the module called complete is handed in even when its log
    row still says otherwise (#1085); `skip` leaves it as it leaves any other."""
    due = {
        qid
        for qid, status in member.quest_log.items()
        if qid not in skip
        and _quest_complete(cat.quest(qid), status, member.quest_progress.get(qid, 0))
    }
    due |= {qid for qid in complete if qid in member.quest_log and qid not in skip}
    ready = []
    for qid in due:
        quest = cat.quest(qid)
        spot = (
            _nearest(member, _ender_spots(quest, cat.facts.get(qid), left, object_left))
            if quest is not None
            else None
        )
        if spot is not None:
            ready.append((_yards(member, spot), qid, quest, spot))
    if not ready:
        return None
    _d, _q, quest, spot = min(ready, key=_by_yards)
    said = "%s walks to %s and hands in %s" % (
        member.name,
        spot.name or "its ender",
        quest.title,
    )
    return _move(classquest.TURN_IN, member, quest, spot, said)


def _escort(cat: Catalogue, member, skip, left, object_left=frozenset()):
    """The walk to the nearest creature ender of an incomplete follow escort
    the quester holds (Facts.follow_escort), or None. The giver follows the
    quester there and its arrival completes the quest; the hand-in is the
    next pass's, as any complete quest's is (#3955)."""
    walks = []
    for qid, quest in _held(cat, member, STATUS_INCOMPLETE, skip):
        facts = cat.facts.get(qid)
        if facts is None or not facts.follow_escort:
            continue
        spots = tuple(
            s
            for s in _ender_spots(quest, facts, left, object_left)
            if not isinstance(s, ObjectSpawn)
        )
        spot = _nearest(member, spots)
        if spot is not None:
            walks.append((_yards(member, spot), qid, quest, spot))
    if not walks:
        return None
    _d, _q, quest, spot = min(walks, key=_by_yards)
    said = "%s walks %s to %s" % (member.name, quest.title, spot.name or "its ender")
    return _move(ESCORT, member, quest, spot, said)


def _explore(cat: Catalogue, member, skip, left):
    """The walk to the nearest spawn inside the area trigger of an incomplete
    exploration quest the quester holds, or None. The module credits a roster
    character that stands in the trigger; the hand-in is the next pass's, as any
    complete quest's is (#4388)."""
    walks = []
    for qid, quest in _held(cat, member, STATUS_INCOMPLETE, skip):
        facts = cat.facts.get(qid)
        if facts is None:
            continue
        spot = _explore_spot(member, quest, facts, left)
        if spot is not None:
            walks.append((_yards(member, spot), qid, quest, spot))
    if not walks:
        return None
    _d, _q, quest, spot = min(walks, key=_by_yards)
    said = "%s walks into the area of %s at %s" % (
        member.name,
        quest.title,
        spot.name or "its trigger",
    )
    return _move(EXPLORE, member, quest, spot, said)


def _quests_waiting_on_a_reward(cat: Catalogue, member, skip) -> list:
    """Quests of this zone whose only closed gate is an unearned reward."""
    waiting = []
    for qid, facts in cat.facts.items():
        if facts.zone != int(member.zone) or qid in skip:
            continue
        quest = cat.quest(qid)
        if quest is None or not _reward_unearned(member, quest):
            continue
        if open_to(cat, member, qid, skip, ignore_reward=True):
            waiting.append(quest)
    return waiting


def _unearned_sources(quest, member, seen, skip) -> list:
    """Source quests that still owe `quest` an item, skipping ones already
    chosen or already rewarded."""
    done = set(member.quests_done)
    wanted = []
    for item, src in quest.rewarded_by:
        if src in seen or src in skip or src in wanted:
            continue
        sources = {s for it, s in quest.rewarded_by if it == item}
        if sources & done:
            continue
        wanted.append(src)
    return wanted


def _source_take(cat: Catalogue, member, src, skip):
    """One take row for `src`, or None when it cannot be taken now. The grey
    line is skipped: the item has no other source."""
    if src in member.quest_log or src in member.quests_done:
        return None
    src_quest = cat.quest(src)
    if src_quest is None or not open_to(cat, member, src, skip, ignore_worth=True):
        return None
    spot = _nearest(member, friendly_starters(cat, member, src_quest))
    if spot is None:
        return None
    return (_yards(member, spot), src, src_quest, spot)


def _reward_source_takes(cat: Catalogue, member, skip, already) -> list:
    """Take rows for a quest that hands over an item a quest of this zone still
    needs (Quest.rewarded_by). The source may sit in another zone, and it stays
    worth doing past the grey line: nothing else hands the item over, so the
    zone's quest waits until it is rewarded."""
    out = []
    seen = set(already)
    for quest in _quests_waiting_on_a_reward(cat, member, skip):
        for src in _unearned_sources(quest, member, seen, skip):
            row = _source_take(cat, member, src, skip)
            if row is None:
                continue
            out.append(row)
            seen.add(src)
    return out


def _takes(cat: Catalogue, member, skip, left, tried) -> tuple:
    """(the (yards, quest id, quest, giver) of each quest in reach in the
    quester's zone with a giver it can walk to, Broken rows for those whose
    giver fails). A quest found broken here is added to `skip`."""
    gone = gone_spawns(member.name, tried)
    refused = refusals(member.name, tried)
    giver_refused = giver_refusals(member.name, tried)
    dead = giver_dead_asks(member.name, tried, cat)
    never_held = []
    takes = []
    for qid in in_reach(cat, member, member.zone, skip):
        why = _giver_failure(cat, member, qid, gone, refused, giver_refused, dead)
        if why:
            never_held.append(Broken(member.name, qid, cat.quest(qid).title, why))
            skip.add(qid)
            continue
        spot = _nearest(member, friendly_starters(cat, member, cat.quest(qid)), left)
        if spot is not None:
            takes.append((_yards(member, spot), qid, cat.quest(qid), spot))
    return takes, never_held


def _hunt(
    cat: Catalogue,
    member,
    skip,
    left,
    object_left=frozenset(),
    idle=frozenset(),
    first=0,
    only=0,
):
    """The hunt at the nearest objective spawn within the quester's level of
    an incomplete quest it holds, or a crossing to one on the other classic
    continent. A nearby hunt always takes priority over a crossing. A chest
    or required gameobject objective is a USE move at its spawn, and the
    nearest of the hunts and uses is the move. `only` narrows the hunt to one
    held quest (the roster's aim, #3560); every hold still applies to it.
    `first` is the quest due its turn (`_due_turn`): when it has an option
    here, the choice is made among its options alone."""
    hunts = []
    crossings = []
    chests = []
    uses = []
    for qid, quest in _held(cat, member, STATUS_INCOMPLETE, skip):
        if only and qid != only:
            continue
        if _quest_complete(quest, STATUS_INCOMPLETE, member.quest_progress.get(qid, 0)):
            continue
        chest = _nearest_chest(member, qid, quest, object_left)
        if chest is not None:
            chests.append((_yards(member, chest[1]), qid, quest, chest))
        use = _nearest_gameobject_use(member, qid, quest, object_left)
        if use is not None:
            uses.append((_yards(member, use[1]), qid, quest, use))
        fields = tuple(
            spot
            for spot in _held_objective_fields(member, qid, quest)
            if spot.guid not in left and spot.entry not in idle
        )
        spot = _nearest(member, fields, left)
        if spot is not None:
            hunts.append((_yards(member, spot), qid, quest, spot))
            continue
        # A USE_HERE use makes a required item beside a spell-focus gameobject:
        # hunt the creature that drops the use's item when the member does not
        # carry it, else use the carried item at the nearest focus spawn.
        for use in quest.uses:
            if use.verb != classquest.USE_HERE:
                continue
            source_spots = tuple(
                sp
                for (i, sp) in quest.source_fields
                if i == use.item and sp.guid not in left and sp.entry not in idle
            )
            if not member.carries(use.item):
                spot = _nearest(member, source_spots, left)
                if spot is not None:
                    hunts.append((_yards(member, spot), qid, quest, spot))
                    continue
                continue
            focus_spots = tuple(s for s in use.spots if s.guid not in object_left)
            spot = _nearest(member, focus_spots, object_left)
            if spot is not None:
                uses.append((_yards(member, spot), qid, quest, (use, spot)))
        # A held quest can outlive the trip that took it. If its eligible
        # objectives are only on the other continent, cross to them before
        # choosing a new zone. Otherwise an incomplete Redridge quest held in
        # Darnassus is invisible to both the local hunt and next-zone search.
        # cross_map, not far_map: a spawn only on the starting isles is a
        # crossing away too, on the boat classquest.cross_map knows.
        to_map = classquest.cross_map(
            member, fields + _unused_use_spots(member, qid, quest, object_left)
        )
        if to_map >= 0:
            crossings.append((qid, quest, to_map))
    due_hunts = [h for h in hunts if h[1] == first]
    due_uses = [u for u in chests + uses if u[1] == first]
    if first and (due_hunts or due_uses):
        hunts, all_uses = due_hunts, due_uses
    else:
        all_uses = chests + uses
    if all_uses and (
        not hunts or min(all_uses, key=_by_yards)[0] <= min(hunts, key=_by_yards)[0]
    ):
        _d, _q, quest, (use, spot) = min(all_uses, key=_by_yards)
        if use.verb == classquest.USE_OBJECT and use.item:
            said = "%s opens %s for %s" % (
                member.name,
                spot.name or "a chest",
                quest.title,
            )
        else:
            said = "%s uses %s for %s" % (
                member.name,
                spot.name or "its objective",
                quest.title,
            )
        move = _move(classquest.USE, member, quest, spot, said)
        return replace(move, use=use)
    if not hunts:
        if not crossings:
            return None
        _qid, quest, to_map = min(crossings, key=lambda option: option[0])
        said = "%s crosses to %s for %s" % (
            member.name,
            classquest.MAP_WORDS[to_map],
            quest.title,
        )
        return _move(classquest.CROSS, member, quest, None, said, to_map=to_map)
    _d, _q, quest, spot = min(hunts, key=_by_yards)
    said = "%s works %s at %s" % (
        member.name,
        quest.title,
        spot.name or "its objective",
    )
    return _move(classquest.HUNT, member, quest, spot, said)


def purchases(shop: Shop, short: int) -> int:
    """How many purchases of `shop` cover `short` pieces."""
    return -(-int(short) // shop.buy_count)


def _buy_waits(name, item, tried) -> bool:
    """Whether a buy of `item`, or the walk to one, is too young to ask again:
    BUY_RETRY_MINUTES after any end, longer after a refusal of BUY_WAITS."""
    starts = ("entry:%d " % item, "walk-to-vendor item:%d " % item)
    return any(
        a.name == name
        and (a.command + " ").startswith(starts)
        and a.age_minutes < BUY_WAITS.get(a.reason, BUY_RETRY_MINUTES)
        for a in tried or ()
    )


def _source_yards(member, qid, quest, item, left, object_left, idle):
    """The yards to the nearest creature or chest on the quester's map that gives
    `item`, or None when there is none to go to."""
    droppers = {entry for i, entry in quest.drops if i == item}
    spots = [
        s
        for s in _held_objective_fields(member, qid, quest)
        if s.entry in droppers and s.guid not in left and s.entry not in idle
    ]
    near = _nearest(member, spots, left)
    chests = [
        spot
        for use, spot in chest_spots(member, qid, quest)
        if use.item == item
        and spot.guid not in object_left
        and int(spot.map_id) == int(member.map_id)
    ]
    yards = [_yards(member, s) for s in (*chests, near) if s is not None]
    return min(yards) if yards else None


def _nearest_shop(cat: Catalogue, member, item):
    """The nearest Shop of `item` on the quester's map that deals with its side,
    or None."""
    side = side_of(member.race)
    shops = {
        s.spot.guid: s
        for s in cat.shops.get(item, ())
        if side not in s.closed_to and not on_other_sides_ground(member, s.spot)
    }
    spot = _nearest(member, [s.spot for s in shops.values()])
    return shops[spot.guid] if spot is not None else None


def _short_items(cat: Catalogue, member, skip, only=0):
    """(quest id, quest, item, pieces short) of each item a held incomplete quest
    still needs by its own counter. An item already in the bags waits for the
    counter, which the log saves later."""
    for qid, quest in _held(cat, member, STATUS_INCOMPLETE, skip):
        if only and qid != only:
            continue
        have = member.quest_item_objectives.get(qid, {})
        for item, count in quest.items:
            short = int(count) - int(have.get(item, 0))
            if short > 0 and not member.carries(item):
                yield qid, quest, item, short


def _buy(cat: Catalogue, member, skip, left, object_left, idle, tried, only=0):
    """The buy of an item a held incomplete quest still needs, at the nearest
    shop of the quester's map that deals with its side, or None (#2002).

    ONLY FOR A QUEST IN THE LOG, never to stock up. It pays at most
    BUY_MAX_COPPER and at most a BUY_PURSE_SHARE-th of its purse, so it still has
    its trainer's money. A creature or chest nearer than the shop is worked
    instead, unless the item is a rare drop."""
    if not member.placed or not member.free_slots or not member.money:
        return None
    budget = min(BUY_MAX_COPPER, int(member.money) // BUY_PURSE_SHARE)
    options = []
    for qid, quest, item, short in _short_items(cat, member, skip, only):
        shop = _nearest_shop(cat, member, item)
        if shop is None or _buy_waits(member.name, item, tried):
            continue
        cost = shop.price * purchases(shop, short)
        if cost > budget:
            continue
        yards = _yards(member, shop.spot)
        source = _source_yards(member, qid, quest, item, left, object_left, idle)
        if source is not None and source <= yards and item not in cat.rare:
            continue
        options.append((yards, qid, item, _buy_move(member, quest, shop, item, short)))
    return min(options, key=lambda o: o[:3])[3] if options else None


def _buy_move(member, quest, shop: Shop, item, short) -> BuyMove:
    """The move that buys `short` pieces of `item` at `shop`."""
    count = purchases(shop, short)
    cost = shop.price * count
    said = "%s walks to %s and buys %d of item %d for %s, for up to %dc" % (
        member.name,
        shop.spot.name or "a vendor",
        short,
        item,
        quest.title,
        cost,
    )
    return BuyMove(
        BUY,
        quest.id,
        quest.klass,
        shop.spot,
        said,
        "",
        "quester",
        title=quest.title,
        item=item,
        purchases=count,
        max_copper=cost,
    )


def _due_turn(cat, member, clock, skip, left, object_left, idle) -> int:
    """The quest id of the held incomplete quest due its turn, or 0 when none
    is: the quest whose objectives have been still the longest at half the
    stall horizon (`TURN_WAIT_SECONDS`) with a field, chest or gameobject use
    to go to. A quest with nothing to go to is not due: its stall is judged by
    the clock as before (`_broken_reason`)."""
    if clock is None:
        return 0
    due, played_of = 0, 0.0
    for qid, quest in _held(cat, member, STATUS_INCOMPLETE, skip):
        if _quest_complete(quest, STATUS_INCOMPLETE, member.quest_progress.get(qid, 0)):
            continue
        played = clock.played(member.name, qid)
        if played < TURN_WAIT_SECONDS or played <= played_of:
            continue
        chest = _nearest_chest(member, qid, quest, object_left)
        use = _nearest_gameobject_use(member, qid, quest, object_left)
        fields = tuple(
            spot
            for spot in _held_objective_fields(member, qid, quest)
            if spot.guid not in left and spot.entry not in idle
        )
        if chest is not None or use is not None or fields:
            due, played_of = qid, played
    return due


def stalled_holds_with_actionable_objectives(
    cat, member, held, tried=(), crossings=(), judged=frozenset()
) -> frozenset:
    """Stalled memo entries whose incomplete objectives can now be pursued.

    World-fact holds remain durable. A stall is only retried when this pass can
    route to an eligible local objective or across a known classic continent,
    and never when it is in `judged` (`judged_stalls`): so a stall held from
    before the per-ingredient hunt is retried at most once, and one that hunt
    judged is not retried at all.
    """
    if not member.placed:
        return frozenset()
    left = left_spawns(member.name, tried)
    idle = fruitless_entries(member.name, tried)
    object_left = object_spawns_left(cat, member.name, tried)
    retry = set()
    for qid, reason in held.items():
        if not questledger.is_stall(reason) or qid in judged:
            continue
        if member.quest_log.get(qid) != STATUS_INCOMPLETE:
            continue
        quest = cat.quest(qid)
        if quest is None or _quest_complete(
            quest, STATUS_INCOMPLETE, member.quest_progress.get(qid, 0)
        ):
            continue
        fields = tuple(
            spot
            for spot in _held_objective_fields(member, qid, quest)
            if spot.guid not in left and spot.entry not in idle
        )
        if (
            _nearest(member, fields, left) is not None
            or _nearest_chest(member, qid, quest, object_left) is not None
            or _nearest_gameobject_use(member, qid, quest, object_left) is not None
        ):
            retry.add(qid)
            continue
        to_map = classquest.cross_map(member, fields)
        if to_map < 0:
            continue
        crossing = _move(classquest.CROSS, member, quest, None, "", to_map=to_map)
        if not crossing_held(member.name, crossing, crossings):
            retry.add(qid)
    return frozenset(retry)


def judged_stalls(judged, retried, found, held, quest_log) -> frozenset:
    """The quests whose stall is never retried again (#1745): those `judged`
    already, those `retried` this pass, and those this pass `found` stalled
    (Broken rows), which the hunt that filters every kill and ingredient by its
    own counter judged. A quest neither `held` nor in the `quest_log` is
    forgotten: a stall found after it is judged when it is found."""
    stalled = {b.quest for b in found if questledger.is_stall(b.reason)}
    keep = set(held) | set(quest_log)
    return frozenset(q for q in set(judged) | set(retried) | stalled if q in keep)


def _short_entries(member, qid: int, quest: classquest.Quest) -> set:
    """The creature entries an incomplete held quest still needs: its kills
    the quester has not made, and the droppers of each ingredient still short.
    Item-only objectives have no creature counter, so an ingredient's own
    counter decides it; the aggregate quest counter cannot tell which
    ingredient of a shared collection quest is still needed."""
    progress = member.quest_objectives.get(qid)
    item_progress = member.quest_item_objectives.get(qid, {})
    kills = dict(quest.kills)
    if progress:
        kills = {
            entry: count
            for entry, count in kills.items()
            if int(progress.get(entry, 0)) < count
        }
    items = dict(quest.items)
    return set(kills) | {
        entry
        for item, entry in quest.drops
        if int(item_progress.get(item, 0)) < items.get(item, 0)
    }


def _held_objective_fields(member, qid: int, quest: classquest.Quest) -> tuple:
    """Eligible kill and item-drop fields for one incomplete held quest."""
    targets = _short_entries(member, qid, quest)
    return classquest.within_level(
        member,
        tuple(
            s
            for s in classquest.solo_fields(quest)
            if s.entry in targets and not on_other_sides_ground(member, s)
        ),
    )


# The module's verb for each move that is one quest row.
_QUEST_VERBS = {
    classquest.TAKE: "take",
    classquest.TURN_IN: "turnin",
    classquest.ABANDON: "abandon",
}


def boat_first(member, move) -> bool:
    """Whether the quester's crossing goes ahead in guildjobs.cross_turns: it
    stands where only a boat leads out, or crosses for a quest it finished."""
    if guildjobs.off_mainland(member.map_id, member.x, member.y):
        return True
    return member.quest_log.get(int(move.quest)) == STATUS_COMPLETE


def step_for(member, move, cap, quest=None, hunt=True, item_form=True):
    """The guildcorps.Step that makes the move, or None when there is nothing
    to write: a walk-only hunt the quester already stands at.

    A hunt is the walk to the objective's spawn and then the module's
    `hunt-spawn` row for its creature (classhunt.command), the way a class
    hunt is: a bot left to its own grind strategy at the field never looted a
    quest drop (classhunt.py), and a quest that stalls for that reason would be
    recorded broken for no fault of its own. A quester already beside the spawn
    (classhunt.HUNT_NEAR) writes the hunt row alone. With `hunt` False (a
    worldserver without the verb, bridge._class_hunt_row) the hunt is the walk
    alone, as it was, and nothing within classquest.HUNT_REACH."""
    source = guildjobs.source_for(ACTION, member.name)
    walk = _walk_row(member, move, cap)
    if move.kind == classquest.USE:
        # A chest: the walk to it, then the module's `use-gameobject` row, which
        # opens it with the spell its lock names (the bridge follows the answer).
        row = guildcorps.Row(
            "quest", classquest.use_command(move.use, move.spot), "", source
        )
        if _yards(member, move.spot) <= classquest.USE_NEAR:
            walk = None
        return guildcorps.Step(
            member.name,
            ACTION,
            int(move.quest),
            move.said,
            rows=(row,),
            walk=walk,
            goal=move.spot.name,
        )
    if move.kind == BUY:
        # The module picks the vendor of the item nearest the quester, as for a
        # guild member's own buy, so the walk names the item and not the spot.
        return guildcorps.Step(
            member.name,
            ACTION,
            int(move.quest),
            move.said,
            rows=(
                guildcorps.Row(
                    "buy",
                    "entry:%d count:%d max:%d"
                    % (move.item, move.purchases, move.max_copper),
                    "",
                    source,
                ),
            ),
            walk=guildcorps.Row(
                "buy",
                "walk-to-vendor item:%d%s"
                % (move.item, guildroute.errand_cap_word(cap)),
                "",
                guildjobs.source_for(WALK_ACTION, member.name),
            ),
            goal=move.spot.name,
        )
    if move.kind == classquest.HUNT:
        qid = int(move.quest)
        item_progress = member.quest_item_objectives.get(qid, {})
        kill_progress = member.quest_objectives.get(qid, {})
        row = (
            classhunt.command(
                quest,
                move.spot.entry,
                lambda item: item_progress.get(int(item), 0),
                item_form,
                kills_done=int(kill_progress.get(move.spot.entry, 0)),
            )
            if (hunt and quest is not None)
            else ""
        )
        yards = _yards(member, move.spot)
        if not row and yards <= classquest.HUNT_REACH:
            return None
        rows = (guildcorps.Row("job", row, "", source),) if row else ()
        if row and yards <= QUESTER_HUNT_NEAR:
            walk = None
    elif move.kind == ESCORT:
        if _yards(member, move.spot) <= ESCORT_NEAR:
            return None
        rows = ()
    elif move.kind == EXPLORE:
        if _yards(member, move.spot) <= EXPLORE_NEAR:
            return None
        rows = ()
    elif move.kind == classquest.CROSS:
        rows = _move_rows(move, guildjobs.source_for(CROSS_ACTION, member.name))
    else:
        rows = _move_rows(move, source)
    goal = move.spot.name if move.spot is not None else member.name
    if isinstance(move.spot, SummonerSpawn) and move.kind in (
        classquest.TAKE,
        classquest.TURN_IN,
    ):
        # Use the object first: it summons the NPC the take or hand-in goes to.
        use = guildcorps.Row(
            "quest", "%s %d" % (classquest.USE_OBJECT, move.spot.entry), "", source
        )
        return guildcorps.Step(
            member.name,
            ACTION,
            int(move.quest),
            move.said,
            rows=(use, *rows),
            walk=walk,
            goal=goal,
            move=move,
        )
    return guildcorps.Step(
        member.name,
        ACTION,
        int(move.quest),
        move.said,
        rows=rows,
        walk=walk,
        goal=goal,
        spot=move.spot if move.kind == classquest.HUNT else None,
    )


def _seller(member, carried, worn) -> guildjobs.Member:
    """The quester as the guild members' sale reads it (guildjobs.vendor_judge):
    its level, class, worn gear and bags, and no guild bank forecast, so a trade
    good no quest needs is sold (an empty `reserved`, not an unread one)."""
    return guildjobs.Member(
        name=member.name,
        guild="",
        role=guildjobs.RAIDER,
        level=int(member.level),
        class_id=int(member.class_id),
        race=int(member.race),
        online=bool(member.online),
        alive=bool(member.alive),
        carried=tuple(carried or ()),
        free_slots=member.free_slots,
        worn=worn,
        reserved=frozenset(),
    )


def may_buy_drink(member) -> bool:
    """Whether a drink could be bought for this quester now: one of a class that
    drinks, in the world, alive, out of combat and placed, with a free bag slot
    and a purse that was read."""
    return bool(
        int(member.class_id) in restsupply.MANA_CLASS_IDS
        and member.online
        and member.alive
        and not member.in_combat
        and member.placed
        and member.free_slots
        and member.money
    )


def short_of_drink(rations) -> bool:
    """Whether `rations`, (food units, drink units) or None when unread, hold
    less drink than a guild member keeps (restsupply.LOW_UNITS)."""
    return rations is not None and int(rations[1]) < restsupply.LOW_UNITS


def drink_step(member, rations, offer, recent, cap):
    """(the guildcorps.Step that sends a quester short of drink to a vendor, or
    None; why not).

    The guild jobs pass buys the guild members' food and drink and drives no
    quester, and the questers' pass bought none, so a quester who heals the
    guild's dungeon groups went into every one of them dry. Every class that
    drinks is asked, and while some is left: a walk that starts at the last cup
    is a dry hour. The step is the members' own (guildjobs.supply_step, with its cooldown). `rations` is (food
    units, drink units), None when unread.

    IT SELLS NOTHING. The members' step makes room by their sale, which knows
    nothing of the items a quester keeps for its quests, so the buyer is shown
    with no stacks and full bags wait for the questers' own sale (sell_step)."""
    if not short_of_drink(rations) or not may_buy_drink(member):
        return None, ""
    buyer = replace(
        _seller(member, (), None),
        map_id=member.map_id,
        x=member.x,
        y=member.y,
        money=int(member.money),
        food=int(rations[0]),
        drink=int(rations[1]),
    )
    if not offer or guildjobs._cooling(buyer, restsupply.ACTION, recent):
        return None, ""
    return guildjobs.supply_step(buyer, offer, cap)


def selling_lately(name, recent) -> bool:
    """A sale row of this quester's younger than SELL_COOLDOWN_MINUTES."""
    return any(
        r.name == name
        and r.action in (SELL_ACTION, SELL_WALK_ACTION)
        and int(r.age_minutes) < SELL_COOLDOWN_MINUTES
        for r in recent or ()
    )


def needs_sale(member, tried=()) -> bool:
    """Whether the quester's bags are read and at SELL_FLOOR or under, or the
    world just refused one of its takes for bag room (`bag_room_refused`),
    whatever its bags read (#1992)."""
    if bag_room_refused(member.name, tried) or bags_full_hunt(member.name, tried):
        return True
    return member.free_slots is not None and int(member.free_slots) <= SELL_FLOOR


def policy_may_sell(stack) -> bool:
    """Whether the guild loot policy could ever let a sell row go for this
    stack: only a gray or a common one (lootpolicy.decide files every
    uncommon or better item under another route, and its writer refuses the
    row). Asked before the bridge's per-item read of the policy."""
    return int(stack.quality) <= lootpolicy.COMMON


def _sale_quest_entries(cat: Catalogue, member, tried, only=None) -> frozenset:
    """Every item entry a sale leaves in the bags for a quest: one a catalogue
    quest in the quester's log names, or one it may still take (`only`: the
    log's quests and those ids alone, for `plan_sell_step`).

    A QUEST'S NAME ON AN ITEM IS NOT A USE FOR IT (#1813). The sale used to keep
    every item any catalogue quest names. Read live on 2026-12-28: of 79 gray
    and white stacks thirteen full questers kept for a quest's name, 18 were
    for a quest in the quester's own log. A quest it has handed in holds
    nothing, nor does one `open_to` never lets it take for being too low
    (`under_worth`, elite quests excepted)."""
    seen = settled(member, tried)
    out = set()
    for qid, q in cat.book.quests.items():
        if qid in seen.quests_done:
            continue
        if only is not None and qid not in seen.quest_log and qid not in only:
            continue
        facts = cat.facts.get(qid)
        if (
            only is None
            and qid not in seen.quest_log
            and facts is not None
            and under_worth(seen, facts)
            and not classquest.elite_only(q)
        ):
            continue
        out.update(i for i, _n in q.items)
        out.update(q.provided)
        out.update(q.sources)
        out.update(i for i, _from in q.item_from)
        out.update(u.item for u in q.uses if u.item)
    return frozenset(out)


def sell_step(
    member,
    carried,
    worn,
    kept,
    cat: Catalogue,
    recent,
    cap,
    tried=(),
    guard=None,
    relief=frozenset(),
):
    """The guildcorps.Step that sends a quester with full bags to a vendor, or
    None: its bags have room or are unread, it is offline, dead or unplaced,
    its last sale is younger than SELL_COOLDOWN_MINUTES, the reservations are
    unread, or it carries nothing it may sell.

    `carried` is its guildjobs.Carried stacks, `worn` its gear.CharacterState
    (None unread: no weapon or armor short of outgrown is sold), `kept` the
    keep.py reservations, `recent` guildjobs.Recent rows of the questers' own
    sources. What it sells is guildjobs.vendor_stacks with every item a quest
    in its log, or one it may still take, needs, hands over or uses protected
    (`_sale_quest_entries`). `tried` is its
    Attempt rows: a take refused for bag room sends it too (#1992).

    ONLY WHAT THE LOOT POLICY LETS GO (#1813). Every sell row passes the guild
    loot policy before it is written (bridge._loot_policy_blocks, #2723), and
    the first row it refuses ends the step. The sale used to plan the
    priciest stacks first, an uncommon gem or a green piece the policy keeps,
    so from 2026-11-16 every walk arrived and sold nothing while the white
    goods behind them stayed. A stack above common quality is planned only when
    `relief` names it (`policy_may_sell`): the guids of the gear the families'
    bag floor relief lets a full member sell (bridge._quester_floor_relief).
    `guard(stack)`, the bridge's read of the same policy for a `sell` row, drops
    what it refuses before the MAX_SALES cut, a relief piece too. Unset, nothing
    more is dropped here; the row writer asks again."""
    if not _may_sell_now(member, kept, recent, tried):
        return None
    seller = replace(
        _seller(member, carried, worn),
        plan_sales=tuple(c for c in carried or () if int(c.guid) in relief),
    )
    stacks = guildjobs.vendor_stacks(
        seller,
        kept,
        guildjobs._protected_entries(None) | _sale_quest_entries(cat, member, tried),
        allow=lambda c: (
            (policy_may_sell(c) or int(c.guid) in relief)
            and (guard is None or guard(c))
        ),
    )
    return _sale_walk(member, stacks, cap, tried)


def plan_sell_step(
    member,
    planned,
    carried,
    kept,
    cat: Catalogue,
    recent,
    cap,
    tried=(),
    guard=None,
    soon=(),
):
    """The step that sells what the item plan sells for a quester whose own sale
    (`sell_step`) found nothing, or None.

    `sell_step` keeps an item for any quest the quester may still take and sells
    nothing above common, so bags of such stacks alone stayed full for good
    (#1813). `planned` is what the seat loop's plan sells over the whole bags
    (seatbags.sale_plans). Kept here are what a quest in the log or one of
    `soon` (the ids it goes for next) asks for, the trades' tools, the
    reservations, and all that `guard`, the loot policy's read, refuses. The
    plan may be some minutes old, so only what is still
    carried counts."""
    if not planned or not _may_sell_now(member, kept, recent, tried):
        return None
    held = guildjobs._protected_entries(None) | _sale_quest_entries(
        cat, member, tried, only=frozenset(soon)
    )
    guids = {int(c.guid) for c in planned}
    stacks = [
        c
        for c in carried or ()
        if int(c.guid) in guids
        and int(c.entry) not in held
        and int(c.sell_price) > 0
        and not guildjobs._kept(member.name, c, kept)
        and (guard is None or guard(c))
    ]
    stacks.sort(key=lambda c: (-int(c.sell_price) * int(c.count), int(c.guid)))
    return _sale_walk(member, stacks[: guildjobs.MAX_SALES], cap, tried)


def _may_sell_now(member, kept, recent, tried) -> bool:
    """Whether a quester short of room can be sent to sell now."""
    return bool(
        needs_sale(member, tried)
        and kept is not None
        and member.online
        and member.alive
        and member.placed
        and not selling_lately(member.name, recent)
    )


def _sale_walk(member, stacks, cap, tried):
    """The walk to any vendor that sells `stacks`, None for no stacks."""
    if not stacks:
        return None
    source = guildjobs.source_for(SELL_ACTION, member.name)
    free = member.free_slots
    if bag_room_refused(member.name, tried):
        room = "was refused a quest for %s" % BAG_ROOM_REFUSAL
    elif bags_full_hunt(member.name, tried):
        room = "was refused a hunt for a full bag"
    else:
        room = "has %d free bag slot%s" % (int(free), "" if int(free) == 1 else "s")
    return guildcorps.Step(
        member.name,
        SELL_ACTION,
        len(stacks),
        "%s %s and walks to a vendor to sell %d stack(s) it has no use for, "
        "worth %dc" % (member.name, room, len(stacks), vendorsale.worth(stacks)),
        rows=tuple(
            guildcorps.Row("sell", "guid:%d" % int(c.guid), "", source) for c in stacks
        ),
        walk=guildcorps.Row(
            "buy",
            "walk-to-vendor any%s" % guildroute.errand_cap_word(cap),
            "",
            guildjobs.source_for(SELL_WALK_ACTION, member.name),
        ),
        sales=guildjobs.sale_notes(stacks),
    )


def _destroying_lately(name, recent) -> bool:
    """A destroy row of this quester's younger than SELL_COOLDOWN_MINUTES."""
    return any(
        r.name == name
        and r.action == DESTROY_ACTION
        and int(r.age_minutes) < SELL_COOLDOWN_MINUTES
        for r in recent or ()
    )


def _undone_quest_entries(cat: Catalogue, member, tried) -> frozenset:
    """Every item entry a catalogue quest the member has not handed in names:
    the quests in its log (the quest-log hold, read through `settled` so a take
    just made counts) and the ones it could still take."""
    seen = settled(member, tried)
    out = set()
    for q in cat.book.quests.values():
        if int(q.id) in seen.quests_done:
            continue
        out.update(i for i, _n in q.items)
        out.update(q.provided)
        out.update(q.sources)
    return frozenset(out)


def leftover_stacks(member, carried, kept, cat: Catalogue, tried=()) -> list:
    """The stacks a quester with full bags destroys: a quest-class stack the
    quest test read as needed by no quest it is on or could take, with no
    vendor price and common quality (guildjobs, #2607's rule). Never an epic,
    a Darkmoon card, a stack reserved in overseer_keep, or an item a catalogue
    quest it has not handed in names."""
    # Tools and soul shards are never let go; a quest it has not handed in
    # holds every item it names.
    guard = (
        _undone_quest_entries(cat, member, tried)
        | guildjobs._protected_entries(None)
        | frozenset(cat.book.watch_items())
    )
    out = [
        c
        for c in carried or ()
        if c.item_class == QUEST_CLASS
        and c.quest_needed is False
        and int(c.sell_price) <= 0
        and int(c.quality) <= 1
        and int(c.entry) not in guard
        and not bag_pressure.is_darkmoon(c.name)
        and not guildjobs._kept(member.name, c, kept)
    ]
    return sorted(out, key=lambda c: int(c.guid))[: guildjobs.MAX_SALES]


def destroy_step(member, carried, kept, cat: Catalogue, recent, tried=(), guard=None):
    """The guildcorps.Step that destroys a full-bag quester's quest leftovers,
    or None: its bags have room or are unread, it is offline, dead or unplaced,
    its last destroy is younger than SELL_COOLDOWN_MINUTES, the reservations
    are unread, or it carries no leftover. No walk and no vendor: the world's
    destroy verb re-checks the quest log before it destroys anything.

    `guard(stack)` is the shared loot-policy guard (the bridge's
    `_loot_policy_blocks` through `lootpolicy.allowed`, kind `destroy`): a stack
    it refuses is never in the step, so a destroy cannot bypass the quest-log
    hold, the epic rule or the keep list. Unset, nothing extra is refused here;
    the row writer asks the same guard again."""
    if not needs_sale(member, tried) or kept is None:
        return None
    if not member.online or not member.alive or not member.placed:
        return None
    if _destroying_lately(member.name, recent):
        return None
    stacks = [
        s
        for s in leftover_stacks(member, carried, kept, cat, tried)
        if guard is None or guard(s)
    ]
    if not stacks:
        return None
    source = guildjobs.source_for(DESTROY_ACTION, member.name)
    return guildcorps.Step(
        member.name,
        DESTROY_ACTION,
        len(stacks),
        "%s has %d free bag slot(s) and destroys %d quest leftover(s) (%s): %s"
        % (
            member.name,
            int(member.free_slots or 0),
            len(stacks),
            DESTROY_WHY,
            ", ".join("%s x%d" % (c.name or c.entry, int(c.count)) for c in stacks),
        ),
        rows=tuple(
            guildcorps.Row(
                "sell",
                "destroy guid:%d count:%d" % (int(c.guid), int(c.count)),
                "",
                source,
            )
            for c in stacks
        ),
    )


def bank_cooling(name, recent) -> bool:
    """A bank row of this quester's younger than BANK_COOLDOWN_MINUTES (its
    walk reads as the same action, guildjobs.recent_from_rows)."""
    return any(
        r.name == name
        and r.action == BANK_ACTION
        and int(r.age_minutes) < BANK_COOLDOWN_MINUTES
        for r in recent or ()
    )


def bank_step(member, stacks, banker, recent, cap, tried=()):
    """The guildcorps.Step that sends a quester the sale leaves short of room
    to a banker, or None: its bags have room or are unread, it is offline,
    dead or unplaced, its last bank visit is younger than
    BANK_COOLDOWN_MINUTES, the item plan banks nothing, or no banker stands
    within the walk's cap.

    `stacks` is what the seat loop's plan banks for it over its whole bags
    (seatbags.bank_plans: the plan's own gates, its bank room and reserve
    included, so a full bank plans no stack) and `banker` the banker spawn
    nearest it. One `deposit guid:` row per planned stack, the seat bank
    step's rows (guildjobs._seat_bank_step): nothing is granted, the step
    only moves what the quester already carries into its own bank. The pass
    asks it only when the destroy and the sale have no step of their own, so
    a sale that frees room ends the matter (the bags then read over
    SELL_FLOOR) and a sale that does not is cooling when this is asked."""
    if not needs_sale(member, tried) or not stacks or banker is None:
        return None
    if not member.online or not member.alive or not member.placed:
        return None
    if bank_cooling(member.name, recent):
        return None
    stacks = tuple(stacks)
    return guildcorps.Step(
        member.name,
        BANK_ACTION,
        int(banker.spawn),
        "%s has %d free bag slot(s) and walks to a banker to bank %d stack(s) "
        "the item plan keeps" % (member.name, int(member.free_slots or 0), len(stacks)),
        rows=tuple(
            guildcorps.Row(
                "bank",
                "deposit guid:%d" % int(c.guid),
                "",
                guildjobs.source_for(BANK_ACTION, member.name),
            )
            for c in stacks
        ),
        walk=guildcorps.Row(
            "job",
            banker.command + guildroute.errand_cap_word(cap),
            "",
            guildjobs.source_for(BANK_ACTION + "-walk", member.name),
        ),
        goal=banker.name or "a banker",
    )


def tools_step(member, banked, banker, recent, cap):
    """The guildcorps.Step that takes a quester's own class tools out of its bank,
    or None: it is offline, dead or unplaced, its last bank visit is younger than
    BANK_COOLDOWN_MINUTES, it has no free slot, or no banker is in reach. It goes
    before the sale and the move: without them its spells fail in every fight."""
    if not member.online or not member.alive or not member.placed:
        return None
    if bank_cooling(member.name, recent):
        return None
    return guildjobs.tool_fetch_step(member, banked, banker, cap, BANK_ACTION)


def _walks_to_object(move) -> bool:
    """True when the move's spot is a gameobject spawn. Only a quest giver or
    ender row says so by `creature` (GAMEOBJECT_GIVERS_SQL reads 0): a
    SPAWNS_SQL creature spawn has no such column, so its flag is False too and
    must not make a hunt walk name a gameobject (#3677)."""
    if isinstance(move.spot, ObjectSpawn):
        return True
    named = move.kind in (classquest.TAKE, classquest.TURN_IN)
    return named and not move.spot.creature


def _walk_row(member, move, cap):
    """The walk to the move's spawn, None for a move with no spot."""
    if move.spot is None:
        return None
    to_object = _walks_to_object(move)
    if move.kind in (classquest.TAKE, classquest.TURN_IN, ESCORT):
        near = QUESTER_OBJECT_NEAR if to_object else QUESTER_NPC_NEAR
    elif move.kind == classquest.USE:
        near = int(classquest.USE_NEAR)
    elif move.kind == EXPLORE:
        near = EXPLORE_NEAR
    else:
        near = QUESTER_HUNT_NEAR
    spot = guildjobs.Spot(
        OBJECT_KIND if to_object else "creature",
        int(move.spot.guid),
        int(move.spot.map_id),
        float(move.spot.x),
        float(move.spot.y),
        near=near,
    )
    return guildcorps.Row(
        "job",
        spot.command + guildroute.errand_cap_word(cap),
        "",
        guildjobs.source_for(WALK_ACTION, member.name),
    )


def _move_rows(move, source) -> tuple:
    """The rows of a take, a hand-in, a drop or a crossing; () for any other."""
    verb = _QUEST_VERBS.get(move.kind)
    if verb:
        return (
            guildcorps.Row("quest", "%s quest:%d" % (verb, move.quest), "", source),
        )
    if move.kind == classquest.CROSS:
        return (
            guildcorps.Row("job", classquest.cross_command(move.to_map), "", source),
        )
    return ()


def settled(member, tried):
    """The quester with what its rows did inside classquest.TAKE_SETTLE_MINUTES
    put into its log: the saved log trails the live game by up to a save
    (guildjobs.with_recent_takes), so a quest just taken is in the log, one
    just handed in is done and one just dropped is gone. A duplicate take
    can also report a held quest before it appears in the saved log."""
    log_now = dict(member.quest_log)
    done = set(member.quests_done)
    for a in sorted(tried or (), key=lambda a: (-a.age_minutes, a.row_id)):
        if a.name != member.name or (a.status not in _WENT and not a.live_quest_status):
            continue
        if a.age_minutes >= classquest.TAKE_SETTLE_MINUTES:
            continue
        found = re.match(r"^(take|turnin|abandon) quest:(\d+)", a.command)
        if not found:
            continue
        verb, qid = found.group(1), int(found.group(2))
        if verb == "take" and qid not in done:
            if a.live_quest_status:
                log_now[qid] = a.live_quest_status
            else:
                log_now.setdefault(qid, STATUS_INCOMPLETE)
        elif verb == "turnin":
            log_now.pop(qid, None)
            done.add(qid)
        else:
            log_now.pop(qid, None)
    if (log_now, done) == (member.quest_log, member.quests_done):
        return member
    return replace(member, quest_log=log_now, quests_done=frozenset(done))


def _quester_boat(member, move, crossings, clock, now, no_boat=False, waits=None):
    """(boat step or None, what it does, why it is held) for a spot across the
    island's shore, or None when the move needs no boat (#2194). Every held
    boat pauses the quest's stall clock: a refused or cooling one in
    guildjobs.island_boat_step, one held by `waits` or `no_boat` here."""
    if move.spot is None:
        return None
    island = guildjobs.island_boat_step(
        member,
        move,
        move.spot,
        crossings,
        ACTION,
        CROSS_ACTION,
        guildjobs.crossing_cooling,
        clock,
        now,
    )
    if island is None or island[0] is None:
        return island
    boat, said, _note = island
    held = (waits or {}).get(boat.rows[0].command, "")
    if not held and no_boat:
        held = classquest.cross_wait_line(member.name)
    if not held:
        return island
    if clock is not None:
        clock.pause(member.name, move.quest, now)
    return None, said, held


def plan(
    cat: Catalogue,
    member,
    clock,
    now,
    broken=frozenset(),
    tried=(),
    last_quest=0,
    crossings=(),
    avoid=frozenset(),
    aim=0,
    no_boat=False,
    waits=None,
) -> Plan:
    """One quester's Plan for this pass. Offline, dead or unplaced, it is
    given no move, but the clock still reads its log (and counts no play).

    `crossings` is the realm's recent crossing rows (guildjobs.Recent of
    guildjobs.CROSS_ACTIONS): a crossing is held while the member's last one is
    young (guildjobs.crossing_cooling) or the module refused that map for good
    (guildjobs.class_walls), as the class quest's and the level step's are.
    A move that walks waits while the quester's newest row was refused for a
    far walk wall (`walk_wall`). `avoid` is the zones a death loop leaves
    alone (deathloop.avoided_zones); no quest there is taken or hunted.
    `aim` is the roster's drive_quest for this quester (bridge.py reads it
    once a pass); an aim on a held quest is worked first (#3560). `no_boat`
    says the realm has no crossing free (classquest.CrossSlots, #4454): every
    crossing is held, and the quester works what it can reach on foot. `waits`
    are its crossings held after they ran out of time (failed_crossings)."""
    member = settled(member, tried)
    found = failures(cat, member, clock, now, tried, last_quest, crossings)
    if not member.online:
        return Plan(
            member.name, None, tuple(found), "%s is not in the world" % member.name
        )
    if not member.alive:
        return Plan(member.name, None, tuple(found), "%s is dead" % member.name)
    if not member.placed:
        return Plan(
            member.name, None, tuple(found), "%s has no fresh position" % member.name
        )
    move, why, never_held = next_move(
        cat,
        member,
        broken,
        found,
        tried,
        crossings,
        avoid,
        clock=clock,
        aim=aim,
        no_boat=no_boat,
        waits=waits,
    )
    if move is not None and move.kind == classquest.ABANDON:
        # The clock is read before the boat gate can pause it, so the first look
        # after a restart can call a sound quest stalled by time it was held. A
        # quest whose boat is held now, and whose clock is under the limit once
        # paused, is kept.
        retry = [
            b
            for b in found
            if b.quest != move.quest or not b.reason.startswith(STALLED)
        ]
        if len(retry) != len(found):
            candidate, note, new_broken = next_move(
                cat,
                member,
                broken,
                retry,
                tried,
                crossings,
                avoid,
                clock=clock,
                aim=aim,
                no_boat=no_boat,
                waits=waits,
            )
            if candidate is not None and candidate.quest == move.quest:
                pending = _quester_boat(
                    member, candidate, crossings, clock, now, no_boat, waits
                )
                if (
                    pending is not None
                    and pending[0] is None
                    and clock.played(member.name, move.quest) < STALL_SECONDS
                ):
                    found, move, why, never_held = retry, candidate, note, new_broken
    if move is not None and move.kind == classquest.CROSS:
        held = crossing_held(member.name, move, crossings, no_boat, waits)
        if held:
            move, why = None, held
    boat = None
    if move is not None and move.spot is not None:
        # A spot across the island's shore is reached by the boat, or held with
        # a named reason (#2194), as a class quest's is (#2182).
        island = _quester_boat(member, move, crossings, clock, now, no_boat, waits)
        if island is not None:
            boat, _said, note = island
            if boat is None:
                move, why = None, note or "%s waits on its last crossing" % member.name
    if boat is None and move is not None and move.spot is not None:
        # A drop does not walk. Only a far walk waits out the far walk
        # ceiling and budget, but another verb's hold is on the character, so
        # a near walk waits it out too (#1295: a 170-yard hunt walk was refused
        # as held every pass, about every two minutes). A walk refused as across
        # the water waits too, at any distance (#2194).
        wall, wait = walk_wall(member.name, tried)
        far = _yards(member, move.spot) > guildroute.TRAINER_WALK_YARDS
        if wall and (far or wall in NEAR_WALLS):
            move, why = (
                None,
                "%s waits %d more minute%s to walk: %s"
                % (
                    member.name,
                    wait,
                    "" if wait == 1 else "s",
                    wall,
                ),
            )
    if move is None and member.owned_unique_rewards:
        held = ", ".join(
            "quest %d (item %d)" % (qid, item)
            for qid, item in sorted(member.owned_unique_rewards.items())
            if qid in member.quest_log
        )
        if held:
            note = "%s waits to turn in %s: unique reward already owned" % (
                member.name,
                held,
            )
            why = "%s; %s" % (why, note) if why else note
    return Plan(
        member.name,
        move,
        tuple(found) + tuple(never_held),
        move.said if move else why,
        boat,
    )


def crossing_held(name, move, crossings, no_boat=False, waits=None) -> str:
    """Why the quester's crossing `move` is not asked this pass, "" when it is:
    the module refused that map for good inside classquest.CROSS_WALL_MINUTES
    (guildjobs.class_walls), the member's last crossing row is still young
    (guildjobs.crossing_cooling), it ran out of time and waits (`waits`,
    crosshold.py), or the realm has none free (`no_boat`)."""
    continent = classquest.CONTINENTS.get(int(move.to_map), "map %d" % move.to_map)
    wall = guildjobs.class_walls(name, crossings).get(int(move.to_map))
    if wall:
        return "%s would cross to %s, and the world refused it: %s" % (
            name,
            continent,
            wall,
        )
    if guildjobs.crossing_cooling(name, crossings):
        return "%s waits on its last crossing before it crosses to %s" % (
            name,
            continent,
        )
    held = (waits or {}).get(classquest.cross_command(move.to_map), "")
    if held:
        return held
    if no_boat:
        return classquest.cross_wait_line(name)
    return ""
