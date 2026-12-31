#!/usr/bin/env python3
"""Remove configured leading artifacts from LM Studio replies."""

import argparse
import json
import re
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from request import validate_relative_http_path
from verified_replies import direct_confirmation, direct_response

KNOWN_PREFIXES = ("<|channel>thought\n<channel|>",)
MAX_REQUEST_BYTES = 16 * 1024 * 1024
MAX_RESPONSE_BYTES = 16 * 1024 * 1024


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP redirects from upstream so proxy traffic stays on loopback."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def loopback_origin(value):
    url = urlsplit(value)
    if (
        url.scheme != "http" or url.hostname != "127.0.0.1" or url.port is None
        or url.username or url.password or url.path not in ("", "/", "/v1", "/v1/")
        or url.query or url.fragment
    ):
        raise argparse.ArgumentTypeError("use an HTTP loopback URL such as http://127.0.0.1:1234")
    return f"http://127.0.0.1:{url.port}"


def diagnose(content):
    for marker in KNOWN_PREFIXES:
        if content.startswith(marker):
            return {"status": "known_marker", "prefix": marker}
    if content.startswith(("<|", "<think>", "<channel|>")):
        return {"status": "unrecognized_marker"}
    return {"status": "clean"}


def _iter_bounded_lines(stream, limit=MAX_RESPONSE_BYTES):
    """Yield lines from stream without exceeding limit bytes total or per line."""
    total = 0
    if hasattr(stream, "readline"):
        while True:
            line = stream.readline(limit - total + 1)
            if not line:
                return
            total += len(line)
            if total > limit:
                raise ValueError("Upstream response too large.")
            yield line
        return
    for line in stream:
        total += len(line)
        if total > limit:
            raise ValueError("Upstream response too large.")
        yield line


def probe(upstream, model):
    # The tool reply is fabricated. No tool is registered or executed locally.
    tool = {
        "type": "function",
        "function": {
            "name": "sample_agenda", "description": "Read the sample agenda",
            "parameters": {"type": "object", "properties": {}},
        },
    }
    messages = [
        {"role": "user", "content": "Call sample_agenda, then report what it returned."},
        {"role": "assistant", "tool_calls": [{
            "id": "call_sample_agenda", "type": "function",
            "function": {"name": "sample_agenda", "arguments": "{}"},
        }]},
        {"role": "tool", "tool_call_id": "call_sample_agenda",
         "content": '{"Scheduled today":["File the sample receipts"]}'},
    ]
    data = json.dumps({
        "model": model, "messages": messages, "tools": [tool], "stream": True,
        "temperature": 0.2, "max_tokens": 512,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode()
    request = urllib.request.Request(
        upstream + "/v1/chat/completions", data, {"Content-Type": "application/json"},
    )
    content = []
    with _NO_REDIRECT_OPENER.open(request, timeout=30) as response:
        for line in _iter_bounded_lines(response, MAX_RESPONSE_BYTES):
            if line.startswith(b"data: {"):
                event = json.loads(line[6:])
                choices = event.get("choices", ()) if isinstance(event, dict) else ()
                if isinstance(choices, list):
                    for choice in choices:
                        if isinstance(choice, dict) and choice.get("index") == 0:
                            delta = choice.get("delta")
                            value = delta.get("content") if isinstance(delta, dict) else None
                            if isinstance(value, str):
                                content.append(value)
    reply = "".join(content)
    result = diagnose(reply)
    if result["status"] == "clean" and "sample receipts" not in reply.casefold():
        result = {"status": "inconclusive"}
    return {"model": model, **result}



def load_rules(path):
    rules = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rules, dict) or any(
        not model.strip() or not isinstance(prefix, str) or not prefix
        for model, prefix in rules.items()
    ):
        raise ValueError("Reply filter rules must map model IDs to nonempty literal prefixes.")
    return rules


def reply_prefix(path, body, rules):
    if path != "/v1/chat/completions" or not body:
        return None
    try:
        model = json.loads(body).get("model")
    except (AttributeError, ValueError):
        return None
    return rules.get(model) if isinstance(model, str) else None


def filter_stream_event(event, prefixes, marker):
    if not isinstance(event, dict):
        return
    choices = event.get("choices", ())
    if not isinstance(choices, list):
        return
    for choice in choices:
        if not isinstance(choice, dict) or "index" not in choice:
            continue
        index = choice["index"]
        delta = choice.get("delta")
        if not isinstance(delta, dict):
            continue
        content = delta.get("content")
        if index in prefixes and prefixes[index] is None:
            continue
        prefix = prefixes.get(index, "")
        if isinstance(content, str) and content:
            prefix += content
            if prefix != marker and marker.startswith(prefix):
                prefixes[index] = prefix
                delta["content"] = ""
            else:
                delta["content"] = prefix.removeprefix(marker)
                prefixes[index] = None
        if choice.get("finish_reason") and prefixes.get(index):
            delta["content"] = prefixes.pop(index)


def is_valid_proxy_path(path):
    """Return whether path is a safe origin-form HTTP request target."""
    try:
        validate_relative_http_path(path, prefix_label="the upstream server")
        return True
    except ValueError:
        return False


def _has_control_chars(value):
    return any(ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f for ch in value)


def _single_header(headers, name):
    values = headers.get_all(name) or ()
    if len(values) > 1:
        raise ValueError(f"Multiple {name} headers are not allowed")
    return values[0] if values else None


def is_valid_loopback_host_header(value):
    """Return whether a Host header targets a loopback host with an optional valid port."""
    if not value or value.endswith(":") or _has_control_chars(value) or any(ch.isspace() for ch in value):
        return False
    try:
        parsed = urlsplit(f"http://{value}")
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        and parsed.username is None
        and parsed.password is None
        and parsed.path == ""
        and parsed.query == ""
        and parsed.fragment == ""
        and (port is None or 1 <= port <= 65535)
    )


