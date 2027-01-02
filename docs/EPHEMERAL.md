# Ephemeral worlds: decrees

An ephemeral (proving) world is a throwaway copy of the realm that bots can play
in without touching live progression. A decree is the one YAML file under
`data/decrees/` that says who is in that world, where, in what state, what to do, and
which SQL or log assertions decide the verdict. Tracking issue: #2343.

Last checked: 2026-12-06.

## What ships today, and what does not

Shipped in this repository now:

- the decree schema v1 and `python3 -m ephemeral lint`;
- `data/decrees/anchors.yaml`, the only place coordinates may live;
- `python3 -m ephemeral acts`, which prints a decree's `act` timeline as the
  command rows it becomes;
- `python3 -m ephemeral seed`, which compiles `cast` and `arrange` to SQL behind a
  loopback-only guard (see Seed below);
- `python3 -m ephemeral judge`, which runs a decree's `act` timeline, evaluates
  its `observe` assertions and writes a PASS, FAIL or INVALID verdict as a result
  ConfigMap (see Judge below);
- `python3 -m ephemeral submit`, `dispatch` and `collect`, the PC-side runner
  (see Runner below);
- the shipped decrees in `data/decrees/`, each one a worked example of the schema.

Not shipped in this repository: the world itself. The cluster side and the world
image live outside it, in the fleet's own manifests: the nightly forge that
builds the template images from a realm backup, the dispatcher that starts the
suspended Jobs, and the CronJob runner that submits, collects and posts. The
chain from decree file to a posted verdict has run end to end against a real
database, a real cluster and a real GitHub issue, and the Runner section below
is what ran it: a `proven` verdict with its control and treatment arms is posted
on the fix ticket the decree proves. The seed step, the judge and the runner are
still tested here against fake connections, a fake `kubectl` and a fake `gh`,
which is what keeps those tests runnable without a cluster.

## Requesting a proving run

The runner is out of scope for the decree-writing steps below; its commands are
under Runner. The part that comes first is writing the decree:

1. Write the decree for the defect: a starting state, the action, and
   observations that fail on the broken image and hold on the fixed one.
2. Run `python3 -m ephemeral lint data/decrees/<name>.yaml` until it has no errors.
   Fill the issue number and fix commit (a `TODO` is only a warning).
3. Open a pull request with the decree. A fix pull request should carry its
   decree, so the red-then-green evidence exists before the fix merges.

A run is the decree executed against the image without the fix (control) and
with it (treatment), several times each. Request one with `submit`.

## What a run can and cannot prove

A proving run is a controlled experiment on a copy of the realm's data. A pass is evidence for the live realm only when all of these hold:

- the treatment image is the one the live realm runs or will run;
- the fix is present in the treatment image and absent from the control;
- the preconditions were observed in the same run, so "nothing bad happened"
  cannot mean "nothing happened";
- the same decree failed on the control, so the check can fail at all;
- the evidence is state the game core wrote (respawn rows, skill rows, money and
  slot changes), not a status flag.

It cannot prove, and a decree for these should be refused or downgraded:

- anything that lives in code the world does not run (bridge code with the bridge
  off, language-model choices, the map site and UI);
- behaviour that depends on a client-driven character, because every character
  in a proving world is headless;
- population effects such as the travel queue, dungeon-finder matching or the
  auction house, which need the full bot population;
- wall-clock effects over hours, unless the decree seeds timestamps, in which
  case it tests only the seeded path;
- a scenario made unreachable by over-granting, hand-placed state or config
  changes on the path under test.

Lint holds a few of these lines now (grants need a `ceiling`, no literal
coordinates, a bridge-repo fix needs the bridge on). It does not check whether a
decree can actually reach its scenario; only a run can.

## Writing a decree for a ticket

The input is an open `awaiting-live-check` ticket whose fix is merged and whose
live box says what to watch for. The output is one decree and one `Proof:` line.
The offline gate is `python3 -m ephemeral lint --strict` clean, which needs
no cluster. The `submit --dry-run` that follows it (see Runner) is not offline:
it reads the runner config and a control history file, both supplied by whoever
runs the runner and neither in this repository. Without them, drive the dry run
through the repository's fakes (see "A dry run without the runner config"
below) and leave the first real dry run to whoever submits. Whether the scenario
is reached is shown only by a run, so write the decree to fail loudly when it
is not.

1. Read the ticket's live box and decide first whether a run can show it.
   Check the list under "What a run can and cannot prove". If it cannot (a
   client-driven character, a population effect, hours of wall clock), write no
   decree: comment on the ticket saying which line rules it out. The list under
   "What a decree cannot show" below names more cases than that section does;
   check it before writing anything.
2. Choose the smallest cast that can reach the scenario. A named character
   (`who: Zug`) is one row; `family:<name>` is every enabled member of that
   roster (`members_of` in `ephemeral/compiler.py`), and each cast member is
   seeded and must log in, so extra members cost startup time and judge polls.
   Pick the member whose template state already matches the ticket (the right
   class, skill, position or lack of an item) and seed only what differs, each
   grant under a `ceiling`.
3. Choose the shortest `duration` that covers the last act plus the last
   observation. The act clock starts after the cast is online, so the wait for
   login (up to `START_WAIT_SECONDS` in `ephemeral/judge.py`, ten minutes) is not
   part of it. Lint reads the value with `duration_seconds` (`30s`, `7m`, `1h`).
4. Place characters by anchor, never by coordinate. Use a key already in
   `data/decrees/anchors.yaml`, or `at: {creature: "<Name>"}` and the other
   anchor kinds listed under "Rules lint enforces". A `pending` anchor is
   refused by the seed compiler, so do not choose one. A creature or gameobject
   `at` must resolve to exactly one spawn of a template with that exact name
   (`place` and `one` in `ephemeral/compiler.py`), and each `set.items` name must
   match exactly one `item_template` row (`_items`). A name with many spawns
   needs a captured anchor in `data/decrees/anchors.yaml`, copied from a
   game-written row with its provenance, as PR 3513 did for
   `ironforge-tar-pedestal`. Choosing names and anchors therefore needs a
   read-only look at the world data. `submit` never compiles the seed, so a dry
   run does not check any of this; a name matching zero or several rows is a
   `SeedError` when the world seeds, which is INVALID (`seedrun.py`). A name
   that resolves to the wrong row cannot pass either: the batch goes on only if
   every control run is FAIL and every treatment run PASS (see `dispatch`).
5. Start every decree that has an `act` with a start precondition that waits for
   the cast:

       - name: cast-online
         role: precondition
         when: start
         online: cast

   The judge holds every act until all resolved cast members have `online = 1`
   (`_evaluate_cast_online` in `ephemeral/judge.py`). Without it the first act
   is read before the roster has logged in.
6. Add a second precondition that witnesses the starting state the ticket needs
   (the bag is empty, the character stands near the anchor, the quest is in the
   log; for a gather, farm or loot decree, set `free_backpack_slots` on the
   cast member, because the family starts with full backpacks and an item has
   nowhere to land: `_free_backpack` in `ephemeral/compiler.py` says so, and
   `_items` refuses a grant with no free slot), and another at `when: end` that shows the act reached the character
   (a `command` row delivered, the character moved). A precondition that fails
   makes the run INVALID, so a control that merely did nothing is never a pass.
7. Write checks that fail on the control image for the reason the ticket names,
   not for a side effect. The batch continues past its first control and
   treatment pair only if the control was FAIL and the treatment PASS (see
   `dispatch`), so a check that also passes on the control stops the batch.
   Assert state the game core or the bridge wrote (rows, log lines), as the
   section on proof requires, and never only a status flag. A bridge log line a
   check requires or caps must be pinned in `tests/test_eph_required_lines.py`
   (see the section on log assertions); PR 3512 added `FARM_PINS` there for the
   farm dwell and per-pick lines.
8. Name the fix by its squash merge on the default branch in `fix.commit`, not
   by the pull request's own branch commit: fix presence is read by asking
   whether that commit is an ancestor of each image's pin (see `submit`).
