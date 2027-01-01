"""Register TaskScout in OpenCode's user configuration."""

import ast
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile


TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|//[^\n]*|/\*[\s\S]*?\*/|,|[}\]]')
SPACE = re.compile(r"\s*")
DECODE = json.JSONDecoder().raw_decode
RENAMED_TOOLS = {
    "taskscout_add_undated": "taskscout_add",
    "taskscout_complete_task": "taskscout_complete",
    "taskscout_reopen_task": "taskscout_reopen",
    "taskscout_rename_task": "taskscout_rename",
    "taskscout_next_tasks": "taskscout_next",
    "taskscout_finish_tasks": "taskscout_in_progress",
    "taskscout_label_choices": "taskscout_labels",
    "taskscout_remember_lookup_alias": "taskscout_save_alias",
    "taskscout_show_history_chart": "taskscout_show_chart",
    "taskscout_weekly_review": "taskscout_review",
}


def mask_jsonc(source):
    """Mask comments and trailing commas while retaining source offsets."""
    masked = list(source)
    comma = None
    for match in TOKEN.finditer(source):
        token = match[0]
        if token.startswith("/"):
            masked[match.start():match.end()] = " " * len(token)
            continue
        if token in ("}", "]") and comma is not None:
            if not "".join(masked[comma + 1:match.start()]).strip():
                masked[comma] = " "
        comma = match.start() if token == "," else None
    return "".join(masked)


def members_at(source, start):
    """Read an object's immediate members and their value spans."""
    members = {}
    cursor = SPACE.match(source, start + 1).end()
    while source[cursor] != "}":
        key, end = DECODE(source, cursor)
        begin = SPACE.match(source, source.index(":", end) + 1).end()
        value, end = DECODE(source, begin)
        members[key] = value, begin, end
        cursor = SPACE.match(source, end).end()
        if source[cursor] == ",":
            cursor = SPACE.match(source, cursor + 1).end()
    return members


def elements_at(source, start):
    """Read an array's immediate elements and their value spans."""
    elements = []
    cursor = SPACE.match(source, start + 1).end()
    while source[cursor] != "]":
        value, end = DECODE(source, cursor)
        elements.append((value, cursor, end))
        cursor = SPACE.match(source, end).end()
        if source[cursor] == ",":
            cursor = SPACE.match(source, cursor + 1).end()
    return elements


def register(source, route, server):
    masked = mask_jsonc(source)
    if not isinstance(json.loads(masked), dict):
        raise ValueError("expected an OpenCode configuration object")
    start = masked.index("{")
    for index, key in enumerate(route):
        members = members_at(masked, start)
        if key not in members:
            entry = server
            for parent in reversed(route[index + 1:]):
                entry = {parent: entry}
            indent = "  " * (index + 1)
            rendered = json.dumps(entry, indent=2).replace("\n", "\n" + indent)
            comma = "," if members else ""
            suffix = source[start + 1:]
            newline = "" if suffix.startswith("\n") else "\n"
            return source[:start + 1] + f'\n{indent}"{key}": {rendered}{comma}{newline}' + suffix
        value, start, _ = members[key]
        if index < len(route) - 1 and not isinstance(value, dict):
            raise ValueError(f"expected a configuration object for {key}")

    # Preserve disabled or custom registrations. Migrate known script paths.
    if not isinstance(value, dict) or value.get("type") != "local":
        return source
    command = value.get("command")
    if not isinstance(command, list) or not command:
        return source
    old_path, new_path = command[-1], server["command"][-1]
    if not isinstance(old_path, str) or old_path == new_path:
        return source
    if Path(old_path).name not in ("taskscout-mcp.py", "taskscout_mcp.py"):
        return source
    _, begin, end = members_at(masked, start)["command"]
    argument = list(TOKEN.finditer(masked, begin, end))[-2]
    return source[:argument.start()] + json.dumps(new_path) + source[argument.end():]


