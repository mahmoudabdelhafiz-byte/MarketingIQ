"""Marketing employee: a daily shift on top of the campaign agent, a report, lessons from the
person's reviews, chat grounded in real data, and a status Unifyri Office can show."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from test_ai_campaigns import FakeAIProvider
from test_campaign_agent import seed
from test_discovery import FakeDiscovery
from test_outbound import FakeSender

from marketingiq.api.app import create_app
from marketingiq.application.ai_campaigns import GroundedAICampaignService
from marketingiq.application.campaign_agent import AgentDependencies
from marketingiq.application.errors import AuthorizationError, ConflictError
from marketingiq.application.marketing_employee import (
    MarketingEmployeeService,
    employee_for_office_key,
    shift_due,
)
from marketingiq.application.outbound import OutboundSenderRegistry
from marketingiq.application.research import ProviderRegistry
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.agent import AgentItemStatus, AgentRun, AgentRunStatus
from marketingiq.domain.employee import EmployeeReport
from marketingiq.domain.follow_ups import FollowUpStatus, OutboundFollowUp
from marketingiq.domain.models import Base, MembershipRole
from marketingiq.domain.replies import InboundReply, ReplyStatus

# Sunday 20 Dec 2026, 09:00 in Riyadh (a working day there)
SUNDAY_9 = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)


def deps():
    return AgentDependencies(
        provider_registry=ProviderRegistry([]),
        discovery_provider=FakeDiscovery([]),
        extra_discovery_providers={},
        campaign_ai_provider_factory=FakeAIProvider,
        sender_registry=OutboundSenderRegistry([FakeSender()]),
    )


def tenant(seeded, role=MembershipRole.ORGANIZATION_ADMIN):
    return TenantContext(seeded["organization"].id, seeded["user"].id, role)


def service(session, seeded, *, now=SUNDAY_9, ai=None, role=MembershipRole.ORGANIZATION_ADMIN):
    return MarketingEmployeeService(session, tenant(seeded, role), deps(), now=now, ai=ai)


def hire(session, seeded, **fields):
    defaults = {"name": "Nadia", "product_ids": [seeded["product"].id], "daily_target": 3}
    return service(session, seeded).setup(**{**defaults, **fields})


class FakeLLM:
    """Stands in for the cheapest configured model; records what it was given."""

    provider = "OPENAI"
    model = "fake-mini"

    def __init__(self, text="Here is where things stand."):
        self.text = text
        self.calls = []

    def complete(self, prompt, *, max_output_tokens, system=None, json_schema=None):
        from marketingiq.infrastructure.llm_clients import LLMResponse

        self.calls.append({"prompt": prompt, "system": system})
        return LLMResponse(self.text, 10, 10)


# ---------------------------------------------------------------------------------- setup
def test_hiring_sets_sensible_defaults_and_needs_an_admin(session):
    seeded = seed(session)
    employee = hire(session, seeded)
    assert employee.name == "Nadia" and employee.title == "Marketing employee"
    assert employee.enabled is True
    assert employee.timezone == "Asia/Riyadh" and employee.shift_hour == 8
    assert employee.work_days == [7, 1, 2, 3, 4]  # Sunday to Thursday
    assert employee.acting_user_id == seeded["user"].id
    with pytest.raises(AuthorizationError):
        service(session, seeded, role=MembershipRole.MARKETING_USER).setup(name="Other")


def test_settings_are_checked(session):
    seeded = seed(session)
    with pytest.raises(ConflictError):
        hire(session, seeded, daily_target=0)
    with pytest.raises(ConflictError):
        hire(session, seeded, timezone="Mars/Olympus")
    with pytest.raises(ConflictError):
        hire(session, seeded, product_ids=["not-a-product"])


# ---------------------------------------------------------------------------------- the shift
def test_shift_only_runs_on_working_days_after_the_shift_hour_once_a_day(session):
    seeded = seed(session)
    employee = hire(session, seeded)
    assert shift_due(employee, SUNDAY_9) == (True, None)
    assert shift_due(employee, SUNDAY_9.replace(hour=4)) == (False, "BEFORE_SHIFT_HOUR")  # 07:00
    friday = SUNDAY_9 - timedelta(days=2)
    assert shift_due(employee, friday) == (False, "NOT_A_WORKING_DAY")
    employee.enabled = False
    assert shift_due(employee, SUNDAY_9) == (False, "OFF")
    employee.enabled = True
    employee.last_shift_date = "2026-12-20"
    assert shift_due(employee, SUNDAY_9) == (False, "ALREADY_DONE_TODAY")


def test_a_shift_starts_todays_campaign_run_and_writes_a_report(session):
    seeded = seed(session)
    hire(session, seeded, daily_credit_budget=10, countries=["ae"])
    result = service(session, seeded).run_shift()
    assert result["status"] == "started"

    run = session.get(AgentRun, result["run_id"])
    assert run.product_id == seeded["product"].id
    assert run.target_count == 3 and run.credit_budget == 10 and run.countries == ["AE"]
    assert run.status == AgentRunStatus.RUNNING
    assert "Daily shift" in run.instruction

    report = session.get(EmployeeReport, result["report_id"])
    assert report.date == "2026-12-20" and report.agent_run_id == run.id
    assert any("3 companies for CardIQ" in line for line in report.plan)
    # A second call the same day does nothing
    assert service(session, seeded).run_shift() == {
        "status": "skipped",
        "reason": "ALREADY_DONE_TODAY",
    }


def test_products_take_turns_day_by_day(session):
    seeded = seed(session)
    second = seeded["product"].__class__(
        organization_id=seeded["organization"].id,
        name="Unifyri",
        slug="unifyri-test",
        status=seeded["product"].status,
        value_proposition="Projects, tasks and meetings in one place.",
    )
    session.add(second)
    session.flush()
    hire(session, seeded, product_ids=[seeded["product"].id, second.id])
    first = service(session, seeded).run_shift()
    monday = SUNDAY_9 + timedelta(days=1)
    nxt = service(session, seeded, now=monday).run_shift()
    assert session.get(AgentRun, first["run_id"]).product_id == seeded["product"].id
    assert session.get(AgentRun, nxt["run_id"]).product_id == second.id


def test_report_says_what_waits_for_the_person(session):
    seeded = seed(session)
    hire(session, seeded)
    org = seeded["organization"].id
    waiting = AgentRun(
        organization_id=org,
        created_by_user_id=seeded["user"].id,
        product_id=seeded["product"].id,
        instruction="x",
        target_count=2,
        status=AgentRunStatus.WAITING_APPROVAL,
        items=[
            {"relationship_id": "r1", "company": "A", "status": AgentItemStatus.DRAFT_READY},
            {"relationship_id": "r2", "company": "B", "status": AgentItemStatus.DRAFT_READY},
        ],
        events=[],
    )
    session.add(waiting)
    session.add(_reply(seeded))
    session.add(_follow_up(seeded))
    session.flush()
    result = service(session, seeded).run_shift()
    report = session.get(EmployeeReport, result["report_id"])
    assert report.needs_you == {"drafts": 2, "replies": 1, "follow_ups": 1}
    assert any("2 drafts" in line for line in report.summary_lines)


def test_shift_with_no_product_says_so_instead_of_guessing(session):
    seeded = seed(session)
    hire(session, seeded, product_ids=[])
    result = service(session, seeded).run_shift()
    assert result == {"status": "skipped", "reason": "NO_PRODUCTS"}


# ---------------------------------------------------------------------------------- lessons
def test_rejection_notes_become_lessons_and_default_notes_do_not(session):
    seeded = seed(session)
    hire(session, seeded)
    run = AgentRun(
        organization_id=seeded["organization"].id,
        created_by_user_id=seeded["user"].id,
        product_id=seeded["product"].id,
        instruction="x",
        target_count=3,
        status=AgentRunStatus.COMPLETED,
        events=[],
        items=[
            {
                "relationship_id": "1",
                "company": "A",
                "status": "REJECTED",
                "note": "Too long, keep it under 120 words",
            },
            {
                "relationship_id": "2",
                "company": "B",
                "status": "REJECTED",
                "note": "Rejected in the campaign agent",
            },
            {
                "relationship_id": "3",
                "company": "C",
                "status": "REJECTED",
                "note": "too long, keep it under 120 words",
            },
        ],
    )
    session.add(run)
    session.flush()
    learned = service(session, seeded).learn_from_reviews()
    assert learned == ["Too long, keep it under 120 words"]
    assert service(session, seeded).learn_from_reviews() == []  # not learned twice


def test_lessons_can_be_added_and_removed_and_are_capped(session):
    seeded = seed(session)
    hire(session, seeded)
    svc = service(session, seeded)
    for i in range(15):
        svc.add_lesson(f"Rule {i}")
    employee = svc.get()
    assert len(employee.lessons) == 12 and employee.lessons[-1]["text"] == "Rule 14"
    svc.remove_lesson(0)
    assert svc.get().lessons[0]["text"] == "Rule 4"
    with pytest.raises(ConflictError):
        svc.add_lesson("   ")


def test_new_drafts_follow_the_lessons(session):
    seeded = seed(session)
    hire(session, seeded)
    service(session, seeded).add_lesson("Never mention pricing")
    provider = FakeAIProvider()
    GroundedAICampaignService(session, tenant(seeded), provider, now=SUNDAY_9).generate(
        seeded["relationship"].id, seeded["qualification"].id, seeded["contact"].id
    )
    assert provider.requests[-1].reviewer_rules == ("Never mention pricing",)


# ---------------------------------------------------------------------------------- status
def test_status_follows_the_working_day_and_the_work(session):
    seeded = seed(session)
    hire(session, seeded)
    assert service(session, seeded, now=SUNDAY_9 - timedelta(days=2)).status()["state"] == "off"
    assert service(session, seeded).status()["state"] == "idle"

    started = service(session, seeded).run_shift()
    status = service(session, seeded).status()
    assert status["state"] == "working"
    assert "CardIQ" in status["activity"]

    run = session.get(AgentRun, started["run_id"])
    run.status = AgentRunStatus.WAITING_APPROVAL
    run.items = [{"relationship_id": "r", "company": "A", "status": AgentItemStatus.DRAFT_READY}]
    session.flush()
    status = service(session, seeded).status()
    assert status["state"] == "waiting_for_you"
    assert status["needs_you"]["drafts"] == 1
    assert "1 draft" in status["activity"]


# ---------------------------------------------------------------------------------- chat
def test_chat_without_ai_answers_from_real_data(session):
    seeded = seed(session)
    hire(session, seeded)
    session.add(_reply(seeded))
    session.flush()
    answer = service(session, seeded).chat("How are things today?")
    assert "1 reply" in answer["reply"]
    assert answer["actions"] == []


def test_chat_can_start_a_campaign_run_but_never_sends(session):
    seeded = seed(session)
    hire(session, seeded)
    answer = service(session, seeded).chat("Contact 2 companies for CardIQ in the UAE")
    assert answer["actions"][0]["type"] == "campaign_started"
    run = session.get(AgentRun, answer["actions"][0]["run_id"])
    assert run.target_count == 2 and run.countries == ["AE"]
    assert "approval" in answer["reply"].lower()
    assert "sent" not in answer["reply"].lower().replace("nothing is sent", "")


def test_chat_learns_a_rule_when_told_to_remember(session):
    seeded = seed(session)
    hire(session, seeded)
    answer = service(session, seeded).chat("Remember: always write in a warm, short tone")
    assert answer["actions"] == [
        {"type": "lesson_added", "text": "always write in a warm, short tone"}
    ]
    assert (
        service(session, seeded).get().lessons[-1]["text"] == "always write in a warm, short tone"
    )


def test_chat_with_ai_gets_only_facts_from_the_data_and_keeps_history(session):
    seeded = seed(session)
    hire(session, seeded)
    llm = FakeLLM("Two drafts are waiting for you.")
    answer = service(session, seeded, ai=llm).chat("anything for me?", asker="Omar")
    assert answer["reply"] == "Two drafts are waiting for you."
    sent = llm.calls[0]["prompt"]
    assert '"needs_you"' in sent and '"lessons"' in sent and "anything for me?" in sent
    assert "Omar" in sent
    history = service(session, seeded).messages()
    assert [m["role"] for m in history] == ["user", "employee"]


def test_chat_falls_back_when_the_ai_fails(session):
    seeded = seed(session)
    hire(session, seeded)

    class Broken(FakeLLM):
        def complete(self, *a, **k):
            from marketingiq.infrastructure.llm_clients import LLMError

            raise LLMError("TIMEOUT")

    answer = service(session, seeded, ai=Broken()).chat("status?")
    assert answer["reply"] and "waiting" in answer["reply"].lower()


# ---------------------------------------------------------------------------------- office link
def test_office_key_is_shown_once_and_identifies_the_employee(session):
    seeded = seed(session)
    hire(session, seeded)
    key = service(session, seeded).issue_office_key()
    assert key.startswith("rf_emp_") and len(key) > 30
    employee = service(session, seeded).get()
    assert key not in (employee.office_key_hash or "")
    assert employee_for_office_key(session, key).id == employee.id
    assert employee_for_office_key(session, key + "x") is None
    assert employee_for_office_key(session, "") is None
    service(session, seeded).issue_office_key()  # a new key replaces the old one
    assert employee_for_office_key(session, key) is None


def test_office_api_shows_status_and_chats_with_a_key(tmp_path):
    url = f"sqlite+pysqlite:///{tmp_path / 'office.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seeded = seed(session)
        hire(session, seeded)
        key = service(session, seeded).issue_office_key()
        session.commit()
    app = create_app(url, "a-secure-test-secret-that-is-long-enough")
    app.state.agent_dependencies = deps()
    app.state.employee_ai = None
    client = TestClient(app)

    assert client.get("/api/v1/employee/office/status").status_code == 401
    assert (
        client.get("/api/v1/employee/office/status", headers={"X-Api-Key": "wrong"}).status_code
        == 401
    )
    status = client.get("/api/v1/employee/office/status", headers={"X-Api-Key": key})
    assert status.status_code == 200
    assert status.json()["name"] == "Nadia" and status.json()["state"] in {
        "off",
        "idle",
        "working",
        "waiting_for_you",
    }

    chat = client.post(
        "/api/v1/employee/office/chat",
        headers={"X-Api-Key": key},
        json={"message": "Remember: mention our Jeddah office", "asker": "Omar Khaled"},
    )
    assert chat.status_code == 200
    assert chat.json()["actions"][0]["type"] == "lesson_added"


# ---------------------------------------------------------------------------------- helpers
def _reply(seeded):
    return InboundReply(
        organization_id=seeded["organization"].id,
        organization_company_id=seeded["relationship"].id,
        company_id=seeded["company"].id,
        initial_attempt_id="attempt-1",
        draft_id="draft-1",
        contact_id=seeded["contact"].id,
        contact_email_id=seeded["email"].id,
        message_key="m-1",
        subject="Re: idea",
        body_text="Interested",
        received_at=SUNDAY_9 - timedelta(hours=3),
        status=ReplyStatus.NEW,
    )


def _follow_up(seeded):
    return OutboundFollowUp(
        organization_id=seeded["organization"].id,
        organization_company_id=seeded["relationship"].id,
        company_id=seeded["company"].id,
        initial_attempt_id="attempt-1",
        draft_id="draft-1",
        contact_id=seeded["contact"].id,
        contact_email_id=seeded["email"].id,
        created_by_user_id=seeded["user"].id,
        step=1,
        subject="Following up",
        body="Hi again",
        due_at=SUNDAY_9 - timedelta(hours=1),
        status=FollowUpStatus.AWAITING_APPROVAL,
    )
