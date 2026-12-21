#!/usr/bin/env python3
"""Create or update a daily TaskScout agenda in a dedicated OpenCode Tasks session."""

import argparse
from datetime import time
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from time import time as unix_time
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


AUTOMATIONS = "/api/experimental/automation"
PROMPT = (
    "Use TaskScout to show my complete agenda for today. If any tasks are listed, add a Markdown "
    "horizontal rule (--- with blank lines on both sides), followed by exactly one specific, "
    "practical offer to help with exactly one listed task, without alternatives. Wait for my "
    "choice before acting."
)
PHONE_MARKER = "[notify-phone]"


def daily_trigger(clock, timezone):
    try:
        local = time.fromisoformat(clock)
        if clock != local.strftime("%H:%M"):
            raise ValueError()
        ZoneInfo(timezone)
    except ValueError as error:
        raise ValueError("Use a local 24-hour time in HH:MM format and an IANA time zone.") from error
    except ZoneInfoNotFoundError as error:
        raise ValueError(f"Unknown IANA time zone: {timezone}") from error
    return {"type": "cron", "cron": f"{local.minute} {local.hour} * * *", "tz": timezone}


def query(route, **params):
    return route + "?" + urlencode(params)


def request(executable, method, route, payload=None):
    command = [executable, "api", method, route]
    if payload is not None:
        command += ["--data", json.dumps(payload)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError(f"OpenCode API {method} {route} failed: {result.stderr.strip()}")
    return json.loads(result.stdout)["data"] if result.stdout.strip() else None


def phone_ready(call, directory, session_id):
    location = {"location[directory]": directory}
    plugins = call("GET", query("/api/plugin", **location))
    if not any(plugin.get("id") == "scheduled-phone-alerts" and
               plugin.get("state", {}).get("status") == "active" for plugin in plugins):
        raise RuntimeError("Install and load the optional scheduled-phone-alerts plugin first.")
    push = call("GET", "/api/experimental/push")
    now = int(unix_time() * 1000)
    if push["settings"]["paused"]:
        raise RuntimeError("OpenCode push notifications are paused. Check notification settings.")
    session_bell = push.get("sessions", {}).get(session_id, {})
    if session_bell.get("level") == "none":
        raise RuntimeError("Notifications are disabled for the agenda session.")
    for device in push["devices"]:
        bell = device.get("sessions", {}).get(session_id, {})
        level = bell.get("level", session_bell.get("level", device["settings"]["default"]))
        if not device["paused"] and device["expiresAt"] > now and level in ("all", "attention"):
            return
    raise RuntimeError("No paired, enabled phone can receive agenda alerts. Check the mobile client.")


def schedule_agenda(call, name, directory, trigger, notify_phone):
    matches = [entry for entry in call("GET", AUTOMATIONS) if entry["name"] == name]
    if len(matches) > 1:
        raise RuntimeError(f"Multiple automations named {name!r}. Choose a unique name.")
    existing = matches[0] if matches else None
    if existing and Path(existing["directory"]).resolve() != Path(directory):
        raise RuntimeError(f"An automation named {name!r} exists in another directory.")

    location = {"location[directory]": directory}
    agents = call("GET", query("/api/agent", **location))
    if not any(agent.get("id") == "Tasks" and agent.get("mode") == "primary" for agent in agents):
        raise RuntimeError("The TaskScout Tasks primary agent is unavailable in this directory.")
    servers = call("GET", query("/api/mcp", **location))
    if not any(server.get("name") == "taskscout" and
               server.get("status", {}).get("status") == "connected" for server in servers):
        raise RuntimeError("The TaskScout MCP server is not connected in this directory.")
    # The deterministic ID makes a retry after partial creation reuse its
    # dedicated session. Existing agenda prompts targeting Tasks retain that
    # session, preserving the report history and links.
    session = None
    if existing and existing["action"]["type"] == "prompt":
        action = existing["action"]
        if "agenda" not in action["prompt"].casefold():
            raise RuntimeError("The named automation does not contain an agenda prompt.")
        if target := action.get("to", {}).get("session"):
            candidate = call("GET", "/api/session/" + target)
            if candidate.get("agent") == "Tasks":
                session = candidate
    elif existing:
        raise RuntimeError("The named automation is not a prompt action. Inspect it before replacing it.")

    if session is None:
        key = sha256(f"{directory}\0{name}".encode()).hexdigest()[:24]
        session = call("POST", "/api/session", {
            "id": "ses_taskscout_agenda_" + key,
            "title": name,
            "agent": "Tasks",
            "location": {"directory": directory},
        })
    if session.get("agent") != "Tasks" or Path(session["location"]["directory"]).resolve() != Path(directory):
        raise RuntimeError("The agenda session could not be verified as a local Tasks session.")
    session_id = session["id"]
    prompt = existing["action"]["prompt"] if existing else PROMPT
    lines = prompt.strip().splitlines()
    marked = lines[-1].strip() == PHONE_MARKER
    if marked:
        lines.pop()
    if notify_phone is None:
        notify_phone = marked
    prompt = "\n".join(lines).rstrip()
    if notify_phone:
        phone_ready(call, directory, session_id)
        prompt += "\n" + PHONE_MARKER
    action = {"type": "prompt", "prompt": prompt, "to": {"session": session_id}}
    payload = {"trigger": trigger, "action": action}
    if existing:
        result = call("PATCH", f"{AUTOMATIONS}/{existing['id']}", payload)
    else:
        result = call("POST", AUTOMATIONS, {
            **payload, "name": name, "directory": directory, "sessionID": session_id,
        })

    saved = call("GET", f"{AUTOMATIONS}/{result['id']}")
    if (saved["trigger"]["type"] != "cron" or saved["trigger"]["cron"] != trigger["cron"]
            or saved["tz"] != trigger["tz"] or saved["action"] != action):
        raise RuntimeError("The saved automation differs from the requested agenda.")
    return {
        "automationID": saved["id"],
        "name": saved["name"],
        "status": saved["status"],
        "sessionID": session_id,
        "agent": "Tasks",
        "cron": saved["trigger"]["cron"],
        "timezone": saved["tz"],
        "nextDueAt": saved.get("nextDueAt"),
        "phoneNotifications": notify_phone,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--time", required=True, help="daily local time, HH:MM")
    parser.add_argument("--timezone", required=True, help="IANA time zone")
    parser.add_argument("--name", default="Daily TaskScout agenda", help="unique automation name")
    parser.add_argument("--directory", type=Path, default=Path.home())
    parser.add_argument("--opencode", default="opencode", help="OpenCode CLI executable")
    notifications = parser.add_mutually_exclusive_group()
    notifications.add_argument("--notify-phone", dest="notify_phone", action="store_true",
                               help="opt in to alerts via the loaded scheduled-phone-alerts plugin")
    notifications.add_argument("--no-phone-notification", dest="notify_phone", action="store_false",
                               help="use the client's normal notifications")
    parser.set_defaults(notify_phone=None)
    args = parser.parse_args()
    try:
        executable = shutil.which(args.opencode)
        if not executable:
            raise RuntimeError("OpenCode CLI was not found. Pass its executable with --opencode.")
        directory = args.directory.resolve(strict=True)
        if not directory.is_dir():
            raise ValueError("The agenda directory must be a directory.")
        trigger = daily_trigger(args.time, args.timezone)

        def call(method, route, payload=None):
            return request(executable, method, route, payload)

        result = schedule_agenda(call, args.name, str(directory), trigger, args.notify_phone)
        print(json.dumps(result, indent=2))
    except (RuntimeError, ValueError, KeyError, OSError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"Could not configure the daily agenda: {error}\n")


if __name__ == "__main__":
    main()
