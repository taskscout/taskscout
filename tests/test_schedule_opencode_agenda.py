"""Checks scheduling against an in-memory OpenCode API without creating live jobs."""

from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "taskscout" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from schedule_opencode_agenda import AUTOMATIONS, PHONE_MARKER, daily_trigger, schedule_agenda


class OpenCodeAPI:
    def __init__(self, directory):
        self.directory = directory
        self.automations = []
        self.sessions = {}
        self.session_creates = 0
        self.phone_enabled = True
        self.plugin_enabled = True
        self.tasks_agent = True
        self.mcp_connected = True

    def __call__(self, method, route, body=None):
        if route.startswith("/api/agent?"):
            return [{"id": "Tasks", "mode": "primary"}] if self.tasks_agent else []
        if route.startswith("/api/mcp?"):
            return [{"name": "taskscout", "status": {"status": "connected"}}] if self.mcp_connected else []
        if route.startswith("/api/plugin?"):
            return [{"id": "scheduled-phone-alerts", "state": {"status": "active"}}] if self.plugin_enabled else []
        if route == "/api/experimental/push":
            return {
                "settings": {"paused": False},
                "devices": [{
                    "paused": False,
                    "expiresAt": 9999999999999,
                    "settings": {"default": "attention"},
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
        self.assertTrue(automation["action"]["prompt"].endswith("\n" + PHONE_MARKER))
        revised = self.schedule(trigger=daily_trigger("07:00", "America/Boise"))
        self.assertEqual(len(self.api.automations), 1)
        self.assertEqual(self.api.session_creates, 1)
        self.assertEqual(revised["automationID"], result["automationID"])
        self.assertEqual(revised["sessionID"], result["sessionID"])
        self.assertEqual(revised["cron"], "0 7 * * *")
        self.assertTrue(revised["phoneNotifications"])
        self.assertEqual(automation["action"]["prompt"].count(PHONE_MARKER), 1)
        self.schedule(False)
        self.assertNotIn(PHONE_MARKER, automation["action"]["prompt"])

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

    def test_requires_a_loaded_plugin_and_enabled_phone_when_requested(self):
        self.api.plugin_enabled = False
        with self.assertRaisesRegex(RuntimeError, "plugin"):
            self.schedule(True)
        self.assertFalse(self.api.automations)
        self.api.plugin_enabled = True
        self.api.phone_enabled = False
        with self.assertRaisesRegex(RuntimeError, "paired"):
            self.schedule(True)
        self.assertFalse(self.api.automations)
        self.api.phone_enabled = True
        self.schedule(True)
        self.assertEqual(self.api.session_creates, 1)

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


if __name__ == "__main__":
    unittest.main()
