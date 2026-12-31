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


def require_alias_confirmation(source):
    rule = {"action": "taskscout_save_alias", "resource": "*", "effect": "ask"}
    masked = mask_jsonc(source)
    member = members_at(masked, masked.index("{")).get("permissions")
    if member is None:
        return register(source, ("permissions",), [rule])
    rules, begin, end = member
    if not isinstance(rules, list) or any(
        isinstance(item, dict) and item.get("action") == rule["action"] for item in rules
    ):
        return source
    insertion = len(masked[:end - 1].rstrip())
    separator = "," if rules else ""
    return source[:insertion] + separator + "\n    " + json.dumps(rule) + source[insertion:]


def taskscout_tool_names(script):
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
                result.append("taskscout_" + name)
    return sorted(result)


def taskscout_agent(script, global_rules=()):
    """Build the focused agent while retaining applicable user tool restrictions."""
    directory = Path(script).resolve().parent.parent
    reference = directory / "references"
    permissions = [
        {"action": "*", "resource": "*", "effect": "deny"},
        {"action": "taskscout_*", "resource": "*", "effect": "allow"},
        {"action": "read", "resource": str(reference / "**"), "effect": "allow"},
        {"action": "external_directory", "resource": str(directory), "effect": "allow"},
        {"action": "external_directory", "resource": str(directory / "**"), "effect": "allow"},
    ]
    names = taskscout_tool_names(script)
    for rule in global_rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("action"), str):
            continue
        action = rule["action"]
        if action == "*":
            permissions.append({**rule, "action": "taskscout_*"})
        elif action.startswith("taskscout_"):
            permissions.append(rule.copy())
        else:
            matched = [name for name in names if fnmatchcase(name, action)]
            if not matched and fnmatchcase("taskscout_save_alias", action):
                matched = ["taskscout_save_alias"]
            permissions.extend({**rule, "action": name} for name in matched)
    # Preserve an explicit denial. Otherwise an alias always needs a user decision.
    alias_effect = next((rule["effect"] for rule in reversed(permissions)
                         if fnmatchcase("taskscout_save_alias", rule["action"])
                         and rule.get("resource") == "*"), "ask")
    if alias_effect == "allow":
        permissions.append({"action": "taskscout_save_alias", "resource": "*", "effect": "ask"})
    return {
        "description": "Manage personal tasks, reminders, agendas and projects with TaskScout.",
        "mode": "primary",
        "system": "{file:" + str(reference / "opencode-agent.md") + "}\nInstalled TaskScout directory: " + str(directory),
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



def register_agent(source, script, existing_configs):
    current = json.loads(mask_jsonc(source))
    for config in [current, *existing_configs]:
        agents = config.get("agents") if isinstance(config, dict) else None
        if not isinstance(agents, dict):
            continue
        if "Tasks" in agents:
            return source
        for legacy_id in ("TaskScout", "taskscout"):
            if legacy_id not in agents:
                continue
            legacy = agents[legacy_id]
            if config is current and isinstance(legacy, dict) and "opencode-agent.md" in legacy.get("system", ""):
                masked = mask_jsonc(source)
                _, start, _ = members_at(masked, masked.index("{"))["agents"]
                _, begin, _ = members_at(masked, start)[legacy_id]
                key = list(re.finditer(r'"' + re.escape(legacy_id) + r'"\s*:', masked[start:begin]))[-1]
                return source[:start + key.start()] + '"Tasks"' + source[start + key.start() + len(json.dumps(legacy_id)):]
            return source
    rules = []
    for config in [*existing_configs, current]:
        if isinstance(config, dict) and isinstance(config.get("permissions"), list):
            rules.extend(config["permissions"])
    return register(source, ("agents", "Tasks"), taskscout_agent(script, rules))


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
    route = ("mcp", "taskscout")
    if int(major) >= 2:
        route = ("mcp", "servers", "taskscout")
        server["codemode"] = False

    config = configs[-1]
    for candidate in configs:
        if not candidate.exists():
            continue
        config = candidate
        data = json.loads(mask_jsonc(candidate.read_text(encoding="utf-8")))
        for key in route[:-1]:
            data = data.get(key, {}) if isinstance(data, dict) else {}
        if isinstance(data, dict) and route[-1] in data:
            break
    else:
        if configs[0].exists():
            config = configs[0]
    config = config.resolve()
    source = config.read_text(encoding="utf-8") if config.exists() else "{}\n"
    updated = register(source, route, server)
    if int(major) >= 2:
        updated = require_alias_confirmation(migrate_tool_permissions(updated))
        # Existing user-defined agents take precedence over the installed profile.
        other_configs = [json.loads(mask_jsonc(candidate.read_text(encoding="utf-8")))
                         for candidate in configs if candidate.is_file() and candidate.resolve() != config]
        if with_agent and not any((directory / folder / "taskscout.md").exists() for folder in ("agents", "agent")):
            updated = register_agent(updated, script, other_configs)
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
    print(f"Updated TaskScout configuration in {config}. Restart OpenCode to load it.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f"OpenCode setup could not update its configuration: {error}")
