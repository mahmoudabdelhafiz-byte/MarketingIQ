"""Multi-channel outreach sequences, drafted for a person to approve and send themselves.

A sequence is planned from the product playbook (4-6 steps over email, LinkedIn, WhatsApp and
calls), placed on local working days (weekends, Eid and the last ten days of Ramadan skipped),
and every step's text is drafted from the versioned ``sequence-step`` prompt (or an English or
Arabic template when AI is not configured). Nothing here sends anything: LinkedIn, WhatsApp and
call steps are done by a person; the first email goes through the Campaigns tab approval flow.

Consent (Saudi and Egyptian PDPL): for companies in CONSENT_REQUIRED_COUNTRIES (default SA,EG)
the sequence opens on LinkedIn and every email or call step stays BLOCKED until a consent record
exists for that person. WhatsApp always needs the person's opt-in. A person on the
do-not-contact list gets no steps at all.
"""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.errors import ConflictError, NotFoundError
from marketingiq.application.languages import (
    default_draft_language,
    language_name,
    resolve_language,
)
from marketingiq.application.lead_scoring import LeadScoringService
from marketingiq.application.local_calendar import calendar_note, local_date, next_outreach_day
from marketingiq.application.plans import AI, ensure_allowance
from marketingiq.application.prompt_runner import PromptRunError, PromptRunner
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import AuditLog
from marketingiq.domain.outbound import SuppressionEntry
from marketingiq.domain.outreach_plans import (
    ConsentBasis,
    ContactConsent,
    OutreachSequenceStep,
    SequenceStepStatus,
)
from marketingiq.prompts import load_prompt

EMAIL_CHANNELS = {"EMAIL", "EMAIL_FOLLOW_UP", "EMAIL_BREAKUP"}
LINKEDIN_CHANNELS = {"LINKEDIN_CONNECT", "LINKEDIN_MESSAGE"}
OPEN_STATUSES = (SequenceStepStatus.DRAFT, SequenceStepStatus.BLOCKED)
LAWS = {"SA": "Saudi PDPL", "EG": "Egypt PDPL", "AE": "UAE PDPL"}
LIMITS = {"LINKEDIN_CONNECT": 300, "LINKEDIN_MESSAGE": 700, "WHATSAPP": 500}
PLAYBOOK_AI_ACTION = "playbook.ai_assist"


def consent_countries() -> set[str]:
    raw = os.getenv("CONSENT_REQUIRED_COUNTRIES", "SA,EG")
    return {part.strip().upper() for part in raw.split(",") if part.strip()}


def strict_consent_countries() -> set[str]:
    """Countries where even B2B cold email needs the person's prior consent (Germany, Italy)."""
    raw = os.getenv("STRICT_CONSENT_COUNTRIES", "DE,IT")
    return {part.strip().upper() for part in raw.split(",") if part.strip()}


def sender_name() -> str:
    return os.getenv("OUTREACH_SENDER_NAME", "").strip() or "Barmageyat"


def active_consents(
    session: Session, organization_id: str, contact_id: str
) -> list[ContactConsent]:
    return list(
        session.scalars(
            select(ContactConsent).where(
                ContactConsent.organization_id == organization_id,
                ContactConsent.contact_id == contact_id,
                ContactConsent.withdrawn_at.is_(None),
            )
        )
    )


def has_consent(consents: list[ContactConsent], channel: str) -> bool:
    return any(c.channel in {channel, "ANY"} for c in consents)


def arrange(steps: list[dict[str, Any]], consent_mode: bool) -> list[dict[str, Any]]:
    """In consent mode, open on LinkedIn and ask permission before any email or call."""
    steps = [dict(step) for step in steps]
    if not consent_mode:
        return steps
    linkedin = [s for s in steps if s["channel"] in LINKEDIN_CHANNELS]
    others = [s for s in steps if s["channel"] not in LINKEDIN_CHANNELS]
    opening = [
        {
            "channel": "LINKEDIN_CONNECT",
            "day": 0,
            "purpose": next(
                (s["purpose"] for s in linkedin if s["channel"] == "LINKEDIN_CONNECT"),
                "Connect without a pitch; reference a true, specific reason.",
            ),
        },
        {
            "channel": "LINKEDIN_MESSAGE",
            "day": 3,
            "purpose": (
                "Ask permission to send a short overview by email (record consent if they agree)."
            ),
        },
    ]
    rest = [{**s, "day": 7 + s["day"]} for s in others][: 6 - len(opening)]
    ordered = opening + rest
    for number, step in enumerate(ordered, start=1):
        step["step"] = number
    return ordered


