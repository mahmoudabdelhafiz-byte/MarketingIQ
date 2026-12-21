"""Marketing employee: a named AI colleague working a daily shift on top of the campaign agent.

What it does, and nothing more:

* **Shift** (once per working day, after the shift hour in its time zone): learns from new review
  notes, starts one campaign-agent run for the next product in its rotation (research and drafts
  only; every email waits for a person's approval) and writes a short report.
* **Status**: off / working / waiting for you / idle, with a one-line activity and what waits for
  a person. Unifyri Office shows this on the employee's door.
* **Lessons**: the person's own rejection notes, chat "Remember: ..." rules and manual rules.
  New drafts follow them as style rules (``campaign-email`` v6); they never add facts.
* **Chat**: starts a run ("Contact 5 companies for CardIQ"), learns a rule ("Remember: ..."), or
  answers from the organization's data. With AI configured the answer is worded by the cheapest
  configured model from those facts only; without it, a plain summary. It never sends anything.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from marketingiq.application.authorization import Permission, require_permission
from marketingiq.application.campaign_agent import (
    AgentDependencies,
    CampaignAgentService,
    parse_instruction,
)
from marketingiq.application.employee_lessons import MAX_RULES
from marketingiq.application.errors import ConflictError, NotFoundError
from marketingiq.application.plans import AI, within_allowance
from marketingiq.application.sequences import PLAYBOOK_AI_ACTION
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.agent import AgentItemStatus, AgentRun, AgentRunStatus
from marketingiq.domain.employee import EmployeeMessage, EmployeeReport, MarketingEmployee
from marketingiq.domain.follow_ups import FollowUpStatus, OutboundFollowUp
from marketingiq.domain.models import AuditLog, Product, ProductStatus
from marketingiq.domain.replies import InboundReply, ReplyStatus

DEFAULT_WORK_DAYS = [7, 1, 2, 3, 4]  # Sunday to Thursday
WORKING_HOURS = 9  # the employee is "at work" for this many hours after the shift hour
DEFAULT_REJECT_NOTE = "Rejected in the campaign agent"
REMEMBER = re.compile(
    r"^\s*(remember|from now on|تذكر|تذكّر|من الآن)\s*[:,،-]?\s*(.+)$", re.I | re.S
)
ACTION_WORDS = re.compile(
    r"\b(contact|find|reach|email|prospect|research|target)\b|تواصل|ابحث|راسل", re.I
)
MAX_MESSAGES = 40
OFFICE_KEY_PREFIX = "rf_emp_"


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConflictError("EMPLOYEE_TIMEZONE_UNKNOWN") from None


def local_now(employee: MarketingEmployee, now: datetime) -> datetime:
    return now.astimezone(_zone(employee.timezone))


def shift_due(employee: MarketingEmployee, now: datetime) -> tuple[bool, str | None]:
    """Whether today's shift should start now, or why not."""
    if not employee.enabled:
        return False, "OFF"
    here = local_now(employee, now)
    if here.isoweekday() not in (employee.work_days or []):
        return False, "NOT_A_WORKING_DAY"
    if here.hour < employee.shift_hour:
        return False, "BEFORE_SHIFT_HOUR"
    if employee.last_shift_date == here.date().isoformat():
        return False, "ALREADY_DONE_TODAY"
    return True, None


def at_work(employee: MarketingEmployee, now: datetime) -> bool:
    if not employee.enabled:
        return False
    here = local_now(employee, now)
    return (
        here.isoweekday() in (employee.work_days or [])
        and employee.shift_hour <= here.hour < employee.shift_hour + WORKING_HOURS
    )


def employee_for_office_key(session: Session, key: str | None) -> MarketingEmployee | None:
    key = (key or "").strip()
    if not key.startswith(OFFICE_KEY_PREFIX):
        return None
    employee = session.scalar(
        select(MarketingEmployee).where(MarketingEmployee.office_key_hash == _hash(key))
    )
    if employee is None or not secrets.compare_digest(employee.office_key_hash or "", _hash(key)):
        return None
    return employee


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


