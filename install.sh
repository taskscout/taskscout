#!/usr/bin/env bash
set -euo pipefail

opencode_major_version() {
  local version
  command -v opencode >/dev/null 2>&1 || return 1
  version=$(opencode --version 2>/dev/null) || return 1
  if [[ "$version" =~ (^|[[:space:]v])([0-9]+)\. ]]; then
    printf '%s\n' "${BASH_REMATCH[2]}"
    return 0
  fi
  return 1
}

configure_opencode() {
  local destination="$1"
  local uv="$2"
  local install_agent_flag="${3:-false}"
  local major
  if ! major=$(opencode_major_version); then
    printf 'Could not determine the OpenCode version. The TaskScout MCP server is installed.\n' >&2
    return 0
  fi
  local agent_args=()
  if [[ "$major" -ge 2 && "$install_agent_flag" == true ]]; then
    agent_args=(--with-agent)
  fi
  if ! python3 "$destination/scripts/configure_opencode.py" \
    "${XDG_CONFIG_HOME:-$HOME/.config}/opencode" \
    "$destination/scripts/taskscout_mcp.py" "$uv" "$major" "${agent_args[@]+"${agent_args[@]}"}"; then
    printf 'The TaskScout MCP server is installed. See the dedicated OpenCode tools guide for manual setup.\n' >&2
  elif [[ "$major" -ge 2 && "$install_agent_flag" != true ]]; then
    printf 'OpenCode 2: TaskScout tools are available in existing agents (such as Build). Pass --install-agent to optionally add the dedicated task agent.\n'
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
    configure_opencode "$destination" "$uv" "$install_agent"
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
Usage: install.sh [access options]

  --access local|agent|local-http|cloud
                                       Choose how to access TaskScout.
  --remote-method ssh|openai-tunnel    Choose the private direct MCP connection.
  --ssh-destination USER@HOST          Remember the SSH destination or host alias.
  --http-port PORT                     Loopback port for --access local-http (default: 8765).
  --install-service                    Install a persistent user service for --access local-http.
  --no-service                         Do not install a persistent service for --access local-http.
  --install-agent                      Also register the optional dedicated OpenCode 2 task agent.
  --no-agent                           Do not register the dedicated OpenCode 2 task agent (default).
  --ref REF                            Install a specific version tag, branch, or commit SHA.
  --reconfigure                        Ask again about remote access.
  --non-interactive                    Reuse saved access choices or first-install defaults.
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
        access) access_choice="$value" ;;
        remote_method) remote_method="$value" ;;
        ssh_destination) ssh_destination="$value" ;;
        http_port) http_port="$value" ;;
        install_service) install_service="$value" ;;
        install_agent) install_agent="$value" ;;
      esac
    done < "$file"
  fi
}

ask_local_transport() {
  local default=1 answer
  case "$access_choice" in
    local) default=1 ;;
    agent) default=2 ;;
    local-http) default=3 ;;
  esac
  printf '\nHow will you connect to TaskScout on this computer?\n' >&3
  printf '  1. Local AI client on this computer (stdio: Codex, Claude Code, Claude Desktop, OpenCode)\n' >&3
  printf '  2. Remote AI client paired with this computer (e.g. OpenCode Mobile on a phone)\n' >&3
  printf '  3. Local HTTP listener (127.0.0.1 only; for web/mobile ChatGPT or claude.ai behind your own HTTPS bridge)\n' >&3
  while true; do
    printf 'Choose [1-3, default %s]: ' "$default" >&3
    read -r answer <&3 || return 1
    case "${answer:-$default}" in
      1) access_choice=local; return 0 ;;
      2) access_choice=agent; return 0 ;;
      3) access_choice=local-http; return 0 ;;
      *) printf 'Enter 1, 2, or 3.\n' >&3 ;;
    esac
  done
}

