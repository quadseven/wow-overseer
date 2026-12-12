# Fidelity suite

A change to the overseer is proven twice. [docs/LIVEPROOF.md](LIVEPROOF.md) proves it live, on a schedule, after it ships. The fidelity suite proves it offline, before it merges: realm reads captured once are replayed in CI through the real read path, and the output is held to what the realm credited. Ticket: #2281.

## What a scenario is

One JSON file under `fidelity/scenarios/`, named for what it proves:

- `provenance`: `kind` is `realm` (taken from the realm, with `source` saying where and when) or `synthetic` (rows written to exercise the machinery). A synthetic scenario is never realm truth: its file name starts with `synthetic-` and it cannot list tickets under `proves`.
- `surface` and `args`: which existing read path runs and what it is asked. Three surfaces exist: `chronicle`, the feed behind `GET /api/v2/chronicle`, `run`, the gear of one run behind `GET /api/v2/run`, and `goal`, one guild's run tallies behind `GET /api/v2/goal` (see below).
- `reads`: the realm reads that path made, in order, each with its statement, parameters and rows (`gap` when the realm lacked the table).
- `expect`: the claims the credited record supports. For a chronicle run: how many encounters were credited, how many it expects, and whether a clear is credited. For the run surface: one `items` entry per gear item, with its member, entry and source. For the goal surface: the `runs` tallies for the captured window.
- `proves`: realm scenarios only. The awaiting-live-check tickets whose behavior the scenario proves.

## Capture a scenario

```
LIVEPROOF_DB_HOST=... LIVEPROOF_DB_USER=... LIVEPROOF_DB_PASSWORD=... \
  python3 -m fidelity.record --surface chronicle --guild <guild> \
  --days <lookback-days> --run <run-id> --name <scenario-name> \
  --source "<where and when>" \
  --alias <real name>=<alias> --out fidelity/scenarios/<scenario-name>.json
```

The live Chronicle feed defaults to seven days. Set `--days` when the real run is older; this changes only the recorded lookback, not the live endpoint's default. The recorder accepts 1 to 365 days. Use `--run` to keep the capture and replay focused on one run. Repeat `--proves` for each awaiting-live-check ticket whose behavior the fixture directly demonstrates; only realm captures can prove tickets. The recorder uses the same read-only account as the live probes. Every statement must be a single SELECT (the liveproof guard) and the connection is read-only. Replace names with aliases (`--alias`, repeatable): a fixture holds no real person, host or address (see AGENTS.md). Then:

1. Read the file. The recorder refuses a capture with no usable credited tally, but it cannot know what else a capture holds.
2. Add the file and open a pull request with the capture evidence in the description.
3. If the recorder prints that the overseer disagrees with the record, either the overseer has a defect (the scenario is the proof) or the capture is not what you meant. Settle which before merging.

## The run surface

`--surface run --run <id>` captures one run's gear. The surface runs `guildrun.by_id` and `apiv2.run._gear` unchanged over the reader (the same reads `GET /api/v2/run` makes for its gear, without the boss read, which is not loot). Its claims are `items`: each gear item with the member it landed on, its entry and its source, which is `looted` (an overseer_event loot row), `equipped` (an overseer_event equip row) or `won by loot council` (an overseer_loot_council win). Items are sorted by member, entry and source.

The expected items come from the captured gear rows alone. A capture with no gear rows for the run is refused, because it says nothing about attribution. The recorder needs no `--guild` for this surface; it needs `--run`.

## The goal surface

`--surface goal --guild <guild>` captures one guild's goal window. The surface runs `apiv2.goal.build` unchanged over the reader (not the cached handler), and its claims keep only the `runs` block: formed, refused, not entered, in flight, entered, cleared, wiped, abandoned, timed out and clears per attempt. It takes neither `--run` nor `--days`; the goal page reads its own last-day window and its clock from the realm, so the capture replays offline.

The expected tallies are counted from the captured `overseer_guild_run` rows alone. A capture with no run read is refused; an empty run read is a real empty window and tallies zero. `cleared` here counts runs that ended `cleared`, which is what the goal page reports, and is not a credited full clear: the credited-encounter rule below still decides Chronicle clears.

## Where expected outputs come from

From the realm's credited record at capture time, never from the code under test. `fidelity/derive.py` reads the credited tally out of the captured rows and states the claim; it imports nothing from the overseer, and a test pins that. A fixture whose expectations the code under test wrote would agree with the code by construction and prove nothing.

The rule it applies came out of the Blackrock Depths incident: trust credited encounter records, never a run's own complete flag. A run is a clear only when it ended `cleared` and its tally holds every encounter it expects. A run that ended `cleared` at 18 of 19 credits no clear. The scenario `fidelity/scenarios/synthetic-not-a-full-clear.json` holds that shape: a Blackrock Depths run that ended `cleared` at 18 of 19.

Before the recorder keeps a fixture, `fidelity/verify.py` re-derives the claims from the same capture and refuses the fixture if they differ. The suite runs the same check on every scenario, so a claim edited after capture is refused.

## What CI runs

To run the same check by hand: `python3 -m fidelity.replay` (all scenarios) or `python3 -m fidelity.replay <file>`. It exits 1 when a fixture is not accepted by the verifier or a replay differs from the record.

`tests/test_fidelity_scenarios.py` replays every scenario on every pull request, inside the existing check job. Replay needs no realm, database or network: `fidelity/replay.py` answers only the statements the capture holds. A statement the capture lacks fails the replay, and so does a recorded read the code no longer makes. The same file shows the not-a-full-clear scenario going red when a completion-flag shortcut is put back.

A change that alters credited-encounter behavior fails the replay unless the scenario's claims are updated, and a realm scenario's claims change only with a new capture attached to the pull request. Re-capture after a change to a read statement too: replay matches statements exactly.

## Not yet here

Stuck classification is a later surface on the same format. A real capture of a goal window is not in the suite yet: it needs a realm read, and `synthetic-goal-run-tallies.json` proves the machinery only. A real capture of a run's loot is not in the suite yet: it needs a realm read, and `synthetic-run-loot-attribution.json` proves the machinery only. The first real Blackrock Depths Chronicle capture is `realm-brd-clear-7077.json`; it replays run 7077 as an 8 of 8 clear. Additional realm fixtures should name only tickets whose behavior they directly demonstrate.
