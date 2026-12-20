"""Render verified standalone TaskScout confirmations through an OpenAI-compatible client.

The shortcut is deliberately conservative. If a request contains another action,
custom output, an unresolved project question or an unfamiliar tool result, the
normal model continuation remains responsible for finishing the turn.
"""

from datetime import date, datetime, timedelta
import json
import re
import time
from uuid import uuid4


CHAT_COMPLETIONS = "/v1/chat/completions"
WRITES = {"taskscout_add", "taskscout_add_with_details", "taskscout_update_timing",
          "taskscout_rename", "taskscout_complete"}
READS = {"taskscout_labels", "taskscout_find_open", "taskscout_find_closed"}
REPORTS = {
    "taskscout_agenda": r"(?:what(?:'s| is) (?:on )?my agenda(?: today)?|(?:show|give) me (?:my |today's )?agenda|what(?:'s| is) (?:happening|going on) today)",
    "taskscout_deadlines": r"(?:what(?: tasks)? (?:are|is) due (?:today|soon)|what's due (?:today|soon))",
    "taskscout_overdue": r"(?:what(?: tasks)? (?:are|is) (?:due today (?:and|or) overdue|overdue)|what's overdue)",
    "taskscout_next": r"(?:what should i do next|what are my next (?:\w+ )?tasks|show (?:me )?my next (?:\w+ )?tasks)",
    "taskscout_in_progress": r"(?:what should i finish|what(?:'s| is) in progress)",
    "taskscout_review": r"(?:(?:give|show) me (?:my |a )?weekly review|weekly review)",
}
ACTION = re.compile(r"(?:please\s+)?(?:remind me to|i need to|i have to|add (?:a )?task to|create (?:a )?task to)\s+(.+)", re.I)
TIMING = re.compile(r"(?:no later than|by|due(?: on)?|on|at|remind me on)\s+[\s\d,.:/-]*(?:(?:today|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday|eoy|january|february|march|april|may|june|july|august|september|october|november|december|at|this|next|end|of|day|am|pm)\b[\s\d,.:/-]*)*(?:,?\s+that is)?", re.I)
COMPOUND = re.compile(r"\b(?:and|then|also|plus|as well|afterwards)\b|[;!?\n]", re.I)
DAYS = re.compile(r"\b(?:today|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday|eoy|january|february|march|april|may|june|july|august|september|october|november|december)\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", re.I)


def text_content(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list) and len(value) == 1:
        part = value[0]
        if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
            return part["text"]
    return None


def result_payload(message):
    content = text_content(message.get("content"))
    if content is None:
        return None
    try:
        result = json.loads(content)
    except (TypeError, ValueError):
        return None
    return result if isinstance(result, dict) else None


def title_words(value):
    return tuple(word for word in re.findall(r"[^\W_]+", value.casefold()) if word not in {"a", "an", "the"})


def clean_prompt(value):
    return value.strip().replace("’", "'").strip(".?! ")


def standalone_action(prompt, title):
    match = ACTION.fullmatch(clean_prompt(prompt))
    if not match or COMPOUND.search(match[1]) or ". " in match[1]:
        return False
    action = match[1]
    if title_words(action) == title_words(title):
        return True
    # A trailing date or clock expression may have been moved into a timing field.
    for split in re.finditer(r"\s+(?:no later than|by|on|at)\s+", action, re.I):
        tail = action[split.start():]
        if title_words(action[:split.start()]) == title_words(title) and DAYS.search(tail):
            # Restrict suffixes to recognizable date/time vocabulary; never swallow a second request.
            if re.fullmatch(r"[\s\d,.:/-]*(?:(?:no|later|than|by|on|at|end|of|day|this|next|today|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday|eoy|january|february|march|april|may|june|july|august|september|october|november|december|am|pm)\b[\s\d,.:/-]*)+", tail, re.I):
                return True
    return False

