#!/usr/bin/env python3
"""Find Taskwarrior records by a title phrase and return their stored fields."""

import argparse
import json
import subprocess
import sys

from lookup_aliases import alias_key, alias_map, glossary_path, read_glossary, words

TASK = "task"


def contains(tokens, phrase):
    return any(tokens[i:i + len(phrase)] == phrase for i in range(len(tokens)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phrase", help="A title or distinctive phrase")
    parser.add_argument("--status", choices=("completed", "deleted"), help="search closed tasks in this status")
    args = parser.parse_args()
    phrase = words(args.phrase)
    if not phrase:
        parser.error("phrase must contain at least one word or number")

    subprocess.run([TASK, "sync"], check=True, stdout=sys.stderr, timeout=30)
    status_filter = f"status:{args.status}" if args.status else "( +PENDING or +WAITING )"
    result = subprocess.run(
        [TASK, "rc.json.array=on", "rc.context=none", status_filter, "export"],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        timeout=30,
    )
    tasks = json.loads(result.stdout)
    matches = [task for task in tasks if contains(words(task["description"]), phrase)]
    if not matches:
        try:
            aliases = alias_map(read_glossary(glossary_path()))
        except (OSError, ValueError) as error:
            print(f"Could not read private lookup aliases: {error}", file=sys.stderr)
            aliases = alias_map({})
        if key := alias_key(phrase, aliases):
            matches = [
                task for task in tasks
                if (title := alias_key(words(task["description"]), aliases)) and contains(title, key)
            ]
    fields = ("uuid", "description", "status", "due", "scheduled", "wait", "end")
    matches = [{key: task[key] for key in fields if key in task} for task in matches]
    print(json.dumps(matches, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
