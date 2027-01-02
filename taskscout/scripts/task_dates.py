"""Resolve date-only Taskwarrior fields and format verified local times."""

import calendar
from datetime import date, datetime, time, timedelta, timezone
import os
import re
from zoneinfo import ZoneInfo

TASK_TIMESTAMP = "%Y%m%dT%H%M%SZ"
DAY_HELP = "today, tomorrow, a weekday name, eoy, or YYYY-MM-DD"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DATE_FORMATS = ("iso", "european", "american")
TIME_FORMATS = ("24h", "12h")


def configured_date_format():
    """Return the saved output date format, defaulting to 'iso'."""
    from lookup_aliases import glossary_path, read_glossary
    value = read_glossary(glossary_path()).get("date_format", os.environ.get("TASKSCOUT_DATE_FORMAT", "iso"))
    return value if value in DATE_FORMATS else "iso"


def configured_time_format():
    """Return the saved output time format, defaulting to '24h'."""
    from lookup_aliases import glossary_path, read_glossary
    value = read_glossary(glossary_path()).get("time_format", os.environ.get("TASKSCOUT_TIME_FORMAT", "24h"))
    return value if value in TIME_FORMATS else "24h"


def format_date(value, date_format=None):
    """Format a date object in the configured output format."""
    if date_format is None:
        date_format = configured_date_format()
    if date_format == "european":
        return f"{value.day}.{MONTHS[value.month - 1]}.{value:%Y}"
    if date_format == "american":
        return f"{MONTHS[value.month - 1]}.{value.day}.{value:%Y}"
    return value.isoformat()


def format_time(value, time_format=None):
    """Format a time or datetime object in the configured output format."""
    if time_format is None:
        time_format = configured_time_format()
    if time_format == "12h":
        hour = value.hour % 12 or 12
        suffix = "am" if value.hour < 12 else "pm"
        if value.second:
            return f"{hour}:{value.minute:02d}:{value.second:02d}{suffix}"
        return f"{hour}:{value.minute:02d}{suffix}"
    if value.second:
        return f"{value.hour:02d}:{value.minute:02d}:{value.second:02d}"
    return f"{value.hour:02d}:{value.minute:02d}"


def configured_timezone(*env_vars):
    """Return the ZoneInfo for the first set environment variable, or None."""
    for name in env_vars or ("TASKSCOUT_TIMEZONE",):
        if value := os.environ.get(name):
            return ZoneInfo(value)
    return None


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


def resolve_completion_date(day_text, timezone_name, time_text=""):
    """Resolve an optional completion date/time; past dates without time stamp 23:59:59 local."""
    cleaned_day = (day_text or "").strip()
    cleaned_time = (time_text or "").strip()
    if not cleaned_day and not cleaned_time:
        return None, None, None
    if not timezone_name:
        raise ValueError("--timezone is required with --date or --time")
    zone = ZoneInfo(timezone_name)
    now = datetime.now(zone)
    today = now.date()
    if not cleaned_day:
        target = today
    else:
        lowered = cleaned_day.casefold()
        if lowered == "today":
            target = today
        elif lowered == "yesterday":
            target = today - timedelta(days=1)
        elif lowered == "tomorrow":
            target = today + timedelta(days=1)
        else:
            try:
                target = date.fromisoformat(cleaned_day)
            except ValueError as error:
                raise ValueError("Completion date must be today, yesterday, or YYYY-MM-DD.") from error
    if target > today:
        raise ValueError("Completion date cannot be in the future.")
    if cleaned_time:
        try:
            clock = time.fromisoformat(cleaned_time)
        except ValueError as error:
            raise ValueError("Completion time must be in 24-hour HH:MM format.") from error
        if clock.tzinfo or clock.microsecond:
            raise ValueError("Completion time must be local with whole seconds.")
        local = local_datetime(target.isoformat(), clock, zone, now)
        if local > now:
            raise ValueError("Completion time cannot be in the future.")
        return zone, target, task_timestamp(local)
    if target == today:
        return zone, None, None
    end_ts = task_timestamp(local_datetime(target.isoformat(), time(23, 59, 59), zone, now))
    return zone, target, end_ts


