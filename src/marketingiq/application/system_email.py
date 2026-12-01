"""Account emails (verification, password reset, invitations, approvals).

They go out through the server's own mailbox (SMTP_* settings), never through a customer's.
Set ACCOUNT_EMAIL_FROM to send them from a different address than prospect emails, for example
no-reply@your-domain (it must be allowed by the same SMTP account).
"""

from __future__ import annotations

import logging
import os
import secrets

from marketingiq.domain.outbound import OutboundMessage, OutboundProviderError
from marketingiq.infrastructure.outbound import SMTPEmailSender

log = logging.getLogger(__name__)


def send_account_email(to: str, subject: str, body: str) -> bool:
    from_email = (os.environ.get("ACCOUNT_EMAIL_FROM") or "").strip() or None
    sender = SMTPEmailSender(from_email=from_email) if from_email else SMTPEmailSender()
    if not sender.configured:
        log.warning("Account email not sent: SMTP is not configured")
        return False
    try:
        result = sender.send(
            OutboundMessage(
                recipient=to,
                subject=subject[:255],
                body=body,
                idempotency_key=f"account-{secrets.token_hex(8)}",
            )
        )
    except OutboundProviderError as error:
        log.warning("Account email not sent: %s", type(error).__name__)
        return False
    return bool(result.accepted)
