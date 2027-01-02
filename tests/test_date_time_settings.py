"""Tests for output date/time format settings and get_settings."""

from datetime import date, datetime, time, timezone
import os
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "taskscout", "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import task_dates  # noqa: E402
import task_reports  # noqa: E402


class DateTimeSettingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = {
            k: os.environ.get(k)
            for k in ("XDG_CONFIG_HOME", "HOME", "TASKSCOUT_DATE_FORMAT", "TASKSCOUT_TIME_FORMAT", "TASKSCOUT_TIMEZONE")
        }
        os.environ["XDG_CONFIG_HOME"] = self._tmp.name
        os.environ["HOME"] = self._tmp.name
        os.environ.pop("TASKSCOUT_DATE_FORMAT", None)
        os.environ.pop("TASKSCOUT_TIME_FORMAT", None)
        os.environ.pop("TASKSCOUT_TIMEZONE", None)

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def test_defaults(self):
        self.assertEqual(task_dates.configured_date_format(), "iso")
        self.assertEqual(task_dates.configured_time_format(), "24h")
        self.assertEqual(task_dates.format_date(date(2026, 12, 9)), "2026-12-09")
        self.assertEqual(task_dates.format_time(time(9, 0)), "09:00")
        self.assertEqual(task_dates.format_time(time(13, 5, 30)), "13:05:30")

    def test_format_date_and_time_variants(self):
        d = date(2026, 12, 9)
        self.assertEqual(task_dates.format_date(d, "iso"), "2026-12-09")
        self.assertEqual(task_dates.format_date(d, "european"), "9.Dec.2026")
        self.assertEqual(task_dates.format_date(d, "american"), "Dec.9.2026")

        self.assertEqual(task_dates.format_time(time(0, 5), "12h"), "12:05am")
        self.assertEqual(task_dates.format_time(time(9, 0), "12h"), "9:00am")
        self.assertEqual(task_dates.format_time(time(12, 0), "12h"), "12:00pm")
        self.assertEqual(task_dates.format_time(time(13, 5), "12h"), "1:05pm")
        self.assertEqual(task_dates.format_time(time(13, 5, 30), "12h"), "1:05:30pm")

    def test_saved_preferences_apply_across_formatters(self):
        d_res = task_reports.save_date_format("european")
        t_res = task_reports.save_time_format("12h")
        self.assertEqual(d_res["date_format"], "european")
        self.assertEqual(t_res["time_format"], "12h")
        self.assertTrue(d_res["reply_to_user"].startswith("Date format: European ("))
        self.assertTrue(t_res["reply_to_user"].startswith("Time format: 12-hour ("))

        dt = datetime(2026, 12, 9, 9, 0, 0, tzinfo=timezone.utc)
        dt_sec = datetime(2026, 12, 9, 13, 5, 30, tzinfo=timezone.utc)
        self.assertEqual(task_dates.display_local_datetime(dt), "9.Dec.2026 at 9:00am")
        self.assertEqual(task_dates.display_local_datetime(dt_sec), "9.Dec.2026 at 1:05:30pm")
        self.assertEqual(
            task_dates.display_task_dates({"due": "20261209T090000Z"}, ZoneInfo("UTC")),
            {"due": "9.Dec.2026 at 9:00am"},
        )
        msg = task_dates.confirmation(
            "Added", "Pay rent", {"due_local": "2026-12-09T09:00:00+00:00"}, today=date(2026, 12, 1)
        )
        self.assertIn("due: 9.Dec.2026 at 9:00am", msg)
        self.assertEqual(
            task_dates.display_iteration_rule("FREQ=DAILY;UNTIL=20261209"),
            "FREQ=DAILY;UNTIL=9.Dec.2026",
        )
        self.assertEqual(task_reports.display_date("2026-12-09T09:00:00+00:00", "wait"), "9.Dec.2026 at 9:00am")
        self.assertEqual(task_reports.display_date("2026-12-09T23:59:59+00:00", "due"), "9.Dec.2026")
        self.assertEqual(task_reports.display_date("2026-12-09T13:05:30+00:00", "scheduled"), "9.Dec.2026 at 1:05:30pm")

        task_reports.save_date_format("american")
        self.assertEqual(task_reports.display_date("2026-12-09T09:00:00+00:00", "wait"), "Dec.9.2026 at 9:00am")

    def test_get_settings_and_invalid_values(self):
        os.environ["TASKSCOUT_TIMEZONE"] = "America/Denver"
        task_reports.save_date_format("american")
        task_reports.save_time_format("12h")
        settings = task_reports.get_settings()
        self.assertEqual(settings["date_format"], "american")
        self.assertEqual(settings["time_format"], "12h")
        self.assertEqual(settings["timezone"], "America/Denver")
        self.assertIn("Date format: American (", settings["reply_to_user"])
        self.assertIn("Time format: 12-hour (", settings["reply_to_user"])
        self.assertIn("Time zone: America/Denver", settings["reply_to_user"])

        with self.assertRaises(ValueError):
            task_reports.save_date_format("dd.mm.yyyy")
        with self.assertRaises(ValueError):
            task_reports.save_time_format("military")

    def test_resolve_completion_date_with_time(self):
        zone, target, end_ts = task_dates.resolve_completion_date("yesterday", "UTC", "09:30")
        self.assertEqual(zone, ZoneInfo("UTC"))
        self.assertTrue(end_ts.endswith("T093000Z"))
        self.assertEqual(target.isoformat(), end_ts[:4] + "-" + end_ts[4:6] + "-" + end_ts[6:8])

        with self.assertRaises(ValueError):
            task_dates.resolve_completion_date("yesterday", "UTC", "25:00")
        with self.assertRaises(ValueError):
            task_dates.resolve_completion_date("yesterday", "UTC", "09:30+00:00")

    def test_resolve_fixed_plus_slot(self):
        due0 = datetime(2026, 12, 30, 19, 0, tzinfo=timezone.utc)
        wait0 = datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)

        # On time (before due0) -> slot 0, next is Dec 31
        skipped, cd, cw, nd, nw = task_dates.resolve_fixed_plus_slot(
            due0, wait0, datetime(2026, 12, 30, 18, 0, tzinfo=timezone.utc), "P1D"
        )
        self.assertEqual(skipped, 0)
        self.assertEqual(cd, due0)
        self.assertEqual(cw, wait0)
        self.assertEqual(nd, datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc))
        self.assertEqual(nw, datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc))

        # Late, before next wait (Dec 31 10:00 < Dec 31 15:00) -> still slot 0
        skipped, cd, cw, nd, nw = task_dates.resolve_fixed_plus_slot(
            due0, wait0, datetime(2026, 12, 31, 10, 0, tzinfo=timezone.utc), "P1D"
        )
        self.assertEqual(skipped, 0)
        self.assertEqual(cd, due0)
        self.assertEqual(nd, datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc))

        # After wait1, before due1 (Dec 31 16:00) -> skip slot 0, complete slot 1
        skipped, cd, cw, nd, nw = task_dates.resolve_fixed_plus_slot(
            due0, wait0, datetime(2026, 12, 31, 16, 0, tzinfo=timezone.utc), "P1D"
        )
        self.assertEqual(skipped, 1)
        self.assertEqual(cd, datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc))
        self.assertEqual(cw, datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc))
        self.assertEqual(nd, datetime(2027, 1, 1, 19, 0, tzinfo=timezone.utc))

        # 3 days overdue (Jan 2 20:54) -> skip 3 prior, complete Jan 2, next is Jan 3
        skipped, cd, cw, nd, nw = task_dates.resolve_fixed_plus_slot(
            due0, wait0, datetime(2027, 1, 2, 20, 54, tzinfo=timezone.utc), "P1D"
        )
        self.assertEqual(skipped, 3)
        self.assertEqual(cd, datetime(2027, 1, 2, 19, 0, tzinfo=timezone.utc))
        self.assertEqual(nd, datetime(2027, 1, 3, 19, 0, tzinfo=timezone.utc))

        # No wait set -> latest elapsed due <= t (Dec 31 01:00 < Dec 31 19:00) stays slot 0 (matches Taskwarrior fixed+)
        skipped, cd, cw, nd, nw = task_dates.resolve_fixed_plus_slot(
            due0, None, datetime(2026, 12, 31, 1, 0, tzinfo=timezone.utc), "P1D"
        )
        self.assertEqual(skipped, 0)
        self.assertIsNone(cw)
        self.assertIsNone(nw)
        self.assertEqual(cd, due0)
        self.assertEqual(nd, datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc))

        # No wait set, past due1 (Dec 31 20:00) -> completes slot 1, next is Jan 1
        skipped, cd, cw, nd, nw = task_dates.resolve_fixed_plus_slot(
            due0, None, datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc), "P1D"
        )
        self.assertEqual(skipped, 1)
        self.assertEqual(cd, datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc))
        self.assertEqual(nd, datetime(2027, 1, 1, 19, 0, tzinfo=timezone.utc))

        # Monthly stepping clamps day without cumulative drift (Jan 31 -> Feb 28 -> Mar 31)
        jan31 = datetime(2027, 1, 31, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(
            task_dates.step_recurrence_due(jan31, "P1M", 1),
            datetime(2027, 2, 28, 12, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            task_dates.step_recurrence_due(jan31, "P1M", 2),
            datetime(2027, 3, 31, 12, 0, tzinfo=timezone.utc),
        )


if __name__ == "__main__":
    unittest.main()
