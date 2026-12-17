from __future__ import annotations

import html
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from marketingiq.application.languages import pack
from marketingiq.domain.outbound import (
    EmailMedia,
    OutboundMessage,
    OutboundProviderAuthenticationError,
    OutboundProviderError,
    OutboundProviderNotConfigured,
    OutboundProviderRejected,
    OutboundSendResult,
)
from marketingiq.infrastructure.env import env_text


def unsubscribe_footer(
    body: str, unsubscribe_url: str, language: str = "en", postal_address: str | None = None
) -> str:
    address = f"{postal_address.strip()}\n" if postal_address and postal_address.strip() else ""
    return f"{body.rstrip()}\n\n--\n{pack(language).unsubscribe}\n{unsubscribe_url}\n{address}"


def media_html(media: tuple[EmailMedia, ...]) -> str:
    """Images and video previews for the HTML part, sized for mail apps (max 520 px wide)."""
    blocks = []
    for item in media:
        title = html.escape(item.title)
        link = html.escape(item.link_url, quote=True) if item.link_url else None
        if item.kind == "VIDEO" and link:
            if item.image_url:
                picture = (
                    f'<img src="{html.escape(item.image_url, quote=True)}" alt="{title}" '
                    'width="520" style="display:block;width:100%;max-width:520px;height:auto;'
                    'border:0;border-radius:8px">'
                )
                blocks.append(
                    f'<div style="margin:0 0 16px"><a href="{link}">{picture}</a>'
                    f'<p style="margin:6px 0 0"><a href="{link}" style="color:#0e2240;'
                    f'font-weight:bold">&#9654; {title}</a></p></div>'
                )
            else:
                blocks.append(
                    f'<p style="margin:0 0 16px"><a href="{link}" style="display:inline-block;'
                    "padding:10px 16px;background:#0e2240;color:#ffffff;border-radius:6px;"
                    f'text-decoration:none;font-weight:bold">&#9654; {title}</a></p>'
                )
        elif item.kind == "IMAGE" and item.image_url:
            picture = (
                f'<img src="{html.escape(item.image_url, quote=True)}" alt="{title}" width="520" '
                'style="display:block;width:100%;max-width:520px;height:auto;border:0;'
                'border-radius:8px">'
            )
            blocks.append(
                '<div style="margin:0 0 16px">'
                + (f'<a href="{link}">{picture}</a>' if link else picture)
                + "</div>"
            )
    return "".join(blocks)


def media_text(media: tuple[EmailMedia, ...]) -> str:
    """The plain-text part: one line per video or linked image."""
    lines = []
    for item in media:
        if item.kind == "VIDEO" and item.link_url:
            lines.append(f"{item.title}: {item.link_url}")
        elif item.kind == "IMAGE" and item.link_url:
            lines.append(f"{item.title}: {item.link_url}")
    return "\n".join(lines)


