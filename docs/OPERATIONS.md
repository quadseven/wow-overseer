# Operations reference

Moved from README.md on 2026-11-01 and not rechecked.

## The Watcher (observer camera)

`director.py` points one invisible, flying GM character at whoever the
operator names, so its stream shows them. It queues moves as
`overseer_command` rows of kind `gm` for that character, and its allow-list
(`director.observer_allows`) holds only observer commands. The worldserver
module runs those lines only for a real client on a game master account (kind
`gm` is retired for every other character), so the Watcher's account must be a
game master's. The director reads each line's answer back: a refused line is
named on the card ("Could not reach ...") and returned to the move budget, and
the card says "Now watching" only once the Watcher stands on the target's map
and instance within follow range. The budget (12 moves per 600 seconds) is a
sliding window and the card says when it refills.

Orders come from Discord (in the overseer channel, from an allowed user) or
`POST /api/director {"watch": "<order>"}` with the `X-Director-Token` header
and `Content-Type: application/json` (every JSON POST on the site requires it):

```text
watch <character> | family [key] | guild <name> | run <id>
  | dungeon <keyword> | bg | raid | off
```

An order lapses after 30 minutes unless renewed. `GET /api/director` shows
the order and what the Watcher is doing.

| Variable | Meaning |
|---|---|
| `OVERSEER_WATCHER_NAME` | The observer character's name (default `Watcher`). |
| `OVERSEER_DIRECTOR_TOKEN` | Key for the HTTP order. Unset closes the HTTP door. |
| `WATCH_CYCLE_SECONDS` | How often the director decides (default 3). |
| `OVERSEER_WATCH_ATTACH` | `1` points the Watcher's view at its target (`watch <name>`, `unwatch`) instead of moving it with `.appear` (default off). The worldserver must run a mod-overseer that parses those lines. A target on another map or instance is reached by the old `.appear` route first, then watched. |
| `WOW_STREAMED_CHARACTERS` | Must list the observer for the site to show its card. |

The character, its game account and the client that logs it in are the
deployment's to provide.

## Item-goal dungeon campaigns

An allowed Discord user can order `queue <family>: deadmines until
Cookie's Stirring Rod drops`. Add a run ceiling before `until`, such as
`deadmines 10 until ... drops`; without one the ceiling is 65535 runs.

The bridge resolves one case-insensitive exact item name, or one partial
match if no exact match exists. Unknown or ambiguous names ask for a more
specific name and leave the existing queue untouched. The reply identifies
the family, dungeon keyword and item id. Item-goal orders name one family
and one dungeon.

The queue pass finishes the entry when an enabled family member owns the
item in saved equipment, bags or personal bank, or when the run ceiling is
reached. Mail and other characters' items do not count. Saved inventory can
lag the live client. Existing campaign holds still apply. The bridge reports
an observed item completion in the overseer channel and advances the queue.
Pending notices survive restarts and retry failed sends. Delivery is at least
once: a crash after sending but before acknowledgement may repeat a notice.

## Molten Core first-kill self-order

When the guild's eligible approved seats (online, level 50 or more) meet the
first-kill quorum, the level 60 seats on the door's continent meet it too (below),
no campaign or Molten Core order is ahead, and no order for
the family ended inside its wait, each bridge queue pass writes the same
first-kill queue row a typed order writes. It never rewrites the lineup.

| Variable | Meaning |
|---|---|
| `RAID_MC_SELF_ORDER` | Set to `1` to turn the pass on. Off when unset. |

The log has one `moltencore:` line per family per change: ordered, short (by
how many seats, tanks or healers), or waiting behind a named queue row.
With the variable off, the line says so and adds what would hold the order
next if it were on; nothing is written.

The order is written only when the formed seats are ready: the quorum counts
a seat only at level 60. Attunement is not counted: on this realm
`acore_world.dungeon_access_template` id 24 (map 409) asks only min_level 50,
and `dungeon_access_requirements` has no row for it. A seat on another
continent than the door does not count either, because the module fetches no
seat across the sea; one inside a dungeon stands where that dungeon's entrance
is, and one whose map cannot be read counts. The map is the character's last
saved one. The line then adds who is away ("; on another continent than the
door: 10 seats, 1 tanks"). An order
already standing is held the same way on every queue pass, flag on or off.
While its approved lineup fails that gate, the order is parked: a started one
goes back to `queued` (never `cancelled`) and the family's job back to quest,
and the queue, the planner and every other pass see the family free to level
and run dungeons. Once the gate passes, the order waits
for any running entry to finish and the queue starts it again. The family
tile says why the raid waits ("Molten Core waits: 27 of 40 at level 60; ..."): the
hold's `moltencore:` line is said on change and again every five minutes while
the hold lasts, so the tile keeps it. After a bridge restart every queued
self-order counts as held until the first queue pass has judged it. A started
order is held on the approved lineup's levels alone, so a raider logging off or
crossing to another continent never puts it back; a queued one is released only
when the roster that would form now passes the gate.

A started self-order ends by the Upper Spire run's rule, flag on or off: on a
clear, when the raid's head has failed the door walk twice without arriving, or
four hours after it started. The family goes back to quest, and the next
self-order waits seven days after a clear and one day after an end without
one. An order a person typed is left to that person.

## Trade turn between dungeon runs

A family with a campaign queue used to do no trade work, because the queue
owns the family's job while it holds an entry. After a queued run ends, with
any outcome, the queue now yields the job for one trade turn, then admits its
next entry under the usual rules (the bag floor included). During the turn
the craft rhythm, craft supply, learn trips and the town passes see a family
with an empty queue. The turn never interrupts a run, and never removes or
reorders an entry.

| Variable | Meaning |
|---|---|
| `TRADE_TURN_SECONDS` | Length of the turn (default 1200). 0 turns the rule off. |

A turn starts on the first queue pass after a run ends with no run in
progress, once per finished run (the newest run led by any member of the
family, so a change of leader is not a new run), and only when some member has a trade below
the profession cap. Its start is stored in `overseer_dungeon_queue_turn`, so a
restart resumes the turn with its remaining time. The log has one line for
each turn start, end and skip, naming the family and the reason.

A person's queue order (the site's decree or the Discord `queue` order) ends
the family's live turn in the same write, so the order's first entry starts on
the next queue pass. The overseer's own writers (planner, farm, spire) do not.

