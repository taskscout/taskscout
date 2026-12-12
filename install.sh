#!/usr/bin/env bash
set -euo pipefail

configure_opencode() {
  local destination="$1"
  local uv="$2"
  local version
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

register_taskscout_mcp() {
  local client="$1" label="$2" destination="$3" uv="$4"
  shift 4
  if ! (cd "$HOME" && "$client" mcp get taskscout >/dev/null 2>&1); then
    if ! (cd "$HOME" && "$client" mcp add "$@" taskscout -- \
      "$uv" run --no-project --with mcp==1.30.0 python "$destination/scripts/taskscout_mcp.py"); then
      printf 'Could not register the TaskScout tools in %s. The TaskScout skill is installed.\n' "$label" >&2
    fi
  fi
}

configure_clients() {
  local destination="$1"
  local opencode="" codex="" claude="" uv
  opencode=$(command -v opencode) || true
  codex=$(command -v codex) || true
  claude=$(command -v claude) || true

  if [[ -n "$claude" ]]; then
    local skills_dir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills"
    if [[ -e "$skills_dir/taskscout" || -L "$skills_dir/taskscout" ]]; then
      if [[ ! "$skills_dir/taskscout" -ef "$destination" ]]; then
        printf 'Claude Code has a separate TaskScout skill at %s. It was left in place.\n' "$skills_dir/taskscout" >&2
      fi
    else
      if ! (mkdir -p "$skills_dir" && ln -s "$destination" "$skills_dir/taskscout"); then
        printf 'Could not link the TaskScout skill into Claude Code.\n' >&2
      fi
    fi
  fi
  if [[ -z "$opencode$codex$claude" ]]; then
    return 0
  fi
  if ! uv=$(command -v uv); then
    printf 'Install uv and rerun this command to register the TaskScout MCP tools.\n' >&2
    return 0
  fi

  if [[ -n "$opencode" ]]; then
    configure_opencode "$destination" "$uv"
  fi
  if [[ -n "$codex" ]]; then
    register_taskscout_mcp "$codex" Codex "$destination" "$uv"
  fi
  if [[ -n "$claude" ]]; then
    register_taskscout_mcp "$claude" 'Claude Code' "$destination" "$uv" --scope user --transport stdio
  fi
}

install_taskscout() {
  local skills_dir="$HOME/.agents/skills"
  local destination="$skills_dir/taskscout"
  local repository="https://github.com/jeremyreeder/taskscout"
  local ref revision downloaded_revision

  if [[ -L "$destination" || ( -e "$destination" && ! -f "$destination/SKILL.md" ) ]]; then
    printf 'Cannot replace %s. Move that entry before rerunning the installer.\n' "$destination" >&2
    return 1
  fi

  if ! command -v git >/dev/null 2>&1; then
    printf 'Install Git before running the TaskScout installer.\n' >&2
    return 1
  fi

  if ! ref=$(git ls-remote --exit-code "$repository.git" refs/heads/main) ||
      ! read -r revision _ <<< "$ref" ||
      [[ ! "$revision" =~ ^[0-9a-f]{40}$ ]]; then
    printf 'Could not resolve the published TaskScout commit.\n' >&2
    return 1
  fi

  mkdir -p "$skills_dir"
  local staging
  staging=$(mktemp -d "$skills_dir/../.taskscout-install.XXXXXXXX")
  trap "rm -rf $(printf '%q' "$staging")" EXIT
  curl -fsSL "$repository/archive/$revision.tar.gz" -o "$staging/taskscout.tar.gz"
  gzip -dc "$staging/taskscout.tar.gz" > "$staging/taskscout.tar"
  if ! downloaded_revision=$(git get-tar-commit-id < "$staging/taskscout.tar") ||
      [[ "$downloaded_revision" != "$revision" ]]; then
    printf 'The downloaded TaskScout archive does not match the requested commit.\n' >&2
    return 1
  fi
  local staged_skill="$staging/taskscout-$revision/taskscout"
  tar -xf "$staging/taskscout.tar" -C "$staging" "taskscout-$revision/taskscout"
  test -f "$staged_skill/SKILL.md"
  printf '%s\n' "$revision" > "$staged_skill/REVISION"

  local backup=""
  if [[ -d "$destination" ]]; then
    backup=$(mktemp -d "$skills_dir/../.taskscout-backup.XXXXXXXX")
    mv "$destination" "$backup/taskscout"
  fi
  if ! mv "$staged_skill" "$destination"; then
    if [[ -n "$backup" ]]; then
      mv "$backup/taskscout" "$destination"
    fi
    return 1
  fi

  configure_clients "$destination"
  printf 'TaskScout %s is ready at %s. Start a new chat to use it.\n' "$revision" "$destination"
  if [[ -n "$backup" ]]; then
    printf 'Previous copy saved at %s/taskscout.\n' "$backup"
  fi
}

(install_taskscout)
