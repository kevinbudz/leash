#!/usr/bin/env bash
# Install this Claude Code config (home/) into ${CLAUDE_CONFIG_DIR:-$HOME/.claude}.
#
# Any file that would be overwritten is first copied to
# <target>/backups/claude-config-<timestamp>/. Re-running with nothing changed
# writes nothing and makes no backups. settings.json is merged with jq when
# both exist: repo values win for env, model, modelSettings, theme and hooks;
# every other key in the existing file is kept. Without jq the repo copy is
# written to settings.json.claude-config. Your skills are never touched.
#
# Usage: ./install.sh [--dry-run] [--full]
set -euo pipefail

DRY_RUN=0
FULL=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --full) FULL=1 ;;
    -h | --help)
      echo "usage: ./install.sh [--dry-run] [--full]"
      exit 0
      ;;
    *)
      echo "install.sh: unknown argument: $arg" >&2
      echo "usage: ./install.sh [--dry-run] [--full]" >&2
      exit 2
      ;;
  esac
done

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$REPO/home"
TARGET="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
BACKUP_DIR="$TARGET/backups/claude-config-$(date +%Y%m%d-%H%M%S)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if [ "$FULL" = 1 ] && { [ ! -f "$SRC/CLAUDE.md" ] || [ ! -f "$SRC/settings.json" ]; }; then
  echo "install.sh: $SRC is incomplete" >&2
  exit 1
fi

for rel in agents/engineer.md agents/scout.md agents/verifier.md \
    hooks/guard_git.py hooks/headroom.py hooks/leash_stats.py bin/leash; do
  if [ ! -f "$SRC/$rel" ]; then
    echo "install.sh: required file missing: $SRC/$rel" >&2
    exit 1
  fi
done

N_NEW=0
N_UPDATED=0
N_SAME=0
N_BACKUP=0
SETTINGS_NOTE=""

# Keys the repo owns: their values win (per key for objects). Every other key
# in an existing settings.json is kept as the user has it; missing keys are added.
MERGE_FILTER='
  ["env", "model", "modelSettings", "theme", "hooks"] as $win
  | reduce ($repo[0] | keys_unsorted[]) as $k (.;
      if ($win | any(. == $k)) then
        if (.[$k] | type) == "object" and ($repo[0][$k] | type) == "object"
        then .[$k] = (.[$k] * $repo[0][$k])
        else .[$k] = $repo[0][$k] end
      elif has($k) then .
      else .[$k] = $repo[0][$k] end)
'

# Print the file to install: the source itself, or a staged copy in $WORK with
# the literal /home/kevin rewritten to $HOME. Only text that contains it changes.
stage() {
  local src=$1 out content
  if ! grep -qIF '/home/kevin' "$src"; then
    printf '%s\n' "$src"
    return 0
  fi
  out="$(mktemp "$WORK/stage.XXXXXX")"
  content="$(cat "$src"; printf x)"
  content="${content%x}"
  content="${content//'/home/kevin'/"$HOME"}"
  printf '%s' "$content" > "$out"
  chmod 644 "$out"
  printf '%s\n' "$out"
}

# Put STAGED at $TARGET/REL, backing up a differing file first. ORIG (the repo
# file) only supplies the executable bit.
place() {
  local staged=$1 orig=$2 rel=$3 dst state
  dst="$TARGET/$rel"
  if [ ! -f "$dst" ]; then
    state=new
  elif cmp -s "$staged" "$dst"; then
    state=same
  else
    state=updated
  fi

  if [ "$state" = same ]; then
    N_SAME=$((N_SAME + 1))
    if [ -x "$orig" ] && [ ! -x "$dst" ] && [ "$DRY_RUN" = 0 ]; then
      chmod +x "$dst"
    fi
    return 0
  fi

  if [ "$state" = new ]; then
    N_NEW=$((N_NEW + 1))
  else
    N_UPDATED=$((N_UPDATED + 1))
  fi
  if [ "$DRY_RUN" = 1 ]; then
    printf '[dry-run] %s: %s\n' "$state" "$rel"
    return 0
  fi
  if [ "$state" = updated ]; then
    mkdir -p "$BACKUP_DIR/$(dirname "$rel")"
    cp -p "$dst" "$BACKUP_DIR/$rel"
    N_BACKUP=$((N_BACKUP + 1))
  fi
  mkdir -p "$(dirname "$dst")"
  cp "$staged" "$dst"
  if [ -x "$orig" ]; then
    chmod +x "$dst"
  fi
  printf '%s: %s\n' "$state" "$rel"
}

# install_file REL: home/REL -> $TARGET/REL
install_file() {
  local staged
  staged="$(stage "$SRC/$1")"
  place "$staged" "$SRC/$1" "$1"
}

# install_tree DIR: every file under home/DIR, except *.debug files.
install_tree() {
  local f rel
  [ -d "$SRC/$1" ] || return 0
  while IFS= read -r -d '' f; do
    rel="${f#"$SRC"/}"
    install_file "$rel"
  done < <(find "$SRC/$1" \( -name '*.debug' -o -name __pycache__ \) -prune -o -type f ! -name '*.pyc' -print0)
}

install_settings() {
  local repo_file="$SRC/settings.json"
  local dst="$TARGET/settings.json"
  local merged="$WORK/settings.merged"

  if [ ! -f "$dst" ]; then
    install_file settings.json
    return 0
  fi
  if command -v jq >/dev/null 2>&1; then
    if jq --slurpfile repo "$repo_file" "$MERGE_FILTER" "$dst" > "$merged" 2>/dev/null; then
      place "$merged" "$repo_file" settings.json
      return 0
    fi
    SETTINGS_NOTE="the existing settings.json is not a JSON object jq can merge. The repo copy was written to settings.json.claude-config instead."
  else
    SETTINGS_NOTE="jq is not installed, so settings.json was not merged. The repo copy was written to settings.json.claude-config; merge it by hand or install jq and re-run."
  fi
  place "$(stage "$repo_file")" "$repo_file" settings.json.claude-config
}

if [ "$DRY_RUN" = 1 ]; then
  printf 'dry run: nothing will be written to %s\n' "$TARGET"
else
  mkdir -p "$TARGET"
  printf 'installing into %s\n' "$TARGET"
fi

if [ "$FULL" = 1 ]; then
  install_file CLAUDE.md
  install_settings
  install_tree agents
else
  for rel in agents/engineer.md agents/scout.md agents/verifier.md; do
    install_file "$rel"
  done
fi
for rel in hooks/guard_git.py hooks/headroom.py hooks/leash_stats.py bin/leash; do
  install_file "$rel"
done

echo
if [ "$DRY_RUN" = 1 ]; then
  printf 'dry run: would add %s, update %s, leave %s unchanged. Nothing written.\n' "$N_NEW" "$N_UPDATED" "$N_SAME"
else
  printf 'summary: added %s, updated %s, unchanged %s.\n' "$N_NEW" "$N_UPDATED" "$N_SAME"
  if [ "$N_BACKUP" -gt 0 ]; then
    printf 'backed up %s overwritten file(s) to %s\n' "$N_BACKUP" "$BACKUP_DIR"
  fi
fi
if [ -n "$SETTINGS_NOTE" ]; then
  printf 'note: %s\n' "$SETTINGS_NOTE"
fi
printf 'Check the installation with "%s/bin/leash" doctor\n' "$TARGET"
printf 'On a new machine, run `claude auth login` to sign in.\n'