class SequenceService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        runner: PromptRunner | None = None,
        now: datetime | None = None,
    ):
        self.session = session
        self.tenant = tenant
        self.runner = runner or PromptRunner(None)
        self.now = now or datetime.now(UTC)
        self.scoring = LeadScoringService(session, tenant, self.now)

    # ------------------------------------------------------------------ planning
    def plan(
        self,
        relationship_id: str,
        product_id: str,
        contact_id: str,
        language: str | None = None,
    ) -> list[dict[str, Any]]:
        require_permission(self.tenant, Permission.GENERATE_CAMPAIGN_DRAFT)
        rel, company, product, playbook = self.scoring.scope(relationship_id, product_id)
        contact = next((c for c in self.scoring.contacts(rel, product) if c.id == contact_id), None)
        if contact is None:
            raise NotFoundError("Contact not found for this company and product")
        score = self.scoring.score(relationship_id, product_id)
        if score["disqualified"]:
            raise ConflictError("LEAD_DISQUALIFIED")
        country = score["country"]
        consent_mode = country in consent_countries()
        lang = resolve_language(language or default_draft_language(), country)
        segment = score["segment"] or (
            playbook.icp["segments"][0] if playbook.icp["segments"] else {}
        )
        signals = [s for s in score["signals"] if not s.get("stale")]
        consents = active_consents(self.session, self.tenant.organization_id, contact.id)
        suppressed = self._suppressed(contact)
        context = {
            "playbook": playbook,
            "product": product,
            "company_name": company.canonical_name,
            "contact": contact,
            "segment": segment,
            "signals": signals,
            "language": lang,
            "country": country,
        }
        self.session.execute(
            delete(OutreachSequenceStep).where(
                OutreachSequenceStep.organization_id == self.tenant.organization_id,
                OutreachSequenceStep.organization_company_id == rel.id,
                OutreachSequenceStep.product_id == product.id,
                OutreachSequenceStep.contact_id == contact.id,
                OutreachSequenceStep.status.in_(OPEN_STATUSES),
            )
        )
        start, previous = local_date(self.now, country), None
        created = []
        for spec in arrange(playbook.sequence, consent_mode):
            earliest = start + timedelta(days=spec["day"])
            if previous and earliest <= previous:
                earliest = previous + timedelta(days=1)
            day = next_outreach_day(earliest, country)
            previous = day.day
            status, reason = self._gate(
                spec["channel"], consent_mode, consents, suppressed, country
            )
            if playbook.status != "active" and not (product.value_proposition or "").strip():
                status, reason = SequenceStepStatus.BLOCKED, "Product scope not confirmed yet"
            note = calendar_note(day)
            subject, body, source, ref = self._draft(spec, context, note, status)
            step = OutreachSequenceStep(
                organization_id=self.tenant.organization_id,
                organization_company_id=rel.id,
                product_id=product.id,
                contact_id=contact.id,
                playbook=playbook.ref,
                step=spec["step"],
                channel=spec["channel"],
                purpose=spec["purpose"][:500],
                planned_for=day.day,
                calendar_note=note[:255],
                language=lang,
                subject=subject,
                body=body,
                status=status,
                blocked_reason=reason,
                draft_source=source,
                prompt_ref=ref,
                evidence=[
                    {"label": s.get("label"), "quote": s.get("quote"), "url": s.get("source_url")}
                    for s in signals
                ],
                created_by_user_id=self.tenant.actor_user_id,
            )
            self.session.add(step)
            created.append(step)
        self.session.flush()
        return [step_output(s) for s in created]

    def list(self, relationship_id: str, product_id: str, contact_id: str | None = None):
        require_permission(self.tenant, Permission.READ)
        query = select(OutreachSequenceStep).where(
            OutreachSequenceStep.organization_id == self.tenant.organization_id,
            OutreachSequenceStep.organization_company_id == relationship_id,
            OutreachSequenceStep.product_id == product_id,
        )
        if contact_id:
            query = query.where(OutreachSequenceStep.contact_id == contact_id)
        rows = self.session.scalars(
            query.order_by(OutreachSequenceStep.contact_id, OutreachSequenceStep.step)
        )
        return [step_output(s) for s in rows]

    def decide(
        self,
        relationship_id: str,
        step_id: str,
        action: str,
        subject: str | None = None,
        body: str | None = None,
    ) -> dict[str, Any]:
        require_permission(self.tenant, Permission.REVIEW_CAMPAIGN_DRAFT)
        step = self.session.scalar(
            select(OutreachSequenceStep).where(
                OutreachSequenceStep.id == step_id,
                OutreachSequenceStep.organization_id == self.tenant.organization_id,
                OutreachSequenceStep.organization_company_id == relationship_id,
            )
        )
        if step is None:
            raise NotFoundError("Sequence step not found")
        targets = {
            "approve": SequenceStepStatus.APPROVED,
            "done": SequenceStepStatus.DONE,
            "skip": SequenceStepStatus.SKIPPED,
        }
        if action not in targets:
            raise ConflictError("UNKNOWN_ACTION")
        if step.status == SequenceStepStatus.BLOCKED and action != "skip":
            raise ConflictError("STEP_BLOCKED")
        if step.status in {SequenceStepStatus.DONE, SequenceStepStatus.SKIPPED}:
            raise ConflictError("STEP_ALREADY_CLOSED")
        if body is not None and body.strip():
            step.body = body.strip()
        if subject is not None and step.channel in EMAIL_CHANNELS:
            step.subject = subject.strip()[:255] or step.subject
        step.status = targets[action]
        step.decided_by_user_id = self.tenant.actor_user_id
        step.decided_at = self.now
        self.session.flush()
        return step_output(step)

    # ------------------------------------------------------------------ consent
    def record_consent(
        self,
        relationship_id: str,
        contact_id: str,
        channel: str,
        basis: str,
        source: str,
        obtained_on: date | None = None,
    ) -> dict[str, Any]:
        require_permission(self.tenant, Permission.RECORD_ENGAGEMENT)
        channel = channel.upper()
        if channel not in {"EMAIL", "WHATSAPP", "ANY"}:
            raise ConflictError("UNKNOWN_CHANNEL")
        if not (source or "").strip():
            raise ConflictError("CONSENT_SOURCE_REQUIRED")
        self._contact(relationship_id, contact_id)
        consent = ContactConsent(
            organization_id=self.tenant.organization_id,
            contact_id=contact_id,
            channel=channel,
            basis=ConsentBasis(basis),
            source=source.strip()[:500],
            obtained_on=obtained_on,
            recorded_by_user_id=self.tenant.actor_user_id,
            recorded_at=self.now,
        )
        self.session.add(consent)
        self.session.flush()
        self._unblock(contact_id)
        return consent_output(consent)

    def withdraw_consent(self, relationship_id: str, consent_id: str, reason: str) -> dict:
        require_permission(self.tenant, Permission.RECORD_ENGAGEMENT)
        consent = self.session.scalar(
            select(ContactConsent).where(
                ContactConsent.id == consent_id,
                ContactConsent.organization_id == self.tenant.organization_id,
            )
        )
        if consent is None:
            raise NotFoundError("Consent record not found")
        self._contact(relationship_id, consent.contact_id)
        consent.withdrawn_at = self.now
        consent.withdrawn_reason = (reason or "Withdrawn")[:255]
        self.session.flush()
        return consent_output(consent)

    def consents(self, relationship_id: str, contact_id: str) -> list[dict[str, Any]]:
        require_permission(self.tenant, Permission.READ)
        self._contact(relationship_id, contact_id)
        rows = self.session.scalars(
            select(ContactConsent)
            .where(
                ContactConsent.organization_id == self.tenant.organization_id,
                ContactConsent.contact_id == contact_id,
            )
            .order_by(ContactConsent.recorded_at.desc())
        )
        return [consent_output(c) for c in rows]

    # ------------------------------------------------------------------ helpers
    def _gate(self, channel, consent_mode, consents, suppressed, country):
        if suppressed:
            return SequenceStepStatus.SKIPPED, "On the do-not-contact list"
        law = LAWS.get(country or "", "data-protection rules")
        if channel == "WHATSAPP" and not has_consent(consents, "WHATSAPP"):
            return SequenceStepStatus.BLOCKED, "WhatsApp needs the person's opt-in first"
        if consent_mode and channel in EMAIL_CHANNELS and not has_consent(consents, "EMAIL"):
            return SequenceStepStatus.BLOCKED, f"Consent needed before marketing email ({law})"
        if consent_mode and channel == "CALL" and not has_consent(consents, "ANY"):
            return SequenceStepStatus.BLOCKED, f"Consent needed before a marketing call ({law})"
        return SequenceStepStatus.DRAFT, None

    def _unblock(self, contact_id: str) -> None:
        consents = active_consents(self.session, self.tenant.organization_id, contact_id)
        for step in self.session.scalars(
            select(OutreachSequenceStep).where(
                OutreachSequenceStep.organization_id == self.tenant.organization_id,
                OutreachSequenceStep.contact_id == contact_id,
                OutreachSequenceStep.status == SequenceStepStatus.BLOCKED,
            )
        ):
            needed = (
                "WHATSAPP"
                if step.channel == "WHATSAPP"
                else ("ANY" if step.channel == "CALL" else "EMAIL")
            )
            if (step.blocked_reason or "").startswith(("Consent", "WhatsApp")) and has_consent(
                consents, needed
            ):
                step.status, step.blocked_reason = SequenceStepStatus.DRAFT, None
        self.session.flush()

    def _suppressed(self, contact) -> bool:
        emails = [c.email.lower() for c in contact.channels]
        if not emails:
            return False
        return (
            self.session.scalar(
                select(SuppressionEntry.id).where(
                    SuppressionEntry.organization_id == self.tenant.organization_id,
                    SuppressionEntry.email_normalized.in_(emails),
                )
            )
            is not None
        )

    def _contact(self, relationship_id: str, contact_id: str):
        from marketingiq.domain.models import ContactCandidate

        contact = self.session.scalar(
            select(ContactCandidate).where(
                ContactCandidate.id == contact_id,
                ContactCandidate.organization_id == self.tenant.organization_id,
                ContactCandidate.organization_company_id == relationship_id,
            )
        )
        if contact is None:
            raise NotFoundError("Contact not found")
        return contact

    def _draft(self, spec, context, note, status):
        channel = spec["channel"]
        if status == SequenceStepStatus.SKIPPED:
            return None, "(Not drafted: the person is on the do-not-contact list.)", "NONE", None
        if channel == "EMAIL":
            body = (
                "Draft, approve and send the first email from the Campaigns tab (prompt "
                f"{load_prompt('campaign-email').ref}); it uses the same signals and angle."
            )
            return None, body, "CAMPAIGNS_TAB", None
        if self.runner.configured:
            try:
                return self._ai_draft(spec, context, note)
            except PromptRunError:
                pass
        subject, body = template_draft(channel, spec["purpose"], context, note)
        if channel in EMAIL_CHANNELS:
            body += "\n\n" + email_opt_out_line(context["language"])
        return subject, body, "TEMPLATE", None

    def _ai_draft(self, spec, context, note):
        prompt = load_prompt("sequence-step")
        contact, product = context["contact"], context["product"]
        segment = context["segment"] or {}
        angle = segment.get("angle_ar") if context["language"] == "ar" else segment.get("angle")
        payload = {
            "channel": spec["channel"],
            "purpose": spec["purpose"],
            "language_name": language_name(context["language"]),
            "recipient_first_name": contact.first_name,
            "recipient_title": contact.job_title,
            "company_name": context["company_name"],
            "product_name": product.name,
            "product_value_proposition": product.value_proposition,
            "segment_angle": angle if context["playbook"].status == "active" else None,
            "buying_signals": [
                {
                    "key": f"signal:{s.get('signal')}",
                    "label": s.get("label"),
                    "quote": s.get("quote"),
                }
                for s in context["signals"]
            ],
            "calendar_note": note,
            "sender_name": sender_name(),
        }
        ensure_allowance(self.session, self.tenant.organization_id, AI)
        result = self.runner.run(prompt, payload, max_tokens=700)
        body = str(result.data.get("body") or "").strip()
        if not body or len(body) > LIMITS.get(spec["channel"], 2000):
            raise PromptRunError("INVALID_PROVIDER_RESPONSE")
        if spec["channel"] == "WHATSAPP" and "STOP" not in body and "إيقاف" not in body:
            body += "\n" + opt_out_line(context["language"])
        if spec["channel"] in EMAIL_CHANNELS:
            body += "\n\n" + email_opt_out_line(context["language"])
        subject = result.data.get("subject") if spec["channel"] in EMAIL_CHANNELS else None
        self.session.add(
            AuditLog(
                organization_id=self.tenant.organization_id,
                actor_user_id=self.tenant.actor_user_id,
                action=PLAYBOOK_AI_ACTION,
                entity_type="outreach_sequence_step",
                entity_id=context["contact"].id,
                metadata_json={
                    "source": "AI",
                    "prompt": result.prompt_ref,
                    "model": result.model,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                },
            )
        )
        return (str(subject)[:255] if subject else None), body, "AI", result.prompt_ref


