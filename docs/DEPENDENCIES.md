# The realm's upstream modules and what they already ship

The worldserver this project drives is built from a core plus six modules, each
pinned to a commit. Two of those modules are forks (`quadseven/mod-playerbots`
and `quadseven/mod-dungeon-clear`), so nine upstream sources are tracked in
total. The largest, the playerbots module, already ships raid strategies
(Molten Core included), class and role AI, gathering, travel and questing. A
behaviour that looks missing from the bots may already exist in a pinned module
or upstream. Check before you write or file one.

Vendored pin SHAs below match `UPSTREAM-PINS.env` (a test fixture snapshot;
authoritative build pins live in the infrastructure repository). Audited head
SHAs reflect the read-only upstream audit on 2026-12-13.

## The rule

1. Before you write or file a bot behaviour, search the pinned module's source
   for an existing mechanism: its strategy, trigger and action creator tables,
   its `conf/*.conf.dist`, and the directory for that area.
2. Never copy a commit from memory. The realm's build pins each module to a
   commit; ask the operator or read the build's pins file.
3. Read the source at the pinned commit, not the default branch. The playerbots
   and dungeon-clear modules are forks and differ from upstream.
4. A mechanism that exists but is switched off is a config key, not a feature.
5. Where you did not read the code, say "not read".

## The modules

| Repo | Branch | Vendored pin / fork base SHA | Audited HEAD SHA (2026-12-13) | Delta | Purpose and dev-realm status |
|---|---|---|---|---|---|
| `mod-playerbots/azerothcore-wotlk` | `Playerbot` | `47960183bb03b83e8943eb2f0f39c16df9710c9d` | `03fe795879c9b076116d7fcbc19499dfc871a48c` | +1,278 unread | Core fork with playerbots hooks (game server, boss scripts, auction house, mail, trainers). On dev realm: yes. |
| `quadseven/mod-playerbots` | `master` (pin on `rebase-2026-10-19`, merge-base `7bae1b5c`) | `013ecfd1f5d8003ca7105667fe9eae65096cc9f8` | `07214b147af1e39f5001b478104df200d34b0212` | +9 unread | Fork of playerbots AI engine (strategy engine, ten classes, raid and dungeon strategies, RPG, gathering, travel, quests, loot, trading, guild tasks). On dev realm: yes; instance strategies apply on map entry. |
| `mod-playerbots/mod-playerbots` | `master` (fork upstream) | `07214b147af1e39f5001b478104df200d34b0212` (fork HEAD; merge-base `7bae1b5c`) | `b7425db68d1704f5630de7ade62395b6551fd643` | +179 ahead of fork HEAD (+107 ahead of `40884e9c`) | Upstream playerbots repository (21 raid folders including AQ40 and ZG, 21 dungeon folders, updated config keys). Tracked read-only; not built directly. |
| `quadseven/mod-dungeon-clear` | `quadseven/prod` (default; stale `master` at `2c60c335a02890d770f5cb4bb95d9b74e766cb3e` is 171 behind) | `b9bdae002a2bb2fbfc464075819c85a2a793e426` | `6ef804b3b8b731711f79e9f73b35074950562517` | +189 unread | Fork of dungeon-clear module: tank bot leads a party through a dungeon (navmesh routing, trash pulls, scripted events, looting, resting, resurrection). On dev realm: yes. |
| `jrad7/mod-dungeon-clear` | `master` (fork upstream) | `6ef804b3b8b731711f79e9f73b35074950562517` (fork HEAD) | `92b250f98829f3334f29fe9f68fef7e21f7d141e` | +47 ahead of fork HEAD | Upstream dungeon-clear repository. Tracked read-only; not built directly. |
| `DustinHendrickson/mod-ollama-chat` | `main` | `8ba5e791f0a84ee04636f0b19b62d3c4aff3dce1` | `906eb2a45f5b3b815a281977005371193517eb32` | +21 unread | LLM chat voice for bots (personalities, chat memory, sentiment, event and guild chatter). On dev realm: yes; event and guild chatter on, whisper replies off. |
| `noisiver/mod-junk-to-gold` | `master` | `2134690bb03899e5c9e44d0682e8e6abf0bbbaf2` | `2134690bb03899e5c9e44d0682e8e6abf0bbbaf2` | 0 unread | Sells grey loot on pickup via one loot hook; grey items become money and are destroyed. On dev realm: yes. |
| `NathanHandley/mod-ah-bot-plus` | `master` | `f685832994c825f90aa5a3dc0e1620aa568e875b` | `f685832994c825f90aa5a3dc0e1620aa568e875b` | 0 unread | Auction house bot (seller, buyer, pricing and listing rules). On dev realm: installed, seller intentionally not used (below). |
| `quadseven/mod-overseer` | `main` | `7a5964678b4f591077f9c403e6b61413222c5e59` | `ae2cae0ff7e7c6878cd3558958686b30c1177fbe` | +54 unread | This project's control plane inside the worldserver (`overseer_command` verbs, run drivers, recovery, snapshots and records). On dev realm: yes. |

