# wow-overseer

The autonomous control plane, Discord bridge, and live operations site for a World of Warcraft realm populated by playerbots.

## Language

### Realm and Parties

**Overseer**:
The worldserver control module that executes queued bot orders and publishes live character state back to the bridge and site.
_Avoid_: Bot plugin, game daemon

**Family**:
A coordinated five-character party under one leader that levels, queues dungeons, runs errands, and takes holds as a single unit.
_Avoid_: Squad, group, party (when referring to a rostered five-bot unit)

**Cohort**:
A **Family** together with its non-rostered **Guild** peers when scheduled as an independent unit by a bridge pass.
_Avoid_: Cluster, batch

**Guild**:
A faction-wide organization of playerbots (Alliance or Horde) that staffs dungeon runs, raid teams, crafting corps, and quest proving.
_Avoid_: Clan, faction

**Individual Mode**:
An operating mode in which members of a **Family** take independent jobs and walks instead of following one leader.
_Avoid_: Solo mode, unlinked mode

**Naturally Earned**:
The rule that **Guild** members start at level one with nothing and acquire all gear, skills, and coin through normal in-world play rather than administrative grants.
_Avoid_: Legit, self-found

### Travel, Holds, and Occupancy

**Travel Column**:
A **Family**'s single destination slot that directs its leader to walk to a vendor, trainer, flight master, or ground coordinate.
_Avoid_: Waypoint field, nav target

**Travel Aim**:
A value written into the **Travel Column**: a role keyword, creature entry, flight-master node, or bounded `at:<map>:<x>,<y>,<z>` ground coordinate. Python writers resolve the first three forms and enforce the column width; the worldserver parses ground coordinates when it executes them.
_Avoid_: Unvalidated waypoint, arbitrary destination

**Town Slot**:
The lease arbiter that resolves contention over a **Family**'s **Travel Column** using non-renewing leases and longest-waiting-first fairness.
_Avoid_: Travel lock, errand mutex

**Orphan Aim**:
A **Travel Column** destination left active across a bridge restart with no recorded in-memory owner, protected by a short grace lease before preemption.
_Avoid_: Stale aim, dangling target

**Town Errand**:
A coordinated whole-**Family** capital visit that runs an ordered sequence of counter steps such as funding, mail, vendor sales, banking, and auctioning.
_Avoid_: City run, chore loop

**Town Trip**:
A between-dungeon maintenance visit for durability repair and food or drink restocking.
_Avoid_: Pit stop, supply run

**Bag Floor**:
The free-slot threshold at which a **Family** enters a **Bag Hold** and pauses dungeon entry until town passes clear space or the hold times out with no gain.
_Avoid_: Full-bag alarm, inventory cap

**Bag Hold**:
A pause on a **Family**'s dungeon entry while at the **Bag Floor**, lifted once every member has room or once the stuck-hold window elapses without progress.
_Avoid_: Town freeze, bag lock

**Door Recall**:
Reclaiming an economy walk that holds a member away from a dungeon door past the recall window, followed by a recall cooldown.
_Avoid_: Walk cancel, errand abort

**Operator Hold**:
A live per-**Family** (or realm-wide) override with an expiry and writer scope that pauses autonomous planners so the operator can drive manually without restarting.
_Avoid_: Manual lock, pause flag

**Death Disc**:
A recorded ground area where a **Family** died repeatedly, causing travel paths across it to be refused or routed around via bounded waypoints.
_Avoid_: Danger circle, wipe zone

### Campaigns, Guild Roles, and Standing Rules

**Campaign Queue**:
An ordered per-**Family** list of target dungeons and run counts that advances as runs complete.
_Avoid_: Dungeon backlog, run list

**Trade Turn**:
A persisted interlude between queued dungeon runs that gives a **Family** time to gather and craft before the next door.
_Avoid_: Crafting break, profession window

**Stand-In**:
A **Family** member sitting out a dungeon campaign to craft, shielded from family-wide job rewrites.
_Avoid_: Bench crafter, sit-out

**Guild Corps**:
Non-**Family** **Guild** members assigned to maintenance roles such as gathering, bag crafting, posting mail, and holding meeting stones.
_Avoid_: Support bots, helpers

**Raid Seat**:
A **Guild** member approved for a raid lineup slot with dedicated gear, profession, and supply progression.
_Avoid_: Raider slot, roster seat

**Stranded Knight**:
A Death Knight still inside its starting zone who cannot reach other **Guild** members and must be freed from other passes' occupancy holds so its escape **Class Quest** can run.
_Avoid_: Trapped DK, stuck starter

**Guinea Pig**:
One designated crafter per trade and **Guild** used to stage new crafting paths before broader rollout.
_Avoid_: Canary crafter, pilot bot

**Order Record**:
An immutable audit entry capturing every human Discord order that mutated realm goals, queues, or jobs.
_Avoid_: Command log, chat audit

### Questing and Proving Worlds

**Quester**:
A dedicated **Guild** character (one per class per **Guild**) that takes, works, and turns in classic-ruleset quests to verify they complete or identify broken ones.
_Avoid_: Quest bot, leveler

**Quest Catalogue**:
The filtered set of classic-era quests eligible for **Quester** runs, derived from live world data rather than a hand-maintained list.
_Avoid_: Quest index, quest registry

**Quest Ledger**:
The persistent per-character, per-quest attempt record tracking taken, completed, abandoned, and broken outcomes with honest timestamps and linked issue numbers.
_Avoid_: Quest history, quest tracker

**Quester-Bound Failure**:
A broken **Quest Ledger** entry caused by a single **Quester**'s local stall, bag limit, or refusal rather than a world-data defect, retired once another **Quester** completes the quest.
_Avoid_: Flaky quest, soft failure

**Class Quest**:
A mandatory class-reward quest chain that holds a character out of dungeon and raid formations until completed or permanently blocked.
_Avoid_: Class chain, stance quest

**Proving World**:
A disposable, isolated worldserver seeded from a nightly realm template to test a change without touching live play.
_Avoid_: Sandbox realm, test server

**Decree**:
A declarative scenario defining cast, setup, timed actions, and assertions executed in a **Proving World** to verify a fix.
_Avoid_: Test spec, replay script

**Anchor**:
A named world coordinate from the single authoritative coordinate table permitted inside a **Decree**.
_Avoid_: Landmark, map pin

**Batch**:
A paired set of pre-fix (control) and post-fix (treatment) **Proving World** runs for one **Decree**, with early stopping when the first pair does not separate control failure from treatment pass.
_Avoid_: Run group, trial

**Rehearsal World**:
A disposable realm copy used to exercise raid, campaign, and follower behaviour before live raid nights.
_Avoid_: Dry-run realm, staging realm
