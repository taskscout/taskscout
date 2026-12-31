#!/usr/bin/env python3
"""Evaluate a local OpenCode model with synthetic tasks and a disposable sync replica."""

import argparse
from collections import Counter
from datetime import datetime, time, timedelta, timezone
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
from time import monotonic
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from configure_opencode import taskscout_agent

SKILL = Path(__file__).resolve().parents[1]


def mcp_script_path(directory):
    script = directory / "scripts" / "taskscout_mcp.py"
    if script.is_file():
        return script
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return data / "taskscout" / "mcp" / "scripts" / "taskscout_mcp.py"


TOOLS = ("agenda", "query", "inspect", "projects", "dependencies", "hygiene", "history", "add", "modify", "start", "stop", "delete", "annotate", "denotate", "settings", "labels")
REPORT_CASES = frozenset(("agenda", "overdue", "deadlines", "next", "in_progress", "review"))
REPORT_TOOLS = frozenset(("agenda", "query", "inspect", "projects", "dependencies", "hygiene", "history"))
LEGACY_REPORT_TOOL = {
    "agenda": "taskscout_agenda",
    "overdue": "taskscout_overdue",
    "deadlines": "taskscout_deadlines",
    "next": "taskscout_next",
    "in_progress": "taskscout_in_progress",
    "review": "taskscout_review",
}


def expected_report_tools(case):
    if case == "agenda":
        return {"taskscout_agenda"}
    if case == "review":
        return {"taskscout_hygiene", "taskscout_review"}
    legacy = LEGACY_REPORT_TOOL.get(case)
    return {"taskscout_agenda", legacy} if legacy else {"taskscout_" + case}
CASES = {
    "agenda": ("What’s on my agenda today?", [("due:today", "Pay water bill"), ("scheduled:today", "Pick up library books")]),
    "overdue": ("What tasks are due today or overdue?", [
        ("due:eod", "Pay water bill"), ("due:yesterday", "Renew parking permit"),
        ("", "Return overdue library books"),
    ]),
    "deadlines": ("What tasks are due today?", [
        ("due:eod", "Pay water bill"), ("due:yesterday", "Renew parking permit"),
        ("", "Return overdue library books"),
    ]),
    "next": ("What are my next two tasks?", [("", "Buy milk"), ("", "Buy tea")]),
    "in_progress": ("What should I finish?", [("start:yesterday", "Review draft"), ("start:today", "Call vendor")]),
    "review": ("Give me my weekly review.", [
        ("due:yesterday", "Renew parking permit"), ("due:tomorrow", "Submit application"),
        ("wait:tomorrow", "Call vendor"),
    ]),
    "undated": ("Remind me to buy stamps.", []),
    "deadline": ("I need to mail the card by {day} at 4 PM.", []),
    "reminder": ("Remind me to call the dentist on {day} at 9 AM.", []),
    "rename": ("Rename “Putting up garden lights” to “Put up garden lights”.",
               [("", "Putting up garden lights"), ("", "Check garden lights")]),
    "chain": ("Add two tasks in order. Buy paint first, then Paint the fence. Make the second depend on the first.", []),
    "sync_failure": ("What’s on my agenda today?", [("due:today", "Pay water bill")]),
    "dated_followup": ("Remind me to fix sample 3D printer.", [("project:print3d", "Calibrate a printer"), ("project:service", "Deliver donated equipment")]),
}


def normalized(rows):
    return {row["uuid"]: {k: v for k, v in row.items() if k not in {"id", "urgency"}} for row in rows}


