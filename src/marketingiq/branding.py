"""Product identity in one place, so the app can be renamed or moved to its own domain by
changing settings only (no code changes).

Settings (all optional):

- ``APP_NAME``            product name shown everywhere (default ``ReachFits``)
- ``APP_TAGLINE``         one-line description used in titles and the homepage
- ``APP_OWNER``           company that runs the product (default ``Barmageyat``)
- ``APP_OWNER_URL``       its website
- ``APP_CONTACT_URL``     where "Request access" goes (a page or a ``mailto:`` link)
- ``APP_PRIVACY_URL``     privacy notice link in the homepage footer
- ``MARKETINGIQ_PUBLIC_URL`` the public address (already used for unsubscribe links)
"""

from __future__ import annotations

import html
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_NAME = "ReachFits"
DEFAULT_TAGLINE = "Reach the companies that fit"
DEFAULT_OWNER = "Barmageyat"
DEFAULT_OWNER_URL = "https://barmageyat.net"
DEFAULT_CONTACT_URL = "https://barmageyat.net/get-in-touch/"
DEFAULT_PRIVACY_URL = "https://barmageyat.net/privacy/"
_SAFE_URL = re.compile(r"^(https://|mailto:)[^\s\"'<>]+$")


@dataclass(frozen=True)
class Brand:
    name: str
    tagline: str
    owner: str
    owner_url: str
    contact_url: str
    privacy_url: str
    public_url: str

    def name_parts(self) -> tuple[str, str]:
        """A two-word name like "ReachFits" splits so the second word can take the accent
        colour, as in the logo. Other names stay whole."""
        match = re.fullmatch(r"([A-Z][a-z]+)([A-Z][A-Za-z]+)", self.name)
        return (match.group(1), match.group(2)) if match else (self.name, "")

    def values(self) -> dict[str, str]:
        lead, accent = self.name_parts()
        return {
            "app_name_lead": lead,
            "app_name_accent": accent,
            "app_name": self.name,
            "app_tagline": self.tagline,
            "app_owner": self.owner,
            "app_owner_url": self.owner_url,
            "app_contact_url": self.contact_url,
            "app_privacy_url": self.privacy_url,
            "app_public_url": self.public_url,
            "year": str(datetime.now(UTC).year),
        }


def _url(value: str, fallback: str) -> str:
    value = (value or "").strip()
    return value if _SAFE_URL.match(value) else fallback


def _text(value: str, fallback: str, limit: int) -> str:
    value = " ".join((value or "").split())
    return value[:limit] if value else fallback


def load_brand(env: Mapping[str, str] | None = None) -> Brand:
    env = os.environ if env is None else env
    return Brand(
        name=_text(env.get("APP_NAME", ""), DEFAULT_NAME, 40),
        tagline=_text(env.get("APP_TAGLINE", ""), DEFAULT_TAGLINE, 120),
        owner=_text(env.get("APP_OWNER", ""), DEFAULT_OWNER, 60),
        owner_url=_url(env.get("APP_OWNER_URL", ""), DEFAULT_OWNER_URL),
        contact_url=_url(env.get("APP_CONTACT_URL", ""), DEFAULT_CONTACT_URL),
        privacy_url=_url(env.get("APP_PRIVACY_URL", ""), DEFAULT_PRIVACY_URL),
        public_url=_url(env.get("MARKETINGIQ_PUBLIC_URL", ""), "").rstrip("/"),
    )


_PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


def render_template(path: Path, brand: Brand) -> str:
    """Fill ``{{ app_name }}``-style placeholders (HTML-escaped) in a static page."""

    values = {key: html.escape(value, quote=True) for key, value in brand.values().items()}
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), path.read_text("utf-8"))
