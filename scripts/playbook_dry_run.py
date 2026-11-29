"""Dry run of the playbook steps on real public websites, in a throwaway in-memory database.

    python scripts/playbook_dry_run.py report.md domain=product [domain=product ...]

For each company it reads the public website (homepage and same-site about/news/careers
pages), stores what it found with the page URLs, detects buying signals, scores the lead for
the product, plans the outreach sequence and builds a discovery-call brief. No AI key, no paid
provider, no email or message is sent, and nothing is written to a real database.

People are not looked up here (that needs paid providers). To show the sequence and its
consent gates, a role-only placeholder ("not a real person") is added AFTER scoring, so it
never adds points.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import marketingiq.domain  # noqa: F401  (registers every table)
from marketingiq.application.buying_signals import BuyingSignalService
from marketingiq.application.lead_scoring import LeadScoringService
from marketingiq.application.playbooks import playbook_for_product
from marketingiq.application.sales_assist import SalesAssistService
from marketingiq.application.sequences import SequenceService
from marketingiq.application.tenant import TenantContext
from marketingiq.domain import (  # noqa: F401  (every table, for create_all)
    automation,
    campaigns,
    contact_imports,
    costs,
    decision_makers,
    discovery,
    engagement,
    follow_ups,
    outbound,
    pipeline,
    replies,
)
from marketingiq.domain.models import (
    ICP,
    Base,
    BuyerRoleMatch,
    Company,
    CompanyFact,
    CompanyIdentifier,
    ContactCandidate,
    DataClassification,
    DataSource,
    Evidence,
    FitGrade,
    FitStatus,
    LeadQualification,
    MembershipRole,
    Organization,
    OrganizationCompany,
    Product,
    ProductFitAssessment,
    ProductStatus,
    QualificationGrade,
    QualificationStatus,
    RedistributionStatus,
    User,
)
from marketingiq.domain.providers import ProviderError
from marketingiq.infrastructure.providers import PublicWebProvider
from marketingiq.prompts import available, load_prompt

NOW = datetime.now(UTC)


def setup(session: Session):
    org = Organization(name="Barmageyat (dry run)", slug="dry-run-" + uuid4().hex[:6])
    user = User(email="dry-run@example.test", password_hash="x")
    session.add_all([org, user])
    session.flush()
    return org, user, TenantContext(org.id, user.id, MembershipRole.MARKETING_USER)


def product_for(session, org, key):
    playbook = playbook_for_product(key)
    name = playbook.data["product_names"][0]
    product = Product(
        organization=org,
        name=name,
        slug=f"{playbook.key}-{uuid4().hex[:6]}",
        value_proposition=playbook.data["summary"],  # the playbook's own product summary
        primary_buyer_roles=[],
        secondary_buyer_roles=[],
        status=ProductStatus.ACTIVE,
    )
    session.add(product)
    session.flush()
    return product, playbook


def research(session, public, domain, company) -> tuple[list[str], list[str]]:
    """Store the homepage title/description (and about page) with their source URLs."""
    try:
        result = public.enrich_company(domain)
    except ProviderError as error:
        return [], [f"https://{domain}/: {error}"]
    source = DataSource(provider_key="PUBLIC_WEB_DRY_RUN", display_name="Public website")
    session.add(source)
    session.flush()
    lines = []
    for fact in result.facts:
        if fact.key not in {"company_description", "website_title"}:
            continue
        row = CompanyFact(
            company_id=company.id,
            fact_key=fact.key,
            value=fact.value,
            classification=DataClassification.PUBLIC_EVIDENCE,
            redistribution_status=RedistributionStatus.INTERNAL_ONLY,
            confidence=fact.confidence,
            observed_at=fact.retrieved_at,
        )
        row.evidences.append(
            Evidence(
                data_source_id=source.id,
                reference_url=fact.source_url,
                retrieved_at=fact.retrieved_at,
            )
        )
        session.add(row)
        lines.append(f"{fact.key}: {str(fact.value)[:200]} — {fact.source_url}")
    session.flush()
    return lines, []


def placeholder_contact(session, org, user, rel, company, product, playbook):
    """A role-only stand-in so the sequence and its gates can be shown. Not a real person."""
    assessment = ProductFitAssessment(
        organization_id=org.id,
        company_id=company.id,
        organization_company_id=rel.id,
        product_id=product.id,
        icp_id=_icp(session, org, product).id,
        icp_version=1,
        score=0,
        evidence_coverage=0,
        confidence="LOW",
        grade=FitGrade.D,
        status=FitStatus.COMPLETE,
        evaluated_at=NOW,
        workflow_version="dry-run",
        evidence_snapshot=[],
        explanation={},
        classification=DataClassification.MARKETINGIQ_DERIVED,
        created_by_user_id=user.id,
    )
    session.add(assessment)
    session.flush()
    title = next(g for g in playbook.icp["committee"] if g["role"] == "economic_buyer")["titles"][0]
    qualification = LeadQualification(
        organization_id=org.id,
        organization_company_id=rel.id,
        company_id=company.id,
        product_id=product.id,
        fit_assessment_id=assessment.id,
        qualification_score=0,
        qualification_grade=QualificationGrade.D,
        status=QualificationStatus.NURTURE,
        confidence="LOW",
        recommended_buyer_role=title,
        buyer_role_confidence="LOW",
        alternative_buyer_roles=[],
        reasons={},
        research_gaps=[],
        component_scores={},
        workflow_version="dry-run",
        qualified_at=NOW,
        created_by_user_id=user.id,
        classification=DataClassification.MARKETINGIQ_DERIVED,
    )
    session.add(qualification)
    session.flush()
    contact = ContactCandidate(
        organization_id=org.id,
        organization_company_id=rel.id,
        company_id=company.id,
        qualification_id=qualification.id,
        provider_key="DRY_RUN_PLACEHOLDER",
        full_name="(placeholder, not a real person)",
        job_title=title,
        normalized_buyer_role=title.lower(),
        buyer_role_match=BuyerRoleMatch.UNKNOWN,
        buyer_role_match_reason="Dry-run placeholder",
        confidence=0,
        discovered_at=NOW,
        classification=DataClassification.MARKETINGIQ_DERIVED,
        redistribution_status=RedistributionStatus.INTERNAL_ONLY,
    )
    session.add(contact)
    session.flush()
    return contact


_ICPS: dict[str, ICP] = {}


def _icp(session, org, product) -> ICP:
    if product.id not in _ICPS:
        icp = ICP(
            organization_id=org.id, product=product, name="Dry run", version=1, is_active=True
        )
        session.add(icp)
        session.flush()
        icp.logical_id = icp.id
        _ICPS[product.id] = icp
    return _ICPS[product.id]


def run_one(session, public, org, user, tenant, domain, product_key) -> list[str]:
    product, playbook = product_for(session, org, product_key)
    company = Company(canonical_name=domain, website_url=f"https://{domain}/")
    session.add(company)
    session.flush()
    session.add(
        CompanyIdentifier(
            company_id=company.id,
            kind="DOMAIN",
            value=domain,
            normalized_value=domain,
            is_primary=True,
        )
    )
    rel = OrganizationCompany(organization=org, company=company)
    session.add(rel)
    session.flush()

    out = [f"## {domain} → {product.name} (`{playbook.ref}`)", ""]
    facts, errors = research(session, public, domain, company)
    out += ["### 1. Website research (stored with source URL)", ""]
    out += [f"- {line}" for line in facts] or ["- Nothing usable found."]
    out += [f"- Could not read: {e}" for e in errors]

    out += ["", "### 2. Buying signals", ""]
    try:
        signals = BuyingSignalService(session, tenant, public, NOW).refresh(rel.id, product.id)
        out.append(f"Pages read: {len(signals['pages_read'])}")
        for url in signals["pages_read"]:
            out.append(f"- {url}")
        for error in signals["page_errors"]:
            out.append(f"- Could not read: {error}")
        out.append("")
        if signals["signals"]:
            out += ["| Signal | Quote | Source | Fresh |", "|---|---|---|---|"]
            for s in signals["signals"]:
                quote = s["quote"].replace("|", "\\|")
                fresh = "stale" if s["stale"] else "fresh"
                out.append(f"| {s['label']} | {quote} | {s['source_url']} | {fresh} |")
        else:
            out.append("No signal matched (none is assumed).")
    except Exception as error:  # report and continue with the next company
        out.append(f"Signal check failed: {type(error).__name__}: {error}")

    out += ["", "### 3. Lead score", ""]
    score = LeadScoringService(session, tenant, NOW).score(rel.id, product.id)
    out.append(f"**{score['score']}/100, tier {score['tier']}** — {score['action']}")
    out += ["", "| Part | Points | Criteria |", "|---|---|---|"]
    for part in score["parts"]:
        crit = "; ".join(
            f"{c['name']}: {c['result']} ({c['points']}/{c['max']})"
            + (f" [{c['note']}]" if c.get("note") else "")
            for c in part["criteria"]
        )
        out.append(f"| {part['part']} | {part['points']}/{part['max']} | {crit} |")
    out += ["", "Gaps:"] + [f"- {g}" for g in score["gaps"]]

    contact = placeholder_contact(session, org, user, rel, company, product, playbook)
    out += [
        "",
        f"### 4. Sequence plan (for a role-only placeholder: {contact.job_title})",
        "",
        f"Country used: {score['country'] or 'unknown'}.",
        "",
        "| # | Date | Channel | Status | Draft (first 160 chars) |",
        "|---|---|---|---|---|",
    ]
    steps = SequenceService(session, tenant, now=NOW).plan(rel.id, product.id, contact.id, "en")
    for step in steps:
        body = " ".join((step["body"] or "").split())[:160].replace("|", "\\|")
        status = step["status"] + (f" ({step['blocked_reason']})" if step["blocked_reason"] else "")
        out.append(
            f"| {step['step']} | {step['planned_for']} ({step['calendar_note']}) | "
            f"{step['channel']} | {status} | {body} |"
        )

    brief = SalesAssistService(session, tenant, now=NOW).discovery_brief(rel.id, product.id)
    out += ["", "### 5. Discovery-call brief (template, no AI)", ""]
    out += ["Known (with source):"] + [
        f"- {k['text']} — {k['source']}" for k in brief["researched_context"]
    ]
    out += ["", "Why-now hypotheses:"] + [
        f"- {h}" for h in brief["brief"]["why_now_hypotheses"] or ["(no fresh signal)"]
    ]
    out += ["", "First three questions:"] + [f"- {q}" for q in brief["brief"]["questions"][:3]]
    out += ["", "---", ""]
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    target, pairs = argv[0], [a.split("=", 1) for a in argv[1:]]
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    public = PublicWebProvider()
    lines = [
        "# Playbook dry run",
        "",
        f"Run at {NOW.isoformat(timespec='minutes')} on public websites only. In-memory database; "
        "no AI, no paid providers, nothing sent.",
        "",
        "Prompts: " + ", ".join(load_prompt(p).ref for p in available()),
        "",
    ]
    with Session(engine) as session:
        org, user, tenant = setup(session)
        for domain, product_key in pairs:
            try:
                lines += run_one(session, public, org, user, tenant, domain, product_key)
            except Exception as error:
                lines += [f"## {domain}", "", f"Failed: {type(error).__name__}: {error}", ""]
            session.flush()
    with open(target, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print(f"Dry run finished for {len(pairs)} companies.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