9. Put the decree in `data/decrees/<id>.yaml`, add `Proof: decree <id>` on a
   line of its own in the ticket body (the format `ephemeral/due.py` reads), and
   open a pull request with the decree only. If the decree proves only part of
   a box, write `criterion` narrower than the box (see "Proving less than the
   box" below).

### A quest no live quester can take

A quest ticket whose body has a `Proof queue: proving world` line was queued
by infra's live-close step: its fix has merged, its open boxes are live, and
every live quester is more than `questers.WORTH_BELOW` levels over the quest, so
no live read can pass. Write its decree with one command instead of by hand:

    python3 -m ephemeral questdecree --issue 3708 --quest 826 --title Zalazane \
      --level 10 --who Grakk --giver "Master Gadrin" \
      --fix <squash merge sha> --criterion "<the ticket's live box, as written>"

It writes `data/decrees/quest-<id>-at-quest-level.yaml` in the shape of the
shipped at-level quest decrees (the quester held at the quest's level with the
quest in its log and two free bag slots, placed at the giver, given the quest as
its aim, judged on a `completed` ledger row), lints it, never overwrites a file,
and prints the `Proof: decree <id>` line for the ticket. The quester, the giver's
exact creature name and the quest level come from a read of the world
(`wowsql`); pick a quester of the quest's faction. Then open the decree pull
request, replace the ticket's `Proof: read` line with the printed one, and
delete the queue line.

### What a decree cannot show

Stop early on these. A decree sets world server config and the seeded state in
`SET_KEYS` (`ephemeral/lint.py`) and acts only through `_ACT_KINDS` there; the
world's bridge sidecar runs headless on the template's image. For each case the
right output is a comment on the ticket headed "cannot be shown by a decree"
that names what would show it, and no decree.

- Anything gated by a bridge environment switch. `world.config` is merged into
  the world's override files (`ephemeral/confmerge.py`, `FILES`); no decree key
  sets a bridge environment variable.
- A bridge restart. No act restarts the bridge or the worldserver.
- Anything that starts from operator chat. The acts are `roster`, `command`,
  `travel_guard`, `raid_order` and `quest_aim`; none posts operator chat text.
- Anything needing hours of wall clock. A run lasts its `duration` and
  seeded timestamps test only the seeded path.
- Population-wide reads (a count across all questers or all families over a day).
  The world has `random_bots: 0` and only the cast is logged in, so a decree can
  show one character or a small group, never the population.
- Anything needing guild bank or vault contents, guild ranks or allowances. No
  `set` key seeds them.

### A dry run without the runner config

`submit --dry-run` reads the runner config and the control history, so a decree
author without them drives the same function through the fakes in
`tests/eph_fakes.py` (`make_cfg`, `FakeCluster`, `FakeGh`), as
`tests/test_eph_submit.py` does:

1. Build the config, cluster and gh fakes, and point `FakeGh` at the repo's
   `default_branch` and at `compare/<fix.commit>...main` answering `ahead`.
2. Write a control history file with one entry that carries a `bridge` digest
   and a `bridge_commit` that lacks the fix. For a decree whose fix is in the
   bridge repo, answer `compare/<fix.commit>...<that commit>` with `behind` and
   have the `image_env` argument return that commit for the control bridge and
   a commit with the fix for the treatment bridge. Serve the module dist at the
   entry's `pin` (see `Base.dist`), because `--control auto` reads it.
3. Call `submit.submit(cfg, kube, gh, decree_path, {"control": "auto",
   "control_history": <file>, "dry_run": True}, resolves=lambda ref: True,
   image_env=...)`.

It exits 0 and prints `dry run: 6 runs ... nothing created`, with no Job made.
This proves that the decree lints against the schema snapshot, that its class,
config and bridge setting render a Job from the template, and that
`--control auto` finds a past image set without the fix and the fix is absent
from the control and present in the treatment. It does not prove that names and
anchors resolve in the world data (the seed is not compiled), that the real
runner config and history file accept the decree, or that the scenario is
reached. Say in the pull request that the first real dry run is still owed by
whoever submits.

### Proving less than the box

The collector ticks a box only on an exact criterion match: a decree's `criterion`
must match the full text of exactly one issue checkbox, up to case, whitespace
and a leading `Live:` (see Runner, `collect`). When a decree proves only part of
a box, or one character as the analogue of a population box, write a criterion
that names the narrower claim and matches no checkbox. A pass then posts
evidence and ticks nothing. Say so in the decree header. The decree
`full-bag-quester-sells-and-frees-a-slot` does this for the 24 hour population
read of its ticket, and `farm-kill-drop-fills-bags-with-silk-cloth` for the bags
half of a two-part box.

Lessons from the runs so far:

- An act before login is refused. A command or job row for a character who is
  not online is refused ("target not online", as the decree comments record it),
  and the effect never lands. `online: cast` is the guard (see step 5); the decrees
  `door-continent-exit-hearth`, `smith-without-a-hammer-buys-one` and
  `take-quest-started-by-an-item` all carry the comment that explains it.
- A character named on its own in `cast` is taken out of any `family:` entry of
  that cast (`_resolve_cast` in `ephemeral/compiler.py`), so a family selector
  does not cover it. The same holds for an act's `who: family:<name>`: the decree
  `smith-without-a-hammer-buys-one` puts the family head on its job with a
  separate `roster` step because a named cast member is not part of `family:zug`.
  Name the head again wherever the family-wide step must reach it.
- Questers are not in `overseer_roster`, so a `family:` selector never reaches
  them (`family` in `ephemeral/resolve.py` joins the roster). Name the quester in
  `cast` by exact character name (`members_of` takes one `characters` row), as
  PR 3513 does for Kellan, and read its starting bag state from the template's
  own rows with a start precondition. The state the decree starts from is what
  the world's copy of the realm holds for that character; `free_backpack_slots`
  edits only that copy.
- Only the headless roster logs anybody in. The live realm keeps questers, raid
  seats and bankers online as guild random bots, but a proving world runs no
  random bots, and the lean template renames their accounts out of the random-bot
  range. Before #3596 every such cast member stayed offline and the run ended
  INVALID at its `online: cast` start precondition, with the reason "is waiting
  for cast members to log in". Now submit adds each named cast member to
  `Overseer.HeadlessRoster` in both arms, and the seed gives one who has no
  roster row a family-of-one row (`Builder.roster_login` in `ephemeral/sqlgen.py`:
  family set to its own name, not a lead, job `rest`). The module then logs it in
  as a headless bot, and a fidelity delta names it. The seed also gives it an
  operator hold (`Builder.login_hold`, `operatorhold.py`) in both arms: the
  bridge reads the row as a family, and its campaign queue took the character's
  quest aim and job for a dungeon. The hold covers the queue, the council, the
  activity choice and the level route, not the farm, craft, bag or town passes.
  That row makes the character a roster member for the run, so `quest_aim` and
  the `roster` act reach it. A
  bridge pass that skips roster family members also skips it, so a decree that
  depends on such a pass must say so. A `guild:` selector member is not added:
  name the character instead.
- A quester stands on no roster in the live realm, and the module treats the two
  differently: it refuses a roster member's vendor walk ("character is on the
  roster; aim it through travel_npc"). `off_roster: true` on a named cast entry
  gives the live state. The seed still logs the character in by its roster row;
  once the start preconditions hold, the judge deletes that row and its hold,
  in both arms, waits `ROSTER_PASS_SECONDS` for the module to read its roster
  again, and only then starts the acts and the window. The module does not log
  out a character that falls off the list, but nothing logs it in again either:
  the judge looks once more at the end (`off-roster-cast-stayed-online`), and a
  member who is gone makes the run INVALID. Lint asks for an `online: cast`
  start precondition and refuses every act that needs a roster row for that
  character (`roster`, `quest_aim`, `travel_guard`, `raid_order`, a `job`
  command other than `rename-to <NewName>`); the bridge's own passes drive it. Read its deeds from tables that
  are written for every character, such as `overseer_command` or
  `overseer_quest_ledger`: the module fills some tables for roster names only,
  and there "nothing written" is not "nothing done". The bridge may ask for a
  vendor walk before the row is gone; the module refuses it, and the refusal
  holds the next ask for an hour. So such a decree also needs a precondition with
  `when: end` and no time bound: no `overseer_command` row of that character
  refused with "character is on the roster". Then that run is INVALID, not a
  false FAIL.
- Off the roster is not yet unsteered. The baseline sets
  `Overseer.RequireClient` to 0, and then the module steers every bot in the
  world. The live realm leaves the key at 1: there it steers only whom
  `Overseer.HeadlessRoster` names, with or without a roster row. Submit names
  every named cast member there, or nothing would log it in. So a decree that
  asks what the module does for a character it does not steer needs three
  things: `config: {Overseer.RequireClient: 1}`, the only value of a baseline
  key that a decree may set; `off_roster: true` on the entry; and a first act
  `command: {who: <name>, kind: job, text: "rename-to <NewName>"}` with an
  invented name. The module logs the bot out, moves its raid seat to the new
  name and logs it in again, and the setting does not know that name. Give the
  next act a minute, for the character leaves its group on the way, and read at
  the end that the new names are online and on no roster.
- A roster family brings its own campaign queue along from the template, and the
  queue moves it to its next dungeon within minutes. When a decree orders a whole
  family (`who: family:<name>`) to `farm` or `farm:<what>`, the seed gives the
  family an operator hold in both arms. The farm pass still runs. The hold also
  names `errand`, so no town errand and no class quest trip of the leader starts.
  The seed empties the family's mailboxes too, letters and the items in them:
  bought gear in a letter starts a town errand. Under any other order the family
  keeps its queue and its mail. A bridge older than the operator hold, or than a
  word of its scope, does not read it. So read the bridge log of such a control by
  hand before you believe its FAIL: with a member on `town run` it failed for the
  errand, not for the reason the ticket names.
- A decree cannot take an item away. Nothing in `set` removes a named item:
  `spells_remove` drops spells only, and `free_backpack_slots` deletes whatever
  sits in the highest backpack slots, not an item you choose. To test a missing
  item, pick a character who lacks it in the template and add a precondition
  that witnesses the empty bag, so a template that later hands them one is
  INVALID. `smith-without-a-hammer-buys-one` does exactly this with Zug.
- At the pinned mod-playerbots commit a solo headless bot has no master, so the
  `go` bot command does nothing; group the family around a leader (`arrange.group`) when the ticket's
  behaviour needs it. The comment in
  `ground-move-to-a-far-trainer-is-refused` records the measurement.

## How it complements fidelity (#2281) and liveproof (#2125)

- The fidelity suite (#2281) replays captured realm truth offline in CI. It is
  fast and needs no world, but it cannot show behaviour that only appears when
  bots actually play: movement, rendezvous, party formation, combat.
- Liveproof (#2125) probes the live realm on a schedule. It sees real play, but
  only when the live guilds happen to reach the same state again, and it has no
  control arm.
- A proving run plays bots in a throwaway copy from a chosen starting state, with
  a control arm. It complements both and replaces neither: use fidelity for
  logic that can be replayed, liveproof for what the live realm does, and a
  proving run for behaviour that needs bots playing from a known state.

## Lint a decree

    python3 -m ephemeral lint data/decrees/<name>.yaml        # warnings pass
    python3 -m ephemeral lint --strict data/decrees/<name>.yaml  # warnings fail

No cluster is needed. The reader is a strict YAML subset (`ephemeral/miniyaml.py`)
because the unit suite has no YAML parser. Table and column names in observation
SQL are checked against a snapshot of the game databases
(`ephemeral/data/acore_schema.json`), so a mistyped name is a lint error.

## Shape

    decree: v1
    id: <kebab-case>
    proves: [{repo: owner/name, issue: <n or TODO>, criterion: "<live-check box text>"}]
    # Legacy format: proves: <issue number> and box: "<checkbox text or stable prefix>"
    fix: {repo: owner/name, commit: <sha or TODO>}
    needs: {repo: owner/name, commit: <full sha>, why: "<one line>"}   # optional, see the no-control rule
    world: {class: lean|full, image: follow-dev, bridge: "off"|"on", random_bots: 0, config: {}}   # image: see "A candidate build"
    runs: {control: 3, treatment: 3}
    duration: 20m
    cast:      # characters in the template, by name, family:<name> or guild:<Guild>:<role>; off_roster: true for a quester
    arrange:   # instances, groups, creatures, raid seats, before the world loads
    act:       # after load: roster, command, travel_guard, raid_order or quest_aim
    observe:   # preconditions and checks: SQL or a log pattern

## Rules lint enforces

- No literal coordinates. `at`, `corpse_at` and `homebind` name an anchor:
  `creature`, `gameobject`, `areatrigger`, `graveyard`, `with`, or `captured`
  (a key in `data/decrees/anchors.yaml`). A coordinate column compared to a number
  in observation SQL is also an error.
- `at_each` places a `family:<name>` selector's members at separate named
  `creature`, `gameobject` or `areatrigger` anchors. Give it at least two unique
  anchors, one for each resolved family member. The order follows the resolver's
  family order (lead first, then character GUID); the compiler refuses a count
  mismatch or anchors that resolve to the same map position. `at_each` cannot
  be combined with `at`. A `with` anchor (in `at`, `homebind` or `corpse_at`)
  may not name a family placed by `at_each`: its members have separate
  positions, so lint refuses it with the entry's path. Anchor positions come
  from existing spawn or point data;
  coordinates are never written in the decree.
- `kind: gm` is rejected: bot sessions are SEC_PLAYER, so it silently does nothing.
- Auction rows and the auction house bot are refused unless the decree sets
  `family: auction-house`.
- `free_backpack_slots: N` (1 to 16) deletes items from the highest used backpack slots of the
  world's own copy until N are free, so an `items` grant has a slot (the family carries full
  backpacks). It grants nothing and needs no ceiling by itself.
- `free_slots: N` (0 or more) fills the backpack and the worn general bags (item_template class 1,
  subclass 0; a quiver or soul bag is no room) of the world's own copy with one-count grey vendor-junk
  stacks down to exactly N free general slots. It runs after `free_backpack_slots` and `items`, so a
  named grant keeps its slot, and it only fills: a count above the room the character has after its
  grants is refused. The filler is a grant, so it needs a `ceiling`.
- A grant (level, money, skills, spells, items, `free_slots` filler) needs a `ceiling`, and a grant
  above what the ceiling text allows is rejected.
- At least one precondition and one check. This only stops a decree with no
  observations of one kind; whether the scenario is reached is shown by a run.
- A fix in the bridge repo needs `world.bridge: "on"`.
- A `roster` step is shorthand for a `command` of kind `job`: it is written as an
  `overseer_command` row. Measured on a hand-made world, such a row was applied
  within seconds with no bridge, while a direct update of `overseer_roster`
  showed no effect. `ephemeral/acts.py` turns the timeline into those rows.
- `raid_order: {family: Grug}` uses the headless bridge's campaign queue in a
  bridge-on world. The family head must be named explicitly in the cast and
  resolve to the enabled head in the disposable roster. One act per decree may
  queue one ordinary Molten Core run. The guard refuses a family with a
  pending order or a world with a prior rehearsal order.
- Observation SQL is one read-only SELECT. Every table and column must exist, a
  derived table (`FROM (SELECT ...)`) is not supported, and a database qualifier
  must lead to a table and column (`db.table.column`).
- An observation must be able to fail: it has to read a known table or use a
  seeded-state variable. `SELECT 1` is refused.
- Variables are limited to a fixed vocabulary: `@t0`, `@cast`, `@cast<N>`,
  `@<Name>`, `@<instance alias>`, `@money_start`, `@seed_skill_value`,
  `@seed_skill_max`, `@skill_<name>`. The component that fills them is not built
  yet, so today this only fixes the names a decree may use.

`TODO` is allowed for an issue number or commit and is a warning, never an error.
The numeric `proves` form names an issue in this repository and requires `box`.

A ticket names its decree with one body line, `Proof: decree <id>`, on a line of
its own. `python3 -m ephemeral due` lists the open `awaiting-live-check` issues
in `quadseven/wow-overseer` and `quadseven/mod-overseer` whose Proof line names a
decree that is on the default branch, proves that issue (either `proves` form),
and no batch under `<results_dir>/<id>/` holds its
slot. A decree whose every batch of the current version was decided
`unclear` (an INVALID run, or fix presence unverified) posts nothing, so it comes
due again until it has `MAX_UNCLEAR_BATCHES` (3) such batches (#3596). A decided
batch of an older version (the batch record's `decree_sha256` is not the hash of
the decree now on the default branch) holds nothing either, so a rewritten decree
comes due again under the same id instead of needing a rename. A pending
batch, any other outcome for the current version, or an unreadable decision keeps
it off the list. It
prints `owner/name#N <id>` oldest first (a candidate build before
all) and writes nothing.
`submit --due N --control-history FILE` submits the first N due decrees (read from
the default branch) with `--control auto`, one batch each. Each is tried as a dry
run first; a decree whose dry run or submit fails is skipped with the reason
printed (`skipped owner/name#N <id>: <reason>`) and the next due decree takes its
slot. With `--dry-run` it only checks them and creates nothing.
The default branch's `anchors.yaml` is read with them and travels into each run
beside the decree, so an image older than an anchor still knows it. When a decree
was skipped because it does not lint, or because it or `anchors.yaml` does not
parse, the command ends with exit code 1 after the others were sent.
`eph report` accepts a single issue proof in the configured decree repository,
using either the proof list or the legacy issue number and box. It posts the
named decree's batch result, including each run's UTC
start time and judge reason lines. It ticks one uniquely matching checkbox only
when every declared control run is `FAIL` and every declared treatment run is
`PASS`; a missing or ambiguous match leaves the body unchanged. The command
never closes an issue. This records the decree's checks and does not claim that
the behavior is proven end to end.

## Anchors

`data/decrees/anchors.yaml` is the only file that may hold coordinates. Each entry is
a position a real character stood at, copied from a row the game wrote, with
`provenance: {source, ref, observed}`. Never type a position by hand. An entry
whose row has not been copied is `pending`: lint warns when a decree uses it, and
the seed compiler refuses it.

## Killing a creature whose death has a script

Seeding a creature dead skips its death script. Where the script is the point
(a bar that turns hostile when its owner dies), the kill belongs in `act`, and
the window continues `when:` an observation shows the creature dead.

## Where the decrees live

Decrees and `anchors.yaml` are under `data/decrees/`, a path `check.yml` already
watches (`data/**`), so a pull request that changes only a decree still runs the
unit tests that lint every shipped decree. Keep new decrees there; a decree
elsewhere would not start the tests.

## Seed: cast and arrange to SQL

    python3 -m ephemeral seed [--dry-run] data/decrees/<name>.yaml

Runs inside the world pod before the worldserver starts.
It lints the decree, passes the guard, resolves every name and anchor in the world's own database
(zero or several matches is INVALID), compiles the statements and applies them
in one transaction. Settings come from the pod environment, never the decree:
`EPH_MYSQL_HOST`, `EPH_MYSQL_PORT`, `EPH_MYSQL_USER`, `EPH_MYSQL_PASSWORD`,
`EPH_WORLD_LABEL`, `EPH_HARNESS_GRANTS` (placeholders in
`data/ephemeral/config.example.env`). Exit 3 is INVALID. Exit 0 means the
plan compiled, and also that it was applied unless `--dry-run` was given, which
prints the SQL and applies nothing.

The guard (`ephemeral/guard.py`) makes the SQL unable to reach anything else:

- the MySQL host must be the literal loopback address (no DNS name, no
  `localhost`) on the world's own MySQL port (3306), and the connection is made
  to those constants, not to the caller's strings;
- the namespace's world label must be `ephemeral`, the harness must say grants
  are enabled, and the marker table must hold exactly one row (only a template
  build writes it);
- every statement is built by `ephemeral/sqlgen.py` (four shapes, one table of
  the world's own character database, literal values only, table and column
  names checked against the schema) and re-verified at execution time;
- `apply_plan` accepts only a connection that came out of the guard.

Table and column names are checked against the live schema inside the world
(the snapshot is the fallback for lint and tests). A character named on its own
in `cast` overrides the same character inside a `family:` entry.

An `arrange` entry `raid_seats` replaces the snapshot's lineup for one `family`
and raid `keyword` in the disposable world. Its `seats` list names existing
cast entries with `who` and `role` (`tank`, `healer` or `dps`), and optionally
`duty`, a word of `overseer_raid_spec` that fits the role (`main tank`,
`off tank`, `healer`, `melee`, `ranged`, `caster`). The module marks the off
tanks of a raid from it; without it no off tank is marked. Each expanded
member gets one seat. Groups get up to five seats in order, with a limit of 40
across the raid. The fixture supplies the lineup before the world loads. Use an
ordinary `roster` act to start the order. The core evaluates actual character
roles for the door quorum.

What the seed writes follows how the core stores each thing. Whether the core
then plays the scenario as intended is shown by the first end-to-end run, and a
failed precondition makes that run INVALID, never a pass.

## Judge: act timeline, observations, verdict

    python3 -m ephemeral judge data/decrees/<name>.yaml --log <worldserver log>

Use `quest_aim: {who: <named cast entry>, quest: <id>}` to aim an actor at a
quest already in their log. The run stops if that actor has an active aim,
does not hold the quest, or has already received its reward. The module owns
the hand-in and aim release. A conditional act can set `by: 5m` to require
the observation and the act to finish within five minutes of the act clock
starting. The deadline must fit within the decree duration. A missed
deadline makes the run INVALID.

Meant to run as the world pod's last step, after the seed. In the pod it needs no
flags: `seed` and `judge` both default `EPH_VARS_FILE` to `/tmp/eph-vars.json` (the
volume both containers mount), and the judge reads the worldserver log from
`EPH_LOG_FILE`, else `$EPH_LOGS_DIR/Module.log` (a file appender every submitted
world adds, which carries the module's and the bots' lines at trace and info
level); `--log` overrides both. With none of them it reports a log that
could not be read, which is INVALID.
On a `bridge: on` decree the log assertions also read the bridge sidecar's own log, the
worldserver log followed by `EPH_BRIDGE_LOG_FILE`, else `$EPH_LOGS_DIR/Bridge.log` (the sidecar
tees its output there); a bridge log that is missing is INVALID, so a forbidden line can never
read as absent for want of a file.
It reads the variables and resolved cast the seed left in `EPH_VARS_FILE`, runs
the `act` steps (by time, or when a named observation first holds), samples the
`observe` entries and decides one of three verdicts:

- PASS: every precondition held and every check held.
- FAIL: every precondition held and at least one check was violated. A real
  defect sighting.
- INVALID: the scenario was never reached. This covers a precondition that did
  not hold, an act step that never fired (for example a `when:` observation that
  never came true), a query that timed out or errored, a log that could not be
  read, a guard refusal, a missing seed handoff and a decree that does not lint.
  INVALID beats FAIL, never counts as a pass and never closes an issue.

Observations are `when: start` (the world's port opens before the family has
logged in, so the judge first polls the start preconditions every ten seconds
for up to ten minutes, `EPH_START_WAIT_SECONDS`; no order is given meanwhile, and
the act clock and `@t0` start when the wait ends. Then they are sampled once,
before any order; a precondition that still fails ends the run INVALID, naming
it), `continuous` (every ten seconds) or `end` (after the
window). A start precondition may use `online: cast` instead of SQL or a log
assertion. The judge polls the seeded cast's character rows and holds every act
until all resolved members have `online = 1`. If the bounded wait expires, the
run is INVALID and names the members still offline. For example:

    - name: cast-online
      role: precondition
      when: start
      online: cast

This observation cannot be combined with `sql`, `log` or `expect`, and it is
only valid as a start precondition. Log assertions count regex matches in the
worldserver log and are checked at the end. A log assertion's `expect` is a
bound on that count:

- `{count: N}` or `{exactly: N}`: exactly N matching lines. `{count: 0}` forbids
  a line. Either key stands alone.
- `{at_least: N}`: N or more matching lines, with N at least 1. This requires a
  matching line in the run's log.
- `{at_most: N}`: N or fewer matching lines.
- `{at_least: N, at_most: M}`: a range, with N no greater than M.

A family placed inside a dungeon opens its run when it logs in, seconds before `@t0`.
A decree that starts inside therefore reads its run with
`started_at >= DATE_SUB(@t0, INTERVAL 15 MINUTE)`: `started_at >= @t0` misses the run,
and a check that expects no bad row then holds without having looked at it. Rows of
the template are older than that.

Use `role: precondition` and `when: end` for a log line that establishes the
scenario happened in both arms. Its bound must require a positive match and
its pattern must require nonempty text.
An absent witness makes the arm INVALID even if an outcome check fails.
Use `role: check` without `when` for logs that measure the outcome.

A log precondition or a check that requires or caps a line (`at_least` or
`at_most`) needs a pattern that the pinned build actually emits.
`tests/test_eph_required_lines.py` lists these observations beside the format
strings of their emitters. The guard fails if the pinned source changes the
format, the emitter misses the logs that the judge reads, or the pattern misses
the formatted line. A new witness or bounded check needs an entry there. The
judge reads the worldserver log and, for `bridge: on`, the bridge sidecar log, so
a bridge line is pinned to its call in the bridge and only on a `bridge: on`
decree. An observation whose line no source in this repo writes (a core line, a
dungeon module line, or module wording newer than the submodule pin) goes in the
test's `UNPINNABLE` list with its reason instead, and moves to the pinned list
once its emitter can be read here.

Every bound is a whole number, zero or more; lint rejects a negative, missing or
unknown bound, and a judge handed one anyway reports the check as an error
(INVALID), never as held. Across repeated looks the worst one wins and never improves:
a timeout or error is sticky and makes the run INVALID even if a later look
violates or passes; a violation outranks a later clean look.

The judge writes `overseer_command` rows for ordinary acts, a named cast
member's operator guard for `travel_guard`, one tagged Molten Core order in the
world's campaign queue for `raid_order`, a named member's idle quest aim for
`quest_aim`, and one ConfigMap, `eph-result-<run-id>`, in its own namespace.
The guard accepts at most one rehearsal order per disposable world, including
across families. It locks the world's singleton
marker row before reading the queue and holds the lock through commit or
rollback. The guard rejects `gm` commands and re-checks every observation as a
single SELECT against the live schema.
Settings come from the pod environment: the seed's variables plus
`EPH_RUN_ID`, `EPH_ARM` and `EPH_NAMESPACE`. The ConfigMap holds the verdict, the
reasons, the rendered SQL and observed values per assertion, sample rows and
matched log lines (cut to fit 256 KB, never the verdict). Exit 0 means a verdict
was written, whatever it was; exit 2 means the harness could not write one.

A run that ends FAIL or INVALID also keeps its logs, because its pod is gone ten
minutes later. The judge packs the end of the module log and, when there is one,
of the bridge log into the ConfigMap `eph-result-<run-id>-log`, each up to 300 KB
gzipped. A log that cannot be kept is said in the judge's output and never changes
the verdict. Read one with:

    kubectl -n <namespace> get configmap eph-result-<run-id>-log \
      -o jsonpath='{.binaryData.server\.log\.gz}' | base64 -d | zcat

(`bridge\.log\.gz` for the bridge.) `collect` deletes these logs after
`log_keep_days` (5 by default), and the oldest first once all of them together
pass `log_keep_mib` (16 by default).

Two rules keep a PASS honest. A scalar expectation needs exactly one row and one
column; any other shape is INVALID, so row order can never hide a failing value.
An instance run also needs a held precondition backed by a core encounter record.
The core writes `log_encounter` for Wrath raids. A precondition using that source
must read the table and reject zero credits
(an expectation like `>= 0` is refused) and be bounded to this run, with
`time >= @t0` and the arranged instance's map as conjuncts of a flat AND chain in
a single plain SELECT (no OR, NOT, XOR, BETWEEN, parentheses, UNION or subquery,
so no row from an earlier run can satisfy it). The observation reads
`log_encounter` exactly once (no self-join) and both bounds apply to that one
alias, or are unqualified when it is the only table. A run with no core encounter
evidence is INVALID.

A trial about a saved character fights nobody: its instance is only a lock. Write
`lock: true` on the arranged instance, `bind` it, and read it with a `lock` start
precondition. The judge then asks for that lock in place of the boss credit:

```yaml
arrange:
  - instance: {map: "Molten Core", as: mc, bind: Og, lock: true}
observe:
  - {name: og-is-saved-to-the-arranged-copy, role: precondition, when: start, lock: mc}
```

The judge writes that query itself. It holds only when every member the entry
binds has a permanent save to that very instance on that map. It asks nothing
about the rest of the cast; a trial that needs them unsaved says so itself. Such a trial arranges no unlocked instance, and no condition of it may
speak of a fight (a boss, a clear, a kill, an encounter or its credit). Lint
refuses it otherwise, and so does the judge. The list of words does not know
every boss by name, so the reader of the pull request looks for one.

In the dungeons and raids of the old world that table stays empty, so a decree that
reads it there can never pass. Lint refuses it. A check that compares to a time from
it is worse: it never matches, and `rows: 0` holds whatever happened.

Use a typed `encounter` end precondition instead. Its alias must identify the decree's
only arranged instance of the boss's map, bound to a member of the cast. The judge reads
the same instance save before any act and again at the end. A missing or malformed
save or a selected encounter that is already DONE before the first act makes
the run INVALID. The precondition holds when a selected encounter reaches DONE
in that instance.

- `encounter: {instance: brd, boss: Magmus}` reads the Iron Hall state in Blackrock
  Depths.
- `encounter: {instance: mc, boss: "Majordomo Executus"}` requires the core state
  set when the last add dies and Majordomo surrenders.
- `encounter: {instance: mc, boss: Ragnaros}` requires the core state set on
  Ragnaros's death.
- `encounter: {instance: mc, boss: "Any Molten Core boss"}` accepts any of the ten
  Molten Core encounters on an instance where all ten began incomplete.
- `encounter: {instance: brd, boss: "Any Blackrock Depths boss"}`, and the same for
  Blackfathom Deeps, Blackrock Spire, Deadmines, Maraudon, Razorfen Downs, Scarlet
  Monastery, Stratholme and Uldaman, reads the instance's `completedEncounters`
  mask instead of its save. The core sets one bit of that mask per
  DungeonEncounter.dbc credit, and which bit is which boss is not known here, so
  any bit counts. The mask must start at zero.

For one named boss outside that list, add a precondition on `creature_respawn`
joined to `acore_world.creature` for the arranged instance: the core writes that row
when the creature dies. It is no exact clock: `respawnTime - spawntimesecs` is the
death plus the time the corpse may lie there, up to 300 seconds for an elite. In a
comparison take the side that cannot help the trial, or read the module's own `boss`
row in `overseer_dungeon_run_event`, which stands to the second.
It stands beside the typed `encounter`, which the judge still asks for.

The judge finds the API server from the pod's `KUBERNETES_SERVICE_HOST` and
`KUBERNETES_SERVICE_PORT`; without them it prints an INVALID verdict and exits 2,
because there is nowhere to write the result.

## Runner: submit, dispatch, collect, report

Runner commands read one settings file, never the repository: copy
`ephemeral/eph.config.example.json`, fill it in, and pass `--config` or set
`EPH_CONFIG`. It names the namespace, the nodes a world may use (each with its
client-data claim and a world cap), the nodes that are never used, and the
digest-pinned tools image. A missing or malformed file is an error.

    python3 -m ephemeral submit [--arm both] [--node N] --control-worldserver REF --control-dbimport REF --control-pin SHA
        [--control-playerbots-prefix NAME] [--control-drop-keys A,B,C] data/decrees/<name>.yaml
    python3 -m ephemeral submit --control auto --control-history FILE data/decrees/<name>.yaml
    python3 -m ephemeral dispatch [--once] [--owner NAME]
    python3 -m ephemeral dispatch --stop --owner NAME
    python3 -m ephemeral withdraw <batch-id>
    python3 -m ephemeral collect [--dry-run]
    python3 -m ephemeral report <batch-id> [batch-id ...] [--dry-run]

`submit` lints the decree, reads the Job skeleton ConfigMap and the base realm's
running image digests and override files, merges the decree's config onto them
(every changed key becomes a fidelity delta), and creates one SUSPENDED Job per
run plus a ConfigMap of that run's inputs, owned by the Job. It starts nothing.
It refuses: a decree that does not lint, an image other than `follow-dev` or a candidate, a
bridge-on decree whose template has no bridge sidecar, a control arm without
a control worldserver image (with `bridge: on`, also without `--control-bridge`), and a fix that is wrongly present or absent in an arm's image
(checked by asking GitHub whether the fix commit is an ancestor of the commit
each image was built from; a `TODO` commit is recorded as unchecked, and an
unchecked decree can never close or disprove anything). It saves a submission
record under the results directory.

If the fix commit diverges from an image pin, `submit` also checks the fix
repository's default branch. An off-branch commit is refused by name, with
the associated pull's merge commit when GitHub reports one for a merged pull.
Use the squash merge or default-branch port in `fix.commit`, then resubmit;
an open pull's test merge is not a shipped fix. An unknown reachability result
refuses verification rather than declaring the commit off branch.

`dispatch` is the only thing that starts worlds. One instance runs at a time,
enforced by a Kubernetes Lease. Each pass it unsuspends the oldest queued Job
that fits: the node is allowed and under its world cap, the namespace quota has
room, and the node would keep at least 20 percent of its disk free after the
Job's disk and every recently started world's disk are counted. The dispatcher
checks CPU and memory requests, plus pod count, memory limits, and ephemeral
storage requests and limits when the quota sets them. It reserves quota for
worlds started in the current pass and worlds whose Jobs have yet to report an
active pod. A newly admitted pod can count twice until its Job catches up.
Missing quota status or node disk statistics keep the Job suspended.
A small Job may skip a larger one that does not
fit, but nothing skips a head that has waited 30 minutes. Runs after the first
control and treatment pair start only if the pair was control FAIL then
treatment PASS; any other first pair stops the batch and removes its waiting
Jobs. A waiting run older than 15 minutes whose batch has a first run with
neither a Job nor a result gets an INVALID result and is removed, because
nothing could release it. A finished Job with no result gets an INVALID result recorded for it.
That result names the first container that exited non-zero, or the first that
never finished, and keeps `logs`: the last 40 lines of that container and of the
`seed` and `seed-conf` steps, read before the Job and its pods go (this needs
`get` on `pods/log`). A Job that hit its deadline has no pod left, and `logs`
says so. A judge INVALID at an `online: cast` precondition keeps the module log lines that name
each missing member, and `collect` prints every INVALID run's reasons under its
batch line, so the runner log says why after the result ConfigMap is pruned.
A started Job whose pod has waited on an image pull failure (`ErrImagePull`,
`ImagePullBackOff`, `InvalidImageName`, `ErrImageNeverPull`) for longer than the
runner setting `image_pull_grace_seconds` (default 600) gets an INVALID result
naming the container and image, and is deleted, so its node slot and quota come
back on the same pass instead of at the Job's deadline. This reads the
namespace's pods; if they cannot be read, the pass goes on without the check.

A started Job whose pod the scheduler refuses for memory for longer than
`unschedulable_grace_seconds` is suspended again, with the reason in its
`eph/requeued` annotation. It is waiting, not lost: the rest of its batch stays
queued, and it can start again from the next pass.

A node's `max_worlds` of 0 drains it: nothing starts there, and its queued Jobs
move to a node that admits them, as below. Use it for a node whose label,
client-data claim or memory cannot hold a world, so its queue does not wait
for the 24 hour age-out.

When a node's entry moves to a new client-data claim, its queued Jobs still name
the old claim, which no configured node names any more. Such a Job can never
start where it is, so it moves the same way, to any node that admits it. A Job
on a node listed in `never_nodes` stays where it is.

A queued Job is bound to a node by its client-data claim, fixed at submit time,
and a suspended Job's volumes cannot change. When the Job's own node refuses it
for a node reason (at its world cap, short of disk, short of memory) and another
configured node that takes its class would admit it on this pass, the dispatcher
moves it: it deletes the Job with its dependents orphaned and waits for the name
to be free, so the run ConfigMap survives, creates the Job again under the same
name with the other node's claim, still suspended, and starts it. Nodes with the
most free world slots are tried first. If the create fails, the Job is created
again on its old node. A quota refusal never moves a Job. A batch can therefore
run its arms on different nodes. The runner setting `relocate_waiting` (default
true) turns this off.

`withdraw` drops a batch that should not run (a wrong decree, a superseded fix
commit, a batch submitted twice) without `kubectl delete`. It creates one request
ConfigMap, `eph-withdraw-<batch-id>`, labelled `eph/withdraw`. On its next pass the
dispatcher deletes that batch's suspended Jobs, writes an INVALID result for each
run naming the withdrawal, then deletes the request. Runs already started are not
touched. A repeated request says "already requested".

The dispatcher also cleans up after itself. A suspended Job that has waited longer
than the runner setting `queue_max_age_seconds` (default 86400) is deleted with an
INVALID result naming the wait, so an abandoned batch cannot hold the queue head. A
run ConfigMap (`eph-run-<run-id>`) whose Job is gone and whose result exists is
deleted. Finished Jobs are left to the Job's own `ttlSecondsAfterFinished`.

The dispatcher's ServiceAccount Role is part of the cluster manifests, outside this
repository. `dispatch.DISPATCHER_RULES` lists what the code asks of the API, and a
test holds every call inside it. Compared with the earlier dispatcher, the new
permissions are `get` and `create` on `jobs`, in the ephemeral namespace only, for
moving a queued Job (`kubectl delete --wait` reads the Job until it is gone). The
Role must grant exactly these verbs and no others:

- `leases.coordination.k8s.io`: `get`, `create`, `update`
- `jobs`: `get`, `list`, `create`, `patch`, `delete`
- `configmaps`: `list`, `get`, `create`, `patch`, `delete` (`patch` and `get`
  are for the free-memory map `eph-node-memory`, see below)
- `pods`, `resourcequotas`: `list`, in the ephemeral namespace only
- `nodes`, `nodes/stats`, `nodes/proxy`: `get`, on the configured nodes only (the
  node's allocatable memory and address, and its kubelet's stats summary, which
  gives its disk and the working set of every pod on it)

In the cluster the dispatcher asks each kubelet for that summary itself, with
`nodes/stats` and a verified certificate (`ephemeral/kubelet.py`), and goes through
the node proxy when that fails. It logs which way each node is read when that
changes. The proxy's right reaches every pod on a node, so it goes once every node
is read directly.

The dispatcher reads each configured node's free memory once per tick, under the
lease, and publishes it to ConfigMap `eph-node-memory` (`free.json` holds `at`
and `free`, bytes per node or null when the node could not be read). The memory
gate uses the same figures. Free memory counts this namespace's unfinished pod
requests on the node, and every other namespace's pods by the working set the
summary reports, because the dispatcher does not list pods outside its namespace.
`submit` picks a node from that map and keeps config order when the map is
missing or more than 15 minutes old.

Each dispatcher also takes a local owner lock (`~/.ephemeral/dispatch.lock`, or
`EPH_LOCK`) recording the owner, pid and start time; the cluster Lease holder
carries the owner name too. `--owner` defaults to `EPH_OWNER`, else the parent
pid, so pass your own name. A second dispatcher is refused with exit code 3 and
the holder's owner named. A lock whose pid is gone, or that a running dispatcher
has not renewed for `--lock-max-hours` (default 6), is stale and is taken over
with a log line.

To stop your batch, run `python3 -m ephemeral dispatch --stop --owner NAME`. It
signals only the pid in the lock, and only when the owner matches; another
owner's dispatcher is refused. Never `pkill`, `killall` or any
kill by command-line pattern ("dl.sh", "ephemeral"): it can take down another
agent's dispatcher.

`dispatch --standby` is for a second dispatcher that should wait in the wings, such
as one running as a Deployment inside the cluster. When another dispatcher holds
the Lease it logs the holder once, checks every `--interval` seconds, and takes the
Lease by itself when the holder releases it or stops renewing it (after
`lease_seconds`). It starts nothing while it waits. `--once` ignores `--standby`
and still exits 3 on a held Lease. A dispatcher that ends cleanly (an interrupt or
SIGTERM) hands the Lease back, so a successor does not wait out its duration; a
killed process cannot, and its Lease simply expires. Inside a pod, leave
`kubeconfig` empty in the config: kubectl then uses the pod's ServiceAccount.
Handover from one dispatcher to another is: start the standby, then have the
current dispatcher's owner stop it (`dispatch --stop --owner NAME`). To go back,
stop the standby first, so its Lease is released, then start the other.

`collect` copies result ConfigMaps to the results directory, decides each batch
and posts. A decree with any run count other than 3 control and 3 treatment can
still post evidence (outcome `underpowered`, decided before any other outcome, so a
single FAIL or PASS in a small decree is never a disproof) but never changes a
label and never closes an issue. An issue closes only when the same decree FAILed on every control run
and PASSed on every treatment run, every run valid, the fix verified present in
the treatment image and absent from the control, the decree on the default
branch byte for byte, that decree's pull request approved by someone other than
its author or the posting App (each reviewer's latest formal review or approval marker decides, by time; a COMMENTED review changes nothing and any outstanding request for changes refuses).
The collector posts evidence for each distinct batch. The decree's `criterion`
must match the full text of exactly one issue checkbox.
Capitalization, whitespace, and an initial `Live:` label may differ. The
collector records that checkbox even when others remain open. Once no unchecked
boxes remain, it removes the label and closes the issue as completed. A missing
or ambiguous match leaves the issue body and state unchanged. An epic is never
closed. A disproven result comments,
removes the label and leaves the issue open. A treatment pass without a usable
control comments and leaves it open. A passing control and an INVALID run post
nothing to the issue. A decree not yet merged posts to its own pull request when
`--decree-pr` was given. The comment author is read back and must be the
configured App, and `collect` refuses to write unless `GH_TOKEN` and
`GH_CONFIG_DIR` are set.

After archiving, `collect` deletes a batch's result ConfigMaps once its evidence
is posted. Results from an unposted, decided batch are deleted only when older
than `result_keep_days` (14 days by default). Results from undecided or pending
batches are retained regardless of age. Results whose decree and run id appear
in no batch record are deleted only when archived and older than the keep
window. Decisions record whether evidence was posted; for older decision files,
collect checks for its existing evidence comment before recording that flag.
Deletion runs in `collect`, with no additional dispatcher permissions.
`--dry-run` archives results but deletes nothing.

`report` is the non-closing evidence path for decrees using numeric `proves`
and `box` fields. It accepts one or more batches from the same decree and posts
the decree id, batch ids, per-run verdicts, UTC start times and judge reason
lines. The box is ticked only when every
declared pair meets the decree rule (control `FAIL`, treatment `PASS`) and one
checkbox uniquely matches its exact text or prefix and every completed run has
a UTC start time. Missing or ambiguous boxes are reported without a body edit.
When the box ticks, the comment opens with a `## Ticket evidence` section that
quotes the box and the verdict, so the shared ticket evidence workflow, which
trusts the configured App, closes the ticket once no box is left. A batch that
falls short posts the table alone and the ticket stays open.
`--dry-run` prints the exact comment and makes no issue changes. This command
never closes an issue; the shared workflow does.

The runner config names each class template in `template_images`. A dated tag
(`host/path:lean-<stamp>`) is used as written. `host/path:newest` makes `submit` list the
repository, take the newest `<class>-<stamp>` tag, and run the template by its digest
(`host/path@sha256:...`); the digest is recorded as `template_image` in the submission,
so a run stays reproducible after the forge prunes old tags. The forge keeps only the newest
few stamps, so a pinned dated tag goes stale; prefer `newest`. For a private
template registry, set `template_pull_secret` to its pull Secret in the
ephemeral namespace. It defaults to the existing bridge pull Secret when
empty. Template discovery supports Basic and Bearer registry challenges and
verifies that the manifest is available by digest before creating Jobs.

The template is forged from the live realm: its characters and auth databases and its
world database are at the live schema, and its `updates` table holds each module SQL file
at its current hash. A control image is older, which breaks two ways, so the arms differ in
db-upgrade (the template's `db-upgrade.sh`, tokens `RESET_WORLD` and `UPDATES_MASK`):

- The control db-import, run on the characters database, re-applies a module SQL file edited
  since its build and fails ("Duplicate column name" for 2026_08_22_00_overseer_chat.sql), so
  the pod never booted (#2845). The control arm therefore updates the world database only
  (`UPDATES_MASK` 4); characters and auth stay at the live schema, which an older worldserver
  tolerates as long as the schema is additive.
- An older worldserver needs the world tables of its own era (the 2026-10-19 one died on a
  missing `acore_world.emotetextsound_dbc`, a table the live schema dropped). The control arm
  drops `acore_world` and its own db-import rebuilds it from the base files in the image
  (`RESET_WORLD` 1), a couple of minutes at boot.

The treatment arm runs the live db-import on all three databases as before (mask 7, no
reset). `--control-dbimport` is therefore required with `--control-worldserver`. Rejected:
a template per control era (a forge run and an image per control build) and seeding the
`updates` table so changed files are skipped (it hides a real schema difference).

The override files come from the live realm, so they carry its key names. A
control image built before the module renamed `AiPlayerbot.*` to `Playerbots.*`
has a `playerbots.conf.dist` that knows only the old names, and `seed-conf`
refuses the live keys by name. `--control-playerbots-prefix AiPlayerbot` writes
the control arm's playerbots keys (the baseline, the base file and the decree's
own `config:`) with that prefix; the treatment arm is untouched, and a fidelity
delta records it. Any other key the control dist lacks still fails closed; a key a
module added after the control build (its dist predates it) is removed from the control
arm's override files with `--control-drop-keys A,B,C`, which records a delta naming them.

`submit` also does this for the harness baseline keys on its own. When
`--control-worldserver` and `--control-pin` name the control build (or `--control auto`
selects a history entry without a `dist_inventory`, which supplies the entry's `pin`),
`submit` reads the module's `conf/mod_overseer.conf.dist` from the module repository at that
commit. A baseline key in the module's own group that the dist does not define (for example
`Overseer.Raid.RequireHeadClient` on a build that predates it) is removed from the control
arm's override files only, and one fidelity delta names the keys and the pin. The treatment
arm keeps them. A pin whose dist cannot be read refuses the submit and names the pin. Only
baseline keys are dropped this way: a key the decree's own `config:` sets, or one from the
base realm's override files, still fails closed in `seed-conf`, and keys of other modules'
dists or of a bridge-code fix's manual `--control-pin` (a bridge commit) are not checked.
`--control-drop-keys` still works and wins for the keys it names.

`--control auto` finds the control images instead of taking them by hand.
`--control-history FILE` is a JSON list of past image sets, newest first, that the deploy
side writes (never a file in this repository): each entry has `worldserver` and `dbimport`
digests and the `pin` it was built from, plus `bridge` and `bridge_commit` for a bridge
build, and `dungeon_clear_commit` (optional) for the mod-dungeon-clear commit the worldserver
was built from. `submit` takes the newest entry whose commit lacks the fix (the same ancestor check as
above; for a fix in this repository's bridge code, the entry's `bridge_commit`; for a fix in
mod-dungeon-clear, its `dungeon_clear_commit`; otherwise its `pin`) and whose
digests the registry still serves, fills `--control-worldserver`, `--control-dbimport` and
`--control-pin` (and `--control-bridge` from the set's `bridge` when the decree turns the bridge on) from it, and records the choice as
a fidelity delta. It refuses a `TODO` fix commit, an empty or unreadable history, and
explicit control image flags, including `--control-bridge`. Before creating any
Jobs, [submit](../ephemeral/submit.py) asks [the control selector](../ephemeral/controlauto.py)
to check the registry. It skips an entry whose worldserver or db-import digest
does not resolve, and also checks the bridge digest when the fix is in bridge code.
An entry whose commit field is missing or not a full sha is unchecked: it is neither picked nor taken as proof that the fix is absent. Until the history carries `dungeon_clear_commit`, `--control auto` refuses a mod-dungeon-clear fix with "could not be checked".
Submit errors when no entry both lacks the fix and passes those checks. For a
module fix with the bridge enabled, submit checks the selected entry's bridge
separately and errors if that digest is missing or no longer resolves.

#### A candidate build

`follow-dev` plays the server image the realm runs at that minute, so a new build could
be tried only after its roll. A decree can name one that the realm does not run yet:

    world:
      class: lean
      image: {candidate: {worldserver: "sha256:<64 hex>", dbimport: "sha256:<64 hex>"}}

- Only the two digests are named. The registry path is the realm's own.
- The commits are read from labels the build writes into each image, and so is the build's
  number. An image without them, or two images of two builds, is refused
  ([candidate](../ephemeral/candidate.py)). `--treatment-pin` is refused beside it.
- The treatment arm plays the candidate, its database image brings the copy up to date.
  The control arm of `--control auto` is the build the realm runs, when that lacks the fix,
  its images still resolve and the world has no bridge; else it is chosen from the history
  as ever. The settings are the realm's of today: a setting that comes with the roll
  belongs into `world.config`.
- The result says "CANDIDATE, NOT THE REALM'S" in its first line. Whatever the outcome,
  no box is ticked, no label changes and no issue closes: a build that was not live is no
  proof about the realm.
- It goes first: its turn comes before every older ticket's, and its worlds start before
  the ones that already wait. No running world is stopped for it.
- Once the realm runs that build, submit refuses the candidate. Set `image: follow-dev`
  again; the changed text is a new trial and proves in the usual way.

The no-control rule (#3596). When every history entry with a readable commit
holds the fix, the fix predates the whole history and no control can ever be
found, so retrying each tick changes nothing. Submit (`--arm both`, the runner's
default) then runs the treatment arm alone and records `no_control: true` and a
fidelity delta. The decision for such a batch is `disproven` on a valid treatment
FAIL, `pass-uncontrolled` on three PASSes (evidence posted, the issue stays
open), and `unclear` on an INVALID run. It is never `proven`. The batch record
also stops the decree from coming due again. An entry whose fix state could not
be checked still refuses, because one unreadable comparison does not show that
the fix predates every set.

A trial can need more of an image than the fix: a scene that no image could play
before some later commit. Its control would then fail, or stay INVALID, for want of
the scene and not of the fix, and a control that fails for the wrong reason is a false
proof. `needs` names that later commit, in the fix's own repository, and `why` says what
an older image cannot do. An image that holds `needs.commit` holds everything before it,
the fix included, so no control can exist and the no-control rule above applies. Submit
checks both halves: it refuses when `needs.commit` does not hold the fix (a control may
exist then), when that cannot be read, and when the treatment image does not hold
`needs.commit`. The evidence on the issue says "control arm: none, because" and the reason.
A raid ordered from outside is such a scene: before mod-overseer #1545 a raid formed only
when a game client was attached to its leader, and a proving world attaches none.

A history entry can carry a `dist_inventory` from its exact worldserver image. It
records the entry's complete `worldserver` digest reference, `platform: linux/amd64`,
and `groups`, a mapping from override-group names to the configuration keys in
each distribution file. An absent module file has no group entry. The inventory
contains key names only.

Build the inventory from a trusted filesystem export of that digest and platform:

    crane export --platform linux/amd64 "$CONTROL_REF" "$CONTROL_TAR"
    python3 -m ephemeral.controlconfig --worldserver "$CONTROL_REF" --archive "$CONTROL_TAR"

Store the emitted JSON under `dist_inventory` in the matching history entry.
The caller pairs the archive with its digest and platform when exporting it.
The archive reader uses the reference configuration files inside the built image.

For a selected entry with an inventory, `submit` uses the image's playerbots
prefix and removes unsupported inherited overrides from the control. It refuses
the submission when a baseline or decree key is unavailable, or when a configured
module has no matching distribution file. Each drop records the image, group and
key in the fidelity deltas. An inventory and manual drop or prefix flags cannot
be combined. History entries without an inventory use the existing manual
`--control-drop-keys` and `--control-playerbots-prefix` options.

With `world.bridge: "on"` the template's bridge sidecar is kept, at the arm's own
image: the control arm's is `--control-bridge` (the build before the fix), the
treatment arm's is the base realm's running bridge image unless
`--treatment-bridge` names one. Both are digests. The sidecar runs headless (no
Discord token, no external keys), talks only to the pod's loopback database, and
adds its requests to the world's, so the dispatcher counts it. With `bridge: "off"`
the sidecar and its pull secret are removed and the Job is the one it was before.

For a fix in this repo's bridge code, each arm's fix presence is read from the
commit baked into that arm's bridge image (its `OVERSEER_COMMIT`, found through
the image registry with the namespace's `ghcr` pull secret and checked against
the image digest), so no pin needs typing. `--control-pin` and `--treatment-pin`
still win when given; an image whose commit cannot be read is recorded as
unchecked.

Not built: requeueing an INVALID first pair (resubmit instead) and PR-built images.

## Travel-guard scenarios

Set a named cast member's operator guard to its seeded homebind with
`travel_guard: {who: Grug, enabled: true}` in a timed act. The roster aim must
start empty. A later act with `enabled: false` clears the exact value written by
the same run. Each act records the value and the time it fired. Generic seed SQL
still refuses roster writes.

Use a list under `arrange.group.members` to group distinct cast entries with
different starting positions or homebinds. A single selector continues to work.
A group of more than five is written as a raid group, and so is a smaller one with
a member who stands on a raid map: the core lets only a raid group into a raid.
What counts is where the decree places the living member or the ghost: a group whose
member lies dead inside a raid with the ghost outside stays a party.

## Rehearsal world: a raid night (#2574)

A rehearsal world is a long-lived ephemeral world for raid machinery. Its
databases are a logical copy of the realm's, so forty copied characters can
form a raid, walk to the door and pull while the realm plays on. It reuses
everything above: the same images, the same guard and the same headless judge.

- Any setup that gives a character something (levels, gear, money) goes only
  through the seed guard (`ephemeral/guard.py`). The guard requires the
  namespace's `ephemeral` label, the harness line `grants: enabled`, and exactly
  one row in the marker table `ephemeral_world`. The realm's databases have no
  such row, and the step that makes the copy has to write it.
- `tests/test_eph_grants_flag_scope.py` fails if any deployment file other than
  `data/ephemeral/config.example.env` and `data/rehearsal/config.example.env`
  (`rehearsal.GRANT_FLAG_HOMES`) carries that harness line or its variable.
- Nothing flows back. A rehearsal world must hold no credential for the
  realm's database and must have no endpoint a game client can reach.

`ephemeral/rehearsal.py` turns one raid night's rows into the ticket's measures.
It reads `overseer_dungeon_run_event`, `overseer_loot_council`,
`overseer_travel_refusal` and `overseer_raid_seat` through the guard's read-only
`query()`, using the SELECTs in `rehearsal.READS`:

- raid formed to all inside: the `FORM -> ASSEMBLE` phase row to the
  `ENTER -> HOLD` row, plus the raiders the `ASSEMBLE -> ENTER` row counts at
  the door;
- each wipe, numbered by attempt, and its recovery time: from the wipe row to
  the next phase row out of `RECOVER`;
- first pull to first boss: from the first `HOLD -> CLEAR` row to the first
  boss row. The rows cannot split trash from the boss fight, so this time
  covers both;
- the loot council's drops on the raid map during the night, counted by status
  and by who decided each one, with how long each decision took;
- stall rows (`regroup`, `dc_skip`, `stalled`, `staging_stall`) counted by kind,
  and the travel refusals of seated raiders during the night.

`rehearsal.report_lines` writes the measures as plain sentences for the ticket.
`eph rehearsal-report ROWS.json --family NAME` prints them: `ROWS.json` holds
`events`, `loot`, `refusals` and `seats`, each the rows of the `READS`
statement of that name.

`eph grants-scope` runs the grant flag's scope rule
(`rehearsal.grant_flag_carriers`) on a checkout and exits 1 when a deployment
file outside the two example configs carries the flag.

Not built here: the copy step, the rehearsal namespace and the harness that
seats forty characters. Like the world itself, they live outside this
repository.
