#!/usr/bin/env bash
# Thin docs-check caller: validates the AGENTS.md repo-specific part and
# CLAUDE.md pointer.
#
# Checks:
#   1. AGENTS.md has the sync marker and a repo-specific part below it.
#   2. The repo-specific part has no H1 (# heading).
#   3. The repo-specific part has exactly six H2 (##) headings, in order,
#      and may end with a seventh, `## Pitfalls`.
#   4. The repo-specific part is closed by the repo-specific end marker.
#   5. CLAUDE.md is a pointer to AGENTS.md (mentions AGENTS.md, does not
#      duplicate the shared block or workflow detail).
#
# The generated fleet rules block, from its BEGIN line to its END line, is not
# repo-specific text: checks 2 to 4 skip it. A BEGIN line without an END line
# hides the rest of the file, so those checks fail.
#
# Usage: bash tools/check_docs.sh
#
# Exits nonzero on any failure.

set -euo pipefail

AGENTS="AGENTS.md"
CLAUDE="CLAUDE.md"
MARKER="<!-- repo-specific below -->"

fail=0

# 1. Marker present in AGENTS.md
if ! grep -qF "$MARKER" "$AGENTS"; then
  echo "check_docs: $AGENTS missing the $MARKER marker" >&2
  fail=1
fi

# 2. Repo-specific part has no H1
repo_part="$(sed -n "/^${MARKER}$/,\$p" "$AGENTS" \
  | sed '/^<!-- BEGIN fleet-rules /,/^<!-- END fleet-rules -->$/d')"
if printf '%s\n' "$repo_part" | grep -qE '^# '; then
  echo "check_docs: repo-specific part of $AGENTS has an H1; remove it" >&2
  fail=1
fi

# 3. Repo-specific part has exactly six H2 headings, in order
h2_headings="$(printf '%s' "$repo_part" | grep -E '^## ' 2>/dev/null | sed 's/^## //' || true)"
expected="This repo
Read this before changing bot behaviour
Build, test, lint
Checks on a pull request
How it ships
How work moves here"
if [ "$h2_headings" != "$expected" ] && [ "$h2_headings" != "$expected
Pitfalls" ]; then
  echo "check_docs: repo-specific part of $AGENTS headings are not the six expected headings in order:" >&2
  printf '%s\n' "$h2_headings" >&2
  fail=1
fi

# 4. Repo-specific part is closed by the end marker
END_MARKER="<!-- repo-specific end -->"
if ! printf '%s\n' "$repo_part" | grep -qF "$END_MARKER"; then
  echo "check_docs: repo-specific part of $AGENTS missing the $END_MARKER end marker" >&2
  fail=1
fi

# 5. CLAUDE.md points to AGENTS.md and is not a full workflow file
if ! grep -q "AGENTS.md" "$CLAUDE"; then
  echo "check_docs: $CLAUDE does not reference AGENTS.md" >&2
  fail=1
fi
if grep -qE '^## (Branches|Layout|Build, test, lint|Checks on a pull request|How it ships|How work moves here|Read this before changing bot behaviour|This repo)' "$CLAUDE"; then
  echo "check_docs: $CLAUDE duplicates workflow detail that belongs in AGENTS.md" >&2
  fail=1
fi

if [ "$fail" -ne 0 ]; then
  echo "check_docs: FAILED" >&2
  exit 1
fi

echo "check_docs: OK"
