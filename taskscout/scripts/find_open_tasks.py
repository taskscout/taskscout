#!/usr/bin/env python3
"""Find Taskwarrior records by a title phrase and return their stored fields."""

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata

from lookup_aliases import alias_key, alias_map, glossary_path, read_glossary, task_error_detail, words
from task_runner import run_task_command

TASK = "task"


STOPWORDS = frozenset({
    "a", "already", "am", "an", "and", "are", "at", "be", "been", "by",
    "for", "from", "had", "has", "have", "i", "in", "into", "is", "it",
    "its", "just", "me", "my", "of", "on", "or", "our", "that", "the",
    "this", "to", "was", "we", "were", "with", "you", "your",
})
CONTRACTION_SUFFIX = re.compile(r"['’](?:s|ve|m|d|ll|re)\b", re.IGNORECASE)

# Map common irregular past/participle verb forms to their base lemmas so
# completion reports like "I ground my heels" match open tasks like "Grind heels".
IRREGULAR_LEMMAS = {
    "aged": "age", "aging": "age",
    "ate": "eat", "eaten": "eat",
    "beat": "beat", "beaten": "beat",
    "became": "become",
    "began": "begin", "begun": "begin",
    "bent": "bend",
    "bit": "bite", "bitten": "bite",
    "bled": "bleed",
    "blew": "blow", "blown": "blow",
    "bore": "bear", "borne": "bear",
    "bought": "buy",
    "bound": "bind",
    "bred": "breed",
    "broke": "break", "broken": "break",
    "brought": "bring",
    "built": "build",
    "burnt": "burn",
    "came": "come",
    "caught": "catch",
    "chose": "choose", "chosen": "choose",
    "clung": "cling",
    "crept": "creep",
    "dealt": "deal",
    "did": "do", "done": "do",
    "dove": "dive",
    "drank": "drink", "drunk": "drink",
    "dreamt": "dream",
    "drew": "draw", "drawn": "draw",
    "drove": "drive", "driven": "drive",
    "dug": "dig",
    "dyed": "dye", "dying": "die",
    "fed": "feed",
    "fell": "fall", "fallen": "fall",
    "felt": "feel",
    "fled": "flee",
    "flew": "fly", "flown": "fly",
    "flung": "fling",
    "forbade": "forbid", "forbidden": "forbid",
    "forgot": "forget", "forgotten": "forget",
    "forgave": "forgive", "forgiven": "forgive",
    "fought": "fight",
    "found": "find",
    "froze": "freeze", "frozen": "freeze",
    "gave": "give", "given": "give",
    "gone": "go", "went": "go",
    "got": "get", "gotten": "get",
    "grew": "grow", "grown": "grow",
    "ground": "grind",
    "had": "have",
    "heard": "hear",
    "held": "hold",
    "hid": "hide", "hidden": "hide",
    "hung": "hang",
    "iced": "ice", "icing": "ice",
    "kept": "keep",
    "knelt": "kneel",
    "knew": "know", "known": "know",
    "laid": "lay",
    "lain": "lie", "lay": "lie", "lied": "lie", "lying": "lie",
    "leapt": "leap",
    "learnt": "learn",
    "led": "lead",
    "left": "leave",
    "lent": "lend",
    "lit": "light",
    "lost": "lose",
    "made": "make",
    "meant": "mean",
    "met": "meet",
    "mown": "mow",
    "overcame": "overcome",
    "overslept": "oversleep",
    "owed": "owe", "owing": "owe",
    "paid": "pay",
    "pled": "plead",
    "prepaid": "prepay",
    "proven": "prove",
    "ran": "run",
    "rang": "ring", "rung": "ring",
    "rebuilt": "rebuild",
    "redid": "redo", "redone": "redo",
    "repaid": "repay",
    "resold": "resell",
    "retold": "retell",
    "rewrote": "rewrite", "rewritten": "rewrite",
    "rode": "ride", "ridden": "ride",
    "rose": "rise", "risen": "rise",
    "said": "say",
    "sang": "sing", "sung": "sing",
    "sank": "sink", "sunk": "sink",
    "sat": "sit",
    "saw": "see", "seen": "see",
    "sent": "send",
    "sewn": "sew",
    "shook": "shake", "shaken": "shake",
    "shot": "shoot",
    "shown": "show",
    "shrank": "shrink", "shrunk": "shrink",
    "slain": "slay", "slew": "slay",
    "slept": "sleep",
    "slid": "slide",
    "slung": "sling",
    "snuck": "sneak",
    "sold": "sell",
    "sought": "seek",
    "sown": "sow",
    "spat": "spit",
    "spelt": "spell",
    "spent": "spend",
    "sped": "speed",
    "spoilt": "spoil",
    "spoke": "speak", "spoken": "speak",
    "sprang": "spring", "sprung": "spring",
    "spun": "spin",
    "stank": "stink", "stunk": "stink",
    "stood": "stand",
    "stole": "steal", "stolen": "steal",
    "struck": "strike",
    "strung": "string",
    "stuck": "stick",
    "stung": "sting",
    "swam": "swim", "swum": "swim",
    "swept": "sweep",
    "swore": "swear", "sworn": "swear",
    "swung": "swing",
    "taught": "teach",
    "thought": "think",
    "threw": "throw", "thrown": "throw",
    "tied": "tie", "tying": "tie",
    "told": "tell",
    "took": "take", "taken": "take",
    "tore": "tear", "torn": "tear",
    "understood": "understand",
    "undertook": "undertake", "undertaken": "undertake",
    "undid": "undo", "undone": "undo",
    "used": "use", "using": "use",
    "wept": "weep",
    "withdrew": "withdraw", "withdrawn": "withdraw",
    "woke": "wake", "woken": "wake",
    "won": "win",
    "wore": "wear", "worn": "wear",
    "wound": "wind",
    "wove": "weave", "woven": "weave",
    "wrote": "write", "written": "write",
    "wrung": "wring",
}