## Audit read scope (2026-12-13)

Every tracked upstream source has an explicit read-versus-not-read boundary so
readers know what was inspected directly versus inferred only from commit logs:

- **`mod-playerbots/azerothcore-wotlk`**:
  - Read: commit log summary between `47960183bb03b83e8943eb2f0f39c16df9710c9d`
    and `03fe795879c9b076116d7fcbc19499dfc871a48c` (notable PRs and commit
    titles).
  - Not read: full C++ core diffs, individual boss script implementations,
    `SpellHistory` internal call sites, and RA/SOAP listener code.
- **`quadseven/mod-playerbots`**:
  - Read: at pin `40884e9c135c1daf27ffd894a6047502a5701130`, the README,
    `AGENTS.md`, `conf/playerbots.conf.dist`, the file tree, the Molten Core
    files, the raid and dungeon trigger tables, and
    `PlayerbotAI::ApplyInstanceStrategies`; plus commit log through fork
    `master` HEAD `07214b147af1e39f5001b478104df200d34b0212`.
  - Not read: class rotations, `AiFactory`, the travel manager, non-MC raid
    action bodies, and full C++ diffs for the 9 unread Molten Core commits on
    fork `master`.
- **`mod-playerbots/mod-playerbots`**:
  - Read: commit log summary, `src/Ai/Raid/` directory listing, and
    `conf/playerbots.conf.dist` diff between
    `40884e9c135c1daf27ffd894a6047502a5701130` and
    `b7425db68d1704f5630de7ade62395b6551fd643`.
  - Not read: full C++ implementations of the AQ40, ZG, Majordomo, Onyxia,
    Ebonroc, Nefarian, `SpellHistory`, and travel-stuck changes.
- **`quadseven/mod-dungeon-clear`**:
  - Read: branch heads (`quadseven/prod` at
    `6ef804b3b8b731711f79e9f73b35074950562517`, stale `master` at
    `2c60c335a02890d770f5cb4bb95d9b74e766cb3e`), commit log summary, and
    config key diff from pin `b9bdae002a2bb2fbfc464075819c85a2a793e426`.
  - Not read: full C++ navmesh routing, combat regroup, and dungeon-specific
    workaround implementations across the 189 unread commits.
- **`jrad7/mod-dungeon-clear`**:
  - Read: commit log summary between fork HEAD
    `6ef804b3b8b731711f79e9f73b35074950562517` and upstream `master` HEAD
    `92b250f98829f3334f29fe9f68fef7e21f7d141e`.
  - Not read: full C++ source diffs for the 47 upstream commits.
- **`DustinHendrickson/mod-ollama-chat`**:
  - Read: commit log summary and `conf/` key diff between pin
    `8ba5e791f0a84ee04636f0b19b62d3c4aff3dce1` and `main` HEAD
    `906eb2a45f5b3b815a281977005371193517eb32`.
  - Not read: C++ HTTP client transport, prompt assembly, RAG storage, and
    party-chat continuity implementation details.
- **`noisiver/mod-junk-to-gold`**:
  - Read: repository HEAD check confirming parity at
    `2134690bb03899e5c9e44d0682e8e6abf0bbbaf2` (0 unread commits) and module
    config presence (none).
  - Not read: C++ loot-hook implementation beyond verifying single-hook scope.
- **`NathanHandley/mod-ah-bot-plus`**:
  - Read: repository HEAD check confirming parity at
    `f685832994c825f90aa5a3dc0e1620aa568e875b` (0 unread commits) and config
    key names.
  - Not read: C++ auction seller, buyer, and pricing loop implementations.
- **`quadseven/mod-overseer`**:
  - Read: commit log summary and config/feature surface between pin
    `fe0ca8f3c9f6e30c144b81fb2aeb19ba3b01db5d` and `main` HEAD
    `ae2cae0ff7e7c6878cd3558958686b30c1177fbe` (plus `src/mod_overseer.cpp` at
    the pinned submodule commit where unit tests inspect it).
  - Not read: full C++ diffs for all 61 unread commits beyond feature and
    config summaries.

