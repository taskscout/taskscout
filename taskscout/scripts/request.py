#!/usr/bin/env python3
"""Small authenticated WingTask API client. Reads token from macOS Keychain."""
import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request

BASE = "https://app.wingtask.com/api/v1"
ALLOWED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})


def validate_request_target(method, path):
    """Validate the HTTP method and relative WingTask API path."""
    upper_method = method.upper()
    if upper_method not in ALLOWED_METHODS:
        raise ValueError(f"Unsupported HTTP method: {method}. Use GET, POST, PUT, PATCH, or DELETE.")
    if not path.startswith("/") or path.startswith("//"):
        raise ValueError("Path must begin with one slash and be relative to /api/v1.")
    if "#" in path:
        raise ValueError("Fragments are not valid API paths.")
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7f for ch in path):
        raise ValueError("API path cannot contain whitespace or control characters.")
    if ".." in path.split("?", 1)[0].split("/"):
        raise ValueError("API path cannot contain '..' traversal segments.")
    return upper_method, path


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
            capture_output=True, text=True, check=False,
        )
        if result.returncode == 0:
            token = result.stdout.rstrip("\n")
            break
    if not token:
        sys.exit("No WingTask token found in macOS Keychain as a generic password named wingtask-api-token.")

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    data = None
    if args.payload is not None:
        try:
            data = json.dumps(json.loads(args.payload)).encode("utf-8")
        except json.JSONDecodeError as exc:
            sys.exit(f"Invalid JSON body: {exc}")
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(BASE + path, data=data, headers=headers,
                                     method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8")
            if body:
                try:
                    print(json.dumps(json.loads(body), ensure_ascii=False, indent=2))
                except json.JSONDecodeError:
                    print(body)
            else:
                print("{}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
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
