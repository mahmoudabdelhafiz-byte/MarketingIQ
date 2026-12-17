"""Phrasing that makes an email read as machine-written, which prospects delete on sight.

The list follows the cold-email guidance in coreyhaines31/marketingskills (MIT): em dashes,
contrast reveals ("it's not X, it's Y"), self-answered questions, stock openers and sales
jargon. ``clean`` fixes what can be fixed without changing meaning (dashes, a stock opener);
``check`` lists the rest so the reviewer can rewrite before approving. No AI is used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DASHES = re.compile(r"\s*[\u2014\u2013]\s*|\s+-{2,}\s+")
STOCK_OPENERS = re.compile(
    r"^\s*(i hope (this|my) (email|message) finds you well[.!,]?|"
    r"i trust (this|my) (email|message) finds you well[.!,]?|"
    r"أتمنى أن (تكون|يجدك) (بخير|هذا البريد)[^.\n]*[.!،]?)\s*",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Tell:
    code: str
    label: str
    pattern: re.Pattern[str]


TELLS = (
    Tell("EM_DASH", "Dash used as a pause", re.compile(r"[\u2014\u2013]|\s--\s")),
    Tell(
        "CONTRAST_REVEAL",
        '"It\'s not X, it\'s Y" contrast',
        re.compile(
            r"\b(it'?s|this is|that'?s)\s+not\s+(just\s+)?(about\s+)?[^.,;]{1,40}[,;]\s*"
            r"(it'?s|but)\b",
            re.IGNORECASE,
        ),
    ),
    Tell(
        "NO_X_NO_Y",
        '"No X, no Y, no Z" list',
        re.compile(
            r"\bno\s+\w+(\s+\w+)?,\s*no\s+\w+(\s+\w+)?,\s*(and\s+)?no\s+\w+", re.IGNORECASE
        ),
    ),
    Tell(
        "SELF_ANSWERED",
        "Question answered straight away",
        re.compile(r"\b(the result|the answer|the outcome|the catch|why)\?\s+\S", re.IGNORECASE),
    ),
    Tell(
        "STOCK_PHRASE",
        "Stock phrase",
        re.compile(
            r"\b(here'?s the thing|i'?ll be honest|say goodbye to|unlock(s|ing)?\b|"
            r"take (it|your \w+) to the next level|game[- ]changer|in today'?s fast[- ]paced|"
            r"i came across your profile|reaching out because i noticed)",
            re.IGNORECASE,
        ),
    ),
    Tell(
        "JARGON",
        "Sales jargon",
        re.compile(
            r"\b(synerg(y|ies|istic)|leverag(e|es|ing)|best[- ]in[- ]class|circle back|"
            r"cutting[- ]edge|world[- ]class|seamless(ly)?|revolutioni[sz]e|holistic|"
            r"leading provider)\b",
            re.IGNORECASE,
        ),
    ),
    Tell(
        "QUICK_QUESTION",
        '"Quick question" opener',
        re.compile(r"^\s*quick question\b", re.IGNORECASE | re.MULTILINE),
    ),
    Tell(
        "FAKE_THREAD",
        'Fake "Re:" or "Fwd:"',
        re.compile(r"^\s*(re|fwd?)\s*:", re.IGNORECASE),
    ),
)


def clean(text: str) -> str:
    """Fix what is safe to fix: stock openers removed, dashes turned into commas."""
    if not text:
        return text
    lines = text.split("\n")
    # The opener may sit after the greeting line ("Hi Sara,").
    for index, line in enumerate(lines[:3]):
        stripped = STOCK_OPENERS.sub("", line)
        if stripped != line:
            lines[index] = stripped
            break
    text = "\n".join(lines)
    # Number ranges keep a plain hyphen ("15-20 minutes"); other dashes become commas.
    text = re.sub(r"(\d)\s*[\u2013\u2014]\s*(\d)", r"\1-\2", text)
    text = DASHES.sub(", ", text)
    text = re.sub(r",\s*,", ",", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def check(subject: str, body: str) -> list[dict[str, str]]:
    """What still reads as machine-written, with the words that triggered it."""
    found: list[dict[str, str]] = []
    for tell in TELLS:
        target = subject if tell.code == "FAKE_THREAD" else body
        match = tell.pattern.search(target or "")
        if match:
            found.append({"code": tell.code, "label": tell.label, "text": match.group(0)[:60]})
    return found
