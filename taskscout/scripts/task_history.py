#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["matplotlib>=3.8,<4", "tzdata"]
# ///
"""Summarize Taskwarrior history and render a burndown PNG."""

import argparse
from calendar import month_name
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from zoneinfo import ZoneInfo

from task_reports import label, run_task, sync_before_report, task_filters


DAY = timedelta(days=1)
WEEK = timedelta(days=7)
METRICS = ("Added", "Completed", "Deleted", "Net")
MONTHS = {name: number for number, name in enumerate(month_name) if name}
ROW = re.compile(r"(?:(\d{4})\s+)?(?:([A-Za-z]+)\s+)?(\d{1,2})\s+(\d+)\s+(\d+)\s+(\d+)\s+([+-]?\d+)")


def parse_history(output):
    history = {}
    year = month = None
    output = re.sub(r"\x1b\[[0-9;]*m", "", output)
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if not lines or lines[0].split() != ["Year", "Month", "Day", *METRICS]:
        raise ValueError("Unexpected Taskwarrior history header.")
    for line in lines[1:]:
        if re.fullmatch(r"Average(?:\s+[+-]?\d+){4}", line):
            continue
        match = ROW.fullmatch(line)
        if not match:
            raise ValueError("Unexpected Taskwarrior history row.")
        row_year, row_month, day, *counts = match.groups()
        year = int(row_year) if row_year else year
        month = MONTHS.get(row_month) if row_month else month
        if year is None or month is None:
            raise ValueError("Missing date in Taskwarrior history.")
        when = date(year, month, int(day))
        if when in history:
            raise ValueError("Duplicate date in Taskwarrior history.")
        history[when] = tuple(map(int, counts))
    return history


def native_history(executable, filters):
    result = subprocess.run(
        [executable, "rc.verbose=footnote", "rc.color=off", "rc._forcecolor=off",
         *filters, "history.daily"],
        env={**os.environ, "LC_ALL": "C"}, capture_output=True, text=True, timeout=45,
    )
    if result.returncode == 1 and not result.stdout.strip() and "No tasks." in result.stderr.splitlines():
        return {}
    if result.returncode:
        raise RuntimeError(f"Taskwarrior history.daily failed. {result.stderr.strip()}")
    return parse_history(result.stdout)


def week_start(day):
    return day - timedelta(days=(day.weekday() + 1) % 7)


def activity_rows(history, start, end, weekly, today):
    step = WEEK if weekly else DAY
    bucket = week_start(start) if weekly else start
    rows = []
    while bucket <= end:
        first, last = max(start, bucket), min(end, bucket + step - DAY)
        counts = [history.get(first + offset * DAY, (0, 0, 0, 0))
                  for offset in range((last - first).days + 1)]
        partial = first != bucket or last != bucket + step - DAY or last == today
        rows.append((first, last, partial, tuple(map(sum, zip(*counts)))))
        bucket += step
    return rows


def summarize(rows, end, today, backlog, weekly, *, default_fortnight=False, scope=""):
    added, completed, deleted, _ = map(sum, zip(*(row[3] for row in rows)))
    noun = "task" if added == 1 else "tasks"
    start = rows[0][0]
    if default_fortnight:
        period = "In the past fortnight"
    elif start == end:
        period = f"On {start}"
    elif end == today:
        period = f"From {start} to now"
    else:
        period = f"From {start} through {end}"
    verb = "you’ve added" if end == today else "you added"
    message = f"{period}, {verb} {added} {noun}, completed {completed}, and deleted {deleted}{scope}."
    complete = [counts[3] for _, _, partial, counts in rows if not partial]
    convergence = convergence_text(backlog, len(complete), -sum(complete), end, weekly)
    return message, convergence


def convergence_text(backlog, periods, reduction, end, weekly):
    if backlog == 0:
        return "The backlog is already clear."
    if not periods:
        return "A convergence estimate needs at least one complete period."
    if backlog is None:
        return "Convergence estimate unavailable."
    if reduction <= 0:
        return "No convergence at the current pace."
    days_per_period = 7 if weekly else 1
    numerator = backlog * periods * days_per_period
    days = (numerator + reduction - 1) // reduction
    if days > (date.max - end).days:
        return "The projected date is outside the supported calendar range."
    return f"Estimated convergence: {end + days * DAY} at the observed pace."


