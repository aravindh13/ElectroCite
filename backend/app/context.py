"""Context engineering: what the LLM sees for each kind of question. Pure functions, no I/O.

The prompt is built from labelled sections in a fixed order. Only textbook passages are
evidence; the previous student question is there to resolve "it"/"its", never to be cited,
and earlier assistant answers are never included.
"""

import re

from app.ingest.chunk import Chunk

COMPARISON = re.compile(r"\b(differ\w*|compar\w*|vs\.?|versus|distinguish)\b", re.I)
DEFINITION = re.compile(
    r"^\s*(what\s+(is|are)\b|define\b|meaning\s+of\b)|\bwhat\s+does\b.*\bmean", re.I
)

# Part numbers as students type them. Matched whole: 2N3905 is never read as 2N3904.
PART = re.compile(
    r"(?<![A-Za-z0-9])(?:P?2N\d{3,4}A?|1N\d{3,4}[A-Z]?|BC\d{3}[A-C]?|BD\d{3}|LM\d{2,4}[A-Z]?|"
    r"NDS\d{4}A?|TIP\d{2,3}[A-C]?|IRFZ?\d{2,4}[A-Z]?|NE5\d{2}|TL0\d{2}|[uµ]A741)(?![A-Za-z0-9])",
    re.I,
)
TAMIL = re.compile("[஀-௿]")
BOTH_LANGUAGES = re.compile(
    r"\b(?:both\s+languages|english\s+and\s+tamil|tamil\s+and\s+english|bilingual)\b", re.I
)
IN_TAMIL = re.compile(r"\b(?:in|into)\s+tamil\b|தமிழில்", re.I)
IN_ENGLISH = re.compile(r"\b(?:in|into)\s+english\b", re.I)
LANGUAGE_REQUEST = re.compile(
    r"\s*(?:\b(?:in|into)\s+(?:both\s+(?:english\s+and\s+tamil|languages)|english\s+and\s+tamil|"
    r"tamil\s+and\s+english|tamil|english)\b|\bbilingual(?:ly)?\b|தமிழில்)",
    re.I,
)
MATH = re.compile(r"\$\$(.+?)\$\$|\$([^$\n]+?)\$", re.S)

_KEEP = (
    "Keep every formula, variable name, symbol, unit, number, part number, LaTeX expression and "
    "citation ID exactly as written; never translate or transliterate them."
)
LANGUAGE_LINES = {
    "ta": "Write in Tamil. Give each technical term in English in brackets the first time. "
          + _KEEP,
    "both": "Write the explanation twice: first under the heading **English**, then under the "
            "heading **தமிழ்** in Tamil, saying the same thing with the same citations and "
            "formulas. In the Tamil part give each technical term in English in brackets the "
            "first time. " + _KEEP,
}


def find_parts(text: str) -> list[str]:
    """Part numbers in the order written, upper-cased, once each."""
    found = (m[0].replace("µ", "U").upper() for m in PART.finditer(text))
    return list(dict.fromkeys(found))


def detect_language(question: str, requested: str = "auto") -> str:
    """en | ta | both. An explicit choice wins; "auto" reads the question."""
    if requested != "auto":
        return requested
    if BOTH_LANGUAGES.search(question):
        return "both"
    if IN_TAMIL.search(question):
        return "ta"
    if IN_ENGLISH.search(question):
        return "en"
    return "ta" if TAMIL.search(question) else "en"


def strip_language(question: str) -> str:
    """The question without "in Tamil": that is an instruction, not something to search for."""
    return LANGUAGE_REQUEST.sub("", question).strip(" ,.") or question


def _math(text: str) -> set[str]:
    return {re.sub(r"\s+", "", a or b) for a, b in MATH.findall(text)}


def language_problem(answer: str, language: str, source: str) -> str | None:
    """Mechanical checks only; whether the Tamil is correct cannot be checked here."""
    if language == "en":
        return None
    if invented := set(find_parts(answer)) - set(find_parts(source)):
        return f"part number not in the question or evidence: {sorted(invented)}"
    if not TAMIL.search(answer):
        return "no Tamil text"
    if any(TAMIL.search(m) for m in _math(answer)):
        return "Tamil inside a formula"
    if language == "both":
        start = answer.rfind("\n", 0, TAMIL.search(answer).start()) + 1
        english, tamil = answer[:start], answer[start:]
        if len(re.findall(r"[A-Za-z]{3,}", english)) < 5:
            return "no English section"
        if _math(tamil) - _math(english):
            return "a formula differs between the two sections"
    return None