def timing_agrees(prompt, arguments, task):
    """Only short-circuit a date request when its verified local date matches it."""
    deadline = re.search(r"\b(?:no later than|by|due)\b", prompt, re.I)
    fields = ["deadline"] if deadline else ["deadline", "reminder", "scheduled"]
    local_fields = {"deadline": "due_local", "reminder": "wait_local", "scheduled": "scheduled_local"}
    for field in fields:
        day = arguments.get(field + "_date")
        value = task.get(local_fields[field])
        if not isinstance(day, str) or not isinstance(value, str):
            continue
        day = day.casefold()
        if not re.search(r"(?<!\w)" + re.escape(day) + r"(?!\w)", prompt, re.I):
            continue
        try:
            local = datetime.fromisoformat(value)
            if day in ("today", "tomorrow"):
                expected = datetime.now(local.tzinfo).date() + timedelta(days=day == "tomorrow")
            elif day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"):
                today = datetime.now(local.tzinfo).date()
                weekday = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday").index(day)
                expected = today + timedelta(days=(weekday - today.weekday()) % 7)
            else:
                expected = date.fromisoformat(day)
            if local.date() != expected:
                continue
            clock = arguments.get(field + "_time")
            explicit = re.search(r"\b(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*(am|pm)\b", prompt, re.I)
            if explicit:
                hour = int(explicit[1]) % 12 + (12 if explicit[3].casefold() == "pm" else 0)
                if (local.hour, local.minute) != (hour, int(explicit[2] or 0)):
                    continue
            elif clock:
                explicit = re.search(r"\b(?:at\s+)?([01]?\d|2[0-3]):([0-5]\d)\b", prompt)
                if not explicit or (local.hour, local.minute) != (int(explicit[1]), int(explicit[2])):
                    continue
            if clock and local.strftime("%H:%M") != clock[:5]:
                continue
            return True
        except (TypeError, ValueError):
            continue
    return False


def report_scope_matches(name, prompt, arguments):
    if arguments.get("include_details") or not re.fullmatch(REPORTS[name], prompt, re.I):
        return False
    if name == "taskscout_agenda":
        return arguments.get("full_section") in (None, True, False)
    if name == "taskscout_deadlines":
        return arguments.get("days_ahead", 0) == (7 if "soon" in prompt.casefold() else 0)
    if name == "taskscout_overdue":
        return bool(arguments.get("include_due_today")) == ("due today" in prompt.casefold())
    if name == "taskscout_next":
        limit = re.search(r"next (\w+) tasks", prompt, re.I)
        numbers = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
        requested = numbers.get(limit[1].casefold()) if limit else 5
        if limit and limit[1].isdigit():
            requested = int(limit[1])
        return requested == arguments.get("limit", 5) and not arguments.get("wip_limit")
    return all(not value for key, value in arguments.items() if key != "include_details")


def turn_tools(messages):
    """Return (tool name, arguments, payload) for a tool-only continuation."""
    calls, results = {}, []
    for message in messages:
        if not isinstance(message, dict):
            return None
        role = message.get("role")
        if role == "assistant":
            content = message.get("content")
            if content and text_content(content) != "":
                return None  # User-visible text has already been emitted.
            for call in message.get("tool_calls", ()) or ():
                try:
                    function = call["function"]
                    arguments = json.loads(function.get("arguments", "{}"))
                    if not isinstance(arguments, dict) or call["id"] in calls:
                        return None
                    calls[call["id"]] = function["name"], arguments
                except (KeyError, TypeError, ValueError):
                    return None
        elif role == "tool":
            call = calls.pop(message.get("tool_call_id"), None)
            result = result_payload(message)
            if call is None or result is None:
                return None
            results.append((*call, result))
        else:
            return None
    return results if not calls else None


def harmless_preflight(name, result):
    if name in READS:
        return result.get("status") in {"ok", "needs_labels"}
    return (name in WRITES and (result.get("status") == "needs_labels"
            or (result.get("status") == "error" and "Multiple projects selected. Choose one project label." in result.get("message", ""))))


def previous_task_matches(messages, index, title, name, payload):
    previous = next((i for i in range(index - 1, -1, -1) if messages[i].get("role") == "user"), None)
    if previous is None:
        return False
    previous_text = text_content(messages[previous].get("content"))
    if not previous_text or not standalone_action(previous_text.splitlines()[-1], title):
        return False
    # A prior successful add means the follow-up should update that UUID, not create another task.
    prior_calls = {}
    prior_success = []
    for message in messages[previous + 1:index]:
        if message.get("role") == "assistant":
            for call in message.get("tool_calls", ()) or ():
                prior_calls[call.get("id")] = call.get("function", {}).get("name")
        elif message.get("role") == "tool" and prior_calls.get(message.get("tool_call_id")) in WRITES:
            result = result_payload(message) or {}
            if result.get("status") == "ok" and isinstance(result.get("task"), dict):
                prior_success.append(result["task"].get("uuid"))
    if name == "taskscout_update_timing":
        return prior_success == [payload["task"]["uuid"]]
    return not prior_success  # The first add did not write a task.