def task_sort_key(row):
    return (-float(row.get("urgency", 0)), row.get("due", "9999"), row["description"].casefold(), row["uuid"])


def contains(tokens, phrase):
    return any(tokens[i:i + len(phrase)] == phrase for i in range(len(tokens)))


def fold_text(text):
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def accent_folded_words(text):
    return words(fold_text(CONTRACTION_SUFFIX.sub("", text)))


def load_aliases():
    try:
        return alias_map(read_glossary(glossary_path()))
    except (OSError, ValueError) as error:
        print(f"Could not read private lookup aliases: {error}", file=sys.stderr)
        return alias_map({})


def _inflection_stems(word):
    """Return the normalized stem and plausible alternate base forms for -ing/-ed words."""
    for suffix, min_len in (("ing", 6), ("ed", 5)):
        if len(word) >= min_len and word.endswith(suffix) and not (suffix == "ed" and word.endswith("ied")):
            stem = word[:-len(suffix)]
            if len(stem) >= 4 and stem[-1] == stem[-2]:
                return stem[:-1], (stem,)
            return stem, (stem + "e",)
    return None, ()


def normalize_term(word):
    """Strip common English inflections while keeping short roots intact."""
    if len(word) < 4:
        return word
    if word.endswith(("ies", "ied")) and len(word) >= 5:
        return word[:-3] + "y"
    stem, _ = _inflection_stems(word)
    if stem is not None:
        return stem
    if word.endswith(("ches", "shes", "xes", "zes", "ses")) and len(word) >= 5:
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us")):
        return word[:-1]
    return word


def term_variants(word, aliases):
    variants = {normalize_term(word)}
    _, extra = _inflection_stems(word)
    variants.update(extra)
    if lemma := IRREGULAR_LEMMAS.get(word):
        variants.add(lemma)
    for canonical in aliases.get((word,), ()):
        variants.add(normalize_term(canonical))
    return variants


def expanded_terms(tokens, aliases):
    terms = set()
    for word in tokens:
        terms.update(term_variants(word, aliases))
    return terms


def fallback_term_matches(titles, query, aliases):
    query_words = accent_folded_words(query)
    content_words = [word for word in query_words if word not in STOPWORDS] or list(query_words)
    query_terms = [term_variants(word, aliases) for word in content_words]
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


def match_tasks(tasks, query):
    query = unicodedata.normalize("NFC", query)
    phrase = words(query)
    if not phrase:
        raise ValueError("phrase must contain at least one word or number")
    if not tasks:
        return []
    titles = [(task, unicodedata.normalize("NFC", task["description"])) for task in tasks]
    matches = [task for task, title in titles if contains(words(title), phrase)]
    aliases = alias_map({})
    if not matches:
        aliases = load_aliases()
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
    return matches


def _run_task(*args, fallback):
    """Run Taskwarrior and raise a clean ValueError without override chatter on failure."""
    result = run_task_command(TASK, args, timeout=30)
    if result.returncode:
        raise ValueError(task_error_detail(result.stderr, result.stdout, fallback))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phrase", help="A title or distinctive phrase")
    parser.add_argument("--status", choices=("completed", "deleted"), help="search closed tasks in this status")
    args = parser.parse_args()
    query = unicodedata.normalize("NFC", args.phrase)
    if not words(query):
        parser.error("phrase must contain at least one word or number")

    if os.environ.get("TASKSCOUT_SYNC", os.environ.get("TASKWARRIOR_SKILL_SYNC")) != "off":
        try:
            _run_task("sync", fallback="")
        except ValueError as error:
            detail = str(error)
            raise ValueError(f"Taskwarrior sync failed: {detail}" if detail else "Taskwarrior sync failed.") from None
    status_filter = f"status:{args.status}" if args.status else "( +PENDING or +WAITING )"
    result = _run_task(
        "rc.json.array=on", "rc.context=none", status_filter, "export",
        fallback="Taskwarrior export failed.",
    )
    tasks = json.loads(result.stdout)
    if args.status:
        tasks.sort(key=lambda r: (r.get("end") or r.get("modified") or "", r["uuid"]), reverse=True)
    else:
        tasks.sort(key=task_sort_key)
    matches = match_tasks(tasks, query)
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