def parse_iso_date(value, field_name):
    """Parse an optional YYYY-MM-DD string (or existing date) into a date or None."""
    if value is None or (isinstance(value, date) and not isinstance(value, datetime)):
        return value
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        try:
            return date.fromisoformat(cleaned)
        except ValueError as error:
            raise ValueError(f"Provide {field_name} as YYYY-MM-DD.") from error
    raise ValueError(f"Provide {field_name} as YYYY-MM-DD.")


def validate_date_range(start_date, end_date):
    """Parse optional YYYY-MM-DD bounds and ensure start_date <= end_date."""
    start_bound = parse_iso_date(start_date, "start_date")
    end_bound = parse_iso_date(end_date, "end_date")
    if start_bound is not None and end_bound is not None and start_bound > end_bound:
        raise ValueError("start_date must be on or before end_date.")
    return start_bound, end_bound


def resolve_snooze_until(days=None, until_date=None, today=None):
    """Resolve and validate a closeout snooze target date."""
    if days is not None and until_date is not None:
        raise ValueError("Choose either a number of days or a date.")
    if days is not None and (isinstance(days, bool) or not isinstance(days, int)):
        raise ValueError("Snooze for at least one day.")
    if today is None:
        today = datetime.now(configured_timezone()).date()
    if until_date is not None:
        resume = parse_iso_date(until_date, "until_date")
        if resume is None:
            raise ValueError("Provide until_date as YYYY-MM-DD.")
    else:
        resume = today + timedelta(days=7 if days is None else days)
    if resume <= today:
        raise ValueError("Choose a future snooze date.")
    return resume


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


def confirmation(action, title, timing, *, date_only=(), labels=(), today=None, date_format=None, time_format=None):
    if date_format is None:
        date_format = configured_date_format()
    if time_format is None:
        time_format = configured_time_format()
    fields = list(labels)
    for name in ("wait", "scheduled", "due"):
        field = f"{name}_local"
        if value := timing.get(field):
            local = datetime.fromisoformat(value)
            current = today or datetime.now(local.tzinfo).date()
            formatted_day = format_date(local.date(), date_format)
            # Include the weekday only when Taskwarrior resolves that name to the same date (1-7 days ahead).
            day = f"{WEEKDAYS[local.weekday()]}, {formatted_day}" if 1 <= (local.date() - current).days <= 7 else formatted_day
            clock = format_time(local, time_format)
            clock_phrase = "" if field in date_only or local.time() == time.min else f" at {clock}"
            fields.append(f"{name}: {day}{clock_phrase}")
    metadata = " — " + "; ".join(fields) if fields else ""
    return f"{action} {task_title_in_prose(title)}{metadata}."


def display_local_datetime(local, date_format=None, time_format=None):
    if date_format is None:
        date_format = configured_date_format()
    if time_format is None:
        time_format = configured_time_format()
    formatted_day = format_date(local.date(), date_format)
    if local.time() == time.min:
        return formatted_day
    clock = format_time(local, time_format)
    return f"{formatted_day} at {clock}"


def display_timestamp(value, zone, date_format=None, time_format=None):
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
        return format_time(clock, time_format)
    else:
        return value
    return display_local_datetime(local, date_format=date_format, time_format=time_format)


def display_task_dates(data, zone, date_format=None, time_format=None):
    """Convert raw task dates at the model boundary; preserve native recurrence rules."""
    if date_format is None:
        date_format = configured_date_format()
    if time_format is None:
        time_format = configured_time_format()
    if isinstance(data, list):
        return [display_task_dates(item, zone, date_format=date_format, time_format=time_format) for item in data]
    if isinstance(data, dict):
        return {key: display_timestamp(value, zone, date_format=date_format, time_format=time_format) if key in {
            "due", "wait", "scheduled", "start", "end", "entry", "modified", "until",
            "first_observed", "earliest_entry",
        } else display_task_dates(value, zone, date_format=date_format, time_format=time_format) for key, value in data.items()}
    return data