def opt_out_line(language: str) -> str:
    return "للإيقاف أرسل: إيقاف" if language == "ar" else "Reply STOP to stop these messages."


def email_opt_out_line(language: str) -> str:
    """Every email carries an opt-out; a reply of 'unsubscribe' goes on the suppression list."""
    if language == "ar":
        return "إذا كنتم لا ترغبون في تلقي رسائل منا، يكفي الرد بكلمة «إلغاء» ولن نراسلكم مجدداً."
    return "If you'd rather not hear from us, reply \"unsubscribe\" and we won't email you again."


def template_draft(channel: str, purpose: str, context: dict, note: str):
    """Plain, truthful drafts for when AI is not configured (English or Arabic)."""
    contact, product, playbook = context["contact"], context["product"], context["playbook"]
    arabic = context["language"] == "ar"
    first = contact.first_name or ("" if arabic else "there")
    company, name = context["company_name"], product.name
    segment = context["segment"] or {}
    angle = segment.get("angle_ar" if arabic else "angle") or ""
    if playbook.status != "active":
        angle = (product.value_proposition or "").strip()
    signal = context["signals"][0] if context["signals"] else None
    questions = playbook.data.get("discovery_questions") or []
    ramadan = note.startswith("Ramadan")
    asks_permission = purpose.lower().startswith("ask permission")
    why_en = signal["quote"] if signal else "no public signal found; ask about current priorities"
    why_ar = signal["quote"] if signal else "لا توجد إشارة علنية؛ اسأل عن أولوياتهم الحالية"
    if arabic:
        greet = f"الأستاذ {first}،" if first else "مرحباً،"
        if ramadan:
            greet = f"رمضان كريم {('الأستاذ ' + first) if first else ''}،".replace(" ،", "،")
        text = {
            "LINKEDIN_CONNECT": (
                f"مرحباً {first}، اطلعت على ما نشرته {company} مؤخراً ({signal['label']}) "
                "ويسعدني التواصل معكم."
                if signal
                else f"مرحباً {first}، أعمل في برمجيات على {name} ويسعدني التواصل معكم."
            ),
            "LINKEDIN_MESSAGE": (
                f"شكراً على التواصل يا {first}. هل تسمحون لي بإرسال نبذة قصيرة عن {name} "
                "إلى بريدكم الإلكتروني؟"
                if asks_permission
                else f"شكراً على التواصل يا {first}. {angle} هل يفيدكم أن أشارككم كيف يعمل ذلك "
                f"لفريق مثل فريقكم في {company}؟"
            ),
            "EMAIL_FOLLOW_UP": f"{greet}\n\nزاوية أخرى لرسالتي السابقة: {angle}\n\n"
            "هل يناسبكم حديث قصير لمدة 15 دقيقة؟\n\nمع خالص التحية،",
            "EMAIL_BREAKUP": f"{greet}\n\nلا أريد إثقال بريدكم، لذا هذه آخر رسالة مني حالياً. "
            f"إن أصبح {name} مناسباً لـ {company}، يكفي الرد وسأرسل مواعيد "
            "تناسبكم.\n\nمع خالص التحية،",
            "WHATSAPP": f"{sender_name()} من برمجيات: مرحباً {first}، شكراً لموافقتكم على "
            f"التواصل. {angle} هل يناسبكم اتصال قصير هذا الأسبوع؟\n{opt_out_line('ar')}",
            "CALL": "نقاط الحديث:\n"
            f"- سبب التواصل الآن: {why_ar}\n"
            f"- {angle}\n"
            f"سؤال البداية: {questions[0] if questions else 'كيف تديرون ذلك اليوم؟'}",
        }
        subject = {
            "EMAIL_FOLLOW_UP": f"{name} لـ {company}",
            "EMAIL_BREAKUP": f"{name} لـ {company}",
        }
        return subject.get(channel), text[channel]
    greet = f"Hello {first},"
    if ramadan:
        greet = f"Ramadan Kareem {first},"
    text = {
        "LINKEDIN_CONNECT": (
            f"Hello {first}, I saw {company}'s recent update ({signal['label'].lower()}) and "
            "would be glad to connect."
            if signal
            else f"Hello {first}, I work on {name} at Barmageyat and would be glad to connect."
        ),
        "LINKEDIN_MESSAGE": (
            f"Thanks for connecting, {first}. May I send you a short overview of {name} by email?"
            if asks_permission
            else f"Thanks for connecting, {first}. {angle} Would it help if I shared how it works "
            f"for a team like yours at {company}?"
        ),
        "EMAIL_FOLLOW_UP": f"{greet}\n\nA different angle on my earlier note: {angle}\n\n"
        "Would a 15-minute conversation be useful?\n\nBest regards,",
        "EMAIL_BREAKUP": f"{greet}\n\nI don't want to fill your inbox, so this is my last note "
        f"for now. If {name} becomes relevant for {company}, just reply and I'll "
        "send a few times that suit you.\n\nBest regards,",
        "WHATSAPP": f"{sender_name()} from Barmageyat: Hello {first}, thank you for agreeing to "
        f"hear from us. {angle} Would a short call this week suit you?\n"
        f"{opt_out_line('en')}",
        "CALL": "Talking points:\n"
        f"- Why now: {why_en}\n"
        f"- {angle}\n"
        f"Opening question: {questions[0] if questions else 'How do you handle this today?'}",
    }
    subject = {
        "EMAIL_FOLLOW_UP": f"Re: {name} for {company}",
        "EMAIL_BREAKUP": f"Re: {name} for {company}",
    }
    return subject.get(channel), text[channel]


def step_output(step: OutreachSequenceStep) -> dict[str, Any]:
    return {
        "id": step.id,
        "contact_id": step.contact_id,
        "playbook": step.playbook,
        "step": step.step,
        "channel": step.channel,
        "purpose": step.purpose,
        "planned_for": step.planned_for,
        "calendar_note": step.calendar_note,
        "language": step.language,
        "subject": step.subject,
        "body": step.body,
        "status": step.status,
        "blocked_reason": step.blocked_reason,
        "draft_source": step.draft_source,
        "prompt_ref": step.prompt_ref,
        "evidence": step.evidence or [],
        "decided_at": step.decided_at,
    }


def consent_output(consent: ContactConsent) -> dict[str, Any]:
    return {
        "id": consent.id,
        "contact_id": consent.contact_id,
        "channel": consent.channel,
        "basis": consent.basis,
        "source": consent.source,
        "obtained_on": consent.obtained_on,
        "recorded_at": consent.recorded_at,
        "withdrawn_at": consent.withdrawn_at,
        "withdrawn_reason": consent.withdrawn_reason,
    }