## Realm roller

`realmroller.py` and `realmroller_world.py` hold the release and channel file
formats, the pure decision of what a realm rolls to next, and its gate
readers. `realmroller_plan.py` plans the one roll commit, and
`realmroller_act.py` holds the GitHub, Kubernetes and status adapters a
scheduled job runs as `python3 realmroller_act.py ...`. A paused channel acts
on nothing. `tools/realm_roller.py` is a dry run. The bridge does not import
these modules.

## Metric snapshots

`tools/metric_watcher.py` reads the versioned API and appends one JSON object
per sample to a JSON Lines file. It records level gains, measured XP per hour,
dungeon runs, class quests, deaths, stuck and offline members by guild, and
each crafter's profession skills. It writes no member names and uses no write
endpoint. When the site's `METRIC_WATCHER_OUTPUT` points at the same file,
the Raid tab shows alchemy progress and projected dates.

The units under `systemd/` run it every 30 minutes as the `wow-overseer`
account from `/opt/wow-overseer`:

```sh
sudo install -d -o wow-overseer -g wow-overseer /var/lib/wow-overseer
sudo install -D -m 0644 systemd/metric-watcher.env.example \
  /etc/wow-overseer/metric-watcher.env
sudoedit /etc/wow-overseer/metric-watcher.env
sudo install -D -m 0644 systemd/metric-watcher.service \
  /etc/systemd/system/metric-watcher.service
sudo install -D -m 0644 systemd/metric-watcher.timer \
  /etc/systemd/system/metric-watcher.timer
sudo systemctl daemon-reload
sudo systemctl enable --now metric-watcher.timer
```

`--api-root` and `--output`, or `METRIC_WATCHER_API_ROOT` and
`METRIC_WATCHER_OUTPUT`, set the API root and output path.

Each snapshot also includes `pre_wedge`:

- `preemptions_24h` counts recorded death-slope help asks and early restart
  stand-downs in the past 24 hours. A missing action source is `null`, and
  the total is available once both sources answer. Death-slope asks can be
  counted from the first bridge build that gives those asks distinct wording.
- `family_wedges_over_30m` counts unique families with a member currently
  stuck for a measured duration greater than 30 minutes. Use these gauge
  readings in order to compare family wedges over a week.
- `wedges_formed_anyway_24h` counts families entering that set since the prior
  sample, once per observed episode. The first sample establishes the
  baseline and `wedge_observed_since` shows the start of the observation window.
  Episodes that begin and end between samples can be missed.

The JSONL keeps hashed family keys so a wedge spanning consecutive samples
is counted once, including across watcher restarts.

## Worldserver log watcher

`tools/log_watcher.py` reads recent worldserver log lines every 5 minutes and
flags repeating per-character failure signatures:

- `lava`: `stands in lava` or `is in lava again`, 5 or more times in 10 minutes
  for one character (owning ticket tracked privately).
- `walk_restart`: `the walk has ended and restarted N times` with `N` of 5 or
  more for one character.
- `refusal`: the same refusal text repeated 10 or more times in 60 minutes for
  one character.

Each `(character, signature)` is reported at most once per signature window;
`--state` (`LOG_WATCHER_STATE`) persists the last alert timestamp across runs.
Log input comes from `--log-file` (`LOG_WATCHER_LOG_FILE`), `--log-helper`
(`OVERSEER_REALM_LOGS`), or `kubectl logs` via `--namespace`
(`LOG_WATCHER_NAMESPACE`), or `--in-cluster` (`LOG_WATCHER_IN_CLUSTER=1`), which reads the
worldserver log through the Kubernetes API with the pod's service account, so the image needs no
`kubectl`. The service account needs `get` on `pods` and `pods/log` in its namespace and nothing
else. `--api-url` (`LOG_WATCHER_API_URL`) points the same reader at a local `kubectl proxy`, with no
token. When `--github-comment`
(`LOG_WATCHER_GITHUB_COMMENT=1`) is set, each alert with an owning ticket
updates one marked living comment in place; `--fleet-board`
(`LOG_WATCHER_FLEET_BOARD`) posts one summary line per alert.

The units under `systemd/` run it every 5 minutes as `wow-overseer`:

```sh
sudo install -D -m 0644 systemd/log-watcher.env.example \
  /etc/wow-overseer/log-watcher.env
sudoedit /etc/wow-overseer/log-watcher.env
sudo install -D -m 0644 systemd/log-watcher.service \
  /etc/systemd/system/log-watcher.service
sudo install -D -m 0644 systemd/log-watcher.timer \
  /etc/systemd/system/log-watcher.timer
sudo systemctl daemon-reload
sudo systemctl enable --now log-watcher.timer
```

## Clip retention

The clip scan expires saved clips beyond two caps, oldest first. Both come
from the environment of the map server:

- `CLIP_MAX_COUNT`: most saved clips kept (default 200).
- `CLIP_MAX_AGE_DAYS`: days a clip is kept (default 30).

A missing value uses the default. A value that is not a whole number of 1 or
more uses the default and logs one line. An expired row records the cap that
removed it in its detail: `expired: count cap (N)` or `expired: age cap (N
days)`. Only the retention pass removes a saved clip.
