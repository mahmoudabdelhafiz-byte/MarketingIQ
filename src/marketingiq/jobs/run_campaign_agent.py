"""Cron job: move campaign-agent runs forward and send approved emails that are due.

    python -m marketingiq.jobs.run_campaign_agent

Each run gets a few units of work per invocation (discover, research one company, draft one
email); the agent page does the same while it is open. Approved emails are sent at the
recipient's working hour. Nothing is sent without an approval.
"""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime

from sqlalchemy import select

from marketingiq.application.authorization import Permission
from marketingiq.application.campaign_agent import (
    AgentDependencies,
    CampaignAgentService,
    member_tenant,
    send_due,
)
from marketingiq.application.data_keys import make_data_resolver
from marketingiq.application.mailboxes import make_resolver
from marketingiq.application.outbound import OutboundSenderRegistry
from marketingiq.application.research import ProviderRegistry
from marketingiq.application.unsubscribe import UnsubscribeLinks
from marketingiq.domain.agent import AgentRun, AgentRunStatus
from marketingiq.infrastructure.ai_discovery import KEY as AI_SOURCE_KEY
from marketingiq.infrastructure.ai_discovery import build_ai_discovery_provider
from marketingiq.infrastructure.campaign_ai_provider import build_campaign_ai_provider
from marketingiq.infrastructure.database import create_database_engine, create_session_factory
from marketingiq.infrastructure.discovery import HunterDiscoveryProvider
from marketingiq.infrastructure.email_verifiers import ReoonVerifier, ZeroBounceVerifier
from marketingiq.infrastructure.job_lock import mysql_job_lock
from marketingiq.infrastructure.outbound import SMTPEmailSender
from marketingiq.infrastructure.providers import HunterProvider, PublicWebProvider


def build_dependencies() -> AgentDependencies:
    """Production wiring for the campaign agent (shared with the marketing employee job)."""
    base_url = os.environ.get("MARKETINGIQ_PUBLIC_URL", "").strip()
    secret = os.environ.get("AUTH_SECRET", "")
    links = UnsubscribeLinks(secret, base_url) if base_url and secret else None
    senders = OutboundSenderRegistry([SMTPEmailSender()], resolver=make_resolver())
    return AgentDependencies(
        provider_registry=ProviderRegistry(
            [PublicWebProvider(), HunterProvider(), ReoonVerifier(), ZeroBounceVerifier()],
            resolver=make_data_resolver(),
        ),
        discovery_provider=HunterDiscoveryProvider(),
        extra_discovery_providers={AI_SOURCE_KEY: build_ai_discovery_provider()},
        campaign_ai_provider_factory=build_campaign_ai_provider,
        sender_registry=senders,
        unsubscribe_links=links,
    )


def main() -> None:
    seconds = int(os.environ.get("AGENT_CRON_SECONDS", "240"))
    secret = os.environ.get("AUTH_SECRET", "")
    deps = build_dependencies()
    senders, links = deps.sender_registry, deps.unsubscribe_links
    engine = create_database_engine()
    result = {"units": 0, "sent": 0, "failed": 0}
    with mysql_job_lock(engine, "campaign-agent") as acquired:
        if not acquired:
            print(json.dumps({"reason": "already_running", "status": "skipped"}, sort_keys=True))
            return
        sessions = create_session_factory(engine)
        deadline = time.monotonic() + seconds
        with sessions() as session:
            counts = send_due(session, senders, links, datetime.now(UTC), limit=50)
            session.commit()
            result["sent"], result["failed"] = counts["sent"], counts["failed"]
            while time.monotonic() < deadline:
                runs = list(
                    session.scalars(
                        select(AgentRun)
                        .where(AgentRun.status == AgentRunStatus.RUNNING)
                        .order_by(AgentRun.created_at)
                        .limit(10)
                    )
                )
                if not runs:
                    break
                for run in runs:
                    tenant = member_tenant(
                        session, run.organization_id, run.created_by_user_id, {Permission.READ}
                    )
                    if tenant is None:
                        run.status = AgentRunStatus.FAILED
                        run.error = "The person who started this run can no longer run it."
                    else:
                        CampaignAgentService(session, tenant, deps).advance(run.id)
                        result["units"] += 1
                    session.commit()
                    if time.monotonic() >= deadline:
                        break
            # WhatsApp alert to admins who set one up: drafts waiting for approval.
            if secret:
                try:
                    from marketingiq.application.calendar_tokens import TokenCipher
                    from marketingiq.application.whatsapp import approval_alerts

                    result["whatsapp_alerts"] = approval_alerts(session, TokenCipher(secret))
                    session.commit()
                except Exception:  # an alert must never stop the agent
                    session.rollback()
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
