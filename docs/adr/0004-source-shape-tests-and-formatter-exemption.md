# Source-Shape Tests and Formatter Exemption for Bridge and Map Server

Over half of the unit test suite inspects `bridge.py`, `map_server.py`, or `mod-overseer` C++ sources as text or AST slices, and `ruff.toml` excludes `bridge.py` and `map_server.py` from `ruff format`. Because `bridge.py` imports runtime adapters (`discord`, `pymysql`) at module scope and welds dozens of pass loops into one 50,000-line file, text and AST tests provide fast offline regression coverage without a live worldserver or Discord connection, and skipping the formatter prevents harmless line reflows from breaking string assertions.

## Considered Options

- Format `bridge.py` and `map_server.py` immediately and rewrite hundreds of tests: high churn with little behavioral gain until the underlying seams are extracted into importable modules.
- Keep `bridge.py` and `map_server.py` unformatted while extracting new logic and deepening seams into formatted, directly importable modules (chosen): preserves CI stability while allowing tests to migrate from text grepping to behavioral tests as each seam deepens.

## Consequences

- Never run `ruff format` over `bridge.py` or `map_server.py` (enforced by `ruff.toml` and `lint / check`).
- New modules must stay stdlib-only at import time (lazy-importing `pymysql` and `discord` only inside adapters) so tests can import and exercise them directly instead of adding more source-shape tests.
