"""Checks scheduling against an in-memory OpenCode API without creating live jobs."""

from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "taskscout" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from schedule_opencode_agenda import AUTOMATIONS, PROMPT, daily_trigger, schedule_agenda


class OpenCodeAPI:
    def __init__(self, directory):
        self.directory = directory
        self.automations = []
        self.sessions = {}
        self.session_creates = 0
        self.phone_enabled = True
        self.ios_plugin_enabled = False
        self.phone_level = "all"
        self.push_checks = 0
        self.push_api_available = True
        self.tasks_agent = True
        self.mcp_connected = True

    def __call__(self, method, route, body=None):
        if route.startswith("/api/agent?"):
            return [{"id": "Tasks", "mode": "primary"}] if self.tasks_agent else []
        if route.startswith("/api/mcp?"):
            return [{"name": "taskscout", "status": {"status": "connected"}}] if self.mcp_connected else []
        if route.startswith("/api/plugin?"):
            return [{"id": "opencode-notify-callback", "state": {"status": "active"}}] if self.ios_plugin_enabled else []
        if route == "/api/experimental/push":
            self.push_checks += 1
            if not self.push_api_available:
                raise RuntimeError("OpenCode API GET /api/experimental/push failed: 404 Not Found")
            return {
                "settings": {"paused": False},
                "devices": [{
                    "paused": False,
                    "expiresAt": 9999999999999,
                    "settings": {"default": self.phone_level},
                    "sessions": {},
                }] if self.phone_enabled else [],
                "sessions": {},
            }
        if route == "/api/session" and method == "POST":
            if body["id"] not in self.sessions:
                self.session_creates += 1
                self.sessions[body["id"]] = dict(body)
            return self.sessions[body["id"]]
        if route.startswith("/api/session/"):
            return self.sessions[route.split("/")[-1]]
        if route == AUTOMATIONS:
            if method == "GET":
                return self.automations
            trigger = dict(body["trigger"])
            record = {**body, "id": "aut_1", "status": "active",
                      "tz": trigger.pop("tz"), "trigger": trigger, "nextDueAt": 123456789}
            self.automations.append(record)
            return record
        if route.startswith(AUTOMATIONS + "/"):
            record = next(automation for automation in self.automations if automation["id"] == route.split("/")[-1])
            if method == "PATCH":
                trigger = dict(body["trigger"])
                record.update({**body, "tz": trigger.pop("tz"), "trigger": trigger})
            return record
        raise AssertionError((method, route))


