"""Each organization's own mailbox: emails go out from it and replies are read from it.

Only the operator's own organization (``uses_platform_mailbox``) may use the server's SMTP and
IMAP settings. Every other organization must add its own mailbox before anything is sent, so one
customer can never send from another's address. Passwords are encrypted and never returned.
"""

from __future__ import annotations

import imaplib
import os
import ssl
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.calendar_tokens import TokenCipher, TokenCipherError
from marketingiq.application.errors import ConflictError
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.accounts import MailSecurity, OrganizationMailbox
from marketingiq.domain.models import MembershipRole, Organization, User
from marketingiq.domain.outbound import OutboundMessage
from marketingiq.infrastructure.outbound import SMTPEmailSender

TIMEOUT = 15


def _cipher() -> TokenCipher | None:
    try:
        return TokenCipher(os.environ.get("AUTH_SECRET", ""))
    except TokenCipherError:
        return None


def _not_configured() -> SMTPEmailSender:
    return SMTPEmailSender(
        host="",
        port=587,
        username="",
        password="",
        from_email="",
        from_name="",
        use_ssl=False,
        starttls=False,
    )


def mailbox_for(session: Session, organization_id: str) -> OrganizationMailbox | None:
    return session.scalar(
        select(OrganizationMailbox).where(OrganizationMailbox.organization_id == organization_id)
    )


def smtp_sender_for(mailbox: OrganizationMailbox, cipher: TokenCipher) -> SMTPEmailSender:
    try:
        password = cipher.decrypt(mailbox.smtp_password)
    except TokenCipherError:
        return _not_configured()
    return SMTPEmailSender(
        host=mailbox.smtp_host,
        port=mailbox.smtp_port,
        username=mailbox.smtp_username,
        password=password,
        from_email=mailbox.from_email,
        from_name=mailbox.from_name or "",
        use_ssl=mailbox.smtp_security == MailSecurity.SSL.value,
        starttls=mailbox.smtp_security == MailSecurity.STARTTLS.value,
    )


def make_resolver(cipher: TokenCipher | None = None):
    """Resolver for OutboundSenderRegistry: the organization's mailbox, else the platform's
    (only for organizations allowed to use it), else a sender that is not configured."""

    def resolve(session: Session, organization_id: str, platform_sender):
        mailbox = mailbox_for(session, organization_id)
        key = cipher or _cipher()
        if mailbox is not None and key is not None:
            return smtp_sender_for(mailbox, key)
        organization = session.get(Organization, organization_id)
        if organization is not None and organization.uses_platform_mailbox:
            return platform_sender
        return _not_configured()

    return resolve


def mailbox_output(item: OrganizationMailbox | None) -> dict[str, Any] | None:
    if item is None:
        return None
    return {
        "from_name": item.from_name,
        "from_email": item.from_email,
        "smtp_host": item.smtp_host,
        "smtp_port": item.smtp_port,
        "smtp_security": item.smtp_security,
        "smtp_username": item.smtp_username,
        "imap_host": item.imap_host,
        "imap_port": item.imap_port,
        "imap_security": item.imap_security,
        "imap_username": item.imap_username,
        "imap_folder": item.imap_folder,
        "reply_detection": bool(item.imap_host and item.imap_username and item.imap_password),
        "verified_at": item.verified_at,
        "last_error": item.last_error,
        "last_checked_at": item.last_checked_at,
    }


def _host(value: Any) -> str:
    host = str(value or "").strip().lower()
    if not host or "@" in host or " " in host or len(host) > 255:
        raise ConflictError("MAILBOX_HOST_INVALID")
    return host


def _port(value: Any) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise ConflictError("MAILBOX_PORT_INVALID") from None
    if not 1 <= port <= 65535:
        raise ConflictError("MAILBOX_PORT_INVALID")
    return port


def _security(value: Any) -> str:
    text = str(value or "").upper()
    if text not in {item.value for item in MailSecurity}:
        raise ConflictError("MAILBOX_SECURITY_INVALID")
    return text


