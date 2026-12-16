#!/usr/bin/env bash
# Thin sync caller: replaces the shared block of AGENTS.md with the
# infra-public template at a pinned SHA, keeping the repo-specific part
# below the `<!-- repo-specific below -->` marker intact.
#
# Usage: bash tools/sync_agents.sh [sha]
#   sha   - infra-public commit SHA (default: c4c758b29f066db831d4133959cddc691f110f15)
#
# Writes AGENTS.md in place. Exits nonzero if the marker is missing or
# the download fails.

set -euo pipefail

if [ -n "${1:-}" ]; then
  [[ "$1" =~ ^[0-9a-f]{40}$ ]] || { echo "sync_agents: SHA must be 40 hex chars" >&2; exit 1; }
fi
SHA="${1:-c4c758b29f066db831d4133959cddc691f110f15}"
REPO="quadseven/infra-public"
TPL_PATH="templates/public-repo/AGENTS.md"
AGENTS="AGENTS.md"
MARKER="<!-- repo-specific below -->"

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

if ! curl --max-time 60 -fsS "https://raw.githubusercontent.com/${REPO}/${SHA}/${TPL_PATH}" > "$tmp"; then
  echo "sync_agents: failed to download ${REPO}@${SHA}:${TPL_PATH}" >&2
  exit 1
fi

if ! grep -qF "$MARKER" "$tmp"; then
  echo "sync_agents: downloaded template lacks the $MARKER marker" >&2
  exit 1
fi

# Split the template at the marker: everything up to and including the
# FINAL marker line is the synced block. Fail if the marker appears more
# than once in the template, so a marker hidden in the template body
# cannot truncate the synced block too early.
marker_count="$(grep -cF "$MARKER" "$tmp" || true)"
if [ "$marker_count" -gt 1 ]; then
  echo "sync_agents: template contains $marker_count marker lines; refusing to sync" >&2
  exit 1
fi
# Cut at the last marker line in the template, so any marker text hidden
# in the template body above the real marker cannot shorten the synced block.
synced="$(awk -v m="$MARKER" 'index($0,m)==1{last=NR} {lines[NR]=$0} END{for(i=1;i<=last;i++) print lines[i]}' "$tmp")"

if ! grep -qF "$MARKER" "$AGENTS"; then
  echo "sync_agents: local $AGENTS lacks the $MARKER marker" >&2
  exit 1
fi

# Reject a local repo part that contains a duplicate marker line, so a
# marker hidden inside a code fence or comment cannot make the split cut
# at the wrong line and scribble over genuine repo content.
local_marker_count="$(grep -cF "$MARKER" "$AGENTS" || true)"
if [ "$local_marker_count" -gt 1 ]; then
  echo "sync_agents: local $AGENTS contains $local_marker_count marker lines; refusing to sync" >&2
  exit 1
fi

# Reject if the marker appears inside a markdown code fence (```...```),
# so a fence in the repo part cannot shield a marker from the column-zero
# anchor and cause the split to cut at the wrong line.
if awk -v m="$MARKER" '
  /^```/{fence=!fence; next}
  fence && index($0,m)==1 {exit 1}
  END{exit 0}
' "$AGENTS"; then
  :
else
  echo "sync_agents: local $AGENTS has the $MARKER marker inside a code fence; refusing to sync" >&2
  exit 1
fi

# Keep everything from the FIRST exact marker line at column zero to EOF
# as the repo part. Anchor to column zero (^ in the regex) so an indented
# marker inside a code fence does not count.
repo_part="$(sed -n "/^${MARKER}$/,\$p" "$AGENTS" | tail -n +2)"

if ! { printf '%s\n' "$synced"; printf '%s\n' "$repo_part"; } > "$AGENTS"; then
  echo "sync_agents: failed to write $AGENTS" >&2
  exit 1
fi

echo "sync_agents: synced ${REPO}@${SHA} into $AGENTS"
