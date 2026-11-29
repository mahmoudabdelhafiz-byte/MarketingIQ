"""Versioned prompt files for MarketingIQ's AI steps.

Layout: ``prompts/<prompt-id>/v<N>.md``. Each file starts with a small header::

    ---
    id: campaign-email
    version: 3
    agent: Outreach email drafting
    derived_from: agency-agents sales/sales-outbound-strategist.md (MIT)
    ---
    # System
    ...one paragraph...
    # Rules
    - rule one
    - rule two

``load_prompt("campaign-email")`` returns the newest version; pass ``version`` to pin one. The
``ref`` (``campaign-email@v3#1a2b3c4d``) names the exact text used and is stored with every AI
output, so a draft can always be traced to the prompt that wrote it. Editing a published version
is a mistake: add ``v<N+1>.md`` instead (a test checks every file's hash is recorded).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
_VERSION_FILE = re.compile(r"^v(\d+)\.md$")


@dataclass(frozen=True)
class Prompt:
    id: str
    version: int
    sha256: str
    system: str
    rules: tuple[str, ...]
    header: dict[str, str] = field(default_factory=dict)
    sections: dict[str, str] = field(default_factory=dict)

    @property
    def ref(self) -> str:
        return f"{self.id}@v{self.version}#{self.sha256[:8]}"

    def section(self, name: str) -> str:
        return self.sections.get(name.lower(), "")


def available() -> dict[str, list[int]]:
    """Prompt ids and their versions found on disk."""
    found: dict[str, list[int]] = {}
    for folder in sorted(p for p in ROOT.iterdir() if p.is_dir() and not p.name.startswith("_")):
        versions = sorted(
            int(m.group(1)) for f in folder.iterdir() if (m := _VERSION_FILE.match(f.name))
        )
        if versions:
            found[folder.name] = versions
    return found


@lru_cache(maxsize=128)
def load_prompt(prompt_id: str, version: int | None = None) -> Prompt:
    versions = available().get(prompt_id)
    if not versions:
        raise KeyError(f"Unknown prompt: {prompt_id}")
    chosen = version if version is not None else versions[-1]
    if chosen not in versions:
        raise KeyError(f"Unknown prompt version: {prompt_id} v{chosen}")
    raw = (ROOT / prompt_id / f"v{chosen}.md").read_text(encoding="utf-8")
    header, body = _split_header(raw)
    if header.get("id") != prompt_id or header.get("version") != str(chosen):
        raise ValueError(f"Header of {prompt_id}/v{chosen}.md does not match its path")
    sections = _sections(body)
    system = " ".join(sections.get("system", "").split())
    rules = tuple(
        " ".join(line.strip()[2:].split())
        for line in sections.get("rules", "").splitlines()
        if line.strip().startswith("- ")
    )
    if not system or not rules:
        raise ValueError(f"{prompt_id}/v{chosen}.md needs '# System' and '# Rules' sections")
    return Prompt(
        id=prompt_id,
        version=chosen,
        sha256=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        system=system,
        rules=rules,
        header=header,
        sections=sections,
    )


def _split_header(raw: str) -> tuple[dict[str, str], str]:
    if not raw.startswith("---\n"):
        raise ValueError("Prompt file must start with a '---' header")
    head, _, body = raw[4:].partition("\n---\n")
    header = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            header[key.strip()] = value.strip()
    return header, body


def _sections(body: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current = None
    for line in body.splitlines():
        if line.startswith("# "):
            current = line[2:].strip().lower()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in sections.items()}