def migrate_tool_permissions(source):
    masked = mask_jsonc(source)
    member = members_at(masked, masked.index("{")).get("permissions")
    if member is None or not isinstance(member[0], list):
        return source
    rules, begin, end = member
    existing = {item.get("action") for item in rules if isinstance(item, dict)
                and isinstance(item.get("action"), str)}
    action = re.compile(r'"action"\s*:\s*("(?:[^"\\]|\\.)*")')
    for match in reversed(list(action.finditer(masked, begin, end))):
        name = RENAMED_TOOLS.get(json.loads(match[1]))
        if name is not None and name not in existing:
            start, stop = match.span(1)
            source = source[:start] + json.dumps(name) + source[stop:]
    return source


SERVER_FALLBACK = "taskscout"
AGENT_FALLBACK = "task"


def is_taskscout_local_server(entry):
    if not isinstance(entry, dict) or entry.get("type") != "local":
        return False
    command = entry.get("command")
    if not isinstance(command, list) or not command:
        return False
    last = command[-1]
    return isinstance(last, str) and Path(last).name in ("taskscout-mcp.py", "taskscout_mcp.py")


def is_taskscout_agent(entry):
    return isinstance(entry, dict) and "opencode-agent.md" in entry.get("system", "")


def next_available_name(preferred, taken_lower):
    if preferred.lower() not in taken_lower:
        return preferred
    index = 2
    while f"{preferred}-{index}".lower() in taken_lower:
        index += 1
    return f"{preferred}-{index}"


def select_server_name(configs, route_prefix):
    taken_lower = set()
    for config in configs:
        node = config
        for key in route_prefix:
            node = node.get(key, {}) if isinstance(node, dict) else {}
        if not isinstance(node, dict):
            continue
        for name, entry in node.items():
            if is_taskscout_local_server(entry):
                return name, None
            taken_lower.add(name.lower())
    chosen = next_available_name(SERVER_FALLBACK, taken_lower)
    note = None
    if chosen != SERVER_FALLBACK:
        note = f'MCP server name "{SERVER_FALLBACK}" is already in use; registered TaskScout as "{chosen}".'
    return chosen, note


def select_agent_name(config_dir, current, existing_configs):
    taken_lower = set()
    for folder in ("agents", "agent"):
        parent = config_dir / folder
        if parent.is_dir():
            for path in parent.glob("*.md"):
                taken_lower.add(path.stem.lower())
    for config in [current, *existing_configs]:
        agents = config.get("agents") if isinstance(config, dict) else None
        if not isinstance(agents, dict):
            continue
        for name, entry in agents.items():
            if is_taskscout_agent(entry) and name not in ("TaskScout", "taskscout"):
                return name, None
            taken_lower.add(name.lower())
    chosen = next_available_name(AGENT_FALLBACK, taken_lower)
    note = None
    if chosen != AGENT_FALLBACK:
        note = f'Agent name "{AGENT_FALLBACK}" is already in use; registered the optional TaskScout agent as "{chosen}".'
    return chosen, note


def _is_legacy_routine_ask(rule, server_name="taskscout"):
    if not isinstance(rule, dict):
        return False
    actions = {
        f"{server_name}_settings",
        f"{server_name}_save_alias",
        f"{server_name}_remember_lookup_alias",
    }
    return (
        rule.get("action") in actions
        and rule.get("resource") == "*"
        and rule.get("effect") == "ask"
    )


