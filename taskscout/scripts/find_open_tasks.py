#!/usr/bin/env python3
"""Find open Taskwarrior records by a title phrase and return their stored fields."""

import argparse
import json
import re
import subprocess
import sys

TASK = "task"


def words(text):
    return re.findall(r"[^\W_]+", text.casefold())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phrase", help="A title or distinctive phrase")
    args = parser.parse_args()
    phrase = words(args.phrase)
    if not phrase:
        parser.error("phrase must contain at least one word or number")

    subprocess.run([TASK, "sync"], check=True, stdout=sys.stderr, timeout=30)
    result = subprocess.run(
        [TASK, "rc.json.array=on", "rc.context=none", "( status:pending or status:waiting )", "export"],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        timeout=30,
    )
    matches = []
    for task in json.loads(result.stdout):
        title = words(task["description"])
        if any(title[i:i + len(phrase)] == phrase for i in range(len(title))):
            matches.append({key: task[key] for key in ("uuid", "description", "status")})
    print(json.dumps(matches, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
