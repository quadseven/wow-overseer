# Paired A/B Ephemeral Proving Worlds for Live-Check Verification

Verifying `awaiting-live-check` fixes runs declarative YAML decrees (`data/decrees/`) inside disposable Kubernetes Jobs seeded from nightly `lean` or `full` database templates, always executing paired `control` (pre-fix) and `treatment` (post-fix) arms and stopping a batch after pair 1 unless control fails and treatment passes. Single-arm runs cannot prove that a decree actually reproduces the bug, and testing directly on the live realm risks playerbot state and stalls on slow in-world clocks.

## Considered Options

- Verify fixes only by observing the live realm over hours or days: slow, unrepeatable, and vulnerable to unrelated realm state drift.
- Single-arm treatment-only proving worlds: passes vacuously whenever a decree fails to trigger the underlying fault.
- Paired control/treatment proving worlds with early stopping, a single anchor coordinate table (`data/decrees/anchors.yaml`), and a seed guard constraining SQL writes to the disposable pod (chosen): gives falsifiable, repeatable proof before closing live-check issues.

## Consequences

- Decrees must reference named anchors rather than ad-hoc literal coordinates, and every judge write must pass through `ephemeral/guard.py`.
- Dispatching requires a dual lock (Kubernetes `Lease` plus local owner lockfile) and node-aware PVC relocation so proving Jobs do not oversubscribe cluster memory or disk.