def _strip_array_items(source, masked, array_start, array_end, predicate):
    elements = elements_at(masked, array_start)
    remove_indices = {i for i, (value, _, _) in enumerate(elements) if predicate(value)}
    if not remove_indices:
        return source
    kept_indices = [i for i in range(len(elements)) if i not in remove_indices]
    last_kept = kept_indices[-1] if kept_indices else -1
    updated = source
    for index in reversed(range(len(elements))):
        if index not in remove_indices:
            continue
        _, begin, end = elements[index]
        line_start = updated.rfind("\n", 0, begin) + 1
        own_line_prefix = not updated[line_start:begin].strip()
        if index < last_kept:
            comma = masked.index(",", end)
            cut_end = comma + 1
            if own_line_prefix:
                line_end = updated.find("\n", cut_end)
                if line_end != -1 and not updated[cut_end:line_end].strip():
                    updated = updated[:line_start] + updated[line_end + 1:]
                    continue
            while cut_end < len(updated) and updated[cut_end] in " \t":
                cut_end += 1
            updated = updated[:begin] + updated[cut_end:]
            continue
        cut_end = end
        after_end = SPACE.match(updated, end).end()
        if index == len(elements) - 1 and after_end < len(updated) and updated[after_end] == ",":
            cut_end = after_end + 1
        if index > 0:
            prev_comma = masked.index(",", elements[index - 1][2])
            if own_line_prefix:
                line_end = updated.find("\n", cut_end)
                if line_end != -1 and not updated[cut_end:line_end].strip():
                    updated = updated[:line_start] + updated[line_end + 1:]
                    updated = updated[:prev_comma] + updated[prev_comma + 1:]
                    continue
            if "\n" not in updated[prev_comma:begin]:
                updated = updated[:prev_comma] + updated[cut_end:]
            else:
                updated = updated[:begin] + updated[cut_end:]
                updated = updated[:prev_comma] + updated[prev_comma + 1:]
        else:
            if own_line_prefix:
                line_end = updated.find("\n", cut_end)
                if line_end != -1 and not updated[cut_end:line_end].strip():
                    updated = updated[:line_start] + updated[line_end + 1:]
                    continue
            updated = updated[:begin] + updated[cut_end:]
    if not kept_indices:
        new_end = array_end + (len(updated) - len(source))
        if not updated[array_start + 1:new_end - 1].strip():
            updated = updated[:array_start + 1] + updated[new_end - 1:]
    return updated


def remove_routine_ask_permissions(source, server_name="taskscout"):
    """Remove legacy wildcard ask rules for routine TaskScout settings/alias writes."""
    predicate = lambda rule: _is_legacy_routine_ask(rule, server_name=server_name)
    masked = mask_jsonc(source)
    root = members_at(masked, masked.index("{"))
    targets = []
    top_perms = root.get("permissions")
    if top_perms is not None and isinstance(top_perms[0], list):
        targets.append((top_perms[1], top_perms[2]))
    agents_member = root.get("agents")
    if agents_member is not None and isinstance(agents_member[0], dict):
        for entry, agent_start, _ in members_at(masked, agents_member[1]).values():
            if not is_taskscout_agent(entry):
                continue
            agent_perms = members_at(masked, agent_start).get("permissions")
            if agent_perms is not None and isinstance(agent_perms[0], list):
                targets.append((agent_perms[1], agent_perms[2]))
    for array_start, array_end in sorted(targets, reverse=True):
        source = _strip_array_items(source, masked, array_start, array_end, predicate)
    return source


def taskscout_tool_names(script, server_name="taskscout"):
    """Find the exposed MCP names without starting the server."""
    result = []
    for node in ast.walk(ast.parse(Path(script).read_text(encoding="utf-8"))):
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            if (isinstance(decorator, ast.Call) and
                    isinstance(decorator.func, ast.Attribute) and decorator.func.attr == "tool" and
                    isinstance(decorator.func.value, ast.Name) and decorator.func.value.id == "mcp"):
                name = next((kw.value.value for kw in decorator.keywords
                             if kw.arg == "name" and isinstance(kw.value, ast.Constant)), node.name)
                result.append(f"{server_name}_{name}")
    return sorted(result)