## What the playerbots module ships

The pinned fork (`quadseven/mod-playerbots` at
`013ecfd1f5d8003ca7105667fe9eae65096cc9f8`) is what the realm builds. It is
`40884e9c` and four commits of `rebase-2026-10-19`: the Garr and Ragnaros rules.
Fork `master` (`07214b147af1e39f5001b478104df200d34b0212`) carries 9 Molten
Core commits ahead of `40884e9c`, and upstream `mod-playerbots/mod-playerbots`
(`b7425db68d1704f5630de7ade62395b6551fd643`) is 179 commits ahead of fork HEAD
(+107 ahead of `40884e9c`).

- **Strategy system.** Each bot has an engine per state (combat, non-combat,
  dead, react). An engine holds strategies; a strategy is a list of triggers
  with the actions they fire. A bot gets a strategy from the factory defaults
  at login, from the config keys `CombatStrategies`, `NonCombatStrategies` and
  `ReactStrategies`, from chat commands (`co +name`, `nc +name`), from bridge
  orders, and on entering an instance. A runtime toggle is lost on restart.
- **Instance strategies.** With `ApplyInstanceStrategies = 1` (the dist
  default) the bot's map id selects a strategy on entry: 409 `moltencore`,
  249 `onyxia`, 469 `bwl`, 509 `aq20`, 533 `naxx`, 532 `karazhan`, 534 `hyjal`,
  544 `magtheridon`, 548 `ssc`, 550 `tempestkeep`, 564 `blacktemple`,
  565 `gruulslair`, 568 `zulaman`, and Wrath and TBC dungeon maps.
- **Raid folders** (`src/Ai/Raid/`): 21 raid folders on upstream `master`
  (`b7425db68d1704f5630de7ade62395b6551fd643`): MC, Ony, BWL, Aq20, Aq40, ZG,
  Naxx, Kara, Gruul, Mag, SSC, TK, Hyjal, BT, ZA, EoE, OS, VoA, Uld, RS, ICC.
  Upstream added the AQ40 raid strategy (PR 3055, `889e9dd6`) and ZG Thekal
  trio (PR 2990, `12a21829`), expanding the set from the earlier 19 folders at
  the pin to 21.
- **Molten Core, by trigger name and fork updates.** Shadow or fire resistance
  for Lucifron, Magmadar, Gehennas, Garr, Baron Geddon, Sulfuron, Golemagg,
  Majordomo and Ragnaros; the living bomb carrier moves from the group; Baron
  Geddon's inferno makes the group move away; Shazzrah ranged move away;
  Golemagg main tank, assist tank on the Core Ragers, boss marking, magma
  splash back off and healer position; core hound marking; move out of lava.
  Each resistance trigger fires only for the first living paladin in the raid
  who knows that aura, and its action adds the matching paladin
  resistance-aura strategy and casts the aura (`BossAuraTriggers.cpp`,
  `BossAuraActions.cpp`). Nothing in that path reads a resistance gear set;
  gear planning for the raid lives in this repo's `fireplan.py` and
  `raidsupply.py`.
  - **Fork `master` additions (`07214b147af1e39f5001b478104df200d34b0212`, +9
    commits ahead of pin):** Magmadar Tremor Totem per melee party (PR 17,
    `07214b14`), which resolves the earlier Magmadar fear gap, plus 8 Ragnaros
    commits (PRs 6-14: knockback melee hold, Charge/Intercept/Feral Charge tank
    return, taunt off thrown tank, Lava Burst vent spacing, Sons of Flame tank
    pickup, wall spot probe, healer ramp positioning, and emerge threat hold).
- **Other raids, by boss and upstream updates.** Onyxia: tail, deep breath,
  whelps, eggs. BWL: Razorgore, Vaelastrasz, Broodlord, the three drakes,
  Chromaggus, Nefarian. Naxx: every wing boss. Kara, Gruul, Magtheridon, SSC,
  TK, Hyjal, BT, ZA, Ulduar, Ruby Sanctum and Icecrown also have per-boss
  triggers.
  - **Upstream `master` additions (`b7425db68d1704f5630de7ade62395b6551fd643`):**
    AQ40 raid strategy (PR 3055, `889e9dd6`), ZG Thekal trio (PR 2990,
    `12a21829`), Majordomo reflection/damage-shield holds plus healers-first
    (PR 2980, `df6d0b0`), `SpellHistory` cooldown migration (PR 3095,
    `6d12c7b8`), raid attack-hold rework (PR 3040, `2f108b4c`), Onyxia P3 hold
    (PR 2995, `faafeee4`), Ebonroc tank swaps (PR 3071, `4f0209dd`), Nefarian
    Bone Constructs (PR 3021, `d68a82b9`), party dispel range limit (PR 3062,
    `82c90543`), opening clams and loot-creating junk (PR 3058, `51688454`),
    and excluding combat time from travel stuck teleports (PR 3032,
    `70125594`).
