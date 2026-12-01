"""Saved email signatures and the sender identity drafts use to introduce the sender.

Signatures are pasted as HTML (for example copied from Outlook or Gmail). Before they are
stored they are cleaned: only formatting tags and safe attributes stay; scripts, forms, frames,
event handlers, ``javascript:`` links and CSS that loads anything are removed. A plain-text
version is kept for mail clients that do not show HTML.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from sqlalchemy import select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.errors import ConflictError, NotFoundError
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import Organization
from marketingiq.domain.signatures import EmailSignature

MAX_SIGNATURES = 10
MAX_HTML = 20000

ALLOWED_TAGS = {
    "a", "b", "strong", "i", "em", "u", "s", "br", "p", "div", "span", "font", "small",
    "big", "sub", "sup", "hr", "img", "table", "thead", "tbody", "tfoot", "tr", "td", "th",
    "ul", "ol", "li", "center", "h1", "h2", "h3", "h4", "blockquote",
}  # fmt: skip
VOID_TAGS = {"br", "hr", "img"}
DROP_WITH_CONTENT = {
    "script", "style", "iframe", "object", "embed", "head", "title", "form", "textarea",
    "select", "button", "noscript", "template", "svg", "math", "video", "audio", "canvas",
}  # fmt: skip
COMMON_ATTRS = {"style", "align", "valign", "width", "height", "dir", "title", "class"}
TAG_ATTRS = {
    "a": {"href", "target"},
    "img": {"src", "alt", "border"},
    "table": {"cellpadding", "cellspacing", "border", "bgcolor"},
    "td": {"colspan", "rowspan", "bgcolor", "nowrap"},
    "th": {"colspan", "rowspan", "bgcolor"},
    "tr": {"bgcolor"},
    "font": {"color", "face", "size"},
}
STYLE_PROPERTIES = {
    "color", "background-color", "font", "font-family", "font-size", "font-weight",
    "font-style", "text-decoration", "text-align", "text-transform", "letter-spacing",
    "line-height", "vertical-align", "white-space", "margin", "margin-top", "margin-right",
    "margin-bottom", "margin-left", "padding", "padding-top", "padding-right",
    "padding-bottom", "padding-left", "border", "border-top", "border-right", "border-bottom",
    "border-left", "border-color", "border-width", "border-style", "border-radius",
    "border-collapse", "width", "height", "max-width", "min-width", "display",
}  # fmt: skip
BAD_STYLE = re.compile(r"url\s*\(|expression|javascript|@import|behavior|\\|<|>", re.I)
SAFE_LINK = re.compile(r"^(https?://|mailto:|tel:)", re.I)
SAFE_IMAGE = re.compile(r"^https?://", re.I)
BLOCK_TAGS = {"p", "div", "tr", "li", "table", "h1", "h2", "h3", "h4", "blockquote", "center"}


def _clean_style(value: str) -> str:
    kept = []
    for declaration in value.split(";"):
        if ":" not in declaration:
            continue
        name, _, raw = declaration.partition(":")
        name, raw = name.strip().lower(), raw.strip()
        if name in STYLE_PROPERTIES and raw and not BAD_STYLE.search(raw):
            kept.append(f"{name}: {raw}")
    return "; ".join(kept)


class _Cleaner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.text: list[str] = []
        self.skip = 0
        self.open: list[str] = []
        self.link_stack: list[str | None] = []
        self.dropped_images = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DROP_WITH_CONTENT:
            if tag not in VOID_TAGS:
                self.skip += 1
            return
        if self.skip:
            return
        if tag in BLOCK_TAGS or tag == "br":
            self.text.append("\n")
        if tag not in ALLOWED_TAGS:
            return
        allowed = COMMON_ATTRS | TAG_ATTRS.get(tag, set())
        parts = []
        href = None
        for name, value in attrs:
            name = (name or "").lower()
            value = (value or "").strip()
            if name.startswith("on") or name not in allowed:
                continue
            if name == "href":
                if not SAFE_LINK.match(value):
                    continue
                href = value
            if name == "src" and not SAFE_IMAGE.match(value):
                continue
            if name == "target":
                value = "_blank"
            if name == "style":
                value = _clean_style(value)
                if not value:
                    continue
            parts.append(f'{name}="{html.escape(value, quote=True)}"')
        if tag == "img" and not any(p.startswith("src=") for p in parts):
            self.dropped_images += 1
            return
        if tag == "a":
            parts.append('rel="noopener noreferrer"')
            self.link_stack.append(href)
        if tag == "img":
            alt = dict(attrs).get("alt")
            if alt:
                self.text.append(f" {alt} ")
        self.out.append(f"<{tag}{' ' + ' '.join(parts) if parts else ''}>")
        if tag not in VOID_TAGS:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DROP_WITH_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in ALLOWED_TAGS or tag in VOID_TAGS or tag not in self.open:
            return
        while self.open:
            last = self.open.pop()
            self.out.append(f"</{last}>")
            if last == "a" and self.link_stack:
                href = self.link_stack.pop()
                if href and not href.lower().startswith("mailto:") and href not in self.text[-1:]:
                    self.text.append(f" ({href})")
            if last == tag:
                break
        if tag in BLOCK_TAGS:
            self.text.append("\n")

    def handle_data(self, data):
        if self.skip:
            return
        self.out.append(html.escape(data, quote=False))
        self.text.append(data)

    def close(self):
        super().close()
        while self.open:
            self.out.append(f"</{self.open.pop()}>")


def clean_signature(raw: str) -> tuple[str, str]:
    """Return (safe HTML, plain text) for a pasted signature. Plain text is accepted too."""

    raw = (raw or "").strip()
    if not raw:
        raise ConflictError("SIGNATURE_EMPTY")
    if len(raw) > MAX_HTML:
        raise ConflictError("SIGNATURE_TOO_LONG")
    if "<" not in raw:  # plain text: keep the lines
        raw = "<br>".join(html.escape(line) for line in raw.splitlines())
    cleaner = _Cleaner()
    cleaner.feed(raw)
    cleaner.close()
    safe_html = "".join(cleaner.out).strip()
    text = "".join(cleaner.text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = "\n".join(line.strip() for line in text.splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text and "<img" not in safe_html:
        raise ConflictError("SIGNATURE_EMPTY")
    return safe_html, text


@dataclass(frozen=True)
class SenderIdentity:
    name: str | None
    title: str | None
    company: str | None


def default_signature(
    session: Session, organization_id: str, user_id: str | None
) -> EmailSignature | None:
    if not user_id:
        return None
    return session.scalar(
        select(EmailSignature)
        .where(
            EmailSignature.organization_id == organization_id,
            EmailSignature.user_id == user_id,
        )
        .order_by(EmailSignature.is_default.desc(), EmailSignature.created_at)
    )


def resolve_signature(
    session: Session, organization_id: str, user_id: str | None, signature_id: str | None
) -> EmailSignature | None:
    """``signature_id``: a signature of this organization, "NONE" for no signature, or empty
    for the sender's default."""

    if signature_id == "NONE":
        return None
    if signature_id:
        signature = session.scalar(
            select(EmailSignature).where(
                EmailSignature.id == signature_id,
                EmailSignature.organization_id == organization_id,
            )
        )
        if signature is None:
            raise NotFoundError("Signature not found")
        return signature
    return default_signature(session, organization_id, user_id)


