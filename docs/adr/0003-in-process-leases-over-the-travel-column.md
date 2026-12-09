# In-Process Non-Renewing Leases Over the Travel Column

Contention among bridge passes over a family's single `overseer_roster.travel_npc` column is arbitrated in memory by `townslot.Slot` (exposed through `claims.Claims`) using non-renewing leases, longest-waiting-first fairness, and a short orphan grace period after restarts, rather than a persistent database errand queue. Because one single-process `bridge.py` instance owns all autonomous passes, keeping leases in memory avoids worldserver schema migrations and prevents a queue from duplicating each pass's readiness and completion predicates.

## Considered Options

- Persistent MySQL errand queue: survives restarts cleanly, but requires `mod-overseer` schema rolls for every new lease rule and splits readiness checks between queue enqueue and execution time.
- In-process non-renewing leases with orphan adoption (chosen): a bridge restart forgets in-memory holders and adopts any existing `travel_npc` value as an orphan for one short grace lease, keeping the cost of a restart bounded to one lease window.

## Consequences

- Only one active `bridge.py` process may drive a realm at a time; running two writers concurrently would bypass in-process lease arbitration.
- Restart-sensitive caps (such as daily mail runs or borrowed-lead ceilings) must either read the durable command log or use the memo persistence layer rather than relying on in-memory dicts alone.