def display_iteration_rule(rule, zone=None, date_format=None, time_format=None):
    if date_format is None:
        date_format = configured_date_format()
    if time_format is None:
        time_format = configured_time_format()
    def format_until(match):
        value = match[1].upper()
        if len(value) == 8:
            return "UNTIL=" + format_date(datetime.strptime(value, "%Y%m%d").date(), date_format)
        if value.endswith("Z"):
            return "UNTIL=" + display_timestamp(value, zone, date_format=date_format, time_format=time_format)
        return "UNTIL=" + display_local_datetime(datetime.strptime(value, "%Y%m%dT%H%M%S"), date_format=date_format, time_format=time_format)
    return re.sub(r"UNTIL=([0-9]{8}(?:T[0-9]{6}Z?)?)(?=;|$)", format_until, rule, flags=re.IGNORECASE)


# Simple ISO 8601 durations and the frequency/interval rules needed for bounded
# series. Taskwarrior 3.6's recurrence interval uses a positive 16-bit integer.
ISO_DURATION = re.compile(
    r"P(?=[0-9T])(?:([0-9]+Y)?([0-9]+M)?|([0-9]+W)|"
    r"([0-9]+D)?(?:T(?=[0-9])([0-9]+H)?([0-9]+M)?([0-9]+S)?)?)"
)
RULE_PART = re.compile(
    r"FREQ=(?:SECONDLY|MINUTELY|HOURLY|DAILY|WEEKLY|MONTHLY|YEARLY)|"
    r"(?:INTERVAL|COUNT)=[0-9]+|UNTIL=[0-9]{8}(?:T[0-9]{6}Z?)?",
    re.IGNORECASE,
)


def validate_iteration_rule(interval, zone=None):
    """Validate a Taskwarrior iteration rule and return any parsed UNTIL cutoff."""
    if not interval or not interval.strip():
        raise ValueError("Provide a nonempty iteration rule.")
    if match := ISO_DURATION.fullmatch(interval):
        years, months, weeks, days, hours, minutes, seconds = (
            int(part[:-1]) if part else 0 for part in match.groups()
        )
        # Taskwarrior uses the smallest nonzero unit for a compound duration.
        if months:
            magnitude = years * 12 + months
        elif seconds:
            magnitude = days * 86400 + hours * 3600 + minutes * 60 + seconds
        elif minutes:
            magnitude = days * 1440 + hours * 60 + minutes
        elif hours:
            magnitude = days * 24 + hours
        else:
            magnitude = years or weeks or days
        if 1 <= magnitude <= 65535:
            return None
        raise ValueError("The ISO 8601 iteration interval must be positive and within Taskwarrior's supported range.")

    parts = interval.upper().split(";")
    if not all(RULE_PART.fullmatch(part) for part in parts):
        raise ValueError("Use an ISO 8601 duration or a simple FREQ rule with optional INTERVAL and UNTIL or COUNT.")
    fields = dict(part.split("=", 1) for part in parts)
    if len(fields) != len(parts) or "FREQ" not in fields or {"UNTIL", "COUNT"} <= fields.keys():
        raise ValueError("A recurrence rule requires a single FREQ and may specify either UNTIL or COUNT.")
    if not 1 <= int(fields.get("INTERVAL", "1")) <= 65535:
        raise ValueError("The recurrence INTERVAL must be a positive integer no greater than 65535.")
    if "COUNT" in fields and not 1 <= int(fields["COUNT"]) <= 4294967295:
        raise ValueError("The recurrence COUNT must be a positive 32-bit unsigned integer.")
    if until := fields.get("UNTIL"):
        if until.endswith("Z"):
            return parse_task_timestamp(until)
        naive = datetime.strptime(until, "%Y%m%dT%H%M%S" if "T" in until else "%Y%m%d")
        return naive.replace(tzinfo=zone) if zone else naive.astimezone()
    return None