def ending_backlog(executable, filters, history, end, today):
    try:
        open_now = int(run_task(executable, "rc.verbose=nothing", "rc.color=off",
                                *filters, "( +PENDING or +WAITING )", "count").strip())
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return None
    if open_now < 0:
        return None
    if end == today:
        return open_now
    # Only reconstruct a past backlog when the retained history reconciles with the live count.
    if sum(counts[3] for day, counts in history.items() if day <= today) != open_now:
        return None
    open_at_end = open_now - sum(counts[3] for day, counts in history.items() if end < day <= today)
    return open_at_end if open_at_end >= 0 else None


def burndown_series(tasks, rows, zone):
    """Build burndown stacks with completions counted from the chart start."""
    changes = defaultdict(Counter)
    chart_start = rows[0][0]

    def local_day(timestamp):
        return datetime.strptime(timestamp, "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc
        ).astimezone(zone).date()

    for task in tasks:
        status = task["status"]
        if status not in ("pending", "waiting", "completed"):
            continue
        entry = local_day(task["entry"])
        end = local_day(task["end"]) if task.get("end") else None
        if status == "completed":
            if end is None:
                raise ValueError("A completed Taskwarrior task has no end date.")
            if end < chart_start:
                continue
            done = max(entry, end)
            changes[entry]["Pending"] += 1
            changes[done]["Pending"] -= 1
            changes[done]["Done"] += 1
            continue

        started = max(entry, local_day(task["start"])) if task.get("start") else None
        if end and end < entry:
            continue
        changes[entry]["Pending"] += 1
        if started and (end is None or started <= end):
            changes[started]["Pending"] -= 1
            changes[started]["Started"] += 1
            final_state = "Started"
        else:
            final_state = "Pending"
        if end and end < rows[-1][1]:
            changes[end + DAY][final_state] -= 1

    snapshots = []
    counts = Counter()
    events = iter(sorted(changes.items()))
    event = next(events, None)
    for _, last, _, _ in rows:
        while event is not None and event[0] <= last:
            counts.update(event[1])
            event = next(events, None)
        snapshots.append(tuple(counts[state] for state in ("Pending", "Started", "Done")))
    return snapshots


def scope_bars(rows, ending):
    if ending is None:
        return None
    top = ending - sum(counts[3] for _, _, _, counts in rows)
    bottom = 0
    if top < 0:
        return None
    bars = []
    for _, _, _, (added, completed, deleted, _) in rows:
        top -= completed
        bottom += deleted - added
        if top < bottom:
            return None
        bars.append((bottom, top))
    return bars


