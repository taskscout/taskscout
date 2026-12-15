"""Resolve date-only Taskwarrior fields and format verified local times."""

from datetime import date, datetime, time, timedelta, timezone
import re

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
        raise ValueError(f"day must be {DAY_HELP}") from error
    if clock.tzinfo or clock.microsecond:
        raise ValueError("time must be local with whole seconds")
    local = datetime.combine(target, clock, zone)
    if local.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None):
        raise ValueError("time falls in a daylight-saving gap")
    return local


def task_timestamp(local):
    return local.astimezone(timezone.utc).strftime(TASK_TIMESTAMP)


def verified_timing(row, zone):
    """Return the stored timestamps in the requested zone for a final reply."""
    if zone is None:
        return {}
    return {
        f"{field}_local": (
            datetime.strptime(row[field], TASK_TIMESTAMP)
            .replace(tzinfo=timezone.utc)
            .astimezone(zone)
            .isoformat()
        )
        for field in ("due", "wait") if row.get(field)
    }


def task_title_in_prose(title):
    escaped = re.sub(r"([\\*_`\[\]<>~&])", r"\\\1", title)
    return f"*{escaped}*"


def confirmation(action, title, timing, zone=None, *, now=None, date_only=(), labels=()):
    today = (now or datetime.now(zone)).astimezone(zone).date() if zone else None
    result = f"{action} {task_title_in_prose(title)}"
    if labels:
        result += " — " + "; ".join(labels)
    if not labels or timing.get("due_local") or timing.get("wait_local"):
        result += "."
    for field, label in (("due_local", "Deadline"), ("wait_local", "Reminder")):
        if value := timing.get(field):
            local = datetime.fromisoformat(value)
            day = local.date().isoformat()
            if today is not None:
                days_ahead = (local.date() - today).days
                weekday = WEEKDAYS[local.weekday()]
                if days_ahead == 0:
                    day = f"today ({weekday})"
                elif days_ahead == 1:
                    day = f"tomorrow ({weekday})"
                elif 2 <= days_ahead <= 6:
                    day = f"{weekday} ({day})"
            clock = f"{local:%H:%M}" if local.second == 0 else f"{local:%H:%M:%S}"
            clock_phrase = "" if field in date_only else f" at {clock}"
            result += f" {label} {day}{clock_phrase}."
    return result