def is_valid_loopback_origin(value):
    """Return whether an Origin header names a local HTTP loopback origin."""
    if not value or _has_control_chars(value) or any(ch.isspace() for ch in value):
        return False
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "http"
        and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        and parsed.username is None
        and parsed.password is None
        and parsed.path in ("", "/")
        and parsed.query == ""
        and parsed.fragment == ""
        and (port is None or 1 <= port <= 65535)
    )


def parse_content_length(value):
    """Parse Content-Length as a non-negative ASCII integer, or raise ValueError."""
    if value is None:
        return 0
    cleaned = value.strip()
    if not re.fullmatch(r"[0-9]+", cleaned):
        raise ValueError("invalid Content-Length")
    size = int(cleaned)
    if size < 0:
        raise ValueError("invalid Content-Length")
    return size


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, *_):
        pass

    def forward(self):
        try:
            host = _single_header(self.headers, "Host")
        except ValueError as error:
            self.send_error(400, str(error))
            return
        if host is None and getattr(self, "request_version", "") == "HTTP/1.1":
            self.send_error(400, "Missing Host header")
            return
        if host is not None and not is_valid_loopback_host_header(host):
            self.send_error(403, "Host header must be a loopback address")
            return
        try:
            origin = _single_header(self.headers, "Origin")
        except ValueError as error:
            self.send_error(400, str(error))
            return
        if origin is not None and not is_valid_loopback_origin(origin):
            self.send_error(403, "Cross-origin requests are not allowed")
            return
        headers = {}
        for key in ("Content-Type", "Authorization", "Accept"):
            try:
                value = _single_header(self.headers, key)
            except ValueError as error:
                self.send_error(400, str(error))
                return
            if value is not None:
                if _has_control_chars(value):
                    self.send_error(400, f"Invalid {key} header")
                    return
                headers[key] = value
        if not is_valid_proxy_path(self.path):
            self.send_error(400, "Invalid request path")
            return
        if "Transfer-Encoding" in self.headers:
            self.send_error(501, "Transfer-Encoding is not supported")
            return
        content_lengths = self.headers.get_all("Content-Length") or ()
        if len(content_lengths) > 1:
            self.send_error(400, "Multiple Content-Length headers are not allowed")
            return
        try:
            size = parse_content_length(content_lengths[0] if content_lengths else None)
        except ValueError:
            self.send_error(400, "Invalid Content-Length")
            return
        if size > MAX_REQUEST_BYTES:
            self.send_error(413, "Request body too large")
            return
        if self.command == "GET" and size > 0:
            self.send_error(400, "GET requests cannot include a body")
            return
        if size:
            body = self.rfile.read(size)
            if len(body) != size:
                self.send_error(400, "Incomplete request body")
                return
        else:
            body = None
        if getattr(self, "direct_taskscout_replies", False):
            if confirmation := direct_confirmation(self.path, body):
                content_type, payload = direct_response(*confirmation)
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                self.wfile.flush()
                print("TaskScout verified reply rendered directly", flush=True)
                return
        marker = reply_prefix(self.path, body, self.rules)
        request = urllib.request.Request(self.upstream + self.path, body, headers, method=self.command)
        try:
            response = _NO_REDIRECT_OPENER.open(request, timeout=120)
        except urllib.error.HTTPError as error:
            response = error
        except OSError:
            self.send_error(502, "LM Studio connection unavailable")
            return

        try:
            with response:
                try:
                    content_type = _single_header(response.headers, "Content-Type") or ""
                except ValueError:
                    self.send_error(502, "Invalid upstream response headers")
                    return
                if _has_control_chars(content_type):
                    self.send_error(502, "Invalid upstream response headers")
                    return
                media_type = content_type.split(";", 1)[0].strip().casefold()
                if media_type == "text/event-stream":
                    self.send_response(response.status)
                    if content_type:
                        self.send_header("Content-Type", content_type)
                    self.end_headers()
                    prefixes = {}
                    try:
                        for line in _iter_bounded_lines(response, MAX_RESPONSE_BYTES):
                            if marker and line.startswith(b"data: {"):
                                try:
                                    event = json.loads(line[6:])
                                    filter_stream_event(event, prefixes, marker)
                                    line = b"data: " + json.dumps(event).encode() + b"\n"
                                except (ValueError, TypeError, KeyError, AttributeError):
                                    pass
                            self.wfile.write(line)
                            self.wfile.flush()
                    except ValueError:
                        return
                else:
                    payload = response.read(MAX_RESPONSE_BYTES + 1)
                    if len(payload) > MAX_RESPONSE_BYTES:
                        self.send_error(502, "Upstream response too large")
                        return
                    if marker and response.status == 200:
                        try:
                            event = json.loads(payload)
                            choices = event.get("choices", ()) if isinstance(event, dict) else ()
                            if isinstance(choices, list):
                                for choice in choices:
                                    message = choice.get("message") if isinstance(choice, dict) else None
                                    if isinstance(message, dict) and isinstance(message.get("content"), str):
                                        message["content"] = message["content"].removeprefix(marker)
                            payload = json.dumps(event).encode()
                        except (ValueError, TypeError, KeyError, AttributeError):
                            pass
                    self.send_response(response.status)
                    if content_type:
                        self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            return

    do_GET = forward
    do_POST = forward


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("probe", help="inspect a synthetic post-tool reply")
    check.add_argument("--upstream", required=True, type=loopback_origin)
    check.add_argument("--model", required=True)
    serve = commands.add_parser("serve", help="run the loopback reply filter")
    serve.add_argument("--upstream", required=True, type=loopback_origin)
    serve.add_argument("--rules", required=True, type=Path)
    serve.add_argument("--port", type=int, default=1236)
    serve.add_argument("--direct-taskscout-replies", action="store_true", help="render verified standalone TaskScout results directly")
    args = parser.parse_args()
    try:
        if args.command == "probe":
            print(json.dumps(probe(args.upstream, args.model)))
        else:
            if not 1 <= args.port <= 65535:
                parser.error("--port must be between 1 and 65535")
            upstream_port = urlsplit(args.upstream).port
            if args.port == upstream_port:
                parser.error("the filter and upstream must use different ports")
            Handler.rules = load_rules(args.rules)
            Handler.upstream = args.upstream
            Handler.direct_taskscout_replies = args.direct_taskscout_replies
            ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    except (OSError, ValueError) as error:
        parser.exit(1, f"Reply filter: {error}\n")


if __name__ == "__main__":
    main()