# Instructions that change with the task; the fixed rules stay in the system prompt.
TASK_LINES = {
    "definition": "Give a precise definition first, then a short explanation and the governing "
                  "equation if the evidence has one.",
    "explanation": "Explain step by step: what happens, why, and the conditions under which "
                   "it holds.",
    "comparison": "Compare the items point by point (a Markdown table is fine), citing evidence "
                  "for each side. If one side has no evidence, say so.",
    "formula": "Give the formula, define every variable with its unit, and state when it "
               "applies.",
    "numerical": "Explain the verified calculation. Do not calculate or change any number.",
    "mixed": "Explain the concept only. Do not calculate: the verified result is shown to the "
             "student separately.",
    "component": "Describe the component for a student: what it is, how it works, and the "
                 "figures asked about. Keep different part numbers strictly apart.",
}

PRONOUN = re.compile(
    r"\b(it|its|this|that|they|them|their|these|those|which\s+one|the\s+(same|other|former|"
    r"latter))\b",
    re.I,
)
CONTINUATION = re.compile(r"^\s*(and|also|what\s+about|how\s+about)\b", re.I)
# Words that carry no topic of their own: a question made only of these needs a previous one.
GENERIC = set("""
a an the is are was were be been do does did can could should would will shall may might must
what why how when where which who whom whose explain describe define give list state show tell
me us about more detail details further again please example examples application applications
use uses used advantage advantages disadvantage disadvantages limitation limitations drawback
drawbacks merit merits demerit demerits significance importance important work works working
mean means meaning happen happens affect affects effect effects of in on for to with from by at
as and or but not no if then than so also its it this that they them their these those same
case cases type types kind kinds why note notes simple simply briefly short brief long
you your one ones only give provide
""".split())


def task_type(question: str, route: str) -> str:
    if route in ("numerical", "unsupported"):
        return "numerical"
    if route in ("mixed", "formula"):
        return route
    if COMPARISON.search(question):
        return "comparison"
    if DEFINITION.search(question):
        return "definition"
    return "explanation"


def content_words(question: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]+", question.lower()) if w not in GENERIC and len(w) > 2]


def resolve_follow_up(question: str, previous: str | None) -> tuple[str, str | None, bool]:
    """(retrieval query, previous question it follows up on, ambiguous). Deterministic.

    A follow-up leans on the previous question: it starts with "and/also/what about", has no
    topic word of its own, or refers back ("its", "which one") with at most two topic words."""
    words = content_words(question)
    refers = bool(PRONOUN.search(question))
    # a part number or Tamil text names its own subject, although it yields no English words
    named = bool(find_parts(question) or TAMIL.search(question))
    leans = CONTINUATION.search(question) or (
        not named and (not words or (refers and len(words) <= 2))
    )
    if previous and leans:
        return f"{previous} {question}", previous, False
    asks = refers or re.search(r"examples?", question, re.I)  # needs something to be about
    return question, None, bool(asks) and not words and not named


def select_evidence(hits: list[tuple[Chunk, float]], task: str, gate: float, support: float):
    """Relevance, not length, decides what goes in. Whether to answer at all is the caller's
    check of the best hit against the gate. Behind an accepted hit, the next two ranks may
    support it from a lower floor; further down only passages that pass the gate stay.
    Definitions and formulas need fewer."""
    kept = [h for i, h in enumerate(hits) if h[1] >= (min(support, gate) if i < 3 else gate)]
    kept = kept or hits[:1]
    return kept[:3] if task in ("definition", "formula") else kept


def compact(text: str) -> str:
    """Collapse runs of spaces and blank lines. Every character of every equation stays."""
    return re.sub(r"[ \t]+", " ", re.sub(r"\s*\n\s*", "\n", text)).strip()


def header(cid: str, c: Chunk) -> str:
    pages = f"{c.page}" if c.page_end == c.page else f"{c.page}-{c.page_end}"
    where = c.section if c.section[:1].isdigit() else f"{c.chapter} | {c.section}"
    return f"[{cid}] {c.document} | {where} | PDF page {pages}"


def build_context(
    question: str,
    evidence: dict[str, Chunk],
    task: str | None = None,
    previous: str | None = None,
    calculation: str | None = None,
    language: str = "en",
    label: str = "TEXTBOOK EVIDENCE",
) -> tuple[str, dict]:
    """(prompt, stats). Sections: question, conversation, evidence, calculation, task."""
    parts = [f"STUDENT QUESTION\n{question}"]
    if previous:
        parts.append(
            "CONVERSATION CONTEXT (not evidence; use only to resolve what the question refers "
            f"to)\nPrevious student question: {previous}"
        )
    blocks = [f"{header(cid, c)}\n{compact(c.content)}" for cid, c in evidence.items()]
    parts.append(f"{label}\n\n" + "\n\n---\n\n".join(blocks))
    if calculation:
        parts.append(f"VERIFIED CALCULATION\n{calculation}")
    if task in TASK_LINES:
        parts.append(f"TASK\n{TASK_LINES[task]}")
    if language in LANGUAGE_LINES:
        parts.append(f"LANGUAGE\n{LANGUAGE_LINES[language]}")
    prompt = "\n\n".join(parts)
    return prompt, {"passages": len(evidence), "context_chars": len(prompt)}
