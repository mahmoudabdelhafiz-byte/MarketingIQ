"""Cron job: run active opportunity-radar profiles (each at most every 20 hours) and email
organization admins a digest of new tenders and buying signals."""

from __future__ import annotations

import json

from marketingiq.application.opportunities import run_due_profiles
from marketingiq.infrastructure.database import create_database_engine, create_session_factory
from marketingiq.infrastructure.job_lock import mysql_job_lock


def main() -> None:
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