class ScheduledAgendaTests(unittest.TestCase):
    def setUp(self):
        self.directory = str(Path.home().resolve())
        self.api = OpenCodeAPI(self.directory)
        self.trigger = daily_trigger("08:30", "Europe/Paris")

    def schedule(self, notify=None, trigger=None):
        return schedule_agenda(self.api, "Daily TaskScout agenda", self.directory,
                               trigger or self.trigger, notify)

    def test_daily_cron_uses_local_time_and_iana_zone(self):
        self.assertEqual(self.trigger, {"type": "cron", "cron": "30 8 * * *", "tz": "Europe/Paris"})
        self.assertEqual(daily_trigger("00:00", "America/Boise")["cron"], "0 0 * * *")
        for clock, zone in (("25:00", "UTC"), ("8:30", "UTC"), ("08:30", "bad/timezone")):
            with self.subTest(clock=clock, zone=zone), self.assertRaises(ValueError):
                daily_trigger(clock, zone)

    def test_creation_targets_tasks_and_updates_same_schedule(self):
        result = self.schedule(True)
        automation = self.api.automations[0]
        self.assertEqual(result["agent"], "Tasks")
        self.assertEqual(self.api.sessions[result["sessionID"]]["agent"], "Tasks")
        self.assertEqual(automation["action"]["to"]["session"], result["sessionID"])
        self.assertEqual(automation["action"]["prompt"], PROMPT)
        self.assertEqual(result["phoneNotificationRoute"], "native")
        revised = self.schedule(True, trigger=daily_trigger("07:00", "America/Boise"))
        self.assertEqual(len(self.api.automations), 1)
        self.assertEqual(self.api.session_creates, 1)
        self.assertEqual(revised["automationID"], result["automationID"])
        self.assertEqual(revised["sessionID"], result["sessionID"])
        self.assertEqual(revised["cron"], "0 7 * * *")
        self.assertTrue(revised["phoneNotifications"])
        self.assertEqual(automation["action"]["prompt"], PROMPT)

    def test_does_not_switch_an_unrelated_build_session(self):
        self.api.sessions["ses_build"] = {
            "id": "ses_build", "agent": "build", "location": {"directory": self.directory},
        }
        self.api.automations.append({
            "id": "aut_existing", "name": "Daily TaskScout agenda", "directory": self.directory,
            "status": "paused", "action": {
                "type": "prompt", "prompt": "What's on the agenda?", "to": {"session": "ses_build"},
            },
        })
        result = self.schedule(False)
        self.assertEqual(result["automationID"], "aut_existing")
        self.assertEqual(result["status"], "paused")
        self.assertEqual(self.api.sessions["ses_build"]["agent"], "build")
        self.assertEqual(self.api.sessions[result["sessionID"]]["agent"], "Tasks")

    def test_requires_all_activity_or_iphone_notifications_when_requested(self):
        self.api.phone_level = "attention"
        with self.assertRaisesRegex(RuntimeError, "Enable all activity notifications"):
            self.schedule(True)
        self.assertFalse(self.api.automations)
        self.api.phone_level = "all"
        self.api.phone_enabled = False
        with self.assertRaisesRegex(RuntimeError, "paired"):
            self.schedule(True)
        self.assertFalse(self.api.automations)
        self.api.phone_enabled = True
        self.schedule(True)
        self.assertEqual(self.api.session_creates, 1)

    def test_official_iphone_preserves_session_notification_settings(self):
        result = self.schedule(False)
        session = self.api.sessions[result["sessionID"]]
        metadata = {"notification": {"always": True, "callbackURL": "https://example.com/private"}}
        session["metadata"] = metadata
        self.api.ios_plugin_enabled = True
        self.api.phone_enabled = False
        push_checks = self.api.push_checks

        updated = self.schedule(trigger=daily_trigger("07:00", "America/Boise"))

        self.assertEqual(updated["automationID"], result["automationID"])
        self.assertEqual(updated["sessionID"], result["sessionID"])
        self.assertEqual(updated["phoneNotificationRoute"], "ios")
        self.assertTrue(updated["phoneNotifications"])
        self.assertEqual(self.api.automations[0]["action"]["prompt"], PROMPT)
        self.assertEqual(self.api.push_checks, push_checks)
        self.assertEqual(session["metadata"], metadata)
        self.assertNotIn("callbackURL", str(updated))

    def test_official_iphone_setup_saves_schedule_for_pairing(self):
        self.api.ios_plugin_enabled = True
        self.api.phone_enabled = False
        result = self.schedule(True)
        self.assertEqual(result["phoneNotificationRoute"], "ios-setup")
        self.assertFalse(result["phoneNotifications"])
        self.assertIn("Always Notify", result["phoneNotificationSetup"])
        self.assertEqual(self.api.automations[0]["action"]["prompt"], PROMPT)
        self.api.sessions[result["sessionID"]]["metadata"] = {
            "notification": {"always": True, "callbackURL": "https://example.com/private"},
        }

        paired = self.schedule(True)
        self.assertTrue(paired["phoneNotifications"])
        self.assertEqual(paired["phoneNotificationRoute"], "ios")
        self.assertEqual(paired["automationID"], result["automationID"])
        self.assertEqual(self.api.session_creates, 1)

    def test_iphone_setup_works_on_server_without_core_push_api(self):
        self.api.ios_plugin_enabled = True
        self.api.push_api_available = False
        result = self.schedule(True)
        self.assertEqual(result["phoneNotificationRoute"], "ios-setup")
        self.assertEqual(len(self.api.automations), 1)

    def test_native_all_activity_phone(self):
        self.api.phone_level = "all"
        result = self.schedule(True)
        self.assertTrue(result["phoneNotifications"])
        self.assertEqual(result["phoneNotificationRoute"], "native")
        self.assertEqual(self.api.automations[0]["action"]["prompt"], PROMPT)

    def test_tasks_agent_unavailable_fails_before_scheduling(self):
        self.api.tasks_agent = False
        with self.assertRaisesRegex(RuntimeError, "Tasks primary agent"):
            self.schedule(False)
        self.assertFalse(self.api.automations)

    def test_disconnected_taskscout_fails_before_scheduling(self):
        self.api.mcp_connected = False
        with self.assertRaisesRegex(RuntimeError, "MCP server"):
            self.schedule(False)
        self.assertFalse(self.api.automations)

    def test_ambiguous_automation_name_does_not_change_schedules(self):
        self.api.automations = [
            {"name": "Daily TaskScout agenda", "id": "aut_1"},
            {"name": "Daily TaskScout agenda", "id": "aut_2"},
        ]
        with self.assertRaisesRegex(RuntimeError, "Multiple automations"):
            self.schedule(False)
        self.assertEqual(len(self.api.automations), 2)
        self.assertEqual(self.api.session_creates, 0)

    def test_rejects_invalid_existing_session_id(self):
        for bad_id in ("../other", "ses/evil", "ses?a=1", "ses\x1b"):
            self.api.automations = [{
                "id": "aut_existing", "name": "Daily TaskScout agenda", "directory": self.directory,
                "status": "active", "action": {
                    "type": "prompt", "prompt": "What's on the agenda?", "to": {"session": bad_id},
                },
            }]
            with self.subTest(bad_id=bad_id):
                with self.assertRaisesRegex(RuntimeError, "invalid session ID"):
                    self.schedule(False)
        for bad_id in ("../other", "aut/evil", "aut?a=1", "aut\x9b"):
            self.api.automations = [{
                "id": bad_id, "name": "Daily TaskScout agenda", "directory": self.directory,
                "status": "active", "action": {
                    "type": "prompt", "prompt": "What's on the agenda?",
                },
            }]
            with self.subTest(bad_automation_id=bad_id):
                with self.assertRaisesRegex(RuntimeError, "invalid automation ID"):
                    self.schedule(False)

    def test_rejects_disallowed_opencode_executable_name(self):
        from unittest.mock import patch
        import schedule_opencode_agenda

        with patch.object(schedule_opencode_agenda.shutil, "which", return_value="/bin/sh"), \
             patch.object(sys, "argv", [
                 "schedule_opencode_agenda.py", "--time", "08:30", "--timezone", "UTC", "--opencode", "sh",
             ]):
            with self.assertRaises(SystemExit) as ctx:
                schedule_opencode_agenda.main()
            self.assertEqual(ctx.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
