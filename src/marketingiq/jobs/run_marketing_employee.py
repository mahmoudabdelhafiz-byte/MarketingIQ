"""Cron job: start the marketing employee's daily shift where one is due.

    python -m marketingiq.jobs.run_marketing_employee

Run it every 15-30 minutes; each employee works at most one shift a day, on its working days,
after its shift hour in its own time zone. The shift only starts a campaign-agent run (research
and drafts) and writes a report; ``run_campaign_agent`` moves the run forward. Nothing is sent
without a person's approval.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import select

from marketingiq.application.authorization import Permission
from marketingiq.application.campaign_agent import member_tenant
from marketingiq.application.marketing_employee import MarketingEmployeeService, shift_due
from marketingiq.domain.employee import MarketingEmployee
from marketingiq.infrastructure.database import create_database_engine, create_session_factory
from marketingiq.infrastructure.job_lock import mysql_job_lock


def main() -> None:
    from marketingiq.jobs.run_campaign_agent import build_dependencies

    engine = create_database_engine()
    now = datetime.now(UTC)
    result: dict[str, object] = {"started": 0, "skipped": 0, "failed": 0}
    with mysql_job_lock(engine, "marketing-employee") as acquired:
        if not acquired:
            print(json.dumps({"reason": "already_running", "status": "skipped"}, sort_keys=True))
            return
        deps = build_dependencies()
        with create_session_factory(engine)() as session:
            for employee in session.scalars(select(MarketingEmployee)):
                due, _ = shift_due(employee, now)
                if not due:
                    result["skipped"] = int(result["skipped"]) + 1
                    continue
                tenant = member_tenant(
                    session,
                    employee.organization_id,
                    employee.acting_user_id,
                    {Permission.GENERATE_CAMPAIGN_DRAFT},
                )
                if tenant is None:
                    result["failed"] = int(result["failed"]) + 1
                    continue
                try:
                    outcome = MarketingEmployeeService(session, tenant, deps, now=now).run_shift()
                    session.commit()
                    key = "started" if outcome["status"] == "started" else "skipped"
                    result[key] = int(result[key]) + 1
                except Exception:  # one organization's problem must not stop the others
                    session.rollback()
                    result["failed"] = int(result["failed"]) + 1
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