def taskscout_agent(script, global_rules=(), server_name="taskscout", home=None, darwin=None):
    """Build the focused agent while retaining applicable user tool restrictions."""
    reference = Path(script).resolve().parent.parent / "references"
    raw_home = Path(home) if home is not None else Path.home()
    homes = list(dict.fromkeys((str(raw_home), str(raw_home.resolve()))))
    is_darwin = (sys.platform == "darwin") if darwin is None else darwin
    prefix = f"{server_name}_"
    aux_actions = {"webfetch", "websearch", "notify_phone"}
    permissions = [
        {"action": "*", "resource": "*", "effect": "deny"},
        {"action": f"{prefix}*", "resource": "*", "effect": "allow"},
        {"action": "webfetch", "resource": "*", "effect": "allow"},
        {"action": "websearch", "resource": "*", "effect": "allow"},
        {"action": "notify_phone", "resource": "*", "effect": "allow"},
        *(
            {"action": "external_directory", "resource": f"{h}/*", "effect": "ask"}
            for h in homes
        ),
        *(
            {"action": "external_directory", "resource": f"{h}/Library/*", "effect": "deny"}
            for h in (homes if is_darwin else ())
        ),
        {"action": "external_directory", "resource": "*/.*", "effect": "deny"},
        {"action": "read", "resource": "*", "effect": "ask"},
        *(
            [{"action": "read", "resource": "Library/*", "effect": "deny"}]
            + [{"action": "read", "resource": f"{h}/Library/*", "effect": "deny"} for h in homes]
            if is_darwin else []
        ),
        {"action": "read", "resource": ".*", "effect": "deny"},
        {"action": "read", "resource": "*/.*", "effect": "deny"},
    ]
    names = taskscout_tool_names(script, server_name)
    for rule in global_rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("action"), str):
            continue
        action = rule["action"]
        if action == "*":
            permissions.append({**rule, "action": f"{prefix}*"})
        elif action.startswith(prefix):
            permissions.append(rule.copy())
        elif action in aux_actions and rule.get("effect") in {"deny", "ask"}:
            permissions.append(rule.copy())
        else:
            matched = [name for name in names if fnmatchcase(name, action)]
            permissions.extend({**rule, "action": name} for name in matched)
    return {
        "description": "Manage personal tasks, reminders, agendas and projects with TaskScout.",
        "mode": "primary",
        "system": "{file:" + str(reference / "opencode-agent.md") + "}",
        "permissions": permissions,
    }

def register_confirmation_instructions(source, script, existing_configs):
    path = str(Path(script).resolve().parent.parent / "references" / "opencode-confirmations.md")
    masked = mask_jsonc(source)
    member = members_at(masked, masked.index("{")).get("instructions")
    if any(path in config["instructions"] for config in existing_configs if isinstance(config, dict)
           and isinstance(config.get("instructions"), list)):
        return source
    if member is None:
        return register(source, ("instructions",), [path])
    instructions, begin, end = member
    if not isinstance(instructions, list) or path in instructions:
        return source
    insertion = len(masked[:end - 1].rstrip())
    return source[:insertion] + ("," if instructions else "") + "\n    " + json.dumps(path) + source[insertion:]



