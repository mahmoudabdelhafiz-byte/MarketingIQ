"""Work out a company's email-address pattern from addresses already known for it.

Example: k.alsakran@ and m.green@ at maharah.com both fit ``{f}.{last}``, so a third person,
Wathiq Yassin, would be w.yassin@maharah.com. A predicted address is only a candidate: it must
be checked by a mailbox verifier and come back VALID before anything can be sent to it (see
``email_policy``). Addresses that came back INVALID never count as evidence.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

PATTERNS = (
    "{first}.{last}",
    "{f}.{last}",
    "{f}{last}",
    "{first}{last}",
    "{first}_{last}",
    "{first}-{last}",
    "{first}",
    "{last}",
    "{last}.{first}",
    "{last}{f}",
    "{first}{l}",
    "{first}.{l}",
    "{f}{l}",
    "{last}.{f}",
)

MIN_SAMPLES = 2  # different people
MIN_WEIGHT = 3.0
MIN_SHARE = 0.6

# Evidence weight by verification status of the sample address.
WEIGHTS = {"VALID": 3.0, "ACCEPT_ALL": 1.5, "UNKNOWN": 1.0, "RISKY": 1.0, "UNVERIFIABLE": 1.0}


def name_part(value: str | None) -> str:
    """'Al Kathiri' -> 'alkathiri'; non-Latin names give '' (no prediction)."""
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z]", "", text)


def render(pattern: str, first: str | None, last: str | None) -> str | None:
    first, last = name_part(first), name_part(last)
    needs_last = "{last}" in pattern or "{l}" in pattern
    if not first or (needs_last and not last):
        return None
    return (
        pattern.replace("{first}", first)
        .replace("{last}", last)
        .replace("{f}", first[:1])
        .replace("{l}", last[:1])
    )


@dataclass(frozen=True)
class Sample:
    first_name: str | None
    last_name: str | None
    email: str
    status: str = "UNKNOWN"


@dataclass(frozen=True)
class PatternGuess:
    pattern: str
    domain: str
    people: int
    share: float

    def predict(self, first: str | None, last: str | None) -> str | None:
        local = render(self.pattern, first, last)
        return f"{local}@{self.domain}" if local else None


def infer_pattern(samples: Iterable[Sample], domain: str) -> PatternGuess | None:
    """The pattern most known addresses at ``domain`` follow, if the evidence is clear."""

    domain = domain.strip().lower()
    votes: Counter[str] = Counter()
    people: Counter[str] = Counter()
    total = 0.0
    seen: set[str] = set()
    for sample in samples:
        email = (sample.email or "").strip().lower()
        status = str(sample.status or "UNKNOWN").upper()
        if status == "INVALID" or "@" not in email or email in seen:
            continue
        local, _, at = email.partition("@")
        if at != domain:
            continue
        seen.add(email)
        weight = WEIGHTS.get(status, 1.0)
        matched = {p for p in PATTERNS if render(p, sample.first_name, sample.last_name) == local}
        if not name_part(sample.first_name):
            continue  # no usable name: says nothing about the pattern
        total += weight
        for pattern in matched:
            votes[pattern] += weight
            people[pattern] += 1
    if not votes or total <= 0:
        return None
    # Most specific wins a tie: a full-name pattern explains more than "{first}".
    pattern, weight = max(
        votes.items(), key=lambda item: (item[1], "{last}" in item[0] or "{l}" in item[0])
    )
    share = weight / total
    if people[pattern] < MIN_SAMPLES or weight < MIN_WEIGHT or share < MIN_SHARE:
        return None
    return PatternGuess(pattern, domain, people[pattern], round(share, 2))
