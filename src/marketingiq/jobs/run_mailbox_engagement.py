"""Read replies and bounces from every connected mailbox.

The server's mailbox (IMAP_* settings) answers only for organizations allowed to use it; each
other organization's own mailbox answers only for that organization. One mailbox failing does not
stop the others.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

from sqlalchemy import select

from marketingiq.application.calendar_tokens import TokenCipher, TokenCipherError
from marketingiq.domain.accounts import MailSecurity, OrganizationMailbox
from marketingiq.domain.models import Organization
from marketingiq.infrastructure.database import create_database_engine, create_session_factory
from marketingiq.infrastructure.job_lock import mysql_job_lock
from marketingiq.infrastructure.mailbox_checkpoint import CheckpointedIMAPMailboxReader
from marketingiq.infrastructure.mailbox_engagement import (
    MailboxEngagementIngestor,
    MailboxProviderError,
)

TOTALS = ("processed", "matched", "replies", "bounces", "skipped")


def readers(session, cipher: TokenCipher | None):
    """(label, reader, organization ids) for every mailbox to read."""
    own = list(
        session.scalars(
            select(OrganizationMailbox).where(
                OrganizationMailbox.imap_host.is_not(None),
                OrganizationMailbox.imap_password.is_not(None),
            )
        )
    )
    with_own = {item.organization_id for item in own}
    platform_orgs = set(
        session.scalars(
            select(Organization.id).where(Organization.uses_platform_mailbox.is_(True))
        )
    ) - with_own
    platform = CheckpointedIMAPMailboxReader(session)
    if platform.configured and platform_orgs:
        yield "platform", platform, platform_orgs
    if cipher is None:
        return
    for item in own:
        try:
            password = cipher.decrypt(item.imap_password or "")
        except TokenCipherError:
            continue
        reader = CheckpointedIMAPMailboxReader(
            session,
            host=item.imap_host,
            port=item.imap_port or 993,
            username=item.imap_username or "",
            password=password,
            mailbox=item.imap_folder or "INBOX",
            use_ssl=item.imap_security == MailSecurity.SSL.value,
            starttls=item.imap_security == MailSecurity.STARTTLS.value,
        )
        yield f"org:{item.organization_id[:8]}", reader, {item.organization_id}


def main() -> None:
    raw_limit = os.environ.get("MAILBOX_ENGAGEMENT_BATCH_SIZE", "100")
    try:
        limit = int(raw_limit)
    except ValueError as error:
        raise RuntimeError("MAILBOX_ENGAGEMENT_BATCH_SIZE must be an integer") from error
    try:
        cipher: TokenCipher | None = TokenCipher(os.environ.get("AUTH_SECRET", ""))
    except TokenCipherError:
        cipher = None

    engine = create_database_engine()
    totals = dict.fromkeys(TOTALS, 0)
    failed: list[str] = []
    mailboxes = 0
    with mysql_job_lock(engine, "mailbox-engagement") as acquired:
        if not acquired:
            print(json.dumps({"reason": "already_running", "status": "skipped"}, sort_keys=True))
            return
        sessions = create_session_factory(engine)
        with sessions() as session:
            for label, reader, organization_ids in list(readers(session, cipher)):
                mailboxes += 1
                try:
                    result = MailboxEngagementIngestor(
                        session, reader, organization_ids=organization_ids
                    ).run(limit=limit)
                    session.commit()
                except MailboxProviderError:
                    session.rollback()
                    failed.append(label)
                    continue
                except Exception:
                    session.rollback()
                    raise
                for key in TOTALS:
                    totals[key] += getattr(result, key)
            # Record when each organization's own mailbox was last read.
            now = datetime.now(UTC)
            for item in session.scalars(
                select(OrganizationMailbox).where(OrganizationMailbox.imap_host.is_not(None))
            ):
                if f"org:{item.organization_id[:8]}" not in failed:
                    item.last_checked_at = now
            session.commit()

    print(json.dumps({**totals, "mailboxes": mailboxes, "failed": failed}, sort_keys=True))


if __name__ == "__main__":
    main()
