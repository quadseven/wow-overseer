# MySQL Control Tables as the Worldserver Seam

The Python bridge (`bridge.py`), operations site (`map_server.py`), and C++ `mod-overseer` module inside the worldserver communicate exclusively through shared MySQL tables (`overseer_command`, `overseer_roster`, `overseer_snapshot`, and companion state tables) rather than an RPC protocol. This keeps the worldserver free of inbound network listeners, preserves a durable audit trail across restarts, and lets read-only tooling inspect live state with plain SQL.

## Considered Options

- Direct HTTP or gRPC server inside `mod-overseer`: adds threading and socket lifecycle risk to the worldserver game loop and gives no built-in durability across worldserver rolls.
- Shared MySQL control tables (chosen): aligns with AzerothCore's existing database thread pool and lets Python and C++ deploy independently on different schedules.

## Consequences

- Bridge code must tolerate schema skew (`MISSING_MACHINERY` errors 1054, 1146, and 1265) when a bridge image ships ahead of a worldserver roll.
- Mirrored C++ and Python keyword tables (such as `travel.ROLES`) require pin tests against the `mod-overseer` submodule so both sides stay in lockstep.
