# wow-overseer

The Discord bridge and live web site for a World of Warcraft server run by bots.

Last checked against the code: 2026-11-07.

An operator steers playerbots on an AzerothCore server in plain language from Discord, and a live map and operations site show the world. [mod-overseer](https://github.com/quadseven/mod-overseer) runs inside the worldserver. This service writes its commands and renders what it records.

## What it does

1. An allowed Discord user addresses a bot, for example `@Name follow`. The bridge writes an `overseer_command` row that the module delivers.
2. Goals, guild runs, crafting, questing and raid preparation persist and advance on timers. Chatter is relayed to Discord.
3. A browser gets the live map, the operations app and an API. GET routes are listed in [docs/API.md](docs/API.md). `map_server.py` also takes POST on `/api/chat`, `/api/decree`, `/api/watch`, `/api/director`, `/api/frame` and `/api/streamclient` (the client host's report of whether each streamed character's game client is in the world, carried on every streamed card as `client`). The first three answer 403 unless the deployment sets `OVERSEER_OPERATOR_ACTIONS` on (the switch `GET /api/v2/operator` reports), and `/api/chat` holds at most two model calls at once, answering 429 past that; `/api/director` takes its own token.

## Quick start

You need an AzerothCore worldserver with mod-overseer loaded and its MySQL server reachable. Unverified: these commands were checked against the `Dockerfile` and code only, not run.

```sh
git clone --recurse-submodules https://github.com/quadseven/wow-overseer.git
cd wow-overseer
docker build -t wow-overseer .
docker run --rm -e MYSQL_HOST=db.example.internal -e MYSQL_ROOT_PASSWORD=change-me \
  -e OVERSEER_HEADLESS=1 wow-overseer
docker run --rm -p 8080:8080 -e MYSQL_HOST=db.example.internal \
  -e MYSQL_ROOT_PASSWORD=change-me wow-overseer python -u map_server.py
```

The first `docker run` is the bridge without Discord. The second is the site on port 8080.

## How it works

```mermaid
flowchart LR
  D[Discord] <--> B[bridge.py]
  B -->|overseer_command| DB[(characters DB)]
  M[mod-overseer in worldserver] -->|reads commands| DB
  M -->|overseer_snapshot, overseer_roster| DB
  DB --> B
  DB --> S[map_server.py]
  S --> W[Browser: map, app, API]
  B -.-> L[LLM endpoint]
```

`bridge.py` is the image entrypoint. The same image also runs `map_server.py` and the scheduled `tools/metric_watcher.py` collector with different commands.

## Run and test locally

`scripts/check-locally.sh all` runs both CI jobs. It needs `uv` and `python3` 3.12 or newer. These are the commands behind it:

```sh
git submodule update --init
python3 .github/scripts/check_mod_overseer_pin.py
python3 .github/scripts/check_fork_pin_parity.py
python3 .github/scripts/compile_check.py --min-python 3.12
uv run --no-project --python 3.12 --with-requirements tests/requirements.txt python3 .github/scripts/unittest_parallel.py
uvx ruff@0.15.10 check .
uvx ruff@0.15.10 format --check .
```

The pin check fetches the module's main branch, so it needs network access. The parity check skips with a message when it cannot read the private deploy repo, which is always the case in CI. Before a fork pin bump, run it locally with `--require`. A bare `unittest` run without the submodule and pinned requirements reports failures that CI never sees.

## Configuration

Settings are environment variables. These are the ones to set first.

| Setting | What it does |
|---|---|
| `MYSQL_HOST` | MySQL host (default `mysql`). |
| `MYSQL_ROOT_PASSWORD` | Database password. Required. |
| `DISCORD_BOT_TOKEN` | Discord bot token. Required unless headless. |
| `DISCORD_ALLOWED_USERS` | Discord user IDs allowed to give orders. Required unless headless. |
| `DISCORD_REPORT_USERS` | Discord user IDs limited to report orders. |
| `OVERSEER_HEADLESS` | `1` runs the bridge loops with no Discord connection. |
| `OVERSEER_CHANNEL_ID`, `CHAT_CHANNEL_ID` | Channels the bridge acts in. Empty means every channel. |
| `PORT` | Port of `map_server.py` (default `8080`). |
| `LLM_URL`, `LLM_MODEL` | OpenAI-compatible chat endpoint. The deployment sets the URL; the code fallback is a neutral placeholder. |
| `WOW_STREAM_BASE` | Base URL for stream links. The map deployment sets the endpoint; the code fallback is a neutral placeholder. |
| `WOW_STREAM_PREFIX` | Broadcast prefix for this realm. Empty means no videos. |

### Holding a family for manual control

To drive a family by hand, hold it with one row in `acore_characters`. The
bridge reads the row on every pass, so no restart is needed:

```sql
INSERT INTO overseer_operator_hold (family, reason, expires_at, source)
VALUES ('Grug', 'driving by hand', UTC_TIMESTAMP() + INTERVAL 4 HOUR, 'sql')
ON DUPLICATE KEY UPDATE reason = VALUES(reason),
  expires_at = VALUES(expires_at), source = VALUES(source);
-- release it
DELETE FROM overseer_operator_hold WHERE family = 'Grug';
```

`family` is the roster's `family` value, or `*` for every family.
`expires_at` is UTC; NULL holds until the row is deleted.

While a family is held, these write nothing for it and log
`held by operator: <reason>` at most every ten minutes:

- the campaign queue pass: the planner, the attunement and Hydraxian quest
  steps, the Upper Spire pass, the trade turn, dungeon quests, town first and
  the queue step itself
  (a queued entry is not stepped);
- the council (no scene and no goal, including the one after a restart);
- the activity choice;
- the leveling route.

The farm pass (family-wide and per member), and the bag, bank, mail, vendor and
craft passes keep working inside the job the family has. A hold undoes nothing already written, so set the job you want
from the console. `CAMPAIGN_PLANNER=off`, `ATTUNEMENT_STEP=off`,
`HYDRAXIAN_STEP=off`, `FLIGHTPOINT_STEP=off` and `JEV_MODE_ACTIVITY_CHOICE=off` switch their writer off
for every family from the next start. Either a switch or a hold is enough to
stop a writer.

## Status

Last checked 2026-11-07. The bridge and site run as two deployments in the `wow-dev` namespace, the only realm left. The site is reachable only on the operator's private network, through a reverse proxy.

"In code" means merged and covered by tests. "Seen live" would mean a merged pull request or ticket records proof on the realm. No line below claims "seen live", because no merged record here shows it. Open work: [Goal: our guild one-shots Ragnaros](https://github.com/quadseven/wow-overseer/issues/512).

### What works (in code)

- The Raid page shows a Road to Ragnaros card per guild, served by `GET /api/v2/ragnaros`: eight milestones A to H, a total over the measured ones, blockers sorted by seats short, and an attempt counter.
- Guild runs and the dungeon queue. A stall breaker steps a family down to an easier dungeon after a door stalls twice.
- Blackrock Depths is no longer locked behind a key it is the only source of, and a family's own run hands in the Ironfel quest at the Shrine.
- Vendor and bag fixes: a follower held for the leader past 30 minutes no longer blocks the family's vendor trip, a refused sale walk is asked again in 5 minutes, a master tailor keeps a stock of corps bags, and a full guild bank funds its next tab.
- The quest ledger no longer records reasons that the world database contradicts.

### In code, not acting

- The item plan (`itemplan.py`, [docs/ITEM_PLAN.md](docs/ITEM_PLAN.md)) decides keep, bank, give, sell, disenchant or auction per stack. Shadow logging uses `ITEMPLAN_SHADOW` (off by default). The GIVE executor has its own `ITEMPLAN_GIVE` switch (off by default) and uses the existing guild gift writer for tradable stacks.

### Does not work yet

- Neither family has run Blackrock Depths. A member frozen in combat far away stalls the start, and bags too full to leave town hold others back.
- Road to Ragnaros milestones D (classic dungeons cleared) and G (repair and summoning coverage) read "not measured" and stay out of the total.
- Sale walks cannot reach a vendor for many members.
- Many members are stuck. The live count is the Stuck metric, not a number written here.
- Tickets carrying the `awaiting-live-check` label still wait for proof on the realm.

### Other

- Stubbed: `services/strands-decider` is built and deployed at zero replicas. The realm roller job is suspended on an older image.
- Retired: the `wow` and `wow-hardcore` realms.
- Metric snapshots require a scheduled `tools/metric_watcher.py` process and a JSONL file shared with the site. Scheduled collection still needs runtime verification.

## Contributing

Changes land through a pull request. The ruleset requires `Grug - Chief` and `Grug - Elder`. `check.yml`, `build.yml` and `check.leak-scan.yml` are not required by the ruleset, but the merge gate in [AGENTS.md](AGENTS.md) binds them. `check.yml` runs on every pull request, but its tests and lint run only when a listed path changed; its `check verdict` job reports on every pull request either way. `build.yml` has a path filter, so a Markdown-only pull request builds nothing. Read AGENTS.md first: this repository is public.

## How it deploys

A merge deploys nothing.

1. A push to `main` that touches the image paths makes `build.yml` publish `ghcr.io/quadseven/wow-overseer:sha-<12>`. The image needs credentials to pull; an anonymous pull got 403.
2. A scheduled job in the private deploy repo checks every 20 minutes and opens a pin pull request for the new digest. It never merges, and it skips changes that stay out of the image.
3. Landing that pull request restarts the `wow-overseer` and `wow-map` deployments.

A worldserver roll is separate and logs every bot out. [docs/ROLLS.md](docs/ROLLS.md) is the whole procedure.

## Layout

- Repo root: flat Python modules, listed by hand in the `Dockerfile`.
- `app/`, `index.html`: the operations site.
- `apiv2/`: the versioned API.
- `tests/`: the unit suite.
- `tools/`, `scripts/`: maintenance and local checks. Only the scheduled metric watcher and its audit dependency ship in the image.
- `forge/`: builds the nightly `lean` and `full` database templates for ephemeral test worlds from the backup share. It is a build tool and does not ship in the bridge image.
  - Build one: `FORGE_REGISTRY=<your registry path> FORGE_BACKUP_PREFIX=<your dump file prefix> python -m forge build --class lean --backup-dir <read-only backup mount> --workdir <absolute scratch dir>`. `--dry-run` prints the steps and stops. Set both variables as in `data/forge/config.example.env`; `--workdir` must be an absolute path of letters, digits, `.`, `_`, `-` and `/`.
  - Needs on the host: Python 3.12 or newer, `mysqld` and the `mysql` client (8.4), `bash`, `gzip`, `tar`, `crane` for the push, and AzerothCore's `dbimport` (override with `--db-import-cmd`). It reads the backup share only and talks to a loopback MySQL it starts itself.
  - A world built from a template needs the existing client-data volume mounted read-only: the client-data image is only a downloader and holds empty directories. A `lean` world also needs `Playerbots.RandomBotAccountCount = 0` and `Playerbots.AddClassAccountPoolSize = 0` (`forge.scrub.LEAN_PLAYERBOTS_CONF`), or mod-playerbots creates and fills bot accounts at boot; `python -m forge lean-conf` prints them and a lean template's marker table records them in `required_conf`.
- `mod-overseer/`: pinned submodule, read as text by tests only.
- `patches/`, `UPSTREAM-PINS.env`: test fixtures, not build inputs.
- `services/strands-decider/`: a separate image.
- `systemd/`: units for the metric watcher.

## Docs

- [docs/API.md](docs/API.md): GET routes.
- [docs/ROLLS.md](docs/ROLLS.md): how to ship.
- [docs/OPERATIONS.md](docs/OPERATIONS.md): the Watcher camera, realm roller and metric snapshots.
- [docs/HISTORY.md](docs/HISTORY.md): where this repository came from.
- [docs/CLASS-SPELL-NAMES.md](docs/CLASS-SPELL-NAMES.md): regenerate the Standing card spell catalog.
- [docs/TOOL-MATERIAL-REQUESTS.md](docs/TOOL-MATERIAL-REQUESTS.md): tool request handling and purchase safeguards.
- [docs/FIDELITY.md](docs/FIDELITY.md): replay captured realm reads in CI and how expected outputs are derived.
- [AGENTS.md](AGENTS.md): rules for agents.
