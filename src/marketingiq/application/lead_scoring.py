"""Playbook lead score (0-100) with the evidence behind every point.

Four parts, each capped by the playbook: firmographic fit (segment, country, size), buying
signals (fresh, sourced), stakeholders found (economic buyer, champion/evaluator, a sendable
email) and engagement (reply, positive reply, meeting). Unknown is never counted as a match:
it scores zero and is listed under ``gaps`` so a person can close it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.buying_signals import BuyingSignalService, company_domain
from marketingiq.application.email_policy import is_sendable
from marketingiq.application.errors import ConflictError, NotFoundError
from marketingiq.application.playbooks import Playbook, playbook_for_product
from marketingiq.application.role_resolver import translate_arabic_title
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.engagement import EngagementEventType, OutreachEngagementEvent
from marketingiq.domain.models import (
    Company,
    CompanyFact,
    ContactCandidate,
    DataClassification,
    LeadQualification,
    OrganizationCompany,
    Product,
)
from marketingiq.domain.pipeline import OpportunityStage, SalesOpportunity

TEXT_FACTS = ("industry", "company_description", "website_title", "business_services", "keywords")
SIZE_FACTS = ("employee_count", "employee_range", "company_size")
MEETING_STAGES = {OpportunityStage.MEETING, OpportunityStage.PROPOSAL, OpportunityStage.WON}
DISQUALIFYING_STATUSES = {"customer", "existing_customer", "disqualified", "do_not_contact"}


def _criterion(name, points, maximum, result, evidence=None, note=None) -> dict[str, Any]:
    return {
        "name": name,
        "points": points,
        "max": maximum,
        "result": result,
        "evidence": evidence or [],
        **({"note": note} if note else {}),
    }


class LeadScoringService:
    def __init__(self, session: Session, tenant: TenantContext, now: datetime | None = None):
        self.session = session
        self.tenant = tenant
        self.now = now or datetime.now(UTC)

    def score(self, relationship_id: str, product_id: str) -> dict[str, Any]:
        require_permission(self.tenant, Permission.READ)
        rel, company, product, playbook = self.scope(relationship_id, product_id)
        facts = self._facts(company.id)
        signals = BuyingSignalService(self.session, self.tenant, None, self.now).current(company.id)
        gaps: list[str] = []
        parts = [
            self._firmographic(playbook, company, facts, gaps),
            self._signals(playbook, signals, gaps),
            self._stakeholders(playbook, rel, product, gaps),
            self._engagement(playbook, rel, product),
        ]
        total = sum(part["points"] for part in parts)
        disqualified = None
        if (rel.lifecycle_status or "").strip().lower() in DISQUALIFYING_STATUSES:
            disqualified = f"Company status is '{rel.lifecycle_status}'"
            total = 0
        band = next(b for b in playbook.scoring["bands"] if total >= b["min"])
        return {
            "playbook": playbook.ref,
            "playbook_status": playbook.status,
            "product": product.name,
            "score": total,
            "tier": "D" if disqualified else band["tier"],
            "action": "Do not contact." if disqualified else band["action"],
            "disqualified": disqualified,
            "segment": parts[0].get("segment"),
            "parts": parts,
            "signals": [s for s in signals if s.get("signal") in _ids(playbook)],
            "gaps": gaps,
            "country": parts[0].get("country"),
            "contacts": parts[2]["people"],
            "scored_at": self.now,
        }

    # ------------------------------------------------------------------ parts
    def _firmographic(self, playbook, company, facts, gaps) -> dict[str, Any]:
        rules = playbook.scoring["firmographic"]
        criteria = []
        segment, segment_evidence = None, []
        texts = [(company.industry, "Company record (entered by your team)", None)]
        texts += [
            (_text(f["value"]), f["label"], f["url"]) for k in TEXT_FACTS for f in facts.get(k, [])
        ]
        for text, label, url in texts:
            if text and (match := playbook.segment_for([text])):
                segment, segment_evidence = match, [{"label": f"{label}: {text[:160]}", "url": url}]
                break
        if segment:
            criteria.append(
                _criterion(
                    "ICP segment",
                    rules["segment_match"],
                    rules["segment_match"],
                    "MATCH",
                    segment_evidence,
                    segment["label"],
                )
            )
        else:
            criteria.append(_criterion("ICP segment", 0, rules["segment_match"], "UNKNOWN"))
            gaps.append("Industry/segment not evidenced: run research or add an industry fact.")

        country, country_evidence = self.company_country(company, facts)
        if country is None:
            criteria.append(_criterion("Country", 0, rules["country_match"], "UNKNOWN"))
            gaps.append("Country unknown: add it to the company record or research a source.")
        elif country in playbook.icp["countries"]:
            criteria.append(
                _criterion(
                    "Country",
                    rules["country_match"],
                    rules["country_match"],
                    "MATCH",
                    country_evidence,
                    country,
                )
            )
        else:
            criteria.append(
                _criterion(
                    "Country", 0, rules["country_match"], "NO_MATCH", country_evidence, country
                )
            )

        low, high, size_evidence = self._size(company, facts)
        size_min, size_max = rules.get("size_min"), rules.get("size_max")
        if low is None and high is None:
            criteria.append(_criterion("Company size", 0, rules["size_match"], "UNKNOWN"))
            gaps.append("Employee count unknown: research it or add a customer-provided fact.")
        else:
            fits_low = size_min is None or (low or high) >= size_min
            fits_high = size_max is None or (low or high) <= size_max
            if fits_low and fits_high:
                result, points = "MATCH", rules["size_match"]
            elif high is not None and size_min is not None and high >= size_min:
                result, points = "PARTIAL_MATCH", rules["size_match"] // 2
            else:
                result, points = "NO_MATCH", 0
            target = f"{size_min or 0}-{size_max or 'any'}"
            note = f"{low or '?'}-{high or '?'} employees vs. target {target}"
            criteria.append(
                _criterion("Company size", points, rules["size_match"], result, size_evidence, note)
            )
        return {
            "part": "Firmographic fit",
            "points": min(sum(c["points"] for c in criteria), rules["max"]),
            "max": rules["max"],
            "criteria": criteria,
            "segment": segment,
            "country": country,
        }

    def _signals(self, playbook, signals, gaps) -> dict[str, Any]:
        rules = playbook.scoring["signals"]
        tiers = {item["id"]: item["tier"] for item in playbook.data["signals"]}
        criteria = []
        for signal in signals:
            tier = tiers.get(signal.get("signal"))
            if tier is None:
                continue
            points = 0 if signal.get("stale") else rules["tier_points"][str(tier)]
            criteria.append(
                _criterion(
                    f"Tier {tier}: {signal.get('label')}",
                    points,
                    rules["tier_points"][str(tier)],
                    "STALE" if signal.get("stale") else "MATCH",
                    [{"label": signal.get("quote"), "url": signal.get("source_url")}],
                )
            )
        if not criteria:
            gaps.append("No buying signal found on the company's website yet (refresh signals).")
        return {
            "part": "Buying signals",
            "points": min(sum(c["points"] for c in criteria), rules["max"]),
            "max": rules["max"],
            "criteria": criteria,
        }

    def _stakeholders(self, playbook, rel, product, gaps) -> dict[str, Any]:
        rules = playbook.scoring["stakeholders"]
        roles: dict[str, list[dict]] = {}
        sendable = []
        people = []
        for contact in self.contacts(rel, product):
            title = translate_arabic_title(contact.job_title or "")
            role = playbook.committee_role(title) or playbook.committee_role(contact.job_title)
            entry = {
                "label": f"{contact.full_name or ''} — {contact.job_title or ''}".strip(" —"),
                "url": contact.linkedin_url,
            }
            if role:
                roles.setdefault(role, []).append(entry)
            can_email = False
            for channel in contact.channels:
                if is_sendable(
                    channel.verification_status, channel.verification_score, channel.origin
                ):
                    sendable.append({"label": f"{contact.full_name}: {channel.email}", "url": None})
                    can_email = True
                    break
            people.append(
                {
                    "id": contact.id,
                    "name": contact.full_name,
                    "title": contact.job_title,
                    "committee_role": role,
                    "sendable_email": can_email,
                    "linkedin_url": contact.linkedin_url,
                }
            )
        criteria = []
        buyer = roles.get("economic_buyer", [])
        criteria.append(
            _criterion(
                "Economic buyer identified",
                rules["economic_buyer"] if buyer else 0,
                rules["economic_buyer"],
                "MATCH" if buyer else "UNKNOWN",
                buyer[:2],
            )
        )
        helpers = roles.get("champion", []) + roles.get("evaluator", [])
        criteria.append(
            _criterion(
                "Champion or evaluator identified",
                rules["champion_or_evaluator"] if helpers else 0,
                rules["champion_or_evaluator"],
                "MATCH" if helpers else "UNKNOWN",
                helpers[:3],
            )
        )
        criteria.append(
            _criterion(
                "Sendable email for a stakeholder",
                rules["sendable_email"] if sendable else 0,
                rules["sendable_email"],
                "MATCH" if sendable else "UNKNOWN",
                sendable[:2],
            )
        )
        if not buyer:
            gaps.append("No economic buyer found yet (run decision-maker discovery).")
        if not helpers:
            gaps.append("Single-threaded: no champion or evaluator found for this account.")
        return {
            "part": "Stakeholders",
            "points": min(sum(c["points"] for c in criteria), rules["max"]),
            "max": rules["max"],
            "criteria": criteria,
            "committee": roles,
            "people": people,
        }

    def _engagement(self, playbook, rel, product) -> dict[str, Any]:
        rules = playbook.scoring["engagement"]
        events = set(
            self.session.scalars(
                select(OutreachEngagementEvent.event_type).where(
                    OutreachEngagementEvent.organization_id == self.tenant.organization_id,
                    OutreachEngagementEvent.organization_company_id == rel.id,
                )
            )
        )
        meeting = self.session.scalar(
            select(SalesOpportunity.id).where(
                SalesOpportunity.organization_id == self.tenant.organization_id,
                SalesOpportunity.organization_company_id == rel.id,
                SalesOpportunity.product_id == product.id,
                SalesOpportunity.stage.in_(MEETING_STAGES),
            )
        )
        if meeting:
            name, points = "Meeting booked", rules["meeting"]
        elif EngagementEventType.POSITIVE_REPLY in events:
            name, points = "Positive reply", rules["positive_reply"]
        elif EngagementEventType.REPLIED in events:
            name, points = "Replied", rules["replied"]
        else:
            name, points = "No engagement yet", 0
        return {
            "part": "Engagement",
            "points": min(points, rules["max"]),
            "max": rules["max"],
            "criteria": [_criterion(name, points, rules["max"], "MATCH" if points else "NONE")],
        }

    # ------------------------------------------------------------------ data helpers
    def scope(self, relationship_id: str, product_id: str):
        rel = self.session.scalar(
            select(OrganizationCompany).where(
                OrganizationCompany.id == relationship_id,
                OrganizationCompany.organization_id == self.tenant.organization_id,
            )
        )
        product = self.session.scalar(
            select(Product).where(
                Product.id == product_id, Product.organization_id == self.tenant.organization_id
            )
        )
        if rel is None or product is None:
            raise NotFoundError("Company or product not found")
        playbook = playbook_for_product(product.name, product.slug)
        if playbook is None:
            raise ConflictError("PLAYBOOK_NOT_FOUND")
        return rel, self.session.get(Company, rel.company_id), product, playbook

    def contacts(self, rel, product) -> list[ContactCandidate]:
        return list(
            self.session.scalars(
                select(ContactCandidate)
                .join(LeadQualification, LeadQualification.id == ContactCandidate.qualification_id)
                .where(
                    ContactCandidate.organization_id == self.tenant.organization_id,
                    ContactCandidate.organization_company_id == rel.id,
                    LeadQualification.product_id == product.id,
                    or_(
                        ContactCandidate.review_status.is_(None),
                        ContactCandidate.review_status != "EXCLUDED",
                    ),
                )
            )
        )

    def _facts(self, company_id: str) -> dict[str, list[dict[str, Any]]]:
        rows = self.session.scalars(
            select(CompanyFact)
            .where(
                CompanyFact.company_id == company_id,
                or_(
                    CompanyFact.organization_id.is_(None),
                    CompanyFact.organization_id == self.tenant.organization_id,
                ),
                or_(CompanyFact.valid_until.is_(None), CompanyFact.valid_until > self.now),
            )
            .order_by(CompanyFact.observed_at.desc())
        )
        facts: dict[str, list[dict[str, Any]]] = {}
        for fact in rows:
            evidence = fact.evidences[0] if fact.evidences else None
            provided = fact.classification == DataClassification.CUSTOMER_PROVIDED
            facts.setdefault(fact.fact_key, []).append(
                {
                    "value": fact.value,
                    "url": evidence.reference_url if evidence else None,
                    "label": "Entered by your team" if provided else "Research",
                }
            )
        return facts

    def company_country(self, company, facts=None) -> tuple[str | None, list[dict]]:
        if company.country_code:
            return company.country_code.upper(), [{"label": "Company record", "url": None}]
        facts = facts if facts is not None else self._facts(company.id)
        for key in ("country", "country_code"):
            for fact in facts.get(key, []):
                value = _text(fact["value"])
                if value and len(value) == 2:
                    return value.upper(), [
                        {"label": f"{fact['label']}: {value}", "url": fact["url"]}
                    ]
        domain = company_domain(self.session, company.id) or ""
        tld = domain.rsplit(".", 1)[-1] if "." in domain else ""
        if len(tld) == 2:
            return tld.upper(), [{"label": f"Website domain .{tld}", "url": f"https://{domain}/"}]
        return None, []

    def _size(self, company, facts) -> tuple[int | None, int | None, list[dict]]:
        if company.employee_min or company.employee_max:
            return (
                company.employee_min,
                company.employee_max,
                [{"label": "Company record", "url": None}],
            )
        for key in SIZE_FACTS:
            for fact in facts.get(key, []):
                low, high = _range(fact["value"])
                if low is not None or high is not None:
                    return (
                        low,
                        high,
                        [{"label": f"{fact['label']}: {fact['value']}", "url": fact["url"]}],
                    )
        return None, None, []


def _ids(playbook: Playbook) -> set[str]:
    return {item["id"] for item in playbook.data["signals"]}


def _text(value) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if v) or None
    if isinstance(value, dict):
        return ", ".join(str(v) for v in value.values() if v) or None
    return None


def _range(value) -> tuple[int | None, int | None]:
    if isinstance(value, int | float):
        return int(value), int(value)
    if isinstance(value, dict):
        low, high = value.get("min"), value.get("max")
        return (int(low) if low else None), (int(high) if high else None)
    if isinstance(value, str):
        import re

        numbers = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", value)]
        if len(numbers) >= 2:
            return numbers[0], numbers[1]
        if numbers:
            return numbers[0], None if "+" in value else numbers[0]
    return None, None
