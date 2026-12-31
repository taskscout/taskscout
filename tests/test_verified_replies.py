"""Direct TaskScout responses preserve verified text and avoid premature completion."""
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "taskscout" / "scripts"))
from verified_replies import direct_confirmation, direct_response, standalone_confirmation
from reply_filter import (
    is_valid_loopback_host_header, is_valid_loopback_origin, is_valid_proxy_path, parse_content_length,
)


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
        self.assertTrue(is_valid_proxy_path("/v1/models?filter=a%20b"))
        for bad_path in (
            "", "http://example.com/v1", "//evil.com/v1", "/v1/../secret",
            "/v1\\secret", "/v1/chat\nHost: evil", "/v1/chat#frag",
            "/v1/%2e%2e/secret", "/v1/%252e%252e/secret", "/v1/%25252e%25252e/secret", "/v1/chat%5csecret",
            "/v1/chat?q=a%0d%0ab",
        ):
            self.assertFalse(is_valid_proxy_path(bad_path))
        self.assertEqual(parse_content_length(None), 0)
        self.assertEqual(parse_content_length("42"), 42)
        for bad_length in ("-1", "abc", "+5", "12 34", "١٢"):
            with self.assertRaises(ValueError):
                parse_content_length(bad_length)
        for good_host in ("127.0.0.1", "127.0.0.1:1236", "localhost:1236", "[::1]:1236"):
            self.assertTrue(is_valid_loopback_host_header(good_host))
        for bad_host in (
            "", "evil.example:1236", "127.0.0.1/evil", "user@127.0.0.1:1236", "127.0.0.1:99999",
            "127.0.0.1:", "localhost:", "[::1]:",
        ):
            self.assertFalse(is_valid_loopback_host_header(bad_host))
        for good_origin in ("http://127.0.0.1:1236", "http://localhost:3000", "http://[::1]:8080"):
            self.assertTrue(is_valid_loopback_origin(good_origin))
        for bad_origin in ("null", "https://evil.example", "http://evil.example:1236", "http://127.0.0.1/path"):
            self.assertFalse(is_valid_loopback_origin(bad_origin))
        req = urllib.request.Request("http://127.0.0.1:1234/v1/models", headers={"Authorization": "Bearer local"})
        self.assertIsNone(_NoRedirectHandler().redirect_request(req, None, 302, "Found", {}, "http://169.254.169.254/"))

    def test_reply_filter_handler_rejects_duplicate_content_length_and_truncated_body(self):
        from email.message import Message
        from io import BytesIO
        from reply_filter import Handler

        def run_handler(raw_headers, body_bytes, *, request_version="HTTP/1.0"):
            errors = []
            handler = Handler.__new__(Handler)
            self.assertEqual(handler.timeout, 30)
            handler.command = "POST"
            handler.path = "/v1/chat/completions"
            handler.request_version = request_version
            headers = Message()
            for key, value in raw_headers:
                headers.add_header(key, value)
            handler.headers = headers
            handler.rfile = BytesIO(body_bytes)
            handler.wfile = BytesIO()
            handler.send_error = lambda code, msg=None: errors.append((code, msg))
            handler.forward()
            return errors

        self.assertEqual(
            run_handler([("Content-Length", "2"), ("Content-Length", "2")], b"{}")[0][0],
            400,
        )
        self.assertEqual(
            run_handler([("Content-Length", "10")], b"{}")[0][0],
            400,
        )
        self.assertEqual(
            run_handler([("Transfer-Encoding", "chunked")], b"0\r\n\r\n")[0][0],
            501,
        )
        self.assertEqual(
            run_handler([("Host", "evil.example:1236")], b"{}")[0][0],
            403,
        )
        self.assertEqual(
            run_handler([("Host", "127.0.0.1:1236"), ("Host", "localhost:1236")], b"{}")[0][0],
            400,
        )
        self.assertEqual(
            run_handler([("Host", "127.0.0.1:1236"), ("Origin", "https://evil.example")], b"{}")[0][0],
            403,
        )
        self.assertEqual(
            run_handler([("Content-Length", "2")], b"{}", request_version="HTTP/1.1")[0][0],
            400,
        )
        self.assertEqual(
            run_handler([
                ("Host", "127.0.0.1:1236"),
                ("Authorization", "Bearer a"),
                ("Authorization", "Bearer b"),
            ], b"{}")[0][0],
            400,
        )
        self.assertEqual(
            run_handler([
                ("Host", "127.0.0.1:1236"),
                ("Accept", "application/json\x1b[31m"),
            ], b"{}")[0][0],
            400,
        )

    def test_reply_filter_rejects_get_body_and_handles_malformed_json_choices(self):
        from email.message import Message
        from io import BytesIO
        from unittest.mock import patch
        import reply_filter

        errors = []
        get_handler = reply_filter.Handler.__new__(reply_filter.Handler)
        get_handler.command = "GET"
        get_handler.path = "/v1/models"
        get_handler.headers = Message()
        get_handler.headers.add_header("Content-Length", "2")
        get_handler.rfile = BytesIO(b"{}")
        get_handler.wfile = BytesIO()
        get_handler.send_error = lambda code, msg=None: errors.append((code, msg))
        get_handler.forward()
        self.assertEqual(errors[0][0], 400)

        class FakeStream:
            status = 200
            def __init__(self, lines):
                self.headers = Message()
                self.headers.add_header("Content-Type", "text/event-stream; charset=utf-8")
                self._lines = lines
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def __iter__(self):
                return iter(self._lines)

        handler = reply_filter.Handler.__new__(reply_filter.Handler)
        handler.command = "POST"
        handler.path = "/v1/chat/completions"
        handler.upstream = "http://127.0.0.1:1234"
        handler.rules = {"sample": "<|thought|>"}
        handler.direct_taskscout_replies = False
        handler.headers = Message()
        handler.headers.add_header("Content-Length", "18")
        handler.rfile = BytesIO(b'{"model":"sample"}')
        handler.wfile = BytesIO()
        handler.send_response = lambda *_: None
        handler.send_header = lambda *_: None
        handler.end_headers = lambda: None
        with patch.object(reply_filter._NO_REDIRECT_OPENER, "open",
                          return_value=FakeStream([b'data: {"choices": null}\n', b'data: {"choices": [{}]}\n'])):
            handler.forward()
        self.assertIn(b'data: {"choices": null}\n', handler.wfile.getvalue())

    def test_reply_filter_streaming_enforces_response_byte_limit(self):
        from email.message import Message
        from io import BytesIO
        from unittest.mock import patch
        import reply_filter

        class FakeResponse:
            status = 200
            def __init__(self, lines):
                self.headers = Message()
                self.headers.add_header("Content-Type", "text/event-stream")
                self._lines = lines
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def __iter__(self):
                return iter(self._lines)

        handler = reply_filter.Handler.__new__(reply_filter.Handler)
        handler.command = "POST"
        handler.path = "/v1/chat/completions"
        handler.upstream = "http://127.0.0.1:1234"
        handler.rules = {}
        handler.direct_taskscout_replies = False
        handler.headers = Message()
        handler.headers.add_header("Content-Length", "2")
        handler.rfile = BytesIO(b"{}")
        handler.wfile = BytesIO()
        handler.send_response = lambda *_: None
        handler.send_header = lambda *_: None
        handler.end_headers = lambda: None

        with patch.object(reply_filter, "MAX_RESPONSE_BYTES", 10), \
             patch.object(reply_filter._NO_REDIRECT_OPENER, "open", return_value=FakeResponse([b"data: 12\n", b"data: 3456\n"])):
            handler.forward()
        self.assertEqual(handler.wfile.getvalue(), b"data: 12\n")

        single_huge_line = BytesIO(b"data: " + b"x" * 25)
        with self.assertRaisesRegex(ValueError, "too large"):
            list(reply_filter._iter_bounded_lines(single_huge_line, limit=10))

        errors = []
        bad_ct_resp = FakeResponse([b"{}"])
        bad_ct_resp.headers.replace_header("Content-Type", "application/json\r\nX-Injected: 1")
        handler.rfile = BytesIO(b"{}")
        handler.wfile = BytesIO()
        handler.send_error = lambda code, msg=None: errors.append((code, msg))
        with patch.object(reply_filter._NO_REDIRECT_OPENER, "open", return_value=bad_ct_resp):
            handler.forward()
        self.assertEqual(errors[0][0], 502)

        errors = []
        dup_ct_resp = FakeResponse([b"{}"])
        dup_ct_resp.headers.add_header("Content-Type", "text/plain")
        handler.rfile = BytesIO(b"{}")
        handler.wfile = BytesIO()
        handler.send_error = lambda code, msg=None: errors.append((code, msg))
        with patch.object(reply_filter._NO_REDIRECT_OPENER, "open", return_value=dup_ct_resp):
            handler.forward()
        self.assertEqual(errors[0][0], 502)


if __name__ == "__main__":
    unittest.main()
