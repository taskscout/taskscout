"""Direct TaskScout responses preserve verified text and avoid premature completion."""
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "taskscout" / "scripts"))
from verified_replies import direct_confirmation, direct_response, standalone_confirmation
from reply_filter import is_valid_proxy_path, parse_content_length


TITLE = "Fix sample 3D printer"
UUID = "72301935-4287-4711-a1c9-ac86e2822080"
ZONE = ZoneInfo("America/Boise")
TODAY = datetime.now(ZONE).date()
MONDAY = TODAY + timedelta(days=(-TODAY.weekday()) % 7)
REPLY = f"Added *{TITLE}* — due: Monday, {MONDAY.isoformat()}."


def user(text):
    return {"role": "user", "content": text}


def call(name, result, *, identity="test", arguments=None):
    return [{"role": "assistant", "content": None, "tool_calls": [{"id": identity, "function": {
        "name": name, "arguments": json.dumps(arguments or {})}}]},
        {"role": "tool", "tool_call_id": identity, "content": json.dumps(result)}]


def saved(reply=REPLY):
    return {"status": "ok", "task": {"description": TITLE, "uuid": UUID, "due_local": datetime.combine(MONDAY, time(23,59,59), ZONE).isoformat()}, "reply_to_user": reply,
            "project_definition_prompt": None}


class VerifiedReplyTests(unittest.TestCase):
    def test_dated_followup_after_failed_add(self):
        messages = [user("Maybe a card.\nRemind me to fix sample 3D printer."),
                    *call("taskscout_add", {"status": "needs_labels"}, identity="label"),
                    *call("taskscout_add", {"status": "error", "message": "Multiple projects selected. Choose one project label."}, identity="bad"),
                    user("No later than Monday, that is."),
                    *call("taskscout_add_with_details", saved(), arguments={"deadline_date": "Monday"})]
        self.assertEqual(standalone_confirmation({"messages": messages}), REPLY)
        messages[-3] = user("No later than Monday, please draft an email too.")
        self.assertIsNone(standalone_confirmation({"messages": messages}))

    def test_dated_followup_updates_verified_task(self):
        messages = [user("Remind me to fix sample 3D printer."), *call("taskscout_add", saved("Added."), identity="first"),
                    {"role": "assistant", "content": "Added."}, user("No later than Monday, that is."),
                    *call("taskscout_update_timing", saved(), arguments={"uuid": UUID, "deadline_date": "Monday"})]
        self.assertEqual(standalone_confirmation({"messages": messages}), REPLY)
        messages[-2]["tool_calls"][0]["function"]["name"] = "taskscout_add_with_details"
        self.assertIsNone(standalone_confirmation({"messages": messages}))

    def test_ordinary_task_and_mixed_request(self):
        for text, expected in [("Remind me to fix sample 3D printer by Monday.", REPLY),
                               ("Remind me to fix sample 3D printer by Monday and draft a note.", None),
                               ("Remind me to fix sample 3D printer. Also tell me the weather.", None)]:
            request = {"messages": [user(text), *call("taskscout_add_with_details", saved(), arguments={"deadline_date": "Monday"})]}
            self.assertEqual(standalone_confirmation(request), expected)
        payload = saved(); payload["project_definition_prompt"] = {"question": "Finish condition?"}
        self.assertIsNone(standalone_confirmation({"messages": [user("Remind me to fix sample 3D printer."),
                          *call("taskscout_add", payload)]}))

    def test_wrong_deadline_or_report_scope_does_not_short_circuit(self):
        messages = [user("Remind me to fix sample 3D printer by Monday."),
                    *call("taskscout_add_with_details", saved(), arguments={"deadline_date": "Tuesday"})]
        self.assertIsNone(standalone_confirmation({"messages": messages}))
        messages = [user("Remind me to fix sample 3D printer by Monday."), *call("taskscout_add", saved())]
        self.assertIsNone(standalone_confirmation({"messages": messages}))
        messages = [user("What's on my agenda today?"), *call("taskscout_agenda", {"status": "ok", "reply_to_user": "Schedule"}, arguments={"full_section": "scheduled"})]
        self.assertIsNone(standalone_confirmation({"messages": messages}))

    def test_report_exact_and_custom_fallback(self):
        payload = {"status": "ok", "reply_to_user": "**Due today**\n\n- Pay bill"}
        messages = [user("What's on my agenda today?"), *call("taskscout_agenda", payload)]
        self.assertIsNone(standalone_confirmation({"messages": messages}))
        messages = [user("What tasks are due today?"), *call("taskscout_deadlines", payload)]
        self.assertEqual(standalone_confirmation({"messages": messages}), payload["reply_to_user"])
        messages[-2]["tool_calls"][0]["function"]["arguments"] = '{"include_details":true}'
        self.assertIsNone(standalone_confirmation({"messages": messages}))

    def test_untrusted_tool_and_pending_operation_fall_back(self):
        messages = [user("Remind me to fix sample 3D printer."), *call("another_tool", saved())]
        self.assertIsNone(standalone_confirmation({"messages": messages}))
        messages = [user("Remind me to fix sample 3D printer."), *call("taskscout_add", saved()),
                    *call("taskscout_add", saved(), identity="second")]
        self.assertIsNone(standalone_confirmation({"messages": messages}))

    def test_stream_returns_exact_confirmation_and_finish(self):
        request = {"model": "sample", "stream": True, "messages": [user("Remind me to fix sample 3D printer."),
                   *call("taskscout_add", saved())]}
        result = direct_confirmation("/v1/chat/completions", json.dumps(request).encode())
        mime, body = direct_response(*result)
        self.assertEqual(mime, "text/event-stream")
        chunks = [json.loads(line[6:]) for line in body.decode().splitlines() if line.startswith("data: {")]
        self.assertEqual(chunks[0]["choices"][0]["delta"]["content"], REPLY)
        self.assertEqual(chunks[1]["choices"][0]["finish_reason"], "stop")
        self.assertTrue(body.endswith(b"data: [DONE]\n\n"))

    def test_reply_filter_validates_proxy_path_and_content_length(self):
        import urllib.request
        from reply_filter import _NoRedirectHandler

        self.assertTrue(is_valid_proxy_path("/v1/chat/completions"))
        for bad_path in ("", "http://example.com/v1", "//evil.com/v1", "/v1/../secret", "/v1\\secret", "/v1/chat\nHost: evil"):
            self.assertFalse(is_valid_proxy_path(bad_path))
        self.assertEqual(parse_content_length(None), 0)
        self.assertEqual(parse_content_length("42"), 42)
        for bad_length in ("-1", "abc", "+5", "12 34"):
            with self.assertRaises(ValueError):
                parse_content_length(bad_length)
        req = urllib.request.Request("http://127.0.0.1:1234/v1/models", headers={"Authorization": "Bearer local"})
        self.assertIsNone(_NoRedirectHandler().redirect_request(req, None, 302, "Found", {}, "http://169.254.169.254/"))


if __name__ == "__main__":
    unittest.main()