ask_access() {
  local default="" answer
  case "$access_choice" in
    local|agent|local-http) default=1 ;;
    cloud) default=2 ;;
  esac
  printf '\nHow will you access TaskScout?\n' >&3
  printf '  1. On this computer (self-hosted)\n' >&3
  printf '  2. TaskScout Cloud (multi-user, hosted; strict per-user isolation for privacy)\n' >&3
  while true; do
    if [ -n "$default" ]; then
      printf 'Choose [1-2, default %s]: ' "$default" >&3
    else
      printf 'Choose [1-2]: ' >&3
    fi
    read -r answer <&3 || return 1
    case "${answer:-$default}" in
      1) ask_local_transport; return $? ;;
      2) access_choice=cloud; return 0 ;;
      *) printf 'Enter 1 or 2.\n' >&3 ;;
    esac
  done
}

ask_local_http_options() {
  local answer port_default="${http_port:-8765}" service_default="y" prompt_hint="[Y/n]"
  if [[ "$install_service" == false ]]; then
    service_default="n"
    prompt_hint="[y/N]"
  fi
  printf '\nLocal HTTP listener runs a private Streamable HTTP server on 127.0.0.1 for a single user.\n' >&3
  printf 'Because standard web/mobile ChatGPT and claude.ai sessions connect from the provider'\''s cloud, those services cannot reach 127.0.0.1 directly without an HTTPS bridge with authentication—or a local client running on this machine.\n' >&3
  while true; do
    printf 'Loopback port [%s]: ' "$port_default" >&3
    read -r answer <&3 || return 1
    answer="${answer:-$port_default}"
    if [[ "$answer" =~ ^[0-9]+$ ]] && (( answer >= 1 && answer <= 65535 )); then
      http_port="$answer"
      break
    fi
    printf 'Enter a port between 1 and 65535.\n' >&3
  done
  while true; do
    printf 'Set up a persistent user-level system service to keep it running? %s: ' "$prompt_hint" >&3
    read -r answer <&3 || return 1
    case "${answer:-$service_default}" in
      y|Y|yes|YES) install_service=true; return 0 ;;
      n|N|no|NO) install_service=false; return 0 ;;
      *) printf 'Enter y or n.\n' >&3 ;;
    esac
  done
}

ask_opencode_agent() {
  local answer default="n" prompt_hint="[y/N]"
  if [[ "$install_agent" == true ]]; then
    default="y"
    prompt_hint="[Y/n]"
  fi
  printf '\nOpenCode 2 works with TaskScout in existing agents (such as Build).\n' >&3
  while true; do
    printf 'Also register the optional dedicated task agent? %s: ' "$prompt_hint" >&3
    read -r answer <&3 || return 1
    case "${answer:-$default}" in
      y|Y|yes|YES) install_agent=true; return 0 ;;
      n|N|no|NO) install_agent=false; return 0 ;;
      *) printf 'Enter y or n.\n' >&3 ;;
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
  local requested_port="$4" requested_service="$5"
  local reconfigure="$6" interactive="$7" previous_method="$remote_method" answer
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
    local|agent|cloud)
      if [[ -n "$requested_method$requested_destination" ]]; then
        printf 'Remote connection options require --access direct.\n' >&2
        return 1
      fi
      if [[ -n "$requested_port$requested_service" ]]; then
        printf 'HTTP listener options require --access local-http.\n' >&2
        return 1
      fi
      remote_method=""
      ssh_destination=""
      http_port=""
      install_service=""
      ;;
    local-http)
      if [[ -n "$requested_method$requested_destination" ]]; then
        printf 'Remote connection options require --access direct.\n' >&2
        return 1
      fi
      remote_method=""
      ssh_destination=""
      if [[ -n "$requested_port" ]]; then
        http_port="$requested_port"
      fi
      if [[ -n "$requested_service" ]]; then
        install_service="$requested_service"
      fi
      if [[ "$interactive" == true && ( "$reconfigure" == true || -z "$http_port" || -z "$install_service" ) ]]; then
        if [[ -z "$requested_port" || -z "$requested_service" ]]; then
          ask_local_http_options
        fi
      fi
      http_port="${http_port:-8765}"
      install_service="${install_service:-false}"
      if [[ ! "$http_port" =~ ^[0-9]+$ ]] || (( http_port < 1 || http_port > 65535 )); then
        printf 'Invalid --http-port value. Enter a port between 1 and 65535.\n' >&2
        return 1
      fi
      ;;
    direct)
      if [[ -n "$requested_port$requested_service" ]]; then
        printf 'HTTP listener options require --access local-http.\n' >&2
        return 1
      fi
      http_port=""
      install_service=""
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
      printf 'Invalid access choice. Select --access local, agent, local-http, or cloud.\n' >&2
      return 1
      ;;
  esac
}

