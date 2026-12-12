"""Opportunity radar job: off by default (the radar runs on demand with Run now, to save AI
credit). With OPPORTUNITY_RADAR_AUTO=1 it runs active profiles at most every 20 hours."""

from __future__ import annotations

import json
import os

from marketingiq.application.opportunities import run_due_profiles
from marketingiq.infrastructure.database import create_database_engine, create_session_factory
from marketingiq.infrastructure.job_lock import mysql_job_lock


def main() -> None:
    # The radar uses AI credit, so it runs on demand (Run now) unless automatic runs are
    # switched on explicitly with OPPORTUNITY_RADAR_AUTO=1.
    if os.environ.get("OPPORTUNITY_RADAR_AUTO", "").strip() != "1":
        print(json.dumps({"reason": "on_demand_only", "status": "skipped"}, sort_keys=True))
        return
    engine = create_database_engine()
    with mysql_job_lock(engine, "opportunity-radar") as acquired:
        if not acquired:
            print(json.dumps({"reason": "already_running", "status": "skipped"}, sort_keys=True))
            return
        sessions = create_session_factory(engine)
        with sessions() as session:
            result = run_due_profiles(session)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