- **Config changes upstream (`40884e9c..b7425db6`).**
  `Playerbots.AutoGreaterBlessings` default changed from `1` to `2`. Added
  keys: `BlessingRefreshThresholdSeconds`,
  `AutoPickTalentsForPlayerControlledBots`, `CollectDetailedQuestStats`,
  `ProbTeleToQuestGivers`, `RandomBotCountMode`, `RandomBotCountMinTime`,
  `RandomBotCountMaxTime`, `RpgTargetSearchDistance`. Removed keys:
  `EnablePeriodicOnlineOffline`, `PeriodicOnlineOfflineRatio`,
  `MinRandomBotInWorldTime`, `MaxRandomBotInWorldTime`,
  `PermanentlyInWorldTime`.
- **Dungeon folders** (`src/Ai/Dungeon/`): Wrath AN, AK, CoS, DTK, FoS, GD, HoL,
  HoS, Nex, OC, PoS, TOC, UK, UP, VH; TBC AC, Mech, MgT, Ramp, Seth, UB.
  Classic dungeons have no folder; mod-dungeon-clear covers them.
- **Class AI.** `src/Ai/Class/` for death knight, druid, hunter, mage, paladin,
  priest, rogue, shaman, warlock and warrior.
- **Gathering, travel, RPG, quests.** `src/Ai/World/Rpg/` (new RPG strategy,
  gather, outdoor PvP), gather node manager, travel manager and travel actions,
  quest strategies, fishing and sell actions. Behaviour not read. Keys:
  `EnableNewRpgStrategy`, `RpgStatusProbWeight.*`, `AutoDoQuests`,
  `EnableRandomBotTrading`, `EnableGuildTasks`.
- **Random-bot population.** See [class selection and leveling](research/random-bot-population.md)
  for how factory refills and Overseer retirement affect the classic realm census.
- **Key prefix.** The keys are `Playerbots.*`. Older docs say `AiPlayerbot.*`.
- **Random-bot gate.** Many upstream systems return early unless the bot is a
  random bot. Roster characters use named accounts, so they are not. Check that
  gate first when an upstream feature "does not run" for roster characters.

## Molten Core live verification

