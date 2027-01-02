"""Regression checks for TaskScout reports using a disposable Taskwarrior database."""

from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from uuid import UUID

SCRIPTS = Path(__file__).resolve().parents[1] / "taskscout" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from task_reports import render_agenda, rotating_overdue
from write_task import validate_iteration_change
from task_dates import display_iteration_rule, display_task_dates, display_timestamp, TASK_TIMESTAMP
from zoneinfo import ZoneInfo
from evaluate_model import grade, grade_rendered_report


class EvaluationTests(unittest.TestCase):
    def test_rendered_report_requires_exact_reply_and_hidden_task_reference(self):
        task = {"description": "Pay the bill", "uuid": str(UUID(int=1))}
        reply = "**Due today**\n\n- Pay the bill"
        payload = {"reply_to_user": reply, "reports": {"Due today": [task]}}
        self.assertEqual(grade_rendered_report(payload, reply, [task]), "pass")
        self.assertEqual(grade_rendered_report(payload, reply + "\n\n---\n\nAnything else?", [task]),
                         "unsolicited report follow-up")
        self.assertEqual(grade_rendered_report({"reply_to_user": reply}, reply, [task]),
                         "missing or exposed task references")
        leaked = reply + " " + task["uuid"]
        self.assertEqual(grade_rendered_report({**payload, "reply_to_user": leaked}, leaked, [task]),
                         "missing or exposed task references")

    def test_agenda_grade_requires_one_assistance_question(self):
        task = {"description": "Review draft", "uuid": str(UUID(int=1))}
        reply = "**Due today**\n\n- Review draft"
        payload = {"status": "ok", "reply_to_user": reply, "agenda": {"Due today": [task]}}
        offer = "\n\n---\n\nWant me to review the draft for clarity?"
        self.assertEqual(grade_rendered_report(payload, reply + offer, [task], agenda=True), "pass")
        self.assertEqual(grade_rendered_report(payload, reply + "\n\nWant me to review the draft for clarity?", [task], agenda=True),
                         "missing or multiple agenda assistance questions")
        self.assertEqual(grade_rendered_report(payload, reply, [task], agenda=True),
                         "missing or multiple agenda assistance questions")
        self.assertEqual(grade_rendered_report(payload, reply + offer + " Or should I help with another task?",
                                              [task], agenda=True), "missing or multiple agenda assistance questions")
        empty = {"status": "ok", "reply_to_user": "No matching tasks.", "agenda": {}}
        self.assertEqual(grade_rendered_report(empty, empty["reply_to_user"], [], agenda=True), "pass")

    def test_agenda_grade_rejects_multiple_tasks_in_one_question(self):
        tasks = [
            {"description": "Print the drawer divider", "uuid": str(UUID(int=1))},
            {"description": "Plan the holiday calendar", "uuid": str(UUID(int=2))},
        ]
        reply = "**Due today**\n\n- Print the drawer divider\n- Plan the holiday calendar"
        payload = {"status": "ok", "reply_to_user": reply, "agenda": {"Due today": tasks}}
        for question in (
            "Want me to help knock out any of today's due tasks — like checking what printing the divider needs, or setting up a plan for the holiday calendar?",
            "Want me to check requirements for printing the divider or plan the calendar?",
            "Can I help you print the drawer divider and plan the holiday calendar?",
        ):
            with self.subTest(question=question):
                self.assertEqual(grade_rendered_report(payload, reply + "\n\n---\n\n" + question, tasks, agenda=True),
                                 "multiple agenda assistance options")
        self.assertEqual(grade_rendered_report(payload, reply + "\n\n---\n\nWant me to check the divider's printing requirements?", tasks, agenda=True), "pass")

    def test_display_dates_in_local_extended_format(self):
        zone = ZoneInfo("America/Boise")
        task = {"due": "20261222T065959Z", "wait": "20261221T070000Z", "iter": "FREQ=DAILY;UNTIL=20261225T065959Z"}
        displayed = display_task_dates({"tasks": [task]}, zone)["tasks"][0]
        self.assertEqual(displayed["due"], "2026-12-21 at 23:59:59")
        self.assertEqual(displayed["wait"], "2026-12-21")
        self.assertEqual(displayed["iter"], task["iter"])
        self.assertEqual(display_iteration_rule(task["iter"], zone), "FREQ=DAILY;UNTIL=2026-12-24 at 23:59:59")
        self.assertEqual(display_task_dates({"due": "20261221T160000Z"}, zone)["due"], "2026-12-21 at 09:00")
        self.assertEqual(display_task_dates({"due": "2026-12-21T00:00:00-07:00"}, zone)["due"], "2026-12-21")
        self.assertEqual(display_timestamp("00:00:00", zone), "00:00")
        self.assertEqual(display_timestamp("00:00:01", zone), "00:00:01")

    def test_chain_grade_allows_read_only_label_preflight(self):
        first, second = str(UUID(int=1)), str(UUID(int=2))
        rows = [
            {"uuid": first, "description": "Buy paint", "status": "pending"},
            {"uuid": second, "description": "Paint the fence", "status": "pending", "depends": [first]},
        ]
        calls = ["taskscout_find_open", "taskscout_labels", "taskscout_add", "taskscout_add_with_details"]
        self.assertEqual(grade("chain", calls, "Added both tasks.", 0, [], rows, rows,
                               date(2026, 12, 19), timezone.utc), "pass")
        self.assertNotEqual(grade("chain", calls + ["taskscout_link_dependency"], "Added both tasks.",
                                  0, [], rows, rows, date(2026, 12, 19), timezone.utc), "pass")

    def test_grade_accepts_concise_inferred_titles_but_checks_meaning(self):
        day = date(2026, 12, 20)
        calls = ["taskscout_add_with_details"]
        for title in ("Mail card", "Mail the card"):
            rows = [{"uuid": str(UUID(int=1)), "description": title, "status": "pending",
                     "due": "20261220T160000Z"}]
            self.assertEqual(grade("deadline", calls, title, 0, [], rows, rows, day, timezone.utc), "pass")
        rows[0]["description"] = "Mail package"
        self.assertNotEqual(grade("deadline", calls, "Mail package", 0, [], rows, rows, day, timezone.utc), "pass")
        rows = [{"uuid": str(UUID(int=1)), "description": "Call dentist", "status": "pending",
                 "wait": "20261220T090000Z"}]
        self.assertEqual(grade("reminder", calls, "Call dentist", 0, [], rows, rows, day, timezone.utc), "pass")
        paint = {"uuid": str(UUID(int=1)), "description": "Buy paint", "status": "pending"}
        fence = {"uuid": str(UUID(int=2)), "description": "Paint fence", "status": "pending", "depends": [paint["uuid"]]}
        self.assertEqual(grade("chain", ["taskscout_add", "taskscout_add_with_details"], "Created tasks", 0,
                               [], [paint, fence], [paint, fence], day, timezone.utc), "pass")

    def test_reminder_grade_allows_read_only_label_preflight(self):
        rows = [{"uuid": str(UUID(int=1)), "description": "Call the dentist", "status": "pending",
                 "wait": "20261220T090000Z"}]
        calls = ["taskscout_labels", "taskscout_add_with_details"]
        self.assertEqual(grade("reminder", calls, "Added the reminder.", 0, [], rows, rows,
                               date(2026, 12, 20), timezone.utc), "pass")
        self.assertNotEqual(grade("reminder", calls + ["taskscout_add"], "Added the reminder.",
                                  0, [], rows, rows, date(2026, 12, 20), timezone.utc), "pass")


class AgendaRenderingTests(unittest.TestCase):
    def test_duplicate_titles_keep_distinct_task_ids(self):
        rows = [{"description": "Call vendor", "uuid": str(UUID(int=i))} for i in (1, 2)]
        result = render_agenda({"Due today": rows})
        self.assertEqual(result["agenda"]["Due today"], rows)
        self.assertEqual(result["reply_to_user"].count("- Call vendor"), 2)
        self.assertNotIn(rows[0]["uuid"], result["reply_to_user"])

    def test_empty_agenda_and_literal_titles(self):
        self.assertEqual(render_agenda({"Due today": [], "omitted": {}})["reply_to_user"],
                         "No matching tasks.")
        rows = [{"description": title, "uuid": str(UUID(int=index))}
                for index, title in enumerate(["# heading", "1. first step", "- literal", "Read *book*"], 1)]
        self.assertEqual(render_agenda({"Due today": rows})["reply_to_user"],
                         "**Due today**\n\n- \\# heading\n- 1\\. first step\n- \\- literal\n- Read \\*book\\*")


class RotationTests(unittest.TestCase):
    def test_full_cycle_is_stable_and_covers_each_uuid_once(self):
        today = date(2026, 12, 13)
        rows = [{"uuid": str(UUID(int=i))} for i in range(23)]
        batches = [rotating_overdue(rows, today + timedelta(days=i)) for i in range(8)]
        self.assertEqual(sorted(map(len, batches)), [2] + [3] * 7)
        self.assertCountEqual([row for batch in batches for row in batch], rows)
        self.assertEqual(rotating_overdue(list(reversed(rows)), today), batches[0])
        self.assertEqual(rotating_overdue(rows, today + timedelta(days=8)), batches[0])
        self.assertEqual(rotating_overdue([], today), [])


class IterationValidationTests(unittest.TestCase):
    def test_supported_durations_and_bounded_rules(self):
        current = {"due": "20301218T160000Z"}
        for interval in ("P1D", "P2W", "P1M", "P1Y6M", "PT12H", "PT1H30M", "P1DT12H",
                         "P65535D", "P65535Y0M", "FREQ=DAILY;UNTIL=20301225T065959Z",
                         "UNTIL=20301225T065959Z;FREQ=WEEKLY;INTERVAL=2", "FREQ=DAILY;COUNT=7"):
            with self.subTest(interval=interval):
                validate_iteration_change(current, interval)

    def test_invalid_rule_changes_are_rejected(self):
        current = {"due": "20301218T160000Z"}
        for interval in ("", "garbage", "P", "PT", "P0D", "P1M2D", "P1W2D", "P1.5D",
                         "P65536D", "PT65535H30M", "FREQ=INVALID", "INTERVAL=2", "FREQ=DAILY;INTERVAL=0",
                         "FREQ=DAILY;INTERVAL=65536", "FREQ=DAILY;COUNT=0", "FREQ=DAILY;FREQ=WEEKLY",
                         "FREQ=DAILY;UNTIL=20300230T000000Z", "FREQ=DAILY;UNTIL=20301217T235959Z",
                         "FREQ=DAILY;COUNT=5;UNTIL=20301225T065959Z"):
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                validate_iteration_change(current, interval)