save_preferences() {
  local file="$1" pending
  mkdir -p "$(dirname "$file")"
  pending=$(mktemp "$(dirname "$file")/.installer-choices.XXXXXXXX")
  if [[ "$access_choice" == local-http ]]; then
    printf 'access=%s\nremote_method=%s\nssh_destination=%s\nhttp_port=%s\ninstall_service=%s\n' \
      "$access_choice" "$remote_method" "$ssh_destination" "$http_port" "$install_service" > "$pending"
  else
    printf 'access=%s\nremote_method=%s\nssh_destination=%s\n' \
      "$access_choice" "$remote_method" "$ssh_destination" > "$pending"
  fi
  if [[ -n "$install_agent" ]]; then
    printf 'install_agent=%s\n' "$install_agent" >> "$pending"
  fi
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

stage_http_launcher() {
  local payload="$1" destination="$2" port="$3" uv
  uv=$(command -v uv) || uv=uv
  mkdir -p "$payload/bin"
  printf '#!/usr/bin/env bash\nexec %q run --no-project --with mcp==1.30.0 python %q --transport streamable-http --host 127.0.0.1 --port %q\n' \
    "$uv" "$destination/scripts/taskscout_mcp.py" "$port" > "$payload/bin/taskscout-mcp-http"
  chmod 700 "$payload/bin/taskscout-mcp-http"
}

install_http_service() {
  local destination="$1"
  local launcher="$destination/bin/taskscout-mcp-http" os
  os=$(uname -s 2>/dev/null || echo unknown)
  case "$os" in
    Darwin)
      local plist="$HOME/Library/LaunchAgents/org.taskscout.mcp-http.plist"
      local log_dir="$HOME/Library/Logs/TaskScout"
      if [[ -L "$plist" || ( -e "$plist" && ! -f "$plist" ) ]]; then
        printf 'Cannot write launchd service plist at %s. Move that entry before reinstalling.\n' "$plist" >&2
        return 1
      fi
      mkdir -p "$(dirname "$plist")" "$log_dir"
      cat > "$plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>org.taskscout.mcp-http</string>
  <key>ProgramArguments</key>
  <array>
    <string>$launcher</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>$log_dir/mcp-http.log</string>
  <key>StandardErrorPath</key>
  <string>$log_dir/mcp-http.err.log</string>
</dict>
</plist>
EOF
      if command -v launchctl >/dev/null 2>&1; then
        launchctl bootout "gui/$(id -u)" "$plist" >/dev/null 2>&1 || true
        if launchctl bootstrap "gui/$(id -u)" "$plist" >/dev/null 2>&1; then
          printf 'Installed and started launchd service org.taskscout.mcp-http (%s).\n' "$plist"
        else
          printf 'Wrote launchd service plist at %s. Load it with:\n  launchctl bootstrap gui/%s %q\n' "$plist" "$(id -u)" "$plist"
        fi
      else
        printf 'Wrote launchd service plist at %s.\n' "$plist"
      fi
      ;;
    Linux)
      local unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/taskscout-mcp-http.service"
      if [[ -L "$unit" || ( -e "$unit" && ! -f "$unit" ) ]]; then
        printf 'Cannot write systemd user unit at %s. Move that entry before reinstalling.\n' "$unit" >&2
        return 1
      fi
      mkdir -p "$(dirname "$unit")"
      cat > "$unit" <<EOF
