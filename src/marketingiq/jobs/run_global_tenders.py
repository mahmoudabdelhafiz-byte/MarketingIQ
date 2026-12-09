"""Cron job, once a day: worldwide tenders from free official sources (TED, UK Find a Tender,
CanadaBuys, World Bank, and SAM.gov when its key is set) for every active radar profile."""

from __future__ import annotations

import json

from marketingiq.application.opportunities import run_global_tenders
from marketingiq.infrastructure.database import create_database_engine, create_session_factory
from marketingiq.infrastructure.job_lock import mysql_job_lock


def main() -> None:
    engine = create_database_engine()
    with mysql_job_lock(engine, "global-tenders") as acquired:
        if not acquired:
            print(json.dumps({"reason": "already_running", "status": "skipped"}, sort_keys=True))
            return
        sessions = create_session_factory(engine)
        with sessions() as session:
            result = run_global_tenders(session)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
