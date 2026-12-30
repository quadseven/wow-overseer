# `apiv2/` local agent rules

This file covers only rules local to `apiv2/`. Read the root `AGENTS.md` (`../AGENTS.md`) for public-repo privacy, pull request rules, claims, and repo-wide process.

## Local rules

- Read-only routes only: every module exports `ROUTES = {"/api/v2/<name>": handler}` with `handler(query, ctx) -> (status, payload)` and never writes to the realm.
- Guard before dereferencing any value that can be `None` (optional lookups, missing columns, or absent context fields).
- Check `isinstance` on external and database payload rows and nested collections before reading them; reject malformed inputs instead of raising.
- Never use bare `dict[key]` on an external payload or request input; use `.get()` with explicit validation and answer `400` on invalid parameters.
- Return the same `(status, payload)` shape and consistent JSON keys from every branch of a handler so callers never switch on missing keys.
- Keep functions under the complexity cap (cyclomatic complexity <= 15); split growing helpers into small named functions before pushing.
- Catch specific exceptions rather than broad `except Exception:`; never swallow failures into empty defaults, log with traceback, and let the caller distinguish a failure from empty data.
- Pin tests to the real dependency and database payload shapes (including `Decimal` sums, `None` fields, and invalid query values) rather than mocks that drift from the real reader.

## Local check

From `.loom/validation.conf`:

```bash
bash scripts/check-locally.sh all
bash tools/check_docs.sh
bash tools/sync_agents.sh
```

For a single module test: `PYTHONPATH=.:tests python3 -m unittest tests.test_apiv2_<name>`.
