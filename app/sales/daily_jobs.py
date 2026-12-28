"""The daily job `app/daily_job_registry.py` registers for Sales (KAN-1695): `sales.drafts.purge_untouched`
deletes the draft offers nobody changed for 30 days (app.sales.services.draft_retention, whose docstring has
the ruling). A context-level module, like app.valuation.daily_jobs, so the worker never reaches into this
context's services.

One log line per run with its count in the message text and as `extra`, nothing about any draft. A run that
raises rolls back the batch it was in, every earlier batch is committed, and the scheduler retries the job
the same day (KAN-303); a repeat run finds the committed batches done.
"""

import logging

from sqlalchemy.orm import Session

from app.sales.services.draft_retention import purge_untouched_drafts

logger = logging.getLogger(__name__)


def run_daily_untouched_draft_purge(db: Session) -> None:
    purged = purge_untouched_drafts(db)
    logger.info("sales.drafts.purge_untouched: purged=%d", purged, extra={"purged": purged})