class MarketingEmployeeService:
    def __init__(
        self,
        session: Session,
        tenant: TenantContext,
        deps: AgentDependencies | None,
        *,
        now: datetime | None = None,
        ai: Any = None,
    ) -> None:
        self.session = session
        self.tenant = tenant
        self.deps = deps
        self.now = now or datetime.now(UTC)
        self.ai = ai

    # ------------------------------------------------------------------ settings
    def get(self) -> MarketingEmployee | None:
        return self.session.scalar(
            select(MarketingEmployee).where(
                MarketingEmployee.organization_id == self.tenant.organization_id
            )
        )

    def _require(self) -> MarketingEmployee:
        employee = self.get()
        if employee is None:
            raise NotFoundError("No marketing employee yet")
        return employee

    def setup(self, **fields: Any) -> MarketingEmployee:
        require_permission(self.tenant, Permission.MANAGE_AUTOMATION_POLICIES)
        employee = self.get()
        if employee is None:
            employee = MarketingEmployee(
                organization_id=self.tenant.organization_id,
                acting_user_id=self.tenant.actor_user_id,
                name="Nadia",
                title="Marketing employee",
                enabled=True,
                timezone="Asia/Riyadh",
                work_days=list(DEFAULT_WORK_DAYS),
                shift_hour=8,
                daily_target=5,
                daily_credit_budget=0,
                product_ids=[],
                countries=[],
                next_product_index=0,
                lessons=[],
                learned_from=[],
            )
            self.session.add(employee)
        for key, value in fields.items():
            if value is None:
                continue
            setattr(employee, key, self._clean(key, value))
        # Whoever changes the settings becomes the person whose permissions the runs use.
        employee.acting_user_id = self.tenant.actor_user_id
        self.session.flush()
        self._audit(
            "employee.updated", employee, {k: v for k, v in fields.items() if k != "lessons"}
        )
        return employee

    def _clean(self, key: str, value: Any) -> Any:
        if key == "name":
            text = " ".join(str(value).split())[:80]
            if not text:
                raise ConflictError("EMPLOYEE_NAME_REQUIRED")
            return text
        if key == "title":
            return " ".join(str(value).split())[:120] or "Marketing employee"
        if key == "enabled":
            return bool(value)
        if key == "timezone":
            _zone(str(value))
            return str(value)
        if key == "work_days":
            days = sorted({int(d) for d in value}, key=lambda d: (d % 7))
            if not days or any(d < 1 or d > 7 for d in days):
                raise ConflictError("EMPLOYEE_WORK_DAYS_INVALID")
            return days
        if key == "shift_hour":
            if not 0 <= int(value) <= 23:
                raise ConflictError("EMPLOYEE_SHIFT_HOUR_INVALID")
            return int(value)
        if key == "daily_target":
            if not 1 <= int(value) <= 20:
                raise ConflictError("EMPLOYEE_DAILY_TARGET_OUT_OF_RANGE")
            return int(value)
        if key == "daily_credit_budget":
            if not 0 <= int(value) <= 300:
                raise ConflictError("EMPLOYEE_CREDIT_BUDGET_OUT_OF_RANGE")
            return int(value)
        if key == "countries":
            return [str(c).strip().upper()[:2] for c in value if str(c).strip()][:6]
        if key == "product_ids":
            ids = [str(p) for p in value][:10]
            known = set(
                self.session.scalars(
                    select(Product.id).where(
                        Product.organization_id == self.tenant.organization_id,
                        Product.id.in_(ids or [""]),
                    )
                )
            )
            if any(i not in known for i in ids):
                raise ConflictError("EMPLOYEE_PRODUCT_UNKNOWN")
            return ids
        raise ConflictError(f"EMPLOYEE_FIELD_UNKNOWN_{key.upper()}")

    def issue_office_key(self) -> str:
        """A new key for Unifyri Office; shown once, stored only as a hash."""
        require_permission(self.tenant, Permission.MANAGE_AUTOMATION_POLICIES)
        employee = self._require()
        key = OFFICE_KEY_PREFIX + secrets.token_urlsafe(32)
        employee.office_key_hash = _hash(key)
        self._audit("employee.office_key_issued", employee, {})
        self.session.flush()
        return key

    # ------------------------------------------------------------------ the shift
    def run_shift(self, *, force: bool = False) -> dict[str, Any]:
        employee = self._require()
        due, reason = shift_due(employee, self.now)
        if not due and not (force and reason in {"BEFORE_SHIFT_HOUR", "NOT_A_WORKING_DAY"}):
            return {"status": "skipped", "reason": reason}
        products = self._rotation(employee)
        today = local_now(employee, self.now).date().isoformat()
        if not products:
            return {"status": "skipped", "reason": "NO_PRODUCTS"}

        learned = self.learn_from_reviews()
        recap = self._since_last_shift(employee)
        product = products[employee.next_product_index % len(products)]
        run = CampaignAgentService(self.session, self.tenant, self._deps(), now=self.now).start(
            f"Daily shift: contact {employee.daily_target} companies for {product.name}",
            product_id=product.id,
            count=employee.daily_target,
            countries=employee.countries or None,
            credit_budget=employee.daily_credit_budget,
        )
        employee.next_product_index = (employee.next_product_index + 1) % len(products)
        employee.last_shift_date = today
        employee.current_run_id = run.id

        needs = self.needs_you()
        summary = [*recap]
        waiting = self._needs_text(needs)
        if waiting:
            summary.append(f"Waiting for you: {waiting}.")
        if learned:
            summary.append(f"Learned {_plural(len(learned), 'new rule')} from your review notes.")
        if not summary:
            summary.append("No new outcomes since the last shift.")
        where = ", ".join(employee.countries) if employee.countries else "the playbook's countries"
        plan = [
            f"Research {employee.daily_target} companies for {product.name} in {where} "
            "and draft one email each for your approval.",
            "Nothing is sent until you approve it.",
        ]
        report = EmployeeReport(
            organization_id=employee.organization_id,
            employee_id=employee.id,
            date=today,
            summary_lines=summary,
            plan=plan,
            needs_you=needs,
            agent_run_id=run.id,
        )
        self.session.add(report)
        self.session.flush()
        self._audit("employee.shift.started", employee, {"run_id": run.id, "report_id": report.id})
        return {"status": "started", "run_id": run.id, "report_id": report.id}

    def _deps(self) -> AgentDependencies:
        if self.deps is None:
            raise ConflictError("EMPLOYEE_AGENT_UNAVAILABLE")
        return self.deps

    def _rotation(self, employee: MarketingEmployee) -> list[Product]:
        if not employee.product_ids:
            return []
        found = {
            p.id: p
            for p in self.session.scalars(
                select(Product).where(
                    Product.organization_id == employee.organization_id,
                    Product.id.in_(employee.product_ids),
                    Product.status == ProductStatus.ACTIVE,
                )
            )
        }
        return [found[i] for i in employee.product_ids if i in found]

    def _since_last_shift(self, employee: MarketingEmployee) -> list[str]:
        """What happened to the drafts of earlier shifts, from the agent runs themselves."""
        previous = self.session.scalar(
            select(EmployeeReport)
            .where(EmployeeReport.employee_id == employee.id)
            .order_by(EmployeeReport.created_at.desc())
            .limit(1)
        )
        if previous is None or not previous.agent_run_id:
            return []
        run = self.session.get(AgentRun, previous.agent_run_id)
        if run is None:
            return []
        counts: dict[str, int] = {}
        for item in run.items or []:
            counts[str(item.get("status"))] = counts.get(str(item.get("status")), 0) + 1
        drafted = sum(
            counts.get(s, 0)
            for s in (AgentItemStatus.DRAFT_READY, AgentItemStatus.APPROVED, AgentItemStatus.SENT,
                      AgentItemStatus.REJECTED)
        )  # fmt: skip
        parts = [f"{_plural(drafted, 'draft')} written"]
        for status, word in (
            (AgentItemStatus.APPROVED, "approved"),
            (AgentItemStatus.SENT, "sent after your approval"),
            (AgentItemStatus.REJECTED, "rejected"),
            (AgentItemStatus.SKIPPED, "companies skipped"),
        ):
            if counts.get(status):
                parts.append(f"{counts[status]} {word}")
        return [f"Last shift ({previous.date}): " + ", ".join(parts) + "."]

    # ------------------------------------------------------------------ what waits for a person
    def needs_you(self) -> dict[str, int]:
        org = self.tenant.organization_id
        drafts = 0
        for items in self.session.scalars(
            select(AgentRun.items).where(
                AgentRun.organization_id == org,
                AgentRun.status.in_([AgentRunStatus.RUNNING, AgentRunStatus.WAITING_APPROVAL]),
            )
        ):
            drafts += sum(1 for i in items or [] if i.get("status") == AgentItemStatus.DRAFT_READY)
        replies = self.session.scalar(
            select(func.count(InboundReply.id)).where(
                InboundReply.organization_id == org, InboundReply.status == ReplyStatus.NEW
            )
        )
        follow_ups = self.session.scalar(
            select(func.count(OutboundFollowUp.id)).where(
                OutboundFollowUp.organization_id == org,
                OutboundFollowUp.status == FollowUpStatus.AWAITING_APPROVAL,
            )
        )
        return {"drafts": drafts, "replies": int(replies or 0), "follow_ups": int(follow_ups or 0)}

    @staticmethod
    def _needs_text(needs: dict[str, int]) -> str:
        parts = []
        if needs.get("drafts"):
            parts.append(_plural(needs["drafts"], "draft"))
        if needs.get("replies"):
            parts.append(_plural(needs["replies"], "reply").replace("replys", "replies"))
        if needs.get("follow_ups"):
            parts.append(_plural(needs["follow_ups"], "follow-up"))
        return ", ".join(parts)

    # ------------------------------------------------------------------ status
    def status(self) -> dict[str, Any]:
        employee = self._require()
        needs = self.needs_you()
        run = (
            self.session.get(AgentRun, employee.current_run_id or "")
            if employee.current_run_id
            else None
        )
        product = self.session.get(Product, run.product_id) if run else None
        waiting = self._needs_text(needs)
        if not at_work(employee, self.now):
            here = local_now(employee, self.now)
            state = "off"
            activity = (
                "Switched off"
                if not employee.enabled
                else f"Off work; back at {employee.shift_hour:02d}:00 ({employee.timezone})"
            )
            if waiting and employee.enabled:
                activity += f" · waiting for you: {waiting}"
            del here
        elif run is not None and run.status == AgentRunStatus.RUNNING:
            state = "working"
            done = sum(
                1 for i in run.items or []
                if i.get("status") not in (AgentItemStatus.QUEUED, AgentItemStatus.RESEARCHED)
            )  # fmt: skip
            activity = (
                f"Researching companies for {product.name if product else 'a product'} "
                f"({done} of {run.target_count} done)"
            )
        elif waiting:
            state = "waiting_for_you"
            activity = f"Waiting for you: {waiting}"
        else:
            state = "idle"
            activity = (
                "Today's work is done"
                if employee.last_shift_date == local_now(employee, self.now).date().isoformat()
                else f"Starts today's shift at {employee.shift_hour:02d}:00"
            )
        return {
            "name": employee.name,
            "title": employee.title,
            "state": state,
            "activity": activity,
            "needs_you": needs,
            "run_id": run.id if run else None,
            "lessons": len(employee.lessons or []),
        }

    # ------------------------------------------------------------------ lessons
    def learn_from_reviews(self) -> list[str]:
        """Turns the person's own rejection notes into rules (once each)."""
        employee = self._require()
        seen = set(employee.learned_from or [])
        known = {str(lesson.get("text", "")).strip().lower() for lesson in employee.lessons or []}
        learned: list[str] = []
        runs = self.session.scalars(
            select(AgentRun)
            .where(AgentRun.organization_id == employee.organization_id)
            .order_by(AgentRun.created_at.desc())
            .limit(50)
        )
        for run in runs:
            for item in run.items or []:
                if item.get("status") != AgentItemStatus.REJECTED:
                    continue
                note = " ".join(str(item.get("note") or "").split())[:300]
                marker = f"{run.id}:{item.get('relationship_id')}"
                if marker in seen:
                    continue
                seen.add(marker)
                if not note or note == DEFAULT_REJECT_NOTE or note.lower() in {"send cancelled."}:
                    continue
                if note.lower() in known:
                    continue
                known.add(note.lower())
                learned.append(note)
        employee.learned_from = sorted(seen)[-500:]
        for text in learned:
            self._append_lesson(employee, text, "review")
        self.session.flush()
        return learned

    def add_lesson(self, text: str, source: str = "manual") -> MarketingEmployee:
        employee = self._require()
        clean = " ".join((text or "").split())[:300]
        if not clean:
            raise ConflictError("EMPLOYEE_LESSON_EMPTY")
        self._append_lesson(employee, clean, source)
        self.session.flush()
        return employee

    def remove_lesson(self, index: int) -> MarketingEmployee:
        require_permission(self.tenant, Permission.REVIEW_CAMPAIGN_DRAFT)
        employee = self._require()
        lessons = list(employee.lessons or [])
        if not 0 <= index < len(lessons):
            raise NotFoundError("Lesson not found")
        lessons.pop(index)
        employee.lessons = lessons
        self.session.flush()
        return employee

    def _append_lesson(self, employee: MarketingEmployee, text: str, source: str) -> None:
        lessons = [
            lesson for lesson in employee.lessons or []
            if str(lesson.get("text", "")).strip().lower() != text.lower()
        ]  # fmt: skip
        lessons.append({"text": text, "source": source, "at": self.now.isoformat()})
        employee.lessons = lessons[-MAX_RULES:]

    # ------------------------------------------------------------------ reports and chat
    def reports(self, limit: int = 14) -> list[EmployeeReport]:
        employee = self._require()
        return list(
            self.session.scalars(
                select(EmployeeReport)
                .where(EmployeeReport.employee_id == employee.id)
                .order_by(EmployeeReport.created_at.desc())
                .limit(limit)
            )
        )

    def messages(self, limit: int = MAX_MESSAGES) -> list[dict[str, Any]]:
        employee = self._require()
        rows = list(
            self.session.scalars(
                select(EmployeeMessage)
                .where(EmployeeMessage.employee_id == employee.id)
                .order_by(EmployeeMessage.created_at.desc(), EmployeeMessage.id.desc())
                .limit(limit)
            )
        )
        rows.sort(key=lambda m: (m.created_at, 0 if m.role == "user" else 1))
        return [
            {"role": m.role, "asker": m.asker, "text": m.text, "at": m.created_at.isoformat()}
            for m in rows
        ]

    def chat(self, text: str, asker: str | None = None) -> dict[str, Any]:
        employee = self._require()
        message = " ".join((text or "").split())[:2000]
        if not message:
            raise ConflictError("EMPLOYEE_MESSAGE_EMPTY")
        self._say(employee, "user", message, asker)
        actions: list[dict[str, Any]] = []

        remember = REMEMBER.match(message)
        if remember:
            rule = remember.group(2).strip()
            self.add_lesson(rule, "chat")
            actions.append({"type": "lesson_added", "text": rule})
            reply = f"Got it. New drafts will follow this: \u201c{rule}\u201d."
        else:
            reply = self._maybe_start(message, actions)
            if reply is None:
                reply = self._answer(employee, message, asker)
        self._say(employee, "employee", reply, None)
        return {"reply": reply, "actions": actions}

    def _maybe_start(self, message: str, actions: list[dict[str, Any]]) -> str | None:
        if not ACTION_WORDS.search(message):
            return None
        products = list(
            self.session.scalars(
                select(Product).where(
                    Product.organization_id == self.tenant.organization_id,
                    Product.status == ProductStatus.ACTIVE,
                )
            )
        )
        parsed = parse_instruction(message, products)
        if not parsed["product_id"] or not parsed["count"]:
            return None
        employee = self._require()
        run = CampaignAgentService(self.session, self.tenant, self._deps(), now=self.now).start(
            message,
            product_id=parsed["product_id"],
            count=parsed["count"],
            countries=parsed["countries"] or employee.countries or None,
            credit_budget=employee.daily_credit_budget,
        )
        employee.current_run_id = run.id
        product = self.session.get(Product, run.product_id)
        actions.append({"type": "campaign_started", "run_id": run.id})
        return (
            f"On it: I'm researching {run.target_count} companies for {product.name}. "
            "Each email will wait for your approval in Agent; nothing is sent without it."
        )

    def _facts(self, employee: MarketingEmployee) -> dict[str, Any]:
        latest = self.session.scalar(
            select(EmployeeReport)
            .where(EmployeeReport.employee_id == employee.id)
            .order_by(EmployeeReport.created_at.desc())
            .limit(1)
        )
        runs = list(
            self.session.scalars(
                select(AgentRun)
                .where(AgentRun.organization_id == employee.organization_id)
                .order_by(AgentRun.created_at.desc())
                .limit(5)
            )
        )
        names = {p.id: p.name for p in self._rotation(employee)}
        return {
            "employee": {"name": employee.name, "title": employee.title},
            "status": self.status(),
            "needs_you": self.needs_you(),
            "latest_report": {
                "date": latest.date, "summary": latest.summary_lines, "plan": latest.plan,
            } if latest else None,
            "recent_runs": [
                {
                    "instruction": r.instruction,
                    "status": str(r.status),
                    "companies": len(r.items or []),
                    "drafts_waiting": sum(
                        1 for i in r.items or [] if i.get("status") == AgentItemStatus.DRAFT_READY
                    ),
                    "started": r.created_at.isoformat() if r.created_at else None,
                }
                for r in runs
            ],
            "lessons": [lesson.get("text") for lesson in employee.lessons or []],
            "products": list(names.values()),
        }  # fmt: skip

    def _answer(self, employee: MarketingEmployee, message: str, asker: str | None) -> str:
        facts = self._facts(employee)
        if self.ai is not None and within_allowance(
            self.session, employee.organization_id, AI, self.now
        ):
            from marketingiq.infrastructure.llm_clients import LLMError
            from marketingiq.prompts import load_prompt

            prompt = load_prompt("employee-chat")
            history = self.messages(8)[:-1]
            body = json.dumps(
                {
                    "rules": list(prompt.rules),
                    **facts,
                    "conversation": [{"from": m["role"], "text": m["text"]} for m in history],
                    "asker": asker or "a colleague",
                    "message": message,
                },
                ensure_ascii=False,
                default=str,
            )
            try:
                response = self.ai.complete(body, max_output_tokens=400, system=prompt.system)
                text = " ".join((response.text or "").split()).strip()
                self.session.add(
                    AuditLog(
                        organization_id=employee.organization_id,
                        actor_user_id=self.tenant.actor_user_id,
                        action=PLAYBOOK_AI_ACTION,
                        entity_type="employee-chat",
                        entity_id=employee.id,
                        metadata_json={
                            "source": "AI",
                            "prompt": prompt.ref,
                            "model": getattr(self.ai, "model", ""),
                            "input_tokens": response.input_tokens,
                            "output_tokens": response.output_tokens,
                        },
                    )
                )
                if text:
                    return text[:1500]
            except LLMError:
                pass
        return self._plain_answer(facts)

    def _plain_answer(self, facts: dict[str, Any]) -> str:
        status = facts["status"]
        waiting = self._needs_text(facts["needs_you"])
        parts = [status["activity"] + "."]
        if waiting and "aiting for you" not in status["activity"]:
            parts.append(f"Waiting for you: {waiting}.")
        elif not waiting:
            parts.append("Nothing is waiting for you right now.")
        report = facts["latest_report"]
        if report:
            parts.append(f"Latest report ({report['date']}): " + " ".join(report["summary"]))
        parts.append('You can say "Contact 5 companies for <product>" or "Remember: <rule>".')
        return " ".join(parts)

    def _say(self, employee: MarketingEmployee, role: str, text: str, asker: str | None) -> None:
        self.session.add(
            EmployeeMessage(
                organization_id=employee.organization_id,
                employee_id=employee.id,
                role=role,
                asker=(asker or "")[:120] or None,
                text=text,
                created_at=self.now
                + (timedelta(microseconds=1) if role == "employee" else timedelta()),
            )
        )
        self.session.flush()

    def _audit(self, action: str, employee: MarketingEmployee, metadata: dict[str, Any]) -> None:
        self.session.add(
            AuditLog(
                organization_id=employee.organization_id,
                actor_user_id=self.tenant.actor_user_id,
                action=action,
                entity_type="marketing_employee",
                entity_id=employee.id,
                metadata_json=json.loads(json.dumps(metadata, default=str)),
            )
        )
