#!/usr/bin/env bash
# Print the release notes for a version: its CHANGELOG.md section and a compare
# link to the version below it. Fails if the CHANGELOG has no such section.
# Usage: scripts/release-notes.sh <version|vVersion> [owner/repo]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="${1:?usage: release-notes.sh <version> [owner/repo]}"
VERSION="${VERSION#v}"
REPO="${2:-bassobr/decky-ally-dsp}"
SECTION="$(awk -v v="$VERSION" '
  $0 ~ "^## " { if (found) exit; if ($2 == v) { found = 1; next } }
  found && (seen || NF) { seen = 1; print }
' "$ROOT/CHANGELOG.md")"
[ -n "$SECTION" ] || { echo "CHANGELOG.md has no section for $VERSION" >&2; exit 1; }
PREV="$(awk -v v="$VERSION" '
  $0 ~ "^## " { if (found) { print $2; exit } if ($2 == v) found = 1 }
' "$ROOT/CHANGELOG.md")"
printf '%s\n' "$SECTION"  # $(...) already dropped the trailing blank lines
if [ -n "$PREV" ]; then
  printf '\n**Full Changelog**: https://github.com/%s/compare/v%s...v%s\n' "$REPO" "$PREV" "$VERSION"
fi