SHORT_DURATION = re.compile(r"^([1-9]\d*)([smhdwy])$", re.IGNORECASE)


def _add_months(moment, months):
    total = (moment.month - 1) + months
    year = moment.year + total // 12
    month = total % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return moment.replace(year=year, month=month, day=min(moment.day, last_day))


def _parse_iteration_step(rule):
    """Return (months, delta) for a single recurrence step, or None if unsupported."""
    text = (rule or "").strip()
    if not text:
        return None
    if match := ISO_DURATION.fullmatch(text):
        years, months, weeks, days, hours, minutes, seconds = (
            int(part[:-1]) if part else 0 for part in match.groups()
        )
        total_months = years * 12 + months
        delta = timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)
        if total_months or delta:
            return total_months, delta
        return None
    if match := SHORT_DURATION.fullmatch(text):
        amount = int(match.group(1))
        unit = match.group(2).lower()
        if unit == "y":
            return amount * 12, timedelta()
        if unit == "m":
            return amount, timedelta()
        unit_deltas = {
            "s": timedelta(seconds=amount),
            "h": timedelta(hours=amount),
            "d": timedelta(days=amount),
            "w": timedelta(weeks=amount),
        }
        return 0, unit_deltas[unit]
    parts = text.upper().split(";")
    if not all(RULE_PART.fullmatch(part) for part in parts):
        return None
    fields = dict(part.split("=", 1) for part in parts)
    freq = fields.get("FREQ")
    interval = int(fields.get("INTERVAL", "1"))
    if freq == "YEARLY":
        return 12 * interval, timedelta()
    if freq == "MONTHLY":
        return interval, timedelta()
    delta_map = {
        "WEEKLY": timedelta(weeks=interval),
        "DAILY": timedelta(days=interval),
        "HOURLY": timedelta(hours=interval),
        "MINUTELY": timedelta(minutes=interval),
        "SECONDLY": timedelta(seconds=interval),
    }
    if freq in delta_map:
        return 0, delta_map[freq]
    return None


def step_recurrence_due(due_utc, rule, steps):
    """Advance due_utc by steps occurrences without cumulative day drift."""
    parsed = _parse_iteration_step(rule)
    if parsed is None:
        return None
    months, delta = parsed
    result = due_utc
    if months:
        result = _add_months(result, months * steps)
    if delta:
        result = result + delta * steps
    return result


def resolve_fixed_plus_slot(due_utc, wait_utc, completed_utc, rule, max_steps=10000):
    """Return (skipped_count, completed_due, completed_wait, next_due, next_wait) for fixed+.

    Picks the latest slot k >= 0 whose opening time (wait_k if wait is set, else due_k)
    is <= completed_utc. When wait is absent this matches Taskwarrior's native fixed+ rule.
    """
    if _parse_iteration_step(rule) is None:
        return None
    wait_offset = (due_utc - wait_utc) if wait_utc is not None else None

    def slot(k):
        d = step_recurrence_due(due_utc, rule, k)
        w = (d - wait_offset) if wait_offset is not None else None
        return d, w

    d0, w0 = due_utc, wait_utc
    if completed_utc <= d0:
        d1, w1 = slot(1)
        return 0, d0, w0, d1, w1

    k = 0
    while k < max_steps:
        dk, wk = slot(k)
        dk1, wk1 = slot(k + 1)
        next_open = wk1 if wait_offset is not None else dk1
        if completed_utc < next_open:
            return k, dk, wk, dk1, wk1
        k += 1
    return None


RECURRENCE_TYPE_NOTES = {
    "chained": "from completion time",
    "fixed": "on the original schedule",
    "fixed+": "on the original schedule, skipping slots whose due time is already in the past",
}
