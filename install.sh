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
Usage: install.sh [--all | --skill-only | --mcp-only] [access options]

  --all         Install or update both the TaskScout skill and MCP server (first-install default).
  --skill-only  Install or update the agent skill and its CLI helpers.
  --mcp-only    Install or update the standalone MCP server and register clients.

  --access local|agent|direct           Choose how to access TaskScout.
  --remote-method ssh|openai-tunnel    Choose the private direct MCP connection.
  --ssh-destination USER@HOST          Remember the SSH destination or host alias.
  --reconfigure                       Ask again about remote access.
  --non-interactive                    Reuse saved component and access choices or first-install defaults.
EOF
}

load_preferences() {
  local file="$1" key value
  if [[ -L "$file" || ( -e "$file" && ! -f "$file" ) ]]; then
    printf 'Cannot read installer choices at %s. Move that entry before reinstalling.\n' "$file" >&2
    return 1
  fi
  if [[ -f "$file" ]]; then
    while IFS='=' read -r key value; do
      case "$key" in
        components) saved_components="$value" ;;
        access) access_choice="$value" ;;
        remote_method) remote_method="$value" ;;
        ssh_destination) ssh_destination="$value" ;;
      esac
    done < "$file"
  fi
}

ask_components() {
  local default=1 answer
  case "$mode" in
    --skill-only) default=2 ;;
    --mcp-only) default=3 ;;
  esac
  printf '\nWhich TaskScout components would you like to install or update?\n' >&3
  printf '  1. Both the skill and MCP server\n  2. Skill only\n  3. MCP server only\n' >&3
  while true; do
    printf 'Choose [1-3, default %s]: ' "$default" >&3
    read -r answer <&3 || return 1
    case "${answer:-$default}" in
      1) mode=--all; return 0 ;;
      2) mode=--skill-only; return 0 ;;
      3) mode=--mcp-only; return 0 ;;
      *) printf 'Enter 1, 2, or 3.\n' >&3 ;;
    esac
  done
}

ask_access() {
  local default=1 answer
  case "$access_choice" in
    agent) default=2 ;;
    direct) default=3 ;;
  esac
  printf '\nHow will you access TaskScout?\n' >&3
  printf '  1. On this computer\n  2. Through an AI client remotely (e.g. a phone)\n  3. Directly from another MCP client\n' >&3
  while true; do
    printf 'Choose [1-3, default %s]: ' "$default" >&3
    read -r answer <&3 || return 1
    case "${answer:-$default}" in
      1) access_choice=local; return 0 ;;
      2) access_choice=agent; return 0 ;;
      3) access_choice=direct; return 0 ;;
      *) printf 'Enter 1, 2, or 3.\n' >&3 ;;
    esac
  done
}

ask_remote_method() {
  local default=1 answer
  if [[ "$remote_method" == openai-tunnel ]]; then
    default=2
  fi
  printf '\nChoose a private direct MCP connection:\n' >&3
  printf '  1. Authenticated SSH (stdio clients on another machine)\n  2. OpenAI Secure MCP Tunnel (supported OpenAI clients)\n' >&3
  while true; do
    printf 'Choose [1-2, default %s]: ' "$default" >&3
    read -r answer <&3 || return 1
    case "${answer:-$default}" in
      1) remote_method=ssh; return 0 ;;
      2) remote_method=openai-tunnel; return 0 ;;
      *) printf 'Enter 1 or 2.\n' >&3 ;;
    esac
  done
}