def html_email(
    body: str,
    signature_html: str | None,
    unsubscribe_url: str | None,
    language: str = "en",
    media: tuple[EmailMedia, ...] = (),
    postal_address: str | None = None,
) -> str:
    """The HTML part: the (plain) body as paragraphs, product images or videos, the saved
    signature, the opt-out line and the sender's postal address."""

    rtl = pack(language).rtl
    paragraphs = [p.strip() for p in body.strip().split("\n\n") if p.strip()]
    html_body = "".join(
        '<p style="margin:0 0 14px">'
        + "<br>".join(html.escape(line) for line in paragraph.splitlines())
        + "</p>"
        for paragraph in paragraphs
    )
    footer = ""
    if unsubscribe_url:
        footer = (
            '<p style="margin:24px 0 0;font-size:12px;color:#6b7280">'
            f"{html.escape(pack(language).unsubscribe)} "
            f'<a href="{html.escape(unsubscribe_url, quote=True)}" style="color:#6b7280">'
            f"{html.escape(unsubscribe_url)}</a></p>"
        )
        if postal_address and postal_address.strip():
            footer += (
                '<p style="margin:4px 0 0;font-size:12px;color:#6b7280">'
                + "<br>".join(html.escape(line) for line in postal_address.strip().splitlines())
                + "</p>"
            )
    direction = ' dir="rtl"' if rtl else ""
    return (
        f'<!doctype html><html><body{direction} style="margin:0">'
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;'
        f'color:#111827">{html_body}{media_html(media)}'
        f'<div style="margin-top:18px">{signature_html or ""}</div>'
        f"{footer}</div></body></html>"
    )


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class SMTPEmailSender:
    key = "SMTP"

    def __init__(
        self,
        *,
        host: str | None = None,
        port: int | None = None,
        username: str | None = None,
        password: str | None = None,
        from_email: str | None = None,
        from_name: str | None = None,
        use_ssl: bool | None = None,
        starttls: bool | None = None,
        timeout_seconds: int = 15,
    ) -> None:
        self.host = host if host is not None else env_text("SMTP_HOST")
        self.port = port if port is not None else int(os.environ.get("SMTP_PORT", "587"))
        self.username = username if username is not None else env_text("SMTP_USERNAME")
        self._password = password if password is not None else env_text("SMTP_PASSWORD")
        self.from_email = (
            from_email if from_email is not None else env_text("SMTP_FROM_EMAIL")
        )
        self.from_name = from_name if from_name is not None else env_text("SMTP_FROM_NAME")
        self.use_ssl = use_ssl if use_ssl is not None else _env_bool("SMTP_USE_SSL", False)
        self.starttls = (
            starttls if starttls is not None else _env_bool("SMTP_STARTTLS", not self.use_ssl)
        )
        self.timeout_seconds = timeout_seconds

    @property
    def configured(self) -> bool:
        # A host that looks like an email address (a common cPanel mix-up) cannot be reached.
        return bool(self.host and self.from_email and "@" not in self.host)

    def send(self, message: OutboundMessage) -> OutboundSendResult:
        if not self.configured:
            raise OutboundProviderNotConfigured("SMTP is not configured")

        email = EmailMessage()
        email["From"] = formataddr((self.from_name or "", self.from_email or ""))
        email["To"] = message.recipient
        email["Subject"] = message.subject
        email["Message-ID"] = make_msgid()
        email["X-ReachFits-Idempotency-Key"] = message.idempotency_key
        if message.in_reply_to:
            email["In-Reply-To"] = message.in_reply_to
        if message.references:
            email["References"] = " ".join(message.references)
        body = message.body
        if media_text(message.media):
            body = f"{body.rstrip()}\n\n{media_text(message.media)}"
        if message.signature_text:
            body = f"{body.rstrip()}\n\n{message.signature_text.strip()}"
        if message.unsubscribe_url:
            # RFC 2369 / RFC 8058 one-click unsubscribe, required by major mailbox providers.
            email["List-Unsubscribe"] = f"<{message.unsubscribe_url}>"
            email["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
            body = unsubscribe_footer(
                body, message.unsubscribe_url, message.language, message.postal_address
            )
        email.set_content(body)
        if message.signature_html or message.media:
            email.add_alternative(
                html_email(
                    message.body,
                    message.signature_html,
                    message.unsubscribe_url,
                    message.language,
                    message.media,
                    message.postal_address,
                ),
                subtype="html",
            )

        try:
            if self.use_ssl:
                client = smtplib.SMTP_SSL(
                    self.host,
                    self.port,
                    timeout=self.timeout_seconds,
                    context=ssl.create_default_context(),
                )
            else:
                client = smtplib.SMTP(self.host, self.port, timeout=self.timeout_seconds)
            with client:
                client.ehlo()
                if self.starttls and not self.use_ssl:
                    client.starttls(context=ssl.create_default_context())
                    client.ehlo()
                if self.username:
                    client.login(self.username, self._password or "")
                refused = client.send_message(email)
                if refused:
                    raise OutboundProviderRejected("SMTP recipient was rejected")
        except smtplib.SMTPAuthenticationError as error:
            raise OutboundProviderAuthenticationError("SMTP authentication failed") from error
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError) as error:
            raise OutboundProviderRejected("SMTP message was rejected") from error
        except OutboundProviderError:
            raise
        except (smtplib.SMTPException, OSError) as error:
            raise OutboundProviderError("SMTP delivery request failed") from error

        return OutboundSendResult(
            provider_key=self.key,
            accepted=True,
            provider_message_id=str(email["Message-ID"]),
        )
