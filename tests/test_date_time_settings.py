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
        self.assertEqual(task_dates.format_date(d, "european"), "9\u00a0Dec\u00a02026")
        self.assertEqual(task_dates.format_date(d, "american"), "Dec\u00a09,\u00a02026")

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
        self.assertEqual(task_dates.display_local_datetime(dt), "9\u00a0Dec\u00a02026 at 9:00am")
        self.assertEqual(task_dates.display_local_datetime(dt_sec), "9\u00a0Dec\u00a02026 at 1:05:30pm")
        self.assertEqual(
            task_dates.display_task_dates({"due": "20261209T090000Z"}, ZoneInfo("UTC")),
            {"due": "9\u00a0Dec\u00a02026 at 9:00am"},
        )
        msg = task_dates.confirmation(
            "Added", "Pay rent", {"due_local": "2026-12-09T09:00:00+00:00"}, today=date(2026, 12, 1)
        )
        self.assertIn("due: 9\u00a0Dec\u00a02026 at 9:00am", msg)
        self.assertEqual(
            task_dates.display_iteration_rule("FREQ=DAILY;UNTIL=20261209"),
            "FREQ=DAILY;UNTIL=9\u00a0Dec\u00a02026",
        )
        self.assertEqual(task_reports.display_date("2026-12-09T09:00:00+00:00", "wait"), "9\u00a0Dec\u00a02026 at 9:00am")
        self.assertEqual(task_reports.display_date("2026-12-09T23:59:59+00:00", "due"), "9\u00a0Dec\u00a02026")
        self.assertEqual(task_reports.display_date("2026-12-09T13:05:30+00:00", "scheduled"), "9\u00a0Dec\u00a02026 at 1:05:30pm")

        task_reports.save_date_format("american")
        self.assertEqual(task_reports.display_date("2026-12-09T09:00:00+00:00", "wait"), "Dec\u00a09,\u00a02026 at 9:00am")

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


if __name__ == "__main__":
    unittest.main()