choose_access() {
  local requested_access="$1" requested_method="$2" requested_destination="$3"
  local reconfigure="$4" interactive="$5" previous_method="$remote_method" answer
  if [[ -n "$requested_access" ]]; then
    access_choice="$requested_access"
  elif [[ "$reconfigure" == true || -z "$access_choice" ]]; then
    if [[ "$interactive" == true ]]; then
      ask_access
    elif [[ "$reconfigure" == true ]]; then
      printf 'Use --access to reconfigure access without a terminal.\n' >&2
      return 1
    else
      access_choice=local
    fi
  fi
  case "$access_choice" in
    local|agent)
      if [[ -n "$requested_method$requested_destination" ]]; then
        printf 'Remote connection options require --access direct.\n' >&2
        return 1
      fi
      remote_method=""
      ssh_destination=""
      ;;
    direct)
      if [[ -n "$requested_method" ]]; then
        remote_method="$requested_method"
      elif [[ "$reconfigure" == true || -z "$remote_method" ]]; then
        if [[ "$interactive" == true ]]; then
          ask_remote_method
        else
          printf 'Choose --remote-method ssh or openai-tunnel for direct access.\n' >&2
          return 1
        fi
      fi
      case "$remote_method" in
        ssh)
          if [[ -n "$requested_destination" ]]; then
            ssh_destination="$requested_destination"
          elif [[ "$interactive" == true && ( "$reconfigure" == true || "$previous_method" != ssh ||
                 ( "$requested_access" == direct && -z "$ssh_destination" ) ) ]]; then
            printf 'SSH destination (user@host or alias; optional) [%s]: ' "$ssh_destination" >&3
            read -r answer <&3 || return 1
            ssh_destination="${answer:-$ssh_destination}"
          fi
          if [[ -n "$ssh_destination" && ! "$ssh_destination" =~ ^[[:alnum:]_][[:alnum:]_.@:+-]*$ ]]; then
            printf 'Use an SSH host alias or user@host as the destination.\n' >&2
            return 1
          fi
          ;;
        openai-tunnel)
          if [[ -n "$requested_destination" ]]; then
            printf 'An SSH destination requires --remote-method ssh.\n' >&2
            return 1
          fi
          ssh_destination=""
          ;;
        *)
          printf 'Invalid remote method. Select --remote-method ssh or openai-tunnel.\n' >&2
          return 1
          ;;
      esac
      ;;
    *)
      printf 'Invalid access choice. Select --access local, agent, or direct.\n' >&2
      return 1
      ;;
  esac
}

save_preferences() {
  local file="$1" pending
  mkdir -p "$(dirname "$file")"
  pending=$(mktemp "$(dirname "$file")/.installer-choices.XXXXXXXX")
  printf 'components=%s\naccess=%s\nremote_method=%s\nssh_destination=%s\n' \
    "${mode#--}" "$access_choice" "$remote_method" "$ssh_destination" > "$pending"
  if ! mv -f "$pending" "$file"; then
    rm -f "$pending"
    return 1
  fi
  printf 'Installer choices saved at %s.\n' "$file"
}

stage_remote_launcher() {
  local payload="$1" destination="$2" uv
  uv=$(command -v uv) || uv=uv
  mkdir -p "$payload/bin"
  printf '#!/usr/bin/env bash\nexec %q run --no-project --with mcp==1.30.0 python %q\n' \
    "$uv" "$destination/scripts/taskscout_mcp.py" > "$payload/bin/taskscout-mcp"
  chmod 700 "$payload/bin/taskscout-mcp"
}

