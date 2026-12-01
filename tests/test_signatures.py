"""Saved signatures: cleaning, ownership, use when sending, and the sender introduction."""

import pytest
from test_campaigns import seed_campaign, service_for
from test_outbound import FakeSender, approved_draft, outbound_service

from marketingiq.application.errors import ConflictError
from marketingiq.application.signatures import SignatureService, clean_signature
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import MembershipRole
from marketingiq.infrastructure.outbound import html_email


def tenant(seeded):
    return TenantContext(
        seeded["organization"].id, seeded["user"].id, MembershipRole.MARKETING_USER
    )


def test_pasted_html_is_cleaned():
    safe, text = clean_signature(
        '<table onclick="x()"><tr><td style="color:#123;background:url(evil);font-size:12px">'
        '<b>Sara Ali</b> | Partnerships<br><a href="javascript:alert(1)">bad</a> '
        '<a href="https://barmageyat.net" onmouseover="y">site</a><script>alert(1)</script>'
        '<img src="https://cdn.example.com/logo.png" alt="Logo" onerror="z">'
        '<img src="data:image/png;base64,AAAA"><iframe src="https://x"></iframe></td></tr></table>'
    )
    assert "script" not in safe and "alert" not in safe and "onclick" not in safe
    assert "javascript:" not in safe and "url(" not in safe and "iframe" not in safe
    assert "data:image" not in safe
    assert 'style="color: #123; font-size: 12px"' in safe
    assert 'href="https://barmageyat.net"' in safe and 'rel="noopener noreferrer"' in safe
    assert 'src="https://cdn.example.com/logo.png"' in safe
    assert "Sara Ali | Partnerships" in text and "(https://barmageyat.net)" in text


def test_plain_text_signature_keeps_lines():
    safe, text = clean_signature("Sara Ali\nPartnerships Lead\n+971 50 000 0000")
    assert safe.count("<br>") == 2 and text.splitlines()[1] == "Partnerships Lead"
    with pytest.raises(ConflictError, match="SIGNATURE_EMPTY"):
        clean_signature("<script>alert(1)</script>")


def test_first_signature_is_default_and_default_moves_on_delete(session):
    seeded = seed_campaign(session)
    svc = SignatureService(session, tenant(seeded))
    first = svc.save(
        label="Work",
        sender_name="Sara Ali",
        sender_title="Partnerships Lead",
        sender_company=None,
        signature="Sara Ali",
    )
    second = svc.save(
        label="Short", sender_name="Sara", sender_title=None, sender_company=None, signature="S."
    )
    assert first.is_default and not second.is_default
    svc.make_default(second.id)
    assert second.is_default and not first.is_default
    svc.delete(second.id)
    assert svc.list()[0].id == first.id and first.is_default


def test_sent_email_carries_the_default_signature_or_none(session):
    seeded = seed_campaign(session)
    SignatureService(session, tenant(seeded)).save(
        label="Work",
        sender_name="Sara Ali",
        sender_title="Partnerships Lead",
        sender_company="Barmageyat",
        signature='<p><b>Sara Ali</b><br><a href="https://barmageyat.net">barmageyat.net</a></p>',
    )
    sender = FakeSender()
    draft, _ = approved_draft(session, seeded)
    outbound_service(session, seeded, sender).send(
        seeded["relationship"].id, draft.id, provider_key="SMTP", idempotency_key="sig-key-001"
    )
    message = sender.calls[0]
    assert "<b>Sara Ali</b>" in message.signature_html
    assert message.signature_text.startswith("Sara Ali")


def test_no_signature_option(session):
    seeded = seed_campaign(session)
    SignatureService(session, tenant(seeded)).save(
        label="Work", sender_name="Sara", sender_title=None, sender_company=None, signature="Sara"
    )
    sender = FakeSender()
    draft, _ = approved_draft(session, seeded)
    outbound_service(session, seeded, sender).send(
        seeded["relationship"].id,
        draft.id,
        provider_key="SMTP",
        idempotency_key="sig-key-002",
        signature_id="NONE",
    )
    assert sender.calls[0].signature_html is None


def test_html_part_escapes_the_body_and_adds_footer():
    page = html_email(
        "Hi <Ava>,\n\nLine one\nLine two", "<b>Sara</b>", "https://x.test/u?t=1", "en"
    )
    assert "Hi &lt;Ava&gt;," in page and "Line one<br>Line two" in page
    assert "<b>Sara</b>" in page and 'href="https://x.test/u?t=1"' in page
    assert 'dir="rtl"' in html_email("مرحبا", "<b>س</b>", None, "ar")


def test_template_introduces_the_sender_and_lists_capabilities(session):
    seeded = seed_campaign(session)
    seeded["product"].knowledge_base = (
        "Overview text.\n"
        "- Verify employee identity on every call and message\n"
        "- Freeze an identity instantly when someone leaves\n"
        "* Public verification page for customers\n"
        "1. Audit trail of every verification\n"
        "- x\n"
    )
    SignatureService(session, tenant(seeded)).save(
        label="Work",
        sender_name="Sara Ali",
        sender_title="Partnerships Lead",
        sender_company="Barmageyat",
        signature="Sara Ali",
    )
    session.flush()
    draft = service_for(session, seeded).generate(
        seeded["relationship"].id, seeded["qualification"].id, seeded["contact"].id
    )
    body = draft.body
    assert body.startswith("Hi Ava,")
    assert "My name is Sara Ali, Partnerships Lead at Barmageyat." in body
    assert "• Verify employee identity on every call and message" in body
    assert "• Audit trail of every verification" in body and "• x" not in body
    assert body.index("My name is") < body.index("•") < body.index("Best regards,")


def test_template_without_signature_uses_the_organization(session):
    seeded = seed_campaign(session)
    draft = service_for(session, seeded).generate(
        seeded["relationship"].id, seeded["qualification"].id, seeded["contact"].id
    )
    assert "I'm reaching out from Campaign Tenant." in draft.body
