# Flat Root Python Modules with Explicit Dockerfile Closure

Runtime Python modules for the bridge and operations site live flat at the repository root and are listed explicitly in `Dockerfile`, with `tests/test_image_closure.py` verifying that every transitive import of `bridge.py` and `map_server.py` is copied into the image. This layout originated when the image was built from ConfigMap-split contexts and keeps test imports identical to runtime imports without installing a package.

## Considered Options

- `COPY . /app` wildcard copy: risks shipping tests, patches, submodule sources, and build tools into the runtime container.
- Package reorganization under `src/` all at once: touches hundreds of import sites and source-shape tests simultaneously (tracked incrementally under #1749).
- Flat root modules with explicit `Dockerfile` closure enforced by CI (chosen): keeps image contents minimal and fails fast in unit tests whenever a new runtime module is omitted from `Dockerfile`.

## Consequences

- Every new Python module imported by `bridge.py` or `map_server.py` must be added to the `COPY` list in `Dockerfile`, and `tests/test_workflow_paths.py` enforces path-filter parity with `build.yml`.
- Directories whose contents are loaded dynamically (`app/`, `apiv2/`, `data/`) are copied as whole directories so new views and versioned read routes do not require `Dockerfile` edits.
