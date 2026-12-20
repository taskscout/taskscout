#!/usr/bin/env bash
set -euo pipefail

configure_opencode() {
  local destination="$1"
  local uv="$2"
  local version
  if ! version=$(opencode --version) || [[ ! "$version" =~ (^|[[:space:]v])([0-9]+)\. ]]; then
    printf 'Could not determine the OpenCode version. The TaskScout MCP server is installed.\n' >&2
    return 0
  fi
  local major="${BASH_REMATCH[2]}"
  if ! python3 "$destination/scripts/configure_opencode.py" \
    "${XDG_CONFIG_HOME:-$HOME/.config}/opencode" \
    "$destination/scripts/taskscout_mcp.py" "$uv" "$major"; then
    printf 'The TaskScout MCP server is installed. See the dedicated OpenCode tools guide for manual setup.\n' >&2
  fi
}

register_taskscout_mcp() {
  local client="$1" label="$2" destination="$3" uv="$4"
  shift 4
  if ! (cd "$HOME" && "$client" mcp get taskscout >/dev/null 2>&1); then
    if ! (cd "$HOME" && "$client" mcp add "$@" taskscout -- \
      "$uv" run --no-project --with mcp==1.30.0 python "$destination/scripts/taskscout_mcp.py"); then
      printf 'Could not register the TaskScout tools in %s. The TaskScout MCP server is installed.\n' "$label" >&2
    fi
  fi
}

configure_skill_clients() {
  local destination="$1"
  if ! command -v claude >/dev/null 2>&1; then
    return 0
  fi
  local skills_dir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills"
  if [[ -e "$skills_dir/taskscout" || -L "$skills_dir/taskscout" ]]; then
    if [[ ! "$skills_dir/taskscout" -ef "$destination" ]]; then
      printf 'Claude Code has a separate TaskScout skill at %s. It was left in place.\n' "$skills_dir/taskscout" >&2
    fi
  elif ! (mkdir -p "$skills_dir" && ln -s "$destination" "$skills_dir/taskscout"); then
    printf 'Could not link the TaskScout skill into Claude Code.\n' >&2
  fi
}