def draw_chart(rows, snapshots, path, scope, convergence, bars):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.ticker import FuncFormatter, MaxNLocator

    figure = Figure(figsize=(max(8, min(15, len(rows) * 0.45)), 4.8), layout="constrained")
    FigureCanvasAgg(figure)
    axis = figure.subplots()
    positions = range(len(rows))
    if bars is None:
        bases = [0] * len(rows)
    else:
        bases = [bottom for bottom, _ in bars]
        done = 0
        stacks = []
        for (_, _, _, (_, completed, _, _)), (_, started, _), (bottom, top) in zip(rows, snapshots, bars):
            done += completed
            open_tasks = top - bottom
            started = min(started, open_tasks)
            stacks.append((open_tasks - started, started, done))
        snapshots = stacks
    colors = (("Pending", "#CDB99B"), ("Started", "#D75520"), ("Done", "#625D59"))
    for index, (state, color) in enumerate(colors):
        counts = [snapshot[index] for snapshot in snapshots]
        axis.bar(positions, counts, bottom=bases, width=0.9, color=color, label=state)
        bases = [base + count for base, count in zip(bases, counts)]
    if bars is not None:
        axis.axhline(0, color="#625D59", linewidth=1, label="Opening scope baseline")
    stride = max(1, (len(rows) + 15) // 16)
    ticks = sorted(set(range(0, len(rows), stride)) | {len(rows) - 1})
    axis.set_xticks(ticks, [str(rows[i][0]) for i in ticks], rotation=40, ha="right")
    title = f"Task burndown · {scope}" if scope else "Task burndown"
    figure.suptitle(title, fontsize=20, fontweight="bold", parse_math=False)
    axis.set_ylabel("Tasks")
    axis.yaxis.set_major_locator(MaxNLocator(integer=True))
    axis.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:g}" if value >= 0 else ""))
    if bars is None:
        axis.set_ylim(bottom=0, top=max(1, axis.get_ylim()[1]))
    else:
        axis.margins(y=0.045)
        axis.use_sticky_edges = False
        axis.autoscale_view()
    axis.spines[:].set_visible(False)
    axis.grid(axis="y", alpha=0.2)
    axis.set_axisbelow(True)
    if bars is not None:
        lower, upper = axis.get_ylim()
        gap = (upper - lower) * 0.012
        for tick in ticks:
            bottom = bars[tick][0]
            if bottom > lower + 2 * gap:
                axis.vlines(tick, lower + gap, bottom - gap, colors="#8A8279",
                            linestyles=":", linewidth=0.8, zorder=1)
        axis.set_ylim(lower, upper)
    handles, labels = axis.get_legend_handles_labels()
    axis.legend(handles[::-1], labels[::-1], loc="lower left", bbox_to_anchor=(0, 1),
                ncols=len(labels), frameon=False)
    axis.set_xlabel(convergence, labelpad=8)
    figure.savefig(path, format="png", dpi=140)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-sync", action="store_true")
    parser.add_argument("--project", type=label)
    parser.add_argument("--tag", type=label, action="append", default=[])
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--group", choices=("daily", "weekly"), default="daily")
    args = parser.parse_args()
    try:
        zone_name = os.environ.get("TASKSCOUT_TIMEZONE")
        zone = ZoneInfo(zone_name) if zone_name else None
        today = datetime.now(zone).date()
        if zone_name:
            os.environ["TZ"] = zone_name
        end = args.end or today
        weekly = args.group == "weekly"
        default_start = (week_start(end) - 7 * WEEK) if weekly else end - 13 * DAY
        start = args.start or default_start
        if not start <= end <= today:
            parser.error("expected start <= end <= today")
        slots = ((week_start(end) - week_start(start)).days // 7 if weekly else (end - start).days) + 1
        if slots > 366:
            parser.error("choose at most 366 chart periods, or group daily results by week")
        executable = shutil.which("task")
        if not executable:
            raise RuntimeError("Taskwarrior executable 'task' was not found on PATH.")
        filters = task_filters(args)
        sync_before_report(executable, args.no_sync)
        history = native_history(executable, filters)
        rows = activity_rows(history, start, end, weekly, today)
        open_at_end = ending_backlog(executable, filters, history, end, today)
        bars = scope_bars(rows, open_at_end)
        tasks = json.loads(run_task(executable, "rc.json.array=on", *filters, "export"))
        snapshots = burndown_series(tasks, rows, zone)
        scope = " · ".join(filters)
        scope_phrase = f" in your {args.project.lower()} project" if args.project else ""
        if args.tag:
            tag_names = ", ".join(args.tag)
            tag_label = "tag" if len(args.tag) == 1 else "tags"
            scope_phrase += f" with the {tag_names} {tag_label}"
        message, convergence = summarize(
            rows, end, today, open_at_end, weekly,
            default_fortnight=not weekly and args.start is None and args.end is None,
            scope=scope_phrase,
        )
        with tempfile.NamedTemporaryFile(prefix="taskscout-history-", suffix=".png", delete=False) as chart:
            path = Path(chart.name)
        try:
            draw_chart(rows, snapshots, path, scope, convergence, bars)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        print(json.dumps({
            "summary": message,
            "convergence": convergence,
            "chart_path": str(path),
        }))
    except (ImportError, RuntimeError, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
