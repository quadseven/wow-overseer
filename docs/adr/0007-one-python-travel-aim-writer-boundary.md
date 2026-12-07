# One Python Travel Aim Writer Boundary

The family and individual travel writers both write `overseer_roster.travel_npc`. They now share one writer-side validation boundary in `travel.py`. It resolves role keywords, creature entries, and flight-master nodes, and rejects values wider than the column. Both writers accept a bounded ground aim. The worldserver remains the authority for parsing its coordinates, so Python treats the `at:` value as opaque.

## Considered Options

- Keep separate validation in each writer: a new aim form or width rule can reach one writer without the other.
- Parse ground coordinates again in Python: this would create a second parser whose acceptance rules could drift from the worldserver.
- Share writer validation and defer ground parsing (chosen): one Python boundary enforces the column contract without duplicating the worldserver parser.

## Consequences

- The family writer can emit bounded ground aims as well as the individual writer.
- The family writer still clears aims for unnamed members when assigning a target, while the individual writer still updates only named members whose column is empty.
- A malformed but bounded `at:` value can reach the worldserver, which refuses it when parsed. Callers should use `ground_aim` to construct coordinates.