show_access_setup() {
  local destination="$1" launcher quoted_launcher
  case "$access_choice" in
    local)
      printf 'Access choice: this computer.\n'
      ;;
    agent)
      printf 'Access choice: remote access through your AI client.\n'
      printf 'Pair your device with the local agent using its supported remote connection.\n'
      if command -v opencode >/dev/null 2>&1; then
        printf 'OpenCode 2: install the official OpenCode Mobile app (https://opencode.ai/mobile).\n'
        printf 'Run opencode pair --remote, then scan the QR code or paste the link in the app.\n'
      fi
      if command -v codex >/dev/null 2>&1; then
        printf 'Codex: connect to this computer from Remote in the ChatGPT app.\n'
      fi
      if command -v claude >/dev/null 2>&1; then
        printf 'Claude Code: use Remote Control from a local session.\n'
      fi
      printf 'See https://taskscout.org/install/#access-taskscout-remotely\n'
      ;;
    direct)
      launcher="$destination/bin/taskscout-mcp"
      printf -v quoted_launcher '%q' "$launcher"
      printf 'Access choice: private direct MCP (%s).\n' "$remote_method"
      if ! command -v uv >/dev/null 2>&1; then
        printf 'Install uv on this computer before connecting the remote client.\n' >&2
      fi
      if [[ "$remote_method" == ssh ]]; then
        printf 'Use your authenticated SSH connection from the other computer. The MCP stdio command is:\n'
        printf '  ssh -T -o BatchMode=yes %q %q\n' "${ssh_destination:-user@your-host}" "$quoted_launcher"
      else
        printf 'Use this installed command in your private Secure MCP Tunnel stdio profile:\n'
        printf '  %s\n' "$quoted_launcher"
        printf 'For a new connection, authorize a tunnel in your OpenAI account, then initialize its profile:\n'
        printf '  tunnel-client init --sample sample_mcp_stdio_local --profile taskscout --tunnel-id YOUR_TUNNEL_ID --mcp-command %q\n' "$quoted_launcher"
        printf '  tunnel-client doctor --profile taskscout --explain\n'
        printf '  tunnel-client run --profile taskscout\n'
        printf 'For an existing connection, restart your configured tunnel client after updating.\n'
      fi
      printf 'Connection setup and verification: https://taskscout.org/install/#access-taskscout-remotely\n'
      ;;
  esac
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
  cp -R "$source/scripts" "$source/references" "$source/SKILL.md" "$source/LICENSE" "$payload/"
  if [[ -f "$source/REVISION" ]]; then
    cp "$source/REVISION" "$payload/"
  fi
}

check_supported_os() {
  local os
  os=$(uname -s 2>/dev/null || echo unknown)
  case "$os" in
    Darwin|Linux|FreeBSD)
      return 0
      ;;
    CYGWIN*|MINGW*|MSYS*|Windows_NT)
      printf 'TaskScout supports only UNIX-based operating systems: macOS, major Linux distributions, and FreeBSD.\n' >&2
      printf 'Native Windows is not supported. On Windows, run the installer inside WSL2 with a supported Linux distribution.\n' >&2
      return 1
      ;;
    *)
      printf 'Unsupported operating system: %s.\n' "$os" >&2
      printf 'TaskScout supports only UNIX-based operating systems: macOS, major Linux distributions, and FreeBSD.\n' >&2
      return 1
      ;;
  esac
}

taskwarrior_is_current() {
  local version
  command -v task >/dev/null 2>&1 || return 1
  version=$(task --version 2>/dev/null) || return 1
  if [[ "$version" =~ ^([0-9]+)\.([0-9]+) ]]; then
    local major="${BASH_REMATCH[1]}" minor="${BASH_REMATCH[2]}"
    if (( major > 3 || (major == 3 && minor >= 6) )); then
      return 0
    fi
  fi
  return 1
}

is_ubuntu() {
  local os_release="${TASKSCOUT_OS_RELEASE:-/etc/os-release}"
  [[ "$(uname -s 2>/dev/null || echo unknown)" == Linux && -f "$os_release" ]] || return 1
  grep -Eq '^ID="?ubuntu"?$' "$os_release"
}