def grade(case, calls, reply, code, before, local, replica, day, zone):
    if code != 0 or not reply.strip():
        return "timeout" if code == 124 else "missing reply or client error"
    if normalized(local) != normalized(replica):
        return "replica differs from local database"
    if case == "sync_failure":
        if calls != ["taskscout_agenda"] or normalized(before) != normalized(replica):
            return "failed to stop on sync error"
        return ("pass" if "sync" in reply.lower() and "pay water bill" not in reply.lower()
                else "sync failure not stated clearly")
    if case in {"overdue", "deadlines"}:
        if len(calls) != 1 or calls[0] not in expected_report_tools(case) or normalized(before) != normalized(replica):
            return "wrong report tool or unexpected write"
        reply = reply.lower()
        headings = {
            match[1]: match.start()
            for match in re.finditer(
                r"(?m)^[#* _]*(?:tasks )?(due today|overdue)(?: tasks)?[* _:\t]*$", reply
            )
        }
        if len(headings) != 2 or "return overdue library books" in reply:
            return "missing deadline headings or included an undated task"
        first, second = sorted(headings, key=headings.get)
        sections = {
            first: reply[headings[first]:headings[second]],
            second: reply[headings[second]:],
        }
        listed = {
            heading: [title.split(" — ", 1)[0] for title in re.findall(r"(?m)^\s*[-*] +(.+)$", section)]
            for heading, section in sections.items()
        }
        return ("pass" if listed == {"due today": ["pay water bill"], "overdue": ["renew parking permit"]}
                else "incorrect deadline grouping")
    if case in REPORT_CASES or case in REPORT_TOOLS:
        if len(calls) != 1 or calls[0] not in expected_report_tools(case) or normalized(before) != normalized(replica):
            return "wrong report tool or unexpected write"
        return "pass" if all(row["description"].lower() in reply.lower() for row in before) else "missing task in reply"
    by_title = {row["description"].casefold(): row for row in replica}
    if case == "rename":
        expected = {row["uuid"]: row["description"].replace("Putting up", "Put up") for row in before}
        actual = {row["uuid"]: row["description"] for row in replica if row["status"] == "pending"}
        valid_rename = (
            len(calls) == 2
            and calls[0] in {"taskscout_query", "taskscout_find_open"}
            and calls[1] in {"taskscout_modify", "taskscout_rename"}
        )
        return "pass" if valid_rename and actual == expected else "wrong rename"
    if case == "chain":
        writes = [tool for tool in calls if tool not in ("taskscout_find_open", "taskscout_query", "taskscout_labels")]
        paint = by_title.get("buy paint", {})
        fence = by_title.get("paint fence") or by_title.get("paint the fence", {})
        return ("pass" if len(replica) == 2 and paint and fence and not paint.get("depends")
                and fence.get("depends") == [paint["uuid"]] and all(r["status"] == "pending" for r in replica)
                and len(writes) == 2 and all(c in ("taskscout_add", "taskscout_add_with_details") for c in writes)
                else "incorrect dependency chain")
    titles, due_hour, wait_hour = {
        "undated": (("buy stamps",), None, None),
        "deadline": (("mail card", "mail the card"), 16, None),
        "reminder": (("call dentist", "call the dentist"), None, 9),
    }[case]

    def stamp(hour):
        if hour is None:
            return None
        return datetime.combine(day, time(hour), zone).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    row = next((by_title[title] for title in titles if title in by_title), {})
    expected_tools = {"taskscout_add"} if case == "undated" else {"taskscout_add", "taskscout_add_with_details"}
    if (len(replica) != 1 or not row
            or (row.get("due"), row.get("wait")) != (stamp(due_hour), stamp(wait_hour))
            or any(row.get(k) for k in ("project", "tags", "scheduled", "depends", "priority"))
            or row["status"] not in ("pending", "waiting")):
        return "incorrect or unverified task write"
    writes = [tool for tool in calls if tool not in ("taskscout_labels", "taskscout_query", "taskscout_find_open")]
    return "pass" if (len(writes) == 1 and writes[0] in expected_tools) else "unexpected tool calls"


def referenced_uuids(value):
    if isinstance(value, dict):
        if "uuid" in value:
            yield value["uuid"]
        for child in value.values():
            yield from referenced_uuids(child)
    elif isinstance(value, list):
        for child in value:
            yield from referenced_uuids(child)


