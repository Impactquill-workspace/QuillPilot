"""Campaign dispatch and scheduler Celery tasks."""

import logging

from app.campaigns.service import (
    activate_due_scheduled_campaigns,
    execute_email_job,
    find_due_retry_job_ids,
)
from app.database.session import SessionLocal
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="workers.campaign_worker.ping")
def ping() -> str:
    """Simple health task to verify Celery worker connectivity."""
    return "pong"


@celery_app.task(name="workers.campaign_worker.dispatch_email_job")
def dispatch_email_job(job_id: str) -> str:
    """Execute one idempotent per-recipient email job inside a DB session."""
    db = SessionLocal()
    try:
        outcome = execute_email_job(db=db, job_id=job_id)
        logger.info("EmailJob %s processed with outcome=%s", job_id, outcome)
        return outcome
    finally:
        db.close()


@celery_app.task(name="workers.campaign_worker.poll_due_work")
def poll_due_work() -> dict[str, int]:
    """Activate due scheduled campaigns and dispatch due retry jobs."""
    db = SessionLocal()
    try:
        activated_jobs = activate_due_scheduled_campaigns(db)
        retry_jobs = find_due_retry_job_ids(db)
    finally:
        db.close()

    for idx, job_id in enumerate(activated_jobs):
        dispatch_email_job.apply_async(args=[job_id], countdown=idx * 5)

    for job_id in retry_jobs:
        dispatch_email_job.apply_async(args=[job_id])

    return {
        "activated_jobs": len(activated_jobs),
        "retry_jobs": len(retry_jobs),
    }