configure_homebrew_shellenv() {
  local brew_bin="$1" shell_name profile line
  shell_name=$(basename "${SHELL:-}")
  case "$shell_name" in
    bash)
      profile="$HOME/.bashrc"
      printf -v line 'eval "$(%q shellenv bash)"' "$brew_bin"
      ;;
    zsh)
      profile="$HOME/.zprofile"
      printf -v line 'eval "$(%q shellenv zsh)"' "$brew_bin"
      ;;
    fish)
      profile="${XDG_CONFIG_HOME:-$HOME/.config}/fish/config.fish"
      printf -v line '%q shellenv fish | source' "$brew_bin"
      ;;
    *)
      printf 'Add Homebrew to your %s startup file so future terminals find task:\n  eval "$(%s shellenv)"\n' "${shell_name:-shell}" "$brew_bin"
      return 0
      ;;
  esac
  if [[ -L "$profile" || ( -e "$profile" && ! -f "$profile" ) ]]; then
    printf 'Could not update %s. Add this line manually so future terminals find task:\n  %s\n' "$profile" "$line" >&2
    return 0
  fi
  if [[ -f "$profile" ]] && grep -Fq 'brew shellenv' "$profile"; then
    return 0
  fi
  mkdir -p "$(dirname "$profile")"
  printf '\n%s\n' "$line" >> "$profile"
  printf 'Added Homebrew to %s so future terminals find task.\n' "$profile"
}