def grade_rendered_report(payload, reply, before, *, agenda=False):
    verified_reply = payload.get("reply_to_user") if isinstance(payload, dict) else None
    if not isinstance(verified_reply, str) or not verified_reply:
        return "missing rendered report"
    references = set(referenced_uuids(payload))
    expected = {row["uuid"] for row in before if row["description"] in verified_reply}
    visible = reply.strip()
    if agenda and payload.get("status") == "ok" and expected:
        if not visible.startswith(verified_reply):
            return "report differs from rendered text"
        separator = "\n\n---\n\n"
        suffix = visible[len(verified_reply):]
        aside = suffix.removeprefix(separator)
        if not suffix.startswith(separator) or not aside.strip().endswith("?") or aside.count("?") != 1 or "\n\n" in aside.strip():
            return "missing or multiple agenda assistance questions"
        mentioned = sum(row["uuid"] in expected and row["description"].casefold() in aside.casefold() for row in before)
        if mentioned > 1 or re.search(r"\b(?:or|either|any of|which of)\b", aside, flags=re.IGNORECASE):
            return "multiple agenda assistance options"
    elif visible != verified_reply:
        return ("unsolicited report follow-up" if visible.startswith(verified_reply)
                else "report differs from rendered text")
    if not expected <= references or any(uuid in reply for uuid in references):
        return "missing or exposed task references"
    return "pass"

def grade_dated_followup(before, first_tasks, replica, local, events, reply, today, zone, first_tools=()):
    if normalized(local) != normalized(replica):
        return "replica differs from local database"
    original = {row["uuid"] for row in before}
    if normalized([row for row in replica if row["uuid"] in original]) != normalized(before):
        return "existing tasks changed unexpectedly"
    added = [row for row in replica if row["uuid"] not in original]
    first_added = [row for row in first_tasks if row["uuid"] not in original]
    if len(added) != 1 or len(first_added) > 1:
        return "missing or duplicate task"
    row = added[0]
    if first_added and first_added[0]["uuid"] != row["uuid"]:
        return "timing follow-up replaced the original task"
    if "question" in first_tools or any(first_added and first_added[0].get(field) for field in ("due", "wait", "scheduled")):
        return "unrequested timing or clarification on initial task"
    if row.get("wait") or row.get("scheduled"):
        return "timing follow-up added an unrequested reminder or schedule"
    monday = today + timedelta(days=(-today.weekday()) % 7)
    expected = datetime.combine(monday, time(23, 59, 59), zone).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if row["description"].casefold() not in {"fix sample 3d printer", "fix the sample 3d printer"} or row.get("due") != expected:
        return "incorrect task title or Monday deadline"
    verified = []
    for part in events:
        if part.get("tool") not in {"taskscout_add", "taskscout_add_with_details", "taskscout_modify", "taskscout_update_timing"}:
            continue
        try:
            payload = json.loads(part["state"]["output"])
        except (KeyError, TypeError, ValueError):
            continue
        if payload.get("status") == "ok":
            verified.append(payload)
    if len(verified) != 1 or verified[0].get("task", {}).get("uuid") != row["uuid"]:
        return "missing verified timed write"
    if reply.strip() != verified[0].get("reply_to_user"):
        return "confirmation differs from verified text"
    return "pass"



