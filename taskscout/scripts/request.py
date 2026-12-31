#!/usr/bin/env python3
"""Small authenticated WingTask API client. Reads token from macOS Keychain."""
import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from urllib.parse import unquote, urlsplit

BASE = "https://app.wingtask.com/api/v1"
ALLOWED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
_ENCODED_CONTROL = re.compile(r"%(?:0[0-9a-f]|1[0-9a-f]|7f|[89][0-9a-f])", re.IGNORECASE)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP redirects so Bearer tokens are never forwarded off-origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def validate_relative_http_path(path, *, prefix_label="/api/v1"):
    """Validate an origin-form HTTP path against fragments, control chars, and traversal."""
    if not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
        raise ValueError(f"Path must begin with one slash and be relative to {prefix_label}.")
    if "\\" in path:
        raise ValueError("API path cannot contain backslashes.")
    if "#" in path:
        raise ValueError("Fragments are not valid API paths.")
    if any(ch.isspace() or ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f for ch in path):
        raise ValueError("API path cannot contain whitespace or control characters.")
    if _ENCODED_CONTROL.search(path):
        raise ValueError("API path cannot contain encoded control characters.")
    path_only = path.split("?", 1)[0]
    candidate = path_only
    for _ in range(4):
        if "\\" in candidate or any(ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f for ch in candidate):
            raise ValueError("API path cannot contain encoded backslashes or control characters.")
        if ".." in candidate.split("/"):
            raise ValueError("API path cannot contain '..' traversal segments.")
        decoded = unquote(candidate)
        if decoded == candidate:
            break
        candidate = decoded
    else:
        if "\\" in candidate or any(ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f for ch in candidate):
            raise ValueError("API path cannot contain encoded backslashes or control characters.")
        if ".." in candidate.split("/"):
            raise ValueError("API path cannot contain '..' traversal segments.")
    return path


def validate_request_target(method, path):
    """Validate the HTTP method and relative WingTask API path."""
    upper_method = method.upper()
    if upper_method not in ALLOWED_METHODS:
        raise ValueError(f"Unsupported HTTP method: {method}. Use GET, POST, PUT, PATCH, or DELETE.")
    return upper_method, validate_relative_http_path(path)


def read_bounded_body(stream, limit=MAX_RESPONSE_BYTES):
    """Read a response stream up to limit bytes, raising ValueError if exceeded."""
    payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ValueError(f"WingTask response exceeded {limit} bytes.")
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("method", help="HTTP method, such as GET, POST, PATCH, DELETE")
    parser.add_argument("path", help="API path, such as /tasks or /me")
    parser.add_argument("--json", dest="payload", help="JSON request body")
    args = parser.parse_args()

    if sys.platform != "darwin":
        sys.exit("WingTask credentials must be read from macOS Keychain.")
    try:
        method, path = validate_request_target(args.method, args.path)
    except ValueError as exc:
        sys.exit(str(exc))
    token = None
    # Keychain Access may index the item by service or by visible label.
    for selector in ("-s", "-l"):
        result = subprocess.run(
            ["security", "find-generic-password", selector, "wingtask-api-token", "-w"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=15,
        )
        if result.returncode == 0:
            token = result.stdout.rstrip("\n")
            break
    if not token:
        sys.exit("No WingTask token found in macOS Keychain as a generic password named wingtask-api-token.")
    if any(ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f for ch in token):
        sys.exit("WingTask token in macOS Keychain contains invalid control characters.")

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    data = None
    if args.payload is not None:
        try:
            data = json.dumps(json.loads(args.payload)).encode("utf-8")
        except json.JSONDecodeError as exc:
            sys.exit(f"Invalid JSON body: {exc}")
        headers["Content-Type"] = "application/json"

    target = BASE + path
    parsed = urlsplit(target)
    if parsed.scheme != "https" or parsed.netloc != "app.wingtask.com":
        sys.exit("WingTask requests must target https://app.wingtask.com.")
    request = urllib.request.Request(target, data=data, headers=headers,
                                     method=method)
    try:
        with _NO_REDIRECT_OPENER.open(request, timeout=30) as response:
            body = read_bounded_body(response).decode("utf-8")
            if body:
                try:
                    print(json.dumps(json.loads(body), ensure_ascii=False, indent=2))
                except json.JSONDecodeError:
                    print(body)
            else:
                print("{}")
    except ValueError as exc:
        sys.exit(str(exc))
    except urllib.error.HTTPError as exc:
        try:
            body = read_bounded_body(exc).decode("utf-8", errors="replace")
        except ValueError as size_exc:
            sys.exit(str(size_exc))
        try:
            detail = json.dumps(json.loads(body), ensure_ascii=False)
        except json.JSONDecodeError:
            detail = body
        request_id = exc.headers.get("X-Request-Id", "")
        retry_after = exc.headers.get("Retry-After", "")
        extra = []
        if request_id:
            extra.append(f"X-Request-Id={request_id}")
        if retry_after:
            extra.append(f"Retry-After={retry_after}")
        suffix = f" ({', '.join(extra)})" if extra else ""
        sys.exit(f"WingTask returned HTTP {exc.code}{suffix}: {detail}")
    except urllib.error.URLError as exc:
        sys.exit(f"WingTask request failed: {exc.reason}")


if __name__ == "__main__":
    main()
