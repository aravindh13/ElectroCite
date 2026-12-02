"""Conservative spelling correction against the textbooks' own vocabulary. No LLM call.

Only lowercase or Capitalised words of 4+ letters that the textbooks never use are candidates.
Abbreviations (AC, VCE, hFE), part numbers (2N3904) and anything the books contain are left
alone. A word is replaced only when one textbook word is clearly the closest; otherwise it is
kept and reported as uncertain, so a question is never silently turned into another one.
"""

import difflib
import re
from collections import Counter

ACCEPT = 0.84  # min similarity to replace (calibrated: "mobile"->"mile" is 0.80, rejected)
MARGIN = 0.03  # best match must beat the runner-up by this much
SUGGEST = 0.75  # weaker matches are only offered as "did you mean"
COMMON = 100  # a 3-letter typo is only fixed by a letter swap to a word this frequent
WORD = re.compile(r"(?<![\w(])[A-Za-z]+(?![\w(])")
PHRASES = [  # possessives the word-level pass cannot restore, and trailing chat filler
    (re.compile(r"\bohms?\s+law", re.I), "Ohm's law"),
    (re.compile(r"\bkirchh?off'?s?\s+(current|voltage|laws?)", re.I), r"Kirchhoff's \1"),
    # chat filler at the end ("... DC man") drags the reranker score below the evidence gate
    (re.compile(r"[\s,]+(?:man|bro|dude|pls|plz|please|yaar|sir)[\s.!?]*$", re.I), ""),
]


def vocabulary(texts) -> Counter:
    vocab = Counter()
    for text in texts:
        vocab.update(re.findall(r"[a-z]+", text.lower()))
    return vocab


def british(word: str) -> str:
    """The American spelling of a British one (colour, analyse, realise), else the word."""
    return re.sub(r"(?<=[a-z]{2})(?:our|yse|ise|isation)$",
                  lambda m: {"our": "or", "yse": "yze", "ise": "ize"}.get(m[0], "ization"), word)


def correct(question: str, vocab: Counter) -> tuple[str, dict[str, list[str]]]:
    """Returns (corrected question, {unrecognised word: suggestions}) for words left as is."""
    uncertain: dict[str, list[str]] = {}

    def fix(m: re.Match) -> str:
        word = m[0]
        lower = word.lower()
        if word[1:] != word[1:].lower() or lower in vocab or british(lower) in vocab:
            return word
        if len(word) < 4:  # too short to fuzzy-match; only a letter swap like "nad" -> "and"
            swaps = [w for w in vocab if vocab[w] >= COMMON and sorted(w) == sorted(lower)]
            return swaps[0] if len(word) == 3 and len(swaps) == 1 else word
        scored = sorted(
            ((difflib.SequenceMatcher(None, lower, w).ratio(), w)
             for w in difflib.get_close_matches(lower, vocab, n=3, cutoff=SUGGEST)),
            reverse=True,
        )
        best = scored[0] if scored else (0.0, "")
        runner_up = scored[1][0] if len(scored) > 1 else 0.0
        if best[0] >= ACCEPT and best[0] - runner_up >= MARGIN:
            return best[1].capitalize() if word[0].isupper() else best[1]
        if scored:  # a near-miss worth asking about; a word with no match is just unknown
            uncertain[word] = [w for _, w in scored]
        return word

    text = WORD.sub(fix, question)
    for pattern, replacement in PHRASES:
        text = pattern.sub(replacement, text)
    return text, uncertain