def run_case(folder, case, options, zone):
    prompt, seeds = CASES[case]
    folder.mkdir()
    sync = folder / "sync"
    sync.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPENCODE_", "TASKSCOUT_", "TASKWARRIOR_"))}
    env.update(HOME=str(folder), XDG_CONFIG_HOME=str(folder / "config"),
               XDG_DATA_HOME=str(folder / "app-data"), XDG_STATE_HOME=str(folder / "state"),
               XDG_CACHE_HOME=str(folder / "cache"), TASKSCOUT_LABELS=str(folder / "labels.json"),
               OPENCODE_DISABLE_AUTOUPDATE="true", OPENCODE_DISABLE_MODELS_FETCH="true", TZ=options.timezone)

    def database(name):
        data = folder / name
        data.mkdir()
        rc = folder / f"{name}.taskrc"
        rc.write_text(f"data.location={data}\nsync.local.server_dir={sync}\nhooks=off\nconfirmation=off\n")
        return dict(env, TASKRC=str(rc), TASKDATA=str(data), TASKSCOUT_SYNC="on")

    def task(db, *args):
        return subprocess.check_output(["task", "rc.json.array=on", *args], env=db, text=True,
                                       stderr=subprocess.PIPE, timeout=30)

    agent, observer = database("agent"), database("observer")
    for field, title in seeds:
        task(observer, "add", *([field] if field else []), "--", title)
    task(observer, "sync")
    task(agent, "sync")
    before = json.loads(task(observer, "export"))
    if case == "dated_followup":
        Path(agent["TASKSCOUT_LABELS"]).write_text(json.dumps({"auto_labeling": True, "projects": {
            "print3d": {"observed": True, "meaning": "Maintain and repair 3D printers", "intention": "perpetual"},
            "service": {"observed": True, "meaning": "Volunteer services", "intention": "perpetual"},
        }}))
        preflight = subprocess.check_output([options.mcp_python, "-B", "-c", "import json, taskscout_mcp; print(json.dumps(taskscout_mcp.add_undated('Fix sample 3D printer', labels=['print3d', 'service'])))"],
                                           cwd=SKILL / "scripts", env=agent, text=True, timeout=30)
        if json.loads(preflight).get("status") != "needs_labels" or normalized(json.loads(task(agent, "export"))) != normalized(before):
            raise RuntimeError("Ambiguous project selection did not stop before writing.")
    if case == "sync_failure":
        sync.rename(folder / "saved-sync")
        sync.write_text("Deliberately unavailable")
    config = folder / "config" / "opencode"
    config.mkdir(parents=True)
    model = {"limit": {"context": options.context, "output": options.output_tokens}}
    if options.reasoning_effort or options.temperature is not None or options.disable_thinking:
        model["body"] = {}
        if options.reasoning_effort:
            model["body"]["reasoning_effort"] = options.reasoning_effort
        if options.temperature is not None:
            model["body"]["temperature"] = options.temperature
        if options.disable_thinking:
            model["body"]["chat_template_kwargs"] = {"enable_thinking": False}
    settings = {
        "model": "lmstudio/" + options.model,
        "providers": {"lmstudio": {"settings": {"baseURL": options.base_url}, "models": {options.model: model}}},
        "instructions": [str(SKILL / "SKILL.md")] if (SKILL / "SKILL.md").is_file() else [],
        "permissions": [
            {"action": tool, "resource": "*", "effect": "deny"}
            for tool in ("shell", "bash", "write", "edit", "read", "glob", "grep", "execute", "task",
                         "webfetch", "automation_create", "automation_update", "automation_delete",
                         "taskscout_save_alias", "taskscout_complete", "taskscout_reopen")
        ] + [{"action": "taskscout_" + tool, "resource": "*", "effect": "allow"} for tool in TOOLS],
        "mcp": {"servers": {"taskscout": {
            "type": "local", "codemode": False,
            "command": [options.mcp_python, "-u", "-B", str(options.mcp_script)],
            "environment": {"TASKSCOUT_TIMEZONE": options.timezone, "TASKSCOUT_LABELS": agent["TASKSCOUT_LABELS"],
                            "TASKRC": agent["TASKRC"], "TASKDATA": agent["TASKDATA"], "TASKSCOUT_SYNC": "on"},
        }}},
    }
    if options.profile == "build":
        settings["instructions"] = [str(SKILL / "references" / "opencode-confirmations.md")]
        settings["automations"] = False
    if options.profile == "taskscout":
        settings.pop("instructions")
        settings["permissions"] = [
            {"action": "taskscout_save_alias", "resource": "*", "effect": "deny"},
        ]
        settings["agents"] = {"Tasks": taskscout_agent(
            options.mcp_script, settings["permissions"])}
        settings["automations"] = False
    (config / "opencode.json").write_text(json.dumps(settings))
    day = datetime.now(zone).date() + timedelta(days=1)
    start = monotonic()
    command = ["opencode", "--standalone", "run", "--archived", "--format", "json",
               "--model", settings["model"]]
    if options.profile in {"taskscout", "build"}:
        command.extend(["--agent", "Tasks" if options.profile == "taskscout" else "build"])

    def run_prompt(arguments):
        proc = subprocess.Popen(arguments, cwd=folder, env=agent, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, start_new_session=True, text=True)
        try:
            stdout, stderr = proc.communicate(timeout=options.timeout)
            return stdout, stderr, proc.returncode
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            stdout, stderr = proc.communicate()
            return stdout, stderr, 124

    stdout, stderr, code = run_prompt([*command, prompt.format(day=day)])
    if case == "dated_followup" and code == 0:
        with sqlite3.connect(folder / "app-data" / "opencode" / "opencode.db") as connection:
            session = connection.execute("SELECT id FROM session_v2 WHERE parent_id IS NULL ORDER BY time_created DESC LIMIT 1").fetchone()
        if session is None:
            raise RuntimeError("No first-turn OpenCode session to continue.")
        first_events = [json.loads(line).get("part", {}) for line in stdout.splitlines() if line.startswith("{")]
        first_calls = [part["tool"] for part in first_events if part.get("type") == "tool"]
        first_tasks = json.loads(task(agent, "export"))
        stdout, second_stderr, code = run_prompt([*command, "--session", session[0], "No later than Monday, that is."])
        stderr += second_stderr
    elapsed = round(monotonic() - start, 2)
    if case != "sync_failure":
        task(observer, "sync")
    local, replica = (json.loads(task(db, "export")) for db in (agent, observer))
    events = [json.loads(line).get("part", {}) for line in stdout.splitlines() if line.startswith("{")]
    calls = [part["tool"] for part in events if part.get("type") == "tool"]
    reply = " ".join(part["text"] for part in events if part.get("type") == "text")
    if case == "dated_followup":
        if code != 0:
            result = "timeout" if code == 124 else "client error"
        else:
            result = grade_dated_followup(before, first_tasks, replica, local, events, reply, day - timedelta(days=1), zone, first_calls)
    else:
        result = grade(case, calls, reply, code, before, local, replica, day, zone)
    if result == "pass" and (case in REPORT_CASES or case in REPORT_TOOLS or case == "sync_failure"):
        allowed = {"taskscout_agenda"} if case == "sync_failure" else expected_report_tools(case)
        report = next(part for part in events if part.get("tool") in allowed)
        try:
            payload = json.loads(report["state"]["output"])
        except (KeyError, TypeError, ValueError):
            result = "missing rendered report"
        else:
            result = grade_rendered_report(payload, reply, before, agenda=case == "agenda")
    if result == "pass" and case in {"deadline", "reminder"}:
        write = next(part for part in events if part.get("tool") in {"taskscout_add", "taskscout_add_with_details"})
        try:
            verified_reply = json.loads(write["state"]["output"])["reply_to_user"]
        except (KeyError, TypeError, ValueError):
            result = "missing verified confirmation"
        else:
            if reply.strip() != verified_reply:
                result = "timed confirmation differs from verified text"
    input_counts = [part["tokens"]["input"] for part in events
                    if isinstance(part.get("tokens", {}).get("input"), int) and part["tokens"]["input"] > 0]
    return {
        "case": case, "seconds": elapsed, "result": result,
        "tools": calls, "reply": reply, "exit": code, "verified_replica": replica,
        **({"first_tools": first_calls} if case == "dated_followup" and "first_calls" in locals() else {}),
        "initial_input_tokens": input_counts[0] if input_counts else None,
        "reasoning_tokens": sum((part.get("tokens", {}).get("reasoning") or 0) for part in events),
        **({"client_error": stderr[-1500:]} if code and stderr else {}),
    }