class MailboxService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        cipher: TokenCipher,
        now: datetime | None = None,
    ) -> None:
        self.session = session
        self.tenant = tenant
        self.cipher = cipher
        self.now = now or datetime.now(UTC)

    def _admin(self) -> None:
        require_permission(self.tenant, Permission.READ)
        if self.tenant.role != MembershipRole.ORGANIZATION_ADMIN:
            from marketingiq.application.errors import AuthorizationError

            raise AuthorizationError("Only organization admins can change the mailbox")

    def describe(self) -> dict[str, Any]:
        require_permission(self.tenant, Permission.READ)
        organization = self.session.get(Organization, self.tenant.organization_id)
        return {
            "mailbox": mailbox_output(mailbox_for(self.session, self.tenant.organization_id)),
            "uses_platform_mailbox": bool(organization and organization.uses_platform_mailbox),
        }

    def save(self, values: dict[str, Any]) -> OrganizationMailbox:
        self._admin()
        item = mailbox_for(self.session, self.tenant.organization_id)
        from_email = str(values.get("from_email") or "").strip().lower()
        if "@" not in from_email or len(from_email) > 320 or " " in from_email:
            raise ConflictError("MAILBOX_FROM_INVALID")
        smtp_password = str(values.get("smtp_password") or "")
        if item is None and not smtp_password:
            raise ConflictError("MAILBOX_PASSWORD_REQUIRED")
        if item is None:
            item = OrganizationMailbox(organization_id=self.tenant.organization_id)
            self.session.add(item)
        item.from_name = " ".join(str(values.get("from_name") or "").split())[:120] or None
        item.from_email = from_email
        item.smtp_host = _host(values.get("smtp_host"))
        item.smtp_port = _port(values.get("smtp_port") or 587)
        item.smtp_security = _security(values.get("smtp_security") or "STARTTLS")
        item.smtp_username = str(values.get("smtp_username") or from_email).strip()[:320]
        if smtp_password:
            item.smtp_password = self.cipher.encrypt(smtp_password)
        imap_host = str(values.get("imap_host") or "").strip()
        if imap_host:
            item.imap_host = _host(imap_host)
            item.imap_port = _port(values.get("imap_port") or 993)
            item.imap_security = _security(values.get("imap_security") or "SSL")
            item.imap_username = (
                str(values.get("imap_username") or item.smtp_username).strip()[:320]
            )
            imap_password = str(values.get("imap_password") or "")
            if imap_password:
                item.imap_password = self.cipher.encrypt(imap_password)
            elif not item.imap_password:
                # Most providers use the same login for sending and reading.
                item.imap_password = item.smtp_password
            item.imap_folder = str(values.get("imap_folder") or "INBOX").strip()[:120]
        else:
            item.imap_host = item.imap_port = item.imap_security = None
            item.imap_username = item.imap_password = item.imap_folder = None
        item.verified_at = None
        item.last_error = None
        self.session.flush()
        return item

    def delete(self) -> None:
        self._admin()
        item = mailbox_for(self.session, self.tenant.organization_id)
        if item is not None:
            self.session.delete(item)
            self.session.flush()

    def test(self) -> dict[str, Any]:
        """Send a test email to the signed-in user and sign in to the inbox."""
        self._admin()
        item = mailbox_for(self.session, self.tenant.organization_id)
        if item is None:
            raise ConflictError("MAILBOX_NOT_SET_UP")
        user = self.session.get(User, self.tenant.actor_user_id)
        result: dict[str, Any] = {"sending": None, "reading": None}
        sender = smtp_sender_for(item, self.cipher)
        try:
            sender.send(
                OutboundMessage(
                    recipient=user.email,
                    subject="Your mailbox is connected",
                    body=(
                        "This test email was sent through the mailbox you connected. "
                        "Prospect emails will be sent the same way, and replies will be read "
                        "from this inbox."
                    ),
                    idempotency_key=f"mailbox-test-{item.id}-{int(self.now.timestamp())}",
                )
            )
            result["sending"] = "OK"
        except Exception as error:  # noqa: BLE001 - shown to the admin as a category only
            result["sending"] = _smtp_problem(error)
        if item.imap_host and item.imap_password:
            result["reading"] = self._test_imap(item)
        ok = result["sending"] == "OK" and result["reading"] in (None, "OK")
        item.last_checked_at = self.now
        item.verified_at = self.now if ok else None
        item.last_error = (
            None if ok else f"sending: {result['sending']}; reading: {result['reading']}"[:300]
        )
        self.session.flush()
        return result

    def _test_imap(self, item: OrganizationMailbox) -> str:
        try:
            password = self.cipher.decrypt(item.imap_password or "")
        except TokenCipherError:
            return "PASSWORD_UNREADABLE"
        client = None
        try:
            if item.imap_security == MailSecurity.SSL.value:
                client = imaplib.IMAP4_SSL(
                    item.imap_host,
                    item.imap_port or 993,
                    ssl_context=ssl.create_default_context(),
                    timeout=TIMEOUT,
                )
            else:
                client = imaplib.IMAP4(item.imap_host, item.imap_port or 143, timeout=TIMEOUT)
                client.starttls(ssl_context=ssl.create_default_context())
            client.login(item.imap_username or "", password)
            status, _ = client.select(item.imap_folder or "INBOX", readonly=True)
            return "OK" if status == "OK" else "FOLDER_NOT_FOUND"
        except imaplib.IMAP4.error:
            return "LOGIN_FAILED"
        except (OSError, ssl.SSLError):
            return "SERVER_UNREACHABLE"
        finally:
            if client is not None:
                try:
                    client.logout()
                except (imaplib.IMAP4.error, OSError):
                    pass


def _smtp_problem(error: Exception) -> str:
    from marketingiq.domain.outbound import (
        OutboundProviderAuthenticationError,
        OutboundProviderNotConfigured,
        OutboundProviderRejected,
    )

    if isinstance(error, OutboundProviderAuthenticationError):
        return "LOGIN_FAILED"
    if isinstance(error, OutboundProviderNotConfigured):
        return "NOT_CONFIGURED"
    if isinstance(error, OutboundProviderRejected):
        return "REJECTED"
    return "SERVER_UNREACHABLE"