configure_mcp_clients() {
  local destination="$1"
  local opencode="" codex="" claude="" uv
  opencode=$(command -v opencode) || true
  codex=$(command -v codex) || true
  claude=$(command -v claude) || true

  if [[ -z "$opencode$codex$claude" ]]; then
    return 0
  fi
  if ! uv=$(command -v uv); then
    printf 'Install uv and rerun the MCP installation to register the TaskScout tools.\n' >&2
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

usage() {
  cat <<'EOF'
Usage: install.sh [--all | --skill-only | --mcp-only]

  --all         Install or update both the TaskScout skill and MCP server (default).
  --skill-only  Install or update the agent skill and its CLI helpers.
  --mcp-only    Install or update the standalone MCP server and register clients.
EOF
}

check_destination() {
  local destination="$1" marker="$2"
  if [[ -L "$destination" || ( -e "$destination" && ! -f "$destination/$marker" ) ]]; then
    printf 'Cannot replace %s. Move that entry before rerunning the installer.\n' "$destination" >&2
    return 1
  fi
}

replace_component() {
  local payload="$1" destination="$2" backup_parent="$3" name="$4"
  local staged backup=""
  mkdir -p "$(dirname "$destination")" "$backup_parent"
  staged=$(mktemp -d "$backup_parent/.taskscout-stage.XXXXXXXX")
  if ! cp -R "$payload/." "$staged/"; then
    rm -rf "$staged"
    return 1
  fi
  if [[ -d "$destination" ]]; then
    backup=$(mktemp -d "$backup_parent/.taskscout-backup.XXXXXXXX")
    if ! mv "$destination" "$backup/$(basename "$destination")"; then
      rm -rf "$staged"
      return 1
    fi
  fi
  if ! mv "$staged" "$destination"; then
    if [[ -n "$backup" ]]; then
      mv "$backup/$(basename "$destination")" "$destination"
    fi
    rm -rf "$staged"
    return 1
  fi
  printf '%s is ready at %s.\n' "$name" "$destination"
  if [[ -n "$backup" ]]; then
    printf 'Previous copy saved at %s/%s.\n' "$backup" "$(basename "$destination")"
  fi
}

stage_mcp() {
  local source="$1" payload="$2"
  mkdir -p "$payload"
  # Include the common implementation and client guidance without adding a
  # discoverable skill or registering skill hooks.
  cp -R "$source/scripts" "$source/references" "$source/SKILL.md" "$payload/"
  if [[ -f "$source/REVISION" ]]; then
    cp "$source/REVISION" "$payload/"
  fi
}

link_legacy_mcp() {
  local skill="$1" server="$2" entry="$1/scripts/taskscout_mcp.py"
  # Migrate installer-managed skill directories and preserve custom links.
  if [[ -L "$skill" || ! -f "$skill/REVISION" || ! -d "$skill/scripts" ]]; then
    return 0
  fi
  if [[ -L "$entry" ]]; then
    if [[ "$entry" -ef "$server" ]]; then
      return 0
    fi
    printf 'A custom MCP link at %s was left in place.\n' "$entry" >&2
    return 0
  fi
  local backup=""
  if [[ -e "$entry" ]]; then
    backup=$(mktemp -d "$(dirname "$(dirname "$skill")")/.taskscout-mcp-backup.XXXXXXXX")
    mv "$entry" "$backup/taskscout_mcp.py"
  fi
  if ! ln -s "$server" "$entry"; then
    if [[ -n "$backup" ]]; then
      mv "$backup/taskscout_mcp.py" "$entry"
    fi
    return 1
  fi
  if [[ -n "$backup" ]]; then
    printf 'Previous MCP entry point saved at %s/taskscout_mcp.py.\n' "$backup"
  fi
}

install_taskscout() {
  local mode="${1:---all}"
  if [[ $# -gt 1 ]]; then
    usage >&2
    return 1
  fi
  case "$mode" in
    --all|--skill-only|--mcp-only) ;;
    --skill) mode=--skill-only ;;
    --mcp) mode=--mcp-only ;;
    --help|-h) usage; return 0 ;;
    *) usage >&2; return 1 ;;
  esac

  local skills_dir="$HOME/.agents/skills"
  local skill_destination="$skills_dir/taskscout"
  local mcp_parent="${XDG_DATA_HOME:-$HOME/.local/share}/taskscout"
  local mcp_destination="$mcp_parent/mcp"
  local server="$mcp_destination/scripts/taskscout_mcp.py"
  local repository="https://github.com/jeremyreeder/taskscout"
  local ref revision downloaded_revision

  if [[ "$mode" != --mcp-only ]]; then
    check_destination "$skill_destination" SKILL.md
  fi
  if [[ "$mode" != --skill-only ]]; then
    check_destination "$mcp_destination" scripts/taskscout_mcp.py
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

  local staging
  staging=$(mktemp -d "${TMPDIR:-/tmp}/taskscout-install.XXXXXXXX")
  trap "rm -rf $(printf '%q' "$staging")" EXIT
  curl -fsSL "$repository/archive/$revision.tar.gz" -o "$staging/taskscout.tar.gz"
  gzip -dc "$staging/taskscout.tar.gz" > "$staging/taskscout.tar"
  if ! downloaded_revision=$(git get-tar-commit-id < "$staging/taskscout.tar") ||
      [[ "$downloaded_revision" != "$revision" ]]; then
    printf 'The downloaded TaskScout archive does not match the requested commit.\n' >&2
    return 1
  fi

  local staged_source="$staging/taskscout-$revision/taskscout"
  tar -xf "$staging/taskscout.tar" -C "$staging" "taskscout-$revision/taskscout"
  test -f "$staged_source/SKILL.md"
  printf '%s\n' "$revision" > "$staged_source/REVISION"

  if [[ "$mode" != --skill-only ]]; then
    stage_mcp "$staged_source" "$staging/mcp"
    replace_component "$staging/mcp" "$mcp_destination" "$mcp_parent" "TaskScout MCP $revision"
  elif [[ ! -f "$server" && -f "$skill_destination/REVISION" &&
           -f "$skill_destination/scripts/taskscout_mcp.py" &&
           ! -L "$skill_destination/scripts/taskscout_mcp.py" ]]; then
    # Preserve the MCP version of a legacy combined install when updating its
    # skill independently. Existing clients retain their legacy entry point.
    check_destination "$mcp_destination" scripts/taskscout_mcp.py
    stage_mcp "$skill_destination" "$staging/mcp"
    replace_component "$staging/mcp" "$mcp_destination" "$mcp_parent" "Existing TaskScout MCP"
  fi

  if [[ "$mode" != --mcp-only ]]; then
    rm "$staged_source/scripts/taskscout_mcp.py"
    if [[ -f "$server" ]]; then
      ln -s "$server" "$staged_source/scripts/taskscout_mcp.py"
    fi
    replace_component "$staged_source" "$skill_destination" "$skills_dir/.." "TaskScout Skill $revision"
    configure_skill_clients "$skill_destination"
  elif [[ -f "$server" ]]; then
    link_legacy_mcp "$skill_destination" "$server"
  fi
  if [[ "$mode" != --skill-only ]]; then
    configure_mcp_clients "$mcp_destination"
  fi
  printf 'Start a new chat or restart your client to use the installed components.\n'
}

(install_taskscout "$@")