[Unit]
Description=TaskScout MCP localhost HTTP listener
After=network.target

[Service]
ExecStart="$launcher"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
EOF
      if command -v systemctl >/dev/null 2>&1; then
        if systemctl --user daemon-reload >/dev/null 2>&1 &&
           systemctl --user enable --now taskscout-mcp-http.service >/dev/null 2>&1; then
          printf 'Installed and started systemd user service taskscout-mcp-http.service (%s).\n' "$unit"
        else
          printf 'Wrote systemd user unit at %s. Enable and start it with:\n  systemctl --user daemon-reload && systemctl --user enable --now taskscout-mcp-http.service\n' "$unit"
        fi
      else
        printf 'Wrote systemd user unit at %s.\n' "$unit"
      fi
      ;;
    *)
      printf 'Automatic persistent service setup is supported on macOS (launchd) and Linux (systemd --user).\n'
      printf 'Run %q under your system supervisor.\n' "$launcher"
      ;;
  esac
}

show_access_setup() {
  local destination="$1" launcher quoted_launcher
  case "$access_choice" in
    local)
      printf 'Access choice: this computer (stdio).\n'
      printf 'Works with local MCP clients on this machine (Codex, Claude Code, Claude Desktop, and OpenCode).\n'
      printf 'Standard web/mobile ChatGPT and claude.ai sessions require a remote HTTPS MCP endpoint (use local-http behind an HTTPS bridge, or TaskScout Cloud).\n'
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
    local-http)
      launcher="$destination/bin/taskscout-mcp-http"
      printf -v quoted_launcher '%q' "$launcher"
      printf 'Access choice: local HTTP listener (self-hosted, single user).\n'
      if ! command -v uv >/dev/null 2>&1; then
        printf 'Install uv on this computer before starting the HTTP listener.\n' >&2
      fi
      printf 'Endpoint: http://127.0.0.1:%s/mcp (bound to loopback only; not exposed publicly).\n' "$http_port"
      printf 'Launcher command:\n  %s\n' "$quoted_launcher"
      printf 'To use this listener from standard web/mobile ChatGPT or claude.ai chats:\n'
      printf '  - Place an HTTPS bridge reachable by the AI service in front of http://127.0.0.1:%s/mcp (e.g., Cloudflare Tunnel, Tailscale Funnel, or a reverse proxy).\n' "$http_port"
      printf '  - Never expose an unauthenticated listener publicly: enforce authentication at the bridge/proxy layer (ChatGPT and claude.ai custom connectors generally expect OAuth 2.1).\n'
      printf 'Setup guide: https://taskscout.org/install/#local-http-listener-self-hosted-single-user\n'
      ;;
    cloud)
      printf 'Access choice: TaskScout Cloud (multi-user, hosted).\n'
      printf 'Why choose TaskScout Cloud:\n'
      printf '  - Multi-user with strict per-user isolation to keep each account'\''s tasks, metadata, and sync credentials strictly private.\n'
      printf '  - Works directly in standard ChatGPT and claude.ai web/mobile chats with no tunnel, bridge, or reverse proxy to configure.\n'
      printf '  - Always available: your local computer does not need to stay powered on or online.\n'
      printf '  - Managed HTTPS, OAuth 2.1, and updates with no local background service to maintain.\n'
      printf '  - Syncs with your existing Taskwarrior data via your configured sync backend (e.g., WingTask).\n'
      printf 'Next steps: visit https://taskscout.org/install/#taskscout-cloud-hosted to create or sign in to your TaskScout Cloud account, connect your sync backend, and add your connector URL in ChatGPT or Claude.\n'
      printf 'For a local Taskwarrior 3 backup synced daily with recurrence disabled, see https://taskscout.org/cloud-local-sync/.\n'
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
  # Include the common implementation and client guidance.
  cp -R "$source/scripts" "$source/references" "$source/LICENSE" "$payload/"
  if [[ -f "$source/REVISION" ]]; then
    cp "$source/REVISION" "$payload/"
  fi
}