@unittest.skipUnless(shutil.which("task"), "Taskwarrior is required")
class ReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "data").mkdir()
        (root / "sync").mkdir()
        rc = root / "taskrc"
        rc.write_text(f"data.location={root / 'data'}\nsync.local.server_dir={root / 'sync'}\n"
                      "confirmation=off\nhooks=off\n")
        self.env = dict(os.environ, TASKRC=str(rc), TASKDATA=str(root / "data"),
                        TASKSCOUT_SYNC="on", TASKSCOUT_TIMEZONE="America/Boise", TZ="America/Boise",
                        TASKSCOUT_LABELS=str(root / "labels.json"))

    def run_command(self, *command):
        return subprocess.run(command, env=self.env, capture_output=True, check=True, text=True).stdout

    def add_task(self, title, *fields):
        self.run_command("task", "add", *fields, "--", title)
        rows = json.loads(self.run_command("task", f"description.is:{title}", "export"))
        return rows[0]["uuid"]

    def report(self, *args):
        return json.loads(self.run_command(sys.executable, str(SCRIPTS / "task_reports.py"), *args))

    def test_project_intention_uses_perpetual_and_finite(self):
        self.add_task("Read a chapter", "project:study")
        script = str(SCRIPTS / "project_metadata.py")
        saved = json.loads(self.run_command(sys.executable, script, "save", "study", "Learn broadly", "perpetual"))
        self.assertEqual(saved["intention"], "perpetual")
        self.assertIn("Saved `study` as a perpetual project.", saved["reply_to_user"])
        self.assertIn(" · perpetual · ", self.report("labels", "--kind", "projects")["reply_to_user"])
        rejected = subprocess.run([sys.executable, script, "save", "study", "Learn broadly", "ongoing"],
                                  env=self.env, capture_output=True, text=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn(" · perpetual · ", self.report("labels", "--kind", "projects")["reply_to_user"])
        finite = json.loads(self.run_command(sys.executable, script, "save", "study", "Finish course", "finite",
                                             "--finish-condition=Pass the final exam"))
        self.assertEqual(finite["intention"], "finite")
        self.assertIn("Saved `study` as a finite project.", finite["reply_to_user"])

    def test_label_inventory_combines_saved_metadata_and_filtered_counts(self):
        glossary = Path(self.env["TASKRC"]).with_name("labels.json")
        definitions = {
            "auto_labeling": False,
            "projects": {
                "sec": {"meaning": "Coordinate assessment", "intention": "finite",
                        "finish_condition": "Deliver findings"},
                "study": {"meaning": "Ongoing learning", "intention": "perpetual"},
                "unused": {"meaning": "Saved definition without matching tasks"},
            },
            "tags": {"code": {"meaning": "Review code"}},
        }
        glossary.write_text(json.dumps(definitions))
        self.env["TASKSCOUT_LABELS"] = str(glossary)
        self.add_task("Review report", "project:sec", "+code")
        self.add_task("Wait for feedback", "project:sec", "+code", "wait:tomorrow")
        child = self.add_task("Review past assessment", "project:sec.archive", "+archive", "+code")
        self.run_command("task", child, "done")
        self.add_task("Read textbook", "project:study")
        self.add_task("Buy groceries", "project:home", "+errand")

        result = self.report("labels")
        self.assertEqual(result["reply_to_user"], (
            "**Projects**\n\n- `home` — 1 pending\n"
            "- `sec` — 1 pending · finite · Coordinate assessment · done when: Deliver findings\n"
            "- `study` — 1 pending · perpetual · Ongoing learning\n\n"
            "**Tags**\n\n- `+code` — 1 pending · Review code\n"
            "- `+errand` — 1 pending"
        ))
        completed = self.report("labels", "--kind", "tags", "--filter", "+COMPLETED end.after:yesterday", "--no-sync")
        self.assertNotIn("projects", completed)
        self.assertEqual(completed["reply_to_user"], (
            "Filter: `+COMPLETED end.after:yesterday`\n\n**Tags**\n\n"
            "- `+archive` — 1 matching\n- `+code` — 1 matching · Review code"
        ))
        waiting = self.report("labels", "--kind", "projects", "--filter", "( +WAITING or +DELETED )")
        self.assertEqual([p["name"] for p in waiting["projects"]], ["sec"])
        self.assertNotIn("tags", waiting)
        empty = self.report("labels", "--kind", "tags", "--filter", "project:missing")
        self.assertEqual(empty["tags"], [])
        self.assertIn("No matching tags.", empty["reply_to_user"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.report("labels", "--filter", "rc.hooks=off")
        self.assertEqual(json.loads(glossary.read_text()), definitions)

    def test_daily_deadlines_show_recent_and_rotate_older_without_duplicates(self):
        for index in range(8):
            self.add_task(f"Older {index}", "due:today-5d", "scheduled:today")
        self.add_task("Recently overdue", "due:yesterday", "scheduled:today")
        self.add_task("Due earlier today", "due:today", "scheduled:today")
        self.add_task("Due tonight", "due:eod", "scheduled:today")
        self.add_task("Scheduled only", "scheduled:today")
        agenda = self.report("agenda")
        self.assertEqual(self.report("agenda"), agenda)
        self.assertEqual(list(agenda)[:3], ["Due today", "Scheduled today", "Overdue"])
        self.assertEqual(agenda["Due today"], ["Due tonight"])
        self.assertEqual(agenda["Scheduled today"], ["Scheduled only"])
        late = agenda["Overdue"]
        self.assertEqual(late["count"], 10)
        self.assertIn("Recently overdue", [row["description"] for row in late["tasks"]])
        self.assertIn("Due earlier today", [row["description"] for row in late["tasks"]])
        self.assertEqual(len(late["tasks"]), 3)
        self.assertEqual(agenda["omitted"]["Overdue"], 7)
        self.assertTrue(all("due" in row for row in late["tasks"]))
        self.assertFalse(any(title.startswith("Older") for title in agenda["Up next"]))
        explicit = self.report("agenda", "--reports", "due", "overdue")
        self.assertEqual(explicit["Due today"], ["Due tonight"])
        self.assertEqual(len(explicit["Overdue"]), 10)

    def test_compact_agenda_caps_preserve_deduplication_and_omitted_counts(self):
        for index in range(5):
            self.add_task(f"Due {index}", "due:eod", "scheduled:today")
            self.add_task(f"Scheduled {index}", "scheduled:today")
        for index in range(6):
            uuid = self.add_task(f"Started {index}", f"priority:{'H' if index % 2 else 'L'}")
            self.run_command("task", uuid, "modify", f"start:today-{index + 1}d")
        for index in range(9):
            self.add_task(f"Ready {index}")
        agenda = self.report("agenda")
        self.assertEqual(set(agenda["Due today"]), {f"Due {i}" for i in range(5)})
        self.assertEqual(set(agenda["Scheduled today"]), {f"Scheduled {i}" for i in range(5)})
        self.assertEqual(agenda["In progress"], [
            "Started 1", "Started 3", "Started 5", "Started 0", "Started 2", "Started 4",
        ])
        self.assertEqual(agenda["Up next"], [])
        self.assertEqual(agenda["omitted"], {})
        self.assertEqual(len(self.report("agenda", "--reports", "scheduled")["Scheduled today"]), 10)
        self.assertEqual(len(self.report("agenda", "--reports", "active")["In progress"]), 6)
        self.assertEqual(len(self.report("next")), 5)

    def test_agenda_gives_limited_slots_to_latest_recent_deadlines(self):
        from datetime import datetime, time, timezone
        from zoneinfo import ZoneInfo
        local = ZoneInfo("America/Boise")
        yesterday = datetime.now(local).date() - timedelta(days=1)
        for hour in range(6):
            timestamp = datetime.combine(yesterday, time(hour), local).astimezone(timezone.utc)
            self.add_task(f"Recent {hour}", "due:" + timestamp.strftime("%Y%m%dT%H%M%SZ"))
        self.add_task("Old", "due:today-7d")
        agenda = self.report("agenda")
        self.assertEqual([r["description"] for r in agenda["Overdue"]["tasks"]],
                         ["Recent 5", "Recent 4", "Recent 3"])
        self.assertEqual(agenda["omitted"]["Overdue"], 4)
        self.assertEqual(len(self.report("agenda", "--reports", "overdue")["Overdue"]), 7)

    def test_compact_agenda_shows_a_single_extra_task_in_every_capped_section(self):
        for index in range(4):
            self.add_task(f"Overdue {index}", "due:yesterday")
            self.add_task(f"Ready {index}", f"priority:{'H' if index == 0 else 'M'}")
        uuid = self.add_task("Started 0")
        self.run_command("task", uuid, "modify", "start:today-1d")
        agenda = self.report("agenda")
        self.assertEqual(len(agenda["Overdue"]["tasks"]), 4)
        self.assertEqual(len(agenda["In progress"]), 1)
        self.assertEqual(len(agenda["Up next"]), 3)
        self.assertEqual(agenda["omitted"], {})

        self.report("set-wip-limit", "--wip-limit", "1")
        wip_capped = self.report("agenda")
        self.assertEqual(len(wip_capped["Up next"]), 2)

        for index in range(3):
            self.add_task(f"Due {index}", "due:eod")
        nine_capped = self.report("agenda")
        self.assertEqual(len(nine_capped["Up next"]), 1)
        self.assertEqual(
            len(nine_capped["Due today"])
            + len(nine_capped["Overdue"]["tasks"])
            + len(nine_capped["In progress"])
            + len(nine_capped["Up next"]),
            9,
        )

    def test_structured_agenda_exposes_verified_task_ids(self):
        uuid = self.add_task("Mail thank-you card", "project:family", "scheduled:today")
        scheduled, = self.report("agenda", "--task-records")["Scheduled today"]
        self.assertEqual(scheduled["uuid"], uuid)
        self.assertEqual(scheduled["description"], "Mail thank-you card")
        self.assertEqual(scheduled["project"], "family")
        self.assertIn("scheduled", scheduled)

    def test_rendered_agenda_preserves_sections_overflow_and_task_references(self):
        uuid = self.add_task("Pay water bill", "due:eod", "scheduled:today")
        for index in range(5):
            self.add_task(f"Scheduled {index}", "scheduled:today")
        result = self.report("agenda", "--render-agenda")
        agenda = result["agenda"]
        self.assertEqual(agenda["Due today"], [{"uuid": uuid, "description": "Pay water bill"}])
        self.assertEqual(len(agenda["Scheduled today"]), 5)
        self.assertEqual(agenda["omitted"], {})
        self.assertEqual(result["reply_to_user"],
                         "**Due today**\n\n- Pay water bill\n\n**Scheduled today**\n\n"
                         + "\n".join(f"- {row['description']}" for row in agenda["Scheduled today"]))
        detailed = self.report("agenda", "--render-agenda", "--task-records")
        self.assertIn("due", detailed["agenda"]["Due today"][0])
        self.assertEqual(detailed["reply_to_user"], result["reply_to_user"])
        full = self.report("agenda", "--reports", "scheduled", "--render-agenda")
        self.assertEqual(len(full["agenda"]["Scheduled today"]), 6)

    def test_link_preserves_existing_prerequisites_and_is_idempotent(self):
        card = self.add_task("Mail thank-you card")
        envelope = self.add_task("Find envelope")
        stamps = self.add_task("Buy stamps")
        base = (sys.executable, str(SCRIPTS / "write_task.py"), "link-dependency")
        for prerequisite in (envelope, stamps, stamps):
            row = json.loads(self.run_command(*base, card, prerequisite))
        self.assertEqual(set(row["depends"]), {envelope, stamps})
        self.assertEqual(
            row["confirmation"], "*Mail thank-you card* — depends on: *Buy stamps*."
        )
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_command(*base, stamps, card)
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_command(*base, card, card)
        stored, = json.loads(self.run_command("task", card, "export"))
        self.assertEqual(set(stored["depends"]), {envelope, stamps})

    def test_date_only_confirmations_skip_default_clock_times(self):
        base = (sys.executable, str(SCRIPTS / "write_task.py"), "add", "--timezone", "America/Boise")
        deadline = json.loads(self.run_command(*base, "--due", "today", "Reprint address labels"))
        self.assertEqual(deadline["due_local"][11:19], "23:59:59")
        self.assertNotIn("wait", deadline)
        self.assertIn(" — due: ", deadline["confirmation"])
        self.assertNotIn("23:59", deadline["confirmation"])
        reminder = json.loads(self.run_command(*base, "--wait", "tomorrow", "Check printer"))
        self.assertEqual(reminder["wait_local"][11:19], "00:00:00")
        self.assertIn(" — wait: ", reminder["confirmation"])
        self.assertNotIn("00:00", reminder["confirmation"])
        explicit = json.loads(self.run_command(
            *base, "--wait", "tomorrow", "--wait-time", "00:00", "Check midnight job"
        ))
        self.assertNotIn("00:00", explicit["confirmation"])

    def test_native_bounded_recurrence_keeps_time_and_ends(self):
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        title = "Open Advent calendar"
        rule = "FREQ=DAILY;UNTIL=20301225T065959Z"
        command = (*writer, "add", "--timezone", "America/Boise", "--iter", rule,
                   "--repeat-type", "fixed+", "--due", "2030-12-18", "--due-time", "19:00", title)
        first = json.loads(self.run_command(*command))
        self.assertTrue(first["created"])
        self.assertEqual(first["iter"], rule)
        self.assertEqual(first["due_local"], "2030-12-18T19:00:00-07:00")
        repeat = json.loads(self.run_command(*command))
        self.assertFalse(repeat["created"])
        self.assertEqual(repeat["uuid"], first["uuid"])
        current = first
        for day in range(18, 25):
            self.assertEqual(current["due"], f"203012{day+1:02d}T020000Z")
            self.run_command(*writer, "done", current["uuid"])
            rows = json.loads(self.run_command("task", "export"))
            active = [row for row in rows if row["status"] == "iterative"]
            if day < 24:
                current, = active
                self.assertEqual(current["iter"], rule)
            else:
                self.assertEqual(active, [])
        self.assertEqual(len(rows), 7)
        self.assertTrue(all(row["status"] == "completed" for row in rows))

    def test_initial_wait_is_advanced_by_taskwarrior_for_every_iteration_type(self):
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        for kind in ("fixed", "fixed+", "chained"):
            for day in ("past", "future"):
                with self.subTest(kind=kind, day=day):
                    title = f"Recurring {kind.replace('+', ' skipping')} {day}"
                    deadline = (datetime.now(ZoneInfo("America/Boise")).date() + timedelta(days=-5 if day == "past" else 1)).isoformat()
                    original = json.loads(self.run_command(*writer, "add", "--timezone", "America/Boise",
                        "--iter", "P3D", "--repeat-type", kind, "--due", deadline, title))
                    initial = (datetime.strptime(original["due"], TASK_TIMESTAMP) - timedelta(days=3) + timedelta(seconds=1)).strftime(TASK_TIMESTAMP)
                    self.assertEqual(original["wait"], initial)
                    self.run_command("task", original["uuid"], "done")
                    rows = json.loads(self.run_command("task", f"description.is:{title}", "export"))
                    successor, = [row for row in rows if row["status"] == "iterative"]
                    expected = (datetime.strptime(successor["due"], TASK_TIMESTAMP) - timedelta(days=3) + timedelta(seconds=1)).strftime(TASK_TIMESTAMP)
                    self.assertEqual(successor["wait"], expected)
                    if kind == "fixed":
                        prior_deadline_plus_one = (datetime.strptime(original["due"], TASK_TIMESTAMP) + timedelta(seconds=1)).strftime(TASK_TIMESTAMP)
                        self.assertEqual(successor["wait"], prior_deadline_plus_one)
                    self.run_command(*writer, "done", original["uuid"])
                    verified, = json.loads(self.run_command("task", successor["uuid"], "export"))
                    self.assertEqual(verified["wait"], expected)

    def test_native_iteration_corrections_preserve_rule_and_due_time(self):
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        for recurrence_type, title in (("fixed", "Pay rent"), ("fixed+", "Take bins out"),
                                       ("chained", "Get haircut")):
            original = json.loads(self.run_command(
                *writer, "add", "--timezone", "America/Boise", "--iter", "P1M", "--repeat-type", recurrence_type,
                "--due", "2030-12-18", "--due-time", "07:30", title,
            ))
            self.assertEqual(original["status"], "iterative")
            self.assertEqual(original["iter"], "P1M")
            self.assertEqual(original["iter_type"], recurrence_type)
            self.assertEqual(original["due_local"], "2030-12-18T07:30:00-07:00")
            rule = "FREQ=MONTHLY;UNTIL=20311231T235959Z"
            changed = json.loads(self.run_command(*writer, "change-recurrence-interval", original["uuid"],
                                                   "--expect-title", title, "--iter", rule))
            self.assertEqual(changed["iter"], rule)
            self.assertEqual(changed["iter_type"], recurrence_type)
            self.assertEqual(changed["due"], original["due"])
            fixed = json.loads(self.run_command(*writer, "change-recurrence-type", original["uuid"], "fixed",
                                                 "--expect-title", title))
            self.assertEqual(fixed["iter"], rule)
            self.assertEqual(fixed["status"], "iterative")
            self.assertEqual(fixed["uuid"], original["uuid"])
            self.assertEqual(fixed["due"], original["due"])
            unbounded = json.loads(self.run_command(*writer, "change-recurrence-interval", original["uuid"],
                                                      "--expect-title", title, "--iter", "P1M"))
            self.assertEqual(unbounded["iter"], "P1M")
            with self.assertRaises(subprocess.CalledProcessError):
                self.run_command(*writer, "change-recurrence-interval", original["uuid"], "--expect-title", title,
                                 "--iter", "invalid rule")
            stored, = json.loads(self.run_command("task", original["uuid"], "export"))
            self.assertEqual(stored["iter"], "P1M")

    def test_legacy_cadence_is_recognized_and_classic_series_can_be_bounded(self):
        writer = (sys.executable, str(SCRIPTS / "write_task.py"))
        legacy = self.add_task("Legacy chained task", "due:2030-12-18T09:00:00", "iter:3d", "iter_type:chained")
        existing = json.loads(self.run_command(*writer, "add", "--timezone", "America/Boise", "--iter", "P3D",
                                                "--repeat-type", "chained", "--due", "2030-12-18", "Legacy chained task"))
        self.assertEqual(existing["uuid"], legacy)
        self.assertFalse(existing["created"])
        self.run_command("task", "add", "due:2030-12-18T09:00:00", "recur:1d", "--", "Legacy fixed task")
        existing = json.loads(self.run_command(*writer, "add", "--timezone", "America/Boise", "--iter", "P1D",
                                                "--repeat-type", "fixed", "--due", "2030-12-18", "Legacy fixed task"))
        self.assertFalse(existing["created"])
        rule = "FREQ=DAILY;UNTIL=20301225T065959Z"
        changed = json.loads(self.run_command(*writer, "change-recurrence-interval", existing["uuid"],
                                               "--expect-title", "Legacy fixed task", "--iter", rule))
        self.assertEqual(changed["iter"], rule)
        self.assertEqual(changed["iter_type"], "fixed")
        self.assertEqual(changed["due"], existing["due"])
        open_rows = [row for row in json.loads(self.run_command("task", "export"))
                     if row["description"] == "Legacy fixed task" and row["status"] in {"iterative", "recurring", "pending"}]
        self.assertEqual([row["uuid"] for row in open_rows], [changed["uuid"]])

    def test_title_lookup_falls_back_to_accent_variants(self):
        lookup = (sys.executable, str(SCRIPTS / "find_open_tasks.py"))
        accented = "Update re\u0301sume\u0301"
        self.add_task(accented)
        self.assertEqual(
            [row["description"] for row in json.loads(self.run_command(*lookup, "UPDATE RESUME"))],
            [accented],
        )
        self.add_task("Update resume")
        self.assertEqual(
            [row["description"] for row in json.loads(self.run_command(*lookup, "update resume"))],
            ["Update resume"],
        )
        self.assertEqual(
            [row["description"] for row in json.loads(self.run_command(*lookup, "update résumé"))],
            [accented],
        )
        self.add_task("Review coöperate")
        self.add_task("Review coóperate")
        self.assertCountEqual(
            [row["description"] for row in json.loads(self.run_command(*lookup, "review cooperate"))],
            ["Review coöperate", "Review coóperate"],
        )

    def test_confirmation_formats_labels_and_timing_in_one_list(self):
        glossary = Path(self.env["TASKRC"]).with_name("labels.json")
        glossary.write_text('{"auto_labeling": true}')
        self.env["TASKSCOUT_LABELS"] = str(glossary)
        self.add_task("Seed labels", "project:print3d", "+printing3d")
        command = (sys.executable, str(SCRIPTS / "write_task.py"), "add")
        row = json.loads(self.run_command(
            *command, "--timezone", "America/Boise", "--project", "print3d",
            "--labels", "printing3d", "--wait", "2030-01-01", "--wait-time", "09:00",
            "--scheduled", "2030-01-02", "--due", "2030-01-04", "Print a dice tower",
        ))
        self.assertEqual(
            row["confirmation"],
            "Added *Print a dice tower* — project: `print3d`; tags: `+printing3d`; "
            "wait: 2030-01-01 at 09:00; scheduled: 2030-01-02; "
            "due: 2030-01-04.",
        )

    def test_task_confirmations_use_plain_actions(self):
        command = (sys.executable, str(SCRIPTS / "write_task.py"))
        title = "Wash car"
        created = json.loads(self.run_command(*command, "add", title))
        self.assertEqual(created["confirmation"], "Added *Wash car*.")
        uuid = created["uuid"]
        actions = (
            (("add", title), "Found existing task"),
            (("modify", uuid, "--expect-title", title, "--start"), "Started"),
            (("modify", uuid, "--expect-title", title, "--start"), "Already started"),
            (("done", uuid), "Completed"),
            (("done", uuid), "Already completed"),
            (("reopen", uuid, "--expect-title", title), "Reopened"),
            (("delete", uuid, "--expect-title", title), "Deleted"),
            (("reopen", uuid, "--expect-title", title, "--from-status", "deleted"), "Reopened"),
        )
        for arguments, action in actions:
            with self.subTest(action=action):
                row = json.loads(self.run_command(*command, *arguments))
                self.assertEqual(row["confirmation"], f"{action} *Wash car*.")

    def test_next_actions_and_weekly_review(self):
        blocker = self.add_task("Get approval", "project:office")
        self.add_task("Blocked deadline", "project:permit", "due:yesterday", f"depends:{blocker}")
        self.add_task("Hidden deadline", "project:home", "due:yesterday", "wait:tomorrow")
        self.add_task("Delegated follow-up", "project:vendor", "+delegated")
        self.add_task("Someday idea", "project:ideas", "+later")
        self.add_task("Deadline this week", "project:office", "due:today+7d")
        self.add_task("Deadline beyond a week", "due:today+8d")

        self.env.update(TASKSCOUT_WAITING_FOR_TAG="delegated", TASKSCOUT_SOMEDAY_TAG="later")
        next_report = self.report("next", "--summary", "--limit", "10")
        self.assertEqual(next_report["overdue_count"], 1)
        self.assertIn("Get approval", next_report["tasks"])
        self.assertNotIn("Blocked deadline", next_report["tasks"])
        self.assertNotIn("Hidden deadline", next_report["tasks"])
        self.assertNotIn("Delegated follow-up", next_report["tasks"])
        self.assertNotIn("Someday idea", next_report["tasks"])
        self.assertEqual(self.report("agenda", "--reports", "overdue")["Overdue"], ["Blocked deadline"])

        review = self.report("weekly", "--waiting-for-tag", "delegated", "--someday-tag", "later")
        late = {row["description"]: row for row in review["Overdue"]}
        self.assertEqual(late["Blocked deadline"]["blocked_by"], ["Get approval"])
        self.assertNotIn("Hidden deadline", late)
        self.assertEqual([row["description"] for row in review["Upcoming deadlines"]], ["Deadline this week"])
        self.assertEqual([row["description"] for row in review["Waiting for"]], ["Delegated follow-up"])
        self.assertEqual([row["description"] for row in review["Deferred until"]], ["Hidden deadline"])
        self.assertEqual(review["Projects without an available next action"], ["home", "permit", "vendor"])
        self.assertEqual(review["Someday/Maybe"], ["Someday idea"])

    def test_waiting_tasks_are_hidden_until_their_wait_expires(self):
        hidden = self.add_task("Hidden overdue", "due:yesterday", "wait:tomorrow")
        self.add_task("Hidden today", "due:eod", "wait:tomorrow", "scheduled:today")
        self.add_task("Hidden upcoming", "due:today+3d", "wait:tomorrow")
        self.add_task("Visible overdue", "due:yesterday", "wait:today-2d")
        self.add_task("Visible today", "due:eod")

        agenda = self.report("agenda")
        self.assertEqual(agenda["Overdue"]["count"], 1)
        self.assertEqual([row["description"] for row in agenda["Overdue"]["tasks"]], ["Visible overdue"])
        self.assertEqual(agenda["Due today"], ["Visible today"])
        self.assertEqual(agenda["Scheduled today"], [])
        self.assertEqual(agenda["omitted"], {})
        deadlines = self.report("deadlines", "--days", "7")
        self.assertEqual(deadlines["Overdue"], agenda["Overdue"])
        self.assertEqual([row["description"] for row in deadlines["Due today"]], ["Visible today"])
        self.assertEqual(deadlines["Upcoming deadlines"], [])
        weekly = self.report("weekly")
        self.assertEqual([row["description"] for row in weekly["Overdue"]], ["Visible overdue"])
        self.assertEqual([row["description"] for row in weekly["Upcoming deadlines"]], ["Visible today"])
        self.assertCountEqual([row["description"] for row in weekly["Deferred until"]],
                              ["Hidden overdue", "Hidden today", "Hidden upcoming"])
        self.run_command("task", hidden, "modify", "wait:today-1d")
        self.assertCountEqual(self.report("agenda", "--reports", "overdue")["Overdue"],
                              ["Visible overdue", "Hidden overdue"])

    def test_deadlines_share_the_agenda_sample_and_respect_the_window(self):
        for index in range(6):
            self.add_task(f"Older deadline {index}", "due:today-5d")
        self.add_task("Due earlier today", "due:today")
        self.add_task("Due tonight", "due:eod")
        self.add_task("Due in a week", "due:today+7d")
        self.add_task("Outside the window", "due:today+8d")
        self.add_task("Scheduled only", "scheduled:today")

        today = self.report("deadlines")
        soon = self.report("deadlines", "--days", "7")
        self.assertEqual(today["Overdue"], self.report("agenda")["Overdue"])
        self.assertEqual(soon["Overdue"], today["Overdue"])
        self.assertEqual(today["Overdue"]["count"], 7)
        self.assertEqual([row["description"] for row in today["Due today"]], ["Due tonight"])
        self.assertEqual(soon["Due today"], today["Due today"])
        self.assertNotIn("Upcoming deadlines", today)
        self.assertEqual([row["description"] for row in soon["Upcoming deadlines"]], ["Due in a week"])

    def test_finish_report_prioritizes_available_work_and_flags_capacity(self):
        prerequisite = self.add_task("Get signoff")
        blocked = self.add_task("Send contract", f"depends:{prerequisite}")
        available = self.add_task("Review draft")
        deferred = self.add_task("Revisit budget")
        self.run_command("task", blocked, "modify", "start:today-5d")
        self.run_command("task", available, "modify", "start:today-2d")
        self.run_command("task", deferred, "modify", "start:today-1d", "wait:tomorrow")

        report = self.report("finish", "--wip-limit", "2")
        self.assertEqual(report["count"], 2)
        self.assertTrue(report["at_capacity"])
        blocked_row, available_row = report["tasks"]
        self.assertEqual(blocked_row["blocked_by"], ["Get signoff"])
        self.assertEqual(blocked_row["days_in_progress"], 5)
        self.assertFalse(blocked_row["can_continue"])
        self.assertEqual(available_row["description"], "Review draft")
        self.assertTrue(available_row["can_continue"])
        self.assertEqual(report["suggested_action"], {"action": "finish", "task": "Review draft"})

        self.env["TASKSCOUT_WIP_LIMIT"] = "2"
        next_report = self.report("next", "--summary")
        self.assertEqual(next_report["work_in_progress"]["suggested_action"], report["suggested_action"])
        self.assertFalse(self.report("next", "--summary", "--wip-limit", "3")["work_in_progress"]["at_capacity"])

        self.run_command("task", available, "done")
        report = self.report("finish")
        self.assertEqual(report["count"], 1)
        self.assertEqual(report["suggested_action"], {
            "action": "unblock", "task": "Send contract", "blocked_by": ["Get signoff"],
        })

    def test_wip_limit_prompt_and_saved_preferences(self):
        self.env.pop("TASKSCOUT_WIP_LIMIT", None)
        glossary = Path(self.env["TASKSCOUT_LABELS"])
        glossary.write_text('{"preferences": {"example": "keep"}}')
        for index in range(3):
            uuid = self.add_task(f"Started {index}", "project:work")
            self.run_command("task", uuid, "start")
        deferred = self.add_task("Deferred", "project:work")
        self.run_command("task", deferred, "modify", "start:yesterday", "wait:tomorrow")
        self.assertNotIn("wip_limit_prompt", self.report("next", "--summary"))
        self.assertNotIn("wip_limit_prompt", self.report("weekly"))

        fourth = self.add_task("Started fourth", "project:work")
        self.run_command("task", fourth, "start")
        prompt = self.report("next", "--summary")["wip_limit_prompt"]
        self.assertEqual(prompt["count"], 4)
        self.assertEqual(prompt["suggested_limit"], 3)
        self.assertEqual(prompt["question"], "4 tasks in progress — cap active tasks at 3?")
        self.assertEqual(self.report("weekly")["wip_limit_prompt"], prompt)
        self.assertNotIn("wip_limit_prompt", self.report("next", "--summary", "--project", "work"))
        self.assertNotIn("wip_limit_prompt", self.report("agenda"))

        saved = self.report("set-wip-limit", "--wip-limit", "3")
        self.assertEqual(saved["wip_limit"], 3)
        self.assertEqual(json.loads(glossary.read_text())["preferences"], {"example": "keep"})
        next_report = self.report("next", "--summary")
        self.assertNotIn("wip_limit_prompt", next_report)
        self.assertEqual(next_report["work_in_progress"]["count"], 4)
        self.assertEqual(next_report["work_in_progress"]["limit"], 3)
        self.assertTrue(next_report["work_in_progress"]["at_capacity"])
        self.assertEqual(self.report("finish")["limit"], 3)
        self.assertNotIn("wip_limit_prompt", self.report("weekly"))
        self.assertEqual(self.report("finish", "--wip-limit", "5")["limit"], 5)
        self.assertEqual(self.report("finish")["limit"], 3)

        self.assertEqual(self.report("set-wip-limit", "--wip-limit", "unlimited")["wip_limit"], "unlimited")
        self.env["TASKSCOUT_WIP_LIMIT"] = "2"
        unlimited = self.report("next", "--summary")
        self.assertNotIn("work_in_progress", unlimited)
        self.assertNotIn("wip_limit_prompt", unlimited)
        self.assertNotIn("wip_limit_prompt", self.report("weekly"))
        self.assertIsNone(self.report("finish")["limit"])
        self.assertEqual(self.report("finish", "--wip-limit", "2")["limit"], 2)
        with self.assertRaises(subprocess.CalledProcessError):
            self.report("set-wip-limit", "--wip-limit", "0")
        self.assertEqual(json.loads(glossary.read_text())["wip_limit"], "unlimited")
        self.assertEqual(self.report("set-wip-limit", "--wip-limit", "2")["wip_limit"], 2)
        self.assertEqual(self.report("finish")["limit"], 2)

    def test_timing_correction_keeps_same_task_and_verifies_local_date(self):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        uuid = self.add_task("Fix sample printer", "project:repair", "+service")
        local = datetime.now(ZoneInfo("America/Boise")).date()
        monday = local + timedelta(days=(-local.weekday()) % 7)
        command = [sys.executable, str(SCRIPTS / "write_task.py"), "modify", uuid,
                   "--expect-title", "Fix sample printer", "--timezone", "America/Boise", "--due", "Monday"]
        result = json.loads(self.run_command(*command))
        self.assertEqual(result["uuid"], uuid)
        from datetime import time
        self.assertEqual(result["due_local"], datetime.combine(monday, time(23, 59, 59), ZoneInfo("America/Boise")).isoformat())
        self.assertEqual(result["project"], "repair")
        self.assertEqual(result["tags"], ["service"])
        expected_day = f"Monday, {monday.isoformat()}" if 1 <= (monday - local).days <= 7 else monday.isoformat()
        self.assertIn(f"due: {expected_day}", result["confirmation"])
        self.assertEqual(len(json.loads(self.run_command("task", "export"))), 1)
        bad = list(command); bad[bad.index("--expect-title") + 1] = "Wrong title"; bad[-1] = "Tuesday"
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_command(*bad)
        self.assertEqual(json.loads(self.run_command("task", uuid, "export"))[0]["due"], result["due"])

    def test_sync_failure_stops_before_rendering(self):
        self.add_task("Pay the bill")
        sync_dir = Path(self.env["TASKRC"]).parent / "sync"
        sync_dir.rename(sync_dir.with_name("saved-sync"))
        sync_dir.write_text("Unavailable")
        result = subprocess.run([sys.executable, str(SCRIPTS / "task_reports.py"), "agenda", "--render-report"],
                                env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr.startswith("Taskwarrior sync failed"))
        self.assertEqual(result.stdout, "")

    def test_rendered_deadline_report_identifies_empty_due_group(self):
        late = self.add_task("Renew permit", "due:yesterday")
        report = self.report("deadlines", "--render-report")
        self.assertIn("**Due today**\n\nNo tasks due today.", report["reply_to_user"])
        self.assertIn("**Overdue**", report["reply_to_user"])
        self.assertEqual(report["reports"]["Overdue"][0]["uuid"], late)

    def test_rendered_deadline_and_full_overdue_retain_task_and_blocker_ids(self):
        blocker = self.add_task("Get signoff")
        late = self.add_task("Send contract", "due:yesterday", f"depends:{blocker}")
        due = self.add_task("Pay bill", "due:eod")
        for index in range(5):
            self.add_task(f"Older {index}", "due:today-7d")
        report = self.report("deadlines", "--render-report")
        self.assertEqual(report["reports"]["Due today"], [{"description": "Pay bill", "uuid": due}])
        self.assertIn("**Due today**", report["reply_to_user"])
        self.assertNotIn("aside_prefix", report)
        self.assertIn("due: ", report["reply_to_user"])
        self.assertIn("depends on: *Get signoff*", report["reply_to_user"])
        shown = len(report["reports"]["Overdue"])
        self.assertIn(shown, (2, 3))
        self.assertIn(f"- ... and {6 - shown} more", report["reply_to_user"])
        row = next(row for row in report["reports"]["Overdue"] if row["uuid"] == late)
        self.assertEqual(row["blocked_by_refs"], [{"uuid": blocker, "description": "Get signoff"}])
        full = self.report("agenda", "--reports", "overdue", "due", "--render-report")
        self.assertEqual(len(full["reports"]["Overdue"]), 6)
        self.assertNotIn("- ... and ", full["reply_to_user"])
        for uuid in (blocker, late, due):
            self.assertNotIn(uuid, full["reply_to_user"])
        detailed = self.report("deadlines", "--render-report", "--task-records")
        self.assertIn("due", detailed["reports"]["Due today"][0])
        self.assertEqual(detailed["reply_to_user"], report["reply_to_user"])

    def test_rendered_next_finish_and_weekly_include_recommendations_and_questions(self):
        blocker = self.add_task("Get signoff")
        blocked = self.add_task("Send contract", f"depends:{blocker}", "project:contract")
        self.run_command("task", blocked, "modify", "start:today-5d")
        active = self.add_task("Review draft", "project:contract")
        self.run_command("task", active, "modify", "start:today-2d")
        late = self.add_task("Pay bill", "due:yesterday")
        deferred = self.add_task("Call vendor", "wait:tomorrow")
        someday = self.add_task("Learn guitar", "+later")
        completed = self.add_task("Submit application", "project:application")
        self.run_command("task", completed, "done")
        Path(self.env["TASKSCOUT_LABELS"]).write_text(json.dumps({"projects": {"application": {
            "intention": "finite", "meaning": "Apply", "finish_condition": "Application submitted"
        }}}))
        next_report = self.report("next", "--render-report", "--wip-limit", "2")
        self.assertTrue(next_report["reply_to_user"].startswith("2 in progress (advisory limit: 2)."))
        self.assertIn("Finish *Review draft* first.", next_report["reply_to_user"])
        self.assertIn("1 overdue task.", next_report["reply_to_user"])
        self.assertEqual(next_report["work_in_progress"]["suggested_action"]["uuid"], active)
        self.assertIn(blocker, {row["uuid"] for row in next_report["tasks"]})
        finish = self.report("finish", "--render-report", "--wip-limit", "2")
        self.assertIn("in progress: 5 days", finish["reply_to_user"])
        self.assertIn("depends on: *Get signoff*", finish["reply_to_user"])
        self.assertEqual(finish["work_in_progress"]["tasks"][0]["uuid"], blocked)
        for i in range(2):
            uuid = self.add_task(f"Started {i}")
            self.run_command("task", uuid, "start")
        weekly = self.report("weekly", "--render-report", "--someday-tag", "later")
        self.assertIn("`application` — done when: Application submitted", weekly["reply_to_user"])
        self.assertIn("Is `application` finished, or still active?", weekly["reply_to_user"])
        self.assertNotIn(weekly["wip_limit_prompt"]["question"], weekly["reply_to_user"])
        self.assertEqual(weekly["reply_to_user"].split("\n\n---\n\n")[1].count("?"), 1)
        self.assertEqual(weekly["reply_to_user"].count("\n\n---\n\n"), 1)
        self.assertEqual(weekly["review"]["Deferred until"][0]["uuid"], deferred)
        self.assertEqual(weekly["review"]["Overdue"][0]["uuid"], late)
        self.assertEqual(weekly["review"]["Someday/Maybe"][0]["uuid"], someday)
        closeout = weekly["review"]["Finite projects to close out"][0]
        self.assertNotIn(closeout["event"], weekly["reply_to_user"])
        for uuid in (active, blocked, blocker, late, deferred, someday):
            self.assertNotIn(uuid, weekly["reply_to_user"])

    def test_finish_report_with_no_started_tasks(self):
        self.env.pop("TASKSCOUT_WIP_LIMIT", None)
        self.add_task("Ready to start")
        self.assertEqual(self.report("finish"), {
            "count": 0, "limit": None, "at_capacity": False, "tasks": [], "suggested_action": None,
        })
        self.assertNotIn("work_in_progress", self.report("next", "--summary"))

    def test_agenda_due_and_scheduled_sort_chronologically(self):
        from datetime import datetime, time, timezone
        from zoneinfo import ZoneInfo

        local = ZoneInfo("America/Boise")
        today = datetime.now(local).date()
        early_due = datetime.combine(today, time(23, 58), local).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        late_due = datetime.combine(today, time(23, 59), local).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        early_sched = datetime.combine(today, time(8, 0), local).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        late_sched = datetime.combine(today, time(14, 0), local).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.add_task("Scheduled late high", f"scheduled:{late_sched}", "priority:H")
        self.add_task("Scheduled early low", f"scheduled:{early_sched}", "priority:L")
        self.add_task("Scheduled early high", f"scheduled:{early_sched}", "priority:H")
        self.add_task("Due late high", f"due:{late_due}", "priority:H")
        self.add_task("Due early low", f"due:{early_due}", "priority:L")
        self.add_task("Due early high", f"due:{early_due}", "priority:H")
        agenda = self.report("agenda")
        self.assertEqual(agenda["Due today"], ["Due early high", "Due early low", "Due late high"])
        self.assertEqual(agenda["Scheduled today"], ["Scheduled early high", "Scheduled early low", "Scheduled late high"])

    def test_overdue_tie_breaks_by_urgency(self):
        from datetime import datetime, time, timezone
        from zoneinfo import ZoneInfo

        local = ZoneInfo("America/Boise")
        yesterday = datetime.now(local).date() - timedelta(days=1)
        due = datetime.combine(yesterday, time(12), local).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.add_task("Overdue low", f"due:{due}", "priority:L")
        self.add_task("Overdue high", f"due:{due}", "priority:H")
        agenda = self.report("agenda")
        self.assertEqual([row["description"] for row in agenda["Overdue"]["tasks"]], ["Overdue high", "Overdue low"])
        overdue = self.report("agenda", "--reports", "overdue")
        self.assertEqual(overdue["Overdue"], ["Overdue high", "Overdue low"])

    def test_scoped_projects_report_avoids_duplicate_open_export_and_shared_render_helpers(self):
        from unittest import mock
        import task_reports

        calls = []
        sample_rows = [
            {
                "uuid": "11111111-1111-4111-8111-111111111111",
                "description": "Active task",
                "project": "home",
                "status": "pending",
                "entry": "20261201T120000Z",
                "urgency": 4.0,
            },
            {
                "uuid": "22222222-2222-4222-8222-222222222222",
                "description": "Template task",
                "project": "home",
                "status": "recurring",
                "entry": "20261201T120000Z",
            },
            {
                "uuid": "33333333-3333-4333-8333-333333333333",
                "description": "Done task",
                "project": "home",
                "status": "completed",
                "entry": "20261120T120000Z",
            },
        ]

        def fake_export(executable, filters, *command):
            calls.append((filters, command))
            if command == ("export",):
                return sample_rows
            if command == ("+PENDING", "+READY", "export"):
                return [sample_rows[0]]
            return []

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            report = task_reports.projects_report(
                "task", ["project:home"], ZoneInfo("America/Boise"), date(2026, 12, 26),
            )
        self.assertEqual(report["count"], 1)
        self.assertEqual(report["projects"][0]["open_count"], 1)
        self.assertEqual(report["projects"][0]["completed_count"], 1)
        self.assertFalse(any(cmd[0] == task_reports.OPEN_FILTER for _, cmd in calls))
        self.assertFalse(any("+OVERDUE" in cmd for _, cmd in calls))

        # Intra-project dependencies already present in open_rows avoid a full-DB open export.
        calls.clear()
        intra_rows = [
            {
                "uuid": "11111111-1111-4111-8111-111111111111",
                "description": "Prereq task",
                "project": "home",
                "status": "pending",
                "entry": "20261201T120000Z",
                "urgency": 4.0,
            },
            {
                "uuid": "44444444-4444-4444-8444-444444444444",
                "description": "Blocked task",
                "project": "home",
                "status": "pending",
                "entry": "20261202T120000Z",
                "depends": ["11111111-1111-4111-8111-111111111111"],
                "urgency": 2.0,
            },
        ]

        def fake_intra_export(executable, filters, *command):
            calls.append((filters, command))
            if command == ("export",):
                return intra_rows
            if command == ("+PENDING", "+READY", "export"):
                return [intra_rows[0]]
            return []

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_intra_export):
            intra = task_reports.projects_report(
                "task", ["project:home"], ZoneInfo("America/Boise"), date(2026, 12, 26),
            )
        self.assertEqual((intra["projects"][0]["ready_count"], intra["projects"][0]["blocked_count"]), (1, 1))
        self.assertFalse(any(cmd[0] == task_reports.OPEN_FILTER for _, cmd in calls))

        # export_by_uuids batches deduplicated UUIDs in chunks of 50.
        uuid_calls = []
        uuids = [f"00000000-0000-4000-8000-{i:012d}" for i in range(52)] + [
            "00000000-0000-4000-8000-000000000001",
        ]

        def fake_uuid_export(executable, filters, *command):
            uuid_calls.append(filters)
            return [{"uuid": uuids[0]}] if len(uuid_calls) == 1 else []

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_uuid_export):
            batched = task_reports.export_by_uuids("task", uuids, "+PENDING")
        self.assertEqual(batched, [{"uuid": uuids[0]}])
        self.assertEqual(len(uuid_calls), 2)
        self.assertEqual(uuid_calls[0][:2], ["rc.context=none", "+PENDING"])
        self.assertEqual(sum(1 for tok in uuid_calls[0] if tok.startswith("uuid:")), 50)
        self.assertEqual(sum(1 for tok in uuid_calls[1] if tok.startswith("uuid:")), 2)

        bullets = []
        task_reports._append_more(bullets, 0)
        task_reports._append_more(bullets, 2)
        self.assertEqual(bullets, ["- ... and 2 more"])
        self.assertEqual(task_reports._scoped_project(["+PENDING", "project:home"]), "home")
        self.assertEqual(
            task_reports._project_meta({"meaning": " House  upkeep ", "intention": "perpetual", "finish_condition": "ignored"}),
            ("House upkeep", "perpetual", None),
        )
        self.assertEqual(
            task_reports._timing_fields({"entry": "2026-12-01T05:00:00-07:00"}, (("entry", "added"), ("due", "due"))),
            ["added: 2026-12-01 at 05:00"],
        )

    def test_scoped_projects_report_counts_cross_project_blockers(self):
        blocker = self.add_task("Buy hardware", "project:errands")
        done_blocker = self.add_task("Measure wall", "project:errands")
        subprocess.run(["task", done_blocker, "done"], env=self.env, check=True, capture_output=True, text=True)
        self.add_task("Mount shelf", "project:home", f"depends:{blocker}")
        self.add_task("Paint trim", "project:home", f"depends:{done_blocker}")

        report = self.report("projects", "--project", "home", "--render-report")
        self.assertEqual(report["count"], 1)
        home = report["projects"][0]
        self.assertEqual((home["open_count"], home["ready_count"], home["blocked_count"]), (2, 1, 1))
        self.assertIn("blocked", home["flags"])
        self.assertNotIn("no_next_action", home["flags"])
        self.assertIn("1 blocked · next: *Paint trim*", report["reply_to_user"])

    def test_deadline_report_reuses_dependency_titles_export(self):
        from unittest import mock
        import task_reports

        open_calls = []
        prereq_uuid = "11111111-1111-4111-8111-111111111111"
        late_row = {
            "uuid": "22222222-2222-4222-8222-222222222222",
            "description": "Late task",
            "due": "20261225T235959Z",
            "depends": [prereq_uuid],
        }
        due_row = {
            "uuid": "33333333-3333-4333-8333-333333333333",
            "description": "Today task",
            "due": "20261226T235959Z",
            "depends": [prereq_uuid],
        }
        prereq_row = {"uuid": prereq_uuid, "description": "Prerequisite task"}

        def fake_export(executable, filters, *command):
            if f"uuid:{prereq_uuid}" in filters:
                open_calls.append((filters, command))
                return [prereq_row]
            if command == (task_reports.OPEN_FILTER, "export"):
                raise AssertionError("unexpected full open export")
            if "+OVERDUE" in command:
                return [late_row]
            return [late_row, due_row]

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            report = task_reports.deadline_report(
                "task", [], ZoneInfo("America/Boise"), date(2026, 12, 26), 1,
            )
        self.assertEqual(open_calls, [
            (["rc.context=none", task_reports.OPEN_FILTER, "(", f"uuid:{prereq_uuid}", ")"], ("export",)),
        ])
        self.assertEqual(report["Overdue"]["tasks"][0]["blocked_by"], ["Prerequisite task"])
        self.assertEqual(report["Due today"][0]["blocked_by"], ["Prerequisite task"])

        open_calls.clear()

        def fake_export_with_pending_prereq(executable, filters, *command):
            if command == (task_reports.OPEN_FILTER, "export") or f"uuid:{prereq_uuid}" in filters:
                open_calls.append((filters, command))
                return [prereq_row]
            if "+OVERDUE" in command:
                return [late_row]
            return [prereq_row, late_row, due_row]

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export_with_pending_prereq):
            in_band = task_reports.deadline_report(
                "task", [], ZoneInfo("America/Boise"), date(2026, 12, 26), 1,
            )
        self.assertEqual(open_calls, [])
        self.assertEqual(in_band["Overdue"]["tasks"][0]["blocked_by"], ["Prerequisite task"])
        self.assertEqual(in_band["Due today"][0]["blocked_by"], ["Prerequisite task"])

    def test_project_closeouts_scopes_exports_to_finite_projects(self):
        from unittest import mock
        import task_reports

        Path(self.env["TASKSCOUT_LABELS"]).write_text(json.dumps({
            "projects": {
                "alpha": {"intention": "finite", "meaning": "Alpha", "finish_condition": "Shipped"},
                "beta": {"intention": "finite", "meaning": "Beta", "finish_condition": "Done"},
                "ongoing": {"intention": "perpetual", "meaning": "Forever"},
            },
        }), encoding="utf-8")
        export_calls = []

        def fake_export(executable, filters, *command):
            export_calls.append(filters)
            if "rc.context=none" not in filters:
                return [{"project": "alpha", "status": "completed", "uuid": "a" * 32, "end": "20261225T120000Z"}]
            return [{"project": "alpha", "status": "completed", "uuid": "a" * 32, "end": "20261225T120000Z"}]

        with mock.patch.dict(os.environ, {"TASKSCOUT_LABELS": self.env["TASKSCOUT_LABELS"]}), \
             mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            prompts = task_reports.project_closeouts("task", [], ZoneInfo("America/Boise"), date(2026, 12, 26))

        self.assertEqual(len(prompts), 1)
        self.assertEqual(prompts[0]["project"], "alpha")
        self.assertEqual(export_calls, [
            ["rc.hooks=off", "(", "project.is:alpha", "or", "project.is:beta", ")"],
            ["rc.hooks=off", "rc.context=none", "(", "project.is:alpha", ")"],
        ])

    def test_dependency_titles_scopes_single_shot_lookups_and_reuses_known_open_rows(self):
        from unittest import mock
        import task_reports

        local_prereq = "11111111-1111-4111-8111-111111111111"
        external_prereq = "22222222-2222-4222-8222-222222222222"
        task_uuid = "33333333-3333-4333-8333-333333333333"
        local_row = {
            "uuid": local_prereq,
            "description": "Local blocker",
            "status": "pending",
            "project": "home",
            "entry": "20261226T120000Z",
            "start": "20261226T120100Z",
            "urgency": 4.0,
        }
        blocked_row = {
            "uuid": task_uuid,
            "description": "Blocked task",
            "status": "pending",
            "project": "home",
            "entry": "20261226T120500Z",
            "start": "20261226T120600Z",
            "depends": [local_prereq, external_prereq],
            "urgency": 2.0,
        }
        external_row = {"uuid": external_prereq, "description": "External blocker", "status": "pending"}
        zone = ZoneInfo("America/Boise")
        now = datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc)

        # query_report reuses open rows already fetched by the query even when search filters them out,
        # and fetches only missing external blocker UUIDs instead of exporting the full open database.
        calls = []

        def fake_query_export(executable, filters, *command):
            calls.append((filters, command))
            if f"uuid:{external_prereq}" in filters:
                return [external_row]
            return [local_row, blocked_row]

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_query_export):
            queried = task_reports.query_report("task", "project:home", zone, 10, search="Blocked")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1][0], ["rc.context=none", task_reports.OPEN_FILTER, "(", f"uuid:{external_prereq}", ")"])
        self.assertEqual(queried["tasks"][0]["blocked_by"], ["Local blocker", "External blocker"])

        # recent_report reuses known open rows without exporting external blockers when all blockers are present.
        calls.clear()
        only_local = {**blocked_row, "depends": [local_prereq]}

        def fake_recent_export(executable, filters, *command):
            calls.append((filters, command))
            return [local_row, only_local]

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_recent_export):
            recent = task_reports.recent_report("task", [], zone, date(2026, 12, 26), 7, 10, search="Blocked")
        self.assertEqual(len(calls), 1)
        self.assertEqual(recent["sections"]["Started"][0]["blocked_by"], ["Local blocker"])

        # finish_report reuses active rows and scopes any non-active blocker lookup by UUID.
        calls.clear()

        def fake_finish_export(executable, filters, *command):
            calls.append((filters, command))
            if "+ACTIVE" in command:
                return [blocked_row]
            if f"uuid:{external_prereq}" in filters:
                return [external_row]
            if f"uuid:{local_prereq}" in filters:
                return [local_row]
            return []

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_finish_export):
            finished = task_reports.finish_report("task", [], [], [local_row, blocked_row], zone, now, None)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1][0], ["rc.context=none", task_reports.OPEN_FILTER, "(", f"uuid:{external_prereq}", ")"])
        self.assertEqual(finished["tasks"][1]["blocked_by"], ["Local blocker", "External blocker"])

    def test_closed_tasks_show_end_dates_in_query_and_ambiguous_inspect(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        completed_row = {
            "uuid": "10000000-0000-4000-8000-000000000001",
            "description": "Play chess",
            "status": "completed",
            "project": "rec",
            "entry": "20261224T170000Z",
            "end": "20261225T184700Z",
            "urgency": 0.0,
        }
        deleted_row = {
            "uuid": "10000000-0000-4000-8000-000000000002",
            "description": "Play chess",
            "status": "deleted",
            "project": "rec",
            "entry": "20261223T170000Z",
            "end": "20261224T161500Z",
            "urgency": 0.0,
        }

        def fake_export(executable, filters, *command):
            if "status:completed" in filters and "status:deleted" in filters:
                return [completed_row, deleted_row]
            if "status:completed" in filters:
                return [completed_row]
            if task_reports.OPEN_FILTER in command:
                return []
            return [completed_row, deleted_row]

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            queried = task_reports.query_report("task", "status:completed", zone, 10, include_records=True)
            rendered_query = task_reports.render_query(queried)
            inspected = task_reports.inspect_report("task", zone, title="Play chess", include_closed=True, include_records=True)
            rendered_inspect = task_reports.render_inspect(inspected)

        self.assertIn("completed: 2026-12-25 at 11:47", rendered_query["reply_to_user"])
        self.assertTrue(rendered_inspect["ambiguous"])
        self.assertIn("completed: 2026-12-25 at 11:47", rendered_inspect["reply_to_user"])
        self.assertIn("deleted: 2026-12-24 at 09:15", rendered_inspect["reply_to_user"])

    def test_recent_report_supports_date_range_and_validation(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        rows = [
            {
                "uuid": "20000000-0000-4000-8000-000000000001",
                "description": "Too early",
                "status": "completed",
                "entry": "20261218T170000Z",
                "end": "20261220T065959Z",  # 2026-12-19 23:59:59 -07:00
            },
            {
                "uuid": "20000000-0000-4000-8000-000000000002",
                "description": "Inside completed",
                "status": "completed",
                "entry": "20261220T180000Z",
                "end": "20261221T190000Z",  # 2026-12-21 12:00 -07:00
            },
            {
                "uuid": "20000000-0000-4000-8000-000000000003",
                "description": "Started later, added inside",
                "status": "pending",
                "entry": "20261224T170000Z",  # 2026-12-24 10:00 -07:00
                "start": "20261226T170000Z",  # 2026-12-26 10:00 -07:00
            },
        ]

        with mock.patch.object(task_reports, "export_rows", return_value=rows):
            bounded = task_reports.recent_report(
                "task", [], zone, date(2026, 12, 26), 7, 20,
                start_date="2026-12-20", end_date="2026-12-24",
            )
            rendered = task_reports.render_recent(bounded)
            single_empty = task_reports.render_recent(
                task_reports.recent_report(
                    "task", [], zone, date(2026, 12, 26), 7, 20,
                    start_date="2026-12-22", end_date="2026-12-22",
                )
            )
            range_empty = task_reports.render_recent(
                task_reports.recent_report(
                    "task", [], zone, date(2026, 12, 26), 7, 20,
                    start_date="2026-12-22", end_date="2026-12-23",
                )
            )
            end_only = task_reports.recent_report(
                "task", [], zone, date(2026, 12, 26), 3, 20, end_date="2026-12-21",
            )

        self.assertEqual(bounded["days"], 5)
        self.assertEqual(bounded["start_date"], "2026-12-20")
        self.assertEqual(bounded["end_date"], "2026-12-24")
        self.assertEqual(bounded["count"], 2)
        self.assertEqual([t["description"] for t in bounded["sections"]["Completed"]], ["Inside completed"])
        self.assertEqual([t["description"] for t in bounded["sections"]["Added"]], ["Started later, added inside"])
        self.assertEqual(rendered["start_date"], "2026-12-20")
        self.assertEqual(rendered["end_date"], "2026-12-24")
        self.assertEqual(single_empty["reply_to_user"], "No task activity on 2026-12-22.")
        self.assertEqual(range_empty["reply_to_user"], "No task activity between 2026-12-22 and 2026-12-23.")
        self.assertEqual(end_only["start_date"], "2026-12-19")
        self.assertEqual(end_only["end_date"], "2026-12-21")
        self.assertEqual(end_only["count"], 2)

        with self.assertRaises(ValueError):
            task_reports.recent_report("task", [], zone, date(2026, 12, 26), 7, 20, start_date="2026-12-25", end_date="2026-12-20")
        with self.assertRaises(ValueError):
            task_reports.recent_report("task", [], zone, date(2026, 12, 26), 7, 20, start_date="bad-date")

    def test_query_report_handles_empty_filter_and_sorts_closed_newest_first(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        open_row = {
            "uuid": "30000000-0000-4000-8000-000000000001",
            "description": "Open item",
            "status": "pending",
            "urgency": 4.0,
        }
        older_closed = {
            "uuid": "30000000-0000-4000-8000-000000000002",
            "description": "Alpha completed earlier",
            "status": "completed",
            "end": "20261224T170000Z",
            "urgency": 0.0,
        }
        newer_closed = {
            "uuid": "30000000-0000-4000-8000-000000000003",
            "description": "Zeta completed later",
            "status": "completed",
            "end": "20261226T170000Z",
            "urgency": 0.0,
        }
        exported_filters = []

        def fake_export(executable, filters, *command):
            exported_filters.append(filters)
            if "status:pending" in filters and "status:completed" in filters:
                return [open_row, older_closed, newer_closed]
            if "status:completed" in filters:
                return [older_closed, newer_closed]
            if "+PENDING" in filters:
                return [open_row]
            return []

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            blank = task_reports.query_report("task", "   ", zone, 10)
            closed_only = task_reports.query_report("task", "status:completed", zone, 10)
            mixed = task_reports.query_report("task", "( status:pending or status:completed )", zone, 10)

        self.assertEqual(blank["filter"], task_reports.OPEN_FILTER)
        self.assertEqual(exported_filters[0], ["rc.context=none", "(", "+PENDING", "or", "+WAITING", ")"])
        self.assertEqual(
            [item["description"] for item in closed_only["tasks"]],
            ["Zeta completed later", "Alpha completed earlier"],
        )
        self.assertEqual(
            [item["description"] for item in mixed["tasks"]],
            ["Open item", "Zeta completed later", "Alpha completed earlier"],
        )

    def test_query_report_renders_iterative_and_classic_recurrence(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        iterative_row = {
            "uuid": "40000000-0000-4000-8000-000000000001",
            "description": "Water Christmas tree",
            "status": "iterative",
            "project": "home",
            "iter": "FREQ=DAILY;UNTIL=20270104T065959Z",
            "iter_type": "chained",
            "due": "20261228T065959Z",
            "urgency": 8.0,
        }
        classic_row = {
            "uuid": "40000000-0000-4000-8000-000000000002",
            "description": "Pay rent",
            "status": "pending",
            "recur": "1mo",
            "due": "20270101T065959Z",
            "urgency": 6.0,
        }
        exported = []

        def fake_export(executable, filters, *command):
            exported.append(filters)
            return [iterative_row, classic_row]

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            compact_report = task_reports.query_report("task", "iter.any: or recur.any:", zone, 10)
            report = task_reports.query_report("task", "iter.any: or recur.any:", zone, 10, include_records=True)
            rendered_default = task_reports.render_query(compact_report, include_details=False)
            rendered_compact = task_reports.render_query(report, include_details=False)
            rendered_full = task_reports.render_query(report, include_details=True)

        self.assertEqual(
            exported[0],
            ["rc.context=none", "(", "+PENDING", "or", "+WAITING", ")", "(", "iter.any:", "or", "recur.any:", ")"],
        )
        expected_reply = "\n".join([
            "- Water Christmas tree — project: `home` · repeats: chained `FREQ=DAILY;UNTIL=2027-01-03 at 23:59:59` · due: 2026-12-27",
            "- Pay rent — repeats: `1mo` · due: 2026-12-31",
        ])
        self.assertEqual(rendered_default["reply_to_user"], expected_reply)
        self.assertEqual(rendered_compact["reply_to_user"], expected_reply)
        self.assertNotIn("iter", rendered_compact["tasks"][0])
        self.assertEqual(rendered_full["tasks"][0]["iter"], "FREQ=DAILY;UNTIL=2027-01-03 at 23:59:59")
        self.assertEqual(rendered_full["tasks"][1]["recur"], "1mo")

    def test_compact_reports_preserve_metadata_and_scheduled_dates_in_markdown(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        waiting_row = {
            "uuid": "50000000-0000-4000-8000-000000000001",
            "description": "Mail tax packet",
            "status": "waiting",
            "project": "finance",
            "tags": ["errands"],
            "priority": "H",
            "wait": "20261228T070000Z",
            "scheduled": "20261229T070000Z",
            "due": "20261231T065959Z",
            "entry": "20261226T170000Z",
            "urgency": 9.0,
        }
        ready_row = {
            "uuid": "50000000-0000-4000-8000-000000000002",
            "description": "Mail tax packet copy",
            "status": "pending",
            "project": "finance",
            "scheduled": "20261227T070000Z",
            "entry": "20261226T180000Z",
            "urgency": 5.0,
        }

        def fake_export(executable, filters, *command):
            if "+READY" in command:
                return [ready_row]
            if "+OVERDUE" in command:
                return []
            return [waiting_row, ready_row]

        with (
            mock.patch.object(task_reports, "export_rows", side_effect=fake_export),
            mock.patch.object(task_reports, "read_glossary", return_value={"projects": {}}),
        ):
            queried = task_reports.render_query(task_reports.query_report("task", "project:finance", zone, 10))
            recent = task_reports.render_recent(task_reports.recent_report("task", [], zone, date(2026, 12, 26), 7, 10))
            proj = task_reports.render_projects(task_reports.projects_report("task", ["project:finance"], zone, date(2026, 12, 26)))
            ambiguous = task_reports.render_inspect(task_reports.inspect_report("task", zone, title="Mail tax packet"))

        self.assertEqual(
            queried["reply_to_user"].splitlines()[0],
            "- Mail tax packet — status: waiting · project: `finance` · tags: `+errands` · priority: H · wait: 2026-12-28 · scheduled: 2026-12-29 · due: 2026-12-30",
        )
        self.assertEqual(queried["tasks"][0], {"description": "Mail tax packet"})
        self.assertIn("project: `finance` · tags: `+errands` · priority: H", recent["reply_to_user"])
        self.assertIn("next: *Mail tax packet copy* (scheduled: 2026-12-27)", proj["reply_to_user"])
        self.assertIn("status: waiting · project: `finance` · tags: `+errands` · priority: H · wait: 2026-12-28 · scheduled: 2026-12-29 · due: 2026-12-30", ambiguous["reply_to_user"])

    def test_pending_future_wait_and_ambiguous_recurrence_render_consistently(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        deferred_recurring = {
            "uuid": "50000000-0000-4000-8000-000000000011",
            "description": "Water plants",
            "status": "pending",
            "project": "home",
            "wait": "20990101T070000Z",
            "due": "20990102T065959Z",
            "iter": "P3D",
            "iter_type": "chained",
            "entry": "20261226T170000Z",
            "urgency": 4.0,
        }
        expired_wait_task = {
            "uuid": "50000000-0000-4000-8000-000000000012",
            "description": "Water plants outdoor",
            "status": "pending",
            "project": "home",
            "wait": "20200101T070000Z",
            "entry": "20261226T170000Z",
            "urgency": 2.0,
        }

        with (
            mock.patch.object(task_reports, "export_rows", return_value=[deferred_recurring, expired_wait_task]),
            mock.patch.object(task_reports, "read_glossary", return_value={"projects": {}}),
        ):
            queried = task_reports.render_query(task_reports.query_report("task", "project:home", zone, 10))
            ambiguous_inspect = task_reports.render_inspect(task_reports.inspect_report("task", zone, title="Water plants"))
            ambiguous_deps = task_reports.render_dependencies(task_reports.dependencies_report("task", zone, title="Water plants"))

        query_lines = queried["reply_to_user"].splitlines()
        self.assertEqual(
            query_lines[0],
            "- Water plants — status: waiting · project: `home` · repeats: chained `P3D` · wait: 2099-01-01 · due: 2099-01-01",
        )
        self.assertEqual(
            query_lines[1],
            "- Water plants outdoor — project: `home` · wait: 2020-01-01",
        )
        for report in (ambiguous_inspect, ambiguous_deps):
            self.assertIn(query_lines[0], report["reply_to_user"])
            self.assertIn(query_lines[1], report["reply_to_user"])

    def test_recent_report_filters_by_event_type_and_isolates_limit(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        rows = [
            {
                "uuid": "21000000-0000-4000-8000-000000000001",
                "description": "Earlier finished task",
                "status": "completed",
                "entry": "20261220T170000Z",
                "end": "20261222T180000Z",
            },
            {
                "uuid": "21000000-0000-4000-8000-000000000002",
                "description": "Newer added task",
                "status": "pending",
                "entry": "20261226T170000Z",
            },
            {
                "uuid": "21000000-0000-4000-8000-000000000003",
                "description": "Active started task",
                "status": "pending",
                "entry": "20261221T170000Z",
                "start": "20261225T170000Z",
            },
        ]
        seen_commands = []

        def fake_export(executable, filters, *command):
            seen_commands.append(command)
            if "status:completed" in command:
                return [rows[0]]
            if "status:deleted" in command:
                return []
            return rows

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            completed = task_reports.render_recent(
                task_reports.recent_report("task", [], zone, date(2026, 12, 26), 7, 1, event="Completed")
            )
            started = task_reports.recent_report("task", [], zone, date(2026, 12, 26), 7, 5, event="started")
            added = task_reports.recent_report("task", [], zone, date(2026, 12, 26), 7, 5, event="added")
            empty_deleted = task_reports.render_recent(
                task_reports.recent_report("task", [], zone, date(2026, 12, 26), 7, 5, event="deleted")
            )
            single_deleted = task_reports.render_recent(
                task_reports.recent_report(
                    "task", [], zone, date(2026, 12, 26), 7, 5,
                    start_date="2026-12-22", end_date="2026-12-22", event="deleted",
                )
            )
            range_deleted = task_reports.render_recent(
                task_reports.recent_report(
                    "task", [], zone, date(2026, 12, 26), 7, 5,
                    start_date="2026-12-22", end_date="2026-12-23", event="deleted",
                )
            )

        self.assertIn("status:completed", seen_commands[0])
        self.assertEqual(completed["event"], "completed")
        self.assertEqual(completed["count"], 1)
        self.assertEqual([t["description"] for t in completed["activity"]["Completed"]], ["Earlier finished task"])
        self.assertEqual([t["description"] for t in started["sections"]["Started"]], ["Active started task"])
        self.assertEqual(
            [t["description"] for t in added["sections"]["Added"]],
            ["Newer added task", "Active started task", "Earlier finished task"],
        )
        self.assertEqual(empty_deleted["event"], "deleted")
        self.assertEqual(empty_deleted["reply_to_user"], "No recent deleted tasks.")
        self.assertEqual(single_deleted["reply_to_user"], "No deleted tasks on 2026-12-22.")
        self.assertEqual(range_deleted["reply_to_user"], "No deleted tasks between 2026-12-22 and 2026-12-23.")

        with self.assertRaises(ValueError):
            task_reports.recent_report("task", [], zone, date(2026, 12, 26), 7, 5, event="bogus")

    def test_recent_report_event_updated_finds_tasks_added_and_edited_in_window(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        rows = [
            {
                "uuid": "21000000-0000-4000-8000-000000000011",
                "description": "Added only today",
                "status": "pending",
                "entry": "20261226T170000Z",
                "modified": "20261226T170000Z",
            },
            {
                "uuid": "21000000-0000-4000-8000-000000000012",
                "description": "Added then updated in window",
                "status": "pending",
                "entry": "20261222T170000Z",
                "modified": "20261226T180000Z",
            },
            {
                "uuid": "21000000-0000-4000-8000-000000000013",
                "description": "Completed after edit",
                "status": "completed",
                "entry": "20261221T170000Z",
                "modified": "20261226T190000Z",
                "end": "20261226T190000Z",
            },
        ]
        seen = []

        def fake_export(executable, filters, *command):
            seen.append(command)
            return [r for r in rows if r["status"] in ("pending", "waiting")]

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            updated = task_reports.render_recent(
                task_reports.recent_report("task", [], zone, date(2026, 12, 26), 7, 10, event="updated")
            )

        self.assertIn("+PENDING", seen[0])
        self.assertEqual(updated["event"], "updated")
        self.assertEqual(
            [t["description"] for t in updated["activity"]["Updated"]],
            ["Added then updated in window"],
        )

    def test_run_task_strips_rc_chatter_and_exports_open_rows_sorted(self):
        import subprocess
        from unittest import mock
        import task_reports

        failed = subprocess.CompletedProcess(
            ["task", "export"],
            2,
            stdout="",
            stderr="Configuration override rc.json.array=on\nConfiguration override rc.context=none\nInvalid filter syntax.\n",
        )
        with mock.patch.object(task_reports.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(RuntimeError, r"^Taskwarrior export failed \(2\)\. Invalid filter syntax\.$"):
                task_reports.run_task("task", "rc.json.array=on", "rc.context=none", "export")

        low = {"uuid": "21000000-0000-4000-8000-000000000021", "description": "Later", "urgency": 1.0}
        high = {"uuid": "21000000-0000-4000-8000-000000000022", "description": "First", "urgency": 5.0}
        with mock.patch.object(task_reports, "export_rows", return_value=[low, high]) as mocked_export:
            ordered = task_reports._export_open_rows_sorted("task")
        mocked_export.assert_called_once_with("task", ["rc.context=none"], task_reports.OPEN_FILTER, "export")
        self.assertEqual([r["description"] for r in ordered], ["First", "Later"])

    def test_dependencies_report_scopes_external_lookups_and_render_inspect_compacts(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        u_clean = "21000000-0000-4000-8000-000000000031"
        u_orphan = "21000000-0000-4000-8000-000000000032"
        u_missing = "21000000-0000-4000-8000-000000000033"
        u_closed = "21000000-0000-4000-8000-000000000034"
        open_rows = [
            {"uuid": u_clean, "description": "Clean task", "project": "clean", "status": "pending"},
            {"uuid": u_orphan, "description": "Orphan task", "project": "home", "status": "pending", "depends": [u_missing]},
        ]
        closed_row = {"uuid": u_closed, "description": "Closed task", "status": "completed", "end": "20261225T180000Z"}

        def fake_export(executable, filters, *command):
            if command == (task_reports.OPEN_FILTER, "export"):
                return open_rows
            if filters == ["rc.context=none", f"uuid:{u_closed}"]:
                return [closed_row]
            raise AssertionError(f"Unexpected export: {filters} {command}")

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            missing = task_reports.dependencies_report("task", zone, title="No such task")
            closed = task_reports.dependencies_report("task", zone, target_uuid=u_closed)
            single = task_reports.dependencies_report("task", zone, target_uuid=u_clean)
            scoped = task_reports.dependencies_report("task", zone, project="clean")

        self.assertFalse(missing["found"])
        self.assertFalse(closed["task"]["open"])
        self.assertEqual(single["dangling"], [])
        self.assertEqual(scoped["dangling"], [])

        with mock.patch.object(
            task_reports, "export_rows",
            side_effect=[open_rows, [{"uuid": u_missing, "description": "Gone", "status": "deleted"}]],
        ):
            orphan = task_reports.dependencies_report("task", zone, target_uuid=u_orphan)
        self.assertEqual(len(orphan["dangling"]), 1)
        self.assertEqual(orphan["dangling"][0]["reason"], "deleted")

        inspected = task_reports.render_inspect({
            "found": True,
            "task": {"uuid": u_clean, "description": "Clean task", "status": "pending", "project": "clean", "urgency": 1.0},
        })
        self.assertEqual(set(inspected["task"]), {"uuid", "description", "status"})
        detailed = task_reports.render_inspect({
            "found": True,
            "task": {"uuid": u_clean, "description": "Clean task", "status": "pending", "project": "clean", "urgency": 1.0},
        }, include_details=True)
        self.assertIn("project", detailed["task"])

    def test_recent_report_event_added_and_started_scope_exports_and_include_later_progressed_tasks(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        rows = [
            {
                "uuid": "21000000-0000-4000-8000-000000000041",
                "description": "Added and started today",
                "status": "pending",
                "entry": "20261226T160000Z",
                "start": "20261226T170000Z",
            },
            {
                "uuid": "21000000-0000-4000-8000-000000000042",
                "description": "Added and completed today",
                "status": "completed",
                "entry": "20261226T150000Z",
                "start": "20261226T153000Z",
                "end": "20261226T180000Z",
            },
        ]
        seen = []

        def fake_export(executable, filters, *command):
            seen.append(command)
            return rows

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            added = task_reports.render_recent(
                task_reports.recent_report("task", [], zone, date(2026, 12, 26), 1, 10, event="added")
            )
            started = task_reports.render_recent(
                task_reports.recent_report("task", [], zone, date(2026, 12, 26), 1, 10, event="started")
            )

        self.assertEqual(seen, [
            ("entry.after:2026-12-25", "export"),
            ("start.after:2026-12-25", "export"),
        ])
        self.assertEqual(
            [t["description"] for t in added["activity"]["Added"]],
            ["Added and started today", "Added and completed today"],
        )
        self.assertEqual(
            [t["description"] for t in started["activity"]["Started"]],
            ["Added and started today", "Added and completed today"],
        )
        self.assertIn("Added and completed today — status: completed · added:", added["reply_to_user"])
        self.assertIn("Added and completed today — status: completed · started:", started["reply_to_user"])

    def test_deadline_report_scopes_exports_and_read_reports_validates_before_sync(self):
        from types import SimpleNamespace
        from unittest import mock
        import task_reports

        export_calls = []

        def fake_export(executable, filters, *command):
            export_calls.append(command)
            return []

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            task_reports.deadline_report("task", [], ZoneInfo("America/Boise"), date(2026, 12, 26), 7)

        self.assertEqual(export_calls, [
            ("+PENDING", "-WAITING", "due.any:", "due.before:2027-01-04", "export"),
        ])

        bad_query = SimpleNamespace(
            mode="query", filter="limit:5", project=None, tag=[], no_sync=False,
            limit=20, task_records=False, search="",
        )
        bad_labels = SimpleNamespace(
            mode="labels", filter="rc.hooks=off", kind="both", project=None, tag=[], no_sync=False,
        )
        bad_recent = SimpleNamespace(
            mode="recent", project=None, tag=[], no_sync=False,
            days=7, start=date(2026, 12, 30), end=date(2026, 12, 20), event="",
        )
        with mock.patch.object(task_reports, "sync_before_report", side_effect=AssertionError("unexpected sync")):
            with self.assertRaisesRegex(ValueError, "Unsupported filter term"):
                task_reports.read_reports("task", bad_query)
            with self.assertRaisesRegex(ValueError, "Unsupported filter term"):
                task_reports.read_reports("task", bad_labels)
            with self.assertRaisesRegex(ValueError, "start_date must be on or before end_date"):
                task_reports.read_reports("task", bad_recent)

    def test_inspect_report_scopes_exports_when_uuid_provided(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        u_prereq = "31000000-0000-4000-8000-000000000001"
        u_target = "31000000-0000-4000-8000-000000000002"
        u_unlock = "31000000-0000-4000-8000-000000000003"
        u_closed = "31000000-0000-4000-8000-000000000004"
        u_missing = "31000000-0000-4000-8000-000000000005"
        rows_by_uuid = {
            u_prereq: {"uuid": u_prereq, "description": "Buy stamps", "status": "pending"},
            u_target: {"uuid": u_target, "description": "Mail card", "status": "pending", "depends": [u_prereq]},
            u_unlock: {"uuid": u_unlock, "description": "Confirm receipt", "status": "pending", "depends": [u_target]},
            u_closed: {"uuid": u_closed, "description": "Old task", "status": "completed", "end": "20261225T170000Z"},
        }
        calls = []

        def fake_export(executable, filters, *command):
            calls.append((tuple(filters), command))
            for token in filters:
                if token.startswith("uuid:"):
                    row = rows_by_uuid.get(token.split(":", 1)[1])
                    return [row] if row else []
                if token == f"depends.contains:{u_target}":
                    return [rows_by_uuid[u_unlock]]
            return [rows_by_uuid[u_prereq]]

        with (
            mock.patch.object(task_reports, "_export_open_rows_sorted", side_effect=AssertionError("unexpected open scan")),
            mock.patch.object(task_reports, "export_rows", side_effect=fake_export),
        ):
            open_res = task_reports.render_inspect(task_reports.inspect_report("task", zone, target_uuid=u_target))
            closed_res = task_reports.render_inspect(task_reports.inspect_report("task", zone, target_uuid=u_closed))
            missing_res = task_reports.render_inspect(task_reports.inspect_report("task", zone, target_uuid=u_missing))

        self.assertTrue(open_res["found"])
        self.assertEqual(open_res["task"]["blocked_by"], ["Buy stamps"])
        self.assertEqual(open_res["task"]["unlocks"], ["Confirm receipt"])
        self.assertTrue(closed_res["found"])
        self.assertFalse(missing_res["found"])
        self.assertEqual(calls, [
            (("rc.context=none", f"uuid:{u_target}"), ("export",)),
            (("rc.context=none", task_reports.OPEN_FILTER, "(", f"uuid:{u_prereq}", ")"), ("export",)),
            (("rc.context=none", task_reports.OPEN_FILTER, f"depends.contains:{u_target}"), ("export",)),
            (("rc.context=none", f"uuid:{u_closed}"), ("export",)),
            (("rc.context=none", f"uuid:{u_missing}"), ("export",)),
        ])

    def test_weekly_review_and_projects_skip_impossible_overdue_and_ready_exports(self):
        from types import SimpleNamespace
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        open_rows = [
            {
                "uuid": "41000000-0000-4000-8000-000000000001",
                "description": "Deferred task with due",
                "status": "waiting",
                "project": "alpha",
                "wait": "20261230T070000Z",
                "due": "20261228T065959Z",
            },
            {
                "uuid": "41000000-0000-4000-8000-000000000002",
                "description": "Unassigned task without due",
                "status": "pending",
            },
            {
                "uuid": "41000000-0000-4000-8000-000000000003",
                "description": "Waiting-for project task",
                "status": "pending",
                "project": "beta",
                "tags": ["delegated"],
            },
        ]
        weekly_calls = []
        project_calls = []

        def fake_weekly_export(executable, filters, *command):
            weekly_calls.append(command)
            return open_rows if command == (task_reports.OPEN_FILTER, "export") else []

        args = SimpleNamespace(waiting_for_tag="delegated", someday_tag=None, task_records=False)
        with (
            mock.patch.object(task_reports, "export_rows", side_effect=fake_weekly_export),
            mock.patch.object(task_reports, "project_closeouts", return_value=[]),
        ):
            review = task_reports.weekly_review("task", [], args, zone, date(2026, 12, 27), None)

        self.assertEqual(weekly_calls, [(task_reports.OPEN_FILTER, "export")])
        self.assertEqual(review["Overdue"], [])
        self.assertEqual(review["Projects without an available next action"], ["alpha", "beta"])

        def fake_projects_export(executable, filters, *command):
            project_calls.append(command)
            if command == (task_reports.OPEN_FILTER, "export"):
                return open_rows
            return [open_rows[1], open_rows[2]]

        with (
            mock.patch.object(task_reports, "export_rows", side_effect=fake_projects_export),
            mock.patch.object(task_reports, "read_glossary", return_value={}),
        ):
            projects = task_reports.projects_report("task", [], zone, date(2026, 12, 27))

        self.assertEqual(project_calls, [
            (task_reports.OPEN_FILTER, "export"),
            ("+PENDING", "+READY", "export"),
        ])
        self.assertEqual(projects["count"], 2)

        waiting_only_calls = []

        def fake_waiting_projects_export(executable, filters, *command):
            waiting_only_calls.append(command)
            return [open_rows[0]]

        with (
            mock.patch.object(task_reports, "export_rows", side_effect=fake_waiting_projects_export),
            mock.patch.object(task_reports, "read_glossary", return_value={}),
        ):
            waiting_projects = task_reports.projects_report("task", [], zone, date(2026, 12, 27))

        self.assertEqual(waiting_only_calls, [(task_reports.OPEN_FILTER, "export")])
        self.assertEqual(waiting_projects["projects"][0]["waiting_count"], 1)

        scoped_calls = []
        done_dep = "41000000-0000-4000-8000-000000000010"
        waiting_dep = "41000000-0000-4000-8000-000000000011"
        scoped_rows = [
            {
                "uuid": "41000000-0000-4000-8000-000000000012",
                "description": "Ready task with closed dep",
                "status": "pending",
                "project": "alpha",
                "depends": [done_dep],
            },
            {
                "uuid": "41000000-0000-4000-8000-000000000013",
                "description": "Waiting task with dep",
                "status": "waiting",
                "project": "alpha",
                "wait": "20261230T070000Z",
                "depends": [waiting_dep],
            },
        ]

        def fake_scoped_projects_export(executable, filters, *command):
            scoped_calls.append((filters, command))
            if "-DELETED" in filters:
                return scoped_rows
            if "+READY" in command:
                return [scoped_rows[0]]
            raise AssertionError(f"unexpected export: {filters} {command}")

        with (
            mock.patch.object(task_reports, "export_rows", side_effect=fake_scoped_projects_export),
            mock.patch.object(task_reports, "read_glossary", return_value={}),
        ):
            scoped = task_reports.projects_report("task", ["project:alpha"], zone, date(2026, 12, 27))

        self.assertEqual(scoped_calls, [
            (["rc.context=none", "project:alpha", "-DELETED"], ("export",)),
            (["rc.context=none", "project:alpha"], ("+PENDING", "+READY", "export")),
        ])
        self.assertEqual(scoped["projects"][0]["blocked_count"], 0)

    def test_agenda_scopes_and_reuses_dependency_title_lookups(self):
        from types import SimpleNamespace
        from unittest import mock
        import task_reports

        ext_uuid = "11111111-1111-4111-8111-111111111111"
        closed_uuid = "22222222-2222-4222-8222-222222222222"
        late_uuid = "33333333-3333-4333-8333-333333333333"
        due_uuid = "44444444-4444-4444-8444-444444444444"
        late_row = {
            "uuid": late_uuid,
            "description": "Late task",
            "status": "pending",
            "due": "20261226T235959Z",
            "depends": [ext_uuid, closed_uuid],
        }
        due_row = {
            "uuid": due_uuid,
            "description": "Due today task",
            "status": "pending",
            "due": "20261227T235959Z",
            "depends": [late_uuid, ext_uuid, closed_uuid],
        }
        ext_row = {"uuid": ext_uuid, "description": "External prereq", "status": "pending"}
        dep_lookups = []

        def fake_agenda_export(executable, filters, *command):
            if "rc.context=none" in filters and task_reports.OPEN_FILTER in filters:
                dep_lookups.append(filters)
                if command == ("export",) and "(" not in filters:
                    raise AssertionError("unexpected full open export")
                return [ext_row]
            if "+OVERDUE" in command:
                return [late_row]
            if "+TODAY" in command:
                return [due_row]
            return []

        args = SimpleNamespace(
            project=None, tag=[], mode="agenda", no_sync=True, reports=None,
            task_records=True, limit=3, waiting_for_tag=None, someday_tag=None,
            wip_limit=None, filter=None, search="",
        )
        with (
            mock.patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}),
            mock.patch.object(task_reports, "export_rows", side_effect=fake_agenda_export),
        ):
            agenda = task_reports.read_reports("task", args)

        self.assertEqual(dep_lookups, [[
            "rc.context=none", task_reports.OPEN_FILTER, "(",
            f"uuid:{ext_uuid}", "or", f"uuid:{closed_uuid}", ")",
        ]])
        self.assertEqual(agenda["Overdue"]["tasks"][0]["blocked_by"], ["External prereq"])
        self.assertEqual(agenda["Due today"][0]["blocked_by"], ["Late task", "External prereq"])

        today_ymd = datetime.now(ZoneInfo("America/Boise")).date().strftime("%Y%m%d")
        hidden_late_dep = "55555555-5555-4555-8555-555555555555"
        newer_late_rows = [
            {
                "uuid": f"66666666-6666-4666-8666-00000000000{i}",
                "description": f"Newer late {i}",
                "status": "pending",
                "due": f"{today_ymd}T1{i}0000Z",
            }
            for i in range(1, 5)
        ]
        hidden_late_row = {
            "uuid": "66666666-6666-4666-8666-666666666666",
            "description": "Hidden overdue also due today",
            "status": "pending",
            "due": f"{today_ymd}T070000Z",
            "depends": [hidden_late_dep],
        }
        due_row_plain = {
            "uuid": due_uuid,
            "description": "Due today task",
            "status": "pending",
            "due": f"{today_ymd}T235959Z",
            "depends": [ext_uuid, closed_uuid],
        }
        dep_lookups.clear()

        def fake_overlap_agenda_export(executable, filters, *command):
            if "rc.context=none" in filters and task_reports.OPEN_FILTER in filters:
                dep_lookups.append(filters)
                return [ext_row]
            if "+OVERDUE" in command:
                return [late_row, *newer_late_rows, hidden_late_row]
            if "+TODAY" in command:
                return [hidden_late_row, due_row_plain]
            return []

        with (
            mock.patch.dict(os.environ, {"TASKSCOUT_TIMEZONE": "America/Boise"}),
            mock.patch.object(task_reports, "export_rows", side_effect=fake_overlap_agenda_export),
        ):
            overlap_agenda = task_reports.read_reports("task", args)

        self.assertEqual(dep_lookups, [[
            "rc.context=none", task_reports.OPEN_FILTER, "(",
            f"uuid:{ext_uuid}", "or", f"uuid:{closed_uuid}", ")",
        ]])
        self.assertEqual(overlap_agenda["Due today"][0]["blocked_by"], ["External prereq"])

    def test_inspect_report_by_title_resolves_urgency_ordered_unlocks_and_closed(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        u_target = "71000000-0000-4000-8000-000000000001"
        u_low = "71000000-0000-4000-8000-000000000002"
        u_high = "71000000-0000-4000-8000-000000000003"
        u_closed = "71000000-0000-4000-8000-000000000004"
        open_rows = [
            {"uuid": u_target, "description": "Buy stamps", "status": "pending", "urgency": 5.0},
            {"uuid": u_low, "description": "Send low", "status": "pending", "urgency": 1.0, "depends": [u_target]},
            {"uuid": u_high, "description": "Send high", "status": "pending", "urgency": 9.0, "depends": [u_target]},
        ]
        closed_rows = [
            {"uuid": u_closed, "description": "Archived receipt", "status": "completed", "end": "20261226T170000Z"},
        ]

        def fake_export(executable, filters, *command):
            if task_reports.OPEN_FILTER in command:
                return list(open_rows)
            return list(closed_rows)

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            found = task_reports.inspect_report("task", zone, title="Buy stamps")
            closed = task_reports.inspect_report("task", zone, title="Archived receipt", include_closed=True)
            missing = task_reports.inspect_report("task", zone, title="Nonexistent")

        self.assertEqual(found["task"]["unlocks"], ["Send high", "Send low"])
        self.assertTrue(closed["found"])
        self.assertNotIn("unlocks", closed["task"])
        self.assertFalse(missing["found"])

    def test_waiting_iterative_and_pending_tasks_render_waiting_with_records(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        deferred_iterative = {
            "uuid": "72000000-0000-4000-8000-000000000001",
            "description": "Water plants",
            "status": "iterative",
            "project": "home",
            "wait": "20990101T070000Z",
            "due": "20990102T065959Z",
            "iter": "P3D",
            "iter_type": "chained",
            "entry": "20261226T170000Z",
            "urgency": 4.0,
        }
        active_iterative = {
            "uuid": "72000000-0000-4000-8000-000000000002",
            "description": "Water plants outdoor",
            "status": "iterative",
            "project": "home",
            "wait": "20200101T070000Z",
            "iter": "P1W",
            "iter_type": "fixed",
            "entry": "20261226T170000Z",
            "urgency": 2.0,
        }
        unassigned_waiting = {
            "uuid": "72000000-0000-4000-8000-000000000003",
            "description": "Renew passport",
            "status": "pending",
            "wait": "20990101T070000Z",
            "entry": "20261226T170000Z",
            "urgency": 1.0,
        }
        with (
            mock.patch.object(task_reports, "export_rows", return_value=[deferred_iterative, active_iterative, unassigned_waiting]),
            mock.patch.object(task_reports, "read_glossary", return_value={"projects": {}}),
        ):
            queried_records = task_reports.query_report("task", "project:home", zone, 10, include_records=True)
            rendered_query = task_reports.render_query(queried_records, include_details=True)
            compact_query = task_reports.render_query(queried_records, include_details=False)
            ambiguous_inspect = task_reports.render_inspect(
                task_reports.inspect_report("task", zone, title="Water plants", include_records=True),
            )
            hygiene = task_reports.render_hygiene(
                task_reports.hygiene_report("task", [], zone, date(2026, 12, 27), include_records=True),
            )

        self.assertEqual(queried_records["tasks"][0]["status"], "iterative")
        self.assertTrue(queried_records["tasks"][0]["waiting"])
        self.assertNotIn("waiting", queried_records["tasks"][1])
        self.assertTrue(rendered_query["tasks"][0]["waiting"])
        self.assertNotIn("waiting", compact_query["tasks"][0])
        expected_line = (
            "- Water plants — status: waiting · project: `home` · repeats: chained `P3D` "
            "· wait: 2099-01-01 · due: 2099-01-01"
        )
        self.assertEqual(compact_query["reply_to_user"].splitlines()[0], expected_line)
        self.assertNotIn("status: waiting", compact_query["reply_to_user"].splitlines()[1])
        self.assertIn(expected_line, ambiguous_inspect["reply_to_user"])
        self.assertIn("- Renew passport — status: waiting · wait: 2099-01-01", hygiene["reply_to_user"])

    def test_export_by_field_rejects_malformed_uuid_and_project_values(self):
        import task_reports
        import write_task

        with self.assertRaises(ValueError):
            task_reports.export_by_uuids("task", ["not-a-uuid"])
        with self.assertRaises(ValueError):
            task_reports._export_by_field("task", "project.is", ["bad project"])
        with self.assertRaises(ValueError):
            task_reports._export_by_field("task", "description.contains", ["anything"])
        with self.assertRaises(ValueError):
            write_task._uuid_or_filter(["not-a-uuid"])

    def test_query_report_groups_by_readiness(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        prereq = {
            "uuid": "60000000-0000-4000-8000-000000000001",
            "description": "Buy primer",
            "status": "pending",
            "project": "home",
            "urgency": 5.0,
        }
        ready_low = {
            "uuid": "60000000-0000-4000-8000-000000000002",
            "description": "Sweep porch",
            "status": "pending",
            "project": "home",
            "urgency": 2.0,
        }
        blocked_task = {
            "uuid": "60000000-0000-4000-8000-000000000003",
            "description": "Paint trim",
            "status": "pending",
            "project": "home",
            "depends": [prereq["uuid"]],
            "urgency": 7.0,
        }
        waiting_task = {
            "uuid": "60000000-0000-4000-8000-000000000004",
            "description": "Inspect paint",
            "status": "waiting",
            "project": "home",
            "wait": "20990105T070000Z",
            "urgency": 1.0,
        }
        scheduled_task = {
            "uuid": "60000000-0000-4000-8000-000000000005",
            "description": "Seal deck",
            "status": "pending",
            "project": "home",
            "scheduled": "20990110T160000Z",
            "urgency": 3.0,
        }
        all_rows = [ready_low, blocked_task, waiting_task, scheduled_task, prereq]

        def fake_export(executable, filters, *command):
            if "+READY" in command or "+READY" in filters:
                return [prereq, ready_low]
            return all_rows

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            report = task_reports.query_report(
                "task", "project:home", zone, limit=1, include_records=True, group_by="readiness",
            )
            rendered = task_reports.render_query(report, include_details=False)
            full_report = task_reports.query_report(
                "task", "project:home", zone, limit=10, include_records=True, group_by="readiness",
            )
            rendered_full = task_reports.render_query(full_report, include_details=True)

        self.assertEqual(report["count"], 5)
        self.assertEqual(report["groups"]["ready"]["count"], 2)
        self.assertEqual([item["description"] for item in rendered["groups"]["ready"]["tasks"]], ["Buy primer"])
        self.assertEqual([item["description"] for item in rendered_full["groups"]["ready"]["tasks"]], ["Buy primer", "Sweep porch"])
        self.assertEqual(rendered_full["groups"]["blocked"]["tasks"][0]["blocked_by"], ["Buy primer"])
        self.assertEqual(rendered_full["groups"]["waiting"]["tasks"][0]["description"], "Inspect paint")
        self.assertEqual(rendered_full["groups"]["scheduled_later"]["tasks"][0]["description"], "Seal deck")
        self.assertIn("**Ready**\n\n- Buy primer — project: `home`\n- ... and 1 more", rendered["reply_to_user"])
        self.assertIn("**Blocked**\n\n- Paint trim — project: `home` · depends on: *Buy primer*", rendered["reply_to_user"])
        self.assertIn("**Waiting**\n\n- Inspect paint — status: waiting · project: `home` · wait: 2099-01-05", rendered["reply_to_user"])
        self.assertIn("**Scheduled later**\n\n- Seal deck — project: `home` · scheduled: 2099-01-10 at 09:00", rendered["reply_to_user"])

        with mock.patch.object(task_reports, "export_rows", return_value=[]):
            empty = task_reports.render_query(
                task_reports.query_report("task", "project:none", zone, 10, group_by="readiness"),
            )
        self.assertEqual(empty["reply_to_user"], "No matching open tasks.")

        with self.assertRaisesRegex(ValueError, "open tasks"):
            task_reports.query_report("task", "status:completed", zone, 10, group_by="readiness")

    def test_inspect_completed_iterative_occurrence_surfaces_active_recurrence(self):
        from unittest import mock
        import task_reports

        zone = ZoneInfo("America/Boise")
        completed_uuid = "167b7548-7434-5a51-bbd3-fbc9d4f8c0c0"
        active_uuid = "f28ac7a2-2f07-5daf-9e40-3162ce34af25"
        completed_row = {
            "uuid": completed_uuid,
            "description": "Play chess",
            "status": "completed",
            "project": "rec",
            "iter_count": 27,
            "due": "20270101T065959Z",
            "end": "20270102T043423Z",
            "entry": "20261231T042218Z",
            "modified": "20270102T043423Z",
        }
        active_row = {
            "uuid": active_uuid,
            "description": "Play chess",
            "status": "iterative",
            "project": "rec",
            "iter": "1d",
            "iter_type": "fixed+",
            "iter_count": 28,
            "due": "20270102T065959Z",
        }

        def fake_export(_exe, args, *_rest):
            if f"uuid:{completed_uuid}" in args:
                return [completed_row]
            if "status:iterative" in args:
                return [active_row]
            return []

        with mock.patch.object(task_reports, "export_rows", side_effect=fake_export):
            report = task_reports.inspect_report("task", zone, target_uuid=completed_uuid)
            rendered = task_reports.render_inspect(report)

        self.assertTrue(rendered["found"])
        self.assertEqual(rendered["task"]["iter_type"], "fixed+")
        self.assertEqual(rendered["task"]["iter"], "1d")
        self.assertEqual(rendered["task"]["recurrence_source"], "active_occurrence")
        self.assertIn("past", rendered["task"]["recurrence_note"])
        self.assertIn(
            "- Recurrence: fixed+ `1d` (active occurrence — on the original schedule, skipping slots whose due time is already in the past)",
            rendered["reply_to_user"],
        )