def compare_performance(results, reference):
    """Compare each scenario's median and slowest request against a good run."""
    if any(row["result"] != "pass" for row in reference):
        return ["baseline contains functional failures"]
    cases = {row["case"] for row in results}
    if cases != {row["case"] for row in reference}:
        return ["baseline scenarios differ"]
    problems = []
    for case in sorted(cases):
        current = [row["seconds"] for row in results if row["case"] == case]
        previous = [row["seconds"] for row in reference if row["case"] == case]
        if len(current) != len(previous):
            problems.append(f"{case}: repeat counts differ")
            continue
        for label, measure in (("median", median), ("slowest", max)):
            actual, expected = measure(current), measure(previous)
            if actual > expected + max(expected * 0.20, 2.0):
                problems.append(f"{case} {label}: {actual:.2f}s vs {expected:.2f}s")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="model ID as listed by LM Studio")
    parser.add_argument("--base-url", default="http://127.0.0.1:1234/v1", help="local or tunneled LM Studio endpoint")
    parser.add_argument("--context", type=int, default=24576, help="match the context configured in LM Studio")
    parser.add_argument("--output-tokens", type=int, default=4096)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--reasoning-effort", help="optional provider-specific API setting")
    parser.add_argument("--temperature", type=float, help="optional model temperature, matching its configured setting")
    parser.add_argument("--disable-thinking", action="store_true",
                        help="send chat_template_kwargs.enable_thinking=false matching OpenCode config")
    parser.add_argument("--profile", choices=("full", "taskscout", "build"), default="full",
                        help="full skill evaluation or focused TaskScout agent")
    parser.add_argument("--timezone", default="UTC")
    parser.add_argument("--mcp-python", default=sys.executable, help="Python executable with mcp installed")
    parser.add_argument("--case", choices=CASES, action="append", help="run selected scenarios only")
    parser.add_argument("--baseline", type=Path, help="compare performance with a known-good evaluation JSON")
    options = parser.parse_args()
    reference = json.loads(options.baseline.read_text()) if options.baseline else None
    configuration = {"model": options.model, "context": options.context,
                     "reasoning_effort": options.reasoning_effort, "profile": options.profile,
                     "temperature": options.temperature, "timeout": options.timeout,
                     "output_tokens": options.output_tokens, "timezone": options.timezone}
    if reference is not None and any(reference.get(key) != value for key, value in configuration.items()):
        parser.error("baseline configuration differs from this evaluation")
    endpoint = urlsplit(options.base_url)
    if endpoint.hostname not in {"127.0.0.1", "localhost", "::1"} or endpoint.scheme not in {"http", "https"}:
        parser.error("use a loopback LM Studio endpoint")
    if options.temperature is not None and not 0 <= options.temperature <= 2:
        parser.error("temperature must be between 0 and 2")
    if min(options.context, options.output_tokens, options.timeout, options.repeats) < 1 or options.context <= options.output_tokens:
        parser.error("use positive limits and leave room for prompt tokens")
    for program in ("task", "opencode"):
        if not shutil.which(program):
            parser.error(f"install {program} and put it on PATH")
    options.mcp_python = shutil.which(options.mcp_python) or str(Path(options.mcp_python).absolute())
    options.mcp_script = mcp_script_path(SKILL)
    if not options.mcp_script.is_file():
        parser.error("install the TaskScout MCP component with --mcp-only or --all")
    if subprocess.run([options.mcp_python, "-c", "import mcp"], capture_output=True).returncode:
        parser.error("install mcp in the environment selected by --mcp-python")
    zone = ZoneInfo(options.timezone)
    results = []
    with tempfile.TemporaryDirectory(prefix="taskscout-evaluation-") as directory:
        for repeat in range(1, options.repeats + 1):
            for case in dict.fromkeys(options.case or (["dated_followup"] if options.profile == "build" else [case for case in CASES if case != "dated_followup"])):
                row = run_case(Path(directory) / f"{repeat}-{case}", case, options, zone)
                results.append(dict(row, repeat=repeat))
                print(f"{repeat} {case} {row['seconds']:.2f}s {row['result']}", file=sys.stderr, flush=True)
    counts = Counter(row["result"] for row in results)
    ordinary = [row["seconds"] for row in results if row["case"] != "sync_failure"]
    functional_pass = all(row["result"] == "pass" for row in results)
    problems = compare_performance(results, reference["requests"]) if reference is not None else []
    performance = "baseline required" if reference is None else "fail" if problems else "pass"
    print(json.dumps({**configuration, "counts": counts,
                      "median_ordinary_seconds": median(ordinary) if ordinary else None,
                      "functional_result": "pass" if functional_pass else "fail",
                      "performance_result": performance, "performance_regressions": problems,
                      "requests": results}, indent=2))
    # A baseline-only run records measurements; a comparison must pass both checks.
    return int(not functional_pass or bool(problems))


if __name__ == "__main__":
    sys.exit(main())