resolve_revision() {
  local repository="$1" requested_ref="$2" output line sha refname
  if [[ -n "$requested_ref" ]]; then
    if [[ "$requested_ref" =~ ^[0-9a-f]{40}$ ]]; then
      printf '%s\n' "$requested_ref"
      return 0
    fi
    if ! output=$(git ls-remote "$repository.git" "refs/tags/${requested_ref}^{}" "refs/tags/${requested_ref}" "refs/heads/${requested_ref}"); then
      return 1
    fi
    local peeled="" tag="" head=""
    while read -r sha refname; do
      case "$refname" in
        "refs/tags/${requested_ref}^{}") peeled="$sha" ;;
        "refs/tags/${requested_ref}") tag="$sha" ;;
        "refs/heads/${requested_ref}") head="$sha" ;;
      esac
    done <<< "$output"
    sha="${peeled:-${tag:-$head}}"
    [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || return 1
    printf '%s\n' "$sha"
    return 0
  fi

  if output=$(git ls-remote --tags "$repository.git" 'refs/tags/v*' 2>/dev/null) && [[ -n "$output" ]]; then
    if sha=$(python3 -c '
import re, sys
versions = {}
for line in sys.stdin:
    parts = line.split()
    if len(parts) != 2:
        continue
    sha, ref = parts
    peeled = ref.endswith("^{}")
    if peeled:
        ref = ref[:-3]
    if not ref.startswith("refs/tags/"):
        continue
    name = ref[len("refs/tags/"):]
    if not re.fullmatch(r"v\d+(?:\.\d+)*", name):
        continue
    key = tuple(int(p) for p in name[1:].split("."))
    if key not in versions or peeled:
        versions[key] = sha
if versions:
    print(versions[max(versions)])
' <<< "$output") && [[ "$sha" =~ ^[0-9a-f]{40}$ ]]; then
      printf '%s\n' "$sha"
      return 0
    fi
  fi

  output=$(git ls-remote --exit-code "$repository.git" refs/heads/main) || return 1
  read -r sha _ <<< "$output" || return 1
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || return 1
  printf '%s\n' "$sha"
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
  local requested_access="" requested_method="" requested_destination="" requested_ref=""
  local requested_port="" requested_service="" requested_agent=""
  local reconfigure=false non_interactive=false interactive=false
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --access|--remote-method|--ssh-destination|--http-port|--ref)
        if [[ $# -lt 2 || "$2" == --* || -z "$2" ]]; then
          usage >&2; return 1
        fi
        case "$1" in
          --access) requested_access="$2" ;;
          --remote-method) requested_method="$2" ;;
          --ssh-destination) requested_destination="$2" ;;
          --http-port) requested_port="$2" ;;
          --ref) requested_ref="$2" ;;
        esac
        shift 2
        ;;
      --install-service) requested_service=true; shift ;;
      --no-service) requested_service=false; shift ;;
      --install-agent) requested_agent=true; shift ;;
      --no-agent) requested_agent=false; shift ;;
      --reconfigure) reconfigure=true; shift ;;
      --non-interactive) non_interactive=true; shift ;;
      --help|-h) usage; return 0 ;;
      *) usage >&2; return 1 ;;
    esac
  done
  check_supported_os
  local mcp_parent="${XDG_DATA_HOME:-$HOME/.local/share}/taskscout"
  local mcp_destination="$mcp_parent/mcp"
  local repository="https://github.com/taskscout/taskscout"
  local ref revision downloaded_revision
  local preferences="${XDG_CONFIG_HOME:-$HOME/.config}/taskscout/installer.conf"
  local access_choice="" remote_method="" ssh_destination="" http_port="" install_service="" install_agent=""

  load_preferences "$preferences"
  if [[ "$non_interactive" == false && ( -t 0 || -t 1 || -t 2 ) ]] && { exec 3<>/dev/tty; } 2>/dev/null; then
    interactive=true
  fi

  check_destination "$mcp_destination" scripts/taskscout_mcp.py
  choose_access "$requested_access" "$requested_method" "$requested_destination" "$requested_port" "$requested_service" "$reconfigure" "$interactive"
  if [[ -n "$requested_agent" ]]; then
    install_agent="$requested_agent"
  elif [[ "$interactive" == true && ( "$reconfigure" == true || -z "$install_agent" ) ]]; then
    local oc_major=""
    if oc_major=$(opencode_major_version) && [[ "$oc_major" -ge 2 ]]; then
      ask_opencode_agent
    fi
  fi
  if [[ "$interactive" == true ]]; then
    exec 3>&-
  fi

  ensure_ubuntu_taskwarrior "$interactive"

