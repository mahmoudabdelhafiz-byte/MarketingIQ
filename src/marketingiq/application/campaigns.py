from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.decision_makers import targeting_block_reason
from marketingiq.application.email_policy import sendable_condition
from marketingiq.application.errors import ConflictError, NotFoundError
from marketingiq.application.fit_freshness import FitAssessmentFreshnessService
from marketingiq.application.languages import (
    AUTO,
    DEFAULT_LANGUAGE,
    LANGUAGES,
    country_code_from,
    country_from_website,
    default_draft_language,
    pack,
    resolve_language,
)
from marketingiq.application.signatures import SenderIdentity, sender_identity
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.campaigns import (
    CampaignChannel,
    CampaignDraft,
    CampaignDraftReviewEvent,
    CampaignDraftStatus,
    CampaignReviewAction,
)
from marketingiq.domain.models import (
    AuditLog,
    BuyerRoleMatch,
    Company,
    CompanyFact,
    ContactCandidate,
    ContactEmail,
    DataClassification,
    LeadQualification,
    OrganizationCompany,
    Product,
    QualificationStatus,
    RedistributionStatus,
)

WORKFLOW_VERSION = "deterministic-campaign-draft-v1"

DEFAULT_CTA = (
    "Would a 20-minute conversation be useful to explore whether this could fit your priorities?"
)
PURSUIT_STATUSES = {QualificationStatus.HIGH_PRIORITY, QualificationStatus.QUALIFIED}
ALIGNED_ROLE_MATCHES = {
    BuyerRoleMatch.EXACT,
    BuyerRoleMatch.STRONG,
    BuyerRoleMatch.PARTIAL,
}


_BULLET = re.compile(r"^\s*(?:[-*•▪◦·]|\d{1,2}[.)])\s+(.+)$")


def product_proof_points(product: Product, limit: int = 5) -> list[str]:
    """Customer results the product owner entered; used word for word, never invented."""
    out: list[str] = []
    for item in product.proof_points or []:
        text = " ".join(str(item).split())[:300]
        if text and text not in out:
            out.append(text)
    return out[:limit]


def product_capabilities(product: Product, limit: int = 4) -> list[str]:
    """Short capability lines from the product's knowledge base (its bullet points)."""

    items: list[str] = []
    for line in (product.knowledge_base or "").splitlines():
        match = _BULLET.match(line)
        if not match:
            continue
        text = " ".join(match.group(1).split()).rstrip(".;")
        if 12 <= len(text) <= 160 and text not in items:
            items.append(text)
        if len(items) >= limit:
            break
    return items


def sender_intro(phrases, sender: SenderIdentity | None) -> str:
    """One sentence saying who is writing, from the sender's saved signature details."""

    if sender is None or not (sender.name or sender.company):
        return ""
    if sender.name and sender.title and sender.company:
        return phrases.intro_full.format(
            name=sender.name, title=sender.title, company=sender.company
        )
    if sender.name and sender.company:
        return phrases.intro_name.format(name=sender.name, company=sender.company)
    return phrases.intro_company.format(company=sender.company)


