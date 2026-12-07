#!/usr/bin/env bash
set -euo pipefail

install_taskscout() {
  local skills_dir="$HOME/.agents/skills"
  local destination="$skills_dir/taskscout"
  local archive_url="https://github.com/jeremyreeder/taskscout/archive/refs/heads/main.tar.gz"

  if [[ -L "$destination" || ( -e "$destination" && ! -f "$destination/SKILL.md" ) ]]; then
    printf 'Cannot replace %s. Move that entry before rerunning the installer.\n' "$destination" >&2
    return 1
  fi

  mkdir -p "$skills_dir"
  local staging
  staging=$(mktemp -d "$skills_dir/../.taskscout-install.XXXXXXXX")
  trap "rm -rf $(printf '%q' "$staging")" EXIT
  curl -fsSL "$archive_url" -o "$staging/taskscout.tar.gz"
  tar -xzf "$staging/taskscout.tar.gz" -C "$staging" taskscout-main/taskscout
  test -f "$staging/taskscout-main/taskscout/SKILL.md"

  local backup=""
  if [[ -d "$destination" ]]; then
    backup=$(mktemp -d "$skills_dir/../.taskscout-backup.XXXXXXXX")
    mv "$destination" "$backup/taskscout"
  fi
  if ! mv "$staging/taskscout-main/taskscout" "$destination"; then
    if [[ -n "$backup" ]]; then
      mv "$backup/taskscout" "$destination"
    fi
    return 1
  fi

  printf 'TaskScout is ready at %s. Start a new chat to use it.\n' "$destination"
  if [[ -n "$backup" ]]; then
    printf 'Previous copy saved at %s/taskscout.\n' "$backup"
  fi
}

(install_taskscout)