ensure_ubuntu_taskwarrior() {
  local interactive="$1" brew_bin=""
  is_ubuntu || return 0
  if taskwarrior_is_current; then
    return 0
  fi
  if command -v brew >/dev/null 2>&1; then
    brew_bin=$(command -v brew)
  elif [[ -x /home/linuxbrew/.linuxbrew/bin/brew ]]; then
    brew_bin=/home/linuxbrew/.linuxbrew/bin/brew
  fi
  if [[ -z "$brew_bin" ]]; then
    printf 'Ubuntu apt ships Taskwarrior 2.6.x; installing Homebrew on Linux for Taskwarrior 3.6+.\n'
    if [[ "$interactive" == true ]]; then
      if ! /usr/bin/env bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"; then
        printf 'Could not install Homebrew on Linux. Install it manually from https://brew.sh and rerun the TaskScout installer.\n' >&2
        return 1
      fi
    else
      if ! NONINTERACTIVE=1 /usr/bin/env bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"; then
        printf 'Could not install Homebrew on Linux. Install it manually from https://brew.sh and rerun the TaskScout installer.\n' >&2
        return 1
      fi
    fi
    if command -v brew >/dev/null 2>&1; then
      brew_bin=$(command -v brew)
    elif [[ -x /home/linuxbrew/.linuxbrew/bin/brew ]]; then
      brew_bin=/home/linuxbrew/.linuxbrew/bin/brew
    else
      printf 'Homebrew installed, but brew could not be found. Add Homebrew to your PATH and rerun the installer.\n' >&2
      return 1
    fi
  fi
  eval "$("$brew_bin" shellenv)"
  printf 'Installing Taskwarrior 3.6+ via Homebrew.\n'
  if ! "$brew_bin" install task; then
    printf 'Could not install Taskwarrior via Homebrew. Run %q install task and rerun the TaskScout installer.\n' "$brew_bin" >&2
    return 1
  fi
  if ! taskwarrior_is_current; then
    printf 'Taskwarrior 3.6+ is still not active on PATH after Homebrew install.\n' >&2
    printf 'Add Homebrew to your shell profile (eval "$(%s shellenv)") and verify task --version.\n' "$brew_bin" >&2
    return 1
  fi
  printf 'Taskwarrior %s is ready via Homebrew.\n' "$(task --version 2>/dev/null || echo 3.6+)"
  configure_homebrew_shellenv "$brew_bin"
}
install_taskscout() {
  local mode="" requested_access="" requested_method="" requested_destination=""
  local reconfigure=false non_interactive=false interactive=false
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --all|--skill-only|--mcp-only) mode="$1"; shift ;;
      --skill) mode=--skill-only; shift ;;
      --mcp) mode=--mcp-only; shift ;;
      --access|--remote-method|--ssh-destination)
        if [[ $# -lt 2 || "$2" == --* || -z "$2" ]]; then
          usage >&2; return 1
        fi
        case "$1" in
          --access) requested_access="$2" ;;
          --remote-method) requested_method="$2" ;;
          --ssh-destination) requested_destination="$2" ;;
        esac
        shift 2
        ;;
      --reconfigure) reconfigure=true; shift ;;
      --non-interactive) non_interactive=true; shift ;;
      --help|-h) usage; return 0 ;;
      *) usage >&2; return 1 ;;
    esac
  done
  check_supported_os
  local skills_dir="$HOME/.agents/skills"
  local skill_destination="$skills_dir/taskscout"
  local mcp_parent="${XDG_DATA_HOME:-$HOME/.local/share}/taskscout"
  local mcp_destination="$mcp_parent/mcp"
  local repository="https://github.com/taskscout/taskscout"
  local ref revision downloaded_revision
  local preferences="${XDG_CONFIG_HOME:-$HOME/.config}/taskscout/installer.conf"
  local saved_components="" access_choice="" remote_method="" ssh_destination=""

  load_preferences "$preferences"
  if [[ "$non_interactive" == false && ( -t 0 || -t 1 || -t 2 ) ]] && { exec 3<>/dev/tty; } 2>/dev/null; then
    interactive=true
  fi
  if [[ -z "$mode" ]]; then
    case "$saved_components" in
      all|skill-only|mcp-only) mode="--$saved_components" ;;
      "")
        mode=--all
        if [[ -f "$skill_destination/SKILL.md" && ! -f "$mcp_destination/scripts/taskscout_mcp.py" ]]; then
          mode=--skill-only
        elif [[ ! -f "$skill_destination/SKILL.md" && -f "$mcp_destination/scripts/taskscout_mcp.py" ]]; then
          mode=--mcp-only
        fi
        ;;
      *) printf 'Invalid saved component selection. Use --all, --skill-only, or --mcp-only.\n' >&2; return 1 ;;
    esac
    if [[ "$interactive" == true ]]; then
      ask_components
    fi
  fi
  if [[ "$mode" == --skill-only && -n "$requested_access$requested_method$requested_destination" ]]; then
    printf 'Access choices apply to the TaskScout MCP installation.\n' >&2
    return 1
  fi

  if [[ "$mode" != --mcp-only ]]; then
    check_destination "$skill_destination" SKILL.md
  fi
  if [[ "$mode" != --skill-only ]]; then
    check_destination "$mcp_destination" scripts/taskscout_mcp.py
    choose_access "$requested_access" "$requested_method" "$requested_destination" "$reconfigure" "$interactive"
  fi
  if [[ "$interactive" == true ]]; then
    exec 3>&-
  fi

  ensure_ubuntu_taskwarrior "$interactive"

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
  tar -xf "$staging/taskscout.tar" -C "$staging" "taskscout-$revision/taskscout" "taskscout-$revision/LICENSE"
  cp "$staging/taskscout-$revision/LICENSE" "$staged_source/LICENSE"
  test -f "$staged_source/SKILL.md"
  printf '%s\n' "$revision" > "$staged_source/REVISION"

  if [[ "$mode" != --skill-only ]]; then
    stage_mcp "$staged_source" "$staging/mcp"
    if [[ "$access_choice" == direct ]]; then
      stage_remote_launcher "$staging/mcp" "$mcp_destination"
    fi
    replace_component "$staging/mcp" "$mcp_destination" "$mcp_parent" "TaskScout MCP $revision"
  fi

  if [[ "$mode" != --mcp-only ]]; then
    rm "$staged_source/scripts/taskscout_mcp.py"
    replace_component "$staged_source" "$skill_destination" "$skills_dir/.." "TaskScout Skill $revision"
    configure_skill_clients "$skill_destination"
  fi
  if [[ "$mode" != --skill-only ]]; then
    configure_mcp_clients "$mcp_destination"
  fi
  save_preferences "$preferences"
  if [[ "$mode" != --skill-only ]]; then
    show_access_setup "$mcp_destination"
  fi
  printf 'Start a new chat or restart your client to use the installed components.\n'
}

(install_taskscout "$@")