class CampaignDraftService:
    """Create grounded drafts and preserve all human review actions as immutable events."""

    def __init__(
        self, session: Session, tenant: TenantContext, now: datetime | None = None
    ) -> None:
        self.session = session
        self.tenant = tenant
        self.now = now or datetime.now(UTC)
        self.freshness = FitAssessmentFreshnessService(session, tenant, now=self.now)

    def generate(
        self,
        relationship_id: str,
        qualification_id: str,
        contact_id: str,
        channel: CampaignChannel = CampaignChannel.EMAIL,
        call_to_action: str | None = None,
        language: str | None = None,
    ) -> CampaignDraft:
        require_permission(self.tenant, Permission.GENERATE_CAMPAIGN_DRAFT)
        if channel != CampaignChannel.EMAIL:
            raise ConflictError("CAMPAIGN_DRAFT_CHANNEL_UNSUPPORTED")

        relationship = self._relationship(relationship_id)
        qualification = self._qualification(relationship, qualification_id)
        contact = self._contact(relationship, qualification, contact_id)
        product = self._product(qualification.product_id)

        if not (product.value_proposition or "").strip():
            raise ConflictError("CAMPAIGN_DRAFT_VALUE_PROPOSITION_REQUIRED")
        if contact.buyer_role_match not in ALIGNED_ROLE_MATCHES:
            raise ConflictError("CAMPAIGN_DRAFT_BUYER_ROLE_ALIGNMENT_REQUIRED")
        blocked = targeting_block_reason(contact)
        if blocked:
            raise ConflictError(f"CAMPAIGN_DRAFT_{blocked}")
        if not self._has_verified_email(contact.id):
            raise ConflictError("CAMPAIGN_DRAFT_VERIFIED_EMAIL_REQUIRED")

        company = self.session.get(Company, relationship.company_id)
        if company is None:
            raise NotFoundError("Company not found")
        try:
            draft_language = resolve_language(
                language or default_draft_language(), self.company_country(company)
            )
        except ValueError as error:
            raise ConflictError("CAMPAIGN_DRAFT_LANGUAGE_UNSUPPORTED") from error
        # The fixed template exists only for languages with a reviewed phrase pack.
        template_language = draft_language if draft_language in LANGUAGES else DEFAULT_LANGUAGE

        cta = (call_to_action or pack(template_language).default_cta).strip()
        self._validate_content("placeholder", "placeholder", cta, allow_placeholders=True)

        sender = sender_identity(
            self.session, self.tenant.organization_id, self.tenant.actor_user_id
        )
        subject, body = self._compose(
            company.canonical_name, product, contact, cta, template_language, sender
        )
        positive_criteria = sorted(
            {
                str(item.get("criterion_id"))
                for item in (qualification.reasons or {}).get("positive_reasons", [])
                if item.get("criterion_id")
            }
        )
        fit_summary = (qualification.reasons or {}).get("fit_summary", {})
        message_angle = (
            "HIGH_FIT_ROLE_ALIGNMENT"
            if qualification.status == QualificationStatus.HIGH_PRIORITY
            else "QUALIFIED_ROLE_ALIGNMENT"
        )

        draft = CampaignDraft(
            organization_id=self.tenant.organization_id,
            organization_company_id=relationship.id,
            company_id=relationship.company_id,
            product_id=product.id,
            qualification_id=qualification.id,
            contact_id=contact.id,
            channel=channel,
            status=CampaignDraftStatus.DRAFT,
            subject=subject,
            body=body,
            call_to_action=cta,
            message_angle=message_angle,
            personalization_snapshot={
                "company_id": relationship.company_id,
                "product_id": product.id,
                "qualification_id": qualification.id,
                "contact_id": contact.id,
                "recommended_buyer_role": qualification.recommended_buyer_role,
                "buyer_role_match": contact.buyer_role_match.value,
                "qualification_status": qualification.status.value,
                "language": template_language,
                "requested_language": language or AUTO,
            },
            evidence_snapshot={
                "fit_assessment_id": qualification.fit_assessment_id,
                "qualification_id": qualification.id,
                "qualification_score": qualification.qualification_score,
                "fit_score": fit_summary.get("fit_score"),
                "fit_grade": fit_summary.get("fit_grade"),
                "criterion_ids": positive_criteria,
            },
            workflow_version=WORKFLOW_VERSION,
            created_by_user_id=self.tenant.actor_user_id,
            created_at=self.now,
            classification=DataClassification.MARKETINGIQ_DERIVED,
            redistribution_status=RedistributionStatus.INTERNAL_ONLY,
        )
        self.session.add(draft)
        self.session.flush()
        self._audit(
            "campaign_draft.generated",
            draft,
            {
                "channel": channel.value,
                "message_angle": message_angle,
                "workflow_version": WORKFLOW_VERSION,
            },
        )
        return draft

    def edit(
        self,
        relationship_id: str,
        draft_id: str,
        *,
        subject: str | None = None,
        body: str | None = None,
        call_to_action: str | None = None,
        reason: str | None = None,
    ) -> CampaignDraftReviewEvent:
        require_permission(self.tenant, Permission.REVIEW_CAMPAIGN_DRAFT)
        draft = self.get(relationship_id, draft_id)
        current = self.effective_state_for(draft)
        if current["status"] == CampaignDraftStatus.APPROVED:
            raise ConflictError("CAMPAIGN_DRAFT_ALREADY_APPROVED")
        if subject is None and body is None and call_to_action is None:
            raise ValueError("At least one editable field is required")

        next_subject = current["subject"] if subject is None else subject.strip()
        next_body = current["body"] if body is None else body.strip()
        next_cta = current["call_to_action"] if call_to_action is None else call_to_action.strip()
        self._validate_content(next_subject, next_body, next_cta)
        event = self._append_event(
            draft,
            CampaignReviewAction.EDIT,
            CampaignDraftStatus.DRAFT,
            next_subject,
            next_body,
            next_cta,
            reason,
        )
        self._audit("campaign_draft.edited", draft, {"revision_number": event.revision_number})
        return event

    def approve(
        self, relationship_id: str, draft_id: str, reason: str | None = None
    ) -> CampaignDraftReviewEvent:
        require_permission(self.tenant, Permission.REVIEW_CAMPAIGN_DRAFT)
        draft = self.get(relationship_id, draft_id)
        current = self.effective_state_for(draft)
        if current["status"] == CampaignDraftStatus.APPROVED:
            raise ConflictError("CAMPAIGN_DRAFT_ALREADY_APPROVED")
        if current["status"] == CampaignDraftStatus.REJECTED:
            raise ConflictError("CAMPAIGN_DRAFT_EDIT_REQUIRED_AFTER_REJECTION")

        self._validate_for_approval(draft, relationship_id)
        event = self._append_event(
            draft,
            CampaignReviewAction.APPROVE,
            CampaignDraftStatus.APPROVED,
            current["subject"],
            current["body"],
            current["call_to_action"],
            reason,
        )
        self._audit("campaign_draft.approved", draft, {"revision_number": event.revision_number})
        return event

    def reject(
        self, relationship_id: str, draft_id: str, reason: str
    ) -> CampaignDraftReviewEvent:
        require_permission(self.tenant, Permission.REVIEW_CAMPAIGN_DRAFT)
        draft = self.get(relationship_id, draft_id)
        current = self.effective_state_for(draft)
        if current["status"] == CampaignDraftStatus.APPROVED:
            raise ConflictError("CAMPAIGN_DRAFT_ALREADY_APPROVED")
        if current["status"] == CampaignDraftStatus.REJECTED:
            raise ConflictError("CAMPAIGN_DRAFT_ALREADY_REJECTED")
        clean_reason = reason.strip()
        if not clean_reason:
            raise ValueError("Rejection reason is required")
        if len(clean_reason) > 500:
            raise ValueError("reason must not exceed 500 characters")
        event = self._append_event(
            draft,
            CampaignReviewAction.REJECT,
            CampaignDraftStatus.REJECTED,
            current["subject"],
            current["body"],
            current["call_to_action"],
            clean_reason,
        )
        self._audit("campaign_draft.rejected", draft, {"revision_number": event.revision_number})
        return event

    def history(self, relationship_id: str, draft_id: str) -> list[CampaignDraftReviewEvent]:
        require_permission(self.tenant, Permission.READ)
        draft = self.get(relationship_id, draft_id)
        return list(
            self.session.scalars(
                select(CampaignDraftReviewEvent)
                .where(
                    CampaignDraftReviewEvent.organization_id == self.tenant.organization_id,
                    CampaignDraftReviewEvent.draft_id == draft.id,
                )
                .order_by(CampaignDraftReviewEvent.revision_number.asc())
            )
        )

    def effective_state(self, relationship_id: str, draft_id: str) -> dict:
        require_permission(self.tenant, Permission.READ)
        return self.effective_state_for(self.get(relationship_id, draft_id))

    def effective_state_for(self, draft: CampaignDraft) -> dict:
        latest = self._latest_event(draft.id)
        if latest is None:
            return {
                "status": CampaignDraftStatus.DRAFT,
                "subject": draft.subject,
                "body": draft.body,
                "call_to_action": draft.call_to_action,
                "revision_number": 0,
                "last_action": None,
                "last_action_at": None,
            }
        return {
            "status": latest.status,
            "subject": latest.subject,
            "body": latest.body,
            "call_to_action": latest.call_to_action,
            "revision_number": latest.revision_number,
            "last_action": latest.action,
            "last_action_at": latest.created_at,
        }

    def list(self, relationship_id: str) -> list[CampaignDraft]:
        require_permission(self.tenant, Permission.READ)
        self._relationship(relationship_id)
        return list(
            self.session.scalars(
                select(CampaignDraft)
                .where(
                    CampaignDraft.organization_id == self.tenant.organization_id,
                    CampaignDraft.organization_company_id == relationship_id,
                )
                .order_by(CampaignDraft.created_at.desc(), CampaignDraft.id.desc())
            )
        )

    def get(self, relationship_id: str, draft_id: str) -> CampaignDraft:
        require_permission(self.tenant, Permission.READ)
        self._relationship(relationship_id)
        draft = self.session.scalar(
            select(CampaignDraft).where(
                CampaignDraft.id == draft_id,
                CampaignDraft.organization_id == self.tenant.organization_id,
                CampaignDraft.organization_company_id == relationship_id,
            )
        )
        if draft is None:
            raise NotFoundError("Campaign draft not found")
        return draft

    def _validate_for_approval(self, draft: CampaignDraft, relationship_id: str) -> None:
        relationship = self._relationship(relationship_id)
        qualification = self._qualification(relationship, draft.qualification_id)
        contact = self._contact(relationship, qualification, draft.contact_id)
        if contact.buyer_role_match not in ALIGNED_ROLE_MATCHES:
            raise ConflictError("CAMPAIGN_DRAFT_BUYER_ROLE_ALIGNMENT_REQUIRED")
        blocked = targeting_block_reason(contact)
        if blocked:
            raise ConflictError(f"CAMPAIGN_DRAFT_{blocked}")
        if not self._has_verified_email(contact.id):
            raise ConflictError("CAMPAIGN_DRAFT_VERIFIED_EMAIL_REQUIRED")

    def _append_event(
        self,
        draft: CampaignDraft,
        action: CampaignReviewAction,
        status: CampaignDraftStatus,
        subject: str,
        body: str,
        call_to_action: str,
        reason: str | None,
    ) -> CampaignDraftReviewEvent:
        clean_reason = reason.strip() if reason else None
        if clean_reason and len(clean_reason) > 500:
            raise ValueError("reason must not exceed 500 characters")
        latest = self._latest_event(draft.id)
        revision_number = 1 if latest is None else latest.revision_number + 1
        event = CampaignDraftReviewEvent(
            organization_id=self.tenant.organization_id,
            draft_id=draft.id,
            revision_number=revision_number,
            action=action,
            status=status,
            subject=subject,
            body=body,
            call_to_action=call_to_action,
            reason=clean_reason,
            created_by_user_id=self.tenant.actor_user_id,
            created_at=self.now,
        )
        self.session.add(event)
        self.session.flush()
        return event

    def _latest_event(self, draft_id: str) -> CampaignDraftReviewEvent | None:
        return self.session.scalar(
            select(CampaignDraftReviewEvent)
            .where(
                CampaignDraftReviewEvent.organization_id == self.tenant.organization_id,
                CampaignDraftReviewEvent.draft_id == draft_id,
            )
            .order_by(CampaignDraftReviewEvent.revision_number.desc())
            .limit(1)
        )

    def _audit(self, action: str, draft: CampaignDraft, extra: dict | None = None) -> None:
        metadata = {
            "company_id": draft.company_id,
            "product_id": draft.product_id,
            "qualification_id": draft.qualification_id,
            "contact_id": draft.contact_id,
            "channel": draft.channel.value,
        }
        if extra:
            metadata.update(extra)
        self.session.add(
            AuditLog(
                organization_id=self.tenant.organization_id,
                actor_user_id=self.tenant.actor_user_id,
                action=action,
                entity_type="campaign_draft",
                entity_id=draft.id,
                metadata_json=metadata,
            )
        )

    @staticmethod
    def _validate_content(
        subject: str,
        body: str,
        call_to_action: str,
        *,
        allow_placeholders: bool = False,
    ) -> None:
        if not allow_placeholders:
            if not subject.strip():
                raise ValueError("subject must not be blank")
            if len(subject) > 255:
                raise ValueError("subject must not exceed 255 characters")
            if not body.strip():
                raise ValueError("body must not be blank")
            if len(body) > 20000:
                raise ValueError("body must not exceed 20000 characters")
        if not call_to_action.strip():
            raise ValueError("call_to_action must not be blank")
        if len(call_to_action) > 500:
            raise ValueError("call_to_action must not exceed 500 characters")

    def _relationship(self, relationship_id: str) -> OrganizationCompany:
        item = self.session.scalar(
            select(OrganizationCompany).where(
                OrganizationCompany.id == relationship_id,
                OrganizationCompany.organization_id == self.tenant.organization_id,
            )
        )
        if item is None:
            raise NotFoundError("Company relationship not found")
        return item

    def _qualification(
        self, relationship: OrganizationCompany, qualification_id: str
    ) -> LeadQualification:
        item = self.session.scalar(
            select(LeadQualification).where(
                LeadQualification.id == qualification_id,
                LeadQualification.organization_id == self.tenant.organization_id,
                LeadQualification.organization_company_id == relationship.id,
                LeadQualification.company_id == relationship.company_id,
            )
        )
        if item is None:
            raise NotFoundError("Lead qualification not found")
        if item.status not in PURSUIT_STATUSES:
            raise ConflictError("CAMPAIGN_DRAFT_QUALIFICATION_NOT_ACTIONABLE")
        freshness = self.freshness.get(relationship.id, item.fit_assessment_id)
        if not freshness["is_current"]:
            raise ConflictError("CAMPAIGN_DRAFT_REQUALIFICATION_REQUIRED")
        return item

    def _contact(
        self,
        relationship: OrganizationCompany,
        qualification: LeadQualification,
        contact_id: str,
    ) -> ContactCandidate:
        item = self.session.scalar(
            select(ContactCandidate).where(
                ContactCandidate.id == contact_id,
                ContactCandidate.organization_id == self.tenant.organization_id,
                ContactCandidate.organization_company_id == relationship.id,
                ContactCandidate.company_id == relationship.company_id,
                ContactCandidate.qualification_id == qualification.id,
            )
        )
        if item is None:
            raise NotFoundError("Contact not found for this qualification")
        return item

    def _product(self, product_id: str) -> Product:
        from marketingiq.application.access import ensure_product_allowed

        ensure_product_allowed(self.tenant, product_id)
        product = self.session.scalar(
            select(Product).where(
                Product.id == product_id,
                Product.organization_id == self.tenant.organization_id,
            )
        )
        if product is None:
            raise NotFoundError("Product not found")
        return product

    def company_country(self, company: Company) -> str | None:
        """Country for "Auto" language: the record, else a researched fact, else the web TLD."""
        if company.country_code:
            return company.country_code
        facts = self.session.scalars(
            select(CompanyFact.value)
            .where(
                CompanyFact.company_id == company.id,
                CompanyFact.fact_key.in_(("country", "country_code", "headquarters_country")),
                or_(
                    CompanyFact.organization_id.is_(None),
                    CompanyFact.organization_id == self.tenant.organization_id,
                ),
            )
            .order_by(CompanyFact.observed_at.desc())
            .limit(5)
        )
        for value in facts:
            code = country_code_from(value)
            if code:
                return code
        return country_from_website(company.website_url)

    def _has_verified_email(self, contact_id: str) -> bool:
        return (
            self.session.scalar(
                select(ContactEmail.id).where(
                    ContactEmail.contact_id == contact_id,
                    sendable_condition(),
                )
            )
            is not None
        )

    @staticmethod
    def _compose(
        company_name: str,
        product: Product,
        contact: ContactCandidate,
        call_to_action: str,
        language: str = DEFAULT_LANGUAGE,
        sender: SenderIdentity | None = None,
    ) -> tuple[str, str]:
        """Greeting, who is writing, why them, what the product does, one ask, sign-off."""

        phrases = pack(language)
        first_name = (contact.first_name or "").strip()
        greeting = (
            phrases.greeting_named.format(first_name=first_name) if first_name else phrases.greeting
        )
        intro = sender_intro(phrases, sender)
        if contact.job_title:
            relevance = phrases.relevance_with_title.format(
                job_title=contact.job_title.strip(), company=company_name, product=product.name
            )
        else:
            relevance = phrases.relevance.format(company=company_name, product=product.name)
        capabilities = product_capabilities(product)
        what = product.value_proposition.strip()
        if capabilities:
            what += "\n\n" + phrases.capabilities.format(product=product.name) + "\n"
            what += "\n".join(f"• {item}" for item in capabilities)
        subject = phrases.subject.format(product=product.name, company=company_name)[:255]
        parts = [greeting, f"{intro} {relevance}" if intro else relevance, what, call_to_action]
        body = "\n\n".join([*parts, phrases.closing])
        return subject, body