ensure_git() {
  if command -v git >/dev/null 2>&1; then
    return 0
  fi

  local sudo_cmd=""
  if [[ "${EUID:-$(id -u)}" -ne 0 ]] && command -v sudo >/dev/null 2>&1; then
    sudo_cmd="sudo"
  fi

  printf 'Git is not installed; attempting to install Git...\n'
  if command -v brew >/dev/null 2>&1; then
    brew install git || true
  elif command -v apt-get >/dev/null 2>&1; then
    ${sudo_cmd:+$sudo_cmd }apt-get update && ${sudo_cmd:+$sudo_cmd }apt-get install -y git || true
  elif command -v dnf >/dev/null 2>&1; then
    ${sudo_cmd:+$sudo_cmd }dnf install -y git || true
  elif command -v yum >/dev/null 2>&1; then
    ${sudo_cmd:+$sudo_cmd }yum install -y git || true
  elif command -v pacman >/dev/null 2>&1; then
    ${sudo_cmd:+$sudo_cmd }pacman -Sy --noconfirm git || true
  elif command -v zypper >/dev/null 2>&1; then
    ${sudo_cmd:+$sudo_cmd }zypper --non-interactive install git || true
  elif command -v apk >/dev/null 2>&1; then
    ${sudo_cmd:+$sudo_cmd }apk add git || true
  elif command -v pkg >/dev/null 2>&1; then
    ${sudo_cmd:+$sudo_cmd }pkg install -y git || true
  fi

  if ! command -v git >/dev/null 2>&1; then
    if [[ "$(uname -s)" == "Darwin" ]]; then
      printf 'Install Git (run `xcode-select --install` or install Homebrew) before running the TaskScout installer.\n' >&2
    else
      printf 'Install Git before running the TaskScout installer.\n' >&2
    fi
    return 1
  fi
}

  ensure_git || return 1
  if ! revision=$(resolve_revision "$repository" "$requested_ref") ||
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
  test -f "$staged_source/scripts/taskscout_mcp.py"
  printf '%s\n' "$revision" > "$staged_source/REVISION"

  stage_mcp "$staged_source" "$staging/mcp"
  if [[ "$access_choice" == direct ]]; then
    stage_remote_launcher "$staging/mcp" "$mcp_destination"
  elif [[ "$access_choice" == local-http ]]; then
    stage_http_launcher "$staging/mcp" "$mcp_destination" "$http_port"
  fi
  replace_component "$staging/mcp" "$mcp_destination" "$mcp_parent" "TaskScout MCP $revision"
  configure_mcp_clients "$mcp_destination"
  if [[ "$access_choice" == local-http && "$install_service" == true ]]; then
    install_http_service "$mcp_destination"
  fi
  save_preferences "$preferences"
  show_access_setup "$mcp_destination"
  printf 'Start a new chat or restart your client to use TaskScout.\n'
}

(install_taskscout "$@")
