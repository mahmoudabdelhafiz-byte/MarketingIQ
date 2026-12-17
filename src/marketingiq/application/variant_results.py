"""Which first-email variant works: sent, positive replies and meetings per variant.

Reading rules (from the cold-email guidance in coreyhaines31/marketingskills, MIT): count
positive replies and booked meetings, never raw reply rate; don't compare before there are
about 3 positive replies in total; call a winner only at 3+ positives and 2 more than every
other variant.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from marketingiq.domain.campaigns import CampaignDraft
from marketingiq.domain.models import Product
from marketingiq.domain.outbound import OutboundSendAttempt, OutboundSendStatus
from marketingiq.domain.replies import InboundReply, ReplyIntent

VARIANT_LABELS = {
    "V1": "Your usual style: sender introduction, product and capabilities",
    "V2": "Their news first, then a small done-for-you offer",
    "V3": "One customer result, then a 15-minute call ask",
    "V4": "Two lines and a 1-2-3 reply menu",
}
POSITIVE_INTENTS = (ReplyIntent.MEETING_REQUEST, ReplyIntent.INTERESTED, ReplyIntent.QUESTION)
MIN_POSITIVES = 3
LEAD_NEEDED = 2


def _drafts():
    return func.count(func.distinct(CampaignDraft.id))


def variant_results(
    session: Session, organization_id: str, *, days: int = 180, now: datetime | None = None
) -> list[dict[str, Any]]:
    since = (now or datetime.now(UTC)) - timedelta(days=days)
    sent_rows = session.execute(
        select(CampaignDraft.product_id, CampaignDraft.variant, _drafts())
        .join(OutboundSendAttempt, OutboundSendAttempt.draft_id == CampaignDraft.id)
        .where(
            CampaignDraft.organization_id == organization_id,
            CampaignDraft.variant.is_not(None),
            OutboundSendAttempt.status == OutboundSendStatus.SENT,
            CampaignDraft.created_at >= since,
        )
        .group_by(CampaignDraft.product_id, CampaignDraft.variant)
    ).all()
    positive_rows = session.execute(
        select(CampaignDraft.product_id, CampaignDraft.variant, _drafts())
        .join(InboundReply, InboundReply.draft_id == CampaignDraft.id)
        .where(
            CampaignDraft.organization_id == organization_id,
            CampaignDraft.variant.is_not(None),
            CampaignDraft.created_at >= since,
            InboundReply.intent.in_(POSITIVE_INTENTS),
        )
        .group_by(CampaignDraft.product_id, CampaignDraft.variant)
    ).all()
    meeting_rows = session.execute(
        select(CampaignDraft.product_id, CampaignDraft.variant, _drafts())
        .join(InboundReply, InboundReply.draft_id == CampaignDraft.id)
        .where(
            CampaignDraft.organization_id == organization_id,
            CampaignDraft.variant.is_not(None),
            CampaignDraft.created_at >= since,
            InboundReply.outcome == "MEETING_BOOKED",
        )
        .group_by(CampaignDraft.product_id, CampaignDraft.variant)
    ).all()
    table: dict[str, dict[str, dict[str, int]]] = {}
    sources = ((sent_rows, "sent"), (positive_rows, "positives"), (meeting_rows, "meetings"))
    for rows, key in sources:
        for product_id, variant, count in rows:
            cell = table.setdefault(product_id, {}).setdefault(
                variant, {"sent": 0, "positives": 0, "meetings": 0}
            )
            cell[key] = int(count)
    if not table:
        return []
    names = dict(
        session.execute(select(Product.id, Product.name).where(Product.id.in_(list(table))))
    )
    out = []
    for product_id, variants in table.items():
        rows = []
        for code in sorted(variants):
            cell = variants[code]
            rows.append(
                {
                    "variant": code,
                    "label": VARIANT_LABELS.get(code, code),
                    **cell,
                    "positive_rate": round(100 * cell["positives"] / cell["sent"], 1)
                    if cell["sent"]
                    else None,
                }
            )
        out.append(
            {
                "product_id": product_id,
                "product_name": names.get(product_id),
                "variants": rows,
                "verdict": verdict(rows),
            }
        )
    return sorted(out, key=lambda r: r["product_name"] or "")


def verdict(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = sum(r["positives"] for r in rows)
    if total < MIN_POSITIVES:
        return {
            "status": "TOO_EARLY",
            "text": (
                f"Too early to tell: {total} positive repl{'y' if total == 1 else 'ies'} so far. "
                f"Keep rotating until there are at least {MIN_POSITIVES}, and wait until "
                "follow-ups have gone out."
            ),
        }
    best = max(rows, key=lambda r: (r["positives"], r["meetings"]))
    others = [r for r in rows if r is not best]
    if best["positives"] >= MIN_POSITIVES and all(
        best["positives"] - r["positives"] >= LEAD_NEEDED for r in others
    ):
        return {
            "status": "WINNER",
            "variant": best["variant"],
            "text": (
                f"{best['variant']} is ahead with {best['positives']} positive replies and "
                f"{best['meetings']} meeting{'s' if best['meetings'] != 1 else ''}. Keep it, and "
                "keep testing one other variant against it."
            ),
        }
    return {
        "status": "NO_WINNER",
        "text": (
            "No clear winner yet: no variant is 2 or more positive replies ahead. "
            "Keep rotating."
        ),
    }
