# Single Guild Walk-Occupancy Ledger and Cohort Slot Store in Claims

All guild walk occupancy sets (`_guild_run_names`, `_job_steps`, `_corps_steps`, `_dues_walks`, `_guild_mail_runs`, `_crafter_walks`, `_post_walks`, `_train_walks`, and `_gear_fetch_walks`) are enumerated in one canonical registry inside `claims.py` (`GUILD_WALK_SOURCES`, paired with `WalkLedger` and `Claims.guild_busy` / `Claims.guild_held`), and `Claims` is the sole in-memory store for per-cohort `townslot.Slot` ledgers. Previously `claims.busy_members(*sets)` owned no sets and `Bridge` kept a shadow `_cohort_town_slots` dictionary, causing eight bridge call sites and `_stranded_knights_freed` to drift whenever a new walking pass was added (omitting `_post_walks`, `_corps_steps`, `_crafter_walks`, or `_train_walks` across passes).

## Considered Options

- Keep passing explicit sets to `self._claims.busy(...)` at every pass and rely on per-pass text-grep tests (`test_train_walk_busy.py`, `test_gear_fetch_busy.py`): fails every time a new walking pass is added until a live bug reveals which call sites forgot it.
- Centralize the walk-source registry and stateful `WalkLedger` inside `claims.py`, expose `Claims.guild_busy(owner, *extra, exclude=())` and `Claims.guild_held(owner, *, exclude=())`, and delete `Bridge._cohort_town_slots` (chosen): a new pass joins in one place, every intentional omission is spelled out via `exclude=`, and existing `SimpleNamespace`-based unit tests work without calling `Bridge.__init__`.

## Consequences

- Every guild pass in `bridge.py` calls `self._claims.guild_busy(self, ...)` (and `_stranded_knights_freed` calls `self._claims.guild_held(self, exclude=("job step",))`), so adding a new walking pass requires registering it once in `claims.GUILD_WALK_SOURCES` (or `Claims.walks`).
- Intentional exclusions (such as excluding `"guild run"` in `_guild_social_once`, `"hand-over run"` in `_gear_routing_walks`, and `"job step"` in `_stranded_knights_freed`) must be named explicitly via `exclude=` rather than silently omitted from an argument list.
