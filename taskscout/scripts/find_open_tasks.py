#!/usr/bin/env python3
"""Find Taskwarrior records by a title phrase and return their stored fields."""

import argparse
import json
import re
import subprocess
import sys
import unicodedata

from lookup_aliases import alias_key, alias_map, glossary_path, read_glossary, words

TASK = "task"


STOPWORDS = frozenset({
    "a", "an", "and", "at", "by", "for", "from", "i", "in", "into",
    "my", "of", "on", "or", "our", "that", "the", "this", "to", "with",
})
CONTRACTION_SUFFIX = re.compile(r"['’](?:s|ve|m|d|ll|re)\b", re.IGNORECASE)

# Map common irregular past/participle verb forms to their base lemmas so
# completion reports like "I ground my heels" match open tasks like "Grind heels".
IRREGULAR_LEMMAS = {
    "ate": "eat", "eaten": "eat",
    "beat": "beat", "beaten": "beat",
    "became": "become",
    "began": "begin", "begun": "begin",
    "bent": "bend",
    "bit": "bite", "bitten": "bite",
    "bled": "bleed",
    "blew": "blow", "blown": "blow",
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
    "crept": "creep",
    "dealt": "deal",
    "did": "do", "done": "do",
    "drank": "drink", "drunk": "drink",
    "dreamt": "dream",
    "drew": "draw", "drawn": "draw",
    "drove": "drive", "driven": "drive",
    "dug": "dig",
    "fed": "feed",
    "fell": "fall", "fallen": "fall",
    "felt": "feel",
    "fled": "flee",
    "flew": "fly", "flown": "fly",
    "forgot": "forget", "forgotten": "forget",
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
    "kept": "keep",
    "knelt": "kneel",
    "knew": "know", "known": "know",
    "laid": "lay",
    "lain": "lie", "lay": "lie",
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
    "paid": "pay",
    "ran": "run",
    "rang": "ring", "rung": "ring",
    "rode": "ride", "ridden": "ride",
    "rose": "rise", "risen": "rise",
    "said": "say",
    "sang": "sing", "sung": "sing",
    "sank": "sink", "sunk": "sink",
    "sat": "sit",
    "saw": "see", "seen": "see",
    "sent": "send",
    "shook": "shake", "shaken": "shake",
    "shot": "shoot",
    "shrank": "shrink", "shrunk": "shrink",
    "slept": "sleep",
    "slid": "slide",
    "sold": "sell",
    "sought": "seek",
    "spelt": "spell",
    "spent": "spend",
    "sped": "speed",
    "spoilt": "spoil",
    "spoke": "speak", "spoken": "speak",
    "spun": "spin",
    "stank": "stink", "stunk": "stink",
    "stood": "stand",
    "stole": "steal", "stolen": "steal",
    "struck": "strike",
    "stuck": "stick",
    "swam": "swim", "swum": "swim",
    "swept": "sweep",
    "swung": "swing",
    "taught": "teach",
    "threw": "throw", "thrown": "throw",
    "told": "tell",
    "took": "take", "taken": "take",
    "tore": "tear", "torn": "tear",
    "understood": "understand",
    "used": "use", "using": "use",
    "wept": "weep",
    "woke": "wake", "woken": "wake",
    "won": "win",
    "wore": "wear", "worn": "wear",
    "wound": "wind",
    "wrote": "write", "written": "write",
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phrase", help="A title or distinctive phrase")
    parser.add_argument("--status", choices=("completed", "deleted"), help="search closed tasks in this status")
    args = parser.parse_args()
    query = unicodedata.normalize("NFC", args.phrase)
    if not words(query):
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
