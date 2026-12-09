#!/usr/bin/env bash
set -euo pipefail

configure_opencode() {
  local destination="$1"
  local version uv
  command -v opencode >/dev/null || return 0
  if ! uv=$(command -v uv); then
    printf 'OpenCode detected. Install uv and rerun this command to register the TaskScout tools.\n' >&2
    return 0
  fi
  if ! version=$(opencode --version) || [[ ! "$version" =~ (^|[[:space:]v])([0-9]+)\. ]]; then
    printf 'Could not determine the OpenCode version. The TaskScout skill is installed.\n' >&2
    return 0
  fi
  local major="${BASH_REMATCH[2]}"
  if ! python3 "$destination/scripts/configure_opencode.py" \
    "${XDG_CONFIG_HOME:-$HOME/.config}/opencode" \
    "$destination/scripts/taskscout_mcp.py" "$uv" "$major"; then
    printf 'The TaskScout skill is installed. See the dedicated OpenCode tools guide for manual setup.\n' >&2
  fi
}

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

  configure_opencode "$destination"
  printf 'TaskScout is ready at %s. Start a new chat to use it.\n' "$destination"
  if [[ -n "$backup" ]]; then
    printf 'Previous copy saved at %s/taskscout.\n' "$backup"
  fi
}

(install_taskscout)
