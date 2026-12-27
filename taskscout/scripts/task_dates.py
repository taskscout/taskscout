"""Resolve date-only Taskwarrior fields and format verified local times."""

from datetime import date, datetime, time, timedelta, timezone
import re
from zoneinfo import ZoneInfo

TASK_TIMESTAMP = "%Y%m%dT%H%M%SZ"
DAY_HELP = "today, tomorrow, a weekday name, eoy, or YYYY-MM-DD"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def local_datetime(day, clock, zone, now=None):
    today = (now or datetime.now(zone)).date()
    relative = {
        "today": today,
        "tomorrow": today + timedelta(days=1),
        "eoy": date(today.year, 12, 31),
    }
    day = day.casefold()
    for index, weekday in enumerate(WEEKDAYS):
        if day == weekday.casefold():
            target = today + timedelta(days=(index - today.weekday()) % 7)
            relative[day] = target
            break
    try:
        target = relative[day] if day in relative else date.fromisoformat(day)
    except ValueError as error:
        raise ValueError(f"date must be {DAY_HELP}") from error
    if clock.tzinfo or clock.microsecond:
        raise ValueError("time must be local with whole seconds")
    local = datetime.combine(target, clock, zone)
    if local.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None):
        raise ValueError("time falls in a daylight-saving gap")
    return local


def parse_task_timestamp(value, zone=timezone.utc):
    """Parse a Taskwarrior UTC timestamp into UTC or the target time zone."""
    parsed = datetime.strptime(value, TASK_TIMESTAMP).replace(tzinfo=timezone.utc)
    return parsed if zone is timezone.utc else parsed.astimezone(zone)


def task_timestamp(local):
    return local.astimezone(timezone.utc).strftime(TASK_TIMESTAMP)


def resolve_completion_date(day_text, timezone_name):
    """Resolve an optional completion date; past dates stamp 23:59:59 local time."""
    cleaned = (day_text or "").strip()
    if not cleaned:
        return None, None, None
    if not timezone_name:
        raise ValueError("--timezone is required with --date")
    zone = ZoneInfo(timezone_name)
    now = datetime.now(zone)
    today = now.date()
    lowered = cleaned.casefold()
    if lowered == "today":
        target = today
    elif lowered == "yesterday":
        target = today - timedelta(days=1)
    elif lowered == "tomorrow":
        target = today + timedelta(days=1)
    else:
        try:
            target = date.fromisoformat(cleaned)
        except ValueError as error:
            raise ValueError("Completion date must be today, yesterday, or YYYY-MM-DD.") from error
    if target > today:
        raise ValueError("Completion date cannot be in the future.")
    if target == today:
        return zone, None, None
    end_ts = task_timestamp(local_datetime(target.isoformat(), time(23, 59, 59), zone, now))
    return zone, target, end_ts


def week_start(day):
    """Return the Sunday starting the calendar week containing day."""
    return day - timedelta(days=(day.weekday() + 1) % 7)


def resolve_history_window(start_bound, end_bound, group, today):
    """Resolve and validate an inclusive history window and chart period count."""
    end = end_bound or today
    weekly = group == "weekly"
    default_start = (week_start(end) - timedelta(days=49)) if weekly else end - timedelta(days=13)
    start = start_bound or default_start
    if not start <= end <= today:
        raise ValueError("expected start <= end <= today")
    slots = ((week_start(end) - week_start(start)).days // 7 if weekly else (end - start).days) + 1
    if slots > 366:
        raise ValueError("choose at most 366 chart periods, or group daily results by week")
    return start, end


def verified_timing(row, zone):
    """Return the stored timestamps in the requested zone for a final reply."""
    if zone is None:
        return {}
    return {
        f"{field}_local": parse_task_timestamp(row[field], zone).isoformat()
        for field in ("wait", "scheduled", "due") if row.get(field)
    }


def escape_markdown(text):
    return re.sub(r"([\\*_`\[\]<>~&])", r"\\\1", text)


def task_title_in_prose(title):
    return f"*{escape_markdown(title)}*"


def confirmation(action, title, timing, *, date_only=(), labels=(), today=None):
    fields = list(labels)
    for name in ("wait", "scheduled", "due"):
        field = f"{name}_local"
        if value := timing.get(field):
            local = datetime.fromisoformat(value)
            current = today or datetime.now(local.tzinfo).date()
            iso_day = local.date().isoformat()
            # Include the weekday only when Taskwarrior resolves that name to the same date (1-7 days ahead).
            day = f"{WEEKDAYS[local.weekday()]}, {iso_day}" if 1 <= (local.date() - current).days <= 7 else iso_day
            clock = f"{local:%H:%M}" if local.second == 0 else f"{local:%H:%M:%S}"
            clock_phrase = "" if field in date_only or local.time() == time.min else f" at {clock}"
            fields.append(f"{name}: {day}{clock_phrase}")
    metadata = " — " + "; ".join(fields) if fields else ""
    return f"{action} {task_title_in_prose(title)}{metadata}."


def display_local_datetime(local):
    if local.time() == time.min:
        return local.date().isoformat()
    return local.replace(tzinfo=None).isoformat(timespec="seconds" if local.second else "minutes")


def display_timestamp(value, zone):
    """Format a stored date or timestamp for display in the user's local zone."""
    if not isinstance(value, str):
        return value
    if re.fullmatch(r"[0-9]{8}T[0-9]{6}Z", value):
        local = parse_task_timestamp(value, zone)
    elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T.*", value):
        local = datetime.fromisoformat(value)
        if local.tzinfo is not None:
            local = local.astimezone(zone)
    elif re.fullmatch(r"[0-9]{2}:[0-9]{2}(?::[0-9]{2})?", value):
        clock = time.fromisoformat(value)
        return clock.isoformat(timespec="seconds" if clock.second else "minutes")
    else:
        return value
    return display_local_datetime(local)


def display_task_dates(data, zone):
    """Convert raw task dates at the model boundary; preserve native recurrence rules."""
    if isinstance(data, list):
        return [display_task_dates(item, zone) for item in data]
    if isinstance(data, dict):
        return {key: display_timestamp(value, zone) if key in {
            "due", "wait", "scheduled", "start", "end", "entry", "modified", "until",
            "first_observed", "earliest_entry",
        } else display_task_dates(value, zone) for key, value in data.items()}
    return data


def display_iteration_rule(rule, zone=None):
    def format_until(match):
        value = match[1].upper()
        if len(value) == 8:
            return "UNTIL=" + datetime.strptime(value, "%Y%m%d").date().isoformat()
        if value.endswith("Z"):
            return "UNTIL=" + display_timestamp(value, zone)
        return "UNTIL=" + display_local_datetime(datetime.strptime(value, "%Y%m%dT%H%M%S"))
    return re.sub(r"UNTIL=([0-9]{8}(?:T[0-9]{6}Z?)?)(?=;|$)", format_until, rule, flags=re.IGNORECASE)