Use the [clean-pull death check](MOLTEN_CORE_LIVE_PROOF.md) for the remaining
live criterion in [#2594](https://github.com/quadseven/wow-overseer/issues/2594).

## Auction house

The auction house is a real economy: only listings that real bot characters post
from what they gathered, crafted or looted. The auction house bot module is
installed and its seller and buyer are off by default and not configured on the
dev realm, so an empty house is expected. Do not enable it or propose generated
listings. The playerbots module has no live auction posting strategy; its one
auction-posting function (`StoreLootAction::AuctionItem`) has no caller and no
header declaration at the pin, so no bot posts.

## The other modules

- **`mod-playerbots/azerothcore-wotlk` (`Playerbot`).** 1,278 unread commits
  between pin `47960183bb03b83e8943eb2f0f39c16df9710c9d` and
  `03fe795879c9b076116d7fcbc19499dfc871a48c`. Notable upstream changes:
  `SpellHistory` cooldown port (PR 28578, `4a0701f`), RA/SOAP IP allowlists
  (PR 28606, `7088398`), Onyxia script modernization (PRs 27762-28273),
  Scholomance Dawn's Gambit (PR 28616), BRD script refactor (PR 28605) and
  Black Vault (PR 26973), and BWL suppression traps (PR 27774).
- **`quadseven/mod-dungeon-clear` (`quadseven/prod` default branch) and
  `jrad7/mod-dungeon-clear` (`master` upstream).** `.dc on` in a party led by a
  bot tank. Pinned keys: `DungeonClear.Enable`, `RestHealthPct`, `RestManaPct`,
  `SmartRest*`, `PostCombatRez`, `StrandedRecovery`, `Pull*`, `CombatRegroup*`,
  `HealReposition*`, `LootMinQuality`, `DungeonQueueFill.*`.
  - **Fork `quadseven/prod` (`6ef804b3b8b731711f79e9f73b35074950562517`, +189
    unread commits; stale `master` at `2c60c335a02890d770f5cb4bb95d9b74e766cb3e`
    is 171 commits behind):** 24 new config keys (`BgQueueFill.*`,
    `BossNeighbourRadius`, `ClearBossNeighbours`, `DoorPauseExitSeconds`,
    `Lab.MaxParties`, `NoKillTimeoutSecs`, `PartyWaitAbsentGraceSecs`,
    `PartyWaitRegroupSecs`, `PartyWaitTimeoutSecs`, `PitRescueTeleport`,
    `PullOversizeHold`, `PullOversizeNeverPct`, `PullOversizeWaitSec`,
    `TestRun.Plan.*`), MC Ragnaros gossip fix (`0a3ef40`), keyring corpse stop
    on full bags (`5efdfc0`), `SpellHistory` cooldown API support (`10f9e0a`,
    `6610572`), Scholomance/LBRS/BRD fixes, partial-wipe watchdog stop, and
    between-pulls wait ceilings.
  - **Upstream `jrad7/mod-dungeon-clear`
    (`92b250f98829f3334f29fe9f68fef7e21f7d141e`, +47 commits ahead of fork
    HEAD):** Baron Geddon before Shazzrah in MC (`6f81199`), hold run end until
    last boss is looted (`0484801`), drop `DungeonClear.LeaderElection` in
    favor of playerbots main tank (`93f1a6e`), Karazhan DBC boss IDs
    (`1f683e8`), and `SpellHistory` shim (`92b250f`).
- **`DustinHendrickson/mod-ollama-chat` (`main`).** Pinned keys:
  `OllamaChat.Enable`, `Provider`, `Url`, `Model`, `MaxConcurrentQueries`,
  `EnableWhisperReplies`, `EnableRandomChatter`, `EnableEventChatter`,
  `EnableRPPersonalities`, `EnableSentimentTracking`, `EnableChatHistory`,
  `EnableRAG`.
  - **Upstream `main` (`906eb2a45f5b3b815a281977005371193517eb32`, +21 unread
    commits):** support for standard HTTP chat-completion and alternative HTTP
    LLM providers alongside Ollama (`262a77a`, `906eb2a`), removal of
    `CategoryWeight` (`a9966f3`), party-chat conversation continuity fixes
    (`92981d5`, `e31c5dd`), playerbots core build fixes (`cafa6f7`, `4e3d4c8`),
    and 100+ new config keys across `ApiKey*`, `BotConversation.*`,
    `Chatter.*`, `Cooldown.*`, `EmoteReply.*`, `EnvComment*`, `Memory.*`,
    `RateLimit.*`, `Relationship.*`, `Repetition.*`, `Roleplay.*`,
    `Snapshot.*`, and `Topic.*`.
- **`noisiver/mod-junk-to-gold` (`master`).** No config keys. Grey loot never
  reaches a bag or the auction house. At zero-unread parity between pin and
  audited HEAD (`2134690bb03899e5c9e44d0682e8e6abf0bbbaf2`).
- **`NathanHandley/mod-ah-bot-plus` (`master`).** Keys:
  `AuctionHouseBot.EnableSeller`, `GUIDs`, `ItemsPerCycle`, `Buyer.Enabled`,
  `ListProportion.*`, `AdvancedPricing.*`. At zero-unread parity between pin
  and audited HEAD (`f685832994c825f90aa5a3dc0e1620aa568e875b`).
- **`quadseven/mod-overseer` (`main`).** Pinned keys: `Overseer.Recruit.*`,
  `Raid.*`, `RequireClient`, `HeadlessRoster`, `Recovery.*`, `DungeonFinder.*`,
  `GuildFinder.*`, `PartyWalk.*`, `FarWalk.*`, `Hunt.*`, `Cross.*`,
  `Individual.Enable`, `Natural.*`.
  - **Upstream `main` (`ae2cae0ff7e7c6878cd3558958686b30c1177fbe`, +61 unread
    commits):** `Overseer.FamilyMenu.Enable` (`.family` read-only gossip menu
    for Bags, Gear, Overview, Bank, Skills, Talents, Quests, Recipes),
    `Overseer.DeathLoopHold` extended to rostered characters (`c31fb39`,
    `dbc932a`), camera viewpoint published to `overseer_watch_state`
    (`221319f`), and final-boss kill evidence persisted by raid tier and guild
    (`41039d0`).