def sender_identity(session: Session, organization_id: str, user_id: str | None) -> SenderIdentity:
    """Who the draft says is writing: the user's default signature, else the organization."""

    signature = default_signature(session, organization_id, user_id)
    org = session.get(Organization, organization_id)
    company = (signature.sender_company if signature else None) or (org.name if org else None)
    if signature is None:
        return SenderIdentity(None, None, company)
    return SenderIdentity(signature.sender_name, signature.sender_title, company)


class SignatureService:
    def __init__(self, session: Session, tenant: TenantContext) -> None:
        self.session = session
        self.tenant = tenant

    def list(self) -> list[EmailSignature]:
        require_permission(self.tenant, Permission.READ)
        return list(
            self.session.scalars(
                select(EmailSignature)
                .where(
                    EmailSignature.organization_id == self.tenant.organization_id,
                    EmailSignature.user_id == self.tenant.actor_user_id,
                )
                .order_by(EmailSignature.is_default.desc(), EmailSignature.label)
            )
        )

    def save(
        self,
        *,
        label: str,
        sender_name: str,
        sender_title: str | None,
        sender_company: str | None,
        signature: str,
        is_default: bool = False,
        signature_id: str | None = None,
    ) -> EmailSignature:
        require_permission(self.tenant, Permission.READ)
        label = " ".join((label or "").split())[:80]
        name = " ".join((sender_name or "").split())[:120]
        if not label or not name:
            raise ConflictError("SIGNATURE_NAME_REQUIRED")
        safe_html, text = clean_signature(signature)
        mine = self.list()
        if signature_id:
            item = next((s for s in mine if s.id == signature_id), None)
            if item is None:
                raise NotFoundError("Signature not found")
        else:
            if len(mine) >= MAX_SIGNATURES:
                raise ConflictError("SIGNATURE_LIMIT_REACHED")
            item = EmailSignature(
                organization_id=self.tenant.organization_id,
                user_id=self.tenant.actor_user_id,
            )
            self.session.add(item)
        item.label = label
        item.sender_name = name
        item.sender_title = " ".join((sender_title or "").split())[:120] or None
        item.sender_company = " ".join((sender_company or "").split())[:160] or None
        item.html, item.text = safe_html, text
        if is_default or not mine or all(s.id == item.id for s in mine):
            for other in mine:
                other.is_default = False
            item.is_default = True
        self.session.flush()
        return item

    def make_default(self, signature_id: str) -> EmailSignature:
        mine = self.list()
        item = next((s for s in mine if s.id == signature_id), None)
        if item is None:
            raise NotFoundError("Signature not found")
        for other in mine:
            other.is_default = other.id == item.id
        self.session.flush()
        return item

    def delete(self, signature_id: str) -> None:
        mine = self.list()
        item = next((s for s in mine if s.id == signature_id), None)
        if item is None:
            raise NotFoundError("Signature not found")
        was_default = item.is_default
        self.session.delete(item)
        self.session.flush()
        rest = [s for s in mine if s.id != signature_id]
        if was_default and rest:
            rest[0].is_default = True
            self.session.flush()


def signature_output(item: EmailSignature) -> dict:
    return {
        "id": item.id,
        "label": item.label,
        "sender_name": item.sender_name,
        "sender_title": item.sender_title,
        "sender_company": item.sender_company,
        "html": item.html,
        "text": item.text,
        "is_default": item.is_default,
        "updated_at": item.updated_at,
    }
