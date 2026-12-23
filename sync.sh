#!/usr/bin/env bash
# Refresh home/ from this machine's live Claude config (~/.claude) so edits made
# there can be reviewed and committed. Same include/exclude rules as install.sh;
# the live directory is only read. home/agents and home/hooks are mirrored, so
# files removed upstream are removed here. Skills are not copied. The repo-only
# "## Commits" section of home/CLAUDE.md is kept unless ~/.claude/CLAUDE.md has one.
#
# Usage: ./sync.sh
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
DST="$REPO/home"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# Older live configs may not have the repo's CLI or stats hook yet. Preserve
# their repo copies when mirroring the live config.
for rel in bin/leash hooks/leash_stats.py; do
  if [ -f "$DST/$rel" ]; then
    mkdir -p "$WORK/$(dirname "$rel")"
    cp -p "$DST/$rel" "$WORK/$rel"
  fi
done

for f in CLAUDE.md settings.json; do
  if [ ! -f "$SRC/$f" ]; then
    echo "sync.sh: missing $SRC/$f" >&2
    exit 1
  fi
done

# Save the repo's Commits section before CLAUDE.md is overwritten.
carry=0
if ! grep -qxF '## Commits' "$SRC/CLAUDE.md" \
  && [ -f "$DST/CLAUDE.md" ] && grep -qxF '## Commits' "$DST/CLAUDE.md"; then
  awk -v h='## Commits' '$0 == h { f = 1 } f' "$DST/CLAUDE.md" > "$WORK/commits.md"
  carry=1
fi

rm -rf "$DST/agents" "$DST/hooks"
mkdir -p "$DST/agents" "$DST/hooks" "$DST/bin"

if [ "$carry" = 1 ]; then
  { cat "$SRC/CLAUDE.md"; printf '\n'; cat "$WORK/commits.md"; } > "$DST/CLAUDE.md"
  echo "kept the repo's ## Commits section in home/CLAUDE.md"
else
  cp -p "$SRC/CLAUDE.md" "$DST/CLAUDE.md"
fi
cp -p "$SRC/settings.json" "$DST/settings.json"

shopt -s nullglob
for f in "$SRC"/agents/*.md; do
  cp -p "$f" "$DST/agents/"
done
shopt -u nullglob

for f in headroom.py guard_git.py; do
  if [ -f "$SRC/hooks/$f" ]; then
    cp -p "$SRC/hooks/$f" "$DST/hooks/"
  else
    echo "warning: $SRC/hooks/$f is missing; the engineer hook will fail" >&2
  fi
done

for rel in bin/leash hooks/leash_stats.py; do
  if [ -f "$SRC/$rel" ]; then
    cp -p "$SRC/$rel" "$DST/$rel"
  elif [ -f "$WORK/$rel" ]; then
    cp -p "$WORK/$rel" "$DST/$rel"
  fi
done

echo "home/ refreshed from $SRC. Review and commit:"
git -C "$REPO" status --short
