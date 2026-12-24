#!/usr/bin/env python3
"""Find Taskwarrior records by a title phrase and return their stored fields."""

import argparse
import json
import subprocess
import sys
import unicodedata

from lookup_aliases import alias_key, alias_map, glossary_path, read_glossary, words

TASK = "task"


def contains(tokens, phrase):
    return any(tokens[i:i + len(phrase)] == phrase for i in range(len(tokens)))


def accent_folded_words(text):
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return words("".join(char for char in decomposed if not unicodedata.combining(char)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phrase", help="A title or distinctive phrase")
    parser.add_argument("--status", choices=("completed", "deleted"), help="search closed tasks in this status")
    args = parser.parse_args()
    query = unicodedata.normalize("NFC", args.phrase)
    phrase = words(query)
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
    titles = [(task, unicodedata.normalize("NFC", task["description"])) for task in tasks]
    matches = [task for task, title in titles if contains(words(title), phrase)]
    if not matches:
        try:
            aliases = alias_map(read_glossary(glossary_path()))
        except (OSError, ValueError) as error:
            print(f"Could not read private lookup aliases: {error}", file=sys.stderr)
            aliases = alias_map({})
        if key := alias_key(phrase, aliases):
            matches = [
                task for task, title in titles
                if (alias := alias_key(words(title), aliases)) and contains(alias, key)
            ]
    if not matches and (folded_phrase := accent_folded_words(query)):
        matches = [
            task for task, title in titles if contains(accent_folded_words(title), folded_phrase)
        ]
    fields = (
        "uuid", "description", "status", "project", "tags", "priority",
        "due", "scheduled", "wait", "start", "end",
        "iter", "iter_type", "recur", "parent", "depends", "annotations",
    )
    matches = [{key: task[key] for key in fields if key in task} for task in matches]
    print(json.dumps(matches, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