def standalone_confirmation(request):
    """Return verified Markdown, or None when another model call may be needed."""
    if request.get("n", 1) != 1 or request.get("tool_choice", "auto") not in ("auto", "none", None):
        return None
    messages = request.get("messages")
    if not isinstance(messages, list) or not messages or not all(isinstance(m, dict) for m in messages):
        return None
    if messages[-1].get("role") != "tool":
        return None
    index = next((i for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "user"), None)
    if index is None:
        return None
    user = text_content(messages[index].get("content"))
    results = turn_tools(messages[index + 1:])
    if not user or not results or not all(harmless_preflight(name, result) for name, _, result in results[:-1]):
        return None
    name, arguments, payload = results[-1]
    reply = payload.get("reply_to_user")
    if not isinstance(reply, str) or not reply.strip() or payload.get("project_definition_prompt"):
        return None
    if name in REPORTS:
        if payload.get("status") not in {"ok", "error"}:
            return None
        if name == "taskscout_agenda" and payload.get("status") == "ok":
            return None  # The model must provide the agenda assistance offer.
        return reply if report_scope_matches(name, clean_prompt(user), arguments) else None
    if name not in WRITES or payload.get("status") != "ok":
        return None
    task = payload.get("task")
    if not isinstance(task, dict) or not task.get("uuid") or not isinstance(task.get("description"), str):
        return None
    title = task["description"]
    prompt = clean_prompt(user)
    if name in {"taskscout_add", "taskscout_add_with_details"} and standalone_action(user, title):
        action = ACTION.fullmatch(prompt)[1]
        if title_words(action) == title_words(title):
            return reply if not any(arguments.get(field + "_date") for field in ("deadline", "reminder", "scheduled")) else None
        return reply if timing_agrees(prompt, arguments, task) else None
    if name in {"taskscout_add_with_details", "taskscout_update_timing"} and TIMING.fullmatch(prompt) and DAYS.search(prompt) and not COMPOUND.search(prompt):
        if timing_agrees(prompt, arguments, task) and previous_task_matches(messages, index, title, name, payload):
            return reply
    if name == "taskscout_rename":
        match = re.fullmatch(r"rename [“\"](.+?)[”\"] to [“\"](.+?)[”\"]", prompt, re.I)
        if match and match[2] == title:
            if any(result.get("uuid") == task["uuid"] and result.get("description") == match[1]
                   for tool, _, found in results[:-1] if tool == "taskscout_find_open"
                   for result in found.get("tasks", ())):
                return reply
    return None


def direct_confirmation(path, body):
    if path.split("?", 1)[0] != CHAT_COMPLETIONS or not body:
        return None
    try:
        request = json.loads(body)
        if not isinstance(request, dict):
            return None
        reply = standalone_confirmation(request)
        if reply is None:
            return None
        return request, reply
    except (TypeError, ValueError, KeyError, AttributeError):
        return None


def direct_response(request, reply):
    """Create an OpenAI chat-completion response without invoking the model."""
    base = {"id": "chatcmpl-taskscout-" + uuid4().hex, "created": int(time.time()),
            "model": request.get("model", "taskscout")}
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    if request.get("stream"):
        def chunk(delta, reason):
            return {**base, "object": "chat.completion.chunk", "choices": [
                {"index": 0, "delta": delta, "finish_reason": reason}]}
        chunks = [chunk({"role": "assistant", "content": reply}, None), chunk({}, "stop")]
        if (request.get("stream_options") or {}).get("include_usage"):
            chunks.append({**base, "object": "chat.completion.chunk", "choices": [], "usage": usage})
        body = "".join("data: " + json.dumps(part, ensure_ascii=False) + "\n\n" for part in chunks)
        return "text/event-stream", (body + "data: [DONE]\n\n").encode()
    body = {**base, "object": "chat.completion", "choices": [
        {"index": 0, "message": {"role": "assistant", "content": reply}, "finish_reason": "stop"}], "usage": usage}
    return "application/json", json.dumps(body, ensure_ascii=False).encode()
