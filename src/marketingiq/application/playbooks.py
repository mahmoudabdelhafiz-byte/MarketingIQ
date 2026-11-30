"""Product playbooks: who to target, which buying signals to look for, how to score a lead and
which outreach steps to plan. One versioned JSON file per product in ``marketingiq/playbooks``.

Playbooks hold targeting choices (assumptions Barmageyat can change), never facts about a
company. Every fact a score or a draft uses comes from stored evidence with its source URL.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from marketingiq.application.role_resolver import normalize_arabic

ROOT = Path(__file__).resolve().parent.parent / "playbooks"
_FILE = re.compile(r"^(?P<key>[a-z0-9-]+)\.v(?P<version>\d+)\.json$")
CHANNELS = {
    "EMAIL",
    "EMAIL_FOLLOW_UP",
    "EMAIL_BREAKUP",
    "LINKEDIN_CONNECT",
    "LINKEDIN_MESSAGE",
    "WHATSAPP",
    "CALL",
}
COMMITTEE_ROLES = {"economic_buyer", "champion", "evaluator", "user"}


@dataclass(frozen=True)
class Playbook:
    key: str
    version: int
    data: dict[str, Any]

    @property
    def ref(self) -> str:
        return f"{self.key}@v{self.version}"

    @property
    def status(self) -> str:
        return self.data["status"]

    @property
    def icp(self) -> dict[str, Any]:
        return self.data["icp"]

    @property
    def scoring(self) -> dict[str, Any]:
        return self.data["scoring"]

    @property
    def sequence(self) -> list[dict[str, Any]]:
        return self.data["sequence"]

    def signal_definitions(self) -> list[dict[str, Any]]:
        library = signal_library()
        return [{**library[item["id"]], "id": item["id"], "tier": item["tier"]}
                for item in self.data["signals"]]  # fmt: skip

    def segment_for(self, texts: list[str]) -> dict[str, Any] | None:
        """First ICP segment whose keywords appear in the given company texts."""
        haystack = normalize(" ".join(texts))
        for segment in self.icp["segments"]:
            if any(keyword_in(normalize(word), haystack) for word in segment["keywords"]):
                return segment
        return None

    def committee_role(self, title: str | None) -> str | None:
        text = normalize(title or "")
        if not text:
            return None
        for group in self.icp["committee"]:
            if any(keyword_in(normalize(t), text) for t in group["titles"]):
                return group["role"]
        return None


def normalize(text: str) -> str:
    return normalize_arabic((text or "").lower())


def keyword_in(keyword: str, text: str) -> bool:
    """Whole-word match for Latin keywords; substring match for Arabic ones."""
    if not keyword:
        return False
    if re.search(r"[a-z]", keyword):
        return re.search(rf"(?<![a-z]){re.escape(keyword)}(?![a-z])", text) is not None
    return keyword in text


@lru_cache(maxsize=1)
def signal_library() -> dict[str, dict[str, Any]]:
    data = json.loads((ROOT / "signals.v1.json").read_text(encoding="utf-8"))
    return data["signals"]


@lru_cache(maxsize=1)
def all_playbooks() -> dict[str, Playbook]:
    """Newest version of every playbook, keyed by product key."""
    found: dict[str, Playbook] = {}
    for path in sorted(ROOT.glob("*.json")):
        match = _FILE.match(path.name)
        if not match or match["key"] == "signals":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        version = int(match["version"])
        validate(data, match["key"], version)
        if match["key"] not in found or found[match["key"]].version < version:
            found[match["key"]] = Playbook(match["key"], version, data)
    return found


def playbook_for_product(name: str | None, slug: str | None = None) -> Playbook | None:
    """Match a MarketingIQ product to its playbook by slug, then by name."""
    wanted = {normalize(value).strip() for value in (name, slug) if value}
    for playbook in all_playbooks().values():
        names = {normalize(n).strip() for n in playbook.data["product_names"]}
        if playbook.key in wanted or wanted & names:
            return playbook
    for playbook in all_playbooks().values():  # "CardIQ Identity" -> cardiq
        names = {normalize(n).strip() for n in playbook.data["product_names"]}
        if any(w.startswith(n + " ") or n.startswith(w + " ") for w in wanted for n in names):
            return playbook
    return None


def validate(data: dict[str, Any], key: str, version: int) -> None:
    """Fail loudly on a malformed playbook (run by tests and at load time)."""
    problems = []
    if data.get("key") != key or data.get("version") != version:
        problems.append("key/version do not match the file name")
    library = signal_library()
    for item in data.get("signals", []):
        if item.get("id") not in library:
            problems.append(f"unknown signal {item.get('id')}")
        if item.get("tier") not in (1, 2, 3):
            problems.append(f"signal {item.get('id')} needs tier 1, 2 or 3")
    steps = data.get("sequence", [])
    if not 4 <= len(steps) <= 6:
        problems.append("sequence must have 4 to 6 steps")
    days = [step.get("day", -1) for step in steps]
    if days != sorted(days) or (days and days[0] != 0):
        problems.append("sequence days must start at 0 and increase")
    for step in steps:
        if step.get("channel") not in CHANNELS:
            problems.append(f"unknown channel {step.get('channel')}")
    scoring = data.get("scoring", {})
    maxima = sum(scoring.get(part, {}).get("max", 0)
                 for part in ("firmographic", "signals", "stakeholders", "engagement"))  # fmt: skip
    if maxima != 100:
        problems.append(f"scoring maxima add up to {maxima}, not 100")
    for group in data.get("icp", {}).get("committee", []):
        if group.get("role") not in COMMITTEE_ROLES:
            problems.append(f"unknown committee role {group.get('role')}")
    if not data.get("icp", {}).get("segments"):
        problems.append("at least one ICP segment is required")
    if problems:
        raise ValueError(f"Playbook {key}.v{version}: " + "; ".join(problems))