def register_agent(source, script, existing_configs, config_dir=None, server_name="taskscout"):
    current = json.loads(mask_jsonc(source))
    target_dir = Path(config_dir) if config_dir is not None else None
    taken_lower = set()
    if target_dir is not None:
        for folder in ("agents", "agent"):
            parent = target_dir / folder
            if parent.is_dir():
                for path in parent.glob("*.md"):
                    taken_lower.add(path.stem.lower())
    for config in [current, *existing_configs]:
        agents = config.get("agents") if isinstance(config, dict) else None
        if not isinstance(agents, dict):
            continue
        for name, entry in agents.items():
            if is_taskscout_agent(entry) and name not in ("TaskScout", "taskscout"):
                return source, None
            taken_lower.add(name.lower())
    for legacy_id in ("TaskScout", "taskscout"):
        agents = current.get("agents") if isinstance(current, dict) else None
        if isinstance(agents, dict) and legacy_id in agents and is_taskscout_agent(agents[legacy_id]):
            rename_taken = taken_lower - {legacy_id.lower()}
            chosen = next_available_name(AGENT_FALLBACK, rename_taken)
            if chosen == legacy_id:
                return source, None
            masked = mask_jsonc(source)
            _, start, _ = members_at(masked, masked.index("{"))["agents"]
            _, begin, _ = members_at(masked, start)[legacy_id]
            key = list(re.finditer(r'"' + re.escape(legacy_id) + r'"\s*:', masked[start:begin]))[-1]
            note = None
            if chosen != AGENT_FALLBACK:
                note = f'Agent name "{AGENT_FALLBACK}" is already in use; registered the optional TaskScout agent as "{chosen}".'
            updated = source[:start + key.start()] + json.dumps(chosen) + source[start + key.start() + len(json.dumps(legacy_id)):]
            return updated, note
    chosen = next_available_name(AGENT_FALLBACK, taken_lower)
    note = None
    if chosen != AGENT_FALLBACK:
        note = f'Agent name "{AGENT_FALLBACK}" is already in use; registered the optional TaskScout agent as "{chosen}".'
    rules = []
    for config in [*existing_configs, current]:
        if isinstance(config, dict) and isinstance(config.get("permissions"), list):
            rules.extend(
                rule for rule in config["permissions"]
                if not _is_legacy_routine_ask(rule, server_name=server_name)
            )
    return register(source, ("agents", chosen), taskscout_agent(script, rules, server_name=server_name)), note


def main():
    args = sys.argv[1:]
    with_agent = False
    if "--with-agent" in args:
        with_agent = True
        args.remove("--with-agent")
    elif "--no-agent" in args:
        args.remove("--no-agent")
    config_dir, script, uv, major = args
    directory = Path(config_dir)
    configs = [directory / "opencode.jsonc", directory / "opencode.json"]
    server = {
        "type": "local",
        "command": [uv, "run", "--no-project", "--with", "mcp==1.30.0", "python", script],
    }
    route_prefix = ("mcp",)
    if int(major) >= 2:
        route_prefix = ("mcp", "servers")
        server["codemode"] = False

    existing_data = []
    config = configs[-1]
    chosen_existing = False
    for candidate in configs:
        if not candidate.exists():
            continue
        data = json.loads(mask_jsonc(candidate.read_text(encoding="utf-8")))
        existing_data.append(data)
        node = data
        for key in route_prefix:
            node = node.get(key, {}) if isinstance(node, dict) else {}
        if not chosen_existing and isinstance(node, dict) and any(
            is_taskscout_local_server(entry) for entry in node.values()
        ):
            config = candidate
            chosen_existing = True
    if not chosen_existing:
        if configs[0].exists():
            config = configs[0]
        elif configs[1].exists():
            config = configs[1]
    config = config.resolve()
    source = config.read_text(encoding="utf-8") if config.exists() else "{}\n"
    current_data = json.loads(mask_jsonc(source))
    other_configs = [json.loads(mask_jsonc(candidate.read_text(encoding="utf-8")))
                     for candidate in configs if candidate.is_file() and candidate.resolve() != config]
    server_name, server_note = select_server_name([current_data, *other_configs], route_prefix)
    route = (*route_prefix, server_name)
    updated = register(source, route, server)
    notes = [server_note] if server_note else []
    if int(major) >= 2:
        updated = remove_routine_ask_permissions(
            migrate_tool_permissions(updated), server_name=server_name
        )
        if with_agent:
            updated, agent_note = register_agent(
                updated, script, other_configs, config_dir=directory, server_name=server_name
            )
            if agent_note:
                notes.append(agent_note)
        updated = register_confirmation_instructions(updated, script, other_configs)
    if updated == source:
        return

    config.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=config.parent, delete=False) as output:
        pending = Path(output.name)
        try:
            with output:
                output.write(updated)
            if config.exists():
                pending.chmod(stat.S_IMODE(config.stat().st_mode))
            os.replace(pending, config)
        finally:
            if pending.exists():
                pending.unlink()
    for note in notes:
        print(note)
    print(f"Updated TaskScout configuration in {config}. Restart OpenCode to load it.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f"OpenCode setup could not update its configuration: {error}")
