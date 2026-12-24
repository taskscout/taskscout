#!/usr/bin/env python3
"""Find Taskwarrior records by a title phrase and return their stored fields."""

import argparse
import json
import subprocess
import sys
import unicodedata

from lookup_aliases import alias_key, alias_map, glossary_path, read_glossary, words

TASK = "task"


STOPWORDS = frozenset({
    "a", "an", "and", "at", "by", "for", "from", "in", "into",
    "my", "of", "on", "or", "our", "that", "the", "this", "to", "with",
})


def contains(tokens, phrase):
    return any(tokens[i:i + len(phrase)] == phrase for i in range(len(tokens)))


def accent_folded_words(text):
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return words("".join(char for char in decomposed if not unicodedata.combining(char)))


def normalize_term(word):
    """Strip common English inflections while keeping short roots intact."""
    if len(word) < 4:
        return word
    if word.endswith(("ies", "ied")) and len(word) >= 5:
        return word[:-3] + "y"
    if word.endswith("ing") and len(word) >= 6:
        stem = word[:-3]
        return stem[:-1] if len(stem) >= 4 and stem[-1] == stem[-2] else stem
    if word.endswith("ed") and len(word) >= 5:
        stem = word[:-2]
        return stem[:-1] if len(stem) >= 4 and stem[-1] == stem[-2] else stem
    if word.endswith(("ches", "shes", "xes", "zes", "ses")) and len(word) >= 5:
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us")):
        return word[:-1]
    return word


def expanded_terms(tokens, aliases):
    terms = set()
    for word in tokens:
        terms.add(normalize_term(word))
        for canonical in aliases.get((word,), ()):
            terms.add(normalize_term(canonical))
    return terms


def fallback_term_matches(titles, query, aliases):
    query_words = accent_folded_words(query)
    content_words = [word for word in query_words if word not in STOPWORDS] or list(query_words)
    query_terms = [
        {normalize_term(word), *(normalize_term(c) for c in aliases.get((word,), ()))}
        for word in content_words
    ]
    if not query_terms:
        return []
    scored = []
    for task, title in titles:
        title_terms = expanded_terms(accent_folded_words(title), aliases)
        hits = sum(1 for variants in query_terms if variants & title_terms)
        if hits:
            scored.append((hits, task))
    full = [task for hits, task in scored if hits == len(query_terms)]
    if full:
        return full
    if len(query_terms) >= 3:
        threshold = max(2, (len(query_terms) * 2 + 2) // 3)
        partial = [(hits, task) for hits, task in scored if hits >= threshold]
        if partial:
            partial.sort(key=lambda item: -item[0])
            return [task for _, task in partial]
    return []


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
    aliases = alias_map({})
    if not matches:
        try:
            aliases = alias_map(read_glossary(glossary_path()))
        except (OSError, ValueError) as error:
            print(f"Could not read private lookup aliases: {error}", file=sys.stderr)
        if key := alias_key(phrase, aliases):
            matches = [
                task for task, title in titles
                if (alias := alias_key(words(title), aliases)) and contains(alias, key)
            ]
    if not matches and (folded_phrase := accent_folded_words(query)):
        matches = [
            task for task, title in titles if contains(accent_folded_words(title), folded_phrase)
        ]
    if not matches:
        matches = fallback_term_matches(titles, query, aliases)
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
